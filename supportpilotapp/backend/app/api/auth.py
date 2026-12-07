import hashlib
import hmac
import secrets
import threading
import time
import uuid
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Cookie, Depends, Header, HTTPException, Request, Response, status
from pydantic import BaseModel, EmailStr, Field

from app.core.config import settings
from app.core.security import (
    ACCESS_TOKEN_EXPIRE_HOURS,
    REFRESH_TOKEN_EXPIRE_DAYS,
    create_access_token,
    create_scoped_token,
    decode_access_token,
    get_current_staff,
)
from app.db.pool import pool
from app.services import audit, emailer

router = APIRouter(prefix="/auth", tags=["auth"])

PBKDF2_ITERATIONS = 600000

_LOGIN_ATTEMPTS: dict[str, list[float]] = defaultdict(list)
_LOGIN_LOCK = threading.Lock()
_RESET_MAX = 3
_RESET_IP_MAX = 10
_RESET_WINDOW_SECONDS = 900
_MAX_LOGIN_ATTEMPTS = 5
_MAX_LOGIN_IP_ATTEMPTS = 20
_LOGIN_WINDOW_SECONDS = 300  # 5 minutes lockout window


def _client_ip(request: Request | None) -> str:
    if request is None:
        return "unknown"
    xff = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    if xff:
        return xff[:128]
    return request.client.host if request.client else "unknown"


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class StepUpRequest(BaseModel):
    password: str | None = None


class RefreshRequest(BaseModel):
    refresh_token: str | None = None


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str


class RegisterAdminRequest(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    email: EmailStr
    password: str = Field(min_length=6, max_length=100)


class RegisterStaffRequest(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    email: EmailStr
    password: str = Field(min_length=8, max_length=100)
    invite_token: str | None = Field(default=None, max_length=256)


class RoleUpgradeRequestIn(BaseModel):
    requested_role: Literal["approver", "admin", "viewer"]
    reason: str | None = Field(default=None, max_length=500)


class AvailabilityRequest(BaseModel):
    availability: Literal["available", "away"]


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str
    new_password: str


def validate_password_strength(password: str) -> None:
    """Enforce >=8 chars, at least 1 uppercase letter, and at least 1 special character."""
    if (
        len(password) < 8
        or not any(c.isupper() for c in password)
        or not any(not c.isalnum() for c in password)
    ):
        raise HTTPException(
            status_code=400,
            detail="Password must be at least 8 characters and include at least 1 uppercase letter and 1 special character.",
        )


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    key = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), PBKDF2_ITERATIONS).hex()
    return f"pbkdf2:sha256:{PBKDF2_ITERATIONS}${salt}${key}"


def verify_password(stored: str | None, provided: str) -> bool:
    if not stored:
        return False
    try:
        parts = stored.split("$")
        if len(parts) == 3 and parts[0].startswith("pbkdf2:sha256:"):
            iters = int(parts[0].split(":")[2])
            salt = parts[1]
            expected_hex = parts[2]
            computed_hex = hashlib.pbkdf2_hmac("sha256", provided.encode("utf-8"), salt.encode("utf-8"), iters).hex()
            return hmac.compare_digest(computed_hex, expected_hex)
        elif len(parts) == 4 and parts[0] == "pbkdf2:sha256":
            iters = int(parts[1])
            salt = parts[2]
            expected_hex = parts[3]
            computed_hex = hashlib.pbkdf2_hmac("sha256", provided.encode("utf-8"), salt.encode("utf-8"), iters).hex()
            return hmac.compare_digest(computed_hex, expected_hex)
        return False
    except Exception:
        return False


_DUMMY_HASH = hash_password("not-a-real-password-for-timing-only")


def _is_secure_request(request: Request | None) -> bool:
    if not request:
        return False
    host = (request.url.hostname or "").lower()
    if host in ("localhost", "127.0.0.1"):
        return request.url.scheme == "https"
    return request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"


