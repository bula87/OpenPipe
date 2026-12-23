"""OpenAI-Compatible Text-to-Speech (TTS) Provider Plugin with Primary + Failover Support.

Works with AIVoice (/v1/audio/speech — Piper, Kokoro, Qwen3-TTS CustomVoice/Clone/Design,
and custom Live Providers), OpenAI TTS, and any OpenAI-compatible speech synthesis API.
"""
from __future__ import annotations

import asyncio
import base64
import logging
import time
import uuid
from typing import Any, Dict, List, Optional

import httpx

from app.core.contracts import CAP_STUDIO_TTS
from app.core.events import stream_event_bus
from app.core.outbound_http import make_safe_async_client
from app.core.protocol import (
    PayloadFormat,
    PipelineMessage,
    StreamType,
    extract_text_data,
    is_pipeline_error_text,
)
from app.core.provider_http import (
    fetch_models_from_upstream,
    format_http_error_detail,
)
from app.core.security import decrypt_secret, validate_outbound_url
from app.core.text import strip_markdown_for_speech
from app.core.trace import get_current_trace
from app.engine.concurrency import provider_gate
from app.plugins.base import BasePlugin
from app.schemas.plugin import IOPortDecl, NodeManifest, PluginManifest

logger = logging.getLogger(__name__)

_shared_client: Optional[httpx.AsyncClient] = None
_DEFAULT_TIMEOUT = 60.0
_RETRYABLE_STATUSES = {429, 500, 502, 503, 504}

_MIME_BY_FORMAT: Dict[str, str] = {
    "mp3": "audio/mpeg",
    "wav": "audio/wav",
    "opus": "audio/ogg",
    "ogg": "audio/ogg",
    "flac": "audio/flac",
    "aac": "audio/aac",
    "pcm": "audio/pcm",
}

_TTS_LANGUAGES = [
    "Auto",
    "English",
    "Polish",
    "Spanish",
    "German",
    "French",
    "Italian",
    "Portuguese",
    "Russian",
    "Japanese",
    "Korean",
    "Chinese",
]


