"""
tests/smoke_phase3_ops_i18n_sec.py – End-to-end smoke tests for Phase 3.6:
i18n/l10n + RTL + zoneinfo, optional TOTP 2FA (+ backup codes), Security Audit Log,
CSP header option, WCAG 2.1 AA skip-link/ARIA polish, and pywp CLI.

Run: python tests/smoke_phase3_ops_i18n_sec.py
"""

from __future__ import annotations

import contextlib
import io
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
import pywp
from blocks.audit import list_events, log_event
from blocks.csrf import csrf_token_for
from blocks.i18n import __, _n, _x, format_datetime, is_rtl, load_textdomain, set_locale, text_direction
from cms.content.service import create_post
from cms.users.model import User
from core import config
from core.request import Request
from modules.auth.service import register
from modules.auth.sessions import sessions
from modules.auth.two_factor import (
    disable_2fa,
    enable_2fa,
    is_2fa_enabled,
    provisioning_uri,
    totp_code,
    verify_totp,
    verify_user_2fa,
)

PASS = "\033[92m✔\033[0m"
FAIL = "\033[91m✘\033[0m"
_failures: list[str] = []


def check(label: str, cond: bool, detail: str = "") -> None:
    print(f"  {PASS if cond else FAIL}  {label}" + (f"  [{detail}]" if detail else ""))
    if not cond:
        _failures.append(label)


def section(title: str) -> None:
    print(f"\n── {title} {'─' * max(0, 60 - len(title))}")


def req(method: str, path: str, form_pairs=None, headers=None, cookie: str = ""):
    h = dict(headers or {})
    body = b""
    if form_pairs is not None:
        body = urlencode(form_pairs, doseq=True).encode()
        h.setdefault("Content-Type", "application/x-www-form-urlencoded")
    if cookie:
        h["Cookie"] = f"pysess={cookie}"
    return _app.logged.dispatch(Request(method, path, h, body))


admin = User.objects.get(email="alice@example.com")
editor = User.objects.get(email="bob@example.com")
a_tok = sessions.create(user_id=admin.id, email=admin.email, role=admin.role, name=admin.name)
e_tok = sessions.create(user_id=editor.id, email=editor.email, role=editor.role, name=editor.name)

# ── 1. i18n, RTL & zoneinfo ───────────────────────────────────────────────────
section("1. i18n, RTL & zoneinfo dates")
set_locale("es_ES")
check("Spanish catalog translates singular & plural",
      __("Dashboard") == "Escritorio" and _n("%d comment", "%d comments", 2) == "%d comentarios")
load_textdomain("custom", {"verb\x04Post": "Publicar", "Post": "Entrada"}, locale="es_ES")
check("_x() context translation & custom textdomain work",
      _x("Post", "verb", "custom") == "Publicar" and __("Post", "custom") == "Entrada")
set_locale("ar")
check("Arabic detected as RTL", is_rtl() and text_direction() == "rtl" and __("Search") == "بحث")

r_rtl = req("GET", "/py-admin/index.py", cookie=a_tok)
check("admin layout outputs dir='rtl', skip-link, ARIA & live region",
      r_rtl.status == 200 and 'dir="rtl"' in r_rtl.body
      and 'class="skip-link"' in r_rtl.body
      and 'aria-live="polite"' in r_rtl.body
      and 'role="banner"' in r_rtl.body)
set_locale(None)

formatted = format_datetime("2026-06-15T12:00:00Z", "Y-m-d H:i", tz_name="UTC")
check("zoneinfo format_datetime formats UTC ISO cleanly", formatted == "2026-06-15 12:00", formatted)

r_pub = req("GET", "/")
check("public theme has skip-link & #main-content",
      r_pub.status == 200 and 'href="#main-content"' in r_pub.body and 'id="main-content"' in r_pub.body)

# ── 2. Optional TOTP 2FA & Backup Codes ───────────────────────────────────────
section("2. TOTP 2FA & backup codes")
tfa_user = register("Two Factor", "tfa@example.com", "Strong2FA-Pass-2026!", role="subscriber", username="tfauser")
setup = enable_2fa(tfa_user.id)
sec = setup["secret"]
bcode = setup["backup_codes"][0]
now_code = totp_code(sec)
check("TOTP enable, provisioning URI & verify window",
      is_2fa_enabled(tfa_user.id)
      and provisioning_uri(sec, "tfa@example.com").startswith("otpauth://totp/")
      and verify_totp(sec, now_code)
      and not verify_totp(sec, "000000" if now_code != "000000" else "999999"))

