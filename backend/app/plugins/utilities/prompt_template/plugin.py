"""Prompt / Text Transform Utility Plugin — sandboxed Jinja2 payload or variable transform."""
from __future__ import annotations

from typing import Any

from app.core.llm_context import merge_llm_context
from app.core.llm_prompt import render_template
from app.core.protocol import PayloadFormat, PipelineMessage, StreamType
from app.plugins.base import BasePlugin
from app.schemas.plugin import IOPortDecl, NodeManifest, PluginManifest


class PromptTemplatePlugin(BasePlugin):
    @classmethod
    def get_manifest(cls) -> PluginManifest:
        return PluginManifest(
            plugin_id="prompt_template_utility",
            name="Prompt / Text Transform",
            plugin_category="utility",
            icon="wand-2",
            description="Renders a sandboxed Jinja2 template to reshape the message payload or set a context variable.",
            provided_nodes=[
                NodeManifest(
                    node_type_id="prompt_template",
                    name="Prompt / Text Transform",
                    description="Transform message.data or compute a derived variable in system_variables.<target_key> using Jinja2.",
                    node_class="native",
                    placement="middle",
                    ui_category="Routing & Flow",
                    icon="wand-2",
                    color="indigo",
                    config_schema={
                        "type": "object",
                        "properties": {
                            "mode": {
                                "type": "string",
                                "title": "Output Mode",
                                "enum": ["replace_payload", "set_variable"],
                                "enumNames": [
                                    "Replace message payload text",
                                    "Store result into system_variables.<target_key>",
                                ],
                                "default": "replace_payload",
                            },
                            "target_key": {
                                "type": "string",
                                "title": "Target Variable Name",
                                "default": "computed_prompt",
                                "ui:visible_when": {"field": "mode", "equals": "set_variable"},
                            },
                            "template": {
                                "type": "string",
                                "title": "Jinja2 Template",
                                "ui:widget": "jinja_template",
                                "ui:options": {"rows": 6, "monospace": True},
                                "default": "{{ data }}",
                            },
                        },
                    },
                    io_inputs=[IOPortDecl(id="text_input", label="Input", io_type="text", stream_modes=["batch"], required=True)],
                    io_outputs=[IOPortDecl(id="text_output", label="Output", io_type="text", stream_modes=["batch"], required=True)],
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
        if node_type_id != "prompt_template":
            return input_data
        msg = input_data if isinstance(input_data, PipelineMessage) else PipelineMessage(
            session_id="default", source_node_id="prompt_template", data=str(input_data)
        )
        rendered = render_template(str(config.get("template") or "{{ data }}"), msg)
        mode = str(config.get("mode") or "replace_payload")
        if mode == "set_variable":
            key = str(config.get("target_key") or "computed_prompt").strip()
            new_ctx = merge_llm_context(msg, system_variables={key: rendered})
            new_ctx["trace_summary"] = f"set system_variables.{key}"
            return PipelineMessage(
                session_id=msg.session_id,
                source_node_id=config.get("node_id", "prompt_template"),
                format=msg.format,
                stream_type=StreamType.NONE,
                data=msg.data,
                context=new_ctx,
            )
        out_ctx = {**(msg.context or {}), "trace_summary": f"rendered {len(rendered)} chars"}
        return PipelineMessage(
            session_id=msg.session_id,
            source_node_id=config.get("node_id", "prompt_template"),
            format=PayloadFormat.TEXT,
            stream_type=StreamType.NONE,
            data=rendered,
            context=out_ctx,
        )
