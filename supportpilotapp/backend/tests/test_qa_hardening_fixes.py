"""
Comprehensive regression tests for QA Audit Bug Fixes (QA-005 through QA-016).
"""
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.core.security import create_access_token
from app.domain.decisions import Outcome
from app.domain.facts import ChargeFacts, CustomerHistory, Limits
from app.domain.policy import decide_refund_request

client = TestClient(app)
NOW = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)


def _admin_headers(mocker):
    token = create_access_token({"id": 8, "email": "piyush@cloudnotes.com", "role": "admin"})
    sec_conn = MagicMock()
    sec_conn.execute.return_value.fetchone.return_value = {
        "id": 8, "auth_user_id": "u", "email": "piyush@cloudnotes.com",
        "name": "Piyush", "role": "admin", "availability": "away",
        "session_version": 1, "is_active": True,
    }
    sec_pool = MagicMock()
    sec_pool.connection.return_value.__enter__.return_value = sec_conn
    mocker.patch("app.core.security.pool", sec_pool)
    return {"Authorization": f"Bearer {token}"}


# ----------------- QA-005: Daily Cap Ceilings & Boundaries -----------------

def test_qa005_settings_rejects_cap_above_500_and_limit_above_50(mocker):
    headers = _admin_headers(mocker)
    r_cap = client.put("/api/settings", headers=headers, json={"daily_cap_cents": 10000000})
    assert r_cap.status_code == 400
    assert "500" in r_cap.json()["detail"]

    r_lim = client.put("/api/settings", headers=headers, json={"auto_refund_limit_cents": 6000})
    assert r_lim.status_code == 400
    assert "50" in r_lim.json()["detail"]


def test_qa005_non_admin_cannot_update_daily_cap(mocker):
    agent_token = create_access_token({"id": 3, "email": "yash@cloudnotes.com", "role": "agent"})
    sec_conn = MagicMock()
    sec_conn.execute.return_value.fetchone.return_value = {
        "id": 3, "auth_user_id": "u", "email": "yash@cloudnotes.com",
        "name": "Yash", "role": "agent", "availability": "away",
        "session_version": 1, "is_active": True,
    }
    sec_pool = MagicMock()
    sec_pool.connection.return_value.__enter__.return_value = sec_conn
    mocker.patch("app.core.security.pool", sec_pool)

    res = client.put("/api/settings", headers={"Authorization": f"Bearer {agent_token}"}, json={"daily_cap_cents": 50000})
    assert res.status_code == 403


def test_qa005_daily_cap_boundaries_499_99_and_500_00():
    charge_20 = ChargeFacts("ch_20", 2000, 0, NOW - timedelta(days=1))
    charge_1c = ChargeFacts("ch_1c", 1, 0, NOW - timedelta(days=1))
    hist = CustomerHistory(auto_refund_in_last_30_days=False)

    # At $499.99 (49999 cents), a 1 cent refund hits exact $500.00 -> ALLOW
    lim_499_99 = Limits(5000, 50000, 49999, ai_enabled=True, watching_mode=False, auto_mode_for_case=True)
    d_exact = decide_refund_request(charge_1c, hist, lim_499_99, NOW)
    assert d_exact.outcome == Outcome.ALLOW

    # At $499.99, a $20 refund pushes total to $519.99 > $500 -> NEEDS_APPROVAL (DAILY_CAP)
    d_over = decide_refund_request(charge_20, hist, lim_499_99, NOW)
    assert (d_over.outcome, d_over.rule) == (Outcome.NEEDS_APPROVAL, "DAILY_CAP")

    # At exactly $500.00 (50000 cents), even 1 cent pushes > $500 -> NEEDS_APPROVAL (DAILY_CAP)
    lim_500 = Limits(5000, 50000, 50000, ai_enabled=True, watching_mode=False, auto_mode_for_case=True)
    d_after = decide_refund_request(charge_1c, hist, lim_500, NOW)
    assert (d_after.outcome, d_after.rule) == (Outcome.NEEDS_APPROVAL, "DAILY_CAP")


# ----------------- QA-006: Stranded Waiting-for-Approval Reconciliation -----------------

