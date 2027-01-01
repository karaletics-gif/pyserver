"""
modules/admin/site_editor.py – Full Site Editing (/py-admin/site-editor.py)
workspace covering Templates, Template Parts, Global Styles, and Font Library.
"""

from __future__ import annotations

import json

from blocks.global_styles import (
    delete_font_family,
    delete_fse_item,
    generate_global_styles_css,
    get_global_styles,
    get_global_styles_revisions,
    install_font_file,
    list_fse_items,
    list_font_families,
    list_style_variations,
    register_font_family,
    save_fse_item,
    save_global_styles,
)
from core.request import Request
from core.response import Response
from modules.auth.permissions import require_capability


def register_site_editor_routes(router, page, flash_redirect, loader) -> None:
    @router.any("/py-admin/site-editor.py")
    @require_capability("manage_settings")
    def site_editor_page(request: Request) -> Response:
        tab = (request.query_string.get("tab") or request.form.get("tab") or "templates").strip().lower()
        error = None
        ok_msg = None
        tdir = loader.active.path if (loader and loader.active) else None

        if request.method == "POST":
            action = request.form.get("action", "")
            try:
                if action == "save_template":
                    tab = "templates"
                    save_fse_item(
                        "wp_template",
                        request.form.get("slug", ""),
                        request.form.get("title", ""),
                        request.form.get("content", ""),
                        user_id=request.user.id,
                    )
                    ok_msg = "Template saved."
                elif action == "reset_template":
                    tab = "templates"
                    delete_fse_item("wp_template", request.form.get("slug", ""))
                    ok_msg = "Template reset to theme default."
                elif action == "save_part":
                    tab = "parts"
                    save_fse_item(
                        "wp_template_part",
                        request.form.get("slug", ""),
                        request.form.get("title", ""),
                        request.form.get("content", ""),
                        user_id=request.user.id,
                        area=request.form.get("area", "header"),
                    )
                    ok_msg = "Template part saved."
                elif action == "reset_part":
                    tab = "parts"
                    delete_fse_item("wp_template_part", request.form.get("slug", ""))
                    ok_msg = "Template part reset to theme default."
                elif action == "apply_variation":
                    tab = "styles"
                    v_slug = request.form.get("variation_slug", "").strip()
                    matches = [v for v in list_style_variations(tdir) if v["slug"] == v_slug]
                    if not matches:
                        error = f"Style variation '{v_slug}' not found."
                    else:
                        chosen = matches[0]
                        payload = {k: v for k, v in chosen["data"].items() if k != "title"}
                        save_global_styles(payload, user_id=request.user.id, note=f"Applied style variation: {chosen['title']}")
                        ok_msg = f"Applied style variation '{chosen['title']}'."
                elif action == "save_styles":
                    tab = "styles"
                    raw_json = request.form.get("styles_json", "{}")
                    parsed = json.loads(raw_json)
                    save_global_styles(parsed, user_id=request.user.id)
                    ok_msg = "Global Styles saved."
                elif action == "add_font":
                    tab = "fonts"
                    upload = request.files.get("font_file") if getattr(request, "files", None) else None
                    if upload and upload[0]:
                        install_font_file(
                            upload[0], upload[2],
                            family_name=request.form.get("font_name", ""),
                            user_id=request.user.id,
                            weight=request.form.get("font_weight", "400"),
                            style=request.form.get("font_style", "normal"),
                        )
                    else:
                        register_font_family(
                            request.form.get("font_name", ""),
                            [{
                                "src": request.form.get("font_url", ""),
                                "fontWeight": request.form.get("font_weight", "400"),
                                "fontStyle": request.form.get("font_style", "normal"),
                            }],
                            user_id=request.user.id,
                        )
                    ok_msg = "Font family registered."
                elif action == "delete_font":
                    tab = "fonts"
                    delete_font_family(int(request.form.get("font_id", 0)))
                    ok_msg = "Font family removed."
            except (ValueError, json.JSONDecodeError) as exc:
                error = str(exc)

        gs = get_global_styles(tdir)
        return page(
            request, "site_editor.html", "appearance", "site-editor",
            tab=tab, error=error, ok_msg=ok_msg,
            templates=list_fse_items("wp_template"),
            parts=list_fse_items("wp_template_part"),
            gs=gs,
            styles_json=json.dumps(gs["user_overrides"], indent=2),
            compiled_css=generate_global_styles_css(tdir),
            variations=list_style_variations(tdir),
            revisions=get_global_styles_revisions(),
            fonts=list_font_families(),
        )
