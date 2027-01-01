"""
dropins/object-cache.example.py – Optional Redis Object Cache drop-in for PyServer.

To enable:
  1. pip install redis
  2. Set REDIS_URL=redis://127.0.0.1:6379/0 in .env
  3. Copy this file to dropins/object-cache.py
"""

from __future__ import annotations

import json
import os
from typing import Any


class RedisCacheBackend:
    """JSON-serialized Redis backend conforming to blocks.cache's backend protocol."""

    name = "redis"

    def __init__(self, url: str | None = None, *, prefix: str = "pyserver") -> None:
        import redis  # type: ignore
        self._client = redis.Redis.from_url(
            url or os.environ.get("REDIS_URL", "redis://127.0.0.1:6379/0"),
            decode_responses=True,
        )
        self._prefix = prefix.rstrip(":")
        self._hits = 0
        self._misses = 0

    def _key(self, key: str, group: str) -> str:
        return f"{self._prefix}:{group}:{key}"

    def get(self, key: str, group: str = "default", default: Any = None) -> Any:
        raw = self._client.get(self._key(key, group))
        if raw is None:
            self._misses += 1
            return default
        self._hits += 1
        try:
            return json.loads(raw)
        except (ValueError, TypeError):
            return default

    def set(self, key: str, value: Any, group: str = "default", ttl: int = 0) -> bool:
        encoded = json.dumps(value, default=str)
        rk = self._key(key, group)
        if ttl and int(ttl) > 0:
            return bool(self._client.setex(rk, int(ttl), encoded))
        return bool(self._client.set(rk, encoded))

    def add(self, key: str, value: Any, group: str = "default", ttl: int = 0) -> bool:
        encoded = json.dumps(value, default=str)
        ex = int(ttl) if ttl and int(ttl) > 0 else None
        return bool(self._client.set(self._key(key, group), encoded, nx=True, ex=ex))

    def replace(self, key: str, value: Any, group: str = "default", ttl: int = 0) -> bool:
        encoded = json.dumps(value, default=str)
        ex = int(ttl) if ttl and int(ttl) > 0 else None
        return bool(self._client.set(self._key(key, group), encoded, xx=True, ex=ex))

    def delete(self, key: str, group: str = "default") -> bool:
        return bool(self._client.delete(self._key(key, group)))

    def flush(self, group: str | None = None) -> int:
        pattern = f"{self._prefix}:{group}:*" if group else f"{self._prefix}:*"
        keys = list(self._client.scan_iter(match=pattern, count=200))
        return int(self._client.delete(*keys)) if keys else 0

    def stats(self) -> dict[str, Any]:
        return {"backend": self.name, "hits": self._hits, "misses": self._misses}


def get_backend() -> RedisCacheBackend | None:
    try:
        import redis  # noqa: F401
    except ImportError:
        return None
    return RedisCacheBackend()
