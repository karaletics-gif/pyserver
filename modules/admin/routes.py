"""
modules/admin/routes.py – multi-page /py-admin interface (dashboard, posts, media,
pages, comments, appearance, users, tools, settings).

URLs mirror the WordPress admin layout with py-admin and .py in place of wp-admin and .php.
"""

from __future__ import annotations

import secrets
from datetime import datetime
from pathlib import Path
from urllib.parse import quote, urlencode

from core import config
from core.request import Request
from core.response import Response
from cookie.sanitizer import sanitize_for_user
from cms.content.service import (
    NotFoundError, ValidationError, create_page, update_page,
    delete_post as svc_delete_post, trash_post as svc_trash_post,
    restore_post as svc_restore_post, empty_trash as svc_empty_trash,
    get_featured_image_id, set_featured_image, get_page_template, set_page_template,
    get_page_tree, get_sticky_post_ids, set_post_sticky, get_revisions,
    publish_due_scheduled_posts,
)
from cms.content.slugs import slugify, unique_slug
from cms.content.models import Post, PostRevision
from cms.content.post_types import format_url, get_post_type, get_post_types
from cms.settings.model import Setting
from cms.users.model import User
from database.orm import QuerySet, _utc_now
from database.py_schema import Comment
from modules.admin.menu import build_bar, build_menu, type_key, type_urls
from modules.auth.permissions import (
    ROLE_HIERARCHY, SELF_REGISTER_ROLES, can, require_capability,
)
from modules.auth.service import (
    AuthError, RegistrationError, delete_user as svc_delete_user,
    list_users as svc_list_users, register as auth_register, update_role,
)
from modules.auth.sessions import sessions

ADMIN = "/py-admin"
PER_PAGE = 20
UPLOAD_URL = "/py-content/uploads"
ALLOWED_UPLOADS = {
    "jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png",
    "gif": "image/gif", "webp": "image/webp", "pdf": "application/pdf",
    "txt": "text/plain; charset=utf-8",
}
STATIC_DIR = Path(__file__).resolve().parent.parent.parent / "static" / "admin"
_STATIC_TYPES = {"css": "text/css; charset=utf-8", "js": "application/javascript; charset=utf-8"}


def url(page: str, **params) -> str:
    query = urlencode({k: v for k, v in params.items() if v not in (None, "")})
    return f"{ADMIN}/{page}.py" + (f"?{query}" if query else "")


def _now() -> str:
    return _utc_now()


