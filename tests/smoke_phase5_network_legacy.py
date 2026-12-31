"""
tests/smoke_phase5_network_legacy.py – End-to-end smoke tests for Phase 5.1:
Optional Multisite foundation (tables, site resolution, switch_site, signup/activate),
Links Manager UI/API (py_links), and disabled-by-default XML-RPC (/xmlrpc.php w/ XXE guard).

Run: python tests/smoke_phase5_network_legacy.py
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
from cms.multisite import (
    activate_signup,
    create_signup,
    create_site,
    get_current_blog_id,
    get_site_upload_dir,
    list_sites,
    resolve_site,
    switch_site,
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


def req(method: str, path: str, payload=None, form_pairs=None, raw_body: bytes | None = None, cookie: str = "", token: str = ""):
    hdrs = {}
    body = b""
    if raw_body is not None:
        body = raw_body
        hdrs["Content-Type"] = "text/xml"
    elif form_pairs is not None:
        body = urlencode(form_pairs).encode("utf-8")
        hdrs["Content-Type"] = "application/x-www-form-urlencoded"
    elif payload is not None:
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
a_csrf = csrf_token_for(Request("GET", "/", {"Cookie": f"pysess={a_tok}"}))

# ── 1. Optional Multisite Foundation ──────────────────────────────────────────
section("1. Multisite tables, resolution, switch_site & signups")
s2 = create_site("localhost", "/docs/", title="Docs Site", owner_email="alice@example.com")
s3 = create_site("blog.example.com", "/", title="Blog Subdomain")
check("create_site persists sites in py_blogs",
      len(list_sites()) >= 3 and s2["path"] == "/docs/" and s3["domain"] == "blog.example.com")
check("resolve_site matches subdirectory & subdomain",
      resolve_site("localhost", "/docs/intro")["blog_id"] == s2["blog_id"]
      and resolve_site("blog.example.com", "/")["blog_id"] == s3["blog_id"]
      and resolve_site("localhost", "/")["blog_id"] == 1)

with switch_site(s2["blog_id"]):
    in_ctx = get_current_blog_id()
    sub_uploads = str(get_site_upload_dir())
check("switch_site scopes blog_id & upload folder then restores",
      in_ctx == s2["blog_id"] and f"sites{os.sep}{s2['blog_id']}" in sub_uploads and get_current_blog_id() == 1)

su = create_signup("localhost", "/team/", "teamowner", "team@example.com", title="Team Site")
act_site = activate_signup(su["activation_key"])
check("signup + single-use activation creates site",
      act_site is not None and act_site["path"] == "/team/" and activate_signup(su["activation_key"]) is None)

check("editor blocked from network/sites.py (403)", req("GET", "/py-admin/network/sites.py", cookie=e_tok).status == 403)
r_ns = req("GET", "/py-admin/network/sites.py", cookie=a_tok)
check("admin loads Network Sites screen", r_ns.status == 200 and "Docs Site" in r_ns.body)

# ── 2. Links Manager (py_links UI & REST API) ─────────────────────────────────
section("2. Links Manager UI & /api/links")
r_la = req("POST", "/api/links", {"name": "Python.org", "url": "https://www.python.org", "visible": True}, token=a_tok)
lid = json.loads(r_la.body)["data"]["id"]
check("POST /api/links creates link", r_la.status == 201 and lid > 0)
check("POST /api/links blocks javascript: URL",
      req("POST", "/api/links", {"name": "Bad", "url": "javascript:alert(1)"}, token=a_tok).status == 400)
r_ll = req("GET", "/api/links")
check("GET /api/links returns visible links publicly",
      r_ll.status == 200 and any(l["name"] == "Python.org" for l in json.loads(r_ll.body)["data"]))
r_lui = req("GET", "/py-admin/link-manager.py", cookie=a_tok)
check("admin loads Link Manager screen", r_lui.status == 200 and "Python.org" in r_lui.body)
check("DELETE /api/links/<id> removes link", req("DELETE", f"/api/links/{lid}", token=a_tok).status == 200)

# ── 3. Legacy XML-RPC (disabled by default + XXE guard) ───────────────────────
section("3. /xmlrpc.php (disabled by default, XXE guarded)")
check("XML-RPC returns 403 when ENABLE_XMLRPC=false",
      req("POST", "/xmlrpc.php", raw_body=b"<methodCall><methodName>demo.sayHello</methodName></methodCall>").status == 403)

old_x = config.ENABLE_XMLRPC
config.ENABLE_XMLRPC = True
try:
    r_xxe = req("POST", "/xmlrpc.php", raw_body=b'<!DOCTYPE foo [<!ENTITY x "1">]><methodCall><methodName>demo.sayHello</methodName></methodCall>')
    r_ok = req("POST", "/xmlrpc.php", raw_body=b"<methodCall><methodName>demo.sayHello</methodName><params/></methodCall>")
    r_opts = req("POST", "/xmlrpc.php", raw_body=b"<methodCall><methodName>wp.getOptions</methodName><params/></methodCall>")
finally:
    config.ENABLE_XMLRPC = old_x

check("XML-RPC rejects XXE DTD/ENTITY payloads (400)", r_xxe.status == 400)
check("XML-RPC handles demo.sayHello & wp.getOptions when enabled",
      r_ok.status == 200 and "Hello!" in r_ok.body and r_opts.status == 200 and "PyServer" in r_opts.body)

# ── Summary ───────────────────────────────────────────────────────────────────
print()
if _failures:
    print(f"\033[91m  {len(_failures)} smoke check(s) FAILED:\033[0m")
    for name in _failures:
        print(f"    • {name}")
    sys.exit(1)
print("\033[92m  All Phase 5.1 smoke checks passed.\033[0m\n")
