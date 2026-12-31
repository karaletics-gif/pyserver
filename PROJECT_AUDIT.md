# PyServer CMS — Complete Functionality Inventory & Alignment Audit

> [!IMPORTANT]
> **Post-Phase 5.2 Reconciliation Status (2026-12-31, commit `707c896`):**  
> This document preserves the **original baseline audit** below for historical reference. Almost all critical and high findings have since been resolved — see [PROGRESS.md](PROGRESS.md) and [NeededToImplement.md](NeededToImplement.md) for current authoritative status.
>
> **Summary of Original Findings vs. Current Code:**
> - **Critical:** `C1` Resolved (Phase 0) · `C2` Resolved (Phase 0) · `C3` Resolved (Phase 0) · `C4` Resolved (Phase 0) · `C5` Intentional Design (trusted-code Python `theme.py`/templates; documented, mitigated via `DISALLOW_FILE_EDIT` / `DISALLOW_FILE_MODS` & safe zip guards).
> - **High:** `H1` Resolved (Phase 0) · `H2` Resolved (Phases 0 & 1.1; standalone `templates/admin_user.html` still retained at `app.py:1334`) · `H3` Resolved (Phase 0) · `H4` Resolved (Phase 0) · `H5` Resolved (Phases 0 & 3.2; `X-WP-Total` emitted on `/wp-json/wp/v2/*` proxy) · `H6` Resolved (Phases 0 & 1.3; revision cap still pending) · `H7` Resolved (Phase 0) · `H8` Resolved (Phase 1.1) · `H9` Resolved (Phase 0) · `H10` Resolved (Phases 0 & 2.3; separate `single.html`/`page.html`/`archive.html`/`404.html` files still not split) · `H11` Resolved (Phase 0; note non-`theme.*`/`template.*` hooks still leak — see `NeededToImplement.md` §3) · `H12` Resolved (Phase 0).
> - **Medium:** `M1` Resolved (Phase 0) · `M2` Resolved (Phase 0) · `M3` Resolved (Phase 1.6) · `M4` Resolved (Phase 0) · `M5` Resolved (Phase 2.5) · `M6` Mostly Resolved (`datetime.utcnow()`, `_migrate_posts()`, `unique_slug(191)`, `in=[]`, `first()`, `values()` OFFSET, literal-safe MySQL translator, nested `transaction()`, regex role parser done; **MySQL pool locking/reconnect, `db_version` runner, `QuerySet` joins/OR/meta_query still pending**) · `M7` Resolved (Phase 0; `ThreadingHTTPServer`, `PATCH`/`HEAD`/`OPTIONS`, `413` cap, `form_list()`) · `M8` Resolved (Phase 0) · `M9` Mostly Resolved (`install_zip()` context manager + byte cap, magic-byte validation, atomic upload writes done; **streaming multipart before RAM read still pending**) · `M10` Mostly Resolved (`DB` hashed sessions + `Secure` auto-detect + `update_for_user()` done; **docstring idle-TTL vs fixed `_created` mismatch still open**) · `M11` Resolved (Phase 0) · `M12` Mostly Resolved (`options-general` POST, `archived` tab, full `post_edit`, full comments queue, color schemes/`rich_editing`/`comment_shortcuts`, `unique_slug(table=)`, `Page.objects` scoping done; **still open:** `show_admin_bar_front` frontend bar, `customize.js` non-CSS selective refresh, `MAX_ITEMS=100` cap, `editor.html` `theme_head`/`theme_footer`, `blocks/logger.py` `RotatingFileHandler`, `theme_loader.py` non-`theme.*` hook isolation, `edit_list` SQL pagination).
> - **Low:** `L1` Resolved (Phase 5.2, deleted `modules/posts/model.py`) · `L2` Partially Resolved (Phase 5.2, deleted `templates/home.html`; retained `templates/dashboard2.html` for `test_includes.py`; `project_card.html` still unreferenced) · `L3` Resolved (Phase 5.2) · `L4` Resolved (Phase 0) · `L5` Resolved (Phase 0) · `L8` Resolved (`themes/default/theme.py` now reads `"The default clean light theme for PyServer."`) · `L9` Mostly Resolved (`README.md` refreshed in Phase 5.2; `docs/PyServer_User_Manual.docx` duplicate remains alongside `2026-10-08` copy) · `L10` Resolved (Phase 0) · `L13` Mostly Resolved (`post.rendered_body` renders sanitized HTML; `themes/{default,minimal}/search.html` added) · `L14` Resolved (Phase 5.2).

**Original Audit Date:** 2026-12-31  
**Workspace:** `c:\Users\pc\Documents\Template\pyserver`  
**Scope:** Every source file, template, theme, static asset, config file, documentation file, and test suite in the repository.  
**Runtime Tested:** Python 3.14 (Windows), SQLite `:memory:` mode (`DB_PATH=:memory:`). Note: live MySQL/MariaDB server testing and the two binary `.docx` manuals were not executed/diffed.

---

## 1. Executive Summary

PyServer is a pure-Python CMS prototype (only external dependency: `mysql-connector-python>=9.0,<27`). All core subsystems are implemented and wired together across **51 registered app routes** plus **5 first-run installer routes**, **13 `py_`-prefixed database tables**, **2 bundled themes**, a **custom template engine**, a **WordPress-style hook/filter system**, **RBAC auth**, a **multi-page `/py-admin` panel with a live Customizer**, and a **JSON REST API**.

However, end-to-end verification uncovered **1 failing test suite**, **3 critical security/exposure flaws**, and **numerous functional, UX, API, and documentation misalignments**—most notably:

- **Failing test suite:** `python -m templates.test_includes` exits with code `1` (`TemplateRuntimeError: 'str' object has no attribute 'name'`).
- **Draft pages leaked publicly:** `GET /pages/<slug>` never checks `page.is_published`, returning draft and archived pages to anonymous visitors (`HTTP 200`).
- **Broken internal template styling:** `templates/layout.html` defines `block "extra_styles"`, while `login.html`, `py-login.html`, `register.html`, `change_password.html`, `dashboard.html`, and `home.html` all use `block "extra_css"`—so all their CSS is silently dropped.
- **Incomplete theme/admin wiring:** Footer menus, sidebar widgets, and `header_text` are configurable in `/py-admin` and injected into context, but neither bundled theme renders them. `/search` with no query renders the homepage with no search form.
- **API & server contract mismatches:** `X-Session-Token` is documented but never implemented (`401`); `PATCH /api/posts/<slug>` is routed but `core/server.py` has no `do_PATCH`; any authenticated `member` can read all users' draft posts; `POST /api/posts` with `title: null` creates a post titled `"None"` (`201`) and `[1]` crashes (`500`).
- **Security gaps:** Path traversal in `TemplateEngine` `include()`/`extend()`/`render_file()`, raw HTML exception interpolation (XSS) in `core/router.py`'s 500 handler, unvalidated `user_url` (`javascript:...` saved), arbitrary Python execution with full `__builtins__` in themes/templates, no CSRF protection on anonymous auth forms, no login rate limiting, and `admin_toggle_user`/`admin_change_role` allowing admin self-lockout.
- **Content/revision bugs:** Updating only a post's title silently regenerates its slug (breaking URLs), `create_post` + `update_post` create duplicate revision `1` snapshots, page edits skip `PostRevision` entirely, and clicking "Save draft" on a published post or page leaves it published.

### Quick Test Suite Summary

