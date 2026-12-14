from datetime import datetime, timedelta, timezone
import hmac
import jwt
from fastapi import Cookie, Depends, Header, HTTPException, status
from app.core.config import settings
from app.db.pool import pool
from app.services import audit

ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_HOURS = 2
REFRESH_TOKEN_EXPIRE_DAYS = 7


def require_internal_key(x_internal_key: str | None = Header(default=None)) -> None:
    if not settings.internal_api_key:
        raise HTTPException(status_code=503, detail="Internal API not configured")
    if not x_internal_key or not hmac.compare_digest(x_internal_key, settings.internal_api_key):
        raise HTTPException(status_code=401, detail="Unauthorized")


def create_access_token(data: dict, expires_delta: timedelta | None = None) -> str:
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + (expires_delta or timedelta(hours=ACCESS_TOKEN_EXPIRE_HOURS))
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, settings.jwt_secret, algorithm=ALGORITHM)


def create_scoped_token(data: dict, purpose: str, expires_delta: timedelta) -> str:
    to_encode = data.copy()
    to_encode.update({
        "purpose": purpose,
        "exp": datetime.now(timezone.utc) + expires_delta,
    })
    return jwt.encode(to_encode, settings.jwt_secret, algorithm=ALGORITHM)


def decode_scoped_token(token: str, expected_purpose: str) -> dict:
    payload = decode_access_token(token)
    if payload.get("purpose") != expected_purpose:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired verification token",
        )
    return payload


def decode_access_token(token: str) -> dict:
    try:
        return jwt.decode(token, settings.jwt_secret, algorithms=[ALGORITHM])
    except jwt.PyJWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )


def _extract_bearer_or_cookie(authorization: str | None, sp_access: str | None) -> str | None:
    if isinstance(authorization, str) and authorization.startswith("Bearer "):
        return authorization.removeprefix("Bearer ").strip()
    if isinstance(sp_access, str) and sp_access.strip():
        return sp_access.strip()
    return None


def get_current_staff(
    authorization: str | None = Header(default=None),
    sp_access: str | None = Cookie(default=None),
) -> dict:
    token = _extract_bearer_or_cookie(authorization, sp_access)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid authentication header",
            headers={"WWW-Authenticate": "Bearer"},
        )

    payload = decode_access_token(token)
    if payload.get("purpose"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid verification token",
        )

    user_id = payload.get("id")
    if not user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token payload")

    with pool.connection() as conn:
        user = conn.execute(
            "select id, auth_user_id, email, name, role, availability, "
            "coalesce(session_version, 1) as session_version, "
            "coalesce(is_active, true) as is_active "
            "from staff_users where id = %s",
            (user_id,),
        ).fetchone()

    if not user or not user.get("is_active", True):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account no longer exists or has been deactivated",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user_dict = dict(user)
    token_sv = payload.get("sv")
    db_sv = user_dict.get("session_version")
    if db_sv is not None and (
        (token_sv is None and int(db_sv) > 1)
        or (token_sv is not None and int(token_sv) != int(db_sv))
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session expired or revoked. Please sign in again.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user_dict


def require_roles(allowed_roles: list[str]):
    def checker(staff: dict = Depends(get_current_staff)):
        role = staff.get("role")
        if role not in allowed_roles:
            audit.record_audit(
                pool,
                actor_type="staff",
                actor_id=staff.get("id"),
                actor_role=role,
                actor_email=staff.get("email"),
                action="rbac_access_denied",
                status="denied",
                details={"required_roles": allowed_roles, "actual_role": role},
            )
            audit.create_security_alert(
                pool,
                kind="rbac_denied",
                severity="medium",
                actor_ref=staff.get("email") or f"staff:{staff.get('id')}",
                summary=f"Unauthorized endpoint access attempted by {staff.get('email') or 'staff'} (role={role})",
                details={"required_roles": allowed_roles, "actual_role": role},
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Access denied. Requires one of roles: {', '.join(allowed_roles)}",
            )
        return staff
    return checker


def require_internal_or_staff(
    x_internal_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
    sp_access: str | None = Cookie(default=None),
) -> dict:
    if isinstance(x_internal_key, str) and settings.internal_api_key and hmac.compare_digest(x_internal_key, settings.internal_api_key):
        return {"type": "internal"}
    if _extract_bearer_or_cookie(authorization, sp_access):
        user = get_current_staff(authorization, sp_access)
        return {"type": "staff", "user": user}
    raise HTTPException(status_code=401, detail="Unauthorized: provide valid X-Internal-Key or Bearer token")


def require_internal_or_admin(
    x_internal_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
    sp_access: str | None = Cookie(default=None),
) -> dict:
    if isinstance(x_internal_key, str) and settings.internal_api_key and hmac.compare_digest(x_internal_key, settings.internal_api_key):
        return {"type": "internal"}
    if _extract_bearer_or_cookie(authorization, sp_access):
        user = get_current_staff(authorization, sp_access)
        if user.get("role") == "admin":
            return {"type": "staff", "user": user}
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied. Admin role required.")
    raise HTTPException(status_code=401, detail="Unauthorized")
