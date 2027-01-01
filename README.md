# PyServer CMS

PyServer is a learning-oriented content management system implemented in Python without Django or Flask. It includes a small HTTP server and router, MySQL/MariaDB persistence, authentication and permissions, a template engine, themed public pages, post revisions, an admin panel, and a JSON API.

> **User documentation:** [Open the PyServer CMS User Manual](docs/USER_MANUAL.md) (the older [.docx manual](docs/PyServer_User_Manual_2026-10-08.docx) is kept for reference)

## What It Does

- Public homepage, post listing, post detail, search, and CMS page routes.
- Registration, login, password changes, server-side sessions, and role-based permissions.
- Draft and published posts, slugs, excerpts, metadata, and revision restore.
- Admin tools for site settings, theme selection, user roles, and account activation.
- Default and Minimal themes; theme templates are under `themes/`.
- JSON endpoints for health, settings, posts, and search.
- Browser-based first-run setup for database connection and administrator creation.
- WordPress-style content, user, metadata, taxonomy, comment, option, and link tables, all using the `py_` prefix.
- Additive migrations from the app's old tables and existing `wp_` tables, with source data retained.
- Apache `.htaccess` reverse proxy rules for a domain pointing at the local server.

## Requirements

- Python 3.10 or newer.
- MySQL or MariaDB server with an account allowed to create a database and use it.
- Python connector dependency installed from `requirements.txt`.

## Quick Start

### 1. Create and activate a virtual environment

Use one virtual environment per project so dependencies stay isolated. Create it once, inside the repository root:

```bash
python -m venv .venv
```

Activate it in every new terminal:

| Shell | Command |
| --- | --- |
| PowerShell | `.venv\Scripts\Activate.ps1` |
| CMD | `.venv\Scripts\activate.bat` |
| Git Bash | `source .venv/Scripts/activate` |
| Linux / macOS | `source .venv/bin/activate` |

The prompt shows `(.venv)` when active. If PowerShell blocks activation, run `Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned` once.

When you are finished, leave the environment with:

```bash
deactivate
```

Best practices: never commit `.venv` (recreate it from `requirements.txt`), install with `python -m pip` so packages go to the active environment, and delete and recreate `.venv` if it becomes inconsistent.

### 2. Install dependencies and configure

```bash
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
cp .env.example .env     # PowerShell: Copy-Item .env.example .env
```

Edit `.env` to set `HOST`, `PORT`, `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, and `DB_PASSWORD`. `.env` is ignored by Git; keep it private. Real environment variables override `.env`.

### 3. Start the application

```bash
python app.py
```

Open <http://localhost:8080> directly for local setup, or open your domain when Apache is proxying to the app. The first-run installer asks for the MySQL/MariaDB host, port, database name, database username, and password; the form is prefilled from `.env`, and a blank password uses `DB_PASSWORD`. The installer creates the database and every required table, then verifies that none is missing. The supplied database account must be permitted to create and use the selected database.

After the database is created and migrations complete, the installer asks for the first administrator's name, email, and password. The installer stores a PBKDF2 password hash compatible with the login service. When installation finishes, sign in at `/py-admin` (for example, `https://your-domain.example/py-admin`). The existing `/admin` URL redirects to `/py-admin`.

Strong passwords are required by default: at least 12 characters and at least three of lowercase, uppercase, numbers, and symbols. Registration, first-admin setup, and password-change forms include an unchecked confirmation checkbox that allows a password of at least 8 characters when the user explicitly accepts the risk. Imported WordPress portable phpass passwords are accepted on first login and transparently upgraded to PBKDF2.

The setup stores database connection details in `instance/pyserver.json`. This file is ignored by Git, has restrictive permissions where supported, and is denied by the supplied Apache rules. Keep it private and back it up securely.

## Apache Domain Setup

The included `.htaccess` forwards requests to `127.0.0.1:8080`. Point the Apache document root at the repository root, enable `.htaccess` overrides, and enable `mod_rewrite`, `mod_proxy`, and `mod_proxy_http`. The app binds to loopback by default so the Python server is not directly exposed. Configure TLS in Apache before using a public domain.

