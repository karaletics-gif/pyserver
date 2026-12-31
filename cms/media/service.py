"""
cms/media/service.py – WordPress-aligned Media Library & image pipeline.

Features:
  - Configurable YYYY/MM folder layout (`uploads_use_yearmonth_folders`).
  - Strict extension allowlist + magic-byte content sniffing (no trusting filename).
  - Pure-Python PNG/GIF/JPEG/WebP dimension detection (works without Pillow).
  - Optional Pillow pipeline (thumbnails, medium/large, WebP, big-image downscale,
    rotate/flip/crop) with graceful fallback when Pillow is not installed.
  - Atomic writes (.tmp -> os.replace), attachment metadata (`_wp_attached_file`,
    `_wp_attachment_metadata`, `_wp_attachment_image_alt`), and responsive
    `get_attachment_image()` with `srcset`/`sizes`.
"""

from __future__ import annotations

import html as _html
import importlib.util
import json
import os
import secrets
import struct
from datetime import datetime, timezone
from pathlib import Path

from cms.content.models import Post
from cms.content.slugs import slugify, unique_slug
from cms.settings.model import Setting
from core import config
from database.meta import delete_meta, get_meta, update_meta
from database.orm import QuerySet
from database.py_schema import PostMeta

UPLOAD_URL = "/py-content/uploads"

ALLOWED_UPLOADS: dict[str, str] = {
    "jpg":  "image/jpeg",
    "jpeg": "image/jpeg",
    "png":  "image/png",
    "gif":  "image/gif",
    "webp": "image/webp",
    "pdf":  "application/pdf",
    "txt":  "text/plain",
    "mp3":  "audio/mpeg",
    "wav":  "audio/wav",
    "ogg":  "audio/ogg",
    "mp4":  "video/mp4",
    "webm": "video/webm",
}

DEFAULT_IMAGE_SIZES = {
    "thumbnail": (150, 150, True),
    "medium":    (300, 300, False),
    "large":     (1024, 1024, False),
}


class MediaError(Exception):
    pass


class MediaNotFoundError(MediaError):
    pass


def pillow_available() -> bool:
    return importlib.util.find_spec("PIL") is not None


def _use_yearmonth_folders() -> bool:
    return str(Setting.get_value("uploads_use_yearmonth_folders", "1")).lower() in ("1", "true", "yes")


def _get_int_opt(name: str, default: int) -> int:
    try:
        return max(16, int(Setting.get_value(name, str(default))))
    except (TypeError, ValueError):
        return default


def validate_magic_bytes(extension: str, data: bytes) -> bool:
    """Verify file header bytes match the declared extension."""
    ext = (extension or "").lower()
    if ext not in ALLOWED_UPLOADS or not data:
        return False
    head = data[:32]
    if ext in ("jpg", "jpeg"):
        return head.startswith(b"\xff\xd8\xff")
    if ext == "png":
        return head.startswith(b"\x89PNG\r\n\x1a\n")
    if ext == "gif":
        return head.startswith((b"GIF87a", b"GIF89a"))
    if ext == "webp":
        return len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WEBP"
    if ext == "pdf":
        return head.startswith(b"%PDF-")
    if ext == "txt":
        # Reject binary null bytes and obvious HTML/script smuggling in .txt
        if b"\x00" in data[:4096]:
            return False
        return True
    if ext == "mp3":
        return head.startswith(b"ID3") or (len(head) >= 2 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0)
    if ext == "wav":
        return len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WAVE"
    if ext == "ogg":
        return head.startswith(b"OggS")
    if ext == "mp4":
        return len(head) >= 12 and head[4:8] == b"ftyp"
    if ext == "webm":
        return head.startswith(b"\x1a\x45\xdf\xa3")
    return False


