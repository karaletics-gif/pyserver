# PyServer → WordPress Parity Build Progress

**Last Updated:** 2026-12-31  
**Reference Spec:** [NeededToImplement.md](NeededToImplement.md) | **Baseline Audit:** [PROJECT_AUDIT.md](PROJECT_AUDIT.md)

## Test Suite Status (All Green — 35/35 Suites Passing)

| Suite | Command | Result |
| --- | --- | --- |
| Auth | `python -m modules.auth.test_auth` | PASS (`0`) |
| ORM | `python -m modules.test_orm` | PASS (`0`) |
| Installer | `python -m database.test_installer` | PASS (`0`) |
| Schema Migrations | `python -m database.test_py_schema` | PASS (`0`) |
| Content | `python -m cms.content.test_content` | PASS (`0`) |
| Template Engine | `python -m templates.test_template` | PASS (`0`) |
| Includes / Layouts | `python -m templates.test_includes` | PASS (`0`) *(fixed!)* |
| Integration | `python -m templates.test_integration` | PASS (`0`) |
| Appearance | `python -m modules.admin.test_appearance` | PASS (`0`) |
| Customizer | `python -m modules.admin.test_customizer` | PASS (`0`) |
| Post Editor | `python test_post_editor.py` | PASS (`0`) |
| Final E2E | `python test_final.py` | PASS (`0`) |
| **Phase 0 Smoke** | **`python tests/smoke_phase0.py`** | **PASS (`0`, 40/40 checks)** |
| **Phase 1.1 Roles & Users Smoke** | **`python tests/smoke_phase1_roles_users.py`** | **PASS (`0`)** |
| **Phase 1.2 Taxonomies Smoke** | **`python tests/smoke_phase1_taxonomies.py`** | **PASS (`0`)** |
| **Phase 1.3 Lifecycle Smoke** | **`python tests/smoke_phase1_lifecycle.py`** | **PASS (`0`)** |
| **Phase 1.4 Content Pipeline Smoke** | **`python tests/smoke_phase1_content_pipeline.py`** | **PASS (`0`)** |
| **Phase 1.5 Mail, HTTP, Cron & Auth Smoke** | **`python tests/smoke_phase1_infra_auth.py`** | **PASS (`0`)** |
| **Phase 1.6 User Polish Smoke** | **`python tests/smoke_phase1_user_polish.py`** | **PASS (`0`)** |
| **Phase 2.1 Comments & Moderation Smoke** | **`python tests/smoke_phase2_comments.py`** | **PASS (`0`)** |
| **Phase 2.2 Media Pipeline Smoke** | **`python tests/smoke_phase2_media.py`** | **PASS (`0`)** |
| **Phase 2.3 Rewrites, Feeds, Sitemaps & SEO Smoke** | **`python tests/smoke_phase2_discovery.py`** | **PASS (`0`)** |
| **Phase 2.4 Settings & Enqueue Smoke** | **`python tests/smoke_phase2_settings_enqueue.py`** | **PASS (`0`)** |
| **Phase 2.5 Security & DB Sessions Smoke** | **`python tests/smoke_phase2_security_sessions.py`** | **PASS (`0`)** |
| **Phase 3.1 Plugin System Smoke** | **`python tests/smoke_phase3_plugins.py`** | **PASS (`0`)** |
| **Phase 3.2 REST v2 & Discovery Smoke** | **`python tests/smoke_phase3_rest_v2.py`** | **PASS (`0`)** |
| **Phase 3.3 Tools, Site Health, WXR & GDPR Smoke** | **`python tests/smoke_phase3_tools.py`** | **PASS (`0`)** |
| **Phase 3.4 Cache, Transients, ETag/Gzip & Search Smoke** | **`python tests/smoke_phase3_cache_search.py`** | **PASS (`0`)** |
| **Phase 3.5 Customizer, Menus, Widgets & Preview Smoke** | **`python tests/smoke_phase3_appearance.py`** | **PASS (`0`)** |
| **Phase 3.6 CLI, i18n/RTL, 2FA, Audit Log, CSP & A11y Smoke** | **`python tests/smoke_phase3_ops_i18n_sec.py`** | **PASS (`0`)** |
| **Phase 4.1 Block Grammar, Registry & Patterns Smoke** | **`python tests/smoke_phase4_blocks.py`** | **PASS (`0`)** |
| **Phase 4.2 `theme.json`, Global Styles, FSE & Font Library Smoke** | **`python tests/smoke_phase4_fse_fonts.py`** | **PASS (`0`)** |
| **Phase 4.3 HTML API, Interactivity, Bindings, Icons, Notes & `/random/` Smoke** | **`python tests/smoke_phase4_modern_apis.py`** | **PASS (`0`)** |
| **Phase 4.4 Abilities API, MCP Export & AI Connectors Smoke** | **`python tests/smoke_phase4_abilities_ai.py`** | **PASS (`0`)** |
| **Phase 5.1 Multisite, Links Manager & XML-RPC Smoke** | **`python tests/smoke_phase5_network_legacy.py`** | **PASS (`0`)** |
| **Unified Runner (All 35 Suites)** | **`python scripts/run_all_tests.py`** | **PASS (`35/35`)** |

---

## ✅ Completed (Phase 5.2 — Repo Hygiene, Test Isolation, CI Workflow & Documentation)

- [x] Isolated `test_final.py`'s write to `themes/default/assets/style.css` with `try`/`finally` backup/restore so running the suite leaves the working tree clean — verified
- [x] Removed unused legacy files `modules/posts/model.py` (and empty `modules/posts/`) and `templates/home.html`; retained `templates/dashboard2.html` because `templates/test_includes.py` actively tests it
- [x] Added cross-platform `scripts/run_all_tests.py` (runs all 35 suites on `DB_PATH=:memory:`) and `.github/workflows/ci.yml` (Python 3.11 & 3.12 matrix) — verified (`35/35` passing)
- [x] Updated `README.md` with the current architecture, `pywp.py` CLI guide, complete WordPress-parity feature summary, `scripts/run_all_tests.py`, and accurate testing/deployment caveats

---

## ✅ Completed (Phase 5.1 — Optional Multisite Foundation, Links Manager & Disabled-by-Default XML-RPC)

- [x] Optional Multisite Network foundation (`cms/multisite.py`, `core/config.py`): creates `py_site`, `py_blogs`, `py_sitemeta`, `py_registration_log`, and `py_signups` on demand; `create_site()`, `list_sites()`, subdomain/subdirectory `resolve_site()`, `switch_site(blog_id)` context manager with scoped upload folder (`uploads/sites/<id>/`), single-use `create_signup()`/`activate_signup()`, and `/py-admin/network/sites.py` — smoke tested
- [x] Links Manager (`modules/admin/network_links.py`, `templates/admin/links.html`, `modules/admin/menu.py`): CRUD UI over `py_links` at `/py-admin/link-manager.py` (with `clean_url()` guard) and `/api/links` REST endpoints — smoke tested
- [x] Legacy XML-RPC endpoint (`modules/api/xmlrpc.py`, `core/config.py`, `app.py`): `/xmlrpc.php` **disabled by default (`ENABLE_XMLRPC=false`, returns `403`)**; when enabled, enforces XXE `<!DOCTYPE`/`<!ENTITY` guard and supports `system.listMethods`, `demo.sayHello`, and `wp.getOptions` — smoke tested

---

## ✅ Completed (Phase 4.4 — Abilities API `/wp-abilities/v1/*` & AI Client / Connectors)

