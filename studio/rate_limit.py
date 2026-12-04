from __future__ import annotations

import threading
import time


class AttemptLimiter:
    """In-memory window for the single Studio worker. It is not shared across processes."""

    def __init__(self, limit: int, window_seconds: int):
        self.limit = limit
        self.window = window_seconds
        self._hits: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def too_many(self, key: str) -> bool:
        now = time.monotonic()
        with self._lock:
            recent = [item for item in self._hits.get(key, []) if now - item < self.window]
            self._hits[key] = recent
            return len(recent) >= self.limit

    def record(self, key: str) -> None:
        now = time.monotonic()
        with self._lock:
            recent = [item for item in self._hits.get(key, []) if now - item < self.window]
            recent.append(now)
            self._hits[key] = recent

    def clear(self, key: str) -> None:
        with self._lock:
            self._hits.pop(key, None)