Start the app from the repository root:

```bash
python app.py
```

For local SQLite-only development and the test suite, set `DB_PATH` explicitly (for example, `DB_PATH=:memory:`); production first-run setup uses MySQL/MariaDB.

## Main Browser Routes

| Route | Purpose | Access |
| --- | --- | --- |
| `/` | Homepage | Public |
| `/posts` | Published post list and pagination | Public |
| `/posts/<slug>` | View a post | Public when published; signed-in users can view drafts |
| `/pages/<slug>` | View a published CMS page | Public |
| `/search?q=<term>` | Search published post titles and bodies | Public |
| `/register` | Create a member account | Public |
| `/login` | Sign in | Public |
| `/py-login` | Admin/editor sign in; unauthenticated visits to protected admin routes redirect here with `?next=` | Public |
| `/logout` | Sign out | POST form action |
| `/dashboard` | Account dashboard and recent posts | Signed-in |
| `/posts/new` | Create a post | Editor or Admin |
| `/posts/<slug>/edit` | Edit a post and review/restore revisions | Editor or Admin |
| `/py-admin` | Admin dashboard (same as `/py-admin/index.py`) | Admin |
| `/py-admin/edit.py` | Posts list; `?post_type=page` for pages; `post_status`, `s`, `paged` filters | Admin |
| `/py-admin/post-new.py?post_type=page`, `/py-admin/post.py?post=<id>` | Add or edit a page | Admin |
| `/py-admin/upload.py`, `/py-admin/media-new.py` | Media library and upload (files stored in `UPLOAD_DIR`) | Admin |
| `/py-admin/edit-comments.py` | Comments | Admin |
| `/py-admin/themes.py` | Appearance: switch themes | Admin |
| `/py-admin/users.py` | Users and roles | Admin |
| `/py-admin/tools.py`, `/py-admin/options-general.py` | Tools and general settings | Admin |
| `/py-admin/users/<id>/edit` | Edit a user's profile and admin personal options | Admin |
| `/admin` | Compatibility redirect to `/py-admin` | Any visitor |
| `/account/password` | Change the signed-in account password | Signed-in |

## Roles

PyServer implements 6 WordPress-aligned roles with 40+ granular capabilities and object-level ownership (`meta_cap`):

| Role | Capabilities |
| --- | --- |
| `admin` | Full site administration (`manage_options`, `manage_users`, `manage_roles`, `manage_settings`, plugins, themes, content) |
| `editor` | Manage/edit/publish/delete all posts & pages, moderate comments, manage categories, upload media |
| `author` | Create/edit/publish/delete own posts and upload media |
| `contributor` | Create/edit own drafts and submit for review (`pending`); cannot publish or upload media |
| `subscriber` / `member` | Sign in, manage own profile, and read public/member content |

New registrations receive the configured `default_role` (`subscriber`/`member` by default). Privileged roles cannot be self-assigned.

## Database Tables

Application tables use the `py_` prefix. The main tables correspond to the supplied WordPress-style schema:

| Table | Purpose |
| --- | --- |
| `py_users`, `py_usermeta` | User accounts and extensible user metadata |
| `py_posts`, `py_postmeta`, `py_post_revisions` | Posts, pages, content metadata, and revision history |
| `py_terms`, `py_term_taxonomy`, `py_term_relationships`, `py_termmeta` | Categories/tags and object relationships |
| `py_comments`, `py_commentmeta` | Comments and comment metadata |
| `py_options` | Site options/settings, transients (`_transient_*`), cron queue, encrypted connectors (`_connectors`) |
| `py_links` | Link Manager records |
| `sessions` | Persistent server-side sessions (SHA-256 `token_hash` primary key) |

Additional tables are created on demand when those subsystems are invoked: `py_audit_log` (Security Audit Log), `py_posts_fts*` (SQLite FTS5 search index), and the 5 optional Multisite tables (`py_site`, `py_blogs`, `py_sitemeta`, `py_registration_log`, `py_signups`).

