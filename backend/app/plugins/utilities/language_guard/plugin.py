"""Language Guard & Voice Tagger Utility Plugin.

Supports three operation modes:
- `tag_for_tts`: Non-blocking stream-through! Forwards clean rich Markdown straight to chat with
  0 ms TTFT penalty, and attaches `context['tts_tagged_text']` using Hybrid A+B (fast local
  structure-aware classifier + optional small-LLM tagger with automatic fallback) whenever audio
  will be synthesized.
- `guard_only`: Classic mode — detects dominant language and translates if mismatched.
- `guard_and_tag`: Enforces target language first, then tags speech output for multilingual TTS.
"""
from __future__ import annotations

from typing import Any, List

from app.core.contracts import CAP_LANGUAGE_TAGGER, CAP_USER_SETTINGS_LOOKUP
from app.core.language import language_name_to_code
from app.core.llm_context import read_llm_context
from app.core.llm_prompt import LANGUAGE_NAMES, language_display_name
from app.core.protocol import PayloadFormat, PipelineMessage, StreamType, extract_text_data, is_pipeline_error_text
from app.core.registry import PluginRegistry
from app.engine.llm_helper import call_llm_batch
from app.plugins.base import BasePlugin
from app.plugins.utilities.language_guard.tagger import (
    annotate_markdown_target_spans,
    normalize_lang_code,
    tag_text_hybrid,
)
from app.schemas.plugin import IOPortDecl, NodeManifest, PluginManifest

_DETECT_PROMPT = (
    "You are a strict language detector. Reply with ONLY the 2-letter ISO-639-1 code "
    "(e.g. en, es, de, fr, pl, uk, ja, zh) of the dominant explanation language in the text. No punctuation."
)
_TRANSLATE_PROMPT = (
    "Rewrite the message entirely in {language_name}. Preserve tone, formatting, and meaning. "
    "Output ONLY the rewritten message with no commentary."
)
_BILINGUAL_TRANSLATE_PROMPT = (
    "Rewrite all explanations, headings, grammar rules, instructions, and feedback in {language_name}, "
    "while STRICTLY preserving all {preserve_lang} vocabulary words, example sentences, and dialogues verbatim. "
    "Preserve Markdown formatting and tone. Output ONLY the rewritten message with no commentary."
)


def resolve_guard_languages(config: dict, llm_ctx: dict) -> tuple[str, List[str]]:
    """Resolve `(primary_lang_code, secondary_lang_codes)` from node config + session context."""
    mode = str(config.get("target_language_mode") or "static")
    if mode == "user_settings":
        var_key = str(config.get("target_language_var") or "native_language").strip()
        raw_val = str((llm_ctx.get("user_settings") or {}).get(var_key) or "").strip()
        primary = normalize_lang_code(raw_val) or language_name_to_code(raw_val) or "en"
    elif mode == "context_var":
        var_key = str(config.get("target_language_var") or "target_language").strip()
        raw_val = str((llm_ctx.get("system_variables") or {}).get(var_key) or "").strip()
        primary = normalize_lang_code(raw_val) or language_name_to_code(raw_val) or raw_val.lower()[:2] or "en"
    else:
        primary = normalize_lang_code(str(config.get("target_language") or "es")) or "es"

    secondary: List[str] = []
    # Support comma-separated languages in preserve_target_language (e.g. "Spanish" or "es, en")
    raw_preserve = str(config.get("preserve_target_language") or "").strip()
    for part in raw_preserve.replace(";", ",").split(","):
        code = normalize_lang_code(part)
        if code and code != primary and code not in secondary:
            secondary.append(code)

    # Also inspect system_variables.target_language automatically if set (e.g., Spanish Teacher)
    sys_target = str((llm_ctx.get("system_variables") or {}).get("target_language") or "").strip()
    sys_code = normalize_lang_code(sys_target)
    if sys_code and sys_code != primary and sys_code not in secondary:
        secondary.append(sys_code)

    return primary, secondary