def test_qa006_reconcile_stranded_tickets_escalates_missing_approval_safely():
    from app.services.scheduler import reconcile_stranded_approvals

    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchall.return_value = [
        {"id": 194, "customer_id": 5, "handoff_reason": None, "customer_email": "cust@example.com"},
        {"id": 175, "customer_id": 6, "handoff_reason": None, "customer_email": None},
    ]
    # Ticket 194: no done action, no approval row -> needs_human
    # Ticket 175: no done action, expired approval -> needs_human
    mock_conn.execute.return_value.fetchone.side_effect = [
        None, None,
        None, {"id": 12, "status": "expired", "decision_reason": None},
    ]
    email_jobs = []
    out = reconcile_stranded_approvals(mock_conn, email_jobs=email_jobs, min_age_seconds=0)
    assert len(out) == 2
    assert out[0]["ticket_id"] == 194 and out[0]["new_status"] == "needs_human"
    assert out[1]["ticket_id"] == 175 and out[1]["new_status"] == "needs_human"
    assert len(email_jobs) == 1
    assert email_jobs[0]["ticket_id"] == 194


def test_qa006_reconcile_endpoint_requires_admin(mocker):
    agent_token = create_access_token({"id": 3, "email": "yash@cloudnotes.com", "role": "agent"})
    sec_conn = MagicMock()
    sec_conn.execute.return_value.fetchone.return_value = {
        "id": 3, "auth_user_id": "u", "email": "yash@cloudnotes.com",
        "name": "Yash", "role": "agent", "availability": "away",
        "session_version": 1, "is_active": True,
    }
    sec_pool = MagicMock()
    sec_pool.connection.return_value.__enter__.return_value = sec_conn
    mocker.patch("app.core.security.pool", sec_pool)

    res = client.post("/api/approvals/reconcile", headers={"Authorization": f"Bearer {agent_token}"})
    assert res.status_code == 403


# ----------------- QA-015: LLM 429 Retry, Fallback, and Safe Escalation -----------------

def test_qa015_llm_429_retries_then_succeeds(mocker):
    from app.services import llm
    llm.invalidate_config_cache()
    mocker.patch("app.services.llm.resolve_llm_config", return_value={
        "provider": "groq", "base_url": "https://api.groq.com/openai/v1",
        "model": "openai/gpt-oss-120b", "api_key": "fake-key",
    })
    mocker.patch("app.services.llm._fallback_configs", return_value=[])
    mocker.patch("app.services.llm.time.sleep")

    r_429 = MagicMock(status_code=429, headers={"retry-after": "0.1"}, text="rate limit")
    r_200 = MagicMock(status_code=200)
    r_200.json.return_value = {"choices": [{"message": {"content": '{"intents": ["refund_request"]}'}}]}
    post_mock = mocker.patch("app.services.llm.httpx.post", side_effect=[r_429, r_429, r_200])

    out = llm.chat_completion([{"role": "user", "content": "refund"}], json_mode=True)
    assert "refund_request" in out
    assert post_mock.call_count == 3


def test_qa015_llm_fails_over_to_fallback_provider(mocker):
    from app.services import llm
    mocker.patch("app.services.llm.resolve_llm_config", return_value={
        "provider": "groq", "base_url": "https://api.groq.com/openai/v1",
        "model": "openai/gpt-oss-120b", "api_key": "fake-groq",
    })
    mocker.patch("app.services.llm._fallback_configs", return_value=[{
        "provider": "openai", "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini", "api_key": "fake-openai",
    }])
    mocker.patch("app.services.llm.time.sleep")

    r_503 = MagicMock(status_code=503, headers={}, text="unavailable")
    r_200 = MagicMock(status_code=200)
    r_200.json.return_value = {"choices": [{"message": {"content": '{"intents": ["refund_request"]}'}}]}
    # 4 attempts on primary (initial + 3 retries), then 1 success on fallback
    post_mock = mocker.patch("app.services.llm.httpx.post", side_effect=[r_503, r_503, r_503, r_503, r_200])

    out = llm.chat_completion([{"role": "user", "content": "refund"}], json_mode=True)
    assert "refund_request" in out
    assert post_mock.call_count == 5
    assert "openai.com" in post_mock.call_args_list[-1].args[0]


