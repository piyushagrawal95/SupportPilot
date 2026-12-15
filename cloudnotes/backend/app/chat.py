import asyncio
import json
import logging
import threading
import time
import uuid
from collections import defaultdict

import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.auth import current_user
from app.billing import get_billing_summary, invalidate_billing_cache
from app.config import settings
from app.db import pool

log = logging.getLogger(__name__)
router = APIRouter(prefix="/chat", tags=["chat"])

_CHAT_RATE_LIMIT = 10
_CHAT_WINDOW_SECONDS = 60
_chat_history: dict[str, list[float]] = defaultdict(list)
_chat_lock = threading.Lock()
_last_cleanup_ts = 0.0
_last_db_cleanup_ts = 0.0

_WAKE_COOLDOWN_SECONDS = 25.0
_last_wake_ts = 0.0
_wake_lock = threading.Lock()
_COLD_START_RETRY_DELAYS = (2.0, 4.0, 6.0, 8.0, 10.0, 10.0)
_COLD_START_BUDGET_SECONDS = 50.0
_CONFIRM_RETRY_DELAYS = (2.0, 4.0, 6.0, 8.0)


async def _ping_supportpilot_health() -> bool:
    """Pings SupportPilot /health to wake a sleeping Render instance."""
    health_url = f"{settings.supportpilot_url.rstrip('/')}/health"
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(35.0, connect=10.0)) as client:
            r = await client.get(health_url)
            return r.status_code == 200
    except httpx.HTTPError as exc:
        log.debug("SupportPilot wake ping failed: %s", exc)
        return False


def _trigger_background_wake() -> None:
    """Schedules a non-blocking SupportPilot wake ping at most once per cooldown."""
    global _last_wake_ts
    now = time.monotonic()
    with _wake_lock:
        if now - _last_wake_ts < _WAKE_COOLDOWN_SECONDS:
            return
        _last_wake_ts = now
    try:
        loop = asyncio.get_running_loop()
        loop.create_task(_ping_supportpilot_health())
    except RuntimeError:
        pass


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    ticket_id: int | None = Field(default=None, gt=0)
    request_id: str | None = Field(default=None, min_length=1, max_length=128)


def _sse(event: dict) -> bytes:
    return f"data: {json.dumps(event)}\n\n".encode()


def _should_run_db_cleanup(now: float) -> bool:
    global _last_db_cleanup_ts
    with _chat_lock:
        if now - _last_db_cleanup_ts >= _CHAT_WINDOW_SECONDS:
            _last_db_cleanup_ts = now
            return True
        return False


def _check_rate_limit(user_id: str) -> None:
    """Enforces per-customer rate limit using Postgres persistence (survives restarts)
    with bounded in-memory fallback that prunes stale user entries."""
    global _last_cleanup_ts
    try:
        should_prune = _should_run_db_cleanup(time.time())
        with pool.connection() as conn:
            if should_prune:
                conn.execute(
                    "delete from chat_rate_limits where created_at < now() - make_interval(secs => %s)",
                    (_CHAT_WINDOW_SECONDS * 2,),
                )
            cnt = conn.execute(
                "select count(*) as n from chat_rate_limits "
                "where user_id = %s and created_at > now() - make_interval(secs => %s)",
                (user_id, _CHAT_WINDOW_SECONDS),
            ).fetchone()["n"]
            if cnt >= _CHAT_RATE_LIMIT:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=f"Rate limit exceeded: maximum {_CHAT_RATE_LIMIT} messages per minute allowed. Please wait a moment.",
                )
            conn.execute("insert into chat_rate_limits (user_id) values (%s)", (user_id,))
            return
    except HTTPException:
        raise
    except Exception:
        # Fallback to bounded in-memory limiter if DB pool is unavailable
        pass

    now = time.time()
    cutoff = now - _CHAT_WINDOW_SECONDS
    with _chat_lock:
        if now - _last_cleanup_ts > _CHAT_WINDOW_SECONDS:
            stale_keys = [
                uid for uid, ts_list in _chat_history.items()
                if not any(t > cutoff for t in ts_list)
            ]
            for uid in stale_keys:
                _chat_history.pop(uid, None)
            _last_cleanup_ts = now

        recent = [t for t in _chat_history[user_id] if t > cutoff]
        if len(recent) >= _CHAT_RATE_LIMIT:
            _chat_history[user_id] = recent
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Rate limit exceeded: maximum {_CHAT_RATE_LIMIT} messages per minute allowed. Please wait a moment.",
            )
        recent.append(now)
        _chat_history[user_id] = recent


