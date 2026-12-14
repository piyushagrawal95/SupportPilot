from typing import Literal
import stripe
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.core.config import settings
from app.core.security import get_current_staff, require_roles
from app.db.pool import pool
from app.services import audit

router = APIRouter(prefix="/security", tags=["security"])


class ResolveAlertIn(BaseModel):
    status: Literal["reviewed", "resolved"] = "resolved"
    resolution_note: str = Field(min_length=2, max_length=500)


@router.get("/audit-logs")
def list_audit_logs(
    action: str | None = None,
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=100, le=500),
    _: dict = Depends(require_roles(["admin", "approver", "viewer"])),
):
    filters = ["1=1"]
    params: list = []
    if action and action != "all":
        filters.append("action = %s")
        params.append(action)
    if status_filter and status_filter != "all":
        filters.append("status = %s")
        params.append(status_filter)

    where_sql = " and ".join(filters)
    with pool.connection() as conn:
        rows = conn.execute(
            f"""
            select id, actor_type, actor_id, actor_role, actor_email, action,
                   target_type, target_id, ticket_id, status, ip_address, request_id,
                   details, created_at
            from audit_logs
            where {where_sql}
            order by created_at desc, id desc
            limit %s
            """,
            (*params, limit),
        ).fetchall()
    return {"logs": [audit.mask_sensitive(dict(r)) for r in rows]}


@router.get("/alerts")
def list_security_alerts(
    status_filter: str | None = Query(default="all", alias="status"),
    limit: int = Query(default=100, le=500),
    _: dict = Depends(require_roles(["admin", "approver", "viewer"])),
):
    filters = ["1=1"]
    params: list = []
    if status_filter and status_filter != "all":
        filters.append("sa.status = %s")
        params.append(status_filter)
    where_sql = " and ".join(filters)

    with pool.connection() as conn:
        rows = conn.execute(
            f"""
            select sa.*, su.name as reviewed_by_name
            from security_alerts sa
            left join staff_users su on sa.reviewed_by = su.id
            where {where_sql}
            order by
                case sa.status when 'open' then 0 when 'reviewed' then 1 else 2 end,
                sa.created_at desc
            limit %s
            """,
            (*params, limit),
        ).fetchall()
        open_cnt = conn.execute(
            "select count(*) as cnt from security_alerts where status = 'open'"
        ).fetchone()["cnt"]
    return {"open_count": open_cnt, "alerts": [audit.mask_sensitive(dict(r)) for r in rows]}


@router.post("/alerts/{alert_id}/resolve")
def resolve_security_alert(
    alert_id: int,
    body: ResolveAlertIn,
    current_user: dict = Depends(require_roles(["admin"])),
):
    with pool.connection() as conn:
        updated = conn.execute(
            """
            update security_alerts
            set status = %s, reviewed_by = %s, reviewed_at = now(), resolution_note = %s
            where id = %s
            returning *
            """,
            (body.status, current_user["id"], body.resolution_note.strip(), alert_id),
        ).fetchone()
        if not updated:
            raise HTTPException(status_code=404, detail="Security alert not found")

        audit.record_audit(
            conn,
            actor_type="staff",
            actor_id=current_user["id"],
            actor_role=current_user["role"],
            actor_email=current_user["email"],
            action="security_alert_resolved",
            target_type="security_alert",
            target_id=alert_id,
            ticket_id=updated.get("ticket_id"),
            status="ok",
            details={"new_status": body.status, "note": body.resolution_note.strip()},
        )
    return {"ok": True, "alert": dict(updated)}


@router.get("/health")
def system_health(_: dict = Depends(require_roles(["admin"]))):
    db_ok = True
    webhook_stats = {"processed": 0, "failed": 0, "pending": 0}
    open_alerts = 0
    settings_row = None

    try:
        with pool.connection() as conn:
            conn.execute("select 1").fetchone()
            for r in conn.execute(
                "select status, count(*) as cnt from stripe_events group by status"
            ).fetchall():
                st = (r["status"] or "pending").lower()
                if st in webhook_stats:
                    webhook_stats[st] = int(r["cnt"])
            open_alerts = int(
                conn.execute("select count(*) as cnt from security_alerts where status = 'open'").fetchone()["cnt"]
            )
            settings_row = conn.execute(
                "select ai_enabled, watching_mode, auto_refunds_paused, auto_refund_limit_cents, daily_cap_cents from settings where id = 1"
            ).fetchone()
    except Exception:
        db_ok = False

    stripe_ok = False
    stripe_err = None
    try:
        stripe.Account.retrieve()
        stripe_ok = True
    except Exception:
        stripe_err = "Payment provider check failed"

    return {
        "database_ok": db_ok,
        "stripe_ok": stripe_ok,
        "stripe_mode": "test" if settings.stripe_secret_key.startswith(("sk_test_", "rk_test_")) else "live",
        "stripe_error": stripe_err,
        "webhooks": webhook_stats,
        "open_security_alerts": open_alerts,
        "governance": dict(settings_row) if settings_row else {},
    }