- [x] Abilities API & MCP Exporter (`blocks/abilities.py`, `modules/api/wp_v2.py`): typed JSON-schema registry with `register_ability()`/`execute_ability()`, fail-closed permission callbacks (defaults to `manage_options`), 5 core abilities (`core/get-site-info`, `core/list-posts`, `core/create-post`, `core/get-site-health`, `core/flush-cache`), `abilities.executed` hook, `/wp-json/wp-abilities/v1/abilities`, `/abilities/<ns>/<name>`, `/abilities/<ns>/<name>/run`, and `/mcp-tools` — smoke tested
- [x] AI Client & Encrypted Connectors (`blocks/ai_client.py`, `modules/admin/connectors.py`, `templates/admin/connectors.html`, `modules/admin/menu.py`, `modules/api/wp_v2.py`): authenticated HMAC-SHA256 stream-cipher secret storage (`enc1:` keyed by `SECRET_KEY`, `autoload="no"`), masked key output, 4 built-in providers (`openai`, `anthropic`, `google`, `ollama`), pluggable `transport` + `ai.generate_text` hook + SSRF-guarded `remote_post()`, **Settings → Connectors** (`/py-admin/options-connectors.py`), and `/api/connectors` REST API — smoke tested

---

## ✅ Completed (Phase 4.3 — HTML API, Interactivity, Block Bindings, Script Modules, Icons, Notes, Command Palette & `/random/`)

- [x] Streaming HTML Tag Processor (`blocks/html_processor.py`): cursor-based `HTMLTagProcessor` skipping comments/`<script>`/`<style>` with span-preserving `next_tag`, `get_attribute`/`set_attribute`/`remove_attribute`, and `add_class`/`remove_class`/`has_class` — smoke tested
- [x] Script Modules / Import Maps & Interactivity API (`blocks/interactivity.py`): `register_script_module()`, `enqueue_script_module()`, `render_import_map()`, `interactivity_state()`, `render_interactivity_state()`, and SSR hydration for `data-wp-bind--*` and `data-wp-class--*` — smoke tested
- [x] Block Bindings API (`blocks/interactivity.py`, `blocks/registry.py`): `register_block_bindings_source()`, built-in `core/post-meta` (non-`_`) and `core/site-option` allowlist sources wired into `render_block()` — smoke tested
- [x] Native Admin SVG Icon API (`blocks/icons.py`, `modules/api/wp_v2.py`): 12 accessible inline SVGs (`aria-hidden="true"`), `register_icon()`, `get_icon_svg()`, and `GET /api/icons` — smoke tested
- [x] Editorial Notes & Emoji Reactions (`blocks/notes.py`, `modules/api/wp_v2.py`): private `_editorial_notes` post meta CRUD with emoji toggle reactions and resolve flags at `/api/posts/<post_id>/notes` (`edit_posts`) — smoke tested
- [x] Command Palette (`Ctrl+K` / `Cmd+K`) & `/random/` (`templates/admin/layout.html`, `modules/api/wp_v2.py`, `app.py`): capability-filtered `GET /api/commands` + zero-dep modal in admin layout, and `/random/` (`?type=`, `?category=`, `?tag=`, `random.candidates` filter) — smoke tested

---

## ✅ Completed (Phase 4.2 — `theme.json`, Global Styles, Site Editor / FSE & Font Library)

- [x] `theme.json` Design Tokens & Style Variations (`blocks/global_styles.py`): version-3 `DEFAULT_THEME_JSON` (palette, fontSizes, fontFamilies, spacingSizes, layout widths, breakpoints, native form elements), `load_theme_json()` deep-merge, and `styles/*.json` variation discovery — smoke tested
- [x] Global Styles & Revisions (`blocks/global_styles.py`, `modules/admin/appearance.py`): `wp_global_styles` CPT storage with `PostRevision` snapshots (`get_global_styles_revisions()`), CSS custom property compiler (`--wp--preset--*`, `--wp--style--global--*`, `input`/`button` styles) injected automatically as `<style id="py-global-styles">` — smoke tested
- [x] FSE Templates & Template Parts (`blocks/global_styles.py`, `modules/admin/site_editor.py`, `templates/admin/site_editor.html`): `wp_template` & `wp_template_part` CRUD (starter defaults + DB overrides + `_area` meta + revisions) and tabbed `/py-admin/site-editor.py` linked under **Appearance → Site Editor** — smoke tested
- [x] Font Library (`blocks/global_styles.py`, `modules/admin/site_editor.py`): `wp_font_family` CPT storage, safe atomic `.woff2`/`.woff`/`.ttf`/`.otf` upload (5 MB cap, extension allowlist) into `uploads/fonts/`, and `@font-face` CSS injection — smoke tested
- [x] FSE & Font REST Endpoints (`modules/api/wp_v2.py`): `/api/templates`, `/api/template-parts`, `/api/global-styles`, `/api/global-styles/revisions`, and `/api/font-families` (all proxied under `/wp-json/wp/v2/*`) — smoke tested

---

## ✅ Completed (Phase 4.1 — Block Grammar, Pure-Python Registry, Core Blocks, Synced Patterns & REST API)

- [x] Block Grammar parser & round-trip serializer (`blocks/registry.py`): `has_blocks()`, `parse_blocks()`, `serialize_block()`, `serialize_blocks()` handling paired/nested/self-closing `<!-- wp:... -->` blocks, JSON attrs, short-name normalization (`paragraph` → `core/paragraph`), and resilient closing-tag unwinding — smoke tested
- [x] Pure-Python Block Registry & Renderer (`blocks/registry.py`, `cookie/formatting.py`): `register_block_type()`, `unregister_block_type()`, `get_block_type()`, `register_block_style()`, `render_block()`, `do_blocks()`, `render_block` filter, recursion depth guard, and per-slot KSES sanitization for untrusted authors inside `render_content()` — smoke tested
- [x] Core Block Library (23 blocks): 15 static content/layout/media blocks + 8 dynamic server-side blocks (`core/spacer`, `core/separator`, `core/search`, `core/latest-posts`, `core/categories`, `core/archives`, `core/site-title`, `core/block` synced pattern ref) — smoke tested
- [x] Patterns & Synced Patterns (`blocks/registry.py`, `modules/api/wp_v2.py`): starter patterns & categories (`featured`, `layout`, `call-to-action`, `synced`), `load_theme_patterns()` (`patterns/*.json`), live DB `pattern` CPT merging, and REST endpoints (`/api/blocks`, `/api/blocks/<id>`, `/api/block-types`, `/api/block-types/<ns>/<name>`, `/api/block-patterns/patterns`, `/api/block-patterns/categories`, also proxied under `/wp-json/wp/v2/*`) — smoke tested

---

## ✅ Completed (Phase 3.6 — CLI `pywp`, i18n/RTL/`zoneinfo`, TOTP 2FA, Audit Log, CSP & Accessibility)

- [x] i18n / l10n, RTL & `zoneinfo` (`blocks/i18n.py`, `modules/admin/routes.py`, `templates/admin/layout.html`, `static/admin/admin.css`): `__()`, `_e()`, `_n()`, `_x()`, `load_textdomain()`, `get_locale()`/`set_locale()`, `is_rtl()`, `html_lang()`, `text_direction()`, built-in `es_ES`/`ar` starter catalogs, and `zoneinfo` timezone-aware `format_datetime()` (UTC fallback) — smoke tested
- [x] Optional RFC 6238 TOTP 2FA (`modules/auth/two_factor.py`, `app.py`): pure-stdlib HMAC-SHA1 TOTP generator/verifier (`±1` step window, constant-time compare), `otpauth://` provisioning URI, single-use SHA-256-hashed backup codes, and `auth.login.allowed` hook enforcing `totp_code` / `X-TOTP-Code` on `/login` & `/py-login` when enabled — smoke tested
- [x] Security Audit Event Log (`blocks/audit.py`, `modules/admin/tools.py`, `modules/admin/menu.py`, `templates/admin/tools_pages.html`, `app.py`): auto-created `py_audit_log` table capturing `auth.login`, `auth.login_failed`, `customizer.saved`, `settings.saved`, and `privacy.erased` events, plus `/py-admin/audit-log.py` (`manage_options`) under **Tools → Audit Log** — smoke tested
- [x] Optional `Content-Security-Policy` header (`core/config.py`, `blocks/middleware.py`): `CSP_POLICY` env option (disabled when empty to preserve inline scripts; emitted when configured) — smoke tested
- [x] Accessibility (WCAG 2.1 AA) & RTL CSS polish (`templates/admin/layout.html`, `static/admin/admin.css`, `themes/{default,minimal}/index.html`): skip-to-content links, `role="banner"`, `#content` / `#main-content` focusable landmarks, `aria-live="polite"` `#py-a11y-speak`, `.screen-reader-text`, `:focus-visible`, `@media (prefers-reduced-motion: reduce)`, and `[dir="rtl"]` sidebar/content layout — smoke tested
- [x] Pure-Python CLI (`pywp.py`): stdlib `argparse` CLI (`--json` supported) covering `core`, `option`, `post`, `user`, `cache`, `cron`, `maintenance`, `search-replace [--dry-run]`, `db backup/restore` (SQLite), and `export` (WXR) — smoke tested

