"""
tests/smoke_phase0.py – End-to-end smoke tests for Phase 0 stabilization,
security fixes, and foundation helpers.

Run: python tests/smoke_phase0.py
"""

from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import zipfile
from urllib.parse import urlencode

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DB_PATH"] = ":memory:"

import app as _app
from blocks.csrf import csrf_token_for
from blocks.logger import ERROR, get_logger
from blocks.theme_loader import ThemeError, ThemeLoader
from cms.content.models import Page, Post, PostRevision
from cms.content.service import (
    create_page,
    create_post,
    get_revisions,
    publish_post,
    restore_revision,
    unpublish_post,
    update_page,
    update_post,
)
from cms.content.slugs import unique_slug
from cms.settings.model import Setting
from cms.users.model import User
from cookie.hooks import HookRegistry
from cookie.template_engine import TemplateEngine, TemplateIncludeError
from core import config
from core.request import Request
from core.response import Response
from core.server import _Handler, create_wsgi_app
from database import meta
from database.orm import QuerySet, _translate_mysql_sql, get_connection, transaction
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


admin = User.objects.get(email="alice@example.com")
editor = User.objects.get(email="bob@example.com")
member = User.objects.get(email="carol@example.com")

a_tok = sessions.create(user_id=admin.id, email=admin.email, role=admin.role, name=admin.name)
e_tok = sessions.create(user_id=editor.id, email=editor.email, role=editor.role, name=editor.name)
m_tok = sessions.create(user_id=member.id, email=member.email, role=member.role, name=member.name)

a_csrf = csrf_token_for(Request("GET", "/", {"Cookie": f"pysess={a_tok}"}))
e_csrf = csrf_token_for(Request("GET", "/", {"Cookie": f"pysess={e_tok}"}))

# ── 1. Draft Access Control ───────────────────────────────────────────────────
section("1. Access control (drafts & pages)")
draft_page = create_page("Smoke Draft Page", "Top Secret Body", admin.id, slug="smoke-draft-page", status="draft")
pub_page = create_page("Smoke Public Page", "Public Body", admin.id, slug="smoke-public-page", status="published")
check("anon blocked from draft page (404)", req("GET", "/pages/smoke-draft-page").status == 404)
check("member blocked from draft page (404)", req("GET", "/pages/smoke-draft-page", cookie=m_tok).status == 404)
check("editor can preview draft page (200)", req("GET", "/pages/smoke-draft-page", cookie=e_tok).status == 200)
check("anon can view published page (200)", req("GET", "/pages/smoke-public-page").status == 200)

draft_post = create_post("Smoke Draft Post", "Hidden body", admin.id, status="draft")
views_before = draft_post.views
check("member blocked from draft post web (404)", req("GET", f"/posts/{draft_post.slug}", cookie=m_tok).status == 404)
check("editor views draft post without bumping views",
      req("GET", f"/posts/{draft_post.slug}", cookie=e_tok).status == 200
      and Post.objects.get(id=draft_post.id).views == views_before)
r_ml = req("GET", "/api/posts?status=draft", cookie=m_tok)
check("member API draft list returns published only", draft_post.slug not in r_ml.body)
check("member API single draft post -> 404", req("GET", f"/api/posts/{draft_post.slug}", cookie=m_tok).status == 404)
check("admin API single draft post -> 200", req("GET", f"/api/posts/{draft_post.slug}", cookie=a_tok).status == 200)

# ── 2. Template Path Traversal & Error XSS ────────────────────────────────────
section("2. Template containment & 500 XSS")
eng = TemplateEngine(os.path.join(ROOT, "templates"))
blocked = False
try:
    eng.render("<?py include('../.env.example') ?>")
except TemplateIncludeError:
    blocked = True
check("include('../.env.example') blocked", blocked)

blocked_file = False
try:
    eng.render_file("../.env.example")
except TemplateIncludeError:
    blocked_file = True
check("render_file('../.env.example') blocked", blocked_file)

@_app.router.get("/_smoke_xss_500")
def _boom(request):
    raise RuntimeError("<script>alert(1)</script>")

old_debug = config.DEBUG
config.DEBUG = False
r500 = req("GET", "/_smoke_xss_500")
check("500 hides raw exception when DEBUG=False", r500.status == 500 and "<script>" not in r500.body)
config.DEBUG = True
r500_dbg = req("GET", "/_smoke_xss_500")
check("500 escapes HTML when DEBUG=True",
      r500_dbg.status == 500 and "<script>" not in r500_dbg.body and "&lt;script&gt;" in r500_dbg.body)
