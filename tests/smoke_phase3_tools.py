"""
tests/smoke_phase3_tools.py – End-to-end smoke tests for Phase 3.3:
Site Health UI & REST API, WXR 1.2 XML Export/Import (w/ XXE guard),
GDPR Personal Data Export & Erase/Anonymize, and upgraded Tools screens.

Run: python tests/smoke_phase3_tools.py
"""

from __future__ import annotations

import json
import os
import sys
import xml.etree.ElementTree as ET
from urllib.parse import urlencode

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DB_PATH"] = ":memory:"

import app as _app
from blocks.csrf import csrf_token_for
from cms.comments.service import create_comment
from cms.content.service import create_page, create_post, get_post_by_slug
from cms.taxonomy.service import create_term, get_object_terms, set_object_terms
from cms.users.model import User
from core.request import Request
from database.meta import get_meta, update_meta
from database.orm import QuerySet
from database.py_schema import Comment
from modules.admin.tools_services import import_wxr
from modules.auth.app_passwords import create_application_password
from modules.auth.service import register
from modules.auth.sessions import sessions

PASS = "\033[92m✔\033[0m"
FAIL = "\033[91m✘\033[0m"
_failures: list[str] = []


def check(label: str, cond: bool, detail: str = "") -> None:
    print(f"  {PASS if cond else FAIL}  {label}" + (f"  [{detail}]" if detail else ""))
    if not cond:
        _failures.append(label)


def section(title: str) -> None:
    print(f"\n── {title} {'─' * max(0, 60 - len(title))}")


def req(method: str, path: str, form_pairs=None, headers=None, cookie: str = ""):
    h = dict(headers or {})
    body = b""
    if form_pairs is not None:
        body = urlencode(form_pairs, doseq=True).encode()
        h.setdefault("Content-Type", "application/x-www-form-urlencoded")
    if cookie:
        h["Cookie"] = f"pysess={cookie}"
    return _app.logged.dispatch(Request(method, path, h, body))


admin = User.objects.get(email="alice@example.com")
editor = User.objects.get(email="bob@example.com")
a_tok = sessions.create(user_id=admin.id, email=admin.email, role=admin.role, name=admin.name)
e_tok = sessions.create(user_id=editor.id, email=editor.email, role=editor.role, name=editor.name)
a_csrf = csrf_token_for(Request("GET", "/", {"Cookie": f"pysess={a_tok}"}))

# ── 1. Site Health & Tools Menu ───────────────────────────────────────────────
section("1. Site Health UI, REST API & Tools hub")
r_tools = req("GET", "/py-admin/tools.py", cookie=a_tok)
check("tools hub links all new tools",
      r_tools.status == 200
      and "/py-admin/site-health.py" in r_tools.body
      and "/py-admin/export.py" in r_tools.body
      and "/py-admin/import.py" in r_tools.body
      and "/py-admin/export-personal-data.py" in r_tools.body
      and "/py-admin/erase-personal-data.py" in r_tools.body)

check("editor blocked from site-health.py (403)", req("GET", "/py-admin/site-health.py", cookie=e_tok).status == 403)
r_sh = req("GET", "/py-admin/site-health.py", cookie=a_tok)
check("admin loads site-health.py with Debug Info", r_sh.status == 200 and "Debug Info" in r_sh.body and "database_dialect" in r_sh.body)
r_sh_api = req("GET", "/wp-json/wp-site-health/v1/tests", headers={"X-Session-Token": a_tok})
sh_d = json.loads(r_sh_api.body)
check("GET /wp-json/wp-site-health/v1/tests returns report",
      r_sh_api.status == 200 and "tests" in sh_d and "debug_info" in sh_d)

# ── 2. WXR 1.2 XML Export & Import ────────────────────────────────────────────
section("2. WXR 1.2 XML export & import (w/ XXE guard)")
cat = create_term("category", "WXR Cat")
p_exp = create_post("Exported Post", "<p>Portable body</p>", admin.id, status="published", slug="exported-post")
set_object_terms(p_exp.id, "category", [cat["term_id"]])
set_object_terms(p_exp.id, "post_tag", ["migration"], create_missing=True)
update_meta("post", p_exp.id, "custom_key", "custom_val")
pg_exp = create_page("Exported Page", "<p>Page body</p>", admin.id, status="published", slug="exported-page")

r_exp = req("POST", "/py-admin/export.py", form_pairs=[("post_type", "all"), ("status", "all"), ("_csrf", a_csrf)], cookie=a_tok)
valid_xml = False
try:
    ET.fromstring(r_exp.body)
    valid_xml = True
except ET.ParseError:
    pass
