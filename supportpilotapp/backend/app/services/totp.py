"""Pure-Python RFC 6238 TOTP & secret-sealing helpers for Staff MFA."""
import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote


def generate_totp_secret(length_bytes: int = 20) -> str:
    """Generates a Base32-encoded TOTP secret compatible with Google Authenticator / Authy."""
    return base64.b32encode(secrets.token_bytes(length_bytes)).decode("ascii").rstrip("=")


def provisioning_uri(secret: str, email: str, issuer: str = "SupportPilot") -> str:
    label = quote(f"{issuer}:{email}")
    iss = quote(issuer)
    return f"otpauth://totp/{label}?secret={secret}&issuer={iss}&algorithm=SHA1&digits=6&period=30"


def _totp_at(secret: str, counter: int) -> str:
    padded = secret.strip().upper().replace(" ", "")
    padding = (-len(padded)) % 8
    raw_secret = base64.b32decode(padded + ("=" * padding), casefold=True)
    msg = struct.pack(">Q", counter)
    digest = hmac.new(raw_secret, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code_int = (struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF) % 1_000_000
    return f"{code_int:06d}"


def current_totp(secret: str, now_ts: int | None = None) -> str:
    ts = int(time.time()) if now_ts is None else int(now_ts)
    return _totp_at(secret, ts // 30)


def verify_totp(secret: str | None, code: str | None, window: int = 1, now_ts: int | None = None) -> bool:
    if not secret or not code:
        return False
    cleaned = "".join(ch for ch in str(code) if ch.isdigit())
    if len(cleaned) != 6:
        return False
    ts = int(time.time()) if now_ts is None else int(now_ts)
    step = ts // 30
    try:
        for offset in range(-window, window + 1):
            if hmac.compare_digest(_totp_at(secret, step + offset), cleaned):
                return True
    except Exception:
        return False
    return False


def generate_recovery_codes(count: int = 6) -> tuple[list[str], list[str]]:
    """Returns (plaintext_codes_to_show_once, sha256_hashes_for_db)."""
    plain: list[str] = []
    hashes: list[str] = []
    for _ in range(count):
        raw = f"{secrets.token_hex(2).upper()}-{secrets.token_hex(2).upper()}"
        plain.append(raw)
        hashes.append(hashlib.sha256(raw.encode("utf-8")).hexdigest())
    return plain, hashes


def consume_recovery_code(stored_hashes: list[str] | None, code: str | None) -> tuple[bool, list[str]]:
    if not stored_hashes or not code:
        return False, stored_hashes or []
    candidate = hashlib.sha256(code.strip().upper().encode("utf-8")).hexdigest()
    for idx, h in enumerate(stored_hashes):
        if hmac.compare_digest(str(h), candidate):
            remaining = [x for i, x in enumerate(stored_hashes) if i != idx]
            return True, remaining
    return False, list(stored_hashes)


def _derive_key(secret_key: str, nonce: bytes) -> bytes:
    return hashlib.sha256(secret_key.encode("utf-8") + b":totp-seal:" + nonce).digest()


def seal_secret(plain_secret: str, key: str) -> str:
    """Encrypts & authenticates a TOTP secret at rest using HMAC-SHA256 keystream + MAC."""
    nonce = secrets.token_bytes(16)
    stream = _derive_key(key, nonce)
    raw = plain_secret.encode("utf-8")
    ct = bytes(b ^ stream[i % len(stream)] for i, b in enumerate(raw))
    mac = hmac.new(key.encode("utf-8"), nonce + ct, hashlib.sha256).digest()[:16]
    return "enc1:" + base64.urlsafe_b64encode(nonce + ct + mac).decode("ascii")


def unseal_secret(sealed: str | None, key: str) -> str | None:
    if not sealed:
        return None
    if not sealed.startswith("enc1:"):
        return sealed
    try:
        blob = base64.urlsafe_b64decode(sealed.removeprefix("enc1:").encode("ascii"))
        nonce, mac, ct = blob[:16], blob[-16:], blob[16:-16]
        expected_mac = hmac.new(key.encode("utf-8"), nonce + ct, hashlib.sha256).digest()[:16]
        if not hmac.compare_digest(mac, expected_mac):
            return None
        stream = _derive_key(key, nonce)
        plain = bytes(b ^ stream[i % len(stream)] for i, b in enumerate(ct))
        return plain.decode("utf-8")
    except Exception:
        return None
