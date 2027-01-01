"""
tests/smoke_phase10_deploy_cache.py – Smoke tests for Phase 10.1:
  - Production deployment kit files exist and parse cleanly
    (Dockerfile, docker-compose.yml, gunicorn.conf.py, deploy/nginx.conf, deploy/pyserver.service)
  - dropins/object-cache.example.py compiles & implements blocks.cache backend protocol
  - load_advanced_cache_dropin() loads get_page_cache_ttl() from dropins/advanced-cache.py
  - PageCacheMiddleware caches anonymous GET HTML (MISS -> HIT), skips authenticated
    and query-string requests, and auto-invalidates on post.saved / customizer.saved

Run: python tests/smoke_phase10_deploy_cache.py
"""

from __future__ import annotations

import ast
import os
import sys
import tempfile
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DB_PATH"] = ":memory:"

import app as _app
from blocks.cache import (
    get_page_cache_ttl,
    invalidate_page_cache,
    load_advanced_cache_dropin,
    set_page_cache_ttl,
)
from cms.content.service import create_post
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


# ── 1. Deployment Kit Files & Syntax ──────────────────────────────────────────
section("1. Deployment kit validation")
dockerfile = (Path(ROOT) / "Dockerfile").read_text(encoding="utf-8")
compose = (Path(ROOT) / "docker-compose.yml").read_text(encoding="utf-8")
gconf_src = (Path(ROOT) / "gunicorn.conf.py").read_text(encoding="utf-8")
nginx = (Path(ROOT) / "deploy" / "nginx.conf").read_text(encoding="utf-8")
svc = (Path(ROOT) / "deploy" / "pyserver.service").read_text(encoding="utf-8")

check("Dockerfile runs gunicorn app:wsgi_app as non-root user with HEALTHCHECK",
      "USER pyserver" in dockerfile and "HEALTHCHECK" in dockerfile and "gunicorn" in dockerfile)
check("docker-compose.yml wires app, mysql, redis & nginx without hardcoded secrets",
      all(k in compose for k in ("app:", "mysql:", "redis:", "nginx:", "SECRET_KEY:?")))

gconf_ns: dict = {}
exec(compile(gconf_src, "gunicorn.conf.py", "exec"), gconf_ns)
check("gunicorn.conf.py executes cleanly with bind/workers/threads",
      "bind" in gconf_ns and gconf_ns.get("worker_class") == "gthread")
check("nginx.conf proxies app:8000 and blocks dotfiles/.env/.db",
      "proxy_pass http://pyserver_app;" in nginx and "env|db|sqlite" in nginx)
check("pyserver.service defines hardened systemd unit",
      "NoNewPrivileges=true" in svc and "app:wsgi_app" in svc)


# ── 2. Redis & advanced-cache Example Drop-Ins ────────────────────────────────
section("2. Redis & advanced-cache drop-ins")
redis_src = (Path(ROOT) / "dropins" / "object-cache.example.py").read_text(encoding="utf-8")
tree = ast.parse(redis_src)
class_methods = set()
for node in tree.body:
    if isinstance(node, ast.ClassDef) and node.name == "RedisCacheBackend":
        class_methods = {m.name for m in node.body if isinstance(m, ast.FunctionDef)}
required_methods = {"get", "set", "add", "replace", "delete", "flush", "stats"}
check("object-cache.example.py RedisCacheBackend implements cache protocol",
      required_methods.issubset(class_methods) and "def get_backend" in redis_src,
      str(sorted(required_methods - class_methods)))

adv_src = (Path(ROOT) / "dropins" / "advanced-cache.example.py").read_text(encoding="utf-8")
ast.parse(adv_src)
check("advanced-cache.example.py parses cleanly", "def get_page_cache_ttl" in adv_src)

prev_ttl = get_page_cache_ttl()
try:
    with tempfile.TemporaryDirectory() as td:
        (Path(td) / "advanced-cache.py").write_text("def get_page_cache_ttl():\n    return 30\n", encoding="utf-8")
        ok_load = load_advanced_cache_dropin(td)
        check("load_advanced_cache_dropin() reads get_page_cache_ttl() -> 30",
              ok_load and get_page_cache_ttl() == 30, f"ttl={get_page_cache_ttl()}")
finally:
    set_page_cache_ttl(prev_ttl)


# ── 3. PageCacheMiddleware Caching & Automatic Invalidation ───────────────────
section("3. PageCacheMiddleware anonymous HIT/MISS & invalidation")
admin = QuerySet(User).filter(role="admin").first()
assert admin is not None
a_tok = sessions.create(user_id=admin.id, email=admin.email, role=admin.role, name=admin.name)

try:
    set_page_cache_ttl(0)
    invalidate_page_cache()
    r_off = _app.logged.dispatch(Request("GET", "/", {}))
    check("page cache inactive when ttl=0", "X-PyServer-Cache" not in r_off.headers)

    set_page_cache_ttl(60)
    invalidate_page_cache()
    r1 = _app.logged.dispatch(Request("GET", "/", {}))
    r2 = _app.logged.dispatch(Request("GET", "/", {}))
    check("anonymous GET / caches MISS then HIT",
          r1.status == 200
          and r1.headers.get("X-PyServer-Cache") == "MISS"
          and r2.headers.get("X-PyServer-Cache") == "HIT"
          and r1.body == r2.body)

    r_auth = _app.logged.dispatch(Request("GET", "/", {"Cookie": f"pysess={a_tok}"}))
    check("authenticated GET / bypasses page cache",
          "X-PyServer-Cache" not in r_auth.headers and 'id="py-front-adminbar"' in r_auth.body)

    r_qs = _app.logged.dispatch(Request("GET", "/?preview_probe=1", {}))
    check("query-string GET bypasses page cache", "X-PyServer-Cache" not in r_qs.headers)

    create_post("Cache Bust Post", "Invalidates page cache", admin.id, status="published")
    r3 = _app.logged.dispatch(Request("GET", "/", {}))
    check("creating/saving a post auto-invalidates page cache (next GET is MISS)",
          r3.headers.get("X-PyServer-Cache") == "MISS" and "Cache Bust Post" in r3.body)
finally:
    set_page_cache_ttl(0)
    invalidate_page_cache()


# ── Summary ───────────────────────────────────────────────────────────────────
print()
if _failures:
    print(f"\033[91m  {len(_failures)} smoke check(s) FAILED:\033[0m")
    for name in _failures:
        print(f"    • {name}")
    sys.exit(1)
print("\033[92m  All Phase 10.1 smoke checks passed.\033[0m\n")
