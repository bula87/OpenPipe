"""Working Memory REST API (inspect & clear memory buckets)."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_async_db

from .models import WorkingMemoryMessage, WorkingMemorySummary

router = APIRouter(prefix="/api/v1/working-memory", tags=["working-memory"])


class ClearRequest(BaseModel):
    session_key: Optional[str] = None
    pipeline_id: Optional[str] = None
    session_id: Optional[str] = None


def _resolve_clear_key(body: ClearRequest) -> Optional[str]:
    if body.session_key and body.session_key.strip():
        return body.session_key.strip()
    if body.pipeline_id and body.session_id:
        return f"pipeline:{body.pipeline_id}:session:{body.session_id}"
    if body.pipeline_id:
        return f"pipeline:{body.pipeline_id}"
    return None


def _escape_like_prefix(prefix: str) -> str:
    """Escape LIKE wildcards so a pipeline_id/prefix cannot match unrelated session keys."""
    return prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


@router.get("")
async def get_working_memory(
    pipeline_id: str = Query(...),
    session_id: str = Query(default="default"),
    db: AsyncSession = Depends(get_async_db),
):
    key = f"pipeline:{pipeline_id}:session:{session_id}"
    summary = (
        await db.execute(select(WorkingMemorySummary).where(WorkingMemorySummary.session_key == key))
    ).scalar_one_or_none()
    msgs = (
        await db.execute(
            select(WorkingMemoryMessage)
            .where(WorkingMemoryMessage.session_key == key)
            .order_by(WorkingMemoryMessage.created_at.asc())
        )
    ).scalars().all()
    return {
        "session_key": key,
        "summary_text": summary.summary_text if summary else "",
        "summary_status": summary.summary_status if summary else "idle",
        "messages": [
            {"id": m.id, "role": m.role, "content": m.content, "summarised": m.summarised_at is not None}
            for m in msgs
        ],
    }


@router.post("/clear")
async def clear_working_memory(body: ClearRequest, db: AsyncSession = Depends(get_async_db)):
    key = _resolve_clear_key(body)
    if not key:
        return {"deleted_messages": 0, "deleted_summaries": 0}
    if body.pipeline_id and not body.session_id and not body.session_key:
        # Clear all sessions belonging to this pipeline (including its pipeline-global bucket)
        base = f"pipeline:{body.pipeline_id}"
        escaped = _escape_like_prefix(base)
        pattern = escaped + ":%"
        m_res = await db.execute(
            delete(WorkingMemoryMessage).where(
                (WorkingMemoryMessage.session_key == base)
                | WorkingMemoryMessage.session_key.like(pattern, escape="\\")
            )
        )
        s_res = await db.execute(
            delete(WorkingMemorySummary).where(
                (WorkingMemorySummary.session_key == base)
                | WorkingMemorySummary.session_key.like(pattern, escape="\\")
            )
        )
    else:
        m_res = await db.execute(delete(WorkingMemoryMessage).where(WorkingMemoryMessage.session_key == key))
        s_res = await db.execute(delete(WorkingMemorySummary).where(WorkingMemorySummary.session_key == key))
    await db.commit()
    return {
        "session_key": key,
        "deleted_messages": int(m_res.rowcount or 0),
        "deleted_summaries": int(s_res.rowcount or 0),
    }