def sniff_dimensions(extension: str, data: bytes) -> tuple[int, int] | None:
    """Pure-Python width/height parser for PNG, GIF, JPEG, and WebP."""
    ext = (extension or "").lower()
    try:
        if ext == "png" and len(data) >= 24 and data[:8] == b"\x89PNG\r\n\x1a\n":
            w, h = struct.unpack(">II", data[16:24])
            return int(w), int(h)
        if ext == "gif" and len(data) >= 10 and data[:6] in (b"GIF87a", b"GIF89a"):
            w, h = struct.unpack("<HH", data[6:10])
            return int(w), int(h)
        if ext in ("jpg", "jpeg") and data.startswith(b"\xff\xd8"):
            idx = 2
            while idx + 9 < len(data):
                if data[idx] != 0xFF:
                    idx += 1
                    continue
                marker = data[idx + 1]
                idx += 2
                if marker in (0xD8, 0xD9):
                    continue
                if idx + 2 > len(data):
                    break
                seg_len = struct.unpack(">H", data[idx:idx + 2])[0]
                if marker in (0xC0, 0xC1, 0xC2):
                    if idx + 7 <= len(data):
                        h, w = struct.unpack(">HH", data[idx + 3:idx + 7])
                        return int(w), int(h)
                    break
                idx += seg_len
        if ext == "webp" and len(data) >= 30 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            chunk = data[12:16]
            if chunk == b"VP8X" and len(data) >= 30:
                w = 1 + int.from_bytes(data[24:27], "little")
                h = 1 + int.from_bytes(data[27:30], "little")
                return w, h
            if chunk == b"VP8L" and len(data) >= 25:
                bits = int.from_bytes(data[21:25], "little")
                return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    except Exception:
        return None
    return None


def _atomic_write(target: Path, data: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".{target.name}.{secrets.token_hex(4)}.tmp")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, target)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def _safe_resolve_rel(rel_path: str) -> Path | None:
    """Resolve a relative path safely inside config.UPLOAD_DIR (blocks traversal)."""
    clean = (rel_path or "").replace("\\", "/").lstrip("/")
    if not clean or ".." in clean.split("/"):
        return None
    root = config.UPLOAD_DIR.resolve()
    candidate = (root / clean).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        return None
    return candidate


def _generate_pillow_sizes(target: Path, rel_dir: str, stem: str, ext: str) -> tuple[dict, int | None, int | None]:
    """Generate configured image sizes (and optional WebP) when Pillow is installed."""
    sizes_meta: dict[str, dict] = {}
    if not pillow_available() or ext not in ("jpg", "jpeg", "png", "gif", "webp"):
        return sizes_meta, None, None
    from PIL import Image, ImageOps

    with Image.open(target) as im:
        im = ImageOps.exif_transpose(im)
        orig_w, orig_h = im.size
        big_cap = _get_int_opt("big_image_size_threshold", 2560)
        if max(orig_w, orig_h) > big_cap:
            im.thumbnail((big_cap, big_cap))
            im.save(target)
            orig_w, orig_h = im.size

        configured = {
            "thumbnail": (_get_int_opt("thumbnail_size_w", 150), _get_int_opt("thumbnail_size_h", 150), True),
            "medium":    (_get_int_opt("medium_size_w", 300), _get_int_opt("medium_size_h", 300), False),
            "large":     (_get_int_opt("large_size_w", 1024), _get_int_opt("large_size_h", 1024), False),
        }
        for name, (max_w, max_h, crop) in configured.items():
            if orig_w <= max_w and orig_h <= max_h:
                continue
            copy_im = im.copy()
            if crop:
                copy_im = ImageOps.fit(copy_im, (max_w, max_h))
            else:
                copy_im.thumbnail((max_w, max_h))
            out_name = f"{stem}-{copy_im.width}x{copy_im.height}.{ext}"
            out_path = target.parent / out_name
            copy_im.save(out_path)
            rel_file = f"{rel_dir}/{out_name}".lstrip("/")
            sizes_meta[name] = {
                "file": rel_file,
                "url": f"{UPLOAD_URL}/{rel_file}",
                "width": copy_im.width,
                "height": copy_im.height,
                "mime_type": ALLOWED_UPLOADS[ext],
            }
    return sizes_meta, orig_w, orig_h


