# Needed To Implement — PyServer CMS vs. WordPress Core

**Date:** 2026-12-31  
**Target Reference:** WordPress Core (latest release line **WordPress 7.2 "Vince"**, released Dec 8, 2026, including WordPress 6.5–7.2 APIs and classic core subsystems)  
**Baseline Audited:** PyServer (`c:\Users\pc\Documents\Template\pyserver` — see [PROJECT_AUDIT.md](PROJECT_AUDIT.md) for original audit & [PROGRESS.md](PROGRESS.md) for live completed vs. remaining tracker)

> **Source Transparency Note:** Downloading `https://wordpress.org/latest.zip` could not complete inside this environment's sandboxed network, so this document compares PyServer against the official WordPress core architecture, APIs, database schema, admin screens, REST endpoints, and 6.5–7.2 release features documented on `wordpress.org` / `developer.wordpress.org`. If you place a local copy of `wordpress-*.zip` in the workspace later, a file-by-file diff against `wp-admin/*.php` and `wp-includes/*.php` can be appended.

---

## Status Legend

| Symbol | Meaning |
| --- | --- |
| ❌ **Missing** | Not implemented in PyServer yet. |
| 🟡 **Partial / Schema Only** | Table, stub, or minimal version exists, but full WordPress functionality is missing. |
| 🔧 **Broken / Misaligned** | Exists in PyServer but fails or diverges from WordPress behavior (details in `PROJECT_AUDIT.md`). |
| ✅ **Implemented** | Core equivalent exists in PyServer (listed only for context where helpful). |

## Priority Legend

- **P0 — Fix Foundations First:** Bugs/security holes in existing PyServer features that block parity.
- **P1 — Core Single-Site CMS Parity:** Features expected of any usable WordPress replacement (taxonomies, comments, media, settings, roles, trash/scheduling, email, cron, plugins, RSS/sitemaps, permalinks).
- **P2 — Full Classic WordPress Parity:** Menus/widgets depth, Importer/Exporter (WXR), Site Health, Privacy/GDPR, i18n, full REST API, Customizer changesets, Object Cache/Transients, Recovery Mode, CLI.
- **P3 — Modern Block Editor / FSE / WP 6.5–7.2 Parity:** Block editor, `theme.json`, Site Editor, Font Library, Interactivity API, Block Bindings, HTML API, DataViews/DataForm, Abilities API, AI Client/Connectors, Notes, `/random/`.
- **P4 — Network & Legacy Compatibility:** Multisite Network, Links Manager, XML-RPC (recommend optional/disabled by default).

---

## 1. High-Level Coverage Scorecard

| # | WordPress Domain | PyServer Status | Summary of Gap |
| --- | --- | --- | --- |
| 1 | Roles, Capabilities & Users | ✅ Core Done | Full 6 roles, 40+ caps, `meta_cap` ownership, User CRUD/delete/reassign/bulk, profile, session revoke, username login, registration toggle, password reset, email verification, Gravatar, User Meta UI, Application Passwords, color schemes, `rich_editing`, and unified `/login` hooks implemented (Phases 1.1, 1.5, 1.6, smoke tested). |
| 2 | Content Lifecycle & Workflow | ✅ Mostly Done | Full statuses (`future`, `pending`, `private`, `trash`), soft-delete/restore/empty-trash, password protection, sticky posts, page hierarchy & templates, Featured Image, Custom Fields UI, autosaves, revision diff, preview, bulk/quick edit implemented (Phase 1.3, smoke tested); still missing cron 30-day purge, date filter, revision cap, post formats, Notes, `/random/`. |
| 3 | Taxonomies (Categories & Tags) | ✅ Implemented | Full service, registry, hierarchical Categories, flat Tags, custom taxonomies, Term Meta, converter, admin UI, editor checkboxes/tags, public archives, and REST API implemented (Phase 1.2, smoke tested). |
| 4 | Comments, Moderation & Pings | ✅ Core Done | Public submission, KSES comment profile, threading, moderation queue (Approve/Pending/Spam/Trash/Reply/Edit/Bulk/Empty), spam/link/keyword rules, rate limiting, email alerts, Comment Meta, keyboard shortcuts & `/api/comments` implemented (Phase 2.1, smoke tested); trackbacks/pingbacks optional P4. |
| 5 | Media Library & Image Pipeline | ✅ Core Done | `YYYY/MM` folders, atomic writes, magic-byte MIME check, PNG/GIF/JPEG/WebP dimension parsing, metadata editor, Grid/List/Filter/Bulk Delete, reusable picker modal, `/api/media`, and optional Pillow resize/`srcset`/edit pipeline implemented (Phase 2.2, smoke tested; `Pillow` not installed in this env). |
| 6 | Block Editor, Shortcodes & Embeds | 🟡 Engine Ready | KSES sanitizer, Shortcode API, `wpautop` / `the_content` pipeline, Block Grammar parser/serializer, Pure-Python Block Registry (23 core blocks), Synced Patterns (`core/block`), `patterns/*.json` loader & `/wp/v2/blocks` + `/block-types` + `/block-patterns/*` implemented (Phase 4.1, smoke tested); visual JS block editor, oEmbed, Block Bindings & Interactivity API pending. |
| 7 | Themes, Template Hierarchy & FSE | ✅ Core FSE Done | Loader, child themes, Customizer w/ changesets, live inactive-theme preview, nested menus, 11 classic widgets, Theme File Editor (Phase 3.5) + `theme.json`, Global Styles w/ revisions, style variations, Site Editor (`/py-admin/site-editor.py`), `wp_template`/`wp_template_part`, Font Library (`@font-face` + uploads), and FSE REST APIs (Phase 4.2, smoke tested). |
| 8 | Plugin System, MU-Plugins & Drop-Ins | ✅ Core Done | `blocks/plugin_loader.py` (AST metadata, lifecycle hooks, `uninstall.py`, dependency guards, safe ZIP installer, `mu-plugins/`, `dropins/` discovery, Recovery Mode crash isolation + alert email), admin screens, Plugin File Editor, `DISALLOW_FILE_MODS`, and `/api/plugins` implemented (Phase 3.1, smoke tested). |
| 9 | Admin Panel (`wp-admin`) & Settings | 🟡 Mostly Done | All 7 classic Settings screens (General, Writing, Reading, Discussion, Media, Permalinks, Privacy), declarative Settings API, static front page, and Enqueue API implemented (Phase 2.4, smoke tested); still missing Connectors, Updates, Screen Options, Help Tabs, `admin-ajax`, Command Palette, DataViews. |
| 10 | Tools, Site Health, Import/Export & Privacy | ✅ Core Done | Site Health UI + `/wp-site-health/v1/tests`, WXR 1.2 XML export/import (XXE-guarded), GDPR personal data export/erase w/ hooks, and upgraded Tools hub implemented (Phase 3.3, smoke tested); maintenance `503` done (Phase 0). Optional: `user_request` email confirmation workflow, WXR attachment fetch, RSS/CSV importers. |
| 11 | REST API (`/wp/v2/*` & Namespaces) | ✅ Core v2 Done | `/wp-json/` discovery, `/wp/v2/*` proxy aliases, `X-WP-Total`/`X-WP-TotalPages`, `?_fields=`, CORS `OPTIONS` preflight, posts/pages/revisions/autosaves/media/comments/taxonomies/users/app-passwords/types/statuses/settings write/themes/plugins/menus/widgets/batch/v1 implemented (Phase 3.2, smoke tested); FSE/oEmbed/Abilities in later phases. |
| 12 | Permalinks, Feeds, Sitemaps & SEO | ✅ Core Done | Rewrite API, configurable `permalink_structure`, `_wp_old_slug` 301 redirects, `?p=<id>` shortlink, RSS/Atom/RDF/comment feeds, `/wp-sitemap.xml`, `/robots.txt`, author & date archives, pretty pagination, canonical/OpenGraph/Twitter tags implemented (Phase 2.3, smoke tested; Settings UI in Phase 2.4). |
| 13 | Cron, Email & Outbound HTTP | ✅ Implemented | DB-backed `blocks/cron.py` (+ `/py-cron.py`, scheduled publish & 30-day trash purge), `blocks/mail.py` (`smtplib` TLS/SSL/log/memory), and `blocks/http_client.py` (SSRF-guarded `urllib`) implemented (Phase 1.5, smoke tested). |
| 14 | Caching & Performance | ✅ Core Done | Object Cache (`blocks/cache.py` LRU/TTL + `object-cache.py` drop-in hook), Transients API (+ daily `cron.purge_transients`), autoload options cache (Phase 2.4), Enqueue `?ver=` (Phase 2.4), HTTP weak `ETag`/`304` + optional gzip (`blocks/middleware.py`), and SQLite FTS5 / `LIKE` search across posts & pages (`cms/search.py`) implemented (Phase 3.4, smoke tested). Optional: `advanced-cache.py` full-page cache & MySQL `FULLTEXT`. |
| 15 | Security Hardening & Recovery Mode | ✅ Core Done | Phase 0 fixes + KSES + action nonces + rate limiting/lockout + DB-backed hashed sessions + `SECRET_KEY` + `Secure` `pyflash` (Phase 2.5) + Recovery Mode (Phase 3.1) + TOTP 2FA hook + Security Audit Log (`py_audit_log` + UI) + optional `CSP_POLICY` header (Phase 3.6, smoke tested). |
| 16 | i18n, l10n & Accessibility | ✅ Core Done | `blocks/i18n.py` (`__()`, `_e()`, `_n()`, `_x()`, JSON catalogs, `is_rtl()`, `zoneinfo` formatting), RTL admin layout CSS, skip-to-content links, ARIA landmarks, `aria-live="polite"`, `:focus-visible`, and `prefers-reduced-motion` implemented (Phase 3.6, smoke tested). Optional: full UI string wrapping & downloadable language packs. |
| 17 | Database, Metadata API & Migrations | 🟡 Partial | Dual-dialect ORM exists; missing unified Metadata API, `db_version` upgrade tracker, transactions/rollback API, safe prepared-SQL MySQL adapter, query profiling, backup/restore. |
| 18 | Multisite (Network) | 🟡 Foundation Done | Optional `cms/multisite.py` (`py_site`, `py_blogs`, `py_sitemeta`, `py_registration_log`, `py_signups`), subdomain/subdirectory `resolve_site()`, `switch_site()`, single-use signups/activation & `/py-admin/network/sites.py` implemented (Phase 5.1, smoke tested). |
| 19 | AI & WP 7.x APIs | ✅ Core Done | Abilities API (`/wp-abilities/v1/*` + MCP tool export), AI Client / encrypted Connectors (`Settings → Connectors`), streaming `HTMLTagProcessor`, Script Modules / Import Maps, Interactivity SSR directives, Block Bindings, SVG Icon API, Notes & reactions, Command Palette (`Ctrl+K`), and `/random/` implemented (Phases 4.3–4.4, smoke tested). |
| 20 | CLI, Updates, Production Server & Legacy | ✅ Core Done | Threaded server + WSGI, `pywp.py` CLI, Link Manager UI/API, disabled-by-default XML-RPC, `scripts/run_all_tests.py`, and `.github/workflows/ci.yml` implemented (Phases 0, 3.6, 5.1–5.2, smoke tested). Optional: auto-updater w/ rollback & live MySQL CI job. |

