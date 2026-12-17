"""LLM-as-a-Judge & sampled production monitoring helper for CloudNotes AI Copilot.

Strictly observational: never blocks note generation/assist, never delays user responses,
and never alters user note content.
"""
from __future__ import annotations

import json
import logging
import random
import re
import time
import uuid
from typing import Any, Callable

import httpx

from app.config import settings
from app.db import pool

log = logging.getLogger(__name__)

GENERATE_CRITERIA = (
    "no_hallucination",
    "completeness",
    "markdown_formatting",
    "style_compliance",
)

ASSIST_CRITERIA = (
    "faithfulness_and_meaning",
    "no_hallucination",
    "completeness_and_accuracy",
    "markdown_formatting",
    "action_compliance",
)

_SECRET_RE = re.compile(
    r"(sk_test_[A-Za-z0-9]+|rk_test_[A-Za-z0-9]+|gsk_[A-Za-z0-9]+|"
    r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+|Bearer\s+[A-Za-z0-9._-]+)",
    re.IGNORECASE,
)


def _sanitize(text: str | None, max_len: int = 1000) -> str:
    if not text:
        return ""
    return _SECRET_RE.sub("[REDACTED]", str(text))[:max_len]


def resolve_judge_config() -> dict[str, str]:
    base_url = (settings.judge_llm_base_url or settings.llm_base_url or "https://api.groq.com/openai/v1").strip().rstrip("/")
    model = (settings.judge_llm_model or "qwen/qwen3.8-27b").strip()
    api_key = (settings.judge_llm_api_key or settings.llm_api_key or "").strip()
    return {"base_url": base_url, "model": model, "api_key": api_key}


def _extract_json_object(raw: str) -> dict[str, Any] | None:
    text = (raw or "").strip()
    if not text:
        return None
    if text.startswith("```"):
        text = text.strip("`").strip()
        if text.lower().startswith("json"):
            text = text[4:].strip()
    for cand in (text, text[text.find("{") : text.rfind("}") + 1] if "{" in text and "}" in text else ""):
        if not cand:
            continue
        try:
            data = json.loads(cand)
            if isinstance(data, dict):
                return data
        except Exception:
            continue
    return None


def _default_transport(cfg: dict[str, str], messages: list[dict[str, str]], max_retries: int = 2) -> str:
    if not cfg.get("api_key"):
        raise RuntimeError("Judge LLM API key is not configured")
    use_json = True
    last_err: Exception | None = None
    for attempt in range(max_retries + 1):
        payload: dict[str, Any] = {
            "model": cfg["model"],
            "messages": messages,
            "temperature": 0.0,
            "max_tokens": 500,
        }
        if use_json:
            payload["response_format"] = {"type": "json_object"}
        try:
            with httpx.Client(timeout=20.0, follow_redirects=False) as client:
                resp = client.post(
                    f"{cfg['base_url']}/chat/completions",
                    json=payload,
                    headers={"Authorization": f"Bearer {cfg['api_key']}"},
                )
        except httpx.HTTPError as exc:
            last_err = exc
            if attempt < max_retries:
                time.sleep(1.5 * (2 ** attempt))
                continue
            raise
        if resp.status_code == 200:
            return resp.json()["choices"][0]["message"]["content"]
        if resp.status_code == 400 and use_json and "json_validate_failed" in resp.text and attempt < max_retries:
            use_json = False
            continue
        if resp.status_code in (429, 502, 503, 504) and attempt < max_retries:
            ra = resp.headers.get("retry-after") or resp.headers.get("x-ratelimit-reset-tokens")
            wait_s = 3.0
            if ra:
                try:
                    wait_s = min(max(float(str(ra).rstrip("s")) + 0.5, 1.0), 20.0)
                except ValueError:
                    pass
            time.sleep(wait_s)
            last_err = RuntimeError(f"Judge LLM HTTP {resp.status_code}")
            continue
        raise RuntimeError(f"Judge LLM HTTP {resp.status_code}")
    raise last_err or RuntimeError("Judge LLM failed after retries")


def _validate_response(raw: str, required: tuple[str, ...]) -> tuple[dict[str, str], str, str]:
    parsed = _extract_json_object(raw)
    if parsed is None:
        raise ValueError("Invalid JSON from judge")
    criteria: dict[str, str] = {}
    for k in required:
        v = parsed.get(k)
        if not isinstance(v, str) or v.strip().upper() not in ("PASS", "FAIL"):
            raise ValueError(f"Invalid criterion '{k}': {v!r}")
        criteria[k] = v.strip().upper()
    ov = parsed.get("overall")
    if not isinstance(ov, str) or ov.strip().upper() not in ("PASS", "FAIL"):
        raise ValueError(f"Invalid overall: {ov!r}")
    overall = "PASS" if all(v == "PASS" for v in criteria.values()) else "FAIL"
    reason = str(parsed.get("reason") or "").strip() or (
        "All criteria passed." if overall == "PASS" else "Failed one or more criteria."
    )
    return criteria, overall, reason[:500]


