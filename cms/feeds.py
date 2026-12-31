"""
cms/feeds.py – Pure-stdlib XML syndication feeds: RSS 2.0, Atom 1.0, RDF 1.0, and Comments RSS.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import format_datetime

from cms.routing.rewrites import get_permalink
from cookie.formatting import render_content


def _parse_dt(raw: str | None) -> datetime:
    if raw:
        try:
            dt = datetime.fromisoformat(str(raw).replace("Z", "")[:19])
            return dt.replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    return datetime.now(timezone.utc)


def _xml_str(root: ET.Element) -> str:
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode")


def generate_rss(
    posts: list,
    *,
    title: str,
    link: str,
    description: str,
    feed_url: str,
    full_text: bool = True,
) -> str:
    rss = ET.Element("rss", {"version": "2.0", "xmlns:atom": "http://www.w3.org/2005/Atom", "xmlns:content": "http://purl.org/rss/1.0/modules/content/"})
    ch = ET.SubElement(rss, "channel")
    ET.SubElement(ch, "title").text = title
    ET.SubElement(ch, "link").text = link
    ET.SubElement(ch, "description").text = description
    ET.SubElement(ch, "atom:link", {"href": feed_url, "rel": "self", "type": "application/rss+xml"})
    ET.SubElement(ch, "lastBuildDate").text = format_datetime(datetime.now(timezone.utc))

    base = link.rstrip("/")
    for p in posts:
        item = ET.SubElement(ch, "item")
        url = get_permalink(p, base_url=base)
        ET.SubElement(item, "title").text = p.title
        ET.SubElement(item, "link").text = url
        ET.SubElement(item, "guid", {"isPermaLink": "false"}).text = f"{base}/?p={p.id}"
        ET.SubElement(item, "pubDate").text = format_datetime(_parse_dt(p.published_at or p.created_at))
        ET.SubElement(item, "description").text = p.display_excerpt
        if full_text:
            ET.SubElement(item, "content:encoded").text = render_content(p.body or "", post=p)
    return _xml_str(rss)


def generate_atom(
    posts: list,
    *,
    title: str,
    link: str,
    subtitle: str,
    feed_url: str,
    full_text: bool = True,
) -> str:
    feed = ET.Element("feed", {"xmlns": "http://www.w3.org/2005/Atom"})
    ET.SubElement(feed, "title").text = title
    ET.SubElement(feed, "subtitle").text = subtitle
    ET.SubElement(feed, "id").text = feed_url
    ET.SubElement(feed, "link", {"href": link, "rel": "alternate"})
    ET.SubElement(feed, "link", {"href": feed_url, "rel": "self", "type": "application/atom+xml"})
    ET.SubElement(feed, "updated").text = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    base = link.rstrip("/")
    for p in posts:
        entry = ET.SubElement(feed, "entry")
        url = get_permalink(p, base_url=base)
        ET.SubElement(entry, "title").text = p.title
        ET.SubElement(entry, "id").text = url
        ET.SubElement(entry, "link", {"href": url, "rel": "alternate"})
        ET.SubElement(entry, "updated").text = _parse_dt(p.updated_at or p.published_at or p.created_at).strftime("%Y-%m-%dT%H:%M:%SZ")
        ET.SubElement(entry, "summary").text = p.display_excerpt
        if full_text:
            ET.SubElement(entry, "content", {"type": "html"}).text = render_content(p.body or "", post=p)
    return _xml_str(feed)


def generate_rdf(
    posts: list,
    *,
    title: str,
    link: str,
    description: str,
    feed_url: str,
) -> str:
    rdf = ET.Element("rdf:RDF", {
        "xmlns:rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
        "xmlns": "http://purl.org/rss/1.0/",
    })
    ch = ET.SubElement(rdf, "channel", {"rdf:about": feed_url})
    ET.SubElement(ch, "title").text = title
    ET.SubElement(ch, "link").text = link
    ET.SubElement(ch, "description").text = description
    items_node = ET.SubElement(ch, "items")
    seq = ET.SubElement(items_node, "rdf:Seq")

    base = link.rstrip("/")
    for p in posts:
        url = get_permalink(p, base_url=base)
        ET.SubElement(seq, "rdf:li", {"rdf:resource": url})
        item = ET.SubElement(rdf, "item", {"rdf:about": url})
        ET.SubElement(item, "title").text = p.title
        ET.SubElement(item, "link").text = url
        ET.SubElement(item, "description").text = p.display_excerpt
    return _xml_str(rdf)


def generate_comments_rss(
    comments: list,
    *,
    title: str,
    link: str,
    description: str,
    feed_url: str,
    post_map: dict | None = None,
) -> str:
    rss = ET.Element("rss", {"version": "2.0", "xmlns:atom": "http://www.w3.org/2005/Atom"})
    ch = ET.SubElement(rss, "channel")
    ET.SubElement(ch, "title").text = title
    ET.SubElement(ch, "link").text = link
    ET.SubElement(ch, "description").text = description
    ET.SubElement(ch, "atom:link", {"href": feed_url, "rel": "self", "type": "application/rss+xml"})
    base = link.rstrip("/")
    pm = post_map or {}
    for c in comments:
        post = pm.get(c.comment_post_id)
        p_url = get_permalink(post, base_url=base) if post else base
        item = ET.SubElement(ch, "item")
        ET.SubElement(item, "title").text = f"Comment on {post.title if post else 'Post'} by {c.comment_author}"
        ET.SubElement(item, "link").text = f"{p_url}#comment-{c.id}"
        ET.SubElement(item, "guid", {"isPermaLink": "false"}).text = f"{base}/?c={c.id}"
        ET.SubElement(item, "pubDate").text = format_datetime(_parse_dt(c.comment_date))
        ET.SubElement(item, "description").text = c.comment_content
    return _xml_str(rss)
