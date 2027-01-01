# Needed To Implement — PyServer Feature Gap Analysis & Roadmap

**Last Re-Audited:** 2026-12-31 (post-Phase 5.2, commit `707c896`)  
**Target Reference:** WordPress Core (7.2 "Vince" line & classic WordPress subsystems)  
**Companion Docs:** [PROGRESS.md](PROGRESS.md) · [PROJECT_AUDIT.md](PROJECT_AUDIT.md) · [README.md](README.md) · [docs/USER_MANUAL.md](docs/USER_MANUAL.md)

> **Audit Scope Note:** This document reflects direct inspection of the PyServer repository, `python scripts/run_all_tests.py` (`49/49` passing on Python `3.14.8`, SQLite `3.50.4` `:memory:` with `FTS5: OK`), GitHub Actions run `53078589006` (`2870c3f`: `test (3.11)`, `test (3.12)`, and `mysql:8.0` all `success`), and isolated verification of `Pillow 13.0.0`, `bcrypt 5.1.0`, and `redis 8.2.1` client contract. `c.md` is not present in the workspace. Live `docker compose up --build` (Docker Desktop daemon stopped), live Redis TCP, live SMTP, live LLM APIs, and live MySQL concurrency/disconnect-drop stress remain unexecuted in this environment.

## Status Definitions

| Status | Meaning |
| --- | --- |
| **Completed** | Implemented, integrated into runtime paths, and verified by automated tests or direct functional checks. |
| **Completed with Limitations** | Core functionality works and is tested, but concrete, documented restrictions or unwired edges remain. |
| **Partially Implemented** | Real code exists (often tested in isolation), but important requirements or runtime integrations are incomplete. |
| **Pending** | Planned or required functionality that has not yet been implemented. |
| **Needs Verification** | Implementation exists, but required runtime dependencies/services are absent in this environment. |
| **Future Scope** | Optional enhancements or advanced capabilities intentionally deferred past core product stability. |

---

## Audit Count Summary (112 Distinct Tracked Features)

| Bucket | Count |
| --- | --- |
| **Completed** (§1) | **74** |
| **Completed with Limitations** (§2) | **26** |
| **Partially Implemented** (§3) | **1** |
| **Pending** (§3) | **0** |
| **Needs Verification** (§3) | **1** |
| **Future Scope** (§4) | **10** |
| **Total Audited** | **112** |

*(Section 3 holds **2** active non-future items: 1 Partially Implemented + 0 Pending + 1 Needs Verification.)*

---

## Section 1: Completed Functionality

*(74 features — implemented, integrated, and verified via the 49-suite test runner, live CI, and optional-extra checks.)*

### Core CMS, HTTP & Infrastructure (12)
1. **Threaded HTTP Server & HTTP Methods** — `ThreadingHTTPServer`, `do_PATCH`, `do_HEAD`, `do_OPTIONS`, `Content-Length` validation, `413` `MAX_BODY_MB` cap, PEP 3333 WSGI adapter `app.wsgi_app` ([core/server.py](core/server.py), `tests/smoke_phase0.py`).
2. **Request / Response & Router Core** — Native `Response.bytes`/`raw_bytes`, escaped `Response.not_found`, `304`/`413`/`429`/`503`, case-insensitive `Request.header()`, `Request.form_list()`, `core/request.py` multipart fix, `<path:name>` wildcard & `router.regex()`/`set_fallback()` ([core/request.py](core/request.py), [core/response.py](core/response.py), [core/router.py](core/router.py)).
3. **Maintenance Mode (`503`)** — `_MaintenanceMiddleware` returns `503` + `Retry-After` to non-admins with bypass prefixes for login/reset/cron/health ([app.py](app.py), `tests/smoke_phase0.py`).
4. **Unified Metadata API** — `get_meta`, `add_meta`, `update_meta`, `delete_meta` across `py_postmeta`, `py_usermeta`, `py_commentmeta`, `py_termmeta` ([database/meta.py](database/meta.py), `tests/smoke_phase0.py`).
5. **ORM Safety & Nested Transactions** — Identifier validation (`_check_ident`), literal-safe MySQL `?`/`"` translator, `QuerySet.first()` single query, `in=[]` → `1 = 0`, `OFFSET` on `values()`, thread-local nested `transaction()` context manager ([database/orm.py](database/orm.py), `modules/test_orm.py`).
6. **DB-Backed Cron Scheduler** — `py_options.cron`, `doing_cron` lease, thread lock, `cron.publish_scheduled`, 30-day `cron.purge_trash`, daily `cron.purge_transients`, daemon thread (`DISABLE_PY_CRON`), `CRON_SECRET`-guarded `/py-cron.py` ([blocks/cron.py](blocks/cron.py), `tests/smoke_phase1_infra_auth.py`).
7. **Outbound HTTP Client (SSRF-Guarded)** — `remote_get`/`remote_post`, TLS verification, blocks private/loopback/link-local/mapped-IPv6, redirect re-validation, `max_bytes` cap ([blocks/http_client.py](blocks/http_client.py), `tests/smoke_phase1_infra_auth.py`).
8. **Declarative Settings API & All 7 Classic Settings Screens** — General, Writing, Reading, Discussion, Media, Permalinks, Privacy + static front/posts page routing ([modules/admin/settings.py](modules/admin/settings.py), `tests/smoke_phase2_settings_enqueue.py`).
9. **Script & Style Enqueue API** — Dependency topological sort, cycle guard, `?ver=` cache busting, head/footer placement, inline styles/scripts hooked to `theme.head`/`theme.footer` ([cookie/enqueue.py](cookie/enqueue.py), `tests/smoke_phase2_settings_enqueue.py`).

