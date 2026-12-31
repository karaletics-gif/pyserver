"""
blocks/mail.py – WordPress wp_mail()-equivalent email helper using stdlib smtplib.

Environment variables (read lazily at send time):
  MAIL_BACKEND   "smtp" | "log" | "memory" (defaults to "smtp" if SMTP_HOST is set, else "log")
  SMTP_HOST      SMTP server hostname
  SMTP_PORT      SMTP port (default 587)
  SMTP_USER      optional SMTP username
  SMTP_PASSWORD  optional SMTP password
  SMTP_TLS       "starttls" (default) | "ssl" | "none"
  MAIL_FROM      default sender address (default "noreply@localhost")
"""

from __future__ import annotations

import os
import smtplib
import ssl
from email.message import EmailMessage
from typing import Iterable

from blocks.logger import get_logger
from cookie.hooks import hooks

log = get_logger("mail")

_OUTBOX: list[dict] = []


def get_outbox() -> list[dict]:
    """Return captured messages (populated when MAIL_BACKEND=memory)."""
    return list(_OUTBOX)


def clear_outbox() -> None:
    """Clear captured messages from the in-memory outbox."""
    _OUTBOX.clear()


def _clean_header(value: str) -> str:
    """Strip CR/LF characters to prevent email header injection."""
    return (value or "").replace("\r", " ").replace("\n", " ").strip()


def _normalize_addrs(addrs: str | Iterable[str] | None) -> list[str]:
    if not addrs:
        return []
    if isinstance(addrs, str):
        parts = [p.strip() for p in addrs.split(",")]
    else:
        parts = [str(p).strip() for p in addrs]
    return [_clean_header(p) for p in parts if p and "\r" not in p and "\n" not in p]


def _resolve_backend() -> str:
    explicit = (os.environ.get("MAIL_BACKEND") or "").strip().lower()
    if explicit in ("smtp", "log", "memory"):
        return explicit
    return "smtp" if (os.environ.get("SMTP_HOST") or "").strip() else "log"


def send_mail(
    to: str | Iterable[str],
    subject: str,
    message: str,
    *,
    html: str | None = None,
    from_addr: str | None = None,
    reply_to: str | None = None,
    cc: str | Iterable[str] | None = None,
    bcc: str | Iterable[str] | None = None,
    attachments: list[tuple[str, bytes, str]] | None = None,
    headers: dict[str, str] | None = None,
) -> bool:
    """
    Send an email via SMTP, log it, or capture it in memory (for tests).

    attachments: optional list of (filename, data_bytes, mime_type) tuples.
    Returns True if delivered/captured/logged, False if cancelled or failed.
    """
    to_list = _normalize_addrs(to)
    cc_list = _normalize_addrs(cc)
    bcc_list = _normalize_addrs(bcc)
    if not to_list:
        log.warning("send_mail called with empty recipient list")
        return False

    sender = _clean_header(from_addr or os.environ.get("MAIL_FROM", "noreply@localhost"))
    subj = _clean_header(subject)

    payload = {
        "to": to_list,
        "cc": cc_list,
        "bcc": bcc_list,
        "from": sender,
        "reply_to": _clean_header(reply_to or ""),
        "subject": subj,
        "text": message or "",
        "html": html,
        "attachments": [a[0] for a in (attachments or [])],
    }

    filtered = hooks.apply_filters("mail.pre_send", payload)
    if filtered is False or filtered is None:
        return False
    payload = filtered

    msg = EmailMessage()
    msg["From"] = payload["from"]
    msg["To"] = ", ".join(payload["to"])
    msg["Subject"] = payload["subject"]
    if payload["cc"]:
        msg["Cc"] = ", ".join(payload["cc"])
    if payload["reply_to"]:
        msg["Reply-To"] = payload["reply_to"]
    for k, v in (headers or {}).items():
        clean_k = _clean_header(k)
        if clean_k and clean_k.lower() not in ("from", "to", "cc", "bcc", "subject"):
            msg[clean_k] = _clean_header(str(v))

    msg.set_content(payload["text"])
    if payload["html"]:
        msg.add_alternative(payload["html"], subtype="html")
    for fname, data, mime in (attachments or []):
        maintype, _, subtype = (mime or "application/octet-stream").partition("/")
        msg.add_attachment(
            data,
            maintype=maintype or "application",
            subtype=subtype or "octet-stream",
            filename=_clean_header(fname),
        )

    backend = _resolve_backend()
    if backend == "memory":
        _OUTBOX.append(payload)
        hooks.run_hook("mail.sent", payload)
        return True

    if backend == "log":
        log.info(f"mail[log] to={payload['to']} subject={payload['subject']!r}")
        hooks.run_hook("mail.sent", payload)
        return True

    host = (os.environ.get("SMTP_HOST") or "").strip()
    if not host:
        log.error("MAIL_BACKEND=smtp but SMTP_HOST is not configured")
        return False
    try:
        port = int(os.environ.get("SMTP_PORT", "587"))
    except ValueError:
        port = 587
    user = os.environ.get("SMTP_USER", "")
    password = os.environ.get("SMTP_PASSWORD", "")
    tls_mode = (os.environ.get("SMTP_TLS", "starttls") or "starttls").strip().lower()
    recipients = list(payload["to"]) + list(payload["cc"]) + list(payload["bcc"])

    try:
        if tls_mode == "ssl":
            ctx = ssl.create_default_context()
            with smtplib.SMTP_SSL(host, port, timeout=15, context=ctx) as client:
                if user:
                    client.login(user, password)
                client.send_message(msg, from_addr=payload["from"], to_addrs=recipients)
        else:
            with smtplib.SMTP(host, port, timeout=15) as client:
                if tls_mode != "none":
                    client.starttls(context=ssl.create_default_context())
                if user:
                    client.login(user, password)
                client.send_message(msg, from_addr=payload["from"], to_addrs=recipients)
        hooks.run_hook("mail.sent", payload)
        return True
    except Exception as exc:
        log.error(f"SMTP delivery failed: {exc}")
        return False
