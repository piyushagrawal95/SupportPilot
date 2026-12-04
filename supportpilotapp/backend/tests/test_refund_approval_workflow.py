"""Comprehensive tests for the >$50 Refund Approval workflow, amount validation, HELD ticket recovery, and RBAC."""
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app.core.security import create_access_token
from app.domain.decisions import Outcome
from app.domain.facts import ChargeFacts, CustomerHistory, Limits
from app.domain.policy import decide_refund_request
from app.main import app
from app.services import actions, orchestrator
from app.services.understand import Understanding, extract_requested_amount_cents

client = TestClient(app)


def _charge(amount_cents: int, refunded_cents: int = 0, days_ago: int = 1, cid: str = "ch_test_60") -> ChargeFacts:
    now = datetime.now(timezone.utc)
    return ChargeFacts(
        charge_id=cid,
        amount_cents=amount_cents,
        refunded_cents=refunded_cents,
        created_at=now - timedelta(days=days_ago),
        period_start=now - timedelta(days=days_ago),
        period_end=now + timedelta(days=30 - days_ago),
    )


def _limits(*, auto_refund: bool = True, limit_cents: int = 5000) -> Limits:
    return Limits(
        ai_enabled=True,
        watching_mode=False,
        auto_mode_for_case=auto_refund,
        auto_refund_limit_cents=limit_cents,
        daily_cap_cents=50000,
        auto_refunded_today_cents=0,
    )


def test_extract_requested_amount_cents():
    assert extract_requested_amount_cents("I want a full refund of $60. Please check whether I am eligible.") == 6000
    assert extract_requested_amount_cents("Refund $50.00 please") == 5000
    assert extract_requested_amount_cents("Please refund USD 100") == 10000
    assert extract_requested_amount_cents("I need 30 dollars back") == 3000
    assert extract_requested_amount_cents("Please refund my last payment") is None


def test_policy_30_dollar_eligible_follows_auto_refund():
    d = decide_refund_request(
        _charge(6000), CustomerHistory(False), _limits(auto_refund=True),
        datetime.now(timezone.utc), requested_amount_cents=3000,
    )
    assert d.outcome == Outcome.ALLOW
    assert d.amount_cents == 3000


def test_policy_50_dollar_boundary_allows_up_to_50_dollars():
    d = decide_refund_request(
        _charge(10000), CustomerHistory(False), _limits(auto_refund=True, limit_cents=5000),
        datetime.now(timezone.utc), requested_amount_cents=5000,
    )
    assert d.outcome == Outcome.ALLOW
    assert d.amount_cents == 5000


def test_policy_60_and_100_dollar_require_human_approval():
    now = datetime.now(timezone.utc)
    for req_cents in (6000, 10000):
        d = decide_refund_request(
            _charge(req_cents), CustomerHistory(False), _limits(auto_refund=True, limit_cents=5000),
            now, requested_amount_cents=req_cents,
        )
        assert d.outcome == Outcome.NEEDS_APPROVAL
        assert d.rule == "OVER_AUTO_LIMIT"
        assert d.amount_cents == req_cents


def test_policy_requested_amount_exceeding_original_charge_is_blocked():
    # Customer only paid $20 but asked for $60 -> never approve/refund $60
    d = decide_refund_request(
        _charge(2000), CustomerHistory(False), _limits(auto_refund=True),
        datetime.now(timezone.utc), requested_amount_cents=6000,
    )
    assert d.outcome == Outcome.BLOCK
    assert d.rule == "EXCEEDS_CHARGE_AMOUNT"
    assert d.amount_cents == 0


def test_policy_already_fully_refunded_is_rejected():
    d = decide_refund_request(
        _charge(6000, refunded_cents=6000), CustomerHistory(False), _limits(auto_refund=True),
        datetime.now(timezone.utc), requested_amount_cents=6000,
    )
    assert d.outcome == Outcome.BLOCK
    assert d.rule == "ALREADY_REFUNDED"


