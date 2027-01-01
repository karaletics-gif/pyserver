"""
app.py – PyServer: full pure-Python web application.

Start:  python app.py
        LOG_LEVEL=DEBUG python app.py
        DB_PATH=prod.db  python app.py
"""

import os, sys, time
sys.path.insert(0, os.path.dirname(__file__))

from core import config

_CONFIG_PATH = str(config.CONFIG_PATH)
if __name__ == "__main__" and not config.SQLITE_PATH and not os.path.isfile(_CONFIG_PATH) and not config.db_config():
    from core.server import Server
    from database.installer import InstallerRouter

    Server(InstallerRouter(), host=config.HOST, port=config.PORT).serve()
    raise SystemExit(0)

# ── Bootstrap DB ──────────────────────────────────────────────────────────────
from database.init_db import init_db

DB_PATH = config.SQLITE_PATH
if DB_PATH:
    init_db(DB_PATH, seed=True)
else:
    from database.installer import load_config
    _database_config = load_config()
    if _database_config is None:
        raise RuntimeError("Database is not configured. Run app.py to open the installer.")
    init_db(_database_config, seed=False)

# ── Core ──────────────────────────────────────────────────────────────────────
from core.router        import Router
from core.server        import Server
from core.request       import Request
from core.response      import Response
from cookie.hooks         import HookRegistry, hooks
from cookie.formatting    import render_content
from cookie.sanitizer     import sanitize_for_user
from blocks.theme_loader  import ThemeLoader, ThemeError
from cookie.template_engine import TemplateEngine
from blocks.flash         import set_flash, inject_flash, clear_flash
from blocks.csrf          import csrf_token_for, issue_anon_csrf, validate_csrf, CSRFError
from blocks.logger        import get_logger

log = get_logger("app")

# ── Auth ──────────────────────────────────────────────────────────────────────
from cms.middleware  import AuthMiddleware
from modules.auth.sessions    import sessions
sessions.use_db(True)
from modules.auth.permissions import require_login, require_capability, can, ROLE_HIERARCHY, SELF_REGISTER_ROLES
from modules.auth.service     import (
    register as auth_register,
    login    as auth_login,
    logout   as auth_logout,
    change_password, update_role,
    request_password_reset, verify_reset_token, reset_password,
    confirm_email_change,
    AuthError, RegistrationError,
)

# ── Models ────────────────────────────────────────────────────────────────────
from cms.users.model     import User
from cms.settings.model  import Setting
from cms.content.models  import Post
from database.py_schema import Comment
from cms.content.service import (
    list_posts, get_post_by_slug, get_page_by_slug, get_page_by_path,
    get_revisions, create_post, update_post,
    delete_post as svc_delete_post, trash_post as svc_trash_post,
    restore_post as svc_restore_post, restore_revision,
    diff_revisions, save_autosave, verify_post_password,
    get_featured_image_id, get_featured_image_url, set_featured_image,
    get_page_template, get_sticky_post_ids, set_post_sticky,
    publish_due_scheduled_posts, NotFoundError, ValidationError,
)
from database.orm import QuerySet, get_connection

# ── Theme system ──────────────────────────────────────────────────────────────
THEMES_DIR = os.path.join(os.path.dirname(__file__), "themes")
loader     = ThemeLoader(THEMES_DIR, hooks=hooks)

_active_slug = Setting.get_value("active_theme", "default")
try:    loader.activate(_active_slug)
except ThemeError: loader.activate("default")

from cookie.enqueue import assets as _assets
hooks.add_filter("theme.head", lambda h: h + ("\n" + _assets.render_head() if _assets.render_head() else ""), priority=50)
hooks.add_filter("theme.footer", lambda h: h + ("\n" + _assets.render_footer() if _assets.render_footer() else ""), priority=50)

from blocks.interactivity import (
    process_interactivity_directives as _process_interactivity_directives,
    render_import_map as _render_import_map,
    render_interactivity_state as _render_interactivity_state,
)


def _interactivity_head(h: str) -> str:
    imap = _render_import_map()
    return h + ("\n" + imap if imap else "")


def _interactivity_footer(h: str) -> str:
    state = _render_interactivity_state()
    return h + ("\n" + state if state else "")


loader.add_core_filter("theme.head", _interactivity_head, priority=60)
loader.add_core_filter("theme.footer", _interactivity_footer, priority=60)
loader.add_core_filter("theme.html", _process_interactivity_directives, priority=110)

# Admin/auth pages use internal templates (not themed)
_admin_tpl = TemplateEngine(
    base_dir=os.path.join(os.path.dirname(__file__), "templates")
)

# ── Shared context helpers ────────────────────────────────────────────────────

def _base_ctx(request: Request) -> dict:
    ctx = {
        "site_name":    Setting.get_value("site_name", "PyServer"),
        "site_tagline": Setting.get_value("site_tagline", "Built with pure Python"),
        "current_user": request.user,
        "error":        None,
        "flash_ok":     None,
        "flash_err":    None,
        "flash_info":   None,
        "footer_links": [("Home","/"), ("Dashboard","/dashboard"), ("Admin","/py-admin")],
        "csrf_token":   csrf_token_for(request),
        "posts":        [],
        "post":         None,
        "page":         None,
        "query":        "",
        "results":      [],
        "page_title":   None,
        "page_message": None,
        "current_page": 1,
        "total_pages": None,
        "prev_page": None,
        "next_page": None,
        "allow_weak_password": False,
    }
    inject_flash(request, ctx)
    return ctx

def _build_frontend_admin_bar(request: Request, ctx: dict) -> str:
    user = getattr(request, "user", None)
    if not user or not getattr(user, "show_admin_bar_front", 1):
        return ""
    if request.path.startswith("/py-admin") or request.path in ("/login", "/py-login", "/register"):
        return ""
    import html as _html
    from modules.auth.permissions import can
    links: list[tuple[str, str]] = []
    if can(user, "edit_posts"):
        links.append(("Dashboard", "/py-admin/index.py"))
    else:
        links.append(("Dashboard", "/dashboard"))
    if can(user, "manage_settings"):
        links.append(("Customize", "/py-admin/customize.py"))
    if can(user, "write_post"):
        links.append(("+ New Post", "/posts/new"))
    target = ctx.get("post") or ctx.get("page")
    if target is not None and getattr(target, "id", None) and can(user, "edit_post", target):
        if getattr(target, "content_type", "post") == "page":
            links.append(("Edit Page", f"/py-admin/post.py?post={target.id}"))
        elif getattr(target, "slug", None):
            links.append(("Edit Post", f"/posts/{_html.escape(str(target.slug), quote=True)}/edit"))
    left_html = "".join(
        f'<a href="{_html.escape(url, quote=True)}" style="color:#f0f0f1;text-decoration:none;padding:0 10px;line-height:32px;font-size:13px">{_html.escape(lbl)}</a>'
        for lbl, url in links
    )
    name = _html.escape(getattr(user, "display_name", "") or getattr(user, "name", "Account"))
    return (
        '<style id="py-front-adminbar-css">body{padding-top:32px!important}'
        '#py-front-adminbar a:hover{background:#2c3338;color:#72aee6!important}</style>'
        '<div id="py-front-adminbar" role="navigation" aria-label="Site Toolbar" '
        'style="position:fixed;top:0;left:0;right:0;height:32px;z-index:99999;background:#1d2327;'
        'color:#f0f0f1;display:flex;align-items:center;justify-content:space-between;'
        'font-family:system-ui,-apple-system,sans-serif;padding:0 8px;box-sizing:border-box">'
        f'<div style="display:flex;align-items:center">{left_html}</div>'
        f'<a href="/py-admin/profile.py" style="color:#f0f0f1;text-decoration:none;padding:0 10px;line-height:32px;font-size:13px">Howdy, {name}</a>'
        '</div>'
    )


def _inject_admin_bar(html: str, request: Request, template: str, ctx: dict) -> str:
    if template == "editor" or 'id="py-front-adminbar"' in html:
        return html
    bar = _build_frontend_admin_bar(request, ctx)
    if not bar:
        return html
    from blocks.html_processor import find_tag_close
    pos = find_tag_close(html, "body", last=True)
    return html[:pos] + bar + html[pos:] if pos != -1 else html + bar


