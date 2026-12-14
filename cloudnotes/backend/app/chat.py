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
    for attempt in range(2):
        try:
            req = client.build_request(
                "POST", target_url,
                json=payload, headers={"X-Internal-Key": settings.supportpilot_key})
            r = await client.send(req, stream=True)
        except httpx.HTTPError as exc:
            log.warning("SupportPilot connection error (attempt %s): %s", attempt + 1, exc)
            if attempt == 0:
                await asyncio.sleep(1.5)
                continue
            await client.aclose()
            raise HTTPException(status_code=503, detail="Support is unavailable right now. Please try again.")

        # Render free-tier cold start can briefly return 502/503/504 while waking up
        if r.status_code in (502, 503, 504) and attempt == 0:
            await r.aclose()
            await asyncio.sleep(2.0)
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


@router.get("/active")
async def get_active_ticket(user=Depends(current_user)):
    """Returns the customer's latest active chat ticket ID so refreshes reconnect to the same ticket."""
    async with httpx.AsyncClient(timeout=10) as client:
        try:
            r = await client.get(
                f"{settings.supportpilot_url}/api/live/latest",
                params={"customer_ref": str(user["id"])},
                headers={"X-Internal-Key": settings.supportpilot_key},
            )
            if r.status_code == 200:
                return r.json()
        except httpx.HTTPError:
            pass
    return {"ticket_id": None}


@router.get("/poll")
async def poll_messages(ticket_id: int, after_id: int = 0, user=Depends(current_user)):
    """Fetch live updates and agent messages for the customer's active ticket with ownership verification."""
    async with httpx.AsyncClient(timeout=10) as client:
        try:
            r = await client.get(
                f"{settings.supportpilot_url}/api/live/{ticket_id}/messages",
                params={"after_id": after_id, "customer_ref": str(user["id"])},
                headers={"X-Internal-Key": settings.supportpilot_key},
            )
            if r.status_code == 200:
                return r.json()
            if r.status_code == 403:
                raise HTTPException(status_code=403, detail="You do not own this ticket")
            if r.status_code == 404:
                raise HTTPException(status_code=404, detail="Ticket not found")
        except httpx.HTTPError:
            pass
    return {"ticket_id": ticket_id, "messages": []}


class ChatConfirmIn(BaseModel):
    ticket_id: int | None = Field(default=None, gt=0)
    action: str = Field(min_length=2, max_length=64)


@router.get("/context")
async def get_chat_context(user=Depends(current_user)):
    """Returns backend-authorized billing, active ticket, and pending approval context for Smart Welcome & Cards."""
    billing_info = await run_in_threadpool(get_billing_summary, user)
    sp_ctx = {"customer_linked": False, "recent_tickets": [], "pending_approvals": []}
    async with httpx.AsyncClient(timeout=10) as client:
        try:
            r = await client.get(
                f"{settings.supportpilot_url.rstrip('/')}/chat/customer-context",
                params={"user_id": str(user["id"])},
                headers={"X-Internal-Key": settings.supportpilot_key},
            )
            if r.status_code == 200:
                sp_ctx = r.json()
        except httpx.HTTPError:
            pass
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
    async with httpx.AsyncClient(timeout=20) as client:
        try:
            r = await client.post(
                f"{settings.supportpilot_url.rstrip('/')}/chat/confirm-action",
                json=payload,
                headers={"X-Internal-Key": settings.supportpilot_key},
            )
        except httpx.HTTPError:
            raise HTTPException(status_code=503, detail="Support service unavailable right now. Please try again.")
        if r.status_code >= 400:
            try:
                detail = r.json().get("detail", "Action could not be completed")
            except Exception:
                detail = "Action could not be completed"
            raise HTTPException(status_code=r.status_code, detail=detail)
        invalidate_billing_cache(str(user["id"]))
        return r.json()
