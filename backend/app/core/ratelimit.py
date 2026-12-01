"""Per-user sliding-window rate limiter (in-process). The repository had no rate-limiting infrastructure, so this is minimal:
limits are per worker process; run behind a shared limiter (e.g. at the reverse proxy) if you scale to several workers."""
from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from typing import Callable


class SlidingWindowLimiter:
    def __init__(self, clock: Callable[[], float] = time.monotonic, max_keys: int = 10_000):
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock, self._clock, self._max_keys = threading.Lock(), clock, max_keys

    def check(self, key: str, limit: int, window: float = 60.0) -> float | None:
        """Record a request. Returns None if allowed, else the number of seconds until the oldest hit leaves the window."""
        if limit <= 0:
            return None
        now = self._clock()
        with self._lock:
            if len(self._hits) > self._max_keys:                      # bound memory: drop idle keys
                for k in [k for k, d in self._hits.items() if not d or now - d[-1] > window]:
                    del self._hits[k]
            q = self._hits[key]
            while q and now - q[0] >= window:
                q.popleft()
            if len(q) >= limit:
                return max(1.0, window - (now - q[0]))
            q.append(now)
            return None

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


chat_limiter = SlidingWindowLimiter()
