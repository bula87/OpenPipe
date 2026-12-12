"""Pipelines CRUD, Templates, and Full DAG Validation Router."""
from __future__ import annotations

import copy
import uuid
from collections import deque
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.io_compatibility import check_compatibility
from app.core.io_types import CompatibilityLevel
from app.core.registry import PluginRegistry
from app.database import get_async_db
from app.engine.model_router import extract_exposed_slugs
from app.models.pipeline import Pipeline
from app.schemas.pipeline import (
    PipelineCreate,
    PipelineDuplicate,
    PipelineFromTemplate,
    PipelineRead,
    PipelineUpdate,
)
from app.services.templates import TEMPLATES, get_template

router = APIRouter(prefix="/api/v1/pipelines", tags=["pipelines"])


def _to_read(p: Pipeline) -> PipelineRead:
    return PipelineRead(
        id=p.id,
        name=p.name,
        description=p.description or "",
        dag_json=p.dag_json or {"nodes": [], "edges": []},
        is_enabled=p.is_enabled,
        debug_enabled=p.debug_enabled,
        exposed_models=extract_exposed_slugs(p.dag_json),
        created_at=p.created_at,
        updated_at=p.updated_at,
    )


def _sanitize_edges(dag_json: Dict[str, Any]) -> Dict[str, Any]:
    edges = dag_json.get("edges") or []
    seen = set()
    deduped = []
    for e in edges:
        key = (e.get("source", ""), e.get("sourceHandle", ""), e.get("target", ""), e.get("targetHandle", ""))
        if key not in seen:
            seen.add(key)
            deduped.append(e)
    return {**dag_json, "edges": deduped}


def _resolve_port(node_type: Optional[str], direction: str, handle: Optional[str]) -> Optional[dict]:
    if not node_type:
        return None
    manifest = PluginRegistry.get_node_manifest(node_type)
    if not manifest:
        return None
    ports = manifest.io_outputs if direction == "outputs" else manifest.io_inputs
    if not ports:
        return None
    for p in ports:
        if handle and p.id == handle:
            return p.model_dump()
    return ports[0].model_dump()


