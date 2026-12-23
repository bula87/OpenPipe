"""RAG & Long-Term Memory Utility Plugin.

Provides four pipeline nodes:
- `rag_retrieval`    (Search Knowledge Base)
- `ltm_retrieval`    (Recall Long-Term Memory)
- `ltm_extractor`    (Store Long-Term Memory — terminal sink, customizable prompt)
- `context_injector` (Format retrieved chunks into payload text)
"""
from __future__ import annotations

import logging
import re
from typing import Any, List, Optional

from sqlalchemy import select

from app.core.contracts import CAP_EMBEDDING, CAP_KNOWLEDGE_STORE
from app.core.llm_context import merge_llm_context, read_llm_context
from app.core.protocol import PipelineMessage, extract_text_data, is_pipeline_error_text
from app.core.registry import PluginRegistry
from app.database import AsyncSessionLocal
from app.engine.llm_helper import call_llm_batch
from app.models.provider import Provider
from app.plugins.base import BasePlugin
from app.schemas.plugin import IOPortDecl, LlmContextContribution, NodeManifest, PluginManifest

from .models import KnowledgeBase, RagChunk, RagDocument
from .router import search_knowledge_base

logger = logging.getLogger(__name__)

_DEFAULT_LTM_EXTRACTION_PROMPT = (
    "You are a concise fact-extraction engine. Extract ONLY durable facts, preferences, "
    "goals, or recurring patterns about the user from the turn below as short markdown bullets. "
    "Do not invent facts. If there are no durable facts worth storing, reply with exactly: NONE"
)

_DEFAULT_INJECTOR_TEMPLATE = (
    "Use the following retrieved context when relevant:\n\n"
    "{context}\n\n"
    "User message: {question}"
)

_TRIVIAL_RE = re.compile(r"^\s*(hi|hello|hey|ok|okay|thanks|thank you|bye|hola|gracias|vale)[!?.…,\s]*$", re.I)


def _memory_scope_schema(default: str) -> dict:
    return {
        "type": "string",
        "title": "Memory Scope",
        "enum": ["pipeline_global", "session_isolated"],
        "enumNames": [
            "Pipeline Global (shared curated KB)",
            "Session Isolated (private per user/session bucket)",
        ],
        "default": default,
    }


class _KnowledgeStoreCapability:
    async def has_any_chunks(self, db: Any) -> bool:
        row = (await db.execute(select(RagChunk.id).limit(1))).scalar_one_or_none()
        return row is not None


