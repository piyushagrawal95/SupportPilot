from datetime import datetime, timedelta

from app.domain.decisions import Decision, Outcome
from app.domain.facts import ChargeFacts, CustomerHistory, Limits

DUPLICATE_WINDOW = timedelta(days=60)
FULL_REFUND_WINDOW = timedelta(days=7)
PARTIAL_REFUND_WINDOW = timedelta(days=30)


def _check_aware(now: datetime, charge: ChargeFacts) -> None:
    """Safety check: both datetimes must be timezone-aware, otherwise fail fast."""
    if now.tzinfo is None or charge.created_at.tzinfo is None:
        raise ValueError("datetimes must be timezone-aware")


def refundable_cents(charge: ChargeFacts) -> int:
    """Remaining refundable balance: original amount minus previously refunded cents (never negative)."""
    return max(charge.amount_cents - charge.refunded_cents, 0)


def unused_cents(charge: ChargeFacts, now: datetime) -> int:
    """Prorated refund calculation: amount * remaining_time / full_period.
    Uses integer division rounding down to avoid floating-point drift."""
    if charge.period_start is None or charge.period_end is None:
        return 0
    total = int((charge.period_end - charge.period_start).total_seconds())
    left = int((charge.period_end - now).total_seconds())
    if total <= 0 or left <= 0:
        return 0
    left = min(left, total)
    amount = charge.amount_cents * left // total
    return min(amount, refundable_cents(charge))


def _switch_check(amount, rule, limits: Limits) -> Decision | None:
    """Three global/use-case switches checked on EVERY automatic action (with or without money):
    kill switch, watching mode, and per-use-case auto mode.
    Returns NEEDS_APPROVAL if any switch blocks automation, otherwise None."""
    checks = [
        (not limits.ai_enabled, "AI_SWITCHED_OFF", "AI is switched off"),
        (limits.watching_mode, "WATCHING_MODE", "Watching mode: AI only suggests"),
        (not limits.auto_mode_for_case, "AUTO_MODE_OFF", "Automatic mode is off for this case type"),
    ]
    for failed, gate_rule, gate_reason in checks:
        if failed:
            return Decision(Outcome.NEEDS_APPROVAL, gate_rule, f"{gate_reason} (eligible under {rule})", amount)
    return None


def _gate(amount, rule, reason, history: CustomerHistory, limits: Limits) -> Decision:
    """Gate for money-moving actions: switches first, then $50 auto-refund limit,
    1 auto refund per 30 days, and daily cap. Returns ALLOW only if all pass, else NEEDS_APPROVAL."""
    blocked = _switch_check(amount, rule, limits)
    if blocked:
        return blocked
    checks = [
        (amount > limits.auto_refund_limit_cents, "OVER_AUTO_LIMIT", "Amount is above the automatic limit"),
        (history.auto_refund_in_last_30_days, "ONE_AUTO_REFUND_PER_30_DAYS", "Customer already had an automatic refund in the last 30 days"),
        (limits.auto_refunded_today_cents + amount > limits.daily_cap_cents, "DAILY_CAP", "Daily automatic refund cap would be exceeded"),
    ]
    for failed, gate_rule, gate_reason in checks:
        if failed:
            return Decision(Outcome.NEEDS_APPROVAL, gate_rule, f"{gate_reason} (eligible under {rule})", amount)
    return Decision(Outcome.ALLOW, rule, reason, amount)


def _gate_no_money(rule, reason, limits: Limits) -> Decision:
    """No-money actions (cancel at period end, card update link) check only the three switches;
    dollar limits and the 30-day customer limit do not apply."""
    return _switch_check(0, rule, limits) or Decision(Outcome.ALLOW, rule, reason, 0)