class _LanguageTaggerService:
    """Capability consumed by Studio TTS / on-demand Listen routes."""

    def normalize_lang_code(self, raw: Any) -> str:
        return normalize_lang_code(str(raw) if raw is not None else "")

    async def tag_for_session(
        self,
        db: Any,
        *,
        pipeline_id: str,
        session_id: str,
        dag_json: Any = None,
        lang_cfg: dict,
        text: str,
    ) -> Any:
        op_mode = str(lang_cfg.get("operation_mode") or "").strip().lower()
        if not op_mode:
            op_mode = (
                "guard_only"
                if (lang_cfg.get("detection_provider_id") or lang_cfg.get("translation_provider_id"))
                else "tag_for_tts"
            )
        if op_mode not in ("tag_for_tts", "guard_and_tag"):
            return None

        llm_ctx: dict = {"user_settings": {}, "system_variables": {}}
        lookup = PluginRegistry.get_capability(CAP_USER_SETTINGS_LOOKUP)
        if lookup is not None:
            try:
                llm_ctx["user_settings"] = await lookup.get_session_settings(db, pipeline_id, session_id)
            except Exception:
                llm_ctx["user_settings"] = {}
        try:
            static = PluginRegistry.collect_dag_static_context(dag_json or {})
            llm_ctx["system_variables"] = dict(static.get("system_variables") or {})
        except Exception:
            pass

        primary_lang, secondary_langs = resolve_guard_languages(lang_cfg, llm_ctx)
        tagged, _note = await tag_text_hybrid(
            text,
            primary_lang=primary_lang,
            secondary_langs=secondary_langs,
            strategy=str(lang_cfg.get("tagging_strategy") or "hybrid"),
            tagger_provider_id=lang_cfg.get("tagger_provider_id"),
            failover_provider_id=lang_cfg.get("failover_provider_id"),
            session_id=session_id,
        )
        return tagged