---

## 2. Detailed Feature-by-Feature Gap List

### Domain 1 — Roles, Capabilities & User Management

| Feature | WordPress Equivalent | Status | Priority | Python Target / Notes |
| --- | --- | --- | --- | --- |
| Full 5 single-site roles + Super Admin | `administrator`, `editor`, `author`, `contributor`, `subscriber`, `super_admin` | ✅ Single-Site Done | P1 | `admin`, `editor`, `author`, `contributor`, `subscriber`, `member` implemented (`super_admin` deferred to Multisite). |
| Granular 30+ capabilities + object ownership | `edit_posts`, `edit_others_posts`, `edit_published_posts`, `edit_private_posts`, `publish_posts`, `delete_*`, `edit_pages`, `edit_others_pages`, `upload_files`, `moderate_comments`, `manage_categories`, `manage_links`, `switch_themes`, `edit_themes`, `install_themes`, `activate_plugins`, `install_plugins`, `edit_plugins`, `edit_users`, `create_users`, `delete_users`, `list_users`, `promote_users`, `manage_options`, `export`, `import`, `unfiltered_html`, `read_private_*` | ✅ Implemented | P1 | Added 40+ caps + `meta_cap` ownership checks in `modules/auth/permissions.py`, enforced across web/admin/API (smoke tested). |
| Admin Create / Delete / Bulk User CRUD | `user-new.php`, `users.php` bulk actions & content reassignment on delete | ✅ Implemented | P1 | `/py-admin/user-new.py`, `/py-admin/users/<id>/delete`, bulk activate/deactivate/role change implemented (smoke tested). |
| Search, sort & paginate Users | `users.php` search, role tabs, column sorting, pagination | ✅ Implemented | P1 | Implemented in `modules/auth/service.py::list_users()` + `templates/admin/users.html` with post counts (smoke tested). |
| Self-service Profile & Password change inside `/py-admin` | `profile.php` | ✅ Implemented | P1 | `/py-admin/profile.py` available to all logged-in roles inside `admin/layout.html` (smoke tested). |
| Forgot Password / Password Reset flow | `wp-login.php?action=lostpassword` & `rp` | ✅ Implemented | `/forgot-password` & `/reset-password` with anti-enumeration, SHA-256 hashed expiring single-use token in `user_activation_key`, and session revocation (Phase 1.5, smoke tested). |
| Email Change Verification & New-User Activation | Confirmation email before updating `user_email`, invite/set-password link | 🟡 Mostly Done | Self-service email change verification via `py_usermeta._pending_email_change` & `/account/verify-email` implemented (Phase 1.5, smoke tested); new-user invite link still pending. |
| Membership Toggle & Default Role setting | `users_can_register`, `default_role` options | ✅ Implemented | P1 | Wired into General Settings (`POST /py-admin/options-general.py` + `/admin/settings`) and `/register` (smoke tested). |
| Username (`user_login`) login support | Login via username or email | ✅ Implemented | P2 | `login()` and both `/login` & `/py-login` forms accept email or `user_login` (smoke tested). |
| User Avatars / Gravatar + Custom Avatar | `get_avatar()`, Gravatar hash & rating settings | ✅ Implemented | `cms/users/avatar.py` (SHA-256 Gravatar URL + `avatar.url` filter + lazy `<img>` helper) wired into profile & user edit (Phase 1.6, smoke tested). |
| Active Sessions Management UI ("Log Out Everywhere Else") | `profile.php` session tokens | 🟡 Partial | P2 | Implemented on `/py-admin/profile.py` using in-memory `SessionStore` (smoke tested); persistent DB/Redis session store still pending. |
| Application Passwords | `wp-admin/authorize-application.php`, `_application_passwords` usermeta | ✅ Implemented | `modules/auth/app_passwords.py`, CSRF-exempt HTTP Basic Auth, `/py-admin/profile.py` UI, and `/api/users/me/application-passwords` (Phase 1.6, smoke tested). |
| User Meta API & Custom Profile Fields UI | `get_user_meta()` / `update_user_meta()` / `py_usermeta` | ✅ Implemented | Backed by `database/meta.py` + Custom User Meta add/delete UI on `/py-admin/profile.py` & `/py-admin/users/<uid>/edit` (Phase 1.6, smoke tested). |
| WP 6.8+ bcrypt (`$wp$2y$`) password import compatibility | `wp_hash_password()` / `wp_check_password()` | 🟡 Partial | P2 | Optional `_verify_wp_bcrypt()` added in `modules/auth/passwords.py` (activates when `bcrypt` package is installed; add dependency & test if importing WP 6.8+ DBs). |
| Admin Personal Options enforcement | `admin_color_scheme`, `rich_editing`, `comment_shortcuts`, `show_admin_bar_front` | 🟡 Mostly Done | All 8 `admin_color_scheme` CSS palettes & `rich_editing` toggle enforced across `/py-admin` and all 3 editors (Phase 1.6, smoke tested); `comment_shortcuts` & frontend admin bar pending Phase 2. |
| Role Editor / Custom Roles API | `add_role()`, `remove_role()`, `get_role()` | ✅ Implemented | P2 | Added `register_role()`, `remove_role()`, and `auth.role_capabilities` filter (in-memory; smoke tested). |

---

### Domain 2 — Content Lifecycle, Post Types, Statuses & Editorial Workflow

| Feature | WordPress Equivalent | Status | Priority | Python Target / Notes |
| --- | --- | --- | --- | --- |
| Scheduled Publishing (`future`) | `post_status = 'future'` + `publish_future_post` cron | 🟡 Mostly Done | Implemented with `scheduled_at` + auto-publish on public/admin requests (Phase 1.3, smoke tested); background cron runner deferred to Domain 13. |
| Pending Review (`pending`) | `post_status = 'pending'` | ✅ Implemented | Contributors submit for review; `meta_cap` enforces visibility (Phase 1.3, smoke tested). |
| Private Posts & Pages (`private`) | `post_status = 'private'` | ✅ Implemented | Visible only to authors/editors/admins with `read_post` ownership check (Phase 1.3, smoke tested). |
| Trash Bin (soft delete, restore, empty trash, auto-purge 30d) | `post_status = 'trash'`, `_wp_trash_meta_*` | 🟡 Mostly Done | `trash_post()`, `restore_post()`, `empty_trash()`, Trash tab & bulk actions implemented (Phase 1.3, smoke tested); 30-day cron auto-purge pending Domain 13. |
| Auto-Draft & Autosave | `post_status = 'auto-draft'`, periodic AJAX autosaves | 🟡 Mostly Done | Per-user `save_autosave()`/`get_latest_autosave()`, `/posts/<slug>/autosave` & `/api/posts/<slug>/autosaves` implemented (Phase 1.3, smoke tested); client timer UI pending. |
| Password-Protected Posts/Pages | `post_password` column + unlock form & cookie | ✅ Implemented | HMAC-signed `pypw_<id>` cookie, `401` unlock gate, `403` wrong password, editor bypass (Phase 1.3, smoke tested). |
| Sticky Posts | `sticky_posts` option | ✅ Implemented | Pinned to page 1 of `/` and `/posts` with `[Pinned]` badge in both themes (Phase 1.3, smoke tested). |
| Hierarchical Pages & Page Templates | `post_parent`, `menu_order`, `_wp_page_template` | ✅ Implemented | Cycle guard, `get_page_tree()`, `/pages/<path:slug_path>`, custom template lookup w/ fallback (Phase 1.3, smoke tested). |
| Post Formats | `aside`, `gallery`, `link`, `image`, `quote`, `status`, `video`, `audio`, `chat` | ❌ Missing | P3 | Optional taxonomy/term support for classic themes. |
| Custom Fields / Post Meta UI & API | `py_postmeta`, `add_post_meta()`/`get_post_meta()`/`update_post_meta()` | ✅ Implemented | Backed by `database/meta.py` + Custom Fields add/delete panel in `/py-admin/post.py` (Phase 1.3, smoke tested). |
| Full Revision History UI + Visual Diff Viewer + Revision Limits | `revision.php` side-by-side/inline diff, `WP_POST_REVISIONS` cap, visual change tracking (WP 7.0) | 🟡 Mostly Done | Duplicate rev-1 fixed, page revisions + unified diff viewer (`GET /posts/<slug>/revisions`) & autosave separation done (Phase 1.3, smoke tested); max-revisions cap pending. |
| Bulk Actions & Quick Edit on list screens | `edit.php` checkboxes (Edit, Move to Trash, Restore, Delete Permanently, Status/Author/Category bulk edits) | ✅ Implemented | Checkboxes, bulk status/trash/restore/delete, Empty Trash & inline Quick Edit in `/py-admin/edit.py` (Phase 1.3, smoke tested). |
| Advanced List Filtering & Sorting | Month/Year dropdown, Category filter, Author filter, sortable columns, Screen Options (items/page, column visibility) | 🟡 Mostly Done | Added all status tabs + Category & Author filters (Phase 1.3, smoke tested); Month/Year dropdown, column sort, SQL pagination & Screen Options pending. |
| Editorial Author / Publish Date / Slug / Excerpt / SEO editing for ALL post types | `post.php` sidebar controls | 🟡 Mostly Done | Admin `post_edit.html` now includes excerpt, slug, status, schedule, password, featured image, parent, menu order, template, SEO, custom fields & revisions (Phase 1.3); author dropdown still pending. |
| Front-End Post Preview (draft/pending/unsaved) | `?preview=true` with nonce/capability check | ✅ Implemented | Capability-checked preview skipping view count increment (Phase 1.3, smoke tested). |
| Featured Image (`_thumbnail_id`) | Post Thumbnail support + theme helper | ✅ Implemented | `_thumbnail_id` selector in editors + rendered on single/page/index in both themes (Phase 1.3, smoke tested). |
| Editorial Notes & Emoji Reactions | WP 6.9–7.2 block/editorial Notes + reactions | ✅ Implemented | P3 | `blocks/notes.py` + `/api/posts/<post_id>/notes` & `/react` (`edit_posts`, Phase 4.3, smoke tested). |
| Random Content Redirect (`/random/`) | WP 7.2 built-in `/random/` endpoint with type/category/tag query args & filter | ✅ Implemented | P3 | `/random` & `/random/` in `app.py` with `type`/`category`/`tag` & `random.candidates` filter (Phase 4.3, smoke tested). |
| Ping/Trackback status per post | `comment_status`, `ping_status` UI toggles | 🟡 Schema Only | P2 | Columns exist in `py_posts`; no UI toggle or enforcement. |
| Extended `register_post_type()` options | `hierarchical`, `supports`, `has_archive`, `rewrite`, `taxonomies`, `show_in_rest`, `capability_type`, `menu_icon`, `labels` | 🟡 Partial | P1 | `cms/content/post_types.py` supports basic labels/urls only; add archive routes, taxonomy attachment, REST exposure, and capability mapping. |

