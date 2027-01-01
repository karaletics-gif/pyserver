"""
blocks/oembed.py – oEmbed 1.0 Provider & SSRF-guarded Proxy with transient caching.

Routes:
  GET /wp-json/oembed/1.0/embed?url=...&maxwidth=...&maxheight=...&format=json|xml
  GET /wp-json/oembed/1.0/proxy?url=...   (requires edit_posts capability)
"""

from __future__ import annotations

import hashlib
import html as html_lib
import json
import urllib.parse
from typing import Any, Callable

from blocks.cache import get_transient, set_transient
from blocks.http_client import HTTPError, SSRFBlockedError, remote_get, validate_outbound_url
from cms.content.models import Post
from cms.settings.model import Setting
from cms.users.model import User
from cookie.sanitizer import sanitize_html
from core.request import Request
from core.response import Response
from database.orm import QuerySet
from modules.auth.permissions import can

OEMBED_TTL = 3600


def _resolve_local_post(raw_url: str) -> Post | None:
    parsed = urllib.parse.urlparse((raw_url or "").strip())
    qs = urllib.parse.parse_qs(parsed.query)
    if "p" in qs and qs["p"] and qs["p"][0].isdigit():
        return QuerySet(Post).filter(id=int(qs["p"][0]), status="published").first()
    path = parsed.path.rstrip("/")
    for prefix, ctype in (("/posts/", "post"), ("/pages/", "page")):
        if path.startswith(prefix):
            slug = path[len(prefix):].split("/")[-1]
            if slug:
                return QuerySet(Post).filter(slug=slug, content_type=ctype, status="published").first()
    return None


def build_oembed_payload(post: Post, *, base_url: str, maxwidth: int = 600, maxheight: int = 400) -> dict[str, Any]:
    site_name = Setting.get_value("site_name", "PyServer") or "PyServer"
    author = QuerySet(User).filter(id=post.author_id).first() if post.author_id else None
    author_name = (author.display_name or author.name) if author else site_name
    prefix = "pages" if post.content_type == "page" else "posts"
    post_url = f"{base_url.rstrip('/')}/{prefix}/{post.slug}"
    width = max(200, min(1200, int(maxwidth or 600)))
    height = max(100, min(900, int(maxheight or 400)))
    esc_title = html_lib.escape(post.title or "")
    esc_url = html_lib.escape(post_url, quote=True)
    esc_excerpt = html_lib.escape(post.display_excerpt or "")
    embed_html = (
        f'<blockquote class="wp-embedded-content" data-maxwidth="{width}" data-maxheight="{height}">'
        f'<a href="{esc_url}">{esc_title}</a><p>{esc_excerpt}</p></blockquote>'
    )
    return {
        "version": "1.0",
        "provider_name": site_name,
        "provider_url": base_url.rstrip("/"),
        "author_name": author_name,
        "title": post.title or "",
        "type": "rich",
        "width": width,
        "height": height,
        "html": embed_html,
    }


def _to_oembed_xml(payload: dict[str, Any]) -> str:
    parts = ['<?xml version="1.0" encoding="utf-8"?>', "<oembed>"]
    for k, v in payload.items():
        parts.append(f"<{k}>{html_lib.escape(str(v))}</{k}>")
    parts.append("</oembed>")
    return "".join(parts)


def fetch_oembed_proxy(
    target_url: str,
    *,
    fetcher: Callable[[str], Any] | None = None,
    use_cache: bool = True,
) -> dict[str, Any]:
    """Validate URL against SSRF, consult transient cache, fetch & sanitize oEmbed JSON."""
    clean_url = (target_url or "").strip()
    validate_outbound_url(clean_url)
    cache_key = "oembed_" + hashlib.sha256(clean_url.encode("utf-8")).hexdigest()[:24]
    if use_cache:
        cached = get_transient(cache_key)
        if isinstance(cached, dict):
            return {**cached, "cached": True}

    if fetcher is not None:
        raw_resp = fetcher(clean_url)
    else:
        raw_resp = remote_get(clean_url, timeout=8, max_bytes=128_000)

    if isinstance(raw_resp, dict):
        data = dict(raw_resp)
    else:
        if not getattr(raw_resp, "ok", False):
            raise HTTPError(f"Upstream returned HTTP {getattr(raw_resp, 'status', 502)}.")
        data = json.loads(raw_resp.text)
    if not isinstance(data, dict):
        raise ValueError("Invalid oEmbed response payload.")
    if isinstance(data.get("html"), str):
        data["html"] = sanitize_html(data["html"], profile="post")
    if use_cache:
        set_transient(cache_key, data, expiration=OEMBED_TTL)
    return {**data, "cached": False}


def register_oembed_routes(router) -> None:
    @router.get("/wp-json/oembed/1.0/embed")
    def oembed_embed(request: Request) -> Response:
        raw_url = request.query_string.get("url", "").strip()
        if not raw_url:
            return Response.json({"code": "missing_url", "message": "url parameter required."}, status=400)
        post = _resolve_local_post(raw_url)
        if post is None:
            return Response.json({"code": "oembed_invalid_url", "message": "Not found."}, status=404)
        host = request.header("Host", "localhost:8080")
        proto = request.header("X-Forwarded-Proto", "http").split(",")[0].strip() or "http"
        try:
            mw = int(request.query_string.get("maxwidth", "600"))
        except ValueError:
            mw = 600
        try:
            mh = int(request.query_string.get("maxheight", "400"))
        except ValueError:
            mh = 400
        payload = build_oembed_payload(post, base_url=f"{proto}://{host}", maxwidth=mw, maxheight=mh)
        if request.query_string.get("format", "json").lower() == "xml":
            return Response(body=_to_oembed_xml(payload), status=200, content_type="application/xml; charset=utf-8")
        return Response.json(payload)

    @router.get("/wp-json/oembed/1.0/proxy")
    def oembed_proxy(request: Request) -> Response:
        if not request.is_authenticated:
            return Response.json({"error": "Authentication required.", "code": "UNAUTHENTICATED"}, status=401)
        if not can(request.user, "edit_posts"):
            return Response.json({"error": "Requires edit_posts capability.", "code": "FORBIDDEN"}, status=403)
        target_url = request.query_string.get("url", "").strip()
        if not target_url:
            return Response.json({"error": "url parameter required.", "code": "missing_url"}, status=400)
        try:
            data = fetch_oembed_proxy(target_url)
            return Response.json(data)
        except SSRFBlockedError as exc:
            return Response.json({"error": str(exc), "code": "SSRF_BLOCKED"}, status=403)
        except (HTTPError, ValueError) as exc:
            return Response.json({"error": str(exc), "code": "OEMBED_ERROR"}, status=502)
