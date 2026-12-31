"""
modules/auth/permissions.py – WordPress-aligned role & capability system.

Roles
-----
  admin        all capabilities (WordPress Administrator)
  editor       manage all posts/pages, upload files, moderate comments, categories
  author       write, publish, edit, delete OWN posts + upload files
  contributor  write, edit, delete OWN unpublished posts (cannot publish or upload)
  subscriber   read only (WordPress Subscriber)
  member       read only (PyServer default alias for backward compatibility)

Object-level checks (meta capabilities):
  can(user, "edit_post", post)
  can(user, "delete_post", post)
  can(user, "read_post", post)
  can(user, "publish_post", post)
  can(user, "edit_user", target_user)
  can(user, "delete_user", target_user)
"""

from __future__ import annotations

from typing import Callable

from cookie.hooks import hooks

# ── Capability registry ───────────────────────────────────────────────────────

ALL_CAPABILITIES: frozenset[str] = frozenset({
    # General & legacy PyServer shorthand caps
    "read",
    "write_post",
    "publish_post",
    "delete_post",
    "manage_users",
    "manage_settings",
    "manage_roles",
    # Posts
    "edit_posts",
    "edit_others_posts",
    "edit_published_posts",
    "edit_private_posts",
    "publish_posts",
    "delete_posts",
    "delete_others_posts",
    "delete_published_posts",
    "delete_private_posts",
    "read_private_posts",
    # Pages
    "edit_pages",
    "edit_others_pages",
    "edit_published_pages",
    "edit_private_pages",
    "publish_pages",
    "delete_pages",
    "delete_others_pages",
    "delete_published_pages",
    "delete_private_pages",
    "read_private_pages",
    # Media, taxonomy, comments, links, HTML
    "upload_files",
    "moderate_comments",
    "manage_categories",
    "manage_links",
    "unfiltered_html",
    # Themes & plugins
    "switch_themes",
    "edit_themes",
    "edit_theme_options",
    "install_themes",
    "activate_plugins",
    "edit_plugins",
    "install_plugins",
    # Users & site options
    "list_users",
    "create_users",
    "edit_users",
    "delete_users",
    "promote_users",
    "manage_options",
    "export",
    "import",
})

ROLES: dict[str, frozenset[str]] = {
    "admin": ALL_CAPABILITIES,
    "editor": frozenset({
        "read",
        "write_post",
        "publish_post",
        "delete_post",
        "edit_posts",
        "edit_others_posts",
        "edit_published_posts",
        "edit_private_posts",
        "publish_posts",
        "delete_posts",
        "delete_others_posts",
        "delete_published_posts",
        "delete_private_posts",
        "read_private_posts",
        "edit_pages",
        "edit_others_pages",
        "edit_published_pages",
        "edit_private_pages",
        "publish_pages",
        "delete_pages",
        "delete_others_pages",
        "delete_published_pages",
        "delete_private_pages",
        "read_private_pages",
        "upload_files",
        "moderate_comments",
        "manage_categories",
        "manage_links",
        "unfiltered_html",
    }),
    "author": frozenset({
        "read",
        "write_post",
        "publish_post",
        "upload_files",
        "edit_posts",
        "edit_published_posts",
        "publish_posts",
        "delete_posts",
        "delete_published_posts",
    }),
    "contributor": frozenset({
        "read",
        "write_post",
        "edit_posts",
        "delete_posts",
    }),
    "subscriber": frozenset({
        "read",
    }),
    "member": frozenset({
        "read",
    }),
}

ROLE_HIERARCHY: list[str] = ["admin", "editor", "author", "contributor", "subscriber", "member"]
SELF_REGISTER_ROLES: frozenset[str] = frozenset({"member", "subscriber", "contributor", "author"})

_ROLE_ALIASES = {
    "administrator": "admin",
}


def normalize_role(role: str) -> str:
    r = (role or "").strip().lower()
    return _ROLE_ALIASES.get(r, r)


def register_role(slug: str, capabilities: set[str] | frozenset[str]) -> None:
    """Dynamically add or replace a role at runtime (for plugins/themes)."""
    key = normalize_role(slug)
    ROLES[key] = frozenset(capabilities)
    if key not in ROLE_HIERARCHY:
        ROLE_HIERARCHY.append(key)


def remove_role(slug: str) -> bool:
    """Remove a non-admin custom role."""
    key = normalize_role(slug)
    if key in ("admin",) or key not in ROLES:
        return False
    del ROLES[key]
    if key in ROLE_HIERARCHY:
        ROLE_HIERARCHY.remove(key)
    return True


# ── Core helpers ──────────────────────────────────────────────────────────────

