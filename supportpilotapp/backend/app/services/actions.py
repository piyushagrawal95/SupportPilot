from contextlib import nullcontext
from dataclasses import dataclass

import stripe
from psycopg.types.json import Jsonb
from app.core.config import settings
from app.services.stripe_facts import _plain

stripe.api_key = settings.stripe_secret_key


@dataclass(frozen=True)
class ActionResult:
    status: str                 # done | already_done | rejected | failed | blocked
    reason: str = ""
    stripe_ref: str | None = None
    amount_cents: int = 0
    code: str = ""              # blocked ke case me: kill_switch, watching_mode, auto_mode_off, paused, over_limit, customer_limit, daily_cap

    @property
    def message(self) -> str:
        return self.reason


def refund_key(charge_id: str, amount_cents: int) -> str:
    """Same charge + same amount = same key, chahe kisi bhi ticket/chat se aaye.
    Isi key se humare DB me aur Stripe me, dono jagah duplicate rukta hai."""
    return f"refund:{charge_id}:{amount_cents}"


def _log(conn, ticket_id: int, kind: str, actor: str, data: dict) -> None:
    conn.execute(
        "insert into ticket_events (ticket_id, kind, actor, data) values (%s, %s, %s, %s)",
        (ticket_id, kind, actor, Jsonb(data)),
    )


CAP_TZ = "Asia/Kolkata"     # "aaj" ka din kis timezone me ginna hai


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
    """Sirf AI-on-its-own (ai_auto) refunds ke liye. Caller ke paas global auto-lock hona chahiye,
    tabhi ye gine hue paise sach rehte hain. Blocked ho to (code, reason), warna None."""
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
    _log(conn, ticket_id, "action_done" if status == "done" else "action_failed", actor,
         {"action_id": action_id, "error": error, "stripe_ref": stripe_ref, **(data or {})})


def _safe_unlock(conn, *keys: str) -> None:
    for k in keys:
        try:
            conn.execute("select pg_advisory_unlock(hashtext(%s))", (k,))
        except Exception:
            pass