def theme_render(template: str, request: Request, extra: dict = None) -> str:
    from cms.seo import build_seo_tags
    ctx = _base_ctx(request)
    if extra: ctx.update(extra)
    if "seo_head" not in ctx:
        target = ctx.get("post") or ctx.get("page")
        base = _base_url(request)
        canon = ""
        if target is None:
            canon = f"{base}{request.path}"
        ctx["seo_head"] = build_seo_tags(
            base_url=base,
            site_name=ctx.get("site_name", "PyServer"),
            title=(ctx.get("archive_title") or ctx.get("page_title") or ctx.get("site_name", "PyServer")) if target is None else "",
            description=(ctx.get("archive_description") or ctx.get("site_tagline", "")) if target is None else "",
            canonical_url=canon,
            image_url=ctx.get("featured_image_url", "") or "",
            post=target,
        )
    # Admin-only live preview for inactive themes (?preview_theme=) and draft changesets (?changeset_uuid=)
    preview_theme = request.query_string.get("preview_theme", "").strip()
    cs_uuid = request.query_string.get("changeset_uuid", "").strip()
    if request.user and (preview_theme or cs_uuid):
        from modules.auth.permissions import can
        if can(request.user, "manage_settings"):
            from modules.admin import customizer
            overlay = None
            if cs_uuid:
                cs = customizer.get_changeset(cs_uuid)
                if cs and isinstance(cs.get("values"), dict):
                    overlay = cs["values"]
                    if not preview_theme and cs.get("theme"):
                        preview_theme = cs["theme"]
            with customizer.preview_override_values(overlay):
                if preview_theme and preview_theme in loader.discover():
                    rendered = loader.render_theme(preview_theme, template, ctx)
                else:
                    from blocks.global_styles import render_custom_fse_template
                    rendered = render_custom_fse_template(template, ctx, hooks_registry=hooks) or loader.render(template, ctx)
                return _inject_admin_bar(rendered, request, template, ctx)
    from blocks.global_styles import render_custom_fse_template
    rendered = render_custom_fse_template(template, ctx, hooks_registry=hooks) or loader.render(template, ctx)
    return _inject_admin_bar(rendered, request, template, ctx)

def admin_render(template: str, request: Request, extra: dict = None) -> str:
    ctx = _base_ctx(request)
    if extra: ctx.update(extra)
    return _admin_tpl.render_file(template, ctx)

def _redirect_with_flash(location: str, message: str, kind: str = "ok", request=None) -> Response:
    resp = Response.redirect(location)
    set_flash(resp, message, kind, request=request)
    return resp

# ── Router ────────────────────────────────────────────────────────────────────
router = Router()

# ── Theme assets ─────────────────────────────────────────────────────────────
_MIME = {"css":"text/css","js":"application/javascript","svg":"image/svg+xml",
         "png":"image/png","jpg":"image/jpeg","jpeg":"image/jpeg",
         "ico":"image/x-icon","woff2":"font/woff2","woff":"font/woff"}

@router.get("/themes/<slug>/assets/<path:filename>")
def theme_asset(request: Request, slug: str, filename: str) -> Response:
    data = loader.serve_asset(slug, filename)
    if data is None: return Response.not_found()
    ext  = filename.rsplit(".", 1)[-1].lower()
    mime = _MIME.get(ext, "application/octet-stream")
    if mime.startswith("text") or mime == "image/svg+xml":
        return Response(body=data.decode("utf-8", errors="replace"), status=200, content_type=mime)
    return Response.bytes(data, content_type=mime, status=200)

# ── Public themed routes ──────────────────────────────────────────────────────

@router.get("/")
def home(request: Request) -> Response:
    raw_p = request.query_string.get("p", "").strip()
    if raw_p.isdigit():
        from cms.routing.rewrites import get_permalink
        item = QuerySet(Post).filter(id=int(raw_p)).first()
        if item and item.is_published and item.content_type in ("post", "page"):
            return Response.redirect(get_permalink(item))
        return Response.html(theme_render("404", request, {"page_title": "Page Not Found"}), status=404)
    publish_due_scheduled_posts()
    if Setting.get_value("show_on_front", "posts") == "page":
        fp_id = str(Setting.get_value("page_on_front", "0") or "0")
        if fp_id.isdigit() and int(fp_id) > 0:
            fp = QuerySet(Post).filter(id=int(fp_id), content_type="page", status="published").first()
            if fp is not None:
                return cms_page(request, fp.slug)
    per_page = 6
    posts, total = list_posts(status="published", per_page=per_page, sticky_first=True)
    pages = (total + per_page - 1) // per_page if total else 0
    html = theme_render("index", request, {
        "posts": posts, "total_posts": total,
        "featured_images": {p.id: get_featured_image_url(p.id) for p in posts},
        "sticky_ids": set(get_sticky_post_ids()),
        "current_page": 1, "per_page": per_page, "total_pages": pages,
        "prev_page": None, "next_page": 2 if pages > 1 else None,
    })
    resp = Response.html(html)
    clear_flash(resp)
    return resp

@router.get("/posts")
def post_list(request: Request) -> Response:
    publish_due_scheduled_posts()
    try:
        page = max(1, int(request.query_string.get("page", "1")))
    except ValueError:
        page = 1
    try:
        per_page = max(1, min(100, int(Setting.get_value("posts_per_page", "10"))))
    except (TypeError, ValueError):
        per_page = 10
    posts, total = list_posts(status="published", page=page, per_page=per_page, sticky_first=True)
    pages = (total + per_page - 1) // per_page if total else 0
    html  = theme_render("index", request, {
        "posts": posts, "total_posts": total,
        "featured_images": {p.id: get_featured_image_url(p.id) for p in posts},
        "sticky_ids": set(get_sticky_post_ids()),
        "current_page": page, "per_page": per_page, "total_pages": pages,
        "show_hero": False,
        "prev_page": page - 1 if page > 1 else None,
        "next_page": page + 1 if page < pages else None,
    })
    return Response.html(html)

@router.get("/random")
@router.get("/random/")
def random_content(request: Request) -> Response:
    import random as _random
    from cms.taxonomy.service import get_objects_in_term, get_term
    ctype = (request.query_string.get("type") or "post").strip().lower()
    if ctype not in ("post", "page", "all"):
        ctype = "post"
    qs = QuerySet(Post).filter(status="published")
    if ctype != "all":
        qs = qs.filter(content_type=ctype)
    candidates = qs.all()
    for tax, qk in (("category", "category"), ("post_tag", "tag")):
        slug = (request.query_string.get(qk) or "").strip()
        if slug:
            posts_in_term, _tot, _td = get_objects_in_term(tax, slug, status="published", per_page=1000)
            allowed_ids = {p.id for p in posts_in_term}
            candidates = [p for p in candidates if p.id in allowed_ids]
    candidates = hooks.apply_filters("random.candidates", candidates, request)
    if not candidates:
        return Response.html(theme_render("404", request, {"page_title": "Not Found"}), status=404)
    chosen = _random.choice(candidates)
    target = f"/pages/{chosen.slug}" if chosen.content_type == "page" else f"/posts/{chosen.slug}"
    return Response.redirect(target, permanent=False)

@router.get("/search")
def search(request: Request) -> Response:
    from cms.search import search_content
    q = request.query_string.get("q", "").strip()
    ctype = request.query_string.get("type", "all").strip().lower()
    res = search_content(q, content_type=ctype, limit=20)
    html = theme_render("search", request, {
        "query": q,
        "search_type": ctype,
        "search_engine": res["engine"],
        "results": res["results"],
        "total": res["total"],
    })
    return Response.html(html)

# ── Post editor routes (before parametric slug!) ──────────────────────────────

def _editor_ctx(request, post=None, editing=False, error=None,
                flash_ok=None, form_title="", form_body=""):
    from cms.taxonomy.service import ensure_default_category, get_object_terms, list_terms
    default_cat = ensure_default_category()
    all_cats = list_terms("category")
    selected_cat_ids = (
        {t["term_id"] for t in get_object_terms(post.id, "category")}
        if (editing and post and post.id) else {default_cat["term_id"]}
    )
    post_tags_csv = (
        ", ".join(t["name"] for t in get_object_terms(post.id, "post_tag"))
        if (editing and post and post.id) else ""
    )
    revisions = get_revisions(post.id) if (editing and post and post.id) else []
    media_items = QuerySet(Post).filter(content_type="attachment").order_by("-created_at").all()
    can_edit_others = can(request.user, "edit_others_posts")
    authors_list = QuerySet(User).order_by("name").all() if can_edit_others else []
    autosave_html = ""
    notes_html = ""
    block_canvas_html = ""
    if getattr(request.user, "rich_editing", 1):
        from cms.content.editor_ui import render_block_canvas
        block_canvas_html = render_block_canvas()
    if editing and post and post.id:
        from cms.content.editor_ui import render_autosave_ui, render_notes_panel
        from cms.content.service import get_latest_autosave
        _csrf = csrf_token_for(request)
        autosave_html = render_autosave_ui(post, get_latest_autosave(post.id, request.user.id), _csrf)
        _names = {u.id: (u.display_name or u.name) for u in QuerySet(User).all()}
        notes_html = render_notes_panel(post.id, _csrf, author_names=_names)
    return {
        "post": post, "editing": editing, "revisions": revisions,
        "can_publish": can(request.user, "publish_post"),
        "can_delete":  can(request.user, "delete_post"),
        "can_edit_others": can_edit_others,
        "authors_list": authors_list,
        "autosave_html": autosave_html,
        "notes_html": notes_html,
        "block_canvas_html": block_canvas_html,
        "error": error, "flash_ok": flash_ok,
        "form_title": form_title, "form_body": form_body,
        "all_categories": all_cats,
        "selected_cat_ids": selected_cat_ids,
        "post_tags_csv": post_tags_csv,
        "media_items": media_items,
        "featured_id": get_featured_image_id(post.id) if (editing and post and post.id) else None,
        "is_sticky": (post.id in set(get_sticky_post_ids())) if (editing and post and post.id) else False,
    }


