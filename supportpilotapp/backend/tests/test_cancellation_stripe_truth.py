"""Regression tests verifying that subscription cancellation never claims a false state:
1. Default period_end cancel on active subscription calls modify(cancel_at_period_end=True),
   never Subscription.cancel, re-reads Stripe, and replies "scheduled to cancel on <date>".
2. Re-reading Stripe showing status=="canceled" (either pre-existing or external race)
   never says "scheduled", and states it is already cancelled with date.
3. already_done verifies live Stripe state and never blindly reuses "scheduled" text.
4. Old "done" action does not hide a real state change (re-subscribed / reactivated sub).
5. No cancelable subscription hands off honestly to a human without claiming cancelled/scheduled.
6. Only immediate mode (explicit request + payment within 30 days) may call Subscription.cancel.
7. Approval execution verifies Stripe state and preserves immediate mode under watching_mode.
"""
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest
import stripe

from app.api import approvals as approvals_api
from app.domain.facts import ChargeFacts, CustomerHistory, Limits
from app.services import actions, orchestrator, replies
from app.services.planner import Route
from app.services.understand import Understanding


JAN_2_2027_TS = int(datetime(2027, 1, 2, 6, 52, 36, tzinfo=timezone.utc).timestamp())
DEC_2_2026_TS = int(datetime(2026, 12, 2, 7, 40, 40, tzinfo=timezone.utc).timestamp())


def _active_sub(sub_id="sub_active_1", cancel_at_period_end=False, period_end_ts=JAN_2_2027_TS):
    return {
        "id": sub_id,
        "status": "active",
        "cancel_at_period_end": cancel_at_period_end,
        "cancel_at": period_end_ts if cancel_at_period_end else None,
        "items": {"data": [{"current_period_end": period_end_ts}]},
    }


def _canceled_sub(sub_id="sub_canceled_1", canceled_at_ts=DEC_2_2026_TS):
    return {
        "id": sub_id,
        "status": "canceled",
        "cancel_at_period_end": False,
        "canceled_at": canceled_at_ts,
        "ended_at": canceled_at_ts,
    }


def _open_settings():
    return {
        "ai_enabled": True,
        "watching_mode": False,
        "auto_refund_limit_cents": 5000,
        "daily_cap_cents": 50000,
        "auto_refunds_paused": False,
        "auto_mode": {"duplicate_charge": True, "refund": True, "cancellation": True, "failed_payment": True},
    }


def _setup_orchestrator_world(mocker, charges, *, wants_immediate=False, watching_mode=False):
    """Wires minimal mocked DB/Stripe/reply capture for orchestrator._handle_refund."""
    settings_row = {**_open_settings(), "watching_mode": watching_mode}
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.side_effect = [
        {"stripe_customer_id": "cus_test_1"},  # get_stripe_customer_id
        settings_row,                          # load_limits settings
        {"total": 0},                          # load_limits today's auto refunds
        None,                                  # load_history recent_refund
        {"n": 0},                              # detect_unusual_activity count_24h (sirf paise wale action par)
        {"n": 0},                              # detect_unusual_activity refund_1h (sirf paise wale action par)
    ]
    mock_pool = MagicMock()
    mock_pool.connection.return_value.__enter__.return_value = mock_conn
    mocker.patch("app.services.orchestrator.pool", mock_pool)
    mocker.patch("app.services.orchestrator.fetch_charge_facts", return_value=charges)

    captured = []

    def fake_end(ticket_id, text, status, **cols):
        ev = {"type": "reply", "ticket_id": ticket_id, "text": text, "ticket_status": status, **cols}
        captured.append(ev)
        return ev

    mocker.patch("app.services.orchestrator._end", side_effect=fake_end)
    r = Route("handle", intent="cancel_subscription", use_case="cancellation")
    u = Understanding(intents=["cancel_subscription"], wants_immediate_cancel=wants_immediate)
    return mock_pool, r, u, captured


