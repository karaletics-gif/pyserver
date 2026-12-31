"""
database/orm.py – a minimal SQLite ORM.

Design
------
  Field          Descriptor that holds column metadata (type, constraints).
  ModelMeta      Metaclass that collects Field declarations into _fields.
  Model          Base class every table inherits from.
  QuerySet       Lazy, chainable query builder returned by Model.objects.
  ConnectionPool Thin wrapper that keeps one sqlite3 connection per DB path.

Usage
-----
    from database.orm import Model, Field, connect

    connect("app.db")          # call once at startup

    class User(Model):
        name  = Field("TEXT", nullable=False)
        email = Field("TEXT", nullable=False, unique=True)
        age   = Field("INTEGER", default=0)

    User.create_table()

    alice = User.objects.create(name="Alice", email="alice@example.com", age=30)
    user  = User.objects.get(id=alice.id)
    users = User.objects.filter(age__gte=18).order_by("name").all()
    User.objects.filter(id=alice.id).update(age=31)
    User.objects.filter(id=alice.id).delete()
"""

from __future__ import annotations

import sqlite3
import re
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator

TABLE_PREFIX = "py_"
_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(tzinfo=None).isoformat(sep=" ", timespec="seconds")


def _check_ident(name: str) -> str:
    if not _IDENT_RE.fullmatch(name):
        raise ValueError(f"Invalid SQL identifier: {name!r}")
    return name


def _translate_mysql_sql(sql: str) -> str:
    """Translate SQLite-style quotes and ? placeholders outside single-quoted literals."""
    out: list[str] = []
    in_str = False
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch == "'":
            out.append(ch)
            if in_str and i + 1 < n and sql[i + 1] == "'":
                out.append("'")
                i += 2
                continue
            in_str = not in_str
            i += 1
        elif not in_str and ch == "?":
            out.append("%s")
            i += 1
        elif not in_str and ch == '"':
            j = sql.find('"', i + 1)
            if j != -1 and _IDENT_RE.fullmatch(sql[i + 1:j]):
                out.append("`" + sql[i + 1:j] + "`")
                i = j + 1
            else:
                out.append(ch)
                i += 1
        else:
            out.append(ch)
            i += 1
    translated = "".join(out)
    return re.sub(r"CREATE INDEX IF NOT EXISTS", "CREATE INDEX", translated, flags=re.I)


_tx_state = threading.local()


def _in_transaction() -> bool:
    return getattr(_tx_state, "depth", 0) > 0


def _maybe_commit(conn=None) -> None:
    if not _in_transaction():
        (conn or get_connection()).commit()


@contextmanager
def transaction():
    """Run multiple ORM statements atomically, rolling back on exception."""
    conn = get_connection()
    raw = getattr(conn, "_connection", conn)
    depth = getattr(_tx_state, "depth", 0)
    _tx_state.depth = depth + 1
    try:
        yield conn
        if depth == 0:
            conn.commit()
    except Exception:
        if depth == 0:
            try:
                if hasattr(conn, "rollback"):
                    conn.rollback()
                else:
                    raw.rollback()
            except Exception:
                pass
        raise
    finally:
        _tx_state.depth = depth


# ─────────────────────────────────────────────────────────────────────────────
# Connection pool  (one connection per db path, thread-safe)
# ─────────────────────────────────────────────────────────────────────────────

class _Pool:
    def __init__(self) -> None:
        self._lock  = threading.Lock()
        self._conns: dict[str, Any] = {}
        self._default: str | None = None

    def connect(self, path: str = ":memory:", default: bool = True) -> sqlite3.Connection:
        with self._lock:
            if path not in self._conns:
                conn = sqlite3.connect(path, check_same_thread=False)
                conn.row_factory = sqlite3.Row
                conn.execute("PRAGMA journal_mode=WAL")
                conn.execute("PRAGMA foreign_keys=ON")
                self._conns[path] = conn
            if default or self._default is None:
                self._default = path
            return self._conns[path]

    def connect_mysql(self, config: dict[str, Any], default: bool = True):
        import mysql.connector

        key = "mysql://{}:{}/{}".format(
            config.get("host", "127.0.0.1"), config.get("port", 3306), config["database"]
        )
        with self._lock:
            if key not in self._conns:
                raw = mysql.connector.connect(
                    host=config.get("host", "127.0.0.1"),
                    port=int(config.get("port", 3306)),
                    user=config["user"],
                    password=config["password"],
                    database=config["database"],
                    charset="utf8mb4",
                    autocommit=False,
                )
                self._conns[key] = _MySQLConnection(raw)
            if default or self._default is None:
                self._default = key
            return self._conns[key]

    def get(self, path: str | None = None):
        key = path or self._default
        if key is None or key not in self._conns:
            raise RuntimeError(
                "No database connected. Call connect() before using the ORM."
            )
        return self._conns[key]

    def close(self, path: str | None = None) -> None:
        key = path or self._default
        with self._lock:
            if key and key in self._conns:
                self._conns[key].close()
                del self._conns[key]
                if self._default == key:
                    self._default = next(iter(self._conns), None)


