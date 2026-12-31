"""
blocks/audit.py – Security & Admin Audit Event Log (py_audit_log table).

Tracks logins, failed logins, settings saves, customizer publishes, GDPR erasures,
and arbitrary plugin/admin security events.
"""

from __future__ import annotations

from datetime import datetime, timezone

from blocks.logger import get_logger
from database.orm import get_connection

log = get_logger("audit")
_TABLE = "py_audit_log"
_init_conn_ids: set[int] = set()


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def ensure_audit_table() -> None:
    conn = get_connection()
    cid = id(conn)
    if cid in _init_conn_ids:
        return
    dialect = getattr(conn, "dialect", "sqlite")
    pk = "INTEGER PRIMARY KEY AUTOINCREMENT" if dialect == "sqlite" else "BIGINT AUTO_INCREMENT PRIMARY KEY"
    conn.execute(
        f'CREATE TABLE IF NOT EXISTS "{_TABLE}" ('
        f"id {pk}, "
        "event_type TEXT NOT NULL, "
        "actor_id INTEGER, "
        "actor_email TEXT, "
        "ip TEXT, "
        "target_type TEXT, "
        "target_id TEXT, "
        "message TEXT, "
        "created_at TEXT NOT NULL"
        ")"
    )
    _init_conn_ids.add(cid)


def log_event(
    event_type: str,
    *,
    actor=None,
    actor_id: int | None = None,
    actor_email: str = "",
    ip: str = "",
    target_type: str = "",
    target_id: str | int = "",
    message: str = "",
) -> int:
    ensure_audit_table()
    uid = actor_id if actor_id is not None else (getattr(actor, "id", None) if actor is not None else None)
    email = actor_email or (getattr(actor, "email", "") if actor is not None else "")
    conn = get_connection()
    cur = conn.execute(
        f'INSERT INTO "{_TABLE}" '
        "(event_type, actor_id, actor_email, ip, target_type, target_id, message, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (
            str(event_type)[:80],
            uid,
            str(email)[:191],
            str(ip)[:64],
            str(target_type)[:64],
            str(target_id)[:64],
            str(message)[:1000],
            _utc_now(),
        ),
    )
    try:
        conn.commit()
    except Exception:
        pass
    log.info(f"audit[{event_type}] actor={email or uid or 'anon'} {message}")
    return int(getattr(cur, "lastrowid", 0) or 0)


def list_events(*, event_type: str | None = None, limit: int = 100, offset: int = 0) -> list[dict]:
    ensure_audit_table()
    conn = get_connection()
    limit = max(1, min(500, int(limit or 100)))
    offset = max(0, int(offset or 0))
    if event_type:
        rows = conn.execute(
            f'SELECT id, event_type, actor_id, actor_email, ip, target_type, target_id, message, created_at '
            f'FROM "{_TABLE}" WHERE event_type = ? ORDER BY id DESC LIMIT ? OFFSET ?',
            (event_type, limit, offset),
        ).fetchall()
    else:
        rows = conn.execute(
            f'SELECT id, event_type, actor_id, actor_email, ip, target_type, target_id, message, created_at '
            f'FROM "{_TABLE}" ORDER BY id DESC LIMIT ? OFFSET ?',
            (limit, offset),
        ).fetchall()
    return [
        {
            "id": r[0], "event_type": r[1], "actor_id": r[2], "actor_email": r[3],
            "ip": r[4], "target_type": r[5], "target_id": r[6], "message": r[7], "created_at": r[8],
        }
        for r in rows
    ]


def register_audit_hooks(hooks) -> None:
    def _ip(request) -> str:
        if request is None or not hasattr(request, "header"):
            return ""
        return (request.header("X-Forwarded-For", "").split(",")[0].strip()
                or request.header("X-Real-IP", "") or "")

    def _on_login_after(user, token=None, request=None) -> None:
        req = request if request is not None else (token if hasattr(token, "header") else None)
        log_event("auth.login", actor=user, ip=_ip(req), message="Signed in")

    hooks.add_hook("auth.login.after", _on_login_after)
    hooks.add_hook(
        "auth.login.failed",
        lambda email="", error="", request=None: log_event(
            "auth.login_failed", actor_email=str(email), ip=_ip(request), message=str(error)[:200]
        ),
    )
    hooks.add_hook(
        "auth.role_changed",
        lambda actor=None, target=None, old_role="", new_role="", request=None: log_event(
            "auth.role_changed", actor=actor, ip=_ip(request),
            target_type="user", target_id=getattr(target, "id", ""),
            message=f"Role changed {old_role} -> {new_role} for {getattr(target, 'email', '')}",
        ),
    )
    hooks.add_hook(
        "auth.password_reset",
        lambda user=None, request=None: log_event(
            "auth.password_reset", actor=user, ip=_ip(request),
            target_type="user", target_id=getattr(user, "id", ""),
            message="Password reset completed",
        ),
    )
    hooks.add_hook(
        "theme.activated",
        lambda theme=None: log_event(
            "theme.activated", target_type="theme",
            target_id=getattr(theme, "slug", str(theme or "")),
            message=f"Theme activated: {getattr(theme, 'slug', theme)}",
        ),
    )
    hooks.add_hook(
        "theme.edited",
        lambda slug="", filename="", request=None: log_event(
            "theme.edited", actor=getattr(request, "user", None), ip=_ip(request),
            target_type="theme", target_id=str(slug),
            message=f"Edited theme file {slug}/{filename}",
        ),
    )
    hooks.add_hook(
        "plugin.activated",
        lambda slug="", request=None: log_event(
            "plugin.activated", actor=getattr(request, "user", None), ip=_ip(request),
            target_type="plugin", target_id=str(slug), message=f"Plugin activated: {slug}",
        ),
    )
    hooks.add_hook(
        "plugin.deactivated",
        lambda slug="", request=None: log_event(
            "plugin.deactivated", actor=getattr(request, "user", None), ip=_ip(request),
            target_type="plugin", target_id=str(slug), message=f"Plugin deactivated: {slug}",
        ),
    )
    hooks.add_hook(
        "customizer.saved",
        lambda values, request=None: log_event(
            "customizer.saved", actor=getattr(request, "user", None),
            ip=_ip(request), message=f"Updated keys: {', '.join(sorted(values.keys()))[:200]}",
        ),
    )
    hooks.add_hook(
        "settings.saved",
        lambda group="", values=None, request=None: log_event(
            "settings.saved", actor=getattr(request, "user", None),
            ip=_ip(request), target_type="settings_group", target_id=str(group),
            message=f"Saved settings group '{group}'",
        ),
    )
    hooks.add_hook(
        "privacy.erase_personal_data",
        lambda email="", result=None: log_event(
            "privacy.erased", target_type="email", target_id=str(email),
            message=f"Anonymized personal data ({(result or {}).get('comments_anonymized', 0)} comment(s))",
        ),
    )
