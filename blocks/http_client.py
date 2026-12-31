"""
blocks/http_client.py – WordPress wp_remote_get()/wp_remote_post() equivalent
using Python stdlib urllib with strict SSRF private-IP protection, redirect
re-validation, TLS verification, timeout, and response size caps.
"""

from __future__ import annotations

import ipaddress
import json as _json
import socket
import ssl
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass


class HTTPError(Exception):
    """Base error for outbound HTTP failures."""


class SSRFBlockedError(HTTPError):
    """Raised when an outbound URL resolves to a disallowed private/local IP."""


@dataclass
class HTTPResponse:
    status: int
    headers: dict[str, str]
    body: bytes
    url: str

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300

    @property
    def text(self) -> str:
        return self.body.decode("utf-8", errors="replace")

    def json(self):
        return _json.loads(self.text)


def _is_disallowed_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    # Unwrap IPv4-mapped IPv6 addresses (e.g. ::ffff:127.0.0.1)
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        ip_obj = ip_obj.ipv4_mapped
    return (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )


def validate_outbound_url(url: str, *, allow_private: bool = False) -> str:
    """Validate URL scheme and ensure resolved IPs are public (unless allow_private=True)."""
    parsed = urllib.parse.urlparse((url or "").strip())
    if parsed.scheme.lower() not in ("http", "https"):
        raise SSRFBlockedError(f"Blocked URL scheme: {parsed.scheme!r}")
    host = parsed.hostname
    if not host:
        raise SSRFBlockedError("URL has no hostname.")
    if allow_private:
        return url

    # Direct IP literal check
    try:
        ip_obj = ipaddress.ip_address(host)
    except ValueError:
        ip_obj = None
    if ip_obj is not None:
        if _is_disallowed_ip(ip_obj):
            raise SSRFBlockedError(f"Blocked private/local IP: {host}")
        return url

    # Reject obvious local hostnames without hitting DNS
    lower_host = host.lower().rstrip(".")
    if lower_host in ("localhost", "localhost.localdomain") or lower_host.endswith(".localhost"):
        raise SSRFBlockedError(f"Blocked local hostname: {host}")

    port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise HTTPError(f"DNS lookup failed for {host!r}: {exc}") from exc

    if not infos:
        raise HTTPError(f"Could not resolve hostname: {host!r}")
    for info in infos:
        addr_str = info[4][0]
        try:
            ip_obj = ipaddress.ip_address(addr_str)
        except ValueError:
            continue
        if _is_disallowed_ip(ip_obj):
            raise SSRFBlockedError(f"Hostname {host!r} resolved to blocked IP {addr_str}")
    return url


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    def __init__(self, max_redirects: int, allow_private: bool) -> None:
        self._max_redirects = max_redirects
        self._allow_private = allow_private
        self._count = 0

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        self._count += 1
        if self._count > self._max_redirects:
            raise HTTPError(f"Exceeded max redirects ({self._max_redirects}).")
        validate_outbound_url(newurl, allow_private=self._allow_private)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def remote_request(
    method: str,
    url: str,
    *,
    params: dict[str, str] | None = None,
    headers: dict[str, str] | None = None,
    data: bytes | str | dict | None = None,
    json_body=None,
    timeout: float = 10.0,
    max_bytes: int = 2 * 1024 * 1024,
    max_redirects: int = 5,
    allow_private: bool = False,
) -> HTTPResponse:
    """Perform a guarded outbound HTTP/HTTPS request."""
    target = url
    if params:
        sep = "&" if "?" in target else "?"
        target = f"{target}{sep}{urllib.parse.urlencode(params)}"

    validate_outbound_url(target, allow_private=allow_private)

    req_headers = {"User-Agent": "PyServer/1.0 (+https://github.com/karaletics-gif/pyserver)"}
    for k, v in (headers or {}).items():
        req_headers[k] = v

    payload: bytes | None = None
    if json_body is not None:
        payload = _json.dumps(json_body).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/json; charset=utf-8")
    elif isinstance(data, dict):
        payload = urllib.parse.urlencode(data).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/x-www-form-urlencoded")
    elif isinstance(data, str):
        payload = data.encode("utf-8")
    elif isinstance(data, bytes):
        payload = data

    req = urllib.request.Request(target, data=payload, headers=req_headers, method=method.upper())
    handlers = [
        _SafeRedirectHandler(max_redirects=max_redirects, allow_private=allow_private),
        urllib.request.HTTPSHandler(context=ssl.create_default_context()),
    ]
    opener = urllib.request.build_opener(*handlers)

    try:
        with opener.open(req, timeout=timeout) as resp:
            body = resp.read(max_bytes + 1)
            if len(body) > max_bytes:
                raise HTTPError(f"Response exceeded max size of {max_bytes} bytes.")
            return HTTPResponse(
                status=resp.getcode() or 200,
                headers={k.lower(): v for k, v in resp.headers.items()},
                body=body,
                url=resp.geturl(),
            )
    except urllib.error.HTTPError as exc:
        err_body = exc.read(max_bytes) if exc.fp else b""
        return HTTPResponse(
            status=exc.code,
            headers={k.lower(): v for k, v in (exc.headers.items() if exc.headers else [])},
            body=err_body,
            url=exc.geturl() or target,
        )
    except SSRFBlockedError:
        raise
    except HTTPError:
        raise
    except Exception as exc:
        raise HTTPError(str(exc)) from exc


def remote_get(url: str, **kwargs) -> HTTPResponse:
    return remote_request("GET", url, **kwargs)


def remote_post(url: str, **kwargs) -> HTTPResponse:
    return remote_request("POST", url, **kwargs)
