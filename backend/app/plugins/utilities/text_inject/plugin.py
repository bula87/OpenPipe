"""Text Inject Utility Plugin — emits a configured static or random-variant Jinja text turn."""
from __future__ import annotations

import random
from typing import Any

from app.core.llm_prompt import render_template
from app.core.protocol import PayloadFormat, PipelineMessage, StreamType
from app.plugins.base import BasePlugin
from app.schemas.plugin import IOPortDecl, NodeManifest, PluginManifest


class TextInjectPlugin(BasePlugin):
    @classmethod
    def get_manifest(cls) -> PluginManifest:
        return PluginManifest(
            plugin_id="text_inject_utility",
            name="Text Inject",
            plugin_category="utility",
            icon="type",
            description="Emits a configured static message (or random line from variants) rendered via Jinja2.",
            provided_nodes=[
                NodeManifest(
                    node_type_id="text_inject",
                    name="Text Inject",
                    description="Replace the message payload with a fixed or randomly-selected variant text (useful for canned branch replies or drill starters).",
                    node_class="native",
                    placement="middle",
                    ui_category="Routing & Flow",
                    icon="type",
                    color="slate",
                    config_schema={
                        "type": "object",
                        "properties": {
                            "message_text": {
                                "type": "string",
                                "title": "Message Text",
                                "ui:widget": "textarea",
                                "ui:options": {"rows": 3},
                                "default": "",
                            },
                            "message_variants": {
                                "type": "string",
                                "title": "Random Variants (one per line, overrides Message Text)",
                                "ui:widget": "textarea",
                                "ui:options": {"rows": 4},
                                "default": "",
                            },
                        },
                    },
                    io_inputs=[IOPortDecl(id="text_input", label="Input", io_type="text", stream_modes=["batch"], required=True)],
                    io_outputs=[IOPortDecl(id="text_output", label="Text", io_type="text", stream_modes=["batch"], required=True)],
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
        if node_type_id == "text_inject":
            cfg = config or {}
            if not str(cfg.get("message_text") or "").strip() and not str(cfg.get("message_variants") or "").strip():
                return [{
                    "code": "EMPTY_TEXT_INJECT",
                    "severity": "warning",
                    "message": "Text Inject has both Message Text and Random Variants empty.",
                }]
        return []

    async def execute_node(
        self,
        node_type_id: str,
        config: dict,
        input_port_id: str | None,
        input_data: Any,
    ) -> Any:
        if node_type_id != "text_inject":
            return input_data
        msg = input_data if isinstance(input_data, PipelineMessage) else PipelineMessage(
            session_id="default", source_node_id="text_inject", data=str(input_data)
        )
        variants = [ln.strip() for ln in str(config.get("message_variants") or "").splitlines() if ln.strip() and not ln.strip().startswith("#")]
        raw = random.choice(variants) if variants else str(config.get("message_text") or "")
        rendered = render_template(raw, msg)
        return PipelineMessage(
            session_id=msg.session_id,
            source_node_id=config.get("node_id", "text_inject"),
            format=PayloadFormat.TEXT,
            stream_type=StreamType.NONE,
            data=rendered,
            context={**(msg.context or {}), "trace_summary": f"injected {len(rendered)} chars"},
        )
