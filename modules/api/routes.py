"""
modules/api/routes.py – JSON REST API for PyServer.

Endpoints
---------
  GET  /api/posts              list published posts (paginated)
  GET  /api/posts/<slug>       single post
  POST /api/posts              create post          [write_post]
  PUT  /api/posts/<slug>       update post          [write_post]
  DEL  /api/posts/<slug>       delete post          [delete_post]

  GET  /api/settings           public site settings
  GET  /api/health             health check

All endpoints return JSON.  Auth via session cookie (same as browser),
or X-Session-Token header for API clients.

Error shape: {"error": "message", "code": "SNAKE_CASE"}
Success list: {"data": [...], "total": N, "page": P, "per_page": PP}
Success item: {"data": {...}}
"""

from __future__ import annotations

from core.response  import Response
from core.request   import Request
from core.router    import Router

from modules.auth.permissions import can
from cms.content.service  import (
    list_posts, get_post_by_slug, create_post, update_post,
    delete_post, NotFoundError, ValidationError,
)
from cms.settings.model   import Setting


# ── Helpers ───────────────────────────────────────────────────────────────────

def _json_err(message: str, code: str = "ERROR", status: int = 400) -> Response:
    return Response.json({"error": message, "code": code}, status=status)


def _require_auth(request) -> Response | None:
    """Return a 401 response if not authenticated, else None."""
    if not request.is_authenticated:
        return _json_err("Authentication required.", "UNAUTHENTICATED", 401)
    return None


def _require_cap(request, capability: str) -> Response | None:
    """Return a 403 response if user lacks capability, else None."""
    if not can(request.user, capability):
        return _json_err(
            f"Requires capability: {capability}", "FORBIDDEN", 403
        )
    return None


def _post_to_dict(post) -> dict:
    from cms.content.service import get_featured_image_url, get_sticky_post_ids
    from cms.taxonomy.service import get_object_terms
    cats = [
        {"id": t["term_id"], "name": t["name"], "slug": t["slug"]}
        for t in get_object_terms(post.id, "category")
    ]
    tags = [
        {"id": t["term_id"], "name": t["name"], "slug": t["slug"]}
        for t in get_object_terms(post.id, "post_tag")
    ]
    return {
        "id":                 post.id,
        "title":              post.title,
        "slug":               post.slug,
        "excerpt":            post.display_excerpt,
        "status":             post.status,
        "author_id":          post.author_id,
        "views":              post.views,
        "revision":           post.revision,
        "sticky":             post.id in set(get_sticky_post_ids()),
        "protected":          bool(post.post_password),
        "post_parent":        post.post_parent or 0,
        "menu_order":         post.menu_order or 0,
        "featured_image_url": get_featured_image_url(post.id),
        "categories":         cats,
        "tags":               tags,
        "published_at":       post.published_at,
        "created_at":         post.created_at,
        "updated_at":         post.updated_at,
    }


def _post_to_dict_full(post) -> dict:
    from cookie.formatting import render_content
    d = _post_to_dict(post)
    d.update({
        "body":          post.body,
        "body_rendered": render_content(post.body or "", post=post),
        "meta_title":    post.meta_title,
        "meta_desc":     post.meta_desc,
    })
    return d


# ── Route registration ────────────────────────────────────────────────────────

