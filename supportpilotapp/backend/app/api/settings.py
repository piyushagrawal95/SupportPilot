import uuid
import hashlib
from typing import Literal
import stripe
from fastapi import APIRouter, Depends, HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field
from app.core.config import settings as app_settings
from app.core.security import get_current_staff, require_roles
from app.api.auth import hash_password, validate_password_strength
from app.db.pool import pool
from app.services import audit
from app.services.understand import SYSTEM_PROMPT

import re

router = APIRouter(prefix="/settings", tags=["settings"])

_EMAIL_OK = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")

class SettingsUpdateIn(BaseModel):
    ai_enabled: bool | None = None
    watching_mode: bool | None = None
    auto_refund_limit_cents: int | None = Field(default=None, ge=0)
    daily_cap_cents: int | None = Field(default=None, ge=0)
    auto_refunds_paused: bool | None = None
    approver_emails: list[str] | None = None
    auto_mode: dict[str, bool] | None = None

class TeamMemberCreateIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=3, max_length=150)
    role: Literal["admin", "agent", "approver", "viewer"]
    password: str = Field(min_length=6, max_length=50)

class TeamMemberUpdateIn(BaseModel):
    name: str | None = None
    role: Literal["admin", "agent", "approver", "viewer"] | None = None
    availability: Literal["available", "away"] | None = None
    password: str | None = None

@router.get("")
def get_settings(_: dict = Depends(require_roles(["admin"]))):
    with pool.connection() as conn:
        s = conn.execute("select * from settings where id = 1").fetchone()
        team = conn.execute(
            "select id, auth_user_id, email, name, role, availability, last_seen_at, created_at "
            "from staff_users order by id asc"
        ).fetchall()

    # Check Stripe connectivity
    stripe_status = "connected"
    stripe_error = None
    try:
        stripe.Account.retrieve()
    except Exception as e:
        stripe_status = "error"
        stripe_error = str(e)

    return {
        "settings": dict(s),
        "team": [dict(m) for m in team],
        "stripe": {
            "status": stripe_status,
            "mode": "test" if app_settings.stripe_secret_key.startswith(("sk_test_","rk_test_")) else "live",
            "key_prefix": f"{app_settings.stripe_secret_key[:8]}••••••••••••",
            "error": stripe_error,
        },
    }

@router.put("")
def update_settings(
    body: SettingsUpdateIn,
    current_user: dict = Depends(require_roles(["admin"])),
):
    updates = []
    params = []

    # One automatic refund can never be bigger than the whole day's cap (the cap would be meaningless).
    if body.auto_refund_limit_cents is not None or body.daily_cap_cents is not None:
        with pool.connection() as conn:
            cur = conn.execute("select auto_refund_limit_cents, daily_cap_cents from settings where id = 1").fetchone()
        new_limit = body.auto_refund_limit_cents if body.auto_refund_limit_cents is not None else cur["auto_refund_limit_cents"]
        new_cap = body.daily_cap_cents if body.daily_cap_cents is not None else cur["daily_cap_cents"]
        if new_limit > new_cap:
            raise HTTPException(status_code=400, detail="The single automatic refund limit cannot be higher than the daily cap.")

    if body.ai_enabled is not None:
        updates.append("ai_enabled = %s")
        params.append(body.ai_enabled)
    if body.watching_mode is not None:
        updates.append("watching_mode = %s")
        params.append(body.watching_mode)
    if body.auto_refund_limit_cents is not None:
        updates.append("auto_refund_limit_cents = %s")
        params.append(body.auto_refund_limit_cents)
    if body.daily_cap_cents is not None:
        updates.append("daily_cap_cents = %s")
        params.append(body.daily_cap_cents)
    if body.auto_refunds_paused is not None:
        updates.append("auto_refunds_paused = %s")
        params.append(body.auto_refunds_paused)
    if body.approver_emails is not None:
        # Approval links are emailed to these addresses, so each one must be a real, de-duplicated address.
        cleaned: list[str] = []
        for raw in body.approver_emails:
            addr = (raw or "").strip().lower()
            if not addr:
                continue
            if not _EMAIL_OK.match(addr):
                raise HTTPException(status_code=400, detail=f"'{addr}' is not a valid email address.")
            if addr not in cleaned:
                cleaned.append(addr)
        if len(cleaned) > 20:
            raise HTTPException(status_code=400, detail="At most 20 approver emails are allowed.")
        updates.append("approver_emails = %s")
        params.append(cleaned)
    if body.auto_mode is not None:
        # Bug 6 & Bug 5 fix: Gating auto_mode on test runs, prompt hash, and model stability
        current_prompt_hash = hashlib.sha256(SYSTEM_PROMPT.encode()).hexdigest()[:16]
        current_model = app_settings.llm_model or "groq/llama-3.3-70b-versatile"

        with pool.connection() as conn:
            curr_s = conn.execute(
                "select last_tested_prompt_hash, last_tested_model, test_results from settings where id = 1"
            ).fetchone()

        last_hash = curr_s.get("last_tested_prompt_hash") if curr_s else None
        last_model = curr_s.get("last_tested_model") if curr_s else None
        test_results = (curr_s.get("test_results") or {}) if curr_s else {}

        # Any attempt to turn a case_type to True must be gated
        for case_type, is_enabled in body.auto_mode.items():
            if is_enabled:
                # Bug 6: Prompt ya model badalne par retest ka gate
                if not last_hash or last_hash != current_prompt_hash or not last_model or last_model != current_model:
                    raise HTTPException(
                        status_code=400,
                        detail="Cannot enable auto mode: System prompt or LLM model has changed since last test run. Retest suite before enabling."
                    )
                # Bug 5: Us case type ka last test run pass ho tabhi on ho
                if not test_results.get(case_type, False):
                    raise HTTPException(
                        status_code=400,
                        detail=f"Cannot enable auto mode for '{case_type}': Test suite for this use case must pass first."
                    )

        updates.append("auto_mode = %s")
        params.append(Jsonb(body.auto_mode))

    if not updates:
        raise HTTPException(status_code=400, detail="No settings fields to update")

    updates.append("updated_at = now()")
    sql = f"update settings set {', '.join(updates)} where id = 1 returning *"

    with pool.connection() as conn:
        updated = conn.execute(sql, tuple(params)).fetchone()
        changed_fields = {
            k: v
            for k, v in body.model_dump(exclude_none=True).items()
        }
        action_name = (
            "automation_toggle"
            if ("ai_enabled" in changed_fields or "watching_mode" in changed_fields or "auto_refunds_paused" in changed_fields)
            else "settings_updated"
        )
        audit.record_audit(
            conn,
            actor_type="staff",
            actor_id=current_user["id"],
            actor_role=current_user["role"],
            actor_email=current_user["email"],
            action=action_name,
            target_type="settings",
            target_id="1",
            status="ok",
            details=changed_fields,
        )
        if body.ai_enabled is False or (body.daily_cap_cents is not None and body.daily_cap_cents > 50000):
            audit.create_security_alert(
                conn,
                kind="unusual_admin_activity",
                severity="medium",
                actor_ref=current_user.get("email"),
                summary=f"Critical governance update ({action_name}) by {current_user.get('email')}",
                details=changed_fields,
            )

    return {"ok": True, "settings": dict(updated)}