def test_qa015_all_providers_fail_returns_llm_unavailable(mocker):
    from app.services import understand
    mocker.patch("app.services.understand.chat_completion", side_effect=understand.LLMError("all down"))
    u = understand.understand([], "I need a refund")
    assert u.llm_unavailable is True
    assert u.intents == ["unclear"]


# ----------------- QA-016: Email Outbox Lease Recovery & Bounded Retries -----------------

def test_qa016_send_once_recovers_stale_sending_and_bounds_retries(mocker):
    from app.services import emailer

    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.return_value = {"id": 55}
    mock_pool = MagicMock()
    mock_pool.connection.return_value.__enter__.return_value = mock_conn
    mocker.patch("app.services.emailer.settings.email_provider", "log")

    res = emailer.send_once(
        mock_pool,
        dedupe_key="ticket:1:resolved_by_ai",
        to_email="c@example.com",
        subject="Test",
        text="Body",
        ticket_id=1,
    )
    assert res == "sent"
    # Verify claim SQL checks stale sending lease AND bounded attempts
    claim_sql = mock_conn.execute.call_args_list[1].args[0]
    assert "status='sending'" in claim_sql
    assert "attempts <" in claim_sql

    # When already sent or attempts exhausted, claim returns None -> already_sent (no duplicate delivery)
    mock_conn.execute.return_value.fetchone.return_value = None
    res_dup = emailer.send_once(
        mock_pool,
        dedupe_key="ticket:1:resolved_by_ai",
        to_email="c@example.com",
        subject="Test",
        text="Body",
        ticket_id=1,
    )
    assert res_dup == "already_sent"


def test_qa016_recover_stale_emails_retries_and_handles_network_failure(mocker):
    from app.services import emailer

    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchall.return_value = [{
        "id": 99,
        "dedupe_key": "ticket:9:needs_human",
        "ticket_id": 9,
        "to_email": "c@example.com",
        "subject": "Update",
        "body": "Body",
    }]
    mock_pool = MagicMock()
    mock_pool.connection.return_value.__enter__.return_value = mock_conn
    mocker.patch("app.services.emailer.settings.email_provider", "maileroo")
    mocker.patch("app.services.emailer.settings.maileroo_api_key", "key")
    mocker.patch("app.services.emailer.settings.email_from", "support@cloudnotes.com")
    mocker.patch.dict("app.services.emailer.PROVIDERS", {"maileroo": MagicMock(side_effect=emailer.EmailError("Could not reach Maileroo"))})

    count = emailer.recover_stale_emails(mock_pool)
    assert count == 1
    # Verify failed status + error + email_failed event logged without raising
    all_sql = " ".join(c.args[0] for c in mock_conn.execute.call_args_list)
    assert "status='failed'" in all_sql
    assert "email_failed" in all_sql


# ----------------- QA-008: Overview Range & Complete Status Counts -----------------

def test_qa008_overview_range_and_all_7_status_counts(mocker):
    headers = _admin_headers(mocker)
    ov_conn = MagicMock()
    ov_conn.execute.return_value.fetchone.side_effect = [
        {"count": 3},   # tickets_today
        {"count": 12},  # tickets_in_range
        {"count": 2},   # resolved_by_ai_today
        {"count": 8},   # resolved_by_ai_in_range
        {"total": 1500},  # refunded_today_cents
        {"total": 4500},  # refunded_in_range_cents
        {
            "ai_enabled": True,
            "watching_mode": False,
            "auto_refunds_paused": False,
            "auto_refund_limit_cents": 5000,
            "daily_cap_cents": 50000,
        },
    ]
    ov_conn.execute.return_value.fetchall.side_effect = [
        [
            {"status": "resolved_by_ai", "count": 10},
            {"status": "waiting_for_approval", "count": 2},
            {"status": "waiting_for_agent", "count": 1},
            {"status": "needs_human", "count": 3},
            {"status": "waiting_for_customer", "count": 4},
            {"status": "open", "count": 5},
            {"status": "closed", "count": 6},
        ],
        [],  # recent_tickets
        [],  # available_agents
    ]
    ov_pool = MagicMock()
    ov_pool.connection.return_value.__enter__.return_value = ov_conn
    mocker.patch("app.api.overview.pool", ov_pool)

    res = client.get("/api/overview?range=7d", headers=headers)
    assert res.status_code == 200
    data = res.json()
    assert data["range"] == "7d"
    assert data["tickets_in_range"] == 12
    assert data["resolved_by_ai_in_range"] == 8
    assert data["refunded_in_range_dollars"] == 45.0
    total_sum = (
        data["resolved_by_ai_total"]
        + data["waiting_for_approval"]
        + data["waiting_for_agent"]
        + data["needs_human"]
        + data["waiting_for_customer"]
        + data["open_raw"]
        + data["closed_tickets"]
    )
    assert total_sum == data["total_tickets"] == 31


