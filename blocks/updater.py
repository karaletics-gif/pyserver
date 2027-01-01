"""
blocks/updater.py – Production-safe, signed, staged, recoverable release updater.

Enforces the Three-Layer Architecture (core/release.py):
  - Layer 1 (Core): replaceable ONLY by verified, signed Core release packages.
  - Layer 2 (Extensions): plugins, mu-plugins, themes, child themes, dropins —
    NEVER modified by Core updates; updated independently via apply_extension_update().
  - Layer 3 (Customization / User Data): custom/, uploads/, instance/, backups/,
    logs/, .env, user DBs & custom tables — NEVER modified by any updater.

Backwards-compatible helpers preserved for existing callers:
  compute_sha256(), verify_package_checksum(), apply_zip_update().
"""

from __future__ import annotations

import hashlib
import hmac
import io
import json
import os
import posixpath
import py_compile
import re
import shutil
import sqlite3
import stat
import tempfile
import urllib.parse
import zipfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from blocks.audit import log_event
from blocks.release_signing import (
    SignatureVerificationError,
    TrustedKeyring,
    verify_manifest_signature,
    verify_sha256_constant_time,
)
from core import config
from core.release import (
    ALLOWED_CHANNELS,
    CORE_VERSION,
    DEFAULT_RELEASE_API_URL,
    PRODUCT_ID,
    TRUSTED_RELEASE_HOSTS,
    classify_path,
    compare_versions,
    is_valid_version,
    normalize_rel_path,
)
from database.orm import get_connection

MAX_UPDATE_FILES = 5000
MAX_UPDATE_UNPACKED = 100 * 1024 * 1024
DEFAULT_MIN_FREE_BYTES = 50 * 1024 * 1024
DEFAULT_CHECK_INTERVAL_SECONDS = 300
EXTENSION_CHANNELS = frozenset({
    "official_plugin",
    "third_party_plugin",
    "official_theme",
    "third_party_theme",
})
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_SECRET_REDACT_RE = re.compile(
    r"(?i)(secret_key|password|token|authorization|private_key|api_key)\s*[:=]\s*[^\s,;\"']+"
)
_HISTORY_TABLE = "py_update_history"
_history_init_conn_ids: set[int] = set()

REQUIRED_MANIFEST_FIELDS: tuple[str, ...] = (
    "product",
    "version",
    "channel",
    "download_url",
    "sha256",
    "signature",
    "signature_algorithm",
    "key_id",
    "python_requires",
    "db_requires",
    "min_pyserver_version",
    "migrations",
    "breaking_changes",
    "security_update",
    "release_notes",
    "published_at",
)


class UpdateError(Exception):
    """Raised when update verification, locking, compatibility, extraction, or checks fail."""


class UpdateLockError(UpdateError):
    """Raised when another update process already holds the update lock."""


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _redact(text: str) -> str:
    return _SECRET_REDACT_RE.sub(lambda m: f"{m.group(1)}=[REDACTED]", str(text or ""))[:1000]


def _audit(event_type: str, message: str, *, actor=None, target_type: str = "core", target_id: str = "") -> None:
    try:
        log_event(
            event_type,
            actor=actor,
            target_type=target_type,
            target_id=target_id,
            message=_redact(message),
        )
    except Exception:
        pass


# ── Checksum Helpers (Preserved Public API) ───────────────────────────────────

def compute_sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def verify_package_checksum(data: bytes, expected_sha256: str) -> bool:
    return verify_sha256_constant_time(data, expected_sha256)


# ── Update History Persistence (py_update_history) ────────────────────────────

def ensure_update_history_table() -> None:
    conn = get_connection()
    cid = id(conn)
    if cid in _history_init_conn_ids:
        return
    dialect = getattr(conn, "dialect", "sqlite")
    pk = "INTEGER PRIMARY KEY AUTOINCREMENT" if dialect == "sqlite" else "BIGINT AUTO_INCREMENT PRIMARY KEY"
    conn.execute(
        f'CREATE TABLE IF NOT EXISTS "{_HISTORY_TABLE}" ('
        f"id {pk}, "
        "layer TEXT NOT NULL, "
        "target_id TEXT NOT NULL, "
        "from_version TEXT NOT NULL, "
        "to_version TEXT NOT NULL, "
        "channel TEXT NOT NULL, "
        "status TEXT NOT NULL, "
        "sha256 TEXT, "
        "key_id TEXT, "
        "backup_path TEXT, "
        "actor_id INTEGER, "
        "actor_email TEXT, "
        "error_message TEXT, "
        "started_at TEXT NOT NULL, "
        "finished_at TEXT NOT NULL"
        ")"
    )
    try:
        conn.commit()
    except Exception:
        pass
    _history_init_conn_ids.add(cid)


