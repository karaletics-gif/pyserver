# PyServer — Development Progress & Authoritative Status

**Last Re-Audited:** 2026-12-31  
**Baseline Code Commit Audited:** `707c896` (Phase 5.2)  
**Related Docs:** [NeededToImplement.md](NeededToImplement.md) · [PROJECT_AUDIT.md](PROJECT_AUDIT.md) · [README.md](README.md) · [docs/USER_MANUAL.md](docs/USER_MANUAL.md) · [docs/THEME_MANUAL.md](docs/THEME_MANUAL.md)

> **Missing Reference Note:** `c.md` was referenced in the re-audit checklist but does not exist in this repository (`Test-Path c.md` returned `False`). No facts were invented for it.

---

## A. Project Overview

- **Current Development Stage:** Feature-complete baseline through Phase 5.2; transitioning to **production hardening, runtime wiring completion, and live-environment verification**.
- **Latest Completed Phase:** **Phase 7.2** (Frontend Admin Bar, `admin-ajax` / `admin-post` & Dashboard Widgets / Screen Options).
- **Overall Implementation Status:** PyServer implements a substantial WordPress-inspired pure-Python CMS across **177 registered HTTP routes** (`app.router._routes`, plus 5 `InstallerRouter` routes on unconfigured first run), **14 application tables at startup** (plus `sqlite_sequence` in SQLite) and **12 on-demand tables/FTS5 shadow tables** (`py_audit_log`, 5 multisite tables, and `py_posts_fts*`). It does **not** claim full 1:1 WordPress parity: several modern subsystems remain partial or future scope.
- **Current Test Status:** **41/41 suites passing** via `python scripts/run_all_tests.py` on Python `3.14.8`, SQLite `3.50.4` (`FTS5: OK`), `DB_PATH=:memory:`.
- **Known Environment / Verification Limitations:**
  - `mysql-connector-python 26.7.0` is installed, but **no live MySQL/MariaDB server** is executed in automated tests or CI.
  - `Pillow` (`PIL`), `bcrypt`, and `redis` are **not installed** in this environment (`PIL: False`, `bcrypt: False`, `redis: False`).
  - Live SMTP delivery and live external LLM provider API calls are **not executed** in automated tests (verified via `MAIL_BACKEND=memory` and pluggable transport callbacks).
  - Binary WordPress manuals (`docs/PyServer_User_Manual.docx`, `docs/PyServer_User_Manual_2026-10-08.docx`) were not diffed during this audit.

---

## B. Completed Phases (Preserved History, Re-Verified Status)

All commits below were verified in `git log` and checked against the current source tree.