# ----------------- QA-009: Settings LLM Config & AI Performance Range -----------------

def test_qa009_settings_returns_masked_llm_and_performance_supports_range(mocker):
    headers = _admin_headers(mocker)
    set_conn = MagicMock()
    set_conn.execute.return_value.fetchone.return_value = {
        "id": 1,
        "ai_enabled": True,
        "watching_mode": False,
        "auto_refunds_paused": False,
        "auto_refund_limit_cents": 5000,
        "daily_cap_cents": 50000,
        "approver_emails": "piyush@cloudnotes.com",
    }
    set_conn.execute.return_value.fetchall.return_value = []
    set_pool = MagicMock()
    set_pool.connection.return_value.__enter__.return_value = set_conn
    mocker.patch("app.api.settings.pool", set_pool)
    mocker.patch("app.api.settings.stripe.Account.retrieve", return_value={"id": "acct_test"})

    res = client.get("/api/settings", headers=headers)
    assert res.status_code == 200
    body = res.json()
    assert "llm" in body
    assert "api_key" not in body["llm"]
    assert body["llm"]["provider"] in body["llm"]["available_providers"]

    perf_conn = MagicMock()
    perf_conn.execute.return_value.fetchone.side_effect = [
        {"count": 4, "total_cents": 8000},
        {"count": 2, "total_cents": 3000},
        {"count": 1},
        {"count": 1},
        {"total": 5, "agreed": 4, "disagreed": 1},
        {"avg_seconds": 42},
    ]
    perf_conn.execute.return_value.fetchall.side_effect = [[], [], []]
    perf_pool = MagicMock()
    perf_pool.connection.return_value.__enter__.return_value = perf_conn
    mocker.patch("app.api.performance.pool", perf_pool)

    perf_res = client.get("/api/performance?range=7d", headers=headers)
    assert perf_res.status_code == 200
    perf = perf_res.json()
    assert perf["watching_mode"]["total_suggestions"] == 5
    assert perf["watching_mode"]["agreement_rate_pct"] == 80.0


# ----------------- QA-010: OperationalError 503 JSON + CORS -----------------

def test_qa010_operational_error_returns_503_with_cors_header(mocker):
    from psycopg import OperationalError

    headers = _admin_headers(mocker)
    ov_pool = MagicMock()
    ov_pool.connection.return_value.__enter__.side_effect = OperationalError("SSL connection closed unexpectedly")
    mocker.patch("app.api.overview.pool", ov_pool)

    no_raise_client = TestClient(app, raise_server_exceptions=False)
    res = no_raise_client.get(
        "/api/overview",
        headers={**headers, "Origin": "https://supportpilotai.vercel.app"},
    )
    assert res.status_code == 503
    assert "Database temporarily unavailable" in res.json()["detail"]
    assert res.headers.get("access-control-allow-origin") == "https://supportpilotai.vercel.app"


# ----------------- QA-013: Role Upgrade Duplicate & Authorization -----------------