def register_admin_routes(router, render, flash_redirect, loader, plugin_loader=None) -> None:
    """
    render(template, request, extra) -> str      internal template renderer
    flash_redirect(location, message, kind)      redirect with a flash notice
    loader                                       ThemeLoader (for Appearance)
    """

    def page(request: Request, template: str, section: str, sub: str = "all", **extra) -> Response:
        from blocks.flash import clear_flash

        from blocks.i18n import __, get_user_locale, html_lang, text_direction
        active_locale = get_user_locale(request.user)
        comment_count = QuerySet(Comment).filter(comment_approved="0").count()
        user_scheme = getattr(request.user, "admin_color_scheme", "fresh") or "fresh"
        ctx = {
            "menu": build_menu(request, section, sub, locale=active_locale),
            "section": section,
            "comment_count": comment_count,
            "admin_url": ADMIN,
            "admin_color_scheme": user_scheme,
            "active_locale": active_locale,
            "html_lang": html_lang(active_locale),
            "html_dir": text_direction(active_locale),
            "tr": (lambda text, domain="default", _loc=active_locale: __(text, domain, locale=_loc)),
        }
        ctx["bar_left"], ctx["bar_right"] = build_bar(
            request, Setting.get_value("site_name", "PyServer"), comment_count)
        ctx.update(extra)
        response = Response.html(render(f"admin/{template}", request, ctx))
        clear_flash(response)
        return response

    # ── Static assets ────────────────────────────────────────────────────────

    @router.get(f"{ADMIN}/assets/<filename>")
    def admin_asset(request: Request, filename: str) -> Response:
        path = STATIC_DIR / Path(filename).name
        mime = _STATIC_TYPES.get(path.suffix.lstrip(".").lower())
        if not mime or not path.is_file():
            return Response.not_found()
        return Response(body=path.read_text(encoding="utf-8"), content_type=mime)

    # ── Dashboard ────────────────────────────────────────────────────────────

    @router.any(url("admin-ajax"))
    def admin_ajax(request: Request) -> Response:
        from modules.admin.dashboard import dispatch_admin_ajax
        return dispatch_admin_ajax(request)

    @router.any(url("admin-post"))
    def admin_post(request: Request) -> Response:
        from modules.admin.dashboard import dispatch_admin_post
        return dispatch_admin_post(request)

    @router.post(url("screen-options"))
    @require_capability("read")
    def screen_options_save(request: Request) -> Response:
        from modules.admin.dashboard import list_registered_widget_meta, save_screen_options
        screen = (request.form.get("screen") or "dashboard").strip().lower()
        opts: dict = {}
        if screen == "dashboard":
            all_ids = [w["id"] for w in list_registered_widget_meta(request.user)]
            visible = set(request.form_list("visible_widgets"))
            if "screen_options_present" in request.form:
                opts["hidden_widgets"] = [wid for wid in all_ids if wid not in visible]
            collapsed = request.form_list("collapsed_widgets")
            if collapsed or "collapsed_present" in request.form:
                opts["collapsed_widgets"] = collapsed
        else:
            raw_pp = request.form.get("per_page", "").strip()
            if raw_pp.isdigit():
                opts["per_page"] = max(1, min(100, int(raw_pp)))
        saved = save_screen_options(request.user.id, screen, opts)
        if request.header("Accept", "").startswith("application/json") or request.form.get("format") == "json":
            return Response.json({"ok": True, "options": saved})
        dest = request.form.get("redirect_to", "").strip()
        if not dest.startswith("/") or dest.startswith("//"):
            dest = url("index") if screen == "dashboard" else url("edit")
        return flash_redirect(dest, "Screen options saved.", "ok")

    @router.get(ADMIN)
    @require_capability("edit_posts")
    def admin_root(request: Request) -> Response:
        return dashboard(request)

    @router.get(url("index"))
    @require_capability("edit_posts")
    def dashboard(request: Request) -> Response:
        from modules.admin.dashboard import (
            get_screen_options,
            list_registered_widget_meta,
            render_custom_dashboard_widgets,
        )
        all_posts = QuerySet(Post).filter(content_type="post").order_by("-created_at").all()
        if not can(request.user, "edit_others_posts"):
            posts = [p for p in all_posts if p.author_id == request.user.id]
        else:
            posts = all_posts
        stats = {
            "posts": len(posts),
            "published": sum(1 for p in posts if p.status == "published"),
            "drafts": sum(1 for p in posts if p.status == "draft"),
            "pages": QuerySet(Post).filter(content_type="page").count() if can(request.user, "edit_pages") else 0,
            "users": QuerySet(User).count() if can(request.user, "list_users") else 0,
            "comments": QuerySet(Comment).count() if can(request.user, "moderate_comments") else 0,
            "media": QuerySet(Post).filter(content_type="attachment").count() if can(request.user, "upload_files") else 0,
        }
        screen_opts = get_screen_options(request.user.id, "dashboard")
        hidden_widgets = set(screen_opts.get("hidden_widgets") or [])
        collapsed_widgets = set(screen_opts.get("collapsed_widgets") or [])
        widget_ctx = {"user": request.user, "stats": stats, "request": request}
        return page(
            request, "index.html", "dashboard",
            stats=stats,
            recent_posts=posts[:6],
            type_counts=[
                {"label": cfg["label"], "count": QuerySet(Post).filter(content_type=slug).count(),
                 "url": type_urls(slug)[0]}
                for slug, cfg in get_post_types().items() if not cfg["builtin"]
            ],
            recent_comments=(QuerySet(Comment).order_by("-created_at").limit(5).all()
                             if can(request.user, "moderate_comments") else []),
            active_theme=loader.active,
            can_write=can(request.user, "write_post"),
            can_pages=can(request.user, "edit_pages"),
            can_media=can(request.user, "upload_files"),
            can_comments=can(request.user, "moderate_comments"),
            can_users=can(request.user, "list_users"),
            can_themes=can(request.user, "switch_themes"),
            widget_meta=list_registered_widget_meta(request.user),
            hidden_widgets=hidden_widgets,
            collapsed_widgets=collapsed_widgets,
            custom_widgets=render_custom_dashboard_widgets(request.user, widget_ctx, screen_opts),
        )

    # ── Posts and pages list ─────────────────────────────────────────────────

    @router.any(url("edit"))
    @require_capability("edit_posts")
    def edit_list(request: Request) -> Response:
        types = get_post_types()
        post_type = request.query_string.get("post_type", "post")
        if post_type not in types:
            return Response.not_found()
        req_cap = "edit_pages" if post_type == "page" else "edit_posts"
        if not can(request.user, req_cap):
            return Response.html(f"<h1>403 – Forbidden</h1><p>Requires capability: <code>{req_cap}</code></p>", status=403)
        config_type = types[post_type]
        if request.method == "POST":
            return _list_action(request, post_type)

        publish_due_scheduled_posts()
        status = request.query_string.get("post_status", "")
        valid_tabs = ("published", "draft", "pending", "private", "future", "archived", "trash")
        if status not in valid_tabs:
            status = ""
        search = request.query_string.get("s", "").strip()
        cat_filter = request.query_string.get("category", "").strip()
        author_filter = request.query_string.get("author", "").strip()
        month_filter = request.query_string.get("m", "").strip()
        if not (len(month_filter) == 6 and month_filter.isdigit()):
            month_filter = ""
        try:
            paged = max(1, int(request.query_string.get("paged", "1")))
        except ValueError:
            paged = 1
        from modules.admin.dashboard import get_screen_options
        screen_opts = get_screen_options(request.user.id, f"edit_{post_type}")
        per_page = max(1, min(100, int(screen_opts.get("per_page") or PER_PAGE)))

        from database.orm import Q, get_connection
        others_cap = "edit_others_pages" if post_type == "page" else "edit_others_posts"
        base_qs = QuerySet(Post).filter(content_type=post_type)
        if not can(request.user, others_cap):
            base_qs = base_qs.filter(author_id=request.user.id)
        if author_filter.isdigit():
            base_qs = base_qs.filter(author_id=int(author_filter))
        if cat_filter and post_type == "post":
            base_qs = base_qs.tax_query("category", [cat_filter], field="slug")

        # Distinct Month/Year options via SQL (compatible with SQLite & MySQL)
        import calendar
        tbl = Post._table
        ym_where, ym_params = base_qs._merge_wheres(base_qs._wheres)
        conn = get_connection()
        ym_sql = f'SELECT DISTINCT SUBSTR("{tbl}"."created_at", 1, 7) AS ym FROM "{tbl}"'
        if ym_where:
            ym_sql += f" WHERE {ym_where}"
        ym_sql += " ORDER BY ym DESC"
        months = []
        for mr in conn.execute(ym_sql, ym_params).fetchall():
            ym = (mr[0] or "")[:7]
            if len(ym) == 7 and ym[:4].isdigit() and ym[5:7].isdigit() and 1 <= int(ym[5:7]) <= 12:
                months.append({
                    "value": f"{ym[:4]}{ym[5:7]}",
                    "label": f"{calendar.month_name[int(ym[5:7])]} {ym[:4]}",
                })

        if month_filter:
            base_qs = base_qs.filter(created_at__like=f"{month_filter[:4]}-{month_filter[4:]}%")

        # Single SQL GROUP BY query for status tab counts
        cnt_where, cnt_params = base_qs._merge_wheres(base_qs._wheres)
        cnt_sql = f'SELECT "{tbl}"."status", COUNT(*) FROM "{tbl}"'
        if cnt_where:
            cnt_sql += f" WHERE {cnt_where}"
        cnt_sql += f' GROUP BY "{tbl}"."status"'
        counts = {
            "": 0, "published": 0, "draft": 0, "pending": 0,
            "private": 0, "future": 0, "archived": 0, "trash": 0,
        }
        for sr in conn.execute(cnt_sql, cnt_params).fetchall():
            st_key, st_cnt = sr[0], int(sr[1] or 0)
            if st_key in counts:
                counts[st_key] = st_cnt
            if st_key != "trash":
                counts[""] += st_cnt

        rows_qs = base_qs.filter(status=status) if status else base_qs.exclude(status="trash")
        if search:
            pat = f"%{search}%"
            rows_qs = rows_qs.filter(Q(title__like=pat) | Q(body__like=pat))

        depths: dict[int, int] = {}
        if post_type == "page" and not (status or search or month_filter or author_filter):
            tree = get_page_tree()
            if not can(request.user, others_cap):
                tree = [(p, d) for p, d in tree if p.author_id == request.user.id]
            tree = [(p, d) for p, d in tree if p.status != "trash"]
            depths = {p.id: d for p, d in tree}
            total = len(tree)
            pages = max(1, (total + per_page - 1) // per_page)
            rows = [p for p, _d in tree[(paged - 1) * per_page: paged * per_page]]
        else:
            total = rows_qs.count()
            pages = max(1, (total + per_page - 1) // per_page)
            rows = (
                rows_qs.order_by("-created_at", "-id")
                .limit(per_page)
                .offset((paged - 1) * per_page)
                .all()
            )

        authors_list = QuerySet(User).order_by("name").all()
        authors = {u.id: u.name for u in authors_list}
        sticky_ids = set(get_sticky_post_ids())
        label = config_type["label"]
        type_param = None if post_type == "post" else post_type

        def link(**params):
            return url("edit", post_type=type_param, **params)

        def edit_link(p):
            pattern = config_type["edit_url"]
            return format_url(pattern, p) if pattern else url("post", post=p.id)

        from cms.taxonomy.service import list_terms
        categories = list_terms("category") if post_type == "post" else []
        entries = [{
            "post": p,
            "depth": depths.get(p.id, 0),
            "sticky": p.id in sticky_ids,
            "author": authors.get(p.author_id, "Unknown"),
            "edit_url": edit_link(p),
            "view_url": (format_url(config_type["view_url"], p) + ("" if p.status == "published" else "?preview=true")) if config_type["public"] else "",
            "date_label": "Scheduled" if p.status == "future" else ("Published" if p.status == "published" else "Last Modified"),
            "date": (p.published_at or p.updated_at or p.created_at or "")[:16],
        } for p in rows]
        status_links = [{"label": "All", "count": counts[""], "url": link(), "current": status == ""}]
        for key, lbl in (
            ("published", "Published"), ("draft", "Draft"), ("pending", "Pending"),
            ("private", "Private"), ("future", "Scheduled"), ("archived", "Archived"),
            ("trash", "Trash"),
        ):
            if counts[key] or key in ("published", "draft", "trash"):
                status_links.append({
                    "label": lbl, "count": counts[key],
                    "url": link(post_status=key), "current": status == key,
                })
        return page(
            request, "posts.html", type_key(post_type),
            list_title=label, post_type=post_type, entries=entries, search=search,
            total=total, status=status, status_links=status_links,
            categories=categories, cat_filter=cat_filter,
            months=months, month_filter=month_filter,
            authors_list=authors_list, author_filter=author_filter,
            paged=paged, pages=pages,
            prev_url=link(post_status=status, s=search, category=cat_filter, author=author_filter, m=month_filter, paged=paged - 1) if paged > 1 else "",
            next_url=link(post_status=status, s=search, category=cat_filter, author=author_filter, m=month_filter, paged=paged + 1) if paged < pages else "",
            new_url=type_urls(post_type)[1],
            new_label=f"Add {config_type['singular']}",
            can_publish=can(request.user, "publish_pages" if post_type == "page" else "publish_posts"),
            trash_count=counts["trash"],
        )

    def _list_action(request: Request, post_type: str) -> Response:
        back = url("edit", post_type=None if post_type == "post" else post_type)
        action = request.form.get("action", "")
        if action == "empty_trash":
            if not can(request.user, "delete_others_pages" if post_type == "page" else "delete_others_posts"):
                return flash_redirect(back, "Insufficient permission to empty trash.", "err")
            removed = svc_empty_trash(post_type=post_type)
            return flash_redirect(back, f"Permanently deleted {removed} trashed item(s).", "ok")
        if action == "quick_edit":
            try:
                pid = int(request.form.get("id", "0"))
                item = QuerySet(Post).get(id=pid)
                if not can(request.user, "edit_post", item):
                    return flash_redirect(back, "Forbidden.", "err")
                title = request.form.get("title", "").strip()
                slug = request.form.get("slug", "").strip() or None
                new_status = request.form.get("status", "").strip() or None
                if new_status and new_status != item.status and not can(request.user, "publish_post", item):
                    new_status = None
                if title:
                    item.title = title
                if slug:
                    item.slug = unique_slug(slug, table="posts", exclude_id=item.id)
                if new_status in ("published", "draft", "pending", "private", "archived"):
                    item.status = new_status
                    if new_status == "published" and not item.published_at:
                        item.published_at = _now()
                item.revision = (item.revision or 1) + 1
                item.save()
                PostRevision.snapshot(item, changed_by=request.user.id, note="Quick edit")
                if post_type == "post":
                    set_post_sticky(item.id, request.form.get("sticky") == "1")
                    from cms.taxonomy.service import recount_taxonomy
                    recount_taxonomy("category"); recount_taxonomy("post_tag")
                return flash_redirect(back, "Item updated.", "ok")
            except (ValueError, Post.DoesNotExist) as exc:
                return flash_redirect(back, f"Could not update: {exc}", "err")
        if action in ("trash", "restore", "delete"):
            try:
                pid = int(request.form.get("id", "0"))
                item = QuerySet(Post).get(id=pid)
                if not can(request.user, "delete_post", item):
                    return flash_redirect(back, "You do not have permission to modify that item.", "err")
                if action == "trash":
                    svc_trash_post(pid, changed_by=request.user.id)
                    return flash_redirect(back, "Moved to Trash.", "ok")
                if action == "restore":
                    svc_restore_post(pid, changed_by=request.user.id)
                    return flash_redirect(url("edit", post_type=None if post_type == "post" else post_type, post_status="trash"), "Item restored.", "ok")
                svc_delete_post(pid)
                return flash_redirect(back, "Item permanently deleted.", "ok")
            except (ValueError, Post.DoesNotExist, NotFoundError):
                return flash_redirect(back, "Item not found.", "err")
        if action == "bulk":
            bulk = request.form.get("bulk_action", "")
            raw_ids = request.form.get("item_ids", "")
            ids = [int(x.strip()) for x in raw_ids.split(",") if x.strip().isdigit()]
            if not ids or not bulk:
                return flash_redirect(back, "Select items and a bulk action.", "err")
            done = 0
            for pid in ids:
                try:
                    item = QuerySet(Post).get(id=pid)
                except Post.DoesNotExist:
                    continue
                if bulk == "trash" and can(request.user, "delete_post", item):
                    svc_trash_post(pid, changed_by=request.user.id); done += 1
                elif bulk == "restore" and can(request.user, "delete_post", item):
                    svc_restore_post(pid, changed_by=request.user.id); done += 1
                elif bulk == "delete" and can(request.user, "delete_post", item):
                    svc_delete_post(pid); done += 1
                elif bulk in ("published", "draft", "pending", "private") and can(request.user, "publish_post", item):
                    item.status = bulk
                    if bulk == "published" and not item.published_at:
                        item.published_at = _now()
                    item.revision = (item.revision or 1) + 1
                    item.save()
                    PostRevision.snapshot(item, changed_by=request.user.id, note=f"Bulk -> {bulk}")
                    done += 1
            if done and post_type == "post" and bulk in ("published", "draft", "pending", "private"):
                from cms.taxonomy.service import recount_taxonomy
                recount_taxonomy("category"); recount_taxonomy("post_tag")
            return flash_redirect(back, f"Updated {done} item(s).", "ok" if done else "err")
        return Response.redirect(back)

    # ── Generic editor for pages and custom post types (posts use the theme editor) ──

    def _editor(request: Request, post_type: str, item, form, error, sub: str) -> Response:
        from database.meta import get_meta
        config_type = get_post_types()[post_type]
        media_items = QuerySet(Post).filter(content_type="attachment").order_by("-created_at").all()
        page_parents = (
            [(p, d) for p, d in get_page_tree() if not item or p.id != item.id]
            if post_type == "page" else []
        )
        custom_fields = get_meta("post", item.id) if item else {}
        revs = get_revisions(item.id) if item else []
        others_cap = "edit_others_pages" if post_type == "page" else "edit_others_posts"
        can_edit_others = can(request.user, others_cap)
        authors_list = QuerySet(User).order_by("name").all() if can_edit_others else []
        autosave_html = ""
        notes_html = ""
        block_canvas_html = ""
        if getattr(request.user, "rich_editing", 1):
            from cms.content.editor_ui import render_block_canvas
            block_canvas_html = render_block_canvas()
        if item and item.id:
            from blocks.csrf import csrf_token_for
            from cms.content.editor_ui import render_autosave_ui, render_notes_panel
            from cms.content.service import get_latest_autosave
            _csrf = csrf_token_for(request)
            autosave_html = render_autosave_ui(item, get_latest_autosave(item.id, request.user.id), _csrf)
            _names = {u.id: (u.display_name or u.name) for u in QuerySet(User).all()}
            notes_html = render_notes_panel(item.id, _csrf, author_names=_names)
        return page(
            request, "post_edit.html", type_key(post_type), sub, item=item, form=form,
            error=error, can_publish=can(request.user, "publish_pages" if post_type == "page" else "publish_posts"),
            can_edit_others=can_edit_others, authors_list=authors_list,
            autosave_html=autosave_html, notes_html=notes_html,
            block_canvas_html=block_canvas_html,
            post_type=post_type, type_singular=config_type["singular"],
            media_items=media_items,
            featured_id=get_featured_image_id(item.id) if item else None,
            page_parents=page_parents,
            page_template=get_page_template(item.id) if (item and post_type == "page") else "",
            custom_fields={k: v for k, v in custom_fields.items() if not k.startswith("_")},
            revisions=revs,
            view_url=(format_url(config_type["view_url"], item) + ("" if item.status == "published" else "?preview=true")) if item and config_type["public"] else "",
        )

    @router.any(url("post-new"))
    @require_capability("write_post")
    def post_new(request: Request) -> Response:
        post_type = request.query_string.get("post_type", "post")
        config_type = get_post_type(post_type)
        if config_type is None:
            return Response.not_found()
        if config_type["new_url"]:
            return Response.redirect(config_type["new_url"])
        if request.method == "GET":
            return _editor(request, post_type, None, {}, None, "new")
        form = request.form
        title = form.get("title", "").strip()
        if not title:
            return _editor(request, post_type, None, form, "A title is required.", "new")
        can_pub = can(request.user, "publish_pages" if post_type == "page" else "publish_posts")
        action = form.get("action", "draft")
        selected_status = form.get("status", "")
        if action == "publish" and can_pub:
            final_status = "published"
        elif selected_status in ("pending", "draft"):
            final_status = selected_status
        elif selected_status in ("published", "private", "future") and can_pub:
            final_status = selected_status
        else:
            final_status = "draft"
        chosen_author_id = request.user.id
        others_cap = "edit_others_pages" if post_type == "page" else "edit_others_posts"
        raw_aid = form.get("author_id", "").strip()
        if can(request.user, others_cap) and raw_aid.isdigit():
            if QuerySet(User).filter(id=int(raw_aid)).exists():
                chosen_author_id = int(raw_aid)
        try:
            if post_type == "page":
                created = create_page(
                    title, sanitize_for_user(form.get("body", "").strip(), request.user), chosen_author_id,
                    slug=form.get("slug", "").strip() or None,
                    status=final_status,
                    meta_title=form.get("meta_title", "").strip(),
                    meta_desc=form.get("meta_desc", "").strip(),
                    post_password=form.get("post_password", ""),
                    post_parent=int(form.get("post_parent", "0") or 0),
                    menu_order=int(form.get("menu_order", "0") or 0),
                    scheduled_at=form.get("scheduled_at", "").strip() or None,
                )
                set_page_template(created.id, form.get("page_template", ""))
            else:
                created = QuerySet(Post).create(
                    title=title, body=sanitize_for_user(form.get("body", "").strip(), request.user),
                    excerpt=sanitize_for_user(form.get("excerpt", "").strip(), request.user),
                    slug=unique_slug(form.get("slug", "").strip() or title, table="posts"),
                    content_type=post_type, author_id=chosen_author_id,
                    status=final_status,
                    meta_title=form.get("meta_title", "").strip(),
                    meta_desc=form.get("meta_desc", "").strip(),
                    post_password=form.get("post_password", ""),
                    published_at=(form.get("scheduled_at", "").replace("T", " ")[:19] if final_status == "future" and form.get("scheduled_at") else (_now() if final_status == "published" else None)),
                    revision=1,
                )
                PostRevision.snapshot(created, changed_by=request.user.id, note=f"{config_type['singular']} created")
            raw_fi = form.get("featured_image_id", "").strip()
            set_featured_image(created.id, int(raw_fi) if raw_fi.isdigit() else None)
            if "comment_status_present" in form:
                created.comment_status = "open" if form.get("comment_status") == "open" else "closed"
                created.save()
            return flash_redirect(
                url("post", post=created.id), f"{config_type['singular']} saved.", "ok")
        except (ValidationError, ValueError) as exc:
            return _editor(request, post_type, None, form, str(exc), "new")

    @router.any(url("post"))
    @require_capability("write_post")
    def post_edit(request: Request) -> Response:
        from database.meta import delete_meta, update_meta
        types = get_post_types()
        try:
            item = QuerySet(Post).get(id=int(request.query_string.get("post", "0")))
        except (ValueError, Post.DoesNotExist):
            return Response.not_found()
        post_type = item.content_type
        if post_type not in types:
            return Response.not_found()
        if not can(request.user, "edit_post", item):
            return Response.html("<h1>403 – Forbidden</h1><p>You cannot edit this item.</p>", status=403)
        if types[post_type]["edit_url"]:
            return Response.redirect(format_url(types[post_type]["edit_url"], item))
        if request.method == "GET":
            return _editor(request, post_type, item, {}, None, "all")
        form = request.form
        action = form.get("action", "save")
        if action == "add_meta":
            mk = form.get("meta_key", "").strip()
            if mk and not mk.startswith("_"):
                update_meta("post", item.id, mk, form.get("meta_value", ""))
            return flash_redirect(url("post", post=item.id), "Custom field saved.", "ok")
        if action == "delete_meta":
            mk = form.get("meta_key", "")
            if mk and not mk.startswith("_"):
                delete_meta("post", item.id, mk)
            return flash_redirect(url("post", post=item.id), "Custom field deleted.", "ok")
        title = form.get("title", "").strip()
        if not title:
            return _editor(request, post_type, item, form, "A title is required.", "all")
        can_pub = can(request.user, "publish_post", item)
        new_status = None
        selected_status = form.get("status", "")
        if action == "publish" and can_pub:
            new_status = "published"
        elif action in ("unpublish", "draft") and can_pub:
            new_status = "draft"
        elif selected_status in ("pending", "draft"):
            new_status = selected_status
        elif selected_status in ("published", "private", "future", "archived") and can_pub:
            new_status = selected_status
        explicit_slug = form.get("slug", "").strip() or None
        try:
            if post_type == "page":
                update_page(
                    item.id, changed_by=request.user.id,
                    title=title, body=sanitize_for_user(form.get("body", "").strip(), request.user),
                    excerpt=sanitize_for_user(form.get("excerpt", "").strip(), request.user),
                    slug=explicit_slug, status=new_status,
                    meta_title=form.get("meta_title", "").strip(),
                    meta_desc=form.get("meta_desc", "").strip(),
                    post_password=form.get("post_password", ""),
                    post_parent=int(form.get("post_parent", "0") or 0),
                    menu_order=int(form.get("menu_order", "0") or 0),
                    scheduled_at=form.get("scheduled_at", "").strip() or None,
                )
                set_page_template(item.id, form.get("page_template", ""))
            else:
                item.title = title
                item.body = sanitize_for_user(form.get("body", "").strip(), request.user)
                item.excerpt = sanitize_for_user(form.get("excerpt", "").strip(), request.user)
                item.meta_title = form.get("meta_title", "").strip()
                item.meta_desc = form.get("meta_desc", "").strip()
                item.post_password = form.get("post_password", "")
                if explicit_slug:
                    item.slug = unique_slug(explicit_slug, table="posts", exclude_id=item.id)
                if new_status is not None:
                    item.status = new_status
                    if new_status == "published" and not item.published_at:
                        item.published_at = _now()
                if (new_status == "future" or item.status == "future") and form.get("scheduled_at"):
                    item.published_at = form.get("scheduled_at", "").replace("T", " ")[:19]
                item.revision = (item.revision or 1) + 1
                item.save()
                PostRevision.snapshot(item, changed_by=request.user.id, note=f"{types[post_type]['singular']} updated")
            raw_fi = form.get("featured_image_id", "").strip()
            set_featured_image(item.id, int(raw_fi) if raw_fi.isdigit() else None)
            if "comment_status_present" in form:
                fresh = QuerySet(Post).get(id=item.id)
                fresh.comment_status = "open" if form.get("comment_status") == "open" else "closed"
                fresh.save()
            others_cap = "edit_others_pages" if post_type == "page" else "edit_others_posts"
            raw_aid = form.get("author_id", "").strip()
            if can(request.user, others_cap) and raw_aid.isdigit():
                new_aid = int(raw_aid)
                if QuerySet(User).filter(id=new_aid).exists():
                    fresh = QuerySet(Post).get(id=item.id)
                    if fresh.author_id != new_aid:
                        fresh.author_id = new_aid
                        fresh.save()
            return flash_redirect(url("post", post=item.id), f"{types[post_type]['singular']} updated.", "ok")
        except (ValidationError, ValueError) as exc:
            return _editor(request, post_type, item, form, str(exc), "all")

    # ── Media library ────────────────────────────────────────────────────────

    @router.any(url("upload"))
    @require_capability("upload_files")
    def media_library(request: Request) -> Response:
        from cms.media.service import (
            MediaError, MediaNotFoundError, delete_media as svc_delete_media,
            get_media, get_media_dict, list_media, pillow_available,
            transform_image, update_media,
        )
        if request.method == "POST":
            action = request.form.get("action", "")
            if action == "delete":
                raw_id = request.form.get("id", "")
                if raw_id.isdigit() and svc_delete_media(int(raw_id)):
                    return flash_redirect(url("upload"), "Media file deleted.", "ok")
                return flash_redirect(url("upload"), "Media file not found.", "err")
            if action == "bulk_delete":
                raw_ids = request.form.get("media_ids", "")
                ids = [int(x.strip()) for x in raw_ids.split(",") if x.strip().isdigit()]
                removed = sum(1 for mid in ids if svc_delete_media(mid))
                return flash_redirect(url("upload"), f"Deleted {removed} media file(s).", "ok" if removed else "err")
            if action == "save_meta":
                try:
                    mid = int(request.form.get("id", "0"))
                    update_media(
                        mid,
                        title=request.form.get("title", ""),
                        alt_text=request.form.get("alt_text", ""),
                        caption=request.form.get("caption", ""),
                        description=request.form.get("description", ""),
                    )
                    return flash_redirect(url("upload", item=mid), "Media details saved.", "ok")
                except (ValueError, MediaError) as exc:
                    return flash_redirect(url("upload"), str(exc), "err")
            if action == "transform":
                try:
                    mid = int(request.form.get("id", "0"))
                    op = request.form.get("op", "")
                    transform_image(mid, op)
                    return flash_redirect(url("upload", item=mid), f"Image updated ({op}).", "ok")
                except (ValueError, MediaError) as exc:
                    return flash_redirect(url("upload", item=request.form.get("id", "")), str(exc), "err")
            return Response.redirect(url("upload"))

        item_id = request.query_string.get("item", "").strip()
        if item_id.isdigit():
            try:
                att = get_media(int(item_id))
            except MediaNotFoundError:
                return Response.not_found()
            return page(
                request, "media_edit.html", "media",
                media_item=att, info=get_media_dict(att),
                has_pillow=pillow_available(),
            )

        search = request.query_string.get("s", "").strip()
        mime_filter = request.query_string.get("type", "").strip().lower()
        mode = request.query_string.get("mode", "grid").strip().lower()
        if mode not in ("grid", "list"):
            mode = "grid"
        try:
            paged = max(1, int(request.query_string.get("paged", "1")))
        except ValueError:
            paged = 1
        items, total = list_media(search=search, mime_prefix=mime_filter, page=paged, per_page=24)
        pages = max(1, (total + 23) // 24)
        return page(
            request, "upload.html", "media",
            media=items, media_infos={m.id: get_media_dict(m) for m in items},
            search=search, mime_filter=mime_filter, mode=mode,
            total=total, paged=paged, pages=pages,
            prev_url=url("upload", s=search, type=mime_filter, mode=mode, paged=paged - 1) if paged > 1 else "",
            next_url=url("upload", s=search, type=mime_filter, mode=mode, paged=paged + 1) if paged < pages else "",
            upload_url=UPLOAD_URL,
        )

    @router.get(f"{ADMIN}/media-picker.json")
    @require_capability("upload_files")
    def media_picker_json(request: Request) -> Response:
        from cms.media.service import get_media_dict, list_media
        search = request.query_string.get("s", "").strip()
        mime = request.query_string.get("type", "").strip()
        items, total = list_media(search=search, mime_prefix=mime, per_page=40)
        return Response.json({"data": [get_media_dict(m) for m in items], "total": total})

    @router.any(url("media-new"))
    @require_capability("upload_files")
    def media_new(request: Request) -> Response:
        from cms.media.service import ALLOWED_UPLOADS as MEDIA_ALLOWED, MediaError, save_media_upload
        if request.method == "GET":
            return page(request, "media_new.html", "media", "new", error=None,
                        max_mb=config.MAX_UPLOAD_MB,
                        allowed=", ".join(sorted(MEDIA_ALLOWED)))
        try:
            upload = request.files.get("file")
            if not upload or not upload[0]:
                raise MediaError("Choose a file to upload.")
            filename, _declared, data = upload
            save_media_upload(filename, data, author_id=request.user.id)
            return flash_redirect(url("upload"), "File uploaded.", "ok")
        except (MediaError, ValueError) as exc:
            return page(request, "media_new.html", "media", "new", error=str(exc),
                        max_mb=config.MAX_UPLOAD_MB,
                        allowed=", ".join(sorted(MEDIA_ALLOWED)))

    @router.get(f"{UPLOAD_URL}/<path:relpath>")
    def serve_upload(request: Request, relpath: str) -> Response:
        from cms.media.service import ALLOWED_UPLOADS as MEDIA_ALLOWED, _safe_resolve_rel
        target = _safe_resolve_rel(relpath)
        if not target or not target.is_file():
            return Response.not_found()
        mime = MEDIA_ALLOWED.get(target.suffix.lstrip(".").lower())
        if not mime:
            return Response.not_found()
        data = target.read_bytes()
        response = Response.bytes(data, content_type=mime, status=200)
        response.set_header("X-Content-Type-Options", "nosniff")
        response.set_header("Cache-Control", "public, max-age=3600")
        return response

    # ── Comments ─────────────────────────────────────────────────────────────

    @router.any(url("edit-comments"))
    @require_capability("moderate_comments")
    def comments_list(request: Request) -> Response:
        from cms.comments.service import (
            CommentError, create_comment, delete_comment, empty_comment_bucket,
            list_comments, restore_comment, set_comment_status, update_comment,
        )
        back = url("edit-comments")
        if request.method == "POST":
            action = request.form.get("action", "")
            if action in ("empty_spam", "empty_trash"):
                bucket = "spam" if action == "empty_spam" else "trash"
                n = empty_comment_bucket(bucket)
                return flash_redirect(url("edit-comments", comment_status=bucket), f"Deleted {n} {bucket} comment(s).", "ok")
            if action == "bulk":
                bulk = request.form.get("bulk_action", "")
                ids = [int(x.strip()) for x in request.form.get("comment_ids", "").split(",") if x.strip().isdigit()]
                done = 0
                for cid in ids:
                    try:
                        if bulk in ("1", "0", "spam", "trash"):
                            set_comment_status(cid, bulk); done += 1
                        elif bulk == "restore":
                            restore_comment(cid); done += 1
                        elif bulk == "delete":
                            delete_comment(cid, force=True); done += 1
                    except CommentError:
                        continue
                return flash_redirect(back, f"Updated {done} comment(s).", "ok" if done else "err")
            if action == "reply":
                try:
                    pid = int(request.form.get("post_id", "0"))
                    parent_id = int(request.form.get("parent_id", "0"))
                    create_comment(
                        pid, request.form.get("reply_content", ""),
                        parent_id=parent_id, user=request.user,
                        status_override="1", skip_rate_limit=True,
                    )
                    return flash_redirect(back, "Reply posted.", "ok")
                except (ValueError, CommentError) as exc:
                    return flash_redirect(back, str(exc), "err")
            if action == "edit":
                try:
                    cid = int(request.form.get("id", "0"))
                    update_comment(
                        cid,
                        content=request.form.get("content", ""),
                        author=request.form.get("author"),
                        email=request.form.get("email"),
                    )
                    return flash_redirect(back, "Comment updated.", "ok")
                except (ValueError, CommentError) as exc:
                    return flash_redirect(back, str(exc), "err")
            if action in ("approve", "unapprove", "spam", "trash", "restore", "delete"):
                try:
                    cid = int(request.form.get("id", "0"))
                    if action == "approve":
                        set_comment_status(cid, "1")
                    elif action == "unapprove":
                        set_comment_status(cid, "0")
                    elif action == "spam":
                        set_comment_status(cid, "spam")
                    elif action == "trash":
                        set_comment_status(cid, "trash")
                    elif action == "restore":
                        restore_comment(cid)
                    elif action == "delete":
                        delete_comment(cid, force=True)
                    return flash_redirect(back, "Comment updated.", "ok")
                except (ValueError, CommentError) as exc:
                    return flash_redirect(back, str(exc), "err")
            return Response.redirect(back)

        status = request.query_string.get("comment_status", "").strip()
        if status not in ("0", "1", "spam", "trash", "mine"):
            status = ""
        search = request.query_string.get("s", "").strip()
        try:
            paged = max(1, int(request.query_string.get("paged", "1")))
        except ValueError:
            paged = 1
        rows, total, counts = list_comments(
            status=("" if status == "mine" else status),
            search=search,
            user_id=(request.user.id if status == "mine" else None),
            page=paged,
            per_page=PER_PAGE,
        )
        titles = {p.id: p.title for p in QuerySet(Post).all()}
        pages = max(1, (total + PER_PAGE - 1) // PER_PAGE)
        tabs = [
            {"label": "All", "count": counts[""], "url": url("edit-comments"), "current": status == ""},
            {"label": "Pending", "count": counts["0"], "url": url("edit-comments", comment_status="0"), "current": status == "0"},
            {"label": "Approved", "count": counts["1"], "url": url("edit-comments", comment_status="1"), "current": status == "1"},
            {"label": "Spam", "count": counts["spam"], "url": url("edit-comments", comment_status="spam"), "current": status == "spam"},
            {"label": "Trash", "count": counts["trash"], "url": url("edit-comments", comment_status="trash"), "current": status == "trash"},
        ]
        return page(
            request, "comments.html", "comments",
            comments=rows, titles=titles, tabs=tabs, status=status, search=search,
            total=total, paged=paged, pages=pages,
            counts=counts,
            prev_url=url("edit-comments", comment_status=status, s=search, paged=paged - 1) if paged > 1 else "",
            next_url=url("edit-comments", comment_status=status, s=search, paged=paged + 1) if paged < pages else "",
            shortcuts_enabled=bool(getattr(request.user, "comment_shortcuts", 0)),
        )

    # ── Taxonomies ───────────────────────────────────────────────────────────

    from modules.admin.taxonomy import register_taxonomy_routes
    register_taxonomy_routes(router, page, flash_redirect)

    # ── Appearance ───────────────────────────────────────────────────────────

    from modules.admin.appearance import register_appearance_routes
    register_appearance_routes(router, page, flash_redirect, loader)

    if plugin_loader is not None:
        from modules.admin.plugins import register_plugin_routes
        register_plugin_routes(router, page, flash_redirect, plugin_loader)

    # ── Users ────────────────────────────────────────────────────────────────

    @router.any(url("users"))
    @require_capability("list_users")
    def users_list(request: Request) -> Response:
        if request.method == "POST":
            return _users_bulk_action(request)
        role = request.query_string.get("role", "").strip().lower()
        search = request.query_string.get("s", "").strip()
        sort = request.query_string.get("orderby", "created_at").strip()
        try:
            paged = max(1, int(request.query_string.get("paged", "1")))
        except ValueError:
            paged = 1
        users, total, counts, post_counts = svc_list_users(
            role=role, search=search, sort=sort, page=paged, per_page=PER_PAGE,
        )
        pages = max(1, (total + PER_PAGE - 1) // PER_PAGE)
        links = [{"label": "All", "count": counts[""], "url": url("users"), "current": not role}]
        for name in ROLE_HIERARCHY:
            if counts.get(name, 0) or name in ("admin", "editor", "author", "contributor", "subscriber", "member"):
                links.append({
                    "label": name.title(), "count": counts.get(name, 0),
                    "url": url("users", role=name), "current": role == name,
                })
        return page(
            request, "users.html", "users", "all",
            users=users, role_links=links, role_options=ROLE_HIERARCHY,
            search=search, role=role, sort=sort, total=total, paged=paged, pages=pages,
            post_counts=post_counts,
            prev_url=url("users", role=role, s=search, orderby=sort, paged=paged - 1) if paged > 1 else "",
            next_url=url("users", role=role, s=search, orderby=sort, paged=paged + 1) if paged < pages else "",
            can_create=can(request.user, "create_users"),
            can_delete=can(request.user, "delete_users"),
            can_promote=can(request.user, "promote_users"),
        )

    def _users_bulk_action(request: Request) -> Response:
        action = request.form.get("bulk_action", "")
        raw_ids = request.form.get("user_ids", "")
        ids = []
        for part in raw_ids.split(","):
            part = part.strip()
            if part.isdigit():
                ids.append(int(part))
        if not ids:
            return flash_redirect(url("users"), "Select at least one user.", "err")
        done, skipped = 0, 0
        if action == "activate" and can(request.user, "edit_users"):
            for uid in ids:
                try:
                    u = QuerySet(User).get(id=uid)
                    u.active = 1
                    u.save()
                    done += 1
                except User.DoesNotExist:
                    skipped += 1
        elif action == "deactivate" and can(request.user, "edit_users"):
            for uid in ids:
                if uid == request.user.id:
                    skipped += 1
                    continue
                try:
                    u = QuerySet(User).get(id=uid)
                    if u.role == "admin" and u.active and QuerySet(User).filter(role="admin", active=1).count() <= 1:
                        skipped += 1
                        continue
                    u.active = 0
                    u.save()
                    sessions.delete_for_user(uid)
                    done += 1
                except User.DoesNotExist:
                    skipped += 1
        elif action.startswith("role:") and can(request.user, "promote_users"):
            target_role = action.split(":", 1)[1]
            for uid in ids:
                if uid == request.user.id and target_role != "admin":
                    skipped += 1
                    continue
                try:
                    update_role(uid, target_role, changed_by=request.user)
                    done += 1
                except AuthError:
                    skipped += 1
        else:
            return flash_redirect(url("users"), "Unsupported or unauthorized bulk action.", "err")
        note = f"Updated {done} user(s)." + (f" Skipped {skipped}." if skipped else "")
        return flash_redirect(url("users"), note, "ok" if done else "err")

    @router.any(url("user-new"))
    @require_capability("create_users")
    def user_new(request: Request) -> Response:
        if request.method == "GET":
            return page(request, "user_new.html", "users", "new",
                        form={}, error=None, role_options=ROLE_HIERARCHY)
        form = request.form
        try:
            created = auth_register(
                form.get("name", ""),
                form.get("email", ""),
                form.get("password", ""),
                role=form.get("role", "member"),
                username=form.get("username", ""),
                bio=form.get("bio", ""),
                allow_weak_password=form.get("allow_weak_password") == "1",
            )
            return flash_redirect(f"{ADMIN}/users/{created.id}/edit", f"User '{created.name}' created.", "ok")
        except RegistrationError as exc:
            return page(request, "user_new.html", "users", "new",
                        form=form, error=str(exc), role_options=ROLE_HIERARCHY)

    @router.any(f"{ADMIN}/users/<uid>/delete")
    @require_capability("delete_users")
    def user_delete(request: Request, uid: str) -> Response:
        try:
            target = QuerySet(User).get(id=int(uid))
        except (ValueError, User.DoesNotExist):
            return Response.not_found()
        if target.id == request.user.id:
            return flash_redirect(url("users"), "You cannot delete your own account.", "err")
        content_count = QuerySet(Post).filter(author_id=target.id).count()
        others = [u for u in QuerySet(User).order_by("name").all() if u.id != target.id]
        if request.method == "GET":
            return page(request, "user_delete.html", "users", "all",
                        target=target, content_count=content_count, others=others, error=None)
        mode = request.form.get("content_mode", "reassign")
        reassign_to = None
        if mode == "reassign" and content_count:
            raw_to = request.form.get("reassign_to", "")
            reassign_to = int(raw_to) if raw_to.isdigit() else None
        try:
            affected = svc_delete_user(target.id, deleted_by=request.user, reassign_to=reassign_to)
            return flash_redirect(url("users"), f"User deleted ({affected} content item(s) updated).", "ok")
        except AuthError as exc:
            return page(request, "user_delete.html", "users", "all",
                        target=target, content_count=content_count, others=others, error=str(exc))

    # ── Self-service profile (all logged-in roles) ───────────────────────────

    @router.any(url("profile"))
    @require_capability("read")
    def profile_page(request: Request) -> Response:
        from cms.users.avatar import get_avatar_url
        from database.meta import delete_meta, get_meta, update_meta
        from modules.admin.customizer import clean_url
        from modules.auth.app_passwords import (
            create_application_password,
            list_application_passwords,
            revoke_all_application_passwords,
            revoke_application_password,
        )
        from modules.auth.passwords import verify_password
        from modules.auth.service import cancel_email_change, get_pending_email_change, request_email_change
        from modules.auth.two_factor import (
            cancel_2fa_setup,
            confirm_2fa_setup,
            count_backup_codes,
            disable_2fa,
            get_pending_2fa_setup,
            is_2fa_enabled,
            reset_backup_codes,
            start_2fa_setup,
            verify_user_2fa,
        )
        user = request.user
        error = None
        new_app_pw = None
        new_2fa_backup_codes = None
        issuer = Setting.get_value("site_name", "PyServer") or "PyServer"
        colors = ("fresh", "light", "blue", "coffee", "ectoplasm", "midnight", "ocean", "sunrise")

        def _verified_2fa_factor() -> bool:
            cur_pw = request.form.get("current_password", "")
            code = request.form.get("totp_code", "").strip()
            if cur_pw and verify_password(cur_pw, user.password):
                return True
            if code and verify_user_2fa(user.id, code):
                return True
            return False

        if request.method == "POST":
            action = request.form.get("action", "")
            if action == "logout_others":
                cur_tok = sessions.extract_token(request)
                removed = sessions.delete_for_user(user.id, exclude_token=cur_tok)
                return flash_redirect(url("profile"), f"Signed out of {removed} other session(s).", "ok")
            if action == "start_2fa":
                start_2fa_setup(user.id, user.email, issuer=issuer)
            elif action == "cancel_2fa":
                cancel_2fa_setup(user.id)
                return flash_redirect(url("profile"), "Two-factor setup cancelled.", "ok")
            elif action == "confirm_2fa":
                confirmed = confirm_2fa_setup(user.id, request.form.get("totp_code", ""))
                if confirmed is None:
                    error = "Invalid 6-digit verification code. Check your authenticator app and try again."
                else:
                    new_2fa_backup_codes = confirmed["backup_codes"]
            elif action == "regenerate_backup_codes":
                if not is_2fa_enabled(user.id):
                    error = "Two-factor authentication is not enabled."
                elif not _verified_2fa_factor():
                    error = "Enter your current password or a valid 2FA code to regenerate backup codes."
                else:
                    new_2fa_backup_codes = reset_backup_codes(user.id)
            elif action == "disable_2fa":
                if not is_2fa_enabled(user.id):
                    return flash_redirect(url("profile"), "Two-factor authentication is already disabled.", "ok")
                if not _verified_2fa_factor():
                    error = "Enter your current password or a valid 2FA code to disable two-factor authentication."
                else:
                    disable_2fa(user.id)
                    return flash_redirect(url("profile"), "Two-factor authentication disabled.", "ok")
            elif action == "cancel_email_change":
                cancel_email_change(user.id)
                return flash_redirect(url("profile"), "Pending email change cancelled.", "ok")
            elif action == "add_meta":
                mk = request.form.get("meta_key", "").strip()
                if mk and not mk.startswith("_"):
                    update_meta("user", user.id, mk, request.form.get("meta_value", ""))
                    return flash_redirect(url("profile"), "Custom field saved.", "ok")
                return flash_redirect(url("profile"), "Meta key must be non-empty and cannot start with '_'.", "err")
            elif action == "delete_meta":
                mk = request.form.get("meta_key", "")
                if mk and not mk.startswith("_"):
                    delete_meta("user", user.id, mk)
                return flash_redirect(url("profile"), "Custom field deleted.", "ok")
            elif action == "create_app_password":
                ap_name = request.form.get("app_password_name", "").strip()
                try:
                    raw_pw, info = create_application_password(user.id, ap_name)
                    new_app_pw = {"name": info["name"], "password": raw_pw}
                except ValueError as exc:
                    error = str(exc)
            elif action == "revoke_app_password":
                revoke_application_password(user.id, request.form.get("app_password_uuid", ""))
                return flash_redirect(url("profile"), "Application password revoked.", "ok")
            elif action == "revoke_all_app_passwords":
                count = revoke_all_application_passwords(user.id)
                return flash_redirect(url("profile"), f"Revoked {count} application password(s).", "ok")
            else:
                email = request.form.get("email", "").strip().lower()
                if not email or "@" not in email:
                    error = "Enter a valid email address."
                elif email != user.email:
                    dup = QuerySet(User).filter(email=email).first()
                    if dup and dup.id != user.id:
                        error = "That email address is already in use."
                raw_url = request.form.get("user_url", "").strip()
                safe_url = clean_url(raw_url)
                if not error and safe_url is None:
                    error = "Website URL must start with /, http://, or https://."
                chosen_color = request.form.get("admin_color_scheme", user.admin_color_scheme or "fresh")
                if not error and chosen_color not in colors:
                    error = "Choose a valid admin color scheme."
                if not error:
                    user.first_name = request.form.get("first_name", "").strip()
                    user.last_name = request.form.get("last_name", "").strip()
                    user.nickname = request.form.get("nickname", "").strip() or user.name
                    user.display_name = request.form.get("display_name", "").strip() or user.nickname
                    user.name = user.display_name
                    user.user_url = safe_url or ""
                    user.bio = request.form.get("bio", "").strip()
                    user.admin_color_scheme = chosen_color
                    if "rich_editing_present" in request.form:
                        user.rich_editing = int(request.form.get("disable_visual_editor") != "1")
                    user.show_admin_bar_front = int(request.form.get("show_admin_bar_front") == "1")
                    user.save()
                    if "user_locale" in request.form:
                        from blocks.i18n import get_available_locales
                        chosen_loc = request.form.get("user_locale", "").strip()
                        valid_locs = {code for code, _lbl in get_available_locales()}
                        if not chosen_loc:
                            delete_meta("user", user.id, "locale")
                        elif chosen_loc in valid_locs:
                            update_meta("user", user.id, "locale", chosen_loc)
                    if email != user.email:
                        host = request.header("Host", f"{config.HOST}:{config.PORT}")
                        proto = request.header("X-Forwarded-Proto", "http").split(",")[0].strip() or "http"
                        try:
                            request_email_change(user, email, base_url=f"{proto}://{host}")
                            return flash_redirect(
                                url("profile"),
                                f"Profile saved. Check {email} to confirm your new email address.",
                                "ok",
                            )
                        except AuthError as exc:
                            return flash_redirect(url("profile"), str(exc), "err")
                    return flash_redirect(url("profile"), "Profile updated.", "ok")
        section = "users" if can(user, "list_users") else "profile"
        pending = get_pending_email_change(user.id)
        raw_meta = get_meta("user", user.id)
        return page(
            request, "profile.html", section, "profile",
            profile_user=user, error=error,
            avatar_url=get_avatar_url(user, size=72),
            pending_email=pending["new_email"] if pending else "",
            session_count=sessions.count_for_user(user.id),
            admin_color_options=[
                ("fresh", "Default"), ("light", "Light"), ("blue", "Blue"),
                ("coffee", "Coffee"), ("ectoplasm", "Ectoplasm"),
                ("midnight", "Midnight"), ("ocean", "Ocean"), ("sunrise", "Sunrise"),
            ],
            user_meta={k: v for k, v in raw_meta.items() if not k.startswith("_")},
            app_passwords=list_application_passwords(user.id),
            new_app_pw=new_app_pw,
            twofa_enabled=is_2fa_enabled(user.id),
            twofa_pending=(None if is_2fa_enabled(user.id) else get_pending_2fa_setup(user.id, user.email, issuer=issuer)),
            twofa_backup_count=(count_backup_codes(user.id) if is_2fa_enabled(user.id) else 0),
            new_2fa_backup_codes=new_2fa_backup_codes,
            user_locale=(get_meta("user", user.id, "locale") or ""),
            available_locales=__import__("blocks.i18n", fromlist=["get_available_locales"]).get_available_locales(),
        )

    # ── Tools and settings ───────────────────────────────────────────────────

    @router.get(url("tools"))
    @require_capability("manage_options")
    def tools_page(request: Request) -> Response:
        return page(request, "tools.html", "tools", "all", upload_dir=str(config.UPLOAD_DIR))

    from modules.admin.tools import register_tools_routes
    register_tools_routes(router, page, flash_redirect, loader, plugin_loader=plugin_loader)

    from modules.admin.settings import register_settings_routes
    register_settings_routes(router, page, flash_redirect)

    from modules.admin.connectors import register_connectors_routes
    register_connectors_routes(router, page, flash_redirect)

    from modules.admin.network_links import register_network_links_routes
    register_network_links_routes(router, page, flash_redirect)

    @router.any(url("options-general"))
    @require_capability("manage_options")
    def settings_page(request: Request) -> Response:
        from modules.admin.customizer import clean_url
        if request.method == "POST":
            ppp = request.form.get("posts_per_page")
            if ppp is not None and ppp.strip():
                try:
                    ppp_int = int(ppp.strip())
                    if not 1 <= ppp_int <= 100:
                        raise ValueError()
                except ValueError:
                    return flash_redirect(url("options-general"), "Posts per page must be 1–100.", "err")
                Setting.set_value("posts_per_page", str(ppp_int), group="reading")
            raw_url = request.form.get("site_url")
            if raw_url is not None and raw_url.strip():
                safe = clean_url(raw_url.strip())
                if safe is None:
                    return flash_redirect(url("options-general"), "Site URL must start with http://, https://, or /.", "err")
                Setting.set_value("site_url", safe, group="general")
            for key in ("site_name", "site_tagline", "admin_email", "timezone_string", "date_format", "time_format", "start_of_week"):
                val = request.form.get(key)
                if val is not None:
                    Setting.set_value(key, val.strip(), group="general")
            Setting.set_value("users_can_register", "1" if request.form.get("users_can_register") == "1" else "0", group="general")
            dr = request.form.get("default_role", "").strip().lower()
            if dr in SELF_REGISTER_ROLES:
                Setting.set_value("default_role", dr, group="general")
            raw_loc = request.form.get("locale")
            if raw_loc is not None:
                from blocks.i18n import get_available_locales
                loc_val = raw_loc.strip()
                if loc_val in {code for code, _lbl in get_available_locales()}:
                    Setting.set_value("locale", loc_val, group="general")
            return flash_redirect(url("options-general"), "Settings saved.", "ok")
        from blocks.i18n import get_available_locales, get_locale
        fields = [
            ("site_name", "Site Title", Setting.get_value("site_name", "")),
            ("site_tagline", "Tagline", Setting.get_value("site_tagline", "")),
            ("site_url", "Site Address (URL)", Setting.get_value("site_url", "")),
            ("admin_email", "Administration Email Address", Setting.get_value("admin_email", "")),
            ("timezone_string", "Timezone (IANA)", Setting.get_value("timezone_string", "UTC")),
            ("date_format", "Date Format", Setting.get_value("date_format", "%Y-%m-%d")),
            ("time_format", "Time Format", Setting.get_value("time_format", "%H:%M")),
            ("posts_per_page", "Posts per page", Setting.get_value("posts_per_page", "10")),
        ]
        return page(
            request, "settings.html", "settings", "general",
            settings_fields=fields,
            users_can_register=str(Setting.get_value("users_can_register", "1")) in ("1", "true", "yes"),
            default_role=Setting.get_value("default_role", "member"),
            register_role_options=sorted(SELF_REGISTER_ROLES),
            start_of_week=Setting.get_value("start_of_week", "1"),
            site_locale=get_locale(),
            available_locales=get_available_locales(),
        )