def _set_auth_cookies(response: Response | None, request: Request | None, access_token: str, refresh_token: str | None) -> None:
    if response is None:
        return
    secure = _is_secure_request(request)
    response.set_cookie(
        key="sp_access",
        value=access_token,
        httponly=True,
        secure=secure,
        samesite="lax",
        max_age=ACCESS_TOKEN_EXPIRE_HOURS * 3600,
        path="/",
    )
    if refresh_token:
        response.set_cookie(
            key="sp_refresh",
            value=refresh_token,
            httponly=True,
            secure=secure,
            samesite="lax",
            max_age=REFRESH_TOKEN_EXPIRE_DAYS * 86400,
            path="/api/auth",
        )


def _clear_auth_cookies(response: Response | None) -> None:
    if response is None:
        return
    response.delete_cookie("sp_access", path="/")
    response.delete_cookie("sp_refresh", path="/api/auth")


def _check_login_rate_limit(rate_key: str, client_ip: str = "unknown") -> None:
    now_ts = time.time()
    try:
        with pool.connection() as conn:
            row = conn.execute(
                """
                select
                    count(*) filter (where rate_key = %s) as key_cnt,
                    count(*) filter (where ip_address = %s) as ip_cnt
                from login_attempts
                where success = false
                  and created_at > now() - make_interval(secs => %s)
                  and (rate_key = %s or ip_address = %s)
                """,
                (rate_key, client_ip, _LOGIN_WINDOW_SECONDS, rate_key, client_ip),
            ).fetchone()
            if row and (
                int(row.get("key_cnt") or 0) >= _MAX_LOGIN_ATTEMPTS
                or int(row.get("ip_cnt") or 0) >= _MAX_LOGIN_IP_ATTEMPTS
            ):
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Too many failed login attempts. Please wait 5 minutes before trying again.",
                )
    except HTTPException:
        raise
    except Exception:
        pass

    with _LOGIN_LOCK:
        recent = [t for t in _LOGIN_ATTEMPTS[rate_key] if now_ts - t < _LOGIN_WINDOW_SECONDS]
        if len(recent) >= _MAX_LOGIN_ATTEMPTS:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many failed login attempts. Please wait 5 minutes before trying again.",
            )
        _LOGIN_ATTEMPTS[rate_key] = recent


def _record_login_failure(rate_key: str, email: str, client_ip: str) -> None:
    with _LOGIN_LOCK:
        _LOGIN_ATTEMPTS[rate_key].append(time.time())
        recent_mem = [t for t in _LOGIN_ATTEMPTS[rate_key] if time.time() - t < _LOGIN_WINDOW_SECONDS]
        mem_cnt = len(recent_mem)

    db_cnt = mem_cnt
    try:
        with pool.connection() as conn:
            conn.execute(
                "insert into login_attempts (rate_key, email, ip_address, success) values (%s, %s, %s, false)",
                (rate_key, email, client_ip),
            )
            row = conn.execute(
                "select count(*) as cnt from login_attempts "
                "where rate_key = %s and success = false and created_at > now() - interval '10 minutes'",
                (rate_key,),
            ).fetchone()
            if row:
                db_cnt = max(db_cnt, int(row["cnt"]))
    except Exception:
        pass

    audit.record_audit(
        pool,
        actor_type="staff",
        actor_email=email,
        action="login_failed",
        status="failed",
        ip_address=client_ip,
        details={"attempt_count": db_cnt},
    )
    if db_cnt >= 3:
        audit.create_security_alert(
            pool,
            kind="brute_force_login",
            severity="high" if db_cnt >= 5 else "medium",
            actor_ref=email,
            summary=f"Multiple failed staff login attempts ({db_cnt}) for {email}",
            details={"email": email, "ip_address": client_ip, "recent_failures": db_cnt},
        )


def _issue_session(conn, user: dict, request: Request | None, response: Response | None) -> dict:
    sv = int(user.get("session_version") or 1)
    access_token = create_access_token({
        "id": user["id"],
        "auth_user_id": str(user["auth_user_id"]),
        "email": user["email"],
        "name": user["name"] or user["email"],
        "role": user["role"],
        "availability": user["availability"],
        "sv": sv,
    })

    raw_refresh = secrets.token_urlsafe(36)
    refresh_hash = hashlib.sha256(raw_refresh.encode("utf-8")).hexdigest()
    ua = (request.headers.get("user-agent")[:250] if request and request.headers.get("user-agent") else None)
    ip = (request.client.host if request and request.client else None)
    try:
        conn.execute(
            """
            insert into staff_sessions (staff_user_id, refresh_token_hash, user_agent, ip_address, expires_at)
            values (%s, %s, %s, %s, now() + interval '7 days')
            """,
            (user["id"], refresh_hash, ua, ip),
        )
    except Exception:
        pass

    _set_auth_cookies(response, request, access_token, raw_refresh)
    return {
        "token": access_token,
        "refresh_token": raw_refresh,
        "user": {
            "id": user["id"],
            "email": user["email"],
            "name": user["name"] or user["email"],
            "role": user["role"],
            "availability": user["availability"],
        },
    }


