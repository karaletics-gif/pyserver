import http.server
import socket
from core.request import Request
from core.response import Response
from core.router import Router
from core import config


class _Handler(http.server.BaseHTTPRequestHandler):
    """Internal request handler wired to the Router."""

    router: Router  # injected by Server

    # ── Handled verbs ─────────────────────────────────────────────────────────

    def do_GET(self):
        self._handle()

    def do_HEAD(self):
        self._handle(head_only=True)

    def do_POST(self):
        self._handle()

    def do_PUT(self):
        self._handle()

    def do_PATCH(self):
        self._handle()

    def do_DELETE(self):
        self._handle()

    def do_OPTIONS(self):
        self._handle()

    # ── Core ──────────────────────────────────────────────────────────────────

    def _send_response(self, response: Response, head_only: bool = False):
        status, reason, headers, body_bytes = response.encode()
        self.send_response(status, reason)
        for k, v in headers.items():
            self.send_header(k, v)
        for cookie in response._cookies:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        if not head_only and body_bytes:
            self.wfile.write(body_bytes)

    def _handle(self, head_only: bool = False):
        raw_len = self.headers.get("Content-Length", "0")
        try:
            length = int(raw_len)
        except ValueError:
            self._send_response(Response.text("Invalid Content-Length", status=400), head_only)
            return
        max_bytes = config.MAX_BODY_MB * 1024 * 1024
        if length < 0:
            self._send_response(Response.text("Invalid Content-Length", status=400), head_only)
            return
        if length > max_bytes:
            self._send_response(
                Response.text(f"Request body exceeds {config.MAX_BODY_MB} MB limit.", status=413),
                head_only,
            )
            return
        body = self.rfile.read(length) if length else b""

        method = "GET" if head_only else self.command
        request = Request(
            method=method,
            path=self.path,
            headers=dict(self.headers),
            body=body,
        )

        response = self.router.dispatch(request)
        self._send_response(response, head_only=head_only)

    def log_message(self, fmt, *args):
        # Custom compact log line
        print(f"  {self.address_string()} → {fmt % args}")


class _ThreadingHTTPServer(http.server.ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


def create_wsgi_app(router):
    """Return a PEP 3333 WSGI callable wrapping *router* (for Gunicorn/Waitress/etc.)."""
    def wsgi_app(environ, start_response):
        method = environ.get("REQUEST_METHOD", "GET").upper()
        path = environ.get("PATH_INFO", "/")
        qs = environ.get("QUERY_STRING", "")
        full_path = f"{path}?{qs}" if qs else path
        headers = {}
        if environ.get("CONTENT_TYPE"):
            headers["Content-Type"] = environ["CONTENT_TYPE"]
        if environ.get("CONTENT_LENGTH"):
            headers["Content-Length"] = environ["CONTENT_LENGTH"]
        for key, value in environ.items():
            if key.startswith("HTTP_"):
                header_name = key[5:].replace("_", "-").title()
                headers[header_name] = value
        try:
            length = int(environ.get("CONTENT_LENGTH") or 0)
        except ValueError:
            length = -1
        max_bytes = config.MAX_BODY_MB * 1024 * 1024
        if length < 0:
            resp = Response.text("Invalid Content-Length", status=400)
        elif length > max_bytes:
            resp = Response.text(f"Request body exceeds {config.MAX_BODY_MB} MB limit.", status=413)
        else:
            body = environ["wsgi.input"].read(length) if length else b""
            req_method = "GET" if method == "HEAD" else method
            resp = router.dispatch(Request(req_method, full_path, headers, body))
        status, reason, resp_headers, body_bytes = resp.encode()
        out_headers = list(resp_headers.items())
        for cookie in resp._cookies:
            out_headers.append(("Set-Cookie", cookie))
        start_response(f"{status} {reason}", out_headers)
        return [] if method == "HEAD" else [body_bytes]
    return wsgi_app


class Server:
    """
    Threaded HTTP server for local/small deployments.
    For production, mount `create_wsgi_app(router)` behind Gunicorn/Waitress + TLS.
    """

    def __init__(self, router: Router, host: str | None = None, port: int | None = None):
        self.router = router
        self.host = host if host is not None else config.HOST
        self.port = port if port is not None else config.PORT

    def serve(self):
        # Inject router into the handler class
        handler = type("Handler", (_Handler,), {"router": self.router})

        httpd = _ThreadingHTTPServer((self.host, self.port), handler)
        httpd.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)

        local_ip = self._local_ip()
        print(f"\n  🚀  Server running")
        print(f"      http://localhost:{self.port}")
        print(f"      http://{local_ip}:{self.port}")
        print(f"\n  Ctrl+C to stop\n")

        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\n  Server stopped.")
        finally:
            httpd.server_close()

    @staticmethod
    def _local_ip() -> str:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
        except Exception:
            return "127.0.0.1"
        finally:
            s.close()
