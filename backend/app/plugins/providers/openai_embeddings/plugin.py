"""OpenAI-Compatible Embeddings Provider Plugin (with Primary + Failover)."""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Dict, List, Optional

import httpx

from app.core.contracts import CAP_EMBEDDING
from app.core.outbound_http import make_safe_async_client
from app.core.protocol import PayloadFormat, PipelineMessage, StreamType, extract_text_data
from app.core.provider_http import (
    fetch_models_from_upstream,
    format_http_error_detail,
)
from app.core.security import decrypt_secret, validate_outbound_url
from app.plugins.base import BasePlugin
from app.schemas.plugin import IOPortDecl, NodeManifest, PluginManifest

logger = logging.getLogger(__name__)

VENDOR_OPENAI = "openai"
VENDOR_NVIDIA_NIM = "nvidia_nim"

_shared_client: Optional[httpx.AsyncClient] = None


async def _get_client() -> httpx.AsyncClient:
    global _shared_client
    if _shared_client is None or _shared_client.is_closed:
        _shared_client = make_safe_async_client(
            timeout=httpx.Timeout(connect=10.0, read=60.0, write=10.0, pool=10.0),
            limits=httpx.Limits(max_connections=20, max_keepalive_connections=10, keepalive_expiry=120),
        )
    return _shared_client


async def close_shared_client() -> None:
    global _shared_client
    if _shared_client is not None and not _shared_client.is_closed:
        await _shared_client.aclose()
    _shared_client = None


def _extra_payload(vendor: str, *, kind: str) -> Dict[str, Any]:
    if vendor == VENDOR_NVIDIA_NIM:
        return {"input_type": kind, "truncate": "END"}
    return {}


class _EmbeddingCapability:
    async def embed_text(self, config: Dict[str, Any], text: str) -> List[float]:
        return await OpenAIEmbeddingsPlugin.embed_text(config, text)

    async def embed_batch(self, config: Dict[str, Any], texts: List[str]) -> List[List[float]]:
        return await OpenAIEmbeddingsPlugin.embed_batch(config, texts)


