"""DB se settings aur customer ka record padh ke policy ke liye limits/CustomerHistory banata hai"""

from app.domain.facts import CustomerHistory, Limits
from app.services.actions import CAP_TZ

# Unusual activity ke thresholds (yahin se badlo, code mein kahin aur nahi)
UNUSUAL_TICKETS_24H = 6   # pehle 3 tha, normal customer ke liye bahut kam tha
UNUSUAL_REFUNDS_1H = 2    # 1 ghante mein itne ya zyada refund actions = unusual


def build_limits(s: dict, auto_refunded_today_cents: int, use_case: str) -> Limits:
    """settings ki row + aaj ka hisaab -> Limits.
    Agar daily cap lag chuka hai (auto_refunds_paused), to cap 0 maante hain: koi bhi
    paise wala auto refund DAILY_CAP me atak ke approval me jayega, jab tak admin wapas na chalaye."""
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
    """use_case: 'duplicate_charge' | 'refund' | 'cancellation' | 'failed_payment' (settings.auto_mode ki keys)."""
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
    """Kya is customer ko pichle 30 din me AI ne khud refund diya hai? (ek auto refund per 30 din)"""
    recent = conn.execute(
        "select 1 from actions where type='refund' and status='done' and executed_by='ai_auto' "
        "and stripe_customer_id=%s and completed_at > now() - interval '30 days' limit 1",
        (stripe_customer_id,)).fetchone()
    return CustomerHistory(auto_refund_in_last_30_days=recent is not None)


def detect_unusual_activity(conn, stripe_customer_id: str, ticket_id: int | None = None) -> dict | None:
    """Problem 8: unusual activity detection.

    Ye check SIRF tab chalna chahiye jab AI khud paisa hilane wala ho (orchestrator me wahin lagta hai).
    Cancel at period end ya card link jaise no-money actions ko ye kabhi nahi rokta.

    Do cheezein dekhta hai:
      1. Pichle 24 ghante me bahut saare chat tickets (current ticket ginti me nahi,
         Stripe webhook tickets bhi nahi, kyunki wo customer ne khud nahi banaye).
      2. Pichle 1 ghante me bahut saare asli refund actions (failed wale nahi ginte).

    Kuch mila to {"unusual": True, "reason": ...} lautata hai, warna None."""
    count_24h = conn.execute(
        "select count(*) as n from tickets "
        "where stripe_customer_id = %s and source = 'chat' "
        "and created_at > now() - interval '24 hours' "
        "and (%s::bigint is null or id <> %s::bigint)",
        (stripe_customer_id, ticket_id, ticket_id),
    ).fetchone()["n"]
    if count_24h >= UNUSUAL_TICKETS_24H:
        return {
            "unusual": True,
            "reason": f"High ticket velocity: {count_24h} other chat tickets in the last 24 hours",
        }

    refund_1h = conn.execute(
        "select count(*) as n from actions "
        "where stripe_customer_id = %s and type = 'refund' "
        "and status in ('pending', 'done') "
        "and created_at > now() - interval '1 hour'",
        (stripe_customer_id,),
    ).fetchone()["n"]
    if refund_1h >= UNUSUAL_REFUNDS_1H:
        return {
            "unusual": True,
            "reason": f"Rapid refunds: {refund_1h} refund actions in the past hour",
        }

    return None