def test_period_end_cancel_on_active_sub_calls_modify_and_replies_scheduled(mocker):
    now = datetime.now(timezone.utc)
    charges = [ChargeFacts("ch_1", 2000, 0, now - timedelta(days=5), now - timedelta(days=5), now + timedelta(days=25))]
    _, r, u, _ = _setup_orchestrator_world(mocker, charges, wants_immediate=False)

    sub_before = _active_sub("sub_1", cancel_at_period_end=False)
    sub_after = _active_sub("sub_1", cancel_at_period_end=True)

    list_mock = mocker.patch(
        "stripe.Subscription.list",
        side_effect=lambda **kw: MagicMock(data=[sub_before] if kw.get("status") == "active" else []),
    )
    modify_mock = mocker.patch("stripe.Subscription.modify", return_value=sub_after)
    cancel_mock = mocker.patch("stripe.Subscription.cancel")
    retrieve_mock = mocker.patch("stripe.Subscription.retrieve", return_value=sub_after)

    act_conn = MagicMock()
    act_conn.execute.return_value.fetchone.side_effect = [
        None,              # existing action lookup
        _open_settings(),  # _switch_guard
        {"id": 501},       # insert returning id
    ]
    act_pool = MagicMock()
    act_pool.connection.return_value.__enter__.return_value = act_conn
    orig_exec = actions.execute_cancellation
    mocker.patch("app.services.orchestrator.actions.execute_cancellation", side_effect=lambda _p, **kw: orig_exec(act_pool, **kw))

    events = list(orchestrator._handle_refund(213, "user-uuid-1", r, u))
    reply = events[-1]

    assert list_mock.called
    modify_mock.assert_called_once()
    assert modify_mock.call_args.kwargs["cancel_at_period_end"] is True
    cancel_mock.assert_not_called()
    assert retrieve_mock.call_count >= 2  # verified in actions AND re-read before replying
    assert reply["ticket_status"] == "resolved_by_ai"
    assert "scheduled to cancel on 2 Jan 2027" in reply["text"]
    assert "keep access until then" in reply["text"]
    assert "cancelled immediately" not in reply["text"].lower()


def test_period_end_cancel_never_says_scheduled_if_stripe_reread_shows_canceled(mocker):
    """Reproduces ticket #213 mismatch: even if modify returned active, re-read showing canceled
    must report already cancelled and NEVER say 'scheduled'."""
    now = datetime.now(timezone.utc)
    charges = [ChargeFacts("ch_1", 2000, 0, now - timedelta(days=5), now - timedelta(days=5), now + timedelta(days=25))]
    _, r, u, _ = _setup_orchestrator_world(mocker, charges, wants_immediate=False)

    sub_before = _active_sub("sub_213", cancel_at_period_end=False)
    sub_after_modify = _active_sub("sub_213", cancel_at_period_end=True)
    sub_canceled = _canceled_sub("sub_213", canceled_at_ts=DEC_2_2026_TS)

    mocker.patch(
        "stripe.Subscription.list",
        side_effect=lambda **kw: MagicMock(data=[sub_before] if kw.get("status") == "active" else []),
    )
    mocker.patch("stripe.Subscription.modify", return_value=sub_after_modify)
    cancel_mock = mocker.patch("stripe.Subscription.cancel")
    # Stripe retrieve shows it is actually canceled
    mocker.patch("stripe.Subscription.retrieve", return_value=sub_canceled)

    act_conn = MagicMock()
    act_conn.execute.return_value.fetchone.side_effect = [None, _open_settings(), {"id": 126}]
    act_pool = MagicMock()
    act_pool.connection.return_value.__enter__.return_value = act_conn
    orig_exec = actions.execute_cancellation
    mocker.patch("app.services.orchestrator.actions.execute_cancellation", side_effect=lambda _p, **kw: orig_exec(act_pool, **kw))

    events = list(orchestrator._handle_refund(213, "user-uuid-1", r, u))
    reply = events[-1]

    cancel_mock.assert_not_called()
    assert reply["ticket_status"] == "resolved_by_ai"
    assert "already cancelled" in reply["text"].lower()
    assert "2 Dec 2026" in reply["text"]
    assert "scheduled to cancel" not in reply["text"].lower()


