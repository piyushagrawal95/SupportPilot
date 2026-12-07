import sys
import pathlib
import time
from unittest.mock import MagicMock
import pytest
import stripe
from fastapi.testclient import TestClient

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.main import app
from app.auth import current_user
from app import billing, chat as cn_chat

app.dependency_overrides[current_user] = lambda: {"id": "11111111-1111-1111-1111-111111111111", "email": "priya@example.com"}
client = TestClient(app)


@pytest.fixture(autouse=True)
def _clear_billing_cache():
    billing.invalidate_billing_cache()
    yield
    billing.invalidate_billing_cache()


def test_billing_status_returns_502_on_stripe_error(mocker):
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.return_value = {"stripe_customer_id": "cus_123"}
    mock_pool = MagicMock()
    mock_pool.connection.return_value.__enter__.return_value = mock_conn
    mocker.patch.object(billing, "pool", mock_pool)
    mocker.patch("stripe.Subscription.list", side_effect=stripe.APIConnectionError("Stripe down"))

    res = client.get("/status")
    assert res.status_code == 502
    assert "Free Tier" not in res.text


def test_billing_status_includes_past_due_subscription(mocker):
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.return_value = {"stripe_customer_id": "cus_123"}
    mock_pool = MagicMock()
    mock_pool.connection.return_value.__enter__.return_value = mock_conn
    mocker.patch.object(billing, "pool", mock_pool)

    sub = MagicMock()
    sub.status = "past_due"
    sub.cancel_at_period_end = False
    sub.current_period_end = 1800000000
    mocker.patch("stripe.Subscription.list", return_value=MagicMock(data=[sub]))

    res = client.get("/status")
    assert res.status_code == 200
    data = res.json()
    assert data["subscribed"] is True
    assert data["past_due"] is True
    assert data["billing_status"] == "past_due"


def test_billing_status_keeps_pro_when_cancel_at_period_end_and_reads_item_period_end(mocker):
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.return_value = {"stripe_customer_id": "cus_123"}
    mock_pool = MagicMock()
    mock_pool.connection.return_value.__enter__.return_value = mock_conn
    mocker.patch.object(billing, "pool", mock_pool)

    sub = MagicMock()
    sub.status = "active"
    sub.cancel_at_period_end = True
    sub.cancel_at = None
    sub.current_period_end = None
    sub.items = {"data": [{"current_period_end": 1798872756}]}
    mocker.patch("stripe.Subscription.list", return_value=MagicMock(data=[sub]))

    res = client.get("/status")
    assert res.status_code == 200
    data = res.json()
    assert data["subscribed"] is True
    assert data["plan"] == "CloudNotes Pro"
    assert data["cancel_at_period_end"] is True
    assert data["current_period_end"] == 1798872756


def test_chat_rate_limiter_prunes_stale_entries(mocker):
    mock_pool = MagicMock()
    mock_pool.connection.side_effect = RuntimeError("No DB")
    mocker.patch.object(cn_chat, "pool", mock_pool)

    cn_chat._chat_history.clear()
    cn_chat._chat_history["stale_user"] = [time.time() - 500]
    cn_chat._last_cleanup_ts = 0.0

    cn_chat._check_rate_limit("active_user")
    assert "stale_user" not in cn_chat._chat_history
    assert "active_user" in cn_chat._chat_history
    cn_chat._chat_history.clear()


def test_cors_preflight_allows_production_cloudnotes_origin():
    res = client.options(
        "/status",
        headers={
            "Origin": "https://cloudnotesai.vercel.app",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization",
        },
    )
    assert res.status_code == 200
    assert res.headers.get("access-control-allow-origin") == "https://cloudnotesai.vercel.app"


def test_render_localhost_cors_warning_logged(caplog):
    from app.main import check_render_cors_config

    with caplog.at_level("WARNING"):
        warned = check_render_cors_config(
            frontend_url="http://localhost:5173",
            cors_origins="http://localhost:5173",
            environ={"RENDER": "true"},
        )
    assert warned is True
    assert "CORS CONFIGURATION WARNING" in caplog.text

    warned_prod = check_render_cors_config(
        frontend_url="https://cloudnotesai.vercel.app",
        cors_origins="https://cloudnotesai.vercel.app",
        environ={"RENDER": "true"},
    )
    assert warned_prod is False


