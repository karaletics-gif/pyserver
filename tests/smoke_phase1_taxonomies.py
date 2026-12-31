"""
tests/smoke_phase1_taxonomies.py – End-to-end smoke tests for Phase 1.2:
Taxonomies (Categories, Tags, Custom Taxonomies, Relationships, Term Meta,
Converter, Admin UI, Public Archives, Post Editor multi-checkboxes, and REST API).

Run: python tests/smoke_phase1_taxonomies.py
"""

from __future__ import annotations

import json
import os
import sys
from urllib.parse import urlencode

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DB_PATH"] = ":memory:"

import app as _app
from blocks.csrf import csrf_token_for
from cms.content.service import create_post, delete_post, update_post
from cms.taxonomy.service import (
    TaxonomyError,
    add_term_meta,
    convert_term_taxonomy,
    create_term,
    delete_term,
    ensure_default_category,
    get_object_terms,
    get_term,
    get_term_meta,
    list_terms,
    register_taxonomy,
    set_object_terms,
    update_term,
)
from cms.users.model import User
from core.request import Request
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


def req(method: str, path: str, form_pairs=None, headers=None, cookie: str = "", raw_body: bytes | None = None):
    h = dict(headers or {})
    body = b""
    if raw_body is not None:
        body = raw_body
    elif form_pairs is not None:
        body = urlencode(form_pairs, doseq=True).encode()
        h.setdefault("Content-Type", "application/x-www-form-urlencoded")
    if cookie:
        h["Cookie"] = f"pysess={cookie}"
    return _app.logged.dispatch(Request(method, path, h, body))


admin = User.objects.get(email="alice@example.com")
editor = User.objects.get(email="bob@example.com")
author = register("Auth One", "auth1@example.com", "AuthOne-Strong-2026!", role="author", username="auth1")
a_tok = sessions.create(user_id=admin.id, email=admin.email, role=admin.role, name=admin.name)
e_tok = sessions.create(user_id=editor.id, email=editor.email, role=editor.role, name=editor.name)
au_tok = sessions.create(user_id=author.id, email=author.email, role=author.role, name=author.name)
a_csrf = csrf_token_for(Request("GET", "/", {"Cookie": f"pysess={a_tok}"}))
e_csrf = csrf_token_for(Request("GET", "/", {"Cookie": f"pysess={e_tok}"}))

# ── 1. Service CRUD, Hierarchy & Guards ───────────────────────────────────────
section("1. Taxonomy service CRUD, hierarchy & cycle guard")
default_cat = ensure_default_category()
check("default Uncategorized category created", default_cat["slug"] == "uncategorized")
del_default_blocked = False
try:
    delete_term("category", default_cat["term_id"])
except TaxonomyError:
    del_default_blocked = True
check("cannot delete default category", del_default_blocked)

news = create_term("category", "News", description="Site news")
tech = create_term("category", "Tech", parent=news["term_id"])
ai = create_term("category", "AI", parent=tech["term_id"])
tree = list_terms("category")
depths = {t["slug"]: t["depth"] for t in tree}
check("hierarchical depths calculated", depths.get("news") == 0 and depths.get("tech") == 1 and depths.get("ai") == 2, str(depths))

cycle_blocked = False
try:
    update_term("category", news["term_id"], parent=ai["term_id"])
except TaxonomyError:
    cycle_blocked = True
check("circular parent blocked", cycle_blocked)

# Duplicate slug gets suffixed cleanly
news2 = create_term("category", "News")
check("slug collision suffixed", news2["slug"] == "news-2")
delete_term("category", news2["term_id"])

# Custom taxonomy registration
register_taxonomy("topic", label="Topics", singular="Topic", hierarchical=False, object_types=["post"])
t_py = create_term("topic", "Python")
check("custom taxonomy registered & term created", t_py["slug"] == "python")

# ── 2. Relationships, Counts & Delete Reassignment ────────────────────────────
section("2. Relationships, counts, reassignment & converter")
p1 = create_post("AI News", "Deep dive", admin.id, status="published")
p2 = create_post("Draft AI", "Draft body", admin.id, status="draft")
set_object_terms(p1.id, "category", [tech["term_id"], ai["term_id"]])
set_object_terms(p2.id, "category", [ai["term_id"]])
set_object_terms(p1.id, "post_tag", ["python", "Machine Learning"], create_missing=True)
set_object_terms(p1.id, "topic", [t_py["term_id"]])

check("only published posts counted in term.count",
      get_term("category", term_id=ai["term_id"])["count"] == 1)
check("tags auto-created on assignment",
      len(get_object_terms(p1.id, "post_tag")) == 2)

