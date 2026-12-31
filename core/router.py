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

    # ── Registration ─────────────────────────────────────────────────────────

    def route(self, path: str, methods: list[str] | None = None):
        """Decorator to register a route handler."""
        allowed = [m.upper() for m in (methods or ["GET"])]

        def decorator(fn: Callable):
            pattern, names = self._compile(path)
            self._routes.append((pattern, names, allowed, fn))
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
                kwargs = dict(zip(param_names, match.groups()))
                try:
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