---

## ✅ Completed (Phase 3.5 — Customizer Changesets, Nested Menus, Built-in Widget Catalog & Live Inactive-Theme Preview)

- [x] Built-in Widget Catalog (`modules/admin/widgets_catalog.py`, `modules/admin/appearance.py`, `templates/admin/widgets.html`): 11 classic widgets (`text`, `html`, `search`, `recent_posts`, `recent_comments`, `archives`, `categories`, `tag_cloud`, `calendar`, `nav_menu`, `image` with `clean_url()` guard) replacing the previous raw text/HTML-only dropdown — smoke tested
- [x] Nested Menus & Quick Add Picker (`modules/admin/widgets_catalog.py`, `modules/admin/appearance.py`, `templates/admin/menus.html`, `themes/{default,minimal}/index.html`): optional `id`/`parent`/`order` hierarchy with cycle-safe `build_menu_tree()`, accessible nested `render_menu_html()`, `menus_tree`/`menus_html` in `theme.context`, automatic `<ul class="sub-menu">` rendering on both themes when child items exist, and one-click Quick Add picker for published Pages, recent Posts, and Categories — smoke tested
- [x] Customizer Changesets (`modules/admin/customizer.py`, `modules/admin/appearance.py`, `templates/admin/customize.html`): `draft`/`future`/`published` changesets stored in `py_options.customizer_changesets`, `publish_changeset()`, `publish_due_changesets()`, `delete_changeset()`, thread-local `preview_override_values()`, `Save Draft` button, `GET /py-admin/customize-changesets.json`, and `action=discard` — smoke tested
- [x] Live Inactive-Theme Preview (`blocks/theme_loader.py`, `app.py`, `templates/admin/themes.html`): `ThemeLoader.render_theme()` renders inactive (or child) themes without switching `_active` or mutating global hooks; admin-only `?preview_theme=<slug>` and `?changeset_uuid=<uuid>` preview overlay in `app.py::theme_render()`, plus **Live Preview** button on inactive theme tiles — smoke tested

---

## ✅ Completed (Phase 3.4 — Object Cache, Transients, HTTP `ETag`/`304`/Gzip & FTS5 Search)

- [x] Object Cache API & drop-in hook (`blocks/cache.py`): thread-safe LRU/TTL `MemoryCacheBackend` (`wp_cache_get/set/add/replace/delete/flush/stats`) + automatic `dropins/object-cache.py` loader (`get_backend()` contract for Redis/external adapters) wired in `app.py` — smoke tested
- [x] Transients API & cron GC (`blocks/cache.py`, `blocks/cron.py`): `set_transient`, `get_transient`, `delete_transient`, and `purge_expired_transients` persisted in `py_options` (`autoload="no"`) mirrored in object cache group `"transient"`, plus daily `cron.purge_transients` scheduled in `ensure_default_events()` — smoke tested
- [x] HTTP Caching & Gzip compression (`blocks/middleware.py`, `core/config.py`): weak `ETag` generation & `If-None-Match` → `304 Not Modified` (skipping `Set-Cookie` / `no-store` / authenticated responses) and `ENABLE_GZIP`-controlled gzip compression (`Accept-Encoding: gzip`, `Vary: Accept-Encoding`, ≥512B compressible payloads) — smoke tested
- [x] Upgraded Search (`cms/search.py`, `app.py`, `modules/api/routes.py`, `themes/{default,minimal}/search.html`): SQLite FTS5 (`py_posts_fts` with `bm25` weighting + `AFTER INSERT/UPDATE/DELETE` triggers + safe query token sanitizer) with automatic escaped-`LIKE` fallback, searches both published posts & pages, links pages to `/pages/<slug>`, adds `type`/`subtype`/`page`/`per_page`/`engine` on `/api/search`, and surfaces `cache_backend`/`fts5_available` in Site Health Debug Info — smoke tested

---

## ✅ Completed (Phase 3.3 — Site Health, WXR 1.2 XML Import/Export, GDPR & Tools Hub)

- [x] Site Health diagnostics (`modules/admin/tools_services.py`, `/py-admin/site-health.py`, `GET /api/site-health`, `GET /wp-json/wp-site-health/v1/tests`, `manage_options`): runtime, DB connectivity, `DEBUG`, persistent secret key, writable uploads, DB session store, cron queue, paused plugins, optional Pillow, `blog_public`, plus JSON Debug Info — smoke tested
- [x] WXR 1.2 XML Export & Import (`modules/admin/tools_services.py`, `/py-admin/export.py`, `/py-admin/import.py`): exports/imports posts, pages, authors, categories, tags, and `postmeta`; enforces XXE guard rejecting `<!DOCTYPE`/`<!ENTITY` declarations; fixed `core/request.py::_parse_multipart()` so accessing `request.files` no longer wipes already-parsed urlencoded `request.form` — smoke tested
- [x] GDPR Personal Data Export & Erase (`modules/admin/tools_services.py`, `/py-admin/export-personal-data.py`, `/py-admin/erase-personal-data.py`): JSON export of user profile, non-secret `user_meta` (omits `_application_passwords`), posts, and comments; anonymization/erasure of profile, public `user_meta`, and comment PII; `privacy.export_personal_data` filter & `privacy.erase_personal_data` hook — smoke tested
- [x] Upgraded Tools hub & sidebar menu (`templates/admin/tools.html`, `templates/admin/tools_pages.html`, `modules/admin/menu.py`, `modules/admin/routes.py`): 6 submenus under **Tools** linking Site Health, Categories/Tags Converter, Import, Export, Export Personal Data, and Erase Personal Data — smoke tested

---

## ✅ Completed (Phase 3.2 — `/wp-json/` Discovery, `/wp/v2/*` Parity, Batch & CORS)

- [x] Discovery index `/wp-json` & `/wp-json/` advertising `wp/v2` & `pyserver/v1` namespaces, auth methods, and route schemas (`modules/api/wp_v2.py`) — smoke tested
- [x] `/wp-json/wp/v2/*` proxy aliases preserving caller auth/user, emitting `X-WP-Total` / `X-WP-TotalPages` pagination headers, and supporting `?_fields=` projection (`modules/api/wp_v2.py`) — smoke tested
- [x] Configurable CORS middleware (`APICORSMiddleware`, `CORS_ORIGINS` env var, `OPTIONS` `204` preflight, disabled by default when unset) wired in `app.py` — smoke tested
- [x] Complete core REST endpoints: `PATCH`/`PUT`/`POST /api/settings` (validated, `manage_options`), `/api/types`, `/api/statuses`, `/api/users` (safe public authors + admin CRUD), `/api/themes` & `/api/themes/<slug>/activate`, `/api/menus`, `/api/menu-locations`, `/api/sidebars`, `/api/widgets`, and `/api/batch/v1` (up to 25 sub-requests, blocks non-API & recursive paths) — smoke tested

