"""
blocks/global_styles.py – theme.json design tokens, Global Styles (w/ revisions
& style variations), FSE Templates & Template Parts, and Font Library (@font-face).
"""

from __future__ import annotations

import copy
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any

from cms.content.models import Post, PostRevision
from cms.content.slugs import unique_slug
from core import config
from database.meta import get_meta, update_meta
from database.orm import QuerySet
from modules.admin.customizer import clean_url

_CSS_VAL_RE = re.compile(r"^[#A-Za-z0-9\s.,()%+\-/'\"]{1,200}$")
_SLUG_SAFE_RE = re.compile(r"^[a-z0-9-]+$")
_FONT_EXTS = {".woff2", ".woff", ".ttf", ".otf"}
_MAX_FONT_BYTES = 5 * 1024 * 1024

DEFAULT_THEME_JSON: dict[str, Any] = {
    "version": 3,
    "settings": {
        "color": {
            "palette": [
                {"slug": "primary", "color": "#176b58", "name": "Primary"},
                {"slug": "secondary", "color": "#2271b1", "name": "Secondary"},
                {"slug": "base", "color": "#ffffff", "name": "Base"},
                {"slug": "contrast", "color": "#1e293b", "name": "Contrast"},
            ]
        },
        "typography": {
            "fontSizes": [
                {"slug": "small", "size": "0.875rem", "name": "Small"},
                {"slug": "medium", "size": "1rem", "name": "Medium"},
                {"slug": "large", "size": "1.375rem", "name": "Large"},
                {"slug": "x-large", "size": "2rem", "name": "Extra Large"},
            ],
            "fontFamilies": [
                {"slug": "system", "fontFamily": "system-ui, -apple-system, sans-serif", "name": "System"},
                {"slug": "serif", "fontFamily": "Georgia, serif", "name": "Serif"},
            ],
        },
        "spacing": {
            "spacingSizes": [
                {"slug": "20", "size": "0.5rem", "name": "2X-Small"},
                {"slug": "40", "size": "1rem", "name": "Small"},
                {"slug": "60", "size": "2rem", "name": "Large"},
            ]
        },
        "layout": {
            "contentSize": "760px",
            "wideSize": "1120px",
        },
        "custom": {
            "breakpoints": {"mobile": "600px", "tablet": "782px", "desktop": "1200px"},
        },
    },
    "styles": {
        "elements": {
            "input": {"borderRadius": "4px"},
            "button": {"borderRadius": "4px"},
        }
    },
}

DEFAULT_TEMPLATES = (
    {"slug": "index", "title": "Index", "content": "<!-- wp:site-title /--><!-- wp:latest-posts /-->"},
    {"slug": "single", "title": "Single Post", "content": "<!-- wp:group --><div class=\"wp-block-group\"><!-- wp:paragraph --><p>Single post template content.</p><!-- /wp:paragraph --></div><!-- /wp:group -->"},
    {"slug": "page", "title": "Page", "content": "<!-- wp:group --><div class=\"wp-block-group\"><!-- wp:paragraph --><p>Page template content.</p><!-- /wp:paragraph --></div><!-- /wp:group -->"},
    {"slug": "404", "title": "404 Not Found", "content": "<!-- wp:heading --><h1>Page Not Found</h1><!-- /wp:heading --><!-- wp:search /-->"},
)

DEFAULT_TEMPLATE_PARTS = (
    {"slug": "header", "title": "Header", "area": "header", "content": "<!-- wp:site-title /-->"},
    {"slug": "footer", "title": "Footer", "area": "footer", "content": "<!-- wp:paragraph --><p>Built with PyServer.</p><!-- /wp:paragraph -->"},
)


def _deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def _safe_slug(raw: str) -> str:
    s = re.sub(r"[^a-z0-9-]+", "-", (raw or "").lower()).strip("-")
    return s or "item"