pool = _Pool()


def connect(path: str = ":memory:", default: bool = True):
    """Open (or reuse) a connection to *path*. Call once at app startup."""
    return pool.connect(path, default=default)


def connect_mysql(config: dict[str, Any], default: bool = True):
    """Connect the ORM to a configured MySQL or MariaDB database."""
    return pool.connect_mysql(config, default=default)


def get_connection(path: str | None = None):
    return pool.get(path)


class _MySQLRow(dict):
    def __init__(self, row):
        super().__init__((str(key).lower(), value) for key, value in row.items())

    def __getitem__(self, key):
        if isinstance(key, int):
            return tuple(self.values())[key]
        return super().__getitem__(str(key).lower())


class _MySQLCursor:
    def __init__(self, cursor, *, rows: list | None = None, rowcount: int = 0, lastrowid=None):
        self._cursor = cursor
        self._rows = rows
        self._idx = 0
        self.rowcount = rowcount if rows is not None else cursor.rowcount
        self.lastrowid = lastrowid if rows is not None else cursor.lastrowid

    def fetchone(self):
        if self._rows is not None:
            if self._idx >= len(self._rows):
                return None
            row = self._rows[self._idx]
            self._idx += 1
            return row
        row = self._cursor.fetchone()
        return _MySQLRow(row) if row is not None else None

    def fetchall(self):
        if self._rows is not None:
            remaining = self._rows[self._idx:]
            self._idx = len(self._rows)
            return remaining
        return [_MySQLRow(row) for row in self._cursor.fetchall()]

    def close(self) -> None:
        if self._cursor is not None:
            try:
                self._cursor.close()
            except Exception:
                pass


_MYSQL_DISCONNECT_ERRNOS = frozenset({2006, 2013, 2055})


class _MySQLConnection:
    """Thread-serialized MySQL connection wrapper with reconnect-on-disconnect retry."""

    dialect = "mysql"

    def __init__(self, connection):
        self._connection = connection
        self._lock = threading.RLock()

    def _reconnect(self) -> None:
        ping = getattr(self._connection, "ping", None)
        if callable(ping):
            ping(reconnect=True, attempts=2, delay=0.1)

    def _run_once(self, sql: str, params: tuple):
        from mysql.connector import Error

        cursor = self._connection.cursor(dictionary=True)
        try:
            cursor.execute(sql, params)
            has_rows = getattr(cursor, "with_rows", None)
            if has_rows is True:
                rows = [_MySQLRow(r) for r in cursor.fetchall()]
                rowcount = cursor.rowcount
                lastrowid = cursor.lastrowid
                cursor.close()
                return _MySQLCursor(None, rows=rows, rowcount=rowcount, lastrowid=lastrowid)
            if has_rows is False:
                rowcount = cursor.rowcount
                lastrowid = cursor.lastrowid
                cursor.close()
                return _MySQLCursor(None, rows=[], rowcount=rowcount, lastrowid=lastrowid)
            return _MySQLCursor(cursor)
        except Error as exc:
            try:
                cursor.close()
            except Exception:
                pass
            if exc.errno == 1061 and sql.lstrip().upper().startswith("CREATE INDEX "):
                return _MySQLCursor(_EmptyMySQLCursor())
            raise
        except Exception:
            try:
                cursor.close()
            except Exception:
                pass
            raise

    def execute(self, sql: str, params=()):
        from mysql.connector import Error

        translated = _translate_mysql_sql(sql)
        p_tuple = tuple(params)
        with self._lock:
            try:
                return self._run_once(translated, p_tuple)
            except Error as exc:
                # Retry once on transient connection loss ONLY outside an active transaction.
                if exc.errno in _MYSQL_DISCONNECT_ERRNOS and not _in_transaction():
                    self._reconnect()
                    return self._run_once(translated, p_tuple)
                raise

    def commit(self):
        with self._lock:
            self._connection.commit()

    def rollback(self):
        with self._lock:
            self._connection.rollback()

    def ping(self) -> bool:
        with self._lock:
            try:
                self._reconnect()
                return True
            except Exception:
                return False

    def close(self):
        with self._lock:
            self._connection.close()


