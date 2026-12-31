"""
modules/admin/tools_services.py – Site Health checks, WXR 1.2 XML Export/Import
(XXE-guarded), and GDPR Personal Data Export/Erase helpers.
"""

from __future__ import annotations

import importlib.util
import os
import re
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

from cms.content.models import Post, PostRevision
from cms.content.slugs import unique_slug
from cms.settings.model import Setting
from cms.taxonomy.service import create_term, get_object_terms, get_term, list_terms, set_object_terms
from cms.users.model import User
from cookie.hooks import hooks
from core import config
from database.meta import delete_meta, get_meta, update_meta
from database.orm import QuerySet, get_connection
from database.py_schema import Comment
from modules.auth.sessions import sessions

_NS_CONTENT = "http://purl.org/rss/1.0/modules/content/"
_NS_EXCERPT = "http://wordpress.org/export/1.2/excerpt/"
_NS_WP = "http://wordpress.org/export/1.2/"
_NS_DC = "http://purl.org/dc/elements/1.1/"

_DTD_OR_ENTITY_RE = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)


# ── Site Health ───────────────────────────────────────────────────────────────

def run_site_health(loader=None, plugin_loader=None) -> dict:
    tests: list[dict] = []

    def add(status: str, category: str, label: str, description: str) -> None:
        tests.append({"status": status, "category": category, "label": label, "description": description})

    py_ok = sys.version_info >= (3, 10)
    add(
        "good" if py_ok else "recommended", "Runtime",
        f"Python {sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
        "Supported Python version." if py_ok else "Upgrade to Python 3.10+ for best performance and security.",
    )

    conn = get_connection()
    dialect = getattr(conn, "dialect", "sqlite")
    try:
        conn.execute("SELECT 1")
        add("good", "Database", f"Database connected ({dialect})", "Database responds normally.")
    except Exception as exc:
        add("critical", "Database", "Database connection error", str(exc))

    add(
        "recommended" if config.DEBUG else "good", "Security",
        "DEBUG mode" + (" enabled" if config.DEBUG else " disabled"),
        "Disable DEBUG=true in production." if config.DEBUG else "Stack traces are hidden from visitors.",
    )

    has_sk = bool(config.SECRET_KEY or Setting.get_value("_secret_key"))
    add(
        "good" if has_sk else "recommended", "Security",
        "Secret key configured" if has_sk else "Using ephemeral secret key",
        "Persistent secret key protects nonces and cookies." if has_sk else "Set SECRET_KEY in .env for multi-worker deployments.",
    )

    writable = False
    try:
        config.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        writable = os.access(str(config.UPLOAD_DIR), os.W_OK)
    except OSError:
        writable = False
    add(
        "good" if writable else "critical", "Filesystem",
        "Uploads directory writable" if writable else "Uploads directory not writable",
        str(config.UPLOAD_DIR),
    )

    add(
        "good" if getattr(sessions, "_db_enabled", False) else "recommended", "Security",
        "Persistent DB session store" if getattr(sessions, "_db_enabled", False) else "In-memory session store",
        "Sessions survive restarts." if getattr(sessions, "_db_enabled", False) else "Enable sessions.use_db(True) for persistence.",
    )

    from blocks.cron import next_scheduled
    cron_ok = next_scheduled("cron.publish_scheduled") is not None
    add(
        "good" if cron_ok else "recommended", "Background Jobs",
        "Scheduled jobs registered" if cron_ok else "Default cron jobs not queued yet",
        "cron.publish_scheduled is scheduled." if cron_ok else "Call ensure_default_events() or hit /py-cron.py.",
    )

    paused = plugin_loader.get_paused() if plugin_loader is not None else {}
    add(
        "critical" if paused else "good", "Plugins",
        f"{len(paused)} paused plugin(s)" if paused else "No crashed plugins",
        (", ".join(sorted(paused)) if paused else "All active plugins loaded cleanly."),
    )

    pil = importlib.util.find_spec("PIL") is not None
    add(
        "good" if pil else "recommended", "Media",
        "Pillow installed" if pil else "Pillow not installed (optional)",
        "Thumbnails and image editing active." if pil else "Install Pillow to enable thumbnails, crop, and rotate.",
    )

    blog_pub = str(Setting.get_value("blog_public", "1")) not in ("0", "false", "no")
    add(
        "good" if blog_pub else "recommended", "SEO",
        "Search engine indexing enabled" if blog_pub else "Search engines discouraged (blog_public=0)",
        "Sitemap & robots.txt allow crawling." if blog_pub else "Update Reading settings when ready to launch.",
    )

    counts = {
        "good": sum(1 for t in tests if t["status"] == "good"),
        "recommended": sum(1 for t in tests if t["status"] == "recommended"),
        "critical": sum(1 for t in tests if t["status"] == "critical"),
    }
    score = "critical" if counts["critical"] else ("should_be_improved" if counts["recommended"] else "good")
    from blocks.cache import wp_cache_stats
    from cms.search import fts_available
    debug_info = {
        "python": sys.version,
        "database_dialect": dialect,
        "debug": config.DEBUG,
        "disallow_file_edit": config.DISALLOW_FILE_EDIT,
        "disallow_file_mods": config.DISALLOW_FILE_MODS,
        "active_theme": loader.active.slug if (loader and loader.active) else "unknown",
        "posts_count": QuerySet(Post).filter(content_type="post").count(),
        "pages_count": QuerySet(Post).filter(content_type="page").count(),
        "users_count": QuerySet(User).count(),
        "comments_count": QuerySet(Comment).count(),
        "cache_backend": wp_cache_stats().get("backend", "memory"),
        "fts5_available": fts_available(),
        "pillow_available": pil,
        "bcrypt_available": importlib.util.find_spec("bcrypt") is not None,
    }
    return {"score": score, "counts": counts, "tests": tests, "debug_info": debug_info}


