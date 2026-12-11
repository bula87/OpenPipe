"""Per-provider concurrency limiting and pipeline admission gate."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from typing import Dict

from app.core.settings import settings


class ProviderConcurrencyGate:
    """Caps concurrent requests per provider_id when max_concurrent > 0."""

    def __init__(self) -> None:
        self._semaphores: Dict[str, tuple[int, asyncio.Semaphore]] = {}

    def _get_sem(self, key: str, limit: int) -> asyncio.Semaphore:
        entry = self._semaphores.get(key)
        if entry is None or entry[0] != limit:
            sem = asyncio.Semaphore(limit)
            self._semaphores[key] = (limit, sem)
            return sem
        return entry[1]

    @asynccontextmanager
    async def slot(self, key: str, limit: int):
        if limit <= 0:
            yield
            return
        sem = self._get_sem(key, limit)
        async with sem:
            yield


class PipelineAdmissionGate:
    def __init__(self, limit: int) -> None:
        self._sem = asyncio.Semaphore(max(1, limit))

    @asynccontextmanager
    async def slot(self):
        async with self._sem:
            yield


provider_gate = ProviderConcurrencyGate()
pipeline_admission_gate = PipelineAdmissionGate(settings.max_concurrent_pipelines)
