"""Working Memory Plugin — dual-port short-term buffer + background rolling summarizer."""
from __future__ import annotations

import asyncio
import logging
from collections import OrderedDict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import desc, select, update

from app.core.llm_context import merge_llm_context
from app.core.llm_prompt import coerce_complete_chat_pairs
from app.core.protocol import PipelineMessage, StreamType, extract_text_data, is_pipeline_error_text
from app.database import AsyncSessionLocal
from app.engine.llm_helper import call_llm_batch
from app.plugins.base import BasePlugin
from app.schemas.plugin import IOPortDecl, LlmContextContribution, NodeManifest, PluginManifest

from .models import WorkingMemoryMessage, WorkingMemorySummary

logger = logging.getLogger(__name__)

_DEFAULT_SUMMARISER_PROMPT = """\
You are a concise state-tracking summarizer.
Merge the 'Previous Summary' and 'New Turns' into an updated Markdown bullet ledger.
Rules:
1. Keep key facts, decisions, user preferences, numbers, names, and unresolved questions intact.
2. Update or replace older facts only when explicitly superseded by New Turns.
3. Do not invent facts or include conversational prefaces.
4. Output ONLY the updated Markdown bullet summary.
"""

_MAX_PENDING_PROMPTS = 1024
_active_sweeps: set[asyncio.Task] = set()
_pending_user_prompt: "OrderedDict[str, str]" = OrderedDict()


def _remember_prompt(bucket: str, text: str) -> None:
    _pending_user_prompt[bucket] = text
    _pending_user_prompt.move_to_end(bucket)
    while len(_pending_user_prompt) > _MAX_PENDING_PROMPTS:
        _pending_user_prompt.popitem(last=False)


def _escape_like_prefix(prefix: str) -> str:
    """Escape LIKE wildcards so a pipeline_id/prefix cannot match unrelated session keys."""
    return prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _resolve_bucket_key(message: PipelineMessage, config: dict) -> str:
    explicit = str(config.get("session_key") or "").strip()
    if explicit:
        return explicit
    ctx = message.context or {}
    stamped = str(ctx.get("working_memory_session_key") or "").strip()
    if stamped:
        return stamped
    scope = str(config.get("memory_scope") or "session_isolated")
    pid = str(ctx.get("pipeline_id") or config.get("pipeline_id") or "default")
    if scope == "pipeline_global":
        return f"pipeline:{pid}"
    sid = str(ctx.get("session_id") or message.session_id or "default")
    return f"pipeline:{pid}:session:{sid}"


