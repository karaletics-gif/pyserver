"""
blocks/plugin_loader.py – WordPress-compatible Plugin, MU-Plugin & Drop-In Loader
with AST metadata discovery, dependency enforcement, lifecycle hooks, safe zip
installation, and Recovery Mode crash isolation.
"""

from __future__ import annotations

import ast
import importlib.util
import io
import json
import os
import posixpath
import re
import shutil
import stat
import tempfile
import traceback
import zipfile
from pathlib import Path
from typing import Callable

from blocks.logger import get_logger
from blocks.mail import send_mail
from cms.settings.model import Setting
from cookie.hooks import HookRegistry
from database.orm import _utc_now

log = get_logger("plugins")

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_MAX_ZIP_FILES = 2000
_MAX_ZIP_UNPACKED = 50 * 1024 * 1024
_META_KEYS = (
    "PLUGIN_NAME", "PLUGIN_VERSION", "PLUGIN_AUTHOR", "PLUGIN_DESCRIPTION",
    "PLUGIN_URL", "REQUIRES_PYSERVER", "REQUIRES_PLUGINS", "LICENSE",
)
KNOWN_DROPINS: dict[str, str] = {
    "db.py":                  "Custom database class override",
    "object-cache.py":        "Persistent external object cache (e.g. Redis)",
    "advanced-cache.py":      "Full-page cache drop-in",
    "maintenance.py":         "Custom 503 maintenance mode template",
    "fatal-error-handler.py": "Custom fatal error / recovery handler",
}


class PluginError(Exception):
    pass


def _parse_metadata(py_path: Path) -> dict:
    meta = {
        "name": py_path.parent.name if py_path.name == "plugin.py" else py_path.stem,
        "version": "1.0.0",
        "author": "",
        "description": "",
        "url": "",
        "requires_pyserver": "",
        "requires_plugins": [],
        "license": "",
    }
    try:
        tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=str(py_path))
    except (OSError, SyntaxError):
        return meta
    for node in tree.body:
        if not isinstance(node, ast.Assign) or len(node.targets) != 1 or not isinstance(node.targets[0], ast.Name):
            continue
        key = node.targets[0].id
        if key not in _META_KEYS:
            continue
        try:
            val = ast.literal_eval(node.value)
        except Exception:
            continue
        if key == "PLUGIN_NAME":
            meta["name"] = str(val)
        elif key == "PLUGIN_VERSION":
            meta["version"] = str(val)
        elif key == "PLUGIN_AUTHOR":
            meta["author"] = str(val)
        elif key == "PLUGIN_DESCRIPTION":
            meta["description"] = str(val)
        elif key == "PLUGIN_URL":
            meta["url"] = str(val)
        elif key == "REQUIRES_PYSERVER":
            meta["requires_pyserver"] = str(val)
        elif key == "REQUIRES_PLUGINS" and isinstance(val, (list, tuple)):
            meta["requires_plugins"] = [str(x).strip().lower() for x in val if str(x).strip()]
        elif key == "LICENSE":
            meta["license"] = str(val)
    return meta


