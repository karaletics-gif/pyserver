"""
modules/admin/network_links.py – Network Sites Admin (/py-admin/network/sites.py),
Legacy Links Manager (/py-admin/link-manager.py), and /api/links REST API.
"""

from __future__ import annotations

from cms.multisite import create_site, get_current_blog_id, list_sites
from core.request import Request
from core.response import Response
from database.orm import QuerySet
from database.py_schema import Link
from modules.admin.customizer import clean_url
from modules.auth.permissions import can, require_capability


def _link_to_dict(lk: Link) -> dict:
    return {
        "id": lk.id,
        "name": lk.link_name,
        "url": lk.link_url,
        "description": lk.link_description or "",
        "target": lk.link_target or "",
        "rel": lk.link_rel or "",
        "visible": lk.link_visible == "Y",
        "rating": int(lk.link_rating or 0),
        "rss": lk.link_rss or "",
    }


def register_network_links_routes(router, page, flash_redirect) -> None:
    @router.any("/py-admin/network/sites.py")
    @require_capability("manage_options")
    def network_sites_page(request: Request) -> Response:
        error = None
        ok_msg = None
        if request.method == "POST":
            dom = request.form.get("domain", "").strip()
            path = request.form.get("path", "/").strip() or "/"
            title = request.form.get("title", "").strip()
            if not dom:
                error = "Domain is required."
            else:
                create_site(dom, path, title=title, owner_email=request.user.email if request.user else "")
                ok_msg = f"Site '{dom}{path}' created."
        return page(
            request, "links.html", "tools", "network-sites",
            mode="network", page_heading="Network Sites (Multisite)",
            sites=list_sites(), current_blog_id=get_current_blog_id(),
            error=error, ok_msg=ok_msg,
        )

    @router.any("/py-admin/link-manager.py")
    @require_capability("manage_options")
    def link_manager_page(request: Request) -> Response:
        error = None
        ok_msg = None
        if request.method == "POST":
            action = request.form.get("action", "create")
            if action == "delete":
                lid = request.form.get("link_id", "")
                if lid.isdigit():
                    QuerySet(Link).filter(id=int(lid)).delete()
                    ok_msg = "Link deleted."
            else:
                name = request.form.get("link_name", "").strip()[:120]
                url = clean_url(request.form.get("link_url", ""))
                rss = clean_url(request.form.get("link_rss", "")) if request.form.get("link_rss", "").strip() else ""
                if not name or not url:
                    error = "Link name and valid URL (/path or http(s)://) are required."
                else:
                    QuerySet(Link).create(
                        link_name=name,
                        link_url=url,
                        link_description=request.form.get("link_description", "").strip()[:255],
                        link_rel=request.form.get("link_rel", "").strip()[:60],
                        link_target="_blank" if request.form.get("link_target") == "_blank" else "",
                        link_visible="Y" if request.form.get("link_visible", "Y") == "Y" else "N",
                        link_owner=request.user.id if request.user else 1,
                        link_rss=rss or "",
                    )
                    ok_msg = "Link saved."
        links = [_link_to_dict(lk) for lk in QuerySet(Link).order_by("-id").all()]
        return page(
            request, "links.html", "tools", "links",
            mode="links", page_heading="Link Manager",
            links=links, error=error, ok_msg=ok_msg,
        )

    @router.route("/api/links", methods=["GET", "POST"])
    def api_links(request: Request) -> Response:
        if request.method == "GET":
            qs = QuerySet(Link)
            if not (request.is_authenticated and can(request.user, "manage_options")):
                qs = qs.filter(link_visible="Y")
            rows = [_link_to_dict(lk) for lk in qs.order_by("-id").all()]
            return Response.json({"data": rows, "total": len(rows)})
        if not request.is_authenticated:
            return Response.json({"error": "Authentication required.", "code": "UNAUTHENTICATED"}, status=401)
        if not can(request.user, "manage_options"):
            return Response.json({"error": "Requires manage_options.", "code": "FORBIDDEN"}, status=403)
        raw = request.json
        if not isinstance(raw, dict):
            return Response.json({"error": "JSON body must be an object."}, status=400)
        name = str(raw.get("name") or "").strip()[:120]
        url = clean_url(str(raw.get("url") or ""))
        if not name or not url:
            return Response.json({"error": "name and valid url are required."}, status=400)
        lk = QuerySet(Link).create(
            link_name=name,
            link_url=url,
            link_description=str(raw.get("description") or "")[:255],
            link_visible="Y" if raw.get("visible", True) else "N",
            link_owner=request.user.id,
        )
        return Response.json({"data": _link_to_dict(lk)}, status=201)

    @router.route("/api/links/<link_id>", methods=["DELETE"])
    def api_link_delete(request: Request, link_id: str) -> Response:
        if not request.is_authenticated:
            return Response.json({"error": "Authentication required."}, status=401)
        if not can(request.user, "manage_options"):
            return Response.json({"error": "Requires manage_options."}, status=403)
        if not link_id.isdigit():
            return Response.json({"error": "Invalid link ID."}, status=400)
        deleted = QuerySet(Link).filter(id=int(link_id)).delete()
        return Response.json({"deleted": True}) if deleted else Response.json({"error": "Not found."}, status=404)
