"""Problem 8 fix: unusual-activity check must not block honest customers.

1. detect_unusual_activity: thresholds, current ticket skipped, only chat tickets, failed refunds ignored.
2. Orchestrator: velocity check only runs when the AI itself would move money (ALLOW and amount > 0).
3. chat.py: a follow-up right after "resolved_by_ai" reopens the same ticket instead of creating a new one.
"""
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

from app.api import chat as chat_api
from app.domain.facts import ChargeFacts
from app.services import actions, limits, orchestrator
from app.services.planner import Route
from app.services.understand import Understanding


# ---------- 1. detect_unusual_activity ----------

def _conn(*rows):
    c = MagicMock()
    c.execute.return_value.fetchone.side_effect = list(rows)
    return c


def test_quiet_customer_is_not_unusual():
    assert limits.detect_unusual_activity(_conn({"n": 0}, {"n": 0}), "cus_1", 10) is None


def test_five_other_tickets_is_still_normal_six_is_unusual():
    assert limits.detect_unusual_activity(_conn({"n": 5}, {"n": 0}), "cus_1", 10) is None
    res = limits.detect_unusual_activity(_conn({"n": 6}, {"n": 0}), "cus_1", 10)
    assert res and res["unusual"] is True and "ticket velocity" in res["reason"].lower()


def test_two_real_refunds_in_an_hour_is_unusual():
    assert limits.detect_unusual_activity(_conn({"n": 0}, {"n": 1}), "cus_1", 10) is None
    res = limits.detect_unusual_activity(_conn({"n": 0}, {"n": 2}), "cus_1", 10)
    assert res and res["unusual"] is True and "refund" in res["reason"].lower()


def test_ticket_query_skips_current_ticket_and_counts_only_chat_tickets():
    conn = _conn({"n": 0}, {"n": 0})
    limits.detect_unusual_activity(conn, "cus_1", 77)
    sql, params = conn.execute.call_args_list[0].args
    assert "source = 'chat'" in sql
    assert "id <> " in sql
    assert params == ("cus_1", 77, 77)


def test_refund_query_ignores_failed_actions():
    conn = _conn({"n": 0}, {"n": 0})
    limits.detect_unusual_activity(conn, "cus_1", 77)
    sql = conn.execute.call_args_list[1].args[0]
    assert "status in ('pending', 'done')" in sql


# ---------- 2. orchestrator ----------

def _world(mocker, charges, *, wants_immediate):
    settings_row = {
        "ai_enabled": True, "watching_mode": False, "auto_refund_limit_cents": 5000,
        "daily_cap_cents": 50000, "auto_refunds_paused": False,
        "auto_mode": {"duplicate_charge": True, "refund": True, "cancellation": True, "failed_payment": True},
    }
    conn = MagicMock()
    conn.execute.return_value.fetchone.side_effect = [
        {"stripe_customer_id": "cus_t"}, settings_row, {"total": 0}, None,
    ]
    pool = MagicMock()
    pool.connection.return_value.__enter__.return_value = conn
    mocker.patch("app.services.orchestrator.pool", pool)
    mocker.patch("app.services.orchestrator.fetch_charge_facts", return_value=charges)

    captured = []

    def fake_end(ticket_id, text, status, **cols):
        ev = {"type": "reply", "ticket_id": ticket_id, "text": text, "ticket_status": status, **cols}
        captured.append(ev)
        return ev

    mocker.patch("app.services.orchestrator._end", side_effect=fake_end)
    r = Route("handle", intent="cancel_subscription", use_case="cancellation")
    u = Understanding(intents=["cancel_subscription"], wants_immediate_cancel=wants_immediate)
    return r, u


def _recent_charge():
    now = datetime.now(timezone.utc)
    return [ChargeFacts("ch_1", 2000, 0, now - timedelta(days=2), now - timedelta(days=2), now + timedelta(days=28))]


