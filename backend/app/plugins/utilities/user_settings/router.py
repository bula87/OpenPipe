"""User Settings REST API — inspect, edit, or reset per-session user preferences."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_async_db
from app.models.pipeline import Pipeline

from .models import UserSettingsRecord
from .plugin import compute_missing_required, parse_fields_schema

router = APIRouter(prefix="/api/v1/user-settings", tags=["user-settings"])


class UserSettingsUpdateBody(BaseModel):
    settings: Dict[str, Any]


class UserSettingsResetBody(BaseModel):
    pipeline_id: Optional[str] = None
    session_key: Optional[str] = None


def _find_user_settings_node(dag_json: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(dag_json, dict):
        return None
    for node in dag_json.get("nodes") or []:
        if not isinstance(node, dict):
            continue
        data = node.get("data") or {}
        if data.get("plugin_type") == "user_settings":
            return data
    return None


@router.get("")
async def get_user_settings(
    pipeline_id: str = Query(...),
    session_key: str = Query(default="default"),
    db: AsyncSession = Depends(get_async_db),
):
    pipe = (await db.execute(select(Pipeline).where(Pipeline.id == pipeline_id))).scalar_one_or_none()
    node_data = _find_user_settings_node(pipe.dag_json if pipe else None)
    if node_data is None:
        return {
            "enabled": False,
            "pipeline_id": pipeline_id,
            "session_key": session_key,
            "fields": [],
            "settings": {},
            "onboarding_complete": True,
        }

    fields = parse_fields_schema(node_data.get("fields_json"))
    defaults = {f["key"]: f["default"] for f in fields}

    row = (
        await db.execute(
            select(UserSettingsRecord).where(
                UserSettingsRecord.pipeline_id == pipeline_id,
                UserSettingsRecord.session_key == session_key,
            )
        )
    ).scalar_one_or_none()

    merged = {**defaults, **(dict(row.settings_json or {}) if row else {})}
    missing = compute_missing_required(fields, merged)

    return {
        "enabled": True,
        "pipeline_id": pipeline_id,
        "session_key": session_key,
        "fields": fields,
        "settings": merged,
        "onboarding_complete": len(missing) == 0,
        "updated_at": row.updated_at.isoformat() if row and row.updated_at else None,
    }


@router.put("")
async def put_user_settings(
    body: UserSettingsUpdateBody,
    pipeline_id: str = Query(...),
    session_key: str = Query(default="default"),
    db: AsyncSession = Depends(get_async_db),
):
    pipe = (await db.execute(select(Pipeline).where(Pipeline.id == pipeline_id))).scalar_one_or_none()
    node_data = _find_user_settings_node(pipe.dag_json if pipe else None)
    fields: List[Dict[str, Any]] = parse_fields_schema(node_data.get("fields_json")) if node_data else []
    defaults = {f["key"]: f["default"] for f in fields}

    row = (
        await db.execute(
            select(UserSettingsRecord).where(
                UserSettingsRecord.pipeline_id == pipeline_id,
                UserSettingsRecord.session_key == session_key,
            )
        )
    ).scalar_one_or_none()

    existing = dict(row.settings_json or {}) if row else {}
    merged = {**defaults, **existing, **dict(body.settings or {})}
    onboarding_complete = len(compute_missing_required(fields, merged)) == 0

    if row is None:
        row = UserSettingsRecord(
            pipeline_id=pipeline_id,
            session_key=session_key,
            settings_json=merged,
            onboarding_complete=onboarding_complete,
        )
        db.add(row)
    else:
        row.settings_json = merged
        row.onboarding_complete = onboarding_complete
    await db.commit()

    return {
        "enabled": node_data is not None,
        "pipeline_id": pipeline_id,
        "session_key": session_key,
        "fields": fields,
        "settings": merged,
        "onboarding_complete": onboarding_complete,
    }


@router.post("/reset")
async def reset_user_settings(body: UserSettingsResetBody, db: AsyncSession = Depends(get_async_db)):
    if not body.pipeline_id:
        return {"deleted": 0}
    if body.session_key and body.session_key.strip():
        res = await db.execute(
            delete(UserSettingsRecord).where(
                UserSettingsRecord.pipeline_id == body.pipeline_id,
                UserSettingsRecord.session_key == body.session_key.strip(),
            )
        )
    else:
        res = await db.execute(
            delete(UserSettingsRecord).where(UserSettingsRecord.pipeline_id == body.pipeline_id)
        )
    await db.commit()
    return {"deleted": int(res.rowcount or 0)}
