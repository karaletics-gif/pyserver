"""
tests/smoke_phase3_cache_search.py – End-to-end smoke tests for Phase 3.4:
Object Cache (LRU/TTL + drop-in hook), Transients API (+ cron GC),
HTTP ETag / 304 / Gzip middleware, and FTS5/LIKE upgraded search.

Run: python tests/smoke_phase3_cache_search.py
"""

from __future__ import annotations

import gzip
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DB_PATH"] = ":memory:"

import app as _app
from blocks.cache import (
    MemoryCacheBackend,
    delete_transient,
    get_cache_backend,
    get_transient,
    load_object_cache_dropin,
    purge_expired_transients,
    reset_cache_backend,
    set_cache_backend,
    set_transient,
    wp_cache_add,
    wp_cache_delete,
    wp_cache_flush,
    wp_cache_get,
    wp_cache_replace,
    wp_cache_set,
    wp_cache_stats,
)
from blocks.cron import ensure_default_events, next_scheduled, run_due_events
from cms.content.service import create_page, create_post, update_post
from cms.search import fts_available, rebuild_search_index, search_content
from cms.settings.model import Setting
from cms.users.model import User
from core.request import Request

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
    return _app.logged.dispatch(Request(method, path, dict(headers or {}), b""))


admin = User.objects.get(email="alice@example.com")

# ── 1. Object Cache (LRU/TTL & drop-in hook) ──────────────────────────────────
section("1. Object Cache API & drop-in hook")
reset_cache_backend()
set_cache_backend(MemoryCacheBackend(max_entries=32))
check("cache set/get/add/replace/delete",
      wp_cache_set("k1", {"a": 1}, group="g1")
      and wp_cache_get("k1", group="g1") == {"a": 1}
      and not wp_cache_add("k1", "dup", group="g1")
      and wp_cache_replace("k1", "new", group="g1")
      and wp_cache_get("k1", group="g1") == "new"
      and not wp_cache_replace("missing", "x", group="g1")
      and wp_cache_delete("k1", group="g1")
      and wp_cache_get("k1", group="g1") is None)

wp_cache_set("a", 1, group="g_flush")
wp_cache_set("b", 2, group="g_keep")
wp_cache_flush("g_flush")
check("group flush isolates target group",
      wp_cache_get("a", group="g_flush") is None and wp_cache_get("b", group="g_keep") == 2)

for i in range(40):
    wp_cache_set(f"lru_{i}", i, group="lru")
check("LRU eviction caps entries at max_entries=32",
      wp_cache_stats()["entries"] <= 32 and wp_cache_get("lru_0", group="lru") is None)

wp_cache_set("short", "val", group="ttl", ttl=1)
time.sleep(1.05)
check("TTL entry expires automatically", wp_cache_get("short", group="ttl") is None)

with tempfile.TemporaryDirectory() as td:
    dropin = Path(td) / "object-cache.py"
    dropin.write_text(
        "class FakeRedis:\n"
        "    name = 'fake-redis'\n"
        "    def __init__(self): self.d = {}\n"
        "    def get(self, k, group='default', default=None): return self.d.get((group, k), default)\n"
        "    def set(self, k, v, group='default', ttl=0): self.d[(group, k)] = v; return True\n"
        "    def delete(self, k, group='default'): return self.d.pop((group, k), None) is not None\n"
        "    def flush(self, group=None): n = len(self.d); self.d.clear(); return n\n"
        "def get_backend(): return FakeRedis()\n",
        encoding="utf-8",
    )
    loaded = load_object_cache_dropin(td)
    wp_cache_set("r1", "ok")
    check("object-cache.py drop-in activates custom backend",
          loaded and getattr(get_cache_backend(), "name", "") == "fake-redis" and wp_cache_get("r1") == "ok")
reset_cache_backend()

# ── 2. Transients API & Cron GC ───────────────────────────────────────────────
section("2. Transients API & cron purge")
t0 = 1_800_000_000
set_transient("perm_data", {"count": 42}, expiration=0, now=t0)
set_transient("temp_data", ["a", "b"], expiration=60, now=t0)
check("transient persists in py_options with autoload='no'",
      Setting.objects.get(key="_transient_perm_data").autoload == "no"
      and get_transient("perm_data", now=t0) == {"count": 42}
      and get_transient("temp_data", now=t0 + 10) == ["a", "b"])

check("expired transient returns default and self-deletes",
      get_transient("temp_data", default="EXPIRED", now=t0 + 61) == "EXPIRED"
      and not Setting.objects.filter(key="_transient_temp_data").exists())

set_transient("gc_me", "stale", expiration=10, now=t0)
purged = purge_expired_transients(now=t0 + 20)
check("purge_expired_transients clears expired rows",
      purged >= 1 and not Setting.objects.filter(key="_transient_gc_me").exists())

delete_transient("perm_data")
check("delete_transient removes value", get_transient("perm_data") is None)

ensure_default_events()
check("cron registers daily cron.purge_transients job", next_scheduled("cron.purge_transients") is not None)