def test_period_end_cancel_is_never_blocked_by_velocity(mocker):
    r, u = _world(mocker, _recent_charge(), wants_immediate=False)
    detect = mocker.patch(
        "app.services.orchestrator.limits.detect_unusual_activity",
        return_value={"unusual": True, "reason": "High ticket velocity: 9"},
    )
    mocker.patch("app.services.orchestrator.actions.execute_cancellation",
                 return_value=actions.ActionResult("done", "ok", "sub_1", subscription_status="active",
                                                   cancel_at_period_end=True))
    mocker.patch("app.services.orchestrator.actions.verify_subscription_state",
                 return_value={"id": "sub_1", "status": "active", "cancel_at_period_end": True,
                               "period_end_ts": 1798872000, "canceled_at_ts": None})

    events = list(orchestrator._handle_refund(301, "user-1", r, u))

    detect.assert_not_called()                       # no money moves, so no velocity check
    assert events[-1]["ticket_status"] == "resolved_by_ai"
    assert "senior support team" not in events[-1]["text"]


def test_immediate_cancel_with_refund_and_high_velocity_goes_to_human_with_ticket_number(mocker):
    r, u = _world(mocker, _recent_charge(), wants_immediate=True)
    mocker.patch("app.services.orchestrator.limits.detect_unusual_activity",
                 return_value={"unusual": True, "reason": "High ticket velocity: 9"})
    cancel = mocker.patch("app.services.orchestrator.actions.execute_cancellation")

    events = list(orchestrator._handle_refund(302, "user-1", r, u))
    reply = events[-1]

    cancel.assert_not_called()                       # nothing was done before the human looks
    assert reply["ticket_status"] == "needs_human"
    assert "#302" in reply["text"]
    assert "few hours" in reply["text"]
    assert reply["handoff_reason"].startswith("unusual_activity:")


def test_immediate_cancel_with_refund_and_normal_activity_is_not_held(mocker):
    r, u = _world(mocker, _recent_charge(), wants_immediate=True)
    detect = mocker.patch("app.services.orchestrator.limits.detect_unusual_activity", return_value=None)
    mocker.patch("app.services.orchestrator.actions.execute_cancellation",
                 return_value=actions.ActionResult("done", "ok", "sub_1"))
    mocker.patch("app.services.orchestrator.actions.verify_subscription_state",
                 return_value={"id": "sub_1", "status": "canceled", "cancel_at_period_end": False,
                               "period_end_ts": None, "canceled_at_ts": 1796198440})

    events = list(orchestrator._handle_refund(303, "user-1", r, u))

    detect.assert_called_once()
    assert events[-1]["ticket_status"] == "resolved_by_ai"


# ---------- 3. chat.py: reopen recently resolved ticket ----------

def _chat_conn(*rows):
    c = MagicMock()
    c.execute.return_value.fetchone.side_effect = list(rows)
    return c


def test_followup_within_10_minutes_reopens_same_ticket():
    conn = _chat_conn({"id": 5, "status": "resolved_by_ai", "recent": True})
    t = chat_api._find_or_create_ticket(conn, "user-1", 5)
    assert t == {"id": 5, "status": "open"}
    sqls = [str(c.args[0]) for c in conn.execute.call_args_list]
    assert any("update tickets set status='open'" in s for s in sqls)
    assert any("ticket_reopened" in s for s in sqls)
    assert not any("insert into tickets" in s for s in sqls)


def test_followup_after_10_minutes_creates_new_ticket():
    conn = _chat_conn(
        {"id": 5, "status": "resolved_by_ai", "recent": False},
        {"id": 1, "stripe_customer_id": "cus_1"},
        {"id": 6, "status": "open"},
    )
    t = chat_api._find_or_create_ticket(conn, "user-1", 5)
    assert t["id"] == 6
    sqls = [str(c.args[0]) for c in conn.execute.call_args_list]
    assert any("insert into tickets" in s for s in sqls)


def test_closed_ticket_is_never_reopened():
    conn = _chat_conn(
        {"id": 5, "status": "closed", "recent": True},
        {"id": 1, "stripe_customer_id": "cus_1"},
        {"id": 7, "status": "open"},
    )
    t = chat_api._find_or_create_ticket(conn, "user-1", 5)
    assert t["id"] == 7


def test_ticket_of_another_customer_is_not_found():
    import pytest
    from fastapi import HTTPException
    conn = _chat_conn(None)
    with pytest.raises(HTTPException) as e:
        chat_api._find_or_create_ticket(conn, "user-1", 5)
    assert e.value.status_code == 404