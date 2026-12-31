"""
tests/smoke_phase3_appearance.py – End-to-end smoke tests for Phase 3.5:
Customizer Changesets (draft/schedule/publish/discard), Nested Menus + Quick Add,
Built-in Widget Catalog (11 classic widgets), and Live Inactive-Theme Preview.

Run: python tests/smoke_phase3_appearance.py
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
from cms.comments.service import create_comment, set_comment_status
from cms.content.service import create_page, create_post
from cms.settings.model import Setting
from cms.taxonomy.service import create_term, set_object_terms
from cms.users.model import User
from core.request import Request
from modules.admin.customizer import list_changesets, publish_due_changesets
from modules.admin.widgets_catalog import WIDGET_TYPES, build_menu_tree, render_menu_html, render_widget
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

# ── 1. Built-in Widget Catalog ────────────────────────────────────────────────
section("1. Built-in Widget Catalog (11 widgets)")
cat = create_term("category", "Guides")
po = create_post("Widget Showcase Post", "<p>Body</p>", admin.id, status="published", slug="widget-showcase")
set_object_terms(po.id, "category", [cat["term_id"]])
set_object_terms(po.id, "post_tag", ["python", "cms"], create_missing=True)
create_page("About Us", "<p>About</p>", admin.id, status="published", slug="about-us")
_c = create_comment(po.id, "Great guide!", author="Visitor", email="v@example.com", skip_rate_limit=True)
set_comment_status(_c.id, "1")

check("11 built-in widget types registered", len(WIDGET_TYPES) >= 11)
rendered = {
    "search": render_widget({"type": "search", "title": "Find", "content": "Search site"}),
    "recent_posts": render_widget({"type": "recent_posts", "title": "Latest", "content": "3"}),
    "recent_comments": render_widget({"type": "recent_comments", "title": "Comments", "content": "3"}),
    "archives": render_widget({"type": "archives", "title": "Archives", "content": "6"}),
    "categories": render_widget({"type": "categories", "title": "Cats", "content": ""}),
    "tag_cloud": render_widget({"type": "tag_cloud", "title": "Tags", "content": "10"}),
    "calendar": render_widget({"type": "calendar", "title": "Cal", "content": ""}),
    "image": render_widget({"type": "image", "title": "Banner", "content": "/py-content/uploads/b.png"}),
    "image_xss": render_widget({"type": "image", "title": "Bad", "content": "javascript:alert(1)"}),
}
check("search widget renders form", 'action="/search"' in rendered["search"])
check("recent_posts lists published post", "Widget Showcase Post" in rendered["recent_posts"])
check("recent_comments lists approved comment", "Visitor" in rendered["recent_comments"])
check("archives renders month links", "py-widget-list" in rendered["archives"])
check("categories renders category link", "/category/guides" in rendered["categories"])
check("tag_cloud renders scaled tags", "/tag/python" in rendered["tag_cloud"] and "font-size:" in rendered["tag_cloud"])
check("calendar renders HTML grid", "py-calendar" in rendered["calendar"])
check("image widget renders safe URL & blocks javascript:", "/py-content/uploads/b.png" in rendered["image"] and "javascript:" not in rendered["image_xss"])

r_wpage = req("GET", "/py-admin/widgets.py", cookie=a_tok)
check("widgets.py UI lists all built-in widget types",
      r_wpage.status == 200 and "Recent Posts" in r_wpage.body and "Tag Cloud" in r_wpage.body and "Calendar" in r_wpage.body)

# ── 2. Nested Menus & Quick Add ───────────────────────────────────────────────
section("2. Nested menus, cycle guard & Quick Add picker")
tree = build_menu_tree([
    {"id": "home", "label": "Home", "url": "/"},
    {"id": "docs", "label": "Docs", "url": "/docs", "parent": "home"},
    {"id": "cyc_a", "label": "A", "url": "/a", "parent": "cyc_b"},
    {"id": "cyc_b", "label": "B", "url": "/b", "parent": "cyc_a"},
])
check("build_menu_tree nests child & breaks cycles safely",
      len(tree[0]["children"]) == 1 and tree[0]["children"][0]["id"] == "docs"
      and any(n["id"] == "cyc_a" for n in tree))

r_menu_get = req("GET", "/py-admin/nav-menus.py", cookie=a_tok)
check("nav-menus.py renders Quick Add for pages, posts & categories",
      r_menu_get.status == 200 and "About Us" in r_menu_get.body and "Guides" in r_menu_get.body)

r_menu_save = req("POST", "/py-admin/nav-menus.py", form_pairs=[
    ("_csrf", a_csrf),
    ("m_primary_0_id", "home"), ("m_primary_0_label", "Home"), ("m_primary_0_url", "/"), ("m_primary_0_parent", ""), ("m_primary_0_order", "1"),
    ("m_primary_1_id", "about"), ("m_primary_1_label", "About"), ("m_primary_1_url", "/pages/about-us"), ("m_primary_1_parent", "home"), ("m_primary_1_order", "2"),
], cookie=a_tok)
check("nav-menus.py saves nested menu items", r_menu_save.status == 302)

r_home = req("GET", "/")
check("public home renders nested <ul class='sub-menu'>",
      r_home.status == 200 and 'class="sub-menu"' in r_home.body and "/pages/about-us" in r_home.body)

# ── 3. Customizer Changesets ──────────────────────────────────────────────────
section("3. Customizer changesets (draft, schedule, publish, discard)")
live_name_before = Setting.get_value("site_name", "PyServer")
r_draft = req("POST", "/py-admin/customize.py", form_pairs=[
    ("_csrf", a_csrf),
    ("changeset_status", "draft"),
    ("site_name", "Draft Brand"),
    ("cz_accent", "#e11d48"),
], cookie=a_tok)
draft_data = json.loads(r_draft.body)
cs_uuid = draft_data["changeset"]["uuid"]
check("draft changeset saved without mutating live site_name",
      r_draft.status == 200 and draft_data["ok"] is True
      and Setting.get_value("site_name") == live_name_before)

r_cs_list = req("GET", "/py-admin/customize-changesets.json?status=draft", cookie=a_tok)
check("customize-changesets.json lists draft changeset",
      r_cs_list.status == 200 and any(c["uuid"] == cs_uuid for c in json.loads(r_cs_list.body)["data"]))

# Preview draft as admin vs anon.
r_prev_admin = req("GET", f"/?changeset_uuid={cs_uuid}", cookie=a_tok)
r_prev_anon = req("GET", f"/?changeset_uuid={cs_uuid}")
check("admin sees draft changeset live; anon sees published site",
      "#e11d48" in r_prev_admin.body and "#e11d48" not in r_prev_anon.body)

# Publish draft.
r_pub = req("POST", "/py-admin/customize.py", form_pairs=[("_csrf", a_csrf), ("changeset_uuid", cs_uuid)], cookie=a_tok)
check("publishing changeset updates live settings",
      r_pub.status == 200 and Setting.get_value("site_name") == "Draft Brand" and Setting.get_value("cz_accent") == "#e11d48")

# Scheduled changeset.
r_sched = req("POST", "/py-admin/customize.py", form_pairs=[
    ("_csrf", a_csrf),
    ("changeset_status", "future"),
    ("publish_at", "2020-01-01 00:00:00"),
    ("site_name", "Scheduled Brand"),
], cookie=a_tok)
sched_uuid = json.loads(r_sched.body)["changeset"]["uuid"]
pub_ids = publish_due_changesets()
check("scheduled changeset publishes when due",
      sched_uuid in pub_ids and Setting.get_value("site_name") == "Scheduled Brand")

# Discard draft.
r_disc = req("POST", "/py-admin/customize.py", form_pairs=[("_csrf", a_csrf), ("action", "discard"), ("changeset_uuid", sched_uuid)], cookie=a_tok)
check("discard deletes changeset", r_disc.status == 200 and json.loads(r_disc.body)["ok"] is True)

# ── 4. Live Inactive-Theme Preview ────────────────────────────────────────────
section("4. Live inactive-theme preview (no global theme switch)")
active_before = _app.loader.active.slug
other = "minimal" if active_before != "minimal" else "default"
r_themes = req("GET", "/py-admin/themes.py", cookie=a_tok)
check("themes.py links Live Preview for inactive theme",
      r_themes.status == 200 and f"/py-admin/customize.py?theme={other}" in r_themes.body)

r_tp_admin = req("GET", f"/?preview_theme={other}", cookie=a_tok)
r_tp_editor = req("GET", f"/?preview_theme={other}", cookie=e_tok)
check("admin previews inactive theme without changing live active theme",
      r_tp_admin.status == 200
      and _app.loader.active.slug == active_before
      and r_tp_admin.body != r_tp_editor.body)

# ── Summary ───────────────────────────────────────────────────────────────────
print()
if _failures:
    print(f"\033[91m  {len(_failures)} smoke check(s) FAILED:\033[0m")
    for name in _failures:
        print(f"    • {name}")
    sys.exit(1)
print("\033[92m  All Phase 3.5 smoke checks passed.\033[0m\n")
