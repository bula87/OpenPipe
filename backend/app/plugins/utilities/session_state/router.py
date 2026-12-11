"""Session State REST API — inspect, manually edit, or reset structured session state."""
from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_async_db

from .models import SessionStateRecord

router = APIRouter(prefix="/api/v1/session-state", tags=["session-state"])


class ResetRequest(BaseModel):
    pipeline_id: Optional[str] = None
    session_key: Optional[str] = None


class StateUpdateBody(BaseModel):
    state: Dict[str, Any]


@router.get("")
async def get_session_state(
    pipeline_id: str = Query(...),
    session_key: str = Query(default="default"),
    db: AsyncSession = Depends(get_async_db),
):
    row = (
        await db.execute(
            select(SessionStateRecord).where(
                SessionStateRecord.pipeline_id == pipeline_id,
                SessionStateRecord.session_key == session_key,
            )
        )
    ).scalar_one_or_none()
    return {
        "pipeline_id": pipeline_id,
        "session_key": session_key,
        "state": dict(row.state_json) if row else {},
        "updated_at": row.updated_at.isoformat() if row and row.updated_at else None,
    }


@router.put("")
async def put_session_state(
    body: StateUpdateBody,
    pipeline_id: str = Query(...),
    session_key: str = Query(default="default"),
    db: AsyncSession = Depends(get_async_db),
):
    row = (
        await db.execute(
            select(SessionStateRecord).where(
                SessionStateRecord.pipeline_id == pipeline_id,
                SessionStateRecord.session_key == session_key,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        row = SessionStateRecord(pipeline_id=pipeline_id, session_key=session_key, state_json=dict(body.state))
        db.add(row)
    else:
        row.state_json = dict(body.state)
    await db.commit()
    return {"pipeline_id": pipeline_id, "session_key": session_key, "state": row.state_json}


@router.post("/reset")
async def reset_session_state(body: ResetRequest, db: AsyncSession = Depends(get_async_db)):
    if not body.pipeline_id:
        return {"deleted": 0}
    if body.session_key and body.session_key.strip():
        res = await db.execute(
            delete(SessionStateRecord).where(
                SessionStateRecord.pipeline_id == body.pipeline_id,
                SessionStateRecord.session_key == body.session_key.strip(),
            )
        )
    else:
        res = await db.execute(
            delete(SessionStateRecord).where(SessionStateRecord.pipeline_id == body.pipeline_id)
        )
    await db.commit()
    return {"deleted": int(res.rowcount or 0)}
