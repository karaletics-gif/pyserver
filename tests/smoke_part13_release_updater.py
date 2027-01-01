"""
tests/smoke_part13_release_updater.py – Acceptance tests for Part 13:
  - RFC 8032 Ed25519 official test vectors, key rotation & revocation
  - Three-layer path & DB table ownership policy enforcement
  - Signed release builder (scripts/build_release.py) Layer-1-only packaging
  - Full staged Core update preserving Layer 2 (plugins/mu-plugins/themes/child/dropins)
    and Layer 3 (custom/uploads/instance/.env/DB records/custom & plugin tables)
  - Rejections: bad signature, unknown/revoked/expired key, wrong product, checksum mismatch,
    path traversal, symlinks, non-core path in Core zip, untrusted URL/SSRF, incompatible Python/DB
  - Concurrent UpdateLock safety (preserves existing lockfile)
  - Automatic rollback on post-update health failure & SQLite migration failure (DB + files)
  - Manual rollback via rollback_core_update()
  - Independent extension update + rollback
  - Update history (py_update_history), audit redaction, rate-limited update check
  - Admin-only /py-admin/update-core.py access control (401/403 vs 200)

Run: python tests/smoke_part13_release_updater.py
"""

from __future__ import annotations

import io
import json
import os
import sqlite3
import sys
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DB_PATH"] = ":memory:"

import app as _app
from blocks.audit import list_events
from blocks.release_signing import (
    SignatureVerificationError,
    TrustedKeyring,
    generate_keypair,
    public_key_from_seed,
    sign_bytes,
    sign_manifest,
    verify_manifest_signature,
    verify_signature,
)
from blocks.updater import (
    UpdateError,
    UpdateLockError,
    apply_extension_update,
    check_for_core_updates,
    compute_sha256,
    list_backups,
    list_update_history,
    rollback_core_update,
    stage_and_apply_core_update,
    update_lock,
    validate_release_url,
)
from cms.content.service import create_post
from cms.users.model import User
from core.release import (
    classify_path,
    classify_table,
    core_may_drop_table,
    register_table_owner,
)
from core.request import Request
from database.init_db import init_db
from database.orm import QuerySet, get_connection, pool
from modules.auth.sessions import sessions
from scripts.build_release import build_release

PASS = "\033[92m✔\033[0m"
FAIL = "\033[91m✘\033[0m"
_failures: list[str] = []


def check(label: str, cond: bool, detail: str = "") -> None:
    print(f"  {PASS if cond else FAIL}  {label}" + (f"  [{detail}]" if detail else ""))
    if not cond:
        _failures.append(label)


def section(title: str) -> None:
    print(f"\n── {title} {'─' * max(0, 60 - len(title))}")


def _make_zip(files: dict[str, bytes], *, symlink_name: str = "") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, content in files.items():
            zf.writestr(name, content)
        if symlink_name:
            zi = zipfile.ZipInfo(symlink_name)
            zi.external_attr = (0o120777 << 16)
            zf.writestr(zi, b"/etc/passwd")
    return buf.getvalue()


def _core_manifest(zip_bytes: bytes, seed: bytes, *, key_id: str = "k1", version: str = "1.1.0", **overrides) -> dict:
    m = {
        "product": "pyserver",
        "version": version,
        "channel": "stable",
        "download_url": f"https://github.com/karaletics-gif/pyserver/releases/download/v{version}/pyserver-{version}-core.zip",
        "sha256": compute_sha256(zip_bytes),
        "python_requires": ">=3.11,<3.20",
        "db_requires": {"sqlite": ">=3.35", "mysql": ">=8.0"},
        "min_pyserver_version": "1.0.0",
        "migrations": [],
        "breaking_changes": [],
        "security_update": False,
        "release_notes": "Test release",
        "published_at": "2027-01-01T00:00:00Z",
    }
    m.update(overrides)
    return sign_manifest(m, seed, key_id=key_id)