@router.post("/team")
def add_team_member(
    body: TeamMemberCreateIn,
    _: dict = Depends(require_roles(["admin"])),
):
    validate_password_strength(body.password)
    with pool.connection() as conn:
        existing = conn.execute("select id from staff_users where lower(email) = lower(%s)", (body.email,)).fetchone()
        if existing:
            raise HTTPException(status_code=409, detail="A user with that email already exists")

        auth_id = uuid.uuid4()
        pw_hash = hash_password(body.password)
        row = conn.execute(
            """
            insert into staff_users (auth_user_id, email, name, role, availability, password_hash)
            values (%s, %s, %s, %s, 'away', %s)
            returning id, auth_user_id, email, name, role, availability, created_at
            """,
            (auth_id, body.email.strip().lower(), body.name.strip(), body.role, pw_hash),
        ).fetchone()

        return {"ok": True, "member": dict(row)}

@router.put("/team/{user_id}")
def update_team_member(
    user_id: int,
    body: TeamMemberUpdateIn,
    _: dict = Depends(require_roles(["admin"])),
):
    updates = []
    params = []
    if body.name is not None:
        updates.append("name = %s")
        params.append(body.name.strip())
    if body.role is not None:
        updates.append("role = %s")
        params.append(body.role)
    if body.availability is not None:
        updates.append("availability = %s")
        params.append(body.availability)
    if body.password is not None and body.password.strip():
        pw = body.password.strip()
        validate_password_strength(pw)
        updates.append("password_hash = %s")
        params.append(hash_password(pw))
    if body.password is not None or body.role is not None:
        updates.append("session_version = coalesce(session_version, 1) + 1")

    if not updates:
        raise HTTPException(status_code=400, detail="No fields provided to update")

    params.append(user_id)
    sql = f"update staff_users set {', '.join(updates)} where id = %s returning id, email, name, role, availability"

    with pool.connection() as conn:
        updated = conn.execute(sql, tuple(params)).fetchone()
        if not updated:
            raise HTTPException(status_code=404, detail="Team member not found")
        if body.password is not None or body.role is not None:
            conn.execute(
                "update staff_sessions set revoked_at = now() where staff_user_id = %s and revoked_at is null",
                (user_id,),
            )

    return {"ok": True, "member": dict(updated)}

@router.delete("/team/{user_id}")
def delete_team_member(
    user_id: int,
    current_user: dict = Depends(require_roles(["admin"])),
):
    if user_id == current_user["id"]:
        raise HTTPException(status_code=400, detail="Cannot delete your own admin account")

    with pool.connection() as conn:
        deleted = conn.execute("delete from staff_users where id = %s returning id, email", (user_id,)).fetchone()
        if not deleted:
            raise HTTPException(status_code=404, detail="Team member not found")

    return {"ok": True, "deleted": dict(deleted)}
