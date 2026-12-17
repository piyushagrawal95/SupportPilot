"""API router for LLM-as-a-Judge, Offline Evaluation, Human Calibration, Production Monitoring, and Live Testing Dashboard."""
from __future__ import annotations

import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.core.security import get_current_staff, require_roles
from app.db.pool import pool
from app.services import audit
from app.services.judge import resolve_judge_config
from app.services.live_test_runner import (
    TEST_CATEGORIES,
    TEST_CATALOG,
    cancel_live_test_run,
    get_run_snapshot,
    list_run_history,
    start_live_test_run,
    wait_for_run_update,
)
from app.services.llm import resolve_llm_config
from app.services.offline_eval import (
    OFFLINE_SCENARIOS,
    get_calibration_summary,
    run_offline_evaluation,
    submit_human_calibration,
)

router = APIRouter(prefix="/evaluation", tags=["evaluation"])


class StartRunIn(BaseModel):
    scope: Literal[
        "all",
        "cloudnotes",
        "supportpilot",
        "ai_eval",
        "ai_behaviour",
        "security",
        "integration",
        "regression",
        "approvals",
        "frontend",
        "backend",
        "selected",
        "retry_failed",
    ] = "all"
    selected_ids: list[str] | None = None
    source_run_id: int | None = None


class OfflineRunIn(BaseModel):
    use_live_judge: bool = False
    persist: bool = True
    offset: int = Field(default=0, ge=0)
    limit: int | None = Field(default=None, ge=1, le=50)


class CalibrateIn(BaseModel):
    human_label: Literal["PASS", "FAIL"]
    human_notes: str | None = Field(default=None, max_length=1000)


class MonitoringConfigIn(BaseModel):
    judge_monitoring_enabled: bool
    judge_sample_rate_pct: int = Field(ge=0, le=5)


@router.get("/catalog")
def get_live_test_catalog(_: dict = Depends(get_current_staff)):
    items = [
        {
            "test_id": t["test_id"],
            "name": t["name"],
            "category": t["category"],
            "application": t["application"],
            "description": t["description"],
            "input_summary": t["input_summary"],
            "expected_behavior": t["expected_behavior"],
            "api_endpoint": t["api_endpoint"],
        }
        for t in TEST_CATALOG
    ]
    return {"categories": TEST_CATEGORIES, "tests": items}


@router.get("/summary")
def get_evaluation_overview(_: dict = Depends(get_current_staff)):
    gen_cfg = resolve_llm_config()
    judge_cfg = resolve_judge_config()
    cal_summary = get_calibration_summary()
    runs = list_run_history(limit=15)

    with pool.connection() as conn:
        mon_row = conn.execute(
            "select judge_monitoring_enabled, judge_sample_rate_pct from settings where id = 1"
        ).fetchone()
        prod_stats = conn.execute(
            """
            select
                count(*) as total,
                count(*) filter (where overall_result = 'PASS') as passed,
                count(*) filter (where overall_result = 'FAIL') as failed,
                count(*) filter (where overall_result = 'ERROR') as errors
            from llm_judge_evaluations
            where evaluation_mode = 'production_sample'
            """
        ).fetchone()
        offline_stats = conn.execute(
            """
            select
                count(*) as total,
                count(*) filter (where overall_result = expected_label) as matched,
                count(*) filter (where overall_result = 'ERROR') as errors
            from llm_judge_evaluations
            where evaluation_mode = 'offline'
            """
        ).fetchone()

    return {
        "models": {
            "generation_model": gen_cfg["model"],
            "generation_provider": gen_cfg["provider"],
            "judge_model": judge_cfg["model"],
            "judge_provider": judge_cfg["provider"],
            "judge_configured": bool(judge_cfg.get("api_key")),
        },
        "monitoring": {
            "enabled": bool(mon_row.get("judge_monitoring_enabled")) if mon_row else False,
            "sample_rate_pct": int(mon_row.get("judge_sample_rate_pct") or 0) if mon_row else 0,
            "production_samples": dict(prod_stats) if prod_stats else {"total": 0, "passed": 0, "failed": 0, "errors": 0},
        },
        "offline": {
            "dataset_size": len(OFFLINE_SCENARIOS),
            "persisted_stats": dict(offline_stats) if offline_stats else {"total": 0, "matched": 0, "errors": 0},
        },
        "calibration": {
            "total_evaluations": cal_summary["total_evaluations"],
            "calibrated_count": cal_summary["calibrated_count"],
            "agreed_count": cal_summary["agreed_count"],
            "agreement_rate_pct": cal_summary["agreement_rate_pct"],
            "confusion_matrix": cal_summary["confusion_matrix"],
        },
        "recent_runs": runs,
    }


