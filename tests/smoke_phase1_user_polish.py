"""
tests/smoke_phase1_user_polish.py – End-to-end smoke tests for Phase 1.6:
Gravatar avatars, User Meta UI, Application Passwords (+ HTTP Basic Auth API),
Admin Color Scheme CSS enforcement, rich_editing toggle, and unified /login hooks.

Run: python tests/smoke_phase1_user_polish.py
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import sys
from urllib.parse import urlencode

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DB_PATH"] = ":memory:"

import app as _app
from blocks.csrf import csrf_token_for
from cms.users.avatar import get_avatar_html, get_avatar_url
from cms.users.model import User
from cookie.hooks import hooks
from core.request import Request
from database.meta import get_meta
from database.orm import QuerySet
from modules.auth.app_passwords import (
    create_application_password,
    list_application_passwords,
    revoke_all_application_passwords,
    revoke_application_password,
)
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


def basic_hdr(username: str, secret: str) -> dict[str, str]:
    raw = base64.b64encode(f"{username}:{secret}".encode("utf-8")).decode("ascii")
    return {"Authorization": f"Basic {raw}"}


admin = User.objects.get(email="alice@example.com")
editor = register("Ed Polish", "ed.polish@example.com", "EdPolish-Strong-2026!", role="editor", username="edpolish")
a_tok = sessions.create(user_id=admin.id, email=admin.email, role=admin.role, name=admin.name)
e_tok = sessions.create(user_id=editor.id, email=editor.email, role=editor.role, name=editor.name)
a_csrf = csrf_token_for(Request("GET", "/", {"Cookie": f"pysess={a_tok}"}))
e_csrf = csrf_token_for(Request("GET", "/", {"Cookie": f"pysess={e_tok}"}))

# ── 1. Gravatar Avatar Helper ─────────────────────────────────────────────────
section("1. Gravatar avatar helper")
expected_hash = hashlib.sha256(b"ed.polish@example.com").hexdigest()
av_url = get_avatar_url("  Ed.Polish@Example.com  ", size=999)
check("SHA-256 normalized email & size clamped to 512",
      expected_hash in av_url and "s=512" in av_url, av_url)
av_html = get_avatar_html(editor, size=40, alt='Ed "Dev"')
check("avatar HTML escapes alt & uses loading=lazy",
      'loading="lazy"' in av_html and '&quot;' in av_html)

def _custom_av(url, user, size):
    return "https://cdn.example.com/custom.png"
hooks.add_filter("avatar.url", _custom_av)
try:
    check("avatar.url filter overrides default URL", get_avatar_url(editor) == "https://cdn.example.com/custom.png")
finally:
    hooks.remove_filter("avatar.url", _custom_av)

# ── 2. User Meta UI ───────────────────────────────────────────────────────────
section("2. User Meta UI (profile & admin user edit)")
r_um_add = req("POST", "/py-admin/profile.py", form_pairs=[
    ("action", "add_meta"), ("meta_key", "twitter"), ("meta_value", "@edpolish"), ("_csrf", e_csrf),
], cookie=e_tok)
check("self profile adds user meta", r_um_add.status == 302 and get_meta("user", editor.id, "twitter") == "@edpolish")
req("POST", "/py-admin/profile.py", form_pairs=[
    ("action", "add_meta"), ("meta_key", "_internal"), ("meta_value", "nope"), ("_csrf", e_csrf),
], cookie=e_tok)
check("self profile blocks _-prefixed meta key", get_meta("user", editor.id, "_internal") is None)
r_prof_get = req("GET", "/py-admin/profile.py", cookie=e_tok)
check("profile renders Gravatar & custom user meta",
      "gravatar.com/avatar/" in r_prof_get.body and "@edpolish" in r_prof_get.body)
req("POST", "/py-admin/profile.py", form_pairs=[
    ("action", "delete_meta"), ("meta_key", "twitter"), ("_csrf", e_csrf),
], cookie=e_tok)
check("self profile deletes user meta", get_meta("user", editor.id, "twitter") is None)

r_adm_um = req("POST", f"/py-admin/users/{editor.id}/edit", form_pairs=[
    ("action", "add_meta"), ("meta_key", "department"), ("meta_value", "Editorial"), ("_csrf", a_csrf),
], cookie=a_tok)
check("admin user edit adds user meta & shows avatar",
      r_adm_um.status == 200 and get_meta("user", editor.id, "department") == "Editorial"
      and "gravatar.com/avatar/" in r_adm_um.body)

# ── 3. Application Passwords & Basic Auth API ─────────────────────────────────
section("3. Application passwords & HTTP Basic Auth")
r_ui_ap = req("POST", "/py-admin/profile.py", form_pairs=[
    ("action", "create_app_password"), ("app_password_name", "CI Bot"), ("_csrf", e_csrf),
], cookie=e_tok)
check("profile UI creates app password & displays secret once",
      r_ui_ap.status == 200 and "will not be shown again" in r_ui_ap.body and "CI Bot" in r_ui_ap.body)
listed = list_application_passwords(editor.id)
check("list_application_passwords hides salt & hash",
      len(listed) == 1 and "hash" not in listed[0] and "salt" not in listed[0])

raw_pw, info = create_application_password(editor.id, "Headless CLI")
r_me = req("GET", "/api/users/me", headers=basic_hdr("edpolish", raw_pw))
me_data = json.loads(r_me.body)["data"]
check("Basic Auth works on GET /api/users/me",
      r_me.status == 200 and me_data["username"] == "edpolish" and "avatar_url" in me_data)
r_post = req("POST", "/api/posts",
             headers={**basic_hdr("edpolish", raw_pw.replace(" ", "-")), "Content-Type": "application/json"},
             raw_body=json.dumps({"title": "AppPass Post", "body": "Created via Basic Auth", "status": "published"}).encode())
check("Basic Auth POST /api/posts succeeds (CSRF-exempt, ignores separators)", r_post.status == 201)
check("last_used recorded after Basic Auth",
      any(p["uuid"] == info["uuid"] and p["last_used"] for p in list_application_passwords(editor.id)))
check("wrong Basic Auth password returns 401",
      req("GET", "/api/users/me", headers=basic_hdr("edpolish", "AAAA BBBB CCCC DDDD EEEE FFFF")).status == 401)

# API create & delete app password
r_ap_c = req("POST", "/api/users/me/application-passwords",
             headers={**basic_hdr("edpolish", raw_pw), "Content-Type": "application/json"},
             raw_body=json.dumps({"name": "Mobile"}).encode())
ap_mob = json.loads(r_ap_c.body)["data"]
check("POST /api/users/me/application-passwords -> 201", r_ap_c.status == 201 and "password" in ap_mob)
check("DELETE /api/users/me/application-passwords/<uuid> -> 200",
      req("DELETE", f"/api/users/me/application-passwords/{ap_mob['uuid']}", headers=basic_hdr("edpolish", raw_pw)).status == 200)
revoke_application_password(editor.id, info["uuid"])
check("revoked app password rejected (401)",
      req("GET", "/api/users/me", headers=basic_hdr("edpolish", raw_pw)).status == 401)
check("revoke_all clears remaining app password", revoke_all_application_passwords(editor.id) == 1)

# ── 4. Admin Color Scheme & rich_editing Enforcement ──────────────────────────
section("4. Admin color scheme CSS & rich_editing enforcement")
css = req("GET", "/py-admin/assets/admin.css").body
check("admin.css includes all 7 extra color scheme palettes",
      all(f".color-scheme-{s}" in css for s in ("light", "blue", "coffee", "ectoplasm", "midnight", "ocean", "sunrise")))

req("POST", "/py-admin/profile.py", form_pairs=[
    ("first_name", "Ed"), ("last_name", "Polish"), ("nickname", "EdP"),
    ("display_name", "Ed Polish"), ("email", editor.email),
    ("user_url", ""), ("bio", ""), ("admin_color_scheme", "midnight"),
    ("rich_editing_present", "1"), ("disable_visual_editor", "1"),
    ("_csrf", e_csrf),
], cookie=e_tok)
check("color-scheme-midnight applied to /py-admin body",
      'color-scheme-midnight' in req("GET", "/py-admin", cookie=e_tok).body)
check("rich_editing=0 hides toolbar on /posts/new & admin page editor",
      "py-editor-toolbar" not in req("GET", "/posts/new", cookie=e_tok).body
      and "py-editor-toolbar" not in req("GET", "/py-admin/post-new.py?post_type=page", cookie=e_tok).body)

req("POST", "/py-admin/profile.py", form_pairs=[
    ("first_name", "Ed"), ("last_name", "Polish"), ("nickname", "EdP"),
    ("display_name", "Ed Polish"), ("email", editor.email),
    ("user_url", ""), ("bio", ""), ("admin_color_scheme", "fresh"),
    ("rich_editing_present", "1"), ("_csrf", e_csrf),
], cookie=e_tok)
check("re-enabling rich_editing restores toolbar",
      "py-editor-toolbar" in req("GET", "/posts/new", cookie=e_tok).body)

# ── 5. Unified /login Hooks ───────────────────────────────────────────────────
section("5. Unified /login hooks matching /py-login")
seen_hooks: list[str] = []
def _h_before(r, f): seen_hooks.append("before")
def _h_after(u, r): seen_hooks.append("after")
def _h_failed(em, msg, r): seen_hooks.append("failed")
def _f_redirect(url, u, r): return "/py-admin"
def _f_resp(resp, u, r):
    resp.set_header("X-Login-Hook", "1")
    return resp
def _f_block(ok, u, r):
    return "Blocked by 2FA hook."

hooks.add_hook("auth.login.before", _h_before)
hooks.add_hook("auth.login.after", _h_after)
hooks.add_hook("auth.login.failed", _h_failed)
hooks.add_filter("auth.login.redirect", _f_redirect)
hooks.add_filter("auth.login.response", _f_resp)
try:
    r_ok = req("POST", "/login", form_pairs=[("email", "edpolish"), ("password", "EdPolish-Strong-2026!")])
    check("/login fires before/after/redirect/response hooks",
          r_ok.status == 302 and r_ok.headers.get("Location") == "/py-admin"
          and r_ok.headers.get("X-Login-Hook") == "1"
          and "before" in seen_hooks and "after" in seen_hooks)

    hooks.add_filter("auth.login.allowed", _f_block)
    try:
        r_blk = req("POST", "/login", form_pairs=[("email", "edpolish"), ("password", "EdPolish-Strong-2026!")])
        check("/login honors auth.login.allowed denial & fires failed hook",
              r_blk.status == 200 and "Blocked by 2FA hook." in r_blk.body and "failed" in seen_hooks)
    finally:
        hooks.remove_filter("auth.login.allowed", _f_block)
finally:
    hooks.remove_hook("auth.login.before", _h_before)
    hooks.remove_hook("auth.login.after", _h_after)
    hooks.remove_hook("auth.login.failed", _h_failed)
    hooks.remove_filter("auth.login.redirect", _f_redirect)
    hooks.remove_filter("auth.login.response", _f_resp)

# ── Summary ───────────────────────────────────────────────────────────────────
print()
if _failures:
    print(f"\033[91m  {len(_failures)} smoke check(s) FAILED:\033[0m")
    for name in _failures:
        print(f"    • {name}")
    sys.exit(1)
print("\033[92m  All Phase 1.6 smoke checks passed.\033[0m\n")
