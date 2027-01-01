"""
tests/smoke_phase9_a11y_ux.py – Smoke tests for Phase 9.2:
  - WCAG 2.1 AA modal focus-trap helper (pyTrapFocus) & dialog ARIA semantics
    on Command Palette and Media Picker modal
  - Mobile admin sidebar drawer toggle & RTL margin-right alignment
  - Customizer selectiveRefresh() live non-CSS updates in customize.js

Run: python tests/smoke_phase9_a11y_ux.py
"""

from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DB_PATH"] = ":memory:"

import app as _app
from cms.content.service import create_page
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
auth_hdr = {"Cookie": f"pysess={a_tok}"}
page = create_page("A11y Modal Probe", "Body", admin.id, status="draft")


# ── 1. Admin Layout Focus Traps & Mobile Drawer ───────────────────────────────
section("1. Focus traps, dialog ARIA & mobile drawer controls")
r_dash = _app.logged.dispatch(Request("GET", "/py-admin/index.py", auth_hdr))
check("admin layout renders mobile drawer toggle, pyTrapFocus & ARIA landmarks",
      r_dash.status == 200
      and 'id="mobile-menu-toggle"' in r_dash.body
      and 'aria-controls="sidebar"' in r_dash.body
      and "window.pyTrapFocus" in r_dash.body
      and 'role="dialog" aria-modal="true" aria-label="Command palette"' in r_dash.body
      and 'id="py-a11y-speak"' in r_dash.body)

r_ed = _app.logged.dispatch(Request("GET", f"/py-admin/post.py?post={page.id}", auth_hdr))
check("Media Picker modal uses dialog ARIA & pyTrapFocus",
      r_ed.status == 200
      and 'id="py-media-modal" role="dialog" aria-modal="true" aria-label="Media Library"' in r_ed.body
      and 'id="py-close-media-picker"' in r_ed.body
      and "window.pyTrapFocus(modal,closeM)" in r_ed.body)


# ── 2. admin.css Mobile Drawer & RTL Alignment ────────────────────────────────
section("2. admin.css mobile drawer & RTL rules")
r_css = _app.logged.dispatch(Request("GET", "/py-admin/assets/admin.css", {}))
check("admin.css includes mobile drawer styles & fixed 160px RTL margin",
      r_css.status == 200
      and "#mobile-menu-toggle" in r_css.body
      and "body.nav-open #sidebar" in r_css.body
      and "[dir=\"rtl\"] #content-wrap { margin-left: 0; margin-right: 160px; }" in r_css.body)


# ── 3. Customizer Selective Refresh JS ────────────────────────────────────────
section("3. Customizer selectiveRefresh() non-CSS preview updates")
r_js = _app.logged.dispatch(Request("GET", "/py-admin/assets/customize.js", {}))
check("customize.js includes selectiveRefresh() for title/tagline/header/copyright/logo",
      r_js.status == 200
      and "function selectiveRefresh()" in r_js.body
      and 'fd.get("site_name")' in r_js.body
      and 'fd.get("site_tagline")' in r_js.body
      and 'fd.get("cz_header_text")' in r_js.body
      and 'fd.get("cz_copyright")' in r_js.body
      and 'fd.get("cz_header_logo")' in r_js.body)


# ── Summary ───────────────────────────────────────────────────────────────────
print()
if _failures:
    print(f"\033[91m  {len(_failures)} smoke check(s) FAILED:\033[0m")
    for name in _failures:
        print(f"    • {name}")
    sys.exit(1)
print("\033[92m  All Phase 9.2 smoke checks passed.\033[0m\n")