# ── WXR 1.2 XML Export & Import ───────────────────────────────────────────────

def _wp_export_status(status: str) -> str:
    return "publish" if status == "published" else status


def _wp_import_status(status: str) -> str:
    s = (status or "draft").strip().lower()
    if s == "publish":
        return "published"
    if s in ("draft", "published", "pending", "private", "future", "trash"):
        return s
    return "draft"


def export_wxr(
    *,
    post_type: str = "all",
    status: str = "all",
    author_id: int | None = None,
    base_url: str = "http://localhost",
) -> str:
    ET.register_namespace("content", _NS_CONTENT)
    ET.register_namespace("excerpt", _NS_EXCERPT)
    ET.register_namespace("wp", _NS_WP)
    ET.register_namespace("dc", _NS_DC)

    rss = ET.Element("rss", {"version": "2.0"})
    ch = ET.SubElement(rss, "channel")
    ET.SubElement(ch, "title").text = Setting.get_value("site_name", "PyServer")
    ET.SubElement(ch, "link").text = base_url.rstrip("/")
    ET.SubElement(ch, "description").text = Setting.get_value("site_tagline", "")
    ET.SubElement(ch, "pubDate").text = datetime.now(timezone.utc).strftime("%a, %d %b %Y %H:%M:%S +0000")
    ET.SubElement(ch, f"{{{_NS_WP}}}wxr_version").text = "1.2"

    authors = {u.id: u for u in QuerySet(User).all()}
    for u in authors.values():
        au = ET.SubElement(ch, f"{{{_NS_WP}}}author")
        ET.SubElement(au, f"{{{_NS_WP}}}author_id").text = str(u.id)
        ET.SubElement(au, f"{{{_NS_WP}}}author_login").text = u.user_login or u.email
        ET.SubElement(au, f"{{{_NS_WP}}}author_email").text = u.email
        ET.SubElement(au, f"{{{_NS_WP}}}author_display_name").text = u.display_name or u.name

    for cat in list_terms("category"):
        cn = ET.SubElement(ch, f"{{{_NS_WP}}}category")
        ET.SubElement(cn, f"{{{_NS_WP}}}term_id").text = str(cat["term_id"])
        ET.SubElement(cn, f"{{{_NS_WP}}}category_nicename").text = cat["slug"]
        ET.SubElement(cn, f"{{{_NS_WP}}}cat_name").text = cat["name"]

    for tag in list_terms("post_tag"):
        tn = ET.SubElement(ch, f"{{{_NS_WP}}}tag")
        ET.SubElement(tn, f"{{{_NS_WP}}}term_id").text = str(tag["term_id"])
        ET.SubElement(tn, f"{{{_NS_WP}}}tag_slug").text = tag["slug"]
        ET.SubElement(tn, f"{{{_NS_WP}}}tag_name").text = tag["name"]

    qs = QuerySet(Post)
    if post_type in ("post", "page"):
        qs = qs.filter(content_type=post_type)
    else:
        qs = qs.filter(content_type__in=["post", "page"])
    if status and status != "all":
        qs = qs.filter(status=status)
    if author_id:
        qs = qs.filter(author_id=int(author_id))

    for p in qs.order_by("id").all():
        item = ET.SubElement(ch, "item")
        ET.SubElement(item, "title").text = p.title
        path_prefix = "/pages/" if p.content_type == "page" else "/posts/"
        ET.SubElement(item, "link").text = f"{base_url.rstrip('/')}{path_prefix}{p.slug}"
        creator = authors.get(p.author_id)
        ET.SubElement(item, f"{{{_NS_DC}}}creator").text = (creator.user_login or creator.email) if creator else "admin"
        ET.SubElement(item, f"{{{_NS_CONTENT}}}encoded").text = p.body or ""
        ET.SubElement(item, f"{{{_NS_EXCERPT}}}encoded").text = p.excerpt or ""
        ET.SubElement(item, f"{{{_NS_WP}}}post_id").text = str(p.id)
        ET.SubElement(item, f"{{{_NS_WP}}}post_date").text = (p.published_at or p.created_at or "")[:19]
        ET.SubElement(item, f"{{{_NS_WP}}}post_name").text = p.slug
        ET.SubElement(item, f"{{{_NS_WP}}}status").text = _wp_export_status(p.status)
        ET.SubElement(item, f"{{{_NS_WP}}}post_type").text = p.content_type
        ET.SubElement(item, f"{{{_NS_WP}}}post_parent").text = str(p.post_parent or 0)
        ET.SubElement(item, f"{{{_NS_WP}}}menu_order").text = str(p.menu_order or 0)

        for tax in ("category", "post_tag"):
            for t in get_object_terms(p.id, tax):
                cnode = ET.SubElement(item, "category", {"domain": tax, "nicename": t["slug"]})
                cnode.text = t["name"]

        pmeta = get_meta("post", p.id) or {}
        for mk, vals in pmeta.items():
            for mv in vals:
                pm = ET.SubElement(item, f"{{{_NS_WP}}}postmeta")
                ET.SubElement(pm, f"{{{_NS_WP}}}meta_key").text = mk
                ET.SubElement(pm, f"{{{_NS_WP}}}meta_value").text = str(mv or "")

    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(rss, encoding="unicode")


