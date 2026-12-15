import json
import re
import time
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.core.security import require_internal_key
from app.db.pool import pool
from app.services import orchestrator

router = APIRouter(prefix="/chat", tags=["chat"], dependencies=[Depends(require_internal_key)])

TERMINAL = ("resolved_by_ai", "closed")      # closed tickets are finished; new messages open a fresh ticket
WORD_DELAY = 0.03        # seconds, purely for streaming effect; tests override to 0


class ChatIn(BaseModel):
    user_id: UUID          # Extracted from verified login token by CloudNotes backend
    user_email: str | None = None
    message: str = Field(min_length=1, max_length=2000)
    ticket_id: int | None = None
    request_id: str | None = Field(default=None, min_length=1, max_length=128)


def _find_or_create_ticket(conn, user_id: str, ticket_id: int | None):
    if ticket_id is not None:
        # Ticket must belong to this customer; otherwise return 404 (never expose another customer's ticket)
        t = conn.execute(
            "select id, status, customer_id, stripe_customer_id, (updated_at > now() - interval '10 minutes') as recent "
            "from tickets where id=%s and customer_ref=%s",
            (ticket_id, user_id)).fetchone()
        if not t:
            raise HTTPException(status_code=404, detail="Ticket not found")
        if t["status"] not in TERMINAL:
            if "customer_id" in t and (t.get("customer_id") is None or t.get("stripe_customer_id") is None):
                conn.execute(
                    "update tickets "
                    "set customer_id = coalesce(customer_id, (select id from customers where cloudnotes_user_id=%s::uuid limit 1)), "
                    "    stripe_customer_id = coalesce(stripe_customer_id, (select stripe_customer_id from customers where cloudnotes_user_id=%s::uuid limit 1)) "
                    "where id=%s",
                    (user_id, user_id, t["id"]),
                )
            return t
        # Recently resolved by AI (within 10 minutes): reuse the same ticket
        if t["status"] == "resolved_by_ai" and t["recent"]:
            conn.execute("update tickets set status='open', updated_at=now() where id=%s", (t["id"],))
            conn.execute(
                "insert into ticket_events (ticket_id, kind, actor) values (%s, 'ticket_reopened', 'system')",
                (t["id"],))
            return {"id": t["id"], "status": "open"}
        # Older or closed ticket: create a new ticket below

    cust = conn.execute("select id, stripe_customer_id from customers where cloudnotes_user_id=%s::uuid",
                        (user_id,)).fetchone()
    t = conn.execute(
        "insert into tickets (source, customer_ref, customer_id, stripe_customer_id, status) "
        "values ('chat', %s, %s, %s, 'open') returning id, status",
        (user_id, cust["id"] if cust else None, cust["stripe_customer_id"] if cust else None)).fetchone()
    conn.execute("insert into ticket_events (ticket_id, kind, actor) values (%s, 'ticket_created', 'system')",
                 (t["id"],))
    return t


def _sse(event: dict) -> str:
    return f"data: {json.dumps(event)}\n\n"


def _words(text: str) -> list[str]:
    """Splits text into word+trailing-space chunks so ''.join(_words(t)) == t always holds."""
    return re.findall(r"\S+\s*", text)


