"""OpenAI-Compatible LLM Provider Plugin with Primary + Failover Support.

Works with OpenAI, OpenRouter, DeepInfra, NVIDIA NIM, Ollama, vLLM, LM Studio,
and any OpenAI-compatible /v1/chat/completions upstream.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any, Dict, List, Optional

import httpx

from app.core.llm_prompt import SYSTEM_PROMPT_PRESETS, compile_messages
from app.core.outbound_http import make_safe_async_client
from app.core.protocol import PayloadFormat, PipelineMessage, StreamType
from app.core.provider_http import (
    fetch_models_from_upstream,
    format_http_error_detail,
)
from app.core.quick_replies import (
    QUICK_REPLIES_SYSTEM_INSTRUCTION,
    QuickReplyStreamFilter,
    extract_quick_replies,
)
from app.core.security import decrypt_secret, validate_outbound_url
from app.core.trace import get_current_trace
from app.engine.concurrency import provider_gate
from app.plugins.base import BasePlugin
from app.schemas.plugin import IOPortDecl, NodeManifest, PluginManifest

logger = logging.getLogger(__name__)

_shared_client: Optional[httpx.AsyncClient] = None
_DEFAULT_TIMEOUT = 120.0
_RETRYABLE_STATUSES = {429, 500, 502, 503, 504}


async def _get_shared_client() -> httpx.AsyncClient:
    global _shared_client
    if _shared_client is None or _shared_client.is_closed:
        _shared_client = make_safe_async_client(
            timeout=httpx.Timeout(connect=10.0, read=_DEFAULT_TIMEOUT, write=10.0, pool=10.0),
            limits=httpx.Limits(max_connections=30, max_keepalive_connections=15, keepalive_expiry=120),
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


def _resolve_timeout(config: dict) -> httpx.Timeout:
    try:
        secs = float(config.get("request_timeout") or _DEFAULT_TIMEOUT)
    except (TypeError, ValueError):
        secs = _DEFAULT_TIMEOUT
    secs = max(5.0, secs)
    return httpx.Timeout(connect=10.0, read=secs, write=10.0, pool=10.0)


def _apply_sampling_and_extras(payload: Dict[str, Any], config: dict, message: PipelineMessage) -> None:
    ctx = message.context or {}
    caller_params = ctx.get("caller_params") if ctx.get("allow_caller_params") else {}
    if not isinstance(caller_params, dict):
        caller_params = {}

    temp = caller_params.get("temperature", config.get("temperature", 0.7))
    if temp not in (None, ""):
        payload["temperature"] = float(temp)

    max_tokens = caller_params.get("max_tokens", config.get("max_tokens"))
    if max_tokens not in (None, ""):
        payload["max_tokens"] = int(max_tokens)

    for key in ("top_p", "frequency_penalty", "presence_penalty"):
        val = caller_params.get(key, config.get(key))
        if val not in (None, ""):
            try:
                payload[key] = float(val)
            except (TypeError, ValueError):
                pass

    stop_raw = caller_params.get("stop", config.get("stop"))
    if isinstance(stop_raw, str) and stop_raw.strip():
        stops = [ln.strip() for ln in stop_raw.splitlines() if ln.strip()]
        if stops:
            payload["stop"] = stops
    elif isinstance(stop_raw, list) and stop_raw:
        payload["stop"] = [str(s) for s in stop_raw if str(s).strip()]

    rf = caller_params.get("response_format")
    if isinstance(rf, dict) and rf:
        payload["response_format"] = rf
    elif config.get("response_format_mode") == "json_object":
        payload["response_format"] = {"type": "json_object"}

    if config.get("enable_thinking") is not None and "enable_thinking" in config:
        ctk = dict(payload.get("chat_template_kwargs") or {})
        ctk["enable_thinking"] = bool(config.get("enable_thinking"))
        payload["chat_template_kwargs"] = ctk

    extra_raw = config.get("extra_body")
    if isinstance(extra_raw, dict) and extra_raw:
        payload.update(extra_raw)
    elif isinstance(extra_raw, str) and extra_raw.strip():
        try:
            parsed = json.loads(extra_raw)
            if isinstance(parsed, dict):
                payload.update(parsed)
        except json.JSONDecodeError:
            logger.warning("openai: invalid extra_body JSON — ignored")


def _extract_usage(raw_usage: Any, messages: List[Dict[str, Any]], output_text: str) -> Dict[str, Any]:
    if isinstance(raw_usage, dict):
        pt = int(raw_usage.get("prompt_tokens") or 0)
        ct = int(raw_usage.get("completion_tokens") or 0)
        tt = int(raw_usage.get("total_tokens") or (pt + ct))
        if tt > 0:
            return {"prompt_tokens": pt, "completion_tokens": ct, "total_tokens": tt, "estimated": False}
    prompt_chars = sum(len(str(m.get("content") or "")) for m in messages)
    pt = max(1, prompt_chars // 4)
    ct = max(1, len(output_text) // 4) if output_text else 0
    return {"prompt_tokens": pt, "completion_tokens": ct, "total_tokens": pt + ct, "estimated": True}


class OpenAIPlugin(BasePlugin):
    """OpenAI-compatible LLM provider with Primary + Failover execution."""

    @classmethod
    def get_manifest(cls) -> PluginManifest:
        return PluginManifest(
            plugin_id="openai_provider",
            name="OpenAI-Compatible LLM",
            plugin_category="provider",
            capability="llm",
            icon="message-square",
            description="Connects to any OpenAI-compatible chat completions API (OpenAI, OpenRouter, Ollama, DeepInfra, vLLM, LM Studio, etc.).",
            instance_schema={
                "type": "object",
                "required": ["base_url", "model"],
                "properties": {
                    "api_key": {
                        "type": "string",
                        "title": "API Key",
                        "ui:widget": "password",
                        "default": "",
                        "description": "Bearer token (leave empty or 'ollama' for local servers that don't require auth).",
                    },
                    "base_url": {
                        "type": "string",
                        "title": "Base URL",
                        "default": "https://api.openai.com/v1",
                        "description": "e.g. https://api.openai.com/v1, https://openrouter.ai/api/v1, http://localhost:11434/v1",
                    },
                    "model": {
                        "type": "string",
                        "title": "Model Name",
                        "default": "gpt-4o-mini",
                    },
                    "request_timeout": {
                        "type": "number",
                        "title": "Request Timeout (seconds)",
                        "default": 120,
                        "minimum": 5,
                    },
                    "max_concurrent": {
                        "type": "integer",
                        "title": "Max Parallel Requests (0 = unlimited)",
                        "default": 0,
                        "minimum": 0,
                    },
                    "retry_attempts": {
                        "type": "integer",
                        "title": "Retry Attempts on Transient Error",
                        "default": 1,
                        "minimum": 0,
                        "maximum": 5,
                    },
                    "retry_delay": {
                        "type": "number",
                        "title": "Retry Delay (seconds)",
                        "default": 1.5,
                        "minimum": 0.2,
                        "maximum": 30,
                    },
                },
            },
            provided_nodes=[],
            capability_node_blueprint=NodeManifest(
                node_type_id="universal_llm",
                name="LLM Processor",
                node_class="dependent",
                placement="middle",
                roles=["provider_capability"],
                ui_stage="thinking",
                ui_category="AI Models",
                icon="message-square",
                color="purple",
                description="Generates responses using a primary LLM provider with optional automatic failover.",
                config_schema={
                    "type": "object",
                    "required": ["provider_instance_id"],
                    "properties": {
                        "provider_instance_id": {
                            "type": "string",
                            "title": "Primary LLM Provider",
                            "ui:widget": "capability_instance_selector",
                            "target_capability": "llm",
                        },
                        "failover_provider_id": {
                            "type": "string",
                            "title": "Failover LLM Provider (optional)",
                            "ui:widget": "capability_instance_selector",
                            "target_capability": "llm",
                            "description": "Automatically used if the primary provider times out or returns 429/5xx.",
                        },
                        "system_prompt": {
                            "type": "string",
                            "title": "System Prompt (Jinja2 template)",
                            "ui:widget": "jinja_template",
                            "ui:options": {
                                "rows": 14,
                                "monospace": True,
                                "presets": SYSTEM_PROMPT_PRESETS,
                            },
                            "default": "",
                            "description": "Sandboxed Jinja2 template. Click variable chips below to insert context from upstream nodes.",
                        },
                        "turn_context_framing": {
                            "type": "string",
                            "title": "Per-Turn Context Framing",
                            "enum": ["trailing_system", "user_prefix", "single_system"],
                            "default": "trailing_system",
                        },
                        "streaming": {
                            "type": "boolean",
                            "title": "Enable Token Streaming",
                            "default": True,
                        },
                        "enable_quick_replies": {
                            "type": "boolean",
                            "title": "Suggest Quick-Reply Chips (Chat UI)",
                            "default": True,
                            "description": "In Studio Chat, instructs the LLM to tag closing questions with clickable fill-to-edit reply chips (ignored for external API calls).",
                        },
                        "temperature": {
                            "type": "number",
                            "title": "Temperature",
                            "default": 0.7,
                            "minimum": 0,
                            "maximum": 2,
                        },
                        "max_tokens": {
                            "type": "integer",
                            "title": "Max Tokens",
                            "default": 2048,
                        },
                        "top_p": {
                            "type": "number",
                            "title": "Top P",
                            "minimum": 0,
                            "maximum": 1,
                        },
                        "response_format_mode": {
                            "type": "string",
                            "title": "Response Format",
                            "enum": ["text", "json_object"],
                            "default": "text",
                        },
                        "stop": {
                            "type": "string",
                            "title": "Stop Sequences (one per line)",
                            "ui:widget": "textarea",
                            "ui:options": {"rows": 2},
                        },
                        "extra_body": {
                            "type": "string",
                            "title": "Extra Body JSON (advanced)",
                            "ui:widget": "textarea",
                            "ui:options": {"rows": 3, "monospace": True},
                            "default": "",
                        },
                    },
                },
                io_inputs=[
                    IOPortDecl(id="text_input", label="Prompt", io_type="text", stream_modes=["stream", "batch"], required=True),
                ],
                io_outputs=[
                    IOPortDecl(id="text_output", label="Reply", io_type="text", stream_modes=["stream", "batch"], required=True),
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
        timeout_secs = 20.0
        try:
            async with make_safe_async_client(timeout=timeout_secs) as client:
                resp = await client.post(
                    f"{base_url}/chat/completions",
                    headers={**headers, "Content-Type": "application/json"},
                    json={"model": model, "messages": [{"role": "user", "content": "Reply with OK"}], "max_tokens": 8},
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

    @classmethod
    def validate_node_config(
        cls,
        node_type_id: str,
        config: Dict[str, Any],
        context: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        if node_type_id == "universal_llm" and not str((config or {}).get("provider_instance_id") or "").strip():
            return [{
                "code": "MISSING_PROVIDER",
                "severity": "error",
                "message": "LLM Processor requires a Primary LLM Provider.",
            }]
        return []

    async def execute_node(
        self,
        node_type_id: str,
        config: dict,
        input_port_id: str | None,
        input_data: Any,
    ) -> Any:
        if node_type_id != "universal_llm":
            return input_data

        message = (
            input_data
            if isinstance(input_data, PipelineMessage)
            else PipelineMessage(
                session_id="",
                source_node_id="universal_llm",
                format=PayloadFormat.TEXT,
                data=str(input_data),
                context={},
            )
        )

        if not config.get("provider_instance_id") and not config.get("base_url"):
            return PipelineMessage(
                session_id=message.session_id,
                source_node_id=config.get("node_id", "universal_llm"),
                format=PayloadFormat.TEXT,
                data="Error: LLM Processor requires a Primary LLM Provider.",
                context={**(message.context or {}), "pipeline_error": True},
            )

        user_content = message.data if isinstance(message.data, list) else None
        messages = compile_messages(
            message,
            system_prompt_template=config.get("system_prompt"),
            user_content_override=user_content,
            turn_context_framing=str(config.get("turn_context_framing") or "trailing_system"),
        )

        msg_ctx = message.context or {}
        caller_params = msg_ctx.get("caller_params") if msg_ctx.get("allow_caller_params") else {}
        is_json_mode = (
            config.get("response_format_mode") == "json_object"
            or (isinstance(caller_params, dict) and isinstance(caller_params.get("response_format"), dict))
        )
        want_quick_replies = (
            bool(config.get("enable_quick_replies", True))
            and str(msg_ctx.get("client_mode") or "") == "web_ui"
            and not is_json_mode
        )
        if want_quick_replies and messages:
            if len(messages) >= 2 and messages[-2].get("role") == "system" and isinstance(messages[-2].get("content"), str):
                messages[-2] = {
                    **messages[-2],
                    "content": f"{messages[-2]['content'].rstrip()}\n\n{QUICK_REPLIES_SYSTEM_INSTRUCTION}",
                }
            else:
                messages.insert(len(messages) - 1, {"role": "system", "content": QUICK_REPLIES_SYSTEM_INSTRUCTION})

        # Build ordered candidate provider configs: [primary, optional failover]
        candidates: List[Dict[str, Any]] = [config]
        fo_cfg = config.get("_failover_provider_config")
        if isinstance(fo_cfg, dict) and fo_cfg:
            merged_fo = dict(config)
            merged_fo.pop("_failover_provider_config", None)
            for k in ("api_key", "base_url", "model", "request_timeout", "max_concurrent", "retry_attempts", "retry_delay", "provider_instance_id", "provider_name"):
                if k in fo_cfg:
                    merged_fo[k] = fo_cfg[k]
            candidates.append(merged_fo)

        streaming_enabled = bool(config.get("streaming", True))
        if streaming_enabled:
            return await self._execute_streaming_with_failover(
                candidates,
                messages,
                message,
                config.get("node_id", "universal_llm"),
                extract_replies=want_quick_replies,
            )
        return await self._execute_batch_with_failover(
            candidates,
            messages,
            message,
            config.get("node_id", "universal_llm"),
            extract_replies=want_quick_replies,
        )

    async def _execute_batch_with_failover(
        self,
        candidates: List[Dict[str, Any]],
        messages: List[Dict[str, Any]],
        message: PipelineMessage,
        node_id: str,
        *,
        extract_replies: bool = False,
    ) -> PipelineMessage:
        last_err = "Unknown LLM error"
        for idx, cfg in enumerate(candidates):
            model = str(cfg.get("model") or "gpt-4o-mini")
            base_url = str(cfg.get("base_url") or "https://api.openai.com/v1").rstrip("/")
            try:
                validate_outbound_url(base_url)
            except ValueError as exc:
                last_err = f"Provider URL blocked by security policy: {exc}"
                continue
            api_key = decrypt_secret(str(cfg.get("api_key") or ""))
            headers = {"Content-Type": "application/json"}
            if api_key:
                headers["Authorization"] = f"Bearer {api_key}"

            payload: Dict[str, Any] = {"model": model, "messages": messages, "stream": False}
            _apply_sampling_and_extras(payload, cfg, message)

            timeout = _resolve_timeout(cfg)
            retries = max(0, int(cfg.get("retry_attempts", 1) or 0))
            if idx == 0 and len(candidates) > 1:
                retries = min(retries, 1)
            retry_delay = max(0.2, float(cfg.get("retry_delay", 1.5) or 1.5))
            limit = int(cfg.get("max_concurrent") or 0)
            provider_key = str(cfg.get("provider_instance_id") or base_url)

            client = await _get_shared_client()
            async with provider_gate.slot(provider_key, limit):
                for attempt in range(retries + 1):
                    try:
                        resp = await client.post(f"{base_url}/chat/completions", headers=headers, json=payload, timeout=timeout)
                        resp.raise_for_status()
                        body = resp.json()
                        choices = body.get("choices") or []
                        content = ""
                        if choices:
                            content = str(((choices[0] or {}).get("message") or {}).get("content") or "")
                        quick_replies: List[str] = []
                        if extract_replies and content:
                            content, quick_replies = extract_quick_replies(content)
                        usage = _extract_usage(body.get("usage"), messages, content)
                        out_ctx = {
                            **(message.context or {}),
                            "llm_text": content,
                            "llm_usage": usage,
                            "llm_model_used": model,
                            "trace_summary": f"model={model} tokens={usage.get('total_tokens', 0)}",
                        }
                        if quick_replies:
                            out_ctx["quick_replies"] = quick_replies
                        return PipelineMessage(
                            session_id=message.session_id,
                            source_node_id=node_id,
                            format=PayloadFormat.TEXT,
                            stream_type=StreamType.NONE,
                            data=content,
                            context=out_ctx,
                        )
                    except Exception as exc:
                        last_err = str(exc) or type(exc).__name__
                        retryable = _is_retryable_exc(exc)
                        if retryable and attempt < retries:
                            await asyncio.sleep(retry_delay * (2 ** attempt))
                            continue
                        if retryable and idx == 0 and len(candidates) > 1:
                            trace = get_current_trace()
                            if trace:
                                trace.note_failover(
                                    str(cfg.get("provider_name") or model),
                                    str(candidates[1].get("provider_name") or candidates[1].get("model")),
                                    last_err,
                                )
                            logger.warning("LLM primary %s failed (%s); failing over", model, last_err)
                            break
                        return PipelineMessage(
                            session_id=message.session_id,
                            source_node_id=node_id,
                            format=PayloadFormat.TEXT,
                            stream_type=StreamType.NONE,
                            data=f"Error connecting to LLM ({model}): {last_err}",
                            context={**(message.context or {}), "pipeline_error": True},
                        )

        return PipelineMessage(
            session_id=message.session_id,
            source_node_id=node_id,
            format=PayloadFormat.TEXT,
            stream_type=StreamType.NONE,
            data=f"Error connecting to LLM: {last_err}",
            context={**(message.context or {}), "pipeline_error": True},
        )

    async def _execute_streaming_with_failover(
        self,
        candidates: List[Dict[str, Any]],
        messages: List[Dict[str, Any]],
        message: PipelineMessage,
        node_id: str,
        *,
        extract_replies: bool = False,
    ) -> PipelineMessage:
        """Return a StreamType.GENERATOR envelope; handles failover transparently before token #0."""

        async def _token_generator():
            client = await _get_shared_client()
            last_err = "Unknown streaming error"

            for idx, cfg in enumerate(candidates):
                model = str(cfg.get("model") or "gpt-4o-mini")
                base_url = str(cfg.get("base_url") or "https://api.openai.com/v1").rstrip("/")
                try:
                    validate_outbound_url(base_url)
                except ValueError as exc:
                    last_err = f"Provider URL blocked by security policy: {exc}"
                    continue
                api_key = decrypt_secret(str(cfg.get("api_key") or ""))
                headers = {"Content-Type": "application/json"}
                if api_key:
                    headers["Authorization"] = f"Bearer {api_key}"

                payload: Dict[str, Any] = {
                    "model": model,
                    "messages": messages,
                    "stream": True,
                    "stream_options": {"include_usage": True},
                }
                _apply_sampling_and_extras(payload, cfg, message)

                timeout = _resolve_timeout(cfg)
                retries = max(0, int(cfg.get("retry_attempts", 1) or 0))
                if idx == 0 and len(candidates) > 1:
                    retries = min(retries, 1)
                retry_delay = max(0.2, float(cfg.get("retry_delay", 1.5) or 1.5))
                limit = int(cfg.get("max_concurrent") or 0)
                provider_key = str(cfg.get("provider_instance_id") or base_url)

                emitted_any = False
                full_text = ""
                raw_usage: Any = None
                failed_retryable = False
                qr_filter = QuickReplyStreamFilter() if extract_replies else None

                async with provider_gate.slot(provider_key, limit):
                    stream_ctx = None
                    req_cm = None
                    for attempt in range(retries + 1):
                        try:
                            req_cm = client.stream(
                                "POST",
                                f"{base_url}/chat/completions",
                                headers=headers,
                                json=payload,
                                timeout=timeout,
                            )
                            stream_ctx = await req_cm.__aenter__()
                            stream_ctx.raise_for_status()
                            break
                        except Exception as exc:
                            last_err = str(exc) or type(exc).__name__
                            if stream_ctx is not None:
                                try:
                                    await req_cm.__aexit__(type(exc), exc, exc.__traceback__)
                                except Exception:
                                    pass
                                stream_ctx = None
                            retryable = _is_retryable_exc(exc)
                            if retryable and attempt < retries:
                                await asyncio.sleep(retry_delay * (2 ** attempt))
                                continue
                            failed_retryable = retryable
                            break

                    if stream_ctx is None:
                        if failed_retryable and idx == 0 and len(candidates) > 1:
                            trace = get_current_trace()
                            if trace:
                                trace.note_failover(
                                    str(cfg.get("provider_name") or model),
                                    str(candidates[1].get("provider_name") or candidates[1].get("model")),
                                    last_err,
                                )
                            logger.warning("Streaming LLM primary %s connect failed (%s); failing over", model, last_err)
                            continue
                        yield PipelineMessage(
                            session_id=message.session_id,
                            source_node_id=node_id,
                            format=PayloadFormat.TEXT,
                            stream_type=StreamType.NONE,
                            data=f"Error connecting to LLM ({model}): {last_err}",
                            context={**(message.context or {}), "pipeline_error": True},
                        )
                        return

                    try:
                        async for line in stream_ctx.aiter_lines():
                            line = line.strip()
                            if not line or not line.startswith("data: "):
                                continue
                            data_str = line[6:].strip()
                            if data_str == "[DONE]":
                                break
                            try:
                                chunk = json.loads(data_str)
                            except json.JSONDecodeError:
                                continue
                            if chunk.get("usage"):
                                raw_usage = chunk["usage"]
                            choices = chunk.get("choices") or []
                            if not choices:
                                continue
                            delta = ((choices[0] or {}).get("delta") or {}).get("content")
                            if not delta:
                                continue
                            emitted_any = True
                            if qr_filter is not None:
                                safe_delta = qr_filter.feed(delta)
                                if not safe_delta:
                                    continue
                                full_text += safe_delta
                                out_delta = safe_delta
                            else:
                                full_text += delta
                                out_delta = delta
                            yield PipelineMessage(
                                session_id=message.session_id,
                                source_node_id=node_id,
                                format=PayloadFormat.TEXT,
                                stream_type=StreamType.NONE,
                                data=out_delta,
                                context={
                                    **(message.context or {}),
                                    "llm_text": full_text,
                                    "llm_model_used": model,
                                },
                            )
                    except Exception as exc:
                        last_err = str(exc) or type(exc).__name__
                        if not emitted_any and idx == 0 and len(candidates) > 1:
                            trace = get_current_trace()
                            if trace:
                                trace.note_failover(
                                    str(cfg.get("provider_name") or model),
                                    str(candidates[1].get("provider_name") or candidates[1].get("model")),
                                    last_err,
                                )
                            continue
                        if not emitted_any:
                            yield PipelineMessage(
                                session_id=message.session_id,
                                source_node_id=node_id,
                                format=PayloadFormat.TEXT,
                                stream_type=StreamType.NONE,
                                data=f"Error streaming from LLM ({model}): {last_err}",
                                context={**(message.context or {}), "pipeline_error": True},
                            )
                            return
                    finally:
                        try:
                            await req_cm.__aexit__(None, None, None)
                        except Exception:
                            pass

                    if not emitted_any and idx == 0 and len(candidates) > 1:
                        trace = get_current_trace()
                        if trace:
                            trace.note_failover(
                                str(cfg.get("provider_name") or model),
                                str(candidates[1].get("provider_name") or candidates[1].get("model")),
                                "empty stream",
                            )
                        continue

                    quick_replies: List[str] = []
                    if qr_filter is not None:
                        tail_text, quick_replies = qr_filter.finish()
                        if tail_text:
                            full_text += tail_text
                            yield PipelineMessage(
                                session_id=message.session_id,
                                source_node_id=node_id,
                                format=PayloadFormat.TEXT,
                                stream_type=StreamType.NONE,
                                data=tail_text,
                                context={
                                    **(message.context or {}),
                                    "llm_text": full_text,
                                    "llm_model_used": model,
                                },
                            )

                    usage = _extract_usage(raw_usage, messages, full_text)
                    trace = get_current_trace()
                    if trace is not None:
                        trace.usage = usage
                    final_ctx: Dict[str, Any] = {
                        **(message.context or {}),
                        "llm_text": full_text,
                        "llm_usage": usage,
                        "llm_model_used": model,
                    }
                    if quick_replies:
                        final_ctx["quick_replies"] = quick_replies
                    # Emit final metadata-only chunk carrying usage, clean full text, & optional quick replies
                    yield PipelineMessage(
                        session_id=message.session_id,
                        source_node_id=node_id,
                        format=PayloadFormat.TEXT,
                        stream_type=StreamType.NONE,
                        data="",
                        context=final_ctx,
                    )
                    return

        return PipelineMessage(
            session_id=message.session_id,
            source_node_id=node_id,
            format=PayloadFormat.TEXT,
            stream_type=StreamType.GENERATOR,
            data=_token_generator(),
            context={**(message.context or {}), "llm_streaming": True, "trace_summary": "streaming response"},
        )
