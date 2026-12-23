"""OpenAI-Compatible Speech-to-Text (STT) Provider Plugin with Primary + Failover Support.

Works with AIVoice (/v1/audio/transcriptions & /v1/audio/translations), OpenAI Whisper,
Groq Whisper, Speaches, and any OpenAI-compatible audio transcription server.
"""
from __future__ import annotations

import asyncio
import base64
import logging
import time
from typing import Any, Dict, List, Optional, Tuple

import httpx

from app.core.events import stream_event_bus
from app.core.llm_context import merge_llm_context
from app.core.outbound_http import make_safe_async_client
from app.core.provider_http import (
    fetch_models_from_upstream,
    format_http_error_detail,
    make_tiny_silence_wav,
)
from app.core.protocol import PayloadFormat, PipelineMessage, StreamType, extract_text_data
from app.core.security import decrypt_secret, validate_outbound_url
from app.core.trace import get_current_trace
from app.engine.concurrency import provider_gate
from app.plugins.base import BasePlugin
from app.schemas.plugin import IOPortDecl, LlmContextContribution, NodeManifest, PluginManifest

logger = logging.getLogger(__name__)

_shared_client: Optional[httpx.AsyncClient] = None
_DEFAULT_TIMEOUT = 60.0
_RETRYABLE_STATUSES = {429, 500, 502, 503, 504}

_AUDIO_MIME_BY_EXT: Dict[str, str] = {
    "wav": "audio/wav",
    "mp3": "audio/mpeg",
    "ogg": "audio/ogg",
    "opus": "audio/ogg",
    "webm": "audio/webm",
    "flac": "audio/flac",
    "m4a": "audio/mp4",
    "mp4": "audio/mp4",
}

_LANGUAGE_OPTIONS = [
    ("auto", "Auto-detect"),
    ("en", "English (en)"),
    ("pl", "Polish (pl)"),
    ("es", "Spanish (es)"),
    ("de", "German (de)"),
    ("fr", "French (fr)"),
    ("it", "Italian (it)"),
    ("pt", "Portuguese (pt)"),
    ("ru", "Russian (ru)"),
    ("ja", "Japanese (ja)"),
    ("ko", "Korean (ko)"),
    ("zh", "Chinese (zh)"),
]


async def _get_client() -> httpx.AsyncClient:
    global _shared_client
    if _shared_client is None or _shared_client.is_closed:
        _shared_client = make_safe_async_client(
            timeout=httpx.Timeout(connect=10.0, read=_DEFAULT_TIMEOUT, write=30.0, pool=10.0),
            limits=httpx.Limits(max_connections=20, max_keepalive_connections=10, keepalive_expiry=120),
        )
    return _shared_client


async def close_shared_client() -> None:
    global _shared_client
    if _shared_client is not None and not _shared_client.is_closed:
        await _shared_client.aclose()
    _shared_client = None


def _is_retryable_exc(exc: BaseException) -> bool:
    if isinstance(exc, (httpx.TimeoutException, httpx.ConnectError, httpx.NetworkError, httpx.RemoteProtocolError)):
        return True
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code in _RETRYABLE_STATUSES
    return False


def _decode_audio_payload(message: PipelineMessage) -> Optional[Tuple[bytes, str, str]]:
    """Extract (raw_bytes, filename, mime_type) from message context or multimodal content."""
    ctx = message.context or {}
    audio_info = ctx.get("input_audio")

    if not audio_info and isinstance(message.data, list):
        for item in message.data:
            if isinstance(item, dict) and item.get("type") == "input_audio":
                inner = item.get("input_audio")
                if isinstance(inner, dict) and inner.get("data"):
                    audio_info = inner
                    break

    if not audio_info and isinstance(message.data, bytes) and message.data:
        return message.data, "audio.wav", "audio/wav"

    if not isinstance(audio_info, dict):
        return None

    raw = audio_info.get("data")
    fmt = str(audio_info.get("format") or "wav").strip().lower().lstrip(".")
    if fmt == "mpeg":
        fmt = "mp3"
    filename = str(audio_info.get("filename") or f"audio.{fmt or 'wav'}")
    mime = str(audio_info.get("mime_type") or _AUDIO_MIME_BY_EXT.get(fmt, "audio/wav"))

    if isinstance(raw, bytes):
        return (raw, filename, mime) if raw else None
    if isinstance(raw, str) and raw.strip():
        b64_str = raw.strip()
        if b64_str.startswith("data:") and "," in b64_str:
            header, b64_str = b64_str.split(",", 1)
            if ";" in header:
                maybe_mime = header[5:].split(";", 1)[0].strip()
                if maybe_mime:
                    mime = maybe_mime
        decoded = base64.b64decode(b64_str)
        return (decoded, filename, mime) if decoded else None
    return None


