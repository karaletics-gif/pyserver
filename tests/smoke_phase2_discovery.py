"""
tests/smoke_phase2_discovery.py – End-to-end smoke tests for Phase 2.3:
Rewrite API, Permalinks, _wp_old_slug 301 redirects, ?p=<id> shortlink,
RSS/Atom/RDF/comments feeds, /wp-sitemap.xml, /robots.txt, blog_public,
author & date archives, pretty pagination, and canonical/OpenGraph SEO tags.

Run: python tests/smoke_phase2_discovery.py
"""

from __future__ import annotations

import os
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DB_PATH"] = ":memory:"

import app as _app
from cms.comments.service import create_comment
from cms.content.service import create_page, create_post, get_post_by_slug, update_post
from cms.routing.rewrites import add_rewrite_rule, clear_rewrite_rules, get_permalink
from cms.settings.model import Setting
from cms.taxonomy.service import create_term, set_object_terms
from cms.users.model import User
from core.request import Request
from core.response import Response
from modules.auth.service import register

PASS = "\033[92m✔\033[0m"
FAIL = "\033[91m✘\033[0m"
_failures: list[str] = []


def check(label: str, cond: bool, detail: str = "") -> None:
    print(f"  {PASS if cond else FAIL}  {label}" + (f"  [{detail}]" if detail else ""))
    if not cond:
        _failures.append(label)


def section(title: str) -> None:
    print(f"\n── {title} {'─' * max(0, 60 - len(title))}")


def req(method: str, path: str, headers=None):
    h = {"Host": "example.test", **(headers or {})}
    return _app.logged.dispatch(Request(method, path, h, b""))


admin = User.objects.get(email="alice@example.com")
writer = register("Ada Writer", "ada.writer@example.com", "AdaWriter-Strong-2026!", role="author", username="adawriter")

cat = create_term("category", "Discovery")
pub = create_post("SEO Guide", "Complete **guide** to SEO.\n\nSecond para.", writer.id, status="published", slug="old-seo-slug", meta_desc="Learn SEO")
draft = create_post("Hidden Draft", "Secret draft text", writer.id, status="draft")
pg = create_page("Privacy", "Privacy details", admin.id, status="published")
set_object_terms(pub.id, "category", [cat["term_id"]])
c_ok = create_comment(pub.id, "Nice guide!", user=admin, skip_rate_limit=True)
c_pend = create_comment(pub.id, "Pending thought", author="Bob", email="bob@example.com", skip_rate_limit=True)

# ── 1. Permalinks, Rewrite Rules, Shortlink & _wp_old_slug Redirects ──────────
section("1. Permalinks, rewrites, shortlink & old-slug 301")
Setting.set_value("permalink_structure", "/%year%/%monthnum%/%postname%/")
try:
    ym = (pub.published_at or pub.created_at)[:7].replace("-", "/")
    expected_perm = f"/{ym}/old-seo-slug/"
    check("custom permalink_structure formats URL", get_permalink(pub) == expected_perm, get_permalink(pub))
    r_custom = req("GET", expected_perm)
    check("custom permalink URL resolves via rewrite fallback (200)",
          r_custom.status == 200 and "SEO Guide" in r_custom.body)
finally:
    Setting.set_value("permalink_structure", "/posts/%postname%")

add_rewrite_rule(r"^/hello/(\w+)$", lambda request, m: Response.text(f"hi {m.group(1)}"))
try:
    r_rw = req("GET", "/hello/world")
    check("custom add_rewrite_rule dispatches cleanly", r_rw.status == 200 and r_rw.body == "hi world")
finally:
    clear_rewrite_rules()

r_short = req("GET", f"/?p={pub.id}")
check("?p=<id> shortlink redirects to canonical post URL",
      r_short.status == 302 and r_short.headers.get("Location") == f"/posts/{pub.slug}")
check("?p=999999 returns 404", req("GET", "/?p=999999").status == 404)

pub = update_post(pub.id, writer.id, slug="new-seo-slug")
r_old = req("GET", "/posts/old-seo-slug")
check("renamed published post redirects 301 from old slug",
      r_old.status == 301 and r_old.headers.get("Location") == "/posts/new-seo-slug")

# ── 2. RSS 2.0, Atom 1.0, RDF & Comments Feeds ────────────────────────────────
section("2. Syndication feeds (RSS, Atom, RDF, comments)")
for path, ctype_part, must_have in (
    ("/feed/", "rss+xml", "SEO Guide"),
    ("/feed/atom/", "atom+xml", "SEO Guide"),
    ("/feed/rdf/", "rdf+xml", "SEO Guide"),
    ("/comments/feed/", "rss+xml", "Nice guide!"),
    (f"/category/{cat['slug']}/feed", "rss+xml", "SEO Guide"),
    (f"/posts/{pub.slug}/feed", "rss+xml", "Nice guide!"),
):
    resp = req("GET", path)
    valid_xml = False
    try:
        ET.fromstring(resp.body)
        valid_xml = True
    except ET.ParseError as exc:
        print(f"    XML error on {path}: {exc}")
    check(f"{path} returns valid XML with expected content",
          resp.status == 200 and ctype_part in resp.content_type and valid_xml and must_have in resp.body)