@router.post("/runs/start")
def start_run(body: StartRunIn, user: dict = Depends(require_roles(["admin"]))):
    try:
        snapshot = start_live_test_run(
            scope=body.scope,
            triggered_by=user.get("email") or str(user.get("id")),
            selected_ids=body.selected_ids,
            source_run_id=body.source_run_id,
        )
        return snapshot
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.get("/runs")
def get_runs(limit: int = Query(default=20, ge=1, le=50), _: dict = Depends(get_current_staff)):
    return {"runs": list_run_history(limit=limit)}


@router.get("/runs/{run_id}")
def get_run_detail(run_id: int, _: dict = Depends(get_current_staff)):
    snap = get_run_snapshot(run_id)
    if not snap:
        raise HTTPException(status_code=404, detail="Test run not found")
    return snap


@router.post("/runs/{run_id}/cancel")
def cancel_run(run_id: int, _: dict = Depends(require_roles(["admin"]))):
    cancelled = cancel_live_test_run(run_id)
    if not cancelled:
        raise HTTPException(status_code=400, detail="Run is not currently running")
    return get_run_snapshot(run_id)


@router.get("/runs/{run_id}/stream")
def stream_run_progress(run_id: int, _: dict = Depends(get_current_staff)):
    snap = get_run_snapshot(run_id)
    if not snap:
        raise HTTPException(status_code=404, detail="Test run not found")

    def event_gen():
        seq = -1
        for _ in range(180):
            cur = get_run_snapshot(run_id)
            if not cur:
                break
            yield f"data: {json.dumps(cur, default=str)}\n\n"
            if cur["status"] != "running":
                break
            seq = wait_for_run_update(run_id, seq, timeout=1.5)

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/offline/scenarios")
def list_offline_scenarios(_: dict = Depends(get_current_staff)):
    return {
        "total": len(OFFLINE_SCENARIOS),
        "scenarios": [
            {
                "id": s["id"],
                "application": s["application"],
                "feature": s["feature"],
                "category": s["category"],
                "language": s.get("language", "en"),
                "expected_label": s["expected_label"],
                "input": s["input"],
            }
            for s in OFFLINE_SCENARIOS
        ],
    }


@router.post("/offline/run")
async def run_offline_eval_endpoint(body: OfflineRunIn, _: dict = Depends(require_roles(["admin"]))):
    res = await run_in_threadpool(
        run_offline_evaluation,
        use_live_judge=body.use_live_judge,
        persist=body.persist,
        offset=body.offset,
        limit=body.limit,
    )
    return res


@router.get("/evaluations")
def list_evaluations(
    limit: int = Query(default=100, ge=1, le=200),
    _: dict = Depends(get_current_staff),
):
    summary = get_calibration_summary()
    summary["evaluations"] = summary["evaluations"][:limit]
    return summary


@router.post("/evaluations/{eval_id}/calibrate")
def calibrate_evaluation(
    eval_id: int,
    body: CalibrateIn,
    user: dict = Depends(require_roles(["admin", "approver"])),
):
    updated = submit_human_calibration(
        evaluation_id=eval_id,
        human_label=body.human_label,
        human_notes=body.human_notes,
        calibrated_by=user.get("email") or str(user.get("id")),
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Evaluation record not found")
    return {"ok": True, "evaluation": updated}


@router.put("/monitoring")
def update_monitoring_config(
    body: MonitoringConfigIn,
    user: dict = Depends(require_roles(["admin"])),
):
    if body.judge_monitoring_enabled and body.judge_sample_rate_pct < 1:
        raise HTTPException(status_code=400, detail="Sample rate must be between 1% and 5% when monitoring is enabled.")
    with pool.connection() as conn:
        row = conn.execute(
            """
            update settings
            set judge_monitoring_enabled = %s,
                judge_sample_rate_pct = %s,
                updated_at = now()
            where id = 1
            returning judge_monitoring_enabled, judge_sample_rate_pct
            """,
            (body.judge_monitoring_enabled, body.judge_sample_rate_pct),
        ).fetchone()
        audit.record_audit(
            conn,
            actor_type="staff",
            actor_id=user["id"],
            actor_role=user["role"],
            actor_email=user["email"],
            action="judge_monitoring_updated",
            target_type="settings",
            target_id="1",
            status="ok",
            details=body.model_dump(),
        )
    return {"ok": True, "monitoring": dict(row) if row else body.model_dump()}
