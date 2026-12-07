from contextlib import nullcontext

import stripe
from app.services.action_common import (
    ActionResult,
    _auto_guard,
    _finish,
    _log,
    _safe_unlock,
    _switch_guard,
    _upsert_pending_subscription_action,
    cancel_key,
    reactivate_key,
)


def _actions_mod():
    from app.services import actions as actions_mod
    return actions_mod


def _sub_to_dict(obj, default_status: str | None = None) -> dict:
    """Normalizes Stripe Subscription objects, plain dicts, and test mocks into a plain dict."""
    if isinstance(obj, dict):
        d = dict(obj)
    elif hasattr(obj, "to_dict"):
        try:
            res = obj.to_dict()
            d = dict(res) if isinstance(res, dict) else {}
        except Exception:
            d = {}
    else:
        d = {}

    if not d:
        sub_id = getattr(obj, "id", None)
        st = getattr(obj, "status", None)
        cap_end = getattr(obj, "cancel_at_period_end", False)
        items = getattr(obj, "items", None)
        d = {
            "id": sub_id if isinstance(sub_id, str) else None,
            "status": st if isinstance(st, str) else default_status,
            "cancel_at_period_end": cap_end if isinstance(cap_end, bool) else False,
        }
        cust_val = getattr(obj, "customer", None)
        if isinstance(cust_val, str):
            d["customer"] = cust_val
        for key in ("current_period_end", "cancel_at", "canceled_at", "ended_at"):
            val = getattr(obj, key, None)
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                d[key] = int(val)
        if isinstance(items, dict):
            d["items"] = items

    if not isinstance(d.get("status"), str) and default_status is not None:
        d["status"] = default_status
    return d


def _extract_period_end_ts(sub: dict) -> int | None:
    for key in ("cancel_at", "current_period_end"):
        val = sub.get(key)
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            return int(val)
    items = (sub.get("items") or {}).get("data") if isinstance(sub.get("items"), dict) else None
    if isinstance(items, list) and items:
        first = items[0] if isinstance(items[0], dict) else _sub_to_dict(items[0])
        val = first.get("current_period_end")
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            return int(val)
    return None


def _extract_canceled_at_ts(sub: dict) -> int | None:
    for key in ("ended_at", "canceled_at", "cancel_at"):
        val = sub.get(key)
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            return int(val)
    return None


def _inspect_customer_subscriptions(
    stripe_customer_id: str,
    subscription_id: str | None = None,
) -> tuple[dict | None, dict | None]:
    """Queries Stripe directly for (cancelable_sub, canceled_sub) without relying on local DB state."""
    stripe_api = _actions_mod().stripe
    if subscription_id:
        try:
            sub = _sub_to_dict(stripe_api.Subscription.retrieve(subscription_id))
            st = sub.get("status")
            if st in ("active", "trialing", "past_due"):
                return sub, None
            if st == "canceled":
                return None, sub
            return None, None
        except stripe.InvalidRequestError:
            pass

    canceled_sub: dict | None = None
    last_err: stripe.StripeError | None = None
    had_success = False

    for st in ("active", "trialing", "past_due"):
        try:
            subs = stripe_api.Subscription.list(customer=stripe_customer_id, status=st, limit=1)
            had_success = True
            data = getattr(subs, "data", None) or (subs.get("data") if isinstance(subs, dict) else None) or []
            if data:
                sub = _sub_to_dict(data[0], default_status=st)
                actual_st = sub.get("status")
                if actual_st in ("active", "trialing", "past_due"):
                    return sub, None
                if actual_st == "canceled" and canceled_sub is None:
                    canceled_sub = sub
        except stripe.StripeError as e:
            last_err = e
            continue

    if canceled_sub is None:
        try:
            subs = stripe_api.Subscription.list(customer=stripe_customer_id, status="canceled", limit=1)
            had_success = True
            data = getattr(subs, "data", None) or (subs.get("data") if isinstance(subs, dict) else None) or []
            if data:
                sub = _sub_to_dict(data[0], default_status="canceled")
                if sub.get("status") == "canceled":
                    canceled_sub = sub
        except stripe.StripeError as e:
            last_err = e

    if not had_success and last_err is not None:
        raise last_err

    return None, canceled_sub


