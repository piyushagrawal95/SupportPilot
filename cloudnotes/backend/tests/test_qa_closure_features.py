import sys
import pathlib
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app import auth as cn_auth
from app import devices as cn_devices
from app import notes as cn_notes
from app import rate_limit as cn_rl
from app.main import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def _reset_state():
    app.dependency_overrides[cn_auth.current_user] = lambda: {
        "id": "11111111-1111-1111-1111-111111111111",
        "email": "priya@example.com",
    }
    cn_rl._ai_history.clear()
    cn_rl._last_mem_cleanup_ts = 0.0
    cn_rl._last_db_cleanup_ts = 0.0
    yield
    cn_rl._ai_history.clear()


def test_ai_copilot_rate_limits_burst_and_free_daily(mocker):
    bad_pool = MagicMock()
    bad_pool.connection.side_effect = RuntimeError("No DB")
    mocker.patch.object(cn_rl, "pool", bad_pool)
    mocker.patch.object(cn_notes, "is_pro", return_value=False)
    mocker.patch.object(cn_notes, "_preflight_ai_note_limit")
    mocker.patch.object(
        cn_notes,
        "generate_note_from_ai",
        new=AsyncMock(return_value={"title": "AI", "body": "Body", "tags": ["ai"]}),
    )
    mocker.patch.object(
        cn_notes,
        "assist_existing_note",
        new=AsyncMock(return_value="Polished body"),
    )

    # 10 burst calls succeed (mixing auto_save=false and ai-assist)
    for idx in range(10):
        if idx % 2 == 0:
            r = client.post("/notes/ai-generate", json={"prompt": "test prompt", "auto_save": False})
        else:
            r = client.post("/notes/ai-assist", json={"content": "some note body", "action": "polish"})
        assert r.status_code == 200

    # 11th call within 60s hits 429 burst limit
    r_burst = client.post("/notes/ai-assist", json={"content": "more text", "action": "polish"})
    assert r_burst.status_code == 429
    assert "rate limit exceeded" in r_burst.json()["detail"].lower()

    # Daily limit check for free users when burst window cleared
    cn_rl._ai_history["11111111-1111-1111-1111-111111111111"] = [cn_rl.time.time() - 120] * cn_rl.AI_FREE_DAILY_LIMIT
    r_daily = client.post("/notes/ai-generate", json={"prompt": "daily cap test", "auto_save": False})
    assert r_daily.status_code == 429
    assert "daily limit" in r_daily.json()["detail"].lower()


def test_note_version_history_snapshot_list_and_restore(mocker):
    mock_conn = MagicMock()
    mock_pool = MagicMock()
    mock_pool.connection.return_value.__enter__.return_value = mock_conn
    mocker.patch.object(cn_notes, "pool", mock_pool)
    mocker.patch.object(cn_notes, "is_pro", return_value=False)

    # 1. PUT /notes/10 updates title/body and snapshots previous content
    mock_conn.execute.return_value.fetchone.side_effect = [
        {"id": 10, "title": "Old Title", "body": "Old Body"},
        {
            "id": 10,
            "title": "New Title",
            "body": "New Body",
            "tags": [],
            "pinned": False,
            "created_at": datetime.now(timezone.utc),
            "updated_at": datetime.now(timezone.utc),
        },
    ]
    r_put = client.put("/notes/10", json={"title": "New Title", "body": "New Body"})
    assert r_put.status_code == 200
    insert_ver_calls = [
        c for c in mock_conn.execute.call_args_list
        if "insert into note_versions" in str(c.args[0]).lower()
    ]
    assert len(insert_ver_calls) == 1
    assert insert_ver_calls[0].args[1] == (10, "11111111-1111-1111-1111-111111111111", "Old Title", "Old Body")

    # 2. GET /notes/10/versions returns saved versions
    mock_conn.execute.reset_mock()
    mock_conn.execute.return_value.fetchone.side_effect = [{"id": 10}]
    mock_conn.execute.return_value.fetchall.return_value = [
        {"id": 501, "note_id": 10, "title": "Old Title", "body": "Old Body", "created_at": datetime.now(timezone.utc)}
    ]
    r_list = client.get("/notes/10/versions")
    assert r_list.status_code == 200
    assert len(r_list.json()["versions"]) == 1
    assert r_list.json()["versions"][0]["title"] == "Old Title"

    # 3. Cross-user access returns 404
    mock_conn.execute.return_value.fetchone.side_effect = [None]
    r_other = client.get("/notes/999/versions")
    assert r_other.status_code == 404

    # 4. Restore version snapshots current state and restores old version
    mock_conn.execute.reset_mock()
    mock_conn.execute.return_value.fetchone.side_effect = [
        {"id": 10, "title": "New Title", "body": "New Body"},
        {"id": 501, "title": "Old Title", "body": "Old Body"},
        {
            "id": 10,
            "title": "Old Title",
            "body": "Old Body",
            "tags": [],
            "pinned": False,
            "created_at": datetime.now(timezone.utc),
            "updated_at": datetime.now(timezone.utc),
        },
    ]
    r_restore = client.post("/notes/10/versions/501/restore")
    assert r_restore.status_code == 200
    assert r_restore.json()["title"] == "Old Title"


