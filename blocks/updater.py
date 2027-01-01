"""
blocks/updater.py – Safe SHA-256 verified ZIP package updater with automatic rollback.

Validates checksums in constant time, rejects path traversal / symlinks / oversized
archives, snapshots the existing directory before swapping, runs an optional
post-update verifier, and rolls back automatically on any failure.
"""

from __future__ import annotations

import hashlib
import hmac
import io
import os
import posixpath
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Callable

MAX_UPDATE_FILES = 5000
MAX_UPDATE_UNPACKED = 100 * 1024 * 1024


class UpdateError(Exception):
    """Raised when checksum verification, extraction, or post-update verification fails."""


def compute_sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def verify_package_checksum(data: bytes, expected_sha256: str) -> bool:
    expected = (expected_sha256 or "").strip().lower()
    if len(expected) != 64:
        return False
    return hmac.compare_digest(compute_sha256(data), expected)


def _extract_safe_zip(data: bytes, staging: Path) -> int:
    try:
        ctx = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise UpdateError("Package is not a valid zip archive.") from exc
    written = 0
    with ctx as zf:
        members = [m for m in zf.infolist() if not m.filename.startswith("__MACOSX/")]
        if not members or len(members) > MAX_UPDATE_FILES:
            raise UpdateError("Archive is empty or contains too many files.")
        if sum(m.file_size for m in members) > MAX_UPDATE_UNPACKED:
            raise UpdateError("Archive exceeds unpacked size limit.")
        for m in members:
            name = m.filename
            clean = posixpath.normpath(name)
            if (name.startswith(("/", "\\")) or "\\" in name or ":" in name.split("/")[0]
                    or clean == ".." or clean.startswith("../")):
                raise UpdateError(f"Unsafe path in package: {name}")
            if (m.external_attr >> 16) & 0o170000 == 0o120000:
                raise UpdateError(f"Symlinks are forbidden in package: {name}")
        for m in members:
            if m.filename.endswith("/"):
                continue
            dest = (staging / m.filename).resolve()
            if not str(dest).startswith(str(staging.resolve()) + os.sep):
                raise UpdateError(f"Unsafe path in package: {m.filename}")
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
    return written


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
    staging = Path(tempfile.mkdtemp(prefix=".pyupdate-stage-", dir=str(parent)))
    b_root = Path(backup_root).resolve() if backup_root else parent
    b_root.mkdir(parents=True, exist_ok=True)
    backup_dir = Path(tempfile.mkdtemp(prefix=".pyupdate-bak-", dir=str(b_root)))

    try:
        bytes_written = _extract_safe_zip(zip_bytes, staging)
        had_existing = target.exists()
        if had_existing:
            shutil.copytree(target, backup_dir, dirs_exist_ok=True)
            shutil.rmtree(target)
        os.replace(staging, target)
        try:
            if post_verify is not None:
                post_verify(target)
        except Exception as exc:
            # Roll back cleanly to the pre-update snapshot.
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
