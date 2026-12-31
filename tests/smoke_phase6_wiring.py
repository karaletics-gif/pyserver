"""
tests/smoke_phase6_wiring.py – Smoke tests for Phase 6.3 (Integration Wiring & Discovery):
  - cron.publish_changesets registered and auto-publishes due future changesets
  - ThemeLoader.activate() auto-loads patterns/*.json into block_registry
  - find_tag_close() & appearance._html_filter ignore fake </head>/</body> in comments/scripts/styles
  - Admin sidebar renders accessible SVG icons from blocks/icons.py
  - Interactivity API (import map, state JSON, SSR directives) wired via core filters
    and survives ThemeLoader.switch()
  - /wp-json/ discovery index dynamically lists Phase 4 & direct /wp-json/* routes

Run: python tests/smoke_phase6_wiring.py
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DB_PATH"] = ":memory:"

import app as _app
from blocks import cron
from blocks.html_processor import find_tag_close
from blocks.interactivity import (
    _enqueued_modules,
    _script_modules,
    enqueue_script_module,
    interactivity_state,
    register_script_module,
    reset_interactivity_state,
)
from blocks.registry import block_registry
from blocks.theme_loader import ThemeLoader
from cms.settings.model import Setting
from cms.users.model import User
from cookie.hooks import HookRegistry, hooks
from core.request import Request
from database.orm import QuerySet
from modules.admin import appearance, customizer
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


def dispatch(method: str, path: str, headers: dict | None = None):
    return _app.logged.dispatch(Request(method, path, headers or {}))


# ── 1. Cron Wiring for Scheduled Changesets ───────────────────────────────────
section("1. cron.publish_changesets wiring")
cron.ensure_default_events()
check("ensure_default_events schedules cron.publish_changesets",
      cron.next_scheduled("cron.publish_changesets") is not None)

prev_tagline = Setting.get_value("site_tagline", "")
cs, errs = customizer.save_changeset(
    {"site_tagline": "Published By Cron"},
    status="future",
    publish_at="2020-01-01 00:00:00",
)
check("created due future changeset", cs is not None and not errs, str(errs))
if cs is not None:
    cron.clear_scheduled_hook("cron.publish_changesets")
    cron.schedule_event(int(time.time()) - 10, "minutely", "cron.publish_changesets")
    executed = cron.run_due_events(now=int(time.time()))
    updated = customizer.get_changeset(cs["uuid"])
    check("run_due_events executes cron.publish_changesets & applies setting",
          "cron.publish_changesets" in executed
          and updated is not None
          and updated.get("status") == "published"
          and Setting.get_value("site_tagline") == "Published By Cron",
          f"executed={executed} status={updated.get('status') if updated else None}")
    customizer.delete_changeset(cs["uuid"])
Setting.set_value("site_tagline", prev_tagline)


# ── 2. ThemeLoader.activate() Auto-Loads patterns/*.json ──────────────────────
section("2. ThemeLoader.activate() auto-loads theme patterns")
pat_name = "pattheme/hero-banner"
try:
    with tempfile.TemporaryDirectory() as td:
        tdir = Path(td) / "pattheme"
        (tdir / "patterns").mkdir(parents=True)
        (tdir / "theme.py").write_text('THEME_NAME = "Pattern Theme"\n', encoding="utf-8")
        (tdir / "index.html").write_text("<html><body>hi</body></html>", encoding="utf-8")
        (tdir / "patterns" / "hero.json").write_text(json.dumps({
            "name": pat_name,
            "title": "Hero Banner",
            "content": "<!-- wp:paragraph --><p>Hero</p><!-- /wp:paragraph -->",
            "categories": ["theme"],
        }), encoding="utf-8")
        tl = ThemeLoader(td, hooks=HookRegistry())
        tl.activate("pattheme")
        names = {p["name"] for p in block_registry.list_patterns()}
        check("activate() loads patterns/*.json into block_registry",
              pat_name in names, f"found={pat_name in names}")
finally:
    block_registry._patterns.pop(pat_name, None)


# ── 3. Safe Tag-Aware HTML Injection ──────────────────────────────────────────
section("3. find_tag_close() & appearance._html_filter safety")
tricky_html = (
    "<!-- fake </head> comment -->"
    "<html><head><title>Test</title>"
    '<script>var x = "</head></body>";</script>'
    "<style>/* </head> */ body { color: #000; }</style>"
    "</HEAD >"
    "<body><!-- fake </body> --><script>var y = '</body>';</script><p>ok</p></body></html>"
)
real_head_pos = tricky_html.index("</HEAD >")
real_body_pos = tricky_html.rindex("</body>")
check("find_tag_close ignores </head> in comment/script/style",
      find_tag_close(tricky_html, "head") == real_head_pos)
check("find_tag_close(last=True) ignores </body> in comment/script",
      find_tag_close(tricky_html, "body", last=True) == real_body_pos)

prev_css = Setting.get_value("cz_custom_css", "")
prev_widgets = Setting.get_value("widgets", "{}")
try:
    Setting.set_value("cz_custom_css", ".p63-probe{color:#123}")
    Setting.set_value("widgets", json.dumps({"footer": [{"type": "text", "title": "Foot", "content": "Hello"}]}))
    filtered = appearance._html_filter(tricky_html)
    style_idx = filtered.find('id="py-customizer"')
    head_close_idx = find_tag_close(filtered, "head")
    comment_end_idx = filtered.index("-->")
    widget_idx = filtered.find('data-py-widget-area="footer"')
    script_y_end = filtered.index("var y = '</body>';</script>") + len("var y = '</body>';</script>")
    check("_html_filter injects head CSS outside comments/scripts",
          style_idx > comment_end_idx and style_idx < head_close_idx)
    check("_html_filter injects footer widgets before real </body>",
          widget_idx > script_y_end and widget_idx < find_tag_close(filtered, "body", last=True))
finally:
    Setting.set_value("cz_custom_css", prev_css)
    Setting.set_value("widgets", prev_widgets)


# ── 4. Admin Sidebar SVG Icons ────────────────────────────────────────────────
section("4. Admin sidebar inline SVG icons")
admin = QuerySet(User).filter(role="admin").first()
assert admin is not None, "Seeded admin user required"
a_tok = sessions.create(user_id=admin.id, email=admin.email, role=admin.role, name=admin.name)
r_dash = dispatch("GET", "/py-admin/index.py", {"Cookie": f"pysess={a_tok}"})
check("GET /py-admin/index.py renders accessible inline SVG sidebar icons",
      r_dash.status == 200
      and '<svg class="py-icon"' in r_dash.body
      and 'aria-hidden="true"' in r_dash.body,
      f"status={r_dash.status}")


# ── 5. Interactivity API & Import Maps Core Filters ───────────────────────────
section("5. Interactivity API wired via core filters")
try:
    register_script_module("p63/demo", "/static/demo.js", ver="1.0")
    enqueue_script_module("p63/demo")
    interactivity_state("p63", {"active": True, "label": "Hydrated"})

    # Switch themes to verify core filters survive ThemeLoader.switch()
    _app.loader.switch("minimal")
    _app.loader.switch("default")

    r_home = dispatch("GET", "/")
    check("GET / emits importmap, enqueued module script & interactivity state",
          r_home.status == 200
          and '<script type="importmap">' in r_home.body
          and 'p63/demo' in r_home.body
          and '/static/demo.js?ver=1.0' in r_home.body
          and 'id="wp-script-module-data-interactivity"' in r_home.body
          and '"Hydrated"' in r_home.body,
          f"status={r_home.status}")

    raw_frag = '<div data-wp-interactive="p63" data-wp-class--is-on="active" data-wp-bind--data-label="label">ok</div>'
    hydrated = hooks.apply_filters("theme.html", raw_frag)
    check("theme.html core filter hydrates data-wp-* directives after theme switch",
          'class="is-on"' in hydrated and 'data-label="Hydrated"' in hydrated,
          hydrated)
finally:
    _script_modules.pop("p63/demo", None)
    _enqueued_modules.discard("p63/demo")
    reset_interactivity_state()


# ── 6. Dynamic /wp-json/ Discovery Index ──────────────────────────────────────
section("6. Dynamic /wp-json/ discovery index")
r_disc = dispatch("GET", "/wp-json/")
disc = json.loads(r_disc.body)
routes = disc.get("routes", {})
namespaces = disc.get("namespaces", [])
required_routes = (
    "/wp/v2/posts",
    "/wp/v2/blocks",
    "/wp/v2/block-types",
    "/wp/v2/block-patterns/patterns",
    "/wp/v2/block-patterns/categories",
    "/wp/v2/templates",
    "/wp/v2/template-parts",
    "/wp/v2/global-styles",
    "/wp/v2/font-families",
    "/wp/v2/icons",
    "/wp/v2/commands",
    "/wp/v2/posts/<post_id>/notes",
    "/wp/v2/connectors",
    "/wp/v2/links",
    "/wp-abilities/v1/abilities",
    "/wp-abilities/v1/mcp-tools",
    "/wp-site-health/v1/tests",
)
missing = [rt for rt in required_routes if rt not in routes]
check("/wp-json/ includes wp/v2, wp-abilities/v1, wp-site-health/v1 & pyserver/v1",
      r_disc.status == 200
      and {"wp/v2", "wp-abilities/v1", "wp-site-health/v1", "pyserver/v1"}.issubset(set(namespaces)),
      str(namespaces))
check("/wp-json/ dynamically lists all Phase 4 & extension routes",
      not missing, f"missing={missing}")
check("/wp-json/ excludes catch-all proxy pattern",
      not any("<path:" in k for k in routes))


# ── Summary ───────────────────────────────────────────────────────────────────
print()
if _failures:
    print(f"\033[91m  {len(_failures)} smoke check(s) FAILED:\033[0m")
    for name in _failures:
        print(f"    • {name}")
    sys.exit(1)
print("\033[92m  All Phase 6.3 smoke checks passed.\033[0m\n")
