"""External API Caller Utility Plugin — generic REST/GraphQL HTTP call with Jinja templating."""
from __future__ import annotations

import json
import logging
import time
from typing import Any

from app.core.llm_context import merge_llm_context
from app.core.llm_prompt import render_template
from app.core.outbound_http import make_safe_async_client
from app.core.protocol import PayloadFormat, PipelineMessage, StreamType
from app.core.security import validate_outbound_url
from app.plugins.base import BasePlugin
from app.schemas.plugin import IOPortDecl, LlmContextContribution, NodeManifest, PluginManifest

logger = logging.getLogger(__name__)


def _redact_url(url: str) -> str:
    """Strip credentials, query and fragment before logging or surfacing a URL."""
    try:
        from urllib.parse import urlsplit, urlunsplit

        parts = urlsplit(url)
        host = parts.hostname or ""
        if parts.port:
            host = f"{host}:{parts.port}"
        return urlunsplit((parts.scheme, host, parts.path, "", ""))
    except Exception:
        return url.split("?", 1)[0].split("#", 1)[0]


def _public_error_text(exc: Exception) -> str:
    """Return a safe, concise error category without leaking upstream bodies/URLs."""
    return type(exc).__name__


def _extract_json_path(obj: Any, path: str) -> Any:
    cur = obj
    for part in (path or "").split("."):
        part = part.strip()
        if not part:
            continue
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        elif isinstance(cur, list):
            try:
                cur = cur[int(part)]
            except (ValueError, IndexError):
                return None
        else:
            return None
    return cur


class ExternalApiCallerPlugin(BasePlugin):
    @classmethod
    def get_manifest(cls) -> PluginManifest:
        return PluginManifest(
            plugin_id="external_api_caller_utility",
            name="External API Caller",
            plugin_category="utility",
            icon="globe",
            description="Calls any REST/GraphQL HTTP endpoint and injects the response into llm_context.custom.<key> or payload.",
            provided_nodes=[
                NodeManifest(
                    node_type_id="external_api_caller",
                    name="External API Caller",
                    description="Fetch external data (dictionaries, weather, CRM, webhooks) using Jinja2 templating in URL/headers/body.",
                    node_class="native",
                    placement="middle",
                    ui_category="Integrations",
                    icon="globe",
                    color="indigo",
                    config_schema={
                        "type": "object",
                        "required": ["url"],
                        "properties": {
                            "method": {"type": "string", "title": "HTTP Method", "enum": ["GET", "POST", "PUT", "PATCH", "DELETE"], "default": "GET"},
                            "url": {"type": "string", "title": "URL (supports {{ data }} / Jinja2)", "placeholder": "https://api.dictionaryapi.dev/api/v2/entries/es/{{ data }}"},
                            "headers": {"type": "string", "title": "Headers (JSON)", "ui:widget": "textarea", "ui:options": {"rows": 2}, "default": ""},
                            "body": {"type": "string", "title": "Request Body (POST/PUT/PATCH)", "ui:widget": "textarea", "ui:options": {"rows": 3}, "default": ""},
                            "extract_path": {"type": "string", "title": "JSON Extract Path (optional, e.g. data.0.definition)", "default": ""},
                            "output_mode": {
                                "type": "string",
                                "title": "Output Mode",
                                "enum": ["context_custom", "replace_payload"],
                                "enumNames": ["Store in {{ custom.<output_key> }} (keep user prompt)", "Replace message payload"],
                                "default": "context_custom",
                            },
                            "output_key": {
                                "type": "string",
                                "title": "Context Key Name",
                                "default": "api_result",
                                "ui:visible_when": {"field": "output_mode", "equals": "context_custom"},
                            },
                            "timeout_seconds": {"type": "number", "title": "Timeout (seconds)", "default": 15, "minimum": 1, "maximum": 120},
                        },
                    },
                    io_inputs=[IOPortDecl(id="text_input", label="Trigger", io_type="text", stream_modes=["batch"], required=True)],
                    io_outputs=[IOPortDecl(id="text_output", label="Response", io_type="text", stream_modes=["batch"], required=True)],
                    provides_llm_context_vars=[
                        LlmContextContribution(
                            namespace="custom",
                            tag="{{ custom.api_result }}",
                            hint="Response stored by External API Caller.",
                        ),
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
        if node_type_id != "external_api_caller":
            return input_data
        msg = input_data if isinstance(input_data, PipelineMessage) else PipelineMessage(
            session_id="default", source_node_id="external_api_caller", data=str(input_data)
        )
        url = render_template(str(config.get("url") or ""), msg).strip()
        if not url:
            return msg

        method = str(config.get("method") or "GET").upper()
        timeout = float(config.get("timeout_seconds") or 15)
        headers: dict = {}
        raw_headers = render_template(str(config.get("headers") or ""), msg).strip()
        if raw_headers:
            try:
                parsed_h = json.loads(raw_headers)
                if isinstance(parsed_h, dict):
                    headers = {str(k): str(v) for k, v in parsed_h.items()}
            except json.JSONDecodeError:
                pass

        raw_body = render_template(str(config.get("body") or ""), msg).strip()
        req_kwargs: dict = {"headers": headers, "timeout": timeout}
        if method in ("POST", "PUT", "PATCH") and raw_body:
            try:
                req_kwargs["json"] = json.loads(raw_body)
            except json.JSONDecodeError:
                req_kwargs["content"] = raw_body

        result_val: Any = ""
        safe_url = _redact_url(url)
        t0 = time.perf_counter()
        try:
            validate_outbound_url(url)
            async with make_safe_async_client(timeout=timeout) as client:
                resp = await client.request(method, url, **req_kwargs)
                resp.raise_for_status()
                # Cap upstream response body to avoid memory exhaustion on huge payloads.
                raw_text = resp.text[:64_000]
                extract_path = str(config.get("extract_path") or "").strip()
                if extract_path:
                    result_val = _extract_json_path(json.loads(raw_text), extract_path)
                else:
                    result_val = raw_text[:4000]
        except Exception as exc:
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
            logger.warning("External API Caller (%s %s) failed after %sms: %s", method, safe_url, elapsed_ms, type(exc).__name__)
            result_val = f"[External API error: {_public_error_text(exc)}]"

        mode = str(config.get("output_mode") or "context_custom")
        if mode == "context_custom":
            key = str(config.get("output_key") or "api_result").strip() or "api_result"
            new_ctx = merge_llm_context(msg, custom={key: result_val})
            new_ctx["trace_summary"] = f"{method} {safe_url[:50]} → custom.{key}"
            return PipelineMessage(
                session_id=msg.session_id,
                source_node_id=config.get("node_id", "external_api_caller"),
                format=msg.format,
                stream_type=StreamType.NONE,
                data=msg.data,
                context=new_ctx,
            )

        out_text = json.dumps(result_val, ensure_ascii=False) if isinstance(result_val, (dict, list)) else str(result_val)
        return PipelineMessage(
            session_id=msg.session_id,
            source_node_id=config.get("node_id", "external_api_caller"),
            format=PayloadFormat.TEXT,
            stream_type=StreamType.NONE,
            data=out_text,
            context={**(msg.context or {}), "trace_summary": f"{method} {safe_url[:50]} ({len(out_text)} chars)"},
        )
