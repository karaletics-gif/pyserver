"""
tests/smoke_phase4_blocks.py – End-to-end smoke tests for Phase 4.1:
Block Grammar Parser/Serializer, Pure-Python Block Registry, Core Block Library,
Synced Patterns (core/block), render_content() integration, and /wp/v2/* block APIs.

Run: python tests/smoke_phase4_blocks.py
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DB_PATH"] = ":memory:"

import app as _app
from blocks.registry import (
    block_registry,
    do_blocks,
    has_blocks,
    list_all_patterns,
    load_theme_patterns,
    parse_blocks,
    register_block_style,
    register_block_type,
    serialize_blocks,
    unregister_block_type,
)
from cms.content.service import create_post
from cms.users.model import User
from cookie.formatting import render_content
from core.request import Request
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


def req(method: str, path: str, payload=None, token: str = ""):
    hdrs = {}
    body = b""
    if payload is not None:
        body = json.dumps(payload).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    if token:
        hdrs["X-Session-Token"] = token
    return _app.logged.dispatch(Request(method, path, hdrs, body))


admin = User.objects.get(email="alice@example.com")
sub = User.objects.get(email="alice@example.com")
a_tok = sessions.create(user_id=admin.id, email=admin.email, role=admin.role, name=admin.name)

# ── 1. Block Grammar Parser & Serializer ──────────────────────────────────────
section("1. Block grammar parser & round-trip serializer")
markup = (
    '<!-- wp:group {"className":"hero"} -->'
    '<div class="wp-block-group hero">'
    '<!-- wp:heading --><h2>Hello Blocks</h2><!-- /wp:heading -->'
    '<!-- wp:spacer {"height":"48px"} /-->'
    '<!-- wp:paragraph --><p>Welcome!</p><!-- /wp:paragraph -->'
    '</div><!-- /wp:group -->'
)
parsed = parse_blocks(markup)
check("has_blocks detects block markup", has_blocks(markup) and not has_blocks("<p>Classic HTML</p>"))
check("parse_blocks builds nested innerBlocks tree",
      len(parsed) == 1
      and parsed[0]["blockName"] == "core/group"
      and parsed[0]["attrs"] == {"className": "hero"}
      and [b["blockName"] for b in parsed[0]["innerBlocks"]] == ["core/heading", "core/spacer", "core/paragraph"])

roundtrip = serialize_blocks(parsed)
reparsed = parse_blocks(roundtrip)
check("serialize_blocks round-trips cleanly",
      len(reparsed) == 1 and len(reparsed[0]["innerBlocks"]) == 3
      and reparsed[0]["innerBlocks"][1]["attrs"]["height"] == "48px")

# ── 2. Pure-Python Block Registry & Dynamic Blocks ────────────────────────────
section("2. Pure-Python block registry & dynamic rendering")
register_block_type(
    "acme/callout",
    title="Callout",
    category="widgets",
    render_callback=lambda attrs, inner, blk: f'<aside class="callout-{attrs.get("tone", "info")}">{inner}</aside>',
)
register_block_style("acme/callout", "bordered", "Bordered")
out_dyn = do_blocks('<!-- wp:acme/callout {"tone":"warn"} --><p>Heads up!</p><!-- /wp:acme/callout -->')
check("custom Python dynamic block renders cleanly", out_dyn == '<aside class="callout-warn"><p>Heads up!</p></aside>', out_dyn)
unregister_block_type("acme/callout")

create_post("Block Latest Post", "<p>Body</p>", admin.id, status="published", slug="block-latest-post")
rendered_core = render_content(
    '<!-- wp:spacer {"height":"24px"} /-->'
    '<!-- wp:separator /-->'
    '<!-- wp:search {"placeholder":"Find..."} /-->'
    '<!-- wp:latest-posts {"postsToShow":3} /-->'
    '<!-- wp:paragraph --><p>Safe</p><script>alert(1)</script><!-- /wp:paragraph -->',
    allow_unfiltered=False,
)
check("core dynamic blocks render HTML & KSES strips <script> from untrusted blocks",
      "height:24px" in rendered_core
      and "wp-block-separator" in rendered_core
      and 'action="/search"' in rendered_core
      and "Block Latest Post" in rendered_core
      and "<script>" not in rendered_core)

# ── 3. Patterns & Synced Blocks (core/block) ──────────────────────────────────
section("3. Patterns, theme loader & synced blocks (core/block)")
with tempfile.TemporaryDirectory() as td:
    pdir = Path(td) / "patterns"
    pdir.mkdir()
    (pdir / "intro.json").write_text(
        json.dumps({"name": "demo/intro", "title": "Demo Intro", "content": "<!-- wp:paragraph --><p>Hi!</p><!-- /wp:paragraph -->"}),
        encoding="utf-8",
    )
    cnt = load_theme_patterns(td)
    check("load_theme_patterns loads patterns/*.json",
          cnt == 1 and any(p["name"] == "demo/intro" for p in list_all_patterns()))

r_blk_create = req("POST", "/api/blocks", {
    "title": "Shared CTA",
    "content": '<!-- wp:paragraph --><p>Synced CTA Copy</p><!-- /wp:paragraph -->',
    "status": "published",
}, token=a_tok)
blk_id = json.loads(r_blk_create.body)["data"]["id"]
check("POST /api/blocks creates synced pattern", r_blk_create.status == 201 and blk_id > 0)

synced_html = do_blocks(f'<!-- wp:block {{"ref":{blk_id}}} /-->')
check("core/block renders synced pattern live from DB", "Synced CTA Copy" in synced_html)

# Cycle guard: pattern referencing itself must not recurse infinitely.
req("PATCH", f"/api/blocks/{blk_id}", {"content": f'<!-- wp:block {{"ref":{blk_id}}} /-->'}, token=a_tok)
check("core/block guards against recursive self-references", do_blocks(f'<!-- wp:block {{"ref":{blk_id}}} /-->') == "")

# ── 4. /wp-json/wp/v2/* Block & Pattern Endpoints ─────────────────────────────
section("4. /wp-json/wp/v2/ block & pattern endpoints")
r_types = req("GET", "/wp-json/wp/v2/block-types")
types_d = json.loads(r_types.body)["data"]
check("GET /wp-json/wp/v2/block-types lists 20+ core blocks",
      r_types.status == 200 and len(types_d) >= 20 and any(b["name"] == "core/latest-posts" for b in types_d))

r_single = req("GET", "/wp-json/wp/v2/block-types/core/spacer")
check("GET /wp-json/wp/v2/block-types/core/spacer returns schema",
      r_single.status == 200 and json.loads(r_single.body)["data"]["is_dynamic"] is True)

r_pats = req("GET", "/wp-json/wp/v2/block-patterns/patterns")
r_cats = req("GET", "/wp-json/wp/v2/block-patterns/categories")
check("pattern & category REST endpoints return starter + DB patterns",
      r_pats.status == 200 and any(p["name"] == "pyserver/hero-banner" for p in json.loads(r_pats.body)["data"])
      and r_cats.status == 200 and len(json.loads(r_cats.body)["data"]) >= 4)

r_del = req("DELETE", f"/wp-json/wp/v2/blocks/{blk_id}", token=a_tok)
check("DELETE /wp-json/wp/v2/blocks/<id> deletes synced pattern", r_del.status == 200)

# ── Summary ───────────────────────────────────────────────────────────────────
print()
if _failures:
    print(f"\033[91m  {len(_failures)} smoke check(s) FAILED:\033[0m")
    for name in _failures:
        print(f"    • {name}")
    sys.exit(1)
print("\033[92m  All Phase 4.1 smoke checks passed.\033[0m\n")