def _seed_install(root: Path) -> None:
    for rel, content in {
        "app.py": "# core v1.0.0\n",
        "core/config.py": "# core config v1.0.0\n",
        "plugins/acme/plugin.py": "PLUGIN_NAME = 'Acme'\nPLUGIN_VERSION = '1.0.0'\n",
        "mu-plugins/must.py": "# must-use plugin\n",
        "themes/default/index.html": "<html>default</html>",
        "themes/minimal/index.html": "<html>minimal</html>",
        "themes/my-child/style.css": "/* child theme */",
        "dropins/object-cache.py": "# custom redis drop-in\n",
        "custom/my_module.py": "CUSTOM_VALUE = 42\n",
        "uploads/2027/01/photo.png": "fakepng",
        "instance/pyserver.json": '{"site":"live"}',
        ".env": "SECRET_KEY=supersecretvalue12345\n",
    }.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")


# ── 1. RFC 8032 Ed25519 Test Vectors & Keyring Rotation ───────────────────────
section("1. RFC 8032 Ed25519 vectors & keyring rotation")
vectors = [
    (
        "9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60",
        "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a",
        b"",
        "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b",
    ),
    (
        "4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb",
        "3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c",
        b"\x72",
        "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00",
    ),
    (
        "c5aa8df43f9f837bedb7442f31dcb7b166d38535076f094b85ce3a2e0b4458f7",
        "fc51cd8e6218a1a38da47ed00230f0580816ed13ba3303ac5deb911548908025",
        b"\xaf\x82",
        "6291d657deec24024827e69c3abe01a30ce548a284743a445e3680d7db5ac3ac18ff9b538d16f290ae67f760984dc6594a7c15e9716ed28dc027beceea1ec40a",
    ),
]
vec_ok = True
for sk_h, pk_h, msg, sig_h in vectors:
    sk = bytes.fromhex(sk_h)
    pk = bytes.fromhex(pk_h)
    sig = bytes.fromhex(sig_h)
    if public_key_from_seed(sk) != pk or sign_bytes(sk, msg) != sig or not verify_signature(pk, msg, sig):
        vec_ok = False
    if verify_signature(pk, msg + b"x", sig):
        vec_ok = False
check("Ed25519 matches RFC 8032 §7.1 TEST 1/2/3 vectors & rejects tampering", vec_ok)

seed1, pub1 = generate_keypair()
seed2, pub2 = generate_keypair()
kr = TrustedKeyring()
kr.add_key("k1", pub1.hex(), status="active")
kr.add_key("k2", pub2.hex(), status="active")
kr.add_key("expired", pub2.hex(), status="active", expires_at="2020-01-01T00:00:00Z")
m_k2 = sign_manifest({"product": "pyserver", "version": "1.1.0"}, seed2, key_id="k2")
check("Key rotation allows verifying signed manifest with newly added k2",
      verify_manifest_signature(m_k2, kr).key_id == "k2")
kr.revoke_key("k2")
rev_blocked = False
try:
    verify_manifest_signature(m_k2, kr)
except SignatureVerificationError:
    rev_blocked = True
check("Revoked key is rejected immediately", rev_blocked)
m_exp = sign_manifest({"product": "pyserver", "version": "1.1.0"}, seed2, key_id="expired")
exp_blocked = False
try:
    verify_manifest_signature(m_exp, kr, now=datetime(2027, 1, 1, tzinfo=timezone.utc))
except SignatureVerificationError:
    exp_blocked = True
check("Expired key is rejected", exp_blocked)


# ── 2. Three-Layer Path & Database Ownership Policy ───────────────────────────
section("2. Three-layer path & DB table ownership policy")
check("Core paths classified as 'core'",
      classify_path("app.py") == "core" and classify_path("blocks/updater.py") == "core" and classify_path("core/release.py") == "core")
check("Layer 2 paths classified as 'extension'",
      classify_path("plugins/acme/plugin.py") == "extension"
      and classify_path("mu-plugins/x.py") == "extension"
      and classify_path("themes/default/index.html") == "extension"
      and classify_path("themes/my-child/style.css") == "extension"
      and classify_path("dropins/object-cache.py") == "extension")
check("Layer 3 paths classified as 'user_data'",
      classify_path("custom/hooks.py") == "user_data"
      and classify_path("uploads/2027/01/a.png") == "user_data"
      and classify_path("instance/pyserver.json") == "user_data"
      and classify_path(".env") == "user_data"
      and classify_path("app.sqlite3") == "user_data")
