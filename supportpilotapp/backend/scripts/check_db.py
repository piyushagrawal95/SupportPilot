"""Inspect public tables, safe settings summary, and non-sensitive staff metadata."""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.db.pool import pool


def main() -> None:
    pool.open()
    try:
        with pool.connection() as conn:
            rows = conn.execute(
                "select table_name from information_schema.tables where table_schema='public' order by table_name"
            ).fetchall()
            print("Tables:", [r["table_name"] for r in rows])
            settings = conn.execute(
                "select id, ai_enabled, watching_mode, auto_refund_limit_cents, daily_cap_cents, "
                "auto_refunds_paused, llm_provider, llm_model from settings"
            ).fetchall()
            print("Settings count:", len(settings), "Data:", [dict(s) for s in settings])
            staff = conn.execute(
                "select id, email, name, role, availability, last_seen_at, created_at "
                "from staff_users order by id"
            ).fetchall()
            print("Staff users:", [dict(s) for s in staff])
    finally:
        pool.close()


if __name__ == "__main__":
    main()
