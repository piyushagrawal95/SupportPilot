import json
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app.api import chat as chat_api
from app.api import webhooks as webhooks_api
from app.core.config import settings
from app.core.security import create_access_token
from app.main import app

client = TestClient(app)
INTERNAL_HEADERS = {"X-Internal-Key": settings.internal_api_key}


# ---------- Task 2: Chat Request Idempotency ----------

def test_chat_request_idempotency_replays_completed_request_without_duplicate_ticket(mocker):
    mock_conn = MagicMock()
    # 1st fetchone: insert on conflict do nothing -> None (already exists)
    # 2nd fetchone: select from chat_requests -> status='done', ticket_id=77, reply_message_id=501
    # 3rd fetchone: second loop read -> status='done', ticket_id=77, reply_message_id=501
    # 4th fetchone: select status from tickets -> {"id": 77, "status": "resolved_by_ai"}
    # 5th fetchone: select content from messages -> {"id": 501, "content": "Already processed cleanly."}
    mock_conn.execute.return_value.fetchone.side_effect = [
        None,
        {"ticket_id": 77, "reply_message_id": 501, "status": "done"},
        {"ticket_id": 77, "reply_message_id": 501, "status": "done"},
        {"id": 77, "status": "resolved_by_ai"},
        {"id": 501, "content": "Already processed cleanly."},
    ]
    mock_pool = MagicMock()
    mock_pool.connection.return_value.__enter__.return_value = mock_conn
    mocker.patch.object(chat_api, "pool", mock_pool)
    orch_mock = mocker.patch("app.api.chat.orchestrator.run")
    find_mock = mocker.patch("app.api.chat._find_or_create_ticket")

    res = client.post(
        "/chat/message",
        headers=INTERNAL_HEADERS,
        json={
            "user_id": "11111111-1111-1111-1111-111111111111",
            "message": "charged twice",
            "request_id": "req-dup-123",
        },
    )

    assert res.status_code == 200
    orch_mock.assert_not_called()
    find_mock.assert_not_called()
    events = [json.loads(line[6:]) for line in res.text.splitlines() if line.startswith("data: ")]
    assert events[0] == {"type": "ticket", "ticket_id": 77, "status": "resolved_by_ai"}
    assert "".join(e["text"] for e in events if e["type"] == "token") == "Already processed cleanly."
    assert events[-1] == {"type": "done", "ticket_status": "resolved_by_ai", "message_id": 501}


def test_chat_request_idempotency_returns_409_when_in_progress(mocker):
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.side_effect = [
        None,  # insert on conflict do nothing -> None
        {"ticket_id": None, "reply_message_id": None, "status": "in_progress"},
    ] + [{"ticket_id": None, "reply_message_id": None, "status": "in_progress"}] * 6
    mock_pool = MagicMock()
    mock_pool.connection.return_value.__enter__.return_value = mock_conn
    mocker.patch.object(chat_api, "pool", mock_pool)
    mocker.patch("app.api.chat.time.sleep")
    orch_mock = mocker.patch("app.api.chat.orchestrator.run")

    res = client.post(
        "/chat/message",
        headers=INTERNAL_HEADERS,
        json={
            "user_id": "11111111-1111-1111-1111-111111111111",
            "message": "charged twice",
            "request_id": "req-inflight-1",
        },
    )

    assert res.status_code == 409
    orch_mock.assert_not_called()


# ---------- Task 3: Webhook Error Recording ----------

def test_webhook_process_event_records_error_before_propagating(mocker):
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.return_value = {"processed_at": None}
    err_conn = MagicMock()
    mock_pool = MagicMock()
    mock_pool.connection.return_value.__enter__.side_effect = [mock_conn, err_conn]
    mocker.patch.object(webhooks_api, "pool", mock_pool)
    mocker.patch.object(webhooks_api, "handle_event", side_effect=RuntimeError("Stripe transient outage"))

    payload = json.dumps({"id": "evt_err_1", "type": "charge.dispute.created", "data": {"object": {}}}).encode()
    with pytest.raises(RuntimeError):
        webhooks_api.process_event({"id": "evt_err_1", "type": "charge.dispute.created"}, payload)

    err_sql, err_params = err_conn.execute.call_args[0]
    assert "status='failed'" in err_sql.lower() or "values (%s, %s, %s, 'failed', %s)" in err_sql.lower()
    assert err_params[0] == "evt_err_1"
    assert "Stripe transient outage" in err_params[3]


# ---------- Task 4 & 5: RBAC & Atomic Takeover ----------

def test_settings_get_requires_admin_role(mocker):
    viewer_tok = create_access_token({"id": 9, "email": "viewer@cloudnotes.com", "role": "viewer"})
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.return_value = {
        "id": 9, "auth_user_id": "u", "email": "viewer@cloudnotes.com", "name": "Viewer", "role": "viewer", "availability": "away"
    }
    mock_pool = MagicMock()
    mock_pool.connection.return_value.__enter__.return_value = mock_conn
    mocker.patch("app.core.security.pool", mock_pool)

    res = client.get("/api/settings", headers={"Authorization": f"Bearer {viewer_tok}"})
    assert res.status_code == 403


def test_ticket_takeover_uses_atomic_update_and_rejects_race_with_409(mocker):
    agent_tok = create_access_token({"id": 4, "email": "sonu@cloudnotes.com", "role": "agent"})
    sec_conn = MagicMock()
    sec_conn.execute.return_value.fetchone.return_value = {
        "id": 4, "auth_user_id": "u4", "email": "sonu@cloudnotes.com", "name": "Sonu", "role": "agent", "availability": "available"
    }
    sec_pool = MagicMock()
    sec_pool.connection.return_value.__enter__.return_value = sec_conn
    mocker.patch("app.core.security.pool", sec_pool)

    t_conn = MagicMock()
    # 1: select ticket -> assigned_agent_id is None
    # 2: atomic update returns None (another agent grabbed it concurrently)
    t_conn.execute.return_value.fetchone.side_effect = [
        {"id": 55, "status": "needs_human", "assigned_agent_id": None},
        None,
    ]
    t_pool = MagicMock()
    t_pool.connection.return_value.__enter__.return_value = t_conn
    mocker.patch("app.api.tickets.pool", t_pool)

    res = client.post("/api/tickets/55/takeover", headers={"Authorization": f"Bearer {agent_tok}"})
    assert res.status_code == 409
