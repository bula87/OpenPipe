"""Studio on-demand Text-to-Speech endpoints (Listen / tap-to-hear).

Lives with the TTS provider plugin so deleting the plugin removes only these optional
routes without breaking the core Studio chat API. Cross-plugin needs are resolved through
core capabilities (`CAP_LANGUAGE_TAGGER`) and node roles (`media_tts`).
"""
from __future__ import annotations

import logging
from collections import OrderedDict
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.contracts import CAP_LANGUAGE_TAGGER
from app.core.registry import PluginRegistry
from app.database import get_async_db
from app.engine.model_router import list_exposed_models
from app.models.chat_session import ChatMessage, ChatSession
from app.models.pipeline import Pipeline
from app.models.provider import Provider

from .plugin import OpenAITTSPlugin

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/chat-sessions", tags=["chat-sessions"])

_PHRASE_TTS_CACHE: "OrderedDict[tuple[str, str, str], Dict[str, Any]]" = OrderedDict()
_PHRASE_TTS_CACHE_MAX = 256


class SpeakPhraseRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=400)
    lang: str = Field(default="es", min_length=2, max_length=16)


async def _resolve_session_pipeline(db: AsyncSession, sess: ChatSession) -> Pipeline:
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
    return pipeline


def _find_media_node(dag_json: Any, role: str) -> Optional[Dict[str, Any]]:
    nodes = PluginRegistry.find_dag_nodes_by_role(dag_json if isinstance(dag_json, dict) else {}, role)
    return nodes[0] if nodes else None


async def _build_tts_config(db: AsyncSession, pipeline: Pipeline) -> Dict[str, Any]:
    tts_node = _find_media_node(pipeline.dag_json, "media_tts")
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
    return merged_cfg


async def speak_message_impl(db: AsyncSession, session_id: str, message_id: str) -> Dict[str, Any]:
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

    pipeline = await _resolve_session_pipeline(db, sess)
    merged_cfg = await _build_tts_config(db, pipeline)

    tts_input_override: Optional[str] = None
    lang_node = _find_media_node(pipeline.dag_json, "media_language_guard")
    tagger = PluginRegistry.get_capability(CAP_LANGUAGE_TAGGER) if lang_node is not None else None
    if tagger is not None:
        try:
            override = await tagger.tag_for_session(
                db,
                pipeline_id=pipeline.id,
                session_id=session_id,
                dag_json=pipeline.dag_json,
                lang_cfg=dict(lang_node.get("data") or {}),
                text=text,
            )
            if isinstance(override, str) and override.strip():
                tts_input_override = override
        except Exception as exc:
            logger.debug("On-demand language tagging failed (non-fatal): %s", exc)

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


async def speak_phrase_impl(db: AsyncSession, session_id: str, text: str, lang: str) -> Dict[str, Any]:
    phrase = " ".join((text or "").split()).strip()
    if not phrase:
        raise HTTPException(status_code=400, detail="Phrase text is empty")

    tagger = PluginRegistry.get_capability(CAP_LANGUAGE_TAGGER)
    lang_code = ""
    if tagger is not None:
        try:
            lang_code = tagger.normalize_lang_code(lang) or ""
        except Exception:
            lang_code = ""
    if not lang_code:
        lang_code = (lang or "").strip().lower()[:2] or "es"

    sess = (await db.execute(select(ChatSession).where(ChatSession.id == session_id))).scalar_one_or_none()
    if sess is None:
        raise HTTPException(status_code=404, detail="Chat session not found")

    pipeline = await _resolve_session_pipeline(db, sess)

    cache_key = (str(pipeline.id), lang_code, phrase.lower())
    cached_audio = _PHRASE_TTS_CACHE.get(cache_key)
    if cached_audio is not None:
        _PHRASE_TTS_CACHE.move_to_end(cache_key)
        return {"audio": cached_audio, "cached": True, "lang": lang_code, "text": phrase}

    merged_cfg = await _build_tts_config(db, pipeline)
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


@router.post("/{session_id}/messages/{message_id}/speak")
async def speak_chat_message(
    session_id: str,
    message_id: str,
    db: AsyncSession = Depends(get_async_db),
):
    """On-demand TTS synthesis for an existing assistant message using the session pipeline's TTS node."""
    return await speak_message_impl(db, session_id, message_id)


@router.post("/{session_id}/speak-phrase")
async def speak_chat_phrase(
    session_id: str,
    body: SpeakPhraseRequest,
    db: AsyncSession = Depends(get_async_db),
):
    """Instant on-demand TTS pronunciation for a single tapped word/phrase (e.g. <es>Buenos días</es>)."""
    return await speak_phrase_impl(db, session_id, body.text, body.lang)


class StudioTtsCapability:
    async def speak_message(self, db: Any, session_id: str, message_id: str) -> Dict[str, Any]:
        return await speak_message_impl(db, session_id, message_id)

    async def speak_phrase(self, db: Any, session_id: str, text: str, lang: str) -> Dict[str, Any]:
        return await speak_phrase_impl(db, session_id, text, lang)
