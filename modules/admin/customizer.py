"""
modules/admin/customizer.py – WordPress-style live Customizer.

Everything is data-driven and open to hooks/filters (see docs/THEME_MANUAL.md):

Filters
  customizer.sections (sections, request)   add / remove / re-order panels
  customizer.controls (controls, section_id, request)   add / change controls in a panel
  customizer.fonts (fonts)                  add font choices
  customizer.sanitize (value, control)      final clean-up of one value; raise ValueError(msg) to reject
  customizer.values (values)                change the saved/previewed values before use
  customizer.css (css, values)              change the generated CSS
  customizer.head (html, values)            add tags to <head> (favicon is added here)
  customizer.context (ctx, values)          add template variables for themes
  customizer.preview_url (url, request)     page shown in the preview frame

Actions
  customizer.before_save (values, request)  runs after validation, before values are stored
  customizer.saved (values, request)        runs after values are stored
"""

from __future__ import annotations

import html as html_lib
import json
import re
import threading
import uuid as _uuid
from datetime import datetime, timezone

from cookie.hooks import hooks
from cms.settings.model import Setting

_preview_tls = threading.local()
_CHANGESETS_KEY = "customizer_changesets"


def preview_override_values(values: dict | None):
    """Temporarily overlay Customizer values for the current thread (used by live preview)."""
    class _Ctx:
        def __enter__(self_inner):
            self_inner._prev = getattr(_preview_tls, "values", None)
            _preview_tls.values = dict(values) if values is not None else None
            return self_inner
        def __exit__(self_inner, exc_type, exc, tb):
            _preview_tls.values = self_inner._prev
    return _Ctx()

FONTS = {
    "": ("Theme default", ""),
    "system": ("System UI", 'system-ui,-apple-system,"Segoe UI",Roboto,Arial,sans-serif'),
    "serif": ("Serif (Georgia)", 'Georgia,"Times New Roman",serif'),
    "sans": ("Sans-serif (Helvetica)", '"Helvetica Neue",Helvetica,Arial,sans-serif'),
    "humanist": ("Humanist (Trebuchet)", '"Trebuchet MS","Lucida Grande",sans-serif'),
    "mono": ("Monospace", 'ui-monospace,Consolas,"Courier New",monospace'),
}
BG_PRESETS = {"fill": "Fill Screen", "fit": "Fit to Screen", "repeat": "Repeat", "custom": "Custom"}
POSITIONS = ["top left", "top", "top right", "left", "center", "right", "bottom left", "bottom", "bottom right"]
_COLOR = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")
_URL_BAD = re.compile(r"""[\s"'()<>\\]""")


def clean_url(value: str) -> str | None:
    value = value.strip()
    if not value:
        return ""
    if _URL_BAD.search(value) or not (value.startswith("/") or value.startswith(("http://", "https://"))):
        return None
    return value


def control(key: str, label: str, kind: str = "text", default: str = "", help: str = "",
            choices: dict | None = None) -> dict:
    """Build a control dict. kinds: text, url, image, color, textarea, select, checkbox, position, html."""
    return {"key": key, "label": label, "type": kind, "default": default, "help": help,
            "choices": list((choices or {}).items())}


def section(id: str, title: str, controls: list[dict] | None = None, priority: int = 50,
            link: str = "", description: str = "") -> dict:
    """A panel. Give *link* to make it a shortcut to another admin screen instead of a form."""
    return {"id": id, "title": title, "controls": list(controls or []), "priority": priority,
            "link": link, "description": description}


