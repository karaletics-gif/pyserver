"""
blocks/cache.py – WordPress Object Cache & Transients API for PyServer.

Provides:
  - In-process thread-safe LRU/TTL Object Cache (wp_cache_get/set/add/replace/delete/flush)
  - Optional dropins/object-cache.py loader hook (e.g. Redis/Memcached adapter)
  - DB-backed Transients API (set_transient, get_transient, delete_transient,
    purge_expired_transients) stored in py_options with autoload='no' and mirrored
    in the object cache group 'transient'.
"""

from __future__ import annotations

import importlib.util
import json
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any

from blocks.logger import get_logger

log = get_logger("cache")

_MISSING = object()
_DEFAULT_MAX_ENTRIES = 512
_TRANSIENT_PREFIX = "_transient_"
_TRANSIENT_TIMEOUT_PREFIX = "_transient_timeout_"


class MemoryCacheBackend:
    """Thread-safe in-process LRU + TTL object cache backend."""

    name = "memory"

    def __init__(self, max_entries: int = _DEFAULT_MAX_ENTRIES) -> None:
        self._max_entries = max(32, int(max_entries))
        self._lock = threading.RLock()
        self._store: OrderedDict[tuple[str, str], tuple[Any, float | None]] = OrderedDict()
        self._hits = 0
        self._misses = 0
        self._sets = 0
        self._deletes = 0

    def _expired(self, expires_at: float | None, now: float) -> bool:
        return expires_at is not None and expires_at <= now

    def get(self, key: str, group: str = "default", default: Any = None) -> Any:
        ck = (group, key)
        now = time.time()
        with self._lock:
            item = self._store.get(ck)
            if item is None:
                self._misses += 1
                return default
            val, exp = item
            if self._expired(exp, now):
                del self._store[ck]
                self._misses += 1
                return default
            self._store.move_to_end(ck)
            self._hits += 1
            return val

    def set(self, key: str, value: Any, group: str = "default", ttl: int = 0) -> bool:
        ck = (group, key)
        exp = (time.time() + int(ttl)) if ttl and int(ttl) > 0 else None
        with self._lock:
            self._store[ck] = (value, exp)
            self._store.move_to_end(ck)
            self._sets += 1
            while len(self._store) > self._max_entries:
                self._store.popitem(last=False)
        return True

    def add(self, key: str, value: Any, group: str = "default", ttl: int = 0) -> bool:
        with self._lock:
            if self.get(key, group, default=_MISSING) is not _MISSING:
                return False
            return self.set(key, value, group, ttl)

    def replace(self, key: str, value: Any, group: str = "default", ttl: int = 0) -> bool:
        with self._lock:
            if self.get(key, group, default=_MISSING) is _MISSING:
                return False
            return self.set(key, value, group, ttl)

    def delete(self, key: str, group: str = "default") -> bool:
        ck = (group, key)
        with self._lock:
            if ck in self._store:
                del self._store[ck]
                self._deletes += 1
                return True
            return False

    def flush(self, group: str | None = None) -> int:
        with self._lock:
            if group is None:
                n = len(self._store)
                self._store.clear()
                return n
            keys = [k for k in self._store if k[0] == group]
            for k in keys:
                del self._store[k]
            return len(keys)

    def stats(self) -> dict[str, Any]:
        with self._lock:
            return {
                "backend": self.name,
                "entries": len(self._store),
                "max_entries": self._max_entries,
                "hits": self._hits,
                "misses": self._misses,
                "sets": self._sets,
                "deletes": self._deletes,
            }


_backend: Any = MemoryCacheBackend()
_dropin_loaded = False


def get_cache_backend() -> Any:
    return _backend


def set_cache_backend(backend: Any) -> None:
    """Replace the active object cache backend (used by drop-ins/tests)."""
    global _backend
    _backend = backend


def reset_cache_backend() -> None:
    """Restore the default in-process memory backend."""
    global _backend, _dropin_loaded
    _backend = MemoryCacheBackend()
    _dropin_loaded = False


def load_object_cache_dropin(dropins_dir: str | Path | None) -> bool:
    """
    Attempt to load dropins/object-cache.py if present.

    The drop-in may define get_backend() returning an object implementing
    get(key, group, default), set(key, value, group, ttl), delete(key, group),
    flush(group=None), and optionally add/replace/stats.
    """
    global _dropin_loaded
    if not dropins_dir:
        return False
    dropin = Path(dropins_dir) / "object-cache.py"
    if not dropin.is_file():
        return False
    try:
        spec = importlib.util.spec_from_file_location("pyserver_dropin_object_cache", str(dropin))
        if spec is None or spec.loader is None:
            return False
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        if hasattr(mod, "get_backend"):
            candidate = mod.get_backend()
            if candidate is not None:
                set_cache_backend(candidate)
                _dropin_loaded = True
                log.info(f"Loaded object-cache drop-in: {getattr(candidate, 'name', 'custom')}")
                return True
    except Exception as exc:
        log.error(f"object-cache.py drop-in failed (falling back to memory): {exc}")
    return False


