# Database Ownership & Migration Safety

**Related:** [three-layer-architecture.md](three-layer-architecture.md) · [safe-update-process.md](safe-update-process.md) · [backup-and-rollback.md](backup-and-rollback.md)  
**Canonical Implementation:** [core/release.py](../../core/release.py) · [database/init_db.py](../../database/init_db.py)

## Table Ownership Classification

`core/release.py::classify_table(table_name)` separates every database table into four ownership classes:

| Class | Tables | Managed By | Dropped Automatically on Core/Ext Update? |
| --- | --- | --- | --- |
| **`core_schema`** | `py_options`, `sessions`, `py_audit_log`, `py_update_history`, `py_site`, `py_blogs`, `py_sitemeta`, `py_registration_log`, `py_signups` | Core versioned migrations (`py_options.db_version`) | **No** |
| **`core_content`** | `py_users`, `py_usermeta`, `py_posts`, `py_postmeta`, `py_post_revisions`, `py_terms`, `py_term_taxonomy`, `py_term_relationships`, `py_termmeta`, `py_comments`, `py_commentmeta`, `py_links`, `py_posts_fts*` | Core CMS & content APIs | **No** |
| **`extension`** | Tables registered via `register_table_owner(..., layer="extension")` or prefixed `py_plugin_*` / `py_theme_*` | Owning plugin or theme | **Never** |
| **`custom`** | Tables registered via `register_table_owner(..., layer="custom")` or any other user-created table | Site owner / custom modules | **Never** |

`core/release.py::core_may_drop_table()` unconditionally returns `False`. Core updates must never drop user content, plugin-owned tables, or custom tables — and disabling/updating an extension must never automatically drop its data tables.

## Core Migration Rules

Core schema changes live in `database/init_db.py` via `register_migration(version, description, fn)` and advance `py_options.db_version` (`CURRENT_DB_VERSION = 2` today):

1. Migrations are **idempotent** and run sequentially in ascending version order only when `version > get_db_version()`.
2. Core migrations touch **only** `core_schema` and `core_content` tables.
3. Plugins manage their own schema via their own activation/upgrade hooks and declare table ownership with `register_table_owner("py_plugin_<slug>_items", "<slug>", layer="extension")`.
4. Before applying a release whose manifest lists non-empty `migrations`:
   - **SQLite file DB:** `blocks/updater.py` automatically creates a consistent online snapshot via `sqlite3.Connection.backup()`.
   - **MySQL / MariaDB:** Provide an external `db_backup_fn` (e.g. `mysqldump --single-transaction`) before executing destructive DDL; otherwise `backup.json` records `db_backup_status: "no_builtin_file_backup"` so operators know external snapshots are required.
5. **DDL Rollback Caveat:** MySQL and MariaDB implicitly commit around most DDL statements (`ALTER TABLE`, `CREATE INDEX`, `DROP COLUMN`). Never assume a SQL `ROLLBACK` reverses DDL — rely on tested forward-only migrations plus verified pre-update backups.

## Compatibility Testing

- Every PR and release tag runs `scripts/run_all_tests.py` against SQLite (`:memory:` + FTS5) and `scripts/verify_mysql.py` against live `mysql:8.0` in GitHub Actions (`.github/workflows/ci.yml` and `.github/workflows/release.yml`).
