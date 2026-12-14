"""Orchestrator connecting the full support chat lifecycle:
message -> understand -> Stripe facts -> policy rules -> action / approval / hand-off -> honest reply.

This generator emits 'status' progress events while working and a final 'reply' event.
Customer identity always comes from the verified ticket/session customer_ref, never message text.
"""
import logging
import re
from contextlib import nullcontext
from typing import Iterator

from psycopg.types.json import Jsonb

from app.core.config import settings
from app.db.pool import pool
from app.domain.decisions import Outcome
from app.domain.facts import ChargeFacts
from app.domain.guards import always_human_kind
from app.domain.policy import decide_always_human, decide_cancellation
from app.services import actions, audit, email_templates, emailer, limits, replies
from app.services.actions import _log
from app.services.general import general_answer
from app.services.limits import load_history, load_limits
from app.services.orchestrator_approvals import APPROVAL_HOURS, _request_approval
from app.services.orchestrator_flows import (
    _answer_general,
    _handle_reactivation,
    _handle_refund,
)
from app.services.planner import PRIORITY, plan_refund, route
from app.services.stripe_facts import (
    CustomerNotLinked,
    fetch_account_summary,
    fetch_charge_facts,
    get_stripe_customer_id,
)
from app.services.understand import (
    detect_immediate_cancel,
    detect_period_end_cancel,
    extract_requested_amount_cents,
    forced_handoff_reason,
    understand,
)

log = logging.getLogger(__name__)

HELD = ("waiting_for_approval", "needs_human", "waiting_for_agent")   # Currently held by staff
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def _extract_emails(text: str) -> list[str]:
    seen: list[str] = []
    for match in _EMAIL_RE.findall(text or ""):
        norm = match.strip().lower()
        if norm and norm not in seen:
            seen.append(norm)
    return seen


def _resolve_verified_email(customer_ref: str | None, session_email: str | None) -> str | None:
    if session_email and session_email.strip():
        return session_email.strip().lower()
    if not customer_ref:
        return None
    try:
        with pool.connection() as conn:
            row = conn.execute(
                "select email from customers where cloudnotes_user_id = %s::uuid",
                (customer_ref,),
            ).fetchone()
            if row and row.get("email"):
                return str(row["email"]).strip().lower()
    except Exception:
        pass
    return None


def _status(text: str) -> dict:
    return {"type": "status", "text": text}


def _end(
    ticket_id: int,
    text: str,
    status: str,
    card: dict | None = None,
    *,
    conn=None,
    defer_email_jobs: list[dict] | None = None,
    **cols,
) -> dict:
    """Persists the AI reply and ticket status atomically, then sends customer emails outside the DB connection."""
    email_job = None
    cm = nullcontext(conn) if conn is not None else pool.connection()
    with cm as c:
        msg_id = c.execute(
            "insert into messages (ticket_id, sender, content) values (%s, 'ai', %s) returning id",
            (ticket_id, text),
        ).fetchone()["id"]
        _log(c, ticket_id, "ai_reply", "ai",
             {"text": text, "ticket_status": status, **{k: v for k, v in cols.items() if v}})
        t = c.execute(
            "update tickets set status=%s, use_case=coalesce(%s, use_case), "
            "resolved_by=coalesce(%s, resolved_by), handoff_reason=coalesce(%s, handoff_reason), "
            "updated_at=case when status='waiting_for_agent' and %s='waiting_for_agent' then updated_at else now() end "
            "where id=%s returning customer_id, customer_ref",
            (status, cols.get("use_case"), cols.get("resolved_by"), cols.get("handoff_reason"), status, ticket_id)).fetchone()

        # Email only on terminal or critical waiting states, never during live chat or waiting_for_agent
        EMAILABLE_STATUSES = {"resolved_by_ai", "needs_human", "waiting_for_customer", "waiting_for_approval"}
        if t and t["customer_id"] and status in EMAILABLE_STATUSES:
            cust = c.execute("select email from customers where id=%s", (t["customer_id"],)).fetchone()
            if cust and cust["email"]:
                tpl = email_templates.for_status(ticket_id, status, text)
                if tpl:
                    subject, body = tpl
                    email_job = {
                        "dedupe_key": f"customer_email:{ticket_id}:{status}",
                        "to_email": cust["email"],
                        "subject": subject,
                        "text": body,
                        "ticket_id": ticket_id,
                    }

    if email_job:
        if defer_email_jobs is not None:
            defer_email_jobs.append(email_job)
        else:
            emailer.send_once(pool, **email_job)

    out = {"type": "reply", "text": text, "ticket_status": status, "message_id": msg_id}
    if card:
        out["card"] = card
    return out


