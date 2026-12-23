"""Intent Extractor Utility Plugin — classifies user intent with Primary + Failover LLM."""
from __future__ import annotations

import re
from typing import Any, List

from app.core.llm_context import merge_llm_context
from app.core.protocol import PipelineMessage, extract_text_data
from app.engine.llm_helper import call_llm_batch
from app.plugins.base import BasePlugin
from app.schemas.plugin import IOPortDecl, LlmContextContribution, NodeManifest, PluginManifest

_DEFAULT_INTENTS = (
    "grammar: Questions about grammar rules, conjugations, or sentence structure.\n"
    "quiz: Requests for exercises, drills, flashcards, or testing knowledge.\n"
    "conversation: General chat, roleplay, or open-ended practice.\n"
    "general: Anything else."
)

_DEFAULT_PROMPT = """\
You are a strict intent classifier.
Choose exactly ONE label from the list below that best matches the user's message.
Reply with ONLY the chosen label (lowercase, no quotes, no punctuation, no explanation).

Available intents:
{intents}

If none match, reply with: {fallback}
"""


def _parse_intent_labels(raw: str) -> List[str]:
    labels: List[str] = []
    for line in (raw or "").splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        label = s.split(":", 1)[0].strip().lower()
        if label:
            labels.append(label)
    return labels


class IntentExtractorPlugin(BasePlugin):
    @classmethod
    def get_manifest(cls) -> PluginManifest:
        return PluginManifest(
            plugin_id="intent_extractor_utility",
            name="Intent Extractor",
            plugin_category="utility",
            icon="compass",
            description="Classifies user text into a defined set of intents and stamps context['intent'] & routing.intent.",
            provided_nodes=[
                NodeManifest(
                    node_type_id="intent_extractor",
                    name="Intent Extractor",
                    description="Pair with Condition / Intent Router to send different intents down specialized pipeline branches.",
                    node_class="dependent",
                    placement="middle",
                    ui_stage="preparing",
                    ui_category="Routing & Flow",
                    icon="compass",
                    color="purple",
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
                            "intents": {
                                "type": "string",
                                "title": "Intents (label: description per line)",
                                "ui:widget": "textarea",
                                "ui:options": {"rows": 5},
                                "default": _DEFAULT_INTENTS,
                            },
                            "fallback_intent": {
                                "type": "string",
                                "title": "Fallback Intent",
                                "default": "general",
                            },
                        },
                    },
                    io_inputs=[IOPortDecl(id="text_input", label="Input", io_type="text", stream_modes=["batch"], required=True)],
                    io_outputs=[IOPortDecl(id="text_output", label="Classified", io_type="text", stream_modes=["batch"], required=True)],
                    provides_llm_context_vars=[
                        LlmContextContribution(
                            namespace="routing",
                            tag="{{ routing.intent }}",
                            hint="Intent label classified by Intent Extractor.",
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
        if node_type_id == "intent_extractor" and not str((config or {}).get("classifier_provider_id") or "").strip():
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
        if node_type_id != "intent_extractor":
            return input_data
        msg = input_data if isinstance(input_data, PipelineMessage) else PipelineMessage(
            session_id="default", source_node_id="intent_extractor", data=str(input_data)
        )
        text = extract_text_data(msg).strip()
        intents_raw = str(config.get("intents") or _DEFAULT_INTENTS)
        fallback = str(config.get("fallback_intent") or "general").strip().lower()
        labels = _parse_intent_labels(intents_raw)

        prompt = _DEFAULT_PROMPT.replace("{intents}", intents_raw).replace("{fallback}", fallback)
        reply = await call_llm_batch(
            primary_provider_id=config.get("classifier_provider_id"),
            failover_provider_id=config.get("failover_provider_id"),
            system_prompt=prompt,
            user_text=text,
            temperature=0.0,
            max_tokens=24,
            session_id=msg.session_id,
        )
        chosen = fallback
        if reply:
            clean = re.sub(r"[^a-z0-9_-]", "", reply.strip().lower().split()[0])
            if clean in labels:
                chosen = clean

        new_ctx = merge_llm_context(msg, routing={"intent": chosen})
        new_ctx["intent"] = chosen
        new_ctx["trace_summary"] = f"intent={chosen}"
        return PipelineMessage(
            session_id=msg.session_id,
            source_node_id=config.get("node_id", "intent_extractor"),
            format=msg.format,
            stream_type=msg.stream_type,
            data=msg.data,
            context=new_ctx,
        )
