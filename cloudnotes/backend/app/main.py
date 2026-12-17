from contextlib import asynccontextmanager
import logging
import os
from fastapi import FastAPI,Depends
from fastapi.middleware.cors import CORSMiddleware
from app.auth import current_user
from app.config import settings
from app.db import pool
from app.migrations import run_migrations
from app import billing, chat, devices, notes

log = logging.getLogger(__name__)


def _is_localhost_url(url: str) -> bool:
    low = (url or "").strip().lower()
    return "localhost" in low or "127.0.0.1" in low


def check_render_cors_config(
    frontend_url: str | None = None,
    cors_origins: str | None = None,
    environ: dict[str, str] | None = None,
) -> bool:
    """Logs a loud startup warning if running on Render with localhost FRONTEND_URL."""
    env = os.environ if environ is None else environ
    if not env.get("RENDER"):
        return False
    f_url = settings.frontend_url if frontend_url is None else frontend_url
    c_origins = settings.cors_origins if cors_origins is None else cors_origins
    if _is_localhost_url(f_url):
        log.warning(
            "CORS CONFIGURATION WARNING: Running on Render with localhost FRONTEND_URL (%s) "
            "and CORS_ORIGINS (%s). Set FRONTEND_URL=https://cloudnotesai.vercel.app and "
            "CORS_ORIGINS=https://cloudnotesai.vercel.app in Render environment variables!",
            f_url,
            c_origins,
        )
        return True
    return False


@asynccontextmanager
async def lifespan(app:FastAPI):
    check_render_cors_config()
    pool.open()
    run_migrations(pool)
    yield
    pool.close()

app=FastAPI(title="CloudNotes API",lifespan=lifespan)

check_render_cors_config()

origins = sorted({
    o.strip().rstrip("/")
    for o in ([settings.frontend_url, "https://cloudnotesai.vercel.app"] + settings.cors_origins.split(","))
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
async def add_security_headers(request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    return response


app.include_router(billing.router)
app.include_router(chat.router)
app.include_router(devices.router)
app.include_router(notes.router)



@app.get("/health")
def health():
    return {"ok":True}

@app.get("/me")
def me(user=Depends(current_user)):
    return user