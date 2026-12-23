"""Idempotent startup schema self-check helpers (SQLite & PostgreSQL compatible).

Plugins own their schema changes and call these helpers from `on_app_startup`:
`Base.metadata.create_all()` creates brand-new tables, while these helpers add
missing columns/indexes to pre-existing tables without a migration framework.
"""
from __future__ import annotations

import logging
from typing import Any, Iterable, Tuple

from sqlalchemy import inspect as sa_inspect
from sqlalchemy import text
from sqlalchemy.engine import Engine

logger = logging.getLogger(__name__)


def table_columns(engine: Engine, table_name: str) -> set[str]:
    inspector = sa_inspect(engine)
    if table_name not in inspector.get_table_names():
        return set()
    return {c["name"] for c in inspector.get_columns(table_name)}


def ensure_columns(
    engine: Engine,
    table_name: str,
    columns: Iterable[Tuple[str, str]],
    *,
    log_prefix: str = "schema check",
) -> None:
    """Add missing columns to an existing table.

    `columns` is an iterable of `(column_name, column_ddl)` pairs, where DDL is the
    SQL type/default fragment (e.g. `BOOLEAN NOT NULL DEFAULT 0`, `JSON`, `VARCHAR(64)`).
    Safe to call on every startup; no-op when the table exists with all columns.
    """
    pairs = list(columns)
    try:
        inspector = sa_inspect(engine)
        if table_name not in inspector.get_table_names():
            return
        existing = {c["name"] for c in inspector.get_columns(table_name)}
        missing = [(name, ddl) for name, ddl in pairs if name not in existing]
        if not missing:
            return
        with engine.begin() as conn:
            for name, ddl in missing:
                conn.execute(text(f"ALTER TABLE {table_name} ADD COLUMN {name} {ddl}"))
        logger.info("%s: added column(s) %s to %s", log_prefix, ", ".join(n for n, _ in missing), table_name)
    except Exception as exc:
        logger.warning("%s skipped for %s: %s", log_prefix, table_name, exc)


def ensure_index(engine: Engine, table_name: str, index_name: str, ddl: str, *, log_prefix: str = "schema check") -> None:
    """Create an index if it does not already exist. `ddl` is the full CREATE INDEX statement body."""
    try:
        inspector = sa_inspect(engine)
        if table_name not in inspector.get_table_names():
            return
        existing = {i.get("name") for i in inspector.get_indexes(table_name)}
        if index_name in existing:
            return
        with engine.begin() as conn:
            conn.execute(text(ddl))
    except Exception as exc:
        logger.warning("%s index check skipped for %s.%s: %s", log_prefix, table_name, index_name, exc)