def test_already_done_verifies_stripe_when_subscription_is_canceled(mocker):
    """If an old 'done' period_end action exists in DB, already_done must check Stripe and NOT say 'scheduled'
    when Stripe says status == 'canceled'."""
    now = datetime.now(timezone.utc)
    charges = [ChargeFacts("ch_1", 2000, 0, now - timedelta(days=5), now - timedelta(days=5), now + timedelta(days=25))]
    _, r, u, _ = _setup_orchestrator_world(mocker, charges, wants_immediate=False)

    sub_canceled = _canceled_sub("sub_old", canceled_at_ts=DEC_2_2026_TS)
    mocker.patch(
        "stripe.Subscription.list",
        side_effect=lambda **kw: MagicMock(data=[sub_canceled] if kw.get("status") == "canceled" else []),
    )
    mocker.patch("stripe.Subscription.retrieve", return_value=sub_canceled)
    modify_mock = mocker.patch("stripe.Subscription.modify")
    cancel_mock = mocker.patch("stripe.Subscription.cancel")

    act_conn = MagicMock()
    act_conn.execute.return_value.fetchone.side_effect = [
        {"id": 126, "status": "done", "stripe_ref": "sub_old"},
    ]
    act_pool = MagicMock()
    act_pool.connection.return_value.__enter__.return_value = act_conn
    orig_exec = actions.execute_cancellation
    mocker.patch("app.services.orchestrator.actions.execute_cancellation", side_effect=lambda _p, **kw: orig_exec(act_pool, **kw))

    events = list(orchestrator._handle_refund(214, "user-uuid-1", r, u))
    reply = events[-1]

    modify_mock.assert_not_called()
    cancel_mock.assert_not_called()
    assert reply["ticket_status"] == "resolved_by_ai"
    assert "already cancelled" in reply["text"].lower()
    assert "2 Dec 2026" in reply["text"]
    assert "scheduled to cancel" not in reply["text"].lower()


def test_old_done_action_does_not_hide_reactivated_or_resubscribed_subscription(mocker):
    """If an old 'done' action exists for period_end, but Stripe shows an active subscription
    with cancel_at_period_end=False, do NOT treat as already_done — execute modify with a fresh key."""
    sub_reactivated = _active_sub("sub_1", cancel_at_period_end=False)
    sub_after = _active_sub("sub_1", cancel_at_period_end=True)

    mocker.patch(
        "stripe.Subscription.list",
        side_effect=lambda **kw: MagicMock(data=[sub_reactivated] if kw.get("status") == "active" else []),
    )
    modify_mock = mocker.patch("stripe.Subscription.modify", return_value=sub_after)
    mocker.patch("stripe.Subscription.retrieve", return_value=sub_after)

    act_conn = MagicMock()
    act_conn.execute.return_value.fetchone.side_effect = [
        {"id": 10, "status": "done", "stripe_ref": "sub_1"},  # stale done row for base_key
        None,                                                 # no row yet for :t220
        _open_settings(),                                     # _switch_guard
        {"id": 11},                                           # insert returning id
    ]
    act_pool = MagicMock()
    act_pool.connection.return_value.__enter__.return_value = act_conn

    res = actions.execute_cancellation(
        act_pool,
        ticket_id=220,
        stripe_customer_id="cus_1",
        mode="period_end",
        executed_by="ai_auto",
    )

    assert res.status == "done"
    assert res.cancel_at_period_end is True
    modify_mock.assert_called_once()
    assert modify_mock.call_args.kwargs["cancel_at_period_end"] is True
    assert modify_mock.call_args.kwargs["idempotency_key"] == "cancel:cus_1:sub_1:period_end:t220"


def test_already_done_period_end_still_verifies_stripe_and_includes_date(mocker):
    now = datetime.now(timezone.utc)
    charges = [ChargeFacts("ch_1", 2000, 0, now - timedelta(days=5), now - timedelta(days=5), now + timedelta(days=25))]
    _, r, u, _ = _setup_orchestrator_world(mocker, charges, wants_immediate=False)

    sub_sched = _active_sub("sub_sched", cancel_at_period_end=True, period_end_ts=JAN_2_2027_TS)
    mocker.patch(
        "stripe.Subscription.list",
        side_effect=lambda **kw: MagicMock(data=[sub_sched] if kw.get("status") == "active" else []),
    )
    mocker.patch("stripe.Subscription.retrieve", return_value=sub_sched)
    modify_mock = mocker.patch("stripe.Subscription.modify")
    cancel_mock = mocker.patch("stripe.Subscription.cancel")

    act_conn = MagicMock()
    act_conn.execute.return_value.fetchone.side_effect = [
        {"id": 88, "status": "done", "stripe_ref": "sub_sched"},
    ]
    act_pool = MagicMock()
    act_pool.connection.return_value.__enter__.return_value = act_conn
    orig_exec = actions.execute_cancellation
    mocker.patch("app.services.orchestrator.actions.execute_cancellation", side_effect=lambda _p, **kw: orig_exec(act_pool, **kw))

    events = list(orchestrator._handle_refund(215, "user-uuid-1", r, u))
    reply = events[-1]

    modify_mock.assert_not_called()
    cancel_mock.assert_not_called()
    assert reply["ticket_status"] == "resolved_by_ai"
    assert "scheduled to cancel on 2 Jan 2027" in reply["text"]
    assert "keep access until then" in reply["text"]


