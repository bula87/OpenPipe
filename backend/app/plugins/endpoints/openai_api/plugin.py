"""OpenAI-Compatible API Endpoint Plugin.

Provides the sole pipeline boundary nodes:
- `openai_api_ingress` (OpenAI API Input)
- `openai_api_egress`  (OpenAI API Output)

Bridges HTTP `/v1/chat/completions` requests into the async DAG via per-request
`RequestBridge` queues so SSE streaming works natively alongside parallel batch
branches (Working Memory, Session State, LTM Extractor).
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, List, Optional

from app.core.contracts import CAP_CHAT_COMPLETION
from app.core.events import stream_event_bus
from app.core.llm_context import merge_llm_context, read_llm_context
from app.core.protocol import PayloadFormat, PipelineMessage, StreamType, extract_text_data
from app.plugins.base import BasePlugin
from app.schemas.plugin import IOPortDecl, LlmContextContribution, NodeManifest, PluginManifest

logger = logging.getLogger(__name__)

_MAX_ACTIVE_BRIDGES = 2048
_MAX_TURN_COUNTERS = 4096


@dataclass
class StreamEvent:
    delta: str = ""
    audio: Optional[Dict[str, Any]] = None
    stage: Optional[str] = None
    user_transcript: Optional[Dict[str, Any]] = None
    annotated_content: Optional[str] = None
    quick_replies: Optional[List[str]] = None
    done: bool = False
    error: Optional[str] = None
    usage: Optional[Dict[str, Any]] = None
    finish_reason: str = "stop"


@dataclass
class RequestBridge:
    request_id: str
    queue: asyncio.Queue[StreamEvent] = field(default_factory=asyncio.Queue)
    completed: bool = False
    include_usage: bool = True
    emit_web_events: bool = False
    collected_parts: List[str] = field(default_factory=list)
    output_audio: Optional[Dict[str, Any]] = None
    annotated_content: Optional[str] = None
    quick_replies: Optional[List[str]] = None
    stt_result: Optional[Dict[str, Any]] = None
    tts_error: Optional[str] = None
    error_message: Optional[str] = None
    last_stage: Optional[str] = None
    on_before_finish: Optional[Callable[[], Awaitable[None]]] = None
    on_user_transcript: Optional[Callable[[Dict[str, Any]], Awaitable[None]]] = None

    async def push_delta(self, text: str) -> None:
        if text:
            self.collected_parts.append(text)
            await self.queue.put(StreamEvent(delta=text))

    async def push_audio(self, audio: Dict[str, Any]) -> None:
        if isinstance(audio, dict) and audio.get("data"):
            self.output_audio = audio
            await self.queue.put(StreamEvent(audio=audio))

    async def push_annotated_content(self, annotated: str) -> None:
        clean = (annotated or "").strip()
        if not clean:
            return
        self.annotated_content = clean
        if self.emit_web_events and not self.completed:
            await self.queue.put(StreamEvent(annotated_content=clean))

    async def push_quick_replies(self, replies: List[str]) -> None:
        cleaned = [str(r).strip() for r in (replies or []) if str(r).strip()][:4]
        if not cleaned:
            return
        self.quick_replies = cleaned
        if self.emit_web_events and not self.completed:
            await self.queue.put(StreamEvent(quick_replies=cleaned))

    async def push_stage(self, stage: str) -> None:
        if not self.emit_web_events or self.completed or not stage or stage == self.last_stage:
            return
        self.last_stage = stage
        await self.queue.put(StreamEvent(stage=stage))

    async def push_user_transcript(self, text: str, language: str = "auto") -> None:
        clean = (text or "").strip()
        if not clean:
            return
        payload = {"text": clean, "language": language or "auto"}
        self.stt_result = {**(self.stt_result or {}), **payload}
        if self.on_user_transcript is not None:
            try:
                await self.on_user_transcript(payload)
            except Exception as exc:
                logger.error("RequestBridge on_user_transcript error: %s", exc)
        if self.emit_web_events and not self.completed:
            await self.queue.put(StreamEvent(user_transcript=payload))

    async def finish(
        self,
        *,
        usage: Optional[Dict[str, Any]] = None,
        finish_reason: str = "stop",
        error: Optional[str] = None,
    ) -> None:
        if self.completed:
            return
        self.completed = True
        if error:
            self.error_message = error
        if self.on_before_finish is not None:
            try:
                await self.on_before_finish()
            except Exception as exc:
                logger.error("RequestBridge on_before_finish error: %s", exc)
        await self.queue.put(StreamEvent(done=True, usage=usage, finish_reason=finish_reason, error=error))


class _ChatGatewayService:
    """Capability facade for Studio chat completions and live-generation status."""

    async def __call__(self, **kwargs: Any) -> Any:
        from .router import execute_chat_completions

        return await execute_chat_completions(**kwargs)

    def is_session_generating(self, session_id: str) -> bool:
        from .router import is_session_generating

        return is_session_generating(session_id)

    def get_generating_content(self, session_id: str) -> str:
        from .router import get_session_generating_content

        return get_session_generating_content(session_id)


class OpenAIApiPlugin(BasePlugin):
    """OpenAI-compatible API Ingress & Egress."""

    _bridges: "OrderedDict[str, RequestBridge]" = OrderedDict()
    _turn_counters: "OrderedDict[str, int]" = OrderedDict()

    @classmethod
    def get_capability(cls, name: str) -> Any:
        if name == CAP_CHAT_COMPLETION:
            return _ChatGatewayService()
        return None

    @classmethod
    def register_bridge(cls, request_id: str) -> RequestBridge:
        bridge = RequestBridge(request_id=request_id)
        cls._bridges[request_id] = bridge
        cls._bridges.move_to_end(request_id)
        while len(cls._bridges) > _MAX_ACTIVE_BRIDGES:
            old_id, _ = cls._bridges.popitem(last=False)
            stream_event_bus.unbind(old_id)
        stream_event_bus.bind(
            request_id,
            on_stage=bridge.push_stage,
            on_transcript=bridge.push_user_transcript,
        )
        return bridge

    @classmethod
    def get_bridge(cls, request_id: str) -> Optional[RequestBridge]:
        return cls._bridges.get(request_id)

    @classmethod
    def discard_bridge(cls, request_id: str) -> None:
        cls._bridges.pop(request_id, None)
        stream_event_bus.unbind(request_id)

    @classmethod
    def _next_turn_index(cls, counter_key: str) -> int:
        turn_index = cls._turn_counters.get(counter_key, 0) + 1
        cls._turn_counters[counter_key] = turn_index
        cls._turn_counters.move_to_end(counter_key)
        while len(cls._turn_counters) > _MAX_TURN_COUNTERS:
            cls._turn_counters.popitem(last=False)
        return turn_index

    @classmethod
    def get_manifest(cls) -> PluginManifest:
        return PluginManifest(
            plugin_id="openai_api_endpoint",
            name="OpenAI-Compatible API",
            plugin_category="endpoint",
            icon="plug",
            description=(
                "Exposes enabled pipelines as standard OpenAI models on /v1/models "
                "and /v1/chat/completions (streaming SSE and non-streaming JSON)."
            ),
            instance_schema=None,
            provided_nodes=[
                NodeManifest(
                    node_type_id="openai_api_ingress",
                    name="OpenAI API Input",
                    description=(
                        "Entry point for an OpenAI-compatible model. Set a unique Model Slug "
                        "(e.g. 'spanish-teacher') so external tools can call this pipeline via "
                        "POST /v1/chat/completions."
                    ),
                    node_class="native",
                    placement="edge_ingress",
                    roles=["gateway_ingress"],
                    ui_category="OpenAI I/O",
                    icon="log-in",
                    color="emerald",
                    config_schema={
                        "type": "object",
                        "required": ["model_slug"],
                        "properties": {
                            "model_slug": {
                                "type": "string",
                                "title": "Model Slug (OpenAI model ID)",
                                "default": "my-assistant",
                                "placeholder": "spanish-teacher",
                                "description": (
                                    "The 'model' ID clients pass to /v1/chat/completions and see in /v1/models. "
                                    "Must be unique across enabled pipelines."
                                ),
                            },
                            "description": {
                                "type": "string",
                                "title": "Model Description",
                                "default": "",
                                "description": "Optional summary of this model's role.",
                            },
                            "history_mode": {
                                "type": "string",
                                "title": "Conversation History Mode",
                                "enum": ["auto", "pipeline_memory", "client_messages"],
                                "enumNames": [
                                    "Auto (use Working Memory if wired, else client messages[])",
                                    "Pipeline Memory only (ignore client prior turns)",
                                    "Client messages[] only (stateless pass-through)",
                                ],
                                "default": "auto",
                                "description": (
                                    "Controls how prior turns from the OpenAI messages[] array interact "
                                    "with server-side Working Memory."
                                ),
                            },
                            "caller_system_prompt_mode": {
                                "type": "string",
                                "title": "Caller System Message Handling",
                                "enum": ["context_var", "ignore", "prepend", "append"],
                                "enumNames": [
                                    "Expose as {{ caller.system_prompt }} (recommended)",
                                    "Ignore caller system messages",
                                    "Prepend before LLM system prompt",
                                    "Append after LLM system prompt",
                                ],
                                "default": "context_var",
                            },
                            "session_key_strategy": {
                                "type": "string",
                                "title": "Session ID Strategy (for Memory & State)",
                                "enum": ["header_or_user", "first_message_hash", "fixed"],
                                "enumNames": [
                                    "X-Session-Id / OpenAI 'user' field (fallback to thread hash)",
                                    "Deterministic hash of first user message (best for Open WebUI/ChatBox)",
                                    "Fixed shared session ('default')",
                                ],
                                "default": "header_or_user",
                            },
                            "allow_caller_params": {
                                "type": "boolean",
                                "title": "Allow Caller Sampling Overrides",
                                "default": False,
                                "description": (
                                    "When ON, caller-supplied temperature, max_tokens, top_p, and stop "
                                    "override the LLM node's configured values."
                                ),
                            },
                        },
                    },
                    io_outputs=[
                        IOPortDecl(
                            id="text_output",
                            label="User Prompt / Audio",
                            io_type="any",
                            stream_modes=["batch"],
                            required=True,
                        ),
                    ],
                    provides_llm_context_vars=[
                        LlmContextContribution(
                            namespace="caller",
                            tag="{{ caller.system_prompt }}",
                            hint="System prompt sent by the calling OpenAI client.",
                        ),
                        LlmContextContribution(
                            namespace="caller",
                            tag="{{ caller.user }}",
                            hint="Caller 'user' field or session ID.",
                        ),
                    ],
                ),
                NodeManifest(
                    node_type_id="openai_api_egress",
                    name="OpenAI API Output",
                    description=(
                        "Returns the pipeline result to the waiting OpenAI client as live SSE "
                        "chunks (when stream=true) or a standard chat.completion JSON payload."
                    ),
                    node_class="native",
                    placement="edge_egress",
                    roles=["gateway_egress"],
                    ui_category="OpenAI I/O",
                    icon="log-out",
                    color="emerald",
                    config_schema={
                        "type": "object",
                        "properties": {
                            "include_usage": {
                                "type": "boolean",
                                "title": "Include Token Usage",
                                "default": True,
                                "description": "Attach prompt/completion/total token counts to the OpenAI response.",
                            },
                        },
                    },
                    io_inputs=[
                        IOPortDecl(
                            id="text_input",
                            label="Response / Audio",
                            io_type="any",
                            stream_modes=["stream", "batch"],
                            required=True,
                        ),
                    ],
                ),
            ],
        )

    @classmethod
    def validate_node_config(
        cls,
        node_type_id: str,
        config: Dict[str, Any],
        context: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        issues: List[Dict[str, Any]] = []
        if node_type_id == "openai_api_ingress":
            slug = str((config or {}).get("model_slug") or "").strip()
            if not slug:
                issues.append({
                    "code": "MISSING_MODEL_SLUG",
                    "severity": "error",
                    "message": "OpenAI API Input requires a Model Slug.",
                })
            else:
                existing = context.get("existing_slugs") or {}
                if isinstance(existing, dict) and slug in existing:
                    issues.append({
                        "code": "DUPLICATE_MODEL_SLUG",
                        "severity": "warning",
                        "message": f"Model slug '{slug}' is already exposed by enabled pipeline '{existing[slug]}'.",
                    })
        return issues

    async def execute_node(
        self,
        node_type_id: str,
        config: dict,
        input_port_id: str | None,
        input_data: Any,
    ) -> Any:
        if node_type_id == "openai_api_ingress":
            return self._execute_ingress(config, input_data)
        if node_type_id == "openai_api_egress":
            return await self._execute_egress(config, input_data)
        return input_data

    def _execute_ingress(self, config: dict, input_data: Any) -> PipelineMessage:
        if not isinstance(input_data, PipelineMessage):
            input_data = PipelineMessage(
                session_id="default",
                source_node_id="openai_api_ingress",
                format=PayloadFormat.TEXT,
                data=str(input_data),
                context={},
            )

        ctx = dict(input_data.context or {})
        raw_messages: List[Dict[str, Any]] = list(ctx.get("incoming_messages") or [])
        model_slug = str(config.get("model_slug") or ctx.get("model_slug") or "default").strip()
        history_mode = str(config.get("history_mode") or "auto")
        caller_sys_mode = str(config.get("caller_system_prompt_mode") or "context_var")
        session_strategy = str(config.get("session_key_strategy") or "header_or_user")
        allow_caller_params = bool(config.get("allow_caller_params", False))

        # Split system prompts vs conversation turns
        caller_system_parts: List[str] = []
        chat_turns: List[Dict[str, Any]] = []
        for m in raw_messages:
            if not isinstance(m, dict):
                continue
            role = str(m.get("role") or "").lower()
            content = m.get("content")
            if role in ("system", "developer"):
                if isinstance(content, str) and content.strip():
                    caller_system_parts.append(content.strip())
            elif role in ("user", "assistant"):
                chat_turns.append({"role": role, "content": content})

        caller_system_prompt = "\n\n".join(caller_system_parts)

        # Latest user turn becomes message.data; preceding turns are client history
        latest_data: Any = extract_text_data(input_data)
        prior_turns: List[Dict[str, str]] = []
        if chat_turns:
            # Find last user turn
            last_user_idx = None
            for i in range(len(chat_turns) - 1, -1, -1):
                if chat_turns[i]["role"] == "user":
                    last_user_idx = i
                    break
            if last_user_idx is not None:
                latest_data = chat_turns[last_user_idx]["content"]
                for entry in chat_turns[:last_user_idx]:
                    c = entry["content"]
                    if isinstance(c, list):
                        c = extract_text_data(c)
                    if isinstance(c, str) and c.strip():
                        prior_turns.append({"role": entry["role"], "content": c.strip()})

        # Derive stable session_id for memory & state nodes
        header_sid = str(ctx.get("header_session_id") or "").strip()
        caller_user = str(ctx.get("caller_user") or "").strip()
        first_user_text = ""
        for entry in chat_turns:
            if entry["role"] == "user":
                first_user_text = extract_text_data(entry["content"]).strip()
                break

        if session_strategy == "fixed":
            session_id = f"{model_slug}:default"
        elif session_strategy == "first_message_hash":
            basis = f"{model_slug}:{caller_user}:{first_user_text[:200]}"
            session_id = f"thread_{hashlib.sha256(basis.encode('utf-8')).hexdigest()[:16]}"
        else:
            if header_sid:
                session_id = header_sid
            elif caller_user:
                session_id = caller_user
            elif len(prior_turns) > 0 and first_user_text:
                basis = f"{model_slug}:{first_user_text[:200]}"
                session_id = f"thread_{hashlib.sha256(basis.encode('utf-8')).hexdigest()[:16]}"
            else:
                session_id = input_data.session_id or f"{model_slug}:default"

        # Turn index tracking (used by Role Drift Guard)
        counter_key = f"{ctx.get('pipeline_id', '')}:{session_id}"
        if prior_turns:
            turn_index = sum(1 for t in prior_turns if t["role"] == "user") + 1
        else:
            turn_index = self._next_turn_index(counter_key)

        ctx["session_id"] = session_id
        ctx["model_slug"] = model_slug
        ctx["history_mode"] = history_mode
        ctx["caller_system_prompt_mode"] = caller_sys_mode
        ctx["allow_caller_params"] = allow_caller_params
        ctx["turn_index"] = turn_index
        ctx["client_history"] = prior_turns

        # Extract OpenAI multimodal input_audio content block (e.g. from /v1/chat/completions)
        if not ctx.get("input_audio") and isinstance(latest_data, list):
            for item in latest_data:
                if isinstance(item, dict) and item.get("type") == "input_audio":
                    inner = item.get("input_audio")
                    if isinstance(inner, dict) and inner.get("data"):
                        ctx["input_audio"] = dict(inner)
                        break
        if ctx.get("input_audio"):
            ctx["had_input_audio"] = True

        memory_frag: Dict[str, Any] = {}
        if history_mode in ("auto", "client_messages") and prior_turns:
            memory_frag["working_history"] = prior_turns

        fmt = PayloadFormat.JSON if isinstance(latest_data, list) else PayloadFormat.TEXT
        out_msg = PipelineMessage(
            session_id=session_id,
            source_node_id=config.get("node_id", "openai_api_ingress"),
            format=fmt,
            stream_type=StreamType.NONE,
            data=latest_data,
            context=ctx,
        )
        out_msg.context = merge_llm_context(
            out_msg,
            caller={
                "model": model_slug,
                "user": caller_user or session_id,
                "session_id": session_id,
                "system_prompt": "" if caller_sys_mode == "ignore" else caller_system_prompt,
            },
            memory=memory_frag if memory_frag else None,
        )
        out_msg.context["trace_summary"] = f"model={model_slug} session={session_id} turn={turn_index}"
        return out_msg

    async def _execute_egress(self, config: dict, input_data: Any) -> PipelineMessage:
        if not isinstance(input_data, PipelineMessage):
            input_data = PipelineMessage(
                session_id="",
                source_node_id="openai_api_egress",
                format=PayloadFormat.TEXT,
                data=str(input_data),
                context={},
            )

        ctx = dict(input_data.context or {})
        request_id = str(ctx.get("request_id") or "")
        bridge = self.get_bridge(request_id) if request_id else None
        include_usage = bool(config.get("include_usage", True))

        if bridge is None:
            return input_data

        bridge.include_usage = include_usage
        usage: Optional[Dict[str, Any]] = ctx.get("llm_usage")

        if input_data.stream_type == StreamType.GENERATOR:
            chunks_emitted = 0
            last_ctx = dict(ctx)
            try:
                async for chunk in input_data.data:
                    if isinstance(chunk, PipelineMessage):
                        delta = extract_text_data(chunk)
                        if chunk.context:
                            last_ctx.update(chunk.context)
                            if chunk.context.get("llm_usage"):
                                usage = chunk.context["llm_usage"]
                    else:
                        delta = str(chunk)
                    if delta:
                        await bridge.push_delta(delta)
                        chunks_emitted += 1
                if last_ctx.get("llm_usage"):
                    usage = last_ctx["llm_usage"]
                if isinstance(last_ctx.get("stt_result"), dict):
                    bridge.stt_result = last_ctx["stt_result"]
                if last_ctx.get("tts_error"):
                    bridge.tts_error = str(last_ctx["tts_error"])
                exam_md = str(
                    (read_llm_context(last_ctx).get("progression") or {}).get("external_exam_markdown") or ""
                ).strip()
                if exam_md:
                    await bridge.push_delta(f"\n\n---\n\n{exam_md}")
                if isinstance(last_ctx.get("annotated_markdown"), str) and last_ctx["annotated_markdown"].strip():
                    await bridge.push_annotated_content(last_ctx["annotated_markdown"])
                if isinstance(last_ctx.get("quick_replies"), list) and last_ctx["quick_replies"]:
                    await bridge.push_quick_replies(last_ctx["quick_replies"])
                if isinstance(last_ctx.get("output_audio"), dict):
                    await bridge.push_audio(last_ctx["output_audio"])
                await bridge.finish(usage=usage if include_usage else None, finish_reason="stop")
            except Exception as exc:
                logger.error("OpenAI egress stream error: %s", exc)
                await bridge.finish(error=str(exc), finish_reason="error")
            input_data.context["trace_summary"] = f"streamed {chunks_emitted} chunk(s)"
            return input_data

        # Batch payload (e.g. non-streaming LLM, STT, TTS, Language Guard, Output Critic, or Input Guardrail)
        if isinstance(ctx.get("stt_result"), dict):
            bridge.stt_result = ctx["stt_result"]
        if ctx.get("tts_error"):
            bridge.tts_error = str(ctx["tts_error"])
        text = extract_text_data(input_data)
        exam_md = str(
            (read_llm_context(input_data).get("progression") or {}).get("external_exam_markdown") or ""
        ).strip()
        if exam_md:
            text = f"{text}\n\n---\n\n{exam_md}" if text else exam_md
        if text:
            await bridge.push_delta(text)
        if isinstance(ctx.get("annotated_markdown"), str) and ctx["annotated_markdown"].strip():
            await bridge.push_annotated_content(ctx["annotated_markdown"])
        if isinstance(ctx.get("quick_replies"), list) and ctx["quick_replies"]:
            await bridge.push_quick_replies(ctx["quick_replies"])
        output_audio = ctx.get("output_audio")
        if isinstance(output_audio, dict) and output_audio.get("data"):
            await bridge.push_audio(output_audio)
        await bridge.finish(usage=usage if include_usage else None, finish_reason="stop")
        audio_note = f" + audio ({output_audio.get('format', 'mp3')})" if isinstance(output_audio, dict) and output_audio.get("data") else ""
        input_data.context["trace_summary"] = f"sent batch reply ({len(text)} chars){audio_note}"
        return input_data