class RagPlugin(BasePlugin):
    @classmethod
    def get_capability(cls, name: str) -> Any:
        if name == CAP_KNOWLEDGE_STORE:
            return _KnowledgeStoreCapability()
        return None

    @classmethod
    def get_manifest(cls) -> PluginManifest:
        return PluginManifest(
            plugin_id="rag_utility",
            name="RAG & Long-Term Memory",
            plugin_category="utility",
            icon="book-open",
            description="Semantic & hybrid retrieval over Knowledge Bases plus durable per-session Long-Term Memory.",
            provided_nodes=[
                NodeManifest(
                    node_type_id="rag_retrieval",
                    name="Search Knowledge Base",
                    description=(
                        "Searches a curated Knowledge Base (uses rewritten query from Query Rewriter if present, "
                        "otherwise the user message) and attaches top chunks to memory.knowledge_chunks."
                    ),
                    node_class="native",
                    placement="middle",
                    ui_stage="preparing",
                    ui_category="Memory & RAG",
                    icon="book",
                    color="amber",
                    config_schema={
                        "type": "object",
                        "required": ["knowledge_base_id"],
                        "properties": {
                            "knowledge_base_id": {
                                "type": "string",
                                "title": "Knowledge Base",
                                "ui:widget": "rag_kb_selector",
                                "description": "Select the Knowledge Base to search (required for pipeline-global RAG).",
                            },
                            "top_k": {"type": "integer", "title": "Top K Results", "default": 5, "minimum": 1, "maximum": 20},
                            "min_score": {"type": "number", "title": "Minimum Similarity Score", "default": 0.15, "minimum": 0.0, "maximum": 1.0},
                            "min_query_words": {"type": "integer", "title": "Skip If Shorter Than (words)", "default": 2, "minimum": 0, "maximum": 15},
                            "memory_scope": _memory_scope_schema("pipeline_global"),
                        },
                    },
                    io_inputs=[IOPortDecl(id="text_input", label="Query", io_type="text", stream_modes=["batch"], required=True)],
                    io_outputs=[IOPortDecl(id="text_output", label="Enriched", io_type="text", stream_modes=["batch"], required=True)],
                    provides_llm_context_vars=[
                        LlmContextContribution(
                            namespace="memory",
                            tag="{% for chunk in memory.knowledge_chunks %}[{{ loop.index }}] {{ chunk.content }}\n{% endfor %}",
                            hint="Iterate retrieved Knowledge Base chunks (.content, .score, .source).",
                        ),
                    ],
                ),
                NodeManifest(
                    node_type_id="ltm_retrieval",
                    name="Recall Long-Term Memory",
                    description="Retrieves durable facts learned about this user/session and stamps memory.semantic_facts.",
                    node_class="native",
                    placement="middle",
                    ui_stage="preparing",
                    ui_category="Memory & RAG",
                    icon="brain",
                    color="violet",
                    config_schema={
                        "type": "object",
                        "properties": {
                            "memory_scope": _memory_scope_schema("session_isolated"),
                            "embedding_provider_id": {
                                "type": "string",
                                "title": "Embedding Provider (optional)",
                                "ui:widget": "capability_instance_selector",
                                "target_capability": "embedding",
                                "description": "Optional: leave blank for keyword search fallback, or select an embedding provider for hybrid vector + keyword recall.",
                            },
                            "top_k": {"type": "integer", "title": "Top K Facts", "default": 5, "minimum": 1, "maximum": 20},
                            "min_score": {"type": "number", "title": "Minimum Similarity Score", "default": 0.15, "minimum": 0.0, "maximum": 1.0},
                        },
                    },
                    io_inputs=[IOPortDecl(id="text_input", label="Query", io_type="text", stream_modes=["batch"], required=True)],
                    io_outputs=[IOPortDecl(id="text_output", label="Enriched", io_type="text", stream_modes=["batch"], required=True)],
                    provides_llm_context_vars=[
                        LlmContextContribution(
                            namespace="memory",
                            tag="{{ memory.semantic_facts }}",
                            hint="Recalled durable long-term facts about this user/session.",
                        ),
                    ],
                ),
                NodeManifest(
                    node_type_id="ltm_extractor",
                    name="Store Long-Term Memory",
                    description=(
                        "Terminal sink placed after the LLM. Extracts durable facts (customizable prompt — "
                        "e.g. vocabulary learned, mistakes, preferences) and stores them for Recall Long-Term Memory."
                    ),
                    node_class="dependent",
                    placement="middle",
                    ui_category="Memory & RAG",
                    icon="database",
                    color="violet",
                    config_schema={
                        "type": "object",
                        "required": ["extractor_provider_id"],
                        "properties": {
                            "extractor_provider_id": {
                                "type": "string",
                                "title": "Extractor LLM Provider",
                                "ui:widget": "capability_instance_selector",
                                "target_capability": "llm",
                            },
                            "failover_provider_id": {
                                "type": "string",
                                "title": "Failover LLM Provider (optional)",
                                "ui:widget": "capability_instance_selector",
                                "target_capability": "llm",
                            },
                            "embedding_provider_id": {
                                "type": "string",
                                "title": "Embedding Provider (optional)",
                                "ui:widget": "capability_instance_selector",
                                "target_capability": "embedding",
                                "description": "Optional: leave blank for keyword search fallback, or select an embedding provider for hybrid vector + keyword recall.",
                            },
                            "memory_scope": _memory_scope_schema("session_isolated"),
                            "extraction_prompt": {
                                "type": "string",
                                "title": "Fact Extraction Prompt",
                                "ui:widget": "textarea",
                                "ui:options": {"rows": 6},
                                "default": _DEFAULT_LTM_EXTRACTION_PROMPT,
                            },
                        },
                    },
                    io_inputs=[IOPortDecl(id="text_input", label="Conversation Turn", io_type="text", stream_modes=["batch"], required=True)],
                    io_outputs=[],
                ),
                NodeManifest(
                    node_type_id="context_injector",
                    name="Context Injector",
                    description="Formats memory.knowledge_chunks into the payload text using a template.",
                    node_class="native",
                    placement="middle",
                    ui_category="Memory & RAG",
                    icon="file-text",
                    color="amber",
                    config_schema={
                        "type": "object",
                        "properties": {
                            "template": {
                                "type": "string",
                                "title": "Injection Template ({context} and {question})",
                                "ui:widget": "textarea",
                                "ui:options": {"rows": 5},
                                "default": _DEFAULT_INJECTOR_TEMPLATE,
                            },
                        },
                    },
                    io_inputs=[IOPortDecl(id="text_input", label="Message", io_type="text", stream_modes=["batch"], required=True)],
                    io_outputs=[IOPortDecl(id="text_output", label="Injected", io_type="text", stream_modes=["batch"], required=True)],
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
        if node_type_id == "rag_retrieval":
            scope = str((config or {}).get("memory_scope") or "pipeline_global")
            if scope == "pipeline_global" and not str((config or {}).get("knowledge_base_id") or "").strip():
                return [{
                    "code": "MISSING_KNOWLEDGE_BASE",
                    "severity": "warning",
                    "message": "Select a Knowledge Base on 'Search Knowledge Base'.",
                }]
        return []

    async def execute_node(
        self,
        node_type_id: str,
        config: dict,
        input_port_id: str | None,
        input_data: Any,
    ) -> Any:
        if node_type_id in ("rag_retrieval", "ltm_retrieval"):
            return await self._execute_retrieval(node_type_id, config, input_data)
        if node_type_id == "ltm_extractor":
            return await self._execute_ltm_extractor(config, input_data)
        if node_type_id == "context_injector":
            return self._execute_context_injector(config, input_data)
        return input_data

    async def _resolve_kb_id(self, node_type_id: str, config: dict, ctx: dict, *, create_if_missing: bool) -> Optional[str]:
        scope = str(config.get("memory_scope") or ("session_isolated" if node_type_id != "rag_retrieval" else "pipeline_global"))
        if scope == "pipeline_global":
            explicit = str(config.get("knowledge_base_id") or "").strip()
            if explicit:
                return explicit
            kb_name = f"__pipeline__{ctx.get('pipeline_id') or config.get('pipeline_id') or 'default'}"
        else:
            sid = str(ctx.get("session_id") or config.get("session_id") or "default")
            pid = str(ctx.get("pipeline_id") or config.get("pipeline_id") or "default")
            kb_name = f"__ltm__{pid}__{sid}"

        async with AsyncSessionLocal() as db:
            existing = (await db.execute(select(KnowledgeBase).where(KnowledgeBase.name == kb_name))).scalar_one_or_none()
            if existing:
                return existing.id
            if not create_if_missing:
                return None
            new_kb = KnowledgeBase(
                name=kb_name,
                description=f"Auto-provisioned memory bucket ({scope})",
                embedding_provider_id=(config.get("embedding_provider_id") or None),
            )
            db.add(new_kb)
            await db.commit()
            await db.refresh(new_kb)
            return new_kb.id

    async def _execute_retrieval(self, node_type_id: str, config: dict, input_data: Any) -> PipelineMessage:
        msg = input_data if isinstance(input_data, PipelineMessage) else PipelineMessage(
            session_id="default", source_node_id=node_type_id, data=str(input_data)
        )
        ctx = dict(msg.context or {})
        raw_query = str(ctx.get("retrieval_query") or extract_text_data(msg)).strip()
        min_words = int(config.get("min_query_words", 2 if node_type_id == "rag_retrieval" else 1) or 0)
        if not raw_query or _TRIVIAL_RE.fullmatch(raw_query) or len(raw_query.split()) < min_words:
            ctx["trace_summary"] = "skipped (short/trivial query)"
            return PipelineMessage(session_id=msg.session_id, source_node_id=node_type_id, data=msg.data, context=ctx)

        kb_id = await self._resolve_kb_id(node_type_id, config, ctx, create_if_missing=False)
        if not kb_id:
            ctx["trace_summary"] = "no KB configured/populated yet"
            return PipelineMessage(session_id=msg.session_id, source_node_id=node_type_id, data=msg.data, context=ctx)

        top_k = int(config.get("top_k", 5) or 5)
        min_score = float(config.get("min_score", 0.15) or 0.15)
        async with AsyncSessionLocal() as db:
            hits = await search_knowledge_base(
                db,
                kb_id=kb_id,
                query=raw_query,
                top_k=top_k,
                min_score=min_score,
                embedding_provider_override=config.get("embedding_provider_id"),
            )

        if node_type_id == "ltm_retrieval":
            facts_str = "\n".join(f"- {h['content']}" for h in hits) if hits else None
            new_ctx = merge_llm_context(msg, memory={"semantic_facts": facts_str})
        else:
            new_ctx = merge_llm_context(msg, memory={"knowledge_chunks": hits})

        new_ctx["trace_summary"] = f"{len(hits)} hit(s) for '{raw_query[:60]}'"
        new_ctx["trace_details"] = {"query": raw_query, "hits": [{"score": h["score"], "source": h["source"], "preview": h["content"][:160]} for h in hits]}
        return PipelineMessage(session_id=msg.session_id, source_node_id=node_type_id, data=msg.data, context=new_ctx)

    async def _execute_ltm_extractor(self, config: dict, input_data: Any) -> dict:
        msg = input_data if isinstance(input_data, PipelineMessage) else PipelineMessage(
            session_id="default", source_node_id="ltm_extractor", data=str(input_data)
        )
        ctx = dict(msg.context or {})
        user_text = str(ctx.get("working_memory_user_text") or "").strip()
        assistant_text = extract_text_data(msg).strip()
        if not user_text and not assistant_text:
            return {}
        if is_pipeline_error_text(assistant_text):
            return {}

        turn_blob = f"USER: {user_text}\nASSISTANT: {assistant_text}" if user_text else assistant_text
        prompt = str(config.get("extraction_prompt") or _DEFAULT_LTM_EXTRACTION_PROMPT).strip()
        extracted = await call_llm_batch(
            primary_provider_id=config.get("extractor_provider_id"),
            failover_provider_id=config.get("failover_provider_id"),
            system_prompt=prompt,
            user_text=turn_blob,
            temperature=0.0,
            max_tokens=300,
            session_id=msg.session_id,
        )
        if not extracted or extracted.strip().lower() in ("none", "n/a", "no facts", "-"):
            return {}

        kb_id = await self._resolve_kb_id("ltm_extractor", config, ctx, create_if_missing=True)
        if not kb_id:
            return {}

        vec: Optional[List[float]] = None
        emb_pid = str(config.get("embedding_provider_id") or "").strip()
        async with AsyncSessionLocal() as db:
            if emb_pid:
                prov = (await db.execute(select(Provider).where(Provider.id == emb_pid))).scalar_one_or_none()
                if prov and prov.config:
                    embed_cap = PluginRegistry.get_capability(CAP_EMBEDDING)
                    if embed_cap is not None:
                        try:
                            vec = await embed_cap.embed_text(prov.config, extracted)
                        except Exception as exc:
                            logger.warning("LTM embedding failed (%s); storing keyword-only", exc)

            doc = (
                await db.execute(
                    select(RagDocument).where(RagDocument.knowledge_base_id == kb_id, RagDocument.filename == "ltm_log.md")
                )
            ).scalar_one_or_none()
            if doc is None:
                doc = RagDocument(knowledge_base_id=kb_id, filename="ltm_log.md", status="ready", chunk_count=0)
                db.add(doc)
                await db.flush()

            doc.chunk_count = int(doc.chunk_count or 0) + 1
            db.add(
                RagChunk(
                    document_id=doc.id,
                    knowledge_base_id=kb_id,
                    chunk_index=doc.chunk_count,
                    content=extracted.strip(),
                    embedding=vec,
                    chunk_metadata={"source": "long_term_memory", "session_id": msg.session_id},
                )
            )
            await db.commit()
        return {}

    def _execute_context_injector(self, config: dict, input_data: Any) -> PipelineMessage:
        msg = input_data if isinstance(input_data, PipelineMessage) else PipelineMessage(
            session_id="default", source_node_id="context_injector", data=str(input_data)
        )
        chunks = (read_llm_context(msg).get("memory") or {}).get("knowledge_chunks") or []
        if not chunks:
            return msg
        tpl = str(config.get("template") or _DEFAULT_INJECTOR_TEMPLATE)
        ctx_str = "\n\n".join(f"[{i+1}] {c.get('content', '')}" for i, c in enumerate(chunks))
        question = extract_text_data(msg)
        rendered = tpl.replace("{context}", ctx_str).replace("{question}", question)
        return PipelineMessage(session_id=msg.session_id, source_node_id="context_injector", data=rendered, context=dict(msg.context or {}))
