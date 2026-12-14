import hashlib
import hmac
import secrets
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response, status

from app.api.auth_helpers import (
    _RESET_IP_MAX,
    _RESET_MAX,
    _RESET_WINDOW_SECONDS,
    ForgotPasswordRequest,
    RegisterAdminRequest,
    RegisterStaffRequest,
    ResetPasswordRequest,
    RoleUpgradeRequestIn,
    _auth_mod,
    _client_ip,
    _issue_session,
    hash_password,
    validate_password_strength,
)
from app.core.security import create_access_token, decode_access_token, get_current_staff

router = APIRouter()


@router.post("/register-admin")
def register_admin(
    req: RegisterAdminRequest,
    authorization: str | None = Header(default=None),
    x_internal_key: str | None = Header(default=None, alias="X-Internal-Key"),
):
    auth_mod = _auth_mod()
    email = req.email.strip().lower()
    name = req.name.strip()
    pw_hash = hash_password(req.password)
    now = datetime.now(timezone.utc)

    with auth_mod.pool.connection() as conn:
        admin_count_row = conn.execute("select count(*) as cnt from staff_users where role = 'admin'").fetchone()
        admin_count = admin_count_row["cnt"] if admin_count_row else 0

        if admin_count == 0:
            if not x_internal_key or not hmac.compare_digest(x_internal_key, auth_mod.settings.internal_api_key):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Public admin bootstrap is disabled. Use scripts/setup_staff.py or provide a valid internal key.",
                )
        else:
            if not authorization or not authorization.startswith("Bearer "):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Admin bootstrap is closed. Only existing administrators can register new admins.",
                )
            token = authorization.removeprefix("Bearer ").strip()
            payload = decode_access_token(token)
            if payload.get("purpose"):
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Invalid verification token",
                )
            caller_id = payload.get("id")
            caller = conn.execute(
                "select id, role, coalesce(is_active, true) as is_active, "
                "coalesce(session_version, 1) as session_version "
                "from staff_users where id = %s",
                (caller_id,),
            ).fetchone()
            if not caller or not caller.get("is_active", True):
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="User account no longer exists or has been deactivated",
                )
            token_sv = payload.get("sv")
            db_sv = caller.get("session_version")
            if db_sv is not None and (
                (token_sv is None and int(db_sv) > 1)
                or (token_sv is not None and int(token_sv) != int(db_sv))
            ):
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Session expired or revoked. Please sign in again.",
                )
            if caller["role"] != "admin":
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Admin privilege required to register additional admin accounts.",
                )

        existing = conn.execute(
            "select id from staff_users where lower(email) = %s",
            (email,),
        ).fetchone()
        if existing:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="An account with this email already exists")

        validate_password_strength(req.password)
        auth_id = uuid.uuid4()
        row = conn.execute(
            """
            insert into staff_users (auth_user_id, email, name, role, availability, password_hash, last_seen_at)
            values (%s, %s, %s, 'admin', 'available', %s, %s)
            returning id, auth_user_id
            """,
            (auth_id, email, name, pw_hash, now),
        ).fetchone()
        user_id = row["id"]
        auth_user_id = str(row["auth_user_id"])

        token = create_access_token({
            "id": user_id,
            "auth_user_id": auth_user_id,
            "email": email,
            "name": name,
            "role": "admin",
            "availability": "available",
            "sv": 1,
        })
        auth_mod.audit.record_audit(
            conn,
            actor_type="staff",
            actor_id=user_id,
            actor_role="admin",
            actor_email=email,
            action="admin_registered",
            status="ok",
        )
        return {
            "token": token,
            "user": {
                "id": user_id,
                "email": email,
                "name": name,
                "role": "admin",
                "availability": "available",
            },
        }


