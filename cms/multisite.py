"""
cms/multisite.py – Optional Multisite (Network) foundation for PyServer.

Creates WordPress-aligned global network tables on demand:
  py_site, py_blogs, py_sitemeta, py_registration_log, py_signups
and provides site resolution (subdomain + subdirectory), signup/activation,
and thread-local `switch_site(blog_id)` context manager.
"""

from __future__ import annotations

import secrets
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from core import config
from database.orm import get_connection

_tls = threading.local()
_init_conns: set[int] = set()


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def ensure_multisite_tables() -> None:
    conn = get_connection()
    cid = id(conn)
    if cid in _init_conns:
        return
    dialect = getattr(conn, "dialect", "sqlite")
    pk = "INTEGER PRIMARY KEY AUTOINCREMENT" if dialect == "sqlite" else "BIGINT AUTO_INCREMENT PRIMARY KEY"

    conn.execute(
        f'CREATE TABLE IF NOT EXISTS "py_site" (id {pk}, domain TEXT NOT NULL, path TEXT NOT NULL)'
    )
    conn.execute(
        f'CREATE TABLE IF NOT EXISTS "py_blogs" ('
        f"blog_id {pk}, site_id INTEGER NOT NULL DEFAULT 1, "
        "domain TEXT NOT NULL, path TEXT NOT NULL, title TEXT NOT NULL DEFAULT '', "
        "registered TEXT NOT NULL, last_updated TEXT NOT NULL, "
        "public INTEGER NOT NULL DEFAULT 1, archived INTEGER NOT NULL DEFAULT 0, deleted INTEGER NOT NULL DEFAULT 0)"
    )
    conn.execute(
        f'CREATE TABLE IF NOT EXISTS "py_sitemeta" ('
        f"meta_id {pk}, site_id INTEGER NOT NULL DEFAULT 1, meta_key TEXT NOT NULL, meta_value TEXT)"
    )
    conn.execute(
        f'CREATE TABLE IF NOT EXISTS "py_registration_log" ('
        f"id {pk}, email TEXT NOT NULL, ip TEXT NOT NULL DEFAULT '', blog_id INTEGER NOT NULL, date_registered TEXT NOT NULL)"
    )
    conn.execute(
        f'CREATE TABLE IF NOT EXISTS "py_signups" ('
        f"signup_id {pk}, domain TEXT NOT NULL, path TEXT NOT NULL, title TEXT NOT NULL DEFAULT '', "
        "user_login TEXT NOT NULL, user_email TEXT NOT NULL, registered TEXT NOT NULL, "
        "activated TEXT, active INTEGER NOT NULL DEFAULT 0, activation_key TEXT NOT NULL)"
    )
    # Seed default primary site (blog_id=1) if empty.
    cnt = conn.execute('SELECT COUNT(*) FROM "py_blogs"').fetchone()[0]
    if cnt == 0:
        now = _utc_now()
        conn.execute('INSERT INTO "py_site"(domain, path) VALUES (?, ?)', ("localhost", "/"))
        conn.execute(
            'INSERT INTO "py_blogs"(site_id, domain, path, title, registered, last_updated) VALUES (?, ?, ?, ?, ?, ?)',
            (1, "localhost", "/", "Primary Site", now, now),
        )
    try:
        conn.commit()
    except Exception:
        pass
    _init_conns.add(cid)


def get_current_blog_id() -> int:
    return int(getattr(_tls, "blog_id", 1) or 1)


@contextmanager
def switch_site(blog_id: int):
    """WordPress switch_to_blog() / restore_current_blog() equivalent."""
    prev = get_current_blog_id()
    _tls.blog_id = max(1, int(blog_id))
    try:
        yield _tls.blog_id
    finally:
        _tls.blog_id = prev


def get_site_upload_dir(blog_id: int | None = None) -> Path:
    bid = get_current_blog_id() if blog_id is None else int(blog_id)
    if bid <= 1:
        return config.UPLOAD_DIR
    return config.UPLOAD_DIR / "sites" / str(bid)


def _norm_path(path: str) -> str:
    p = "/" + (path or "/").strip("/")
    return p if p == "/" else p + "/"