def _pw_cookie_name(post_id: int) -> str:
    return f"pypw_{post_id}"


def _pw_cookie_value(post: Post) -> str:
    import hashlib, hmac
    from blocks.nonces import get_secret_key
    key = get_secret_key().encode("utf-8")
    return hmac.new(key, f"{post.id}:{post.post_password}".encode("utf-8"), hashlib.sha256).hexdigest()


def _is_post_unlocked(request: Request, post: Post) -> bool:
    if not post.post_password:
        return True
    if request.user and can(request.user, "edit_post", post):
        return True
    cname = _pw_cookie_name(post.id)
    raw = request.header("Cookie", "")
    for part in raw.split(";"):
        part = part.strip()
        if part.startswith(f"{cname}="):
            import hmac
            return hmac.compare_digest(part[len(cname) + 1:], _pw_cookie_value(post))
    return False


def _pw_gate_html(request: Request, post: Post, unlock_url: str, error: str = "") -> str:
    err = f"<p style='color:#a12626'>{error}</p>" if error else ""
    csrf = csrf_token_for(request)
    return theme_render("page", request, {
        "page": None, "post": None,
        "page_title": f"Protected: {post.title}",
        "page_message": "",
        "password_form_html": (
            f"{err}<form method='POST' action='{unlock_url}' style='margin:16px 0'>"
            f"<input type='hidden' name='_csrf' value='{csrf}'>"
            f"<label>This content is password protected. Enter the password:</label>"
            f"<div style='display:flex;gap:8px;margin-top:8px'>"
            f"<input type='password' name='post_password' required style='padding:8px;flex:1'>"
            f"<button type='submit'>Unlock</button></div></form>"
        ),
    })


def _apply_post_terms_from_request(request: Request, post_id: int) -> None:
    from cms.taxonomy.service import ensure_default_category, set_object_terms
    if "tax_present" not in request.form and not request.form_list("categories") and "tags" not in request.form:
        return
    cats = request.form_list("categories")
    if not cats:
        cats = [ensure_default_category()["term_id"]]
    set_object_terms(post_id, "category", cats, create_missing=False)
    if "tags" in request.form:
        raw_tags = [t.strip() for t in request.form.get("tags", "").split(",") if t.strip()]
        set_object_terms(post_id, "post_tag", raw_tags, create_missing=True)

@router.any("/posts/new")
@require_capability("write_post")
def new_post(request: Request) -> Response:
    if request.method == "GET":
        return Response.html(theme_render("editor", request, _editor_ctx(request)))
    action = request.form.get("action", "save")
    title  = request.form.get("title", "").strip()
    body   = request.form.get("body",  "").strip()
    try:
        sel_status = request.form.get("status", "")
        can_pub = can(request.user, "publish_post")
        if action == "publish" and can_pub:
            status = "published"
        elif sel_status in ("pending", "draft"):
            status = sel_status
        elif sel_status in ("published", "private", "future") and can_pub:
            status = sel_status
        else:
            status = "draft"
        chosen_author_id = request.user.id
        raw_aid = request.form.get("author_id", "").strip()
        if can(request.user, "edit_others_posts") and raw_aid.isdigit() and QuerySet(User).filter(id=int(raw_aid)).exists():
            chosen_author_id = int(raw_aid)
        post   = create_post(
            title=title, body=sanitize_for_user(body, request.user), author_id=chosen_author_id,
            slug          = request.form.get("slug","").strip() or None,
            excerpt       = sanitize_for_user(request.form.get("excerpt","").strip(), request.user),
            status        = status,
            meta_title    = request.form.get("meta_title","").strip(),
            meta_desc     = request.form.get("meta_desc","").strip(),
            post_password = request.form.get("post_password", ""),
            scheduled_at  = request.form.get("scheduled_at", "").strip() or None,
            comment_status = ("closed" if ("lifecycle_present" in request.form and request.form.get("comment_status") != "open") else "open"),
        )
        raw_fi = request.form.get("featured_image_id", "").strip()
        if raw_fi.isdigit():
            set_featured_image(post.id, int(raw_fi))
        if request.form.get("sticky") == "1" and can_pub:
            set_post_sticky(post.id, True)
        _apply_post_terms_from_request(request, post.id)
        return _redirect_with_flash(f"/posts/{post.slug}/edit", "Post saved.")
    except Exception as e:
        ctx = _editor_ctx(request, error=str(e), form_title=title, form_body=body)
        return Response.html(theme_render("editor", request, ctx))

@router.any("/posts/<slug>/edit")
@require_capability("write_post")
def edit_post(request: Request, slug: str) -> Response:
    try:
        post = get_post_by_slug(slug)
    except NotFoundError:
        return Response.html(theme_render("404", request, {"page_title": "Page Not Found"}), status=404)

    if not can(request.user, "edit_post", post):
        return Response.html("<h1>403 – Forbidden</h1><p>You do not have permission to edit this post.</p>", status=403)

    if request.method == "GET":
        ctx = _editor_ctx(request, post=post, editing=True)
        from blocks.flash import get_flash as _gf
        f = _gf(request)
        if f and f["kind"] == "ok": ctx["flash_ok"] = f["message"]
        if f and f["kind"] == "err": ctx["error"] = f["message"]
        resp = Response.html(theme_render("editor", request, ctx))
        clear_flash(resp)
        return resp

    action = request.form.get("action", "save")
    new_status = None
    sel_status = request.form.get("status", "")
    can_pub = can(request.user, "publish_post", post)
    if action == "publish" and can_pub:
        new_status = "published"
    elif action in ("unpublish", "draft") and can_pub:
        new_status = "draft"
    elif sel_status in ("pending", "draft"):
        new_status = sel_status
    elif sel_status in ("published", "private", "future", "archived") and can_pub:
        new_status = sel_status
    submitted_title = request.form.get("title", "").strip()
    submitted_body  = request.form.get("body", "").strip()
    try:
        post = update_post(
            post.id, changed_by=request.user.id,
            title         = submitted_title or None,
            body          = sanitize_for_user(submitted_body, request.user) if submitted_body else None,
            slug          = request.form.get("slug", "").strip() or None,
            excerpt       = sanitize_for_user(request.form.get("excerpt","").strip(), request.user),
            meta_title    = request.form.get("meta_title","").strip(),
            meta_desc     = request.form.get("meta_desc","").strip(),
            post_password = request.form.get("post_password") if "post_password" in request.form else None,
            scheduled_at  = request.form.get("scheduled_at", "").strip() or None,
            comment_status = (
                "open" if request.form.get("comment_status") == "open" else "closed"
            ) if "lifecycle_present" in request.form else None,
            status        = new_status,
            change_note   = f"Edited ({action})",
        )
        if "featured_image_id" in request.form:
            raw_fi = request.form.get("featured_image_id", "").strip()
            set_featured_image(post.id, int(raw_fi) if raw_fi.isdigit() else None)
        if can_pub and "lifecycle_present" in request.form:
            set_post_sticky(post.id, request.form.get("sticky") == "1")
        raw_aid = request.form.get("author_id", "").strip()
        if can(request.user, "edit_others_posts") and raw_aid.isdigit():
            new_aid = int(raw_aid)
            if new_aid != post.author_id and QuerySet(User).filter(id=new_aid).exists():
                fresh = QuerySet(Post).get(id=post.id)
                fresh.author_id = new_aid
                fresh.save()
        _apply_post_terms_from_request(request, post.id)
        return _redirect_with_flash(f"/posts/{post.slug}/edit", "Post saved.")
    except Exception as e:
        ctx = _editor_ctx(
            request, post=post, editing=True, error=str(e),
            form_title=submitted_title, form_body=submitted_body,
        )
        return Response.html(theme_render("editor", request, ctx))