---

### Domain 3 — Taxonomies (Categories, Tags & Custom Taxonomies)

| Feature | WordPress Equivalent | Status | Priority | Python Target / Notes |
| --- | --- | --- | --- | --- |
| Taxonomy Service & Registration API | `register_taxonomy()`, `get_taxonomies()`, hierarchical vs flat | ✅ Implemented | P1 | `cms/taxonomy/service.py` with `taxonomies.register` filter (smoke tested). |
| Categories CRUD (hierarchical) | `edit-tags.php?taxonomy=category` (name, slug, parent, description, post count, bulk delete) | ✅ Implemented | P1 | `/py-admin/edit-tags.py?taxonomy=category` & `/py-admin/term.py` (smoke tested). |
| Tags CRUD (flat) | `edit-tags.php?taxonomy=post_tag` | ✅ Implemented | P1 | `/py-admin/edit-tags.py?taxonomy=post_tag` & auto-create in post editor/API (smoke tested). |
| Default Category & Uncategorized fallback | `default_category` option, reassign posts when deleting a category | ✅ Implemented | P1 | `ensure_default_category()` protects default category & reassigns orphans (smoke tested). |
| Post ↔ Term assignment UI in editors | Category checkboxes, Tag chips/autocomplete, quick-add category | ✅ Implemented | P1 | Checkboxes + comma-separated tags in `default` & `minimal` editors via `Request.form_list()` (smoke tested; autocomplete UI optional later). |
| Term Meta API & UI | `py_termmeta`, `get_term_meta()` / `update_term_meta()` | ✅ Implemented | P2 | Backed by `database/meta.py` + Term Meta panel in `/py-admin/term.py` (smoke tested). |
| Public Taxonomy Archive pages | `/category/<slug>`, `/tag/<slug>`, `/taxonomy/<tax>/<term>` | ✅ Implemented | P1 | Paginated archive routes + `category`/`tag`/`taxonomy` template fallback chains (smoke tested). |
| Custom Taxonomy UI & Rewrite support | `register_taxonomy()` custom slug, REST, admin column, filter dropdown | 🟡 Mostly Done | P2 | Submenu, admin CRUD, archive route, and `/api/terms/<tax>` work; rewrite/admin-column polish pending. |
| Categories ↔ Tags Converter tool | Tools → Import converter | ✅ Implemented | P2 | `convert_term_taxonomy()` + button in `/py-admin/term.py` + Tools link (smoke tested). |

---

### Domain 4 — Comments, Moderation, Trackbacks & Pingbacks

| Feature | WordPress Equivalent | Status | Priority | Python Target / Notes |
| --- | --- | --- | --- | --- |
| Public Comment Submission Form & Handler | `wp-comments-post.php` | ✅ Implemented | `POST /comments` with `pycsrf`, validation, `comment_status` open/closed check, honeypot & KSES `comment` profile (Phase 2.1, smoke tested). |
| Threaded / Nested Comments Display | `comment_parent`, `max_depth`, comment pagination & sorting | ✅ Implemented | `get_comment_tree()` rendered in `default` & `minimal` themes with Reply button & synced `comment_count` (Phase 2.1, smoke tested). |
| Comment Moderation Actions | Approve, Unapprove, Mark as Spam, Trash, Restore, Delete Permanently, Quick Edit, Edit, Reply | ✅ Implemented | Full `/py-admin/edit-comments.py` queue with tabs, search, pagination, row/bulk actions, Empty Spam/Trash & `comment_shortcuts` (Phase 2.1, smoke tested). |
| Comment Auto-Close, Moderation Rules & Disallowed Keys | Discussion settings: require name/email, require login, require approval, prior-approved bypass, link-count hold, moderation keywords, disallowed keywords | ✅ Implemented | `evaluate_comment_status()` & `comments_open()` driven by Discussion options (Phase 2.1, smoke tested; Settings → Discussion UI pending Phase 2.4). |
| Anti-Spam / Akismet-style hook & Honeypot / Rate Limit | Comment flood check, hookable spam filter (`pre_comment_approved`) | ✅ Implemented | Per-IP sliding throttle (`429`), honeypot field, and `pre_comment_approved` filter (Phase 2.1, smoke tested). |
| Comment Email Notifications | Notify post author & moderators on new/pending comment | ✅ Implemented | Sends alerts via `blocks/mail.py` honoring `comments_notify` / `moderation_notify` (Phase 2.1, smoke tested). |
| Comment Meta API | `py_commentmeta`, `get_comment_meta()` / `update_comment_meta()` | ✅ Implemented | Helpers in `cms/comments/service.py` backed by `database/meta.py` (Phase 2.1, smoke tested). |
| Edit/Delete own comment & Author IP/User-Agent capture | Privacy-conscious IP/UA storage & moderation audit | 🟡 Mostly Done | IP/UA capture & owner edit/delete on `/api/comments/<id>` implemented (Phase 2.1, smoke tested). |
| Trackbacks & Pingbacks | Inbound/outbound pingback discovery, `to_ping`/`pinged` processing | ❌ Missing | P4 | Legacy feature; low priority (consider optional/disabled by default for SSRF/spam safety). |

---

### Domain 5 — Media Library & Image Processing Pipeline

| Feature | WordPress Equivalent | Status | Priority | Python Target / Notes |
| --- | --- | --- | --- | --- |
| Date-organized upload directories (`YYYY/MM`) | `uploads_use_yearmonth_folders` | ✅ Implemented | Configurable `YYYY/MM/` layout + traversal-safe `/py-content/uploads/<path:relpath>` serving route (Phase 2.2, smoke tested). |
| Image Size Generation & Responsive `srcset` | `thumbnail`, `medium`, `medium_large`, `large`, custom `add_image_size()`, `_wp_attachment_metadata`, `wp_get_attachment_image()` | 🟡 Pillow-Optional | Pure-Python dimension sniffing + `get_attachment_image()` w/ `srcset` & optional Pillow `thumbnail`/`medium`/`large` generation (Phase 2.2, smoke tested; `Pillow` not installed in this env). |
| Modern Image Formats (WebP, AVIF, HEIC) | WP 5.8–7.1 format pipeline | 🟡 Partial | P2 | WebP allowed as raw extension; no AVIF/HEIC or conversion/optimization pipeline. |
| Client-Side WASM Media Processing option | WP 7.1 browser-side resize/compress/WebP/AVIF via Web Worker | ❌ Missing | P3 | Optional progressive enhancement in upload UI (`canvas`/WASM) to reduce server CPU. |
| Built-in Image Editor | Crop, rotate, flip, scale, aspect-ratio, restore original | 🟡 Pillow-Optional | Backend `transform_image()` + Rotate/Flip buttons in `/py-admin/upload.py?item=<id>` (activates when Pillow is installed; Phase 2.2). |
| Attachment Metadata Editor | Title, Alt Text, Caption (`post_excerpt`), Description (`post_content`), File URL copy, Uploader, Uploaded-to parent, EXIF metadata | ✅ Implemented | Dedicated `/py-admin/upload.py?item=<id>` editor saving title/alt/caption/description & displaying URL/MIME/dimensions/size (Phase 2.2, smoke tested). |
| Reusable Media Picker Modal | `wp.media` modal embedded in post editors, Customizer image controls, Featured Image, Site Icon, Logo | ✅ Implemented | `GET /py-admin/media-picker.json` + modal picker wired into all 3 editors (Phase 2.2, smoke tested; Customizer hookup optional later). |
| Library Views, Filters, Pagination & Bulk Delete | Grid/List toggle, filter by MIME type (Images/Audio/Video/Docs) & Date, Unattached filter, pagination, bulk select/delete, drag-and-drop multi-file upload | ✅ Core Done | Grid/List toggle, MIME type filter, search, pagination & bulk delete implemented (Phase 2.2, smoke tested). |
| Audio / Video / PDF / Document Support & Thumbnails | MP3, WAV, OGG, MP4, WebM, DOCX, XLSX, PPTX, PDF preview thumbnail | 🟡 Mostly Done | Added MP3/WAV/OGG/MP4/WebM + HTML5 `<audio>`/`<video>` previews in edit screen (Phase 2.2, smoke tested). |
| Content/Magic-Byte Validation & Safe SVG Policy | `wp_check_filetype_and_ext()`, strict MIME sniffing | ✅ Implemented | `validate_magic_bytes()` rejects spoofed headers, binary `.txt`, and `.svg` (Phase 2.2, smoke tested). |
| Public Attachment View & Download Handling | `attachment.php` / mime templates | ❌ Missing | P2 | Optional toggle (WP 6.4+ disables attachment pages by default for new installs). |
| Big Image Threshold & Upload Chunking | `big_image_size_threshold` (2560px), streaming multipart upload | ❌ Missing | P2 | Avoid loading full multi-MB request body into RAM before checking `MAX_UPLOAD_MB`. |

---

### Domain 6 — Block Editor (Gutenberg), Shortcodes & Rich Content

