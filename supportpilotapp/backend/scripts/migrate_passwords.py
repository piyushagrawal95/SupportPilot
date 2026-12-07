"""Migrate legacy staff password hashes to salted PBKDF2 without hardcoded passwords."""
import argparse
import getpass
import os
import pathlib
import secrets
import string
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.api.auth import hash_password, validate_password_strength
from app.db.pool import pool


def _generate_temp_password(length: int = 18) -> str:
    chars = [
        secrets.choice(string.ascii_uppercase),
        secrets.choice(string.ascii_lowercase),
        secrets.choice(string.digits),
        secrets.choice("!@#$%^&*-_=+"),
        *[secrets.choice(string.ascii_letters + string.digits + "!@#$%^&*-_=+") for _ in range(max(length - 4, 8))],
    ]
    secrets.SystemRandom().shuffle(chars)
    return "".join(chars)


def _resolve_override_password(cli_password: str | None) -> str | None:
    if cli_password:
        validate_password_strength(cli_password)
        return cli_password
    env_pw = os.environ.get("STAFF_MIGRATE_PASSWORD")
    if env_pw:
        validate_password_strength(env_pw)
        return env_pw
    return None


def main() -> None:
    ap = argparse.ArgumentParser(description="Migrate unhashed/legacy staff accounts to PBKDF2")
    ap.add_argument("--password", default=None, help="Explicit replacement password (otherwise generates random per user)")
    ap.add_argument("--prompt", action="store_true", help="Prompt once interactively for a shared replacement password")
    args = ap.parse_args()

    override_pw = _resolve_override_password(args.password)
    if override_pw is None and args.prompt:
        override_pw = getpass.getpass("Enter replacement password for legacy staff accounts: ")
        validate_password_strength(override_pw)

    pool.open()
    try:
        with pool.connection() as conn:
            conn.execute("alter table staff_users add column if not exists reset_token_hash text;")
            conn.execute("alter table staff_users add column if not exists reset_token_expires_at timestamptz;")

            users = conn.execute("select id, email, role, password_hash from staff_users").fetchall()
            for u in users:
                curr = u["password_hash"] or ""
                if not curr.startswith("pbkdf2:sha256:"):
                    raw_pwd = override_pw or _generate_temp_password()
                    hashed = hash_password(raw_pwd)
                    conn.execute("update staff_users set password_hash = %s where id = %s", (hashed, u["id"]))
                    if override_pw is None:
                        print(f"Updated {u['email']} ({u['role']}) -> temporary password (shown once): {raw_pwd}")
                    else:
                        print(f"Updated {u['email']} ({u['role']}) to salted PBKDF2 hash")
                else:
                    print(f"User {u['email']} already has salted PBKDF2 hash")
    finally:
        pool.close()
    print("Migration completed successfully.")


if __name__ == "__main__":
    main()