class OpenAISTTPlugin(BasePlugin):
    """OpenAI-compatible Speech-to-Text provider with Primary + Failover execution."""

    @classmethod
    def get_manifest(cls) -> PluginManifest:
        return PluginManifest(
            plugin_id="openai_stt_provider",
            name="OpenAI-Compatible STT (AIVoice / Whisper)",
            plugin_category="provider",
            capability="stt",
            icon="mic",
            description=(
                "Transcribes or translates speech audio using any OpenAI-compatible "
                "/v1/audio/transcriptions endpoint (AIVoice, OpenAI Whisper, Vosk, Groq)."
            ),
            instance_schema={
                "type": "object",
                "required": ["base_url", "model"],
                "properties": {
                    "api_key": {
                        "type": "string",
                        "title": "API Key",
                        "ui:widget": "password",
                        "default": "",
                        "description": "Bearer token for AIVoice or OpenAI Audio API.",
                    },
                    "base_url": {
                        "type": "string",
                        "title": "Base URL",
                        "default": "http://localhost:5174/v1",
                        "description": "e.g. http://localhost:5174/v1 (AIVoice) or https://api.openai.com/v1",
                    },
                    "model": {
                        "type": "string",
                        "title": "STT Model",
                        "default": "whisper-1",
                        "description": "Model ID or AIVoice Live STT Provider slug (e.g. whisper/large-v3-turbo, vosk/pl-small).",
                    },
                    "retry_attempts": {
                        "type": "integer",
                        "title": "Retry Attempts",
                        "default": 1,
                        "minimum": 0,
                        "maximum": 5,
                    },
                },
            },
            provided_nodes=[],
            capability_node_blueprint=NodeManifest(
                node_type_id="universal_stt",
                name="Speech-to-Text (STT)",
                node_class="dependent",
                placement="middle",
                roles=["media_stt", "provider_capability"],
                ui_stage="transcribing",
                ui_category="AI Models",
                icon="mic",
                color="cyan",
                description=(
                    "Transcribes incoming audio to text via AIVoice or any OpenAI-compatible STT provider. "
                    "Passes plain text straight through when no audio is attached."
                ),
                config_schema={
                    "type": "object",
                    "required": ["provider_instance_id"],
                    "properties": {
                        "provider_instance_id": {
                            "type": "string",
                            "title": "Primary STT Provider",
                            "ui:widget": "capability_instance_selector",
                            "target_capability": "stt",
                            "description": "STT provider configured on the Providers page (e.g. AIVoice Whisper / Vosk).",
                        },
                        "failover_provider_id": {
                            "type": "string",
                            "title": "Failover STT Provider (optional)",
                            "ui:widget": "capability_instance_selector",
                            "target_capability": "stt",
                            "description": "Optional fallback STT provider used if the primary fails.",
                        },
                        "task": {
                            "type": "string",
                            "title": "Task",
                            "enum": ["transcribe", "translate"],
                            "enumNames": ["Transcribe (keep original language)", "Translate to English"],
                            "default": "transcribe",
                        },
                        "language": {
                            "type": "string",
                            "title": "Language Hint",
                            "enum": [code for code, _ in _LANGUAGE_OPTIONS],
                            "enumNames": [label for _, label in _LANGUAGE_OPTIONS],
                            "default": "auto",
                            "description": "Locking the language (e.g. pl) improves latency and accuracy for short voice commands.",
                        },
                        "prompt": {
                            "type": "string",
                            "title": "Vocabulary / Context Prompt (optional)",
                            "default": "",
                            "placeholder": "Home Assistant, salon, kuchnia, Spotify...",
                            "description": "Optional custom words, names, or phrases to guide recognition.",
                        },
                        "passthrough_text": {
                            "type": "boolean",
                            "title": "Pass Through Plain Text",
                            "default": True,
                            "description": (
                                "When ON, text-only messages skip STT and flow straight downstream so the same "
                                "pipeline works for both voice and text clients."
                            ),
                        },
                        "request_timeout": {
                            "type": "number",
                            "title": "Timeout (seconds)",
                            "default": 60,
                            "minimum": 5,
                            "maximum": 300,
                        },
                    },
                },
                io_inputs=[
                    IOPortDecl(
                        id="audio_input",
                        label="Audio / Text",
                        io_type="any",
                        stream_modes=["batch"],
                        required=True,
                    ),
                ],
                io_outputs=[
                    IOPortDecl(
                        id="text_output",
                        label="Transcript",
                        io_type="text",
                        stream_modes=["batch"],
                        required=True,
                    ),
                ],
                provides_llm_context_vars=[
                    LlmContextContribution(
                        namespace="stt",
                        tag="{{ stt.transcript }}",
                        hint="Raw text transcribed from incoming voice audio.",
                    ),
                    LlmContextContribution(
                        namespace="stt",
                        tag="{{ stt.language }}",
                        hint="Detected or configured spoken language code.",
                    ),
                ],
            ),
        )

    @classmethod
    async def on_app_shutdown(cls) -> None:
        await close_shared_client()

    @classmethod
    async def fetch_provider_models(cls, base_url: str, api_key: str) -> Optional[Dict[str, Any]]:
        return await fetch_models_from_upstream(base_url, api_key)

    @classmethod
    async def test_provider_connection(cls, config: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        base_url = str(config.get("base_url") or "https://api.openai.com/v1").rstrip("/")
        api_key = decrypt_secret(str(config.get("api_key") or ""))
        model = str(config.get("model") or "")
        try:
            validate_outbound_url(base_url)
        except ValueError as exc:
            return {"ok": False, "latency_ms": 0.0, "message": f"URL blocked by security policy: {exc}"}
        headers: Dict[str, str] = {}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        t0 = time.perf_counter()
        timeout_secs = 60.0
        try:
            async with make_safe_async_client(timeout=timeout_secs) as client:
                resp = await client.post(
                    f"{base_url}/audio/transcriptions",
                    headers=headers,
                    data={"model": model, "response_format": "json"},
                    files={"file": ("ping.wav", make_tiny_silence_wav(), "audio/wav")},
                )
                resp.raise_for_status()
                ms = round((time.perf_counter() - t0) * 1000.0, 1)
                return {
                    "ok": True,
                    "latency_ms": ms,
                    "status_code": resp.status_code,
                    "message": f"Connected to {model} ({ms} ms)",
                }
        except httpx.TimeoutException:
            ms = round((time.perf_counter() - t0) * 1000.0, 1)
            return {
                "ok": False,
                "latency_ms": ms,
                "message": f"Timed out after {int(timeout_secs)}s — model may still be loading into GPU memory. Try again.",
            }
        except httpx.HTTPStatusError as exc:
            ms = round((time.perf_counter() - t0) * 1000.0, 1)
            detail = ""
            try:
                detail = format_http_error_detail(exc.response.json())
            except Exception:
                pass
            return {"ok": False, "latency_ms": ms, "message": f"HTTP {exc.response.status_code}{detail}"}
        except Exception as exc:
            ms = round((time.perf_counter() - t0) * 1000.0, 1)
            return {"ok": False, "latency_ms": ms, "message": str(exc).strip() or type(exc).__name__}

    async def execute_node(
        self,
        node_type_id: str,
        config: dict,
        input_port_id: str | None,
        input_data: Any,
    ) -> Any:
        if node_type_id != "universal_stt":
            return input_data

        message = (
            input_data
            if isinstance(input_data, PipelineMessage)
            else PipelineMessage(
                session_id="",
                source_node_id=config.get("node_id", "universal_stt"),
                format=PayloadFormat.TEXT,
                data=input_data,
                context={},
            )
        )

        ctx = dict(message.context or {})
        audio_decoded = _decode_audio_payload(message)
        passthrough_text = bool(config.get("passthrough_text", True))

        if audio_decoded is None:
            existing_text = extract_text_data(message)
            if passthrough_text:
                out_msg = PipelineMessage(
                    session_id=message.session_id,
                    source_node_id=config.get("node_id", "universal_stt"),
                    format=PayloadFormat.TEXT,
                    stream_type=StreamType.NONE,
                    data=existing_text,
                    context=ctx,
                )
                out_msg.context["trace_summary"] = "passthrough (no audio)"
                return out_msg
            return PipelineMessage(
                session_id=message.session_id,
                source_node_id=config.get("node_id", "universal_stt"),
                format=PayloadFormat.TEXT,
                stream_type=StreamType.NONE,
                data="[Error STT]: No audio payload provided.",
                context={**ctx, "pipeline_error": True},
            )

        audio_bytes, filename, mime_type = audio_decoded
        task = str(ctx.get("stt_task") or config.get("task") or "transcribe").strip().lower()
        if task not in ("transcribe", "translate"):
            task = "transcribe"
        language = str(ctx.get("stt_language") or config.get("language") or "auto").strip()
        prompt = str(ctx.get("stt_prompt") or config.get("prompt") or "").strip()

        timeout_secs = max(5.0, float(config.get("request_timeout") or _DEFAULT_TIMEOUT))
        candidates: List[Dict[str, Any]] = [config]
        fo = config.get("_failover_provider_config")
        if isinstance(fo, dict) and fo.get("base_url"):
            candidates.append(fo)

        last_err = "No STT provider configured."
        trace = get_current_trace()

        for idx, cand in enumerate(candidates):
            base_url = str(cand.get("base_url") or "").strip().rstrip("/")
            model = str(cand.get("model") or "").strip()
            api_key = decrypt_secret(str(cand.get("api_key") or ""))
            retries = max(0, int(cand.get("retry_attempts", 1) or 0))
            endpoint = "/audio/translations" if task == "translate" else "/audio/transcriptions"
            url = f"{base_url}{endpoint}"

            if not base_url or not model:
                last_err = "STT provider is missing base_url or model."
                continue
            try:
                validate_outbound_url(url)
            except ValueError as exc:
                last_err = f"URL blocked by security policy: {exc}"
                continue

            headers: Dict[str, str] = {}
            if api_key:
                headers["Authorization"] = f"Bearer {api_key}"

            req_fmt = str(ctx.get("stt_response_format") or "json").strip().lower()
            upstream_fmt = "verbose_json" if req_fmt == "verbose_json" else "json"
            form_data: Dict[str, str] = {
                "model": model,
                "response_format": upstream_fmt,
            }
            if task == "transcribe" and language and language.lower() != "auto":
                form_data["language"] = language
            if prompt:
                form_data["prompt"] = prompt

            for attempt in range(retries + 1):
                try:
                    client = await _get_client()
                    limit = int(cand.get("max_concurrent") or 0)
                    async with provider_gate.slot(base_url, limit):
                        resp = await client.post(
                            url,
                            headers=headers,
                            data=form_data,
                            files={"file": (filename, audio_bytes, mime_type)},
                            timeout=httpx.Timeout(connect=10.0, read=timeout_secs, write=30.0, pool=10.0),
                        )
                    resp.raise_for_status()
                    ctype = (resp.headers.get("content-type") or "").lower()
                    if "application/json" in ctype:
                        payload = resp.json()
                        transcript = str(payload.get("text") or "").strip()
                        detected_lang = str(payload.get("language") or language or "auto")
                        duration = float(payload.get("duration") or 0.0)
                        segments = payload.get("segments") if isinstance(payload.get("segments"), list) else []
                    else:
                        transcript = resp.text.strip()
                        detected_lang = language or "auto"
                        duration = 0.0
                        segments = []

                    if idx > 0 and trace is not None:
                        trace.failover_used = True

                    # Preserve any companion text sent alongside input_audio
                    companion_text = extract_text_data(message).strip()
                    combined_text = (
                        f"{companion_text}\n{transcript}".strip()
                        if companion_text and transcript and companion_text != transcript
                        else (transcript or companion_text)
                    )

                    ctx["had_input_audio"] = True
                    ctx["stt_result"] = {
                        "text": transcript,
                        "language": detected_lang,
                        "duration": duration,
                        "segments": segments,
                    }

                    req_id = str(ctx.get("request_id") or "")
                    if req_id and transcript:
                        await stream_event_bus.emit_user_transcript(req_id, transcript, detected_lang)
                    out_msg = PipelineMessage(
                        session_id=message.session_id,
                        source_node_id=config.get("node_id", "universal_stt"),
                        format=PayloadFormat.TEXT,
                        stream_type=StreamType.NONE,
                        data=combined_text,
                        context=ctx,
                    )
                    out_msg.context = merge_llm_context(
                        out_msg,
                        stt={"transcript": transcript, "language": detected_lang},
                    )
                    out_msg.context["trace_summary"] = (
                        f"model={model} lang={detected_lang} ({len(transcript)} chars)"
                        + (" [failover]" if idx > 0 else "")
                    )
                    return out_msg
                except Exception as exc:
                    last_err = str(exc)
                    if attempt < retries and _is_retryable_exc(exc):
                        await asyncio.sleep(0.35 * (attempt + 1))
                        continue
                    logger.warning("STT provider %s (%s) failed: %s", base_url, model, exc)
                    break

        return PipelineMessage(
            session_id=message.session_id,
            source_node_id=config.get("node_id", "universal_stt"),
            format=PayloadFormat.TEXT,
            stream_type=StreamType.NONE,
            data=f"[Error STT]: {last_err}",
            context={**ctx, "pipeline_error": True, "trace_summary": f"STT failed: {last_err[:140]}"},
        )
