"""
core/release.py – Canonical version metadata and Three-Layer Ownership Policy.

Single source of truth for:
  - PyServer product identity, version, channel, and official release hosts
  - Layer 1 (Core), Layer 2 (Extension), and Layer 3 (Customization / User Data)
    filesystem ownership rules
  - Database table ownership classification (core schema, core content, extension, custom)

Production updates MUST use signed, versioned release packages distributed via
GitHub Releases — never `git pull` or blind ZIP extraction over live installs.
"""

from __future__ import annotations

import posixpath
import re
from typing import Literal

Layer = Literal["core", "extension", "user_data", "forbidden"]
TableLayer = Literal["core_schema", "core_content", "extension", "custom"]

PRODUCT_ID = "pyserver"
CORE_VERSION = "1.0.0"
DEFAULT_RELEASE_CHANNEL = "stable"
ALLOWED_CHANNELS = frozenset({"stable", "beta", "rc", "security"})

DEFAULT_GITHUB_REPO = "karaletics-gif/pyserver"
DEFAULT_RELEASE_API_URL = f"https://api.github.com/repos/{DEFAULT_GITHUB_REPO}/releases/latest"
TRUSTED_RELEASE_HOSTS = frozenset({
    "api.github.com",
    "github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
    "codeload.github.com",
})

# ── Three-Layer Filesystem Ownership Policy ───────────────────────────────────

# Layer 1 — PyServer Core (ONLY paths a Core Update may add or replace).
CORE_DIRS: tuple[str, ...] = (
    "blocks",
    "cms",
    "cookie",
    "core",
    "database",
    "modules",
    "static",
    "templates",
    "scripts",
    "deploy",
)
CORE_FILES: frozenset[str] = frozenset({
    "app.py",
    "pywp.py",
    "requirements.txt",
    "Dockerfile",
    "docker-compose.yml",
    "gunicorn.conf.py",
    ".env.example",
    ".htaccess",
    "README.md",
    "PROGRESS.md",
    "NeededToImplement.md",
    "PROJECT_AUDIT.md",
})

# Layer 2 — Extension Layer (NEVER overwritten by Core Updates).
EXTENSION_DIRS: tuple[str, ...] = (
    "plugins",
    "mu-plugins",
    "themes",
    "dropins",
)

# Layer 3 — Customization & User Data Layer (NEVER touched by Core or Extension Updates).
USER_DATA_DIRS: tuple[str, ...] = (
    "custom",
    "uploads",
    "instance",
    "backups",
    "logs",
)
USER_DATA_FILES: frozenset[str] = frozenset({
    ".env",
})
USER_DATA_SUFFIXES: tuple[str, ...] = (
    ".db",
    ".db-wal",
    ".db-shm",
    ".sqlite",
    ".sqlite3",
    ".log",
    ".bak",
)

# Always rejected in release packages.
FORBIDDEN_DIRS: tuple[str, ...] = (
    ".git",
    ".github",
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
)

_SAFE_VERSION_RE = re.compile(r"^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$")
_SAFE_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def is_valid_version(version: str) -> bool:
    return bool(_SAFE_VERSION_RE.fullmatch((version or "").strip().lstrip("v")))


def parse_version_tuple(version: str) -> tuple[int, ...]:
    """Parse leading numeric semver components (e.g. '1.2.3-rc1' -> (1, 2, 3))."""
    cleaned = (version or "").strip().lstrip("v")
    core = cleaned.split("-", 1)[0].split("+", 1)[0]
    parts: list[int] = []
    for p in core.split("."):
        if not p.isdigit():
            raise ValueError(f"Invalid version string: {version!r}")
        parts.append(int(p))
    if not parts:
        raise ValueError(f"Invalid version string: {version!r}")
    return tuple(parts)


def compare_versions(a: str, b: str) -> int:
    """Compare two version strings: -1 if a < b, 0 if equal, +1 if a > b."""
    va = list(parse_version_tuple(a))
    vb = list(parse_version_tuple(b))
    width = max(len(va), len(vb))
    va.extend([0] * (width - len(va)))
    vb.extend([0] * (width - len(vb)))
    if va < vb:
        return -1
    if va > vb:
        return 1
    return 0


def normalize_rel_path(rel_path: str) -> str | None:
    """
    Normalize a POSIX-style relative package path.
    Returns None if empty, absolute, contains backslashes, drive letters, or traversal.
    """
    raw = rel_path or ""
    if not raw or "\\" in raw or raw.startswith("/") or "\x00" in raw:
        return None
    if ":" in raw.split("/", 1)[0]:
        return None
    norm = posixpath.normpath(raw)
    if norm in ("", ".", "..") or norm.startswith("../") or norm.startswith("/"):
        return None
    return norm