@router.post("/posts/<slug>/delete")
@require_capability("delete_posts")
def delete_post_route(request: Request, slug: str) -> Response:
    try:
        post = get_post_by_slug(slug)
        if not can(request.user, "delete_post", post):
            return Response.html("<h1>403 – Forbidden</h1><p>You do not have permission to delete this post.</p>", status=403)
        svc_delete_post(post.id)
        return _redirect_with_flash("/dashboard", "Post deleted.")
    except NotFoundError:
        return _redirect_with_flash("/dashboard", "Post not found.", "err")

@router.post("/posts/<slug>/restore")
@require_capability("write_post")
def restore_revision_route(request: Request, slug: str) -> Response:
    try:
        post     = get_post_by_slug(slug)
        if not can(request.user, "edit_post", post):
            return Response.html("<h1>403 – Forbidden</h1><p>You do not have permission to edit this post.</p>", status=403)
        rev_no   = int(request.form.get("revision", 0))
        restored = restore_revision(post.id, rev_no, restored_by=request.user.id)
        return _redirect_with_flash(f"/posts/{restored.slug}/edit", f"Restored to revision {rev_no}.")
    except Exception as exc:
        return _redirect_with_flash(f"/posts/{slug}/edit", f"Could not restore revision: {exc}", "err")

@router.post("/posts/<slug>/trash")
@require_capability("delete_posts")
def trash_post_route(request: Request, slug: str) -> Response:
    try:
        post = get_post_by_slug(slug)
        if not can(request.user, "delete_post", post):
            return Response.html("<h1>403 – Forbidden</h1>", status=403)
        svc_trash_post(post.id, changed_by=request.user.id)
        return _redirect_with_flash("/py-admin/edit.py?post_status=trash", "Post moved to Trash.")
    except NotFoundError:
        return _redirect_with_flash("/dashboard", "Post not found.", "err")

@router.post("/posts/<slug>/autosave")
@require_capability("write_post")
def autosave_post_route(request: Request, slug: str) -> Response:
    try:
        post = get_post_by_slug(slug)
    except NotFoundError:
        post = QuerySet(Post).filter(slug=slug).first()
        if post is None:
            return Response.json({"ok": False, "error": "Post not found."}, status=404)
    if not can(request.user, "edit_post", post):
        return Response.json({"ok": False, "error": "Forbidden."}, status=403)
    raw = request.json if isinstance(request.json, dict) else request.form
    snap = save_autosave(
        post.id, request.user.id,
        str(raw.get("title", post.title)),
        sanitize_for_user(str(raw.get("body", post.body)), request.user),
        sanitize_for_user(str(raw.get("excerpt", post.excerpt or "")), request.user),
    )
    return Response.json({"ok": True, "saved_at": snap.updated_at})

@router.post("/content/preview")
@require_capability("write_post")
def preview_content_route(request: Request) -> Response:
    raw = request.json if isinstance(request.json, dict) else request.form
    body_text = str(raw.get("body", ""))
    html = render_content(body_text, allow_unfiltered=can(request.user, "unfiltered_html"))
    return Response.json({"ok": True, "html": html})

@router.get("/posts/<slug>/revisions")
@require_capability("write_post")
def revision_diff_page(request: Request, slug: str) -> Response:
    try:
        post = get_post_by_slug(slug)
    except NotFoundError:
        return Response.not_found()
    if not can(request.user, "edit_post", post):
        return Response.html("<h1>403 – Forbidden</h1>", status=403)
    revs = get_revisions(post.id)
    diff_data = None
    if len(revs) >= 2:
        try:
            to_r = int(request.query_string.get("to", str(revs[0].revision)))
            from_r = int(request.query_string.get("from", str(revs[1].revision)))
            diff_data = diff_revisions(post.id, from_r, to_r)
        except (ValueError, NotFoundError):
            diff_data = None
    return Response.html(admin_render("admin/revision_diff.html", request, {
        "menu": [], "bar_left": [], "bar_right": [], "section": "posts", "comment_count": 0,
        "post": post, "revisions": revs, "diff_data": diff_data,
    }))

@router.post("/posts/<slug>/unlock")
def unlock_post_route(request: Request, slug: str) -> Response:
    try:
        post = get_post_by_slug(slug)
    except NotFoundError:
        return Response.not_found()
    if verify_post_password(post, request.form.get("post_password", "")):
        resp = Response.redirect(f"/posts/{post.slug}")
        resp.set_cookie(f"{_pw_cookie_name(post.id)}={_pw_cookie_value(post)}; Max-Age=86400; Path=/; HttpOnly; SameSite=Lax")
        return resp
    return Response.html(_pw_gate_html(request, post, f"/posts/{post.slug}/unlock", "Incorrect password."), status=403)

@router.post("/pages/<slug>/unlock")
def unlock_page_route(request: Request, slug: str) -> Response:
    try:
        page = get_page_by_slug(slug)
    except NotFoundError:
        return Response.not_found()
    if verify_post_password(page, request.form.get("post_password", "")):
        resp = Response.redirect(f"/pages/{page.slug}")
        resp.set_cookie(f"{_pw_cookie_name(page.id)}={_pw_cookie_value(page)}; Max-Age=86400; Path=/; HttpOnly; SameSite=Lax")
        return resp
    return Response.html(_pw_gate_html(request, page, f"/pages/{page.slug}/unlock", "Incorrect password."), status=403)

@router.post("/comments")
def submit_comment_route(request: Request) -> Response:
    from cms.comments.service import CommentError, RateLimitError, create_comment
    raw_pid = request.form.get("post_id", "").strip()
    try:
        pid = int(raw_pid)
    except ValueError:
        return Response.html("<h1>400 – Invalid post ID</h1>", status=400)
    post = QuerySet(Post).filter(id=pid).first()
    if post is None:
        return Response.not_found("Post not found.")
    back = f"/pages/{post.slug}#comments" if post.content_type == "page" else f"/posts/{post.slug}#comments"
    ip = (request.header("X-Forwarded-For", "").split(",")[0].strip()
          or request.header("X-Real-IP", "")
          or "local")
    try:
        comment = create_comment(
            post.id,
            request.form.get("comment", ""),
            author=request.form.get("author", ""),
            email=request.form.get("email", ""),
            url=request.form.get("url", ""),
            parent_id=int(request.form.get("comment_parent", "0") or 0),
            user=request.user,
            ip=ip,
            user_agent=request.header("User-Agent", ""),
            honeypot=request.form.get("website_hp", ""),
        )
    except RateLimitError as exc:
        return Response.html(f"<h1>429 – Too Many Requests</h1><p>{exc}</p>", status=429)
    except (CommentError, ValueError) as exc:
        return _redirect_with_flash(back, str(exc), "err")
    msg = (
        "Your comment is awaiting moderation."
        if comment.comment_approved == "0"
        else ("Your comment was flagged for review." if comment.comment_approved == "spam" else "Comment posted.")
    )
    return _redirect_with_flash(back, msg, "ok")

# ── Post / page view (must come after specific routes) ───────────────────────

@router.get("/posts/<slug>")
def single_post(request: Request, slug: str) -> Response:
    publish_due_scheduled_posts()
    try:
        post = get_post_by_slug(slug)
        if not post.is_published:
            if not request.is_authenticated:
                return Response.redirect("/login")
            if not can(request.user, "read_post", post):
                return Response.html(theme_render("404", request, {"page_title": "Page Not Found"}), status=404)
        elif request.query_string.get("preview") != "true":
            post.increment_views()
        if not _is_post_unlocked(request, post):
            return Response.html(_pw_gate_html(request, post, f"/posts/{post.slug}/unlock"), status=401)
        from cms.comments.service import comments_open, get_comment_tree
        from cms.taxonomy.service import get_object_terms
        resp = Response.html("")
        extra_csrf = csrf_token_for(request) if request.user else issue_anon_csrf(request, resp)
        html = theme_render("single", request, {
            "post": post,
            "csrf_token": extra_csrf,
            "rendered_body": render_content(post.body, post=post),
            "featured_image_url": get_featured_image_url(post.id),
            "post_categories": get_object_terms(post.id, "category"),
            "post_tags": get_object_terms(post.id, "post_tag"),
            "comments_tree": get_comment_tree(post.id, status="1"),
            "comments_open": comments_open(post),
            "comment_count": post.comment_count or 0,
        })
        resp.body = html
        clear_flash(resp)
        return resp
    except NotFoundError:
        from cms.routing.rewrites import find_post_by_old_slug, get_permalink
        moved = find_post_by_old_slug(slug)
        if moved is not None:
            return Response.redirect(get_permalink(moved), permanent=True)
        html = theme_render("404", request, {"page_title": "Page Not Found"})
        return Response.html(html, status=404)


