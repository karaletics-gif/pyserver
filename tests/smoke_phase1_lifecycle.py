"""
tests/smoke_phase1_lifecycle.py – End-to-end smoke tests for Phase 1.3:
Full Content Lifecycle & Editorial Workflow (Trash/Restore/Empty Trash,
Scheduled Publishing, Pending/Private, Password Protection, Sticky Posts,
Hierarchical Pages & Templates, Featured Images, Custom Fields, Autosaves,
Revision Diff, Admin Bulk/Quick Edit, REST API, and Minimal Theme Parity).

Run: python tests/smoke_phase1_lifecycle.py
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

import app as _app
from blocks.csrf import csrf_token_for
from cms.content.models import Post
from cms.content.service import (
    ValidationError,
    create_page,
    create_post,
    diff_revisions,
    empty_trash,
    get_featured_image_id,
    get_featured_image_url,
    get_latest_autosave,
    get_page_by_path,
    get_page_template,
    get_page_tree,
    get_post_by_slug,
    get_revisions,
    get_sticky_post_ids,
    list_posts,
    publish_due_scheduled_posts,
    restore_post,
    save_autosave,
    set_featured_image,
    set_page_template,
    set_post_sticky,
    trash_post,
    update_page,
    update_post,
)
from cms.taxonomy.service import create_term, get_term, set_object_terms
from cms.users.model import User
from core.request import Request
from database.meta import get_meta
from database.orm import QuerySet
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
editor = User.objects.get(email="bob@example.com")
author = register("Author LC", "author.lc@example.com", "AuthorLC-Strong-2026!", role="author", username="authorlc")
subscriber = register("Sub LC", "sub.lc@example.com", "SubLC-Strong-2026!", role="subscriber", username="sublc")

a_tok = sessions.create(user_id=admin.id, email=admin.email, role=admin.role, name=admin.name)
e_tok = sessions.create(user_id=editor.id, email=editor.email, role=editor.role, name=editor.name)
au_tok = sessions.create(user_id=author.id, email=author.email, role=author.role, name=author.name)
sub_tok = sessions.create(user_id=subscriber.id, email=subscriber.email, role=subscriber.role, name=subscriber.name)

a_csrf = csrf_token_for(Request("GET", "/", {"Cookie": f"pysess={a_tok}"}))
e_csrf = csrf_token_for(Request("GET", "/", {"Cookie": f"pysess={e_tok}"}))
au_csrf = csrf_token_for(Request("GET", "/", {"Cookie": f"pysess={au_tok}"}))

# ── 1. Trash, Restore & Empty Trash ───────────────────────────────────────────
section("1. Trash, restore & empty trash")
lc_cat = create_term("category", "Lifecycle")
p_trash = create_post("Trash Me", "Temporary body", admin.id, status="published")
set_object_terms(p_trash.id, "category", [lc_cat["term_id"]])
check("term count is 1 before trash", get_term("category", term_id=lc_cat["term_id"])["count"] == 1)

p_trash = trash_post(p_trash.id, changed_by=admin.id)
check("trash_post sets status=trash & stores previous status",
      p_trash.status == "trash" and get_meta("post", p_trash.id, "_wp_trash_meta_status") == "published")
check("term count drops to 0 after trash", get_term("category", term_id=lc_cat["term_id"])["count"] == 0)
check("trashed post hidden from anon (302 /login)", req("GET", f"/posts/{p_trash.slug}").status == 302)
r_all = req("GET", "/py-admin/edit.py", cookie=e_tok)
r_tr = req("GET", "/py-admin/edit.py?post_status=trash", cookie=e_tok)
check("trashed post absent from All tab, present in Trash tab",
      "Trash Me" not in r_all.body and "Trash Me" in r_tr.body)

p_trash = restore_post(p_trash.id, changed_by=admin.id)
check("restore_post restores published status & term count",
      p_trash.status == "published" and get_term("category", term_id=lc_cat["term_id"])["count"] == 1)

r_route_trash = req("POST", f"/posts/{p_trash.slug}/trash", form_pairs=[("_csrf", e_csrf)], cookie=e_tok)
check("POST /posts/<slug>/trash redirects to trash tab (302)",
      r_route_trash.status == 302 and "post_status=trash" in r_route_trash.headers.get("Location", ""))
purged = empty_trash(post_type="post")
check("empty_trash permanently removes trashed post", purged >= 1 and QuerySet(Post).filter(id=p_trash.id).first() is None)

# ── 2. Scheduled Publishing (future) ──────────────────────────────────────────
section("2. Scheduled publishing (future)")
now_utc = datetime.now(timezone.utc)
future_str = (now_utc + timedelta(hours=2)).strftime("%Y-%m-%d %H:%M:%S")
past_str = (now_utc - timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M:%S")
p_future = create_post("Future Later", "Not yet", admin.id, status="future", scheduled_at=future_str)
p_due = create_post("Future Due", "Ready now", admin.id, status="future", scheduled_at=past_str)
set_object_terms(p_due.id, "category", [lc_cat["term_id"]])
check("future post hidden from anon before due time", req("GET", f"/posts/{p_future.slug}").status == 302)
r_posts = req("GET", "/posts")
check("GET /posts auto-publishes past-due future post only",
      r_posts.status == 200 and "Future Due" in r_posts.body and "Future Later" not in r_posts.body)
check("due post status updated to published & term count synced",
      get_post_by_slug(p_due.slug).status == "published" and get_term("category", term_id=lc_cat["term_id"])["count"] == 1)
check("not-yet-due post stays future", get_post_by_slug(p_future.slug).status == "future")

# ── 3. Pending, Private & Preview ─────────────────────────────────────────────
section("3. Pending review, private visibility & preview")
p_pend = create_post("Author Pending", "Needs review", author.id, status="pending")
p_priv = create_post("Author Private", "Secret notes", author.id, status="private")
check("anon blocked from pending post (302)", req("GET", f"/posts/{p_pend.slug}").status == 302)
check("subscriber blocked from pending post (404)", req("GET", f"/posts/{p_pend.slug}", cookie=sub_tok).status == 404)
check("subscriber blocked from private post (404)", req("GET", f"/posts/{p_priv.slug}", cookie=sub_tok).status == 404)
check("author can read own pending post (200)", req("GET", f"/posts/{p_pend.slug}", cookie=au_tok).status == 200)
check("author can read own private post (200)", req("GET", f"/posts/{p_priv.slug}", cookie=au_tok).status == 200)
check("editor can read others' private post (200)", req("GET", f"/posts/{p_priv.slug}", cookie=e_tok).status == 200)

v_before = get_post_by_slug(p_due.slug).views
check("?preview=true renders 200 without incrementing views",
      req("GET", f"/posts/{p_due.slug}?preview=true").status == 200
      and get_post_by_slug(p_due.slug).views == v_before)
req("GET", f"/posts/{p_due.slug}")
check("normal GET increments views by 1", get_post_by_slug(p_due.slug).views == v_before + 1)

# ── 4. Password-Protected Posts & Pages ───────────────────────────────────────
section("4. Password-protected posts & pages")
p_pw = create_post("Locked Post", "Top secret body", admin.id, status="published", post_password="open-sesame")
r_locked = req("GET", f"/posts/{p_pw.slug}")
check("anon gets 401 unlock form on protected post",
      r_locked.status == 401 and "password" in r_locked.body.lower() and "Top secret body" not in r_locked.body)
check("wrong post password returns 403",
      req("POST", f"/posts/{p_pw.slug}/unlock", form_pairs=[("post_password", "nope")]).status == 403)
r_ok_pw = req("POST", f"/posts/{p_pw.slug}/unlock", form_pairs=[("post_password", "open-sesame")])
pw_cookie = r_ok_pw._cookies[0].split(";")[0] if r_ok_pw._cookies else ""
check("right post password redirects 302 & sets pypw cookie",
      r_ok_pw.status == 302 and pw_cookie.startswith(f"pypw_{p_pw.id}="))
r_unlocked = req("GET", f"/posts/{p_pw.slug}", headers={"cookie": pw_cookie})
check("unlocked cookie (lowercase header) shows protected content",
      r_unlocked.status == 200 and "Top secret body" in r_unlocked.body)
check("editor bypasses password gate (200)",
      req("GET", f"/posts/{p_pw.slug}", cookie=e_tok).status == 200 and "Top secret body" in req("GET", f"/posts/{p_pw.slug}", cookie=e_tok).body)

pg_pw = create_page("Locked Page", "Hidden page text", admin.id, status="published", post_password="page-secret")
check("anon gets 401 on protected page", req("GET", f"/pages/{pg_pw.slug}").status == 401)
r_pg_ok = req("POST", f"/pages/{pg_pw.slug}/unlock", form_pairs=[("post_password", "page-secret")])
pg_cookie = r_pg_ok._cookies[0].split(";")[0] if r_pg_ok._cookies else ""
r_pg_un = req("GET", f"/pages/{pg_pw.slug}", headers={"Cookie": pg_cookie})
check("protected page unlocks with cookie (200)",
      r_pg_un.status == 200 and "Hidden page text" in r_pg_un.body)

# ── 5. Sticky Posts ───────────────────────────────────────────────────────────
section("5. Sticky posts")
p_old = create_post("Older Sticky", "Pinned text", admin.id, status="published")
p_new = create_post("Newer Normal", "Regular text", admin.id, status="published")
set_post_sticky(p_old.id, True)
check("sticky ID persisted", p_old.id in get_sticky_post_ids())
listed, _ = list_posts(status="published", per_page=5, sticky_first=True)
check("sticky_first places sticky post at index 0", listed[0].id == p_old.id)
r_home = req("GET", "/")
r_all_posts = req("GET", "/posts")
check("homepage renders [Pinned] badge & sticky post first",
      r_home.status == 200 and "[Pinned]" in r_home.body and "Older Sticky" in r_home.body)
check("/posts places sticky post before newer normal post",
      r_all_posts.status == 200 and "Older Sticky" in r_all_posts.body and "Newer Normal" in r_all_posts.body
      and r_all_posts.body.index("Older Sticky") < r_all_posts.body.index("Newer Normal"))
set_post_sticky(p_old.id, False)
check("unpinning removes sticky ID", p_old.id not in get_sticky_post_ids())

# ── 6. Hierarchical Pages & Templates ─────────────────────────────────────────
section("6. Hierarchical pages & page templates")
pg_parent = create_page("Company", "About us root", admin.id, status="published", menu_order=1)
pg_child = create_page("Team", "Our team", admin.id, status="published", post_parent=pg_parent.id, menu_order=2)
pg_grand = create_page("Leadership", "Execs", admin.id, status="published", post_parent=pg_child.id, menu_order=1)
cycle_blocked = False
try:
    update_page(pg_parent.id, admin.id, post_parent=pg_grand.id)
except ValidationError:
    cycle_blocked = True
check("circular page parent blocked", cycle_blocked)
tree_depths = {p.slug: d for p, d in get_page_tree()}
check("page tree depths 0/1/2",
      tree_depths.get("company") == 0 and tree_depths.get("team") == 1 and tree_depths.get("leadership") == 2,
      str(tree_depths))
check("get_page_by_path resolves nested path",
      get_page_by_path("company/team/leadership").id == pg_grand.id)
check("GET /pages/company/team returns 200",
      req("GET", "/pages/company/team").status == 200 and "Our team" in req("GET", "/pages/company/team").body)
check("mismatched nested path returns 404", req("GET", "/pages/other/team").status == 404)
set_page_template(pg_child.id, "nonexistent-custom-template")
check("missing custom page template falls back cleanly to page (200)",
      get_page_template(pg_child.id) == "nonexistent-custom-template" and req("GET", "/pages/company/team").status == 200)

# ── 7. Featured Image & Custom Fields UI ──────────────────────────────────────
section("7. Featured image & custom fields UI")
att = Post.objects.create(
    title="Hero Banner", slug="hero-banner", body="", content_type="attachment",
    author_id=admin.id, status="inherit", guid="/py-content/uploads/hero.png",
)
set_featured_image(p_new.id, att.id)
check("featured image ID & URL resolve",
      get_featured_image_id(p_new.id) == att.id and get_featured_image_url(p_new.id) == "/py-content/uploads/hero.png")
r_fi_single = req("GET", f"/posts/{p_new.slug}")
r_fi_list = req("GET", "/posts")
check("featured image renders on single post & post list",
      "/py-content/uploads/hero.png" in r_fi_single.body and "/py-content/uploads/hero.png" in r_fi_list.body)

r_cf_add = req("POST", f"/py-admin/post.py?post={pg_parent.id}", form_pairs=[
    ("action", "add_meta"), ("meta_key", "subtitle"), ("meta_value", "Est. 2026"), ("_csrf", a_csrf),
], cookie=a_tok)
check("custom field added via /py-admin/post.py (302)",
      r_cf_add.status == 302 and get_meta("post", pg_parent.id, "subtitle") == "Est. 2026")
r_cf_priv = req("POST", f"/py-admin/post.py?post={pg_parent.id}", form_pairs=[
    ("action", "add_meta"), ("meta_key", "_secret"), ("meta_value", "nope"), ("_csrf", a_csrf),
], cookie=a_tok)
check("private _-prefixed meta rejected by custom field handler",
      get_meta("post", pg_parent.id, "_secret") is None)
r_cf_view = req("GET", f"/py-admin/post.py?post={pg_parent.id}", cookie=a_tok)
check("custom field shown in page editor", "subtitle" in r_cf_view.body and "Est. 2026" in r_cf_view.body)
req("POST", f"/py-admin/post.py?post={pg_parent.id}", form_pairs=[
    ("action", "delete_meta"), ("meta_key", "subtitle"), ("_csrf", a_csrf),
], cookie=a_tok)
check("custom field deleted via /py-admin/post.py", get_meta("post", pg_parent.id, "subtitle") is None)

# ── 8. Autosaves & Revision Diff ──────────────────────────────────────────────
section("8. Autosaves & revision diff")
rev_before = len(get_revisions(p_new.id))
r_as = req("POST", f"/posts/{p_new.slug}/autosave",
           headers={"Content-Type": "application/json", "X-Session-Token": a_tok},
           raw_body=json.dumps({"title": "Unsaved Title", "body": "Unsaved body text"}).encode())
snap = get_latest_autosave(p_new.id, admin.id)
check("autosave stored without touching live post or revisions",
      r_as.status == 200 and snap is not None and snap.title == "Unsaved Title"
      and get_post_by_slug(p_new.slug).title == "Newer Normal"
      and len(get_revisions(p_new.id)) == rev_before)
save_autosave(p_new.id, admin.id, "Unsaved V2", "Updated autosave")
check("subsequent autosave overwrites per-user snapshot",
      get_latest_autosave(p_new.id, admin.id).title == "Unsaved V2"
      and len(get_revisions(p_new.id)) == rev_before)

update_post(p_new.id, admin.id, title="Newer Normal V2", body="Updated line two")
revs = get_revisions(p_new.id)
d = diff_revisions(p_new.id, revs[-1].revision, revs[0].revision)
check("diff_revisions returns title & body unified diffs",
      "Newer Normal V2" in d["title_diff"] and "Updated line two" in d["body_diff"])
r_diff = req("GET", f"/posts/{p_new.slug}/revisions", cookie=a_tok)
check("GET /posts/<slug>/revisions renders diff page (200)",
      r_diff.status == 200 and "Title Diff" in r_diff.body and "Updated line two" in r_diff.body)

# ── 9. Admin Bulk Actions, Quick Edit & Author Filter ─────────────────────────
section("9. Admin bulk actions, quick edit & author filter")
p_b1 = create_post("Bulk One", "B1", author.id, status="draft")
p_b2 = create_post("Bulk Two", "B2", admin.id, status="draft")
set_object_terms(p_b1.id, "category", [lc_cat["term_id"]])
r_af = req("GET", f"/py-admin/edit.py?author={author.id}", cookie=e_tok)
check("admin list filters by ?author=", "Bulk One" in r_af.body and "Bulk Two" not in r_af.body)

req("POST", "/py-admin/edit.py", form_pairs=[
    ("action", "bulk"), ("bulk_action", "published"), ("item_ids", f"{p_b1.id},{p_b2.id}"), ("_csrf", e_csrf),
], cookie=e_tok)
check("bulk publish updates both posts & syncs term count",
      get_post_by_slug(p_b1.slug).status == "published"
      and get_post_by_slug(p_b2.slug).status == "published"
      and get_term("category", term_id=lc_cat["term_id"])["count"] == 2)

req("POST", "/py-admin/edit.py", form_pairs=[
    ("action", "quick_edit"), ("id", str(p_b1.id)),
    ("title", "Bulk One Quick"), ("status", "draft"), ("sticky", "1"), ("_csrf", e_csrf),
], cookie=e_tok)
b1_after = get_post_by_slug(p_b1.slug)
check("quick edit updates title, status, sticky & syncs term count",
      b1_after.title == "Bulk One Quick" and b1_after.status == "draft"
      and p_b1.id in get_sticky_post_ids()
      and get_term("category", term_id=lc_cat["term_id"])["count"] == 1)

req("POST", "/py-admin/edit.py", form_pairs=[
    ("action", "bulk"), ("bulk_action", "trash"), ("item_ids", f"{p_b1.id},{p_b2.id}"), ("_csrf", e_csrf),
], cookie=e_tok)
check("bulk trash moves items to trash",
      get_post_by_slug(p_b1.slug).status == "trash" and get_post_by_slug(p_b2.slug).status == "trash")

req("POST", "/py-admin/edit.py", form_pairs=[
    ("action", "bulk"), ("bulk_action", "restore"), ("item_ids", str(p_b2.id)), ("_csrf", e_csrf),
], cookie=e_tok)
check("bulk restore restores item prior status", get_post_by_slug(p_b2.slug).status == "published")

req("POST", "/py-admin/edit.py", form_pairs=[
    ("action", "empty_trash"), ("_csrf", a_csrf),
], cookie=a_tok)
check("admin empty_trash removes remaining trashed posts", QuerySet(Post).filter(id=p_b1.id).first() is None)

# ── 10. REST API Lifecycle & Pages Endpoints ──────────────────────────────────
section("10. REST API pages, trash/restore, revisions, autosaves")
r_pg_c = req("POST", "/api/pages",
             headers={"X-Session-Token": a_tok, "Content-Type": "application/json"},
             raw_body=json.dumps({"title": "API Parent", "body": "Root", "status": "published"}).encode())
check("POST /api/pages -> 201", r_pg_c.status == 201)
api_pg = json.loads(r_pg_c.body)["data"]
r_pg_u = req("PATCH", f"/api/pages/{api_pg['slug']}",
             headers={"X-Session-Token": a_tok, "Content-Type": "application/json"},
             raw_body=json.dumps({"title": "API Parent Renamed", "menu_order": 5}).encode())
check("PATCH /api/pages/<slug> -> 200", r_pg_u.status == 200 and json.loads(r_pg_u.body)["data"]["menu_order"] == 5)
r_pg_list = req("GET", "/api/pages")
check("GET /api/pages lists published pages with depth",
      r_pg_list.status == 200 and "depth" in json.loads(r_pg_list.body)["data"][0])

r_tr_api = req("POST", f"/api/posts/{p_b2.slug}/trash", headers={"X-Session-Token": a_tok})
check("POST /api/posts/<slug>/trash -> 200",
      r_tr_api.status == 200 and json.loads(r_tr_api.body)["data"]["status"] == "trash")
r_rs_api = req("POST", f"/api/posts/{p_b2.slug}/restore", headers={"X-Session-Token": a_tok})
check("POST /api/posts/<slug>/restore -> 200",
      r_rs_api.status == 200 and json.loads(r_rs_api.body)["data"]["status"] == "published")
r_rev_api = req("GET", f"/api/posts/{p_new.slug}/revisions", headers={"X-Session-Token": a_tok})
check("GET /api/posts/<slug>/revisions -> 200",
      r_rev_api.status == 200 and json.loads(r_rev_api.body)["total"] >= 2)
r_as_post = req("POST", f"/api/posts/{p_new.slug}/autosaves",
                headers={"X-Session-Token": a_tok, "Content-Type": "application/json"},
                raw_body=json.dumps({"title": "API Autosave", "body": "Drafted"}).encode())
r_as_get = req("GET", f"/api/posts/{p_new.slug}/autosaves", headers={"X-Session-Token": a_tok})
check("POST & GET /api/posts/<slug>/autosaves -> 201/200",
      r_as_post.status == 201 and r_as_get.status == 200
      and json.loads(r_as_get.body)["data"]["title"] == "API Autosave")
check("API post payload includes sticky, protected, featured_image_url",
      all(k in json.loads(req("GET", f"/api/posts/{p_new.slug}").body)["data"]
          for k in ("sticky", "protected", "featured_image_url")))
check("DELETE /api/pages/<slug> -> 200",
      req("DELETE", f"/api/pages/{api_pg['slug']}", headers={"X-Session-Token": a_tok}).status == 200)

# ── 11. Minimal Theme Parity ──────────────────────────────────────────────────
section("11. Minimal theme lifecycle parity")
_app.loader.switch("minimal")
try:
    set_post_sticky(p_new.id, True)
    r_min_home = req("GET", "/")
    r_min_edit = req("GET", f"/posts/{p_new.slug}/edit", cookie=a_tok)
    check("minimal theme renders [Pinned] & featured image on /",
          r_min_home.status == 200 and "[Pinned]" in r_min_home.body
          and "/py-content/uploads/hero.png" in r_min_home.body)
    check("minimal theme editor renders lifecycle fields & trash action",
          r_min_edit.status == 200 and "lifecycle_present" in r_min_edit.body
          and "Move to Trash" in r_min_edit.body and "Compare revisions" in r_min_edit.body)
finally:
    set_post_sticky(p_new.id, False)
    _app.loader.switch("default")

# ── Summary ───────────────────────────────────────────────────────────────────
print()
if _failures:
    print(f"\033[91m  {len(_failures)} smoke check(s) FAILED:\033[0m")
    for name in _failures:
        print(f"    • {name}")
    sys.exit(1)
print("\033[92m  All Phase 1.3 smoke checks passed.\033[0m\n")