class PluginLoader:
    def __init__(
        self,
        plugins_dir: str | Path,
        hooks: HookRegistry,
        *,
        mu_dir: str | Path | None = None,
        dropins_dir: str | Path | None = None,
    ) -> None:
        self.plugins_dir = Path(plugins_dir)
        self.mu_dir = Path(mu_dir) if mu_dir else None
        self.dropins_dir = Path(dropins_dir) if dropins_dir else None
        self.hooks = hooks
        self._modules: dict[str, object] = {}
        self._mu_modules: dict[str, object] = {}
        self._activation_hooks: dict[str, list[Callable]] = {}
        self._deactivation_hooks: dict[str, list[Callable]] = {}
        self._uninstall_hooks: dict[str, list[Callable]] = {}

    # ── Lifecycle hook registration (injected into plugin globals) ────────────

    def register_activation_hook(self, slug: str, fn: Callable) -> None:
        self._activation_hooks.setdefault(slug, []).append(fn)

    def register_deactivation_hook(self, slug: str, fn: Callable) -> None:
        self._deactivation_hooks.setdefault(slug, []).append(fn)

    def register_uninstall_hook(self, slug: str, fn: Callable) -> None:
        self._uninstall_hooks.setdefault(slug, []).append(fn)

    # ── Persistent state in py_options ────────────────────────────────────────

    def get_active_slugs(self) -> list[str]:
        raw = Setting.get_value("active_plugins", "[]") or "[]"
        try:
            data = json.loads(raw)
            return [str(x) for x in data if isinstance(x, str)] if isinstance(data, list) else []
        except (ValueError, TypeError):
            return []

    def _set_active_slugs(self, slugs: list[str]) -> None:
        Setting.set_value("active_plugins", json.dumps(sorted(set(slugs))), group="plugins")

    def get_paused(self) -> dict[str, dict]:
        raw = Setting.get_value("_paused_plugins", "{}") or "{}"
        try:
            data = json.loads(raw)
            return data if isinstance(data, dict) else {}
        except (ValueError, TypeError):
            return {}

    def _set_paused(self, paused: dict[str, dict]) -> None:
        Setting.set_value("_paused_plugins", json.dumps(paused), group="plugins", autoload="no")

    # ── Discovery ─────────────────────────────────────────────────────────────

    def discover_plugins(self) -> list[dict]:
        active = set(self.get_active_slugs())
        paused = self.get_paused()
        out: list[dict] = []
        if not self.plugins_dir.is_dir():
            return out
        for child in sorted(self.plugins_dir.iterdir()):
            if not child.is_dir() or not _SLUG_RE.match(child.name):
                continue
            entry = child / "plugin.py"
            if not entry.is_file():
                continue
            meta = _parse_metadata(entry)
            out.append({
                "slug": child.name,
                "path": str(child),
                "entry": str(entry),
                "active": child.name in active,
                "paused": paused.get(child.name),
                "loaded": child.name in self._modules,
                **meta,
            })
        return out

    def discover_mu_plugins(self) -> list[dict]:
        out: list[dict] = []
        if not self.mu_dir or not self.mu_dir.is_dir():
            return out
        for py in sorted(self.mu_dir.glob("*.py")):
            meta = _parse_metadata(py)
            out.append({
                "slug": py.stem,
                "file": py.name,
                "path": str(py),
                "loaded": py.stem in self._mu_modules,
                **meta,
            })
        return out

    def discover_dropins(self) -> list[dict]:
        out: list[dict] = []
        if not self.dropins_dir or not self.dropins_dir.is_dir():
            return out
        for fname, purpose in KNOWN_DROPINS.items():
            p = self.dropins_dir / fname
            if p.is_file():
                out.append({"file": fname, "path": str(p), "purpose": purpose})
        return out

    # ── Loading & Recovery Mode ───────────────────────────────────────────────

    def _exec_module(self, slug: str, py_path: Path, *, kind: str = "plugin"):
        mod_name = f"pyserver_{kind}_{slug.replace('-', '_')}"
        spec = importlib.util.spec_from_file_location(mod_name, str(py_path))
        if spec is None or spec.loader is None:
            raise PluginError(f"Could not load spec for {py_path}")
        mod = importlib.util.module_from_spec(spec)
        mod.hooks = self.hooks
        mod.settings = Setting
        mod.plugin_slug = slug
        mod.register_activation_hook = lambda fn, _s=slug: self.register_activation_hook(_s, fn)
        mod.register_deactivation_hook = lambda fn, _s=slug: self.register_deactivation_hook(_s, fn)
        mod.register_uninstall_hook = lambda fn, _s=slug: self.register_uninstall_hook(_s, fn)
        spec.loader.exec_module(mod)
        return mod

    def _record_crash(self, slug: str, exc: Exception) -> None:
        tb = traceback.format_exc()
        log.error(f"Plugin {slug!r} crashed and was paused (Recovery Mode): {exc}")
        paused = self.get_paused()
        paused[slug] = {"error": str(exc), "traceback": tb[-2000:], "time": _utc_now()}
        self._set_paused(paused)
        admin_email = (Setting.get_value("admin_email", "") or "").strip()
        if admin_email:
            send_mail(
                admin_email,
                f"[PyServer Recovery Mode] Plugin paused: {slug}",
                f"Plugin '{slug}' raised an error and was automatically paused:\n\n{exc}",
            )

    def load_mu_plugins(self) -> list[str]:
        loaded: list[str] = []
        for item in self.discover_mu_plugins():
            slug = item["slug"]
            try:
                self._mu_modules[slug] = self._exec_module(slug, Path(item["path"]), kind="mu")
                loaded.append(slug)
            except Exception as exc:
                log.error(f"mu-plugin {slug!r} failed to load: {exc}")
        return loaded

    def load_active_plugins(self) -> list[str]:
        paused = self.get_paused()
        installed = {p["slug"]: p for p in self.discover_plugins()}
        loaded: list[str] = []
        for slug in self.get_active_slugs():
            if slug in paused or slug not in installed:
                continue
            try:
                self._modules[slug] = self._exec_module(slug, Path(installed[slug]["entry"]))
                loaded.append(slug)
            except Exception as exc:
                self._record_crash(slug, exc)
        return loaded

    def load_all(self) -> dict[str, list[str]]:
        return {
            "mu_plugins": self.load_mu_plugins(),
            "plugins": self.load_active_plugins(),
        }

    # ── Activate / Deactivate / Resume / Delete ───────────────────────────────

    def activate(self, slug: str) -> None:
        if not _SLUG_RE.match(slug or ""):
            raise PluginError("Invalid plugin slug.")
        installed = {p["slug"]: p for p in self.discover_plugins()}
        info = installed.get(slug)
        if not info:
            raise PluginError(f"Plugin '{slug}' is not installed.")
        active = set(self.get_active_slugs())
        missing = [dep for dep in info["requires_plugins"] if dep not in active]
        if missing:
            raise PluginError(f"Plugin '{slug}' requires active plugin(s): {', '.join(missing)}.")

        # Load first — if it raises, keep inactive (safe activation!).
        try:
            mod = self._exec_module(slug, Path(info["entry"]))
        except Exception as exc:
            raise PluginError(f"Plugin '{slug}' failed to activate: {exc}") from exc
        self._modules[slug] = mod
        for fn in self._activation_hooks.get(slug, []):
            fn()
        active.add(slug)
        self._set_active_slugs(list(active))
        paused = self.get_paused()
        if paused.pop(slug, None) is not None:
            self._set_paused(paused)
        self.hooks.run_hook("plugin.activated", slug)

    def deactivate(self, slug: str) -> None:
        active = set(self.get_active_slugs())
        if slug not in active:
            return
        installed = {p["slug"]: p for p in self.discover_plugins()}
        dependents = [
            s for s in active if s != slug and slug in (installed.get(s, {}).get("requires_plugins") or [])
        ]
        if dependents:
            raise PluginError(f"Cannot deactivate '{slug}'; required by active plugin(s): {', '.join(dependents)}.")
        for fn in self._deactivation_hooks.get(slug, []):
            try:
                fn()
            except Exception as exc:
                log.error(f"Deactivation hook failed for {slug!r}: {exc}")
        active.discard(slug)
        self._set_active_slugs(list(active))
        self._modules.pop(slug, None)
        paused = self.get_paused()
        if paused.pop(slug, None) is not None:
            self._set_paused(paused)
        self.hooks.run_hook("plugin.deactivated", slug)

    def delete_plugin(self, slug: str) -> None:
        if not _SLUG_RE.match(slug or ""):
            raise PluginError("Invalid plugin slug.")
        if slug in set(self.get_active_slugs()):
            raise PluginError("Deactivate a plugin before deleting it.")
        root = self.plugins_dir.resolve()
        target = (root / slug).resolve()
        if target.parent != root or not target.is_dir():
            raise PluginError(f"Plugin '{slug}' not found.")

        for fn in self._uninstall_hooks.get(slug, []):
            try:
                fn()
            except Exception as exc:
                log.error(f"Uninstall hook failed for {slug!r}: {exc}")
        uninstall_py = target / "uninstall.py"
        if uninstall_py.is_file():
            try:
                self._exec_module(f"{slug}_uninstall", uninstall_py, kind="uninstall")
            except Exception as exc:
                log.error(f"uninstall.py failed for {slug!r}: {exc}")

        shutil.rmtree(target)
        paused = self.get_paused()
        if paused.pop(slug, None) is not None:
            self._set_paused(paused)
        self.hooks.run_hook("plugin.deleted", slug)

    # ── Safe ZIP Installer ────────────────────────────────────────────────────

    def install_zip(self, data: bytes, *, max_bytes: int = 20 * 1024 * 1024) -> str:
        if len(data) > max_bytes:
            raise PluginError(f"Plugin ZIP exceeds {max_bytes // (1024 * 1024)} MB limit.")
        try:
            zf_ctx = zipfile.ZipFile(io.BytesIO(data))
        except zipfile.BadZipFile as exc:
            raise PluginError("Uploaded file is not a valid ZIP archive.") from exc

        with zf_ctx as zf:
            infos = zf.infolist()
            if len(infos) > _MAX_ZIP_FILES:
                raise PluginError("ZIP contains too many files.")
            tops: set[str] = set()
            for info in infos:
                name = info.filename.replace("\\", "/")
                if name.startswith("/") or ".." in posixpath.normpath(name).split("/"):
                    raise PluginError("ZIP contains unsafe paths.")
                if stat.S_ISLNK(info.external_attr >> 16):
                    raise PluginError("ZIP contains symbolic links.")
                if name and not name.startswith("__MACOSX/"):
                    tops.add(name.split("/")[0])
            if len(tops) != 1:
                raise PluginError("ZIP must contain a single top-level plugin folder.")
            slug = next(iter(tops)).lower()
            if not _SLUG_RE.match(slug):
                raise PluginError(f"Invalid plugin folder name: {slug!r}")
            self.plugins_dir.mkdir(parents=True, exist_ok=True)
            dest = self.plugins_dir / slug
            if dest.exists():
                raise PluginError(f"Plugin '{slug}' is already installed.")

            with tempfile.TemporaryDirectory(prefix="pyplugin_") as tmp:
                tmp_root = Path(tmp)
                total = 0
                for info in infos:
                    if info.is_dir():
                        continue
                    rel = info.filename.replace("\\", "/")
                    if rel.startswith("__MACOSX/"):
                        continue
                    # Preserve folder structure under top slug
                    parts = rel.split("/", 1)
                    if len(parts) < 2 or not parts[1]:
                        continue
                    out_path = (tmp_root / parts[1]).resolve()
                    if tmp_root.resolve() not in out_path.parents:
                        raise PluginError("ZIP path escapes target directory.")
                    out_path.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(info) as src, open(out_path, "wb") as dst:
                        while True:
                            chunk = src.read(65536)
                            if not chunk:
                                break
                            total += len(chunk)
                            if total > _MAX_ZIP_UNPACKED:
                                raise PluginError("ZIP unpacked size exceeds safety limit.")
                            dst.write(chunk)

                entry = tmp_root / "plugin.py"
                if not entry.is_file():
                    raise PluginError("Plugin ZIP is missing plugin.py.")
                try:
                    ast.parse(entry.read_text(encoding="utf-8"), filename="plugin.py")
                except SyntaxError as exc:
                    raise PluginError(f"plugin.py syntax error: {exc}") from exc
                shutil.move(str(tmp_root), str(dest))
                # Recreate dir so TemporaryDirectory cleanup succeeds quietly
                Path(tmp_root).mkdir(exist_ok=True)
        return slug
