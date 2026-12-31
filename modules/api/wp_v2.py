"""
modules/api/wp_v2.py – WordPress /wp-json/ discovery index, /wp/v2/* proxy,
users, types, statuses, settings write, themes, menus, widgets, batch/v1,
_fields projection, X-WP-Total headers, and configurable CORS middleware.
"""

from __future__ import annotations

import json
import os
from urllib.parse import urlencode

from cms.content.models import Post
from cms.content.post_types import get_post_types
from cms.content.service import VALID_STATUSES
from cms.settings.model import Setting
from cms.users.avatar import get_avatar_url
from cms.users.model import User
from core.request import Request
from core.response import Response
from core.router import Router
from database.orm import QuerySet
from modules.auth.permissions import SELF_REGISTER_ROLES, can
from modules.auth.service import AuthError, RegistrationError, delete_user, register as auth_register

WRITABLE_SETTING_KEYS = frozenset({
    "site_name", "site_tagline", "site_url", "admin_email",
    "timezone_string", "date_format", "time_format", "start_of_week",
    "posts_per_page", "posts_per_rss", "rss_use_excerpt", "blog_public",
    "permalink_structure", "users_can_register", "default_role",
    "show_on_front", "page_on_front", "page_for_posts",
})


def _json_err(message: str, code: str = "ERROR", status: int = 400) -> Response:
    return Response.json({"error": message, "code": code}, status=status)


def _json_setting(key: str, default):
    try:
        val = json.loads(Setting.get_value(key, "") or "")
        return val if isinstance(val, type(default)) else default
    except (ValueError, TypeError):
        return default


def _user_dict(u: User, *, include_private: bool = False) -> dict:
    data = {
        "id": u.id,
        "name": u.display_name or u.name,
        "slug": u.user_nicename or u.user_login or str(u.id),
        "url": u.user_url or "",
        "description": u.bio or "",
        "avatar_urls": {"48": get_avatar_url(u, size=48), "96": get_avatar_url(u, size=96)},
    }
    if include_private:
        data.update({
            "username": u.user_login or u.email,
            "email": u.email,
            "role": u.role,
            "active": bool(u.active),
            "created_at": u.created_at,
        })
    return data


def project_fields(payload, fields_csv: str):
    """Apply WordPress-style ?_fields=a,b projection to JSON dict or {"data": ...}."""
    if not fields_csv:
        return payload
    wanted = {f.strip() for f in fields_csv.split(",") if f.strip()}
    if not wanted:
        return payload
    if isinstance(payload, dict) and "data" in payload:
        target = payload["data"]
        if isinstance(target, list):
            return {**payload, "data": [{k: v for k, v in item.items() if k in wanted} if isinstance(item, dict) else item for item in target]}
        if isinstance(target, dict):
            return {**payload, "data": {k: v for k, v in target.items() if k in wanted}}
    if isinstance(payload, dict):
        return {k: v for k, v in payload.items() if k in wanted}
    return payload


def _apply_cors(request: Request, response: Response) -> Response:
    configured = (os.environ.get("CORS_ORIGINS") or "").strip()
    if not configured:
        return response
    origin = request.header("Origin", "")
    allowed = [o.strip() for o in configured.split(",") if o.strip()]
    allow_val = ""
    if "*" in allowed:
        allow_val = "*"
    elif origin and origin in allowed:
        allow_val = origin
        response.set_header("Vary", "Origin")
    if allow_val:
        response.set_header("Access-Control-Allow-Origin", allow_val)
        response.set_header("Access-Control-Allow-Methods", "GET, POST, PUT, PATCH, DELETE, OPTIONS")
        response.set_header("Access-Control-Allow-Headers", "Authorization, Content-Type, X-Session-Token, X-CSRF-Token")
        response.set_header("Access-Control-Expose-Headers", "X-WP-Total, X-WP-TotalPages")
    return response


class APICORSMiddleware:
    """Handle OPTIONS preflight & CORS headers for /api/* and /wp-json/*."""

    def __init__(self, inner) -> None:
        self._inner = inner

    def dispatch(self, request: Request) -> Response:
        is_api = request.path.startswith("/api/") or request.path.startswith("/wp-json")
        if is_api and request.method == "OPTIONS":
            resp = Response(body="", status=204, content_type="text/plain; charset=utf-8")
            return _apply_cors(request, resp)
        resp = self._inner.dispatch(request)
        if is_api:
            _apply_cors(request, resp)
        return resp


