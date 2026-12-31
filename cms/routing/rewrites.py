"""
cms/routing/rewrites.py – Rewrite API, configurable Permalinks, and _wp_old_slug redirects.
"""

from __future__ import annotations

import re
from typing import Callable

from cms.content.models import Post
from cms.settings.model import Setting
from database.meta import add_meta, get_meta
from database.orm import QuerySet
from database.py_schema import PostMeta

DEFAULT_PERMALINK = "/posts/%postname%"

PERMALINK_PRESETS: dict[str, str] = {
    "plain":    "",
    "postname": "/posts/%postname%",
    "slug":     "/%postname%/",
    "day":      "/%year%/%monthnum%/%day%/%postname%/",
    "month":    "/%year%/%monthnum%/%postname%/",
    "numeric":  "/archives/%post_id%",
    "category": "/%category%/%postname%/",
}

_TOKEN_REGEX = {
    "%year%":     r"(?P<year>\d{4})",
    "%monthnum%": r"(?P<monthnum>\d{2})",
    "%day%":      r"(?P<day>\d{2})",
    "%postname%": r"(?P<postname>[^/]+)",
    "%post_id%":  r"(?P<post_id>\d+)",
    "%category%": r"(?P<category>[^/]+)",
}

_REWRITE_RULES: list[tuple[int, re.Pattern[str], Callable]] = []


def get_permalink_structure() -> str:
    val = Setting.get_value("permalink_structure", DEFAULT_PERMALINK)
    return DEFAULT_PERMALINK if val is None else str(val).strip()


def get_permalink(post: Post, *, base_url: str = "") -> str:
    """Return canonical URL path (or absolute URL when base_url is supplied) for *post*."""
    prefix = (base_url or "").rstrip("/")
    if getattr(post, "content_type", "post") == "page":
        return f"{prefix}/pages/{post.slug}"

    struct = get_permalink_structure()
    if not struct or struct == "plain":
        return f"{prefix}/?p={post.id}"

    stamp = (getattr(post, "published_at", None) or getattr(post, "created_at", None) or "2026-01-01")[:10]
    parts = stamp.split("-")
    year = parts[0] if len(parts) > 0 and len(parts[0]) == 4 else "2026"
    month = parts[1] if len(parts) > 1 else "01"
    day = parts[2] if len(parts) > 2 else "01"

    cat_slug = "uncategorized"
    if "%category%" in struct:
        try:
            from cms.taxonomy.service import get_object_terms
            cats = get_object_terms(post.id, "category")
            if cats:
                cat_slug = cats[0]["slug"]
        except Exception:
            pass

    path = (
        struct
        .replace("%year%", year)
        .replace("%monthnum%", month)
        .replace("%day%", day)
        .replace("%postname%", post.slug)
        .replace("%post_id%", str(post.id))
        .replace("%category%", cat_slug)
    )
    if not path.startswith("/"):
        path = "/" + path
    return f"{prefix}{path}"


def add_rewrite_rule(regex: str, handler: Callable, *, priority: int = 10) -> None:
    """Register a custom regex rewrite rule."""
    _REWRITE_RULES.append((int(priority), re.compile(regex), handler))
    _REWRITE_RULES.sort(key=lambda entry: entry[0])


def clear_rewrite_rules() -> None:
    _REWRITE_RULES.clear()


def match_rewrite_rule(path: str) -> tuple[Callable, re.Match[str]] | None:
    for _prio, pat, handler in _REWRITE_RULES:
        m = pat.fullmatch(path)
        if m:
            return handler, m
    return None


def _compile_structure(struct: str) -> re.Pattern[str] | None:
    if not struct or struct == "plain":
        return None
    s = struct.strip()
    if not s.startswith("/"):
        s = "/" + s
    has_trailing = s.endswith("/")
    s_core = s.rstrip("/")
    parts = re.split(r"(%[a-z_]+%)", s_core)
    regex_parts = []
    seen_tokens = set()
    for part in parts:
        if part in _TOKEN_REGEX and part not in seen_tokens:
            seen_tokens.add(part)
            regex_parts.append(_TOKEN_REGEX[part])
        elif part:
            regex_parts.append(re.escape(part))
    suffix = r"/?" if has_trailing else r"/?"
    return re.compile("^" + "".join(regex_parts) + suffix + "$")


def resolve_permalink_post(path: str) -> tuple[Post | None, str | None]:
    """
    Match *path* against the configured permalink_structure.
    Returns (post, redirect_url).
    """
    struct = get_permalink_structure()
    pat = _compile_structure(struct)
    if pat is None:
        return None, None
    m = pat.fullmatch(path)
    if not m:
        return None, None
    gd = m.groupdict()
    if gd.get("post_id"):
        post = QuerySet(Post).filter(id=int(gd["post_id"]), content_type="post").first()
        return post, None
    slug = gd.get("postname")
    if not slug:
        return None, None
    post = QuerySet(Post).filter(slug=slug, content_type="post").first()
    if post is not None:
        return post, None
    old_match = find_post_by_old_slug(slug)
    if old_match is not None:
        return None, get_permalink(old_match)
    return None, None


# ── _wp_old_slug redirect tracking ────────────────────────────────────────────

def record_old_slug(post_id: int, old_slug: str) -> None:
    if not old_slug:
        return
    try:
        from cms.taxonomy.service import _table_present
        if not _table_present(PostMeta._table):
            return
        existing = get_meta("post", post_id, "_wp_old_slug", single=False) or []
        if old_slug not in existing:
            add_meta("post", post_id, "_wp_old_slug", old_slug)
    except Exception:
        pass


def find_post_by_old_slug(old_slug: str) -> Post | None:
    if not old_slug:
        return None
    try:
        from cms.taxonomy.service import _table_present
        if not _table_present(PostMeta._table):
            return None
        row = QuerySet(PostMeta).filter(meta_key="_wp_old_slug", meta_value=old_slug).order_by("-id").first()
        if row is None:
            return None
        post = QuerySet(Post).filter(id=row.post_id, content_type="post").first()
        return post if (post and post.is_published) else None
    except Exception:
        return None