| Test Command | Result | Details |
| --- | --- | --- |
| `python -m modules.auth.test_auth` | PASS (`0`) | 84 checks passed |
| `python -m modules.test_orm` | PASS (`0`) | 48 checks passed |
| `python -m database.test_installer` | PASS (`0`) | 3 unit tests OK (`DeprecationWarning: utcnow()`) |
| `python -m database.test_py_schema` | PASS (`0`) | 2 unit tests OK (`DeprecationWarning: utcnow()`) |
| `python -m cms.content.test_content` | PASS (`0`) | 73 checks passed (`All 68 tests passed.` printed by file's counter) |
| `python -m templates.test_template` | PASS (`0`) | 23 checks passed |
| `python -m templates.test_includes` | **FAIL (`1`)** | 20 checks passed, then crashes at line 192 (`AttributeError` in `templates/partials/nav.html`) |
| `python -m templates.test_integration` | PASS (`0`) | 80 checks passed |
| `python -m modules.admin.test_appearance` | PASS (`0`) | 7 unit tests OK |
| `python -m modules.admin.test_customizer` | PASS (`0`) | 8 unit tests OK |
| `python test_post_editor.py` | PASS (`0`) | 62 checks passed |
| `python test_final.py` | PASS (`0`) | 151 `✔` lines printed (`All 156 tests passed.` counted from `check(` calls); exposes duplicate `theme.activated` hook firing on failed switch |

---

## 2. Complete Inventory of Functionality

### 2.1 Architecture & Module Map

| Layer | Files | Responsibility |
| --- | --- | --- |
| Entry point | `app.py` | Loads config, starts `InstallerRouter` or initializes DB, activates theme, registers public/auth/editor/admin/API routes, monkey-patches `Response.encode` for `_raw_bytes`, wraps router with `AuthMiddleware` and `LoggingMiddleware`. |
| Core HTTP | `core/config.py`, `core/request.py`, `core/response.py`, `core/router.py`, `core/server.py` | `.env` + env-var loading; lazy query/form/multipart/JSON request parsing; HTTP response builders; regex router (`<param>`); stdlib `HTTPServer` supporting `GET`/`POST`/`PUT`/`DELETE`. |
| Database | `database/orm.py`, `database/init_db.py`, `database/py_schema.py`, `database/installer.py` | Custom Active-Record ORM (`Field`, `Model`, `QuerySet`) for SQLite & MySQL/MariaDB; additive `wp_`/legacy-to-`py_` migrations; WordPress-compatible auxiliary tables; browser-based first-run MySQL installer. |
| Template & Hooks | `cookie/template_engine.py`, `cookie/hooks.py` | Custom PHP-like template engine (`<?= ?>`, `<?=! ?>`, `<?py ?>`, `include()`, `extend()`, `block`/`endblock`); priority-ordered action hooks and value filters (`HookRegistry`). |
| Infrastructure | `blocks/csrf.py`, `blocks/flash.py`, `blocks/logger.py`, `blocks/middleware.py`, `blocks/theme_loader.py` | Session-bound double-submit CSRF; cookie flash notices (`pyflash`); coloured stdout + JSON-Lines file logger; request timing logger; theme discovery/activation/hot-swap/child-theme/zip-install/delete/asset loader. |
| Auth | `cms/middleware.py`, `modules/auth/passwords.py`, `modules/auth/sessions.py`, `modules/auth/permissions.py`, `modules/auth/service.py`, `modules/auth/login_page.py` | `AuthMiddleware` (user resolution + CSRF check); PBKDF2-HMAC-SHA256 (600k iters) + legacy WP phpass verification & rehash; in-memory `SessionStore` (`pysess`, 8h TTL); RBAC (`admin`/`editor`/`member`); extensible `/py-login` flow. |
| CMS Data & Logic | `cms/users/model.py`, `cms/settings/model.py`, `cms/content/models.py`, `cms/content/post_types.py`, `cms/content/slugs.py`, `cms/content/service.py` | `User`, `Setting`, `Post`, `Page`, `PostRevision` models; dynamic post-type registry (`post`, `page`, `pattern` + hookable custom types); NFKD ASCII slug generator with uniqueness check; CRUD/publish/unpublish/revision-restore service layer. |
| Admin UI | `modules/admin/routes.py`, `modules/admin/menu.py`, `modules/admin/appearance.py`, `modules/admin/customizer.py`, `templates/admin/*`, `static/admin/*` | WordPress-style `/py-admin/*.py` multi-page admin, extensible sidebar/admin bar, Themes grid, Zip installer, Child theme generator, live Customizer (with device preview & AJAX CSS preview), Menus, Widgets, Theme File Editor, Media library & uploads, Comments viewer, Users list/profile editor, Tools, Settings. |
| JSON API | `modules/api/routes.py` | REST endpoints for health, public settings, paginated post list/search, post CRUD. |
| Themes | `themes/default/*`, `themes/minimal/*` | Two public themes (`index.html`, `editor.html`, `theme.py`; `default/assets/style.css` created by tests). |
| Internal Templates | `templates/*.html`, `templates/partials/*.html` | Auth pages, member dashboard, change password, standalone user editor (`admin_user.html`), unused demo/legacy templates (`home.html`, `dashboard2.html`). |
| Legacy / Unused | `modules/posts/model.py` | Older duplicate `Post` model pointing to `_table = "posts"`; unreferenced anywhere. |
| Deployment | `.env.example`, `.htaccess`, `requirements.txt`, `.gitignore` | Apache reverse proxy to `127.0.0.1:8080`, private file blocking, dependency pin. |

---

### 2.2 Complete Route Inventory

#### First-Run Installer Routes (`InstallerRouter` in `database/installer.py`)

Active only when `app.py` is run as `__main__`, `DB_PATH` is unset, and `instance/pyserver.json` does not exist.

| Methods | Path | Handler | Access | Purpose |
| --- | --- | --- | --- | --- |
| `GET` | `/` | `InstallerRouter.database_form` | Public | Step 1: MySQL/MariaDB connection form (prefilled from `.env`). |
| `GET` | `/install` | `InstallerRouter.database_form` | Public | Alias for Step 1 form. |
| `POST` | `/install/database` | `InstallerRouter.create_database` | Public + installer CSRF | Validates DB name, creates DB (`utf8mb4`), runs `init_db(config, seed=False)`. |
| `GET` | `/install/admin` | `InstallerRouter.admin_form` | Public (requires pending step 1 cookie) | Step 2: first administrator account form. |
| `POST` | `/install/admin` | `InstallerRouter.create_admin` | Public + installer CSRF | Validates password strength, creates admin user, writes `instance/pyserver.json`, creates session, redirects to `/py-admin`. |

#### Application Routes (51 total, in exact registration order)

| # | Methods | Path | Handler | Access / Capability | Purpose |
| --- | --- | --- | --- | --- | --- |
| 1 | `GET` | `/themes/<slug>/assets/<filename>` | `theme_asset` (`app.py`) | Public | Serve single-segment theme asset (with child→parent fallback & screenshot root fallback). |
| 2 | `GET` | `/` | `home` (`app.py`) | Public | Homepage showing latest 6 published posts (hardcoded limit). |
| 3 | `GET` | `/posts` | `post_list` (`app.py`) | Public | Paginated published post list using `posts_per_page` setting. |
| 4 | `GET` | `/search` | `search` (`app.py`) | Public | LIKE search on published post title and body (`len(q) >= 2`, max 20 results). |
| 5 | `GET, POST` | `/posts/new` | `new_post` (`app.py`) | `write_post` | Theme-rendered new post editor & creation. |
| 6 | `GET, POST` | `/posts/<slug>/edit` | `edit_post` (`app.py`) | `write_post` | Theme-rendered post editor, publish/unpublish, revision list. |
| 7 | `POST` | `/posts/<slug>/delete` | `delete_post_route` (`app.py`) | `delete_post` | Hard-delete post and cascade-delete revisions; redirects to `/dashboard`. |
| 8 | `POST` | `/posts/<slug>/restore` | `restore_revision_route` (`app.py`) | `write_post` | Restore historical revision for a post. |
| 9 | `GET` | `/posts/<slug>` | `single_post` (`app.py`) | Public if published; any logged-in user for draft/archived | Single post view; increments `views`. |
| 10 | `GET` | `/content/<post_type>/<slug>` | `custom_type_view` (`app.py`) | Public if published; any logged-in user otherwise | View public non-builtin registered custom post type item. |
| 11 | `GET` | `/pages/<slug>` | `cms_page` (`app.py`) | Public (**bug: leaks drafts!**) | View CMS page (`content_type="page"`). |
| 12 | `GET, POST` | `/login` | `login_page` (`app.py`) | Public | Standard user login (no hooks, no `next=`, redirects to `/dashboard`). |
| 13 | `GET, POST` | `/register` | `register_page` (`app.py`) | Public (logged-in redirected to `/dashboard`) | Self-registration as `member` + auto-login. |
| 14 | `POST` | `/logout` | `logout` (`app.py`) | Any (CSRF if logged in) | Deletes session, clears cookie, redirects to `/login`. |
| 15 | `GET, POST` | `/py-login` | `py_login` (`modules/auth/login_page.py`) | Public | Hookable admin/editor login with `next=` support; redirects admins to `/py-admin`, others to `/dashboard`. |
| 16 | `GET` | `/dashboard` | `dashboard` (`app.py`) | `@require_login` (`/login`) | Account summary, global post counts, recent posts. |
| 17 | `GET, POST` | `/account/password` | `change_pw_page` (`app.py`) | `@require_login` (`/login`) | Change password, revoke old sessions, issue new session cookie. |
| 18 | `GET` | `/py-admin/assets/<filename>` | `admin_asset` (`modules/admin/routes.py`) | Public | Serve CSS/JS files from `static/admin/`. |
| 19 | `GET` | `/py-admin` | `admin_root` (`modules/admin/routes.py`) | `manage_users` | Admin dashboard alias. |
| 20 | `GET` | `/py-admin/index.py` | `dashboard` (`modules/admin/routes.py`) | `manage_users` | Admin dashboard (At a Glance, Quick Draft, Activity, Recent Comments). |
| 21 | `GET, POST` | `/py-admin/edit.py` | `edit_list` (`modules/admin/routes.py`) | `manage_users` | List/filter/search/paginate/delete items by `post_type` (default `post`). |
| 22 | `GET, POST` | `/py-admin/post-new.py` | `post_new` (`modules/admin/routes.py`) | `write_post` | Generic editor for pages/patterns/custom types (redirects if `new_url` set). |
| 23 | `GET, POST` | `/py-admin/post.py` | `post_edit` (`modules/admin/routes.py`) | `write_post` | Edit page/pattern/custom type by `?post=<id>` (redirects if `edit_url` set). |
| 24 | `GET, POST` | `/py-admin/upload.py` | `media_library` (`modules/admin/routes.py`) | `manage_users` | Media grid, search, permanent delete. |
| 25 | `GET, POST` | `/py-admin/media-new.py` | `media_new` (`modules/admin/routes.py`) | `manage_users` | Multipart file upload (`jpg`, `jpeg`, `png`, `gif`, `webp`, `pdf`, `txt`). |
| 26 | `GET` | `/py-content/uploads/<filename>` | `serve_upload` (`modules/admin/routes.py`) | Public | Serve uploaded file with `nosniff` and 1h cache header. |
| 27 | `GET` | `/py-admin/edit-comments.py` | `comments_list` (`modules/admin/routes.py`) | `manage_users` | Read-only list of up to 100 comments. |
| 28 | `GET, POST` | `/py-admin/themes.py` | `themes_page` (`modules/admin/appearance.py`) | `manage_settings` | Theme grid, search, delete inactive theme. |
| 29 | `GET, POST` | `/py-admin/theme-install.py` | `theme_install` (`modules/admin/appearance.py`) | `manage_settings` | Upload `.zip` theme or scaffold a child theme; optional auto-activate. |
| 30 | `GET, POST` | `/py-admin/customize.py` | `customize_page` (`modules/admin/appearance.py`) | `manage_settings` | Live Customizer UI (GET) & JSON validation/save endpoint (POST). |
| 31 | `POST` | `/py-admin/customize-preview.py` | `customize_preview` (`modules/admin/appearance.py`) | `manage_settings` | Live CSS preview endpoint returning `text/css`. |
| 32 | `GET, POST` | `/py-admin/fonts.py` | `<lambda>` (`modules/admin/appearance.py`) | Public redirect | Redirects to `/py-admin/customize.py`. |
| 33 | `GET, POST` | `/py-admin/header.py` | `<lambda>` (`modules/admin/appearance.py`) | Public redirect | Redirects to `/py-admin/customize.py`. |
| 34 | `GET, POST` | `/py-admin/background.py` | `<lambda>` (`modules/admin/appearance.py`) | Public redirect | Redirects to `/py-admin/customize.py`. |
| 35 | `GET, POST` | `/py-admin/nav-menus.py` | `menus_page` (`modules/admin/appearance.py`) | `manage_settings` | Primary and footer menu editor (up to 100 rows each). |
| 36 | `GET, POST` | `/py-admin/widgets.py` | `widgets_page` (`modules/admin/appearance.py`) | `manage_settings` | Widget editor per theme `THEME_WIDGET_AREAS` (`text` or raw `html`). |
| 37 | `GET, POST` | `/py-admin/theme-editor.py` | `theme_editor` (`modules/admin/appearance.py`) | `manage_settings` | Edit theme files (`.html`, `.css`, `.js`, `.py`, `.json`, `.txt`, `.md`; max 512 KB; syntax check on `.py`; disabled by `DISALLOW_FILE_EDIT`). |
| 38 | `GET` | `/py-admin/users.py` | `users_list` (`modules/admin/routes.py`) | `manage_users` | Users table with role count filters. |
| 39 | `GET` | `/py-admin/tools.py` | `tools_page` (`modules/admin/routes.py`) | `manage_users` | Read-only site info (table prefix & upload directory). |
| 40 | `GET` | `/py-admin/options-general.py` | `settings_page` (`modules/admin/routes.py`) | `manage_settings` | General settings form (submits to `/admin/settings`). |
| 41 | `GET` | `/admin` | `legacy_admin_route` (`app.py`) | Public redirect | Redirects to `/py-admin`. |
| 42 | `GET, POST` | `/py-admin/users/<uid>/edit` | `admin_edit_user` (`app.py`) | `manage_users` | Edit user profile & WP-style personal options (`admin_color_scheme`, etc.). |
| 43 | `POST` | `/admin/users/<uid>/role` | `admin_change_role` (`app.py`) | `manage_roles` | Change user role and update live sessions. |
| 44 | `POST` | `/admin/users/<uid>/toggle` | `admin_toggle_user` (`app.py`) | `manage_users` | Activate/deactivate user; revokes sessions on deactivation. |
| 45 | `POST` | `/admin/settings` | `admin_save_settings` (`app.py`) | `manage_settings` | Saves `site_name`, `site_tagline`, `posts_per_page`. |
| 46 | `POST` | `/admin/theme` | `admin_switch_theme` (`app.py`) | `manage_settings` | Switches active theme & persists `active_theme`. |
| 47 | `GET` | `/api/health` | `api_health` (`modules/api/routes.py`) | Public | DB connectivity check (`SELECT 1`), status, theme header echo. |
| 48 | `GET` | `/api/settings` | `api_settings` (`modules/api/routes.py`) | Public | Returns `site_name`, `site_tagline`, `posts_per_page`, `active_theme`. |
| 49 | `GET, POST` | `/api/posts` | `api_posts_collection` (`modules/api/routes.py`) | GET: Public (drafts if authed); POST: `write_post` | Paginated list (max `per_page=50`) / create post. |
| 50 | `GET, PUT, PATCH, DELETE` | `/api/posts/<slug>` | `api_post_resource` (`modules/api/routes.py`) | GET: Public if published; PUT/PATCH: `write_post`; DELETE: `delete_post` | Read, update, or delete single post (note: `PATCH` blocked by HTTP server). |
| 51 | `GET` | `/api/search` | `api_search` (`modules/api/routes.py`) | Public | LIKE search on published post title and body (`len(q) >= 2`, max 20). |

---

### 2.3 Authentication, Passwords, Sessions & RBAC

- **Password hashing (`modules/auth/passwords.py`):** PBKDF2-HMAC-SHA256, 600,000 iterations, 16-byte random salt, constant-time `hmac.compare_digest`. Supports legacy WordPress portable phpass (`$P$` / `$H$`) and silently upgrades to PBKDF2 on login.
- **Password policy:** Minimum 12 characters with >= 3 of 4 character categories (lower, upper, digit, symbol); optional explicit `allow_weak=True` lowers minimum to 8 characters.
- **Sessions (`modules/auth/sessions.py`):** Thread-safe in-memory dict (`pysess`, 32 random bytes hex, 8-hour TTL, `HttpOnly`, `SameSite=Lax`, `secure=False` default, lazy reap every 100 reads).
- **CSRF (`blocks/csrf.py`, `cms/middleware.py`):** Double-submit session token (`csrf_token`, 16 random bytes hex), validated via `_csrf` form field or `X-CSRF-Token` header for unsafe methods whenever a session exists.
- **Roles & Capabilities (`modules/auth/permissions.py`):**
  - `admin`: `read`, `write_post`, `publish_post`, `delete_post`, `manage_users`, `manage_settings`, `manage_roles`
  - `editor`: `read`, `write_post`, `publish_post`, `delete_post`
  - `member`: `read`

---

### 2.4 Database Schema & Migrations

All tables use the `py_` prefix (`TABLE_PREFIX = "py_"` in `database/orm.py`).

| Table | Model | Used by Active Features? | Notes |
| --- | --- | --- | --- |
| `py_users` | `cms/users/model.py::User` | Yes | Dual CMS + WP columns (`name`/`display_name`, `email`/`user_email`, `password`/`user_pass`, `active`/`user_status`, profile options). |
| `py_posts` | `cms/content/models.py::Post` / `Page` | Yes | Single-table storage for `post`, `page`, `pattern`, `attachment`, and custom post types; dual CMS + WP columns. |
| `py_post_revisions` | `cms/content/models.py::PostRevision` | Partial | Used by `create_post`, `update_post`, `create_page`, `restore_revision`; skipped by `/py-admin/post.py` & custom types. |
| `py_options` | `cms/settings/model.py::Setting` | Yes | Key-value store (`site_name`, `site_tagline`, `posts_per_page`, `maintenance`, `active_theme`, `nav_menus`, `widgets`, `cz_*`). Dual `key`/`option_name` & `value`/`option_value`. |
| `py_comments` | `database/py_schema.py::Comment` | Read-only | Displayed in `/py-admin/index.py` & `/py-admin/edit-comments.py`; no submit/moderation routes. |
| `py_usermeta` | `database/py_schema.py::UserMeta` | Migration only | Read during `_migrate_imported_roles()` for WP capabilities. |
| `py_postmeta` | `database/py_schema.py::PostMeta` | Schema only | No app routes or services read/write it. |
| `py_terms` | `database/py_schema.py::Term` | Schema only | No categories/tags UI or API. |
| `py_term_taxonomy` | `database/py_schema.py::TermTaxonomy` | Schema only | No categories/tags UI or API. |
| `py_term_relationships` | `database/py_schema.py::TermRelationship` | Schema only | No categories/tags UI or API. |
| `py_termmeta` | `database/py_schema.py::TermMeta` | Schema only | No categories/tags UI or API. |
| `py_commentmeta` | `database/py_schema.py::CommentMeta` | Schema only | No comment metadata UI or API. |
| `py_links` | `database/py_schema.py::Link` | Schema only | No links manager UI or API. |

**Migrations (`database/init_db.py`):** Renames legacy (`users`, `posts`, `post_revisions`, `settings`) and WordPress (`wp_*`) tables to `py_*`, adds missing CMS/WP columns, backfills aliases, creates tables, maps `py_usermeta` `%capabilities` rows to `admin`/`editor`/`member`, verifies required tables exist, and optionally seeds sample data (SQLite mode only).

---

### 2.5 Theme System, Customizer & Hook/Filter Registry

#### Registered Hooks & Filters Across Codebase

| Name | Type | Defined/Fired In | Purpose |
| --- | --- | --- | --- |
| `theme.context` | Filter | `blocks/theme_loader.py` | Enrich global template context (core appearance filter at priority `99`). |
| `template.<name>.context` | Filter | `blocks/theme_loader.py` | Enrich context for specific template (`index`, `single`, `page`, `archive`, `search`, `404`, `editor`). |
| `theme.head` | Filter | `blocks/theme_loader.py` | Extra `<head>` markup. |
| `theme.body_class` | Filter | `blocks/theme_loader.py` | Extra `<body>` CSS classes. |
| `theme.footer` | Filter | `blocks/theme_loader.py` | Extra footer markup. |
| `theme.html` | Filter | `blocks/theme_loader.py` | Post-process rendered HTML (Customizer CSS, favicon, footer widgets injected at priority `99`). |
| `theme.activated` | Action | `blocks/theme_loader.py` | After theme loads/activates. |
| `theme.before_render` | Action | `blocks/theme_loader.py` | Before template renders. |
| `theme.after_render` | Action | `blocks/theme_loader.py` | After template renders. |
| `post_types.register` | Filter | `cms/content/post_types.py` | Add or modify post types. |
| `admin.menu` | Filter | `modules/admin/menu.py` | Modify top-level admin sidebar items. |
| `admin.submenu` | Filter | `modules/admin/menu.py` | Modify submenu items (Appearance registers its children here). |
| `admin.bar` | Filter | `modules/admin/menu.py` | Modify top admin bar items. |
| `auth.login.url` | Filter | `modules/auth/login_page.py` | Override redirect target URL for unauthenticated access. |
| `auth.login.fields` | Filter | `modules/auth/login_page.py` | Modify `/py-login` form field definitions. |
| `auth.login.page_context` | Filter | `modules/auth/login_page.py` | Customize `/py-login` template context. |
| `auth.login.form_before` / `form_after` | Filter | `modules/auth/login_page.py` | Inject raw HTML above/below login fields. |
| `auth.login.validate` | Filter | `modules/auth/login_page.py` | Pre-auth validation errors. |
| `auth.login.credentials` | Filter | `modules/auth/login_page.py` | Transform email/password before verification. |
| `auth.login.allowed` | Filter | `modules/auth/login_page.py` | Post-credential gate (e.g. 2FA/IP check). |
| `auth.login.error_message` | Filter | `modules/auth/login_page.py` | Rewrite login error text. |
| `auth.login.redirect` | Filter | `modules/auth/login_page.py` | Override post-login redirect URL. |
| `auth.login.response` | Filter | `modules/auth/login_page.py` | Modify final login `Response`. |
| `auth.login.before` / `after` / `failed` | Action | `modules/auth/login_page.py` | Lifecycle callbacks for `/py-login`. |
| `customizer.sections` | Filter | `modules/admin/customizer.py` | Add/remove/reorder Customizer panels. |
| `customizer.controls` | Filter | `modules/admin/customizer.py` | Add/edit controls inside a panel. |
| `customizer.fonts` | Filter | `modules/admin/customizer.py` | Add font choices. |
| `customizer.sanitize` | Filter | `modules/admin/customizer.py` | Custom sanitization/rejection per control. |
| `customizer.values` | Filter | `modules/admin/customizer.py` | Adjust saved/previewed values dict. |
| `customizer.css` | Filter | `modules/admin/customizer.py` | Adjust generated CSS. |
| `customizer.head` | Filter | `modules/admin/customizer.py` | Inject `<head>` tags (favicon added here). |
| `customizer.context` | Filter | `modules/admin/customizer.py` | Expose customizer vars to themes. |
| `customizer.preview_url` | Filter | `modules/admin/appearance.py` | Choose URL loaded in preview iframe. |
| `customizer.before_save` / `saved` | Action | `modules/admin/customizer.py` | Before/after persisting Customizer settings. |

#### Customizer Built-In Sections

Site Identity (`cz_header_logo`, `site_name`, `site_tagline`, `cz_site_icon`), Colors (`cz_bg_color`, `cz_accent`, `cz_header_bg`, `cz_copyright_color`), Fonts (`cz_body_font`, `cz_heading_font`), Header Image (`cz_header_image`, `cz_header_image_hide`, `cz_header_text`), Background Image (`cz_bg_image`, `cz_bg_preset`, `cz_bg_position`), Menus (link), Widgets (link), Footer Copyright Text (`cz_copyright`), Additional CSS (`cz_custom_css`).

---

### 2.6 Configuration Variables (`core/config.py` & `.env.example`)

| Variable | Default | Notes |
| --- | --- | --- |
| `HOST` | `127.0.0.1` | Bind host. |
| `PORT` | `8080` | Bind port. |
| `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD` | `127.0.0.1`, `3306`, `""` (`pyserver` in `.env.example`), `""`, `""` | MySQL/MariaDB settings. |
| `DB_PATH` | `None` | Enables SQLite dev/test mode with seeding. |
| `PYSERVER_CONFIG` | `instance/pyserver.json` | Installer config marker file. |
| `PYSERVER_ENV_FILE` | `.env` | Undocumented override for `.env` path in `core/config.py`. |
| `PYSERVER_ADMIN_PASSWORD` | `None` | Overrides seeded `alice@example.com` password in SQLite seed mode. |
| `LOG_LEVEL`, `LOG_FILE` | `INFO`, `None` | Logging config (read at `blocks/logger.py` import time!). |
| `UPLOAD_DIR` | `uploads` | Media storage path (resolved relative to repo root if relative). |
| `MAX_UPLOAD_MB` | `10` | Max media upload size (checked after body is read into memory). |
| `MAX_THEME_ZIP_MB` | `20` | Max theme `.zip` upload size (checked after body is read into memory). |
| `DISALLOW_FILE_EDIT` | `false` | Disables `/py-admin/theme-editor.py` when `1`/`true`/`yes`. |

---

## 3. Misalignments, Bugs & Security Findings

All items below were verified directly in code and/or reproduced via the in-memory verification script.

### Critical (Security / Broken Core Behavior / Failing Tests)

| # | Area | Location | Issue & Evidence | Recommended Fix |
| --- | --- | --- | --- | --- |
| C1 | Access Control / Content Leak | `app.py` (`cms_page`, line ~331) | `GET /pages/<slug>` never checks `page.is_published`. **Verified:** anonymous `GET /pages/secret-draft` returns `200` and leaks the draft body. | Check `if not page.is_published and not request.is_authenticated:` (and ideally check `write_post`/`read` capability, see H4) and return 404 or redirect. |
| C2 | Failing Test Suite | `templates/test_includes.py` (line 181–192), `templates/partials/nav.html` (line 11) | `test_includes.py` passes `"current_user": "ada"` (a `str`), while `nav.html` expects `current_user.name` and `csrf_token`. **Verified:** `python -m templates.test_includes` exits `1` with `TemplateRuntimeError: 'str' object has no attribute 'name'`. | Update `test_includes.py` context to pass a user-like object (or dict/SimpleNamespace) plus `csrf_token`, and guard `nav.html` against missing `csrf_token`. Also add `test_includes` to `README.md`. |
| C3 | Path Traversal | `cookie/template_engine.py` (`_resolve_includes` line ~142, `_resolve_layout` line ~269, `render_file` line ~430) | No boundary check ensures included/extended/rendered paths remain under `base_dir`. **Verified:** `TemplateEngine('templates').render("<?py include('../.env.example') ?>")` succeeded and returned all 334 bytes of `.env.example`. | Resolve with `os.path.realpath` and verify target starts with `os.path.realpath(base_dir) + os.sep` (raising `TemplateIncludeError` otherwise). |
| C4 | XSS (500 Error Handler) | `core/router.py` (line ~55) | Unhandled exception message is interpolated unescaped into HTML: `<pre>{exc}</pre>`. **Verified:** raising `RuntimeError("<script>alert(1)</script>")` returns raw `<script>alert(1)</script>` in `500` HTML body. | Escape with `html.escape(str(exc))` and hide exception details unless an explicit debug flag is enabled. |
| C5 | Arbitrary Code Execution Design Risk | `blocks/theme_loader.py` (`_execute_functions`, line ~438), `cookie/template_engine.py` (`_execute`, line ~378) | Docstrings call the execution environment "sandboxed"/"controlled", yet both pass full `__builtins__` to `exec()`. Theme uploads (`.zip`) and Theme File Editor allow arbitrary OS command execution as the server user. | Document clearly as trusted-code execution (not sandboxed), consider disabling `theme-editor` / zip upload by default in hardened deployments, and remove misleading "sandboxed" wording. |

### High (Broken Features, Data Corruption, Authorization Flaws)

| # | Area | Location | Issue & Evidence | Recommended Fix |
| --- | --- | --- | --- | --- |
| H1 | Broken Internal UI CSS | `templates/layout.html` (line 30) vs `login.html`, `py-login.html`, `register.html`, `change_password.html`, `dashboard.html`, `home.html` | `layout.html` defines `<?py block "extra_styles": ?>`, while 6 child templates use `<?py block "extra_css": ?>`. **Verified:** `/login`, `/py-login`, `/register` omit `.auth-card` CSS and `/dashboard` omits `.stat-grid` CSS. Also `layout.html` lacks `.btn`, `.btn-ghost`, `.form-group`, `.flash`, `.flash-error`, `.flash-ok`, `.badge-green`, `.badge-yellow`, `.badge-blue`, and `var(--card)`. | Standardize on one block name (`extra_styles` or `extra_css`) and define the shared component CSS classes/variables in `templates/layout.html`. |
| H2 | Dead Links Across Templates & Themes | `templates/partials/nav.html` (lines 6, 8), `templates/admin_user.html` (lines 17–25, 29, 31–32), `themes/default/theme.py` (lines 44–45), `themes/minimal/theme.py` (line 24) | `/about`, `/hooks`, and `/blog` all return **404** (verified). `admin_user.html` sidebar/breadcrumbs link to non-existent `/py-admin#content`, `#pages`, `#comments`, `#appearance`, `#users`, `#settings`, `#tools` anchors (left over from a pre-refactor SPA admin). `admin_user.html` "Add New" links to `/register`, which redirects logged-in admins straight to `/dashboard` (verified `302 /dashboard`). | Point `nav.html` and `theme.py` links to real routes (`/posts`, `/search`, `/py-admin`, etc.); refactor `admin_user.html` to extend `templates/admin/layout.html` and use `/py-admin/*.py` URLs; add an admin user-creation route instead of linking to `/register`. |
| H3 | Unauthorized Draft Reading | `modules/api/routes.py` (lines ~127, ~169), `app.py` (`single_post`, line ~313; `custom_type_view`, line ~327) | Comment claims "Authenticated users can see their own drafts", but code checks only `request.is_authenticated`. **Verified:** a `member` user receives `200` on `GET /api/posts?status=draft`, `GET /api/posts/<draft-slug>`, and `GET /posts/<draft-slug>`. | Require `write_post` (or author ownership) to view drafts/archived items in both API and web routes; also don't increment `views` on draft previews. |
| H4 | Unvalidated Inputs → 500 Crashes | `app.py` (`post_list`, lines ~179–182; `admin_save_settings`, line ~526), `modules/api/routes.py` (lines ~180, ~211) | **Verified:** `GET /posts?page=abc` → `500`; `posts_per_page=0` → `500` (`ZeroDivisionError`, and `admin_save_settings` saves arbitrary strings with no validation); `POST /api/posts` with JSON `[1]` → `500` (`AttributeError`); `POST /api/posts` with `{"title": null, "body": "hi"}` → `201` creating a post titled `"None"`! | Validate integer params with try/except + bounds (`>= 1`) in `post_list` and `admin_save_settings`; check `isinstance(body, dict)` in API handlers; validate `isinstance(val, str)` before `strip()` instead of `str(body.get(...))`. |
| H5 | API Contract Mismatches | `modules/api/routes.py` (lines ~16, ~100, ~172, ~213), `core/server.py` (`_Handler`) | (1) `X-Session-Token` header is documented in docstring but ignored by `sessions.extract_token()` (**verified `401`**). (2) `PATCH /api/posts/<slug>` is routed and documented, but `_Handler` only defines `do_DELETE`, `do_GET`, `do_POST`, `do_PUT` (**verified no `do_PATCH`, `do_HEAD`, `do_OPTIONS`** → HTTP 501 over socket). (3) `GET /api/health` echoes request header `X-Active-Theme` instead of `loader.active.slug` (**verified returns `"unknown"`**). (4) `PUT /api/posts/<slug>` lets an author without `publish_post` set `status="archived"` or `"draft"` (**verified `200 archived`**) and lacks ownership checks. (5) Session-cookie `POST/PUT/DELETE /api/*` requires CSRF token (documented in README, but breaks standard API clients unless explicitly intended; **verified `403`**). | Either implement `X-Session-Token` or remove from docstring; add `do_PATCH`, `do_HEAD`, and `do_OPTIONS` to `_Handler`; inject `loader` into `register_api_routes` for `/api/health`; enforce `publish_post` on all status transitions & check authorship if needed. |
| H6 | Slug Mutation & Broken Revisions | `cms/content/service.py` (`create_post`, `update_post`, `restore_revision`, `unpublish_post`), `modules/admin/routes.py` (`post_new`, `post_edit`) | (1) `update_post()` regenerates slug whenever `title` is supplied with `slug=None`, silently breaking existing URLs (**verified `initial-title` → `renamed-title`**). (2) `create_post()` snapshots rev `1`, then `update_post()` snapshots the pre-edit state as rev `1` **again** before bumping live `revision` to `2` (**verified `[1, 1]`, live `2`**); the editor UI shows duplicate "Restore revision 1" buttons. (3) `restore_revision()` snapshots twice (inconsistent with `update_post`). (4) `unpublish_post()` records no revision. (5) `post_edit()` / custom type `post_new()` bypass service layer and never create `PostRevision` rows (**verified page edit revs `1 -> 1`**). | Preserve existing slug on title-only update unless `slug` is explicitly passed; snapshot the new state (or keep pre-edit snapshots without duplicating rev `1` on create); route page/custom-type saves through the content service with revisioning. |
| H7 | "Save draft" Does Not Unpublish | `app.py` (`edit_post`, line ~264), `modules/admin/routes.py` (`post_edit`, line ~268), `themes/default/editor.html`, `themes/minimal/editor.html`, `templates/admin/post_edit.html` | Clicking **"Save draft"** on an already-published post or page submits `action=save`, which leaves `status="published"` (**verified**). In `admin/post_edit.html`, published items even show both "Save Draft" (`value="save"`) and "Update" (`value="save"`) side by side alongside "Switch to Draft" (`value="unpublish"`). | Differentiate `action=save` ("Save changes", preserves status) from `action=draft` (sets `status="draft"` if permitted), and update button labels cleanly. |
| H8 | Editor Role Locked Out of `/py-admin` | `modules/admin/routes.py` (lines 89, 94, 121, 294, 307, 366, 379, 395) | `dashboard`, `edit_list`, `media_library`, `media_new`, `comments_list`, `users_list`, and `tools_page` all require `manage_users`, which only `admin` has. **Verified:** `editor` gets `403` on `/py-admin`, `/py-admin/edit.py`, `/py-admin/upload.py`, and `/py-admin/edit-comments.py`. (`README.md` also lists these as Admin-only, so this is a design misalignment with WordPress-style editor expectations.) | Gate `/py-admin` dashboard, `edit.py`, and media screens with `write_post` (keeping `users`, `tools`, `settings`, `appearance` as `manage_users`/`manage_settings`), and filter sidebar items by capability (`build_menu` currently sets `capability=None` for all built-in items). |
| H9 | Admin Self-Lockout & Missing Ownership/Validation | `app.py` (`admin_change_role`, `admin_toggle_user`, `admin_edit_user`) | (1) Admin can demote themselves (**verified `302`, role → `member`**) or deactivate themselves, locking out the last admin. (2) `admin_edit_user` accepts `user_url="javascript:alert(1)"` without scheme validation (**verified saved in DB**). (3) `admin_edit_user` calls `set_flash()` on a `200` render instead of a redirect (**verified `pyflash` cookie stays set** and replays on the next page). | Prevent demoting/deactivating self or the last active admin; validate `user_url` via `clean_url()` (`http://`/`https://`/`/`); either redirect after save or rely solely on `profile_saved` without setting `pyflash`. |
| H10 | Incomplete Theme & Search Rendering | `themes/default/index.html`, `themes/minimal/index.html`, `app.py` (`search`, `home`), `modules/admin/appearance.py` | (1) `GET /search` with no query renders the homepage tagline and posts with **no `<form>` search box** (**verified**). Neither theme includes a search input anywhere. (2) Both themes ignore `menus["footer"]` / `footer_links`, `widgets["sidebar"]`, `nav_links`, and `header_text` (**verified** `footer_menu: False`, `sidebar_widget: False`, `header_text: False`; only `footer_widget: True` via `_html_filter`). (3) `home()` hardcodes `per_page=6` and `total_pages=None`, hiding pagination even with 11 published posts (**verified**). (4) Neither theme shows a Dashboard/Admin link to signed-in users. | Add a dedicated `search.html` template with a search form; render `menus["footer"]`, `widgets["sidebar"]`, `header_text`, and Dashboard/Admin links in both themes; use `posts_per_page` or add a "View all posts" link on `/`. |
| H11 | Failed Theme Switch Duplicates Hooks | `blocks/theme_loader.py` (`switch`, lines ~501–535) | When `switch(bad_slug)` raises `ThemeError`, it restores `hooks_backup` (which already contains the active theme's hooks) **and then** calls `self.activate(previous_slug)`, registering every hook a **second time**. **Verified:** `theme.activated` count jumped `1 -> 2` (and printed `Default theme hooks registered` twice in `test_final.py`). | Do NOT call `activate(previous_slug)` after restoring `hooks_backup`—just re-apply metadata/core filters or clear hooks before re-activating `previous_slug`. |
| H12 | Installer Skips `.env` MySQL Config | `app.py` (lines 15–20) vs `database/installer.py` (`load_config`) | `app.py` launches `InstallerRouter()` whenever `DB_PATH` is unset and `instance/pyserver.json` does not exist—ignoring `config.db_config()` even when `DB_HOST`/`DB_NAME`/`DB_USER` are fully configured in `.env`. | Check `not config.SQLITE_PATH and not os.path.isfile(_CONFIG_PATH) and not config.db_config()` before launching `InstallerRouter`. |

### Medium (Functional Gaps, Subtle Bugs, MySQL/Runtime Issues)

| # | Area | Location | Issue & Evidence | Recommended Fix |
| --- | --- | --- | --- | --- |
| M1 | Nested Theme Assets 404 | `app.py` (`theme_asset`, line ~140) | Route `/themes/<slug>/assets/<filename>` uses `([^/]+)`, rejecting nested paths like `css/main.css` or `img/logo.png` (**verified `404`**), even though `ThemeLoader.serve_asset()` already supports subdirectories. | Support multi-segment wildcard matching in `Router` (e.g., `<path:filename>`) for `/themes/<slug>/assets/...`. |
| M2 | Binary Response Monkey-Patch | `app.py` (lines ~153–161), `core/response.py`, `modules/admin/routes.py` (`serve_upload`) | `serve_upload()` and `theme_asset()` rely on `response._raw_bytes`, which `core/response.py::encode()` does not support natively; it only works after `app.py` monkey-patches `Response.encode`. | Add native `raw_bytes: bytes | None` support directly in `core/response.py` (and `Response.bytes(...)`). |
| M3 | Dual Login Flows & Redirect Inconsistency | `app.py` (`/login`, `/logout`), `modules/auth/permissions.py` (`require_login`), `modules/auth/login_page.py` (`/py-login`) | `/login` skips all `auth.login.*` hooks, ignores `next=`, and always sends admins to `/dashboard`; `/py-login` fires hooks, honors `next=`, and routes admins to `/py-admin`. `require_login` redirects to `/login`, while `require_capability` redirects to `/py-login?next=...` (**verified**). `/logout` always redirects to `/login`. | Consolidate onto one hookable login pipeline or make `/login` delegate to `/py-login` logic. |
| M4 | CSRF Gaps & Bypass Conditions | `blocks/csrf.py` (lines 74–76), `modules/auth/login_page.py` | When no session cookie is present, `validate_csrf()` returns immediately (**verified** anon `POST /login` accepted without CSRF). Login/register CSRF is unmitigated, and any non-auth route allowing unsafe anonymous POSTs has zero CSRF check. | Use a pre-session/double-submit CSRF cookie for anonymous forms (like `InstallerRouter` already does). |
| M5 | Login Brute-Force / Missing Rate Limit | `app.py` (`/login`), `modules/auth/login_page.py` (`/py-login`), `modules/auth/service.py` | No throttling, lockout, or CAPTCHA/backoff on `/login`, `/py-login`, `/register`, or `/account/password`. Each attempt triggers 600k PBKDF2 iterations (CPU DoS risk under concurrent requests). | Add per-IP/per-email rate limiting. |
| M6 | MySQL Migration & ORM Edge Cases | `database/init_db.py` (lines 125, 183–184, 269), `database/orm.py` (lines 153–155, 240, 326, 365, 433) | (1) `_migrate_posts()` doesn't `.lower()` MySQL `COLUMN_NAME` (unlike `_migrate_users`/`_migrate_options`), risking duplicate-column failure on uppercase `ID`. (2) `unique_slug()` caps at `200` chars vs MySQL `VARCHAR(191)` (`cms/content/slugs.py`). (3) `QuerySet.filter(col__in=[])` emits `IN ()` (valid in SQLite, syntax error in MySQL). (4) `_MySQLConnection.execute()` runs regex `"`→`` ` `` and `.replace("?", "%s")` globally (unsafe if SQL literals ever contain `"` or `?`). (5) `QuerySet.values()` omits `OFFSET` and doesn't quote column names. (6) `QuerySet.first()` runs the `SELECT` query **twice**. (7) `Field.sql_definition()` skips string `DEFAULT` on MySQL. (8) `QuerySet` doesn't validate column names against `model._fields`. (9) `_migrate_users()` defines `"user_url"` twice. (10) `_migrate_imported_roles()` uses substring match (`"administrator" in capabilities`) and drops `author`/`contributor` → `member`. | Fix each item; use `datetime.now(timezone.utc)` instead of deprecated `datetime.utcnow()`. |
| M7 | Single-Threaded Server & HTTP Parsing Gaps | `core/server.py`, `core/request.py` | `http.server.HTTPServer` is single-threaded (slow clients block the whole server); `int(self.headers.get("Content-Length", 0))` has no max-body limit or `ValueError` guard; no `do_PATCH`, `do_HEAD`, `do_OPTIONS`; `Request._parse_query()` drops duplicate query keys and valueless flags; `Request.form` drops duplicate form keys; `Request.get()` uses `or`, treating empty string `""` form override as missing. | Use `ThreadingHTTPServer`, cap `Content-Length`, handle `ValueError`, add `do_PATCH`/`do_HEAD`/`do_OPTIONS`, and avoid `or` when checking key presence. |
| M8 | Orphaned Child Themes on Delete | `blocks/theme_loader.py` (`delete_theme`, line ~623) | Blocks deleting the active theme or its parent, but allows deleting an inactive theme that is the parent of another inactive child theme (leaving the child broken with `missing_parent`). | Warn or block deletion if `children_of(slug)` is non-empty. |
| M9 | Upload & Theme Zip Hardening Gaps | `modules/admin/routes.py` (`_save_upload`, `_delete_media`), `blocks/theme_loader.py` (`install_zip`) | `_save_upload()` validates filename extension only (no MIME/magic-bytes check) and reads full body into memory before size check. `_delete_media()` silently succeeds and flashes `"Media file deleted."` even when the ID doesn't exist. `install_zip()` checks header `m.file_size` (spoofable) rather than actual bytes written during extraction, and doesn't use a `with zipfile.ZipFile(...)` context manager. | Check real byte count during unzip, use context manager, verify attachment existence before flashing delete success, and consider magic-byte validation for uploads. |
| M10 | Session Security & Idle TTL Mismatch | `modules/auth/sessions.py`, `modules/auth/service.py` (`update_role`) | `make_cookie()` defaults `secure=False` (doesn't detect HTTPS/`X-Forwarded-Proto`). Docstring promises idle expiry and updates `_accessed`, yet `_reap()` / `get()` expire strictly on `_created`. `update_role()` reaches into private `sessions._lock` and `sessions._store`. In-memory sessions break on restart / multi-worker deployments. | Add `secure` config/header option, align TTL semantics, add `SessionStore.update_for_user()`, and document/swap persistent session backend for production. |
| M11 | Non-Atomic Views & Error Status Codes | `cms/content/models.py` (`increment_views`), `app.py` (`login_page`, `register_page`, `new_post`, `edit_post`, `delete_post_route`, `restore_revision_route`) | `increment_views()` uses `self.views + 1` (race condition). Form validation/auth failures return HTTP `200` instead of `400`/`401`/`422`. `delete_post_route` flashes `"Post deleted."` even on `NotFoundError`. `restore_revision_route` swallows all exceptions silently with no error flash. `edit_post` POST errors discard the user's edited form values. | Use atomic SQL `views = views + 1`, proper status codes, accurate error flashes, and preserve submitted form data on errors. |
| M12 | Customizer & Admin Minor UX Gaps | `modules/admin/appearance.py`, `modules/admin/routes.py`, `templates/admin/*`, `static/admin/customize.js` | (1) `POST /py-admin/options-general.py` returns `405` (form works only via `/admin/settings`). (2) `edit_list()` omits `"archived"` status filter and loads all rows in memory before searching/paginating. (3) `post_edit()` lacks `excerpt`, `meta_title`, `meta_desc`, and revision history/restore. (4) `comments_list()` has no approve/unapprove/delete/submit functionality (`admin.css` lacks `.status-0` styling). (5) `admin_edit_user()` stores `admin_color_scheme`, `rich_editing`, `comment_shortcuts`, `show_admin_bar_front`, none of which take effect anywhere in the UI; `display_name` select omits first/last name combinations and can duplicate `name == nickname`. (6) `customize.js` live preview updates CSS only (logo/title/tagline/copyright/icon require Publish + reload). (7) `register.html` lacks password confirmation. (8) `themes/default/editor.html` & `themes/minimal/editor.html` omit `theme_footer` (and `default/editor.html` omits `theme_head`). (9) `admin.js` / `_indexed()` silently drop menu/widget rows past index `99`. (10) `blocks/logger.py` logs 5xx responses as `WARNING` instead of `ERROR`, reads `LOG_LEVEL`/`LOG_FILE` at import time (before `.env` if imported before `core.config`), and prints human text to stdout despite docstring claiming JSON-Lines. (11) `blocks/theme_loader.py` only clears `theme.*` and `template.*` hooks on switch; any other hook registered by `theme.py` leaks across switches. (12) `cms/content/slugs.py::unique_slug()` accepts `table=` then ignores it (`table = Post._table`). (13) `cms/content/models.py::Page.objects` is NOT scoped to `content_type="page"` (**verified** `Page.objects.count(): 8 vs Page._scoped().count(): 2`). (14) `cms/content/service.py::list_posts()` doesn't clamp `page >= 1` / `per_page >= 1`. (15) `PyModel.save()` performs 2 DB writes (INSERT then UPDATE) on every insert. | Address according to priority in Section 5. |

### Low (Hygiene, Dead Code, Stale Docstrings & Documentation Drift)

| # | Location | Finding |
| --- | --- | --- |
| L1 | `modules/posts/model.py` | Unreferenced duplicate legacy `Post` model pointing to `_table = "posts"` with outdated schema. |
| L2 | `templates/home.html`, `templates/dashboard2.html`, `templates/partials/project_card.html` | Unused by `app.py` (`dashboard2.html` is only referenced by `templates/test_includes.py`; `home.html` is unused anywhere). |
| L3 | `themes/default/assets/style.css` | Contains `body{color:red}` (created by `test_final.py` line 415 as a side effect directly inside the repo). |
| L4 | `pyserver.db-shm`, `pyserver.db-wal` | Orphaned SQLite WAL/SHM files left in repo root with no `pyserver.db`; `.gitignore` ignores `*.db` but omits `*.db-shm` and `*.db-wal`. |
| L5 | `core/router.py` (lines ~69–76) | Dead duplicate regex build discarded immediately by `regex = path; param_names.clear()`. |
| L6 | `app.py` (line ~257) | Dead line `flash = get_revisions(post.id)` inside `edit_post()`. |
| L7 | `blocks/*.py`, `cookie/*.py`, `cms/middleware.py`, `cms/content/*.py`, `cms/users/model.py`, `cms/settings/model.py` | Stale module path docstrings (`core/csrf.py`, `core/flash.py`, `core/logger.py`, `core/middleware.py`, `core/theme_loader.py`, `core/hooks.py`, `core/template_engine.py`, `modules/auth/middleware.py`, `modules/content/*`, `modules/users/model.py`, `modules/settings/model.py`). |
| L8 | `themes/default/theme.py` (line 18) | `THEME_DESCRIPTION = "The default dark theme for PyServer."` — actual theme is light (`#f3f6f4` background). |
| L9 | `README.md`, `docs/USER_MANUAL.md`, `docs/THEME_MANUAL.md` | (1) `README.md` omits `templates.test_includes`, `modules.admin.test_appearance`, and `modules.admin.test_customizer` from Tests. (2) `README.md` omits Appearance routes (`theme-install`, `customize`, `customize-preview`, `nav-menus`, `widgets`, `theme-editor`), `/content/<post_type>/<slug>`, and `/py-content/uploads/<filename>`. (3) `USER_MANUAL.md` says `venv/` is ignored and to add `.venv/`, though `.gitignore` already ignores `.venv/`. (4) `USER_MANUAL.md` omits `UPLOAD_DIR`, `MAX_UPLOAD_MB`, `MAX_THEME_ZIP_MB`, `DISALLOW_FILE_EDIT` from its `.env` table. (5) `README.md` mentions only `docs/PyServer_User_Manual_2026-10-08.docx`, while `docs/PyServer_User_Manual.docx` also sits in `docs/`. (6) `modules/api/routes.py` docstring claims `X-Session-Token` works (false). (7) `docs/USER_MANUAL.md` §15 / `README.md` omit the arbitrary-code execution nature of `theme.py` & Theme File Editor. |
| L10 | `database/orm.py`, `cms/content/models.py`, `cms/content/service.py`, `modules/admin/routes.py` | Multiple `datetime.utcnow()` calls trigger `DeprecationWarning` on Python 3.12+. |
| L11 | `blocks/flash.py` | `get_flash()` docstring claims "Read (and schedule deletion of)" and `inject_flash()` never clears the cookie; callers must remember to call `clear_flash(response)`. |
| L12 | `core/config.py` vs `blocks/logger.py` | `LOG_LEVEL`/`LOG_FILE` are read before `.env` loads if `blocks.logger` is imported prior to `core.config`. |
| L13 | `templates/admin_user.html`, `themes/default/index.html`, `themes/minimal/index.html` | Minor display edge cases: `page_message` renders literal `"None"` if `page_title` is set without it; `admin_user.html` renders `"None"` if `bio` or optional fields are `None`; `themes/default/index.html` & `minimal/index.html` display raw plain text for `post.body` (HTML-escaped, no newline formatting or sanitized rich HTML rendering). |
| L14 | `test_final.py` | Writes `themes/default/assets/style.css` directly into the repo (line 415) instead of using a temp directory. |

---

## 4. Unused / Legacy / Orphaned Files

- `modules/posts/model.py` — dead duplicate `Post` model.
- `templates/home.html` — unused legacy template.
- `templates/dashboard2.html` & `templates/partials/project_card.html` — only used by failing `templates/test_includes.py`.
- `pyserver.db-shm`, `pyserver.db-wal` — orphaned SQLite sidecar files (delete and add `*.db-shm` / `*.db-wal` to `.gitignore`).
- `themes/default/assets/style.css` — artifact created by `test_final.py`.
- `docs/PyServer_User_Manual.docx` — older duplicate manual alongside `docs/PyServer_User_Manual_2026-10-08.docx`.
- `database/py_schema.py` tables (`py_postmeta`, `py_terms`, `py_term_taxonomy`, `py_term_relationships`, `py_termmeta`, `py_commentmeta`, `py_links`) — schema exists and migrates, but have zero CRUD/UI/API functionality.

---

## 5. Recommended Remediation Order

1. **Immediate Security & Test Fixes (P0)**
   - Block unauthenticated access to draft/archived pages in `cms_page()` (`C1`).
   - Enforce `base_dir` realpath containment in `cookie/template_engine.py` (`C3`).
   - HTML-escape exception output (and gate details on debug mode) in `core/router.py` (`C4`).
   - Validate `user_url` with `clean_url()` in `admin_edit_user()` (`H9`).
   - Fix `templates/test_includes.py` so the full test suite passes (`C2`).
2. **Core Functional Alignment (P1)**
   - Fix `templates/layout.html` block name (`extra_styles` vs `extra_css`) and add shared styles (`H1`).
   - Fix `draft` visibility in `/api/posts`, `/api/posts/<slug>`, and `/posts/<slug>` (`H3`).
   - Validate pagination/settings ints and JSON body types (`H4`).
   - Fix `update_post()` slug preservation, duplicate rev `1` snapshot, and page revisioning (`H6`).
   - Separate "Save changes" from "Save draft" / "Unpublish" actions (`H7`).
   - Fix `ThemeLoader.switch()` duplicate hook registration on failed switch (`H11`).
   - Check `config.db_config()` in `app.py` before launching `InstallerRouter` (`H12`).
   - Fix dead links in `nav.html`, `admin_user.html`, and both `theme.py` files (`H2`).
   - Complete theme templates (`search.html`, footer menu, sidebar widgets, `header_text`, Dashboard/Admin nav links) (`H10`).
3. **API, Server & Role Consistency (P2)**
   - Align `modules/api/routes.py` and `core/server.py` (`do_PATCH`/`do_HEAD`/`do_OPTIONS`, `/api/health` theme, `X-Session-Token` or doc update, `publish_post` on `archived`/`draft`) (`H5`).
   - Unify `/login` and `/py-login` flows (`M3`) and decide editor access to `/py-admin` (`H8`).
   - Guard admin self-demotion/deactivation (`H9`).
   - Move `_raw_bytes` into `core/response.py` natively (`M2`), support nested theme asset paths (`M1`), and switch to `ThreadingHTTPServer` with body-size limits (`M7`).
   - Fix MySQL migration/ORM edge cases (`M6`), add anonymous CSRF (`M4`), rate limiting (`M5`), and upload/zip hardening (`M9`).
4. **Cleanup & Docs (P3)**
   - Remove/archive unused legacy files and WAL/SHM artifacts; add `*.db-shm`/`*.db-wal` to `.gitignore` (`L1`–`L4`).
   - Replace `datetime.utcnow()` with `datetime.now(timezone.utc)` (`L10`).
   - Refresh stale docstrings, `README.md`, `USER_MANUAL.md`, and `themes/default/theme.py` description (`L7`–`L9`).
   - Isolate `test_final.py`'s asset write inside a temp directory (`L14`).
