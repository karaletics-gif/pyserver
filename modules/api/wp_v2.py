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
        namespaces = ["wp/v2", "pyserver/v1"]
        for spec_path, spec_methods in getattr(router, "_route_specs", []):
            if "<path:" in spec_path or spec_path in ("/wp-json", "/wp-json/"):
                continue
            if spec_path.startswith("/api/"):
                key = "/wp/v2/" + spec_path[len("/api/"):]
            elif spec_path.startswith("/wp-json/"):
                key = spec_path[len("/wp-json"):]
                parts = [p for p in key.split("/") if p]
                if len(parts) >= 2 and (
                    (parts[1].startswith("v") and parts[1][1:].isdigit())
                    or parts[1].replace(".", "", 1).isdigit()
                ):
                    ns = f"{parts[0]}/{parts[1]}"
                    if ns not in namespaces:
                        namespaces.append(ns)
            else:
                continue
            existing = routes_info.get(key)
            merged = list(existing["methods"]) if existing else []
            for m in spec_methods:
                if m not in merged:
                    merged.append(m)
            routes_info[key] = {"methods": merged}
        return Response.json({
            "name": Setting.get_value("site_name", "PyServer"),
            "description": Setting.get_value("site_tagline", ""),
            "url": base,
            "home": base,
            "namespaces": namespaces,
            "authentication": {
                "application-passwords": {"endpoints": {"authorization": f"{base}/py-admin/profile.py"}},
                "session-token": {"header": "X-Session-Token"},
            },
            "routes": dict(sorted(routes_info.items())),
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

    # ── Block Types, Patterns & Reusable/Synced Blocks ────────────────────────

    @router.get("/api/block-types")
    def api_block_types(request: Request) -> Response:
        from blocks.registry import block_registry
        cat = request.query_string.get("category", "").strip() or None
        return Response.json({"data": block_registry.list_public(category=cat)})

    @router.get("/api/block-types/<namespace>/<name>")
    def api_block_type_detail(request: Request, namespace: str, name: str) -> Response:
        from blocks.registry import block_registry
        spec = block_registry.get(f"{namespace}/{name}")
        if not spec:
            return _json_err("Block type not found.", "NOT_FOUND", 404)
        data = {k: v for k, v in spec.items() if k != "render_callback"}
        return Response.json({"data": data})

    @router.get("/api/block-patterns/patterns")
    def api_block_patterns(request: Request) -> Response:
        from blocks.registry import list_all_patterns
        cat = request.query_string.get("category", "").strip() or None
        return Response.json({"data": list_all_patterns(category=cat)})

    @router.get("/api/block-patterns/categories")
    def api_block_pattern_categories(request: Request) -> Response:
        from blocks.registry import block_registry
        return Response.json({"data": block_registry.list_pattern_categories()})

    def _pattern_to_dict(p: Post) -> dict:
        return {
            "id": p.id,
            "title": p.title,
            "slug": p.slug,
            "status": p.status,
            "content": p.body or "",
            "excerpt": p.excerpt or "",
            "author_id": p.author_id,
            "created_at": p.created_at,
        }

    @router.route("/api/blocks", methods=["GET", "POST"])
    def api_blocks(request: Request) -> Response:
        if request.method == "GET":
            qs = QuerySet(Post).filter(content_type="pattern")
            if not (request.is_authenticated and can(request.user, "edit_posts")):
                qs = qs.filter(status="published")
            rows = qs.order_by("-id").all()
            return Response.json({"data": [_pattern_to_dict(p) for p in rows], "total": len(rows)})
        if not request.is_authenticated:
            return _json_err("Authentication required.", "UNAUTHENTICATED", 401)
        if not can(request.user, "edit_posts"):
            return _json_err("Requires edit_posts capability.", "FORBIDDEN", 403)
        raw = request.json
        if not isinstance(raw, dict):
            return _json_err("JSON body must be an object.", "VALIDATION_ERROR", 400)
        title = str(raw.get("title") or "").strip()
        if not title:
            return _json_err("title is required.", "VALIDATION_ERROR", 400)
        from cms.content.slugs import unique_slug
        status = str(raw.get("status") or "published").strip()
        if status not in ("draft", "published"):
            status = "published"
        content = str(raw.get("content") or raw.get("body") or "")
        p = QuerySet(Post).create(
            title=title,
            slug=unique_slug(str(raw.get("slug") or title), table="posts"),
            body=content,
            excerpt=str(raw.get("excerpt") or ""),
            content_type="pattern",
            author_id=request.user.id,
            status=status,
            revision=1,
        )
        return Response.json({"data": _pattern_to_dict(p)}, status=201)

    @router.route("/api/blocks/<block_id>", methods=["GET", "PUT", "PATCH", "DELETE"])
    def api_block_detail(request: Request, block_id: str) -> Response:
        try:
            bid = int(block_id)
        except ValueError:
            return _json_err("Invalid block ID.", "INVALID_PARAM", 400)
        p = QuerySet(Post).filter(id=bid, content_type="pattern").first()
        if not p:
            return _json_err("Block pattern not found.", "NOT_FOUND", 404)
        if request.method == "GET":
            if p.status != "published" and not (request.is_authenticated and can(request.user, "edit_posts")):
                return _json_err("Block pattern not found.", "NOT_FOUND", 404)
            return Response.json({"data": _pattern_to_dict(p)})
        if not request.is_authenticated:
            return _json_err("Authentication required.", "UNAUTHENTICATED", 401)
        if not can(request.user, "edit_posts"):
            return _json_err("Requires edit_posts capability.", "FORBIDDEN", 403)
        if request.method == "DELETE":
            p.delete()
            return Response.json({"deleted": True, "id": bid})
        raw = request.json
        if not isinstance(raw, dict):
            return _json_err("JSON body must be an object.", "VALIDATION_ERROR", 400)
        if "title" in raw and str(raw["title"]).strip():
            p.title = str(raw["title"]).strip()
        if "content" in raw or "body" in raw:
            p.body = str(raw.get("content", raw.get("body", "")))
        if "excerpt" in raw:
            p.excerpt = str(raw["excerpt"] or "")
        if "status" in raw and str(raw["status"]) in ("draft", "published"):
            p.status = str(raw["status"])
        p.save()
        return Response.json({"data": _pattern_to_dict(p)})

    # ── FSE Templates, Template Parts, Global Styles & Font Library ──────────

    def _fse_collection(request: Request, kind: str) -> Response:
        from blocks.global_styles import list_fse_items, save_fse_item
        if request.method == "GET":
            items = list_fse_items(kind)
            return Response.json({"data": items, "total": len(items)})
        if not request.is_authenticated:
            return _json_err("Authentication required.", "UNAUTHENTICATED", 401)
        if not can(request.user, "manage_settings"):
            return _json_err("Requires manage_settings capability.", "FORBIDDEN", 403)
        raw = request.json
        if not isinstance(raw, dict) or not str(raw.get("slug") or raw.get("title") or "").strip():
            return _json_err("slug or title is required.", "VALIDATION_ERROR", 400)
        item = save_fse_item(
            kind,
            str(raw.get("slug") or ""),
            str(raw.get("title") or ""),
            str(raw.get("content") or ""),
            user_id=request.user.id,
            area=str(raw.get("area") or ""),
        )
        return Response.json({"data": item}, status=201)

    def _fse_detail(request: Request, kind: str, ident: str) -> Response:
        from blocks.global_styles import delete_fse_item, get_fse_item, save_fse_item
        if request.method == "GET":
            item = get_fse_item(kind, ident)
            return Response.json({"data": item}) if item else _json_err("Not found.", "NOT_FOUND", 404)
        if not request.is_authenticated:
            return _json_err("Authentication required.", "UNAUTHENTICATED", 401)
        if not can(request.user, "manage_settings"):
            return _json_err("Requires manage_settings capability.", "FORBIDDEN", 403)
        if request.method == "DELETE":
            ok = delete_fse_item(kind, ident)
            return Response.json({"deleted": True}) if ok else _json_err("Not found.", "NOT_FOUND", 404)
        raw = request.json
        if not isinstance(raw, dict):
            return _json_err("JSON body must be an object.", "VALIDATION_ERROR", 400)
        existing = get_fse_item(kind, ident) or {"slug": ident, "title": ident.title(), "content": "", "area": ""}
        item = save_fse_item(
            kind,
            existing["slug"],
            str(raw.get("title", existing["title"])),
            str(raw.get("content", existing["content"])),
            user_id=request.user.id,
            area=str(raw.get("area", existing.get("area", ""))),
        )
        return Response.json({"data": item})

    @router.route("/api/templates", methods=["GET", "POST"])
    def api_templates(request: Request) -> Response:
        return _fse_collection(request, "wp_template")

    @router.route("/api/templates/<ident>", methods=["GET", "PUT", "PATCH", "DELETE"])
    def api_template_detail(request: Request, ident: str) -> Response:
        return _fse_detail(request, "wp_template", ident)

    @router.route("/api/template-parts", methods=["GET", "POST"])
    def api_template_parts(request: Request) -> Response:
        return _fse_collection(request, "wp_template_part")

    @router.route("/api/template-parts/<ident>", methods=["GET", "PUT", "PATCH", "DELETE"])
    def api_template_part_detail(request: Request, ident: str) -> Response:
        return _fse_detail(request, "wp_template_part", ident)

    @router.route("/api/global-styles", methods=["GET", "POST", "PUT", "PATCH"])
    def api_global_styles(request: Request) -> Response:
        from blocks.global_styles import generate_global_styles_css, get_global_styles, save_global_styles
        tdir = loader.active.path if (loader and loader.active) else None
        if request.method == "GET":
            data = get_global_styles(tdir)
            data["css"] = generate_global_styles_css(tdir)
            return Response.json({"data": data})
        if not request.is_authenticated:
            return _json_err("Authentication required.", "UNAUTHENTICATED", 401)
        if not can(request.user, "manage_settings"):
            return _json_err("Requires manage_settings capability.", "FORBIDDEN", 403)
        raw = request.json
        if not isinstance(raw, dict):
            return _json_err("JSON body must be an object.", "VALIDATION_ERROR", 400)
        return Response.json({"data": save_global_styles(raw, user_id=request.user.id)})

    @router.get("/api/global-styles/revisions")
    def api_global_styles_revisions(request: Request) -> Response:
        from blocks.global_styles import get_global_styles_revisions
        if not request.is_authenticated:
            return _json_err("Authentication required.", "UNAUTHENTICATED", 401)
        if not can(request.user, "manage_settings"):
            return _json_err("Requires manage_settings capability.", "FORBIDDEN", 403)
        return Response.json({"data": get_global_styles_revisions()})

    @router.route("/api/font-families", methods=["GET", "POST"])
    def api_font_families(request: Request) -> Response:
        from blocks.global_styles import list_font_families, register_font_family
        if request.method == "GET":
            return Response.json({"data": list_font_families()})
        if not request.is_authenticated:
            return _json_err("Authentication required.", "UNAUTHENTICATED", 401)
        if not can(request.user, "manage_settings"):
            return _json_err("Requires manage_settings capability.", "FORBIDDEN", 403)
        raw = request.json
        if not isinstance(raw, dict):
            return _json_err("JSON body must be an object.", "VALIDATION_ERROR", 400)
        try:
            fam = register_font_family(
                str(raw.get("name") or ""),
                list(raw.get("font_faces") or []),
                user_id=request.user.id,
            )
            return Response.json({"data": fam}, status=201)
        except ValueError as exc:
            return _json_err(str(exc), "VALIDATION_ERROR", 400)

    @router.route("/api/font-families/<font_id>", methods=["DELETE"])
    def api_font_family_delete(request: Request, font_id: str) -> Response:
        from blocks.global_styles import delete_font_family
        if not request.is_authenticated:
            return _json_err("Authentication required.", "UNAUTHENTICATED", 401)
        if not can(request.user, "manage_settings"):
            return _json_err("Requires manage_settings capability.", "FORBIDDEN", 403)
        if not font_id.isdigit():
            return _json_err("Invalid font ID.", "INVALID_PARAM", 400)
        ok = delete_font_family(int(font_id))
        return Response.json({"deleted": True}) if ok else _json_err("Not found.", "NOT_FOUND", 404)

    # ── Icons, Command Palette & Editorial Notes ─────────────────────────────

    @router.get("/api/icons")
    def api_icons(request: Request) -> Response:
        from blocks.icons import get_icon_svg, list_icons
        return Response.json({"data": {name: get_icon_svg(name) for name in list_icons()}})

    @router.get("/api/commands")
    def api_commands(request: Request) -> Response:
        if not request.is_authenticated:
            return _json_err("Authentication required.", "UNAUTHENTICATED", 401)
        cmds = [
            {"id": "dashboard", "label": "Go to Dashboard", "url": "/py-admin/index.py", "cap": "read"},
            {"id": "new-post", "label": "Add New Post", "url": "/posts/new", "cap": "edit_posts"},
            {"id": "posts", "label": "All Posts", "url": "/py-admin/edit.py", "cap": "edit_posts"},
            {"id": "pages", "label": "All Pages", "url": "/py-admin/edit.py?post_type=page", "cap": "edit_pages"},
            {"id": "media", "label": "Media Library", "url": "/py-admin/upload.py", "cap": "upload_files"},
            {"id": "comments", "label": "Comments Moderation", "url": "/py-admin/edit-comments.py", "cap": "moderate_comments"},
            {"id": "site-editor", "label": "Open Site Editor (FSE)", "url": "/py-admin/site-editor.py", "cap": "manage_settings"},
            {"id": "customizer", "label": "Customize Theme", "url": "/py-admin/customize.py", "cap": "manage_settings"},
            {"id": "plugins", "label": "Manage Plugins", "url": "/py-admin/plugins.py", "cap": "activate_plugins"},
            {"id": "site-health", "label": "Site Health", "url": "/py-admin/site-health.py", "cap": "manage_options"},
            {"id": "audit-log", "label": "Security Audit Log", "url": "/py-admin/audit-log.py", "cap": "manage_options"},
            {"id": "settings", "label": "General Settings", "url": "/py-admin/options-general.py", "cap": "manage_options"},
        ]
        allowed = [c for c in cmds if can(request.user, c["cap"])]
        return Response.json({"data": allowed})

    @router.route("/api/posts/<post_id>/notes", methods=["GET", "POST"])
    def api_post_notes(request: Request, post_id: str) -> Response:
        from blocks.notes import add_note, list_notes
        if not request.is_authenticated:
            return _json_err("Authentication required.", "UNAUTHENTICATED", 401)
        if not can(request.user, "edit_posts"):
            return _json_err("Requires edit_posts capability.", "FORBIDDEN", 403)
        if not post_id.isdigit():
            return _json_err("Invalid post ID.", "INVALID_PARAM", 400)
        pid = int(post_id)
        if request.method == "GET":
            return Response.json({"data": list_notes(pid)})
        raw = request.json
        if not isinstance(raw, dict):
            return _json_err("JSON body must be an object.", "VALIDATION_ERROR", 400)
        try:
            note = add_note(pid, request.user.id, str(raw.get("text") or ""), block_id=str(raw.get("block_id") or ""))
            return Response.json({"data": note}, status=201)
        except ValueError as exc:
            return _json_err(str(exc), "VALIDATION_ERROR", 400)

    @router.route("/api/posts/<post_id>/notes/<note_id>", methods=["PATCH", "DELETE"])
    def api_post_note_detail(request: Request, post_id: str, note_id: str) -> Response:
        from blocks.notes import delete_note, resolve_note
        if not request.is_authenticated:
            return _json_err("Authentication required.", "UNAUTHENTICATED", 401)
        if not can(request.user, "edit_posts"):
            return _json_err("Requires edit_posts capability.", "FORBIDDEN", 403)
        if not post_id.isdigit():
            return _json_err("Invalid post ID.", "INVALID_PARAM", 400)
        pid = int(post_id)
        if request.method == "DELETE":
            ok = delete_note(pid, note_id)
            return Response.json({"deleted": True}) if ok else _json_err("Note not found.", "NOT_FOUND", 404)
        raw = request.json or {}
        note = resolve_note(pid, note_id, resolved=bool(raw.get("resolved", True)))
        return Response.json({"data": note}) if note else _json_err("Note not found.", "NOT_FOUND", 404)

    @router.post("/api/posts/<post_id>/notes/<note_id>/react")
    def api_post_note_react(request: Request, post_id: str, note_id: str) -> Response:
        from blocks.notes import toggle_reaction
        if not request.is_authenticated:
            return _json_err("Authentication required.", "UNAUTHENTICATED", 401)
        if not can(request.user, "edit_posts"):
            return _json_err("Requires edit_posts capability.", "FORBIDDEN", 403)
        if not post_id.isdigit():
            return _json_err("Invalid post ID.", "INVALID_PARAM", 400)
        raw = request.json
        if not isinstance(raw, dict):
            return _json_err("JSON body must be an object.", "VALIDATION_ERROR", 400)
        try:
            note = toggle_reaction(int(post_id), note_id, str(raw.get("emoji") or ""), request.user.id)
            return Response.json({"data": note}) if note else _json_err("Note not found.", "NOT_FOUND", 404)
        except ValueError as exc:
            return _json_err(str(exc), "VALIDATION_ERROR", 400)

    # ── Abilities API (/wp-abilities/v1/*) & Connectors ──────────────────────

    @router.get("/wp-json/wp-abilities/v1/abilities")
    def api_abilities_list(request: Request) -> Response:
        from blocks.abilities import ability_registry
        cat = request.query_string.get("category", "").strip() or None
        return Response.json({"data": ability_registry.list_public(category=cat)})

    @router.get("/wp-json/wp-abilities/v1/abilities/<ns>/<name>")
    def api_ability_detail(request: Request, ns: str, name: str) -> Response:
        from blocks.abilities import ability_registry
        entry = ability_registry.get(f"{ns}/{name}")
        if not entry:
            return _json_err("Ability not found.", "NOT_FOUND", 404)
        return Response.json({"data": ability_registry.public_dict(entry)})

    @router.post("/wp-json/wp-abilities/v1/abilities/<ns>/<name>/run")
    def api_ability_run(request: Request, ns: str, name: str) -> Response:
        from blocks.abilities import AbilityError, execute_ability
        raw = request.json
        payload = raw.get("input", raw) if isinstance(raw, dict) else {}
        try:
            result = execute_ability(f"{ns}/{name}", payload, user=request.user)
            return Response.json({"ok": True, "result": result})
        except AbilityError as exc:
            return _json_err(str(exc), exc.code, exc.status)

    @router.get("/wp-json/wp-abilities/v1/mcp-tools")
    def api_mcp_tools(request: Request) -> Response:
        from blocks.abilities import ability_registry
        return Response.json({"tools": ability_registry.export_mcp_tools()})

    @router.get("/api/connectors")
    def api_connectors_list(request: Request) -> Response:
        from blocks.ai_client import list_connectors
        if not request.is_authenticated:
            return _json_err("Authentication required.", "UNAUTHENTICATED", 401)
        if not can(request.user, "manage_options"):
            return _json_err("Requires manage_options capability.", "FORBIDDEN", 403)
        return Response.json({"data": list_connectors()})

    @router.route("/api/connectors/<provider>", methods=["POST", "PUT", "PATCH", "DELETE"])
    def api_connector_mutate(request: Request, provider: str) -> Response:
        from blocks.ai_client import delete_connector, save_connector
        if not request.is_authenticated:
            return _json_err("Authentication required.", "UNAUTHENTICATED", 401)
        if not can(request.user, "manage_options"):
            return _json_err("Requires manage_options capability.", "FORBIDDEN", 403)
        if request.method == "DELETE":
            ok = delete_connector(provider)
            return Response.json({"deleted": True}) if ok else _json_err("Connector not found.", "NOT_FOUND", 404)
        raw = request.json
        if not isinstance(raw, dict):
            return _json_err("JSON body must be an object.", "VALIDATION_ERROR", 400)
        try:
            rec = save_connector(
                provider,
                api_key=raw.get("api_key"),
                model=str(raw.get("model") or ""),
                base_url=str(raw.get("base_url") or ""),
                enabled=bool(raw.get("enabled", True)),
            )
            return Response.json({"data": rec})
        except ValueError as exc:
            return _json_err(str(exc), "VALIDATION_ERROR", 400)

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
