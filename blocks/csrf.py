"""
core/csrf.py – double-submit CSRF protection.

How it works
------------
1. On every GET response, a random token is stored in the session.
2. POST forms include the token in a hidden field <input name="_csrf">.
3. Before processing any POST/PUT/DELETE, validate the submitted token
   against the session token.
4. Mismatch → 403 Forbidden.

Usage
-----
    from core.csrf import csrf_token_for, validate_csrf, CSRFError

    # In a GET handler – get the token to embed in the form:
    token = csrf_token_for(request)

    # In a POST handler – validate before processing:
    try:
        validate_csrf(request)
    except CSRFError:
        return Response.html("<h1>403 Invalid CSRF token</h1>", status=403)

    # Or use the decorator:
    @csrf_protect
    def my_post_handler(request): ...

    # Template helper (theme.py or base_ctx):
    ctx["csrf_token"] = csrf_token_for(request)
    # Template: <input type="hidden" name="_csrf" value="<?= csrf_token ?>">
"""

from __future__ import annotations

import hmac
import os
import functools
from core import config
from core.response import Response


_SESSION_KEY = "csrf_token"
_FORM_FIELD  = "_csrf"
_ANON_COOKIE = "pycsrf"
_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS", "TRACE"})


class CSRFError(Exception):
    pass


def _extract_anon_cookie(request) -> str:
    raw = request.headers.get("Cookie", "")
    for part in raw.split(";"):
        part = part.strip()
        if part.startswith(f"{_ANON_COOKIE}="):
            return part[len(_ANON_COOKIE) + 1:]
    return ""


def issue_anon_csrf(request, response: Response) -> str:
    """Ensure a pre-session double-submit CSRF cookie exists for anonymous auth forms."""
    existing = _extract_anon_cookie(request)
    if existing:
        return existing
    token = os.urandom(16).hex()
    secure = "; Secure" if (
        config.SECURE_COOKIES == "true"
        or (config.SECURE_COOKIES == "auto" and request.headers.get("X-Forwarded-Proto", "").lower() == "https")
    ) else ""
    response.set_cookie(f"{_ANON_COOKIE}={token}; Max-Age=3600; Path=/; HttpOnly; SameSite=Lax{secure}")
    return token


def csrf_token_for(request) -> str:
    """
    Return the CSRF token for this session (or pre-session pycsrf cookie),
    creating one inside an active session if needed.
    """
    from modules.auth.sessions import sessions

    # Extract session token from cookie/header
    token = sessions.extract_token(request)
    if not token:
        return _extract_anon_cookie(request)

    data = sessions.get(token)
    if data is None:
        return _extract_anon_cookie(request)

    if _SESSION_KEY not in data:
        csrf = os.urandom(16).hex()
        sessions.update(token, **{_SESSION_KEY: csrf})
    else:
        csrf = data[_SESSION_KEY]

    return csrf


def validate_csrf(request) -> None:
    """
    Raise CSRFError if the submitted _csrf token doesn't match the session
    (or the pre-session pycsrf cookie). Safe methods are always allowed.
    Header-authenticated API requests (X-Session-Token) are exempt from CSRF.
    """
    if request.method in _SAFE_METHODS:
        return

    if getattr(request, "_auth_via_app_password", False):
        return

    from modules.auth.sessions import sessions
    if hasattr(sessions, "uses_header_token") and sessions.uses_header_token(request):
        return

    expected = csrf_token_for(request)
    if not expected:
        if config.STRICT_ANON_CSRF:
            raise CSRFError("CSRF token missing.")
        return

    submitted = (
        request.form.get(_FORM_FIELD, "")
        or request.headers.get("X-CSRF-Token", "")
    )

    if not hmac.compare_digest(expected, submitted):
        raise CSRFError("CSRF token invalid or missing.")


def csrf_protect(handler):
    """Decorator: validate CSRF on unsafe methods, 403 on failure."""
    @functools.wraps(handler)
    def wrapper(request, **kwargs):
        try:
            validate_csrf(request)
        except CSRFError:
            return Response.html(
                "<h1>403 – Invalid or missing CSRF token</h1>"
                "<p><a href='javascript:history.back()'>Go back</a></p>",
                status=403,
            )
        return handler(request, **kwargs)
    return wrapper