def execute_refund(pool, *, ticket_id: int, stripe_customer_id: str, charge_id: str,
                   amount_cents: int, executed_by: str, approval_id: int | None = None,
                   use_case: str | None = None, conn=None) -> ActionResult:
    """Refund karta hai, aur sirf ek hi baar.
    Order: (1) charge/global session lock  (2) guards + pending row committed in TX1
           (3) Stripe se dobara check  (4) Stripe refund  (5) TX2 me 'done' likhna jab Stripe 'succeeded' bole."""
    if amount_cents <= 0:
        return ActionResult("rejected", "Refund amount must be positive")

    key = refund_key(charge_id, amount_cents)
    lock_keys = ["auto_refund_global", charge_id] if executed_by == "ai_auto" else [charge_id]

    cm = nullcontext(conn) if conn is not None else pool.connection()
    with cm as c:
        for lk in lock_keys:
            c.execute("select pg_advisory_lock(hashtext(%s))", (lk,))

        try:
            # (2) Pehle se koi row hai?
            row = c.execute("select id, status, stripe_ref from actions where idempotency_key=%s", (key,)).fetchone()
            if row and row["status"] == "done":
                return ActionResult("already_done", "This refund was already issued", row["stripe_ref"], amount_cents)

            # (2b) Limits/kill switch hamesha check karo (retry aur fresh dono raste par)
            if executed_by == "ai_auto":
                blocked = _auto_guard(c, stripe_customer_id, amount_cents, use_case)
                if blocked:
                    code, reason = blocked
                    _log(c, ticket_id, "action_blocked", executed_by,
                         {"code": code, "reason": reason, "charge_id": charge_id, "amount_cents": amount_cents})
                    c.commit()
                    return ActionResult("blocked", reason, code=code)

            if row:
                action_id = row["id"]
                c.execute(
                    "update actions set status='pending', error=null, completed_at=null, "
                    "executed_by=%s, ticket_id=%s, approval_id=%s where id=%s",
                    (executed_by, ticket_id, approval_id, action_id),
                )
            else:
                action_id = c.execute(
                    "insert into actions (ticket_id, type, stripe_charge_id, stripe_customer_id, amount_cents, "
                    "idempotency_key, executed_by, approval_id) "
                    "values (%s, 'refund', %s, %s, %s, %s, %s, %s) returning id",
                    (ticket_id, charge_id, stripe_customer_id, amount_cents, key, executed_by, approval_id),
                ).fetchone()["id"]

            # Stripe call se pehle pending row commit karo taaki baad me DB fail hone par bhi record na khoye
            c.commit()

            # (3) Kaam se theek pehle Stripe se taaza facts
            try:
                charge = _plain(stripe.Charge.retrieve(charge_id))
            except stripe.StripeError as e:
                _finish(c, action_id, ticket_id, executed_by, "failed", error=f"could not load charge: {e}")
                c.commit()
                return ActionResult("failed", "Could not verify the charge with Stripe")

            problem = None
            if charge.get("customer") != stripe_customer_id:
                problem = "Charge does not belong to this customer"
            elif charge.get("status") != "succeeded" or not charge.get("paid", False):
                problem = "Charge was not successful"
            elif amount_cents > charge["amount"] - charge.get("amount_refunded", 0):
                problem = "Amount is more than what is still refundable on this charge"
            if problem:
                _finish(c, action_id, ticket_id, executed_by, "failed", error=problem, data={"rejected": True})
                c.commit()
                return ActionResult("rejected", problem)

            # (4) Asli refund. Stripe ko bhi wahi key, to retry pe wahi refund wapas milta hai.
            try:
                refund = _plain(stripe.Refund.create(charge=charge_id, amount=amount_cents, idempotency_key=key))
            except stripe.StripeError as e:
                _finish(c, action_id, ticket_id, executed_by, "failed", error=str(e))
                c.commit()
                return ActionResult("failed", "Stripe could not complete the refund")

            # (5) Customer ko "refunded" tabhi jab Stripe ne succeeded kaha
            if refund.get("status") != "succeeded":
                _finish(c, action_id, ticket_id, executed_by, "failed",
                        error=f"stripe refund status: {refund.get('status')}", stripe_ref=refund.get("id"))
                c.commit()
                return ActionResult("failed", "Stripe has not confirmed the refund yet", refund.get("id"))

            _finish(c, action_id, ticket_id, executed_by, "done", stripe_ref=refund["id"],
                    data={"charge_id": charge_id, "amount_cents": amount_cents})
            c.commit()
            return ActionResult("done", "Refund completed", refund["id"], amount_cents)
        except Exception:
            try:
                c.rollback()
            except Exception:
                pass
            raise
        finally:
            _safe_unlock(c, *reversed(lock_keys))


def cancel_key(stripe_customer_id: str, mode: str, subscription_id: str | None = None) -> str:
    if subscription_id:
        return f"cancel:{stripe_customer_id}:{subscription_id}:{mode}"
    return f"cancel:{stripe_customer_id}:{mode}"


def _find_cancelable_subscription(stripe_customer_id: str) -> str | None:
    for st in ("active", "trialing", "past_due"):
        try:
            subs = stripe.Subscription.list(customer=stripe_customer_id, status=st, limit=1)
            if subs and subs.data:
                return subs.data[0].id
        except Exception:
            continue
    return None