class _EmptyMySQLCursor:
    rowcount = 0
    lastrowid = None

    def close(self):
        pass

    def fetchone(self):
        return None

    def fetchall(self):
        return []


# ─────────────────────────────────────────────────────────────────────────────
# Field descriptor
# ─────────────────────────────────────────────────────────────────────────────

class Field:
    """
    Declares one column on a Model.

    Parameters
    ----------
    col_type  : SQLite type keyword ("TEXT", "INTEGER", "REAL", "BLOB").
    primary_key : make this the PRIMARY KEY (auto-assigned to 'id' if not set).
    nullable  : allow NULL  (default True).
    unique    : add UNIQUE constraint.
    default   : Python default value (stored as SQL DEFAULT literal).
    index     : create an index for faster lookups.
    """

    # Injected by ModelMeta after class creation
    name: str = ""

    def __init__(
        self,
        col_type: str = "TEXT",
        *,
        primary_key: bool = False,
        nullable:    bool = True,
        unique:      bool = False,
        default:     Any  = None,
        index:       bool = False,
    ) -> None:
        self.col_type    = col_type.upper()
        self.primary_key = primary_key
        self.nullable    = nullable
        self.unique      = unique
        self.default     = default
        self.index       = index

    def sql_definition(self, dialect: str = "sqlite") -> str:
        col_type = self.col_type
        if dialect == "mysql":
            if self.primary_key:
                col_type = "BIGINT"
            elif self.col_type == "TEXT" and (self.unique or self.index):
                col_type = "VARCHAR(191)"
            elif self.col_type == "TEXT":
                col_type = "LONGTEXT"
            elif self.col_type == "INTEGER":
                col_type = "BIGINT"
        quote = "`" if dialect == "mysql" else '"'
        parts = [f"{quote}{self.name}{quote}", col_type]
        if self.primary_key:
            parts.append("PRIMARY KEY" if dialect == "mysql" else "PRIMARY KEY AUTOINCREMENT")
            if dialect == "mysql":
                parts.append("AUTO_INCREMENT")
        if not self.nullable and not self.primary_key:
            parts.append("NOT NULL")
        if self.unique:
            parts.append("UNIQUE")
        if self.default is not None and not (
            dialect == "mysql" and isinstance(self.default, str)
        ):
            parts.append(f"DEFAULT {self._sql_default()}")
        return " ".join(parts)

    def _sql_default(self) -> str:
        d = self.default
        if isinstance(d, str):
            return f"'{d}'"
        if isinstance(d, bool):
            return "1" if d else "0"
        return str(d)

    # Descriptor protocol – only used for type-annotation style access
    def __set_name__(self, owner: type, name: str) -> None:
        self.name = name

    def __repr__(self) -> str:
        return f"Field({self.col_type}, name={self.name!r})"


# ─────────────────────────────────────────────────────────────────────────────
# QuerySet  (lazy, chainable)
# ─────────────────────────────────────────────────────────────────────────────

_OPS = {
    "eq":  "=",  "ne": "!=",
    "lt":  "<",  "lte": "<=",
    "gt":  ">",  "gte": ">=",
    "like": "LIKE",
    "in":  "IN",
    "isnull": "IS NULL",
}

_META_TABLES = {
    "posts":    ("postmeta", "post_id"),
    "users":    ("usermeta", "user_id"),
    "comments": ("commentmeta", "comment_id"),
    "terms":    ("termmeta", "term_id"),
}

_ALLOWED_JOIN_TYPES = frozenset({"INNER", "LEFT", "RIGHT"})
_ALLOWED_META_COMPARE = frozenset({"=", "!=", "<", "<=", ">", ">=", "LIKE", "IN", "EXISTS", "NOT EXISTS"})
_ALLOWED_TAX_FIELDS = frozenset({"slug", "term_id", "name"})
_ALLOWED_TAX_OPS = frozenset({"IN", "NOT IN"})


