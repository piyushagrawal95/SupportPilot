import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Literal
import httpx
import stripe
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, EmailStr, Field
from app.core.config import settings as app_settings
from app.core.security import get_current_staff, require_roles
from app.db.pool import pool
from app.services import actions, audit, emailer

router = APIRouter(prefix="/users", tags=["users"])

class RoleChangeIn(BaseModel):
    role: Literal["admin", "agent", "approver", "viewer"]

class RoleDecisionIn(BaseModel):
    decision: Literal["approved", "rejected"]

class StaffInviteIn(BaseModel):
    email: EmailStr
    role: Literal["agent", "approver", "admin", "viewer"] = "agent"
    expires_hours: int = Field(default=48, ge=1, le=168)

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

def remove_staff_member(conn, user_id: int, current_user: dict) -> dict:
    """Safely detach FK references, delete a staff user, and record an audit log entry."""
    if user_id == current_user["id"]:
        raise HTTPException(status_code=400, detail="Cannot delete your own admin account")

    # Detach nullable foreign-key references so deleting historical/assigned staff never hits ForeignKeyViolation
    conn.execute(
        "update tickets set assigned_agent_id = null, "
        "status = case when status = 'waiting_for_agent' then 'needs_human' else status end, "
        "updated_at = now() where assigned_agent_id = %s",
        (user_id,),
    )
    conn.execute("update approvals set decided_by = null where decided_by = %s", (user_id,))
    conn.execute("update role_requests set decided_by = null where decided_by = %s", (user_id,))
    conn.execute("update security_alerts set reviewed_by = null where reviewed_by = %s", (user_id,))
    conn.execute("update staff_invitations set invited_by = null where invited_by = %s", (user_id,))
    conn.execute("update staff_invitations set used_by = null where used_by = %s", (user_id,))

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
    return {"id": deleted["id"], "email": deleted["email"]}


@router.delete("/staff/{user_id}")
def delete_staff_user(
    user_id: int,
    current_user: dict = Depends(require_roles(["admin"])),
):
    if user_id == current_user["id"]:
        raise HTTPException(status_code=400, detail="Cannot delete your own admin account")

    with pool.connection() as conn:
        deleted = remove_staff_member(conn, user_id, current_user)

    return {"ok": True, "deleted": deleted}


def _supabase_admin_headers(sb_key: str) -> dict[str, str]:
    """Build headers for Supabase GoTrue Admin API supporting both sb_secret_* and legacy JWT keys."""
    if sb_key.startswith("sb_secret_"):
        return {"apikey": sb_key}
    return {"Authorization": f"Bearer {sb_key}", "apikey": sb_key}