| Feature | WordPress Equivalent | Status | Priority | Python Target / Notes |
| --- | --- | --- | --- | --- |
| Rich Text / Visual Editor (WYSIWYG or Markdown) | Block Editor / Classic TinyMCE | 🟡 Partial | Lightweight zero-dependency formatting toolbar + live `/content/preview` added across default, minimal & admin editors (Phase 1.4, smoke tested); full WYSIWYG/Block Editor deferred to Phase 4. |
| Block Grammar, Parser & Registry | `<!-- wp:namespace/block {"attr":...} -->`, `register_block_type()`, server-side dynamic blocks | ✅ Implemented | P3 | `blocks/registry.py`: `parse_blocks()`, `serialize_blocks()`, `register_block_type()`, `do_blocks()`, integrated with `cookie/formatting.py` (Phase 4.1, smoke tested). |
| Core Block Library | Text (Paragraph, Heading, List, Quote, Code, Preformatted, Pullquote, Table, Verse), Media (Image, Gallery, Audio, Video, Cover, File, Media & Text), Design (Buttons, Columns, Group, Row, Stack, Separator, Spacer, More), Widgets (Search, Latest Posts, Categories, Archives, Tag Cloud, Calendar, Social Icons, Shortcode), Theme/FSE (Site Logo, Title, Nav, Post Title/Content/Date/Author/Terms, Query Loop, Template Part) | 🟡 Core 23 Done | P3 | 23 core blocks registered (15 static + 8 dynamic: `spacer`, `separator`, `search`, `latest-posts`, `categories`, `archives`, `site-title`, `block`) (Phase 4.1, smoke tested); visual JS canvas editor optional. |
| Shortcode API | `[shortcode attr="val"]content[/shortcode]`, `add_shortcode()`, `do_shortcode()`, `strip_shortcodes()` | ✅ Implemented | `cookie/shortcodes.py` with built-in `[note]`, `[quote]`, `[button]`, `[caption]`, `[gallery]`, `[posts_list]`, escaping & `<pre>`/`<code>` protection (Phase 1.4, smoke tested). |
| Content Formatting Pipeline (`the_content` filters) | `wpautop` (paragraphs/`<br>`), smart quotes/typography, clickable links, safe HTML KSES filtering, lazy-load `<img>`, responsive `srcset`, shortcode expansion, oEmbed expansion | ✅ Core Pipeline Done | `cookie/formatting.py` (`wpautop`, `shortcode_unautop`, `the_content.pre`/`the_content`, render-time KSES, shortcodes, `render_excerpt`) wired across themes & API (Phase 1.4, smoke tested); smart quotes/oEmbed/`srcset` pending. |
| HTML Sanitizer (KSES equivalent) | `wp_kses()`, `wp_kses_post()`, allowed tags/attrs/protocols per role, `unfiltered_html` | ✅ Implemented | Pure-stdlib `cookie/sanitizer.py` (`post` & `comment` profiles, `unfiltered_html` bypass, obfuscated URL defense, `kses.allowed_tags` filter) enforced on save & render (Phase 1.4, smoke tested). |
| oEmbed Client & Provider | Auto-embed YouTube, Vimeo, X, SoundCloud URLs + proxy endpoint `/oembed/1.0/proxy` + expose site posts as oEmbed `/oembed/1.0/embed` | ❌ Missing | P2 | Include caching (via Transients) and SSRF guards (block private IPs). |
| Reusable / Synced Patterns Management | `wp_block` CPT, Synced vs Unsynced patterns, Pattern Categories, Theme-bundled `patterns/` auto-registration | ✅ Core Done | P2 | Starter patterns, categories, `load_theme_patterns()`, live `core/block` synced pattern rendering w/ cycle guard & `/api/blocks` CRUD (Phase 4.1, smoke tested). |
| Block Styles, Variations & Responsive Visibility | `register_block_style()`, device-specific visibility (WP 7.0) | 🟡 Partial | P3 | `register_block_style()` implemented in `blocks/registry.py` (Phase 4.1, smoke tested); responsive visibility controls pending with Global Styles. |
| Block Bindings API | Bind block attributes to `py_postmeta` / dynamic sources (WP 6.5–7.0) | ❌ Missing | P3 | Avoids custom JS for dynamic custom fields in templates. |
| Interactivity API | Reactive directives (`data-wp-*`) + server state hydration (WP 6.5+) | ❌ Missing | P3 | Optional lightweight progressive frontend runtime. |
| Always-Iframed Editor & Entity Fields / Actions API (DataForm) | WP 7.0 always-iframed canvas; WP 7.2 Entity Fields/Actions API for dynamic editor inspector sidebar | ❌ Missing | P3 | Expose post status, date, author, slug, and registered meta as schema-driven sidebar fields. |
| Content Readability Helpers | Word count, reading time, TOC, `<!--more-->` split, `<!--nextpage-->` multi-page posts | ❌ Missing | P2 | Straightforward helpers in `cms/content/`. |

---

### Domain 7 — Theme Architecture, Template Hierarchy, Full Site Editing (FSE) & Customizer

| Feature | WordPress Equivalent | Status | Priority | Python Target / Notes |
| --- | --- | --- | --- | --- |
| Complete Template Hierarchy | `front-page`, `home`, `single-{type}-{slug}`, `single-{type}`, `single`, `singular`, `page-{slug}`, `page-{id}`, custom page template, `archive`, `category-{slug/id}`, `tag-{slug/id}`, `taxonomy-{tax}-{term}`, `author-{nicename/id}`, `date`/`year`/`month`/`day`, `search`, `404`, `attachment` | 🟡 Partial | P1 | `Theme.resolve_template()` only handles `single`, `page`, `archive`, `404`, `search` → `index`. Neither bundled theme actually ships separate `single.html`, `page.html`, `archive.html`, `search.html`, or `404.html`! |
| Bundled Theme Completeness | Working search form, footer menu, sidebar widget area, `header_text`, Dashboard/Admin nav links, proper `style.css` & `assets/` | ✅ Basic Parity | P1 | Both `default` & `minimal` now ship `search.html` and render footer menus, sidebar widgets, `header_text`, Dashboard/Admin links, and SEO meta (smoke tested). |
| Customizer Live Preview of ALL Settings | Real-time update of Site Title, Tagline, Logo, Header Text, Copyright, Menus, Widgets (selective refresh), not just CSS | 🟡 Partial | P2 | `customize.js` currently live-updates only `<style id="py-customizer">`. |
| Customizer Changesets, Drafts, Scheduling, Undo/Redo & Theme Live Preview | Preview an *inactive* theme before activating; save Customizer draft / share preview link / schedule publish | ✅ Core Done | P2 | `customizer.py` changesets (`draft`/`future`/`published`/`discard`), `GET /py-admin/customize-changesets.json`, `ThemeLoader.render_theme()`, admin-only `?preview_theme=`/`?changeset_uuid=`, and Live Preview button on inactive themes (Phase 3.5, smoke tested). |
| Navigation Menus Depth | Nested sub-menus (parent/child hierarchy), menu item picker (Pages, Posts, Categories, Custom Links), multiple named menus, dynamic theme-registered menu locations (`register_nav_menus`), menu item CSS classes/target/rel/description, `nav_menu_item` model | 🟡 Core Done | P2 | Cycle-safe `build_menu_tree()`, `render_menu_html()`, `id`/`parent`/`order` fields, Quick Add picker (Pages/Posts/Categories), and `<ul class="sub-menu">` rendering on both themes implemented (Phase 3.5, smoke tested); dynamic locations & extra attributes optional. |
| Built-In Widget Catalog & Block Widgets | Search, Recent Posts, Recent Comments, Archives, Categories, Tag Cloud, Calendar, Navigation Menu, Image, Audio, Video, Gallery, Custom HTML, Text, RSS | ✅ Classic Done | P2 | 11 built-in widgets (`modules/admin/widgets_catalog.py`: `text`, `html`, `search`, `recent_posts`, `recent_comments`, `archives`, `categories`, `tag_cloud`, `calendar`, `nav_menu`, `image`) wired into `appearance.py` & `widgets.html` (Phase 3.5, smoke tested). |
| `theme.json` Design Tokens & Global Styles | Colors, gradients, typography, spacing scale, layout widths, border/shadow, responsive breakpoint controls (WP 7.1), native form element styling (WP 7.2), Style Variations (`styles/*.json`), Global Styles revisions | ✅ Core Done | P3 | `blocks/global_styles.py`: `DEFAULT_THEME_JSON` v3, `load_theme_json()`, `styles/*.json`, `wp_global_styles` + `PostRevision` revisions, CSS custom properties & `input`/`button` styling injected via `<style id="py-global-styles">` (Phase 4.2, smoke tested). |
| Full Site Editing (Site Editor) | Edit Templates, Template Parts (header/footer), Styles, Navigation, Pages, and Patterns visually in `/py-admin/site-editor.py` | ✅ Core Done | P3 | Tabbed `/py-admin/site-editor.py` for Templates, Template Parts, Global Styles, and Font Library (Phase 4.2, smoke tested). |
| Font Library | Upload local `.woff2`/`.ttf`/`.otf` fonts + browse/install Google Fonts into `py_posts` (`wp_font_family` / `wp_font_face`), generate `@font-face` CSS | ✅ Core Done | P3 | Atomic `.woff2`/`.woff`/`.ttf`/`.otf` upload (5 MB cap), URL registration, `wp_font_family` storage & `@font-face` CSS generation (Phase 4.2, smoke tested); Google Fonts browser optional. |
| Remote Theme Directory Browser & Theme Auto-Updates | Browse/search/install themes from a registry API; check updates & one-click update with rollback | ❌ Missing | P2 | Currently upload `.zip` and create child theme only. |
| Theme Feature Support Declarations & Post Thumbnails/Feeds/HTML5 | `add_theme_support()` (`title-tag`, `post-thumbnails`, `custom-logo`, `custom-header`, `custom-background`, `automatic-feed-links`, `html5`, `editor-styles`, `wp-block-styles`, `responsive-embeds`, `align-wide`) | 🟡 Partial | P2 | Only `THEME_SUPPORTS` string set exists for hiding Customize/Menus/Widgets screens. |
| Child Theme Multi-Level Safety & Delete Guard | Prevent deleting parent of *any* child theme; `get_template_directory()` vs `get_stylesheet_directory()` helpers | 🟡 Partial | P1 | Delete guard implemented in `blocks/theme_loader.py` (smoke tested); directory helpers still pending. |
| Native Admin SVG Icon API | Public reusable SVG icon registry for admin menu/bar/UI (WP 7.1–7.2) | ✅ Implemented | P3 | `blocks/icons.py` (12 accessible inline SVGs) + `GET /api/icons` (Phase 4.3, smoke tested). |
| Template Part / Partial Asset Helpers & Nested Assets | Multi-segment `/themes/<slug>/assets/<subpath>` route + cache-busting `?ver=` query strings | 🟡 Partial | P1 | Nested route `/themes/<slug>/assets/<path:filename>` implemented (smoke tested); `?ver=` cache-busting still pending. |

---

### Domain 8 — Plugin System, Must-Use Plugins & Drop-Ins

| Feature | WordPress Equivalent | Status | Priority | Python Target / Notes |
| --- | --- | --- | --- | --- |
| Plugin Architecture & Discovery | `plugins/<slug>/plugin.py` with header metadata (`PLUGIN_NAME`, `VERSION`, `AUTHOR`, `DESCRIPTION`, `REQUIRES_PYSERVER`, `REQUIRES_PLUGINS`, `LICENSE`) | ✅ Implemented | `blocks/plugin_loader.py` w/ safe AST metadata parsing (Phase 3.1, smoke tested). |
| Plugin Admin Screens | Installed Plugins (All/Active/Inactive/Must-Use/Drop-ins tabs, search, bulk Activate/Deactivate/Delete), Add Plugin (`.zip` upload + optional directory search) | ✅ Implemented | `/py-admin/plugins.py` & `/py-admin/plugin-install.py` (Phase 3.1, smoke tested). |
| Plugin Lifecycle Hooks | `register_activation_hook`, `register_deactivation_hook`, `register_uninstall_hook` (`uninstall.py`) | ✅ Implemented | Injected into plugin module globals + auto-runs `uninstall.py` on delete (Phase 3.1, smoke tested). |
| Plugin File Editor | `/py-admin/plugin-editor.py` (gated by `DISALLOW_FILE_EDIT` & `edit_plugins` cap) | ✅ Implemented | Atomic writes, `ast.parse` check, traversal guard (Phase 3.1, smoke tested). |
| Must-Use Plugins (`mu-plugins/`) | Auto-loaded on every request, cannot be deactivated in admin UI | ✅ Implemented | Auto-loaded via `load_mu_plugins()` & listed on Must-Use tab (Phase 3.1, smoke tested). |
| Drop-Ins | `db.py` (DB override), `object-cache.py` (Redis/Memcached), `advanced-cache.py` (page cache), `maintenance.py` (maintenance page), `fatal-error-handler.py` | 🟡 Discovery Done | `discover_dropins()` recognizes all 5 slots & displays them in admin UI (Phase 3.1, smoke tested). |
| Plugin Dependency Resolution & Safe Boot | `Requires Plugins` check; disable crashing plugin automatically on exception | ✅ Implemented | Bidirectional `REQUIRES_PLUGINS` check + Recovery Mode auto-pause & email (Phase 3.1, smoke tested). |
| `DISALLOW_FILE_MODS` Flag | Disable zip uploads/installs/updates/file edits in immutable deployments | ✅ Implemented | Added in `core/config.py` and enforced in `modules/admin/plugins.py` (Phase 3.1, smoke tested). |

