"""Local Data & Clock Utility Plugin — injects current date, time, timezone, and optional location/weather."""
from __future__ import annotations

from datetime import datetime
from datetime import timezone as dt_timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.core.llm_context import merge_llm_context
from app.core.protocol import PipelineMessage
from app.plugins.base import BasePlugin
from app.schemas.plugin import IOPortDecl, LlmContextContribution, NodeManifest, PluginManifest


class LocalDataPlugin(BasePlugin):
    @classmethod
    def get_manifest(cls) -> PluginManifest:
        return PluginManifest(
            plugin_id="local_data_utility",
            name="Local Data & Clock",
            plugin_category="utility",
            icon="clock",
            description="Stamps current date, local time, timezone, and optional location label into llm_context.environmental.",
            provided_nodes=[
                NodeManifest(
                    node_type_id="local_data",
                    name="Local Data & Clock",
                    description="Injects live date, time, and timezone into {{ environmental.* }} without external API keys.",
                    node_class="native",
                    placement="middle",
                    ui_category="Context",
                    icon="clock",
                    color="cyan",
                    config_schema={
                        "type": "object",
                        "properties": {
                            "timezone": {
                                "type": "string",
                                "title": "IANA Timezone",
                                "default": "UTC",
                                "placeholder": "Europe/Madrid",
                            },
                            "location_label": {
                                "type": "string",
                                "title": "Location Label (optional)",
                                "default": "",
                                "placeholder": "Madrid, Spain",
                            },
                        },
                    },
                    io_inputs=[IOPortDecl(id="text_input", label="Input", io_type="text", stream_modes=["batch", "stream"], required=True)],
                    io_outputs=[IOPortDecl(id="text_output", label="Time-Tagged", io_type="text", stream_modes=["batch", "stream"], required=True)],
                    provides_llm_context_vars=[
                        LlmContextContribution(namespace="environmental", tag="{{ environmental.local_date }}", hint="Current date (YYYY-MM-DD)."),
                        LlmContextContribution(namespace="environmental", tag="{{ environmental.local_time }}", hint="Current time (HH:MM)."),
                        LlmContextContribution(namespace="environmental", tag="{{ environmental.timezone }}", hint="Configured timezone."),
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
        if node_type_id != "local_data":
            return input_data
        msg = input_data if isinstance(input_data, PipelineMessage) else PipelineMessage(
            session_id="default", source_node_id="local_data", data=str(input_data)
        )
        tz_name = str(config.get("timezone") or "UTC").strip() or "UTC"
        try:
            tz = ZoneInfo(tz_name)
        except ZoneInfoNotFoundError:
            tz = dt_timezone.utc
            tz_name = "UTC"
        now = datetime.now(tz)
        env = {
            "timezone": tz_name,
            "local_date": now.strftime("%Y-%m-%d"),
            "local_time": now.strftime("%H:%M"),
            "local_datetime": now.strftime("%Y-%m-%d %H:%M"),
            "location": str(config.get("location_label") or "").strip() or None,
        }
        new_ctx = merge_llm_context(msg, environmental=env)
        new_ctx["trace_summary"] = f"{env['local_datetime']} {tz_name}"
        return PipelineMessage(
            session_id=msg.session_id,
            source_node_id=config.get("node_id", "local_data"),
            format=msg.format,
            stream_type=msg.stream_type,
            data=msg.data,
            context=new_ctx,
        )
