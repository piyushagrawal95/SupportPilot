import hashlib
import hmac
import ipaddress
import os
import secrets
import threading
import time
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
_EMAIL_LOGIN_ATTEMPTS: dict[str, list[float]] = defaultdict(list)
_LOGIN_LOCK = threading.Lock()
_RESET_MAX = 3
_RESET_IP_MAX = 10
_RESET_WINDOW_SECONDS = 900
_MAX_LOGIN_ATTEMPTS = 5
_MAX_LOGIN_IP_ATTEMPTS = 20
_MAX_LOGIN_EMAIL_ATTEMPTS = 8
_LOGIN_WINDOW_SECONDS = 300  # 5 minutes lockout window


def _auth_mod():
    from app.api import auth as auth_mod
    return auth_mod


def _normalize_ip(raw: str | None) -> str | None:
    candidate = (raw or "").strip()
    if not candidate:
        return None
    try:
        return str(ipaddress.ip_address(candidate))
    except ValueError:
        return None


def _trusted_proxy_ips() -> set[str]:
    raw = getattr(_auth_mod().settings, "trusted_proxies", "127.0.0.1,::1") or ""
    return {p.strip() for p in raw.split(",") if p.strip()}


def _is_trusted_proxy_peer(peer_ip: str) -> bool:
    if not peer_ip:
        return False
    if peer_ip in _trusted_proxy_ips():
        return True
    if os.environ.get("RENDER"):
        try:
            ip_obj = ipaddress.ip_address(peer_ip)
            return ip_obj.is_private or ip_obj.is_loopback
        except ValueError:
            return False
    return False


def _client_ip(request: Request | None) -> str:
    """Resolves the real client IP without trusting spoofable X-Forwarded-For from direct callers."""
    if request is None:
        return "unknown"
    peer = (request.client.host if request.client else "") or "unknown"
    peer_norm = _normalize_ip(peer) or peer[:128]
    if not _is_trusted_proxy_peer(peer_norm):
        return peer_norm[:128]

    xff_header = request.headers.get("x-forwarded-for") or ""
    if xff_header:
        trusted = _trusted_proxy_ips()
        hops = [h.strip() for h in xff_header.split(",") if h.strip()]
        # Walk right-to-left skipping trusted proxy hops so attacker-prepended left IPs cannot bypass limits
        for hop in reversed(hops):
            norm = _normalize_ip(hop)
            if norm is None:
                continue
            if norm in trusted:
                continue
            return norm[:128]
        for hop in reversed(hops):
            norm = _normalize_ip(hop)
            if norm is not None:
                return norm[:128]
    return peer_norm[:128]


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


def _check_login_rate_limit(rate_key: str, client_ip: str = "unknown", email: str | None = None) -> None:
    auth_mod = _auth_mod()
    norm_email = (email or (rate_key.rsplit(":", 1)[0] if ":" in rate_key else "")).strip().lower()
    now_ts = time.time()
    try:
        with auth_mod.pool.connection() as conn:
            row = conn.execute(
                """
                select
                    count(*) filter (where rate_key = %s) as key_cnt,
                    count(*) filter (where ip_address = %s) as ip_cnt,
                    count(*) filter (where lower(email) = %s) as email_cnt
                from login_attempts
                where success = false
                  and created_at > now() - make_interval(secs => %s)
                  and (rate_key = %s or ip_address = %s or lower(email) = %s)
                """,
                (rate_key, client_ip, norm_email, _LOGIN_WINDOW_SECONDS, rate_key, client_ip, norm_email),
            ).fetchone()
            if row and (
                int(row.get("key_cnt") or 0) >= _MAX_LOGIN_ATTEMPTS
                or int(row.get("ip_cnt") or 0) >= _MAX_LOGIN_IP_ATTEMPTS
                or (norm_email and int(row.get("email_cnt") or 0) >= _MAX_LOGIN_EMAIL_ATTEMPTS)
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
        recent_email = [t for t in _EMAIL_LOGIN_ATTEMPTS[norm_email] if now_ts - t < _LOGIN_WINDOW_SECONDS] if norm_email else []
        if len(recent) >= _MAX_LOGIN_ATTEMPTS or (norm_email and len(recent_email) >= _MAX_LOGIN_EMAIL_ATTEMPTS):
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many failed login attempts. Please wait 5 minutes before trying again.",
            )
        _LOGIN_ATTEMPTS[rate_key] = recent
        if norm_email:
            _EMAIL_LOGIN_ATTEMPTS[norm_email] = recent_email


def _record_login_failure(rate_key: str, email: str, client_ip: str) -> None:
    auth_mod = _auth_mod()
    norm_email = (email or "").strip().lower()
    now_ts = time.time()
    with _LOGIN_LOCK:
        _LOGIN_ATTEMPTS[rate_key].append(now_ts)
        if norm_email:
            _EMAIL_LOGIN_ATTEMPTS[norm_email].append(now_ts)
        recent_mem = [t for t in _LOGIN_ATTEMPTS[rate_key] if now_ts - t < _LOGIN_WINDOW_SECONDS]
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