def _render_term_archive(request: Request, taxonomy: str, slug: str, tpl: str) -> Response:
    from cms.taxonomy.service import get_objects_in_term, get_taxonomy
    cfg = get_taxonomy(taxonomy)
    if not cfg or not cfg["public"]:
        return Response.html(theme_render("404", request, {"page_title": "Page Not Found"}), status=404)
    try:
        page = max(1, int(request.query_string.get("page", "1")))
    except ValueError:
        page = 1
    try:
        per_page = max(1, min(100, int(Setting.get_value("posts_per_page", "10"))))
    except (TypeError, ValueError):
        per_page = 10
    posts, total, term = get_objects_in_term(taxonomy, slug, status="published", page=page, per_page=per_page)
    if term is None:
        return Response.html(theme_render("404", request, {"page_title": "Page Not Found"}), status=404)
    pages = (total + per_page - 1) // per_page if total else 0
    html = theme_render(tpl, request, {
        "posts": posts,
        "total_posts": total,
        "archive_title": f"{cfg['singular']}: {term['name']}",
        "archive_description": term["description"],
        "archive_term": term,
        "archive_url": term["url"],
        "current_page": page,
        "per_page": per_page,
        "total_pages": pages,
        "prev_page": page - 1 if page > 1 else None,
        "next_page": page + 1 if page < pages else None,
    })
    return Response.html(html)


@router.get("/category/<slug>")
def category_archive(request: Request, slug: str) -> Response:
    return _render_term_archive(request, "category", slug, "category")


@router.get("/tag/<slug>")
def tag_archive(request: Request, slug: str) -> Response:
    return _render_term_archive(request, "post_tag", slug, "tag")


@router.get("/taxonomy/<taxonomy>/<slug>")
def taxonomy_archive(request: Request, taxonomy: str, slug: str) -> Response:
    return _render_term_archive(request, taxonomy, slug, "taxonomy")

# ── Pretty pagination, feeds, sitemaps, robots, author & date archives ───────

@router.get("/posts/page/<pageno>")
def post_list_paged(request: Request, pageno: str) -> Response:
    publish_due_scheduled_posts()
    try:
        page_num = max(1, int(pageno))
    except ValueError:
        return Response.not_found()
    try:
        per_page = max(1, min(100, int(Setting.get_value("posts_per_page", "10"))))
    except (TypeError, ValueError):
        per_page = 10
    posts, total = list_posts(status="published", page=page_num, per_page=per_page, sticky_first=True)
    pages = (total + per_page - 1) // per_page if total else 0
    html = theme_render("index", request, {
        "posts": posts, "total_posts": total,
        "featured_images": {p.id: get_featured_image_url(p.id) for p in posts},
        "sticky_ids": set(get_sticky_post_ids()),
        "current_page": page_num, "per_page": per_page, "total_pages": pages,
        "show_hero": False,
        "prev_page": page_num - 1 if page_num > 1 else None,
        "next_page": page_num + 1 if page_num < pages else None,
    })
    return Response.html(html)

@router.get("/category/<slug>/page/<pageno>")
def category_archive_paged(request: Request, slug: str, pageno: str) -> Response:
    request.query_string["page"] = pageno
    return _render_term_archive(request, "category", slug, "category")

@router.get("/tag/<slug>/page/<pageno>")
def tag_archive_paged(request: Request, slug: str, pageno: str) -> Response:
    request.query_string["page"] = pageno
    return _render_term_archive(request, "post_tag", slug, "tag")

def _feed_posts(limit: int | None = None):
    publish_due_scheduled_posts()
    if limit is None:
        try:
            limit = max(1, min(100, int(Setting.get_value("posts_per_rss", "10"))))
        except (TypeError, ValueError):
            limit = 10
    posts, _ = list_posts(status="published", per_page=limit)
    full_text = str(Setting.get_value("rss_use_excerpt", "0")).lower() not in ("1", "true", "yes")
    return posts, full_text

@router.regex(r"^/feed/?$")
def rss_feed_route(request: Request) -> Response:
    from cms.feeds import generate_rss
    posts, full_text = _feed_posts()
    base = _base_url(request)
    xml = generate_rss(
        posts,
        title=Setting.get_value("site_name", "PyServer"),
        link=f"{base}/",
        description=Setting.get_value("site_tagline", ""),
        feed_url=f"{base}/feed/",
        full_text=full_text,
    )
    return Response(body=xml, status=200, content_type="application/rss+xml; charset=utf-8")

@router.regex(r"^/feed/atom/?$")
def atom_feed_route(request: Request) -> Response:
    from cms.feeds import generate_atom
    posts, full_text = _feed_posts()
    base = _base_url(request)
    xml = generate_atom(
        posts,
        title=Setting.get_value("site_name", "PyServer"),
        link=f"{base}/",
        subtitle=Setting.get_value("site_tagline", ""),
        feed_url=f"{base}/feed/atom/",
        full_text=full_text,
    )
    return Response(body=xml, status=200, content_type="application/atom+xml; charset=utf-8")

@router.regex(r"^/feed/rdf/?$")
def rdf_feed_route(request: Request) -> Response:
    from cms.feeds import generate_rdf
    posts, _ = _feed_posts()
    base = _base_url(request)
    xml = generate_rdf(
        posts,
        title=Setting.get_value("site_name", "PyServer"),
        link=f"{base}/",
        description=Setting.get_value("site_tagline", ""),
        feed_url=f"{base}/feed/rdf/",
    )
    return Response(body=xml, status=200, content_type="application/rdf+xml; charset=utf-8")

@router.regex(r"^/comments/feed/?$")
def comments_feed_route(request: Request) -> Response:
    from cms.feeds import generate_comments_rss
    rows = QuerySet(Comment).filter(comment_approved="1").order_by("-comment_date").limit(20).all()
    post_map = {p.id: p for p in QuerySet(Post).filter(status="published").all()}
    base = _base_url(request)
    xml = generate_comments_rss(
        rows,
        title=f"Comments for {Setting.get_value('site_name', 'PyServer')}",
        link=f"{base}/",
        description="Latest comments",
        feed_url=f"{base}/comments/feed/",
        post_map=post_map,
    )
    return Response(body=xml, status=200, content_type="application/rss+xml; charset=utf-8")

@router.get("/category/<slug>/feed")
def category_feed_route(request: Request, slug: str) -> Response:
    from cms.feeds import generate_rss
    from cms.taxonomy.service import get_objects_in_term
    posts, _total, term = get_objects_in_term("category", slug, status="published", per_page=20)
    if term is None:
        return Response.not_found()
    base = _base_url(request)
    xml = generate_rss(
        posts,
        title=f"{term['name']} · {Setting.get_value('site_name', 'PyServer')}",
        link=f"{base}/category/{slug}",
        description=term["description"],
        feed_url=f"{base}/category/{slug}/feed",
        full_text=True,
    )
    return Response(body=xml, status=200, content_type="application/rss+xml; charset=utf-8")

@router.get("/posts/<slug>/feed")
def post_comments_feed_route(request: Request, slug: str) -> Response:
    from cms.feeds import generate_comments_rss
    try:
        post = get_post_by_slug(slug)
    except NotFoundError:
        return Response.not_found()
    if not post.is_published:
        return Response.not_found()
    rows = QuerySet(Comment).filter(comment_post_id=post.id, comment_approved="1").order_by("-comment_date").limit(20).all()
    base = _base_url(request)
    xml = generate_comments_rss(
        rows,
        title=f"Comments on: {post.title}",
        link=f"{base}/posts/{post.slug}",
        description="",
        feed_url=f"{base}/posts/{post.slug}/feed",
        post_map={post.id: post},
    )
    return Response(body=xml, status=200, content_type="application/rss+xml; charset=utf-8")

@router.get("/wp-sitemap.xml")
def sitemap_index_route(request: Request) -> Response:
    from cms.sitemaps import generate_sitemap_index, is_blog_public
    if not is_blog_public():
        return Response.not_found()
    return Response(body=generate_sitemap_index(_base_url(request)), status=200, content_type="application/xml; charset=utf-8")

