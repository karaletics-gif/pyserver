"""
modules/content/service.py – high-level content API.

All public functions are the recommended way to interact with posts and pages.
They handle slug generation, revision snapshotting, status transitions, and
validation in one place so callers (routes, tests, CLI) never touch the ORM
directly.

Public API
----------
  # Posts
  create_post(title, body, author_id, **kwargs)      → Post
  update_post(post_id, changed_by, **kwargs)          → Post
  get_post_by_slug(slug)                              → Post
  publish_post(post_id, published_by)                 → Post
  unpublish_post(post_id)                             → Post
  delete_post(post_id)                                → None
  list_posts(status, page, per_page, author_id)       → (posts, total)

  # Pages
  create_page(title, body, author_id, **kwargs)       → Post  (content_type='page')
  list_pages(status)                                  → list[Post]

  # Revisions
  get_revisions(post_id)                              → list[PostRevision]
  restore_revision(post_id, revision, restored_by)    → Post
"""

from __future__ import annotations

import difflib
import hmac
import json

from database.orm          import QuerySet, _utc_now, transaction
from cms.content.models import Post, PostRevision
from cms.content.slugs  import unique_slug

VALID_STATUSES = frozenset({
    "draft", "published", "pending", "private",
    "future", "trash", "archived", "auto-draft", "inherit",
})


# ─────────────────────────────────────────────────────────────────────────────
# Exceptions
# ─────────────────────────────────────────────────────────────────────────────

class ContentError(Exception):
    """Base for all content-service errors."""

class NotFoundError(ContentError):
    pass

class ValidationError(ContentError):
    pass

class SlugConflictError(ContentError):
    pass


# ─────────────────────────────────────────────────────────────────────────────
# Internal helpers
# ─────────────────────────────────────────────────────────────────────────────

def _resolve_slug(
    title: str,
    explicit_slug: str | None,
    exclude_id: int | None = None,
) -> str:
    """Return a validated, unique slug for a post."""
    if explicit_slug:
        from cms.content.slugs import slugify
        slug = slugify(explicit_slug)
    else:
        slug = None  # will be generated from title

    return unique_slug(
        slug or title,
        table="posts",
        exclude_id=exclude_id,
    )


def _get_post_or_raise(post_id: int, content_type: str | None = None) -> Post:
    try:
        qs = QuerySet(Post).filter(id=post_id)
        if content_type:
            qs = qs.filter(content_type=content_type)
        return qs.get(id=post_id)
    except Post.DoesNotExist:
        kind = content_type or "post/page"
        raise NotFoundError(f"No {kind} with id={post_id}.")


def _validate_status(status: str) -> None:
    if status not in VALID_STATUSES:
        raise ValidationError(f"Invalid status {status!r}. Must be one of {sorted(VALID_STATUSES)}.")


def _safe_meta_available() -> bool:
    from cms.taxonomy.service import _table_present
    from database.py_schema import PostMeta
    return _table_present(PostMeta._table)


def _sync_tax_counts(content_type: str) -> None:
    from cms.taxonomy.service import get_taxonomies_for_type, recount_taxonomy
    for _tax in get_taxonomies_for_type(content_type):
        recount_taxonomy(_tax)


def _bump_and_snapshot(post: Post, changed_by: int, note: str = "") -> PostRevision:
    """Increment revision counter, persist *post*, and snapshot the resulting state."""
    post.revision = (post.revision or 1) + 1
    post.save()
    return PostRevision.snapshot(post, changed_by=changed_by, note=note)


# ─────────────────────────────────────────────────────────────────────────────
# Posts
# ─────────────────────────────────────────────────────────────────────────────

