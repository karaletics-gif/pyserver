"""
tests/smoke_phase8_fse_frontend.py – Smoke tests for Phase 8.2:
  - Customized wp_template / wp_template_part DB overrides render on public routes
    via do_blocks() (core/template-part, core/post-title, core/post-content)
  - Self-referencing wp_template_part cycle guard prevents infinite recursion
  - Resetting a custom template/part in Site Editor restores classic theme .html fallback
  - Theme styles/*.json variation Apply button updates Global Styles & public CSS tokens

Run: python tests/smoke_phase8_fse_frontend.py
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path
from urllib.parse import urlencode

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DB_PATH"] = ":memory:"

import app as _app
from blocks.csrf import csrf_token_for
from blocks.global_styles import delete_fse_item, get_global_styles_revisions, save_fse_item
from blocks.registry import do_blocks
from cms.content.service import create_post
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

def _se_post(fields: list[tuple[str, str]]):
    return _app.logged.dispatch(Request(
        "POST", "/py-admin/site-editor.py",
        {"Content-Type": "application/x-www-form-urlencoded", "Cookie": f"pysess={a_tok}"},
        urlencode(fields + [("_csrf", a_csrf)]).encode(),
    ))

post = create_post("FSE Live Post", "Hello **FSE** world!", admin.id, status="published")


# ── 1. Classic Fallback Without DB Override ───────────────────────────────────
section("1. Classic theme fallback when no DB wp_template exists")
r_base = _app.logged.dispatch(Request("GET", f"/posts/{post.slug}", {}))
check("default post route uses classic theme HTML (not wp-fse-template)",
      r_base.status == 200 and "wp-fse-template" not in r_base.body)


# ── 2. Custom wp_template & wp_template_part Frontend Rendering ───────────────
section("2. Custom wp_template & wp_template_part render on public route")
try:
    r_part = _se_post([
        ("action", "save_part"), ("slug", "header"), ("title", "Custom FSE Header"),
        ("area", "header"), ("content", '<!-- wp:paragraph --><p>FSE-CUSTOM-HDR</p><!-- /wp:paragraph -->'),
    ])
    r_tpl = _se_post([
        ("action", "save_template"), ("slug", "single"), ("title", "Custom Single"),
        ("content", (
            '<!-- wp:template-part {"slug":"header","area":"header"} /-->'
            '<!-- wp:post-title {"level":1} /-->'
            '<!-- wp:post-content /-->'
        )),
    ])
    check("Site Editor saves custom template part & single template",
          r_part.status == 200 and r_tpl.status == 200)

    r_pub = _app.logged.dispatch(Request("GET", f"/posts/{post.slug}", {"Cookie": f"pysess={a_tok}"}))
    check("GET /posts/<slug> renders custom FSE template, part, title, content & admin bar",
          r_pub.status == 200
          and "wp-fse-template wp-template-single" in r_pub.body
          and "FSE-CUSTOM-HDR" in r_pub.body
          and 'class="wp-block-post-title">FSE Live Post</h1>' in r_pub.body
          and 'class="wp-block-post-content">' in r_pub.body
          and 'id="py-global-styles"' in r_pub.body
          and 'id="py-front-adminbar"' in r_pub.body)

    # Reset buttons revert to theme default
    r_rt = _se_post([("action", "reset_template"), ("slug", "single")])
    r_rp = _se_post([("action", "reset_part"), ("slug", "header")])
    r_after = _app.logged.dispatch(Request("GET", f"/posts/{post.slug}", {}))
    check("reset_template / reset_part restores classic theme HTML fallback",
          r_rt.status == 200 and r_rp.status == 200
          and "wp-fse-template" not in r_after.body
          and "FSE-CUSTOM-HDR" not in r_after.body)
finally:
    delete_fse_item("wp_template", "single")
    delete_fse_item("wp_template_part", "header")


# ── 3. Cycle Guard for core/template-part ─────────────────────────────────────
section("3. Self-referencing wp_template_part cycle guard")
try:
    save_fse_item(
        "wp_template_part", "p82-loop", "Loop Part",
        '<!-- wp:paragraph --><p>LoopOnce</p><!-- /wp:paragraph --><!-- wp:template-part {"slug":"p82-loop"} /-->',
        user_id=admin.id, area="sidebar",
    )
    out = do_blocks('<!-- wp:template-part {"slug":"p82-loop"} /-->', context={})
    check("self-referencing template part terminates after 1 render",
          out.count("LoopOnce") == 1, out)
finally:
    delete_fse_item("wp_template_part", "p82-loop")


# ── 4. Apply Style Variation UI ───────────────────────────────────────────────
section("4. Apply Style Variation UI & Global Styles CSS")
styles_dir = Path(ROOT) / "themes" / "default" / "styles"
existed_dir = styles_dir.exists()
var_file = styles_dir / "p82-ocean.json"
try:
    styles_dir.mkdir(parents=True, exist_ok=True)
    var_file.write_text(json.dumps({
        "title": "Ocean Probe",
        "settings": {
            "color": {
                "palette": [{"slug": "primary", "color": "#0055aa", "name": "Ocean Blue"}]
            }
        },
    }), encoding="utf-8")

    r_st_get = _app.logged.dispatch(Request("GET", "/py-admin/site-editor.py?tab=styles", {"Cookie": f"pysess={a_tok}"}))
    check("Site Editor Styles tab lists variation with Apply button",
          r_st_get.status == 200 and "Ocean Probe" in r_st_get.body and 'value="apply_variation"' in r_st_get.body)

    r_apply = _se_post([("action", "apply_variation"), ("variation_slug", "p82-ocean")])
    r_home = _app.logged.dispatch(Request("GET", "/", {}))
    revs = get_global_styles_revisions()
    check("apply_variation persists Global Styles revision & emits CSS token on /",
          r_apply.status == 200
          and "--wp--preset--color--primary:#0055aa" in r_home.body
          and any("Ocean Probe" in (r.get("note") or "") for r in revs))
finally:
    if var_file.exists():
        var_file.unlink()
    if not existed_dir and styles_dir.exists():
        shutil.rmtree(styles_dir, ignore_errors=True)


# ── Summary ───────────────────────────────────────────────────────────────────
print()
if _failures:
    print(f"\033[91m  {len(_failures)} smoke check(s) FAILED:\033[0m")
    for name in _failures:
        print(f"    • {name}")
    sys.exit(1)
print("\033[92m  All Phase 8.2 smoke checks passed.\033[0m\n")
