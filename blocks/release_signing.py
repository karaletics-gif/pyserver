"""
blocks/release_signing.py – Pure-Python RFC 8032 Ed25519 signing, verification &
trusted keyring management for PyServer release manifests.

Design principles:
  - Asymmetric signatures only: production PyServer ships/loads ONLY public keys.
  - Signing private keys MUST live in protected CI secrets (never in the repo).
  - Supports multi-key rotation, retirement, revocation, and expiration via `key_id`.
  - Pure Python stdlib (zero external crypto dependencies required).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# ── RFC 8032 Section 5.1 Ed25519 Parameters ───────────────────────────────────

_P = 2**255 - 19
_L = 2**252 + 27742317777372353535851937790883648493


def _modp_inv(x: int) -> int:
    return pow(x, _P - 2, _P)


_D = (-121665 * _modp_inv(121666)) % _P
_SQRT_M1 = pow(2, (_P - 1) // 4, _P)


def _sha512(data: bytes) -> bytes:
    return hashlib.sha512(data).digest()


def _recover_x(y: int, sign: int) -> int | None:
    if y >= _P:
        return None
    x2 = (y * y - 1) * _modp_inv(_D * y * y + 1) % _P
    if x2 == 0:
        return None if sign else 0
    x = pow(x2, (_P + 3) // 8, _P)
    if (x * x - x2) % _P != 0:
        x = (x * _SQRT_M1) % _P
    if (x * x - x2) % _P != 0:
        return None
    if (x & 1) != sign:
        x = _P - x
    return x


_G_Y = (4 * _modp_inv(5)) % _P
_G_X = _recover_x(_G_Y, 0)
assert _G_X is not None
_BASE = (_G_X, _G_Y, 1, (_G_X * _G_Y) % _P)
_NEUTRAL = (0, 1, 1, 0)


def _point_add(p1: tuple[int, int, int, int], p2: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    a = ((p1[1] - p1[0]) * (p2[1] - p2[0])) % _P
    b = ((p1[1] + p1[0]) * (p2[1] + p2[0])) % _P
    c = (2 * p1[3] * p2[3] * _D) % _P
    d = (2 * p1[2] * p2[2]) % _P
    e = b - a
    f = d - c
    g = d + c
    h = b + a
    return ((e * f) % _P, (g * h) % _P, (f * g) % _P, (e * h) % _P)


def _point_mul(s: int, point: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    q = _NEUTRAL
    cur = point
    k = s
    while k > 0:
        if k & 1:
            q = _point_add(q, cur)
        cur = _point_add(cur, cur)
        k >>= 1
    return q


def _point_equal(p1: tuple[int, int, int, int], p2: tuple[int, int, int, int]) -> bool:
    if (p1[0] * p2[2] - p2[0] * p1[2]) % _P != 0:
        return False
    if (p1[1] * p2[2] - p2[1] * p1[2]) % _P != 0:
        return False
    return True


def _point_compress(point: tuple[int, int, int, int]) -> bytes:
    zinv = _modp_inv(point[2])
    x = (point[0] * zinv) % _P
    y = (point[1] * zinv) % _P
    return int.to_bytes(y | ((x & 1) << 255), 32, "little")


def _point_decompress(data: bytes) -> tuple[int, int, int, int] | None:
    if len(data) != 32:
        return None
    y = int.from_bytes(data, "little")
    sign = y >> 255
    y &= (1 << 255) - 1
    x = _recover_x(y, sign)
    if x is None:
        return None
    return (x, y, 1, (x * y) % _P)


def _secret_expand(seed: bytes) -> tuple[int, bytes]:
    if len(seed) != 32:
        raise ValueError("Ed25519 private seed must be exactly 32 bytes.")
    h = _sha512(seed)
    a = int.from_bytes(h[:32], "little")
    a &= (1 << 254) - 8
    a |= 1 << 254
    return a, h[32:]


# ── Public Ed25519 API ────────────────────────────────────────────────────────

def generate_keypair() -> tuple[bytes, bytes]:
    """Return (private_seed_32b, public_key_32b)."""
    seed = secrets.token_bytes(32)
    return seed, public_key_from_seed(seed)


def public_key_from_seed(private_seed: bytes) -> bytes:
    a, _ = _secret_expand(private_seed)
    return _point_compress(_point_mul(a, _BASE))


def sign_bytes(private_seed: bytes, message: bytes) -> bytes:
    """Return a 64-byte RFC 8032 Ed25519 signature over *message*."""
    a, prefix = _secret_expand(private_seed)
    pub = _point_compress(_point_mul(a, _BASE))
    r = int.from_bytes(_sha512(prefix + message), "little") % _L
    r_bytes = _point_compress(_point_mul(r, _BASE))
    k = int.from_bytes(_sha512(r_bytes + pub + message), "little") % _L
    s = (r + k * a) % _L
    return r_bytes + int.to_bytes(s, 32, "little")


def verify_signature(public_key: bytes, message: bytes, signature: bytes) -> bool:
    """Verify a 64-byte Ed25519 signature against a 32-byte public key."""
    if not isinstance(public_key, (bytes, bytearray)) or len(public_key) != 32:
        return False
    if not isinstance(signature, (bytes, bytearray)) or len(signature) != 64:
        return False
    pub_pt = _point_decompress(bytes(public_key))
    if pub_pt is None:
        return False
    r_bytes = bytes(signature[:32])
    r_pt = _point_decompress(r_bytes)
    if r_pt is None:
        return False
    s = int.from_bytes(signature[32:], "little")
    if s >= _L:
        return False
    k = int.from_bytes(_sha512(r_bytes + bytes(public_key) + message), "little") % _L
    lhs = _point_mul(s, _BASE)
    rhs = _point_add(r_pt, _point_mul(k, pub_pt))
    return _point_equal(lhs, rhs)


# ── Canonical Manifest Serialization & Signing ────────────────────────────────

def canonical_manifest_bytes(manifest: dict[str, Any]) -> bytes:
    """Deterministic UTF-8 JSON payload for manifest signing (excludes 'signature')."""
    payload = {k: v for k, v in manifest.items() if k != "signature"}
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def sign_manifest(manifest: dict[str, Any], private_seed: bytes, *, key_id: str) -> dict[str, Any]:
    """Return a copy of *manifest* signed with Ed25519 and tagged with *key_id*."""
    signed = dict(manifest)
    signed["key_id"] = str(key_id)
    signed["signature_algorithm"] = "ed25519"
    signed.pop("signature", None)
    sig = sign_bytes(private_seed, canonical_manifest_bytes(signed))
    signed["signature"] = sig.hex()
    return signed


# ── Trusted Keyring (Rotation, Retirement & Revocation) ──────────────────────

class SignatureVerificationError(Exception):
    """Raised when a manifest signature is missing, invalid, unknown, expired, or revoked."""


@dataclass(frozen=True)
class TrustedKey:
    key_id: str
    public_key_hex: str
    status: str = "active"  # active | retired | revoked
    expires_at: str = ""
    note: str = ""

    def public_key_bytes(self) -> bytes:
        raw = bytes.fromhex(self.public_key_hex.strip())
        if len(raw) != 32:
            raise SignatureVerificationError(f"Trusted key {self.key_id!r} is not 32 bytes.")
        return raw

    def is_usable(self, *, now: datetime | None = None) -> bool:
        if self.status != "active":
            return False
        if self.expires_at:
            ref = now or datetime.now(timezone.utc)
            try:
                exp = datetime.fromisoformat(self.expires_at.replace("Z", "+00:00"))
                if exp.tzinfo is None:
                    exp = exp.replace(tzinfo=timezone.utc)
                if ref >= exp:
                    return False
            except ValueError:
                return False
        return True


class TrustedKeyring:
    """In-memory collection of trusted public keys supporting rotation and revocation."""

    def __init__(self, keys: dict[str, TrustedKey] | None = None) -> None:
        self._keys: dict[str, TrustedKey] = dict(keys or {})

    def add_key(
        self,
        key_id: str,
        public_key_hex: str,
        *,
        status: str = "active",
        expires_at: str = "",
        note: str = "",
    ) -> None:
        if status not in ("active", "retired", "revoked"):
            raise ValueError(f"Invalid key status: {status!r}")
        raw = bytes.fromhex(public_key_hex.strip())
        if len(raw) != 32:
            raise ValueError("Ed25519 public key must be 32 bytes (64 hex chars).")
        self._keys[key_id] = TrustedKey(
            key_id=key_id,
            public_key_hex=raw.hex(),
            status=status,
            expires_at=expires_at,
            note=note,
        )

    def revoke_key(self, key_id: str) -> None:
        if key_id in self._keys:
            k = self._keys[key_id]
            self._keys[key_id] = TrustedKey(k.key_id, k.public_key_hex, "revoked", k.expires_at, k.note)

    def get(self, key_id: str) -> TrustedKey | None:
        return self._keys.get(key_id)

    def list_public_keys(self) -> list[dict[str, str]]:
        return [
            {
                "key_id": k.key_id,
                "status": k.status,
                "expires_at": k.expires_at,
                "fingerprint": hashlib.sha256(bytes.fromhex(k.public_key_hex)).hexdigest()[:16],
                "note": k.note,
            }
            for k in sorted(self._keys.values(), key=lambda x: x.key_id)
        ]

    @classmethod
    def from_json_data(cls, data: dict[str, Any]) -> "TrustedKeyring":
        kr = cls()
        raw_keys = data.get("keys") if isinstance(data, dict) else None
        if not isinstance(raw_keys, dict):
            return kr
        for key_id, entry in raw_keys.items():
            if not isinstance(entry, dict) or not entry.get("public_key_hex"):
                continue
            kr.add_key(
                str(key_id),
                str(entry["public_key_hex"]),
                status=str(entry.get("status", "active")),
                expires_at=str(entry.get("expires_at", "")),
                note=str(entry.get("note", "")),
            )
        return kr


def load_default_keyring() -> TrustedKeyring:
    """
    Load trusted public keys from PYSERVER_RELEASE_TRUSTED_KEYS (JSON string or path)
    or instance/trusted_release_keys.json. Never embeds private keys.
    """
    from core import config

    raw = (os.environ.get("PYSERVER_RELEASE_TRUSTED_KEYS") or "").strip()
    if raw:
        try:
            if raw.startswith("{"):
                return TrustedKeyring.from_json_data(json.loads(raw))
            p = Path(raw)
            if p.is_file():
                return TrustedKeyring.from_json_data(json.loads(p.read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError):
            return TrustedKeyring()

    key_file = config.BASE_DIR / "instance" / "trusted_release_keys.json"
    if key_file.is_file():
        try:
            return TrustedKeyring.from_json_data(json.loads(key_file.read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError):
            return TrustedKeyring()
    return TrustedKeyring()


def verify_manifest_signature(
    manifest: dict[str, Any],
    keyring: TrustedKeyring | None = None,
    *,
    now: datetime | None = None,
) -> TrustedKey:
    """Verify Ed25519 authenticity of *manifest* against *keyring*."""
    kr = keyring if keyring is not None else load_default_keyring()
    algo = str(manifest.get("signature_algorithm", "")).lower()
    if algo != "ed25519":
        raise SignatureVerificationError(f"Unsupported or missing signature algorithm: {algo!r}")
    key_id = str(manifest.get("key_id") or "").strip()
    if not key_id:
        raise SignatureVerificationError("Release manifest is missing key_id.")
    key = kr.get(key_id)
    if key is None:
        raise SignatureVerificationError(f"Unknown release signing key_id: {key_id!r}")
    if not key.is_usable(now=now):
        raise SignatureVerificationError(f"Release signing key {key_id!r} is {key.status} or expired.")
    sig_hex = str(manifest.get("signature") or "").strip().lower()
    if len(sig_hex) != 128:
        raise SignatureVerificationError("Release manifest signature must be 64 bytes (128 hex chars).")
    try:
        sig_bytes = bytes.fromhex(sig_hex)
    except ValueError as exc:
        raise SignatureVerificationError("Release manifest signature is not valid hex.") from exc
    payload = canonical_manifest_bytes(manifest)
    if not verify_signature(key.public_key_bytes(), payload, sig_bytes):
        raise SignatureVerificationError("Release manifest signature verification failed.")
    return key


def verify_sha256_constant_time(data: bytes, expected_hex: str) -> bool:
    expected = (expected_hex or "").strip().lower()
    if len(expected) != 64:
        return False
    actual = hashlib.sha256(data).hexdigest()
    return hmac.compare_digest(actual, expected)
