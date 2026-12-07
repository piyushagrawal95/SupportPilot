from contextlib import nullcontext

import stripe
from app.core.config import settings
from app.services import audit
from app.services.action_common import (
    ActionResult,
    CAP_TZ,
    _auto_guard,
    _finish,
    _log,
    _safe_unlock,
    _switch_guard,
    cancel_key,
    reactivate_key,
    refund_key,
)
from app.services.stripe_facts import _plain

stripe.api_key = settings.stripe_secret_key


def execute_refund(pool, *, ticket_id: int, stripe_customer_id: str, charge_id: str,
                   amount_cents: int, executed_by: str, approval_id: int | None = None,
                   use_case: str | None = None, conn=None) -> ActionResult:
    """Issues a Stripe refund at most once using idempotency keys and advisory locks.
    Order: (1) charge/global session lock  (2) guards + pending row committed in TX1
           (3) fresh Stripe check  (4) Stripe refund  (5) mark 'done' in TX2 only after Stripe confirms."""
    if amount_cents <= 0:
        return ActionResult("rejected", "Refund amount must be positive")

    key = refund_key(charge_id, amount_cents)
    lock_keys = ["auto_refund_global", charge_id] if executed_by == "ai_auto" else [charge_id]

    cm = nullcontext(conn) if conn is not None else pool.connection()
    with cm as c:
        for lk in lock_keys:
            c.execute("select pg_advisory_lock(hashtext(%s))", (lk,))

        try:
            # (2) Check for an existing idempotency row before touching Stripe
            row = c.execute("select id, status, stripe_ref from actions where idempotency_key=%s", (key,)).fetchone()
            if row and row["status"] == "done":
                return ActionResult("already_done", "This refund was already issued", row["stripe_ref"], amount_cents)

            # (2b) Always enforce limits and kill switches on both fresh attempts and retries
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

            # Commit pending action before calling Stripe so the attempt is recorded even if DB fails later
            c.commit()

            # (3) Re-verify live charge state in Stripe immediately before refunding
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
            elif charge.get("disputed"):
                # Refunding a charge that is already in a chargeback means losing the money twice.
                # Policy: disputes are always a human, never automatic.
                problem = "This charge is under dispute, so only a person may handle it"
            elif amount_cents > charge["amount"] - charge.get("amount_refunded", 0):
                problem = "Amount is more than what is still refundable on this charge"
            if problem:
                _finish(c, action_id, ticket_id, executed_by, "failed", error=problem, data={"rejected": True})
                c.commit()
                return ActionResult("rejected", problem)

            # (4) Issue Stripe refund with the same idempotency key so retries stay safe
            try:
                refund = _plain(stripe.Refund.create(charge=charge_id, amount=amount_cents, idempotency_key=key))
            except stripe.StripeError as e:
                _finish(c, action_id, ticket_id, executed_by, "failed", error=str(e))
                c.commit()
                return ActionResult("failed", "Stripe could not complete the refund")

            # (5) Only confirm refunded to the customer after Stripe reports succeeded
            if refund.get("status") != "succeeded":
                _finish(c, action_id, ticket_id, executed_by, "failed",
                        error=f"stripe refund status: {refund.get('status')}", stripe_ref=refund.get("id"))
                c.commit()
                return ActionResult("failed", "Stripe has not confirmed the refund yet", refund.get("id"))

            _finish(c, action_id, ticket_id, executed_by, "done", stripe_ref=refund["id"],
                    data={"charge_id": charge_id, "amount_cents": amount_cents})
            if executed_by == "ai_auto":
                cap_row = c.execute(
                    "select (select daily_cap_cents from settings where id=1) as cap, "
                    "coalesce(sum(amount_cents), 0) as total from actions "
                    "where type='refund' and status='done' and executed_by='ai_auto' "
                    "and (completed_at at time zone %s)::date = (now() at time zone %s)::date",
                    (CAP_TZ, CAP_TZ),
                ).fetchone()
                if cap_row and cap_row["cap"] is not None and cap_row["total"] >= cap_row["cap"]:
                    c.execute("update settings set auto_refunds_paused=true, updated_at=now() where id=1")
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


from app.services.action_subscriptions import (  # noqa: E402
    _extract_canceled_at_ts,
    _extract_period_end_ts,
    _find_cancelable_subscription,
    _inspect_customer_subscriptions,
    _matches_done_action,
    _sub_to_dict,
    execute_cancellation,
    execute_reactivation,
    verify_subscription_state,
)

__all__ = [
    "ActionResult",
    "CAP_TZ",
    "audit",
    "cancel_key",
    "execute_cancellation",
    "execute_reactivation",
    "execute_refund",
    "reactivate_key",
    "refund_key",
    "verify_subscription_state",
    "_auto_guard",
    "_extract_canceled_at_ts",
    "_extract_period_end_ts",
    "_find_cancelable_subscription",
    "_finish",
    "_inspect_customer_subscriptions",
    "_log",
    "_matches_done_action",
    "_plain",
    "_safe_unlock",
    "_sub_to_dict",
    "_switch_guard",
]
