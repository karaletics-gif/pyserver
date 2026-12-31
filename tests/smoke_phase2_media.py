"""
tests/smoke_phase2_media.py – End-to-end smoke tests for Phase 2.2:
YYYY/MM upload folders, magic-byte MIME validation, PNG/GIF dimension parsing,
atomic writes, attachment metadata editing, multi-segment serving route w/
traversal guard, grid/list/filter/bulk-delete admin UI, reusable media picker
JSON endpoint, Pillow graceful fallback, and /api/media REST CRUD.

Run: python tests/smoke_phase2_media.py
"""

from __future__ import annotations

import json
import os
import struct
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlencode

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DB_PATH"] = ":memory:"

_TMP_UPLOADS = tempfile.mkdtemp(prefix="pyserver_media_test_")
os.environ["UPLOAD_DIR"] = _TMP_UPLOADS

import app as _app
from blocks.csrf import csrf_token_for
from cms.media.service import (
    MediaError,
    delete_media,
    get_attachment_image,
    get_media,
    get_media_dict,
    list_media,
    pillow_available,
    save_media_upload,
    sniff_dimensions,
    transform_image,
    validate_magic_bytes,
)
from cms.settings.model import Setting
from cms.users.model import User
from core.request import Request
from modules.auth.service import register
from modules.auth.sessions import sessions

PASS = "\033[92m✔\033[0m"
FAIL = "\033[91m✘\033[0m"
_failures: list[str] = []


def check(label: str, cond: bool, detail: str = "") -> None:
    print(f"  {PASS if cond else FAIL}  {label}" + (f"  [{detail}]" if detail else ""))
    if not cond:
        _failures.append(label)


def section(title: str) -> None:
    print(f"\n── {title} {'─' * max(0, 60 - len(title))}")


def req(method: str, path: str, form_pairs=None, headers=None, cookie: str = "", raw_body: bytes | None = None):
    h = dict(headers or {})
    body = b""
    if raw_body is not None:
        body = raw_body
    elif form_pairs is not None:
        body = urlencode(form_pairs, doseq=True).encode()
        h.setdefault("Content-Type", "application/x-www-form-urlencoded")
    if cookie:
        h["Cookie"] = f"pysess={cookie}"
    return _app.logged.dispatch(Request(method, path, h, body))


# Minimal valid 32x24 PNG header bytes & 16x12 GIF header bytes
VALID_PNG = b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">IIBBBBB", 32, 24, 8, 2, 0, 0, 0) + b"\x00\x00\x00\x00"
VALID_GIF = b"GIF89a" + struct.pack("<HH", 16, 12) + b"\x00\x00\x00"
VALID_PDF = b"%PDF-1.4\n%test\n"

admin = User.objects.get(email="alice@example.com")
editor = User.objects.get(email="bob@example.com")
contrib = register("Con Media", "con.media@example.com", "ConMedia-Strong-2026!", role="contributor", username="conmedia")
a_tok = sessions.create(user_id=admin.id, email=admin.email, role=admin.role, name=admin.name)
e_tok = sessions.create(user_id=editor.id, email=editor.email, role=editor.role, name=editor.name)
c_tok = sessions.create(user_id=contrib.id, email=contrib.email, role=contrib.role, name=contrib.name)
e_csrf = csrf_token_for(Request("GET", "/", {"Cookie": f"pysess={e_tok}"}))

# ── 1. Magic-Byte Validation & Dimension Parsing ──────────────────────────────
section("1. Magic-byte validation & dimension parsing")
check("accepts valid PNG/GIF/PDF headers",
      validate_magic_bytes("png", VALID_PNG)
      and validate_magic_bytes("gif", VALID_GIF)
      and validate_magic_bytes("pdf", VALID_PDF))
check("rejects spoofed .png containing HTML/script",
      not validate_magic_bytes("png", b"<html><script>alert(1)</script></html>"))
check("rejects .svg extension", not validate_magic_bytes("svg", b"<svg></svg>"))
check("rejects binary null bytes in .txt", not validate_magic_bytes("txt", b"hi\x00there"))
check("parses PNG dimensions 32x24", sniff_dimensions("png", VALID_PNG) == (32, 24))
check("parses GIF dimensions 16x12", sniff_dimensions("gif", VALID_GIF) == (16, 12))

# ── 2. YYYY/MM Storage, Metadata & Serving Route ──────────────────────────────
section("2. YYYY/MM storage, metadata & safe serving")
Setting.set_value("uploads_use_yearmonth_folders", "1")
img = save_media_upload(
    "Hero Shot.png", VALID_PNG, author_id=editor.id,
    title="Hero Shot", alt_text="Sunny banner", caption="Cap text", description="Desc text",
)
info = get_media_dict(img)
check("stored inside YYYY/MM subfolder", len(info["file"].split("/")) == 3 and info["file"].endswith(".png"), info["file"])
check("dimensions & alt metadata saved",
      info["width"] == 32 and info["height"] == 24 and info["alt_text"] == "Sunny banner")
check("file physically exists in temp upload dir", (Path(_TMP_UPLOADS) / info["file"]).is_file())

r_serve = req("GET", info["url"])
check("GET nested upload serves PNG with nosniff",
      r_serve.status == 200
      and r_serve.content_type == "image/png"
      and r_serve.headers.get("X-Content-Type-Options") == "nosniff")
check("path traversal blocked on upload route (404)",
      req("GET", "/py-content/uploads/../../app.py").status == 404)

