"""
tests/smoke_phase2_comments.py – End-to-end smoke tests for Phase 2.1:
Public comment submission, KSES comment sanitization, threading, moderation
queue, spam/link/keyword rules, rate limiting, email notifications, Comment
Meta, keyboard shortcuts, REST API, and default/minimal theme rendering.

Run: python tests/smoke_phase2_comments.py
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DB_PATH"] = ":memory:"
os.environ["MAIL_BACKEND"] = "memory"

import app as _app
from blocks.csrf import csrf_token_for
from blocks.mail import clear_outbox, get_outbox
from cms.comments.service import (
    CommentError,
    add_comment_meta,
    comments_open,
    create_comment,
    delete_comment_meta,
    get_comment,
    get_comment_meta,
    get_comment_tree,
    reset_comment_rate_limits,
    set_comment_status,
    update_comment_meta,
)
from cms.content.service import create_post, get_post_by_slug
from cms.settings.model import Setting
from cms.users.model import User
from cookie.hooks import hooks
from core.request import Request
from database.orm import QuerySet
from database.py_schema import Comment
from modules.auth.service import register
from modules.auth.sessions import sessions

PASS = "\033[92m✔\033[0m"
FAIL = "\033[91m✘\033[0m"
_failures: list[str] = []


def check(label: str, cond: bool, detail: str = "") -> None:
    print(f"  {PASS if cond else FAIL}  {label}" + (f"  [{detail}]" if detail else ""))
    if not cond:
        _failures.append(label)


def section(title: str) -> None:
    print(f"\n── {title} {'─' * max(0, 60 - len(title))}")


def req(method: str, path: str, form_pairs=None, headers=None, cookie: str = "", raw_body: bytes | None = None):
    h = dict(headers or {})
    body = b""
    if raw_body is not None:
        body = raw_body
    elif form_pairs is not None:
        body = urlencode(form_pairs, doseq=True).encode()
        h.setdefault("Content-Type", "application/x-www-form-urlencoded")
    if cookie:
        h["Cookie"] = f"pysess={cookie}"
    return _app.logged.dispatch(Request(method, path, h, body))


admin = User.objects.get(email="alice@example.com")
editor = register("Ed Mod", "ed.mod@example.com", "EdMod-Strong-2026!", role="editor", username="edmod")
editor.comment_shortcuts = 1
editor.save()
author = register("Au Post", "au.post@example.com", "AuPost-Strong-2026!", role="author", username="aupost")

e_tok = sessions.create(user_id=editor.id, email=editor.email, role=editor.role, name=editor.name)
au_tok = sessions.create(user_id=author.id, email=author.email, role=author.role, name=author.name)
e_csrf = csrf_token_for(Request("GET", "/", {"Cookie": f"pysess={e_tok}"}))

post = create_post("Commentable Post", "Let's discuss!", author.id, status="published")
closed_post = create_post("Closed Post", "No replies", author.id, status="published", comment_status="closed")

# ── 1. Public Submission, KSES, Honeypot & Email Alerts ───────────────────────
section("1. Public submission, KSES, honeypot & notifications")
reset_comment_rate_limits()
clear_outbox()

r_get = req("GET", f"/posts/{post.slug}")
check("GET single post issues pycsrf cookie & renders comment form",
      r_get.status == 200 and any(c.startswith("pycsrf=") for c in r_get._cookies) and 'action="/comments"' in r_get.body)

r_sub = req("POST", "/comments", form_pairs=[
    ("post_id", str(post.id)),
    ("author", "Jane Reader"),
    ("email", "jane@example.com"),
    ("url", "https://jane.example"),
    ("comment", 'Great post! <strong>Thanks</strong> <script>alert(1)</script><img src=x>'),
], headers={"X-Forwarded-For": "203.0.113.10", "User-Agent": "TestBrowser/1.0"})
check("guest POST /comments redirects cleanly (302)", r_sub.status == 302)
c1 = QuerySet(Comment).filter(comment_author_email="jane@example.com").first()
check("first-time guest comment held pending (0) & KSES stripped script/img",
      c1 is not None and c1.comment_approved == "0"
      and "<script" not in c1.comment_content and "<img" not in c1.comment_content
      and "<strong>Thanks</strong>" in c1.comment_content)
check("IP & user agent captured", c1.comment_author_ip == "203.0.113.10" and c1.comment_agent == "TestBrowser/1.0")
check("pending comment notifies post author via mail",
      len(get_outbox()) == 1 and get_outbox()[0]["to"] == [author.email] and "Please moderate" in get_outbox()[0]["subject"])
check("pending comment not counted in comment_count", get_post_by_slug(post.slug).comment_count == 0)

hp_blocked = False
try:
    create_comment(post.id, "Buy meds", author="Bot", email="bot@x.com", honeypot="http://spam.test")
except CommentError:
    hp_blocked = True
check("honeypot rejects bot submission", hp_blocked)

closed_blocked = False
try:
    create_comment(closed_post.id, "Hi", author="Bob", email="bob@x.com")
except CommentError:
    closed_blocked = True
check("comment_status=closed blocks guest comments", closed_blocked)

# Auto-close old posts
old_post = create_post("Ancient Post", "Old", author.id, status="published")
old_post.published_at = (datetime.now(timezone.utc) - timedelta(days=30)).strftime("%Y-%m-%d %H:%M:%S")
old_post.save()
Setting.set_value("close_comments_for_old_posts", "1")
Setting.set_value("close_comments_days_old", "14")
try:
    check("old post auto-closes when close_comments_for_old_posts=1", not comments_open(old_post))
finally:
    Setting.set_value("close_comments_for_old_posts", "0")

# ── 2. Moderation, Spam & Hook Rules ──────────────────────────────────────────
section("2. Moderation, link threshold, keywords & hooks")
set_comment_status(c1.id, "1")
check("approving comment syncs comment_count to 1", get_post_by_slug(post.slug).comment_count == 1)

clear_outbox()
c2 = create_comment(post.id, "Following up!", author="Jane", email="jane@example.com", ip="203.0.113.11")
check("previously approved email auto-approved (1) & notifies author",
      c2.comment_approved == "1" and len(get_outbox()) == 1 and "New comment" in get_outbox()[0]["subject"])

c_links = create_comment(post.id, "Check https://a.com and https://b.com", author="Jane", email="jane@example.com", ip="203.0.113.12")
check("link threshold holds comment as pending (0)", c_links.comment_approved == "0")

Setting.set_value("moderation_keys", "reviewme")
Setting.set_value("disallowed_keys", "badspamword")
try:
    c_mod = create_comment(post.id, "Please reviewme now", author="Jane", email="jane@example.com", ip="203.0.113.13")
    c_spam = create_comment(post.id, "Total badspamword here", author="Jane", email="jane@example.com", ip="203.0.113.14")
    check("moderation_keys holds comment (0)", c_mod.comment_approved == "0")
    check("disallowed_keys marks comment as spam", c_spam.comment_approved == "spam")
finally:
    Setting.set_value("moderation_keys", "")
    Setting.set_value("disallowed_keys", "")

def _force_spam(status, data):
    return "spam" if "force_spam" in data["content"] else status
hooks.add_filter("pre_comment_approved", _force_spam)
try:
    c_hk = create_comment(post.id, "force_spam test", user=editor, skip_rate_limit=True)
    check("pre_comment_approved filter overrides status", c_hk.comment_approved == "spam")
finally:
    hooks.remove_filter("pre_comment_approved", _force_spam)

# ── 3. Threading, Comment Meta & Theme Rendering ──────────────────────────────
section("3. Threading, Comment Meta & theme rendering")
c_reply = create_comment(post.id, "Reply to Jane", parent_id=c1.id, user=author)
tree = get_comment_tree(post.id, status="1")
depths = {n["comment"].id: n["depth"] for n in tree}
check("threaded reply has depth=1", depths.get(c1.id) == 0 and depths.get(c_reply.id) == 1, str(depths))

add_comment_meta(c1.id, "likes", "5")
check("comment meta CRUD works", get_comment_meta(c1.id, "likes") == "5")
update_comment_meta(c1.id, "likes", "6")
check("comment meta updated", get_comment_meta(c1.id, "likes") == "6")
delete_comment_meta(c1.id, "likes")
check("comment meta deleted", get_comment_meta(c1.id, "likes") is None)

r_view = req("GET", f"/posts/{post.slug}")
check("default theme renders threaded comments & Gravatar",
      "Jane Reader" in r_view.body and "Reply to Jane" in r_view.body and "margin-left:24px" in r_view.body and "gravatar.com/avatar/" in r_view.body)

_app.loader.switch("minimal")
try:
    r_min = req("GET", f"/posts/{post.slug}")
    check("minimal theme renders threaded comments & form",
          r_min.status == 200 and "Reply to Jane" in r_min.body and 'action="/comments"' in r_min.body)
finally:
    _app.loader.switch("default")

# ── 4. Rate Limiting ──────────────────────────────────────────────────────────
section("4. Per-IP comment rate limiting")
reset_comment_rate_limits()
statuses = []
for i in range(6):
    r_rl = req("POST", "/comments", form_pairs=[
        ("post_id", str(post.id)), ("author", "Flooder"),
        ("email", "flood@example.com"), ("comment", f"Message {i}"),
    ], headers={"X-Forwarded-For": "198.51.100.7"})
    statuses.append(r_rl.status)
check("6th rapid comment from same IP returns 429", statuses[:5] == [302] * 5 and statuses[5] == 429, str(statuses))

# ── 5. Admin Moderation Queue & Keyboard Shortcuts ────────────────────────────
section("5. Admin /py-admin/edit-comments.py moderation queue")
check("author blocked from moderation queue (403)", req("GET", "/py-admin/edit-comments.py", cookie=au_tok).status == 403)
r_adm = req("GET", "/py-admin/edit-comments.py", cookie=e_tok)
check("editor loads queue with tabs & keyboard shortcuts enabled",
      r_adm.status == 200 and "Pending" in r_adm.body and 'data-key="a"' in r_adm.body and 'e.key==="j"' in r_adm.body)

req("POST", "/py-admin/edit-comments.py", form_pairs=[
    ("action", "reply"), ("post_id", str(post.id)), ("parent_id", str(c2.id)),
    ("reply_content", "Mod reply!"), ("_csrf", e_csrf),
], cookie=e_tok)
check("admin inline reply creates approved reply",
      QuerySet(Comment).filter(comment_parent=c2.id, comment_approved="1").exists())

req("POST", "/py-admin/edit-comments.py", form_pairs=[
    ("action", "edit"), ("id", str(c2.id)), ("content", "Edited body <em>ok</em>"), ("_csrf", e_csrf),
], cookie=e_tok)
check("admin inline edit updates & sanitizes content",
      "Edited body <em>ok</em>" in get_comment(c2.id).comment_content)

req("POST", "/py-admin/edit-comments.py", form_pairs=[
    ("action", "trash"), ("id", str(c_links.id)), ("_csrf", e_csrf),
], cookie=e_tok)
check("trash saves prior status", get_comment(c_links.id).comment_approved == "trash")
req("POST", "/py-admin/edit-comments.py", form_pairs=[
    ("action", "restore"), ("id", str(c_links.id)), ("_csrf", e_csrf),
], cookie=e_tok)
check("restore recovers prior pending status (0)", get_comment(c_links.id).comment_approved == "0")

req("POST", "/py-admin/edit-comments.py", form_pairs=[
    ("action", "bulk"), ("bulk_action", "spam"), ("comment_ids", f"{c_mod.id},{c_links.id}"), ("_csrf", e_csrf),
], cookie=e_tok)
check("bulk mark as spam works",
      get_comment(c_mod.id).comment_approved == "spam" and get_comment(c_links.id).comment_approved == "spam")

req("POST", "/py-admin/edit-comments.py", form_pairs=[("action", "empty_spam"), ("_csrf", e_csrf)], cookie=e_tok)
check("empty_spam permanently deletes spam comments",
      QuerySet(Comment).filter(comment_approved="spam").count() == 0)

# ── 6. REST API ───────────────────────────────────────────────────────────────
section("6. REST API /api/comments")
reset_comment_rate_limits()
r_pub_list = req("GET", f"/api/comments?post_id={post.id}")
pub_items = json.loads(r_pub_list.body)["data"]
check("public GET /api/comments returns approved only",
      r_pub_list.status == 200 and all(x["status"] == "1" for x in pub_items))

r_api_c = req("POST", "/api/comments",
              headers={"Content-Type": "application/json", "X-Forwarded-For": "198.51.100.99"},
              raw_body=json.dumps({
                  "post_id": post.id, "author": "API Guest",
                  "email": "api@example.com", "content": "Hello from API!",
              }).encode())
api_c = json.loads(r_api_c.body)["data"]
check("POST /api/comments -> 201", r_api_c.status == 201 and api_c["status"] == "0")
check("anon GET pending comment -> 404", req("GET", f"/api/comments/{api_c['id']}").status == 404)
check("author cannot moderate others' comment (403)",
      req("PATCH", f"/api/comments/{api_c['id']}",
          headers={"X-Session-Token": au_tok, "Content-Type": "application/json"},
          raw_body=json.dumps({"status": "1"}).encode()).status == 403)
r_mod_p = req("PATCH", f"/api/comments/{api_c['id']}",
              headers={"X-Session-Token": e_tok, "Content-Type": "application/json"},
              raw_body=json.dumps({"status": "1", "content": "Approved API text"}).encode())
check("editor PATCH /api/comments/<id> approves & edits",
      r_mod_p.status == 200 and json.loads(r_mod_p.body)["data"]["status"] == "1")
check("DELETE /api/comments/<id>?force=true -> 200",
      req("DELETE", f"/api/comments/{api_c['id']}?force=true", headers={"X-Session-Token": e_tok}).status == 200)

# ── Summary ───────────────────────────────────────────────────────────────────
print()
if _failures:
    print(f"\033[91m  {len(_failures)} smoke check(s) FAILED:\033[0m")
    for name in _failures:
        print(f"    • {name}")
    sys.exit(1)
print("\033[92m  All Phase 2.1 smoke checks passed.\033[0m\n")