def builtin_sections() -> list[dict]:
    fonts = {k: v[0] for k, v in hooks.apply_filters("customizer.fonts", dict(FONTS)).items()}
    return [
        section("identity", "Site Identity", priority=10, controls=[
            control("cz_header_logo", "Logo", "image", help="A file from the Media Library, e.g. /py-content/uploads/logo.png"),
            control("site_name", "Site Title"),
            control("site_tagline", "Tagline"),
            control("cz_site_icon", "Site Icon", "image",
                    help="Shown in browser tabs and bookmarks. Square, at least 512 by 512 pixels."),
        ]),
        section("colors", "Colors", priority=20, controls=[
            control("cz_bg_color", "Background Color", "color"),
            control("cz_accent", "Color Scheme", "color", help="Accent colour for links."),
            control("cz_header_bg", "Header Background Color", "color"),
            control("cz_copyright_color", "Copyright Text Color", "color"),
        ]),
        section("fonts", "Fonts", priority=25, controls=[
            control("cz_body_font", "Body font", "select", choices=fonts),
            control("cz_heading_font", "Heading font", "select", choices=fonts),
        ]),
        section("header_image", "Header Image", priority=30, controls=[
            control("cz_header_image", "Header image", "image", help="Recommended size: 1600 x 230 pixels."),
            control("cz_header_image_hide", "Hide image", "checkbox"),
            control("cz_header_text", "Header text", "text", help="Available to themes as header_text."),
        ]),
        section("background_image", "Background Image", priority=40, controls=[
            control("cz_bg_image", "Background Image", "image"),
            control("cz_bg_preset", "Preset", "select", "fill", choices=BG_PRESETS),
            control("cz_bg_position", "Image Position", "position", "center"),
        ]),
        section("menus", "Menus", priority=50, link="/py-admin/nav-menus.py"),
        section("widgets", "Widgets", priority=55, link="/py-admin/widgets.py"),
        section("footer", "Footer Copyright Text", priority=60, controls=[
            control("cz_copyright", "Copyright text", "textarea", help="Shown in the footer as copyright_text."),
        ]),
        section("css", "Additional CSS", priority=70, controls=[
            control("cz_custom_css", "Additional CSS", "textarea", help="Added to every page after the theme styles."),
        ]),
    ]


def get_sections(request=None) -> list[dict]:
    """All sections with their controls, after the customizer.* filters have run."""
    sections = hooks.apply_filters("customizer.sections", builtin_sections(), request)
    for s in sections:
        s["controls"] = hooks.apply_filters("customizer.controls", list(s.get("controls", [])), s["id"], request)
    return sorted(sections, key=lambda s: s.get("priority", 50))


def all_controls(request=None) -> list[dict]:
    return [c for s in get_sections(request) for c in s["controls"]]


# ── Values ───────────────────────────────────────────────────────────────────

def saved_values(request=None) -> dict:
    values = {c["key"]: Setting.get_value(c["key"], c.get("default", "")) or c.get("default", "")
              for c in all_controls(request)}
    overlay = getattr(_preview_tls, "values", None)
    if overlay:
        values.update(overlay)
    return hooks.apply_filters("customizer.values", values)


def sanitize(ctrl: dict, raw: str) -> str:
    """Clean one submitted value; raises ValueError with a user-facing message."""
    kind, label = ctrl["type"], ctrl["label"]
    raw = raw or ""
    if kind == "color":
        raw = raw.strip()
        if raw and not _COLOR.match(raw):
            raise ValueError(f"{label}: use a hex colour such as #3858e9.")
    elif kind in ("url", "image"):
        cleaned = clean_url(raw)
        if cleaned is None:
            raise ValueError(f"{label}: enter a path starting with / or an http(s) address.")
        raw = cleaned
    elif kind in ("select", "position"):
        allowed = POSITIONS if kind == "position" else [v for v, _ in ctrl["choices"]]
        if raw not in allowed:
            if kind == "position" and not raw:
                raw = ctrl.get("default", "center")
            else:
                raise ValueError(f"{label}: choose one of the listed options.")
    elif kind == "checkbox":
        raw = "1" if raw in ("1", "on", "true") else ""
    elif kind == "textarea":
        raw = raw[:20000]
    else:
        raw = raw.strip()[:200]
    return hooks.apply_filters("customizer.sanitize", raw, ctrl)