def _delete_supabase_auth_user(cloudnotes_user_id: str | None, email: str | None = None) -> bool:
    """Revoke customer login in Supabase Auth via Admin API when configured. Returns True if revoked."""
    sb_url = (app_settings.supabase_url or "").strip().rstrip("/")
    if sb_url.endswith("/auth/v1"):
        sb_url = sb_url[:-8]
    sb_key = (app_settings.supabase_service_role_key or "").strip()
    if (not cloudnotes_user_id and not email) or not sb_url or not sb_key:
        return False

    headers = _supabase_admin_headers(sb_key)
    deleted_any = False

    if cloudnotes_user_id:
        try:
            resp = httpx.delete(
                f"{sb_url}/auth/v1/admin/users/{cloudnotes_user_id}",
                headers=headers,
                timeout=15.0,
            )
        except httpx.HTTPError as exc:
            raise HTTPException(
                status_code=502,
                detail="Failed to revoke customer login in Supabase Auth. Please retry.",
            ) from exc

        if resp.status_code in (200, 204):
            deleted_any = True
        elif resp.status_code != 404:
            raise HTTPException(
                status_code=502,
                detail=f"Supabase Auth admin delete failed ({resp.status_code}). Customer record was kept.",
            )

    # Always verify Supabase Admin reachability when 404 occurred, and delete any matching email users
    if email and not deleted_any:
        try:
            list_resp = httpx.get(
                f"{sb_url}/auth/v1/admin/users",
                params={"filter": email, "per_page": 200},
                headers=headers,
                timeout=15.0,
            )
        except httpx.HTTPError as exc:
            raise HTTPException(
                status_code=502,
                detail="Failed to query Supabase Auth admin endpoint. Please retry.",
            ) from exc

        if list_resp.status_code != 200:
            raise HTTPException(
                status_code=502,
                detail=f"Supabase Auth admin check failed ({list_resp.status_code}). Verify SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY.",
            )

        users_list = (list_resp.json() or {}).get("users") or []
        email_lower = email.strip().lower()
        matched_ids = [
            u["id"] for u in users_list
            if isinstance(u, dict) and u.get("id") and (u.get("email") or "").strip().lower() == email_lower
        ]
        # Fallback if filtered query returned nothing (some GoTrue versions match substring on different fields)
        if not matched_ids:
            try:
                all_resp = httpx.get(
                    f"{sb_url}/auth/v1/admin/users",
                    params={"page": 1, "per_page": 1000},
                    headers=headers,
                    timeout=15.0,
                )
                if all_resp.status_code == 200:
                    all_users = (all_resp.json() or {}).get("users") or []
                    matched_ids = [
                        u["id"] for u in all_users
                        if isinstance(u, dict) and u.get("id") and (u.get("email") or "").strip().lower() == email_lower
                    ]
            except httpx.HTTPError:
                pass

        for mid in matched_ids:
            d_resp = httpx.delete(
                f"{sb_url}/auth/v1/admin/users/{mid}",
                headers=headers,
                timeout=15.0,
            )
            if d_resp.status_code not in (200, 204, 404):
                raise HTTPException(
                    status_code=502,
                    detail=f"Supabase Auth delete by email failed ({d_resp.status_code}).",
                )
            deleted_any = True

        # Admin endpoint returned 200 and user wasn't found by UUID or email (already absent)
        return True

    return deleted_any


@router.get("/customers/{customer_id}")
def get_customer_details(
    customer_id: int,
    _: dict = Depends(get_current_staff),
):
    """Returns verified customer profile, live Stripe subscription/payments, and related tickets for staff."""
    with pool.connection() as conn:
        customer = conn.execute(
            "select id, cloudnotes_user_id, email, stripe_customer_id, created_at "
            "from customers where id = %s",
            (customer_id,),
        ).fetchone()
        if not customer:
            raise HTTPException(status_code=404, detail="Customer user not found")

        uid = str(customer["cloudnotes_user_id"]) if customer.get("cloudnotes_user_id") else None
        tickets = conn.execute(
            """
            select t.id, t.source, t.use_case, t.status, t.handoff_reason, t.created_at, t.updated_at,
                   su.name as agent_name,
                   (select content from messages m where m.ticket_id = t.id order by m.id desc limit 1) as last_message
            from tickets t
            left join staff_users su on t.assigned_agent_id = su.id
            where t.customer_id = %s or (%s is not null and t.customer_ref = %s)
            order by t.updated_at desc, t.id desc
            limit 25
            """,
            (customer_id, uid, uid),
        ).fetchall()

    scid = customer.get("stripe_customer_id")
    subscription = {
        "subscribed": False,
        "plan": "Free Tier",
        "price": "$0 / month",
        "status": "none",
        "cancel_at_period_end": False,
        "period_end_ts": None,
    }
    payments = []
    stripe_error = None

    if scid:
        try:
            sub_state = actions.verify_subscription_state(scid)
            if sub_state:
                st = sub_state.get("status") or "none"
                is_active = st in ("active", "trialing", "past_due")
                subscription = {
                    "subscribed": is_active,
                    "plan": "CloudNotes Pro (Past Due)" if st == "past_due" else ("CloudNotes Pro" if is_active else "Free Tier"),
                    "price": "$20 / month" if is_active else "$0 / month",
                    "status": st,
                    "cancel_at_period_end": bool(sub_state.get("cancel_at_period_end", False)),
                    "period_end_ts": sub_state.get("period_end_ts"),
                }
            charges = stripe.Charge.list(customer=scid, limit=10)
            for ch in (charges.data or []):
                payments.append({
                    "id": getattr(ch, "id", None),
                    "amount_cents": getattr(ch, "amount", 0) or 0,
                    "refunded_cents": getattr(ch, "amount_refunded", 0) or 0,
                    "currency": (getattr(ch, "currency", "usd") or "usd").upper(),
                    "status": getattr(ch, "status", None),
                    "paid": bool(getattr(ch, "paid", False)),
                    "disputed": bool(getattr(ch, "disputed", False)),
                    "created": getattr(ch, "created", None),
                })
        except stripe.StripeError as exc:
            stripe_error = str(exc)

    return {
        "customer": {
            "id": customer["id"],
            "cloudnotes_user_id": uid,
            "email": customer.get("email"),
            "stripe_customer_id": scid,
            "created_at": customer.get("created_at"),
        },
        "subscription": subscription,
        "payments": payments,
        "tickets": [dict(t) for t in tickets],
        "stripe_error": stripe_error,
    }


