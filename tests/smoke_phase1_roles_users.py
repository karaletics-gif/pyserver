"""
tests/smoke_phase1_roles_users.py – Smoke tests for Phase 1.1:
Full WordPress roles, granular capabilities, ownership checks (meta_cap),
admin user CRUD & reassignment, bulk actions, self-service profile,
username-or-email login, membership/default_role settings, and capability-gated /py-admin.

Run: python tests/smoke_phase1_roles_users.py
"""

from __future__ import annotations

import json
import os
import sys
from urllib.parse import urlencode

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DB_PATH"] = ":memory:"

import app as _app
from blocks.csrf import csrf_token_for
from cms.content.service import create_page, create_post
from cms.content.models import Post, PostRevision
from cms.settings.model import Setting
from cms.users.model import User
from core.request import Request
from database.orm import QuerySet
from modules.auth.passwords import hash_password
from modules.auth.permissions import (
    ROLE_HIERARCHY,
    can,
    register_role,
    remove_role,
    role_can,
)
from modules.auth.service import AuthError, delete_user, login, register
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


def req(method: str, path: str, form=None, headers=None, cookie: str = "", raw_body: bytes | None = None):
    h = dict(headers or {})
    body = b""
    if raw_body is not None:
        body = raw_body
    elif isinstance(form, dict):
        body = urlencode(form).encode()
        h.setdefault("Content-Type", "application/x-www-form-urlencoded")
    if cookie:
        h["Cookie"] = f"pysess={cookie}"
    return _app.logged.dispatch(Request(method, path, h, body))


def tok_and_csrf(user: User) -> tuple[str, str]:
    tok = sessions.create(user_id=user.id, email=user.email, role=user.role, name=user.name)
    csrf = csrf_token_for(Request("GET", "/", {"Cookie": f"pysess={tok}"}))
    return tok, csrf


# Seed users for every WordPress role
admin = User.objects.get(email="alice@example.com")
editor = User.objects.get(email="bob@example.com")
member = User.objects.get(email="carol@example.com")
author = register("Arthur Author", "arthur@example.com", "Arthur-Strong-2026!", role="author", username="arthur")
contrib = register("Connie Contrib", "connie@example.com", "Connie-Strong-2026!", role="contributor", username="connie")
subscr = register("Sam Sub", "sam@example.com", "Sam-Strong-2026!", role="subscriber", username="samsub")

a_tok, a_csrf = tok_and_csrf(admin)
e_tok, e_csrf = tok_and_csrf(editor)
au_tok, au_csrf = tok_and_csrf(author)
c_tok, c_csrf = tok_and_csrf(contrib)
s_tok, s_csrf = tok_and_csrf(subscr)
m_tok, m_csrf = tok_and_csrf(member)

# ── 1. Role matrix & dynamic roles ────────────────────────────────────────────
section("1. Role matrix, granular caps & dynamic roles")
check("all 6 roles registered", set(["admin", "editor", "author", "contributor", "subscriber", "member"]) <= set(ROLE_HIERARCHY))
check("author can upload_files & publish_posts", role_can("author", "upload_files") and role_can("author", "publish_posts"))
check("author cannot edit_others_posts or edit_pages", not role_can("author", "edit_others_posts") and not role_can("author", "edit_pages"))
check("contributor can edit_posts but not publish_posts or upload_files",
      role_can("contributor", "edit_posts") and not role_can("contributor", "publish_posts") and not role_can("contributor", "upload_files"))
check("subscriber can only read", role_can("subscriber", "read") and not role_can("subscriber", "edit_posts"))
register_role("reviewer", {"read", "edit_others_posts"})
check("dynamic register_role works", role_can("reviewer", "edit_others_posts"))
check("dynamic remove_role works", remove_role("reviewer") and not remove_role("admin"))

# ── 2. Object-level ownership (meta_cap) ──────────────────────────────────────
section("2. Object-level ownership checks (meta_cap)")
admin_post = create_post("Admin Post", "Owned by admin", admin.id, status="published")
author_draft = create_post("Author Draft", "Owned by author", author.id, status="draft")
author_pub = create_post("Author Pub", "Owned by author", author.id, status="published")
contrib_draft = create_post("Contrib Draft", "Owned by contrib", contrib.id, status="draft")
contrib_pub = create_post("Contrib Pub", "Published by editor", contrib.id, status="published")

