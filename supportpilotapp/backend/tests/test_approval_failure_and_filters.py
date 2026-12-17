"""Backend & integration tests for approval execution failures, Stripe error isolation, and status filters."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest
import stripe
from fastapi.testclient import TestClient

from app.core.security import create_access_token
from app.main import app
from app.services import actions

client = TestClient(app)


def _mock_approver(mocker):
    tok = create_access_token({"id": 9, "email": "kashish@cloudnotes.com", "role": "approver"})
    sec_conn = MagicMock()
    sec_conn.execute.return_value.fetchone.return_value = {
        "id": 9,
        "auth_user_id": "u9",
        "email": "kashish@cloudnotes.com",
        "name": "Kashish",
        "role": "approver",
        "availability": "available",
        "session_version": 1,
        "is_active": True,
    }
    sec_pool = MagicMock()
    sec_pool.connection.return_value.__enter__.return_value = sec_conn
    mocker.patch("app.core.security.pool", sec_pool)
    return {"Authorization": f"Bearer {tok}"}


def test_execute_refund_success_stores_stripe_ref_and_marks_done(mocker):
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.side_effect = [
        None,        # no existing idempotency row
        {"id": 701}, # insert pending returning id
    ]
    mock_pool = MagicMock()
    mock_pool.connection.return_value.__enter__.return_value = mock_conn

    mocker.patch("app.services.actions.stripe.Charge.retrieve", return_value={
        "id": "ch_ok_701",
        "customer": "cus_701",
        "status": "succeeded",
        "paid": True,
        "disputed": False,
        "amount": 8000,
        "amount_refunded": 0,
    })
    refund_create = mocker.patch("app.services.actions.stripe.Refund.create", return_value={
        "id": "re_ok_701",
        "status": "succeeded",
    })

    res = actions.execute_refund(
        mock_pool,
        ticket_id=301,
        stripe_customer_id="cus_701",
        charge_id="ch_ok_701",
        amount_cents=8000,
        executed_by="ai_after_approval",
        approval_id=41,
        conn=mock_conn,
    )
    assert res.status == "done"
    assert res.stripe_ref == "re_ok_701"
    refund_create.assert_called_once_with(
        charge="ch_ok_701",
        amount=8000,
        idempotency_key="refund:ch_ok_701:8000",
    )
    done_updates = [
        c for c in mock_conn.execute.call_args_list
        if "update actions set status=" in str(c.args[0]).lower()
    ]
    assert done_updates
    assert done_updates[-1].args[1][0] == "done"
    assert done_updates[-1].args[1][2] == "re_ok_701"


def test_execute_refund_stripe_failure_preserves_error_and_marks_failed(mocker):
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.side_effect = [
        None,
        {"id": 702},
    ]
    mock_pool = MagicMock()
    mock_pool.connection.return_value.__enter__.return_value = mock_conn

    mocker.patch("app.services.actions.stripe.Charge.retrieve", return_value={
        "id": "ch_fail_702",
        "customer": "cus_702",
        "status": "succeeded",
        "paid": True,
        "disputed": False,
        "amount": 8000,
        "amount_refunded": 0,
    })
    mocker.patch(
        "app.services.actions.stripe.Refund.create",
        side_effect=stripe.error.APIError("Stripe API timeout during refund"),
    )

    res = actions.execute_refund(
        mock_pool,
        ticket_id=302,
        stripe_customer_id="cus_702",
        charge_id="ch_fail_702",
        amount_cents=8000,
        executed_by="ai_after_approval",
        approval_id=42,
        conn=mock_conn,
    )
    assert res.status == "failed"
    fail_updates = [
        c for c in mock_conn.execute.call_args_list
        if "update actions set status=" in str(c.args[0]).lower()
    ]
    assert fail_updates
    assert fail_updates[-1].args[1][0] == "failed"
    assert "Stripe API timeout" in fail_updates[-1].args[1][1]


def test_execute_refund_duplicate_already_done_never_calls_stripe(mocker):
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.return_value = {
        "id": 703,
        "status": "done",
        "stripe_ref": "re_existing_703",
    }
    mock_pool = MagicMock()
    mock_pool.connection.return_value.__enter__.return_value = mock_conn
    refund_spy = mocker.patch("app.services.actions.stripe.Refund.create")

    res = actions.execute_refund(
        mock_pool,
        ticket_id=303,
        stripe_customer_id="cus_703",
        charge_id="ch_dup_703",
        amount_cents=8000,
        executed_by="ai_after_approval",
        approval_id=43,
        conn=mock_conn,
    )
    assert res.status == "already_done"
    assert res.stripe_ref == "re_existing_703"
    refund_spy.assert_not_called()


def test_decide_approval_end_to_end_stripe_failure_and_already_done(mocker):
    headers = _mock_approver(mocker)
    mocker.patch("app.api.approvals.emailer.send_once")
    mocker.patch("app.api.approvals.audit.record_audit")

    # 1) End-to-end: POST /api/approvals/81/decide -> real execute_refund() -> Stripe Refund.create raises error -> approval marked failed
    conn_fail = MagicMock()
    conn_fail.execute.return_value.fetchone.side_effect = [
        {
            "id": 81,
            "ticket_id": 401,
            "action_type": "refund",
            "stripe_charge_id": "ch_e2e_fail",
            "stripe_customer_id": "cus_e2e",
            "amount_cents": 8000,
            "status": "pending",
            "expires_at": datetime.now(timezone.utc) + timedelta(hours=12),
            "use_case": "refund",
            "assigned_agent_id": None,
            "customer_email": "cust@example.com",
            "evidence": {"linked_ticket_ids": [401]},
        },
        None,        # execute_refund: no existing action
        {"id": 911}, # execute_refund: insert pending action
    ]
    conn_fail.execute.return_value.fetchall.return_value = [{"ticket_id": 401, "email": "cust@example.com"}]
    pool_fail = MagicMock()
    pool_fail.connection.return_value.__enter__.return_value = conn_fail
    mocker.patch("app.api.approvals.pool", pool_fail)
    mocker.patch("app.services.actions.stripe.Charge.retrieve", return_value={
        "id": "ch_e2e_fail", "customer": "cus_e2e", "status": "succeeded",
        "paid": True, "disputed": False, "amount": 8000, "amount_refunded": 0,
    })
    mocker.patch("app.services.actions.stripe.Refund.create", side_effect=stripe.error.APIConnectionError("Stripe unreachable"))

    r_fail = client.post(
        "/api/approvals/81/decide",
        headers=headers,
        json={"decision": "approved", "reason": "Confirmed $80 duplicate"},
    )
    assert r_fail.status_code == 200
    body_fail = r_fail.json()
    assert body_fail["ok"] is False
    assert body_fail["status"] == "execution_failed"
    assert body_fail["approval_status"] == "failed"
    assert "Stripe" in body_fail["error"]

    app_upd = [c for c in conn_fail.execute.call_args_list if "update approvals" in str(c.args[0]).lower()]
    assert app_upd and app_upd[-1].args[1][0] == "failed"

    # 2) End-to-end: already_done action returns ok=True with refund_status='already_done' and stripe_ref
    conn_dup = MagicMock()
    conn_dup.execute.return_value.fetchone.side_effect = [
        {
            "id": 82,
            "ticket_id": 402,
            "action_type": "refund",
            "stripe_charge_id": "ch_e2e_done",
            "stripe_customer_id": "cus_e2e",
            "amount_cents": 8000,
            "status": "pending",
            "expires_at": datetime.now(timezone.utc) + timedelta(hours=12),
            "use_case": "refund",
            "assigned_agent_id": None,
            "customer_email": "cust@example.com",
            "evidence": {"linked_ticket_ids": [402]},
        },
        {"id": 912, "status": "done", "stripe_ref": "re_already_82"},
    ]
    conn_dup.execute.return_value.fetchall.return_value = [{"ticket_id": 402, "email": "cust@example.com"}]
    pool_dup = MagicMock()
    pool_dup.connection.return_value.__enter__.return_value = conn_dup
    mocker.patch("app.api.approvals.pool", pool_dup)

    r_dup = client.post(
        "/api/approvals/82/decide",
        headers=headers,
        json={"decision": "approved", "reason": "Confirmed"},
    )
    assert r_dup.status_code == 200
    assert r_dup.json() == {
        "ok": True,
        "status": "approved",
        "refund_status": "already_done",
        "stripe_ref": "re_already_82",
    }


def test_list_approvals_status_filters_and_invalid_filter_rejected(mocker):
    headers = _mock_approver(mocker)
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchall.return_value = [
        {
            "id": 90,
            "ticket_id": 501,
            "action_type": "refund",
            "status": "failed",
            "amount_cents": 8000,
            "stripe_charge_id": "ch_90",
            "action_status": "failed",
            "stripe_ref": None,
            "action_error": "Stripe timeout",
            "action_completed_at": None,
        }
    ]
    mock_pool = MagicMock()
    mock_pool.connection.return_value.__enter__.return_value = mock_conn
    mocker.patch("app.api.approvals.pool", mock_pool)

    for st in ("pending", "approved", "failed", "stale", "rejected", "expired", "all"):
        res = client.get(f"/api/approvals?status={st}", headers=headers)
        assert res.status_code == 200
        assert isinstance(res.json(), list)

    bad = client.get("/api/approvals?status=bogus_status", headers=headers)
    assert bad.status_code == 400
