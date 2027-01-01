# Safe Staged Update Process

**Related:** [three-layer-architecture.md](three-layer-architecture.md) · [release-distribution.md](release-distribution.md) · [database-ownership.md](database-ownership.md) · [backup-and-rollback.md](backup-and-rollback.md)  
**Implementation:** [blocks/updater.py](../../blocks/updater.py) · [modules/admin/tools.py](../../modules/admin/tools.py) · [templates/admin/tools_pages.html](../../templates/admin/tools_pages.html)

## End-to-End Core Update Workflow

`blocks/updater.py::stage_and_apply_core_update()` executes every step in strict order so an invalid or failing release cannot corrupt a running site:

1. **Acquire Exclusive Update Lock** (`update_lock()`): creates `instance/.pyupdate.lock` with `O_CREAT | O_EXCL` (`0o600`). Concurrent admin requests or workers fail cleanly with `UpdateLockError` without touching the existing lockfile.
2. **Disk Space Check**: verifies `shutil.disk_usage()` has at least `max(50 MiB, 3 * package_size)` free.
3. **Manifest Schema & Identity Validation**: verifies all 16 required manifest fields, `product == "pyserver"`, semver syntax, allowed channel, 64-hex `sha256`, and HTTPS allowlisted `download_url`.
4. **Cryptographic Authenticity Check**: verifies Ed25519 signature over canonical manifest JSON against an active, non-expired key in `TrustedKeyring`.
5. **Package Integrity Check**: constant-time `hmac.compare_digest` verification of package SHA-256 against the signed manifest.
6. **Runtime & Extension Compatibility Checks**: validates Python runtime (`python_requires`), DB engine (`db_requires`), installed PyServer version (`>= min_pyserver_version`), and checks installed plugins' `REQUIRES_PYSERVER`.
7. **Isolated Staging Extraction**: creates a `0o700` temp directory under `backups/` (`_make_secure_tempdir`), unwraps an optional single non-core release wrapper directory (e.g. `pyserver-1.1.0/`), and validates **every** archive member before writing a byte:
   - Blocks absolute paths, backslashes, drive letters, `..` traversal, symlinks, and non-regular file types.
   - Enforces file count (`<= 5000`) and unpacked size (`<= 100 MiB`) caps.
   - Calls `core/release.py::classify_path()` and rejects the entire archive if any member is not `"core"`.
8. **Pre-Update Backup**: snapshots every existing Core file to be replaced under `backups/core-<from>-to-<to>-<UTC>-*/files/`, lists newly added Core files in `backup.json`, and takes a database snapshot (SQLite online `backup()` or pluggable `db_backup_fn`).
9. **Enable Maintenance Mode**: sets `maintenance_mode = "1"` (or calls pluggable `maintenance_fn(True)`).
10. **Atomic Per-File Replacement**: writes each staged Core file via sibling temp file + `os.replace()` (`_atomic_copy_replace`), tracking `replaced_files` and `created_files`. Previous backup remains intact.
11. **Core Database Migrations**: runs `migration_fn()` (core-owned schema only; see [database-ownership.md](database-ownership.md)).
12. **Startup / Syntax Verification**: compiles updated `.py` files with `py_compile.compile(..., doraise=True)` (or runs pluggable `startup_verify_fn`).
13. **Critical Health Checks**: invokes `health_check_fn(target)` to verify core endpoints/invariants.
14. **Record Outcome & Audit**: persists row in `py_update_history` (`success`, `rolled_back`, `failed`, or `rejected`) and emits redacted event via `blocks/audit.py::log_event()`.
15. **Disable Maintenance Mode & Cleanup**: removes staging directory and releases the lockfile. (If **rollback itself** fails, maintenance mode stays active and a critical error is raised for operator intervention.)

## Cross-Platform Atomicity Note

On POSIX and Windows, replacing an entire multi-directory installation tree via a single `os.replace()` is unsafe when Layer 2/3 directories live alongside Layer 1 inside the same root. PyServer therefore performs **per-file sibling-temp `os.replace()`** backed by a full pre-update snapshot in `backup.json`, restoring replaced files and removing newly created files deterministically on any failure.

## Security Controls

- **Admin-Only + CSRF**: `/py-admin/update-core.py` enforces `@require_capability("manage_options")` and global `_csrf` middleware.
- **No Secrets in Logs**: `_redact()` scrubs `secret_key`, `password`, `token`, `authorization`, `private_key`, and `api_key` values before writing to `py_audit_log` or `py_update_history`.
- **SSRF & TLS Guard**: remote checks/downloads go through `blocks/http_client.py::remote_get()` plus `TRUSTED_RELEASE_HOSTS`.
- **Secure Temp Dirs**: staging and backup directories apply `0o700` permissions on POSIX.

## Independent Extension Updates

`apply_extension_update()` applies updates strictly to `plugins/<slug>/` or `themes/<slug>/` using separate channels (`official_plugin`, `third_party_plugin`, `official_theme`, `third_party_theme`), its own signature/checksum/compatibility checks, backup snapshot, syntax + post-verify hook, automatic rollback, and independent `py_update_history` record.
