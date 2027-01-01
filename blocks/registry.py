"""
blocks/registry.py – WordPress Block Grammar Parser, Pure-Python Block Registry,
Core Block Library, and Reusable/Synced Patterns Registry.

Mirrors WordPress's parse_blocks(), serialize_blocks(), register_block_type(),
register_block_style(), register_block_pattern(), render_block(), and do_blocks().
"""

from __future__ import annotations

import html as html_lib
import json
import re
from pathlib import Path
from typing import Any, Callable

from cms.content.models import Post
from cms.settings.model import Setting
from cms.taxonomy.service import list_terms
from cookie.hooks import hooks
from cookie.sanitizer import sanitize_html
from database.orm import QuerySet

_COMMENT_RE = re.compile(
    r"<!--\s*(?P<close>/)?wp:(?P<name>[a-z][a-z0-9_-]*(?:/[a-z][a-z0-9_-]*)?)"
    r"(?:\s+(?P<attrs>\{.*?\}))?\s*(?P<self>/)?-->",
    re.DOTALL,
)
_MAX_REF_DEPTH = 16


def normalize_block_name(name: str) -> str:
    clean = (name or "").strip().lower()
    if not clean:
        return ""
    return clean if "/" in clean else f"core/{clean}"


def has_blocks(content: str) -> bool:
    return bool(content and "<!-- wp:" in content)


def parse_blocks(content: str) -> list[dict[str, Any]]:
    """Parse Gutenberg block-comment markup into nested block dicts."""
    if not content:
        return []
    root: dict[str, Any] = {
        "blockName": None,
        "attrs": {},
        "innerBlocks": [],
        "innerHTML": "",
        "innerContent": [],
    }
    stack: list[dict[str, Any]] = [root]
    pos = 0

    def _append_html(frame: dict[str, Any], chunk: str) -> None:
        if not chunk:
            return
        frame["innerHTML"] += chunk
        frame["innerContent"].append(chunk)

    for m in _COMMENT_RE.finditer(content):
        _append_html(stack[-1], content[pos:m.start()])
        pos = m.end()

        is_close = bool(m.group("close"))
        is_self = bool(m.group("self"))
        name = normalize_block_name(m.group("name"))
        raw_attrs = m.group("attrs")
        attrs: dict[str, Any] = {}
        if raw_attrs:
            try:
                parsed = json.loads(raw_attrs)
                if isinstance(parsed, dict):
                    attrs = parsed
            except (ValueError, TypeError):
                attrs = {}

        if is_close:
            # Unwind to matching open frame (resilient against stray closing comments).
            for idx in range(len(stack) - 1, 0, -1):
                if stack[idx]["blockName"] == name:
                    while len(stack) > idx:
                        finished = stack.pop()
                        stack[-1]["innerBlocks"].append(finished)
                        stack[-1]["innerContent"].append(None)
                    break
        elif is_self:
            block = {
                "blockName": name,
                "attrs": attrs,
                "innerBlocks": [],
                "innerHTML": "",
                "innerContent": [],
            }
            stack[-1]["innerBlocks"].append(block)
            stack[-1]["innerContent"].append(None)
        else:
            stack.append({
                "blockName": name,
                "attrs": attrs,
                "innerBlocks": [],
                "innerHTML": "",
                "innerContent": [],
            })

    _append_html(stack[-1], content[pos:])

    # Close any unclosed blocks gracefully.
    while len(stack) > 1:
        finished = stack.pop()
        stack[-1]["innerBlocks"].append(finished)
        stack[-1]["innerContent"].append(None)

    # Flatten top-level raw HTML chunks as freeform blocks (matches WordPress).
    out: list[dict[str, Any]] = []
    inner_iter = iter(root["innerBlocks"])
    for chunk in root["innerContent"]:
        if chunk is None:
            out.append(next(inner_iter))
        elif chunk.strip():
            out.append({
                "blockName": None,
                "attrs": {},
                "innerBlocks": [],
                "innerHTML": chunk,
                "innerContent": [chunk],
            })
    return out


def serialize_block(block: dict[str, Any]) -> str:
    name = block.get("blockName")
    if not name:
        return block.get("innerHTML", "")
    short = name[5:] if name.startswith("core/") else name
    attrs = block.get("attrs") or {}
    attr_part = f" {json.dumps(attrs, separators=(',', ':'), sort_keys=True)}" if attrs else ""

    inner_blocks = block.get("innerBlocks") or []
    inner_content = block.get("innerContent")
    if inner_content is None:
        inner_body = block.get("innerHTML", "") + "".join(serialize_block(b) for b in inner_blocks)
    else:
        it = iter(inner_blocks)
        inner_body = "".join(serialize_block(next(it)) if c is None else str(c) for c in inner_content)

    if not inner_body and not inner_blocks:
        return f"<!-- wp:{short}{attr_part} /-->"
    return f"<!-- wp:{short}{attr_part} -->{inner_body}<!-- /wp:{short} -->"


