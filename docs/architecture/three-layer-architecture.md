# Three-Layer Architecture & Directory Ownership Policy

**Related:** [release-distribution.md](release-distribution.md) · [safe-update-process.md](safe-update-process.md) · [database-ownership.md](database-ownership.md) · [backup-and-rollback.md](backup-and-rollback.md)  
**Canonical Implementation:** [core/release.py](../../core/release.py)

PyServer enforces strict separation between three independently owned and updated layers. Core updates **never** use `git pull`, `git checkout`, or blind ZIP extraction over a live installation, and **never** modify Layer 2 or Layer 3 resources.

## Layer Overview

```text
+-----------------------------------------------------------------------+
| Layer 3: Customization & User Data (NEVER touched by updaters)        |
|   custom/  uploads/  instance/  backups/  logs/  .env  *.db *.sqlite* |
+-----------------------------------------------------------------------+
| Layer 2: Extension Layer (Independent per-extension updaters)         |
|   plugins/  mu-plugins/  themes/ (parent + child)  dropins/           |
+-----------------------------------------------------------------------+
| Layer 1: PyServer Core (Signed, versioned GitHub Releases ONLY)       |
|   blocks/ cms/ cookie/ core/ database/ modules/ static/ templates/    |
|   scripts/ deploy/ app.py pywp.py requirements.txt Dockerfile ...     |
+-----------------------------------------------------------------------+
```

## Exact Filesystem Ownership Matrix

| Path | Layer | Core Updater | Extension Updater | Operator / App |
| --- | --- | --- | --- | --- |
| `blocks/`, `cms/`, `cookie/`, `core/`, `database/`, `modules/`, `static/`, `templates/`, `scripts/`, `deploy/` | **Core (Layer 1)** | Add / Replace | Forbidden | Read-only in prod |
| `app.py`, `pywp.py`, `requirements.txt`, `Dockerfile`, `docker-compose.yml`, `gunicorn.conf.py`, `.env.example`, `.htaccess`, `README.md`, `PROGRESS.md`, `NeededToImplement.md`, `PROJECT_AUDIT.md` | **Core (Layer 1)** | Add / Replace | Forbidden | Read-only in prod |
| `plugins/<slug>/` | **Extension (Layer 2)** | **Forbidden** | Scoped to `<slug>` only | Install / Remove |
| `mu-plugins/` | **Extension (Layer 2)** | **Forbidden** | Manual / separate channel | Operator managed |
| `themes/<slug>/` (active, inactive, parent, child) | **Extension (Layer 2)** | **Forbidden** | Scoped to `<slug>` only | Install / Customize |
| `dropins/` (`object-cache.py`, `advanced-cache.py`, etc.) | **Extension (Layer 2)** | **Forbidden** | Separate drop-in channel | Operator managed |
| `custom/` (custom modules, hooks, routes, models, templates) | **User Data (Layer 3)** | **Forbidden** | **Forbidden** | Owner managed |
| `uploads/` | **User Data (Layer 3)** | **Forbidden** | **Forbidden** | Runtime media |
| `instance/` (`.env` secrets, `pyserver.json`, `trusted_release_keys.json`, `.pyupdate.lock`) | **User Data (Layer 3)** | **Forbidden** | **Forbidden** | Runtime config |
| `backups/` | **User Data (Layer 3)** | Creates new snapshots only (never overwrites) | Creates extension snapshots only | Retention managed |
| `logs/` | **User Data (Layer 3)** | **Forbidden** | **Forbidden** | Runtime logs |
| `.env`, `*.db`, `*.db-wal`, `*.db-shm`, `*.sqlite`, `*.sqlite3`, `*.log`, `*.bak` | **User Data (Layer 3)** | **Forbidden** | **Forbidden** | Operator / Runtime |
| `.git/`, `.github/`, `.venv/`, `venv/`, `__pycache__/`, `.pytest_cache/`, `*.pyc` | **Forbidden** | **Rejected** | **Rejected** | Dev / CI only |

## Runtime Enforcement

`core/release.py::classify_path(rel_path)` normalizes every archive member (rejecting absolute paths, backslashes, Windows drive letters, null bytes, and `..` traversal) and classifies it into `"core"`, `"extension"`, `"user_data"`, or `"forbidden"`.

- `blocks/updater.py::stage_and_apply_core_update()` rejects the **entire** Core package before writing any bytes if even a single member does not classify as `"core"`.
- `blocks/updater.py::apply_extension_update()` scopes extraction strictly inside `plugins/<slug>/` or `themes/<slug>/`, validates slug syntax (`^[a-z0-9][a-z0-9_-]{0,63}$`), and refuses to touch Core, other extensions, or Layer 3.
- `scripts/build_release.py::collect_core_files()` only packages files classified as `"core"`, so official GitHub Release ZIPs cannot accidentally include `.env`, `uploads/`, `plugins/`, `themes/`, `custom/`, or `.git/`.
