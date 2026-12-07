import hashlib
import secrets
import threading
import time
import hmac
from collections import defaultdict
from typing import Literal

from fastapi import HTTPException, Request, Response, status
from pydantic import BaseModel, EmailStr, Field

from app.core.security import (
    ACCESS_TOKEN_EXPIRE_HOURS,
    REFRESH_TOKEN_EXPIRE_DAYS,
    create_access_token,
)

PBKDF2_ITERATIONS = 600000

_LOGIN_ATTEMPTS: dict[str, list[float]] = defaultdict(list)
_LOGIN_LOCK = threading.Lock()
_RESET_MAX = 3
_RESET_IP_MAX = 10
_RESET_WINDOW_SECONDS = 900
_MAX_LOGIN_ATTEMPTS = 5
_MAX_LOGIN_IP_ATTEMPTS = 20
_LOGIN_WINDOW_SECONDS = 300  # 5 minutes lockout window


def _auth_mod():
    from app.api import auth as auth_mod
    return auth_mod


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
    auth_mod = _auth_mod()
    now_ts = time.time()
    try:
        with auth_mod.pool.connection() as conn:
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
    auth_mod = _auth_mod()
    with _LOGIN_LOCK:
        _LOGIN_ATTEMPTS[rate_key].append(time.time())
        recent_mem = [t for t in _LOGIN_ATTEMPTS[rate_key] if time.time() - t < _LOGIN_WINDOW_SECONDS]
        mem_cnt = len(recent_mem)

    db_cnt = mem_cnt
    try:
        with auth_mod.pool.connection() as conn:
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

    auth_mod.audit.record_audit(
        auth_mod.pool,
        actor_type="staff",
        actor_email=email,
        action="login_failed",
        status="failed",
        ip_address=client_ip,
        details={"attempt_count": db_cnt},
    )
    if db_cnt >= 3:
        auth_mod.audit.create_security_alert(
            auth_mod.pool,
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