def classify_path(rel_path: str) -> Layer:
    """Classify a relative path into 'core', 'extension', 'user_data', or 'forbidden'."""
    norm = normalize_rel_path(rel_path)
    if norm is None:
        return "forbidden"
    parts = norm.split("/")
    top = parts[0]

    if top in FORBIDDEN_DIRS or "__pycache__" in parts or norm.endswith(".pyc"):
        return "forbidden"
    if top in USER_DATA_DIRS or norm in USER_DATA_FILES:
        return "user_data"
    if norm.lower().endswith(USER_DATA_SUFFIXES):
        return "user_data"
    if top in EXTENSION_DIRS:
        return "extension"
    if top in CORE_DIRS or norm in CORE_FILES:
        return "core"
    return "forbidden"


def is_core_managed_path(rel_path: str) -> bool:
    return classify_path(rel_path) == "core"


def is_extension_path(rel_path: str, *, ext_type: str | None = None, slug: str | None = None) -> bool:
    norm = normalize_rel_path(rel_path)
    if norm is None or classify_path(norm) != "extension":
        return False
    if ext_type and slug:
        folder = "plugins" if ext_type == "plugin" else ("themes" if ext_type == "theme" else "")
        if not folder:
            return False
        return norm.startswith(f"{folder}/{slug}/")
    return True


def is_user_data_path(rel_path: str) -> bool:
    return classify_path(rel_path) == "user_data"


# ── Database Table Ownership Policy ───────────────────────────────────────────

CORE_SCHEMA_TABLES: frozenset[str] = frozenset({
    "py_options",
    "sessions",
    "py_audit_log",
    "py_update_history",
    "py_site",
    "py_blogs",
    "py_sitemeta",
    "py_registration_log",
    "py_signups",
})

CORE_CONTENT_TABLES: frozenset[str] = frozenset({
    "py_users",
    "py_usermeta",
    "py_posts",
    "py_postmeta",
    "py_post_revisions",
    "py_terms",
    "py_term_taxonomy",
    "py_term_relationships",
    "py_termmeta",
    "py_comments",
    "py_commentmeta",
    "py_links",
    "py_posts_fts",
    "py_posts_fts_data",
    "py_posts_fts_idx",
    "py_posts_fts_content",
    "py_posts_fts_docsize",
    "py_posts_fts_config",
})

_REGISTERED_EXTENSION_TABLES: dict[str, str] = {}
_REGISTERED_CUSTOM_TABLES: dict[str, str] = {}


def register_table_owner(table_name: str, owner: str, *, layer: Literal["extension", "custom"] = "extension") -> None:
    """Declare ownership of a non-core table so updaters never confuse it with Core schema."""
    name = (table_name or "").strip().lower()
    if not _SAFE_IDENT_RE.fullmatch(name):
        raise ValueError(f"Invalid table name: {table_name!r}")
    if name in CORE_SCHEMA_TABLES or name in CORE_CONTENT_TABLES:
        raise ValueError(f"Cannot reassign core-owned table {name!r}.")
    if layer == "extension":
        _REGISTERED_EXTENSION_TABLES[name] = str(owner)
    else:
        _REGISTERED_CUSTOM_TABLES[name] = str(owner)


def classify_table(table_name: str) -> TableLayer:
    name = (table_name or "").strip().lower()
    if name in CORE_SCHEMA_TABLES:
        return "core_schema"
    if name in CORE_CONTENT_TABLES or name.startswith("py_posts_fts"):
        return "core_content"
    if name in _REGISTERED_EXTENSION_TABLES or name.startswith(("py_plugin_", "py_theme_")):
        return "extension"
    return "custom"


def core_may_drop_table(table_name: str) -> bool:
    """Core migrations/cleanup may NEVER drop extension, custom, or core content tables."""
    return False


def get_ownership_summary() -> dict:
    return {
        "product": PRODUCT_ID,
        "core_version": CORE_VERSION,
        "default_channel": DEFAULT_RELEASE_CHANNEL,
        "layers": {
            "core": {
                "dirs": list(CORE_DIRS),
                "files": sorted(CORE_FILES),
                "schema_tables": sorted(CORE_SCHEMA_TABLES),
                "content_tables": sorted(CORE_CONTENT_TABLES),
            },
            "extension": {
                "dirs": list(EXTENSION_DIRS),
                "registered_tables": dict(_REGISTERED_EXTENSION_TABLES),
            },
            "user_data": {
                "dirs": list(USER_DATA_DIRS),
                "files": sorted(USER_DATA_FILES),
                "suffixes": list(USER_DATA_SUFFIXES),
                "registered_custom_tables": dict(_REGISTERED_CUSTOM_TABLES),
            },
        },
        "forbidden_dirs": list(FORBIDDEN_DIRS),
        "trusted_release_hosts": sorted(TRUSTED_RELEASE_HOSTS),
    }