def _compile_lookup(raw_key: str, val: Any, table: str = "") -> tuple[str, list]:
    """Compile one Django-style field lookup (e.g. title__like='%a%') safely."""
    if "__" in raw_key:
        col, op_name = raw_key.rsplit("__", 1)
    else:
        col, op_name = raw_key, "eq"
    col = _check_ident(col)
    op = _OPS.get(op_name)
    if op is None:
        raise ValueError(f"Unknown lookup: {op_name!r}. Valid: {list(_OPS)}")
    qcol = f'"{_check_ident(table)}"."{col}"' if table else f'"{col}"'
    if op_name == "isnull":
        return f'{qcol} IS {"NULL" if val else "NOT NULL"}', []
    if op_name == "in":
        vals = list(val)
        if not vals:
            return "1 = 0", []
        placeholders = ",".join("?" * len(vals))
        return f"{qcol} IN ({placeholders})", vals
    return f"{qcol} {op} ?", [val]


class Q:
    """Composable SQL filter expression supporting AND (&), OR (|), and NOT (~)."""

    def __init__(self, _op: str = "AND", _children: list | None = None, _negated: bool = False, **kwargs) -> None:
        self._op = _op
        self._children = list(_children) if _children is not None else list(kwargs.items())
        self._negated = _negated

    def _combine(self, other: Q, op: str) -> Q:
        if not isinstance(other, Q):
            raise TypeError(f"Expected Q object, got {type(other).__name__}")
        return Q(_op=op, _children=[self, other])

    def __and__(self, other: Q) -> Q:
        return self._combine(other, "AND")

    def __or__(self, other: Q) -> Q:
        return self._combine(other, "OR")

    def __invert__(self) -> Q:
        return Q(_op=self._op, _children=self._children, _negated=not self._negated)

    def compile(self, table: str = "") -> tuple[str, list]:
        parts: list[str] = []
        params: list[Any] = []
        for child in self._children:
            if isinstance(child, Q):
                frag, sub_params = child.compile(table=table)
                if frag:
                    parts.append(f"({frag})")
                    params.extend(sub_params)
            else:
                k, v = child
                frag, sub_params = _compile_lookup(k, v, table=table)
                parts.append(frag)
                params.extend(sub_params)
        if not parts:
            return "", []
        joined = f" {self._op} ".join(parts)
        if self._negated:
            joined = f"NOT ({joined})"
        return joined, params


