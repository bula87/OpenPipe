"""Query Rewriter Utility Plugin — rewrites ambiguous follow-ups into standalone RAG search queries."""
from __future__ import annotations

from typing import Any

from app.core.contracts import CAP_KNOWLEDGE_STORE
from app.core.llm_context import merge_llm_context, read_llm_context
from app.core.protocol import PipelineMessage, extract_text_data
from app.core.registry import PluginRegistry
from app.database import AsyncSessionLocal
from app.engine.llm_helper import call_llm_batch
from app.plugins.base import BasePlugin
from app.schemas.plugin import IOPortDecl, LlmContextContribution, NodeManifest, PluginManifest

_DEFAULT_REWRITER_PROMPT = """\
You are a search query rewriter for a RAG retrieval system.
Given recent conversation history and the user's latest message, rewrite the latest message
into a single concise, standalone search query that resolves pronouns ("it", "that tense", "the rule")
so a vector database can find the right documents.
Output ONLY the rewritten search query — no quotes, no explanation.
"""


class QueryRewriterPlugin(BasePlugin):
    @classmethod
    def get_manifest(cls) -> PluginManifest:
        return PluginManifest(
            plugin_id="query_rewriter_utility",
            name="Query Rewriter",
            plugin_category="utility",
            icon="search",
            description="Rewrites conversational follow-ups into standalone RAG/LTM search queries without altering the user's original message.",
            provided_nodes=[
                NodeManifest(
                    node_type_id="query_rewriter",
                    name="Query Rewriter",
                    description=(
                        "Place before Search Knowledge Base / Recall Long-Term Memory. Uses recent working_history "
                        "to produce context['retrieval_query'] while keeping the original user message intact."
                    ),
                    node_class="dependent",
                    placement="middle",
                    ui_stage="preparing",
                    ui_category="Memory & RAG",
                    icon="search",
                    color="amber",
                    config_schema={
                        "type": "object",
                        "required": ["rewriter_provider_id"],
                        "properties": {
                            "rewriter_provider_id": {
                                "type": "string",
                                "title": "Rewriter LLM Provider",
                                "ui:widget": "capability_instance_selector",
                                "target_capability": "llm",
                            },
                            "failover_provider_id": {
                                "type": "string",
                                "title": "Failover LLM Provider (optional)",
                                "ui:widget": "capability_instance_selector",
                                "target_capability": "llm",
                            },
                            "max_history_turns": {
                                "type": "integer",
                                "title": "Recent Turns to Include",
                                "default": 4,
                                "minimum": 0,
                                "maximum": 12,
                            },
                            "system_prompt": {
                                "type": "string",
                                "title": "Rewriter Prompt",
                                "ui:widget": "textarea",
                                "ui:options": {"rows": 5},
                                "default": _DEFAULT_REWRITER_PROMPT,
                            },
                        },
                    },
                    io_inputs=[IOPortDecl(id="text_input", label="Input", io_type="text", stream_modes=["batch"], required=True)],
                    io_outputs=[IOPortDecl(id="text_output", label="Query-Tagged", io_type="text", stream_modes=["batch"], required=True)],
                    provides_llm_context_vars=[
                        LlmContextContribution(
                            namespace="routing",
                            tag="{{ routing.retrieval_query }}",
                            hint="Standalone search query produced by Query Rewriter.",
                        ),
                    ],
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
        if node_type_id == "query_rewriter" and not str((config or {}).get("rewriter_provider_id") or "").strip():
            return [{
                "code": "MISSING_AUX_PROVIDER",
                "severity": "warning",
                "message": "Select a Rewriter LLM Provider.",
            }]
        return []

    async def execute_node(
        self,
        node_type_id: str,
        config: dict,
        input_port_id: str | None,
        input_data: Any,
    ) -> Any:
        if node_type_id != "query_rewriter":
            return input_data
        msg = input_data if isinstance(input_data, PipelineMessage) else PipelineMessage(
            session_id="default", source_node_id="query_rewriter", data=str(input_data)
        )
        raw_text = extract_text_data(msg).strip()
        if not raw_text:
            return msg

        max_turns = max(0, int(config.get("max_history_turns", 4) or 4))
        history = ((read_llm_context(msg).get("memory") or {}).get("working_history") or [])[-(max_turns * 2) :]
        prompt = str(config.get("system_prompt") or _DEFAULT_REWRITER_PROMPT)

        # Fast-skip rewrite LLM call when there is no conversation history (turn 1) or no RAG/LTM chunks in DB
        skip_reason = ""
        if not history:
            skip_reason = "first turn"
        else:
            store = PluginRegistry.get_capability(CAP_KNOWLEDGE_STORE)
            if store is None:
                skip_reason = "no KB/LTM data"
            else:
                try:
                    async with AsyncSessionLocal() as db:
                        has_any_chunk = await store.has_any_chunks(db)
                    if not has_any_chunk:
                        skip_reason = "no KB/LTM data"
                except Exception:
                    pass

        if skip_reason:
            new_ctx = merge_llm_context(msg, routing={"retrieval_query": raw_text})
            new_ctx["retrieval_query"] = raw_text
            new_ctx["trace_summary"] = f"skipped rewrite ({skip_reason}); query='{raw_text[:70]}'"
            return PipelineMessage(
                session_id=msg.session_id,
                source_node_id=config.get("node_id", "query_rewriter"),
                format=msg.format,
                stream_type=msg.stream_type,
                data=msg.data,
                context=new_ctx,
            )

        rewritten = await call_llm_batch(
            primary_provider_id=config.get("rewriter_provider_id"),
            failover_provider_id=config.get("failover_provider_id"),
            system_prompt=prompt,
            user_text=raw_text,
            history=history,
            temperature=0.0,
            max_tokens=120,
            session_id=msg.session_id,
        )
        final_query = (rewritten or raw_text).strip().strip('"').strip("'")
        new_ctx = merge_llm_context(msg, routing={"retrieval_query": final_query})
        new_ctx["retrieval_query"] = final_query
        new_ctx["trace_summary"] = f"query='{final_query[:80]}'"
        return PipelineMessage(
            session_id=msg.session_id,
            source_node_id=config.get("node_id", "query_rewriter"),
            format=msg.format,
            stream_type=msg.stream_type,
            data=msg.data,
            context=new_ctx,
        )
