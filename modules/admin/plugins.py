"""
modules/admin/plugins.py – Admin screens for Installed Plugins, ZIP Installer,
and Plugin File Editor (all capability-gated + respecting DISALLOW_FILE_MODS /
DISALLOW_FILE_EDIT).
"""

from __future__ import annotations

import ast
import os
import secrets
from pathlib import Path

from blocks.plugin_loader import PluginError
from core import config
from core.request import Request
from core.response import Response
from modules.auth.permissions import require_capability

_EDITABLE_EXTS = {".py", ".txt", ".md", ".html", ".css", ".js", ".json"}


def _safe_plugin_file(plugins_dir: Path, slug: str, rel: str) -> Path | None:
    if not slug or not rel or ".." in rel.replace("\\", "/").split("/"):
        return None
    base = (plugins_dir / slug).resolve()
    target = (base / rel).resolve()
    try:
        target.relative_to(base)
    except ValueError:
        return None
    if target.suffix.lower() not in _EDITABLE_EXTS:
        return None
    return target


def register_plugin_routes(router, page, flash_redirect, plugin_loader) -> None:
    @router.any("/py-admin/plugins.py")
    @require_capability("activate_plugins")
    def plugins_page(request: Request) -> Response:
        if request.method == "POST":
            action = request.form.get("action", "")
            slug = request.form.get("slug", "").strip()
            try:
                if action == "activate":
                    plugin_loader.activate(slug)
                    return flash_redirect("/py-admin/plugins.py", f"Plugin '{slug}' activated.", "ok")
                if action == "deactivate":
                    plugin_loader.deactivate(slug)
                    return flash_redirect("/py-admin/plugins.py", f"Plugin '{slug}' deactivated.", "ok")
                if action == "delete":
                    if config.DISALLOW_FILE_MODS:
                        return Response.html("<h1>403 – File modifications disabled</h1>", status=403)
                    plugin_loader.delete_plugin(slug)
                    return flash_redirect("/py-admin/plugins.py", f"Plugin '{slug}' deleted.", "ok")
                if action == "resume":
                    paused = plugin_loader.get_paused()
                    paused.pop(slug, None)
                    plugin_loader._set_paused(paused)
                    plugin_loader.activate(slug)
                    return flash_redirect("/py-admin/plugins.py", f"Plugin '{slug}' resumed.", "ok")
                if action == "bulk":
                    bulk = request.form.get("bulk_action", "")
                    slugs = [x.strip() for x in request.form.get("plugin_slugs", "").split(",") if x.strip()]
                    done = 0
                    for s in slugs:
                        if bulk == "activate":
                            plugin_loader.activate(s); done += 1
                        elif bulk == "deactivate":
                            plugin_loader.deactivate(s); done += 1
                        elif bulk == "delete":
                            if config.DISALLOW_FILE_MODS:
                                return Response.html("<h1>403 – File modifications disabled</h1>", status=403)
                            plugin_loader.delete_plugin(s); done += 1
                    return flash_redirect("/py-admin/plugins.py", f"Updated {done} plugin(s).", "ok" if done else "err")
            except PluginError as exc:
                return flash_redirect("/py-admin/plugins.py", str(exc), "err")
            return Response.redirect("/py-admin/plugins.py")

        status = request.query_string.get("plugin_status", "all").strip().lower()
        search = request.query_string.get("s", "").strip().lower()
        all_plugins = plugin_loader.discover_plugins()
        mu_plugins = plugin_loader.discover_mu_plugins()
        dropins = plugin_loader.discover_dropins()

        counts = {
            "all": len(all_plugins),
            "active": sum(1 for p in all_plugins if p["active"] and not p["paused"]),
            "inactive": sum(1 for p in all_plugins if not p["active"]),
            "paused": sum(1 for p in all_plugins if p["paused"]),
            "mustuse": len(mu_plugins),
            "dropins": len(dropins),
        }

        rows = all_plugins
        if status == "active":
            rows = [p for p in all_plugins if p["active"] and not p["paused"]]
        elif status == "inactive":
            rows = [p for p in all_plugins if not p["active"]]
        elif status == "paused":
            rows = [p for p in all_plugins if p["paused"]]
        if search:
            rows = [p for p in rows if search in p["name"].lower() or search in p["slug"].lower() or search in p["description"].lower()]

        return page(
            request, "plugins.html", "plugins", "all",
            plugins=rows, mu_plugins=mu_plugins, dropins=dropins,
            status=status, search=search, counts=counts,
            file_mods_allowed=not config.DISALLOW_FILE_MODS,
        )

    @router.any("/py-admin/plugin-install.py")
    @require_capability("install_plugins")
    def plugin_install(request: Request) -> Response:
        if config.DISALLOW_FILE_MODS:
            return Response.html("<h1>403 – File modifications disabled</h1>", status=403)
        if request.method == "GET":
            return page(
                request, "plugins.html", "plugins", "new",
                install_mode=True, plugins=[], mu_plugins=[], dropins=[],
                status="install", search="", counts={},
                file_mods_allowed=True, max_mb=config.MAX_PLUGIN_ZIP_MB,
            )
        upload = request.files.get("plugin_zip") if getattr(request, "files", None) else None
        if not upload or not upload[0]:
            return flash_redirect("/py-admin/plugin-install.py", "Choose a plugin .zip archive.", "err")
        _fname, _ct, data = upload
        try:
            slug = plugin_loader.install_zip(data, max_bytes=config.MAX_PLUGIN_ZIP_MB * 1024 * 1024)
            return flash_redirect("/py-admin/plugins.py", f"Plugin '{slug}' installed. Click Activate to enable it.", "ok")
        except PluginError as exc:
            return flash_redirect("/py-admin/plugin-install.py", str(exc), "err")

    @router.any("/py-admin/plugin-editor.py")
    @require_capability("edit_plugins")
    def plugin_editor(request: Request) -> Response:
        if config.DISALLOW_FILE_EDIT or config.DISALLOW_FILE_MODS:
            return Response.html("<h1>403 – File editing is disabled</h1>", status=403)
        plugins = plugin_loader.discover_plugins()
        slug = (request.query_string.get("plugin") or request.form.get("plugin") or (plugins[0]["slug"] if plugins else "")).strip()
        rel = (request.query_string.get("file") or request.form.get("file") or "plugin.py").strip()
        files: list[str] = []
        pdir = plugin_loader.plugins_dir / slug
        if slug and pdir.is_dir():
            for fp in sorted(pdir.rglob("*")):
                if fp.is_file() and fp.suffix.lower() in _EDITABLE_EXTS:
                    files.append(str(fp.relative_to(pdir)).replace("\\", "/"))
        target = _safe_plugin_file(plugin_loader.plugins_dir, slug, rel)
        error = None
        if request.method == "POST":
            if target is None or not target.is_file():
                return flash_redirect("/py-admin/plugin-editor.py", "Invalid file path.", "err")
            content = request.form.get("content", "")
            if target.suffix.lower() == ".py":
                try:
                    ast.parse(content, filename=target.name)
                except SyntaxError as exc:
                    return page(
                        request, "plugin_editor.html", "plugins", "editor",
                        plugins=plugins, selected_slug=slug, selected_file=rel,
                        files=files, content=content, error=f"Syntax error: {exc}",
                    )
            tmp = target.with_name(f".{target.name}.{secrets.token_hex(4)}.tmp")
            tmp.write_text(content, encoding="utf-8")
            os.replace(tmp, target)
            return flash_redirect(f"/py-admin/plugin-editor.py?plugin={slug}&file={rel}", "File updated.", "ok")

        content = target.read_text(encoding="utf-8") if (target and target.is_file()) else ""
        return page(
            request, "plugin_editor.html", "plugins", "editor",
            plugins=plugins, selected_slug=slug, selected_file=rel,
            files=files, content=content, error=error,
        )