---

### Domain 9 — Admin Panel (`wp-admin`) & Settings Hub

| Feature | WordPress Equivalent | Status | Priority | Python Target / Notes |
| --- | --- | --- | --- | --- |
| **Settings → General** (full) | Site Title, Tagline, Site Address/URL, Admin Email (w/ change verification), Membership checkbox, New User Default Role, Site Language, Timezone, Date Format, Time Format, Week Starts On | ✅ Mostly Done | P1 | Added `site_url` (validated), `admin_email`, `timezone_string`, `date_format`, `time_format`, `start_of_week`, membership & `default_role` (Phase 2.4, smoke tested); site language deferred to i18n. |
| **Settings → Writing** | Default Post Category, Default Post Format, Post via Email (optional), Update Services | ✅ Implemented | P1 | `/py-admin/options-writing.py` via declarative Settings API (Phase 2.4, smoke tested). |
| **Settings → Reading** | Homepage displays (Latest posts vs Static page + Posts page), Blog pages show at most N, Syndication feeds show N, Feed full text vs excerpt, Search engine visibility (`blog_public`) | ✅ Implemented | P1 | `/py-admin/options-reading.py` wired to static front page & posts page routing, feeds & sitemaps (Phase 2.4, smoke tested). |
| **Settings → Discussion** | Pingbacks/comments defaults, require name/email, require login, auto-close after N days, nested depth, comment pagination, email alerts, moderation queue, hold link threshold, disallowed keys, Avatars toggle/rating/default | ✅ Core Done | P1 | `/py-admin/options-discussion.py` wired directly to `cms/comments/service.py` (Phase 2.4, smoke tested). |
| **Settings → Media** | Thumbnail/Medium/Large dimensions + crop toggle, Organize uploads in `YYYY/MM` folders | ✅ Implemented | P1 | `/py-admin/options-media.py` wired to `cms/media/service.py` (Phase 2.4, smoke tested). |
| **Settings → Permalinks** | Plain, Day & name, Month & name, Numeric, Post name, Custom structure, Category base, Tag base | ✅ Implemented | P1 | `/py-admin/options-permalink.py` with presets & custom pattern wired to `cms/routing/rewrites.py` (Phase 2.4, smoke tested). |
| **Settings → Privacy** | Choose/create Privacy Policy page + built-in Privacy Policy guide generator | ✅ Implemented | P2 | `/py-admin/options-privacy.py` with page picker & one-click draft creator (Phase 2.4, smoke tested). |
| **Settings → Connectors** (WP 7.0) | Central provider API key/connector management for AI & external services | ✅ Implemented | P3 | `/py-admin/options-connectors.py` + encrypted `py_options._connectors` store + `/api/connectors` (Phase 4.4, smoke tested). |
| **Settings API** (Developer) | `register_setting()`, `add_settings_section()`, `add_settings_field()`, automatic rendering/CSRF/sanitization | ✅ Implemented | P2 | `modules/admin/settings.py` declarative registry + `settings.saved` hook (Phase 2.4, smoke tested). |
| **Dashboard Widgets API** | `wp_add_dashboard_widget()`, Welcome panel, collapsible/reorderable per-user layout, Site Health Status widget | 🟡 Partial | P2 | Dashboard cards are currently hardcoded in `templates/admin/index.html`. |
| **Updates Center** | `/py-admin/update-core.py` (core/theme/plugin/translation updates, check now, auto-update toggles) | ❌ Missing | P2 | Ties into Domain 20 Updater. |
| **Screen Options & Contextual Help Tabs** | Per-screen per-user columns, pagination count, view mode, inline help drawer | ❌ Missing | P2 | Persisted in `py_usermeta`. |
| **Admin AJAX & Admin Post Handlers** | `admin-ajax.php` (`action` dispatch w/ auth + `nopriv` hooks) & `admin-post.php` | ❌ Missing | P2 | Standardized endpoints for plugins/themes without manually wiring routes. |
| **Frontend Admin Toolbar (Admin Bar)** | Rendered on public pages for logged-in users (`show_admin_bar_front`), quick Edit Post/Page, Customize, New, Search | ❌ Missing | P2 | Currently top bar only appears inside `/py-admin/`. |
| **DataViews & DataForm Admin UI** (WP 6.5–7.2) | Sortable/filterable table + grid + list views with persistent view configs & schema-driven forms | ❌ Missing | P3 | Modern replacement for legacy list tables. |
| **Command Palette** (WP 6.3+) | `Ctrl+K` / `Cmd+K` quick-jump navigation & action runner across admin/editor | ✅ Implemented | P3 | Capability-filtered `GET /api/commands` + zero-dep `Ctrl+K` modal in `templates/admin/layout.html` (Phase 4.3, smoke tested). |
| **Maintenance Mode** | `py_options.maintenance` flag already seeded in `init_db.py`! Return `503` + `Retry-After` to visitors while allowing admins through | ✅ Implemented | P1 | Enforced via `_MaintenanceMiddleware` in `app.py` (smoke tested). |
| **Editor Access & Capability Filtering in `/py-admin`** | Editors/Authors/Contributors access allowed screens; hide unauthorized sidebar links | ✅ Implemented | P1 | Implemented in `modules/admin/menu.py`, `modules/admin/routes.py`, and `templates/admin/index.html` (smoke tested). |
| **Mobile-Responsive Admin Sidebar & Notices** | Dismissible notices, persistent per-user welcome/notice state, mobile drawer | 🟡 Partial | P2 | Basic CSS media query folds sidebar to 36px icons only. |

---

### Domain 10 — Tools, Site Health, Import/Export & Privacy/GDPR

| Feature | WordPress Equivalent | Status | Priority | Python Target / Notes |
| --- | --- | --- | --- | --- |
| **Site Health** | `/py-admin/site-health.py` — Status checks (Python version, DB version, HTTPS, debug mode, writable uploads, cron running, session store, security headers, outdated dependencies, REST health) + Debug Info copy-to-clipboard | ✅ Implemented | P2 | `modules/admin/tools_services.py`, `/py-admin/site-health.py`, `/api/site-health`, `/wp-json/wp-site-health/v1/tests` (Phase 3.3, smoke tested). |
| **Export (WXR XML)** | `/py-admin/export.py` — Export all or filtered (posts/pages/CPTs by author, date, status, category) as WordPress eXtended RSS (WXR) XML | ✅ Implemented | P2 | WXR 1.2 export of posts, pages, authors, categories, tags & `postmeta` (`modules/admin/tools_services.py`, Phase 3.3, smoke tested). |
| **Import** | `/py-admin/import.py` — WXR XML importer (with author mapping & attachment download), RSS importer, Markdown/CSV importer | 🟡 Core Done | P2 | WXR 1.2 XML importer (file upload or paste, XXE DTD/ENTITY guard, category/tag/`postmeta` import) implemented (Phase 3.3, smoke tested); attachment download & RSS/Markdown/CSV importers optional. |
| **GDPR Export Personal Data** | `/py-admin/export-personal-data.py` (`user_request` CPT, `request-pending` email confirmation, ZIP/HTML report via hooks) | 🟡 Core Done | P2 | Immediate JSON export (omits `_application_passwords`) + `privacy.export_personal_data` filter implemented (Phase 3.3, smoke tested); `user_request` email confirmation workflow optional. |
| **GDPR Erase Personal Data** | `/py-admin/erase-personal-data.py` (anonymize/erase user comments, meta, plugin data) | ✅ Implemented | P2 | Anonymizes profile, non-`_` `user_meta`, and comment PII + `privacy.erase_personal_data` hook (Phase 3.3, smoke tested). |
| **Available Tools / Converters** | Categories ↔ Tags converter + hookable plugin tool cards | ✅ Implemented | P2 | Upgraded 4-card Tools hub (`templates/admin/tools.html`) & 6-item sidebar menu linking Site Health, converter, Import/Export, and GDPR tools (Phase 3.3, smoke tested). |
| **Error Recovery & Safe Maintenance Page** | Custom `503` maintenance template during upgrades/migrations | ❌ Missing | P2 | Hook into `app.py` bootstrap and middleware. |

---

### Domain 11 — Complete REST API (`/wp/v2/*` & Core Namespaces)

PyServer currently exposes **only 5 routes** under `/api/*`. WordPress exposes a self-documenting, schema-driven API under `/wp-json/`.