def serialize_blocks(blocks: list[dict[str, Any]]) -> str:
    return "\n".join(serialize_block(b) for b in (blocks or []))


# ── Pure-Python Block Registry ────────────────────────────────────────────────

class BlockRegistry:
    def __init__(self) -> None:
        self._blocks: dict[str, dict[str, Any]] = {}
        self._styles: dict[str, list[dict[str, str]]] = {}
        self._patterns: dict[str, dict[str, Any]] = {}
        self._pattern_categories: dict[str, dict[str, str]] = {}

    def register(
        self,
        name: str,
        *,
        title: str = "",
        category: str = "text",
        description: str = "",
        attributes: dict[str, Any] | None = None,
        supports: dict[str, Any] | None = None,
        keywords: list[str] | None = None,
        render_callback: Callable[[dict, str, dict], str] | None = None,
    ) -> dict[str, Any]:
        norm = normalize_block_name(name)
        if not norm:
            raise ValueError("Block name is required.")
        entry = {
            "name": norm,
            "title": title or norm.split("/")[-1].replace("-", " ").title(),
            "category": category,
            "description": description,
            "attributes": dict(attributes or {}),
            "supports": dict(supports or {}),
            "keywords": list(keywords or []),
            "is_dynamic": render_callback is not None,
            "render_callback": render_callback,
        }
        self._blocks[norm] = entry
        return entry

    def unregister(self, name: str) -> bool:
        return self._blocks.pop(normalize_block_name(name), None) is not None

    def get(self, name: str) -> dict[str, Any] | None:
        return self._blocks.get(normalize_block_name(name))

    def list_public(self, category: str | None = None) -> list[dict[str, Any]]:
        out = []
        for entry in sorted(self._blocks.values(), key=lambda e: e["name"]):
            if category and entry["category"] != category:
                continue
            item = {k: v for k, v in entry.items() if k != "render_callback"}
            item["styles"] = list(self._styles.get(entry["name"], []))
            out.append(item)
        return out

    def register_style(self, block_name: str, style_name: str, label: str) -> None:
        norm = normalize_block_name(block_name)
        styles = self._styles.setdefault(norm, [])
        styles[:] = [s for s in styles if s["name"] != style_name]
        styles.append({"name": style_name, "label": label})

    def register_pattern_category(self, slug: str, label: str) -> None:
        self._pattern_categories[slug] = {"name": slug, "label": label}

    def register_pattern(
        self,
        name: str,
        *,
        title: str,
        content: str,
        description: str = "",
        categories: list[str] | None = None,
        keywords: list[str] | None = None,
    ) -> dict[str, Any]:
        entry = {
            "name": name,
            "title": title,
            "description": description,
            "content": content,
            "categories": list(categories or ["featured"]),
            "keywords": list(keywords or []),
            "source": "core",
        }
        self._patterns[name] = entry
        return entry

    def list_patterns(self, category: str | None = None) -> list[dict[str, Any]]:
        out = list(self._patterns.values())
        if category:
            out = [p for p in out if category in (p.get("categories") or [])]
        return out

    def list_pattern_categories(self) -> list[dict[str, str]]:
        return list(self._pattern_categories.values())


block_registry = BlockRegistry()


def register_block_type(name: str, **kwargs: Any) -> dict[str, Any]:
    return block_registry.register(name, **kwargs)


def unregister_block_type(name: str) -> bool:
    return block_registry.unregister(name)


def get_block_type(name: str) -> dict[str, Any] | None:
    return block_registry.get(name)


def register_block_style(block_name: str, style_name: str, label: str) -> None:
    block_registry.register_style(block_name, style_name, label)


def register_block_pattern(name: str, **kwargs: Any) -> dict[str, Any]:
    return block_registry.register_pattern(name, **kwargs)


def register_block_pattern_category(slug: str, label: str) -> None:
    block_registry.register_pattern_category(slug, label)


