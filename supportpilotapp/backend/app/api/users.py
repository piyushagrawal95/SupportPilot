from datetime import datetime, timezone
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from app.core.security import require_roles
from app.db.pool import pool
from app.services import audit

router = APIRouter(prefix="/users", tags=["users"])

class RoleChangeIn(BaseModel):
    role: Literal["admin", "agent", "approver", "viewer"]

class RoleDecisionIn(BaseModel):
    decision: Literal["approved", "rejected"]

@router.get("/overview")
def get_users_overview(
    search: str | None = None,
    current_user: dict = Depends(require_roles(["admin"])),
):
    with pool.connection() as conn:
        # 1. Staff users
        staff = conn.execute(
            """
            select id, auth_user_id, email, name, role, availability, last_seen_at, created_at
            from staff_users
            order by id asc
            """
        ).fetchall()

        # 2. Pending role requests
        role_requests = conn.execute(
            """
            select r.id, r.staff_user_id, r.requested_role, r.reason, r.status, r.created_at,
                   u.name as staff_name, u.email as staff_email, u.role as current_role
            from role_requests r
            join staff_users u on u.id = r.staff_user_id
            where r.status = 'pending'
            order by r.created_at desc
            """
        ).fetchall()

        # 3. CloudNotes customers
        cust_query = """
            select c.id, c.email, c.stripe_customer_id, c.created_at,
                   count(t.id) as ticket_count
            from customers c
            left join tickets t on t.customer_id = c.id
        """
        params = []
        if search and search.strip():
            cust_query += " where lower(c.email) like %s or lower(coalesce(c.stripe_customer_id, '')) like %s"
            term = f"%{search.strip().lower()}%"
            params.extend([term, term])

        cust_query += " group by c.id, c.email, c.stripe_customer_id, c.created_at order by c.created_at desc limit 100"
        customers = conn.execute(cust_query, tuple(params)).fetchall()

    return {
        "staff": [dict(s) for s in staff],
        "role_requests": [dict(r) for r in role_requests],
        "customers": [dict(c) for c in customers],
        "total_staff": len(staff),
        "total_customers": len(customers),
    }

@router.put("/staff/{user_id}/role")
def update_staff_role(
    user_id: int,
    body: RoleChangeIn,
    current_user: dict = Depends(require_roles(["admin"])),
):
    if user_id == current_user["id"] and body.role != "admin":
        raise HTTPException(status_code=400, detail="Cannot demote your own admin account")

    with pool.connection() as conn:
        old_row = conn.execute("select role, email from staff_users where id = %s", (user_id,)).fetchone()
        updated = conn.execute(
            "update staff_users set role = %s, session_version = coalesce(session_version, 1) + 1 "
            "where id = %s returning id, email, name, role",
            (body.role, user_id),
        ).fetchone()
        if not updated:
            raise HTTPException(status_code=404, detail="Staff user not found")
        conn.execute(
            "update staff_sessions set revoked_at = now() where staff_user_id = %s and revoked_at is null",
            (user_id,),
        )
        audit.record_audit(
            conn,
            actor_type="staff",
            actor_id=current_user["id"],
            actor_role=current_user["role"],
            actor_email=current_user["email"],
            action="role_changed",
            target_type="staff_user",
            target_id=user_id,
            status="ok",
            details={"old_role": old_row["role"] if old_row else None, "new_role": body.role, "target_email": updated["email"]},
        )

    return {"ok": True, "staff": dict(updated)}

@router.delete("/staff/{user_id}")
def delete_staff_user(
    user_id: int,
    current_user: dict = Depends(require_roles(["admin"])),
):
    if user_id == current_user["id"]:
        raise HTTPException(status_code=400, detail="Cannot delete your own admin account")

    with pool.connection() as conn:
        deleted = conn.execute(
            "delete from staff_users where id = %s returning id, email, role",
            (user_id,),
        ).fetchone()
        if not deleted:
            raise HTTPException(status_code=404, detail="Staff user not found")
        audit.record_audit(
            conn,
            actor_type="staff",
            actor_id=current_user["id"],
            actor_role=current_user["role"],
            actor_email=current_user["email"],
            action="staff_deleted",
            target_type="staff_user",
            target_id=user_id,
            status="ok",
            details={"deleted_email": deleted["email"], "deleted_role": deleted.get("role")},
        )

    return {"ok": True, "deleted": {"id": deleted["id"], "email": deleted["email"]}}

@router.post("/role-requests/{request_id}/decide")
def decide_role_request(
    request_id: int,
    body: RoleDecisionIn,
    current_user: dict = Depends(require_roles(["admin"])),
):
    now = datetime.now(timezone.utc)
    with pool.connection() as conn:
        req = conn.execute(
            "select * from role_requests where id = %s for update",
            (request_id,),
        ).fetchone()
        if not req:
            raise HTTPException(status_code=404, detail="Role request not found")
        if req["status"] != "pending":
            raise HTTPException(status_code=400, detail=f"Request is already {req['status']}")

        # If approved, update staff user role and invalidate existing sessions
        if body.decision == "approved":
            conn.execute(
                "update staff_users set role = %s, session_version = coalesce(session_version, 1) + 1 where id = %s",
                (req["requested_role"], req["staff_user_id"]),
            )
            conn.execute(
                "update staff_sessions set revoked_at = now() where staff_user_id = %s and revoked_at is null",
                (req["staff_user_id"],),
            )

        conn.execute(
            "update role_requests set status = %s, decided_at = %s, decided_by = %s where id = %s",
            (body.decision, now, current_user["id"], request_id),
        )
        audit.record_audit(
            conn,
            actor_type="staff",
            actor_id=current_user["id"],
            actor_role=current_user["role"],
            actor_email=current_user["email"],
            action=f"role_upgrade_{body.decision}",
            target_type="role_request",
            target_id=request_id,
            status="ok",
            details={"staff_user_id": req["staff_user_id"], "requested_role": req["requested_role"]},
        )

    return {"ok": True, "decision": body.decision}