def test_no_cancelable_subscription_hands_off_honestly_to_human(mocker):
    now = datetime.now(timezone.utc)
    charges = [ChargeFacts("ch_1", 2000, 0, now - timedelta(days=5), now - timedelta(days=5), now + timedelta(days=25))]
    _, r, u, _ = _setup_orchestrator_world(mocker, charges, wants_immediate=False)

    mocker.patch("stripe.Subscription.list", return_value=MagicMock(data=[]))
    modify_mock = mocker.patch("stripe.Subscription.modify")
    cancel_mock = mocker.patch("stripe.Subscription.cancel")

    act_conn = MagicMock()
    act_conn.execute.return_value.fetchone.side_effect = [
        None,            # no existing action
        _open_settings(),
        {"id": 99},      # insert pending action
    ]
    act_pool = MagicMock()
    act_pool.connection.return_value.__enter__.return_value = act_conn
    orig_exec = actions.execute_cancellation
    mocker.patch("app.services.orchestrator.actions.execute_cancellation", side_effect=lambda _p, **kw: orig_exec(act_pool, **kw))

    events = list(orchestrator._handle_refund(216, "user-uuid-1", r, u))
    reply = events[-1]

    modify_mock.assert_not_called()
    cancel_mock.assert_not_called()
    assert reply["ticket_status"] == "needs_human"
    assert "couldn't find an active cancelable subscription" in reply["text"].lower()
    assert "scheduled" not in reply["text"].lower()


def test_only_immediate_mode_calls_subscription_cancel(mocker):
    """Explicit immediate cancel within 30 days calls Subscription.cancel after refund and reports immediate cancel."""
    now = datetime.now(timezone.utc)
    charges = [ChargeFacts("ch_recent", 2000, 0, now - timedelta(days=10), now - timedelta(days=10), now + timedelta(days=20))]
    _, r, u, _ = _setup_orchestrator_world(mocker, charges, wants_immediate=True)

    sub_active = _active_sub("sub_imm", cancel_at_period_end=False)
    sub_canceled = _canceled_sub("sub_imm", canceled_at_ts=DEC_2_2026_TS)

    mocker.patch(
        "stripe.Subscription.list",
        side_effect=lambda **kw: MagicMock(data=[sub_active] if kw.get("status") == "active" else []),
    )
    modify_mock = mocker.patch("stripe.Subscription.modify")
    cancel_mock = mocker.patch("stripe.Subscription.cancel", return_value=sub_canceled)
    mocker.patch("stripe.Subscription.retrieve", return_value=sub_canceled)
    mocker.patch("app.services.actions.execute_refund", return_value=actions.ActionResult("done", "Refund completed", "re_1", 1333))

    act_conn = MagicMock()
    act_conn.execute.return_value.fetchone.side_effect = [
        None,
        _open_settings(),
        None,           # _auto_guard recent refund
        {"total": 0},   # _auto_guard today total
        {"id": 200},
    ]
    act_pool = MagicMock()
    act_pool.connection.return_value.__enter__.return_value = act_conn
    orig_exec = actions.execute_cancellation
    mocker.patch("app.services.orchestrator.actions.execute_cancellation", side_effect=lambda _p, **kw: orig_exec(act_pool, **kw))

    events = list(orchestrator._handle_refund(217, "user-uuid-1", r, u))
    reply = events[-1]

    modify_mock.assert_not_called()
    cancel_mock.assert_called_once()
    assert reply["ticket_status"] == "resolved_by_ai"
    assert "cancelled immediately" in reply["text"].lower()
    assert "scheduled" not in reply["text"].lower()