| Phase | Name | Commit | Key Modules & Routes Delivered | Verification | Re-Audit Caveats / Remaining Limitations |
| --- | --- | --- | --- | --- | --- |
| **Phase 7.2** | Frontend Admin Bar, `admin-ajax` / `admin-post` & Dashboard Widgets | *(this commit)* | `app.py` (sticky `#py-front-adminbar` honoring `show_admin_bar_front`), `modules/admin/dashboard.py` (`register_dashboard_widget()`, Screen Options in `py_usermeta`, `register_ajax_action()`, `register_admin_post_action()`, optional `_wpnonce` check), `/py-admin/{admin-ajax,admin-post,screen-options}.py`, `templates/admin/index.html` + `static/admin/admin.css` (collapsible `<details>` cards, Screen Options & Help tabs), `edit_list` per-user `per_page` | `tests/smoke_phase7_admin_dx.py` & `scripts/run_all_tests.py` PASS (41/41) | Widget collapse state toggle currently uses native HTML `<details>` (persisting collapsed state via POST works via API, without JS auto-save on click). |
| **Phase 7.1** | SQL `QuerySet` Composition, Scalable `edit_list` & Revision Cap | `0b7c897` | `database/orm.py` (`Q` AND/OR/NOT, `join()`, `distinct()`, `meta_query()`, `tax_query()`), `modules/admin/routes.py` + `templates/admin/posts.html` (SQL `GROUP BY` status counts, `SUBSTR` Month/Year `m=YYYYMM` filter, `tax_query` category, `Q` OR search, SQL `LIMIT`/`OFFSET`), `app.py` + `templates/admin/post_edit.html` + `themes/{default,minimal}/editor.html` (author dropdown & reassignment guard), `core/config.py` + `cms/content/{models,service}.py` (`MAX_POST_REVISIONS` + `prune_revisions()`) | `tests/smoke_phase7_queries.py` & `scripts/run_all_tests.py` PASS (40/40) | Unfiltered `page` tree view slices hierarchy in Python; `MAX_POST_REVISIONS` defaults to `0` (unlimited) until configured; live MySQL 8 CI execution still pending remote verification. |
| **Phase 6.4** | TOTP 2FA Browser UX | `69c218d` | `modules/auth/two_factor.py` (`start_2fa_setup`, `get_pending_2fa_setup`, `confirm_2fa_setup`, `cancel_2fa_setup`, `count_backup_codes`, `reset_backup_codes`), `modules/admin/routes.py` + `templates/admin/profile.html` (pending-then-confirm enrollment, one-time backup codes, password/TOTP-guarded regenerate & disable), `templates/login.html` + `modules/auth/login_page.py` (optional `totp_code` input) | `tests/smoke_phase6_2fa_ui.py` & `scripts/run_all_tests.py` PASS (39/39) | Renders manual Base32 secret & `otpauth://` URI offline (no QR SVG/image generator bundled); live MySQL 8 CI job still awaits remote GitHub Actions execution. |
| **Phase 6.3** | Integration Wiring & REST Discovery Completion | `3be840f` | `blocks/cron.py` (`cron.publish_changesets`), `blocks/theme_loader.py` (auto `load_theme_patterns()` on activate), `blocks/html_processor.py` (`find_tag_close()`), `modules/admin/appearance.py` (comment/script/style-safe `_html_filter`), `modules/admin/menu.py` + `templates/admin/layout.html` + `static/admin/admin.css` (inline SVG sidebar icons), `app.py` (`interactivity.py` core filters surviving theme switches), `core/router.py` (`_route_specs`), `modules/api/wp_v2.py` (dynamic `/wp-json/` discovery index) | `tests/smoke_phase6_wiring.py` & `scripts/run_all_tests.py` PASS (38/38) | Full FSE `wp_template` frontend rendering remains Phase 8; live MySQL 8 CI job still awaits remote GitHub Actions execution. |
| **Phase 6.2** | Runtime Reliability & Hardening | `eaeb26f` | `blocks/logger.py` (`RotatingFileHandler`, `LOG_MAX_BYTES`/`LOG_BACKUP_COUNT`, `LOG_FORMAT=json`), `modules/auth/sessions.py` (sliding `idle_ttl` + absolute `ttl`, DB `accessed_at` read), `blocks/theme_loader.py` (tracks & removes all theme-registered hooks/filters on `switch()`), `modules/admin/appearance.py` (atomic temp-file `theme_editor` write + `theme.edited`), `blocks/audit.py` + `app.py` + `modules/auth/service.py` (role change, password reset, theme activate/edit, plugin activate/deactivate + fixed `auth.login.after` arg unpacking) | `tests/smoke_phase6_runtime.py` & `scripts/run_all_tests.py` PASS (37/37) | Streaming multipart uploads (avoiding RAM buffering before size check) remain Future Scope; live MySQL 8 CI job still awaits remote execution. |
| **Phase 6.1** | Database Reliability & Versioned Migrations | `db9d288` | `database/orm.py` (`RLock`, buffered cursor close, `errno 2006/2013/2055` reconnect outside tx, `rollback()`/`ping()`), `database/init_db.py` (`CURRENT_DB_VERSION = 2`, `register_migration()`, `run_migrations()`, v2 lookup indexes), `cms/middleware.py` (per-request `Setting.preload_autoload()`), `scripts/verify_mysql.py`, `.github/workflows/ci.yml` (`mysql:8.0` job) | `tests/smoke_phase6_db_reliability.py` & `scripts/run_all_tests.py` PASS (36/36) | Live MySQL 8 CI job & reconnect wrapper await remote GitHub Actions execution against a real MySQL server (**Needs Verification** — local env tested with SQLite + MySQL mocks). |
| **Phase 0** | Stabilize Baseline & Security Fixes | `1475c83` | `app.py`, `core/server.py`, `core/request.py`, `core/response.py`, `core/router.py`, `cookie/template_engine.py`, `blocks/csrf.py`, `blocks/middleware.py`, `blocks/theme_loader.py`, `database/orm.py`, `database/init_db.py`, `database/meta.py`, `cms/content/service.py`, `themes/{default,minimal}/search.html` | `tests/smoke_phase0.py` PASS (40/40) | `ThemeLoader.switch()` still leaks non-`theme.*`/`template.*` hooks; `theme.py` & templates run trusted Python with full `__builtins__`; `db_version` runner & MySQL pool/reconnect still open. |
| **Phase 1.1** | Roles, Capabilities & User CRUD | `fa8a731` | `modules/auth/permissions.py` (6 roles, 40+ caps, `meta_cap`), `modules/auth/passwords.py`, `modules/auth/service.py`, `/py-admin/user-new.py`, `/py-admin/users/<uid>/delete`, `/py-admin/users.py`, `/py-admin/profile.py` | `tests/smoke_phase1_roles_users.py` PASS | `$wp$2y$` bcrypt verifier activates only when `bcrypt` is installed (**not installed** here → Needs Verification). New-user invite/set-password link not yet added. |
| **Phase 1.2** | Taxonomies (Categories, Tags & Custom) | `48b0b69` | `cms/taxonomy/service.py`, `modules/admin/taxonomy.py`, `/py-admin/edit-tags.py`, `/py-admin/term.py`, `/category/<slug>`, `/tag/<slug>`, `/taxonomy/<tax>/<slug>`, `/api/taxonomies`, `/api/categories`, `/api/tags`, `/api/terms/<tax>` | `tests/smoke_phase1_taxonomies.py` PASS | Tag autocomplete UI & custom-taxonomy rewrite/column polish are optional future enhancements. |
| **Phase 1.3** | Full Content Lifecycle & Editorial Workflow | `a09b735` | `cms/content/models.py`, `cms/content/service.py`, `templates/admin/posts.html`, `templates/admin/post_edit.html`, `templates/admin/revision_diff.html`, `/posts/<slug>/{trash,restore,autosave,revisions}`, `/pages/<path:slug_path>`, `/api/pages` | `tests/smoke_phase1_lifecycle.py` PASS | No revision-count cap (`WP_POST_REVISIONS`), no client-side periodic autosave timer, no Month/Year filter or author dropdown on admin post editor, no Post Formats, `edit_list` paginates in Python after fetching all rows of a type. |
| **Phase 1.4** | Rich Content & Sanitization Pipeline | `6032636` | `cookie/sanitizer.py`, `cookie/shortcodes.py`, `cookie/formatting.py`, `POST /content/preview`, toolbar in all 3 editors | `tests/smoke_phase1_content_pipeline.py` PASS | Formatting toolbar is zero-dep classic HTML/shortcode insertion (not a visual WYSIWYG/block canvas). Smart quotes, oEmbed, and `<!--more-->`/`<!--nextpage-->` not implemented. |
| **Phase 1.5** | Mail, Outbound HTTP, Cron, Reset & Verification | `07ce2a8` | `blocks/mail.py`, `blocks/http_client.py`, `blocks/cron.py`, `/py-cron.py`, `/forgot-password`, `/reset-password`, `/account/verify-email` | `tests/smoke_phase1_infra_auth.py` PASS | Live SMTP not tested in this env. `cron.publish_changesets` is not registered in `blocks/cron.py`. |
| **Phase 1.6** | Avatars, User Meta, App Passwords & Polish | `c4650e3` | `cms/users/avatar.py`, `modules/auth/app_passwords.py`, `/api/users/me`, `/api/users/me/application-passwords`, 8 color schemes, `rich_editing`, unified `/login` hooks | `tests/smoke_phase1_user_polish.py` PASS | Frontend Admin Bar (`show_admin_bar_front`) is stored in DB but not rendered on public pages. |
| **Phase 2.1** | Comments, Threading & Moderation | `22eacec` | `cms/comments/service.py`, `POST /comments`, `/py-admin/edit-comments.py`, `templates/admin/comments.html`, `/api/comments`, `comment_shortcuts` | `tests/smoke_phase2_comments.py` PASS | Trackbacks/pingbacks intentionally not implemented (Future Scope / legacy P4). |
| **Phase 2.2** | Media Library & Image Pipeline | `24f13c6` | `cms/media/service.py`, `/py-content/uploads/<path:relpath>`, `/py-admin/upload.py`, `/py-admin/media-picker.json`, `/api/media`, `templates/admin/{upload,media_edit}.html` | `tests/smoke_phase2_media.py` PASS | `Pillow` not installed (no resize/crop/rotate/WebP generation verified here). No AVIF conversion, no streaming multipart upload before RAM read, no attachment pages. |
| **Phase 2.3** | Rewrites, Permalinks, Feeds, Sitemaps & SEO | `57f28d8` | `cms/routing/rewrites.py`, `cms/feeds.py`, `cms/sitemaps.py`, `cms/seo.py`, `/feed/*`, `/wp-sitemap.xml`, `/robots.txt`, author/date archives, `?p=<id>`, `_wp_old_slug` `301` | `tests/smoke_phase2_discovery.py` PASS | Full 14-type theme template hierarchy files (`single.html`, `page.html`, `archive.html`, `404.html`) are not shipped in `themes/default/` or `themes/minimal/` (both fall back to `index.html`). |
| **Phase 2.4** | All 7 Settings Screens, Settings API & Enqueue | `552745f` | `modules/admin/settings.py`, `templates/admin/options_page.html`, `cms/settings/model.py` (`preload_autoload`), `cookie/enqueue.py`, static front/posts page routing | `tests/smoke_phase2_settings_enqueue.py` PASS | `Setting.preload_autoload()` exists and is tested, **but is never called automatically per request** in `app.py` / `AuthMiddleware`. |
| **Phase 2.5** | DB Sessions, Action Nonces, Rate Limit & `SECRET_KEY` | `0636a0d` | `modules/auth/sessions.py` (`use_db(True)`), `blocks/nonces.py`, `blocks/rate_limit.py`, `blocks/flash.py` (`Secure` parity) | `tests/smoke_phase2_security_sessions.py` PASS | `SessionStore` docstring describes idle TTL / updates `_accessed`, while `_reap()`/`get()` expire strictly on creation time `_created`. |
| **Phase 3.1** | Plugin System, `mu-plugins/`, Drop-Ins & Recovery Mode | `ef4f0b9` | `blocks/plugin_loader.py`, `modules/admin/plugins.py`, `/py-admin/{plugins,plugin-install,plugin-editor}.py`, `/api/plugins`, `DISALLOW_FILE_MODS` | `tests/smoke_phase3_plugins.py` PASS | `mu-plugins/` and `dropins/object-cache.py` load at runtime; **`db.py`, `advanced-cache.py`, `maintenance.py`, and `fatal-error-handler.py` are discovery-only**. |
| **Phase 3.2** | `/wp-json/` Discovery, `/wp/v2/*` Proxy, Batch & CORS | `d674db5` | `modules/api/wp_v2.py`, `/wp-json/`, `/wp-json/wp/v2/*`, `/api/{types,statuses,users,themes,menus,menu-locations,sidebars,widgets,batch/v1}`, `APICORSMiddleware` | `tests/smoke_phase3_rest_v2.py` PASS | `/wp-json/` discovery index (`_discovery()`) does **not** advertise Phase 4 routes (`/blocks`, `/templates`, `/global-styles`, `/font-families`, `/abilities`, `/connectors`, `/icons`, `/commands`, `/notes`). |
| **Phase 3.3** | Site Health, WXR 1.2 Export/Import & GDPR | `fe4ae46` | `modules/admin/tools_services.py`, `modules/admin/tools.py`, `templates/admin/{tools,tools_pages}.html`, `/py-admin/{site-health,export,import,export-personal-data,erase-personal-data}.py`, `/wp-json/wp-site-health/v1/tests`, `core/request.py` fix | `tests/smoke_phase3_tools.py` PASS | WXR import skips attachments/download and RSS/CSV importers; GDPR export is immediate JSON (no `user_request` email-confirmation queue). |
| **Phase 3.4** | Object Cache, Transients, `ETag`/`304`/Gzip & FTS5 | `ff69b02` | `blocks/cache.py`, `blocks/cron.py` (`cron.purge_transients`), `blocks/middleware.py` (`ETag`/`304`/gzip), `cms/search.py` (SQLite FTS5 + `LIKE` fallback), `themes/{default,minimal}/search.html` | `tests/smoke_phase3_cache_search.py` PASS | External Redis drop-in & MySQL `FULLTEXT` are not tested/implemented; `advanced-cache.py` page cache not loaded. `ETag` intentionally skips `Set-Cookie`/authenticated/`no-store` responses. |
| **Phase 3.5** | Customizer Changesets, Nested Menus, Widgets & Preview | `ca1c03b` | `modules/admin/widgets_catalog.py` (11 widgets), `modules/admin/customizer.py` (changesets), `modules/admin/appearance.py`, `blocks/theme_loader.py` (`render_theme`), `templates/admin/{customize,menus,widgets,themes}.html` | `tests/smoke_phase3_appearance.py` PASS | `publish_due_changesets()` is **not** scheduled in `blocks/cron.py`. `customize.js` still live-updates CSS only (no selective refresh for title/tagline/menus/widgets). Menu/widget form parser caps at `MAX_ITEMS = 100`. |
| **Phase 3.6** | `pywp` CLI, i18n/RTL/`zoneinfo`, 2FA, Audit Log, CSP & A11y | `b9a1470` | `pywp.py`, `blocks/i18n.py`, `modules/auth/two_factor.py`, `blocks/audit.py`, `/py-admin/audit-log.py`, `CSP_POLICY`, `static/admin/admin.css` & `templates/admin/layout.html` a11y/RTL | `tests/smoke_phase3_ops_i18n_sec.py` PASS | **2FA has no profile enable/disable UI and no `totp_code` input on login HTML forms.** **i18n `__(...)` is not wrapped around admin/theme strings**, and General Settings/Profile lack a locale selector. `pywp db backup/restore` supports SQLite only. |
| **Phase 4.1** | Block Grammar, Registry (23 Core Blocks) & Patterns | `ad1a11f` | `blocks/registry.py`, `cookie/formatting.py`, `/api/blocks`, `/api/block-types`, `/api/block-patterns/*` | `tests/smoke_phase4_blocks.py` PASS | **`load_theme_patterns()` is never called automatically** on theme activation. No visual JS block canvas editor exists yet. |
| **Phase 4.2** | `theme.json`, Global Styles, Site Editor & Font Library | `565bd5b` | `blocks/global_styles.py`, `modules/admin/site_editor.py`, `templates/admin/site_editor.html`, `/api/{templates,template-parts,global-styles,font-families}` | `tests/smoke_phase4_fse_fonts.py` PASS | **`wp_template` / `wp_template_part` DB records are NOT rendered on public routes** (themes still render `.html` files). `styles/*.json` variations are counted/listed but have no UI "Apply" button. |
| **Phase 4.3** | HTML API, Interactivity, Bindings, Icons, Notes, Palette, `/random/` | `1a7c953` | `blocks/html_processor.py`, `blocks/interactivity.py`, `blocks/icons.py`, `blocks/notes.py`, `/api/{icons,commands,posts/<id>/notes}`, `Ctrl+K` modal in `layout.html`, `/random/` | `tests/smoke_phase4_modern_apis.py` PASS | **`render_import_map()`, `render_interactivity_state()`, and `process_interactivity_directives()` are NOT called in `app.py`/`appearance.py`.** `HTMLTagProcessor` is unused in `appearance.py::_html_filter`. `blocks/icons.py` is unused in `modules/admin/menu.py`. `blocks/notes.py` has no editor sidebar UI. |
| **Phase 4.4** | Abilities API, MCP Export & AI Client / Connectors | `b2e7d40` | `blocks/abilities.py`, `blocks/ai_client.py`, `modules/admin/connectors.py`, `templates/admin/connectors.html`, `/wp-json/wp-abilities/v1/*`, `/api/connectors` | `tests/smoke_phase4_abilities_ai.py` PASS | No live LLM API calls tested; no MCP JSON-RPC transport server (schema export endpoint only); no admin UI listing registered abilities. |
| **Phase 5.1** | Multisite Foundation, Links Manager & XML-RPC | `3c49f36` | `cms/multisite.py`, `modules/admin/network_links.py`, `templates/admin/links.html`, `/py-admin/network/sites.py`, `/py-admin/link-manager.py`, `/api/links`, `modules/api/xmlrpc.py` (`/xmlrpc.php`) | `tests/smoke_phase5_network_legacy.py` PASS | **`resolve_site()` is NOT wired into middleware**; DB tables are **not** prefixed per `blog_id`; no distinct `super_admin` role. XML-RPC is intentionally disabled by default (`ENABLE_XMLRPC=false`). |
| **Phase 5.2** | Repo Hygiene, Test Isolation, CI & README | `707c896` | `test_final.py` (`try`/`finally` backup), `scripts/run_all_tests.py`, `.github/workflows/ci.yml`, `README.md`; deleted `modules/posts/model.py` & `templates/home.html` | `python scripts/run_all_tests.py` PASS (35/35) | CI covers Python 3.11 & 3.12 on SQLite `:memory:` only (no live MySQL/MariaDB job yet). |

