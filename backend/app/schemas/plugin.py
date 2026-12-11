"""Pydantic contracts for the Drop-In Plugin Architecture."""
from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field


class LlmContextContribution(BaseModel):
    namespace: str
    tag: str
    hint: str = ""


class IOPortDecl(BaseModel):
    id: str
    label: str = ""
    io_type: str = "text"
    stream_modes: List[str] = Field(default_factory=lambda: ["batch"])
    required: bool = False


class NodeManifest(BaseModel):
    node_type_id: str
    name: str
    description: str = ""
    node_class: Literal["native", "dependent"] = "native"
    placement: Literal["edge_ingress", "edge_egress", "middle"] = "middle"
    ui_category: str = "Utilities"
    icon: str = "cpu"
    color: str = "slate"
    config_schema: Dict[str, Any] = Field(default_factory=dict)
    io_inputs: List[IOPortDecl] = Field(default_factory=list)
    io_outputs: List[IOPortDecl] = Field(default_factory=list)
    provides_llm_context_vars: List[LlmContextContribution] = Field(default_factory=list)


class PluginManifest(BaseModel):
    plugin_id: str
    name: str
    description: str = ""
    plugin_category: Literal["endpoint", "provider", "utility"]
    icon: str = "cpu"
    instance_schema: Optional[Dict[str, Any]] = None
    provided_nodes: List[NodeManifest] = Field(default_factory=list)
    capability: Optional[str] = None
    capability_node_blueprint: Optional[NodeManifest] = None


class ManifestsResponse(BaseModel):
    plugins: List[PluginManifest]
    nodes: List[NodeManifest]