# Unpublishing decrements count automatically
update_post(p1.id, admin.id, status="draft")
check("unpublish updates term count to 0",
      get_term("category", term_id=ai["term_id"])["count"] == 0)
update_post(p1.id, admin.id, status="published")
check("republish restores term count to 1",
      get_term("category", term_id=ai["term_id"])["count"] == 1)

# Deleting category reparents children & reassigns posts to default category
orphan_cat = create_term("category", "Temp")
child_of_orphan = create_term("category", "Temp Child", parent=orphan_cat["term_id"])
p3 = create_post("Orphan Post", "Body", admin.id, status="published")
set_object_terms(p3.id, "category", [orphan_cat["term_id"]])
delete_term("category", orphan_cat["term_id"])
check("child reparented to 0 on parent delete",
      get_term("category", term_id=child_of_orphan["term_id"])["parent"] == 0)
check("post reassigned to default category",
      any(t["term_id"] == default_cat["term_id"] for t in get_object_terms(p3.id, "category")))
delete_term("category", child_of_orphan["term_id"])

# Converter category <-> post_tag
conv_cat = create_term("category", "Convertible")
set_object_terms(p3.id, "category", [conv_cat["term_id"]])
converted = convert_term_taxonomy(conv_cat["term_id"], "category", "post_tag")
check("converted category to tag keeping post link",
      converted["taxonomy"] == "post_tag"
      and any(t["term_id"] == converted["term_id"] for t in get_object_terms(p3.id, "post_tag")))
conv_back = convert_term_taxonomy(converted["term_id"], "post_tag", "category")
check("converted tag back to category", conv_back["taxonomy"] == "category")

# Term meta
add_term_meta(news["term_id"], "color", "#112233")
check("term meta stored/retrieved", get_term_meta(news["term_id"], "color") == "#112233")

# ── 3. Admin Screens & Multi-Checkbox Post Editor ─────────────────────────────
section("3. Admin screens, RBAC & multi-checkbox post editor")
check("author blocked from edit-tags.py (403)", req("GET", "/py-admin/edit-tags.py?taxonomy=category", cookie=au_tok).status == 403)
r_list = req("GET", "/py-admin/edit-tags.py?taxonomy=category", cookie=e_tok)
check("editor opens Categories admin (200)", r_list.status == 200 and "Categories" in r_list.body and "News" in r_list.body)
r_add = req("POST", "/py-admin/edit-tags.py", form_pairs=[
    ("taxonomy", "category"), ("action", "add"), ("name", "Guides"),
    ("description", "How-tos"), ("_csrf", e_csrf),
], cookie=e_tok)
guides = get_term("category", slug="guides")
check("admin form creates category (302)", r_add.status == 302 and guides is not None)

# Edit term + add meta
r_edit = req("GET", f"/py-admin/term.py?taxonomy=category&tag_ID={guides['term_id']}", cookie=e_tok)
check("term edit page loads (200)", r_edit.status == 200 and "Taxonomy Converter" in r_edit.body)
req("POST", f"/py-admin/term.py?taxonomy=category&tag_ID={guides['term_id']}", form_pairs=[
    ("action", "add_meta"), ("meta_key", "badge"), ("meta_value", "new"), ("_csrf", e_csrf),
], cookie=e_tok)
check("term meta added via admin UI", get_term_meta(guides["term_id"], "badge") == "new")

# Multi-checkbox post create via Request.form_list
r_new = req("POST", "/posts/new", form_pairs=[
    ("title", "Multi Cat Post"), ("body", "Full content"), ("action", "publish"),
    ("tax_present", "1"),
    ("categories", str(news["term_id"])),
    ("categories", str(guides["term_id"])),
    ("tags", "Flaskless, Pure Python"),
    ("_csrf", e_csrf),
], cookie=e_tok)
check("POST /posts/new with multi categories (302)", r_new.status == 302)
mc_slug = r_new.headers["Location"].split("/posts/")[1].split("/edit")[0]
from cms.content.service import get_post_by_slug
mc_post = get_post_by_slug(mc_slug)
mc_cat_ids = {t["term_id"] for t in get_object_terms(mc_post.id, "category")}
mc_tag_names = {t["name"] for t in get_object_terms(mc_post.id, "post_tag")}
check("both checkbox categories saved", {news["term_id"], guides["term_id"]} == mc_cat_ids, str(mc_cat_ids))
check("comma-separated tags saved", {"Flaskless", "Pure Python"} == mc_tag_names, str(mc_tag_names))