def create_post(
    title:     str,
    body:      str,
    author_id: int,
    *,
    slug:          str | None = None,
    excerpt:       str = "",
    status:        str = "draft",
    meta_title:    str = "",
    meta_desc:     str = "",
    post_password: str = "",
    scheduled_at:  str | None = None,
    comment_status: str = "open",
    change_note:   str = "Initial creation",
) -> Post:
    """
    Create a new blog post.
    """
    if not title.strip():
        raise ValidationError("title cannot be blank.")
    if not body.strip() and status != "auto-draft":
        raise ValidationError("body cannot be blank.")
    _validate_status(status)

    final_slug = _resolve_slug(title, slug)
    if status == "future" and scheduled_at:
        published_at = scheduled_at.strip().replace("T", " ")[:19]
    elif status == "published":
        published_at = _utc_now()
    else:
        published_at = None

    post = Post.objects.create(
        title          = title.strip(),
        slug           = final_slug,
        body           = body,
        excerpt        = excerpt,
        content_type   = "post",
        author_id      = author_id,
        status         = status,
        published_at   = published_at,
        meta_title     = meta_title,
        meta_desc      = meta_desc,
        post_password  = post_password or "",
        comment_status = comment_status if comment_status in ("open", "closed") else "open",
        revision       = 1,
    )

    # Store revision-1 snapshot
    PostRevision.snapshot(post, changed_by=author_id, note=change_note)
    return post


def update_post(
    post_id:    int,
    changed_by: int,
    *,
    title:         str | None = None,
    body:          str | None = None,
    slug:          str | None = None,
    excerpt:       str | None = None,
    status:        str | None = None,
    meta_title:    str | None = None,
    meta_desc:     str | None = None,
    post_password: str | None = None,
    scheduled_at:  str | None = None,
    comment_status: str | None = None,
    change_note:   str = "",
) -> Post:
    """
    Update a post. Only supplied fields are changed.
    """
    post = _get_post_or_raise(post_id, content_type="post")

    if status is not None:
        _validate_status(status)

    was_published = post.is_published

    # Apply changes
    if title is not None:
        post.title = title.strip()
    if body is not None:
        post.body  = body
    if excerpt is not None:
        post.excerpt = excerpt
    if meta_title is not None:
        post.meta_title = meta_title
    if meta_desc is not None:
        post.meta_desc  = meta_desc
    if post_password is not None:
        post.post_password = post_password
    if comment_status in ("open", "closed"):
        post.comment_status = comment_status

    # Preserve live URLs on published posts unless slug is explicitly changed;
    # drafts may still refresh their slug when title changes.
    old_slug = post.slug
    if slug is not None:
        new_slug = _resolve_slug(title or post.title, slug, exclude_id=post.id)
        if was_published and new_slug != old_slug:
            from cms.routing.rewrites import record_old_slug
            record_old_slug(post.id, old_slug)
        post.slug = new_slug
    elif title is not None and not was_published:
        post.slug = _resolve_slug(title, None, exclude_id=post.id)

    if status is not None and status != post.status:
        post.status = status
        if status == "published" and not post.published_at:
            post.published_at = _utc_now()
    if (status == "future" or post.status == "future") and scheduled_at:
        post.published_at = scheduled_at.strip().replace("T", " ")[:19]

    _bump_and_snapshot(post, changed_by=changed_by, note=change_note or "Updated")
    if status is not None:
        _sync_tax_counts(post.content_type)
    return post


def get_post_by_slug(slug: str) -> Post:
    """
    Fetch a single post by its slug.
    Raises NotFoundError if it doesn't exist.
    """
    try:
        return QuerySet(Post).filter(content_type="post").get(slug=slug)
    except Post.DoesNotExist:
        raise NotFoundError(f"No post with slug={slug!r}.")


def get_post_by_id(post_id: int) -> Post:
    return _get_post_or_raise(post_id, content_type="post")


def publish_post(post_id: int, published_by: int) -> Post:
    """Transition a post to 'published', recording a revision."""
    post = _get_post_or_raise(post_id)
    if post.is_published:
        return post   # idempotent
    post.status = "published"
    if not post.published_at:
        post.published_at = _utc_now()
    _bump_and_snapshot(post, changed_by=published_by, note="Published")
    return post


def unpublish_post(post_id: int, changed_by: int | None = None) -> Post:
    """Revert a published post to 'draft', recording a revision."""
    post = _get_post_or_raise(post_id)
    if not post.is_published:
        return post
    post.status = "draft"
    _bump_and_snapshot(post, changed_by=changed_by or post.author_id, note="Unpublished")
    return post


