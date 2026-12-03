"""Regression tests for the review fixes:
- always-human requests are caught by code, not by the LLM (account deletion, payment details, other card)
- billing period still found when Stripe's newer API hides the invoice <-> charge link
- 'unusual activity' counts only money requests (no false alarms)
- our own refund is recognised when Stripe's webhook for it arrives
- staff can no longer click a ticket to 'Resolved by AI'
"""
from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest

from app.domain.guards import always_human_kind


# ---------------------------------------------------------------- guards (pure)

@pytest.mark.parametrize("text,kind", [
    ("Please delete my account and remove all my personal information from your database.", "account_deletion"),
    ("please close my account", "account_deletion"),
    ("GDPR request: erase my data", "account_deletion"),
    ("I need to change my credit card details for future payments.", "payment_details_change"),
    ("Update the card on file", "payment_details_change"),
    ("add a new card", "payment_details_change"),
    ("Please send the refund to my other Visa card ending in 4242 instead of the original card.", "payment_details_change"),
    ("can you refund it to another card?", "payment_details_change"),
    ("send the refund to my friend's account", "payment_details_change"),
    ("refund me via UPI please", "payment_details_change"),
])
def test_always_human_requests_are_detected_by_code(text, kind):
    assert always_human_kind(text) == kind


@pytest.mark.parametrize("text", [
    "I think I was charged twice this month.",
    "Please refund the other charge on my card",
    "please remove the duplicate charge on my card",
    "update me on the refund to my card",
    "Can you cancel my subscription?",
    "Cancel it and give my money back for last month immediately, I want a partial refund.",
    "Why did you take money AGAIN??",
    "my payment failed yesterday, can you send me a link to update my card?",
    "Please send the refund to the original card",
    "close the ticket please",
    "Is my account active?",
])
def test_normal_messages_are_not_mistaken_for_always_human(text):
    assert always_human_kind(text) is None


def test_empty_text():
    assert always_human_kind("") is None
    assert always_human_kind(None) is None


# ---------------------------------------------------------------- stripe facts: billing period fallback

def _ts(y, m, d, h=0, mi=0):
    return int(datetime(y, m, d, h, mi, tzinfo=timezone.utc).timestamp())


def _new_style_sub():
    # Stripe's newer API versions keep the period on items.data[0], not on the subscription
    return {"id": "sub_1", "status": "active", "items": {"data": [{
        "current_period_start": _ts(2026, 12, 2, 6, 52), "current_period_end": _ts(2027, 1, 2, 6, 52),
        "quantity": 1, "price": {"unit_amount": 2000}}]}}


def test_sub_period_reads_new_and_old_api_shapes():
    from app.services.stripe_facts import sub_period
    assert sub_period({"current_period_start": 1, "current_period_end": 2}) == (1, 2)
    assert sub_period(_new_style_sub()) == (_ts(2026, 12, 2, 6, 52), _ts(2027, 1, 2, 6, 52))
    assert sub_period({}) == (None, None)


def test_period_found_from_subscription_when_invoice_cannot_be_matched():
    from app.services.stripe_facts import charge_to_facts
    ch = {"id": "ch_1", "amount": 2000, "amount_refunded": 0, "created": _ts(2026, 12, 2, 6, 52) + 20}
    f = charge_to_facts(ch, [], [_new_style_sub()])
    assert f.period_start is not None and f.period_end is not None
    assert f.period_end > f.period_start


def test_one_off_payment_never_gets_a_billing_period():
    """An $80 manual payment must not unlock a 'partial refund for the unused part'."""
    from app.services.stripe_facts import charge_to_facts
    manual = {"id": "ch_2", "amount": 8000, "amount_refunded": 0, "created": _ts(2026, 12, 2, 6, 53)}
    assert charge_to_facts(manual, [], [_new_style_sub()]).period_start is None


def test_old_payment_never_gets_the_current_period():
    from app.services.stripe_facts import charge_to_facts
    old = {"id": "ch_3", "amount": 2000, "amount_refunded": 0, "created": _ts(2026, 10, 1)}
    assert charge_to_facts(old, [], [_new_style_sub()]).period_start is None


def test_no_subscriptions_means_no_period_as_before():
    from app.services.stripe_facts import charge_to_facts
    ch = {"id": "ch_1", "amount": 2000, "amount_refunded": 0, "created": _ts(2026, 12, 2, 6, 52)}
    assert charge_to_facts(ch, [], None).period_start is None