def import_wxr(xml_text: str, *, default_author_id: int) -> dict:
    if not xml_text or not xml_text.strip():
        raise ValueError("WXR XML content is empty.")
    if _DTD_OR_ENTITY_RE.search(xml_text):
        raise ValueError("Unsafe XML DTD/ENTITY declarations are rejected.")
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise ValueError(f"Invalid XML: {exc}") from exc

    channel = root.find("channel")
    if channel is None:
        raise ValueError("WXR archive is missing <channel> element.")

    users_by_login = {(u.user_login or u.email).lower(): u.id for u in QuerySet(User).all()}
    terms_created = 0
    for cnode in channel.findall(f"{{{_NS_WP}}}category"):
        cname = (cnode.findtext(f"{{{_NS_WP}}}cat_name") or "").strip()
        cslug = (cnode.findtext(f"{{{_NS_WP}}}category_nicename") or "").strip() or None
        if cname and not get_term("category", slug=cslug or cname.lower()):
            create_term("category", cname, slug=cslug)
            terms_created += 1
    for tnode in channel.findall(f"{{{_NS_WP}}}tag"):
        tname = (tnode.findtext(f"{{{_NS_WP}}}tag_name") or "").strip()
        tslug = (tnode.findtext(f"{{{_NS_WP}}}tag_slug") or "").strip() or None
        if tname and not get_term("post_tag", slug=tslug or tname.lower()):
            create_term("post_tag", tname, slug=tslug)
            terms_created += 1

    imported = 0
    skipped = 0
    for item in channel.findall("item"):
        ptype = (item.findtext(f"{{{_NS_WP}}}post_type") or "post").strip().lower()
        if ptype not in ("post", "page"):
            skipped += 1
            continue
        title = (item.findtext("title") or "").strip()
        if not title:
            skipped += 1
            continue
        body = item.findtext(f"{{{_NS_CONTENT}}}encoded") or ""
        excerpt = item.findtext(f"{{{_NS_EXCERPT}}}encoded") or ""
        slug_raw = (item.findtext(f"{{{_NS_WP}}}post_name") or title).strip()
        status = _wp_import_status(item.findtext(f"{{{_NS_WP}}}status") or "draft")
        creator = (item.findtext(f"{{{_NS_DC}}}creator") or "").strip().lower()
        author_id = users_by_login.get(creator, default_author_id)
        menu_order = int(item.findtext(f"{{{_NS_WP}}}menu_order") or 0)

        post = QuerySet(Post).create(
            title=title,
            slug=unique_slug(slug_raw, table="posts"),
            body=body,
            excerpt=excerpt,
            content_type=ptype,
            author_id=author_id,
            status=status,
            published_at=(item.findtext(f"{{{_NS_WP}}}post_date") or "").strip() or None,
            menu_order=menu_order,
            revision=1,
        )
        PostRevision.snapshot(post, changed_by=author_id, note="Imported from WXR")

        cats, tags = [], []
        for cat_el in item.findall("category"):
            domain = cat_el.attrib.get("domain", "")
            val = (cat_el.attrib.get("nicename") or cat_el.text or "").strip()
            if not val:
                continue
            if domain == "category":
                found = get_term("category", slug=val)
                if found:
                    cats.append(found["term_id"])
            elif domain == "post_tag":
                tags.append(cat_el.text.strip() if cat_el.text else val)
        if ptype == "post":
            if cats:
                set_object_terms(post.id, "category", cats, create_missing=False)
            if tags:
                set_object_terms(post.id, "post_tag", tags, create_missing=True)

        for pm in item.findall(f"{{{_NS_WP}}}postmeta"):
            mk = (pm.findtext(f"{{{_NS_WP}}}meta_key") or "").strip()
            mv = pm.findtext(f"{{{_NS_WP}}}meta_value") or ""
            if mk:
                update_meta("post", post.id, mk, mv)

        imported += 1

    return {"imported": imported, "skipped": skipped, "terms_created": terms_created}


