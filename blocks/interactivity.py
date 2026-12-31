"""
blocks/interactivity.py – WordPress Script Modules / Import Maps (WP 6.5+),
Interactivity API state store + SSR hydration, and Block Bindings API.
"""

from __future__ import annotations

import html as html_lib
import json
from typing import Any, Callable

from blocks.html_processor import HTMLTagProcessor
from cms.settings.model import Setting
from database.meta import get_meta

# ── Script Modules & Import Maps (WP 6.5+) ────────────────────────────────────

_script_modules: dict[str, dict[str, Any]] = {}
_enqueued_modules: set[str] = set()


def register_script_module(module_id: str, src: str, *, deps: list[str] | None = None, ver: str | None = None) -> None:
    _script_modules[module_id] = {
        "id": module_id,
        "src": src if not ver else f"{src}{'&' if '?' in src else '?'}ver={ver}",
        "deps": list(deps or []),
    }


def enqueue_script_module(module_id: str) -> None:
    if module_id in _script_modules:
        _enqueued_modules.add(module_id)


def render_import_map() -> str:
    imports = {mid: spec["src"] for mid, spec in _script_modules.items()}
    tags = []
    if imports:
        payload = json.dumps({"imports": imports}, separators=(",", ":")).replace("</", "<\\/")
        tags.append(f'<script type="importmap">{payload}</script>')
    for mid in sorted(_enqueued_modules):
        src = html_lib.escape(_script_modules[mid]["src"], quote=True)
        tags.append(f'<script type="module" src="{src}"></script>')
    return "\n".join(tags)


# ── Interactivity API State & SSR Directives ──────────────────────────────────

_interactivity_store: dict[str, dict[str, Any]] = {}


def interactivity_state(namespace: str, initial: dict[str, Any] | None = None) -> dict[str, Any]:
    bucket = _interactivity_store.setdefault(namespace, {})
    if initial:
        bucket.update(initial)
    return bucket


def reset_interactivity_state() -> None:
    _interactivity_store.clear()


def render_interactivity_state() -> str:
    if not _interactivity_store:
        return ""
    payload = json.dumps({"state": _interactivity_store}, separators=(",", ":"), default=str).replace("</", "<\\/")
    return f'<script id="wp-script-module-data-interactivity" type="application/json">{payload}</script>'


def _resolve_state_path(namespace: str, expr: str) -> Any:
    if not namespace or not expr:
        return None
    val: Any = _interactivity_store.get(namespace, {})
    for part in expr.split("."):
        if isinstance(val, dict) and part in val:
            val = val[part]
        else:
            return None
    return val


def process_interactivity_directives(html: str) -> str:
    """Server-side hydrate `data-wp-bind--*` and `data-wp-class--*` directives."""
    if not html or "data-wp-" not in html:
        return html
    proc = HTMLTagProcessor(html)
    active_ns = ""
    while proc.next_tag():
        ns = proc.get_attribute("data-wp-interactive")
        if isinstance(ns, str) and ns.strip():
            active_ns = ns.strip()
        if not active_ns:
            continue
        for attr_name, attr_val in list(proc._attrs.items()):
            if not isinstance(attr_val, str):
                continue
            if attr_name.startswith("data-wp-bind--"):
                target_attr = attr_name[len("data-wp-bind--"):]
                resolved = _resolve_state_path(active_ns, attr_val)
                if resolved is not None:
                    if isinstance(resolved, bool):
                        if resolved:
                            proc.set_attribute(target_attr, True)
                        else:
                            proc.remove_attribute(target_attr)
                    else:
                        proc.set_attribute(target_attr, str(resolved))
            elif attr_name.startswith("data-wp-class--"):
                cls_name = attr_name[len("data-wp-class--"):]
                resolved = _resolve_state_path(active_ns, attr_val)
                if resolved is not None:
                    if resolved:
                        proc.add_class(cls_name)
                    else:
                        proc.remove_class(cls_name)
    return proc.get_updated_html()


# ── Block Bindings API (WP 6.5+) ──────────────────────────────────────────────

_binding_sources: dict[str, Callable[[dict[str, Any], dict[str, Any]], Any]] = {}


def register_block_bindings_source(
    name: str,
    get_value_callback: Callable[[dict[str, Any], dict[str, Any]], Any],
) -> None:
    _binding_sources[name] = get_value_callback


def _source_post_meta(source_args: dict[str, Any], context: dict[str, Any]) -> Any:
    post = context.get("post")
    key = str(source_args.get("key") or "").strip()
    if not post or not key or key.startswith("_"):
        return None
    return get_meta("post", post.id, key)


def _source_site_option(source_args: dict[str, Any], context: dict[str, Any]) -> Any:
    key = str(source_args.get("key") or "").strip()
    if not key or key.startswith("_"):
        return None
    allowed = {"site_name", "site_tagline", "site_url", "date_format", "time_format"}
    if key not in allowed:
        return None
    return Setting.get_value(key)


register_block_bindings_source("core/post-meta", _source_post_meta)
register_block_bindings_source("core/site-option", _source_site_option)


def apply_block_bindings(attrs: dict[str, Any], rendered_html: str, context: dict[str, Any]) -> str:
    meta = attrs.get("metadata")
    if not isinstance(meta, dict):
        return rendered_html
    bindings = meta.get("bindings")
    if not isinstance(bindings, dict):
        return rendered_html
    out = rendered_html
    for target, cfg in bindings.items():
        if not isinstance(cfg, dict):
            continue
        source_name = str(cfg.get("source") or "")
        cb = _binding_sources.get(source_name)
        if cb is None:
            continue
        val = cb(cfg.get("args") or {}, context)
        if val is None:
            continue
        safe_val = html_lib.escape(str(val))
        if target == "content":
            out = f"<p>{safe_val}</p>" if out.strip().startswith("<p") else safe_val
        elif target in ("url", "href", "src"):
            proc = HTMLTagProcessor(out)
            if proc.next_tag():
                proc.set_attribute("href" if target in ("url", "href") else "src", str(val))
                out = proc.get_updated_html()
    return out
