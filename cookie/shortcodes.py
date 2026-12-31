"""
cookie/shortcodes.py – WordPress-compatible Shortcode API.

Supports:
  - Self-closing tags:  [button url="/about" style="primary"]About[/button]
  - Self-closing only:  [gallery ids="1,2,3" columns="3"]
  - Escaped brackets:   [[note]] -> [note]
  - Recursive nesting:  enclosing shortcodes run do_shortcode() on inner content
  - Protected blocks:   <pre> and <code> contents are never expanded
  - Built-in shortcodes: [caption], [quote], [button], [note], [gallery], [posts_list]
"""

from __future__ import annotations

import html as _html
import re
from typing import Callable

from cookie.sanitizer import _is_safe_url

_ATTR_RE = re.compile(
    r'([a-zA-Z_][\w-]*)\s*=\s*(?:"([^"]*)"|\'([^\']*)\'|([^\s"\'=\]]+))'
    r'|([a-zA-Z_][\w-]*)'
)
_PROTECT_RE = re.compile(r"(<(?:pre|code)\b[^>]*>.*?</(?:pre|code)>)", re.IGNORECASE | re.DOTALL)


def parse_shortcode_atts(raw: str) -> dict[str, str]:
    """Parse shortcode attribute string into a lowercase-keyed dict."""
    atts: dict[str, str] = {}
    if not raw:
        return atts
    for m in _ATTR_RE.finditer(raw):
        if m.group(1):
            key = m.group(1).lower()
            val = m.group(2) if m.group(2) is not None else (m.group(3) if m.group(3) is not None else m.group(4))
            atts[key] = _html.unescape(val or "")
        elif m.group(5):
            atts[m.group(5).lower()] = "true"
    return atts


def shortcode_atts(defaults: dict[str, str], atts: dict[str, str] | None) -> dict[str, str]:
    """Combine user attributes with defaults (dropping unknown keys)."""
    merged = dict(defaults)
    if atts:
        for k in defaults:
            if k in atts:
                merged[k] = atts[k]
    return merged


class ShortcodeRegistry:
    def __init__(self) -> None:
        self._tags: dict[str, Callable[[dict[str, str], str, str], str]] = {}

    def add_shortcode(self, tag: str, fn: Callable[[dict[str, str], str, str], str]) -> None:
        name = (tag or "").strip().lower()
        if not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]*", name):
            raise ValueError(f"Invalid shortcode tag: {tag!r}")
        self._tags[name] = fn

    def remove_shortcode(self, tag: str) -> bool:
        return self._tags.pop((tag or "").strip().lower(), None) is not None

    def registered(self) -> list[str]:
        return sorted(self._tags.keys())

    def has_shortcode(self, content: str, tag: str) -> bool:
        if not content or "[" not in content:
            return False
        name = re.escape((tag or "").strip().lower())
        return re.search(rf"(?<!\[)\[{name}(?=[\s\]/])", content, re.IGNORECASE) is not None

    def _build_regex(self) -> re.Pattern[str] | None:
        if not self._tags:
            return None
        names = "|".join(re.escape(k) for k in sorted(self._tags, key=len, reverse=True))
        return re.compile(
            rf"(\[?)\[({names})(?![\w-])([^\]/]*(?:/(?!\])[^\]/]*)*)(?:(/)(\])|\](?:([^\[]*(?:\[(?!/?\2\b)[^\[]*)*)(\[/\2\]))?)(\]?)",
            re.IGNORECASE | re.DOTALL,
        )

    def _replace_match(self, match: re.Match[str]) -> str:
        # Escaped [[tag]] -> [tag]
        if match.group(1) == "[" and match.group(8) == "]":
            return match.group(0)[1:-1]
        prefix = match.group(1) or ""
        suffix = match.group(8) or ""
        tag = match.group(2).lower()
        raw_atts = match.group(3) or ""
        is_self_close = bool(match.group(4))
        has_close = bool(match.group(7))
        inner = match.group(6) if has_close else ""
        fn = self._tags.get(tag)
        if fn is None:
            return match.group(0)
        atts = parse_shortcode_atts(raw_atts)
        if not is_self_close and has_close and inner:
            inner = self.do_shortcode(inner)
        rendered = fn(atts, inner, tag)
        return f"{prefix}{rendered}{suffix}"

    def do_shortcode(self, content: str) -> str:
        """Expand registered shortcodes in *content* while skipping <pre>/<code>."""
        if not content or "[" not in content or not self._tags:
            return content or ""
        pattern = self._build_regex()
        if pattern is None:
            return content
        parts = _PROTECT_RE.split(content)
        out: list[str] = []
        for idx, part in enumerate(parts):
            if idx % 2 == 1:
                out.append(part)
            elif "[" in part:
                out.append(pattern.sub(self._replace_match, part))
            else:
                out.append(part)
        return "".join(out)

    def strip_shortcodes(self, content: str) -> str:
        """Remove registered shortcode tags (keeping enclosing inner text)."""
        if not content or "[" not in content or not self._tags:
            return content or ""
        pattern = self._build_regex()
        if pattern is None:
            return content

        def _strip(m: re.Match[str]) -> str:
            if m.group(1) == "[" and m.group(8) == "]":
                return m.group(0)[1:-1]
            inner = m.group(6) if m.group(7) else ""
            return f"{m.group(1) or ''}{self.strip_shortcodes(inner)}{m.group(8) or ''}"

        return pattern.sub(_strip, content)