async def _validate_dag(
    dag_json: Dict[str, Any],
    db: Optional[AsyncSession] = None,
    exclude_pipeline_id: Optional[str] = None,
) -> Dict[str, Any]:
    raw_nodes = dag_json.get("nodes") or []
    raw_edges = dag_json.get("edges") or []
    nodes_by_id = {n["id"]: n for n in raw_nodes if isinstance(n, dict) and "id" in n}

    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    edge_results: List[Dict[str, Any]] = []

    ingress_nodes = [n for n in raw_nodes if (n.get("data") or {}).get("plugin_type") == "openai_api_ingress"]
    egress_nodes = [n for n in raw_nodes if (n.get("data") or {}).get("plugin_type") == "openai_api_egress"]

    if not ingress_nodes:
        errors.append({"code": "MISSING_INGRESS", "severity": "error", "node_id": None, "message": "Pipeline needs an 'OpenAI API Input' node."})
    if not egress_nodes:
        errors.append({"code": "MISSING_EGRESS", "severity": "error", "node_id": None, "message": "Pipeline needs an 'OpenAI API Output' node."})

    # Check model slugs & required provider fields
    existing_slugs: Dict[str, str] = {}
    if db is not None:
        all_enabled = (await db.execute(select(Pipeline).where(Pipeline.is_enabled.is_(True)))).scalars().all()
        for p in all_enabled:
            if exclude_pipeline_id and p.id == exclude_pipeline_id:
                continue
            for s in extract_exposed_slugs(p.dag_json):
                existing_slugs[s] = p.name

    for n in raw_nodes:
        nid = n["id"]
        nd = n.get("data") or {}
        ptype = nd.get("plugin_type", "")
        if ptype == "openai_api_ingress":
            slug = str(nd.get("model_slug") or "").strip()
            if not slug:
                errors.append({"code": "MISSING_MODEL_SLUG", "severity": "error", "node_id": nid, "message": "OpenAI API Input requires a Model Slug."})
            elif slug in existing_slugs:
                warnings.append({"code": "DUPLICATE_MODEL_SLUG", "severity": "warning", "node_id": nid, "message": f"Model slug '{slug}' is already exposed by enabled pipeline '{existing_slugs[slug]}'."})
        elif ptype == "universal_llm":
            if not str(nd.get("provider_instance_id") or "").strip():
                errors.append({"code": "MISSING_PROVIDER", "severity": "error", "node_id": nid, "message": "LLM Processor requires a Primary LLM Provider."})
        elif ptype == "universal_embedding":
            if not str(nd.get("provider_instance_id") or "").strip():
                errors.append({"code": "MISSING_PROVIDER", "severity": "error", "node_id": nid, "message": "Text Embedder requires a Primary Embedding Provider."})
        elif ptype in ("intent_extractor", "emotion_analyzer"):
            if not str(nd.get("classifier_provider_id") or "").strip():
                warnings.append({"code": "MISSING_AUX_PROVIDER", "severity": "warning", "node_id": nid, "message": f"Select a Classifier LLM Provider on '{ptype}'."})
        elif ptype == "query_rewriter":
            if not str(nd.get("rewriter_provider_id") or "").strip():
                warnings.append({"code": "MISSING_AUX_PROVIDER", "severity": "warning", "node_id": nid, "message": "Select a Rewriter LLM Provider."})
        elif ptype == "output_critic":
            if not str(nd.get("critic_provider_id") or "").strip():
                warnings.append({"code": "MISSING_AUX_PROVIDER", "severity": "warning", "node_id": nid, "message": "Select a Critic LLM Provider."})
        elif ptype == "progression_tracker":
            if not str(nd.get("evaluator_provider_id") or "").strip():
                warnings.append({"code": "MISSING_AUX_PROVIDER", "severity": "warning", "node_id": nid, "message": "Select an Evaluator & Exam LLM Provider on Progression Tracker."})
        elif ptype == "rag_retrieval":
            scope = str(nd.get("memory_scope") or "pipeline_global")
            if scope == "pipeline_global" and not str(nd.get("knowledge_base_id") or "").strip():
                warnings.append({"code": "MISSING_KNOWLEDGE_BASE", "severity": "warning", "node_id": nid, "message": "Select a Knowledge Base on 'Search Knowledge Base'."})
        elif ptype == "persona":
            if not str(nd.get("character_definition") or "").strip():
                warnings.append({"code": "EMPTY_PERSONA", "severity": "warning", "node_id": nid, "message": "Role / Persona has an empty Role / Character Definition."})
        elif ptype == "session_state":
            has_update_wire = any(
                e.get("target") == nid and e.get("targetHandle") == "update_input"
                for e in raw_edges
            )
            if has_update_wire and not str(nd.get("updater_provider_id") or "").strip():
                warnings.append({"code": "MISSING_AUX_PROVIDER", "severity": "warning", "node_id": nid, "message": "Session State has update_input wired — select a State Updater LLM Provider so state updates after each turn."})
        elif ptype == "text_inject":
            if not str(nd.get("message_text") or "").strip() and not str(nd.get("message_variants") or "").strip():
                warnings.append({"code": "EMPTY_TEXT_INJECT", "severity": "warning", "node_id": nid, "message": "Text Inject has both Message Text and Random Variants empty."})

    # Edge compatibility
    sev_map = {
        CompatibilityLevel.FULL: "compatible",
        CompatibilityLevel.SOFT: "soft",
        CompatibilityLevel.HARD: "hard",
    }
    adj: Dict[str, List[str]] = {}
    for e in raw_edges:
        src = e.get("source", "")
        tgt = e.get("target", "")
        adj.setdefault(src, []).append(tgt)
        sn = nodes_by_id.get(src, {})
        tn = nodes_by_id.get(tgt, {})
        sp = _resolve_port((sn.get("data") or {}).get("plugin_type"), "outputs", e.get("sourceHandle"))
        tp = _resolve_port((tn.get("data") or {}).get("plugin_type"), "inputs", e.get("targetHandle"))
        if sp and tp:
            level, msg = check_compatibility(sp, tp)
            sev = sev_map[level]
            edge_results.append({"edge_id": e.get("id", f"{src}->{tgt}"), "source": src, "target": tgt, "severity": sev, "message": msg or ""})
            if level == CompatibilityLevel.HARD:
                errors.append({"code": "INCOMPATIBLE_EDGE", "severity": "error", "node_id": tgt, "message": msg or "Incompatible edge"})
            elif level == CompatibilityLevel.SOFT:
                warnings.append({"code": "STREAM_ADAPTATION", "severity": "warning", "node_id": tgt, "message": msg or "Stream buffering"})
        else:
            edge_results.append({"edge_id": e.get("id", f"{src}->{tgt}"), "source": src, "target": tgt, "severity": "compatible", "message": ""})

    # Reachability ingress -> egress
    if ingress_nodes and egress_nodes:
        egress_ids = {n["id"] for n in egress_nodes}
        reached = False
        visited = set()
        q = deque(n["id"] for n in ingress_nodes)
        while q:
            cur = q.popleft()
            if cur in egress_ids:
                reached = True
                break
            if cur in visited:
                continue
            visited.add(cur)
            for nxt in adj.get(cur, []):
                q.append(nxt)
        if not reached:
            errors.append({"code": "NO_PATH_TO_EGRESS", "severity": "error", "node_id": None, "message": "No connected path from OpenAI API Input to OpenAI API Output."})

    return {
        "valid": len(errors) == 0,
        "edges": edge_results,
        "errors": errors,
        "warnings": warnings,
    }


@router.get("/templates")
async def list_templates():
    return [
        {"id": t["id"], "name": t["name"], "description": t["description"], "default_slug": t["default_slug"], "node_count": len(t["dag_json"]["nodes"])}
        for t in TEMPLATES
    ]


