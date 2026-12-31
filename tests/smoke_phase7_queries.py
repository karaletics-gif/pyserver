"""
tests/smoke_phase7_queries.py – Smoke tests for Phase 7.1:
  - ORM Q expressions (OR, AND, NOT), join(), distinct(), meta_query(), tax_query()
  - SQL-paginated /py-admin/edit.py with 120+ seeded posts, Month/Year (m=YYYYMM),
    Category (tax_query), Author, Status GROUP BY, and OR search
  - Author dropdown & ownership reassignment guard on /py-admin/post.py
  - Configurable MAX_POST_REVISIONS pruning (preserves autosaves)

Run: python tests/smoke_phase7_queries.py
"""

from __future__ import annotations

import os
import re
import sys
from urllib.parse import urlencode

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DB_PATH"] = ":memory:"

import app as _app
from blocks.csrf import csrf_token_for
from cms.content.models import Post
from cms.content.service import create_post, get_latest_autosave, get_revisions, save_autosave, update_post
from cms.taxonomy.service import create_term, set_object_terms
from cms.users.model import User
from core.request import Request
from database.meta import update_meta
from database.orm import Q, QuerySet, get_connection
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


# ── Seed users & taxonomy ─────────────────────────────────────────────────────
admin = QuerySet(User).filter(role="admin").first()
assert admin is not None
author2 = register("Phase7 Author", "p7.author@example.com", "StrongP7Pass-2026!", role="author", username="p7author")
term_alpha = create_term("category", "Alpha News")
term_beta = create_term("category", "Beta Tech")


# ── 1. Q Expressions (OR / AND / NOT), join, distinct ─────────────────────────
section("1. ORM Q expressions, join() & distinct()")
p_a = create_post("Alpha Rocket", "Body mentions mars only", author2.id, status="published")
p_b = create_post("Ordinary Title", "Body mentions jupiter needle", admin.id, status="draft")
p_c = create_post("Trash Item", "Body mentions mars", admin.id, status="trash")
set_object_terms(p_a.id, "category", [term_alpha["term_id"]])
set_object_terms(p_b.id, "category", [term_beta["term_id"]])
update_meta("post", p_a.id, "p7_flag", "featured")
update_meta("post", p_a.id, "p7_tier", "gold")
update_meta("post", p_b.id, "p7_flag", "standard")

q_or = QuerySet(Post).filter(
    (Q(title__like="%Rocket%") | Q(body__like="%jupiter%")) & ~Q(status="trash")
).all()
or_ids = {p.id for p in q_or}
check("Q OR + AND + NOT returns matching non-trash posts",
      or_ids == {p_a.id, p_b.id}, str(or_ids))

q_ex = QuerySet(Post).filter(id__in=[p_a.id, p_b.id, p_c.id]).exclude(Q(status="trash") | Q(status="draft")).all()
check("exclude(Q(...)) negates composite expression",
      [p.id for p in q_ex] == [p_a.id])

q_empty = QuerySet(Post).filter(Q(), id=p_a.id).all()
check("empty Q() is a safe no-op", len(q_empty) == 1 and q_empty[0].id == p_a.id)

joined = QuerySet(Post).join(User._table, "author_id", "id").filter(id__in=[p_a.id, p_b.id]).distinct().order_by("-id").all()
check("join() + distinct() hydrates clean Post models",
      [p.id for p in joined] == sorted([p_a.id, p_b.id], reverse=True)
      and QuerySet(Post).join(User._table, "author_id", "id").filter(id__in=[p_a.id, p_b.id]).distinct().count() == 2)

bad_join_ok = False
try:
    QuerySet(Post).join(User._table, "author_id", "id", join_type="CROSS; DROP TABLE x")
except ValueError:
    bad_join_ok = True
check("join() rejects invalid join_type", bad_join_ok)


# ── 2. meta_query() & tax_query() ─────────────────────────────────────────────
section("2. ORM meta_query() & tax_query()")
mq = QuerySet(Post).meta_query("p7_flag", "featured").meta_query("p7_tier", ["gold", "platinum"], compare="IN").all()
check("chained meta_query() matches expected post without duplicates",
      [p.id for p in mq] == [p_a.id])

