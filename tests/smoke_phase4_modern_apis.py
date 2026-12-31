"""
tests/smoke_phase4_modern_apis.py – End-to-end smoke tests for Phase 4.3:
HTMLTagProcessor, Script Modules/Import Maps, Interactivity API SSR directives,
Block Bindings, SVG Icon API, Editorial Notes & Emoji Reactions, Command Palette,
and /random/ endpoint.

Run: python tests/smoke_phase4_modern_apis.py
"""

from __future__ import annotations

import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DB_PATH"] = ":memory:"

import app as _app
from blocks.html_processor import HTMLTagProcessor
from blocks.icons import get_icon_svg, list_icons, register_icon
from blocks.interactivity import (
    enqueue_script_module,
    interactivity_state,
    process_interactivity_directives,
    register_script_module,
    render_import_map,
    render_interactivity_state,
    reset_interactivity_state,
)
from blocks.registry import do_blocks
from cms.content.service import create_page, create_post
from cms.taxonomy.service import create_term, set_object_terms
from cms.users.model import User
from core.request import Request
from database.meta import update_meta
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


def req(method: str, path: str, payload=None, cookie: str = "", token: str = ""):
    hdrs = {}
    body = b""
    if payload is not None:
        body = json.dumps(payload).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    if cookie:
        hdrs["Cookie"] = f"pysess={cookie}"
    if token:
        hdrs["X-Session-Token"] = token
    return _app.logged.dispatch(Request(method, path, hdrs, body))


admin = User.objects.get(email="alice@example.com")
editor = User.objects.get(email="bob@example.com")
a_tok = sessions.create(user_id=admin.id, email=admin.email, role=admin.role, name=admin.name)
e_tok = sessions.create(user_id=editor.id, email=editor.email, role=editor.role, name=editor.name)

# ── 1. HTMLTagProcessor ───────────────────────────────────────────────────────
section("1. HTMLTagProcessor streaming tag mutations")
html = '<!-- <img src="fake"> --><div class="card"><img src="/a.png" alt="Old"><p>Hi</p></div>'
proc = HTMLTagProcessor(html)
found = proc.next_tag({"tag_name": "img"})
proc.set_attribute("loading", "lazy")
proc.add_class("responsive")
proc.remove_attribute("alt")
updated = proc.get_updated_html()
check("HTMLTagProcessor skips comments & updates tag attrs/classes",
      found and 'loading="lazy"' in updated and 'class="responsive"' in updated
      and "alt=" not in updated and '<!-- <img src="fake"> -->' in updated, updated)

# ── 2. Script Modules, Import Maps & Interactivity API ────────────────────────
section("2. Script Modules, Import Maps & Interactivity SSR")
register_script_module("@pyserver/counter", "/static/counter.js", ver="1.0")
enqueue_script_module("@pyserver/counter")
imap = render_import_map()
check("render_import_map outputs importmap & module tag",
      '<script type="importmap">' in imap and '@pyserver/counter' in imap and '<script type="module"' in imap)

reset_interactivity_state()
interactivity_state("demo/panel", {"hidden": True, "open": True})
hydrated = process_interactivity_directives(
    '<div data-wp-interactive="demo/panel" data-wp-class--is-open="open" data-wp-bind--hidden="hidden">X</div>'
)
state_tag = render_interactivity_state()
check("Interactivity SSR hydrates data-wp-class & data-wp-bind",
      'class="is-open"' in hydrated and " hidden>" in hydrated and "demo/panel" in state_tag, hydrated)

# ── 3. Block Bindings API ─────────────────────────────────────────────────────
section("3. Block Bindings (core/post-meta & core/site-option)")
po = create_post("Bound Post", "<p>Body</p>", admin.id, status="published", slug="bound-post")
update_meta("post", po.id, "subtitle", "Dynamic Subhead")
bound_markup = '<!-- wp:paragraph {"metadata":{"bindings":{"content":{"source":"core/post-meta","args":{"key":"subtitle"}}}}} --><p>Fallback</p><!-- /wp:paragraph -->'
bound_out = do_blocks(bound_markup, context={"post": po})
check("core/post-meta binding injects custom field into paragraph", "Dynamic Subhead" in bound_out, bound_out)

# ── 4. Native SVG Icon API & Command Palette ──────────────────────────────────
section("4. SVG Icons & Command Palette (Ctrl+K)")
register_icon("custom-dot", '<circle cx="12" cy="12" r="6"/>')
check("SVG Icon registry returns accessible inline SVG",
      len(list_icons()) >= 12 and 'aria-hidden="true"' in get_icon_svg("custom-dot"))
r_icons = req("GET", "/api/icons")
check("GET /api/icons returns SVG map", r_icons.status == 200 and "dashboard" in json.loads(r_icons.body)["data"])

r_cmd_a = req("GET", "/api/commands", token=a_tok)
r_cmd_e = req("GET", "/api/commands", token=e_tok)
check("GET /api/commands filters commands by role capability",
      r_cmd_a.status == 200 and any(c["id"] == "audit-log" for c in json.loads(r_cmd_a.body)["data"])
      and not any(c["id"] == "audit-log" for c in json.loads(r_cmd_e.body)["data"]))
r_adm = req("GET", "/py-admin/index.py", cookie=a_tok)
check("admin layout embeds Ctrl+K Command Palette modal", "py-cmd-palette" in r_adm.body)

# ── 5. Editorial Notes & Emoji Reactions ──────────────────────────────────────
section("5. Editorial Notes & emoji reactions")
r_nadd = req("POST", f"/api/posts/{po.id}/notes", {"text": "Tighten intro", "block_id": "b1"}, token=a_tok)
nid = json.loads(r_nadd.body)["data"]["id"]
r_nreact = req("POST", f"/api/posts/{po.id}/notes/{nid}/react", {"emoji": "👍"}, token=e_tok)
r_nres = req("PATCH", f"/api/posts/{po.id}/notes/{nid}", {"resolved": True}, token=a_tok)
note_after = json.loads(r_nres.body)["data"]
check("notes create, react & resolve work via REST API",
      r_nadd.status == 201 and r_nreact.status == 200 and note_after["resolved"] is True and "👍" in note_after["reactions"])
r_ndel = req("DELETE", f"/api/posts/{po.id}/notes/{nid}", token=a_tok)
check("notes delete removes note", r_ndel.status == 200)

# ── 6. Random Content Redirect (/random/) ─────────────────────────────────────
section("6. /random/ redirect endpoint")
cat = create_term("category", "RandCat")
p_rand = create_post("Random Target", "<p>Hi</p>", admin.id, status="published", slug="random-target")
set_object_terms(p_rand.id, "category", [cat["term_id"]])
r_rnd = req("GET", "/random/?category=randcat")
check("/random/?category=randcat redirects 302 to matching post",
      r_rnd.status == 302 and r_rnd.headers.get("Location") == "/posts/random-target")
create_page("Random Page", "<p>Pg</p>", admin.id, status="published", slug="random-page")
r_rnd_pg = req("GET", "/random/?type=page")
check("/random/?type=page redirects to a page", r_rnd_pg.status == 302 and r_rnd_pg.headers.get("Location", "").startswith("/pages/"))

# ── Summary ───────────────────────────────────────────────────────────────────
print()
if _failures:
    print(f"\033[91m  {len(_failures)} smoke check(s) FAILED:\033[0m")
    for name in _failures:
        print(f"    • {name}")
    sys.exit(1)
print("\033[92m  All Phase 4.3 smoke checks passed.\033[0m\n")
