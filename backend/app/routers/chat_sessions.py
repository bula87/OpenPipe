"""Persistent Multi-Device Chat Sessions REST API."""
from __future__ import annotations

import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, desc, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.contracts import CAP_CHAT_COMPLETION
from app.core.registry import PluginRegistry
from app.core.settings import settings
from app.database import get_async_db
from app.engine.model_router import list_exposed_models
from app.models.chat_session import ChatMessage, ChatSession
from app.services.chat_messages import prune_session_messages

router = APIRouter(prefix="/api/v1/chat-sessions", tags=["chat-sessions"])


class ChatSessionCreate(BaseModel):
    model_slug: str = ""
    pipeline_id: Optional[str] = None
    title: Optional[str] = None


class ChatSessionPatch(BaseModel):
    title: Optional[str] = None
    pinned: Optional[bool] = None
    model_slug: Optional[str] = None
    pipeline_id: Optional[str] = None


class SaveTurnBody(BaseModel):
    user_content: str = Field(..., min_length=1)
    assistant_content: str = ""
    run_id: Optional[str] = None
    metadata_json: Optional[Dict[str, Any]] = None


def _auto_title(text: str) -> str:
    cleaned = " ".join((text or "").strip().split())
    if not cleaned:
        return "New Chat"
    return cleaned[:48] + ("…" if len(cleaned) > 48 else "")


def _chat_service() -> Any:
    svc = PluginRegistry.get_capability(CAP_CHAT_COMPLETION)
    if svc is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Chat completion endpoint plugin is not installed.",
        )
    return svc