| Namespace / Endpoint | Status | Priority | Notes |
| --- | --- | --- | --- |
| `/wp-json/` Discovery Index + JSON Schema (`OPTIONS`) | ❌ Missing | P2 | Return namespaces, routes, methods, arg schemas, site metadata. |
| `/wp/v2/posts` & `/wp/v2/posts/<id>` (full filtering, `PATCH`, `_embed`, `_fields`, `context=edit/view/embed`, `X-WP-Total`, `X-WP-TotalPages`) | 🟡 Partial | P1 | Fix `do_PATCH`, `X-Session-Token`/App Passwords, draft leak, JSON validation, `status` cap checks (`PROJECT_AUDIT.md` H3–H5). |
| `/wp/v2/posts/<id>/revisions` & `/autosaves` | ✅ Implemented (`/api/*`) | P2 | `GET /api/posts/<slug>/revisions`, `GET/POST /api/posts/<slug>/autosaves` (Phase 1.3, smoke tested). |
| `/wp/v2/pages` & `/pages/<id>` (+ `/revisions`, `/autosaves`) | ✅ Implemented (`/api/*`) | P1 | `GET/POST /api/pages`, `GET/PUT/PATCH/DELETE /api/pages/<slug>` with hierarchy (Phase 1.3, smoke tested). |
| `/wp/v2/media` & `/media/<id>` (multipart + `Content-Disposition` upload) | ✅ Implemented (`/api/*`) | P1 | `GET/POST /api/media` (multipart + raw binary) & `GET/PUT/PATCH/DELETE /api/media/<id>` (Phase 2.2, smoke tested). |
| `/wp/v2/comments` & `/comments/<id>` | ✅ Implemented (`/api/*`) | P1 | `GET/POST /api/comments`, `GET/PUT/PATCH/DELETE /api/comments/<id>` (Phase 2.1, smoke tested). |
| `/wp/v2/categories`, `/wp/v2/tags`, `/wp/v2/taxonomies`, `/wp/v2/<custom_tax>` | ✅ Implemented (`/api/*`) | P1 | `/api/taxonomies`, `/api/categories`, `/api/tags`, `/api/terms/<tax>` full CRUD + `?category=`/`?tag=` post filter (smoke tested). |
| `/wp/v2/users`, `/users/<id>`, `/users/me` | ✅ Implemented (`/api/*` & `/wp/v2/*`) | P1 | Safe public authors + admin CRUD (Phase 3.2, smoke tested). |
| `/wp/v2/users/<id>/application-passwords` | ✅ Implemented (`/api/users/me/...`) | P2 | `GET /api/users/me`, `GET/POST /api/users/me/application-passwords`, `DELETE /api/users/me/application-passwords/<uuid>` + HTTP Basic Auth (Phase 1.6, smoke tested). |
| `/wp/v2/types`, `/wp/v2/statuses` | ✅ Implemented (`/api/*` & `/wp/v2/*`) | P2 | Post types & statuses metadata discovery (Phase 3.2, smoke tested). |
| `/wp/v2/settings` (GET + POST/PUT) | ✅ Implemented (`/api/*` & `/wp/v2/*`) | P2 | Public GET + validated `manage_options` POST/PUT/PATCH (Phase 3.2, smoke tested). |
| `/wp/v2/themes`, `/wp/v2/plugins` | ✅ Implemented (`/api/*` & `/wp/v2/*`) | P2 | List & activate/deactivate themes and plugins (Phases 3.1–3.2, smoke tested). |
| `/wp/v2/search` (posts + pages + terms + CPTs, `type`/`subtype`) | 🟡 Partial | P1 | Currently searches published post titles/bodies only; escape LIKE `%`/`_`. |
| `/wp/v2/menus`, `/menu-items`, `/menu-locations` | ✅ Implemented (`/api/*` & `/wp/v2/*`) | P2 | Classic menu & locations endpoints (Phase 3.2, smoke tested). |
| `/wp/v2/sidebars`, `/widgets`, `/widget-types` | ✅ Implemented (`/api/*` & `/wp/v2/*`) | P2 | Sidebars & widgets endpoints (Phase 3.2, smoke tested). |
| `/wp/v2/blocks`, `/block-types`, `/block-patterns/patterns`, `/block-patterns/categories`, `/block-directory/search` | ✅ Core Done | P3 | `/blocks` CRUD, `/block-types`, `/block-patterns/patterns`, `/block-patterns/categories` implemented (Phase 4.1, smoke tested). |
| `/wp/v2/templates`, `/template-parts`, `/navigation`, `/global-styles`, `/font-families`, `/font-collections` | ✅ Core Done | P3 | `/templates`, `/template-parts`, `/global-styles` (+ `/revisions`), `/font-families` implemented (Phase 4.2, smoke tested). |
| `/wp/v2/batch/v1` | ✅ Implemented (`/api/*` & `/wp/v2/*`) | P3 | Up to 25 sub-requests per call w/ path & recursion guards (Phase 3.2, smoke tested). |
| `/oembed/1.0/embed` & `/oembed/1.0/proxy` | ❌ Missing | P2 | oEmbed provider & proxy. |
| `/wp-site-health/v1/*` | ✅ Implemented (`tests`) | P2 | `GET /wp-json/wp-site-health/v1/tests` & `/api/site-health` (`manage_options`, Phase 3.3, smoke tested). |
| `/wp-block-editor/v1/*` | ❌ Missing | P3 | Block editor helper endpoints (URL details, exports, nav fallback). |
| `/wp-abilities/v1/*` | ✅ Implemented | P3 | `/abilities`, `/abilities/<ns>/<name>`, `/run`, and `/mcp-tools` (Phase 4.4, smoke tested). |
| REST Auth (Application Passwords, JWT/OAuth hook, CORS preflight `OPTIONS`) | ✅ Implemented | P1 | Application Passwords Basic Auth, `X-Session-Token`, `OPTIONS` preflight & `CORS_ORIGINS` middleware (Phases 1.6 & 3.2, smoke tested). |

---

### Domain 12 — Permalinks, Syndication Feeds, Sitemaps & SEO

| Feature | WordPress Equivalent | Status | Priority | Python Target / Notes |
| --- | --- | --- | --- | --- |
| Rewrite API & Customizable Permalinks | `add_rewrite_rule()`, `%year%/%monthnum%/%day%/%postname%`, `%category%/%postname%`, numeric, plain `?p=<id>` | ✅ Implemented | `cms/routing/rewrites.py` + `router.regex()`/`set_fallback()` (Phase 2.3, smoke tested). |
| Canonical URL Redirects & Trailing-Slash Policy | `redirect_canonical()`, prevent duplicate URLs | 🟡 Mostly Done | `<link rel="canonical">` emitted across all themed views (Phase 2.3, smoke tested). |
| Old-Slug Redirects (`_wp_old_slug`) | Automatic `301` redirect when a published post's slug changes | ✅ Implemented | Recorded in `update_post()` & `301`-redirected in `single_post()` and rewrite fallback (Phase 2.3, smoke tested). |
| RSS 2.0, Atom, RDF & Comment Feeds | `/feed/`, `/feed/atom/`, `/feed/rdf/`, `/comments/feed/`, `/category/<slug>/feed/`, `/posts/<slug>/feed/`, `<link rel="alternate">` discovery | ✅ Implemented | Pure-stdlib XML in `cms/feeds.py` honoring `posts_per_rss` & `rss_use_excerpt` + discovery links (Phase 2.3, smoke tested). |
| Native XML Sitemaps | `/wp-sitemap.xml` index + posts, pages, CPTs, taxonomies, users sub-sitemaps (auto-paginated at 2000 URLs) | ✅ Implemented | `cms/sitemaps.py` index & paginated sub-sitemaps honoring `blog_public` (Phase 2.3, smoke tested). |
| Dynamic `robots.txt` | `/robots.txt` (includes `Sitemap:` URL, blocks `/py-admin/`, respects `blog_public=0`) | ✅ Implemented | `generate_robots_txt()` wired to `/robots.txt` (Phase 2.3, smoke tested). |
| Author & Date Archives | `/author/<nicename>/`, `/2026/`, `/2026/12/`, `/2026/12/31/` | ✅ Implemented | Paginated author & year/month/day archive routes in `app.py` (Phase 2.3, smoke tested). |
| Pretty Pagination URLs | `/posts/page/2/`, `/category/news/page/2/` (in addition to `?page=2`) | ✅ Implemented | `/posts/page/<n>`, `/category/<slug>/page/<n>`, `/tag/<slug>/page/<n>`, `/author/<nicename>/page/<n>` (Phase 2.3, smoke tested). |
| SEO Meta Output | `<meta name="description">`, `meta_title` rendered in `<title>` (stored but **unused** right now!), OpenGraph (`og:*`), Twitter Cards, `rel=prev/next`, robots meta tags | ✅ Implemented | `cms/seo.py` outputs canonical, shortlink, `og:*`, `twitter:*`, `robots` & feed discovery tags (Phase 2.3, smoke tested). |
| Shortlink (`?p=<id>`) | `<link rel="shortlink">` + `302` redirect | ✅ Implemented | Emitted on posts/pages + `302` redirect from `/?p=<id>` (Phase 2.3, smoke tested). |

---

### Domain 13 — Background Jobs (Cron), Email & Outbound HTTP

