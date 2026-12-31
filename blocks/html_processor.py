"""
blocks/html_processor.py – Streaming HTML Tag Processor (WP_HTML_Tag_Processor equivalent).

Performs safe, span-preserving start-tag scanning and attribute/class mutations
without fragile full-document regex replacements.
"""

from __future__ import annotations

import html as html_lib
import re
from typing import Any

_TAG_OPEN_RE = re.compile(
    r"<!--.*?-->|<(script|style)\b[^>]*>.*?</\1\s*>|<([A-Za-z][A-Za-z0-9:-]*)(\s[^>]*?)?(/?)>",
    re.DOTALL | re.IGNORECASE,
)
_ATTR_RE = re.compile(
    r"""([A-Za-z_:][A-Za-z0-9_.:-]*)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+)))?"""
)


class HTMLTagProcessor:
    """Cursor-based HTML start-tag scanner and safe attribute editor."""

    def __init__(self, html: str) -> None:
        self._html = html or ""
        self._pos = 0
        self._current_match: re.Match[str] | None = None
        self._current_tag: str = ""
        self._current_self_closing: bool = False
        self._attrs: dict[str, str | bool] = {}
        self._dirty: bool = False
        self._patches: list[tuple[int, int, str]] = []

    def _flush_current(self) -> None:
        if not self._dirty or self._current_match is None:
            return
        m = self._current_match
        parts = [f"<{self._current_tag}"]
        for k, v in self._attrs.items():
            if v is True:
                parts.append(f" {k}")
            elif v is not False and v is not None:
                parts.append(f' {k}="{html_lib.escape(str(v), quote=True)}"')
        parts.append(" />" if self._current_self_closing else ">")
        self._patches.append((m.start(), m.end(), "".join(parts)))
        self._dirty = False

    def _parse_attrs(self, raw: str) -> dict[str, str | bool]:
        attrs: dict[str, str | bool] = {}
        if not raw:
            return attrs
        for am in _ATTR_RE.finditer(raw):
            name = am.group(1).lower()
            if am.group(2) is not None:
                attrs[name] = html_lib.unescape(am.group(2))
            elif am.group(3) is not None:
                attrs[name] = html_lib.unescape(am.group(3))
            elif am.group(4) is not None:
                attrs[name] = html_lib.unescape(am.group(4))
            else:
                attrs[name] = True
        return attrs

    def next_tag(self, query: str | dict[str, Any] | None = None) -> bool:
        self._flush_current()
        want_tag = None
        want_class = None
        if isinstance(query, str):
            want_tag = query.lower()
        elif isinstance(query, dict):
            want_tag = (query.get("tag_name") or "").lower() or None
            want_class = query.get("class_name") or None

        while True:
            m = _TAG_OPEN_RE.search(self._html, self._pos)
            if m is None:
                self._current_match = None
                self._current_tag = ""
                return False
            self._pos = m.end()
            tag = m.group(2)
            if not tag:
                # HTML comment or raw <script>/<style> block: skip safely.
                continue
            tag_lower = tag.lower()
            attrs = self._parse_attrs(m.group(3) or "")
            if want_tag and tag_lower != want_tag:
                continue
            if want_class:
                cls_val = attrs.get("class")
                classes = cls_val.split() if isinstance(cls_val, str) else []
                if want_class not in classes:
                    continue
            self._current_match = m
            self._current_tag = tag_lower
            self._current_self_closing = bool(m.group(4))
            self._attrs = attrs
            self._dirty = False
            return True

    def get_tag(self) -> str | None:
        return self._current_tag.upper() if self._current_match else None

    def get_attribute(self, name: str) -> str | bool | None:
        if not self._current_match:
            return None
        return self._attrs.get(name.lower())

    def set_attribute(self, name: str, value: str | bool) -> bool:
        if not self._current_match:
            return False
        self._attrs[name.lower()] = value
        self._dirty = True
        return True

    def remove_attribute(self, name: str) -> bool:
        if not self._current_match:
            return False
        key = name.lower()
        if key in self._attrs:
            del self._attrs[key]
            self._dirty = True
            return True
        return False

    def has_class(self, class_name: str) -> bool:
        val = self.get_attribute("class")
        return isinstance(val, str) and class_name in val.split()

    def add_class(self, class_name: str) -> bool:
        if not self._current_match or not class_name:
            return False
        cur = self._attrs.get("class")
        classes = cur.split() if isinstance(cur, str) else []
        if class_name not in classes:
            classes.append(class_name)
            self._attrs["class"] = " ".join(classes)
            self._dirty = True
        return True

    def remove_class(self, class_name: str) -> bool:
        if not self._current_match:
            return False
        cur = self._attrs.get("class")
        classes = cur.split() if isinstance(cur, str) else []
        if class_name in classes:
            classes = [c for c in classes if c != class_name]
            if classes:
                self._attrs["class"] = " ".join(classes)
            else:
                self._attrs.pop("class", None)
            self._dirty = True
        return True

    def get_updated_html(self) -> str:
        self._flush_current()
        if not self._patches:
            return self._html
        out = []
        cursor = 0
        for start, end, replacement in self._patches:
            out.append(self._html[cursor:start])
            out.append(replacement)
            cursor = end
        out.append(self._html[cursor:])
        return "".join(out)


def find_tag_close(html: str, tag_name: str, *, last: bool = False) -> int:
    """
    Return the start index of the closing `</tag_name>` outside HTML comments,
    `<script>`, and `<style>` blocks, or -1 if not found.
    """
    if not html or not tag_name:
        return -1
    pattern = re.compile(
        rf"<!--.*?-->|<(script|style)\b[^>]*>.*?</\1\s*>|</({re.escape(tag_name)})\s*>",
        re.DOTALL | re.IGNORECASE,
    )
    found = -1
    for m in pattern.finditer(html):
        if m.group(2):
            if not last:
                return m.start()
            found = m.start()
    return found
