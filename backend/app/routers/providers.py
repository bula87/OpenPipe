"""Providers CRUD & Connectivity Test Router."""
from __future__ import annotations

import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.provider_http import extract_model_ids as _extract_model_ids  # noqa: F401
from app.core.provider_http import fetch_models_from_upstream
from app.core.registry import PluginRegistry
from app.core.security import decrypt_secret, encrypt_secret
from app.database import get_async_db
from app.models.provider import Provider
from app.schemas.provider import (
    FetchModelsRequest,
    FetchModelsResponse,
    ProviderCreate,
    ProviderDuplicate,
    ProviderRead,
    ProviderUpdate,
)

router = APIRouter(prefix="/api/v1/providers", tags=["providers"])

_MASK = "••••••••"


def _redact_config(cfg: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(cfg or {})
    if out.get("api_key"):
        out["api_key"] = _MASK
    return out


def _encrypt_config_secrets(cfg: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(cfg or {})
    raw_key = str(out.get("api_key") or "").strip()
    if raw_key:
        out["api_key"] = encrypt_secret(raw_key)
    return out


def _merge_redacted_update(existing: Dict[str, Any], incoming: Dict[str, Any]) -> Dict[str, Any]:
    merged = dict(existing or {})
    for k, v in (incoming or {}).items():
        if k == "api_key" and isinstance(v, str) and (_MASK in v or v == ""):
            # Keep existing secret when UI sends masked placeholder
            if _MASK in v:
                continue
        if k == "api_key" and isinstance(v, str) and v.strip():
            merged[k] = encrypt_secret(v.strip())
            continue
        merged[k] = v
    return merged


def _to_read(p: Provider) -> ProviderRead:
    return ProviderRead(
        id=p.id,
        name=p.name,
        plugin_type=p.plugin_type,
        plugin_subtype=p.plugin_subtype,
        config=_redact_config(p.config or {}),
        created_at=p.created_at,
        updated_at=p.updated_at,
    )


async def _fetch_models_from_upstream(base_url: str, api_key: str) -> FetchModelsResponse:
    """Try each provider plugin's model-discovery hook, falling back to the generic probe."""
    for pcls in PluginRegistry.get_plugins_by_category("provider").values():
        try:
            result = await pcls.fetch_provider_models(base_url, api_key)
        except Exception:
            result = None
        if isinstance(result, dict) and "ok" in result:
            return FetchModelsResponse(
                ok=bool(result.get("ok")),
                models=list(result.get("models") or []),
                message=str(result.get("message") or ""),
            )
    data = await fetch_models_from_upstream(base_url, api_key)
    return FetchModelsResponse(
        ok=bool(data.get("ok")),
        models=list(data.get("models") or []),
        message=str(data.get("message") or ""),
    )


@router.post("/fetch-models", response_model=FetchModelsResponse)
async def fetch_provider_models(body: FetchModelsRequest):
    return await _fetch_models_from_upstream(body.base_url, body.api_key)


@router.get("", response_model=List[ProviderRead])
async def list_providers(db: AsyncSession = Depends(get_async_db)):
    rows = (await db.execute(select(Provider).order_by(Provider.created_at.desc()))).scalars().all()
    return [_to_read(p) for p in rows]


@router.post("", response_model=ProviderRead, status_code=status.HTTP_201_CREATED)
async def create_provider(body: ProviderCreate, db: AsyncSession = Depends(get_async_db)):
    p = Provider(
        id=str(uuid.uuid4()),
        name=body.name.strip(),
        plugin_type=body.plugin_type.strip(),
        plugin_subtype=body.plugin_subtype.strip(),
        config=_encrypt_config_secrets(dict(body.config or {})),
    )
    db.add(p)
    await db.commit()
    await db.refresh(p)
    return _to_read(p)


@router.put("/{provider_id}", response_model=ProviderRead)
async def update_provider(provider_id: str, body: ProviderUpdate, db: AsyncSession = Depends(get_async_db)):
    p = (await db.execute(select(Provider).where(Provider.id == provider_id))).scalar_one_or_none()
    if p is None:
        raise HTTPException(status_code=404, detail="Provider not found")
    if body.name is not None:
        p.name = body.name.strip()
    if body.plugin_type is not None and body.plugin_type.strip():
        next_type = body.plugin_type.strip()
        p.plugin_type = next_type
        if body.plugin_subtype and body.plugin_subtype.strip():
            p.plugin_subtype = body.plugin_subtype.strip()
        else:
            default_subtype = PluginRegistry.get_default_provider_subtype(next_type)
            if default_subtype:
                p.plugin_subtype = default_subtype
    elif body.plugin_subtype is not None and body.plugin_subtype.strip():
        p.plugin_subtype = body.plugin_subtype.strip()
    if body.config is not None:
        p.config = _merge_redacted_update(p.config or {}, body.config)
    await db.commit()
    await db.refresh(p)
    return _to_read(p)


@router.post("/{provider_id}/duplicate", response_model=ProviderRead, status_code=status.HTTP_201_CREATED)
async def duplicate_provider(
    provider_id: str,
    body: Optional[ProviderDuplicate] = Body(default=None),
    db: AsyncSession = Depends(get_async_db),
):
    p = (await db.execute(select(Provider).where(Provider.id == provider_id))).scalar_one_or_none()
    if p is None:
        raise HTTPException(status_code=404, detail="Provider not found")

    next_name = (body.name.strip() if (body and body.name and body.name.strip()) else f"{p.name} (Copy)")
    next_type = (body.plugin_type.strip() if (body and body.plugin_type and body.plugin_type.strip()) else p.plugin_type)
    if body and body.plugin_subtype and body.plugin_subtype.strip():
        next_subtype = body.plugin_subtype.strip()
    elif next_type != p.plugin_type:
        next_subtype = PluginRegistry.get_default_provider_subtype(next_type) or p.plugin_subtype
    else:
        next_subtype = p.plugin_subtype

    # Preserve source base_url and encrypted api_key; apply any non-credential config overrides (e.g. model)
    merged_cfg = dict(p.config or {})
    if body and body.config:
        safe_overrides = {k: v for k, v in body.config.items() if k not in ("base_url", "api_key")}
        merged_cfg.update(safe_overrides)

    dup = Provider(
        id=str(uuid.uuid4()),
        name=next_name,
        plugin_type=next_type,
        plugin_subtype=next_subtype,
        config=merged_cfg,
    )
    db.add(dup)
    await db.commit()
    await db.refresh(dup)
    return _to_read(dup)


@router.delete("/{provider_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_provider(provider_id: str, db: AsyncSession = Depends(get_async_db)):
    p = (await db.execute(select(Provider).where(Provider.id == provider_id))).scalar_one_or_none()
    if p is None:
        raise HTTPException(status_code=404, detail="Provider not found")
    await db.delete(p)
    await db.commit()


@router.post("/{provider_id}/fetch-models", response_model=FetchModelsResponse)
async def fetch_existing_provider_models(provider_id: str, db: AsyncSession = Depends(get_async_db)):
    p = (await db.execute(select(Provider).where(Provider.id == provider_id))).scalar_one_or_none()
    if p is None:
        raise HTTPException(status_code=404, detail="Provider not found")
    cfg = p.config or {}
    base_url = str(cfg.get("base_url") or "")
    api_key = decrypt_secret(str(cfg.get("api_key") or ""))
    return await _fetch_models_from_upstream(base_url, api_key)


@router.post("/{provider_id}/test")
async def test_provider_connection(provider_id: str, db: AsyncSession = Depends(get_async_db)):
    p = (await db.execute(select(Provider).where(Provider.id == provider_id))).scalar_one_or_none()
    if p is None:
        raise HTTPException(status_code=404, detail="Provider not found")
    cfg = dict(p.config or {})
    cfg["api_key"] = decrypt_secret(str(cfg.get("api_key") or ""))
    pcls = PluginRegistry.get_provider_plugin(p.plugin_type, p.plugin_subtype)
    if pcls is not None:
        try:
            result = await pcls.test_provider_connection(cfg)
        except Exception as exc:
            result = {"ok": False, "latency_ms": 0.0, "message": str(exc).strip() or type(exc).__name__}
        if isinstance(result, dict) and "ok" in result:
            return result
    return {
        "ok": False,
        "latency_ms": 0.0,
        "message": f"No provider plugin available to test capability '{p.plugin_type}'.",
    }
