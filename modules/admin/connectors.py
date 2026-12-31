"""
modules/admin/connectors.py – Settings -> Connectors (/py-admin/options-connectors.py).
"""

from __future__ import annotations

from blocks.ai_client import delete_connector, list_connectors, save_connector
from core.request import Request
from core.response import Response
from modules.auth.permissions import require_capability


def register_connectors_routes(router, page, flash_redirect) -> None:
    @router.any("/py-admin/options-connectors.py")
    @require_capability("manage_options")
    def connectors_page(request: Request) -> Response:
        error = None
        ok_msg = None
        if request.method == "POST":
            action = request.form.get("action", "save")
            provider = request.form.get("provider", "").strip().lower()
            try:
                if action == "delete":
                    delete_connector(provider)
                    ok_msg = f"Connector '{provider}' removed."
                else:
                    save_connector(
                        provider,
                        api_key=request.form.get("api_key", "") or None,
                        model=request.form.get("model", ""),
                        base_url=request.form.get("base_url", ""),
                        enabled=request.form.get("enabled") == "1",
                    )
                    ok_msg = f"Connector '{provider}' saved."
            except ValueError as exc:
                error = str(exc)
        return page(
            request, "connectors.html", "settings", "connectors",
            connectors=list_connectors(), error=error, ok_msg=ok_msg,
        )
