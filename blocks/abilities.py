"""
blocks/abilities.py – WordPress 6.9–7.1 Abilities API & MCP Tool Exporter.

Provides a typed, capability-checked registry of CMS capabilities/actions
discoverable at `/wp-json/wp-abilities/v1/*` and exportable as MCP tool schemas.
"""

from __future__ import annotations

from typing import Any, Callable

from cookie.hooks import hooks
from modules.auth.permissions import can


class AbilityError(Exception):
    def __init__(self, message: str, code: str = "ABILITY_ERROR", status: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.status = status


def _validate_schema(data: Any, schema: dict[str, Any] | None) -> None:
    if not schema:
        return
    expected = schema.get("type")
    if expected == "object":
        if not isinstance(data, dict):
            raise AbilityError("Input must be a JSON object.", "INVALID_INPUT", 400)
        for req_key in schema.get("required") or []:
            if req_key not in data or data[req_key] is None:
                raise AbilityError(f"Missing required field '{req_key}'.", "INVALID_INPUT", 400)
        props = schema.get("properties") or {}
        for k, v in data.items():
            pspec = props.get(k)
            if isinstance(pspec, dict):
                _validate_value(k, v, pspec)


def _validate_value(field: str, value: Any, spec: dict[str, Any]) -> None:
    if "enum" in spec and value not in spec["enum"]:
        raise AbilityError(f"Field '{field}' must be one of {spec['enum']}.", "INVALID_INPUT", 400)
    t = spec.get("type")
    if t == "string" and not isinstance(value, str):
        raise AbilityError(f"Field '{field}' must be a string.", "INVALID_INPUT", 400)
    if t == "integer" and (isinstance(value, bool) or not isinstance(value, int)):
        raise AbilityError(f"Field '{field}' must be an integer.", "INVALID_INPUT", 400)
    if t == "number" and (isinstance(value, bool) or not isinstance(value, (int, float))):
        raise AbilityError(f"Field '{field}' must be a number.", "INVALID_INPUT", 400)
    if t == "boolean" and not isinstance(value, bool):
        raise AbilityError(f"Field '{field}' must be a boolean.", "INVALID_INPUT", 400)
    if t == "array" and not isinstance(value, list):
        raise AbilityError(f"Field '{field}' must be an array.", "INVALID_INPUT", 400)
    if t == "object" and not isinstance(value, dict):
        raise AbilityError(f"Field '{field}' must be an object.", "INVALID_INPUT", 400)


class AbilityRegistry:
    def __init__(self) -> None:
        self._abilities: dict[str, dict[str, Any]] = {}

    def register(
        self,
        name: str,
        *,
        label: str = "",
        description: str = "",
        category: str = "site",
        input_schema: dict[str, Any] | None = None,
        output_schema: dict[str, Any] | None = None,
        permission_callback: Callable[[Any, dict[str, Any]], bool] | None = None,
        execute_callback: Callable[[dict[str, Any], Any], Any],
        readonly: bool = False,
        destructive: bool = False,
    ) -> dict[str, Any]:
        clean = (name or "").strip().lower()
        if not clean or "/" not in clean:
            raise ValueError("Ability name must use 'namespace/name' format.")
        entry = {
            "name": clean,
            "label": label or clean,
            "description": description,
            "category": category,
            "input_schema": input_schema or {"type": "object", "properties": {}},
            "output_schema": output_schema or {"type": "object"},
            "permission_callback": permission_callback,
            "execute_callback": execute_callback,
            "readonly": bool(readonly),
            "destructive": bool(destructive),
        }
        self._abilities[clean] = entry
        return entry

    def unregister(self, name: str) -> bool:
        return self._abilities.pop((name or "").strip().lower(), None) is not None

    def get(self, name: str) -> dict[str, Any] | None:
        return self._abilities.get((name or "").strip().lower())

    def public_dict(self, entry: dict[str, Any]) -> dict[str, Any]:
        return {
            "name": entry["name"],
            "label": entry["label"],
            "description": entry["description"],
            "category": entry["category"],
            "input_schema": entry["input_schema"],
            "output_schema": entry["output_schema"],
            "meta": {"readonly": entry["readonly"], "destructive": entry["destructive"]},
        }

    def list_public(self, category: str | None = None) -> list[dict[str, Any]]:
        items = [self.public_dict(e) for e in sorted(self._abilities.values(), key=lambda x: x["name"])]
        if category:
            items = [i for i in items if i["category"] == category]
        return items

    def export_mcp_tools(self) -> list[dict[str, Any]]:
        return [
            {
                "name": e["name"].replace("/", "__"),
                "description": e["description"] or e["label"],
                "inputSchema": e["input_schema"],
            }
            for e in sorted(self._abilities.values(), key=lambda x: x["name"])
        ]

    def execute(self, name: str, input_data: dict[str, Any] | None = None, *, user=None) -> Any:
        entry = self.get(name)
        if not entry:
            raise AbilityError(f"Ability '{name}' not found.", "NOT_FOUND", 404)
        payload = input_data if input_data is not None else {}
        perm_cb = entry.get("permission_callback")
        if perm_cb is None:
            allowed = bool(user is not None and can(user, "manage_options"))
        else:
            allowed = bool(perm_cb(user, payload))
        if not allowed:
            raise AbilityError("Permission denied for this ability.", "FORBIDDEN", 403)
        _validate_schema(payload, entry["input_schema"])
        result = entry["execute_callback"](payload, user)
        hooks.run_hook("abilities.executed", entry["name"], payload, result, user)
        return result


ability_registry = AbilityRegistry()


def register_ability(name: str, **kwargs: Any) -> dict[str, Any]:
    return ability_registry.register(name, **kwargs)


def execute_ability(name: str, input_data: dict[str, Any] | None = None, *, user=None) -> Any:
    return ability_registry.execute(name, input_data, user=user)


def _register_core_abilities() -> None:
    def _get_site_info(data: dict, user) -> dict:
        from cms.settings.model import Setting
        return {
            "site_name": Setting.get_value("site_name", "PyServer"),
            "site_tagline": Setting.get_value("site_tagline", ""),
            "site_url": Setting.get_value("site_url", ""),
        }

    def _list_posts(data: dict, user) -> dict:
        from cms.content.models import Post
        from database.orm import QuerySet
        limit = max(1, min(50, int(data.get("limit", 10))))
        posts = QuerySet(Post).filter(content_type="post", status="published").order_by("-id").limit(limit).all()
        return {"posts": [{"id": p.id, "title": p.title, "slug": p.slug} for p in posts]}

    def _create_post(data: dict, user) -> dict:
        from cms.content.service import create_post
        status = data.get("status", "draft")
        p = create_post(data["title"], data.get("body", ""), user.id, status=status)
        return {"id": p.id, "slug": p.slug, "status": p.status}

    def _site_health(data: dict, user) -> dict:
        from modules.admin.tools_services import run_site_health
        return run_site_health()

    def _flush_cache(data: dict, user) -> dict:
        from blocks.cache import wp_cache_flush
        return {"flushed": wp_cache_flush()}

    register_ability(
        "core/get-site-info",
        label="Get Site Info",
        description="Return basic site title, tagline, and URL.",
        category="site",
        readonly=True,
        permission_callback=lambda user, data: True,
        execute_callback=_get_site_info,
    )
    register_ability(
        "core/list-posts",
        label="List Published Posts",
        description="List recent published blog posts.",
        category="content",
        readonly=True,
        input_schema={"type": "object", "properties": {"limit": {"type": "integer"}}},
        permission_callback=lambda user, data: True,
        execute_callback=_list_posts,
    )
    register_ability(
        "core/create-post",
        label="Create Post",
        description="Create a new draft or published post.",
        category="content",
        input_schema={
            "type": "object",
            "required": ["title"],
            "properties": {
                "title": {"type": "string"},
                "body": {"type": "string"},
                "status": {"type": "string", "enum": ["draft", "published", "pending"]},
            },
        },
        permission_callback=lambda user, data: bool(user is not None and can(user, "edit_posts")),
        execute_callback=_create_post,
    )
    register_ability(
        "core/get-site-health",
        label="Run Site Health Check",
        description="Run diagnostic Site Health checks.",
        category="system",
        readonly=True,
        permission_callback=lambda user, data: bool(user is not None and can(user, "manage_options")),
        execute_callback=_site_health,
    )
    register_ability(
        "core/flush-cache",
        label="Flush Object Cache",
        description="Clear all entries in the object cache.",
        category="system",
        destructive=True,
        permission_callback=lambda user, data: bool(user is not None and can(user, "manage_options")),
        execute_callback=_flush_cache,
    )


_register_core_abilities()