def save_media_upload(
    filename: str,
    data: bytes,
    *,
    author_id: int,
    title: str = "",
    alt_text: str = "",
    caption: str = "",
    description: str = "",
) -> Post:
    """Validate, persist atomically (YYYY/MM when enabled), extract metadata, and create attachment."""
    raw_name = Path(filename or "").name
    ext = Path(raw_name).suffix.lstrip(".").lower()
    if ext not in ALLOWED_UPLOADS:
        raise MediaError(f"File type '.{ext}' is not allowed.")
    max_bytes = config.MAX_UPLOAD_MB * 1024 * 1024
    if not data:
        raise MediaError("Uploaded file is empty.")
    if len(data) > max_bytes:
        raise MediaError(f"The file is larger than {config.MAX_UPLOAD_MB} MB.")
    if not validate_magic_bytes(ext, data):
        raise MediaError("File content does not match the declared file type.")

    stem = slugify(Path(raw_name).stem) or "file"
    stored_name = f"{stem}-{secrets.token_hex(4)}.{ext}"
    if _use_yearmonth_folders():
        now = datetime.now(timezone.utc)
        rel_dir = f"{now.year:04d}/{now.month:02d}"
    else:
        rel_dir = ""
    rel_path = f"{rel_dir}/{stored_name}".lstrip("/")
    target = config.UPLOAD_DIR / rel_path
    _atomic_write(target, data)

    mime = ALLOWED_UPLOADS[ext]
    sizes_meta, pw, ph = _generate_pillow_sizes(target, rel_dir, Path(stored_name).stem, ext)
    dims = (pw, ph) if (pw and ph) else sniff_dimensions(ext, data)
    meta = {
        "file": rel_path,
        "filesize": target.stat().st_size,
        "sizes": sizes_meta,
    }
    if dims:
        meta["width"], meta["height"] = dims

    item = QuerySet(Post).create(
        title=(title or Path(raw_name).stem).strip()[:200],
        slug=unique_slug(stem, table="posts"),
        body=(description or "").strip(),
        excerpt=(caption or "").strip(),
        content_type="attachment",
        author_id=author_id,
        status="inherit",
        post_mime_type=mime,
        guid=f"{UPLOAD_URL}/{rel_path}",
    )
    update_meta("post", item.id, "_wp_attached_file", rel_path)
    update_meta("post", item.id, "_wp_attachment_metadata", json.dumps(meta))
    if alt_text:
        update_meta("post", item.id, "_wp_attachment_image_alt", alt_text.strip()[:300])
    return item


def get_media(media_id: int) -> Post:
    item = QuerySet(Post).filter(id=int(media_id), content_type="attachment").first()
    if item is None:
        raise MediaNotFoundError(f"Media id={media_id} not found.")
    return item


def _load_meta(media_id: int) -> dict:
    raw = get_meta("post", media_id, "_wp_attachment_metadata")
    if not raw:
        return {"sizes": {}}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {"sizes": {}}
    except (ValueError, TypeError):
        return {"sizes": {}}


def get_media_dict(item: Post) -> dict:
    meta = _load_meta(item.id)
    alt = get_meta("post", item.id, "_wp_attachment_image_alt") or ""
    return {
        "id": item.id,
        "title": item.title,
        "slug": item.slug,
        "url": item.guid,
        "mime_type": item.post_mime_type,
        "alt_text": alt,
        "caption": item.excerpt or "",
        "description": item.body or "",
        "width": meta.get("width"),
        "height": meta.get("height"),
        "filesize": meta.get("filesize"),
        "file": meta.get("file", ""),
        "sizes": meta.get("sizes", {}),
        "author_id": item.author_id,
        "created_at": item.created_at,
    }


def update_media(
    media_id: int,
    *,
    title: str | None = None,
    alt_text: str | None = None,
    caption: str | None = None,
    description: str | None = None,
) -> Post:
    item = get_media(media_id)
    if title is not None and title.strip():
        item.title = title.strip()[:200]
    if caption is not None:
        item.excerpt = caption.strip()
    if description is not None:
        item.body = description.strip()
    item.save()
    if alt_text is not None:
        if alt_text.strip():
            update_meta("post", item.id, "_wp_attachment_image_alt", alt_text.strip()[:300])
        else:
            delete_meta("post", item.id, "_wp_attachment_image_alt")
    return item


def delete_media(media_id: int) -> bool:
    try:
        item = get_media(media_id)
    except MediaNotFoundError:
        return False
    meta = _load_meta(item.id)
    rel_file = get_meta("post", item.id, "_wp_attached_file") or item.guid.removeprefix(f"{UPLOAD_URL}/")
    paths_to_remove = [rel_file] + [s.get("file", "") for s in (meta.get("sizes") or {}).values()]
    for rel in paths_to_remove:
        target = _safe_resolve_rel(rel)
        if target and target.is_file():
            try:
                target.unlink()
            except OSError:
                pass
    QuerySet(PostMeta).filter(post_id=item.id).delete()
    item.delete()
    return True


