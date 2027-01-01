"""
scripts/mcp_server.py – Standalone MCP JSON-RPC 2.0 stdio transport server
exposing PyServer's Abilities API (`blocks/abilities.py`).

Usage:
  python scripts/mcp_server.py

Optional env:
  MCP_USER_EMAIL  Bind tool calls to a specific DB user (default: anonymous/fail-closed).
"""

from __future__ import annotations

import json
import os
import sys
from typing import Any

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from blocks.abilities import AbilityError, ability_registry, execute_ability  # noqa: E402

PROTOCOL_VERSION = "2024-11-05"


def _err(req_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def _ok(req_id: Any, result: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def handle_jsonrpc_message(msg: dict[str, Any], *, user=None) -> dict[str, Any] | None:
    """Process one JSON-RPC 2.0 message; return None for notifications."""
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
        return _err(msg.get("id") if isinstance(msg, dict) else None, -32600, "Invalid Request")
    method = msg.get("method")
    req_id = msg.get("id")
    params = msg.get("params") if isinstance(msg.get("params"), dict) else {}

    # Notifications omit `id` and expect no reply.
    if "id" not in msg:
        return None

    if method == "initialize":
        return _ok(req_id, {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "pyserver-mcp", "version": "1.0.0"},
        })
    if method == "ping":
        return _ok(req_id, {})
    if method == "tools/list":
        return _ok(req_id, {"tools": ability_registry.export_mcp_tools()})
    if method == "tools/call":
        tool_name = str(params.get("name") or "").strip()
        arguments = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
        ability_name = tool_name.replace("__", "/", 1)
        try:
            res = execute_ability(ability_name, arguments, user=user)
            return _ok(req_id, {
                "content": [{"type": "text", "text": json.dumps(res, default=str)}],
                "isError": False,
            })
        except AbilityError as exc:
            return _ok(req_id, {
                "content": [{"type": "text", "text": f"{exc.code}: {exc}"}],
                "isError": True,
            })
    return _err(req_id, -32601, f"Method not found: {method}")


def _resolve_actor():
    email = (os.environ.get("MCP_USER_EMAIL") or "").strip().lower()
    if not email:
        return None
    from cms.users.model import User
    from database.orm import QuerySet
    return QuerySet(User).filter(email=email, active=1).first()


def main() -> int:
    # Ensure DB schema & app abilities are bootstrapped cleanly.
    import database.init_db  # noqa: F401
    actor = _resolve_actor()
    for line in sys.stdin:
        raw = line.strip()
        if not raw:
            continue
        try:
            msg = json.loads(raw)
        except ValueError:
            sys.stdout.write(json.dumps(_err(None, -32700, "Parse error")) + "\n")
            sys.stdout.flush()
            continue
        reply = handle_jsonrpc_message(msg, user=actor)
        if reply is not None:
            sys.stdout.write(json.dumps(reply) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