def delete_post(post_id: int) -> None:
    """
    Hard-delete a post, its revisions, metadata, and term relationships.
    Raises NotFoundError if post doesn't exist.
    """
    post = _get_post_or_raise(post_id)
    from database.meta import delete_meta
    from database.py_schema import PostMeta, TermRelationship
    from cms.taxonomy.service import _table_present, get_taxonomies_for_type, recount_taxonomy
    QuerySet(PostRevision).filter(post_id=post_id).delete()
    if _table_present(TermRelationship._table):
        QuerySet(TermRelationship).filter(object_id=post_id).delete()
    if _table_present(PostMeta._table):
        delete_meta("post", post_id)
    post_type = post.content_type
    post.delete()
    for _tax in get_taxonomies_for_type(post_type):
        recount_taxonomy(_tax)


def list_posts(
    *,
    status:    str | None = None,
    author_id: int | None = None,
    page:      int = 1,
    per_page:  int = 10,
    sticky_first: bool = False,
) -> tuple[list[Post], int]:
    """
    Return (posts_on_this_page, total_count).
    """
    qs = QuerySet(Post).filter(content_type="post")
    if status:
        qs = qs.filter(status=status)
    if author_id:
        qs = qs.filter(author_id=author_id)

    page = max(1, int(page))
    per_page = max(1, int(per_page))
    if sticky_first and page == 1:
        sticky_ids = get_sticky_post_ids()
        if sticky_ids:
            all_rows = qs.order_by("-created_at").all()
            sticky_set = set(sticky_ids)
            pinned = [p for p in all_rows if p.id in sticky_set]
            rest = [p for p in all_rows if p.id not in sticky_set]
            combined = pinned + rest
            return combined[:per_page], len(combined)

    total  = qs.count()
    offset = (page - 1) * per_page
    posts  = qs.order_by("-created_at").limit(per_page).offset(offset).all()
    return posts, total


# ── Trash, Restore, Empty Trash & Scheduled Publishing ────────────────────────

def trash_post(post_id: int, changed_by: int | None = None) -> Post:
    """Soft-delete a post/page into status='trash', remembering prior status."""
    post = _get_post_or_raise(post_id)
    if post.status == "trash":
        return post
    if _safe_meta_available():
        from database.meta import update_meta
        update_meta("post", post.id, "_wp_trash_meta_status", post.status)
        update_meta("post", post.id, "_wp_trash_meta_time", _utc_now())
    post.status = "trash"
    _bump_and_snapshot(post, changed_by=changed_by or post.author_id, note="Moved to trash")
    _sync_tax_counts(post.content_type)
    return post


def restore_post(post_id: int, changed_by: int | None = None) -> Post:
    """Restore a trashed post/page to its previous status (default 'draft')."""
    post = _get_post_or_raise(post_id)
    if post.status != "trash":
        return post
    prev = "draft"
    if _safe_meta_available():
        from database.meta import delete_meta, get_meta
        saved = get_meta("post", post.id, "_wp_trash_meta_status")
        if saved in VALID_STATUSES and saved != "trash":
            prev = saved
        delete_meta("post", post.id, "_wp_trash_meta_status")
        delete_meta("post", post.id, "_wp_trash_meta_time")
    post.status = prev
    _bump_and_snapshot(post, changed_by=changed_by or post.author_id, note=f"Restored from trash ({prev})")
    _sync_tax_counts(post.content_type)
    return post


def empty_trash(post_type: str | None = None) -> int:
    """Permanently delete all items currently in status='trash'. Returns count."""
    qs = QuerySet(Post).filter(status="trash")
    if post_type:
        qs = qs.filter(content_type=post_type)
    victims = qs.all()
    for item in victims:
        delete_post(item.id)
    return len(victims)


def publish_due_scheduled_posts() -> list[Post]:
    """Publish any status='future' posts/pages whose published_at <= now (UTC)."""
    now = _utc_now()
    due = QuerySet(Post).filter(status="future").all()
    published: list[Post] = []
    for item in due:
        if item.published_at and item.published_at[:19] <= now:
            item.status = "published"
            _bump_and_snapshot(item, changed_by=item.author_id, note="Scheduled publish")
            _sync_tax_counts(item.content_type)
            published.append(item)
    return published


# ── Sticky Posts ──────────────────────────────────────────────────────────────