---

## ✅ Completed (Phase 3.1 — Plugin System, `mu-plugins/`, Drop-Ins & Recovery Mode)

- [x] `PluginLoader` (`blocks/plugin_loader.py`): safe AST metadata parser (`PLUGIN_NAME`, `PLUGIN_VERSION`, `PLUGIN_AUTHOR`, `PLUGIN_DESCRIPTION`, `PLUGIN_URL`, `REQUIRES_PYSERVER`, `REQUIRES_PLUGINS`, `LICENSE`), lifecycle hooks (`register_activation_hook`, `register_deactivation_hook`, `register_uninstall_hook` + `uninstall.py`), bidirectional dependency checks, Recovery Mode crash isolation (pauses offending plugin in `_paused_plugins` + emails `admin_email`), `mu-plugins/` auto-loader, `dropins/` discovery (`db.py`, `object-cache.py`, `advanced-cache.py`, `maintenance.py`, `fatal-error-handler.py`), and safe ZIP installer (byte/entry/traversal/symlink/AST syntax guards) — smoke tested
- [x] Admin screens (`modules/admin/plugins.py`, `templates/admin/plugins.html`, `templates/admin/plugin_editor.html`, `modules/admin/menu.py`): `/py-admin/plugins.py` (All/Active/Inactive/Paused/Must-Use/Drop-ins tabs, search, Activate/Deactivate/Resume/Delete, bulk actions), `/py-admin/plugin-install.py`, `/py-admin/plugin-editor.py` (atomic save + `ast.parse` syntax check + traversal guard), gated by `activate_plugins`/`install_plugins`/`edit_plugins`, `DISALLOW_FILE_EDIT`, and new `DISALLOW_FILE_MODS` (`core/config.py`) — smoke tested
- [x] Plugins REST API (`modules/api/routes.py`): `GET /api/plugins`, `POST /api/plugins/<slug>/activate`, `POST /api/plugins/<slug>/deactivate` — smoke tested

---

## ✅ Completed (Phase 2.5 — Persistent DB Sessions, Action Nonces, Rate Limiting & `SECRET_KEY` Persistence)

- [x] Persistent DB-backed `SessionStore` (`modules/auth/sessions.py`, enabled in `app.py` via `sessions.use_db(True)`): SHA-256-hashed `token_hash` primary key in `sessions` table (never stores raw tokens at rest), survives restarts, lazy expiry reaping, full `update`/`delete`/`delete_for_user`/`update_for_user`/`count_for_user` support, while keeping pure in-memory mode for standalone unit tests — smoke tested
- [x] Action-scoped expiring HMAC nonces & auto-persisted `SECRET_KEY` (`blocks/nonces.py`): 12–24h tick windows (`1`/`2`/`False`), bound to `(action, user_id, session_token)`, `nonce_url()`, `nonce_field()`, and `get_secret_key()` persisting into `py_options._secret_key` (wired into post-password HMAC cookies too) — smoke tested
- [x] Sliding-window `RateLimiter` & brute-force lockout (`blocks/rate_limit.py`): configurable `LOGIN_MAX_ATTEMPTS`/`LOGIN_WINDOW_SECONDS`/`LOGIN_LOCKOUT_SECONDS`, shared lockout returning `429` + `Retry-After` on both `/login` and `/py-login`, and `/forgot-password` per-IP throttle (5 req / 15 min) — smoke tested
- [x] `Secure` `pyflash` cookie parity (`blocks/flash.py`, `app.py::_redirect_with_flash`) matching `config.SECURE_COOKIES` (`auto`/`true`/`false`) — smoke tested

---

## ✅ Completed (Phase 2.4 — All 7 Settings Screens, Settings API, Autoload Cache & Enqueue API)

- [x] Declarative Settings API (`modules/admin/settings.py`, `templates/admin/options_page.html`) with `register_setting()`, validation (bounds/select/checkbox), `settings.saved` hook, and all 7 classic Settings screens linked in sidebar (`modules/admin/menu.py`): General (full: `site_url` w/ `clean_url`, `admin_email`, `timezone_string`, `date_format`, `time_format`, `start_of_week`, membership, default role), Writing, Reading (`show_on_front`, `page_on_front`, `page_for_posts`, `posts_per_page`, `posts_per_rss`, `rss_use_excerpt`, `blog_public`), Discussion, Media, Permalinks (presets + custom), and Privacy (policy selector + draft generator) — smoke tested
- [x] Static front page & posts page routing wired into `app.py` (`/` renders `page_on_front` when `show_on_front == "page"`, `/pages/<posts-page>` renders blog listing) — smoke tested
- [x] Per-connection `autoload` options cache in `cms/settings/model.py` (`preload_autoload()`, `clear_cache()`, automatic refresh on `set_value()`) — smoke tested
- [x] Script & stylesheet Enqueue API (`cookie/enqueue.py`): `enqueue_style()`, `enqueue_script()`, `dequeue_*`, `add_inline_style()`, `add_inline_script()`, dependency topological sorting w/ cycle guard, `?ver=` cache busting, head vs footer placement, hooked into `theme.head` & `theme.footer` in `app.py` — smoke tested

---

## ✅ Completed (Phase 2.3 — Rewrite API, Permalinks, Feeds, XML Sitemaps, `robots.txt`, Archives & SEO)

- [x] Rewrite API & Permalinks (`cms/routing/rewrites.py`, `cms/routing/__init__.py`, `core/router.py`): configurable `permalink_structure` (`plain`, `postname`, `slug`, `day`, `month`, `numeric`, `category`, custom), `add_rewrite_rule()`, `router.regex()` & `router.set_fallback()`, `?p=<id>` shortlink redirect, and automatic `_wp_old_slug` recording + `301` redirect on published post slug rename (`cms/content/service.py`, `app.py`) — smoke tested
- [x] Pure-stdlib XML Syndication Feeds (`cms/feeds.py`, `app.py`): `/feed/` (RSS 2.0, honoring `posts_per_rss` & `rss_use_excerpt`), `/feed/atom/` (Atom 1.0), `/feed/rdf/` (RDF 1.0), `/comments/feed/`, `/category/<slug>/feed`, and `/posts/<slug>/feed` — smoke tested
- [x] Native XML Sitemaps & `robots.txt` (`cms/sitemaps.py`, `app.py`): `/wp-sitemap.xml` index + auto-paginated `/wp-sitemap-<kind>-<page>.xml` (2000 URLs/file) for `posts`, `pages`, `category`, `post_tag`, `users`, dynamic `/robots.txt`, and `blog_public=0` suppression (`404` sitemap, `Disallow: /`, `noindex, nofollow`) — smoke tested
- [x] Author & Date Archives + Pretty Pagination (`app.py`): `/author/<nicename>`, `/author/<nicename>/page/<n>`, `/<YYYY>/`, `/<YYYY>/<MM>/`, `/<YYYY>/<MM>/<DD>`, `/posts/page/<n>`, `/category/<slug>/page/<n>`, `/tag/<slug>/page/<n>` — smoke tested
- [x] SEO / OpenGraph / Discovery `<head>` helper (`cms/seo.py`, injected automatically in `app.py::theme_render()` and rendered in `themes/{default,minimal}/index.html`): `rel="canonical"`, `rel="shortlink"`, `og:*`, `twitter:*`, `robots`, and RSS/Atom discovery `<link rel="alternate">` — smoke tested

---

## ✅ Completed (Phase 2.2 — Media Library & Image Processing Pipeline)

