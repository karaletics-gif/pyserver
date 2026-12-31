"""
modules/auth/app_passwords.py – WordPress-compatible Application Passwords.

Allows headless/API clients to authenticate via HTTP Basic Auth:
  Authorization: Basic base64(user_login:xxxx xxxx xxxx xxxx xxxx xxxx)

Raw passwords are shown once at creation time and stored salted+SHA-256-hashed
inside py_usermeta under key `_application_passwords`.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import string
import uuid as _uuid

from cms.users.model import User
from database.meta import get_meta, update_meta
from database.orm import QuerySet, _utc_now

_META_KEY = "_application_passwords"
_ALPHABET = string.ascii_letters + string.digits


def _normalize_password(raw: str) -> str:
    return "".join(ch for ch in (raw or "") if ch.isalnum())


def _hash_secret(salt: str, normalized: str) -> str:
    return hashlib.sha256(f"{salt}:{normalized}".encode("utf-8")).hexdigest()


def _load_records(user_id: int) -> list[dict]:
    raw = get_meta("user", user_id, _META_KEY)
    if not raw:
        return []
    try:
        data = json.loads(raw)
        return data if isinstance(data, list) else []
    except (ValueError, TypeError):
        return []


def _save_records(user_id: int, records: list[dict]) -> None:
    update_meta("user", user_id, _META_KEY, json.dumps(records))


def create_application_password(user_id: int, name: str) -> tuple[str, dict]:
    """Create a 24-char grouped application password; returns (raw_password, safe_info)."""
    label = (name or "").strip()[:80]
    if not label:
        raise ValueError("Application password name is required.")
    raw_plain = "".join(secrets.choice(_ALPHABET) for _ in range(24))
    grouped = " ".join(raw_plain[i:i + 4] for i in range(0, 24, 4))
    salt = secrets.token_hex(16)
    entry = {
        "uuid": str(_uuid.uuid4()),
        "name": label,
        "salt": salt,
        "hash": _hash_secret(salt, raw_plain),
        "created": _utc_now(),
        "last_used": None,
        "last_ip": "",
    }
    records = _load_records(user_id)
    records.append(entry)
    _save_records(user_id, records)
    return grouped, {k: v for k, v in entry.items() if k not in ("salt", "hash")}


def list_application_passwords(user_id: int) -> list[dict]:
    return [
        {k: v for k, v in entry.items() if k not in ("salt", "hash")}
        for entry in _load_records(user_id)
    ]


def revoke_application_password(user_id: int, password_uuid: str) -> bool:
    records = _load_records(user_id)
    kept = [r for r in records if r.get("uuid") != password_uuid]
    if len(kept) == len(records):
        return False
    _save_records(user_id, kept)
    return True


def revoke_all_application_passwords(user_id: int) -> int:
    records = _load_records(user_id)
    if not records:
        return 0
    _save_records(user_id, [])
    return len(records)


def extract_basic_auth(request) -> tuple[str, str] | None:
    """Parse HTTP Basic Auth header into (username, password), or None."""
    auth_header = request.header("Authorization", "") if hasattr(request, "header") else request.headers.get("Authorization", "")
    if not auth_header or not auth_header.lower().startswith("basic "):
        return None
    token = auth_header[6:].strip()
    try:
        decoded = base64.b64decode(token, validate=True).decode("utf-8")
    except Exception:
        return None
    if ":" not in decoded:
        return None
    user_id, _, password = decoded.partition(":")
    return user_id.strip(), password


def verify_application_password(identifier: str, raw_password: str, client_ip: str = "") -> User | None:
    """Authenticate an active user by email/username and application password."""
    ident = (identifier or "").strip().lower()
    normalized = _normalize_password(raw_password)
    if not ident or len(normalized) < 16:
        return None

    user = QuerySet(User).filter(email=ident, active=1).first()
    if user is None:
        user = QuerySet(User).filter(user_login=ident, active=1).first()
    if user is None:
        return None

    records = _load_records(user.id)
    for entry in records:
        salt = entry.get("salt", "")
        expected = entry.get("hash", "")
        if salt and expected and hmac.compare_digest(_hash_secret(salt, normalized), expected):
            entry["last_used"] = _utc_now()
            entry["last_ip"] = (client_ip or "")[:64]
            _save_records(user.id, records)
            return user
    return None
