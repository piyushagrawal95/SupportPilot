import threading
import time
from collections import defaultdict

from fastapi import HTTPException, status

from app.db import pool

AI_BURST_LIMIT = 10
AI_BURST_WINDOW_SECONDS = 60
AI_FREE_DAILY_LIMIT = 25
AI_DAILY_WINDOW_SECONDS = 86400

_ai_history: dict[str, list[float]] = defaultdict(list)
_ai_lock = threading.Lock()
_last_mem_cleanup_ts = 0.0
_last_db_cleanup_ts = 0.0


def _should_prune_db(now: float) -> bool:
    global _last_db_cleanup_ts
    with _ai_lock:
        if now - _last_db_cleanup_ts >= AI_BURST_WINDOW_SECONDS:
            _last_db_cleanup_ts = now
            return True
        return False


def check_ai_rate_limit(user_id: str, *, pro: bool = False, kind: str = "ai") -> None:
    """Enforces per-user burst (10/min) and Free-tier daily (25/24h) AI Copilot limits."""
    uid = str(user_id)
    now = time.time()
    try:
        should_prune = _should_prune_db(now)
        with pool.connection() as conn:
            if should_prune:
                conn.execute(
                    "delete from ai_rate_limits where created_at < now() - make_interval(secs => %s)",
                    (AI_DAILY_WINDOW_SECONDS * 2,),
                )
            burst_cnt = conn.execute(
                "select count(*) as n from ai_rate_limits "
                "where user_id = %s and created_at > now() - make_interval(secs => %s)",
                (uid, AI_BURST_WINDOW_SECONDS),
            ).fetchone()["n"]
            if burst_cnt >= AI_BURST_LIMIT:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=(
                        f"AI Copilot rate limit exceeded: maximum {AI_BURST_LIMIT} requests per minute allowed. "
                        "Please wait a moment."
                    ),
                )

            if not pro:
                daily_cnt = conn.execute(
                    "select count(*) as n from ai_rate_limits "
                    "where user_id = %s and created_at > now() - make_interval(secs => %s)",
                    (uid, AI_DAILY_WINDOW_SECONDS),
                ).fetchone()["n"]
                if daily_cnt >= AI_FREE_DAILY_LIMIT:
                    raise HTTPException(
                        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                        detail=(
                            f"Free plan AI Copilot daily limit reached ({AI_FREE_DAILY_LIMIT} requests per 24 hours). "
                            "Upgrade to CloudNotes Pro for unlimited daily AI Copilot usage."
                        ),
                    )

            conn.execute(
                "insert into ai_rate_limits (user_id, kind) values (%s, %s)",
                (uid, kind),
            )
            return
    except HTTPException:
        raise
    except Exception:
        # Fallback to bounded in-memory limiter if DB pool is unavailable
        pass

    global _last_mem_cleanup_ts
    burst_cutoff = now - AI_BURST_WINDOW_SECONDS
    daily_cutoff = now - AI_DAILY_WINDOW_SECONDS
    with _ai_lock:
        if now - _last_mem_cleanup_ts > AI_BURST_WINDOW_SECONDS:
            stale = [
                k for k, ts_list in _ai_history.items()
                if not any(t > daily_cutoff for t in ts_list)
            ]
            for k in stale:
                _ai_history.pop(k, None)
            _last_mem_cleanup_ts = now

        recent_daily = [t for t in _ai_history[uid] if t > daily_cutoff]
        recent_burst = [t for t in recent_daily if t > burst_cutoff]
        if len(recent_burst) >= AI_BURST_LIMIT:
            _ai_history[uid] = recent_daily
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=(
                    f"AI Copilot rate limit exceeded: maximum {AI_BURST_LIMIT} requests per minute allowed. "
                    "Please wait a moment."
                ),
            )
        if not pro and len(recent_daily) >= AI_FREE_DAILY_LIMIT:
            _ai_history[uid] = recent_daily
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=(
                    f"Free plan AI Copilot daily limit reached ({AI_FREE_DAILY_LIMIT} requests per 24 hours). "
                    "Upgrade to CloudNotes Pro for unlimited daily AI Copilot usage."
                ),
            )
        recent_daily.append(now)
        _ai_history[uid] = recent_daily
