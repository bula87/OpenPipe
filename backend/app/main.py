"""OpenPipe FastAPI Application Entrypoint."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import inspect as sa_inspect
from sqlalchemy import select, text

from app.core.registry import PluginRegistry
from app.core.security import (
    encrypt_secret,
    get_or_create_setup_code,
    is_encrypted_secret,
    require_admin_auth,
    set_session_epoch,
)
from app.core.settings import settings
from app.database import SessionLocal, engine
from app.models import Base
from app.models.api_key import GatewaySetting
from app.models.provider import Provider
from app.plugins.base import PluginStartupContext
from app.routers import api_keys, auth, chat_sessions, discovery, pipelines, providers, runs

logging.basicConfig(
    level=logging.DEBUG if settings.debug else logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)

# Discover plugins eagerly so SQLAlchemy models & FastAPI routers are ready before app boot
PluginRegistry.discover_plugins()


def _migrate_plaintext_provider_keys() -> None:
    """Encrypt any legacy plaintext provider api_key values in-place on startup."""
    with SessionLocal() as db:
        rows = db.execute(select(Provider)).scalars().all()
        migrated = 0
        for p in rows:
            cfg = dict(p.config or {})
            raw_key = str(cfg.get("api_key") or "").strip()
            if raw_key and not is_encrypted_secret(raw_key):
                cfg["api_key"] = encrypt_secret(raw_key)
                p.config = cfg
                migrated += 1
        if migrated:
            db.commit()
            logger.info("Encrypted %d legacy plaintext provider API key(s) at rest", migrated)


def _init_admin_security_state() -> None:
    """Load the persisted session epoch and, if no admin exists yet, print a one-time setup code."""
    with SessionLocal() as db:
        epoch_row = db.execute(select(GatewaySetting).where(GatewaySetting.key == "admin_session_epoch")).scalar_one_or_none()
        if epoch_row is not None and str(epoch_row.value).isdigit():
            set_session_epoch(int(epoch_row.value))
        hash_row = db.execute(select(GatewaySetting).where(GatewaySetting.key == "admin_password_hash")).scalar_one_or_none()
    if not settings.openpipe_admin_password and hash_row is None:
        code = get_or_create_setup_code()
        logger.warning("=" * 70)
        logger.warning("OpenPipe has no admin password yet.  SETUP CODE: %s", code)
        logger.warning("Enter this code on the first-run setup screen to claim this instance.")
        logger.warning("=" * 70)


def _migrate_api_key_rate_limit_columns() -> None:
    """Add per-key rate-limit columns to existing api_keys tables if missing."""
    try:
        cols = {c["name"] for c in sa_inspect(engine).get_columns("api_keys")}
        with engine.begin() as conn:
            if "rate_limit_per_min" not in cols:
                conn.execute(text("ALTER TABLE api_keys ADD COLUMN rate_limit_per_min INTEGER"))
            if "rate_limit_per_day" not in cols:
                conn.execute(text("ALTER TABLE api_keys ADD COLUMN rate_limit_per_day INTEGER"))
    except Exception as exc:
        logger.warning("api_keys rate-limit column migration skipped: %s", exc)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.ensure_data_dir()
    Base.metadata.create_all(bind=engine)
    _migrate_api_key_rate_limit_columns()
    _migrate_plaintext_provider_keys()
    _init_admin_security_state()
    await PluginRegistry.run_app_startup_hooks(PluginStartupContext(db_session_factory=SessionLocal))
    logger.info("OpenPipe ready — OpenAI-compatible gateway mounted at /v1")
    try:
        yield
    finally:
        await PluginRegistry.run_app_shutdown_hooks()


app = FastAPI(
    title="OpenPipe — Visual LLM Pipeline Gateway",
    version="0.1.0",
    lifespan=lifespan,
    docs_url="/docs" if settings.debug else None,
    redoc_url="/redoc" if settings.debug else None,
    openapi_url="/openapi.json" if settings.debug else None,
)

_cors_origins = list(settings.cors_origins)
if settings.debug:
    _cors_origins += ["http://localhost:5173", "http://127.0.0.1:5173"]

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$" if settings.debug else None,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=[
        "Authorization",
        "Content-Type",
        "Accept",
        "X-Session-Id",
        "X-OpenPipe-Trace",
        "X-OpenPipe-Client",
    ],
    expose_headers=["X-OpenPipe-Run-Id", "X-OpenPipe-Progression-Stage", "X-OpenPipe-Progression-Phase"],
)

# Public Auth router (/api/v1/auth/status, /setup, /login, /logout; /change-password requires admin)
app.include_router(auth.router)

# Protected Studio & Management routers (all require Admin authentication)
_admin_deps = [Depends(require_admin_auth)]
app.include_router(discovery.router, dependencies=_admin_deps)
app.include_router(pipelines.router, dependencies=_admin_deps)
app.include_router(providers.router, dependencies=_admin_deps)
app.include_router(api_keys.router, dependencies=_admin_deps)
app.include_router(runs.router, dependencies=_admin_deps)
app.include_router(chat_sessions.router, dependencies=_admin_deps)

# Auto-discovered plugin routers:
# - /v1/* uses OpenPipe Bearer API Key authentication
# - /api/v1/* plugin management routers require Admin authentication
PluginRegistry.register_routers(app, admin_dependencies=_admin_deps)


@app.get("/health")
async def health():
    return {"status": "ok", "app": settings.app_name}
