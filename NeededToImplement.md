# Needed To Implement — PyServer Feature Gap Analysis & Roadmap

**Last Re-Audited:** 2026-12-31 (post-Phase 5.2, commit `707c896`)  
**Target Reference:** WordPress Core (7.2 "Vince" line & classic WordPress subsystems)  
**Companion Docs:** [PROGRESS.md](PROGRESS.md) · [PROJECT_AUDIT.md](PROJECT_AUDIT.md) · [README.md](README.md) · [docs/USER_MANUAL.md](docs/USER_MANUAL.md)

> **Audit Scope Note:** This document reflects direct inspection of the PyServer repository and execution of `python scripts/run_all_tests.py` (`35/35` passing on Python `3.14.8`, SQLite `3.50.4` `:memory:` with `FTS5: OK`). `c.md` is not present in the workspace. Live MySQL/MariaDB, Redis, SMTP, `Pillow`, `bcrypt`, and live LLM API calls are not installed or reachable in this environment.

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

## Audit Count Summary (111 Distinct Tracked Features)

| Bucket | Count |
| --- | --- |
| **Completed** (§1) | **47** |
| **Completed with Limitations** (§2) | **26** |
| **Partially Implemented** (§3) | **12** |
| **Pending** (§3) | **5** |
| **Needs Verification** (§3) | **3** |
| **Future Scope** (§4) | **18** |
| **Total Audited** | **111** |

*(Section 3 holds **20** active non-future items: 12 Partially Implemented + 5 Pending + 3 Needs Verification.)*

---

## Section 1: Completed Functionality

*(47 features — implemented, integrated, and verified via the 36-suite test runner.)*

### Core CMS, HTTP & Infrastructure (11)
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
45. **Test Isolation, Unified Runner & SQLite CI Workflow** — `test_final.py` backup/restore, deleted `modules/posts/model.py` & `templates/home.html`, `scripts/run_all_tests.py` (36 suites), `.github/workflows/ci.yml` (Python 3.11 & 3.12).
46. **Per-Request `autoload` Options Preload** — `AuthMiddleware.dispatch()` warms `Setting.preload_autoload()` once per request to avoid N+1 `py_options` reads and clears cache on DB switch ([cms/middleware.py](cms/middleware.py), [database/init_db.py](database/init_db.py), `tests/smoke_phase6_db_reliability.py`).
47. **Versioned DB Migrations (`db_version`)** — `CURRENT_DB_VERSION = 2`, `register_migration()`, `run_migrations()`, idempotent skip on reboot, and core lookup indexes (`idx_py_posts_status_type`, `idx_py_comments_post_app`, `idx_py_options_autoload`) ([database/init_db.py](database/init_db.py), `tests/smoke_phase6_db_reliability.py`).

---

## Section 2: Completed with Limitations

*(26 features — core behavior works and is tested, with explicit documented limitations.)*