# ── GDPR Personal Data Export & Erase ─────────────────────────────────────────

def export_personal_data(email: str) -> dict:
    target = (email or "").strip().lower()
    if not target or "@" not in target:
        raise ValueError("Enter a valid email address.")
    user = QuerySet(User).filter(email=target).first()
    report = {
        "email": target,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "user": None,
        "user_meta": {},
        "posts": [],
        "comments": [],
    }
    if user:
        report["user"] = {
            "id": user.id,
            "username": user.user_login,
            "name": user.display_name or user.name,
            "first_name": user.first_name,
            "last_name": user.last_name,
            "email": user.email,
            "url": user.user_url,
            "bio": user.bio,
            "role": user.role,
            "created_at": user.created_at,
        }
        report["user_meta"] = {
            k: v for k, v in (get_meta("user", user.id) or {}).items()
            if not k.startswith("_application_passwords")
        }
        report["posts"] = [
            {"id": p.id, "title": p.title, "slug": p.slug, "type": p.content_type, "status": p.status, "created_at": p.created_at}
            for p in QuerySet(Post).filter(author_id=user.id).all()
        ]
    report["comments"] = [
        {
            "id": c.id, "post_id": c.comment_post_id, "author": c.comment_author,
            "email": c.comment_author_email, "ip": c.comment_author_ip,
            "content": c.comment_content, "date": c.comment_date,
        }
        for c in QuerySet(Comment).filter(comment_author_email=target).all()
    ]
    return hooks.apply_filters("privacy.export_personal_data", report, target)


def erase_personal_data(email: str) -> dict:
    target = (email or "").strip().lower()
    if not target or "@" not in target:
        raise ValueError("Enter a valid email address.")
    comments_erased = 0
    for c in QuerySet(Comment).filter(comment_author_email=target).all():
        c.comment_author = "Anonymous"
        c.comment_author_email = ""
        c.comment_author_url = ""
        c.comment_author_ip = ""
        c.comment_agent = ""
        c.save()
        comments_erased += 1

    user_anonymized = False
    user = QuerySet(User).filter(email=target).first()
    if user:
        user.first_name = ""
        user.last_name = ""
        user.bio = ""
        user.user_url = ""
        user.nickname = "Anonymous"
        user.display_name = "Anonymous"
        user.name = "Anonymous"
        user.save()
        for key in list((get_meta("user", user.id) or {}).keys()):
            if not key.startswith("_"):
                delete_meta("user", user.id, key)
        user_anonymized = True

    result = {"email": target, "comments_anonymized": comments_erased, "user_anonymized": user_anonymized}
    hooks.run_hook("privacy.erase_personal_data", target, result)
    return result
