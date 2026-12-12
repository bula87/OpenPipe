"""OpenAI-Compatible HTTP Gateway Router (`/v1/models`, `/v1/chat/completions`)."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import secrets
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.protocol import PayloadFormat, PipelineMessage, StreamType, is_pipeline_error_text
from app.core.rate_limit import get_client_ip, rate_limiter
from app.core.settings import settings
from app.core.trace import RunTrace, trace_store
from app.database import AsyncSessionLocal, get_async_db
from app.engine.concurrency import pipeline_admission_gate
from app.engine.executor import PipelineEngine
from app.engine.model_router import list_exposed_models, resolve_model_route
from app.models.api_key import ApiKey, GatewaySetting
from app.models.chat_session import ChatMessage, ChatSession
from app.routers.api_keys import load_gateway_rate_limits

from .plugin import OpenAIApiPlugin

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v1", tags=["openai-compatible-api"])

# Track background pipeline tasks so post-egress memory/state updaters aren't GC'd
_active_pipeline_tasks: set[asyncio.Task] = set()

# Track chat sessions currently executing a background turn (so reconnecting clients see "Thinking…")
_generating_sessions: Dict[str, int] = {}


def is_session_generating(session_id: str) -> bool:
    return _generating_sessions.get(session_id, 0) > 0


def _extract_last_user_text(messages: List[Dict[str, Any]]) -> str:
    for m in reversed(messages or []):
        if isinstance(m, dict) and m.get("role") == "user":
            content = m.get("content")
            if isinstance(content, str):
                return content
            if isinstance(content, list):
                parts = [
                    str(item.get("text") or "")
                    for item in content
                    if isinstance(item, dict) and item.get("type") == "text"
                ]
                return "\n".join(p for p in parts if p)
    return ""


def _auto_session_title(text: str) -> str:
    cleaned = " ".join((text or "").strip().split())
    if not cleaned:
        return "New Chat"
    return cleaned[:48] + ("…" if len(cleaned) > 48 else "")


_MAX_SESSION_ID_LEN = 128


def _public_error_text(external: bool, run_id: str, detail: str) -> str:
    """Never leak upstream URLs / provider names / internals to external API clients.

    Full detail stays available to the admin in Runs & Traces (keyed by run id).
    """
    if not external:
        return detail
    logger.warning("Pipeline error hidden from external client (run %s): %s", run_id, detail)
    return f"The pipeline could not complete this request (run id: {run_id}). Please try again later."


def _openai_error(
    status_code: int,
    message: str,
    error_type: str = "invalid_request_error",
    code: Optional[str] = None,
    headers: Optional[Dict[str, str]] = None,
):
    return JSONResponse(
        status_code=status_code,
        content={
            "error": {
                "message": message,
                "type": error_type,
                "param": None,
                "code": code,
            }
        },
        headers=headers,
    )


def _extract_bearer(authorization: Optional[str]) -> Optional[str]:
    if not authorization:
        return None
    parts = authorization.strip().split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    return parts[1].strip()


def _hash_key(plaintext: str) -> str:
    return hashlib.sha256(plaintext.encode("utf-8")).hexdigest()


async def _get_allow_open_access(db: AsyncSession) -> bool:
    row = (
        await db.execute(select(GatewaySetting).where(GatewaySetting.key == "allow_open_api_without_keys"))
    ).scalar_one_or_none()
    if row is not None:
        return row.value.lower() in ("1", "true", "yes")
    return settings.allow_open_api_without_keys


async def _authenticate_api_key(
    db: AsyncSession,
    authorization: Optional[str],
    requested_model: Optional[str] = None,
) -> tuple[Optional[JSONResponse], Optional[List[str]], Optional[ApiKey]]:
    """Return (None, allowed_models, api_key_row) when authorized, or (error_response, None, None)."""
    active_count = (
        await db.execute(select(func.count()).select_from(ApiKey).where(ApiKey.is_active.is_(True)))
    ).scalar_one()

    if active_count == 0 and await _get_allow_open_access(db):
        return None, None, None

    token = _extract_bearer(authorization)
    if not token:
        return (
            _openai_error(
                401,
                "Missing Authorization: Bearer <api_key> header.",
                error_type="authentication_error",
                code="invalid_api_key",
            ),
            None,
            None,
        )

    digest = _hash_key(token)
    key_row = (
        await db.execute(select(ApiKey).where(ApiKey.key_hash == digest, ApiKey.is_active.is_(True)))
    ).scalar_one_or_none()
    if key_row is None or not secrets.compare_digest(key_row.key_hash, digest):
        return (
            _openai_error(
                401,
                "Invalid or revoked API key.",
                error_type="authentication_error",
                code="invalid_api_key",
            ),
            None,
            None,
        )

    allowed = list(key_row.allowed_models or [])
    if requested_model and allowed and requested_model not in allowed:
        return (
            _openai_error(
                403,
                f"API key is not authorized for model '{requested_model}'.",
                error_type="permission_error",
                code="model_not_allowed",
            ),
            None,
            None,
        )

    key_row.last_used_at = datetime.now(timezone.utc)
    await db.commit()
    return None, allowed, key_row


@router.get("/models")
async def list_models(
    request: Request,
    authorization: Optional[str] = Header(default=None),
    db: AsyncSession = Depends(get_async_db),
):
    auth_err, allowed_models, key_row = await _authenticate_api_key(db, authorization)
    if auth_err is not None:
        return auth_err

    limits = await load_gateway_rate_limits(db)
    rl_key = key_row.id if key_row is not None else get_client_ip(request)
    ok, retry_after = rate_limiter.check("v1_models", rl_key, limits["models_per_min"], 60)
    if not ok:
        return _openai_error(
            429,
            "Rate limit exceeded for /v1/models. Please retry later.",
            error_type="rate_limit_error",
            code="rate_limit_exceeded",
            headers={"Retry-After": str(retry_after)},
        )

    routes = await list_exposed_models(db)
    if allowed_models:
        allowed_set = set(allowed_models)
        routes = [r for r in routes if r.model_slug in allowed_set]
    data = []
    for r in routes:
        created_ts = int(r.pipeline.created_at.timestamp()) if r.pipeline.created_at else int(time.time())
        data.append(
            {
                "id": r.model_slug,
                "object": "model",
                "created": created_ts,
                "owned_by": "openpipe",
                "description": r.description,
                "pipeline_id": r.pipeline.id,
            }
        )
    return {"object": "list", "data": data}


@router.get("/models/{model_id:path}")
async def get_model(
    model_id: str,
    request: Request,
    authorization: Optional[str] = Header(default=None),
    db: AsyncSession = Depends(get_async_db),
):
    auth_err, _allowed, key_row = await _authenticate_api_key(db, authorization, requested_model=model_id)
    if auth_err is not None:
        return auth_err

    limits = await load_gateway_rate_limits(db)
    rl_key = key_row.id if key_row is not None else get_client_ip(request)
    ok, retry_after = rate_limiter.check("v1_models", rl_key, limits["models_per_min"], 60)
    if not ok:
        return _openai_error(
            429,
            "Rate limit exceeded for /v1/models. Please retry later.",
            error_type="rate_limit_error",
            code="rate_limit_exceeded",
            headers={"Retry-After": str(retry_after)},
        )

    route = await resolve_model_route(db, model_id)
    if route is None:
        return _openai_error(404, f"Model '{model_id}' not found.", code="model_not_found")
    created_ts = int(route.pipeline.created_at.timestamp()) if route.pipeline.created_at else int(time.time())
    return {
        "id": route.model_slug,
        "object": "model",
        "created": created_ts,
        "owned_by": "openpipe",
        "description": route.description,
        "pipeline_id": route.pipeline.id,
    }


@router.post("/chat/completions")
async def chat_completions(
    request: Request,
    authorization: Optional[str] = Header(default=None),
    x_session_id: Optional[str] = Header(default=None, alias="X-Session-Id"),
    x_openpipe_trace: Optional[str] = Header(default=None, alias="X-OpenPipe-Trace"),
    x_openpipe_client: Optional[str] = Header(default=None, alias="X-OpenPipe-Client"),
    db: AsyncSession = Depends(get_async_db),
):
    return await execute_chat_completions(
        request=request,
        db=db,
        authorization=authorization,
        x_session_id=x_session_id,
        x_openpipe_trace=x_openpipe_trace,
        x_openpipe_client=x_openpipe_client,
        require_api_key=True,
    )


async def execute_chat_completions(
    *,
    request: Request,
    db: AsyncSession,
    authorization: Optional[str] = None,
    x_session_id: Optional[str] = None,
    x_openpipe_trace: Optional[str] = None,
    x_openpipe_client: Optional[str] = None,
    require_api_key: bool = True,
    persist_chat_session: bool = False,
):
    raw_body = await request.body()
    if len(raw_body) > settings.max_chat_body_bytes:
        return _openai_error(
            413,
            f"Request payload too large (max {settings.max_chat_body_bytes} bytes).",
            code="payload_too_large",
        )
    try:
        body = json.loads(raw_body.decode("utf-8"))
        if not isinstance(body, dict):
            raise ValueError("Request body must be a JSON object.")
    except Exception as exc:
        return _openai_error(400, f"Invalid JSON body: {exc}")

    model_slug = str(body.get("model") or "").strip()
    if not model_slug:
        return _openai_error(400, "Missing required field 'model'.")

    messages = body.get("messages")
    if not isinstance(messages, list) or len(messages) == 0:
        return _openai_error(400, "Field 'messages' must be a non-empty array.")
    if len(messages) > settings.max_chat_messages:
        return _openai_error(
            400,
            f"Too many messages in request (max {settings.max_chat_messages}).",
        )

    api_key_id: Optional[str] = None
    if require_api_key:
        auth_err, _allowed, key_row = await _authenticate_api_key(db, authorization, requested_model=model_slug)
        if auth_err is not None:
            return auth_err

        api_key_id = key_row.id if key_row is not None else None
        limits = await load_gateway_rate_limits(db)
        eff_per_min = (
            key_row.rate_limit_per_min
            if (key_row is not None and key_row.rate_limit_per_min is not None)
            else limits["chat_per_min"]
        )
        eff_per_day = (
            key_row.rate_limit_per_day
            if (key_row is not None and key_row.rate_limit_per_day is not None)
            else limits["chat_per_day"]
        )

        rl_key = api_key_id or get_client_ip(request)
        ok, retry_after, failed_bucket = rate_limiter.check_many(
            [
                ("v1_chat", rl_key, eff_per_min, 60),
                ("v1_chat_day", rl_key, eff_per_day, 86400),
            ]
        )
        if not ok:
            if failed_bucket == "v1_chat_day":
                msg = f"Daily rate limit ({eff_per_day} req/day) exceeded for /v1/chat/completions. Please retry later."
            else:
                msg = f"Per-minute rate limit ({eff_per_min} req/min) exceeded for /v1/chat/completions. Please retry later."
            return _openai_error(
                429,
                msg,
                error_type="rate_limit_error",
                code="rate_limit_exceeded",
                headers={"Retry-After": str(retry_after)},
            )

    route = await resolve_model_route(db, model_slug)
    if route is None:
        return _openai_error(
            404,
            f"The model '{model_slug}' does not exist or its pipeline is disabled.",
            code="model_not_found",
        )

    stream_requested = bool(body.get("stream", False))
    stream_options = body.get("stream_options") if isinstance(body.get("stream_options"), dict) else {}
    include_stream_usage = bool(stream_options.get("include_usage", False))

    request_id = str(uuid.uuid4())
    completion_id = f"chatcmpl-{uuid.uuid4().hex[:24]}"
    created_ts = int(time.time())
    caller_user = str(body.get("user") or "").strip()
    if len(caller_user) > _MAX_SESSION_ID_LEN or len(x_session_id or "") > _MAX_SESSION_ID_LEN:
        return _openai_error(
            400,
            f"'user' and 'X-Session-Id' must be at most {_MAX_SESSION_ID_LEN} characters.",
            code="invalid_session_id",
        )

    # Capture optional sampling overrides from caller
    caller_params: Dict[str, Any] = {}
    for k in ("temperature", "max_tokens", "top_p", "frequency_penalty", "presence_penalty", "stop", "response_format"):
        if k in body and body[k] is not None:
            caller_params[k] = body[k]

    client_ip = request.client.host if request.client else None

    # Isolate external API sessions per API key so keys cannot hijack Studio sessions or other keys' sessions
    raw_session_id = x_session_id or caller_user or f"{model_slug}:default"
    if require_api_key and api_key_id:
        scoped_session_id = f"key_{api_key_id[:12]}:{raw_session_id}"
        scoped_header_session = f"key_{api_key_id[:12]}:{x_session_id}" if x_session_id else ""
        scoped_caller_user = f"key_{api_key_id[:12]}:{caller_user}" if caller_user else ""
    else:
        scoped_session_id = raw_session_id
        scoped_header_session = x_session_id or ""
        scoped_caller_user = caller_user

    trace = RunTrace(
        run_id=request_id,
        pipeline_id=route.pipeline.id,
        pipeline_name=route.pipeline.name,
        model_slug=model_slug,
        session_id=scoped_session_id,
    )
    trace_store.register(trace)

    initial_message = PipelineMessage(
        session_id=scoped_session_id,
        source_node_id=route.ingress_node_id,
        format=PayloadFormat.TEXT,
        stream_type=StreamType.NONE,
        data="",
        context={
            "request_id": request_id,
            "pipeline_id": route.pipeline.id,
            "model_slug": model_slug,
            "incoming_messages": messages,
            "header_session_id": scoped_header_session,
            "caller_user": scoped_caller_user,
            "caller_params": caller_params,
            "client_ip": client_ip,
            "client_mode": "web_ui" if (not require_api_key and (x_openpipe_client or "").strip().lower() == "web_ui") else "openai_api",
            "stream_requested": stream_requested,
        },
    )

    bridge = OpenAIApiPlugin.register_bridge(request_id)

    # Server-side Studio Chat persistence: save the user message BEFORE running the pipeline
    # so disconnecting / closing a mobile browser mid-response NEVER loses the turn!
    persisted_session_id: Optional[str] = None
    raw_user_text = _extract_last_user_text(messages)
    display_user_text = str(body.get("openpipe_display_user_content") or "").strip() or raw_user_text
    if persist_chat_session and x_session_id and display_user_text.strip():
        sess_row = (
            await db.execute(select(ChatSession).where(ChatSession.id == x_session_id))
        ).scalar_one_or_none()
        if sess_row is not None:
            now_user = datetime.now(timezone.utc)
            db.add(
                ChatMessage(
                    id=str(uuid.uuid4()),
                    session_id=sess_row.id,
                    role="user",
                    content=display_user_text,
                    created_at=now_user,
                )
            )
            if int(sess_row.message_count or 0) == 0 and (not sess_row.title or sess_row.title == "New Chat"):
                sess_row.title = _auto_session_title(display_user_text)
            sess_row.message_count = int(sess_row.message_count or 0) + 1
            sess_row.last_message_preview = " ".join(display_user_text.strip().split())[:140]
            sess_row.updated_at = now_user
            await db.commit()
            persisted_session_id = sess_row.id
            _generating_sessions[persisted_session_id] = _generating_sessions.get(persisted_session_id, 0) + 1

    engine = PipelineEngine(
        route.pipeline.dag_json,
        pipeline_id=route.pipeline.id,
        pipeline_name=route.pipeline.name,
        model_slug=model_slug,
        trace=trace,
    )

    async def _persist_assistant_reply() -> None:
        if not persisted_session_id:
            return
        try:
            assistant_text = "".join(bridge.collected_parts)
            if not assistant_text and bridge.error_message:
                assistant_text = f"[Pipeline Error]: {bridge.error_message}"

            metadata_json: Optional[Dict[str, Any]] = None
            if "[OPENPIPE_EXAM_SUBMISSION]" in raw_user_text:
                try:
                    from app.plugins.utilities.progression.models import ProgressionState

                    async with AsyncSessionLocal() as prog_db:
                        prog_row = (
                            await prog_db.execute(
                                select(ProgressionState).where(
                                    ProgressionState.pipeline_id == route.pipeline.id,
                                    ProgressionState.session_key == persisted_session_id,
                                )
                            )
                        ).scalar_one_or_none()
                        if prog_row and isinstance(prog_row.state_json, dict):
                            last_eval = prog_row.state_json.get("last_evaluation")
                            if isinstance(last_eval, dict) and last_eval.get("type") in (
                                "exam",
                                "welcome_placement",
                                "step_test",
                                "step_check",
                            ):
                                metadata_json = {"exam_result": last_eval}
                except Exception as exc:
                    logger.debug("Could not attach exam_result metadata to persisted message: %s", exc)

            async with AsyncSessionLocal() as save_db:
                sess_row = (
                    await save_db.execute(select(ChatSession).where(ChatSession.id == persisted_session_id))
                ).scalar_one_or_none()
                if sess_row is None:
                    return
                now_asst = datetime.now(timezone.utc)
                save_db.add(
                    ChatMessage(
                        id=str(uuid.uuid4()),
                        session_id=persisted_session_id,
                        role="assistant",
                        content=assistant_text,
                        run_id=request_id,
                        metadata_json=metadata_json,
                        created_at=now_asst,
                    )
                )
                sess_row.message_count = int(sess_row.message_count or 0) + 1
                preview_src = assistant_text.strip() or display_user_text.strip()
                sess_row.last_message_preview = " ".join(preview_src.split())[:140]
                sess_row.updated_at = now_asst
                await save_db.commit()
        except Exception as exc:
            logger.error("Failed to persist background assistant reply for session %s: %s", persisted_session_id, exc)
        finally:
            remaining = _generating_sessions.get(persisted_session_id, 1) - 1
            if remaining <= 0:
                _generating_sessions.pop(persisted_session_id, None)
            else:
                _generating_sessions[persisted_session_id] = remaining

    async def _run_pipeline():
        try:
            async with pipeline_admission_gate.slot():
                await engine.execute(route.ingress_node_id, initial_message)
        except Exception as exc:
            await bridge.finish(error=str(exc), finish_reason="error")
        finally:
            if not bridge.completed:
                await bridge.finish(
                    error="Pipeline finished without reaching an OpenAI API Output node.",
                    finish_reason="error",
                )
            await _persist_assistant_reply()
            OpenAIApiPlugin.discard_bridge(request_id)

    task = asyncio.create_task(_run_pipeline())
    _active_pipeline_tasks.add(task)
    task.add_done_callback(lambda t: _active_pipeline_tasks.discard(t))

    response_headers = {"X-OpenPipe-Run-Id": request_id}

    if stream_requested:
        async def _sse_generator():
            sent_role = False
            final_usage: Optional[Dict[str, Any]] = None
            try:
                while True:
                    event = await bridge.queue.get()
                    if event.error:
                        err_chunk = {
                            "id": completion_id,
                            "object": "chat.completion.chunk",
                            "created": created_ts,
                            "model": model_slug,
                            "choices": [
                                {
                                    "index": 0,
                                    "delta": {"content": f"\n[Pipeline Error]: {_public_error_text(require_api_key, request_id, str(event.error))}"},
                                    "finish_reason": "stop",
                                }
                            ],
                        }
                        yield f"data: {json.dumps(err_chunk, ensure_ascii=False)}\n\n"
                        break

                    if event.delta:
                        out_delta = event.delta
                        if require_api_key and is_pipeline_error_text(out_delta):
                            out_delta = _public_error_text(True, request_id, out_delta)
                        delta_obj: Dict[str, Any] = {"content": out_delta}
                        if not sent_role:
                            delta_obj["role"] = "assistant"
                            sent_role = True
                        chunk = {
                            "id": completion_id,
                            "object": "chat.completion.chunk",
                            "created": created_ts,
                            "model": model_slug,
                            "choices": [{"index": 0, "delta": delta_obj, "finish_reason": None}],
                        }
                        yield f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n"

                    if event.done:
                        final_usage = event.usage
                        stop_chunk = {
                            "id": completion_id,
                            "object": "chat.completion.chunk",
                            "created": created_ts,
                            "model": model_slug,
                            "choices": [{"index": 0, "delta": {}, "finish_reason": event.finish_reason}],
                        }
                        yield f"data: {json.dumps(stop_chunk, ensure_ascii=False)}\n\n"
                        if (include_stream_usage or bridge.include_usage) and final_usage:
                            usage_chunk = {
                                "id": completion_id,
                                "object": "chat.completion.chunk",
                                "created": created_ts,
                                "model": model_slug,
                                "choices": [],
                                "usage": {
                                    "prompt_tokens": int(final_usage.get("prompt_tokens") or 0),
                                    "completion_tokens": int(final_usage.get("completion_tokens") or 0),
                                    "total_tokens": int(final_usage.get("total_tokens") or 0),
                                },
                            }
                            yield f"data: {json.dumps(usage_chunk, ensure_ascii=False)}\n\n"
                        break
                yield "data: [DONE]\n\n"
            except asyncio.CancelledError:
                # Client disconnected mid-stream (e.g. mobile browser closed); let _run_pipeline() finish in background!
                return

        return StreamingResponse(
            _sse_generator(),
            media_type="text/event-stream",
            headers={
                **response_headers,
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    # Non-streaming JSON response
    parts: List[str] = []
    final_usage: Optional[Dict[str, Any]] = None
    finish_reason = "stop"
    error_text: Optional[str] = None
    try:
        while True:
            event = await bridge.queue.get()
            if event.delta:
                parts.append(event.delta)
            if event.done:
                final_usage = event.usage
                finish_reason = event.finish_reason
                error_text = event.error
                break
    except asyncio.CancelledError:
        return JSONResponse(content={}, status_code=499)

    if error_text and not parts:
        return _openai_error(
            502,
            _public_error_text(require_api_key, request_id, str(error_text)),
            error_type="server_error",
            code="pipeline_error",
        )

    full_content = "".join(parts)
    if require_api_key and is_pipeline_error_text(full_content):
        return _openai_error(
            502,
            _public_error_text(True, request_id, full_content),
            error_type="server_error",
            code="pipeline_error",
        )
    payload: Dict[str, Any] = {
        "id": completion_id,
        "object": "chat.completion",
        "created": created_ts,
        "model": model_slug,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": full_content},
                "finish_reason": finish_reason,
            }
        ],
    }
    if bridge.include_usage:
        u = final_usage or {}
        pt = int(u.get("prompt_tokens") or 0)
        ct = int(u.get("completion_tokens") or max(1, len(full_content) // 4))
        tt = int(u.get("total_tokens") or (pt + ct))
        payload["usage"] = {"prompt_tokens": pt, "completion_tokens": ct, "total_tokens": tt}

    return JSONResponse(content=payload, headers=response_headers)
