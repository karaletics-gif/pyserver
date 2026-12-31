"""
tests/smoke_phase3_plugins.py – End-to-end smoke tests for Phase 3.1:
Plugin AST discovery, lifecycle hooks (+ uninstall.py), REQUIRES_PLUGINS
dependency guards, Recovery Mode crash isolation + alert email, mu-plugins,
drop-ins, safe ZIP installer, admin UI, Plugin File Editor, DISALLOW_FILE_MODS,
and /api/plugins REST API.

Run: python tests/smoke_phase3_plugins.py
"""

from __future__ import annotations

import io
import json
import os
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path
from urllib.parse import urlencode

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DB_PATH"] = ":memory:"
os.environ["MAIL_BACKEND"] = "memory"

import app as _app
from blocks.csrf import csrf_token_for
from blocks.mail import clear_outbox, get_outbox
from blocks.plugin_loader import PluginError
from cms.settings.model import Setting
from cms.users.model import User
from core import config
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


def req(method: str, path: str, form_pairs=None, headers=None, cookie: str = ""):
    h = dict(headers or {})
    body = b""
    if form_pairs is not None:
        body = urlencode(form_pairs, doseq=True).encode()
        h.setdefault("Content-Type", "application/x-www-form-urlencoded")
    if cookie:
        h["Cookie"] = f"pysess={cookie}"
    return _app.logged.dispatch(Request(method, path, h, body))