def get_sticky_post_ids() -> list[int]:
    from cms.settings.model import Setting
    raw = Setting.get_value("sticky_posts", "[]") or "[]"
    try:
        data = json.loads(raw)
        return [int(x) for x in data if str(x).isdigit()] if isinstance(data, list) else []
    except (ValueError, TypeError):
        return []


def set_post_sticky(post_id: int, sticky: bool) -> list[int]:
    from cms.settings.model import Setting
    ids = get_sticky_post_ids()
    pid = int(post_id)
    if sticky and pid not in ids:
        ids.append(pid)
    elif not sticky and pid in ids:
        ids = [x for x in ids if x != pid]
    Setting.set_value("sticky_posts", json.dumps(ids), group="reading")
    return ids


# ── Password Protection ───────────────────────────────────────────────────────

def verify_post_password(post: Post, submitted: str) -> bool:
    if not post.post_password:
        return True
    return hmac.compare_digest(post.post_password, submitted or "")


# ── Featured Image & Page Templates ───────────────────────────────────────────

def set_featured_image(post_id: int, attachment_id: int | None) -> None:
    if not _safe_meta_available():
        return
    from database.meta import delete_meta, update_meta
    if attachment_id:
        update_meta("post", post_id, "_thumbnail_id", str(int(attachment_id)))
    else:
        delete_meta("post", post_id, "_thumbnail_id")


def get_featured_image_id(post_id: int) -> int | None:
    if not _safe_meta_available():
        return None
    from database.meta import get_meta
    val = get_meta("post", post_id, "_thumbnail_id")
    return int(val) if val and str(val).isdigit() else None


def get_featured_image_url(post_id: int) -> str:
    att_id = get_featured_image_id(post_id)
    if not att_id:
        return ""
    att = QuerySet(Post).filter(id=att_id, content_type="attachment").first()
    return att.guid if att and att.guid else ""


def set_page_template(page_id: int, template_name: str) -> None:
    if not _safe_meta_available():
        return
    from database.meta import delete_meta, update_meta
    clean = (template_name or "").strip()
    if clean:
        update_meta("post", page_id, "_wp_page_template", clean)
    else:
        delete_meta("post", page_id, "_wp_page_template")


def get_page_template(page_id: int) -> str:
    if not _safe_meta_available():
        return ""
    from database.meta import get_meta
    return get_meta("post", page_id, "_wp_page_template", default="") or ""


# ─────────────────────────────────────────────────────────────────────────────
# Pages
# ─────────────────────────────────────────────────────────────────────────────

def create_page(
    title:     str,
    body:      str,
    author_id: int,
    *,
    slug:          str | None = None,
    status:        str = "draft",
    meta_title:    str = "",
    meta_desc:     str = "",
    post_password: str = "",
    post_parent:   int = 0,
    menu_order:    int = 0,
    scheduled_at:  str | None = None,
) -> Post:
    """Create a CMS page (content_type='page')."""
    if not title.strip():
        raise ValidationError("title cannot be blank.")
    _validate_status(status)

    final_slug = _resolve_slug(title, slug)
    if status == "future" and scheduled_at:
        published_at = scheduled_at.strip().replace("T", " ")[:19]
    elif status == "published":
        published_at = _utc_now()
    else:
        published_at = None

    page = Post.objects.create(
        title         = title.strip(),
        slug          = final_slug,
        body          = body,
        excerpt       = "",
        content_type  = "page",
        author_id     = author_id,
        status        = status,
        published_at  = published_at,
        meta_title    = meta_title,
        meta_desc     = meta_desc,
        post_password = post_password or "",
        post_parent   = int(post_parent or 0),
        menu_order    = int(menu_order or 0),
        revision      = 1,
    )
    PostRevision.snapshot(page, changed_by=author_id, note="Page created")
    return page


def _check_page_parent_cycle(page_id: int, new_parent: int) -> None:
    if new_parent == 0:
        return
    if new_parent == page_id:
        raise ValidationError("A page cannot be its own parent.")
    pages = {p.id: (p.post_parent or 0) for p in QuerySet(Post).filter(content_type="page").all()}
    if new_parent not in pages:
        raise ValidationError("Selected parent page does not exist.")
    seen = {page_id}
    cur = new_parent
    while cur:
        if cur in seen:
            raise ValidationError("Parent assignment would create a circular page hierarchy.")
        seen.add(cur)
        cur = pages.get(cur, 0)


