"""
cookie/enqueue.py – WordPress-style script & stylesheet enqueue registry.

Supports dependency ordering (topological sort w/ cycle guard), deduplication,
head vs footer placement, `?ver=` cache-busting, and inline styles/scripts.
"""

from __future__ import annotations

import html as _html
from urllib.parse import urlencode


class AssetQueue:
    def __init__(self) -> None:
        self._styles: dict[str, dict] = {}
        self._scripts: dict[str, dict] = {}
        self._inline_styles: list[tuple[str, str]] = []
        self._inline_scripts: list[tuple[str, str, bool]] = []

    def reset(self) -> None:
        self._styles.clear()
        self._scripts.clear()
        self._inline_styles.clear()
        self._inline_scripts.clear()

    def enqueue_style(
        self,
        handle: str,
        src: str,
        *,
        deps: list[str] | tuple[str, ...] | None = None,
        ver: str | None = None,
        media: str = "all",
    ) -> None:
        self._styles[handle] = {
            "handle": handle,
            "src": src,
            "deps": list(deps or []),
            "ver": ver,
            "media": media or "all",
        }

    def dequeue_style(self, handle: str) -> bool:
        return self._styles.pop(handle, None) is not None

    def enqueue_script(
        self,
        handle: str,
        src: str,
        *,
        deps: list[str] | tuple[str, ...] | None = None,
        ver: str | None = None,
        in_footer: bool = False,
    ) -> None:
        self._scripts[handle] = {
            "handle": handle,
            "src": src,
            "deps": list(deps or []),
            "ver": ver,
            "in_footer": bool(in_footer),
        }

    def dequeue_script(self, handle: str) -> bool:
        return self._scripts.pop(handle, None) is not None

    def add_inline_style(self, handle: str, css: str) -> None:
        if css:
            self._inline_styles.append((handle, css))

    def add_inline_script(self, handle: str, js: str, *, in_footer: bool = True) -> None:
        if js:
            self._inline_scripts.append((handle, js, bool(in_footer)))

    @staticmethod
    def _sort_deps(items: dict[str, dict]) -> list[dict]:
        ordered: list[dict] = []
        state: dict[str, int] = {}  # 1=visiting, 2=done

        def _visit(handle: str) -> None:
            if state.get(handle) == 2 or state.get(handle) == 1:
                return
            entry = items.get(handle)
            if entry is None:
                return
            state[handle] = 1
            for dep in entry["deps"]:
                _visit(dep)
            state[handle] = 2
            ordered.append(entry)

        for key in items:
            _visit(key)
        return ordered

    @staticmethod
    def _append_ver(src: str, ver: str | None) -> str:
        if not ver:
            return src
        sep = "&" if "?" in src else "?"
        return f"{src}{sep}{urlencode({'ver': str(ver)})}"

    def render_head(self) -> str:
        lines: list[str] = []
        for st in self._sort_deps(self._styles):
            href = self._append_ver(st["src"], st["ver"])
            lines.append(
                f'<link rel="stylesheet" id="{_html.escape(st["handle"], quote=True)}-css" '
                f'href="{_html.escape(href, quote=True)}" media="{_html.escape(st["media"], quote=True)}">'
            )
        for handle, css in self._inline_styles:
            lines.append(f'<style id="{_html.escape(handle, quote=True)}-inline-css">{css}</style>')
        for sc in self._sort_deps(self._scripts):
            if sc["in_footer"]:
                continue
            src = self._append_ver(sc["src"], sc["ver"])
            lines.append(
                f'<script id="{_html.escape(sc["handle"], quote=True)}-js" '
                f'src="{_html.escape(src, quote=True)}"></script>'
            )
        for handle, js, in_footer in self._inline_scripts:
            if not in_footer:
                lines.append(f'<script id="{_html.escape(handle, quote=True)}-inline-js">{js}</script>')
        return "\n".join(lines)

    def render_footer(self) -> str:
        lines: list[str] = []
        for sc in self._sort_deps(self._scripts):
            if not sc["in_footer"]:
                continue
            src = self._append_ver(sc["src"], sc["ver"])
            lines.append(
                f'<script id="{_html.escape(sc["handle"], quote=True)}-js" '
                f'src="{_html.escape(src, quote=True)}"></script>'
            )
        for handle, js, in_footer in self._inline_scripts:
            if in_footer:
                lines.append(f'<script id="{_html.escape(handle, quote=True)}-inline-js">{js}</script>')
        return "\n".join(lines)


assets = AssetQueue()


def enqueue_style(handle: str, src: str, **kwargs) -> None:
    assets.enqueue_style(handle, src, **kwargs)


def enqueue_script(handle: str, src: str, **kwargs) -> None:
    assets.enqueue_script(handle, src, **kwargs)


def dequeue_style(handle: str) -> bool:
    return assets.dequeue_style(handle)


def dequeue_script(handle: str) -> bool:
    return assets.dequeue_script(handle)


def add_inline_style(handle: str, css: str) -> None:
    assets.add_inline_style(handle, css)


def add_inline_script(handle: str, js: str, *, in_footer: bool = True) -> None:
    assets.add_inline_script(handle, js, in_footer=in_footer)