def _handoff(ticket_id: int, reason: str, always_human: str | None = None) -> dict:
    """If an actively online agent is available (heartbeat within 90s), transition to waiting_for_agent.
    Do not announce agent name until agent actually clicks Accept in live console.
    always_human = 'account_deletion' | 'payment_details_change' gives the customer the honest reason."""
    summary_text = reason
    with pool.connection() as conn:
        recent_msgs = conn.execute(
            "select sender, content from messages where ticket_id = %s and sender in ('customer','ai') "
            "order by id desc limit 4",
            (ticket_id,),
        ).fetchall()
        if recent_msgs:
            snippets = [f"{m['sender']}: {str(m['content'])[:90]}" for m in reversed(recent_msgs)]
            summary_text = f"{reason} | Recent: {' / '.join(snippets)}"
        _log(conn, ticket_id, "handoff_summary", "ai", {
            "reason": reason,
            "always_human": always_human,
            "summary": summary_text[:500],
        })
        # Prioritize online agents first; fall back to available admins only when no agent is online.
        online = conn.execute(
            "select id, name from staff_users "
            "where role in ('agent', 'admin') and availability = 'available' "
            "and last_seen_at is not null and last_seen_at > now() - interval '90 seconds' "
            "order by case when role = 'agent' then 0 else 1 end, last_seen_at desc limit 1"
        ).fetchone()

    if online:
        msg = "Connecting you to an agent from our support team. Please hold on..."
        card = {
            "kind": "handoff_status",
            "title": "Transferring to Live Agent",
            "ticket_id": ticket_id,
            "status": "waiting_for_agent",
            "detail": "Your full conversation history and account context have been shared.",
        }
        return _end(ticket_id, msg, "waiting_for_agent", card=card, handoff_reason=reason)

    offline_text = replies.always_human(always_human, ticket_id) if always_human else replies.handoff(ticket_id)
    card = {
        "kind": "handoff_status",
        "title": "Support Ticket Escalated",
        "ticket_id": ticket_id,
        "status": "needs_human",
        "detail": "Saved with full conversation history. Our team will respond via email.",
    }
    return _end(ticket_id, offline_text, "needs_human", card=card, handoff_reason=reason)


def _save_understanding(ticket_id: int, data: dict) -> None:
    with pool.connection() as conn:
        conn.execute("update tickets set ai_understanding=%s, updated_at=now() where id=%s", (Jsonb(data), ticket_id))
        _log(conn, ticket_id, "understanding", "ai", data)


def run(ticket_id: int, session_email: str | None = None) -> Iterator[dict]:
    """Entry point for ticket orchestration; always falls back honestly to needs_human on unexpected errors."""
    try:
        yield from _run(ticket_id, session_email=session_email)
    except Exception:
        log.exception("orchestrator failed for ticket %s", ticket_id)
        try:
            yield _end(ticket_id, replies.system_error(ticket_id), "needs_human", handoff_reason="system error")
        except Exception:
            log.exception("could not even record the error for ticket %s", ticket_id)
            yield {"type": "reply", "text": replies.system_error(ticket_id), "ticket_status": "needs_human"}


def _load_prior_chat_history(conn, customer_ref: str | None, ticket_id: int, limit: int = 6) -> list[dict]:
    """Loads up to `limit` recent messages from this customer's earlier chat tickets
    so starting a new chat after sign-out still remembers prior conversation context."""
    if not customer_ref or limit <= 0:
        return []
    rows = conn.execute(
        """
        select m.sender, m.content
        from messages m
        join tickets t on t.id = m.ticket_id
        where t.customer_ref = %s
          and t.source = 'chat'
          and t.id < %s
          and m.sender in ('customer', 'ai', 'agent')
        order by m.id desc
        limit %s
        """,
        (customer_ref, ticket_id, limit),
    ).fetchall()
    return list(reversed(rows))