check("export.py downloads valid WXR 1.2 XML attachment",
      r_exp.status == 200 and valid_xml
      and "attachment" in r_exp.headers.get("Content-Disposition", "")
      and "wxr_version>1.2<" in r_exp.body
      and "Exported Post" in r_exp.body
      and "custom_val" in r_exp.body)

xxe_blocked = False
try:
    import_wxr('<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><rss><channel/></rss>', default_author_id=admin.id)
except ValueError:
    xxe_blocked = True
check("import_wxr blocks XXE DTD/ENTITY payloads", xxe_blocked)

synthetic_wxr = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/"
     xmlns:excerpt="http://wordpress.org/export/1.2/excerpt/"
     xmlns:wp="http://wordpress.org/export/1.2/"
     xmlns:dc="http://purl.org/dc/elements/1.1/">
  <channel>
    <wp:wxr_version>1.2</wp:wxr_version>
    <wp:category><wp:category_nicename>imported-cat</wp:category_nicename><wp:cat_name>Imported Cat</wp:cat_name></wp:category>
    <item>
      <title>Migrated From WP</title>
      <dc:creator>alice</dc:creator>
      <content:encoded>&lt;p&gt;Hello from WordPress!&lt;/p&gt;</content:encoded>
      <excerpt:encoded>WP summary</excerpt:encoded>
      <wp:post_name>migrated-from-wp</wp:post_name>
      <wp:status>publish</wp:status>
      <wp:post_type>post</wp:post_type>
      <category domain="category" nicename="imported-cat">Imported Cat</category>
      <category domain="post_tag" nicename="wp-tag">wp-tag</category>
      <wp:postmeta><wp:meta_key>origin</wp:meta_key><wp:meta_value>wordpress</wp:meta_value></wp:postmeta>
    </item>
  </channel>
</rss>"""
r_imp = req("POST", "/py-admin/import.py", form_pairs=[("wxr_xml", synthetic_wxr), ("_csrf", a_csrf)], cookie=a_tok)
imp_post = get_post_by_slug("migrated-from-wp")
check("import.py creates post, category, tag & postmeta",
      r_imp.status == 200 and imp_post.status == "published"
      and any(t["slug"] == "imported-cat" for t in get_object_terms(imp_post.id, "category"))
      and any(t["name"] == "wp-tag" for t in get_object_terms(imp_post.id, "post_tag"))
      and get_meta("post", imp_post.id, "origin") == "wordpress")

# ── 3. GDPR Personal Data Export & Erase ──────────────────────────────────────
section("3. GDPR personal data export & erase")
gdpr_u = register("Jane GDPR", "jane.gdpr@example.com", "JaneGDPR-Strong-2026!", role="subscriber", username="janegdpr")
gdpr_u.first_name = "Jane"
gdpr_u.last_name = "Doe"
gdpr_u.bio = "Private bio"
gdpr_u.save()
update_meta("user", gdpr_u.id, "phone", "555-0100")
create_application_password(gdpr_u.id, "Secret Token")
gdpr_c = create_comment(p_exp.id, "GDPR comment", author="Jane GDPR", email="jane.gdpr@example.com", ip="203.0.113.88", skip_rate_limit=True)

r_gx = req("POST", "/py-admin/export-personal-data.py", form_pairs=[("email", "jane.gdpr@example.com"), ("_csrf", a_csrf)], cookie=a_tok)
gx_data = json.loads(r_gx.body)
check("GDPR export returns user/meta/comments & omits _application_passwords",
      r_gx.status == 200
      and "attachment" in r_gx.headers.get("Content-Disposition", "")
      and gx_data["user"]["first_name"] == "Jane"
      and "phone" in gx_data["user_meta"]
      and not any("application_password" in k for k in gx_data["user_meta"])
      and len(gx_data["comments"]) == 1)

r_ge = req("POST", "/py-admin/erase-personal-data.py", form_pairs=[("email", "jane.gdpr@example.com"), ("_csrf", a_csrf)], cookie=a_tok)
fresh_u = QuerySet(User).get(id=gdpr_u.id)
fresh_c = QuerySet(Comment).get(id=gdpr_c.id)
check("GDPR erase anonymizes user profile, usermeta & comment PII",
      r_ge.status == 200
      and fresh_u.first_name == "" and fresh_u.bio == "" and fresh_u.display_name == "Anonymous"
      and get_meta("user", gdpr_u.id, "phone") is None
      and fresh_c.comment_author == "Anonymous" and fresh_c.comment_author_email == "" and fresh_c.comment_author_ip == "")

# ── Summary ───────────────────────────────────────────────────────────────────
print()
if _failures:
    print(f"\033[91m  {len(_failures)} smoke check(s) FAILED:\033[0m")
    for name in _failures:
        print(f"    • {name}")
    sys.exit(1)
print("\033[92m  All Phase 3.3 smoke checks passed.\033[0m\n")
