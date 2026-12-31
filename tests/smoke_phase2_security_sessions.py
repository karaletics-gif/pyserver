"""
tests/smoke_phase2_security_sessions.py – End-to-end smoke tests for Phase 2.5:
Persistent DB-backed SessionStore (hashed tokens), action-scoped HMAC nonces,
auto-persisted SECRET_KEY, login brute-force lockout & forgot-password rate
limiting, and Secure pyflash cookie parity.

Run: python tests/smoke_phase2_security_sessions.py
"""

from __future__ import annotations

import hashlib
import os
import sys
import time
from urllib.parse import urlencode

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DB_PATH"] = ":memory:"
os.environ["MAIL_BACKEND"] = "memory"

import app as _app
from blocks.flash import set_flash
from blocks.nonces import create_nonce, get_secret_key, nonce_field, nonce_url, verify_nonce
from blocks.rate_limit import limiter
from cms.settings.model import Setting
from cms.users.model import User
from core.request import Request
from core.response import Response
from database.orm import get_connection
from modules.auth.service import register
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


def req(method: str, path: str, form_pairs=None, headers=None, cookie: str = ""):
    h = dict(headers or {})
    body = b""
    if form_pairs is not None:
        body = urlencode(form_pairs, doseq=True).encode()
        h.setdefault("Content-Type", "application/x-www-form-urlencoded")
    if cookie:
        h["Cookie"] = f"pysess={cookie}"
    return _app.logged.dispatch(Request(method, path, h, body))


# ── 1. Persistent DB-Backed Sessions ──────────────────────────────────────────
section("1. Persistent DB-backed sessions (hashed tokens)")
admin = User.objects.get(email="alice@example.com")
check("app enables DB session mode", sessions._db_enabled is True)

t1 = sessions.create(user_id=admin.id, email=admin.email, role="admin", name=admin.name)
t2 = sessions.create(user_id=admin.id, email=admin.email, role="admin", name=admin.name)
row = get_connection().execute(
    'SELECT "token_hash" FROM "sessions" WHERE "token_hash" = ?',
    [hashlib.sha256(t1.encode("utf-8")).hexdigest()],
).fetchone()
raw_leak = get_connection().execute(
    'SELECT "token_hash" FROM "sessions" WHERE "token_hash" = ?', [t1]
).fetchone()
check("DB stores SHA-256 hash, never raw token", row is not None and raw_leak is None)

sessions._store.clear()  # simulate full in-memory wipe / restart
check("session survives memory wipe", sessions.get(t1)["email"] == admin.email)
sessions.update(t1, note="persisted")
check("update() persists to DB", sessions.get(t1)["note"] == "persisted")
sessions.update_for_user(admin.id, tag="v2")
check("update_for_user() updates all user sessions",
      sessions.get(t1)["tag"] == "v2" and sessions.get(t2)["tag"] == "v2")
check("count_for_user() returns 2", sessions.count_for_user(admin.id) == 2)
removed = sessions.delete_for_user(admin.id, exclude_token=t1)
check("delete_for_user(exclude_token) keeps t1 & deletes t2",
      removed == 1 and sessions.get(t1) is not None and sessions.get(t2) is None)
sessions.delete(t1)
check("delete() removes session from DB", sessions.get(t1) is None)

# Expired session rejected & cleaned up
t_exp = sessions.create(user_id=admin.id, role="admin")
get_connection().execute(
    'UPDATE "sessions" SET "expires_at" = ? WHERE "token_hash" = ?',
    [time.time() - 5, hashlib.sha256(t_exp.encode("utf-8")).hexdigest()],
)
get_connection().commit()
check("expired DB session returns None", sessions.get(t_exp) is None)

# ── 2. Auto-Persisted SECRET_KEY & Action-Scoped Nonces ───────────────────────
section("2. Auto-persisted SECRET_KEY & action-scoped nonces")
sk1 = get_secret_key()
sk2 = get_secret_key()
check("get_secret_key() persists stable 64-char hex key",
      len(sk1) == 64 and sk1 == sk2 and Setting.get_value("_secret_key") == sk1)

