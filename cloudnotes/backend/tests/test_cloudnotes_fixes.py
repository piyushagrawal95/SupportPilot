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

    with caplog.at_level("WARNING"):
        warned_prod = check_render_cors_config(
            frontend_url="https://cloudnotesai.vercel.app",
            cors_origins="https://cloudnotesai.vercel.app",
            environ={"RENDER": "true"},
        )
    assert warned_prod is False