class QuerySet:
    """
    Lazy SQL query builder.  Nothing hits the DB until you call
    .all(), .first(), .get(), .count(), .update(), or .delete().

    Filtering
    ---------
    Lookups use Django-style double-underscore suffixes and optional Q objects:

        .filter(age__gte=18)                              → WHERE age >= 18
        .filter(Q(title__like="%a%") | Q(body__like="%a%"))
        .meta_query("featured", "1")
        .tax_query("category", ["news"])
    """

    def __init__(self, model: type[Model]) -> None:
        self._model    = model
        self._wheres:  list[tuple[str, list]]  = []  # (sql_fragment, params)
        self._joins:   list[str]               = []
        self._distinct: bool                   = False
        self._order:   list[str]               = []
        self._limit_:  int | None              = None
        self._offset_: int | None              = None

    # ── Cloning helpers ───────────────────────────────────────────────────────

    def _clone(self) -> QuerySet:
        q = QuerySet(self._model)
        q._wheres   = list(self._wheres)
        q._joins    = list(self._joins)
        q._distinct = self._distinct
        q._order    = list(self._order)
        q._limit_   = self._limit_
        q._offset_  = self._offset_
        return q

    # ── Public chainable methods ──────────────────────────────────────────────

    def filter(self, *q_objs: Q, **kwargs) -> QuerySet:
        """Add WHERE clauses (Q objects and/or keyword lookups). Immutable chain."""
        q = self._clone()
        table = self._model._table
        for expr in q_objs:
            if not isinstance(expr, Q):
                raise TypeError(f"Positional filter arguments must be Q objects, got {type(expr).__name__}")
            frag, params = expr.compile(table=table)
            if frag:
                q._wheres.append((f"({frag})", params))
        for raw_key, val in kwargs.items():
            frag, params = _compile_lookup(raw_key, val, table=table)
            q._wheres.append((frag, params))
        return q

    def exclude(self, *q_objs: Q, **kwargs) -> QuerySet:
        """Negate a filter. exclude(active=True) → WHERE NOT ("tbl"."active" = 1)."""
        q = self._clone()
        sub = QuerySet(self._model).filter(*q_objs, **kwargs)
        if sub._wheres:
            frag, params = self._merge_wheres(sub._wheres)
            q._wheres.append((f"NOT ({frag})", params))
        return q

    def distinct(self) -> QuerySet:
        """Emit SELECT DISTINCT rows."""
        q = self._clone()
        q._distinct = True
        return q

    def join(
        self,
        table: str,
        on_left: str,
        on_right: str,
        *,
        join_type: str = "INNER",
        alias: str | None = None,
    ) -> QuerySet:
        """Add a validated JOIN against *table* on base.on_left = target.on_right."""
        jtype = (join_type or "INNER").strip().upper()
        if jtype not in _ALLOWED_JOIN_TYPES:
            raise ValueError(f"Unsupported join_type {join_type!r}. Valid: {sorted(_ALLOWED_JOIN_TYPES)}")
        base = _check_ident(self._model._table)
        target = _check_ident(table)
        target_ref = _check_ident(alias) if alias else target
        left_col = _check_ident(on_left)
        right_col = _check_ident(on_right)
        alias_sql = f' AS "{target_ref}"' if alias else ""
        q = self._clone()
        q._joins.append(f'{jtype} JOIN "{target}"{alias_sql} ON "{base}"."{left_col}" = "{target_ref}"."{right_col}"')
        return q

    def meta_query(
        self,
        key: str,
        value: Any = None,
        *,
        compare: str = "=",
        meta_table: str | None = None,
        fk_col: str | None = None,
    ) -> QuerySet:
        """Filter rows by an EXISTS / NOT EXISTS subquery against their metadata table."""
        op = (compare or "=").strip().upper()
        if op not in _ALLOWED_META_COMPARE:
            raise ValueError(f"Unsupported meta compare {compare!r}. Valid: {sorted(_ALLOWED_META_COMPARE)}")
        base = _check_ident(self._model._table)
        unprefixed = base[len(TABLE_PREFIX):] if TABLE_PREFIX and base.startswith(TABLE_PREFIX) else base
        if meta_table is None or fk_col is None:
            inferred = _META_TABLES.get(unprefixed)
            if not inferred:
                raise ValueError(f"No default meta table for {base!r}; pass meta_table and fk_col explicitly.")
            meta_table = meta_table or f"{TABLE_PREFIX}{inferred[0]}"
            fk_col = fk_col or inferred[1]
        mt = _check_ident(meta_table)
        fk = _check_ident(fk_col)
        q = self._clone()
        if op == "NOT EXISTS":
            q._wheres.append((
                f'NOT EXISTS (SELECT 1 FROM "{mt}" WHERE "{mt}"."{fk}" = "{base}"."id" AND "{mt}"."meta_key" = ?)',
                [key],
            ))
        elif op == "EXISTS":
            q._wheres.append((
                f'EXISTS (SELECT 1 FROM "{mt}" WHERE "{mt}"."{fk}" = "{base}"."id" AND "{mt}"."meta_key" = ?)',
                [key],
            ))
        elif op == "IN":
            vals = list(value) if value is not None else []
            if not vals:
                q._wheres.append(("1 = 0", []))
            else:
                ph = ",".join("?" * len(vals))
                q._wheres.append((
                    f'EXISTS (SELECT 1 FROM "{mt}" WHERE "{mt}"."{fk}" = "{base}"."id" '
                    f'AND "{mt}"."meta_key" = ? AND "{mt}"."meta_value" IN ({ph}))',
                    [key, *vals],
                ))
        else:
            q._wheres.append((
                f'EXISTS (SELECT 1 FROM "{mt}" WHERE "{mt}"."{fk}" = "{base}"."id" '
                f'AND "{mt}"."meta_key" = ? AND "{mt}"."meta_value" {op} ?)',
                [key, value],
            ))
        return q

    def tax_query(
        self,
        taxonomy: str,
        terms: list | tuple | set,
        *,
        field: str = "slug",
        operator: str = "IN",
    ) -> QuerySet:
        """Filter rows by taxonomy membership using EXISTS / NOT EXISTS subqueries."""
        f_col = (field or "slug").strip()
        if f_col not in _ALLOWED_TAX_FIELDS:
            raise ValueError(f"Unsupported tax field {field!r}. Valid: {sorted(_ALLOWED_TAX_FIELDS)}")
        op = (operator or "IN").strip().upper()
        if op not in _ALLOWED_TAX_OPS:
            raise ValueError(f"Unsupported tax operator {operator!r}. Valid: {sorted(_ALLOWED_TAX_OPS)}")
        vals = list(terms or [])
        q = self._clone()
        if not vals:
            if op == "IN":
                q._wheres.append(("1 = 0", []))
            return q
        base = _check_ident(self._model._table)
        tr = _check_ident(f"{TABLE_PREFIX}term_relationships")
        tt = _check_ident(f"{TABLE_PREFIX}term_taxonomy")
        tm = _check_ident(f"{TABLE_PREFIX}terms")
        ph = ",".join("?" * len(vals))
        prefix = "NOT " if op == "NOT IN" else ""
        q._wheres.append((
            f'{prefix}EXISTS (SELECT 1 FROM "{tr}" '
            f'INNER JOIN "{tt}" ON "{tt}"."term_taxonomy_id" = "{tr}"."term_taxonomy_id" '
            f'INNER JOIN "{tm}" ON "{tm}"."term_id" = "{tt}"."term_id" '
            f'WHERE "{tr}"."object_id" = "{base}"."id" AND "{tt}"."taxonomy" = ? '
            f'AND "{tm}"."{f_col}" IN ({ph}))',
            [taxonomy, *vals],
        ))
        return q

    def order_by(self, *fields: str) -> QuerySet:
        """
        Pass field names; prefix with '-' for DESC.
          .order_by("name")    → ORDER BY "tbl"."name" ASC
          .order_by("-created")→ ORDER BY "tbl"."created" DESC
        """
        q = self._clone()
        tbl = _check_ident(self._model._table)
        for f in fields:
            if f.startswith("-"):
                q._order.append(f'"{tbl}"."{_check_ident(f[1:])}" DESC')
            else:
                q._order.append(f'"{tbl}"."{_check_ident(f)}" ASC')
        return q

    def limit(self, n: int) -> QuerySet:
        q = self._clone(); q._limit_ = n; return q

    def offset(self, n: int) -> QuerySet:
        q = self._clone(); q._offset_ = n; return q

    # ── Terminal methods (hit the DB) ─────────────────────────────────────────

    def all(self) -> list[Model]:
        """Return all matching rows as Model instances."""
        sql, params = self._select_sql()
        rows = self._execute(sql, params).fetchall()
        return [self._model._from_row(r) for r in rows]

    def first(self) -> Model | None:
        rows = self.limit(1).all()
        return rows[0] if rows else None

    def get(self, **kwargs) -> Model:
        """
        Return exactly one row.
        Raises DoesNotExist / MultipleObjectsReturned on mismatches.
        """
        results = self.filter(**kwargs).all()
        if not results:
            raise self._model.DoesNotExist(
                f"{self._model.__name__} matching {kwargs} does not exist."
            )
        if len(results) > 1:
            raise self._model.MultipleObjectsReturned(
                f"get() returned {len(results)} rows for {kwargs}."
            )
        return results[0]

    def count(self) -> int:
        where_sql, params = self._merge_wheres(self._wheres)
        tbl = _check_ident(self._model._table)
        count_expr = f'COUNT(DISTINCT "{tbl}"."id")' if (self._joins or self._distinct) else "COUNT(*)"
        sql = f'SELECT {count_expr} FROM "{tbl}"'
        if self._joins:
            sql += " " + " ".join(self._joins)
        if where_sql:
            sql += f" WHERE {where_sql}"
        row = self._execute(sql, params).fetchone()
        return row[0]

    def exists(self) -> bool:
        return self.count() > 0

    def create(self, **kwargs) -> Model:
        """INSERT a new row and return the saved instance."""
        instance = self._model(**kwargs)
        instance.save()
        return instance

    def update(self, **kwargs) -> int:
        """
        UPDATE matching rows.  Returns number of rows affected.
        Does NOT auto-set updated_at – models do that in save().
        """
        if not kwargs:
            return 0
        sets   = ", ".join(f'"{_check_ident(k)}" = ?' for k in kwargs)
        params = list(kwargs.values())
        where_sql, where_params = self._merge_wheres(self._wheres)
        sql = f"UPDATE {self._model._table} SET {sets}"
        if where_sql:
            sql += f" WHERE {where_sql}"
        params += where_params
        cur = self._execute(sql, params)
        _maybe_commit()
        return cur.rowcount

    def delete(self) -> int:
        """DELETE matching rows. Returns number of rows deleted."""
        where_sql, params = self._merge_wheres(self._wheres)
        sql = f"DELETE FROM {self._model._table}"
        if where_sql:
            sql += f" WHERE {where_sql}"
        cur = self._execute(sql, params)
        _maybe_commit()
        return cur.rowcount

    def values(self, *fields: str) -> list[dict]:
        """Return list of dicts with only the requested fields."""
        tbl = _check_ident(self._model._table)
        cols = ", ".join(f'"{tbl}"."{_check_ident(f)}"' for f in fields) if fields else f'"{tbl}".*'
        where_sql, params = self._merge_wheres(self._wheres)
        distinct_sql = "DISTINCT " if self._distinct else ""
        sql = f'SELECT {distinct_sql}{cols} FROM "{tbl}"'
        if self._joins:
            sql += " " + " ".join(self._joins)
        if where_sql:
            sql += f" WHERE {where_sql}"
        if self._order:
            sql += f" ORDER BY {', '.join(self._order)}"
        if self._limit_ is not None:
            sql += f" LIMIT {self._limit_}"
        if self._offset_ is not None:
            sql += f" OFFSET {self._offset_}"
        rows = self._execute(sql, params).fetchall()
        return [dict(r) for r in rows]

    # ── Iteration shortcut ────────────────────────────────────────────────────

    def __iter__(self) -> Iterator[Model]:
        return iter(self.all())

    def __len__(self) -> int:
        return self.count()

    def __repr__(self) -> str:
        return f"<QuerySet [{self._model.__name__}] wheres={self._wheres}>"

    # ── Internal helpers ──────────────────────────────────────────────────────

    def _select_sql(self) -> tuple[str, list]:
        tbl = _check_ident(self._model._table)
        where_sql, params = self._merge_wheres(self._wheres)
        distinct_sql = "DISTINCT " if self._distinct else ""
        sql = f'SELECT {distinct_sql}"{tbl}".* FROM "{tbl}"'
        if self._joins:
            sql += " " + " ".join(self._joins)
        if where_sql:
            sql += f" WHERE {where_sql}"
        if self._order:
            sql += f" ORDER BY {', '.join(self._order)}"
        if self._limit_ is not None:
            sql += f" LIMIT {self._limit_}"
        if self._offset_ is not None:
            sql += f" OFFSET {self._offset_}"
        return sql, params

    @staticmethod
    def _merge_wheres(wheres: list[tuple[str, list]]) -> tuple[str, list]:
        if not wheres:
            return "", []
        frags  = [w[0] for w in wheres]
        params = [p for w in wheres for p in w[1]]
        return " AND ".join(frags), params

    def _execute(self, sql: str, params: list) -> sqlite3.Cursor:
        return get_connection().execute(sql, params)


