"""
blocks/cron.py – WordPress WP-Cron equivalent backed by py_options.cron.

Stores scheduled single and recurring events in DB option "cron", guards
concurrent runs with a process lock + DB "doing_cron" lease, and registers
default core jobs:
  - cron.publish_scheduled  (minutely) -> publish_due_scheduled_posts()
  - cron.publish_changesets (minutely) -> publish_due_changesets()
  - cron.purge_trash        (daily)    -> permanently deletes trash older than 30 days
  - cron.purge_transients   (daily)    -> purges expired transient entries
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from datetime import datetime, timedelta, timezone

from blocks.logger import get_logger
from cookie.hooks import hooks

log = get_logger("cron")

_CRON_LOCK = threading.Lock()
_LEASE_SECONDS = 60
_TRASH_RETENTION_DAYS = 30
_thread_started = False

DEFAULT_SCHEDULES: dict[str, dict] = {
    "minutely":   {"interval": 60,     "display": "Once Every Minute"},
    "hourly":     {"interval": 3600,   "display": "Once Hourly"},
    "twicedaily": {"interval": 43200,  "display": "Twice Daily"},
    "daily":      {"interval": 86400,  "display": "Once Daily"},
    "weekly":     {"interval": 604800, "display": "Once Weekly"},
}


def get_schedules() -> dict[str, dict]:
    merged = {k: dict(v) for k, v in DEFAULT_SCHEDULES.items()}
    return hooks.apply_filters("cron.schedules", merged)


def _args_key(args: list | tuple | None) -> str:
    raw = json.dumps(list(args or []), sort_keys=True, default=str)
    return hashlib.md5(raw.encode("utf-8")).hexdigest()


def _load_cron() -> dict[str, dict[str, dict[str, dict]]]:
    from cms.settings.model import Setting
    raw = Setting.get_value("cron", "{}") or "{}"
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except (ValueError, TypeError):
        return {}


def _save_cron(data: dict) -> None:
    from cms.settings.model import Setting
    Setting.set_value("cron", json.dumps(data, sort_keys=True), group="system")


def schedule_single_event(timestamp: int, hook_name: str, args: list | tuple | None = None) -> None:
    """Schedule a one-shot hook at unix *timestamp*."""
    ts_key = str(int(timestamp))
    akey = _args_key(args)
    data = _load_cron()
    bucket = data.setdefault(ts_key, {}).setdefault(hook_name, {})
    bucket[akey] = {"schedule": None, "interval": None, "args": list(args or [])}
    _save_cron(data)


def schedule_event(timestamp: int, recurrence: str, hook_name: str, args: list | tuple | None = None) -> None:
    """Schedule a recurring hook (*recurrence* in get_schedules())."""
    schedules = get_schedules()
    if recurrence not in schedules:
        raise ValueError(f"Unknown cron schedule: {recurrence!r}")
    interval = int(schedules[recurrence]["interval"])
    ts_key = str(int(timestamp))
    akey = _args_key(args)
    data = _load_cron()
    bucket = data.setdefault(ts_key, {}).setdefault(hook_name, {})
    bucket[akey] = {"schedule": recurrence, "interval": interval, "args": list(args or [])}
    _save_cron(data)


def next_scheduled(hook_name: str, args: list | tuple | None = None) -> int | None:
    """Return earliest scheduled unix timestamp for *hook_name* (and optional *args*)."""
    data = _load_cron()
    target_akey = _args_key(args) if args is not None else None
    found: list[int] = []
    for ts_key, hooks_map in data.items():
        if not isinstance(hooks_map, dict) or hook_name not in hooks_map:
            continue
        if target_akey is None or target_akey in hooks_map[hook_name]:
            try:
                found.append(int(ts_key))
            except ValueError:
                pass
    return min(found) if found else None


def unschedule_event(timestamp: int, hook_name: str, args: list | tuple | None = None) -> bool:
    """Remove a specific scheduled occurrence. Returns True if removed."""
    data = _load_cron()
    ts_key = str(int(timestamp))
    akey = _args_key(args)
    if ts_key not in data or hook_name not in data[ts_key] or akey not in data[ts_key][hook_name]:
        return False
    del data[ts_key][hook_name][akey]
    if not data[ts_key][hook_name]:
        del data[ts_key][hook_name]
    if not data[ts_key]:
        del data[ts_key]
    _save_cron(data)
    return True


def clear_scheduled_hook(hook_name: str) -> int:
    """Remove every scheduled occurrence of *hook_name*. Returns count removed."""
    data = _load_cron()
    removed = 0
    for ts_key in list(data.keys()):
        hooks_map = data.get(ts_key, {})
        if hook_name in hooks_map:
            removed += len(hooks_map[hook_name])
            del hooks_map[hook_name]
        if not hooks_map:
            del data[ts_key]
    if removed:
        _save_cron(data)
    return removed


def list_scheduled_events() -> list[dict]:
    """Return sorted flat list of scheduled events for admin/inspection."""
    data = _load_cron()
    events: list[dict] = []
    for ts_key, hooks_map in data.items():
        if not isinstance(hooks_map, dict):
            continue
        try:
            ts = int(ts_key)
        except ValueError:
            continue
        for hook_name, entries in hooks_map.items():
            if not isinstance(entries, dict):
                continue
            for meta in entries.values():
                events.append({
                    "timestamp": ts,
                    "hook": hook_name,
                    "schedule": meta.get("schedule"),
                    "interval": meta.get("interval"),
                    "args": meta.get("args", []),
                })
    events.sort(key=lambda e: (e["timestamp"], e["hook"]))
    return events


def _acquire_lease(now_ts: int) -> bool:
    from cms.settings.model import Setting
    raw = Setting.get_value("doing_cron", "0") or "0"
    try:
        lease_until = int(float(raw))
    except ValueError:
        lease_until = 0
    if lease_until > now_ts:
        return False
    Setting.set_value("doing_cron", str(now_ts + _LEASE_SECONDS), group="system")
    return True


def _release_lease() -> None:
    from cms.settings.model import Setting
    Setting.set_value("doing_cron", "0", group="system")


def run_due_events(*, now: int | None = None) -> list[str]:
    """Execute all due scheduled events with lock + DB lease protection."""
    now_ts = int(time.time() if now is None else now)
    if not _CRON_LOCK.acquire(blocking=False):
        return []
    executed: list[str] = []
    try:
        if not _acquire_lease(now_ts):
            return []
        data = _load_cron()
        due_keys = sorted(
            (k for k in data.keys() if k.isdigit() and int(k) <= now_ts),
            key=lambda k: int(k),
        )
        if not due_keys:
            return []

        to_run: list[tuple[str, list]] = []
        for ts_key in due_keys:
            hooks_map = data.pop(ts_key, {})
            for hook_name, entries in hooks_map.items():
                for akey, meta in entries.items():
                    args = meta.get("args", [])
                    to_run.append((hook_name, args))
                    interval = meta.get("interval")
                    if meta.get("schedule") and interval:
                        next_ts = now_ts + int(interval)
                        data.setdefault(str(next_ts), {}).setdefault(hook_name, {})[akey] = meta

        # Save updated schedule BEFORE running hooks so slow hooks cannot double-fire.
        _save_cron(data)

        for hook_name, args in to_run:
            try:
                hooks.run_hook(hook_name, *args)
                executed.append(hook_name)
            except Exception as exc:
                log.error(f"cron hook {hook_name!r} failed: {exc}")
        return executed
    finally:
        try:
            _release_lease()
        except Exception:
            pass
        _CRON_LOCK.release()


# ── Core scheduled jobs ───────────────────────────────────────────────────────

def _job_publish_scheduled() -> None:
    from cms.content.service import publish_due_scheduled_posts
    published = publish_due_scheduled_posts()
    if published:
        log.info(f"cron published {len(published)} scheduled post(s)")


def _job_purge_trash() -> None:
    from cms.content.models import Post
    from cms.content.service import delete_post
    from database.meta import get_meta
    from database.orm import QuerySet

    cutoff = (datetime.now(timezone.utc) - timedelta(days=_TRASH_RETENTION_DAYS)).strftime("%Y-%m-%d %H:%M:%S")
    trashed = QuerySet(Post).filter(status="trash").all()
    purged = 0
    for item in trashed:
        trashed_at = get_meta("post", item.id, "_wp_trash_meta_time") or ""
        stamp = (trashed_at or item.updated_at or item.created_at or "")[:19]
        if stamp and stamp <= cutoff:
            delete_post(item.id)
            purged += 1
    if purged:
        log.info(f"cron purged {purged} trashed item(s) older than {_TRASH_RETENTION_DAYS} days")


def _job_publish_changesets() -> None:
    from modules.admin.customizer import publish_due_changesets
    published = publish_due_changesets()
    if published:
        log.info(f"cron published {len(published)} scheduled changeset(s)")


def _job_purge_transients() -> None:
    from blocks.cache import purge_expired_transients
    purged = purge_expired_transients()
    if purged:
        log.info(f"cron purged {purged} expired transient(s)")


hooks.add_hook("cron.publish_scheduled", _job_publish_scheduled)
hooks.add_hook("cron.publish_changesets", _job_publish_changesets)
hooks.add_hook("cron.purge_trash", _job_purge_trash)
hooks.add_hook("cron.purge_transients", _job_purge_transients)


def ensure_default_events() -> None:
    """Register core recurring jobs if not already scheduled."""
    now_ts = int(time.time())
    if next_scheduled("cron.publish_scheduled") is None:
        schedule_event(now_ts + 60, "minutely", "cron.publish_scheduled")
    if next_scheduled("cron.publish_changesets") is None:
        schedule_event(now_ts + 60, "minutely", "cron.publish_changesets")
    if next_scheduled("cron.purge_trash") is None:
        schedule_event(now_ts + 86400, "daily", "cron.purge_trash")
    if next_scheduled("cron.purge_transients") is None:
        schedule_event(now_ts + 86400, "daily", "cron.purge_transients")


def is_cron_disabled() -> bool:
    return (os.environ.get("DISABLE_PY_CRON") or os.environ.get("DISABLE_WP_CRON") or "").lower() in ("1", "true", "yes")


def start_cron_thread(interval_seconds: int = 60) -> bool:
    """Start a single background daemon thread for due cron events."""
    global _thread_started
    if _thread_started or is_cron_disabled():
        return False
    ensure_default_events()
    _thread_started = True

    def _loop() -> None:
        while True:
            time.sleep(max(10, interval_seconds))
            try:
                run_due_events()
            except Exception as exc:
                log.error(f"cron daemon iteration failed: {exc}")

    t = threading.Thread(target=_loop, name="pyserver-cron", daemon=True)
    t.start()
    return True
