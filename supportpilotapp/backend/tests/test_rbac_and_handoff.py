"""Tests for live hand-off priority, timeout notifications, concurrency, and RBAC."""
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from app.core.security import create_access_token
from app.main import app
from app.services import orchestrator, scheduler

client = TestClient(app)


def _mock_staff_auth(mocker, *, staff_id: int, role: str, email: str, name: str):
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


def test_handoff_prioritizes_agents_before_admins(mocker):
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchall.return_value = []
    mock_conn.execute.return_value.fetchone.return_value = {"id": 3, "name": "Yash"}
    mock_pool = MagicMock()
    mock_pool.connection.return_value.__enter__.return_value = mock_conn
    mocker.patch("app.services.orchestrator.pool", mock_pool)
    mocker.patch("app.services.orchestrator._end", return_value={"ticket_status": "waiting_for_agent"})

    res = orchestrator._handoff(12, "needs person")
    assert res["ticket_status"] == "waiting_for_agent"
    staff_sql = mock_conn.execute.call_args_list[-1][0][0].lower()
    assert "case when role = 'agent' then 0 else 1 end" in staff_sql


def test_scheduler_timeout_notifies_admins_on_needs_human(mocker):
    import itertools

    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchall.side_effect = itertools.chain(
        [
            [{"id": 88}],                                # timed_out_tickets
            [{"email": "piyush@cloudnotes.com"}],        # _resolve_admin_emails
        ],
        itertools.repeat([]),
    )
    mock_conn.execute.return_value.fetchone.return_value = {"email": "priya@example.com"}
    mock_pool = MagicMock()
    mock_pool.connection.return_value.__enter__.return_value = mock_conn

    send_mock = mocker.patch("app.services.scheduler.emailer.send_once")
    scheduler._perform_sync_checks(mock_pool)

    dedupe_keys = [c.kwargs["dedupe_key"] for c in send_mock.call_args_list]
    assert "customer_email:88:needs_human" in dedupe_keys
    assert "handoff_timeout_staff:88:piyush@cloudnotes.com" in dedupe_keys


def test_live_queue_allows_agent_admin_viewer_and_blocks_approver(mocker):
    live_conn = MagicMock()
    live_conn.execute.return_value.fetchall.return_value = []
    live_pool = MagicMock()
    live_pool.connection.return_value.__enter__.return_value = live_conn
    mocker.patch("app.api.live.pool", live_pool)

    for role in ("agent", "admin", "viewer"):
        headers = _mock_staff_auth(mocker, staff_id=10, role=role, email=f"{role}@cloudnotes.com", name=role.title())
        assert client.get("/api/live/queue", headers=headers).status_code == 200

    approver_headers = _mock_staff_auth(mocker, staff_id=11, role="approver", email="kashish@cloudnotes.com", name="Kashish")
    assert client.get("/api/live/queue", headers=approver_headers).status_code == 403