### Authentication & Authorization (8)
10. **6 Roles & 40+ Granular Capabilities + `meta_cap` Ownership** — `admin`, `editor`, `author`, `contributor`, `subscriber`, `member`, `register_role()`/`remove_role()`, enforced across web, admin & API ([modules/auth/permissions.py](modules/auth/permissions.py), `tests/smoke_phase1_roles_users.py`).
11. **Admin User CRUD, Search, Bulk Actions & Self-Lockout Guards** — `/py-admin/user-new.py`, `/py-admin/users/<uid>/delete` w/ reassign or cascade delete, search/sort/pagination/bulk actions ([modules/admin/routes.py](modules/admin/routes.py), `tests/smoke_phase1_roles_users.py`).
12. **Self-Service Profile & "Log Out Everywhere Else"** — `/py-admin/profile.py` for all roles, `SessionStore.delete_for_user(exclude_token=...)` (`tests/smoke_phase1_roles_users.py`).
13. **Unified Username/Email Login & Membership Toggle** — `/login` & `/py-login` share hooks and safe `?next=`; `users_can_register` & `default_role` enforced ([app.py](app.py), `tests/smoke_phase1_user_polish.py`).
14. **Forgot / Reset Password & Email Change Verification** — Anti-enumeration `/forgot-password`, SHA-256 single-use expiring tokens, session revocation on reset, `/account/verify-email` ([modules/auth/service.py](modules/auth/service.py), `tests/smoke_phase1_infra_auth.py`).
15. **Gravatar Avatars & Custom User Meta UI** — SHA-256 Gravatar helper + lazy `<img>` + non-`_` `py_usermeta` add/delete UI ([cms/users/avatar.py](cms/users/avatar.py), `tests/smoke_phase1_user_polish.py`).
16. **Application Passwords & CSRF-Exempt Basic Auth** — Salted SHA-256 in `_application_passwords`, `last_used`/`last_ip`, profile UI & `/api/users/me/application-passwords` ([modules/auth/app_passwords.py](modules/auth/app_passwords.py), `tests/smoke_phase1_user_polish.py`).
17. **Admin Color Schemes (8 Palettes) & `rich_editing` Toggle** — Enforced across `/py-admin` and all 3 editors (`tests/smoke_phase1_user_polish.py`).

### Content Management, Taxonomies & Comments (9)
18. **Full Post/Page Statuses & Trash Lifecycle** — `draft`, `published`, `pending`, `private`, `future`, `trash`, `archived`, `auto-draft`, `inherit`, soft-delete/restore/empty + 30-day cron purge ([cms/content/service.py](cms/content/service.py), `tests/smoke_phase1_lifecycle.py`).
19. **Password-Protected Content & Sticky Posts** — HMAC `pypw_<id>` cookie gate (`401`/`403` + editor bypass), pinned sticky posts with `[Pinned]` badge (`tests/smoke_phase1_lifecycle.py`).
20. **Hierarchical Pages, Featured Image & Custom Fields UI** — `post_parent` w/ cycle guard, `/pages/<path:slug_path>`, `_wp_page_template` fallback, `_thumbnail_id`, `py_postmeta` panel (`tests/smoke_phase1_lifecycle.py`).
21. **Slug Preservation, Revision Diff & `?preview=true`** — Preserves published slug on title edit, clean rev bumping (fixed duplicate rev-1), unified diff viewer (`GET /posts/<slug>/revisions`), preview skips view increment (`tests/smoke_phase1_lifecycle.py`).
22. **Taxonomies, Term Meta & Converter** — Hierarchical `category`, flat `post_tag`, custom `register_taxonomy()`, count sync, Categories↔Tags converter, admin UI, archives & REST ([cms/taxonomy/service.py](cms/taxonomy/service.py), `tests/smoke_phase1_taxonomies.py`).
23. **KSES HTML Sanitizer** — `post`/`comment` allowlist profiles, obfuscated URL defense, `rel="noopener noreferrer"`, `unfiltered_html` bypass ([cookie/sanitizer.py](cookie/sanitizer.py), `tests/smoke_phase1_content_pipeline.py`).
24. **Shortcode API & `wpautop` / `the_content` Pipeline** — 6 built-in shortcodes, escaping, `<pre>` protection, `render_content()`, `render_excerpt()`, `POST /content/preview` ([cookie/shortcodes.py](cookie/shortcodes.py), [cookie/formatting.py](cookie/formatting.py)).
25. **Comments, Threading, Moderation Queue & Anti-Spam** — Public `POST /comments`, threaded replies, moderation tabs/bulk/empty, disallowed/moderation keys, link cap, honeypot, rate limit, email alerts, `comment_shortcuts`, Comment Meta, `/api/comments` ([cms/comments/service.py](cms/comments/service.py), `tests/smoke_phase2_comments.py`).
26. **Random Content Redirect (`/random/`)** — `?type=`, `?category=`, `?tag=`, `random.candidates` filter ([app.py](app.py), `tests/smoke_phase4_modern_apis.py`).

### Discovery, Media, Cache & Performance (7)
27. **Rewrite API, Permalinks, `_wp_old_slug` `301` & `?p=<id>` Shortlink** — Configurable presets & custom patterns ([cms/routing/rewrites.py](cms/routing/rewrites.py), `tests/smoke_phase2_discovery.py`).
28. **RSS 2.0, Atom 1.0, RDF 1.0 & Comment Feeds** — Pure-stdlib XML honoring `posts_per_rss`/`rss_use_excerpt` ([cms/feeds.py](cms/feeds.py), `tests/smoke_phase2_discovery.py`).
29. **XML Sitemaps, `robots.txt`, Author/Date Archives & Pretty Pagination** — `/wp-sitemap.xml` index + paginated sub-sitemaps, `blog_public=0` suppression ([cms/sitemaps.py](cms/sitemaps.py), `tests/smoke_phase2_discovery.py`).
30. **SEO / OpenGraph / Twitter / Discovery Tags** — Canonical, shortlink, `og:*`, `twitter:*`, `robots`, feed `<link rel="alternate">` ([cms/seo.py](cms/seo.py), `tests/smoke_phase2_discovery.py`).
31. **Media Library Metadata, Magic-Byte Validation & Picker Modal** — `YYYY/MM` folders, atomic writes, PNG/GIF/JPEG/WebP dimension sniffing, Grid/List/Filter/Bulk Delete, `/py-content/uploads/<path:relpath>`, `/py-admin/media-picker.json`, `/api/media` ([cms/media/service.py](cms/media/service.py), `tests/smoke_phase2_media.py`).
32. **Transients API & Daily Cron GC** — `_transient_*` (`autoload="no"`), object cache mirror, `cron.purge_transients` ([blocks/cache.py](blocks/cache.py), `tests/smoke_phase3_cache_search.py`).
33. **HTTP Weak `ETag` / `304` & Optional Gzip Compression** — Skips `Set-Cookie`/authenticated/`no-store`, `ENABLE_GZIP`, `Vary: Accept-Encoding` ([blocks/middleware.py](blocks/middleware.py), `tests/smoke_phase3_cache_search.py`).

