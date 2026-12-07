"""Orchestrator: chat ka poora safar jodta hai.
message -> samjho -> Stripe se facts -> rules -> action / approval / hand-off -> sachcha jawab.

Ye generator hai: kaam karte hue 'status' events deta hai ("Checking your payments...")
aur aakhir me ek 'reply' event. Customer ko jo bhi dikhta hai wo replies.py se aata hai.
Identity ticket ki customer_ref se aati hai (login se bani), customer ke text se kabhi nahi.
"""
import hashlib
import logging
import re
import secrets
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from typing import Iterator

import stripe
from psycopg.types.json import Jsonb

from app.core.config import settings
from app.db.pool import pool
from app.domain.decisions import Outcome
from app.domain.facts import ChargeFacts
from app.domain.guards import always_human_kind
from app.domain.policy import decide_always_human, decide_cancellation
from app.services import actions, audit, email_templates, emailer, limits, replies
from app.services.actions import _log
from app.services.limits import load_history, load_limits
from app.services.planner import PRIORITY, plan_refund, route
from app.services.stripe_facts import CustomerNotLinked, fetch_account_summary, fetch_charge_facts, get_stripe_customer_id
from app.services.understand import (
    detect_immediate_cancel,
    detect_period_end_cancel,
    extract_requested_amount_cents,
    forced_handoff_reason,
    understand,
)
from app.services.general import general_answer

log = logging.getLogger(__name__)

HELD = ("waiting_for_approval", "needs_human", "waiting_for_agent")   # kisi insaan ke paas
APPROVAL_HOURS = 48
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


# ---------- chhote helpers ----------

def _status(text: str) -> dict:
    return {"type": "status", "text": text}


def _end(ticket_id: int, text: str, status: str, card: dict | None = None, *, conn=None, defer_email_jobs: list[dict] | None = None, **cols) -> dict:
    """Jawab ko DB me likhta hai aur ticket ka status badalta hai, ek hi transaction me.
    Email connection release karne ke baad bhejta hai (pool deadlock se bachav)."""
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


