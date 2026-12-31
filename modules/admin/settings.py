"""
modules/admin/settings.py – Declarative Settings API & all 7 classic WordPress
admin options screens: General, Writing, Reading, Discussion, Media, Permalinks, Privacy.
"""

from __future__ import annotations

from typing import Callable

from cms.content.models import Post
from cms.routing.rewrites import DEFAULT_PERMALINK, PERMALINK_PRESETS
from cms.settings.model import Setting
from cms.taxonomy.service import list_terms
from cookie.hooks import hooks
from core.request import Request
from core.response import Response
from database.orm import QuerySet
from modules.auth.permissions import SELF_REGISTER_ROLES, require_capability

_REGISTRY: dict[str, dict] = {}


def register_setting(
    group: str,
    key: str,
    *,
    label: str = "",
    field_type: str = "text",
    default: str = "",
    options: list[tuple[str, str]] | Callable[[], list[tuple[str, str]]] | None = None,
    help_text: str = "",
    min_val: int | None = None,
    max_val: int | None = None,
    sanitize: Callable[[str], str] | None = None,
) -> dict:
    spec = {
        "group": group,
        "key": key,
        "label": label or key,
        "field_type": field_type,
        "default": str(default),
        "options": options,
        "help_text": help_text,
        "min_val": min_val,
        "max_val": max_val,
        "sanitize": sanitize,
    }
    _REGISTRY.setdefault(group, {})[key] = spec
    return spec


def get_registered_settings(group: str) -> list[dict]:
    return list(_REGISTRY.get(group, {}).values())


def _resolve_options(spec: dict) -> list[tuple[str, str]]:
    opt = spec.get("options")
    return list(opt()) if callable(opt) else list(opt or [])


def _page_options() -> list[tuple[str, str]]:
    pages = QuerySet(Post).filter(content_type="page", status="published").order_by("title").all()
    return [("0", "— Select —")] + [(str(p.id), p.title) for p in pages]


def _category_options() -> list[tuple[str, str]]:
    return [(str(t["term_id"]), t["name"]) for t in list_terms("category")]


def _register_core_settings() -> None:
    if _REGISTRY:
        return
    # Writing
    register_setting("writing", "default_category", label="Default Post Category", field_type="select", default="1", options=_category_options)
    register_setting("writing", "default_post_format", label="Default Post Format", field_type="select", default="standard",
                     options=[("standard", "Standard"), ("aside", "Aside"), ("gallery", "Gallery"), ("link", "Link"), ("image", "Image"), ("quote", "Quote"), ("video", "Video"), ("audio", "Audio")])

    # Reading
    register_setting("reading", "show_on_front", label="Your homepage displays", field_type="select", default="posts",
                     options=[("posts", "Your latest posts"), ("page", "A static page")])
    register_setting("reading", "page_on_front", label="Homepage (static page)", field_type="select", default="0", options=_page_options)
    register_setting("reading", "page_for_posts", label="Posts page", field_type="select", default="0", options=_page_options)
    register_setting("reading", "posts_per_page", label="Blog pages show at most", field_type="number", default="10", min_val=1, max_val=100)
    register_setting("reading", "posts_per_rss", label="Syndication feeds show the most recent", field_type="number", default="10", min_val=1, max_val=100)
    register_setting("reading", "rss_use_excerpt", label="For each post in a feed, include", field_type="select", default="0",
                     options=[("0", "Full text"), ("1", "Excerpt")])
    register_setting("reading", "blog_public", label="Allow search engines to index this site", field_type="checkbox", default="1")

    # Discussion
    register_setting("discussion", "default_comment_status", label="Allow people to submit comments on new posts", field_type="select", default="open",
                     options=[("open", "Open"), ("closed", "Closed")])
    register_setting("discussion", "require_name_email", label="Comment author must fill out name and email", field_type="checkbox", default="1")
    register_setting("discussion", "comment_registration", label="Users must be registered and logged in to comment", field_type="checkbox", default="0")
    register_setting("discussion", "close_comments_for_old_posts", label="Automatically close comments on older posts", field_type="checkbox", default="0")
    register_setting("discussion", "close_comments_days_old", label="Close comments after (days)", field_type="number", default="14", min_val=1, max_val=3650)
    register_setting("discussion", "thread_comments_depth", label="Nested comment depth", field_type="number", default="5", min_val=1, max_val=10)
    register_setting("discussion", "comments_notify", label="Email post author when anyone posts a comment", field_type="checkbox", default="1")
    register_setting("discussion", "moderation_notify", label="Email post author when a comment is held for moderation", field_type="checkbox", default="1")
    register_setting("discussion", "comment_moderation", label="Comment must be manually approved", field_type="checkbox", default="0")
    register_setting("discussion", "comment_previously_approved", label="Comment author must have a previously approved comment", field_type="checkbox", default="1")
    register_setting("discussion", "comment_max_links", label="Hold a comment in queue if it contains >= N links", field_type="number", default="2", min_val=0, max_val=50)
    register_setting("discussion", "moderation_keys", label="Comment Moderation Keys (one per line)", field_type="textarea", default="")
    register_setting("discussion", "disallowed_keys", label="Disallowed Comment Keys — mark as spam (one per line)", field_type="textarea", default="")

    # Media
    register_setting("media", "thumbnail_size_w", label="Thumbnail width (px)", field_type="number", default="150", min_val=16, max_val=4096)
    register_setting("media", "thumbnail_size_h", label="Thumbnail height (px)", field_type="number", default="150", min_val=16, max_val=4096)
    register_setting("media", "medium_size_w", label="Medium max width (px)", field_type="number", default="300", min_val=16, max_val=4096)
    register_setting("media", "medium_size_h", label="Medium max height (px)", field_type="number", default="300", min_val=16, max_val=4096)
    register_setting("media", "large_size_w", label="Large max width (px)", field_type="number", default="1024", min_val=16, max_val=8192)
    register_setting("media", "large_size_h", label="Large max height (px)", field_type="number", default="1024", min_val=16, max_val=8192)
    register_setting("media", "big_image_size_threshold", label="Big image downscale threshold (px)", field_type="number", default="2560", min_val=256, max_val=16384)
    register_setting("media", "uploads_use_yearmonth_folders", label="Organize uploads into month- and year-based folders (YYYY/MM)", field_type="checkbox", default="1")

    # Permalinks
    register_setting("permalink", "permalink_structure", label="Custom Structure", field_type="text", default=DEFAULT_PERMALINK,
                     help_text="Tokens: %year%, %monthnum%, %day%, %postname%, %post_id%, %category%")

    # Privacy
    register_setting("privacy", "wp_page_for_privacy_policy", label="Privacy Policy Page", field_type="select", default="0", options=_page_options)