# ── WordPress-style Object Cache API ─────────────────────────────────────────

def wp_cache_get(key: str, group: str = "default", default: Any = None) -> Any:
    return _backend.get(key, group=group, default=default)


def wp_cache_set(key: str, value: Any, group: str = "default", ttl: int = 0) -> bool:
    return bool(_backend.set(key, value, group=group, ttl=ttl))


def wp_cache_add(key: str, value: Any, group: str = "default", ttl: int = 0) -> bool:
    if hasattr(_backend, "add"):
        return bool(_backend.add(key, value, group=group, ttl=ttl))
    if _backend.get(key, group=group, default=_MISSING) is not _MISSING:
        return False
    return bool(_backend.set(key, value, group=group, ttl=ttl))


def wp_cache_replace(key: str, value: Any, group: str = "default", ttl: int = 0) -> bool:
    if hasattr(_backend, "replace"):
        return bool(_backend.replace(key, value, group=group, ttl=ttl))
    if _backend.get(key, group=group, default=_MISSING) is _MISSING:
        return False
    return bool(_backend.set(key, value, group=group, ttl=ttl))


def wp_cache_delete(key: str, group: str = "default") -> bool:
    return bool(_backend.delete(key, group=group))


def wp_cache_flush(group: str | None = None) -> int:
    return int(_backend.flush(group=group) or 0)


def wp_cache_stats() -> dict[str, Any]:
    if hasattr(_backend, "stats"):
        return dict(_backend.stats())
    return {"backend": getattr(_backend, "name", type(_backend).__name__)}


# ── Transients API (DB-backed in py_options + Object Cache mirror) ───────────

def _validate_transient_name(name: str) -> str:
    clean = (name or "").strip()
    if not clean or len(clean) > 150:
        raise ValueError("Transient name must be 1..150 characters.")
    return clean


def set_transient(name: str, value: Any, expiration: int = 0, *, now: float | None = None) -> bool:
    """Persist a transient value with optional TTL in seconds (0 = never expires)."""
    from cms.settings.model import Setting

    clean = _validate_transient_name(name)
    ttl = max(0, int(expiration or 0))
    now_ts = int(time.time() if now is None else now)
    encoded = json.dumps(value, default=str)

    Setting.set_value(f"{_TRANSIENT_PREFIX}{clean}", encoded, group="transient", autoload="no")
    if ttl > 0:
        Setting.set_value(f"{_TRANSIENT_TIMEOUT_PREFIX}{clean}", str(now_ts + ttl), group="transient", autoload="no")
    else:
        Setting.objects.filter(key=f"{_TRANSIENT_TIMEOUT_PREFIX}{clean}").delete()
        if Setting._cache_conn_id is not None:
            Setting._cache.pop(f"{_TRANSIENT_TIMEOUT_PREFIX}{clean}", None)

    wp_cache_set(clean, value, group="transient", ttl=ttl)
    return True


def get_transient(name: str, default: Any = None, *, now: float | None = None) -> Any:
    """Read a transient value, returning *default* if missing or expired."""
    from cms.settings.model import Setting

    clean = _validate_transient_name(name)
    now_ts = int(time.time() if now is None else now)

    # Check DB timeout first when *now* is explicitly overridden (deterministic tests),
    # otherwise fast-path via object cache.
    if now is None:
        cached = wp_cache_get(clean, group="transient", default=_MISSING)
        if cached is not _MISSING:
            return cached

    t_key = f"{_TRANSIENT_TIMEOUT_PREFIX}{clean}"
    v_key = f"{_TRANSIENT_PREFIX}{clean}"
    raw_timeout = Setting.get_value(t_key)
    if raw_timeout is not None:
        try:
            exp_ts = int(float(raw_timeout))
        except (ValueError, TypeError):
            exp_ts = 0
        if exp_ts <= now_ts:
            delete_transient(clean)
            return default
        remaining = exp_ts - now_ts
    else:
        remaining = 0

    raw_val = Setting.get_value(v_key)
    if raw_val is None:
        return default
    try:
        val = json.loads(raw_val)
    except (ValueError, TypeError):
        val = raw_val
    if now is None:
        wp_cache_set(clean, val, group="transient", ttl=remaining)
    return val


def delete_transient(name: str) -> bool:
    """Delete a transient and its timeout row from both DB and object cache."""
    from cms.settings.model import Setting

    clean = _validate_transient_name(name)
    v_key = f"{_TRANSIENT_PREFIX}{clean}"
    t_key = f"{_TRANSIENT_TIMEOUT_PREFIX}{clean}"
    d1 = Setting.objects.filter(key=v_key).delete()
    d2 = Setting.objects.filter(key=t_key).delete()
    Setting._cache.pop(v_key, None)
    Setting._cache.pop(t_key, None)
    c_del = wp_cache_delete(clean, group="transient")
    return bool(d1 or d2 or c_del)


