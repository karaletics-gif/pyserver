"""
tests/smoke_phase3_rest_v2.py – End-to-end smoke tests for Phase 3.2:
/wp-json/ discovery, /wp-json/wp/v2/* proxy aliases, X-WP-Total headers,
?_fields= projection, OPTIONS CORS preflight, settings write, types/statuses,
users CRUD, themes, menus/widgets, and /api/batch/v1.

Run: python tests/smoke_phase3_rest_v2.py
"""

from __future__ import annotations

import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DB_PATH"] = ":memory:"

import app as _app
from cms.settings.model import Setting
from cms.users.model import User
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


def req(method: str, path: str, headers=None, body=None):
    h = dict(headers or {})
    raw = b""
    if body is not None:
        raw = json.dumps(body).encode("utf-8")
        h.setdefault("Content-Type", "application/json")
    return _app.logged.dispatch(Request(method, path, h, raw))


admin = User.objects.get(email="alice@example.com")
editor = User.objects.get(email="bob@example.com")
a_tok = sessions.create(user_id=admin.id, email=admin.email, role=admin.role, name=admin.name)
e_tok = sessions.create(user_id=editor.id, email=editor.email, role=editor.role, name=editor.name)

# ── 1. /wp-json/ Discovery & v2 Proxy + Headers ───────────────────────────────
section("1. /wp-json/ discovery, /wp/v2/* proxy & projection")
r_idx = req("GET", "/wp-json/")
idx_d = json.loads(r_idx.body)
check("/wp-json/ exposes wp/v2 namespace & routes",
      r_idx.status == 200 and "wp/v2" in idx_d["namespaces"] and "/wp/v2/posts" in idx_d["routes"])
check("/wp-json (no slash) returns 200", req("GET", "/wp-json").status == 200)

r_v2 = req("GET", "/wp-json/wp/v2/posts?_fields=id,title&per_page=2")
v2_d = json.loads(r_v2.body)
check("/wp-json/wp/v2/posts emits X-WP-Total & X-WP-TotalPages",
      r_v2.status == 200 and int(r_v2.headers.get("X-WP-Total", "0")) >= 3
      and int(r_v2.headers.get("X-WP-TotalPages", "0")) >= 2)
check("?_fields=id,title projects keys cleanly",
      all(set(item.keys()) == {"id", "title"} for item in v2_d["data"]))

# ── 2. CORS Preflight & Origin Filtering ──────────────────────────────────────
section("2. CORS preflight & CORS_ORIGINS")
r_no_cors = req("OPTIONS", "/wp-json/wp/v2/posts", headers={"Origin": "https://app.example"})
check("CORS headers omitted when CORS_ORIGINS unset",
      r_no_cors.status == 204 and "Access-Control-Allow-Origin" not in r_no_cors.headers)

os.environ["CORS_ORIGINS"] = "https://allowed.example"
try:
    r_ok = req("OPTIONS", "/wp-json/wp/v2/posts", headers={"Origin": "https://allowed.example"})
    r_bad = req("GET", "/api/health", headers={"Origin": "https://evil.example"})
    check("allowed Origin echoed on OPTIONS preflight",
          r_ok.status == 204 and r_ok.headers.get("Access-Control-Allow-Origin") == "https://allowed.example")
    check("disallowed Origin omitted", "Access-Control-Allow-Origin" not in r_bad.headers)
finally:
    os.environ.pop("CORS_ORIGINS", None)

# ── 3. Settings Write, Types & Statuses ───────────────────────────────────────
section("3. Settings write, types & statuses")
check("anon PATCH /api/settings -> 401", req("PATCH", "/api/settings", body={"site_name": "X"}).status == 401)
check("editor PATCH /api/settings -> 403", req("PATCH", "/api/settings", headers={"X-Session-Token": e_tok}, body={"site_name": "X"}).status == 403)
check("admin invalid site_url rejected (400)",
      req("PATCH", "/api/settings", headers={"X-Session-Token": a_tok}, body={"site_url": "javascript:x"}).status == 400)
r_st = req("PATCH", "/wp-json/wp/v2/settings", headers={"X-Session-Token": a_tok},
           body={"site_name": "REST Site", "posts_per_page": 8})
check("admin PATCH /wp-json/wp/v2/settings persists options",
      r_st.status == 200 and Setting.get_value("site_name") == "REST Site" and Setting.get_value("posts_per_page") == "8")

