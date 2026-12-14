import hashlib
import logging
import threading
import time
from collections import OrderedDict

import httpx
import jwt
from fastapi import Header, HTTPException

from app.config import settings

log = logging.getLogger(__name__)

_TOKEN_CACHE_TTL_SECONDS = 30.0
_TOKEN_CACHE_MAX = 512
_JWKS_CACHE_TTL_SECONDS = 300.0

_CACHE_LOCK = threading.Lock()
_TOKEN_CACHE: OrderedDict[str, tuple[float, dict]] = OrderedDict()
_JWKS_CACHE: tuple[float, dict] | None = None


def clear_auth_caches() -> None:
    global _JWKS_CACHE
    with _CACHE_LOCK:
        _TOKEN_CACHE.clear()
        _JWKS_CACHE = None


def _token_key(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _get_cached_user(token: str) -> dict | None:
    key = _token_key(token)
    now = time.time()
    with _CACHE_LOCK:
        entry = _TOKEN_CACHE.get(key)
        if not entry:
            return None
        expires_at, user = entry
        if now >= expires_at:
            _TOKEN_CACHE.pop(key, None)
            return None
        _TOKEN_CACHE.move_to_end(key)
        return dict(user)


def _set_cached_user(token: str, user: dict, token_exp: float | None = None) -> None:
    now = time.time()
    ttl = _TOKEN_CACHE_TTL_SECONDS
    if token_exp is not None:
        remaining = float(token_exp) - now
        if remaining <= 0:
            return
        ttl = min(ttl, remaining)
    key = _token_key(token)
    with _CACHE_LOCK:
        _TOKEN_CACHE[key] = (now + ttl, dict(user))
        _TOKEN_CACHE.move_to_end(key)
        while len(_TOKEN_CACHE) > _TOKEN_CACHE_MAX:
            _TOKEN_CACHE.popitem(last=False)


async def _get_jwks_keys() -> dict[str, jwt.PyJWK]:
    global _JWKS_CACHE
    now = time.time()
    with _CACHE_LOCK:
        if _JWKS_CACHE is not None and now < _JWKS_CACHE[0]:
            return _JWKS_CACHE[1]

    jwks_url = f"{settings.supabase_url.rstrip('/')}/auth/v1/.well-known/jwks.json"
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            r = await client.get(jwks_url, headers={"apikey": settings.supabase_anon_key})
        if r.status_code != 200:
            return {}
        data = r.json()
        keys_by_kid: dict[str, jwt.PyJWK] = {}
        for raw_key in data.get("keys") or []:
            kid = raw_key.get("kid")
            if kid:
                keys_by_kid[kid] = jwt.PyJWK.from_dict(raw_key)
        with _CACHE_LOCK:
            _JWKS_CACHE = (now + _JWKS_CACHE_TTL_SECONDS, keys_by_kid)
        return keys_by_kid
    except Exception:
        log.debug("Failed to fetch Supabase JWKS; falling back if needed", exc_info=True)
        return {}


async def _verify_jwt_locally(token: str) -> dict | None:
    """Attempts local cryptographic JWT verification via JWT secret (HS256) or cached JWKS.

    Returns user dict on verified success, raises 401 on definitive invalid/expired tokens,
    or returns None if no local verification key is available (so HTTP fallback can run).
    """
    try:
        header = jwt.get_unverified_header(token)
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid or expired token")

    alg = str(header.get("alg") or "")
    payload = None

    if alg.startswith("HS") and settings.supabase_jwt_secret:
        try:
            payload = jwt.decode(
                token,
                settings.supabase_jwt_secret,
                algorithms=[alg],
                options={"verify_aud": False},
            )
        except jwt.InvalidTokenError:
            raise HTTPException(status_code=401, detail="Invalid or expired token")
    elif alg and not alg.startswith("HS"):
        keys = await _get_jwks_keys()
        kid = header.get("kid")
        jwk_obj = keys.get(kid) if kid else (next(iter(keys.values()), None) if len(keys) == 1 else None)
        if jwk_obj is not None:
            try:
                payload = jwt.decode(
                    token,
                    jwk_obj.key,
                    algorithms=[alg],
                    options={"verify_aud": False},
                )
            except jwt.InvalidTokenError:
                raise HTTPException(status_code=401, detail="Invalid or expired token")

    if payload is None:
        return None

    sub = payload.get("sub")
    if not sub:
        return None
    email = payload.get("email") or payload.get("phone") or ""
    user = {"id": str(sub), "email": str(email)}
    _set_cached_user(token, user, token_exp=payload.get("exp"))
    return user


async def current_user(authorization: str | None = Header(default=None)):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing token")
    token = authorization.removeprefix("Bearer ").strip()
    if not token:
        raise HTTPException(status_code=401, detail="Missing token")

    cached = _get_cached_user(token)
    if cached is not None:
        return cached

    local_user = await _verify_jwt_locally(token)
    if local_user is not None:
        return local_user

    # Fallback: verify via Supabase Auth HTTP endpoint when local secret/JWKS is unavailable
    async with httpx.AsyncClient(timeout=10) as client:
        r = await client.get(
            f"{settings.supabase_url.rstrip('/')}/auth/v1/user",
            headers={"Authorization": f"Bearer {token}", "apikey": settings.supabase_anon_key},
        )
    if r.status_code != 200:
        raise HTTPException(status_code=401, detail="Invalid or expired token")

    raw = r.json()
    uid = raw.get("id")
    if not uid:
        raise HTTPException(status_code=401, detail="Invalid or expired token")
    user = {"id": str(uid), "email": str(raw.get("email") or raw.get("phone") or "")}
    _set_cached_user(token, user)
    return user