def purge_expired_transients(*, now: float | None = None) -> int:
    """Remove all expired DB transients (called by cron.purge_transients)."""
    from cms.settings.model import Setting

    now_ts = int(time.time() if now is None else now)
    rows = Setting.objects.filter(group="transient").all()
    expired_names: list[str] = []
    for row in rows:
        if not row.key.startswith(_TRANSIENT_TIMEOUT_PREFIX):
            continue
        try:
            exp_ts = int(float(row.value or 0))
        except (ValueError, TypeError):
            exp_ts = 0
        if exp_ts <= now_ts:
            expired_names.append(row.key[len(_TRANSIENT_TIMEOUT_PREFIX):])
    for name in expired_names:
        delete_transient(name)
    return len(expired_names)


# ── Full-Page Cache Drop-In (advanced-cache.py) & Middleware ─────────────────

_page_cache_ttl: int = 0
_page_cache_dropin_loaded = False
_PAGE_CACHE_SKIP_PREFIXES = (
    "/py-admin", "/admin", "/login", "/py-login", "/logout", "/register",
    "/forgot-password", "/reset-password", "/account/", "/dashboard",
    "/api/", "/wp-json", "/py-cron.py", "/xmlrpc.php", "/posts/new",
)


def set_page_cache_ttl(ttl: int) -> None:
    global _page_cache_ttl
    _page_cache_ttl = max(0, int(ttl))


def get_page_cache_ttl() -> int:
    return _page_cache_ttl


def invalidate_page_cache(*_args, **_kwargs) -> int:
    return wp_cache_flush(group="page_cache")


def load_advanced_cache_dropin(dropins_dir: str | Path | None) -> bool:
    """
    Load optional dropins/advanced-cache.py (or honor PAGE_CACHE_TTL env var).
    A drop-in may define get_page_cache_ttl() -> int.
    """
    import os
    global _page_cache_dropin_loaded
    env_ttl = os.environ.get("PAGE_CACHE_TTL", "")
    if env_ttl:
        try:
            set_page_cache_ttl(int(env_ttl))
        except ValueError:
            pass
    if not dropins_dir:
        return False
    dropin = Path(dropins_dir) / "advanced-cache.py"
    if not dropin.is_file():
        return False
    try:
        spec = importlib.util.spec_from_file_location("pyserver_dropin_advanced_cache", str(dropin))
        if spec is None or spec.loader is None:
            return False
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        if hasattr(mod, "get_page_cache_ttl"):
            set_page_cache_ttl(int(mod.get_page_cache_ttl() or 0))
        _page_cache_dropin_loaded = True
        log.info(f"Loaded advanced-cache drop-in (ttl={_page_cache_ttl}s)")
        return True
    except Exception as exc:
        log.error(f"advanced-cache.py drop-in failed: {exc}")
    return False


def register_page_cache_invalidation(hooks_registry) -> None:
    for hname in ("post.saved", "post.deleted", "customizer.saved", "theme.activated", "plugin.activated", "plugin.deactivated"):
        hooks_registry.add_hook(hname, invalidate_page_cache, priority=90)


class PageCacheMiddleware:
    """Optional anonymous full-page GET HTML cache backed by the active object cache."""

    def __init__(self, inner) -> None:
        self._inner = inner

    @staticmethod
    def _eligible(request) -> bool:
        if _page_cache_ttl <= 0 or request.method != "GET" or request.query_string:
            return False
        if request.path.startswith(_PAGE_CACHE_SKIP_PREFIXES) or request.path.endswith("/edit"):
            return False
        cookie = request.header("Cookie", "") if hasattr(request, "header") else request.headers.get("Cookie", "")
        if "pysess=" in cookie or "pyflash=" in cookie or (request.header("Authorization", "") if hasattr(request, "header") else ""):
            return False
        return True

    def dispatch(self, request):
        if not self._eligible(request):
            return self._inner.dispatch(request)
        from core.response import Response
        cache_key = request.path
        cached = wp_cache_get(cache_key, group="page_cache", default=None)
        if isinstance(cached, dict):
            resp = Response(
                body=cached["body"],
                status=cached["status"],
                content_type=cached["content_type"],
            )
            resp.set_header("X-PyServer-Cache", "HIT")
            return resp
        resp = self._inner.dispatch(request)
        ct = getattr(resp, "content_type", "") or ""
        cc = (getattr(resp, "headers", {}).get("Cache-Control") or "").lower()
        raw_cookies = list(getattr(resp, "_cookies", None) or [])
        has_real_cookies = any(not c.startswith("pyflash=; Max-Age=0") for c in raw_cookies)
        if (
            getattr(resp, "status", 0) == 200
            and "text/html" in ct
            and not has_real_cookies
            and "no-store" not in cc
            and "private" not in cc
            and isinstance(getattr(resp, "body", None), str)
        ):
            wp_cache_set(
                cache_key,
                {"body": resp.body, "status": resp.status, "content_type": ct},
                group="page_cache",
                ttl=_page_cache_ttl,
            )
            resp.set_header("X-PyServer-Cache", "MISS")
        return resp
