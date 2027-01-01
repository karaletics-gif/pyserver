"""
modules/admin/tools.py – Admin routes for Site Health, WXR Import/Export,
and GDPR Personal Data Export/Erase.
"""

from __future__ import annotations

import json

from core.request import Request
from core.response import Response
from modules.admin.tools_services import (
    erase_personal_data,
    export_personal_data,
    export_wxr,
    import_wxr,
    run_site_health,
)
from modules.auth.permissions import require_capability


def register_tools_routes(router, page, flash_redirect, loader, plugin_loader=None) -> None:
    @router.get("/py-admin/site-health.py")
    @require_capability("manage_options")
    def site_health_page(request: Request) -> Response:
        report = run_site_health(loader=loader, plugin_loader=plugin_loader)
        return page(
            request, "tools_pages.html", "tools", "site-health",
            tool_mode="site-health",
            page_heading="Site Health",
            report=report,
            debug_json=json.dumps(report["debug_info"], indent=2),
        )

    @router.any("/py-admin/export.py")
    @require_capability("export")
    def export_page(request: Request) -> Response:
        if request.method == "POST":
            ptype = request.form.get("post_type", "all")
            status = request.form.get("status", "all")
            host = request.header("Host", "localhost:8080")
            proto = request.header("X-Forwarded-Proto", "http").split(",")[0].strip() or "http"
            xml = export_wxr(post_type=ptype, status=status, base_url=f"{proto}://{host}")
            resp = Response(body=xml, status=200, content_type="application/xml; charset=utf-8")
            resp.set_header("Content-Disposition", 'attachment; filename="pyserver-export.xml"')
            return resp
        return page(request, "tools_pages.html", "tools", "export", tool_mode="export", page_heading="Export (WXR XML)")

    @router.any("/py-admin/import.py")
    @require_capability("import")
    def import_page(request: Request) -> Response:
        result = None
        error = None
        if request.method == "POST":
            xml_text = ""
            upload = request.files.get("wxr_file") if getattr(request, "files", None) else None
            if upload and upload[0]:
                xml_text = upload[2].decode("utf-8", errors="replace")
            else:
                xml_text = request.form.get("wxr_xml", "")
            try:
                result = import_wxr(xml_text, default_author_id=request.user.id)
            except ValueError as exc:
                error = str(exc)
        return page(
            request, "tools_pages.html", "tools", "import",
            tool_mode="import", page_heading="Import (WXR XML)",
            import_result=result, error=error,
        )

    @router.any("/py-admin/export-personal-data.py")
    @require_capability("manage_options")
    def export_gdpr_page(request: Request) -> Response:
        error = None
        if request.method == "POST":
            try:
                data = export_personal_data(request.form.get("email", ""))
                resp = Response(
                    body=json.dumps(data, indent=2, default=str),
                    status=200,
                    content_type="application/json; charset=utf-8",
                )
                resp.set_header("Content-Disposition", 'attachment; filename="personal-data-export.json"')
                return resp
            except ValueError as exc:
                error = str(exc)
        return page(
            request, "tools_pages.html", "tools", "export-personal-data",
            tool_mode="export-gdpr", page_heading="Export Personal Data", error=error,
        )

    @router.any("/py-admin/erase-personal-data.py")
    @require_capability("manage_options")
    def erase_gdpr_page(request: Request) -> Response:
        error = None
        result = None
        if request.method == "POST":
            try:
                result = erase_personal_data(request.form.get("email", ""))
            except ValueError as exc:
                error = str(exc)
        return page(
            request, "tools_pages.html", "tools", "erase-personal-data",
            tool_mode="erase-gdpr", page_heading="Erase Personal Data",
            erase_result=result, error=error,
        )

    @router.get("/py-admin/audit-log.py")
    @require_capability("manage_options")
    def audit_log_page(request: Request) -> Response:
        from blocks.audit import list_events
        event_type = request.query_string.get("type", "").strip() or None
        events = list_events(event_type=event_type, limit=100)
        return page(
            request, "tools_pages.html", "tools", "audit-log",
            tool_mode="audit-log", page_heading="Security Audit Log",
            audit_events=events, filter_type=event_type or "",
        )

    @router.any("/py-admin/update-core.py")
    @require_capability("manage_options")
    def update_core_page(request: Request) -> Response:
        from blocks.release_signing import (
            SignatureVerificationError,
            load_default_keyring,
            verify_manifest_signature,
        )
        from blocks.updater import (
            UpdateError,
            check_for_core_updates,
            compute_sha256,
            list_backups,
            list_update_history,
            validate_core_manifest,
            verify_package_checksum,
        )
        from core.release import CORE_VERSION, DEFAULT_RELEASE_CHANNEL, get_ownership_summary
        from database.init_db import CURRENT_DB_VERSION, get_db_version

        error = None
        verify_result = None
        check_result = None
        keyring = load_default_keyring()

        if request.method == "POST":
            action = request.form.get("action", "verify").strip()
            if action == "check":
                try:
                    check_result = check_for_core_updates(actor=request.user)
                except UpdateError as exc:
                    error = str(exc)
            else:
                expected = request.form.get("expected_sha256", "").strip()
                manifest_raw = request.form.get("manifest_json", "").strip()
                upload = request.files.get("package_zip") if getattr(request, "files", None) else None
                if not upload or not upload[0]:
                    error = "Choose a .zip package to verify."
                else:
                    actual = compute_sha256(upload[2])
                    sig_ok = None
                    sig_detail = ""
                    manifest_obj = None
                    if manifest_raw:
                        try:
                            manifest_obj = json.loads(manifest_raw)
                            validate_core_manifest(manifest_obj)
                            key = verify_manifest_signature(manifest_obj, keyring=keyring)
                            expected = str(manifest_obj.get("sha256", "")).strip()
                            sig_ok = True
                            sig_detail = f"Valid Ed25519 signature (key_id={key.key_id})"
                        except (ValueError, UpdateError, SignatureVerificationError) as exc:
                            sig_ok = False
                            sig_detail = str(exc)
                    matched = verify_package_checksum(upload[2], expected) if expected else None
                    verify_result = {
                        "filename": upload[0],
                        "sha256": actual,
                        "size": len(upload[2]),
                        "matched": matched,
                        "sig_ok": sig_ok,
                        "sig_detail": sig_detail,
                    }

        return page(
            request, "tools_pages.html", "tools", "update-core",
            tool_mode="update-core", page_heading="Updates & Release Distribution",
            core_version=CORE_VERSION, release_channel=DEFAULT_RELEASE_CHANNEL,
            db_version=get_db_version(), target_db_version=CURRENT_DB_VERSION,
            trusted_keys=keyring.list_public_keys(),
            ownership=get_ownership_summary(),
            backups=list_backups(),
            update_history=list_update_history(limit=25),
            check_result=check_result,
            verify_result=verify_result, error=error,
        )
