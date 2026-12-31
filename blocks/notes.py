"""
blocks/notes.py – Editorial Notes & Emoji Reactions (WP 6.9–7.2).

Stores private collaborative review notes per post inside `py_postmeta._editorial_notes`
so notes never leak onto public templates or require extra DB tables.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any

from database.meta import get_meta, update_meta

_META_KEY = "_editorial_notes"


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def list_notes(post_id: int) -> list[dict[str, Any]]:
    raw = get_meta("post", int(post_id), _META_KEY) or "[]"
    try:
        data = json.loads(raw)
        return data if isinstance(data, list) else []
    except (ValueError, TypeError):
        return []


def _save_notes(post_id: int, notes: list[dict[str, Any]]) -> None:
    update_meta("post", int(post_id), _META_KEY, json.dumps(notes))


def add_note(post_id: int, author_id: int, text: str, *, block_id: str = "") -> dict[str, Any]:
    body = (text or "").strip()[:2000]
    if not body:
        raise ValueError("Note text is required.")
    notes = list_notes(post_id)
    note = {
        "id": uuid.uuid4().hex[:12],
        "author_id": int(author_id),
        "block_id": str(block_id or "")[:64],
        "text": body,
        "resolved": False,
        "reactions": {},
        "created_at": _utc_now(),
    }
    notes.append(note)
    _save_notes(post_id, notes)
    return note


def resolve_note(post_id: int, note_id: str, resolved: bool = True) -> dict[str, Any] | None:
    notes = list_notes(post_id)
    for n in notes:
        if n.get("id") == note_id:
            n["resolved"] = bool(resolved)
            _save_notes(post_id, notes)
            return n
    return None


def toggle_reaction(post_id: int, note_id: str, emoji: str, user_id: int) -> dict[str, Any] | None:
    em = (emoji or "").strip()[:16]
    if not em:
        raise ValueError("Emoji is required.")
    notes = list_notes(post_id)
    uid = int(user_id)
    for n in notes:
        if n.get("id") == note_id:
            reactions = n.setdefault("reactions", {})
            users = list(reactions.get(em, []))
            if uid in users:
                users.remove(uid)
            else:
                users.append(uid)
            if users:
                reactions[em] = users
            else:
                reactions.pop(em, None)
            _save_notes(post_id, notes)
            return n
    return None


def delete_note(post_id: int, note_id: str) -> bool:
    notes = list_notes(post_id)
    new_notes = [n for n in notes if n.get("id") != note_id]
    if len(new_notes) == len(notes):
        return False
    _save_notes(post_id, new_notes)
    return True