def record_update_history(
    *,
    layer: str,
    target_id: str,
    from_version: str,
    to_version: str,
    channel: str,
    status: str,
    sha256: str = "",
    key_id: str = "",
    backup_path: str = "",
    actor=None,
    error_message: str = "",
    started_at: str = "",
) -> int:
    try:
        ensure_update_history_table()
        conn = get_connection()
        now = _utc_now()
        cur = conn.execute(
            f'INSERT INTO "{_HISTORY_TABLE}" '
            "(layer, target_id, from_version, to_version, channel, status, sha256, key_id, "
            "backup_path, actor_id, actor_email, error_message, started_at, finished_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                str(layer)[:32],
                str(target_id)[:64],
                str(from_version)[:32],
                str(to_version)[:32],
                str(channel)[:32],
                str(status)[:32],
                str(sha256)[:64],
                str(key_id)[:64],
                str(backup_path)[:500],
                getattr(actor, "id", None) if actor is not None else None,
                str(getattr(actor, "email", "") if actor is not None else "")[:191],
                _redact(error_message),
                started_at or now,
                now,
            ),
        )
        try:
            conn.commit()
        except Exception:
            pass
        return int(getattr(cur, "lastrowid", 0) or 0)
    except Exception:
        return 0


def list_update_history(*, layer: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
    ensure_update_history_table()
    conn = get_connection()
    lim = max(1, min(200, int(limit or 50)))
    if layer:
        rows = conn.execute(
            f'SELECT id, layer, target_id, from_version, to_version, channel, status, sha256, '
            f'key_id, backup_path, actor_email, error_message, started_at, finished_at '
            f'FROM "{_HISTORY_TABLE}" WHERE layer = ? ORDER BY id DESC LIMIT ?',
            (layer, lim),
        ).fetchall()
    else:
        rows = conn.execute(
            f'SELECT id, layer, target_id, from_version, to_version, channel, status, sha256, '
            f'key_id, backup_path, actor_email, error_message, started_at, finished_at '
            f'FROM "{_HISTORY_TABLE}" ORDER BY id DESC LIMIT ?',
            (lim,),
        ).fetchall()
    return [
        {
            "id": r[0], "layer": r[1], "target_id": r[2], "from_version": r[3],
            "to_version": r[4], "channel": r[5], "status": r[6], "sha256": r[7],
            "key_id": r[8], "backup_path": r[9], "actor_email": r[10],
            "error_message": r[11], "started_at": r[12], "finished_at": r[13],
        }
        for r in rows
    ]


# ── Concurrent Update Lock ────────────────────────────────────────────────────

@contextmanager
def update_lock(lock_path: str | Path | None = None):
    """Acquire an exclusive atomic lockfile guarding concurrent update attempts."""
    target = Path(lock_path) if lock_path else (config.BASE_DIR / "instance" / ".pyupdate.lock")
    target.parent.mkdir(parents=True, exist_ok=True)
    fd = None
    acquired = False
    try:
        fd = os.open(str(target), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        acquired = True
        payload = json.dumps({"pid": os.getpid(), "started_at": _utc_now()}).encode("utf-8")
        os.write(fd, payload)
        os.close(fd)
        fd = None
        yield target
    except FileExistsError as exc:
        raise UpdateLockError("Another update is currently in progress (lock held).") from exc
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        if acquired and target.exists():
            try:
                target.unlink()
            except OSError:
                pass


# ── URL Validation, Rate-Limited Update Check & SSRF-Guarded Download ─────────

def validate_release_url(
    url: str,
    *,
    allowed_hosts: frozenset[str] = TRUSTED_RELEASE_HOSTS,
    require_https: bool = True,
    allow_private: bool = False,
) -> str:
    """Validate scheme, trusted hostname allowlist, and SSRF IP rules."""
    from blocks.http_client import SSRFBlockedError, validate_outbound_url

    parsed = urllib.parse.urlparse((url or "").strip())
    scheme = parsed.scheme.lower()
    if require_https and scheme != "https":
        raise UpdateError(f"Release URL must use HTTPS (got {scheme!r}).")
    if scheme not in ("http", "https"):
        raise UpdateError(f"Unsupported release URL scheme: {scheme!r}")
    host = (parsed.hostname or "").lower()
    if not host or (allowed_hosts and host not in {h.lower() for h in allowed_hosts}):
        raise UpdateError(f"Untrusted release host: {host!r}")
    try:
        validate_outbound_url(url, allow_private=allow_private)
    except SSRFBlockedError as exc:
        raise UpdateError(f"Release URL blocked by SSRF guard: {exc}") from exc
    return url


def check_for_core_updates(
    *,
    channel: str | None = None,
    api_url: str | None = None,
    current_version: str = CORE_VERSION,
    fetcher: Callable[[str], dict[str, Any]] | None = None,
    min_interval_seconds: int = DEFAULT_CHECK_INTERVAL_SECONDS,
    force: bool = False,
    actor=None,
) -> dict[str, Any]:
    """
    Rate-limited check against the official GitHub Releases API (never `git pull`).
    Uses blocks.http_client.remote_get() for TLS + SSRF safety.
    """
    from blocks.cache import get_transient, set_transient

    chan = (channel or config.RELEASE_CHANNEL or "stable").lower()
    if chan not in ALLOWED_CHANNELS:
        raise UpdateError(f"Unsupported release channel: {chan!r}")
    url = api_url or config.RELEASE_URL or DEFAULT_RELEASE_API_URL
    validate_release_url(url)

    cache_key = f"pyserver_update_check_{chan}"
    if not force:
        cached = get_transient(cache_key)
        if isinstance(cached, dict):
            return {**cached, "cached": True}

    if fetcher is not None:
        release = fetcher(url)
    else:
        from blocks.http_client import remote_get

        resp = remote_get(
            url,
            headers={"Accept": "application/vnd.github+json", "User-Agent": f"PyServer/{current_version}"},
            timeout=10,
            max_bytes=2 * 1024 * 1024,
        )
        if not resp.ok:
            raise UpdateError(f"Release check failed with HTTP {resp.status}.")
        release = resp.json()

    latest_tag = str(release.get("tag_name") or "").strip().lstrip("v")
    has_update = False
    if latest_tag and is_valid_version(latest_tag):
        has_update = compare_versions(latest_tag, current_version) > 0

    assets = [
        {"name": str(a.get("name", "")), "url": str(a.get("browser_download_url", "")), "size": int(a.get("size", 0) or 0)}
        for a in (release.get("assets") or [])
        if isinstance(a, dict)
    ]
    result = {
        "channel": chan,
        "current_version": current_version,
        "latest_version": latest_tag,
        "update_available": has_update,
        "html_url": str(release.get("html_url", "")),
        "published_at": str(release.get("published_at", "")),
        "notes_preview": str(release.get("body", ""))[:1000],
        "assets": assets,
        "checked_at": _utc_now(),
        "cached": False,
    }
    set_transient(cache_key, result, expiration=max(30, int(min_interval_seconds)))
    _audit("update.checked", f"Checked {chan} channel: current={current_version} latest={latest_tag}", actor=actor)
    return result


def download_release_package(
    url: str,
    *,
    allowed_hosts: frozenset[str] = TRUSTED_RELEASE_HOSTS,
    max_bytes: int = MAX_UPDATE_UNPACKED,
    timeout: int = 30,
) -> bytes:
    """Download a release artifact over verified HTTPS with host allowlist and SSRF guard."""
    from blocks.http_client import remote_get

    validate_release_url(url, allowed_hosts=allowed_hosts)
    resp = remote_get(url, timeout=timeout, max_bytes=max_bytes)
    if not resp.ok:
        raise UpdateError(f"Failed to download release package (HTTP {resp.status}).")
    return resp.body


# ── Manifest Schema & Compatibility Validation ────────────────────────────────

def validate_core_manifest(
    manifest: dict[str, Any],
    *,
    enforce_trusted_host: bool = True,
) -> None:
    if not isinstance(manifest, dict):
        raise UpdateError("Release manifest must be a JSON object.")
    missing = [f for f in REQUIRED_MANIFEST_FIELDS if f not in manifest]
    if missing:
        raise UpdateError(f"Release manifest missing required field(s): {', '.join(missing)}")
    if manifest.get("product") != PRODUCT_ID:
        raise UpdateError(f"Unexpected product identity: {manifest.get('product')!r} (expected {PRODUCT_ID!r}).")
    if not is_valid_version(str(manifest.get("version", ""))):
        raise UpdateError(f"Invalid release version: {manifest.get('version')!r}")
    if str(manifest.get("channel", "")).lower() not in ALLOWED_CHANNELS:
        raise UpdateError(f"Invalid release channel: {manifest.get('channel')!r}")
    sha = str(manifest.get("sha256", "")).strip().lower()
    if len(sha) != 64 or not all(c in "0123456789abcdef" for c in sha):
        raise UpdateError("Release manifest sha256 must be 64 lowercase hex characters.")
    if enforce_trusted_host:
        validate_release_url(str(manifest.get("download_url", "")))


def _check_python_spec(spec: str, py_ver: tuple[int, int]) -> bool:
    """Evaluate simple comma-separated specs like '>=3.11,<3.16'."""
    for part in (spec or "").split(","):
        tok = part.strip()
        if not tok:
            continue
        m = re.fullmatch(r"(>=|<=|>|<|==)\s*(\d+)(?:\.(\d+))?(?:\.\d+)?", tok)
        if not m:
            return False
        op = m.group(1)
        target = (int(m.group(2)), int(m.group(3) or 0))
        if op == ">=" and not (py_ver >= target):
            return False
        if op == "<=" and not (py_ver <= target):
            return False
        if op == ">" and not (py_ver > target):
            return False
        if op == "<" and not (py_ver < target):
            return False
        if op == "==" and not (py_ver == target):
            return False
    return True


def check_runtime_compatibility(
    manifest: dict[str, Any],
    *,
    python_version: tuple[int, int] | None = None,
    db_engine: str | None = None,
    current_version: str = CORE_VERSION,
) -> None:
    """Verify Python runtime, DB engine, and minimum current PyServer version."""
    import sys

    py_ver = python_version if python_version is not None else (sys.version_info.major, sys.version_info.minor)
    py_spec = str(manifest.get("python_requires", "")).strip()
    if py_spec and not _check_python_spec(py_spec, py_ver):
        raise UpdateError(f"Incompatible Python runtime {py_ver[0]}.{py_ver[1]} (requires {py_spec}).")

    db_req = manifest.get("db_requires")
    active_engine = db_engine
    if active_engine is None:
        try:
            active_engine = getattr(get_connection(), "dialect", "sqlite")
        except Exception:
            active_engine = "sqlite"
    if isinstance(db_req, dict) and active_engine not in db_req:
        raise UpdateError(f"Database engine {active_engine!r} is not supported by this release.")

    min_ver = str(manifest.get("min_pyserver_version", "")).strip()
    if min_ver and is_valid_version(min_ver) and is_valid_version(current_version):
        if compare_versions(current_version, min_ver) < 0:
            raise UpdateError(
                f"Installed PyServer {current_version} is older than required minimum {min_ver}."
            )


def check_extension_compatibility(
    target_version: str,
    *,
    plugin_loader=None,
) -> list[str]:
    """Return list of installed plugins declaring REQUIRES_PYSERVER > target_version."""
    issues: list[str] = []
    if plugin_loader is None:
        return issues
    for info in getattr(plugin_loader, "list_plugins", lambda: [])():
        req = str((info or {}).get("requires_pyserver") or "").strip().lstrip(">=").strip()
        if req and is_valid_version(req) and is_valid_version(target_version):
            if compare_versions(target_version, req) < 0:
                issues.append(f"{info.get('slug', 'plugin')} requires PyServer >= {req}")
    return issues


# ── Safe ZIP Extraction & Layer Policy Enforcement ────────────────────────────

def _strip_common_root(names: list[str]) -> str:
    """Return '<dir>/' if every non-directory member shares a single top-level directory not in Core."""
    tops = {n.split("/", 1)[0] for n in names if "/" in n and n.split("/", 1)[0]}
    if len(tops) != 1:
        return ""
    only = next(iter(tops))
    # Never strip a real top-level PyServer directory (like 'core/' or 'blocks/').
    if classify_path(f"{only}/probe.py") != "forbidden":
        return ""
    if all(n.startswith(f"{only}/") for n in names):
        return f"{only}/"
    return ""


def _extract_safe_zip(
    data: bytes,
    staging: Path,
    *,
    path_validator: Callable[[str], None] | None = None,
    strip_single_root: bool = False,
) -> tuple[int, list[str]]:
    try:
        ctx = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise UpdateError("Package is not a valid zip archive.") from exc

    written = 0
    extracted_paths: list[str] = []
    with ctx as zf:
        members = [m for m in zf.infolist() if not m.filename.startswith("__MACOSX/")]
        if not members or len(members) > MAX_UPDATE_FILES:
            raise UpdateError("Archive is empty or contains too many files.")
        if sum(m.file_size for m in members) > MAX_UPDATE_UNPACKED:
            raise UpdateError("Archive exceeds unpacked size limit.")

        prefix = ""
        if strip_single_root:
            file_names = [m.filename for m in members if not m.filename.endswith("/")]
            prefix = _strip_common_root(file_names)

        # Pass 1: validate EVERY member BEFORE writing a single byte.
        validated: list[tuple[zipfile.ZipInfo, str]] = []
        for m in members:
            name = m.filename
            clean = posixpath.normpath(name)
            if (name.startswith(("/", "\\")) or "\\" in name or ":" in name.split("/")[0]
                    or clean == ".." or clean.startswith("../")):
                raise UpdateError(f"Unsafe path in package: {name}")
            if (m.external_attr >> 16) & 0o170000 == 0o120000:
                raise UpdateError(f"Symlinks are forbidden in package: {name}")
            mode_type = (m.external_attr >> 16) & 0o170000
            if mode_type not in (0, 0o100000, 0o040000):
                raise UpdateError(f"Unsupported special file type in package: {name}")
            if name.endswith("/"):
                continue
            rel = name[len(prefix):] if prefix and name.startswith(prefix) else name
            norm = normalize_rel_path(rel)
            if norm is None:
                raise UpdateError(f"Unsafe normalized path in package: {name}")
            if path_validator is not None:
                path_validator(norm)
            validated.append((m, norm))

        if not validated:
            raise UpdateError("Package contains no installable files.")

        staging_resolved = str(staging.resolve()) + os.sep
        for m, norm in validated:
            dest = (staging / norm).resolve()
            if not str(dest).startswith(staging_resolved):
                raise UpdateError(f"Unsafe path in package: {norm}")
            dest.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(m) as src, open(dest, "wb") as out:
                while True:
                    chunk = src.read(65536)
                    if not chunk:
                        break
                    written += len(chunk)
                    if written > MAX_UPDATE_UNPACKED:
                        raise UpdateError("Archive exceeds unpacked size limit.")
                    out.write(chunk)
            extracted_paths.append(norm)
    return written, extracted_paths


def _make_secure_tempdir(prefix: str, parent: Path) -> Path:
    parent.mkdir(parents=True, exist_ok=True)
    d = Path(tempfile.mkdtemp(prefix=prefix, dir=str(parent)))
    try:
        os.chmod(d, stat.S_IRWXU)
    except OSError:
        pass
    return d


# ── Database Snapshot Helpers (SQLite Online Backup + Pluggable Hooks) ────────

def _sqlite_file_path() -> Path | None:
    try:
        conn = get_connection()
    except Exception:
        return None
    if getattr(conn, "dialect", "sqlite") != "sqlite":
        return None
    try:
        row = conn.execute("PRAGMA database_list").fetchone()
    except Exception:
        return None
    if not row:
        return None
    file_path = row[2] if not hasattr(row, "keys") else row["file"]
    if not file_path or file_path == ":memory:":
        return None
    p = Path(file_path)
    return p if p.is_file() else None


def _backup_database(backup_dir: Path, db_backup_fn: Callable[[Path], str] | None = None) -> str:
    if db_backup_fn is not None:
        return str(db_backup_fn(backup_dir) or "")
    db_file = _sqlite_file_path()
    if db_file is None:
        return ""
    dest = backup_dir / "database-backup.sqlite3"
    src_conn = get_connection()
    dst_conn = sqlite3.connect(str(dest))
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
    return str(dest)


def _restore_database(backup_path: str, db_restore_fn: Callable[[str], None] | None = None) -> bool:
    if db_restore_fn is not None:
        db_restore_fn(backup_path)
        return True
    if not backup_path:
        return False
    src_path = Path(backup_path)
    if not src_path.is_file():
        return False
    dst_conn = get_connection()
    if getattr(dst_conn, "dialect", "sqlite") != "sqlite":
        return False
    src_conn = sqlite3.connect(str(src_path))
    try:
        src_conn.backup(dst_conn)
        dst_conn.commit()
    finally:
        src_conn.close()
    return True


def _set_maintenance(enabled: bool, maintenance_fn: Callable[[bool], None] | None = None) -> None:
    if maintenance_fn is not None:
        maintenance_fn(enabled)
        return
    try:
        from cms.settings.model import Setting
        Setting.set_value("maintenance_mode", "1" if enabled else "0", group="system", autoload="yes")
    except Exception:
        pass


def _verify_python_syntax(root: Path, rel_paths: list[str]) -> None:
    for rel in rel_paths:
        if not rel.endswith(".py"):
            continue
        p = root / rel
        if p.is_file():
            py_compile.compile(str(p), doraise=True)


def _atomic_copy_replace(src: Path, dst: Path) -> None:
    """Replace *dst* atomically via sibling temp file + os.replace()."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".pyupd-", dir=str(dst.parent))
    try:
        with os.fdopen(fd, "wb") as out, open(src, "rb") as inp:
            shutil.copyfileobj(inp, out)
        os.replace(tmp_name, dst)
    except Exception:
        if os.path.exists(tmp_name):
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
        raise


def _check_disk_space(target_dir: Path, required_bytes: int) -> None:
    try:
        usage = shutil.disk_usage(str(target_dir))
    except OSError as exc:
        raise UpdateError(f"Unable to inspect available disk space: {exc}") from exc
    if usage.free < required_bytes:
        raise UpdateError(
            f"Insufficient disk space: {usage.free} bytes free, need at least {required_bytes} bytes."
        )


def _restore_core_snapshot(target: Path, backup_dir: Path, replaced_files: list[str], created_files: list[str]) -> None:
    files_root = backup_dir / "files"
    for rel in replaced_files:
        bak = files_root / rel
        if bak.is_file():
            _atomic_copy_replace(bak, target / rel)
    for rel in created_files:
        p = target / rel
        if p.is_file():
            try:
                p.unlink()
            except OSError:
                pass


# ── Production 18-Step Staged Core Updater ────────────────────────────────────

def stage_and_apply_core_update(
    install_root: str | Path,
    zip_bytes: bytes,
    manifest: dict[str, Any],
    *,
    keyring: TrustedKeyring | None = None,
    backup_root: str | Path | None = None,
    lock_path: str | Path | None = None,
    current_version: str = CORE_VERSION,
    min_free_bytes: int = DEFAULT_MIN_FREE_BYTES,
    enforce_trusted_host: bool = True,
    db_engine: str | None = None,
    plugin_loader=None,
    maintenance_fn: Callable[[bool], None] | None = None,
    db_backup_fn: Callable[[Path], str] | None = None,
    db_restore_fn: Callable[[str], None] | None = None,
    migration_fn: Callable[[], Any] | None = None,
    startup_verify_fn: Callable[[Path, list[str]], None] | None = None,
    health_check_fn: Callable[[Path], None] | None = None,
    actor=None,
) -> dict[str, Any]:
    """
    Execute the mandatory Part 13 staged, signed, backed-up Core update workflow.

    Guarantees:
      - Only Layer 1 ('core') paths may be present in the package.
      - Layer 2 (plugins, mu-plugins, themes, child themes, dropins) and Layer 3
        (custom/, uploads/, instance/, backups/, logs/, .env, DB files) are never touched.
      - Previous core files remain backed up after success AND are automatically restored
        (with optional DB restore) on any failure during swap, migration, startup, or health check.
    """
    target = Path(install_root).resolve()
    b_root = Path(backup_root).resolve() if backup_root else (target / "backups")
    started_at = _utc_now()
    to_version = str(manifest.get("version", "")) if isinstance(manifest, dict) else ""
    channel = str(manifest.get("channel", "stable")) if isinstance(manifest, dict) else "stable"
    key_id = str(manifest.get("key_id", "")) if isinstance(manifest, dict) else ""
    pkg_sha = compute_sha256(zip_bytes)

    def _reject(reason: str) -> None:
        record_update_history(
            layer="core", target_id="pyserver", from_version=current_version,
            to_version=to_version, channel=channel, status="rejected",
            sha256=pkg_sha, key_id=key_id, actor=actor,
            error_message=reason, started_at=started_at,
        )
        _audit("update.rejected", reason, actor=actor, target_id=to_version or "unknown")
        raise UpdateError(reason)

    with update_lock(lock_path or (target / "instance" / ".pyupdate.lock")):
        _check_disk_space(target, max(int(min_free_bytes), len(zip_bytes) * 3))

        # 1. Manifest schema & product identity
        try:
            validate_core_manifest(manifest, enforce_trusted_host=enforce_trusted_host)
        except UpdateError as exc:
            _reject(str(exc))

        # 2. Ed25519 manifest authenticity against trusted keyring
        try:
            verify_manifest_signature(manifest, keyring=keyring)
        except SignatureVerificationError as exc:
            _reject(f"Signature verification failed: {exc}")

        # 3. Package SHA-256 integrity (constant-time)
        if not verify_package_checksum(zip_bytes, str(manifest.get("sha256", ""))):
            _reject("SHA-256 checksum verification failed.")

        # 4. Runtime, DB & extension compatibility checks
        try:
            check_runtime_compatibility(manifest, db_engine=db_engine, current_version=current_version)
        except UpdateError as exc:
            _reject(str(exc))
        ext_issues = check_extension_compatibility(to_version, plugin_loader=plugin_loader)
        if ext_issues:
            _reject("Incompatible extension(s): " + "; ".join(ext_issues))

        # 5. Extract to isolated secure staging dir & enforce Layer 1 ONLY policy
        staging = _make_secure_tempdir(".pyupdate-stage-", b_root)
        backup_dir: Path | None = None
        replaced_files: list[str] = []
        created_files: list[str] = []
        db_backup_path = ""
        maintenance_active = False
        rollback_failed = False

        try:
            def _core_only(rel: str) -> None:
                layer = classify_path(rel)
                if layer != "core":
                    raise UpdateError(
                        f"Core package attempted to modify non-core ({layer}) path: {rel}"
                    )

            try:
                bytes_written, extracted = _extract_safe_zip(
                    zip_bytes, staging, path_validator=_core_only, strip_single_root=True
                )
            except UpdateError as exc:
                _reject(str(exc))

            # 6. Pre-update backup (core files to be replaced + DB online snapshot)
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            backup_dir = _make_secure_tempdir(f"core-{current_version}-to-{to_version}-{stamp}-", b_root)
            files_backup_root = backup_dir / "files"
            to_replace = [rel for rel in extracted if (target / rel).exists()]
            to_create = [rel for rel in extracted if not (target / rel).exists()]
            for rel in to_replace:
                bak_dest = files_backup_root / rel
                bak_dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(target / rel, bak_dest)

            db_backup_path = _backup_database(backup_dir, db_backup_fn=db_backup_fn)
            if manifest.get("migrations") and db_backup_fn is None and _sqlite_file_path() is None:
                # Explicitly warn in metadata for MySQL / :memory: when no external backup hook is provided.
                db_note = "no_builtin_file_backup"
            else:
                db_note = "backed_up" if db_backup_path else "none"

            backup_meta = {
                "layer": "core",
                "from_version": current_version,
                "to_version": to_version,
                "channel": channel,
                "key_id": key_id,
                "sha256": pkg_sha,
                "replaced_files": to_replace,
                "created_files": to_create,
                "db_backup_path": db_backup_path,
                "db_backup_status": db_note,
                "created_at": _utc_now(),
            }
            (backup_dir / "backup.json").write_text(json.dumps(backup_meta, indent=2), encoding="utf-8")

            # 7. Maintenance mode ON
            _set_maintenance(True, maintenance_fn=maintenance_fn)
            maintenance_active = True
            _audit("update.core.started", f"Core update {current_version} -> {to_version} started", actor=actor, target_id=to_version)

            # 8. Install staged core files (atomic replace per file), migrate, verify & health check
            try:
                for rel in extracted:
                    was_existing = (target / rel).exists()
                    _atomic_copy_replace(staging / rel, target / rel)
                    if was_existing:
                        replaced_files.append(rel)
                    else:
                        created_files.append(rel)

                if migration_fn is not None:
                    migration_fn()

                if startup_verify_fn is not None:
                    startup_verify_fn(target, extracted)
                else:
                    _verify_python_syntax(target, extracted)

                if health_check_fn is not None:
                    health_check_fn(target)
            except Exception as exc:
                # 9. Automatic rollback on ANY post-backup failure
                db_restored = False
                try:
                    _restore_core_snapshot(target, backup_dir, replaced_files, created_files)
                    if db_backup_path or db_restore_fn is not None:
                        db_restored = _restore_database(db_backup_path, db_restore_fn=db_restore_fn)
                except Exception as rb_exc:
                    rollback_failed = True
                    msg = f"Core update failed ({exc}) AND rollback encountered error ({rb_exc}). Maintenance mode kept active."
                    record_update_history(
                        layer="core", target_id="pyserver", from_version=current_version,
                        to_version=to_version, channel=channel, status="failed",
                        sha256=pkg_sha, key_id=key_id, backup_path=str(backup_dir),
                        actor=actor, error_message=msg, started_at=started_at,
                    )
                    _audit("update.core.failed", msg, actor=actor, target_id=to_version)
                    raise UpdateError(msg) from exc

                msg = f"Core update failed and rolled back (db_restored={db_restored}): {exc}"
                record_update_history(
                    layer="core", target_id="pyserver", from_version=current_version,
                    to_version=to_version, channel=channel, status="rolled_back",
                    sha256=pkg_sha, key_id=key_id, backup_path=str(backup_dir),
                    actor=actor, error_message=msg, started_at=started_at,
                )
                _audit("update.core.rolled_back", msg, actor=actor, target_id=to_version)
                raise UpdateError(msg) from exc

            # 10. Success — keep backup for manual rollback, record history & audit
            record_update_history(
                layer="core", target_id="pyserver", from_version=current_version,
                to_version=to_version, channel=channel, status="success",
                sha256=pkg_sha, key_id=key_id, backup_path=str(backup_dir),
                actor=actor, started_at=started_at,
            )
            _audit("update.core.succeeded", f"Core updated {current_version} -> {to_version} ({len(extracted)} files)", actor=actor, target_id=to_version)
            return {
                "ok": True,
                "from_version": current_version,
                "to_version": to_version,
                "channel": channel,
                "key_id": key_id,
                "sha256": pkg_sha,
                "bytes_written": bytes_written,
                "files_replaced": len(replaced_files),
                "files_created": len(created_files),
                "backup_dir": str(backup_dir),
                "db_backup_path": db_backup_path,
            }
        finally:
            if maintenance_active and not rollback_failed:
                _set_maintenance(False, maintenance_fn=maintenance_fn)
            if staging.exists():
                shutil.rmtree(staging, ignore_errors=True)


def list_backups(backup_root: str | Path | None = None) -> list[dict[str, Any]]:
    root = Path(backup_root) if backup_root else config.BACKUPS_DIR
    if not root.is_dir():
        return []
    out: list[dict[str, Any]] = []
    for meta_file in sorted(root.glob("*/backup.json"), reverse=True):
        try:
            data = json.loads(meta_file.read_text(encoding="utf-8"))
            data["backup_dir"] = str(meta_file.parent)
            out.append(data)
        except (OSError, ValueError):
            continue
    return out


def rollback_core_update(
    install_root: str | Path,
    backup_dir: str | Path,
    *,
    lock_path: str | Path | None = None,
    restore_db: bool = False,
    db_restore_fn: Callable[[str], None] | None = None,
    maintenance_fn: Callable[[bool], None] | None = None,
    health_check_fn: Callable[[Path], None] | None = None,
    actor=None,
) -> dict[str, Any]:
    """Manually restore a previous Core release from a backup directory created by the updater."""
    target = Path(install_root).resolve()
    bdir = Path(backup_dir).resolve()
    meta_file = bdir / "backup.json"
    if not meta_file.is_file():
        raise UpdateError("Backup metadata file (backup.json) not found.")
    meta = json.loads(meta_file.read_text(encoding="utf-8"))
    started_at = _utc_now()

    with update_lock(lock_path or (target / "instance" / ".pyupdate.lock")):
        _set_maintenance(True, maintenance_fn=maintenance_fn)
        try:
            _restore_core_snapshot(
                target,
                bdir,
                list(meta.get("replaced_files") or []),
                list(meta.get("created_files") or []),
            )
            db_restored = False
            if restore_db and (meta.get("db_backup_path") or db_restore_fn is not None):
                db_restored = _restore_database(str(meta.get("db_backup_path") or ""), db_restore_fn=db_restore_fn)
            if health_check_fn is not None:
                health_check_fn(target)
        finally:
            _set_maintenance(False, maintenance_fn=maintenance_fn)

    record_update_history(
        layer="core", target_id="pyserver",
        from_version=str(meta.get("to_version", "")),
        to_version=str(meta.get("from_version", "")),
        channel=str(meta.get("channel", "stable")),
        status="rolled_back",
        sha256=str(meta.get("sha256", "")),
        key_id=str(meta.get("key_id", "")),
        backup_path=str(bdir),
        actor=actor,
        error_message="Manual rollback executed",
        started_at=started_at,
    )
    _audit("update.core.rolled_back", f"Manual rollback to {meta.get('from_version', '')}", actor=actor, target_id=str(meta.get("from_version", "")))
    return {"ok": True, "restored_version": str(meta.get("from_version", "")), "db_restored": db_restored}


# ── Independent Extension Updater (Layer 2 Only) ──────────────────────────────

def apply_extension_update(
    install_root: str | Path,
    *,
    ext_type: str,  # "plugin" | "theme"
    slug: str,
    channel: str,   # official_plugin | third_party_plugin | official_theme | third_party_theme
    zip_bytes: bytes,
    manifest: dict[str, Any],
    keyring: TrustedKeyring | None = None,
    backup_root: str | Path | None = None,
    lock_path: str | Path | None = None,
    current_version: str = "0.0.0",
    post_verify: Callable[[Path], None] | None = None,
    actor=None,
) -> dict[str, Any]:
    """
    Update a single plugin or theme independently of PyServer Core.
    Strictly scoped to plugins/<slug>/ or themes/<slug>/ — never modifies Core or Layer 3.
    """
    if ext_type not in ("plugin", "theme"):
        raise UpdateError(f"Unsupported extension type: {ext_type!r}")
    if channel not in EXTENSION_CHANNELS:
        raise UpdateError(f"Unsupported extension channel: {channel!r}")
    if not _SLUG_RE.fullmatch(slug or ""):
        raise UpdateError(f"Invalid extension slug: {slug!r}")

    target_root = Path(install_root).resolve()
    ext_dir = target_root / ("plugins" if ext_type == "plugin" else "themes") / slug
    b_root = Path(backup_root).resolve() if backup_root else (target_root / "backups" / "extensions")
    started_at = _utc_now()
    to_version = str(manifest.get("version", "")) if isinstance(manifest, dict) else ""
    pkg_sha = compute_sha256(zip_bytes)

    with update_lock(lock_path or (target_root / "instance" / ".pyupdate.lock")):
        if not isinstance(manifest, dict) or manifest.get("slug") != slug or manifest.get("ext_type") != ext_type:
            raise UpdateError("Extension manifest identity does not match target extension.")
        if not is_valid_version(to_version):
            raise UpdateError(f"Invalid extension version: {to_version!r}")
        if manifest.get("requires_pyserver") and is_valid_version(str(manifest["requires_pyserver"])):
            if compare_versions(CORE_VERSION, str(manifest["requires_pyserver"])) < 0:
                raise UpdateError(
                    f"Extension requires PyServer >= {manifest['requires_pyserver']} (have {CORE_VERSION})."
                )
        try:
            verify_manifest_signature(manifest, keyring=keyring)
        except SignatureVerificationError as exc:
            record_update_history(
                layer=ext_type, target_id=slug, from_version=current_version,
                to_version=to_version, channel=channel, status="rejected",
                sha256=pkg_sha, key_id=str(manifest.get("key_id", "")),
                actor=actor, error_message=str(exc), started_at=started_at,
            )
            raise UpdateError(f"Extension signature verification failed: {exc}") from exc
        if not verify_package_checksum(zip_bytes, str(manifest.get("sha256", ""))):
            raise UpdateError("Extension SHA-256 checksum verification failed.")

        staging = _make_secure_tempdir(f".pyext-{slug}-", b_root)
        backup_dir = _make_secure_tempdir(f"{ext_type}-{slug}-{current_version}-", b_root)
        try:
            bytes_written, extracted = _extract_safe_zip(zip_bytes, staging, strip_single_root=True)
            had_existing = ext_dir.exists()
            if had_existing:
                shutil.copytree(ext_dir, backup_dir / "files", dirs_exist_ok=True)
                shutil.rmtree(ext_dir)
            ext_dir.parent.mkdir(parents=True, exist_ok=True)
            os.replace(staging, ext_dir)
            try:
                _verify_python_syntax(ext_dir, extracted)
                if post_verify is not None:
                    post_verify(ext_dir)
            except Exception as exc:
                if ext_dir.exists():
                    shutil.rmtree(ext_dir)
                if had_existing and (backup_dir / "files").exists():
                    shutil.copytree(backup_dir / "files", ext_dir, dirs_exist_ok=True)
                msg = f"Extension update rolled back: {exc}"
                record_update_history(
                    layer=ext_type, target_id=slug, from_version=current_version,
                    to_version=to_version, channel=channel, status="rolled_back",
                    sha256=pkg_sha, key_id=str(manifest.get("key_id", "")),
                    backup_path=str(backup_dir), actor=actor,
                    error_message=msg, started_at=started_at,
                )
                _audit("update.extension.rolled_back", msg, actor=actor, target_type=ext_type, target_id=slug)
                raise UpdateError(msg) from exc

            record_update_history(
                layer=ext_type, target_id=slug, from_version=current_version,
                to_version=to_version, channel=channel, status="success",
                sha256=pkg_sha, key_id=str(manifest.get("key_id", "")),
                backup_path=str(backup_dir) if had_existing else "",
                actor=actor, started_at=started_at,
            )
            _audit("update.extension.succeeded", f"Updated {ext_type} {slug} -> {to_version}", actor=actor, target_type=ext_type, target_id=slug)
            return {
                "ok": True,
                "ext_type": ext_type,
                "slug": slug,
                "channel": channel,
                "to_version": to_version,
                "bytes_written": bytes_written,
                "backup_dir": str(backup_dir) if had_existing else "",
                "sha256": pkg_sha,
            }
        finally:
            if staging.exists():
                shutil.rmtree(staging, ignore_errors=True)


# ── Preserved Generic Atomic ZIP Swap Helper (Phase 10.2 Compatibility) ───────

def apply_zip_update(
    target_dir: str | Path,
    zip_bytes: bytes,
    *,
    expected_sha256: str,
    backup_root: str | Path | None = None,
    post_verify: Callable[[Path], None] | None = None,
) -> dict:
    """
    Verify checksum, extract safely, back up *target_dir*, swap atomically,
    and automatically roll back if *post_verify* raises.
    """
    if not verify_package_checksum(zip_bytes, expected_sha256):
        raise UpdateError("SHA-256 checksum verification failed.")

    target = Path(target_dir).resolve()
    parent = target.parent
    parent.mkdir(parents=True, exist_ok=True)
    staging = _make_secure_tempdir(".pyupdate-stage-", parent)
    b_root = Path(backup_root).resolve() if backup_root else parent
    backup_dir = _make_secure_tempdir(".pyupdate-bak-", b_root)

    try:
        bytes_written, _extracted = _extract_safe_zip(zip_bytes, staging)
        had_existing = target.exists()
        if had_existing:
            shutil.copytree(target, backup_dir, dirs_exist_ok=True)
            shutil.rmtree(target)
        os.replace(staging, target)
        try:
            if post_verify is not None:
                post_verify(target)
        except Exception as exc:
            if target.exists():
                shutil.rmtree(target)
            if had_existing and backup_dir.exists():
                shutil.copytree(backup_dir, target, dirs_exist_ok=True)
            raise UpdateError(f"Update verification failed (rolled back): {exc}") from exc
        return {
            "ok": True,
            "bytes_written": bytes_written,
            "backup_dir": str(backup_dir) if had_existing else "",
            "sha256": compute_sha256(zip_bytes),
        }
    except Exception:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
        raise
