"""Seed or reset default SupportPilot staff accounts without hardcoded passwords.

Usage:
  python scripts/setup_staff.py --generate
  python scripts/setup_staff.py --password "$STAFF_SEED_PASSWORD"
  python scripts/setup_staff.py   # prompts interactively via getpass
"""
import argparse
import getpass
import os
import pathlib
import secrets
import string
import sys
import uuid

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.api.auth import hash_password, validate_password_strength
from app.db.pool import pool

PEOPLE = [
    ("Piyush", "piyush@cloudnotes.com", "admin"),
    ("Kashish", "kashish@cloudnotes.com", "approver"),
    ("Yash", "yash@cloudnotes.com", "agent"),
    ("Sonu", "sonu@cloudnotes.com", "agent"),
    ("Auditor", "auditor@cloudnotes.com", "viewer"),
]


def generate_strong_password(length: int = 18) -> str:
    """Generates a random password satisfying SupportPilot strength requirements."""
    upper = string.ascii_uppercase
    lower = string.ascii_lowercase
    digits = string.digits
    special = "!@#$%^&*-_=+"
    all_chars = upper + lower + digits + special
    chars = [
        secrets.choice(upper),
        secrets.choice(lower),
        secrets.choice(digits),
        secrets.choice(special),
        *[secrets.choice(all_chars) for _ in range(max(length - 4, 8))],
    ]
    secrets.SystemRandom().shuffle(chars)
    return "".join(chars)


def resolve_password(cli_password: str | None, generate: bool) -> tuple[str, bool]:
    if cli_password:
        return cli_password, False
    env_pw = os.environ.get("STAFF_SEED_PASSWORD")
    if env_pw:
        return env_pw, False
    if generate:
        return generate_strong_password(), True
    if sys.stdin.isatty():
        pw = getpass.getpass("Enter password for seeded staff accounts: ")
        if pw:
            return pw, False
    sys.exit("Provide --password, set STAFF_SEED_PASSWORD, or pass --generate.")


def main() -> None:
    ap = argparse.ArgumentParser(description="Seed SupportPilot staff accounts")
    ap.add_argument("--password", default=None, help="Shared password for seeded accounts")
    ap.add_argument("--generate", action="store_true", help="Generate a random strong password and print once")
    args = ap.parse_args()

    password, was_generated = resolve_password(args.password, args.generate)
    try:
        validate_password_strength(password)
    except Exception:
        sys.exit("Password must be at least 8 characters with uppercase, lowercase, digit, and special character.")

    pool.open()
    try:
        with pool.connection() as c:
            for name, email, role in PEOPLE:
                pw = hash_password(password)
                row = c.execute("select id from staff_users where lower(email)=%s", (email,)).fetchone()
                if row:
                    c.execute(
                        "update staff_users set name=%s, role=%s, password_hash=%s, session_version=session_version+1 where id=%s",
                        (name, role, pw, row["id"]),
                    )
                    action = "updated"
                else:
                    c.execute(
                        "insert into staff_users (auth_user_id, email, name, role, availability, password_hash, last_seen_at) "
                        "values (%s, %s, %s, %s, 'away', %s, now())",
                        (str(uuid.uuid4()), email, name, role, pw),
                    )
                    action = "created"
                print(f"  {name:<8} {email:<26} {role:<9} -> {action}")

            print("\nCurrent staff_users:")
            for r in c.execute("select id, name, email, role from staff_users order by id").fetchall():
                print(" ", dict(r))
        if was_generated:
            print(f"\nGenerated temporary password (shown once, store securely): {password}")
    finally:
        pool.close()


if __name__ == "__main__":
    main()
