from datetime import datetime, timedelta, timezone
from typing import Iterator

import stripe


def _orch():
    from app.services import orchestrator as orch
    return orch


def _answer_general(
    ticket_id: int,
    text: str,
    status: str,
    history: list | None = None,
    customer_ref: str | None = None,
    include_account: bool = True,
) -> Iterator[dict]:
    """Answers a general product or account question without altering ticket status."""
    orch = _orch()
    try:
        account_summary = None
        if include_account:
            with orch.pool.connection() as conn:
                account_summary = orch.fetch_account_summary(conn, customer_ref)
        reply = orch.general_answer(text, history, account_summary)
        try:
            from app.services.judge import maybe_sample_supportpilot_answer
            maybe_sample_supportpilot_answer(
                customer_message=text,
                response_text=reply,
                account_info=account_summary,
                history=history,
                db_pool=orch.pool,
            )
        except Exception:
            pass
    except Exception:
        orch.log.exception("general answer failed for ticket %s", ticket_id)
        reply = orch.replies.held(status, ticket_id) if status in orch.HELD else orch.replies.not_automatic_yet(ticket_id)
    yield orch._end(ticket_id, reply, status)


def _handle_reactivation(ticket_id: int, user_id: str, r, u=None) -> Iterator[dict]:
    """Handles removing a scheduled subscription cancellation (cancel_at_period_end=False).
    Requires customer confirmation before updating Stripe, and verifies live Stripe state afterwards."""
    orch = _orch()
    with orch.pool.connection() as conn:
        try:
            scid = orch.get_stripe_customer_id(conn, user_id)
        except orch.CustomerNotLinked:
            scid = None
    if scid is None:
        yield orch._end(ticket_id, orch.replies.not_linked(), "open", use_case="cancellation")
        return

    with orch.pool.connection() as conn:
        conn.execute("update tickets set stripe_customer_id=%s where id=%s and stripe_customer_id is null",
                     (scid, ticket_id))

    also = orch.replies.also_mentioned(r.also) if r.also else ""
    confirmed = bool(getattr(u, "confirmed_reactivation", False)) if u else False

    if not confirmed:
        yield orch._status("Checking your subscription…")
        try:
            sub_state = orch.actions.verify_subscription_state(scid)
        except stripe.StripeError as e:
            yield orch._end(
                ticket_id,
                f"I couldn't verify your subscription status with Stripe right now ({e}). I've transferred this to our support team to assist you.",
                "needs_human",
                use_case="cancellation",
                handoff_reason=f"stripe verification failed: {e}",
            )
            return

        with orch.pool.connection() as conn:
            orch._log(conn, ticket_id, "facts_checked", "system", {
                "customer_exists": True,
                "stripe_customer_id": scid,
                "subscription_id": (sub_state or {}).get("id"),
                "stripe_status": (sub_state or {}).get("status"),
                "cancel_at_period_end": (sub_state or {}).get("cancel_at_period_end"),
                "period_end_ts": (sub_state or {}).get("period_end_ts"),
            })

        reply_text, ticket_status, resolved_by, handoff_reason = orch.replies.reactivation_confirm_prompt(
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
        yield orch._end(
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
    with orch.pool.connection() as conn:
        limits_data = orch.load_limits(conn, "cancellation")
        history = orch.load_history(conn, scid)

    plan = orch.plan_refund(r.intent, [], history, limits_data, now)
    d = plan.decision
    with orch.pool.connection() as conn:
        orch._log(conn, ticket_id, "rule_decision", "system", {
            "intent": r.intent, "plan": plan.kind, "charge_id": None,
            "outcome": d.outcome.value if d else None, "rule": d.rule if d else None,
            "reason": d.reason if d else None, "amount_cents": 0,
        })

    if d and d.outcome == orch.Outcome.NEEDS_APPROVAL:
        yield orch._request_approval(ticket_id, None, 0, "cancellation", d.rule, d.reason, False, also,
                                     action_type="cancel_subscription", mode="reactivate")
        return

    yield orch._status("Updating your subscription…")
    res = orch.actions.execute_reactivation(
        orch.pool,
        ticket_id=ticket_id,
        stripe_customer_id=scid,
        executed_by="ai_auto",
    )
    if res.status == "blocked":
        yield orch._request_approval(ticket_id, None, 0, "cancellation", res.code, res.reason, False, also,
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
            reply_text, ticket_status, resolved_by, handoff_reason = orch.replies.reactivation_reply_from_state(
                sub_state, just_executed=False, ticket_id=ticket_id
            )
            yield orch._end(
                ticket_id,
                reply_text + (also if ticket_status == "resolved_by_ai" else ""),
                ticket_status,
                use_case="cancellation",
                resolved_by=resolved_by,
                handoff_reason=handoff_reason,
            )
            return

        yield orch._end(
            ticket_id,
            f"We couldn't update your subscription in Stripe right now ({res.reason}). I have transferred this to our support team to assist you directly.",
            "needs_human",
            use_case="cancellation",
            handoff_reason=f"reactivation {res.status}: {res.reason}",
        )
        return

    # Always re-read live Stripe subscription state before claiming the scheduled cancellation is removed.
    try:
        sub_state = orch.actions.verify_subscription_state(scid, subscription_id=res.stripe_ref)
    except stripe.StripeError as e:
        yield orch._end(
            ticket_id,
            f"We could not verify your subscription status with Stripe right now ({e}). I have transferred this to our support team to confirm and follow up with you.",
            "needs_human",
            use_case="cancellation",
            handoff_reason=f"stripe verification failed after reactivation: {e}",
        )
        return

    with orch.pool.connection() as conn:
        orch._log(conn, ticket_id, "subscription_state_verified", "system", {
            "mode": "reactivate",
            "action_status": res.status,
            "stripe_subscription_id": (sub_state or {}).get("id") or res.stripe_ref,
            "stripe_status": (sub_state or {}).get("status"),
            "cancel_at_period_end": (sub_state or {}).get("cancel_at_period_end"),
            "period_end_ts": (sub_state or {}).get("period_end_ts"),
            "canceled_at_ts": (sub_state or {}).get("canceled_at_ts"),
        })

    reply_text, ticket_status, resolved_by, handoff_reason = orch.replies.reactivation_reply_from_state(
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
    yield orch._end(
        ticket_id,
        reply_text + (also if ticket_status == "resolved_by_ai" else ""),
        ticket_status,
        card=sub_card,
        use_case="cancellation",
        resolved_by=resolved_by,
        handoff_reason=handoff_reason,
    )


def _handle_paired_cancellation(
    *,
    orch,
    ticket_id: int,
    scid: str,
    r,
    plan,
    history,
    now: datetime,
    wants_imm: bool,
    wants_period_end: bool,
    base_msg: str,
    refund_card: dict,
) -> Iterator[dict]:
    """Handles a combined refund + cancellation request after the refund succeeded without double-refunding."""
    if wants_imm or wants_period_end:
        refunded_charge = orch.ChargeFacts(
            plan.charge.charge_id,
            plan.charge.amount_cents,
            plan.charge.amount_cents,
            plan.charge.created_at,
            plan.charge.period_start,
            plan.charge.period_end,
        )
        with orch.pool.connection() as conn:
            cancel_limits = orch.load_limits(conn, "cancellation")
            orch._log(conn, ticket_id, "paired_cancellation_evaluated", "system", {
                "wants_immediate": wants_imm,
                "wants_period_end": wants_period_end,
            })
        d_cancel = orch.decide_cancellation(refunded_charge, wants_imm, history, cancel_limits, now)
        c_mode = (
            "immediate"
            if d_cancel.rule in ("CANCEL_IMMEDIATE_PARTIAL_REFUND", "CANCEL_IMMEDIATE_NO_REFUND")
            else "period_end"
        )
        if d_cancel.outcome == orch.Outcome.ALLOW:
            yield orch._status("Updating your subscription…")
            c_res = orch.actions.execute_cancellation(
                orch.pool,
                ticket_id=ticket_id,
                stripe_customer_id=scid,
                mode=c_mode,
                refund_amount_cents=0,
                charge_id=plan.charge.charge_id,
                executed_by="ai_auto",
            )
            if c_res.status in ("done", "already_done"):
                try:
                    sub_state = orch.actions.verify_subscription_state(scid, subscription_id=c_res.stripe_ref)
                except stripe.StripeError as e:
                    yield orch._end(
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
                c_text, c_status, c_resolved_by, c_handoff = orch.replies.cancellation_reply_from_state(
                    sub_state,
                    mode=c_mode,
                    amount_cents=0,
                    just_executed=(c_res.status == "done"),
                    wants_immediate_denied_old_charge=wants_imm_denied_old,
                    wants_immediate_requested=wants_imm,
                    ticket_id=ticket_id,
                )
                sep = " " if base_msg.rstrip().endswith((".", "!", "?")) else ". "
                yield orch._end(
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
                yield orch._request_approval(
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
            yield orch._end(
                ticket_id,
                f"{base_msg} However, I could not cancel your subscription automatically ({c_res.reason}), so I've handed ticket #{ticket_id} to our support team.",
                "needs_human",
                card=refund_card,
                use_case=r.use_case,
                handoff_reason=f"paired cancellation {c_res.status}: {c_res.reason}",
            )
            return
        if d_cancel.outcome == orch.Outcome.NEEDS_APPROVAL:
            yield orch._request_approval(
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
    yield orch._end(
        ticket_id,
        f"{base_msg.rstrip()}{sep}Do you also want me to cancel now or at period end?",
        "waiting_for_customer",
        card=refund_card,
        use_case=r.use_case,
    )


def _handle_refund(ticket_id: int, user_id: str, r, u=None, *, customer_reason: str | None = None) -> Iterator[dict]:
    orch = _orch()
    with orch.pool.connection() as conn:
        try:
            scid = orch.get_stripe_customer_id(conn, user_id)
        except orch.CustomerNotLinked:
            scid = None
    if scid is None:
        yield orch._end(ticket_id, orch.replies.not_linked(), "open", use_case=r.use_case)
        return

    yield orch._status("Checking your payments…")
    charges = orch.fetch_charge_facts(scid)          # Facts from Stripe, never customer text
    now = datetime.now(timezone.utc)
    with orch.pool.connection() as conn:
        limits_data = orch.load_limits(conn, r.use_case)
        history = orch.load_history(conn, scid)
        conn.execute(
            "update tickets set stripe_customer_id=coalesce(stripe_customer_id, %s), "
            "customer_id=coalesce(customer_id, (select id from customers where cloudnotes_user_id=%s::uuid limit 1)) "
            "where id=%s",
            (scid, user_id, ticket_id),
        )
        orch._log(conn, ticket_id, "facts_checked", "system", {
            "customer_exists": True,
            "stripe_customer_id": scid,
            "recent_charges": [
                {"charge_id": c.charge_id, "amount": c.amount_cents, "amount_cents": c.amount_cents,
                 "currency": "usd", "refunded_cents": c.refunded_cents, "status": "succeeded",
                 "created_at": c.created_at.isoformat()}
                for c in charges[:10]
            ]
        })

    det_imm = orch.detect_immediate_cancel(customer_reason)
    det_period_end = orch.detect_period_end_cancel(customer_reason)
    llm_imm = bool(getattr(u, "wants_immediate_cancel", False))

    # Ambiguous or conflicting cancellation timing: ask customer instead of risking an unintended immediate cancel/refund
    if r.intent == "cancel_subscription" and (
        (det_imm and det_period_end)
        or (llm_imm and det_period_end and not det_imm)
    ):
        yield orch._end(
            ticket_id,
            "Just to make sure I process your cancellation the way you prefer — should I schedule it for the end of your current billing period (keeping Pro access until then), or cancel immediately right now?",
            "waiting_for_customer",
            use_case=r.use_case,
        )
        return

    wants_imm = det_imm or llm_imm
    wants_period_end = det_period_end and not wants_imm
    target_period = getattr(u, "target_period", "latest") if u else "latest"
    requested_amount_cents = (
        getattr(u, "requested_amount_cents", None) if u else None
    ) or orch.extract_requested_amount_cents(customer_reason)
    plan = orch.plan_refund(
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
    with orch.pool.connection() as conn:
        orch._log(conn, ticket_id, "rule_decision", "system", {
            "intent": r.intent, "plan": plan.kind,
            "charge_id": plan.charge.charge_id if plan.charge else None,
            "outcome": d.outcome.value if d else None, "rule": d.rule if d else None,
            "reason": d.reason if d else None, "amount_cents": d.amount_cents if d else 0})

    also = orch.replies.also_mentioned(r.also) if r.also else ""
    if getattr(plan, "extra_duplicates", 0) > 0:
        also += f" Note: I also found {plan.extra_duplicates} more duplicate charge(s) on your account—please send another message if you'd like me to review those next."
    is_dup = r.intent == "duplicate_charge"

    if plan.kind == "no_payments":
        if r.intent == "cancel_subscription":
            try:
                sub_state = orch.actions.verify_subscription_state(scid)
            except stripe.StripeError as e:
                yield orch._end(
                    ticket_id,
                    "I couldn't verify your subscription status with Stripe right now. I've transferred this to our support team to assist you.",
                    "needs_human",
                    use_case="cancellation",
                    handoff_reason=f"stripe verification failed: {e}",
                )
                return
            reply_text, ticket_status, resolved_by, handoff_reason = orch.replies.cancellation_reply_from_state(
                sub_state,
                mode="period_end",
                just_executed=False,
                ticket_id=ticket_id,
            )
            yield orch._end(
                ticket_id,
                reply_text + (also if ticket_status == "resolved_by_ai" else ""),
                ticket_status,
                use_case="cancellation",
                resolved_by=resolved_by,
                handoff_reason=handoff_reason,
            )
            return
        yield orch._end(ticket_id, orch.replies.no_payments_found(), "open", use_case=r.use_case)
        return
    if plan.kind == "no_duplicate":
        yield orch._end(ticket_id, orch.replies.no_duplicate_found(), "open", use_case=r.use_case)
        return

    # Velocity check runs only before autonomous money movement
    if d and d.outcome == orch.Outcome.ALLOW and d.amount_cents > 0:
        with orch.pool.connection() as conn:
            unusual = orch.limits.detect_unusual_activity(conn, scid, ticket_id)
            if unusual:
                orch._log(conn, ticket_id, "unusual_activity_detected", "ai", unusual)
                orch.audit.create_security_alert(
                    conn,
                    kind="repeated_refunds",
                    severity="high",
                    actor_ref=scid,
                    ticket_id=ticket_id,
                    summary=f"Unusual / repeated refund velocity detected on Ticket #{ticket_id}",
                    details=unusual,
                )
        if unusual:
            yield orch._end(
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
        if d.outcome == orch.Outcome.BLOCK:
            yield orch._end(ticket_id, orch.replies.declined(d.rule, ticket_id) + also, "resolved_by_ai",
                            use_case=r.use_case, resolved_by="ai")
            return
        if d.outcome == orch.Outcome.NEEDS_APPROVAL:
            yield orch._request_approval(ticket_id, plan.charge, d.amount_cents, r.use_case, d.rule, d.reason, False, also,
                                         action_type="cancel_subscription", mode=mode)
            return

        yield orch._status("Processing your cancellation…")
        sub_id = plan.subscription.id if (plan and getattr(plan, "subscription", None)) else None
        res = orch.actions.execute_cancellation(
            orch.pool, ticket_id=ticket_id, stripe_customer_id=scid, mode=mode,
            refund_amount_cents=d.amount_cents, charge_id=plan.charge.charge_id if plan.charge else None,
            subscription_id=sub_id,
            executed_by="ai_auto"
        )
        if res.status == "blocked":
            yield orch._request_approval(ticket_id, plan.charge, d.amount_cents, r.use_case, res.code, res.reason, False, also,
                                         action_type="cancel_subscription", mode=mode)
            return
        if res.status not in ("done", "already_done"):
            if "no active subscription" in (res.reason or "").lower() or "no cancelable subscription" in (res.reason or "").lower():
                reply_text, ticket_status, resolved_by, handoff_reason = orch.replies.cancellation_reply_from_state(
                    None,
                    mode=mode,
                    just_executed=False,
                    ticket_id=ticket_id,
                )
                yield orch._end(
                    ticket_id,
                    reply_text,
                    ticket_status,
                    use_case="cancellation",
                    handoff_reason=handoff_reason,
                )
                return
            yield orch._end(
                ticket_id,
                "We encountered an issue while processing your cancellation. I have transferred this to our support team to complete manually for you.",
                "needs_human",
                use_case="cancellation",
                handoff_reason=f"cancellation {res.status}: {res.reason}",
            )
            return

        # Always re-read live Stripe subscription state before telling the customer anything about cancellation.
        try:
            sub_state = orch.actions.verify_subscription_state(scid, subscription_id=res.stripe_ref)
        except stripe.StripeError as e:
            yield orch._end(
                ticket_id,
                "We could not verify your subscription status with Stripe right now. I have transferred this to our support team to confirm and follow up with you.",
                "needs_human",
                use_case="cancellation",
                handoff_reason=f"stripe verification failed after cancellation: {e}",
            )
            return

        with orch.pool.connection() as conn:
            orch._log(conn, ticket_id, "subscription_state_verified", "system", {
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
        reply_text, ticket_status, resolved_by, handoff_reason = orch.replies.cancellation_reply_from_state(
            sub_state,
            mode=mode,
            amount_cents=d.amount_cents,
            just_executed=(res.status == "done"),
            wants_immediate_denied_old_charge=wants_imm_denied_old,
            wants_immediate_requested=wants_imm,
            ticket_id=ticket_id,
        )
        yield orch._end(
            ticket_id,
            reply_text + (also if ticket_status == "resolved_by_ai" else ""),
            ticket_status,
            use_case="cancellation",
            resolved_by=resolved_by,
            handoff_reason=handoff_reason,
        )
        return

    if d.outcome == orch.Outcome.BLOCK:
        yield orch._end(
            ticket_id,
            orch.replies.declined(d.rule, ticket_id, detail=d.reason if d.rule == "EXCEEDS_CHARGE_AMOUNT" else None) + also,
            "resolved_by_ai",
            use_case=r.use_case,
            resolved_by="ai",
        )
        return

    if d.outcome == orch.Outcome.NEEDS_APPROVAL:
        yield orch._request_approval(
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

    # ALLOW: execute_refund re-checks Stripe live before moving funds
    yield orch._status("Processing your refund…")
    res = orch.actions.execute_refund(
        orch.pool, ticket_id=ticket_id, stripe_customer_id=scid, charge_id=plan.charge.charge_id,
        amount_cents=d.amount_cents, executed_by="ai_auto", use_case=r.use_case)

    if res.status in ("done", "already_done"):
        refund_card = {
            "kind": "refund_status",
            "title": "Refund Processed via Stripe" if res.status == "done" else "Refund Already Completed",
            "amount": orch.replies.money(res.amount_cents),
            "status": "succeeded",
            "ticket_id": ticket_id,
        }
        base_msg = (
            orch.replies.refund_done(res.amount_cents, is_dup)
            if res.status == "done"
            else orch.replies.refund_already_done(res.amount_cents)
        )

        # Multi-intent: refund + cancellation in the same message. Never leave the user subscribed silently,
        # and never issue a second refund for the same charge.
        if r.also == "cancellation":
            yield from _handle_paired_cancellation(
                orch=orch,
                ticket_id=ticket_id,
                scid=scid,
                r=r,
                plan=plan,
                history=history,
                now=now,
                wants_imm=wants_imm,
                wants_period_end=wants_period_end,
                base_msg=base_msg,
                refund_card=refund_card,
            )
            return

        yield orch._end(ticket_id, base_msg + also, "resolved_by_ai",
                        card=refund_card, use_case=r.use_case, resolved_by="ai")
    elif res.status == "blocked":      # Limit/cap hit inside the lock: hand off to approval
        yield orch._request_approval(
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
    else:                              # rejected / failed: never claim the refund succeeded
        yield orch._end(ticket_id, orch.replies.action_failed(ticket_id), "needs_human", use_case=r.use_case,
                        handoff_reason=f"refund {res.status}: {res.reason}")