def _safe_css_val(val: Any) -> str:
    s = str(val or "").strip()
    if not s or "</" in s or not _CSS_VAL_RE.match(s):
        return ""
    return s


# ── theme.json & Style Variations ─────────────────────────────────────────────

def load_theme_json(theme_dir: str | Path | None = None) -> dict[str, Any]:
    merged = copy.deepcopy(DEFAULT_THEME_JSON)
    if theme_dir:
        tj = Path(theme_dir) / "theme.json"
        if tj.is_file():
            try:
                raw = json.loads(tj.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    merged = _deep_merge(merged, raw)
            except (OSError, ValueError):
                pass
    return merged


def list_style_variations(theme_dir: str | Path | None) -> list[dict[str, Any]]:
    if not theme_dir:
        return []
    sdir = Path(theme_dir) / "styles"
    if not sdir.is_dir():
        return []
    out = []
    for jf in sorted(sdir.glob("*.json")):
        try:
            data = json.loads(jf.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                out.append({"slug": jf.stem, "title": data.get("title", jf.stem.title()), "data": data})
        except (OSError, ValueError):
            continue
    return out


# ── Global Styles (DB wp_global_styles + revisions) ───────────────────────────

def _global_styles_post() -> Post | None:
    return QuerySet(Post).filter(content_type="wp_global_styles").order_by("id").first()


def get_global_styles(theme_dir: str | Path | None = None) -> dict[str, Any]:
    base = load_theme_json(theme_dir)
    row = _global_styles_post()
    user_data: dict[str, Any] = {}
    if row and row.body:
        try:
            parsed = json.loads(row.body)
            if isinstance(parsed, dict):
                user_data = parsed
        except ValueError:
            user_data = {}
    return {
        "id": row.id if row else None,
        "theme_json": base,
        "user_overrides": user_data,
        "merged": _deep_merge(base, user_data),
        "revision": row.revision if row else 0,
    }


def save_global_styles(overrides: dict[str, Any], user_id: int, *, note: str = "Updated Global Styles") -> dict[str, Any]:
    if not isinstance(overrides, dict):
        raise ValueError("Global Styles payload must be a JSON object.")
    encoded = json.dumps(overrides, indent=2)
    row = _global_styles_post()
    if row is None:
        row = QuerySet(Post).create(
            title="Custom Styles",
            slug=unique_slug("custom-styles", table="posts"),
            body=encoded,
            excerpt="",
            content_type="wp_global_styles",
            author_id=int(user_id),
            status="published",
            revision=1,
        )
        PostRevision.snapshot(row, changed_by=int(user_id), note=note)
    else:
        row.body = encoded
        row.revision = int(row.revision or 1) + 1
        row.save()
        PostRevision.snapshot(row, changed_by=int(user_id), note=note)
    return get_global_styles()


def get_global_styles_revisions() -> list[dict[str, Any]]:
    row = _global_styles_post()
    if not row:
        return []
    revs = QuerySet(PostRevision).filter(post_id=row.id).order_by("-revision").all()
    return [
        {"id": r.id, "revision": r.revision, "note": r.change_note, "created_at": r.created_at, "body": r.body}
        for r in revs
    ]


# ── Font Library (wp_font_family + atomic upload) ─────────────────────────────

def list_font_families() -> list[dict[str, Any]]:
    rows = QuerySet(Post).filter(content_type="wp_font_family", status="published").order_by("title").all()
    out = []
    for r in rows:
        faces = []
        if r.body:
            try:
                parsed = json.loads(r.body)
                if isinstance(parsed, list):
                    faces = parsed
            except ValueError:
                faces = []
        out.append({"id": r.id, "name": r.title, "slug": r.slug, "font_faces": faces})
    return out


def register_font_family(
    name: str,
    font_faces: list[dict[str, Any]],
    *,
    user_id: int,
    slug: str | None = None,
) -> dict[str, Any]:
    clean_name = (name or "").strip()[:100]
    if not clean_name:
        raise ValueError("Font family name is required.")
    clean_faces = []
    for face in font_faces or []:
        if not isinstance(face, dict):
            continue
        src = clean_url(str(face.get("src", "")))
        if not src:
            continue
        clean_faces.append({
            "src": src,
            "fontWeight": _safe_css_val(face.get("fontWeight", "400")) or "400",
            "fontStyle": _safe_css_val(face.get("fontStyle", "normal")) or "normal",
            "fontDisplay": _safe_css_val(face.get("fontDisplay", "swap")) or "swap",
        })
    if not clean_faces:
        raise ValueError("At least one valid font face URL (/path or https://) is required.")
    row = QuerySet(Post).create(
        title=clean_name,
        slug=unique_slug(slug or clean_name, table="posts"),
        body=json.dumps(clean_faces),
        excerpt="",
        content_type="wp_font_family",
        author_id=int(user_id),
        status="published",
        revision=1,
    )
    return {"id": row.id, "name": row.title, "slug": row.slug, "font_faces": clean_faces}


def install_font_file(filename: str, data: bytes, *, family_name: str, user_id: int, weight: str = "400", style: str = "normal") -> dict[str, Any]:
    ext = Path(filename or "").suffix.lower()
    if ext not in _FONT_EXTS:
        raise ValueError(f"Unsupported font format {ext!r}. Allowed: {', '.join(sorted(_FONT_EXTS))}.")
    if not data or len(data) > _MAX_FONT_BYTES:
        raise ValueError("Font file is empty or exceeds 5 MB.")
    fonts_dir = config.UPLOAD_DIR / "fonts"
    fonts_dir.mkdir(parents=True, exist_ok=True)
    safe_stem = _safe_slug(Path(filename).stem)[:60]
    out_name = f"{safe_stem}{ext}"
    dest = fonts_dir / out_name
    fd, tmp_path = tempfile.mkstemp(dir=str(fonts_dir), suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp_path, dest)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise
    url = f"/py-content/uploads/fonts/{out_name}"
    return register_font_family(
        family_name or safe_stem.title(),
        [{"src": url, "fontWeight": weight, "fontStyle": style}],
        user_id=user_id,
    )


def delete_font_family(font_id: int) -> bool:
    row = QuerySet(Post).filter(id=int(font_id), content_type="wp_font_family").first()
    if not row:
        return False
    row.delete()
    return True


def generate_font_face_css() -> str:
    rules = []
    for fam in list_font_families():
        safe_fam = _safe_css_val(fam["name"]).replace('"', "")
        if not safe_fam:
            continue
        for face in fam["font_faces"]:
            src = clean_url(face.get("src", ""))
            if not src:
                continue
            ext = Path(src.split("?", 1)[0]).suffix.lower()
            fmt = {".woff2": "woff2", ".woff": "woff", ".ttf": "truetype", ".otf": "opentype"}.get(ext, "")
            fmt_part = f' format("{fmt}")' if fmt else ""
            rules.append(
                f'@font-face{{font-family:"{safe_fam}";src:url("{src}"){fmt_part};'
                f'font-weight:{_safe_css_val(face.get("fontWeight", "400")) or "400"};'
                f'font-style:{_safe_css_val(face.get("fontStyle", "normal")) or "normal"};'
                f'font-display:{_safe_css_val(face.get("fontDisplay", "swap")) or "swap"};}}'
            )
    return "\n".join(rules)


def generate_global_styles_css(theme_dir: str | Path | None = None) -> str:
    merged = get_global_styles(theme_dir)["merged"]
    settings = merged.get("settings") or {}
    vars_list: list[str] = []

    for item in (settings.get("color") or {}).get("palette") or []:
        slug = _safe_slug(item.get("slug", ""))
        val = _safe_css_val(item.get("color", ""))
        if slug and val:
            vars_list.append(f"--wp--preset--color--{slug}:{val}")

    for item in (settings.get("typography") or {}).get("fontSizes") or []:
        slug = _safe_slug(item.get("slug", ""))
        val = _safe_css_val(item.get("size", ""))
        if slug and val:
            vars_list.append(f"--wp--preset--font-size--{slug}:{val}")

    for item in (settings.get("typography") or {}).get("fontFamilies") or []:
        slug = _safe_slug(item.get("slug", ""))
        val = _safe_css_val(item.get("fontFamily", ""))
        if slug and val:
            vars_list.append(f"--wp--preset--font-family--{slug}:{val}")

    for item in (settings.get("spacing") or {}).get("spacingSizes") or []:
        slug = _safe_slug(item.get("slug", ""))
        val = _safe_css_val(item.get("size", ""))
        if slug and val:
            vars_list.append(f"--wp--preset--spacing--{slug}:{val}")

    layout = settings.get("layout") or {}
    if _safe_css_val(layout.get("contentSize")):
        vars_list.append(f"--wp--style--global--content-size:{_safe_css_val(layout['contentSize'])}")
    if _safe_css_val(layout.get("wideSize")):
        vars_list.append(f"--wp--style--global--wide-size:{_safe_css_val(layout['wideSize'])}")

    chunks = []
    font_css = generate_font_face_css()
    if font_css:
        chunks.append(font_css)
    if vars_list:
        chunks.append(f":root{{{';'.join(vars_list)}}}")

    elements = ((merged.get("styles") or {}).get("elements") or {})
    for el_name, selector in (("input", "input,select,textarea"), ("button", "button,.button")):
        spec = elements.get(el_name) or {}
        decls = []
        if _safe_css_val(spec.get("borderRadius")):
            decls.append(f"border-radius:{_safe_css_val(spec['borderRadius'])}")
        if _safe_css_val(spec.get("background")):
            decls.append(f"background:{_safe_css_val(spec['background'])}")
        if _safe_css_val(spec.get("color")):
            decls.append(f"color:{_safe_css_val(spec['color'])}")
        if decls:
            chunks.append(f"{selector}{{{';'.join(decls)}}}")
    return "\n".join(chunks)


# ── FSE Templates & Template Parts ────────────────────────────────────────────

def _fse_dict(p: Post, kind: str) -> dict[str, Any]:
    out = {
        "id": p.id,
        "slug": p.slug,
        "title": p.title,
        "content": p.body or "",
        "status": p.status,
        "type": kind,
        "source": "custom",
        "revision": p.revision or 1,
    }
    if kind == "wp_template_part":
        out["area"] = get_meta("post", p.id, "_area") or "uncategorized"
    return out


def list_fse_items(kind: str) -> list[dict[str, Any]]:
    if kind not in ("wp_template", "wp_template_part"):
        raise ValueError("Invalid FSE type.")
    db_rows = QuerySet(Post).filter(content_type=kind).order_by("slug").all()
    by_slug = {r.slug: _fse_dict(r, kind) for r in db_rows}
    defaults = DEFAULT_TEMPLATE_PARTS if kind == "wp_template_part" else DEFAULT_TEMPLATES
    for d in defaults:
        if d["slug"] not in by_slug:
            item = {
                "id": None,
                "slug": d["slug"],
                "title": d["title"],
                "content": d["content"],
                "status": "published",
                "type": kind,
                "source": "theme",
                "revision": 0,
            }
            if kind == "wp_template_part":
                item["area"] = d.get("area", "uncategorized")
            by_slug[d["slug"]] = item
    return list(by_slug.values())


def get_fse_item(kind: str, id_or_slug: str | int) -> dict[str, Any] | None:
    if isinstance(id_or_slug, int) or str(id_or_slug).isdigit():
        row = QuerySet(Post).filter(id=int(id_or_slug), content_type=kind).first()
        if row:
            return _fse_dict(row, kind)
    slug = str(id_or_slug).strip()
    row = QuerySet(Post).filter(slug=slug, content_type=kind).first()
    if row:
        return _fse_dict(row, kind)
    for item in list_fse_items(kind):
        if item["slug"] == slug:
            return item
    return None


def save_fse_item(
    kind: str,
    slug: str,
    title: str,
    content: str,
    *,
    user_id: int,
    area: str = "",
) -> dict[str, Any]:
    if kind not in ("wp_template", "wp_template_part"):
        raise ValueError("Invalid FSE type.")
    clean_slug = _safe_slug(slug or title)
    existing = QuerySet(Post).filter(slug=clean_slug, content_type=kind).first()
    if existing:
        existing.title = (title or existing.title).strip() or clean_slug
        existing.body = content or ""
        existing.revision = int(existing.revision or 1) + 1
        existing.save()
        row = existing
    else:
        row = QuerySet(Post).create(
            title=(title or clean_slug.title()).strip(),
            slug=clean_slug,
            body=content or "",
            excerpt="",
            content_type=kind,
            author_id=int(user_id),
            status="published",
            revision=1,
        )
    if kind == "wp_template_part" and area:
        update_meta("post", row.id, "_area", area.strip()[:40])
    PostRevision.snapshot(row, changed_by=int(user_id), note=f"Saved {kind}")
    return _fse_dict(row, kind)


def delete_fse_item(kind: str, id_or_slug: str | int) -> bool:
    row = None
    if isinstance(id_or_slug, int) or str(id_or_slug).isdigit():
        row = QuerySet(Post).filter(id=int(id_or_slug), content_type=kind).first()
    if row is None:
        row = QuerySet(Post).filter(slug=str(id_or_slug).strip(), content_type=kind).first()
    if row is None:
        return False
    row.delete()
    return True


def render_custom_fse_template(
    template_name: str,
    ctx: dict[str, Any],
    *,
    hooks_registry=None,
) -> str | None:
    """
    If a customized `wp_template` DB row exists for *template_name*, render it
    through `do_blocks()` inside a valid HTML5 shell and run theme filters.
    Returns None when no DB override is saved (so theme .html files keep rendering).
    """
    import html as html_lib
    slug = (template_name or "").strip().lower()
    if not slug or slug == "editor":
        return None
    row = QuerySet(Post).filter(content_type="wp_template", slug=slug, status="published").first()
    if row is None:
        return None
    from blocks.i18n import html_lang, text_direction
    from blocks.registry import do_blocks
    from cookie.hooks import hooks as default_hooks
    hk = hooks_registry or default_hooks

    render_ctx = dict(ctx or {})
    render_ctx = hk.apply_filters("theme.context", render_ctx)
    render_ctx = hk.apply_filters(f"template.{slug}.context", render_ctx)
    head_extra = hk.apply_filters("theme.head", "")
    body_cls = hk.apply_filters("theme.body_class", "")
    footer_extra = hk.apply_filters("theme.footer", "")
    seo_head = render_ctx.get("seo_head", "") or ""
    target = render_ctx.get("post") or render_ctx.get("page")
    title = (
        render_ctx.get("page_title")
        or (getattr(target, "display_title", None) if target else None)
        or render_ctx.get("site_name", "PyServer")
    )
    site_name = render_ctx.get("site_name", "PyServer")
    doc_title = f"{title} · {site_name}" if title and title != site_name else site_name
    content_html = do_blocks(row.body or "", context=render_ctx)
    full_html = (
        "<!DOCTYPE html>"
        f'<html lang="{html_lib.escape(html_lang(), quote=True)}" dir="{html_lib.escape(text_direction(), quote=True)}">'
        "<head>"
        '<meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{html_lib.escape(str(doc_title))}</title>"
        f"{seo_head}{head_extra}"
        "</head>"
        f'<body class="wp-fse-template wp-template-{html_lib.escape(slug, quote=True)} {html_lib.escape(str(body_cls), quote=True)}">'
        f"{content_html}{footer_extra}"
        "</body></html>"
    )
    return hk.apply_filters("theme.html", full_html)
