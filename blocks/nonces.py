"""
blocks/nonces.py – WordPress-compatible action-scoped, expiring HMAC nonces.

Nonces expire after 12–24 hours (two 12-hour ticks), are bound to (action,
user_id, session_token), and use constant-time HMAC-SHA256 verification.
"""

from __future__ import annotations

import hashlib
import hmac
import html as _html
import os
import time
from urllib.parse import urlencode

TICK_SECONDS = 12 * 3600
_EPHEMERAL_FALLBACK = os.urandom(32).hex()


def get_secret_key() -> str:
    """
    Return configured SECRET_KEY, or a lazily persisted DB-backed random key
    (py_options._secret_key), falling back to an ephemeral process key if DB
    is not yet initialized.
    """
    from core import config
    if config.SECRET_KEY:
        return config.SECRET_KEY
    try:
        from cms.settings.model import Setting
        existing = Setting.get_value("_secret_key")
        if existing:
            return existing
        generated = os.urandom(32).hex()
        Setting.set_value("_secret_key", generated, group="security", autoload="no")
        return generated
    except Exception:
        return _EPHEMERAL_FALLBACK


def _nonce_tick(offset: int = 0) -> int:
    return int(time.time() // TICK_SECONDS) + int(offset)


def _compute(action: str, tick: int, user_id: int, session_token: str) -> str:
    key = get_secret_key().encode("utf-8")
    msg = f"{tick}|{action}|{int(user_id)}|{session_token or ''}".encode("utf-8")
    return hmac.new(key, msg, hashlib.sha256).hexdigest()[:20]


def create_nonce(action: str, *, user_id: int = 0, session_token: str = "") -> str:
    """Create an action-scoped expiring nonce string."""
    return _compute(action, _nonce_tick(0), user_id, session_token)


def verify_nonce(nonce: str | None, action: str, *, user_id: int = 0, session_token: str = "") -> int | bool:
    """
    Verify *nonce* for *action*.
    Returns 1 if generated in current tick, 2 if in previous tick, else False.
    """
    if not nonce or not isinstance(nonce, str):
        return False
    cur = _compute(action, _nonce_tick(0), user_id, session_token)
    if hmac.compare_digest(cur, nonce):
        return 1
    prev = _compute(action, _nonce_tick(-1), user_id, session_token)
    if hmac.compare_digest(prev, nonce):
        return 2
    return False


def nonce_url(
    url: str,
    action: str,
    *,
    arg: str = "_wpnonce",
    user_id: int = 0,
    session_token: str = "",
) -> str:
    token = create_nonce(action, user_id=user_id, session_token=session_token)
    sep = "&" if "?" in url else "?"
    return f"{url}{sep}{urlencode({arg: token})}"


def nonce_field(
    action: str,
    *,
    name: str = "_wpnonce",
    user_id: int = 0,
    session_token: str = "",
) -> str:
    token = create_nonce(action, user_id=user_id, session_token=session_token)
    return f'<input type="hidden" name="{_html.escape(name, quote=True)}" value="{_html.escape(token, quote=True)}">'
