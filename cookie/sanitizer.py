"""
cookie/sanitizer.py – WordPress KSES-equivalent HTML allowlist sanitizer.

Pure Python stdlib (html.parser) implementation that:
  - Permits only explicitly allowlisted tags and attributes (per profile).
  - Completely drops dangerous tags AND their contents (<script>, <style>,
    <iframe>, <object>, <embed>, <svg>, <math>, <form>, etc.).
  - Unwraps harmless non-allowlisted tags while keeping safe inner text.
  - Strips all on* event handlers, srcdoc, formaction, and inline style unless
    explicitly allowlisted.
  - Validates URL attributes (href, src, cite, poster) against safe protocols
    after stripping control chars and whitespace obfuscation.
  - Enforces rel="noopener noreferrer" on target="_blank" anchors.
  - Respects hooks filter "kses.allowed_tags" for plugins/themes.
"""

from __future__ import annotations

import html as _html
import re
from html.parser import HTMLParser
from typing import Iterable

from cookie.hooks import hooks

# ── Configuration ─────────────────────────────────────────────────────────────

ALLOWED_PROTOCOLS: frozenset[str] = frozenset({"http", "https", "mailto", "tel"})

VOID_TAGS: frozenset[str] = frozenset({"br", "hr", "img", "source", "wbr"})

DROP_WITH_CONTENT: frozenset[str] = frozenset({
    "script", "style", "iframe", "frame", "frameset", "object", "embed",
    "applet", "svg", "math", "form", "input", "button", "textarea", "select",
    "option", "optgroup", "noscript", "template", "link", "meta", "base",
    "title", "head",
})

URL_ATTRS: frozenset[str] = frozenset({"href", "src", "cite", "poster"})

_GLOBAL_ATTRS: frozenset[str] = frozenset({"class", "id", "title", "lang", "dir"})

DEFAULT_POST_TAGS: dict[str, frozenset[str]] = {
    "p":          _GLOBAL_ATTRS | {"align"},
    "br":         frozenset({"class"}),
    "hr":         frozenset({"class"}),
    "wbr":        frozenset(),
    "h1":         _GLOBAL_ATTRS,
    "h2":         _GLOBAL_ATTRS,
    "h3":         _GLOBAL_ATTRS,
    "h4":         _GLOBAL_ATTRS,
    "h5":         _GLOBAL_ATTRS,
    "h6":         _GLOBAL_ATTRS,
    "strong":     _GLOBAL_ATTRS,
    "b":          _GLOBAL_ATTRS,
    "em":         _GLOBAL_ATTRS,
    "i":          _GLOBAL_ATTRS,
    "u":          _GLOBAL_ATTRS,
    "s":          _GLOBAL_ATTRS,
    "strike":     _GLOBAL_ATTRS,
    "del":        _GLOBAL_ATTRS | {"datetime", "cite"},
    "ins":        _GLOBAL_ATTRS | {"datetime", "cite"},
    "mark":       _GLOBAL_ATTRS,
    "small":      _GLOBAL_ATTRS,
    "sub":        _GLOBAL_ATTRS,
    "sup":        _GLOBAL_ATTRS,
    "abbr":       _GLOBAL_ATTRS,
    "cite":       _GLOBAL_ATTRS,
    "q":          _GLOBAL_ATTRS | {"cite"},
    "time":       _GLOBAL_ATTRS | {"datetime"},
    "blockquote": _GLOBAL_ATTRS | {"cite"},
    "pre":        _GLOBAL_ATTRS,
    "code":       _GLOBAL_ATTRS,
    "kbd":        _GLOBAL_ATTRS,
    "samp":       _GLOBAL_ATTRS,
    "ul":         _GLOBAL_ATTRS,
    "ol":         _GLOBAL_ATTRS | {"start", "type", "reversed"},
    "li":         _GLOBAL_ATTRS | {"value"},
    "dl":         _GLOBAL_ATTRS,
    "dt":         _GLOBAL_ATTRS,
    "dd":         _GLOBAL_ATTRS,
    "a":          _GLOBAL_ATTRS | {"href", "target", "rel", "name"},
    "img":        _GLOBAL_ATTRS | {"src", "alt", "width", "height", "loading", "decoding", "srcset", "sizes"},
    "figure":     _GLOBAL_ATTRS,
    "figcaption": _GLOBAL_ATTRS,
    "table":      _GLOBAL_ATTRS,
    "caption":    _GLOBAL_ATTRS,
    "thead":      _GLOBAL_ATTRS,
    "tbody":      _GLOBAL_ATTRS,
    "tfoot":      _GLOBAL_ATTRS,
    "tr":         _GLOBAL_ATTRS,
    "th":         _GLOBAL_ATTRS | {"colspan", "rowspan", "scope"},
    "td":         _GLOBAL_ATTRS | {"colspan", "rowspan"},
    "div":        _GLOBAL_ATTRS,
    "span":       _GLOBAL_ATTRS,
    "details":    _GLOBAL_ATTRS | {"open"},
    "summary":    _GLOBAL_ATTRS,
    "video":      _GLOBAL_ATTRS | {"src", "controls", "width", "height", "poster", "preload", "muted", "loop"},
    "audio":      _GLOBAL_ATTRS | {"src", "controls", "preload", "loop"},
    "source":     frozenset({"src", "type", "media"}),
}