@pytest.mark.anyio
async def test_current_user_verifies_jwt_locally_and_uses_cache(mocker):
    import jwt as pyjwt
    from app import auth as cn_auth

    cn_auth.clear_auth_caches()
    secret = "test-supabase-jwt-secret-32-bytes-long!"
    mocker.patch.object(cn_auth.settings, "supabase_jwt_secret", secret)

    token = pyjwt.encode(
        {"sub": "user-uuid-123", "email": "priya@example.com", "exp": time.time() + 300},
        secret,
        algorithm="HS256",
    )
    http_get = mocker.patch("app.auth.httpx.AsyncClient")

    u1 = await cn_auth.current_user(authorization=f"Bearer {token}")
    u2 = await cn_auth.current_user(authorization=f"Bearer {token}")
    assert u1 == {"id": "user-uuid-123", "email": "priya@example.com"}
    assert u2 == u1
    # Never called /auth/v1/user because local JWT + cache handled it
    assert http_get.call_count == 0

    # Tampered token fails 401 locally without HTTP fallback
    bad_token = pyjwt.encode(
        {"sub": "user-uuid-123", "email": "priya@example.com", "exp": time.time() + 300},
        "wrong-secret-key-not-matching-at-all!",
        algorithm="HS256",
    )
    with pytest.raises(Exception) as exc:
        await cn_auth.current_user(authorization=f"Bearer {bad_token}")
    assert getattr(exc.value, "status_code", None) == 401
    assert http_get.call_count == 0
    cn_auth.clear_auth_caches()


@pytest.mark.anyio
async def test_current_user_falls_back_to_supabase_http_and_caches(mocker):
    import jwt as pyjwt
    from app import auth as cn_auth

    cn_auth.clear_auth_caches()
    mocker.patch.object(cn_auth.settings, "supabase_jwt_secret", "")
    token = pyjwt.encode(
        {"sub": "user-uuid-456", "email": "rahul@example.com", "exp": time.time() + 300},
        "some-secret",
        algorithm="HS256",
    )

    resp = MagicMock(status_code=200)
    resp.json.return_value = {"id": "user-uuid-456", "email": "rahul@example.com"}
    mock_client = MagicMock()
    mock_client.__aenter__ = mocker.AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = mocker.AsyncMock(return_value=False)
    mock_client.get = mocker.AsyncMock(return_value=resp)
    mocker.patch("app.auth.httpx.AsyncClient", return_value=mock_client)

    u1 = await cn_auth.current_user(authorization=f"Bearer {token}")
    u2 = await cn_auth.current_user(authorization=f"Bearer {token}")
    assert u1 == {"id": "user-uuid-456", "email": "rahul@example.com"}
    assert u2 == u1
    # Second request hit short cache -> only 1 HTTP call total
    assert mock_client.get.call_count == 1
    cn_auth.clear_auth_caches()


def test_billing_status_and_summary_cache_avoids_stripe_hammering_and_invalidates(mocker):
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.return_value = {"stripe_customer_id": "cus_cache_1"}
    mock_pool = MagicMock()
    mock_pool.connection.return_value.__enter__.return_value = mock_conn
    mocker.patch.object(billing, "pool", mock_pool)

    sub = MagicMock(status="active", cancel_at_period_end=False, current_period_end=1800000000)
    sub_list = mocker.patch("stripe.Subscription.list", return_value=MagicMock(data=[sub]))
    inv_list = mocker.patch("stripe.Invoice.list", return_value=MagicMock(data=[]))

    # First /status + repeat /status + /billing/summary -> only 1 Subscription.list call!
    assert client.get("/status").status_code == 200
    assert client.get("/status").status_code == 200
    assert client.get("/billing/summary").status_code == 200
    assert sub_list.call_count == 1
    assert inv_list.call_count == 1

    # Repeat /billing/summary hits summary cache -> still 1 call each!
    assert client.get("/billing/summary").status_code == 200
    assert sub_list.call_count == 1
    assert inv_list.call_count == 1

    # ?refresh=true or internal invalidation endpoint busts cache
    mocker.patch.object(billing.settings, "supportpilot_key", "internal-secret-test")
    inv_res = client.post(
        "/billing/cache/invalidate",
        json={"user_id": "11111111-1111-1111-1111-111111111111"},
        headers={"X-Internal-Key": "internal-secret-test"},
    )
    assert inv_res.status_code == 200
    assert client.get("/status").status_code == 200
    assert sub_list.call_count == 2


def test_health_endpoint_does_not_touch_db(mocker):
    from app import main as cn_main

    bad_pool = MagicMock()
    bad_pool.connection.side_effect = AssertionError("/health must not touch DB")
    mocker.patch.object(cn_main, "pool", bad_pool)

    res = client.get("/health")
    assert res.status_code == 200
    assert res.json() == {"ok": True}
    assert bad_pool.connection.call_count == 0
