import sys
import pathlib
from datetime import datetime, timezone
from unittest.mock import MagicMock

from fastapi.testclient import TestClient

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.core.security import create_access_token
from app.main import app
from app.services import orchestrator

client = TestClient(app)


def _mock_staff(mocker, *, staff_id: int, role: str, email: str, name: str):
    token = create_access_token({"id": staff_id, "email": email, "role": role})
    sec_conn = MagicMock()
    sec_conn.execute.return_value.fetchone.return_value = {
        "id": staff_id,
        "auth_user_id": f"u-{staff_id}",
        "email": email,
        "name": name,
        "role": role,
        "availability": "available",
        "session_version": 1,
        "is_active": True,
    }
    sec_pool = MagicMock()
    sec_pool.connection.return_value.__enter__.return_value = sec_conn
    mocker.patch("app.core.security.pool", sec_pool)
    return {"Authorization": f"Bearer {token}"}


def test_update_team_member_updates_name_role_availability_and_password(mocker):
    headers = _mock_staff(mocker, staff_id=1, role="admin", email="admin@cloudnotes.com", name="Admin")

    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.return_value = {
        "id": 5,
        "email": "yash@cloudnotes.com",
        "name": "Yash Updated",
        "role": "approver",
        "availability": "available",
    }
    mock_pool = MagicMock()
    mock_pool.connection.return_value.__enter__.return_value = mock_conn
    mocker.patch("app.api.settings.pool", mock_pool)

    res = client.put(
        "/api/settings/team/5",
        headers=headers,
        json={
            "name": "Yash Updated",
            "role": "approver",
            "availability": "available",
            "password": "NewStrongPassword@1",
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["ok"] is True
    assert body["member"]["name"] == "Yash Updated"
    assert body["member"]["role"] == "approver"

    # Blank name rejected with 400
    res_blank = client.put("/api/settings/team/5", headers=headers, json={"name": "   "})
    assert res_blank.status_code == 400

    # Weak password rejected with 400
    res_weak = client.put("/api/settings/team/5", headers=headers, json={"password": "weak"})
    assert res_weak.status_code == 400

    # Invalid role rejected with 422
    res_bad_role = client.put("/api/settings/team/5", headers=headers, json={"role": "superadmin"})
    assert res_bad_role.status_code == 422

    # Missing team member returns 404
    mock_conn.execute.return_value.fetchone.return_value = None
    res_missing = client.put("/api/settings/team/999", headers=headers, json={"name": "Ghost"})
    assert res_missing.status_code == 404


def test_rbac_matrix_across_all_four_roles(mocker):
    # Shared DB mocks for endpoints that pass RBAC
    t_conn = MagicMock()
    t_conn.execute.return_value.fetchone.return_value = {
        "id": 10,
        "status": "open",
        "customer_id": None,
        "assigned_agent_id": None,
        "previous_agent_name": None,
    }
    t_conn.execute.return_value.fetchall.return_value = []
    t_pool = MagicMock()
    t_pool.connection.return_value.__enter__.return_value = t_conn
    mocker.patch("app.api.tickets.pool", t_pool)
    mocker.patch("app.api.settings.pool", t_pool)
    mocker.patch("app.api.users.pool", t_pool)

    # Approver: CANNOT reply or takeover (403), CAN update status and flag wrong (200)
    approver_h = _mock_staff(mocker, staff_id=2, role="approver", email="app@cloudnotes.com", name="Approver")
    assert client.post("/api/tickets/10/reply", headers=approver_h, json={"message": "hi"}).status_code == 403
    assert client.post("/api/tickets/10/takeover", headers=approver_h).status_code == 403
    assert client.post("/api/tickets/10/status", headers=approver_h, json={"status": "closed"}).status_code == 200
    assert client.post("/api/tickets/10/flag-wrong", headers=approver_h, json={"reason": "wrong rule"}).status_code == 200
    assert client.get("/api/settings", headers=approver_h).status_code == 403
    assert client.get("/api/users/overview", headers=approver_h).status_code == 403

    # Agent: CAN reply, takeover, status, flag wrong; CANNOT access settings/users or approve
    agent_h = _mock_staff(mocker, staff_id=3, role="agent", email="agent@cloudnotes.com", name="Agent")
    assert client.post("/api/tickets/10/reply", headers=agent_h, json={"message": "hello"}).status_code == 200
    assert client.post("/api/tickets/10/takeover", headers=agent_h).status_code == 200
    assert client.post("/api/tickets/10/status", headers=agent_h, json={"status": "open"}).status_code == 200
    assert client.post("/api/tickets/10/flag-wrong", headers=agent_h, json={"reason": "check"}).status_code == 200
    assert client.post("/api/approvals/1/decide", headers=agent_h, json={"decision": "approved", "reason": "ok"}).status_code == 403
    assert client.get("/api/settings", headers=agent_h).status_code == 403
    assert client.get("/api/users/overview", headers=agent_h).status_code == 403

    # Viewer: CANNOT mutate anything (403)
    viewer_h = _mock_staff(mocker, staff_id=4, role="viewer", email="viewer@cloudnotes.com", name="Viewer")
    assert client.post("/api/tickets/10/reply", headers=viewer_h, json={"message": "hi"}).status_code == 403
    assert client.post("/api/tickets/10/status", headers=viewer_h, json={"status": "closed"}).status_code == 403
    assert client.post("/api/tickets/10/flag-wrong", headers=viewer_h, json={"reason": "bad"}).status_code == 403

    # Admin: CAN access users overview
    admin_h = _mock_staff(mocker, staff_id=1, role="admin", email="admin@cloudnotes.com", name="Admin")
    assert client.get("/api/users/overview", headers=admin_h).status_code == 200


def test_get_customer_details_returns_stripe_and_tickets(mocker):
    headers = _mock_staff(mocker, staff_id=3, role="agent", email="agent@cloudnotes.com", name="Agent")

    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.return_value = {
        "id": 7,
        "cloudnotes_user_id": "11111111-1111-1111-1111-111111111111",
        "email": "priya@example.com",
        "stripe_customer_id": "cus_test_7",
        "created_at": datetime(2026, 12, 1, tzinfo=timezone.utc),
    }
    mock_conn.execute.return_value.fetchall.return_value = [
        {
            "id": 101,
            "source": "chat",
            "use_case": "refund",
            "status": "resolved_by_ai",
            "handoff_reason": None,
            "created_at": datetime(2026, 12, 5, tzinfo=timezone.utc),
            "updated_at": datetime(2026, 12, 5, tzinfo=timezone.utc),
            "agent_name": None,
            "last_message": "Refund issued.",
        }
    ]
    mock_pool = MagicMock()
    mock_pool.connection.return_value.__enter__.return_value = mock_conn
    mocker.patch("app.api.users.pool", mock_pool)

    mocker.patch(
        "app.api.users.actions.verify_subscription_state",
        return_value={"status": "active", "cancel_at_period_end": False, "period_end_ts": 1800000000},
    )
    ch = MagicMock(id="ch_7", amount=2000, amount_refunded=0, currency="usd", status="succeeded", paid=True, disputed=False, created=1765000000)
    mocker.patch("stripe.Charge.list", return_value=MagicMock(data=[ch]))

    res = client.get("/api/users/customers/7", headers=headers)
    assert res.status_code == 200
    data = res.json()
    assert data["customer"]["email"] == "priya@example.com"
    assert data["subscription"]["subscribed"] is True
    assert data["subscription"]["plan"] == "CloudNotes Pro"
    assert len(data["payments"]) == 1
    assert data["payments"][0]["id"] == "ch_7"
    assert len(data["tickets"]) == 1


def test_confirm_action_account_deletion_routes_to_human(mocker):
    from app.core.config import settings

    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.side_effect = [
        {"id": "cust-1", "stripe_customer_id": "cus_1"},
        {"id": 99, "status": "open"},
        {"stripe_customer_id": "cus_1"},
    ]
    mock_pool = MagicMock()
    mock_pool.connection.return_value.__enter__.return_value = mock_conn
    mocker.patch("app.api.chat.pool", mock_pool)
    handoff_mock = mocker.patch.object(
        orchestrator,
        "_handoff",
        return_value={"ticket_status": "needs_human", "text": "Escalated to human", "message_id": 500, "card": None},
    )

    res = client.post(
        "/chat/confirm-action",
        headers={"X-Internal-Key": settings.internal_api_key},
        json={
            "user_id": "11111111-1111-1111-1111-111111111111",
            "action": "request_account_deletion",
        },
    )
    assert res.status_code == 200
    assert res.json()["ticket_status"] == "needs_human"
    assert handoff_mock.call_args.kwargs["always_human"] == "account_deletion"