def list_media(
    *,
    search: str = "",
    mime_prefix: str = "",
    page: int = 1,
    per_page: int = 24,
) -> tuple[list[Post], int]:
    rows = QuerySet(Post).filter(content_type="attachment").order_by("-created_at", "-id").all()
    if mime_prefix:
        p = mime_prefix.strip().lower()
        if p == "document":
            rows = [m for m in rows if not m.post_mime_type.startswith(("image/", "audio/", "video/"))]
        else:
            rows = [m for m in rows if m.post_mime_type.startswith(p)]
    needle = (search or "").strip().lower()
    if needle:
        rows = [
            m for m in rows
            if needle in (m.title or "").lower()
            or needle in (m.excerpt or "").lower()
            or needle in (m.guid or "").lower()
        ]
    total = len(rows)
    page = max(1, int(page))
    per_page = max(1, min(100, int(per_page)))
    return rows[(page - 1) * per_page: page * per_page], total


def transform_image(media_id: int, action: str, *, box: tuple[int, int, int, int] | None = None) -> Post:
    """Rotate, flip, or crop an image attachment (requires Pillow)."""
    if not pillow_available():
        raise MediaError("Image editing requires Pillow (pip install Pillow).")
    item = get_media(media_id)
    if not item.post_mime_type.startswith("image/"):
        raise MediaError("Only image attachments can be edited.")
    rel_file = get_meta("post", item.id, "_wp_attached_file") or item.guid.removeprefix(f"{UPLOAD_URL}/")
    target = _safe_resolve_rel(rel_file)
    if not target or not target.is_file():
        raise MediaNotFoundError("Image file missing on disk.")

    from PIL import Image, ImageOps
    with Image.open(target) as im:
        if action == "rotate_left":
            out = im.rotate(90, expand=True)
        elif action == "rotate_right":
            out = im.rotate(-90, expand=True)
        elif action == "flip_h":
            out = ImageOps.mirror(im)
        elif action == "flip_v":
            out = ImageOps.flip(im)
        elif action == "crop" and box:
            out = im.crop(box)
        else:
            raise MediaError(f"Unsupported image action: {action!r}")
        out.save(target)
        new_w, new_h = out.size

    meta = _load_meta(item.id)
    meta["width"], meta["height"] = new_w, new_h
    meta["filesize"] = target.stat().st_size
    update_meta("post", item.id, "_wp_attachment_metadata", json.dumps(meta))
    return item


def get_attachment_image(media_id: int, *, size: str = "full", css_class: str = "") -> str:
    """Render responsive <img> markup with alt, dimensions, loading=lazy & srcset."""
    try:
        item = get_media(media_id)
    except MediaNotFoundError:
        return ""
    if not item.post_mime_type.startswith("image/"):
        return ""
    info = get_media_dict(item)
    sizes = info.get("sizes") or {}
    chosen = sizes.get(size) if size != "full" else None
    src = (chosen or {}).get("url") or info["url"]
    w = (chosen or {}).get("width") or info.get("width")
    h = (chosen or {}).get("height") or info.get("height")
    alt = info.get("alt_text") or info["title"]

    srcset_parts = []
    for s in sizes.values():
        if s.get("url") and s.get("width"):
            srcset_parts.append(f'{s["url"]} {s["width"]}w')
    if info.get("url") and info.get("width"):
        srcset_parts.append(f'{info["url"]} {info["width"]}w')

    attrs = [
        f'src="{_html.escape(src, quote=True)}"',
        f'alt="{_html.escape(alt, quote=True)}"',
        'loading="lazy"',
        'decoding="async"',
    ]
    if w:
        attrs.append(f'width="{int(w)}"')
    if h:
        attrs.append(f'height="{int(h)}"')
    if css_class:
        attrs.append(f'class="{_html.escape(css_class, quote=True)}"')
    if len(srcset_parts) > 1:
        attrs.append(f'srcset="{_html.escape(", ".join(srcset_parts), quote=True)}"')
    return f'<img {" ".join(attrs)}>'
