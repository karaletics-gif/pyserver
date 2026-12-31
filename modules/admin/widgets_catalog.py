"""
modules/admin/widgets_catalog.py – Built-in classic WordPress-style widgets.

Supports:
  text, html, search, recent_posts, recent_comments, archives,
  categories, tag_cloud, calendar, nav_menu, image
"""

from __future__ import annotations

import calendar as _cal
import html as html_lib
import json
import re
from datetime import datetime, timezone

from cms.content.models import Post
from cms.settings.model import Setting
from cms.taxonomy.service import list_terms
from database.orm import QuerySet, get_connection
from database.py_schema import Comment
from modules.admin.customizer import clean_url

WIDGET_TYPES: dict[str, dict[str, str]] = {
    "text":            {"label": "Text",            "placeholder": "Plain text (newlines preserved)"},
    "html":            {"label": "Custom HTML",     "placeholder": "<p>Raw HTML markup</p>"},
    "search":          {"label": "Search",          "placeholder": "Optional placeholder text"},
    "recent_posts":    {"label": "Recent Posts",    "placeholder": "Number of posts (default 5)"},
    "recent_comments": {"label": "Recent Comments", "placeholder": "Number of comments (default 5)"},
    "archives":        {"label": "Archives",        "placeholder": "Max months (default 12)"},
    "categories":      {"label": "Categories",      "placeholder": "Optional: show_count=1"},
    "tag_cloud":       {"label": "Tag Cloud",       "placeholder": "Max tags (default 20)"},
    "calendar":        {"label": "Calendar",        "placeholder": "Optional YYYY-MM"},
    "nav_menu":        {"label": "Navigation Menu", "placeholder": "primary or footer"},
    "image":           {"label": "Image",           "placeholder": "Image URL (/py-content/uploads/...)"},
}


def _parse_int(raw: str, default: int, lo: int = 1, hi: int = 50) -> int:
    m = re.search(r"\d+", str(raw or ""))
    if not m:
        return default
    return max(lo, min(hi, int(m.group(0))))


def build_menu_tree(items: list[dict]) -> list[dict]:
    """Convert flat menu item list (with optional id/parent) into nested tree (cycle-safe)."""
    nodes: dict[str, dict] = {}
    ordered: list[dict] = []
    for idx, raw in enumerate(items or []):
        label = str(raw.get("label", "")).strip()
        url = str(raw.get("url", "")).strip()
        if not label or not url:
            continue
        item_id = str(raw.get("id") or f"item_{idx}")
        parent_id = str(raw.get("parent") or "").strip()
        node = {
            "id": item_id,
            "label": label,
            "url": url,
            "parent": parent_id,
            "children": [],
        }
        nodes[item_id] = node
        ordered.append(node)

    roots: list[dict] = []
    for node in ordered:
        pid = node["parent"]
        if pid and pid in nodes and pid != node["id"]:
            # Cycle guard: walk ancestors before attaching.
            cur = nodes[pid]
            seen = {node["id"]}
            cycle = False
            while cur is not None:
                if cur["id"] in seen:
                    cycle = True
                    break
                seen.add(cur["id"])
                cur = nodes.get(cur["parent"]) if cur["parent"] else None
            if not cycle:
                nodes[pid]["children"].append(node)
                continue
        roots.append(node)
    return roots


def render_menu_html(items: list[dict], css_class: str = "py-menu") -> str:
    """Render a (potentially nested) menu list as accessible nested <ul>/<li> HTML."""
    tree = build_menu_tree(items)
    if not tree:
        return ""

    def _walk(nodes: list[dict], depth: int) -> str:
        out = [f'<ul class="{css_class if depth == 0 else "sub-menu"}">']
        for n in nodes:
            href = html_lib.escape(clean_url(n["url"]) or "#", quote=True)
            lbl = html_lib.escape(n["label"])
            cls = ' class="menu-item-has-children"' if n["children"] else ""
            sub = _walk(n["children"], depth + 1) if n["children"] else ""
            out.append(f'<li{cls}><a href="{href}">{lbl}</a>{sub}</li>')
        out.append("</ul>")
        return "".join(out)

    return _walk(tree, 0)


