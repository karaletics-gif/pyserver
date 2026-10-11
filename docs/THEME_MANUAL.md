# PyServer Theme Module – User Manual

This manual covers everything about themes: installing and switching them, the Customizer, building your own theme, and changing any behaviour through **hooks** (actions) and **filters**.

## Contents

1. [Concepts](#1-concepts)
2. [Managing themes](#2-managing-themes)
3. [The Customizer](#3-the-customizer)
4. [Anatomy of a theme](#4-anatomy-of-a-theme)
5. [Templates and variables](#5-templates-and-variables)
6. [Hooks and filters – the basics](#6-hooks-and-filters--the-basics)
7. [Theme hooks and filters reference](#7-theme-hooks-and-filters-reference)
8. [Customizer hooks and filters reference](#8-customizer-hooks-and-filters-reference)
9. [Cookbook](#9-cookbook)
10. [Troubleshooting](#10-troubleshooting)

---

## 1. Concepts

- A **theme** is a folder in `themes/<slug>/` with templates, assets and a `theme.py` (the equivalent of WordPress's `functions.php`).
- Only **one theme is active** at a time. Activating a theme deactivates the others.
- A **child theme** inherits a parent theme and overrides only what it needs.
- Site-wide settings made in the Customizer are stored in the database, so they **survive theme switches** and apply to every theme.
- Nearly everything is customizable through **filters** (change a value and return it) and **hooks** (run code at a moment in time). Hook registration lives in the shared registry: `from cookie.hooks import hooks`. Inside `theme.py` the `hooks` object is already available.

## 2. Managing themes

Open **Appearance → Themes** (`/py-admin/themes.py`).

| Task | How |
| --- | --- |
| See installed themes | The grid shows screenshot, name, version, author and the parent of child themes. The active theme is listed first. |
| Search | Use the search box (matches name and description). |
| Activate | Click **Activate** on a theme card. The previous theme becomes inactive. |
| Install | **Appearance → Add Theme**, upload a `.zip` (max `MAX_THEME_ZIP_MB`, default 20 MB). Tick *Activate* to switch immediately. |
| Create a child theme | **Add Theme → Create child theme**, choose a parent and a name. |
| Delete | **Delete** on an inactive theme. The active theme and the parent of the active theme cannot be deleted. |
| Edit files | **Appearance → Theme File Editor**. Python files are syntax-checked on save. Disable with `DISALLOW_FILE_EDIT=true` in `.env`. |

**Zip format:** a single folder (or the files directly) containing `theme.py` and `index.html`. Optional `screenshot.png`. Unsafe paths, symlinks, oversized archives and duplicate names are rejected.

## 3. The Customizer

Open **Appearance → Customize** (`/py-admin/customize.py`). The left panel lists sections; the right side is a live preview of your site.

| Section | Controls |
| --- | --- |
| **Site Identity** | Logo, Site Title, Tagline, Site Icon (favicon). |
| **Colors** | Background Color, Color Scheme (link/accent colour), Header Background Color, Copyright Text Color. |
| **Fonts** | Body font and heading font. |
| **Header Image** | Header image, *Hide image*, header text. |
| **Background Image** | Image, Preset (Fill Screen, Fit to Screen, Repeat, Custom) and a 3×3 Image Position grid. |
| **Menus** | Shortcut to the menu editor. |
| **Widgets** | Shortcut to the widget editor. |
| **Footer Copyright Text** | Text shown in the footer. |
| **Additional CSS** | CSS added after the theme styles. |

How to use it:

1. Click a section, change a control. Colours, fonts, images and CSS update **instantly** in the preview.
2. The status shows **Draft** while changes are unsaved. Click **Publish** to save them; the preview then reloads.
3. Use **Desktop / Tablet / Mobile** to check responsive layouts, and **Hide Controls** to see more of the page.
4. Leaving the page with unsaved changes asks for confirmation.

Notes:

- Image controls take a path or address such as `/py-content/uploads/logo.png`. Upload the file first in the Media Library. Only paths starting with `/` and `http(s)://` addresses are accepted.
- Colours must be hex values (`#3858e9` or `#38e`).
- Invalid values are reported and **nothing** is saved until all values are valid.
- A theme can hide the screen with `THEME_SUPPORTS` (leave out `"customize"`).

**Making a theme use the settings.** Every theme gets the CSS automatically. Themes can also read these template variables: `header_logo`, `header_text`, `header_image`, `site_icon`, `copyright_text`, `site_name`, `site_tagline`. The bundled themes show the logo and copyright text. CSS targets `body > header`, `#masthead` or `.site-header` for header colours and `body > footer`, `.site-footer` or `.py-copyright` for the copyright colour; add one of those to your markup.

## 4. Anatomy of a theme

```
themes/mytheme/
├── theme.py          required – metadata and hooks
├── index.html        required – the fallback template
├── single.html       optional – one post
├── page.html         optional – one page
├── archive.html      optional
├── search.html       optional
├── 404.html          optional
├── editor.html       optional – the front-end post editor
├── partials/         optional – included with include("partials/x.html")
├── assets/           optional – served at /themes/mytheme/assets/<file>
└── screenshot.png    optional – shown in the theme grid
```

**Template fallbacks:** `single → page → index`, `page → single → index`, `archive → index`, `404 → index`, `search → index`.

**`theme.py` constants**

```python
THEME_NAME        = "My Theme"
THEME_VERSION     = "1.0.0"
THEME_AUTHOR      = "You"
THEME_DESCRIPTION = "What it looks like."
THEME_URL         = "https://example.com"
THEME_PARENT      = "default"                 # make it a child theme (one level only)
THEME_SUPPORTS    = {"customize", "menus", "widgets"}   # omit to support everything
THEME_WIDGET_AREAS = {"sidebar": "Sidebar", "footer": "Footer"}
```

`theme.py` runs once each time the theme is activated (and after the file editor saves it). The globals `hooks`, `theme` and `settings` are injected.

**Child themes.** A child's `theme.py` runs before the parent's, so its hooks and `ctx.setdefault(...)` values win. A template or asset with the same name in the child overrides the parent; everything else is inherited. Create one from the admin or add `THEME_PARENT = "<parent-slug>"` yourself.

## 5. Templates and variables

Templates use the PyServer engine: `<?= value ?>` (escaped), `<?=! value ?>` (raw HTML), and `<?py ... ?>` blocks (`if`, `for`, `end`).

Always available: `site_name`, `site_tagline`, `nav_links`, `footer_links`, `current_user`, `csrf_token`, `posts`, `post`, `page`, `page_title`, `query`, `results`, pagination (`current_page`, `total_pages`, `prev_page`, `next_page`), `menus`, `widgets`, `header_logo`, `header_text`, `header_image`, `site_icon`, `copyright_text`, and theme info (`theme`, `theme_name`, `theme_slug`, `theme_url`). Also the slots `theme_head`, `theme_body_class` and `theme_footer`:

```html
<head>...<?=! theme_head ?></head>
<body class="<?= theme_body_class ?>">
...
<footer><?=! theme_footer ?></footer>
```

Widgets: `<?=! widgets.get("sidebar", "") ?>`. Footer widgets are inserted automatically if you do not print them.

## 6. Hooks and filters – the basics

```python
# Filter: receives a value, MUST return it (changed or not).
@hooks.filter("theme.body_class", priority=10)
def add_class(classes):
    return classes + " my-class"

# Hook (action): runs code, return value ignored.
@hooks.hook("theme.after_render")
def log(template, html):
    print("rendered", template)
```

- **Priority**: lower numbers run first (default 10). Equal priorities run in registration order.
- **Remove**: `hooks.remove_filter(name, fn)` / `hooks.remove_hook(name, fn)`.
- **Inspect**: `hooks.registered_filters()` / `hooks.registered_hooks()`.
- Register from `theme.py` (active while the theme is active) or from any module/plugin (always active).
- A child theme can unhook a parent's function by importing it and calling `remove_filter`, or simply register a later filter that overwrites the value.

## 7. Theme hooks and filters reference

**Filters**

| Name | Receives → returns | Use |
| --- | --- | --- |
| `theme.context` | `ctx` dict | Add/replace variables for every template. |
| `template.<name>.context` | `ctx` dict | Same, for one template (`index`, `single`, `page`, `archive`, `search`, `404`, `editor`). |
| `theme.head` | HTML string | Extra tags for `<head>` (printed with `theme_head`). |
| `theme.body_class` | string | Classes for `<body>`. |
| `theme.footer` | HTML string | Footer scripts/markup (printed with `theme_footer`). |
| `theme.html` | final HTML | Post-process the whole page. The Customizer CSS is added here at priority 99. |
| `admin.menu`, `admin.submenu`, `admin.bar` | menu data | Change the admin sidebar and top bar. |
| `post_types.register` | dict | Add or change post types. |

**Actions**

| Name | Arguments | When |
| --- | --- | --- |
| `theme.activated` | `theme` | After a theme finishes loading. |
| `theme.before_render` | `template_name, ctx` | Just before rendering. |
| `theme.after_render` | `template_name, html` | Just after rendering. |

## 8. Customizer hooks and filters reference

Every part of the Customizer is data, so you can add, remove or change anything.

**Filters**

| Name | Signature | Use |
| --- | --- | --- |
| `customizer.sections` | `(sections, request)` | Add, remove, rename or re-order sections. |
| `customizer.controls` | `(controls, section_id, request)` | Add, remove or change controls in one section. |
| `customizer.fonts` | `(fonts)` | Add font choices: `fonts["key"] = ("Label", "CSS font-family")`. |
| `customizer.sanitize` | `(value, control)` | Final clean-up of each saved/previewed value. Raise `ValueError("message")` to reject it. |
| `customizer.values` | `(values)` | Change the values used for output and preview. |
| `customizer.css` | `(css, values)` | Change the generated CSS. |
| `customizer.head` | `(html, values)` | Add tags to `<head>` (the favicon is added here). |
| `customizer.context` | `(ctx, values)` | Add template variables for themes. |
| `customizer.preview_url` | `(url, request)` | Choose which page is shown in the preview frame. |

**Actions**

| Name | Arguments | When |
| --- | --- | --- |
| `customizer.before_save` | `(values, request)` | After validation, before anything is stored. |
| `customizer.saved` | `(values, request)` | After the values are stored. |

**Helpers** (in `modules.admin.customizer`): `section(id, title, controls, priority, link, description)` and `control(key, label, kind, default, help, choices)`.
Control kinds: `text`, `url`, `image`, `color`, `textarea`, `select`, `checkbox`, `position`, `html` (raw trusted HTML, taken from `default`).
Settings are stored under the control's `key` (custom keys should start with a prefix such as `cz_`).

## 9. Cookbook

**Add a section with your own settings** (in `theme.py`):

```python
from modules.admin.customizer import section, control

@hooks.filter("customizer.sections")
def my_sections(sections, request):
    sections.append(section("social", "Social Links", priority=45, controls=[
        control("cz_twitter", "Twitter URL", "url"),
        control("cz_hero_color", "Hero colour", "color"),
    ]))
    return sections

@hooks.filter("customizer.context")           # use it in templates as <?= twitter ?>
def social_ctx(ctx, values):
    ctx["twitter"] = values.get("cz_twitter", "")
    return ctx

@hooks.filter("customizer.css")               # and in CSS, live in the preview
def hero_css(css, values):
    if values.get("cz_hero_color"):
        css += f"\n.hero{{background:{values['cz_hero_color']}}}"
    return css
```

**Add a control to an existing section**

```python
@hooks.filter("customizer.controls")
def more(controls, section_id, request):
    if section_id == "footer":
        controls.append(control("cz_credit", "Credit line"))
    return controls
```

**Remove a section** (for example, hide Additional CSS for non-developers)

```python
@hooks.filter("customizer.sections")
def drop_css(sections, request):
    return [s for s in sections if s["id"] != "css"]
```

**Validate or normalise a value**

```python
@hooks.filter("customizer.sanitize")
def check(value, ctrl):
    if ctrl["key"] == "site_name" and len(value) < 3:
        raise ValueError("Site Title: use at least 3 characters.")
    return value
```

**Add a font**

```python
@hooks.filter("customizer.fonts")
def fonts(f):
    f["rounded"] = ("Rounded", '"Nunito","Segoe UI",sans-serif')
    return f
```

**Run code on publish** (clear a cache, notify someone)

```python
hooks.add_hook("customizer.saved", lambda values, request: print("Customizer published"))
```

**Add a theme-wide class, script and context value**

```python
@hooks.filter("theme.body_class")
def cls(c): return c + " dark"

@hooks.filter("theme.footer")
def js(html): return html + '<script src="/themes/mytheme/assets/app.js"></script>'

@hooks.filter("template.single.context")
def single(ctx):
    ctx.setdefault("show_toc", True)
    return ctx
```

**Preview a different page** – `@hooks.filter("customizer.preview_url")` returning e.g. `"/posts"`.

## 10. Troubleshooting

| Problem | Cause / fix |
| --- | --- |
| "The active theme does not support Customize" | The theme's `THEME_SUPPORTS` omits `"customize"`. |
| Changes don't appear on the site | Click **Publish**; drafts only affect the preview. Hard-refresh the browser. |
| Logo/copyright don't show | The theme template must print `header_logo` / `copyright_text` (see §3 and §5). |
| Colours ignored in the header/footer | Your markup needs a matching selector (`body > header`, `.site-header`, `.py-copyright`). |
| Theme won't activate | Check the error shown; common causes are a syntax error in `theme.py`, missing `index.html`, or a missing parent theme. |
| A filter has no effect | It must **return** the value; check the name and priority, and that `theme.py` was reloaded (re-activate or save in the file editor). |
| Cannot delete a theme | It is active, or it is the parent of the active theme. |
