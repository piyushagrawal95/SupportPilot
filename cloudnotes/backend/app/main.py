from contextlib import asynccontextmanager
from fastapi import FastAPI,Depends
from fastapi.middleware.cors import CORSMiddleware
from app.auth import current_user
from app.config import settings
from app.db import pool
from app import billing,chat,notes

@asynccontextmanager
async def lifespan(app:FastAPI):
    pool.open()
    with pool.connection() as conn:
        conn.execute("""
            create table if not exists chat_rate_limits (
                id bigserial primary key,
                user_id text not null,
                created_at timestamptz not null default now()
            );
        """)
        conn.execute("create index if not exists idx_chat_rate_limits_user_time on chat_rate_limits (user_id, created_at);")
    yield
    pool.close()

app=FastAPI(title="CloudNotes API",lifespan=lifespan)

origins = sorted({
    o.strip().rstrip("/")
    for o in ([settings.frontend_url] + settings.cors_origins.split(","))
    if o and o.strip()
})
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_origin_regex=r"^https://(support-pilot|cloudnotes)(-[a-z0-9-]+)?\.vercel\.app$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


app.include_router(billing.router)
app.include_router(chat.router)
app.include_router(notes.router)



@app.get("/health")
def health():
    return {"ok":True}

@app.get("/me")
def me(user=Depends(current_user)):
    return user