@router.regex(r"^/wp-sitemap-(posts|pages|category|post_tag|users)-(\d+)\.xml$")
def sitemap_sub_route(request: Request, kind: str, page_str: str) -> Response:
    from cms.sitemaps import generate_sub_sitemap, is_blog_public
    if not is_blog_public():
        return Response.not_found()
    xml = generate_sub_sitemap(kind, int(page_str), _base_url(request))
    if xml is None:
        return Response.not_found()
    return Response(body=xml, status=200, content_type="application/xml; charset=utf-8")

@router.get("/robots.txt")
def robots_txt_route(request: Request) -> Response:
    from cms.sitemaps import generate_robots_txt
    return Response.text(generate_robots_txt(_base_url(request)), status=200)

@router.get("/author/<nicename>")
def author_archive_route(request: Request, nicename: str) -> Response:
    u = QuerySet(User).filter(user_nicename=nicename).first() or QuerySet(User).filter(user_login=nicename).first()
    if u is None:
        return Response.html(theme_render("404", request, {"page_title": "Page Not Found"}), status=404)
    try:
        page_num = max(1, int(request.query_string.get("page", "1")))
    except ValueError:
        page_num = 1
    posts, total = list_posts(status="published", author_id=u.id, page=page_num, per_page=10)
    pages = (total + 9) // 10 if total else 0
    return Response.html(theme_render("archive", request, {
        "posts": posts, "total_posts": total,
        "archive_title": f"Author: {u.display_name or u.name}",
        "archive_description": u.bio or "",
        "archive_url": f"/author/{nicename}",
        "current_page": page_num, "per_page": 10, "total_pages": pages,
        "prev_page": page_num - 1 if page_num > 1 else None,
        "next_page": page_num + 1 if page_num < pages else None,
    }))

@router.get("/author/<nicename>/page/<pageno>")
def author_archive_paged_route(request: Request, nicename: str, pageno: str) -> Response:
    request.query_string["page"] = pageno
    return author_archive_route(request, nicename)

@router.regex(r"^/(\d{4})(?:/(\d{2})(?:/(\d{2}))?)?/?$")
def date_archive_route(request: Request, year: str, month: str | None = None, day: str | None = None) -> Response:
    publish_due_scheduled_posts()
    prefix = f"{year}-{month}-{day}" if day else (f"{year}-{month}" if month else f"{year}-")
    all_pub = QuerySet(Post).filter(content_type="post", status="published").order_by("-created_at").all()
    matched = [p for p in all_pub if (p.published_at or p.created_at or "").startswith(prefix)]
    label = f"{year}-{month}-{day}" if day else (f"{year}-{month}" if month else year)
    return Response.html(theme_render("archive", request, {
        "posts": matched, "total_posts": len(matched),
        "archive_title": f"Archive: {label}",
        "archive_description": "",
        "archive_url": request.path,
        "current_page": 1, "per_page": max(1, len(matched)), "total_pages": 1,
        "prev_page": None, "next_page": None,
    }))

def _rewrite_fallback(request: Request) -> Response | None:
    if request.method != "GET":
        return None
    from cms.routing.rewrites import match_rewrite_rule, resolve_permalink_post
    custom = match_rewrite_rule(request.path)
    if custom is not None:
        handler, match = custom
        return handler(request, match)
    post, redirect_url = resolve_permalink_post(request.path)
    if redirect_url:
        return Response.redirect(redirect_url, permanent=True)
    if post is not None:
        return single_post(request, post.slug)
    return None

router.set_fallback(_rewrite_fallback)

@router.get("/content/<post_type>/<slug>")
def custom_type_view(request: Request, post_type: str, slug: str) -> Response:
    from cms.content.post_types import get_post_type
    config_type = get_post_type(post_type)
    item = None
    if config_type and config_type["public"] and not config_type["builtin"]:
        item = QuerySet(Post).filter(content_type=post_type, slug=slug).first()
    if item is None or (item.status != "published" and not can(request.user, "write_post")):
        return Response.html(theme_render("404", request, {"page_title": "Page Not Found"}), status=404)
    return Response.html(theme_render("single", request, {
        "post": item,
        "rendered_body": render_content(item.body, post=item),
    }))

@router.get("/pages/<path:slug_path>")
def cms_page(request: Request, slug_path: str) -> Response:
    publish_due_scheduled_posts()
    try:
        page = get_page_by_path(slug_path)
        pfp_id = str(Setting.get_value("page_for_posts", "0") or "0")
        if pfp_id.isdigit() and int(pfp_id) == page.id and page.is_published:
            return post_list(request)
        if not page.is_published and not can(request.user, "read_post", page):
            return Response.html(theme_render("404", request, {"page_title": "Page Not Found"}), status=404)
        if not _is_post_unlocked(request, page):
            return Response.html(_pw_gate_html(request, page, f"/pages/{page.slug}/unlock"), status=401)
        from cms.comments.service import comments_open, get_comment_tree
        custom_tpl = get_page_template(page.id)
        tpl = custom_tpl if (custom_tpl and loader.active.has_template(custom_tpl)) else "page"
        resp = Response.html("")
        extra_csrf = csrf_token_for(request) if request.user else issue_anon_csrf(request, resp)
        html = theme_render(tpl, request, {
            "page": page,
            "csrf_token": extra_csrf,
            "rendered_body": render_content(page.body, post=page),
            "featured_image_url": get_featured_image_url(page.id),
            "comments_tree": get_comment_tree(page.id, status="1"),
            "comments_open": comments_open(page),
            "comment_count": page.comment_count or 0,
        })
        resp.body = html
        clear_flash(resp)
        return resp
    except NotFoundError:
        html = theme_render("404", request, {"page_title": "Page Not Found"})
        return Response.html(html, status=404)

# ── Auth ──────────────────────────────────────────────────────────────────────

@router.any("/login")
def login_page(request: Request) -> Response:
    from modules.auth.login_page import safe_next
    next_url = safe_next(request.query_string.get("next") or request.form.get("next"))
    if request.user:
        dest = hooks.apply_filters("auth.login.redirect", next_url or "/dashboard", request.user, request)
        return Response.redirect(safe_next(dest) or next_url or "/dashboard")
    if request.method == "GET":
        resp = Response.html("")
        tok = issue_anon_csrf(request, resp)
        resp.body = admin_render("login.html", request, {
            "prefill_email": "", "csrf_token": tok,
            "form_before": hooks.apply_filters("auth.login.form_before", "", request),
            "form_after": hooks.apply_filters("auth.login.form_after", "", request),
        })
        return resp
    form = dict(request.form)
    email = form.get("email", "")
    from blocks.rate_limit import check_login_lockout, clear_login_failures, client_ip, record_login_failure
    ip = client_ip(request)
    lock_secs = check_login_lockout(ip, email)
    if lock_secs:
        resp = Response.html(admin_render("login.html", request, {
            "error": f"Too many failed sign-in attempts. Try again in {lock_secs} seconds.",
            "prefill_email": email,
            "form_before": hooks.apply_filters("auth.login.form_before", "", request),
            "form_after": hooks.apply_filters("auth.login.form_after", "", request),
        }), status=429)
        resp.set_header("Retry-After", str(lock_secs))
        return resp
    try:
        hooks.run_hook("auth.login.before", request, form)
        errors = hooks.apply_filters("auth.login.validate", [], form, request)
        if errors:
            raise AuthError(" ".join(errors))
        creds = hooks.apply_filters(
            "auth.login.credentials",
            {"email": email, "password": form.get("password", "")},
            request,
        )
        email = creds["email"]
        user, token = auth_login(creds["email"], creds["password"])
        verdict = hooks.apply_filters("auth.login.allowed", True, user, request)
        if verdict is not True:
            sessions.delete(token)
            raise AuthError(verdict if isinstance(verdict, str) else "Sign in is not permitted.")
    except AuthError as e:
        record_login_failure(ip, email)
        message = hooks.apply_filters("auth.login.error_message", str(e), e, request)
        hooks.run_hook("auth.login.failed", email, message, request)
        return Response.html(admin_render("login.html", request, {
            "error": message, "prefill_email": email,
            "form_before": hooks.apply_filters("auth.login.form_before", "", request),
            "form_after": hooks.apply_filters("auth.login.form_after", "", request),
        }))
    clear_login_failures(ip, email)
    hooks.run_hook("auth.login.after", user, request)
    default_dest = next_url or "/dashboard"
    chosen = hooks.apply_filters("auth.login.redirect", default_dest, user, request)
    resp = Response.redirect(safe_next(chosen) or default_dest)
    resp.set_cookie(sessions.make_cookie(token, request=request))
    return hooks.apply_filters("auth.login.response", resp, user, request)