check("GET /api/types returns post & page",
      all(k in json.loads(req("GET", "/api/types").body)["data"] for k in ("post", "page")))
check("GET /api/statuses returns published/draft/trash/future",
      all(k in json.loads(req("GET", "/api/statuses").body)["data"] for k in ("published", "draft", "trash", "future")))

# ── 4. Users REST API ─────────────────────────────────────────────────────────
section("4. Users REST API")
pub_users = json.loads(req("GET", "/api/users").body)["data"]
check("public GET /api/users omits email", all("email" not in u for u in pub_users))
adm_users = json.loads(req("GET", "/api/users", headers={"X-Session-Token": a_tok}).body)["data"]
check("admin GET /api/users includes email", any("email" in u for u in adm_users))
check("editor POST /api/users -> 403",
      req("POST", "/api/users", headers={"X-Session-Token": e_tok}, body={"name": "X", "email": "x@x.com", "password": "StrongPassword-2026!"}).status == 403)
r_uc = req("POST", "/api/users", headers={"X-Session-Token": a_tok},
           body={"name": "API User", "username": "apiuser", "email": "api.u@example.com", "password": "StrongPassword-2026!", "role": "author"})
new_u = json.loads(r_uc.body)["data"]
check("admin POST /api/users -> 201", r_uc.status == 201 and new_u["role"] == "author")
r_up = req("PATCH", f"/api/users/{new_u['id']}", headers={"X-Session-Token": a_tok}, body={"description": "Bio updated"})
check("PATCH /api/users/<id> updates bio", r_up.status == 200 and json.loads(r_up.body)["data"]["description"] == "Bio updated")
check("DELETE /api/users/<id> -> 200",
      req("DELETE", f"/api/users/{new_u['id']}", headers={"X-Session-Token": a_tok}).status == 200)

# ── 5. Themes, Menus, Sidebars & Widgets API ──────────────────────────────────
section("5. Themes, menus, sidebars & widgets")
Setting.set_value("nav_menus", json.dumps({"primary": [{"label": "Home", "url": "/"}]}))
Setting.set_value("widgets", json.dumps({"sidebar": [{"type": "text", "title": "Hi", "body": "Welcome"}]}))
check("GET /api/themes lists default & minimal",
      {t["slug"] for t in json.loads(req("GET", "/api/themes", headers={"X-Session-Token": a_tok}).body)["data"]} >= {"default", "minimal"})
check("POST /api/themes/minimal/activate switches theme",
      req("POST", "/api/themes/minimal/activate", headers={"X-Session-Token": a_tok}).status == 200
      and _app.loader.active.slug == "minimal")
req("POST", "/api/themes/default/activate", headers={"X-Session-Token": a_tok})
check("GET /api/menus & /api/menu-locations work",
      "primary" in json.loads(req("GET", "/api/menus").body)["data"]
      and "primary" in json.loads(req("GET", "/api/menu-locations").body)["data"])
check("GET /api/sidebars & /api/widgets work",
      len(json.loads(req("GET", "/api/sidebars").body)["data"]) >= 1
      and "sidebar" in json.loads(req("GET", "/api/widgets").body)["data"])

# ── 6. Batch v1 Endpoint ──────────────────────────────────────────────────────
section("6. /wp-json/wp/v2/batch/v1")
r_batch = req("POST", "/wp-json/wp/v2/batch/v1", headers={"X-Session-Token": a_tok}, body={
    "requests": [
        {"method": "GET", "path": "/wp-json/wp/v2/types"},
        {"method": "GET", "path": "/api/statuses"},
        {"method": "GET", "path": "/py-admin/index.py"},  # disallowed
        {"method": "POST", "path": "/api/batch/v1"},       # recursion blocked
    ]
})
b_resps = json.loads(r_batch.body)["responses"]
check("batch executes valid /api/* & /wp/v2/* sub-requests and blocks unsafe paths",
      r_batch.status == 200
      and b_resps[0]["status"] == 200
      and b_resps[1]["status"] == 200
      and b_resps[2]["status"] == 400
      and b_resps[3]["status"] == 400)

# ── Summary ───────────────────────────────────────────────────────────────────
print()
if _failures:
    print(f"\033[91m  {len(_failures)} smoke check(s) FAILED:\033[0m")
    for name in _failures:
        print(f"    • {name}")
    sys.exit(1)
print("\033[92m  All Phase 3.2 smoke checks passed.\033[0m\n")
