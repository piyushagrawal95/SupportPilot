from typing import Literal
from fastapi import APIRouter, Depends, Query
from app.core.security import get_current_staff
from app.db.pool import pool
from app.services.actions import CAP_TZ

router = APIRouter(prefix="/overview", tags=["overview"])


def _range_clause(col: str, range_key: str) -> tuple[str, tuple]:
    if range_key == "today":
        return f"({col} at time zone %s)::date = (now() at time zone %s)::date", (CAP_TZ, CAP_TZ)
    if range_key == "7d":
        return f"{col} >= now() - interval '7 days'", ()
    if range_key == "30d":
        return f"{col} >= now() - interval '30 days'", ()
    return "1=1", ()


@router.get("")
def get_overview(
    range_key: Literal["today", "7d", "30d", "all"] = Query(default="today", alias="range"),
    _: dict = Depends(get_current_staff),
):
    t_clause, t_params = _range_clause("created_at", range_key)
    u_clause, u_params = _range_clause("updated_at", range_key)
    a_clause, a_params = _range_clause("completed_at", range_key)

    with pool.connection() as conn:
        tickets_today = conn.execute(
            "select count(*) as count from tickets "
            "where (created_at at time zone %s)::date = (now() at time zone %s)::date",
            (CAP_TZ, CAP_TZ),
        ).fetchone()["count"]

        tickets_in_range = conn.execute(
            f"select count(*) as count from tickets where {t_clause}",
            t_params,
        ).fetchone()["count"]

        resolved_by_ai_today = conn.execute(
            "select count(*) as count from tickets "
            "where status = 'resolved_by_ai' and (updated_at at time zone %s)::date = (now() at time zone %s)::date",
            (CAP_TZ, CAP_TZ),
        ).fetchone()["count"]

        resolved_by_ai_in_range = conn.execute(
            f"select count(*) as count from tickets where status = 'resolved_by_ai' and {u_clause}",
            u_params,
        ).fetchone()["count"]

        status_rows = conn.execute(
            "select status, count(*) as count from tickets group by status"
        ).fetchall()
        status_map = {r["status"]: int(r["count"]) for r in status_rows}
        total_tickets = sum(status_map.values())

        resolved_by_ai_total = status_map.get("resolved_by_ai", 0)
        waiting_for_approval = status_map.get("waiting_for_approval", 0)
        waiting_for_agent = status_map.get("waiting_for_agent", 0)
        needs_human = status_map.get("needs_human", 0)
        waiting_for_customer = status_map.get("waiting_for_customer", 0)
        open_raw = status_map.get("open", 0)
        closed_tickets = status_map.get("closed", 0)
        open_tickets = total_tickets - resolved_by_ai_total - closed_tickets

        refunded_today_cents = conn.execute(
            "select coalesce(sum(amount_cents), 0) as total from actions "
            "where type = 'refund' and status = 'done' and executed_by = 'ai_auto' "
            "and (completed_at at time zone %s)::date = (now() at time zone %s)::date",
            (CAP_TZ, CAP_TZ),
        ).fetchone()["total"]

        refunded_in_range_cents = conn.execute(
            f"select coalesce(sum(amount_cents), 0) as total from actions "
            f"where type = 'refund' and status = 'done' and executed_by = 'ai_auto' and {a_clause}",
            a_params,
        ).fetchone()["total"]

        settings = conn.execute(
            "select ai_enabled, watching_mode, auto_refunds_paused, auto_refund_limit_cents, daily_cap_cents "
            "from settings where id = 1"
        ).fetchone()

        recent_tickets = conn.execute(
            "select t.id, t.source, t.use_case, t.status, t.created_at, t.customer_ref, "
            "c.email as customer_email, su.name as agent_name "
            "from tickets t "
            "left join customers c on t.customer_id = c.id "
            "left join staff_users su on t.assigned_agent_id = su.id "
            "order by t.created_at desc limit 8"
        ).fetchall()

        available_agents = conn.execute(
            "select id, name, email, role, availability from staff_users "
            "where availability = 'available' and last_seen_at is not null "
            "and last_seen_at > now() - interval '90 seconds'"
        ).fetchall()

        return {
            "range": range_key,
            "tickets_today": tickets_today,
            "tickets_in_range": tickets_in_range,
            "resolved_by_ai_today": resolved_by_ai_today,
            "resolved_by_ai_in_range": resolved_by_ai_in_range,
            "resolved_by_ai_total": resolved_by_ai_total,
            "waiting_for_approval": waiting_for_approval,
            "waiting_for_agent": waiting_for_agent,
            "needs_human": needs_human,
            "waiting_for_customer": waiting_for_customer,
            "open_raw": open_raw,
            "closed_tickets": closed_tickets,
            "total_tickets": total_tickets,
            "open_tickets": open_tickets,
            "refunded_today_cents": int(refunded_today_cents),
            "refunded_today_dollars": round(int(refunded_today_cents) / 100, 2),
            "refunded_in_range_dollars": round(int(refunded_in_range_cents) / 100, 2),
            "daily_cap_cents": settings["daily_cap_cents"],
            "daily_cap_dollars": round(settings["daily_cap_cents"] / 100, 2),
            "ai_enabled": settings["ai_enabled"],
            "watching_mode": settings["watching_mode"],
            "auto_refunds_paused": settings["auto_refunds_paused"],
            "auto_refund_limit_dollars": round(settings["auto_refund_limit_cents"] / 100, 2),
            "recent_tickets": [dict(r) for r in recent_tickets],
            "available_agents": [dict(a) for a in available_agents],
        }
