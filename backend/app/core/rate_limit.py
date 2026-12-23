"""Lightweight in-memory sliding-window rate limiter with bounded memory."""
from __future__ import annotations

import threading
import time
from collections import deque
from typing import Deque, Dict, Sequence, Tuple

from fastapi import Request


class _WindowState:
    """Sliding window that uses exact timestamps for short windows and 60s sub-buckets for long windows.

    This guarantees O(1) bounded memory (at most 1,440 buckets for a 24h window) even when
    daily limits are set to millions of requests, and stores its own `window_seconds` so
    cleanup never evicts long-window entries using a short-window cutoff.
    """

    __slots__ = ("window_seconds", "bucket_seconds", "entries", "total")

    def __init__(self, window_seconds: int) -> None:
        self.window_seconds = max(1, int(window_seconds))
        # Exact timestamps for windows <= 120s; 60s sub-buckets for multi-hour/daily windows
        self.bucket_seconds = 0 if self.window_seconds <= 120 else 60
        # Entries are either float timestamps (bucket_seconds == 0) or [bucket_ts, count]
        self.entries: Deque = deque()
        self.total: int = 0

    def prune(self, now: float) -> None:
        cutoff = now - self.window_seconds
        if self.bucket_seconds == 0:
            while self.entries and self.entries[0] <= cutoff:
                self.entries.popleft()
            self.total = len(self.entries)
        else:
            cutoff_bucket = int(cutoff // self.bucket_seconds)
            while self.entries and self.entries[0][0] <= cutoff_bucket:
                _, cnt = self.entries.popleft()
                self.total -= cnt
            if self.total < 0:
                self.total = 0

    def is_stale(self, now: float) -> bool:
        self.prune(now)
        return self.total == 0

    def would_allow(self, limit: int, now: float) -> Tuple[bool, int]:
        self.prune(now)
        if self.total >= limit:
            if self.bucket_seconds == 0:
                oldest = self.entries[0]
            else:
                oldest = self.entries[0][0] * self.bucket_seconds
            retry_after = max(1, int(self.window_seconds - (now - oldest)) + 1)
            return False, retry_after
        return True, 0

    def record(self, now: float) -> None:
        if self.bucket_seconds == 0:
            self.entries.append(now)
            self.total += 1
        else:
            b = int(now // self.bucket_seconds)
            if self.entries and self.entries[-1][0] == b:
                self.entries[-1][1] += 1
            else:
                self.entries.append([b, 1])
            self.total += 1


class SlidingWindowRateLimiter:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._hits: Dict[Tuple[str, str], _WindowState] = {}

    def _cleanup_if_needed(self, now: float) -> None:
        if len(self._hits) > 10_000:
            stale = [k for k, st in self._hits.items() if st.is_stale(now)]
            for k in stale:
                self._hits.pop(k, None)

    def check(self, bucket: str, key: str, limit: int, window_seconds: int = 60) -> Tuple[bool, int]:
        """Check and record a single limit. Returns (allowed, retry_after_seconds)."""
        allowed, retry_after, _ = self.check_many([(bucket, key, limit, window_seconds)])
        return allowed, retry_after

    def check_many(
        self,
        checks: Sequence[Tuple[str, str, int, int]],
    ) -> Tuple[bool, int, str]:
        """Atomically check multiple (bucket, key, limit, window_seconds) rules.

        Only records hits if ALL active rules pass, preventing a rejected daily-limit
        request from consuming per-minute quota. Returns (allowed, retry_after, failed_bucket).
        """
        active = [(b, k, lim, win) for (b, k, lim, win) in checks if lim > 0]
        if not active:
            return True, 0, ""

        now = time.monotonic()
        with self._lock:
            states = []
            for bucket, key, limit, window_seconds in active:
                composite = (bucket, key)
                st = self._hits.get(composite)
                if st is None or st.window_seconds != max(1, int(window_seconds)):
                    st = _WindowState(window_seconds)
                    self._hits[composite] = st
                ok, retry_after = st.would_allow(limit, now)
                if not ok:
                    return False, retry_after, bucket
                states.append(st)

            for st in states:
                st.record(now)
            self._cleanup_if_needed(now)
            return True, 0, ""

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


rate_limiter = SlidingWindowRateLimiter()


def get_client_ip(request: Request) -> str:
    """Best-effort client IP.

    `X-Forwarded-For` is deliberately NOT trusted: its left-most entry is attacker-controlled.
    `X-Real-IP` is honored only when the direct TCP peer is a configured trusted reverse proxy
    (`OPENPIPE_TRUSTED_PROXIES`), so direct clients cannot spoof their IP for rate limiting.
    The bundled Nginx overwrites `X-Real-IP` with the real TCP peer address.
    """
    peer = request.client.host if request.client else ""
    from app.core.security import is_trusted_proxy_address

    if is_trusted_proxy_address(peer):
        xri = (request.headers.get("x-real-ip") or "").strip()
        if xri:
            return xri
    if peer:
        return peer
    return "unknown"
