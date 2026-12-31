"""
cms/comments/service.py – WordPress-aligned comments, threading, moderation,
spam/link/keyword evaluation, per-IP rate limiting, Comment Meta, and email alerts.
"""

from __future__ import annotations

import re
import threading
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone

from blocks.mail import send_mail
from cms.content.models import Post
from cms.settings.model import Setting
from cms.users.avatar import get_avatar_url
from cms.users.model import User
from cookie.hooks import hooks
from cookie.sanitizer import sanitize_html
from database.meta import add_meta, delete_meta, get_meta, update_meta
from database.orm import QuerySet, _utc_now
from database.py_schema import Comment, CommentMeta
from modules.admin.customizer import clean_url
from modules.auth.permissions import can

VALID_COMMENT_STATUSES = frozenset({"1", "0", "spam", "trash"})
_LINK_RE = re.compile(r"(?:https?://|<a\b)", re.IGNORECASE)

_RATE_LOCK = threading.Lock()
_RATE_BUCKETS: dict[str, deque[float]] = defaultdict(deque)


class CommentError(Exception):
    """Base error for comment validation/policy failures."""


class CommentNotFoundError(CommentError):
    pass


class RateLimitError(CommentError):
    pass


def reset_comment_rate_limits() -> None:
    with _RATE_LOCK:
        _RATE_BUCKETS.clear()


def check_comment_rate_limit(ip: str, *, limit: int = 5, window_seconds: int = 60) -> None:
    """Sliding-window per-IP throttle for public comment submissions."""
    key = (ip or "unknown").strip() or "unknown"
    now = time.monotonic()
    with _RATE_LOCK:
        q = _RATE_BUCKETS[key]
        while q and (now - q[0]) > window_seconds:
            q.popleft()
        if len(q) >= limit:
            raise RateLimitError("You are posting comments too quickly. Please wait a minute.")
        q.append(now)


def _opt_bool(key: str, default: bool) -> bool:
    raw = Setting.get_value(key, "1" if default else "0")
    return str(raw).strip().lower() in ("1", "true", "yes")


def _opt_int(key: str, default: int) -> int:
    try:
        return int(Setting.get_value(key, str(default)))
    except (TypeError, ValueError):
        return default


def comments_open(post: Post) -> bool:
    if post is None or post.status != "published":
        return False
    if (getattr(post, "comment_status", "open") or "open").lower() == "closed":
        return False
    if _opt_bool("close_comments_for_old_posts", False):
        days = max(1, _opt_int("close_comments_days_old", 14))
        stamp = (post.published_at or post.created_at or "")[:19]
        if stamp:
            try:
                pub_dt = datetime.fromisoformat(stamp).replace(tzinfo=timezone.utc)
                if datetime.now(timezone.utc) - pub_dt > timedelta(days=days):
                    return False
            except ValueError:
                pass
    return True


def _split_keys(option_name: str) -> list[str]:
    raw = Setting.get_value(option_name, "") or ""
    return [ln.strip().lower() for ln in raw.splitlines() if ln.strip()]


def evaluate_comment_status(
    post: Post,
    author: str,
    email: str,
    url: str,
    content: str,
    *,
    user=None,
) -> str:
    """Determine initial comment_approved status ('1', '0', or 'spam')."""
    if user is not None and (can(user, "moderate_comments") or getattr(user, "id", None) == post.author_id):
        status = "1"
    else:
        haystack = f"{author}\n{email}\n{url}\n{content}".lower()
        disallowed = _split_keys("disallowed_keys")
        mod_keys = _split_keys("moderation_keys")
        max_links = max(0, _opt_int("comment_max_links", 2))

        if disallowed and any(k in haystack for k in disallowed):
            status = "spam"
        elif max_links and len(_LINK_RE.findall(content)) >= max_links:
            status = "0"
        elif mod_keys and any(k in haystack for k in mod_keys):
            status = "0"
        elif _opt_bool("comment_moderation", False):
            status = "0"
        elif _opt_bool("comment_previously_approved", True) and email:
            prior = QuerySet(Comment).filter(comment_author_email=email.lower(), comment_approved="1").exists()
            status = "1" if prior else "0"
        else:
            status = "1"

    data = {"post_id": post.id, "author": author, "email": email, "url": url, "content": content}
    verdict = hooks.apply_filters("pre_comment_approved", status, data)
    return str(verdict) if str(verdict) in VALID_COMMENT_STATUSES else status


def sync_comment_count(post_id: int) -> int:
    count = QuerySet(Comment).filter(comment_post_id=post_id, comment_approved="1").count()
    post = QuerySet(Post).filter(id=post_id).first()
    if post is not None:
        post.comment_count = count
        post.save()
    return count


def get_comment(comment_id: int) -> Comment:
    c = QuerySet(Comment).filter(id=int(comment_id)).first()
    if c is None:
        raise CommentNotFoundError(f"Comment id={comment_id} not found.")
    return c


def _parent_depth(post_id: int, parent_id: int) -> int:
    depth = 0
    seen: set[int] = set()
    cur = parent_id
    while cur:
        if cur in seen:
            break
        seen.add(cur)
        parent = QuerySet(Comment).filter(id=cur, comment_post_id=post_id).first()
        if parent is None:
            break
        depth += 1
        cur = parent.comment_parent or 0
    return depth