@router.any("/register")
def register_page(request: Request) -> Response:
    if request.user: return Response.redirect("/dashboard")
    can_reg = str(Setting.get_value("users_can_register", "1")) in ("1", "true", "yes")
    if not can_reg:
        return Response.html(
            admin_render("login.html", request, {
                "error": "User registration is currently disabled.", "prefill_email": "",
            }),
            status=403,
        )
    if request.method == "GET":
        resp = Response.html("")
        tok = issue_anon_csrf(request, resp)
        resp.body = admin_render("register.html", request,
                                 {"prefill_name": "", "prefill_email": "", "csrf_token": tok})
        return resp
    name  = request.form.get("name","")
    email = request.form.get("email","")
    pw    = request.form.get("password","")
    configured_role = str(Setting.get_value("default_role", "member") or "member").lower()
    role = configured_role if configured_role in SELF_REGISTER_ROLES else "member"
    try:
        auth_register(
            name, email, pw, role=role,
            allow_weak_password=request.form.get("allow_weak_password") == "1",
        )
        user, token = auth_login(email, pw)
    except (RegistrationError, AuthError) as e:
        return Response.html(admin_render("register.html", request,
                                          {"error": str(e), "prefill_name": name,
                                           "prefill_email": email,
                                           "allow_weak_password": request.form.get("allow_weak_password") == "1"}))
    resp = Response.redirect("/dashboard")
    resp.set_cookie(sessions.make_cookie(token, request=request))
    return resp

@router.post("/logout")
def logout(request: Request) -> Response:
    auth_logout(request)
    resp = Response.redirect("/login")
    resp.set_cookie(sessions.clear_cookie())
    return resp

def _base_url(request: Request) -> str:
    host = request.header("Host", f"{config.HOST}:{config.PORT}")
    proto = request.header("X-Forwarded-Proto", "http").split(",")[0].strip() or "http"
    return f"{proto}://{host}"

@router.any("/forgot-password")
def forgot_password_page(request: Request) -> Response:
    if request.method == "GET":
        resp = Response.html("")
        tok = issue_anon_csrf(request, resp)
        resp.body = admin_render("forgot_password.html", request, {"message": None, "error": None, "csrf_token": tok})
        return resp
    from blocks.rate_limit import client_ip, limiter
    allowed, retry = limiter.allow("forgot_pw", client_ip(request), limit=5, window_seconds=900)
    if not allowed:
        resp = Response.html(admin_render("forgot_password.html", request, {
            "message": None,
            "error": f"Too many password reset requests. Try again in {retry} seconds.",
        }), status=429)
        resp.set_header("Retry-After", str(retry))
        return resp
    ident = request.form.get("identifier", "").strip()
    if ident:
        request_password_reset(ident, base_url=_base_url(request))
    return Response.html(admin_render("forgot_password.html", request, {
        "message": "If an account matches that email or username, a password reset link has been sent.",
        "error": None,
    }))

@router.any("/reset-password")
def reset_password_page(request: Request) -> Response:
    if request.method == "GET":
        login_id = request.query_string.get("login", "").strip()
        key = request.query_string.get("key", "").strip()
        valid = verify_reset_token(login_id, key) is not None
        resp = Response.html("")
        tok = issue_anon_csrf(request, resp)
        resp.body = admin_render("reset_password.html", request, {
            "valid": valid,
            "reset_login": login_id,
            "reset_key": key,
            "error": None if valid else "This password reset link is invalid or has expired.",
            "csrf_token": tok,
        })
        return resp
    login_id = request.form.get("login", "").strip()
    key = request.form.get("key", "").strip()
    new_pw = request.form.get("new_password", "")
    confirm = request.form.get("confirm_password", "")
    if new_pw != confirm:
        return Response.html(admin_render("reset_password.html", request, {
            "valid": verify_reset_token(login_id, key) is not None,
            "reset_login": login_id,
            "reset_key": key,
            "error": "Passwords do not match.",
        }), status=400)
    try:
        reset_password(
            login_id, key, new_pw,
            allow_weak_password=request.form.get("allow_weak_password") == "1",
        )
    except AuthError as exc:
        return Response.html(admin_render("reset_password.html", request, {
            "valid": False,
            "reset_login": login_id,
            "reset_key": key,
            "error": str(exc),
        }), status=400)
    return _redirect_with_flash("/login", "Your password has been reset. Please sign in.", "ok")

@router.get("/account/verify-email")
@require_login
def verify_email_change_route(request: Request) -> Response:
    tok = request.query_string.get("token", "").strip()
    try:
        confirm_email_change(request.user.id, tok)
        return _redirect_with_flash("/py-admin/profile.py", "Your email address has been updated.", "ok")
    except AuthError as exc:
        return _redirect_with_flash("/py-admin/profile.py", str(exc), "err")

@router.route("/py-cron.py", methods=["GET", "POST"])
def py_cron_endpoint(request: Request) -> Response:
    import hmac
    import os
    from blocks.cron import run_due_events
    secret = (os.environ.get("CRON_SECRET") or "").strip()
    if secret:
        provided = request.query_string.get("token", "") or request.header("X-Cron-Token", "")
        if not hmac.compare_digest(provided, secret):
            return Response.json({"ok": False, "error": "Forbidden."}, status=403)
    executed = run_due_events()
    return Response.json({"ok": True, "executed": executed})

from modules.auth.login_page import register_login_routes
register_login_routes(router, admin_render)

# ── Protected ─────────────────────────────────────────────────────────────────

@router.get("/dashboard")
@require_login
def dashboard(request: Request) -> Response:
    all_posts = QuerySet(Post).filter(content_type="post").all()
    resp = Response.html(admin_render("dashboard.html", request, {
        "stats": {
            "total":     len(all_posts),
            "published": sum(1 for p in all_posts if p.status == "published"),
            "drafts":    sum(1 for p in all_posts if p.status == "draft"),
        },
        "recent_posts": sorted(all_posts, key=lambda p: p.created_at, reverse=True)[:8],
        "can_write":    can(request.user, "write_post"),
    }))
    clear_flash(resp)
    return resp

@router.any("/account/password")
@require_login
def change_pw_page(request: Request) -> Response:
    if request.method == "GET":
        resp = Response.html(admin_render("change_password.html", request, {"success": None}))
        clear_flash(resp)
        return resp
    new_pw  = request.form.get("new_password","")
    confirm = request.form.get("confirm_password","")
    if new_pw != confirm:
        return Response.html(admin_render("change_password.html", request,
                                          {"error":"Passwords do not match.","success":None,
                                           "allow_weak_password": request.form.get("allow_weak_password") == "1"}))
    try:
        change_password(
            request.user.id, request.form.get("old_password",""), new_pw,
            allow_weak_password=request.form.get("allow_weak_password") == "1",
        )
        user, token = auth_login(request.user.email, new_pw)
    except AuthError as e:
        return Response.html(admin_render("change_password.html", request,
                                          {"error":str(e),"success":None,
                                           "allow_weak_password": request.form.get("allow_weak_password") == "1"}))
    resp = Response.html(admin_render("change_password.html", request,
                                      {"error":None,"success":"Password updated."}))
    resp.set_cookie(sessions.make_cookie(token))
    return resp

# ── Admin ─────────────────────────────────────────────────────────────────────

from blocks.plugin_loader import PluginLoader
PLUGINS_DIR = os.path.join(os.path.dirname(__file__), "plugins")
MU_PLUGINS_DIR = os.path.join(os.path.dirname(__file__), "mu-plugins")
DROPINS_DIR = os.path.join(os.path.dirname(__file__), "dropins")
from blocks.cache import (
    PageCacheMiddleware,
    load_advanced_cache_dropin,
    load_object_cache_dropin,
    register_page_cache_invalidation,
)
load_object_cache_dropin(DROPINS_DIR)
load_advanced_cache_dropin(DROPINS_DIR)
register_page_cache_invalidation(hooks)
from blocks.audit import register_audit_hooks
from modules.auth.two_factor import register_2fa_hook
register_audit_hooks(hooks)
register_2fa_hook(hooks)
plugin_loader = PluginLoader(PLUGINS_DIR, hooks=hooks, mu_dir=MU_PLUGINS_DIR, dropins_dir=DROPINS_DIR)
plugin_loader.load_all()

from modules.admin.routes import register_admin_routes
register_admin_routes(router, admin_render, _redirect_with_flash, loader, plugin_loader=plugin_loader)

@router.get("/admin")
def legacy_admin_route(request: Request) -> Response:
    return Response.redirect("/py-admin")