def load_theme_patterns(theme_dir: str | Path) -> int:
    """Load optional JSON pattern definitions from `<theme_dir>/patterns/*.json`."""
    pdir = Path(theme_dir) / "patterns"
    if not pdir.is_dir():
        return 0
    loaded = 0
    for jf in sorted(pdir.glob("*.json")):
        try:
            data = json.loads(jf.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("name") and data.get("content"):
                block_registry.register_pattern(
                    data["name"],
                    title=data.get("title", data["name"]),
                    content=data["content"],
                    description=data.get("description", ""),
                    categories=data.get("categories", ["theme"]),
                    keywords=data.get("keywords", []),
                )
                loaded += 1
        except (OSError, ValueError):
            continue
    return loaded


def list_all_patterns(category: str | None = None) -> list[dict[str, Any]]:
    """Return registered code patterns plus synced `pattern` CPT records from DB."""
    out = block_registry.list_patterns(category=category)
    try:
        db_patterns = QuerySet(Post).filter(content_type="pattern", status="published").order_by("-id").all()
        for p in db_patterns:
            item = {
                "name": f"synced/{p.slug}",
                "id": p.id,
                "title": p.title,
                "description": p.excerpt or "",
                "content": p.body or "",
                "categories": ["synced"],
                "keywords": [],
                "source": "database",
            }
            if not category or category == "synced":
                out.append(item)
    except Exception:
        pass
    return out


# ── Block Renderer ────────────────────────────────────────────────────────────

def render_block(block: dict[str, Any], *, context: dict[str, Any] | None = None, _depth: int = 0) -> str:
    if _depth > _MAX_REF_DEPTH:
        return ""
    ctx = dict(context or {})
    allow_unfiltered = bool(ctx.get("allow_unfiltered", False))
    name = block.get("blockName")

    inner_blocks = block.get("innerBlocks") or []
    inner_content = block.get("innerContent")
    if inner_content is None:
        inner_rendered = block.get("innerHTML", "")
        if not allow_unfiltered and inner_rendered:
            inner_rendered = sanitize_html(inner_rendered, profile="post")
        inner_rendered += "".join(render_block(b, context=ctx, _depth=_depth + 1) for b in inner_blocks)
    else:
        it = iter(inner_blocks)
        parts = []
        for slot in inner_content:
            if slot is None:
                parts.append(render_block(next(it), context=ctx, _depth=_depth + 1))
            else:
                parts.append(str(slot) if allow_unfiltered else sanitize_html(str(slot), profile="post"))
        inner_rendered = "".join(parts)

    if not name:
        return inner_rendered

    spec = block_registry.get(name)
    attrs = block.get("attrs") or {}
    if spec and spec.get("render_callback") is not None:
        try:
            rendered = spec["render_callback"](attrs, inner_rendered, {**block, "_context": ctx, "_depth": _depth})
        except Exception:
            rendered = inner_rendered
    else:
        rendered = inner_rendered

    from blocks.interactivity import apply_block_bindings
    rendered = apply_block_bindings(attrs, rendered, ctx)
    return hooks.apply_filters("render_block", rendered, block)


def do_blocks(content: str, *, context: dict[str, Any] | None = None) -> str:
    if not has_blocks(content):
        return content
    return "".join(render_block(b, context=context) for b in parse_blocks(content))


# ── Built-in Core Block Library & Starter Patterns ────────────────────────────

def _render_spacer(attrs: dict, inner_html: str, block: dict) -> str:
    raw = str(attrs.get("height", "32px")).strip()
    if not re.match(r"^\d{1,4}(?:px|em|rem|vh|%)?$", raw):
        raw = "32px"
    if raw.isdigit():
        raw += "px"
    return f'<div class="wp-block-spacer" style="height:{html_lib.escape(raw, quote=True)}" aria-hidden="true"></div>'


def _render_separator(attrs: dict, inner_html: str, block: dict) -> str:
    return '<hr class="wp-block-separator">'


def _render_search(attrs: dict, inner_html: str, block: dict) -> str:
    ph = html_lib.escape(str(attrs.get("placeholder", "Search…")), quote=True)
    btn = html_lib.escape(str(attrs.get("buttonText", "Search")))
    return (
        '<form class="wp-block-search" method="GET" action="/search">'
        f'<input type="search" name="q" placeholder="{ph}" aria-label="Search">'
        f'<button type="submit">{btn}</button></form>'
    )


def _render_latest_posts(attrs: dict, inner_html: str, block: dict) -> str:
    try:
        n = max(1, min(25, int(attrs.get("postsToShow", 5))))
    except (ValueError, TypeError):
        n = 5
    posts = QuerySet(Post).filter(content_type="post", status="published").order_by("-published_at", "-id").limit(n).all()
    if not posts:
        return '<ul class="wp-block-latest-posts"></ul>'
    lis = "".join(
        f'<li><a href="/posts/{html_lib.escape(p.slug, quote=True)}">{html_lib.escape(p.title)}</a></li>'
        for p in posts
    )
    return f'<ul class="wp-block-latest-posts">{lis}</ul>'


def _render_categories(attrs: dict, inner_html: str, block: dict) -> str:
    show_counts = bool(attrs.get("showPostCounts", False))
    terms = list_terms("category")
    lis = "".join(
        f'<li><a href="/category/{html_lib.escape(t["slug"], quote=True)}">{html_lib.escape(t["name"])}</a>'
        + (f' ({t.get("count", 0)})' if show_counts else "") + "</li>"
        for t in terms
    )
    return f'<ul class="wp-block-categories">{lis}</ul>'


def _render_archives(attrs: dict, inner_html: str, block: dict) -> str:
    from modules.admin.widgets_catalog import render_widget
    return render_widget({"type": "archives", "content": str(attrs.get("limit", 12))})


def _render_site_title(attrs: dict, inner_html: str, block: dict) -> str:
    name = html_lib.escape(Setting.get_value("site_name", "PyServer") or "PyServer")
    if attrs.get("isLink", True):
        return f'<h1 class="wp-block-site-title"><a href="/">{name}</a></h1>'
    return f'<h1 class="wp-block-site-title">{name}</h1>'


def _render_synced_block(attrs: dict, inner_html: str, block: dict) -> str:
    ref = attrs.get("ref")
    if not ref:
        return ""
    try:
        ref_id = int(ref)
    except (ValueError, TypeError):
        return ""
    pat = QuerySet(Post).filter(id=ref_id, content_type="pattern", status="published").first()
    if pat is None or not pat.body:
        return ""
    ctx = block.get("_context") or {}
    depth = int(block.get("_depth", 0)) + 1
    if has_blocks(pat.body):
        return "".join(render_block(b, context=ctx, _depth=depth) for b in parse_blocks(pat.body))
    return pat.body if ctx.get("allow_unfiltered") else sanitize_html(pat.body, profile="post")


def _render_template_part(attrs: dict[str, Any], _inner: str, block: dict[str, Any]) -> str:
    ctx = block.get("_context") if isinstance(block.get("_context"), dict) else block
    slug = str(attrs.get("slug") or "").strip().lower()
    if not slug:
        return ""
    stack = set(ctx.get("_tpl_part_stack") or ())
    depth = int(block.get("_depth") or 0)
    if slug in stack or len(stack) >= _MAX_REF_DEPTH or depth >= _MAX_REF_DEPTH:
        return ""
    from blocks.global_styles import get_fse_item
    part = get_fse_item("wp_template_part", slug)
    if not part or not part.get("content"):
        return ""
    area = str(attrs.get("area") or part.get("area") or "").strip().lower()
    tag = area if area in ("header", "footer", "aside", "nav") else ("aside" if area == "sidebar" else "div")
    sub_ctx = {**ctx, "_tpl_part_stack": stack | {slug}}
    body = do_blocks(part["content"], context=sub_ctx)
    return f'<{tag} class="wp-block-template-part wp-block-template-part-{html_lib.escape(slug, quote=True)}">{body}</{tag}>'


def _render_post_title(attrs: dict[str, Any], _inner: str, block: dict[str, Any]) -> str:
    ctx = block.get("_context") if isinstance(block.get("_context"), dict) else block
    target = ctx.get("post") or ctx.get("page")
    if target is None:
        return ""
    level = max(1, min(6, int(attrs.get("level") or 1)))
    title = html_lib.escape(getattr(target, "title", "") or "")
    return f'<h{level} class="wp-block-post-title">{title}</h{level}>'


def _render_post_content(_attrs: dict[str, Any], _inner: str, block: dict[str, Any]) -> str:
    ctx = block.get("_context") if isinstance(block.get("_context"), dict) else block
    target = ctx.get("post") or ctx.get("page")
    if target is None:
        return ""
    body = getattr(target, "rendered_body", None)
    if body is None:
        body = getattr(target, "body", "") or ""
    return f'<div class="wp-block-post-content">{body}</div>'


def _register_core_blocks() -> None:
    static_specs = [
        ("core/paragraph", "Paragraph", "text"),
        ("core/heading", "Heading", "text"),
        ("core/list", "List", "text"),
        ("core/quote", "Quote", "text"),
        ("core/code", "Code", "text"),
        ("core/preformatted", "Preformatted", "text"),
        ("core/pullquote", "Pullquote", "text"),
        ("core/image", "Image", "media"),
        ("core/gallery", "Gallery", "media"),
        ("core/group", "Group", "design"),
        ("core/columns", "Columns", "design"),
        ("core/column", "Column", "design"),
        ("core/buttons", "Buttons", "design"),
        ("core/button", "Button", "design"),
        ("core/shortcode", "Shortcode", "widgets"),
    ]
    for name, title, cat in static_specs:
        register_block_type(name, title=title, category=cat)

    register_block_type("core/spacer", title="Spacer", category="design",
                        attributes={"height": {"type": "string", "default": "32px"}},
                        render_callback=_render_spacer)
    register_block_type("core/separator", title="Separator", category="design",
                        render_callback=_render_separator)
    register_block_type("core/search", title="Search", category="widgets",
                        attributes={"placeholder": {"type": "string"}, "buttonText": {"type": "string"}},
                        render_callback=_render_search)
    register_block_type("core/latest-posts", title="Latest Posts", category="widgets",
                        attributes={"postsToShow": {"type": "integer", "default": 5}},
                        render_callback=_render_latest_posts)
    register_block_type("core/categories", title="Categories", category="widgets",
                        attributes={"showPostCounts": {"type": "boolean", "default": False}},
                        render_callback=_render_categories)
    register_block_type("core/archives", title="Archives", category="widgets",
                        render_callback=_render_archives)
    register_block_type("core/site-title", title="Site Title", category="theme",
                        render_callback=_render_site_title)
    register_block_type("core/template-part", title="Template Part", category="theme",
                        attributes={"slug": {"type": "string"}, "area": {"type": "string"}},
                        render_callback=_render_template_part)
    register_block_type("core/post-title", title="Post Title", category="theme",
                        attributes={"level": {"type": "integer", "default": 1}},
                        render_callback=_render_post_title)
    register_block_type("core/post-content", title="Post Content", category="theme",
                        render_callback=_render_post_content)
    register_block_type("core/block", title="Reusable / Synced Pattern", category="reusable",
                        attributes={"ref": {"type": "integer"}},
                        render_callback=_render_synced_block)

    register_block_style("core/button", "outline", "Outline")
    register_block_style("core/quote", "large", "Large")

    register_block_pattern_category("featured", "Featured")
    register_block_pattern_category("layout", "Layout")
    register_block_pattern_category("call-to-action", "Call to Action")
    register_block_pattern_category("synced", "Synced Patterns")

    register_block_pattern(
        "pyserver/hero-banner",
        title="Hero Banner",
        categories=["featured", "layout"],
        description="Heading, intro paragraph, and CTA button group.",
        content=(
            '<!-- wp:group {"className":"hero-banner"} -->'
            '<div class="wp-block-group hero-banner">'
            '<!-- wp:heading --><h2>Welcome to Our Site</h2><!-- /wp:heading -->'
            '<!-- wp:paragraph --><p>Write something memorable here.</p><!-- /wp:paragraph -->'
            '<!-- wp:buttons --><div class="wp-block-buttons">'
            '<!-- wp:button --><a class="wp-block-button" href="/posts">Read Posts</a><!-- /wp:button -->'
            '</div><!-- /wp:buttons --></div><!-- /wp:group -->'
        ),
    )
    register_block_pattern(
        "pyserver/two-columns",
        title="Two Columns",
        categories=["layout"],
        description="Balanced two-column content row.",
        content=(
            '<!-- wp:columns --><div class="wp-block-columns">'
            '<!-- wp:column --><div class="wp-block-column"><!-- wp:paragraph --><p>Left column.</p><!-- /wp:paragraph --></div><!-- /wp:column -->'
            '<!-- wp:column --><div class="wp-block-column"><!-- wp:paragraph --><p>Right column.</p><!-- /wp:paragraph --></div><!-- /wp:column -->'
            '</div><!-- /wp:columns -->'
        ),
    )
    register_block_pattern(
        "pyserver/cta-box",
        title="Call to Action Box",
        categories=["call-to-action"],
        description="Simple callout with separator and action link.",
        content=(
            '<!-- wp:separator /-->'
            '<!-- wp:heading --><h3>Ready to start?</h3><!-- /wp:heading -->'
            '<!-- wp:paragraph --><p>Explore more guides and tutorials.</p><!-- /wp:paragraph -->'
        ),
    )


_register_core_blocks()
