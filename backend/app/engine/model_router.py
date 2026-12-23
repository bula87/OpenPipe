"""Model slug router — maps OpenAI model IDs to enabled pipelines."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.registry import PluginRegistry
from app.models.pipeline import Pipeline


@dataclass
class ExposedModelRoute:
    model_slug: str
    description: str
    pipeline: Pipeline
    ingress_node_id: str
    ingress_config: Dict[str, Any]


def _ingress_nodes(dag_json: Any) -> List[Dict[str, Any]]:
    if not isinstance(dag_json, dict):
        return []
    return PluginRegistry.find_dag_nodes_by_role(dag_json, "gateway_ingress")


def _slugs_for_node(node: Dict[str, Any]) -> List[str]:
    data = node.get("data") or {}
    if not isinstance(data, dict):
        return []
    plugin_type = str(data.get("plugin_type") or "")
    pcls = PluginRegistry.get_plugin_for_node(plugin_type) if plugin_type else None
    if pcls is not None:
        try:
            slugs = pcls.get_exposed_model_slugs(data)
            return [str(s).strip() for s in (slugs or []) if str(s).strip()]
        except Exception:
            pass
    slug = str(data.get("model_slug") or "").strip()
    return [slug] if slug else []


def extract_exposed_slugs(dag_json: Dict[str, Any] | None) -> List[str]:
    if not isinstance(dag_json, dict):
        return []
    slugs: List[str] = []
    for node in _ingress_nodes(dag_json):
        for slug in _slugs_for_node(node):
            if slug not in slugs:
                slugs.append(slug)
    return slugs


async def list_exposed_models(db: AsyncSession) -> List[ExposedModelRoute]:
    result = await db.execute(select(Pipeline).where(Pipeline.is_enabled.is_(True)))
    pipelines = result.scalars().all()
    routes: List[ExposedModelRoute] = []
    seen: set[str] = set()
    for pipeline in pipelines:
        dag = pipeline.dag_json or {}
        for node in _ingress_nodes(dag):
            data = node.get("data") or {}
            for slug in _slugs_for_node(node):
                if slug in seen:
                    continue
                seen.add(slug)
                routes.append(
                    ExposedModelRoute(
                        model_slug=slug,
                        description=str(data.get("description") or pipeline.description or ""),
                        pipeline=pipeline,
                        ingress_node_id=str(node.get("id")),
                        ingress_config=dict(data),
                    )
                )
    routes.sort(key=lambda r: r.model_slug.lower())
    return routes


async def resolve_model_route(db: AsyncSession, model_slug: str) -> Optional[ExposedModelRoute]:
    target = (model_slug or "").strip()
    if not target:
        return None
    for route in await list_exposed_models(db):
        if route.model_slug == target:
            return route
    return None