shortcodes = ShortcodeRegistry()


def add_shortcode(tag: str, fn: Callable[[dict[str, str], str, str], str]) -> None:
    shortcodes.add_shortcode(tag, fn)


def remove_shortcode(tag: str) -> bool:
    return shortcodes.remove_shortcode(tag)


def do_shortcode(content: str) -> str:
    return shortcodes.do_shortcode(content)


def strip_shortcodes(content: str) -> str:
    return shortcodes.strip_shortcodes(content)


def has_shortcode(content: str, tag: str) -> bool:
    return shortcodes.has_shortcode(content, tag)


def is_block_shortcode(tag: str) -> bool:
    return (tag or "").strip().lower() in {"caption", "quote", "note", "gallery", "posts_list"}


# ── Built-in core shortcodes ──────────────────────────────────────────────────

def _sc_note(atts: dict[str, str], content: str, _tag: str) -> str:
    a = shortcode_atts({"type": "info"}, atts)
    kind = a["type"].lower() if a["type"].lower() in ("info", "tip", "warning", "danger") else "info"
    return f'<div class="py-note py-note-{kind}">{content}</div>'


def _sc_quote(atts: dict[str, str], content: str, _tag: str) -> str:
    a = shortcode_atts({"author": "", "cite": ""}, atts)
    cite_attr = f' cite="{_html.escape(a["cite"], quote=True)}"' if a["cite"] and _is_safe_url(a["cite"]) else ""
    footer = f'<footer>— {_html.escape(a["author"])}</footer>' if a["author"] else ""
    return f'<blockquote class="py-quote"{cite_attr}><p>{content}</p>{footer}</blockquote>'


def _sc_button(atts: dict[str, str], content: str, _tag: str) -> str:
    a = shortcode_atts({"url": "#", "style": "primary", "target": ""}, atts)
    url = a["url"] if _is_safe_url(a["url"]) else "#"
    variant = a["style"].lower() if a["style"].lower() in ("primary", "secondary", "outline") else "primary"
    target = ' target="_blank" rel="noopener noreferrer"' if a["target"].lower() == "_blank" else ""
    label = content or _html.escape(url)
    return f'<a class="py-btn py-btn-{variant}" href="{_html.escape(url, quote=True)}"{target}>{label}</a>'


def _sc_caption(atts: dict[str, str], content: str, _tag: str) -> str:
    a = shortcode_atts({"align": "none", "width": "", "text": ""}, atts)
    align = a["align"].lower() if a["align"].lower() in ("left", "right", "center", "none") else "none"
    width_attr = f' data-width="{_html.escape(a["width"], quote=True)}"' if a["width"].isdigit() else ""
    cap = f'<figcaption>{_html.escape(a["text"])}</figcaption>' if a["text"] else ""
    return f'<figure class="wp-caption align{align}"{width_attr}>{content}{cap}</figure>'


def _sc_gallery(atts: dict[str, str], _content: str, _tag: str) -> str:
    a = shortcode_atts({"ids": "", "columns": "3"}, atts)
    ids = [int(x.strip()) for x in a["ids"].split(",") if x.strip().isdigit()]
    if not ids:
        return ""
    cols = max(1, min(6, int(a["columns"]) if a["columns"].isdigit() else 3))
    from cms.content.models import Post
    from database.orm import QuerySet
    items = []
    for aid in ids:
        att = QuerySet(Post).filter(id=aid, content_type="attachment").first()
        if att and att.guid and _is_safe_url(att.guid):
            items.append(
                f'<figure class="py-gallery-item">'
                f'<img src="{_html.escape(att.guid, quote=True)}" '
                f'alt="{_html.escape(att.title or "", quote=True)}" loading="lazy">'
                f'</figure>'
            )
    if not items:
        return ""
    return f'<div class="py-gallery py-gallery-cols-{cols}">{"".join(items)}</div>'


def _sc_posts_list(atts: dict[str, str], _content: str, _tag: str) -> str:
    a = shortcode_atts({"limit": "5", "category": ""}, atts)
    limit = max(1, min(20, int(a["limit"]) if a["limit"].isdigit() else 5))
    cat = a["category"].strip()
    if cat:
        from cms.taxonomy.service import get_objects_in_term
        posts, _, _ = get_objects_in_term("category", cat, status="published", per_page=limit)
    else:
        from cms.content.service import list_posts
        posts, _ = list_posts(status="published", per_page=limit)
    if not posts:
        return ""
    lis = "".join(
        f'<li><a href="/posts/{_html.escape(p.slug, quote=True)}">{_html.escape(p.title)}</a></li>'
        for p in posts
    )
    return f'<ul class="py-posts-list">{lis}</ul>'


add_shortcode("note", _sc_note)
add_shortcode("quote", _sc_quote)
add_shortcode("button", _sc_button)
add_shortcode("caption", _sc_caption)
add_shortcode("gallery", _sc_gallery)
add_shortcode("posts_list", _sc_posts_list)