| # | Feature | What Works | Missing / Restricted | Why Limitation Exists | Production Impact | Further Work Needed |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | **Media Image Processing (`Pillow`)** | `YYYY/MM` storage, magic-byte validation, pure-Python dimensions, `get_attachment_image()`, edit UI | Thumbnail/medium/large resizing, WebP conversion, crop/rotate/flip are inactive unless `Pillow` is installed | `Pillow` is an optional dependency (`PIL: False` in this env) | Medium (full-size uploads served) | Install `Pillow` and add resize/edit test in CI |
| 2 | **Mail API (`blocks/mail.py`)** | `smtplib` STARTTLS/SSL/plain, `log`/`memory` backends, header-injection guard, attachments | Live SMTP server delivery not exercised in automated tests | No SMTP server available in CI/sandbox | Medium (test before prod) | Smoke-test against Mailpit/SMTP staging |
| 3 | **Persistent DB Session Store** | SHA-256 `token_hash` stored in `sessions`, survives restarts, revocation & `update_for_user` | Docstring promises idle expiry / updates `_accessed`, but expiry checks `_created` only (fixed 8h TTL) | Implementation diverged from docstring | Low | Decide fixed vs sliding idle TTL and align docstring/code |
| 4 | **Plugin Drop-Ins** | `discover_dropins()` lists all 5 slots; `dropins/object-cache.py` loads at startup | `db.py`, `advanced-cache.py`, `maintenance.py`, `fatal-error-handler.py` are discovery-only | Only object cache loader hook was wired in `app.py` | Low–Medium | Wire `advanced-cache.py` & `maintenance.py` if drop-ins are used |
| 5 | **Object Cache Backend** | Thread-safe LRU/TTL `MemoryCacheBackend` + `object-cache.py` drop-in hook | No bundled Redis adapter (`redis` package not installed) | Single-process stdlib default | Medium for multi-worker | Ship optional `dropins/object-cache.example.py` for Redis |
| 6 | **Search (FTS5 / `LIKE`)** | SQLite FTS5 (`bm25` + auto-sync triggers + sanitizer) + `LIKE` fallback across posts & pages | No MySQL `FULLTEXT` index; does not index taxonomy term names in FTS5 | SQLite FTS5 is unavailable on MySQL | Low–Medium on MySQL | Add MySQL `FULLTEXT` migration in Phase 10 |
| 7 | **WXR 1.2 Export & Import** | Exports/imports posts, pages, authors, categories, tags, `postmeta`; XXE-guarded | No media attachment download during import; no RSS/Markdown/CSV importers | Deliberate minimal WXR scope + SSRF caution | Low | Optional WXR attachment fetch & CSV importer |
| 8 | **GDPR Personal Data Export** | Immediate JSON export (omits `_application_passwords`) + `privacy.export_personal_data` filter | No `user_request` email-confirmation queue or ZIP/HTML bundle | Immediate admin export implemented first | Low | Add email confirmation workflow only if legally required |
| 9 | **REST API `/wp-json/` Discovery & Proxy** | `/wp-json/`, `/wp/v2/*` proxy, `X-WP-Total`/`X-WP-TotalPages`, `?_fields=`, full core CRUD | `_discovery()` does not list Phase 4 routes (`/blocks`, `/templates`, `/global-styles`, `/font-families`, `/abilities`, `/connectors`, `/icons`, `/commands`, `/notes`) | Discovery dict wasn't updated in Phases 4.1–4.4 | Low (endpoints still work) | Update `_discovery()` dynamically from `router._routes` |
| 10 | **REST API `X-WP-Total` Headers** | Emitted on `/wp-json/wp/v2/*` proxy responses | Direct `/api/*` routes do not emit `X-WP-Total`/`X-WP-TotalPages` headers | Decoration lives in `wp_v2.py` proxy wrapper | Low | Optional if clients call `/api/*` directly |
| 11 | **Customizer Changesets** | `draft`/`future`/`published`/`discard`, `?changeset_uuid=` preview, `publish_due_changesets()` | `publish_due_changesets()` is not registered in `blocks/cron.py` | Cron hook registration was omitted | Medium (scheduled changesets won't auto-publish) | Register `cron.publish_changesets` in `blocks/cron.py` |
| 12 | **Customizer Live Preview** | Live CSS updates + draft changeset iframe reload | `customize.js` does not live-update title/tagline/logo/copyright/menus without reload | No selective-refresh JS endpoints | Low (UX) | Future Scope (§4) |
| 13 | **Navigation Menus** | Nested `id`/`parent`/`order`, cycle guard, `<ul class="sub-menu">`, Quick Add picker | Hard-capped at `MAX_ITEMS = 100`; only `primary`/`footer` locations; no CSS class/target/rel fields | Fixed `_indexed()` loop cap | Low | Optional dynamic `register_nav_menus()` |
| 14 | **Bundled Theme Templates** | `default` & `minimal` ship `index.html`, `editor.html`, `search.html`, `theme.py` | No separate `single.html`, `page.html`, `archive.html`, `404.html`; editor templates lack `theme_footer` (and `default/editor.html` lacks `theme_head`) | Single-file theme design | Low–Medium | Split dedicated templates in Phase 9 |
| 15 | **Autosaves** | Per-user `save_autosave`/`get_latest_autosave`, REST & POST endpoints, isolated from revisions | No client-side periodic AJAX timer / "Restore autosave" banner | Backend API built without JS timer | Low | Add JS timer in Phase 8 |
| 16 | **Admin Posts List & Editor Controls** | Status tabs, Category/Author filter, Quick Edit, bulk actions, lifecycle fields | Loads all rows of type in memory before paginating; no Month/Year filter, column sort, author dropdown, or revision cap | In-memory Python list filtering | Medium on large sites | Move filtering/pagination to SQL + add revision cap |
| 17 | **Block Grammar & Pure-Python Registry** | `parse_blocks`/`serialize_blocks`, 23 core blocks, synced `core/block` w/ cycle guard, `/api/blocks` | `load_theme_patterns()` is never called automatically on theme activation | Not hooked into `ThemeLoader.activate()` | Low | Call `load_theme_patterns()` in `ThemeLoader`/startup |
| 18 | **Site Editor / Global Styles (`theme.json`)** | `DEFAULT_THEME_JSON` v3, `styles/*.json`, `wp_global_styles` + revisions, `#py-global-styles` CSS | **`wp_template`/`wp_template_part` DB rows are not rendered on public routes**; no "Apply Variation" UI button | Frontend still renders theme `.html` files | Medium (Site Editor edits don't affect public HTML templates) | Wire optional FSE template renderer in Phase 8 |
| 19 | **Font Library** | Safe atomic `.woff2`/`.woff`/`.ttf`/`.otf` upload (5 MB), URL registration, `@font-face` CSS | No remote Google Fonts browser or font deletion cleanup of disk file | Offline-safe design | Low | Add disk file cleanup on delete + optional catalog |
| 20 | **CLI (`pywp.py`)** | `core`, `option`, `post`, `user`, `cache`, `cron`, `maintenance`, `search-replace`, `db`, `export` (`--json`) | `db backup/restore` is SQLite-only; lacks `plugin`, `theme`, `term`, `rewrite`, `import` subcommands | Stdlib scope | Low–Medium | Expand subcommands + `mysqldump` wrapper in Phase 6 |
| 21 | **Security Audit Log** | Auto-created `py_audit_log`, captures login/failed/customizer/settings/GDPR, `/py-admin/audit-log.py` | Does not yet log role changes, password resets, plugin/theme edits & activations | Only 5 hooks registered | Low | Register additional audit hooks in Phase 6 |
| 22 | **Abilities API (`/wp-abilities/v1/*`)** | Typed schema validation, fail-closed permissions, 5 core abilities, MCP schema export | No admin UI listing abilities; no standalone MCP JSON-RPC transport server | REST-first implementation | Low | Optional MCP stdio/HTTP adapter in Phase 10 |
| 23 | **AI Client & Connectors** | Encrypted `enc1:` key store, masked UI/API, 4 providers, pluggable `transport` & `remote_post()` | Live LLM API calls not verified; default HTTP adapter uses OpenAI `/chat/completions` format (Anthropic/Google require hook/transport or provider formatter) | Offline tests use pluggable transport | Medium if calling Anthropic/Google directly | Add native Anthropic & Google HTTP formatters in Phase 10 |
| 24 | **Accessibility (WCAG 2.1 AA)** | Skip-links, `role="banner"`, `#content`/`#main-content`, `#py-a11y-speak`, `:focus-visible`, `prefers-reduced-motion`, RTL CSS | No modal focus traps, contrast audit, or ARIA pass on every table/form | Initial baseline polish only | Low | Complete WCAG audit in Phase 9 |
| 25 | **Template/Theme Execution Trust Model** | `DISALLOW_FILE_EDIT`, `DISALLOW_FILE_MODS`, AST/syntax checks, zip guards | `theme.py` & `TemplateEngine` run with full `__builtins__` (not sandboxed) | Intentional trusted-code Python architecture | High if untrusted admins exist | Document clearly; keep file-edit/mods off in hardened prod |
| 26 | **Extended Custom Post Types** | `register_post_type()`, `/content/<type>/<slug>`, admin menu/editor, revisions | Missing `has_archive`, taxonomy attachment config, REST exposure flags, and custom `capability_type` | Minimal registry design | Low–Medium | Extend `cms/content/post_types.py` in Phase 7 |

---

## Section 3: Pending Implementation

*(20 genuinely incomplete items: 12 Partially Implemented + 5 Pending + 3 Needs Verification.)*

| Feature | Current Status | Priority | Dependencies | Current Implementation | Missing Work | Acceptance Criteria | Testing |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **MySQL Connection Locking, Buffering & Reconnect** | Needs Verification | P1 | `database/orm.py` | `_MySQLConnection` uses `RLock`, eager buffered cursor closing, and single reconnect retry on `errno 2006/2013/2055` outside tx (Phase 6.1 mock-verified) | Confirm against live MySQL 8 server via CI job | Concurrent threaded requests & idle-drop recovery succeed on real MySQL/MariaDB | `tests/smoke_phase6_db_reliability.py` (mock) + `scripts/verify_mysql.py` (CI) |
| **Live MySQL/MariaDB CI Matrix** | Needs Verification | P1 | `.github/workflows/ci.yml` | `mysql:8.0` service job + `scripts/verify_mysql.py` added in Phase 6.1 | Inspect first live GitHub Actions `mysql` job execution | CI `mysql` job passes green on GitHub Actions | GitHub Actions workflow run |
| **TOTP 2FA Profile UI & Login Input** | Partially Implemented | P1 | `modules/auth/two_factor.py` | Backend TOTP + backup codes + `auth.login.allowed` hook work | Add enable/disable/regenerate-backup-codes UI on `/py-admin/profile.py` and optional `totp_code` field on `templates/login.html` & `templates/py-login.html` | User can enroll, view URI/backup codes once, log in with TOTP, and disable via browser | End-to-end smoke test through `/py-admin/profile.py` & `/login` |
| **WP 6.8+ `bcrypt` (`$wp$2y$`) Verification** | Needs Verification | P2 | `modules/auth/passwords.py` | `_verify_wp_bcrypt()` written; skips gracefully when `bcrypt` missing | Install `bcrypt` in an optional extra (`requirements-bcrypt.txt`) and run vector tests against real `$wp$2y$` hashes | Real WP 6.8+ `$wp$2y$` hash verifies and upgrades to PBKDF2 | Unit test with real `bcrypt` installed |
| **Log Rotation & Structured Stdout Option** | Partially Implemented | P2 | `blocks/logger.py` | `5xx` logs as `ERROR`; lazy `LOG_LEVEL`; JSON-Lines file append | Replace bare `open(log_file, "a")` with `RotatingFileHandler`; add optional `LOG_FORMAT=json` for stdout | Log file rotates at size limit and preserves backups | Unit test checking rotation & JSON stdout |
| **Theme Hook Isolation on Switch** | Partially Implemented | P2 | `blocks/theme_loader.py` | `switch()` clears `theme.*` and `template.*` hooks/filters only | Track hooks/filters added during `theme.py` exec and unregister all of them on switch | Custom plugin-like hook registered in `theme.py` does not persist after switching away | Unit test in `test_appearance.py` |
| **Runtime Wiring: Interactivity API & Import Maps** | Partially Implemented | P2 | `blocks/interactivity.py`, `app.py` | Helpers exist and pass isolated smoke tests | Call `process_interactivity_directives()`, `render_import_map()`, and `render_interactivity_state()` in `theme_render()` / `theme.head`/`theme.footer` | Enqueued script module & `data-wp-*` directives hydrate automatically on public pages | HTTP smoke test on public route |
| **Runtime Wiring: `HTMLTagProcessor` in Appearance Filter** | Partially Implemented | P2 | `blocks/html_processor.py`, `modules/admin/appearance.py` | `appearance.py::_html_filter` still uses string `find("</head>")`/`rfind("</body>")` | Use safe tag-aware insertion / avoid matching inside `<script>` or comments | Comments containing `</head>` do not break head injection | Unit test with fake `</head>` in HTML comment |
| **Runtime Wiring: SVG Icons in Admin Sidebar** | Partially Implemented | P2 | `blocks/icons.py`, `modules/admin/menu.py` | 12 SVGs registered & served at `/api/icons` | Render `get_icon_svg()` in `modules/admin/menu.py` / `templates/admin/layout.html` instead of raw Unicode symbols | Sidebar displays crisp `aria-hidden="true"` SVGs matching section keys | Admin HTML smoke test |
| **Cron Wiring for Scheduled Changesets** | Partially Implemented | P2 | `modules/admin/customizer.py`, `blocks/cron.py` | `publish_due_changesets()` exists and works in tests | Register `cron.publish_changesets` hook & recurring event in `ensure_default_events()` | Due `future` changeset auto-publishes when `/py-cron.py` executes | Cron + changeset smoke test |
| **i18n UI Wrapping & Locale Selector** | Partially Implemented | P2 | `blocks/i18n.py`, `modules/admin/settings.py` | `html_lang()`/`text_direction()` wired; `es_ES`/`ar` starter catalogs exist | Add `locale` dropdown to General Settings & Profile; wrap core admin nav/headings in `__(...)` | Switching `locale=es_ES` visibly translates admin sidebar/headings | Admin HTTP smoke test |
| **Editorial Notes Sidebar UI** | Partially Implemented | P2 | `blocks/notes.py`, `templates/admin/post_edit.html` | Full REST API at `/api/posts/<id>/notes` | Add collaborative Notes panel (list/add/resolve/react) to admin & theme editors | Editors create, react to, and resolve notes from the editor screen | Editor UI smoke test |
| **Multisite Runtime Middleware & Per-Site Table Prefixing** | Partially Implemented | P2 (P4 if unused) | `cms/multisite.py`, `database/orm.py` | 5 global tables, `resolve_site()`, `switch_site()`, signups, `/py-admin/network/sites.py` | Wire `resolve_site()` middleware when `MULTISITE=true`, add dedicated `super_admin` cap, and isolate tables by `blog_id` prefix if full multi-tenancy is required | Two sites under one process read/write separate post/option sets | Multi-site isolation smoke test |
| **SQL Query Builder (`OR`, `NOT`, Joins, `meta_query`, `tax_query`)** | Pending | P1 | `database/orm.py` | `QuerySet` supports flat `AND` clauses on single table columns | Add composable filter expressions (`Q`/OR/NOT), joins, and `meta_query`/`tax_query` helpers | Complex queries filter posts by meta + taxonomy + status in SQL | ORM unit tests on SQLite & MySQL |
| **Frontend Admin Bar (`show_admin_bar_front`)** | Pending | P2 | `app.py`, `templates/admin/*`, `themes/*` | Preference saved in `py_users.show_admin_bar_front` | Inject compact sticky bar on public pages for logged-in users (`Edit`, `Customize`, `New`, `Dashboard`) | Logged-in admin sees bar; anonymous visitor never sees it | Public page smoke test |
| **Dashboard Widgets API & Screen Options / Help Tabs** | Partially Implemented | P2 | `templates/admin/index.html`, `modules/admin/routes.py` | Dashboard cards hardcoded; no per-user screen prefs | Add `register_dashboard_widget()` + collapsible cards; persist Screen Options (per-page, columns) in `py_usermeta` | Plugin registers custom widget and user hides/shows columns across reload | Admin smoke test |
| **`admin-ajax` / `admin-post` Standard Endpoints** | Pending | P2 | `modules/admin/routes.py` | Plugins must register manual routes | Add `/py-admin/admin-ajax.py` (`action` hook w/ auth & `nopriv` + nonce) & `admin-post.py` | Plugin registers AJAX action via hook and receives JSON response | Hooked AJAX smoke test |
| **Safe Atomic Writes in `theme_editor` & Media Upload** | Partially Implemented | P2 | `modules/admin/appearance.py`, `core/request.py` | Installer, Plugin Editor, Media & Font uploads write atomically | Switch `theme_editor` save to temp-file + `os.replace()`; consider streaming multipart parser | Truncated write cannot corrupt active theme file | Unit test simulating save failure |
| **Revision Cap (`WP_POST_REVISIONS`) & Month/Author Editor Polish** | Pending | P2 | `cms/content/service.py`, `templates/admin/post_edit.html` | Unlimited revisions; no author dropdown or Month/Year list filter | Enforce configurable `MAX_POST_REVISIONS`; add author dropdown + Month/Year filter; move `edit_list` filtering to SQL | Saving beyond cap prunes oldest revisions; filters work via SQL | Content lifecycle test |
| **Discovery Index Completion (`/wp-json/`)** | Pending | P2 | `modules/api/wp_v2.py` | Lists only Phase 3.2 routes | Dynamically include Phase 4 routes (`/blocks`, `/templates`, `/global-styles`, `/font-families`, `/icons`, `/commands`, `/notes`, `/wp-abilities/v1/*`, `/connectors`) | `GET /wp-json/` accurately lists all active REST routes | REST discovery assertion test |

---

## Section 4: Future Scope

*(18 optional enhancements and deferred improvements — not blocking core single-site CMS operation.)*

1. **Visual JavaScript Block Editor Canvas** — Full Gutenberg-style drag/drop block UI serializing to `<!-- wp:... -->` (plus `/wp-block-editor/v1/*` helpers).
2. **Full DataViews / DataForm Admin Overhaul** — Persistent grid/table/list views and schema-driven inspector sidebars (WP 6.5–7.2).
3. **Modern Bundled Default Block Theme** — Polished accessible theme using `theme.json`, dedicated `single.html`/`page.html`/`archive.html`/`404.html`, and `wp_template` frontend rendering.
4. **oEmbed Provider & SSRF-Guarded Proxy** — `/oembed/1.0/embed` & `/oembed/1.0/proxy` with transient caching.
5. **Core, Theme & Plugin Auto-Updater with Rollback** — Update registry client, SHA-256 package signing/checksums, backup-before-update, maintenance flag, automatic rollback, `/py-admin/update-core.py`.
6. **Advanced Logging & Observability (`SAVEQUERIES`)** — Dev query profiling bar, slow-query logging, OpenTelemetry/metrics hooks.
7. **Full Multi-Tenant Multisite Sub-Apps** — Complete domain mapping, network-enabled plugin/theme controls, quotas, signup email templates.
8. **AVIF / HEIC & Client-Side WASM Media Processing** — Browser resize/compress Web Worker + server AVIF pipeline.
9. **Chunked / Resumable Large File Uploads** — Streaming multipart upload handler for multi-100 MB media without buffering RAM.
10. **Advanced Image Editing UI** — Interactive crop rectangle, aspect ratios, undo/restore original, EXIF metadata viewer.
11. **Additional Classic Widgets** — Audio, Video, Gallery, and RSS Feed widgets (beyond the 11 already shipped).
12. **Customizer Selective Refresh JS** — Live non-CSS preview updates for title, tagline, logo, copyright, menus, and widgets.
13. **Downloadable Language Packs & Full String Catalogs** — Installer + `.po`/`.mo` importer alongside `blocks/i18n.py` JSON catalogs.
14. **Full-Page Cache Drop-In (`advanced-cache.py`) & Redis Object Cache** — Early-exit cached anonymous GETs with automatic invalidation hooks + Redis adapter.
15. **MySQL `FULLTEXT` Search & Taxonomy Indexing** — Replace `LIKE` fallback on MySQL with `FULLTEXT` indexes and term-name indexing.
16. **MCP JSON-RPC Transport Server** — Live stdio/HTTP MCP server executing `blocks/abilities.py` abilities directly.
17. **Production Deployment Tooling & Packaging** — Dockerfile, `docker-compose.yml` (App + MySQL + Redis + Nginx), `systemd` unit, Gunicorn config.
18. **Legacy / Niche Features** — Post Formats, Trackbacks/Pingbacks (keep off by default), public Attachment pages toggle, Tag autocomplete chips, Database Repair screen (`repair.php`), content readability helpers (`<!--more-->`, `<!--nextpage-->`, reading time).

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
