"""
scripts/verify_mysql.py – Live MySQL/MariaDB integration check (used by CI).

Requires DB_HOST, DB_PORT, DB_NAME, DB_USER, DB_PASSWORD in environment.
"""

from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from cms.content.models import Post
from cms.content.service import create_post
from cms.settings.model import Setting
from cms.users.model import User
from database.init_db import CURRENT_DB_VERSION, get_db_version, init_db
from database.orm import QuerySet, get_connection, transaction


def main() -> int:
    cfg = {
        "engine": "mysql",
        "host": os.environ.get("DB_HOST", "127.0.0.1"),
        "port": int(os.environ.get("DB_PORT", "3306")),
        "database": os.environ["DB_NAME"],
        "user": os.environ["DB_USER"],
        "password": os.environ.get("DB_PASSWORD", ""),
    }
    init_db(cfg, seed=False)
    assert get_db_version() >= CURRENT_DB_VERSION, "db_version not updated"

    # Re-running init_db must be idempotent.
    init_db(cfg, seed=False)
    assert get_db_version() >= CURRENT_DB_VERSION

    # Ping check & autoload cache check.
    conn = get_connection()
    assert conn.ping() is True
    Setting.set_value("mysql_ci_check", "ok", group="system", autoload="yes")
    loaded = Setting.preload_autoload()
    assert loaded.get("mysql_ci_check") == "ok"

    # Transaction rollback check.
    user = QuerySet(User).filter(email="mysql-ci@example.com").first()
    if user is None:
        user = User.objects.create(name="CI User", email="mysql-ci@example.com", password="x", role="admin")
    before = QuerySet(Post).count()
    try:
        with transaction():
            create_post("Rollback Test", "Body", user.id, status="draft", slug="ci-rollback-test")
            raise RuntimeError("force rollback")
    except RuntimeError:
        pass
    assert QuerySet(Post).count() == before, "transaction rollback failed on MySQL"

    # In[] empty filter must not emit invalid SQL `IN ()`.
    assert QuerySet(Post).filter(id__in=[]).all() == []

    print("MySQL live integration checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
