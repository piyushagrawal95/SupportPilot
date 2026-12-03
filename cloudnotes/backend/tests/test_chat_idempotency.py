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
