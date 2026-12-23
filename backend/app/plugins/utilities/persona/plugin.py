"""Role / Persona Utility Plugin — stamps character/role definition into llm_context.persona."""
from __future__ import annotations

from typing import Any

from app.core.llm_context import merge_llm_context
from app.core.llm_prompt import render_template
from app.core.protocol import PipelineMessage
from app.plugins.base import BasePlugin
from app.schemas.plugin import IOPortDecl, LlmContextContribution, NodeManifest, PluginManifest


class PersonaPlugin(BasePlugin):
    @classmethod
    def get_manifest(cls) -> PluginManifest:
        return PluginManifest(
            plugin_id="persona_utility",
            name="Role / Persona",
            plugin_category="utility",
            icon="user-circle",
            description="Defines the assistant's role, tone, expertise, and constraints for downstream LLM nodes.",
            provided_nodes=[
                NodeManifest(
                    node_type_id="persona",
                    name="Role / Persona",
                    description=(
                        "Author the assistant's role definition (e.g. Spanish Teacher, Code Reviewer, Support Agent). "
                        "Exposed as {{ persona.character_definition }}. Supports Jinja2 variables from upstream nodes."
                    ),
                    node_class="native",
                    placement="middle",
                    ui_category="Context",
                    icon="user-circle",
                    color="indigo",
                    config_schema={
                        "type": "object",
                        "required": ["character_definition"],
                        "properties": {
                            "character_definition": {
                                "type": "string",
                                "title": "Role / Character Definition",
                                "ui:widget": "textarea",
                                "ui:options": {"rows": 8},
                                "default": "",
                                "placeholder": "You are an encouraging Spanish teacher specializing in conversational fluency and clear grammar explanations...",
                            },
                        },
                    },
                    io_inputs=[IOPortDecl(id="text_input", label="Input", io_type="text", stream_modes=["batch", "stream"], required=True)],
                    io_outputs=[IOPortDecl(id="text_output", label="Role-Tagged", io_type="text", stream_modes=["batch", "stream"], required=True)],
                    provides_llm_context_vars=[
                        LlmContextContribution(
                            namespace="persona",
                            tag="{{ persona.character_definition }}",
                            hint="Role / character definition text.",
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
        if node_type_id == "persona" and not str((config or {}).get("character_definition") or "").strip():
            return [{
                "code": "EMPTY_PERSONA",
                "severity": "warning",
                "message": "Role / Persona has an empty Role / Character Definition.",
            }]
        return []

    async def execute_node(
        self,
        node_type_id: str,
        config: dict,
        input_port_id: str | None,
        input_data: Any,
    ) -> Any:
        if node_type_id != "persona":
            return input_data
        msg = input_data if isinstance(input_data, PipelineMessage) else PipelineMessage(
            session_id="default", source_node_id="persona", data=str(input_data)
        )
        raw = str(config.get("character_definition") or "").strip()
        if not raw:
            return msg
        rendered = render_template(raw, msg).strip()
        new_ctx = merge_llm_context(msg, persona={"character_definition": rendered, "identity_core": rendered})
        new_ctx["trace_summary"] = f"stamped role ({len(rendered)} chars)"
        return PipelineMessage(
            session_id=msg.session_id,
            source_node_id=config.get("node_id", "persona"),
            format=msg.format,
            stream_type=msg.stream_type,
            data=msg.data,
            context=new_ctx,
        )
