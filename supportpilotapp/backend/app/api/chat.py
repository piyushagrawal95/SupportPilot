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

TERMINAL = ("resolved_by_ai", "closed")      # in tickets pe baat khatam, nayi baat = naya ticket
WORD_DELAY = 0.03        # seconds, sirf dikhane ke liye. Tests isko 0 kar dete hain.


class ChatIn(BaseModel):
    user_id: UUID          # CloudNotes backend ne login token se nikala hua
    user_email: str | None = None
    message: str = Field(min_length=1, max_length=2000)
    ticket_id: int | None = None
    request_id: str | None = Field(default=None, min_length=1, max_length=128)


def _find_or_create_ticket(conn, user_id: str, ticket_id: int | None):
    if ticket_id is not None:
        # Ticket isi customer ki honi chahiye, warna "nahi mila" (dusre ka ticket kabhi nahi dikhta)
        t = conn.execute(
            "select id, status, (updated_at > now() - interval '10 minutes') as recent "
            "from tickets where id=%s and customer_ref=%s",
            (ticket_id, user_id)).fetchone()
        if not t:
            raise HTTPException(status_code=404, detail="Ticket not found")
        if t["status"] not in TERMINAL:
            return t
        # Abhi-abhi AI ne resolve kiya tha (10 min ke andar): wahi conversation, wahi ticket
        if t["status"] == "resolved_by_ai" and t["recent"]:
            conn.execute("update tickets set status='open', updated_at=now() where id=%s", (t["id"],))
            conn.execute(
                "insert into ticket_events (ticket_id, kind, actor) values (%s, 'ticket_reopened', 'system')",
                (t["id"],))
            return {"id": t["id"], "status": "open"}
        # Purana ya closed ticket: neeche naya ticket banega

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
    """Text ko words me todta hai, space saath rakhta hai. ''.join(_words(t)) == t hamesha."""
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
                    # Reply DB me pehle hi likha ja chuka hai (orchestrator._end). Ye sirf dikhane ka effect hai.
                    for w in _words(event["text"]):
                        yield _sse({"type": "token", "text": w})
                        time.sleep(WORD_DELAY)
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