"""
modules/admin/dashboard.py – Dashboard Widgets API, per-user Screen Options
(persisted in py_usermeta), and standard admin-ajax / admin-post hook dispatch.
"""

from __future__ import annotations

import json
import re
from typing import Any, Callable

from cookie.hooks import hooks
from core.request import Request
from core.response import Response
from database.meta import get_meta, update_meta
from modules.auth.permissions import can

_ACTION_RE = re.compile(r"^[a-zA-Z0-9_.:-]{1,80}$")
_UNHANDLED = object()

_WIDGET_REGISTRY: dict[str, dict[str, Any]] = {}

BUILTIN_DASHBOARD_WIDGETS = (
    ("at_a_glance", "At a Glance"),
    ("quick_draft", "Quick Draft"),
    ("activity", "Activity"),
    ("recent_comments", "Recent Comments"),
)


# ── Dashboard Widgets Registry ───────────────────────────────────────────────

def register_dashboard_widget(
    widget_id: str,
    title: str,
    callback: Callable[[dict[str, Any]], str],
    *,
    capability: str | None = None,
    position: int = 50,
    description: str = "",
) -> None:
    wid = (widget_id or "").strip()
    if not wid or not _ACTION_RE.match(wid):
        raise ValueError(f"Invalid dashboard widget id: {widget_id!r}")
    _WIDGET_REGISTRY[wid] = {
        "id": wid,
        "title": str(title or wid),
        "callback": callback,
        "capability": capability,
        "position": int(position),
        "description": str(description or ""),
    }


def unregister_dashboard_widget(widget_id: str) -> bool:
    return _WIDGET_REGISTRY.pop(widget_id, None) is not None


def list_registered_widget_meta(user) -> list[dict[str, Any]]:
    items = [{"id": wid, "title": title, "position": idx * 10}
             for idx, (wid, title) in enumerate(BUILTIN_DASHBOARD_WIDGETS)]
    for spec in sorted(_WIDGET_REGISTRY.values(), key=lambda s: (s["position"], s["id"])):
        if spec["capability"] and not can(user, spec["capability"]):
            continue
        items.append({"id": spec["id"], "title": spec["title"], "position": spec["position"]})
    return items


def render_custom_dashboard_widgets(user, context: dict[str, Any], screen_opts: dict[str, Any]) -> list[dict[str, Any]]:
    hidden = set(screen_opts.get("hidden_widgets") or [])
    collapsed = set(screen_opts.get("collapsed_widgets") or [])
    out: list[dict[str, Any]] = []
    for spec in sorted(_WIDGET_REGISTRY.values(), key=lambda s: (s["position"], s["id"])):
        if spec["capability"] and not can(user, spec["capability"]):
            continue
        if spec["id"] in hidden:
            continue
        try:
            body_html = str(spec["callback"](context) or "")
        except Exception as exc:
            body_html = f'<p class="muted">Widget error: {exc}</p>'
        out.append({
            "id": spec["id"],
            "title": spec["title"],
            "html": body_html,
            "collapsed": spec["id"] in collapsed,
        })
    return out


# ── Per-User Screen Options ──────────────────────────────────────────────────

def _screen_key(screen: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9_-]", "_", (screen or "dashboard").strip().lower())
    return f"_screen_options_{clean}"


def get_screen_options(user_id: int, screen: str) -> dict[str, Any]:
    raw = get_meta("user", int(user_id), _screen_key(screen))
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except (ValueError, TypeError):
        return {}


def save_screen_options(user_id: int, screen: str, options: dict[str, Any]) -> dict[str, Any]:
    cur = get_screen_options(user_id, screen)
    cur.update(options)
    update_meta("user", int(user_id), _screen_key(screen), json.dumps(cur, sort_keys=True))
    return cur


# ── admin-ajax & admin-post Hook Dispatch ────────────────────────────────────

def register_ajax_action(action: str, callback: Callable[[Any, Request], Any], *, nopriv: bool = False) -> None:
    if not _ACTION_RE.match(action or ""):
        raise ValueError(f"Invalid AJAX action name: {action!r}")
    hooks.add_filter(f"wp_ajax.{action}", callback)
    if nopriv:
        hooks.add_filter(f"wp_ajax_nopriv.{action}", callback)


def register_admin_post_action(action: str, callback: Callable[[Any, Request], Any], *, nopriv: bool = False) -> None:
    if not _ACTION_RE.match(action or ""):
        raise ValueError(f"Invalid admin-post action name: {action!r}")
    hooks.add_filter(f"admin_post.{action}", callback)
    if nopriv:
        hooks.add_filter(f"admin_post_nopriv.{action}", callback)


def _check_optional_nonce(request: Request, action: str) -> bool:
    supplied = request.form.get("_wpnonce") or request.query_string.get("_wpnonce") or request.header("X-WP-Nonce", "")
    if not supplied:
        return True
    from blocks.nonces import verify_nonce
    from modules.auth.sessions import sessions
    uid = request.user.id if request.user else 0
    st = sessions.extract_token(request) or ""
    return bool(verify_nonce(supplied, action, user_id=uid, session_token=st))


def dispatch_admin_ajax(request: Request) -> Response:
    action = (request.form.get("action") or request.query_string.get("action") or "").strip()
    if not action or not _ACTION_RE.match(action):
        return Response.json({"success": False, "error": "Invalid or missing action."}, status=400)
    if not _check_optional_nonce(request, action):
        return Response.json({"success": False, "error": "Invalid nonce."}, status=403)
    hook_name = f"wp_ajax.{action}" if request.is_authenticated else f"wp_ajax_nopriv.{action}"
    result = hooks.apply_filters(hook_name, _UNHANDLED, request)
    if result is _UNHANDLED:
        return Response.json({"success": False, "error": f"Unknown action: {action}"}, status=400)
    if isinstance(result, Response):
        return result
    if isinstance(result, dict) and "success" in result:
        return Response.json(result)
    return Response.json({"success": True, "data": result})


def dispatch_admin_post(request: Request) -> Response:
    action = (request.form.get("action") or request.query_string.get("action") or "").strip()
    if not action or not _ACTION_RE.match(action):
        return Response.html("<h1>400 – Invalid or missing action</h1>", status=400)
    if not _check_optional_nonce(request, action):
        return Response.html("<h1>403 – Invalid nonce</h1>", status=403)
    hook_name = f"admin_post.{action}" if request.is_authenticated else f"admin_post_nopriv.{action}"
    result = hooks.apply_filters(hook_name, _UNHANDLED, request)
    if result is _UNHANDLED:
        return Response.html(f"<h1>400 – Unknown action</h1><p>{action}</p>", status=400)
    if isinstance(result, Response):
        return result
    if isinstance(result, str) and result.startswith("/") and not result.startswith("//"):
        return Response.redirect(result)
    return Response.html(str(result or "OK"))