mq_exists = QuerySet(Post).meta_query("p7_flag", compare="EXISTS").all()
mq_absent = QuerySet(Post).filter(id__in=[p_a.id, p_b.id, p_c.id]).meta_query("p7_flag", compare="NOT EXISTS").all()
check("meta_query EXISTS / NOT EXISTS work in SQL",
      {p.id for p in mq_exists} == {p_a.id, p_b.id} and [p.id for p in mq_absent] == [p_c.id])

tq_in = QuerySet(Post).tax_query("category", ["alpha-news"], field="slug").all()
tq_not = QuerySet(Post).filter(id__in=[p_a.id, p_b.id]).tax_query("category", ["alpha-news"], operator="NOT IN").all()
tq_empty = QuerySet(Post).tax_query("category", []).all()
check("tax_query IN / NOT IN / empty list behave accurately",
      [p.id for p in tq_in] == [p_a.id] and [p.id for p in tq_not] == [p_b.id] and tq_empty == [])

combined = (
    QuerySet(Post)
    .meta_query("p7_flag", "featured")
    .tax_query("category", [term_alpha["term_id"]], field="term_id")
    .filter(Q(status="published") | Q(status="future"))
    .all()
)
check("combined meta_query + tax_query + Q executes cleanly in SQL",
      [p.id for p in combined] == [p_a.id])


# ── 3. SQL-Paginated edit_list with 120+ Seeded Posts ─────────────────────────
section("3. SQL-paginated /py-admin/edit.py (120+ posts & filters)")
conn = get_connection()
for i in range(120):
    st = "trash" if i % 15 == 0 else ("draft" if i % 4 == 0 else "published")
    aid = author2.id if i % 3 == 0 else admin.id
    ts = "2025-11-15 10:00:00" if i < 20 else "2026-12-20 10:00:00"
    p = QuerySet(Post).create(
        title=f"Bulk Post {i:03d}",
        slug=f"bulk-post-{i:03d}",
        body=f"UniqueNeedle-{i:03d}" if i == 55 else "Filler content",
        content_type="post",
        author_id=aid,
        status=st,
        revision=1,
    )
    conn.execute(f'UPDATE "{Post._table}" SET created_at = ?, updated_at = ? WHERE id = ?', [ts, ts, p.id])
    if i in (2, 5, 8):
        set_object_terms(p.id, "category", [term_alpha["term_id"]])
conn.commit()

a_tok = sessions.create(user_id=admin.id, email=admin.email, role=admin.role, name=admin.name)
r_list = _app.logged.dispatch(Request("GET", "/py-admin/edit.py", {"Cookie": f"pysess={a_tok}"}))
row_cbs = re.findall(r'class="item-cb"', r_list.body)
check("edit_list paginates 120+ posts via SQL LIMIT/OFFSET",
      r_list.status == 200 and len(row_cbs) == 20 and "Page 1 of " in r_list.body,
      f"rows={len(row_cbs)}")

r_month = _app.logged.dispatch(Request("GET", "/py-admin/edit.py?m=202511", {"Cookie": f"pysess={a_tok}"}))
check("edit_list m=202511 filters strictly to November 2025",
      r_month.status == 200 and "November 2025" in r_month.body and "Bulk Post 001" in r_month.body and "Bulk Post 119" not in r_month.body)

r_cat = _app.logged.dispatch(Request("GET", "/py-admin/edit.py?category=alpha-news", {"Cookie": f"pysess={a_tok}"}))
check("edit_list category filter runs via SQL tax_query",
      r_cat.status == 200 and "Alpha Rocket" in r_cat.body and "Bulk Post 002" in r_cat.body and "Bulk Post 119" not in r_cat.body)

r_search = _app.logged.dispatch(Request("GET", "/py-admin/edit.py?s=UniqueNeedle-055", {"Cookie": f"pysess={a_tok}"}))
check("edit_list OR search finds body-only needle via SQL",
      r_search.status == 200 and "Bulk Post 055" in r_search.body and len(re.findall(r'class="item-cb"', r_search.body)) == 1)


