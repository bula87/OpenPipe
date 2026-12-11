"""Model slug router — maps OpenAI model IDs to enabled pipelines."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.pipeline import Pipeline


@dataclass
class ExposedModelRoute:
    model_slug: str
    description: str
    pipeline: Pipeline
    ingress_node_id: str
    ingress_config: Dict[str, Any]


def extract_exposed_slugs(dag_json: Dict[str, Any] | None) -> List[str]:
    if not isinstance(dag_json, dict):
        return []
    slugs: List[str] = []
    for node in dag_json.get("nodes") or []:
        data = node.get("data") or {}
        if data.get("plugin_type") == "openai_api_ingress":
            slug = str(data.get("model_slug") or "").strip()
            if slug:
                slugs.append(slug)
    return slugs


async def list_exposed_models(db: AsyncSession) -> List[ExposedModelRoute]:
    result = await db.execute(select(Pipeline).where(Pipeline.is_enabled.is_(True)))
    pipelines = result.scalars().all()
    routes: List[ExposedModelRoute] = []
    seen: set[str] = set()
    for pipeline in pipelines:
        dag = pipeline.dag_json or {}
        for node in dag.get("nodes") or []:
            data = node.get("data") or {}
            if data.get("plugin_type") != "openai_api_ingress":
                continue
            slug = str(data.get("model_slug") or "").strip()
            if not slug or slug in seen:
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