def save(form: dict, request=None) -> tuple[dict, list[str]]:
    """Validate every control present in *form* and store the values. Returns (saved, errors)."""
    values, errors = {}, []
    for ctrl in all_controls(request):
        if ctrl["type"] == "html" or (ctrl["key"] not in form and ctrl["type"] != "checkbox"):
            continue
        try:
            values[ctrl["key"]] = sanitize(ctrl, form.get(ctrl["key"], ""))
        except ValueError as exc:
            errors.append(str(exc))
    if errors:
        return {}, errors
    hooks.run_hook("customizer.before_save", values, request)
    for key, value in values.items():
        Setting.set_value(key, value)
    hooks.run_hook("customizer.saved", values, request)
    return values, []


def preview_values(form: dict, request=None) -> dict:
    """Saved values overlaid with unsaved ones from the panel (invalid entries are ignored)."""
    values = saved_values(request)
    for ctrl in all_controls(request):
        if ctrl["key"] in form or ctrl["type"] == "checkbox":
            try:
                values[ctrl["key"]] = sanitize(ctrl, form.get(ctrl["key"], ""))
            except ValueError:
                pass
    return hooks.apply_filters("customizer.values", values)


# ── Changesets (draft / scheduled / published) ───────────────────────────────

def _load_changesets() -> dict[str, dict]:
    try:
        raw = json.loads(Setting.get_value(_CHANGESETS_KEY, "{}") or "{}")
        return raw if isinstance(raw, dict) else {}
    except (ValueError, TypeError):
        return {}


def _save_changesets(data: dict[str, dict]) -> None:
    Setting.set_value(_CHANGESETS_KEY, json.dumps(data, sort_keys=True), group="customizer", autoload="no")


def list_changesets(status: str | None = None) -> list[dict]:
    items = list(_load_changesets().values())
    if status:
        items = [c for c in items if c.get("status") == status]
    items.sort(key=lambda c: c.get("updated_at", ""), reverse=True)
    return items


def get_changeset(changeset_uuid: str) -> dict | None:
    if not changeset_uuid:
        return None
    return _load_changesets().get(changeset_uuid.strip())


def delete_changeset(changeset_uuid: str) -> bool:
    data = _load_changesets()
    if changeset_uuid not in data:
        return False
    del data[changeset_uuid]
    _save_changesets(data)
    return True


def save_changeset(
    form: dict,
    *,
    status: str = "draft",
    changeset_uuid: str = "",
    theme: str = "",
    author_id: int | None = None,
    publish_at: str = "",
    request=None,
) -> tuple[dict | None, list[str]]:
    if status not in ("draft", "future", "publish"):
        status = "draft"
    values, errors = {}, []
    for ctrl in all_controls(request):
        if ctrl["type"] == "html" or (ctrl["key"] not in form and ctrl["type"] != "checkbox"):
            continue
        try:
            values[ctrl["key"]] = sanitize(ctrl, form.get(ctrl["key"], ""))
        except ValueError as exc:
            errors.append(str(exc))
    if errors:
        return None, errors

    cid = (changeset_uuid or "").strip() or _uuid.uuid4().hex
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    data = _load_changesets()
    existing = data.get(cid, {})
    merged_values = dict(existing.get("values", {}))
    merged_values.update(values)

    record = {
        "uuid": cid,
        "status": "published" if status == "publish" else status,
        "values": merged_values,
        "theme": theme or existing.get("theme", ""),
        "author_id": author_id if author_id is not None else existing.get("author_id"),
        "publish_at": (publish_at or existing.get("publish_at", "")).strip(),
        "updated_at": now_iso,
    }
    if status == "publish":
        hooks.run_hook("customizer.before_save", merged_values, request)
        for key, value in merged_values.items():
            Setting.set_value(key, value)
        hooks.run_hook("customizer.saved", merged_values, request)
    data[cid] = record
    _save_changesets(data)
    return record, []


