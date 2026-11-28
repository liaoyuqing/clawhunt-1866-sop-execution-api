"""Tiny cache abstraction: Redis when ``SOPDASH_REDIS_URL`` is set, else memory.

The panel is read heavy and the underlying SOP tables only change when a to-do
is touched, so an aggregate is cached for ``SOPDASH_CACHE_TTL_SECONDS``. The
cache key embeds every input that can change a figure (site, period, template,
as_of, in-flight switch), otherwise two different panels would collide.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import threading
import time
from collections.abc import Mapping
from typing import Any, Protocol


class CacheBackend(Protocol):
    name: str

    def get(self, key: str) -> Any | None: ...

    def set(self, key: str, value: Any, ttl_seconds: int) -> None: ...

    def delete(self, key: str) -> None: ...

    def clear(self) -> None: ...


class InMemoryCache:
    """Process local TTL cache; used when no Redis URL is configured."""

    name = "memory"

    def __init__(self, clock=time.monotonic) -> None:
        self._data: dict[str, tuple[float, Any]] = {}
        self._lock = threading.Lock()
        self._clock = clock
        self.hits = 0
        self.misses = 0

    def get(self, key: str) -> Any | None:
        with self._lock:
            entry = self._data.get(key)
            if entry is None:
                self.misses += 1
                return None
            expires_at, value = entry
            if expires_at <= self._clock():
                self._data.pop(key, None)
                self.misses += 1
                return None
            self.hits += 1
            return value

    def set(self, key: str, value: Any, ttl_seconds: int) -> None:
        with self._lock:
            self._data[key] = (self._clock() + max(ttl_seconds, 0), value)

    def delete(self, key: str) -> None:
        with self._lock:
            self._data.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._data.clear()


class RedisCache:
    """Redis backed cache, JSON payloads with an explicit TTL."""

    name = "redis"

    def __init__(self, url: str, prefix: str = "sopdash:", client: Any | None = None) -> None:
        if client is None:
            import redis  # imported lazily so tests never need the package

            client = redis.Redis.from_url(url, decode_responses=True, socket_connect_timeout=3)
        self._client = client
        self._prefix = prefix

    def _key(self, key: str) -> str:
        return f"{self._prefix}{key}"

    def get(self, key: str) -> Any | None:
        raw = self._client.get(self._key(key))
        if raw is None:
            return None
        return json.loads(raw)

    def set(self, key: str, value: Any, ttl_seconds: int) -> None:
        self._client.set(self._key(key), json.dumps(value, ensure_ascii=False), ex=max(ttl_seconds, 1))

    def delete(self, key: str) -> None:
        self._client.delete(self._key(key))

    def clear(self) -> None:
        for key in self._client.scan_iter(f"{self._prefix}*"):
            self._client.delete(key)


def build_cache(redis_url: str, ttl_seconds: int = 60) -> CacheBackend:
    if redis_url:
        return RedisCache(redis_url)
    return InMemoryCache()


def cache_key(params: Mapping[str, Any], salt: str = "") -> str:
    """Deterministic, keyed key over every figure-changing input.

    The digest is an HMAC keyed with a server-side salt (env SOPDASH_CACHE_KEY_SALT,
    falling back to the auth secret) rather than a bare SHA-256. An unkeyed hash of
    the request parameters would let anyone holding a cache key brute-force the
    tenant/period inputs behind it and would expose the parameter structure.
    """
    payload = json.dumps(dict(sorted(params.items())), sort_keys=True, default=str)
    if salt:
        digest = hmac.new(salt.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()[:32]
    else:
        digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]
    return f"sop-execution:{digest}"
