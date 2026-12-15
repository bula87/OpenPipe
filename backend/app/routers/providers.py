"""Providers CRUD & Connectivity Test Router."""
from __future__ import annotations

import io
import time
import uuid
import wave
from typing import Any, Dict, List, Optional

import httpx
from fastapi import APIRouter, Body, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import decrypt_secret, encrypt_secret, validate_outbound_url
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

_SUBTYPE_BY_TYPE: Dict[str, str] = {
    "llm": "openai_provider",
    "embedding": "openai_embeddings_provider",
    "stt": "openai_stt_provider",
    "tts": "openai_tts_provider",
}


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


def _extract_model_ids(payload: Any) -> List[str]:
    """Extract sorted, unique model IDs from OpenAI, Ollama, or plain-list payloads."""
    if payload is None:
        return []

    raw_items: Any = None
    if isinstance(payload, list):
        raw_items = payload
    elif isinstance(payload, dict):
        for key in ("data", "models", "items", "result"):
            candidate = payload.get(key)
            if isinstance(candidate, list):
                raw_items = candidate
                break

    if not isinstance(raw_items, list):
        return []

    seen: set[str] = set()
    models: List[str] = []
    for item in raw_items:
        model_id = ""
        if isinstance(item, str):
            model_id = item.strip()
        elif isinstance(item, dict):
            val = item.get("id") or item.get("name") or item.get("model")
            if isinstance(val, str):
                model_id = val.strip()
        if model_id and model_id not in seen:
            seen.add(model_id)
            models.append(model_id)

    models.sort(key=lambda s: s.lower())
    return models


