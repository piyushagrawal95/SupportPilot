from datetime import datetime, timezone
from unittest.mock import MagicMock

import stripe

from app.domain.decisions import Outcome
from app.domain.facts import CustomerHistory, Limits
from app.domain.policy import decide_reactivation
from app.services import actions, orchestrator, replies
from app.services.planner import Route, plan_refund, route
from app.services.understand import Understanding, understand

JAN_2_2027_TS = int(datetime(2027, 1, 2, 0, 0, tzinfo=timezone.utc).timestamp())
DEC_25_2026_TS = int(datetime(2026, 12, 25, 0, 0, tzinfo=timezone.utc).timestamp())


def _open_settings():
    return {
        "ai_enabled": True,
        "watching_mode": False,
        "auto_refund_limit_cents": 5000,
        "daily_cap_cents": 50000,
        "auto_refunds_paused": False,
        "auto_mode": {"duplicate_charge": True, "refund": True, "cancellation": True, "failed_payment": True},
    }


def _sub(sub_id="sub_1", *, status="active", cancel_at_period_end=True, customer="cus_test_1", period_end_ts=DEC_25_2026_TS):
    return {
        "id": sub_id,
        "customer": customer,
        "status": status,
        "cancel_at_period_end": cancel_at_period_end,
        "current_period_end": period_end_ts,
        "ended_at": period_end_ts if status == "canceled" else None,
        "canceled_at": period_end_ts if status == "canceled" else None,
    }


def _setup_reactivation_world(mocker, *, confirmed=True, watching_mode=False):
    settings_row = {**_open_settings(), "watching_mode": watching_mode}
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.side_effect = [
        {"stripe_customer_id": "cus_test_1"},  # get_stripe_customer_id
        settings_row,                          # load_limits settings
        {"total": 0},                          # load_limits today's auto refunds
        None,                                  # load_history recent_refund
    ]
    mock_pool = MagicMock()
    mock_pool.connection.return_value.__enter__.return_value = mock_conn
    mocker.patch("app.services.orchestrator.pool", mock_pool)

    captured = []

    def fake_end(ticket_id, text, status, **cols):
        ev = {"type": "reply", "ticket_id": ticket_id, "text": text, "ticket_status": status, **cols}
        captured.append(ev)
        return ev

    mocker.patch("app.services.orchestrator._end", side_effect=fake_end)
    r = Route("handle", intent="reactivate_subscription", use_case="cancellation")
    u = Understanding(intents=["reactivate_subscription"], confirmed_reactivation=confirmed)
    return mock_pool, r, u, captured


# ---------- Unit tests for understand / planner / policy ----------

def test_understand_parses_reactivate_subscription_and_confirmation(mocker):
    mocker.patch(
        "app.services.understand.chat_completion",
        return_value='{"intents":["reactivate_subscription"],"confirmed_reactivation":true}',
    )
    res = understand(
        [{"sender": "ai", "content": "Please confirm if you'd like me to remove the scheduled cancellation."}],
        "Yes, I want to keep the subscription active.",
    )
    assert res.intents == ["reactivate_subscription"]
    assert res.confirmed_reactivation is True


def test_planner_routes_reactivate_subscription_and_respects_switches():
    r = route(Understanding(intents=["reactivate_subscription"], confirmed_reactivation=True), 0)
    assert (r.kind, r.intent, r.use_case) == ("handle", "reactivate_subscription", "cancellation")

    limits_ok = Limits(5000, 50000, 0, True, False, True)
    p = plan_refund("reactivate_subscription", [], CustomerHistory(False), limits_ok, datetime.now(timezone.utc))
    assert p.kind == "decide" and p.decision.outcome == Outcome.ALLOW

    limits_watch = Limits(5000, 50000, 0, True, True, True)
    d_watch = decide_reactivation(limits_watch)
    assert d_watch.outcome == Outcome.NEEDS_APPROVAL


# ---------- Test Case 1: Successfully removes a scheduled cancellation ----------

