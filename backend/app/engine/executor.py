"""Port-aware DAG Pipeline Execution Engine.

Features:
- Port-level cycle detection `(node_id, input_port_id)` so dual-port nodes
  (Working Memory, Session State) can sit both before and after an LLM.
- Selective per-port output routing (`dict[port_id, PipelineMessage]`) and
  broadcast routing (bare `PipelineMessage`).
- Per-consumer stream-aware tee: streaming consumers (e.g. OpenAI API Output)
  receive live token generators while parallel batch sinks (Working Memory
  updater, Session State updater, LTM Extractor) drain concurrently.
- Multi-edge fan-in join (`context_merge`) keyed by edge ID.
- Primary + Failover provider config injection for `universal_llm` and
  `universal_embedding`.
- Full RunTrace instrumentation for Playground & Runs inspection.
"""
from __future__ import annotations

import asyncio
import copy
import inspect
import logging
import random
import time
from typing import Any, Dict, List, Optional, Set, Tuple

from sqlalchemy import delete, select

from app.core.protocol import (
    PayloadFormat,
    PipelineMessage,
    StreamType,
    extract_text_data,
    payload_format_to_default_sub_format,
    payload_format_to_io_type,
)
from app.core.registry import PluginRegistry
from app.core.settings import settings
from app.core.trace import RunTrace, trace_scope
from app.database import AsyncSessionLocal
from app.models.pipeline_run import PipelineRun
from app.models.provider import Provider

logger = logging.getLogger(__name__)


class _Sentinel:
    pass


_SENTINEL = _Sentinel()
_TERMINATE_BRANCH_CONTEXT_KEY = "__terminate_branch__"

_STAGE_BY_NODE_TYPE: Dict[str, str] = {
    "universal_stt": "transcribing",
    "working_memory": "preparing",
    "rag_retrieval": "preparing",
    "ltm_retrieval": "preparing",
    "session_state": "preparing",
    "progression_tracker": "preparing",
    "user_settings": "preparing",
    "intent_extractor": "preparing",
    "query_rewriter": "preparing",
    "universal_llm": "thinking",
    # Note: universal_tts emits "synthesizing" itself only when TTS actually runs
    # (after LLM streaming finishes, and never when TTS is skipped in manual mode).
}
_POST_LLM_PORTS = {"updater_input", "update_input"}


def _port_supports_stream(target_port: dict | None) -> bool:
    if not target_port:
        return False
    modes = target_port.get("stream_modes") or []
    return any(m in ("stream", "generator") for m in modes)


def _infer_format(data: Any) -> PayloadFormat:
    if isinstance(data, str):
        return PayloadFormat.TEXT
    if isinstance(data, (dict, list)):
        return PayloadFormat.JSON
    return PayloadFormat.ANY


def _infer_stream_type(data: Any) -> StreamType:
    if inspect.isasyncgen(data):
        return StreamType.GENERATOR
    return StreamType.NONE