### Themes, Plugins, Tools, Security & APIs (12)
34. **Theme Loader, Child Themes & Delete Guard** — ZIP byte-count cap, context manager, nested assets, inactive parent-of-child delete guard, live inactive-theme preview via `render_theme()` ([blocks/theme_loader.py](blocks/theme_loader.py), `modules/admin/test_appearance.py`).
35. **Built-in Classic Widget Catalog (11 Widgets)** — `text`, `html`, `search`, `recent_posts`, `recent_comments`, `archives`, `categories`, `tag_cloud`, `calendar`, `nav_menu`, `image` ([modules/admin/widgets_catalog.py](modules/admin/widgets_catalog.py), `tests/smoke_phase3_appearance.py`).
36. **Nested Menus & Quick Add Picker** — `id`/`parent`/`order`, cycle-safe `build_menu_tree()`, `<ul class="sub-menu">` rendering, Quick Add for Pages/Posts/Categories (`tests/smoke_phase3_appearance.py`).
37. **Plugin System, `mu-plugins/`, Recovery Mode & `DISALLOW_FILE_MODS`** — AST metadata, lifecycle hooks, `uninstall.py`, dependency checks, crash isolation + email, safe ZIP installer, Plugin Editor, `/api/plugins` ([blocks/plugin_loader.py](blocks/plugin_loader.py), `tests/smoke_phase3_plugins.py`).
38. **Site Health UI & REST API** — `/py-admin/site-health.py`, `/api/site-health`, `/wp-json/wp-site-health/v1/tests` ([modules/admin/tools_services.py](modules/admin/tools_services.py), `tests/smoke_phase3_tools.py`).
39. **GDPR Personal Data Anonymization/Erasure & Tools Hub** — `/py-admin/erase-personal-data.py`, `privacy.erase_personal_data` hook, 4-card Tools hub & 6+ submenus (`tests/smoke_phase3_tools.py`).
40. **Core Security Hardening & Audit Log** — Template realpath containment, escaped/DEBUG-gated `500`, hardening headers + optional `CSP_POLICY`, `pycsrf`, HMAC nonces, auto-persisted `SECRET_KEY`, rate limiting, `py_audit_log` + `/py-admin/audit-log.py` ([blocks/audit.py](blocks/audit.py), `tests/smoke_phase2_security_sessions.py`, `tests/smoke_phase3_ops_i18n_sec.py`).
41. **Command Palette (`Ctrl+K` / `Cmd+K`)** — Capability-filtered `GET /api/commands` + zero-dep modal in admin layout ([templates/admin/layout.html](templates/admin/layout.html), `tests/smoke_phase4_modern_apis.py`).
42. **Block Bindings API** — `core/post-meta` (non-`_`) and `core/site-option` allowlist wired into `blocks/registry.py::render_block()` ([blocks/interactivity.py](blocks/interactivity.py), `tests/smoke_phase4_modern_apis.py`).
43. **CORS Middleware & `/api/batch/v1`** — `APICORSMiddleware` (`CORS_ORIGINS`, `OPTIONS` `204`), 25 sub-request cap, path/recursion guards ([modules/api/wp_v2.py](modules/api/wp_v2.py), `tests/smoke_phase3_rest_v2.py`).
44. **Link Manager (`py_links`) & Disabled-by-Default XML-RPC** — `/py-admin/link-manager.py`, `/api/links`, `/xmlrpc.php` (`ENABLE_XMLRPC=false` → `403`, XXE-guarded when enabled) ([modules/admin/network_links.py](modules/admin/network_links.py), [modules/api/xmlrpc.py](modules/api/xmlrpc.py)).
45. **Test Isolation, Unified Runner & SQLite CI Workflow** — `test_final.py` backup/restore, deleted `modules/posts/model.py` & `templates/home.html`, `scripts/run_all_tests.py` (49 suites), `.github/workflows/ci.yml` (Python 3.11 & 3.12).
46. **Per-Request `autoload` Options Preload** — `AuthMiddleware.dispatch()` warms `Setting.preload_autoload()` once per request to avoid N+1 `py_options` reads and clears cache on DB switch ([cms/middleware.py](cms/middleware.py), [database/init_db.py](database/init_db.py), `tests/smoke_phase6_db_reliability.py`).
47. **Versioned DB Migrations (`db_version`)** — `CURRENT_DB_VERSION = 2`, `register_migration()`, `run_migrations()`, idempotent skip on reboot, and core lookup indexes (`idx_py_posts_status_type`, `idx_py_comments_post_app`, `idx_py_options_autoload`) ([database/init_db.py](database/init_db.py), `tests/smoke_phase6_db_reliability.py`).
48. **Rotating JSON-Lines Logger & Optional JSON Stdout** — Thread-safe `RotatingFileHandler` (`LOG_MAX_BYTES`, `LOG_BACKUP_COUNT`) + `LOG_FORMAT=json` stdout mode ([blocks/logger.py](blocks/logger.py), `tests/smoke_phase6_runtime.py`).
49. **Full Theme Hook Isolation on Switch** — `ThemeLoader._execute_functions()` tracks all newly registered hooks/filters (including non-`theme.*`) and `switch()` removes/restores them cleanly ([blocks/theme_loader.py](blocks/theme_loader.py), `tests/smoke_phase6_runtime.py`).
50. **Atomic `theme_editor` Writes** — Writes via temp file + `os.replace()` with cleanup on error, preventing truncated active theme files ([modules/admin/appearance.py](modules/admin/appearance.py), `tests/smoke_phase6_runtime.py`).
51. **Cron Wiring for Scheduled Changesets** — `cron.publish_changesets` registered in `blocks/cron.py` and scheduled minutely via `ensure_default_events()` to call `publish_due_changesets()` ([blocks/cron.py](blocks/cron.py), `tests/smoke_phase6_wiring.py`).
52. **Safe Tag-Aware HTML Injection (`find_tag_close`)** — `appearance._html_filter` skips HTML comments, `<script>`, and `<style>` blocks when locating `</head>`/`</body>` ([blocks/html_processor.py](blocks/html_processor.py), [modules/admin/appearance.py](modules/admin/appearance.py), `tests/smoke_phase6_wiring.py`).
53. **Accessible Admin Sidebar SVG Icons** — `build_menu()` resolves inline `aria-hidden="true"` SVGs from `blocks/icons.py` rendered in [templates/admin/layout.html](templates/admin/layout.html) with Unicode fallback ([modules/admin/menu.py](modules/admin/menu.py), [static/admin/admin.css](static/admin/admin.css), `tests/smoke_phase6_wiring.py`).
54. **Interactivity API & Import Map Core Filters** — `render_import_map()`, `render_interactivity_state()`, and `process_interactivity_directives()` registered via `loader.add_core_filter()` in `app.py` so they survive `ThemeLoader.switch()` ([app.py](app.py), [blocks/interactivity.py](blocks/interactivity.py), `tests/smoke_phase6_wiring.py`).
55. **Dynamic `/wp-json/` Discovery Index** — `Router._route_specs` feeds `_discovery()` so Phase 4 and direct `/wp-json/*` routes & namespaces stay automatically advertised ([core/router.py](core/router.py), [modules/api/wp_v2.py](modules/api/wp_v2.py), `tests/smoke_phase6_wiring.py`).
56. **TOTP 2FA Browser Enrollment, Backup Codes & Login UX** — Pending-then-confirm RFC 6238 enrollment on `/py-admin/profile.py`, one-time backup codes, password/TOTP-guarded regenerate & disable, and optional `totp_code` inputs on `/login` and `/py-login` ([modules/auth/two_factor.py](modules/auth/two_factor.py), [templates/admin/profile.html](templates/admin/profile.html), [templates/login.html](templates/login.html), [modules/auth/login_page.py](modules/auth/login_page.py), `tests/smoke_phase6_2fa_ui.py`).
57. **Composable SQL Query Builder (`Q`, `join`, `meta_query`, `tax_query`)** — `AND`/`OR`/`NOT` `Q` expressions, validated `join()`/`distinct()`, `EXISTS`/`NOT EXISTS` `meta_query()` & `tax_query()`, and table-qualified lookups compatible with SQLite & MySQL ([database/orm.py](database/orm.py), `tests/smoke_phase7_queries.py`).
58. **SQL-Paginated `edit_list`, Month/Author Filters & `MAX_POST_REVISIONS`** — `GROUP BY` status counts, `m=YYYYMM` Month/Year dropdown, SQL `LIMIT`/`OFFSET` + `tax_query` + `Q` search, author reassignment dropdown with ownership guard across post & page editors, and configurable `MAX_POST_REVISIONS` pruning ([modules/admin/routes.py](modules/admin/routes.py), [app.py](app.py), [cms/content/service.py](cms/content/service.py), [templates/admin/posts.html](templates/admin/posts.html), `tests/smoke_phase7_queries.py`).
59. **Sticky Frontend Admin Bar (`show_admin_bar_front`)** — Compact accessible `#py-front-adminbar` injected on public pages for logged-in users (`Dashboard`, `Customize`, `+ New Post`, contextual `Edit Post`/`Edit Page`) and hidden for anonymous visitors or opted-out profiles ([app.py](app.py), `tests/smoke_phase7_admin_dx.py`).
60. **Dashboard Widgets API, Collapsible Cards & Screen Options / Help Tabs** — `register_dashboard_widget()`, capability gating, native `<details>` collapsible cards, Help drawer, and per-user Screen Options (`hidden_widgets`, `edit_<type>` `per_page`) persisted in `py_usermeta` ([modules/admin/dashboard.py](modules/admin/dashboard.py), [templates/admin/index.html](templates/admin/index.html), [modules/admin/routes.py](modules/admin/routes.py), `tests/smoke_phase7_admin_dx.py`).
61. **Standard `admin-ajax` & `admin-post` Hook Endpoints** — `/py-admin/admin-ajax.py` (`wp_ajax.*` / `wp_ajax_nopriv.*`) and `/py-admin/admin-post.py` (`admin_post.*` / `admin_post_nopriv.*`) with action validation and optional `_wpnonce` verification ([modules/admin/dashboard.py](modules/admin/dashboard.py), [modules/admin/routes.py](modules/admin/routes.py), `tests/smoke_phase7_admin_dx.py`).
62. **i18n Locale Selectors, Per-User Override & Core Admin UI Wrapping** — `AVAILABLE_LOCALES` + expanded `es_ES`/`ar` catalogs, thread-safe per-user `get_user_locale()`, General Settings `locale` & Profile `user_locale` selectors, and translated sidebar/chrome/Dashboard/Settings UI with RTL switching ([blocks/i18n.py](blocks/i18n.py), [modules/admin/menu.py](modules/admin/menu.py), [modules/admin/routes.py](modules/admin/routes.py), [app.py](app.py), [templates/admin/settings.html](templates/admin/settings.html), [templates/admin/profile.html](templates/admin/profile.html), `tests/smoke_phase7_i18n.py`).
63. **Editorial Notes Panel & Client-Side Autosave Timer / Restore Banner** — Shared zero-dep panel (server-rendered + live add/react/resolve/delete via `/api/posts/<id>/notes`, XSS-escaped) and 30s diff-based autosave timer + Restore banner across all 3 editors and pages ([cms/content/editor_ui.py](cms/content/editor_ui.py), [app.py](app.py), [modules/admin/routes.py](modules/admin/routes.py), [templates/admin/post_edit.html](templates/admin/post_edit.html), `tests/smoke_phase8_editor_ux.py`).
64. **FSE Frontend Template Rendering & Style Variations UI** — `core/template-part` (with cycle guard), `core/post-title`, `core/post-content`, `render_custom_fse_template()` DB override rendering in `theme_render()`, plus **Apply Variation** and **Reset** controls in Site Editor ([blocks/registry.py](blocks/registry.py), [blocks/global_styles.py](blocks/global_styles.py), [app.py](app.py), [modules/admin/site_editor.py](modules/admin/site_editor.py), [templates/admin/site_editor.html](templates/admin/site_editor.html), `tests/smoke_phase8_fse_frontend.py`).
65. **Lightweight JS Visual Block Editor Canvas** — Toggleable zero-dep card composer supporting 10 core blocks + `/api/block-patterns/patterns` inserter, move up/down/duplicate/delete, raw-block fallback, `rich_editing` guard, and `<!-- wp:... -->` serialization into `#body` across all 3 editors ([cms/content/editor_ui.py](cms/content/editor_ui.py), [app.py](app.py), [modules/admin/routes.py](modules/admin/routes.py), [templates/admin/post_edit.html](templates/admin/post_edit.html), `tests/smoke_phase8_block_canvas.py`).
66. **Dedicated Default Theme Hierarchy, `theme.json` v3 & Style Variations** — `themes/default/{single,page,archive,404}.html` wired to `--wp--preset--color--*` variables, `themes/default/theme.json`, and `styles/{midnight,warm-paper}.json` selectable in Site Editor (`tests/smoke_phase9_themes.py`).
67. **WCAG Modal Focus Traps, Mobile Admin Drawer & Customizer Selective Refresh** — Reusable `window.pyTrapFocus` + dialog ARIA on Command Palette & Media Picker, `#mobile-menu-toggle` `nav-open` drawer + fixed 160px RTL margin, and live `selectiveRefresh()` for title/tagline/header text/copyright/logo ([templates/admin/layout.html](templates/admin/layout.html), [templates/admin/post_edit.html](templates/admin/post_edit.html), [static/admin/admin.css](static/admin/admin.css), [static/admin/customize.js](static/admin/customize.js), `tests/smoke_phase9_a11y_ux.py`).
68. **Full-Page Cache Drop-In (`advanced-cache.py`) & Redis Example Adapter** — `PageCacheMiddleware` (anonymous HTML `MISS`/`HIT`, skips auth/query-string/`pyflash=`, auto-invalidates on `post.saved`/`post.deleted`/`customizer.saved`/`theme.activated`), `load_advanced_cache_dropin()`, and `dropins/{object-cache,advanced-cache}.example.py` ([blocks/cache.py](blocks/cache.py), [cms/content/models.py](cms/content/models.py), [app.py](app.py), `tests/smoke_phase10_deploy_cache.py`).
69. **Production Deployment Tooling & Packaging** — Non-root `Dockerfile`, `docker-compose.yml` (App + MySQL 8 + Redis + Nginx), `gunicorn.conf.py`, hardened `deploy/nginx.conf` & `deploy/pyserver.service` (`tests/smoke_phase10_deploy_cache.py`).
70. **oEmbed 1.0 Provider & SSRF-Guarded Proxy** — `/wp-json/oembed/1.0/embed` (JSON/XML) and `/wp-json/oembed/1.0/proxy` (`edit_posts`, SSRF-blocked, KSES-sanitized, transient-cached), auto-advertised in `/wp-json/` ([blocks/oembed.py](blocks/oembed.py), [modules/api/wp_v2.py](modules/api/wp_v2.py), `tests/smoke_phase10_integrations.py`).
71. **Standalone MCP JSON-RPC 2.0 Stdio Server** — Pure-stdlib `scripts/mcp_server.py` (`initialize`, `tools/list`, `tools/call`, fail-closed permissions, optional `MCP_USER_EMAIL`) exposing `blocks/abilities.py` ([scripts/mcp_server.py](scripts/mcp_server.py), `tests/smoke_phase10_integrations.py`).
72. **SHA-256 Package Verifier & Atomic Rollback Updater** — Constant-time checksum verification, zip-slip/symlink guards, pre-swap backup, automatic rollback on `post_verify` failure, and `/py-admin/update-core.py` screen ([blocks/updater.py](blocks/updater.py), [modules/admin/tools.py](modules/admin/tools.py), [templates/admin/tools_pages.html](templates/admin/tools_pages.html), `tests/smoke_phase10_integrations.py`).
73. **Live MySQL 8 CI Matrix** — GitHub Actions `mysql:8.0` service job running `scripts/verify_mysql.py` (migrations, idempotent `init_db`, `conn.ping()`, `Setting.preload_autoload()`, transaction rollback, `id__in=[]`), verified green alongside `test (3.11)` and `test (3.12)` in run `53078589006` on `2870c3f` ([.github/workflows/ci.yml](.github/workflows/ci.yml), [scripts/verify_mysql.py](scripts/verify_mysql.py)).
74. **WP 6.8+ `bcrypt` (`$wp$2y$`) Password Verification & Upgrade** — Verified against real `bcrypt 5.1.0` (`$wp$2y$` SHA-384+base64 prehash, >72-byte passwords, raw `$2y$`/`$2b$`/`$2a$`, malformed hash rejection, `needs_rehash()`, and end-to-end `login()` auto-upgrade to `pbkdf2$`) ([modules/auth/passwords.py](modules/auth/passwords.py), [modules/auth/service.py](modules/auth/service.py)).