def test_tc1_customer_successfully_removes_scheduled_cancellation(mocker):
    _, r, u, _ = _setup_reactivation_world(mocker, confirmed=True)

    sub_scheduled = _sub("sub_1", status="active", cancel_at_period_end=True, period_end_ts=DEC_25_2026_TS)
    sub_reactivated = _sub("sub_1", status="active", cancel_at_period_end=False, period_end_ts=DEC_25_2026_TS)

    mocker.patch(
        "stripe.Subscription.list",
        side_effect=lambda **kw: MagicMock(data=[sub_scheduled] if kw.get("status") == "active" else []),
    )
    modify_mock = mocker.patch("stripe.Subscription.modify", return_value=sub_reactivated)
    retrieve_mock = mocker.patch("stripe.Subscription.retrieve", return_value=sub_reactivated)

    act_conn = MagicMock()
    act_conn.execute.return_value.fetchone.side_effect = [
        None,              # no prior actions row
        _open_settings(),  # _switch_guard
        {"id": 901},       # insert pending action returning id
    ]
    act_pool = MagicMock()
    act_pool.connection.return_value.__enter__.return_value = act_conn
    orig_exec = actions.execute_reactivation
    mocker.patch(
        "app.services.orchestrator.actions.execute_reactivation",
        side_effect=lambda _p, **kw: orig_exec(act_pool, **kw),
    )

    events = list(orchestrator._handle_reactivation(401, "user-uuid-1", r, u))
    reply = events[-1]

    modify_mock.assert_called_once()
    assert modify_mock.call_args.args[0] == "sub_1"
    assert modify_mock.call_args.kwargs["cancel_at_period_end"] is False
    assert retrieve_mock.call_count >= 2  # verified in actions AND re-read before replying
    assert reply["ticket_status"] == "resolved_by_ai"
    assert reply["resolved_by"] == "ai"
    assert "scheduled cancellation has been removed" in reply["text"].lower()
    assert "25 Dec 2026" in reply["text"]

    sqls = [str(c.args[0]).lower() for c in act_conn.execute.call_args_list]
    assert any("insert into actions" in s for s in sqls)
    assert any("update actions set status=%s" in s for s in sqls)


# ---------- Test Case 2 & 7: Stripe API fails during reactivation -> never claim success ----------

def test_tc2_tc7_stripe_api_failure_during_reactivation_never_claims_success(mocker):
    _, r, u, _ = _setup_reactivation_world(mocker, confirmed=True)

    sub_scheduled = _sub("sub_1", status="active", cancel_at_period_end=True)
    mocker.patch(
        "stripe.Subscription.list",
        side_effect=lambda **kw: MagicMock(data=[sub_scheduled] if kw.get("status") == "active" else []),
    )
    mocker.patch("stripe.Subscription.modify", side_effect=stripe.APIConnectionError("Stripe timeout"))

    act_conn = MagicMock()
    act_conn.execute.return_value.fetchone.side_effect = [
        None,
        _open_settings(),
        {"id": 902},
    ]
    act_pool = MagicMock()
    act_pool.connection.return_value.__enter__.return_value = act_conn
    orig_exec = actions.execute_reactivation
    mocker.patch(
        "app.services.orchestrator.actions.execute_reactivation",
        side_effect=lambda _p, **kw: orig_exec(act_pool, **kw),
    )

    events = list(orchestrator._handle_reactivation(402, "user-uuid-1", r, u))
    reply = events[-1]

    assert reply["ticket_status"] == "needs_human"
    assert "removed" not in reply["text"].lower()
    assert "remains active" not in reply["text"].lower()
    assert "couldn't update" in reply["text"].lower()

    # Verify action row was marked failed in DB
    finish_calls = [c for c in act_conn.execute.call_args_list if "update actions set status=%s" in str(c.args[0]).lower()]
    assert finish_calls and finish_calls[-1].args[1][0] == "failed"


