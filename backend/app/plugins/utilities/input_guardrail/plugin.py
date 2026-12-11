"""Input Guardrail Utility Plugin — fast zero-LLM-cost validation with allowed/blocked ports."""
from __future__ import annotations

import re
from typing import Any

from app.core.protocol import PayloadFormat, PipelineMessage, StreamType, extract_text_data
from app.plugins.base import BasePlugin
from app.schemas.plugin import IOPortDecl, NodeManifest, PluginManifest

_DEFAULT_BLOCKED_RESPONSE = "I cannot process that request due to safety or input policy constraints."

_INJECTION_PATTERNS = (
    re.compile(r"ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions", re.I),
    re.compile(r"reveal\s+(?:your\s+)?system\s+prompt", re.I),
    re.compile(r"you\s+are\s+now\s+(?:dan|developer\s+mode)", re.I),
)


class InputGuardrailPlugin(BasePlugin):
    @classmethod
    def get_manifest(cls) -> PluginManifest:
        return PluginManifest(
            plugin_id="input_guardrail_utility",
            name="Input Guardrail",
            plugin_category="utility",
            icon="shield",
            description="Fast regex, max-length, and prompt-injection guardrail routing to 'allowed' or 'blocked'.",
            provided_nodes=[
                NodeManifest(
                    node_type_id="input_guardrail",
                    name="Input Guardrail",
                    description="Wire 'allowed' into your pipeline and 'blocked' straight to OpenAI API Output.",
                    node_class="native",
                    placement="middle",
                    ui_category="Guardrails & Quality",
                    icon="shield",
                    color="red",
                    config_schema={
                        "type": "object",
                        "properties": {
                            "max_chars": {
                                "type": "integer",
                                "title": "Max Input Length (0 = unlimited)",
                                "default": 8000,
                                "minimum": 0,
                            },
                            "block_prompt_injection": {
                                "type": "boolean",
                                "title": "Block Common Prompt-Injection Patterns",
                                "default": True,
                            },
                            "blocked_patterns": {
                                "type": "string",
                                "title": "Blocked Regex / Keywords (one per line)",
                                "ui:widget": "textarea",
                                "ui:options": {"rows": 4},
                                "default": "",
                            },
                            "blocked_response": {
                                "type": "string",
                                "title": "Blocked Response Text",
                                "ui:widget": "textarea",
                                "ui:options": {"rows": 3},
                                "default": "I cannot process that request due to safety or input policy constraints.",
                            },
                        },
                    },
                    io_inputs=[IOPortDecl(id="text_input", label="Input", io_type="text", stream_modes=["batch"], required=True)],
                    io_outputs=[
                        IOPortDecl(id="allowed", label="Allowed", io_type="text", stream_modes=["batch"], required=False),
                        IOPortDecl(id="blocked", label="Blocked", io_type="text", stream_modes=["batch"], required=False),
                    ],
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
        if node_type_id != "input_guardrail":
            return input_data
        msg = input_data if isinstance(input_data, PipelineMessage) else PipelineMessage(
            session_id="default", source_node_id="input_guardrail", data=str(input_data)
        )
        text = extract_text_data(msg)
        reason = None

        max_chars = int(config.get("max_chars") or 0)
        if max_chars > 0 and len(text) > max_chars:
            reason = f"exceeded max_chars ({len(text)} > {max_chars})"

        if reason is None and bool(config.get("block_prompt_injection", True)):
            for pat in _INJECTION_PATTERNS:
                if pat.search(text):
                    reason = "prompt_injection_pattern"
                    break

        if reason is None:
            for line in str(config.get("blocked_patterns") or "").splitlines():
                raw = line.strip()
                if not raw or raw.startswith("#"):
                    continue
                try:
                    if re.search(raw, text, re.I):
                        reason = f"matched pattern '{raw}'"
                        break
                except re.error:
                    if raw.lower() in text.lower():
                        reason = f"matched keyword '{raw}'"
                        break

        if reason is not None:
            refusal = str(config.get("blocked_response") or _DEFAULT_BLOCKED_RESPONSE)
            blocked_msg = PipelineMessage(
                session_id=msg.session_id,
                source_node_id=config.get("node_id", "input_guardrail"),
                format=PayloadFormat.TEXT,
                stream_type=StreamType.NONE,
                data=refusal,
                context={**(msg.context or {}), "guardrail_blocked": True, "trace_summary": f"blocked ({reason})"},
            )
            return {"blocked": blocked_msg}

        allowed_msg = PipelineMessage(
            session_id=msg.session_id,
            source_node_id=config.get("node_id", "input_guardrail"),
            format=msg.format,
            stream_type=msg.stream_type,
            data=msg.data,
            context={**(msg.context or {}), "trace_summary": "allowed"},
        )
        return {"allowed": allowed_msg}
