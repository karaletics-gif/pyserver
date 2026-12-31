"""
tests/smoke_phase7_admin_dx.py – Smoke tests for Phase 7.2:
  - Sticky Frontend Admin Bar (show_admin_bar_front) on public pages
  - /py-admin/admin-ajax.py (auth & nopriv action hooks + optional _wpnonce check)
  - /py-admin/admin-post.py (auth hook redirect + optional _wpnonce check)
  - Dashboard Widgets API (register_dashboard_widget, capability filter, collapsible cards)
  - Per-user Screen Options persisted in py_usermeta (dashboard visibility & edit_post per_page)

Run: python tests/smoke_phase7_admin_dx.py
"""

from __future__ import annotations

import json
import os
import re
import sys
from urllib.parse import urlencode

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DB_PATH"] = ":memory:"

import app as _app
from blocks.csrf import csrf_token_for
from blocks.nonces import create_nonce
from cms.content.service import create_post
from cms.users.model import User
from core.request import Request
from core.response import Response
from database.meta import delete_meta
from database.orm import QuerySet
from modules.admin.dashboard import (
    register_admin_post_action,
    register_ajax_action,
    register_dashboard_widget,
    unregister_dashboard_widget,
)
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

post = create_post("Toolbar Probe", "Hello frontend toolbar", admin.id, status="published")
for i in range(8):
    create_post(f"P72 Row {i}", "body", admin.id, status="published")


# ── 1. Frontend Admin Bar ─────────────────────────────────────────────────────
section("1. Frontend Admin Bar (show_admin_bar_front)")
r_anon = _app.logged.dispatch(Request("GET", "/", {}))
check("anonymous visitor never sees frontend Admin Bar",
      r_anon.status == 200 and 'id="py-front-adminbar"' not in r_anon.body)

r_auth = _app.logged.dispatch(Request("GET", "/", {"Cookie": f"pysess={a_tok}"}))
check("logged-in admin sees Admin Bar with Dashboard/Customize/New links",
      r_auth.status == 200
      and 'id="py-front-adminbar"' in r_auth.body
      and "/py-admin/index.py" in r_auth.body
      and "/py-admin/customize.py" in r_auth.body
      and "/posts/new" in r_auth.body)

r_single = _app.logged.dispatch(Request("GET", f"/posts/{post.slug}", {"Cookie": f"pysess={a_tok}"}))
check("single post page shows Edit Post link in Admin Bar",
      r_single.status == 200 and f"/posts/{post.slug}/edit" in r_single.body)

admin.show_admin_bar_front = 0
admin.save()
try:
    r_off = _app.logged.dispatch(Request("GET", "/", {"Cookie": f"pysess={a_tok}"}))
    check("show_admin_bar_front=0 hides frontend Admin Bar",
          r_off.status == 200 and 'id="py-front-adminbar"' not in r_off.body)
finally:
    admin.show_admin_bar_front = 1
    admin.save()


# ── 2. admin-ajax & admin-post Endpoints ──────────────────────────────────────
section("2. /py-admin/admin-ajax.py & /py-admin/admin-post.py")
register_ajax_action("p72_secret", lambda _v, req: {"who": req.user.email, "echo": req.form.get("msg", "")})
register_ajax_action("p72_ping", lambda _v, req: "pong", nopriv=True)
register_admin_post_action("p72_go", lambda _v, req: "/py-admin/index.py?from=admin_post")

r_unk = _app.logged.dispatch(Request("GET", "/py-admin/admin-ajax.py?action=no_such_action", {}))
check("unknown AJAX action returns 400", r_unk.status == 400)

r_priv_anon = _app.logged.dispatch(Request("GET", "/py-admin/admin-ajax.py?action=p72_secret", {}))
check("auth-only AJAX action blocked for anonymous visitor", r_priv_anon.status == 400)

r_pub = _app.logged.dispatch(Request("GET", "/py-admin/admin-ajax.py?action=p72_ping", {}))
check("nopriv AJAX action returns JSON pong for anonymous visitor",
      r_pub.status == 200 and json.loads(r_pub.body).get("data") == "pong")

good_nonce = create_nonce("p72_secret", user_id=admin.id, session_token=a_tok)
r_ajax_ok = _app.logged.dispatch(Request(
    "POST", "/py-admin/admin-ajax.py",
    {"Content-Type": "application/x-www-form-urlencoded", "Cookie": f"pysess={a_tok}"},
    urlencode([("action", "p72_secret"), ("msg", "hi"), ("_wpnonce", good_nonce), ("_csrf", a_csrf)]).encode(),
))
check("authenticated AJAX POST with valid _wpnonce succeeds",
      r_ajax_ok.status == 200 and json.loads(r_ajax_ok.body)["data"]["echo"] == "hi")

