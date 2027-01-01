"""
tests/smoke_phase9_themes.py – Smoke tests for Phase 9.1:
  - Dedicated single.html, page.html, archive.html, and 404.html hierarchy templates
  - themes/default/theme.json v3 & bundled styles/*.json variations (Midnight, Warm Paper)
  - Site Editor applies Midnight & Warm Paper variations and updates CSS tokens on public pages
  - Both theme editor templates expose theme_head & theme_footer

Run: python tests/smoke_phase9_themes.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from urllib.parse import urlencode

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DB_PATH"] = ":memory:"

import app as _app
from blocks.csrf import csrf_token_for
from blocks.global_styles import list_style_variations, load_theme_json
from cms.content.service import create_page, create_post
from cms.taxonomy.service import create_term, set_object_terms
from cms.users.model import User
from core.request import Request
from database.orm import QuerySet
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


admin = QuerySet(User).filter(role="admin").first()
assert admin is not None
a_tok = sessions.create(user_id=admin.id, email=admin.email, role=admin.role, name=admin.name)
a_csrf = csrf_token_for(Request("GET", "/", {"Cookie": f"pysess={a_tok}"}))

cat = create_term("category", "Phase9 Guides")
post = create_post("Theme Hierarchy Post", "Testing single.html", admin.id, status="published")
set_object_terms(post.id, "category", [cat["term_id"]])
page = create_page("Theme Hierarchy Page", "Testing page.html", admin.id, status="published")


# ── 1. Dedicated Template Hierarchy Routes ────────────────────────────────────
section("1. Dedicated single.html, page.html, archive.html & 404.html")
r_single = _app.logged.dispatch(Request("GET", f"/posts/{post.slug}", {}))
check("GET /posts/<slug> renders single.html",
      r_single.status == 200 and 'data-py-template="single"' in r_single.body and "Phase9 Guides" in r_single.body)

r_page = _app.logged.dispatch(Request("GET", f"/pages/{page.slug}", {}))
check("GET /pages/<slug> renders page.html",
      r_page.status == 200 and 'data-py-template="page"' in r_page.body and "Testing page.html" in r_page.body)

r_arch = _app.logged.dispatch(Request("GET", f"/category/{cat['slug']}", {}))
check("GET /category/<slug> renders archive.html",
      r_arch.status == 200 and 'data-py-template="archive"' in r_arch.body and post.title in r_arch.body)

r_404 = _app.logged.dispatch(Request("GET", "/posts/nonexistent-phase9-slug", {}))
check("missing post returns 404 using 404.html with search form",
      r_404.status == 404 and 'data-py-template="404"' in r_404.body and 'action="/search"' in r_404.body)


# ── 2. theme.json & Starter Style Variations ──────────────────────────────────
section("2. themes/default/theme.json & Midnight / Warm Paper variations")
default_dir = Path(ROOT) / "themes" / "default"
tj = load_theme_json(default_dir)
palette = {p["slug"]: p["color"] for p in tj["settings"]["color"]["palette"]}
check("default theme.json v3 loads palette tokens",
      tj.get("version") == 3 and palette.get("primary") == "#176b58")

variations = {v["slug"]: v["title"] for v in list_style_variations(default_dir)}
check("default theme ships Midnight and Warm Paper variations",
      variations.get("midnight") == "Midnight" and variations.get("warm-paper") == "Warm Paper",
      str(variations))

r_styles = _app.logged.dispatch(Request("GET", "/py-admin/site-editor.py?tab=styles", {"Cookie": f"pysess={a_tok}"}))
check("Site Editor Styles tab lists both bundled variations",
      r_styles.status == 200 and "Midnight" in r_styles.body and "Warm Paper" in r_styles.body)

_app.logged.dispatch(Request(
    "POST", "/py-admin/site-editor.py",
    {"Content-Type": "application/x-www-form-urlencoded", "Cookie": f"pysess={a_tok}"},
    urlencode([("action", "apply_variation"), ("variation_slug", "midnight"), ("_csrf", a_csrf)]).encode(),
))
r_mid = _app.logged.dispatch(Request("GET", f"/posts/{post.slug}", {}))
check("applying Midnight outputs dark CSS tokens on single.html",
      "--wp--preset--color--base:#0f172a" in r_mid.body and "--wp--preset--color--primary:#38bdf8" in r_mid.body)

_app.logged.dispatch(Request(
    "POST", "/py-admin/site-editor.py",
    {"Content-Type": "application/x-www-form-urlencoded", "Cookie": f"pysess={a_tok}"},
    urlencode([("action", "apply_variation"), ("variation_slug", "warm-paper"), ("_csrf", a_csrf)]).encode(),
))
r_wp = _app.logged.dispatch(Request("GET", f"/posts/{post.slug}", {}))
check("applying Warm Paper outputs cream/terracotta CSS tokens",
      "--wp--preset--color--base:#fdf8f0" in r_wp.body and "--wp--preset--color--primary:#9a3412" in r_wp.body)


# ── 3. Theme Editor Hook Coverage ─────────────────────────────────────────────
section("3. theme_head / theme_footer in both bundled editor templates")
for slug in ("default", "minimal"):
    ed_txt = (Path(ROOT) / "themes" / slug / "editor.html").read_text(encoding="utf-8")
    check(f"themes/{slug}/editor.html includes theme_head & theme_footer",
          "theme_head" in ed_txt and "theme_footer" in ed_txt)


# ── Summary ───────────────────────────────────────────────────────────────────
print()
if _failures:
    print(f"\033[91m  {len(_failures)} smoke check(s) FAILED:\033[0m")
    for name in _failures:
        print(f"    • {name}")
    sys.exit(1)
print("\033[92m  All Phase 9.1 smoke checks passed.\033[0m\n")
