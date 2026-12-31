"""
blocks/i18n.py – Internationalization (i18n), Localization (l10n), RTL & zoneinfo dates.

Matches WordPress's translation helpers:
  __(), _e(), _n(), _x(), load_textdomain(), get_locale(), set_locale(), is_rtl()
plus timezone-aware date/time formatting via stdlib zoneinfo (with UTC fallback).
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
except ImportError:  # pragma: no cover
    ZoneInfo = None  # type: ignore
    ZoneInfoNotFoundError = Exception  # type: ignore

_RTL_PREFIXES = ("ar", "he", "fa", "ur", "ps", "yi", "dv", "ku", "ug", "sd")

_catalogs: dict[str, dict[str, dict[str, Any]]] = {
    "es_ES": {
        "default": {
            "Dashboard": "Escritorio",
            "Posts": "Entradas",
            "Pages": "Páginas",
            "Media": "Medios",
            "Comments": "Comentarios",
            "Settings": "Ajustes",
            "Search": "Buscar",
            "Log Out": "Cerrar sesión",
            "%d comment": ["%d comentario", "%d comentarios"],
        }
    },
    "ar": {
        "default": {
            "Dashboard": "لوحة التحكم",
            "Posts": "المقالات",
            "Pages": "الصفحات",
            "Media": "الوسائط",
            "Comments": "التعليقات",
            "Settings": "الإعدادات",
            "Search": "بحث",
            "Log Out": "تسجيل الخروج",
            "%d comment": ["تعليق واحد (%d)", "%d تعليقات"],
        }
    },
}

_tls = threading.local()


def set_locale(locale: str | None) -> None:
    """Override locale for the current thread (None resets to DB setting)."""
    _tls.locale = (locale or "").strip() if locale is not None else None


def get_locale(default: str = "en_US") -> str:
    override = getattr(_tls, "locale", None)
    if override:
        return override
    try:
        from cms.settings.model import Setting
        stored = (Setting.get_value("locale", "") or Setting.get_value("WPLANG", "") or "").strip()
        if stored:
            return stored
    except Exception:
        pass
    return default


def html_lang(locale: str | None = None) -> str:
    loc = (locale or get_locale()).replace("_", "-")
    return loc or "en-US"


def is_rtl(locale: str | None = None) -> bool:
    loc = (locale or get_locale()).lower().replace("-", "_")
    base = loc.split("_", 1)[0]
    return base in _RTL_PREFIXES


def text_direction(locale: str | None = None) -> str:
    return "rtl" if is_rtl(locale) else "ltr"


def load_textdomain(domain: str, source: str | Path | dict[str, Any], locale: str | None = None) -> int:
    """Register translations from a dict or JSON file for *domain* and *locale*."""
    loc = (locale or get_locale()).strip() or "en_US"
    if isinstance(source, (str, Path)):
        data = json.loads(Path(source).read_text(encoding="utf-8"))
    elif isinstance(source, dict):
        data = source
    else:
        raise ValueError("Translation source must be a dict or JSON file path.")
    bucket = _catalogs.setdefault(loc, {}).setdefault(domain, {})
    bucket.update(data)
    return len(data)


def _lookup(text: str, domain: str, locale: str | None) -> Any:
    loc = (locale or get_locale()).strip()
    if loc in _catalogs and domain in _catalogs[loc] and text in _catalogs[loc][domain]:
        return _catalogs[loc][domain][text]
    base = loc.split("_", 1)[0].split("-", 1)[0]
    for k, doms in _catalogs.items():
        if k.startswith(base + "_") or k == base:
            if domain in doms and text in doms[domain]:
                return doms[domain][text]
    return None


def __(text: str, domain: str = "default", *, locale: str | None = None) -> str:
    found = _lookup(text, domain, locale)
    if isinstance(found, str):
        return found
    if isinstance(found, (list, tuple)) and found:
        return str(found[0])
    return text


def _e(text: str, domain: str = "default", *, locale: str | None = None) -> str:
    return __(text, domain, locale=locale)


def _n(single: str, plural: str, number: int, domain: str = "default", *, locale: str | None = None) -> str:
    found = _lookup(single, domain, locale)
    if isinstance(found, (list, tuple)) and len(found) >= 2:
        return str(found[0] if abs(int(number)) == 1 else found[1])
    return single if abs(int(number)) == 1 else plural


def _x(text: str, context: str, domain: str = "default", *, locale: str | None = None) -> str:
    ctx_key = f"{context}\x04{text}"
    found = _lookup(ctx_key, domain, locale)
    if isinstance(found, str):
        return found
    return __(text, domain, locale=locale)


def _strftime_from_wp(fmt: str) -> str:
    if "%" in fmt:
        return fmt
    table = {
        "Y": "%Y", "y": "%y", "m": "%m", "n": "%m", "F": "%B", "M": "%b",
        "d": "%d", "j": "%d", "H": "%H", "G": "%H", "h": "%I", "g": "%I",
        "i": "%M", "s": "%S", "A": "%p", "a": "%p",
    }
    out = []
    esc = False
    for ch in fmt:
        if esc:
            out.append(ch)
            esc = False
        elif ch == "\\":
            esc = True
        elif ch in table:
            out.append(table[ch])
        else:
            out.append(ch)
    return "".join(out)


def _resolve_tz(tz_name: str | None):
    name = (tz_name or "").strip()
    if not name:
        try:
            from cms.settings.model import Setting
            name = (Setting.get_value("timezone_string", "") or "UTC").strip()
        except Exception:
            name = "UTC"
    if not name or name.upper() == "UTC" or ZoneInfo is None:
        return timezone.utc
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError:
        return timezone.utc


def format_datetime(
    value: datetime | str,
    fmt: str | None = None,
    *,
    tz_name: str | None = None,
) -> str:
    """Convert UTC datetime or ISO string to configured timezone and format."""
    if isinstance(value, str):
        raw = value.strip().replace("Z", "+00:00")
        dt = datetime.fromisoformat(raw)
    else:
        dt = value
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    local_dt = dt.astimezone(_resolve_tz(tz_name))
    if not fmt:
        try:
            from cms.settings.model import Setting
            df = Setting.get_value("date_format", "%Y-%m-%d") or "%Y-%m-%d"
            tf = Setting.get_value("time_format", "%H:%M") or "%H:%M"
            fmt = f"{df} {tf}"
        except Exception:
            fmt = "%Y-%m-%d %H:%M"
    return local_dt.strftime(_strftime_from_wp(fmt))