def register_api_routes(router: Router, loader=None, plugin_loader=None) -> None:
    """Call once from app.py to mount all /api/* routes."""

    def _escape_like(term: str) -> str:
        return term.replace("!", "!!").replace("%", "!%").replace("_", "!_")

    # ── Health ────────────────────────────────────────────────────────────────

    @router.get("/api/health")
    def api_health(request: Request) -> Response:
        from database.orm import get_connection
        try:
            get_connection().execute("SELECT 1")
            db_ok = True
        except Exception:
            db_ok = False
        active_theme = "unknown"
        if loader is not None:
            try:
                active_theme = loader.active.slug
            except Exception:
                active_theme = "unknown"
        return Response.json({
            "status":    "ok" if db_ok else "degraded",
            "db":        "ok" if db_ok else "error",
            "theme":     active_theme,
        })

    # ── Settings (public read / admin write) ──────────────────────────────────

    @router.route("/api/settings", methods=["GET", "POST", "PUT", "PATCH"])
    def api_settings(request: Request) -> Response:
        from modules.api.wp_v2 import WRITABLE_SETTING_KEYS, _decorate_json_response
        if request.method in ("POST", "PUT", "PATCH"):
            if err := _require_auth(request):
                return err
            if err := _require_cap(request, "manage_options"):
                return err
            raw = request.json
            if not isinstance(raw, dict):
                return _json_err("JSON body must be an object.", "INVALID_JSON", 400)
            from modules.admin.customizer import clean_url
            for key, val in raw.items():
                if key not in WRITABLE_SETTING_KEYS:
                    continue
                if key == "site_url":
                    safe = clean_url(str(val).strip())
                    if safe is None:
                        return _json_err("Invalid site_url.", "VALIDATION_ERROR", 400)
                    val = safe
                elif key == "posts_per_page":
                    try:
                        n = int(val)
                        if not 1 <= n <= 100:
                            raise ValueError()
                        val = str(n)
                    except (TypeError, ValueError):
                        return _json_err("posts_per_page must be 1–100.", "VALIDATION_ERROR", 400)
                Setting.set_value(key, val)
            return Response.json({"data": {k: Setting.get_value(k) for k in sorted(WRITABLE_SETTING_KEYS)}})
        public_keys = ("site_name", "site_tagline", "posts_per_page", "active_theme")
        resp = Response.json({
            "data": {k: Setting.get_value(k) for k in public_keys}
        })
        return _decorate_json_response(resp, request.query_string.get("_fields", ""))

    # ── Post list ─────────────────────────────────────────────────────────────

    @router.route("/api/posts", methods=["GET", "POST"])
    def api_posts_collection(request: Request) -> Response:
        if request.method == "POST":
            return api_create_post_handler(request)
        return api_list_posts_handler(request)

    def api_list_posts_handler(request: Request) -> Response:
        try:
            page     = max(1, int(request.query_string.get("page", "1")))
            per_page = min(50, max(1, int(request.query_string.get("per_page", "10"))))
        except ValueError:
            return _json_err("Invalid page or per_page parameter.", "INVALID_PARAM")

        # Only users with write_post may query draft/archived/all posts
        status = "published"
        author_id = None
        if request.query_string.get("author_id"):
            try:
                author_id = int(request.query_string["author_id"])
            except ValueError:
                return _json_err("Invalid author_id parameter.", "INVALID_PARAM")

        if request.is_authenticated and can(request.user, "write_post"):
            status_param = request.query_string.get("status", "published")
            if status_param in ("draft", "published", "pending", "private", "future", "trash", "archived", "all"):
                status = status_param if status_param != "all" else None

        cat_slug = request.query_string.get("category", "").strip()
        tag_slug = request.query_string.get("tag", "").strip()
        if cat_slug or tag_slug:
            from cms.taxonomy.service import get_objects_in_term
            tax_name, tax_val = ("category", cat_slug) if cat_slug else ("post_tag", tag_slug)
            posts, total, term = get_objects_in_term(
                tax_name, tax_val, post_type="post", status=status, page=page, per_page=per_page,
            )
            if term is None:
                return _json_err(f"{tax_name} '{tax_val}' not found.", "NOT_FOUND", 404)
            if author_id is not None:
                posts = [p for p in posts if p.author_id == author_id]
        else:
            posts, total = list_posts(
                status=status,
                author_id=author_id,
                page=page,
                per_page=per_page,
            )
        return Response.json({
            "data":     [_post_to_dict(p) for p in posts],
            "total":    total,
            "page":     page,
            "per_page": per_page,
            "pages":    (total + per_page - 1) // per_page,
        })

    # ── Single post sub-resources (registered before /api/posts/<slug>) ──────

    @router.post("/api/posts/<slug>/trash")
    def api_trash_post(request: Request, slug: str) -> Response:
        if err := _require_auth(request):
            return err
        from cms.content.service import trash_post
        try:
            post = get_post_by_slug(slug)
        except NotFoundError:
            return _json_err(f"Post '{slug}' not found.", "NOT_FOUND", 404)
        if not can(request.user, "delete_post", post):
            return _json_err("Forbidden.", "FORBIDDEN", 403)
        post = trash_post(post.id, changed_by=request.user.id)
        return Response.json({"data": _post_to_dict(post)})

    @router.post("/api/posts/<slug>/restore")
    def api_restore_post(request: Request, slug: str) -> Response:
        if err := _require_auth(request):
            return err
        from cms.content.service import restore_post
        try:
            post = get_post_by_slug(slug)
        except NotFoundError:
            return _json_err(f"Post '{slug}' not found.", "NOT_FOUND", 404)
        if not can(request.user, "delete_post", post):
            return _json_err("Forbidden.", "FORBIDDEN", 403)
        post = restore_post(post.id, changed_by=request.user.id)
        return Response.json({"data": _post_to_dict(post)})

    @router.get("/api/posts/<slug>/revisions")
    def api_post_revisions(request: Request, slug: str) -> Response:
        if err := _require_auth(request):
            return err
        from cms.content.service import get_revisions
        try:
            post = get_post_by_slug(slug)
        except NotFoundError:
            return _json_err(f"Post '{slug}' not found.", "NOT_FOUND", 404)
        if not can(request.user, "edit_post", post):
            return _json_err("Forbidden.", "FORBIDDEN", 403)
        revs = get_revisions(post.id)
        return Response.json({"data": [
            {"revision": r.revision, "title": r.title, "body": r.body,
             "status": r.status, "changed_by": r.changed_by,
             "change_note": r.change_note, "created_at": r.created_at}
            for r in revs
        ], "total": len(revs)})

    @router.route("/api/posts/<slug>/autosaves", methods=["GET", "POST"])
    def api_post_autosaves(request: Request, slug: str) -> Response:
        if err := _require_auth(request):
            return err
        from cms.content.service import get_latest_autosave, save_autosave
        try:
            post = get_post_by_slug(slug)
        except NotFoundError:
            return _json_err(f"Post '{slug}' not found.", "NOT_FOUND", 404)
        if not can(request.user, "edit_post", post):
            return _json_err("Forbidden.", "FORBIDDEN", 403)
        if request.method == "POST":
            raw = request.json
            if not isinstance(raw, dict):
                return _json_err("JSON body must be an object.", "INVALID_JSON", 400)
            from cookie.sanitizer import sanitize_for_user
            snap = save_autosave(
                post.id, request.user.id,
                raw.get("title", post.title) if isinstance(raw.get("title"), str) else post.title,
                sanitize_for_user(raw.get("body", post.body) if isinstance(raw.get("body"), str) else post.body, request.user),
                sanitize_for_user(raw.get("excerpt", post.excerpt or "") if isinstance(raw.get("excerpt"), str) else "", request.user),
            )
            return Response.json({"data": {"title": snap.title, "body": snap.body, "saved_at": snap.updated_at}}, status=201)
        snap = get_latest_autosave(post.id, request.user.id)
        if not snap:
            return Response.json({"data": None})
        return Response.json({"data": {"title": snap.title, "body": snap.body, "saved_at": snap.updated_at}})

    # ── Pages API ─────────────────────────────────────────────────────────────

    @router.route("/api/pages", methods=["GET", "POST"])
    def api_pages_collection(request: Request) -> Response:
        from cms.content.service import create_page, get_page_tree
        if request.method == "POST":
            if err := _require_auth(request):
                return err
            if err := _require_cap(request, "edit_pages"):
                return err
            raw = request.json
            if not isinstance(raw, dict):
                return _json_err("JSON body must be an object.", "INVALID_JSON", 400)
            title = raw.get("title")
            if not isinstance(title, str) or not title.strip():
                return _json_err("'title' is required.", "VALIDATION_ERROR")
            st = raw.get("status", "draft")
            if st in ("published", "private", "future") and not can(request.user, "publish_pages"):
                st = "draft"
            try:
                from cookie.sanitizer import sanitize_for_user
                pg = create_page(
                    title,
                    sanitize_for_user(raw.get("body", "") if isinstance(raw.get("body", ""), str) else "", request.user),
                    request.user.id,
                    slug=raw.get("slug") if isinstance(raw.get("slug"), str) else None,
                    status=st,
                    post_password=raw.get("post_password", "") if isinstance(raw.get("post_password", ""), str) else "",
                    post_parent=int(raw.get("post_parent", 0) or 0),
                    menu_order=int(raw.get("menu_order", 0) or 0),
                    scheduled_at=raw.get("scheduled_at") if isinstance(raw.get("scheduled_at"), str) else None,
                )
                return Response.json({"data": _post_to_dict_full(pg)}, status=201)
            except (ValueError, ValidationError) as exc:
                return _json_err(str(exc), "VALIDATION_ERROR")
        status = "published"
        if request.is_authenticated and can(request.user, "edit_pages"):
            sp = request.query_string.get("status", "published")
            if sp in ("published", "draft", "pending", "private", "future", "trash", "all"):
                status = None if sp == "all" else sp
        tree = get_page_tree(status=status)
        return Response.json({
            "data": [{**_post_to_dict(p), "depth": d} for p, d in tree],
            "total": len(tree),
        })

    @router.route("/api/pages/<slug>", methods=["GET", "PUT", "PATCH", "DELETE"])
    def api_page_resource(request: Request, slug: str) -> Response:
        from cms.content.service import get_page_by_slug, update_page
        try:
            pg = get_page_by_slug(slug)
        except NotFoundError:
            return _json_err(f"Page '{slug}' not found.", "NOT_FOUND", 404)
        if request.method == "GET":
            if not pg.is_published and not can(request.user, "read_post", pg):
                return _json_err("Page not found.", "NOT_FOUND", 404)
            return Response.json({"data": _post_to_dict_full(pg)})
        if err := _require_auth(request):
            return err
        if request.method == "DELETE":
            if not can(request.user, "delete_post", pg):
                return _json_err("Forbidden.", "FORBIDDEN", 403)
            delete_post(pg.id)
            return Response.json({"deleted": True, "slug": slug})
        if not can(request.user, "edit_post", pg):
            return _json_err("Forbidden.", "FORBIDDEN", 403)
        raw = request.json
        if not isinstance(raw, dict):
            return _json_err("JSON body must be an object.", "INVALID_JSON", 400)
        new_st = raw.get("status")
        if new_st is not None and new_st != pg.status and not can(request.user, "publish_post", pg):
            return _json_err("Requires publish_pages capability.", "FORBIDDEN", 403)
        try:
            from cookie.sanitizer import sanitize_for_user
            pg = update_page(
                pg.id, changed_by=request.user.id,
                title=raw.get("title") if isinstance(raw.get("title"), str) else None,
                body=sanitize_for_user(raw["body"], request.user) if isinstance(raw.get("body"), str) else None,
                slug=raw.get("slug") if isinstance(raw.get("slug"), str) else None,
                status=new_st,
                post_password=raw.get("post_password") if isinstance(raw.get("post_password"), str) else None,
                post_parent=int(raw["post_parent"]) if "post_parent" in raw and raw["post_parent"] is not None else None,
                menu_order=int(raw["menu_order"]) if "menu_order" in raw and raw["menu_order"] is not None else None,
                scheduled_at=raw.get("scheduled_at") if isinstance(raw.get("scheduled_at"), str) else None,
            )
            return Response.json({"data": _post_to_dict_full(pg)})
        except (ValueError, ValidationError) as exc:
            return _json_err(str(exc), "VALIDATION_ERROR")

    # ── Single post ───────────────────────────────────────────────────────────

    @router.route("/api/posts/<slug>", methods=["GET","PUT","PATCH","DELETE"])
    def api_post_resource(request: Request, slug: str) -> Response:
        if request.method in ("PUT","PATCH"):
            return api_update_post_handler(request, slug)
        if request.method == "DELETE":
            return api_delete_post_handler(request, slug)
        return api_get_post_handler(request, slug)

    def api_get_post_handler(request: Request, slug: str) -> Response:
        try:
            post = get_post_by_slug(slug)
        except NotFoundError:
            return _json_err(f"Post '{slug}' not found.", "NOT_FOUND", 404)

        if not post.is_published and not can(request.user, "read_post", post):
            return _json_err("Post not found.", "NOT_FOUND", 404)

        return Response.json({"data": _post_to_dict_full(post)})

    # ── Create post ───────────────────────────────────────────────────────────

    def api_create_post_handler(request: Request) -> Response:
        if err := _require_auth(request):     return err
        if err := _require_cap(request, "write_post"): return err

        raw = request.json
        if raw is None:
            body = {}
        elif not isinstance(raw, dict):
            return _json_err("JSON body must be an object.", "INVALID_JSON", 400)
        else:
            body = raw

        raw_title = body.get("title")
        raw_text  = body.get("body")
        if not isinstance(raw_title, str) or not raw_title.strip():
            return _json_err("'title' is required.", "VALIDATION_ERROR")
        if not isinstance(raw_text, str) or not raw_text.strip():
            return _json_err("'body' is required.",  "VALIDATION_ERROR")
        title = raw_title.strip()
        text  = raw_text.strip()

        status = body.get("status", "draft")
        if status in ("published", "archived") and not can(request.user, "publish_post"):
            status = "draft"

        try:
            from cookie.sanitizer import sanitize_for_user
            post = create_post(
                title      = title,
                body       = sanitize_for_user(text, request.user),
                author_id  = request.user.id,
                slug       = body.get("slug") or None,
                excerpt    = sanitize_for_user(body.get("excerpt", "") if isinstance(body.get("excerpt", ""), str) else "", request.user),
                status     = status,
                meta_title = body.get("meta_title", "") if isinstance(body.get("meta_title", ""), str) else "",
                meta_desc  = body.get("meta_desc",  "") if isinstance(body.get("meta_desc",  ""), str) else "",
                post_password = body.get("post_password", "") if isinstance(body.get("post_password", ""), str) else "",
                scheduled_at  = body.get("scheduled_at") if isinstance(body.get("scheduled_at"), str) else None,
            )
            from cms.content.service import set_post_sticky
            if body.get("sticky") is True and can(request.user, "publish_post"):
                set_post_sticky(post.id, True)
            from cms.taxonomy.service import set_object_terms
            if isinstance(body.get("categories"), list):
                set_object_terms(post.id, "category", body["categories"], create_missing=False)
            if isinstance(body.get("tags"), list):
                set_object_terms(post.id, "post_tag", body["tags"], create_missing=True)
        except ValidationError as e:
            return _json_err(str(e), "VALIDATION_ERROR")

        return Response.json({"data": _post_to_dict_full(post)}, status=201)

    # ── Update post ───────────────────────────────────────────────────────────

    def api_update_post_handler(request: Request, slug: str) -> Response:
        if err := _require_auth(request):     return err
        if err := _require_cap(request, "write_post"): return err

        try:
            post = get_post_by_slug(slug)
        except NotFoundError:
            return _json_err(f"Post '{slug}' not found.", "NOT_FOUND", 404)

        if not can(request.user, "edit_post", post):
            return _json_err("You do not have permission to edit this post.", "FORBIDDEN", 403)

        raw = request.json
        if raw is None:
            body = {}
        elif not isinstance(raw, dict):
            return _json_err("JSON body must be an object.", "INVALID_JSON", 400)
        else:
            body = raw

        new_status = body.get("status")
        if new_status is not None and new_status != post.status:
            if not can(request.user, "publish_post", post):
                return _json_err("Requires publish_post capability.", "FORBIDDEN", 403)

        try:
            title_arg = body.get("title")
            body_arg  = body.get("body")
            slug_arg  = body.get("slug")
            from cookie.sanitizer import sanitize_for_user
            post = update_post(
                post.id,
                changed_by  = request.user.id,
                title       = title_arg if isinstance(title_arg, str) and title_arg.strip() else None,
                body        = sanitize_for_user(body_arg, request.user) if isinstance(body_arg,  str) and body_arg.strip()  else None,
                slug        = slug_arg  if isinstance(slug_arg,  str) and slug_arg.strip()  else None,
                excerpt     = sanitize_for_user(body["excerpt"], request.user) if isinstance(body.get("excerpt"), str) else None,
                meta_title  = body.get("meta_title") if isinstance(body.get("meta_title"), str) else None,
                meta_desc   = body.get("meta_desc") if isinstance(body.get("meta_desc"), str) else None,
                status      = new_status,
                post_password = body.get("post_password") if isinstance(body.get("post_password"), str) else None,
                scheduled_at  = body.get("scheduled_at") if isinstance(body.get("scheduled_at"), str) else None,
                change_note = body.get("change_note", "API update") if isinstance(body.get("change_note"), str) else "API update",
            )
            from cms.content.service import set_post_sticky
            if isinstance(body.get("sticky"), bool) and can(request.user, "publish_post", post):
                set_post_sticky(post.id, body["sticky"])
            from cms.taxonomy.service import set_object_terms
            if isinstance(body.get("categories"), list):
                set_object_terms(post.id, "category", body["categories"], create_missing=False)
            if isinstance(body.get("tags"), list):
                set_object_terms(post.id, "post_tag", body["tags"], create_missing=True)
        except ValidationError as e:
            return _json_err(str(e), "VALIDATION_ERROR")

        return Response.json({"data": _post_to_dict_full(post)})

    # ── Delete post ───────────────────────────────────────────────────────────

    def api_delete_post_handler(request: Request, slug: str) -> Response:
        if err := _require_auth(request):      return err

        try:
            post = get_post_by_slug(slug)
        except NotFoundError:
            return _json_err(f"Post '{slug}' not found.", "NOT_FOUND", 404)

        if not can(request.user, "delete_post", post):
            return _json_err("You do not have permission to delete this post.", "FORBIDDEN", 403)

        delete_post(post.id)
        return Response.json({"deleted": True, "slug": slug})

    # ── Search ────────────────────────────────────────────────────────────────

    @router.get("/api/search")
    def api_search(request: Request) -> Response:
        q = request.query_string.get("q", "").strip()
        if len(q) < 2:
            return _json_err("Query must be at least 2 characters.", "INVALID_PARAM")

        from cms.search import search_content
        ctype = (
            request.query_string.get("subtype")
            or request.query_string.get("type")
            or "all"
        ).strip().lower()
        try:
            page = max(1, int(request.query_string.get("page", 1)))
        except ValueError:
            page = 1
        try:
            per_page = max(1, min(100, int(request.query_string.get("per_page", 20))))
        except ValueError:
            per_page = 20

        res = search_content(q, content_type=ctype, limit=per_page, offset=(page - 1) * per_page)
        return Response.json({
            "query":    q,
            "type":     ctype,
            "engine":   res["engine"],
            "page":     page,
            "per_page": per_page,
            "total":    res["total"],
            "data":     [_post_to_dict(p) for p in res["results"]],
        })

    # ── Taxonomies & Terms ────────────────────────────────────────────────────

    @router.get("/api/taxonomies")
    def api_taxonomies(request: Request) -> Response:
        from cms.taxonomy.service import get_taxonomies
        return Response.json({"data": get_taxonomies()})

    def _term_collection(request: Request, taxonomy: str) -> Response:
        from cms.taxonomy.service import (
            TaxonomyError, create_term, get_taxonomy, list_terms,
        )
        cfg = get_taxonomy(taxonomy)
        if not cfg:
            return _json_err(f"Taxonomy '{taxonomy}' not found.", "NOT_FOUND", 404)
        if request.method == "POST":
            if err := _require_auth(request):
                return err
            if err := _require_cap(request, cfg["manage_cap"]):
                return err
            raw = request.json
            if not isinstance(raw, dict):
                return _json_err("JSON body must be an object.", "INVALID_JSON", 400)
            name = raw.get("name")
            if not isinstance(name, str) or not name.strip():
                return _json_err("'name' is required.", "VALIDATION_ERROR")
            try:
                term = create_term(
                    taxonomy,
                    name,
                    slug=raw.get("slug") if isinstance(raw.get("slug"), str) else None,
                    description=raw.get("description", "") if isinstance(raw.get("description", ""), str) else "",
                    parent=int(raw.get("parent", 0) or 0),
                )
                return Response.json({"data": term}, status=201)
            except (ValueError, TaxonomyError) as exc:
                return _json_err(str(exc), "VALIDATION_ERROR")
        search = request.query_string.get("search", "")
        hide_empty = request.query_string.get("hide_empty", "").lower() in ("1", "true")
        items = list_terms(taxonomy, search=search, hide_empty=hide_empty)
        return Response.json({"data": items, "total": len(items)})

    def _term_resource(request: Request, taxonomy: str, key: str) -> Response:
        from cms.taxonomy.service import (
            TaxonomyError, TermNotFoundError, delete_term, get_taxonomy, get_term, update_term,
        )
        cfg = get_taxonomy(taxonomy)
        if not cfg:
            return _json_err(f"Taxonomy '{taxonomy}' not found.", "NOT_FOUND", 404)
        term = get_term(taxonomy, term_id=int(key)) if key.isdigit() else get_term(taxonomy, slug=key)
        if request.method == "GET":
            if not term:
                return _json_err("Term not found.", "NOT_FOUND", 404)
            return Response.json({"data": term})
        if err := _require_auth(request):
            return err
        if err := _require_cap(request, cfg["manage_cap"]):
            return err
        if not term:
            return _json_err("Term not found.", "NOT_FOUND", 404)
        if request.method == "DELETE":
            try:
                delete_term(taxonomy, term["term_id"])
                return Response.json({"deleted": True, "id": term["term_id"]})
            except TaxonomyError as exc:
                return _json_err(str(exc), "VALIDATION_ERROR", 400)
        raw = request.json
        if not isinstance(raw, dict):
            return _json_err("JSON body must be an object.", "INVALID_JSON", 400)
        try:
            updated = update_term(
                taxonomy,
                term["term_id"],
                name=raw.get("name") if isinstance(raw.get("name"), str) else None,
                slug=raw.get("slug") if isinstance(raw.get("slug"), str) else None,
                description=raw.get("description") if isinstance(raw.get("description"), str) else None,
                parent=int(raw["parent"]) if "parent" in raw and raw["parent"] is not None else None,
            )
            return Response.json({"data": updated})
        except (ValueError, TaxonomyError, TermNotFoundError) as exc:
            return _json_err(str(exc), "VALIDATION_ERROR")

    @router.route("/api/categories", methods=["GET", "POST"])
    def api_categories(request: Request) -> Response:
        return _term_collection(request, "category")

    @router.route("/api/categories/<key>", methods=["GET", "PUT", "PATCH", "DELETE"])
    def api_category_resource(request: Request, key: str) -> Response:
        return _term_resource(request, "category", key)

    @router.route("/api/tags", methods=["GET", "POST"])
    def api_tags(request: Request) -> Response:
        return _term_collection(request, "post_tag")

    @router.route("/api/tags/<key>", methods=["GET", "PUT", "PATCH", "DELETE"])
    def api_tag_resource(request: Request, key: str) -> Response:
        return _term_resource(request, "post_tag", key)

    @router.route("/api/terms/<taxonomy>", methods=["GET", "POST"])
    def api_terms_collection(request: Request, taxonomy: str) -> Response:
        return _term_collection(request, taxonomy)

    @router.route("/api/terms/<taxonomy>/<key>", methods=["GET", "PUT", "PATCH", "DELETE"])
    def api_terms_resource(request: Request, taxonomy: str, key: str) -> Response:
        return _term_resource(request, taxonomy, key)

    # ── Current user & Application Passwords API ──────────────────────────────

    @router.get("/api/users/me")
    def api_users_me(request: Request) -> Response:
        if err := _require_auth(request):
            return err
        from cms.users.avatar import get_avatar_url
        from modules.auth.permissions import capabilities_for
        u = request.user
        return Response.json({"data": {
            "id": u.id,
            "username": u.user_login or u.email,
            "name": u.display_name or u.name,
            "email": u.email,
            "role": u.role,
            "avatar_url": get_avatar_url(u, size=96),
            "capabilities": sorted(capabilities_for(u.role)),
        }})

    @router.route("/api/users/me/application-passwords", methods=["GET", "POST"])
    def api_app_passwords(request: Request) -> Response:
        if err := _require_auth(request):
            return err
        from modules.auth.app_passwords import create_application_password, list_application_passwords
        if request.method == "POST":
            raw = request.json
            if not isinstance(raw, dict) or not isinstance(raw.get("name"), str):
                return _json_err("'name' is required.", "VALIDATION_ERROR")
            try:
                secret, info = create_application_password(request.user.id, raw["name"])
            except ValueError as exc:
                return _json_err(str(exc), "VALIDATION_ERROR")
            return Response.json({"data": {**info, "password": secret}}, status=201)
        return Response.json({"data": list_application_passwords(request.user.id)})

    @router.route("/api/users/me/application-passwords/<ap_uuid>", methods=["DELETE"])
    def api_delete_app_password(request: Request, ap_uuid: str) -> Response:
        if err := _require_auth(request):
            return err
        from modules.auth.app_passwords import revoke_application_password
        if not revoke_application_password(request.user.id, ap_uuid):
            return _json_err("Application password not found.", "NOT_FOUND", 404)
        return Response.json({"deleted": True, "uuid": ap_uuid})

    # ── Comments API ──────────────────────────────────────────────────────────

    def _comment_to_dict(c) -> dict:
        from cms.users.avatar import get_avatar_url
        return {
            "id": c.id,
            "post_id": c.comment_post_id,
            "parent": c.comment_parent or 0,
            "author": c.comment_author,
            "author_url": c.comment_author_url,
            "avatar_url": get_avatar_url(c.comment_author_email or c.comment_author, size=48),
            "content": c.comment_content,
            "status": c.comment_approved,
            "date": c.comment_date,
            "user_id": c.user_id or 0,
        }

    @router.route("/api/comments", methods=["GET", "POST"])
    def api_comments_collection(request: Request) -> Response:
        from cms.comments.service import CommentError, RateLimitError, create_comment, list_comments
        if request.method == "POST":
            raw = request.json
            if not isinstance(raw, dict):
                return _json_err("JSON body must be an object.", "INVALID_JSON", 400)
            try:
                pid = int(raw.get("post_id", 0))
            except (TypeError, ValueError):
                return _json_err("Invalid post_id.", "VALIDATION_ERROR", 400)
            ip = request.header("X-Forwarded-For", "").split(",")[0].strip() or "api"
            try:
                c = create_comment(
                    pid,
                    str(raw.get("content", "")),
                    author=str(raw.get("author", "")),
                    email=str(raw.get("email", "")),
                    url=str(raw.get("url", "")),
                    parent_id=int(raw.get("parent", 0) or 0),
                    user=request.user,
                    ip=ip,
                    user_agent=request.header("User-Agent", ""),
                    honeypot=str(raw.get("website_hp", "")),
                )
            except RateLimitError as exc:
                return _json_err(str(exc), "RATE_LIMITED", 429)
            except (CommentError, ValueError) as exc:
                return _json_err(str(exc), "VALIDATION_ERROR", 400)
            return Response.json({"data": _comment_to_dict(c)}, status=201)

        status = "1"
        if request.is_authenticated and can(request.user, "moderate_comments"):
            sp = request.query_string.get("status", "all")
            status = "" if sp == "all" else sp
        post_id = None
        if request.query_string.get("post_id"):
            try:
                post_id = int(request.query_string["post_id"])
            except ValueError:
                return _json_err("Invalid post_id.", "INVALID_PARAM")
        try:
            page_no = max(1, int(request.query_string.get("page", "1")))
            per_page = min(100, max(1, int(request.query_string.get("per_page", "20"))))
        except ValueError:
            return _json_err("Invalid pagination.", "INVALID_PARAM")
        rows, total, _counts = list_comments(status=status, post_id=post_id, page=page_no, per_page=per_page)
        return Response.json({
            "data": [_comment_to_dict(c) for c in rows],
            "total": total,
            "page": page_no,
            "per_page": per_page,
        })

    @router.route("/api/comments/<cid>", methods=["GET", "PUT", "PATCH", "DELETE"])
    def api_comment_resource(request: Request, cid: str) -> Response:
        from cms.comments.service import (
            CommentError, CommentNotFoundError, delete_comment, get_comment,
            restore_comment, set_comment_status, update_comment,
        )
        try:
            c = get_comment(int(cid))
        except (ValueError, CommentNotFoundError):
            return _json_err("Comment not found.", "NOT_FOUND", 404)
        is_mod = request.is_authenticated and can(request.user, "moderate_comments")
        is_owner = request.is_authenticated and c.user_id and c.user_id == request.user.id
        if request.method == "GET":
            if c.comment_approved != "1" and not is_mod and not is_owner:
                return _json_err("Comment not found.", "NOT_FOUND", 404)
            return Response.json({"data": _comment_to_dict(c)})
        if err := _require_auth(request):
            return err
        if not is_mod and not is_owner:
            return _json_err("Forbidden.", "FORBIDDEN", 403)
        if request.method == "DELETE":
            force = request.query_string.get("force", "").lower() in ("1", "true")
            delete_comment(c.id, force=force)
            return Response.json({"deleted": True, "id": c.id, "forced": force})
        raw = request.json
        if not isinstance(raw, dict):
            return _json_err("JSON body must be an object.", "INVALID_JSON", 400)
        try:
            if isinstance(raw.get("content"), str):
                c = update_comment(c.id, content=raw["content"])
            if is_mod and isinstance(raw.get("status"), str):
                if raw["status"] == "restore":
                    c = restore_comment(c.id)
                else:
                    c = set_comment_status(c.id, raw["status"])
            return Response.json({"data": _comment_to_dict(c)})
        except CommentError as exc:
            return _json_err(str(exc), "VALIDATION_ERROR", 400)

    # ── Media API ─────────────────────────────────────────────────────────────

    @router.route("/api/media", methods=["GET", "POST"])
    def api_media_collection(request: Request) -> Response:
        import re as _re
        from cms.media.service import MediaError, get_media_dict, list_media, save_media_upload
        if request.method == "POST":
            if err := _require_auth(request):
                return err
            if err := _require_cap(request, "upload_files"):
                return err
            upload = request.files.get("file") if getattr(request, "files", None) else None
            if upload and upload[0]:
                filename, _ct, data = upload
                alt = request.form.get("alt_text", "")
                caption = request.form.get("caption", "")
                title = request.form.get("title", "")
            else:
                disp = request.header("Content-Disposition", "")
                m = _re.search(r'filename="?([^";]+)"?', disp)
                if not m:
                    return _json_err("Provide multipart 'file' field or Content-Disposition filename header.", "VALIDATION_ERROR", 400)
                filename = m.group(1)
                data = request.body if isinstance(request.body, (bytes, bytearray)) else b""
                alt = ""
                caption = ""
                title = ""
            try:
                item = save_media_upload(filename, bytes(data), author_id=request.user.id,
                                         title=title, alt_text=alt, caption=caption)
                return Response.json({"data": get_media_dict(item)}, status=201)
            except MediaError as exc:
                return _json_err(str(exc), "VALIDATION_ERROR", 400)

        try:
            page_no = max(1, int(request.query_string.get("page", "1")))
            per_page = min(100, max(1, int(request.query_string.get("per_page", "24"))))
        except ValueError:
            return _json_err("Invalid pagination.", "INVALID_PARAM")
        items, total = list_media(
            search=request.query_string.get("s", ""),
            mime_prefix=request.query_string.get("mime", ""),
            page=page_no, per_page=per_page,
        )
        return Response.json({"data": [get_media_dict(m) for m in items], "total": total, "page": page_no, "per_page": per_page})

    @router.route("/api/media/<mid>", methods=["GET", "PUT", "PATCH", "DELETE"])
    def api_media_resource(request: Request, mid: str) -> Response:
        from cms.media.service import MediaError, MediaNotFoundError, delete_media, get_media, get_media_dict, update_media
        try:
            item = get_media(int(mid))
        except (ValueError, MediaNotFoundError):
            return _json_err("Media not found.", "NOT_FOUND", 404)
        if request.method == "GET":
            return Response.json({"data": get_media_dict(item)})
        if err := _require_auth(request):
            return err
        if err := _require_cap(request, "upload_files"):
            return err
        if request.method == "DELETE":
            delete_media(item.id)
            return Response.json({"deleted": True, "id": item.id})
        raw = request.json
        if not isinstance(raw, dict):
            return _json_err("JSON body must be an object.", "INVALID_JSON", 400)
        try:
            updated = update_media(
                item.id,
                title=raw.get("title") if isinstance(raw.get("title"), str) else None,
                alt_text=raw.get("alt_text") if isinstance(raw.get("alt_text"), str) else None,
                caption=raw.get("caption") if isinstance(raw.get("caption"), str) else None,
                description=raw.get("description") if isinstance(raw.get("description"), str) else None,
            )
            return Response.json({"data": get_media_dict(updated)})
        except MediaError as exc:
            return _json_err(str(exc), "VALIDATION_ERROR", 400)

    # ── Plugins API ───────────────────────────────────────────────────────────

    @router.get("/api/plugins")
    def api_plugins_list(request: Request) -> Response:
        if err := _require_auth(request):
            return err
        if err := _require_cap(request, "activate_plugins"):
            return err
        if plugin_loader is None:
            return Response.json({"data": [], "mu_plugins": [], "dropins": []})
        return Response.json({
            "data": plugin_loader.discover_plugins(),
            "mu_plugins": plugin_loader.discover_mu_plugins(),
            "dropins": plugin_loader.discover_dropins(),
        })

    @router.post("/api/plugins/<slug>/<action>")
    def api_plugin_action(request: Request, slug: str, action: str) -> Response:
        if err := _require_auth(request):
            return err
        if err := _require_cap(request, "activate_plugins"):
            return err
        if plugin_loader is None:
            return _json_err("Plugin loader unavailable.", "UNAVAILABLE", 503)
        from blocks.plugin_loader import PluginError
        try:
            if action == "activate":
                plugin_loader.activate(slug)
            elif action == "deactivate":
                plugin_loader.deactivate(slug)
            else:
                return _json_err("Unsupported action.", "NOT_FOUND", 404)
            return Response.json({"ok": True, "slug": slug, "action": action})
        except PluginError as exc:
            return _json_err(str(exc), "VALIDATION_ERROR", 400)

    from modules.api.wp_v2 import register_wp_v2_routes
    register_wp_v2_routes(router, loader=loader, plugin_loader=plugin_loader)