@router.post("/from-template", response_model=PipelineRead, status_code=status.HTTP_201_CREATED)
async def create_from_template(body: PipelineFromTemplate, db: AsyncSession = Depends(get_async_db)):
    tpl = get_template(body.template_id)
    if tpl is None:
        raise HTTPException(status_code=404, detail=f"Template '{body.template_id}' not found")
    dag = tpl["dag_json"]
    if body.model_slug and body.model_slug.strip():
        for n in dag.get("nodes") or []:
            if (n.get("data") or {}).get("plugin_type") == "openai_api_ingress":
                n["data"]["model_slug"] = body.model_slug.strip()
    p = Pipeline(
        id=str(uuid.uuid4()),
        name=(body.name or tpl["name"]).strip(),
        description=tpl["description"],
        dag_json=dag,
        is_enabled=False,
    )
    db.add(p)
    await db.commit()
    await db.refresh(p)
    return _to_read(p)


@router.get("", response_model=List[PipelineRead])
async def list_pipelines(db: AsyncSession = Depends(get_async_db)):
    rows = (await db.execute(select(Pipeline).order_by(Pipeline.updated_at.desc()))).scalars().all()
    return [_to_read(p) for p in rows]


@router.get("/{pipeline_id}", response_model=PipelineRead)
async def get_pipeline(pipeline_id: str, db: AsyncSession = Depends(get_async_db)):
    p = (await db.execute(select(Pipeline).where(Pipeline.id == pipeline_id))).scalar_one_or_none()
    if p is None:
        raise HTTPException(status_code=404, detail="Pipeline not found")
    return _to_read(p)


@router.post("", response_model=PipelineRead, status_code=status.HTTP_201_CREATED)
async def create_pipeline(body: PipelineCreate, db: AsyncSession = Depends(get_async_db)):
    p = Pipeline(
        id=str(uuid.uuid4()),
        name=body.name.strip(),
        description=body.description.strip(),
        dag_json=_sanitize_edges(body.dag_json),
        is_enabled=False,
    )
    db.add(p)
    await db.commit()
    await db.refresh(p)
    return _to_read(p)


@router.put("/{pipeline_id}")
async def update_pipeline(pipeline_id: str, body: PipelineUpdate, db: AsyncSession = Depends(get_async_db)):
    p = (await db.execute(select(Pipeline).where(Pipeline.id == pipeline_id))).scalar_one_or_none()
    if p is None:
        raise HTTPException(status_code=404, detail="Pipeline not found")
    if body.name is not None:
        p.name = body.name.strip()
    if body.description is not None:
        p.description = body.description.strip()
    if body.dag_json is not None:
        p.dag_json = _sanitize_edges(body.dag_json)
    if body.is_enabled is not None:
        p.is_enabled = body.is_enabled
    if body.debug_enabled is not None:
        p.debug_enabled = body.debug_enabled
    await db.commit()
    await db.refresh(p)
    validation = await _validate_dag(p.dag_json or {}, db=db, exclude_pipeline_id=p.id)
    return {**_to_read(p).model_dump(), "validation": validation}


@router.post("/{pipeline_id}/duplicate", response_model=PipelineRead, status_code=status.HTTP_201_CREATED)
async def duplicate_pipeline(pipeline_id: str, body: PipelineDuplicate = PipelineDuplicate(), db: AsyncSession = Depends(get_async_db)):
    src = (await db.execute(select(Pipeline).where(Pipeline.id == pipeline_id))).scalar_one_or_none()
    if src is None:
        raise HTTPException(status_code=404, detail="Pipeline not found")
    dag_copy = copy.deepcopy(src.dag_json or {"nodes": [], "edges": []})
    for n in dag_copy.get("nodes") or []:
        if (n.get("data") or {}).get("plugin_type") == "openai_api_ingress":
            old_slug = str(n["data"].get("model_slug") or "model")
            n["data"]["model_slug"] = f"{old_slug}-copy"
    dup = Pipeline(
        id=str(uuid.uuid4()),
        name=(body.name or f"{src.name} (Copy)").strip(),
        description=src.description,
        dag_json=dag_copy,
        is_enabled=False,
    )
    db.add(dup)
    await db.commit()
    await db.refresh(dup)
    return _to_read(dup)


@router.delete("/{pipeline_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_pipeline(pipeline_id: str, db: AsyncSession = Depends(get_async_db)):
    p = (await db.execute(select(Pipeline).where(Pipeline.id == pipeline_id))).scalar_one_or_none()
    if p is None:
        raise HTTPException(status_code=404, detail="Pipeline not found")
    await db.delete(p)
    await db.commit()


@router.post("/validate-pipeline")
async def validate_pipeline(dag_json: Dict[str, Any], pipeline_id: Optional[str] = None, db: AsyncSession = Depends(get_async_db)):
    return await _validate_dag(dag_json, db=db, exclude_pipeline_id=pipeline_id)
