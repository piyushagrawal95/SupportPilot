import sys
import pathlib
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.main import app
from app.api import auth_helpers, tickets as tickets_api
from app.core.security import create_access_token, create_scoped_token, get_current_staff
from app.domain.facts import ChargeFacts
from app.services import llm, orchestrator, scheduler, understand as understand_svc
from app.services.planner import Route


client = TestClient(app)


@pytest.mark.parametrize(
    "msg",
    [
        "Please cancel my subscription at period end, not today",
        "I want to cancel after this period, not immediately",
        "Don't cancel right now, end at the billing cycle",
        "Mera refund abhi tak nahi mila",
        "Subscription abhi nahi cancel karna, end of month pr krna",
    ],
)
def test_immediate_cancel_regex_ignores_negations_and_abhi_tak(msg):
    assert understand_svc.detect_immediate_cancel(msg) is False


def test_period_end_cancel_regex_matches_after_this_period():
    assert understand_svc.detect_period_end_cancel("Please cancel after this period") is True
    assert understand_svc.detect_immediate_cancel("Cancel immediately right now") is True


def test_understand_overrides_llm_immediate_when_customer_explicitly_negated(mocker):
    mocker.patch.object(
        understand_svc,
        "chat_completion",
        return_value='{"intents": ["cancel_subscription"], "wants_immediate_cancel": true}',
    )
    u = understand_svc.understand([], "Cancel after this period, not today")
    assert u.wants_immediate_cancel is False


def test_conflicting_cancellation_timing_asks_customer_without_touching_stripe(mocker):
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.side_effect = [
        {"stripe_customer_id": "cus_conflict_1"},
        {
            "ai_enabled": True,
            "watching_mode": False,
            "auto_refund_limit_cents": 5000,
            "daily_cap_cents": 50000,
            "auto_refunds_paused": False,
            "auto_mode": {"cancellation": True, "refund": True, "duplicate_charge": True, "failed_payment": True},
        },
        {"total": 0},
        None,
    ]
    mock_pool = MagicMock()
    mock_pool.connection.return_value.__enter__.return_value = mock_conn
    mocker.patch("app.services.orchestrator.pool", mock_pool)
    now = datetime.now(timezone.utc)
    mocker.patch(
        "app.services.orchestrator.fetch_charge_facts",
        return_value=[ChargeFacts("ch_1", 2000, 0, now - timedelta(days=2), now - timedelta(days=2), now + timedelta(days=28))],
    )
    cancel_mock = mocker.patch("app.services.actions.execute_cancellation")
    captured = []
    mocker.patch(
        "app.services.orchestrator._end",
        side_effect=lambda tid, text, status, **kw: captured.append({"text": text, "status": status}) or captured[-1],
    )

    r = Route("handle", intent="cancel_subscription", use_case="cancellation")
    u = understand_svc.Understanding(intents=["cancel_subscription"], wants_immediate_cancel=True)
    list(orchestrator._handle_refund(901, "user-uuid-1", r, u, customer_reason="cancel after this period"))

    assert cancel_mock.call_count == 0
    assert captured[-1]["status"] == "waiting_for_customer"


def test_client_ip_ignores_spoofed_xff_and_uses_rightmost_untrusted_hop(mocker):
    req_direct = MagicMock()
    req_direct.client = MagicMock(host="198.51.100.10")
    req_direct.headers = {"x-forwarded-for": "1.2.3.4"}
    assert auth_helpers._client_ip(req_direct) == "198.51.100.10"

    req_proxied = MagicMock()
    req_proxied.client = MagicMock(host="127.0.0.1")
    req_proxied.headers = {"x-forwarded-for": "9.9.9.9, 203.0.113.45, 127.0.0.1"}
    assert auth_helpers._client_ip(req_proxied) == "203.0.113.45"


