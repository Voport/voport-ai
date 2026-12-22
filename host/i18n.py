"""Unified desktop i18n loader reading the single source of truth `locales/voport_i18n.json`.

Detects the computer's OS language on startup (macOS AppleLanguages, Windows LCID,
or POSIX locale), maps to one of the 6 supported locales (en, zh-CN, zh-TW, ja, ko, es),
and falls back to English ('en') whenever the OS language is unsupported.
"""
from __future__ import annotations

import json
import locale
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

SUPPORTED_LOCALES: tuple[str, ...] = ("en", "zh-CN", "zh-TW", "ja", "ko", "es")
DEFAULT_LOCALE = "en"

_WIN_LCID_PRIMARY: dict[int, str] = {
    0x0409: "en",
    0x0809: "en",
    0x0804: "zh-CN",
    0x1004: "zh-CN",
    0x0404: "zh-TW",
    0x0C04: "zh-TW",
    0x1404: "zh-TW",
    0x0411: "ja",
    0x0412: "ko",
    0x040A: "es",
    0x080A: "es",
    0x0C0A: "es",
}

_PACK_CACHE: dict[str, Any] | None = None
_ACTIVE_LOCALE_CACHE: str | None = None


def normalize_locale(raw: str | None) -> str:
    tag = (raw or "").strip().replace("_", "-").split(".")[0].lower()
    if not tag or tag in ("c", "posix"):
        return DEFAULT_LOCALE
    if tag.startswith("zh"):
        if "hant" in tag or "-tw" in tag or "-hk" in tag or "-mo" in tag:
            return "zh-TW"
        return "zh-CN"
    if tag.startswith("ja"):
        return "ja"
    if tag.startswith("ko"):
        return "ko"
    if tag.startswith("es"):
        return "es"
    if tag.startswith("en"):
        return "en"
    return DEFAULT_LOCALE


def _find_pack_path() -> Path | None:
    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "locales" / "voport_i18n.json")
    repo_root = Path(__file__).resolve().parents[1]
    candidates.append(repo_root / "locales" / "voport_i18n.json")
    candidates.append(Path(__file__).resolve().parent / "locales" / "voport_i18n.json")
    for p in candidates:
        if p.is_file():
            return p
    return None


def load_pack() -> dict[str, Any]:
    global _PACK_CACHE
    if _PACK_CACHE is not None:
        return _PACK_CACHE
    p = _find_pack_path()
    if p is not None:
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("messages"), dict):
                _PACK_CACHE = data
                return _PACK_CACHE
        except Exception:
            pass
    _PACK_CACHE = {"default_locale": DEFAULT_LOCALE, "supported_locales": list(SUPPORTED_LOCALES), "messages": {}}
    return _PACK_CACHE


def detect_system_locale() -> str:
    env_override = (os.environ.get("VOPORT_LANG") or "").strip()
    if env_override:
        return normalize_locale(env_override)

    if sys.platform == "darwin":
        try:
            res = subprocess.run(
                ["defaults", "read", "-g", "AppleLanguages"],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=2.0,
            )
            if res.returncode == 0:
                for line in res.stdout.splitlines():
                    cleaned = line.strip().strip('",() ')
                    if cleaned and not cleaned.startswith("(") and not cleaned.startswith(")"):
                        return normalize_locale(cleaned)
        except Exception:
            pass
    elif sys.platform == "win32":
        try:
            import ctypes

            lcid = int(ctypes.windll.kernel32.GetUserDefaultUILanguage())
            if lcid in _WIN_LCID_PRIMARY:
                return _WIN_LCID_PRIMARY[lcid]
            primary = lcid & 0x3FF
            if primary == 0x04:
                return "zh-CN"
            if primary == 0x11:
                return "ja"
            if primary == 0x12:
                return "ko"
            if primary == 0x0A:
                return "es"
            if primary == 0x09:
                return "en"
            return DEFAULT_LOCALE
        except Exception:
            pass

    for env_key in ("LC_ALL", "LC_MESSAGES", "LANG"):
        val = (os.environ.get(env_key) or "").strip()
        if val:
            return normalize_locale(val)
    try:
        loc, _ = locale.getlocale()
        if loc:
            return normalize_locale(loc)
    except Exception:
        pass
    return DEFAULT_LOCALE


def get_active_locale() -> str:
    global _ACTIVE_LOCALE_CACHE
    if _ACTIVE_LOCALE_CACHE is None:
        _ACTIVE_LOCALE_CACHE = detect_system_locale()
    return _ACTIVE_LOCALE_CACHE


def t(key: str, lang: str | None = None, **kwargs: Any) -> str:
    pack = load_pack()
    msgs = pack.get("messages") or {}
    entry = msgs.get(key)
    loc = normalize_locale(lang) if lang else get_active_locale()
    text = ""
    if isinstance(entry, dict):
        text = str(entry.get(loc) or entry.get(DEFAULT_LOCALE) or "")
    if not text:
        text = str(key or "")
    if kwargs:
        for k, v in kwargs.items():
            text = text.replace(f"{{{k}}}", str(v))
    return text
