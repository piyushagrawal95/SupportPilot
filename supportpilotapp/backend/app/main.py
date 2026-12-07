import asyncio
import logging
import os
from contextlib import asynccontextmanager
import stripe
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from psycopg import OperationalError
from app.db.pool import pool
from app.api import (
    activity,
    approvals,
    auth,
    chat,
    decision_log,
    live,
    overview,
    performance,
    security_ops,
    settings as settings_api,
    test_suite,
    tickets,
    users,
    webhooks,
)
from app.core.config import settings
from app.services.scheduler import start_background_scheduler, stop_background_scheduler

stripe.api_key = settings.stripe_secret_key

_log = logging.getLogger(__name__)


def _is_localhost_url(url: str) -> bool:
    low = (url or "").strip().lower()
    return "localhost" in low or "127.0.0.1" in low


def check_render_cors_config(
    frontend_url: str | None = None,
    cloudnotes_frontend_url: str | None = None,
    cors_origins: str | None = None,
    environ: dict[str, str] | None = None,
) -> bool:
    """Logs a loud startup warning if running on Render with localhost frontend URLs."""
    env = os.environ if environ is None else environ
    if not env.get("RENDER"):
        return False
    f_url = settings.frontend_url if frontend_url is None else frontend_url
    cn_url = settings.cloudnotes_frontend_url if cloudnotes_frontend_url is None else cloudnotes_frontend_url
    c_origins = settings.cors_origins if cors_origins is None else cors_origins
    if _is_localhost_url(f_url) or _is_localhost_url(cn_url):
        _log.warning(
            "CORS CONFIGURATION WARNING: Running on Render with localhost URL "
            "(FRONTEND_URL=%s, CLOUDNOTES_FRONTEND_URL=%s, CORS_ORIGINS=%s). "
            "Set FRONTEND_URL=https://supportpilotai.vercel.app, "
            "CLOUDNOTES_FRONTEND_URL=https://cloudnotesai.vercel.app, and "
            "CORS_ORIGINS=https://supportpilotai.vercel.app,https://cloudnotesai.vercel.app!",
            f_url,
            cn_url,
            c_origins,
        )
        return True
    return False


@asynccontextmanager
async def lifespan(app: FastAPI):
    check_render_cors_config()
    pool.open()
    with pool.connection() as conn:
        conn.execute("alter table staff_users add column if not exists reset_token_hash text;")
        conn.execute("alter table staff_users add column if not exists reset_token_expires_at timestamptz;")
        conn.execute("""
            create table if not exists role_requests (
                id serial primary key,
                staff_user_id bigint not null references staff_users(id) on delete cascade,
                requested_role text not null,
                reason text,
                status text not null default 'pending',
                created_at timestamptz not null default now(),
                decided_at timestamptz,
                decided_by bigint references staff_users(id)
            );
        """)
        conn.execute("""
            create table if not exists approval_tokens (
                id bigserial primary key,
                approval_id bigint not null references approvals(id) on delete cascade,
                approver_email text not null,
                token_hash text not null unique,
                created_at timestamptz not null default now(),
                used_at timestamptz
            );
        """)
        conn.execute("create index if not exists idx_approval_tokens_approval on approval_tokens(approval_id);")
        conn.execute("alter table approvals drop constraint if exists approvals_status_check;")
        conn.execute(
            "alter table approvals add constraint approvals_status_check "
            "check (status in ('pending', 'approved', 'rejected', 'expired', 'cancelled', 'failed', 'stale'));"
        )
        conn.execute("""
            create table if not exists chat_requests (
                user_id text not null,
                request_id text not null,
                ticket_id bigint references tickets(id) on delete set null,
                reply_message_id bigint,
                status text not null default 'in_progress',
                created_at timestamptz not null default now(),
                updated_at timestamptz not null default now(),
                primary key (user_id, request_id)
            );
        """)
        conn.execute("alter table stripe_events add column if not exists status text not null default 'pending';")
        conn.execute("alter table stripe_events add column if not exists last_error text;")
        conn.execute("alter table staff_users add column if not exists session_version int not null default 1;")
        conn.execute("""
            create table if not exists staff_sessions (
                id bigserial primary key,
                staff_user_id bigint not null references staff_users(id) on delete cascade,
                refresh_token_hash text not null unique,
                user_agent text,
                ip_address text,
                expires_at timestamptz not null,
                revoked_at timestamptz,
                created_at timestamptz not null default now()
            );
        """)
        conn.execute("create index if not exists idx_staff_sessions_user on staff_sessions(staff_user_id, revoked_at);")
        conn.execute("""
            create table if not exists login_attempts (
                id bigserial primary key,
                rate_key text not null,
                email text,
                ip_address text,
                success boolean not null default false,
                created_at timestamptz not null default now()
            );
        """)
        conn.execute("create index if not exists idx_login_attempts_key_time on login_attempts(rate_key, created_at desc);")
        conn.execute("""
            create table if not exists audit_logs (
                id bigserial primary key,
                actor_type text not null,
                actor_id text,
                actor_role text,
                actor_email text,
                action text not null,
                target_type text,
                target_id text,
                ticket_id bigint,
                status text not null default 'ok',
                ip_address text,
                request_id text,
                details jsonb not null default '{}'::jsonb,
                created_at timestamptz not null default now()
            );
        """)
        conn.execute("create index if not exists idx_audit_logs_created on audit_logs(created_at desc);")
        conn.execute("""
            create table if not exists security_alerts (
                id bigserial primary key,
                kind text not null,
                severity text not null default 'medium',
                actor_ref text,
                ticket_id bigint,
                summary text not null,
                details jsonb not null default '{}'::jsonb,
                status text not null default 'open',
                reviewed_by bigint references staff_users(id),
                reviewed_at timestamptz,
                resolution_note text,
                created_at timestamptz not null default now()
            );
        """)
        conn.execute("create index if not exists idx_security_alerts_status_time on security_alerts(status, created_at desc);")
        conn.execute("alter table staff_users add column if not exists is_active boolean not null default true;")
        conn.execute("""
            create table if not exists staff_invitations (
                id bigserial primary key,
                email text not null,
                role text not null check (role in ('agent', 'approver', 'admin', 'viewer')),
                token_hash text not null unique,
                invited_by bigint references staff_users(id) on delete set null,
                expires_at timestamptz not null,
                used_at timestamptz,
                used_by bigint references staff_users(id) on delete set null,
                revoked_at timestamptz,
                created_at timestamptz not null default now()
            );
        """)
        conn.execute("create index if not exists idx_staff_invitations_email on staff_invitations(lower(email), created_at desc);")
        conn.execute("alter table email_outbox add column if not exists updated_at timestamptz not null default now();")
        conn.execute("alter table settings add column if not exists llm_provider text not null default 'groq';")
        conn.execute("alter table settings add column if not exists llm_model text;")
        conn.execute("alter table settings add column if not exists llm_base_url text;")
        conn.execute("update settings set daily_cap_cents = 50000, updated_at = now() where id = 1 and daily_cap_cents > 50000;")
        conn.execute("update settings set auto_refund_limit_cents = 5000, updated_at = now() where id = 1 and auto_refund_limit_cents > 5000;")
        conn.execute("alter table messages add column if not exists sender_name text;")
        conn.execute("alter table messages add column if not exists sender_staff_id bigint references staff_users(id) on delete set null;")
        conn.execute("""
            create table if not exists password_reset_attempts (
                id bigserial primary key,
                email text not null,
                ip_address text not null,
                created_at timestamptz not null default now()
            );
        """)
        conn.execute("create index if not exists idx_password_reset_attempts_email_time on password_reset_attempts (email, created_at desc);")
        conn.execute("create index if not exists idx_password_reset_attempts_ip_time on password_reset_attempts (ip_address, created_at desc);")
    sched_task = start_background_scheduler(pool)
    yield
    stop_background_scheduler(sched_task)
    try:
        await sched_task
    except asyncio.CancelledError:
        pass
    pool.close()

