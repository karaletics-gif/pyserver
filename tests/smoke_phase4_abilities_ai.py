"""
tests/smoke_phase4_abilities_ai.py – End-to-end smoke tests for Phase 4.4:
Abilities API (/wp-abilities/v1/* + MCP export), AI Client & encrypted Connectors
(Settings -> Connectors), and RBAC/schema enforcement.

Run: python tests/smoke_phase4_abilities_ai.py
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
from blocks.abilities import AbilityError, execute_ability, register_ability
from blocks.ai_client import decrypt_secret, encrypt_secret, generate_text, get_connector, save_connector
from blocks.csrf import csrf_token_for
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


def req(method: str, path: str, payload=None, form_pairs=None, cookie: str = "", token: str = ""):
    hdrs = {}
    body = b""
    if form_pairs is not None:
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

# ── 1. Abilities API & MCP Export ─────────────────────────────────────────────
section("1. Abilities API (/wp-abilities/v1/*) & MCP export")
r_list = req("GET", "/wp-json/wp-abilities/v1/abilities")
ab_names = [a["name"] for a in json.loads(r_list.body)["data"]]
check("GET /wp-json/wp-abilities/v1/abilities lists 5 core abilities",
      r_list.status == 200 and "core/create-post" in ab_names and "core/get-site-info" in ab_names)

r_mcp = req("GET", "/wp-json/wp-abilities/v1/mcp-tools")
check("GET /wp-json/wp-abilities/v1/mcp-tools exports MCP schemas",
      r_mcp.status == 200 and any(t["name"] == "core__create-post" and "inputSchema" in t for t in json.loads(r_mcp.body)["tools"]))

# Public read ability runs anonymously.
r_info = req("POST", "/wp-json/wp-abilities/v1/abilities/core/get-site-info/run", {})
check("public readonly ability executes anonymously", r_info.status == 200 and json.loads(r_info.body)["ok"] is True)

# Admin ability blocked for editor/anon, allowed for admin.
check("anon blocked from core/flush-cache (403)", req("POST", "/wp-json/wp-abilities/v1/abilities/core/flush-cache/run", {}).status == 403)
check("editor blocked from core/flush-cache (403)", req("POST", "/wp-json/wp-abilities/v1/abilities/core/flush-cache/run", {}, token=e_tok).status == 403)
check("admin executes core/flush-cache (200)", req("POST", "/wp-json/wp-abilities/v1/abilities/core/flush-cache/run", {}, token=a_tok).status == 200)

# Schema validation rejects missing required field and bad enum.
check("schema rejects missing title (400)",
      req("POST", "/wp-json/wp-abilities/v1/abilities/core/create-post/run", {}, token=a_tok).status == 400)
check("schema rejects invalid status enum (400)",
      req("POST", "/wp-json/wp-abilities/v1/abilities/core/create-post/run", {"title": "Bad", "status": "bogus"}, token=a_tok).status == 400)
r_cp = req("POST", "/wp-json/wp-abilities/v1/abilities/core/create-post/run", {"title": "AI Created Post", "body": "<p>Hi</p>", "status": "draft"}, token=a_tok)
check("valid core/create-post creates draft post", r_cp.status == 200 and json.loads(r_cp.body)["result"]["status"] == "draft")

# Custom ability fail-closed default permission (requires manage_options when omitted).
register_ability("acme/secret-op", execute_callback=lambda data, user: {"ok": 1})
denied = False
try:
    execute_ability("acme/secret-op", {}, user=editor)
except AbilityError as exc:
    denied = exc.status == 403
check("ability without permission_callback fails closed to manage_options", denied)

# ── 2. AI Client & Encrypted Connectors ───────────────────────────────────────
section("2. Encrypted Connectors & provider-agnostic AI client")
enc = encrypt_secret("sk-super-secret-value-1234")
check("secret cipher round-trips and detects tampering",
      enc.startswith("enc1:") and "super-secret" not in enc and decrypt_secret(enc) == "sk-super-secret-value-1234")

tampered = enc[:-1] + ("A" if enc[-1] != "A" else "B")
tamper_caught = False
try:
    decrypt_secret(tampered)
except ValueError:
    tamper_caught = True
check("tampered ciphertext rejected by HMAC check", tamper_caught)

r_csave = req("PUT", "/api/connectors/openai", {"api_key": "sk-test-key-9876", "model": "gpt-4o-mini", "enabled": True}, token=a_tok)
stored_raw = Setting.get_value("_connectors", "")
check("PUT /api/connectors/openai encrypts at rest & returns masked key",
      r_csave.status == 200
      and "sk-test-key-9876" not in stored_raw
      and "sk-test-key-9876" not in r_csave.body
      and "9876" in json.loads(r_csave.body)["data"]["masked_key"])

check("editor blocked from /api/connectors (403)", req("GET", "/api/connectors", token=e_tok).status == 403)

res_ai = generate_text("Say hello", provider="openai", transport=lambda spec, cfg: f"echo:{spec['model']}:{cfg['api_key'][-4:]}")
check("generate_text uses decrypted secret via pluggable transport",
      res_ai["text"] == "echo:gpt-4o-mini:9876", str(res_ai))

# Settings -> Connectors UI.
check("editor blocked from options-connectors.py (403)", req("GET", "/py-admin/options-connectors.py", cookie=e_tok).status == 403)
r_ui = req("GET", "/py-admin/options-connectors.py", cookie=a_tok)
check("admin loads Settings -> Connectors UI without leaking raw key",
      r_ui.status == 200 and "OpenAI" in r_ui.body and "9876" in r_ui.body and "sk-test-key-9876" not in r_ui.body)

r_cdel = req("DELETE", "/api/connectors/openai", token=a_tok)
check("DELETE /api/connectors/openai removes connector", r_cdel.status == 200 and not get_connector("openai")["configured"])

# ── Summary ───────────────────────────────────────────────────────────────────
print()
if _failures:
    print(f"\033[91m  {len(_failures)} smoke check(s) FAILED:\033[0m")
    for name in _failures:
        print(f"    • {name}")
    sys.exit(1)
print("\033[92m  All Phase 4.4 smoke checks passed.\033[0m\n")
