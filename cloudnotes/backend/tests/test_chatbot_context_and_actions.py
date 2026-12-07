"""Tests for CloudNotes customer chat context, interactive confirm-action proxy, and billing summary."""
from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from app.auth import current_user
from app import billing
from app.main import app


def _with_user_override(user_dict: dict):
    billing.invalidate_billing_cache()
    prev = app.dependency_overrides.get(current_user)
    async def _fake_user():
        return user_dict
    app.dependency_overrides[current_user] = _fake_user
    return prev


def _restore_user_override(prev):
    if prev is None:
        app.dependency_overrides.pop(current_user, None)
    else:
        app.dependency_overrides[current_user] = prev


def test_chat_context_combines_billing_and_supportpilot_context(mocker):
    prev = _with_user_override({"id": "11111111-1111-1111-1111-111111111111", "email": "alice@example.com"})
    try:
        mocker.patch("app.chat.get_billing_summary", return_value={
            "subscribed": True,
            "plan": "CloudNotes Pro",
            "price": "$20 / month",
            "billing_status": "active",
            "past_due": False,
            "cancel_at_period_end": True,
            "current_period_end": 1798000000,
            "recent_invoices": [],
            "payment_recovery_url": None,
        })

        fake_resp = MagicMock()
        fake_resp.status_code = 200
        fake_resp.json.return_value = {
            "customer_linked": True,
            "recent_tickets": [{"id": 12, "status": "open", "use_case": "cancellation"}],
            "pending_approvals": [],
        }

        async def _fake_get(*args, **kwargs):
            return fake_resp

        mocker.patch("httpx.AsyncClient.get", side_effect=_fake_get)

        client = TestClient(app)
        res = client.get("/chat/context")
        assert res.status_code == 200
        data = res.json()
        assert data["subscription"]["plan"] == "CloudNotes Pro"
        assert data["subscription"]["cancel_at_period_end"] is True
        assert data["recent_tickets"][0]["id"] == 12
    finally:
        _restore_user_override(prev)


def test_chat_confirm_action_uses_authenticated_user_id(mocker):
    prev = _with_user_override({"id": "22222222-2222-2222-2222-222222222222", "email": "bob@example.com"})
    captured = {}
    try:
        fake_resp = MagicMock()
        fake_resp.status_code = 200
        fake_resp.json.return_value = {"ok": True, "ticket_id": 44, "ticket_status": "resolved_by_ai"}

        async def _fake_post(url, json=None, headers=None, **kwargs):
            captured["json"] = json
            return fake_resp

        mocker.patch("httpx.AsyncClient.post", side_effect=_fake_post)

        client = TestClient(app)
        res = client.post("/chat/confirm-action", json={"ticket_id": 44, "action": "reactivate_subscription"})
        assert res.status_code == 200
        assert captured["json"]["user_id"] == "22222222-2222-2222-2222-222222222222"
        assert captured["json"]["action"] == "reactivate_subscription"
    finally:
        _restore_user_override(prev)


def test_billing_summary_includes_recovery_url_for_past_due_invoice(mocker):
    prev = _with_user_override({"id": "33333333-3333-3333-3333-333333333333", "email": "pastdue@example.com"})
    try:
        mocker.patch("app.billing.get_billing_status", return_value={
            "subscribed": True,
            "plan": "CloudNotes Pro (Past Due)",
            "price": "$20 / month",
            "billing_status": "past_due",
            "past_due": True,
            "cancel_at_period_end": False,
        })
        conn = MagicMock()
        conn.execute.return_value.fetchone.return_value = {"stripe_customer_id": "cus_pastdue_1"}
        mock_pool = MagicMock()
        mock_pool.connection.return_value.__enter__.return_value = conn
        mocker.patch("app.billing.pool", mock_pool)

        inv = MagicMock(id="in_1", amount_due=2000, status="open", created=1760000000, hosted_invoice_url="https://invoice.stripe.com/i/acct/test")
        mocker.patch("stripe.Invoice.list", return_value=MagicMock(data=[inv]))

        client = TestClient(app)
        res = client.get("/billing/summary")
        assert res.status_code == 200
        data = res.json()
        assert data["payment_recovery_url"] == "https://invoice.stripe.com/i/acct/test"
        assert data["recent_invoices"][0]["status"] == "open"
    finally:
        _restore_user_override(prev)
