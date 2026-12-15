"""Provider CRUD schemas."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field


class FetchModelsRequest(BaseModel):
    base_url: str
    api_key: str = ""


class FetchModelsResponse(BaseModel):
    ok: bool
    models: List[str] = Field(default_factory=list)
    message: str = ""


class ProviderCreate(BaseModel):
    name: str
    plugin_type: str
    plugin_subtype: str
    config: Dict[str, Any] = Field(default_factory=dict)


class ProviderUpdate(BaseModel):
    name: Optional[str] = None
    plugin_type: Optional[str] = None
    plugin_subtype: Optional[str] = None
    config: Optional[Dict[str, Any]] = None


class ProviderDuplicate(BaseModel):
    name: Optional[str] = None
    plugin_type: Optional[str] = None
    plugin_subtype: Optional[str] = None
    config: Optional[Dict[str, Any]] = None


class ProviderRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    plugin_type: str
    plugin_subtype: str
    config: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime
