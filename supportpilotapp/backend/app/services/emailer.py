"""Outbox-backed email sender supporting configurable providers (log | maileroo).
Deduplicates by dedupe_key and never raises exceptions to the caller on delivery failure."""
import logging

import httpx
from psycopg.types.json import Jsonb

from app.core.config import settings

log = logging.getLogger(__name__)

MAX_EMAIL_ATTEMPTS = 5
STALE_SENDING_SECONDS = 120


class EmailError(Exception):
    """Raised when the email provider rejects or fails to send an email."""


def _send_log(to_email: str, subject: str, text: str) -> None:
    """Dev/test provider: logs email details instead of sending."""
    log.info("EMAIL (not sent, log provider) to=%s subject=%s", to_email, subject)


def _send_maileroo(to_email: str, subject: str, text: str) -> None:
    if not settings.maileroo_api_key or not settings.email_from:
        raise EmailError("Maileroo is not configured")
    from_addr = settings.email_from if "@" in settings.email_from else f"support@{settings.email_from}"
    body = {
        "from": {"address": from_addr, "display_name": settings.email_from_name},
        "to": [{"address": to_email}],
        "subject": subject,
        "plain": text,
    }
    try:
        r = httpx.post(
            f"{settings.maileroo_base_url}/emails",
            json=body,
            headers={"X-Api-Key": settings.maileroo_api_key},
            timeout=8,
        )
    except httpx.HTTPError as e:
        raise EmailError("Could not reach Maileroo") from e
    if r.status_code != 200:
        raise EmailError(f"Maileroo returned {r.status_code}: {r.text[:200]}")
    try:
        ok = r.json().get("success", True)
    except ValueError:
        ok = True
    if not ok:
        raise EmailError(f"Maileroo rejected the email: {r.text[:200]}")


PROVIDERS = {"log": _send_log, "maileroo": _send_maileroo}


def _deliver_claimed(pool, row_id: int, dedupe_key: str, to_email: str, subject: str, text: str,
                     ticket_id: int | None, provider: str) -> str:
    error = None
    send = PROVIDERS.get(provider)
    try:
        if send is None:
            raise EmailError(f"Unknown email provider: {provider}")
        send(to_email, subject, text)
    except EmailError as e:
        error = str(e)

    with pool.connection() as conn:
        if error is None:
            conn.execute(
                "update email_outbox set status='sent', sent_at=now(), updated_at=now(), error=null where id=%s",
                (row_id,),
            )
        else:
            conn.execute(
                "update email_outbox set status='failed', error=%s, updated_at=now() where id=%s",
                (error, row_id),
            )
            if ticket_id is not None:
                conn.execute(
                    "insert into ticket_events (ticket_id, kind, actor, data) values (%s, 'email_failed', 'system', %s)",
                    (ticket_id, Jsonb({"dedupe_key": dedupe_key, "to_email": to_email, "subject": subject, "error": error})),
                )
    if error:
        log.error("EMAIL DELIVERY FAILED for %s (to=%s, ticket_id=%s): %s", dedupe_key, to_email, ticket_id, error)
        return "failed"
    return "sent"


def send_once(pool, *, dedupe_key: str, to_email: str, subject: str, text: str,
              ticket_id: int | None = None) -> str:
    """Returns 'sent' | 'already_sent' | 'failed'; never raises to the caller.
    Order: (1) upsert outbox row  (2) claim 'sending' (or recover stale lease)  (3) deliver  (4) record result."""
    provider = settings.email_provider
    try:
        with pool.connection() as conn:
            conn.execute(
                "insert into email_outbox (dedupe_key, ticket_id, to_email, subject, body, provider, updated_at) "
                "values (%s, %s, %s, %s, %s, %s, now()) on conflict (dedupe_key) do nothing",
                (dedupe_key, ticket_id, to_email, subject, text, provider),
            )
            claimed = conn.execute(
                "update email_outbox set status='sending', attempts=attempts+1, updated_at=now() "
                "where dedupe_key=%s and attempts < %s and ("
                "  status in ('pending','failed') "
                "  or (status='sending' and coalesce(updated_at, created_at) < now() - make_interval(secs => %s))"
                ") returning id",
                (dedupe_key, MAX_EMAIL_ATTEMPTS, STALE_SENDING_SECONDS),
            ).fetchone()
        if claimed is None:
            return "already_sent"

        return _deliver_claimed(pool, claimed["id"], dedupe_key, to_email, subject, text, ticket_id, provider)
    except Exception:
        log.exception("email step crashed for %s", dedupe_key)
        return "failed"


def recover_stale_emails(pool, limit: int = 20) -> int:
    """Recovers and retries outbox emails left in stale 'sending' (e.g. after server restart) or retryable 'failed' state."""
    provider = settings.email_provider
    retried = 0
    try:
        with pool.connection() as conn:
            rows = conn.execute(
                "update email_outbox set status='sending', attempts=attempts+1, updated_at=now() "
                "where id in ("
                "  select id from email_outbox "
                "  where attempts < %s and ("
                "    (status='sending' and coalesce(updated_at, created_at) < now() - make_interval(secs => %s)) "
                "    or (status='failed' and coalesce(updated_at, created_at) < now() - interval '60 seconds')"
                "  ) "
                "  order by created_at asc limit %s "
                "  for update skip locked"
                ") returning id, dedupe_key, ticket_id, to_email, subject, body",
                (MAX_EMAIL_ATTEMPTS, STALE_SENDING_SECONDS, limit),
            ).fetchall()
        for r in rows:
            _deliver_claimed(
                pool,
                r["id"],
                r["dedupe_key"],
                r["to_email"],
                r["subject"],
                r["body"],
                r.get("ticket_id"),
                provider,
            )
            retried += 1
    except Exception:
        log.exception("Failed recovering stale outbox emails")
    return retried
