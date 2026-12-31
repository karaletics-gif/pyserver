"""
tests/smoke_phase7_i18n.py – Smoke tests for Phase 7.3 (i18n UI Wrapping & Locale Selector):
  - General Settings locale dropdown (en_US, es_ES, ar) & invalid-locale rejection
  - Site locale=es_ES translates admin sidebar, layout chrome, Dashboard & General Settings
  - Per-user locale override=ar switches <html lang="ar" dir="rtl"> & Arabic labels
    without affecting another user on the site locale
  - Resetting user_locale="" falls back to site locale; restoring en_US returns English

Run: python tests/smoke_phase7_i18n.py
"""

from __future__ import annotations

import os
import sys
from urllib.parse import urlencode

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DB_PATH"] = ":memory:"

import app as _app
from blocks.csrf import csrf_token_for
from cms.settings.model import Setting
from cms.users.model import User
from core.request import Request
from database.orm import QuerySet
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


admin = QuerySet(User).filter(role="admin").first()
assert admin is not None
admin2 = register("Second Admin", "admin2.i18n@example.com", "StrongI18nPass-2026!", role="admin", username="admin2i18n")

tok1 = sessions.create(user_id=admin.id, email=admin.email, role=admin.role, name=admin.name)
csrf1 = csrf_token_for(Request("GET", "/", {"Cookie": f"pysess={tok1}"}))
tok2 = sessions.create(user_id=admin2.id, email=admin2.email, role=admin2.role, name=admin2.name)

prev_loc = Setting.get_value("locale", "en_US")
try:
    # ── 1. General Settings Dropdown ──────────────────────────────────────────
    section("1. General Settings locale selector & validation")
    r_gs = _app.logged.dispatch(Request("GET", "/py-admin/options-general.py", {"Cookie": f"pysess={tok1}"}))
    check("General Settings renders locale selector with en_US/es_ES/ar",
          r_gs.status == 200
          and 'id="locale"' in r_gs.body
          and 'value="es_ES"' in r_gs.body
          and 'value="ar"' in r_gs.body)

    r_save = _app.logged.dispatch(Request(
        "POST", "/admin/settings",
        {"Content-Type": "application/x-www-form-urlencoded", "Cookie": f"pysess={tok1}"},
        urlencode([("locale", "es_ES"), ("_csrf", csrf1)]).encode(),
    ))
    check("POST /admin/settings persists locale=es_ES",
          r_save.status == 302 and Setting.get_value("locale") == "es_ES")

    _app.logged.dispatch(Request(
        "POST", "/admin/settings",
        {"Content-Type": "application/x-www-form-urlencoded", "Cookie": f"pysess={tok1}"},
        urlencode([("locale", "xx_INVALID"), ("_csrf", csrf1)]).encode(),
    ))
    check("invalid locale value is rejected safely", Setting.get_value("locale") == "es_ES")

    # ── 2. Spanish Site Translation ───────────────────────────────────────────
    section("2. locale=es_ES translates admin sidebar, Dashboard & Settings")
    r_es = _app.logged.dispatch(Request("GET", "/py-admin/index.py", {"Cookie": f"pysess={tok1}"}))
    check("Dashboard translates to Spanish (lang=es-ES, dir=ltr)",
          r_es.status == 200
          and 'lang="es-ES" dir="ltr"' in r_es.body
          and "Escritorio" in r_es.body
          and "Entradas" in r_es.body
          and "Apariencia" in r_es.body
          and "Ajustes" in r_es.body
          and "Cerrar sesión" in r_es.body
          and "De un vistazo" in r_es.body
          and "Borrador rápido" in r_es.body)

    r_gs_es = _app.logged.dispatch(Request("GET", "/py-admin/options-general.py", {"Cookie": f"pysess={tok1}"}))
    check("General Settings heading & button translate to Spanish",
          r_gs_es.status == 200 and "Ajustes generales" in r_gs_es.body and "Guardar cambios" in r_gs_es.body)

    # ── 3. Per-User Arabic RTL Override ───────────────────────────────────────
    section("3. Profile per-user locale override (ar + RTL)")
    r_prof = _app.logged.dispatch(Request("GET", "/py-admin/profile.py", {"Cookie": f"pysess={tok1}"}))
    check("Profile renders user_locale selector",
          r_prof.status == 200 and 'id="user_locale"' in r_prof.body)

    r_set_ar = _app.logged.dispatch(Request(
        "POST", "/py-admin/profile.py",
        {"Content-Type": "application/x-www-form-urlencoded", "Cookie": f"pysess={tok1}"},
        urlencode([
            ("first_name", ""), ("last_name", ""), ("nickname", admin.name),
            ("display_name", admin.name), ("email", admin.email),
            ("user_locale", "ar"), ("_csrf", csrf1),
        ]).encode(),
    ))
    r_ar = _app.logged.dispatch(Request("GET", "/py-admin/index.py", {"Cookie": f"pysess={tok1}"}))
    check("per-user locale=ar renders RTL Arabic admin UI",
          r_set_ar.status == 302
          and 'lang="ar" dir="rtl"' in r_ar.body
          and "لوحة التحكم" in r_ar.body
          and "المقالات" in r_ar.body
          and "تسجيل الخروج" in r_ar.body)

    r_u2 = _app.logged.dispatch(Request("GET", "/py-admin/index.py", {"Cookie": f"pysess={tok2}"}))
    check("second user stays on site locale es_ES (no thread leakage)",
          'lang="es-ES" dir="ltr"' in r_u2.body and "Escritorio" in r_u2.body)

    # ── 4. Clear User Override & Restore en_US ────────────────────────────────
    section("4. Clear override & restore English")
    _app.logged.dispatch(Request(
        "POST", "/py-admin/profile.py",
        {"Content-Type": "application/x-www-form-urlencoded", "Cookie": f"pysess={tok1}"},
        urlencode([
            ("first_name", ""), ("last_name", ""), ("nickname", admin.name),
            ("display_name", admin.name), ("email", admin.email),
            ("user_locale", ""), ("_csrf", csrf1),
        ]).encode(),
    ))
    r_fb = _app.logged.dispatch(Request("GET", "/py-admin/index.py", {"Cookie": f"pysess={tok1}"}))
    check("clearing user_locale falls back to site locale es_ES",
          'lang="es-ES" dir="ltr"' in r_fb.body and "Escritorio" in r_fb.body)
finally:
    Setting.set_value("locale", prev_loc or "en_US", group="general")

r_en = _app.logged.dispatch(Request("GET", "/py-admin/index.py", {"Cookie": f"pysess={tok1}"}))
check("restoring en_US renders English admin UI",
      'lang="en-US" dir="ltr"' in r_en.body and "Dashboard" in r_en.body and "Log Out" in r_en.body)


# ── Summary ───────────────────────────────────────────────────────────────────
print()
if _failures:
    print(f"\033[91m  {len(_failures)} smoke check(s) FAILED:\033[0m")
    for name in _failures:
        print(f"    • {name}")
    sys.exit(1)
print("\033[92m  All Phase 7.3 smoke checks passed.\033[0m\n")
