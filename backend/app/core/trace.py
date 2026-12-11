"""Lightweight per-run execution trace collector for Playground & Runs inspection."""
from __future__ import annotations

import time
import uuid
from collections import deque
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any, Deque, Dict, List, Optional

from app.core.settings import settings

_current_trace: ContextVar[Optional["RunTrace"]] = ContextVar("openpipe_run_trace", default=None)


class RunTrace:
    """Collects ordered execution steps, timings, RAG hits, failover events, and usage."""

    def __init__(
        self,
        *,
        run_id: Optional[str] = None,
        pipeline_id: str = "",
        pipeline_name: str = "",
        model_slug: str = "",
        session_id: str = "",
    ):
        self.run_id: str = run_id or str(uuid.uuid4())
        self.pipeline_id: str = pipeline_id
        self.pipeline_name: str = pipeline_name
        self.model_slug: str = model_slug
        self.session_id: str = session_id
        self.started_at: str = datetime.now(timezone.utc).isoformat()
        self._t0: float = time.perf_counter()
        self.total_ms: float = 0.0
        self.status: str = "running"
        self.failover_used: bool = False
        self.usage: Dict[str, Any] = {}
        self.steps: List[Dict[str, Any]] = []
        self.error: Optional[str] = None

    def add_step(
        self,
        *,
        node_id: str,
        node_type: str,
        node_name: str = "",
        input_port: Optional[str] = None,
        output_ports: Optional[List[str]] = None,
        duration_ms: float = 0.0,
        status: str = "ok",
        summary: str = "",
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.steps.append(
            {
                "node_id": node_id,
                "node_type": node_type,
                "node_name": node_name or node_type,
                "input_port": input_port,
                "output_ports": output_ports or [],
                "duration_ms": round(duration_ms, 1),
                "status": status,
                "summary": summary,
                "details": details or {},
            }
        )

    def note_failover(self, primary: str, failover: str, reason: str) -> None:
        self.failover_used = True
        self.steps.append(
            {
                "node_id": "_failover",
                "node_type": "failover",
                "node_name": "Provider Failover",
                "input_port": None,
                "output_ports": [],
                "duration_ms": 0.0,
                "status": "warning",
                "summary": f"Switched {primary} → {failover}: {reason[:160]}",
                "details": {"primary": primary, "failover": failover, "reason": reason[:300]},
            }
        )

    def finish(self, *, status: str = "ok", error: Optional[str] = None) -> None:
        self.total_ms = round((time.perf_counter() - self._t0) * 1000.0, 1)
        self.status = status
        if error:
            self.error = error

    def to_dict(self) -> Dict[str, Any]:
        return {
            "run_id": self.run_id,
            "pipeline_id": self.pipeline_id,
            "pipeline_name": self.pipeline_name,
            "model_slug": self.model_slug,
            "session_id": self.session_id,
            "started_at": self.started_at,
            "total_ms": self.total_ms if self.total_ms else round((time.perf_counter() - self._t0) * 1000.0, 1),
            "status": self.status,
            "failover_used": self.failover_used,
            "usage": self.usage,
            "error": self.error,
            "steps": list(self.steps),
        }


class TraceStore:
    """Thread/async-safe in-memory ring buffer of recent RunTrace objects."""

    def __init__(self, maxlen: int = 200):
        self._order: Deque[str] = deque(maxlen=maxlen)
        self._by_id: Dict[str, RunTrace] = {}

    def register(self, trace: RunTrace) -> None:
        if len(self._order) == self._order.maxlen and self._order:
            evicted = self._order[0]
            self._by_id.pop(evicted, None)
        self._order.append(trace.run_id)
        self._by_id[trace.run_id] = trace

    def get(self, run_id: str) -> Optional[RunTrace]:
        return self._by_id.get(run_id)

    def list_recent(self, limit: int = 50) -> List[Dict[str, Any]]:
        ids = list(self._order)[-limit:]
        ids.reverse()
        return [self._by_id[i].to_dict() for i in ids if i in self._by_id]


trace_store = TraceStore(maxlen=settings.trace_ring_buffer_size)


def get_current_trace() -> Optional[RunTrace]:
    return _current_trace.get()


@contextmanager
def trace_scope(trace: Optional[RunTrace]):
    token = _current_trace.set(trace)
    try:
        yield trace
    finally:
        _current_trace.reset(token)