class LanguageGuardPlugin(BasePlugin):
    @classmethod
    def get_capability(cls, name: str) -> Any:
        if name == CAP_LANGUAGE_TAGGER:
            return _LanguageTaggerService()
        return None

    @classmethod
    def get_manifest(cls) -> PluginManifest:
        return PluginManifest(
            plugin_id="language_guard_utility",
            name="Language Guard & Voice Tagger",
            plugin_category="utility",
            icon="languages",
            description=(
                "Enforces output language and/or classifies multilingual text spans (<pl>, <es>, ...) "
                "for native TTS pronunciation while keeping chat Markdown untouched."
            ),
            provided_nodes=[
                NodeManifest(
                    node_type_id="language_guard",
                    name="Language Guard & Voice Tagger",
                    description=(
                        "Hybrid A+B language classifier for multilingual TTS (zero-delay stream passthrough) "
                        "and optional output-language guard/translator."
                    ),
                    node_class="dependent",
                    placement="middle",
                    roles=["media_language_guard"],
                    ui_category="Guardrails & Quality",
                    icon="languages",
                    color="teal",
                    config_schema={
                        "type": "object",
                        "properties": {
                            "operation_mode": {
                                "type": "string",
                                "title": "Operation Mode",
                                "enum": ["tag_for_tts", "guard_only", "guard_and_tag"],
                                "enumNames": [
                                    "Voice Tagger for TTS (non-blocking stream, keeps Markdown clean)",
                                    "Language Guard only (detect & translate wrong language)",
                                    "Guard + Voice Tagger (enforce language & tag for TTS)",
                                ],
                                "default": "tag_for_tts",
                            },
                            "tagging_strategy": {
                                "type": "string",
                                "title": "Voice Tagging Strategy",
                                "enum": ["hybrid", "local_only", "llm_always"],
                                "enumNames": [
                                    "Hybrid A+B (fast local + small LLM when mixed, auto-fallback)",
                                    "Local only (<5 ms, bold/quote/table detector, zero LLM)",
                                    "Fast LLM always (with local fallback)",
                                ],
                                "default": "hybrid",
                                "ui:visible_when": {"field": "operation_mode", "equals": ["tag_for_tts", "guard_and_tag"]},
                            },
                            "target_language_mode": {
                                "type": "string",
                                "title": "Primary Language Source",
                                "enum": ["static", "context_var", "user_settings"],
                                "enumNames": [
                                    "Static language code (below)",
                                    "From system_variables.<key>",
                                    "From user_settings.<key> (dynamic per-user)",
                                ],
                                "default": "user_settings",
                            },
                            "target_language": {
                                "type": "string",
                                "title": "Primary Language Code (ISO-639-1)",
                                "enum": list(LANGUAGE_NAMES.keys()),
                                "default": "es",
                                "ui:visible_when": {"field": "target_language_mode", "equals": "static"},
                            },
                            "target_language_var": {
                                "type": "string",
                                "title": "Context / User Settings Variable Key",
                                "default": "native_language",
                                "ui:visible_when": {"field": "target_language_mode", "equals": ["context_var", "user_settings"]},
                            },
                            "preserve_target_language": {
                                "type": "string",
                                "title": "Secondary / Target Language(s) (optional)",
                                "default": "Spanish",
                                "placeholder": "e.g. Spanish (or es, en — comma-separated)",
                            },
                            "tagger_provider_id": {
                                "type": "string",
                                "title": "Fast Tagger LLM Provider (optional, Stage B)",
                                "ui:widget": "capability_instance_selector",
                                "target_capability": "llm",
                                "ui:visible_when": {"field": "operation_mode", "equals": ["tag_for_tts", "guard_and_tag"]},
                            },
                            "detection_provider_id": {
                                "type": "string",
                                "title": "Detection LLM Provider",
                                "ui:widget": "capability_instance_selector",
                                "target_capability": "llm",
                                "ui:visible_when": {"field": "operation_mode", "equals": ["guard_only", "guard_and_tag"]},
                            },
                            "translation_provider_id": {
                                "type": "string",
                                "title": "Translation LLM Provider",
                                "ui:widget": "capability_instance_selector",
                                "target_capability": "llm",
                                "ui:visible_when": {"field": "operation_mode", "equals": ["guard_only", "guard_and_tag"]},
                            },
                            "failover_provider_id": {
                                "type": "string",
                                "title": "Failover LLM Provider (optional)",
                                "ui:widget": "capability_instance_selector",
                                "target_capability": "llm",
                            },
                            "tag_only_when_audio": {
                                "type": "boolean",
                                "title": "Skip Tagger on Text-Only Turns",
                                "default": True,
                                "description": "0 ms overhead on plain text turns; tagging runs on voice turns and on-demand Listen.",
                                "ui:visible_when": {"field": "operation_mode", "equals": ["tag_for_tts", "guard_and_tag"]},
                            },
                        },
                    },
                    io_inputs=[
                        IOPortDecl(
                            id="text_input",
                            label="Reply",
                            io_type="text",
                            stream_modes=["stream", "batch"],
                            required=True,
                        )
                    ],
                    io_outputs=[
                        IOPortDecl(
                            id="text_output",
                            label="Output",
                            io_type="text",
                            stream_modes=["stream", "batch"],
                            required=True,
                        )
                    ],
                ),
            ],
        )

    @staticmethod
    def _should_tag_for_context(config: dict, ctx: dict) -> bool:
        if not bool(config.get("tag_only_when_audio", True)):
            return True
        if bool(ctx.get("force_tts")):
            return True
        req_mods = [str(m).lower() for m in (ctx.get("requested_modalities") or [])]
        if req_mods and "audio" not in req_mods:
            return False
        return bool(ctx.get("had_input_audio")) or ("audio" in req_mods)

    async def execute_node(
        self,
        node_type_id: str,
        config: dict,
        input_port_id: str | None,
        input_data: Any,
    ) -> Any:
        if node_type_id != "language_guard":
            return input_data

        node_id = config.get("node_id", "language_guard")
        msg = (
            input_data
            if isinstance(input_data, PipelineMessage)
            else PipelineMessage(session_id="default", source_node_id=node_id, data=str(input_data))
        )

        # Backward compatibility: legacy saved nodes without `operation_mode` that have detection/translation
        # providers configured keep acting as `guard_only`.
        raw_op_mode = str(config.get("operation_mode") or "").strip().lower()
        if not raw_op_mode:
            raw_op_mode = (
                "guard_only"
                if (config.get("detection_provider_id") or config.get("translation_provider_id"))
                else "tag_for_tts"
            )

        ctx = dict(msg.context or {})
        llm_ctx = read_llm_context(msg)
        primary_code, secondary_codes = resolve_guard_languages(config, llm_ctx)

        # --- Non-blocking stream-through path for `tag_for_tts` ---
        if raw_op_mode == "tag_for_tts" and msg.stream_type == StreamType.GENERATOR:
            should_tag = self._should_tag_for_context(config, ctx)
            if not should_tag and not secondary_codes:
                ctx["trace_summary"] = "stream passthrough (text-only turn)"
                return PipelineMessage(
                    session_id=msg.session_id,
                    source_node_id=node_id,
                    format=msg.format,
                    stream_type=StreamType.GENERATOR,
                    data=msg.data,
                    context=ctx,
                )

            strategy = str(config.get("tagging_strategy") or "hybrid")
            tagger_pid = config.get("tagger_provider_id")
            failover_pid = config.get("failover_provider_id")

            async def _stream_and_tag():
                parts: List[str] = []
                last_ctx = dict(ctx)
                async for chunk in msg.data:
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

                tail_ctx = dict(last_ctx)
                if secondary_codes:
                    annotated = annotate_markdown_target_spans(
                        full_text,
                        primary_lang=primary_code,
                        secondary_langs=secondary_codes,
                    )
                    if annotated and annotated != full_text:
                        tail_ctx["annotated_markdown"] = annotated

                if should_tag:
                    tagged_speech, note = await tag_text_hybrid(
                        full_text,
                        primary_lang=primary_code,
                        secondary_langs=secondary_codes,
                        strategy=strategy,
                        tagger_provider_id=tagger_pid,
                        failover_provider_id=failover_pid,
                        session_id=msg.session_id,
                    )
                    tail_ctx["tts_tagged_text"] = tagged_speech
                    tail_ctx["trace_summary"] = f"tagged for TTS ({note})"
                else:
                    tail_ctx["trace_summary"] = "stream passthrough + local phrase spans"

                yield PipelineMessage(
                    session_id=msg.session_id,
                    source_node_id=node_id,
                    format=PayloadFormat.TEXT,
                    stream_type=StreamType.NONE,
                    data="",
                    context=tail_ctx,
                )

            ctx["trace_summary"] = (
                f"stream-through + post-stream {config.get('tagging_strategy', 'hybrid')} TTS tagger"
                if should_tag
                else "stream-through + local phrase spans"
            )
            return PipelineMessage(
                session_id=msg.session_id,
                source_node_id=node_id,
                format=PayloadFormat.TEXT,
                stream_type=StreamType.GENERATOR,
                data=_stream_and_tag(),
                context=ctx,
            )

        # --- Batch path (collect stream if needed for guard_only / guard_and_tag) ---
        if msg.stream_type == StreamType.GENERATOR:
            chunks: List[str] = []
            async for chunk in msg.data:
                if isinstance(chunk, PipelineMessage):
                    txt = extract_text_data(chunk)
                    if txt:
                        chunks.append(txt)
                    if chunk.context:
                        ctx.update(chunk.context)
                elif isinstance(chunk, str):
                    chunks.append(chunk)
            text = "".join(chunks).strip()
        else:
            text = extract_text_data(msg).strip()

        if not text or is_pipeline_error_text(text):
            return msg

        final_text = text
        notes: List[str] = []

        # Step 1: Language enforcement (guard_only / guard_and_tag)
        if raw_op_mode in ("guard_only", "guard_and_tag") and primary_code and config.get("detection_provider_id"):
            sample = text[:160]
            detected = await call_llm_batch(
                primary_provider_id=config.get("detection_provider_id"),
                failover_provider_id=config.get("failover_provider_id"),
                system_prompt=_DETECT_PROMPT,
                user_text=sample,
                temperature=0.0,
                max_tokens=8,
                session_id=msg.session_id,
            )
            det_code = (detected or "").strip().lower()[:2]
            if not det_code or det_code == primary_code:
                notes.append(f"ok (detected={det_code or '?'}, target={primary_code})")
            elif config.get("translation_provider_id"):
                lang_name = language_display_name(primary_code)
                preserve_lang = str(config.get("preserve_target_language") or "").strip()
                translate_prompt = (
                    _BILINGUAL_TRANSLATE_PROMPT.replace("{language_name}", lang_name).replace("{preserve_lang}", preserve_lang)
                    if preserve_lang
                    else _TRANSLATE_PROMPT.replace("{language_name}", lang_name)
                )
                translated = await call_llm_batch(
                    primary_provider_id=config.get("translation_provider_id"),
                    failover_provider_id=config.get("failover_provider_id"),
                    system_prompt=translate_prompt,
                    user_text=text,
                    temperature=0.2,
                    max_tokens=2048,
                    session_id=msg.session_id,
                )
                final_text = (translated or text).strip()
                ctx["llm_text"] = final_text
                notes.append(f"translated {det_code} → {primary_code}")

        # Step 2: Hybrid A+B TTS language tagging + local Markdown phrase annotation (tag_for_tts / guard_and_tag)
        if raw_op_mode in ("tag_for_tts", "guard_and_tag"):
            if secondary_codes:
                annotated = annotate_markdown_target_spans(
                    final_text,
                    primary_lang=primary_code,
                    secondary_langs=secondary_codes,
                )
                if annotated and annotated != final_text:
                    ctx["annotated_markdown"] = annotated
            if self._should_tag_for_context(config, ctx):
                tagged_speech, tag_note = await tag_text_hybrid(
                    final_text,
                    primary_lang=primary_code,
                    secondary_langs=secondary_codes,
                    strategy=str(config.get("tagging_strategy") or "hybrid"),
                    tagger_provider_id=config.get("tagger_provider_id"),
                    failover_provider_id=config.get("failover_provider_id"),
                    session_id=msg.session_id,
                )
                ctx["tts_tagged_text"] = tagged_speech
                notes.append(tag_note)
            else:
                notes.append("skipped tag (text-only)")

        ctx["trace_summary"] = " | ".join(notes) if notes else "passthrough"
        return PipelineMessage(
            session_id=msg.session_id,
            source_node_id=node_id,
            format=PayloadFormat.TEXT,
            stream_type=StreamType.NONE,
            data=final_text,
            context=ctx,
        )