def verify_subscription_state(stripe_customer_id: str, subscription_id: str | None = None) -> dict | None:
    """Re-reads the customer's subscription from Stripe and returns its verified state dict."""
    cancelable_sub, canceled_sub = _inspect_customer_subscriptions(stripe_customer_id, subscription_id)
    sub = cancelable_sub or canceled_sub
    if not sub:
        return None
    return {
        "id": sub.get("id"),
        "status": sub.get("status"),
        "cancel_at_period_end": bool(sub.get("cancel_at_period_end", False)),
        "period_end_ts": _extract_period_end_ts(sub),
        "canceled_at_ts": _extract_canceled_at_ts(sub),
    }


def _find_cancelable_subscription(stripe_customer_id: str) -> str | None:
    try:
        cancelable_sub, _ = _inspect_customer_subscriptions(stripe_customer_id)
        return cancelable_sub.get("id") if cancelable_sub else None
    except stripe.StripeError:
        return None


def _matches_done_action(mode: str, cancelable_sub: dict | None, canceled_sub: dict | None) -> bool:
    """Returns True only if Stripe's live subscription still reflects the outcome implied by a done action."""
    if mode == "period_end":
        return bool(cancelable_sub and cancelable_sub.get("cancel_at_period_end") is True)
    if mode == "immediate":
        return bool(cancelable_sub is None and canceled_sub is not None and canceled_sub.get("status") == "canceled")
    return False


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
    For immediate cancellation with refund, executes/validates the refund BEFORE cancelling in Stripe.
    Always verifies real Stripe subscription state rather than trusting stale idempotency rows."""
    if mode not in ("period_end", "immediate"):
        return ActionResult("rejected", f"Invalid cancellation mode: {mode}")

    actions_mod = _actions_mod()
    stripe_api = actions_mod.stripe

    try:
        cancelable_sub, canceled_sub = _inspect_customer_subscriptions(stripe_customer_id, subscription_id)
    except stripe.StripeError as e:
        return ActionResult("failed", f"Could not verify subscription with Stripe: {e}")

    target_sub = cancelable_sub or canceled_sub
    sub_id = (target_sub.get("id") if target_sub else None) or subscription_id
    base_key = cancel_key(stripe_customer_id, mode, sub_id)

    cm = nullcontext(conn) if conn is not None else pool.connection()
    with cm as c:
        c.execute("select pg_advisory_lock(hashtext(%s))", (base_key,))
        try:
            row = c.execute("select id, status, stripe_ref from actions where idempotency_key=%s", (base_key,)).fetchone()
            exec_key = base_key
            if row and row["status"] == "done":
                if _matches_done_action(mode, cancelable_sub, canceled_sub):
                    if mode == "period_end" and cancelable_sub:
                        return ActionResult(
                            "already_done",
                            "Subscription is already scheduled to cancel at the end of the current billing period",
                            cancelable_sub.get("id") or row["stripe_ref"],
                            subscription_status=cancelable_sub.get("status"),
                            cancel_at_period_end=True,
                            period_end_ts=_extract_period_end_ts(cancelable_sub),
                        )
                    if canceled_sub:
                        return ActionResult(
                            "already_done",
                            "Subscription was already cancelled",
                            canceled_sub.get("id") or row["stripe_ref"],
                            subscription_status="canceled",
                            cancel_at_period_end=False,
                            canceled_at_ts=_extract_canceled_at_ts(canceled_sub),
                        )
                if mode == "period_end" and cancelable_sub is None and canceled_sub is not None:
                    # Old period_end action exists, but Stripe shows it is already canceled.
                    # Never pretend it is still "scheduled"; report real canceled state without calling Stripe cancel/modify.
                    return ActionResult(
                        "already_done",
                        "Subscription is already cancelled in Stripe",
                        canceled_sub.get("id") or row["stripe_ref"],
                        subscription_status="canceled",
                        cancel_at_period_end=False,
                        canceled_at_ts=_extract_canceled_at_ts(canceled_sub),
                    )
                # Stripe state drifted (e.g. customer re-subscribed / reactivated): do not hide behind old 'done' row.
                exec_key = f"{base_key}:t{ticket_id}"
                row = c.execute("select id, status, stripe_ref from actions where idempotency_key=%s", (exec_key,)).fetchone()
                if row and row["status"] == "done" and _matches_done_action(mode, cancelable_sub, canceled_sub):
                    return ActionResult(
                        "already_done",
                        "Subscription cancellation was already completed",
                        row["stripe_ref"],
                        subscription_status=(target_sub or {}).get("status"),
                        cancel_at_period_end=bool((target_sub or {}).get("cancel_at_period_end", False)),
                        period_end_ts=_extract_period_end_ts(target_sub) if target_sub else None,
                        canceled_at_ts=_extract_canceled_at_ts(target_sub) if target_sub else None,
                    )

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

            if cancelable_sub is None and canceled_sub is not None:
                return ActionResult(
                    "already_done",
                    "Subscription is already cancelled in Stripe",
                    canceled_sub.get("id"),
                    subscription_status="canceled",
                    cancel_at_period_end=False,
                    canceled_at_ts=_extract_canceled_at_ts(canceled_sub),
                )

            action_id = _upsert_pending_subscription_action(
                c,
                row,
                ticket_id=ticket_id,
                stripe_customer_id=stripe_customer_id,
                exec_key=exec_key,
                executed_by=executed_by,
                approval_id=approval_id,
            )
            c.commit()

            try:
                if not cancelable_sub or not sub_id:
                    _finish(c, action_id, ticket_id, executed_by, "failed",
                            error="No active Stripe subscription found to cancel")
                    c.commit()
                    return ActionResult("failed", "No active subscription found to cancel", None)

                if mode == "period_end":
                    _sub_to_dict(stripe_api.Subscription.modify(sub_id, cancel_at_period_end=True, idempotency_key=exec_key))
                    verified = _sub_to_dict(stripe_api.Subscription.retrieve(sub_id))
                    st = verified.get("status")
                    cap_end = bool(verified.get("cancel_at_period_end", False))
                    if st == "canceled":
                        _finish(c, action_id, ticket_id, executed_by, "done",
                                stripe_ref=verified.get("id") or sub_id,
                                data={"mode": "period_end", "observed_status": "canceled"})
                        c.commit()
                        return ActionResult(
                            "done",
                            "Subscription is cancelled in Stripe",
                            verified.get("id") or sub_id,
                            subscription_status="canceled",
                            cancel_at_period_end=cap_end,
                            period_end_ts=_extract_period_end_ts(verified),
                            canceled_at_ts=_extract_canceled_at_ts(verified),
                        )
                    if st in ("active", "trialing", "past_due") and cap_end:
                        _finish(c, action_id, ticket_id, executed_by, "done",
                                stripe_ref=verified.get("id") or sub_id,
                                data={"mode": "period_end", "cancel_at_period_end": True})
                        c.commit()
                        return ActionResult(
                            "done",
                            "Subscription set to cancel at end of current billing period",
                            verified.get("id") or sub_id,
                            subscription_status=st,
                            cancel_at_period_end=True,
                            period_end_ts=_extract_period_end_ts(verified),
                        )
                    _finish(c, action_id, ticket_id, executed_by, "failed",
                            error="Stripe did not confirm scheduled cancellation",
                            stripe_ref=verified.get("id") or sub_id,
                            data={"mode": "period_end", "observed_status": st, "cancel_at_period_end": cap_end})
                    c.commit()
                    return ActionResult(
                        "failed",
                        "Stripe did not confirm scheduled cancellation",
                        verified.get("id") or sub_id,
                        subscription_status=st,
                        cancel_at_period_end=cap_end,
                    )

                # Immediate mode: execute prorated refund FIRST before cancelling the subscription in Stripe
                refund_ref = None
                if refund_amount_cents > 0 and charge_id:
                    refund_res = actions_mod.execute_refund(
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
                    cancelled = _sub_to_dict(stripe_api.Subscription.cancel(sub_id, idempotency_key=exec_key))
                except stripe.InvalidRequestError as e:
                    # If subscription was already cancelled in Stripe, verify and treat as done/already cancelled
                    if "canceled" in str(e).lower() or "no such subscription" in str(e).lower():
                        cancelled = {"id": sub_id, "status": "canceled", "note": str(e)}
                    else:
                        raise

                _finish(c, action_id, ticket_id, executed_by, "done", stripe_ref=cancelled.get("id") or sub_id,
                        data={"mode": "immediate", "refund_cents": refund_amount_cents, "refund_ref": refund_ref})
                c.commit()
                return ActionResult(
                    "done",
                    "Subscription cancelled immediately",
                    cancelled.get("id") or sub_id,
                    refund_amount_cents,
                    subscription_status=cancelled.get("status") or "canceled",
                    cancel_at_period_end=bool(cancelled.get("cancel_at_period_end", False)),
                    canceled_at_ts=_extract_canceled_at_ts(cancelled),
                )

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
            _safe_unlock(c, base_key)


def execute_reactivation(
    pool,
    *,
    ticket_id: int,
    stripe_customer_id: str,
    subscription_id: str | None = None,
    executed_by: str = "ai_auto",
    approval_id: int | None = None,
    conn=None,
) -> ActionResult:
    """Removes a scheduled cancellation (cancel_at_period_end=False) atomically with Stripe.
    Verifies subscription ownership and re-reads Stripe state before returning done."""
    stripe_api = _actions_mod().stripe
    try:
        cancelable_sub, canceled_sub = _inspect_customer_subscriptions(stripe_customer_id, subscription_id)
    except stripe.StripeError as e:
        return ActionResult("failed", f"Could not verify subscription with Stripe: {e}")

    target_sub = cancelable_sub or canceled_sub
    if target_sub and isinstance(target_sub.get("customer"), str) and target_sub["customer"] != stripe_customer_id:
        return ActionResult("rejected", "Subscription does not belong to this customer")

    sub_id = (target_sub.get("id") if target_sub else None) or subscription_id
    base_key = reactivate_key(stripe_customer_id, sub_id)

    cm = nullcontext(conn) if conn is not None else pool.connection()
    with cm as c:
        c.execute("select pg_advisory_lock(hashtext(%s))", (base_key,))
        try:
            row = c.execute("select id, status, stripe_ref from actions where idempotency_key=%s", (base_key,)).fetchone()
            exec_key = base_key
            if row and row["status"] == "done":
                if cancelable_sub and not bool(cancelable_sub.get("cancel_at_period_end", False)):
                    return ActionResult(
                        "already_done",
                        "Subscription is already active with no scheduled cancellation",
                        cancelable_sub.get("id") or row["stripe_ref"],
                        subscription_status=cancelable_sub.get("status"),
                        cancel_at_period_end=False,
                        period_end_ts=_extract_period_end_ts(cancelable_sub),
                    )
                if cancelable_sub is None and canceled_sub is not None:
                    return ActionResult(
                        "rejected",
                        "Subscription is already canceled in Stripe and cannot be reactivated",
                        canceled_sub.get("id") or row["stripe_ref"],
                        subscription_status="canceled",
                        cancel_at_period_end=False,
                        canceled_at_ts=_extract_canceled_at_ts(canceled_sub),
                    )
                exec_key = f"{base_key}:t{ticket_id}"
                row = c.execute("select id, status, stripe_ref from actions where idempotency_key=%s", (exec_key,)).fetchone()
                if row and row["status"] == "done" and cancelable_sub and not bool(cancelable_sub.get("cancel_at_period_end", False)):
                    return ActionResult(
                        "already_done",
                        "Subscription reactivation was already completed",
                        row["stripe_ref"],
                        subscription_status=cancelable_sub.get("status"),
                        cancel_at_period_end=False,
                        period_end_ts=_extract_period_end_ts(cancelable_sub),
                    )

            if executed_by == "ai_auto":
                blocked, _ = _switch_guard(c, "cancellation")
                if blocked:
                    code, reason = blocked
                    _log(c, ticket_id, "action_blocked", executed_by,
                         {"code": code, "reason": reason, "mode": "reactivate"})
                    c.commit()
                    return ActionResult("blocked", reason, code=code)

            if cancelable_sub is None and canceled_sub is not None:
                return ActionResult(
                    "rejected",
                    "Subscription is already canceled in Stripe and cannot be reactivated",
                    canceled_sub.get("id"),
                    subscription_status="canceled",
                    cancel_at_period_end=False,
                    canceled_at_ts=_extract_canceled_at_ts(canceled_sub),
                )

            if not cancelable_sub or not sub_id:
                return ActionResult("failed", "No active subscription found to reactivate", None)

            if not bool(cancelable_sub.get("cancel_at_period_end", False)):
                return ActionResult(
                    "already_done",
                    "Subscription is already active with no scheduled cancellation",
                    sub_id,
                    subscription_status=cancelable_sub.get("status"),
                    cancel_at_period_end=False,
                    period_end_ts=_extract_period_end_ts(cancelable_sub),
                )

            action_id = _upsert_pending_subscription_action(
                c,
                row,
                ticket_id=ticket_id,
                stripe_customer_id=stripe_customer_id,
                exec_key=exec_key,
                executed_by=executed_by,
                approval_id=approval_id,
            )
            c.commit()

            try:
                _sub_to_dict(stripe_api.Subscription.modify(sub_id, cancel_at_period_end=False, idempotency_key=exec_key))
                verified = _sub_to_dict(stripe_api.Subscription.retrieve(sub_id))
                if isinstance(verified.get("customer"), str) and verified["customer"] != stripe_customer_id:
                    _finish(c, action_id, ticket_id, executed_by, "failed",
                            error="Subscription does not belong to this customer",
                            stripe_ref=verified.get("id") or sub_id,
                            data={"mode": "reactivate"})
                    c.commit()
                    return ActionResult("rejected", "Subscription does not belong to this customer")

                st = verified.get("status")
                cap_end = bool(verified.get("cancel_at_period_end", False))
                if st in ("active", "trialing", "past_due") and not cap_end:
                    _finish(c, action_id, ticket_id, executed_by, "done",
                            stripe_ref=verified.get("id") or sub_id,
                            data={"mode": "reactivate", "cancel_at_period_end": False, "observed_status": st})
                    c.commit()
                    return ActionResult(
                        "done",
                        "Scheduled cancellation removed; subscription remains active",
                        verified.get("id") or sub_id,
                        subscription_status=st,
                        cancel_at_period_end=False,
                        period_end_ts=_extract_period_end_ts(verified),
                    )

                _finish(c, action_id, ticket_id, executed_by, "failed",
                        error="Stripe did not confirm removal of scheduled cancellation",
                        stripe_ref=verified.get("id") or sub_id,
                        data={"mode": "reactivate", "observed_status": st, "cancel_at_period_end": cap_end})
                c.commit()
                return ActionResult(
                    "failed",
                    "Stripe did not confirm removal of scheduled cancellation",
                    verified.get("id") or sub_id,
                    subscription_status=st,
                    cancel_at_period_end=cap_end,
                    canceled_at_ts=_extract_canceled_at_ts(verified),
                )
            except stripe.StripeError as e:
                _finish(c, action_id, ticket_id, executed_by, "failed", error=str(e), data={"mode": "reactivate"})
                c.commit()
                return ActionResult("failed", f"Stripe reactivation failed: {e}")
        except Exception:
            try:
                c.rollback()
            except Exception:
                pass
            raise
        finally:
            _safe_unlock(c, base_key)
