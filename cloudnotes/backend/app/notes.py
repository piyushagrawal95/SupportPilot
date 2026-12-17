import asyncio
import html
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field, field_validator

from app.auth import current_user
from app.billing import get_billing_status
from app.db import pool
from app.ai import generate_note_from_ai, assist_existing_note
from app.judge import maybe_sample_and_evaluate
from app.rate_limit import check_ai_rate_limit

router=APIRouter(prefix="/notes",tags=["notes"])

FREE_NOTE_LIMIT=10
MAX_NOTE_VERSIONS=30


def is_pro(user_id: str) -> bool:
    """Delegate subscription entitlement to billing status (active, past_due, trialing) with shared cache."""
    status_info = get_billing_status({"id": str(user_id)})
    return bool(status_info.get("subscribed"))


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")

def need_pro(feature:str):
    raise HTTPException(403,{"code":"pro_required","message":f"{feature} is a Pro feature. Upgrade to CloudNotes Pro to use it."})

class NoteIn(BaseModel):
    title: str = Field(default="Untitled", max_length=200)
    body: str = Field(default="", max_length=100_000)


class NotePatch(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    body: str | None = Field(default=None, max_length=100_000)
    pinned: bool | None = None
    tags: list[str] | None = None

def _clean_tags(tags: list[str]) -> list[str]:
    return sorted({t.strip().lower()[:30] for t in tags if t.strip()})[:10]


COLS = "id, title, body, tags, pinned, created_at, updated_at"

@router.get("")
def list_notes(
    q: str | None = None,
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user=Depends(current_user),
):
    pro = is_pro(user["id"])
    where, params = "user_id=%s::uuid", [user["id"]]
    if q and q.strip():
        escaped_q = _escape_like(q.strip())
        where += r" and (title ilike %s escape '\' or body ilike %s escape '\')"
        params += [f"%{escaped_q}%", f"%{escaped_q}%"]
    with pool.connection() as conn:
        rows = conn.execute(
            f"select {COLS} from notes where {where} order by pinned desc, updated_at desc limit %s offset %s",
            (*params, limit, offset),
        ).fetchall()
        total = conn.execute("select count(*) as n from notes where user_id=%s::uuid", (user["id"],)).fetchone()["n"]
    return {
        "notes": rows,
        "plan": {"pro": pro, "limit": None if pro else FREE_NOTE_LIMIT, "count": total},
        "pagination": {"limit": limit, "offset": offset, "total": total},
    }
@router.post("")
def create_note(body: NoteIn, user=Depends(current_user)):
    pro = is_pro(user["id"])
    with pool.connection() as conn:
        _enforce_free_limit(conn, user["id"], pro)
        row = conn.execute(f"insert into notes (user_id, title, body) values (%s::uuid, %s, %s) returning {COLS}",
                           (user["id"], body.title.strip() or "Untitled", body.body)).fetchone()
    return row


def _save_version_snapshot(conn, note_id: int, user_id: str, old_title: str, old_body: str) -> None:
    conn.execute(
        "insert into note_versions (note_id, user_id, title, body) values (%s, %s::uuid, %s, %s)",
        (note_id, user_id, old_title, old_body),
    )
    conn.execute(
        "delete from note_versions where note_id = %s and id not in ("
        "select id from note_versions where note_id = %s order by id desc limit %s"
        ")",
        (note_id, note_id, MAX_NOTE_VERSIONS),
    )


@router.put("/{note_id}")
def update_note(note_id: int, body: NotePatch, user=Depends(current_user)):
    if (body.pinned is not None or body.tags is not None) and not is_pro(user["id"]):
        need_pro("Pinning and tags are")
    sets, params = [], []
    new_title = None
    if body.title is not None:
        new_title = body.title.strip() or "Untitled"
        sets.append("title=%s")
        params.append(new_title)
    if body.body is not None:
        sets.append("body=%s")
        params.append(body.body)
    if body.pinned is not None:
        sets.append("pinned=%s")
        params.append(body.pinned)
    if body.tags is not None:
        sets.append("tags=%s")
        params.append(_clean_tags(body.tags))
    if not sets:
        raise HTTPException(422, "Nothing to update")
    with pool.connection() as conn:
        existing = conn.execute(
            "select id, title, body from notes where id=%s and user_id=%s::uuid for update",
            (note_id, user["id"]),
        ).fetchone()
        if not existing:
            raise HTTPException(404, "Note not found")
        title_changed = new_title is not None and new_title != existing["title"]
        body_changed = body.body is not None and body.body != existing["body"]
        if title_changed or body_changed:
            _save_version_snapshot(conn, note_id, user["id"], existing["title"], existing["body"])
        row = conn.execute(f"update notes set {', '.join(sets)}, updated_at=now() where id=%s and user_id=%s::uuid returning {COLS}",
                           (*params, note_id, user["id"])).fetchone()
    return row


@router.get("/{note_id}/versions")
def list_note_versions(note_id: int, user=Depends(current_user)):
    with pool.connection() as conn:
        owned = conn.execute(
            "select id from notes where id=%s and user_id=%s::uuid",
            (note_id, user["id"]),
        ).fetchone()
        if not owned:
            raise HTTPException(404, "Note not found")
        rows = conn.execute(
            "select id, note_id, title, body, created_at from note_versions "
            "where note_id=%s and user_id=%s::uuid order by id desc limit %s",
            (note_id, user["id"], MAX_NOTE_VERSIONS),
        ).fetchall()
    return {"versions": [dict(r) for r in rows]}


@router.post("/{note_id}/versions/{version_id}/restore")
def restore_note_version(note_id: int, version_id: int, user=Depends(current_user)):
    with pool.connection() as conn:
        current = conn.execute(
            "select id, title, body from notes where id=%s and user_id=%s::uuid for update",
            (note_id, user["id"]),
        ).fetchone()
        if not current:
            raise HTTPException(404, "Note not found")
        ver = conn.execute(
            "select id, title, body from note_versions "
            "where id=%s and note_id=%s and user_id=%s::uuid",
            (version_id, note_id, user["id"]),
        ).fetchone()
        if not ver:
            raise HTTPException(404, "Version not found")
        if ver["title"] != current["title"] or ver["body"] != current["body"]:
            _save_version_snapshot(conn, note_id, user["id"], current["title"], current["body"])
        restored = conn.execute(
            f"update notes set title=%s, body=%s, updated_at=now() "
            f"where id=%s and user_id=%s::uuid returning {COLS}",
            (ver["title"], ver["body"], note_id, user["id"]),
        ).fetchone()
    return restored


@router.delete("/{note_id}")
def delete_note(note_id: int, user=Depends(current_user)):
    with pool.connection() as conn:
        n = conn.execute("delete from notes where id=%s and user_id=%s::uuid", (note_id, user["id"])).rowcount
    if not n:
        raise HTTPException(404, "Note not found")
    return {"ok": True}


@router.get("/{note_id}/export")
def export_note(
    note_id: int,
    format: Literal["md", "html", "json"] = Query(default="md"),
    user=Depends(current_user),
):
    if not is_pro(user["id"]):
        need_pro("Export is a")
    with pool.connection() as conn:
        row = conn.execute(
            "select title, body, tags, created_at, updated_at from notes where id=%s and user_id=%s::uuid",
            (note_id, user["id"]),
        ).fetchone()
    if not row:
        raise HTTPException(404, "Note not found")
    if format == "json":
        return JSONResponse(
            content={
                "title": row["title"],
                "body": row["body"],
                "tags": list(row["tags"] or []),
                "created_at": row["created_at"].isoformat() if row.get("created_at") else None,
                "updated_at": row["updated_at"].isoformat() if row.get("updated_at") else None,
            }
        )
    if format == "html":
        safe_title = html.escape(row["title"] or "Untitled")
        safe_body = html.escape(row["body"] or "")
        tags_html = (
            f"<p class='tags'>Tags: {html.escape(', '.join(row['tags']))}</p>"
            if row.get("tags")
            else ""
        )
        doc = (
            "<!doctype html>\n<html lang='en'>\n<head>\n<meta charset='utf-8'>\n"
            f"<title>{safe_title}</title>\n"
            "<style>body{font-family:system-ui,-apple-system,sans-serif;max-width:760px;margin:2.5rem auto;padding:0 1.25rem;color:#0f172a;line-height:1.65}"
            "h1{border-bottom:1px solid #e2e8f0;padding-bottom:.5rem}.tags{color:#64748b;font-size:.9rem}"
            "pre{white-space:pre-wrap;background:#f8fafc;border:1px solid #e2e8f0;border-radius:12px;padding:1rem;font-family:ui-monospace,monospace}</style>\n"
            f"</head>\n<body>\n<h1>{safe_title}</h1>\n{tags_html}\n<pre>{safe_body}</pre>\n</body>\n</html>\n"
        )
        return HTMLResponse(content=doc)
    tags = f"\ntags: {', '.join(row['tags'])}" if row["tags"] else ""
    return PlainTextResponse(f"# {row['title']}{tags}\n\n{row['body']}\n")


class AIGenerateIn(BaseModel):
    prompt: str = Field(min_length=2, max_length=10_000)
    style: Literal["notes", "summary", "action_items", "study_guide"] = Field(default="notes")
    auto_save: bool = True

    @field_validator("prompt")
    @classmethod
    def _validate_prompt_non_empty(cls, v: str) -> str:
        cleaned = v.strip()
        if len(cleaned) < 2:
            raise ValueError("Prompt must contain at least 2 non-whitespace characters.")
        return cleaned


class AIAssistIn(BaseModel):
    content: str = Field(min_length=3, max_length=50_000)
    action: Literal["summarize", "polish", "action_items", "expand"] = Field(default="polish")

    @field_validator("content")
    @classmethod
    def _validate_content_non_empty(cls, v: str) -> str:
        if len(v.strip()) < 3:
            raise ValueError("Note content must contain at least 3 non-whitespace characters.")
        return v


def _enforce_free_limit(conn, user_id: str, pro: bool) -> None:
    """Serialize note creation per user and enforce the free-tier note cap inside the active transaction."""
    if pro:
        return
    conn.execute("select pg_advisory_xact_lock(hashtext(%s))", (user_id,))
    n = conn.execute("select count(*) as n from notes where user_id=%s::uuid", (user_id,)).fetchone()["n"]
    if n >= FREE_NOTE_LIMIT:
        raise HTTPException(
            403,
            {
                "code": "limit_reached",
                "message": f"Free plan allows up to {FREE_NOTE_LIMIT} notes. Upgrade to CloudNotes Pro for unlimited notes.",
            },
        )


def _preflight_ai_note_limit(user_id: str, pro: bool) -> None:
    if pro:
        return
    with pool.connection() as conn:
        _enforce_free_limit(conn, user_id, pro)


def _save_generated_note(user_id: str, pro: bool, generated: dict):
    with pool.connection() as conn:
        _enforce_free_limit(conn, user_id, pro)
        return conn.execute(
            f"insert into notes (user_id, title, body, tags) values (%s::uuid, %s, %s, %s) returning {COLS}",
            (user_id, generated["title"], generated["body"], _clean_tags(generated["tags"])),
        ).fetchone()


@router.post("/ai-generate")
async def ai_generate_note(body: AIGenerateIn, user=Depends(current_user)):
    pro = await run_in_threadpool(is_pro, user["id"])
    await run_in_threadpool(check_ai_rate_limit, str(user["id"]), pro=pro, kind="ai_generate")
    if body.auto_save:
        await run_in_threadpool(_preflight_ai_note_limit, user["id"], pro)

    # Generate title, markdown body, and tags via AI
    generated = await generate_note_from_ai(body.prompt, body.style)

    try:
        asyncio.create_task(
            run_in_threadpool(
                maybe_sample_and_evaluate,
                feature="generate_note_from_ai",
                input_text=body.prompt,
                output_text=f"# {generated.get('title', '')}\n{generated.get('body', '')}",
                style_or_action=body.style,
            )
        )
    except Exception:
        pass

    if not body.auto_save:
        return generated

    # Re-acquire advisory lock & enforce limit inside the INSERT transaction to prevent concurrent bypass
    return await run_in_threadpool(_save_generated_note, user["id"], pro, generated)


@router.post("/ai-assist")
async def ai_assist_note(body: AIAssistIn, user=Depends(current_user)):
    pro = await run_in_threadpool(is_pro, user["id"])
    await run_in_threadpool(check_ai_rate_limit, str(user["id"]), pro=pro, kind="ai_assist")
    res = await assist_existing_note(body.content, body.action)
    try:
        asyncio.create_task(
            run_in_threadpool(
                maybe_sample_and_evaluate,
                feature="assist_existing_note",
                input_text=body.content,
                output_text=res,
                style_or_action=body.action,
            )
        )
    except Exception:
        pass
    return {"result": res, "action": body.action}