def _request_approval(
    ticket_id,
    charge,
    amount_cents,
    use_case,
    rule,
    reason,
    is_dup,
    also,
    action_type="refund",
    mode=None,
    *,
    customer_id: int | None = None,
    customer_ref: str | None = None,
    requested_amount_cents: int | None = None,
    customer_reason: str | None = None,
) -> dict:
    """Generates approval with per-approver unique tokens, links duplicate-ticket requests to the existing
    pending approval, resolves approvers dynamically, and sends emails outside the DB connection."""
    charge_id = charge.charge_id if charge else None
    if action_type == "refund" and (not charge_id or not isinstance(amount_cents, int) or amount_cents <= 0):
        with pool.connection() as conn:
            _log(
                conn,
                ticket_id,
                "approval_error",
                "system",
                {
                    "error": "Cannot create refund approval without a valid verified Stripe charge and positive amount",
                    "charge_id": charge_id,
                    "amount_cents": amount_cents,
                },
            )
        return _end(
            ticket_id,
            f"I couldn't verify an eligible Stripe payment for this refund request, so I've handed ticket #{ticket_id} over to our support team to check directly.",
            "needs_human",
            use_case=use_case,
            handoff_reason="Missing verified Stripe charge or positive refund amount for approval",
        )

    evidence = {"charge_id": charge_id, "amount_cents": amount_cents, "rule": rule, "reason": reason, "conversation_id": ticket_id}
    if customer_id is not None:
        evidence["customer_id"] = customer_id
    if customer_ref is not None:
        evidence["customer_ref"] = customer_ref
    if isinstance(requested_amount_cents, int) and requested_amount_cents > 0:
        evidence["requested_amount_cents"] = requested_amount_cents
    if customer_reason:
        evidence["customer_reason"] = str(customer_reason)[:300]
    if charge is not None:
        orig_amt = getattr(charge, "amount_cents", None)
        prev_ref = getattr(charge, "refunded_cents", None)
        if isinstance(orig_amt, int) and not isinstance(orig_amt, bool):
            evidence["original_charge_amount_cents"] = orig_amt
        if isinstance(prev_ref, int) and not isinstance(prev_ref, bool):
            evidence["previously_refunded_cents"] = prev_ref
    if mode:
        evidence["mode"] = mode

    if action_type == "cancel_subscription" and mode == "reactivate":
        suggestion = f"Reactivate subscription (remove scheduled cancellation, {rule}): {reason}"
    elif action_type == "cancel_subscription":
        suggestion = f"Cancel subscription ({rule}): {reason}"
    else:
        suggestion = f"Refund {replies.money(amount_cents)} ({rule}): {reason}"

    email_jobs: list[dict] = []
    with pool.connection() as conn:
        stg = conn.execute("select approver_emails from settings where id=1").fetchone()
        approver_emails: list[str] = []
        if stg and stg.get("approver_emails"):
            approver_emails = [e.strip() for e in stg["approver_emails"] if e and e.strip()]

        if not approver_emails:
            approvers = conn.execute(
                "select email from staff_users where role = 'approver' order by id asc"
            ).fetchall()
            approver_emails = [a["email"].strip() for a in approvers if a.get("email")]

        if not approver_emails:
            admins = conn.execute(
                "select email from staff_users where role = 'admin' order by id asc"
            ).fetchall()
            approver_emails = [a["email"].strip() for a in admins if a.get("email")]

        if not approver_emails:
            _log(conn, ticket_id, "approval_error", "system",
                 {"error": "No approver or admin accounts configured in system"})
            return _end(
                ticket_id,
                "Your request requires supervisor approval, but no active approvers are currently configured in SupportPilot. I have transferred this ticket to our senior operations team to assist you directly.",
                "needs_human",
                use_case=use_case,
                handoff_reason="No approvers configured in system",
            )

        primary_approver = approver_emails[0]
        evidence["approver_emails"] = approver_emails
        evidence["approver_email"] = primary_approver
        evidence["linked_ticket_ids"] = [ticket_id]

        # Random non-shared placeholder hash on approvals row; real per-approver tokens live in approval_tokens
        placeholder_hash = hashlib.sha256(secrets.token_bytes(32)).hexdigest()

        if charge_id:
            conn.execute(
                "update approvals set status = 'expired' "
                "where stripe_charge_id = %s and action_type = %s and status = 'pending' and expires_at < now()",
                (charge_id, action_type),
            )

        row = conn.execute(
            "insert into approvals (ticket_id, action_type, stripe_charge_id, amount_cents, evidence, "
            "ai_suggestion, token_hash, approver_email, expires_at) "
            "values (%s, %s, %s, %s, %s, %s, %s, %s, now() + make_interval(hours => %s)) "
            "on conflict (stripe_charge_id, action_type) "
            "where status='pending' and stripe_charge_id is not null do nothing returning id",
            (ticket_id, action_type, charge_id, amount_cents, Jsonb(evidence),
             suggestion, placeholder_hash, primary_approver, APPROVAL_HOURS),
        ).fetchone()
        is_new = row is not None
        if not is_new:
            row = conn.execute(
                "select id, evidence from approvals where stripe_charge_id=%s and action_type=%s and status='pending'",
                (charge_id, action_type),
            ).fetchone()
            existing_ev = dict(row.get("evidence") or {})
            linked = list(existing_ev.get("linked_ticket_ids") or [])
            if ticket_id not in linked:
                linked.append(ticket_id)
            existing_ev["linked_ticket_ids"] = linked
            conn.execute(
                "update approvals set approver_email = coalesce(approver_email, %s), evidence = %s where id = %s",
                (primary_approver, Jsonb(existing_ev), row["id"]),
            )

        approval_id = row["id"]

        # Create a distinct token per approver so we always know exactly who decided and forwarded emails aren't misattributed
        per_approver_tokens: list[tuple[str, str]] = []
        for target_email in approver_emails:
            raw_tok = secrets.token_urlsafe(32)
            tok_hash = hashlib.sha256(raw_tok.encode()).hexdigest()
            conn.execute(
                "insert into approval_tokens (approval_id, approver_email, token_hash) values (%s, %s, %s)",
                (approval_id, target_email, tok_hash),
            )
            per_approver_tokens.append((target_email, raw_tok))

        _log(conn, ticket_id, "approval_requested", "ai",
             {"approval_id": approval_id, "new": is_new, "action_type": action_type, **evidence})

        if action_type == "cancel_subscription" and mode == "reactivate":
            action_label = "Subscription Reactivation"
        elif action_type == "cancel_subscription":
            action_label = "Cancellation"
        else:
            action_label = f"Refund {replies.money(amount_cents)}"
        for target_email, raw_tok in per_approver_tokens:
            approval_link = f"{settings.frontend_url}/approve?token={raw_tok}"
            email_jobs.append({
                "dedupe_key": f"approval_req:{approval_id}:{ticket_id}:{target_email}",
                "to_email": target_email,
                "subject": f"Approval Required: {action_label} for Ticket #{ticket_id}",
                "text": (
                    f"Hello {target_email},\n\nSupportPilot requested approval for {action_label}.\n"
                    f"Rule: {rule}\nReason: {reason}\n\n"
                    f"Click your personal link to review and decide in SupportPilot:\n{approval_link}\n\n"
                    f"This link is unique to your account and expires in 48 hours.\n\nSupportPilot Automated Operations"
                ),
                "ticket_id": ticket_id,
            })

        if action_type == "cancel_subscription":
            text = replies.cancellation_needs_approval(amount_cents, ticket_id, mode=mode) + also
        else:
            text = replies.needs_approval(amount_cents, ticket_id, is_dup) + also
        out = _end(
            ticket_id,
            text,
            "waiting_for_approval",
            use_case=use_case,
            conn=conn,
            defer_email_jobs=email_jobs,
        )

    for job in email_jobs:
        emailer.send_once(pool, **job)

    return out