# Real /login POST enforcement.
r_lg = req("GET", "/login")
anon_csrf = r_lg._cookies[0].split(";", 1)[0].split("=", 1)[1] if r_lg._cookies else ""
r_bad = req("POST", "/login", form_pairs=[("email", "tfa@example.com"), ("password", "Strong2FA-Pass-2026!"), ("_csrf", anon_csrf)], headers={"Cookie": f"pycsrf={anon_csrf}"})
check("/login rejects 2FA-enabled user without TOTP code",
      r_bad.status != 302 and "Two-factor" in r_bad.body)

r_good = req("POST", "/login", form_pairs=[("email", "tfa@example.com"), ("password", "Strong2FA-Pass-2026!"), ("totp_code", now_code), ("_csrf", anon_csrf)], headers={"Cookie": f"pycsrf={anon_csrf}"})
check("/login accepts 2FA-enabled user with valid TOTP code", r_good.status == 302)

check("single-use backup code works once then fails",
      verify_user_2fa(tfa_user.id, bcode) and not verify_user_2fa(tfa_user.id, bcode))
disable_2fa(tfa_user.id)
check("disable_2fa clears 2FA flag", not is_2fa_enabled(tfa_user.id))

# ── 3. Security Audit Log ─────────────────────────────────────────────────────
section("3. Security Audit Log UI & hooks")
log_event("custom.test", actor=admin, ip="198.51.100.1", message="Manual audit test")
evs = list_events(limit=25)
types = {e["event_type"] for e in evs}
check("audit log captures login, failed login & custom events",
      {"custom.test", "auth.login", "auth.login_failed"}.issubset(types), str(sorted(types)))

check("editor blocked from audit-log.py (403)", req("GET", "/py-admin/audit-log.py", cookie=e_tok).status == 403)
r_audit = req("GET", "/py-admin/audit-log.py", cookie=a_tok)
check("admin loads audit-log.py showing recorded events",
      r_audit.status == 200 and "custom.test" in r_audit.body and "Manual audit test" in r_audit.body)

# ── 4. Optional CSP Header ────────────────────────────────────────────────────
section("4. Content-Security-Policy header option")
old_csp = config.CSP_POLICY
config.CSP_POLICY = ""
check("CSP header omitted by default when CSP_POLICY is empty", "Content-Security-Policy" not in req("GET", "/").headers)
config.CSP_POLICY = "default-src 'self'"
r_csp = req("GET", "/")
config.CSP_POLICY = old_csp
check("CSP header emitted when CSP_POLICY is configured",
      r_csp.headers.get("Content-Security-Policy") == "default-src 'self'")

# ── 5. pywp CLI ───────────────────────────────────────────────────────────────
section("5. pywp CLI (stdlib WP-CLI equivalent)")
def run_pywp(argv: list[str]) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = pywp.run_cli(["--json"] + argv)
    return rc, buf.getvalue()

rc_info, out_info = run_pywp(["core", "info"])
check("pywp core info --json works", rc_info == 0 and json.loads(out_info)["name"] == "PyServer")

run_pywp(["option", "set", "cli_key", "hello-cli"])
rc_opt, out_opt = run_pywp(["option", "get", "cli_key"])
check("pywp option set/get works", rc_opt == 0 and json.loads(out_opt)["cli_key"] == "hello-cli")
run_pywp(["option", "delete", "cli_key"])

create_post("CLI Replace Me", "<p>Replace alpha token here</p>", admin.id, status="published", slug="cli-replace")
rc_sr, out_sr = run_pywp(["search-replace", "alpha", "beta", "--dry-run"])
check("pywp search-replace --dry-run reports matches without mutating",
      rc_sr == 0 and json.loads(out_sr)["matched_rows"] >= 1 and json.loads(out_sr)["dry_run"] is True)

rc_cf, out_cf = run_pywp(["cache", "flush"])
check("pywp cache flush succeeds", rc_cf == 0 and "flushed" in json.loads(out_cf))

with tempfile.TemporaryDirectory() as td:
    dump_path = str(Path(td) / "backup.sql")
    rc_db, out_db = run_pywp(["db", "backup", dump_path])
    check("pywp db backup creates SQLite dump", rc_db == 0 and Path(dump_path).stat().st_size > 100)

# ── Summary ───────────────────────────────────────────────────────────────────
print()
if _failures:
    print(f"\033[91m  {len(_failures)} smoke check(s) FAILED:\033[0m")
    for name in _failures:
        print(f"    • {name}")
    sys.exit(1)
print("\033[92m  All Phase 3.6 smoke checks passed.\033[0m\n")