@router.delete("/customers/{customer_id}")
def delete_customer_user(
    customer_id: int,
    current_user: dict = Depends(require_roles(["admin"])),
):
    """Remove a CloudNotes customer record (and revoke Supabase Auth login when configured)."""
    with pool.connection() as conn:
        customer = conn.execute(
            "select id, email, stripe_customer_id, cloudnotes_user_id from customers where id = %s",
            (customer_id,),
        ).fetchone()
        if not customer:
            raise HTTPException(status_code=404, detail="Customer user not found")

    uid = str(customer["cloudnotes_user_id"]) if customer.get("cloudnotes_user_id") else None
    cust_email = customer.get("email")
    # Revoke Supabase Auth account outside DB connection & before local deletion so failures fail closed.
    supabase_auth_deleted = _delete_supabase_auth_user(uid, cust_email)

    with pool.connection() as conn:
        conn.execute(
            "update tickets set customer_id = null, updated_at = now() where customer_id = %s",
            (customer_id,),
        )
        if uid:
            notes_tbl = conn.execute("select to_regclass('public.notes') as reg").fetchone()
            if notes_tbl and notes_tbl.get("reg"):
                conn.execute("delete from notes where user_id = %s::uuid", (uid,))
            rl_tbl = conn.execute(
                "select to_regclass('public.chat_rate_limits') as reg, "
                "to_regclass('public.ai_rate_limits') as ai_reg, "
                "to_regclass('public.user_devices') as dev_reg"
            ).fetchone()
            if rl_tbl and rl_tbl.get("reg"):
                conn.execute("delete from chat_rate_limits where user_id = %s", (uid,))
            if rl_tbl and rl_tbl.get("ai_reg"):
                conn.execute("delete from ai_rate_limits where user_id = %s", (uid,))
            if rl_tbl and rl_tbl.get("dev_reg"):
                conn.execute("delete from user_devices where user_id = %s::uuid", (uid,))

        deleted = conn.execute(
            "delete from customers where id = %s returning id, email, stripe_customer_id",
            (customer_id,),
        ).fetchone()
        if not deleted:
            raise HTTPException(status_code=404, detail="Customer user not found")

        audit.record_audit(
            conn,
            actor_type="staff",
            actor_id=current_user["id"],
            actor_role=current_user["role"],
            actor_email=current_user["email"],
            action="customer_deleted",
            target_type="customer",
            target_id=customer_id,
            status="ok",
            details={
                "deleted_email": deleted.get("email"),
                "stripe_customer_id": deleted.get("stripe_customer_id"),
                "supabase_auth_deleted": supabase_auth_deleted,
            },
        )

    warning = (
        None
        if supabase_auth_deleted
        else "Removed from SupportPilot DB only. Set SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY on the backend to also delete the CloudNotes login."
    )
    return {
        "ok": True,
        "deleted": {"id": deleted["id"], "email": deleted.get("email")},
        "supabase_auth_deleted": supabase_auth_deleted,
        "warning": warning,
    }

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


