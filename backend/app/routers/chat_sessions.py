"""Persistent Multi-Device Chat Sessions REST API."""
from __future__ import annotations

import time
import uuid
from collections import OrderedDict
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.registry import PluginRegistry
from app.database import get_async_db
from app.engine.model_router import list_exposed_models
from app.models.chat_session import ChatMessage, ChatSession
from app.models.pipeline import Pipeline
from app.models.provider import Provider
from app.plugins.endpoints.openai_api.router import (
    execute_chat_completions,
    get_session_generating_content,
    is_session_generating,
)
from app.plugins.providers.openai_tts.plugin import OpenAITTSPlugin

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


def _serialize_session(
    row: ChatSession,
    extra_meta: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    meta = extra_meta or {}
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
        "is_generating": is_session_generating(row.id),
        "generating_content": get_session_generating_content(row.id),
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
        nodes = (r.pipeline.dag_json or {}).get("nodes") or []
        node_types = {(n.get("data") or {}).get("plugin_type") for n in nodes if isinstance(n, dict)}
        data.append(
            {
                "id": r.model_slug,
                "object": "model",
                "created": created_ts,
                "owned_by": "openpipe",
                "description": r.description,
                "pipeline_id": r.pipeline.id,
                "has_stt": "universal_stt" in node_types,
                "has_tts": "universal_tts" in node_types,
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
    return await execute_chat_completions(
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
    db: AsyncSession = Depends(get_async_db),
):
    stmt = select(ChatSession).order_by(desc(ChatSession.pinned), desc(ChatSession.updated_at))
    if model_slug and model_slug.strip():
        stmt = stmt.where(ChatSession.model_slug == model_slug.strip())
    rows = (await db.execute(stmt)).scalars().all()

    if search and search.strip():
        q = search.strip().lower()
        rows = [
            r
            for r in rows
            if q in (r.title or "").lower()
            or q in (r.last_message_preview or "").lower()
            or q in (r.model_slug or "").lower()
        ]

    if not rows:
        return []

    # Batch-enrich via plugin hooks (e.g. live progression stage/readiness/phase)
    session_refs = [{"id": r.id, "pipeline_id": r.pipeline_id} for r in rows]
    meta_by_sid = await PluginRegistry.collect_session_metadata(db, session_refs)

    return [_serialize_session(r, meta_by_sid.get(r.id)) for r in rows]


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
    return _serialize_session(row)


@router.get("/{session_id}")
async def get_chat_session(session_id: str, db: AsyncSession = Depends(get_async_db)):
    row = (await db.execute(select(ChatSession).where(ChatSession.id == session_id))).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Chat session not found")

    msgs = (
        await db.execute(
            select(ChatMessage).where(ChatMessage.session_id == session_id).order_by(ChatMessage.created_at.asc())
        )
    ).scalars().all()

    meta_by_sid = await PluginRegistry.collect_session_metadata(
        db, [{"id": row.id, "pipeline_id": row.pipeline_id}]
    )

    return {
        **_serialize_session(row, meta_by_sid.get(row.id)),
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
    return _serialize_session(row)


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

    await db.commit()
    await db.refresh(row)
    return {
        "session": _serialize_session(row),
        "user_message": _serialize_message(user_msg),
        "assistant_message": _serialize_message(asst_msg),
    }


@router.post("/{session_id}/messages/{message_id}/speak")
async def speak_chat_message(
    session_id: str,
    message_id: str,
    db: AsyncSession = Depends(get_async_db),
):
    """On-demand TTS synthesis for an existing assistant message using the session pipeline's TTS node."""
    sess = (await db.execute(select(ChatSession).where(ChatSession.id == session_id))).scalar_one_or_none()
    if sess is None:
        raise HTTPException(status_code=404, detail="Chat session not found")

    msg = (
        await db.execute(
            select(ChatMessage).where(ChatMessage.id == message_id, ChatMessage.session_id == session_id)
        )
    ).scalar_one_or_none()
    if msg is None:
        raise HTTPException(status_code=404, detail="Chat message not found")

    existing_audio = (msg.metadata_json or {}).get("audio")
    if isinstance(existing_audio, dict) and existing_audio.get("data"):
        return {"audio": existing_audio, "cached": True}

    text = (msg.content or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="Message has no text to speak")

    pipeline: Optional[Pipeline] = None
    if sess.pipeline_id:
        pipeline = (await db.execute(select(Pipeline).where(Pipeline.id == sess.pipeline_id))).scalar_one_or_none()
    if pipeline is None and sess.model_slug:
        routes = await list_exposed_models(db)
        matched = next((r for r in routes if r.model_slug == sess.model_slug), None)
        if matched:
            pipeline = matched.pipeline
    if pipeline is None:
        raise HTTPException(status_code=404, detail="Pipeline for this chat session was not found")

    nodes = (pipeline.dag_json or {}).get("nodes") or []
    tts_node = next((n for n in nodes if (n.get("data") or {}).get("plugin_type") == "universal_tts"), None)
    if tts_node is None:
        raise HTTPException(status_code=400, detail="This pipeline does not have a Text-to-Speech (TTS) node configured")

    node_data = dict(tts_node.get("data") or {})
    pid = str(node_data.get("provider_instance_id") or "").strip()
    if not pid:
        raise HTTPException(status_code=400, detail="The pipeline's TTS node has no TTS provider selected")

    prov = (await db.execute(select(Provider).where(Provider.id == pid))).scalar_one_or_none()
    if prov is None:
        raise HTTPException(status_code=404, detail="Configured TTS provider not found")

    merged_cfg: Dict[str, Any] = dict(prov.config or {})
    for k, v in node_data.items():
        if v in (None, "") and k in merged_cfg:
            continue
        merged_cfg[k] = v

    fo_id = str(node_data.get("failover_provider_id") or "").strip()
    if fo_id:
        fo_prov = (await db.execute(select(Provider).where(Provider.id == fo_id))).scalar_one_or_none()
        if fo_prov is not None:
            merged_cfg["_failover_provider_config"] = dict(fo_prov.config or {})

    tts_input_override: Optional[str] = None
    lang_node = next((n for n in nodes if (n.get("data") or {}).get("plugin_type") == "language_guard"), None)
    if lang_node is not None:
        lang_cfg = dict(lang_node.get("data") or {})
        op_mode = str(lang_cfg.get("operation_mode") or "").strip().lower()
        if not op_mode:
            op_mode = (
                "guard_only"
                if (lang_cfg.get("detection_provider_id") or lang_cfg.get("translation_provider_id"))
                else "tag_for_tts"
            )
        if op_mode in ("tag_for_tts", "guard_and_tag"):
            from app.plugins.utilities.language_guard.plugin import resolve_guard_languages
            from app.plugins.utilities.language_guard.tagger import tag_text_hybrid
            from app.plugins.utilities.user_settings.models import UserSettingsRecord

            us_row = (
                await db.execute(
                    select(UserSettingsRecord).where(
                        UserSettingsRecord.pipeline_id == pipeline.id,
                        UserSettingsRecord.session_key == session_id,
                    )
                )
            ).scalar_one_or_none()
            sys_vars: Dict[str, Any] = {}
            vars_node = next((n for n in nodes if (n.get("data") or {}).get("plugin_type") == "custom_variables"), None)
            if vars_node:
                raw_vars = str((vars_node.get("data") or {}).get("variables") or "")
                for line in raw_vars.splitlines():
                    if ":" in line:
                        k, v = line.split(":", 1)
                        sys_vars[k.strip()] = v.strip()
            llm_ctx = {
                "user_settings": dict(us_row.settings_json or {}) if us_row else {},
                "system_variables": sys_vars,
            }
            primary_lang, secondary_langs = resolve_guard_languages(lang_cfg, llm_ctx)
            tts_input_override, _tag_note = await tag_text_hybrid(
                text,
                primary_lang=primary_lang,
                secondary_langs=secondary_langs,
                strategy=str(lang_cfg.get("tagging_strategy") or "hybrid"),
                tagger_provider_id=lang_cfg.get("tagger_provider_id"),
                failover_provider_id=lang_cfg.get("failover_provider_id"),
                session_id=session_id,
            )

    audio_obj, tts_err, _summary = await OpenAITTSPlugin.synthesize_text(
        config=merged_cfg,
        text=text,
        tts_input_override=tts_input_override,
    )
    if audio_obj is None:
        raise HTTPException(status_code=502, detail=f"TTS synthesis failed: {tts_err or 'Unknown error'}")

    if len(str(audio_obj.get("data") or "")) <= 2 * 1024 * 1024:
        meta = dict(msg.metadata_json or {})
        meta["audio"] = audio_obj
        msg.metadata_json = meta
        await db.commit()

    return {"audio": audio_obj, "cached": False}


_PHRASE_TTS_CACHE: "OrderedDict[tuple[str, str, str], Dict[str, Any]]" = OrderedDict()
_PHRASE_TTS_CACHE_MAX = 256


class SpeakPhraseRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=400)
    lang: str = Field(default="es", min_length=2, max_length=16)


@router.post("/{session_id}/speak-phrase")
async def speak_chat_phrase(
    session_id: str,
    body: SpeakPhraseRequest,
    db: AsyncSession = Depends(get_async_db),
):
    """Instant on-demand TTS pronunciation for a single tapped word/phrase (e.g. <es>Buenos días</es>)."""
    from app.plugins.utilities.language_guard.tagger import normalize_lang_code

    phrase = " ".join((body.text or "").split()).strip()
    if not phrase:
        raise HTTPException(status_code=400, detail="Phrase text is empty")
    lang_code = normalize_lang_code(body.lang) or "es"

    sess = (await db.execute(select(ChatSession).where(ChatSession.id == session_id))).scalar_one_or_none()
    if sess is None:
        raise HTTPException(status_code=404, detail="Chat session not found")

    pipeline: Optional[Pipeline] = None
    if sess.pipeline_id:
        pipeline = (await db.execute(select(Pipeline).where(Pipeline.id == sess.pipeline_id))).scalar_one_or_none()
    if pipeline is None and sess.model_slug:
        routes = await list_exposed_models(db)
        matched = next((r for r in routes if r.model_slug == sess.model_slug), None)
        if matched:
            pipeline = matched.pipeline
    if pipeline is None:
        raise HTTPException(status_code=404, detail="Pipeline for this chat session was not found")

    cache_key = (str(pipeline.id), lang_code, phrase.lower())
    cached_audio = _PHRASE_TTS_CACHE.get(cache_key)
    if cached_audio is not None:
        _PHRASE_TTS_CACHE.move_to_end(cache_key)
        return {"audio": cached_audio, "cached": True, "lang": lang_code, "text": phrase}

    nodes = (pipeline.dag_json or {}).get("nodes") or []
    tts_node = next((n for n in nodes if (n.get("data") or {}).get("plugin_type") == "universal_tts"), None)
    if tts_node is None:
        raise HTTPException(status_code=400, detail="This pipeline does not have a Text-to-Speech (TTS) node configured")

    node_data = dict(tts_node.get("data") or {})
    pid = str(node_data.get("provider_instance_id") or "").strip()
    if not pid:
        raise HTTPException(status_code=400, detail="The pipeline's TTS node has no TTS provider selected")

    prov = (await db.execute(select(Provider).where(Provider.id == pid))).scalar_one_or_none()
    if prov is None:
        raise HTTPException(status_code=404, detail="Configured TTS provider not found")

    merged_cfg: Dict[str, Any] = dict(prov.config or {})
    for k, v in node_data.items():
        if v in (None, "") and k in merged_cfg:
            continue
        merged_cfg[k] = v

    fo_id = str(node_data.get("failover_provider_id") or "").strip()
    if fo_id:
        fo_prov = (await db.execute(select(Provider).where(Provider.id == fo_id))).scalar_one_or_none()
        if fo_prov is not None:
            merged_cfg["_failover_provider_config"] = dict(fo_prov.config or {})

    tagged_override = f"<{lang_code}>{phrase}</{lang_code}>"
    audio_obj, tts_err, _summary = await OpenAITTSPlugin.synthesize_text(
        config=merged_cfg,
        text=phrase,
        tts_input_override=tagged_override,
    )
    if audio_obj is None:
        raise HTTPException(status_code=502, detail=f"TTS synthesis failed: {tts_err or 'Unknown error'}")

    _PHRASE_TTS_CACHE[cache_key] = audio_obj
    while len(_PHRASE_TTS_CACHE) > _PHRASE_TTS_CACHE_MAX:
        _PHRASE_TTS_CACHE.popitem(last=False)

    return {"audio": audio_obj, "cached": False, "lang": lang_code, "text": phrase}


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