---

## C. Current Project Health

### Test Suite Results (Re-Verified 2027-01-01)
- **Baseline Audit Command:** `python scripts/run_all_tests.py`
- **Result:** **41/41 suites passed** (`exit 0`, ~82s on Windows, Python `3.14.8`, `DB_PATH=:memory:`).
- **Working Tree Cleanliness:** Verified `themes/default/assets/style.css` is no longer dirtied by `test_final.py`.

### CI Status & Supported Python Versions
- **Workflow:** `.github/workflows/ci.yml` runs `python scripts/run_all_tests.py` on push/PR to `main` (Python `3.11`/`3.12`, SQLite `:memory:`) plus a `mysql:8.0` service job running `scripts/verify_mysql.py` (Python `3.12`).
- **Gap:** Python `3.13`/`3.14` (local dev version) is not in the matrix, and remote GitHub Actions run status for the new MySQL job has not yet been inspected here (**Needs Verification**).

### Database Compatibility Status
- **SQLite (`:memory:` / dev file):** Verified (`3.50.4`, FTS5 compiled and active).
- **MySQL / MariaDB:** `mysql-connector-python 26.7.0` is installed and literal-safe SQL translation + installer unit tests pass against mocks, **but live MySQL/MariaDB integration has NOT been verified in this environment**.
- **ORM Status:** `_MySQLConnection` now uses `RLock` thread serialization, eager buffered cursor closing (when `with_rows` is explicitly boolean), and single reconnect retry on disconnect `errno 2006/2013/2055` outside active transactions; `init_db.py` tracks `py_options.db_version` (`CURRENT_DB_VERSION = 2`) with v2 lookup indexes; `QuerySet` now supports composable `Q` (`AND`/`OR`/`NOT`), `join()`, `distinct()`, `meta_query()`, and `tax_query()` (Phase 7.1). Remaining minor item: eliminating the 2-write insert in `PyModel.save()`.

