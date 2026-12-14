import hashlib
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Cookie, Depends, Header, HTTPException, Request, Response, status

from app.api.auth_helpers import (
    PBKDF2_ITERATIONS,
    AvailabilityRequest,
    ChangePasswordRequest,
    ForgotPasswordRequest,
    LoginRequest,
    RefreshRequest,
    RegisterAdminRequest,
    RegisterStaffRequest,
    ResetPasswordRequest,
    RoleUpgradeRequestIn,
    StepUpRequest,
    _DUMMY_HASH,
    _LOGIN_ATTEMPTS,
    _LOGIN_LOCK,
    _LOGIN_WINDOW_SECONDS,
    _MAX_LOGIN_ATTEMPTS,
    _MAX_LOGIN_IP_ATTEMPTS,
    _RESET_IP_MAX,
    _RESET_MAX,
    _RESET_WINDOW_SECONDS,
    _check_login_rate_limit,
    _clear_auth_cookies,
    _client_ip,
    _is_secure_request,
    _issue_session,
    _record_login_failure,
    _set_auth_cookies,
    hash_password,
    validate_password_strength,
    verify_password,
)
from app.api.auth_registration import router as registration_router
from app.core.config import settings
from app.core.security import create_scoped_token, get_current_staff
from app.db.pool import pool
from app.services import audit, emailer

router = APIRouter(prefix="/auth", tags=["auth"])
router.include_router(registration_router)


@router.post("/login")
def login(req: LoginRequest, request: Request, response: Response):
    email = req.email.strip().lower()
    client_ip = _client_ip(request)
    rate_key = f"{email}:{client_ip}"

    _check_login_rate_limit(rate_key, client_ip, email=email)

    with pool.connection() as conn:
        user = conn.execute(
            "select id, auth_user_id, email, name, role, availability, password_hash, "
            "coalesce(session_version, 1) as session_version, "
            "coalesce(is_active, true) as is_active "
            "from staff_users where lower(email) = %s",
            (email,),
        ).fetchone()

        password_ok = verify_password(user["password_hash"] if user else _DUMMY_HASH, req.password)
        if not user or not user.get("is_active", True) or not password_ok:
            _record_login_failure(rate_key, email, client_ip)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid email or password",
            )

        with _LOGIN_LOCK:
            _LOGIN_ATTEMPTS.pop(rate_key, None)

        conn.execute(
            "update staff_users set last_seen_at = now() where id = %s",
            (user["id"],),
        )
        try:
            conn.execute(
                "insert into login_attempts (rate_key, email, ip_address, success) values (%s, %s, %s, true)",
                (rate_key, email, client_ip),
            )
        except Exception:
            pass

        session_payload = _issue_session(conn, dict(user), request, response)
        audit.record_audit(
            conn,
            actor_type="staff",
            actor_id=user["id"],
            actor_role=user["role"],
            actor_email=user["email"],
            action="login",
            status="ok",
            ip_address=client_ip,
        )
        return session_payload


@router.post("/refresh")
def refresh_session(
    request: Request,
    response: Response,
    body: RefreshRequest | None = None,
    sp_refresh: str | None = Cookie(default=None),
):
    raw_refresh = (body.refresh_token if body and body.refresh_token else None) or (
        sp_refresh if isinstance(sp_refresh, str) else None
    )
    if not raw_refresh:
        raise HTTPException(status_code=401, detail="Missing refresh token")
    r_hash = hashlib.sha256(raw_refresh.encode("utf-8")).hexdigest()

    with pool.connection() as conn:
        sess = conn.execute(
            "select s.id, s.staff_user_id, s.expires_at, s.revoked_at, "
            "u.auth_user_id, u.email, u.name, u.role, u.availability, "
            "coalesce(u.session_version, 1) as session_version, "
            "coalesce(u.is_active, true) as is_active "
            "from staff_sessions s join staff_users u on u.id = s.staff_user_id "
            "where s.refresh_token_hash = %s",
            (r_hash,),
        ).fetchone()
        now = datetime.now(timezone.utc)
        if not sess or sess["revoked_at"] is not None:
            raise HTTPException(status_code=401, detail="Session expired or revoked")
        if not sess.get("is_active", True):
            raise HTTPException(status_code=401, detail="User account no longer exists or has been deactivated")
        exp = sess["expires_at"]
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        if exp < now:
            raise HTTPException(status_code=401, detail="Refresh token expired")

        conn.execute("update staff_sessions set revoked_at = now() where id = %s", (sess["id"],))
        user_dict = {
            "id": sess["staff_user_id"],
            "auth_user_id": sess["auth_user_id"],
            "email": sess["email"],
            "name": sess["name"],
            "role": sess["role"],
            "availability": sess["availability"],
            "session_version": sess["session_version"],
        }
        return _issue_session(conn, user_dict, request, response)