# ── 3. HTTP Caching (ETag / 304) & Gzip Compression ───────────────────────────
section("3. HTTP ETag / 304 & Gzip compression")
r_pub = req("GET", "/posts", headers={"Accept-Encoding": "gzip"})
etag = r_pub.headers.get("ETag", "")
raw_status, _, raw_headers, raw_bytes = r_pub.encode()
decompressed = gzip.decompress(raw_bytes).decode("utf-8") if raw_headers.get("Content-Encoding") == "gzip" else raw_bytes.decode("utf-8")
check("public GET /posts emits weak ETag and gzip-compressed body",
      raw_status == 200
      and etag.startswith('W/"')
      and raw_headers.get("Content-Encoding") == "gzip"
      and "Accept-Encoding" in raw_headers.get("Vary", "")
      and "Hello World" in decompressed)

r_304 = req("GET", "/posts", headers={"If-None-Match": etag})
check("If-None-Match matching ETag returns 304 Not Modified",
      r_304.status == 304 and r_304.encode()[3] == b"")

r_304_strong = req("GET", "/posts", headers={"If-None-Match": etag[2:]})
check("If-None-Match normalizes weak/strong ETag comparison", r_304_strong.status == 304)

# Login issues pycsrf cookie, so it must NOT emit ETag or 304.
r_login = req("GET", "/login")
check("Set-Cookie response skips ETag", "ETag" not in r_login.headers)

# ── 4. Upgraded Search (FTS5 + LIKE fallback + Pages) ─────────────────────────
section("4. FTS5 / LIKE search across posts & pages")
p_fts = create_post("Quantum Widgets Guide", "<p>Exploring superconducting qubits in detail.</p>", admin.id, status="published", slug="quantum-widgets")
p_body = create_post("General Notes", "<p>Mentions quantum widgets deep inside body copy.</p>", admin.id, status="published", slug="general-notes")
p_draft = create_post("Quantum Secret Draft", "<p>Hidden draft qubits.</p>", admin.id, status="draft", slug="quantum-secret-draft")
pg_fts = create_page("Quantum Pricing Page", "<p>Pricing plans for quantum widgets.</p>", admin.id, status="published", slug="quantum-pricing")

has_fts = fts_available()
print(f"    (SQLite FTS5 available: {has_fts})")
res_all = search_content("quantum widgets", content_type="all")
slugs_all = [p.slug for p in res_all["results"]]
check("search finds published posts & pages and excludes drafts",
      "quantum-widgets" in slugs_all
      and "general-notes" in slugs_all
      and "quantum-pricing" in slugs_all
      and "quantum-secret-draft" not in slugs_all,
      f"engine={res_all['engine']} slugs={slugs_all}")

# Title match should rank ahead of body-only match.
check("title match ranks before body-only match",
      slugs_all.index("quantum-widgets") < slugs_all.index("general-notes"))

update_post(p_fts.id, title="Updated Photonic Guide", body="<p>Photonics replaced earlier topic.</p>", changed_by=admin.id)
res_after_upd = search_content("photonic", content_type="post")
check("search index reflects post updates automatically",
      any(p.slug == "quantum-widgets" for p in res_after_upd["results"]))

# Punctuation/operator injection must not crash FTS5.
res_safe = search_content('quantum" OR (NOT:*near)', content_type="all")
check("FTS5 query sanitizer handles punctuation/operators safely",
      isinstance(res_safe["results"], list))

# Explicit LIKE fallback check.
res_like = search_content("photonic", content_type="post", use_fts=False)
check("LIKE fallback works cleanly and returns engine='like'",
      res_like["engine"] == "like" and any(p.slug == "quantum-widgets" for p in res_like["results"]))

# Web & API routes.
r_web = req("GET", "/search?q=quantum")
check("web /search links pages to /pages/<slug>",
      r_web.status == 200 and '/pages/quantum-pricing' in r_web.body and "Quantum Secret Draft" not in r_web.body)

r_api = req("GET", "/api/search?q=quantum&type=page")
api_d = json.loads(r_api.body)
check("GET /api/search filters by type=page and returns engine/total",
      r_api.status == 200 and api_d["total"] == 1 and api_d["data"][0]["slug"] == "quantum-pricing" and "engine" in api_d)

r_sh = req("GET", "/wp-json/wp-site-health/v1/tests", headers={"X-Session-Token": __import__("modules.auth.sessions", fromlist=["sessions"]).sessions.create(user_id=admin.id, email=admin.email, role=admin.role, name=admin.name)})
sh_dbg = json.loads(r_sh.body)["debug_info"]
check("Site Health debug_info reports cache_backend & fts5_available",
      sh_dbg["cache_backend"] == "memory" and "fts5_available" in sh_dbg)

# ── Summary ───────────────────────────────────────────────────────────────────
print()
if _failures:
    print(f"\033[91m  {len(_failures)} smoke check(s) FAILED:\033[0m")
    for name in _failures:
        print(f"    • {name}")
    sys.exit(1)
print("\033[92m  All Phase 3.4 smoke checks passed.\033[0m\n")