def decide_refund_request(
    charge,
    history,
    limits,
    now,
    requested_amount_cents: int | None = None,
) -> Decision:
    """Standard refund request (Use Case 4): <=7 days full refund, 8-30 days prorated unused portion, >30 days BLOCK.
    Explicit requested_amount_cents is always validated against original charge and remaining refundable balance."""
    _check_aware(now, charge)
    refundable = refundable_cents(charge)
    if refundable == 0:
        return Decision(Outcome.BLOCK, "ALREADY_REFUNDED", "This payment is already fully refunded")

    age = max(now - charge.created_at, timedelta(0))
    if age <= FULL_REFUND_WINDOW:
        eligible = refundable
        rule = "REFUND_FULL_7_DAYS"
        reason = "Payment is within 7 days: full refund"
    elif age <= PARTIAL_REFUND_WINDOW:
        eligible = unused_cents(charge, now)
        if eligible == 0:
            return Decision(Outcome.BLOCK, "NO_UNUSED_PORTION", "No unused part of the period is left to refund")
        rule = "REFUND_PARTIAL_30_DAYS"
        reason = "Payment is 8 to 30 days old: refund for the unused part"
    else:
        return Decision(Outcome.BLOCK, "REFUND_WINDOW_EXPIRED", "Payment is older than 30 days")

    target_amount = eligible
    if requested_amount_cents is not None and requested_amount_cents > 0:
        if requested_amount_cents > refundable:
            return Decision(
                Outcome.BLOCK,
                "EXCEEDS_CHARGE_AMOUNT",
                (
                    f"Requested refund of ${requested_amount_cents / 100:.2f} exceeds the remaining "
                    f"refundable balance (${refundable / 100:.2f}) on your payment of ${charge.amount_cents / 100:.2f}"
                ),
            )
        target_amount = min(requested_amount_cents, eligible)

    return _gate(target_amount, rule, reason, history, limits)


def decide_duplicate_refund(charge, history, limits, now) -> Decision:
    """Duplicate charge (Use Case 1): full refund within 60 days, BLOCK afterwards.
    Whether charges are true duplicates is established upstream from Stripe facts."""
    _check_aware(now, charge)
    refundable = refundable_cents(charge)
    if refundable == 0:
        return Decision(Outcome.BLOCK, "ALREADY_REFUNDED", "This payment is already fully refunded")
    if now - charge.created_at > DUPLICATE_WINDOW:
        return Decision(Outcome.BLOCK, "DUPLICATE_WINDOW_EXPIRED", "Duplicate was reported after 60 days")
    return _gate(refundable, "DUPLICATE_FULL_REFUND", "Confirmed duplicate charge: full refund", history, limits)


def decide_cancellation(charge, wants_immediate, history, limits, now) -> Decision:
    """Cancellation request (Use Case 2).
    Default: cancel at billing period end with no refund.
    Immediate cancel + prorated refund applies only when requested and within 30 days of the last payment."""
    _check_aware(now, charge)
    if not wants_immediate:
        return _gate_no_money("CANCEL_AT_PERIOD_END", "Plan ends at the end of the current billing period", limits)

    if now - charge.created_at > PARTIAL_REFUND_WINDOW:
        return _gate_no_money(
            "CANCEL_AT_PERIOD_END",
            "Payment is older than 30 days so immediate refund cannot be issued; subscription cancelled at period end",
            limits,
        )

    amount = unused_cents(charge, now)
    if amount == 0:
        if refundable_cents(charge) == 0:
            return _gate_no_money(
                "CANCEL_IMMEDIATE_NO_REFUND",
                "Immediate cancellation ($0 additional refund because the payment was already refunded)",
                limits,
            )
        return _gate_no_money("CANCEL_AT_PERIOD_END", "Nothing left to refund, plan ends at the end of the billing period", limits)
    return _gate(amount, "CANCEL_IMMEDIATE_PARTIAL_REFUND", "Immediate cancellation with refund for the unused part", history, limits)


def decide_failed_payment_link(limits) -> Decision:
    """Failed payment (Use Case 3): send the customer a card-update link (no money movement, switches only)."""
    return _gate_no_money("SEND_UPDATE_CARD_LINK", "Send the customer a secure link to update their card", limits)


def decide_reactivation(limits: Limits) -> Decision:
    """Remove scheduled cancellation (cancel_at_period_end=False); no money movement, switches only."""
    return _gate_no_money(
        "REMOVE_SCHEDULED_CANCELLATION",
        "Remove the scheduled cancellation and keep the subscription active",
        limits,
    )


ALWAYS_HUMAN = {"dispute", "account_deletion", "payment_details_change"}


def decide_always_human(kind: str) -> Decision:
    """Disputes, account deletion, and payment-details changes are always human-only, never automated."""
    if kind not in ALWAYS_HUMAN:
        raise ValueError(f"unknown kind: {kind}")
    return Decision(Outcome.HUMAN_ONLY, f"ALWAYS_HUMAN_{kind.upper()}", f"{kind} is always handled by a human, never automatically")