- [x] Media service (`cms/media/service.py`, `cms/media/__init__.py`): configurable `YYYY/MM` upload directories (`uploads_use_yearmonth_folders`), extended safe MIME allowlist (images, audio, video, PDF, TXT; SVG/HTML/exec blocked), strict magic-byte validation, pure-Python PNG/GIF/JPEG/WebP dimension parsing, atomic `.tmp → os.replace()` writes, `_wp_attached_file` / `_wp_attachment_metadata` / `_wp_attachment_image_alt` metadata, responsive `get_attachment_image()` w/ `srcset` & `loading="lazy"`, and optional Pillow pipeline (thumbnails, medium/large, `big_image_size_threshold`, rotate/flip/crop) with graceful fallback when Pillow is absent — smoke tested
- [x] Multi-segment upload serving route `/py-content/uploads/<path:relpath>` with `realpath` containment + `X-Content-Type-Options: nosniff` + `Cache-Control` (`modules/admin/routes.py`) — smoke tested
- [x] Upgraded Media Library `/py-admin/upload.py` (`templates/admin/upload.html`, `templates/admin/media_edit.html`): Grid/List toggle, MIME type filter, search, pagination, bulk delete, dedicated Attachment Edit screen (preview for image/`<audio>`/`<video>`/docs, title/alt/caption/description editor, URL/dimensions/filesize display, Pillow rotate/flip buttons) — smoke tested
- [x] Reusable Media Picker Modal (`GET /py-admin/media-picker.json`) wired into `themes/default/editor.html`, `themes/minimal/editor.html`, and `templates/admin/post_edit.html` — smoke tested
- [x] Media REST API (`modules/api/routes.py`): `GET/POST /api/media` (multipart OR raw binary `Content-Disposition` upload) and `GET/PUT/PATCH/DELETE /api/media/<id>` (deletes record + disk file + generated size files) — smoke tested

---

## ✅ Completed (Phase 2.1 — Comments, Threading, Moderation Queue & Anti-Spam)

- [x] Comments service (`cms/comments/service.py`, `cms/comments/__init__.py`): `comments_open()` (status + `close_comments_for_old_posts`), `evaluate_comment_status()` (moderator bypass, `disallowed_keys`→spam, `comment_max_links` hold, `moderation_keys` hold, `comment_moderation`, `comment_previously_approved` bypass, `pre_comment_approved` filter), KSES `comment` profile sanitization, honeypot rejection, sliding per-IP rate limiter (`429`), `comment_count` sync, email alerts via `blocks/mail.py`, threaded `get_comment_tree()` w/ max depth cap & Gravatar URLs, `restore_comment()`, `empty_comment_bucket()`, and Comment Meta wrappers (`database/meta.py`) — smoke tested
- [x] Public submission & display (`app.py`, `themes/{default,minimal}/index.html`): `POST /comments`, `pycsrf` cookie issued on public single/page GETs, threaded comment display with Reply button & submission form, and `Allow comments` (`comment_status`) checkbox wired into all 3 editors (`themes/{default,minimal}/editor.html`, `templates/admin/post_edit.html`, `modules/admin/routes.py`) — smoke tested
- [x] Admin moderation queue (`/py-admin/edit-comments.py`, `templates/admin/comments.html`): pending badge count in admin bar, status tabs (`All`/`Pending`/`Approved`/`Spam`/`Trash`), search, pagination, row actions (`approve`, `unapprove`, `reply`, `edit`, `spam`, `trash`, `restore`, `delete`), bulk actions, `empty_spam`/`empty_trash`, and keyboard shortcuts (`j`/`k`/`a`/`s`/`d`) honoring `comment_shortcuts` — smoke tested
- [x] Comments REST API (`modules/api/routes.py`): `GET/POST /api/comments` (public approved-only vs moderator `?status=`, `429` throttle) and `GET/PUT/PATCH/DELETE /api/comments/<id>` (soft trash or `?force=true` permanent delete) — smoke tested

---

## ✅ Completed (Phase 1.6 — Auth & User Polish: Avatars, User Meta, Application Passwords, Color Schemes & Unified Login Hooks)

- [x] Gravatar avatar helper (`cms/users/avatar.py`): SHA-256 normalized email hashing, size clamping (`1..512`), `avatar.url` filter, and escaped `loading="lazy"` HTML helper rendered on `/py-admin/profile.py` and `/py-admin/users/<uid>/edit` — smoke tested
- [x] Custom User Meta UI (`py_usermeta`) on `/py-admin/profile.py` and `/py-admin/users/<uid>/edit` (add/delete non-`_`-prefixed keys) — smoke tested
- [x] Application Passwords (`modules/auth/app_passwords.py`): per-password random salt + SHA-256 hashed in `py_usermeta._application_passwords`, shown once at creation, `last_used`/`last_ip` tracking, CSRF-exempt HTTP Basic Auth in `cms/middleware.py` & `blocks/csrf.py`, management UI on `/py-admin/profile.py`, and REST API (`GET /api/users/me`, `GET/POST /api/users/me/application-passwords`, `DELETE /api/users/me/application-passwords/<uuid>`) — smoke tested
- [x] Admin color scheme CSS enforcement (`fresh`, `light`, `blue`, `coffee`, `ectoplasm`, `midnight`, `ocean`, `sunrise`) across `static/admin/admin.css`, `templates/admin/layout.html`, `modules/admin/routes.py`, and `/py-admin/profile.py` + `rich_editing` enforcement hiding toolbar/preview JS in all 3 editors when disabled — smoke tested
- [x] Unified `/login` hooks (`app.py`) matching `/py-login` (`auth.login.before`, `validate`, `credentials`, `allowed`, `error_message`, `failed`, `after`, `redirect`, `response`, `form_before`, `form_after`) — smoke tested

---

## ✅ Completed (Phase 1.5 — Email, Outbound HTTP, Cron, Password Reset & Email Verification)

- [x] Mail API (`blocks/mail.py`, `wp_mail()` equivalent): stdlib `smtplib` (STARTTLS/SSL/plain), lazy env config (`MAIL_BACKEND=smtp|log|memory`, `SMTP_*`, `MAIL_FROM`), multipart text/HTML + attachments, CR/LF header-injection stripping, `mail.pre_send` filter & `mail.sent` hook, and in-memory outbox for tests — smoke tested
- [x] Outbound HTTP client (`blocks/http_client.py`, `wp_remote_get()`/`wp_remote_post()` equivalent): stdlib `urllib` + TLS verification, strict SSRF private/loopback/link-local/IPv4-mapped-IPv6 blocking, redirect re-validation & cap, `User-Agent`, timeout, and `max_bytes` response size cap — smoke tested
- [x] DB-backed Cron scheduler (`blocks/cron.py`, `WP-Cron` equivalent): `py_options.cron` persistence, `schedule_event`, `schedule_single_event`, `next_scheduled`, `unschedule_event`, `clear_scheduled_hook`, `list_scheduled_events`, `cron.schedules` filter, thread lock + DB `doing_cron` lease, exception isolation, recurring `cron.publish_scheduled` & 30-day `cron.purge_trash` default jobs, optional daemon thread (`DISABLE_PY_CRON`), and `CRON_SECRET`-protected `/py-cron.py` endpoint (`app.py`) — smoke tested
- [x] Forgot / Reset Password flow (`modules/auth/service.py`, `app.py`, `templates/forgot_password.html`, `templates/reset_password.html`, `templates/login.html`): anti-enumeration `/forgot-password`, SHA-256-hashed expiring single-use token stored in `user_activation_key`, constant-time verification, session revocation on reset, and maintenance-mode bypass — smoke tested
- [x] Email Change Verification (`modules/auth/service.py`, `app.py`, `modules/admin/routes.py`, `templates/admin/profile.html`): pending change stored hashed in `py_usermeta._pending_email_change`, confirmation email, pending notice & Cancel action on `/py-admin/profile.py`, and `GET /account/verify-email?token=...` updating DB + active session — smoke tested

