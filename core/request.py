import json
from urllib.parse import unquote_plus


class Request:
    """Represents an incoming HTTP request."""

    def __init__(self, method: str, path: str, headers: dict, body: bytes = b""):
        self.method       = method.upper()
        self.path         = self._strip_query(path)
        self.query_string = self._parse_query(path)
        self.headers      = headers
        self.body         = body

        # Auth middleware injects these
        self.user             = None
        self.is_authenticated = False
        self.is_admin         = False

        # Parsed lazily
        self._form:      dict | None            = None
        self._form_all:  dict[str, list[str]] | None = None
        self._files:     dict | None            = None
        self._json:      object                 = _MISSING

    def header(self, name: str, default: str = "") -> str:
        """Case-insensitive HTTP header lookup."""
        target = name.lower()
        for k, v in self.headers.items():
            if k.lower() == target:
                return v
        return default

    # ── Query string ─────────────────────────────────────────────────────────

    def _strip_query(self, path: str) -> str:
        return path.split("?", 1)[0]

    def _parse_query(self, path: str) -> dict:
        if "?" not in path:
            return {}
        qs     = path.split("?", 1)[1]
        params = {}
        for pair in qs.split("&"):
            if not pair:
                continue
            if "=" in pair:
                k, v = pair.split("=", 1)
                params[unquote_plus(k)] = unquote_plus(v)
            else:
                params[unquote_plus(pair)] = ""
        return params

    # ── POST form data ────────────────────────────────────────────────────────

    @property
    def form(self) -> dict:
        """
        Parse application/x-www-form-urlencoded or multipart/form-data text fields.
        Returns an empty dict for other content types.
        """
        if self._form is None:
            ct = self.header("Content-Type")
            if "multipart/form-data" in ct.lower():
                self._parse_multipart()
            elif "application/x-www-form-urlencoded" in ct.lower() and self.body:
                self._form = {}
                self._form_all = {}
                for pair in self.body.decode("utf-8", errors="replace").split("&"):
                    if "=" in pair:
                        k, v = pair.split("=", 1)
                        dk, dv = unquote_plus(k), unquote_plus(v)
                        self._form[dk] = dv
                        self._form_all.setdefault(dk, []).append(dv)
            else:
                self._form = {}
                self._form_all = {}
        return self._form

    def form_list(self, key: str) -> list[str]:
        """Return all values submitted for *key* (e.g. multi-select checkboxes)."""
        _ = self.form
        return list((self._form_all or {}).get(key, []))

    @property
    def files(self) -> dict:
        """Uploaded files from multipart bodies: name -> (filename, content_type, bytes)."""
        if self._files is None:
            self._parse_multipart()
        return self._files

    def _parse_multipart(self) -> None:
        from email.parser import BytesParser
        from email.policy import HTTP

        ct = self.header("Content-Type")
        if "multipart/form-data" not in ct.lower() or not self.body:
            self._files = {}
            if self._form is None:
                self._form, self._form_all = {}, {}
            return
        self._form, self._form_all, self._files = {}, {}, {}
        message = BytesParser(policy=HTTP).parsebytes(
            b"Content-Type: " + ct.encode() + b"\r\n\r\n" + self.body
        )
        for part in message.iter_parts():
            name = part.get_param("name", header="content-disposition")
            if not name:
                continue
            payload = part.get_payload(decode=True) or b""
            filename = part.get_filename()
            if filename is not None:
                self._files[name] = (filename, part.get_content_type(), payload)
            else:
                val = payload.decode("utf-8", errors="replace")
                self._form[name] = val
                self._form_all.setdefault(name, []).append(val)

    # ── JSON body ─────────────────────────────────────────────────────────────

    @property
    def json(self):
        """Parse application/json body. Returns None on failure."""
        if self._json is _MISSING:
            try:
                self._json = json.loads(self.body) if self.body else None
            except (ValueError, TypeError):
                self._json = None
        return self._json

    # ── Helpers ───────────────────────────────────────────────────────────────

    def get(self, key: str, default: str = "") -> str:
        """Try form → query string → default (preserving explicit empty strings)."""
        if key in self.form:
            return self.form[key]
        if key in self.query_string:
            return self.query_string[key]
        return default

    def __repr__(self):
        return f"<Request {self.method} {self.path}>"


class _Missing:
    pass

_MISSING = _Missing()