class WorkingMemoryPlugin(BasePlugin):
    @classmethod
    def get_manifest(cls) -> PluginManifest:
        return PluginManifest(
            plugin_id="working_memory_utility",
            name="Working Memory",
            plugin_category="utility",
            icon="brain",
            description="Dual-port short-term conversation buffer with background rolling summarization.",
            provided_nodes=[
                NodeManifest(
                    node_type_id="working_memory",
                    name="Working Memory",
                    description=(
                        "Wire retrieval_input → retrieval_output before the LLM to inject recent pairs + running summary, "
                        "and wire the LLM reply into updater_input (parallel branch) to persist each turn."
                    ),
                    node_class="native",
                    placement="middle",
                    ui_stage="preparing",
                    ui_category="Memory & RAG",
                    icon="brain",
                    color="cyan",
                    config_schema={
                        "type": "object",
                        "properties": {
                            "memory_scope": {
                                "type": "string",
                                "title": "Memory Scope",
                                "enum": ["session_isolated", "pipeline_global"],
                                "enumNames": [
                                    "Session Isolated (per user/thread — recommended)",
                                    "Pipeline Global (shared across all callers)",
                                ],
                                "default": "session_isolated",
                            },
                            "session_key": {
                                "type": "string",
                                "title": "Explicit Session Key Override (optional)",
                                "default": "",
                            },
                            "guaranteed_pairs": {
                                "type": "integer",
                                "title": "Recent Verbatim Pairs",
                                "default": 6,
                                "minimum": 1,
                                "maximum": 30,
                                "description": "Number of recent user/assistant pairs always sent verbatim to the LLM.",
                            },
                            "summary_buffer_pairs": {
                                "type": "integer",
                                "title": "Summarize Every N Unsummarized Pairs",
                                "default": 4,
                                "minimum": 1,
                                "maximum": 30,
                            },
                            "summariser_provider_id": {
                                "type": "string",
                                "title": "Summarizer LLM Provider (optional)",
                                "ui:widget": "capability_instance_selector",
                                "target_capability": "llm",
                                "description": "Small/fast LLM used in the background to compress older turns into memory.working_summary.",
                            },
                            "summariser_failover_provider_id": {
                                "type": "string",
                                "title": "Summarizer Failover Provider (optional)",
                                "ui:widget": "capability_instance_selector",
                                "target_capability": "llm",
                            },
                            "summariser_prompt": {
                                "type": "string",
                                "title": "Summarizer Prompt",
                                "ui:widget": "textarea",
                                "ui:options": {"rows": 6},
                                "default": _DEFAULT_SUMMARISER_PROMPT,
                            },
                            "clear_memory": {
                                "type": "null",
                                "title": "Clear Working Memory",
                                "ui:widget": "action_button",
                                "ui:options": {
                                    "icon": "Trash2",
                                    "variant": "danger",
                                    "confirm": True,
                                    "request": {
                                        "method": "POST",
                                        "url": "/api/v1/working-memory/clear",
                                        "body_from_form": ["session_key"],
                                        "body_from_context": ["pipeline_id"],
                                    },
                                },
                            },
                        },
                    },
                    io_inputs=[
                        IOPortDecl(id="retrieval_input", label="Read (Pre-LLM)", io_type="text", stream_modes=["batch"], required=False),
                        IOPortDecl(id="updater_input", label="Write (Post-LLM)", io_type="text", stream_modes=["batch"], required=False),
                    ],
                    io_outputs=[
                        IOPortDecl(id="retrieval_output", label="With Memory", io_type="text", stream_modes=["batch"], required=False),
                    ],
                    provides_llm_context_vars=[
                        LlmContextContribution(
                            namespace="memory",
                            tag="{{ memory.working_summary }}",
                            hint="Rolling Markdown summary of earlier conversation turns.",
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
        if node_type_id != "working_memory":
            return input_data
        msg = input_data if isinstance(input_data, PipelineMessage) else PipelineMessage(
            session_id="default", source_node_id="working_memory", data=str(input_data)
        )
        if input_port_id == "updater_input":
            await self._execute_updater(config, msg)
            return {}
        return await self._execute_retrieval(config, msg)

    async def _execute_retrieval(self, config: dict, msg: PipelineMessage) -> dict:
        bucket = _resolve_bucket_key(msg, config)
        guaranteed_pairs = max(1, int(config.get("guaranteed_pairs", 6) or 6))
        user_text = extract_text_data(msg).strip()
        if user_text:
            _remember_prompt(bucket, user_text)

        summary_text = ""
        history: List[Dict[str, str]] = []
        async with AsyncSessionLocal() as db:
            sum_row = (
                await db.execute(select(WorkingMemorySummary).where(WorkingMemorySummary.session_key == bucket))
            ).scalar_one_or_none()
            if sum_row and sum_row.summary_text:
                summary_text = sum_row.summary_text

            # Fetch recent rows (unsummarized + guaranteed tail)
            rows = (
                await db.execute(
                    select(WorkingMemoryMessage)
                    .where(WorkingMemoryMessage.session_key == bucket)
                    .order_by(desc(WorkingMemoryMessage.created_at))
                    .limit(guaranteed_pairs * 2 + 16)
                )
            ).scalars().all()
            rows.reverse()
            pairs = coerce_complete_chat_pairs([(r.role, r.content) for r in rows])
            # Keep last guaranteed_pairs (or all unsummarized if fewer)
            history = pairs[-(guaranteed_pairs * 2) :]

        new_ctx = merge_llm_context(
            msg,
            memory={
                "working_summary": summary_text or None,
                "working_history": history,
            },
        )
        new_ctx["working_memory_session_key"] = bucket
        new_ctx["working_memory_user_text"] = user_text
        new_ctx["trace_summary"] = f"loaded {len(history)//2} pair(s), summary={len(summary_text)} chars"
        out = PipelineMessage(
            session_id=msg.session_id,
            source_node_id=config.get("node_id", "working_memory"),
            format=msg.format,
            stream_type=StreamType.NONE,
            data=msg.data,
            context=new_ctx,
        )
        return {"retrieval_output": out}

    async def _execute_updater(self, config: dict, msg: PipelineMessage) -> None:
        bucket = _resolve_bucket_key(msg, config)
        ctx = msg.context or {}
        assistant_text = extract_text_data(msg).strip()
        if not assistant_text or is_pipeline_error_text(assistant_text):
            return
        user_text = str(ctx.get("working_memory_user_text") or _pending_user_prompt.pop(bucket, "") or "").strip()
        if not user_text:
            return

        buffer_pairs = max(1, int(config.get("summary_buffer_pairs", 4) or 4))
        summariser_pid = str(config.get("summariser_provider_id") or "").strip()

        should_sweep = False
        async with AsyncSessionLocal() as db:
            db.add(WorkingMemoryMessage(session_key=bucket, role="user", content=user_text))
            db.add(WorkingMemoryMessage(session_key=bucket, role="assistant", content=assistant_text))
            await db.commit()

            if summariser_pid:
                unsummarised = (
                    await db.execute(
                        select(WorkingMemoryMessage).where(
                            WorkingMemoryMessage.session_key == bucket,
                            WorkingMemoryMessage.summarised_at.is_(None),
                        )
                    )
                ).scalars().all()
                if len(unsummarised) >= buffer_pairs * 2:
                    should_sweep = True

        if should_sweep:
            task = asyncio.create_task(self._run_summary_sweep(bucket, dict(config)))
            _active_sweeps.add(task)
            task.add_done_callback(lambda t: _active_sweeps.discard(t))

    async def _run_summary_sweep(self, bucket: str, config: dict) -> None:
        try:
            async with AsyncSessionLocal() as db:
                sum_row = (
                    await db.execute(select(WorkingMemorySummary).where(WorkingMemorySummary.session_key == bucket))
                ).scalar_one_or_none()
                if sum_row is None:
                    sum_row = WorkingMemorySummary(session_key=bucket, summary_text="", summary_status="running")
                    db.add(sum_row)
                    await db.flush()
                elif sum_row.summary_status == "running":
                    return
                else:
                    sum_row.summary_status = "running"
                prev_summary = sum_row.summary_text or ""
                unsummarised = (
                    await db.execute(
                        select(WorkingMemoryMessage)
                        .where(
                            WorkingMemoryMessage.session_key == bucket,
                            WorkingMemoryMessage.summarised_at.is_(None),
                        )
                        .order_by(WorkingMemoryMessage.created_at.asc())
                    )
                ).scalars().all()
                await db.commit()

            if not unsummarised:
                return

            turns_text = "\n".join(f"{m.role.upper()}: {m.content}" for m in unsummarised)
            user_payload = f"Previous Summary:\n{prev_summary or '(empty)'}\n\nNew Turns:\n{turns_text}"
            prompt = str(config.get("summariser_prompt") or _DEFAULT_SUMMARISER_PROMPT)
            updated = await call_llm_batch(
                primary_provider_id=config.get("summariser_provider_id"),
                failover_provider_id=config.get("summariser_failover_provider_id"),
                system_prompt=prompt,
                user_text=user_payload,
                temperature=0.0,
                max_tokens=800,
                session_id=bucket,
            )

            now = datetime.now(timezone.utc)
            ids = [m.id for m in unsummarised]
            async with AsyncSessionLocal() as db:
                sum_row = (
                    await db.execute(select(WorkingMemorySummary).where(WorkingMemorySummary.session_key == bucket))
                ).scalar_one_or_none()
                if sum_row:
                    if updated:
                        sum_row.summary_text = updated.strip()
                        sum_row.last_error = None
                        sum_row.last_summary_at = now
                        await db.execute(
                            update(WorkingMemoryMessage)
                            .where(WorkingMemoryMessage.id.in_(ids))
                            .values(summarised_at=now)
                        )
                    else:
                        sum_row.last_error = "Summarizer returned empty response"
                    sum_row.summary_status = "idle"
                    await db.commit()
        except Exception as exc:
            logger.warning("Working memory sweep failed for %s: %s", bucket, exc)

    @classmethod
    async def on_session_cleared(cls, db: Any, session_id: str, pipeline_id: Optional[str] = None) -> None:
        from sqlalchemy import delete

        if pipeline_id:
            wm_bucket = f"pipeline:{pipeline_id}:session:{session_id}"
            await db.execute(delete(WorkingMemoryMessage).where(WorkingMemoryMessage.session_key == wm_bucket))
            await db.execute(delete(WorkingMemorySummary).where(WorkingMemorySummary.session_key == wm_bucket))
