"""Core per-request event bus decoupling pipeline nodes from the HTTP gateway plugin.

Endpoint plugins bind a listener for a request_id while handling a request. Nodes
(executor, STT/TTS providers, utility plugins) emit events by request_id without
importing the endpoint plugin or knowing how events are transported (SSE, etc.).
"""
from __future__ import annotations

import logging
from typing import Awaitable, Callable, Dict, Optional

logger = logging.getLogger(__name__)

StageListener = Callable[[str], Awaitable[None]]
TranscriptListener = Callable[[str, str], Awaitable[None]]


class StreamEventBus:
    def __init__(self) -> None:
        self._stage_listeners: Dict[str, StageListener] = {}
        self._transcript_listeners: Dict[str, TranscriptListener] = {}

    def bind(
        self,
        request_id: str,
        *,
        on_stage: Optional[StageListener] = None,
        on_transcript: Optional[TranscriptListener] = None,
    ) -> None:
        rid = (request_id or "").strip()
        if not rid:
            return
        if on_stage is not None:
            self._stage_listeners[rid] = on_stage
        if on_transcript is not None:
            self._transcript_listeners[rid] = on_transcript

    def unbind(self, request_id: str) -> None:
        rid = (request_id or "").strip()
        if not rid:
            return
        self._stage_listeners.pop(rid, None)
        self._transcript_listeners.pop(rid, None)

    async def emit_stage(self, request_id: str, stage: str) -> None:
        rid = (request_id or "").strip()
        if not rid or not stage:
            return
        listener = self._stage_listeners.get(rid)
        if listener is None:
            return
        try:
            await listener(stage)
        except Exception as exc:
            logger.debug("Stage listener failed for request %s: %s", rid, exc)

    async def emit_user_transcript(self, request_id: str, text: str, language: str = "auto") -> None:
        rid = (request_id or "").strip()
        clean = (text or "").strip()
        if not rid or not clean:
            return
        listener = self._transcript_listeners.get(rid)
        if listener is None:
            return
        try:
            await listener(clean, language or "auto")
        except Exception as exc:
            logger.debug("Transcript listener failed for request %s: %s", rid, exc)

    def reset(self) -> None:
        self._stage_listeners.clear()
        self._transcript_listeners.clear()


stream_event_bus = StreamEventBus()