def _render_calendar(content: str) -> str:
    now = datetime.now(timezone.utc)
    year, month = now.year, now.month
    m = re.match(r"^\s*(\d{4})-(\d{1,2})\s*$", content or "")
    if m:
        year = max(1970, min(2100, int(m.group(1))))
        month = max(1, min(12, int(m.group(2))))

    ym = f"{year:04d}-{month:02d}"
    rows = get_connection().execute(
        f'SELECT DISTINCT substr(coalesce(published_at, created_at), 9, 2) FROM "{Post._table}" '
        "WHERE content_type = 'post' AND status = 'published' "
        "AND substr(coalesce(published_at, created_at), 1, 7) = ?",
        (ym,),
    ).fetchall()
    active_days = {int(r[0]) for r in rows if r[0] and str(r[0]).isdigit()}

    cal = _cal.TextCalendar(_cal.MONDAY)
    weeks = cal.monthdayscalendar(year, month)
    heading = f"{_cal.month_name[month]} {year}"
    parts = [
        f'<table class="py-calendar"><caption>{html_lib.escape(heading)}</caption>',
        "<thead><tr><th>Mo</th><th>Tu</th><th>We</th><th>Th</th><th>Fr</th><th>Sa</th><th>Su</th></tr></thead><tbody>",
    ]
    for week in weeks:
        parts.append("<tr>")
        for day in week:
            if day == 0:
                parts.append("<td></td>")
            elif day in active_days:
                parts.append(f'<td><a href="/{year:04d}/{month:02d}/{day:02d}">{day}</a></td>')
            elif year == now.year and month == now.month and day == now.day:
                parts.append(f'<td class="today"><strong>{day}</strong></td>')
            else:
                parts.append(f"<td>{day}</td>")
        parts.append("</tr>")
    parts.append("</tbody></table>")
    return "".join(parts)


