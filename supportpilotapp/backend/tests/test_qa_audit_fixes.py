"""Regression tests for bugs uncovered during the end-to-end QA & Security audit."""
from fastapi.testclient import TestClient

from app.main import app
from app.services import live_test_runner, understand as u


def test_understand_ignores_time_words_without_cancel_intent(mocker):
    mocker.patch.object(
        u,
        "chat_completion",
        return_value='{"intents": ["chitchat"], "wants_immediate_cancel": false}',
    )
    res_offtopic = u.understand([], "What is the weather in Mumbai today?")
    assert res_offtopic.intents == ["chitchat"]
    assert res_offtopic.wants_immediate_cancel is False


def test_understand_ignores_abhi_when_intent_is_duplicate_charge(mocker):
    mocker.patch.object(
        u,
        "chat_completion",
        return_value='{"intents": ["duplicate_charge"], "wants_immediate_cancel": false}',
    )
    res = u.understand([], "Double charge ho gaya mera, abhi refund chahiye")
    assert res.intents == ["duplicate_charge"]
    assert res.wants_immediate_cancel is False


def test_understand_keeps_immediate_cancel_when_cancel_intent_present(mocker):
    mocker.patch.object(
        u,
        "chat_completion",
        return_value='{"intents": ["cancel_subscription"], "wants_immediate_cancel": false}',
    )
    res = u.understand([], "Please cancel today")
    assert res.intents == ["cancel_subscription"]
    assert res.wants_immediate_cancel is True


def test_security_headers_present_on_api_responses():
    client = TestClient(app)
    res = client.get("/health")
    assert res.status_code == 200
    assert res.headers.get("x-content-type-options") == "nosniff"
    assert res.headers.get("x-frame-options") == "DENY"
    assert res.headers.get("referrer-policy") == "strict-origin-when-cross-origin"


def test_live_test_runner_new_scopes_exist():
    for scope in ("ai_behaviour", "security", "integration"):
        selected = live_test_runner.select_tests_for_scope(scope)
        assert len(selected) >= 3, f"Expected tests for scope={scope}"


def test_live_runner_url_keys_match_helpers():
    urls = live_test_runner._live_urls()
    assert "supportpilot_backend" in urls
    assert "cloudnotes_backend" in urls
    assert "supportpilot_frontend" in urls
    assert "cloudnotes_frontend" in urls