r_ajax_bad_n = _app.logged.dispatch(Request(
    "POST", "/py-admin/admin-ajax.py",
    {"Content-Type": "application/x-www-form-urlencoded", "Cookie": f"pysess={a_tok}"},
    urlencode([("action", "p72_secret"), ("_wpnonce", "badnonce"), ("_csrf", a_csrf)]).encode(),
))
check("AJAX POST with invalid _wpnonce returns 403", r_ajax_bad_n.status == 403)

r_ap_ok = _app.logged.dispatch(Request(
    "POST", "/py-admin/admin-post.py",
    {"Content-Type": "application/x-www-form-urlencoded", "Cookie": f"pysess={a_tok}"},
    urlencode([("action", "p72_go"), ("_csrf", a_csrf)]).encode(),
))
check("admin-post handler redirects cleanly",
      r_ap_ok.status == 302 and r_ap_ok.headers.get("Location") == "/py-admin/index.py?from=admin_post")


# ── 3. Dashboard Widgets & Screen Options ─────────────────────────────────────
section("3. Dashboard Widgets API & per-user Screen Options")
register_dashboard_widget("p72_custom", "Phase 7.2 Widget", lambda ctx: f"<p>Total={ctx['stats']['posts']}</p>", position=10)
register_dashboard_widget("p72_hidden_cap", "Forbidden Widget", lambda _ctx: "<p>Nope</p>", capability="impossible_cap")

try:
    r_dash1 = _app.logged.dispatch(Request("GET", "/py-admin/index.py", {"Cookie": f"pysess={a_tok}"}))
    check("Dashboard renders custom widget, Help tab & Screen Options panel",
          r_dash1.status == 200
          and 'data-widget-id="p72_custom"' in r_dash1.body
          and "Phase 7.2 Widget" in r_dash1.body
          and "Forbidden Widget" not in r_dash1.body
          and 'id="screen-options-wrap"' in r_dash1.body
          and 'id="help-tab-wrap"' in r_dash1.body,
          f"status={r_dash1.status}")

    r_so = _app.logged.dispatch(Request(
        "POST", "/py-admin/screen-options.py",
        {"Content-Type": "application/x-www-form-urlencoded", "Cookie": f"pysess={a_tok}"},
        urlencode([
            ("screen", "dashboard"),
            ("screen_options_present", "1"),
            ("visible_widgets", "at_a_glance"),
            ("visible_widgets", "activity"),
            ("_csrf", a_csrf),
        ]).encode(),
    ))
    r_dash2 = _app.logged.dispatch(Request("GET", "/py-admin/index.py", {"Cookie": f"pysess={a_tok}"}))
    check("Screen Options hides unchecked widgets across reload",
          r_so.status == 302
          and 'data-widget-id="at_a_glance"' in r_dash2.body
          and 'data-widget-id="p72_custom"' not in r_dash2.body
          and 'data-widget-id="recent_comments"' not in r_dash2.body)

    r_so_pp = _app.logged.dispatch(Request(
        "POST", "/py-admin/screen-options.py",
        {"Content-Type": "application/x-www-form-urlencoded", "Cookie": f"pysess={a_tok}"},
        urlencode([("screen", "edit_post"), ("per_page", "5"), ("format", "json"), ("_csrf", a_csrf)]).encode(),
    ))
    r_ed5 = _app.logged.dispatch(Request("GET", "/py-admin/edit.py", {"Cookie": f"pysess={a_tok}"}))
    rows_shown = len(re.findall(r'class="item-cb"', r_ed5.body))
    check("edit_post Screen Options per_page=5 limits SQL edit_list rows",
          r_so_pp.status == 200 and rows_shown == 5, f"rows={rows_shown}")
finally:
    unregister_dashboard_widget("p72_custom")
    unregister_dashboard_widget("p72_hidden_cap")
    delete_meta("user", admin.id, "_screen_options_dashboard")
    delete_meta("user", admin.id, "_screen_options_edit_post")


# ── Summary ───────────────────────────────────────────────────────────────────
print()
if _failures:
    print(f"\033[91m  {len(_failures)} smoke check(s) FAILED:\033[0m")
    for name in _failures:
        print(f"    • {name}")
    sys.exit(1)
print("\033[92m  All Phase 7.2 smoke checks passed.\033[0m\n")
