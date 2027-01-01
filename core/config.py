"""Central configuration: values come from the process environment, then .env."""

from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
ENV_PATH = Path(os.environ.get("PYSERVER_ENV_FILE", BASE_DIR / ".env"))


def _load_env(path: Path) -> None:
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        os.environ.setdefault(key.strip(), value)


_load_env(ENV_PATH)


def get(name: str, default: str | None = None) -> str | None:
    return os.environ.get(name, default)


def get_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


HOST = get("HOST", "127.0.0.1")
PORT = get_int("PORT", 8080)
CONFIG_PATH = Path(get("PYSERVER_CONFIG", str(BASE_DIR / "instance" / "pyserver.json")))
SQLITE_PATH = get("DB_PATH") or None
UPLOAD_DIR = Path(get("UPLOAD_DIR", "uploads"))
if not UPLOAD_DIR.is_absolute():
    UPLOAD_DIR = BASE_DIR / UPLOAD_DIR
MAX_UPLOAD_MB = get_int("MAX_UPLOAD_MB", 10)
MAX_THEME_ZIP_MB = get_int("MAX_THEME_ZIP_MB", 20)
MAX_PLUGIN_ZIP_MB = get_int("MAX_PLUGIN_ZIP_MB", 20)
MAX_BODY_MB = get_int("MAX_BODY_MB", max(MAX_UPLOAD_MB, MAX_THEME_ZIP_MB, MAX_PLUGIN_ZIP_MB) + 5)
DISALLOW_FILE_EDIT = (get("DISALLOW_FILE_EDIT", "false") or "").lower() in ("1", "true", "yes")
DISALLOW_FILE_MODS = (get("DISALLOW_FILE_MODS", "false") or "").lower() in ("1", "true", "yes")
DEBUG = (get("DEBUG", "false") or "").lower() in ("1", "true", "yes")
SECURE_COOKIES = (get("SECURE_COOKIES", "auto") or "auto").lower()
STRICT_ANON_CSRF = (get("STRICT_ANON_CSRF", "false") or "").lower() in ("1", "true", "yes")
ENABLE_GZIP = (get("ENABLE_GZIP", "true") or "true").lower() in ("1", "true", "yes")
CSP_POLICY = (get("CSP_POLICY", "") or "").strip()
ENABLE_XMLRPC = (get("ENABLE_XMLRPC", "false") or "").lower() in ("1", "true", "yes")
MULTISITE = (get("MULTISITE", "false") or "").lower() in ("1", "true", "yes")
MAX_POST_REVISIONS = get_int("MAX_POST_REVISIONS", 0)
SECRET_KEY = get("SECRET_KEY") or ""
CUSTOM_DIR = Path(get("CUSTOM_DIR", "custom"))
if not CUSTOM_DIR.is_absolute():
    CUSTOM_DIR = BASE_DIR / CUSTOM_DIR
BACKUPS_DIR = Path(get("BACKUPS_DIR", "backups"))
if not BACKUPS_DIR.is_absolute():
    BACKUPS_DIR = BASE_DIR / BACKUPS_DIR
RELEASE_CHANNEL = (get("PYSERVER_RELEASE_CHANNEL", "stable") or "stable").lower()
RELEASE_URL = (get("PYSERVER_RELEASE_URL", "") or "").strip()
RELEASE_TRUSTED_KEYS = (get("PYSERVER_RELEASE_TRUSTED_KEYS", "") or "").strip()


def db_defaults() -> dict:
    """Database settings from the environment (may be incomplete)."""
    return {
        "engine": "mysql",
        "host": get("DB_HOST", "127.0.0.1"),
        "port": get_int("DB_PORT", 3306),
        "database": get("DB_NAME", ""),
        "user": get("DB_USER", ""),
        "password": get("DB_PASSWORD", ""),
    }


def db_config() -> dict | None:
    """Return a complete MySQL config from the environment, else None."""
    config = db_defaults()
    if config["database"] and config["user"]:
        return config
    return None