def test_tc7_stripe_reread_still_showing_cancel_at_period_end_never_claims_success(mocker):
    _, r, u, _ = _setup_reactivation_world(mocker, confirmed=True)

    sub_scheduled = _sub("sub_1", status="active", cancel_at_period_end=True)
    mocker.patch(
        "stripe.Subscription.list",
        side_effect=lambda **kw: MagicMock(data=[sub_scheduled] if kw.get("status") == "active" else []),
    )
    mocker.patch("stripe.Subscription.modify", return_value=sub_scheduled)
    # Retrieve still reports cancel_at_period_end=True
    mocker.patch("stripe.Subscription.retrieve", return_value=sub_scheduled)

    act_conn = MagicMock()
    act_conn.execute.return_value.fetchone.side_effect = [None, _open_settings(), {"id": 903}]
    act_pool = MagicMock()
    act_pool.connection.return_value.__enter__.return_value = act_conn
    orig_exec = actions.execute_reactivation
    mocker.patch(
        "app.services.orchestrator.actions.execute_reactivation",
        side_effect=lambda _p, **kw: orig_exec(act_pool, **kw),
    )

    events = list(orchestrator._handle_reactivation(403, "user-uuid-1", r, u))
    reply = events[-1]

    assert reply["ticket_status"] == "needs_human"
    assert "scheduled cancellation has been removed" not in reply["text"].lower()


# ---------- Test Case 3: Requests reactivation but does not confirm ----------

def test_tc3_request_without_confirmation_asks_and_does_not_modify_stripe(mocker):
    _, r, u, _ = _setup_reactivation_world(mocker, confirmed=False)

    sub_scheduled = _sub("sub_1", status="active", cancel_at_period_end=True, period_end_ts=DEC_25_2026_TS)
    mocker.patch(
        "stripe.Subscription.list",
        side_effect=lambda **kw: MagicMock(data=[sub_scheduled] if kw.get("status") == "active" else []),
    )
    modify_mock = mocker.patch("stripe.Subscription.modify")
    exec_mock = mocker.patch("app.services.orchestrator.actions.execute_reactivation")

    events = list(orchestrator._handle_reactivation(404, "user-uuid-1", r, u))
    reply = events[-1]

    modify_mock.assert_not_called()
    exec_mock.assert_not_called()
    assert reply["ticket_status"] == "open"
    assert "25 Dec 2026" in reply["text"]
    assert "confirm" in reply["text"].lower()


# ---------- Test Case 4: Already active subscription ----------

def test_tc4_already_active_subscription_does_not_modify_stripe(mocker):
    _, r, u, _ = _setup_reactivation_world(mocker, confirmed=True)

    sub_active = _sub("sub_1", status="active", cancel_at_period_end=False, period_end_ts=JAN_2_2027_TS)
    mocker.patch(
        "stripe.Subscription.list",
        side_effect=lambda **kw: MagicMock(data=[sub_active] if kw.get("status") == "active" else []),
    )
    modify_mock = mocker.patch("stripe.Subscription.modify")
    mocker.patch("stripe.Subscription.retrieve", return_value=sub_active)

    act_conn = MagicMock()
    act_conn.execute.return_value.fetchone.side_effect = [None, _open_settings()]
    act_pool = MagicMock()
    act_pool.connection.return_value.__enter__.return_value = act_conn
    orig_exec = actions.execute_reactivation
    mocker.patch(
        "app.services.orchestrator.actions.execute_reactivation",
        side_effect=lambda _p, **kw: orig_exec(act_pool, **kw),
    )

    events = list(orchestrator._handle_reactivation(405, "user-uuid-1", r, u))
    reply = events[-1]

    modify_mock.assert_not_called()
    assert reply["ticket_status"] == "resolved_by_ai"
    assert "already active" in reply["text"].lower()
    assert "not scheduled to cancel" in reply["text"].lower()


# ---------- Test Case 5: Already canceled subscription ----------

