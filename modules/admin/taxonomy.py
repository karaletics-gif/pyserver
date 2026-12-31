"""
modules/admin/taxonomy.py – Admin screens for Categories, Tags & Custom Taxonomies.

Routes:
  GET/POST /py-admin/edit-tags.py?taxonomy=category|post_tag|<custom>
  GET/POST /py-admin/term.py?taxonomy=<slug>&tag_ID=<id>
"""

from __future__ import annotations

from cms.settings.model import Setting
from cms.taxonomy.service import (
    TaxonomyError,
    TermNotFoundError,
    convert_term_taxonomy,
    create_term,
    delete_term,
    delete_term_meta,
    ensure_default_category,
    get_taxonomies,
    get_taxonomies_for_type,
    get_term,
    get_term_meta,
    list_terms,
    recount_taxonomy,
    update_term,
    update_term_meta,
)
from cookie.hooks import hooks
from core.request import Request
from core.response import Response
from modules.admin.menu import admin_url, submenu_item, type_key
from modules.auth.permissions import can, require_capability


def register_taxonomy_routes(router, page, flash_redirect) -> None:

    @hooks.filter("admin.submenu")
    def taxonomy_submenu(children, parent_key, request):
        if not can(request.user, "manage_categories"):
            return children
        extra = []
        for tax_slug, cfg in get_taxonomies().items():
            for post_type in cfg["object_types"]:
                if type_key(post_type) == parent_key:
                    extra.append(submenu_item(
                        cfg["label"],
                        admin_url("edit-tags", taxonomy=tax_slug),
                        f"tax-{tax_slug}",
                    ))
                    break
        return children + extra

    def _parent_section(cfg: dict) -> str:
        types = cfg.get("object_types") or ["post"]
        return type_key(types[0])

    @router.any(admin_url("edit-tags"))
    @require_capability("manage_categories")
    def terms_list_page(request: Request) -> Response:
        taxonomies = get_taxonomies()
        tax_slug = request.query_string.get("taxonomy") or request.form.get("taxonomy") or "category"
        if tax_slug not in taxonomies:
            return Response.not_found()
        cfg = taxonomies[tax_slug]
        if tax_slug == "category":
            ensure_default_category()
        back = admin_url("edit-tags", taxonomy=tax_slug)
        error = None

        if request.method == "POST":
            action = request.form.get("action", "add")
            if action == "delete":
                raw_id = request.form.get("term_id", "")
                try:
                    tid = int(raw_id)
                    if delete_term(tax_slug, tid):
                        return flash_redirect(back, f"{cfg['singular']} deleted.", "ok")
                    return flash_redirect(back, f"{cfg['singular']} not found.", "err")
                except (ValueError, TaxonomyError) as exc:
                    return flash_redirect(back, str(exc), "err")
            elif action == "bulk_delete":
                raw_ids = request.form.get("term_ids", "")
                deleted, skipped = 0, 0
                for part in raw_ids.split(","):
                    if part.strip().isdigit():
                        try:
                            if delete_term(tax_slug, int(part.strip())):
                                deleted += 1
                            else:
                                skipped += 1
                        except TaxonomyError:
                            skipped += 1
                msg = f"Deleted {deleted} item(s)." + (f" Skipped {skipped}." if skipped else "")
                return flash_redirect(back, msg, "ok" if deleted else "err")
            elif action == "add":
                try:
                    parent = int(request.form.get("parent", "0") or 0) if cfg["hierarchical"] else 0
                    create_term(
                        tax_slug,
                        request.form.get("name", ""),
                        slug=request.form.get("slug", "").strip() or None,
                        description=request.form.get("description", ""),
                        parent=parent,
                    )
                    return flash_redirect(back, f"{cfg['singular']} added.", "ok")
                except (ValueError, TaxonomyError) as exc:
                    error = str(exc)

        search = request.query_string.get("s", "").strip()
        recount_taxonomy(tax_slug)
        terms = list_terms(tax_slug, search=search)
        parent_choices = list_terms(tax_slug) if cfg["hierarchical"] else []
        default_cat_id = Setting.get_value("default_category", "")
        return page(
            request,
            "terms.html",
            _parent_section(cfg),
            f"tax-{tax_slug}",
            tax_slug=tax_slug,
            tax=cfg,
            terms=terms,
            parent_choices=parent_choices,
            search=search,
            error=error,
            default_term_id=int(default_cat_id) if str(default_cat_id).isdigit() else 0,
            other_tax="post_tag" if tax_slug == "category" else ("category" if tax_slug == "post_tag" else ""),
            edit_url_base=admin_url("term", taxonomy=tax_slug),
            list_url=back,
        )

    @router.any(admin_url("term"))
    @require_capability("manage_categories")
    def term_edit_page(request: Request) -> Response:
        taxonomies = get_taxonomies()
        tax_slug = request.query_string.get("taxonomy") or request.form.get("taxonomy") or "category"
        if tax_slug not in taxonomies:
            return Response.not_found()
        cfg = taxonomies[tax_slug]
        raw_id = request.query_string.get("tag_ID") or request.form.get("tag_ID") or "0"
        if not str(raw_id).isdigit():
            return Response.not_found()
        term_id = int(raw_id)
        term = get_term(tax_slug, term_id=term_id)
        if not term:
            return Response.not_found()
        self_url = admin_url("term", taxonomy=tax_slug, tag_ID=term_id)
        list_url = admin_url("edit-tags", taxonomy=tax_slug)
        error = None

        if request.method == "POST":
            action = request.form.get("action", "update")
            if action == "convert":
                to_tax = request.form.get("to_taxonomy", "")
                try:
                    converted = convert_term_taxonomy(term_id, tax_slug, to_tax)
                    return flash_redirect(
                        admin_url("term", taxonomy=to_tax, tag_ID=converted["term_id"]),
                        f"Converted to {taxonomies[to_tax]['singular']}.",
                        "ok",
                    )
                except (KeyError, TaxonomyError) as exc:
                    error = str(exc)
            elif action == "add_meta":
                mk = request.form.get("meta_key", "").strip()
                mv = request.form.get("meta_value", "")
                if not mk:
                    error = "Meta key is required."
                else:
                    update_term_meta(term_id, mk, mv)
                    return flash_redirect(self_url, "Term meta saved.", "ok")
            elif action == "delete_meta":
                mk = request.form.get("meta_key", "")
                if mk:
                    delete_term_meta(term_id, mk)
                return flash_redirect(self_url, "Term meta deleted.", "ok")
            else:
                try:
                    parent = int(request.form.get("parent", "0") or 0) if cfg["hierarchical"] else 0
                    update_term(
                        tax_slug,
                        term_id,
                        name=request.form.get("name", ""),
                        slug=request.form.get("slug", ""),
                        description=request.form.get("description", ""),
                        parent=parent,
                    )
                    return flash_redirect(self_url, f"{cfg['singular']} updated.", "ok")
                except (ValueError, TaxonomyError, TermNotFoundError) as exc:
                    error = str(exc)

        parent_choices = (
            [t for t in list_terms(tax_slug) if t["term_id"] != term_id]
            if cfg["hierarchical"] else []
        )
        term_meta = get_term_meta(term_id)
        return page(
            request,
            "term_edit.html",
            _parent_section(cfg),
            f"tax-{tax_slug}",
            tax_slug=tax_slug,
            tax=cfg,
            term=term,
            parent_choices=parent_choices,
            term_meta=term_meta,
            list_url=list_url,
            self_url=self_url,
            other_tax="post_tag" if tax_slug == "category" else ("category" if tax_slug == "post_tag" else ""),
            other_label="Tag" if tax_slug == "category" else "Category",
            error=error,
        )
