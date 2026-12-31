"""
tests/smoke_phase6_2fa_ui.py – End-to-end smoke tests for Phase 6.4 (TOTP 2FA Browser UX):
  - Optional totp_code input rendered on /login and /py-login (not required)
  - Profile enrollment flow: start_2fa (pending only) -> bad code rejected ->
    confirm_2fa enables 2FA & displays 8 single-use backup codes
  - Login enforcement via /login & /py-login: blank/bad code blocked, valid TOTP succeeds,
    single-use backup code succeeds once and fails on reuse
  - Regenerate backup codes & disable_2fa require current password or valid 2FA factor

Run: python tests/smoke_phase6_2fa_ui.py
"""

from __future__ import annotations

import os
import re
import sys
from urllib.parse import urlencode

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DB_PATH"] = ":memory:"

import app as _app
from blocks.csrf import csrf_token_for
from blocks.rate_limit import clear_login_failures
from core.request import Request
from modules.auth.service import register
from modules.auth.sessions import sessions
from modules.auth.two_factor import count_backup_codes, is_2fa_enabled, totp_code

PASS = "\033[92m✔\033[0m"
FAIL = "\033[91m✘\033[0m"
_failures: list[str] = []


def check(label: str, cond: bool, detail: str = "") -> None:
    print(f"  {PASS if cond else FAIL}  {label}" + (f"  [{detail}]" if detail else ""))
    if not cond:
        _failures.append(label)


def section(title: str) -> None:
    print(f"\n── {title} {'─' * max(0, 60 - len(title))}")


def _extract_csrf(resp) -> str:
    m = re.search(r'name="_csrf"\s+value="([^"]+)"', resp.body)
    return m.group(1) if m else ""


def _extract_cookie_pair(resp, name: str) -> str:
    for hdr_val in resp.headers.get("Set-Cookie", []) if isinstance(resp.headers.get("Set-Cookie"), list) else [resp.headers.get("Set-Cookie", "")]:
        for part in str(hdr_val).split(";"):
            p = part.strip()
            if p.startswith(f"{name}="):
                return p
    return ""


def _login_form(path: str, email: str, password: str, totp: str = ""):
    r_get = _app.logged.dispatch(Request("GET", path, {}))
    tok = _extract_csrf(r_get)
    cookie_parts = []
    for attr in ("cookies",):
        pass
    raw_sc = r_get._cookies if hasattr(r_get, "_cookies") else []
    for c in raw_sc:
        if "pycsrf=" in c:
            cookie_parts.append(c.split(";")[0])
    hdrs = {"Content-Type": "application/x-www-form-urlencoded"}
    if cookie_parts:
        hdrs["Cookie"] = "; ".join(cookie_parts)
    data = [("email", email), ("password", password), ("_csrf", tok)]
    if totp != "":
        data.append(("totp_code", totp))
    return _app.logged.dispatch(Request("POST", path, hdrs, urlencode(data).encode()))


def _profile_post(tok: str, csrf: str, fields: list[tuple[str, str]]):
    return _app.logged.dispatch(Request(
        "POST", "/py-admin/profile.py",
        {"Content-Type": "application/x-www-form-urlencoded", "Cookie": f"pysess={tok}"},
        urlencode(fields + [("_csrf", csrf)]).encode(),
    ))


# ── 1. Login Forms Expose Optional totp_code Input ────────────────────────────
section("1. /login and /py-login render optional totp_code input")
for login_path in ("/login", "/py-login"):
    r_form = _app.logged.dispatch(Request("GET", login_path, {}))
    m_inp = re.search(r'<input[^>]*name="totp_code"[^>]*>', r_form.body)
    check(f"GET {login_path} renders optional totp_code input",
          r_form.status == 200 and m_inp is not None and "required" not in m_inp.group(0).lower(),
          f"status={r_form.status}")

user_pw = "StrongTwoFactor-2026!"
u = register("TwoFactor User", "tfa.user@example.com", user_pw, role="editor", username="tfauser")

r_plain = _login_form("/login", u.email, user_pw, totp="")
check("non-2FA user signs in on /login with blank totp_code",
      r_plain.status == 302, f"status={r_plain.status}")


# ── 2. Profile Enrollment Flow ────────────────────────────────────────────────
section("2. /py-admin/profile.py enrollment (pending -> confirm)")
u_tok = sessions.create(user_id=u.id, email=u.email, role=u.role, name=u.name)
u_csrf = csrf_token_for(Request("GET", "/", {"Cookie": f"pysess={u_tok}"}))

r_init = _app.logged.dispatch(Request("GET", "/py-admin/profile.py", {"Cookie": f"pysess={u_tok}"}))
check("profile initially shows Set Up Two-Factor button",
      r_init.status == 200 and "Set Up Two-Factor Authentication" in r_init.body and not is_2fa_enabled(u.id))

