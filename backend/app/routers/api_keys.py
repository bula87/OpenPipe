"""API Keys & Gateway Auth / Rate-Limit Settings Router."""
from __future__ import annotations

import hashlib
import secrets
import uuid
from typing import Dict, List

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import settings
from app.database import get_async_db
from app.models.api_key import ApiKey, GatewaySetting
from app.schemas.api_key import (
    ApiKeyCreate,
    ApiKeyCreateResponse,
    ApiKeyRead,
    ApiKeyUpdate,
    GatewaySettingsRead,
    GatewaySettingsUpdate,
)

router = APIRouter(prefix="/api/v1", tags=["api-keys"])

KEY_ALLOW_OPEN = "allow_open_api_without_keys"
KEY_RL_CHAT_MIN = "rate_limit_chat_per_min"
KEY_RL_CHAT_DAY = "rate_limit_chat_per_day"
KEY_RL_MODELS_MIN = "rate_limit_models_per_min"


def _generate_key() -> tuple[str, str, str]:
    plaintext = f"op_{secrets.token_urlsafe(32)}"
    prefix = plaintext[:11]
    digest = hashlib.sha256(plaintext.encode("utf-8")).hexdigest()
    return plaintext, prefix, digest


def _parse_int_setting(raw: str | None, default: int) -> int:
    if raw is None or raw == "":
        return default
    try:
        return max(0, int(raw))
    except (TypeError, ValueError):
        return default


async def load_gateway_rate_limits(db: AsyncSession) -> Dict[str, int]:
    """Read effective global rate limits from DB (falling back to env settings)."""
    rows = (
        await db.execute(
            select(GatewaySetting).where(
                GatewaySetting.key.in_([KEY_RL_CHAT_MIN, KEY_RL_CHAT_DAY, KEY_RL_MODELS_MIN])
            )
        )
    ).scalars().all()
    by_key = {r.key: r.value for r in rows}
    return {
        "chat_per_min": _parse_int_setting(by_key.get(KEY_RL_CHAT_MIN), settings.rate_limit_chat_per_min),
        "chat_per_day": _parse_int_setting(by_key.get(KEY_RL_CHAT_DAY), 0),
        "models_per_min": _parse_int_setting(by_key.get(KEY_RL_MODELS_MIN), settings.rate_limit_models_per_min),
    }


async def _upsert_setting(db: AsyncSession, key: str, value: str) -> None:
    row = (await db.execute(select(GatewaySetting).where(GatewaySetting.key == key))).scalar_one_or_none()
    if row is None:
        db.add(GatewaySetting(key=key, value=value))
    else:
        row.value = value


@router.get("/api-keys", response_model=List[ApiKeyRead])
async def list_api_keys(db: AsyncSession = Depends(get_async_db)):
    rows = (await db.execute(select(ApiKey).order_by(ApiKey.created_at.desc()))).scalars().all()
    return list(rows)


@router.post("/api-keys", response_model=ApiKeyCreateResponse, status_code=status.HTTP_201_CREATED)
async def create_api_key(body: ApiKeyCreate, db: AsyncSession = Depends(get_async_db)):
    plaintext, prefix, digest = _generate_key()
    row = ApiKey(
        id=str(uuid.uuid4()),
        name=body.name.strip(),
        key_prefix=prefix,
        key_hash=digest,
        allowed_models=list(body.allowed_models or []),
        rate_limit_per_min=body.rate_limit_per_min,
        rate_limit_per_day=body.rate_limit_per_day,
        is_active=True,
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return ApiKeyCreateResponse(
        id=row.id,
        name=row.name,
        key_prefix=row.key_prefix,
        allowed_models=row.allowed_models,
        rate_limit_per_min=row.rate_limit_per_min,
        rate_limit_per_day=row.rate_limit_per_day,
        is_active=row.is_active,
        last_used_at=row.last_used_at,
        created_at=row.created_at,
        key_plaintext=plaintext,
    )


@router.patch("/api-keys/{key_id}", response_model=ApiKeyRead)
async def update_api_key(key_id: str, body: ApiKeyUpdate, db: AsyncSession = Depends(get_async_db)):
    row = (await db.execute(select(ApiKey).where(ApiKey.id == key_id))).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="API key not found")
    fields = body.model_fields_set
    if "name" in fields and body.name is not None:
        row.name = body.name.strip()
    if "allowed_models" in fields and body.allowed_models is not None:
        row.allowed_models = list(body.allowed_models)
    if "rate_limit_per_min" in fields:
        row.rate_limit_per_min = body.rate_limit_per_min
    if "rate_limit_per_day" in fields:
        row.rate_limit_per_day = body.rate_limit_per_day
    if "is_active" in fields and body.is_active is not None:
        row.is_active = body.is_active
    await db.commit()
    await db.refresh(row)
    return row


@router.delete("/api-keys/{key_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_api_key(key_id: str, db: AsyncSession = Depends(get_async_db)):
    row = (await db.execute(select(ApiKey).where(ApiKey.id == key_id))).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="API key not found")
    await db.delete(row)
    await db.commit()


@router.get("/settings/gateway", response_model=GatewaySettingsRead)
async def get_gateway_settings(db: AsyncSession = Depends(get_async_db)):
    row = (
        await db.execute(select(GatewaySetting).where(GatewaySetting.key == KEY_ALLOW_OPEN))
    ).scalar_one_or_none()
    allow_open = row.value.lower() in ("1", "true", "yes") if row is not None else settings.allow_open_api_without_keys
    active_count = (
        await db.execute(select(func.count()).select_from(ApiKey).where(ApiKey.is_active.is_(True)))
    ).scalar_one()
    limits = await load_gateway_rate_limits(db)
    return GatewaySettingsRead(
        allow_open_api_without_keys=allow_open,
        active_key_count=int(active_count),
        rate_limit_chat_per_min=limits["chat_per_min"],
        rate_limit_chat_per_day=limits["chat_per_day"],
        rate_limit_models_per_min=limits["models_per_min"],
    )


@router.patch("/settings/gateway", response_model=GatewaySettingsRead)
async def update_gateway_settings(body: GatewaySettingsUpdate, db: AsyncSession = Depends(get_async_db)):
    if body.allow_open_api_without_keys is not None:
        await _upsert_setting(db, KEY_ALLOW_OPEN, "true" if body.allow_open_api_without_keys else "false")
    if body.rate_limit_chat_per_min is not None:
        await _upsert_setting(db, KEY_RL_CHAT_MIN, str(body.rate_limit_chat_per_min))
    if body.rate_limit_chat_per_day is not None:
        await _upsert_setting(db, KEY_RL_CHAT_DAY, str(body.rate_limit_chat_per_day))
    if body.rate_limit_models_per_min is not None:
        await _upsert_setting(db, KEY_RL_MODELS_MIN, str(body.rate_limit_models_per_min))
    await db.commit()
    return await get_gateway_settings(db)