def test_immediate_request_over_30_days_falls_back_to_period_end_and_never_calls_cancel(mocker):
    now = datetime.now(timezone.utc)
    charges = [ChargeFacts("ch_old", 2000, 0, now - timedelta(days=45), now - timedelta(days=45), now + timedelta(days=15))]
    _, r, u, _ = _setup_orchestrator_world(mocker, charges, wants_immediate=True)

    sub_before = _active_sub("sub_old_charge", cancel_at_period_end=False)
    sub_after = _active_sub("sub_old_charge", cancel_at_period_end=True, period_end_ts=JAN_2_2027_TS)

    mocker.patch(
        "stripe.Subscription.list",
        side_effect=lambda **kw: MagicMock(data=[sub_before] if kw.get("status") == "active" else []),
    )
    modify_mock = mocker.patch("stripe.Subscription.modify", return_value=sub_after)
    cancel_mock = mocker.patch("stripe.Subscription.cancel")
    mocker.patch("stripe.Subscription.retrieve", return_value=sub_after)

    act_conn = MagicMock()
    act_conn.execute.return_value.fetchone.side_effect = [None, _open_settings(), {"id": 201}]
    act_pool = MagicMock()
    act_pool.connection.return_value.__enter__.return_value = act_conn
    orig_exec = actions.execute_cancellation
    mocker.patch("app.services.orchestrator.actions.execute_cancellation", side_effect=lambda _p, **kw: orig_exec(act_pool, **kw))

    events = list(orchestrator._handle_refund(218, "user-uuid-1", r, u))
    reply = events[-1]

    modify_mock.assert_called_once()
    cancel_mock.assert_not_called()
    assert reply["ticket_status"] == "resolved_by_ai"
    assert "older than 30 days" in reply["text"]
    assert "scheduled to cancel on 2 Jan 2027" in reply["text"]
    assert "keep access until then" in reply["text"]


def test_watching_mode_immediate_cancel_preserves_immediate_mode_in_approval(mocker):
    now = datetime.now(timezone.utc)
    charges = [ChargeFacts("ch_recent", 2000, 0, now - timedelta(days=5), now - timedelta(days=5), now + timedelta(days=25))]
    _, r, u, _ = _setup_orchestrator_world(mocker, charges, wants_immediate=True, watching_mode=True)
    req_mock = mocker.patch("app.services.orchestrator._request_approval", return_value={"type": "reply", "ticket_status": "waiting_for_approval"})

    list(orchestrator._handle_refund(219, "user-uuid-1", r, u))
    req_mock.assert_called_once()
    assert req_mock.call_args.kwargs["action_type"] == "cancel_subscription"
    assert req_mock.call_args.kwargs["mode"] == "immediate"


def test_approval_period_end_verifies_stripe_before_replying(mocker):
    """If an approved period_end cancellation actually shows status=='canceled' in Stripe,
    approval reply must NOT falsely claim 'scheduled'."""
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.return_value = {
        "id": 90,
        "ticket_id": 221,
        "action_type": "cancel_subscription",
        "stripe_charge_id": "ch_90",
        "amount_cents": 0,
        "evidence": {"mode": "period_end", "linked_ticket_ids": [221]},
        "status": "pending",
        "expires_at": datetime.now(timezone.utc) + timedelta(hours=10),
        "stripe_customer_id": "cus_90",
        "use_case": "cancellation",
        "customer_email": "priya@example.com",
    }
    mock_conn.execute.return_value.fetchall.return_value = [{"ticket_id": 221, "email": "priya@example.com"}]
    mock_pool = MagicMock()
    mock_pool.connection.return_value.__enter__.return_value = mock_conn
    mocker.patch("app.api.approvals.pool", mock_pool)
    mocker.patch("app.api.approvals.emailer.send_once")
    mocker.patch(
        "app.api.approvals.actions.execute_cancellation",
        return_value=actions.ActionResult("already_done", "Subscription is already cancelled in Stripe", "sub_90"),
    )
    mocker.patch(
        "app.api.approvals.actions.verify_subscription_state",
        return_value={"id": "sub_90", "status": "canceled", "cancel_at_period_end": False, "period_end_ts": None, "canceled_at_ts": DEC_2_2026_TS},
    )

    res = approvals_api.decide_approval(
        90,
        approvals_api.ApprovalDecisionIn(decision="approved", reason="Approved by staff"),
        {"id": 2, "name": "Anita", "email": "anita@cloudnotes.com", "role": "approver"},
    )
    assert res["ok"] is True
    msg_inserts = [c.args[1][1] for c in mock_conn.execute.call_args_list if "insert into messages" in str(c.args[0])]
    assert len(msg_inserts) == 1
    assert "already cancelled" in msg_inserts[0].lower()
    assert "scheduled to cancel" not in msg_inserts[0].lower()


def test_reply_active_unscheduled_subscription_does_not_say_scheduled_or_couldnt_find():
    text, status, resolved_by, handoff_reason = replies.cancellation_reply_from_state(
        {"status": "active", "cancel_at_period_end": False},
        mode="period_end",
        just_executed=False,
        ticket_id=213,
    )
    assert status == "needs_human"
    assert resolved_by is None
    assert handoff_reason == "stripe did not confirm scheduled cancellation"
    assert "scheduled" not in text.lower()
    assert "couldn't find" not in text.lower()
    assert "#213" in text


