"""Custom Variables Utility Plugin — pipeline-level key: value constants."""
from __future__ import annotations

import re
from typing import Any, Dict

from app.core.llm_context import merge_llm_context
from app.core.llm_prompt import render_template
from app.core.protocol import PipelineMessage
from app.plugins.base import BasePlugin
from app.schemas.plugin import IOPortDecl, LlmContextContribution, NodeManifest, PluginManifest

_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

_DEFAULT_VARS = (
    "# Format: key: value (lines starting with '#' are comments)\n"
    "target_language: Spanish\n"
    "correction_style: gentle\n"
)


def _parse_vars(raw: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for line in (raw or "").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or ":" not in s:
            continue
        k, _, v = s.partition(":")
        k, v = k.strip(), v.strip()
        if _IDENT_RE.match(k):
            out[k] = v
    return out


class CustomVariablesPlugin(BasePlugin):
    @classmethod
    def get_manifest(cls) -> PluginManifest:
        return PluginManifest(
            plugin_id="custom_variables_utility",
            name="Custom Variables",
            plugin_category="utility",
            icon="settings",
            description="Injects pipeline-level key: value constants into llm_context.system_variables.",
            provided_nodes=[
                NodeManifest(
                    node_type_id="custom_variables",
                    name="Custom Variables",
                    description="Define constants (e.g. target_language: Spanish) accessible via {{ system_variables.<key> }} or {{ <key> }}.",
                    node_class="native",
                    placement="middle",
                    ui_category="Context",
                    icon="settings",
                    color="slate",
                    config_schema={
                        "type": "object",
                        "properties": {
                            "variables": {
                                "type": "string",
                                "title": "Variables (key: value per line)",
                                "ui:widget": "textarea",
                                "ui:options": {"rows": 6, "monospace": True},
                                "default": _DEFAULT_VARS,
                            },
                        },
                    },
                    io_inputs=[IOPortDecl(id="text_input", label="Input", io_type="text", stream_modes=["batch", "stream"], required=True)],
                    io_outputs=[IOPortDecl(id="text_output", label="Tagged", io_type="text", stream_modes=["batch", "stream"], required=True)],
                    provides_llm_context_vars=[
                        LlmContextContribution(
                            namespace="system_variables",
                            tag="{{ system_variables.target_language | default('') }}",
                            hint="Custom variable key (any key defined in Custom Variables).",
                        ),
                    ],
                ),
            ],
        )

    @classmethod
    def get_static_context(cls, config: Dict[str, Any]) -> Dict[str, Any]:
        parsed = _parse_vars(str(config.get("variables") or ""))
        return {"system_variables": parsed} if parsed else {}

    async def execute_node(
        self,
        node_type_id: str,
        config: dict,
        input_port_id: str | None,
        input_data: Any,
    ) -> Any:
        if node_type_id != "custom_variables":
            return input_data
        msg = input_data if isinstance(input_data, PipelineMessage) else PipelineMessage(
            session_id="default", source_node_id="custom_variables", data=str(input_data)
        )
        parsed = _parse_vars(str(config.get("variables") or ""))
        if not parsed:
            return msg
        resolved: Dict[str, str] = {}
        for k, v in parsed.items():
            resolved[k] = render_template(v, msg, extra_vars=resolved)
        new_ctx = merge_llm_context(msg, system_variables=resolved)
        new_ctx["trace_summary"] = f"set {list(resolved.keys())}"
        return PipelineMessage(
            session_id=msg.session_id,
            source_node_id=config.get("node_id", "custom_variables"),
            format=msg.format,
            stream_type=msg.stream_type,
            data=msg.data,
            context=new_ctx,
        )