check("Traversal and .git/.venv classified as 'forbidden'",
      classify_path("../evil.py") == "forbidden"
      and classify_path(".git/config") == "forbidden"
      and classify_path(".venv/lib/x.py") == "forbidden")

register_table_owner("acme_widgets", "acme", layer="extension")
register_table_owner("client_crm", "site-owner", layer="custom")
check("Table ownership separates core_schema, core_content, extension & custom",
      classify_table("py_options") == "core_schema"
      and classify_table("py_posts") == "core_content"
      and classify_table("acme_widgets") == "extension"
      and classify_table("client_crm") == "custom"
      and core_may_drop_table("acme_widgets") is False
      and core_may_drop_table("client_crm") is False)


# ── 3. Build Release Packager (Layer-1-Only + Signed Manifest) ────────────────
section("3. scripts/build_release.py Layer-1-only signed package")
with tempfile.TemporaryDirectory() as td:
    fake_repo = Path(td) / "repo"
    fake_repo.mkdir()
    _seed_install(fake_repo)
    (fake_repo / "core" / "release.py").write_text("# release\n", encoding="utf-8")
    out_dir = Path(td) / "dist"
    built = build_release(
        root=fake_repo, out_dir=out_dir, version="1.1.0", channel="stable",
        key_id="k1", private_seed_hex=seed1.hex(),
    )
    with zipfile.ZipFile(built["zip_path"]) as zf:
        znames = zf.namelist()
    manifest_built = json.loads(Path(built["manifest_path"]).read_text(encoding="utf-8"))
    check("Release ZIP contains core files only (no Layer 2/3 or .env)",
          any(n.endswith("/app.py") for n in znames)
          and not any("/plugins/" in n or "/themes/" in n or "/custom/" in n or "/uploads/" in n or n.endswith(".env") for n in znames))
    check("Built manifest passes Ed25519 verification",
          verify_manifest_signature(manifest_built, kr).key_id == "k1")


