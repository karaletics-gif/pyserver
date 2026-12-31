"""
tests/smoke_phase6_runtime.py – Smoke tests for Phase 6.2 (Runtime Reliability):
  - RotatingFileHandler rotation + LOG_FORMAT=json stdout in blocks/logger.py
  - SessionStore idle_ttl + absolute ttl alignment (in-memory & DB mode)
  - ThemeLoader.switch() full hook isolation (removes non-theme.* custom hooks)
  - Atomic theme_editor save + expanded py_audit_log hooks (auth.login, role_changed,
    password_reset, theme.activated, plugin.activated/deactivated)

Run: python tests/smoke_phase6_runtime.py
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlencode

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DB_PATH"] = ":memory:"

import app as _app
from blocks.audit import list_events
from blocks.csrf import csrf_token_for
from blocks.logger import Logger
from blocks.theme_loader import ThemeLoader
from cms.users.model import User
from cookie.hooks import HookRegistry, hooks
from core.request import Request
from modules.auth.service import register, request_password_reset, reset_password
from modules.auth.sessions import SessionStore, sessions

PASS = "\033[92m✔\033[0m"
FAIL = "\033[91m✘\033[0m"
_failures: list[str] = []


def check(label: str, cond: bool, detail: str = "") -> None:
    print(f"  {PASS if cond else FAIL}  {label}" + (f"  [{detail}]" if detail else ""))
    if not cond:
        _failures.append(label)


def section(title: str) -> None:
    print(f"\n── {title} {'─' * max(0, 60 - len(title))}")


# ── 1. RotatingFileHandler & LOG_FORMAT=json ──────────────────────────────────
section("1. Logger rotation & JSON stdout format")
with tempfile.TemporaryDirectory() as td:
    log_path = Path(td) / "app.log"
    lg = Logger("rot_test", log_file=str(log_path), max_bytes=1024, backup_count=2)
    try:
        for i in range(40):
            lg.info("padding-" + ("x" * 80), seq=i)
    finally:
        lg.close()
    rotated = list(Path(td).glob("app.log*"))
    check("RotatingFileHandler rotates log files past max_bytes",
          len(rotated) >= 2 and log_path.exists(), f"files={[p.name for p in rotated]}")

old_fmt = os.environ.get("LOG_FORMAT")
os.environ["LOG_FORMAT"] = "json"
buf = io.StringIO()
try:
    lg_json = Logger("json_test")
    with contextlib.redirect_stdout(buf):
        lg_json.info("structured-event", code=200)
finally:
    if old_fmt is None:
        os.environ.pop("LOG_FORMAT", None)
    else:
        os.environ["LOG_FORMAT"] = old_fmt
parsed_line = json.loads(buf.getvalue().strip())
check("LOG_FORMAT=json emits valid JSON line to stdout",
      parsed_line["message"] == "structured-event" and parsed_line["code"] == 200)

# ── 2. SessionStore Idle TTL + Absolute TTL ───────────────────────────────────
section("2. SessionStore idle TTL & absolute TTL")
store_mem = SessionStore(ttl=10, idle_ttl=1)
tok = store_mem.create(user_id=99, role="member")
time.sleep(0.5)
still_ok = store_mem.get(tok) is not None
time.sleep(1.15)
expired_idle = store_mem.get(tok) is None
check("in-memory SessionStore enforces sliding idle_ttl", still_ok and expired_idle)

store_abs = SessionStore(ttl=1, idle_ttl=10)
tok2 = store_abs.create(user_id=100, role="member")
time.sleep(1.15)
check("in-memory SessionStore enforces absolute ttl cap", store_abs.get(tok2) is None)

store_db = SessionStore(ttl=10, idle_ttl=1)
store_db.use_db(True)
tok_db = store_db.create(user_id=101, role="member")
time.sleep(1.15)
check("DB-backed SessionStore enforces idle_ttl", store_db.get(tok_db) is None)

# ── 3. ThemeLoader.switch() Full Hook Isolation ───────────────────────────────
section("3. ThemeLoader.switch() full hook isolation")
with tempfile.TemporaryDirectory() as td:
    tdir = Path(td)
    for slug, extra in (
        ("alpha", 'hooks.add_hook("custom.alpha_only", lambda: "alpha")\n'),
        ("beta", ""),
    ):
        p = tdir / slug
        p.mkdir()
        (p / "index.html").write_text(f"<html><body>{slug}</body></html>", encoding="utf-8")
        (p / "theme.py").write_text(f'THEME_NAME = "{slug}"\n{extra}', encoding="utf-8")

    hr = HookRegistry()
    tl = ThemeLoader(str(tdir), hooks=hr, cache_dir=str(tdir / ".cache"))
    tl.activate("alpha")
    has_before = len(hr._hooks.get("custom.alpha_only", [])) == 1
    tl.switch("beta")
    has_after = len(hr._hooks.get("custom.alpha_only", [])) == 0
    check("switch() removes non-theme.* custom hooks registered by previous theme",
          has_before and has_after)

# ── 4. Expanded Security Audit Log Hooks ──────────────────────────────────────
section("4. Expanded audit log events")
admin = User.objects.get(email="alice@example.com")
u_test = register("Audit Role User", "audit.role@example.com", "StrongAuditPass-2026!", role="subscriber", username="auditrole")
a_tok = sessions.create(user_id=admin.id, email=admin.email, role=admin.role, name=admin.name)
a_csrf = csrf_token_for(Request("GET", "/", {"Cookie": f"pysess={a_tok}"}))

r_role = _app.logged.dispatch(Request(
    "POST", f"/admin/users/{u_test.id}/role",
    {"Content-Type": "application/x-www-form-urlencoded", "Cookie": f"pysess={a_tok}"},
    urlencode([("role", "contributor"), ("_csrf", a_csrf)]).encode(),
))
reset_tok = request_password_reset(u_test.email)
reset_password(u_test.email, reset_tok, "NewStrongAudit-2026!")

ev_types = {e["event_type"] for e in list_events(limit=50)}
check("role change and password reset emit audit log events",
      r_role.status == 302
      and "auth.role_changed" in ev_types
      and "auth.password_reset" in ev_types,
      str(sorted(ev_types)))

# ── 5. Atomic theme_editor Write ──────────────────────────────────────────────
section("5. Atomic theme_editor save & theme.edited audit event")
target_file = Path(ROOT) / "themes" / "minimal" / "assets_probe_tmp.txt"
try:
    target_file.write_text("before", encoding="utf-8")
    r_edit = _app.logged.dispatch(Request(
        "POST", "/py-admin/theme-editor.py",
        {"Content-Type": "application/x-www-form-urlencoded", "Cookie": f"pysess={a_tok}"},
        urlencode([
            ("theme", "minimal"),
            ("file", "assets_probe_tmp.txt"),
            ("content", "after-atomic"),
            ("_csrf", a_csrf),
        ]).encode(),
    ))
    ev_types2 = {e["event_type"] for e in list_events(limit=50)}
    check("theme_editor saves atomically and records theme.edited",
          r_edit.status == 302
          and target_file.read_text(encoding="utf-8") == "after-atomic"
          and "theme.edited" in ev_types2)
finally:
    if target_file.exists():
        target_file.unlink()

# ── Summary ───────────────────────────────────────────────────────────────────
print()
if _failures:
    print(f"\033[91m  {len(_failures)} smoke check(s) FAILED:\033[0m")
    for name in _failures:
        print(f"    • {name}")
    sys.exit(1)
print("\033[92m  All Phase 6.2 smoke checks passed.\033[0m\n")