def test_login_rate_limit_blocks_by_normalized_email_across_rotating_ips(mocker):
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.return_value = {
        "key_cnt": 1,
        "ip_cnt": 1,
        "email_cnt": auth_helpers._MAX_LOGIN_EMAIL_ATTEMPTS,
    }
    mock_pool = MagicMock()
    mock_pool.connection.return_value.__enter__.return_value = mock_conn
    mocker.patch("app.api.auth.pool", mock_pool)

    with pytest.raises(HTTPException) as exc:
        auth_helpers._check_login_rate_limit("admin@cloudnotes.com:10.0.0.99", "10.0.0.99", email="Admin@CloudNotes.com")
    assert exc.value.status_code == 429


def test_register_admin_and_refresh_reject_inactive_or_revoked_staff(mocker):
    tok = create_access_token({"id": 1, "email": "admin@cloudnotes.com", "role": "admin", "sv": 1})
    step_tok = create_scoped_token(
        {"id": 1, "email": "admin@cloudnotes.com"},
        purpose="step_up",
        expires_delta=timedelta(minutes=5),
    )

    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.side_effect = [
        {"cnt": 1},
        {"cnt": 1},
        {"id": 1, "role": "admin", "is_active": False, "session_version": 1},
    ]
    mock_pool = MagicMock()
    mock_pool.connection.return_value.__enter__.return_value = mock_conn
    mocker.patch("app.api.auth.pool", mock_pool)

    res_scoped = client.post(
        "/api/auth/register-admin",
        json={"name": "New Admin", "email": "newadmin@cloudnotes.com", "password": "StrongPass!123"},
        headers={"Authorization": f"Bearer {step_tok}"},
    )
    assert res_scoped.status_code == 401

    res_inactive = client.post(
        "/api/auth/register-admin",
        json={"name": "New Admin", "email": "newadmin@cloudnotes.com", "password": "StrongPass!123"},
        headers={"Authorization": f"Bearer {tok}"},
    )
    assert res_inactive.status_code == 401

    # Refresh token for inactive staff must also be rejected
    refresh_conn = MagicMock()
    refresh_conn.execute.return_value.fetchone.return_value = {
        "id": 99,
        "staff_user_id": 1,
        "expires_at": datetime.now(timezone.utc) + timedelta(days=1),
        "revoked_at": None,
        "auth_user_id": "u-1",
        "email": "admin@cloudnotes.com",
        "name": "Admin",
        "role": "admin",
        "availability": "available",
        "session_version": 1,
        "is_active": False,
    }
    mock_pool.connection.return_value.__enter__.return_value = refresh_conn
    res_refresh = client.post("/api/auth/refresh", json={"refresh_token": "raw-refresh-tok"})
    assert res_refresh.status_code == 401


def test_get_current_staff_rejects_missing_sv_when_session_version_bumped(mocker):
    no_sv_tok = create_access_token({"id": 5, "email": "staff@cloudnotes.com", "role": "admin"})
    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = {
        "id": 5,
        "auth_user_id": "u-5",
        "email": "staff@cloudnotes.com",
        "name": "Staff",
        "role": "admin",
        "availability": "available",
        "session_version": 2,
        "is_active": True,
    }
    pool_mock = MagicMock()
    pool_mock.connection.return_value.__enter__.return_value = conn
    mocker.patch("app.core.security.pool", pool_mock)

    with pytest.raises(HTTPException) as exc:
        get_current_staff(f"Bearer {no_sv_tok}")
    assert exc.value.status_code == 401


def test_llm_base_url_blocks_ssrf_and_arbitrary_destinations(mocker):
    admin_tok = create_access_token({"id": 1, "email": "admin@cloudnotes.com", "role": "admin", "sv": 1})
    sec_conn = MagicMock()
    sec_conn.execute.return_value.fetchone.return_value = {
        "id": 1, "auth_user_id": "u-1", "email": "admin@cloudnotes.com",
        "name": "Admin", "role": "admin", "availability": "available", "session_version": 1, "is_active": True,
    }
    sec_pool = MagicMock()
    sec_pool.connection.return_value.__enter__.return_value = sec_conn
    mocker.patch("app.core.security.pool", sec_pool)

    for bad_url in (
        "http://api.openai.com/v1",
        "https://127.0.0.1:8080/v1",
        "https://169.254.169.254/latest/meta-data",
        "https://evil-exfil.example.com/v1",
    ):
        r = client.put(
            "/api/settings",
            json={"llm_base_url": bad_url},
            headers={"Authorization": f"Bearer {admin_tok}"},
        )
        assert r.status_code == 400

    post_mock = mocker.patch("app.services.llm.httpx.post")
    with pytest.raises(llm.LLMError):
        llm._call_provider(
            {"provider": "openai", "base_url": "https://evil-exfil.example.com/v1", "model": "m", "api_key": "k"},
            {"messages": []},
        )
    assert post_mock.call_count == 0


