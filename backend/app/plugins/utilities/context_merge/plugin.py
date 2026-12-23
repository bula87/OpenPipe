"""Context Merge Utility Plugin — multi-edge fan-in join for parallel branches."""
from __future__ import annotations

from typing import Any, Dict, List

from app.core.llm_context import LLM_CONTEXT_KEY, merge_llm_context
from app.core.protocol import PayloadFormat, PipelineMessage, StreamType
from app.plugins.base import BasePlugin
from app.schemas.plugin import IOPortDecl, NodeManifest, PluginManifest

_STAMP_KEYS = (
    "mood",
    "mood_intensity",
    "intent",
    "retrieval_query",
    "turn_index",
    "working_memory_session_key",
    "working_memory_user_text",
    "session_state_user_text",
    "progression_user_text",
    "progression_stage",
    "progression_phase",
    "progression_step_mode",
)
_LLM_NAMESPACE_KEYS = (
    "persona",
    "system_variables",
    "state",
    "progression",
    "memory",
    "routing",
    "affective",
    "environmental",
    "caller",
    "custom",
)


def _meaningful(val: Any) -> bool:
    if val is None:
        return False
    if isinstance(val, str):
        return bool(val.strip())
    if isinstance(val, (list, tuple, set)):
        return len(val) > 0
    if isinstance(val, dict):
        return bool(val) and any(_meaningful(v) for v in val.values())
    return True


def merge_messages(messages: List[PipelineMessage]) -> PipelineMessage:
    base = messages[0]
    ctx: Dict[str, Any] = dict(base.context or {})

    for msg in messages[1:]:
        raw = (msg.context or {}).get(LLM_CONTEXT_KEY) or {}
        if isinstance(raw, dict):
            kwargs: Dict[str, Any] = {}
            for key in _LLM_NAMESPACE_KEYS:
                val = raw.get(key)
                if _meaningful(val):
                    if key == "memory" and isinstance(val, dict):
                        # Only merge populated memory sub-keys so one branch doesn't wipe another's RAG/WM
                        filtered_mem = {mk: mv for mk, mv in val.items() if _meaningful(mv)}
                        if filtered_mem:
                            kwargs[key] = filtered_mem
                    else:
                        kwargs[key] = val
            if kwargs:
                carrier = PipelineMessage(
                    session_id=base.session_id,
                    source_node_id="context_merge",
                    format=base.format,
                    stream_type=StreamType.NONE,
                    data=base.data,
                    context=ctx,
                )
                ctx = merge_llm_context(carrier, **kwargs)

        other = msg.context or {}
        for key in _STAMP_KEYS:
            if key in other and other[key] is not None and other[key] != "":
                ctx[key] = other[key]
        for key, val in other.items():
            if key in (LLM_CONTEXT_KEY, *_STAMP_KEYS):
                continue
            if key not in ctx or ctx[key] in (None, "", {}, []):
                ctx[key] = val

    ctx["trace_summary"] = f"merged {len(messages)} branch(es)"
    return PipelineMessage(
        session_id=base.session_id,
        source_node_id="context_merge",
        format=base.format or PayloadFormat.TEXT,
        stream_type=base.stream_type or StreamType.NONE,
        data=base.data,
        context=ctx,
    )


class ContextMergePlugin(BasePlugin):
    JOIN_NODE_TYPE_IDS = frozenset({"context_merge"})

    @classmethod
    def merge_messages(cls, messages: List[Any]) -> Any:
        msgs = [m for m in messages if isinstance(m, PipelineMessage)]
        return merge_messages(msgs) if msgs else (messages[0] if messages else None)

    @classmethod
    def get_manifest(cls) -> PluginManifest:
        return PluginManifest(
            plugin_id="context_merge_utility",
            name="Context Merge",
            plugin_category="utility",
            icon="git-merge",
            description="Fan-in join: waits for all incoming parallel edges, deep-merges llm_context, and emits one message.",
            provided_nodes=[
                NodeManifest(
                    node_type_id="context_merge",
                    name="Context Merge",
                    description="Connect any number of parallel upstream branches (RAG, Working Memory, Session State, Persona, Intent) into this join node before the LLM.",
                    node_class="native",
                    placement="middle",
                    roles=["join"],
                    ui_category="Routing & Flow",
                    icon="git-merge",
                    color="amber",
                    config_schema={"type": "object", "properties": {}},
                    io_inputs=[IOPortDecl(id="text_input", label="Branches", io_type="text", stream_modes=["batch", "stream"], required=True)],
                    io_outputs=[IOPortDecl(id="text_output", label="Merged", io_type="text", stream_modes=["batch", "stream"], required=True)],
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
        if node_type_id != "context_merge":
            return input_data
        if isinstance(input_data, list):
            msgs = [m for m in input_data if isinstance(m, PipelineMessage)]
            return merge_messages(msgs) if msgs else input_data
        return input_data