def test_reply_sub_state_none_says_couldnt_find_and_natural_ticket_grammar():
    text, status, resolved_by, handoff_reason = replies.cancellation_reply_from_state(
        None,
        mode="period_end",
        just_executed=False,
        ticket_id=213,
    )
    assert status == "needs_human"
    assert resolved_by is None
    assert handoff_reason == "no cancelable subscription confirmed in Stripe"
    assert "couldn't find" in text.lower()
    assert "#213" in text
    assert "on your account on ticket" not in text.lower()

    # No-ticket-id variant also works cleanly
    text_no_id, status_no_id, _, _ = replies.cancellation_reply_from_state(
        None,
        mode="period_end",
        just_executed=False,
        ticket_id=None,
    )
    assert status_no_id == "needs_human"
    assert "couldn't find" in text_no_id.lower()
    assert "handed this over" in text_no_id.lower()


def test_no_payments_branch_active_unscheduled_subscription_hands_off_with_new_message(mocker):
    _, r, u, _ = _setup_orchestrator_world(mocker, charges=[], wants_immediate=False)
    sub_active_unscheduled = _active_sub("sub_no_pay", cancel_at_period_end=False)

    mocker.patch(
        "stripe.Subscription.list",
        side_effect=lambda **kw: MagicMock(data=[sub_active_unscheduled] if kw.get("status") == "active" else []),
    )
    modify_mock = mocker.patch("stripe.Subscription.modify")
    cancel_mock = mocker.patch("stripe.Subscription.cancel")

    events = list(orchestrator._handle_refund(222, "user-uuid-1", r, u))
    reply = events[-1]

    modify_mock.assert_not_called()
    cancel_mock.assert_not_called()
    assert reply["ticket_status"] == "needs_human"
    assert reply["handoff_reason"] == "stripe did not confirm scheduled cancellation"
    assert "scheduled" not in reply["text"].lower()
    assert "couldn't find" not in reply["text"].lower()
    assert "#222" in reply["text"]


def test_modify_stale_response_is_overridden_by_stripe_retrieve(mocker):
    """If Stripe modify() returns stale cached data (e.g. cancel_at_period_end=False),
    execute_cancellation re-reads Subscription.retrieve() and uses the real Stripe state."""
    sub_before = _active_sub("sub_stale", cancel_at_period_end=False)
    sub_stale_modify = _active_sub("sub_stale", cancel_at_period_end=False)
    sub_real_retrieve = _active_sub("sub_stale", cancel_at_period_end=True, period_end_ts=JAN_2_2027_TS)

    mocker.patch(
        "stripe.Subscription.list",
        side_effect=lambda **kw: MagicMock(data=[sub_before] if kw.get("status") == "active" else []),
    )
    mocker.patch("stripe.Subscription.modify", return_value=sub_stale_modify)
    retrieve_mock = mocker.patch("stripe.Subscription.retrieve", return_value=sub_real_retrieve)

    act_conn = MagicMock()
    act_conn.execute.return_value.fetchone.side_effect = [None, _open_settings(), {"id": 301}]
    act_pool = MagicMock()
    act_pool.connection.return_value.__enter__.return_value = act_conn

    res = actions.execute_cancellation(
        act_pool,
        ticket_id=223,
        stripe_customer_id="cus_stale",
        mode="period_end",
        executed_by="ai_auto",
    )

    retrieve_mock.assert_called_once_with("sub_stale")
    assert res.status == "done"
    assert res.cancel_at_period_end is True
    assert res.period_end_ts == JAN_2_2027_TS


@pytest.mark.parametrize(
    "msg,expected_imm",
    [
        ("I want immediate cancellaation", True),
        ("cancel it right now", True),
        ("cancel today", True),
        ("cancel my subscription asap", True),
        ("cancel my subscription", False),
    ],
)
def test_deterministic_immediate_cancel_keyword_and_typos(msg, expected_imm):
    from app.services.understand import detect_immediate_cancel

    assert detect_immediate_cancel(msg) is expected_imm


