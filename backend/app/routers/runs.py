"""Pipeline Execution Runs & Live Trace Inspection Router."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.trace import trace_store
from app.database import get_async_db
from app.models.pipeline_run import PipelineRun

router = APIRouter(prefix="/api/v1/runs", tags=["runs"])


@router.get("")
async def list_runs(
    limit: int = Query(default=50, ge=1, le=200),
    model_slug: str = Query(default=""),
    db: AsyncSession = Depends(get_async_db),
):
    stmt = select(PipelineRun).order_by(PipelineRun.created_at.desc()).limit(limit)
    if model_slug.strip():
        stmt = stmt.where(PipelineRun.model_slug == model_slug.strip())
    rows = (await db.execute(stmt)).scalars().all()
    return [
        {
            "run_id": r.id,
            "pipeline_id": r.pipeline_id,
            "pipeline_name": r.pipeline_name,
            "model_slug": r.model_slug,
            "session_id": r.session_id,
            "status": r.status,
            "total_ms": r.total_ms,
            "prompt_tokens": r.prompt_tokens,
            "completion_tokens": r.completion_tokens,
            "total_tokens": r.total_tokens,
            "failover_used": r.failover_used,
            "error": r.error,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]


@router.get("/{run_id}")
async def get_run_trace(run_id: str, db: AsyncSession = Depends(get_async_db)):
    live = trace_store.get(run_id)
    if live is not None:
        return live.to_dict()
    row = (await db.execute(select(PipelineRun).where(PipelineRun.id == run_id))).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Run trace not found")
    return row.trace_json or {
        "run_id": row.id,
        "pipeline_id": row.pipeline_id,
        "model_slug": row.model_slug,
        "status": row.status,
        "total_ms": row.total_ms,
        "steps": [],
    }