@router.post("/message")
async def send_message(body: ChatIn, user=Depends(current_user)):
    await run_in_threadpool(_check_rate_limit, str(user["id"]))

    # user_id and user_email come strictly from the verified login token, never request body
    # Stable request_id ensures retries to SupportPilot never create duplicate tickets/messages
    req_id = body.request_id or str(uuid.uuid4())
    payload = {
        "user_id": user["id"],
        "user_email": user.get("email"),
        "message": body.message,
        "ticket_id": body.ticket_id,
        "request_id": req_id,
    }
    target_url = f"{settings.supportpilot_url.rstrip('/')}/chat/message"

    client = httpx.AsyncClient(timeout=httpx.Timeout(60, connect=10))
    r = None
    deadline = time.monotonic() + _COLD_START_BUDGET_SECONDS
    max_attempts = len(_COLD_START_RETRY_DELAYS) + 1

    for attempt in range(max_attempts):
        try:
            req = client.build_request(
                "POST", target_url,
                json=payload, headers={"X-Internal-Key": settings.supportpilot_key})
            r = await client.send(req, stream=True)
        except httpx.HTTPError as exc:
            log.warning("SupportPilot connection error (attempt %s/%s): %s", attempt + 1, max_attempts, exc)
            remaining = deadline - time.monotonic()
            if attempt < len(_COLD_START_RETRY_DELAYS) and remaining > 0.5:
                await asyncio.sleep(min(_COLD_START_RETRY_DELAYS[attempt], remaining))
                continue
            await client.aclose()
            raise HTTPException(
                status_code=503,
                detail="Support server is waking up or unavailable right now. Please try again in a few seconds.",
            )

        # Render free-tier cold start can briefly return 502/503/504 while waking up;
        # a 409 on retry means an earlier timed-out request is still running on SupportPilot.
        should_retry = (
            r.status_code in (502, 503, 504)
            or (r.status_code == 409 and attempt > 0)
        )
        remaining = deadline - time.monotonic()
        if should_retry and attempt < len(_COLD_START_RETRY_DELAYS) and remaining > 0.5:
            await r.aclose()
            delay = 2.0 if r.status_code == 409 else _COLD_START_RETRY_DELAYS[attempt]
            await asyncio.sleep(min(delay, remaining))
            continue
        break

    # Pre-stream errors are returned as standard HTTP error responses
    if r is None or r.status_code != 200:
        status_code = r.status_code if r is not None else 502
        err_preview = ""
        if r is not None:
            try:
                err_preview = (await r.aread()).decode("utf-8", errors="ignore")[:300]
            except Exception:
                err_preview = ""
            await r.aclose()
        await client.aclose()
        log.error("SupportPilot /chat/message failed status=%s url=%s body=%s", status_code, target_url, err_preview)
        if status_code == 404:
            raise HTTPException(status_code=404, detail="Ticket not found")
        if status_code in (401, 403):
            raise HTTPException(
                status_code=502,
                detail="Support authentication mismatch (check SUPPORTPILOT_KEY / INTERNAL_API_KEY).",
            )
        if status_code in (502, 503, 504):
            raise HTTPException(
                status_code=503,
                detail="Support server is waking up or unavailable right now. Please try again in a few seconds.",
            )
        raise HTTPException(status_code=502, detail=f"Support could not process your message (status {status_code}).")

    async def relay():
        try:
            async for chunk in r.aiter_raw():
                yield chunk
        except httpx.HTTPError:
            # Connection dropped mid-stream: report honestly, never claim success
            yield _sse({"type": "token", "text": "I lost the connection while answering. "
                        "Your message is saved, please check back or send it again."})
            yield _sse({"type": "done", "ticket_status": "open"})
        finally:
            await r.aclose()
            await client.aclose()

    return StreamingResponse(relay(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/wake")
async def wake_support(user=Depends(current_user)):
    """Proactively wakes SupportPilot before the customer sends a message."""
    _trigger_background_wake()
    return {"ok": True}


@router.get("/active")
async def get_active_ticket(user=Depends(current_user)):
    """Returns the customer's latest active chat ticket ID so refreshes reconnect to the same ticket."""
    async with httpx.AsyncClient(timeout=12) as client:
        try:
            r = await client.get(
                f"{settings.supportpilot_url.rstrip('/')}/api/live/latest",
                params={"customer_ref": str(user["id"])},
                headers={"X-Internal-Key": settings.supportpilot_key},
            )
            if r.status_code == 200:
                return r.json()
            if r.status_code in (502, 503, 504):
                _trigger_background_wake()
        except httpx.HTTPError:
            _trigger_background_wake()
    return {"ticket_id": None}


@router.get("/poll")
async def poll_messages(ticket_id: int, after_id: int = 0, user=Depends(current_user)):
    """Fetch live updates and agent messages for the customer's active ticket with ownership verification."""
    async with httpx.AsyncClient(timeout=12) as client:
        try:
            r = await client.get(
                f"{settings.supportpilot_url.rstrip('/')}/api/live/{ticket_id}/messages",
                params={"after_id": after_id, "customer_ref": str(user["id"])},
                headers={"X-Internal-Key": settings.supportpilot_key},
            )
            if r.status_code == 200:
                return r.json()
            if r.status_code == 403:
                raise HTTPException(status_code=403, detail="You do not own this ticket")
            if r.status_code == 404:
                raise HTTPException(status_code=404, detail="Ticket not found")
            if r.status_code in (502, 503, 504):
                _trigger_background_wake()
        except httpx.HTTPError:
            _trigger_background_wake()
    return {"ticket_id": ticket_id, "messages": []}


class ChatConfirmIn(BaseModel):
    ticket_id: int | None = Field(default=None, gt=0)
    action: str = Field(min_length=2, max_length=64)


@router.get("/context")
async def get_chat_context(user=Depends(current_user)):
    """Returns backend-authorized billing, active ticket, and pending approval context for Smart Welcome & Cards."""
    billing_info = await run_in_threadpool(get_billing_summary, user)
    sp_ctx = {"customer_linked": False, "recent_tickets": [], "pending_approvals": []}
    async with httpx.AsyncClient(timeout=12) as client:
        try:
            r = await client.get(
                f"{settings.supportpilot_url.rstrip('/')}/chat/customer-context",
                params={"user_id": str(user["id"])},
                headers={"X-Internal-Key": settings.supportpilot_key},
            )
            if r.status_code == 200:
                sp_ctx = r.json()
            elif r.status_code in (502, 503, 504):
                _trigger_background_wake()
        except httpx.HTTPError:
            _trigger_background_wake()
    return {
        "user": {"email": user.get("email")},
        "subscription": billing_info,
        "recent_tickets": sp_ctx.get("recent_tickets", []),
        "pending_approvals": sp_ctx.get("pending_approvals", []),
    }


@router.post("/confirm-action")
async def confirm_chat_action(body: ChatConfirmIn, user=Depends(current_user)):
    """Routes interactive confirmation card clicks through protected SupportPilot backend services."""
    payload = {
        "user_id": str(user["id"]),
        "user_email": user.get("email"),
        "ticket_id": body.ticket_id,
        "action": body.action,
    }
    target_url = f"{settings.supportpilot_url.rstrip('/')}/chat/confirm-action"
    deadline = time.monotonic() + _COLD_START_BUDGET_SECONDS
    max_attempts = len(_CONFIRM_RETRY_DELAYS) + 1
    r = None

    async with httpx.AsyncClient(timeout=20) as client:
        for attempt in range(max_attempts):
            try:
                r = await client.post(
                    target_url,
                    json=payload,
                    headers={"X-Internal-Key": settings.supportpilot_key},
                )
            except httpx.HTTPError:
                remaining = deadline - time.monotonic()
                if attempt < len(_CONFIRM_RETRY_DELAYS) and remaining > 0.5:
                    await asyncio.sleep(min(_CONFIRM_RETRY_DELAYS[attempt], remaining))
                    continue
                raise HTTPException(
                    status_code=503,
                    detail="Support server is waking up or unavailable right now. Please try again in a few seconds.",
                )

            remaining = deadline - time.monotonic()
            if r.status_code in (502, 503, 504) and attempt < len(_CONFIRM_RETRY_DELAYS) and remaining > 0.5:
                await asyncio.sleep(min(_CONFIRM_RETRY_DELAYS[attempt], remaining))
                continue
            break

        if r is None or r.status_code in (502, 503, 504):
            raise HTTPException(
                status_code=503,
                detail="Support server is waking up or unavailable right now. Please try again in a few seconds.",
            )
        if r.status_code >= 400:
            try:
                detail = r.json().get("detail", "Action could not be completed")
            except Exception:
                detail = "Action could not be completed"
            raise HTTPException(status_code=r.status_code, detail=detail)
        invalidate_billing_cache(str(user["id"]))
        return r.json()
