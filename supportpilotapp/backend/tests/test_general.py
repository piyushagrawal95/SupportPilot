from unittest.mock import MagicMock

from app.services import general, orchestrator
from app.services.understand import Understanding


def test_is_greeting_or_vague_help_matches_only_openers():
    assert general._is_greeting_or_vague_help("Hey can u help me") is True
    assert general._is_greeting_or_vague_help("hi") is True
    assert general._is_greeting_or_vague_help("Hello, could you help me please?") is True
    assert general._is_greeting_or_vague_help("I need some help!") is True

    assert general._is_greeting_or_vague_help("Hey can u help me cancel my subscription") is False
    assert general._is_greeting_or_vague_help("Hello, can you help me with something unclear?") is False
    assert general._is_greeting_or_vague_help("What is my current plan?") is False
    assert general._is_greeting_or_vague_help("Tell me more about refunds") is False


def test_greeting_or_vague_help_ignores_history_and_account_summary(mocker):
    captured = {}

    def fake_chat(messages, **kwargs):
        captured["messages"] = messages
        return "Hi! How can I help you with CloudNotes today?"

    mocker.patch.object(general, "chat_completion", side_effect=fake_chat)

    history = [
        {"sender": "customer", "content": "I want to cancel my subscription immediately"},
        {"sender": "ai", "content": "Your subscription is scheduled to cancel."},
    ]
    account_summary = "Current Plan: CloudNotes Pro ($20/month), status=active. Latest succeeded payment: $20.00 on 2026-12-02."

    reply = general.general_answer("Hey can u help me", history=history, account_summary=account_summary)

    assert reply == "Hi! How can I help you with CloudNotes today?"
    sys_prompt = captured["messages"][0]["content"]
    user_prompt = captured["messages"][1]["content"]
    assert "ACCOUNT_INFO" not in sys_prompt
    assert "Latest succeeded payment" not in sys_prompt
    assert "cancel my subscription" not in user_prompt
    assert "2026-12-02" not in user_prompt
    assert "never offer to arrange or process a cancellation or refund" in sys_prompt


def test_general_question_includes_facts_and_account_with_readonly_guard(mocker):
    captured = {}

    def fake_chat(messages, **kwargs):
        captured["messages"] = messages
        return "You are currently on CloudNotes Pro ($20/month)."

    mocker.patch.object(general, "chat_completion", side_effect=fake_chat)

    history = [{"sender": "customer", "content": "Hi"}]
    account_summary = "Current Plan: CloudNotes Pro ($20/month), status=active."

    reply = general.general_answer("What is my current plan?", history=history, account_summary=account_summary)

    assert "CloudNotes Pro" in reply
    sys_prompt = captured["messages"][0]["content"]
    user_prompt = captured["messages"][1]["content"]
    assert "ACCOUNT_INFO" in sys_prompt
    assert "CloudNotes Pro ($20/month)" in sys_prompt
    assert "strictly read-only Q&A" in sys_prompt
    assert "<conversation_history>" in user_prompt


def test_chitchat_skips_stripe_account_summary_while_general_question_fetches_it(mocker):
    def run_with_intents(intents):
        mock_conn = MagicMock()
        mock_conn.execute.return_value.fetchone.side_effect = [
            {"id": 301, "status": "open", "customer_ref": "u1", "assigned_agent_id": None},
            {"n": 0},
        ]
        mock_conn.execute.return_value.fetchall.return_value = [
            {"sender": "customer", "content": "Hey can u help me"}
        ]
        mock_pool = MagicMock()
        mock_pool.connection.return_value.__enter__.return_value = mock_conn
        mocker.patch("app.services.orchestrator.pool", mock_pool)
        mocker.patch("app.services.orchestrator.understand", return_value=Understanding(intents=intents))
        mocker.patch("app.services.orchestrator._save_understanding")
        mocker.patch("app.services.orchestrator._end", return_value={"type": "reply", "text": "ok", "ticket_status": "open"})
        acct_mock = mocker.patch("app.services.orchestrator.fetch_account_summary", return_value="Current Plan: Pro")
        gen_mock = mocker.patch("app.services.orchestrator.general_answer", return_value="ok")
        list(orchestrator._run(301))
        return acct_mock, gen_mock

    acct_chitchat, gen_chitchat = run_with_intents(["chitchat"])
    acct_chitchat.assert_not_called()
    assert gen_chitchat.call_args[0][2] is None

    acct_gq, gen_gq = run_with_intents(["general_question"])
    acct_gq.assert_called_once()
    assert gen_gq.call_args[0][2] == "Current Plan: Pro"
