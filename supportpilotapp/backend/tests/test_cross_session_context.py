from unittest.mock import MagicMock

from app.services import general, orchestrator
from app.services.understand import Understanding


def test_load_prior_chat_history_reverses_desc_rows_and_scopes_to_customer():
    mock_conn = MagicMock()
    # DB returns newest first (ORDER BY m.id DESC LIMIT 6)
    mock_conn.execute.return_value.fetchall.return_value = [
        {"sender": "ai", "content": "Your refund of $20.00 has been issued."},
        {"sender": "customer", "content": "Please refund my duplicate charge"},
    ]

    prior = orchestrator._load_prior_chat_history(mock_conn, "cust-uuid-1", ticket_id=42, limit=6)

    assert prior == [
        {"sender": "customer", "content": "Please refund my duplicate charge"},
        {"sender": "ai", "content": "Your refund of $20.00 has been issued."},
    ]
    sql, params = mock_conn.execute.call_args[0]
    assert "t.customer_ref = %s" in sql
    assert "t.source = 'chat'" in sql
    assert "t.id < %s" in sql
    assert params == ("cust-uuid-1", 42, 6)


def test_new_ticket_after_signout_receives_prior_ticket_history(mocker):
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.side_effect = [
        {"id": 50, "status": "open", "customer_ref": "cust-uuid-1", "assigned_agent_id": None},
        {"n": 0},  # prior_unclear
    ]
    # 1st fetchall: current ticket (#50) has only the new message
    # 2nd fetchall: prior ticket (#49) messages in DESC order
    mock_conn.execute.return_value.fetchall.side_effect = [
        [{"sender": "customer", "content": "What did we discuss in my previous chat?"}],
        [
            {"sender": "ai", "content": "We refunded your $20 duplicate charge."},
            {"sender": "customer", "content": "I got charged twice yesterday"},
        ],
    ]
    mock_pool = MagicMock()
    mock_pool.connection.return_value.__enter__.return_value = mock_conn
    mocker.patch("app.services.orchestrator.pool", mock_pool)

    und_mock = mocker.patch(
        "app.services.orchestrator.understand",
        return_value=Understanding(intents=["general_question"]),
    )
    mocker.patch("app.services.orchestrator._save_understanding")
    ans_mock = mocker.patch(
        "app.services.orchestrator._answer_general",
        return_value=iter([{"type": "reply", "text": "You asked about a duplicate charge.", "ticket_status": "open"}]),
    )

    events = list(orchestrator._run(50))

    assert events[-1]["text"] == "You asked about a duplicate charge."
    expected_history = [
        {"sender": "customer", "content": "I got charged twice yesterday"},
        {"sender": "ai", "content": "We refunded your $20 duplicate charge."},
    ]
    assert und_mock.call_args[0][0] == expected_history
    assert ans_mock.call_args[0][3] == expected_history


def test_greeting_in_new_chat_does_not_leak_prior_chat_offers(mocker):
    captured = {}

    def fake_chat(messages, **kwargs):
        captured["messages"] = messages
        return "Hi! How can I help you today?"

    mocker.patch.object(general, "chat_completion", side_effect=fake_chat)

    prior = [{"sender": "customer", "content": "Cancel my subscription immediately"}]
    reply = general.general_answer(
        "Hey can u help me",
        history=prior,
        account_summary="Latest succeeded payment: $20.00 yesterday.",
    )

    assert reply == "Hi! How can I help you today?"
    assert "Cancel my subscription" not in captured["messages"][1]["content"]
    assert "Latest succeeded payment" not in captured["messages"][0]["content"]


def test_followup_about_earlier_chat_includes_prior_history(mocker):
    captured = {}

    def fake_chat(messages, **kwargs):
        captured["messages"] = messages
        return "Earlier we discussed your $20 duplicate charge."

    mocker.patch.object(general, "chat_completion", side_effect=fake_chat)

    prior = [{"sender": "customer", "content": "I got charged $20 twice"}]
    reply = general.general_answer(
        "What did we discuss in my previous chat?",
        history=prior,
        account_summary="Current Plan: CloudNotes Pro",
    )

    assert "duplicate charge" in reply
    assert "I got charged $20 twice" in captured["messages"][1]["content"]
    assert "strictly read-only Q&A" in captured["messages"][0]["content"]
