"""Cross-platform, dependency-free notification sounds for VoPort.

Design goals (per AGENTS.md "stranger-user first"):
- No asset files, no hard-coded user paths: use OS-provided system sounds.
- Every call is best-effort and never raises into the caller.
- Honour ``VOPORT_SOUND=0`` to disable entirely.
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading

_ENABLED_ENV = ("VOPORT_SOUND", "AI_PASSPORT_SOUND")

# Map a semantic event to a well-known OS sound. These names ship with macOS/Windows.
_SOUND_FILES = {
    "sent": "/System/Library/Sounds/Ping.aiff",       # content injected / sent
    "reply": "/System/Library/Sounds/Hero.aiff",      # a new reply arrived
    "alert": "/System/Library/Sounds/Purr.aiff",      # attention / waiting answer
}
_WIN_SOUNDS = {
    "sent": "SystemAsterisk",
    "reply": "SystemExclamation",
    "alert": "SystemQuestion",
}


def sound_enabled() -> bool:
    for env in _ENABLED_ENV:
        raw = os.environ.get(env)
        if raw is None:
            continue
        return raw.strip().lower() not in ("0", "off", "false", "no", "none")
    return True


def _play_windows(kind: str) -> bool:
    try:
        import winsound  # type: ignore
        winsound.PlaySound(_WIN_SOUNDS.get(kind, "SystemAsterisk"),
                           winsound.SND_ALIAS | winsound.SND_ASYNC)
        return True
    except Exception:
        return False


def _play_macos(kind: str) -> bool:
    path = _SOUND_FILES.get(kind, _SOUND_FILES["sent"])
    if not os.path.isfile(path):
        return False
    try:
        # Popen + bounded wait: lets callers/tests that mock subprocess.run stay
        # unaffected, while cleanly reaping the child so no ResourceWarning/zombie leaks.
        proc = subprocess.Popen(
            ["/usr/bin/afplay", path],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            proc.wait(timeout=5.0)
        except subprocess.TimeoutExpired:
            proc.terminate()
            try:
                proc.wait(timeout=1.0)
            except subprocess.TimeoutExpired:
                proc.kill()
        return True
    except Exception:
        return False


def _play_linux(kind: str) -> bool:
    candidates = (
        ["canberra-gtk-play", "-i", "message"],
        ["paplay", "/usr/share/sounds/freedesktop/stereo/message.oga"],
        ["aplay", "/usr/share/sounds/alsa/Front_Center.wav"],
    )
    for cmd in candidates:
        try:
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            try:
                proc.wait(timeout=5.0)
            except subprocess.TimeoutExpired:
                proc.terminate()
            return True
        except Exception:
            continue
    return False


def _play(kind: str) -> bool:
    platform = sys.platform
    if platform == "win32":
        return _play_windows(kind)
    if platform == "darwin":
        return _play_macos(kind)
    return _play_linux(kind)


def play(kind: str = "sent", *, async_: bool = True) -> bool:
    """Play a notification sound. Never raises. Returns True if dispatched."""
    if not sound_enabled():
        return False
    if async_:
        t = threading.Thread(target=_play, args=(kind,), name=f"voport-sound-{kind}", daemon=True)
        t.start()
        return True
    try:
        return _play(kind)
    except Exception:
        return False