config.DEBUG = old_debug

# ── 3. Security Headers, Anon CSRF, WSGI, HTTP Verbs ──────────────────────────
section("3. Security headers, anon CSRF, verbs & WSGI")
rh = req("GET", "/", headers={"X-Forwarded-Proto": "https"})
check("nosniff header present", rh.headers.get("X-Content-Type-Options") == "nosniff")
check("X-Frame-Options header present", rh.headers.get("X-Frame-Options") == "SAMEORIGIN")
check("HSTS set for HTTPS forwarded proto", "Strict-Transport-Security" in rh.headers)

r_login_get = req("GET", "/login")
pycsrf = next((c.split(";")[0].split("=", 1)[1] for c in r_login_get._cookies if c.startswith("pycsrf=")), "")
check("GET /login sets pycsrf cookie", bool(pycsrf))
check("GET /login embeds matching _csrf", pycsrf in r_login_get.body)
r_bad_anon = req("POST", "/login", form={"email": "alice@example.com", "password": "x"}, headers={"Cookie": f"pycsrf={pycsrf}"})
check("POST /login with pycsrf cookie & missing token -> 403", r_bad_anon.status == 403)

check("server supports PATCH, HEAD, OPTIONS",
      all(hasattr(_Handler, m) for m in ("do_PATCH", "do_HEAD", "do_OPTIONS")))

captured = {}
def start_response(status, headers):
    captured["status"] = status
    captured["headers"] = headers
wsgi_out = create_wsgi_app(_app.logged)(
    {"REQUEST_METHOD": "GET", "PATH_INFO": "/api/health", "QUERY_STRING": ""},
    start_response,
)
check("WSGI adapter returns 200 OK JSON", captured.get("status") == "200 OK" and b'"ok"' in b"".join(wsgi_out))

# ── 4. Native Binary Response & Nested Theme Assets ───────────────────────────
section("4. Native Response.bytes & nested theme assets")
rb = Response.bytes(b"\x89PNG\r\n\x1a\n", "image/png")
_, _, bh, bb = rb.encode()
check("Response.bytes encodes raw bytes natively", bb == b"\x89PNG\r\n\x1a\n" and bh["Content-Length"] == "8")

nested_dir = os.path.join(ROOT, "themes", "default", "assets", "sub_smoke")
nested_file = os.path.join(nested_dir, "hello.css")
os.makedirs(nested_dir, exist_ok=True)
try:
    with open(nested_file, "w", encoding="utf-8") as fh:
        fh.write("body{margin:0}")
    rn = req("GET", "/themes/default/assets/sub_smoke/hello.css")
    check("nested theme asset served (200)", rn.status == 200 and "margin:0" in rn.body)
finally:
    if os.path.isfile(nested_file):
        os.unlink(nested_file)
    if os.path.isdir(nested_dir):
        os.rmdir(nested_dir)

# ── 5. Layouts, CSS, Search, Footer Menu, Sidebar Widget & Header Text ────────
section("5. Templates, CSS blocks & theme rendering")
for p in ("/login", "/py-login", "/register"):
    rp = req("GET", p)
    check(f"{p} includes .auth-card CSS", ".auth-card" in rp.body)
check("/dashboard includes .stat-grid CSS", ".stat-grid" in req("GET", "/dashboard", cookie=m_tok).body)
check("no dead /about or /hooks in nav",
      "/about" not in req("GET", "/dashboard", cookie=m_tok).body
      and "/hooks" not in req("GET", "/dashboard", cookie=m_tok).body)

rs = req("GET", "/search")
check("/search with no query renders search form", '<form' in rs.body.lower() and 'name="q"' in rs.body)

Setting.set_value("nav_menus", json.dumps({"footer": [{"label": "SmokeFooter", "url": "/posts"}]}))
Setting.set_value("widgets", json.dumps({"sidebar": [{"title": "SmokeSide", "type": "text", "content": "Hello"}]}))
Setting.set_value("cz_header_text", "SmokeHeaderBanner")
rhome = req("GET", "/")
check("default theme renders footer menu", "SmokeFooter" in rhome.body)
check("default theme renders sidebar widget", "SmokeSide" in rhome.body)
check("default theme renders header_text", "SmokeHeaderBanner" in rhome.body)
Setting.set_value("nav_menus", "{}")
Setting.set_value("widgets", "{}")
Setting.set_value("cz_header_text", "")

