"""Admin Authentication Router (`/api/v1/auth/*`)."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rate_limit import get_client_ip, rate_limiter
from app.core.security import (
    ADMIN_COOKIE_NAME,
    clear_setup_code,
    constant_time_equals,
    create_admin_session_token,
    get_session_epoch,
    hash_password,
    is_admin_authenticated,
    is_https_request,
    require_admin_auth,
    set_session_epoch,
    verify_password,
    verify_setup_code,
)
from app.core.settings import settings
from app.database import get_async_db
from app.models.api_key import GatewaySetting

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

_ADMIN_HASH_KEY = "admin_password_hash"
_EPOCH_KEY = "admin_session_epoch"
_MIN_PASSWORD_LEN = 10


class AuthStatusResponse(BaseModel):
    configured: bool
    authenticated: bool
    managed_by_env: bool
    setup_code_required: bool = False


class AuthSetupRequest(BaseModel):
    password: str = Field(..., min_length=_MIN_PASSWORD_LEN, max_length=256)
    setup_code: str = Field(..., min_length=1, max_length=128)


class AuthLoginRequest(BaseModel):
    password: str = Field(..., min_length=1, max_length=256)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(..., min_length=1, max_length=256)
    new_password: str = Field(..., min_length=_MIN_PASSWORD_LEN, max_length=256)


async def _bump_session_epoch(db: AsyncSession) -> None:
    """Revoke every previously issued admin session cookie (persisted so it survives restarts)."""
    new_epoch = get_session_epoch() + 1
    row = (await db.execute(select(GatewaySetting).where(GatewaySetting.key == _EPOCH_KEY))).scalar_one_or_none()
    if row is None:
        db.add(GatewaySetting(key=_EPOCH_KEY, value=str(new_epoch)))
    else:
        row.value = str(new_epoch)
    set_session_epoch(new_epoch)


async def _get_stored_admin_hash(db: AsyncSession) -> Optional[str]:
    row = (
        await db.execute(select(GatewaySetting).where(GatewaySetting.key == _ADMIN_HASH_KEY))
    ).scalar_one_or_none()
    return row.value if row and row.value else None


def _set_admin_cookie(request: Request, response: Response) -> None:
    token = create_admin_session_token()
    max_age = max(300, int(settings.admin_session_ttl_hours * 3600))
    response.set_cookie(
        key=ADMIN_COOKIE_NAME,
        value=token,
        max_age=max_age,
        httponly=True,
        samesite="lax",
        secure=is_https_request(request),
        path="/",
    )


@router.get("/status", response_model=AuthStatusResponse)
async def auth_status(request: Request, db: AsyncSession = Depends(get_async_db)):
    via_env = bool(settings.openpipe_admin_password)
    stored_hash = None if via_env else await _get_stored_admin_hash(db)
    configured = via_env or bool(stored_hash)
    authenticated = is_admin_authenticated(request) if configured else False
    return AuthStatusResponse(
        configured=configured,
        authenticated=authenticated,
        managed_by_env=via_env,
        setup_code_required=not configured,
    )


@router.post("/setup", response_model=AuthStatusResponse, status_code=status.HTTP_201_CREATED)
async def setup_admin(
    body: AuthSetupRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_async_db),
):
    ip = get_client_ip(request)
    allowed, retry_after = rate_limiter.check("auth_setup", ip, settings.rate_limit_auth_per_min, 60)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many setup attempts. Please try again later.",
            headers={"Retry-After": str(retry_after)},
        )

    if settings.openpipe_admin_password or await _get_stored_admin_hash(db):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin password is already configured.",
        )

    if not verify_setup_code(body.setup_code):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid setup code. Find it in the backend logs: docker compose logs backend | grep 'SETUP CODE'",
        )

    pwd_hash = hash_password(body.password)
    db.add(GatewaySetting(key=_ADMIN_HASH_KEY, value=pwd_hash))
    await db.commit()
    clear_setup_code()
    _set_admin_cookie(request, response)
    return AuthStatusResponse(configured=True, authenticated=True, managed_by_env=False)


@router.post("/login", response_model=AuthStatusResponse)
async def login_admin(
    body: AuthLoginRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_async_db),
):
    ip = get_client_ip(request)
    allowed, retry_after = rate_limiter.check("auth_login", ip, settings.rate_limit_auth_per_min, 60)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many login attempts. Please wait a minute and try again.",
            headers={"Retry-After": str(retry_after)},
        )

    via_env = bool(settings.openpipe_admin_password)
    if via_env:
        valid = constant_time_equals(body.password, settings.openpipe_admin_password)
    else:
        stored_hash = await _get_stored_admin_hash(db)
        if not stored_hash:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Admin password has not been configured yet. Complete initial setup first.",
            )
        valid = verify_password(body.password, stored_hash)

    if not valid:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid admin password.",
        )

    _set_admin_cookie(request, response)
    return AuthStatusResponse(configured=True, authenticated=True, managed_by_env=via_env)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout_admin(response: Response):
    response.delete_cookie(key=ADMIN_COOKIE_NAME, path="/")


@router.post("/change-password", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(require_admin_auth)])
async def change_admin_password(
    body: ChangePasswordRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_async_db),
):
    ip = get_client_ip(request)
    allowed, retry_after = rate_limiter.check("auth_change_password", ip, settings.rate_limit_auth_per_min, 60)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many password change attempts. Please wait a minute and try again.",
            headers={"Retry-After": str(retry_after)},
        )

    if settings.openpipe_admin_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Admin password is managed by the OPENPIPE_ADMIN_PASSWORD environment variable.",
        )
    if not body.new_password.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="New password cannot be blank or whitespace only.",
        )
    if constant_time_equals(body.current_password, body.new_password):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="New password must be different from your current password.",
        )
    row = (
        await db.execute(select(GatewaySetting).where(GatewaySetting.key == _ADMIN_HASH_KEY))
    ).scalar_one_or_none()
    if row is None or not verify_password(body.current_password, row.value):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Current password is incorrect.",
        )
    row.value = hash_password(body.new_password)
    await _bump_session_epoch(db)  # revokes all other sessions (e.g. a stolen cookie)
    await db.commit()
    _set_admin_cookie(request, response)