@router.post("/register-staff")
def register_staff(req: RegisterStaffRequest, request: Request, response: Response):
    """Invite-only staff registration. Requires a valid, single-use, unexpired admin invitation."""
    auth_mod = _auth_mod()
    email = req.email.strip().lower()
    name = req.name.strip()
    client_ip = request.client.host if request.client else "unknown"
    raw_invite = (req.invite_token or "").strip()

    if not raw_invite:
        auth_mod.audit.record_audit(
            auth_mod.pool,
            actor_type="anonymous",
            actor_email=email,
            action="staff_registration_blocked",
            status="denied",
            ip_address=client_ip,
            details={"reason": "missing_invitation_token"},
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Public staff registration is disabled. Please use an admin-issued invitation link.",
        )

    validate_password_strength(req.password)
    pw_hash = hash_password(req.password)
    invite_hash = hashlib.sha256(raw_invite.encode("utf-8")).hexdigest()
    now = datetime.now(timezone.utc)

    with auth_mod.pool.connection() as conn:
        inv = conn.execute(
            "select id, email, role, expires_at, used_at, revoked_at "
            "from staff_invitations where token_hash = %s for update",
            (invite_hash,),
        ).fetchone()

        if not inv:
            auth_mod.audit.record_audit(
                conn,
                actor_type="anonymous",
                actor_email=email,
                action="staff_registration_blocked",
                status="denied",
                ip_address=client_ip,
                details={"reason": "invalid_invitation_token"},
            )
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid staff invitation token")

        if inv["revoked_at"] is not None:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This staff invitation has been revoked")
        if inv["used_at"] is not None:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This staff invitation has already been used")

        exp = inv["expires_at"]
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        if exp < now:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This staff invitation has expired")

        if inv["email"].strip().lower() != email:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="This invitation was issued for a different email address",
            )

        existing = conn.execute(
            "select id from staff_users where lower(email) = %s",
            (email,),
        ).fetchone()
        if existing:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="An account with this email already exists")

        # Role is enforced strictly from the admin-issued invitation, never from request payload
        assigned_role = inv["role"]
        auth_id = uuid.uuid4()
        row = conn.execute(
            """
            insert into staff_users (auth_user_id, email, name, role, availability, password_hash, last_seen_at, is_active)
            values (%s, %s, %s, %s, 'away', %s, %s, true)
            returning id, auth_user_id
            """,
            (auth_id, email, name, assigned_role, pw_hash, now),
        ).fetchone()
        user_id = row["id"]
        auth_user_id = str(row["auth_user_id"])

        claimed = conn.execute(
            "update staff_invitations set used_at = now(), used_by = %s "
            "where id = %s and used_at is null and revoked_at is null and expires_at >= now() "
            "returning id",
            (user_id, inv["id"]),
        ).fetchone()
        if not claimed:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This staff invitation is no longer valid")

        auth_mod.audit.record_audit(
            conn,
            actor_type="staff",
            actor_id=user_id,
            actor_role=assigned_role,
            actor_email=email,
            action="staff_registered_via_invite",
            target_type="staff_invitation",
            target_id=inv["id"],
            status="ok",
            ip_address=client_ip,
            details={"assigned_role": assigned_role},
        )
        return _issue_session(
            conn,
            {
                "id": user_id,
                "auth_user_id": auth_user_id,
                "email": email,
                "name": name,
                "role": assigned_role,
                "availability": "away",
                "session_version": 1,
            },
            request,
            response,
        )


@router.post("/role-request")
def request_role_upgrade(
    req: RoleUpgradeRequestIn,
    current_user: dict = Depends(get_current_staff),
):
    auth_mod = _auth_mod()
    if current_user["role"] == "admin":
        raise HTTPException(status_code=400, detail="You are already an Administrator")
    if current_user["role"] == req.requested_role:
        raise HTTPException(status_code=400, detail=f"You already have the {req.requested_role} role")

    with auth_mod.pool.connection() as conn:
        pending = conn.execute(
            "select id from role_requests where staff_user_id = %s and status = 'pending'",
            (current_user["id"],),
        ).fetchone()
        if pending:
            raise HTTPException(status_code=400, detail="You already have a pending role upgrade request under review")

        row = conn.execute(
            """
            insert into role_requests (staff_user_id, requested_role, reason)
            values (%s, %s, %s)
            returning id, requested_role, reason, status, created_at
            """,
            (current_user["id"], req.requested_role, req.reason),
        ).fetchone()
    return {"ok": True, "request": dict(row)}