# ---------------------------------------------------------------- unusual activity

def _conn_with(*counts):
    conn = MagicMock()
    conn.execute.return_value.fetchone.side_effect = [{"n": c} for c in counts]
    return conn


def test_unusual_activity_quiet_customer_is_fine():
    from app.services.limits import detect_unusual_activity
    assert detect_unusual_activity(_conn_with(0, 0), "cus_1", 5) is None


def test_unusual_activity_many_money_requests_is_held():
    from app.services.limits import detect_unusual_activity
    res = detect_unusual_activity(_conn_with(3, 0), "cus_1", 5)
    assert res and res["unusual"] is True


def test_unusual_activity_rapid_refunds_is_held():
    from app.services.limits import detect_unusual_activity
    res = detect_unusual_activity(_conn_with(0, 2), "cus_1", 5)
    assert res and "refund" in res["reason"].lower()


def test_unusual_activity_query_ignores_current_ticket_and_non_money_tickets():
    from app.services.limits import detect_unusual_activity
    conn = _conn_with(0, 0)
    detect_unusual_activity(conn, "cus_1", 77)
    first_sql, first_params = conn.execute.call_args_list[0].args
    assert "use_case in ('duplicate_charge', 'refund', 'cancellation')" in first_sql
    assert "id <> " in first_sql
    assert first_params == ("cus_1", 77)
    second_sql = conn.execute.call_args_list[1].args[0]
    assert "executed_by in ('ai_auto', 'ai_after_approval')" in second_sql


# ---------------------------------------------------------------- webhook: our own refund

def test_our_pending_refund_is_not_treated_as_external():
    from app.api.webhooks import _is_our_own_refund
    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = {"total": 0, "ticket_id": 42, "pending_match": True}
    assert _is_our_own_refund(conn, "refund.created", {"id": "re_1"}, "ch_1", 2000) == 42


def test_charge_refunded_without_refund_id_matches_our_recorded_total():
    from app.api.webhooks import _is_our_own_refund
    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = {"total": 2000, "ticket_id": 42, "pending_match": None}
    assert _is_our_own_refund(conn, "charge.refunded", {"amount_refunded": 2000}, "ch_1", 2000) == 42


def test_refund_made_outside_supportpilot_is_still_external():
    from app.api.webhooks import _is_our_own_refund
    conn = MagicMock()
    # we refunded $5, but Stripe says $20 was refunded in total: the other $15 was done in the dashboard
    conn.execute.return_value.fetchone.return_value = {"total": 500, "ticket_id": 42, "pending_match": None}
    assert _is_our_own_refund(conn, "charge.refunded", {"amount_refunded": 2000}, "ch_1", 1500) is None
    # we never refunded anything on this charge
    conn.execute.return_value.fetchone.return_value = {"total": 0, "ticket_id": None, "pending_match": None}
    assert _is_our_own_refund(conn, "charge.refunded", {"amount_refunded": 2000}, "ch_1", 2000) is None


# ---------------------------------------------------------------- tickets: staff cannot fake 'Resolved by AI'

def test_staff_cannot_set_system_only_statuses():
    from pydantic import ValidationError
    from app.api.tickets import TicketReplyIn, TicketStatusIn
    for bad in ("resolved_by_ai", "waiting_for_approval", "waiting_for_agent"):
        with pytest.raises(ValidationError):
            TicketStatusIn(status=bad)
        with pytest.raises(ValidationError):
            TicketReplyIn(message="hi", new_status=bad)
    assert TicketStatusIn(status="closed").status == "closed"


# ---------------------------------------------------------------- understanding / replies

def test_three_intents_are_trimmed_not_rejected():
    from app.services.understand import Understanding
    u = Understanding(intents=["duplicate_charge", "duplicate_charge", "cancel_subscription", "refund_request"])
    assert u.intents == ["duplicate_charge", "cancel_subscription"]


def test_always_human_reply_is_honest_and_has_ticket_number():
    from app.services import replies
    for kind in ("account_deletion", "payment_details_change"):
        text = replies.always_human(kind, 321)
        assert "#321" in text
        assert "person" in text
        assert "refunded" not in text.lower() and "done" not in text.lower()
