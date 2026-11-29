"""Small TTL cache used by the cost-control layers.

Caching is deliberately explicit: every shared cache has a bounded size, a TTL,
and an ``invalidate``/``clear`` path so stale results cannot silently survive a
catalog change. Caching is disabled with ``CACHE_ENABLED=false``.
"""
from __future__ import annotations

import copy
import hashlib
import json
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional, Tuple

from src.config import settings


def make_cache_key(*parts: Any) -> str:
    """Return a stable hash for cache parts, including pydantic models."""
    serialized = json.dumps(parts, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


@dataclass
class _Entry:
    value: Any
    expires_at: float


class TTLCache:
    """Bounded, thread-safe TTL cache returning defensive copies."""

    def __init__(self, ttl_seconds: float, max_entries: int = 256):
        self.ttl_seconds = max(0.0, float(ttl_seconds))
        self.max_entries = max(1, int(max_entries))
        self._entries: Dict[str, _Entry] = {}
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0

    @property
    def enabled(self) -> bool:
        return bool(settings.cache_enabled)

    def _purge_expired(self, now: Optional[float] = None) -> None:
        now = time.monotonic() if now is None else now
        expired = [key for key, entry in self._entries.items() if entry.expires_at <= now]
        for key in expired:
            self._entries.pop(key, None)

    def get(self, key: str) -> Optional[Any]:
        if not self.enabled:
            return None
        with self._lock:
            now = time.monotonic()
            entry = self._entries.get(key)
            if entry is None or entry.expires_at <= now:
                self._entries.pop(key, None)
                self.misses += 1
                return None
            self.hits += 1
            return copy.deepcopy(entry.value)

    def set(self, key: str, value: Any, ttl_seconds: Optional[float] = None) -> None:
        if not self.enabled:
            return
        ttl = self.ttl_seconds if ttl_seconds is None else max(0.0, float(ttl_seconds))
        if ttl <= 0:
            return
        with self._lock:
            now = time.monotonic()
            self._purge_expired(now)
            self._entries[key] = _Entry(copy.deepcopy(value), now + ttl)
            while len(self._entries) > self.max_entries:
                oldest_key = min(self._entries, key=lambda item: self._entries[item].expires_at)
                self._entries.pop(oldest_key, None)

    def get_or_compute(self, key: str, factory: Callable[[], Any]) -> Any:
        cached = self.get(key)
        if cached is not None:
            return cached
        value = factory()
        self.set(key, value)
        return value

    def invalidate(self, key: str) -> None:
        with self._lock:
            self._entries.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "entries": len(self._entries),
                "hits": self.hits,
                "misses": self.misses,
                "ttl_seconds": self.ttl_seconds,
            }


# Layer 6: shared caches. Import sites use these singletons so invalidation is
# centralised rather than scattered across agent instances.
response_cache = TTLCache(settings.response_cache_ttl_seconds, settings.response_cache_max_entries)
retrieval_cache = TTLCache(settings.retrieval_cache_ttl_seconds, settings.retrieval_cache_max_entries)
embedding_cache = TTLCache(3600, settings.embedding_cache_max_entries)
tool_cache = TTLCache(settings.tool_cache_ttl_seconds, settings.tool_cache_max_entries)


def clear_pipeline_caches() -> None:
    """Invalidate every cache that can depend on catalog or tool state."""
    response_cache.clear()
    retrieval_cache.clear()
    embedding_cache.clear()
    tool_cache.clear()


def cache_summary() -> Dict[str, Dict[str, Any]]:
    """Return cache counters for diagnostics and tests."""
    return {
        "response": response_cache.stats(),
        "retrieval": retrieval_cache.stats(),
        "embedding": embedding_cache.stats(),
        "tool": tool_cache.stats(),
    }