@router.get("/my-role-requests")
def get_my_role_requests(current_user: dict = Depends(get_current_staff)):
    auth_mod = _auth_mod()
    with auth_mod.pool.connection() as conn:
        rows = conn.execute(
            """
            select id, requested_role, reason, status, created_at, decided_at
            from role_requests
            where staff_user_id = %s
            order by created_at desc
            """,
            (current_user["id"],),
        ).fetchall()
    return {"requests": [dict(r) for r in rows]}


@router.post("/forgot-password")
def forgot_password(req: ForgotPasswordRequest, request: Request):
    auth_mod = _auth_mod()
    email = req.email.strip().lower()
    client_ip = _client_ip(request)
    generic = {"ok": True, "message": "If this email is registered, a password reset link has been dispatched."}

    raw_token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    email_job = None

    with auth_mod.pool.connection() as conn:
        counts = conn.execute(
            """
            select
                count(*) filter (where email = %s) as email_cnt,
                count(*) filter (where ip_address = %s) as ip_cnt
            from password_reset_attempts
            where created_at > now() - make_interval(secs => %s)
              and (email = %s or ip_address = %s)
            """,
            (email, client_ip, _RESET_WINDOW_SECONDS, email, client_ip),
        ).fetchone()
        conn.execute(
            "insert into password_reset_attempts (email, ip_address) values (%s, %s)",
            (email, client_ip),
        )
        email_cnt = int((counts or {}).get("email_cnt") or 0)
        ip_cnt = int((counts or {}).get("ip_cnt") or 0)
        if email_cnt >= _RESET_MAX or ip_cnt >= _RESET_IP_MAX:
            return generic

        user = conn.execute("select id, email, name from staff_users where lower(email) = %s", (email,)).fetchone()
        if user:
            conn.execute(
                "update staff_users set reset_token_hash = %s, "
                "reset_token_expires_at = now() + interval '1 hour' where id = %s",
                (token_hash, user["id"]),
            )
            reset_link = f"{auth_mod.settings.frontend_url}/reset-password?token={raw_token}"
            email_job = {
                "dedupe_key": f"staff_reset:{user['id']}:{int(datetime.now(timezone.utc).timestamp())}",
                "to_email": user["email"],
                "subject": "SupportPilot Staff Password Reset Request",
                "text": (
                    f"Hello {user['name'] or 'Staff'},\n\nA password reset was requested for your SupportPilot account.\n"
                    f"Click the link below to set a new password:\n{reset_link}\n\n"
                    "This link will expire in 1 hour. If you did not request this, please ignore this email."
                ),
            }

    if email_job:
        auth_mod.emailer.send_once(auth_mod.pool, **email_job)
    return generic


@router.post("/reset-password")
def reset_password(req: ResetPasswordRequest):
    auth_mod = _auth_mod()
    raw_token = req.token.strip()
    if not raw_token:
        raise HTTPException(status_code=400, detail="Missing reset token")

    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    now = datetime.now(timezone.utc)

    with auth_mod.pool.connection() as conn:
        user = conn.execute(
            "select id, email, role from staff_users where reset_token_hash = %s and reset_token_expires_at > %s",
            (token_hash, now),
        ).fetchone()
        if not user:
            raise HTTPException(status_code=400, detail="Invalid or expired reset token")

        validate_password_strength(req.new_password)
        new_hash = hash_password(req.new_password)
        conn.execute(
            "update staff_users set password_hash = %s, reset_token_hash = null, reset_token_expires_at = null, "
            "session_version = coalesce(session_version, 1) + 1 where id = %s",
            (new_hash, user["id"]),
        )
        conn.execute(
            "update staff_sessions set revoked_at = now() where staff_user_id = %s and revoked_at is null",
            (user["id"],),
        )
        auth_mod.audit.record_audit(
            conn,
            actor_type="staff",
            actor_id=user["id"],
            actor_role=user.get("role"),
            actor_email=user.get("email"),
            action="password_reset",
            status="ok",
        )

    return {"ok": True, "message": "Password reset successfully. Please log in with your new password."}
