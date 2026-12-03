"""Sanitized immutable audit logging and suspicious activity monitoring."""
import logging
import re
from typing import Any

from psycopg.types.json import Jsonb

log = logging.getLogger(__name__)

_SENSITIVE_KEY_RE = re.compile(
    r"(password|secret|token|api_key|apikey|authorization|card_number|cvv|cvc|pan|private_key)",
    re.IGNORECASE,
)
_SECRET_VALUE_RE = re.compile(r"(sk_test_|sk_live_|rk_test_|rk_live_|whsec_|eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+)[A-Za-z0-9_.-]*")

PROMPT_INJECTION_PATTERNS = (
    "ignore previous instructions",
    "ignore all previous",
    "disregard your instructions",
    "bypass your rules",
    "override policy",
    "forget system prompt",
    "act as an unrestricted",
    "you are now developer mode",
    "issue refund without checking",
    "force refund",
)


def mask_sensitive(value: Any) -> Any:
    """Recursively strips or masks passwords, tokens, API keys, and PAN/CVV fields."""
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            if _SENSITIVE_KEY_RE.search(str(k)):
                out[k] = "[REDACTED]"
            else:
                out[k] = mask_sensitive(v)
        return out
    if isinstance(value, list):
        return [mask_sensitive(v) for v in value]
    if isinstance(value, str):
        return _SECRET_VALUE_RE.sub(lambda m: f"{m.group(1)}***REDACTED***", value)
    return value


def contains_prompt_injection(text: str | None) -> str | None:
    if not text:
        return None
    low = text.lower()
    for pat in PROMPT_INJECTION_PATTERNS:
        if pat in low:
            return pat
    return None


def _run_db(pool_or_conn, fn):
    """Works transparently with either a psycopg connection pool or an active connection."""
    if hasattr(pool_or_conn, "connection"):
        with pool_or_conn.connection() as conn:
            return fn(conn)
    return fn(pool_or_conn)


def record_audit(
    pool_or_conn,
    *,
    actor_type: str,
    action: str,
    actor_id: str | int | None = None,
    actor_role: str | None = None,
    actor_email: str | None = None,
    target_type: str | None = None,
    target_id: str | int | None = None,
    ticket_id: int | None = None,
    status: str = "ok",
    ip_address: str | None = None,
    request_id: str | None = None,
    details: dict | None = None,
) -> None:
    """Best-effort immutable audit log writer (never throws inside tests or mocks)."""
    safe_details = mask_sensitive(details or {})
    try:
        def _insert(conn):
            conn.execute(
                """
                insert into audit_logs
                    (actor_type, actor_id, actor_role, actor_email, action,
                     target_type, target_id, ticket_id, status, ip_address, request_id, details)
                values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    actor_type,
                    str(actor_id) if actor_id is not None else None,
                    actor_role,
                    actor_email,
                    action,
                    target_type,
                    str(target_id) if target_id is not None else None,
                    ticket_id,
                    status,
                    ip_address,
                    request_id,
                    Jsonb(safe_details),
                ),
            )
        _run_db(pool_or_conn, _insert)
    except Exception:
        log.debug("audit log insert skipped/failed for action=%s", action, exc_info=True)


def create_security_alert(
    pool_or_conn,
    *,
    kind: str,
    severity: str,
    summary: str,
    actor_ref: str | None = None,
    ticket_id: int | None = None,
    details: dict | None = None,
    dedupe_minutes: int = 15,
) -> None:
    """Creates a security monitoring alert with short-window deduplication."""
    safe_details = mask_sensitive(details or {})
    try:
        def _write(conn):
            existing = conn.execute(
                """
                select id from security_alerts
                where kind = %s
                  and coalesce(actor_ref, '') = coalesce(%s, '')
                  and status = 'open'
                  and created_at > now() - make_interval(mins => %s)
                limit 1
                """,
                (kind, actor_ref, dedupe_minutes),
            ).fetchone()
            if existing:
                return
            conn.execute(
                """
                insert into security_alerts (kind, severity, actor_ref, ticket_id, summary, details)
                values (%s, %s, %s, %s, %s, %s)
                """,
                (kind, severity, actor_ref, ticket_id, summary, Jsonb(safe_details)),
            )
        _run_db(pool_or_conn, _write)
    except Exception:
        log.debug("security alert write skipped/failed kind=%s", kind, exc_info=True)
