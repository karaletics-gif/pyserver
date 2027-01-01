"""
tests/smoke_phase10_integrations.py – Smoke tests for Phase 10.2:
  - oEmbed 1.0 provider (JSON & XML) & SSRF-guarded proxy with transient cache
  - Standalone MCP JSON-RPC 2.0 stdio server (handle_jsonrpc_message + subprocess)
  - SHA-256 verified ZIP updater with path-traversal guard & automatic rollback
  - /py-admin/update-core.py status & checksum verification screen

Run: python tests/smoke_phase10_integrations.py
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DB_PATH"] = ":memory:"

import app as _app
from blocks.http_client import SSRFBlockedError
from blocks.oembed import fetch_oembed_proxy
from blocks.updater import UpdateError, apply_zip_update, compute_sha256
from cms.content.service import create_post
from cms.users.model import User
from core.request import Request
from database.orm import QuerySet
from modules.auth.sessions import sessions
from scripts.mcp_server import handle_jsonrpc_message

PASS = "\033[92m✔\033[0m"
FAIL = "\033[91m✘\033[0m"
_failures: list[str] = []


def check(label: str, cond: bool, detail: str = "") -> None:
    print(f"  {PASS if cond else FAIL}  {label}" + (f"  [{detail}]" if detail else ""))
    if not cond:
        _failures.append(label)


def section(title: str) -> None:
    print(f"\n── {title} {'─' * max(0, 60 - len(title))}")


def _make_zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, content in files.items():
            zf.writestr(name, content)
    return buf.getvalue()


admin = QuerySet(User).filter(role="admin").first()
assert admin is not None
a_tok = sessions.create(user_id=admin.id, email=admin.email, role=admin.role, name=admin.name)
auth_hdr = {"Cookie": f"pysess={a_tok}"}
post = create_post("oEmbed Probe", "Hello embed world", admin.id, status="published")


# ── 1. oEmbed 1.0 Provider & SSRF-Guarded Proxy ───────────────────────────────
section("1. oEmbed 1.0 provider & SSRF-guarded proxy")
r_emb = _app.logged.dispatch(Request("GET", f"/wp-json/oembed/1.0/embed?url=http://localhost/posts/{post.slug}", {}))
emb_d = json.loads(r_emb.body)
check("GET /wp-json/oembed/1.0/embed returns oEmbed 1.0 JSON",
      r_emb.status == 200
      and emb_d.get("version") == "1.0"
      and emb_d.get("type") == "rich"
      and emb_d.get("title") == post.title
      and "wp-embedded-content" in emb_d.get("html", ""))

r_xml = _app.logged.dispatch(Request("GET", f"/wp-json/oembed/1.0/embed?url=/posts/{post.slug}&format=xml", {}))
check("oEmbed format=xml returns <oembed> XML",
      r_xml.status == 200 and "<oembed>" in r_xml.body and "<title>oEmbed Probe</title>" in r_xml.body)

check("oEmbed proxy rejects anonymous caller (401)",
      _app.logged.dispatch(Request("GET", "/wp-json/oembed/1.0/proxy?url=https://93.184.216.34/oe", {})).status == 401)
check("oEmbed proxy blocks loopback SSRF (403)",
      _app.logged.dispatch(Request("GET", "/wp-json/oembed/1.0/proxy?url=http://127.0.0.1/secret", auth_hdr)).status == 403)
check("oEmbed proxy blocks metadata IP SSRF (403)",
      _app.logged.dispatch(Request("GET", "/wp-json/oembed/1.0/proxy?url=http://169.254.169.254/latest/meta-data/", auth_hdr)).status == 403)

calls = {"n": 0}
def _fake_fetch(_u: str):
    calls["n"] += 1
    return {"version": "1.0", "type": "rich", "html": '<p>Safe</p><script>evil()</script>'}

d1 = fetch_oembed_proxy("https://93.184.216.34/oembed-test", fetcher=_fake_fetch)
d2 = fetch_oembed_proxy("https://93.184.216.34/oembed-test", fetcher=_fake_fetch)
check("oEmbed proxy sanitizes HTML and caches result in transients",
      calls["n"] == 1
      and d1["cached"] is False
      and d2["cached"] is True
      and "<script>" not in d1["html"])

# Confirm /wp-json/ discovery picks up oembed/1.0
r_disc = _app.logged.dispatch(Request("GET", "/wp-json/", {}))
disc = json.loads(r_disc.body)
check("/wp-json/ discovery lists oembed/1.0 namespace & routes",
      "oembed/1.0" in disc.get("namespaces", []) and "/oembed/1.0/embed" in disc.get("routes", {}))


# ── 2. MCP JSON-RPC 2.0 Stdio Server ──────────────────────────────────────────
section("2. Standalone MCP JSON-RPC 2.0 stdio server")
r_init = handle_jsonrpc_message({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
r_tools = handle_jsonrpc_message({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
r_call_ok = handle_jsonrpc_message(
    {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "core__get-site-info", "arguments": {}}},
    user=None,
)
r_call_deny = handle_jsonrpc_message(
    {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "core__flush-cache", "arguments": {}}},
    user=None,
)
r_notif = handle_jsonrpc_message({"jsonrpc": "2.0", "method": "notifications/initialized"})

check("MCP initialize/tools/list/call & fail-closed permissions work",
      r_init["result"]["protocolVersion"] == "2024-11-05"
      and any(t["name"] == "core__get-site-info" for t in r_tools["result"]["tools"])
      and r_call_ok["result"]["isError"] is False
      and r_call_deny["result"]["isError"] is True
      and r_notif is None)

stdio_input = (
    json.dumps({"jsonrpc": "2.0", "id": 10, "method": "initialize"}) + "\n"
    + json.dumps({"jsonrpc": "2.0", "id": 11, "method": "tools/list"}) + "\n"
)
env = os.environ.copy()
env["DB_PATH"] = ":memory:"
proc = subprocess.run(
    [sys.executable, "scripts/mcp_server.py"],
    cwd=ROOT, env=env, input=stdio_input, text=True, capture_output=True, timeout=15,
)
out_lines = [json.loads(line) for line in proc.stdout.strip().splitlines() if line.strip().startswith("{")]
check("scripts/mcp_server.py subprocess stdio round-trip succeeds",
      proc.returncode == 0
      and len(out_lines) == 2
      and out_lines[0]["id"] == 10
      and out_lines[1]["id"] == 11,
      f"rc={proc.returncode} lines={len(out_lines)}")


# ── 3. Safe SHA-256 Updater & Automatic Rollback ──────────────────────────────
section("3. SHA-256 verified ZIP updater & automatic rollback")
with tempfile.TemporaryDirectory() as td:
    base = Path(td)
    target = base / "pkg"
    target.mkdir()
    (target / "version.txt").write_text("1.0.0", encoding="utf-8")

    good_zip = _make_zip({"version.txt": b"2.0.0", "hello.txt": b"ok"})
    bad_zip = _make_zip({"../escape.txt": b"evil"})

    bad_sha_err = False
    try:
        apply_zip_update(target, good_zip, expected_sha256="0" * 64, backup_root=base / "baks")
    except UpdateError:
        bad_sha_err = True
    check("updater rejects mismatched SHA-256 before touching disk",
          bad_sha_err and (target / "version.txt").read_text(encoding="utf-8") == "1.0.0")

    slip_err = False
    try:
        apply_zip_update(target, bad_zip, expected_sha256=compute_sha256(bad_zip), backup_root=base / "baks")
    except UpdateError:
        slip_err = True
    check("updater blocks zip-slip path traversal",
          slip_err and (target / "version.txt").read_text(encoding="utf-8") == "1.0.0")

    rb_err = False
    def _fail_verify(_p: Path) -> None:
        raise RuntimeError("smoke check failed")
    try:
        apply_zip_update(target, good_zip, expected_sha256=compute_sha256(good_zip),
                         backup_root=base / "baks", post_verify=_fail_verify)
    except UpdateError:
        rb_err = True
    check("updater automatically rolls back when post_verify fails",
          rb_err and (target / "version.txt").read_text(encoding="utf-8") == "1.0.0" and not (target / "hello.txt").exists())

    res = apply_zip_update(target, good_zip, expected_sha256=compute_sha256(good_zip), backup_root=base / "baks")
    check("updater applies verified package cleanly",
          res["ok"] is True and (target / "version.txt").read_text(encoding="utf-8") == "2.0.0")

r_upd = _app.logged.dispatch(Request("GET", "/py-admin/update-core.py", auth_hdr))
check("GET /py-admin/update-core.py renders schema version & checksum form",
      r_upd.status == 200 and "Verify Release Package Checksum" in r_upd.body and "v2" in r_upd.body)


# ── Summary ───────────────────────────────────────────────────────────────────
print()
if _failures:
    print(f"\033[91m  {len(_failures)} smoke check(s) FAILED:\033[0m")
    for name in _failures:
        print(f"    • {name}")
    sys.exit(1)
print("\033[92m  All Phase 10.2 smoke checks passed.\033[0m\n")