# ---------- main flow ----------

def run(ticket_id: int, session_email: str | None = None) -> Iterator[dict]:
    """Bahar se yahi bulate hain. Kuch bhi toot jaye to customer ko sach bolte hain:
    'ticket saved, team dekhegi', kabhi 'ho gaya' nahi."""
    try:
        yield from _run(ticket_id, session_email=session_email)
    except Exception:
        log.exception("orchestrator failed for ticket %s", ticket_id)
        try:
            yield _end(ticket_id, replies.system_error(ticket_id), "needs_human", handoff_reason="system error")
        except Exception:
            log.exception("could not even record the error for ticket %s", ticket_id)
            yield {"type": "reply", "text": replies.system_error(ticket_id), "ticket_status": "needs_human"}

def _answer_general(ticket_id: int, text: str, status: str,
                    history: list | None = None, customer_ref: str | None = None,
                    include_account: bool = True) -> Iterator[dict]:
    """Product ka general jawab. Ticket ka status nahi badalta"""
    try:
        account_summary = None
        if include_account:
            with pool.connection() as conn:
                account_summary = fetch_account_summary(conn, customer_ref)
        reply = general_answer(text, history, account_summary)
    except Exception:
        log.exception("general answer failed for ticket %s", ticket_id)
        reply = replies.held(status, ticket_id) if status in HELD else replies.not_automatic_yet(ticket_id)
    yield _end(ticket_id, reply, status)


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
        t = conn.execute("select id, status, customer_ref, assigned_agent_id from tickets where id=%s", (ticket_id,)).fetchone()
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

    # Ticket pehle se insaan ke paas hai: dobara process nahi, bas sach status
    precomputed_u = None
    if t["status"] in HELD:
        if t["status"] == "waiting_for_approval":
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

    # Seedhe hand-off wale shabd: LLM ko bulane ki zarurat nahi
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