def test_qa013_duplicate_role_request_and_unauthorized_decide_blocked(mocker):
    agent_token = create_access_token({"id": 3, "email": "yash@cloudnotes.com", "role": "agent"})
    sec_conn = MagicMock()
    sec_conn.execute.return_value.fetchone.return_value = {
        "id": 3, "auth_user_id": "u", "email": "yash@cloudnotes.com",
        "name": "Yash", "role": "agent", "availability": "away",
        "session_version": 1, "is_active": True,
    }
    sec_pool = MagicMock()
    sec_pool.connection.return_value.__enter__.return_value = sec_conn
    mocker.patch("app.core.security.pool", sec_pool)

    auth_conn = MagicMock()
    auth_conn.execute.return_value.fetchone.return_value = {"id": 99}  # already pending
    auth_pool = MagicMock()
    auth_pool.connection.return_value.__enter__.return_value = auth_conn
    mocker.patch("app.api.auth.pool", auth_pool)

    dup = client.post(
        "/api/auth/role-request",
        headers={"Authorization": f"Bearer {agent_token}"},
        json={"requested_role": "admin", "reason": "Need access"},
    )
    assert dup.status_code == 400
    assert "already have a pending" in dup.json()["detail"].lower()

    dec = client.post(
        "/api/users/role-requests/99/decide",
        headers={"Authorization": f"Bearer {agent_token}"},
        json={"decision": "approved"},
    )
    assert dec.status_code == 403


def test_delete_staff_and_team_detaches_fk_references_and_audits(mocker):
    headers = _admin_headers(mocker)
    del_conn = MagicMock()
    del_conn.execute.return_value.fetchone.return_value = {"id": 12, "email": "old.agent@cloudnotes.com", "role": "agent"}
    del_pool = MagicMock()
    del_pool.connection.return_value.__enter__.return_value = del_conn
    mocker.patch("app.api.users.pool", del_pool)
    mocker.patch("app.api.settings.pool", del_pool)
    audit_mock = mocker.patch("app.api.users.audit.record_audit")

    r1 = client.delete("/api/users/staff/12", headers=headers)
    assert r1.status_code == 200
    assert r1.json() == {"ok": True, "deleted": {"id": 12, "email": "old.agent@cloudnotes.com"}}

    r2 = client.delete("/api/settings/team/12", headers=headers)
    assert r2.status_code == 200
    assert r2.json()["ok"] is True

    all_sql = " ".join(c.args[0].lower() for c in del_conn.execute.call_args_list)
    assert "assigned_agent_id = null" in all_sql
    assert "update approvals set decided_by = null" in all_sql
    assert "update role_requests set decided_by = null" in all_sql
    assert "update security_alerts set reviewed_by = null" in all_sql
    assert "update staff_invitations set invited_by = null" in all_sql
    assert "update staff_invitations set used_by = null" in all_sql
    assert audit_mock.call_count == 2

    self_del = client.delete("/api/users/staff/8", headers=headers)
    assert self_del.status_code == 400