---

## ✅ Completed (Phase 1.4 — Rich Content & Sanitization Pipeline)

- [x] KSES-equivalent pure-Python HTML allowlist sanitizer (`cookie/sanitizer.py`): `DEFAULT_POST_TAGS` & stricter `COMMENT_TAGS` profiles, drops dangerous tags and inner content (`script`, `style`, `iframe`, `svg`, `math`, `form`, etc.), unwraps harmless unknown tags, strips `on*` handlers/comments, validates URL protocols against obfuscation (`java\tscript:`, entities, `//evil`), enforces `rel="noopener noreferrer"` on `target="_blank"`, `kses.allowed_tags` filter, `strip_all_tags()`, and `sanitize_for_user()` respecting `unfiltered_html` — smoke tested
- [x] WordPress-compatible Shortcode API (`cookie/shortcodes.py`): `ShortcodeRegistry`, `add_shortcode()`, `remove_shortcode()`, `has_shortcode()`, `do_shortcode()`, `strip_shortcodes()`, attribute parsing (double/single/unquoted/flags), escaped `[[tag]]`, recursive nesting, `<pre>`/`<code>` protection, and built-in `[note]`, `[quote]`, `[button]` (URL-validated), `[caption]`, `[gallery]`, `[posts_list]` — smoke tested
- [x] Content formatting pipeline (`cookie/formatting.py`): `wpautop()` (preserving `<pre>` & block elements), `shortcode_unautop()` (backreference-matched), `render_content()` (`the_content.pre` → `wpautop` → `shortcode_unautop` → render-time KSES for non-`unfiltered_html` authors → `do_shortcode` → `the_content`), and `render_excerpt()` stripping tags & shortcodes — smoke tested
- [x] Wired `sanitize_for_user()` on save across `app.py` (`/posts/new`, `/posts/<slug>/edit`, `/posts/<slug>/autosave`), `modules/admin/routes.py` (`post_new`, `post_edit`), and `modules/api/routes.py` (posts, pages, autosaves); added `body_rendered` to full post/page API responses — smoke tested
- [x] Updated `Post.rendered_body` & `Post.display_excerpt` (`cms/content/models.py`) and rendered safe formatted HTML in both `themes/default/index.html` and `themes/minimal/index.html` with styles for `.entry-content`, `.py-note`, `.py-btn`, `.py-gallery`, `.wp-caption`, `blockquote`, `pre`, `code` — smoke tested
- [x] Added capability-gated live preview endpoint `POST /content/preview` (`app.py`) and zero-dependency formatting toolbar (B, I, H2, Quote, Code, Link, List, `[note]`, `[button]`, Preview toggle) in `themes/default/editor.html`, `themes/minimal/editor.html`, and `templates/admin/post_edit.html` — smoke tested

---

## ✅ Completed (Phase 1.3 — Full Content Lifecycle & Editorial Workflow)

- [x] Full post/page statuses (`draft`, `published`, `pending`, `private`, `future`, `trash`, `archived`, `auto-draft`, `inherit`) + model helpers (`is_trashed`, `is_private`, `is_pending`, `is_future`, `is_password_protected`) (`cms/content/models.py`, `cms/content/service.py`) — smoke tested
- [x] Trash bin soft-delete (`trash_post()` storing `_wp_trash_meta_status`/`_wp_trash_meta_time`), `restore_post()` restoring prior status & term counts, `empty_trash()`, and `POST /posts/<slug>/trash` (`cms/content/service.py`, `app.py`, `modules/admin/routes.py`) — smoke tested
- [x] Scheduled publishing (`future` + `scheduled_at`) with automatic `publish_due_scheduled_posts()` run on public routes (`/`, `/posts`, `/posts/<slug>`, `/pages/<path:slug_path>`) and `/py-admin/edit.py` (background cron trigger deferred to Phase 1.5) — smoke tested
- [x] Password-protected posts & pages (`post_password`, HMAC-signed `pypw_<id>` HttpOnly cookie, `401` unlock form, `403` wrong password, editor bypass, case-insensitive `cookie` lookup) (`app.py`, `cms/content/service.py`, `themes/{default,minimal}/index.html`) — smoke tested
- [x] Sticky posts (`sticky_posts` option, `get_sticky_post_ids()`, `set_post_sticky()`, `list_posts(..., sticky_first=True)`, `[Pinned]` badge on both `default` and `minimal` themes) — smoke tested
- [x] Hierarchical pages (`post_parent` migration in `database/init_db.py`, `_check_page_parent_cycle()`, `get_page_tree()`, `get_page_by_path()` on `/pages/<path:slug_path>`, `menu_order`, custom `_wp_page_template` with safe fallback to `"page"`) — smoke tested
- [x] Featured Image (`_thumbnail_id`, `set_featured_image`/`get_featured_image_id`/`get_featured_image_url`) rendered on single post, page, and index lists in both themes — smoke tested
- [x] Custom Fields panel (`py_postmeta` add/delete via `/py-admin/post.py`, private `_`-prefixed keys protected) — smoke tested
- [x] Per-user autosaves (`save_autosave`/`get_latest_autosave`, `POST /posts/<slug>/autosave`, `GET/POST /api/posts/<slug>/autosaves`) isolated from `get_revisions()` and live content — smoke tested
- [x] Unified revision diff (`diff_revisions()`, `GET /posts/<slug>/revisions`, `templates/admin/revision_diff.html`) + safe `?preview=true` skipping view count increment — smoke tested
- [x] Upgraded `/py-admin/edit.py` (`templates/admin/posts.html`): status tabs (`pending`, `private`, `future`, `trash`, `archived`), author & category filters, page hierarchy indentation, Sticky/Password pills, bulk actions (`trash`/`restore`/`delete`/`published`/`draft`/`pending`/`private`), Quick Edit, and Empty Trash with taxonomy count sync — smoke tested
- [x] Both theme editors (`themes/default/editor.html`, `themes/minimal/editor.html`) & admin editor (`templates/admin/post_edit.html`) updated with lifecycle controls, Preview, Compare revisions, and Move to Trash — smoke tested
- [x] Lifecycle & Pages REST API: `GET/POST /api/pages`, `GET/PUT/PATCH/DELETE /api/pages/<slug>`, `POST /api/posts/<slug>/trash`, `POST /api/posts/<slug>/restore`, `GET /api/posts/<slug>/revisions`, `GET/POST /api/posts/<slug>/autosaves`, extended `?status=` and `sticky`/`protected`/`post_parent`/`menu_order`/`featured_image_url` fields (`modules/api/routes.py`) — smoke tested

---

## ✅ Completed (Phase 1.2 — Taxonomies: Categories, Tags & Custom Taxonomies)