def _replay_response(ticket_id: int, ticket_status: str, reply_text: str, message_id: int | None):
    def replay_stream():
        yield _sse({"type": "ticket", "ticket_id": ticket_id, "status": ticket_status})
        if reply_text:
            for w in _words(reply_text):
                yield _sse({"type": "token", "text": w})
        yield _sse({"type": "done", "ticket_status": ticket_status, "message_id": message_id})

    return StreamingResponse(replay_stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.post("/message")
def send_message(body: ChatIn):
    text = body.message.strip()
    if not text:
        raise HTTPException(status_code=422, detail="Message is empty")

    user_id = str(body.user_id)
    req_id = body.request_id.strip() if body.request_id else None

    if req_id:
        with pool.connection() as conn:
            claimed = conn.execute(
                "insert into chat_requests (user_id, request_id, status) values (%s, %s, 'in_progress') "
                "on conflict (user_id, request_id) do nothing returning request_id",
                (user_id, req_id),
            ).fetchone()
            if not claimed:
                existing = conn.execute(
                    "select ticket_id, reply_message_id, status from chat_requests where user_id=%s and request_id=%s",
                    (user_id, req_id),
                ).fetchone()
                if existing and existing["status"] == "failed":
                    reclaimed = conn.execute(
                        "update chat_requests set status='in_progress', updated_at=now() "
                        "where user_id=%s and request_id=%s and status='failed' returning request_id",
                        (user_id, req_id),
                    ).fetchone()
                    claimed = reclaimed

        if not claimed:
            for _ in range(6):
                with pool.connection() as conn:
                    existing = conn.execute(
                        "select ticket_id, reply_message_id, status from chat_requests where user_id=%s and request_id=%s",
                        (user_id, req_id),
                    ).fetchone()
                    if existing and existing["status"] == "done" and existing["ticket_id"]:
                        t_row = conn.execute("select id, status from tickets where id=%s", (existing["ticket_id"],)).fetchone()
                        t_status = t_row["status"] if t_row else "open"
                        reply_msg = None
                        if existing["reply_message_id"]:
                            reply_msg = conn.execute(
                                "select id, content from messages where id=%s", (existing["reply_message_id"],)
                            ).fetchone()
                        if not reply_msg:
                            reply_msg = conn.execute(
                                "select id, content from messages where ticket_id=%s and sender in ('ai','system') order by id desc limit 1",
                                (existing["ticket_id"],),
                            ).fetchone()
                        return _replay_response(
                            existing["ticket_id"],
                            t_status,
                            reply_msg["content"] if reply_msg else "",
                            reply_msg["id"] if reply_msg else None,
                        )
                if existing and existing["status"] == "in_progress":
                    time.sleep(0.25)
                    continue
                break
            raise HTTPException(status_code=409, detail="Duplicate message request is already being processed")

    with pool.connection() as conn:
        ticket = _find_or_create_ticket(conn, user_id, body.ticket_id)
        conn.execute("insert into messages (ticket_id, sender, content) values (%s, 'customer', %s)",
                     (ticket["id"], text))
        conn.execute("insert into ticket_events (ticket_id, kind, actor) values (%s, 'message', 'customer')",
                     (ticket["id"],))
        if req_id:
            conn.execute(
                "update chat_requests set ticket_id=%s, updated_at=now() where user_id=%s and request_id=%s",
                (ticket["id"], user_id, req_id),
            )

    def stream():
        reply_msg_id = None
        completed = False
        try:
            yield _sse({"type": "ticket", "ticket_id": ticket["id"], "status": ticket["status"]})
            for event in orchestrator.run(ticket["id"], session_email=body.user_email):
                if event["type"] == "reply":
                    reply_msg_id = event.get("message_id")
                    # Reply is already committed to DB (orchestrator._end); stream tokens purely for UI typing effect.
                    for w in _words(event["text"]):
                        yield _sse({"type": "token", "text": w})
                        time.sleep(WORD_DELAY)
                    if event.get("card"):
                        yield _sse({"type": "card", "card": event["card"]})
                    yield _sse({"type": "done", "ticket_status": event["ticket_status"], "message_id": reply_msg_id})
                else:
                    if event["type"] == "done":
                        reply_msg_id = event.get("message_id") or reply_msg_id
                    yield _sse(event)      # status events ("Checking your payments…")
            completed = True
        finally:
            if req_id:
                try:
                    with pool.connection() as conn:
                        conn.execute(
                            "update chat_requests set status=%s, reply_message_id=coalesce(%s, reply_message_id), updated_at=now() "
                            "where user_id=%s and request_id=%s",
                            ("done" if completed else "failed", reply_msg_id, user_id, req_id),
                        )
                except Exception:
                    pass

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


class ConfirmActionIn(BaseModel):
    user_id: UUID
    user_email: str | None = None
    ticket_id: int | None = None
    action: str = Field(min_length=2, max_length=64)  # reactivate_subscription | cancel_period_end | request_human | decline_reactivation


@router.get("/customer-context")
def get_customer_context(user_id: UUID):
    """Returns authenticated customer's ticket, pending approval, and Stripe billing summary for context-aware chat."""
    uid = str(user_id)
    with pool.connection() as conn:
        cust = conn.execute(
            "select id, email, stripe_customer_id from customers where cloudnotes_user_id = %s::uuid",
            (uid,),
        ).fetchone()
        recent_tickets = conn.execute(
            """
            select id, status, use_case, handoff_reason, created_at, updated_at
            from tickets
            where customer_ref = %s
            order by updated_at desc, id desc
            limit 5
            """,
            (uid,),
        ).fetchall()
        pending_approvals = conn.execute(
            """
            select ap.id, ap.ticket_id, ap.action_type, ap.amount_cents, ap.status, ap.created_at
            from approvals ap
            join tickets t on t.id = ap.ticket_id
            where t.customer_ref = %s and ap.status = 'pending'
            order by ap.created_at desc
            limit 5
            """,
            (uid,),
        ).fetchall()
    return {
        "customer_linked": bool(cust and cust.get("stripe_customer_id")),
        "recent_tickets": [dict(r) for r in recent_tickets],
        "pending_approvals": [dict(a) for a in pending_approvals],
    }


@router.post("/confirm-action")
def confirm_chat_action(body: ConfirmActionIn):
    """Executes an explicit interactive card action through protected backend services (never LLM)."""
    uid = str(body.user_id)
    with pool.connection() as conn:
        ticket = _find_or_create_ticket(conn, uid, body.ticket_id)
        ticket_id = ticket["id"]
        cust = conn.execute(
            "select stripe_customer_id from customers where cloudnotes_user_id = %s::uuid",
            (uid,),
        ).fetchone()
        scid = cust["stripe_customer_id"] if cust else None

    def _is_ai_enabled() -> bool:
        with pool.connection() as conn:
            stg = conn.execute("select ai_enabled from settings where id = 1").fetchone()
            return bool(stg["ai_enabled"]) if stg and stg.get("ai_enabled") is not None else True

    if body.action == "decline_reactivation":
        if not _is_ai_enabled():
            reply = orchestrator._handoff(ticket_id, "AI is switched off by admin")
            return {
                "ok": True,
                "ticket_id": ticket_id,
                "ticket_status": reply["ticket_status"],
                "reply": reply["text"],
                "message_id": reply["message_id"],
                "card": reply.get("card"),
            }
        reply = orchestrator._end(
            ticket_id,
            "Got it — your scheduled cancellation remains unchanged, and you will keep full access until the end of your current billing period.",
            "resolved_by_ai",
            use_case="cancellation",
            resolved_by="ai",
        )
        return {"ok": True, "ticket_id": ticket_id, "ticket_status": reply["ticket_status"], "reply": reply["text"], "message_id": reply["message_id"]}

    if body.action == "request_human":
        reply = orchestrator._handoff(ticket_id, "customer requested human specialist from chat widget")
        return {
            "ok": True,
            "ticket_id": ticket_id,
            "ticket_status": reply["ticket_status"],
            "reply": reply["text"],
            "message_id": reply["message_id"],
            "card": reply.get("card"),
        }

    if body.action == "request_account_deletion":
        with pool.connection() as conn:
            conn.execute(
                "insert into messages (ticket_id, sender, content) values (%s, 'customer', %s)",
                (ticket_id, "I would like to request deletion of my CloudNotes account."),
            )
            conn.execute(
                "insert into ticket_events (ticket_id, kind, actor, data) values (%s, 'account_deletion_requested', 'customer', %s)",
                (ticket_id, json.dumps({"source": "account_modal"})),
            )
        reply = orchestrator._handoff(
            ticket_id,
            "always human: account_deletion",
            always_human="account_deletion",
        )
        return {
            "ok": True,
            "ticket_id": ticket_id,
            "ticket_status": reply["ticket_status"],
            "reply": reply["text"],
            "message_id": reply["message_id"],
            "card": reply.get("card"),
        }

    if body.action == "reactivate_subscription":
        if not scid:
            if not _is_ai_enabled():
                reply = orchestrator._handoff(ticket_id, "AI is switched off by admin")
                return {
                    "ok": True,
                    "ticket_id": ticket_id,
                    "ticket_status": reply["ticket_status"],
                    "reply": reply["text"],
                    "message_id": reply["message_id"],
                    "card": reply.get("card"),
                }
            reply = orchestrator._end(ticket_id, orchestrator.replies.not_linked(), "open", use_case="cancellation")
            return {"ok": False, "ticket_id": ticket_id, "ticket_status": reply["ticket_status"], "reply": reply["text"]}
        from app.services import actions
        res = actions.execute_reactivation(pool, ticket_id=ticket_id, stripe_customer_id=scid, executed_by="ai_auto")
        if res.status == "blocked":
            reply = orchestrator._request_approval(
                ticket_id, None, 0, "cancellation", res.code, res.reason, False, "",
                action_type="cancel_subscription", mode="reactivate",
            )
            return {"ok": True, "ticket_id": ticket_id, "ticket_status": reply["ticket_status"], "reply": reply["text"], "message_id": reply["message_id"]}
        if res.status not in ("done", "already_done"):
            reply = orchestrator._end(
                ticket_id,
                f"We couldn't update your subscription right now ({res.reason}). I've transferred this to our support team to assist you directly.",
                "needs_human",
                use_case="cancellation",
                handoff_reason=f"reactivation {res.status}: {res.reason}",
            )
            return {"ok": False, "ticket_id": ticket_id, "ticket_status": reply["ticket_status"], "reply": reply["text"], "message_id": reply["message_id"]}
        sub_state = actions.verify_subscription_state(scid, subscription_id=res.stripe_ref)
        reply_text, t_status, resolved_by, h_reason = orchestrator.replies.reactivation_reply_from_state(
            sub_state, just_executed=(res.status == "done"), ticket_id=ticket_id
        )
        card = {
            "kind": "subscription_status",
            "title": "Subscription Verified Active" if not (sub_state or {}).get("cancel_at_period_end") else "Subscription Status",
            "plan": "CloudNotes Pro",
            "price": "$20 / month",
            "stripe_status": (sub_state or {}).get("status"),
            "cancel_at_period_end": bool((sub_state or {}).get("cancel_at_period_end", False)),
            "period_end_ts": (sub_state or {}).get("period_end_ts"),
            "ticket_id": ticket_id,
        }
        reply = orchestrator._end(
            ticket_id, reply_text, t_status, card=card,
            use_case="cancellation", resolved_by=resolved_by, handoff_reason=h_reason,
        )
        return {
            "ok": True,
            "ticket_id": ticket_id,
            "ticket_status": reply["ticket_status"],
            "reply": reply["text"],
            "message_id": reply["message_id"],
            "card": card,
        }

    raise HTTPException(status_code=400, detail="Unsupported confirmation action")