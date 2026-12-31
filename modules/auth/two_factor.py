"""
modules/auth/two_factor.py – Optional RFC 6238 TOTP 2FA & single-use backup codes.

Pure stdlib implementation (hmac, hashlib, base64, struct, secrets, time).
Hooks into `auth.login.allowed` so users with `_2fa_enabled == "1"` must supply
a valid `totp_code` form field or `X-TOTP-Code` HTTP header during login.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import struct
import time
from urllib.parse import quote

from database.meta import delete_meta, get_meta, update_meta

_ENABLED_KEY = "_2fa_enabled"
_SECRET_KEY = "_2fa_secret"
_BACKUP_KEY = "_2fa_backup_codes"
_PENDING_KEY = "_2fa_pending_secret"


def generate_totp_secret(length_bytes: int = 20) -> str:
    """Generate a Base32-encoded RFC 6238 shared secret (no padding)."""
    return base64.b32encode(secrets.token_bytes(length_bytes)).decode("ascii").rstrip("=")


def _decode_secret(secret: str) -> bytes:
    cleaned = "".join((secret or "").upper().split())
    pad = (-len(cleaned)) % 8
    return base64.b32decode(cleaned + ("=" * pad), casefold=True)


def totp_code(secret: str, *, for_time: float | None = None, step: int = 30, digits: int = 6) -> str:
    ts = int(time.time() if for_time is None else for_time)
    counter = struct.pack(">Q", ts // step)
    key = _decode_secret(secret)
    digest = hmac.new(key, counter, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code_int = (struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF) % (10 ** digits)
    return str(code_int).zfill(digits)


def verify_totp(secret: str, code: str, *, for_time: float | None = None, window: int = 1, step: int = 30) -> bool:
    candidate = "".join(ch for ch in str(code or "") if ch.isdigit())
    if len(candidate) != 6 or not secret:
        return False
    now_ts = int(time.time() if for_time is None else for_time)
    try:
        for delta in range(-window, window + 1):
            expected = totp_code(secret, for_time=now_ts + (delta * step), step=step)
            if hmac.compare_digest(candidate, expected):
                return True
    except Exception:
        return False
    return False


def provisioning_uri(secret: str, account: str, issuer: str = "PyServer") -> str:
    label = quote(f"{issuer}:{account}")
    return f"otpauth://totp/{label}?secret={quote(secret)}&issuer={quote(issuer)}&digits=6&period=30"


def _hash_backup(code: str) -> str:
    normalized = "".join(ch for ch in (code or "").upper() if ch.isalnum())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def generate_backup_codes(count: int = 8) -> list[str]:
    return [f"{secrets.token_hex(2).upper()}-{secrets.token_hex(2).upper()}" for _ in range(max(1, count))]


def is_2fa_enabled(user_id: int) -> bool:
    return get_meta("user", int(user_id), _ENABLED_KEY) == "1"


def enable_2fa(user_id: int, secret: str | None = None) -> dict:
    uid = int(user_id)
    sec = secret or generate_totp_secret()
    codes = generate_backup_codes(8)
    update_meta("user", uid, _SECRET_KEY, sec)
    update_meta("user", uid, _BACKUP_KEY, json.dumps([_hash_backup(c) for c in codes]))
    update_meta("user", uid, _ENABLED_KEY, "1")
    return {"secret": sec, "backup_codes": codes}


def disable_2fa(user_id: int) -> None:
    uid = int(user_id)
    delete_meta("user", uid, _ENABLED_KEY)
    delete_meta("user", uid, _SECRET_KEY)
    delete_meta("user", uid, _BACKUP_KEY)
    delete_meta("user", uid, _PENDING_KEY)


def start_2fa_setup(user_id: int, account: str, issuer: str = "PyServer") -> dict:
    """Create and persist a pending TOTP secret without enabling 2FA yet."""
    uid = int(user_id)
    sec = generate_totp_secret()
    update_meta("user", uid, _PENDING_KEY, sec)
    return {"secret": sec, "uri": provisioning_uri(sec, account, issuer=issuer)}


def get_pending_2fa_setup(user_id: int, account: str, issuer: str = "PyServer") -> dict | None:
    sec = get_meta("user", int(user_id), _PENDING_KEY) or ""
    if not sec:
        return None
    return {"secret": sec, "uri": provisioning_uri(sec, account, issuer=issuer)}


def cancel_2fa_setup(user_id: int) -> None:
    delete_meta("user", int(user_id), _PENDING_KEY)


def confirm_2fa_setup(user_id: int, code: str, *, for_time: float | None = None) -> dict | None:
    """Verify *code* against the pending secret; enable 2FA and return backup codes on match."""
    uid = int(user_id)
    sec = get_meta("user", uid, _PENDING_KEY) or ""
    if not sec or not verify_totp(sec, code, for_time=for_time):
        return None
    delete_meta("user", uid, _PENDING_KEY)
    return enable_2fa(uid, secret=sec)


def count_backup_codes(user_id: int) -> int:
    stored = get_meta("user", int(user_id), _BACKUP_KEY) or "[]"
    try:
        hashes = json.loads(stored)
        return len(hashes) if isinstance(hashes, list) else 0
    except (ValueError, TypeError):
        return 0


def reset_backup_codes(user_id: int, count: int = 8) -> list[str]:
    """Replace single-use backup codes for a user who currently has 2FA enabled."""
    uid = int(user_id)
    if not is_2fa_enabled(uid):
        raise ValueError("Two-factor authentication is not enabled.")
    codes = generate_backup_codes(count)
    update_meta("user", uid, _BACKUP_KEY, json.dumps([_hash_backup(c) for c in codes]))
    return codes


def verify_user_2fa(user_id: int, code: str, *, for_time: float | None = None) -> bool:
    uid = int(user_id)
    if not is_2fa_enabled(uid):
        return True
    raw = (code or "").strip()
    if not raw:
        return False
    secret = get_meta("user", uid, _SECRET_KEY) or ""
    if verify_totp(secret, raw, for_time=for_time):
        return True

    # Fallback: single-use backup code.
    stored = get_meta("user", uid, _BACKUP_KEY) or "[]"
    try:
        hashes = json.loads(stored)
    except (ValueError, TypeError):
        hashes = []
    if isinstance(hashes, list):
        target = _hash_backup(raw)
        for idx, h in enumerate(hashes):
            if hmac.compare_digest(target, str(h)):
                del hashes[idx]
                update_meta("user", uid, _BACKUP_KEY, json.dumps(hashes))
                return True
    return False


def _login_2fa_filter(allowed, user, request):
    if allowed is not True or user is None:
        return allowed
    if not is_2fa_enabled(user.id):
        return True
    code = ""
    if request is not None:
        code = (
            request.form.get("totp_code", "")
            or (request.header("X-TOTP-Code", "") if hasattr(request, "header") else "")
        )
    if verify_user_2fa(user.id, code):
        return True
    return "Two-factor authentication code required or invalid."


def register_2fa_hook(hooks) -> None:
    hooks.add_filter("auth.login.allowed", _login_2fa_filter, priority=20)
