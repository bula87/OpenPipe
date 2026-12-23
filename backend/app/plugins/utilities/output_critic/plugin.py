"""Output Critic / Refiner Utility Plugin — post-LLM quality check and optional rewrite."""
from __future__ import annotations

from typing import Any

from app.core.protocol import PayloadFormat, PipelineMessage, StreamType, extract_text_data, is_pipeline_error_text
from app.engine.llm_helper import call_llm_batch
from app.plugins.base import BasePlugin
from app.schemas.plugin import IOPortDecl, NodeManifest, PluginManifest

_DEFAULT_RUBRIC = """\
You are a strict response reviewer.
Check whether the Assistant Draft satisfies all of the following criteria:
- Directly answers the user's question clearly and accurately.
- Stays in the requested role and language.
- Contains no policy violations or broken formatting.

If the draft passes all criteria, reply with ONLY the single word: PASS
Otherwise, output ONLY the improved, rewritten response (no commentary or preface).
"""


class OutputCriticPlugin(BasePlugin):
    @classmethod
    def get_manifest(cls) -> PluginManifest:
        return PluginManifest(
            plugin_id="output_critic_utility",
            name="Output Critic / Refiner",
            plugin_category="utility",
            icon="check-circle",
            description="Evaluates an LLM draft reply against a custom rubric and either passes it through or rewrites it.",
            provided_nodes=[
                NodeManifest(
                    node_type_id="output_critic",
                    name="Output Critic / Refiner",
                    description="Place between LLM Processor and OpenAI API Output to enforce teaching/format/policy rubrics.",
                    node_class="dependent",
                    placement="middle",
                    ui_category="Guardrails & Quality",
                    icon="check-circle",
                    color="teal",
                    config_schema={
                        "type": "object",
                        "required": ["critic_provider_id"],
                        "properties": {
                            "critic_provider_id": {
                                "type": "string",
                                "title": "Critic LLM Provider",
                                "ui:widget": "capability_instance_selector",
                                "target_capability": "llm",
                            },
                            "failover_provider_id": {
                                "type": "string",
                                "title": "Failover LLM Provider (optional)",
                                "ui:widget": "capability_instance_selector",
                                "target_capability": "llm",
                            },
                            "rubric_prompt": {
                                "type": "string",
                                "title": "Review Rubric & Rewrite Instructions",
                                "ui:widget": "textarea",
                                "ui:options": {"rows": 8},
                                "default": _DEFAULT_RUBRIC,
                            },
                            "temperature": {
                                "type": "number",
                                "title": "Temperature",
                                "default": 0.2,
                                "minimum": 0.0,
                                "maximum": 1.5,
                            },
                        },
                    },
                    io_inputs=[IOPortDecl(id="text_input", label="Draft Reply", io_type="text", stream_modes=["batch"], required=True)],
                    io_outputs=[IOPortDecl(id="text_output", label="Verified Reply", io_type="text", stream_modes=["batch"], required=True)],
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
        if node_type_id == "output_critic" and not str((config or {}).get("critic_provider_id") or "").strip():
            return [{
                "code": "MISSING_AUX_PROVIDER",
                "severity": "warning",
                "message": "Select a Critic LLM Provider.",
            }]
        return []

    async def execute_node(
        self,
        node_type_id: str,
        config: dict,
        input_port_id: str | None,
        input_data: Any,
    ) -> Any:
        if node_type_id != "output_critic":
            return input_data
        msg = input_data if isinstance(input_data, PipelineMessage) else PipelineMessage(
            session_id="default", source_node_id="output_critic", data=str(input_data)
        )
        draft = extract_text_data(msg).strip()
        if not draft or is_pipeline_error_text(draft):
            return msg

        rubric = str(config.get("rubric_prompt") or _DEFAULT_RUBRIC)
        user_turn = str((msg.context or {}).get("working_memory_user_text") or "")
        review_input = f"User Message:\n{user_turn}\n\nAssistant Draft:\n{draft}" if user_turn else f"Assistant Draft:\n{draft}"
        verdict = await call_llm_batch(
            primary_provider_id=config.get("critic_provider_id"),
            failover_provider_id=config.get("failover_provider_id"),
            system_prompt=rubric,
            user_text=review_input,
            temperature=float(config.get("temperature", 0.2) or 0.2),
            max_tokens=1500,
            session_id=msg.session_id,
        )
        if not verdict or verdict.strip().upper() == "PASS":
            return PipelineMessage(
                session_id=msg.session_id,
                source_node_id=config.get("node_id", "output_critic"),
                format=PayloadFormat.TEXT,
                stream_type=StreamType.NONE,
                data=draft,
                context={**(msg.context or {}), "trace_summary": "PASS (unchanged)"},
            )

        return PipelineMessage(
            session_id=msg.session_id,
            source_node_id=config.get("node_id", "output_critic"),
            format=PayloadFormat.TEXT,
            stream_type=StreamType.NONE,
            data=verdict.strip(),
            context={**(msg.context or {}), "llm_text": verdict.strip(), "trace_summary": "rewritten by critic"},
        )