r_start = _profile_post(u_tok, u_csrf, [("action", "start_2fa")])
m_sec = re.search(r'id="py-2fa-secret">([^<]+)<', r_start.body)
m_uri = re.search(r'id="py-2fa-uri">([^<]+)<', r_start.body)
secret = m_sec.group(1).strip() if m_sec else ""
check("start_2fa shows secret & otpauth URI without enabling 2FA yet",
      r_start.status == 200
      and bool(secret)
      and m_uri is not None
      and "otpauth://totp/" in m_uri.group(1)
      and not is_2fa_enabled(u.id))

r_bad = _profile_post(u_tok, u_csrf, [("action", "confirm_2fa"), ("totp_code", "000000")])
check("confirm_2fa rejects invalid code and keeps pending secret",
      r_bad.status == 200 and not is_2fa_enabled(u.id) and 'id="py-2fa-secret"' in r_bad.body)

valid_code = totp_code(secret)
r_confirm = _profile_post(u_tok, u_csrf, [("action", "confirm_2fa"), ("totp_code", valid_code)])
backup_codes = re.findall(r'<code>([0-9A-F]{4}-[0-9A-F]{4})</code>', r_confirm.body)
check("confirm_2fa with valid TOTP enables 2FA & displays 8 backup codes",
      r_confirm.status == 200 and is_2fa_enabled(u.id) and len(backup_codes) == 8,
      f"codes={len(backup_codes)}")


# ── 3. Login Enforcement & Single-Use Backup Codes ────────────────────────────
section("3. /login & /py-login enforce 2FA and backup codes")
r_no_code = _login_form("/login", u.email, user_pw, totp="")
check("/login rejects 2FA user without code",
      r_no_code.status == 200 and "Two-factor" in r_no_code.body)

r_wrong_code = _login_form("/login", u.email, user_pw, totp="000000")
check("/login rejects 2FA user with invalid code",
      r_wrong_code.status == 200 and "Two-factor" in r_wrong_code.body)

clear_login_failures("unknown", u.email)
r_ok_py = _login_form("/py-login", u.email, user_pw, totp=totp_code(secret))
check("/py-login succeeds with valid TOTP code",
      r_ok_py.status == 302, f"status={r_ok_py.status}")

first_backup = backup_codes[0] if backup_codes else ""
r_bk_ok = _login_form("/login", u.email, user_pw, totp=first_backup)
check("/login succeeds with single-use backup code & decrements count",
      r_bk_ok.status == 302 and count_backup_codes(u.id) == 7,
      f"remaining={count_backup_codes(u.id)}")

clear_login_failures("unknown", u.email)
r_bk_reuse = _login_form("/login", u.email, user_pw, totp=first_backup)
check("reusing consumed backup code is rejected",
      r_bk_reuse.status == 200 and "Two-factor" in r_bk_reuse.body)


# ── 4. Regenerate Backup Codes & Disable 2FA ──────────────────────────────────
section("4. Regenerate backup codes & disable 2FA require factor")
r_regen_no_auth = _profile_post(u_tok, u_csrf, [("action", "regenerate_backup_codes")])
check("regenerate_backup_codes rejects missing password/code",
      r_regen_no_auth.status == 200 and "Enter your current password" in r_regen_no_auth.body)

r_regen_ok = _profile_post(u_tok, u_csrf, [("action", "regenerate_backup_codes"), ("current_password", user_pw)])
new_backup_codes = re.findall(r'<code>([0-9A-F]{4}-[0-9A-F]{4})</code>', r_regen_ok.body)
check("regenerate_backup_codes with current password issues 8 fresh codes",
      r_regen_ok.status == 200
      and len(new_backup_codes) == 8
      and count_backup_codes(u.id) == 8
      and set(new_backup_codes) != set(backup_codes))

r_dis_bad = _profile_post(u_tok, u_csrf, [("action", "disable_2fa"), ("current_password", "WrongPass")])
check("disable_2fa rejects wrong password",
      r_dis_bad.status == 200 and is_2fa_enabled(u.id))

r_dis_ok = _profile_post(u_tok, u_csrf, [("action", "disable_2fa"), ("totp_code", totp_code(secret))])
check("disable_2fa with valid TOTP disables 2FA",
      r_dis_ok.status == 302 and not is_2fa_enabled(u.id))

clear_login_failures("unknown", u.email)
r_after_dis = _login_form("/login", u.email, user_pw, totp="")
check("after disabling 2FA user logs in without code",
      r_after_dis.status == 302, f"status={r_after_dis.status}")


# ── Summary ───────────────────────────────────────────────────────────────────
print()
if _failures:
    print(f"\033[91m  {len(_failures)} smoke check(s) FAILED:\033[0m")
    for name in _failures:
        print(f"    • {name}")
    sys.exit(1)
print("\033[92m  All Phase 6.4 smoke checks passed.\033[0m\n")