def test_delete_customer_detaches_tickets_and_audits_and_requires_admin(mocker):
    headers = _admin_headers(mocker)
    cust_row = {
        "id": 44,
        "email": "cust@cloudnotes.com",
        "stripe_customer_id": "cus_test44",
        "cloudnotes_user_id": "11111111-1111-1111-1111-111111111111",
    }
    cust_conn = MagicMock()
    # 1) unconfigured Supabase -> warns and removes local DB row
    cust_conn.execute.return_value.fetchone.side_effect = [
        cust_row,            # select customer
        {"reg": "notes"},    # to_regclass('public.notes')
        {"reg": None},       # to_regclass('public.chat_rate_limits')
        cust_row,            # delete from customers returning ...
    ]
    cust_pool = MagicMock()
    cust_pool.connection.return_value.__enter__.return_value = cust_conn
    mocker.patch("app.api.users.pool", cust_pool)
    mocker.patch("app.api.users.app_settings.supabase_url", "")
    mocker.patch("app.api.users.app_settings.supabase_service_role_key", "")
    audit_mock = mocker.patch("app.api.users.audit.record_audit")

    res = client.delete("/api/users/customers/44", headers=headers)
    assert res.status_code == 200
    body = res.json()
    assert body["ok"] is True
    assert body["supabase_auth_deleted"] is False
    assert "SUPABASE_SERVICE_ROLE_KEY" in body["warning"]
    all_sql = " ".join(c.args[0].lower() for c in cust_conn.execute.call_args_list)
    assert "update tickets set customer_id = null" in all_sql
    assert "delete from notes where user_id = %s::uuid" in all_sql
    assert "delete from customers where id = %s" in all_sql
    assert audit_mock.call_args.kwargs["action"] == "customer_deleted"

    # 2) configured Supabase (sb_secret_ sends apikey only; legacy JWT sends Bearer + apikey)
    cust_conn2 = MagicMock()
    cust_conn2.execute.return_value.fetchone.side_effect = [cust_row, {"reg": None}, {"reg": None}, cust_row]
    cust_pool2 = MagicMock()
    cust_pool2.connection.return_value.__enter__.return_value = cust_conn2
    mocker.patch("app.api.users.pool", cust_pool2)
    mocker.patch("app.api.users.app_settings.supabase_url", "https://example.supabase.co/auth/v1/")
    mocker.patch("app.api.users.app_settings.supabase_service_role_key", "sb_secret_test_key")
    del_http = mocker.patch("app.api.users.httpx.delete", return_value=MagicMock(status_code=204))

    res_sb = client.delete("/api/users/customers/44", headers=headers)
    assert res_sb.status_code == 200
    assert res_sb.json()["supabase_auth_deleted"] is True
    assert res_sb.json()["warning"] is None
    assert del_http.call_args.args[0] == "https://example.supabase.co/auth/v1/admin/users/11111111-1111-1111-1111-111111111111"
    assert del_http.call_args.kwargs["headers"] == {"apikey": "sb_secret_test_key"}

    # 2b) UUID 404 triggers email lookup fallback & deletes matching email account
    cust_conn2b = MagicMock()
    cust_conn2b.execute.return_value.fetchone.side_effect = [cust_row, {"reg": None}, {"reg": None}, cust_row]
    cust_pool2b = MagicMock()
    cust_pool2b.connection.return_value.__enter__.return_value = cust_conn2b
    mocker.patch("app.api.users.pool", cust_pool2b)
    del_fb = mocker.patch(
        "app.api.users.httpx.delete",
        side_effect=[MagicMock(status_code=404), MagicMock(status_code=204)],
    )
    list_resp = MagicMock(status_code=200)
    list_resp.json.return_value = {"users": [{"id": "22222222-2222-2222-2222-222222222222", "email": "cust@cloudnotes.com"}]}
    get_fb = mocker.patch("app.api.users.httpx.get", return_value=list_resp)

    res_fb = client.delete("/api/users/customers/44", headers=headers)
    assert res_fb.status_code == 200
    assert get_fb.call_count == 1
    assert del_fb.call_args_list[-1].args[0].endswith("/22222222-2222-2222-2222-222222222222")

    # 3) Supabase Auth failure fails closed (502) BEFORE deleting local DB record
    cust_conn3 = MagicMock()
    cust_conn3.execute.return_value.fetchone.return_value = cust_row
    cust_pool3 = MagicMock()
    cust_pool3.connection.return_value.__enter__.return_value = cust_conn3
    mocker.patch("app.api.users.pool", cust_pool3)
    mocker.patch("app.api.users.httpx.delete", return_value=MagicMock(status_code=500))

    res_fail = client.delete("/api/users/customers/44", headers=headers)
    assert res_fail.status_code == 502
    assert not any("delete from customers" in c.args[0].lower() for c in cust_conn3.execute.call_args_list)

    # 4) Missing customer -> 404
    cust_conn3.execute.return_value.fetchone.return_value = None
    missing = client.delete("/api/users/customers/999", headers=headers)
    assert missing.status_code == 404

    agent_token = create_access_token({"id": 3, "email": "yash@cloudnotes.com", "role": "agent"})
    sec_conn = MagicMock()
    sec_conn.execute.return_value.fetchone.return_value = {
        "id": 3, "auth_user_id": "u", "email": "yash@cloudnotes.com",
        "name": "Yash", "role": "agent", "availability": "away",
        "session_version": 1, "is_active": True,
    }
    sec_pool = MagicMock()
    sec_pool.connection.return_value.__enter__.return_value = sec_conn
    mocker.patch("app.core.security.pool", sec_pool)
    forbidden = client.delete("/api/users/customers/44", headers={"Authorization": f"Bearer {agent_token}"})
    assert forbidden.status_code == 403