n = create_nonce("delete_post:42", user_id=admin.id, session_token="sessA")
check("valid nonce returns 1", verify_nonce(n, "delete_post:42", user_id=admin.id, session_token="sessA") == 1)
check("wrong action fails nonce", verify_nonce(n, "publish_post:42", user_id=admin.id, session_token="sessA") is False)
check("wrong user fails nonce", verify_nonce(n, "delete_post:42", user_id=999, session_token="sessA") is False)
check("wrong session fails nonce", verify_nonce(n, "delete_post:42", user_id=admin.id, session_token="sessB") is False)
check("tampered nonce fails", verify_nonce(n + "x", "delete_post:42", user_id=admin.id, session_token="sessA") is False)
check("nonce_url & nonce_field contain _wpnonce",
      "_wpnonce=" in nonce_url("/act?id=1", "do_act") and 'name="_wpnonce"' in nonce_field("do_act"))

# ── 3. Login Brute-Force Lockout & Forgot-Password Throttle ───────────────────
section("3. Login lockout & forgot-password rate limiting")
limiter.reset()
user = register("Lock User", "lock@example.com", "LockUser-Strong-2026!", role="subscriber", username="lockuser")
os.environ["LOGIN_MAX_ATTEMPTS"] = "3"
os.environ["LOGIN_LOCKOUT_SECONDS"] = "60"
try:
    for _ in range(3):
        req("POST", "/login", form_pairs=[("email", "lockuser"), ("password", "wrong")],
            headers={"X-Forwarded-For": "203.0.113.55"})
    r_locked = req("POST", "/login", form_pairs=[("email", "lockuser"), ("password", "LockUser-Strong-2026!")],
                   headers={"X-Forwarded-For": "203.0.113.55"})
    check("/login returns 429 + Retry-After when locked out",
          r_locked.status == 429 and int(r_locked.headers.get("Retry-After", "0")) > 0)
    r_py_locked = req("POST", "/py-login", form_pairs=[("email", "lockuser"), ("password", "LockUser-Strong-2026!")],
                      headers={"X-Forwarded-For": "203.0.113.55"})
    check("/py-login shares lockout (429)", r_py_locked.status == 429)
    limiter.reset()
    r_ok = req("POST", "/login", form_pairs=[("email", "lockuser"), ("password", "LockUser-Strong-2026!")],
               headers={"X-Forwarded-For": "203.0.113.55"})
    check("login succeeds again after lockout clears (302)", r_ok.status == 302)
finally:
    os.environ.pop("LOGIN_MAX_ATTEMPTS", None)
    os.environ.pop("LOGIN_LOCKOUT_SECONDS", None)

limiter.reset()
fp_statuses = [
    req("POST", "/forgot-password", form_pairs=[("identifier", "nobody@x.com")],
        headers={"X-Forwarded-For": "198.51.100.42"}).status
    for _ in range(6)
]
check("/forgot-password throttles 6th request with 429",
      fp_statuses[:5] == [200] * 5 and fp_statuses[5] == 429, str(fp_statuses))

# ── 4. Secure pyflash Cookie Parity ───────────────────────────────────────────
section("4. Secure pyflash cookie parity")
resp_http = Response.redirect("/")
set_flash(resp_http, "Hi", "ok", request=Request("GET", "/", {}, b""))
resp_https = Response.redirect("/")
set_flash(resp_https, "Hi", "ok", request=Request("GET", "/", {"X-Forwarded-Proto": "https"}, b""))
check("pyflash omits Secure on plain HTTP & sets Secure on HTTPS",
      "Secure" not in resp_http._cookies[0] and "; Secure" in resp_https._cookies[0])

# ── Summary ───────────────────────────────────────────────────────────────────
print()
if _failures:
    print(f"\033[91m  {len(_failures)} smoke check(s) FAILED:\033[0m")
    for name in _failures:
        print(f"    • {name}")
    sys.exit(1)
print("\033[92m  All Phase 2.5 smoke checks passed.\033[0m\n")