def _notify_comment(post: Post, comment: Comment) -> None:
    if comment.comment_approved == "spam":
        return
    author = QuerySet(User).filter(id=post.author_id).first()
    if not author or not author.email:
        return
    if comment.comment_approved == "0" and _opt_bool("moderation_notify", True):
        send_mail(
            author.email,
            f"Please moderate: {post.title}",
            f"New pending comment on \"{post.title}\" by {comment.comment_author}:\n\n{comment.comment_content}",
        )
    elif comment.comment_approved == "1" and _opt_bool("comments_notify", True):
        if comment.user_id != author.id:
            send_mail(
                author.email,
                f"New comment on: {post.title}",
                f"{comment.comment_author} commented on \"{post.title}\":\n\n{comment.comment_content}",
            )


def create_comment(
    post_id: int,
    content: str,
    *,
    author: str = "",
    email: str = "",
    url: str = "",
    parent_id: int = 0,
    user=None,
    ip: str = "",
    user_agent: str = "",
    honeypot: str = "",
    status_override: str | None = None,
    skip_rate_limit: bool = False,
) -> Comment:
    if honeypot and honeypot.strip():
        raise CommentError("Comment rejected as spam.")

    post = QuerySet(Post).filter(id=int(post_id)).first()
    if post is None:
        raise CommentNotFoundError(f"Post id={post_id} not found.")
    if not comments_open(post) and not (user is not None and can(user, "moderate_comments")):
        raise CommentError("Comments are closed for this item.")
    if _opt_bool("comment_registration", False) and user is None:
        raise CommentError("You must be signed in to post a comment.")

    if not skip_rate_limit and (user is None or not can(user, "moderate_comments")):
        check_comment_rate_limit(ip)

    if user is not None:
        c_author = (getattr(user, "display_name", "") or getattr(user, "name", "") or "User").strip()
        c_email = (getattr(user, "email", "") or "").strip().lower()
        c_url = (getattr(user, "user_url", "") or "").strip()
        uid = int(user.id)
    else:
        c_author = (author or "").strip()[:100]
        c_email = (email or "").strip().lower()[:150]
        c_url = (url or "").strip()[:200]
        uid = 0
        if _opt_bool("require_name_email", True):
            if not c_author:
                raise CommentError("Name is required.")
            if not c_email or "@" not in c_email:
                raise CommentError("A valid email address is required.")
        elif not c_author:
            c_author = "Anonymous"

    if c_url:
        safe_url = clean_url(c_url)
        if safe_url is None:
            raise CommentError("Website URL must start with http://, https://, or /.")
        c_url = safe_url

    sanitized = sanitize_html((content or "").strip(), profile="comment")
    if not sanitized:
        raise CommentError("Comment content cannot be blank.")

    pid = int(parent_id or 0)
    if pid:
        parent = QuerySet(Comment).filter(id=pid, comment_post_id=post.id).first()
        if parent is None:
            raise CommentError("Parent comment does not exist on this post.")
        max_depth = max(1, min(10, _opt_int("thread_comments_depth", 5)))
        if _parent_depth(post.id, pid) >= max_depth:
            pid = parent.comment_parent or 0

    if status_override in VALID_COMMENT_STATUSES and user is not None and can(user, "moderate_comments"):
        approved = status_override
    else:
        approved = evaluate_comment_status(post, c_author, c_email, c_url, sanitized, user=user)

    now = _utc_now()
    comment = Comment.objects.create(
        comment_post_id=post.id,
        comment_author=c_author,
        comment_author_email=c_email,
        comment_author_url=c_url,
        comment_author_ip=(ip or "")[:64],
        comment_date=now,
        comment_date_gmt=now,
        comment_content=sanitized,
        comment_approved=approved,
        comment_agent=(user_agent or "")[:250],
        comment_type="comment",
        comment_parent=pid,
        user_id=uid,
    )
    if not comment.comment_id:
        comment.comment_id = comment.id
        comment.save()

    sync_comment_count(post.id)
    hooks.run_hook("comments.created", comment, post)
    _notify_comment(post, comment)
    return comment


def get_comment_tree(post_id: int, *, status: str = "1", max_depth: int | None = None) -> list[dict]:
    """Return threaded comments for *post_id* as flattened list of {comment, depth, avatar_url}."""
    qs = QuerySet(Comment).filter(comment_post_id=int(post_id))
    if status:
        qs = qs.filter(comment_approved=status)
    rows = qs.order_by("comment_date", "id").all()
    depth_cap = max_depth if max_depth is not None else max(1, min(10, _opt_int("thread_comments_depth", 5)))
    by_parent: dict[int, list[Comment]] = defaultdict(list)
    ids = {r.id for r in rows}
    for r in rows:
        parent_key = r.comment_parent if (r.comment_parent and r.comment_parent in ids) else 0
        by_parent[parent_key].append(r)

    out: list[dict] = []

    def _walk(parent_id: int, depth: int) -> None:
        for c in by_parent.get(parent_id, []):
            out.append({
                "comment": c,
                "depth": min(depth, depth_cap - 1),
                "avatar_url": get_avatar_url(c.comment_author_email or c.comment_author, size=40),
            })
            _walk(c.id, depth + 1)

    _walk(0, 0)
    return out


