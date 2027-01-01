# Release Distribution & Cryptographic Signing

**Related:** [three-layer-architecture.md](three-layer-architecture.md) · [safe-update-process.md](safe-update-process.md) · [backup-and-rollback.md](backup-and-rollback.md)  
**Implementation:** [blocks/release_signing.py](../../blocks/release_signing.py) · [scripts/build_release.py](../../scripts/build_release.py) · [.github/workflows/release.yml](../../.github/workflows/release.yml)

## Why Git Pull Is Forbidden in Production

Production deployments must **never** update via `git pull`, `git checkout`, direct repository sync, blind ZIP extraction over live installs, or unverified third-party URLs. Git tracks development history, not signed release artifacts, and overwriting a working tree risks clobbering `uploads/`, `.env`, `plugins/`, `themes/`, and `custom/` code.

The official initial distribution channel is **GitHub Releases** (`https://api.github.com/repos/karaletics-gif/pyserver/releases/latest`).

## Release Pipeline

```text
Developer -> Git Push -> GitHub Actions CI (unit + integration + MySQL 8)
                              |
                (only explicit versioned Git tag vX.Y.Z
                 or approved manual workflow_dispatch)
                              v
                 scripts/build_release.py
                              |
                              +--> pyserver-<ver>-core.zip (Layer 1 ONLY)
                              +--> pyserver-<ver>-core.zip.sha256
                              +--> release-manifest.json (Ed25519 signed)
                              +--> GitHub Release notes & security advisory
                              v
                 PyServer Update Service (rate-limited, HTTPS, SSRF-guarded)
                              |
                              v
                 Administrator notification (/py-admin/update-core.py)
```

A regular push to `main` runs CI (`.github/workflows/ci.yml`) and **never** publishes a release. Only versioned tags (`v[0-9]+.[0-9]+.[0-9]+*`) or manual dispatch trigger `.github/workflows/release.yml`, gated by the protected `release` GitHub Environment.

## Signed Release Manifest Schema

Every official `release-manifest.json` includes all required fields validated by `blocks/updater.py::validate_core_manifest()`:

| Field | Purpose |
| --- | --- |
| `product` | Must equal `"pyserver"` |
| `version` | Semver identifier (e.g. `"1.1.0"`) |
| `channel` | `"stable"`, `"beta"`, `"rc"`, or `"security"` |
| `download_url` | Verified HTTPS URL on an allowlisted GitHub host |
| `sha256` | Lowercase 64-hex SHA-256 checksum of the ZIP package |
| `signature_algorithm` | `"ed25519"` |
| `key_id` | Trusted key identifier for rotation and revocation |
| `signature` | 128-hex RFC 8032 Ed25519 signature over canonical manifest JSON (excluding `signature`) |
| `python_requires` | Supported Python version range (e.g. `">=3.11,<3.16"`) |
| `db_requires` | Supported DB engines and minimum versions (`sqlite`, `mysql`, `mariadb`) |
| `min_pyserver_version` | Minimum installed version permitted to upgrade directly |
| `migrations` | List of core migration IDs included in the release |
| `breaking_changes` | List of breaking changes (empty if none) |
| `security_update` | Boolean flag marking security releases |
| `release_notes` | Summary text shown to administrators |
| `published_at` | ISO-8601 UTC publication timestamp |

## Asymmetric Signing & Key Rotation

PyServer uses **pure-Python RFC 8032 Ed25519** (`blocks/release_signing.py`) with zero external cryptographic dependencies:

- **Private seed (32 bytes):** Generated offline via `python scripts/build_release.py --generate-keypair` and stored **exclusively** in protected GitHub Actions Secret `PYSERVER_RELEASE_SIGNING_KEY` (with `PYSERVER_RELEASE_KEY_ID`). Never committed to Git or shipped in PyServer.
- **Public keyring:** Loaded from `PYSERVER_RELEASE_TRUSTED_KEYS` (inline JSON or file path) or `instance/trusted_release_keys.json`. Example format:

```json
{
  "keys": {
    "release-2027-01": {
      "public_key_hex": "<64-hex-ed25519-public-key>",
      "status": "active",
      "expires_at": "2029-01-01T00:00:00Z",
      "note": "Primary PyServer release signing key"
    }
  }
}
```

- **Key rotation & revocation:** Publish the new public key (`status: "active"`) alongside the old key before switching `PYSERVER_RELEASE_KEY_ID` in CI. Mark old keys `"retired"` after transition, or `"revoked"` immediately if compromised. `verify_manifest_signature()` rejects unknown, retired, revoked, and expired keys.

## Trusted Hosts & Rate Limiting

`validate_release_url()` allows HTTPS only on `TRUSTED_RELEASE_HOSTS` (`api.github.com`, `github.com`, `objects.githubusercontent.com`, `release-assets.githubusercontent.com`, `codeload.github.com`) and runs `blocks/http_client.py::validate_outbound_url()` to block private, loopback, link-local, and metadata IPs. `check_for_core_updates()` caches responses via transients (default 300 s minimum interval) to rate-limit outbound checks.

## Independent Extension Channels

`EXTENSION_CHANNELS` defines separate update channels (`official_plugin`, `third_party_plugin`, `official_theme`, `third_party_theme`). Each extension package carries its own `slug`, `ext_type`, `version`, `requires_pyserver`, `sha256`, `key_id`, and Ed25519 `signature`. Core updates never implicitly update extensions.
