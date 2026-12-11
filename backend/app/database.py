"""SQLAlchemy 2.0 sync + async database setup (SQLite WAL default, Postgres optional)."""
from __future__ import annotations

from sqlalchemy import create_engine, event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.settings import settings

settings.ensure_data_dir()

_is_sqlite = settings.database_url.startswith("sqlite")

_sync_connect_args = {"check_same_thread": False, "timeout": 15} if _is_sqlite else {}
engine = create_engine(
    settings.database_url,
    connect_args=_sync_connect_args,
    future=True,
)

_async_url = settings.resolved_async_database_url()
_async_connect_args = {"timeout": 15} if _async_url.startswith("sqlite") else {}
async_engine = create_async_engine(
    _async_url,
    connect_args=_async_connect_args,
    future=True,
)

if _is_sqlite:
    @event.listens_for(engine, "connect")
    def _set_sqlite_pragmas(dbapi_conn, _connection_record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("PRAGMA foreign_keys=ON;")
        cursor.execute("PRAGMA busy_timeout=5000;")
        cursor.close()

    @event.listens_for(async_engine.sync_engine, "connect")
    def _set_async_sqlite_pragmas(dbapi_conn, _connection_record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("PRAGMA foreign_keys=ON;")
        cursor.execute("PRAGMA busy_timeout=5000;")
        cursor.close()


SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, class_=Session)
AsyncSessionLocal = async_sessionmaker(bind=async_engine, expire_on_commit=False, class_=AsyncSession)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


async def get_async_db():
    async with AsyncSessionLocal() as db:
        yield db