COMMENT_TAGS: dict[str, frozenset[str]] = {
    "a":          frozenset({"href", "title", "rel"}),
    "abbr":       frozenset({"title"}),
    "b":          frozenset(),
    "blockquote": frozenset({"cite"}),
    "br":         frozenset(),
    "cite":       frozenset(),
    "code":       frozenset(),
    "del":        frozenset({"datetime"}),
    "em":         frozenset(),
    "i":          frozenset(),
    "p":          frozenset(),
    "pre":        frozenset(),
    "q":          frozenset({"cite"}),
    "s":          frozenset(),
    "strike":     frozenset(),
    "strong":     frozenset(),
}

_CTRL_AND_WS_RE = re.compile(r"[\x00-\x20\x7f]+")
_TAG_RE = re.compile(r"<[^>]+>")


def _is_safe_url(value: str, protocols: Iterable[str] = ALLOWED_PROTOCOLS) -> bool:
    """Return True if *value* is a safe relative URL or uses an allowed scheme."""
    if not value:
        return True
    cleaned = _html.unescape(value).strip()
    compact = _CTRL_AND_WS_RE.sub("", cleaned).lower()
    if not compact:
        return True
    if compact.startswith(("/", "./", "../", "#", "?")):
        # Reject protocol-relative //evil.example? Keep // allowed only if explicit http/https.
        return not compact.startswith("//")
    if ":" not in compact:
        return True
    scheme, _, _ = compact.partition(":")
    # Schemes cannot contain /, ?, or # before ':' — if so, it's a relative path containing ':'
    if any(ch in scheme for ch in ("/", "?", "#")):
        return True
    return scheme in protocols


def _clean_srcset(value: str) -> str:
    """Keep only srcset candidates whose URLs pass _is_safe_url()."""
    parts = []
    for candidate in value.split(","):
        item = candidate.strip()
        if not item:
            continue
        url = item.split()[0]
        if _is_safe_url(url):
            parts.append(item)
    return ", ".join(parts)


