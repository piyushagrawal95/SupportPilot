import sys
import pathlib
import time
from unittest.mock import AsyncMock, MagicMock

import pytest
import stripe
from fastapi import HTTPException
from fastapi.testclient import TestClient

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app import ai as cn_ai
from app import auth as cn_auth
from app import billing as cn_billing
from app import chat as cn_chat
from app import notes as cn_notes
from app.main import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def _reset_overrides_and_caches():
    app.dependency_overrides[cn_auth.current_user] = lambda: {
        "id": "11111111-1111-1111-1111-111111111111",
        "email": "priya@example.com",
    }
    cn_billing.invalidate_billing_cache()
    cn_auth.clear_auth_caches()
    yield
    app.dependency_overrides[cn_auth.current_user] = lambda: {
        "id": "11111111-1111-1111-1111-111111111111",
        "email": "priya@example.com",
    }
    cn_billing.invalidate_billing_cache()
    cn_auth.clear_auth_caches()


@pytest.mark.anyio
async def test_ai_generate_returns_parsed_json_and_handles_fences(mocker):
    mocker.patch.object(cn_ai.settings, "llm_api_key", "gsk_test_key")
    mocker.patch.object(
        cn_ai,
        "call_groq_with_meta",
        new=AsyncMock(
            return_value=(
                '```json\n{"title": "Q4 Roadmap", "body": "# Goals\\n- Ship v2", "tags": ["Roadmap", "Work"]}\n```',
                "stop",
            )
        ),
    )

    out = await cn_ai.generate_note_from_ai("Create a Q4 roadmap", style="notes")
    assert out["title"] == "Q4 Roadmap"
    assert "## Goals" in out["body"]
    assert "- Ship v2" in out["body"]
    assert out["tags"] == ["roadmap", "work"]


@pytest.mark.anyio
async def test_ai_generate_malformed_json_falls_back_safely_without_keyerror(mocker):
    mocker.patch.object(cn_ai.settings, "llm_api_key", "gsk_test_key")
    mocker.patch.object(
        cn_ai,
        "call_groq_with_meta",
        new=AsyncMock(return_value=("Here is your clean note content without JSON wrapper.", "stop")),
    )

    out = await cn_ai.generate_note_from_ai("Meeting recap for CloudNotes launch")
    assert isinstance(out["title"], str) and len(out["title"]) > 0
    assert "Here is your clean note content without JSON wrapper." in out["body"]
    assert isinstance(out["tags"], list)


@pytest.mark.anyio
async def test_ai_generate_and_assist_reject_truncated_length_responses(mocker):
    mocker.patch.object(cn_ai.settings, "llm_api_key", "gsk_test_key")
    mocker.patch.object(
        cn_ai,
        "call_groq_with_meta",
        new=AsyncMock(return_value=('{"title": "Half', "length")),
    )

    with pytest.raises(HTTPException) as gen_exc:
        await cn_ai.generate_note_from_ai("Very long prompt")
    assert gen_exc.value.status_code == 502

    with pytest.raises(HTTPException) as assist_exc:
        await cn_ai.assist_existing_note("Important long note body", action="polish")
    assert assist_exc.value.status_code == 502


@pytest.mark.anyio
async def test_ai_assist_uses_larger_output_budget_and_sanitizes_upstream_error(mocker):
    mocker.patch.object(cn_ai.settings, "llm_api_key", "gsk_test_key")
    mock_resp = MagicMock(status_code=500, text="upstream secret trace gsk_live_secret")
    mock_client = MagicMock()
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=False)
    mock_client.post = AsyncMock(return_value=mock_resp)
    mocker.patch("app.ai.httpx.AsyncClient", return_value=mock_client)

    with pytest.raises(HTTPException) as exc:
        await cn_ai.assist_existing_note("Sample paragraph here.", action="expand")
    assert exc.value.status_code == 502
    assert "gsk_live_secret" not in str(exc.value.detail)
    sent_json = mock_client.post.call_args.kwargs["json"]
    assert sent_json["max_tokens"] >= 4096