---

## Section 2: Completed with Limitations

*(26 features — core behavior works and is tested, with explicit documented limitations.)*

| # | Feature | What Works | Missing / Restricted | Why Limitation Exists | Production Impact | Further Work Needed |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | **Media Image Processing (`Pillow`)** | `YYYY/MM` storage, magic-byte validation, pure-Python dimensions, `get_attachment_image()`, edit UI; full `Pillow 13.0.0` pipeline (`big_image_size_threshold` downscale, EXIF transpose, thumb/med/large, `srcset`, RGBA PNG, WebP, rotate/flip/crop, delete cleanup) verified in isolated install | Inactive unless optional `Pillow` is installed (not in default `requirements.txt` / `.venv`) | `Pillow` is kept optional for a minimal core install | Medium (full-size uploads served when absent) | Optionally add `requirements-optional.txt` + CI job |
| 2 | **Mail API (`blocks/mail.py`)** | `smtplib` STARTTLS/SSL/plain, `log`/`memory` backends, header-injection guard, attachments | Live SMTP server delivery not exercised in automated tests | No SMTP server available in CI/sandbox | Medium (test before prod) | Smoke-test against Mailpit/SMTP staging |
| 3 | **Persistent DB Session Store** | SHA-256 `token_hash` in `sessions`, survives restarts, enforces both sliding `idle_ttl` and absolute `ttl` (Phase 6.2) | Single-table DB store (no Redis session adapter yet) | Stdlib DB-first design | Low | Optional Redis adapter in Phase 10 |
| 4 | **Plugin Drop-Ins** | `discover_dropins()` lists all 5 slots; `dropins/object-cache.py` & `dropins/advanced-cache.py` load at startup (Phase 10.1) | `db.py`, `maintenance.py`, and `fatal-error-handler.py` are discovery-only | Only cache drop-in hooks wired in `app.py` | Low | Wire remaining slots only if custom drop-ins needed |
| 5 | **Object Cache Backend** | Thread-safe LRU/TTL `MemoryCacheBackend` + `dropins/object-cache.example.py` Redis adapter (Phase 10.1); `redis 8.2.1` client signatures & CRUD/flush/stats contract verified against in-memory fake | Live Redis TCP server integration not executed locally (no `redis-server` and Docker Desktop daemon stopped) | Single-process stdlib default | Medium for multi-worker | Run `docker compose up --build` and verify live Redis TCP in staging |
| 6 | **Search (FTS5 / `LIKE`)** | SQLite FTS5 (`bm25` + auto-sync triggers + sanitizer) + `LIKE` fallback across posts & pages | No MySQL `FULLTEXT` index; does not index taxonomy term names in FTS5 | SQLite FTS5 is unavailable on MySQL | Low–Medium on MySQL | Add MySQL `FULLTEXT` migration in Phase 10 |
| 7 | **WXR 1.2 Export & Import** | Exports/imports posts, pages, authors, categories, tags, `postmeta`; XXE-guarded | No media attachment download during import; no RSS/Markdown/CSV importers | Deliberate minimal WXR scope + SSRF caution | Low | Optional WXR attachment fetch & CSV importer |
| 8 | **GDPR Personal Data Export** | Immediate JSON export (omits `_application_passwords`) + `privacy.export_personal_data` filter | No `user_request` email-confirmation queue or ZIP/HTML bundle | Immediate admin export implemented first | Low | Add email confirmation workflow only if legally required |
| 9 | **REST API `/wp-json/` Discovery & Proxy** | `/wp-json/` dynamically lists all `/wp/v2/*` & `/wp-json/*` routes/namespaces (Phase 6.3), `X-WP-Total`/`X-WP-TotalPages`, `?_fields=`, full core CRUD | Direct `/api/*` routes lack `X-WP-Total` (#10); discovery omits full WP JSON-Schema `args` metadata | Minimal discovery payload design | Low | Optional full schema args in future |
| 10 | **REST API `X-WP-Total` Headers** | Emitted on `/wp-json/wp/v2/*` proxy responses | Direct `/api/*` routes do not emit `X-WP-Total`/`X-WP-TotalPages` headers | Decoration lives in `wp_v2.py` proxy wrapper | Low | Optional if clients call `/api/*` directly |
| 11 | **Customizer Changesets** | `draft`/`future`/`published`/`discard`, `?changeset_uuid=` preview, `cron.publish_changesets` auto-publishes due changesets (Phase 6.3) | Non-CSS changes still reload preview iframe (no selective refresh JS) | Selective refresh deferred to Future Scope | Low | Optional selective refresh JS (§4) |
| 12 | **Customizer Live Preview** | Live CSS updates, draft changeset iframe reload, and `selectiveRefresh()` for title, tagline, header text, copyright & logo (Phase 9.2) | Full menu/widget partial selective refresh still reloads iframe | Lightweight zero-dep JS scope | Low | Optional partial-refresh endpoints |
| 13 | **Navigation Menus** | Nested `id`/`parent`/`order`, cycle guard, `<ul class="sub-menu">`, Quick Add picker | Hard-capped at `MAX_ITEMS = 100`; only `primary`/`footer` locations; no CSS class/target/rel fields | Fixed `_indexed()` loop cap | Low | Optional dynamic `register_nav_menus()` |
| 14 | **Bundled Theme Templates** | `default` ships dedicated `single.html`, `page.html`, `archive.html`, `404.html`, `search.html`, `index.html`, `editor.html`, `theme.json` v3 & `styles/{midnight,warm-paper}.json` (Phase 9.1); both editor templates include `theme_head`/`theme_footer` | `minimal` still falls back to `index.html` for single/page/archive/404 | Intentionally minimal secondary theme | Low | Optional dedicated templates for `minimal` |
| 15 | **Autosaves** | Per-user `save_autosave`/`get_latest_autosave`, REST & POST endpoints (posts + pages), isolated from revisions, 30s diff-based JS timer & "Restore autosave" banner in all 3 editors (Phase 8.1) | Periodic timer requires browser JS enabled (no offline LocalStorage fallback yet) | Minimal stdlib/zero-dep design | Low | Optional browser E2E DOM check in Phase 8 |
| 16 | **Admin Posts List & Editor Controls** | Status tabs (`GROUP BY`), Category (`tax_query`), Month/Year (`m=YYYYMM`), Author filter, SQL `LIMIT`/`OFFSET`, Quick Edit, bulk actions, author reassignment dropdown on all 3 editors, `MAX_POST_REVISIONS` cap (Phase 7.1) | Unfiltered `page` tree view slices hierarchy in Python; no sortable column headers | Tree indentation requires parent order; column sorting deferred | Low | Optional column sort in Phase 7/9 |
| 17 | **Block Grammar & Pure-Python Registry** | `parse_blocks`/`serialize_blocks`, 26 core blocks, synced `core/block` w/ cycle guard, `/api/blocks`, auto `load_theme_patterns()` (Phase 6.3), toggleable visual block composer canvas (Phase 8.3) | Card-based composer lacks drag-and-drop & live WYSIWYG inspector sidebar | Zero-dep pure-JS scope | Low | Optional full React/Gutenberg-style drag-drop canvas |
| 18 | **Site Editor / Global Styles (`theme.json`)** | `DEFAULT_THEME_JSON` v3, `themes/default/theme.json`, `styles/{midnight,warm-paper}.json` **Apply** button, `wp_global_styles` + revisions, `#py-global-styles` CSS, customized `wp_template`/`wp_template_part` frontend rendering & **Reset** buttons (Phases 8.2 & 9.1) | `themes/default/index.html` still uses inline hex fallbacks alongside `--wp--preset--color--*` on dedicated templates | Backwards compatibility with existing default styles | Low | Optional full CSS-variable unification |
| 19 | **Font Library** | Safe atomic `.woff2`/`.woff`/`.ttf`/`.otf` upload (5 MB), URL registration, `@font-face` CSS | No remote Google Fonts browser or font deletion cleanup of disk file | Offline-safe design | Low | Add disk file cleanup on delete + optional catalog |
| 20 | **CLI (`pywp.py`)** | `core`, `option`, `post`, `user`, `cache`, `cron`, `maintenance`, `search-replace`, `db`, `export` (`--json`) | `db backup/restore` is SQLite-only; lacks `plugin`, `theme`, `term`, `rewrite`, `import` subcommands | Stdlib scope | Low–Medium | Expand subcommands + `mysqldump` wrapper in Phase 6 |
| 21 | **Security Audit Log** | `py_audit_log`, captures login/failed/role change/password reset/theme activate & edit/plugin activate & deactivate/customizer/settings/GDPR, `/py-admin/audit-log.py` (Phase 6.2) | Does not yet log plugin file edits or failed CSRF/rate-limit lockouts | Minimal hook set | Low | Optional plugin-editor & lockout hooks |
| 22 | **Abilities API (`/wp-abilities/v1/*`)** | Typed schema validation, fail-closed permissions, 5 core abilities, MCP schema export, and standalone JSON-RPC stdio server `scripts/mcp_server.py` (Phase 10.2) | No admin UI table listing abilities | REST/CLI-first design | Low | Optional admin abilities explorer |
| 23 | **AI Client & Connectors** | Encrypted `enc1:` key store, masked UI/API, 4 providers, pluggable `transport` & `remote_post()` | Live LLM API calls not verified; default HTTP adapter uses OpenAI `/chat/completions` format (Anthropic/Google require hook/transport or provider formatter) | Offline tests use pluggable transport | Medium if calling Anthropic/Google directly | Add native Anthropic & Google HTTP formatters in Phase 10 |
| 24 | **Accessibility (WCAG 2.1 AA)** | Skip-links, `role="banner"`, `#content`/`#main-content`, `#py-a11y-speak`, `:focus-visible`, `prefers-reduced-motion`, RTL CSS (160px fixed), `pyTrapFocus` modal traps & mobile drawer toggle (Phase 9.2) | Automated browser contrast audit (Lighthouse/axe) not yet executed in CI | No headless browser runner in CI | Low | Optional Playwright/axe check in CI |
| 25 | **Template/Theme Execution Trust Model** | `DISALLOW_FILE_EDIT`, `DISALLOW_FILE_MODS`, AST/syntax checks, zip guards | `theme.py` & `TemplateEngine` run with full `__builtins__` (not sandboxed) | Intentional trusted-code Python architecture | High if untrusted admins exist | Document clearly; keep file-edit/mods off in hardened prod |
| 26 | **Extended Custom Post Types** | `register_post_type()`, `/content/<type>/<slug>`, admin menu/editor, revisions | Missing `has_archive`, taxonomy attachment config, REST exposure flags, and custom `capability_type` | Minimal registry design | Low–Medium | Extend `cms/content/post_types.py` in Phase 7 |

---

## Section 3: Pending Implementation

*(2 genuinely incomplete items: 1 Partially Implemented + 0 Pending + 1 Needs Verification.)*

| Feature | Current Status | Priority | Dependencies | Current Implementation | Missing Work | Acceptance Criteria | Testing |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **MySQL Connection Locking, Buffering & Reconnect** | Needs Verification | P1 | `database/orm.py` | `_MySQLConnection` uses `RLock`, eager buffered cursor closing, and single reconnect retry on `errno 2006/2013/2055` outside tx (Phase 6.1 mock-verified; live `mysql:8.0` CI passed migrations, `ping()`, `preload_autoload()`, rollback & `id__in=[]` in run `53078589006`) | Exercise concurrent threaded queries & forced idle-drop (`errno 2006`) reconnect on live MySQL 8 | Concurrent threaded requests & idle-drop recovery succeed on real MySQL/MariaDB | `tests/smoke_phase6_db_reliability.py` (mock) + extend `scripts/verify_mysql.py` (CI) |
| **Multisite Runtime Middleware & Per-Site Table Prefixing** | Partially Implemented | P2 (P4 if unused) | `cms/multisite.py`, `database/orm.py` | 5 global tables, `resolve_site()`, `switch_site()`, signups, `/py-admin/network/sites.py` | Wire `resolve_site()` middleware when `MULTISITE=true`, add dedicated `super_admin` cap, and isolate tables by `blog_id` prefix if full multi-tenancy is required | Two sites under one process read/write separate post/option sets | Multi-site isolation smoke test |

---

## Section 4: Future Scope

*(10 optional enhancements and deferred improvements — not blocking core single-site CMS operation. All planned Phases 0–10.2 are complete.)*

1. **Full DataViews / DataForm Admin Overhaul** — Persistent grid/table/list views and schema-driven inspector sidebars (WP 6.5–7.2).
2. **Advanced Logging & Observability (`SAVEQUERIES`)** — Dev query profiling bar, slow-query logging, OpenTelemetry/metrics hooks.
3. **Full Multi-Tenant Multisite Sub-Apps** — Complete domain mapping, network-enabled plugin/theme controls, quotas, signup email templates.
4. **AVIF / HEIC & Client-Side WASM Media Processing** — Browser resize/compress Web Worker + server AVIF pipeline.
5. **Chunked / Resumable Large File Uploads** — Streaming multipart upload handler for multi-100 MB media without buffering RAM.
6. **Advanced Image Editing UI** — Interactive crop rectangle, aspect ratios, undo/restore original, EXIF metadata viewer.
7. **Additional Classic Widgets** — Audio, Video, Gallery, and RSS Feed widgets (beyond the 11 already shipped).
8. **Downloadable Language Packs & Full String Catalogs** — Installer + `.po`/`.mo` importer alongside `blocks/i18n.py` JSON catalogs.
9. **MySQL `FULLTEXT` Search & Taxonomy Indexing** — Replace `LIKE` fallback on MySQL with `FULLTEXT` indexes and term-name indexing.
10. **Legacy / Niche Features** — Post Formats, Trackbacks/Pingbacks (keep off by default), public Attachment pages toggle, Tag autocomplete chips, Database Repair screen (`repair.php`), content readability helpers (`<!--more-->`, `<!--nextpage-->`, reading time).

---

## Section 5: Recommended Development Roadmap (From Phase 5.2 Forward)

> Completed **Phases 0–5.2** are preserved in [PROGRESS.md](PROGRESS.md). All future work starts at **Phase 6**.

### Phase 6 — Production Readiness, Integration Wiring & Database Hardening *(Recommended Next)*
- **Objectives:** Close runtime wiring gaps in already-built modules and eliminate production MySQL/logging/security blockers.
- **Tasks:**
  1. Wire `Setting.preload_autoload()` per request, `publish_due_changesets()` in `blocks/cron.py`, `load_theme_patterns()` on theme activation, `HTMLTagProcessor` in `appearance.py::_html_filter`, `icons.py` in `modules/admin/menu.py`, and `interactivity.py` SSR/import-map hooks.
  2. Add thread-safe MySQL connection pooling/reconnect in `database/orm.py` + `db_version` incremental migrations in `database/init_db.py` + live MySQL 8 CI job in `.github/workflows/ci.yml`.
  3. Add `RotatingFileHandler` in `blocks/logger.py`, align `SessionStore` idle-vs-absolute TTL, fix `ThemeLoader.switch()` hook cleanup, switch `theme_editor` to atomic write, and expand `py_audit_log` hooks (role change, reset, plugin/theme edits).
  4. Dynamically populate `/wp-json/` discovery index with all Phase 4 routes.
  5. Wire 2FA setup UI on `/py-admin/profile.py` + `totp_code` input on login pages.
- **Dependencies:** None (builds directly on Phase 5.2).
- **Priority:** **P1**.
- **Acceptance Criteria:** Zero unwired modules in core request path; MySQL 8 CI green; log rotation verified; 2FA enrollable via browser; `theme_editor` writes atomically.
- **Required Tests:** New `tests/smoke_phase6_prod_wiring.py` + extended `test_appearance.py` + MySQL CI job.
- **Definition of Done:** All existing 35 suites + Phase 6 tests pass on SQLite and MySQL CI; docs updated.

### Phase 7 — Remaining Core CMS Parity & Developer Experience
- **Objectives:** Finish classic WordPress admin/developer ergonomics and SQL query scalability.
- **Tasks:** SQL `QuerySet` composition (`OR`, `NOT`, joins, `meta_query`, `tax_query`); move `edit_list` filtering/pagination to SQL + Month/Year filter + author dropdown + `MAX_POST_REVISIONS` cap; Frontend Admin Bar (`show_admin_bar_front`); Dashboard Widgets API + Screen Options / Help Tabs; `admin-ajax` / `admin-post` hook dispatch; i18n locale selector + `__(...)` wrapping of core admin labels; extended `register_post_type()` options (`has_archive`, `show_in_rest`, `capability_type`); `pywp.py` expansion (`plugin`, `theme`, `term`, `rewrite`, `mysqldump`); `bcrypt` optional test extra.
- **Dependencies:** Phase 6 (`db_version` migrations, `preload_autoload`).
- **Priority:** **P1–P2**.
- **Acceptance Criteria:** Complex meta/tax queries run in SQL; `edit_list` paginates via `LIMIT/OFFSET`; logged-in users see frontend Admin Bar; plugins register AJAX & dashboard widgets via hooks.
- **Required Tests:** ORM query builder unit tests + `tests/smoke_phase7_core_cms.py`.
- **Definition of Done:** All suites pass; `edit_list` verified with 100+ seeded rows.

### Phase 8 — Visual Block Editor, FSE Frontend Rendering & Collaborative Notes
- **Objectives:** Turn the Phase 4 backend APIs into full visual editing experiences.
- **Tasks:** Lightweight JS block editor canvas serializing cleanly to `<!-- wp:... -->` (plus `/wp-block-editor/v1/*` helpers); client-side autosave timer & restore banner; Editorial Notes sidebar UI inside post editors; frontend rendering of `wp_template` / `wp_template_part` DB overrides + "Apply Style Variation" UI in Site Editor.
- **Dependencies:** Phase 6 (`interactivity.py` & `load_theme_patterns()` wired).
- **Priority:** **P2–P3**.
- **Acceptance Criteria:** Users compose/reorder/save blocks visually, reload intact, see `wp_template` overrides on public routes, and resolve Notes inside the editor.
- **Required Tests:** Block round-trip tests + browser E2E checks (via Playwright or Chrome DevTools).
- **Definition of Done:** Core post/page editing works end-to-end with visual blocks and zero XSS regressions.

### Phase 9 — Theme Quality, UX Polish & Full Accessibility Pass
- **Objectives:** Deliver a flagship accessible default theme and complete WCAG 2.1 AA / UX polish.
- **Tasks:** Split dedicated `single.html`, `page.html`, `archive.html`, and `404.html` templates (plus `theme_head`/`theme_footer` on editors); modern `theme.json`-driven default block theme; Customizer selective-refresh JS; full WCAG 2.1 AA audit (modal focus traps, contrast, ARIA labels on all admin forms/tables); mobile admin sidebar drawer; native Anthropic/Google HTTP formatters in `blocks/ai_client.py`.
- **Dependencies:** Phase 8 (`wp_template` rendering).
- **Priority:** **P3**.
- **Acceptance Criteria:** Dedicated templates render properly on every route; keyboard-only navigation works across modals/palette/menus; Lighthouse/a11y audit shows no critical issues.
- **Required Tests:** Theme hierarchy smoke tests + automated a11y audit.
- **Definition of Done:** Both bundled themes + flagship block theme pass visual and keyboard checks.

### Phase 10 — Performance, Scalability, Updater & Advanced Integrations
- **Objectives:** Production scale, safe upgrades, and external ecosystem integrations.
- **Tasks:** `advanced-cache.py` full-page cache + invalidation hooks; optional Redis `object-cache.py` drop-in + test; MySQL `FULLTEXT` search; oEmbed provider/proxy w/ SSRF guard & transient cache; chunked/streaming uploads + AVIF pipeline; signed core/theme/plugin auto-updater w/ rollback (`/py-admin/update-core.py`); Docker/Compose/Nginx/systemd production deployment kit; optional MCP JSON-RPC transport server; optional full multi-tenant Multisite table-prefixing.
- **Dependencies:** Phases 6–7.
- **Priority:** **P3–P4**.
- **Acceptance Criteria:** Page cache hit ratio verified w/ automatic invalidation on post edit; updater rolls back cleanly on simulated bad package; Docker stack boots cleanly against MySQL + Redis.
- **Required Tests:** Cache invalidation, updater rollback, oEmbed SSRF, and Docker smoke tests.
- **Definition of Done:** Repeatable containerized deployment verified end-to-end.
