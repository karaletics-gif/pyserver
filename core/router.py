import html as _html
import re
from typing import Callable
from core import config
from core.request import Request
from core.response import Response


class Router:
    """
    Maps URL paths to handler functions.

    Supports:
      - Exact paths          : "/about"
      - Parametric segments  : "/user/<name>"   → handler(request, name=...)
    """

    def __init__(self):
        # Each entry: (pattern, param_names, allowed_methods, handler)
        self._routes: list[tuple] = []
        self._route_specs: list[tuple[str, list[str]]] = []
        self._fallback = None

    def set_fallback(self, fn: Callable) -> None:
        """Register a fallback handler invoked only when no static/param route matches."""
        self._fallback = fn

    def regex(self, raw_pattern: str, methods: list[str] | None = None):
        """Decorator to register a raw regular-expression route."""
        allowed = [m.upper() for m in (methods or ["GET"])]
        compiled = re.compile(raw_pattern)

        def decorator(fn: Callable):
            self._routes.append((compiled, [], allowed, fn))
            self._route_specs.append((raw_pattern, allowed))
            return fn

        return decorator

    # ── Registration ─────────────────────────────────────────────────────────

    def route(self, path: str, methods: list[str] | None = None):
        """Decorator to register a route handler."""
        allowed = [m.upper() for m in (methods or ["GET"])]

        def decorator(fn: Callable):
            pattern, names = self._compile(path)
            self._routes.append((pattern, names, allowed, fn))
            self._route_specs.append((path, allowed))
            return fn

        return decorator
    
    def any(self, path: str):
        return self.route(path, methods=["GET", "POST"])

    def get(self, path: str):
        return self.route(path, methods=["GET"])

    def post(self, path: str):
        return self.route(path, methods=["POST"])

    # ── Dispatch ─────────────────────────────────────────────────────────────

    def dispatch(self, request: Request) -> Response:
        path_matched = False
        for pattern, param_names, allowed_methods, handler in self._routes:
            match = pattern.fullmatch(request.path)
            if match:
                path_matched = True
                if request.method not in allowed_methods:
                    continue
                kwargs = dict(zip(param_names, match.groups())) if param_names else {}
                try:
                    if not param_names and match.groups():
                        return handler(request, *match.groups())
                    return handler(request, **kwargs)
                except Exception as exc:
                    from blocks.logger import get_logger
                    get_logger("router").exception(
                        f"Unhandled error in {request.method} {request.path}"
                    )
                    detail = (
                        f"<pre>{_html.escape(str(exc))}</pre>"
                        if config.DEBUG else
                        "<p>An unexpected error occurred.</p>"
                    )
                    return Response.html(
                        f"<h1>500 – Internal Server Error</h1>{detail}",
                        status=500,
                    )
        if not path_matched and self._fallback is not None:
            fb_resp = self._fallback(request)
            if fb_resp is not None:
                return fb_resp
        return Response.method_not_allowed() if path_matched else Response.not_found()

    # ── Helpers ───────────────────────────────────────────────────────────────

    @staticmethod
    def _compile(path: str) -> tuple[re.Pattern, list[str]]:
        """
        Convert '/user/<name>' or '/assets/<path:file>' → regex pattern + param names.
        """
        param_names: list[str] = []
        parts = re.split(r"(<[^>]+>)", path)
        regex_parts = []
        for part in parts:
            if part.startswith("<") and part.endswith(">"):
                token = part[1:-1]
                if token.startswith("path:"):
                    param_names.append(token[5:])
                    regex_parts.append(r"(.+)")
                else:
                    param_names.append(token)
                    regex_parts.append(r"([^/]+)")
            else:
                regex_parts.append(re.escape(part))
        return re.compile("".join(regex_parts)), param_names