def _serialize_session(
    row: ChatSession,
    extra_meta: Optional[Dict[str, Any]] = None,
    chat_svc: Any = None,
) -> Dict[str, Any]:
    meta = extra_meta or {}
    is_generating = False
    generating_content = ""
    if chat_svc is not None:
        try:
            is_generating = bool(chat_svc.is_session_generating(row.id))
            generating_content = str(chat_svc.get_generating_content(row.id) or "")
        except Exception:
            pass
    return {
        "id": row.id,
        "title": row.title,
        "model_slug": row.model_slug,
        "pipeline_id": row.pipeline_id,
        "pinned": bool(row.pinned),
        "message_count": int(row.message_count or 0),
        "last_message_preview": row.last_message_preview or "",
        "progression_stage": meta.get("progression_stage"),
        "progression_readiness": meta.get("progression_readiness"),
        "progression_phase": meta.get("progression_phase"),
        "has_active_quiz": meta.get("has_active_quiz"),
        "is_generating": is_generating,
        "generating_content": generating_content,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def _serialize_message(m: ChatMessage) -> Dict[str, Any]:
    return {
        "id": m.id,
        "session_id": m.session_id,
        "role": m.role,
        "content": m.content,
        "run_id": m.run_id,
        "metadata_json": m.metadata_json,
        "created_at": m.created_at.isoformat() if m.created_at else None,
    }


async def _cleanup_session_runtime_state(db: AsyncSession, session_id: str, pipeline_id: Optional[str]) -> None:
    """Delegate per-session runtime state cleanup to registered plugins."""
    await PluginRegistry.run_session_cleared_hooks(db, session_id, pipeline_id)


@router.get("/models")
async def list_studio_models(db: AsyncSession = Depends(get_async_db)):
    """Studio-internal model list for the built-in Chat UI (works even when external /v1 API keys are active)."""
    routes = await list_exposed_models(db)
    data = []
    for r in routes:
        created_ts = int(r.pipeline.created_at.timestamp()) if r.pipeline.created_at else int(time.time())
        dag = r.pipeline.dag_json or {}
        data.append(
            {
                "id": r.model_slug,
                "object": "model",
                "created": created_ts,
                "owned_by": "openpipe",
                "description": r.description,
                "pipeline_id": r.pipeline.id,
                "has_stt": bool(PluginRegistry.find_dag_nodes_by_role(dag, "media_stt")),
                "has_tts": bool(PluginRegistry.find_dag_nodes_by_role(dag, "media_tts")),
            }
        )
    return {"object": "list", "data": data}


@router.post("/completions")
async def studio_chat_completions(
    request: Request,
    x_session_id: Optional[str] = Header(default=None, alias="X-Session-Id"),
    x_openpipe_trace: Optional[str] = Header(default=None, alias="X-OpenPipe-Trace"),
    db: AsyncSession = Depends(get_async_db),
):
    """Studio-internal chat completions endpoint for the built-in Chat UI."""
    svc = _chat_service()
    return await svc(
        request=request,
        db=db,
        x_session_id=x_session_id,
        x_openpipe_trace=x_openpipe_trace,
        x_openpipe_client="web_ui",
        require_api_key=False,
        persist_chat_session=True,
    )


@router.get("")
async def list_chat_sessions(
    model_slug: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    limit: int = Query(default=200, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: AsyncSession = Depends(get_async_db),
):
    stmt = select(ChatSession).order_by(desc(ChatSession.pinned), desc(ChatSession.updated_at))
    if model_slug and model_slug.strip():
        stmt = stmt.where(ChatSession.model_slug == model_slug.strip())
    if search and search.strip():
        pattern = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                ChatSession.title.ilike(pattern),
                ChatSession.last_message_preview.ilike(pattern),
                ChatSession.model_slug.ilike(pattern),
            )
        )
    stmt = stmt.offset(offset).limit(limit)
    rows = (await db.execute(stmt)).scalars().all()

    if not rows:
        return []

    # Batch-enrich via plugin hooks (e.g. live progression stage/readiness/phase)
    session_refs = [{"id": r.id, "pipeline_id": r.pipeline_id} for r in rows]
    meta_by_sid = await PluginRegistry.collect_session_metadata(db, session_refs)
    chat_svc = PluginRegistry.get_capability(CAP_CHAT_COMPLETION)

    return [_serialize_session(r, meta_by_sid.get(r.id), chat_svc) for r in rows]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_chat_session(body: ChatSessionCreate, db: AsyncSession = Depends(get_async_db)):
    now = datetime.now(timezone.utc)
    row = ChatSession(
        id=str(uuid.uuid4()),
        title=(body.title or "New Chat").strip() or "New Chat",
        model_slug=(body.model_slug or "").strip(),
        pipeline_id=(body.pipeline_id or "").strip() or None,
        pinned=False,
        message_count=0,
        last_message_preview="",
        created_at=now,
        updated_at=now,
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return _serialize_session(row, chat_svc=PluginRegistry.get_capability(CAP_CHAT_COMPLETION))


@router.get("/{session_id}")
async def get_chat_session(
    session_id: str,
    limit: int = Query(default=settings.max_messages_per_session, ge=1, le=settings.max_messages_per_session),
    db: AsyncSession = Depends(get_async_db),
):
    row = (await db.execute(select(ChatSession).where(ChatSession.id == session_id))).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Chat session not found")

    msgs = (
        await db.execute(
            select(ChatMessage)
            .where(ChatMessage.session_id == session_id)
            .order_by(ChatMessage.created_at.asc())
            .limit(limit)
        )
    ).scalars().all()

    meta_by_sid = await PluginRegistry.collect_session_metadata(
        db, [{"id": row.id, "pipeline_id": row.pipeline_id}]
    )

    return {
        **_serialize_session(
            row,
            meta_by_sid.get(row.id),
            chat_svc=PluginRegistry.get_capability(CAP_CHAT_COMPLETION),
        ),
        "message_count": max(int(row.message_count or 0), len(msgs)),
        "messages": [_serialize_message(m) for m in msgs],
    }


@router.patch("/{session_id}")
async def update_chat_session(
    session_id: str,
    body: ChatSessionPatch,
    db: AsyncSession = Depends(get_async_db),
):
    row = (await db.execute(select(ChatSession).where(ChatSession.id == session_id))).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Chat session not found")

    if body.title is not None and body.title.strip():
        row.title = body.title.strip()[:160]
    if body.pinned is not None:
        row.pinned = bool(body.pinned)
    if body.model_slug is not None:
        row.model_slug = body.model_slug.strip()
    if body.pipeline_id is not None:
        row.pipeline_id = body.pipeline_id.strip() or None
    row.updated_at = datetime.now(timezone.utc)

    await db.commit()
    await db.refresh(row)
    return _serialize_session(row, chat_svc=PluginRegistry.get_capability(CAP_CHAT_COMPLETION))


@router.post("/{session_id}/turns", status_code=status.HTTP_201_CREATED)
async def save_chat_turn(
    session_id: str,
    body: SaveTurnBody,
    db: AsyncSession = Depends(get_async_db),
):
    row = (await db.execute(select(ChatSession).where(ChatSession.id == session_id))).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Chat session not found")

    now = datetime.now(timezone.utc)
    user_msg = ChatMessage(
        id=str(uuid.uuid4()),
        session_id=session_id,
        role="user",
        content=body.user_content,
        created_at=now,
    )
    asst_msg = ChatMessage(
        id=str(uuid.uuid4()),
        session_id=session_id,
        role="assistant",
        content=body.assistant_content,
        run_id=body.run_id,
        metadata_json=body.metadata_json,
        created_at=now,
    )
    db.add(user_msg)
    db.add(asst_msg)

    if row.message_count == 0 and (not row.title or row.title == "New Chat"):
        row.title = _auto_title(body.user_content)
    row.message_count = int(row.message_count or 0) + 2
    preview_src = body.assistant_content.strip() or body.user_content.strip()
    row.last_message_preview = " ".join(preview_src.split())[:140]
    row.updated_at = now

    await db.flush()
    await prune_session_messages(db, session_id)
    await db.commit()
    await db.refresh(row)
    return {
        "session": _serialize_session(row, chat_svc=PluginRegistry.get_capability(CAP_CHAT_COMPLETION)),
        "user_message": _serialize_message(user_msg),
        "assistant_message": _serialize_message(asst_msg),
    }


@router.post("/{session_id}/clear")
async def clear_chat_session(session_id: str, db: AsyncSession = Depends(get_async_db)):
    row = (await db.execute(select(ChatSession).where(ChatSession.id == session_id))).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Chat session not found")

    await db.execute(delete(ChatMessage).where(ChatMessage.session_id == session_id))
    await _cleanup_session_runtime_state(db, session_id, row.pipeline_id)
    row.message_count = 0
    row.last_message_preview = ""
    row.updated_at = datetime.now(timezone.utc)
    await db.commit()
    return {"cleared": True, "session_id": session_id}


@router.delete("/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_chat_session(session_id: str, db: AsyncSession = Depends(get_async_db)):
    row = (await db.execute(select(ChatSession).where(ChatSession.id == session_id))).scalar_one_or_none()
    if row is None:
        return
    await db.execute(delete(ChatMessage).where(ChatMessage.session_id == session_id))
    await _cleanup_session_runtime_state(db, session_id, row.pipeline_id)
    await db.delete(row)
    await db.commit()
