from dataclasses import dataclass

from psycopg.types.json import Jsonb
from app.services import audit

CAP_TZ = "Asia/Kolkata"     # Timezone used to evaluate daily automatic refund caps


@dataclass(frozen=True)
class ActionResult:
    status: str                 # done | already_done | rejected | failed | blocked
    reason: str = ""
    stripe_ref: str | None = None
    amount_cents: int = 0
    code: str = ""              # When blocked: kill_switch, watching_mode, auto_mode_off, paused, over_limit, customer_limit, daily_cap
    subscription_status: str | None = None
    cancel_at_period_end: bool = False
    period_end_ts: int | None = None
    canceled_at_ts: int | None = None

    @property
    def message(self) -> str:
        return self.reason


def refund_key(charge_id: str, amount_cents: int) -> str:
    """Deterministic idempotency key for a charge + amount across tickets and chats."""
    return f"refund:{charge_id}:{amount_cents}"


def cancel_key(stripe_customer_id: str, mode: str, subscription_id: str | None = None) -> str:
    if subscription_id:
        return f"cancel:{stripe_customer_id}:{subscription_id}:{mode}"
    return f"cancel:{stripe_customer_id}:{mode}"


def reactivate_key(stripe_customer_id: str, subscription_id: str | None = None) -> str:
    if subscription_id:
        return f"reactivate:{stripe_customer_id}:{subscription_id}"
    return f"reactivate:{stripe_customer_id}"


def _log(conn, ticket_id: int, kind: str, actor: str, data: dict) -> None:
    conn.execute(
        "insert into ticket_events (ticket_id, kind, actor, data) values (%s, %s, %s, %s)",
        (ticket_id, kind, actor, Jsonb(data)),
    )


def _switch_guard(conn, use_case: str | None = None):
    """Checks kill switch, watching mode, and per-use-case auto_mode."""
    s = conn.execute(
        "select ai_enabled, watching_mode, auto_refund_limit_cents, daily_cap_cents, auto_refunds_paused, auto_mode "
        "from settings where id=1"
    ).fetchone()
    if not s["ai_enabled"]:
        return ("kill_switch", "AI is switched off, so every action needs a human"), s
    if s["watching_mode"]:
        return ("watching_mode", "Watching mode is on, so the AI may only suggest"), s
    if use_case is not None and not (s["auto_mode"] or {}).get(use_case, False):
        return ("auto_mode_off", f"Automatic mode is not enabled for '{use_case}' cases"), s
    return None, s


def _auto_guard(conn, stripe_customer_id: str, amount_cents: int, use_case: str | None = None):
    """Safety checks for autonomous AI (ai_auto) refunds; caller must hold the global auto-refund lock."""
    blocked, s = _switch_guard(conn, use_case)
    if blocked:
        return blocked
    if s["auto_refunds_paused"]:
        return "paused", "Automatic refunds are paused until an admin turns them back on"
    if amount_cents > s["auto_refund_limit_cents"]:
        return "over_limit", "Amount is above the automatic refund limit"

    recent = conn.execute(
        "select 1 from actions where type='refund' and status='done' and executed_by='ai_auto' "
        "and stripe_customer_id=%s and completed_at > now() - interval '30 days' limit 1",
        (stripe_customer_id,)).fetchone()
    if recent:
        return "customer_limit", "This customer already had an automatic refund in the last 30 days"

    today = conn.execute(
        "select coalesce(sum(amount_cents),0) as total from actions "
        "where type='refund' and status='done' and executed_by='ai_auto' "
        "and (completed_at at time zone %s)::date = (now() at time zone %s)::date",
        (CAP_TZ, CAP_TZ)).fetchone()["total"]
    if today + amount_cents > s["daily_cap_cents"]:
        conn.execute("update settings set auto_refunds_paused=true, updated_at=now() where id=1")
        return "daily_cap", "Daily automatic refund cap reached; automatic refunds are now paused"
    return None


def _finish(conn, action_id, ticket_id, actor, status, error=None, stripe_ref=None, data=None):
    conn.execute(
        "update actions set status=%s, error=%s, stripe_ref=%s, completed_at=now() where id=%s",
        (status, error, stripe_ref, action_id),
    )
    payload = {"action_id": action_id, "error": error, "stripe_ref": stripe_ref, **(data or {})}
    _log(conn, ticket_id, "action_done" if status == "done" else "action_failed", actor, payload)
    audit.record_audit(
        conn,
        actor_type="ai" if str(actor).startswith("ai") else "staff",
        actor_id=actor,
        action=f"financial_action_{status}",
        target_type="stripe_action",
        target_id=action_id,
        ticket_id=ticket_id,
        status=status,
        details=payload,
    )


def _safe_unlock(conn, *keys: str) -> None:
    for k in keys:
        try:
            conn.execute("select pg_advisory_unlock(hashtext(%s))", (k,))
        except Exception:
            pass


def _upsert_pending_subscription_action(
    conn,
    row,
    *,
    ticket_id: int,
    stripe_customer_id: str,
    exec_key: str,
    executed_by: str,
    approval_id: int | None,
) -> int:
    if row:
        action_id = row["id"]
        conn.execute(
            "update actions set status='pending', error=null, completed_at=null, "
            "executed_by=%s, ticket_id=%s, approval_id=%s where id=%s",
            (executed_by, ticket_id, approval_id, action_id),
        )
        return action_id
    return conn.execute(
        "insert into actions (ticket_id, type, stripe_customer_id, idempotency_key, executed_by, approval_id) "
        "values (%s, 'cancel_subscription', %s, %s, %s, %s) returning id",
        (ticket_id, stripe_customer_id, exec_key, executed_by, approval_id),
    ).fetchone()["id"]