@router.any("/py-admin/users/<uid>/edit")
@require_capability("manage_users")
def admin_edit_user(request: Request, uid: str) -> Response:
    from cms.users.avatar import get_avatar_url
    from database.meta import delete_meta, get_meta, update_meta
    try:
        user = QuerySet(User).get(id=int(uid))
    except (ValueError, User.DoesNotExist, User.MultipleObjectsReturned):
        return Response.not_found()

    error = None
    saved = False
    if request.method == "POST":
        action = request.form.get("action", "")
        if action == "add_meta":
            mk = request.form.get("meta_key", "").strip()
            if mk and not mk.startswith("_"):
                update_meta("user", user.id, mk, request.form.get("meta_value", ""))
                saved = True
            else:
                error = "Meta key must be non-empty and cannot start with '_'."
        elif action == "delete_meta":
            mk = request.form.get("meta_key", "")
            if mk and not mk.startswith("_"):
                delete_meta("user", user.id, mk)
                saved = True
        else:
            email = request.form.get("email", "").strip().lower()
            if not email or "@" not in email:
                error = "Enter a valid email address."
            else:
                duplicate = QuerySet(User).filter(email=email).first()
                if duplicate and duplicate.id != user.id:
                    error = "That email address is already used by another account."
            color = request.form.get("admin_color_scheme", "fresh")
            colors = {"fresh", "light", "blue", "coffee", "ectoplasm", "midnight", "ocean", "sunrise"}
            if not error and color not in colors:
                error = "Choose a valid admin color scheme."
            from modules.admin.customizer import clean_url
            raw_url = request.form.get("user_url", "").strip()
            safe_url = clean_url(raw_url)
            if not error and safe_url is None:
                error = "Website URL must start with /, http://, or https://."
            if not error:
                user.first_name = request.form.get("first_name", "").strip()
                user.last_name = request.form.get("last_name", "").strip()
                user.nickname = request.form.get("nickname", "").strip() or user.name
                user.display_name = request.form.get("display_name", "").strip() or user.nickname
                user.name = user.display_name
                user.email = email
                user.user_url = safe_url or ""
                user.bio = request.form.get("bio", "").strip()
                user.rich_editing = int(request.form.get("disable_visual_editor") != "1")
                user.admin_color_scheme = color
                user.comment_shortcuts = int(request.form.get("comment_shortcuts") == "1")
                user.show_admin_bar_front = int(request.form.get("show_admin_bar_front") == "1")
                user.save()
                saved = True

    raw_meta = get_meta("user", user.id)
    response = Response.html(admin_render("admin_user.html", request, {
        "edit_user": user,
        "avatar_url": get_avatar_url(user, size=72),
        "user_meta": {k: v for k, v in raw_meta.items() if not k.startswith("_")},
        "profile_error": error,
        "profile_saved": saved,
        "admin_color_options": [
            ("fresh", "Default"), ("light", "Light"), ("blue", "Blue"),
            ("coffee", "Coffee"), ("ectoplasm", "Ectoplasm"),
            ("midnight", "Midnight"), ("ocean", "Ocean"), ("sunrise", "Sunrise"),
        ],
    }))
    return response

@router.post("/admin/users/<uid>/role")
@require_capability("manage_roles")
def admin_change_role(request: Request, uid: str) -> Response:
    try:
        target_id = int(uid)
        new_role = request.form.get("role", "")
        if target_id == request.user.id and new_role != "admin":
            return _redirect_with_flash("/py-admin/users.py", "You cannot remove your own admin role.", "err")
        target_user = QuerySet(User).get(id=target_id)
        old_role = target_user.role
        update_role(target_id, new_role, changed_by=request.user)
        hooks.run_hook("auth.role_changed", actor=request.user, target=target_user, old_role=old_role, new_role=new_role, request=request)
        return _redirect_with_flash("/py-admin/users.py", "Role updated.")
    except (ValueError, AuthError) as e:
        return _redirect_with_flash("/py-admin/users.py", str(e), "err")

@router.post("/admin/users/<uid>/toggle")
@require_capability("manage_users")
def admin_toggle_user(request: Request, uid: str) -> Response:
    try:
        u = QuerySet(User).get(id=int(uid))
        if u.id == request.user.id and u.active:
            return _redirect_with_flash("/py-admin/users.py", "You cannot deactivate your own account.", "err")
        if u.role == "admin" and u.active and QuerySet(User).filter(role="admin", active=1).count() <= 1:
            return _redirect_with_flash("/py-admin/users.py", "Cannot deactivate the last active administrator.", "err")
        u.active = 0 if u.active else 1
        u.save()
        if not u.active: sessions.delete_for_user(u.id)
        msg = f"User '{u.name}' {'activated' if u.active else 'deactivated'}."
    except Exception as e:
        return _redirect_with_flash("/py-admin/users.py", str(e), "err")
    return _redirect_with_flash("/py-admin/users.py", msg)

@router.post("/admin/settings")
@require_capability("manage_settings")
def admin_save_settings(request: Request) -> Response:
    ppp = request.form.get("posts_per_page")
    if ppp is not None:
        try:
            ppp_int = int(ppp.strip())
            if not 1 <= ppp_int <= 100:
                raise ValueError()
        except ValueError:
            return _redirect_with_flash("/py-admin/options-general.py", "Posts per page must be a number between 1 and 100.", "err")
        Setting.set_value("posts_per_page", str(ppp_int))
    for key in ("site_name", "site_tagline"):
        val = request.form.get(key)
        if val is not None: Setting.set_value(key, val.strip())
    if "users_can_register_present" in request.form:
        Setting.set_value("users_can_register", "1" if request.form.get("users_can_register") == "1" else "0")
    dr = request.form.get("default_role")
    if dr and dr.strip().lower() in SELF_REGISTER_ROLES:
        Setting.set_value("default_role", dr.strip().lower())
    raw_loc = request.form.get("locale")
    if raw_loc is not None:
        from blocks.i18n import get_available_locales
        loc_val = raw_loc.strip()
        if loc_val in {code for code, _lbl in get_available_locales()}:
            Setting.set_value("locale", loc_val, group="general")
    return _redirect_with_flash("/py-admin/options-general.py", "Settings saved.")

@router.post("/admin/theme")
@require_capability("manage_settings")
def admin_switch_theme(request: Request) -> Response:
    slug = request.form.get("theme","").strip()
    try:
        loader.switch(slug)
        Setting.set_value("active_theme", slug)
        return _redirect_with_flash("/py-admin/themes.py", f"Theme switched to '{loader.active.name}'.")
    except ThemeError as e:
        return _redirect_with_flash("/py-admin/themes.py", f"Theme error: {e}", "err")

# ── JSON API ──────────────────────────────────────────────────────────────────
from modules.api.routes import register_api_routes
register_api_routes(router, loader=loader, plugin_loader=plugin_loader)
from modules.api.xmlrpc import register_xmlrpc_routes
register_xmlrpc_routes(router)
from blocks.oembed import register_oembed_routes
register_oembed_routes(router)

# ── Middleware with maintenance mode + logging ────────────────────────────────

from blocks.middleware import LoggingMiddleware

class _MaintenanceMiddleware:
    """Return 503 to non-admin visitors when py_options.maintenance is true."""
    _BYPASS_PREFIXES = (
        "/login", "/py-login", "/logout", "/forgot-password", "/reset-password",
        "/py-cron.py", "/api/health", "/py-admin/assets/",
    )

    def __init__(self, inner) -> None:
        self._inner = inner

    def dispatch(self, request: Request) -> Response:
        maint = str(Setting.get_value("maintenance", "false") or "").lower() in ("1", "true", "yes")
        if maint and not request.is_admin and not request.path.startswith(self._BYPASS_PREFIXES):
            resp = Response.html(
                "<!doctype html><html><head><meta charset='utf-8'><title>Maintenance</title></head>"
                "<body style='font-family:sans-serif;max-width:560px;margin:80px auto;padding:20px'>"
                "<h1>Briefly unavailable for scheduled maintenance</h1>"
                "<p>Please check back in a few minutes.</p></body></html>",
                status=503,
            )
            resp.set_header("Retry-After", "300")
            return resp
        return self._inner.dispatch(request)

from modules.api.wp_v2 import APICORSMiddleware
auth   = AuthMiddleware(APICORSMiddleware(_MaintenanceMiddleware(PageCacheMiddleware(router))))
logged = LoggingMiddleware(auth)
server = Server(logged, host=config.HOST, port=config.PORT)

def wsgi_app(environ, start_response):
    from core.server import create_wsgi_app
    return create_wsgi_app(logged)(environ, start_response)

if __name__ == "__main__":
    from blocks.cron import start_cron_thread
    start_cron_thread()
    server.serve()