# ── 4. Full Staged Core Update + Rejections + Lock + Rollback ─────────────────
section("4. Staged core update, Layer 2/3 preservation & failure recovery")
with tempfile.TemporaryDirectory() as td:
    base = Path(td)
    install = base / "site"
    _seed_install(install)

    # 4a. Good Core update (adds core/new_mod.py, updates app.py)
    good_zip = _make_zip({
        "pyserver-1.1.0/app.py": b"# core v1.1.0\n",
        "pyserver-1.1.0/core/new_mod.py": b"VALUE = 110\n",
    })
    good_manifest = _core_manifest(good_zip, seed1, key_id="k1", version="1.1.0")
    res = stage_and_apply_core_update(
        install, good_zip, good_manifest, keyring=kr, current_version="1.0.0",
        min_free_bytes=1024,
    )
    check("Core update replaces core file and adds new core file",
          res["ok"] is True
          and (install / "app.py").read_text(encoding="utf-8") == "# core v1.1.0\n"
          and (install / "core" / "new_mod.py").is_file())
    check("Core update preserves ALL Layer 2 & Layer 3 directories/files",
          (install / "custom" / "my_module.py").read_text(encoding="utf-8") == "CUSTOM_VALUE = 42\n"
          and (install / "plugins" / "acme" / "plugin.py").read_text(encoding="utf-8").startswith("PLUGIN_NAME")
          and (install / "mu-plugins" / "must.py").is_file()
          and (install / "themes" / "default" / "index.html").read_text(encoding="utf-8") == "<html>default</html>"
          and (install / "themes" / "minimal" / "index.html").read_text(encoding="utf-8") == "<html>minimal</html>"
          and (install / "themes" / "my-child" / "style.css").is_file()
          and (install / "dropins" / "object-cache.py").is_file()
          and (install / "uploads" / "2027" / "01" / "photo.png").is_file()
          and (install / ".env").read_text(encoding="utf-8").startswith("SECRET_KEY="))

    # 4b. Rejections: bad sig, wrong product, checksum mismatch, traversal, symlink, Layer 2/3, incompatible runtime
    def _expect_reject(label: str, zbytes: bytes, man: dict) -> None:
        ok = False
        try:
            stage_and_apply_core_update(install, zbytes, man, keyring=kr, current_version="1.1.0", min_free_bytes=1024)
        except UpdateError:
            ok = True
        check(label, ok)

    bad_sig_m = dict(good_manifest, signature="00" * 64)
    _expect_reject("Rejects invalid Ed25519 signature", good_zip, bad_sig_m)
    _expect_reject("Rejects wrong product identity", good_zip, _core_manifest(good_zip, seed1, product="othercms"))
    _expect_reject("Rejects checksum mismatch", good_zip + b"tamper", good_manifest)
    _expect_reject("Rejects incompatible Python requirement", good_zip, _core_manifest(good_zip, seed1, python_requires=">=99.0"))
    _expect_reject("Rejects incompatible DB engine", good_zip, _core_manifest(good_zip, seed1, db_requires={"oracle": ">=19"}))
    _expect_reject("Rejects min_pyserver_version higher than current", good_zip, _core_manifest(good_zip, seed1, min_pyserver_version="9.9.9"))
    _expect_reject("Rejects corrupt (non-ZIP) package", b"not-a-zip", _core_manifest(b"not-a-zip", seed1))
    trav_zip = _make_zip({"../escape.py": b"x"})
    _expect_reject("Rejects zip-slip path traversal", trav_zip, _core_manifest(trav_zip, seed1))
    sym_zip = _make_zip({"app.py": b"# ok\n"}, symlink_name="core/link.py")
    _expect_reject("Rejects symlink inside archive", sym_zip, _core_manifest(sym_zip, seed1))
    l2_zip = _make_zip({"app.py": b"# ok\n", "plugins/acme/plugin.py": b"# evil overwrite\n"})
    _expect_reject("Rejects Core ZIP touching Layer 2 (plugins/)", l2_zip, _core_manifest(l2_zip, seed1))
    l3_zip = _make_zip({"app.py": b"# ok\n", "uploads/hack.png": b"x"})
    _expect_reject("Rejects Core ZIP touching Layer 3 (uploads/)", l3_zip, _core_manifest(l3_zip, seed1))

    # 4c. Concurrent lock protection (must NOT delete existing lock!)
    lock_file = install / "instance" / ".pyupdate.lock"
    with update_lock(lock_file):
        lock_blocked = False
        try:
            stage_and_apply_core_update(install, good_zip, good_manifest, keyring=kr, min_free_bytes=1024)
        except UpdateLockError:
            lock_blocked = True
        still_held = lock_file.exists()
    check("Concurrent update blocked by lock & preserves holder's lockfile", lock_blocked and still_held)

    # 4d. Health check failure -> auto rollback (restores app.py, removes added core/brand_new.py)
    v2_zip = _make_zip({
        "app.py": b"# broken v1.2.0\n",
        "core/brand_new.py": b"NEW = True\n",
    })
    v2_manifest = _core_manifest(v2_zip, seed1, version="1.2.0")
    rb_caught = False
    try:
        stage_and_apply_core_update(
            install, v2_zip, v2_manifest, keyring=kr, current_version="1.1.0",
            min_free_bytes=1024,
            health_check_fn=lambda _p: (_ for _ in ()).throw(RuntimeError("health failed SECRET_KEY=leaked99")),
        )
    except UpdateError:
        rb_caught = True
    check("Failed health check rolls back replaced core file & removes newly added file",
          rb_caught
          and (install / "app.py").read_text(encoding="utf-8") == "# core v1.1.0\n"
          and not (install / "core" / "brand_new.py").exists())

    # 4e. Manual rollback restores v1.0.0 cleanly
    backups = list_backups(install / "backups")
    v1_bak = next(b for b in backups if b["from_version"] == "1.0.0" and b["to_version"] == "1.1.0")
    mr = rollback_core_update(install, v1_bak["backup_dir"])
    check("Manual rollback restores previous v1.0.0 core release & removes v1.1.0 file",
          mr["ok"] is True
          and (install / "app.py").read_text(encoding="utf-8") == "# core v1.0.0\n"
          and not (install / "core" / "new_mod.py").exists())