def get_page_tree(*, status: str | None = None) -> list[tuple[Post, int]]:
    """Return list of (page, depth) flattened in menu_order/title order."""
    qs = QuerySet(Post).filter(content_type="page")
    if status:
        qs = qs.filter(status=status)
    pages = qs.order_by("menu_order", "title").all()
    by_parent: dict[int, list[Post]] = {}
    for p in pages:
        by_parent.setdefault(p.post_parent or 0, []).append(p)
    out: list[tuple[Post, int]] = []
    seen: set[int] = set()

    def _walk(pid: int, depth: int) -> None:
        for node in by_parent.get(pid, []):
            if node.id in seen:
                continue
            seen.add(node.id)
            out.append((node, depth))
            _walk(node.id, depth + 1)

    _walk(0, 0)
    for p in pages:
        if p.id not in seen:
            out.append((p, 0))
    return out


def get_page_by_path(slug_path: str) -> Post:
    """Resolve 'parent/child' or 'slug' to a CMS page."""
    parts = [s.strip() for s in slug_path.strip("/").split("/") if s.strip()]
    if not parts:
        raise NotFoundError("Empty page path.")
    target = get_page_by_slug(parts[-1])
    if len(parts) == 1:
        return target
    # Verify ancestor chain matches
    cur = target
    for ancestor_slug in reversed(parts[:-1]):
        if not cur.post_parent:
            raise NotFoundError(f"Page path {slug_path!r} does not match hierarchy.")
        parent = QuerySet(Post).filter(id=cur.post_parent, content_type="page").first()
        if not parent or parent.slug != ancestor_slug:
            raise NotFoundError(f"Page path {slug_path!r} does not match hierarchy.")
        cur = parent
    return target


def get_page_by_slug(slug: str) -> Post:
    try:
        return QuerySet(Post).filter(content_type="page").get(slug=slug)
    except Post.DoesNotExist:
        raise NotFoundError(f"No page with slug={slug!r}.")


def list_pages(*, status: str | None = None) -> list[Post]:
    qs = QuerySet(Post).filter(content_type="page")
    if status:
        qs = qs.filter(status=status)
    return qs.order_by("menu_order", "title").all()


def update_page(
    page_id:    int,
    changed_by: int,
    *,
    title:         str | None = None,
    body:          str | None = None,
    slug:          str | None = None,
    excerpt:       str | None = None,
    status:        str | None = None,
    meta_title:    str | None = None,
    meta_desc:     str | None = None,
    post_password: str | None = None,
    post_parent:   int | None = None,
    menu_order:    int | None = None,
    scheduled_at:  str | None = None,
    change_note:   str = "Page updated",
) -> Post:
    """Update a CMS page and record a revision snapshot."""
    page = _get_post_or_raise(page_id, content_type="page")
    if status is not None:
        _validate_status(status)
    if title is not None:
        if not title.strip():
            raise ValidationError("title cannot be blank.")
        page.title = title.strip()
    if body is not None:
        page.body = body
    if excerpt is not None:
        page.excerpt = excerpt
    if meta_title is not None:
        page.meta_title = meta_title
    if meta_desc is not None:
        page.meta_desc = meta_desc
    if post_password is not None:
        page.post_password = post_password
    if post_parent is not None:
        _check_page_parent_cycle(page.id, int(post_parent or 0))
        page.post_parent = int(post_parent or 0)
    if menu_order is not None:
        page.menu_order = int(menu_order or 0)
    if slug is not None:
        page.slug = _resolve_slug(title or page.title, slug, exclude_id=page.id)
    if status is not None and status != page.status:
        page.status = status
        if status == "published" and not page.published_at:
            page.published_at = _utc_now()
    if (status == "future" or page.status == "future") and scheduled_at:
        page.published_at = scheduled_at.strip().replace("T", " ")[:19]
    _bump_and_snapshot(page, changed_by=changed_by, note=change_note)
    return page


# ─────────────────────────────────────────────────────────────────────────────
# Revisions
# ─────────────────────────────────────────────────────────────────────────────