def test_is_pro_includes_trialing_and_past_due_and_respects_cache_invalidation(mocker):
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.return_value = {"stripe_customer_id": "cus_trial_1"}
    mock_pool = MagicMock()
    mock_pool.connection.return_value.__enter__.return_value = mock_conn
    mocker.patch.object(cn_billing, "pool", mock_pool)

    trial_sub = MagicMock(status="trialing", cancel_at_period_end=False, current_period_end=1800000000)
    sub_list = mocker.patch("stripe.Subscription.list", return_value=MagicMock(data=[trial_sub]))

    assert cn_notes.is_pro("11111111-1111-1111-1111-111111111111") is True
    assert sub_list.call_count == 1
    # Shared cache prevents duplicate Stripe call across notes.is_pro & /status
    assert client.get("/status").json()["subscribed"] is True
    assert sub_list.call_count == 1

    cn_billing.invalidate_billing_cache("11111111-1111-1111-1111-111111111111")
    sub_list.return_value = MagicMock(data=[])
    assert cn_notes.is_pro("11111111-1111-1111-1111-111111111111") is False
    assert sub_list.call_count == 2


def test_list_notes_pagination_and_escapes_like_wildcards(mocker):
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchall.return_value = []
    mock_conn.execute.return_value.fetchone.return_value = {"n": 0}
    mock_pool = MagicMock()
    mock_pool.connection.return_value.__enter__.return_value = mock_conn
    mocker.patch.object(cn_notes, "pool", mock_pool)
    mocker.patch.object(cn_notes, "is_pro", return_value=False)

    res = client.get("/notes?q=100%25_test\\path&limit=25&offset=50")
    assert res.status_code == 200
    body = res.json()
    assert body["pagination"] == {"limit": 25, "offset": 50, "total": 0}

    sql, params = mock_conn.execute.call_args_list[0].args
    assert r"escape '\'" in sql.lower()
    assert "limit %s offset %s" in sql.lower()
    assert params[1] == r"%100\%\_test\\path%"
    assert params[-2:] == (25, 50)


def test_ai_generate_reenforces_free_limit_inside_insert_transaction(mocker):
    mock_conn = MagicMock()
    # First transaction (preflight) sees count=9; second transaction (INSERT) sees concurrent count=10
    mock_conn.execute.return_value.fetchone.side_effect = [
        {"n": 9},    # preflight count
        {"n": 10},   # concurrent note saved before LLM returned
    ]
    mock_pool = MagicMock()
    mock_pool.connection.return_value.__enter__.return_value = mock_conn
    mocker.patch.object(cn_notes, "pool", mock_pool)
    mocker.patch.object(cn_notes, "is_pro", return_value=False)
    mocker.patch.object(
        cn_notes,
        "generate_note_from_ai",
        new=AsyncMock(return_value={"title": "Race", "body": "Body", "tags": ["t"]}),
    )

    res = client.post("/notes/ai-generate", json={"prompt": "Race note", "auto_save": True})
    assert res.status_code == 403
    assert res.json()["detail"]["code"] == "limit_reached"


@pytest.mark.anyio
async def test_phone_auth_users_without_email_do_not_raise_keyerror(mocker):
    import jwt as pyjwt

    secret = "test-supabase-jwt-secret-32-bytes-long!"
    mocker.patch.object(cn_auth.settings, "supabase_jwt_secret", secret)
    phone_tok = pyjwt.encode(
        {"sub": "phone-user-1", "phone": "+15550100", "exp": time.time() + 300},
        secret,
        algorithm="HS256",
    )
    user = await cn_auth.current_user(authorization=f"Bearer {phone_tok}")
    assert user == {"id": "phone-user-1", "email": "+15550100"}


def test_chat_rate_limit_throttles_delete_queries(mocker):
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.return_value = {"n": 0}
    mock_pool = MagicMock()
    mock_pool.connection.return_value.__enter__.return_value = mock_conn
    mocker.patch.object(cn_chat, "pool", mock_pool)

    cn_chat._last_db_cleanup_ts = 0.0
    cn_chat._check_rate_limit("user-1")
    cn_chat._check_rate_limit("user-1")

    delete_calls = [
        c for c in mock_conn.execute.call_args_list
        if "delete from chat_rate_limits" in str(c.args[0]).lower()
    ]
    assert len(delete_calls) == 1
