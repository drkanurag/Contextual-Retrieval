"""Permission- and version-aware caching abstraction (Memory LRU/TTL + bounded Redis)."""

from __future__ import annotations

import json
import logging
import threading
import time
from collections import OrderedDict
from typing import Any, Protocol

_cache_logger = logging.getLogger(__name__)


class CacheBackend(Protocol):
    def get(self, key: str) -> Any | None: ...
    def set(self, key: str, value: Any, ttl_seconds: int = 300) -> None: ...
    def delete(self, key: str) -> None: ...
    def invalidate_prefix(self, prefix: str) -> int: ...
    def invalidate_tenant(self, tenant_id: str) -> int: ...
    def stats(self) -> dict[str, Any]: ...


class MemoryTTLCache:
    """Thread-safe bounded LRU + TTL cache with tenant/prefix invalidation."""

    def __init__(self, max_size: int = 2048, default_ttl_seconds: int = 300) -> None:
        self.max_size = max_size
        self.default_ttl_seconds = default_ttl_seconds
        self._store: OrderedDict[str, tuple[float, Any]] = OrderedDict()
        self._lock = threading.RLock()
        self._hits = 0
        self._misses = 0
        self._evictions = 0

    def get(self, key: str) -> Any | None:
        now = time.monotonic()
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                self._misses += 1
                return None
            expires_at, value = entry
            if expires_at <= now:
                del self._store[key]
                self._misses += 1
                return None
            self._store.move_to_end(key)
            self._hits += 1
            return value

    def set(self, key: str, value: Any, ttl_seconds: int | None = None) -> None:
        ttl = self.default_ttl_seconds if ttl_seconds is None else max(1, ttl_seconds)
        expires_at = time.monotonic() + ttl
        with self._lock:
            if key in self._store:
                self._store.move_to_end(key)
            self._store[key] = (expires_at, value)
            while len(self._store) > self.max_size:
                self._store.popitem(last=False)
                self._evictions += 1

    def delete(self, key: str) -> None:
        with self._lock:
            self._store.pop(key, None)

    def invalidate_prefix(self, prefix: str) -> int:
        with self._lock:
            to_delete = [k for k in self._store if k.startswith(prefix)]
            for k in to_delete:
                del self._store[k]
            return len(to_delete)

    def invalidate_tenant(self, tenant_id: str) -> int:
        marker = f":t:{tenant_id}:"
        with self._lock:
            to_delete = [k for k in self._store if marker in k]
            for k in to_delete:
                del self._store[k]
            return len(to_delete)

    def clear(self) -> None:
        with self._lock:
            self._store.clear()

    def stats(self) -> dict[str, Any]:
        with self._lock:
            total = self._hits + self._misses
            return {
                "backend": "memory",
                "entries": len(self._store),
                "max_size": self.max_size,
                "hits": self._hits,
                "misses": self._misses,
                "evictions": self._evictions,
                "hit_rate": round(self._hits / total, 4) if total else 0.0,
            }


class RedisCacheAdapter:
    """Bounded Redis cache using versioned tenant namespaces and batched SCAN deletes."""

    def __init__(self, redis_url: str, default_ttl_seconds: int = 300) -> None:
        import redis  # type: ignore[import-not-found]

        self._client = redis.Redis.from_url(
            redis_url, decode_responses=True, socket_connect_timeout=2.0, socket_timeout=2.0
        )
        self.default_ttl_seconds = default_ttl_seconds
        self._hits = 0
        self._misses = 0

    def get(self, key: str) -> Any | None:
        raw = self._client.get(key)
        if raw is None:
            self._misses += 1
            return None
        if not isinstance(raw, (str, bytes, bytearray)):
            raise TypeError(f"Unexpected Redis GET response type: {type(raw).__name__}")
        try:
            value = json.loads(raw)
        except json.JSONDecodeError:
            _cache_logger.warning("Corrupted JSON entry evicted from Redis cache.")
            self.delete(key)
            self._misses += 1
            return None
        self._hits += 1
        return value

    def set(self, key: str, value: Any, ttl_seconds: int | None = None) -> None:
        ttl = self.default_ttl_seconds if ttl_seconds is None else max(1, ttl_seconds)
        self._client.setex(key, ttl, json.dumps(value, default=str))

    def delete(self, key: str) -> None:
        self._client.delete(key)

    def _delete_batch(self, keys: list[str]) -> int:
        if not keys:
            return 0
        deleted_count = self._client.delete(*keys)
        if not isinstance(deleted_count, int):
            raise TypeError(f"Unexpected Redis DELETE response type: {type(deleted_count).__name__}")
        return deleted_count

    def _delete_pattern_batched(self, pattern: str, batch_size: int = 200) -> int:
        deleted = 0
        batch: list[str] = []
        for key in self._client.scan_iter(match=pattern, count=batch_size):
            batch.append(str(key))
            if len(batch) >= batch_size:
                deleted += self._delete_batch(batch)
                batch.clear()
        if batch:
            deleted += self._delete_batch(batch)
        return deleted

    def invalidate_prefix(self, prefix: str) -> int:
        return self._delete_pattern_batched(f"{prefix}*")

    def invalidate_tenant(self, tenant_id: str) -> int:
        return self._delete_pattern_batched(f"*:t:{tenant_id}:*")

    def stats(self) -> dict[str, Any]:
        total = self._hits + self._misses
        return {
            "backend": "redis",
            "hits": self._hits,
            "misses": self._misses,
            "hit_rate": round(self._hits / total, 4) if total else 0.0,
        }


_cache_instance: CacheBackend | None = None


def get_cache(backend: str = "memory", redis_url: str = "", default_ttl: int = 300) -> CacheBackend:
    global _cache_instance
    if _cache_instance is not None:
        return _cache_instance
    if backend == "redis" and redis_url:
        _cache_instance = RedisCacheAdapter(redis_url, default_ttl_seconds=default_ttl)
        return _cache_instance
    _cache_instance = MemoryTTLCache(default_ttl_seconds=default_ttl)
    return _cache_instance


def reset_cache() -> None:
    global _cache_instance
    _cache_instance = None