def test_60_dollar_refund_on_unassigned_needs_human_ticket_creates_approval(mocker):
    """Reproduces Ticket #220 trap: an earlier unassigned needs_human ticket receives
    'I want a full refund of $60'. Must evaluate Stripe charge and create a pending approval."""
    msg = (
        "I purchased a subscription recently, but I am not satisfied with the service. "
        "I want a full refund of $60. Please check whether I am eligible for a refund."
    )
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.side_effect = [
        # 1. _run: select ticket
        {"id": 220, "status": "needs_human", "customer_ref": "u-60", "assigned_agent_id": None},
        # 2. _run: prior_unclear
        {"n": 0},
        # 3. _save_understanding: (no fetchone)
        # 4. _handle_refund: get_stripe_customer_id
        {"stripe_customer_id": "cus_60"},
        # 5. _handle_refund: load_limits
        {
            "ai_enabled": True, "watching_mode": False, "auto_refund_limit_cents": 5000,
            "daily_cap_cents": 50000, "auto_mode": {"refund": True}, "auto_refunds_paused": False,
        },
        # 6. _handle_refund: load_limits -> today sum
        {"total": 0},
        # 7. _handle_refund: load_history -> recent auto refund
        None,
    ]
    mock_conn.execute.return_value.fetchall.side_effect = [
        [{"sender": "customer", "content": msg}],
        [],
    ]
    mock_pool = MagicMock()
    mock_pool.connection.return_value.__enter__.return_value = mock_conn
    mocker.patch("app.services.orchestrator.pool", mock_pool)
    mocker.patch("app.services.orchestrator.understand", return_value=Understanding(intents=["refund_request"], requested_amount_cents=6000))
    mocker.patch("app.services.orchestrator.fetch_charge_facts", return_value=[_charge(6000, cid="ch_real_60")])
    refund_spy = mocker.patch("stripe.Refund.create")
    req_app = mocker.patch(
        "app.services.orchestrator._request_approval",
        return_value={"type": "reply", "text": "Needs approval #220", "ticket_status": "waiting_for_approval"},
    )

    events = list(orchestrator._run(220))
    assert events[-1]["ticket_status"] == "waiting_for_approval"
    refund_spy.assert_not_called()
    req_app.assert_called_once()
    args, kwargs = req_app.call_args
    assert args[0] == 220
    assert args[1].charge_id == "ch_real_60"
    assert args[2] == 6000
    assert args[4] == "OVER_AUTO_LIMIT"
    assert kwargs["customer_ref"] == "u-60"
    assert kwargs["requested_amount_cents"] == 6000
    assert "full refund of $60" in kwargs["customer_reason"]


def test_request_approval_rejects_missing_charge_without_creating_approval(mocker):
    mock_conn = MagicMock()
    mock_pool = MagicMock()
    mock_pool.connection.return_value.__enter__.return_value = mock_conn
    mocker.patch("app.services.orchestrator.pool", mock_pool)
    end_mock = mocker.patch("app.services.orchestrator._end", return_value={"type": "reply", "ticket_status": "needs_human"})

    res = orchestrator._request_approval(
        ticket_id=301, charge=None, amount_cents=6000, use_case="refund",
        rule="OVER_AUTO_LIMIT", reason="Missing charge", is_dup=False, also="",
    )
    assert res["ticket_status"] == "needs_human"
    end_mock.assert_called_once()
    sqls = [str(c.args[0]).lower() for c in mock_conn.execute.call_args_list]
    assert not any("insert into approvals" in s for s in sqls)


def test_no_valid_payment_never_creates_approval(mocker):
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.side_effect = [
        {"stripe_customer_id": "cus_empty"},
        {
            "ai_enabled": True, "watching_mode": False, "auto_refund_limit_cents": 5000,
            "daily_cap_cents": 50000, "auto_mode": {"refund": True}, "auto_refunds_paused": False,
        },
        {"total": 0},
        None,
    ]
    mock_pool = MagicMock()
    mock_pool.connection.return_value.__enter__.return_value = mock_conn
    mocker.patch("app.services.orchestrator.pool", mock_pool)
    mocker.patch("app.services.orchestrator.fetch_charge_facts", return_value=[])
    req_app = mocker.patch("app.services.orchestrator._request_approval")
    end_mock = mocker.patch("app.services.orchestrator._end", return_value={"type": "reply", "ticket_status": "open"})

    from app.services.planner import Route
    events = list(orchestrator._handle_refund(
        302, "u-empty", Route("handle", intent="refund_request", use_case="refund"),
        Understanding(intents=["refund_request"], requested_amount_cents=6000),
        customer_reason="I want a $60 refund",
    ))
    assert events[-1]["ticket_status"] == "open"
    req_app.assert_not_called()
    end_mock.assert_called_once()


def test_exceeds_charge_amount_never_creates_approval_or_refunds(mocker):
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.side_effect = [
        {"stripe_customer_id": "cus_20"},
        {
            "ai_enabled": True, "watching_mode": False, "auto_refund_limit_cents": 5000,
            "daily_cap_cents": 50000, "auto_mode": {"refund": True}, "auto_refunds_paused": False,
        },
        {"total": 0},
        None,
    ]
    mock_pool = MagicMock()
    mock_pool.connection.return_value.__enter__.return_value = mock_conn
    mocker.patch("app.services.orchestrator.pool", mock_pool)
    mocker.patch("app.services.orchestrator.fetch_charge_facts", return_value=[_charge(2000, cid="ch_20")])
    req_app = mocker.patch("app.services.orchestrator._request_approval")
    refund_spy = mocker.patch("stripe.Refund.create")
    end_mock = mocker.patch("app.services.orchestrator._end", return_value={"type": "reply", "ticket_status": "resolved_by_ai"})

    from app.services.planner import Route
    events = list(orchestrator._handle_refund(
        303, "u-20", Route("handle", intent="refund_request", use_case="refund"),
        Understanding(intents=["refund_request"], requested_amount_cents=6000),
        customer_reason="I want a full refund of $60",
    ))
    assert events[-1]["ticket_status"] == "resolved_by_ai"
    req_app.assert_not_called()
    refund_spy.assert_not_called()
    assert "$60.00" in end_mock.call_args[0][1]
    assert "$20.00" in end_mock.call_args[0][1]