def test_export_supports_md_html_escaped_and_json_cleanly(mocker):
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.return_value = {
        "title": "Demo <script>alert(1)</script>",
        "body": "Body with <b>html</b>",
        "tags": ["math", "notes"],
        "created_at": datetime(2026, 12, 10, tzinfo=timezone.utc),
        "updated_at": datetime(2026, 12, 11, tzinfo=timezone.utc),
    }
    mock_pool = MagicMock()
    mock_pool.connection.return_value.__enter__.return_value = mock_conn
    mocker.patch.object(cn_notes, "pool", mock_pool)

    # Free user blocked
    mocker.patch.object(cn_notes, "is_pro", return_value=False)
    assert client.get("/notes/1/export?format=json").status_code == 403

    # Pro user exports md, html (XSS escaped), json (no user_id)
    mocker.patch.object(cn_notes, "is_pro", return_value=True)
    r_md = client.get("/notes/1/export?format=md")
    assert r_md.status_code == 200
    assert "tags: math, notes" in r_md.text

    r_html = client.get("/notes/1/export?format=html")
    assert r_html.status_code == 200
    assert "<script>" not in r_html.text
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in r_html.text

    r_json = client.get("/notes/1/export?format=json")
    assert r_json.status_code == 200
    j = r_json.json()
    assert j["tags"] == ["math", "notes"]
    assert "user_id" not in j


def test_device_limits_enforce_two_devices_on_starter_and_allow_revoke(mocker):
    state = []

    class FakeConn:
        def execute(self, sql, params=()):
            low = sql.lower()
            cur = MagicMock()
            if "pg_advisory_xact_lock" in low:
                return cur
            if "delete from user_devices" in low:
                before = len(state)
                state[:] = [d for d in state if d["device_id"] != params[1]]
                cur.rowcount = 1 if len(state) < before else 0
            elif "from user_devices where user_id = %s::uuid and device_id = %s" in low:
                cur.fetchone.return_value = next((d for d in state if d["device_id"] == params[1]), None)
            elif "from user_devices where user_id = %s::uuid order by" in low:
                cur.fetchall.return_value = list(state)
            elif "insert into user_devices" in low:
                row = {
                    "id": len(state) + 1,
                    "device_id": params[1],
                    "device_name": params[2],
                    "last_seen_at": datetime.now(timezone.utc),
                    "created_at": datetime.now(timezone.utc),
                }
                state.append(row)
                cur.fetchone.return_value = row
            return cur

    fake_pool = MagicMock()
    fake_pool.connection.return_value.__enter__.return_value = FakeConn()
    mocker.patch.object(cn_devices, "pool", fake_pool)
    mocker.patch.object(cn_devices, "is_pro", return_value=False)

    assert client.post("/devices/register", json={"device_id": "dev-1", "device_name": "Chrome Win"}).status_code == 200
    assert client.post("/devices/register", json={"device_id": "dev-2", "device_name": "Safari Mac"}).status_code == 200

    # 3rd device blocked on Starter tier
    r_3rd = client.post("/devices/register", json={"device_id": "dev-3", "device_name": "Mobile"}).json()
    assert r_3rd["detail"]["code"] == "device_limit_reached"

    # Revoke dev-1 -> dev-3 now succeeds
    assert client.delete("/devices/dev-1").status_code == 200
    assert client.post("/devices/register", json={"device_id": "dev-3", "device_name": "Mobile"}).status_code == 200

    # Pro tier allows 4th device cleanly
    mocker.patch.object(cn_devices, "is_pro", return_value=True)
    assert client.post("/devices/register", json={"device_id": "dev-4", "device_name": "Tablet"}).status_code == 200
