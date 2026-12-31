"""
cms/search.py – Full-text search service (SQLite FTS5 w/ safe LIKE fallback).

Features:
  - Uses SQLite FTS5 virtual table (`py_posts_fts`) weighted by bm25(title=10, excerpt=4, body=1)
    kept synchronized automatically via SQLite AFTER INSERT/UPDATE/DELETE triggers.
  - Falls back cleanly to multi-term escaped LIKE (including taxonomy term names)
    on MySQL or SQLite builds without FTS5.
  - Searches published posts AND pages (configurable via `content_types`).
"""

from __future__ import annotations

import re

from cms.content.models import Post
from database.orm import get_connection

_FTS_TABLE = "py_posts_fts"
_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+")
_fts_conn_state: dict[int, bool] = {}


def escape_like(value: str) -> str:
    return value.replace("!", "!!").replace("%", "!%").replace("_", "!_")


def _is_sqlite(conn) -> bool:
    return getattr(conn, "dialect", "sqlite") == "sqlite"


def _has_fts5_support(conn) -> bool:
    if not _is_sqlite(conn):
        return False
    cid = id(conn)
    if cid in _fts_conn_state:
        return _fts_conn_state[cid]
    try:
        conn.execute(f"CREATE VIRTUAL TABLE IF NOT EXISTS {_FTS_TABLE} USING fts5(post_id UNINDEXED, title, excerpt, body)")
        conn.execute(
            f"CREATE TRIGGER IF NOT EXISTS py_posts_fts_ai AFTER INSERT ON \"{Post._table}\" BEGIN "
            f"INSERT INTO {_FTS_TABLE}(post_id, title, excerpt, body) "
            "VALUES (new.id, coalesce(new.title,''), coalesce(new.excerpt,''), coalesce(new.body,'')); END"
        )
        conn.execute(
            f"CREATE TRIGGER IF NOT EXISTS py_posts_fts_ad AFTER DELETE ON \"{Post._table}\" BEGIN "
            f"DELETE FROM {_FTS_TABLE} WHERE post_id = old.id; END"
        )
        conn.execute(
            f"CREATE TRIGGER IF NOT EXISTS py_posts_fts_au AFTER UPDATE OF title, excerpt, body ON \"{Post._table}\" BEGIN "
            f"DELETE FROM {_FTS_TABLE} WHERE post_id = old.id; "
            f"INSERT INTO {_FTS_TABLE}(post_id, title, excerpt, body) "
            "VALUES (new.id, coalesce(new.title,''), coalesce(new.excerpt,''), coalesce(new.body,'')); END"
        )
        # Seed existing rows if the virtual table was just created empty.
        fts_count = conn.execute(f"SELECT COUNT(*) FROM {_FTS_TABLE}").fetchone()[0]
        post_count = conn.execute(f'SELECT COUNT(*) FROM "{Post._table}"').fetchone()[0]
        if fts_count == 0 and post_count > 0:
            rebuild_search_index(conn)
        _fts_conn_state[cid] = True
        return True
    except Exception:
        _fts_conn_state[cid] = False
        return False


def fts_available() -> bool:
    return _has_fts5_support(get_connection())


def rebuild_search_index(conn=None) -> int:
    conn = conn or get_connection()
    if not _is_sqlite(conn):
        return 0
    conn.execute(f"DELETE FROM {_FTS_TABLE}")
    conn.execute(
        f"INSERT INTO {_FTS_TABLE}(post_id, title, excerpt, body) "
        f"SELECT id, coalesce(title,''), coalesce(excerpt,''), coalesce(body,'') FROM \"{Post._table}\""
    )
    return int(conn.execute(f"SELECT COUNT(*) FROM {_FTS_TABLE}").fetchone()[0])


def _fts_query_expr(query: str) -> str:
    tokens = _TOKEN_RE.findall(query)
    if not tokens:
        return ""
    return " ".join(f'"{t}"*' for t in tokens[:8])


def _resolve_types(content_type: str | None) -> tuple[str, ...]:
    raw = (content_type or "all").strip().lower()
    if raw in ("post", "posts"):
        return ("post",)
    if raw in ("page", "pages"):
        return ("page",)
    return ("post", "page")


def search_content(
    query: str,
    *,
    content_type: str = "all",
    limit: int = 20,
    offset: int = 0,
    use_fts: bool = True,
) -> dict:
    q = (query or "").strip()
    if len(q) < 2:
        return {"results": [], "total": 0, "engine": "none"}

    types = _resolve_types(content_type)
    placeholders = ", ".join("?" for _ in types)
    limit = max(1, min(100, int(limit or 20)))
    offset = max(0, int(offset or 0))
    conn = get_connection()

    if use_fts and _has_fts5_support(conn):
        match_expr = _fts_query_expr(q)
        if match_expr:
            try:
                total = conn.execute(
                    f"SELECT COUNT(*) FROM {_FTS_TABLE} f "
                    f'JOIN "{Post._table}" p ON p.id = f.post_id '
                    f"WHERE {_FTS_TABLE} MATCH ? AND p.status = 'published' "
                    f"AND p.content_type IN ({placeholders})",
                    [match_expr, *types],
                ).fetchone()[0]
                rows = conn.execute(
                    f"SELECT p.* FROM {_FTS_TABLE} f "
                    f'JOIN "{Post._table}" p ON p.id = f.post_id '
                    f"WHERE {_FTS_TABLE} MATCH ? AND p.status = 'published' "
                    f"AND p.content_type IN ({placeholders}) "
                    f"ORDER BY bm25({_FTS_TABLE}, 10.0, 4.0, 1.0), p.published_at DESC "
                    "LIMIT ? OFFSET ?",
                    [match_expr, *types, limit, offset],
                ).fetchall()
                if total > 0 or len(_TOKEN_RE.findall(q)) == len(q.split()):
                    return {
                        "results": [Post._from_row(r) for r in rows],
                        "total": int(total),
                        "engine": "fts5",
                    }
            except Exception:
                pass

    pattern = f"%{escape_like(q)}%"
    total = conn.execute(
        f'SELECT COUNT(*) FROM "{Post._table}" '
        f"WHERE content_type IN ({placeholders}) AND status = 'published' "
        "AND (title LIKE ? ESCAPE '!' OR excerpt LIKE ? ESCAPE '!' OR body LIKE ? ESCAPE '!')",
        [*types, pattern, pattern, pattern],
    ).fetchone()[0]
    rows = conn.execute(
        f'SELECT * FROM "{Post._table}" '
        f"WHERE content_type IN ({placeholders}) AND status = 'published' "
        "AND (title LIKE ? ESCAPE '!' OR excerpt LIKE ? ESCAPE '!' OR body LIKE ? ESCAPE '!') "
        "ORDER BY CASE WHEN title LIKE ? ESCAPE '!' THEN 0 ELSE 1 END, published_at DESC "
        "LIMIT ? OFFSET ?",
        [*types, pattern, pattern, pattern, pattern, limit, offset],
    ).fetchall()
    return {
        "results": [Post._from_row(r) for r in rows],
        "total": int(total),
        "engine": "like",
    }