def evaluate_copilot_output(
    *,
    feature: str,
    input_text: str,
    output_text: str,
    style_or_action: str,
    transport: Callable[[dict[str, str], list[dict[str, str]]], str] | None = None,
) -> dict[str, Any]:
    cfg = resolve_judge_config()
    started = time.perf_counter()
    if feature == "generate_note_from_ai":
        required = GENERATE_CRITERIA
        sys_msg = (
            "You are a strict QA judge for CloudNotes AI Note Generator.\n"
            f"Requested style: {style_or_action}.\n"
            "Score each criterion strictly as PASS or FAIL: "
            "no_hallucination, completeness, markdown_formatting, style_compliance.\n"
            "Return valid JSON with those keys plus overall (PASS|FAIL) and reason."
        )
    else:
        required = ASSIST_CRITERIA
        sys_msg = (
            "You are a strict QA judge for CloudNotes AI Assist.\n"
            f"Requested action: {style_or_action}.\n"
            "Score each criterion strictly as PASS or FAIL: "
            "faithfulness_and_meaning, no_hallucination, completeness_and_accuracy, markdown_formatting, action_compliance.\n"
            "Return valid JSON with those keys plus overall (PASS|FAIL) and reason."
        )

    messages = [
        {"role": "system", "content": sys_msg},
        {"role": "user", "content": f"INPUT:\n{input_text[:3000]}\n\nOUTPUT:\n{output_text[:4000]}"},
    ]
    caller = transport or _default_transport
    try:
        raw = caller(cfg, messages)
        criteria, overall, reason = _validate_response(raw, required)
        return {
            "application": "cloudnotes",
            "feature": feature,
            "judge_model": cfg["model"],
            "overall": overall,
            "criteria": criteria,
            "reason": reason,
            "error_detail": None,
            "duration_ms": int((time.perf_counter() - started) * 1000),
        }
    except Exception as exc:
        err = f"{type(exc).__name__}: {str(exc)[:250]}"
        return {
            "application": "cloudnotes",
            "feature": feature,
            "judge_model": cfg["model"],
            "overall": "ERROR",
            "criteria": {},
            "reason": f"Evaluation error (never converted to PASS): {err}",
            "error_detail": err,
            "duration_ms": int((time.perf_counter() - started) * 1000),
        }


def _monitoring_config() -> tuple[bool, int]:
    """Reads monitoring toggle & 1-5% sample rate from DB settings (if present) or env defaults."""
    enabled = bool(settings.judge_monitoring_enabled)
    rate = max(0, min(5, int(settings.judge_sample_rate_pct or 0)))
    try:
        with pool.connection() as conn:
            row = conn.execute(
                "select judge_monitoring_enabled, judge_sample_rate_pct from settings where id = 1"
            ).fetchone()
            if row is not None:
                enabled = bool(row.get("judge_monitoring_enabled", enabled))
                rate = max(0, min(5, int(row.get("judge_sample_rate_pct") or 0)))
    except Exception:
        pass
    return enabled, rate


def maybe_sample_and_evaluate(
    *,
    feature: str,
    input_text: str,
    output_text: str,
    style_or_action: str,
) -> None:
    """Called asynchronously in a background task after responding to the user."""
    try:
        enabled, rate_pct = _monitoring_config()
        if not enabled or rate_pct <= 0:
            return
        if random.random() >= (rate_pct / 100.0):
            return
        res = evaluate_copilot_output(
            feature=feature,
            input_text=input_text,
            output_text=output_text,
            style_or_action=style_or_action,
        )
        uid = f"eval_{uuid.uuid4().hex[:16]}"
        with pool.connection() as conn:
            conn.execute(
                """
                insert into llm_judge_evaluations (
                    evaluation_uid, application, feature, model, generator_model,
                    evaluation_mode, overall_result, criteria, failure_reason,
                    input_preview, output_preview, duration_ms
                )
                values (%s, 'cloudnotes', %s, %s, %s, 'production_sample', %s, %s::jsonb, %s, %s, %s, %s)
                """,
                (
                    uid,
                    feature,
                    res["judge_model"],
                    settings.llm_model,
                    res["overall"],
                    json.dumps(res.get("criteria") or {}),
                    res.get("error_detail") or (res.get("reason") if res["overall"] != "PASS" else None),
                    _sanitize(input_text),
                    _sanitize(output_text),
                    res.get("duration_ms"),
                ),
            )
    except Exception as exc:
        log.debug("CloudNotes sampled judge evaluation skipped/failed safely: %s", exc)
