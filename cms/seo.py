"""
cms/seo.py – Canonical URL, shortlink, feed discovery, robots, OpenGraph & Twitter meta tags.
"""

from __future__ import annotations

import html as _html

from cms.routing.rewrites import get_permalink
from cms.sitemaps import is_blog_public


def build_seo_tags(
    *,
    base_url: str,
    site_name: str,
    title: str = "",
    description: str = "",
    canonical_url: str = "",
    og_type: str = "website",
    image_url: str = "",
    post=None,
    show_feeds: bool = True,
) -> str:
    base = (base_url or "").rstrip("/")
    tags: list[str] = []

    if show_feeds:
        tags.append(f'<link rel="alternate" type="application/rss+xml" title="{_html.escape(site_name)} RSS Feed" href="{base}/feed/">')
        tags.append(f'<link rel="alternate" type="application/atom+xml" title="{_html.escape(site_name)} Atom Feed" href="{base}/feed/atom/">')

    if not is_blog_public():
        tags.append('<meta name="robots" content="noindex, nofollow">')

    if post is not None:
        canonical_url = canonical_url or get_permalink(post, base_url=base)
        title = title or getattr(post, "display_title", "") or getattr(post, "title", "")
        description = description or getattr(post, "meta_desc", "") or getattr(post, "display_excerpt", "")
        og_type = "article" if getattr(post, "content_type", "post") == "post" else "website"
        tags.append(f'<link rel="shortlink" href="{base}/?p={post.id}">')

    if canonical_url:
        tags.append(f'<link rel="canonical" href="{_html.escape(canonical_url, quote=True)}">')
        tags.append(f'<meta property="og:url" content="{_html.escape(canonical_url, quote=True)}">')

    if title:
        tags.append(f'<meta property="og:title" content="{_html.escape(title, quote=True)}">')
        tags.append(f'<meta name="twitter:title" content="{_html.escape(title, quote=True)}">')
    if description:
        tags.append(f'<meta property="og:description" content="{_html.escape(description, quote=True)}">')
        tags.append(f'<meta name="twitter:description" content="{_html.escape(description, quote=True)}">')
    tags.append(f'<meta property="og:type" content="{_html.escape(og_type, quote=True)}">')
    tags.append(f'<meta property="og:site_name" content="{_html.escape(site_name, quote=True)}">')
    tags.append('<meta name="twitter:card" content="' + ('summary_large_image' if image_url else 'summary') + '">')
    if image_url:
        abs_img = image_url if image_url.startswith("http") else f"{base}{image_url}"
        tags.append(f'<meta property="og:image" content="{_html.escape(abs_img, quote=True)}">')
        tags.append(f'<meta name="twitter:image" content="{_html.escape(abs_img, quote=True)}">')

    return "\n".join(tags)