- [x] Dynamic taxonomy registry (`register_taxonomy()`, `get_taxonomies()`, `get_taxonomies_for_type()`, `taxonomies.register` filter) with built-in hierarchical `category` and flat `post_tag` (`cms/taxonomy/service.py`) — smoke tested
- [x] Atomic Term CRUD (`create_term`, `get_term`, `update_term`, `delete_term`, `list_terms`) with unique slug collision suffixing, hierarchical depth flattening, circular-parent prevention, child reparenting & post reassignment to `default_category` (`Uncategorized`) on delete — smoke tested
- [x] Object ↔ Term relationships (`set_object_terms`, `get_object_terms`, `get_objects_in_term`, auto-creating tags) + automatic `count` recalculation on assignment, status changes, and post deletion (with table-existence guard for partial schemas) — smoke tested
- [x] Term Meta helpers (`get_term_meta`, `add_term_meta`, `update_term_meta`, `delete_term_meta`) backed by `database/meta.py` + admin Term Meta editor — smoke tested
- [x] Categories ↔ Tags converter (`convert_term_taxonomy`) preserving post attachments + link from `/py-admin/tools.py` — smoke tested
- [x] Admin screens `/py-admin/edit-tags.py` (add/search/bulk-delete/depth tree) & `/py-admin/term.py` (edit/convert/meta), capability-gated submenu items (`manage_categories`), and `?category=` filter in `/py-admin/edit.py` (`modules/admin/taxonomy.py`, `templates/admin/terms.html`, `templates/admin/term_edit.html`, `templates/admin/tools.html`) — smoke tested
- [x] Multi-value form parsing `Request.form_list()` (`core/request.py`) wired into both theme post editors (`themes/default/editor.html`, `themes/minimal/editor.html`) for category checkboxes + comma-separated tags — smoke tested
- [x] Public archive routes (`/category/<slug>`, `/tag/<slug>`, `/taxonomy/<taxonomy>/<slug>`), theme fallback chains (`category`/`tag`/`taxonomy` → `archive` → `index`), archive pagination, and category/tag links on single post views — smoke tested
- [x] Taxonomy REST API (`/api/taxonomies`, `/api/categories`, `/api/tags`, `/api/terms/<taxonomy>` full CRUD), `categories`/`tags` arrays in post payloads, create/update term assignment, and `?category=` / `?tag=` filtering on `GET /api/posts` (`modules/api/routes.py`) — smoke tested

---

## ✅ Completed (Phase 1.1 — Roles, Capabilities & User CRUD)

