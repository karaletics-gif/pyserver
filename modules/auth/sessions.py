"""
modules/auth/sessions.py – server-side session store.

Design
------
  • Sessions are stored in memory (a dict keyed by a random token).
  • The token is sent to the browser as an HttpOnly, SameSite=Lax cookie.
  • Each session enforces an absolute TTL (default 8 hours) AND a sliding
    idle TTL (default equal to absolute TTL); expired sessions are reaped
    lazily on every 100th read.
  • For production, swap _store for a Redis/SQLite-backed implementation
    by replacing SessionStore with a compatible class.

Usage
-----
    from modules.auth.sessions import sessions

    # Create
    token = sessions.create(user_id=42, role="admin")

    # Read
    data = sessions.get(token)   # {"user_id": 42, "role": "admin"} or None

    # Destroy
    sessions.delete(token)

    # Cookie helpers
    cookie = sessions.make_cookie(token)     # Set-Cookie header value
    token  = sessions.extract_token(request) # read from Cookie header
"""

from __future__ import annotations

import hashlib
import json
import os
import time
import threading
from typing import Any


def _token_hash(token: str) -> str:
    return hashlib.sha256((token or "").encode("utf-8")).hexdigest()


# ── Session store ─────────────────────────────────────────────────────────────

class SessionStore:
    """
    Thread-safe session store with optional persistent DB backing (`use_db()`).

    In DB mode, raw session tokens are SHA-256 hashed before storage so a DB
    dump cannot impersonate active users, and sessions survive restarts.
    """

    COOKIE_NAME  = "pysess"
    DEFAULT_TTL  = 8 * 60 * 60   # 8 hours in seconds
    TOKEN_BYTES  = 32
    REAP_EVERY   = 100            # reap expired sessions every N reads

    def __init__(self, ttl: int = DEFAULT_TTL, idle_ttl: int | None = None) -> None:
        self._ttl      = ttl
        self._idle_ttl = ttl if idle_ttl is None else max(1, int(idle_ttl))
        self._store: dict[str, dict] = {}
        self._lock   = threading.Lock()
        self._reads  = 0
        self._db_enabled = False

    def use_db(self, enabled: bool = True) -> None:
        """Enable/disable persistent DB storage (table: sessions)."""
        self._db_enabled = bool(enabled)
        if self._db_enabled:
            self._ensure_table()

    def _ensure_table(self) -> None:
        from database.orm import get_connection
        conn = get_connection()
        mysql = getattr(conn, "dialect", "sqlite") == "mysql"
        if mysql:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS `sessions` ("
                "`token_hash` VARCHAR(64) NOT NULL PRIMARY KEY,"
                "`user_id` INT NOT NULL DEFAULT 0,"
                "`data_json` LONGTEXT NOT NULL,"
                "`created_at` DOUBLE NOT NULL,"
                "`accessed_at` DOUBLE NOT NULL,"
                "`expires_at` DOUBLE NOT NULL,"
                "INDEX `idx_sessions_user` (`user_id`),"
                "INDEX `idx_sessions_exp` (`expires_at`)"
                ")"
            )
        else:
            conn.execute(
                'CREATE TABLE IF NOT EXISTS "sessions" ('
                '"token_hash" TEXT PRIMARY KEY,'
                '"user_id" INTEGER NOT NULL DEFAULT 0,'
                '"data_json" TEXT NOT NULL,'
                '"created_at" REAL NOT NULL,'
                '"accessed_at" REAL NOT NULL,'
                '"expires_at" REAL NOT NULL'
                ")"
            )
            conn.execute('CREATE INDEX IF NOT EXISTS "idx_sessions_user" ON "sessions" ("user_id")')
            conn.execute('CREATE INDEX IF NOT EXISTS "idx_sessions_exp" ON "sessions" ("expires_at")')
        conn.commit()

    # ── Public API ────────────────────────────────────────────────────────────

    def create(self, **data: Any) -> str:
        """
        Store *data* under a fresh random token and return the token.
        """
        token = self._new_token()
        now   = time.time()
        if self._db_enabled:
            from database.orm import get_connection
            conn = get_connection()
            conn.execute(
                'INSERT INTO "sessions" ("token_hash", "user_id", "data_json", "created_at", "accessed_at", "expires_at") '
                "VALUES (?, ?, ?, ?, ?, ?)",
                [_token_hash(token), int(data.get("user_id") or 0), json.dumps(data, default=str), now, now, now + self._ttl],
            )
            conn.commit()
            return token
        with self._lock:
            self._store[token] = {"_created": now, "_accessed": now, **data}
        return token

    def get(self, token: str | None) -> dict | None:
        """
        Return session data dict (without private _ keys), or None if the
        token is missing / expired.
        """
        if not token:
            return None
        now = time.time()
        if self._db_enabled:
            from database.orm import get_connection
            conn = get_connection()
            self._reads += 1
            if self._reads % self.REAP_EVERY == 0:
                self._reap_db()
            th = _token_hash(token)
            row = conn.execute(
                'SELECT "data_json", "expires_at", "accessed_at" FROM "sessions" WHERE "token_hash" = ?',
                [th],
            ).fetchone()
            if row is None:
                return None
            exp = float(row["expires_at"])
            accessed = float(row["accessed_at"] if row["accessed_at"] is not None else now)
            if now > exp or (now - accessed > self._idle_ttl):
                conn.execute('DELETE FROM "sessions" WHERE "token_hash" = ?', [th])
                conn.commit()
                return None
            conn.execute('UPDATE "sessions" SET "accessed_at" = ? WHERE "token_hash" = ?', [now, th])
            conn.commit()
            try:
                data = json.loads(row["data_json"])
                return {k: v for k, v in data.items() if not k.startswith("_")}
            except (ValueError, TypeError):
                return None

        with self._lock:
            self._reads += 1
            if self._reads % self.REAP_EVERY == 0:
                self._reap()

            entry = self._store.get(token)
            if entry is None:
                return None
            if (now - entry["_created"] > self._ttl) or (now - entry["_accessed"] > self._idle_ttl):
                del self._store[token]
                return None

            entry["_accessed"] = now
            return {k: v for k, v in entry.items() if not k.startswith("_")}

    def update(self, token: str, **data: Any) -> bool:
        """Merge *data* into an existing session. Returns False if not found."""
        if self._db_enabled:
            from database.orm import get_connection
            conn = get_connection()
            th = _token_hash(token)
            row = conn.execute('SELECT "data_json" FROM "sessions" WHERE "token_hash" = ?', [th]).fetchone()
            if row is None:
                return False
            cur = json.loads(row["data_json"])
            cur.update(data)
            conn.execute(
                'UPDATE "sessions" SET "data_json" = ?, "user_id" = ?, "accessed_at" = ? WHERE "token_hash" = ?',
                [json.dumps(cur, default=str), int(cur.get("user_id") or 0), time.time(), th],
            )
            conn.commit()
            return True
        with self._lock:
            if token not in self._store:
                return False
            self._store[token].update(data)
            return True

    def delete(self, token: str) -> None:
        """Destroy a session (logout)."""
        if self._db_enabled:
            from database.orm import get_connection
            conn = get_connection()
            conn.execute('DELETE FROM "sessions" WHERE "token_hash" = ?', [_token_hash(token)])
            conn.commit()
            return
        with self._lock:
            self._store.pop(token, None)

    def delete_for_user(self, user_id: int, exclude_token: str | None = None) -> int:
        """Invalidate sessions belonging to *user_id* (optionally keeping *exclude_token*)."""
        if self._db_enabled:
            from database.orm import get_connection
            conn = get_connection()
            if exclude_token:
                cur = conn.execute(
                    'DELETE FROM "sessions" WHERE "user_id" = ? AND "token_hash" != ?',
                    [int(user_id), _token_hash(exclude_token)],
                )
            else:
                cur = conn.execute('DELETE FROM "sessions" WHERE "user_id" = ?', [int(user_id)])
            conn.commit()
            return int(cur.rowcount or 0)
        with self._lock:
            victims = [
                t for t, d in self._store.items()
                if d.get("user_id") == user_id and t != exclude_token
            ]
            for t in victims:
                del self._store[t]
            return len(victims)

    def count_for_user(self, user_id: int) -> int:
        """Return number of active sessions for *user_id*."""
        now = time.time()
        if self._db_enabled:
            from database.orm import get_connection
            conn = get_connection()
            row = conn.execute(
                'SELECT COUNT(*) AS cnt FROM "sessions" WHERE "user_id" = ? AND "expires_at" >= ?',
                [int(user_id), now],
            ).fetchone()
            return int(row["cnt"]) if row else 0
        with self._lock:
            return sum(
                1 for d in self._store.values()
                if d.get("user_id") == user_id and now - d["_created"] <= self._ttl
            )

    def update_for_user(self, user_id: int, **data: Any) -> int:
        """Update all active sessions belonging to *user_id*. Returns count."""
        if self._db_enabled:
            from database.orm import get_connection
            conn = get_connection()
            rows = conn.execute(
                'SELECT "token_hash", "data_json" FROM "sessions" WHERE "user_id" = ?',
                [int(user_id)],
            ).fetchall()
            for r in rows:
                cur = json.loads(r["data_json"])
                cur.update(data)
                conn.execute(
                    'UPDATE "sessions" SET "data_json" = ? WHERE "token_hash" = ?',
                    [json.dumps(cur, default=str), r["token_hash"]],
                )
            conn.commit()
            return len(rows)
        with self._lock:
            count = 0
            for entry in self._store.values():
                if entry.get("user_id") == user_id:
                    entry.update(data)
                    count += 1
            return count

    def count(self) -> int:
        if self._db_enabled:
            from database.orm import get_connection
            row = get_connection().execute(
                'SELECT COUNT(*) AS cnt FROM "sessions" WHERE "expires_at" >= ?',
                [time.time()],
            ).fetchone()
            return int(row["cnt"]) if row else 0
        with self._lock:
            return len(self._store)

    def _reap_db(self) -> None:
        from database.orm import get_connection
        conn = get_connection()
        conn.execute('DELETE FROM "sessions" WHERE "expires_at" < ?', [time.time()])
        conn.commit()

    # ── Cookie helpers ─────────────────────────────────────────────────────────

    def make_cookie(
        self,
        token: str,
        *,
        max_age: int | None = None,
        path: str = "/",
        http_only: bool = True,
        same_site: str = "Lax",
        secure: bool | None = None,
        request=None,
    ) -> str:
        """Return a complete Set-Cookie header value for *token*."""
        from core import config
        if secure is None:
            if config.SECURE_COOKIES == "true":
                secure = True
            elif config.SECURE_COOKIES == "auto" and request is not None:
                proto = (request.header("X-Forwarded-Proto")
                         if hasattr(request, "header") else request.headers.get("X-Forwarded-Proto", ""))
                secure = proto.lower() == "https"
            else:
                secure = False
        age   = max_age if max_age is not None else self._ttl
        parts = [f"{self.COOKIE_NAME}={token}", f"Max-Age={age}", f"Path={path}"]
        if http_only:
            parts.append("HttpOnly")
        if same_site:
            parts.append(f"SameSite={same_site}")
        if secure:
            parts.append("Secure")
        return "; ".join(parts)

    def clear_cookie(self) -> str:
        """Return a Set-Cookie value that expires the session cookie."""
        return f"{self.COOKIE_NAME}=; Max-Age=0; Path=/; HttpOnly; SameSite=Lax"

    def uses_header_token(self, request) -> bool:
        """True if the request supplies an explicit X-Session-Token header."""
        val = (request.header("X-Session-Token")
               if hasattr(request, "header") else request.headers.get("X-Session-Token", ""))
        return bool(val.strip())

    def extract_token(self, request) -> str | None:
        """Parse the session token from X-Session-Token header or pysess Cookie."""
        header_tok = (request.header("X-Session-Token")
                      if hasattr(request, "header") else request.headers.get("X-Session-Token", ""))
        if header_tok and header_tok.strip():
            return header_tok.strip()
        raw = request.headers.get("Cookie", "")
        for part in raw.split(";"):
            part = part.strip()
            if part.startswith(f"{self.COOKIE_NAME}="):
                return part[len(self.COOKIE_NAME) + 1:]
        return None

    # ── Internal ──────────────────────────────────────────────────────────────

    def _new_token(self) -> str:
        return os.urandom(self.TOKEN_BYTES).hex()

    def _reap(self) -> None:
        """Remove expired sessions. Must be called with _lock held."""
        now     = time.time()
        expired = [t for t, d in self._store.items()
                   if (now - d["_created"] > self._ttl) or (now - d["_accessed"] > self._idle_ttl)]
        for t in expired:
            del self._store[t]


# ── Module-level singleton ────────────────────────────────────────────────────

sessions = SessionStore()
