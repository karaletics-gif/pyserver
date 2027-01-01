"""
tests/smoke_phase8_block_canvas.py – Smoke tests for Phase 8.3:
  - Visual Block Editor canvas (#py-block-mode-toggle, #py-block-canvas,
    10 block inserter types, pattern inserter) wired into all 3 editors
  - Respects user rich_editing=0 preference (hidden when disabled)
  - /api/block-patterns/patterns supplies starter patterns to the inserter
  - Block markup round-trip (parse_blocks -> serialize_blocks -> do_blocks)
    and live rendering on GET /posts/<slug>

Run: python tests/smoke_phase8_block_canvas.py
"""

from __future__ import annotations

import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DB_PATH"] = ":memory:"

import app as _app
from blocks.registry import do_blocks, parse_blocks, serialize_blocks
from cms.content.service import create_page, create_post
from cms.users.model import User
from core.request import Request
from database.orm import QuerySet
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


admin = QuerySet(User).filter(role="admin").first()
assert admin is not None
a_tok = sessions.create(user_id=admin.id, email=admin.email, role=admin.role, name=admin.name)
auth_hdr = {"Cookie": f"pysess={a_tok}"}

block_body = (
    '<!-- wp:heading {"level":2} -->\n<h2>Canvas Heading</h2>\n<!-- /wp:heading -->\n\n'
    '<!-- wp:paragraph -->\n<p>Composed visually.</p>\n<!-- /wp:paragraph -->\n\n'
    '<!-- wp:spacer {"height":"24px"} /-->\n\n'
    '<!-- wp:separator /-->\n\n'
    '<!-- wp:image {"url":"/py-content/uploads/pic.png","alt":"Pic"} -->\n'
    '<figure class="wp-block-image"><img src="/py-content/uploads/pic.png" alt="Pic"></figure>\n'
    '<!-- /wp:image -->\n\n'
    '<!-- wp:latest-posts {"postsToShow":3} /-->'
)

post = create_post("Block Canvas Probe", block_body, admin.id, status="published")
page = create_page("Block Canvas Page", block_body, admin.id, status="draft")


# ── 1. Canvas Wired Into All 3 Editors ────────────────────────────────────────
section("1. Visual Block Editor canvas in all 3 editors")
required_kinds = (
    "core/paragraph", "core/heading", "core/quote", "core/list", "core/code",
    "core/image", "core/separator", "core/spacer", "core/latest-posts", "core/block",
)
for label, path in (
    ("new post", "/posts/new"),
    ("edit post (default)", f"/posts/{post.slug}/edit"),
    ("admin page editor", f"/py-admin/post.py?post={page.id}"),
):
    r = _app.logged.dispatch(Request("GET", path, auth_hdr))
    ok = (
        r.status == 200
        and 'id="py-block-mode-toggle"' in r.body
        and 'id="py-block-canvas"' in r.body
        and 'id="py-pattern-insert"' in r.body
        and all(f'value="{k}"' in r.body for k in required_kinds)
    )
    check(f"{label} renders Visual Block Editor canvas & all 10 block types", ok, f"status={r.status}")

try:
    _app.loader.switch("minimal")
    r_min = _app.logged.dispatch(Request("GET", f"/posts/{post.slug}/edit", auth_hdr))
    check("minimal theme editor renders Visual Block Editor canvas",
          r_min.status == 200 and 'id="py-block-mode-toggle"' in r_min.body)
finally:
    _app.loader.switch("default")


# ── 2. Respects rich_editing=0 Preference ─────────────────────────────────────
section("2. rich_editing=0 hides Visual Block Editor canvas")
admin.rich_editing = 0
admin.save()
try:
    r_off = _app.logged.dispatch(Request("GET", f"/posts/{post.slug}/edit", auth_hdr))
    check("canvas hidden when rich_editing=0",
          r_off.status == 200 and 'id="py-block-canvas-wrap"' not in r_off.body)
finally:
    admin.rich_editing = 1
    admin.save()


# ── 3. Pattern Inserter API & Round-Trip Rendering ────────────────────────────
section("3. Pattern API & block grammar round-trip rendering")
r_pats = _app.logged.dispatch(Request("GET", "/api/block-patterns/patterns", {}))
pats = json.loads(r_pats.body).get("data", []) if r_pats.status == 200 else []
pat_names = {p.get("name") for p in pats}
check("/api/block-patterns/patterns supplies starter patterns",
      {"pyserver/hero-banner", "pyserver/two-columns", "pyserver/cta-box"}.issubset(pat_names),
      str(sorted(pat_names)))

parsed = parse_blocks(block_body)
re_ser = serialize_blocks(parsed)
reparsed = parse_blocks(re_ser)
non_empty = [b["blockName"] for b in reparsed if b["blockName"]]
check("parse_blocks -> serialize_blocks round-trips all 6 blocks",
      non_empty == ["core/heading", "core/paragraph", "core/spacer", "core/separator", "core/image", "core/latest-posts"],
      str(non_empty))

rendered = do_blocks(block_body)
check("do_blocks renders visual-canvas blocks cleanly",
      "<h2>Canvas Heading</h2>" in rendered
      and "<p>Composed visually.</p>" in rendered
      and 'height:24px' in rendered
      and "wp-block-separator" in rendered
      and "wp-block-latest-posts" in rendered)

r_pub = _app.logged.dispatch(Request("GET", f"/posts/{post.slug}", {}))
check("GET /posts/<slug> renders visual-canvas blocks publicly",
      r_pub.status == 200 and "Canvas Heading" in r_pub.body and "wp-block-spacer" in r_pub.body)


# ── Summary ───────────────────────────────────────────────────────────────────
print()
if _failures:
    print(f"\033[91m  {len(_failures)} smoke check(s) FAILED:\033[0m")
    for name in _failures:
        print(f"    • {name}")
    sys.exit(1)
print("\033[92m  All Phase 8.3 smoke checks passed.\033[0m\n")
