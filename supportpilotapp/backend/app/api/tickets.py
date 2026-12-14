from typing import Literal
from fastapi import APIRouter, Depends, HTTPException, Query, status
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field
from app.core.security import require_internal_or_staff, require_internal_or_admin
from app.db.pool import pool
from app.services import emailer

# A person may only move a ticket between these. 'resolved_by_ai', 'waiting_for_approval' and
# 'waiting_for_agent' are set by the system itself, so the AI Performance numbers can never be
# inflated (or a ticket stranded without an approval row) by a manual click.
MANUAL_STATUSES = ("open", "needs_human", "waiting_for_customer", "closed")

router = APIRouter(prefix="/tickets", tags=["tickets"])


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")

class TicketCreate(BaseModel):
    source: Literal["chat", "stripe_event"] = "chat"
    customer_ref: str | None = None
    use_case: Literal["duplicate_charge", "cancellation", "failed_payment", "refund", "dispute", "unknown"] | None = None

class TicketReplyIn(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    new_status: Literal["open", "needs_human", "waiting_for_customer", "closed"] | None = None

class TicketStatusIn(BaseModel):
    status: Literal["open", "needs_human", "waiting_for_customer", "closed"]

class FlagWrongIn(BaseModel):
    reason: str = Field(min_length=2, max_length=1000)

@router.post("")
def create_ticket(body: TicketCreate, _: dict = Depends(require_internal_or_admin)):
    with pool.connection() as conn:
        ticket = conn.execute(
            "insert into tickets (source, customer_ref, use_case) values(%s, %s, %s) returning *",
            (body.source, body.customer_ref, body.use_case),
        ).fetchone()
        conn.execute(
            "insert into ticket_events(ticket_id, kind, actor) values(%s, 'ticket_created', 'system')",
            (ticket["id"],),
        )
    return ticket


@router.get("")
def list_tickets(
    status: str | None = None,
    use_case: str | None = None,
    q: str | None = None,
    limit: int = Query(default=100, le=500),
    offset: int = Query(default=0, ge=0),
    _: dict = Depends(require_internal_or_staff),
):
    with pool.connection() as conn:
        filters = ["1=1"]
        params = []

        if status and status != "all":
            filters.append("t.status = %s")
            params.append(status)

        if use_case and use_case != "all":
            filters.append("t.use_case = %s")
            params.append(use_case)

        if q and q.strip():
            query_str = f"%{_escape_like(q.strip().lower())}%"
            filters.append(
                r"(cast(t.id as text) like %s escape '\' "
                r"or lower(coalesce(c.email, '')) like %s escape '\' "
                r"or lower(coalesce(t.customer_ref, '')) like %s escape '\' "
                r"or lower(coalesce(t.stripe_customer_id, '')) like %s escape '\')"
            )
            params.extend([query_str, query_str, query_str, query_str])

        where_clause = " and ".join(filters)
        sql = f"""
            select t.*,
                   c.email as customer_email,
                   su.name as agent_name,
                   (select content from messages where ticket_id = t.id order by id desc limit 1) as last_message,
                   (select created_at from messages where ticket_id = t.id order by id desc limit 1) as last_message_at
            from tickets t
            left join customers c on t.customer_id = c.id
            left join staff_users su on t.assigned_agent_id = su.id
            where {where_clause}
            order by t.created_at desc
            limit %s offset %s
        """
        params.extend([limit, offset])
        rows = conn.execute(sql, tuple(params)).fetchall()

    return [dict(r) for r in rows]

@router.get("/{ticket_id}")
def get_ticket(ticket_id: int, _: dict = Depends(require_internal_or_staff)):
    with pool.connection() as conn:
        t = conn.execute(
            """
            select t.*,
                   c.email as customer_email,
                   c.cloudnotes_user_id,
                   su.name as agent_name,
                   su.email as agent_email
            from tickets t
            left join customers c on t.customer_id = c.id
            left join staff_users su on t.assigned_agent_id = su.id
            where t.id = %s
            """,
            (ticket_id,),
        ).fetchone()

        if not t:
            raise HTTPException(status_code=404, detail="Ticket not found")

        messages = conn.execute(
            "select id, sender, sender_name, sender_staff_id, content, created_at from messages where ticket_id = %s order by id asc",
            (ticket_id,),
        ).fetchall()

        events = conn.execute(
            "select id, kind, actor, data, created_at from ticket_events where ticket_id = %s order by id asc",
            (ticket_id,),
        ).fetchall()

        actions_list = conn.execute(
            "select * from actions where ticket_id = %s order by id asc",
            (ticket_id,),
        ).fetchall()

        approvals_list = conn.execute(
            """
            select a.*, su.name as decided_by_name, su.email as decided_by_email
            from approvals a
            left join staff_users su on a.decided_by = su.id
            where a.ticket_id = %s
               or (a.evidence->'linked_ticket_ids') @> to_jsonb(%s::int)
            order by a.id asc
            """,
            (ticket_id, ticket_id),
        ).fetchall()

        return {
            "ticket": dict(t),
            "messages": [dict(m) for m in messages],
            "events": [dict(e) for e in events],
            "actions": [dict(a) for a in actions_list],
            "approvals": [{k: v for k, v in dict(ap).items() if k != "token_hash"} for ap in approvals_list],
        }

@router.post("/{ticket_id}/reply")
def reply_to_ticket(ticket_id: int, body: TicketReplyIn, auth: dict = Depends(require_internal_or_staff)):
    user = auth.get("user") or {}
    role = user.get("role")
    
    # Bug 2 fix: Viewers cannot reply
    if auth.get("type") == "staff" and role not in ("agent", "admin"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied. Only agents and admins can reply to tickets.")

    is_staff = auth.get("type") == "staff"
    agent_id = user.get("id") if is_staff else None
    agent_name = (user.get("name") or "Support Agent") if is_staff else "Support System"
    actor_label = f"human:{agent_id}" if agent_id is not None else "system:internal"

    email_job = None
    with pool.connection() as conn:
        t = conn.execute("select id, status, customer_id, assigned_agent_id from tickets where id = %s", (ticket_id,)).fetchone()
        if not t:
            raise HTTPException(status_code=404, detail="Ticket not found")

        # Bug 3 fix: If assigned to another agent, non-admin cannot send replies
        if is_staff and t["assigned_agent_id"] and t["assigned_agent_id"] != agent_id and role != "admin":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Ticket is assigned to another agent.")

        msg_row = conn.execute(
            "insert into messages (ticket_id, sender, sender_name, sender_staff_id, content) "
            "values (%s, 'agent', %s, %s, %s) returning id",
            (ticket_id, agent_name, agent_id, body.message),
        ).fetchone()

        # The customer may have closed the chat (ticket saved, "someone will email you"). A reply that
        # only lives in the chat would never reach them, so queued tickets also get an email.
        if t["status"] in ("needs_human", "waiting_for_customer") and t["customer_id"]:
            cust = conn.execute("select email from customers where id = %s", (t["customer_id"],)).fetchone()
            if cust and cust.get("email"):
                email_job = {
                    "dedupe_key": f"agent_reply:{ticket_id}:{msg_row['id']}",
                    "to_email": cust["email"],
                    "subject": f"Reply from CloudNotes Support on ticket #{ticket_id}",
                    "text": f"{body.message}\n\nTicket #{ticket_id}\nCloudNotes Support",
                    "ticket_id": ticket_id,
                }

        conn.execute(
            "insert into ticket_events (ticket_id, kind, actor, data) values (%s, 'agent_reply', %s, %s)",
            (ticket_id, actor_label, Jsonb({"agent_name": agent_name, "message": body.message})),
        )

        # An open approval request must stay visible as "waiting for approval" unless the agent says otherwise.
        default_status = t["status"] if t["status"] == "waiting_for_approval" else "waiting_for_customer"
        next_status = body.new_status or default_status
        conn.execute(
            "update tickets set status = %s, assigned_agent_id = coalesce(assigned_agent_id, %s), "
            "resolved_by = case when %s = 'closed' then coalesce(resolved_by, 'human') else resolved_by end, "
            "updated_at = now() where id = %s",
            (next_status, agent_id, next_status, ticket_id),
        )

    if email_job:
        emailer.send_once(pool, **email_job)

    return {"ok": True, "ticket_id": ticket_id, "status": next_status}

@router.post("/{ticket_id}/takeover")
def takeover_ticket(ticket_id: int, auth: dict = Depends(require_internal_or_staff)):
    user = auth.get("user") or {}
    role = user.get("role")

    # Bug 2 fix: Viewers cannot takeover
    if auth.get("type") == "staff" and role not in ("agent", "admin"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied. Only agents and admins can takeover tickets.")

    is_staff = auth.get("type") == "staff"
    agent_id = user.get("id") if is_staff else None
    agent_name = (user.get("name") or "Support Agent") if is_staff else "Support System"
    actor_label = f"human:{agent_id}" if agent_id is not None else "system:internal"

    with pool.connection() as conn:
        t = conn.execute(
            "select t.id, t.status, t.assigned_agent_id, su.name as previous_agent_name "
            "from tickets t left join staff_users su on t.assigned_agent_id = su.id where t.id = %s",
            (ticket_id,),
        ).fetchone()
        if not t:
            raise HTTPException(status_code=404, detail="Ticket not found")

        prev_agent_id = t.get("assigned_agent_id")
        prev_agent_name = t.get("previous_agent_name")
        if is_staff and prev_agent_id and prev_agent_id != agent_id and role != "admin":
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This ticket is already being handled by another agent.")

        updated = conn.execute(
            "update tickets set assigned_agent_id = coalesce(%s, assigned_agent_id), status = 'open', updated_at = now() "
            "where id = %s and (assigned_agent_id is null or assigned_agent_id = %s or %s = 'admin' or %s = 'internal') returning id",
            (agent_id, ticket_id, agent_id, role or "", auth.get("type") or ""),
        ).fetchone()
        if not updated:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This ticket is already being handled by another agent.")

        if prev_agent_id and prev_agent_id != agent_id:
            prev_label = prev_agent_name or f"Agent #{prev_agent_id}"
            sys_msg = f"Taken over from {prev_label} by {agent_name}."
        else:
            sys_msg = f"{agent_name} took over this ticket."

        conn.execute(
            "insert into messages (ticket_id, sender, content) values (%s, 'system', %s)",
            (ticket_id, sys_msg),
        )

        event_data = {"agent_id": agent_id, "agent_name": agent_name}
        if prev_agent_id and prev_agent_id != agent_id:
            event_data["previous_agent_id"] = prev_agent_id
            event_data["previous_agent_name"] = prev_agent_name or f"Agent #{prev_agent_id}"

        conn.execute(
            "insert into ticket_events (ticket_id, kind, actor, data) values (%s, 'ticket_takeover', %s, %s)",
            (ticket_id, actor_label, Jsonb(event_data)),
        )

    return {"ok": True, "ticket_id": ticket_id, "assigned_agent_id": agent_id, "agent_name": agent_name}

@router.post("/{ticket_id}/status")
def change_ticket_status(ticket_id: int, body: TicketStatusIn, auth: dict = Depends(require_internal_or_staff)):
    user = auth.get("user") or {}
    role = user.get("role")

    # Bug 2 fix: Viewers cannot change status
    if auth.get("type") == "staff" and role not in ("agent", "admin", "approver"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied. Viewers cannot change ticket status.")

    staff_id = user.get("id", 1)

    with pool.connection() as conn:
        t = conn.execute("select id, status from tickets where id = %s", (ticket_id,)).fetchone()
        if not t:
            raise HTTPException(status_code=404, detail="Ticket not found")

        conn.execute(
            "update tickets set status = %s, "
            "resolved_by = case when %s = 'closed' then coalesce(resolved_by, 'human') else resolved_by end, "
            "updated_at = now() where id = %s",
            (body.status, body.status, ticket_id),
        )

        conn.execute(
            "insert into ticket_events (ticket_id, kind, actor, data) values (%s, 'status_changed', %s, %s)",
            (ticket_id, f"human:{staff_id}", Jsonb({"old_status": t["status"], "new_status": body.status})),
        )

    return {"ok": True, "ticket_id": ticket_id, "status": body.status}

@router.post("/{ticket_id}/flag-wrong")
def flag_ticket_wrong(ticket_id: int, body: FlagWrongIn, auth: dict = Depends(require_internal_or_staff)):
    user = auth.get("user") or {}
    role = user.get("role")

    # Bug 2 fix: Viewers cannot flag decisions
    if auth.get("type") == "staff" and role not in ("agent", "admin", "approver"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied. Viewers cannot flag decisions.")

    staff_id = user.get("id", 1)

    with pool.connection() as conn:
        t = conn.execute("select id from tickets where id = %s", (ticket_id,)).fetchone()
        if not t:
            raise HTTPException(status_code=404, detail="Ticket not found")

        conn.execute(
            "update tickets set flagged_wrong = true where id = %s",
            (ticket_id,),
        )

        conn.execute(
            "insert into ticket_events (ticket_id, kind, actor, data) values (%s, 'decision_flagged_wrong', %s, %s)",
            (ticket_id, f"human:{staff_id}", Jsonb({"reason": body.reason})),
        )

    return {"ok": True, "ticket_id": ticket_id, "flagged_wrong": True}

