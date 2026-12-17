import asyncio
import logging
import os
from contextlib import asynccontextmanager
import stripe
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from psycopg import OperationalError
from app.db.migrations import run_migrations
from app.db.pool import pool
from app.api import (
    activity,
    approvals,
    auth,
    chat,
    decision_log,
    evaluation,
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
    run_migrations(pool)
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


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    return response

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
app.include_router(evaluation.router, prefix="/api")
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
