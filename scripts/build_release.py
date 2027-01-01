"""
scripts/build_release.py – Build a Layer-1-only, SHA-256-checksummed, Ed25519-signed
PyServer Core release package for distribution via GitHub Releases.

Usage:
  # Generate an offline Ed25519 signing keypair (store private seed in CI secret ONLY):
  python scripts/build_release.py --generate-keypair

  # Build a signed release bundle:
  PYSERVER_RELEASE_SIGNING_KEY=<64-hex-seed> python scripts/build_release.py \
      --version 1.1.0 --channel stable --key-id release-2027-01 --out dist
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from blocks.release_signing import generate_keypair, sign_manifest
from core.release import (
    ALLOWED_CHANNELS,
    CORE_DIRS,
    CORE_FILES,
    CORE_VERSION,
    DEFAULT_GITHUB_REPO,
    PRODUCT_ID,
    classify_path,
    is_valid_version,
)


def collect_core_files(root: Path) -> list[tuple[Path, str]]:
    """Collect ONLY Layer 1 ('core') files — strictly excludes Layer 2 & Layer 3."""
    items: list[tuple[Path, str]] = []
    for fname in sorted(CORE_FILES):
        p = root / fname
        if p.is_file() and classify_path(fname) == "core":
            items.append((p, fname))
    for dname in sorted(CORE_DIRS):
        dpath = root / dname
        if not dpath.is_dir():
            continue
        for p in sorted(dpath.rglob("*")):
            if not p.is_file():
                continue
            rel = p.relative_to(root).as_posix()
            if classify_path(rel) == "core":
                items.append((p, rel))
    return items


def build_release(
    *,
    root: Path = ROOT,
    out_dir: Path,
    version: str = CORE_VERSION,
    channel: str = "stable",
    key_id: str = "",
    private_seed_hex: str = "",
    repo: str = DEFAULT_GITHUB_REPO,
    python_requires: str = ">=3.11,<3.16",
    min_pyserver_version: str = "1.0.0",
    migrations: list[str] | None = None,
    breaking_changes: list[str] | None = None,
    security_update: bool = False,
    release_notes: str = "",
    require_signature: bool = True,
) -> dict:
    if not is_valid_version(version):
        raise ValueError(f"Invalid release version: {version!r}")
    if channel not in ALLOWED_CHANNELS:
        raise ValueError(f"Invalid channel: {channel!r}")

    out_dir.mkdir(parents=True, exist_ok=True)
    pkg_name = f"{PRODUCT_ID}-{version}-core.zip"
    zip_path = out_dir / pkg_name
    root_prefix = f"{PRODUCT_ID}-{version}"

    files = collect_core_files(root)
    if not files:
        raise RuntimeError("No core files collected for release package.")

    # Deterministic sorted ZIP timestamps for reproducible builds.
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for abs_path, rel in files:
            zi = zipfile.ZipInfo(f"{root_prefix}/{rel}", date_time=(2026, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = 0o100644 << 16
            zf.writestr(zi, abs_path.read_bytes())

    zip_bytes = zip_path.read_bytes()
    sha256 = hashlib.sha256(zip_bytes).hexdigest()
    sha_path = out_dir / f"{pkg_name}.sha256"
    sha_path.write_text(f"{sha256}  {pkg_name}\n", encoding="utf-8")

    download_url = f"https://github.com/{repo}/releases/download/v{version}/{pkg_name}"
    manifest: dict = {
        "product": PRODUCT_ID,
        "version": version,
        "channel": channel,
        "download_url": download_url,
        "sha256": sha256,
        "signature_algorithm": "ed25519",
        "key_id": key_id,
        "signature": "",
        "python_requires": python_requires,
        "db_requires": {
            "sqlite": ">=3.35",
            "mysql": ">=8.0",
            "mariadb": ">=10.6",
        },
        "min_pyserver_version": min_pyserver_version,
        "migrations": list(migrations or []),
        "breaking_changes": list(breaking_changes or []),
        "security_update": bool(security_update),
        "release_notes": release_notes or f"PyServer {version} ({channel}) release.",
        "published_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }

    if private_seed_hex:
        seed = bytes.fromhex(private_seed_hex.strip())
        if not key_id:
            raise ValueError("--key-id is required when signing a release.")
        manifest = sign_manifest(manifest, seed, key_id=key_id)
    elif require_signature:
        raise ValueError(
            "Release signing private seed not provided (set PYSERVER_RELEASE_SIGNING_KEY "
            "or pass --allow-unsigned for local dry-runs only)."
        )

    manifest_path = out_dir / "release-manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return {
        "zip_path": str(zip_path),
        "sha_path": str(sha_path),
        "manifest_path": str(manifest_path),
        "file_count": len(files),
        "sha256": sha256,
        "signed": bool(manifest.get("signature")),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Build a Layer-1 signed PyServer Core release.")
    parser.add_argument("--generate-keypair", action="store_true", help="Print a new Ed25519 keypair and exit.")
    parser.add_argument("--version", default=CORE_VERSION)
    parser.add_argument("--channel", default="stable", choices=sorted(ALLOWED_CHANNELS))
    parser.add_argument("--key-id", default=os.environ.get("PYSERVER_RELEASE_KEY_ID", ""))
    parser.add_argument("--signing-key-file", default="")
    parser.add_argument("--out", default="dist")
    parser.add_argument("--notes", default="")
    parser.add_argument("--security", action="store_true")
    parser.add_argument("--allow-unsigned", action="store_true", help="Local dry-run only (never publish unsigned).")
    args = parser.parse_args()

    if args.generate_keypair:
        seed, pub = generate_keypair()
        print("PRIVATE_SEED_HEX (store ONLY in protected GitHub Actions secret PYSERVER_RELEASE_SIGNING_KEY):")
        print(seed.hex())
        print("\nPUBLIC_KEY_HEX (safe to distribute in instance/trusted_release_keys.json):")
        print(pub.hex())
        return 0

    seed_hex = os.environ.get("PYSERVER_RELEASE_SIGNING_KEY", "").strip()
    if not seed_hex and args.signing_key_file:
        seed_hex = Path(args.signing_key_file).read_text(encoding="utf-8").strip()

    res = build_release(
        out_dir=Path(args.out),
        version=args.version,
        channel=args.channel,
        key_id=args.key_id,
        private_seed_hex=seed_hex,
        security_update=args.security,
        release_notes=args.notes,
        require_signature=not args.allow_unsigned,
    )
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
