"""LLM Context Engine — structured namespace exposed to Jinja2 prompt templates."""
from __future__ import annotations

import logging
from copy import deepcopy
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from app.core.protocol import PipelineMessage

logger = logging.getLogger(__name__)

LLM_CONTEXT_KEY: str = "llm_context"


def _empty_namespace() -> Dict[str, Any]:
    return {
        "persona": {},
        "user_settings": {},
        "system_variables": {},
        "state": {},
        "progression": {},
        "memory": {
            "semantic_facts": None,
            "knowledge_chunks": [],
            "working_summary": None,
            "working_history": [],
        },
        "routing": {},
        "affective": {},
        "environmental": {},
        "caller": {},
        "custom": {},
    }


def read_llm_context(message: PipelineMessage | Dict[str, Any]) -> Dict[str, Any]:
    if isinstance(message, PipelineMessage):
        ctx = message.context or {}
    else:
        ctx = message or {}
    raw = ctx.get(LLM_CONTEXT_KEY) or {}
    merged = _empty_namespace()
    if isinstance(raw, dict):
        _deep_merge(merged, raw)
    return deepcopy(merged)


def merge_llm_context(message: PipelineMessage, /, **fragments: Any) -> Dict[str, Any]:
    base = dict(message.context or {})
    existing = base.get(LLM_CONTEXT_KEY)
    merged_namespace: Dict[str, Any] = deepcopy(existing) if isinstance(existing, dict) else {}

    for group_key, fragment in fragments.items():
        if fragment is None:
            continue
        if isinstance(fragment, dict):
            current = merged_namespace.get(group_key)
            if isinstance(current, dict):
                _deep_merge(current, fragment)
            else:
                merged_namespace[group_key] = deepcopy(fragment)
        else:
            merged_namespace[group_key] = deepcopy(fragment)

    base[LLM_CONTEXT_KEY] = merged_namespace
    return base


def _deep_merge(dst: Dict[str, Any], src: Dict[str, Any]) -> None:
    for key, value in src.items():
        if isinstance(value, dict) and isinstance(dst.get(key), dict):
            _deep_merge(dst[key], value)
        else:
            dst[key] = deepcopy(value)


class LlmContextGroup(BaseModel):
    namespace: str
    label: str
    icon: str = ""
    description: str = ""
    intrinsic: List[Dict[str, str]] = Field(default_factory=list)
    always_visible: bool = False


LLM_CONTEXT_GROUPS: List[LlmContextGroup] = [
    LlmContextGroup(
        namespace="persona",
        label="Role / Persona",
        icon="P",
        description="Authored by the Role / Persona node.",
    ),
    LlmContextGroup(
        namespace="user_settings",
        label="User Settings",
        icon="U",
        description="Per-session user preferences (e.g. native_language, ignore_accents) from User Settings & Onboarding.",
    ),
    LlmContextGroup(
        namespace="system_variables",
        label="System Variables",
        icon="V",
        description="Pipeline constants from Custom Variables or Prompt Transform nodes.",
    ),
    LlmContextGroup(
        namespace="state",
        label="Session State",
        icon="S",
        description="Structured JSON state per user/session from the Session State node.",
    ),
    LlmContextGroup(
        namespace="progression",
        label="Progression & Exams",
        icon="G",
        description="Current stage/level, milestone progress, stage behavior rules, and exam directives.",
    ),
    LlmContextGroup(
        namespace="memory",
        label="Memory & RAG",
        icon="M",
        description="Working Memory, Long-Term Memory, and Knowledge Base RAG hits.",
    ),
    LlmContextGroup(
        namespace="routing",
        label="Routing & Query",
        icon="R",
        description="Classified intent and rewritten search query.",
    ),
    LlmContextGroup(
        namespace="affective",
        label="Emotion & Tone",
        icon="A",
        description="User mood/sentiment from Emotion Analyzer.",
    ),
    LlmContextGroup(
        namespace="environmental",
        label="Local Data & Clock",
        icon="E",
        description="Date, time, timezone, location, and weather.",
    ),
    LlmContextGroup(
        namespace="caller",
        label="OpenAI Caller",
        icon="C",
        description="Metadata sent by the OpenAI API client.",
        intrinsic=[
            {"tag": "{{ caller.system_prompt }}", "hint": "System message sent by the calling tool (if any)."},
            {"tag": "{{ caller.user }}", "hint": "OpenAI 'user' field or session identifier."},
            {"tag": "{{ caller.model }}", "hint": "Requested OpenAI model slug."},
        ],
        always_visible=True,
    ),
    LlmContextGroup(
        namespace="custom",
        label="Custom / External API",
        icon="X",
        description="Outputs written by External API Caller or custom nodes.",
    ),
    LlmContextGroup(
        namespace="payload",
        label="Payload",
        icon="#",
        description="Current user input arriving at the LLM node.",
        intrinsic=[
            {"tag": "{{ data }}", "hint": "Current user turn text."},
        ],
        always_visible=True,
    ),
]


class CatalogChip(BaseModel):
    tag: str
    hint: str = ""
    contributor_plugin_id: Optional[str] = None
    contributor_node_type_id: Optional[str] = None


class CatalogGroupResponse(BaseModel):
    namespace: str
    label: str
    icon: str = ""
    description: str = ""
    chips: List[CatalogChip] = Field(default_factory=list)


class LlmContextCatalogResponse(BaseModel):
    groups: List[CatalogGroupResponse] = Field(default_factory=list)


def build_llm_context_catalog(plugin_manifests: List[Any]) -> LlmContextCatalogResponse:
    accumulator: Dict[str, CatalogGroupResponse] = {
        g.namespace: CatalogGroupResponse(
            namespace=g.namespace,
            label=g.label,
            icon=g.icon,
            description=g.description,
            chips=[CatalogChip(tag=c["tag"], hint=c.get("hint", "")) for c in g.intrinsic],
        )
        for g in LLM_CONTEXT_GROUPS
    }
    always_visible = {g.namespace for g in LLM_CONTEXT_GROUPS if g.always_visible}

    def _ingest_node(plugin_id: str, node: Any) -> None:
        contributions = getattr(node, "provides_llm_context_vars", None) or []
        node_type_id = getattr(node, "node_type_id", None)
        for contribution in contributions:
            ns = getattr(contribution, "namespace", None)
            tag = getattr(contribution, "tag", None)
            hint = getattr(contribution, "hint", "") or ""
            if not ns or not tag:
                continue
            group = accumulator.get(ns)
            if group is None:
                continue
            if not any(c.tag == tag for c in group.chips):
                group.chips.append(
                    CatalogChip(
                        tag=tag,
                        hint=hint,
                        contributor_plugin_id=plugin_id,
                        contributor_node_type_id=node_type_id,
                    )
                )

    for manifest in plugin_manifests:
        pid = getattr(manifest, "plugin_id", None) or "?"
        for node in getattr(manifest, "provided_nodes", []) or []:
            _ingest_node(pid, node)
        bp = getattr(manifest, "capability_node_blueprint", None)
        if bp is not None:
            _ingest_node(pid, bp)

    final_groups = [
        group
        for group in accumulator.values()
        if group.chips or group.namespace in always_visible
    ]
    return LlmContextCatalogResponse(groups=final_groups)