# ── 5. SQLite Online DB Backup & Migration Failure Rollback ───────────────────
section("5. SQLite DB preservation, custom tables & migration failure rollback")
with tempfile.TemporaryDirectory() as td:
    base = Path(td)
    install = base / "dbsite"
    _seed_install(install)
    db_file = base / "live.sqlite3"
    orig_default = pool._default
    try:
        init_db(str(db_file), seed=False)
        conn = get_connection()
        conn.execute('CREATE TABLE IF NOT EXISTS "client_crm" (id INTEGER PRIMARY KEY, name TEXT)')
        conn.execute('INSERT INTO "client_crm" (name) VALUES (?)', ("Acme Corp",))
        conn.execute('CREATE TABLE IF NOT EXISTS "acme_widgets" (id INTEGER PRIMARY KEY, label TEXT)')
        conn.execute('INSERT INTO "acme_widgets" (label) VALUES (?)', ("W1",))
        conn.commit()
        u = User.objects.create(name="DbOwner", email="dbowner@example.com", password="x", role="admin")
        p = create_post("Persistent Post", "Must survive update", u.id, status="published")

        mig_zip = _make_zip({"app.py": b"# core v2.0.0\n"})
        mig_manifest = _core_manifest(mig_zip, seed1, version="2.0.0", migrations=["v3_test"])

        def _failing_migration():
            c = get_connection()
            c.execute('DELETE FROM "client_crm"')
            c.commit()
            raise RuntimeError("DDL failed mid-migration")

        mig_rb = False
        try:
            stage_and_apply_core_update(
                install, mig_zip, mig_manifest, keyring=kr, current_version="1.0.0",
                min_free_bytes=1024, migration_fn=_failing_migration,
            )
        except UpdateError:
            mig_rb = True

        crm_after = get_connection().execute('SELECT name FROM "client_crm"').fetchall()
        wid_after = get_connection().execute('SELECT label FROM "acme_widgets"').fetchall()
        post_after = QuerySet(Post := type(p)).filter(id=p.id).first()
        check("Failed migration restores SQLite DB snapshot, custom & plugin tables, posts & core files",
              mig_rb
              and len(crm_after) == 1 and crm_after[0][0] == "Acme Corp"
              and len(wid_after) == 1 and wid_after[0][0] == "W1"
              and post_after is not None and post_after.title == "Persistent Post"
              and (install / "app.py").read_text(encoding="utf-8") == "# core v1.0.0\n")

        # Now run a clean succeeding Core update and verify DB records/custom tables survive intact!
        ok_res = stage_and_apply_core_update(
            install, mig_zip, mig_manifest, keyring=kr, current_version="1.0.0", min_free_bytes=1024,
        )
        crm_ok = get_connection().execute('SELECT name FROM "client_crm"').fetchall()
        wid_ok = get_connection().execute('SELECT label FROM "acme_widgets"').fetchall()
        check("Successful Core update preserves DB records, plugin tables & custom tables",
              ok_res["ok"] is True and len(crm_ok) == 1 and len(wid_ok) == 1)
    finally:
        pool.close(str(db_file))
        pool._default = orig_default