# ─────────────────────────────────────────────────────────────────────────────
# ModelMeta  (metaclass)
# ─────────────────────────────────────────────────────────────────────────────

class ModelMeta(type):
    def __new__(mcs, name: str, bases: tuple, namespace: dict) -> type:
        fields: dict[str, Field] = {}

        # Inherit fields from parent models
        for base in bases:
            if hasattr(base, "_fields"):
                fields.update(base._fields)

        # Collect Field instances declared on this class
        for attr, val in list(namespace.items()):
            if isinstance(val, Field):
                val.name = attr
                fields[attr] = val

        namespace["_fields"] = fields

        # Derive table name from class name (snake_case plural)
        if "_table" not in namespace:
            table = _to_snake(name) + "s"
            namespace["_table"] = table
        if not namespace["_table"].startswith(TABLE_PREFIX):
            namespace["_table"] = TABLE_PREFIX + namespace["_table"]

        cls = super().__new__(mcs, name, bases, namespace)

        # Attach a per-class QuerySet manager
        cls.objects = QuerySet(cls)

        return cls


def _to_snake(name: str) -> str:
    """UserProfile → user_profiles"""
    import re
    s1 = re.sub(r"(.)([A-Z][a-z]+)", r"\1_\2", name)
    return re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", s1).lower()


