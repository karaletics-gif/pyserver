"""
blocks/logger.py – simple structured logger (stdlib only).

Writes human-readable coloured lines to stdout and JSON-Lines to LOG_FILE
when configured.

Usage
-----
    from blocks.logger import get_logger

    log = get_logger("app")
    log.info("Server started", port=8080)
    log.warning("Slow query", ms=450, table="posts")
    log.error("Unhandled exception", exc=str(e), path=request.path)

    # In request handlers:
    log.request(request, response)

    # Control log level via LOG_LEVEL env var:
    LOG_LEVEL=DEBUG python app.py
"""

from __future__ import annotations

import json
import logging
from logging.handlers import RotatingFileHandler
import os
import sys
import threading
import time
import traceback
from datetime import datetime, timezone
from typing import Any


# ── Log levels ────────────────────────────────────────────────────────────────

DEBUG    = 10
INFO     = 20
WARNING  = 30
ERROR    = 40
CRITICAL = 50

_LEVEL_NAMES = {DEBUG: "DEBUG", INFO: "INFO", WARNING: "WARNING",
                ERROR: "ERROR", CRITICAL: "CRITICAL"}

_ENV_LEVELS  = {"DEBUG": DEBUG, "INFO": INFO, "WARNING": WARNING,
                "ERROR": ERROR, "CRITICAL": CRITICAL}

def _min_level() -> int:
    return _ENV_LEVELS.get(os.environ.get("LOG_LEVEL", "INFO").upper(), INFO)


# ── ANSI colour helpers (stdout only) ─────────────────────────────────────────

_COLOURS = {
    DEBUG:    "\033[36m",   # cyan
    INFO:     "\033[32m",   # green
    WARNING:  "\033[33m",   # yellow
    ERROR:    "\033[31m",   # red
    CRITICAL: "\033[35m",   # magenta
}
_RESET = "\033[0m"
_USE_COLOUR = sys.stdout.isatty()


_DEFAULT_MAX_BYTES = 5 * 1024 * 1024
_DEFAULT_BACKUP_COUNT = 5


class Logger:
    """A named logger with optional RotatingFileHandler JSON-Lines output."""

    def __init__(
        self,
        name: str,
        log_file: str | None = None,
        *,
        max_bytes: int | None = None,
        backup_count: int | None = None,
    ) -> None:
        self.name = name
        self._lock = threading.Lock()
        self._handler: RotatingFileHandler | None = None
        if log_file:
            mb = max_bytes if max_bytes is not None else int(os.environ.get("LOG_MAX_BYTES", _DEFAULT_MAX_BYTES))
            bc = backup_count if backup_count is not None else int(os.environ.get("LOG_BACKUP_COUNT", _DEFAULT_BACKUP_COUNT))
            handler = RotatingFileHandler(
                log_file, maxBytes=max(1024, mb), backupCount=max(1, bc), encoding="utf-8"
            )
            handler.setFormatter(logging.Formatter("%(message)s"))
            self._handler = handler

    # ── Core emit ─────────────────────────────────────────────────────────────

    def close(self) -> None:
        with self._lock:
            if self._handler is not None:
                try:
                    self._handler.close()
                finally:
                    self._handler = None

    def _emit(self, level: int, message: str, **fields: Any) -> None:
        if level < _min_level():
            return

        now   = datetime.now(timezone.utc)
        entry = {
            "ts":      now.isoformat(timespec="milliseconds"),
            "level":   _LEVEL_NAMES[level],
            "logger":  self.name,
            "message": message,
            **fields,
        }

        line = json.dumps(entry, default=str)

        with self._lock:
            if os.environ.get("LOG_FORMAT", "text").lower() == "json":
                print(line)
            else:
                colour = _COLOURS.get(level, "") if _USE_COLOUR else ""
                reset  = _RESET if _USE_COLOUR else ""
                ts_fmt = now.strftime("%H:%M:%S")
                lvl    = _LEVEL_NAMES[level][:4]
                extra  = "  " + "  ".join(f"{k}={v!r}" for k, v in fields.items()) if fields else ""
                print(f"  {colour}{ts_fmt} {lvl:<4}{reset}  {self.name}: {message}{extra}")

            if self._handler is not None:
                rec = logging.LogRecord(
                    self.name, level, "", 0, line, (), None
                )
                self._handler.emit(rec)

    # ── Convenience methods ───────────────────────────────────────────────────

    def debug(self, msg: str, **kw)    -> None: self._emit(DEBUG,    msg, **kw)
    def info(self, msg: str, **kw)     -> None: self._emit(INFO,     msg, **kw)
    def warning(self, msg: str, **kw)  -> None: self._emit(WARNING,  msg, **kw)
    def error(self, msg: str, **kw)    -> None: self._emit(ERROR,     msg, **kw)
    def critical(self, msg: str, **kw) -> None: self._emit(CRITICAL,  msg, **kw)

    def exception(self, msg: str, **kw) -> None:
        """Log an error with the current exception traceback."""
        self._emit(ERROR, msg, traceback=traceback.format_exc(), **kw)

    def request(self, request, response, duration_ms: float = 0) -> None:
        """Log an HTTP request/response pair."""
        level = ERROR if response.status >= 500 else (
                INFO  if response.status <  400 else WARNING)
        self._emit(level, f"{request.method} {request.path} → {response.status}",
                   status=response.status,
                   method=request.method,
                   path=request.path,
                   ms=round(duration_ms, 1))


# ── Registry ──────────────────────────────────────────────────────────────────

_loggers: dict[str, Logger] = {}


def get_logger(name: str) -> Logger:
    """Return (or create) the named logger."""
    if name not in _loggers:
        _loggers[name] = Logger(name, log_file=os.environ.get("LOG_FILE"))
    return _loggers[name]


# ── Module-level convenience ──────────────────────────────────────────────────

log = get_logger("pyserver")