The migration renames this project's legacy `users`, `posts`, `post_revisions`, and `settings` tables to their `py_` names. Existing `wp_` tables are renamed to `py_` where a target table does not already exist, then compatibility columns are added and WordPress user/post/option fields are copied into the fields used by this CMS. WordPress capability metadata maps administrator/editor users to the corresponding PyServer roles.

## JSON API

All API responses use JSON. Public read endpoints include:

| Method and path | Description |
| --- | --- |
| `GET /api/health` | Application/database health |
| `GET /api/settings` | Public site settings |
| `GET /api/posts?page=1&per_page=10` | Paginated published posts |
| `GET /api/posts/<slug>` | A post; signed-in users can view drafts |
| `GET /api/search?q=<term>` | Search published posts; query must be at least two characters |

`POST /api/posts`, `PUT` or `PATCH /api/posts/<slug>`, and `DELETE /api/posts/<slug>` require a signed-in session (or Application Password HTTP Basic Auth / `X-Session-Token`). Cookie-authenticated unsafe requests must send a valid CSRF token in `_csrf` or `X-CSRF-Token`. All core APIs are also exposed under `/wp-json/wp/v2/*` with `/wp-json/` discovery.

Example public request:

```bash
curl "http://localhost:8080/api/posts?page=1&per_page=10"
```

## Tests

Run all 35 unit and smoke test suites (in-memory SQLite `:memory:`):

```bash
python scripts/run_all_tests.py
```

CI runs the same runner automatically on GitHub Actions (`.github/workflows/ci.yml`) for Python 3.11 and 3.12.

## CLI Tool (`pywp.py`)

PyServer includes a stdlib WP-CLI equivalent supporting `--json`:

```bash
python pywp.py core info --json
python pywp.py option set site_name "My PyServer Site"
python pywp.py post list --status=published
python pywp.py cache flush
python pywp.py cron list
python pywp.py search-replace old.example new.example --dry-run
python pywp.py export backup.xml
python pywp.py db backup backup.sql   # SQLite only; use mysqldump for MySQL
```

## WordPress-Parity Feature Highlights

- **Content, Taxonomies & Lifecycle**: posts/pages/CPTs, hierarchical pages, categories/tags/custom taxonomies, term meta, drafts/pending/private/future/trash, password-protected posts, sticky posts, autosaves, revision diffs, KSES sanitization, shortcodes, `wpautop`, and editorial Notes + emoji reactions.
- **Users, Auth & Security**: 6 WordPress-aligned roles & 40+ capabilities, PBKDF2 + optional `$wp$2y$` bcrypt verifier, persistent DB-backed hashed sessions, action-scoped HMAC nonces, login/reset/comment rate limiting, password reset & email verification, Application Passwords (Basic Auth), optional RFC 6238 TOTP 2FA + backup codes, Security Audit Log (`/py-admin/audit-log.py`), security headers + optional `CSP_POLICY`, and Recovery Mode for plugins.
- **Media, Discovery & Performance**: `YYYY/MM` uploads, magic-byte validation, pure-Python dimension sniffing + optional Pillow transforms, comments w/ threading & moderation queue, Rewrite API & permalinks, `_wp_old_slug` `301`, RSS/Atom/RDF feeds, `/wp-sitemap.xml`, `/robots.txt`, SEO/OpenGraph tags, Object Cache (+ `dropins/object-cache.py` hook), Transients (+ daily cron GC), HTTP `ETag`/`304`/gzip, and SQLite FTS5 / `LIKE` search across posts & pages.
- **Plugins, Themes, FSE & Modern WP 6.5–7.2 APIs**: `PluginLoader` (`mu-plugins/`, `dropins/`, ZIP installer, file editor), child themes, Customizer w/ draft/scheduled changesets, live inactive-theme preview, nested menus + Quick Add, 11 classic widgets, Block Grammar parser & pure-Python Block Registry (23 core blocks + synced patterns), `theme.json`, Global Styles w/ revisions, Site Editor (`/py-admin/site-editor.py`), Font Library (`@font-face`), streaming `HTMLTagProcessor`, Script Modules / Import Maps, Interactivity SSR directives, Block Bindings, SVG Icon API, Command Palette (`Ctrl+K`), `/random/`, Abilities API (`/wp-json/wp-abilities/v1/*` + MCP export), AI Client / encrypted Connectors (`Settings → Connectors`), optional Multisite foundation (`/py-admin/network/sites.py`), Link Manager (`/py-admin/link-manager.py`), and disabled-by-default `/xmlrpc.php`.
- **REST & Admin**: `/wp-json/` discovery index, `/wp-json/wp/v2/*` proxy aliases, `X-WP-Total`/`X-WP-TotalPages`, `?_fields=`, `/api/batch/v1`, configurable `CORS_ORIGINS`, all 7 classic Settings screens + Connectors, Site Health (`/wp-site-health/v1/tests`), WXR 1.2 XML export/import (XXE-guarded), GDPR personal data export/erase, i18n/RTL/`zoneinfo`, and WCAG 2.1 AA skip-links/ARIA.