# ── 6. Content Slugs, Revisions, Page Scoping & Maintenance Mode ──────────────
section("6. Revisions, slugs, Page.objects & maintenance")
pub = create_post("Smoke Pub Title", "Body v1", admin.id, status="published")
orig_slug = pub.slug
revs1 = [r.revision for r in get_revisions(pub.id)]
pub2 = update_post(pub.id, admin.id, title="Smoke Pub Renamed")
revs2 = [r.revision for r in get_revisions(pub.id)]
check("published slug preserved on title-only edit", pub2.slug == orig_slug)
check("no duplicate revision numbers", revs1 == [1] and sorted(revs2) == [1, 2], f"{revs1} -> {revs2}")

draft_r = create_post("Smoke Draft Title", "Body", admin.id, status="draft")
draft_r2 = update_post(draft_r.id, admin.id, title="Smoke Draft Renamed")
check("draft slug updates on title edit", "smoke-draft-renamed" in draft_r2.slug)

publish_post(draft_r2.id, admin.id)
unpublish_post(draft_r2.id, admin.id)
revs_du = [r.revision for r in get_revisions(draft_r2.id)]
check("publish/unpublish both record unique revisions", len(revs_du) == len(set(revs_du)) == 4, str(revs_du))

restore_revision(pub2.id, 1, admin.id)
check("restore_revision produces single revision bump", Post.objects.get(id=pub2.id).revision == 3)

p_revs_before = len(get_revisions(draft_page.id))
update_page(draft_page.id, admin.id, title="Smoke Draft Page v2")
check("update_page records revision snapshot", len(get_revisions(draft_page.id)) == p_revs_before + 1)

# "Save draft" action='draft' unpublishes; action='save' preserves published
req("POST", f"/posts/{pub2.slug}/edit",
    form={"title": pub2.title, "body": pub2.body, "action": "save", "_csrf": a_csrf}, cookie=a_tok)
check("action=save keeps published post published", Post.objects.get(id=pub2.id).status == "published")
req("POST", f"/posts/{pub2.slug}/edit",
    form={"title": pub2.title, "body": pub2.body, "action": "draft", "_csrf": a_csrf}, cookie=a_tok)
check("action=draft switches published post to draft", Post.objects.get(id=pub2.id).status == "draft")

check("Page.objects is scoped to pages", all(p.content_type == "page" for p in Page.objects.all()))

# Maintenance mode
Setting.set_value("maintenance", "true")
rm_anon = req("GET", "/")
rm_admin = req("GET", "/", cookie=a_tok)
Setting.set_value("maintenance", "false")
check("maintenance mode returns 503 to anon", rm_anon.status == 503 and "Retry-After" in rm_anon.headers)
check("maintenance mode allows admin (200)", rm_admin.status == 200)

# ── 7. API Hardening & X-Session-Token ────────────────────────────────────────
section("7. API hardening & X-Session-Token")
check("/api/health reports active theme", json.loads(req("GET", "/api/health").body)["theme"] == "default")
r_xtok = req("POST", "/api/posts",
             headers={"X-Session-Token": a_tok, "Content-Type": "application/json"},
             raw_body=json.dumps({"title": "Header Auth Post", "body": "Works without CSRF"}).encode())
check("X-Session-Token authenticates POST without CSRF (201)", r_xtok.status == 201)
r_arr = req("POST", "/api/posts",
            headers={"X-Session-Token": a_tok, "Content-Type": "application/json"},
            raw_body=b"[1]")
check("API non-object JSON returns 400 (not 500)", r_arr.status == 400)
r_null = req("POST", "/api/posts",
             headers={"X-Session-Token": a_tok, "Content-Type": "application/json"},
             raw_body=b'{"title":null,"body":"x"}')
check("API title=null returns 400 (not 201 'None')", r_null.status == 400)
r_arch = req("PUT", f"/api/posts/{json.loads(r_xtok.body)['data']['slug']}",
             headers={"X-Session-Token": e_tok, "Content-Type": "application/json"},
             raw_body=json.dumps({"status": "archived"}).encode())
check("editor with publish_post can archive (200)", r_arch.status == 200)
r_page_bad = req("GET", "/posts?page=abc")
Setting.set_value("posts_per_page", "0")
r_ppp_bad = req("GET", "/posts")
Setting.set_value("posts_per_page", "10")
check("/posts?page=abc returns 200 (not 500)", r_page_bad.status == 200)
check("/posts with posts_per_page=0 returns 200 (not 500)", r_ppp_bad.status == 200)