def test_unauthorized_agent_cannot_decide_approval_returns_403(mocker):
    agent_tok = create_access_token({"id": 7, "email": "agent@cloudnotes.com", "role": "agent"})
    sec_conn = MagicMock()
    sec_conn.execute.return_value.fetchone.return_value = {
        "id": 7, "auth_user_id": "u7", "email": "agent@cloudnotes.com",
        "name": "Agent", "role": "agent", "availability": "available",
    }
    sec_pool = MagicMock()
    sec_pool.connection.return_value.__enter__.return_value = sec_conn
    mocker.patch("app.core.security.pool", sec_pool)

    res = client.post(
        "/api/approvals/99/decide",
        headers={"Authorization": f"Bearer {agent_tok}"},
        json={"decision": "approved", "reason": "Trying to bypass"},
    )
    assert res.status_code == 403


def test_approver_approval_revalidates_stripe_and_rejection_preserves_reason(mocker):
    approver_tok = create_access_token({"id": 9, "email": "kashish@cloudnotes.com", "role": "approver"})
    sec_conn = MagicMock()
    sec_conn.execute.return_value.fetchone.return_value = {
        "id": 9, "auth_user_id": "u9", "email": "kashish@cloudnotes.com",
        "name": "Kashish", "role": "approver", "availability": "available",
    }
    sec_pool = MagicMock()
    sec_pool.connection.return_value.__enter__.return_value = sec_conn
    mocker.patch("app.core.security.pool", sec_pool)

    app_conn = MagicMock()
    app_conn.execute.return_value.fetchone.side_effect = [
        {
            "id": 51, "ticket_id": 220, "action_type": "refund", "stripe_charge_id": "ch_60",
            "stripe_customer_id": "cus_60", "amount_cents": 6000, "status": "pending",
            "expires_at": datetime.now(timezone.utc) + timedelta(hours=24),
            "use_case": "refund", "assigned_agent_id": None, "customer_email": "cust@example.com",
            "evidence": {"linked_ticket_ids": [220]},
        },
    ]
    app_conn.execute.return_value.fetchall.return_value = [{"ticket_id": 220, "email": "cust@example.com"}]
    app_pool = MagicMock()
    app_pool.connection.return_value.__enter__.return_value = app_conn
    mocker.patch("app.api.approvals.pool", app_pool)
    mocker.patch("app.api.approvals.emailer.send_once")
    mocker.patch("app.api.approvals.audit.record_audit")
    exec_mock = mocker.patch(
        "app.api.approvals.actions.execute_refund",
        return_value=actions.ActionResult("done", "Refund completed", "re_60", 6000),
    )

    res = client.post(
        "/api/approvals/51/decide",
        headers={"Authorization": f"Bearer {approver_tok}"},
        json={"decision": "approved", "reason": "Verified $60 charge within 7-day policy"},
    )
    assert res.status_code == 200
    assert res.json()["ok"] is True
    assert res.json()["status"] == "approved"
    exec_mock.assert_called_once()

    # Now test missing stripe_charge_id fails revalidation safely as stale
    app_conn.execute.return_value.fetchone.side_effect = [
        {
            "id": 53, "ticket_id": 222, "action_type": "refund", "stripe_charge_id": None,
            "stripe_customer_id": "cus_60", "amount_cents": 6000, "status": "pending",
            "expires_at": datetime.now(timezone.utc) + timedelta(hours=24),
            "use_case": "refund", "assigned_agent_id": None, "customer_email": "cust@example.com",
            "evidence": {"linked_ticket_ids": [222]},
        },
    ]
    exec_mock.reset_mock()
    res_stale = client.post(
        "/api/approvals/53/decide",
        headers={"Authorization": f"Bearer {approver_tok}"},
        json={"decision": "approved", "reason": "Try executing missing charge"},
    )
    assert res_stale.status_code == 200
    assert res_stale.json()["ok"] is False
    assert res_stale.json()["approval_status"] == "stale"
    exec_mock.assert_not_called()

    # Now test rejection preserves reason and never calls execute_refund
    app_conn.execute.return_value.fetchone.side_effect = [
        {
            "id": 52, "ticket_id": 221, "action_type": "refund", "stripe_charge_id": "ch_60b",
            "stripe_customer_id": "cus_60", "amount_cents": 6000, "status": "pending",
            "expires_at": datetime.now(timezone.utc) + timedelta(hours=24),
            "use_case": "refund", "assigned_agent_id": None, "customer_email": "cust@example.com",
            "evidence": {"linked_ticket_ids": [221]},
        },
    ]
    exec_mock.reset_mock()
    res_rej = client.post(
        "/api/approvals/52/decide",
        headers={"Authorization": f"Bearer {approver_tok}"},
        json={"decision": "rejected", "reason": "Account violates abuse policy"},
    )
    assert res_rej.status_code == 200
    assert res_rej.json()["status"] == "rejected"
    exec_mock.assert_not_called()
    rej_updates = [
        c for c in app_conn.execute.call_args_list
        if "set status = 'rejected'" in str(c.args[0]).lower()
    ]
    assert rej_updates and rej_updates[0].args[1][1] == "Account violates abuse policy"