check("author can edit own draft & own published", can(author, "edit_post", author_draft) and can(author, "edit_post", author_pub))
check("author CANNOT edit admin post", not can(author, "edit_post", admin_post))
check("author CANNOT delete admin post", not can(author, "delete_post", admin_post))
check("contrib can edit own draft, NOT own published", can(contrib, "edit_post", contrib_draft) and not can(contrib, "edit_post", contrib_pub))
check("editor can edit & delete anyone's post", can(editor, "edit_post", admin_post) and can(editor, "delete_post", author_pub))
check("author CANNOT edit admin post via HTTP (403)", req("GET", f"/posts/{admin_post.slug}/edit", cookie=au_tok).status == 403)
check("author CANNOT delete admin post via API (403)",
      req("DELETE", f"/api/posts/{admin_post.slug}", headers={"X-Session-Token": au_tok}).status == 403)
check("author CAN edit own post via API (200)",
      req("PUT", f"/api/posts/{author_draft.slug}",
          headers={"X-Session-Token": au_tok, "Content-Type": "application/json"},
          raw_body=json.dumps({"body": "Updated by owner"}).encode()).status == 200)

# ── 3. Capability-gated /py-admin & sidebar ───────────────────────────────────
section("3. /py-admin access & capability-filtered sidebar")
check("subscriber blocked from /py-admin (403)", req("GET", "/py-admin", cookie=s_tok).status == 403)
check("member blocked from /py-admin (403)", req("GET", "/py-admin", cookie=m_tok).status == 403)
r_ed = req("GET", "/py-admin", cookie=e_tok)
check("editor enters /py-admin (200)", r_ed.status == 200)
check("editor sees Comments/Pages, NOT Users/Settings/Appearance",
      "edit-comments.py" in r_ed.body and "post_type=page" in r_ed.body
      and "users.py" not in r_ed.body and "options-general.py" not in r_ed.body and "themes.py" not in r_ed.body)
r_au = req("GET", "/py-admin", cookie=au_tok)
check("author enters /py-admin (200) & sees Media, NOT Pages/Comments",
      r_au.status == 200 and "upload.py" in r_au.body and "edit-comments.py" not in r_au.body)
check("author sees only own posts in /py-admin/edit.py",
      author_draft.title in req("GET", "/py-admin/edit.py", cookie=au_tok).body
      and admin_post.title not in req("GET", "/py-admin/edit.py", cookie=au_tok).body)
check("contributor enters /py-admin (200) but blocked from media (403)",
      req("GET", "/py-admin", cookie=c_tok).status == 200 and req("GET", "/py-admin/upload.py", cookie=c_tok).status == 403)
check("author blocked from pages list (403)", req("GET", "/py-admin/edit.py?post_type=page", cookie=au_tok).status == 403)
check("editor blocked from users.py (403)", req("GET", "/py-admin/users.py", cookie=e_tok).status == 403)

# ── 4. Admin User CRUD, Search, Sort, Bulk Actions & Delete Reassign ──────────
section("4. Admin user CRUD, search, bulk actions & delete/reassign")
r_un_get = req("GET", "/py-admin/user-new.py", cookie=a_tok)
check("GET /py-admin/user-new.py (200)", r_un_get.status == 200 and "Add New User" in r_un_get.body)
r_un = req("POST", "/py-admin/user-new.py", form={
    "username": "neweditor", "name": "Nina New", "email": "nina@example.com",
    "password": "Nina-Strong-2026!", "role": "editor", "_csrf": a_csrf,
}, cookie=a_tok)
check("POST /py-admin/user-new.py creates user (302)", r_un.status == 302)
nina = QuerySet(User).get(email="nina@example.com")
check("created user has username & role", nina.user_login == "neweditor" and nina.role == "editor")

r_search = req("GET", "/py-admin/users.py?s=neweditor", cookie=a_tok)
check("users search finds by username", "Nina New" in r_search.body and "Arthur Author" not in r_search.body)
r_sort = req("GET", "/py-admin/users.py?orderby=name", cookie=a_tok)
check("users sort returns 200", r_sort.status == 200 and "Arthur Author" in r_sort.body)

# Bulk role change
req("POST", "/py-admin/users.py", form={
    "bulk_action": "role:author", "user_ids": f"{nina.id},{subscr.id}", "_csrf": a_csrf,
}, cookie=a_tok)
check("bulk role change updated both users",
      QuerySet(User).get(id=nina.id).role == "author" and QuerySet(User).get(id=subscr.id).role == "author")