class _KSESParser(HTMLParser):
    def __init__(self, allowed_tags: dict[str, frozenset[str]], protocols: frozenset[str]):
        super().__init__(convert_charrefs=True)
        self.allowed_tags = allowed_tags
        self.protocols = protocols
        self._out: list[str] = []
        self._drop_stack: list[str] = []
        self._open_stack: list[str] = []

    def _emit_start(self, tag: str, attrs: list[tuple[str, str | None]], self_close: bool = False) -> None:
        if tag in DROP_WITH_CONTENT and tag not in self.allowed_tags:
            if not self_close:
                self._drop_stack.append(tag)
            return
        if self._drop_stack:
            if tag == self._drop_stack[-1] and not self_close:
                self._drop_stack.append(tag)
            return
        allowed_attrs = self.allowed_tags.get(tag)
        if allowed_attrs is None:
            return

        out_attrs: list[str] = []
        has_target_blank = False
        rel_val: str | None = None
        seen_rel_idx: int | None = None

        for raw_name, raw_val in attrs:
            name = (raw_name or "").strip().lower()
            if not name or name.startswith("on") or name not in allowed_attrs:
                continue
            val = "" if raw_val is None else str(raw_val)
            if name in URL_ATTRS:
                if not _is_safe_url(val, self.protocols):
                    continue
                val = val.strip()
            elif name == "srcset":
                val = _clean_srcset(val)
                if not val:
                    continue
            elif name == "target":
                if val.lower() not in ("_blank", "_self"):
                    continue
                val = val.lower()
                if val == "_blank":
                    has_target_blank = True
            elif name == "rel":
                rel_val = val
                seen_rel_idx = len(out_attrs)
                out_attrs.append("")  # placeholder
                continue
            elif name == "loading":
                if val.lower() not in ("lazy", "eager", "auto"):
                    continue
                val = val.lower()
            elif name == "decoding":
                if val.lower() not in ("sync", "async", "auto"):
                    continue
                val = val.lower()

            if raw_val is None and name in ("controls", "muted", "loop", "open", "reversed"):
                out_attrs.append(name)
            else:
                out_attrs.append(f'{name}="{_html.escape(val, quote=True)}"')

        if tag == "a":
            if has_target_blank:
                tokens = set((rel_val or "").split())
                tokens.update(("noopener", "noreferrer"))
                rel_str = " ".join(sorted(tokens))
                rendered = f'rel="{_html.escape(rel_str, quote=True)}"'
                if seen_rel_idx is not None:
                    out_attrs[seen_rel_idx] = rendered
                else:
                    out_attrs.append(rendered)
            elif seen_rel_idx is not None:
                out_attrs[seen_rel_idx] = f'rel="{_html.escape(rel_val or "", quote=True)}"'

        attr_str = (" " + " ".join(out_attrs)) if out_attrs else ""
        if tag in VOID_TAGS:
            self._out.append(f"<{tag}{attr_str}>")
        else:
            self._out.append(f"<{tag}{attr_str}>")
            self._open_stack.append(tag)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._emit_start(tag.lower(), attrs, self_close=False)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._emit_start(tag.lower(), attrs, self_close=True)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if self._drop_stack:
            if tag == self._drop_stack[-1]:
                self._drop_stack.pop()
            return
        if tag in VOID_TAGS or tag not in self.allowed_tags:
            return
        # Close matching open tag cleanly without emitting stray mismatched closers.
        if tag in self._open_stack:
            while self._open_stack:
                popped = self._open_stack.pop()
                self._out.append(f"</{popped}>")
                if popped == tag:
                    break

    def handle_data(self, data: str) -> None:
        if self._drop_stack:
            return
        self._out.append(_html.escape(data, quote=False))

    def handle_comment(self, data: str) -> None:
        # Strip HTML comments (prevents IE conditional comments & hidden payloads).
        return

    def get_html(self) -> str:
        while self._open_stack:
            self._out.append(f"</{self._open_stack.pop()}>")
        return "".join(self._out)


# ── Public API ────────────────────────────────────────────────────────────────

def get_allowed_tags(profile: str = "post") -> dict[str, frozenset[str]]:
    base = COMMENT_TAGS if profile == "comment" else DEFAULT_POST_TAGS
    copied = {k: set(v) for k, v in base.items()}
    filtered = hooks.apply_filters("kses.allowed_tags", copied, profile)
    return {str(k).lower(): frozenset(str(a).lower() for a in v) for k, v in filtered.items()}


def sanitize_html(
    raw_html: str,
    *,
    allowed_tags: dict[str, frozenset[str] | set[str]] | None = None,
    profile: str = "post",
    protocols: frozenset[str] = ALLOWED_PROTOCOLS,
) -> str:
    """Sanitize *raw_html* using an explicit KSES-style allowlist."""
    if not raw_html:
        return ""
    allow = (
        {k.lower(): frozenset(a.lower() for a in v) for k, v in allowed_tags.items()}
        if allowed_tags is not None
        else get_allowed_tags(profile)
    )
    parser = _KSESParser(allow, protocols)
    parser.feed(raw_html)
    parser.close()
    return parser.get_html()


def sanitize_for_user(raw_html: str, user, *, profile: str = "post") -> str:
    """Leave HTML untouched only if *user* holds `unfiltered_html`; else sanitize."""
    if not raw_html:
        return ""
    from modules.auth.permissions import can
    if user is not None and can(user, "unfiltered_html"):
        return hooks.apply_filters("content.unfiltered_html", raw_html, user, profile)
    return sanitize_html(raw_html, profile=profile)


def strip_all_tags(raw_html: str) -> str:
    """Drop all HTML tags (and dangerous tag bodies) and return plain text."""
    if not raw_html:
        return ""
    parser = _KSESParser({}, ALLOWED_PROTOCOLS)
    parser.feed(raw_html)
    parser.close()
    return _html.unescape(parser.get_html()).strip()
