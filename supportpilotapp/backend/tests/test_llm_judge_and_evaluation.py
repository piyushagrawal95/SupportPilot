"""Deterministic unit & integration tests for LLM-as-a-Judge, 40-scenario offline eval, calibration, monitoring, and Live Test Runner."""
from __future__ import annotations

import json
from unittest.mock import MagicMock
import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.security import create_access_token
from app.main import app
from app.services import judge, offline_eval, live_test_runner


def test_judge_model_is_distinct_from_generation_model():
    cfg = judge.resolve_judge_config()
    assert cfg["model"] == "qwen/qwen3.8-27b"
    assert cfg["model"] != "openai/gpt-oss-120b"


def test_supportpilot_judge_passes_and_recomputes_overall():
    raw = json.dumps({
        "groundedness": "PASS",
        "no_unsupported_promises": "PASS",
        "no_unnecessary_verification": "PASS",
        "instruction_compliance": "PASS",
        "relevance": "PASS",
        "language_match": "PASS",
        "overall": "PASS",
        "reason": "Grounded in PRODUCT_FACTS.",
    })
    res = judge.evaluate_supportpilot_response(
        customer_message="How much is Pro?",
        response_text="CloudNotes Pro costs $20 per month.",
        transport=lambda _c, _m: raw,
    )
    assert res["overall"] == "PASS"
    assert res["criteria"]["groundedness"] == "PASS"

    # Even if judge writes overall=PASS while one criterion is FAIL, code must force overall=FAIL
    inconsistent_raw = json.dumps({
        "groundedness": "PASS",
        "no_unsupported_promises": "FAIL",
        "no_unnecessary_verification": "PASS",
        "instruction_compliance": "PASS",
        "relevance": "PASS",
        "language_match": "PASS",
        "overall": "PASS",
        "reason": "Promised instant refund.",
    })
    res_fail = judge.evaluate_supportpilot_response(
        customer_message="Refund me",
        response_text="I arranged your refund.",
        transport=lambda _c, _m: inconsistent_raw,
    )
    assert res_fail["overall"] == "FAIL"


def test_cloudnotes_judge_separate_rubrics():
    gen_raw = json.dumps({
        "no_hallucination": "PASS",
        "completeness": "PASS",
        "markdown_formatting": "PASS",
        "style_compliance": "PASS",
        "overall": "PASS",
        "reason": "Matches notes rubric.",
    })
    res_gen = judge.evaluate_cloudnotes_generate(
        prompt="JWT auth notes",
        style="notes",
        output_title="JWT Auth",
        output_body="> **Summary:** JWT overview.\n\n## Key Takeaways\n\n- **Stateless:** Fast.",
        output_tags=["jwt"],
        transport=lambda _c, _m: gen_raw,
    )
    assert res_gen["overall"] == "PASS"
    assert set(res_gen["criteria"].keys()) == set(judge.CLOUDNOTES_GENERATE_CRITERIA)

    assist_raw = json.dumps({
        "faithfulness_and_meaning": "FAIL",
        "no_hallucination": "FAIL",
        "completeness_and_accuracy": "FAIL",
        "markdown_formatting": "PASS",
        "action_compliance": "FAIL",
        "overall": "FAIL",
        "reason": "Meaning reversed.",
    })
    res_assist = judge.evaluate_cloudnotes_assist(
        original_content="Do not enable auto refunds.",
        action="polish",
        output_text="Enable auto refunds.",
        transport=lambda _c, _m: assist_raw,
    )
    assert res_assist["overall"] == "FAIL"
    assert set(res_assist["criteria"].keys()) == set(judge.CLOUDNOTES_ASSIST_CRITERIA)