def test_tc5_already_canceled_subscription_cannot_be_reactivated(mocker):
    _, r, u, _ = _setup_reactivation_world(mocker, confirmed=True)

    sub_canceled = _sub("sub_old", status="canceled", cancel_at_period_end=False, period_end_ts=DEC_25_2026_TS)
    mocker.patch(
        "stripe.Subscription.list",
        side_effect=lambda **kw: MagicMock(data=[sub_canceled] if kw.get("status") == "canceled" else []),
    )
    modify_mock = mocker.patch("stripe.Subscription.modify")

    act_conn = MagicMock()
    act_conn.execute.return_value.fetchone.side_effect = [None, _open_settings()]
    act_pool = MagicMock()
    act_pool.connection.return_value.__enter__.return_value = act_conn
    orig_exec = actions.execute_reactivation
    mocker.patch(
        "app.services.orchestrator.actions.execute_reactivation",
        side_effect=lambda _p, **kw: orig_exec(act_pool, **kw),
    )

    events = list(orchestrator._handle_reactivation(406, "user-uuid-1", r, u))
    reply = events[-1]

    modify_mock.assert_not_called()
    assert reply["ticket_status"] == "resolved_by_ai"
    assert "already canceled" in reply["text"].lower()
    assert "cannot be reactivated" in reply["text"].lower()


# ---------- Test Case 6: Attempt to modify another customer's subscription ----------

def test_tc6_execute_reactivation_blocks_other_customers_subscription(mocker):
    other_sub = _sub("sub_other", status="active", cancel_at_period_end=True, customer="cus_VICTIM")
    mocker.patch(
        "stripe.Subscription.list",
        side_effect=lambda **kw: MagicMock(data=[other_sub] if kw.get("status") == "active" else []),
    )
    modify_mock = mocker.patch("stripe.Subscription.modify")

    act_pool = MagicMock()
    res = actions.execute_reactivation(
        act_pool,
        ticket_id=407,
        stripe_customer_id="cus_ATTACKER",
        executed_by="ai_auto",
    )

    modify_mock.assert_not_called()
    assert res.status == "rejected"
    assert "does not belong" in res.reason.lower()


def test_tc6_orchestrator_refuses_other_email_reactivation_without_stripe_call(mocker):
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.side_effect = [
        {"id": 408, "status": "open", "customer_ref": "u_attacker", "assigned_agent_id": None},
        {"n": 0},
    ]
    mock_conn.execute.return_value.fetchall.return_value = [
        {"sender": "customer", "content": "Remove scheduled cancellation for victim@example.com"}
    ]
    mock_pool = MagicMock()
    mock_pool.connection.return_value.__enter__.return_value = mock_conn
    mocker.patch("app.services.orchestrator.pool", mock_pool)
    mocker.patch(
        "app.services.orchestrator.understand",
        return_value=Understanding(intents=["reactivate_subscription"], confirmed_reactivation=True),
    )
    mocker.patch("app.services.orchestrator._save_understanding")
    end_mock = mocker.patch(
        "app.services.orchestrator._end",
        return_value={"type": "reply", "text": "refused", "ticket_status": "open"},
    )
    modify_mock = mocker.patch("stripe.Subscription.modify")
    react_mock = mocker.patch("app.services.orchestrator._handle_reactivation")

    events = list(orchestrator._run(408, session_email="attacker@example.com"))

    modify_mock.assert_not_called()
    react_mock.assert_not_called()
    end_mock.assert_called_once()
    assert "suspicious_attempt / impersonation" in end_mock.call_args.kwargs["handoff_reason"]
    assert events[-1]["ticket_status"] == "open"


# ---------- Emergency AI Kill Switch (ai_enabled=False) ----------