### Security Status
- **Implemented & Verified:** Path traversal guards (templates, uploads, plugin/theme editors, zip installers), escaped/DEBUG-gated `500` errors, hardening headers + conditional `HSTS` + optional `CSP_POLICY`, double-submit CSRF (`pycsrf`), action-scoped HMAC nonces, auto-persisted `SECRET_KEY`, DB-backed hashed sessions (`token_hash`), sliding-window login/reset/comment throttling, KSES HTML sanitizer, XXE DTD/ENTITY guards (WXR & XML-RPC), SSRF-guarded outbound HTTP client, authenticated HMAC-CTR+MAC encryption for AI Connector keys, Recovery Mode plugin crash isolation, Security Audit Log (`py_audit_log`), and optional TOTP 2FA hook.
- **Residual Risks:**
  1. `theme.py` and `TemplateEngine` execute Python with full `__builtins__` (**trusted-code model**, not sandboxed).
  2. `core/request.py` buffers multipart bodies in memory up to `MAX_BODY_MB` before upload checks.

### Known Bugs & Minor Misalignments
1. *(Resolved in Phase 6.3)* `modules/api/wp_v2.py::_discovery()` now dynamically populates Phase 4 and direct `/wp-json/*` routes from `router._route_specs`.
2. *(Resolved in Phase 6.2)* `blocks/theme_loader.py::switch()` now removes all hooks/filters registered during `theme.py` execution.
3. *(Resolved in Phase 6.2)* `modules/auth/sessions.py` now enforces both sliding `idle_ttl` and absolute `ttl` consistently.
4. `themes/default/editor.html` and `themes/minimal/editor.html` lack `theme_footer` (and `default/editor.html` lacks `theme_head`).
5. *(Resolved in Phase 7.2)* Dashboard cards are now collapsible and extensible via `register_dashboard_widget()` with per-user Screen Options (`py_usermeta`).
6. `templates/admin_user.html` remains as an older standalone user editor route (`app.py:1334`) alongside `/py-admin/profile.py`; `templates/partials/project_card.html` and `docs/PyServer_User_Manual.docx` remain unreferenced duplicates.