# ── 4. Editor Author Dropdown & Ownership Guard ───────────────────────────────
section("4. Editor author dropdown & reassignment guard (posts + pages)")
a_csrf = csrf_token_for(Request("GET", "/", {"Cookie": f"pysess={a_tok}"}))
r_ed = _app.logged.dispatch(Request("GET", f"/posts/{p_b.slug}/edit", {"Cookie": f"pysess={a_tok}"}))
check("admin post editor renders author dropdown",
      r_ed.status == 200 and 'id="author_id"' in r_ed.body and "p7.author@example.com" in r_ed.body)

r_reassign = _app.logged.dispatch(Request(
    "POST", f"/posts/{p_b.slug}/edit",
    {"Content-Type": "application/x-www-form-urlencoded", "Cookie": f"pysess={a_tok}"},
    urlencode([("title", p_b.title), ("body", p_b.body), ("author_id", str(author2.id)), ("_csrf", a_csrf)]).encode(),
))
check("admin can reassign post author via /posts/<slug>/edit",
      r_reassign.status == 302 and QuerySet(Post).get(id=p_b.id).author_id == author2.id)

from cms.content.service import create_page
pg_a = create_page("Phase7 Page", "Page body", admin.id, status="draft")
r_pg_ed = _app.logged.dispatch(Request("GET", f"/py-admin/post.py?post={pg_a.id}", {"Cookie": f"pysess={a_tok}"}))
r_pg_ra = _app.logged.dispatch(Request(
    "POST", f"/py-admin/post.py?post={pg_a.id}",
    {"Content-Type": "application/x-www-form-urlencoded", "Cookie": f"pysess={a_tok}"},
    urlencode([("title", pg_a.title), ("body", pg_a.body), ("author_id", str(author2.id)), ("_csrf", a_csrf)]).encode(),
))
check("admin page editor renders author dropdown & reassigns via /py-admin/post.py",
      r_pg_ed.status == 200
      and 'id="author_id"' in r_pg_ed.body
      and r_pg_ra.status == 302
      and QuerySet(Post).get(id=pg_a.id).author_id == author2.id)

u_tok = sessions.create(user_id=author2.id, email=author2.email, role=author2.role, name=author2.name)
u_csrf = csrf_token_for(Request("GET", "/", {"Cookie": f"pysess={u_tok}"}))
_app.logged.dispatch(Request(
    "POST", f"/posts/{p_a.slug}/edit",
    {"Content-Type": "application/x-www-form-urlencoded", "Cookie": f"pysess={u_tok}"},
    urlencode([("title", p_a.title), ("body", p_a.body), ("author_id", str(admin.id)), ("_csrf", u_csrf)]).encode(),
))
check("non-admin author cannot spoof author_id reassignment",
      QuerySet(Post).get(id=p_a.id).author_id == author2.id)


# ── 5. Configurable MAX_POST_REVISIONS Pruning ────────────────────────────────
section("5. MAX_POST_REVISIONS pruning")
prev_cap = os.environ.get("MAX_POST_REVISIONS")
os.environ["MAX_POST_REVISIONS"] = "3"
try:
    rp = create_post("Capped Post", "v1", admin.id, status="draft")
    save_autosave(rp.id, admin.id, "Capped Post", "autosave body")
    for n in range(2, 7):
        update_post(rp.id, changed_by=admin.id, title=f"Capped Post v{n}", body=f"body {n}")
    revs = get_revisions(rp.id)
    autos = get_latest_autosave(rp.id, admin.id)
    check("MAX_POST_REVISIONS=3 keeps newest 3 revisions & preserves autosave",
          len(revs) == 3
          and [r.revision for r in revs] == [6, 5, 4]
          and autos is not None
          and autos.body == "autosave body",
          f"revs={[r.revision for r in revs]}")
finally:
    if prev_cap is None:
        os.environ.pop("MAX_POST_REVISIONS", None)
    else:
        os.environ["MAX_POST_REVISIONS"] = prev_cap


# ── Summary ───────────────────────────────────────────────────────────────────
print()
if _failures:
    print(f"\033[91m  {len(_failures)} smoke check(s) FAILED:\033[0m")
    for name in _failures:
        print(f"    • {name}")
    sys.exit(1)
print("\033[92m  All Phase 7.1 smoke checks passed.\033[0m\n")