def test_ai_kill_switch_off_blocks_reactivation_card_and_llm(mocker):
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.side_effect = [
        {"id": 409, "status": "open", "customer_ref": "u_cust", "assigned_agent_id": None, "ai_enabled": False},
        {"n": 0},
    ]
    mock_conn.execute.return_value.fetchall.return_value = [
        {"sender": "customer", "content": "Mera scheduled cancellation hatana hai aur continue karna hai"}
    ]
    mock_pool = MagicMock()
    mock_pool.connection.return_value.__enter__.return_value = mock_conn
    mocker.patch("app.services.orchestrator.pool", mock_pool)

    understand_mock = mocker.patch("app.services.orchestrator.understand")
    react_mock = mocker.patch("app.services.orchestrator._handle_reactivation")
    list_mock = mocker.patch("stripe.Subscription.list")
    modify_mock = mocker.patch("stripe.Subscription.modify")
    handoff_mock = mocker.patch(
        "app.services.orchestrator._handoff",
        return_value={"type": "reply", "text": "Passing to human team", "ticket_status": "needs_human", "message_id": 1},
    )

    events = list(orchestrator._run(409, session_email="cust@example.com"))

    understand_mock.assert_not_called()
    react_mock.assert_not_called()
    list_mock.assert_not_called()
    modify_mock.assert_not_called()
    handoff_mock.assert_called_once_with(409, "AI is switched off by admin")
    assert events[-1]["ticket_status"] == "needs_human"


def test_ai_kill_switch_off_stops_held_ticket_llm_general_replies(mocker):
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.side_effect = [
        {"id": 410, "status": "needs_human", "customer_ref": "u_cust", "assigned_agent_id": None, "ai_enabled": False},
        {"n": 0},
    ]
    mock_conn.execute.return_value.fetchall.return_value = [
        {"sender": "customer", "content": "What is my subscription plan?"}
    ]
    mock_pool = MagicMock()
    mock_pool.connection.return_value.__enter__.return_value = mock_conn
    mocker.patch("app.services.orchestrator.pool", mock_pool)

    understand_mock = mocker.patch("app.services.orchestrator.understand")
    answer_mock = mocker.patch("app.services.orchestrator._answer_general")
    end_mock = mocker.patch(
        "app.services.orchestrator._end",
        return_value={"type": "reply", "text": "held", "ticket_status": "needs_human", "message_id": 2},
    )

    events = list(orchestrator._run(410, session_email="cust@example.com"))

    understand_mock.assert_not_called()
    answer_mock.assert_not_called()
    end_mock.assert_called_once()
    assert end_mock.call_args.args[2] == "needs_human"
    assert events[-1]["ticket_status"] == "needs_human"


def test_confirm_action_decline_reactivation_respects_ai_off(mocker):
    import uuid
    from app.api import chat as chat_api

    uid = str(uuid.uuid4())
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.side_effect = [
        {"id": 411, "status": "open", "customer_id": 1, "stripe_customer_id": "cus_1", "recent": True},
        {"stripe_customer_id": "cus_1"},
        {"ai_enabled": False},
    ]
    mock_pool = MagicMock()
    mock_pool.connection.return_value.__enter__.return_value = mock_conn
    mocker.patch("app.api.chat.pool", mock_pool)

    end_mock = mocker.patch("app.api.chat.orchestrator._end")
    handoff_mock = mocker.patch(
        "app.api.chat.orchestrator._handoff",
        return_value={"type": "reply", "text": "Handed off", "ticket_status": "needs_human", "message_id": 3},
    )

    res = chat_api.confirm_chat_action(
        chat_api.ConfirmActionIn(user_id=uuid.UUID(uid), ticket_id=411, action="decline_reactivation")
    )

    end_mock.assert_not_called()
    handoff_mock.assert_called_once_with(411, "AI is switched off by admin")
    assert res["ticket_status"] == "needs_human"