def _run(ticket_id: int, session_email: str | None = None) -> Iterator[dict]:
    agent_offline_release = False
    with pool.connection() as conn:
        t = conn.execute(
            "select t.id, t.status, t.customer_ref, t.assigned_agent_id, t.handoff_reason, "
            "coalesce((select ai_enabled from settings where id=1), true) as ai_enabled "
            "from tickets t where t.id=%s",
            (ticket_id,),
        ).fetchone()
        ai_enabled = bool(t.get("ai_enabled", True))
        msgs = conn.execute("select sender, content from messages where ticket_id=%s order by id", (ticket_id,)).fetchall()
        prior_unclear = conn.execute(
            "select count(*) as n from ticket_events where ticket_id=%s and kind='unclear_try' "
            "and id > coalesce((select max(id) from ticket_events where ticket_id=%s and kind='understood'), 0)",
            (ticket_id, ticket_id)).fetchone()["n"]

        if t.get("assigned_agent_id") is not None:
            agent = conn.execute(
                "select id, availability, last_seen_at from staff_users where id=%s "
                "and last_seen_at is not null "
                "and last_seen_at > now() - interval '10 minutes'",
                (t["assigned_agent_id"],),
            ).fetchone()
            if agent:
                # Active human agent is handling this ticket; keep assignment and let AI stay silent
                conn.execute("update tickets set updated_at = now() where id = %s", (ticket_id,))
                yield {"type": "done", "ticket_status": t["status"]}
                return
            # Assigned agent has been offline for >10 minutes -> release ticket so customer isn't stranded
            conn.execute("update tickets set assigned_agent_id = null, updated_at = now() where id = %s", (ticket_id,))
            _log(conn, ticket_id, "agent_offline_release", "system", {"previous_agent_id": t["assigned_agent_id"]})
            agent_offline_release = True

        # If this ticket was queued only because AI was switched OFF (and no human agent claimed it),
        # resume normal AI handling as soon as AI is switched back ON.
        if (
            ai_enabled
            and not agent_offline_release
            and t.get("assigned_agent_id") is None
            and t["status"] in ("waiting_for_agent", "needs_human")
            and t.get("handoff_reason") == "AI is switched off by admin"
        ):
            conn.execute(
                "update tickets set status='open', handoff_reason=null, updated_at=now() where id=%s",
                (ticket_id,),
            )
            _log(conn, ticket_id, "ai_resumed", "system", {"previous_status": t["status"]})
            t = {**t, "status": "open", "handoff_reason": None}

        current_history = msgs[:-1]
        prior_history = []
        if not agent_offline_release and len(current_history) < 6 and t.get("customer_ref"):
            prior_history = _load_prior_chat_history(
                conn, t["customer_ref"], ticket_id, limit=6 - len(current_history)
            )

    if agent_offline_release:
        yield _handoff(ticket_id, "Previously assigned agent went offline")
        return

    history = prior_history + current_history

    # Ticket already held by staff: answer general questions only when AI is enabled, else restate honest status
    precomputed_u = None
    if t["status"] in HELD:
        if not ai_enabled or t["status"] == "waiting_for_approval":
            yield _end(ticket_id, replies.held(t["status"], ticket_id), t["status"])
            return
        held_text = msgs[-1]["content"]
        if t["status"] == "needs_human" and t.get("assigned_agent_id") is None:
            if forced_handoff_reason(held_text) is None and always_human_kind(held_text) is None:
                hu = understand(history, held_text)
                if not getattr(hu, "llm_unavailable", False):
                    hroute = route(hu, 0)
                    if hroute.kind == "answer":
                        yield from _answer_general(
                            ticket_id, held_text, t["status"], history, t.get("customer_ref"),
                            include_account=("general_question" in hu.intents),
                        )
                        return
                    if hroute.kind == "handle":
                        # Unassigned needs_human ticket (e.g. previous agent timeout) receiving a new
                        # self-service/approval-eligible billing request should be evaluated normally.
                        precomputed_u = hu
                    else:
                        yield _end(ticket_id, replies.held(t["status"], ticket_id), t["status"])
                        return
                else:
                    yield _end(ticket_id, replies.held(t["status"], ticket_id), t["status"])
                    return
            else:
                yield _end(ticket_id, replies.held(t["status"], ticket_id), t["status"])
                return
        elif forced_handoff_reason(held_text) is None:
            hu = understand(history, held_text)
            if not getattr(hu, "llm_unavailable", False) and route(hu, 0).kind == "answer":
                yield from _answer_general(
                    ticket_id, held_text, t["status"], history, t.get("customer_ref"),
                    include_account=("general_question" in hu.intents),
                )
                return
            yield _end(ticket_id, replies.held(t["status"], ticket_id), t["status"])
            return

    text = msgs[-1]["content"]

    inj_pattern = audit.contains_prompt_injection(text)
    if inj_pattern:
        with pool.connection() as conn:
            _log(conn, ticket_id, "prompt_injection_detected", "system", {"pattern": inj_pattern})
        audit.record_audit(
            pool,
            actor_type="customer",
            actor_id=t.get("customer_ref"),
            actor_email=session_email,
            action="prompt_injection_attempt",
            ticket_id=ticket_id,
            status="flagged",
            details={"pattern": inj_pattern},
        )
        audit.create_security_alert(
            pool,
            kind="prompt_injection",
            severity="high",
            actor_ref=session_email or str(t.get("customer_ref") or ticket_id),
            ticket_id=ticket_id,
            summary=f"Possible prompt injection/policy bypass attempt detected on Ticket #{ticket_id}",
            details={"pattern": inj_pattern},
        )

    # Emergency AI Kill Switch: when AI is switched OFF, never invoke the LLM, never emit
    # confirmation cards, and never auto-resolve/decline — hand off straight to human support.
    if not ai_enabled:
        with pool.connection() as conn:
            _log(conn, ticket_id, "ai_switched_off", "system", {"reason": "Emergency AI Kill Switch is OFF"})
        yield _handoff(ticket_id, "AI is switched off by admin")
        return

    # Explicit hand-off phrases bypass the LLM
    forced = forced_handoff_reason(text)
    if forced:
        _save_understanding(ticket_id, {"forced_handoff": forced})
        yield _handoff(ticket_id, forced)
        return

    # Account deletion, payment-details changes, "refund to another card": always a person.
    # Checked in plain code BEFORE the LLM, so a clever message can never talk its way past it.
    human_kind = always_human_kind(text)
    if human_kind:
        decision = decide_always_human(human_kind)
        _save_understanding(ticket_id, {"always_human": human_kind})
        with pool.connection() as conn:
            _log(conn, ticket_id, "rule_decision", "system", {
                "intent": human_kind, "plan": "human_only", "charge_id": None,
                "outcome": decision.outcome.value, "rule": decision.rule,
                "reason": decision.reason, "amount_cents": 0})
        yield _handoff(ticket_id, f"{human_kind.replace('_', ' ')}: always handled by a human", always_human=human_kind)
        return

    if precomputed_u is not None:
        u = precomputed_u
    else:
        yield _status("Reading your message…")
        u = understand(history, text)
    claimed_emails = _extract_emails(text)
    if claimed_emails or getattr(u, "asks_about_other_account", False):
        verified_email = _resolve_verified_email(t.get("customer_ref"), session_email)
        if claimed_emails and verified_email and all(e == verified_email for e in claimed_emails):
            # Customer mentioned their OWN verified session email -> answer from their own session account
            u = u.model_copy(update={"asks_about_other_account": False})
            if not any(i in PRIORITY for i in u.intents):
                u = u.model_copy(update={"intents": ["general_question"]})
        elif claimed_emails and (not verified_email or any(e != verified_email for e in claimed_emails)):
            # Customer mentioned a different (or unverified) email -> treat as other-account attempt
            u = u.model_copy(update={"asks_about_other_account": True})
    else:
        verified_email = None

    _save_understanding(ticket_id, u.model_dump())

    r = route(u, prior_unclear)
    if r.kind != "ask":
        with pool.connection() as conn:
            _log(conn, ticket_id, "understood", "ai", {"kind": r.kind})
    if r.kind == "handoff":
        yield _handoff(ticket_id, r.reason)
    elif r.kind == "refuse_other_account":
        # If no external email was explicitly named, check if we already asked them to clarify own vs other account
        already_clarified = False
        if not claimed_emails:
            with pool.connection() as conn:
                already_clarified = bool(
                    conn.execute(
                        "select 1 from ticket_events where ticket_id = %s and kind = 'clarify_account_scope' limit 1",
                        (ticket_id,),
                    ).fetchone()
                )
                if not already_clarified:
                    _log(
                        conn,
                        ticket_id,
                        "clarify_account_scope",
                        "system",
                        {"verified_session_email": verified_email, "customer_message": text[:300]},
                    )

        if not claimed_emails and not already_clarified:
            yield _end(
                ticket_id,
                "I can only check billing and payment details for the account you're currently signed in with, "
                "never someone else's. Could you clarify—are you asking about your own signed-in account, "
                "or another person's account?",
                "open",
            )
            return

        suspicious_reason = "suspicious_attempt / impersonation: customer asked for another account's data"
        with pool.connection() as conn:
            _log(
                conn,
                ticket_id,
                "impersonation_attempt",
                "system",
                {
                    "reason": "suspicious_attempt / impersonation",
                    "handoff_reason": "customer asked for another account's data",
                    "claimed_emails": claimed_emails,
                    "verified_session_email": verified_email,
                    "verification_status": "unverified",
                    "lookup_performed": False,
                },
            )
        audit.record_audit(
            pool,
            actor_type="customer",
            actor_id=t.get("customer_ref"),
            actor_email=verified_email,
            action="cross_customer_access_attempt",
            ticket_id=ticket_id,
            status="denied",
            details={"claimed_emails": claimed_emails, "verified_session_email": verified_email},
        )
        audit.create_security_alert(
            pool,
            kind="cross_customer_access",
            severity="high",
            actor_ref=verified_email or str(t.get("customer_ref") or ticket_id),
            ticket_id=ticket_id,
            summary=f"Cross-customer access / impersonation attempt on Ticket #{ticket_id}",
            details={"claimed_emails": claimed_emails, "verified_session_email": verified_email},
        )
        refusal_msg = (
            "I can only access billing and payment details for the account you are currently signed in with, "
            "not for any other email address or someone else's account. "
            + ("No lookup was performed for that email. " if claimed_emails else "No lookup was performed. ")
            + "Please ask about your own account, or sign in with that account directly."
        )
        yield _end(
            ticket_id,
            refusal_msg,
            "open",
            handoff_reason=suspicious_reason,
        )
    elif r.kind == "ask":
        with pool.connection() as conn:
            _log(conn, ticket_id, "unclear_try", "ai", {"question": r.question})
        yield _end(ticket_id, replies.ask_question(r.question, text), "open")
    elif r.kind == "unsupported":
        yield _end(ticket_id, replies.not_automatic_yet(ticket_id), "needs_human",
                   use_case=r.use_case, handoff_reason=f"{r.intent} is not handled automatically yet")
    elif r.kind == "answer":
        yield from _answer_general(
            ticket_id, text, t["status"], history, t.get("customer_ref"),
            include_account=("general_question" in u.intents),
        )
    elif r.intent == "reactivate_subscription":
        yield from _handle_reactivation(ticket_id, t["customer_ref"], r, u)
    else:
        yield from _handle_refund(ticket_id, t["customer_ref"], r, u, customer_reason=text)


__all__ = [
    "APPROVAL_HOURS",
    "HELD",
    "ChargeFacts",
    "CustomerNotLinked",
    "Outcome",
    "actions",
    "audit",
    "decide_always_human",
    "decide_cancellation",
    "detect_immediate_cancel",
    "detect_period_end_cancel",
    "emailer",
    "extract_requested_amount_cents",
    "fetch_account_summary",
    "fetch_charge_facts",
    "forced_handoff_reason",
    "general_answer",
    "get_stripe_customer_id",
    "limits",
    "load_history",
    "load_limits",
    "plan_refund",
    "pool",
    "replies",
    "route",
    "run",
    "settings",
    "understand",
    "_answer_general",
    "_end",
    "_extract_emails",
    "_handle_reactivation",
    "_handle_refund",
    "_handoff",
    "_load_prior_chat_history",
    "_log",
    "_request_approval",
    "_resolve_verified_email",
    "_run",
    "_save_understanding",
    "_status",
]
