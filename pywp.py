"""
pywp.py – Stdlib WP-CLI equivalent for PyServer.

Usage:
  python pywp.py core info
  python pywp.py option get|set|delete <key> [value]
  python pywp.py post list|create|delete ...
  python pywp.py user list|create ...
  python pywp.py cache flush|stats
  python pywp.py cron list|run
  python pywp.py maintenance on|off|status
  python pywp.py search-replace <old> <new> [--dry-run]
  python pywp.py db backup|restore <path>
  python pywp.py export <output_xml>
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def _bootstrap() -> None:
    import app as _app  # noqa: F401  (initializes DB, schema, hooks, plugins)


def _out(data, as_json: bool) -> None:
    if as_json:
        print(json.dumps(data, indent=2, default=str))
    elif isinstance(data, str):
        print(data)
    elif isinstance(data, dict):
        for k, v in data.items():
            print(f"{k}: {v}")
    elif isinstance(data, list):
        for row in data:
            print(row)


def run_cli(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="pywp", description="PyServer CLI (WP-CLI equivalent)")
    parser.add_argument("--json", action="store_true", help="Output JSON")
    sub = parser.add_subparsers(dest="group", required=True)

    p_core = sub.add_parser("core")
    p_core.add_argument("action", choices=["version", "info"])

    p_opt = sub.add_parser("option")
    p_opt.add_argument("action", choices=["get", "set", "delete"])
    p_opt.add_argument("key")
    p_opt.add_argument("value", nargs="?")

    p_post = sub.add_parser("post")
    p_post.add_argument("action", choices=["list", "create", "delete"])
    p_post.add_argument("id", nargs="?")
    p_post.add_argument("--title", default="")
    p_post.add_argument("--body", default="")
    p_post.add_argument("--status", default="draft")
    p_post.add_argument("--type", default="post")
    p_post.add_argument("--author-id", type=int, default=1)

    p_user = sub.add_parser("user")
    p_user.add_argument("action", choices=["list", "create"])
    p_user.add_argument("--name", default="")
    p_user.add_argument("--email", default="")
    p_user.add_argument("--password", default="")
    p_user.add_argument("--role", default="subscriber")

    p_cache = sub.add_parser("cache")
    p_cache.add_argument("action", choices=["flush", "stats"])

    p_cron = sub.add_parser("cron")
    p_cron.add_argument("action", choices=["list", "run"])

    p_maint = sub.add_parser("maintenance")
    p_maint.add_argument("action", choices=["on", "off", "status"])

    p_sr = sub.add_parser("search-replace")
    p_sr.add_argument("search")
    p_sr.add_argument("replace")
    p_sr.add_argument("--dry-run", action="store_true")

    p_db = sub.add_parser("db")
    p_db.add_argument("action", choices=["backup", "restore"])
    p_db.add_argument("path")

    p_exp = sub.add_parser("export")
    p_exp.add_argument("path")

    args = parser.parse_args(argv)
    _bootstrap()

    from blocks.cache import wp_cache_flush, wp_cache_stats
    from blocks.cron import list_scheduled_events, run_due_events
    from cms.content.models import Post
    from cms.content.service import create_post, delete_post
    from cms.settings.model import Setting
    from cms.users.model import User
    from database.orm import QuerySet, get_connection
    from modules.admin.tools_services import export_wxr
    from modules.auth.service import register

    if args.group == "core":
        info = {
            "name": "PyServer",
            "version": "1.0.0",
            "python": sys.version.split()[0],
            "dialect": getattr(get_connection(), "dialect", "sqlite"),
            "site_name": Setting.get_value("site_name", "PyServer"),
        }
        _out(info if args.action == "info" else info["version"], args.json)
        return 0

    if args.group == "option":
        if args.action == "get":
            _out({args.key: Setting.get_value(args.key)}, args.json)
        elif args.action == "set":
            if args.value is None:
                parser.error("option set requires <value>")
            Setting.set_value(args.key, args.value)
            _out({"updated": args.key, "value": args.value}, args.json)
        else:
            deleted = Setting.objects.filter(key=args.key).delete()
            Setting.clear_cache()
            _out({"deleted": deleted, "key": args.key}, args.json)
        return 0

    if args.group == "post":
        if args.action == "list":
            qs = QuerySet(Post).filter(content_type=args.type)
            if args.status and args.status != "all":
                qs = qs.filter(status=args.status)
            rows = [{"id": p.id, "title": p.title, "slug": p.slug, "status": p.status} for p in qs.order_by("-id").all()]
            _out(rows, args.json)
        elif args.action == "create":
            if not args.title:
                parser.error("post create requires --title")
            p = create_post(args.title, args.body, args.author_id, status=args.status)
            _out({"id": p.id, "slug": p.slug, "status": p.status}, args.json)
        else:
            if not args.id:
                parser.error("post delete requires <id>")
            delete_post(int(args.id))
            _out({"deleted": int(args.id)}, args.json)
        return 0

    if args.group == "user":
        if args.action == "list":
            rows = [{"id": u.id, "email": u.email, "role": u.role, "name": u.display_name or u.name} for u in QuerySet(User).order_by("id").all()]
            _out(rows, args.json)
        else:
            if not (args.name and args.email and args.password):
                parser.error("user create requires --name, --email, --password")
            u = register(args.name, args.email, args.password, role=args.role)
            _out({"id": u.id, "email": u.email, "role": u.role}, args.json)
        return 0

    if args.group == "cache":
        if args.action == "flush":
            _out({"flushed": wp_cache_flush()}, args.json)
        else:
            _out(wp_cache_stats(), args.json)
        return 0

    if args.group == "cron":
        if args.action == "list":
            _out(list_scheduled_events(), args.json)
        else:
            _out({"executed": run_due_events()}, args.json)
        return 0

    if args.group == "maintenance":
        if args.action == "on":
            Setting.set_value("maintenance", "true", group="system")
            _out({"maintenance": True}, args.json)
        elif args.action == "off":
            Setting.set_value("maintenance", "false", group="system")
            _out({"maintenance": False}, args.json)
        else:
            on = str(Setting.get_value("maintenance", "false")).lower() in ("1", "true", "yes")
            _out({"maintenance": on}, args.json)
        return 0

    if args.group == "search-replace":
        conn = get_connection()
        changed = 0
        for p in QuerySet(Post).all():
            new_title = (p.title or "").replace(args.search, args.replace)
            new_body = (p.body or "").replace(args.search, args.replace)
            if new_title != (p.title or "") or new_body != (p.body or ""):
                changed += 1
                if not args.dry_run:
                    conn.execute(
                        f'UPDATE "{Post._table}" SET title = ?, body = ? WHERE id = ?',
                        (new_title, new_body, p.id),
                    )
        if not args.dry_run and changed:
            conn.commit()
        _out({"matched_rows": changed, "dry_run": args.dry_run}, args.json)
        return 0

    if args.group == "db":
        conn = get_connection()
        if getattr(conn, "dialect", "sqlite") != "sqlite":
            _out({"error": "SQL dump/restore built-in supports SQLite only; use mysqldump for MySQL."}, args.json)
            return 2
        raw_conn = getattr(conn, "_conn", conn)
        target = Path(args.path)
        if args.action == "backup":
            target.write_text("\n".join(raw_conn.iterdump()), encoding="utf-8")
            _out({"backup": str(target), "bytes": target.stat().st_size}, args.json)
        else:
            sql = target.read_text(encoding="utf-8")
            raw_conn.executescript(sql)
            _out({"restored": str(target)}, args.json)
        return 0

    if args.group == "export":
        xml = export_wxr(post_type="all", status="all")
        target = Path(args.path)
        target.write_text(xml, encoding="utf-8")
        _out({"exported": str(target), "bytes": target.stat().st_size}, args.json)
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(run_cli())
