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
from cms.content.service import (
    NotFoundError, ValidationError, create_page, update_page, delete_post as svc_delete_post,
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


def register_admin_routes(router, render, flash_redirect, loader) -> None:
    """
    render(template, request, extra) -> str      internal template renderer
    flash_redirect(location, message, kind)      redirect with a flash notice
    loader                                       ThemeLoader (for Appearance)
    """

    def page(request: Request, template: str, section: str, sub: str = "all", **extra) -> Response:
        from blocks.flash import clear_flash

        comment_count = QuerySet(Comment).count()
        ctx = {
            "menu": build_menu(request, section, sub),
            "section": section,
            "comment_count": comment_count,
            "admin_url": ADMIN,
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

    @router.get(ADMIN)
    @require_capability("edit_posts")
    def admin_root(request: Request) -> Response:
        return dashboard(request)

    @router.get(url("index"))
    @require_capability("edit_posts")
    def dashboard(request: Request) -> Response:
        all_posts = QuerySet(Post).filter(content_type="post").order_by("-created_at").all()
        if not can(request.user, "edit_others_posts"):
            posts = [p for p in all_posts if p.author_id == request.user.id]
        else:
            posts = all_posts
        return page(
            request, "index.html", "dashboard",
            stats={
                "posts": len(posts),
                "published": sum(1 for p in posts if p.status == "published"),
                "drafts": sum(1 for p in posts if p.status == "draft"),
                "pages": QuerySet(Post).filter(content_type="page").count() if can(request.user, "edit_pages") else 0,
                "users": QuerySet(User).count() if can(request.user, "list_users") else 0,
                "comments": QuerySet(Comment).count() if can(request.user, "moderate_comments") else 0,
                "media": QuerySet(Post).filter(content_type="attachment").count() if can(request.user, "upload_files") else 0,
            },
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

        status = request.query_string.get("post_status", "")
        if status not in ("published", "draft", "archived"):
            status = ""
        search = request.query_string.get("s", "").strip()
        cat_filter = request.query_string.get("category", "").strip()
        try:
            paged = max(1, int(request.query_string.get("paged", "1")))
        except ValueError:
            paged = 1

        all_of_type = QuerySet(Post).filter(content_type=post_type).order_by("-created_at").all()
        if cat_filter and post_type == "post":
            from cms.taxonomy.service import get_objects_in_term
            matched, _, _ = get_objects_in_term("category", cat_filter, post_type="post", status=None, per_page=10000)
            allowed_ids = {m.id for m in matched}
            all_of_type = [p for p in all_of_type if p.id in allowed_ids]
        others_cap = "edit_others_pages" if post_type == "page" else "edit_others_posts"
        if not can(request.user, others_cap):
            all_of_type = [p for p in all_of_type if p.author_id == request.user.id]
        counts = {
            "": len(all_of_type),
            "published": sum(1 for p in all_of_type if p.status == "published"),
            "draft": sum(1 for p in all_of_type if p.status == "draft"),
            "archived": sum(1 for p in all_of_type if p.status == "archived"),
        }
        rows = [p for p in all_of_type if not status or p.status == status]
        if search:
            needle = search.lower()
            rows = [p for p in rows if needle in p.title.lower() or needle in (p.body or "").lower()]
        total = len(rows)
        pages = max(1, (total + PER_PAGE - 1) // PER_PAGE)
        rows = rows[(paged - 1) * PER_PAGE: paged * PER_PAGE]

        authors = {u.id: u.name for u in QuerySet(User).all()}
        label = config_type["label"]
        type_param = None if post_type == "post" else post_type

        def link(**params):
            return url("edit", post_type=type_param, **params)

        def edit_link(p):
            pattern = config_type["edit_url"]
            return format_url(pattern, p) if pattern else url("post", post=p.id)

        entries = [{
            "post": p,
            "author": authors.get(p.author_id, "Unknown"),
            "edit_url": edit_link(p),
            "view_url": format_url(config_type["view_url"], p) if config_type["public"] else "",
            "date_label": "Published" if p.status == "published" else "Last Modified",
            "date": (p.published_at or p.updated_at or p.created_at or "")[:16],
        } for p in rows]
        return page(
            request, "posts.html", type_key(post_type),
            list_title=label, post_type=post_type, entries=entries, search=search,
            total=total, status_links=[
                {"label": "All", "count": counts[""], "url": link(), "current": status == ""},
                {"label": "Published", "count": counts["published"],
                 "url": link(post_status="published"), "current": status == "published"},
                {"label": "Draft", "count": counts["draft"],
                 "url": link(post_status="draft"), "current": status == "draft"},
                {"label": "Archived", "count": counts["archived"],
                 "url": link(post_status="archived"), "current": status == "archived"},
            ],
            paged=paged, pages=pages,
            prev_url=link(post_status=status, s=search, paged=paged - 1) if paged > 1 else "",
            next_url=link(post_status=status, s=search, paged=paged + 1) if paged < pages else "",
            new_url=type_urls(post_type)[1],
            new_label=f"Add {config_type['singular']}",
        )

    def _list_action(request: Request, post_type: str) -> Response:
        back = url("edit", post_type=None if post_type == "post" else post_type)
        if request.form.get("action") == "delete":
            try:
                pid = int(request.form.get("id", "0"))
                item = QuerySet(Post).get(id=pid)
                if not can(request.user, "delete_post", item):
                    return flash_redirect(back, "You do not have permission to delete that item.", "err")
                svc_delete_post(pid)
                return flash_redirect(back, "Item deleted.", "ok")
            except (ValueError, Post.DoesNotExist, NotFoundError):
                return flash_redirect(back, "Item not found.", "err")
        return Response.redirect(back)

    # ── Generic editor for pages and custom post types (posts use the theme editor) ──

    def _editor(request: Request, post_type: str, item, form, error, sub: str) -> Response:
        config_type = get_post_types()[post_type]
        return page(
            request, "post_edit.html", type_key(post_type), sub, item=item, form=form,
            error=error, can_publish=can(request.user, "publish_post"),
            post_type=post_type, type_singular=config_type["singular"],
            view_url=format_url(config_type["view_url"], item) if item and config_type["public"] else "",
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
        publish = form.get("action") == "publish" and can(request.user, "publish_post")
        try:
            if post_type == "page":
                created = create_page(
                    title, form.get("body", "").strip(), request.user.id,
                    slug=form.get("slug", "").strip() or None,
                    status="published" if publish else "draft",
                )
            else:
                created = QuerySet(Post).create(
                    title=title, body=form.get("body", "").strip(), excerpt="",
                    slug=unique_slug(form.get("slug", "").strip() or title, table="posts"),
                    content_type=post_type, author_id=request.user.id,
                    status="published" if publish else "draft",
                    published_at=_now() if publish else None,
                    revision=1,
                )
                PostRevision.snapshot(created, changed_by=request.user.id, note=f"{config_type['singular']} created")
            return flash_redirect(
                url("post", post=created.id), f"{config_type['singular']} saved.", "ok")
        except (ValidationError, ValueError) as exc:
            return _editor(request, post_type, None, form, str(exc), "new")

    @router.any(url("post"))
    @require_capability("write_post")
    def post_edit(request: Request) -> Response:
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
        title = form.get("title", "").strip()
        if not title:
            return _editor(request, post_type, item, form, "A title is required.", "all")
        action = form.get("action")
        new_status = None
        if can(request.user, "publish_post", item):
            if action == "publish":
                new_status = "published"
            elif action in ("unpublish", "draft"):
                new_status = "draft"
        explicit_slug = form.get("slug", "").strip() or None
        if post_type == "page":
            update_page(
                item.id, changed_by=request.user.id,
                title=title, body=form.get("body", "").strip(),
                slug=explicit_slug, status=new_status,
            )
        else:
            item.title = title
            item.body = form.get("body", "").strip()
            if explicit_slug:
                item.slug = unique_slug(explicit_slug, table="posts", exclude_id=item.id)
            if new_status is not None:
                item.status = new_status
                if new_status == "published" and not item.published_at:
                    item.published_at = _now()
            item.revision = (item.revision or 1) + 1
            item.save()
            PostRevision.snapshot(item, changed_by=request.user.id, note=f"{types[post_type]['singular']} updated")
        return flash_redirect(url("post", post=item.id), f"{types[post_type]['singular']} updated.", "ok")

    # ── Media library ────────────────────────────────────────────────────────

    @router.any(url("upload"))
    @require_capability("upload_files")
    def media_library(request: Request) -> Response:
        if request.method == "POST":
            if request.form.get("action") == "delete":
                if _delete_media(request.form.get("id", "")):
                    return flash_redirect(url("upload"), "Media file deleted.", "ok")
                return flash_redirect(url("upload"), "Media file not found.", "err")
            return Response.redirect(url("upload"))
        search = request.query_string.get("s", "").strip().lower()
        items = QuerySet(Post).filter(content_type="attachment").order_by("-created_at").all()
        if search:
            items = [m for m in items if search in m.title.lower()]
        return page(request, "upload.html", "media", media=items, search=search, upload_url=UPLOAD_URL)

    @router.any(url("media-new"))
    @require_capability("upload_files")
    def media_new(request: Request) -> Response:
        if request.method == "GET":
            return page(request, "media_new.html", "media", "new", error=None,
                        max_mb=config.MAX_UPLOAD_MB,
                        allowed=", ".join(sorted(ALLOWED_UPLOADS)))
        try:
            _save_upload(request)
            return flash_redirect(url("upload"), "File uploaded.", "ok")
        except ValueError as exc:
            return page(request, "media_new.html", "media", "new", error=str(exc),
                        max_mb=config.MAX_UPLOAD_MB,
                        allowed=", ".join(sorted(ALLOWED_UPLOADS)))

    def _save_upload(request: Request) -> None:
        upload = request.files.get("file")
        if not upload or not upload[0]:
            raise ValueError("Choose a file to upload.")
        filename, _declared, data = upload
        extension = Path(filename).suffix.lstrip(".").lower()
        if extension not in ALLOWED_UPLOADS:
            raise ValueError("That file type is not allowed.")
        if len(data) > config.MAX_UPLOAD_MB * 1024 * 1024:
            raise ValueError(f"The file is larger than {config.MAX_UPLOAD_MB} MB.")
        stem = slugify(Path(filename).stem)
        stored = f"{stem}-{secrets.token_hex(4)}.{extension}"
        config.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        (config.UPLOAD_DIR / stored).write_bytes(data)
        QuerySet(Post).create(
            title=Path(filename).stem, slug=unique_slug(stem, table="posts"), body="",
            excerpt="", content_type="attachment", author_id=request.user.id,
            status="inherit", post_mime_type=ALLOWED_UPLOADS[extension].split(";")[0],
            guid=f"{UPLOAD_URL}/{stored}",
        )

    def _delete_media(raw_id: str) -> bool:
        try:
            item = QuerySet(Post).filter(content_type="attachment").get(id=int(raw_id))
        except (ValueError, Post.DoesNotExist):
            return False
        stored = Path(item.guid).name
        target = config.UPLOAD_DIR / stored
        if target.is_file() and target.parent == config.UPLOAD_DIR:
            target.unlink()
        item.delete()
        return True

    @router.get(f"{UPLOAD_URL}/<filename>")
    def serve_upload(request: Request, filename: str) -> Response:
        name = Path(filename).name
        mime = ALLOWED_UPLOADS.get(Path(name).suffix.lstrip(".").lower())
        target = config.UPLOAD_DIR / name
        if name != filename or not mime or not target.is_file():
            return Response.not_found()
        data = target.read_bytes()
        response = Response.bytes(data, content_type=mime, status=200)
        response.set_header("X-Content-Type-Options", "nosniff")
        response.set_header("Cache-Control", "public, max-age=3600")
        return response

    # ── Comments ─────────────────────────────────────────────────────────────

    @router.get(url("edit-comments"))
    @require_capability("moderate_comments")
    def comments_list(request: Request) -> Response:
        titles = {p.id: p.title for p in QuerySet(Post).all()}
        comments = QuerySet(Comment).order_by("-created_at").limit(100).all()
        return page(request, "comments.html", "comments", comments=comments, titles=titles)

    # ── Taxonomies ───────────────────────────────────────────────────────────

    from modules.admin.taxonomy import register_taxonomy_routes
    register_taxonomy_routes(router, page, flash_redirect)

    # ── Appearance ───────────────────────────────────────────────────────────

    from modules.admin.appearance import register_appearance_routes
    register_appearance_routes(router, page, flash_redirect, loader)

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
        from modules.admin.customizer import clean_url
        user = request.user
        error = None
        if request.method == "POST":
            if request.form.get("action") == "logout_others":
                cur_tok = sessions.extract_token(request)
                removed = sessions.delete_for_user(user.id, exclude_token=cur_tok)
                return flash_redirect(url("profile"), f"Signed out of {removed} other session(s).", "ok")
            email = request.form.get("email", "").strip().lower()
            if not email or "@" not in email:
                error = "Enter a valid email address."
            else:
                dup = QuerySet(User).filter(email=email).first()
                if dup and dup.id != user.id:
                    error = "That email address is already in use."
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
                user.show_admin_bar_front = int(request.form.get("show_admin_bar_front") == "1")
                user.save()
                return flash_redirect(url("profile"), "Profile updated.", "ok")
        section = "users" if can(user, "list_users") else "profile"
        return page(
            request, "profile.html", section, "profile",
            profile_user=user, error=error,
            session_count=sessions.count_for_user(user.id),
        )

    # ── Tools and settings ───────────────────────────────────────────────────

    @router.get(url("tools"))
    @require_capability("manage_options")
    def tools_page(request: Request) -> Response:
        return page(request, "tools.html", "tools", upload_dir=str(config.UPLOAD_DIR))

    @router.any(url("options-general"))
    @require_capability("manage_options")
    def settings_page(request: Request) -> Response:
        if request.method == "POST":
            ppp = request.form.get("posts_per_page")
            if ppp is not None:
                try:
                    ppp_int = int(ppp.strip())
                    if not 1 <= ppp_int <= 100:
                        raise ValueError()
                except ValueError:
                    return flash_redirect(url("options-general"), "Posts per page must be 1–100.", "err")
                Setting.set_value("posts_per_page", str(ppp_int))
            for key in ("site_name", "site_tagline"):
                val = request.form.get(key)
                if val is not None:
                    Setting.set_value(key, val.strip())
            Setting.set_value("users_can_register", "1" if request.form.get("users_can_register") == "1" else "0")
            dr = request.form.get("default_role", "").strip().lower()
            if dr in SELF_REGISTER_ROLES:
                Setting.set_value("default_role", dr)
            return flash_redirect(url("options-general"), "Settings saved.", "ok")
        fields = [
            ("site_name", "Site Title", Setting.get_value("site_name", "")),
            ("site_tagline", "Tagline", Setting.get_value("site_tagline", "")),
            ("posts_per_page", "Posts per page", Setting.get_value("posts_per_page", "10")),
        ]
        return page(
            request, "settings.html", "settings",
            settings_fields=fields,
            users_can_register=str(Setting.get_value("users_can_register", "1")) in ("1", "true", "yes"),
            default_role=Setting.get_value("default_role", "member"),
            register_role_options=sorted(SELF_REGISTER_ROLES),
        )
