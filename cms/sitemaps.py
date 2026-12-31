"""
cms/sitemaps.py – Native XML Sitemaps (/wp-sitemap.xml) and dynamic /robots.txt.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET

from cms.content.models import Post
from cms.routing.rewrites import get_permalink
from cms.settings.model import Setting
from cms.taxonomy.service import list_terms
from cms.users.model import User
from database.orm import QuerySet

URLS_PER_SITEMAP = 2000


def is_blog_public() -> bool:
    return str(Setting.get_value("blog_public", "1")).strip().lower() not in ("0", "false", "no")


def _xml_str(root: ET.Element) -> str:
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode")


def _collect_entries(kind: str, base_url: str) -> list[dict]:
    base = base_url.rstrip("/")
    if kind == "posts":
        rows = QuerySet(Post).filter(content_type="post", status="published").order_by("-updated_at").all()
        return [{"loc": get_permalink(p, base_url=base), "lastmod": (p.updated_at or p.published_at or "")[:10]} for p in rows]
    if kind == "pages":
        rows = QuerySet(Post).filter(content_type="page", status="published").order_by("-updated_at").all()
        return [{"loc": get_permalink(p, base_url=base), "lastmod": (p.updated_at or p.published_at or "")[:10]} for p in rows]
    if kind == "category":
        return [{"loc": f"{base}{t['url']}", "lastmod": ""} for t in list_terms("category") if t.get("count", 0) > 0]
    if kind == "post_tag":
        return [{"loc": f"{base}{t['url']}", "lastmod": ""} for t in list_terms("post_tag") if t.get("count", 0) > 0]
    if kind == "users":
        pub_authors = {p.author_id for p in QuerySet(Post).filter(content_type="post", status="published").all()}
        users = [u for u in QuerySet(User).filter(active=1).all() if u.id in pub_authors]
        return [{"loc": f"{base}/author/{u.user_nicename or u.user_login}", "lastmod": ""} for u in users]
    return []


def generate_sitemap_index(base_url: str) -> str:
    base = base_url.rstrip("/")
    root = ET.Element("sitemapindex", {"xmlns": "http://www.sitemaps.org/schemas/sitemap/0.9"})
    for kind in ("posts", "pages", "category", "post_tag", "users"):
        entries = _collect_entries(kind, base)
        if not entries:
            continue
        pages = (len(entries) + URLS_PER_SITEMAP - 1) // URLS_PER_SITEMAP
        for pno in range(1, pages + 1):
            sm = ET.SubElement(root, "sitemap")
            ET.SubElement(sm, "loc").text = f"{base}/wp-sitemap-{kind}-{pno}.xml"
    return _xml_str(root)


def generate_sub_sitemap(kind: str, page: int, base_url: str) -> str | None:
    if kind not in ("posts", "pages", "category", "post_tag", "users") or page < 1:
        return None
    entries = _collect_entries(kind, base_url)
    start = (page - 1) * URLS_PER_SITEMAP
    chunk = entries[start:start + URLS_PER_SITEMAP]
    if not chunk:
        return None
    root = ET.Element("urlset", {"xmlns": "http://www.sitemaps.org/schemas/sitemap/0.9"})
    for entry in chunk:
        node = ET.SubElement(root, "url")
        ET.SubElement(node, "loc").text = entry["loc"]
        if entry.get("lastmod"):
            ET.SubElement(node, "lastmod").text = entry["lastmod"]
    return _xml_str(root)


def generate_robots_txt(base_url: str) -> str:
    base = base_url.rstrip("/")
    if not is_blog_public():
        return "User-agent: *\nDisallow: /\n"
    return (
        "User-agent: *\n"
        "Disallow: /py-admin/\n"
        "Disallow: /login\n"
        "Disallow: /py-login\n"
        "Disallow: /account/\n"
        f"\nSitemap: {base}/wp-sitemap.xml\n"
    )