def _handle_reactivation(ticket_id: int, user_id: str, r, u=None) -> Iterator[dict]:
    """Handles removing a scheduled subscription cancellation (cancel_at_period_end=False).
    Requires customer confirmation before updating Stripe, and verifies live Stripe state afterwards."""
    with pool.connection() as conn:
        try:
            scid = get_stripe_customer_id(conn, user_id)
        except CustomerNotLinked:
            scid = None
    if scid is None:
        yield _end(ticket_id, replies.not_linked(), "open", use_case="cancellation")
        return

    with pool.connection() as conn:
        conn.execute("update tickets set stripe_customer_id=%s where id=%s and stripe_customer_id is null",
                     (scid, ticket_id))

    also = replies.also_mentioned(r.also) if r.also else ""
    confirmed = bool(getattr(u, "confirmed_reactivation", False)) if u else False

    if not confirmed:
        yield _status("Checking your subscription…")
        try:
            sub_state = actions.verify_subscription_state(scid)
        except stripe.StripeError as e:
            yield _end(
                ticket_id,
                f"I couldn't verify your subscription status with Stripe right now ({e}). I've transferred this to our support team to assist you.",
                "needs_human",
                use_case="cancellation",
                handoff_reason=f"stripe verification failed: {e}",
            )
            return

        with pool.connection() as conn:
            _log(conn, ticket_id, "facts_checked", "system", {
                "customer_exists": True,
                "stripe_customer_id": scid,
                "subscription_id": (sub_state or {}).get("id"),
                "stripe_status": (sub_state or {}).get("status"),
                "cancel_at_period_end": (sub_state or {}).get("cancel_at_period_end"),
                "period_end_ts": (sub_state or {}).get("period_end_ts"),
            })

        reply_text, ticket_status, resolved_by, handoff_reason = replies.reactivation_confirm_prompt(
            sub_state, ticket_id=ticket_id
        )
        confirm_card = None
        if sub_state and (sub_state.get("status") in ("active", "trialing", "past_due")) and sub_state.get("cancel_at_period_end"):
            confirm_card = {
                "kind": "reactivation_confirm",
                "title": "Remove Scheduled Cancellation?",
                "plan": "CloudNotes Pro",
                "price": "$20 / month",
                "stripe_status": sub_state.get("status"),
                "cancel_at_period_end": True,
                "period_end_ts": sub_state.get("period_end_ts"),
                "ticket_id": ticket_id,
            }
        yield _end(
            ticket_id,
            reply_text + (also if ticket_status == "resolved_by_ai" else ""),
            ticket_status,
            card=confirm_card,
            use_case="cancellation",
            resolved_by=resolved_by,
            handoff_reason=handoff_reason,
        )
        return

    now = datetime.now(timezone.utc)
    with pool.connection() as conn:
        limits_data = load_limits(conn, "cancellation")
        history = load_history(conn, scid)

    plan = plan_refund(r.intent, [], history, limits_data, now)
    d = plan.decision
    with pool.connection() as conn:
        _log(conn, ticket_id, "rule_decision", "system", {
            "intent": r.intent, "plan": plan.kind, "charge_id": None,
            "outcome": d.outcome.value if d else None, "rule": d.rule if d else None,
            "reason": d.reason if d else None, "amount_cents": 0,
        })

    if d and d.outcome == Outcome.NEEDS_APPROVAL:
        yield _request_approval(ticket_id, None, 0, "cancellation", d.rule, d.reason, False, also,
                               action_type="cancel_subscription", mode="reactivate")
        return

    yield _status("Updating your subscription…")
    res = actions.execute_reactivation(
        pool,
        ticket_id=ticket_id,
        stripe_customer_id=scid,
        executed_by="ai_auto",
    )
    if res.status == "blocked":
        yield _request_approval(ticket_id, None, 0, "cancellation", res.code, res.reason, False, also,
                               action_type="cancel_subscription", mode="reactivate")
        return

    if res.status not in ("done", "already_done"):
        if res.subscription_status == "canceled":
            sub_state = {
                "id": res.stripe_ref,
                "status": "canceled",
                "cancel_at_period_end": False,
                "canceled_at_ts": res.canceled_at_ts,
            }
            reply_text, ticket_status, resolved_by, handoff_reason = replies.reactivation_reply_from_state(
                sub_state, just_executed=False, ticket_id=ticket_id
            )
            yield _end(
                ticket_id,
                reply_text + (also if ticket_status == "resolved_by_ai" else ""),
                ticket_status,
                use_case="cancellation",
                resolved_by=resolved_by,
                handoff_reason=handoff_reason,
            )
            return

        yield _end(
            ticket_id,
            f"We couldn't update your subscription in Stripe right now ({res.reason}). I have transferred this to our support team to assist you directly.",
            "needs_human",
            use_case="cancellation",
            handoff_reason=f"reactivation {res.status}: {res.reason}",
        )
        return

    # Always re-read live Stripe subscription state before claiming the scheduled cancellation is removed.
    try:
        sub_state = actions.verify_subscription_state(scid, subscription_id=res.stripe_ref)
    except stripe.StripeError as e:
        yield _end(
            ticket_id,
            f"We could not verify your subscription status with Stripe right now ({e}). I have transferred this to our support team to confirm and follow up with you.",
            "needs_human",
            use_case="cancellation",
            handoff_reason=f"stripe verification failed after reactivation: {e}",
        )
        return

    with pool.connection() as conn:
        _log(conn, ticket_id, "subscription_state_verified", "system", {
            "mode": "reactivate",
            "action_status": res.status,
            "stripe_subscription_id": (sub_state or {}).get("id") or res.stripe_ref,
            "stripe_status": (sub_state or {}).get("status"),
            "cancel_at_period_end": (sub_state or {}).get("cancel_at_period_end"),
            "period_end_ts": (sub_state or {}).get("period_end_ts"),
            "canceled_at_ts": (sub_state or {}).get("canceled_at_ts"),
        })

    reply_text, ticket_status, resolved_by, handoff_reason = replies.reactivation_reply_from_state(
        sub_state,
        just_executed=(res.status == "done"),
        ticket_id=ticket_id,
    )
    sub_card = {
        "kind": "subscription_status",
        "title": "Subscription Verified Active" if not (sub_state or {}).get("cancel_at_period_end") else "Subscription Update",
        "plan": "CloudNotes Pro",
        "price": "$20 / month",
        "stripe_status": (sub_state or {}).get("status"),
        "cancel_at_period_end": bool((sub_state or {}).get("cancel_at_period_end", False)),
        "period_end_ts": (sub_state or {}).get("period_end_ts"),
        "ticket_id": ticket_id,
    }
    yield _end(
        ticket_id,
        reply_text + (also if ticket_status == "resolved_by_ai" else ""),
        ticket_status,
        card=sub_card,
        use_case="cancellation",
        resolved_by=resolved_by,
        handoff_reason=handoff_reason,
    )