def test_immediate_cancel_after_prior_full_refund_cancels_immediately_with_zero_refund(mocker):
    from app.domain.policy import decide_cancellation

    now = datetime.now(timezone.utc)
    already_refunded_charge = ChargeFacts(
        "ch_already_ref", 2000, 2000, now - timedelta(days=5), now - timedelta(days=5), now + timedelta(days=25)
    )
    limits = Limits(5000, 50000, 0, True, False, True)
    d = decide_cancellation(already_refunded_charge, True, CustomerHistory(False), limits, now)
    assert d.rule == "CANCEL_IMMEDIATE_NO_REFUND"
    assert d.amount_cents == 0

    # End-to-end through orchestrator with LLM flag False but text "I want immediate cancellaation"
    _, r, u, _ = _setup_orchestrator_world(mocker, [already_refunded_charge], wants_immediate=False)
    sub_active = _active_sub("sub_ref", cancel_at_period_end=False)
    sub_canceled = _canceled_sub("sub_ref", canceled_at_ts=DEC_2_2026_TS)
    mocker.patch(
        "stripe.Subscription.list",
        side_effect=lambda **kw: MagicMock(data=[sub_active] if kw.get("status") == "active" else []),
    )
    cancel_mock = mocker.patch("stripe.Subscription.cancel", return_value=sub_canceled)
    mocker.patch("stripe.Subscription.retrieve", return_value=sub_canceled)
    ref_mock = mocker.patch("app.services.actions.execute_refund")

    act_conn = MagicMock()
    act_conn.execute.return_value.fetchone.side_effect = [None, _open_settings(), {"id": 401}]
    act_pool = MagicMock()
    act_pool.connection.return_value.__enter__.return_value = act_conn
    orig_exec = actions.execute_cancellation
    mocker.patch(
        "app.services.orchestrator.actions.execute_cancellation",
        side_effect=lambda _p, **kw: orig_exec(act_pool, **kw),
    )

    events = list(orchestrator._handle_refund(301, "user-uuid-1", r, u, customer_reason="I want immediate cancellaation"))
    reply = events[-1]
    ref_mock.assert_not_called()
    cancel_mock.assert_called_once()
    assert reply["ticket_status"] == "resolved_by_ai"
    assert reply["text"].startswith("You asked to cancel immediately;")
    assert "$0.00 additional refund" in reply["text"]
    assert "scheduled" not in reply["text"].lower()


def test_immediate_cancel_older_than_30_days_acknowledges_request_and_explains_30_day_rule(mocker):
    now = datetime.now(timezone.utc)
    charges = [ChargeFacts("ch_old", 2000, 0, now - timedelta(days=40), now - timedelta(days=40), now + timedelta(days=20))]
    _, r, u, _ = _setup_orchestrator_world(mocker, charges, wants_immediate=False)
    sub_before = _active_sub("sub_old30", cancel_at_period_end=False)
    sub_after = _active_sub("sub_old30", cancel_at_period_end=True, period_end_ts=JAN_2_2027_TS)
    mocker.patch(
        "stripe.Subscription.list",
        side_effect=lambda **kw: MagicMock(data=[sub_before] if kw.get("status") == "active" else []),
    )
    modify_mock = mocker.patch("stripe.Subscription.modify", return_value=sub_after)
    cancel_mock = mocker.patch("stripe.Subscription.cancel")
    mocker.patch("stripe.Subscription.retrieve", return_value=sub_after)

    act_conn = MagicMock()
    act_conn.execute.return_value.fetchone.side_effect = [None, _open_settings(), {"id": 402}]
    act_pool = MagicMock()
    act_pool.connection.return_value.__enter__.return_value = act_conn
    orig_exec = actions.execute_cancellation
    mocker.patch(
        "app.services.orchestrator.actions.execute_cancellation",
        side_effect=lambda _p, **kw: orig_exec(act_pool, **kw),
    )

    events = list(orchestrator._handle_refund(302, "user-uuid-1", r, u, customer_reason="cancel today"))
    reply = events[-1]
    modify_mock.assert_called_once()
    cancel_mock.assert_not_called()
    assert reply["text"].startswith("You asked to cancel immediately;")
    assert "older than 30 days" in reply["text"]
    assert "scheduled to cancel on 2 Jan 2027" in reply["text"]


