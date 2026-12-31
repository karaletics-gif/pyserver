"""
database/meta.py – unified Metadata API for post, user, comment, and term meta.

Matches WordPress's add_metadata / get_metadata / update_metadata / delete_metadata
pattern across py_postmeta, py_usermeta, py_commentmeta, and py_termmeta.
"""

from __future__ import annotations

import json
from typing import Any

from database.orm import QuerySet
from database.py_schema import CommentMeta, PostMeta, TermMeta, UserMeta

_META_MAP = {
    "post":    (PostMeta,    "post_id"),
    "user":    (UserMeta,    "user_id"),
    "comment": (CommentMeta, "comment_id"),
    "term":    (TermMeta,    "term_id"),
}


def _resolve(meta_type: str):
    entry = _META_MAP.get(meta_type)
    if not entry:
        raise ValueError(f"Unknown meta_type {meta_type!r}. Valid: {sorted(_META_MAP)}")
    return entry


def _serialize(value: Any) -> str:
    if isinstance(value, str):
        return value
    return json.dumps(value)


def get_meta(meta_type: str, object_id: int, key: str | None = None,
             single: bool = True, default: Any = None) -> Any:
    """Retrieve metadata value(s) for an object."""
    model, fk = _resolve(meta_type)
    qs = QuerySet(model).filter(**{fk: object_id})
    if key is None:
        result: dict[str, list[str | None]] = {}
        for row in qs.all():
            result.setdefault(row.meta_key, []).append(row.meta_value)
        return result
    rows = qs.filter(meta_key=key).order_by("id").all()
    if not rows:
        return default if single else []
    if single:
        return rows[0].meta_value
    return [row.meta_value for row in rows]


def add_meta(meta_type: str, object_id: int, key: str, value: Any,
             unique: bool = False):
    """Add a metadata row (or skip if unique=True and key already exists)."""
    model, fk = _resolve(meta_type)
    if unique and QuerySet(model).filter(**{fk: object_id, "meta_key": key}).exists():
        return None
    return model.objects.create(
        **{fk: object_id, "meta_key": key, "meta_value": _serialize(value)}
    )


def update_meta(meta_type: str, object_id: int, key: str, value: Any):
    """Update the first matching metadata row, or create it if absent."""
    model, fk = _resolve(meta_type)
    serialized = _serialize(value)
    row = QuerySet(model).filter(**{fk: object_id, "meta_key": key}).order_by("id").first()
    if row is None:
        return model.objects.create(**{fk: object_id, "meta_key": key, "meta_value": serialized})
    row.meta_value = serialized
    row.save()
    return row


def delete_meta(meta_type: str, object_id: int, key: str | None = None) -> int:
    """Delete metadata for an object (optionally scoped to one key). Returns deleted count."""
    model, fk = _resolve(meta_type)
    qs = QuerySet(model).filter(**{fk: object_id})
    if key is not None:
        qs = qs.filter(meta_key=key)
    return qs.delete()
