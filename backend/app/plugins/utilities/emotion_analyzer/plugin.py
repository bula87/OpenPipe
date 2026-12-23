"""Emotion & Tone Analyzer Utility Plugin — detects user mood/frustration/confusion."""
from __future__ import annotations

import json
import re
from typing import Any

from app.core.llm_context import merge_llm_context
from app.core.protocol import PipelineMessage, extract_text_data
from app.engine.llm_helper import call_llm_batch
from app.plugins.base import BasePlugin
from app.schemas.plugin import IOPortDecl, LlmContextContribution, NodeManifest, PluginManifest

_DEFAULT_MOODS = (
    "neutral: Calm or matter-of-fact.\n"
    "curious: Eager to learn or asking engaged questions.\n"
    "confused: Unsure, stuck, or struggling with a concept.\n"
    "frustrated: Annoyed, blocked, or impatient.\n"
    "happy: Pleased, excited, or positive.\n"
    "sad: Discouraged or low energy."
)

_PROMPT = """\
Classify the user's tone/emotion. Reply with ONLY valid JSON:
{"mood": "<label>", "intensity": <0.0-1.0>}
Allowed labels:
{moods}
If unsure, use "neutral".
"""


class EmotionAnalyzerPlugin(BasePlugin):
    @classmethod
    def get_manifest(cls) -> PluginManifest:
        return PluginManifest(
            plugin_id="emotion_analyzer_utility",
            name="Emotion & Tone Analyzer",
            plugin_category="utility",
            icon="smile",
            description="Detects user emotion/tone (e.g. confused, frustrated, curious) and stamps llm_context.affective.",
            provided_nodes=[
                NodeManifest(
                    node_type_id="emotion_analyzer",
                    name="Emotion & Tone Analyzer",
                    description="Useful for tutors or support bots that adapt pacing when a user is confused or frustrated.",
                    node_class="dependent",
                    placement="middle",
                    ui_category="Context",
                    icon="smile",
                    color="pink",
                    config_schema={
                        "type": "object",
                        "required": ["classifier_provider_id"],
                        "properties": {
                            "classifier_provider_id": {
                                "type": "string",
                                "title": "Classifier LLM Provider",
                                "ui:widget": "capability_instance_selector",
                                "target_capability": "llm",
                            },
                            "failover_provider_id": {
                                "type": "string",
                                "title": "Failover LLM Provider (optional)",
                                "ui:widget": "capability_instance_selector",
                                "target_capability": "llm",
                            },
                            "moods": {
                                "type": "string",
                                "title": "Mood Labels (label: description per line)",
                                "ui:widget": "textarea",
                                "ui:options": {"rows": 5},
                                "default": _DEFAULT_MOODS,
                            },
                        },
                    },
                    io_inputs=[IOPortDecl(id="text_input", label="Input", io_type="text", stream_modes=["batch"], required=True)],
                    io_outputs=[IOPortDecl(id="text_output", label="Mood-Tagged", io_type="text", stream_modes=["batch"], required=True)],
                    provides_llm_context_vars=[
                        LlmContextContribution(
                            namespace="affective",
                            tag="{{ affective.user_mood }}",
                            hint="Detected user tone/mood label.",
                        ),
                    ],
                ),
            ],
        )

    @classmethod
    def validate_node_config(
        cls,
        node_type_id: str,
        config: dict,
        context: dict,
    ) -> list:
        if node_type_id == "emotion_analyzer" and not str((config or {}).get("classifier_provider_id") or "").strip():
            return [{
                "code": "MISSING_AUX_PROVIDER",
                "severity": "warning",
                "message": f"Select a Classifier LLM Provider on '{node_type_id}'.",
            }]
        return []

    async def execute_node(
        self,
        node_type_id: str,
        config: dict,
        input_port_id: str | None,
        input_data: Any,
    ) -> Any:
        if node_type_id != "emotion_analyzer":
            return input_data
        msg = input_data if isinstance(input_data, PipelineMessage) else PipelineMessage(
            session_id="default", source_node_id="emotion_analyzer", data=str(input_data)
        )
        text = extract_text_data(msg).strip()
        moods_raw = str(config.get("moods") or _DEFAULT_MOODS)
        raw = await call_llm_batch(
            primary_provider_id=config.get("classifier_provider_id"),
            failover_provider_id=config.get("failover_provider_id"),
            system_prompt=_PROMPT.replace("{moods}", moods_raw),
            user_text=text,
            temperature=0.0,
            max_tokens=60,
            response_format_mode="json_object",
            session_id=msg.session_id,
        )
        mood = "neutral"
        intensity = 0.5
        if raw:
            m = re.search(r"\{.*\}", raw, re.S)
            try:
                parsed = json.loads(m.group(0) if m else raw)
                if isinstance(parsed, dict):
                    mood = str(parsed.get("mood") or "neutral").strip().lower()
                    intensity = float(parsed.get("intensity") or 0.5)
            except Exception:
                pass

        new_ctx = merge_llm_context(msg, affective={"user_mood": mood, "intensity": intensity})
        new_ctx["mood"] = mood
        new_ctx["mood_intensity"] = intensity
        new_ctx["trace_summary"] = f"mood={mood} ({intensity:.2f})"
        return PipelineMessage(
            session_id=msg.session_id,
            source_node_id=config.get("node_id", "emotion_analyzer"),
            format=msg.format,
            stream_type=msg.stream_type,
            data=msg.data,
            context=new_ctx,
        )
