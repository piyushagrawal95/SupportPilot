"""Deterministic unit tests for CloudNotes LLM-as-a-Judge & sampled monitoring."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import judge


def test_cloudnotes_judge_config_uses_separate_model():
    cfg = judge.resolve_judge_config()
    assert cfg["model"] == "qwen/qwen3.8-27b"


def test_cloudnotes_judge_evaluates_valid_and_invalid_outputs():
    raw_pass = json.dumps({
        "no_hallucination": "PASS",
        "completeness": "PASS",
        "markdown_formatting": "PASS",
        "style_compliance": "PASS",
        "overall": "PASS",
        "reason": "Clean structured note.",
    })
    ok_res = judge.evaluate_copilot_output(
        feature="generate_note_from_ai",
        input_text="Kubernetes basics",
        output_text="## Kubernetes\n\n- Pods and deployments",
        style_or_action="notes",
        transport=lambda _c, _m: raw_pass,
    )
    assert ok_res["overall"] == "PASS"

    # Malformed output must become ERROR, never PASS
    err_res = judge.evaluate_copilot_output(
        feature="assist_existing_note",
        input_text="Original note",
        output_text="Polished note",
        style_or_action="polish",
        transport=lambda _c, _m: "not-json",
    )
    assert err_res["overall"] == "ERROR"
    assert err_res["error_detail"] is not None


def test_cloudnotes_monitoring_disabled_by_default(monkeypatch):
    monkeypatch.setattr(judge, "_monitoring_config", lambda: (False, 0))
    called = []
    monkeypatch.setattr(judge, "evaluate_copilot_output", lambda **kw: called.append(kw) or {})
    judge.maybe_sample_and_evaluate(
        feature="generate_note_from_ai",
        input_text="test",
        output_text="test",
        style_or_action="notes",
    )
    assert called == []