app = FastAPI(title="SupportPilot AI", lifespan=lifespan)

# CORS middleware with dynamic origins from config (stripped of trailing slashes)
origins = sorted({
    o.strip().rstrip("/")
    for o in (
        [
            settings.frontend_url,
            settings.cloudnotes_frontend_url,
            "https://supportpilotai.vercel.app",
            "https://cloudnotesai.vercel.app",
            "https://support-pilot-theta.vercel.app",
        ]
        + settings.cors_origins.split(",")
    )
    if o and o.strip()
})

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

check_render_cors_config()


@app.exception_handler(OperationalError)
async def db_error_handler(request: Request, exc: OperationalError):
    _log.error("Database operational error on %s: %s", request.url.path, exc)
    return JSONResponse(status_code=503, content={"detail": "Database temporarily unavailable. Please retry."})


@app.exception_handler(Exception)
async def unhandled_error_handler(request: Request, exc: Exception):
    _log.exception("Unhandled error on %s", request.url.path)
    return JSONResponse(status_code=500, content={"detail": "Internal server error. Please retry shortly."})

# Core direct endpoints (external webhooks and SSE chat stream)
app.include_router(chat.router)
app.include_router(webhooks.router)

# All REST API endpoints mounted once under /api (Bug 8 fix: eliminated double mounts)
app.include_router(auth.router, prefix="/api")
app.include_router(overview.router, prefix="/api")
app.include_router(tickets.router, prefix="/api")
app.include_router(live.router, prefix="/api")
app.include_router(approvals.router, prefix="/api")
app.include_router(activity.router, prefix="/api")
app.include_router(performance.router, prefix="/api")
app.include_router(settings_api.router, prefix="/api")
app.include_router(users.router, prefix="/api")
app.include_router(test_suite.router, prefix="/api")
app.include_router(decision_log.router, prefix="/api")
app.include_router(security_ops.router, prefix="/api")

@app.get("/health")
def health():
    return {"status": "ok", "service": "SupportPilot AI"}

@app.get("/health/db")
def health_db():
    try:
        with pool.connection() as conn:
            row = conn.execute("select 1 as ok").fetchone()
        return {"db": "ok", "result": row["ok"]}
    except Exception:
        raise HTTPException(status_code=503, detail="Database not reachable")
