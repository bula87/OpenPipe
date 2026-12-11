"""API Key & Gateway Rate-Limit schemas."""
from __future__ import annotations

from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field


class ApiKeyCreate(BaseModel):
    name: str
    allowed_models: List[str] = Field(default_factory=list)
    rate_limit_per_min: Optional[int] = Field(default=None, ge=0, le=100_000)
    rate_limit_per_day: Optional[int] = Field(default=None, ge=0, le=10_000_000)


class ApiKeyUpdate(BaseModel):
    name: Optional[str] = None
    allowed_models: Optional[List[str]] = None
    rate_limit_per_min: Optional[int] = Field(default=None, ge=0, le=100_000)
    rate_limit_per_day: Optional[int] = Field(default=None, ge=0, le=10_000_000)
    is_active: Optional[bool] = None


class ApiKeyRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    key_prefix: str
    allowed_models: List[str] = Field(default_factory=list)
    rate_limit_per_min: Optional[int] = None
    rate_limit_per_day: Optional[int] = None
    is_active: bool
    last_used_at: Optional[datetime] = None
    created_at: datetime


class ApiKeyCreateResponse(ApiKeyRead):
    key_plaintext: str


class GatewaySettingsRead(BaseModel):
    allow_open_api_without_keys: bool
    active_key_count: int
    rate_limit_chat_per_min: int
    rate_limit_chat_per_day: int
    rate_limit_models_per_min: int


class GatewaySettingsUpdate(BaseModel):
    allow_open_api_without_keys: Optional[bool] = None
    rate_limit_chat_per_min: Optional[int] = Field(default=None, ge=0, le=100_000)
    rate_limit_chat_per_day: Optional[int] = Field(default=None, ge=0, le=10_000_000)
    rate_limit_models_per_min: Optional[int] = Field(default=None, ge=0, le=100_000)
