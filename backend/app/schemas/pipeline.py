"""Pipeline CRUD schemas."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field


class PipelineCreate(BaseModel):
    name: str
    description: str = ""
    dag_json: Dict[str, Any] = Field(default_factory=lambda: {"nodes": [], "edges": []})


class PipelineUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    dag_json: Optional[Dict[str, Any]] = None
    is_enabled: Optional[bool] = None
    debug_enabled: Optional[bool] = None


class PipelineDuplicate(BaseModel):
    name: Optional[str] = None


class PipelineFromTemplate(BaseModel):
    template_id: str
    name: Optional[str] = None
    model_slug: Optional[str] = None


class PipelineRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    description: str = ""
    dag_json: Dict[str, Any] = Field(default_factory=dict)
    is_enabled: bool = False
    debug_enabled: bool = False
    exposed_models: List[str] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime
