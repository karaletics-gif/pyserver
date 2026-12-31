"""
cms/users/avatar.py – Gravatar avatar helper (WordPress get_avatar_url() equivalent).

Uses SHA-256 email hashing per Gravatar's modern API and honors the
`avatar.url` filter hook for plugins/custom uploaded avatars.
"""

from __future__ import annotations

import hashlib
import html as _html
from urllib.parse import urlencode

from cookie.hooks import hooks


def _extract_email(email_or_user) -> str:
    if isinstance(email_or_user, str):
        return email_or_user.strip().lower()
    return (getattr(email_or_user, "email", "") or "").strip().lower()


def get_avatar_url(
    email_or_user,
    *,
    size: int = 96,
    default: str = "identicon",
    rating: str = "g",
) -> str:
    email = _extract_email(email_or_user)
    digest = hashlib.sha256(email.encode("utf-8")).hexdigest() if email else ("0" * 64)
    sz = max(1, min(512, int(size)))
    qs = urlencode({"s": sz, "d": default, "r": rating})
    url = f"https://gravatar.com/avatar/{digest}?{qs}"
    return hooks.apply_filters("avatar.url", url, email_or_user, sz)


def get_avatar_html(
    email_or_user,
    *,
    size: int = 48,
    alt: str = "",
    css_class: str = "py-avatar",
) -> str:
    url = get_avatar_url(email_or_user, size=size)
    label = alt or getattr(email_or_user, "display_name", "") or getattr(email_or_user, "name", "") or "Avatar"
    return (
        f'<img src="{_html.escape(url, quote=True)}" alt="{_html.escape(label, quote=True)}" '
        f'width="{int(size)}" height="{int(size)}" class="{_html.escape(css_class, quote=True)}" '
        f'loading="lazy" decoding="async" style="border-radius:50%;vertical-align:middle">'
    )
