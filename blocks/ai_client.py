"""
blocks/ai_client.py – WordPress 7.0 AI Client & Connectors API.

Features:
  - Central provider registry (OpenAI, Anthropic, Google Gemini, Ollama/Local + extensible)
  - Authenticated stream-cipher secret storage (`enc1:` prefix: nonce + HMAC-SHA256 CTR
    + MAC tag keyed by SECRET_KEY) in `py_options._connectors` (`autoload="no"`)
  - Masked key output in UI & REST responses (never leaks raw API keys)
  - Provider-agnostic `generate_text()` using pluggable transport or SSRF-guarded HTTP client
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
from typing import Any, Callable

from blocks.http_client import remote_post
from blocks.nonces import get_secret_key
from cms.settings.model import Setting
from cookie.hooks import hooks

_CONNECTORS_OPTION = "_connectors"

CONNECTOR_PROVIDERS: dict[str, dict[str, str]] = {
    "openai": {
        "label": "OpenAI",
        "default_model": "gpt-4o-mini",
        "default_base_url": "https://api.openai.com/v1",
    },
    "anthropic": {
        "label": "Anthropic",
        "default_model": "claude-3-5-sonnet-latest",
        "default_base_url": "https://api.anthropic.com/v1",
    },
    "google": {
        "label": "Google Gemini",
        "default_model": "gemini-2.0-flash",
        "default_base_url": "https://generativelanguage.googleapis.com/v1beta",
    },
    "ollama": {
        "label": "Ollama (Local)",
        "default_model": "llama3.2",
        "default_base_url": "http://127.0.0.1:11434",
    },
}


def register_connector_provider(slug: str, label: str, default_model: str = "", default_base_url: str = "") -> None:
    CONNECTOR_PROVIDERS[slug.strip().lower()] = {
        "label": label,
        "default_model": default_model,
        "default_base_url": default_base_url,
    }


def _derive_keys() -> tuple[bytes, bytes]:
    master = get_secret_key().encode("utf-8")
    enc_key = hmac.new(master, b"pyserver-connectors-enc", hashlib.sha256).digest()
    mac_key = hmac.new(master, b"pyserver-connectors-mac", hashlib.sha256).digest()
    return enc_key, mac_key


def _keystream(enc_key: bytes, nonce: bytes, length: int) -> bytes:
    out = bytearray()
    counter = 0
    while len(out) < length:
        block = hmac.new(enc_key, nonce + counter.to_bytes(4, "big"), hashlib.sha256).digest()
        out.extend(block)
        counter += 1
    return bytes(out[:length])


def encrypt_secret(plaintext: str) -> str:
    if not plaintext:
        return ""
    enc_key, mac_key = _derive_keys()
    nonce = secrets.token_bytes(16)
    pt = plaintext.encode("utf-8")
    ks = _keystream(enc_key, nonce, len(pt))
    ct = bytes(a ^ b for a, b in zip(pt, ks))
    tag = hmac.new(mac_key, nonce + ct, hashlib.sha256).digest()
    blob = nonce + tag + ct
    return "enc1:" + base64.urlsafe_b64encode(blob).decode("ascii")


def decrypt_secret(token: str) -> str:
    if not token:
        return ""
    if not token.startswith("enc1:"):
        return ""
    blob = base64.urlsafe_b64decode(token[5:].encode("ascii"))
    if len(blob) < 48:
        raise ValueError("Corrupted connector secret.")
    nonce, tag, ct = blob[:16], blob[16:48], blob[48:]
    enc_key, mac_key = _derive_keys()
    expected = hmac.new(mac_key, nonce + ct, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, expected):
        raise ValueError("Connector secret integrity check failed.")
    ks = _keystream(enc_key, nonce, len(ct))
    return bytes(a ^ b for a, b in zip(ct, ks)).decode("utf-8")


def mask_secret(plaintext: str) -> str:
    if not plaintext:
        return ""
    if len(plaintext) <= 6:
        return "*" * len(plaintext)
    return f"{plaintext[:3]}…{plaintext[-4:]}"


def _load_store() -> dict[str, dict[str, Any]]:
    try:
        raw = json.loads(Setting.get_value(_CONNECTORS_OPTION, "{}") or "{}")
        return raw if isinstance(raw, dict) else {}
    except (ValueError, TypeError):
        return {}


def _save_store(store: dict[str, dict[str, Any]]) -> None:
    Setting.set_value(_CONNECTORS_OPTION, json.dumps(store, sort_keys=True), group="connectors", autoload="no")


def save_connector(
    provider: str,
    *,
    api_key: str | None = None,
    model: str = "",
    base_url: str = "",
    enabled: bool = True,
) -> dict[str, Any]:
    slug = (provider or "").strip().lower()
    if slug not in CONNECTOR_PROVIDERS:
        raise ValueError(f"Unknown connector provider '{slug}'.")
    meta = CONNECTOR_PROVIDERS[slug]
    store = _load_store()
    existing = store.get(slug, {})
    enc_key = existing.get("api_key_enc", "")
    if api_key is not None and api_key.strip():
        enc_key = encrypt_secret(api_key.strip())
    record = {
        "provider": slug,
        "api_key_enc": enc_key,
        "model": (model or existing.get("model") or meta["default_model"]).strip()[:120],
        "base_url": (base_url or existing.get("base_url") or meta["default_base_url"]).strip()[:300],
        "enabled": bool(enabled),
    }
    store[slug] = record
    _save_store(store)
    return get_connector(slug, include_secret=False) or {}


def get_connector(provider: str, *, include_secret: bool = False) -> dict[str, Any] | None:
    slug = (provider or "").strip().lower()
    if slug not in CONNECTOR_PROVIDERS:
        return None
    meta = CONNECTOR_PROVIDERS[slug]
    rec = _load_store().get(slug)
    if not rec:
        return {
            "provider": slug,
            "label": meta["label"],
            "configured": False,
            "enabled": False,
            "has_key": False,
            "masked_key": "",
            "model": meta["default_model"],
            "base_url": meta["default_base_url"],
        }
    plain = ""
    if rec.get("api_key_enc"):
        try:
            plain = decrypt_secret(rec["api_key_enc"])
        except ValueError:
            plain = ""
    out = {
        "provider": slug,
        "label": meta["label"],
        "configured": True,
        "enabled": bool(rec.get("enabled", True)),
        "has_key": bool(rec.get("api_key_enc")),
        "masked_key": mask_secret(plain),
        "model": rec.get("model") or meta["default_model"],
        "base_url": rec.get("base_url") or meta["default_base_url"],
    }
    if include_secret:
        out["api_key"] = plain
    return out


def list_connectors() -> list[dict[str, Any]]:
    return [get_connector(slug, include_secret=False) for slug in CONNECTOR_PROVIDERS]


def delete_connector(provider: str) -> bool:
    slug = (provider or "").strip().lower()
    store = _load_store()
    if slug not in store:
        return False
    del store[slug]
    _save_store(store)
    return True


def generate_text(
    prompt: str,
    *,
    provider: str = "openai",
    system: str = "",
    max_tokens: int = 512,
    transport: Callable[[dict[str, Any], dict[str, Any]], str] | None = None,
) -> dict[str, Any]:
    """Provider-agnostic text generation via configured connector or hook."""
    cfg = get_connector(provider, include_secret=True)
    if not cfg or not cfg["configured"] or not cfg["enabled"]:
        raise ValueError(f"Connector '{provider}' is not configured or enabled.")
    req_spec = {
        "provider": cfg["provider"],
        "model": cfg["model"],
        "base_url": cfg["base_url"],
        "prompt": prompt,
        "system": system,
        "max_tokens": max(1, min(8192, int(max_tokens))),
    }
    custom = hooks.apply_filters("ai.generate_text", None, req_spec, cfg)
    if isinstance(custom, str):
        return {"provider": cfg["provider"], "model": cfg["model"], "text": custom}
    if transport is not None:
        text = transport(req_spec, cfg)
        return {"provider": cfg["provider"], "model": cfg["model"], "text": text}

    # Default OpenAI-compatible HTTP call via SSRF-guarded http_client.
    url = cfg["base_url"].rstrip("/") + "/chat/completions"
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
    headers = {"Content-Type": "application/json"}
    if cfg.get("api_key"):
        headers["Authorization"] = f"Bearer {cfg['api_key']}"
    resp = remote_post(url, json_body={"model": cfg["model"], "messages": messages, "max_tokens": req_spec["max_tokens"]}, headers=headers)
    if resp.status >= 400:
        raise ValueError(f"AI provider error ({resp.status}).")
    raw_body = resp.body.decode("utf-8", errors="replace") if isinstance(resp.body, (bytes, bytearray)) else str(resp.body or "")
    body = json.loads(raw_body or "{}")
    text = ((body.get("choices") or [{}])[0].get("message") or {}).get("content", "")
    return {"provider": cfg["provider"], "model": cfg["model"], "text": text}
