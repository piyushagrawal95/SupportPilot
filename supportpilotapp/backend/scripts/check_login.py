"""Verify staff login password hashes against a supplied (non-hardcoded) password."""
import argparse
import getpass
import os
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.api.auth import verify_password
from app.db.pool import pool


def _resolve_password(cli_password: str | None) -> str:
    if cli_password:
        return cli_password
    env_pw = os.environ.get("STAFF_TEST_PASSWORD")
    if env_pw:
        return env_pw
    if sys.stdin.isatty():
        pw = getpass.getpass("Enter password to check against staff_users: ")
        if pw:
            return pw
    sys.exit("Provide --password or set STAFF_TEST_PASSWORD.")


def main() -> None:
    ap = argparse.ArgumentParser(description="Check staff password hashes")
    ap.add_argument("--password", default=None, help="Password to verify")
    ap.add_argument("--email", default=None, help="Optional staff email filter")
    args = ap.parse_args()

    candidate = _resolve_password(args.password)

    pool.open()
    try:
        with pool.connection() as c:
            if args.email:
                rows = c.execute(
                    "select id, email, role, password_hash from staff_users where lower(email)=%s order by id",
                    (args.email.strip().lower(),),
                ).fetchall()
            else:
                rows = c.execute("select id, email, role, password_hash from staff_users order by id").fetchall()
            print("Staff accounts in database:")
            for r in rows:
                ok = verify_password(r["password_hash"], candidate)
                print(f"  id={r['id']} {r['email']:<26} role={r['role']:<9} match={ok}")
    finally:
        pool.close()


if __name__ == "__main__":
    main()