async def _fetch_models_from_upstream(base_url: str, api_key: str) -> FetchModelsResponse:
    base_url = (base_url or "").strip().rstrip("/")
    api_key = (api_key or "").strip()

    if not base_url or not (base_url.startswith("http://") or base_url.startswith("https://")):
        return FetchModelsResponse(
            ok=False,
            models=[],
            message="Base URL must start with http:// or https://",
        )

    url = f"{base_url}/models"
    try:
        validate_outbound_url(url)
    except ValueError as exc:
        return FetchModelsResponse(
            ok=False,
            models=[],
            message=f"URL blocked by security policy: {exc}",
        )

    headers = {"Accept": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    try:
        async with httpx.AsyncClient(timeout=12.0, follow_redirects=False) as client:
            resp = await client.get(url, headers=headers)
            resp.raise_for_status()
            if not resp.content or not resp.content.strip():
                return FetchModelsResponse(
                    ok=True,
                    models=[],
                    message="Provider returned an empty response. You can enter a model name manually.",
                )
            try:
                payload = resp.json()
            except ValueError:
                return FetchModelsResponse(
                    ok=True,
                    models=[],
                    message="Provider returned non-JSON data. You can enter a model name manually.",
                )
            models = _extract_model_ids(payload)
            if not models:
                return FetchModelsResponse(
                    ok=True,
                    models=[],
                    message="No models were returned by this endpoint. You can enter a model name manually.",
                )
            return FetchModelsResponse(
                ok=True,
                models=models,
                message=f"Found {len(models)} model{'s' if len(models) != 1 else ''}",
            )
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        detail = ""
        try:
            err_json = exc.response.json()
            if isinstance(err_json, dict):
                err_obj = err_json.get("error")
                if isinstance(err_obj, dict) and err_obj.get("message"):
                    detail = f" — {err_obj['message']}"
                elif isinstance(err_obj, str):
                    detail = f" — {err_obj}"
                elif err_json.get("message"):
                    detail = f" — {err_json['message']}"
        except Exception:
            pass
        return FetchModelsResponse(
            ok=False,
            models=[],
            message=f"HTTP {code} from /models{detail}. You can still enter a model name manually.",
        )
    except httpx.TimeoutException:
        return FetchModelsResponse(
            ok=False,
            models=[],
            message="Request timed out while fetching models. You can still enter a model name manually.",
        )
    except Exception as exc:
        return FetchModelsResponse(
            ok=False,
            models=[],
            message=f"Could not fetch models ({exc}). You can still enter a model name manually.",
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
        elif next_type in _SUBTYPE_BY_TYPE:
            p.plugin_subtype = _SUBTYPE_BY_TYPE[next_type]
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
    elif next_type != p.plugin_type and next_type in _SUBTYPE_BY_TYPE:
        next_subtype = _SUBTYPE_BY_TYPE[next_type]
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


def _make_tiny_silence_wav(duration_sec: float = 0.2, sample_rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    n_frames = max(160, int(duration_sec * sample_rate))
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00\x00" * n_frames)
    return buf.getvalue()


@router.post("/{provider_id}/test")
async def test_provider_connection(provider_id: str, db: AsyncSession = Depends(get_async_db)):
    p = (await db.execute(select(Provider).where(Provider.id == provider_id))).scalar_one_or_none()
    if p is None:
        raise HTTPException(status_code=404, detail="Provider not found")
    cfg = p.config or {}
    base_url = str(cfg.get("base_url") or "https://api.openai.com/v1").rstrip("/")
    api_key = decrypt_secret(str(cfg.get("api_key") or ""))
    model = str(cfg.get("model") or "")
    try:
        validate_outbound_url(base_url)
    except ValueError as exc:
        return {"ok": False, "latency_ms": 0.0, "message": f"URL blocked by security policy: {exc}"}
    headers: Dict[str, str] = {}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    t0 = time.perf_counter()
    timeout_secs = 60.0 if p.plugin_type in ("stt", "tts") else 20.0
    try:
        async with httpx.AsyncClient(timeout=timeout_secs, follow_redirects=False) as client:
            if p.plugin_type == "embedding":
                resp = await client.post(
                    f"{base_url}/embeddings",
                    headers={**headers, "Content-Type": "application/json"},
                    json={"model": model, "input": "ping"},
                )
            elif p.plugin_type == "stt":
                wav_bytes = _make_tiny_silence_wav()
                resp = await client.post(
                    f"{base_url}/audio/transcriptions",
                    headers=headers,
                    data={"model": model, "response_format": "json"},
                    files={"file": ("ping.wav", wav_bytes, "audio/wav")},
                )
            elif p.plugin_type == "tts":
                resp = await client.post(
                    f"{base_url}/audio/speech",
                    headers={**headers, "Content-Type": "application/json"},
                    json={"model": model, "input": "OK", "voice": "alloy", "response_format": "wav"},
                )
            else:
                resp = await client.post(
                    f"{base_url}/chat/completions",
                    headers={**headers, "Content-Type": "application/json"},
                    json={"model": model, "messages": [{"role": "user", "content": "Reply with OK"}], "max_tokens": 8},
                )
            resp.raise_for_status()
            ms = round((time.perf_counter() - t0) * 1000.0, 1)
            extra = f" • {len(resp.content) / 1024:.1f} KB audio" if p.plugin_type == "tts" else ""
            return {
                "ok": True,
                "latency_ms": ms,
                "status_code": resp.status_code,
                "message": f"Connected to {model} ({ms} ms{extra})",
            }
    except httpx.TimeoutException:
        ms = round((time.perf_counter() - t0) * 1000.0, 1)
        return {
            "ok": False,
            "latency_ms": ms,
            "message": f"Timed out after {int(timeout_secs)}s — model may still be loading into GPU memory. Try again.",
        }
    except httpx.HTTPStatusError as exc:
        ms = round((time.perf_counter() - t0) * 1000.0, 1)
        detail = ""
        try:
            body_json = exc.response.json()
            if isinstance(body_json, dict):
                err_obj = body_json.get("error")
                if isinstance(err_obj, dict) and err_obj.get("message"):
                    detail = f" — {err_obj['message']}"
                elif body_json.get("detail"):
                    detail = f" — {body_json['detail']}"
        except Exception:
            pass
        return {"ok": False, "latency_ms": ms, "message": f"HTTP {exc.response.status_code}{detail}"}
    except Exception as exc:
        ms = round((time.perf_counter() - t0) * 1000.0, 1)
        msg = str(exc).strip() or type(exc).__name__
        return {"ok": False, "latency_ms": ms, "message": msg}
