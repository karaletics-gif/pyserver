"""
tests/smoke_phase6_db_reliability.py – Smoke tests for Phase 6.1:
  - Versioned `db_version` incremental migration runner (idempotency & N->N+1)
  - Thread-serialized `_MySQLConnection` with buffered cursors & reconnect-on-disconnect
    (plus verifying NO silent retry inside an active transaction)
  - Per-request `Setting.preload_autoload()` wired via AuthMiddleware (eliminating N+1 queries)

Run: python tests/smoke_phase6_db_reliability.py
"""

from __future__ import annotations

import os
import sys
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DB_PATH"] = ":memory:"

import app as _app
from cms.settings.model import Setting
from core.request import Request
from database.init_db import (
    CURRENT_DB_VERSION,
    _MIGRATIONS,
    get_db_version,
    init_db,
    register_migration,
    run_migrations,
)
from database.orm import _MySQLConnection, get_connection, transaction

PASS = "\033[92m✔\033[0m"
FAIL = "\033[91m✘\033[0m"
_failures: list[str] = []


def check(label: str, cond: bool, detail: str = "") -> None:
    print(f"  {PASS if cond else FAIL}  {label}" + (f"  [{detail}]" if detail else ""))
    if not cond:
        _failures.append(label)


def section(title: str) -> None:
    print(f"\n── {title} {'─' * max(0, 60 - len(title))}")


# ── 1. Versioned db_version Migrations ────────────────────────────────────────
section("1. Versioned db_version migrations")
ver = get_db_version()
check("fresh init_db sets db_version to CURRENT_DB_VERSION",
      ver == CURRENT_DB_VERSION, f"db_version={ver}")

# Calling run_migrations() again must be a no-op.
reapplied = run_migrations()
check("re-running run_migrations() skips already-applied versions", reapplied == [])

# Check lookup indexes created by v2 migration on SQLite.
idx_names = {
    r[0] for r in get_connection().execute(
        "SELECT name FROM sqlite_master WHERE type='index'"
    ).fetchall()
}
check("v2 migration created core lookup indexes",
      {"idx_py_posts_status_type", "idx_py_comments_post_app", "idx_py_options_autoload"}.issubset(idx_names),
      str(sorted(i for i in idx_names if i.startswith("idx_py_"))))

# Custom N->N+1 migration runs exactly once.
calls: list[str] = []
saved_migs = list(_MIGRATIONS)
test_ver = CURRENT_DB_VERSION + 1
try:
    register_migration(test_ver, "Smoke N->N+1 test", lambda: calls.append("ran"))
    first = run_migrations()
    second = run_migrations()
    check("N->N+1 migration runs once and advances db_version",
          first == [test_ver] and second == [] and calls == ["ran"] and get_db_version() == test_ver)
finally:
    _MIGRATIONS[:] = saved_migs
    Setting.set_value("db_version", str(CURRENT_DB_VERSION), group="system", autoload="yes")

# ── 2. _MySQLConnection Thread Safety, Buffered Cursor & Reconnect ────────────
section("2. _MySQLConnection locking, buffering & reconnect")
from mysql.connector import Error as MySQLError


class FakeRawCursor:
    def __init__(self, conn, dictionary=True):
        self.conn = conn
        self.with_rows = True
        self.rowcount = 1
        self.lastrowid = 99
        self.closed = False
        self._rows = [{"ID": 7, "NAME": "ok"}]

    def execute(self, sql, params):
        self.conn.exec_count += 1
        if self.conn.fail_next:
            self.conn.fail_next = False
            raise MySQLError(errno=2006, msg="MySQL server has gone away")
        self.conn.history.append(sql)

    def fetchall(self):
        return list(self._rows)

    def close(self):
        self.closed = True
        self.conn.closed_cursors += 1