def render_widget(w: dict) -> str:
    wtype = (w.get("type") or "text").strip().lower()
    if wtype not in WIDGET_TYPES:
        wtype = "text"
    title_raw = (w.get("title") or "").strip()
    content = str(w.get("content") or "")
    title_html = f"<h3>{html_lib.escape(title_raw)}</h3>" if title_raw else ""

    if wtype == "html":
        body = content
    elif wtype == "search":
        ph = html_lib.escape(content.strip() or "Search…", quote=True)
        body = (
            '<form class="py-widget-search" method="GET" action="/search">'
            f'<input type="search" name="q" placeholder="{ph}" aria-label="Search">'
            '<button type="submit">Search</button></form>'
        )
    elif wtype == "recent_posts":
        n = _parse_int(content, 5, 1, 25)
        posts = (
            QuerySet(Post)
            .filter(content_type="post", status="published")
            .order_by("-published_at", "-id")
            .limit(n)
            .all()
        )
        if not posts:
            body = "<p>No posts yet.</p>"
        else:
            lis = "".join(
                f'<li><a href="/posts/{html_lib.escape(p.slug, quote=True)}">{html_lib.escape(p.title)}</a></li>'
                for p in posts
            )
            body = f'<ul class="py-widget-list">{lis}</ul>'
    elif wtype == "recent_comments":
        n = _parse_int(content, 5, 1, 25)
        comments = (
            QuerySet(Comment)
            .filter(comment_approved="1")
            .order_by("-id")
            .limit(n)
            .all()
        )
        post_ids = {c.comment_post_id for c in comments}
        posts_map = {p.id: p for p in QuerySet(Post).filter(id__in=list(post_ids)).all()} if post_ids else {}
        if not comments:
            body = "<p>No comments yet.</p>"
        else:
            lis = []
            for c in comments:
                p = posts_map.get(c.comment_post_id)
                author = html_lib.escape(c.comment_author or "Anonymous")
                if p:
                    prefix = "/pages/" if p.content_type == "page" else "/posts/"
                    link = f'<a href="{prefix}{html_lib.escape(p.slug, quote=True)}#comment-{c.id}">{html_lib.escape(p.title)}</a>'
                    lis.append(f"<li>{author} on {link}</li>")
                else:
                    lis.append(f"<li>{author}</li>")
            body = f'<ul class="py-widget-list">{"".join(lis)}</ul>'
    elif wtype == "archives":
        n = _parse_int(content, 12, 1, 60)
        rows = get_connection().execute(
            f'SELECT substr(coalesce(published_at, created_at), 1, 7) AS ym, COUNT(*) AS cnt '
            f'FROM "{Post._table}" WHERE content_type = \'post\' AND status = \'published\' '
            "AND coalesce(published_at, created_at) != '' "
            "GROUP BY ym ORDER BY ym DESC LIMIT ?",
            (n,),
        ).fetchall()
        lis = []
        for ym, cnt in rows:
            if not ym or len(ym) != 7 or "-" not in ym:
                continue
            y, m = ym.split("-", 1)
            label = f"{_cal.month_name[int(m)]} {y}" if m.isdigit() and 1 <= int(m) <= 12 else ym
            lis.append(f'<li><a href="/{html_lib.escape(y)}/{html_lib.escape(m)}/">{html_lib.escape(label)}</a> ({cnt})</li>')
        body = f'<ul class="py-widget-list">{"".join(lis)}</ul>' if lis else "<p>No archives yet.</p>"
    elif wtype == "categories":
        show_count = "show_count=0" not in content.lower()
        terms = list_terms("category")
        if not terms:
            body = "<p>No categories yet.</p>"
        else:
            lis = "".join(
                f'<li><a href="/category/{html_lib.escape(t["slug"], quote=True)}">{html_lib.escape(t["name"])}</a>'
                + (f' ({t.get("count", 0)})' if show_count else "")
                + "</li>"
                for t in terms
            )
            body = f'<ul class="py-widget-list">{lis}</ul>'
    elif wtype == "tag_cloud":
        n = _parse_int(content, 20, 1, 50)
        tags = list_terms("post_tag")[:n]
        if not tags:
            body = "<p>No tags yet.</p>"
        else:
            counts = [int(t.get("count", 0)) for t in tags]
            lo, hi = min(counts), max(counts)
            links = []
            for t in tags:
                cnt = int(t.get("count", 0))
                scale = 0.85 if hi == lo else (0.85 + 0.65 * (cnt - lo) / (hi - lo))
                links.append(
                    f'<a href="/tag/{html_lib.escape(t["slug"], quote=True)}" '
                    f'style="font-size:{scale:.2f}em">{html_lib.escape(t["name"])}</a>'
                )
            body = f'<div class="py-tag-cloud">{" ".join(links)}</div>'
    elif wtype == "calendar":
        body = _render_calendar(content)
    elif wtype == "nav_menu":
        loc = content.strip() or "primary"
        try:
            menus = json.loads(Setting.get_value("nav_menus", "{}") or "{}")
        except ValueError:
            menus = {}
        body = render_menu_html(menus.get(loc, []), css_class="py-widget-menu") if isinstance(menus, dict) else ""
    elif wtype == "image":
        src = clean_url(content.strip())
        if src:
            alt = html_lib.escape(title_raw or "Widget image", quote=True)
            body = f'<img src="{html_lib.escape(src, quote=True)}" alt="{alt}" loading="lazy" style="max-width:100%;height:auto">'
        else:
            body = ""
    else:
        body = html_lib.escape(content).replace("\n", "<br>")

    return f'<div class="py-widget py-widget-{html_lib.escape(wtype, quote=True)}">{title_html}{body}</div>'


def render_widget_area(area: str, widgets: list[dict]) -> str:
    parts = [render_widget(w) for w in (widgets or [])]
    if not parts:
        return ""
    safe_area = html_lib.escape(area, quote=True)
    return f'<aside class="py-widgets py-widgets-{safe_area}" data-py-widget-area="{safe_area}">{"".join(parts)}</aside>'
