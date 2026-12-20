"""Progression & Exam Inspector REST API."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_async_db
from app.models.pipeline import Pipeline

from .exam_toolbox import sanitize_exam_for_client
from .models import ProgressionRecord
from .planner import (
    advance_teaching_subphase,
    compute_plan_progress_pct,
    finish_revisit_early,
    jump_to_step,
    resolve_post_revisit_choice,
    skip_active_step_direct,
    switch_step_mode,
)
from .presets import DOMAIN_PRESETS, QUESTION_TYPES_CATALOG, find_stage_index, parse_stages

router = APIRouter(prefix="/api/v1/progression", tags=["progression"])


class ProgressionResetBody(BaseModel):
    pipeline_id: Optional[str] = None
    session_key: Optional[str] = None


class ProgressionOverrideBody(BaseModel):
    current_stage_id: Optional[str] = None
    readiness_score: Optional[int] = None
    phase: Optional[str] = None
    completed_milestones: Optional[List[str]] = None


class ProposeTestBody(BaseModel):
    pipeline_id: str
    session_key: str = "default"


class StepActionBody(BaseModel):
    pipeline_id: str
    session_key: str = "default"
    action: str  # goto_step | skip_direct | finish_revisit | choose_unfinished | choose_sequential
    step_index: Optional[int] = None


_PHASE_SCOPES = {
    "welcome_test_in_progress": "welcome",
    "step_test_in_progress": "step",
    "step_check_in_progress": "step_check",
    "test_in_progress": "stage",
}


def _client_active_exams(row: ProgressionRecord) -> List[Dict[str, Any]]:
    """Return sanitized active exams safe for the UI (supports multiple concurrent quizzes)."""
    raw_tests: List[Dict[str, Any]] = []
    if isinstance(row.active_tests_json, list):
        raw_tests = [t for t in row.active_tests_json if isinstance(t, dict) and t.get("questions")]
    if not raw_tests and isinstance(row.active_test_json, dict) and row.active_test_json.get("questions"):
        scope = str(row.active_test_json.get("exam_scope") or "stage")
        # Only expose legacy single-slot exams that are still valid for the session phase.
        if scope == "practice" or row.phase in _PHASE_SCOPES:
            raw_tests = [row.active_test_json]
    cleaned = [sanitize_exam_for_client(t) for t in raw_tests]
    cleaned = [c for c in cleaned if c is not None]
    expected_scope = _PHASE_SCOPES.get(row.phase)
    if expected_scope:
        cleaned.sort(
            key=lambda e: 0 if str(e.get("exam_scope") or "stage") == expected_scope else 1
        )
    return cleaned


async def _find_pipeline_stages(db: AsyncSession, pipeline_id: str) -> List[Dict[str, Any]]:
    pipe = (await db.execute(select(Pipeline).where(Pipeline.id == pipeline_id))).scalar_one_or_none()
    if pipe is None:
        return []
    for n in (pipe.dag_json or {}).get("nodes") or []:
        nd = n.get("data") or {}
        if nd.get("plugin_type") == "progression_tracker":
            return parse_stages(nd.get("stages_json"))
    return []


@router.get("/presets")
async def list_progression_presets():
    return {
        "presets": list(DOMAIN_PRESETS.values()),
        "question_types": QUESTION_TYPES_CATALOG,
    }


@router.get("")
async def get_progression_state(
    pipeline_id: str = Query(...),
    session_key: str = Query(default="default"),
    db: AsyncSession = Depends(get_async_db),
):
    stages = await _find_pipeline_stages(db, pipeline_id)
    row = (
        await db.execute(
            select(ProgressionRecord).where(
                ProgressionRecord.pipeline_id == pipeline_id,
                ProgressionRecord.session_key == session_key,
            )
        )
    ).scalar_one_or_none()

    if row is None:
        return {
            "enabled": bool(stages),
            "pipeline_id": pipeline_id,
            "session_key": session_key,
            "state": None,
            "stages": [{"id": s["id"], "label": s["label"], "milestones": s["milestones"]} for s in stages],
        }

    active_exams = _client_active_exams(row)
    idx = find_stage_index(stages, row.current_stage_id) if stages else 0
    cur_stage = stages[idx] if stages else {"id": row.current_stage_id, "label": row.current_stage_id, "milestones": []}
    next_stage = stages[idx + 1] if stages and idx + 1 < len(stages) else None
    all_ms = list(cur_stage.get("milestones") or [])
    comp_lower = {m.lower() for m in (row.completed_milestones or [])}
    pending_ms = [m for m in all_ms if m.lower() not in comp_lower]

    return {
        "enabled": True,
        "pipeline_id": pipeline_id,
        "session_key": session_key,
        "stages": [{"id": s["id"], "label": s["label"], "milestones": s["milestones"]} for s in stages],
        "state": {
            "current_stage_id": row.current_stage_id,
            "current_stage_label": cur_stage["label"],
            "stage_index": idx,
            "total_stages": len(stages) or 1,
            "next_stage_id": next_stage["id"] if next_stage else None,
            "next_stage_label": next_stage["label"] if next_stage else None,
            "readiness_score": row.readiness_score,
            "completed_milestones": list(row.completed_milestones or []),
            "pending_milestones": pending_ms,
            "phase": row.phase,
            "welcome_handled": bool(row.welcome_handled),
            "turns_in_stage": row.turns_in_stage,
            "total_turns": row.total_turns,
            "cooldown_remaining": row.cooldown_remaining,
            "plan": row.plan_json,
            "unlocked_achievements": list(row.unlocked_achievements_json or []),
            "active_exam": active_exams[0] if active_exams else None,
            "active_exams": active_exams,
            "last_evaluation": row.last_evaluation_json,
            "assessment_history": list(row.assessment_history_json or []),
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        },
    }


@router.put("")
async def override_progression_state(
    body: ProgressionOverrideBody,
    pipeline_id: str = Query(...),
    session_key: str = Query(default="default"),
    db: AsyncSession = Depends(get_async_db),
):
    stages = await _find_pipeline_stages(db, pipeline_id)
    row = (
        await db.execute(
            select(ProgressionRecord).where(
                ProgressionRecord.pipeline_id == pipeline_id,
                ProgressionRecord.session_key == session_key,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        default_sid = stages[0]["id"] if stages else "stage_1"
        row = ProgressionRecord(
            pipeline_id=pipeline_id,
            session_key=session_key,
            current_stage_id=body.current_stage_id or default_sid,
            readiness_score=body.readiness_score or 0,
            completed_milestones=body.completed_milestones or [],
            phase=body.phase or "active",
            stage_entered_at=datetime.now(timezone.utc),
        )
        db.add(row)
    else:
        if body.current_stage_id is not None:
            row.current_stage_id = body.current_stage_id
        if body.readiness_score is not None:
            row.readiness_score = max(0, min(100, int(body.readiness_score)))
        if body.phase is not None and body.phase in ("active", "test_ready", "test_proposed", "test_in_progress"):
            row.phase = body.phase
        if body.completed_milestones is not None:
            row.completed_milestones = list(body.completed_milestones)
    await db.commit()
    return await get_progression_state(pipeline_id=pipeline_id, session_key=session_key, db=db)


@router.post("/propose-test")
async def force_propose_test(body: ProposeTestBody, db: AsyncSession = Depends(get_async_db)):
    """Quick-test helper for Playground: immediately mark session ready to propose an exam."""
    stages = await _find_pipeline_stages(db, body.pipeline_id)
    row = (
        await db.execute(
            select(ProgressionRecord).where(
                ProgressionRecord.pipeline_id == body.pipeline_id,
                ProgressionRecord.session_key == body.session_key,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        default_sid = stages[0]["id"] if stages else "A1"
        row = ProgressionRecord(
            pipeline_id=body.pipeline_id,
            session_key=body.session_key,
            current_stage_id=default_sid,
            readiness_score=100,
            completed_milestones=[],
            phase="test_ready",
            cooldown_remaining=0,
            stage_entered_at=datetime.now(timezone.utc),
        )
        db.add(row)
    else:
        row.phase = "test_ready"
        row.cooldown_remaining = 0
        row.readiness_score = max(row.readiness_score, 90)
    await db.commit()
    return await get_progression_state(pipeline_id=body.pipeline_id, session_key=body.session_key, db=db)


@router.post("/step-action")
async def step_navigation_action(body: StepActionBody, db: AsyncSession = Depends(get_async_db)):
    """Direct REST step navigation action for UI controls and programmatic tests."""
    row = (
        await db.execute(
            select(ProgressionRecord).where(
                ProgressionRecord.pipeline_id == body.pipeline_id,
                ProgressionRecord.session_key == body.session_key,
            )
        )
    ).scalar_one_or_none()
    if row is not None and isinstance(row.plan_json, dict):
        act = body.action.strip().lower()
        if act == "goto_step" and body.step_index is not None:
            row.plan_json, _ = jump_to_step(row.plan_json, body.step_index)
        elif act == "skip_direct":
            row.plan_json, _ = skip_active_step_direct(row.plan_json)
            row.readiness_score = max(row.readiness_score, compute_plan_progress_pct(row.plan_json))
        elif act == "finish_revisit":
            row.plan_json, _ = finish_revisit_early(row.plan_json)
        elif act == "choose_unfinished":
            row.plan_json, _ = resolve_post_revisit_choice(row.plan_json, "unfinished")
        elif act == "choose_sequential":
            row.plan_json, _ = resolve_post_revisit_choice(row.plan_json, "sequential")
        elif act == "next_subphase":
            row.plan_json, _ = advance_teaching_subphase(row.plan_json)
        elif act == "start_checking":
            row.plan_json, _ = switch_step_mode(row.plan_json, "checking")
        elif act == "back_to_teaching":
            row.plan_json, _ = switch_step_mode(row.plan_json, "teaching")
            if row.phase == "step_check_in_progress":
                row.phase = "active"
                remaining = [
                    t
                    for t in (row.active_tests_json or [])
                    if isinstance(t, dict) and str(t.get("exam_scope") or "stage") != "step_check"
                ]
                row.active_tests_json = remaining or None
                row.active_test_json = remaining[0] if remaining else None
        await db.commit()
    return await get_progression_state(pipeline_id=body.pipeline_id, session_key=body.session_key, db=db)


@router.post("/reset")
async def reset_progression(body: ProgressionResetBody, db: AsyncSession = Depends(get_async_db)):
    if not body.pipeline_id:
        return {"deleted": 0}
    if body.session_key and body.session_key.strip():
        res = await db.execute(
            delete(ProgressionRecord).where(
                ProgressionRecord.pipeline_id == body.pipeline_id,
                ProgressionRecord.session_key == body.session_key.strip(),
            )
        )
    else:
        res = await db.execute(
            delete(ProgressionRecord).where(ProgressionRecord.pipeline_id == body.pipeline_id)
        )
    await db.commit()
    return {"deleted": int(res.rowcount or 0)}