### Technical Debt
- Remaining unwired runtime features: FSE frontend `wp_template` resolution (Phase 8) and Multisite `resolve_site()` middleware (Phase 10 / optional).
- `modules/admin/appearance.py::_indexed()` hard-caps menu/widget rows at `MAX_ITEMS = 100`.
- Stale module-path docstrings in several legacy-migrated files (`cms/content/slugs.py`, `cms/settings/model.py`, `cms/users/model.py`).

### Deployment Readiness
- **Suitable now for:** Local development, internal prototypes, and trusted single-admin deployments behind a TLS reverse proxy (Apache `.htaccess` / Nginx) with Gunicorn/Waitress (`app.wsgi_app`), strong `SECRET_KEY`, `DEBUG=false`, `DISALLOW_FILE_EDIT=true`, `DISALLOW_FILE_MODS=true`, and `ENABLE_XMLRPC=false`.
- **Not yet validated for:** High-traffic multi-worker production on MySQL/MariaDB without completing **Phase 6** (MySQL connection locking/reconnect + live CI testing, `db_version` migrations, log rotation, and `preload_autoload()` per-request hook).

---

## D. Completed Feature Inventory (Summary by Domain)

See [NeededToImplement.md §1](NeededToImplement.md#section-1-completed-functionality) for the full 61-item verified **Completed** table and [§2](NeededToImplement.md#section-2-completed-with-limitations) for all 26 **Completed with Limitations** entries:

- **Core HTTP, Server & Infrastructure:** Threaded server, `PATCH`/`HEAD`/`OPTIONS`, `413` body cap, WSGI adapter, native binary responses, router regex/path wildcards, Mail API, SSRF-guarded HTTP client, DB-backed Cron scheduler.
- **Auth, Roles & Security:** 6 roles + 40+ caps + `meta_cap`, User CRUD/bulk/reassign, self-service profile, password reset, email verification, Gravatar, User Meta UI, Application Passwords, DB-backed hashed sessions, HMAC nonces, auto-persisted `SECRET_KEY`, rate limiting, Audit Log, hardening headers + optional `CSP_POLICY`.
- **Content, Taxonomies & Comments:** Full statuses, trash + 30-day cron purge, password gate, sticky posts, hierarchical pages, Featured Image, Custom Fields, autosaves, revision diff, preview, Taxonomies + Term Meta + converter, KSES sanitizer, Shortcode API (6 built-in), `wpautop`/`the_content` pipeline, Comments + threading + moderation + spam rules + shortcuts, `/random/`.
- **Discovery, Media, Cache & Settings:** Rewrite API + permalinks + `_wp_old_slug` `301` + `?p=<id>`, RSS/Atom/RDF/comment feeds, XML sitemaps, `robots.txt`, SEO/OpenGraph, Media library + magic-byte validation + pure-Python dimension sniffing + picker modal, all 7 classic Settings screens + Settings API + Enqueue API, Object Cache + Transients + daily GC, weak `ETag`/`304` + optional gzip, SQLite FTS5 / `LIKE` search.
- **Extensibility, Tools & Legacy:** `PluginLoader` + `mu-plugins/` + Recovery Mode + ZIP installer + Plugin Editor + `DISALLOW_FILE_MODS`, Site Health + `/wp-site-health/v1/tests`, GDPR anonymize/erase, Customizer changesets + live inactive-theme preview + 11 classic widgets, Link Manager UI/API, disabled-by-default XML-RPC, unified test runner + CI workflow.

---

## E. Remaining Work

All genuinely open work is tracked in [NeededToImplement.md](NeededToImplement.md):
- **Completed with Limitations (26 items):** [NeededToImplement.md §2](NeededToImplement.md#section-2-completed-with-limitations)
- **Partially Implemented / Needs Verification (6 items; 0 Pending):** [NeededToImplement.md §3](NeededToImplement.md#section-3-pending-implementation)
- **Future Scope (18 optional items):** [NeededToImplement.md §4](NeededToImplement.md#section-4-future-scope)

---

## F. Next Recommended Phase

**Phase 7.3 — i18n Locale Selector & Core Admin UI Wrapping:**
1. Add `locale` dropdown to General Settings & Profile (honoring per-user locale override in `blocks/i18n.py`).
2. Wrap core admin navigation labels (`modules/admin/menu.py`) and common Dashboard/Settings headings in `__(...)`, expanding starter `es_ES`/`ar` catalogs.
3. Add `tests/smoke_phase7_i18n.py` verifying `locale=es_ES` visibly translates admin sidebar/headings and `locale=ar` switches `dir="rtl"`.

*(Followed by **Phase 8** — Visual JS Block Editor, Editorial Notes Sidebar UI & FSE `wp_template` frontend rendering.)*