def test_settings_watching_mode_saves_with_unchanged_auto_mode_and_stale_hash(mocker):
    headers = _admin_headers(mocker)
    settings_conn = MagicMock()
    settings_conn.execute.return_value.fetchone.side_effect = [
        {
            "auto_mode": {"duplicate_charge": True, "refund": True, "cancellation": False, "failed_payment": False},
            "last_tested_prompt_hash": "stale_hash",
            "last_tested_model": "old-model",
            "test_results": {"duplicate_charge": True, "refund": True},
        },
        {
            "id": 1,
            "ai_enabled": True,
            "watching_mode": False,
            "auto_refund_limit_cents": 5000,
            "daily_cap_cents": 50000,
            "auto_refunds_paused": False,
            "approver_emails": [],
            "auto_mode": {"duplicate_charge": True, "refund": True, "cancellation": False, "failed_payment": False},
        },
    ]
    settings_pool = MagicMock()
    settings_pool.connection.return_value.__enter__.return_value = settings_conn
    mocker.patch("app.api.settings.pool", settings_pool)
    mocker.patch("app.api.settings.llm.resolve_llm_config", return_value={"model": "openai/gpt-oss-120b"})
    mocker.patch("app.api.settings.audit.record_audit")

    res = client.put(
        "/api/settings",
        headers=headers,
        json={
            "watching_mode": False,
            "auto_mode": {"duplicate_charge": True, "refund": True, "cancellation": False, "failed_payment": False},
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["ok"] is True
    assert body["test_suite_stale"] is True
    assert "re-run the test suite" in body["warning"].lower()
    assert body["settings"]["watching_mode"] is False


def test_settings_blocks_enabling_new_auto_mode_when_hash_stale(mocker):
    headers = _admin_headers(mocker)
    settings_conn = MagicMock()
    settings_conn.execute.return_value.fetchone.return_value = {
        "auto_mode": {"duplicate_charge": True, "refund": True, "cancellation": False, "failed_payment": False},
        "last_tested_prompt_hash": "stale_hash",
        "last_tested_model": "old-model",
        "test_results": {"duplicate_charge": True, "refund": True, "cancellation": True},
    }
    settings_pool = MagicMock()
    settings_pool.connection.return_value.__enter__.return_value = settings_conn
    mocker.patch("app.api.settings.pool", settings_pool)
    mocker.patch("app.api.settings.llm.resolve_llm_config", return_value={"model": "openai/gpt-oss-120b"})

    res = client.put(
        "/api/settings",
        headers=headers,
        json={
            "auto_mode": {"duplicate_charge": True, "refund": True, "cancellation": True, "failed_payment": False},
        },
    )
    assert res.status_code == 400
    assert "Retest suite before enabling" in res.json()["detail"]


def test_watching_mode_agreement_rate_calculation_and_unmeasured_none(mocker):
    headers = _admin_headers(mocker)

    # Case 1: 2 agreed, 1 disagreed -> 66.7%
    perf_conn = MagicMock()
    perf_conn.execute.return_value.fetchone.side_effect = [
        {"count": 3, "total_cents": 6000},
        {"count": 2, "total_cents": 12000},
        {"count": 1},
        {"count": 0},
        {"agreed": 2, "disagreed": 1, "total": 3},
        {"avg_seconds": 12},
    ]
    perf_conn.execute.return_value.fetchall.return_value = []
    perf_pool = MagicMock()
    perf_pool.connection.return_value.__enter__.return_value = perf_conn
    mocker.patch("app.api.performance.pool", perf_pool)

    r1 = client.get("/api/performance", headers=headers)
    assert r1.status_code == 200
    wm1 = r1.json()["watching_mode"]
    assert wm1 == {"total_suggestions": 3, "agreed": 2, "disagreed": 1, "agreement_rate_pct": 66.7}

    # Case 2: 0 suggestions -> agreement_rate_pct is None (not fake 100%)
    perf_conn.execute.return_value.fetchone.side_effect = [
        {"count": 0, "total_cents": 0},
        {"count": 0, "total_cents": 0},
        {"count": 0},
        {"count": 0},
        {"agreed": 0, "disagreed": 0, "total": 0},
        {"avg_seconds": 0},
    ]
    r2 = client.get("/api/performance", headers=headers)
    assert r2.status_code == 200
    assert r2.json()["watching_mode"]["agreement_rate_pct"] is None