class PipelineEngine:
    def __init__(
        self,
        dag_json: Dict[str, Any],
        *,
        pipeline_id: Optional[str] = None,
        pipeline_name: str = "",
        model_slug: str = "",
        trace: Optional[RunTrace] = None,
    ):
        self.dag = dag_json or {"nodes": [], "edges": []}
        self.nodes: Dict[str, dict] = {n["id"]: n for n in self.dag.get("nodes", [])}
        self.edges: List[dict] = list(self.dag.get("edges", []))
        self.pipeline_id = pipeline_id or ""
        self.pipeline_name = pipeline_name
        self.model_slug = model_slug
        self.trace = trace
        self._join_buffers: Dict[str, Dict[str, PipelineMessage]] = {}
        self._join_locks: Dict[str, asyncio.Lock] = {}

    async def execute(self, start_node_id: str, initial_message: PipelineMessage) -> None:
        self._join_buffers = {}
        self._join_locks = {}

        if self.pipeline_id and isinstance(initial_message, PipelineMessage):
            initial_message.context.setdefault("pipeline_id", self.pipeline_id)

        step_counter = [0]
        status = "ok"
        error_text: Optional[str] = None
        with trace_scope(self.trace):
            try:
                await self._execute_node(
                    node_id=start_node_id,
                    input_port_id=None,
                    message=initial_message,
                    visited=set(),
                    step_counter=step_counter,
                )
            except Exception as exc:
                status = "error"
                error_text = str(exc)
                logger.exception("Pipeline %s execution crashed: %s", self.pipeline_id, exc)
                raise
            finally:
                if self.trace is not None:
                    self.trace.finish(status=status, error=error_text)
                    await self._persist_run_summary(self.trace)

    async def _persist_run_summary(self, trace: RunTrace) -> None:
        try:
            usage = trace.usage or {}
            async with AsyncSessionLocal() as db:
                row = PipelineRun(
                    id=trace.run_id,
                    pipeline_id=trace.pipeline_id,
                    pipeline_name=trace.pipeline_name,
                    model_slug=trace.model_slug,
                    session_id=trace.session_id,
                    status=trace.status,
                    total_ms=trace.total_ms,
                    prompt_tokens=int(usage.get("prompt_tokens") or 0),
                    completion_tokens=int(usage.get("completion_tokens") or 0),
                    total_tokens=int(usage.get("total_tokens") or 0),
                    failover_used=trace.failover_used,
                    error=trace.error,
                    trace_json=trace.to_dict(),
                )
                db.add(row)
                await db.commit()
            if random.random() < 0.02:
                await self._prune_old_runs()
        except Exception as exc:
            logger.debug("Failed to persist PipelineRun %s: %s", trace.run_id, exc)

    @staticmethod
    async def _prune_old_runs() -> None:
        """Retention: keep only the newest `max_stored_runs` persisted traces (bounds disk growth / PII retention)."""
        try:
            keep = max(100, int(settings.max_stored_runs))
            async with AsyncSessionLocal() as db:
                cutoff = (
                    await db.execute(
                        select(PipelineRun.created_at).order_by(PipelineRun.created_at.desc()).offset(keep).limit(1)
                    )
                ).scalar_one_or_none()
                if cutoff is not None:
                    await db.execute(delete(PipelineRun).where(PipelineRun.created_at <= cutoff))
                    await db.commit()
        except Exception as exc:
            logger.debug("Run pruning failed: %s", exc)

    def _node_label(self, node_id: str) -> str:
        nd = (self.nodes.get(node_id) or {}).get("data") or {}
        return str(nd.get("label") or nd.get("node_name") or nd.get("plugin_type") or node_id)

    @staticmethod
    def _join_edge_key(edge: dict | None, *, fallback_port: str | None = None) -> str:
        if edge:
            eid = edge.get("id")
            if eid:
                return str(eid)
            return f"{edge.get('source')}:{edge.get('sourceHandle')}->{edge.get('target')}:{edge.get('targetHandle')}"
        return f"anon:{fallback_port or '__default__'}"

    @staticmethod
    def _is_join_node(node_type: str | None) -> bool:
        if not node_type:
            return False
        if node_type == "context_merge":
            return True
        plugin_cls = PluginRegistry.get_plugin_for_node(node_type)
        join_ids = getattr(plugin_cls, "JOIN_NODE_TYPE_IDS", None) if plugin_cls else None
        return bool(join_ids and node_type in join_ids)

    async def _dispatch_to_target(
        self,
        *,
        node_id: str,
        input_port_id: str | None,
        message: PipelineMessage,
        visited: Set[Tuple[str, str | None]],
        step_counter: List[int],
        edge: dict | None = None,
    ) -> None:
        node_data = self.nodes.get(node_id, {})
        node_type = (node_data.get("data") or {}).get("plugin_type")
        incoming = [e for e in self.edges if e.get("target") == node_id]

        if self._is_join_node(node_type) and len(incoming) >= 2:
            from app.plugins.utilities.context_merge.plugin import merge_messages

            edge_key = self._join_edge_key(edge, fallback_port=input_port_id)
            expected_keys = [self._join_edge_key(e) for e in incoming]
            expected_set = set(expected_keys)

            lock = self._join_locks.setdefault(node_id, asyncio.Lock())
            async with lock:
                bucket = self._join_buffers.setdefault(node_id, {})
                bucket[edge_key] = message
                if not expected_set.issubset(bucket.keys()):
                    return
                msgs = [bucket[k] for k in expected_keys if k in bucket]
                self._join_buffers.pop(node_id, None)
                message = merge_messages(msgs)
                input_port_id = None

        await self._execute_node(
            node_id=node_id,
            input_port_id=input_port_id,
            message=message,
            visited=visited,
            step_counter=step_counter,
        )

    async def _load_provider_config(self, provider_id: Optional[str]) -> Tuple[Optional[Provider], Dict[str, Any]]:
        pid = (provider_id or "").strip()
        if not pid:
            return None, {}
        async with AsyncSessionLocal() as db:
            row = (await db.execute(select(Provider).where(Provider.id == pid))).scalars().first()
        if row is None:
            return None, {}
        cfg = dict(row.config or {})
        cfg["provider_instance_id"] = row.id
        cfg["provider_name"] = row.name
        return row, cfg

    async def _execute_node(
        self,
        *,
        node_id: str,
        input_port_id: str | None,
        message: PipelineMessage,
        visited: Set[Tuple[str, str | None]],
        step_counter: List[int],
    ) -> None:
        visit_key = (node_id, input_port_id)
        if visit_key in visited:
            logger.error("Cycle detected at %s via port %r — stopping branch", node_id, input_port_id)
            return

        visited = visited | {visit_key}
        step_counter[0] += 1

        node_obj = self.nodes.get(node_id)
        if not node_obj:
            return
        node_payload = dict(node_obj.get("data") or {})
        node_type = node_payload.get("plugin_type")
        if not node_type:
            return

        provider_record: Optional[Provider] = None
        base_provider_cfg: Dict[str, Any] = {}
        failover_provider_cfg: Optional[Dict[str, Any]] = None
        plugin_cls = None

        provider_instance_id = node_payload.get("provider_instance_id")
        if provider_instance_id and node_type in (
            "universal_llm",
            "universal_embedding",
            "universal_stt",
            "universal_tts",
        ):
            provider_record, base_provider_cfg = await self._load_provider_config(str(provider_instance_id))
            if provider_record is not None:
                plugin_cls = PluginRegistry.get_plugin_by_subtype(
                    provider_record.plugin_type, provider_record.plugin_subtype
                )
            failover_id = node_payload.get("failover_provider_id")
            if failover_id:
                _, fo_cfg = await self._load_provider_config(str(failover_id))
                if fo_cfg:
                    failover_provider_cfg = fo_cfg

        if plugin_cls is None:
            plugin_cls = PluginRegistry.get_plugin_for_node(node_type)
        if plugin_cls is None:
            logger.error("Node type %r not found in PluginRegistry", node_type)
            return

        merged_config: Dict[str, Any] = dict(base_provider_cfg)
        for k, v in node_payload.items():
            if v in (None, "") and k in merged_config:
                continue
            merged_config[k] = v
        if failover_provider_cfg is not None:
            merged_config["_failover_provider_config"] = failover_provider_cfg
        merged_config["session_id"] = message.session_id
        merged_config["node_id"] = node_id
        merged_config["pipeline_id"] = self.pipeline_id

        plugin_instance = plugin_cls()

        # Emit real-time stage progress to Studio Web UI (no-op for external OpenAI API clients)
        req_id = str((message.context or {}).get("request_id") or "")
        stage_name = _STAGE_BY_NODE_TYPE.get(node_type)
        if req_id and stage_name and input_port_id not in _POST_LLM_PORTS:
            from app.plugins.endpoints.openai_api.plugin import OpenAIApiPlugin

            bridge = OpenAIApiPlugin.get_bridge(req_id)
            if bridge is not None:
                await bridge.push_stage(stage_name)

        t0 = time.perf_counter()
        port_results: Dict[Optional[str], PipelineMessage]
        step_status = "ok"
        step_summary = ""
        step_details: Dict[str, Any] = {}

        try:
            raw_result = await plugin_instance.execute_node(
                node_type_id=node_type,
                config=merged_config,
                input_port_id=input_port_id,
                input_data=message,
            )

            if isinstance(raw_result, dict) and all(isinstance(k, str) for k in raw_result.keys()):
                port_results = {
                    pid: self._coerce_to_message(val, source_node_id=node_id, fallback_ctx=message)
                    for pid, val in raw_result.items()
                }
            else:
                port_results = {
                    None: self._coerce_to_message(raw_result, source_node_id=node_id, fallback_ctx=message)
                }

            for msg in port_results.values():
                msg.enrich_context_from_format()
                if msg.context.get("pipeline_error"):
                    step_status = "error"
                    step_summary = str(msg.data)[:200]
                if msg.context.get("trace_summary"):
                    step_summary = str(msg.context.pop("trace_summary"))
                if msg.context.get("trace_details"):
                    step_details = dict(msg.context.pop("trace_details"))
                if msg.context.get("llm_usage") and self.trace is not None:
                    self.trace.usage = dict(msg.context["llm_usage"])

            for msg in port_results.values():
                if msg.context.get(_TERMINATE_BRANCH_CONTEXT_KEY):
                    if self.trace is not None:
                        self.trace.add_step(
                            node_id=node_id,
                            node_type=node_type,
                            node_name=self._node_label(node_id),
                            input_port=input_port_id,
                            output_ports=[],
                            duration_ms=(time.perf_counter() - t0) * 1000.0,
                            status=step_status,
                            summary=step_summary or "Branch terminated",
                            details=step_details,
                        )
                    return

        except Exception as exc:
            logger.exception("Node %s (%s) crashed: %s", node_type, node_id, exc)
            step_status = "error"
            step_summary = str(exc)[:240]
            error_msg = PipelineMessage(
                session_id=message.session_id,
                source_node_id=node_id,
                format=PayloadFormat.TEXT,
                stream_type=StreamType.NONE,
                data=f"[Error in {node_type}]: {exc}",
                context={**(message.context or {}), "io_type": "text", "pipeline_error": True},
            )
            port_results = {None: error_msg}

        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        emitted_ports = [p for p in port_results.keys() if p is not None]
        if self.trace is not None:
            self.trace.add_step(
                node_id=node_id,
                node_type=node_type,
                node_name=self._node_label(node_id),
                input_port=input_port_id,
                output_ports=emitted_ports if emitted_ports else (["*"] if None in port_results else []),
                duration_ms=elapsed_ms,
                status=step_status,
                summary=step_summary,
                details=step_details,
            )

        outgoing_edges = [e for e in self.edges if e.get("source") == node_id]
        if not outgoing_edges:
            return

        edges_to_fire: List[Tuple[dict, str, PipelineMessage]] = []
        is_broadcast = None in port_results
        for edge in outgoing_edges:
            source_port = edge.get("sourceHandle")
            if is_broadcast:
                msg = port_results[None]
            else:
                msg = port_results.get(source_port)
                if msg is None:
                    continue
            target_id = edge.get("target")
            if target_id:
                edges_to_fire.append((edge, target_id, msg))

        if not edges_to_fire:
            return

        # Single outgoing edge: preserve streaming directly if target accepts streams
        if len(edges_to_fire) == 1:
            edge, target_id, edge_msg = edges_to_fire[0]
            target_handle = edge.get("targetHandle")
            target_port = self._get_target_input_port(target_id, edge)
            if edge_msg.stream_type == StreamType.GENERATOR and not _port_supports_stream(target_port):
                edge_msg = await self._buffer_stream_to_batch(edge_msg)
            await self._dispatch_to_target(
                node_id=target_id,
                input_port_id=target_handle,
                message=edge_msg,
                visited=visited,
                step_counter=step_counter,
                edge=edge,
            )
            return

        # Multiple outgoing edges: fan-out (with per-consumer stream-aware tee)
        consumers_by_msg_id: Dict[int, List[Tuple[dict, str, Optional[str], Optional[dict]]]] = {}
        msg_by_id: Dict[int, PipelineMessage] = {}
        for edge, target_id, edge_msg in edges_to_fire:
            target_handle = edge.get("targetHandle")
            target_port = self._get_target_input_port(target_id, edge)
            key = id(edge_msg)
            consumers_by_msg_id.setdefault(key, []).append((edge, target_id, target_handle, target_port))
            msg_by_id[key] = edge_msg

        tasks = []
        for msg_id, consumers in consumers_by_msg_id.items():
            edge_msg = msg_by_id[msg_id]
            if edge_msg.stream_type == StreamType.GENERATOR and len(consumers) > 1:
                tasks.append(self._dispatch_streaming_tee(edge_msg, consumers, visited, step_counter))
                continue
            if edge_msg.stream_type == StreamType.GENERATOR:
                edge, target_id, target_handle, target_port = consumers[0]
                if not _port_supports_stream(target_port):
                    edge_msg = await self._buffer_stream_to_batch(edge_msg)
                tasks.append(
                    self._dispatch_to_target(
                        node_id=target_id,
                        input_port_id=target_handle,
                        message=edge_msg,
                        visited=visited,
                        step_counter=step_counter,
                        edge=edge,
                    )
                )
                continue

            for edge, target_id, target_handle, _ in consumers:
                msg_copy = copy.deepcopy(edge_msg)
                tasks.append(
                    self._dispatch_to_target(
                        node_id=target_id,
                        input_port_id=target_handle,
                        message=msg_copy,
                        visited=visited,
                        step_counter=step_counter,
                        edge=edge,
                    )
                )

        if tasks:
            await asyncio.gather(*tasks)

    async def _dispatch_streaming_tee(
        self,
        source_msg: PipelineMessage,
        consumers: List[Tuple[dict, str, Optional[str], Optional[dict]]],
        visited: Set[Tuple[str, str | None]],
        step_counter: List[int],
    ) -> None:
        queues: List[asyncio.Queue] = [asyncio.Queue() for _ in consumers]

        async def _producer():
            try:
                async for item in source_msg.data:
                    for q in queues:
                        await q.put(item)
            except Exception as exc:
                logger.error("Streaming tee producer error: %s", exc)
            finally:
                for q in queues:
                    await q.put(_SENTINEL)

        producer_task = asyncio.create_task(_producer())

        async def _queue_gen(q: asyncio.Queue):
            while True:
                item = await q.get()
                if isinstance(item, _Sentinel):
                    return
                yield item

        async def _run_streaming(q: asyncio.Queue, target_id: str, target_handle: Optional[str], edge: dict):
            streaming_msg = PipelineMessage(
                session_id=source_msg.session_id,
                source_node_id=source_msg.source_node_id,
                format=source_msg.format,
                stream_type=StreamType.GENERATOR,
                data=_queue_gen(q),
                context=dict(source_msg.context or {}),
            )
            await self._dispatch_to_target(
                node_id=target_id,
                input_port_id=target_handle,
                message=streaming_msg,
                visited=visited,
                step_counter=step_counter,
                edge=edge,
            )

        async def _run_batch(q: asyncio.Queue, target_id: str, target_handle: Optional[str], edge: dict):
            text_parts: List[str] = []
            last_ctx = dict(source_msg.context or {})
            while True:
                item = await q.get()
                if isinstance(item, _Sentinel):
                    break
                if isinstance(item, PipelineMessage):
                    text_parts.append(extract_text_data(item))
                    if item.context:
                        last_ctx.update(item.context)
                elif isinstance(item, str):
                    text_parts.append(item)
            combined = "".join(text_parts)
            llm_text = last_ctx.get("llm_text")
            if isinstance(llm_text, str) and len(llm_text) >= len(combined):
                combined = llm_text
            batched = PipelineMessage(
                session_id=source_msg.session_id,
                source_node_id=source_msg.source_node_id,
                format=PayloadFormat.TEXT,
                stream_type=StreamType.NONE,
                data=combined,
                context=last_ctx,
            )
            await self._dispatch_to_target(
                node_id=target_id,
                input_port_id=target_handle,
                message=batched,
                visited=visited,
                step_counter=step_counter,
                edge=edge,
            )

        tee_tasks = []
        for idx, (edge, target_id, target_handle, target_port) in enumerate(consumers):
            if _port_supports_stream(target_port):
                tee_tasks.append(_run_streaming(queues[idx], target_id, target_handle, edge))
            else:
                tee_tasks.append(_run_batch(queues[idx], target_id, target_handle, edge))

        await asyncio.gather(producer_task, *tee_tasks)

    async def _buffer_stream_to_batch(self, msg: PipelineMessage) -> PipelineMessage:
        parts: List[str] = []
        last_ctx = dict(msg.context or {})
        async for chunk in msg.data:
            if isinstance(chunk, PipelineMessage):
                parts.append(extract_text_data(chunk))
                if chunk.context:
                    last_ctx.update(chunk.context)
            elif isinstance(chunk, str):
                parts.append(chunk)
        combined = "".join(parts)
        llm_text = last_ctx.get("llm_text")
        if isinstance(llm_text, str) and len(llm_text) >= len(combined):
            combined = llm_text
        return PipelineMessage(
            session_id=msg.session_id,
            source_node_id=msg.source_node_id,
            format=PayloadFormat.TEXT,
            stream_type=StreamType.NONE,
            data=combined,
            context=last_ctx,
        )

    def _get_target_input_port(self, target_id: str, edge: dict) -> Optional[dict]:
        target_node = self.nodes.get(target_id) or {}
        node_type = (target_node.get("data") or {}).get("plugin_type")
        if not node_type:
            return None
        manifest = PluginRegistry.get_node_manifest(node_type)
        if not manifest:
            return None
        handle = edge.get("targetHandle")
        for p in manifest.io_inputs:
            if handle and p.id == handle:
                return p.model_dump()
        return manifest.io_inputs[0].model_dump() if manifest.io_inputs else None

    @staticmethod
    def _coerce_to_message(value: Any, *, source_node_id: str, fallback_ctx: PipelineMessage) -> PipelineMessage:
        if isinstance(value, PipelineMessage):
            return value
        fmt = _infer_format(value)
        st = _infer_stream_type(value)
        return PipelineMessage(
            session_id=fallback_ctx.session_id,
            source_node_id=source_node_id,
            format=fmt,
            stream_type=st,
            data=value,
            context={
                **(fallback_ctx.context or {}),
                "io_type": payload_format_to_io_type(fmt),
                "sub_format": payload_format_to_default_sub_format(fmt),
            },
        )