def test_tickets_search_escapes_like_and_internal_reply_does_not_spoof_agent_1(mocker):
    t_conn = MagicMock()
    t_conn.execute.return_value.fetchall.return_value = []
    t_pool = MagicMock()
    t_pool.connection.return_value.__enter__.return_value = t_conn
    mocker.patch.object(tickets_api, "pool", t_pool)
    mocker.patch("app.core.security.settings.internal_api_key", "test-internal-key")

    r = client.get("/api/tickets?q=50%25_off", headers={"X-Internal-Key": "test-internal-key"})
    assert r.status_code == 200
    sql, params = t_conn.execute.call_args.args
    assert r"escape '\'" in sql.lower()
    assert params[0] == r"%50\%\_off%"

    t_conn.execute.reset_mock()
    t_conn.execute.return_value.fetchone.side_effect = [
        {"id": 12, "status": "open", "customer_id": None, "assigned_agent_id": None},
        {"id": 500},
    ]
    r2 = client.post(
        "/api/tickets/12/reply",
        json={"message": "Automated follow-up"},
        headers={"X-Internal-Key": "test-internal-key"},
    )
    assert r2.status_code == 200
    msg_insert = t_conn.execute.call_args_list[1].args
    assert msg_insert[1] == (12, "Support System", None, "Automated follow-up")


def test_scheduler_skips_when_advisory_lock_held_by_another_instance(mocker):
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.return_value = {"locked": False}
    mock_pool = MagicMock()
    mock_pool.connection.return_value.__enter__.return_value = mock_conn
    send_mock = mocker.patch("app.services.scheduler.emailer.send_once")

    scheduler._perform_sync_checks(mock_pool)
    assert mock_conn.execute.call_count == 1
    assert send_mock.call_count == 0


def test_security_health_masks_raw_stripe_exception_string(mocker):
    admin_tok = create_access_token({"id": 1, "email": "admin@cloudnotes.com", "role": "admin", "sv": 1})
    sec_conn = MagicMock()
    sec_conn.execute.return_value.fetchone.return_value = {
        "id": 1, "auth_user_id": "u-1", "email": "admin@cloudnotes.com",
        "name": "Admin", "role": "admin", "availability": "available", "session_version": 1, "is_active": True,
    }
    sec_pool = MagicMock()
    sec_pool.connection.return_value.__enter__.return_value = sec_conn
    mocker.patch("app.core.security.pool", sec_pool)

    ops_conn = MagicMock()
    ops_conn.execute.return_value.fetchall.return_value = []
    ops_conn.execute.return_value.fetchone.side_effect = [
        {"cnt": 0},
        {"ai_enabled": True, "watching_mode": False, "auto_refunds_paused": False, "auto_refund_limit_cents": 5000, "daily_cap_cents": 50000},
    ]
    ops_pool = MagicMock()
    ops_pool.connection.return_value.__enter__.return_value = ops_conn
    mocker.patch("app.api.security_ops.pool", ops_pool)
    mocker.patch("stripe.Account.retrieve", side_effect=RuntimeError("sk_test_secret_leak_detail"))

    res = client.get("/api/security/health", headers={"Authorization": f"Bearer {admin_tok}"})
    assert res.status_code == 200
    assert res.json()["stripe_ok"] is False
    assert "sk_test_secret_leak_detail" not in res.json()["stripe_error"]