def create_site(domain: str, path: str = "/", title: str = "", *, site_id: int = 1, owner_email: str = "", ip: str = "") -> dict[str, Any]:
    ensure_multisite_tables()
    dom = (domain or "localhost").strip().lower().split(":", 1)[0]
    np = _norm_path(path)
    now = _utc_now()
    conn = get_connection()
    cur = conn.execute(
        'INSERT INTO "py_blogs"(site_id, domain, path, title, registered, last_updated) VALUES (?, ?, ?, ?, ?, ?)',
        (int(site_id), dom, np, (title or dom)[:120], now, now),
    )
    bid = int(getattr(cur, "lastrowid", 0) or 0)
    if owner_email:
        conn.execute(
            'INSERT INTO "py_registration_log"(email, ip, blog_id, date_registered) VALUES (?, ?, ?, ?)',
            (owner_email.lower(), ip, bid, now),
        )
    try:
        conn.commit()
    except Exception:
        pass
    return get_site(bid) or {}


def list_sites() -> list[dict[str, Any]]:
    ensure_multisite_tables()
    rows = get_connection().execute(
        'SELECT blog_id, site_id, domain, path, title, registered, last_updated, public, archived, deleted '
        'FROM "py_blogs" ORDER BY blog_id ASC'
    ).fetchall()
    return [
        {
            "blog_id": r[0], "site_id": r[1], "domain": r[2], "path": r[3], "title": r[4],
            "registered": r[5], "last_updated": r[6], "public": bool(r[7]),
            "archived": bool(r[8]), "deleted": bool(r[9]),
        }
        for r in rows
    ]


def get_site(blog_id: int) -> dict[str, Any] | None:
    ensure_multisite_tables()
    r = get_connection().execute(
        'SELECT blog_id, site_id, domain, path, title, registered, last_updated, public, archived, deleted '
        'FROM "py_blogs" WHERE blog_id = ?',
        (int(blog_id),),
    ).fetchone()
    if not r:
        return None
    return {
        "blog_id": r[0], "site_id": r[1], "domain": r[2], "path": r[3], "title": r[4],
        "registered": r[5], "last_updated": r[6], "public": bool(r[7]),
        "archived": bool(r[8]), "deleted": bool(r[9]),
    }


def resolve_site(host: str, req_path: str = "/") -> dict[str, Any]:
    """Resolve matching site by domain + longest matching subdirectory path."""
    sites = [s for s in list_sites() if not s["deleted"]]
    dom = (host or "localhost").strip().lower().split(":", 1)[0]
    p = req_path if req_path.startswith("/") else "/" + req_path
    matches = []
    for s in sites:
        if s["domain"] == dom:
            if s["path"] == "/" or p == s["path"].rstrip("/") or p.startswith(s["path"]):
                matches.append(s)
    if matches:
        matches.sort(key=lambda s: len(s["path"]), reverse=True)
        return matches[0]
    return sites[0] if sites else {"blog_id": 1, "domain": "localhost", "path": "/", "title": "Primary Site"}


def create_signup(domain: str, path: str, user_login: str, user_email: str, *, title: str = "") -> dict[str, Any]:
    ensure_multisite_tables()
    key = secrets.token_urlsafe(24)
    now = _utc_now()
    dom = (domain or "localhost").strip().lower().split(":", 1)[0]
    np = _norm_path(path)
    conn = get_connection()
    cur = conn.execute(
        'INSERT INTO "py_signups"(domain, path, title, user_login, user_email, registered, active, activation_key) '
        "VALUES (?, ?, ?, ?, ?, ?, 0, ?)",
        (dom, np, title or dom, user_login.strip(), user_email.strip().lower(), now, key),
    )
    try:
        conn.commit()
    except Exception:
        pass
    return {"signup_id": int(getattr(cur, "lastrowid", 0) or 0), "activation_key": key, "domain": dom, "path": np}


def activate_signup(activation_key: str) -> dict[str, Any] | None:
    ensure_multisite_tables()
    conn = get_connection()
    r = conn.execute(
        'SELECT signup_id, domain, path, title, user_email, active FROM "py_signups" WHERE activation_key = ?',
        ((activation_key or "").strip(),),
    ).fetchone()
    if not r or int(r[5]) == 1:
        return None
    now = _utc_now()
    conn.execute('UPDATE "py_signups" SET active = 1, activated = ? WHERE signup_id = ?', (now, r[0]))
    try:
        conn.commit()
    except Exception:
        pass
    return create_site(r[1], r[2], title=r[3], owner_email=r[4])
