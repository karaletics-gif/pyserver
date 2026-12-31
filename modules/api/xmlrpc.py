"""
modules/api/xmlrpc.py – Legacy WordPress /xmlrpc.php endpoint (DISABLED by default).

Set ENABLE_XMLRPC=true in environment to activate. Guarded against XXE DTD/ENTITY payloads.
"""

from __future__ import annotations

import re
import xmlrpc.client

from core import config
from core.request import Request
from core.response import Response

_DTD_RE = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)


def register_xmlrpc_routes(router) -> None:
    @router.route("/xmlrpc.php", methods=["GET", "POST"])
    def xmlrpc_endpoint(request: Request) -> Response:
        if not config.ENABLE_XMLRPC:
            return Response.text("XML-RPC services are disabled on this site.", status=403)
        if request.method == "GET":
            return Response.text("XML-RPC server accepts POST requests only.", status=405)
        raw = request.body.decode("utf-8", errors="replace") if request.body else ""
        if _DTD_RE.search(raw):
            fault = xmlrpc.client.dumps(xmlrpc.client.Fault(400, "DTD/ENTITY declarations rejected."), methodresponse=True)
            return Response(body=fault, status=400, content_type="text/xml; charset=utf-8")
        try:
            params, method = xmlrpc.client.loads(raw)
        except Exception:
            fault = xmlrpc.client.dumps(xmlrpc.client.Fault(-32700, "Parse error."), methodresponse=True)
            return Response(body=fault, status=400, content_type="text/xml; charset=utf-8")

        if method == "system.listMethods":
            result = (["system.listMethods", "demo.sayHello", "wp.getOptions"],)
        elif method == "demo.sayHello":
            result = ("Hello!",)
        elif method == "wp.getOptions":
            from cms.settings.model import Setting
            result = ({
                "software_name": {"value": "PyServer"},
                "blog_title": {"value": Setting.get_value("site_name", "PyServer")},
            },)
        else:
            fault = xmlrpc.client.dumps(xmlrpc.client.Fault(-32601, f"Method '{method}' not found."), methodresponse=True)
            return Response(body=fault, status=200, content_type="text/xml; charset=utf-8")

        xml_out = xmlrpc.client.dumps(result, methodresponse=True)
        return Response(body=xml_out, status=200, content_type="text/xml; charset=utf-8")