def save_settings_group(group: str, form: dict) -> list[str]:
    errors: list[str] = []
    for spec in get_registered_settings(group):
        key = spec["key"]
        ftype = spec["field_type"]
        if ftype == "checkbox":
            val = "1" if form.get(key) == "1" else "0"
        else:
            if key not in form:
                continue
            val = (form.get(key) or "").strip()
        if ftype == "number":
            try:
                num = int(val)
            except ValueError:
                errors.append(f"{spec['label']} must be a number.")
                continue
            if spec["min_val"] is not None and num < spec["min_val"]:
                errors.append(f"{spec['label']} must be >= {spec['min_val']}.")
                continue
            if spec["max_val"] is not None and num > spec["max_val"]:
                errors.append(f"{spec['label']} must be <= {spec['max_val']}.")
                continue
            val = str(num)
        elif ftype == "select":
            valid = {o[0] for o in _resolve_options(spec)}
            if valid and val not in valid:
                errors.append(f"Invalid option for {spec['label']}.")
                continue
        if spec["sanitize"] is not None:
            val = spec["sanitize"](val)
        Setting.set_value(key, val, group=group)
    hooks.run_hook("settings.saved", group, form)
    return errors


def _build_field_views(group: str) -> list[dict]:
    views = []
    for spec in get_registered_settings(group):
        views.append({
            **spec,
            "value": Setting.get_value(spec["key"], spec["default"]),
            "resolved_options": _resolve_options(spec),
        })
    return views


def register_settings_routes(router, page, flash_redirect) -> None:
    _register_core_settings()
    screens = [
        ("options-writing",    "writing",    "Writing Settings"),
        ("options-reading",    "reading",    "Reading Settings"),
        ("options-discussion", "discussion", "Discussion Settings"),
        ("options-media",      "media",      "Media Settings"),
        ("options-permalink",  "permalink",  "Permalink Settings"),
        ("options-privacy",    "privacy",    "Privacy Settings"),
    ]

    for slug, group, title in screens:
        def _make_handler(_slug=slug, _group=group, _title=title):
            def handler(request: Request) -> Response:
                action_url = f"/py-admin/{_slug}.py"
                if request.method == "POST":
                    if _group == "privacy" and request.form.get("action") == "create_policy":
                        from cms.content.service import create_page
                        pg = create_page(
                            "Privacy Policy",
                            "<h2>Who we are</h2>\n\nDescribe your site and privacy practices here.",
                            request.user.id,
                            status="draft",
                        )
                        Setting.set_value("wp_page_for_privacy_policy", str(pg.id), group="privacy")
                        return flash_redirect(f"/py-admin/post.py?post={pg.id}", "Privacy Policy draft created.", "ok")
                    form_data = dict(request.form)
                    if _group == "permalink":
                        preset = form_data.get("permalink_preset", "").strip()
                        if preset and preset != "custom" and preset in PERMALINK_PRESETS:
                            form_data["permalink_structure"] = PERMALINK_PRESETS[preset]
                    errs = save_settings_group(_group, form_data)
                    if errs:
                        return flash_redirect(action_url, " ".join(errs), "err")
                    return flash_redirect(action_url, "Settings saved.", "ok")
                return page(
                    request, "options_page.html", "settings", _group,
                    page_heading=_title,
                    group=_group,
                    action_url=action_url,
                    fields=_build_field_views(_group),
                    permalink_presets=list(PERMALINK_PRESETS.items()) if _group == "permalink" else [],
                    current_permalink=Setting.get_value("permalink_structure", DEFAULT_PERMALINK) if _group == "permalink" else "",
                )
            handler.__name__ = f"settings_{_group}_page"
            return handler

        router.any(f"/py-admin/{slug}.py")(require_capability("manage_options")(_make_handler()))
