"""
blocks/rate_limit.py – Thread-safe sliding-window rate limiter & login lockout.

Env configuration (read lazily):
  LOGIN_MAX_ATTEMPTS     max failed attempts before lockout (default 10)
  LOGIN_WINDOW_SECONDS   window for counting failures (default 600 = 10 min)
  LOGIN_LOCKOUT_SECONDS  lockout duration after limit hit (default 900 = 15 min)
"""

from __future__ import annotations

import os
import threading
import time
from collections import defaultdict, deque


class RateLimiter:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._buckets: dict[tuple[str, str], deque[float]] = defaultdict(deque)
        self._locks: dict[tuple[str, str], float] = {}

    def reset(self, bucket: str | None = None) -> None:
        with self._lock:
            if bucket is None:
                self._buckets.clear()
                self._locks.clear()
            else:
                for k in [k for k in self._buckets if k[0] == bucket]:
                    del self._buckets[k]
                for k in [k for k in self._locks if k[0] == bucket]:
                    del self._locks[k]

    def allow(self, bucket: str, key: str, *, limit: int, window_seconds: int) -> tuple[bool, int]:
        """Consume one slot if within limit. Returns (allowed, retry_after_seconds)."""
        bkey = (bucket, (key or "unknown").strip().lower() or "unknown")
        now = time.monotonic()
        with self._lock:
            q = self._buckets[bkey]
            while q and (now - q[0]) > window_seconds:
                q.popleft()
            if len(q) >= limit:
                retry = max(1, int(window_seconds - (now - q[0])) + 1)
                return False, retry
            q.append(now)
            return True, 0

    def is_locked(self, bucket: str, key: str) -> int:
        bkey = (bucket, (key or "unknown").strip().lower() or "unknown")
        now = time.monotonic()
        with self._lock:
            until = self._locks.get(bkey, 0.0)
            if until > now:
                return max(1, int(until - now) + 1)
            self._locks.pop(bkey, None)
            return 0

    def record_failure(
        self,
        bucket: str,
        key: str,
        *,
        max_attempts: int,
        window_seconds: int,
        lockout_seconds: int,
    ) -> int:
        """Record a failure; returns lockout duration in seconds if newly locked, else 0."""
        bkey = (bucket, (key or "unknown").strip().lower() or "unknown")
        now = time.monotonic()
        with self._lock:
            q = self._buckets[bkey]
            while q and (now - q[0]) > window_seconds:
                q.popleft()
            q.append(now)
            if len(q) >= max_attempts:
                self._locks[bkey] = now + lockout_seconds
                return lockout_seconds
            return 0

    def clear_key(self, bucket: str, key: str) -> None:
        bkey = (bucket, (key or "unknown").strip().lower() or "unknown")
        with self._lock:
            self._buckets.pop(bkey, None)
            self._locks.pop(bkey, None)


limiter = RateLimiter()


def _env_int(name: str, default: int) -> int:
    try:
        return max(1, int(os.environ.get(name, str(default))))
    except ValueError:
        return default


def client_ip(request) -> str:
    if hasattr(request, "header"):
        xff = request.header("X-Forwarded-For", "").split(",")[0].strip()
        if xff:
            return xff
        real_ip = request.header("X-Real-IP", "").strip()
        if real_ip:
            return real_ip
    return "local"


def check_login_lockout(ip: str, identifier: str) -> int:
    """Return remaining lockout seconds if IP or account is locked, else 0."""
    return max(
        limiter.is_locked("login_ip", ip),
        limiter.is_locked("login_id", identifier),
    )


def record_login_failure(ip: str, identifier: str) -> int:
    max_att = _env_int("LOGIN_MAX_ATTEMPTS", 10)
    win = _env_int("LOGIN_WINDOW_SECONDS", 600)
    lock = _env_int("LOGIN_LOCKOUT_SECONDS", 900)
    r1 = limiter.record_failure("login_ip", ip, max_attempts=max_att, window_seconds=win, lockout_seconds=lock)
    r2 = limiter.record_failure("login_id", identifier, max_attempts=max_att, window_seconds=win, lockout_seconds=lock)
    return max(r1, r2)


def clear_login_failures(ip: str, identifier: str) -> None:
    limiter.clear_key("login_ip", ip)
    limiter.clear_key("login_id", identifier)