class FakeRawMySQL:
    def __init__(self):
        self.exec_count = 0
        self.closed_cursors = 0
        self.pings = 0
        self.rollbacks = 0
        self.fail_next = False
        self.history = []

    def cursor(self, dictionary=True):
        return FakeRawCursor(self, dictionary=dictionary)

    def ping(self, reconnect=True, attempts=2, delay=0.1):
        self.pings += 1

    def commit(self):
        pass

    def rollback(self):
        self.rollbacks += 1

    def close(self):
        pass


raw = FakeRawMySQL()
wrapped = _MySQLConnection(raw)

# Normal buffered read closes underlying cursor eagerly.
cur = wrapped.execute('SELECT "ID", "NAME" FROM "py_users" WHERE "id" = ?', (7,))
row = cur.fetchone()
check("buffered MySQL cursor returns lowercased row & closes raw cursor immediately",
      row is not None and row["id"] == 7 and row["name"] == "ok" and raw.closed_cursors == 1)

# Transient disconnect outside transaction triggers ping(reconnect=True) + single retry.
raw.fail_next = True
cur2 = wrapped.execute("SELECT 1")
check("transient errno 2006 outside tx triggers reconnect and single retry",
      raw.pings == 1 and cur2.fetchone() is not None and raw.closed_cursors == 3)

# Concurrent thread execution serialized safely with RLock.
errors: list[Exception] = []
def worker():
    try:
        for _ in range(10):
            wrapped.execute("SELECT 1").fetchall()
    except Exception as exc:
        errors.append(exc)
threads = [threading.Thread(target=worker) for _ in range(4)]
for t in threads: t.start()
for t in threads: t.join()
check("concurrent threaded MySQL executes complete cleanly under RLock",
      not errors and raw.closed_cursors == 43)

# No silent retry inside active transaction.
import database.orm as _orm
old_get = _orm.get_connection
_orm.get_connection = lambda path=None: wrapped
try:
    tx_failed = False
    pings_before = raw.pings
    raw.fail_next = True
    try:
        with transaction():
            wrapped.execute("SELECT 1")
    except MySQLError:
        tx_failed = True
    check("errno 2006 inside active transaction does NOT retry and triggers rollback",
          tx_failed and raw.pings == pings_before and raw.rollbacks == 1)
finally:
    _orm.get_connection = old_get

# ── 3. Per-Request Setting.preload_autoload() Hook ────────────────────────────
section("3. Per-request Setting.preload_autoload() via AuthMiddleware")
Setting.set_value("autoload_probe_1", "alpha", group="general", autoload="yes")
Setting.set_value("autoload_probe_2", "beta", group="general", autoload="yes")
Setting.clear_cache()

# Dispatch a request through AuthMiddleware -> must warm Setting._cache.
resp = _app.logged.dispatch(Request("GET", "/api/health", {}, b""))
check("AuthMiddleware warms autoload cache per request",
      resp.status == 200
      and Setting._cache_conn_id == id(get_connection())
      and Setting._cache.get("autoload_probe_1") == "alpha"
      and Setting._cache.get("autoload_probe_2") == "beta")

# Confirm subsequent get_value() hits cache even if underlying DB row changes mid-request
# (until the next request calls preload_autoload()).
get_connection().execute(
    'UPDATE "py_options" SET "value" = ? WHERE "key" = ?', ("gamma", "autoload_probe_1")
)
check("get_value() serves warmed autoload cache without extra SQL read",
      Setting.get_value("autoload_probe_1") == "alpha")

_app.logged.dispatch(Request("GET", "/api/health", {}, b""))
check("next request refreshes autoload cache from DB",
      Setting.get_value("autoload_probe_1") == "gamma")

# ── Summary ───────────────────────────────────────────────────────────────────
print()
if _failures:
    print(f"\033[91m  {len(_failures)} smoke check(s) FAILED:\033[0m")
    for name in _failures:
        print(f"    • {name}")
    sys.exit(1)
print("\033[92m  All Phase 6.1 smoke checks passed.\033[0m\n")
