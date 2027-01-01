"""
tests/smoke_phase8_editor_ux.py – Smoke tests for Phase 8.1:
  - Editorial Notes panel (server-rendered & API round-trip with X-CSRF-Token)
    in /posts/<slug>/edit (both default & minimal themes) and /py-admin/post.py
  - Client-side autosave timer markup, restore banner, XSS-safe JSON escaping,
    and page autosave support via /posts/<slug>/autosave
  - Private notes never leak onto public post pages

Run: python tests/smoke_phase8_editor_ux.py
"""

from __future__ import annotations

import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DB_PATH"] = ":memory:"

import app as _app
from blocks.csrf import csrf_token_for
from cms.content.service import create_page, create_post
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
auth_hdr = {"Cookie": f"pysess={a_tok}"}
json_hdr = {"Cookie": f"pysess={a_tok}", "Content-Type": "application/json", "X-CSRF-Token": a_csrf}

post = create_post("Editor UX Probe", "Original body", admin.id, status="published")
page = create_page("Page UX Probe", "Original page body", admin.id, status="draft")


# ── 1. Autosave Timer & Restore Banner (Post + Page) ──────────────────────────
section("1. Autosave timer & restore banner")
r_ed0 = _app.logged.dispatch(Request("GET", f"/posts/{post.slug}/edit", auth_hdr))
check("post editor renders autosave status & notes panel without stale banner",
      r_ed0.status == 200
      and 'id="py-autosave-status"' in r_ed0.body
      and 'id="py-notes-panel"' in r_ed0.body
      and 'id="py-autosave-banner"' not in r_ed0.body)

r_as = _app.logged.dispatch(Request(
    "POST", f"/posts/{post.slug}/autosave", json_hdr,
    json.dumps({"title": "Recovered Title", "body": "Draft </script><script>x</script>", "excerpt": "exc"}).encode(),
))
check("POST /posts/<slug>/autosave saves snapshot",
      r_as.status == 200 and json.loads(r_as.body).get("ok") is True)

r_ed1 = _app.logged.dispatch(Request("GET", f"/posts/{post.slug}/edit", auth_hdr))
check("post editor shows Restore autosave banner with </script> escaped",
      r_ed1.status == 200
      and 'id="py-autosave-banner"' in r_ed1.body
      and "Restore autosave" in r_ed1.body
      and r"<\/script>" in r_ed1.body
      and "</script><script>x</script>" not in r_ed1.body)

r_pg_as = _app.logged.dispatch(Request(
    "POST", f"/posts/{page.slug}/autosave", json_hdr,
    json.dumps({"title": "Page Recovered", "body": "New page draft"}).encode(),
))
r_pg_ed = _app.logged.dispatch(Request("GET", f"/py-admin/post.py?post={page.id}", auth_hdr))
check("admin page editor renders id=title, restore banner & notes panel",
      r_pg_as.status == 200
      and r_pg_ed.status == 200
      and 'id="title"' in r_pg_ed.body
      and 'id="py-autosave-banner"' in r_pg_ed.body
      and 'id="py-notes-panel"' in r_pg_ed.body)


# ── 2. Notes Panel API Round-Trip & XSS Escaping ──────────────────────────────
section("2. Editorial Notes panel round-trip, escaping & privacy")
secret_note = "Secret review <script>alert(1)</script>"
r_add = _app.logged.dispatch(Request(
    "POST", f"/api/posts/{post.id}/notes", json_hdr,
    json.dumps({"text": secret_note}).encode(),
))
nid = json.loads(r_add.body)["data"]["id"] if r_add.status == 201 else ""
check("POST /api/posts/<id>/notes creates note with X-CSRF-Token",
      r_add.status == 201 and bool(nid))

r_react = _app.logged.dispatch(Request(
    "POST", f"/api/posts/{post.id}/notes/{nid}/react", json_hdr,
    json.dumps({"emoji": "👍"}).encode(),
))
r_res = _app.logged.dispatch(Request(
    "PATCH", f"/api/posts/{post.id}/notes/{nid}", json_hdr,
    json.dumps({"resolved": True}).encode(),
))
check("react & resolve note succeed", r_react.status == 200 and r_res.status == 200)

r_ed2 = _app.logged.dispatch(Request("GET", f"/posts/{post.slug}/edit", auth_hdr))
check("editor server-renders escaped note, Resolved badge & reaction count",
      r_ed2.status == 200
      and "&lt;script&gt;alert(1)&lt;/script&gt;" in r_ed2.body
      and "<script>alert(1)</script>" not in r_ed2.body
      and "Resolved" in r_ed2.body
      and "👍 1" in r_ed2.body)

r_pub = _app.logged.dispatch(Request("GET", f"/posts/{post.slug}", {}))
check("public post route never leaks editorial notes",
      r_pub.status == 200
      and "py-notes-panel" not in r_pub.body
      and "Secret review" not in r_pub.body)

# Minimal theme parity check
try:
    _app.loader.switch("minimal")
    r_min = _app.logged.dispatch(Request("GET", f"/posts/{post.slug}/edit", auth_hdr))
    check("minimal theme editor renders autosave & notes panels",
          r_min.status == 200
          and 'id="py-autosave-banner"' in r_min.body
          and 'id="py-notes-panel"' in r_min.body)
finally:
    _app.loader.switch("default")

r_del = _app.logged.dispatch(Request("DELETE", f"/api/posts/{post.id}/notes/{nid}", json_hdr))
check("DELETE /api/posts/<id>/notes/<nid> deletes note", r_del.status == 200)


# ── Summary ───────────────────────────────────────────────────────────────────
print()
if _failures:
    print(f"\033[91m  {len(_failures)} smoke check(s) FAILED:\033[0m")
    for name in _failures:
        print(f"    • {name}")
    sys.exit(1)
print("\033[92m  All Phase 8.1 smoke checks passed.\033[0m\n")