def prune_revisions(post_id: int, max_revisions: int | None = None) -> int:
    """
    Prune oldest non-autosave revisions (revision > 0) for *post_id* beyond *max_revisions*.
    When *max_revisions* is omitted, reads MAX_POST_REVISIONS from env / core.config (0 = unlimited).
    """
    import os
    from core import config
    if max_revisions is None:
        raw = os.environ.get("MAX_POST_REVISIONS")
        try:
            cap = int(raw) if raw is not None else config.MAX_POST_REVISIONS
        except ValueError:
            cap = config.MAX_POST_REVISIONS
    else:
        cap = int(max_revisions)
    if cap <= 0:
        return 0
    revs = (
        QuerySet(PostRevision)
        .filter(post_id=post_id, revision__gt=0)
        .order_by("-revision", "-id")
        .all()
    )
    stale = revs[cap:]
    if not stale:
        return 0
    stale_ids = [r.id for r in stale if r.id is not None]
    if not stale_ids:
        return 0
    return QuerySet(PostRevision).filter(id__in=stale_ids).delete()


def get_revisions(post_id: int) -> list[PostRevision]:
    """All revisions for a post (excluding autosaves), newest first."""
    return [
        r for r in PostRevision.for_post(post_id)
        if not (r.change_note or "").startswith("autosave:")
    ]


def save_autosave(
    post_id: int,
    user_id: int,
    title: str,
    body: str,
    excerpt: str = "",
) -> PostRevision:
    """Store (or overwrite) the per-user autosave snapshot without touching live content."""
    post = _get_post_or_raise(post_id)
    note = f"autosave:{user_id}"
    existing = QuerySet(PostRevision).filter(post_id=post_id, change_note=note).first()
    if existing:
        existing.title = title
        existing.body = body
        existing.excerpt = excerpt
        existing.save()
        return existing
    return PostRevision.objects.create(
        post_id=post.id,
        revision=0,
        title=title,
        slug=post.slug,
        body=body,
        excerpt=excerpt,
        status=post.status,
        changed_by=user_id,
        change_note=note,
    )


def get_latest_autosave(post_id: int, user_id: int) -> PostRevision | None:
    return QuerySet(PostRevision).filter(post_id=post_id, change_note=f"autosave:{user_id}").first()


def diff_revisions(post_id: int, from_rev: int, to_rev: int) -> dict:
    """Compute unified diff of title and body between two revision numbers."""
    revs = {r.revision: r for r in get_revisions(post_id)}
    ra = revs.get(int(from_rev))
    rb = revs.get(int(to_rev))
    if not ra or not rb:
        raise NotFoundError(f"Revision {from_rev} or {to_rev} not found for post id={post_id}.")
    title_diff = list(difflib.unified_diff(
        (ra.title or "").splitlines(), (rb.title or "").splitlines(),
        fromfile=f"rev-{ra.revision} title", tofile=f"rev-{rb.revision} title", lineterm="",
    ))
    body_diff = list(difflib.unified_diff(
        (ra.body or "").splitlines(), (rb.body or "").splitlines(),
        fromfile=f"rev-{ra.revision} body", tofile=f"rev-{rb.revision} body", lineterm="",
    ))
    return {
        "from": ra,
        "to": rb,
        "title_diff": "\n".join(title_diff),
        "body_diff": "\n".join(body_diff),
    }


def restore_revision(
    post_id:     int,
    revision_no: int,
    restored_by: int,
) -> Post:
    """
    Overwrite the live post with the content from a historical revision.

    The current state is snapshotted before the restore, so nothing is lost.
    """
    post = _get_post_or_raise(post_id)

    try:
        rev = (
            QuerySet(PostRevision)
            .filter(post_id=post_id, revision=revision_no)
            .order_by("id")        # earliest snapshot for that revision number
            .all()
        )
        if not rev:
            raise PostRevision.DoesNotExist()
        rev = rev[0]
    except PostRevision.DoesNotExist:
        raise NotFoundError(
            f"Revision {revision_no} not found for post id={post_id}."
        )

    post.title   = rev.title
    post.body    = rev.body
    post.excerpt = rev.excerpt
    post.slug    = _resolve_slug(rev.slug, rev.slug, exclude_id=post.id)
    _bump_and_snapshot(
        post,
        changed_by=restored_by,
        note=f"Restored from revision {revision_no}",
    )
    return post