async def _get_client() -> httpx.AsyncClient:
    global _shared_client
    if _shared_client is None or _shared_client.is_closed:
        _shared_client = make_safe_async_client(
            timeout=httpx.Timeout(connect=10.0, read=_DEFAULT_TIMEOUT, write=15.0, pool=10.0),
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


class OpenAITTSPlugin(BasePlugin):
    """OpenAI-compatible Text-to-Speech provider with Primary + Failover execution."""

    @classmethod
    def get_capability(cls, name: str) -> Any:
        if name == CAP_STUDIO_TTS:
            from .router import StudioTtsCapability

            return StudioTtsCapability()
        return None

    @classmethod
    def get_manifest(cls) -> PluginManifest:
        return PluginManifest(
            plugin_id="openai_tts_provider",
            name="OpenAI-Compatible TTS (AIVoice / Piper / Qwen3)",
            plugin_category="provider",
            capability="tts",
            icon="volume-2",
            description=(
                "Synthesizes natural speech audio using any OpenAI-compatible /v1/audio/speech endpoint "
                "(AIVoice Piper/Kokoro/Qwen3, OpenAI TTS, custom Live Providers)."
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
                        "title": "TTS Model",
                        "default": "tts-1",
                        "description": "Model ID or AIVoice Live TTS Provider slug (e.g. piper/pl_PL-gosia-medium, qwen3/0.6b-custom).",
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
                node_type_id="universal_tts",
                name="Text-to-Speech (TTS)",
                node_class="dependent",
                placement="middle",
                roles=["media_tts", "provider_capability"],
                ui_category="AI Models",
                icon="volume-2",
                color="orange",
                description=(
                    "Converts assistant text into speech audio via AIVoice or any OpenAI-compatible TTS provider, "
                    "attaching playable audio while preserving the text transcript."
                ),
                config_schema={
                    "type": "object",
                    "required": ["provider_instance_id"],
                    "properties": {
                        "provider_instance_id": {
                            "type": "string",
                            "title": "Primary TTS Provider",
                            "ui:widget": "capability_instance_selector",
                            "target_capability": "tts",
                            "description": "TTS provider configured on the Providers page (e.g. AIVoice Piper / Qwen3).",
                        },
                        "failover_provider_id": {
                            "type": "string",
                            "title": "Failover TTS Provider (optional)",
                            "ui:widget": "capability_instance_selector",
                            "target_capability": "tts",
                            "description": "Optional fallback TTS provider used if the primary fails.",
                        },
                        "voice": {
                            "type": "string",
                            "title": "Voice Preset or Cloned Voice ID (optional)",
                            "default": "",
                            "placeholder": "alloy, af_heart, Ryan, or voice:<uuid>",
                            "description": "Leave empty for single-voice Piper models or Live Providers with a default voice.",
                        },
                        "language": {
                            "type": "string",
                            "title": "Language",
                            "enum": _TTS_LANGUAGES,
                            "default": "Auto",
                            "description": "Target spoken language (must be supported by the selected TTS model).",
                        },
                        "response_format": {
                            "type": "string",
                            "title": "Audio Format",
                            "enum": ["mp3", "wav", "opus", "flac"],
                            "enumNames": ["MP3 (compact, universal)", "WAV (uncompressed, lowest decode latency)", "Opus / OGG", "FLAC"],
                            "default": "mp3",
                        },
                        "speed": {
                            "type": "number",
                            "title": "Speech Speed",
                            "default": 1.0,
                            "minimum": 0.5,
                            "maximum": 2.0,
                        },
                        "instructions": {
                            "type": "string",
                            "title": "Style / Voice Instructions (optional)",
                            "default": "",
                            "placeholder": "Warm, friendly assistant tone...",
                            "description": "Optional speaking-style prompt (used by Qwen3 CustomVoice / VoiceDesign).",
                        },
                        "strip_markdown": {
                            "type": "boolean",
                            "title": "Strip Markdown Before Speaking",
                            "default": True,
                            "description": "Removes **bold**, headings, code fences, and links so TTS reads clean prose.",
                        },
                        "tts_trigger": {
                            "type": "string",
                            "title": "When to Synthesize Audio",
                            "enum": ["always", "when_audio_input", "when_audio_requested"],
                            "enumNames": [
                                "Always (every turn)",
                                "Only when user sent voice audio (hybrid voice + text)",
                                "Only when caller requested audio modality",
                            ],
                            "default": "always",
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
                        id="text_input",
                        label="Text",
                        io_type="text",
                        stream_modes=["stream", "batch"],
                        required=True,
                    ),
                ],
                io_outputs=[
                    IOPortDecl(
                        id="audio_output",
                        label="Audio + Text",
                        io_type="any",
                        stream_modes=["stream", "batch"],
                        required=True,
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
                    f"{base_url}/audio/speech",
                    headers={**headers, "Content-Type": "application/json"},
                    json={"model": model, "input": "OK", "voice": "alloy", "response_format": "wav"},
                )
                resp.raise_for_status()
                ms = round((time.perf_counter() - t0) * 1000.0, 1)
                extra = f" • {len(resp.content) / 1024:.1f} KB audio"
                return {
                    "ok": True,
                    "latency_ms": ms,
                    "status_code": resp.status_code,
                    "message": f"Connected to {model} ({ms} ms{extra})",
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

    @staticmethod
    async def synthesize_text(
        *,
        config: dict,
        text: str,
        caller_audio: Optional[Dict[str, Any]] = None,
        tts_input_override: Optional[str] = None,
    ) -> tuple[Optional[Dict[str, Any]], Optional[str], str]:
        """Synthesize text via Primary + Failover TTS providers.

        Returns `(audio_dict, error_message, trace_summary)`.
        """
        if tts_input_override and tts_input_override.strip():
            speak_text = tts_input_override.strip()
        else:
            speak_text = strip_markdown_for_speech(text) if bool(config.get("strip_markdown", True)) else text
        if not speak_text.strip():
            speak_text = text.strip()

        c_audio = caller_audio if isinstance(caller_audio, dict) else {}
        voice = str(c_audio.get("voice") or config.get("voice") or "").strip()
        fmt = str(c_audio.get("format") or config.get("response_format") or "mp3").strip().lower()
        if fmt not in _MIME_BY_FORMAT:
            fmt = "mp3"
        try:
            speed = float(c_audio.get("speed") or config.get("speed") or 1.0)
        except (TypeError, ValueError):
            speed = 1.0
        speed = max(0.5, min(2.0, speed))
        language = str(c_audio.get("language") or config.get("language") or "Auto").strip()
        instructions = str(c_audio.get("instructions") or config.get("instructions") or "").strip()
        timeout_secs = max(5.0, float(config.get("request_timeout") or _DEFAULT_TIMEOUT))

        candidates: List[Dict[str, Any]] = [config]
        fo = config.get("_failover_provider_config")
        if isinstance(fo, dict) and fo.get("base_url"):
            candidates.append(fo)

        last_err = "No TTS provider configured."
        trace = get_current_trace()

        for idx, cand in enumerate(candidates):
            base_url = str(cand.get("base_url") or "").strip().rstrip("/")
            model = str(cand.get("model") or "").strip()
            api_key = decrypt_secret(str(cand.get("api_key") or ""))
            retries = max(0, int(cand.get("retry_attempts", 1) or 0))
            url = f"{base_url}/audio/speech"

            if not base_url or not model:
                last_err = "TTS provider is missing base_url or model."
                continue
            try:
                validate_outbound_url(url)
            except ValueError as exc:
                last_err = f"URL blocked by security policy: {exc}"
                continue

            headers: Dict[str, str] = {"Content-Type": "application/json"}
            if api_key:
                headers["Authorization"] = f"Bearer {api_key}"

            payload: Dict[str, Any] = {
                "model": model,
                "input": speak_text,
                "voice": voice or "alloy",
                "response_format": fmt,
                "speed": speed,
            }
            if language and language.lower() != "auto":
                payload["language"] = language
            if instructions:
                payload["instructions"] = instructions

            for attempt in range(retries + 1):
                try:
                    client = await _get_client()
                    limit = int(cand.get("max_concurrent") or 0)
                    async with provider_gate.slot(base_url, limit):
                        resp = await client.post(
                            url,
                            headers=headers,
                            json=payload,
                            timeout=httpx.Timeout(connect=10.0, read=timeout_secs, write=15.0, pool=10.0),
                        )
                    resp.raise_for_status()
                    audio_bytes = resp.content
                    if not audio_bytes:
                        raise RuntimeError("TTS provider returned empty audio.")

                    if idx > 0 and trace is not None:
                        trace.failover_used = True

                    resp_mime = (resp.headers.get("content-type") or "").split(";", 1)[0].strip().lower()
                    mime = resp_mime if resp_mime.startswith("audio/") else _MIME_BY_FORMAT.get(fmt, "audio/mpeg")
                    b64_audio = base64.b64encode(audio_bytes).decode("ascii")
                    audio_obj = {
                        "id": f"audio_{uuid.uuid4().hex[:16]}",
                        "data": b64_audio,
                        "format": fmt,
                        "mime_type": mime,
                        "transcript": text,
                        "size_bytes": len(audio_bytes),
                    }
                    summary = (
                        f"model={model} fmt={fmt} ({len(audio_bytes) / 1024:.1f} KB)"
                        + (" [failover]" if idx > 0 else "")
                    )
                    return audio_obj, None, summary
                except Exception as exc:
                    last_err = str(exc) or type(exc).__name__
                    if attempt < retries and _is_retryable_exc(exc):
                        await asyncio.sleep(0.35 * (attempt + 1))
                        continue
                    logger.warning("TTS provider %s (%s) failed: %s", base_url, model, exc)
                    break

        return None, last_err, f"TTS failed (text preserved): {last_err[:120]}"

    async def execute_node(
        self,
        node_type_id: str,
        config: dict,
        input_port_id: str | None,
        input_data: Any,
    ) -> Any:
        if node_type_id != "universal_tts":
            return input_data

        message = (
            input_data
            if isinstance(input_data, PipelineMessage)
            else PipelineMessage(
                session_id="",
                source_node_id=config.get("node_id", "universal_tts"),
                format=PayloadFormat.TEXT,
                data=str(input_data),
                context={},
            )
        )

        ctx = dict(message.context or {})

        # Evaluate conditional trigger (always forced ON for /v1/audio/speech and on-demand /speak)
        trigger = str(config.get("tts_trigger") or "always").strip().lower()
        force_tts = bool(ctx.get("force_tts"))
        had_audio_in = bool(ctx.get("had_input_audio"))
        req_modalities = [str(m).lower() for m in (ctx.get("requested_modalities") or [])]
        explicit_text_only = bool(req_modalities) and ("audio" not in req_modalities)
        explicit_audio_requested = "audio" in req_modalities

        should_run = force_tts or (
            not explicit_text_only
            and (
                explicit_audio_requested
                or trigger == "always"
                or (trigger == "when_audio_input" and had_audio_in)
            )
        )

        # Non-blocking stream-through mode: forward every LLM token immediately to egress,
        # then synthesize audio right after the final text token arrives.
        if message.stream_type == StreamType.GENERATOR:
            if not should_run:
                skip_reason = "manual/text-only modality" if explicit_text_only else f"trigger={trigger}"
                ctx["trace_summary"] = f"skipped TTS (stream passthrough, {skip_reason})"
                return PipelineMessage(
                    session_id=message.session_id,
                    source_node_id=config.get("node_id", "universal_tts"),
                    format=message.format,
                    stream_type=StreamType.GENERATOR,
                    data=message.data,
                    context=ctx,
                )

            node_id = config.get("node_id", "universal_tts")
            caller_audio = ctx.get("audio_params") if isinstance(ctx.get("audio_params"), dict) else {}

            async def _stream_through_and_synthesize():
                parts: List[str] = []
                last_ctx = dict(ctx)
                async for chunk in message.data:
                    if isinstance(chunk, PipelineMessage):
                        txt = extract_text_data(chunk)
                        if txt:
                            parts.append(txt)
                        if chunk.context:
                            last_ctx.update(chunk.context)
                        yield chunk
                    elif isinstance(chunk, str):
                        if chunk:
                            parts.append(chunk)
                        yield chunk

                full_text = "".join(parts)
                llm_text = last_ctx.get("llm_text")
                if isinstance(llm_text, str) and len(llm_text) >= len(full_text):
                    full_text = llm_text

                if not full_text.strip() or is_pipeline_error_text(full_text):
                    return

                req_id = str(last_ctx.get("request_id") or "")
                if req_id:
                    await stream_event_bus.emit_stage(req_id, "synthesizing")

                tts_tagged = last_ctx.get("tts_tagged_text")
                audio_obj, tts_err, _summary = await self.synthesize_text(
                    config=config,
                    text=full_text,
                    caller_audio=caller_audio,
                    tts_input_override=tts_tagged if isinstance(tts_tagged, str) else None,
                )
                tail_ctx = dict(last_ctx)
                if audio_obj is not None:
                    tail_ctx["output_audio"] = audio_obj
                elif tts_err:
                    tail_ctx["tts_error"] = tts_err
                yield PipelineMessage(
                    session_id=message.session_id,
                    source_node_id=node_id,
                    format=PayloadFormat.TEXT,
                    stream_type=StreamType.NONE,
                    data="",
                    context=tail_ctx,
                )

            ctx["trace_summary"] = "stream-through text + post-stream TTS"
            return PipelineMessage(
                session_id=message.session_id,
                source_node_id=node_id,
                format=PayloadFormat.TEXT,
                stream_type=StreamType.GENERATOR,
                data=_stream_through_and_synthesize(),
                context=ctx,
            )

        original_text = extract_text_data(message)
        if not original_text.strip() or is_pipeline_error_text(original_text):
            out = PipelineMessage(
                session_id=message.session_id,
                source_node_id=config.get("node_id", "universal_tts"),
                format=PayloadFormat.TEXT,
                stream_type=StreamType.NONE,
                data=original_text,
                context=ctx,
            )
            out.context["trace_summary"] = "skipped TTS (empty or error text)"
            return out

        if not should_run:
            out = PipelineMessage(
                session_id=message.session_id,
                source_node_id=config.get("node_id", "universal_tts"),
                format=PayloadFormat.TEXT,
                stream_type=StreamType.NONE,
                data=original_text,
                context=ctx,
            )
            skip_reason = "manual/text-only modality" if explicit_text_only else f"trigger={trigger}"
            out.context["trace_summary"] = f"skipped TTS ({skip_reason})"
            return out

        req_id = str(ctx.get("request_id") or "")
        if req_id:
            await stream_event_bus.emit_stage(req_id, "synthesizing")

        caller_audio = ctx.get("audio_params") if isinstance(ctx.get("audio_params"), dict) else {}
        tts_tagged = ctx.get("tts_tagged_text")
        audio_obj, tts_err, summary = await self.synthesize_text(
            config=config,
            text=original_text,
            caller_audio=caller_audio,
            tts_input_override=tts_tagged if isinstance(tts_tagged, str) else None,
        )
        if audio_obj is not None:
            ctx["output_audio"] = audio_obj
        elif tts_err:
            ctx["tts_error"] = tts_err

        out = PipelineMessage(
            session_id=message.session_id,
            source_node_id=config.get("node_id", "universal_tts"),
            format=PayloadFormat.TEXT,
            stream_type=StreamType.NONE,
            data=original_text,
            context=ctx,
        )
        out.context["trace_summary"] = summary
        return out