# ─────────────────────────────────────────────────────────────────────────────
# Base Model
# ─────────────────────────────────────────────────────────────────────────────

class Model(metaclass=ModelMeta):
    """
    Base class for all ORM models.

    Subclass and declare Field() attributes:

        class Article(Model):
            title = Field("TEXT", nullable=False)
            body  = Field("TEXT")

    Then call Article.create_table() once.
    """

    # Every model gets id, created_at, updated_at automatically
    id         = Field("INTEGER", primary_key=True)
    created_at = Field("TEXT", nullable=False, default="CURRENT_TIMESTAMP")
    updated_at = Field("TEXT", nullable=False, default="CURRENT_TIMESTAMP")

    # ── Metaclass-injected ──────────────────────────────────────────────
    _fields: dict[str, Field]
    _table:  str
    objects: QuerySet

    # ── Exceptions ──────────────────────────────────────────────────────
    class DoesNotExist(Exception): pass
    class MultipleObjectsReturned(Exception): pass

    def __init__(self, **kwargs) -> None:
        # Set defaults from Field declarations
        for name, field in self._fields.items():
            value = kwargs.get(name, field.default)
            # Don't store SQL-function defaults (like CURRENT_TIMESTAMP) as Python
            if isinstance(value, str) and value == "CURRENT_TIMESTAMP":
                value = _utc_now()
            object.__setattr__(self, name, value)
        # Allow arbitrary extra kwargs (e.g. loaded from DB row)
        for k, v in kwargs.items():
            if k not in self._fields:
                object.__setattr__(self, k, v)

    # ── DDL ──────────────────────────────────────────────────────────────

    @classmethod
    def create_table(cls, if_not_exists: bool = True) -> None:
        """CREATE TABLE for this model."""
        guard = "IF NOT EXISTS " if if_not_exists else ""
        col_defs = []
        indices  = []
        conn = get_connection()
        dialect = getattr(conn, "dialect", "sqlite")
        for name, field in cls._fields.items():
            col_defs.append(f"    {field.sql_definition(dialect)}")
            if field.index and not field.primary_key:
                idx_name = f"idx_{cls._table}_{name}"
                guard_index = "" if dialect == "mysql" else "IF NOT EXISTS "
                indices.append(
                    f"CREATE INDEX {guard_index}{idx_name} "
                    f"ON `{cls._table}` (`{name}`);"
                )
        sql = (
            f"CREATE TABLE {guard}{cls._table} (\n"
            + ",\n".join(col_defs)
            + "\n);"
        )
        conn.execute(sql)
        for idx_sql in indices:
            conn.execute(idx_sql)
        conn.commit()

    @classmethod
    def drop_table(cls, if_exists: bool = True) -> None:
        guard = "IF EXISTS " if if_exists else ""
        conn  = get_connection()
        conn.execute(f"DROP TABLE {guard}{cls._table};")
        conn.commit()

    # ── CRUD ──────────────────────────────────────────────────────────────

    def save(self) -> None:
        """INSERT or UPDATE (upsert by id)."""
        now = _utc_now()
        self.updated_at = now

        conn = get_connection()
        # Collect columns that have a value (skip id on INSERT, include on UPDATE)
        data = {
            name: getattr(self, name, None)
            for name in self._fields
            if name != "id" or getattr(self, "id", None) is not None
        }

        if getattr(self, "id", None) is None:
            # INSERT
            self.created_at = now
            data["created_at"] = now
            cols   = ", ".join(f'"{k}"' for k in data.keys())
            placeholders = ", ".join("?" * len(data))
            sql = f"INSERT INTO {self._table} ({cols}) VALUES ({placeholders})"
            cur = conn.execute(sql, list(data.values()))
            self.id = cur.lastrowid
        else:
            # UPDATE
            sets   = ", ".join(f'"{k}" = ?' for k in data if k != "id")
            params = [v for k, v in data.items() if k != "id"]
            params.append(self.id)
            sql = f"UPDATE {self._table} SET {sets} WHERE id = ?"
            conn.execute(sql, params)

        _maybe_commit(conn)

    def delete(self) -> None:
        """DELETE this instance from the database."""
        if self.id is None:
            raise ValueError("Cannot delete an unsaved instance.")
        conn = get_connection()
        conn.execute(
            f"DELETE FROM {self._table} WHERE id = ?", [self.id]
        )
        _maybe_commit(conn)
        self.id = None

    def refresh(self) -> None:
        """Reload this instance's data from the database."""
        fresh = self.__class__.objects.get(id=self.id)
        for name in self._fields:
            object.__setattr__(self, name, getattr(fresh, name))

    # ── Internals ─────────────────────────────────────────────────────────

    @classmethod
    def _from_row(cls, row: sqlite3.Row) -> Model:
        return cls(**{str(key).lower(): value for key, value in dict(row).items()})

    def to_dict(self) -> dict:
        return {name: getattr(self, name, None) for name in self._fields}

    def __repr__(self) -> str:
        pk = getattr(self, "id", None)
        return f"<{self.__class__.__name__} id={pk}>"

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, self.__class__):
            return False
        return self.id is not None and self.id == other.id