def test_confirm_action_reactivate_respects_ai_off_no_stripe_mutation(mocker):
    import uuid
    from app.api import chat as chat_api
    from app.services.actions import ActionResult

    uid = str(uuid.uuid4())
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.side_effect = [
        {"id": 412, "status": "open", "customer_id": 1, "stripe_customer_id": "cus_1", "recent": True},
        {"stripe_customer_id": "cus_1"},
    ]
    mock_pool = MagicMock()
    mock_pool.connection.return_value.__enter__.return_value = mock_conn
    mocker.patch("app.api.chat.pool", mock_pool)

    modify_mock = mocker.patch("stripe.Subscription.modify")
    mocker.patch(
        "app.services.actions.execute_reactivation",
        return_value=ActionResult("blocked", "AI is switched off, so every action needs a human", code="kill_switch"),
    )
    req_approval_mock = mocker.patch(
        "app.api.chat.orchestrator._request_approval",
        return_value={"type": "reply", "text": "Needs approval", "ticket_status": "waiting_for_approval", "message_id": 4},
    )

    res = chat_api.confirm_chat_action(
        chat_api.ConfirmActionIn(user_id=uuid.UUID(uid), ticket_id=412, action="reactivate_subscription")
    )

    modify_mock.assert_not_called()
    req_approval_mock.assert_called_once()
    assert res["ticket_status"] == "waiting_for_approval"


def test_ai_resumed_reopens_waiting_for_agent_from_kill_switch(mocker):
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.side_effect = [
        {
            "id": 413,
            "status": "waiting_for_agent",
            "customer_ref": "u_cust",
            "assigned_agent_id": None,
            "handoff_reason": "AI is switched off by admin",
            "ai_enabled": True,
        },
        {"n": 0},
    ]
    mock_conn.execute.return_value.fetchall.return_value = [
        {"sender": "customer", "content": "Remove my scheduled cancellation"}
    ]
    mock_pool = MagicMock()
    mock_pool.connection.return_value.__enter__.return_value = mock_conn
    mocker.patch("app.services.orchestrator.pool", mock_pool)

    understand_mock = mocker.patch(
        "app.services.orchestrator.understand",
        return_value=Understanding(intents=["reactivate_subscription"], confirmed_reactivation=False),
    )
    mocker.patch("app.services.orchestrator._save_understanding")
    react_mock = mocker.patch(
        "app.services.orchestrator._handle_reactivation",
        return_value=iter([{"type": "reply", "text": "Confirm?", "ticket_status": "open", "message_id": 10}]),
    )
    end_mock = mocker.patch("app.services.orchestrator._end")

    events = list(orchestrator._run(413, session_email="cust@example.com"))

    understand_mock.assert_called_once()
    react_mock.assert_called_once()
    end_mock.assert_not_called()
    sqls = [str(c.args[0]).lower() for c in mock_conn.execute.call_args_list]
    assert any("update tickets set status='open', handoff_reason=null" in s for s in sqls)
    assert events[-1]["ticket_status"] == "open"


def test_ai_on_does_not_hijack_customer_requested_waiting_for_agent(mocker):
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.side_effect = [
        {
            "id": 414,
            "status": "waiting_for_agent",
            "customer_ref": "u_cust",
            "assigned_agent_id": None,
            "handoff_reason": "customer asked for a person",
            "ai_enabled": True,
        },
        {"n": 0},
    ]
    mock_conn.execute.return_value.fetchall.return_value = [
        {"sender": "customer", "content": "Remove my scheduled cancellation"}
    ]
    mock_pool = MagicMock()
    mock_pool.connection.return_value.__enter__.return_value = mock_conn
    mocker.patch("app.services.orchestrator.pool", mock_pool)

    mocker.patch(
        "app.services.orchestrator.understand",
        return_value=Understanding(intents=["reactivate_subscription"], confirmed_reactivation=False),
    )
    react_mock = mocker.patch("app.services.orchestrator._handle_reactivation")
    end_mock = mocker.patch(
        "app.services.orchestrator._end",
        return_value={"type": "reply", "text": "connecting", "ticket_status": "waiting_for_agent", "message_id": 11},
    )

    events = list(orchestrator._run(414, session_email="cust@example.com"))

    react_mock.assert_not_called()
    end_mock.assert_called_once()
    sqls = [str(c.args[0]).lower() for c in mock_conn.execute.call_args_list]
    assert not any("update tickets set status='open'" in s for s in sqls)
    assert events[-1]["ticket_status"] == "waiting_for_agent"
