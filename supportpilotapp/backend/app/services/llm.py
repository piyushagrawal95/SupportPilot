"""LLM provider abstraction with bounded concurrency, 429 backoff with jitter, DB-configured provider selection, and safe fallback."""
import hashlib
import json
import logging
import random
import threading
import time
from collections import OrderedDict

import httpx
from app.core.config import settings
from app.db.pool import pool

log = logging.getLogger(__name__)

PROVIDER_DEFAULTS = {
    "groq": {
        "base_url": "https://api.groq.com/openai/v1",
        "model": "openai/gpt-oss-120b",
    },
    "openai": {
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
    },
    "openrouter": {
        "base_url": "https://openrouter.ai/api/v1",
        "model": "openai/gpt-4o-mini",
    },
}

_MAX_CONCURRENT_LLM = 4
_LLM_SEMAPHORE = threading.Semaphore(_MAX_CONCURRENT_LLM)
_PACE_LOCK = threading.Lock()
_LAST_CALL_TS = 0.0
_MIN_CALL_INTERVAL_SEC = 0.12

_CONFIG_LOCK = threading.Lock()
_CACHED_CFG: tuple[float, dict] | None = None
_CFG_TTL_SECONDS = 15.0

# Bounded TTL cache strictly for stateless, PII-free single-turn classifications (e.g., suite/smoke prompts)
_CACHE_LOCK = threading.Lock()
_SAFE_CACHE: OrderedDict[str, tuple[float, str]] = OrderedDict()
_SAFE_CACHE_MAX = 128
_SAFE_CACHE_TTL = 60.0


class LLMError(Exception):
    """LLM provider error (missing key, rate limit, timeout, network, invalid JSON)."""


def invalidate_config_cache() -> None:
    global _CACHED_CFG
    with _CONFIG_LOCK:
        _CACHED_CFG = None


def _api_key_for_provider(provider: str) -> str:
    p = (provider or "groq").lower()
    if p == "openai":
        return settings.openai_api_key or settings.llm_api_key
    if p == "openrouter":
        return settings.openrouter_api_key or settings.llm_api_key
    return settings.llm_api_key


def resolve_llm_config() -> dict:
    """Reads non-secret provider/model overrides from settings table with safe env defaults."""
    global _CACHED_CFG
    now = time.monotonic()
    with _CONFIG_LOCK:
        if _CACHED_CFG is not None and (now - _CACHED_CFG[0]) < _CFG_TTL_SECONDS:
            return dict(_CACHED_CFG[1])

    provider = "groq"
    model = settings.llm_model or PROVIDER_DEFAULTS["groq"]["model"]
    base_url = settings.llm_base_url or PROVIDER_DEFAULTS["groq"]["base_url"]

    try:
        with pool.connection() as conn:
            row = conn.execute(
                "select llm_provider, llm_model, llm_base_url from settings where id = 1"
            ).fetchone()
        if row:
            db_prov = (row.get("llm_provider") or "").strip().lower()
            if db_prov in PROVIDER_DEFAULTS:
                provider = db_prov
                defaults = PROVIDER_DEFAULTS[provider]
                base_url = (row.get("llm_base_url") or "").strip() or (
                    settings.llm_base_url if provider == "groq" else defaults["base_url"]
                )
                model = (row.get("llm_model") or "").strip() or (
                    settings.llm_model if provider == "groq" else defaults["model"]
                )
    except Exception:
        pass

    cfg = {
        "provider": provider,
        "base_url": base_url.rstrip("/"),
        "model": model,
        "api_key": _api_key_for_provider(provider),
    }
    with _CONFIG_LOCK:
        _CACHED_CFG = (now, cfg)
    return dict(cfg)


def _fallback_configs(primary: dict) -> list[dict]:
    """Builds ordered fallback provider configs from environment variables (keys never in DB)."""
    out: list[dict] = []
    if settings.fallback_llm_api_key and settings.fallback_llm_base_url:
        out.append({
            "provider": "fallback",
            "base_url": settings.fallback_llm_base_url.rstrip("/"),
            "model": settings.fallback_llm_model or primary["model"],
            "api_key": settings.fallback_llm_api_key,
        })
    if primary["provider"] != "openai" and settings.openai_api_key:
        out.append({
            "provider": "openai",
            "base_url": PROVIDER_DEFAULTS["openai"]["base_url"],
            "model": PROVIDER_DEFAULTS["openai"]["model"],
            "api_key": settings.openai_api_key,
        })
    if primary["provider"] != "openrouter" and settings.openrouter_api_key:
        out.append({
            "provider": "openrouter",
            "base_url": PROVIDER_DEFAULTS["openrouter"]["base_url"],
            "model": PROVIDER_DEFAULTS["openrouter"]["model"],
            "api_key": settings.openrouter_api_key,
        })
    return out


