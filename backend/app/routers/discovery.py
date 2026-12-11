"""Plugin Discovery & LLM Context Catalog Router."""
from __future__ import annotations

from fastapi import APIRouter

from app.core.llm_context import LlmContextCatalogResponse, build_llm_context_catalog
from app.core.registry import PluginRegistry
from app.schemas.plugin import ManifestsResponse

router = APIRouter(prefix="/api/plugins", tags=["plugins"])


@router.get("/manifests", response_model=ManifestsResponse)
async def get_plugin_manifests():
    return PluginRegistry.get_manifests_response()


@router.get("/llm-context-catalog", response_model=LlmContextCatalogResponse)
async def get_llm_context_catalog():
    return build_llm_context_catalog(list(PluginRegistry._manifests.values()))