html_img = get_attachment_image(img.id, css_class="hero-img")
check("get_attachment_image outputs alt, dims, loading=lazy",
      'alt="Sunny banner"' in html_img and 'width="32"' in html_img and 'height="24"' in html_img and 'loading="lazy"' in html_img)

spoof_blocked = False
try:
    save_media_upload("evil.png", b"<script>alert(1)</script>", author_id=editor.id)
except MediaError:
    spoof_blocked = True
check("save_media_upload rejects spoofed PNG bytes", spoof_blocked)

if not pillow_available():
    no_pil_err = False
    try:
        transform_image(img.id, "rotate_left")
    except MediaError as exc:
        no_pil_err = "Pillow" in str(exc)
    check("transform_image fails gracefully without Pillow", no_pil_err)

# ── 3. Admin Library UI, Edit Screen, Filter, Bulk Delete & Picker ────────────
section("3. Admin Media UI, edit screen & picker modal")
pdf = save_media_upload("Report.pdf", VALID_PDF, author_id=editor.id, title="Annual Report")
txt = save_media_upload("Notes.txt", b"Plain meeting notes", author_id=editor.id, title="Notes")

r_grid = req("GET", "/py-admin/upload.py", cookie=e_tok)
r_list = req("GET", "/py-admin/upload.py?mode=list&type=image/", cookie=e_tok)
check("grid view loads all files", r_grid.status == 200 and "Hero Shot" in r_grid.body and "Annual Report" in r_grid.body)
check("list view filters by type=image/", r_list.status == 200 and "Hero Shot" in r_list.body and "Annual Report" not in r_list.body)

r_edit = req("GET", f"/py-admin/upload.py?item={img.id}", cookie=e_tok)
check("attachment edit screen loads (200)",
      r_edit.status == 200 and "Sunny banner" in r_edit.body and "32×24px" in r_edit.body)
req("POST", "/py-admin/upload.py", form_pairs=[
    ("action", "save_meta"), ("id", str(img.id)),
    ("title", "Updated Hero"), ("alt_text", "New alt"),
    ("caption", "New cap"), ("description", "New desc"), ("_csrf", e_csrf),
], cookie=e_tok)
fresh_info = get_media_dict(get_media(img.id))
check("metadata updated via admin edit screen",
      fresh_info["alt_text"] == "New alt" and fresh_info["caption"] == "New cap")

r_pick = req("GET", "/py-admin/media-picker.json?type=image/", cookie=e_tok)
pick_d = json.loads(r_pick.body)["data"]
check("media-picker.json returns images for picker modal",
      r_pick.status == 200 and len(pick_d) == 1 and pick_d[0]["alt_text"] == "New alt")
check("contributor blocked from media-picker.json (403)",
      req("GET", "/py-admin/media-picker.json", cookie=c_tok).status == 403)
check("editor forms include media picker button",
      "py-open-media-picker" in req("GET", "/posts/new", cookie=e_tok).body
      and "py-open-media-picker" in req("GET", "/py-admin/post-new.py?post_type=page", cookie=e_tok).body)

req("POST", "/py-admin/upload.py", form_pairs=[
    ("action", "bulk_delete"), ("media_ids", f"{pdf.id},{txt.id}"), ("_csrf", e_csrf),
], cookie=e_tok)
_, rem_total = list_media()
check("bulk delete removes selected files", rem_total == 1)

# ── 4. REST API /api/media ────────────────────────────────────────────────────
section("4. REST API /api/media")
check("contributor POST /api/media -> 403",
      req("POST", "/api/media",
          headers={"X-Session-Token": c_tok, "Content-Disposition": 'attachment; filename="x.gif"'},
          raw_body=VALID_GIF).status == 403)

r_api_up = req("POST", "/api/media",
               headers={"X-Session-Token": e_tok, "Content-Disposition": 'attachment; filename="tiny.gif"'},
               raw_body=VALID_GIF)
api_m = json.loads(r_api_up.body)["data"]
check("POST /api/media raw binary upload -> 201",
      r_api_up.status == 201 and api_m["width"] == 16 and api_m["height"] == 12)
check("GET /api/media lists attachments",
      req("GET", "/api/media").status == 200 and json.loads(req("GET", "/api/media").body)["total"] == 2)
r_api_patch = req("PATCH", f"/api/media/{api_m['id']}",
                  headers={"X-Session-Token": e_tok, "Content-Type": "application/json"},
                  raw_body=json.dumps({"alt_text": "Tiny GIF alt", "title": "Tiny GIF"}).encode())
check("PATCH /api/media/<id> updates metadata",
      r_api_patch.status == 200 and json.loads(r_api_patch.body)["data"]["alt_text"] == "Tiny GIF alt")
check("DELETE /api/media/<id> removes record & disk file",
      req("DELETE", f"/api/media/{api_m['id']}", headers={"X-Session-Token": e_tok}).status == 200
      and not (Path(_TMP_UPLOADS) / api_m["file"]).exists())

delete_media(img.id)
check("delete_media removes image file from disk", not (Path(_TMP_UPLOADS) / info["file"]).exists())

# Clean up temp dir
import shutil
shutil.rmtree(_TMP_UPLOADS, ignore_errors=True)

# ── Summary ───────────────────────────────────────────────────────────────────
print()
if _failures:
    print(f"\033[91m  {len(_failures)} smoke check(s) FAILED:\033[0m")
    for name in _failures:
        print(f"    • {name}")
    sys.exit(1)
print("\033[92m  All Phase 2.2 smoke checks passed.\033[0m\n")