def _handle_refund(ticket_id: int, user_id: str, r, u=None, *, customer_reason: str | None = None) -> Iterator[dict]:
    with pool.connection() as conn:
        try:
            scid = get_stripe_customer_id(conn, user_id)
        except CustomerNotLinked:
            scid = None
    if scid is None:
        yield _end(ticket_id, replies.not_linked(), "open", use_case=r.use_case)
        return

    yield _status("Checking your payments…")
    charges = fetch_charge_facts(scid)          # Stripe se, customer ke shabdon se nahi
    now = datetime.now(timezone.utc)
    with pool.connection() as conn:
        limits_data = load_limits(conn, r.use_case)
        history = load_history(conn, scid)
        conn.execute(
            "update tickets set stripe_customer_id=coalesce(stripe_customer_id, %s), "
            "customer_id=coalesce(customer_id, (select id from customers where cloudnotes_user_id=%s::uuid limit 1)) "
            "where id=%s",
            (scid, user_id, ticket_id),
        )
        _log(conn, ticket_id, "facts_checked", "system", {
            "customer_exists": True,
            "stripe_customer_id": scid,
            "recent_charges": [
                {"charge_id": c.charge_id, "amount": c.amount_cents, "amount_cents": c.amount_cents,
                 "currency": "usd", "refunded_cents": c.refunded_cents, "status": "succeeded",
                 "created_at": c.created_at.isoformat()}
                for c in charges[:10]
            ]
        })

    wants_imm = bool(getattr(u, "wants_immediate_cancel", False)) or detect_immediate_cancel(customer_reason)
    wants_period_end = detect_period_end_cancel(customer_reason) and not wants_imm
    target_period = getattr(u, "target_period", "latest") if u else "latest"
    requested_amount_cents = (
        getattr(u, "requested_amount_cents", None) if u else None
    ) or extract_requested_amount_cents(customer_reason)
    plan = plan_refund(
        r.intent,
        charges,
        history,
        limits_data,
        now,
        wants_immediate=wants_imm,
        target_period=target_period,
        requested_amount_cents=requested_amount_cents,
    )
    d = plan.decision
    with pool.connection() as conn:
        _log(conn, ticket_id, "rule_decision", "system", {
            "intent": r.intent, "plan": plan.kind,
            "charge_id": plan.charge.charge_id if plan.charge else None,
            "outcome": d.outcome.value if d else None, "rule": d.rule if d else None,
            "reason": d.reason if d else None, "amount_cents": d.amount_cents if d else 0})

    also = replies.also_mentioned(r.also) if r.also else ""
    if getattr(plan, "extra_duplicates", 0) > 0:
        also += f" Note: I also found {plan.extra_duplicates} more duplicate charge(s) on your account—please send another message if you'd like me to review those next."
    is_dup = r.intent == "duplicate_charge"

    if plan.kind == "no_payments":
        if r.intent == "cancel_subscription":
            try:
                sub_state = actions.verify_subscription_state(scid)
            except stripe.StripeError as e:
                yield _end(
                    ticket_id,
                    f"I couldn't verify your subscription status with Stripe right now ({e}). I've transferred this to our support team to assist you.",
                    "needs_human",
                    use_case="cancellation",
                    handoff_reason=f"stripe verification failed: {e}",
                )
                return
            reply_text, ticket_status, resolved_by, handoff_reason = replies.cancellation_reply_from_state(
                sub_state,
                mode="period_end",
                just_executed=False,
                ticket_id=ticket_id,
            )
            yield _end(
                ticket_id,
                reply_text + (also if ticket_status == "resolved_by_ai" else ""),
                ticket_status,
                use_case="cancellation",
                resolved_by=resolved_by,
                handoff_reason=handoff_reason,
            )
            return
        yield _end(ticket_id, replies.no_payments_found(), "open", use_case=r.use_case)
        return
    if plan.kind == "no_duplicate":
        yield _end(ticket_id, replies.no_duplicate_found(), "open", use_case=r.use_case)
        return

    # Velocity check sirf tab, jab AI khud paisa hilane wala ho
    if d and d.outcome == Outcome.ALLOW and d.amount_cents > 0:
        with pool.connection() as conn:
            unusual = limits.detect_unusual_activity(conn, scid, ticket_id)
            if unusual:
                _log(conn, ticket_id, "unusual_activity_detected", "ai", unusual)
                audit.create_security_alert(
                    conn,
                    kind="repeated_refunds",
                    severity="high",
                    actor_ref=scid,
                    ticket_id=ticket_id,
                    summary=f"Unusual / repeated refund velocity detected on Ticket #{ticket_id}",
                    details=unusual,
                )
        if unusual:
            yield _end(
                ticket_id,
                f"I've sent your request (ticket #{ticket_id}) to our team for a quick review "
                "before any money is moved. You'll get an update here and by email, "
                "usually within a few hours.",
                "needs_human",
                use_case=r.use_case,
                handoff_reason=f"unusual_activity: {unusual['reason']}",
            )
            return

    if r.intent == "cancel_subscription":
        mode = (
            "immediate"
            if (
                d.rule in ("CANCEL_IMMEDIATE_PARTIAL_REFUND", "CANCEL_IMMEDIATE_NO_REFUND")
                or "CANCEL_IMMEDIATE" in (d.reason or "")
            )
            else "period_end"
        )
        if d.outcome == Outcome.BLOCK:
            yield _end(ticket_id, replies.declined(d.rule, ticket_id) + also, "resolved_by_ai",
                       use_case=r.use_case, resolved_by="ai")
            return
        if d.outcome == Outcome.NEEDS_APPROVAL:
            yield _request_approval(ticket_id, plan.charge, d.amount_cents, r.use_case, d.rule, d.reason, False, also,
                                   action_type="cancel_subscription", mode=mode)
            return

        yield _status("Processing your cancellation…")
        sub_id = plan.subscription.id if (plan and getattr(plan, "subscription", None)) else None
        res = actions.execute_cancellation(
            pool, ticket_id=ticket_id, stripe_customer_id=scid, mode=mode,
            refund_amount_cents=d.amount_cents, charge_id=plan.charge.charge_id if plan.charge else None,
            subscription_id=sub_id,
            executed_by="ai_auto"
        )
        if res.status == "blocked":
            yield _request_approval(ticket_id, plan.charge, d.amount_cents, r.use_case, res.code, res.reason, False, also,
                                   action_type="cancel_subscription", mode=mode)
            return
        if res.status not in ("done", "already_done"):
            if "no active subscription" in (res.reason or "").lower() or "no cancelable subscription" in (res.reason or "").lower():
                reply_text, ticket_status, resolved_by, handoff_reason = replies.cancellation_reply_from_state(
                    None,
                    mode=mode,
                    just_executed=False,
                    ticket_id=ticket_id,
                )
                yield _end(
                    ticket_id,
                    reply_text,
                    ticket_status,
                    use_case="cancellation",
                    handoff_reason=handoff_reason,
                )
                return
            yield _end(
                ticket_id,
                f"We encountered an issue while processing your cancellation ({res.reason}). I have transferred this to our support team to complete manually for you.",
                "needs_human",
                use_case="cancellation",
                handoff_reason=f"cancellation {res.status}: {res.reason}",
            )
            return

        # Always re-read live Stripe subscription state before telling the customer anything about cancellation.
        try:
            sub_state = actions.verify_subscription_state(scid, subscription_id=res.stripe_ref)
        except stripe.StripeError as e:
            yield _end(
                ticket_id,
                f"We could not verify your subscription status with Stripe right now ({e}). I have transferred this to our support team to confirm and follow up with you.",
                "needs_human",
                use_case="cancellation",
                handoff_reason=f"stripe verification failed after cancellation: {e}",
            )
            return

        with pool.connection() as conn:
            _log(conn, ticket_id, "subscription_state_verified", "system", {
                "mode": mode,
                "action_status": res.status,
                "stripe_subscription_id": (sub_state or {}).get("id") or res.stripe_ref,
                "stripe_status": (sub_state or {}).get("status"),
                "cancel_at_period_end": (sub_state or {}).get("cancel_at_period_end"),
                "period_end_ts": (sub_state or {}).get("period_end_ts"),
                "canceled_at_ts": (sub_state or {}).get("canceled_at_ts"),
            })

        wants_imm_denied_old = bool(
            mode == "period_end" and wants_imm and plan.charge and (now - plan.charge.created_at > timedelta(days=30))
        )
        reply_text, ticket_status, resolved_by, handoff_reason = replies.cancellation_reply_from_state(
            sub_state,
            mode=mode,
            amount_cents=d.amount_cents,
            just_executed=(res.status == "done"),
            wants_immediate_denied_old_charge=wants_imm_denied_old,
            wants_immediate_requested=wants_imm,
            ticket_id=ticket_id,
        )
        yield _end(
            ticket_id,
            reply_text + (also if ticket_status == "resolved_by_ai" else ""),
            ticket_status,
            use_case="cancellation",
            resolved_by=resolved_by,
            handoff_reason=handoff_reason,
        )
        return

    if d.outcome == Outcome.BLOCK:
        yield _end(
            ticket_id,
            replies.declined(d.rule, ticket_id, detail=d.reason if d.rule == "EXCEEDS_CHARGE_AMOUNT" else None) + also,
            "resolved_by_ai",
            use_case=r.use_case,
            resolved_by="ai",
        )
        return

    if d.outcome == Outcome.NEEDS_APPROVAL:
        yield _request_approval(
            ticket_id,
            plan.charge,
            d.amount_cents,
            r.use_case,
            d.rule,
            d.reason,
            is_dup,
            also,
            customer_ref=user_id,
            requested_amount_cents=requested_amount_cents,
            customer_reason=customer_reason,
        )
        return

    # ALLOW: AI khud karega. execute_refund Stripe se dobara check karke hi paisa hilata hai.
    yield _status("Processing your refund…")
    res = actions.execute_refund(
        pool, ticket_id=ticket_id, stripe_customer_id=scid, charge_id=plan.charge.charge_id,
        amount_cents=d.amount_cents, executed_by="ai_auto", use_case=r.use_case)

    if res.status in ("done", "already_done"):
        refund_card = {
            "kind": "refund_status",
            "title": "Refund Processed via Stripe" if res.status == "done" else "Refund Already Completed",
            "amount": replies.money(res.amount_cents),
            "status": "succeeded",
            "ticket_id": ticket_id,
        }
        base_msg = (
            replies.refund_done(res.amount_cents, is_dup)
            if res.status == "done"
            else replies.refund_already_done(res.amount_cents)
        )

        # Multi-intent: refund + cancellation in the same message. Never leave the user subscribed silently,
        # and never issue a second refund for the same charge.
        if r.also == "cancellation":
            if wants_imm or wants_period_end:
                refunded_charge = ChargeFacts(
                    plan.charge.charge_id,
                    plan.charge.amount_cents,
                    plan.charge.amount_cents,
                    plan.charge.created_at,
                    plan.charge.period_start,
                    plan.charge.period_end,
                )
                with pool.connection() as conn:
                    cancel_limits = load_limits(conn, "cancellation")
                    _log(conn, ticket_id, "paired_cancellation_evaluated", "system", {
                        "wants_immediate": wants_imm,
                        "wants_period_end": wants_period_end,
                    })
                d_cancel = decide_cancellation(refunded_charge, wants_imm, history, cancel_limits, now)
                c_mode = (
                    "immediate"
                    if d_cancel.rule in ("CANCEL_IMMEDIATE_PARTIAL_REFUND", "CANCEL_IMMEDIATE_NO_REFUND")
                    else "period_end"
                )
                if d_cancel.outcome == Outcome.ALLOW:
                    yield _status("Updating your subscription…")
                    c_res = actions.execute_cancellation(
                        pool,
                        ticket_id=ticket_id,
                        stripe_customer_id=scid,
                        mode=c_mode,
                        refund_amount_cents=0,
                        charge_id=plan.charge.charge_id,
                        executed_by="ai_auto",
                    )
                    if c_res.status in ("done", "already_done"):
                        try:
                            sub_state = actions.verify_subscription_state(scid, subscription_id=c_res.stripe_ref)
                        except stripe.StripeError as e:
                            yield _end(
                                ticket_id,
                                f"{base_msg} I couldn't verify your subscription cancellation with Stripe right now ({e}), so I've handed ticket #{ticket_id} to our support team to confirm.",
                                "needs_human",
                                card=refund_card,
                                use_case=r.use_case,
                                handoff_reason=f"paired cancellation verification failed: {e}",
                            )
                            return
                        wants_imm_denied_old = bool(
                            c_mode == "period_end" and wants_imm and (now - plan.charge.created_at > timedelta(days=30))
                        )
                        c_text, c_status, c_resolved_by, c_handoff = replies.cancellation_reply_from_state(
                            sub_state,
                            mode=c_mode,
                            amount_cents=0,
                            just_executed=(c_res.status == "done"),
                            wants_immediate_denied_old_charge=wants_imm_denied_old,
                            wants_immediate_requested=wants_imm,
                            ticket_id=ticket_id,
                        )
                        sep = " " if base_msg.rstrip().endswith((".", "!", "?")) else ". "
                        yield _end(
                            ticket_id,
                            f"{base_msg.rstrip()}{sep}{c_text}",
                            c_status,
                            card=refund_card,
                            use_case=r.use_case,
                            resolved_by=c_resolved_by,
                            handoff_reason=c_handoff,
                        )
                        return
                    if c_res.status == "blocked":
                        yield _request_approval(
                            ticket_id,
                            plan.charge,
                            0,
                            "cancellation",
                            c_res.code,
                            c_res.reason,
                            False,
                            "",
                            action_type="cancel_subscription",
                            mode=c_mode,
                        )
                        return
                    yield _end(
                        ticket_id,
                        f"{base_msg} However, I could not cancel your subscription automatically ({c_res.reason}), so I've handed ticket #{ticket_id} to our support team.",
                        "needs_human",
                        card=refund_card,
                        use_case=r.use_case,
                        handoff_reason=f"paired cancellation {c_res.status}: {c_res.reason}",
                    )
                    return
                if d_cancel.outcome == Outcome.NEEDS_APPROVAL:
                    yield _request_approval(
                        ticket_id,
                        plan.charge,
                        0,
                        "cancellation",
                        d_cancel.rule,
                        d_cancel.reason,
                        False,
                        "",
                        action_type="cancel_subscription",
                        mode=c_mode,
                    )
                    return

            # Ambiguous cancellation timing (e.g. "refund me, then cancel"): ask immediately and wait for customer
            sep = " " if base_msg.rstrip().endswith((".", "!", "?")) else ". "
            yield _end(
                ticket_id,
                f"{base_msg.rstrip()}{sep}Do you also want me to cancel now or at period end?",
                "waiting_for_customer",
                card=refund_card,
                use_case=r.use_case,
            )
            return

        yield _end(ticket_id, base_msg + also, "resolved_by_ai",
                   card=refund_card, use_case=r.use_case, resolved_by="ai")
    elif res.status == "blocked":      # lock ke andar limit/cap lag gaya: insaan decide karega
        yield _request_approval(
            ticket_id,
            plan.charge,
            d.amount_cents,
            r.use_case,
            res.code,
            res.reason,
            is_dup,
            also,
            customer_ref=user_id,
            requested_amount_cents=requested_amount_cents,
            customer_reason=customer_reason,
        )
    else:                              # rejected / failed: "ho gaya" kabhi nahi bolte
        yield _end(ticket_id, replies.action_failed(ticket_id), "needs_human", use_case=r.use_case,
                   handoff_reason=f"refund {res.status}: {res.reason}")