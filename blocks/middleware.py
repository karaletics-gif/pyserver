"""
core/middleware.py – request/response middleware classes.

LoggingMiddleware
    Wraps any dispatcher and logs every request with method, path,
    status code, and elapsed time (ms).

Usage
-----
    from core.middleware import LoggingMiddleware
    from modules.auth.middleware import AuthMiddleware

    router = Router()
    stack  = LoggingMiddleware(AuthMiddleware(router))
    server = Server(stack, port=8080)
"""

from __future__ import annotations

import gzip
import hashlib
import time

from blocks.logger import get_logger
from core import config

_log = get_logger("request")

_COMPRESSIBLE_PREFIXES = (
    "text/",
    "application/json",
    "application/xml",
    "application/javascript",
    "application/rss+xml",
    "application/atom+xml",
    "image/svg+xml",
)
_GZIP_MIN_BYTES = 512


def _etag_matches(if_none_match: str, etag: str) -> bool:
    if not if_none_match or not etag:
        return False
    norm = etag.strip()
    if norm.startswith("W/"):
        norm = norm[2:].strip()
    for candidate in if_none_match.split(","):
        tok = candidate.strip()
        if tok == "*":
            return True
        if tok.startswith("W/"):
            tok = tok[2:].strip()
        if tok == norm:
            return True
    return False


def _append_vary(headers: dict[str, str], value: str) -> None:
    existing = headers.get("Vary", "")
    parts = [p.strip() for p in existing.split(",") if p.strip()]
    if value.lower() not in {p.lower() for p in parts}:
        parts.append(value)
    headers["Vary"] = ", ".join(parts)


def _apply_http_cache_and_gzip(request, resp) -> None:
    method = getattr(request, "method", "GET").upper()
    if resp.status != 200 or method not in ("GET", "HEAD"):
        return
    if getattr(resp, "_cookies", None):
        return
    cc = resp.headers.get("Cache-Control", "").lower()
    if "no-store" in cc:
        return

    body_bytes = resp._raw_bytes if resp._raw_bytes is not None else resp.body.encode("utf-8")
    if not body_bytes:
        return

    # Auto-generate a weak ETag for anonymous read responses (or when route omits one).
    is_authed = getattr(request, "user", None) is not None
    if "ETag" not in resp.headers and not is_authed and "private" not in cc:
        digest = hashlib.sha256(body_bytes).hexdigest()[:16]
        resp.headers["ETag"] = f'W/"{digest}"'

    etag = resp.headers.get("ETag")
    inm = request.header("If-None-Match") if hasattr(request, "header") else request.headers.get("If-None-Match", "")
    if etag and inm and _etag_matches(inm, etag):
        resp.status = 304
        resp.body = ""
        resp._raw_bytes = b""
        return

    # Optional gzip compression for compressible text/JSON/XML payloads.
    if (
        config.ENABLE_GZIP
        and method == "GET"
        and "Content-Encoding" not in resp.headers
        and len(body_bytes) >= _GZIP_MIN_BYTES
    ):
        ctype = (resp.content_type or "").lower().split(";", 1)[0].strip()
        if any(ctype.startswith(p) for p in _COMPRESSIBLE_PREFIXES):
            _append_vary(resp.headers, "Accept-Encoding")
            ae = (request.header("Accept-Encoding") if hasattr(request, "header") else request.headers.get("Accept-Encoding", "")).lower()
            if "gzip" in ae:
                compressed = gzip.compress(body_bytes, compresslevel=5)
                if len(compressed) < len(body_bytes):
                    resp._raw_bytes = compressed
                    resp.body = ""
                    resp.headers["Content-Encoding"] = "gzip"


class LoggingMiddleware:
    """
    Wraps any object with a .dispatch(request) method.

    Logs every request as:
      HH:MM:SS INFO  request: GET /path → 200  [12.3ms]
    """

    def __init__(self, inner) -> None:
        self._inner = inner

    def dispatch(self, request):
        t0   = time.monotonic()
        resp = self._inner.dispatch(request)
        ms   = (time.monotonic() - t0) * 1000
        # Default hardening headers (routes may override explicitly)
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        resp.headers.setdefault("Permissions-Policy", "geolocation=(), microphone=(), camera=()")
        if config.CSP_POLICY:
            resp.headers.setdefault("Content-Security-Policy", config.CSP_POLICY)
        proto = request.header("X-Forwarded-Proto") if hasattr(request, "header") else request.headers.get("X-Forwarded-Proto", "")
        if proto.lower() == "https":
            resp.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        _apply_http_cache_and_gzip(request, resp)
        _log.request(request, resp, duration_ms=ms)
        return resp