@router.get("/invitations")
def list_staff_invitations(_: dict = Depends(require_roles(["admin"]))):
    with pool.connection() as conn:
        rows = conn.execute(
            """
            select i.id, i.email, i.role, i.expires_at, i.used_at, i.revoked_at, i.created_at,
                   inviter.email as invited_by_email,
                   used_user.email as used_by_email
            from staff_invitations i
            left join staff_users inviter on inviter.id = i.invited_by
            left join staff_users used_user on used_user.id = i.used_by
            order by i.created_at desc
            limit 100
            """
        ).fetchall()
    return {"invitations": [dict(r) for r in rows]}


@router.post("/invitations")
def create_staff_invitation(
    body: StaffInviteIn,
    current_user: dict = Depends(require_roles(["admin"])),
):
    email = body.email.strip().lower()
    raw_token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    expires_at = datetime.now(timezone.utc) + timedelta(hours=body.expires_hours)

    with pool.connection() as conn:
        existing = conn.execute("select id from staff_users where lower(email) = %s", (email,)).fetchone()
        if existing:
            raise HTTPException(status_code=409, detail="A staff account with this email already exists")

        conn.execute(
            "update staff_invitations set revoked_at = now() "
            "where lower(email) = %s and used_at is null and revoked_at is null",
            (email,),
        )
        inv = conn.execute(
            """
            insert into staff_invitations (email, role, token_hash, invited_by, expires_at)
            values (%s, %s, %s, %s, %s)
            returning id, email, role, expires_at, created_at
            """,
            (email, body.role, token_hash, current_user["id"], expires_at),
        ).fetchone()
        audit.record_audit(
            conn,
            actor_type="staff",
            actor_id=current_user["id"],
            actor_role=current_user["role"],
            actor_email=current_user["email"],
            action="staff_invitation_created",
            target_type="staff_invitation",
            target_id=inv["id"],
            status="ok",
            details={"invited_email": email, "role": body.role, "expires_hours": body.expires_hours},
        )

    invite_url = f"{app_settings.frontend_url.rstrip('/')}/?invite={raw_token}"
    emailer.send_once(
        pool,
        dedupe_key=f"staff_invite:{inv['id']}",
        to_email=email,
        subject="Your SupportPilot Staff Invitation",
        text=(
            f"Hello,\n\nYou have been invited by {current_user.get('email')} to join SupportPilot with role '{body.role}'.\n"
            f"Accept your single-use invitation (expires in {body.expires_hours} hours):\n{invite_url}\n\n"
            "SupportPilot Operations"
        ),
    )
    return {"ok": True, "invitation": dict(inv), "invite_token": raw_token, "invite_url": invite_url}


@router.delete("/invitations/{invite_id}")
def revoke_staff_invitation(
    invite_id: int,
    current_user: dict = Depends(require_roles(["admin"])),
):
    with pool.connection() as conn:
        row = conn.execute(
            "update staff_invitations set revoked_at = now() "
            "where id = %s and used_at is null and revoked_at is null "
            "returning id, email, role",
            (invite_id,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Active unused invitation not found")
        audit.record_audit(
            conn,
            actor_type="staff",
            actor_id=current_user["id"],
            actor_role=current_user["role"],
            actor_email=current_user["email"],
            action="staff_invitation_revoked",
            target_type="staff_invitation",
            target_id=invite_id,
            status="ok",
            details={"invited_email": row["email"], "role": row["role"]},
        )
    return {"ok": True, "revoked_id": invite_id}
