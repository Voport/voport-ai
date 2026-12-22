"""Single source of truth for VoPort desktop/bridge version."""
from __future__ import annotations

import sys
from pathlib import Path

_FALLBACK_VERSION = "1.3.41"


def read_app_version() -> str:
    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "VERSION")
    candidates.append(Path(__file__).resolve().parents[1] / "VERSION")
    candidates.append(Path(__file__).resolve().parent / "VERSION")
    for path in candidates:
        try:
            if path.is_file():
                val = path.read_text(encoding="utf-8").strip().lstrip("vV")
                if val:
                    return val
        except OSError:
            continue
    return _FALLBACK_VERSION


APP_VERSION = read_app_version()
