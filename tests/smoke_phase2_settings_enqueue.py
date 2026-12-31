"""
tests/smoke_phase2_settings_enqueue.py – End-to-end smoke tests for Phase 2.4:
All 7 Settings screens (General, Writing, Reading, Discussion, Media, Permalinks,
Privacy), declarative Settings API, static front page / posts page, autoload
options cache, and script/style Enqueue API.

Run: python tests/smoke_phase2_settings_enqueue.py
"""

from __future__ import annotations

import os
import sys
from urllib.parse import urlencode

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DB_PATH"] = ":memory:"

import app as _app
from blocks.csrf import csrf_token_for
from cms.content.service import create_page
from cms.settings.model import Setting
from cms.users.model import User
from cookie.enqueue import (
    add_inline_script,
    add_inline_style,
    assets,
    dequeue_style,
    enqueue_script,
    enqueue_style,
)
from cookie.hooks import hooks
from core.request import Request
from modules.admin.settings import register_setting, save_settings_group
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


def req(method: str, path: str, form_pairs=None, headers=None, cookie: str = ""):
    h = dict(headers or {})
    body = b""
    if form_pairs is not None:
        body = urlencode(form_pairs, doseq=True).encode()
        h.setdefault("Content-Type", "application/x-www-form-urlencoded")
    if cookie:
        h["Cookie"] = f"pysess={cookie}"
    return _app.logged.dispatch(Request(method, path, h, body))


admin = User.objects.get(email="alice@example.com")
editor = User.objects.get(email="bob@example.com")
a_tok = sessions.create(user_id=admin.id, email=admin.email, role=admin.role, name=admin.name)
e_tok = sessions.create(user_id=editor.id, email=editor.email, role=editor.role, name=editor.name)
a_csrf = csrf_token_for(Request("GET", "/", {"Cookie": f"pysess={a_tok}"}))

# ── 1. All 7 Settings Screens & RBAC ──────────────────────────────────────────
section("1. All 7 Settings screens & RBAC")
screens = (
    "options-general", "options-writing", "options-reading",
    "options-discussion", "options-media", "options-permalink", "options-privacy",
)
for s in screens:
    check(f"admin GET /py-admin/{s}.py -> 200", req("GET", f"/py-admin/{s}.py", cookie=a_tok).status == 200)
    check(f"editor GET /py-admin/{s}.py -> 403", req("GET", f"/py-admin/{s}.py", cookie=e_tok).status == 403)

r_gen_html = req("GET", "/py-admin/options-general.py", cookie=a_tok).body
check("Settings submenu contains all 7 links",
      all(f"/py-admin/{s}.py" in r_gen_html for s in screens))

# ── 2. General Settings ───────────────────────────────────────────────────────
section("2. General settings save & validation")
req("POST", "/py-admin/options-general.py", form_pairs=[
    ("site_name", "PyWP"), ("site_tagline", "Tagline"),
    ("site_url", "https://pywp.example"), ("admin_email", "admin@pywp.example"),
    ("timezone_string", "Asia/Kolkata"), ("date_format", "%d %b %Y"),
    ("time_format", "%H:%M"), ("start_of_week", "0"),
    ("posts_per_page", "12"), ("users_can_register", "1"), ("default_role", "subscriber"),
    ("_csrf", a_csrf),
], cookie=a_tok)
check("General fields saved",
      Setting.get_value("site_url") == "https://pywp.example"
      and Setting.get_value("timezone_string") == "Asia/Kolkata"
      and Setting.get_value("start_of_week") == "0")

req("POST", "/py-admin/options-general.py", form_pairs=[
    ("site_url", "javascript:alert(1)"), ("_csrf", a_csrf),
], cookie=a_tok)
check("General rejects javascript: site_url", Setting.get_value("site_url") == "https://pywp.example")

# ── 3. Writing, Reading (Static Front Page), Discussion, Media, Permalinks, Privacy ─
section("3. Writing, Reading, Discussion, Media, Permalinks, Privacy")
req("POST", "/py-admin/options-writing.py", form_pairs=[
    ("default_category", "1"), ("default_post_format", "aside"), ("_csrf", a_csrf),
], cookie=a_tok)
check("Writing saved default_post_format", Setting.get_value("default_post_format") == "aside")

fp = create_page("Welcome Home", "Static front page body!", admin.id, status="published")
bp = create_page("Blog", "Posts listing page", admin.id, status="published")
req("POST", "/py-admin/options-reading.py", form_pairs=[
    ("show_on_front", "page"), ("page_on_front", str(fp.id)),
    ("page_for_posts", str(bp.id)), ("posts_per_page", "15"),
    ("posts_per_rss", "7"), ("rss_use_excerpt", "1"), ("blog_public", "1"),
    ("_csrf", a_csrf),
], cookie=a_tok)
r_home_static = req("GET", "/")
r_blog_page = req("GET", f"/pages/{bp.slug}")
check("static front page renders on /", r_home_static.status == 200 and "Static front page body!" in r_home_static.body)
check("posts page renders blog listing", r_blog_page.status == 200 and "Hello World" in r_blog_page.body)
Setting.set_value("show_on_front", "posts")