def _decorate_json_response(resp: Response, fields_csv: str) -> Response:
    if "application/json" not in (resp.content_type or ""):
        return resp
    try:
        parsed = json.loads(resp.body)
    except (ValueError, TypeError):
        return resp
    if isinstance(parsed, dict) and "total" in parsed and "per_page" in parsed:
        total = int(parsed.get("total") or 0)
        per_page = max(1, int(parsed.get("per_page") or 10))
        pages = (total + per_page - 1) // per_page if total else 0
        resp.set_header("X-WP-Total", str(total))
        resp.set_header("X-WP-TotalPages", str(pages))
    if fields_csv:
        resp.body = json.dumps(project_fields(parsed, fields_csv), default=str)
    return resp


def register_wp_v2_routes(router: Router, loader=None, plugin_loader=None) -> None:
    # ── Discovery index ───────────────────────────────────────────────────────

    def _discovery(request: Request) -> Response:
        host = request.header("Host", "localhost:8080")
        proto = request.header("X-Forwarded-Proto", "http").split(",")[0].strip() or "http"
        base = f"{proto}://{host}"
        routes_info = {
            "/wp/v2/posts": {"methods": ["GET", "POST"]},
            "/wp/v2/pages": {"methods": ["GET", "POST"]},
            "/wp/v2/media": {"methods": ["GET", "POST"]},
            "/wp/v2/comments": {"methods": ["GET", "POST"]},
            "/wp/v2/categories": {"methods": ["GET", "POST"]},
            "/wp/v2/tags": {"methods": ["GET", "POST"]},
            "/wp/v2/taxonomies": {"methods": ["GET"]},
            "/wp/v2/users": {"methods": ["GET", "POST"]},
            "/wp/v2/users/me": {"methods": ["GET"]},
            "/wp/v2/types": {"methods": ["GET"]},
            "/wp/v2/statuses": {"methods": ["GET"]},
            "/wp/v2/settings": {"methods": ["GET", "POST", "PUT", "PATCH"]},
            "/wp/v2/themes": {"methods": ["GET"]},
            "/wp/v2/plugins": {"methods": ["GET"]},
            "/wp/v2/menus": {"methods": ["GET"]},
            "/wp/v2/menu-locations": {"methods": ["GET"]},
            "/wp/v2/sidebars": {"methods": ["GET"]},
            "/wp/v2/widgets": {"methods": ["GET"]},
            "/wp/v2/search": {"methods": ["GET"]},
            "/wp/v2/batch/v1": {"methods": ["POST"]},
        }
        return Response.json({
            "name": Setting.get_value("site_name", "PyServer"),
            "description": Setting.get_value("site_tagline", ""),
            "url": base,
            "home": base,
            "namespaces": ["wp/v2", "pyserver/v1"],
            "authentication": {
                "application-passwords": {"endpoints": {"authorization": f"{base}/py-admin/profile.py"}},
                "session-token": {"header": "X-Session-Token"},
            },
            "routes": routes_info,
        })

    router.get("/wp-json")(_discovery)
    router.get("/wp-json/")(_discovery)

    # ── Post types & statuses ─────────────────────────────────────────────────

    @router.get("/api/types")
    def api_types(request: Request) -> Response:
        out = {}
        for slug, cfg in get_post_types().items():
            out[slug] = {
                "slug": slug,
                "name": cfg["label"],
                "singular": cfg["singular"],
                "public": bool(cfg["public"]),
                "builtin": bool(cfg["builtin"]),
                "rest_base": "posts" if slug == "post" else ("pages" if slug == "page" else slug),
            }
        return Response.json({"data": out})

    @router.get("/api/statuses")
    def api_statuses(request: Request) -> Response:
        out = {
            st: {"slug": st, "name": st.replace("-", " ").title(), "public": st == "published"}
            for st in sorted(VALID_STATUSES)
        }
        return Response.json({"data": out})

    # ── Users API ─────────────────────────────────────────────────────────────

    @router.route("/api/users", methods=["GET", "POST"])
    def api_users_collection(request: Request) -> Response:
        if request.method == "POST":
            if not request.is_authenticated:
                return _json_err("Authentication required.", "UNAUTHENTICATED", 401)
            if not can(request.user, "create_users"):
                return _json_err("Requires create_users capability.", "FORBIDDEN", 403)
            raw = request.json
            if not isinstance(raw, dict):
                return _json_err("JSON body must be an object.", "INVALID_JSON", 400)
            try:
                u = auth_register(
                    str(raw.get("name", "")),
                    str(raw.get("email", "")),
                    str(raw.get("password", "")),
                    role=str(raw.get("role", "subscriber")),
                    username=str(raw.get("username", "")),
                    bio=str(raw.get("description", "")),
                )
                return Response.json({"data": _user_dict(u, include_private=True)}, status=201)
            except RegistrationError as exc:
                return _json_err(str(exc), "VALIDATION_ERROR", 400)

        can_list = request.is_authenticated and can(request.user, "list_users")
        if can_list:
            users = QuerySet(User).order_by("name").all()
        else:
            pub_ids = {p.author_id for p in QuerySet(Post).filter(content_type="post", status="published").all()}
            users = [u for u in QuerySet(User).filter(active=1).order_by("name").all() if u.id in pub_ids]
        return Response.json({
            "data": [_user_dict(u, include_private=can_list) for u in users],
            "total": len(users),
            "page": 1,
            "per_page": max(1, len(users)),
        })

    @router.route("/api/users/<uid>", methods=["GET", "PUT", "PATCH", "DELETE"])
    def api_user_resource(request: Request, uid: str) -> Response:
        if not uid.isdigit():
            return _json_err("User not found.", "NOT_FOUND", 404)
        u = QuerySet(User).filter(id=int(uid)).first()
        if u is None:
            return _json_err("User not found.", "NOT_FOUND", 404)
        is_self = request.is_authenticated and request.user.id == u.id
        can_edit = request.is_authenticated and (is_self or can(request.user, "edit_users"))
        if request.method == "GET":
            return Response.json({"data": _user_dict(u, include_private=can_edit)})
        if not request.is_authenticated:
            return _json_err("Authentication required.", "UNAUTHENTICATED", 401)
        if request.method == "DELETE":
            if not can(request.user, "delete_users"):
                return _json_err("Requires delete_users capability.", "FORBIDDEN", 403)
            reassign = request.query_string.get("reassign", "")
            try:
                delete_user(u.id, request.user, reassign_to=int(reassign) if reassign.isdigit() else None)
                return Response.json({"deleted": True, "id": u.id})
            except AuthError as exc:
                return _json_err(str(exc), "VALIDATION_ERROR", 400)
        if not can_edit:
            return _json_err("Forbidden.", "FORBIDDEN", 403)
        raw = request.json
        if not isinstance(raw, dict):
            return _json_err("JSON body must be an object.", "INVALID_JSON", 400)
        if isinstance(raw.get("name"), str) and raw["name"].strip():
            u.display_name = raw["name"].strip()
            u.name = u.display_name
        if isinstance(raw.get("description"), str):
            u.bio = raw["description"].strip()
        if isinstance(raw.get("url"), str):
            from modules.admin.customizer import clean_url
            safe = clean_url(raw["url"].strip())
            if safe is None:
                return _json_err("Invalid URL.", "VALIDATION_ERROR", 400)
            u.user_url = safe
        u.save()
        return Response.json({"data": _user_dict(u, include_private=True)})

    # ── Themes API ────────────────────────────────────────────────────────────

    @router.get("/api/themes")
    def api_themes_list(request: Request) -> Response:
        if not request.is_authenticated:
            return _json_err("Authentication required.", "UNAUTHENTICATED", 401)
        if not can(request.user, "switch_themes"):
            return _json_err("Requires switch_themes capability.", "FORBIDDEN", 403)
        if loader is None:
            return Response.json({"data": []})
        active_slug = loader.active.slug
        items = [
            {
                "slug": t.slug,
                "name": t.name,
                "version": t.version,
                "author": t.author,
                "description": t.description,
                "status": "active" if t.slug == active_slug else "inactive",
            }
            for t in loader.available()
        ]
        return Response.json({"data": items, "active": active_slug})

    @router.post("/api/themes/<slug>/activate")
    def api_theme_activate(request: Request, slug: str) -> Response:
        if not request.is_authenticated:
            return _json_err("Authentication required.", "UNAUTHENTICATED", 401)
        if not can(request.user, "switch_themes"):
            return _json_err("Requires switch_themes capability.", "FORBIDDEN", 403)
        from blocks.theme_loader import ThemeError
        try:
            loader.switch(slug)
            Setting.set_value("active_theme", slug)
            return Response.json({"ok": True, "active": slug})
        except ThemeError as exc:
            return _json_err(str(exc), "VALIDATION_ERROR", 400)

    # ── Menus, Locations, Sidebars & Widgets API ──────────────────────────────

    @router.get("/api/menus")
    def api_menus(request: Request) -> Response:
        return Response.json({"data": _json_setting("nav_menus", {})})

    @router.get("/api/menu-locations")
    def api_menu_locations(request: Request) -> Response:
        menus = _json_setting("nav_menus", {})
        return Response.json({"data": {k: {"name": k, "count": len(v)} for k, v in menus.items()}})

    @router.get("/api/sidebars")
    def api_sidebars(request: Request) -> Response:
        areas = loader.active.widget_areas if (loader and loader.active) else {"sidebar": "Sidebar", "footer": "Footer"}
        stored = _json_setting("widgets", {})
        return Response.json({"data": [
            {"id": aid, "name": label, "widget_count": len(stored.get(aid, []))}
            for aid, label in areas.items()
        ]})

    @router.get("/api/widgets")
    def api_widgets(request: Request) -> Response:
        return Response.json({"data": _json_setting("widgets", {})})

    # ── Batch v1 endpoint ─────────────────────────────────────────────────────

    @router.get("/api/site-health")
    @router.get("/wp-json/wp-site-health/v1/tests")
    def api_site_health(request: Request) -> Response:
        if not request.is_authenticated:
            return _json_err("Authentication required.", "UNAUTHENTICATED", 401)
        if not can(request.user, "manage_options"):
            return _json_err("Requires manage_options capability.", "FORBIDDEN", 403)
        from modules.admin.tools_services import run_site_health
        return Response.json(run_site_health(loader=loader, plugin_loader=plugin_loader))

    @router.post("/api/batch/v1")
    def api_batch(request: Request) -> Response:
        raw = request.json
        if not isinstance(raw, dict) or not isinstance(raw.get("requests"), list):
            return _json_err("JSON body must contain a 'requests' list.", "VALIDATION_ERROR", 400)
        reqs = raw["requests"][:25]
        responses = []
        for item in reqs:
            if not isinstance(item, dict) or not isinstance(item.get("path"), str):
                responses.append({"status": 400, "body": {"error": "Invalid sub-request."}})
                continue
            sub_method = str(item.get("method", "GET")).upper()
            sub_path = item["path"]
            if sub_path.startswith("/wp-json/wp/v2/"):
                sub_path = "/api/" + sub_path[len("/wp-json/wp/v2/"):]
            if not sub_path.startswith("/api/") or sub_path.startswith("/api/batch"):
                responses.append({"status": 400, "body": {"error": "Batch supports /api/* or /wp-json/wp/v2/* paths only."}})
                continue
            sub_body = json.dumps(item["body"]).encode("utf-8") if item.get("body") is not None else b""
            sub_hdrs = {"Content-Type": "application/json", **(item.get("headers") or {})}
            sub_req = Request(sub_method, sub_path, sub_hdrs, sub_body)
            sub_req.user = request.user
            sub_req.is_authenticated = request.is_authenticated
            sub_req.is_admin = request.is_admin
            sub_req._auth_user_resolved = True
            sub_req._auth_via_app_password = getattr(request, "_auth_via_app_password", False)
            sub_resp = router.dispatch(sub_req)
            try:
                parsed_body = json.loads(sub_resp.body)
            except (ValueError, TypeError):
                parsed_body = sub_resp.body
            responses.append({"status": sub_resp.status, "body": parsed_body})
        return Response.json({"responses": responses})

    # ── /wp-json/wp/v2/* proxy aliases ────────────────────────────────────────

    @router.route("/wp-json/wp/v2/<path:rest>", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    def wp_v2_proxy(request: Request, rest: str) -> Response:
        clean_rest = rest.strip("/")
        qs = urlencode(request.query_string) if request.query_string else ""
        target = f"/api/{clean_rest}" + (f"?{qs}" if qs else "")
        sub = Request(request.method, target, dict(request.headers), request.body)
        sub.user = request.user
        sub.is_authenticated = request.is_authenticated
        sub.is_admin = request.is_admin
        sub._auth_user_resolved = True
        sub._auth_via_app_password = getattr(request, "_auth_via_app_password", False)
        resp = router.dispatch(sub)
        return _decorate_json_response(resp, request.query_string.get("_fields", ""))