@router.post("/logout")
def logout(
    request: Request,
    response: Response,
    sp_refresh: str | None = Cookie(default=None),
    authorization: str | None = Header(default=None),
    sp_access: str | None = Cookie(default=None),
):
    actor = None
    try:
        actor = get_current_staff(authorization, sp_access)
    except HTTPException:
        pass

    if isinstance(sp_refresh, str) and sp_refresh.strip():
        r_hash = hashlib.sha256(sp_refresh.strip().encode("utf-8")).hexdigest()
        with pool.connection() as conn:
            conn.execute("update staff_sessions set revoked_at = now() where refresh_token_hash = %s", (r_hash,))

    if actor:
        audit.record_audit(
            pool,
            actor_type="staff",
            actor_id=actor.get("id"),
            actor_role=actor.get("role"),
            actor_email=actor.get("email"),
            action="logout",
            status="ok",
            ip_address=request.client.host if request.client else None,
        )
    _clear_auth_cookies(response)
    return {"ok": True}


@router.post("/logout-all")
def logout_all_devices(
    request: Request,
    response: Response,
    current_user: dict = Depends(get_current_staff),
):
    with pool.connection() as conn:
        conn.execute(
            "update staff_users set session_version = coalesce(session_version, 1) + 1 where id = %s",
            (current_user["id"],),
        )
        conn.execute(
            "update staff_sessions set revoked_at = now() where staff_user_id = %s and revoked_at is null",
            (current_user["id"],),
        )
        audit.record_audit(
            conn,
            actor_type="staff",
            actor_id=current_user["id"],
            actor_role=current_user["role"],
            actor_email=current_user["email"],
            action="logout_all_devices",
            status="ok",
            ip_address=request.client.host if request.client else None,
        )
    _clear_auth_cookies(response)
    return {"ok": True, "message": "Signed out from all devices."}


@router.post("/step-up")
def step_up_auth(body: StepUpRequest, current_user: dict = Depends(get_current_staff)):
    """Additional verification check for sensitive administrative actions."""
    with pool.connection() as conn:
        user = conn.execute(
            "select id, password_hash from staff_users where id = %s",
            (current_user["id"],),
        ).fetchone()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    if not body.password or not verify_password(user["password_hash"], body.password):
        raise HTTPException(status_code=401, detail="Current password required for this action")

    token = create_scoped_token({"id": current_user["id"]}, purpose="step_up", expires_delta=timedelta(minutes=5))
    return {"ok": True, "step_up_token": token, "expires_in_seconds": 300}


@router.post("/change-password")
def change_password(
    body: ChangePasswordRequest,
    request: Request,
    response: Response,
    current_user: dict = Depends(get_current_staff),
):
    validate_password_strength(body.new_password)
    with pool.connection() as conn:
        row = conn.execute("select password_hash from staff_users where id = %s", (current_user["id"],)).fetchone()
        if not row or not verify_password(row["password_hash"], body.current_password):
            raise HTTPException(status_code=401, detail="Current password is incorrect")
        new_hash = hash_password(body.new_password)
        conn.execute(
            "update staff_users set password_hash = %s, session_version = coalesce(session_version, 1) + 1 where id = %s",
            (new_hash, current_user["id"]),
        )
        conn.execute(
            "update staff_sessions set revoked_at = now() where staff_user_id = %s and revoked_at is null",
            (current_user["id"],),
        )
        audit.record_audit(
            conn,
            actor_type="staff",
            actor_id=current_user["id"],
            actor_role=current_user["role"],
            actor_email=current_user["email"],
            action="password_changed",
            status="ok",
            ip_address=request.client.host if request.client else None,
        )
    _clear_auth_cookies(response)
    return {"ok": True, "message": "Password changed and active sessions invalidated. Please log in again."}


@router.get("/me")
def get_me(current_user: dict = Depends(get_current_staff)):
    with pool.connection() as conn:
        conn.execute("update staff_users set last_seen_at = now() where id = %s", (current_user["id"],))
        user = conn.execute(
            "select id, auth_user_id, email, name, role, availability, last_seen_at "
            "from staff_users where id = %s",
            (current_user["id"],),
        ).fetchone()
        if not user:
            raise HTTPException(status_code=404, detail="User not found")
        return dict(user)


@router.post("/availability")
def set_availability(req: AvailabilityRequest, current_user: dict = Depends(get_current_staff)):
    with pool.connection() as conn:
        conn.execute(
            "update staff_users set availability = %s, last_seen_at = now() where id = %s",
            (req.availability, current_user["id"]),
        )
    return {"ok": True, "availability": req.availability}


__all__ = [
    "PBKDF2_ITERATIONS",
    "AvailabilityRequest",
    "ChangePasswordRequest",
    "ForgotPasswordRequest",
    "LoginRequest",
    "RefreshRequest",
    "RegisterAdminRequest",
    "RegisterStaffRequest",
    "ResetPasswordRequest",
    "RoleUpgradeRequestIn",
    "StepUpRequest",
    "_DUMMY_HASH",
    "_LOGIN_ATTEMPTS",
    "_LOGIN_LOCK",
    "_LOGIN_WINDOW_SECONDS",
    "_MAX_LOGIN_ATTEMPTS",
    "_MAX_LOGIN_IP_ATTEMPTS",
    "_RESET_IP_MAX",
    "_RESET_MAX",
    "_RESET_WINDOW_SECONDS",
    "_check_login_rate_limit",
    "_clear_auth_cookies",
    "_client_ip",
    "_is_secure_request",
    "_issue_session",
    "_record_login_failure",
    "_set_auth_cookies",
    "audit",
    "emailer",
    "hash_password",
    "pool",
    "router",
    "settings",
    "validate_password_strength",
    "verify_password",
]