def make_zip(files: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, content in files.items():
            zf.writestr(name, content)
    return buf.getvalue()


tmp_root = Path(tempfile.mkdtemp(prefix="pyserver_plugins_test_"))
orig_dirs = (_app.plugin_loader.plugins_dir, _app.plugin_loader.mu_dir, _app.plugin_loader.dropins_dir)
_app.plugin_loader.plugins_dir = tmp_root / "plugins"
_app.plugin_loader.mu_dir = tmp_root / "mu-plugins"
_app.plugin_loader.dropins_dir = tmp_root / "dropins"
_app.plugin_loader.plugins_dir.mkdir(parents=True)
_app.plugin_loader.mu_dir.mkdir(parents=True)
_app.plugin_loader.dropins_dir.mkdir(parents=True)

try:
    admin = User.objects.get(email="alice@example.com")
    editor = User.objects.get(email="bob@example.com")
    a_tok = sessions.create(user_id=admin.id, email=admin.email, role=admin.role, name=admin.name)
    e_tok = sessions.create(user_id=editor.id, email=editor.email, role=editor.role, name=editor.name)
    a_csrf = csrf_token_for(Request("GET", "/", {"Cookie": f"pysess={a_tok}"}))

    # ── 1. AST Discovery, Lifecycle Hooks & Dependencies ──────────────────────
    section("1. Discovery, lifecycle hooks & REQUIRES_PLUGINS")
    marker = tmp_root / "events.txt"
    base_dir = _app.plugin_loader.plugins_dir / "base-ext"
    base_dir.mkdir()
    (base_dir / "plugin.py").write_text(
        f'PLUGIN_NAME = "Base Ext"\n'
        f'PLUGIN_VERSION = "2.0.0"\n'
        f'PLUGIN_AUTHOR = "Ada"\n'
        f'PLUGIN_DESCRIPTION = "Core helper"\n'
        f'def _log(m):\n    open(r"{marker}", "a").write(m + "\\n")\n'
        f'register_activation_hook(lambda: _log("activate"))\n'
        f'register_deactivation_hook(lambda: _log("deactivate"))\n'
        f'register_uninstall_hook(lambda: _log("uninstall_hook"))\n'
        f'hooks.add_filter("theme.footer", lambda h: h + "<!--base-ext-->")\n',
        encoding="utf-8",
    )
    (base_dir / "uninstall.py").write_text(f'open(r"{marker}", "a").write("uninstall_py\\n")\n', encoding="utf-8")

    child_dir = _app.plugin_loader.plugins_dir / "child-ext"
    child_dir.mkdir()
    (child_dir / "plugin.py").write_text(
        'PLUGIN_NAME = "Child Ext"\nREQUIRES_PLUGINS = ["base-ext"]\n',
        encoding="utf-8",
    )

    disc = _app.plugin_loader.discover_plugins()
    check("AST discovers inactive plugins without running code",
          len(disc) == 2 and not marker.exists() and disc[0]["version"] == "2.0.0")

    dep_blocked = False
    try:
        _app.plugin_loader.activate("child-ext")
    except PluginError:
        dep_blocked = True
    check("child plugin blocked when required plugin inactive", dep_blocked)

    _app.plugin_loader.activate("base-ext")
    _app.plugin_loader.activate("child-ext")
    check("activation hook executed & filter live",
          "activate" in marker.read_text() and "<!--base-ext-->" in req("GET", "/").body)

    deact_blocked = False
    try:
        _app.plugin_loader.deactivate("base-ext")
    except PluginError:
        deact_blocked = True
    check("cannot deactivate plugin required by active dependent", deact_blocked)

    _app.plugin_loader.deactivate("child-ext")
    _app.plugin_loader.deactivate("base-ext")
    check("deactivation hook fired", "deactivate" in marker.read_text())

    del_active_blocked = False
    _app.plugin_loader.activate("base-ext")
    try:
        _app.plugin_loader.delete_plugin("base-ext")
    except PluginError:
        del_active_blocked = True
    check("cannot delete active plugin", del_active_blocked)
    _app.plugin_loader.deactivate("base-ext")
    _app.plugin_loader.delete_plugin("base-ext")
    ev_text = marker.read_text()
    check("delete runs uninstall hook & uninstall.py",
          "uninstall_hook" in ev_text and "uninstall_py" in ev_text and not base_dir.exists())

    # ── 2. Recovery Mode, MU-Plugins & Drop-Ins ───────────────────────────────
    section("2. Recovery Mode, mu-plugins & drop-ins")
    Setting.set_value("admin_email", "ops@example.com")
    clear_outbox()
    crash_dir = _app.plugin_loader.plugins_dir / "crashy"
    crash_dir.mkdir()
    (crash_dir / "plugin.py").write_text('PLUGIN_NAME = "Crashy"\nraise RuntimeError("boom on boot")\n', encoding="utf-8")
    _app.plugin_loader._set_active_slugs(["crashy"])
    _app.plugin_loader.load_active_plugins()
    check("crashing plugin paused in Recovery Mode & admin emailed",
          "crashy" in _app.plugin_loader.get_paused()
          and len(get_outbox()) == 1 and "Recovery Mode" in get_outbox()[0]["subject"])

    (_app.plugin_loader.mu_dir / "always-on.py").write_text(
        'PLUGIN_NAME = "Always On"\nhooks.add_filter("theme.footer", lambda h: h + "<!--mu-->")\n', encoding="utf-8"
    )
    (_app.plugin_loader.dropins_dir / "object-cache.py").write_text("# drop-in stub\n", encoding="utf-8")
    loaded = _app.plugin_loader.load_all()
    check("mu-plugin auto-loaded & drop-in discovered",
          "always-on" in loaded["mu_plugins"]
          and any(d["file"] == "object-cache.py" for d in _app.plugin_loader.discover_dropins()))

    # ── 3. Safe ZIP Installer ─────────────────────────────────────────────────
    section("3. Safe ZIP installer")
    for label, zdata in (
        ("traversal path", make_zip({"../evil/plugin.py": "x = 1"})),
        ("missing plugin.py", make_zip({"empty-plug/readme.txt": "hi"})),
        ("syntax error plugin.py", make_zip({"bad-plug/plugin.py": "def broken(:"})),
    ):
        failed = False
        try:
            _app.plugin_loader.install_zip(zdata)
        except PluginError:
            failed = True
        check(f"install_zip rejects {label}", failed)

    good_slug = _app.plugin_loader.install_zip(make_zip({
        "hello-zip/plugin.py": 'PLUGIN_NAME = "Hello Zip"\nPLUGIN_DESCRIPTION = "From zip"\n',
    }))
    check("install_zip installs valid plugin", good_slug == "hello-zip" and (_app.plugin_loader.plugins_dir / "hello-zip" / "plugin.py").is_file())

    # ── 4. Admin UI, Plugin Editor & DISALLOW_FILE_MODS ───────────────────────
    section("4. Admin UI, Plugin Editor, RBAC & DISALLOW_FILE_MODS")
    check("editor blocked from plugins.py (403)", req("GET", "/py-admin/plugins.py", cookie=e_tok).status == 403)
    r_pl = req("GET", "/py-admin/plugins.py", cookie=a_tok)
    check("admin loads plugins.py showing Hello Zip & Paused tab",
          r_pl.status == 200 and "Hello Zip" in r_pl.body and "Paused" in r_pl.body)
    check("Must-Use & Drop-ins tabs render cleanly",
          "Always On" in req("GET", "/py-admin/plugins.py?plugin_status=mustuse", cookie=a_tok).body
          and "object-cache.py" in req("GET", "/py-admin/plugins.py?plugin_status=dropins", cookie=a_tok).body)

    req("POST", "/py-admin/plugin-editor.py", form_pairs=[
        ("plugin", "hello-zip"), ("file", "plugin.py"), ("content", "def bad(:"), ("_csrf", a_csrf),
    ], cookie=a_tok)
    check("plugin editor rejects syntax error without overwriting",
          "Hello Zip" in (_app.plugin_loader.plugins_dir / "hello-zip" / "plugin.py").read_text())
    req("POST", "/py-admin/plugin-editor.py", form_pairs=[
        ("plugin", "hello-zip"), ("file", "plugin.py"),
        ("content", 'PLUGIN_NAME = "Hello Zip Edited"\n'), ("_csrf", a_csrf),
    ], cookie=a_tok)
    check("plugin editor saves valid edit atomically",
          "Hello Zip Edited" in (_app.plugin_loader.plugins_dir / "hello-zip" / "plugin.py").read_text())

    config.DISALLOW_FILE_MODS = True
    try:
        check("DISALLOW_FILE_MODS blocks install & editor (403)",
              req("GET", "/py-admin/plugin-install.py", cookie=a_tok).status == 403
              and req("GET", "/py-admin/plugin-editor.py", cookie=a_tok).status == 403)
    finally:
        config.DISALLOW_FILE_MODS = False

    # ── 5. REST API /api/plugins ──────────────────────────────────────────────
    section("5. REST API /api/plugins")
    check("editor GET /api/plugins -> 403", req("GET", "/api/plugins", headers={"X-Session-Token": e_tok}).status == 403)
    r_api_pl = req("GET", "/api/plugins", headers={"X-Session-Token": a_tok})
    check("admin GET /api/plugins returns plugins, mu & dropins",
          r_api_pl.status == 200 and "mu_plugins" in json.loads(r_api_pl.body))
    check("POST /api/plugins/hello-zip/activate -> 200",
          req("POST", "/api/plugins/hello-zip/activate", headers={"X-Session-Token": a_tok}).status == 200)
    check("POST /api/plugins/hello-zip/deactivate -> 200",
          req("POST", "/api/plugins/hello-zip/deactivate", headers={"X-Session-Token": a_tok}).status == 200)
finally:
    _app.plugin_loader.plugins_dir, _app.plugin_loader.mu_dir, _app.plugin_loader.dropins_dir = orig_dirs
    shutil.rmtree(tmp_root, ignore_errors=True)

# ── Summary ───────────────────────────────────────────────────────────────────
print()
if _failures:
    print(f"\033[91m  {len(_failures)} smoke check(s) FAILED:\033[0m")
    for name in _failures:
        print(f"    • {name}")
    sys.exit(1)
print("\033[92m  All Phase 3.1 smoke checks passed.\033[0m\n")