## Project Layout

```text
app.py                         Application entry point, middleware stack, and route registration
pywp.py                        Stdlib WP-CLI equivalent
core/                          HTTP request, response, router, config, and threaded server + WSGI
database/                      ORM, installer, WordPress schema, meta API, and migrations
modules/auth/                  Passwords, DB sessions, roles, app passwords, and TOTP 2FA
modules/api/                   JSON API, /wp-json/wp/v2/*, batch, CORS, and optional XML-RPC
modules/admin/                 Admin screens, Settings API, Customizer, Widgets, Tools, Plugins, Site Editor, Connectors
cms/                           Content lifecycle, taxonomies, comments, media, rewrites, feeds, sitemaps, SEO, search, multisite
blocks/                        Cache, cron, mail, HTTP client, plugins, registry, FSE, HTML API, interactivity, icons, notes, abilities, AI client, i18n, audit
cookie/                        Template engine, hooks, KSES sanitizer, shortcodes, formatting, enqueue
scripts/run_all_tests.py       Cross-platform runner for all 50 test suites
templates/ & themes/           Admin/account templates and bundled Default & Minimal themes
```

## Key Optional Environment Variables

Beyond the core `HOST`, `PORT`, and `DB_*` variables in `.env.example`, PyServer recognizes: `SECRET_KEY` (auto-persisted if unset), `DEBUG`, `SECURE_COOKIES` (`auto`/`true`/`false`), `STRICT_ANON_CSRF`, `CORS_ORIGINS`, `CSP_POLICY`, `ENABLE_GZIP`, `DISALLOW_FILE_EDIT`, `DISALLOW_FILE_MODS`, `DISABLE_PY_CRON`, `CRON_SECRET`, `MAIL_BACKEND` (`smtp`/`log`/`memory`), `SMTP_*`, `MAIL_FROM`, `ENABLE_XMLRPC` (default `false`), and `MULTISITE` (default `false`).

## Current Limitations

The automated test suite runs against in-memory SQLite (`:memory:`), `MAIL_BACKEND=memory`, and pluggable transports. GitHub Actions CI also runs a live `mysql:8.0` service job (`scripts/verify_mysql.py`, green in run `53078589006`). Optional `Pillow 13.0.0`, `bcrypt 5.1.0` (`$wp$2y$`), and `redis 8.2.1` (`RedisCacheBackend` client contract) were verified in an isolated install; live `docker compose up --build`, live Redis TCP, live SMTP servers, live MySQL concurrency/disconnect-drop stress, and live external LLM providers remain unexecuted in CI. Theme files (`theme.py`) and templates execute **trusted Python with full `__builtins__`** (not sandboxed). For public production deployment, run behind TLS/reverse proxy (Apache/Nginx), set a strong `SECRET_KEY`, keep `DEBUG=false`, `DISALLOW_FILE_EDIT=true`, `DISALLOW_FILE_MODS=true`, and `ENABLE_XMLRPC=false`, and configure scheduled backups. See [PROGRESS.md](PROGRESS.md) and [NeededToImplement.md](NeededToImplement.md) for the authoritative status of all modules and remaining checks.