def publish_changeset(changeset_uuid: str, request=None) -> dict | None:
    record = get_changeset(changeset_uuid)
    if not record:
        return None
    values = dict(record.get("values", {}))
    hooks.run_hook("customizer.before_save", values, request)
    for key, value in values.items():
        Setting.set_value(key, value)
    hooks.run_hook("customizer.saved", values, request)
    data = _load_changesets()
    record["status"] = "published"
    record["updated_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    data[changeset_uuid] = record
    _save_changesets(data)
    return record


def publish_due_changesets() -> list[str]:
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    published = []
    for cs in list_changesets(status="future"):
        due = (cs.get("publish_at") or "").replace("T", " ")[:19]
        if due and due <= now_iso:
            publish_changeset(cs["uuid"])
            published.append(cs["uuid"])
    return published


# ── Output ───────────────────────────────────────────────────────────────────

def build_css(values: dict | None = None) -> str:
    v = saved_values() if values is None else values
    rules = []

    def color(key):
        return v.get(key, "") if _COLOR.match(v.get(key, "") or "") else ""

    if color("cz_accent"):
        rules.append(f":root{{--accent:{color('cz_accent')}}}a{{color:{color('cz_accent')}}}")
    for key, selector in (("cz_body_font", "body"), ("cz_heading_font", "h1,h2,h3,h4,h5,h6")):
        font = hooks.apply_filters("customizer.fonts", dict(FONTS)).get(v.get(key, "") or "", FONTS[""])[1]
        if font:
            rules.append(f"{selector}{{font-family:{font}}}")
    if color("cz_bg_color"):
        rules.append(f"body{{background-color:{color('cz_bg_color')}}}")
    if v.get("cz_bg_image") and clean_url(v["cz_bg_image"]):
        preset = v.get("cz_bg_preset") or "fill"
        position = v.get("cz_bg_position") if v.get("cz_bg_position") in POSITIONS else "center"
        size, repeat, attach = {
            "fill": ("cover", "no-repeat", "fixed"), "fit": ("contain", "no-repeat", "fixed"),
            "repeat": ("auto", "repeat", "scroll"), "custom": ("auto", "no-repeat", "scroll"),
        }.get(preset, ("cover", "no-repeat", "fixed"))
        rules.append(f"body{{background-image:url('{v['cz_bg_image']}');background-size:{size};"
                     f"background-repeat:{repeat};background-attachment:{attach};background-position:{position}}}")
    header_rules = []
    if color("cz_header_bg"):
        header_rules.append(f"background-color:{color('cz_header_bg')}")
    if v.get("cz_header_image") and not v.get("cz_header_image_hide") and clean_url(v["cz_header_image"]):
        header_rules.append(f"background-image:url('{v['cz_header_image']}');background-size:cover;background-position:center")
    if header_rules:
        rules.append(f"body>header,#masthead,.site-header{{{';'.join(header_rules)}}}")
    if color("cz_copyright_color"):
        rules.append(f"body>footer,.site-footer,.py-copyright{{color:{color('cz_copyright_color')}}}")
    custom = (v.get("cz_custom_css", "") or "").replace("</", "<\\/")
    if custom.strip():
        rules.append(custom)
    return hooks.apply_filters("customizer.css", "\n".join(rules), v)


def head_html(values: dict | None = None) -> str:
    v = saved_values() if values is None else values
    out = ""
    icon = v.get("cz_site_icon", "")
    if icon and clean_url(icon):
        out += f'<link rel="icon" href="{html_lib.escape(icon, quote=True)}">'
    return hooks.apply_filters("customizer.head", out, v)


def template_context(ctx: dict) -> dict:
    v = saved_values()
    ctx["header_text"] = v.get("cz_header_text", "")
    ctx["header_logo"] = v.get("cz_header_logo", "")
    ctx["header_image"] = "" if v.get("cz_header_image_hide") else v.get("cz_header_image", "")
    ctx["site_icon"] = v.get("cz_site_icon", "")
    ctx["copyright_text"] = v.get("cz_copyright", "")
    return hooks.apply_filters("customizer.context", ctx, v)