# Bulk deactivate (skips self!)
req("POST", "/py-admin/users.py", form={
    "bulk_action": "deactivate", "user_ids": f"{nina.id},{admin.id}", "_csrf": a_csrf,
}, cookie=a_tok)
check("bulk deactivate deactivates target & skips self",
      QuerySet(User).get(id=nina.id).active == 0 and QuerySet(User).get(id=admin.id).active == 1)

# Delete user with content reassignment
owned_post = create_post("Reassign Me", "Body", nina.id, status="draft")
check("GET /py-admin/users/<id>/delete (200)", req("GET", f"/py-admin/users/{nina.id}/delete", cookie=a_tok).status == 200)
req("POST", f"/py-admin/users/{nina.id}/delete", form={
    "content_mode": "reassign", "reassign_to": str(editor.id), "_csrf": a_csrf,
}, cookie=a_tok)
check("deleted user gone & post reassigned",
      not QuerySet(User).filter(id=nina.id).exists()
      and Post.objects.get(id=owned_post.id).author_id == editor.id)

# Self-delete blocked
self_del_blocked = False
try:
    delete_user(admin.id, admin)
except AuthError:
    self_del_blocked = True
check("delete_user blocks self-delete", self_del_blocked)

# ── 5. Username Login, Membership Toggle, Default Role & ?next= ───────────────
section("5. Username login, registration toggle, default role & ?next=")
u_ok, u_tok = login("arthur", "Arthur-Strong-2026!")
check("login() accepts username (user_login)", u_ok.id == author.id and bool(u_tok))

r_ln = req("POST", "/login?next=/dashboard", form={"email": "arthur", "password": "Arthur-Strong-2026!"})
check("POST /login accepts username & ?next=", r_ln.status == 302 and r_ln.headers.get("Location") == "/dashboard")

# General Settings POST directly + toggle registration off
req("POST", "/py-admin/options-general.py", form={
    "site_name": "PyServer", "posts_per_page": "10", "default_role": "subscriber", "_csrf": a_csrf,
}, cookie=a_tok)
check("POST /py-admin/options-general.py disables registration (403)",
      req("GET", "/register").status == 403 and Setting.get_value("default_role") == "subscriber")
req("POST", "/py-admin/options-general.py", form={
    "site_name": "PyServer", "posts_per_page": "10",
    "users_can_register": "1", "default_role": "subscriber", "_csrf": a_csrf,
}, cookie=a_tok)
r_reg = req("POST", "/register", form={
    "name": "Reg User", "email": "reg@example.com", "password": "RegUser-Strong-2026!",
})
check("new signup uses configured default_role=subscriber",
      r_reg.status == 302 and QuerySet(User).get(email="reg@example.com").role == "subscriber")
# Reset default_role back
Setting.set_value("default_role", "member")

# ── 6. Self-Service Profile & Log Out Everywhere Else ─────────────────────────
section("6. Self-service /py-admin/profile.py & session revocation")
check("subscriber can open /py-admin/profile.py (200)", req("GET", "/py-admin/profile.py", cookie=s_tok).status == 200)
other_tok = sessions.create(user_id=subscr.id, email=subscr.email, role=subscr.role, name=subscr.name)
check("subscriber has 2 active sessions", sessions.count_for_user(subscr.id) == 2)
req("POST", "/py-admin/profile.py", form={"action": "logout_others", "_csrf": s_csrf}, cookie=s_tok)
check("logout_others keeps current session & kills other",
      sessions.get(s_tok) is not None and sessions.get(other_tok) is None)

req("POST", "/py-admin/profile.py", form={
    "first_name": "Sam", "last_name": "Reader", "nickname": "SamR", "display_name": "Sam Reader",
    "email": subscr.email, "user_url": "https://sam.example", "bio": "Reader bio", "_csrf": s_csrf,
}, cookie=s_tok)
sam_fresh = QuerySet(User).get(id=subscr.id)
check("profile edit persisted", sam_fresh.display_name == "Sam Reader" and sam_fresh.bio == "Reader bio")

# ── Summary ───────────────────────────────────────────────────────────────────
print()
if _failures:
    print(f"\033[91m  {len(_failures)} smoke check(s) FAILED:\033[0m")
    for name in _failures:
        print(f"    • {name}")
    sys.exit(1)
print("\033[92m  All Phase 1.1 smoke checks passed.\033[0m\n")