| Feature | WordPress Equivalent | Status | Priority | Python Target / Notes |
| --- | --- | --- | --- | --- |
| Task Scheduler (WP-Cron equivalent) | `wp_schedule_event()`, `wp_schedule_single_event()`, `wp_next_scheduled()`, `wp_unschedule_event()`, `DISABLE_WP_CRON`, `/py-cron.py` endpoint + DB-backed schedule option `cron` | ✅ Implemented | `blocks/cron.py` with DB lease, thread lock, recurring `cron.publish_scheduled` & 30-day `cron.purge_trash`, optional daemon thread, and `CRON_SECRET`-guarded `/py-cron.py` (Phase 1.5, smoke tested). |
| Email API (`send_mail`) | `wp_mail()` wrapping SMTP (`smtplib` + TLS/SSL + env vars `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `MAIL_FROM`), attachments, HTML/text multipart, pluggable `mail.send` hook | ✅ Implemented | `blocks/mail.py` with `smtp`/`log`/`memory` backends, header-injection defense, multipart/attachments, `mail.pre_send` filter & `mail.sent` hook (Phase 1.5, smoke tested). |
| Outbound HTTP API | `wp_remote_get()` / `wp_remote_post()` wrapper (`urllib.request` with timeouts, TLS verification, user-agent, SSRF private-IP guard, proxy support, redirect caps) | ✅ Implemented | `blocks/http_client.py` with private/loopback/link-local/mapped-IPv6 blocking, redirect re-validation, TLS, timeout & `max_bytes` cap (Phase 1.5, smoke tested). |

---

### Domain 14 — Caching, Performance & Search

| Feature | WordPress Equivalent | Status | Priority | Python Target / Notes |
| --- | --- | --- | --- | --- |
| Transients API | `set_transient()`, `get_transient()`, `delete_transient()` with TTL expiry | ✅ Implemented | P1 | `blocks/cache.py` storing `_transient_*` (`autoload="no"`) + object cache mirror + daily `cron.purge_transients` (Phase 3.4, smoke tested). |
| Object Cache API & Persistent Drop-In | `wp_cache_get/set/delete/flush`, group keys, pluggable Redis/Memcached backend | ✅ Implemented | P2 | In-process thread-safe LRU/TTL `MemoryCacheBackend` + `dropins/object-cache.py` `get_backend()` hook (Phase 3.4, smoke tested). |
| Page Cache Integration Hooks | Early response cache hook (`advanced-cache.py`) + invalidation on post/option/theme change | ❌ Missing | P2 | Huge throughput boost on read-heavy traffic. |
| Options Autoload Budgeting | Load `autoload='yes'` options once per request instead of N+1 `Setting.get_value()` DB queries! | ✅ Implemented | P1 | Per-connection `autoload='yes'` cache (`Setting.preload_autoload()` / `Setting.clear_cache()`, Phase 2.4, smoke tested). |
| Full-Text Search (FTS) | SQLite FTS5 / MySQL `FULLTEXT` index, relevance ranking, search across posts + pages + CPTs + excerpts/terms | ✅ Core Done | P2 | `cms/search.py`: SQLite FTS5 (`bm25` weighted + auto-sync triggers + safe sanitizer) with escaped-`LIKE` fallback across published posts & pages (Phase 3.4, smoke tested); MySQL `FULLTEXT` optional. |
| HTTP Caching & Compression | `ETag`, `Last-Modified`, `If-Modified-Since` → `304`, `Cache-Control` tuning, Gzip/Brotli response compression, static asset `?ver=` cache-busting | ✅ Core Done | P2 | Weak `ETag` + `If-None-Match` → `304` & `ENABLE_GZIP` compression (`Vary: Accept-Encoding`) in `blocks/middleware.py` + `?ver=` in `cookie/enqueue.py` (Phase 3.4, smoke tested). |
| Image Lazy Loading & Priority Hints | `loading="lazy"`, `decoding="async"`, `fetchpriority="high"` on LCP hero image | ❌ Missing | P2 | Apply in content/media rendering helpers. |
| Enqueue Scripts & Styles Registry | `wp_enqueue_script()`, `wp_enqueue_style()`, dependency ordering, footer vs head placement, deduplication, inline scripts/data | ✅ Implemented | P1 | `cookie/enqueue.py` w/ dependency sorting, cycle guard, `?ver=` & `theme.head`/`theme.footer` integration (Phase 2.4, smoke tested). |

---

### Domain 15 — Security, Hardening & Recovery Mode

*(See [PROJECT_AUDIT.md](PROJECT_AUDIT.md) for bugs in existing code: C1–C5, H3–H5, H9, M3–M5, M9–M10.)*

| Feature | WordPress Equivalent | Status | Priority | Python Target / Notes |
| --- | --- | --- | --- | --- |
| Action-Scoped Nonces | `wp_create_nonce($action)` / `wp_verify_nonce()` (expiring, per-user, per-action, GET action URLs) | ✅ Implemented | P1 | `blocks/nonces.py` (12–24h HMAC-SHA256 ticks bound to action/user/session + `nonce_url`/`nonce_field`; Phase 2.5, smoke tested). |
| Anonymous Auth Form CSRF | Nonce/double-submit cookie on `/login`, `/py-login`, `/register` | ✅ Implemented | P0 | `pycsrf` double-submit cookie added (`STRICT_ANON_CSRF` supported for hard enforcement; smoke tested). |
| Rate Limiting & Brute-Force Protection | Login/reset/API/comment throttling + temporary lockout | ✅ Implemented | P1 | `blocks/rate_limit.py` (shared `/login` & `/py-login` lockout + `/forgot-password` throttle + comment IP throttle; Phase 2.5, smoke tested). |
| Two-Factor Authentication (2FA) | TOTP / WebAuthn / backup codes (plug-in/core hookable) | ✅ Implemented (TOTP) | P2 | `modules/auth/two_factor.py` RFC 6238 TOTP + single-use SHA-256 backup codes hooked into `auth.login.allowed` (Phase 3.6, smoke tested). |
| Recovery Mode (Fatal Error Handler) | Catch unhandled theme/plugin crashes, pause offending extension, email admin signed Recovery Mode login link | ✅ Implemented | P2 | `PluginLoader` pauses crashing plugins in `_paused_plugins` & emails `admin_email` (Phase 3.1, smoke tested). |
| Security Response Headers | `Content-Security-Policy`, `X-Frame-Options`, `X-Content-Type-Options: nosniff`, `Referrer-Policy`, `Permissions-Policy`, `Strict-Transport-Security` (when HTTPS) | ✅ Implemented | P1 | `nosniff`, `SAMEORIGIN`, `Referrer-Policy`, `Permissions-Policy`, conditional `HSTS`, and optional `CSP_POLICY` in `blocks/middleware.py` (Phase 3.6, smoke tested). |
| HTTPS / `Secure` Cookie Auto-Detection | Respect TLS / `X-Forwarded-Proto: https` for `pysess` & `pyflash` cookies | ✅ Implemented | P1 | Implemented across `pysess`, `pycsrf`, and `pyflash` via `SECURE_COOKIES` (`auto`/`true`/`false`; Phase 2.5, smoke tested). |
| Filesystem Abstraction & Safe Writes | `WP_Filesystem`, atomic temp-file writes, safe unzip with real byte-count cap | 🟡 Partial | P2 | `installer._write_config` is atomic; `theme_editor` and `_save_upload` aren't. |
| Safe Template Sandbox Option / Trust Model | Restrict or disable arbitrary Python `exec()` in templates/themes where untrusted admins exist | ❌ Missing | P1 | Current `theme.py` & `TemplateEngine` run with full `__builtins__`. |
| Persistent Server-Side Session Store | DB / Redis session storage (survives restarts, multi-worker safe) | ✅ Implemented | P1 | DB-backed `SessionStore` storing SHA-256 `token_hash` in `sessions` table (`sessions.use_db(True)` in `app.py`; Phase 2.5, smoke tested). |
| Audit / Security Event Log | Track logins, failed logins, role changes, password resets, plugin/theme edits & activations | ✅ Implemented | P2 | `blocks/audit.py` (`py_audit_log`) + automatic hooks + `/py-admin/audit-log.py` (Phase 3.6, smoke tested). |
| Subresource Integrity / Checksums & Package Signing | Verify core/theme/plugin update zip SHA-256 & signatures | ❌ Missing | P2 | Required before building auto-updates. |
| `WP_DEBUG` / `WP_DEBUG_LOG` / `WP_DEBUG_DISPLAY` parity | Structured env flags hiding stack traces & raw exceptions in production | ✅ Implemented | P0 | `config.DEBUG` gates escaped error details in `core/router.py`; full traceback always logged (smoke tested). |

---

### Domain 16 — Internationalization (i18n), Localization (l10n) & Accessibility

| Feature | WordPress Equivalent | Status | Priority | Python Target / Notes |
| --- | --- | --- | --- | --- |
| Translation API (`gettext` / JSON catalogs) | `__()`, `_e()`, `_n()`, `_x()`, `load_textdomain()`, `.mo`/`.l10n.php` equivalents | ✅ Implemented | P2 | `blocks/i18n.py` with JSON/dict catalogs (`es_ES`/`ar` starter catalogs; Phase 3.6, smoke tested). |
| Site & Per-User Locale Switching | `WPLANG` / `locale` usermeta + language pack installer | 🟡 Core Done | P2 | `get_locale()`/`set_locale()` reading `locale`/`WPLANG` option (Phase 3.6, smoke tested); UI dropdown & language pack downloads optional. |
| RTL (Right-to-Left) CSS Support | `is_rtl()`, `dir="rtl"`, mirrored admin/theme stylesheets | ✅ Implemented | P2 | `is_rtl()`, `text_direction()`, `<html dir="...">`, and `[dir="rtl"]` admin layout rules (Phase 3.6, smoke tested). |
| Timezone-Aware Dates & Locale Formats | `timezone_string` / `gmt_offset`, `date_format`, `time_format`, `start_of_week`, `zoneinfo` | ✅ Implemented | P1 | `format_datetime()` using stdlib `zoneinfo` with UTC fallback & WP format tokens (Phase 3.6, smoke tested). |
| Accessibility (WCAG 2.1 AA) | Skip-to-content links, ARIA landmarks/roles, screen-reader-text helpers, keyboard focus traps on modals, color contrast checks, `wp-a11y-speak` live regions, reduced-motion CSS | 🟡 Core Done | P2 | Skip-links, `role="banner"`, `#content`/`#main-content`, `#py-a11y-speak`, `.screen-reader-text`, `:focus-visible`, and `prefers-reduced-motion` implemented (Phase 3.6, smoke tested). |

---

### Domain 17 — Database Layer, Metadata API & Migrations

| Feature | WordPress Equivalent | Status | Priority | Python Target / Notes |
| --- | --- | --- | --- | --- |
| Unified Metadata API | `add_metadata`, `get_metadata`, `update_metadata`, `delete_metadata` for `post`, `user`, `comment`, `term` | ✅ Implemented | P1 | Added `database/meta.py` (smoke tested; UI/REST integration pending). |
| Schema Versioning & Upgrade Runner | `db_version` option, incremental migrations (version N → N+1), `dbDelta` equivalent | 🟡 Partial | P1 | `init_db.py` runs ad-hoc `ALTER TABLE` checks on every startup; add versioned migrations table/option. |
| Safe Parameterized MySQL Translation & Identifier Whitelisting | `$wpdb->prepare()` without global regex/replace mangling | ✅ Implemented | P1 | Literal-safe `_translate_mysql_sql()` + `_check_ident()` added in `database/orm.py` (smoke tested). |
| Transactions & Context Manager (`with db.transaction():`) | `START TRANSACTION` / `COMMIT` / `ROLLBACK` | ✅ Implemented | P1 | Thread-local nested `transaction()` context manager added in `database/orm.py` (smoke tested). |
| Relations / Joins / `OR` / `NOT` / Subquery / `meta_query` / `tax_query` | `WP_Query`, `WP_Meta_Query`, `WP_Tax_Query`, `WP_Date_Query` | ❌ Missing | P1 | `QuerySet` only supports flat `AND` clauses on single table columns. |
| Connection Pooling & Reconnect Handling | Handle MySQL "server has gone away" (idle timeout) & concurrent threads | 🟡 Partial | P1 | `_Pool` keeps a single MySQL connection per DB without locking cursor execution across threads or auto-reconnecting. |
| Query Profiling & Slow-Query Logger (`SAVEQUERIES`) | Optional dev query count/timing debug bar | ❌ Missing | P3 | Helpful for catching N+1 queries (e.g., `Setting.get_value()`). |
| `db.backup` / `db.restore` utilities | SQL dump / import helper | ❌ Missing | P2 | Integrates with CLI (`pywp`). |
| Database Repair / Optimize Screen | `wp-admin/maint/repair.php` (`WP_ALLOW_REPAIR`) | ❌ Missing | P3 | Integrity check, orphaned meta cleanup, `ANALYZE`/`OPTIMIZE`. |

---

### Domain 18 — Multisite (Network) Architecture

| Feature | WordPress Equivalent | Status | Priority | Python Target / Notes |
| --- | --- | --- | --- | --- |
| Network Database Tables | `py_blogs`, `py_site`, `py_sitemeta`, `py_registration_log`, `py_signups` | ✅ Implemented | P4 | Created on demand by `cms/multisite.py::ensure_multisite_tables()` (Phase 5.1, smoke tested). |
| Site Resolution Middleware | Subdomain (`site1.example.com`) & Subdirectory (`/site1/`) + custom domain mapping | 🟡 Core Done | P4 | `resolve_site(host, path)` & `get_site_upload_dir()` implemented (Phase 5.1, smoke tested). |
| Super Admin Role & Network Admin UI | `/py-admin/network/` (`sites`, `users`, `themes`, `plugins`, `settings`, `updates`) | 🟡 Core Done | P4 | `/py-admin/network/sites.py` (`manage_options`, Phase 5.1, smoke tested). |
| User/Site Signup & Activation Flow | `wp-signup.php`, `wp-activate.php` | ✅ Core Done | P4 | `create_signup()` / single-use `activate_signup()` in `cms/multisite.py` (Phase 5.1, smoke tested). |
| Cross-Site Switching API | `switch_to_blog()` / `restore_current_blog()` | ✅ Implemented | P4 | Thread-local `with switch_site(blog_id):` context manager (Phase 5.1, smoke tested). |

---

### Domain 19 — AI Readiness & Modern WordPress 6.5–7.2 APIs

| Feature | WordPress Equivalent | Status | Priority | Python Target / Notes |
| --- | --- | --- | --- | --- |
| **Abilities API** (WP 6.9–7.1) | Standardized registry declaring site capabilities/actions with typed JSON input/output schemas, permission callbacks, PHP/JS/REST discovery (`/wp-abilities/v1/*`), MCP-adapter readiness | ✅ Implemented | P3 | `blocks/abilities.py` (5 core abilities, schema validation, fail-closed permissions, MCP export; Phase 4.4, smoke tested). |
| **WP AI Client & Connectors API** (WP 7.0) | Provider-agnostic LLM abstraction (OpenAI, Anthropic, Google, local) + **Settings → Connectors** central key store | ✅ Core Done | P3 | `blocks/ai_client.py` (HMAC-CTR+MAC `enc1:` secret storage, masked UI/API, pluggable transport & `remote_post()`) + `/py-admin/options-connectors.py` (Phase 4.4, smoke tested). |
| **HTML API** (WP 6.2–6.7+) | Streaming spec-compliant HTML Tag/HTML Processor (`WP_HTML_Tag_Processor`) for safe markup mutations without brittle regex | ✅ Core Done | P3 | `blocks/html_processor.py` (`HTMLTagProcessor` skipping comments/`<script>`/`<style>`, Phase 4.3, smoke tested). |
| **Script Modules & Import Maps** (WP 6.5+) | Native ES Module dependency graph & `<script type="importmap">` output | ✅ Implemented | P3 | `blocks/interactivity.py` (`register_script_module`, `render_import_map`, Phase 4.3, smoke tested). |
| **Core Bundled Default Block Theme** | Full modern block theme (equivalent to Twenty Twenty-Five / WP 7.2 *Ipsum*) | ❌ Missing | P3 | Upgrade/add a modern polished accessible default theme. |

---

### Domain 20 — Developer Tooling, Updates, Production Server & Legacy Compatibility

| Feature | WordPress Equivalent | Status | Priority | Python Target / Notes |
| --- | --- | --- | --- | --- |
| **Production WSGI/ASGI Server Support** | Apache/Nginx + PHP-FPM | 🟡 Partial | P1 | Switched to `ThreadingHTTPServer`, added `do_PATCH`/`do_HEAD`/`do_OPTIONS`, `Content-Length` cap (`413`), and `create_wsgi_app()` / `app.wsgi_app` (smoke tested). |
| **CLI Tool (`pywp`)** | WP-CLI (`wp core`, `wp db`, `wp user`, `wp post`, `wp term`, `wp option`, `wp plugin`, `wp theme`, `wp cron`, `wp cache`, `wp rewrite`, `wp search-replace`, `wp export/import`, `wp maintenance-mode`) | ✅ Core Done | P2 | `pywp.py` stdlib CLI (`--json`): `core`, `option`, `post`, `user`, `cache`, `cron`, `maintenance`, `search-replace`, `db backup/restore`, `export` (Phase 3.6, smoke tested). |
| **Core / Theme / Plugin Updater & Rollback** | Update checker API, checksum verification, backup-before-update, automatic rollback on error, auto-update toggle | ❌ Missing | P2 | Safe file swap + `maintenance` flag during upgrades. |
| **Safe Config Editor / Constants** | `wp-config-sample.php` / environment secrets / salts / secret key generation | 🟡 Partial | P1 | Add `SECRET_KEY` for signed cookies/tokens/encrypted connector secrets. |
| **Automated Test Isolation & CI Matrix** | PHPUnit + Playwright E2E + MySQL/MariaDB matrix | ✅ Core Done | P1 | `test_includes.py` fixed, `test_final.py` `style.css` write isolated, `scripts/run_all_tests.py` (35 suites) & `.github/workflows/ci.yml` (Python 3.11/3.12 SQLite) added (Phase 5.2); live MySQL/MariaDB CI job optional. |
| **Logging & Observability** | `debug.log` rotation, structured errors | 🟡 Partial | P2 | Add log rotation (`RotatingFileHandler`), fix 5xx level (`ERROR` not `WARNING`), load `.env` before reading `LOG_LEVEL`/`LOG_FILE`. |
| **Link Manager (Blogroll)** | `wp_links` table (legacy WP feature, hidden by default since WP 3.5) | ✅ Implemented | P4 | `/py-admin/link-manager.py` & `/api/links` CRUD with `clean_url()` validation (Phase 5.1, smoke tested). |
| **XML-RPC Server** | `xmlrpc.php` (MetaWeblog/Blogger/WordPress API) | ✅ Implemented (Off by Default) | P4 | `/xmlrpc.php` disabled by default (`ENABLE_XMLRPC=false` → `403`); XXE-guarded when enabled (Phase 5.1, smoke tested). |

---

## 3. Recommended Phased Python Implementation Roadmap

Building full WordPress parity all at once is massive. The sequence below orders dependencies cleanly so each phase ships a coherent, testable milestone:

### Phase 0 — Stabilize & Secure Existing Baseline (1–2 weeks)
- Fix all **P0** items in [PROJECT_AUDIT.md](PROJECT_AUDIT.md): draft page leak, `TemplateEngine` path traversal, XSS in `500` handler, `user_url` validation, anonymous auth CSRF, failing `test_includes.py`, `templates/layout.html` `extra_styles`/`extra_css` mismatch, dead links, `ThemeLoader.switch()` duplicate hooks, `InstallerRouter` `.env` check, and `core/response.py` native binary bodies.
- Move from single-threaded `HTTPServer` to `ThreadingHTTPServer` + expose a WSGI adapter; add `do_PATCH`, `do_HEAD`, `do_OPTIONS`; add `Content-Length` cap and security headers.
- Replace `datetime.utcnow()` with timezone-aware UTC; add `SECRET_KEY`; add DB-backed session store & `autoload` options cache.
- Clean up `pyserver.db-shm`/`pyserver.db-wal`, `modules/posts/model.py`, and isolate test writes.

### Phase 1 — Core Content & Data Foundations (3–4 weeks)
- Fix `cms/content/service.py` (preserve slug on title edit, clean revision snapshots, page/CPT revisions, "Save draft" vs "Save changes", `maintenance` mode enforcement).
- Unified Metadata API (`database/meta.py`) + transactions + safe MySQL prepared-SQL adapter + `db_version` incremental migrations.
- Complete **Roles & Capabilities** (`author`, `contributor`, `subscriber`, object-level `meta_cap` ownership checks, admin user create/delete/reassign) + fix `/py-admin` editor access & unify `/login` / `/py-login`.
- Full **Content Lifecycle** (`future`, `pending`, `private`, `trash` + restore/purge, `auto-draft`, password-protected, sticky, page hierarchy, Featured Image, Custom Fields UI, bulk actions, Quick Edit, SQL pagination/filtering).
- Full **Taxonomies** (`category`, `post_tag`, custom taxonomies CRUD, assignment UI, archive pages, term meta).
- **Rich Content Pipeline**: safe HTML sanitizer (KSES equivalent), Shortcode API, `wpautop`, rich-text/Markdown editor, `meta_title`/`meta_desc` rendering.

### Phase 2 — Interactive CMS, Media, Email & Discovery (3–4 weeks)
- **Comments System**: public submission, threaded replies, moderation queue (Approve/Pending/Spam/Trash/Reply/Edit), spam rules, rate limit, email notifications.
- **Media Pipeline**: `YYYY/MM` folders, Pillow thumbnail/medium/large + WebP/AVIF + `srcset`, metadata editor (alt/caption/desc), magic-byte validation, reusable media picker modal, image crop/rotate editor, bulk actions.
- **Email (`smtplib`), Outbound HTTP (`urllib` + SSRF guard) & Cron (`blocks/cron.py`)**: password reset, email verification, scheduled `future` post publishing, 30-day trash purge, transient GC.
- **Rewrite API & Discovery**: Permalink settings, canonical redirects, `_wp_old_slug` `301`, RSS/Atom/RDF/comment feeds, XML sitemaps, `robots.txt`, Author/Date archives.
- **Complete Settings Screens**: General, Writing, Reading, Discussion, Media, Permalinks, Privacy + `Settings API` + `Enqueue` script/style registry.
- **Bundled Theme Parity**: dedicated `single.html`, `page.html`, `archive.html`, `search.html` (with form!), `404.html`, footer menu, sidebar widgets, `header_text`, Dashboard/Admin links.

### Phase 3 — Extensibility, Operations & Complete REST API (3–4 weeks)
- **Plugin System**: `plugins/`, lifecycle hooks, zip installer, Plugin File Editor, `mu-plugins/`, drop-ins, `DISALLOW_FILE_MODS`, Recovery Mode.
- **Complete REST API (`/wp-json/wp/v2/*`)**: discovery index, JSON schemas, pages, media, comments, categories, tags, taxonomies, users, revisions, autosaves, menus, widgets, settings write, batching, Application Passwords, CORS.
- **Tools & Compliance**: Site Health (+ REST), WXR XML Export & Import (real WP interoperability!), Categories↔Tags converter, GDPR Personal Data Export/Erase.
- **Transients & Object Cache (Redis drop-in)**, HTTP `ETag`/`304`/Gzip, FTS search (FTS5 / MySQL `FULLTEXT`).
- **Customizer Upgrades & Navigation/Widgets Depth**: nested menus, built-in widgets, live preview of all settings, preview inactive themes, changesets/drafts.
- **CLI (`pywp`)**, **i18n/l10n** (`gettext`/JSON + RTL + `zoneinfo`), **2FA**, **Audit Log**, **bcrypt `$wp$2y$`** WP 6.8+ import compatibility.

### Phase 4 — Modern Block Editor, FSE & WordPress 6.5–7.2 Parity (4–8+ weeks)
- Block serialization parser & registry (pure-Python block registration mirroring WP 7.0), core block library, pattern categories & synced patterns.
- `theme.json` design tokens, Global Styles (with responsive controls & form styling), Site Editor (Templates & Template Parts), Font Library.
- HTML API streaming processor, Interactivity API, Block Bindings API, Script Modules / Import Maps.
- DataViews / DataForm admin screens, Entity Fields/Actions API, Command Palette, Admin SVG Icon API, editorial Notes & reactions, `/random/`.
- **Abilities API** (`/wp-abilities/v1/*` + MCP adapter) & **AI Client / Connectors API** (`Settings → Connectors`).

### Phase 5 — Optional Network & Legacy Features
- **Multisite Network** (`py_blogs`, `py_site`, `py_sitemeta`, `py_registration_log`, `py_signups`, Super Admin, domain mapping, site signup/activation).
- **Links Manager** (`py_links` UI) and optional **XML-RPC** (disabled by default).