def set_comment_status(comment_id: int, new_status: str) -> Comment:
    if new_status not in VALID_COMMENT_STATUSES:
        raise CommentError(f"Invalid comment status: {new_status!r}")
    comment = get_comment(comment_id)
    old_status = comment.comment_approved
    if new_status == old_status:
        return comment
    if new_status == "trash" and old_status != "trash":
        update_meta("comment", comment.id, "_wp_trash_meta_status", old_status)
    comment.comment_approved = new_status
    comment.save()
    sync_comment_count(comment.comment_post_id)
    hooks.run_hook("comments.status_changed", comment, old_status, new_status)
    return comment


def restore_comment(comment_id: int) -> Comment:
    comment = get_comment(comment_id)
    prev = get_meta("comment", comment.id, "_wp_trash_meta_status") or "0"
    if prev not in ("1", "0", "spam"):
        prev = "0"
    delete_meta("comment", comment.id, "_wp_trash_meta_status")
    return set_comment_status(comment.id, prev)


def update_comment(
    comment_id: int,
    *,
    content: str | None = None,
    author: str | None = None,
    email: str | None = None,
    url: str | None = None,
) -> Comment:
    comment = get_comment(comment_id)
    if content is not None:
        sanitized = sanitize_html(content.strip(), profile="comment")
        if not sanitized:
            raise CommentError("Comment content cannot be blank.")
        comment.comment_content = sanitized
    if author is not None:
        comment.comment_author = author.strip()[:100] or comment.comment_author
    if email is not None:
        comment.comment_author_email = email.strip().lower()[:150]
    if url is not None:
        safe = clean_url(url.strip())
        if safe is None:
            raise CommentError("Website URL must start with http://, https://, or /.")
        comment.comment_author_url = safe
    comment.save()
    return comment


def delete_comment(comment_id: int, *, force: bool = False) -> None:
    comment = get_comment(comment_id)
    post_id = comment.comment_post_id
    if not force:
        set_comment_status(comment.id, "trash")
        return
    # Reparent child replies cleanly instead of leaving orphan pointers.
    QuerySet(Comment).filter(comment_parent=comment.id).update(comment_parent=comment.comment_parent or 0)
    QuerySet(CommentMeta).filter(comment_id=comment.id).delete()
    comment.delete()
    sync_comment_count(post_id)


def empty_comment_bucket(status: str) -> int:
    if status not in ("spam", "trash"):
        raise CommentError("Can only empty 'spam' or 'trash'.")
    victims = QuerySet(Comment).filter(comment_approved=status).all()
    for c in victims:
        delete_comment(c.id, force=True)
    return len(victims)


def list_comments(
    *,
    status: str = "",
    search: str = "",
    post_id: int | None = None,
    user_id: int | None = None,
    page: int = 1,
    per_page: int = 20,
) -> tuple[list[Comment], int, dict[str, int]]:
    qs = QuerySet(Comment)
    if post_id is not None:
        qs = qs.filter(comment_post_id=int(post_id))
    all_rows = qs.order_by("-comment_date", "-id").all()
    counts = {
        "": sum(1 for c in all_rows if c.comment_approved not in ("spam", "trash")),
        "0": sum(1 for c in all_rows if c.comment_approved == "0"),
        "1": sum(1 for c in all_rows if c.comment_approved == "1"),
        "spam": sum(1 for c in all_rows if c.comment_approved == "spam"),
        "trash": sum(1 for c in all_rows if c.comment_approved == "trash"),
    }
    if user_id is not None:
        rows = [c for c in all_rows if c.user_id == int(user_id)]
    else:
        rows = all_rows
    if status in VALID_COMMENT_STATUSES:
        rows = [c for c in rows if c.comment_approved == status]
    else:
        rows = [c for c in rows if c.comment_approved not in ("spam", "trash")]
    needle = (search or "").strip().lower()
    if needle:
        rows = [
            c for c in rows
            if needle in (c.comment_content or "").lower()
            or needle in (c.comment_author or "").lower()
            or needle in (c.comment_author_email or "").lower()
        ]
    total = len(rows)
    page = max(1, int(page))
    per_page = max(1, min(100, int(per_page)))
    return rows[(page - 1) * per_page: page * per_page], total, counts


# ── Comment Meta helpers ──────────────────────────────────────────────────────

def get_comment_meta(comment_id: int, key: str | None = None, *, single: bool = True, default=None):
    return get_meta("comment", comment_id, key, single=single, default=default)


def add_comment_meta(comment_id: int, key: str, value: str, *, unique: bool = False) -> bool:
    return add_meta("comment", comment_id, key, value, unique=unique)


def update_comment_meta(comment_id: int, key: str, value: str) -> None:
    update_meta("comment", comment_id, key, value)


def delete_comment_meta(comment_id: int, key: str | None = None) -> int:
    return delete_meta("comment", comment_id, key)
