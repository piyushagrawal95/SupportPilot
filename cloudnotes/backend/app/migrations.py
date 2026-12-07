"""Lightweight SQL migration runner for CloudNotes backend."""
import logging
from pathlib import Path

log = logging.getLogger(__name__)
MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations"


def run_migrations(db_pool, migrations_dir: Path = MIGRATIONS_DIR) -> list[str]:
    """Applies unapplied numbered *.sql migrations in sorted order."""
    sql_files = sorted(migrations_dir.glob("*.sql"), key=lambda p: p.name)
    applied_now: list[str] = []

    with db_pool.connection() as conn:
        conn.execute(
            """
            create table if not exists cloudnotes_schema_migrations (
                filename text primary key,
                applied_at timestamptz not null default now()
            );
            """
        )
        rows = conn.execute("select filename from cloudnotes_schema_migrations").fetchall()
        already_applied = {r["filename"] for r in rows}

        for path in sql_files:
            if path.name in already_applied:
                continue
            sql = path.read_text(encoding="utf-8").strip()
            if sql:
                conn.execute(sql)
            conn.execute(
                "insert into cloudnotes_schema_migrations (filename) values (%s) on conflict (filename) do nothing",
                (path.name,),
            )
            applied_now.append(path.name)
            log.info("Applied CloudNotes migration: %s", path.name)

    return applied_now


if __name__ == "__main__":
    from app.db import pool

    pool.open()
    try:
        applied = run_migrations(pool)
        print("Applied migrations:", applied or "none (up to date)")
    finally:
        pool.close()
