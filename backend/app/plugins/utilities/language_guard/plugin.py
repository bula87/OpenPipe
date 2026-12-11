"""Language Guard Utility Plugin — ensures LLM reply matches static or dynamic target language."""
from __future__ import annotations

from typing import Any

from app.core.llm_context import read_llm_context
from app.core.llm_prompt import LANGUAGE_NAMES, language_display_name
from app.core.protocol import PayloadFormat, PipelineMessage, StreamType, extract_text_data, is_pipeline_error_text
from app.engine.llm_helper import call_llm_batch
from app.plugins.base import BasePlugin
from app.plugins.utilities.user_settings.plugin import language_name_to_code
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


class LanguageGuardPlugin(BasePlugin):
    @classmethod
    def get_manifest(cls) -> PluginManifest:
        return PluginManifest(
            plugin_id="language_guard_utility",
            name="Language Guard",
            plugin_category="utility",
            icon="languages",
            description="Detects the language of an LLM reply and translates it if it does not match the target language.",
            provided_nodes=[
                NodeManifest(
                    node_type_id="language_guard",
                    name="Language Guard",
                    description="Enforce a fixed output language (e.g. 'es' for Spanish immersion) or a dynamic system variable.",
                    node_class="dependent",
                    placement="middle",
                    ui_category="Guardrails & Quality",
                    icon="languages",
                    color="teal",
                    config_schema={
                        "type": "object",
                        "required": ["detection_provider_id", "translation_provider_id"],
                        "properties": {
                            "target_language_mode": {
                                "type": "string",
                                "title": "Target Language Source",
                                "enum": ["static", "context_var", "user_settings"],
                                "enumNames": [
                                    "Static language code (below)",
                                    "From system_variables.<key>",
                                    "From user_settings.<key> (dynamic per-user)",
                                ],
                                "default": "static",
                            },
                            "target_language": {
                                "type": "string",
                                "title": "Target Language Code (ISO-639-1)",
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
                                "title": "Bilingual Mode: Preserve Language Examples (optional)",
                                "default": "",
                                "placeholder": "e.g. Spanish (keeps Spanish examples intact while translating explanations)",
                            },
                            "detection_provider_id": {
                                "type": "string",
                                "title": "Detection LLM Provider",
                                "ui:widget": "capability_instance_selector",
                                "target_capability": "llm",
                            },
                            "translation_provider_id": {
                                "type": "string",
                                "title": "Translation LLM Provider",
                                "ui:widget": "capability_instance_selector",
                                "target_capability": "llm",
                            },
                            "failover_provider_id": {
                                "type": "string",
                                "title": "Failover LLM Provider (optional)",
                                "ui:widget": "capability_instance_selector",
                                "target_capability": "llm",
                            },
                        },
                    },
                    io_inputs=[IOPortDecl(id="text_input", label="Reply", io_type="text", stream_modes=["batch"], required=True)],
                    io_outputs=[IOPortDecl(id="text_output", label="Guarded Reply", io_type="text", stream_modes=["batch"], required=True)],
                ),
            ],
        )

    async def execute_node(
        self,
        node_type_id: str,
        config: dict,
        input_port_id: str | None,
        input_data: Any,
    ) -> Any:
        if node_type_id != "language_guard":
            return input_data
        msg = input_data if isinstance(input_data, PipelineMessage) else PipelineMessage(
            session_id="default", source_node_id="language_guard", data=str(input_data)
        )
        text = extract_text_data(msg).strip()
        if not text or is_pipeline_error_text(text):
            return msg

        mode = str(config.get("target_language_mode") or "static")
        llm_ctx = read_llm_context(msg)
        if mode == "user_settings":
            var_key = str(config.get("target_language_var") or "native_language").strip()
            raw_val = str((llm_ctx.get("user_settings") or {}).get(var_key) or "").strip()
            target_code = language_name_to_code(raw_val)
        elif mode == "context_var":
            var_key = str(config.get("target_language_var") or "target_language").strip()
            raw_val = str((llm_ctx.get("system_variables") or {}).get(var_key) or "").strip()
            target_code = language_name_to_code(raw_val) or raw_val.lower()[:2]
        else:
            target_code = str(config.get("target_language") or "es").strip().lower()[:2]

        if not target_code:
            return msg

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
        if not det_code or det_code == target_code:
            return PipelineMessage(
                session_id=msg.session_id,
                source_node_id=config.get("node_id", "language_guard"),
                format=PayloadFormat.TEXT,
                stream_type=StreamType.NONE,
                data=text,
                context={**(msg.context or {}), "trace_summary": f"ok (detected={det_code or '?'}, target={target_code})"},
            )

        lang_name = language_display_name(target_code)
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
        return PipelineMessage(
            session_id=msg.session_id,
            source_node_id=config.get("node_id", "language_guard"),
            format=PayloadFormat.TEXT,
            stream_type=StreamType.NONE,
            data=final_text,
            context={
                **(msg.context or {}),
                "llm_text": final_text,
                "trace_summary": f"translated {det_code} → {target_code}",
            },
        )