def execute_cancellation(
    pool,
    *,
    ticket_id: int,
    stripe_customer_id: str,
    mode: str = "period_end",
    refund_amount_cents: int = 0,
    charge_id: str | None = None,
    subscription_id: str | None = None,
    executed_by: str = "ai_auto",
    approval_id: int | None = None,
    conn=None,
) -> ActionResult:
    """Executes subscription cancellation atomically with Stripe.
    For immediate cancellation with refund, executes/validates the refund BEFORE cancelling in Stripe."""
    sub_id = subscription_id or _find_cancelable_subscription(stripe_customer_id)
    key = cancel_key(stripe_customer_id, mode, sub_id)

    cm = nullcontext(conn) if conn is not None else pool.connection()
    with cm as c:
        c.execute("select pg_advisory_lock(hashtext(%s))", (key,))
        try:
            row = c.execute("select id, status, stripe_ref from actions where idempotency_key=%s", (key,)).fetchone()
            if row and row["status"] == "done":
                return ActionResult("already_done", "Subscription was already cancelled", row["stripe_ref"])

            if executed_by == "ai_auto":
                if mode == "immediate" and refund_amount_cents > 0 and charge_id:
                    blocked = _auto_guard(c, stripe_customer_id, refund_amount_cents, "cancellation")
                else:
                    blocked, _ = _switch_guard(c, "cancellation")
                if blocked:
                    code, reason = blocked
                    _log(c, ticket_id, "action_blocked", executed_by,
                         {"code": code, "reason": reason, "mode": mode, "refund_amount_cents": refund_amount_cents})
                    c.commit()
                    return ActionResult("blocked", reason, code=code)

            if row:
                action_id = row["id"]
                c.execute(
                    "update actions set status='pending', error=null, completed_at=null, "
                    "executed_by=%s, ticket_id=%s, approval_id=%s where id=%s",
                    (executed_by, ticket_id, approval_id, action_id),
                )
            else:
                action_id = c.execute(
                    "insert into actions (ticket_id, type, stripe_customer_id, idempotency_key, executed_by, approval_id) "
                    "values (%s, 'cancel_subscription', %s, %s, %s, %s) returning id",
                    (ticket_id, stripe_customer_id, key, executed_by, approval_id),
                ).fetchone()["id"]

            c.commit()

            try:
                if not sub_id:
                    sub_id = _find_cancelable_subscription(stripe_customer_id)
                    if not sub_id:
                        _finish(c, action_id, ticket_id, executed_by, "failed",
                                error="No active Stripe subscription found to cancel")
                        c.commit()
                        return ActionResult("failed", "No active subscription found to cancel", None)

                if mode == "period_end":
                    updated = _plain(stripe.Subscription.modify(sub_id, cancel_at_period_end=True, idempotency_key=key))
                    _finish(c, action_id, ticket_id, executed_by, "done",
                            stripe_ref=updated.get("id"), data={"mode": "period_end"})
                    c.commit()
                    return ActionResult("done", "Subscription set to cancel at end of current billing period", updated.get("id"))

                # Immediate mode: execute prorated refund FIRST before cancelling the subscription in Stripe
                refund_ref = None
                if refund_amount_cents > 0 and charge_id:
                    refund_res = execute_refund(
                        pool,
                        ticket_id=ticket_id,
                        stripe_customer_id=stripe_customer_id,
                        charge_id=charge_id,
                        amount_cents=refund_amount_cents,
                        executed_by=executed_by,
                        approval_id=approval_id,
                        use_case="cancellation",
                        conn=c,
                    )
                    refund_ref = refund_res.stripe_ref
                    if refund_res.status == "blocked":
                        _finish(c, action_id, ticket_id, executed_by, "failed",
                                error=f"Refund blocked before cancellation: {refund_res.reason}",
                                data={"mode": "immediate", "refund_status": "blocked", "code": refund_res.code})
                        c.commit()
                        return ActionResult("blocked", refund_res.reason, code=refund_res.code)
                    if refund_res.status not in ("done", "already_done"):
                        err_msg = refund_res.reason or refund_res.message
                        _finish(c, action_id, ticket_id, executed_by, "failed",
                                error=f"Prorated refund failed before cancellation: {err_msg}",
                                data={"mode": "immediate", "refund_status": "failed", "refund_error": err_msg})
                        c.commit()
                        return ActionResult("failed", f"Prorated refund could not be processed: {err_msg}")

                try:
                    cancelled = _plain(stripe.Subscription.cancel(sub_id, idempotency_key=key))
                except stripe.InvalidRequestError as e:
                    # If subscription was already cancelled in Stripe, verify and treat as done/already cancelled
                    if "canceled" in str(e).lower() or "no such subscription" in str(e).lower():
                        cancelled = {"id": sub_id, "status": "canceled", "note": str(e)}
                    else:
                        raise

                _finish(c, action_id, ticket_id, executed_by, "done", stripe_ref=cancelled.get("id"),
                        data={"mode": "immediate", "refund_cents": refund_amount_cents, "refund_ref": refund_ref})
                c.commit()
                return ActionResult("done", "Subscription cancelled immediately", cancelled.get("id"), refund_amount_cents)

            except stripe.StripeError as e:
                _finish(c, action_id, ticket_id, executed_by, "failed", error=str(e))
                c.commit()
                return ActionResult("failed", f"Stripe cancellation failed: {e}")
        except Exception:
            try:
                c.rollback()
            except Exception:
                pass
            raise
        finally:
            _safe_unlock(c, key)