# ── 8. Admin Hardening ────────────────────────────────────────────────────────
section("8. Admin self-lockout, URL validation & settings")
r_sd = req("POST", f"/admin/users/{admin.id}/role", form={"role": "member", "_csrf": a_csrf}, cookie=a_tok)
check("admin cannot self-demote", User.objects.get(id=admin.id).role == "admin")
r_st = req("POST", f"/admin/users/{admin.id}/toggle", form={"_csrf": a_csrf}, cookie=a_tok)
check("admin cannot self-deactivate", User.objects.get(id=admin.id).active == 1)
r_jsurl = req("POST", f"/py-admin/users/{member.id}/edit",
              form={"email": member.email, "nickname": "Carol", "display_name": "Carol",
                    "admin_color_scheme": "fresh", "user_url": "javascript:alert(1)", "_csrf": a_csrf},
              cookie=a_tok)
check("admin_edit_user rejects javascript: URL", User.objects.get(id=member.id).user_url != "javascript:alert(1)")
r_ok_u = req("POST", f"/py-admin/users/{member.id}/edit",
             form={"email": member.email, "nickname": "Carol", "display_name": "Carol",
                   "admin_color_scheme": "fresh", "user_url": "https://example.com", "_csrf": a_csrf},
             cookie=a_tok)
check("admin_edit_user 200 does not leak pyflash cookie",
      r_ok_u.status == 200 and not any("pyflash=" in c for c in r_ok_u._cookies))
r_bad_ppp = req("POST", "/admin/settings",
                form={"site_name": "PyServer", "posts_per_page": "abc", "_csrf": a_csrf}, cookie=a_tok)
check("admin_save_settings rejects non-numeric posts_per_page", Setting.get_value("posts_per_page") == "10")

# ── 9. Theme Loader & Orphan Child Guard ──────────────────────────────────────
section("9. Theme loader hook dedup & child delete guard")
before = len(_app.hooks._hooks.get("theme.activated", []))
try:
    _app.loader.switch("does-not-exist-xyz")
except ThemeError:
    pass
after = len(_app.hooks._hooks.get("theme.activated", []))
check("failed theme switch does not duplicate hooks", before == after, f"{before} -> {after}")

with tempfile.TemporaryDirectory() as td:
    tl = ThemeLoader(td, hooks=HookRegistry(), cache_dir=os.path.join(td, "_cache"))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("parent/theme.py", 'THEME_NAME = "Parent"\n')
        z.writestr("parent/index.html", "OK")
    tl.install_zip(buf.getvalue())
    tl.create_child_theme("parent", "Child")
    child_blocked = False
    try:
        tl.delete_theme("parent")
    except ThemeError:
        child_blocked = True
    check("cannot delete inactive parent of existing child", child_blocked)

# ── 10. ORM, Metadata API, Transaction & MySQL Translation ────────────────────
section("10. ORM safety, Meta API & transactions")
check("QuerySet filter(id__in=[]) returns empty list safely", QuerySet(User).filter(id__in=[]).all() == [])
ident_blocked = False
try:
    QuerySet(User).order_by("id; DROP TABLE py_users")
except ValueError:
    ident_blocked = True
check("QuerySet rejects unsafe SQL identifier", ident_blocked)

sql_tx = _translate_mysql_sql("SELECT \"name\" FROM \"py_users\" WHERE bio = 'why?' AND id = ?")
check("MySQL translator preserves '?' inside string literals",
      sql_tx == "SELECT `name` FROM `py_users` WHERE bio = 'why?' AND id = %s", sql_tx)

meta.add_meta("post", pub.id, "_smoke_k", "v1")
meta.update_meta("post", pub.id, "_smoke_k", "v2")
check("Metadata API update/get works", meta.get_meta("post", pub.id, "_smoke_k") == "v2")
check("Metadata API delete works", meta.delete_meta("post", pub.id, "_smoke_k") == 1)

rolled_back = False
try:
    with transaction():
        meta.add_meta("user", admin.id, "_tx_k", "temp")
        raise RuntimeError("boom")
except RuntimeError:
    rolled_back = True
check("transaction() rolls back on exception",
      rolled_back and meta.get_meta("user", admin.id, "_tx_k") is None)

check("unique_slug respects max_length=191", len(unique_slug("a" * 300)) <= 191)

# ── Summary ───────────────────────────────────────────────────────────────────
print()
if _failures:
    print(f"\033[91m  {len(_failures)} smoke check(s) FAILED:\033[0m")
    for name in _failures:
        print(f"    • {name}")
    sys.exit(1)
print("\033[92m  All Phase 0 smoke checks passed.\033[0m\n")