check("feeds exclude draft posts & pending comments",
      "Hidden Draft" not in req("GET", "/feed/").body
      and "Pending thought" not in req("GET", "/comments/feed/").body)

Setting.set_value("rss_use_excerpt", "1")
try:
    check("rss_use_excerpt=1 omits content:encoded", "content:encoded" not in req("GET", "/feed/").body)
finally:
    Setting.set_value("rss_use_excerpt", "0")

# ── 3. XML Sitemaps & robots.txt ──────────────────────────────────────────────
section("3. XML sitemaps, robots.txt & blog_public")
r_sm = req("GET", "/wp-sitemap.xml")
sm_ok = False
try:
    ET.fromstring(r_sm.body)
    sm_ok = True
except ET.ParseError:
    pass
check("/wp-sitemap.xml returns valid sitemap index",
      r_sm.status == 200 and sm_ok and "wp-sitemap-posts-1.xml" in r_sm.body and "wp-sitemap-pages-1.xml" in r_sm.body)

r_sm_posts = req("GET", "/wp-sitemap-posts-1.xml")
check("/wp-sitemap-posts-1.xml includes published & hides draft",
      r_sm_posts.status == 200 and "new-seo-slug" in r_sm_posts.body and "hidden-draft" not in r_sm_posts.body)

r_rob = req("GET", "/robots.txt")
check("/robots.txt disallows /py-admin/ & advertises Sitemap",
      r_rob.status == 200 and "Disallow: /py-admin/" in r_rob.body and "Sitemap: http://example.test/wp-sitemap.xml" in r_rob.body)

Setting.set_value("blog_public", "0")
try:
    check("blog_public=0 disallows all in robots.txt", "Disallow: /" in req("GET", "/robots.txt").body and "Sitemap:" not in req("GET", "/robots.txt").body)
    check("blog_public=0 returns 404 for /wp-sitemap.xml", req("GET", "/wp-sitemap.xml").status == 404)
    check("blog_public=0 adds noindex, nofollow meta", "noindex, nofollow" in req("GET", "/").body)
finally:
    Setting.set_value("blog_public", "1")

# ── 4. Author & Date Archives + Pretty Pagination ─────────────────────────────
section("4. Author & date archives + pretty pagination")
r_auth = req("GET", f"/author/{writer.user_nicename}")
check("author archive shows writer's published posts & hides drafts",
      r_auth.status == 200 and "SEO Guide" in r_auth.body and "Hidden Draft" not in r_auth.body)
check("missing author archive returns 404", req("GET", "/author/no-such-author").status == 404)

stamp = (pub.published_at or pub.created_at)[:10].split("-")
r_yr = req("GET", f"/{stamp[0]}/")
r_mo = req("GET", f"/{stamp[0]}/{stamp[1]}/")
r_dy = req("GET", f"/{stamp[0]}/{stamp[1]}/{stamp[2]}")
check("year/month/day archives resolve (200)",
      r_yr.status == 200 and r_mo.status == 200 and r_dy.status == 200 and "SEO Guide" in r_dy.body)
check("pretty pagination /posts/page/1 & /category/<slug>/page/1 work",
      req("GET", "/posts/page/1").status == 200 and req("GET", f"/category/{cat['slug']}/page/1").status == 200)

# ── 5. SEO / OpenGraph / Discovery Tags ───────────────────────────────────────
section("5. Canonical, shortlink, OpenGraph & discovery meta tags")
r_single = req("GET", f"/posts/{pub.slug}")
for snippet in (
    'rel="canonical" href="http://example.test/posts/new-seo-slug"',
    f'rel="shortlink" href="http://example.test/?p={pub.id}"',
    'property="og:title" content="SEO Guide"',
    'property="og:description" content="Learn SEO"',
    'property="og:type" content="article"',
    'name="twitter:card"',
    'type="application/rss+xml"',
    'type="application/atom+xml"',
):
    check(f"single post head includes {snippet}", snippet in r_single.body)

_app.loader.switch("minimal")
try:
    check("minimal theme renders SEO & discovery tags",
          'property="og:title" content="SEO Guide"' in req("GET", f"/posts/{pub.slug}").body)
finally:
    _app.loader.switch("default")

# ── Summary ───────────────────────────────────────────────────────────────────
print()
if _failures:
    print(f"\033[91m  {len(_failures)} smoke check(s) FAILED:\033[0m")
    for name in _failures:
        print(f"    • {name}")
    sys.exit(1)
print("\033[92m  All Phase 2.3 smoke checks passed.\033[0m\n")
