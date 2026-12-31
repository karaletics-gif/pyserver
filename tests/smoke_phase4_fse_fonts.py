"""
tests/smoke_phase4_fse_fonts.py – End-to-end smoke tests for Phase 4.2:
theme.json design tokens, style variations, Global Styles (+ revisions & CSS),
FSE Templates & Template Parts, Font Library (@font-face & uploads), Site Editor UI,
and /wp-json/wp/v2/* FSE endpoints.

Run: python tests/smoke_phase4_fse_fonts.py
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlencode

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DB_PATH"] = ":memory:"

import app as _app
from blocks.global_styles import (
    generate_font_face_css,
    install_font_file,
    list_style_variations,
    load_theme_json,
)
from cms.users.model import User
from core import config
from core.request import Request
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

# ── 1. theme.json & Style Variations ──────────────────────────────────────────
section("1. theme.json & style variations")
with tempfile.TemporaryDirectory() as td:
    (Path(td) / "theme.json").write_text(json.dumps({
        "settings": {"layout": {"contentSize": "820px"}},
    }), encoding="utf-8")
    sdir = Path(td) / "styles"
    sdir.mkdir()
    (sdir / "dark.json").write_text(json.dumps({"title": "Dark Mode", "styles": {}}), encoding="utf-8")
    merged = load_theme_json(td)
    vars_list = list_style_variations(td)
    check("theme.json deep-merges over defaults",
          merged["settings"]["layout"]["contentSize"] == "820px"
          and merged["settings"]["layout"]["wideSize"] == "1120px")
    check("styles/*.json variations discovered",
          len(vars_list) == 1 and vars_list[0]["title"] == "Dark Mode")

# ── 2. Global Styles, Revisions & Head CSS Injection ──────────────────────────
section("2. Global Styles, revisions & <style id='py-global-styles'>")
r_gs1 = req("PUT", "/wp-json/wp/v2/global-styles", {
    "settings": {"color": {"palette": [{"slug": "brand", "color": "#0ea5e9", "name": "Brand"}]}},
    "styles": {"elements": {"button": {"borderRadius": "12px"}}},
}, token=a_tok)
r_gs2 = req("PATCH", "/wp-json/wp/v2/global-styles", {
    "settings": {"color": {"palette": [{"slug": "brand", "color": "#10b981", "name": "Brand"}]}},
    "styles": {"elements": {"button": {"borderRadius": "16px"}}},
}, token=a_tok)
check("PUT/PATCH /wp-json/wp/v2/global-styles saves revisions",
      r_gs1.status == 200 and r_gs2.status == 200 and json.loads(r_gs2.body)["data"]["revision"] == 2)

r_revs = req("GET", "/wp-json/wp/v2/global-styles/revisions", token=a_tok)
check("GET /wp-json/wp/v2/global-styles/revisions returns 2 revisions",
      r_revs.status == 200 and len(json.loads(r_revs.body)["data"]) == 2)

r_home = req("GET", "/")
check("public page injects #py-global-styles tokens & form styling",
      r_home.status == 200
      and 'id="py-global-styles"' in r_home.body
      and "--wp--preset--color--brand:#10b981" in r_home.body
      and "border-radius:16px" in r_home.body)

# ── 3. FSE Templates & Template Parts ─────────────────────────────────────────
section("3. FSE templates & template parts")
r_tpls = req("GET", "/wp-json/wp/v2/templates")
check("GET /wp-json/wp/v2/templates returns starter theme templates",
      r_tpls.status == 200 and any(t["slug"] == "single" for t in json.loads(r_tpls.body)["data"]))

r_tp = req("POST", "/wp-json/wp/v2/template-parts", {
    "slug": "announcement",
    "title": "Announcement Bar",
    "area": "header",
    "content": "<!-- wp:paragraph --><p>Launch week!</p><!-- /wp:paragraph -->",
}, token=a_tok)
check("POST /wp-json/wp/v2/template-parts creates custom part",
      r_tp.status == 201 and json.loads(r_tp.body)["data"]["area"] == "header")

# ── 4. Font Library (@font-face & safe uploads) ───────────────────────────────
section("4. Font Library (@font-face CSS & upload guard)")
with tempfile.TemporaryDirectory() as td:
    old_upload = config.UPLOAD_DIR
    config.UPLOAD_DIR = Path(td)
    try:
        fam = install_font_file("Inter-Regular.woff2", b"wOF2FAKEFONTBYTES", family_name="Inter", user_id=admin.id)
        fcss = generate_font_face_css()
        bad_rejected = False
        try:
            install_font_file("evil.exe", b"MZ", family_name="Bad", user_id=admin.id)
        except ValueError:
            bad_rejected = True
        check("install_font_file saves .woff2 & generates @font-face CSS",
              fam["name"] == "Inter" and 'font-family:"Inter"' in fcss and "woff2" in fcss)
        check("install_font_file rejects non-font extensions", bad_rejected)
    finally:
        config.UPLOAD_DIR = old_upload

r_fonts = req("GET", "/wp-json/wp/v2/font-families")
f_id = json.loads(r_fonts.body)["data"][0]["id"]
check("GET /wp-json/wp/v2/font-families lists installed font", r_fonts.status == 200 and f_id > 0)
r_fdel = req("DELETE", f"/wp-json/wp/v2/font-families/{f_id}", token=a_tok)
check("DELETE /wp-json/wp/v2/font-families/<id> removes font", r_fdel.status == 200)

# ── 5. Site Editor Admin UI & RBAC ────────────────────────────────────────────
section("5. Site Editor UI (/py-admin/site-editor.py)")
check("editor blocked from site-editor.py (403)", req("GET", "/py-admin/site-editor.py", cookie=e_tok).status == 403)
for tab in ("templates", "parts", "styles", "fonts"):
    rt = req("GET", f"/py-admin/site-editor.py?tab={tab}", cookie=a_tok)
    check(f"admin loads site-editor.py?tab={tab}", rt.status == 200)

# ── Summary ───────────────────────────────────────────────────────────────────
print()
if _failures:
    print(f"\033[91m  {len(_failures)} smoke check(s) FAILED:\033[0m")
    for name in _failures:
        print(f"    • {name}")
    sys.exit(1)
print("\033[92m  All Phase 4.2 smoke checks passed.\033[0m\n")