- [x] Full WordPress single-site role matrix (`admin`, `editor`, `author`, `contributor`, `subscriber`, `member`) + 40+ granular capabilities + dynamic `register_role()`/`remove_role()` + `auth.role_capabilities` filter (`modules/auth/permissions.py`) — smoke tested
- [x] Object-level ownership / `meta_cap` checks (`edit_post`, `delete_post`, `read_post`, `publish_post`, `edit_user`, `delete_user`) enforced in `app.py`, `modules/admin/routes.py`, and `modules/api/routes.py` (`author` can't edit/delete others' posts; `contributor` can't edit published or upload media) — smoke tested
- [x] Capability-gated `/py-admin`, capability-filtered sidebar menu, admin bar, and dashboard At a Glance cards (`modules/admin/menu.py`, `modules/admin/routes.py`, `templates/admin/index.html`) — smoke tested
- [x] Admin User CRUD: `/py-admin/user-new.py`, `/py-admin/users/<uid>/delete` with transactional content reassignment or cascade delete, last-admin & self-lockout guards (`modules/admin/routes.py`, `modules/auth/service.py`, `templates/admin/user_new.html`, `templates/admin/user_delete.html`) — smoke tested
- [x] Upgraded `/py-admin/users.py`: search by name/email/username, sort, pagination, post counts, bulk activate/deactivate/role change (`templates/admin/users.html`, `modules/auth/service.py::list_users`) — smoke tested
- [x] Self-service `/py-admin/profile.py` for all logged-in roles + "Log Out Everywhere Else" (`SessionStore.delete_for_user(exclude_token=...)`, `count_for_user()`) (`templates/admin/profile.html`) — smoke tested
- [x] Username (`user_login`) OR email login on `/login` & `/py-login` + safe `?next=` redirect on `/login` (`modules/auth/service.py`, `app.py`, `templates/login.html`, `modules/auth/login_page.py`) — smoke tested
- [x] `POST /py-admin/options-general.py` + `users_can_register` membership toggle (closes `/register` with `403`) + `default_role` selector (restricted to non-privileged roles) (`app.py`, `modules/admin/routes.py`, `templates/admin/settings.html`) — smoke tested
- [x] Optional WP 6.8+ bcrypt (`$wp$2y$` SHA-384 pre-hash) verification hook in `modules/auth/passwords.py` (gracefully skips if `bcrypt` package not installed)
- [x] WordPress role migration maps `author`, `contributor`, and `subscriber` accurately (`database/init_db.py`)
- [x] Fixed `Add New` link in `templates/admin_user.html` → `/py-admin/user-new.py`

---

## ✅ Completed (Phase 0 + Phase 1 Foundations)

### Security & Access Control
- [x] Draft/archived CMS pages blocked from anonymous & `member` visitors (`app.py::cms_page`) — smoke tested
- [x] Draft posts & custom post types require `write_post` (or author ownership) on web & API; drafts do not increment `views` (`app.py`, `modules/api/routes.py`) — smoke tested
- [x] Template Engine path traversal blocked via `realpath` containment in `include()`, `extend()`, and `render_file()` (`cookie/template_engine.py`) — smoke tested
- [x] `500` error handler escapes exception HTML and hides details unless `DEBUG=true` (`core/router.py`) — smoke tested
- [x] Default hardening headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`, conditional `HSTS`) (`blocks/middleware.py`) — smoke tested
- [x] Double-submit `pycsrf` cookie on anonymous `/login`, `/py-login`, `/register` GET forms + `STRICT_ANON_CSRF` flag (`blocks/csrf.py`, `app.py`, `modules/auth/login_page.py`) — smoke tested
- [x] `admin_edit_user` validates `user_url` via `clean_url()` (`javascript:` rejected) and no longer leaks `pyflash` on `200` (`app.py`) — smoke tested
- [x] Admin self-demote & self-deactivate guards (`app.py`) — smoke tested
- [x] `ThemeLoader.install_zip()` enforces context manager + real unpacked byte counter (`blocks/theme_loader.py`)
- [x] `ThemeLoader.delete_theme()` blocks deleting inactive parent of existing child theme (`blocks/theme_loader.py`) — smoke tested
- [x] Safe `X-Session-Token` header auth (exempt from cookie CSRF) + `SessionStore.update_for_user()` + `SECURE_COOKIES` auto-detection (`modules/auth/sessions.py`, `modules/auth/service.py`) — smoke tested
- [x] `QuerySet` SQL identifier validation & MySQL literal-safe `?`/`"` translator (`database/orm.py`) — smoke tested

### Core Server, Config & ORM
- [x] Threaded server (`ThreadingHTTPServer`), `do_PATCH`, `do_HEAD`, `do_OPTIONS`, `Content-Length` validation & `MAX_BODY_MB` (`413`), and PEP 3333 WSGI adapter `create_wsgi_app()` (`core/server.py`, `core/config.py`) — smoke tested
- [x] Native `Response.bytes` / `raw_bytes` support (removed `app.py` monkey-patch), escaped `Response.not_found`, `304`/`413`/`429`/`503` status codes (`core/response.py`) — smoke tested
- [x] Case-insensitive `Request.header()`, empty-string-safe `Request.get()`, flag query params (`core/request.py`)
- [x] Multi-segment `<path:name>` router wildcard + removed dead regex code (`core/router.py`) — smoke tested
- [x] Nested theme asset serving `/themes/<slug>/assets/<path:filename>` (`app.py`) — smoke tested
- [x] `InstallerRouter` startup check respects `config.db_config()` from `.env` (`app.py`)
- [x] Logger reads `LOG_LEVEL`/`LOG_FILE` lazily and logs `5xx` as `ERROR` (`blocks/logger.py`)
- [x] `QuerySet.first()` single query, `in=[]` emits `1 = 0`, `values()` quotes columns & applies `OFFSET`, `transaction()` with nested depth & rollback, UTC helper replacing `datetime.utcnow()` (`database/orm.py`) — smoke tested
- [x] `_migrate_posts()` lowercases MySQL `COLUMN_NAME`, removed duplicate `user_url`, regex WP role parser (`database/init_db.py`)
- [x] Unified Metadata API `database/meta.py` (`get_meta`, `add_meta`, `update_meta`, `delete_meta` for `post`, `user`, `comment`, `term`) — smoke tested

### Content, API, Admin & Themes
- [x] Published post slug preserved on title-only edit; draft slug still updates (`cms/content/service.py`) — smoke tested
- [x] Fixed duplicate revision `1` bug; single clean revision bump/snapshot on `update_post`, `publish_post`, `unpublish_post`, `restore_revision`, and new `update_page()` (`cms/content/service.py`) — smoke tested
- [x] Admin page/custom-type create & edit record revisions & support `action=draft` (`modules/admin/routes.py`)
- [x] Atomic `Post.increment_views()`, scoped `Page.objects` (`cms/content/models.py`) — smoke tested
- [x] `unique_slug()` respects `table=` parameter & `max_length=191` (`cms/content/slugs.py`) — smoke tested
- [x] Maintenance mode middleware returning `503` + `Retry-After` to non-admins when `maintenance=true` (`app.py`) — smoke tested
- [x] `/api/health` returns real active theme; API rejects non-dict JSON (`400`) & `title: null` (`400`); enforces `publish_post` on any status transition; SQL `ESCAPE '!'` LIKE search (`modules/api/routes.py`, `app.py`) — smoke tested
- [x] `/posts?page=abc` & `posts_per_page=0` guarded; `admin_save_settings` validates `1..100`; `delete_post_route` & `restore_revision_route` & `_delete_media` report errors properly; `edit_list` adds `archived` tab (`app.py`, `modules/admin/routes.py`) — smoke tested
- [x] `ThemeLoader.switch()` no longer duplicates hooks on failed switch (`blocks/theme_loader.py`) — smoke tested
- [x] `templates/layout.html` renders both `extra_styles` and `extra_css` + defines `.btn`, `.form-group`, `.flash`, `.badge-*`, `--card` — smoke tested
- [x] Fixed dead links in `nav.html`, `admin_user.html`, `themes/default/theme.py`, `themes/minimal/theme.py`; `admin_user.html` guards `None` & lists full `display_name` options — smoke tested
- [x] Added dedicated `search.html` (with search form) for both `default` and `minimal` themes; rendered `menus["footer"]`/`footer_links`, `widgets["sidebar"]`, `header_text`, Dashboard/Admin links, `meta_title`, `meta_desc`, `theme_head`/`theme_footer` — smoke tested
- [x] Fixed `templates/test_includes.py` + removed orphaned `pyserver.db-shm`/`pyserver.db-wal` + updated `.gitignore`

---

## ⏳ Remaining Functionality (Next Up, In Order)

### Next Batch — Phase 2: Interactive CMS, Media, Discovery & Settings
1. [x] **Content Lifecycle** — completed in Phase 1.3 (background cron 30-day trash auto-purge completed in Phase 1.5)
2. [x] **Rich Content & Sanitization Pipeline** — completed in Phase 1.4
3. [x] **Email (`smtplib`), Outbound HTTP (`urllib` + SSRF guard) & Cron (`blocks/cron.py`) + Forgot/Reset Password + Email Verification** — completed in Phase 1.5
4. [x] **Remaining Auth/User Polish** — completed in Phase 1.6 (User Meta UI, Gravatar avatars, Application Passwords, admin color scheme CSS, `rich_editing` enforcement, unified `/login` hooks; frontend admin bar & comment shortcuts activate with Comments in Phase 2.1)

### Phase 2 — Interactive CMS, Media, Discovery & Settings
6. [x] **Comments System** — completed in Phase 2.1 (trackbacks/pingbacks remain optional P4)
7. [x] **Media Pipeline** — completed in Phase 2.2 (install optional `Pillow` to activate server-side resize/crop/rotate/WebP thumbnails; AVIF/chunked upload optional later)
8. [x] **Rewrite API, Permalinks, Feeds, Sitemaps & SEO** — completed in Phase 2.3 (Settings → Permalinks/Reading UI coming in Phase 2.4)
9. [x] **All 7 Settings Screens + Settings API + Enqueue API** — completed in Phase 2.4
10. [x] **Persistent Sessions, Rate Limiting, Action Nonces, Secret Key** — completed in Phase 2.5 (live `bcrypt` `$wp$2y$` package dependency test optional if importing WP 6.8+ DBs)

### Phase 3 — Plugins, Full REST API, Tools & Ops
11. [x] **Plugin System** — completed in Phase 3.1 (`blocks/plugin_loader.py`, `mu-plugins/`, `dropins/`, Recovery Mode, ZIP installer, Plugin Editor, `DISALLOW_FILE_MODS`, `/api/plugins`)
12. [x] **Complete `/wp-json/wp/v2/*` REST API** — completed in Phase 3.2 (block/FSE/oEmbed/Site Health/Abilities endpoints follow in later phases)
13. [x] **Tools, Site Health, WXR XML Import/Export & GDPR** — completed in Phase 3.3 (Site Health UI + `/wp-site-health/v1/tests`, WXR 1.2 export/import w/ XXE guard, GDPR export/erase w/ hooks, upgraded Tools hub; optional `user_request` email confirmation workflow, RSS/CSV importer, and attachment download during WXR import remain optional enhancements)
14. [x] **Transients, Object Cache (Redis drop-in hook), ETag/304/Gzip, FTS5 Search** — completed in Phase 3.4 (optional `advanced-cache.py` full-page cache & MySQL `FULLTEXT` remain future enhancements)
15. [x] **Customizer Changesets, Nested Menus, Built-in Widget Catalog, Live Inactive-Theme Preview** — completed in Phase 3.5 (optional selective-refresh JS for all non-CSS controls & audio/video/gallery/RSS widgets remain future enhancements)
16. [x] **CLI (`pywp`), i18n/l10n + RTL + `zoneinfo`, 2FA, Audit Log, CSP, Accessibility** — completed in Phase 3.6 (core/theme/plugin auto-updater w/ rollback & full UI string wrapping into `__(...)` remain optional enhancements)

### Phase 4 — Modern Block Editor, FSE & WordPress 6.5–7.2 APIs
17. [x] **Block Grammar, Pure-Python Block Registry, Core Blocks & Synced Patterns** — completed in Phase 4.1 (`blocks/registry.py`, 23 core blocks, `core/block` synced patterns w/ cycle guard, `/wp-json/wp/v2/blocks` + `/block-types` + `/block-patterns/*`; visual JS block canvas editor optional later)
18. [x] **`theme.json`, Global Styles (w/ revisions & form styling), Site Editor/FSE, Font Library** — completed in Phase 4.2 (`blocks/global_styles.py`, `/py-admin/site-editor.py`, `/wp-json/wp/v2/{templates,template-parts,global-styles,font-families}`)
19. [x] **HTML API Streaming Processor, Interactivity API, Block Bindings, Script Modules, Command Palette, SVG Icon API, Notes, `/random/`** — completed in Phase 4.3 (optional DataViews/DataForm visual overhaul remains future polish)
20. [x] **Abilities API (`/wp-abilities/v1/*`) & AI Client / Connectors (`Settings → Connectors`)** — completed in Phase 4.4 (all of Phase 4 complete!)

### Phase 5 — Optional Network & Legacy
21. [x] **Multisite Network Foundation** — completed in Phase 5.1 (`cms/multisite.py`, 5 global tables, resolution, `switch_site()`, signups/activation, `/py-admin/network/sites.py`; per-site DB table-prefix isolation remains optional if deploying full multi-tenant network)
22. [x] **Links Manager (`py_links` UI) & optional XML-RPC (disabled by default)** — completed in Phase 5.1 (`ENABLE_XMLRPC=false` default, XXE-guarded when enabled)
23. [x] **Repo Hygiene** — completed in Phase 5.2 (removed unused `modules/posts/model.py` & `templates/home.html`, kept tested `templates/dashboard2.html`, isolated `test_final.py` `style.css` write, added `scripts/run_all_tests.py` & `.github/workflows/ci.yml`, updated `README.md`; live MySQL CI job remains optional when configuring DB secrets/service)