def _retry_delay_seconds(resp: httpx.Response | None, attempt: int) -> float:
    if resp is not None:
        ra = resp.headers.get("retry-after") or resp.headers.get("x-ratelimit-reset-requests")
        if ra:
            try:
                val = float(str(ra).rstrip("s"))
                return min(max(val, 0.4), 12.0)
            except ValueError:
                pass
    base = 0.8 * (2 ** attempt)
    jitter = random.uniform(0.1, 0.5)
    return min(base + jitter, 12.0)


def _pace_request() -> None:
    global _LAST_CALL_TS
    with _PACE_LOCK:
        now = time.monotonic()
        wait = _MIN_CALL_INTERVAL_SEC - (now - _LAST_CALL_TS)
        if wait > 0:
            time.sleep(wait)
        _LAST_CALL_TS = time.monotonic()


def _call_provider(cfg: dict, body_template: dict, max_retries: int = 3) -> str:
    if not cfg.get("api_key"):
        raise LLMError("LLM is not configured")

    body = {**body_template, "model": cfg["model"]}
    last_err: Exception | None = None

    for attempt in range(max_retries + 1):
        _pace_request()
        resp: httpx.Response | None = None
        try:
            with _LLM_SEMAPHORE:
                resp = httpx.post(
                    f"{cfg['base_url']}/chat/completions",
                    json=body,
                    headers={"Authorization": f"Bearer {cfg['api_key']}"},
                    timeout=30,
                )
        except httpx.HTTPError as e:
            last_err = LLMError("Could not reach the LLM provider")
            if attempt < max_retries:
                time.sleep(_retry_delay_seconds(None, attempt))
                continue
            raise last_err from e

        if resp.status_code == 200:
            try:
                return resp.json()["choices"][0]["message"]["content"]
            except (KeyError, IndexError, ValueError) as e:
                raise LLMError("Unexpected response from the LLM provider") from e

        if resp.status_code in (429, 502, 503, 504) and attempt < max_retries:
            delay = _retry_delay_seconds(resp, attempt)
            log.warning(
                "LLM provider %s returned %s (attempt %s/%s); retrying in %.2fs",
                cfg["provider"], resp.status_code, attempt + 1, max_retries + 1, delay,
            )
            time.sleep(delay)
            last_err = LLMError(f"LLM provider returned {resp.status_code}: {resp.text[:200]}")
            continue

        raise LLMError(f"LLM provider returned {resp.status_code}: {resp.text[:200]}")

    raise last_err or LLMError("LLM provider failed after retries")


def chat_completion(
    messages: list[dict],
    *,
    json_mode: bool = False,
    temperature: float = 0.0,
    max_tokens: int = 500,
    allow_cache: bool = False,
) -> str:
    """Calls configured OpenAI-compatible LLM provider with 429 backoff, pacing, and fallback."""
    primary = resolve_llm_config()
    candidates = [primary] + _fallback_configs(primary)
    if not any(c.get("api_key") for c in candidates):
        raise LLMError("LLM is not configured")

    body_template: dict = {
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if json_mode:
        body_template["response_format"] = {"type": "json_object"}

    cache_key = None
    if allow_cache:
        cache_key = hashlib.sha256(
            json.dumps({"m": messages, "j": json_mode, "p": primary["provider"], "mod": primary["model"]}, sort_keys=True).encode()
        ).hexdigest()
        now = time.monotonic()
        with _CACHE_LOCK:
            hit = _SAFE_CACHE.get(cache_key)
            if hit and (now - hit[0]) < _SAFE_CACHE_TTL:
                _SAFE_CACHE.move_to_end(cache_key)
                return hit[1]

    last_err: LLMError | None = None
    for idx, cfg in enumerate(candidates):
        if not cfg.get("api_key"):
            continue
        try:
            content = _call_provider(cfg, body_template)
            if cache_key:
                with _CACHE_LOCK:
                    _SAFE_CACHE[cache_key] = (time.monotonic(), content)
                    _SAFE_CACHE.move_to_end(cache_key)
                    while len(_SAFE_CACHE) > _SAFE_CACHE_MAX:
                        _SAFE_CACHE.popitem(last=False)
            return content
        except LLMError as e:
            last_err = e
            if idx + 1 < len(candidates):
                log.warning("Primary LLM provider '%s' failed (%s); failing over.", cfg["provider"], e)
            continue

    raise last_err or LLMError("All configured LLM providers failed")