# ── 6. Independent Extension Updater + Rollback ───────────────────────────────
section("6. Independent extension update & rollback")
with tempfile.TemporaryDirectory() as td:
    install = Path(td) / "extsite"
    _seed_install(install)
    ext_zip = _make_zip({"plugin.py": b"PLUGIN_NAME = 'Acme'\nPLUGIN_VERSION = '2.0.0'\n"})
    ext_man = sign_manifest(
        {
            "ext_type": "plugin",
            "slug": "acme",
            "version": "2.0.0",
            "requires_pyserver": "1.0.0",
            "sha256": compute_sha256(ext_zip),
        },
        seed1,
        key_id="k1",
    )
    ext_rb = False
    try:
        apply_extension_update(
            install, ext_type="plugin", slug="acme", channel="official_plugin",
            zip_bytes=ext_zip, manifest=ext_man, keyring=kr, current_version="1.0.0",
            post_verify=lambda _d: (_ for _ in ()).throw(RuntimeError("ext smoke failed")),
        )
    except UpdateError:
        ext_rb = True
    check("Failed extension update rolls back plugin without touching Core",
          ext_rb
          and "1.0.0" in (install / "plugins" / "acme" / "plugin.py").read_text(encoding="utf-8")
          and (install / "app.py").read_text(encoding="utf-8") == "# core v1.0.0\n")

    ext_res = apply_extension_update(
        install, ext_type="plugin", slug="acme", channel="official_plugin",
        zip_bytes=ext_zip, manifest=ext_man, keyring=kr, current_version="1.0.0",
    )
    check("Successful extension update updates only plugins/acme/",
          ext_res["ok"] is True
          and "2.0.0" in (install / "plugins" / "acme" / "plugin.py").read_text(encoding="utf-8")
          and (install / "app.py").read_text(encoding="utf-8") == "# core v1.0.0\n"
          and (install / "themes" / "default" / "index.html").is_file())


# ── 7. Trusted URL Guard, Rate-Limited Check, History, Audit & Auth ───────────
section("7. URL guard, update check rate limit, history, redaction & auth")
bad_url_err = False
try:
    validate_release_url("https://evil.example.com/pyserver.zip")
except UpdateError:
    bad_url_err = True
http_err = False
try:
    validate_release_url("http://api.github.com/repos/karaletics-gif/pyserver/releases/latest")
except UpdateError:
    http_err = True
check("Rejects untrusted third-party host & plain HTTP release URL", bad_url_err and http_err)

chk_calls = {"n": 0}
def _fake_rel(_u: str):
    chk_calls["n"] += 1
    return {"tag_name": "v9.9.9", "html_url": "https://github.com/karaletics-gif/pyserver/releases/tag/v9.9.9", "assets": []}
c1 = check_for_core_updates(fetcher=_fake_rel, min_interval_seconds=120, force=True)
c2 = check_for_core_updates(fetcher=_fake_rel, min_interval_seconds=120)
check("Update check compares version and rate-limits via transient cache",
      chk_calls["n"] == 1 and c1["update_available"] is True and c2["cached"] is True)

hist = list_update_history(limit=50)
statuses = {h["status"] for h in hist}
check("py_update_history records success, rolled_back & rejected with secrets redacted",
      {"success", "rolled_back", "rejected"}.issubset(statuses)
      and all("leaked99" not in (h["error_message"] or "") for h in hist))

audit_evs = list_events(limit=50)
check("Audit log records update events without leaking secrets",
      any(e["event_type"].startswith("update.") for e in audit_evs)
      and all("leaked99" not in (e["message"] or "") for e in audit_evs))

# Unauthorized callers cannot access /py-admin/update-core.py
admin = QuerySet(User).filter(role="admin").first()
sub = User.objects.create(name="Sub", email="sub-upd@example.com", password="x", role="subscriber")
a_tok = sessions.create(user_id=admin.id, email=admin.email, role=admin.role, name=admin.name)
s_tok = sessions.create(user_id=sub.id, email=sub.email, role=sub.role, name=sub.name)

r_anon = _app.logged.dispatch(Request("GET", "/py-admin/update-core.py", {}))
r_sub = _app.logged.dispatch(Request("GET", "/py-admin/update-core.py", {"Cookie": f"pysess={s_tok}"}))
r_adm = _app.logged.dispatch(Request("GET", "/py-admin/update-core.py", {"Cookie": f"pysess={a_tok}"}))
check("Only administrators can access /py-admin/update-core.py",
      r_anon.status in (302, 401, 403)
      and r_sub.status == 403
      and r_adm.status == 200
      and "Three-Layer Ownership Policy" in r_adm.body
      and "Update History" in r_adm.body)


# ── Summary ───────────────────────────────────────────────────────────────────
print()
if _failures:
    print(f"\033[91m  {len(_failures)} smoke check(s) FAILED:\033[0m")
    for name in _failures:
        print(f"    • {name}")
    sys.exit(1)
print("\033[92m  All Part 13 release & updater acceptance checks passed.\033[0m\n")