@router.post("/login")
def login(req: LoginRequest, request: Request, response: Response):
    email = req.email.strip().lower()
    client_ip = _client_ip(request)
    rate_key = f"{email}:{client_ip}"

    _check_login_rate_limit(rate_key, client_ip)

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
            "coalesce(u.session_version, 1) as session_version "
            "from staff_sessions s join staff_users u on u.id = s.staff_user_id "
            "where s.refresh_token_hash = %s",
            (r_hash,),
        ).fetchone()
        now = datetime.now(timezone.utc)
        if not sess or sess["revoked_at"] is not None:
            raise HTTPException(status_code=401, detail="Session expired or revoked")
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


@router.post("/register-admin")
def register_admin(
    req: RegisterAdminRequest,
    authorization: str | None = Header(default=None),
    x_internal_key: str | None = Header(default=None, alias="X-Internal-Key"),
):
    email = req.email.strip().lower()
    name = req.name.strip()
    pw_hash = hash_password(req.password)
    now = datetime.now(timezone.utc)

    with pool.connection() as conn:
        admin_count_row = conn.execute("select count(*) as cnt from staff_users where role = 'admin'").fetchone()
        admin_count = admin_count_row["cnt"] if admin_count_row else 0

        if admin_count == 0:
            if not x_internal_key or not hmac.compare_digest(x_internal_key, settings.internal_api_key):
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
            token = authorization.removeprefix("Bearer ")
            payload = decode_access_token(token)
            caller_id = payload.get("id")
            caller = conn.execute(
                "select id, role from staff_users where id = %s",
                (caller_id,),
            ).fetchone()
            if not caller or caller["role"] != "admin":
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
        audit.record_audit(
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
    email = req.email.strip().lower()
    name = req.name.strip()
    client_ip = request.client.host if request.client else "unknown"
    raw_invite = (req.invite_token or "").strip()

    if not raw_invite:
        audit.record_audit(
            pool,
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

    with pool.connection() as conn:
        inv = conn.execute(
            "select id, email, role, expires_at, used_at, revoked_at "
            "from staff_invitations where token_hash = %s for update",
            (invite_hash,),
        ).fetchone()

        if not inv:
            audit.record_audit(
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

        audit.record_audit(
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
    if current_user["role"] == "admin":
        raise HTTPException(status_code=400, detail="You are already an Administrator")
    if current_user["role"] == req.requested_role:
        raise HTTPException(status_code=400, detail=f"You already have the {req.requested_role} role")

    with pool.connection() as conn:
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
    with pool.connection() as conn:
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


@router.post("/forgot-password")
def forgot_password(req: ForgotPasswordRequest, request: Request):
    email = req.email.strip().lower()
    client_ip = _client_ip(request)
    generic = {"ok": True, "message": "If this email is registered, a password reset link has been dispatched."}

    raw_token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    email_job = None

    with pool.connection() as conn:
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
            reset_link = f"{settings.frontend_url}/reset-password?token={raw_token}"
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
        emailer.send_once(pool, **email_job)
    return generic


@router.post("/reset-password")
def reset_password(req: ResetPasswordRequest):
    raw_token = req.token.strip()
    if not raw_token:
        raise HTTPException(status_code=400, detail="Missing reset token")

    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    now = datetime.now(timezone.utc)

    with pool.connection() as conn:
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
        audit.record_audit(
            conn,
            actor_type="staff",
            actor_id=user["id"],
            actor_role=user.get("role"),
            actor_email=user.get("email"),
            action="password_reset",
            status="ok",
        )

    return {"ok": True, "message": "Password reset successfully. Please log in with your new password."}
