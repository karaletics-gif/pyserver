# Backup, Failure Scenarios & Rollback Strategy

**Related:** [three-layer-architecture.md](three-layer-architecture.md) · [safe-update-process.md](safe-update-process.md) · [database-ownership.md](database-ownership.md)  
**Implementation:** [blocks/updater.py](../../blocks/updater.py) · [tests/smoke_part13_release_updater.py](../../tests/smoke_part13_release_updater.py)

## Backup Artifact Structure

Every Core update writes a timestamped snapshot inside `backups/` (Layer 3 — never overwritten by updates):

```text
backups/core-<from>-to-<to>-<UTC>-<rand>/
  backup.json               # Versions, channel, key_id, sha256, replaced_files, created_files, db_backup_path
  files/<core_rel_path>     # Exact pre-update copy of every replaced Layer 1 Core file
  database-backup.sqlite3   # Consistent online SQLite snapshot (when running on a file-backed SQLite DB)
```

For MySQL/MariaDB deployments, pass `db_backup_fn` and `db_restore_fn` wrapping `mysqldump` / `mysql` (or run managed volume/RDS snapshots) prior to applying schema-changing releases.

Previous working backups are **retained** after a successful update until an operator explicitly prunes them according to their retention policy.

## Failure Scenarios & Recovery Matrix

| Failure Scenario | Handled By | Live App Impact | Recovery Behavior |
| --- | --- | --- | --- |
| Download interruption / HTTP error | `download_release_package()` | None | Rejects before staging; live files untouched |
| Invalid / missing / revoked / expired signature | `verify_manifest_signature()` | None | Logged (`rejected`) in `py_update_history` & `py_audit_log` |
| SHA-256 checksum mismatch | `verify_package_checksum()` | None | Constant-time mismatch rejected pre-extraction |
| Corrupt ZIP / oversized / symlink / zip-slip | `_extract_safe_zip()` | None | Rejected during Pass 1 before writing any bytes |
| Package contains Layer 2/3 or forbidden paths | `classify_path()` check | None | Entire Core package rejected pre-backup |
| Insufficient disk space | `_check_disk_space()` | None | Aborts before extraction |
| Unsupported Python / DB / `min_pyserver_version` | `check_runtime_compatibility()` | None | Rejected with clear compatibility error |
| Incompatible installed plugin (`REQUIRES_PYSERVER`) | `check_extension_compatibility()` | None | Rejected before touching Core |
| Concurrent update attempt | `update_lock()` (`O_CREAT \| O_EXCL`) | Existing run continues | Second caller raises `UpdateLockError`; lockfile preserved |
| File permission / swap error | `_atomic_copy_replace()` + `except` | Maintenance mode toggled | `_restore_core_snapshot()` restores replaced files & deletes created files |
| Database migration failure | `except` rollback block | Maintenance mode toggled | Restores Core files + invokes SQLite online restore / `db_restore_fn` |
| Python syntax / startup check failure | `_verify_python_syntax()` / `startup_verify_fn` | Maintenance mode toggled | Restores Core files + DB snapshot; records `rolled_back` |
| Post-update health check failure | `health_check_fn()` | Maintenance mode toggled | Restores Core files + DB snapshot; records `rolled_back` |
| Rollback itself fails | Nested `except` | **Maintenance mode stays ON** | Records `failed` in `py_update_history` & critical audit alert for manual restore |

## Manual Rollback

Operators can restore any retained snapshot explicitly:

```python
from blocks.updater import list_backups, rollback_core_update

backups = list_backups()
rollback_core_update(
    install_root=".",
    backup_dir=backups[0]["backup_dir"],
    restore_db=False,  # set True only when rolling back incompatible schema changes
)
```

Manual rollback acquires `update_lock()`, enables maintenance mode, restores replaced Core files, removes files created by the newer release, optionally restores the DB snapshot, runs `health_check_fn`, disables maintenance mode, and writes a `rolled_back` entry to `py_update_history` and `py_audit_log`.

## Testing Evidence Requirement

Per §13.7 and §13.11, automatic rollback is only considered valid because failure scenarios are actively tested in `tests/smoke_part13_release_updater.py`:
- Rejected signature / checksum / path-traversal / Layer-2-or-3-in-Core-ZIP
- Concurrent lock rejection (confirming existing lockfile survives)
- Post-verify / health-check failure rollback (replaced files restored, newly added files removed)
- SQLite migration failure rollback (database table/rows restored from online backup + Core files restored)
- Manual rollback via `rollback_core_update()`
- Extension update rollback without impacting Core, sibling extensions, or custom tables
