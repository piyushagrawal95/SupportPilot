"""Loads settings and customer refund history from Postgres into policy Limits/CustomerHistory structs."""

from app.domain.facts import CustomerHistory, Limits
from app.services.actions import CAP_TZ

# Thresholds for "unusual activity" (Problem 8). Above these the request is held for a human.
MAX_MONEY_TICKETS_PER_24H = 3      # this request would be the 4th money request in a day
MAX_REFUNDS_PER_HOUR = 2           # a 3rd refund in an hour is not normal


def build_limits(s: dict, auto_refunded_today_cents: int, use_case: str) -> Limits:
    """Builds Limits from the settings row and today's auto-refund total.
    When auto_refunds_paused is set, daily cap becomes 0 so money actions route to approval."""
    cap = 0 if s["auto_refunds_paused"] else s["daily_cap_cents"]
    return Limits(
        auto_refund_limit_cents=s["auto_refund_limit_cents"],
        daily_cap_cents=cap,
        auto_refunded_today_cents=auto_refunded_today_cents,
        ai_enabled=s["ai_enabled"],
        watching_mode=s["watching_mode"],
        auto_mode_for_case=bool((s["auto_mode"] or {}).get(use_case, False)),
    )


def load_limits(conn, use_case: str) -> Limits:
    """Loads policy limits for use_case: 'duplicate_charge' | 'refund' | 'cancellation' | 'failed_payment'."""
    s = conn.execute(
        "select ai_enabled, watching_mode, auto_refund_limit_cents, daily_cap_cents, "
        "auto_refunds_paused, auto_mode from settings where id=1").fetchone()
    today = conn.execute(
        "select coalesce(sum(amount_cents),0) as total from actions "
        "where type='refund' and status='done' and executed_by='ai_auto' "
        "and (completed_at at time zone %s)::date = (now() at time zone %s)::date",
        (CAP_TZ, CAP_TZ)).fetchone()["total"]
    return build_limits(s, int(today), use_case)


def load_history(conn, stripe_customer_id: str) -> CustomerHistory:
    """Returns whether the customer already received an autonomous AI refund in the last 30 days."""
    recent = conn.execute(
        "select 1 from actions where type='refund' and status='done' and executed_by='ai_auto' "
        "and stripe_customer_id=%s and completed_at > now() - interval '30 days' limit 1",
        (stripe_customer_id,)).fetchone()
    return CustomerHistory(auto_refund_in_last_30_days=recent is not None)


def detect_unusual_activity(conn, stripe_customer_id: str, ticket_id: int | None = None) -> dict | None:
    """Problem 8: Unusual activity detection.

    Run ONLY before autonomous money-moving actions; never blocks no-money actions like
    cancel at period end or card update links. Checks velocity of money requests and recent refunds."""
    # (a) Many MONEY-related tickets in 24 hours. General questions, chit-chat and Stripe events
    #     (failed payment, dispute) do not count, and neither does the ticket being handled right now.
    #     Without this filter an honest customer who asked 4 product questions got blocked.
    count_24h = conn.execute(
        "select count(*) as n from tickets "
        "where stripe_customer_id = %s and created_at > now() - interval '24 hours' "
        "and source = 'chat' and use_case in ('duplicate_charge', 'refund', 'cancellation') "
        "and id <> coalesce(%s, -1)",
        (stripe_customer_id, ticket_id),
    ).fetchone()["n"]
    if count_24h >= MAX_MONEY_TICKETS_PER_24H:
        return {"unusual": True, "reason": f"High request velocity: {count_24h} other refund/cancel requests in 24 hours"}

    # (b) Several refunds issued by the system for this customer within one hour. Refunds that were
    #     only RECORDED from a Stripe webhook (executed_by='human') and failed attempts do not count.
    refund_1h = conn.execute(
        "select count(*) as n from actions "
        "where stripe_customer_id = %s and type = 'refund' and status in ('done', 'pending') "
        "and executed_by in ('ai_auto', 'ai_after_approval') and created_at > now() - interval '1 hour'",
        (stripe_customer_id,),
    ).fetchone()["n"]
    if refund_1h >= MAX_REFUNDS_PER_HOUR:
        return {"unusual": True, "reason": f"Rapid refunds: {refund_1h} refund actions in the past hour"}

    return None