# Category filter in /py-admin/edit.py
r_filtered = req("GET", "/py-admin/edit.py?category=guides", cookie=e_tok)
check("admin posts filtered by ?category=guides", "Multi Cat Post" in r_filtered.body and "Orphan Post" not in r_filtered.body)

# Bulk delete tags
t_tmp1 = create_term("post_tag", "TmpTag1")
t_tmp2 = create_term("post_tag", "TmpTag2")
req("POST", "/py-admin/edit-tags.py", form_pairs=[
    ("taxonomy", "post_tag"), ("action", "bulk_delete"),
    ("term_ids", f"{t_tmp1['term_id']},{t_tmp2['term_id']}"), ("_csrf", e_csrf),
], cookie=e_tok)
check("bulk delete removes selected tags",
      get_term("post_tag", term_id=t_tmp1["term_id"]) is None
      and get_term("post_tag", term_id=t_tmp2["term_id"]) is None)

# ── 4. Public Archive Routes & Single Post Links ──────────────────────────────
section("4. Public archives & single-post term links")
r_cat = req("GET", "/category/ai")
check("/category/ai shows published & hides draft",
      r_cat.status == 200 and "AI News" in r_cat.body and "Draft AI" not in r_cat.body)
r_tag = req("GET", "/tag/machine-learning")
check("/tag/machine-learning works (200)", r_tag.status == 200 and "AI News" in r_tag.body)
r_custom = req("GET", "/taxonomy/topic/python")
check("/taxonomy/topic/python works (200)", r_custom.status == 200 and "AI News" in r_custom.body)
check("missing category archive returns 404", req("GET", "/category/does-not-exist").status == 404)
r_single = req("GET", f"/posts/{p1.slug}")
check("single post displays category & tag links",
      "/category/ai" in r_single.body and "/tag/machine-learning" in r_single.body)

# ── 5. REST API ───────────────────────────────────────────────────────────────
section("5. Taxonomy REST API & post filtering")
r_taxes = req("GET", "/api/taxonomies")
check("GET /api/taxonomies lists built-in + custom",
      r_taxes.status == 200 and "category" in r_taxes.body and "topic" in r_taxes.body)
check("anon POST /api/categories -> 401",
      req("POST", "/api/categories", headers={"Content-Type": "application/json"}, raw_body=b'{"name":"X"}').status == 401)
check("author POST /api/categories -> 403",
      req("POST", "/api/categories", headers={"X-Session-Token": au_tok, "Content-Type": "application/json"}, raw_body=b'{"name":"X"}').status == 403)
r_ac = req("POST", "/api/categories",
           headers={"X-Session-Token": a_tok, "Content-Type": "application/json"},
           raw_body=json.dumps({"name": "API Cat", "description": "Via API"}).encode())
check("admin POST /api/categories -> 201", r_ac.status == 201)
api_cat_id = json.loads(r_ac.body)["data"]["id"]
r_au = req("PUT", f"/api/categories/{api_cat_id}",
           headers={"X-Session-Token": a_tok, "Content-Type": "application/json"},
           raw_body=json.dumps({"name": "API Cat Updated"}).encode())
check("PUT /api/categories/<id> -> 200", r_au.status == 200 and "API Cat Updated" in r_au.body)
r_ap = req("POST", "/api/posts",
           headers={"X-Session-Token": a_tok, "Content-Type": "application/json"},
           raw_body=json.dumps({
               "title": "API Term Post", "body": "Body", "status": "published",
               "categories": [api_cat_id], "tags": ["apitest"],
           }).encode())
ap_data = json.loads(r_ap.body)["data"]
check("POST /api/posts attaches categories & tags",
      r_ap.status == 201 and len(ap_data["categories"]) == 1 and ap_data["tags"][0]["slug"] == "apitest")
r_filter = req("GET", "/api/posts?category=api-cat")
check("GET /api/posts?category= filters correctly",
      r_filter.status == 200 and "API Term Post" in r_filter.body and "Multi Cat Post" not in r_filter.body)
check("DELETE /api/categories/<id> -> 200",
      req("DELETE", f"/api/categories/{api_cat_id}", headers={"X-Session-Token": a_tok}).status == 200)

# Post delete cleans up term relationships & recounts
delete_post(p1.id)
check("delete_post recalculates term count",
      get_term("category", term_id=ai["term_id"])["count"] == 0)

# ── Summary ───────────────────────────────────────────────────────────────────
print()
if _failures:
    print(f"\033[91m  {len(_failures)} smoke check(s) FAILED:\033[0m")
    for name in _failures:
        print(f"    • {name}")
    sys.exit(1)
print("\033[92m  All Phase 1.2 smoke checks passed.\033[0m\n")