req("POST", "/py-admin/options-discussion.py", form_pairs=[
    ("default_comment_status", "open"), ("close_comments_days_old", "30"),
    ("thread_comments_depth", "3"), ("comment_max_links", "1"),
    ("moderation_keys", "holdme"), ("disallowed_keys", "spambot"),
    ("_csrf", a_csrf),
], cookie=a_tok)
check("Discussion unchecked checkbox persists 0 & textarea saved",
      Setting.get_value("require_name_email") == "0"
      and Setting.get_value("comment_max_links") == "1"
      and Setting.get_value("disallowed_keys") == "spambot")

req("POST", "/py-admin/options-media.py", form_pairs=[
    ("thumbnail_size_w", "200"), ("thumbnail_size_h", "200"),
    ("medium_size_w", "400"), ("medium_size_h", "400"),
    ("large_size_w", "1200"), ("large_size_h", "1200"),
    ("big_image_size_threshold", "2048"),
    ("_csrf", a_csrf),
], cookie=a_tok)
check("Media options saved incl. unchecked YYYY/MM -> 0",
      Setting.get_value("thumbnail_size_w") == "200" and Setting.get_value("uploads_use_yearmonth_folders") == "0")
Setting.set_value("uploads_use_yearmonth_folders", "1")

req("POST", "/py-admin/options-permalink.py", form_pairs=[
    ("permalink_preset", "month"), ("permalink_structure", "/posts/%postname%"), ("_csrf", a_csrf),
], cookie=a_tok)
check("Permalinks preset updates permalink_structure",
      Setting.get_value("permalink_structure") == "/%year%/%monthnum%/%postname%/")
Setting.set_value("permalink_structure", "/posts/%postname%")

r_priv = req("POST", "/py-admin/options-privacy.py", form_pairs=[
    ("action", "create_policy"), ("_csrf", a_csrf),
], cookie=a_tok)
check("Privacy create_policy creates draft & stores option",
      r_priv.status == 302 and int(Setting.get_value("wp_page_for_privacy_policy", "0")) > 0)

# Custom declarative register_setting + hook
saved_groups: list[str] = []
hooks.add_hook("settings.saved", lambda g, f: saved_groups.append(g))
try:
    register_setting("custom_grp", "my_num", label="My Num", field_type="number", default="5", min_val=1, max_val=10)
    errs = save_settings_group("custom_grp", {"my_num": "99"})
    check("declarative register_setting enforces bounds", len(errs) == 1)
    errs_ok = save_settings_group("custom_grp", {"my_num": "7"})
    check("declarative save works & fires settings.saved", not errs_ok and Setting.get_value("my_num") == "7" and "custom_grp" in saved_groups)
finally:
    pass

# ── 4. Autoload Options Cache ─────────────────────────────────────────────────
section("4. Autoload options cache")
loaded = Setting.preload_autoload()
check("preload_autoload populates cache dict", "site_name" in loaded)
Setting.set_value("site_name", "CachedTitle")
check("set_value refreshes autoload cache immediately", Setting.get_value("site_name") == "CachedTitle")
Setting.clear_cache()
check("clear_cache leaves DB value intact", Setting.get_value("site_name") == "CachedTitle")

# ── 5. Enqueue API ────────────────────────────────────────────────────────────
section("5. Enqueue scripts & styles API")
assets.reset()
try:
    enqueue_style("app-theme", "/static/theme.css", deps=["base-reset"], ver="1.2")
    enqueue_style("base-reset", "/static/reset.css", ver="1.0")
    enqueue_style("unused", "/static/unused.css")
    dequeue_style("unused")
    add_inline_style("app-theme", ".x{color:red}")
    enqueue_script("child-js", "/static/child.js", deps=["parent-js"], ver="2", in_footer=True)
    enqueue_script("parent-js", "/static/parent.js", ver="1", in_footer=True)
    enqueue_script("head-js", "/static/head.js", ver="3", in_footer=False)
    add_inline_script("child-js", "window.ok=1;", in_footer=True)

    head_html = assets.render_head()
    foot_html = assets.render_footer()
    check("style dependency order & ?ver= & dequeue respected",
          head_html.index("/static/reset.css?ver=1.0") < head_html.index("/static/theme.css?ver=1.2")
          and "unused.css" not in head_html and ".x{color:red}" in head_html)
    check("script dependency order & head vs footer split",
          "head.js?ver=3" in head_html and "parent.js" not in head_html
          and foot_html.index("/static/parent.js?ver=1") < foot_html.index("/static/child.js?ver=2")
          and "window.ok=1;" in foot_html)
    r_enq = req("GET", "/")
    check("enqueued assets render into public HTML via theme.head/footer",
          "/static/theme.css?ver=1.2" in r_enq.body and "/static/child.js?ver=2" in r_enq.body)
finally:
    assets.reset()

# ── Summary ───────────────────────────────────────────────────────────────────
print()
if _failures:
    print(f"\033[91m  {len(_failures)} smoke check(s) FAILED:\033[0m")
    for name in _failures:
        print(f"    • {name}")
    sys.exit(1)
print("\033[92m  All Phase 2.4 smoke checks passed.\033[0m\n")
