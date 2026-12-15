from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from app.auth import current_user
from app.db import pool
from app.notes import is_pro

router = APIRouter(prefix="/devices", tags=["devices"])

FREE_DEVICE_LIMIT = 2


class DeviceRegisterIn(BaseModel):
    device_id: str = Field(min_length=4, max_length=128)
    device_name: str = Field(default="Web Browser", min_length=1, max_length=120)


def _list_devices_sync(user_id: str) -> list[dict]:
    with pool.connection() as conn:
        rows = conn.execute(
            "select id, device_id, device_name, last_seen_at, created_at "
            "from user_devices where user_id = %s::uuid order by last_seen_at desc, id desc",
            (user_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def _register_device_sync(user_id: str, device_id: str, device_name: str, pro: bool) -> dict:
    clean_id = device_id.strip()
    clean_name = device_name.strip() or "Web Browser"
    with pool.connection() as conn:
        conn.execute("select pg_advisory_xact_lock(hashtext(%s))", (f"devices:{user_id}",))
        existing = conn.execute(
            "select id, device_id, device_name, last_seen_at, created_at "
            "from user_devices where user_id = %s::uuid and device_id = %s",
            (user_id, clean_id),
        ).fetchone()
        if existing:
            updated = conn.execute(
                "update user_devices set device_name = %s, last_seen_at = now() "
                "where id = %s returning id, device_id, device_name, last_seen_at, created_at",
                (clean_name, existing["id"]),
            ).fetchone()
            all_rows = conn.execute(
                "select id, device_id, device_name, last_seen_at, created_at "
                "from user_devices where user_id = %s::uuid order by last_seen_at desc, id desc",
                (user_id,),
            ).fetchall()
            return {
                "ok": True,
                "device": dict(updated),
                "count": len(all_rows),
                "limit": None if pro else FREE_DEVICE_LIMIT,
                "pro": pro,
                "devices": [dict(r) for r in all_rows],
            }

        all_rows = conn.execute(
            "select id, device_id, device_name, last_seen_at, created_at "
            "from user_devices where user_id = %s::uuid order by last_seen_at desc, id desc",
            (user_id,),
        ).fetchall()

        if not pro and len(all_rows) >= FREE_DEVICE_LIMIT:
            raise HTTPException(
                status_code=403,
                detail={
                    "code": "device_limit_reached",
                    "message": (
                        f"Starter plan allows syncing across up to {FREE_DEVICE_LIMIT} devices. "
                        "Remove an older device or upgrade to CloudNotes Pro for unlimited devices."
                    ),
                    "limit": FREE_DEVICE_LIMIT,
                    "devices": [
                        {
                            "id": r["id"],
                            "device_id": r["device_id"],
                            "device_name": r["device_name"],
                            "last_seen_at": r["last_seen_at"].isoformat() if r.get("last_seen_at") else None,
                        }
                        for r in all_rows
                    ],
                },
            )

        inserted = conn.execute(
            "insert into user_devices (user_id, device_id, device_name) "
            "values (%s::uuid, %s, %s) returning id, device_id, device_name, last_seen_at, created_at",
            (user_id, clean_id, clean_name),
        ).fetchone()
        devices = [dict(inserted)] + [dict(r) for r in all_rows]
        return {
            "ok": True,
            "device": dict(inserted),
            "count": len(devices),
            "limit": None if pro else FREE_DEVICE_LIMIT,
            "pro": pro,
            "devices": devices,
        }


def _delete_device_sync(user_id: str, device_id: str) -> bool:
    with pool.connection() as conn:
        n = conn.execute(
            "delete from user_devices where user_id = %s::uuid and device_id = %s",
            (user_id, device_id),
        ).rowcount
        return bool(n)


@router.get("")
async def list_devices(user=Depends(current_user)):
    pro = await run_in_threadpool(is_pro, user["id"])
    devices = await run_in_threadpool(_list_devices_sync, user["id"])
    return {
        "devices": devices,
        "count": len(devices),
        "limit": None if pro else FREE_DEVICE_LIMIT,
        "pro": pro,
    }


@router.post("/register")
async def register_device(body: DeviceRegisterIn, user=Depends(current_user)):
    pro = await run_in_threadpool(is_pro, user["id"])
    return await run_in_threadpool(_register_device_sync, user["id"], body.device_id, body.device_name, pro)


@router.delete("/{device_id}")
async def remove_device(device_id: str, user=Depends(current_user)):
    deleted = await run_in_threadpool(_delete_device_sync, user["id"], device_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Device not found")
    return {"ok": True}