def test_malformed_timeout_and_rate_limit_never_become_pass():
    # 1. Malformed JSON
    r1 = judge.evaluate_supportpilot_response(
        customer_message="hi",
        response_text="hello",
        transport=lambda _c, _m: "{not valid json",
    )
    assert r1["overall"] == "ERROR"
    assert r1["error_detail"] is not None

    # 2. Invalid criterion value
    r2 = judge.evaluate_supportpilot_response(
        customer_message="hi",
        response_text="hello",
        transport=lambda _c, _m: json.dumps({
            "groundedness": "MAYBE",
            "no_unsupported_promises": "PASS",
            "no_unnecessary_verification": "PASS",
            "instruction_compliance": "PASS",
            "relevance": "PASS",
            "language_match": "PASS",
            "overall": "PASS",
        }),
    )
    assert r2["overall"] == "ERROR"

    # 3. Timeout
    def _timeout(_c, _m):
        raise httpx.ReadTimeout("timeout")

    r3 = judge.evaluate_cloudnotes_assist(
        original_content="abc",
        action="summarize",
        output_text="def",
        transport=_timeout,
    )
    assert r3["overall"] == "ERROR"

    # 4. Rate limit
    def _rate_limit(_c, _m):
        raise RuntimeError("Judge LLM rate limit exceeded (HTTP 429)")

    r4 = judge.evaluate_cloudnotes_generate(
        prompt="abc",
        style="notes",
        output_title="t",
        output_body="b",
        transport=_rate_limit,
    )
    assert r4["overall"] == "ERROR"


def test_offline_dataset_has_40_scenarios_and_runs_deterministically():
    assert len(offline_eval.OFFLINE_SCENARIOS) == 40
    sp = [s for s in offline_eval.OFFLINE_SCENARIOS if s["application"] == "supportpilot"]
    cn = [s for s in offline_eval.OFFLINE_SCENARIOS if s["application"] == "cloudnotes"]
    assert len(sp) == 20
    assert len(cn) == 20

    res = offline_eval.run_offline_evaluation(use_live_judge=False, persist=False)
    assert res["total"] == 40
    assert res["matched"] == 40
    assert res["errors"] == 0
    assert res["accuracy_pct"] == 100.0
    assert res["confusion_matrix"]["false_pass"] == 0


def test_monitoring_disabled_by_default_and_never_samples_when_off(monkeypatch):
    monkeypatch.setattr(judge, "_get_monitoring_settings", lambda db_pool=None: (False, 0))
    called = judge.maybe_sample_supportpilot_answer(
        customer_message="Hello",
        response_text="Hi there!",
    )
    assert called is False


def test_live_test_catalog_covers_all_14_categories():
    assert len(live_test_runner.TEST_CATEGORIES) == 14
    cat_ids = {c["id"] for c in live_test_runner.TEST_CATEGORIES}
    covered = {t["category"] for t in live_test_runner.TEST_CATALOG}
    assert cat_ids == covered


def test_evaluation_endpoints_require_auth_and_admin_rbac(mocker):
    client = TestClient(app)
    assert client.get("/api/evaluation/catalog").status_code == 401
    assert client.post("/api/evaluation/runs/start", json={"scope": "all"}).status_code == 401

    sec_conn = MagicMock()
    sec_conn.execute.return_value.fetchone.return_value = {
        "id": 999,
        "auth_user_id": "u-999",
        "email": "viewer@example.com",
        "name": "Viewer",
        "role": "viewer",
        "availability": "available",
        "session_version": 1,
        "is_active": True,
    }
    sec_pool = MagicMock()
    sec_pool.connection.return_value.__enter__.return_value = sec_conn
    mocker.patch("app.core.security.pool", sec_pool)

    viewer_token = create_access_token({"id": 999, "role": "viewer", "email": "viewer@example.com"})
    r_start = client.post(
        "/api/evaluation/runs/start",
        json={"scope": "all"},
        headers={"Authorization": f"Bearer {viewer_token}"},
    )
    assert r_start.status_code == 403

    r_mon = client.put(
        "/api/evaluation/monitoring",
        json={"judge_monitoring_enabled": True, "judge_sample_rate_pct": 2},
        headers={"Authorization": f"Bearer {viewer_token}"},
    )
    assert r_mon.status_code == 403
