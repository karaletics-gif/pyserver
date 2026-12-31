"""
tests/smoke_phase1_infra_auth.py – End-to-end smoke tests for Phase 1.5:
Mail API, Outbound HTTP Client (w/ SSRF guard), DB-backed Cron scheduler
(incl. scheduled publish & 30-day trash purge + /py-cron.py), Forgot/Reset
Password, and Email Change Verification.

Run: python tests/smoke_phase1_infra_auth.py
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlencode, urlparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DB_PATH"] = ":memory:"
os.environ["MAIL_BACKEND"] = "memory"

import app as _app
from blocks.cron import (
    clear_scheduled_hook,
    ensure_default_events,
    list_scheduled_events,
    next_scheduled,
    run_due_events,
    schedule_event,
    schedule_single_event,
    unschedule_event,
)
from blocks.csrf import csrf_token_for
from blocks.http_client import HTTPError, SSRFBlockedError, remote_get, remote_post, validate_outbound_url
from blocks.mail import clear_outbox, get_outbox, send_mail
from cms.content.models import Post
from cms.content.service import create_post, get_post_by_slug, trash_post
from cms.settings.model import Setting
from cms.users.model import User
from cookie.hooks import hooks
from core.request import Request
from database.meta import update_meta
from database.orm import QuerySet
from modules.auth.service import AuthError, login, register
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


def req(method: str, path: str, form_pairs=None, headers=None, cookie: str = "", raw_body: bytes | None = None):
    h = dict(headers or {})
    body = b""
    if raw_body is not None:
        body = raw_body
    elif form_pairs is not None:
        body = urlencode(form_pairs, doseq=True).encode()
        h.setdefault("Content-Type", "application/x-www-form-urlencoded")
    if cookie:
        h["Cookie"] = f"pysess={cookie}"
    return _app.logged.dispatch(Request(method, path, h, body))


# ── 1. Mail API (blocks/mail.py) ──────────────────────────────────────────────
section("1. Mail API")
clear_outbox()
sent_events: list[str] = []
hooks.add_hook("mail.sent", lambda p: sent_events.append(p["subject"]))
ok = send_mail(
    "user@example.com",
    "Hello\r\nBcc: evil@attacker.test",
    "Plain text",
    html="<b>HTML body</b>",
    attachments=[("note.txt", b"hello", "text/plain")],
)
box = get_outbox()
check("send_mail captures message in memory outbox", ok and len(box) == 1)
check("strips CR/LF from subject header", "\r" not in box[0]["subject"] and "\n" not in box[0]["subject"])
check("stores html & attachment metadata", box[0]["html"] == "<b>HTML body</b>" and box[0]["attachments"] == ["note.txt"])
check("mail.sent hook fired", len(sent_events) == 1)
check("empty recipient returns False", not send_mail([], "No one", "body"))

def _cancel_mail(payload):
    return False
hooks.add_filter("mail.pre_send", _cancel_mail)
try:
    check("mail.pre_send returning False cancels send", not send_mail("a@b.com", "Cancelled", "x") and len(get_outbox()) == 1)
finally:
    hooks.remove_filter("mail.pre_send", _cancel_mail)

# ── 2. Outbound HTTP Client & SSRF Guard ──────────────────────────────────────
section("2. Outbound HTTP client & SSRF protection")
for bad_url in (
    "file:///etc/passwd",
    "ftp://example.com/a",
    "http://127.0.0.1/",
    "http://localhost:8080/",
    "http://169.254.169.254/latest/meta-data/",
    "http://10.0.0.1/",
    "http://192.168.1.5/",
    "http://[::1]/",
    "http://[::ffff:127.0.0.1]/",
):
    blocked = False
    try:
        validate_outbound_url(bad_url)
    except SSRFBlockedError:
        blocked = True
    check(f"blocks {bad_url}", blocked)

check("allows public IPv4 literal validation", validate_outbound_url("https://93.184.216.34/path").startswith("https://"))

class _LocalHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/big":
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"x" * 2048)
        else:
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"ok": True, "path": self.path}).encode())

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length)
        self.send_response(201)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        pass

srv = HTTPServer(("127.0.0.1", 0), _LocalHandler)
port = srv.server_address[1]
t = threading.Thread(target=srv.serve_forever, daemon=True)
t.start()
try:
    r_get = remote_get(f"http://127.0.0.1:{port}/ping?a=1", allow_private=True)
    check("remote_get succeeds with allow_private=True", r_get.ok and r_get.json()["ok"] is True)
    r_post = remote_post(f"http://127.0.0.1:{port}/echo", json_body={"msg": "hi"}, allow_private=True)
    check("remote_post sends JSON body", r_post.status == 201 and r_post.json()["msg"] == "hi")
    cap_err = False
    try:
        remote_get(f"http://127.0.0.1:{port}/big", max_bytes=128, allow_private=True)
    except HTTPError:
        cap_err = True
    check("max_bytes enforces response size cap", cap_err)
    default_blocked = False
    try:
        remote_get(f"http://127.0.0.1:{port}/ping")
    except SSRFBlockedError:
        default_blocked = True
    check("remote_get blocks 127.0.0.1 by default", default_blocked)
finally:
    srv.shutdown()

# ── 3. Cron Scheduler & /py-cron.py ───────────────────────────────────────────
section("3. Cron scheduler & /py-cron.py")
fired: list[str] = []
hooks.add_hook("test.single", lambda x: fired.append(f"single:{x}"))
hooks.add_hook("test.recur", lambda: fired.append("recur"))
hooks.add_hook("test.boom", lambda: (_ for _ in ()).throw(RuntimeError("boom")))

base_ts = int(time.time())
schedule_single_event(base_ts - 5, "test.single", ["ok"])
schedule_event(base_ts - 2, "hourly", "test.recur")
schedule_single_event(base_ts - 1, "test.boom")
schedule_single_event(base_ts + 9999, "test.single", ["later"])

check("next_scheduled finds earliest occurrence", next_scheduled("test.single") == base_ts - 5)
ran = run_due_events(now=base_ts)
check("run_due_events ran due hooks & survived exception",
      "single:ok" in fired and "recur" in fired and "single:later" not in fired and "test.boom" not in ran)
check("recurring hook rescheduled +3600s", next_scheduled("test.recur") == base_ts + 3600)
check("future single event still queued", next_scheduled("test.single") == base_ts + 9999)
check("clear_scheduled_hook removes remaining entries", clear_scheduled_hook("test.single") == 1)
check("unschedule_event removes recurring event",
      unschedule_event(base_ts + 3600, "test.recur") and next_scheduled("test.recur") is None)

# Default core jobs: scheduled publish & 30-day trash purge
admin = User.objects.get(email="alice@example.com")
due_post = create_post(
    "Cron Scheduled", "Auto published", admin.id, status="future",
    scheduled_at=(datetime.now(timezone.utc) - timedelta(minutes=2)).strftime("%Y-%m-%d %H:%M:%S"),
)
old_trash = trash_post(create_post("Old Trash", "Bye", admin.id, status="draft").id, changed_by=admin.id)
fresh_trash = trash_post(create_post("Fresh Trash", "Keep", admin.id, status="draft").id, changed_by=admin.id)
old_stamp = (datetime.now(timezone.utc) - timedelta(days=35)).strftime("%Y-%m-%d %H:%M:%S")
update_meta("post", old_trash.id, "_wp_trash_meta_time", old_stamp)

ensure_default_events()
check("default cron events registered",
      any(e["hook"] == "cron.publish_scheduled" for e in list_scheduled_events())
      and any(e["hook"] == "cron.purge_trash" for e in list_scheduled_events()))
run_due_events(now=int(time.time()) + 86401)
check("cron.publish_scheduled published due future post",
      get_post_by_slug(due_post.slug).status == "published")
check("cron.purge_trash deleted 35-day-old trash & kept fresh trash",
      QuerySet(Post).filter(id=old_trash.id).first() is None
      and QuerySet(Post).filter(id=fresh_trash.id).first() is not None)

# /py-cron.py endpoint + CRON_SECRET guard
os.environ["CRON_SECRET"] = "my-secret-token"
try:
    check("/py-cron.py rejects wrong token (403)", req("GET", "/py-cron.py?token=wrong").status == 403)
    r_cron = req("POST", "/py-cron.py", headers={"X-Cron-Token": "my-secret-token"})
    check("/py-cron.py accepts matching X-Cron-Token (200)", r_cron.status == 200 and json.loads(r_cron.body)["ok"] is True)
finally:
    os.environ.pop("CRON_SECRET", None)

# ── 4. Forgot / Reset Password ────────────────────────────────────────────────
section("4. Forgot & reset password flow")
clear_outbox()
user = register("Reset User", "reset.me@example.com", "OldPass-Strong-2026!", role="subscriber", username="resetme")
old_tok = sessions.create(user_id=user.id, email=user.email, role=user.role, name=user.name)

check("login page links to /forgot-password", "/forgot-password" in req("GET", "/login").body)
r_fg_get = req("GET", "/forgot-password")
check("GET /forgot-password issues pycsrf cookie",
      r_fg_get.status == 200 and any(c.startswith("pycsrf=") for c in r_fg_get._cookies))

r_unknown = req("POST", "/forgot-password", form_pairs=[("identifier", "nobody@example.com")])
check("unknown user gets generic message & sends no email",
      r_unknown.status == 200 and "If an account matches" in r_unknown.body and len(get_outbox()) == 0)

r_known = req("POST", "/forgot-password", form_pairs=[("identifier", "resetme")])
box = get_outbox()
check("known username triggers reset email", r_known.status == 200 and len(box) == 1 and box[0]["to"] == ["reset.me@example.com"])
# Extract reset key from emailed link
email_text = box[0]["text"]
reset_line = [ln.strip() for ln in email_text.splitlines() if "/reset-password?" in ln][0]
qs = parse_qs(urlparse(reset_line).query)
raw_key = qs["key"][0]
fresh_u = QuerySet(User).get(id=user.id)
check("DB stores hashed token, not raw token",
      bool(fresh_u.user_activation_key) and raw_key not in fresh_u.user_activation_key)

check("bad reset key shows invalid message",
      "invalid or has expired" in req("GET", "/reset-password?login=resetme&key=bogus").body.lower())
check("valid reset key renders password form",
      "new_password" in req("GET", f"/reset-password?login=resetme&key={raw_key}").body)

r_mismatch = req("POST", "/reset-password", form_pairs=[
    ("login", "resetme"), ("key", raw_key),
    ("new_password", "NewPass-Strong-2026!"), ("confirm_password", "Different-2026!"),
])
check("mismatched reset passwords return 400", r_mismatch.status == 400)

r_reset_ok = req("POST", "/reset-password", form_pairs=[
    ("login", "resetme"), ("key", raw_key),
    ("new_password", "NewPass-Strong-2026!"), ("confirm_password", "NewPass-Strong-2026!"),
])
check("valid reset redirects to /login (302)", r_reset_ok.status == 302 and r_reset_ok.headers.get("Location") == "/login")
check("reset revokes existing session", sessions.get(old_tok) is None)
check("reset clears activation key (single-use)", QuerySet(User).get(id=user.id).user_activation_key == "")
old_blocked = False
try:
    login("resetme", "OldPass-Strong-2026!")
except AuthError:
    old_blocked = True
check("old password rejected after reset", old_blocked)
u_new, u_tok = login("resetme", "NewPass-Strong-2026!")
check("new password works after reset", u_new.id == user.id)

# ── 5. Email Change Verification ──────────────────────────────────────────────
section("5. Email change verification via /py-admin/profile.py")
clear_outbox()
u_csrf = csrf_token_for(Request("GET", "/", {"Cookie": f"pysess={u_tok}"}))
r_prof = req("POST", "/py-admin/profile.py", form_pairs=[
    ("first_name", "Reset"), ("last_name", "User"), ("nickname", "ResetU"),
    ("display_name", "Reset User"), ("email", "new.email@example.com"),
    ("user_url", ""), ("bio", ""), ("_csrf", u_csrf),
], cookie=u_tok)
check("profile email change keeps old email until verified",
      r_prof.status == 302 and QuerySet(User).get(id=user.id).email == "reset.me@example.com")
box = get_outbox()
check("confirmation email sent to new address", len(box) == 1 and box[0]["to"] == ["new.email@example.com"])
check("profile page displays pending email notice",
      "new.email@example.com" in req("GET", "/py-admin/profile.py", cookie=u_tok).body)

# Cancel & re-request flow
req("POST", "/py-admin/profile.py", form_pairs=[("action", "cancel_email_change"), ("_csrf", u_csrf)], cookie=u_tok)
check("cancel_email_change clears pending notice",
      "Pending change to" not in req("GET", "/py-admin/profile.py", cookie=u_tok).body)

clear_outbox()
req("POST", "/py-admin/profile.py", form_pairs=[
    ("first_name", "Reset"), ("last_name", "User"), ("nickname", "ResetU"),
    ("display_name", "Reset User"), ("email", "verified@example.com"),
    ("user_url", ""), ("bio", ""), ("_csrf", u_csrf),
], cookie=u_tok)
v_line = [ln.strip() for ln in get_outbox()[0]["text"].splitlines() if "/account/verify-email?" in ln][0]
v_tok = parse_qs(urlparse(v_line).query)["token"][0]
check("wrong verify token does not update email",
      req("GET", "/account/verify-email?token=bad", cookie=u_tok).status == 302
      and QuerySet(User).get(id=user.id).email == "reset.me@example.com")
r_vok = req("GET", f"/account/verify-email?token={v_tok}", cookie=u_tok)
check("valid verify token updates user.email & live session",
      r_vok.status == 302
      and QuerySet(User).get(id=user.id).email == "verified@example.com"
      and sessions.get(u_tok)["email"] == "verified@example.com")

# Maintenance mode bypasses forgot-password, reset-password, py-cron.py
Setting.set_value("maintenance", "true")
try:
    check("maintenance mode allows /forgot-password & /py-cron.py",
          req("GET", "/forgot-password").status == 200 and req("GET", "/py-cron.py").status == 200)
finally:
    Setting.set_value("maintenance", "false")

# ── Summary ───────────────────────────────────────────────────────────────────
print()
if _failures:
    print(f"\033[91m  {len(_failures)} smoke check(s) FAILED:\033[0m")
    for name in _failures:
        print(f"    • {name}")
    sys.exit(1)
print("\033[92m  All Phase 1.5 smoke checks passed.\033[0m\n")