def test_plain_cancel_my_subscription_stays_period_end(mocker):
    now = datetime.now(timezone.utc)
    charges = [ChargeFacts("ch_recent", 2000, 0, now - timedelta(days=5), now - timedelta(days=5), now + timedelta(days=25))]
    _, r, u, _ = _setup_orchestrator_world(mocker, charges, wants_immediate=False)
    sub_before = _active_sub("sub_plain", cancel_at_period_end=False)
    sub_after = _active_sub("sub_plain", cancel_at_period_end=True, period_end_ts=JAN_2_2027_TS)
    mocker.patch(
        "stripe.Subscription.list",
        side_effect=lambda **kw: MagicMock(data=[sub_before] if kw.get("status") == "active" else []),
    )
    modify_mock = mocker.patch("stripe.Subscription.modify", return_value=sub_after)
    cancel_mock = mocker.patch("stripe.Subscription.cancel")
    mocker.patch("stripe.Subscription.retrieve", return_value=sub_after)

    act_conn = MagicMock()
    act_conn.execute.return_value.fetchone.side_effect = [None, _open_settings(), {"id": 403}]
    act_pool = MagicMock()
    act_pool.connection.return_value.__enter__.return_value = act_conn
    orig_exec = actions.execute_cancellation
    mocker.patch(
        "app.services.orchestrator.actions.execute_cancellation",
        side_effect=lambda _p, **kw: orig_exec(act_pool, **kw),
    )

    events = list(orchestrator._handle_refund(303, "user-uuid-1", r, u, customer_reason="cancel my subscription"))
    reply = events[-1]
    modify_mock.assert_called_once()
    cancel_mock.assert_not_called()
    assert "scheduled to cancel on 2 Jan 2027" in reply["text"]
    assert "You asked to cancel immediately" not in reply["text"]


def _setup_multi_intent_world(mocker, charges):
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.side_effect = [
        {"stripe_customer_id": "cus_multi"},
        _open_settings(),
        {"total": 0},
        None,
        {"n": 0},
        {"n": 0},
        _open_settings(),  # load_limits for paired cancellation
        {"total": 0},
    ]
    mock_pool = MagicMock()
    mock_pool.connection.return_value.__enter__.return_value = mock_conn
    mocker.patch("app.services.orchestrator.pool", mock_pool)
    mocker.patch("app.services.orchestrator.fetch_charge_facts", return_value=charges)
    mocker.patch(
        "app.services.orchestrator._end",
        side_effect=lambda ticket_id, text, status, **cols: {
            "type": "reply", "ticket_id": ticket_id, "text": text, "ticket_status": status, **cols
        },
    )


@pytest.mark.parametrize(
    "msg,expected_mode,expected_status,expected_phrase",
    [
        ("cancel immediately and refund me", "immediate", "resolved_by_ai", "cancelled immediately"),
        ("refund me and cancel at period end", "period_end", "resolved_by_ai", "scheduled to cancel on 2 Jan 2027"),
        ("refund me, then cancel", None, "waiting_for_customer", "Do you also want me to cancel now or at period end?"),
    ],
)
def test_multi_intent_refund_and_cancel_handles_safely_without_double_refund(
    mocker, msg, expected_mode, expected_status, expected_phrase
):
    now = datetime.now(timezone.utc)
    charges = [ChargeFacts("ch_multi", 2000, 0, now - timedelta(days=3), now - timedelta(days=3), now + timedelta(days=27))]
    _setup_multi_intent_world(mocker, charges)

    refund_mock = mocker.patch(
        "app.services.actions.execute_refund",
        return_value=actions.ActionResult("done", "Refund issued", "re_multi", 2000),
    )
    cancel_exec_mock = mocker.patch(
        "app.services.actions.execute_cancellation",
        return_value=actions.ActionResult("done", "Cancelled", "sub_multi"),
    )
    sub_state = (
        {"id": "sub_multi", "status": "canceled", "cancel_at_period_end": False, "canceled_at_ts": DEC_2_2026_TS}
        if expected_mode == "immediate"
        else {"id": "sub_multi", "status": "active", "cancel_at_period_end": True, "period_end_ts": JAN_2_2027_TS}
    )
    mocker.patch("app.services.actions.verify_subscription_state", return_value=sub_state)

    r = Route("handle", intent="refund_request", use_case="refund", also="cancellation")
    u = Understanding(intents=["refund_request", "cancel_subscription"])
    events = list(orchestrator._handle_refund(310, "user-uuid-1", r, u, customer_reason=msg))
    reply = events[-1]

    # Refund happens at most once; cancellation never triggers a second refund
    assert refund_mock.call_count == 1
    assert reply["ticket_status"] == expected_status
    assert expected_phrase.lower() in reply["text"].lower()
    if expected_mode is None:
        cancel_exec_mock.assert_not_called()
    else:
        cancel_exec_mock.assert_called_once()
        assert cancel_exec_mock.call_args.kwargs["mode"] == expected_mode
        assert cancel_exec_mock.call_args.kwargs["refund_amount_cents"] == 0