class OpenAIEmbeddingsPlugin(BasePlugin):
    """OpenAI-compatible embeddings provider."""

    @classmethod
    def get_capability(cls, name: str) -> Any:
        if name == CAP_EMBEDDING:
            return _EmbeddingCapability()
        return None

    @classmethod
    def get_manifest(cls) -> PluginManifest:
        return PluginManifest(
            plugin_id="openai_embeddings_provider",
            name="OpenAI-Compatible Embeddings",
            plugin_category="provider",
            capability="embedding",
            icon="layers",
            description="Generate vector embeddings via any OpenAI-compatible /v1/embeddings endpoint (OpenAI, Ollama, NVIDIA NIM, vLLM).",
            instance_schema={
                "type": "object",
                "required": ["base_url", "model"],
                "properties": {
                    "api_key": {
                        "type": "string",
                        "title": "API Key",
                        "ui:widget": "password",
                        "default": "",
                    },
                    "base_url": {
                        "type": "string",
                        "title": "Base URL",
                        "default": "https://api.openai.com/v1",
                    },
                    "model": {
                        "type": "string",
                        "title": "Embedding Model",
                        "default": "text-embedding-3-small",
                    },
                    "vendor": {
                        "type": "string",
                        "title": "Vendor Flavour",
                        "enum": [VENDOR_OPENAI, VENDOR_NVIDIA_NIM],
                        "enumNames": ["OpenAI / Ollama / vLLM (standard)", "NVIDIA NIM (asymmetric input_type)"],
                        "default": VENDOR_OPENAI,
                    },
                    "retry_attempts": {
                        "type": "integer",
                        "title": "Retry Attempts",
                        "default": 1,
                        "minimum": 0,
                        "maximum": 5,
                    },
                },
            },
            provided_nodes=[],
            capability_node_blueprint=NodeManifest(
                node_type_id="universal_embedding",
                name="Text Embedder",
                node_class="dependent",
                placement="middle",
                roles=["provider_capability"],
                ui_category="AI Models",
                icon="layers",
                color="teal",
                description="Converts text to a vector embedding using a primary (and optional failover) embedding provider.",
                config_schema={
                    "type": "object",
                    "required": ["provider_instance_id"],
                    "properties": {
                        "provider_instance_id": {
                            "type": "string",
                            "title": "Primary Embedding Provider",
                            "ui:widget": "capability_instance_selector",
                            "target_capability": "embedding",
                        },
                        "failover_provider_id": {
                            "type": "string",
                            "title": "Failover Embedding Provider (optional)",
                            "ui:widget": "capability_instance_selector",
                            "target_capability": "embedding",
                        },
                    },
                },
                io_inputs=[
                    IOPortDecl(id="text_input", label="Text", io_type="text", stream_modes=["batch"], required=True),
                ],
                io_outputs=[
                    IOPortDecl(id="json_output", label="Embedding", io_type="text", stream_modes=["batch"], required=True),
                ],
            ),
        )

    @classmethod
    async def on_app_shutdown(cls) -> None:
        await close_shared_client()

    @classmethod
    async def fetch_provider_models(cls, base_url: str, api_key: str) -> Optional[Dict[str, Any]]:
        return await fetch_models_from_upstream(base_url, api_key)

    @classmethod
    async def test_provider_connection(cls, config: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        base_url = str(config.get("base_url") or "https://api.openai.com/v1").rstrip("/")
        api_key = decrypt_secret(str(config.get("api_key") or ""))
        model = str(config.get("model") or "")
        try:
            validate_outbound_url(base_url)
        except ValueError as exc:
            return {"ok": False, "latency_ms": 0.0, "message": f"URL blocked by security policy: {exc}"}
        headers: Dict[str, str] = {}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        t0 = time.perf_counter()
        timeout_secs = 20.0
        try:
            async with make_safe_async_client(timeout=timeout_secs) as client:
                resp = await client.post(
                    f"{base_url}/embeddings",
                    headers={**headers, "Content-Type": "application/json"},
                    json={"model": model, "input": "ping"},
                )
                resp.raise_for_status()
                ms = round((time.perf_counter() - t0) * 1000.0, 1)
                return {
                    "ok": True,
                    "latency_ms": ms,
                    "status_code": resp.status_code,
                    "message": f"Connected to {model} ({ms} ms)",
                }
        except httpx.TimeoutException:
            ms = round((time.perf_counter() - t0) * 1000.0, 1)
            return {
                "ok": False,
                "latency_ms": ms,
                "message": f"Timed out after {int(timeout_secs)}s — model may still be loading into GPU memory. Try again.",
            }
        except httpx.HTTPStatusError as exc:
            ms = round((time.perf_counter() - t0) * 1000.0, 1)
            detail = ""
            try:
                detail = format_http_error_detail(exc.response.json())
            except Exception:
                pass
            return {"ok": False, "latency_ms": ms, "message": f"HTTP {exc.response.status_code}{detail}"}
        except Exception as exc:
            ms = round((time.perf_counter() - t0) * 1000.0, 1)
            return {"ok": False, "latency_ms": ms, "message": str(exc).strip() or type(exc).__name__}

    @classmethod
    def validate_node_config(
        cls,
        node_type_id: str,
        config: Dict[str, Any],
        context: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        if node_type_id == "universal_embedding" and not str((config or {}).get("provider_instance_id") or "").strip():
            return [{
                "code": "MISSING_PROVIDER",
                "severity": "error",
                "message": "Text Embedder requires a Primary Embedding Provider.",
            }]
        return []

    async def execute_node(
        self,
        node_type_id: str,
        config: dict,
        input_port_id: str | None,
        input_data: Any,
    ) -> Any:
        if node_type_id != "universal_embedding":
            return input_data
        message = (
            input_data
            if isinstance(input_data, PipelineMessage)
            else PipelineMessage(session_id="", source_node_id="universal_embedding", format=PayloadFormat.TEXT, data=str(input_data))
        )
        text = extract_text_data(message)
        candidates = [config]
        if isinstance(config.get("_failover_provider_config"), dict):
            candidates.append(config["_failover_provider_config"])
        last_err = ""
        for cfg in candidates:
            try:
                vec = await self.embed_text(cfg, text)
                return PipelineMessage(
                    session_id=message.session_id,
                    source_node_id=config.get("node_id", "universal_embedding"),
                    format=PayloadFormat.JSON,
                    stream_type=StreamType.NONE,
                    data={"embedding": vec, "text": text},
                    context={**(message.context or {}), "trace_summary": f"dim={len(vec)}"},
                )
            except Exception as exc:
                last_err = str(exc)
        return PipelineMessage(
            session_id=message.session_id,
            source_node_id=config.get("node_id", "universal_embedding"),
            format=PayloadFormat.TEXT,
            data=f"Error connecting to embeddings provider: {last_err}",
            context={**(message.context or {}), "pipeline_error": True},
        )

    @staticmethod
    async def embed_text(config: dict, text: str) -> List[float]:
        base_url = str(config.get("base_url") or "https://api.openai.com/v1").rstrip("/")
        validate_outbound_url(base_url)
        api_key = decrypt_secret(str(config.get("api_key") or ""))
        model = str(config.get("model") or "text-embedding-3-small")
        vendor = str(config.get("vendor") or VENDOR_OPENAI)
        retries = max(0, int(config.get("retry_attempts", 1) or 0))
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        payload = {"model": model, "input": text, **_extra_payload(vendor, kind="query")}
        client = await _get_client()
        for attempt in range(retries + 1):
            try:
                resp = await client.post(f"{base_url}/embeddings", headers=headers, json=payload)
                resp.raise_for_status()
                return resp.json()["data"][0]["embedding"]
            except Exception:
                if attempt < retries:
                    await asyncio.sleep(1.0 * (2 ** attempt))
                    continue
                raise

    @staticmethod
    async def embed_batch(config: dict, texts: List[str]) -> List[List[float]]:
        base_url = str(config.get("base_url") or "https://api.openai.com/v1").rstrip("/")
        validate_outbound_url(base_url)
        api_key = decrypt_secret(str(config.get("api_key") or ""))
        model = str(config.get("model") or "text-embedding-3-small")
        vendor = str(config.get("vendor") or VENDOR_OPENAI)
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        extras = _extra_payload(vendor, kind="passage")
        batch_size = 16 if vendor == VENDOR_NVIDIA_NIM else 64
        client = await _get_client()
        all_vecs: List[List[float]] = []
        for i in range(0, len(texts), batch_size):
            batch = texts[i : i + batch_size]
            resp = await client.post(
                f"{base_url}/embeddings",
                headers=headers,
                json={"model": model, "input": batch, **extras},
            )
            resp.raise_for_status()
            data = sorted(resp.json()["data"], key=lambda x: x["index"])
            all_vecs.extend(item["embedding"] for item in data)
        return all_vecs