def test_concurrent_live_accept_allows_only_one_agent_200_and_one_409(mocker):
    lock = threading.Lock()
    state = {"assigned_agent_id": None, "name": None}

    class FakeConn:
        def execute(self, sql, params=()):
            low = sql.lower()
            cur = MagicMock()
            if "update tickets" in low and "assigned_agent_id is null" in low:
                with lock:
                    if state["assigned_agent_id"] is None:
                        state["assigned_agent_id"] = params[0]
                        state["name"] = "Yash" if params[0] == 3 else "Sonu"
                        cur.fetchone.return_value = {"id": params[1], "assigned_agent_id": params[0]}
                    else:
                        cur.fetchone.return_value = None
            elif "from tickets t" in low and "left join staff_users su" in low:
                cur.fetchone.return_value = dict(state)
            else:
                cur.fetchone.return_value = {"id": 1}
            return cur

    fake_pool = MagicMock()
    fake_pool.connection.return_value.__enter__.return_value = FakeConn()
    mocker.patch("app.api.live.pool", fake_pool)

    # Security pool resolves staff identity by staff_id from JWT payload
    sec_conn_by_id = {
        3: {"id": 3, "auth_user_id": "u3", "email": "yash@cloudnotes.com", "name": "Yash", "role": "agent", "availability": "available", "session_version": 1, "is_active": True},
        4: {"id": 4, "auth_user_id": "u4", "email": "sonu@cloudnotes.com", "name": "Sonu", "role": "agent", "availability": "available", "session_version": 1, "is_active": True},
    }

    class SecConn:
        def execute(self, sql, params=()):
            cur = MagicMock()
            cur.fetchone.return_value = sec_conn_by_id[params[0]]
            return cur

    sec_pool = MagicMock()
    sec_pool.connection.return_value.__enter__.return_value = SecConn()
    mocker.patch("app.core.security.pool", sec_pool)

    tok_a = create_access_token({"id": 3, "email": "yash@cloudnotes.com", "role": "agent"})
    tok_b = create_access_token({"id": 4, "email": "sonu@cloudnotes.com", "role": "agent"})
    barrier = threading.Barrier(2)

    def _accept(tok):
        barrier.wait(timeout=3)
        return client.post("/api/live/77/accept", headers={"Authorization": f"Bearer {tok}"}).status_code

    with ThreadPoolExecutor(max_workers=2) as ex:
        codes = sorted(list(ex.map(_accept, [tok_a, tok_b])))

    assert codes == [200, 409]


def test_agent_cannot_approve_and_viewer_cannot_mutate_anything(mocker):
    agent_headers = _mock_staff_auth(mocker, staff_id=3, role="agent", email="yash@cloudnotes.com", name="Yash")
    res_agent = client.post(
        "/api/approvals/1/decide",
        headers=agent_headers,
        json={"decision": "approved", "reason": "trying"},
    )
    assert res_agent.status_code == 403

    viewer_headers = _mock_staff_auth(mocker, staff_id=7, role="viewer", email="auditor@cloudnotes.com", name="Auditor")
    mutations = [
        ("post", "/api/tickets/1/reply", {"message": "hi"}),
        ("post", "/api/tickets/1/takeover", None),
        ("post", "/api/tickets/1/status", {"status": "closed"}),
        ("post", "/api/tickets/1/flag-wrong", {"reason": "bad"}),
        ("post", "/api/live/1/accept", None),
        ("post", "/api/live/1/send", {"message": "hi"}),
        ("post", "/api/live/1/release", None),
        ("post", "/api/approvals/1/decide", {"decision": "approved", "reason": "ok"}),
        ("put", "/api/settings", {"watching_mode": True}),
        ("post", "/api/settings/team", {"name": "X", "email": "x@cloudnotes.com", "role": "agent", "password": "Password@1"}),
        ("delete", "/api/users/staff/3", None),
        ("delete", "/api/users/customers/3", None),
        ("delete", "/api/settings/team/3", None),
    ]
    for method, url, payload in mutations:
        fn = getattr(client, method)
        r = fn(url, headers=viewer_headers, json=payload) if payload is not None else fn(url, headers=viewer_headers)
        assert r.status_code == 403, f"Viewer mutation {method.upper()} {url} returned {r.status_code} instead of 403"


def test_approval_link_bound_to_non_approver_is_rejected(mocker):
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.side_effect = [
        {
            "id": 15,
            "approver_email": "yash@cloudnotes.com",
            "evidence": {"approver_emails": ["yash@cloudnotes.com"]},
            "expires_at": datetime.now(timezone.utc) + timedelta(hours=12),
            "status": "pending",
        },
        {"id": 3, "name": "Yash", "role": "agent", "email": "yash@cloudnotes.com"},
        {"id": 3, "name": "Yash", "role": "agent", "email": "yash@cloudnotes.com"},
    ]
    mock_pool = MagicMock()
    mock_pool.connection.return_value.__enter__.return_value = mock_conn
    mocker.patch("app.api.approvals.pool", mock_pool)

    res = client.post(
        "/api/approvals/token/agent_bound_token/decide",
        json={"decision": "approved", "reason": "approve"},
    )
    assert res.status_code == 403
