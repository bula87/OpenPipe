"""Shared helper for auxiliary LLM-calling utility nodes (with Primary + Failover)."""
from __future__ import annotations

import logging
from typing import Dict, List, Optional

from sqlalchemy import select

from app.core.protocol import PayloadFormat, PipelineMessage, StreamType, is_pipeline_error_text
from app.core.registry import PluginRegistry
from app.core.trace import get_current_trace
from app.database import AsyncSessionLocal
from app.models.provider import Provider

logger = logging.getLogger(__name__)


async def load_provider_row(provider_id: Optional[str]) -> Optional[Provider]:
    pid = (provider_id or "").strip()
    if not pid:
        return None
    async with AsyncSessionLocal() as db:
        result = await db.execute(select(Provider).where(Provider.id == pid))
        return result.scalars().first()


async def call_llm_batch(
    *,
    primary_provider_id: Optional[str],
    failover_provider_id: Optional[str] = None,
    system_prompt: str,
    user_text: str,
    history: Optional[List[Dict[str, str]]] = None,
    temperature: float = 0.0,
    max_tokens: int = 512,
    response_format_mode: str = "text",
    session_id: str = "aux",
) -> Optional[str]:
    """Run a single non-streaming LLM call against primary (and optional failover) provider."""
    candidates = [pid.strip() for pid in (primary_provider_id or "", failover_provider_id or "") if pid and pid.strip()]
    if not candidates:
        return None

    last_error = ""
    for idx, pid in enumerate(candidates):
        provider = await load_provider_row(pid)
        if provider is None:
            last_error = f"Provider {pid} not found"
            continue

        plugin_cls = PluginRegistry.get_provider_plugin(provider.plugin_type, provider.plugin_subtype)
        if plugin_cls is None:
            last_error = f"No provider plugin registered for capability '{provider.plugin_type}'"
            continue
        node_type = PluginRegistry.get_plugin_node_type(plugin_cls)
        if not node_type:
            last_error = f"Provider plugin {plugin_cls.__name__} declares no node type"
            continue

        cfg = dict(provider.config or {})
        cfg.update(
            {
                "provider_instance_id": provider.id,
                "provider_name": provider.name,
                "system_prompt": system_prompt,
                "streaming": False,
                "temperature": temperature,
                "max_tokens": max_tokens,
                "response_format_mode": response_format_mode,
                "turn_context_framing": "single_system",
            }
        )
        # Keep failover crisp by capping retries on primary when failover exists
        if idx == 0 and len(candidates) > 1:
            cfg["retry_attempts"] = min(int(cfg.get("retry_attempts", 1) or 1), 1)

        msg = PipelineMessage(
            session_id=session_id,
            source_node_id="aux_llm",
            format=PayloadFormat.TEXT,
            stream_type=StreamType.NONE,
            data=user_text,
            context={
                "llm_context": {
                    "memory": {"working_history": history or []},
                }
            },
        )
        try:
            result = await plugin_cls().execute_node(node_type, cfg, "text_input", msg)
            if isinstance(result, PipelineMessage):
                ctx = result.context or {}
                text = str(result.data or "").strip()
                if ctx.get("pipeline_error") or is_pipeline_error_text(text):
                    last_error = text or "LLM error"
                    if idx == 0 and len(candidates) > 1:
                        trace = get_current_trace()
                        if trace:
                            trace.note_failover(provider.name, candidates[1], last_error)
                        logger.warning("Auxiliary LLM primary %s failed (%s); trying failover", provider.name, last_error)
                        continue
                    return None
                return text
        except Exception as exc:
            last_error = str(exc)
            if idx == 0 and len(candidates) > 1:
                trace = get_current_trace()
                if trace:
                    trace.note_failover(provider.name, candidates[1], last_error)
                logger.warning("Auxiliary LLM primary %s raised (%s); trying failover", provider.name, last_error)
                continue
            return None

    logger.warning("Auxiliary LLM call failed across all candidates: %s", last_error)
    return None
