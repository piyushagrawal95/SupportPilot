import sys
import pathlib
from unittest.mock import AsyncMock, MagicMock

import httpx
from fastapi.testclient import TestClient

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.main import app
from app.auth import current_user
from app import chat as cn_chat

app.dependency_overrides[current_user] = lambda: {"id": "11111111-1111-1111-1111-111111111111", "email": "priya@example.com"}
client = TestClient(app)


def test_cloudnotes_chat_forwards_consistent_request_id_across_retries(mocker):
    mocker.patch.object(cn_chat, "_check_rate_limit")
    mocker.patch("asyncio.sleep", new=AsyncMock())

    sent_payloads = []

    class FakeResp:
        def __init__(self, status_code):
            self.status_code = status_code

        async def aclose(self):
            return None

        async def aread(self):
            return b""

        async def aiter_raw(self):
            yield b'data: {"type":"ticket","ticket_id":10,"status":"open"}\n\n'
            yield b'data: {"type":"done","ticket_status":"open"}\n\n'

    class FakeClient:
        def __init__(self, *a, **kw):
            pass

        def build_request(self, method, url, json=None, headers=None):
            sent_payloads.append(json)
            return MagicMock()

        async def send(self, req, stream=True):
            if len(sent_payloads) == 1:
                raise httpx.ConnectTimeout("cold start")
            return FakeResp(200)

        async def aclose(self):
            return None

    mocker.patch.object(cn_chat.httpx, "AsyncClient", FakeClient)

    res = client.post("/chat/message", json={"message": "charged twice", "request_id": "client-req-99"})
    assert res.status_code == 200
    assert len(sent_payloads) == 2
    assert sent_payloads[0]["request_id"] == "client-req-99"
    assert sent_payloads[1]["request_id"] == "client-req-99"


def test_cloudnotes_chat_waits_through_multiple_render_cold_start_503s(mocker):
    mocker.patch.object(cn_chat, "_check_rate_limit")
    sleep_mock = mocker.patch("asyncio.sleep", new=AsyncMock())

    attempts = 0

    class FakeResp:
        def __init__(self, status_code):
            self.status_code = status_code

        async def aclose(self):
            return None

        async def aread(self):
            return b"waking up"

        async def aiter_raw(self):
            yield b'data: {"type":"ticket","ticket_id":42,"status":"open"}\n\n'
            yield b'data: {"type":"done","ticket_status":"open"}\n\n'

    class FakeClient:
        def __init__(self, *a, **kw):
            pass

        def build_request(self, method, url, json=None, headers=None):
            return MagicMock()

        async def send(self, req, stream=True):
            nonlocal attempts
            attempts += 1
            if attempts <= 4:
                return FakeResp(503)
            return FakeResp(200)

        async def aclose(self):
            return None

    mocker.patch.object(cn_chat.httpx, "AsyncClient", FakeClient)

    res = client.post("/chat/message", json={"message": "hello", "request_id": "cold-start-req-1"})
    assert res.status_code == 200
    assert attempts == 5
    assert sleep_mock.await_count == 4


def test_cloudnotes_chat_wake_endpoint_schedules_background_ping(mocker):
    wake_mock = mocker.patch.object(cn_chat, "_trigger_background_wake")
    res = client.get("/chat/wake")
    assert res.status_code == 200
    assert res.json() == {"ok": True}
    assert wake_mock.call_count == 1


def test_cloudnotes_confirm_action_retries_through_cold_start_503(mocker):
    sleep_mock = mocker.patch("asyncio.sleep", new=AsyncMock())
    mocker.patch.object(cn_chat, "invalidate_billing_cache")

    calls = 0

    class FakeResp:
        def __init__(self, status_code, body=None):
            self.status_code = status_code
            self._body = body or {}

        def json(self):
            return self._body

    class FakeClient:
        def __init__(self, *a, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, json=None, headers=None):
            nonlocal calls
            calls += 1
            if calls < 3:
                return FakeResp(503)
            return FakeResp(200, {"ticket_id": 11, "reply": "Done", "ticket_status": "resolved_by_ai"})

    mocker.patch.object(cn_chat.httpx, "AsyncClient", FakeClient)

    res = client.post("/chat/confirm-action", json={"ticket_id": 11, "action": "request_human"})
    assert res.status_code == 200
    assert res.json()["ticket_id"] == 11
    assert calls == 3
    assert sleep_mock.await_count == 2