def capabilities_for(role: str) -> frozenset[str]:
    """Return the capability set for *role* (empty set for unknown roles)."""
    base = ROLES.get(normalize_role(role), frozenset())
    return frozenset(hooks.apply_filters("auth.role_capabilities", set(base), role))


def _has_cap(user, cap: str) -> bool:
    if user is None or not getattr(user, "active", 0):
        return False
    return cap in capabilities_for(getattr(user, "role", ""))


def _check_post_meta_cap(user, capability: str, post) -> bool:
    is_page = getattr(post, "content_type", "post") == "page"
    plural = "pages" if is_page else "posts"
    is_owner = getattr(post, "author_id", None) == getattr(user, "id", object())
    status = getattr(post, "status", "draft")

    if capability in ("edit_post", "write_post"):
        if not is_owner:
            return _has_cap(user, f"edit_others_{plural}")
        if status == "published":
            return _has_cap(user, f"edit_published_{plural}")
        if status == "private":
            return _has_cap(user, f"edit_private_{plural}")
        return _has_cap(user, f"edit_{plural}")

    if capability == "delete_post":
        if not is_owner:
            return _has_cap(user, f"delete_others_{plural}")
        if status == "published":
            return _has_cap(user, f"delete_published_{plural}")
        if status == "private":
            return _has_cap(user, f"delete_private_{plural}")
        return _has_cap(user, f"delete_{plural}")

    if capability == "publish_post":
        return _has_cap(user, f"publish_{plural}")

    if capability == "read_post":
        if status == "published":
            return True
        if is_owner:
            return True
        if status == "private":
            return _has_cap(user, f"read_private_{plural}")
        return _has_cap(user, f"edit_others_{plural}")

    return _has_cap(user, capability)


def can(user, capability: str, obj=None) -> bool:
    """
    Return True if *user* has *capability* (optionally scoped to *obj*).

    When *obj* is provided for meta capabilities (`edit_post`, `delete_post`,
    `read_post`, `publish_post`, `edit_user`, `delete_user`), ownership and
    object status are enforced WordPress-style.
    """
    if user is None or not getattr(user, "active", 0):
        return False

    if obj is not None:
        if capability in ("edit_post", "write_post", "delete_post", "publish_post", "read_post"):
            return _check_post_meta_cap(user, capability, obj)
        if capability == "edit_user":
            if getattr(user, "id", None) == getattr(obj, "id", object()):
                return True
            return _has_cap(user, "edit_users")
        if capability == "delete_user":
            if getattr(user, "id", None) == getattr(obj, "id", object()):
                return False
            return _has_cap(user, "delete_users")

    return _has_cap(user, capability)


def role_can(role: str, capability: str) -> bool:
    """Return True if *role* grants *capability* (no user object needed)."""
    return capability in capabilities_for(role)


def is_valid_role(role: str) -> bool:
    return normalize_role(role) in ROLES


# ── Decorator factories ───────────────────────────────────────────────────────

def require_capability(capability: str):
    """Abort with 403 if current user lacks *capability* (redirects anon to /py-login)."""
    def decorator(handler: Callable) -> Callable:
        def wrapper(request, **kwargs):
            from core.response import Response
            user = getattr(request, "user", None)
            if user is None:
                from modules.auth.login_page import login_url
                return Response.redirect(login_url(request))
            if not can(user, capability):
                return Response.html(
                    f"<h1>403 – Forbidden</h1>"
                    f"<p>Requires capability: <code>{capability}</code></p>",
                    status=403,
                )
            return handler(request, **kwargs)
        wrapper.__name__ = handler.__name__
        return wrapper
    return decorator


def require_any_capability(*capabilities: str):
    """Allow if user has ANY of the listed capabilities."""
    def decorator(handler: Callable) -> Callable:
        def wrapper(request, **kwargs):
            from core.response import Response
            user = getattr(request, "user", None)
            if user is None:
                from modules.auth.login_page import login_url
                return Response.redirect(login_url(request))
            if not any(can(user, cap) for cap in capabilities):
                return Response.html(
                    "<h1>403 – Forbidden</h1>"
                    f"<p>Requires one of: <code>{', '.join(capabilities)}</code></p>",
                    status=403,
                )
            return handler(request, **kwargs)
        wrapper.__name__ = handler.__name__
        return wrapper
    return decorator


def require_login(handler: Callable) -> Callable:
    """Require any authenticated user."""
    def wrapper(request, **kwargs):
        from core.response import Response
        if getattr(request, "user", None) is None:
            return Response(status=302).set_header("Location", "/login")
        return handler(request, **kwargs)
    wrapper.__name__ = handler.__name__
    return wrapper
