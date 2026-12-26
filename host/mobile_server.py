#!/usr/bin/env python3
"""Cross-platform local HTTP + UDP companion server for VoPort Mobile.

Supports multi-host control (macOS / Windows / Linux), CC-Switch-aligned multi-agent
routing, live Codex + Antigravity + WorkBuddy quota aggregation, offline SenseVoice/Silero-VAD ASR,
and optional shared-secret token auth (`VOPORT_TOKEN`) for open-source LAN use.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import errno
import hmac
import html
import hashlib
import json
import os
import platform
import re
import shutil
import socket
import stat
import subprocess
import sys
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlparse
from zoneinfo import ZoneInfo

import base64
import pairing
import session_monitor
import sounds
import deepseek_quota
import quota_store
import workbuddy_usage
from adapters import get_adapter
from skills_catalog import list_toolbox_for_agent
from asr import create_asr
from chat_injector import (
    ChatInjectionError,
    MacChatInjector,
    PermissionRequiredError,
    TargetAppNotRunningError,
)
from codex_client import Codex
from wire import AGENT_ANTIGRAVITY, AGENT_CODEX

ROOT = Path(__file__).resolve().parents[1]


def _env_first(*keys: str, default: str = "") -> str:
    for key in keys:
        val = (os.environ.get(key) or "").strip()
        if val:
            return val
    return default


def _default_data_dir() -> Path:
    if getattr(sys, "frozen", False):
        if sys.platform == "win32":
            base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
            return Path(base) / "VoPort"
        if sys.platform == "darwin":
            return Path.home() / "Library" / "Application Support" / "VoPort"
        xdg = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
        return Path(xdg) / "voport"
    return ROOT


def _win_no_window_kwargs() -> dict[str, Any]:
    if sys.platform != "win32":
        return {}
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 0
    return {
        "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
        "startupinfo": si,
    }


DATA_DIR = _default_data_dir()
CONVERSATION_DIR = DATA_DIR / "conversation"
DEFAULT_HTTP_PORT = 8768
DEFAULT_DISCOVER_PORT = 8769
LOG_MAX_BYTES = int(float(os.environ.get("VOPORT_LOG_MAX_MB", "5")) * 1024 * 1024)
LOG_KEEP_BYTES = max(512 * 1024, LOG_MAX_BYTES // 2)


def enforce_fd_log_cap(fd: int, max_bytes: int = LOG_MAX_BYTES, keep_bytes: int = LOG_KEEP_BYTES) -> bool:
    """Keep a redirected stdout/stderr regular log file strictly under ``max_bytes``.

    When the file exceeds ``max_bytes``, retains the newest ``keep_bytes`` (if readable)
    or truncates cleanly to 0 so long-running desktop servers never fill user disk space.
    """
    if max_bytes <= 0:
        return False
    try:
        st = os.fstat(fd)
    except OSError:
        return False
    if not stat.S_ISREG(st.st_mode) or st.st_size <= max_bytes:
        return False

    keep = max(0, min(keep_bytes, max_bytes - 1024))
    tail_bytes = b""
    if keep > 0:
        try:
            tail_bytes = os.pread(fd, keep, max(0, st.st_size - keep))
        except Exception:
            try:
                cur_pos = os.lseek(fd, 0, os.SEEK_CUR)
                os.lseek(fd, max(0, st.st_size - keep), os.SEEK_SET)
                tail_bytes = os.read(fd, keep)
                os.lseek(fd, cur_pos, os.SEEK_SET)
            except Exception:
                tail_bytes = b""
            if not tail_bytes:
                path_str = ""
                try:
                    if sys.platform == "darwin":
                        import fcntl
                        buf = fcntl.fcntl(fd, fcntl.F_GETPATH, b"\x00" * 1024)
                        path_str = buf.split(b"\x00", 1)[0].decode("utf-8", errors="ignore")
                    elif sys.platform.startswith("linux"):
                        path_str = os.readlink(f"/proc/self/fd/{fd}")
                except Exception:
                    path_str = ""
                if path_str and os.path.isfile(path_str):
                    try:
                        with open(path_str, "rb") as rf:
                            rf.seek(max(0, st.st_size - keep))
                            tail_bytes = rf.read(keep)
                    except OSError:
                        tail_bytes = b""
        if tail_bytes:
            nl = tail_bytes.find(b"\n")
            if nl != -1 and nl + 1 < len(tail_bytes):
                tail_bytes = tail_bytes[nl + 1:]

    try:
        os.ftruncate(fd, 0)
        os.lseek(fd, 0, os.SEEK_SET)
        header = f"[voport] log trimmed to stay under {max_bytes / (1024 * 1024):.1f} MB\n".encode("utf-8")
        os.write(fd, header + tail_bytes)
        return True
    except OSError:
        return False


def _start_log_cap_watchdog(max_bytes: int = LOG_MAX_BYTES, interval_sec: float = 60.0) -> None:
    """Trim redirected stdout/stderr logs on startup and periodically in the background."""
    def _check_once() -> None:
        seen_inodes: set[tuple[int, int]] = set()
        for stream in (sys.stdout, sys.stderr):
            try:
                fd = stream.fileno()
                st = os.fstat(fd)
                key = (st.st_dev, st.st_ino)
                if key in seen_inodes:
                    continue
                seen_inodes.add(key)
                enforce_fd_log_cap(fd, max_bytes=max_bytes)
            except Exception:
                continue

    _check_once()

    def _loop() -> None:
        while True:
            time.sleep(interval_sec)
            _check_once()

    threading.Thread(target=_loop, name="voport-log-cap", daemon=True).start()


class VoPortHTTPServer(ThreadingHTTPServer):
    """HTTP server that silences benign mobile client-disconnect tracebacks."""

    request_queue_size = 64
    daemon_threads = True
    allow_reuse_address = True

    _BENIGN_ERRNOS = frozenset({
        errno.EPIPE,
        errno.ECONNRESET,
        errno.ECONNABORTED,
        errno.ETIMEDOUT,
    })

    def handle_error(self, request: Any, client_address: Any) -> None:
        exc = sys.exc_info()[1]
        if isinstance(exc, (ConnectionResetError, BrokenPipeError, ConnectionAbortedError, TimeoutError, socket.timeout)):
            return
        if isinstance(exc, OSError) and getattr(exc, "errno", None) in self._BENIGN_ERRNOS:
            return
        super().handle_error(request, client_address)
MAX_RECORD_SECONDS = 180
MAX_AUDIO_BYTES = 16000 * 2 * (MAX_RECORD_SECONDS + 5)
QUOTA_CACHE_TTL_SECONDS = 50.0
MAX_HISTORY_ITEMS = 50
# Per-agent idle grace window for app-queued messages:
# Antigravity AX re-reports its own queue every poll (short grace), whereas
# WorkBuddy / CodeBuddy have no AX queue feedback so we keep a 120s grace window.
QUEUE_IDLE_GRACE_SEC = 120.0
QUEUE_IDLE_GRACE_BY_AGENT: dict[str, float] = {
    "antigravity": 4.0,
    "codex": 12.0,
    "workbuddy": 120.0,
    "codebuddy": 120.0,
}
QUEUE_MAX_AGE_SEC = 1200
HISTORY_FILE = CONVERSATION_DIR / "mobile_history.json"
AGENTS_CONFIG_FILE = (DATA_DIR / "agents.json") if getattr(sys, "frozen", False) else (ROOT / "host" / "agents.json")


def _local_tz():
    try:
        return datetime.now().astimezone().tzinfo or ZoneInfo("Asia/Shanghai")
    except Exception:
        return ZoneInfo("Asia/Shanghai")


LOCAL_TZ = _local_tz()

# Default 18-agent catalog aligned 1:1 with CC Switch's sidebar agents.
# Users can customize bundle IDs or add custom agents (e.g. Cursor, Windsurf) via host/agents.json.
DEFAULT_AGENT_CATALOG: list[dict[str, Any]] = [
    {
        "id": "codex",
        "name": "Codex",
        "vendor": "OpenAI",
        "icon": "openai",
        "bundle_id": _env_first("VOPORT_CODEX_BUNDLE_ID", "PASSPORT_CODEX_BUNDLE_ID", default="com.openai.codex"),
        "cli": "codex",
        "app_paths": ["/Applications/Codex.app", "/Applications/ChatGPT.app"],
        "has_quota": True,
        "default_enabled": True,
    },
    {
        "id": "antigravity",
        "name": "Antigravity",
        "vendor": "Google",
        "icon": "antigravity",
        "bundle_id": _env_first("VOPORT_ANTIGRAVITY_BUNDLE_ID", "PASSPORT_ANTIGRAVITY_BUNDLE_ID", default="com.google.antigravity"),
        "cli": "agy",
        "app_paths": ["/Applications/Antigravity.app"],
        "has_quota": True,
        "default_enabled": True,
    },
    {
        "id": "claude",
        "name": "Claude Code",
        "vendor": "Anthropic",
        "icon": "claude",
        "bundle_id": _env_first("VOPORT_TERMINAL_BUNDLE_ID", "PASSPORT_TERMINAL_BUNDLE_ID", default="com.apple.Terminal"),
        "cli": "claude",
        "app_paths": [],
        "has_quota": False,
        "default_enabled": False,
    },
    {
        "id": "claude-desktop",
        "name": "Claude Desktop",
        "vendor": "Anthropic",
        "icon": "claude-desktop",
        "bundle_id": _env_first("VOPORT_CLAUDE_BUNDLE_ID", "PASSPORT_CLAUDE_BUNDLE_ID", default="com.anthropic.claudefordesktop"),
        "cli": "",
        "app_paths": ["/Applications/Claude.app"],
        "has_quota": False,
        "default_enabled": False,
    },
    {
        "id": "gemini",
        "name": "Gemini CLI",
        "vendor": "Google",
        "icon": "gemini",
        "bundle_id": _env_first("VOPORT_TERMINAL_BUNDLE_ID", "PASSPORT_TERMINAL_BUNDLE_ID", default="com.apple.Terminal"),
        "cli": "gemini",
        "app_paths": [],
        "has_quota": False,
        "default_enabled": False,
    },
    {
        "id": "grokbuild",
        "name": "Grok Bot",
        "vendor": "xAI",
        "icon": "grok",
        "bundle_id": _env_first("VOPORT_GROK_BUNDLE_ID", "PASSPORT_GROK_BUNDLE_ID", default="com.anysphere.sand"),
        "cli": "grok",
        "app_paths": ["/Applications/Grok Bot.app", "/Applications/Grok.app"],
        "has_quota": False,
        "default_enabled": False,
    },
    {
        "id": "muse",
        "name": "Muse",
        "vendor": "Meta",
        "icon": "muse",
        "bundle_id": _env_first("VOPORT_MUSE_BUNDLE_ID", "PASSPORT_MUSE_BUNDLE_ID", default="com.meta.endo"),
        "cli": "muse",
        "app_paths": ["/Applications/Muse.app"],
        "has_quota": False,
        "default_enabled": False,
    },
    {
        "id": "opencode",
        "name": "OpenCode",
        "vendor": "OpenCode",
        "icon": "opencode",
        "bundle_id": _env_first("VOPORT_TERMINAL_BUNDLE_ID", "PASSPORT_TERMINAL_BUNDLE_ID", default="com.apple.Terminal"),
        "cli": "opencode",
        "app_paths": ["/Applications/OpenCode.app"],
        "has_quota": False,
        "default_enabled": False,
    },
    {
        "id": "openclaw",
        "name": "OpenClaw",
        "vendor": "OpenClaw",
        "icon": "openclaw",
        "bundle_id": _env_first("VOPORT_TERMINAL_BUNDLE_ID", "PASSPORT_TERMINAL_BUNDLE_ID", default="com.apple.Terminal"),
        "cli": "openclaw",
        "app_paths": ["/Applications/OpenClaw.app"],
        "has_quota": False,
        "default_enabled": False,
    },
    {
        "id": "hermes",
        "name": "Hermes",
        "vendor": "Nous Research",
        "icon": "hermes",
        "bundle_id": _env_first("VOPORT_HERMES_BUNDLE_ID", "PASSPORT_HERMES_BUNDLE_ID", default="com.nousresearch.hermes"),
        "cli": "hermes",
        "app_paths": ["/Applications/Hermes.app"],
        "has_quota": False,
        "default_enabled": False,
    },
    {
        "id": "pi",
        "name": "Pi",
        "vendor": "Pi",
        "icon": "pi",
        "bundle_id": _env_first("VOPORT_TERMINAL_BUNDLE_ID", "PASSPORT_TERMINAL_BUNDLE_ID", default="com.apple.Terminal"),
        "cli": "pi",
        "app_paths": [],
        "has_quota": False,
        "default_enabled": False,
    },
    {
        "id": "mcode",
        "name": "MiniMax Code",
        "vendor": "MiniMax",
        "icon": "minimax",
        "bundle_id": _env_first("VOPORT_TERMINAL_BUNDLE_ID", "PASSPORT_TERMINAL_BUNDLE_ID", default="com.apple.Terminal"),
        "cli": "mcode",
        "app_paths": [],
        "has_quota": False,
        "default_enabled": False,
    },
    {
        "id": "kimi",
        "name": "Kimi Code",
        "vendor": "Moonshot",
        "icon": "kimi",
        "bundle_id": _env_first("VOPORT_TERMINAL_BUNDLE_ID", "PASSPORT_TERMINAL_BUNDLE_ID", default="com.apple.Terminal"),
        "cli": "kimi",
        "app_paths": [],
        "has_quota": False,
        "default_enabled": False,
    },
    {
        "id": "dsh",
        "name": "DeepSeek Harness",
        "vendor": "DeepSeek",
        "icon": "deepseek",
        "bundle_id": _env_first("VOPORT_TERMINAL_BUNDLE_ID", "PASSPORT_TERMINAL_BUNDLE_ID", default="com.apple.Terminal"),
        "cli": "dsh",
        "app_paths": ["/Applications/DeepSeek Harness.app"],
        "has_quota": True,
        "default_enabled": False,
    },
    {
        "id": "omp",
        "name": "Oh My Pi",
        "vendor": "Oh My Pi",
        "icon": "omp",
        "bundle_id": _env_first("VOPORT_TERMINAL_BUNDLE_ID", "PASSPORT_TERMINAL_BUNDLE_ID", default="com.apple.Terminal"),
        "cli": "omp",
        "app_paths": [],
        "has_quota": False,
        "default_enabled": False,
    },
    {
        "id": "copilot",
        "name": "Copilot CLI",
        "vendor": "GitHub",
        "icon": "copilot",
        "bundle_id": _env_first("VOPORT_TERMINAL_BUNDLE_ID", "PASSPORT_TERMINAL_BUNDLE_ID", default="com.apple.Terminal"),
        "cli": "copilot",
        "app_paths": ["/Applications/Visual Studio Code.app"],
        "has_quota": False,
        "default_enabled": False,
    },
    {
        "id": "workbuddy",
        "name": "WorkBuddy",
        "vendor": "Tencent",
        "icon": "workbuddy",
        "bundle_id": _env_first("VOPORT_WORKBUDDY_BUNDLE_ID", "PASSPORT_WORKBUDDY_BUNDLE_ID", default="com.tencent.workbuddy.mac"),
        "cli": "workbuddy",
        "app_paths": ["/Applications/WorkBuddy.app"],
        "has_quota": True,
        "default_enabled": False,
    },
    {
        "id": "workbuddy-ai",
        "name": "WorkBuddy AI",
        "vendor": "WorkBuddy (Intl)",
        "icon": "workbuddy",
        "bundle_id": _env_first("VOPORT_WORKBUDDY_AI_BUNDLE_ID", default="com.workbuddy.workbuddy-ai"),
        "cli": "workbuddy-ai",
        "app_paths": ["/Applications/WorkBuddy AI.app"],
        "has_quota": True,
        "default_enabled": False,
    },
    {
        "id": "codebuddy",
        "name": "CodeBuddy",
        "vendor": "Tencent",
        "icon": "codebuddy",
        "bundle_id": _env_first("VOPORT_CODEBUDDY_BUNDLE_ID", "PASSPORT_CODEBUDDY_BUNDLE_ID", default="com.tencent.codebuddy"),
        "cli": "codebuddy",
        "app_paths": ["/Applications/CodeBuddy.app", "/Applications/CodeBuddy CN.app"],
        "has_quota": False,
        "default_enabled": False,
    },
    {
        "id": "zcode",
        "name": "ZCode",
        "vendor": "Z.ai",
        "icon": "zcode",
        "bundle_id": _env_first("VOPORT_TERMINAL_BUNDLE_ID", "PASSPORT_TERMINAL_BUNDLE_ID", default="com.apple.Terminal"),
        "cli": "zcode",
        "app_paths": ["/Applications/ZCode.app"],
        "has_quota": False,
        "default_enabled": False,
    },
]

LEGACY_AGENT_IDS = {
    "codex": AGENT_CODEX,
    "antigravity": AGENT_ANTIGRAVITY,
}


def host_os_name() -> str:
    sys_name = platform.system().lower()
    if sys_name == "darwin":
        return "macOS"
    if sys_name == "windows":
        return "Windows"
    return platform.system() or "Linux"


def host_display_name() -> str:
    """Return the user-friendly computer name (e.g. macOS ComputerName 'Ava的Mac mini' instead of DHCP/Tailscale hostname)."""
    env_override = _env_first("VOPORT_DEVICE_NAME", "AI_PASSPORT_DEVICE_NAME")
    if env_override:
        return env_override
    sys_name = platform.system().lower()
    if sys_name == "darwin":
        for key in ("ComputerName", "LocalHostName"):
            try:
                out = subprocess.check_output(["scutil", "--get", key], text=True, timeout=2).strip()
                if out:
                    return out
            except Exception:
                pass
    elif sys_name == "windows":
        cname = (os.environ.get("COMPUTERNAME") or "").strip()
        if cname:
            return cname
    else:
        try:
            out = subprocess.check_output(["hostnamectl", "--pretty"], text=True, timeout=2).strip()
            if out:
                return out
        except Exception:
            pass
    return socket.gethostname()


def local_lan_ips() -> list[str]:
    ips: list[str] = []
    seen: set[str] = set()

    def _add(ip: str) -> None:
        if (
            ip
            and ip not in seen
            and not ip.startswith("127.")
            and not ip.startswith("169.254.")
            and ":" not in ip
        ):
            seen.add(ip)
            ips.append(ip)

    # 1. Cross-platform outbound route IP check
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            _add(s.getsockname()[0])
    except Exception:
        pass

    # 2. Cross-platform hostname lookup
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            _add(info[4][0])
    except Exception:
        pass

    # 3. POSIX ifconfig / ip fallback (catches secondary LAN + Tailscale interfaces)
    if platform.system() != "Windows":
        try:
            out = subprocess.check_output(["ifconfig"], text=True, timeout=2)
            for line in out.splitlines():
                s = line.strip()
                if s.startswith("inet "):
                    _add(s.split()[1])
        except Exception:
            try:
                out = subprocess.check_output(["ip", "-4", "addr", "show"], text=True, timeout=2)
                for m in re.finditer(r"inet\s+(\d+\.\d+\.\d+\.\d+)/", out):
                    _add(m.group(1))
            except Exception:
                pass
    else:
        try:
            out = subprocess.check_output(
                ["ipconfig"],
                text=True,
                timeout=2,
                errors="ignore",
                **_win_no_window_kwargs(),
            )
            for m in re.finditer(r"IPv4[^:]*:\s*(\d+\.\d+\.\d+\.\d+)", out):
                _add(m.group(1))
        except Exception:
            pass

    return ips


from cli_discovery import is_windows_app_installed as _win_app_installed
from cli_discovery import resolve_binary
from version import APP_VERSION


def load_agent_catalog() -> list[dict[str, Any]]:
    catalog = [dict(item) for item in DEFAULT_AGENT_CATALOG]
    by_id = {item["id"]: item for item in catalog}
    if AGENTS_CONFIG_FILE.is_file():
        try:
            extra = json.loads(AGENTS_CONFIG_FILE.read_text(encoding="utf-8"))
            if isinstance(extra, list):
                for raw in extra:
                    if not isinstance(raw, dict) or not raw.get("id"):
                        continue
                    aid = str(raw["id"]).strip().lower()
                    if aid in by_id:
                        by_id[aid].update(raw)
                    else:
                        entry = {
                            "id": aid,
                            "name": str(raw.get("name") or aid),
                            "vendor": str(raw.get("vendor") or "Custom"),
                            "icon": str(raw.get("icon") or "terminal"),
                            "bundle_id": str(raw.get("bundle_id") or "com.apple.Terminal"),
                            "cli": str(raw.get("cli") or ""),
                            "app_paths": raw.get("app_paths") or [],
                            "has_quota": bool(raw.get("has_quota", False)),
                            "default_enabled": bool(raw.get("default_enabled", True)),
                        }
                        catalog.append(entry)
                        by_id[aid] = entry
        except Exception:
            pass

    enriched: list[dict[str, Any]] = []
    for item in catalog:
        cli_name = item.get("cli") or ""
        cli_found = bool(cli_name and resolve_binary(cli_name))
        existing_app: Path | None = None
        for p in item.get("app_paths") or []:
            cand = Path(p)
            if cand.exists():
                existing_app = cand
                break
            if sys.platform == "darwin" and str(p).startswith("/Applications/"):
                user_cand = Path.home() / "Applications" / str(p)[len("/Applications/"):]
                if user_cand.exists():
                    existing_app = user_cand
                    break
        app_found = (existing_app is not None) or _win_app_installed(item["id"])
        bundle_id = item.get("bundle_id") or ""
        if existing_app is not None and sys.platform == "darwin":
            plist_path = existing_app / "Contents" / "Info.plist"
            if plist_path.is_file():
                try:
                    import plistlib

                    plist_data = plistlib.loads(plist_path.read_bytes())
                    real_bid = str(plist_data.get("CFBundleIdentifier") or "").strip()
                    if real_bid:
                        bundle_id = real_bid
                except Exception:
                    pass
        enriched.append(
            {
                "id": item["id"],
                "name": item["name"],
                "vendor": item.get("vendor") or "",
                "icon": item.get("icon") or "terminal",
                "bundle_id": bundle_id,
                "has_quota": bool(item.get("has_quota", False)),
                "installed": bool(cli_found or app_found),
                "default_enabled": bool(item.get("default_enabled", False)),
                "capabilities": get_adapter(item["id"]).capabilities_dict(),
            }
        )
    return enriched


def find_apk_path() -> Path | None:
    """Locate the built Android APK for the phone-friendly download endpoint."""
    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "voport.apk")
    candidates.extend([
        ROOT / "android" / "build" / "voport.apk",
        Path.home() / ".voport" / "voport.apk",
    ])
    for cand in candidates:
        try:
            if cand.is_file() and cand.stat().st_size > 100_000:
                return cand
        except OSError:
            continue
    return None


def empty_workbuddy_quota() -> dict[str, Any]:
    """Neutral shape used when WorkBuddy credits have never been read."""
    return {
        "ok": False,
        "stale": True,
        "error": "WorkBuddy 积分暂不可用",
        "source": "WorkBuddy 本地服务",
        "credits": None,
        "credits_total": None,
        "credits_used": None,
        "remaining_pct": None,
        "plan": "",
        "is_paid_user": False,
        "groups": [],
    }


def format_reset_epoch(epoch: int | float | None, now: datetime | None = None) -> str:
    if not isinstance(epoch, (int, float)) or epoch <= 0:
        return "--"
    base = now or datetime.now(LOCAL_TZ)
    target = datetime.fromtimestamp(epoch, tz=LOCAL_TZ)
    if target.date() == base.date():
        return target.strftime("%H:%M")
    return target.strftime("%m/%d %H:%M")


def parse_models_from_description(desc: str | None) -> list[str]:
    if not desc:
        return []
    m = re.search(r"Models within this group:\s*(.+)$", desc.strip(), re.I)
    raw = m.group(1) if m else desc.strip()
    return [part.strip() for part in raw.split(",") if part.strip()]


def parse_antigravity_rich(payload: dict[str, Any], now: datetime | None = None) -> dict[str, Any]:
    if not isinstance(payload, dict) or payload.get("status") != "SUCCESS":
        raise ValueError("Antigravity usage request failed")
    data = (payload.get("command") or {}).get("data") or {}
    raw_groups = data.get("groups") or []
    if not isinstance(raw_groups, list):
        raise ValueError("Missing Antigravity quota groups")

    groups: list[dict[str, Any]] = []
    for group in raw_groups:
        if not isinstance(group, dict):
            continue
        raw_name = str(group.get("name") or "").strip()
        lower = raw_name.lower()
        if "gemini" in lower:
            gid = "gemini"
            display_name = "Gemini Models"
        elif "claude" in lower or "gpt" in lower:
            gid = "claude_gpt"
            display_name = "Claude & GPT"
        else:
            gid = re.sub(r"[^a-z0-9]+", "_", lower).strip("_") or "other"
            display_name = raw_name or "Other Models"

        models = parse_models_from_description(group.get("description"))
        windows: list[dict[str, Any]] = []
        for bucket in group.get("buckets") or []:
            if not isinstance(bucket, dict):
                continue
            win = bucket.get("window")
            if win == "weekly":
                wid = "weekly"
                wlabel = "周额度"
                duration_mins = 10080
            elif win == "5h":
                wid = "5h"
                wlabel = "5 小时窗口"
                duration_mins = 300
            else:
                wid = str(win or bucket.get("id") or "window")
                wlabel = str(bucket.get("name") or wid)
                duration_mins = None

            disabled = bool(bucket.get("disabled"))
            if disabled:
                windows.append(
                    {
                        "id": wid,
                        "label": wlabel,
                        "duration_mins": duration_mins,
                        "disabled": True,
                        "remaining_pct": None,
                        "used_pct": None,
                        "reset_epoch": None,
                        "reset_label": "--",
                        "description": bucket.get("description") or "",
                    }
                )
                continue

            frac = bucket.get("remaining_fraction")
            if isinstance(frac, bool) or not isinstance(frac, (int, float)) or not (0 <= frac <= 1):
                raise ValueError("Invalid remaining quota fraction")
            remaining_pct = round(float(frac) * 100.0, 1)
            used_pct = round(max(0.0, min(100.0, 100.0 - remaining_pct)), 1)

            reset_iso = bucket.get("reset_time")
            reset_epoch: int | None = None
            if isinstance(reset_iso, str) and reset_iso.strip():
                try:
                    dt = datetime.fromisoformat(reset_iso.replace("Z", "+00:00"))
                    if dt.timestamp() > 0:
                        reset_epoch = int(dt.timestamp())
                except ValueError:
                    reset_epoch = None

            reset_label = format_reset_epoch(reset_epoch, now=now)
            if remaining_pct >= 99.95 and reset_label == "--":
                reset_label = "已满额"

            windows.append(
                {
                    "id": wid,
                    "label": wlabel,
                    "duration_mins": duration_mins,
                    "disabled": False,
                    "remaining_pct": remaining_pct,
                    "used_pct": used_pct,
                    "reset_epoch": reset_epoch,
                    "reset_label": reset_label,
                    "description": bucket.get("description") or "",
                }
            )

        order = {"weekly": 0, "5h": 1}
        windows.sort(key=lambda w: order.get(w["id"], 9))
        groups.append(
            {
                "id": gid,
                "name": display_name,
                "raw_name": raw_name,
                "models": models,
                "windows": windows,
            }
        )

    return {
        "ok": True,
        "stale": False,
        "error": None,
        "source": "Antigravity CLI",
        "note": data.get("description") or "",
        "groups": groups,
    }


def parse_codex_rich(payload: dict[str, Any], now: datetime | None = None) -> dict[str, Any]:
    rl = (payload or {}).get("rateLimits") or {}
    windows: list[dict[str, Any]] = []
    for key in ("primary", "secondary"):
        w = rl.get(key)
        if not isinstance(w, dict):
            continue
        used = w.get("usedPercent")
        if isinstance(used, bool) or not isinstance(used, (int, float)):
            continue
        used_pct = round(max(0.0, min(100.0, float(used))), 1)
        remaining_pct = round(max(0.0, min(100.0, 100.0 - used_pct)), 1)
        mins = w.get("windowDurationMins")
        if mins == 10080:
            label = "周额度"
        elif mins == 300:
            label = "5 小时窗口"
        elif isinstance(mins, int) and mins > 0:
            label = f"{mins // 60} 小时窗口" if mins % 60 == 0 else f"{mins} 分钟窗口"
        else:
            label = "主额度" if key == "primary" else "副额度"

        reset_epoch = w.get("resetsAt")
        if not isinstance(reset_epoch, (int, float)) or reset_epoch <= 0:
            reset_epoch = None
        else:
            reset_epoch = int(reset_epoch)
        reset_label = format_reset_epoch(reset_epoch, now=now)
        if remaining_pct >= 99.95 and reset_label == "--":
            reset_label = "已满额"

        windows.append(
            {
                "id": key,
                "label": label,
                "duration_mins": mins,
                "disabled": False,
                "remaining_pct": remaining_pct,
                "used_pct": used_pct,
                "reset_epoch": reset_epoch,
                "reset_label": reset_label,
            }
        )

    credits_raw = rl.get("credits") or {}
    balance_num: float | None = None
    raw_bal = credits_raw.get("balance")
    if raw_bal is not None:
        try:
            balance_num = round(float(raw_bal), 2)
        except (TypeError, ValueError):
            balance_num = None

    return {
        "ok": True,
        "stale": False,
        "error": None,
        "source": "Codex app-server",
        "plan_type": rl.get("planType") or "codex",
        "ordinary_usage_allowed": bool(payload.get("ordinaryUsageAllowed", True)),
        "spend_control_reached": bool(rl.get("spendControlReached", False)),
        "rate_limit_reached_type": rl.get("rateLimitReachedType"),
        "windows": windows,
        "credits": {
            "has_credits": bool(credits_raw.get("hasCredits", False)),
            "unlimited": bool(credits_raw.get("unlimited", False)),
            "balance": balance_num,
        },
    }


LOCALHOST_ADDRS = frozenset({"127.0.0.1", "::1", "::ffff:127.0.0.1"})


def is_localhost_request(client_ip: str | None, headers: Any) -> bool:
    """Strictly verify the request originates from localhost without proxy forwarding."""
    if (client_ip or "").strip() not in LOCALHOST_ADDRS:
        return False
    if headers is not None and headers.get("X-Forwarded-For") is not None:
        return False
    return True


def _create_desktop_injector() -> Any:
    sys_name = platform.system()
    if sys_name == "Darwin":
        return MacChatInjector()
    if sys_name == "Windows":
        try:
            from win_injector import WindowsChatInjector

            return WindowsChatInjector()
        except ImportError:
            return None
    return None


def _check_model_files_ready() -> bool:
    """Return True if offline ASR model files are available on disk."""
    try:
        import model_downloader

        status = model_downloader.check_models_status()
        if isinstance(status, dict) and "ready" in status:
            return bool(status["ready"])
    except Exception:
        pass
    models_dir_env = _env_first("VOPORT_MODELS_DIR", "AI_PASSPORT_MODELS_DIR")
    models_dir = Path(models_dir_env).expanduser() if models_dir_env else (ROOT / "models")
    sv_dir = models_dir / "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17"
    sv_ok = (sv_dir / "tokens.txt").is_file() and (
        (sv_dir / "model.int8.onnx").is_file() or (sv_dir / "model.onnx").is_file()
    )
    vad_ok = (models_dir / "silero_vad.onnx").is_file()
    whisper_ok = (models_dir / "ggml-base.bin").is_file()
    return (sv_ok and vad_ok) or whisper_ok


def resolve_startup_token(cli_token: str = "", auto_token: bool = False) -> str:
    """Resolve auth token: explicit CLI/env > persisted file > auto-create when requested."""
    explicit = (cli_token or "").strip()
    if explicit:
        return explicit
    persisted = pairing.load_or_create_token(auto_create=auto_token)
    return (persisted or "").strip()


def _resolve_web_app_dir() -> Path | None:
    """Locate the offline mobile web bundle (PyInstaller sys._MEIPASS/web_app or dev www/)."""
    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "web_app")
    candidates.extend([
        Path(__file__).resolve().parent.parent / "web_app",
        ROOT / "android" / "app" / "src" / "main" / "assets" / "www",
    ])
    for d in candidates:
        if (d / "index.html").is_file():
            return d.resolve()
    return None


def _build_web_app_manifest() -> bytes:
    payload = {
        "name": "VoPort AI",
        "short_name": "VoPort",
        "description": "Local-first remote control for AI coding agents",
        "start_url": "/m/",
        "scope": "/m/",
        "display": "standalone",
        "orientation": "portrait",
        "background_color": "#0c1014",
        "theme_color": "#0c1014",
        "icons": [
            {
                "src": "/m/assets/icons/app-icon-cerulean.png",
                "sizes": "512x512",
                "type": "image/png",
                "purpose": "any maskable",
            }
        ],
    }
    return json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")


def render_pair_page_html(info: dict[str, Any]) -> str:
    """Render self-contained offline HTML pairing page for localhost browsers."""
    name_esc = html.escape(str(info.get("name") or ""))
    os_esc = html.escape(str(info.get("os") or ""))
    port_int = int(info.get("port") or DEFAULT_HTTP_PORT)
    hosts: list[str] = [str(h) for h in (info.get("hosts") or [])]
    uri_esc = html.escape(str(info.get("uri") or ""))
    svg_raw = str(info.get("svg") or "")
    web_svg_raw = str(info.get("web_svg") or "")
    apk_url = str(info.get("apk_url") or "https://github.com/Voport/voport-ai/releases/latest")
    apk_url_esc = html.escape(apk_url)
    apk_svg_raw = str(info.get("apk_svg") or "") or pairing.render_svg_qr(apk_url)
    auth_required = bool(info.get("auth_required"))
    token_esc = html.escape(str(info.get("token") or ""))

    selected_host = str(info.get("selected_host") or (hosts[0] if hosts else ""))
    host_chips = []
    for h in hosts:
        h_esc = html.escape(h)
        if pairing.is_tailscale_ip(h):
            tag = '<span class="tag tag-ts">Tailscale</span>'
        elif pairing.is_private_lan_ip(h):
            tag = '<span class="tag tag-lan">局域网</span>'
        else:
            tag = '<span class="tag">网络</span>'
        is_sel = (h == selected_host)
        sel_style = ' style="cursor:pointer;border-color:#0284c7;background:rgba(2,132,199,0.08);"' if is_sel else ' style="cursor:pointer;"'
        sel_badge = '<span class="tag" style="background:#0284c7;color:#fff;margin-left:4px;">当前网页码</span>' if is_sel else ''
        host_chips.append(
            f'<div class="host-row" data-select-host="{h_esc}" role="button" tabindex="0" title="点击切换网页直连码使用的地址"{sel_style}>'
            f'<code>{h_esc}:{port_int}</code><span>{tag}{sel_badge}</span></div>'
        )
    hosts_html = "".join(host_chips) if host_chips else '<div class="muted">未检测到局域网 IP</div>'

    status_class = "badge-ok" if auth_required else "badge-warn"
    status_text = "已开启访问令牌认证" if auth_required else "未开启令牌（兼容模式）"
    token_display = token_esc if auth_required else "（未启用，局域网设备可直接连接）"

    apk_svg_blue = pairing.render_svg_qr(apk_url, dark="#0284c7", light="#ffffff", logo=False)
    sys_fix_label = "放行局域网防火墙" if os_esc == "Windows" else ("检查辅助功能权限" if os_esc == "macOS" else "检测环境")

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>VoPort AI — {name_esc}</title>
<style>
  :root {{
    color-scheme: light dark;
    --sidebar-bg: #f3f4f6;
    --canvas: #ffffff;
    --surface: #ffffff;
    --surface-subtle: #f5f6f8;
    --surface-inset: #f0f2f5;
    --ink: #111318;
    --ink-2: #4b5262;
    --ink-3: #7a8394;
    --muted: #7a8394;
    --line: rgba(17, 19, 24, 0.08);
    --line-strong: rgba(17, 19, 24, 0.14);
    --accent: #0284c7;
    --accent-hover: #0369a1;
    --accent-soft: rgba(2, 132, 199, 0.10);
    --ok: #15803d;
    --ok-ink: #15803d;
    --ok-dot: #22c55e;
    --ok-soft: rgba(21, 128, 61, 0.10);
    --warn: #b45309;
    --warn-soft: rgba(180, 83, 9, 0.10);
    --danger: #be123c;
    --danger-soft: rgba(190, 18, 60, 0.09);
    --card-shadow: 0 0 0 1px rgba(17, 19, 24, 0.07), 0 1px 2px rgba(17, 19, 24, 0.04);
    --seg-shadow: 0 1px 2px rgba(17, 19, 24, 0.08), 0 0 0 1px rgba(17, 19, 24, 0.04);
    --font: -apple-system, BlinkMacSystemFont, "SF Pro Text", "PingFang SC", "Segoe UI", sans-serif;
    --mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  }}
  @media (prefers-color-scheme: dark) {{
    :root:not([data-theme="light"]) {{
      --sidebar-bg: #0f1218;
      --canvas: #141820;
      --surface: #1a1f29;
      --surface-subtle: #1f2532;
      --surface-inset: #10131a;
      --ink: #f2f4f8;
      --ink-2: #9aa3b2;
      --ink-3: #6c7585;
      --muted: #6c7585;
      --line: rgba(255, 255, 255, 0.07);
      --line-strong: rgba(255, 255, 255, 0.14);
      --accent: #38bdf8;
      --accent-hover: #7dd3fc;
      --accent-soft: rgba(56, 189, 248, 0.14);
      --ok: #4ade80;
      --ok-ink: #4ade80;
      --ok-dot: #4ade80;
      --ok-soft: rgba(74, 222, 128, 0.12);
      --warn: #fbbf24;
      --warn-soft: rgba(251, 191, 36, 0.12);
      --danger: #fb7185;
      --danger-soft: rgba(251, 113, 133, 0.12);
      --card-shadow: 0 0 0 1px rgba(255, 255, 255, 0.08);
      --seg-shadow: 0 0 0 1px rgba(255, 255, 255, 0.10), 0 2px 6px rgba(0, 0, 0, 0.35);
    }}
  }}
  :root[data-theme="dark"] {{
    --sidebar-bg: #0f1218;
    --canvas: #141820;
    --surface: #1a1f29;
    --surface-subtle: #1f2532;
    --surface-inset: #10131a;
    --ink: #f2f4f8;
    --ink-2: #9aa3b2;
    --ink-3: #6c7585;
    --muted: #6c7585;
    --line: rgba(255, 255, 255, 0.07);
    --line-strong: rgba(255, 255, 255, 0.14);
    --accent: #38bdf8;
    --accent-hover: #7dd3fc;
    --accent-soft: rgba(56, 189, 248, 0.14);
    --ok: #4ade80;
    --ok-ink: #4ade80;
    --ok-dot: #4ade80;
    --ok-soft: rgba(74, 222, 128, 0.12);
    --warn: #fbbf24;
    --warn-soft: rgba(251, 191, 36, 0.12);
    --danger: #fb7185;
    --danger-soft: rgba(251, 113, 133, 0.12);
    --card-shadow: 0 0 0 1px rgba(255, 255, 255, 0.08);
    --seg-shadow: 0 0 0 1px rgba(255, 255, 255, 0.10), 0 2px 6px rgba(0, 0, 0, 0.35);
  }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    font-family: var(--font);
    font-size: 14px;
    line-height: 1.5;
    background: var(--canvas);
    color: var(--ink);
    min-height: 100vh;
    -webkit-font-smoothing: antialiased;
  }}
  .app-layout {{ display: flex; flex-direction: column; min-height: 100vh; }}
  .app-body {{ flex: 1; display: grid; grid-template-columns: 224px minmax(0, 1fr); min-height: 0; }}
  .sidebar {{
    background: var(--sidebar-bg);
    border-right: 1px solid var(--line);
    padding: 20px 14px 16px;
    display: flex;
    flex-direction: column;
    position: sticky;
    top: 0;
    height: calc(100vh - 46px);
  }}
  .brand {{ display: flex; align-items: center; gap: 10px; padding: 4px 8px 20px; }}
  .brand-svg {{ width: 26px; height: 26px; color: var(--ink); flex-shrink: 0; display: block; }}
  .brand-meta {{ min-width: 0; }}
  .brand-name {{ font-size: 14.5px; font-weight: 700; letter-spacing: -0.02em; line-height: 1.2; display: flex; align-items: center; gap: 6px; }}
  .live-dot {{ width: 6.5px; height: 6.5px; border-radius: 50%; background: var(--ok-dot); flex-shrink: 0; }}
  .brand-host {{ font-size: 11.5px; color: var(--ink-3); font-variant-numeric: tabular-nums; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; margin-top: 1px; }}
  .side-nav {{ display: flex; flex-direction: column; gap: 3px; flex: 1; }}
  .side-nav .nav-item {{
    width: 100%; border: none; background: transparent; color: var(--ink-2);
    font-family: inherit; font-size: 13.5px; font-weight: 500;
    padding: 9px 12px; border-radius: 9px; cursor: pointer;
    display: flex; align-items: center; justify-content: flex-start; gap: 10px; text-align: left;
    transition: background 0.14s ease, color 0.14s ease;
  }}
  .side-nav .nav-item svg {{ width: 17px; height: 17px; flex-shrink: 0; opacity: 0.72; }}
  .side-nav .nav-item:hover {{ background: rgba(128, 138, 156, 0.09); color: var(--ink); }}
  .side-nav .nav-item.active {{ background: var(--surface); color: var(--ink); font-weight: 600; box-shadow: var(--seg-shadow); }}
  .side-nav .nav-item.active svg {{ opacity: 1; color: var(--accent); }}
  .nav-pill-badge {{
    margin-left: auto; font-size: 10.5px; font-weight: 700; font-variant-numeric: tabular-nums;
    padding: 1px 6px; border-radius: 999px; background: var(--accent-soft); color: var(--accent);
    line-height: 1.35;
  }}
  .lang-btn {{
    min-width: 32px; height: 28px; padding: 0 7px; border-radius: 7px; border: 1px solid var(--line);
    background: var(--surface); color: var(--ink-2); font-family: var(--mono); font-size: 11px; font-weight: 700;
    display: inline-grid; place-items: center; cursor: pointer;
  }}
  .lang-btn:hover {{ color: var(--ink); border-color: var(--line-strong); }}
  .console-item-row {{
    display: flex; align-items: center; justify-content: space-between; gap: 10px;
    padding: 8px 10px; border-radius: 10px; background: var(--surface-subtle); border: 1px solid var(--line);
  }}
  .app-statusbar {{
    position: sticky; bottom: 0; z-index: 20;
    background: var(--sidebar-bg); border-top: 1px solid var(--line);
    padding: 8px 18px; min-height: 46px;
    display: flex; align-items: center; justify-content: space-between; gap: 16px;
  }}
  .status-ready-group {{
    display: flex; align-items: center; gap: 10px; min-width: 0; flex: 1;
  }}
  .ready-label {{
    font-size: 11.5px; font-weight: 600; color: var(--ink-3);
    white-space: nowrap; display: inline-flex; align-items: center; gap: 6px; flex-shrink: 0;
  }}
  .agent-chips {{
    display: flex; align-items: center; flex-wrap: nowrap; gap: 6px;
    overflow-x: auto; scrollbar-width: none; padding: 1px 0;
  }}
  .agent-chips::-webkit-scrollbar {{ display: none; }}
  .agent-icon-pill {{
    width: 26px; height: 26px; border-radius: 7px; background: var(--surface);
    border: 1px solid var(--line); display: grid; place-items: center; flex-shrink: 0;
  }}
  .agent-icon-pill img {{ width: 16px; height: 16px; object-fit: contain; display: block; }}
  @media (prefers-color-scheme: dark) {{
    :root:not([data-theme="light"]) .agent-icon-pill img.mono-icon {{ filter: invert(1) brightness(1.15); }}
  }}
  :root[data-theme="dark"] .agent-icon-pill img.mono-icon {{ filter: invert(1) brightness(1.15); }}
  .status-meta-group {{ display: flex; align-items: center; gap: 8px; flex-shrink: 0; }}
  .ver-btn {{ border: none; background: transparent; color: var(--ink-3); font-family: var(--mono); font-size: 11.5px; font-weight: 600; cursor: pointer; padding: 4px 6px; border-radius: 6px; }}
  .ver-btn:hover {{ background: rgba(128, 138, 156, 0.1); color: var(--ink); }}
  .star-mini-link {{
    display: inline-flex; align-items: center; gap: 4px; padding: 3px 8px; border-radius: 999px;
    font-size: 11.5px; font-weight: 600; text-decoration: none;
    color: #d97706; background: rgba(245, 158, 11, 0.12); border: 1px solid rgba(245, 158, 11, 0.28);
    transition: background 140ms ease, transform 120ms ease;
  }}
  .star-mini-link:hover {{ background: rgba(245, 158, 11, 0.22); }}
  .star-cta-btn {{
    border: 1px solid rgba(245, 158, 11, 0.42); background: rgba(245, 158, 11, 0.14); color: #d97706;
    font-family: inherit; font-size: 12px; font-weight: 700; padding: 6px 12px; border-radius: 8px;
    cursor: pointer; white-space: nowrap; text-decoration: none; display: inline-flex; align-items: center; gap: 5px;
  }}
  .star-cta-btn:hover {{ background: rgba(245, 158, 11, 0.24); }}
  html[data-theme="dark"] .star-mini-link,
  html[data-theme="dark"] .star-cta-btn {{ color: #fbbf24; }}
  .theme-btn {{ width: 28px; height: 28px; border-radius: 7px; border: 1px solid var(--line); background: var(--surface); color: var(--ink-2); display: grid; place-items: center; cursor: pointer; }}
  .theme-btn:hover {{ color: var(--ink); border-color: var(--line-strong); }}

  .main-stage {{ padding: 36px 40px; display: flex; flex-direction: column; justify-content: center; min-width: 0; }}
  .main-stage.top-align {{ justify-content: flex-start; }}
  .view {{ display: none; width: 100%; max-width: 680px; margin: 0 auto; }}
  .view.active {{ display: block; }}

  .connect-shell {{ max-width: 520px; margin: 0 auto; display: flex; flex-direction: column; align-items: center; }}
  .mode-pill {{ display: inline-grid; grid-template-columns: 1fr 1fr; background: var(--surface-subtle); padding: 3px; border-radius: 10px; gap: 3px; margin-bottom: 22px; }}
  .mode-btn {{
    border: none; background: transparent; color: var(--ink-2); font-family: inherit;
    font-size: 13px; font-weight: 600; padding: 7px 18px; border-radius: 7px; cursor: pointer;
    display: inline-flex; align-items: center; justify-content: center; gap: 6px; white-space: nowrap;
  }}
  .mode-btn.active {{ background: var(--surface); color: var(--ink); box-shadow: var(--seg-shadow); }}
  .mode-rec {{ font-size: 10px; font-weight: 700; padding: 1px 6px; border-radius: 999px; background: var(--accent-soft); color: var(--accent); }}

  .qr-stage {{
    background: var(--surface); border-radius: 22px; box-shadow: var(--card-shadow);
    padding: 20px; display: flex; flex-direction: column; align-items: center; width: 100%; max-width: 340px;
  }}
  .qr-mat {{ background: #ffffff; border-radius: 14px; padding: 8px; border: 1px solid rgba(17, 19, 24, 0.06); width: 240px; height: 240px; display: grid; place-items: center; }}
  #qr-box, #qr-box svg {{ width: 100%; height: 100%; display: block; }}
  .qr-hint {{ margin-top: 14px; font-size: 12.5px; color: var(--ink-2); text-align: center; line-height: 1.5; }}
  .qr-hint strong {{ color: var(--ink); font-weight: 600; }}
  .uri-box {{
    margin-top: 14px; width: 100%; display: flex; align-items: center; gap: 6px;
    background: var(--surface-inset); border: 1px solid var(--line); border-radius: 9px; padding: 4px 4px 4px 10px;
  }}
  .uri-input {{
    flex: 1; min-width: 0; border: none; background: transparent; color: var(--ink-3);
    font-family: var(--mono); font-size: 11.5px; outline: none;
  }}

  .apk-install-bar {{
    margin-top: 18px; width: 100%; max-width: 340px; background: var(--surface-subtle);
    border: 1px solid var(--line); border-radius: 14px; padding: 12px 14px;
    display: flex; align-items: center; justify-content: space-between; gap: 12px;
  }}
  .apk-left {{ display: flex; align-items: center; gap: 10px; min-width: 0; }}
  .apk-icon {{ width: 32px; height: 32px; border-radius: 9px; background: var(--surface); border: 1px solid var(--line); color: var(--ok); display: grid; place-items: center; flex-shrink: 0; }}
  .apk-title {{ font-size: 13px; font-weight: 600; color: var(--ink); line-height: 1.25; }}
  .apk-sub {{ font-size: 11.5px; color: var(--ink-3); font-variant-numeric: tabular-nums; }}
  .apk-actions {{ display: flex; align-items: center; gap: 6px; flex-shrink: 0; }}
  .apk-qr-panel {{
    display: none; margin-top: 10px; width: 100%; max-width: 340px; background: var(--surface);
    border-radius: 16px; box-shadow: var(--card-shadow); padding: 14px; align-items: center; gap: 12px;
  }}
  .apk-qr-panel.open {{ display: flex; }}
  .apk-qr-box {{ width: 104px; height: 104px; flex: 0 0 104px; background: #fff; border-radius: 10px; padding: 5px; border: 1px solid rgba(2, 132, 199, 0.22); }}
  .apk-qr-box svg {{ width: 100%; height: 100%; display: block; }}
  .apk-qr-info {{ flex: 1; min-width: 0; }}
  .apk-qr-info h4 {{ font-size: 13px; font-weight: 700; margin-bottom: 4px; }}
  .apk-qr-info p {{ font-size: 12px; color: var(--ink-2); margin-bottom: 8px; line-height: 1.45; }}

  .page-heading {{ font-size: 18px; font-weight: 700; letter-spacing: -0.02em; margin-bottom: 20px; }}
  .section-group {{ margin-bottom: 24px; }}
  .group-head {{ display: flex; align-items: baseline; justify-content: space-between; padding: 0 2px 8px; }}
  .group-title {{ font-size: 12px; font-weight: 600; color: var(--ink-3); }}
  .list-card {{ background: var(--surface); border-radius: 14px; box-shadow: var(--card-shadow); overflow: hidden; }}
  .list-row {{ display: flex; align-items: center; justify-content: space-between; gap: 16px; padding: 14px 16px; border-bottom: 1px solid var(--line); flex-wrap: wrap; }}
  .list-row:last-child {{ border-bottom: none; }}
  .row-main {{ min-width: 0; flex: 1; }}
  .row-title {{ font-size: 13.5px; font-weight: 600; color: var(--ink); display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }}
  .row-desc {{ font-size: 12px; color: var(--ink-2); margin-top: 2px; }}
  .row-actions {{ display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }}
  .list-body-pad {{ padding: 12px 16px 14px; }}

  button, .btn, .link-btn {{
    border: 1px solid var(--line-strong); background: var(--surface); color: var(--ink);
    font-family: inherit; font-size: 12px; font-weight: 600; padding: 6px 11px; border-radius: 7px;
    cursor: pointer; white-space: nowrap; text-decoration: none; display: inline-flex; align-items: center; justify-content: center;
  }}
  button:hover, .btn:hover {{ background: var(--surface-subtle); }}
  button.primary, .btn-primary {{ border-color: transparent; background: var(--accent); color: #fff; }}
  button.primary:hover, .btn-primary:hover {{ background: var(--accent-hover); }}
  button.danger {{ border-color: transparent; background: var(--danger-soft); color: var(--danger); }}
  select.mirror-select {{
    font-family: inherit; font-size: 12px; color: var(--ink); background: var(--surface-inset);
    border: 1px solid var(--line-strong); border-radius: 7px; padding: 5px 9px;
  }}
  .badge {{ font-size: 11px; font-weight: 600; padding: 1px 7px; border-radius: 999px; background: var(--surface-subtle); color: var(--ink-2); }}
  .badge-ok {{ background: var(--ok-soft); color: var(--ok); }}
  .badge-warn {{ background: var(--warn-soft); color: var(--warn); }}
  .host-list {{ display: flex; flex-direction: column; gap: 6px; margin-top: 8px; }}
  .host-row {{
    display: flex; align-items: center; justify-content: space-between; gap: 8px;
    padding: 6px 10px; border-radius: 8px; border: 1px solid var(--line); background: var(--surface-subtle); font-size: 12px;
  }}
  .host-row code {{ font-family: var(--mono); color: var(--ink); }}
  .tag {{ font-size: 10.5px; font-weight: 600; padding: 1px 6px; border-radius: 6px; background: var(--surface); color: var(--ink-2); border: 1px solid var(--line); }}
  .tag-lan {{ color: var(--ok); }}
  .tag-ts {{ color: var(--accent); }}
  .progress-wrap {{ width: 100%; margin-top: 8px; }}
  .progress-track {{ height: 6px; border-radius: 99px; background: var(--surface-inset); overflow: hidden; }}
  .progress-fill {{ height: 100%; width: 0%; background: var(--accent); transition: width 0.2s ease; }}
  .progress-meta {{ display: flex; justify-content: space-between; font-size: 11.5px; color: var(--ink-3); margin-top: 4px; }}
  .toast {{
    position: fixed; bottom: 58px; left: 50%; transform: translateX(-50%);
    background: var(--ink); color: var(--surface); padding: 7px 14px; border-radius: 999px;
    font-size: 12px; font-weight: 600; z-index: 50; opacity: 0; pointer-events: none; transition: opacity 0.18s ease;
    box-shadow: 0 6px 20px rgba(0, 0, 0, 0.18);
  }}
  .toast.is-error {{ background: var(--danger); color: #ffffff; }}
  .toast:not(:empty) {{ opacity: 1; }}
  @media (max-width: 760px) {{
    .app-body {{ grid-template-columns: 1fr; }}
    .sidebar {{ height: auto; position: static; border-right: none; border-bottom: 1px solid var(--line); padding: 14px; }}
    .side-nav {{ flex-direction: row; }}
    .side-nav .nav-item {{ justify-content: center; }}
    .app-statusbar {{ padding: 8px 12px; }}
    .ready-label {{ display: none; }}
    .main-stage {{ padding: 24px 16px; }}
  }}
</style>
</head>
<body>
<div class="app-layout">
  <div class="app-body">
  <aside class="sidebar">
    <div class="brand">
      <svg class="brand-svg" viewBox="0 0 36 36" fill="none" aria-hidden="true">
        <rect x="3" y="15" width="4" height="10" rx="2" fill="currentColor"/>
        <rect x="9" y="10" width="4" height="18" rx="2" fill="currentColor"/>
        <rect x="15" y="7" width="4" height="24" rx="2" fill="currentColor"/>
        <rect x="21" y="11" width="4" height="17" rx="2" fill="currentColor"/>
        <rect x="27" y="17" width="4" height="10" rx="2" fill="currentColor"/>
        <path d="M34 3L22 8.5L27.6 10.7L29.8 16L34 3Z" fill="currentColor"/>
      </svg>
      <div class="brand-meta">
        <div class="brand-name"><span>VoPort AI</span><span class="live-dot" title="运行中"></span></div>
        <div class="brand-host" id="host-name">{name_esc} · :{port_int}</div>
      </div>
    </div>

    <nav class="side-nav" role="tablist" aria-orientation="vertical">
      <button type="button" class="nav-item active" data-pair-nav="connect" role="tab" aria-selected="true">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
          <rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/>
          <rect x="3" y="14" width="7" height="7" rx="1.5"/><path d="M14 14h3v3h-3zM20 14v3M14 20h6"/>
        </svg>
        <span data-i18n="nav_connect">连接手机</span>
      </button>
      <button type="button" class="nav-item" data-pair-nav="balances" role="tab" aria-selected="false">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
          <rect x="2" y="5" width="20" height="14" rx="2.5"/><path d="M2 10h20M16 14h2"/>
        </svg>
        <span data-i18n="nav_balances">余额与中转</span>
        <span class="nav-pill-badge" id="nav-badge-balances" style="display:none;">0</span>
      </button>
      <button type="button" class="nav-item" data-pair-nav="devices" role="tab" aria-selected="false">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
          <rect x="6" y="2" width="12" height="20" rx="2.5"/><path d="M11 18h2"/>
        </svg>
        <span data-i18n="nav_devices">设备与队列</span>
        <span class="nav-pill-badge" id="nav-badge-devices" style="display:none;">0</span>
      </button>
      <button type="button" class="nav-item" data-pair-nav="settings" role="tab" aria-selected="false">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
          <circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/>
        </svg>
        <span data-i18n="nav_settings">本机设置</span>
      </button>
    </nav>
  </aside>

  <main class="main-stage" id="pair-main-stage">
    <section id="view-connect" class="view active" aria-label="扫码配对">
      <div class="connect-shell">
        <div class="mode-pill" role="tablist">
          <button type="button" id="qr-tab-web" class="mode-btn"><span>浏览器直连</span><span class="mode-rec">iOS</span></button>
          <button type="button" id="qr-tab-app" class="mode-btn active"><span>App 扫码</span></button>
        </div>
        <div class="qr-stage">
          <div class="qr-mat"><div id="qr-box">{svg_raw}</div></div>
          <div class="qr-hint" id="qr-hint">打开手机 <strong>VoPort App</strong> → 扫码连接电脑</div>
          <div class="uri-box">
            <input id="pair-uri" class="uri-input" type="text" readonly value="{uri_esc}" aria-label="配对链接">
            <button type="button" id="copy-btn">复制</button>
          </div>
        </div>

        <div class="apk-install-bar">
          <div class="apk-left">
            <div class="apk-icon" aria-hidden="true">
              <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/>
              </svg>
            </div>
            <div>
              <div class="apk-title">Android 客户端</div>
              <div class="apk-sub">GitHub Latest · v{html.escape(APP_VERSION)}</div>
            </div>
          </div>
          <div class="apk-actions">
            <a class="btn" href="{apk_url_esc}" target="_blank" rel="noopener">下载</a>
            <button type="button" class="btn primary" id="apk-qr-toggle-btn">扫码装</button>
          </div>
        </div>
        <div class="apk-qr-panel" id="apk-qr-panel">
          <div class="apk-qr-box" id="apk-qr-box">{apk_svg_blue}</div>
          <div class="apk-qr-info">
            <h4>扫码获取最新 APK</h4>
            <p>安卓浏览器扫此蓝色码，直达 GitHub Releases 下载安装。</p>
            <button type="button" id="copy-apk-url-btn" data-url="{apk_url_esc}">复制链接</button>
          </div>
        </div>
      </div>
    </section>

    <section id="view-balances" class="view" aria-label="余额与中转">
      <h1 class="page-heading" data-i18n="h_balances">余额与中转</h1>
      <div class="section-group">
        <div class="group-head">
          <span class="group-title" data-i18n="g_balances">自定义余额与 API 中转站（本地 SQLite · 密钥仅存本机）</span>
          <span id="qp-count-badge" class="badge">0 个已配置</span>
        </div>
        <div class="list-card">
          <div class="list-body-pad" id="qp-list" style="display:flex;flex-direction:column;gap:8px;">
            <span style="font-size:12px;color:var(--ink-3);" data-i18n="qp_empty">暂未配置自定义余额源，可添加 DeepSeek、OpenRouter、硅基流动或任意 One API / New API 中转站</span>
          </div>
          <div class="list-row" style="border-top:1px solid var(--line);flex-direction:column;align-items:stretch;gap:8px;">
            <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
              <select id="qp-template" class="mirror-select" aria-label="选择模板">
                <option value="deepseek">DeepSeek 官方 (CNY)</option>
                <option value="openrouter">OpenRouter (USD)</option>
                <option value="siliconflow">硅基流动 SiliconFlow (CNY)</option>
                <option value="newapi">One API / New API 中转站</option>
                <option value="custom">自定义 HTTP JSON 接口</option>
              </select>
              <input id="qp-name" type="text" placeholder="显示名称（如 DeepSeek / 我的中转站）" style="font-family:inherit;font-size:12px;padding:6px 9px;border-radius:7px;border:1px solid var(--line-strong);background:var(--surface-inset);color:var(--ink);">
            </div>
            <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
              <input id="qp-url" type="text" placeholder="接口地址（官方模板可留空）" style="font-family:var(--mono);font-size:11.5px;padding:6px 9px;border-radius:7px;border:1px solid var(--line-strong);background:var(--surface-inset);color:var(--ink);">
              <input id="qp-key" type="password" placeholder="API Key / Token（仅存本机）" style="font-family:var(--mono);font-size:11.5px;padding:6px 9px;border-radius:7px;border:1px solid var(--line-strong);background:var(--surface-inset);color:var(--ink);">
            </div>
            <div id="qp-custom-row" style="display:none;grid-template-columns:1fr 90px;gap:8px;">
              <input id="qp-jpath" type="text" placeholder="JSON 取值路径（如 data.balance）" style="font-family:var(--mono);font-size:11.5px;padding:6px 9px;border-radius:7px;border:1px solid var(--line-strong);background:var(--surface-inset);color:var(--ink);">
              <input id="qp-currency" type="text" value="USD" placeholder="币种" style="font-family:var(--mono);font-size:11.5px;padding:6px 9px;border-radius:7px;border:1px solid var(--line-strong);background:var(--surface-inset);color:var(--ink);">
            </div>
            <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
              <span id="qp-hint" style="font-size:11.5px;color:var(--ink-3);" data-i18n="qp_hint">填好 Key 后可先点「测试连接」验证余额，保存后将自动收敛到手机首页「余额账本」展示。</span>
              <div style="display:flex;gap:8px;">
                <button type="button" id="qp-test-btn" data-i18n="qp_test">测试连接</button>
                <button type="button" class="primary" id="qp-save-btn" data-i18n="qp_save">保存并启用</button>
              </div>
            </div>
          </div>
        </div>
      </div>
    </section>

    <section id="view-devices" class="view" aria-label="设备与队列">
      <h1 class="page-heading" data-i18n="h_devices">设备与队列</h1>
      <div class="section-group">
        <div class="group-head">
          <span class="group-title">已关联手机</span>
          <span id="local-clients-badge" class="badge">0 台在线</span>
        </div>
        <div class="list-card">
          <div class="list-body-pad" id="local-clients-list" style="display:flex;flex-direction:column;gap:8px;">
            <span style="font-size:12px;color:var(--ink-3);">暂无手机连接记录</span>
          </div>
        </div>
      </div>
      <div class="section-group">
        <div class="group-head">
          <span class="group-title">待发任务队列</span>
          <span id="local-queue-badge" class="badge">0 条待发</span>
        </div>
        <div class="list-card">
          <div class="list-body-pad" id="local-queue-list" style="display:flex;flex-direction:column;gap:8px;">
            <span style="font-size:12px;color:var(--ink-3);">当前没有待发队列</span>
          </div>
        </div>
      </div>
    </section>

    <section id="view-settings" class="view" aria-label="本机设置">
      <h1 class="page-heading">本机设置</h1>
      <div class="section-group">
        <div class="group-head"><span class="group-title">语音与存储</span></div>
        <div class="list-card">
          <div class="list-row">
            <div class="row-main">
              <div class="row-title"><span>离线语音识别</span><span id="voice-badge" class="badge badge-warn">检测中…</span></div>
              <div id="voice-desc" class="row-desc">约 230 MB 离线模型，手机语音本机转写，零云端上传。</div>
            </div>
            <div id="voice-controls" class="row-actions">
              <select id="mirror-select" class="mirror-select" aria-label="选择下载源">
                <option value="cn" selected>国内镜像优先</option>
                <option value="auto">自动选源</option>
                <option value="github">GitHub 官方源</option>
              </select>
              <button type="button" class="primary" id="download-models-btn">一键下载</button>
            </div>
            <div id="voice-progress" class="progress-wrap" style="display:none;">
              <div class="progress-track"><div id="voice-progress-fill" class="progress-fill"></div></div>
              <div class="progress-meta"><span id="voice-progress-msg">正在准备下载…</span><span id="voice-progress-pct">0%</span></div>
            </div>
          </div>
          <div class="list-row">
            <div class="row-main">
              <div class="row-title"><span>附件自动清理</span><span id="upload-cleanup-badge" class="badge badge-ok">已开启 · 7 天</span></div>
              <div id="upload-cleanup-desc" class="row-desc">自动清理 uploads 目录过期图片与文件。</div>
            </div>
            <div class="row-actions">
              <button type="button" id="upload-cleanup-toggle">关闭自动清理</button>
              <select id="upload-cleanup-days" class="mirror-select" aria-label="选择自动清理天数">
                <option value="7" selected>超过 7 天</option>
                <option value="30">超过 30 天</option>
              </select>
              <button type="button" id="upload-cleanup-now">立即清理</button>
            </div>
          </div>
        </div>
      </div>

      <div class="section-group">
        <div class="group-head"><span class="group-title">网络与安全（点击地址可切换网页直连码 IP）</span></div>
        <div class="list-card">
          <div class="list-row">
            <div class="row-main">
              <div class="row-title">本机监听地址</div>
              <div class="host-list" id="host-list">{hosts_html}</div>
            </div>
            <div class="row-actions"><button type="button" id="refresh-btn">刷新</button></div>
          </div>
          <div class="list-row">
            <div class="row-main">
              <div class="row-title"><span>访问令牌认证</span><span id="auth-badge" class="badge {status_class}">{status_text}</span></div>
              <div class="row-desc">Token：<code id="token-val" style="font-family:var(--mono)">{token_display}</code></div>
            </div>
            <div class="row-actions">
              <button type="button" class="primary" id="rotate-btn" title="开启/轮换访问令牌">轮换令牌</button>
              <button type="button" class="danger" id="disable-btn" title="关闭令牌认证">关闭认证</button>
            </div>
          </div>
        </div>
      </div>

      <div class="section-group">
        <div class="group-head"><span class="group-title" data-i18n="g_system">系统与版本</span></div>
        <div class="list-card" id="update-card">
          <div class="list-row">
            <div class="row-main">
              <div class="row-title"><span data-i18n="sys_ver_title">VoPort 桌面端版本</span><span id="update-ver-badge" class="badge">v{html.escape(APP_VERSION)}</span></div>
              <div class="row-desc" id="update-status-desc">当前运行 VoPort AI v{html.escape(APP_VERSION)}，从 GitHub Releases 自动校验 SHA-256。</div>
              <div id="update-progress-wrap" class="progress-wrap" style="display:none;">
                <div class="progress-track"><div id="update-progress-bar" class="progress-fill"></div></div>
              </div>
            </div>
            <div class="row-actions">
              <button type="button" id="check-update-btn" data-i18n="btn_check_update">检查更新</button>
              <button type="button" class="primary" id="apply-update-btn" style="display:none;" data-i18n="btn_apply_update">升级到最新版本</button>
              <a id="release-page-link" href="{apk_url_esc}" target="_blank" rel="noopener" class="link-btn">Releases ↗</a>
            </div>
          </div>
          <div class="list-row">
            <div class="row-main">
              <div class="row-title" data-i18n="sys_env_title">系统权限与日志</div>
              <div class="row-desc">{os_esc} · :{port_int}</div>
            </div>
            <div class="row-actions">
              <button type="button" id="open-logs-btn" data-i18n="btn_open_logs">打开日志目录</button>
              <button type="button" id="sys-fix-btn">{sys_fix_label}</button>
            </div>
          </div>
          <div class="list-row">
            <div class="row-main">
              <div class="row-title">喜欢 VoPort AI？送我们一颗 ★ Star</div>
              <div class="row-desc">开源免费，每一颗 GitHub Star 都是持续打磨与适配新 Agent 的最大动力。</div>
            </div>
            <div class="row-actions">
              <a id="pair-star-btn" href="https://github.com/Voport/voport-ai" target="_blank" rel="noopener" class="star-cta-btn">★ 去 GitHub 点赞 ↗</a>
            </div>
          </div>
        </div>
      </div>
    </section>
  </main>
  </div>
  <footer class="app-statusbar" aria-label="本机就绪状态与版本">
    <div class="status-ready-group">
      <span class="ready-label"><span class="live-dot" aria-hidden="true"></span><span>本机已就绪</span></span>
      <div class="agent-chips" id="installed-agents-bar"></div>
    </div>
    <div class="status-meta-group">
      <a href="https://github.com/Voport/voport-ai" target="_blank" rel="noopener" class="star-mini-link" title="在 GitHub 上给 VoPort AI 点颗 Star">★ Star</a>
      <button type="button" class="ver-btn" id="side-ver-btn">v{html.escape(APP_VERSION)}</button>
      <button type="button" class="lang-btn" id="pair-lang-btn" title="Switch Chinese / English" aria-label="Switch language">EN</button>
      <button type="button" class="theme-btn" id="pair-theme-btn" title="切换浅色 / 深色" aria-label="切换浅色或深色">
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
          <path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/>
        </svg>
      </button>
    </div>
  </footer>
</div>
<span class="toast" id="toast" role="status" aria-live="polite"></span>
<script>
(function() {{
  const qrBox = document.getElementById('qr-box');
  const qrHint = document.getElementById('qr-hint');
  const qrTabApp = document.getElementById('qr-tab-app');
  const qrTabWeb = document.getElementById('qr-tab-web');
  const uriInput = document.getElementById('pair-uri');
  let qrMode = 'app';
  let latestPairData = {{
    svg: {json.dumps(svg_raw)},
    uri: {json.dumps(str(info.get("uri") or ""))},
    web_svg: {json.dumps(web_svg_raw)},
    web_url: {json.dumps(str(info.get("web_url") or ""))},
    selected_host: {json.dumps(selected_host)},
  }};
  function bindHostRowClicks() {{
    if (!hostList) return;
    hostList.querySelectorAll('[data-select-host]').forEach(function(row) {{
      row.onclick = function() {{
        const chosen = row.getAttribute('data-select-host') || '';
        if (!chosen) return;
        fetch('/api/pair-info?host=' + encodeURIComponent(chosen))
          .then(function(r) {{ return r.json(); }})
          .then(function(d) {{
            if (d && d.ok) {{
              latestPairData.svg = d.svg || latestPairData.svg;
              latestPairData.uri = d.uri || latestPairData.uri;
              latestPairData.web_svg = d.web_svg || latestPairData.web_svg;
              latestPairData.web_url = d.web_url || latestPairData.web_url;
              latestPairData.selected_host = d.selected_host || chosen;
              if (qrMode === 'web') renderQrMode();
              hostList.querySelectorAll('[data-select-host]').forEach(function(el) {{
                const h = el.getAttribute('data-select-host') || '';
                const active = (h === latestPairData.selected_host);
                el.style.borderColor = active ? '#0284c7' : '';
                el.style.background = active ? 'rgba(2,132,199,0.08)' : '';
              }});
              showToast('已切换网页直连地址：' + latestPairData.selected_host);
            }}
          }})
          .catch(function() {{ showToast('切换地址失败'); }});
      }};
    }});
  }}
  function renderQrMode() {{
    const isWeb = qrMode === 'web';
    qrBox.innerHTML = isWeb ? (latestPairData.web_svg || latestPairData.svg || '') : (latestPairData.svg || '');
    uriInput.value = isWeb ? (latestPairData.web_url || latestPairData.uri || '') : (latestPairData.uri || '');
    if (qrHint) {{
      qrHint.innerHTML = isWeb
        ? '用 <strong>iPhone 相机 / Safari</strong> 扫码直达网页版<br>点击分享 → <strong>添加到主屏幕</strong> 即像 App 运行'
        : '打开手机 <strong>VoPort AI</strong><br>点击首页 <strong>扫码连接电脑</strong>（或设置 → 扫码配对）';
    }}
    if (qrTabApp && qrTabWeb) {{
      qrTabApp.classList.toggle('active', !isWeb);
      qrTabWeb.classList.toggle('active', isWeb);
    }}
  }}
  const copyApkBtn = document.getElementById('copy-apk-url-btn');
  if (copyApkBtn) {{
    copyApkBtn.addEventListener('click', function() {{
      const u = copyApkBtn.getAttribute('data-url') || '';
      if (u && navigator.clipboard && navigator.clipboard.writeText) {{
        navigator.clipboard.writeText(u).then(function() {{ showToast('已复制最新版 APK 下载地址'); }}).catch(function() {{ showToast('复制失败，请手动打开链接'); }});
      }}
    }});
  }}
  document.querySelectorAll('[data-pair-nav]').forEach(function(btn) {{
    btn.addEventListener('click', function() {{
      const id = btn.getAttribute('data-pair-nav') || 'connect';
      document.querySelectorAll('.view').forEach(function(v) {{ v.classList.remove('active'); }});
      const target = document.getElementById('view-' + id);
      if (target) target.classList.add('active');
      document.querySelectorAll('[data-pair-nav]').forEach(function(b) {{
        const on = (b === btn);
        b.classList.toggle('active', on);
        b.setAttribute('aria-selected', on ? 'true' : 'false');
      }});
      const stage = document.getElementById('pair-main-stage');
      if (stage) stage.classList.toggle('top-align', id !== 'connect');
    }});
  }});
  const sideVerBtn = document.getElementById('side-ver-btn');
  if (sideVerBtn) sideVerBtn.addEventListener('click', function() {{
    const s = document.querySelector('[data-pair-nav="settings"]');
    if (s) s.click();
  }});
  const themeBtn = document.getElementById('pair-theme-btn');
  if (themeBtn) themeBtn.addEventListener('click', function() {{
    const r = document.documentElement;
    const isDark = r.getAttribute('data-theme') === 'dark' || (!r.getAttribute('data-theme') && window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches);
    r.setAttribute('data-theme', isDark ? 'light' : 'dark');
  }});

  const PAIR_I18N = {{
    zh: {{
      nav_connect: '连接手机',
      nav_balances: '余额与中转',
      nav_devices: '设备与队列',
      nav_settings: '本机设置',
      h_balances: '余额与中转',
      g_balances: '自定义余额与 API 中转站（本地 SQLite · 密钥仅存本机）',
      qp_empty: '暂未配置自定义余额源，可添加 DeepSeek、OpenRouter、硅基流动或任意 One API / New API 中转站',
      qp_hint: '填好 Key 后可先点「测试连接」验证余额，保存后将自动收敛到手机首页「余额账本」展示。',
      qp_test: '测试连接',
      qp_save: '保存并启用',
      h_devices: '设备与队列',
      g_system: '系统与版本',
      sys_ver_title: 'VoPort 桌面端版本',
      btn_check_update: '检查更新',
      btn_apply_update: '升级到最新版本',
      sys_env_title: '系统权限与日志',
      btn_open_logs: '打开日志目录',
    }},
    en: {{
      nav_connect: 'Connect',
      nav_balances: 'Balances',
      nav_devices: 'Devices & Queue',
      nav_settings: 'Settings',
      h_balances: 'Balances & Relays',
      g_balances: 'Custom API Balances & Relays (Local SQLite · Keys stay on this PC)',
      qp_empty: 'No custom balance sources yet. Add DeepSeek, OpenRouter, SiliconFlow, or any One API / New API relay.',
      qp_hint: 'Click Test Connection to verify balance; saved accounts appear in the mobile Home Balance Ledger.',
      qp_test: 'Test Connection',
      qp_save: 'Save & Enable',
      h_devices: 'Devices & Queue',
      g_system: 'System & Version',
      sys_ver_title: 'VoPort Desktop Version',
      btn_check_update: 'Check Updates',
      btn_apply_update: 'Install Update',
      sys_env_title: 'Permissions & Logs',
      btn_open_logs: 'Open Logs Folder',
    }}
  }};
  let pairLang = (function() {{
    try {{
      const saved = localStorage.getItem('voport_pair_lang');
      if (saved === 'en' || saved === 'zh') return saved;
    }} catch (_) {{}}
    return (navigator.language || '').toLowerCase().startsWith('zh') ? 'zh' : 'en';
  }})();
  const pairLangBtn = document.getElementById('pair-lang-btn');
  function applyPairLang(lang) {{
    pairLang = (lang === 'en') ? 'en' : 'zh';
    try {{ localStorage.setItem('voport_pair_lang', pairLang); }} catch (_) {{}}
    const dict = PAIR_I18N[pairLang];
    document.querySelectorAll('[data-i18n]').forEach(function(el) {{
      const k = el.getAttribute('data-i18n');
      if (dict && dict[k]) el.textContent = dict[k];
    }});
    if (pairLangBtn) pairLangBtn.textContent = pairLang === 'en' ? '中文' : 'EN';
    fetchLocalQueues();
    fetchLocalClients();
    fetchQuotaProviders();
  }}
  if (pairLangBtn) pairLangBtn.addEventListener('click', function() {{
    applyPairLang(pairLang === 'zh' ? 'en' : 'zh');
  }});
  const openLogsBtn = document.getElementById('open-logs-btn');
  if (openLogsBtn) openLogsBtn.addEventListener('click', async function() {{
    try {{
      const r = await fetch('/api/open-logs', {{ method: 'POST' }});
      const d = await r.json();
      if (r.ok && d.ok) showToast(pairLang === 'en' ? 'Opened logs folder: ' + (d.path || '') : '已打开日志目录：' + (d.path || ''), false);
      else showToast(pairLang === 'en' ? 'Failed to open logs folder' : '打开日志目录失败', true);
    }} catch (_) {{
      showToast(pairLang === 'en' ? 'Failed to open logs folder' : '打开日志目录失败', true);
    }}
  }});
  const apkToggleBtn = document.getElementById('apk-qr-toggle-btn');
  const apkPanel = document.getElementById('apk-qr-panel');
  if (apkToggleBtn && apkPanel) apkToggleBtn.addEventListener('click', function() {{
    const open = apkPanel.classList.toggle('open');
    apkToggleBtn.textContent = open ? '收起' : '扫码装';
  }});
  if (qrTabApp) qrTabApp.addEventListener('click', function() {{ qrMode = 'app'; renderQrMode(); }});
  if (qrTabWeb) qrTabWeb.addEventListener('click', function() {{ qrMode = 'web'; renderQrMode(); }});
  const tokenVal = document.getElementById('token-val');
  const authBadge = document.getElementById('auth-badge');
  const hostList = document.getElementById('host-list');
  bindHostRowClicks();
  const toast = document.getElementById('toast');
  const rotateBtn = document.getElementById('rotate-btn');
  const disableBtn = document.getElementById('disable-btn');
  const refreshBtn = document.getElementById('refresh-btn');
  const copyBtn = document.getElementById('copy-btn');
  const voiceBadge = document.getElementById('voice-badge');
  const voiceDesc = document.getElementById('voice-desc');
  const voiceControls = document.getElementById('voice-controls');
  const mirrorSelect = document.getElementById('mirror-select');
  const downloadBtn = document.getElementById('download-models-btn');
  const voiceProgress = document.getElementById('voice-progress');
  const voiceProgressFill = document.getElementById('voice-progress-fill');
  const voiceProgressMsg = document.getElementById('voice-progress-msg');
  const voiceProgressPct = document.getElementById('voice-progress-pct');
  const agentsBar = document.getElementById('installed-agents-bar');
  const sysFixBtn = document.getElementById('sys-fix-btn');
  const uploadCleanupBadge = document.getElementById('upload-cleanup-badge');
  const uploadCleanupDesc = document.getElementById('upload-cleanup-desc');
  const uploadCleanupToggle = document.getElementById('upload-cleanup-toggle');
  const uploadCleanupDays = document.getElementById('upload-cleanup-days');
  const uploadCleanupNow = document.getElementById('upload-cleanup-now');
  const localQueueBadge = document.getElementById('local-queue-badge');
  const localQueueList = document.getElementById('local-queue-list');
  const localClientsBadge = document.getElementById('local-clients-badge');
  const localClientsList = document.getElementById('local-clients-list');
  let uploadCleanupEnabled = true;
  let pollTimer = null;

  function renderInstalledAgents(items, fallbackNames) {{
    agentsBar.innerHTML = '';
    const list = (items && items.length)
      ? items
      : (fallbackNames || []).map(function(n) {{ return {{ name: n, icon_file: '', mono: false }}; }});
    if (!list.length) {{
      const lbl = document.createElement('span');
      lbl.style.fontSize = '11.5px';
      lbl.style.color = 'var(--ink-3)';
      lbl.textContent = '关闭窗口将最小化到系统托盘';
      agentsBar.appendChild(lbl);
      return;
    }}
    list.slice(0, 16).forEach(function(item) {{
      const pill = document.createElement('span');
      pill.className = 'agent-icon-pill';
      pill.title = item.name || '';
      if (item.icon_file) {{
        const img = document.createElement('img');
        img.src = '/api/agent-icon/' + encodeURIComponent(item.icon_file);
        img.alt = item.name || '';
        if (item.mono) img.className = 'mono-icon';
        pill.appendChild(img);
      }} else {{
        pill.textContent = (item.name || '?').slice(0, 1);
      }}
      agentsBar.appendChild(pill);
    }});
  }}

  function applyModelsStatus(st) {{
    if (!st) return;
    const dl = st.download || {{}};
    if (st.asr_ready) {{
      voiceBadge.className = 'badge badge-ok';
      voiceBadge.textContent = '离线语音已就绪';
      voiceDesc.textContent = 'SenseVoice + Silero VAD 已加载完成，手机按住说话将完全在本机离线识别，数据不上传云端。';
      voiceControls.style.display = 'none';
      voiceProgress.style.display = 'none';
      if (pollTimer) {{ clearInterval(pollTimer); pollTimer = null; }}
      return;
    }}
    if (dl.downloading || dl.stage === 'loading' || dl.stage === 'downloading' || dl.stage === 'extracting') {{
      const pct = Math.max(0, Math.min(100, Number(dl.percent || 0)));
      voiceBadge.className = 'badge badge-warn';
      voiceBadge.textContent = dl.stage === 'loading' ? '正在热加载语音引擎…' : ('下载中 ' + pct + '%');
      voiceControls.style.display = 'none';
      voiceProgress.style.display = 'flex';
      voiceProgressFill.style.width = (dl.stage === 'loading' ? 100 : pct) + '%';
      voiceProgressMsg.textContent = dl.message || '正在下载离线语音模型…';
      voiceProgressPct.textContent = (dl.stage === 'loading' ? '加载中' : (pct + '%'));
      if (!pollTimer) {{
        pollTimer = setInterval(fetchModelsStatus, 700);
      }}
      return;
    }}
    if (pollTimer) {{ clearInterval(pollTimer); pollTimer = null; }}
    voiceProgress.style.display = 'none';
    voiceControls.style.display = 'flex';
    downloadBtn.disabled = false;
    if (dl.stage === 'error' && dl.error) {{
      voiceBadge.className = 'badge badge-warn';
      voiceBadge.textContent = '下载未完成（可重试）';
      voiceDesc.textContent = '上次下载失败：' + dl.error + '。可切换下载源后重试。';
      downloadBtn.textContent = '重新下载离线语音模型';
    }} else if (st.ready && !st.asr_ready) {{
      voiceBadge.className = 'badge badge-warn';
      voiceBadge.textContent = '模型已下载 · 待启用';
      voiceDesc.textContent = '检测到本机已有离线语音模型，点击下方按钮立即热加载启用。';
      downloadBtn.textContent = '立即启用离线语音';
    }} else {{
      voiceBadge.className = 'badge badge-warn';
      voiceBadge.textContent = '轻量模式 · 未下载模型';
      voiceDesc.textContent = '当前已支持查看额度与手机文字发送；如需手机按住说话由本机免费离线转写，点击下方一键下载（约 230 MB，下完自动生效无需重启）。';
      downloadBtn.textContent = '一键下载离线语音模型（约 230 MB）';
    }}
  }}

  async function fetchModelsStatus() {{
    try {{
      const res = await fetch('/api/models-status');
      const data = await res.json();
      if (res.ok && data.ok) {{
        applyModelsStatus(data);
        if (data.installed_agent_items || data.installed_agents) {{
          renderInstalledAgents(data.installed_agent_items, data.installed_agents);
        }}
      }}
    }} catch (_) {{}}
  }}

  downloadBtn.addEventListener('click', async function() {{
    downloadBtn.disabled = true;
    try {{
      const res = await fetch('/api/models-download', {{
        method: 'POST',
        headers: {{ 'Content-Type': 'application/json' }},
        body: JSON.stringify({{ mirror: mirrorSelect.value || 'cn' }})
      }});
      const data = await res.json();
      if (!res.ok || !data.ok) throw new Error(data.error || ('HTTP ' + res.status));
      applyModelsStatus(data);
      if (!pollTimer) pollTimer = setInterval(fetchModelsStatus, 700);
    }} catch (err) {{
      downloadBtn.disabled = false;
      showToast('启动下载失败：' + (err && err.message ? err.message : err), true);
    }}
  }});

  sysFixBtn.addEventListener('click', async function() {{
    sysFixBtn.disabled = true;
    try {{
      const res = await fetch('/api/system-fix', {{ method: 'POST', headers: {{ 'Content-Type': 'application/json' }}, body: '{{}}' }});
      const data = await res.json();
      showToast(data.message || (data.ok ? '操作已触发' : '操作失败'), !data.ok);
    }} catch (err) {{
      showToast('操作失败：' + (err && err.message ? err.message : err), true);
    }} finally {{
      sysFixBtn.disabled = false;
    }}
  }});

  function formatBytes(n) {{
    const v = Number(n || 0);
    if (v >= 1024 * 1024) return (v / (1024 * 1024)).toFixed(1) + ' MB';
    if (v >= 1024) return (v / 1024).toFixed(1) + ' KB';
    return v + ' B';
  }}

  function applyUploadCleanupStatus(data) {{
    if (!data) return;
    uploadCleanupEnabled = !!data.enabled;
    const days = Number(data.days || 7) === 30 ? 30 : 7;
    if (uploadCleanupEnabled) {{
      uploadCleanupBadge.className = 'badge badge-ok';
      uploadCleanupBadge.textContent = '已开启 · 超过 ' + days + ' 天清理';
      uploadCleanupToggle.textContent = '关闭自动清理';
    }} else {{
      uploadCleanupBadge.className = 'badge badge-warn';
      uploadCleanupBadge.textContent = '已关闭自动清理';
      uploadCleanupToggle.textContent = '开启自动清理';
    }}
    uploadCleanupDays.value = String(days);
    uploadCleanupDays.disabled = !uploadCleanupEnabled;
    const cnt = Number(data.file_count || 0);
    const sz = formatBytes(data.total_bytes || 0);
    const exp = Number(data.expired_count || 0);
    uploadCleanupDesc.textContent = '当前暂存 ' + cnt + ' 个附件（共 ' + sz + '）' +
      (exp > 0 ? '，其中 ' + exp + ' 个已超过 ' + days + ' 天' : '') +
      '；保存位置：' + (data.upload_dir || '~/.voport/uploads');
  }}

  async function fetchUploadCleanupStatus() {{
    try {{
      const res = await fetch('/api/uploads-cleanup');
      const data = await res.json();
      if (res.ok && data.ok) applyUploadCleanupStatus(data);
    }} catch (_) {{}}
  }}

  async function postUploadCleanup(payload, okMsg) {{
    uploadCleanupToggle.disabled = true;
    uploadCleanupDays.disabled = true;
    uploadCleanupNow.disabled = true;
    try {{
      const res = await fetch('/api/uploads-cleanup', {{
        method: 'POST',
        headers: {{ 'Content-Type': 'application/json' }},
        body: JSON.stringify(payload || {{}})
      }});
      const data = await res.json();
      if (!res.ok || !data.ok) throw new Error(data.error || ('HTTP ' + res.status));
      applyUploadCleanupStatus(data);
      const removed = Number(data.removed_count || 0);
      const msg = typeof okMsg === 'function' ? okMsg(data, removed) : okMsg;
      if (msg) showToast(msg, false);
    }} catch (err) {{
      showToast('附件清理设置失败：' + (err && err.message ? err.message : err), true);
    }} finally {{
      uploadCleanupToggle.disabled = false;
      uploadCleanupNow.disabled = false;
      uploadCleanupDays.disabled = !uploadCleanupEnabled;
    }}
  }}

  uploadCleanupToggle.addEventListener('click', function() {{
    const nextEnabled = !uploadCleanupEnabled;
    postUploadCleanup(
      {{ enabled: nextEnabled, days: Number(uploadCleanupDays.value || 7) }},
      function(d, removed) {{
        if (nextEnabled) {{
          return '已开启附件自动清理（超过 ' + d.days + ' 天）' + (removed > 0 ? '，已顺手清理 ' + removed + ' 个过期附件。' : '。');
        }}
        return '已关闭手机上传附件自动清理。';
      }}
    );
  }});

  uploadCleanupDays.addEventListener('change', function() {{
    const days = Number(uploadCleanupDays.value || 7) === 30 ? 30 : 7;
    postUploadCleanup(
      {{ enabled: uploadCleanupEnabled, days: days }},
      function(_d, removed) {{
        return '已更新为超过 ' + days + ' 天自动清理' + (removed > 0 ? '，已清理 ' + removed + ' 个过期附件。' : '。');
      }}
    );
  }});

  uploadCleanupNow.addEventListener('click', function() {{
    postUploadCleanup(
      {{ run_now: true, days: Number(uploadCleanupDays.value || 7) }},
      function(d, removed) {{
        return removed > 0
          ? ('已清理 ' + removed + ' 个超过 ' + d.days + ' 天的过期附件（释放 ' + formatBytes(d.removed_bytes || 0) + '）。')
          : ('当前没有超过 ' + d.days + ' 天的过期附件。');
      }}
    );
  }});

  const qpList = document.getElementById('qp-list');
  const qpCountBadge = document.getElementById('qp-count-badge');
  const qpTemplate = document.getElementById('qp-template');
  const qpName = document.getElementById('qp-name');
  const qpUrl = document.getElementById('qp-url');
  const qpKey = document.getElementById('qp-key');
  const qpCustomRow = document.getElementById('qp-custom-row');
  const qpJpath = document.getElementById('qp-jpath');
  const qpCurrency = document.getElementById('qp-currency');
  const qpTestBtn = document.getElementById('qp-test-btn');
  const qpSaveBtn = document.getElementById('qp-save-btn');

  function syncQpTemplateFields() {{
    if (!qpTemplate || !qpCustomRow) return;
    const tpl = qpTemplate.value || 'deepseek';
    qpCustomRow.style.display = (tpl === 'custom') ? 'grid' : 'none';
    if (qpUrl) {{
      if (tpl === 'deepseek') qpUrl.placeholder = 'https://api.deepseek.com（可留空）';
      else if (tpl === 'openrouter') qpUrl.placeholder = 'https://openrouter.ai（可留空）';
      else if (tpl === 'siliconflow') qpUrl.placeholder = 'https://api.siliconflow.cn（可留空）';
      else if (tpl === 'newapi') qpUrl.placeholder = 'https://your-relay.example.com（必填）';
      else qpUrl.placeholder = 'https://api.example.com/v1/balance（必填）';
    }}
  }}
  if (qpTemplate) {{
    qpTemplate.addEventListener('change', syncQpTemplateFields);
    syncQpTemplateFields();
  }}

  function buildQpPayload() {{
    const tpl = qpTemplate ? qpTemplate.value : 'deepseek';
    const extra = {{}};
    if (tpl === 'custom') {{
      if (qpJpath && qpJpath.value.trim()) extra.json_path = qpJpath.value.trim();
      if (qpCurrency && qpCurrency.value.trim()) extra.currency = qpCurrency.value.trim().toUpperCase();
    }}
    return {{
      template: tpl,
      name: qpName ? qpName.value.trim() : '',
      base_url: qpUrl ? qpUrl.value.trim() : '',
      api_key: qpKey ? qpKey.value.trim() : '',
      extra: extra,
      enabled: true
    }};
  }}

  async function fetchQuotaProviders() {{
    if (!qpList) return;
    try {{
      const res = await fetch('/api/quota-providers');
      const data = await res.json();
      if (!res.ok || !data.ok) return;
      const items = data.providers || [];
      if (qpCountBadge) qpCountBadge.textContent = items.length + (pairLang === 'en' ? ' configured' : ' 个已配置');
      const navBalBadge = document.getElementById('nav-badge-balances');
      if (navBalBadge) {{
        navBalBadge.textContent = String(items.length);
        navBalBadge.style.display = items.length > 0 ? 'inline-block' : 'none';
      }}
      qpList.innerHTML = '';
      if (!items.length) {{
        qpList.innerHTML = '<span style="font-size:12px;color:var(--ink-3);">暂未配置自定义余额源，可添加 DeepSeek、OpenRouter、硅基流动或任意 One API / New API 中转站</span>';
        return;
      }}
      items.forEach(function(it) {{
        const row = document.createElement('div');
        row.className = 'host-row';
        const left = document.createElement('div');
        left.style.minWidth = '0';
        left.innerHTML = '<strong style="color:var(--ink)">' + (it.name || it.template).replace(/</g, '&lt;') + '</strong> <span class="tag">' + (it.template || '').replace(/</g, '&lt;') + '</span><div style="font-size:11px;color:var(--ink-3);margin-top:2px;font-family:var(--mono)">' + (it.api_key_masked || '无密钥').replace(/</g, '&lt;') + (it.base_url ? ' · ' + it.base_url.replace(/</g, '&lt;') : '') + '</div>';
        const del = document.createElement('button');
        del.type = 'button';
        del.className = 'danger';
        del.textContent = '删除';
        del.onclick = async function() {{
          del.disabled = true;
          try {{
            const r = await fetch('/api/quota-providers/delete', {{
              method: 'POST',
              headers: {{ 'Content-Type': 'application/json' }},
              body: JSON.stringify({{ id: it.id }})
            }});
            const d = await r.json();
            if (r.ok && d.ok) {{
              showToast('已删除：' + (it.name || it.id));
              fetchQuotaProviders();
            }} else showToast('删除失败', true);
          }} catch (_) {{ showToast('删除失败', true); }}
        }};
        row.appendChild(left);
        row.appendChild(del);
        qpList.appendChild(row);
      }});
    }} catch (_) {{}}
  }}

  if (qpTestBtn) {{
    qpTestBtn.addEventListener('click', async function() {{
      qpTestBtn.disabled = true;
      try {{
        const r = await fetch('/api/quota-providers/test', {{
          method: 'POST',
          headers: {{ 'Content-Type': 'application/json' }},
          body: JSON.stringify(buildQpPayload())
        }});
        const d = await r.json();
        const b = d && d.balance;
        if (b && b.ok) {{
          showToast('连接成功：余额 ' + (b.currency_symbol || '') + Number(b.credits || 0).toFixed(2) + ' ' + (b.currency || ''));
        }} else {{
          showToast('测试失败：' + ((b && b.error) || (d && d.error) || '未知错误'), true);
        }}
      }} catch (err) {{
        showToast('测试失败：' + err, true);
      }} finally {{
        qpTestBtn.disabled = false;
      }}
    }});
  }}

  if (qpSaveBtn) {{
    qpSaveBtn.addEventListener('click', async function() {{
      qpSaveBtn.disabled = true;
      try {{
        const r = await fetch('/api/quota-providers', {{
          method: 'POST',
          headers: {{ 'Content-Type': 'application/json' }},
          body: JSON.stringify(buildQpPayload())
        }});
        const d = await r.json();
        if (r.ok && d.ok) {{
          if (qpName) qpName.value = '';
          if (qpUrl) qpUrl.value = '';
          if (qpKey) qpKey.value = '';
          const b = d.balance;
          if (b && b.ok) {{
            showToast('已保存 · 当前余额 ' + (b.currency_symbol || '') + Number(b.credits || 0).toFixed(2));
          }} else {{
            showToast('已保存到本地 SQLite');
          }}
          fetchQuotaProviders();
        }} else {{
          showToast('保存失败：' + ((d && d.error) || 'HTTP ' + r.status), true);
        }}
      }} catch (err) {{
        showToast('保存失败：' + err, true);
      }} finally {{
        qpSaveBtn.disabled = false;
      }}
    }});
  }}

  fetchModelsStatus();
  fetchUploadCleanupStatus();
  fetchQuotaProviders();

  let toastTimer = null;
  function showToast(msg, isError) {{
    if (toastTimer) {{ clearTimeout(toastTimer); toastTimer = null; }}
    toast.classList.toggle('is-error', !!isError);
    toast.textContent = msg || '';
    if (msg) {{
      toastTimer = setTimeout(function() {{
        toast.textContent = '';
        toast.classList.remove('is-error');
        toastTimer = null;
      }}, 3200);
    }}
  }}

  function renderHosts(hosts, port) {{
    hostList.innerHTML = '';
    if (!hosts || !hosts.length) {{
      const empty = document.createElement('div');
      empty.className = 'muted';
      empty.textContent = '未检测到局域网 IP';
      hostList.appendChild(empty);
      return;
    }}
    hosts.forEach(function(ip) {{
      const row = document.createElement('div');
      row.className = 'host-row';
      const code = document.createElement('code');
      code.textContent = ip + ':' + port;
      const tag = document.createElement('span');
      const parts = ip.split('.').map(Number);
      if (parts.length === 4 && parts[0] === 100 && parts[1] >= 64 && parts[1] <= 127) {{
        tag.className = 'tag tag-ts';
        tag.textContent = 'Tailscale';
      }} else if (
        parts.length === 4 && (
          parts[0] === 10 ||
          (parts[0] === 192 && parts[1] === 168) ||
          (parts[0] === 172 && parts[1] >= 16 && parts[1] <= 31)
        )
      ) {{
        tag.className = 'tag tag-lan';
        tag.textContent = '局域网';
      }} else {{
        tag.className = 'tag';
        tag.textContent = '网络';
      }}
      row.appendChild(code);
      row.appendChild(tag);
      hostList.appendChild(row);
    }});
  }}

  function applyInfo(data) {{
    latestPairData = {{
      svg: data.svg || '',
      uri: data.uri || '',
      web_svg: data.web_svg || '',
      web_url: data.web_url || '',
    }};
    renderQrMode();
    if (data.auth_required && data.token) {{
      authBadge.className = 'badge badge-ok';
      authBadge.textContent = '已开启访问令牌认证';
      tokenVal.textContent = data.token;
    }} else {{
      authBadge.className = 'badge badge-warn';
      authBadge.textContent = '未开启令牌（兼容模式）';
      tokenVal.textContent = '（未启用，局域网设备可直接连接）';
    }}
    renderHosts(data.hosts || [], data.port || {port_int});
  }}

  async function callApi(path, method, successMsg) {{
    rotateBtn.disabled = true;
    disableBtn.disabled = true;
    refreshBtn.disabled = true;
    try {{
      const res = await fetch(path, {{ method: method, headers: {{ 'Content-Type': 'application/json' }} }});
      const data = await res.json();
      if (!res.ok || !data.ok) {{
        throw new Error(data.error || ('HTTP ' + res.status));
      }}
      applyInfo(data);
      showToast(successMsg, false);
    }} catch (err) {{
      showToast('操作失败：' + (err && err.message ? err.message : err), true);
    }} finally {{
      rotateBtn.disabled = false;
      disableBtn.disabled = false;
      refreshBtn.disabled = false;
    }}
  }}

  let lastOnlineClientsCount = 0;
  let lastQueuedItemsCount = 0;
  function syncDevicesNavBadge() {{
    const el = document.getElementById('nav-badge-devices');
    if (!el) return;
    const total = lastOnlineClientsCount + lastQueuedItemsCount;
    el.textContent = lastQueuedItemsCount > 0 ? (lastOnlineClientsCount + ' · ' + lastQueuedItemsCount) : String(lastOnlineClientsCount);
    el.style.display = total > 0 ? 'inline-block' : 'none';
  }}

  function renderLocalQueues(items) {{
    if (!localQueueList || !localQueueBadge) return;
    const arr = Array.isArray(items) ? items : [];
    lastQueuedItemsCount = arr.length;
    syncDevicesNavBadge();
    localQueueBadge.textContent = arr.length + (pairLang === 'en' ? ' queued' : ' 条待发');
    localQueueBadge.className = arr.length > 0 ? 'badge badge-ok' : 'badge';
    localQueueList.innerHTML = '';
    if (!arr.length) {{
      const empty = document.createElement('span');
      empty.style.cssText = 'font-size:12px;color:var(--ink-3);';
      empty.textContent = pairLang === 'en' ? 'No queued prompts' : '当前没有待发队列';
      localQueueList.appendChild(empty);
      return;
    }}
    arr.forEach(function(it, idx) {{
      const row = document.createElement('div');
      row.className = 'console-item-row';
      const left = document.createElement('div');
      left.style.cssText = 'min-width:0;flex:1;';
      const meta = document.createElement('div');
      meta.style.cssText = 'font-size:11px;color:var(--ink-2);margin-bottom:2px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;';
      meta.textContent = '#' + (idx + 1) + ' · ' + (it.agent_name || it.agent || '') + (it.session_title ? ' · ' + it.session_title : '') + (it.sent_at ? ' (' + it.sent_at + ')' : '');
      const txt = document.createElement('div');
      txt.style.cssText = 'font-size:13px;color:var(--ink);font-weight:500;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;';
      txt.textContent = it.text || '';
      txt.title = it.text || '';
      left.appendChild(meta);
      left.appendChild(txt);
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.textContent = pairLang === 'en' ? 'Cancel' : '取消';
      btn.style.cssText = 'flex-shrink:0;padding:4px 10px;font-size:12px;';
      btn.addEventListener('click', async function() {{
        btn.disabled = true;
        try {{
          await fetch('/api/local-queues/cancel', {{
            method: 'POST',
            headers: {{ 'Content-Type': 'application/json' }},
            body: JSON.stringify({{ agent: it.agent, session_id: it.session_id, queue_id: it.id }})
          }});
          showToast(pairLang === 'en' ? 'Queued message cancelled.' : '已取消该条待发消息，不会再发送到桌面端。', false);
          fetchLocalQueues();
        }} catch (_) {{
          btn.disabled = false;
        }}
      }});
      row.appendChild(left);
      row.appendChild(btn);
      localQueueList.appendChild(row);
    }});
  }}

  async function fetchLocalQueues() {{
    try {{
      const res = await fetch('/api/local-queues');
      const data = await res.json();
      if (res.ok && data.ok) renderLocalQueues(data.items || []);
    }} catch (_) {{}}
  }}
  fetchLocalQueues();
  setInterval(fetchLocalQueues, 2500);

  function renderLocalClients(clients) {{
    if (!localClientsList || !localClientsBadge) return;
    const arr = Array.isArray(clients) ? clients : [];
    const onlineCnt = arr.filter(function(c) {{ return c.online; }}).length;
    lastOnlineClientsCount = onlineCnt;
    syncDevicesNavBadge();
    localClientsBadge.textContent = pairLang === 'en'
      ? (onlineCnt + ' online' + (arr.length > onlineCnt ? ' · ' + arr.length + ' total' : ''))
      : (onlineCnt + ' 台在线' + (arr.length > onlineCnt ? ' · 共 ' + arr.length + ' 台' : ''));
    localClientsBadge.className = onlineCnt > 0 ? 'badge badge-ok' : 'badge';
    localClientsList.innerHTML = '';
    if (!arr.length) {{
      const empty = document.createElement('span');
      empty.style.cssText = 'font-size:12px;color:var(--ink-3);';
      empty.textContent = pairLang === 'en' ? 'No paired phones yet' : '暂无手机连接记录';
      localClientsList.appendChild(empty);
      return;
    }}
    arr.forEach(function(c) {{
      const row = document.createElement('div');
      row.className = 'console-item-row';
      const left = document.createElement('div');
      left.style.cssText = 'min-width:0;flex:1;';
      const title = document.createElement('div');
      title.style.cssText = 'font-size:13px;color:var(--ink);font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;';
      title.textContent = (c.online ? '● ' : '○ ') + (c.client_name || c.client_id || (pairLang === 'en' ? 'Unknown Phone' : '未知手机'));
      const meta = document.createElement('div');
      meta.style.cssText = 'font-size:11px;color:var(--ink-2);margin-top:2px;';
      meta.textContent = (c.ip || '--') + (pairLang === 'en' ? ' · Last seen ' : ' · 最近活跃 ') + (c.last_seen_label || '--');
      left.appendChild(title);
      left.appendChild(meta);
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'danger';
      btn.textContent = pairLang === 'en' ? 'Revoke' : '踢下线';
      btn.style.cssText = 'flex-shrink:0;padding:4px 10px;font-size:12px;';
      btn.addEventListener('click', async function() {{
        btn.disabled = true;
        try {{
          await fetch('/api/local-clients/revoke', {{
            method: 'POST',
            headers: {{ 'Content-Type': 'application/json' }},
            body: JSON.stringify({{ client_id: c.client_id }})
          }});
          showToast(pairLang === 'en' ? 'Device revoked.' : '已取消「' + (c.client_name || c.client_id) + '」的关联并踢下线。', false);
          fetchLocalClients();
        }} catch (_) {{
          btn.disabled = false;
        }}
      }});
      row.appendChild(left);
      row.appendChild(btn);
      localClientsList.appendChild(row);
    }});
  }}

  async function fetchLocalClients() {{
    try {{
      const res = await fetch('/api/local-clients');
      const data = await res.json();
      if (res.ok && data.ok) renderLocalClients(data.clients || []);
    }} catch (_) {{}}
  }}
  fetchLocalClients();
  setInterval(fetchLocalClients, 3000);
  if (pairLang === 'en') applyPairLang('en');

  const updateVerBadge = document.getElementById('update-ver-badge');
  const updateStatusDesc = document.getElementById('update-status-desc');
  const updateProgressWrap = document.getElementById('update-progress-wrap');
  const updateProgressBar = document.getElementById('update-progress-bar');
  const checkUpdateBtn = document.getElementById('check-update-btn');
  const applyUpdateBtn = document.getElementById('apply-update-btn');
  const releasePageLink = document.getElementById('release-page-link');
  let updatePollTimer = null;

  function renderUpdateState(data) {{
    if (!data) return;
    if (data.release_url && releasePageLink) releasePageLink.href = data.release_url;
    const st = data.apply_state || {{}};
    if (st.status && st.status !== 'idle') {{
      const pct = Math.max(0, Math.min(100, Number(st.progress || 0)));
      if (updateProgressWrap) updateProgressWrap.style.display = (st.status === 'downloading' || st.status === 'verifying' || st.status === 'installing') ? 'block' : 'none';
      if (updateProgressBar) updateProgressBar.style.width = pct + '%';
      if (updateStatusDesc && st.message) updateStatusDesc.textContent = st.message;
      if (st.status === 'ready' || st.status === 'error') {{
        if (updatePollTimer) {{ clearInterval(updatePollTimer); updatePollTimer = null; }}
        if (applyUpdateBtn) applyUpdateBtn.disabled = false;
      }}
      return;
    }}
    if (!data.ok) {{
      if (updateStatusDesc) updateStatusDesc.textContent = '检查更新失败：' + (data.error || '网络不可用');
      return;
    }}
    if (data.has_update) {{
      if (updateVerBadge) {{
        updateVerBadge.textContent = 'v' + data.current_version + ' → ' + data.latest_tag;
        updateVerBadge.style.background = '#dbeafe';
        updateVerBadge.style.color = '#1d4ed8';
      }}
      if (updateStatusDesc) updateStatusDesc.textContent = '发现新版本 ' + data.latest_tag + '（当前 v' + data.current_version + '），点击下方按钮直接从 GitHub 拉取并校验升级。';
      if (applyUpdateBtn) {{
        applyUpdateBtn.style.display = 'inline-flex';
        applyUpdateBtn.textContent = '立即升级到 ' + data.latest_tag;
      }}
    }} else {{
      if (updateVerBadge) updateVerBadge.textContent = 'v' + data.current_version + ' · 最新';
      if (updateStatusDesc) updateStatusDesc.textContent = '当前已是最新版本（' + (data.latest_tag || ('v' + data.current_version)) + '）。';
      if (applyUpdateBtn) applyUpdateBtn.style.display = 'none';
    }}
  }}

  async function checkUpdates(force) {{
    if (checkUpdateBtn) checkUpdateBtn.disabled = true;
    try {{
      const res = await fetch('/api/update/check' + (force ? '?force=1' : ''));
      const data = await res.json();
      renderUpdateState(data);
    }} catch (err) {{
      if (updateStatusDesc) updateStatusDesc.textContent = '检查更新失败，请检查网络连接。';
    }} finally {{
      if (checkUpdateBtn) checkUpdateBtn.disabled = false;
    }}
  }}

  if (checkUpdateBtn) {{
    checkUpdateBtn.addEventListener('click', function() {{ checkUpdates(true); }});
  }}
  if (applyUpdateBtn) {{
    applyUpdateBtn.addEventListener('click', async function() {{
      applyUpdateBtn.disabled = true;
      try {{
        const res = await fetch('/api/local-update/apply', {{
          method: 'POST',
          headers: {{ 'Content-Type': 'application/json' }},
          body: '{{}}',
        }});
        const data = await res.json();
        renderUpdateState({{ ok: true, apply_state: data.apply_state }});
        if (!updatePollTimer) {{
          updatePollTimer = setInterval(function() {{ checkUpdates(false); }}, 900);
        }}
      }} catch (err) {{
        applyUpdateBtn.disabled = false;
        showToast('启动升级失败：' + err, true);
      }}
    }});
  }}
  checkUpdates(false);

  rotateBtn.addEventListener('click', function() {{
    callApi('/api/pair-rotate', 'POST', '已生成并启用新访问令牌，请重新扫码更新手机端配置。');
  }});
  disableBtn.addEventListener('click', function() {{
    callApi('/api/pair-disable', 'POST', '已关闭访问令牌认证（兼容模式）。');
  }});
  refreshBtn.addEventListener('click', function() {{
    callApi('/api/pair-info', 'GET', '已刷新本机 IP 与二维码。');
  }});
  copyBtn.addEventListener('click', async function() {{
    try {{
      if (navigator.clipboard && navigator.clipboard.writeText) {{
        await navigator.clipboard.writeText(uriInput.value);
      }} else {{
        uriInput.select();
        document.execCommand('copy');
      }}
      showToast('已复制配对链接到剪贴板。', false);
    }} catch (err) {{
      showToast('复制失败，请手动选中复制。', true);
    }}
  }});
}})();
</script>
</body>
</html>
"""


class MobileCompanionState:
    def __init__(
        self,
        asr_engine: str = "auto",
        hotwords_path: str | None = None,
        auth_token: str | None = None,
        no_asr: bool = False,
    ):
        CONVERSATION_DIR.mkdir(parents=True, exist_ok=True)
        self.started_at = time.time()
        self.hostname = host_display_name()
        self.os_name = host_os_name()
        self._auth_lock = threading.Lock()
        self._auth_token = (auth_token or "").strip()
        self.lightweight_mode = bool(no_asr)
        self.injector = _create_desktop_injector()
        self._perm_cached: bool | None = None
        self._perm_checked_at = 0.0
        self._ips_cached: list[str] = local_lan_ips()
        self._ips_checked_at = time.monotonic()
        self._agents_lock = threading.Lock()
        self.agents_catalog: list[dict[str, Any]] = load_agent_catalog()
        self.agents_by_id: dict[str, dict[str, Any]] = {a["id"]: a for a in self.agents_catalog}
        self._agents_checked_at = time.monotonic()

        self._asr_engine_pref = asr_engine
        self._hotwords_path = hotwords_path
        self._dl_lock = threading.Lock()
        self._dl_state: dict[str, Any] = {
            "downloading": False,
            "stage": "idle",
            "percent": 0,
            "message": "",
            "error": "",
            "mirror": "cn",
        }
        if self.lightweight_mode:
            self.asr = None
        else:
            self.asr = create_asr(ROOT, engine=asr_engine, hotwords_path=hotwords_path)
        self.asr_ready = False
        self.asr_error: str | None = None
        self.asr_lock = threading.Lock()
        self.inject_lock = threading.Lock()
        self._recent_msg_ids: dict[str, tuple[float, dict[str, Any]]] = {}
        self.codex_lock = threading.Lock()
        self._codex: Codex | None = None
        self.quota_lock = threading.Lock()
        self._quota_cache: dict[str, Any] | None = None
        self._quota_fetched_at = 0.0
        self._quota_refreshing = False
        self._quota_disk_path = Path.home() / ".voport" / "last_quotas.json"
        self.sessions_lock = threading.Lock()
        self._sessions_cache: dict[str, Any] | None = None
        self._sessions_fetched_at = 0.0
        self._last_codex: dict[str, Any] | None = None
        self._last_ag: dict[str, Any] | None = None
        self._last_wb: dict[str, Any] | None = None
        self._load_persisted_quotas()
        self.drafts_lock = threading.Lock()
        self.drafts: dict[str, list[str]] = {}
        self.history: dict[str, list[dict[str, Any]]] = self._load_history()
        self._pool = concurrent.futures.ThreadPoolExecutor(max_workers=6)
        self.quota_store = quota_store.QuotaStore()
        self._upload_dir = Path.home() / ".voport" / "uploads"
        self._desktop_prefs_path = Path.home() / ".voport" / "desktop_prefs.json"
        self._revoked_clients_path = Path.home() / ".voport" / "revoked_clients.json"
        self._clients_lock = threading.Lock()
        self._connected_clients: dict[str, dict[str, Any]] = {}
        self._revoked_clients: set[str] = self._load_revoked_clients()
        self._upload_cleanup_lock = threading.Lock()
        self._upload_cleanup_enabled = True
        self._upload_cleanup_days = 7
        self._upload_last_cleanup_mono = 0.0
        self._upload_last_cleaned_count = 0
        self._upload_last_cleaned_at = ""
        self._load_desktop_prefs()
        try:
            self.cleanup_expired_uploads()
        except Exception:
            pass

    @property
    def auth_token(self) -> str:
        with self._auth_lock:
            return self._auth_token

    @auth_token.setter
    def auth_token(self, value: str | None) -> None:
        with self._auth_lock:
            self._auth_token = (value or "").strip()

    def rotate_auth_token(self) -> str:
        fresh = pairing.rotate_token()
        with self._auth_lock:
            self._auth_token = fresh
        return fresh

    def disable_auth_token(self) -> None:
        pairing.disable_token()
        with self._auth_lock:
            self._auth_token = ""

    def pair_info(self, port: int, preferred_host: str | None = None) -> dict[str, Any]:
        hosts = pairing.sort_hosts_for_pairing(local_lan_ips())
        self._ips_cached = list(hosts)
        self._ips_checked_at = time.monotonic()
        token = self.auth_token
        uri = pairing.build_pair_uri(
            name=self.hostname,
            os_name=self.os_name,
            port=port,
            hosts=hosts,
            token=token,
        )
        svg = pairing.render_svg_qr(uri)
        pref = (preferred_host or "").strip()
        primary_host = pref if (pref and pref in hosts) else (hosts[0] if hosts else "127.0.0.1")
        frag_parts: list[str] = []
        if token:
            frag_parts.append(f"token={quote(token, safe='')}")
        if self.hostname:
            frag_parts.append(f"name={quote(self.hostname, safe='')}")
        web_url = f"http://{primary_host}:{port}/m/" + ("#" + "&".join(frag_parts) if frag_parts else "")
        web_svg = pairing.render_svg_qr(web_url)
        apk_url = "https://github.com/Voport/voport-ai/releases/latest"
        apk_svg = pairing.render_svg_qr(apk_url)
        return {
            "ok": True,
            "uri": uri,
            "svg": svg,
            "web_url": web_url,
            "web_svg": web_svg,
            "selected_host": primary_host,
            "apk_url": apk_url,
            "apk_svg": apk_svg,
            "name": self.hostname,
            "os": self.os_name,
            "port": port,
            "hosts": hosts,
            "token": token,
            "auth_required": bool(token),
        }

    def models_status(self) -> dict[str, Any]:
        status: dict[str, Any] = {
            "ready": False,
            "sensevoice_ready": False,
            "vad_ready": False,
            "missing": [],
            "models_dir": "",
            "total_mb": 0.0,
        }
        try:
            import model_downloader  # type: ignore[import-not-found]

            status.update(model_downloader.check_models_status())
        except Exception:
            pass
        with self._dl_lock:
            dl_copy = dict(self._dl_state)
        installed_names = [a["name"] for a in self.agents_catalog if a.get("installed")]
        _ICON_FILE_MAP = {
            "codex": ("openai.svg", True),
            "antigravity": ("antigravity.png", False),
            "claude": ("claude.svg", False),
            "claude-desktop": ("claude-desktop.svg", False),
            "gemini": ("gemini.svg", False),
            "cursor": ("cursor.svg", True),
            "copilot": ("github-copilot.svg", True),
            "hermes": ("hermes.png", False),
            "grokbuild": ("grok.svg", True),
            "kimi": ("kimi.svg", True),
            "openclaw": ("openclaw.svg", False),
            "opencode": ("opencode.svg", True),
            "omp": ("omp.svg", True),
            "pi": ("pi.svg", True),
            "mcode": ("minimax.svg", False),
            "dsh": ("deepseek.svg", False),
            "workbuddy": ("workbuddy.svg", False),
            "workbuddy-ai": ("workbuddy.svg", False),
            "codebuddy": ("codebuddy.svg", False),
            "muse": ("muse.svg", False),
            "zcode": ("zcode.svg", True),
        }
        installed_items = []
        for a in self.agents_catalog:
            if not a.get("installed"):
                continue
            icon_file, is_mono = _ICON_FILE_MAP.get(a["id"], ("ui-terminal.svg", True))
            installed_items.append({
                "id": a["id"],
                "name": a["name"],
                "icon_file": icon_file,
                "mono": is_mono,
            })
        return {
            "ok": True,
            **status,
            "asr_ready": bool(self.asr_ready),
            "asr_engine": getattr(self.asr, "name", "disabled") if self.asr is not None else "disabled",
            "asr_error": self.asr_error,
            "lightweight_mode": bool(self.lightweight_mode),
            "download": dl_copy,
            "installed_agents": installed_names,
            "installed_agent_items": installed_items,
        }

    def _reload_asr_live(self) -> None:
        engine_pref = getattr(self, "_asr_engine_pref", "auto")
        hw_path = getattr(self, "_hotwords_path", None)
        with self.asr_lock:
            new_asr = create_asr(ROOT, engine=engine_pref, hotwords_path=hw_path)
            new_asr.warmup()
            self.asr = new_asr
            self.lightweight_mode = False
            self.asr_ready = True
            self.asr_error = None
        print(f"[mobile] Offline ASR hot-loaded live: {new_asr.name}", flush=True)

    def start_model_download(self, mirror: str = "cn") -> dict[str, Any]:
        mirror_norm = (mirror or "cn").strip().lower()
        if mirror_norm not in ("auto", "github", "cn"):
            mirror_norm = "cn"
        with self._dl_lock:
            if self._dl_state.get("downloading"):
                return self.models_status()
            self._dl_state = {
                "downloading": True,
                "stage": "downloading",
                "percent": 1,
                "message": "正在连接镜像源…",
                "error": "",
                "mirror": mirror_norm,
            }

        def _worker() -> None:
            try:
                import model_downloader  # type: ignore[import-not-found]

                cur = model_downloader.check_models_status()
                if not cur.get("ready"):
                    def _cb(info: dict[str, Any]) -> None:
                        model = str(info.get("model") or "")
                        stage = str(info.get("stage") or "downloading")
                        pct = info.get("percent")
                        dl_b = info.get("downloaded_bytes") or 0
                        tot_b = info.get("total_bytes") or 0
                        label = "SenseVoice 语音模型" if "sense" in model else ("Silero VAD 端点模型" if "vad" in model else "离线模型")
                        if tot_b > 0:
                            mb_txt = f" ({dl_b / 1048576:.1f} / {tot_b / 1048576:.1f} MB)"
                        else:
                            mb_txt = ""
                        if stage == "extracting":
                            msg = f"正在解压并校验 {label}…"
                        elif stage == "verifying":
                            msg = f"正在校验 {label}…"
                        elif stage == "done":
                            msg = f"{label} 准备完成"
                        else:
                            msg = f"正在下载 {label}…{mb_txt}"
                        with self._dl_lock:
                            self._dl_state["stage"] = stage if stage in ("downloading", "extracting", "verifying") else "downloading"
                            if pct is not None:
                                self._dl_state["percent"] = int(max(1, min(99, round(float(pct)))))
                            self._dl_state["message"] = msg

                    model_downloader.ensure_models(mirror=mirror_norm, progress_cb=_cb)

                with self._dl_lock:
                    self._dl_state["stage"] = "loading"
                    self._dl_state["percent"] = 100
                    self._dl_state["message"] = "正在热加载 SenseVoice 语音引擎…"

                self._reload_asr_live()

                with self._dl_lock:
                    self._dl_state["downloading"] = False
                    self._dl_state["stage"] = "done"
                    self._dl_state["percent"] = 100
                    self._dl_state["message"] = "离线语音已就绪，无需重启！"
                    self._dl_state["error"] = ""
            except Exception as exc:
                print(f"[mobile] Model download/reload failed: {exc}", flush=True)
                with self._dl_lock:
                    self._dl_state["downloading"] = False
                    self._dl_state["stage"] = "error"
                    self._dl_state["error"] = str(exc)
                    self._dl_state["message"] = f"下载失败：{exc}"

        threading.Thread(target=_worker, name="model-downloader", daemon=True).start()
        return self.models_status()

    def run_system_fix(self, http_port: int) -> dict[str, Any]:
        if sys.platform == "win32":
            try:
                import tray_app  # type: ignore[import-not-found]

                ok, msg = tray_app.configure_windows_firewall_elevated(
                    port=http_port, discover_port=DEFAULT_DISCOVER_PORT
                )
                return {"ok": ok, "message": msg}
            except Exception as exc:
                return {"ok": False, "message": f"放行防火墙失败：{exc}"}
        if sys.platform == "darwin":
            try:
                import tray_app  # type: ignore[import-not-found]

                tray_app.open_macos_accessibility_settings()
                return {"ok": True, "message": "已打开 macOS「隐私与安全性 → 辅助功能」设置。"}
            except Exception as exc:
                return {"ok": False, "message": f"打开系统设置失败：{exc}"}
        return {"ok": True, "message": "当前系统无需额外权限配置。"}

    def _load_history(self) -> dict[str, list[dict[str, Any]]]:
        data: dict[str, list[dict[str, Any]]] = {"codex": [], "antigravity": []}
        try:
            if HISTORY_FILE.is_file():
                raw = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    for k, items in raw.items():
                        if isinstance(items, list):
                            data[str(k)] = [i for i in items if isinstance(i, dict)][-MAX_HISTORY_ITEMS:]
        except Exception:
            pass
        return data

    def _save_history_locked(self) -> None:
        try:
            HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
            tmp = HISTORY_FILE.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(self.history, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, HISTORY_FILE)
        except Exception:
            pass

    def _append_history_locked(self, agent_key: str, text: str, status: str, source: str) -> None:
        now_epoch = int(time.time())
        now_dt = datetime.fromtimestamp(now_epoch, tz=LOCAL_TZ)
        items = self.history.setdefault(agent_key, [])
        items.append(
            {
                "id": f"{now_epoch}-{len(items)}",
                "text": text,
                "status": status,
                "source": source,
                "time_label": now_dt.strftime("%H:%M"),
                "epoch": now_epoch,
            }
        )
        if len(items) > MAX_HISTORY_ITEMS:
            del items[:-MAX_HISTORY_ITEMS]
        self._save_history_locked()

    def get_history(self) -> dict[str, list[dict[str, Any]]]:
        with self.drafts_lock:
            return {k: [dict(x) for x in v] for k, v in self.history.items()}

    def refresh_agents_catalog(self) -> list[dict[str, Any]]:
        """Re-scan locally installed Agents (no login required) and update in-memory catalog."""
        fresh = load_agent_catalog()
        with self._agents_lock:
            self.agents_catalog = fresh
            self.agents_by_id = {a["id"]: a for a in fresh}
            self._agents_checked_at = time.monotonic()
            return [dict(a) for a in self.agents_catalog]

    def _refresh_host_meta_async(self) -> None:
        def _run() -> None:
            if self.injector is not None:
                try:
                    perm = self.injector.check_permission()
                    self._perm_cached = bool(perm[0]) if isinstance(perm, tuple) else bool(perm)
                except Exception:
                    self._perm_cached = False
            else:
                self._perm_cached = True
            self._perm_checked_at = time.monotonic()
            self._ips_cached = local_lan_ips()
            self._ips_checked_at = time.monotonic()
            try:
                if (time.monotonic() - float(getattr(self, "_agents_checked_at", 0.0) or 0.0)) >= 55.0:
                    self.refresh_agents_catalog()
            except Exception:
                pass

        threading.Thread(target=_run, daemon=True).start()

    def warmup_asr_async(self) -> None:
        self._refresh_host_meta_async()

        def _prewarm_quotas() -> None:
            while True:
                try:
                    self.get_quotas(force=True)
                except Exception:
                    pass
                time.sleep(45)

        threading.Thread(target=_prewarm_quotas, daemon=True).start()

        if self.lightweight_mode or self.asr is None:
            print("[mobile] Lightweight mode (--no-asr): skipping offline ASR model loading", flush=True)
            return

        def _run() -> None:
            try:
                t0 = time.monotonic()
                self.asr.warmup()
                self.asr_ready = True
                print(
                    f"[mobile] ASR ready ({self.asr.name}, {time.monotonic() - t0:.2f}s)",
                    flush=True,
                )
            except Exception as exc:
                self.asr_error = str(exc)
                print(f"[mobile] ASR warmup warning: {exc}", flush=True)

        threading.Thread(target=_run, daemon=True).start()

    def _read_codex_live(self) -> dict[str, Any]:
        with self.codex_lock:
            for attempt in range(2):
                try:
                    if self._codex is None:
                        CONVERSATION_DIR.mkdir(parents=True, exist_ok=True)
                        self._codex = Codex(CONVERSATION_DIR)
                    raw = self._codex.usage()
                    return parse_codex_rich(raw)
                except Exception:
                    if self._codex is not None:
                        try:
                            self._codex.close()
                        except Exception:
                            pass
                        self._codex = None
                    if attempt == 1:
                        raise
            raise RuntimeError("Codex usage read failed")

    def _load_persisted_quotas(self) -> None:
        try:
            if not self._quota_disk_path.is_file():
                return
            data = json.loads(self._quota_disk_path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                return
            cx = data.get("codex")
            ag = data.get("antigravity")
            wb = data.get("workbuddy")
            if isinstance(cx, dict) and cx.get("ok"):
                self._last_codex = cx
            if isinstance(ag, dict) and ag.get("ok"):
                self._last_ag = ag
            if isinstance(wb, dict) and wb.get("ok"):
                self._last_wb = wb
            if self._last_codex or self._last_ag or self._last_wb:
                data["hostname"] = self.hostname
                data["os"] = self.os_name
                data["agents"] = self.agents_catalog
                self._quota_cache = data
                # Keep _quota_fetched_at = 0.0 so the first background warmup refreshes live
        except Exception:
            pass

    def _save_persisted_quotas(self, result: dict[str, Any]) -> None:
        try:
            self._quota_disk_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._quota_disk_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self._quota_disk_path)
        except Exception:
            pass

    def warmup_quotas_async(self) -> None:
        if self._quota_refreshing:
            return
        threading.Thread(
            target=self._warmup_quotas_worker,
            daemon=True,
            name="voport-quota-warmup",
        ).start()

    def _warmup_quotas_worker(self) -> None:
        try:
            self.get_quotas(force=True)
        except Exception:
            pass

    def _read_antigravity_live(self) -> dict[str, Any]:
        CONVERSATION_DIR.mkdir(parents=True, exist_ok=True)
        agy_bin = resolve_binary("agy", env_var="AGY_BIN")
        if not agy_bin:
            raise FileNotFoundError("agy CLI not found")
        completed = subprocess.run(
            [agy_bin, "usage", "--json"],
            cwd=str(CONVERSATION_DIR),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=45,
            check=True,
            **_win_no_window_kwargs(),
        )
        return parse_antigravity_rich(json.loads(completed.stdout))

    @staticmethod
    def _classify_antigravity_error(exc: Exception) -> tuple[str, str]:
        if isinstance(exc, FileNotFoundError):
            return (
                "agy_cli_missing",
                "未检测到 agy CLI，安装并登录后即可同步实时额度",
            )
        if isinstance(exc, subprocess.TimeoutExpired):
            return (
                "agy_timeout",
                "Antigravity 额度查询超时，请稍后刷新重试",
            )
        detail = ""
        if isinstance(exc, subprocess.CalledProcessError):
            detail = f"{exc.stderr or ''} {exc.stdout or ''}".strip()
        else:
            detail = str(exc)
        low = detail.lower()
        if any(k in low for k in ("sign in", "login", "log in", "unauthenticated", "not authenticated", "auth", "credentials")):
            return (
                "agy_not_signed_in",
                "agy CLI 尚未登录，请在终端登录一次即可同步额度",
            )
        return (
            "agy_error",
            "Antigravity 额度暂不可用，请确认 agy CLI 已安装并登录",
        )

    def _read_workbuddy_live(self) -> dict[str, Any]:
        # Reads the desktop client's authenticated billing summary over its own
        # localhost-only broker: no prompt, no UI automation, no token handling.
        return workbuddy_usage.read_workbuddy_credits(force=True)

    def get_quotas(self, force: bool = False) -> dict[str, Any]:
        # Fast non-blocking return if a live refresh is already in progress and we have a snapshot
        if not force and self._quota_refreshing and self._quota_cache is not None:
            cached = dict(self._quota_cache)
            cached["cached"] = True
            return cached
        with self.quota_lock:
            now_mono = time.monotonic()
            if (
                not force
                and self._quota_cache is not None
                and self._quota_fetched_at > 0.0
                and (now_mono - self._quota_fetched_at) < QUOTA_CACHE_TTL_SECONDS
            ):
                cached = dict(self._quota_cache)
                cached["cached"] = True
                return cached
            self._quota_refreshing = True
            try:
                f_cx = self._pool.submit(self._read_codex_live)
                f_ag = self._pool.submit(self._read_antigravity_live)
                f_wb = self._pool.submit(self._read_workbuddy_live)
                f_dsh = self._pool.submit(deepseek_quota.fetch_deepseek_balance)
                f_custom = self._pool.submit(self.quota_store.fetch_all_enabled)

                try:
                    cx_data = f_cx.result(timeout=45)
                    self._last_codex = cx_data
                except Exception as exc:
                    if self._last_codex is not None:
                        cx_data = dict(self._last_codex)
                        cx_data["stale"] = True
                        cx_data["error"] = f"刷新失败（保留上次数据）：{type(exc).__name__}"
                    else:
                        cx_data = {
                            "ok": False,
                            "stale": True,
                            "error": f"Codex 额度暂不可用：{exc}",
                            "source": "Codex app-server",
                            "plan_type": "codex",
                            "windows": [],
                            "credits": {"has_credits": False, "unlimited": False, "balance": None},
                        }

                try:
                    ag_data = f_ag.result(timeout=48)
                    self._last_ag = ag_data
                except Exception as exc:
                    err_code, err_msg = self._classify_antigravity_error(exc)
                    if self._last_ag is not None:
                        ag_data = dict(self._last_ag)
                        ag_data["stale"] = True
                        ag_data["error_code"] = err_code
                        ag_data["error"] = f"刷新失败（保留上次数据）：{err_msg}"
                    else:
                        ag_data = {
                            "ok": False,
                            "stale": True,
                            "error_code": err_code,
                            "error": err_msg,
                            "source": "Antigravity CLI",
                            "note": "",
                            "groups": [],
                        }

                try:
                    wb_data = f_wb.result(timeout=12)
                    self._last_wb = wb_data
                except Exception as exc:
                    wb_data = dict(self._last_wb or {})
                    wb_data["stale"] = True
                    wb_data["error"] = f"刷新失败（保留上次数据）：{type(exc).__name__}"
                    if not wb_data.get("source"):
                        wb_data.update(empty_workbuddy_quota())

                wb_ai_data: dict[str, Any] = empty_workbuddy_quota()
                wb_ai_data["source"] = "WorkBuddy AI 本地服务"
                try:
                    wb_ai_agent = self.agents_by_id.get("workbuddy-ai")
                    if wb_ai_agent and wb_ai_agent.get("installed"):
                        wb_ai_data = workbuddy_usage.read_workbuddy_ai_credits(force=force)
                except Exception as exc:
                    wb_ai_data["stale"] = True
                    wb_ai_data["error"] = f"刷新失败：{type(exc).__name__}"

                custom_quotas: list[dict[str, Any]] = []
                try:
                    custom_quotas = f_custom.result(timeout=10)
                except Exception:
                    custom_quotas = []

                dsh_data: dict[str, Any] = {
                    "ok": False,
                    "stale": False,
                    "error": None,
                    "source": "DeepSeek API",
                    "credits": None,
                }
                # Prefer VoPort's own SQLite DeepSeek provider when configured; fall back to auto-discovery.
                own_dsh = next(
                    (c for c in custom_quotas if (c.get("agent_id") == "dsh" or c.get("template") == "deepseek") and c.get("ok")),
                    None,
                )
                if own_dsh is not None:
                    dsh_data = dict(own_dsh)
                    custom_quotas = [c for c in custom_quotas if c is not own_dsh]
                else:
                    try:
                        dsh_data = f_dsh.result(timeout=8)
                    except Exception as exc:
                        dsh_data["stale"] = True
                        dsh_data["error"] = f"刷新失败：{type(exc).__name__}"

                now_epoch = int(time.time())
                now_dt = datetime.fromtimestamp(now_epoch, tz=LOCAL_TZ)
                result = {
                    "ok": bool(
                        cx_data.get("ok")
                        or ag_data.get("ok")
                        or wb_data.get("ok")
                        or wb_ai_data.get("ok")
                        or dsh_data.get("ok")
                        or any(c.get("ok") for c in custom_quotas)
                    ),
                    "cached": False,
                    "fetched_at_epoch": now_epoch,
                    "fetched_at_label": now_dt.strftime("%H:%M:%S"),
                    "hostname": self.hostname,
                    "os": self.os_name,
                    "agents": self.agents_catalog,
                    "codex": cx_data,
                    "antigravity": ag_data,
                    "workbuddy": wb_data,
                    "workbuddy-ai": wb_ai_data,
                    "dsh": dsh_data,
                    "custom_quotas": custom_quotas,
                }
                self._quota_cache = result
                self._quota_fetched_at = time.monotonic()
                if result["ok"]:
                    self._save_persisted_quotas(result)
                return result
            finally:
                self._quota_refreshing = False

    def get_sessions(
        self,
        agent: str | None = None,
        force: bool = False,
        desktop_only: bool = False,
    ) -> dict[str, Any]:
        with self.sessions_lock:
            now_mono = time.monotonic()
            if (
                force
                or self._sessions_cache is None
                or (now_mono - self._sessions_fetched_at) >= 2.0
            ):
                data = session_monitor.collect_local_sessions()
                now_dt = datetime.fromtimestamp(int(data["updated_at_epoch"]), tz=LOCAL_TZ)
                data["hostname"] = self.hostname
                data["os"] = self.os_name
                data["updated_at_label"] = now_dt.strftime("%H:%M:%S")
                self._sessions_cache = data
                self._sessions_fetched_at = now_mono
            snap = dict(self._sessions_cache)
        sessions_list = list(snap.get("sessions", []))
        if desktop_only:
            sessions_list = [s for s in sessions_list if s.get("is_desktop")]
            snap["desktop_only"] = True
        agent_norm = (agent or "").strip().lower()
        if agent_norm and agent_norm != "all":
            sessions_list = [s for s in sessions_list if s.get("agent") == agent_norm]
            snap["filtered_agent"] = agent_norm
        snap["sessions"] = sessions_list
        return snap

    def health(self, port: int) -> dict[str, Any]:
        now = time.monotonic()
        if (
            self._perm_cached is None
            or (now - self._perm_checked_at) > 60.0
            or (now - self._ips_checked_at) > 30.0
        ):
            self._refresh_host_meta_async()
        return {
            "ok": True,
            "service": "voport-mobile",
            "version": APP_VERSION,
            "locale": __import__("i18n").get_active_locale(),
            "features": [
                "ghost_prompt",
                "project_new_session",
                "per_agent_adapters",
                "turn_duration",
                "agy_error_codes",
                "sessions_etag",
                "i18n_v1",
            ],
            "hostname": self.hostname,
            "os": self.os_name,
            "lan_ips": list(self._ips_cached),
            "port": port,
            "auth_required": bool(self.auth_token),
            "asr_engine": "disabled" if (self.lightweight_mode or self.asr is None) else getattr(self.asr, "name", "unknown"),
            "asr_ready": self.asr_ready,
            "asr_error": self.asr_error,
            "model_ready": _check_model_files_ready(),
            "lightweight_mode": self.lightweight_mode,
            "accessibility_granted": bool(self._perm_cached) if self._perm_cached is not None else True,
            "uptime_seconds": int(time.time() - self.started_at),
            "server_time_epoch": int(time.time()),
            "agents": self.agents_catalog,
            "drafts": self.get_drafts(),
            "history": self.get_history(),
            "history_limit": MAX_HISTORY_ITEMS,
        }

    def get_drafts(self) -> dict[str, list[str]]:
        with self.drafts_lock:
            return {k: list(v) for k, v in self.drafts.items()}

    def clear_drafts(self, agent_key: str) -> tuple[dict[str, list[str]], dict[str, list[dict[str, Any]]]]:
        with self.drafts_lock:
            self.drafts.setdefault(agent_key, []).clear()
            self.history.setdefault(agent_key, []).clear()
            self._save_history_locked()
            return (
                {k: list(v) for k, v in self.drafts.items()},
                {k: [dict(x) for x in v] for k, v in self.history.items()},
            )

    def _resolve_agent(self, agent_key: str) -> dict[str, Any]:
        key = (agent_key or "codex").strip().lower()
        if key in self.agents_by_id:
            return self.agents_by_id[key]
        raise ValueError(f"Unsupported agent: {agent_key}")

    def transcribe_and_inject(
        self,
        pcm: bytes,
        agent_key: str,
        auto_send: bool = False,
        inject: bool = True,
        target_session_id: str | None = None,
        target_session_title: str | None = None,
        new_session: bool = False,
        project_name: str | None = None,
        project_cwd: str | None = None,
        bypass_queue: bool = False,
    ) -> dict[str, Any]:
        agent_info = self._resolve_agent(agent_key)
        if self.lightweight_mode or self.asr is None:
            return {
                "ok": False,
                "error_code": "asr_disabled",
                "error": "当前主机处于轻量模式（--no-asr），未加载离线语音模型；请使用文字输入或切换到完整模式主机。",
                "text": "",
                "agent": agent_info["id"],
                "duration_ms": 0,
                "asr_ms": 0,
                "drafts": self.get_drafts(),
                "history": self.get_history(),
            }
        if not pcm or len(pcm) < 3200 or len(pcm) % 2 != 0:
            raise ValueError("录音太短或音频格式无效，请按住说话至少 0.2 秒")
        if len(pcm) > MAX_AUDIO_BYTES:
            raise ValueError("录音超过 3 分钟上限")

        duration_ms = int(round(len(pcm) / 32.0))
        with self.asr_lock:
            t0 = time.monotonic()
            text = self.asr.transcribe(pcm).strip()
            asr_ms = int(round((time.monotonic() - t0) * 1000))
            stats = getattr(self.asr, "last_stats", None) or {}
            segments = stats.get("segments", 1)

        if not text:
            return {
                "ok": False,
                "error_code": "empty_speech",
                "error": "未识别到有效语音内容，请靠近麦克风重试",
                "text": "",
                "agent": agent_info["id"],
                "duration_ms": duration_ms,
                "asr_ms": asr_ms,
                "drafts": self.get_drafts(),
                "history": self.get_history(),
            }

        if not inject:
            print(
                f"[mobile] Transcribed only ({duration_ms}ms, asr={asr_ms}ms): {text}",
                flush=True,
            )
            return {
                "ok": True,
                "injected": False,
                "auto_send": False,
                "text": text,
                "agent": agent_info["id"],
                "duration_ms": duration_ms,
                "asr_ms": asr_ms,
                "segments": segments,
                "drafts": self.get_drafts(),
                "history": self.get_history(),
            }

        return self._inject_text(
            agent_info=agent_info,
            text=text,
            auto_send=auto_send,
            source="voice",
            duration_ms=duration_ms,
            asr_ms=asr_ms,
            segments=segments,
            target_session_id=target_session_id,
            target_session_title=target_session_title,
            new_session=new_session,
            project_name=project_name,
            project_cwd=project_cwd,
        )

    def get_session_reply(self, session_id: str, max_turns: int = 3) -> dict[str, Any]:
        res = session_monitor.get_session_full_reply(session_id, max_turns=max_turns)
        rec = self._find_session_record(session_id)
        if rec:
            res.setdefault("title", rec.get("title") or "")
            if not res.get("full_reply") and (rec.get("reply_tail") or rec.get("reply_preview")):
                fallback = rec.get("reply_tail") or rec.get("reply_preview") or ""
                res["full_reply"] = fallback
                if not res.get("turns"):
                    turns = []
                    if rec.get("user_prompt"):
                        turns.append({"role": "user", "text": rec["user_prompt"]})
                    turns.append({"role": "assistant", "text": fallback})
                    res["turns"] = turns
        return res

    def get_skills(self, agent_key: str) -> dict[str, Any]:
        agent_info = self._resolve_agent(agent_key)
        return list_toolbox_for_agent(agent_info["id"])

    def _load_revoked_clients(self) -> set[str]:
        try:
            if not self._revoked_clients_path.is_file():
                return set()
            data = json.loads(self._revoked_clients_path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return {str(x).strip() for x in data if str(x).strip()}
            if isinstance(data, dict) and isinstance(data.get("revoked"), list):
                return {str(x).strip() for x in data["revoked"] if str(x).strip()}
        except Exception:
            pass
        return set()

    def _save_revoked_clients(self) -> None:
        try:
            self._revoked_clients_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._revoked_clients_path.with_suffix(".tmp")
            tmp.write_text(
                json.dumps({"revoked": sorted(self._revoked_clients)}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            os.replace(tmp, self._revoked_clients_path)
        except OSError:
            pass

    def is_client_revoked(self, client_id: str) -> bool:
        cid = (client_id or "").strip()
        if not cid:
            return False
        with self._clients_lock:
            return cid in self._revoked_clients

    def record_connected_client(self, client_id: str, client_name: str, ip: str) -> None:
        cid = (client_id or "").strip()
        if not cid:
            return
        now_ep = time.time()
        lbl = datetime.now(tz=LOCAL_TZ).strftime("%H:%M:%S")
        clean_name = (client_name or "").strip()[:64] or (f"手机 ({ip})" if ip else cid[:16])
        with self._clients_lock:
            self._connected_clients[cid] = {
                "client_id": cid,
                "client_name": clean_name,
                "ip": ip or "",
                "last_seen_epoch": now_ep,
                "last_seen_label": lbl,
            }

    def revoke_client(self, client_id: str) -> dict[str, Any]:
        cid = (client_id or "").strip()
        if not cid:
            return {"ok": False, "error": "缺少 client_id"}
        with self._clients_lock:
            self._revoked_clients.add(cid)
            self._connected_clients.pop(cid, None)
            self._save_revoked_clients()
        return self.get_local_clients_summary()

    def unrevoke_client(self, client_id: str) -> None:
        cid = (client_id or "").strip()
        if not cid:
            return
        with self._clients_lock:
            if cid in self._revoked_clients:
                self._revoked_clients.discard(cid)
                self._save_revoked_clients()

    def get_local_clients_summary(self) -> dict[str, Any]:
        now_ep = time.time()
        with self._clients_lock:
            items = []
            for cid, info in self._connected_clients.items():
                if cid in self._revoked_clients:
                    continue
                age = now_ep - float(info.get("last_seen_epoch") or 0)
                if age > 24 * 3600:
                    continue
                items.append({
                    "client_id": cid,
                    "client_name": info.get("client_name") or cid,
                    "ip": info.get("ip") or "",
                    "last_seen_label": info.get("last_seen_label") or "",
                    "last_seen_epoch": float(info.get("last_seen_epoch") or 0),
                    "online": age <= 60.0,
                })
            revoked_cnt = len(self._revoked_clients)
        items.sort(key=lambda x: x["last_seen_epoch"], reverse=True)
        return {"ok": True, "clients": items, "revoked_count": revoked_cnt}

    def _load_desktop_prefs(self) -> None:
        try:
            if not self._desktop_prefs_path.is_file():
                return
            data = json.loads(self._desktop_prefs_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                if "upload_cleanup_enabled" in data:
                    self._upload_cleanup_enabled = bool(data["upload_cleanup_enabled"])
                days = int(data.get("upload_cleanup_days", 7) or 7)
                self._upload_cleanup_days = 30 if days == 30 else 7
        except Exception:
            pass

    def _save_desktop_prefs(self) -> None:
        try:
            self._desktop_prefs_path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "upload_cleanup_enabled": bool(self._upload_cleanup_enabled),
                "upload_cleanup_days": 30 if int(self._upload_cleanup_days) == 30 else 7,
            }
            self._desktop_prefs_path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception:
            pass

    def get_upload_cleanup_status(self, now_epoch: float | None = None) -> dict[str, Any]:
        now = float(now_epoch if now_epoch is not None else time.time())
        with self._upload_cleanup_lock:
            enabled = bool(self._upload_cleanup_enabled)
            days = 30 if int(self._upload_cleanup_days) == 30 else 7
            upload_dir = self._upload_dir
            last_cnt = self._upload_last_cleaned_count
            last_at = self._upload_last_cleaned_at
        cutoff = now - days * 86400.0
        file_count = 0
        total_bytes = 0
        expired_count = 0
        if upload_dir.is_dir():
            try:
                for p in upload_dir.iterdir():
                    if not p.is_file():
                        continue
                    try:
                        st = p.stat()
                    except OSError:
                        continue
                    file_count += 1
                    total_bytes += st.st_size
                    if st.st_mtime < cutoff:
                        expired_count += 1
            except OSError:
                pass
        return {
            "ok": True,
            "enabled": enabled,
            "days": days,
            "allowed_days": [7, 30],
            "upload_dir": str(upload_dir),
            "file_count": file_count,
            "total_bytes": total_bytes,
            "expired_count": expired_count,
            "last_cleaned_count": last_cnt,
            "last_cleaned_at": last_at,
        }

    def cleanup_expired_uploads(
        self,
        now_epoch: float | None = None,
        *,
        force: bool = False,
    ) -> dict[str, Any]:
        now = float(now_epoch if now_epoch is not None else time.time())
        removed_count = 0
        removed_bytes = 0
        removed_paths: list[str] = []
        with self._upload_cleanup_lock:
            enabled = bool(self._upload_cleanup_enabled)
            days = 30 if int(self._upload_cleanup_days) == 30 else 7
            upload_dir = self._upload_dir
            if (enabled or force) and upload_dir.is_dir():
                cutoff = now - days * 86400.0
                try:
                    for p in list(upload_dir.iterdir()):
                        if not p.is_file():
                            continue
                        try:
                            st = p.stat()
                            if st.st_mtime < cutoff:
                                p.unlink()
                                removed_paths.append(str(p))
                                removed_count += 1
                                removed_bytes += st.st_size
                        except OSError:
                            continue
                except OSError:
                    pass
                try:
                    self.quota_store.prune_upload_hashes(removed_paths)
                except Exception:
                    pass
                self._upload_last_cleanup_mono = time.monotonic()
                if removed_count > 0:
                    self._upload_last_cleaned_count = removed_count
                    self._upload_last_cleaned_at = datetime.now(tz=LOCAL_TZ).strftime("%Y-%m-%d %H:%M:%S")
        res = self.get_upload_cleanup_status(now_epoch=now)
        res["removed_count"] = removed_count
        res["removed_bytes"] = removed_bytes
        return res

    def update_upload_cleanup_policy(
        self,
        *,
        enabled: bool | None = None,
        days: int | None = None,
        run_now: bool = False,
        now_epoch: float | None = None,
    ) -> dict[str, Any]:
        with self._upload_cleanup_lock:
            if enabled is not None:
                self._upload_cleanup_enabled = bool(enabled)
            if days is not None:
                try:
                    d_int = int(days)
                except (TypeError, ValueError):
                    d_int = 7
                if d_int not in (7, 30):
                    raise ValueError("自动清理天数仅支持 7 天或 30 天")
                self._upload_cleanup_days = d_int
            self._save_desktop_prefs()
            should_clean = bool(run_now or self._upload_cleanup_enabled)
        if should_clean:
            return self.cleanup_expired_uploads(now_epoch=now_epoch, force=bool(run_now))
        res = self.get_upload_cleanup_status(now_epoch=now_epoch)
        res["removed_count"] = 0
        res["removed_bytes"] = 0
        return res

    def save_uploaded_bytes(self, filename: str, raw: bytes, mime: str = "") -> dict[str, Any]:
        if not raw:
            raise ValueError("附件内容为空")
        if len(raw) > 20 * 1024 * 1024:
            raise ValueError("单个附件不能超过 20 MB")
        safe_orig = re.sub(r"[^A-Za-z0-9._\-\u4e00-\u9fff]+", "_", Path(filename or "attachment.bin").name).strip("._")
        if not safe_orig:
            safe_orig = "attachment.bin"
        stamp = datetime.now(tz=LOCAL_TZ).strftime("%Y%m%d_%H%M%S")
        upload_dir = self._upload_dir
        upload_dir.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256(raw).hexdigest()
        existing = None
        try:
            existing = self.quota_store.lookup_upload_hash(digest)
        except Exception:
            existing = None
        if existing:
            return {
                "ok": True,
                "filename": existing["filename"] or safe_orig,
                "path": existing["path"],
                "size": existing["size"] or len(raw),
                "mime": existing["mime"] or mime or "",
                "sha256": digest,
                "deduplicated": True,
            }

        dest = upload_dir / f"{stamp}_{safe_orig}"
        dest.write_bytes(raw)
        try:
            self.quota_store.record_upload_hash(digest, str(dest), safe_orig, len(raw), mime or "")
        except Exception:
            pass
        if self._upload_cleanup_enabled and (time.monotonic() - self._upload_last_cleanup_mono) > 3600.0:
            try:
                self.cleanup_expired_uploads()
            except Exception:
                pass
        return {
            "ok": True,
            "filename": safe_orig,
            "path": str(dest),
            "size": len(raw),
            "mime": mime or "",
            "sha256": digest,
            "deduplicated": False,
        }

    def save_uploaded_attachment(self, filename: str, content_b64: str, mime: str = "") -> dict[str, Any]:
        if not content_b64:
            raise ValueError("附件内容为空")
        if "," in content_b64[:80] and content_b64.startswith("data:"):
            content_b64 = content_b64.split(",", 1)[1]
        try:
            raw = base64.b64decode(content_b64, validate=False)
        except Exception as exc:
            raise ValueError(f"附件解码失败：{exc}") from exc
        return self.save_uploaded_bytes(filename, raw, mime=mime)

    def get_interactive_prompt(self, agent_key: str, session_id: str = "") -> dict[str, Any]:
        agent_info = self._resolve_agent(agent_key)
        aid = agent_info["id"]
        sid = (session_id or "").strip()

        # 1. Prefer reading structured local pending prompt (e.g. Antigravity ask_question in transcript.jsonl):
        #    cross-platform, zero focus stealing, millisecond latency, supports multi-question prompts.
        adapter = get_adapter(aid)
        if hasattr(adapter, "find_pending_prompt"):
            try:
                local_res = adapter.find_pending_prompt(session_id=sid or None)
                if local_res and local_res.get("found"):
                    return {
                        "ok": True,
                        "found": True,
                        "source": local_res.get("source") or "transcript",
                        "agent": aid,
                        "agent_name": agent_info["name"],
                        "session_id": local_res.get("session_id") or sid,
                        "kind": local_res.get("kind") or "choice",
                        "title": local_res.get("title") or "",
                        "is_multi_select": bool(local_res.get("is_multi_select", False)),
                        "options": local_res.get("options") or [],
                        "questions": local_res.get("questions") or [],
                        "actions": local_res.get("actions") or [],
                        "message": "Found pending prompt in local transcript",
                    }
            except Exception as exc:
                print(f"[mobile] local prompt inspect failed ({aid}): {exc}", flush=True)

        # 2. Fallback to live desktop AX inspection (e.g. command approval Allow/Deny dialogs).
        if self.injector is None or not hasattr(self.injector, "inspect_prompt"):
            return {"ok": True, "found": False, "agent": aid}
        cache = getattr(self, "_prompt_cache", None)
        if cache is None:
            cache = {}
            self._prompt_cache = cache
        lock = getattr(self, "_prompt_lock", None)
        if lock is None:
            lock = threading.Lock()
            self._prompt_lock = lock
        now = time.monotonic()
        prev = cache.get(aid)
        if prev and (now - prev[0]) < 2.0:
            return dict(prev[1])
        with lock:
            now = time.monotonic()
            prev = cache.get(aid)
            if prev and (now - prev[0]) < 2.0:
                return dict(prev[1])
            res = self.injector.inspect_prompt(agent_info["bundle_id"])
            # For Antigravity, ask_question choice cards are authoritatively read from local
            # transcript.jsonl above. Never let AX radio/toggle heuristics fabricate a choice card
            # (e.g. "答得好/答得不好" or "Display the source diff/rich diff"); only allow AX approval dialogs.
            if aid == "antigravity" and res.get("found") and (res.get("kind") or "") == "choice":
                res = {"ok": True, "found": False, "kind": "", "options": [], "actions": []}
            opts = res.get("options") or []
            title = res.get("title") or ""
            is_multi = bool(res.get("isMultiSelect", False))
            questions = res.get("questions") or (
                [{"index": 0, "question": title, "is_multi_select": is_multi, "options": opts}]
                if (res.get("found") and opts)
                else []
            )
            out = {
                "ok": bool(res.get("ok", True)),
                "found": bool(res.get("found", False)),
                "source": "ax",
                "agent": aid,
                "agent_name": agent_info["name"],
                "session_id": sid,
                "kind": res.get("kind") or "",
                "title": title,
                "is_multi_select": is_multi,
                "options": opts,
                "questions": questions,
                "actions": res.get("actions") or [],
                "message": res.get("message") or "",
            }
            cache[aid] = (time.monotonic(), out)
            return dict(out)

    def respond_interactive_prompt(
        self,
        agent_key: str,
        action: str = "select",
        option_indices: list[int] | None = None,
        option_label: str = "",
        custom_text: str = "",
        answers: list[dict[str, Any]] | None = None,
        session_id: str = "",
    ) -> dict[str, Any]:
        agent_info = self._resolve_agent(agent_key)
        aid = agent_info["id"]
        act = (action or "select").strip().lower()
        norm_answers: list[dict[str, Any]] = []
        if isinstance(answers, list):
            for item in answers:
                if not isinstance(item, dict):
                    continue
                raw_i = item.get("option_indices") or item.get("indices") or []
                idxs = [int(x) for x in raw_i] if isinstance(raw_i, list) else []
                raw_l = item.get("option_labels") or item.get("labels") or []
                lbls = [str(x).strip() for x in raw_l if str(x).strip()] if isinstance(raw_l, list) else []
                cust = str(item.get("custom_text") or item.get("custom") or "").strip()
                norm_answers.append(
                    {
                        "indices": idxs,
                        "labels": lbls,
                        "custom": cust,
                    }
                )
        cache = getattr(self, "_prompt_cache", None)
        if isinstance(cache, dict):
            cache.pop(aid, None)

        if act == "custom":
            clean_custom = (custom_text or "").strip()
            if not clean_custom:
                raise ValueError("自定义回复不能为空")
            return self.inject_text(aid, clean_custom, auto_send=True, session_id=session_id or None)

        if self.injector is not None and hasattr(self.injector, "respond_prompt"):
            try:
                res = self.injector.respond_prompt(
                    bundle_id=agent_info["bundle_id"],
                    action=act,
                    option_indices=option_indices or [],
                    option_label=option_label or "",
                    answers=norm_answers or None,
                )
                if res.get("ok"):
                    return {
                        "ok": True,
                        "agent": aid,
                        "message": res.get("message") or "已在桌面端完成操作",
                        "strategy": res.get("strategy") or "ax_respond",
                    }
            except Exception as exc:
                print(f"[mobile] respond_prompt AX fallback ({aid}): {exc}", flush=True)

        fallback_text = (option_label or "").strip()
        if not fallback_text and norm_answers:
            if len(norm_answers) == 1:
                a0 = norm_answers[0]
                parts = list(a0["labels"])
                if a0["custom"]:
                    parts.append(a0["custom"])
                fallback_text = "、".join(parts)
            else:
                lines = []
                for idx, ans in enumerate(norm_answers, 1):
                    parts = list(ans["labels"])
                    if ans["custom"]:
                        parts.append(ans["custom"])
                    if parts:
                        lines.append(f"A{idx}: {' / '.join(parts)}")
                fallback_text = "\n".join(lines)
        if not fallback_text:
            if act == "approve":
                fallback_text = "批准并继续执行"
            elif act == "deny":
                fallback_text = "取消，暂不执行"
            elif option_indices:
                fallback_text = f"选第 {option_indices[0] + 1} 项"
        if fallback_text:
            inj = self.inject_text(aid, fallback_text, auto_send=True, session_id=session_id or None)
            if inj.get("ok"):
                return {
                    "ok": True,
                    "agent": aid,
                    "message": f"已通过对话框回复：{fallback_text[:60]}",
                    "strategy": "chat_fallback",
                }
            return inj
        return {"ok": False, "error": "未检测到桌面待确认弹窗"}

    @staticmethod
    def _composer_queue_key(agent_id: str, session_id: str | None = None) -> str:
        sid = (session_id or "").strip()
        return f"{agent_id}:{sid}" if sid else agent_id

    def _hosted_queue_file(self) -> Path | None:
        custom = getattr(self, "_hosted_queue_path", None)
        if custom is False:
            return None
        if isinstance(custom, (str, Path)):
            return Path(custom)
        env_p = (os.environ.get("VOPORT_HOSTED_QUEUE_PATH") or "").strip()
        if env_p.lower() in ("none", "off", "0"):
            return None
        if env_p:
            return Path(env_p).expanduser()
        return Path.home() / ".voport" / "hosted_queues.json"

    def _load_persisted_hosted_queues(self) -> dict[str, list[dict[str, Any]]]:
        path = self._hosted_queue_file()
        if path is None or not path.is_file():
            return {}
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return {}
        if not isinstance(raw, dict):
            return {}
        now_epoch = time.time()
        restored: dict[str, list[dict[str, Any]]] = {}
        count = 0
        for qk, arr in raw.items():
            if not isinstance(qk, str) or not isinstance(arr, list):
                continue
            kept: list[dict[str, Any]] = []
            for it in arr:
                if not isinstance(it, dict) or not it.get("hosted"):
                    continue
                sent_ep = float(it.get("sent_epoch") or 0)
                if sent_ep > 0 and (now_epoch - sent_ep) > QUEUE_MAX_AGE_SEC:
                    continue
                item = dict(it)
                item["_idle_streak"] = 0
                kept.append(item)
                count += 1
            if kept:
                restored[qk] = kept
        if count > 0:
            print(f"[mobile] Restored {count} persisted hosted queue item(s) from {path}", flush=True)
        return restored

    def _save_persisted_hosted_queues_locked(self, store: dict[str, list[dict[str, Any]]]) -> None:
        """Persist all hosted queue items atomically. Caller must hold _get_queue_lock()."""
        path = self._hosted_queue_file()
        if path is None:
            return
        payload: dict[str, list[dict[str, Any]]] = {}
        for qk, arr in store.items():
            hosted_items = []
            for it in arr:
                if not isinstance(it, dict) or not it.get("hosted"):
                    continue
                clean = {k: v for k, v in it.items() if k != "_idle_streak"}
                hosted_items.append(clean)
            if hosted_items:
                payload[qk] = hosted_items
        try:
            if not payload:
                if path.is_file():
                    path.unlink()
                return
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            try:
                os.chmod(tmp, 0o600)
            except OSError:
                pass
            os.replace(tmp, path)
        except Exception as exc:
            print(f"[mobile] Failed to persist hosted queues: {exc}", flush=True)

    def _get_pending_queue_store(self) -> dict[str, list[dict[str, Any]]]:
        store = getattr(self, "_pending_queues", None)
        if store is None:
            store = self._load_persisted_hosted_queues()
            self._pending_queues = store
        return store

    def _invalidate_composer_cache(self, agent_id: str | None = None) -> None:
        cache = getattr(self, "_composer_cache", None)
        if isinstance(cache, dict):
            if agent_id:
                for k in list(cache.keys()):
                    if k == agent_id or k.startswith(f"{agent_id}:"):
                        cache.pop(k, None)
            else:
                cache.clear()

    def _record_session_send_ts(self, session_id: str | None) -> None:
        sid = (session_id or "").strip()
        if not sid:
            return
        ts_map = getattr(self, "_last_sent_to_session", None)
        if not isinstance(ts_map, dict):
            ts_map = {}
            self._last_sent_to_session = ts_map
        now = time.monotonic()
        ts_map[sid] = now
        raw_sid = sid.split(":", 1)[1] if ":" in sid else sid
        if raw_sid:
            ts_map[raw_sid] = now

    def _is_within_post_send_grace(self, session_id: str | None, grace_sec: float = 3.0) -> bool:
        sid = (session_id or "").strip()
        if not sid:
            return False
        ts_map = getattr(self, "_last_sent_to_session", None)
        if not isinstance(ts_map, dict):
            return False
        now = time.monotonic()
        raw_sid = sid.split(":", 1)[1] if ":" in sid else sid
        for key in (sid, raw_sid):
            if key and key in ts_map and (now - float(ts_map[key])) < grace_sec:
                return True
        return False

    def _is_target_busy(self, agent_info: dict[str, Any], session_id: str | None = None) -> bool:
        if session_id:
            # Guard 1: if we just injected a message into this session (<3s ago), the Agent
            # may not have flushed its first JSONL line yet — treat as busy so follow-up
            # messages are held in the host-managed queue instead of colliding.
            if self._is_within_post_send_grace(session_id, grace_sec=3.0):
                return True
            # Guard 2: refresh session snapshot if cache is stale (>1.5s) in live runtime.
            cache_at = float(getattr(self, "_sessions_cache_at", 0.0) or 0.0)
            if self._sessions_cache is None or (cache_at > 0.0 and (time.monotonic() - cache_at) > 1.5):
                try:
                    self.get_sessions(force=True)
                except Exception:
                    pass
            rec = self._find_session_record(session_id)
            if rec:
                return str(rec.get("lifecycle") or rec.get("state") or "").lower() in (
                    "running",
                    "waiting_approval",
                    "waiting_answer",
                )
            return False
        if self.injector is not None and hasattr(self.injector, "inspect_composer"):
            try:
                res = self.injector.inspect_composer(agent_info["bundle_id"])
                if res.get("isBusy"):
                    return True
            except Exception:
                pass
        # Fallback for platforms without AX composer inspection (e.g. Windows): check live session monitor
        aid = agent_info.get("id") or ""
        snap = self._sessions_cache
        if snap is None:
            try:
                snap = self.get_sessions(force=False)
            except Exception:
                snap = None
        for s in (snap or {}).get("sessions", []):
            if s.get("agent") == aid and str(s.get("lifecycle") or s.get("state") or "").lower() == "running":
                return True
        return False

    @staticmethod
    def _normalize_queue_match_text(text: str) -> str:
        s = re.sub(r"\s+", " ", (text or "").strip()).lower()
        # Strip trailing ellipsis produced by session preview truncation
        s = re.sub(r"(?:\.{2,}|…)+$", "", s).strip()
        # Strip leading slash-command token if the desktop stored only the body
        return s

    @classmethod
    def _queue_text_matches_prompt(cls, queued_text: str, active_prompt: str) -> bool:
        q = cls._normalize_queue_match_text(queued_text)
        p = cls._normalize_queue_match_text(active_prompt)
        if not q or not p:
            return False
        if q == p:
            return True
        # Handle slash-mode prefix (e.g. "/goal xxx" queued vs "xxx" stored in prompt)
        q_body = re.sub(r"^/[a-z0-9_-]+\s+", "", q).strip()
        if q_body and q_body == p:
            return True
        # Handle preview truncation: require >= 8 chars to avoid accidental short matches
        min_len = min(len(q), len(p))
        if min_len >= 8 and (p.startswith(q) or q.startswith(p)):
            return True
        if q_body and min(len(q_body), len(p)) >= 8 and (p.startswith(q_body) or q_body.startswith(p)):
            return True
        return False

    @classmethod
    def _prune_dispatched_queue_items(
        cls,
        items: list[dict[str, Any]],
        active_prompt: str,
        session_updated_epoch: float = 0.0,
    ) -> list[dict[str, Any]]:
        """Drop FIFO prefix of queued items once the Agent has already started executing them."""
        if not items or not active_prompt:
            return items
        matched_idx = -1
        for idx, item in enumerate(items):
            qtxt = str(item.get("text") or "").strip()
            if not cls._queue_text_matches_prompt(qtxt, active_prompt):
                continue
            # Guard against re-queuing identical text while the previous identical turn is still running:
            # if the prompt already matched at enqueue time, wait until session updated after enqueue.
            if item.get("matched_at_enqueue"):
                sent_ep = float(item.get("sent_epoch") or 0)
                if session_updated_epoch <= sent_ep + 1.0:
                    continue
            matched_idx = idx
        if matched_idx >= 0:
            return items[matched_idx + 1:]
        return items

    @staticmethod
    def _public_queue_item(item: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in item.items() if k != "dispatch_payload"}

    def _get_queue_lock(self) -> threading.Lock:
        lock = getattr(self, "_queue_lock", None)
        if lock is None:
            lock = threading.Lock()
            self._queue_lock = lock
        return lock

    def _record_queued_message(
        self,
        agent_id: str,
        session_id: str | None,
        text: str,
        *,
        hosted: bool = False,
        dispatch_payload: dict[str, Any] | None = None,
        session_title: str = "",
    ) -> dict[str, Any]:
        store = self._get_pending_queue_store()
        qkey = self._composer_queue_key(agent_id, session_id)
        rec = self._find_session_record(session_id) if session_id else None
        cur_prompt = str((rec or {}).get("user_prompt") or "")
        title = (session_title or str((rec or {}).get("title") or "")).strip()
        with self._get_queue_lock():
            item: dict[str, Any] = {
                "id": f"q_{int(time.time() * 1000)}_{len(store.get(qkey, [])) + 1}",
                "text": (text or "").strip(),
                "agent": agent_id,
                "session_id": (session_id or "").strip(),
                "session_title": title,
                "sent_at": datetime.now(tz=LOCAL_TZ).strftime("%H:%M:%S"),
                "sent_epoch": time.time(),
                "source": "app",
                "hosted": bool(hosted),
                # Non-hosted items were already injected into the desktop composer;
                # hosted items are held in VoPort Server until the session goes idle.
                "injected": not bool(hosted),
                "matched_at_enqueue": self._queue_text_matches_prompt(text, cur_prompt),
            }
            if dispatch_payload is not None:
                item["dispatch_payload"] = dict(dispatch_payload)
            items = store.setdefault(qkey, [])
            items.append(item)
            if len(items) > 12:
                del items[:-12]
            if hosted:
                self._save_persisted_hosted_queues_locked(store)
        return item

    def _pop_hosted_queue_item(self, agent_id: str, session_id: str | None, queue_id: str) -> dict[str, Any] | None:
        store = self._get_pending_queue_store()
        with self._get_queue_lock():
            for qk, arr in list(store.items()):
                for idx, item in enumerate(arr):
                    if item.get("id") == queue_id:
                        popped = arr.pop(idx)
                        if popped.get("hosted"):
                            self._save_persisted_hosted_queues_locked(store)
                        return popped
        return None

    def dispatch_due_hosted_queues(self, min_idle_polls: int = 2) -> list[dict[str, Any]]:
        """Dispatch FIFO head of any host-managed queue whose target session is genuinely idle.

        Safety guarantees:
        - Requires `min_idle_polls` consecutive idle observations (~3s at 1.5s poll interval)
          so brief pauses between tool calls never trigger premature injection.
        - Never optimistically dispatches when a session is missing from the latest snapshot
          or still within the post-send grace window.
        - Passes `require_idle=True` (`--require-idle`) to the desktop injector so if the
          desktop composer still shows a Stop button, injection aborts WITHOUT pasting and
          the item is placed back at the head of the host-managed queue.
        """
        store = self._get_pending_queue_store()
        has_hosted = False
        with self._get_queue_lock():
            for arr in store.values():
                if any(it.get("hosted") for it in arr):
                    has_hosted = True
                    break
        if not has_hosted:
            return []

        try:
            snap = self.get_sessions(force=True)
        except Exception:
            snap = self._sessions_cache
        sessions = (snap or {}).get("sessions", []) if isinstance(snap, dict) else []
        if not sessions:
            return []
        busy_by_sid: dict[str, bool] = {}
        for s in sessions:
            if isinstance(s, dict) and s.get("id"):
                is_busy = str(s.get("lifecycle") or s.get("state") or "").lower() in (
                    "running", "waiting_approval", "waiting_answer"
                )
                busy_by_sid[str(s["id"])] = is_busy
                raw_id = str(s.get("raw_session_id") or "").strip()
                if raw_id:
                    busy_by_sid[raw_id] = is_busy

        due: list[tuple[str, dict[str, Any]]] = []
        mutated = False
        now_epoch = time.time()
        required_polls = max(1, int(min_idle_polls))
        with self._get_queue_lock():
            for qk in list(store.keys()):
                arr = store.get(qk) or []
                if not arr:
                    continue
                head = arr[0]
                if not head.get("hosted"):
                    continue
                if (now_epoch - float(head.get("sent_epoch") or 0)) > QUEUE_MAX_AGE_SEC:
                    arr.pop(0)
                    mutated = True
                    continue
                sid = str(head.get("session_id") or "")
                raw_sid = sid.split(":", 1)[1] if ":" in sid else sid
                if sid:
                    known = (sid in busy_by_sid) or (bool(raw_sid) and raw_sid in busy_by_sid)
                    is_busy = (
                        not known
                        or busy_by_sid.get(sid, False)
                        or (bool(raw_sid) and busy_by_sid.get(raw_sid, False))
                        or self._is_within_post_send_grace(sid, grace_sec=3.0)
                    )
                    if is_busy:
                        head["_idle_streak"] = 0
                        continue
                streak = int(head.get("_idle_streak") or 0) + 1
                head["_idle_streak"] = streak
                if streak < required_polls:
                    continue
                due.append((qk, arr.pop(0)))
                mutated = True
            if mutated:
                self._save_persisted_hosted_queues_locked(store)

        dispatched: list[dict[str, Any]] = []
        for qk, item in due:
            aid = str(item.get("agent") or "codex")
            payload = item.get("dispatch_payload") or {}
            txt = str(payload.get("text") or item.get("text") or "").strip()
            if not txt:
                continue
            try:
                agent_info = self._resolve_agent(aid)
                res = self._inject_text(
                    agent_info=agent_info,
                    text=txt,
                    auto_send=True,
                    source=str(payload.get("source") or "text"),
                    duration_ms=int(payload.get("duration_ms") or 0),
                    asr_ms=int(payload.get("asr_ms") or 0),
                    segments=int(payload.get("segments") or 0),
                    target_session_id=str(payload.get("target_session_id") or item.get("session_id") or "") or None,
                    target_session_title=str(payload.get("target_session_title") or item.get("session_title") or "") or None,
                    skills=list(payload.get("skills") or []) or None,
                    interrupt_first=False,
                    bypass_queue=True,
                    require_idle=True,
                )
                if not res.get("ok") and res.get("error_code") == "target_session_busy":
                    # Desktop composer still has an active Stop button — put back at head and keep waiting!
                    item["_idle_streak"] = 0
                    with self._get_queue_lock():
                        store.setdefault(qk, []).insert(0, item)
                        self._save_persisted_hosted_queues_locked(store)
                    print(
                        f"[mobile] Deferred hosted queue item {item.get('id')} -> {aid}:{item.get('session_id')} (desktop still busy)",
                        flush=True,
                    )
                    continue
                if not res.get("ok"):
                    retries = int(item.get("_retry_count") or 0) + 1
                    item["_retry_count"] = retries
                    item["_idle_streak"] = 0
                    item["last_error"] = str(res.get("error") or res.get("error_code") or "dispatch_failed")
                    if retries <= 2:
                        with self._get_queue_lock():
                            store.setdefault(qk, []).insert(0, item)
                            self._save_persisted_hosted_queues_locked(store)
                    print(
                        f"[mobile] Hosted queue item {item.get('id')} failed (retry {retries}/2, code={res.get('error_code')}): {item['last_error']}",
                        flush=True,
                    )
                    dispatched.append({"id": item.get("id"), "ok": False, "error": item["last_error"], "result": res})
                    continue
                self._invalidate_composer_cache(aid)
                print(
                    f"[mobile] Auto-dispatched hosted queue item {item.get('id')} -> {aid}:{item.get('session_id')} (ok={res.get('ok')})",
                    flush=True,
                )
                dispatched.append({"id": item.get("id"), "ok": bool(res.get("ok")), "result": res})
            except Exception as exc:
                print(f"[mobile] Hosted queue dispatch error ({aid}): {exc}", flush=True)
                dispatched.append({"id": item.get("id"), "ok": False, "error": str(exc)})
        return dispatched

    def start_queue_dispatcher(self, interval_sec: float = 1.5) -> None:
        if getattr(self, "_queue_dispatcher_started", False):
            return
        self._queue_dispatcher_started = True

        def _loop() -> None:
            while True:
                time.sleep(interval_sec)
                try:
                    self.dispatch_due_hosted_queues()
                except Exception:
                    pass

        threading.Thread(target=_loop, name="voport-queue-dispatcher", daemon=True).start()

    def get_local_queues_summary(self) -> dict[str, Any]:
        """Flat list of all pending queued items across all Agents for the desktop Server UI."""
        agg = self.get_all_composer_queues().get("queues_by_agent") or {}
        flat: list[dict[str, Any]] = []
        for aid, by_sess in agg.items():
            try:
                aname = self._resolve_agent(aid).get("name") or aid
            except Exception:
                aname = aid
            for sid, items in (by_sess or {}).items():
                for it in items:
                    flat.append({
                        "id": it.get("id") or "",
                        "agent": aid,
                        "agent_name": aname,
                        "session_id": sid,
                        "session_title": it.get("session_title") or "",
                        "text": it.get("text") or "",
                        "sent_at": it.get("sent_at") or "",
                        "hosted": bool(it.get("hosted", False)),
                    })
        return {"ok": True, "count": len(flat), "items": flat}

    def _clear_queued_messages(self, agent_id: str, session_id: str | None = None, queue_id: str = "") -> None:
        store = self._get_pending_queue_store()
        with self._get_queue_lock():
            keys = [self._composer_queue_key(agent_id, session_id)]
            if not session_id:
                keys.extend([k for k in list(store.keys()) if k.startswith(f"{agent_id}:")])
            changed = False
            for k in keys:
                if k not in store:
                    continue
                before = len(store[k])
                if queue_id:
                    store[k] = [x for x in store[k] if x.get("id") != queue_id]
                else:
                    store[k] = []
                if len(store[k]) != before:
                    changed = True
            if changed:
                self._save_persisted_hosted_queues_locked(store)

    def get_composer_state(
        self,
        agent_key: str,
        session_id: str | None = None,
        force: bool = False,
    ) -> dict[str, Any]:
        agent_info = self._resolve_agent(agent_key)
        aid = agent_info["id"]
        sid = (session_id or "").strip()
        ckey = self._composer_queue_key(aid, sid)
        cache = getattr(self, "_composer_cache", None)
        if cache is None:
            cache = {}
            self._composer_cache = cache
        lock = getattr(self, "_composer_lock", None)
        if lock is None:
            lock = threading.Lock()
            self._composer_lock = lock
        now = time.monotonic()
        prev = cache.get(ckey)
        if not force and prev and (now - prev[0]) < 2.0:
            return dict(prev[1])

        ax_res: dict[str, Any] = {}
        with lock:
            now = time.monotonic()
            prev = cache.get(ckey)
            if not force and prev and (now - prev[0]) < 2.0:
                return dict(prev[1])
            if self.injector is not None and hasattr(self.injector, "inspect_composer"):
                try:
                    ax_res = self.injector.inspect_composer(agent_info["bundle_id"]) or {}
                except Exception as exc:
                    ax_res = {"ok": False, "message": str(exc)}

        store = self._get_pending_queue_store()
        now_epoch = time.time()

        # Build per-session running map so every queued item is pruned against its own session
        snap = self._sessions_cache
        if snap is None:
            try:
                snap = self.get_sessions(force=False)
            except Exception:
                snap = None
        snap_sessions = (snap or {}).get("sessions", []) if isinstance(snap, dict) else []
        running_by_sid = {
            str(s.get("id") or ""): (str(s.get("lifecycle") or s.get("state") or "").lower() == "running")
            for s in snap_sessions
            if s.get("agent") == aid
        }
        prompt_by_sid = {
            str(s.get("id") or ""): (
                str(s.get("user_prompt") or ""),
                float(s.get("updated_at_epoch") or 0),
            )
            for s in snap_sessions
            if s.get("agent") == aid and s.get("id")
        }
        any_running = any(running_by_sid.values())

        session_running = False
        if sid:
            rec = self._find_session_record(sid)
            if rec and str(rec.get("lifecycle") or rec.get("state") or "").lower() == "running":
                session_running = True
            # When locked to a specific session, only treat THAT session as busy
            is_busy = session_running
        else:
            is_busy = bool(ax_res.get("isBusy")) or any_running

        queues_by_session: dict[str, list[dict[str, Any]]] = {}
        for qk in list(store.keys()):
            if qk != aid and not qk.startswith(f"{aid}:"):
                continue
            item_sid = qk[len(aid) + 1:] if qk.startswith(f"{aid}:") else ""
            owner_busy = running_by_sid.get(item_sid, False) if item_sid else (bool(ax_res.get("isBusy")) or any_running)
            cleaned_list: list[dict[str, Any]] = []
            for item in store.get(qk, []):
                age = now_epoch - float(item.get("sent_epoch") or 0)
                if age > QUEUE_MAX_AGE_SEC:
                    continue
                if item.get("hosted"):
                    # Host-managed queue items stay queued until dispatched or explicitly cancelled.
                    cleaned_list.append(item)
                    continue
                is_app_queued = str(item.get("source") or "") == "app"
                if is_app_queued:
                    # Per-Agent idle grace window defined by its adapter.
                    grace_sec = get_adapter(aid).queue_idle_grace_sec()
                    if not owner_busy and age > grace_sec:
                        continue
                else:
                    # AX-detected desktop previews are only valid while busy.
                    if not owner_busy and age > 4.0:
                        continue
                cleaned_list.append(item)
            if item_sid and item_sid in prompt_by_sid:
                act_prompt, upd_ep = prompt_by_sid[item_sid]
                cleaned_list = self._prune_dispatched_queue_items(cleaned_list, act_prompt, upd_ep)
            store[qk] = cleaned_list
            if cleaned_list:
                queues_by_session[item_sid] = [self._public_queue_item(x) for x in cleaned_list]

        # Strictly return only the queue belonging to the currently targeted session (or active window if unlocked)
        kept = list(queues_by_session.get(sid, []))

        # Only attach desktop AX queued previews when unlocked (targeting active desktop window)
        if not sid:
            ax_queued = [str(x).strip() for x in (ax_res.get("queuedMessages") or []) if str(x).strip()]
            seen_texts = {str(x.get("text") or "").strip().lower() for x in kept}
            for idx, txt in enumerate(ax_queued):
                if txt.lower() not in seen_texts:
                    kept.append({
                        "id": f"ax_{idx}",
                        "text": txt,
                        "agent": aid,
                        "session_id": "",
                        "sent_at": "",
                        "source": "desktop",
                    })

        raw_desktop_ghost = str(ax_res.get("ghostPrompt") or "").strip()
        desktop_ghost = get_adapter(aid).sanitize_desktop_ghost_prompt(raw_desktop_ghost) if raw_desktop_ghost else ""
        if desktop_ghost and sid:
            win_title = str(ax_res.get("windowTitle") or "").strip()
            generic_app_titles = {aid.lower(), str(agent_info.get("name") or "").strip().lower(), "chatgpt", "codex", "antigravity", "workbuddy", "codebuddy", "claude"}
            if win_title and win_title.lower() not in generic_app_titles:
                rec = self._find_session_record(sid)
                if rec:
                    wt_clean = win_title.rstrip(".… ").strip().lower()
                    s_title = str(rec.get("title") or "").strip().lower()
                    s_proj = str(rec.get("project") or "").strip().lower()
                    wt_head = wt_clean[:18]
                    matches_session = (
                        (wt_head and (wt_head in s_title or wt_head in s_proj))
                        or (s_title and s_title[:18] in wt_clean)
                        or (s_proj and len(s_proj) >= 3 and s_proj in wt_clean)
                    )
                    if not matches_session:
                        desktop_ghost = ""

        out = {
            "ok": True,
            "agent": aid,
            "agent_name": agent_info["name"],
            "session_id": sid,
            "current_model": self._clean_current_model_name(ax_res.get("currentModel") or ""),
            "has_model_picker": bool(ax_res.get("hasModelPicker", False)),
            "is_busy": is_busy,
            "can_steer_now": bool(ax_res.get("canSteerNow", False)),
            "queued_messages": kept,
            "queues_by_session": queues_by_session,
            "ghost_prompt": desktop_ghost,
            "ghost_prompt_source": "desktop" if desktop_ghost else "",
        }
        cache[ckey] = (now, out)
        return dict(out)

    def get_all_composer_queues(self) -> dict[str, Any]:
        """AX-free queue snapshot for every agent, keyed by agent id.

        The activity view lists sessions from all agents at once. Previously the
        phone only fetched composer state for the single selected agent, so a
        queued item on any other agent (WorkBuddy while Antigravity is selected)
        could never reach a session card. One aggregate call avoids running an
        Accessibility inspection per agent on every poll. Each per-agent value
        mirrors the ``queues_by_session`` map returned by get_composer_state().
        """
        store = self._get_pending_queue_store()
        snap = self._sessions_cache
        if snap is None:
            try:
                snap = self.get_sessions(force=False)
            except Exception:
                snap = None
        sessions = (snap or {}).get("sessions", []) if isinstance(snap, dict) else []
        running_by_sid: dict[str, bool] = {}
        prompt_by_sid: dict[str, tuple[str, float]] = {}
        for sess in sessions:
            if isinstance(sess, dict):
                sid_s = str(sess.get("id") or "")
                running_by_sid[sid_s] = str(sess.get("lifecycle") or "") in (
                    "running", "waiting_approval", "waiting_answer"
                )
                if sid_s:
                    prompt_by_sid[sid_s] = (
                        str(sess.get("user_prompt") or ""),
                        float(sess.get("updated_at_epoch") or 0),
                    )
        now_epoch = time.time()
        out: dict[str, dict[str, list[dict[str, Any]]]] = {}
        for qk in list(store.keys()):
            aid = qk.split(":", 1)[0] if ":" in qk else qk
            item_sid = qk[len(aid) + 1:] if qk.startswith(f"{aid}:") else ""
            if item_sid:
                owner_busy = running_by_sid.get(item_sid, False)
            else:
                owner_busy = any(
                    busy for k, busy in running_by_sid.items() if k.startswith(f"{aid}:")
                )
            kept: list[dict[str, Any]] = []
            for item in store.get(qk, []):
                age = now_epoch - float(item.get("sent_epoch") or 0)
                if age > QUEUE_MAX_AGE_SEC:
                    continue
                if item.get("hosted"):
                    kept.append(item)
                    continue
                grace = get_adapter(aid).queue_idle_grace_sec() if str(item.get("source") or "") == "app" else 4.0
                if not owner_busy and age > grace:
                    continue
                kept.append(item)
            if item_sid and item_sid in prompt_by_sid:
                act_prompt, upd_ep = prompt_by_sid[item_sid]
                kept = self._prune_dispatched_queue_items(kept, act_prompt, upd_ep)
            store[qk] = kept
            if kept:
                out.setdefault(aid, {})[item_sid] = [self._public_queue_item(x) for x in kept]
        return {"ok": True, "agent": "all", "queues_by_agent": out}

    @staticmethod
    def _clean_current_model_name(raw: Any) -> str:
        """Strip transient desktop accessibility tooltip suffixes appended to the model label
        (e.g. 'Gemini Neon 中. 适用于 /btw 和此轮次之后发送的消息' -> 'Gemini Neon 中').
        """
        s = str(raw or "").strip()
        if not s:
            return ""
        # Keep only first line if multi-line description leaked in
        s = s.splitlines()[0].strip()
        # Strip '. 适用于...' / '。适用于...' / '. Applies to...' / '. Used for...'
        s = re.split(r"(?:\.\s*(?:适用于|Applies to|Used for|Will apply)|。\s*适用于)", s, maxsplit=1, flags=re.IGNORECASE)[0].strip()
        return s

    @staticmethod
    def _model_names_match(option_name: str, current_model: str) -> bool:
        opt = (option_name or "").strip().lower()
        cur = (current_model or "").strip().lower()
        if not opt or not cur:
            return False
        if opt == cur:
            return True
        if cur.startswith(opt + " ") or opt.startswith(cur + " "):
            return True
        return False

    @classmethod
    def _apply_selected_model(cls, models: list[dict[str, Any]], current_model: str) -> None:
        cur = (current_model or "").strip().lower()
        if not cur:
            return
        has_exact = any(str(m.get("name") or "").strip().lower() == cur for m in models)
        for m in models:
            opt = str(m.get("name") or "").strip()
            if has_exact:
                m["selected"] = (opt.lower() == cur)
            else:
                m["selected"] = cls._model_names_match(opt, cur)

    @classmethod
    def _read_workbuddy_models_from_cache(cls, current_model: str = "") -> list[dict[str, Any]]:
        """Read WorkBuddy's exact selectable model catalog from its local product-config cache."""
        cache_dir = Path.home() / ".workbuddy" / "cache"
        candidates: list[Path] = []
        if cache_dir.is_dir():
            candidates.extend(cache_dir.glob("acc-product-config-v3-*.json"))
            spill = cache_dir / "conversation-product-spill"
            if spill.is_dir():
                candidates.extend(spill.glob("acc-product-config-v3-*.json"))
        if not candidates:
            return []
        candidates.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        for cfg_path in candidates[:3]:
            try:
                data = json.loads(cfg_path.read_text(encoding="utf-8"))
            except Exception:
                continue
            raw_models = data.get("models")
            if not isinstance(raw_models, list) or not raw_models:
                continue
            by_id: dict[str, dict[str, Any]] = {}
            for m in raw_models:
                if isinstance(m, dict) and m.get("id"):
                    by_id[str(m["id"])] = m
            # WorkBuddy's primary chat agent ("cli") lists the exact visible picker model IDs in order
            ordered_ids: list[str] = []
            for ag in data.get("agents") or []:
                if isinstance(ag, dict) and ag.get("name") == "cli" and isinstance(ag.get("models"), list):
                    ordered_ids = [str(mid) for mid in ag["models"] if mid]
                    break
            if not ordered_ids:
                ordered_ids = list(by_id.keys())[:20]
            out: list[dict[str, Any]] = []
            seen_names: set[str] = set()
            for mid in ordered_ids:
                item = by_id.get(mid)
                if not item:
                    continue
                name = str(item.get("name") or "").strip()
                if not name:
                    continue
                low = name.lower()
                if low in seen_names:
                    continue
                seen_names.add(low)
                out.append(
                    {
                        "name": name,
                        "selected": False,
                    }
                )
            if len(out) >= 2:
                cls._apply_selected_model(out, current_model)
                return out
        return []

    def list_composer_models(self, agent_key: str, refresh: bool = False) -> dict[str, Any]:
        agent_info = self._resolve_agent(agent_key)
        aid = agent_info["id"]
        if self.injector is None or not hasattr(self.injector, "list_models"):
            return {
                "ok": False,
                "agent": aid,
                "current_model": "",
                "models": [],
                "error": "当前主机不支持读取模型列表",
            }
        mcache = getattr(self, "_models_cache", None)
        if mcache is None:
            mcache = {}
            self._models_cache = mcache
        now = time.monotonic()
        prev = mcache.get(aid)
        if not refresh and prev and (now - prev[0]) < 300.0 and prev[1].get("models"):
            cached = dict(prev[1])
            cached["models"] = [dict(m) for m in cached.get("models", [])]
            # Refresh current_model silently without clicking
            try:
                st = self.get_composer_state(aid, force=True)
                cur = str(st.get("current_model") or cached.get("current_model") or "").strip()
                if cur:
                    cached["current_model"] = cur
                    self._apply_selected_model(cached["models"], cur)
            except Exception:
                pass
            return cached

        if aid == "workbuddy":
            cur = ""
            try:
                st = self.get_composer_state(aid, force=True)
                cur = str(st.get("current_model") or "").strip()
            except Exception:
                pass
            wb_models = self._read_workbuddy_models_from_cache(cur)
            if len(wb_models) >= 2:
                out = {
                    "ok": True,
                    "agent": aid,
                    "agent_name": agent_info["name"],
                    "current_model": cur,
                    "models": wb_models,
                    "message": f"Found {len(wb_models)} models",
                }
                mcache[aid] = (now, out)
                return out

        res = self.injector.list_models(agent_info["bundle_id"])
        out = {
            "ok": bool(res.get("ok", False)),
            "agent": aid,
            "agent_name": agent_info["name"],
            "current_model": str(res.get("currentModel") or "").strip(),
            "models": list(res.get("models") or []),
            "message": str(res.get("message") or ""),
        }
        if not out["ok"]:
            out["error"] = out["message"] or "未能读取桌面端模型列表"
        else:
            mcache[aid] = (now, out)
            self._invalidate_composer_cache(aid)
        return out

    def switch_composer_model(self, agent_key: str, model_name: str) -> dict[str, Any]:
        agent_info = self._resolve_agent(agent_key)
        aid = agent_info["id"]
        target = (model_name or "").strip()
        if not target:
            raise ValueError("模型名称不能为空")
        if self.injector is None or not hasattr(self.injector, "switch_model"):
            return {"ok": False, "agent": aid, "error": "当前主机不支持切换模型"}
        res = self.injector.switch_model(agent_info["bundle_id"], target)
        self._invalidate_composer_cache(aid)
        mcache = getattr(self, "_models_cache", None)
        if isinstance(mcache, dict) and aid in mcache and res.get("ok"):
            new_cur = str(res.get("currentModel") or target).strip()
            mcache[aid][1]["current_model"] = new_cur
            self._apply_selected_model(mcache[aid][1].get("models", []), new_cur)
        return {
            "ok": bool(res.get("ok", False)),
            "agent": aid,
            "current_model": str(res.get("currentModel") or "").strip(),
            "switched_to": str(res.get("switchedTo") or target).strip(),
            "message": str(res.get("message") or ""),
            "error": "" if res.get("ok") else str(res.get("message") or "切换模型失败"),
        }

    def stop_composer_generation(self, agent_key: str, session_id: str | None = None) -> dict[str, Any]:
        agent_info = self._resolve_agent(agent_key)
        aid = agent_info["id"]
        if self.injector is None or not hasattr(self.injector, "stop_generation"):
            return {"ok": False, "agent": aid, "error": "当前主机不支持远程停止任务"}
        res = self.injector.stop_generation(agent_info["bundle_id"])
        if res.get("ok"):
            self._clear_queued_messages(aid, session_id)
            if session_id:
                # Also clear any unlocked queue for this agent so no stale pill remains
                self._clear_queued_messages(aid, None)
            self._sessions_fetched_at = 0.0
        self._invalidate_composer_cache(aid)
        return {
            "ok": bool(res.get("ok", False)),
            "agent": aid,
            "message": str(res.get("message") or "已发送停止指令"),
            "strategy": str(res.get("strategy") or ""),
            "error": "" if res.get("ok") else str(res.get("message") or "停止任务失败"),
        }

    def retry_session(
        self,
        agent_key: str,
        session_id: str | None = None,
        session_title: str | None = None,
    ) -> dict[str, Any]:
        agent_info = self._resolve_agent(agent_key)
        aid = agent_info["id"]
        if self.injector is None or not hasattr(self.injector, "click_retry"):
            return {"ok": False, "agent": aid, "error": "当前主机不支持远程点击重试按钮"}
        res = self.injector.click_retry(
            agent_info["bundle_id"],
            session_id=(session_id or "").strip(),
            session_title=(session_title or "").strip(),
        )
        if res.get("ok"):
            self._sessions_fetched_at = 0.0
            self._invalidate_composer_cache(aid)
        return {
            "ok": bool(res.get("ok", False)),
            "agent": aid,
            "message": str(res.get("message") or "已触发重试"),
            "strategy": str(res.get("strategy") or ""),
            "error_code": str(res.get("code") or ""),
            "error": "" if res.get("ok") else str(res.get("message") or "未找到重试按钮"),
        }

    def steer_queued_message(
        self,
        agent_key: str,
        queue_id: str = "",
        text: str = "",
        session_id: str | None = None,
        session_title: str | None = None,
    ) -> dict[str, Any]:
        agent_info = self._resolve_agent(agent_key)
        aid = agent_info["id"]
        sid = (session_id or "").strip() or None
        clean_text = (text or "").strip()
        # Resolve the stored queue item so we know whether its text is already
        # sitting in the desktop composer (App-queued) or only exists as a preview.
        stored_item = None
        if queue_id:
            for arr in self._get_pending_queue_store().values():
                for item in arr:
                    if item.get("id") == queue_id:
                        stored_item = item
                        break
                if stored_item:
                    break
        if stored_item:
            if not clean_text:
                clean_text = str(stored_item.get("text") or "").strip()
            if not sid and stored_item.get("session_id"):
                sid = str(stored_item.get("session_id") or "").strip() or None

        # 0. Host-managed queued item: never yet injected into desktop composer.
        #    Atomically pop it and immediately inject with interrupt_first=True (zero duplicate).
        if stored_item and stored_item.get("hosted"):
            popped = self._pop_hosted_queue_item(aid, sid, queue_id)
            payload = (popped or stored_item).get("dispatch_payload") or {}
            send_text = str(payload.get("text") or clean_text).strip()
            if send_text:
                self._invalidate_composer_cache(aid)
                res = self.inject_text(
                    aid,
                    send_text,
                    auto_send=True,
                    target_session_id=str(payload.get("target_session_id") or sid or "") or None,
                    target_session_title=str(payload.get("target_session_title") or session_title or "") or None,
                    skills=list(payload.get("skills") or []) or None,
                    interrupt_first=True,
                    bypass_queue=True,
                )
                if res.get("ok"):
                    res["steered"] = True
                    res["message"] = "已打断当前任务并立即发送"
                return res

        # 1. Try native desktop AX Steer / "Send now" button first (atomic, zero duplicate).
        if self.injector is not None and hasattr(self.injector, "steer_queued"):
            try:
                steer_res = self.injector.steer_queued(agent_info["bundle_id"])
                if steer_res.get("ok") and steer_res.get("code") == "ok":
                    self._clear_queued_messages(aid, sid, queue_id=queue_id)
                    self._invalidate_composer_cache(aid)
                    return {
                        "ok": True,
                        "agent": aid,
                        "strategy": str(steer_res.get("strategy") or "ax_steer_button"),
                        "steered": True,
                        "message": str(steer_res.get("message") or "已触发立即插队发送"),
                    }
            except Exception:
                pass

        # 2. For Agents whose desktop composer auto-submits queued text on stop
        #    (e.g. WorkBuddy/CodeBuddy), interrupt only — never re-paste and duplicate.
        if (
            stored_item
            and stored_item.get("source") == "app"
            and stored_item.get("injected")
            and get_adapter(aid).steer_uses_stop_only()
        ):
            if self.injector is not None and hasattr(self.injector, "stop_generation"):
                try:
                    stop_res = self.injector.stop_generation(agent_info["bundle_id"])
                    if stop_res.get("ok"):
                        self._clear_queued_messages(aid, sid, queue_id=queue_id)
                        self._invalidate_composer_cache(aid)
                        return {
                            "ok": True,
                            "agent": aid,
                            "strategy": "stop_generation",
                            "steered": True,
                            "message": "已打断当前任务，排队消息将立即发送（未重复发送）",
                        }
                except Exception:
                    pass
            # No way to interrupt: still never resend already-injected text.
            return {
                "ok": True,
                "agent": aid,
                "deduplicated": True,
                "message": "该消息已在桌面输入框排队，未重复发送",
            }

        # Fallback: interrupt current generation and immediately resend the queued message
        if clean_text:
            res = self.inject_text(
                aid,
                clean_text,
                auto_send=True,
                target_session_id=sid,
                target_session_title=session_title,
                interrupt_first=True,
            )
            if res.get("ok"):
                self._clear_queued_messages(aid, sid, queue_id=queue_id)
                res["steered"] = True
                res["message"] = "已打断当前任务并立即发送"
            return res

        return {"ok": False, "agent": aid, "error": "未找到可立即插队发送的排队内容"}

    @staticmethod
    def _split_skills_and_text(text: str, explicit_skills: list[str] | None = None) -> tuple[list[str], str]:
        skills: list[str] = []
        seen: set[str] = set()
        for raw in (explicit_skills or []):
            tok = str(raw or "").strip()
            if tok and tok.lower() not in seen:
                seen.add(tok.lower())
                skills.append(tok)
        body = (text or "").strip()
        while body:
            m = re.match(r"^(\$[A-Za-z0-9][A-Za-z0-9._-]{0,63})(?:\s+|$)", body)
            if not m:
                break
            tok = m.group(1)
            if tok.lower() not in seen:
                seen.add(tok.lower())
                skills.append(tok)
            body = body[m.end():].lstrip()
        return skills, body

    def inject_text(
        self,
        agent_key: str,
        text: str,
        auto_send: bool = False,
        client_msg_id: str | None = None,
        target_session_id: str | None = None,
        target_session_title: str | None = None,
        skills: list[str] | None = None,
        mcps: list[str] | None = None,
        attachments: list[dict[str, Any]] | None = None,
        interrupt_first: bool = False,
        new_session: bool = False,
        project_name: str | None = None,
        project_cwd: str | None = None,
        bypass_queue: bool = False,
    ) -> dict[str, Any]:
        agent_info = self._resolve_agent(agent_key)
        skill_tokens, clean = self._split_skills_and_text(text, skills)
        mcp_names = [str(m).strip() for m in (mcps or []) if str(m).strip()]
        att_paths = []
        for a in (attachments or []):
            if isinstance(a, dict) and str(a.get("path") or "").strip():
                att_paths.append(str(a["path"]).strip())
            elif isinstance(a, str) and a.strip():
                att_paths.append(a.strip())

        extra_lines: list[str] = []
        if mcp_names:
            extra_lines.append("请优先使用 MCP 工具：" + "、".join(mcp_names))
        if att_paths:
            extra_lines.append("参考附件路径：\n" + "\n".join(f"- {p}" for p in att_paths))
        if extra_lines:
            prefix = "\n".join(extra_lines)
            clean = f"{clean}\n\n{prefix}".strip() if clean else prefix

        if not clean and not skill_tokens:
            raise ValueError("输入内容不能为空")
        msg_id = (client_msg_id or "").strip()
        with self.inject_lock:
            now_mono = time.monotonic()
            # Prune expired idempotency entries (>60s)
            expired = [k for k, (ts, _) in self._recent_msg_ids.items() if now_mono - ts > 60.0]
            for k in expired:
                self._recent_msg_ids.pop(k, None)
            if msg_id and msg_id in self._recent_msg_ids:
                cached = dict(self._recent_msg_ids[msg_id][1])
                cached["deduplicated"] = True
                return cached
            res = self._inject_text(
                agent_info=agent_info,
                text=clean,
                auto_send=auto_send,
                source="text",
                duration_ms=0,
                asr_ms=0,
                segments=0,
                target_session_id=target_session_id,
                target_session_title=target_session_title,
                skills=skill_tokens,
                interrupt_first=interrupt_first,
                new_session=new_session,
                project_name=project_name,
                project_cwd=project_cwd,
                bypass_queue=bypass_queue,
            )
            if msg_id and res.get("ok"):
                self._recent_msg_ids[msg_id] = (now_mono, dict(res))
            return res

    @staticmethod
    def _find_cli_binary(name: str, extra_paths: tuple[Path, ...] = ()) -> str | None:
        env_var = f"{name.upper()}_BIN" if name in ("codex", "agy") else None
        found = resolve_binary(name, env_var=env_var)
        if found:
            return found
        for cand in extra_paths:
            if cand.is_file() and (sys.platform == "win32" or os.access(cand, os.X_OK)):
                return str(cand)
        return None

    def _find_session_record(self, session_id: str) -> dict[str, Any] | None:
        sid = (session_id or "").strip()
        if not sid:
            return None
        raw_sid = sid.split(":", 1)[1] if ":" in sid else sid
        snap = self._sessions_cache
        if snap is None:
            try:
                snap = self.get_sessions(force=False)
            except Exception:
                snap = None
        for s in (snap or {}).get("sessions", []):
            if s.get("id") == sid or s.get("raw_session_id") == raw_sid:
                return dict(s)
        return None

    def _record_sent_history(
        self, agent_key: str, text: str, auto_send: bool, source: str, *, dedup_recent: bool = False
    ) -> tuple[dict[str, list[str]], dict[str, list[dict[str, Any]]]]:
        with self.drafts_lock:
            self.drafts.setdefault(agent_key, [])
            recent = self.history.get(agent_key, [])[-5:]
            is_dup = dedup_recent and any(item.get("text") == text for item in recent)
            if auto_send:
                self.drafts[agent_key].clear()
                for item in self.history.get(agent_key, []):
                    if item.get("status") == "draft":
                        item["status"] = "sent"
                if not is_dup:
                    self._append_history_locked(agent_key, text, "sent", source)
            else:
                self.drafts[agent_key].append(text)
                if not is_dup:
                    self._append_history_locked(agent_key, text, "draft", source)
            drafts_copy = {k: list(v) for k, v in self.drafts.items()}
            history_copy = {k: [dict(x) for x in v] for k, v in self.history.items()}
        if auto_send:
            # Audible confirmation that the text reached the desktop chat box.
            # Best-effort and non-blocking; respects VOPORT_SOUND=0.
            sounds.play("sent", async_=True)
        return drafts_copy, history_copy

    def _dispatch_codex_session(
        self,
        raw_sid: str,
        cwd: str,
        text: str,
        routed_label: str,
        agent_key: str,
        source: str,
        duration_ms: int,
        asr_ms: int,
        segments: int,
        was_busy: bool = False,
    ) -> dict[str, Any]:
        home = Path.home()
        codex_bin = self._find_cli_binary(
            "codex",
            (
                home / ".local/bin/codex",
                Path("/opt/homebrew/bin/codex"),
                Path("/usr/local/bin/codex"),
            ),
        )
        if not codex_bin:
            return {
                "ok": False,
                "error_code": "cli_not_found",
                "error": "未找到本机 codex CLI，无法向后台 Codex 会话定向发送",
                "text": text,
                "agent": agent_key,
                "drafts": self.get_drafts(),
                "history": self.get_history(),
            }
        cmd = [codex_bin, "queue", "--thread", raw_sid, "--message", text, "--resume"]
        if cwd and Path(cwd).is_dir():
            cmd.extend(["-C", cwd])
        try:
            proc = subprocess.run(
                cmd,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=20,
                **_win_no_window_kwargs(),
            )
        except subprocess.TimeoutExpired:
            return {
                "ok": False,
                "error_code": "route_timeout",
                "error": f"向 Codex 会话「{routed_label}」排队发送超时",
                "text": text,
                "agent": agent_key,
                "drafts": self.get_drafts(),
                "history": self.get_history(),
            }
        except Exception as exc:
            return {
                "ok": False,
                "error_code": "route_failed",
                "error": f"调用 codex queue 失败：{exc}",
                "text": text,
                "agent": agent_key,
                "drafts": self.get_drafts(),
                "history": self.get_history(),
            }

        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip().splitlines()[-1]
            return {
                "ok": False,
                "error_code": "codex_queue_failed",
                "error": f"定向发送到 Codex 会话失败：{err}",
                "text": text,
                "agent": agent_key,
                "drafts": self.get_drafts(),
                "history": self.get_history(),
            }

        drafts_copy, history_copy = self._record_sent_history(agent_key, text, True, source)
        full_sid = f"codex:{raw_sid}"
        queued_item = self._record_queued_message(agent_key, full_sid, text) if was_busy else None
        self._invalidate_composer_cache(agent_key)
        print(
            f"[mobile] Routed via codex queue to thread={raw_sid[:12]} ({routed_label}, queued={bool(queued_item)}): {text}",
            flush=True,
        )
        return {
            "ok": True,
            "text": text,
            "agent": agent_key,
            "auto_send": True,
            "queued": bool(queued_item is not None),
            "queued_item": queued_item,
            "app_name": routed_label,
            "routed_session_id": full_sid,
            "routed_label": routed_label,
            "focus_strategy": "codex_queue",
            "paste_verified": True,
            "duration_ms": duration_ms,
            "asr_ms": asr_ms,
            "segments": segments,
            "drafts": drafts_copy,
            "history": history_copy,
        }

    def _inject_text(
        self,
        agent_info: dict[str, Any],
        text: str,
        auto_send: bool,
        source: str,
        duration_ms: int,
        asr_ms: int,
        segments: int,
        target_session_id: str | None = None,
        target_session_title: str | None = None,
        skills: list[str] | None = None,
        interrupt_first: bool = False,
        new_session: bool = False,
        project_name: str | None = None,
        project_cwd: str | None = None,
        bypass_queue: bool = False,
        require_idle: bool = False,
    ) -> dict[str, Any]:
        agent_key = agent_info["id"]
        clean_sid = "" if new_session else (target_session_id or "").strip()
        clean_proj = (project_name or "").strip()
        clean_cwd = (project_cwd or "").strip()
        skill_tokens = [str(s).strip() for s in (skills or []) if str(s).strip()]
        display_text = (" ".join(skill_tokens) + (" " + text if text else "")).strip() if skill_tokens else text
        skill_kwargs: dict[str, Any] = {"skills": skill_tokens} if skill_tokens else {}
        if interrupt_first:
            skill_kwargs["interrupt_first"] = True
        if require_idle:
            skill_kwargs["require_idle"] = True
        if new_session:
            skill_kwargs["new_session"] = True
            if clean_proj and clean_proj != "未归类对话":
                skill_kwargs["window_title"] = clean_proj
                if get_adapter(agent_key).requires_strict_project_new_session():
                    skill_kwargs["strict_project_new_session"] = True
        was_busy_before_send = False
        if auto_send and not interrupt_first and not new_session and not bypass_queue:
            try:
                was_busy_before_send = self._is_target_busy(agent_info, clean_sid or None)
            except Exception:
                was_busy_before_send = False

        # Host-managed queue (Plan A): when the targeted session is currently busy and the
        # user did not request interrupt_first, hold the message in VoPort Server until the
        # session finishes so '×' cancel is 100% reliable and never leaks to the desktop app.
        if auto_send and not interrupt_first and not new_session and not bypass_queue and clean_sid and was_busy_before_send:
            sess_rec_q = self._find_session_record(clean_sid)
            sess_title_q = (target_session_title or (sess_rec_q or {}).get("title") or "").strip()
            raw_sid_q = clean_sid.split(":", 1)[1] if ":" in clean_sid else clean_sid
            routed_label_q = sess_title_q or f"{agent_info['name']} · {raw_sid_q[:8]}"
            queued_item = self._record_queued_message(
                agent_key,
                clean_sid,
                display_text,
                hosted=True,
                session_title=sess_title_q,
                dispatch_payload={
                    "text": text,
                    "skills": skill_tokens,
                    "target_session_id": clean_sid,
                    "target_session_title": sess_title_q,
                    "source": source,
                    "duration_ms": duration_ms,
                    "asr_ms": asr_ms,
                    "segments": segments,
                },
            )
            drafts_copy, history_copy = self._record_sent_history(agent_key, display_text, auto_send, source, dedup_recent=bypass_queue)
            self._invalidate_composer_cache(agent_key)
            print(
                f"[mobile] Held in host-managed queue ({agent_info['name']} session={raw_sid_q[:12]}, id={queued_item['id']}): {display_text}",
                flush=True,
            )
            return {
                "ok": True,
                "text": text,
                "agent": agent_key,
                "auto_send": auto_send,
                "queued": True,
                "hosted_queue": True,
                "queued_item": self._public_queue_item(queued_item),
                "interrupted": False,
                "app_name": routed_label_q,
                "routed_session_id": clean_sid,
                "routed_label": routed_label_q,
                "focus_strategy": "host_queue",
                "paste_verified": True,
                "duration_ms": duration_ms,
                "asr_ms": asr_ms,
                "segments": segments,
                "drafts": drafts_copy,
                "history": history_copy,
            }

        if clean_sid:
            raw_sid = clean_sid.split(":", 1)[1] if ":" in clean_sid else clean_sid
            sess_rec = self._find_session_record(clean_sid)
            sess_title = (target_session_title or (sess_rec or {}).get("title") or "").strip()
            sess_project = ((sess_rec or {}).get("project") or "").strip()
            sess_cwd = ((sess_rec or {}).get("cwd") or "").strip()
            routed_label = sess_title or f"{agent_info['name']} · {raw_sid[:8]}"
            win_hint = sess_title or sess_project

            # 1. Sidebar-switchable Desktop apps (driven by per-Agent Adapter policy):
            #    switch directly via AX sidebar link/button + paste.
            #    CLI fallback is strictly gated by adapter.should_fallback_to_cli().
            adapter = get_adapter(agent_key)
            if adapter.can_use_sidebar_switch():
                if self.injector is None:
                    if adapter.should_fallback_to_cli(desktop_running=False, auto_send=auto_send):
                        return self._dispatch_codex_session(
                            raw_sid=raw_sid,
                            cwd=sess_cwd,
                            text=display_text,
                            routed_label=routed_label,
                            agent_key=agent_key,
                            source=source,
                            duration_ms=duration_ms,
                            asr_ms=asr_ms,
                            segments=segments,
                            was_busy=was_busy_before_send,
                        )
                    return {
                        "ok": False,
                        "error_code": "platform_unsupported",
                        "error": f"当前主机系统（{self.os_name}）暂不支持桌面侧边栏切会话",
                        "text": text,
                        "agent": agent_key,
                        "drafts": self.get_drafts(),
                        "history": self.get_history(),
                    }
                try:
                    extra_route_kwargs: dict[str, Any] = {}
                    dl = adapter.session_deeplink_url(raw_sid)
                    if dl:
                        extra_route_kwargs["deeplink_url"] = dl
                    proj_hint = str((sess_rec or {}).get("project") or "").strip()
                    if proj_hint and proj_hint != "未归类对话":
                        extra_route_kwargs["project_hint"] = proj_hint
                    res = self.injector.inject_target(
                        bundle_id=agent_info["bundle_id"],
                        agent_name=agent_info["name"],
                        text=text,
                        auto_send=auto_send,
                        agent_id=LEGACY_AGENT_IDS.get(agent_key, -1),
                        window_title=win_hint,
                        require_window_match=True,
                        session_id=raw_sid,
                        **skill_kwargs,
                        **extra_route_kwargs,
                    )
                    drafts_copy, history_copy = self._record_sent_history(agent_key, display_text, auto_send, source, dedup_recent=bypass_queue)
                    if auto_send and clean_sid:
                        self._record_session_send_ts(clean_sid)
                    queued_item = None
                    if auto_send and interrupt_first:
                        self._clear_queued_messages(agent_key, clean_sid or None)
                    elif auto_send and was_busy_before_send:
                        queued_item = self._record_queued_message(agent_key, clean_sid or None, display_text)
                    self._invalidate_composer_cache(agent_key)
                    print(
                        f"[mobile] Targeted {agent_info['name']} desktop session={raw_sid[:12]} "
                        f"(strategy={res.focus_strategy}, win={getattr(res, 'window_title', '')}, auto_send={auto_send}, interrupt={interrupt_first}): {text}",
                        flush=True,
                    )
                    return {
                        "ok": True,
                        "text": text,
                        "agent": agent_key,
                        "auto_send": auto_send,
                        "queued": bool(queued_item is not None),
                        "queued_item": queued_item,
                        "interrupted": bool(interrupt_first),
                        "app_name": routed_label,
                        "routed_session_id": clean_sid,
                        "routed_label": routed_label,
                        "focus_strategy": res.focus_strategy,
                        "paste_verified": res.paste_verified,
                        "duration_ms": duration_ms,
                        "asr_ms": asr_ms,
                        "segments": segments,
                        "drafts": drafts_copy,
                        "history": history_copy,
                    }
                except TargetAppNotRunningError as exc:
                    if adapter.should_fallback_to_cli(desktop_running=False, auto_send=auto_send):
                        return self._dispatch_codex_session(
                            raw_sid=raw_sid,
                            cwd=sess_cwd,
                            text=display_text,
                            routed_label=routed_label,
                            agent_key=agent_key,
                            source=source,
                            duration_ms=duration_ms,
                            asr_ms=asr_ms,
                            segments=segments,
                            was_busy=was_busy_before_send,
                        )
                    return {
                        "ok": False,
                        "error_code": getattr(exc, "code", "app_not_running"),
                        "error": str(exc),
                        "copied_to_clipboard": bool(getattr(exc, "copied_to_clipboard", False)),
                        "text": text,
                        "agent": agent_key,
                        "duration_ms": duration_ms,
                        "asr_ms": asr_ms,
                        "segments": segments,
                        "drafts": self.get_drafts(),
                        "history": self.get_history(),
                    }
                except (PermissionRequiredError, ChatInjectionError) as exc:
                    is_stopped = getattr(exc, "code", "") == "app_not_running"
                    if adapter.should_fallback_to_cli(desktop_running=not is_stopped, auto_send=auto_send):
                        return self._dispatch_codex_session(
                            raw_sid=raw_sid,
                            cwd=sess_cwd,
                            text=display_text,
                            routed_label=routed_label,
                            agent_key=agent_key,
                            source=source,
                            duration_ms=duration_ms,
                            asr_ms=asr_ms,
                            segments=segments,
                            was_busy=was_busy_before_send,
                        )
                    return {
                        "ok": False,
                        "error_code": getattr(exc, "code", "session_switch_failed"),
                        "error": str(exc),
                        "copied_to_clipboard": bool(getattr(exc, "copied_to_clipboard", False)),
                        "text": text,
                        "agent": agent_key,
                        "duration_ms": duration_ms,
                        "asr_ms": asr_ms,
                        "segments": segments,
                        "drafts": self.get_drafts(),
                        "history": self.get_history(),
                    }

            # 2. Other desktop apps (Codex, Claude Desktop, etc.): try matching an open desktop window first
            if self.injector is not None and win_hint:
                try:
                    res = self.injector.inject_target(
                        bundle_id=agent_info["bundle_id"],
                        agent_name=agent_info["name"],
                        text=text,
                        auto_send=auto_send,
                        agent_id=LEGACY_AGENT_IDS.get(agent_key, -1),
                        window_title=win_hint,
                        require_window_match=True,
                        **skill_kwargs,
                    )
                    drafts_copy, history_copy = self._record_sent_history(agent_key, display_text, auto_send, source, dedup_recent=bypass_queue)
                    if auto_send and clean_sid:
                        self._record_session_send_ts(clean_sid)
                    queued_item = None
                    if auto_send and interrupt_first:
                        self._clear_queued_messages(agent_key, clean_sid or None)
                    elif auto_send and was_busy_before_send:
                        queued_item = self._record_queued_message(agent_key, clean_sid or None, display_text)
                    self._invalidate_composer_cache(agent_key)
                    print(
                        f"[mobile] Window-matched inject into {agent_info['name']} "
                        f"(win={getattr(res, 'window_title', '')}, auto_send={auto_send}, interrupt={interrupt_first}): {text}",
                        flush=True,
                    )
                    return {
                        "ok": True,
                        "text": text,
                        "agent": agent_key,
                        "auto_send": auto_send,
                        "queued": bool(queued_item is not None),
                        "queued_item": queued_item,
                        "interrupted": bool(interrupt_first),
                        "app_name": routed_label,
                        "routed_session_id": clean_sid,
                        "routed_label": routed_label,
                        "focus_strategy": f"window_match:{res.focus_strategy}",
                        "paste_verified": res.paste_verified,
                        "duration_ms": duration_ms,
                        "asr_ms": asr_ms,
                        "segments": segments,
                        "drafts": drafts_copy,
                        "history": history_copy,
                    }
                except TypeError:
                    # Fallback for custom/mock injectors that don't accept window_title kwargs
                    pass
                except (TargetAppNotRunningError, ChatInjectionError) as exc:
                    if getattr(exc, "code", "") not in ("window_not_matched", "app_not_running"):
                        return {
                            "ok": False,
                            "error_code": getattr(exc, "code", "inject_failed"),
                            "error": str(exc),
                            "copied_to_clipboard": bool(getattr(exc, "copied_to_clipboard", False)),
                            "text": text,
                            "agent": agent_key,
                            "duration_ms": duration_ms,
                            "asr_ms": asr_ms,
                            "segments": segments,
                            "drafts": self.get_drafts(),
                            "history": self.get_history(),
                        }

            # 3. Codex background thread routing via `codex queue --thread <UUID> --message <text> --resume`
            if agent_key == "codex":
                if not auto_send:
                    return {
                        "ok": False,
                        "error_code": "draft_requires_active_window",
                        "error": f"后台 Codex 会话「{routed_label}」仅支持直接发送，请点发送按钮或先在电脑切到该窗口",
                        "text": text,
                        "agent": agent_key,
                        "drafts": self.get_drafts(),
                        "history": self.get_history(),
                    }
                return self._dispatch_codex_session(
                    raw_sid=raw_sid,
                    cwd=sess_cwd,
                    text=display_text,
                    routed_label=routed_label,
                    agent_key=agent_key,
                    source=source,
                    duration_ms=duration_ms,
                    asr_ms=asr_ms,
                    segments=segments,
                    was_busy=was_busy_before_send,
                )

            return {
                "ok": False,
                "error_code": "window_not_matched",
                "error": f"未在桌面找到「{routed_label}」窗口（该客户端暂不支持后台会话直发），请先在电脑切到该会话或取消顶部锁定",
                "text": text,
                "agent": agent_key,
                "drafts": self.get_drafts(),
                "history": self.get_history(),
            }

        if self.injector is None:
            return {
                "ok": False,
                "error_code": "platform_unsupported",
                "error": f"当前主机系统（{self.os_name}）暂未配置桌面窗口注入器；语音识别可正常使用。",
                "text": text,
                "agent": agent_key,
                "drafts": self.get_drafts(),
                "history": self.get_history(),
            }

        try:
            res = self.injector.inject_target(
                bundle_id=agent_info["bundle_id"],
                agent_name=agent_info["name"],
                text=text,
                auto_send=auto_send,
                agent_id=LEGACY_AGENT_IDS.get(agent_key, -1),
                **skill_kwargs,
            )
            drafts_copy, history_copy = self._record_sent_history(agent_key, display_text, auto_send, source, dedup_recent=bypass_queue)
            queued_item = None
            if auto_send and interrupt_first:
                self._clear_queued_messages(agent_key, clean_sid or None)
            elif auto_send and was_busy_before_send:
                queued_item = self._record_queued_message(agent_key, clean_sid or None, display_text)
            self._invalidate_composer_cache(agent_key)
            print(
                f"[mobile] Injected into {agent_info['name']} "
                f"({res.app_name}, strategy={res.focus_strategy}, verified={res.paste_verified}, auto_send={auto_send}, interrupt={interrupt_first}): {display_text}",
                flush=True,
            )
            return {
                "ok": True,
                "text": display_text,
                "agent": agent_key,
                "auto_send": auto_send,
                "new_session": bool(new_session),
                "project_name": clean_proj,
                "queued": bool(queued_item is not None),
                "queued_item": queued_item,
                "interrupted": bool(interrupt_first),
                "app_name": (f"{agent_info['name']} · {clean_proj}" if (new_session and clean_proj) else res.app_name),
                "focus_strategy": res.focus_strategy,
                "paste_verified": res.paste_verified,
                "duration_ms": duration_ms,
                "asr_ms": asr_ms,
                "segments": segments,
                "drafts": drafts_copy,
                "history": history_copy,
            }
        except (PermissionRequiredError, TargetAppNotRunningError, ChatInjectionError) as exc:
            return {
                "ok": False,
                "error_code": getattr(exc, "code", "inject_failed"),
                "error": str(exc),
                "copied_to_clipboard": bool(getattr(exc, "copied_to_clipboard", False)),
                "text": text,
                "agent": agent_key,
                "duration_ms": duration_ms,
                "asr_ms": asr_ms,
                "segments": segments,
                "drafts": self.get_drafts(),
                "history": self.get_history(),
            }

    def submit_chat(self, agent_key: str) -> dict[str, Any]:
        agent_info = self._resolve_agent(agent_key)
        aid = agent_info["id"]
        if self.injector is None:
            return {
                "ok": False,
                "error_code": "platform_unsupported",
                "error": f"当前主机系统（{self.os_name}）暂未配置桌面窗口发送器。",
                "agent": aid,
                "drafts": self.get_drafts(),
                "history": self.get_history(),
            }
        try:
            res = self.injector.submit_target(
                bundle_id=agent_info["bundle_id"],
                agent_name=agent_info["name"],
                agent_id=LEGACY_AGENT_IDS.get(aid, -1),
            )
            with self.drafts_lock:
                sent_text = "\n".join(self.drafts.get(aid, []))
                self.drafts.setdefault(aid, []).clear()
                changed = False
                for item in self.history.get(aid, []):
                    if item.get("status") == "draft":
                        item["status"] = "sent"
                        changed = True
                if changed:
                    self._save_history_locked()
                drafts_copy = {k: list(v) for k, v in self.drafts.items()}
                history_copy = {k: [dict(x) for x in v] for k, v in self.history.items()}
            print(f"[mobile] Submitted in {agent_info['name']} ({res.app_name})", flush=True)
            return {
                "ok": True,
                "agent": aid,
                "sent_text": sent_text,
                "app_name": res.app_name,
                "focus_strategy": res.focus_strategy,
                "drafts": drafts_copy,
                "history": history_copy,
            }
        except (PermissionRequiredError, TargetAppNotRunningError, ChatInjectionError) as exc:
            return {
                "ok": False,
                "error_code": getattr(exc, "code", "submit_failed"),
                "error": str(exc),
                "agent": aid,
                "drafts": self.get_drafts(),
                "history": self.get_history(),
            }

    def close(self) -> None:
        with self.codex_lock:
            if self._codex is not None:
                try:
                    self._codex.close()
                except Exception:
                    pass
                self._codex = None
        self._pool.shutdown(wait=False, cancel_futures=True)


class UdpDiscoveryResponder:
    def __init__(
        self, bind_host: str, discover_port: int, http_port: int, hostname: str, os_name: str
    ):
        self.http_port = http_port
        self.hostname = hostname
        self.os_name = os_name
        self.stop = threading.Event()
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
        except (AttributeError, OSError):
            pass
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        self.sock.bind((bind_host, discover_port))
        self.sock.settimeout(0.4)
        self.discover_port = self.sock.getsockname()[1]

    def start(self) -> None:
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self) -> None:
        while not self.stop.is_set():
            try:
                data, addr = self.sock.recvfrom(256)
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                msg = data.decode("ascii", "strict").strip()
            except UnicodeDecodeError:
                continue
            if msg.startswith("APV1_MOBILE_DISC"):
                reply = json.dumps(
                    {
                        "service": "voport-mobile",
                        "port": self.http_port,
                        "hostname": self.hostname,
                        "os": self.os_name,
                        "ips": local_lan_ips(),
                    },
                    ensure_ascii=False,
                ).encode("utf-8")
                try:
                    self.sock.sendto(reply, addr)
                except OSError:
                    pass

    def close(self) -> None:
        self.stop.set()
        try:
            self.sock.close()
        except OSError:
            pass


def make_handler(state: MobileCompanionState, http_port: int):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.0"
        timeout = 15

        def log_message(self, fmt: str, *args: Any) -> None:
            pass

        def _client_identity(self) -> tuple[str, str, str]:
            ip = str(self.client_address[0] if self.client_address else "")
            cid = (self.headers.get("X-VoPort-Client-Id") or "").strip()[:80]
            raw_name = (self.headers.get("X-VoPort-Client-Name") or "").strip()
            cname = unquote(raw_name)[:64] if raw_name else ""
            if not cid and ip and ip not in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
                cid = f"ip:{ip}"
            return cid, cname, ip

        def _check_auth(self, allow_revoked: bool = False) -> bool:
            token = state.auth_token
            if token:
                supplied = (
                    self.headers.get("X-VoPort-Token")
                    or self.headers.get("X-Passport-Token")
                    or ""
                ).strip()
                if not hmac.compare_digest(supplied, token):
                    self._send_json({"ok": False, "error": "访问令牌无效（请检查设备 Token）"}, status=401)
                    return False
            cid, cname, ip = self._client_identity()
            if cid:
                if not allow_revoked and state.is_client_revoked(cid):
                    self._send_json(
                        {
                            "ok": False,
                            "error_code": "device_revoked",
                            "error": "该电脑已取消与本手机的关联，如需继续使用请重新扫码配对",
                        },
                        status=403,
                    )
                    return False
                if not allow_revoked:
                    state.record_connected_client(cid, cname, ip)
            return True

        def _is_localhost(self) -> bool:
            client_ip = self.client_address[0] if self.client_address else ""
            return is_localhost_request(client_ip, self.headers)

        def _require_localhost(self) -> bool:
            if self._is_localhost():
                return True
            self._send_json(
                {"ok": False, "error": "配对接口仅限本机访问（localhost only）"},
                status=403,
                allow_cors=False,
            )
            return False

        def _send_json(
            self, payload: dict[str, Any], status: int = 200, allow_cors: bool = True
        ) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            try:
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Connection", "close")
                self.send_header("Cache-Control", "no-store")
                if allow_cors:
                    self.send_header("Access-Control-Allow-Origin", "*")
                    self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                    self.send_header("Access-Control-Allow-Headers", "Content-Type, X-VoPort-Token, X-Passport-Token, X-VoPort-Client-Id, X-VoPort-Client-Name")
                self.end_headers()
                self.wfile.write(body)
                self.close_connection = True
            except (BrokenPipeError, ConnectionResetError):
                pass

        def _send_html(self, html_body: str, status: int = 200) -> None:
            body = html_body.encode("utf-8")
            try:
                self.send_response(status)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Frame-Options", "DENY")
                self.end_headers()
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def do_OPTIONS(self) -> None:
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-VoPort-Token, X-Passport-Token, X-VoPort-Client-Id, X-VoPort-Client-Name")
            self.send_header("Connection", "close")
            self.send_header("Content-Length", "0")
            self.end_headers()
            self.close_connection = True

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path == "/m":
                self.send_response(302)
                self.send_header("Location", "/m/")
                self.send_header("Content-Length", "0")
                self.send_header("Connection", "close")
                self.end_headers()
                return
            if parsed.path == "/m/manifest.webmanifest":
                data = _build_web_app_manifest()
                self.send_response(200)
                self.send_header("Content-Type", "application/manifest+json; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(data)
                return
            if parsed.path.startswith("/m/"):
                web_root = _resolve_web_app_dir()
                if web_root is None:
                    self._send_json({"ok": False, "error": "Web app assets not bundled"}, status=404)
                    return
                rel = unquote(parsed.path[len("/m/"):]).lstrip("/")
                if not rel:
                    rel = "index.html"
                if ".." in Path(rel).parts or rel.startswith(("/", "\\")):
                    self.send_error(403)
                    return
                try:
                    target = (web_root / rel).resolve()
                    target.relative_to(web_root)
                except Exception:
                    self.send_error(403)
                    return
                if not target.is_file():
                    self.send_error(404)
                    return
                ext = target.suffix.lower()
                mime_map = {
                    ".html": "text/html; charset=utf-8",
                    ".js": "application/javascript; charset=utf-8",
                    ".css": "text/css; charset=utf-8",
                    ".json": "application/json; charset=utf-8",
                    ".svg": "image/svg+xml",
                    ".png": "image/png",
                    ".jpg": "image/jpeg",
                    ".jpeg": "image/jpeg",
                    ".webp": "image/webp",
                    ".ttf": "font/ttf",
                    ".woff2": "font/woff2",
                    ".woff": "font/woff",
                    ".ico": "image/x-icon",
                }
                ctype = mime_map.get(ext, "application/octet-stream")
                cache_ctl = "no-cache" if ext in (".html", ".js", ".css", ".json") else "public, max-age=3600"
                try:
                    data = target.read_bytes()
                except OSError:
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", cache_ctl)
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(data)
                return
            qs = parse_qs(parsed.query)

            # Localhost-only pairing endpoints (no X-VoPort-Token required)
            if parsed.path in ("/pair", "/pair/"):
                if not self._require_localhost():
                    return
                pref_host = qs.get("host", [""])[0].strip() or None
                self._send_html(render_pair_page_html(state.pair_info(http_port, preferred_host=pref_host)))
                return
            if parsed.path == "/api/pair-info":
                if not self._require_localhost():
                    return
                pref_host = qs.get("host", [""])[0].strip() or None
                self._send_json(state.pair_info(http_port, preferred_host=pref_host), allow_cors=False)
                return
            if parsed.path == "/api/ui-wake":
                if not self._require_localhost():
                    return
                self._send_json({"ok": True, "wake_seq": getattr(state, "_ui_wake_seq", 0)}, allow_cors=False)
                return
            if parsed.path == "/api/models-status":
                if not self._require_localhost():
                    return
                self._send_json(state.models_status(), allow_cors=False)
                return
            if parsed.path == "/api/uploads-cleanup":
                if not self._require_localhost():
                    return
                self._send_json(state.get_upload_cleanup_status(), allow_cors=False)
                return
            if parsed.path == "/api/local-queues":
                if not self._require_localhost():
                    return
                self._send_json(state.get_local_queues_summary(), allow_cors=False)
                return
            if parsed.path == "/api/local-clients":
                if not self._require_localhost():
                    return
                self._send_json(state.get_local_clients_summary(), allow_cors=False)
                return
            if parsed.path == "/api/reply-media":
                qs = parse_qs(parsed.query)
                if not self._is_localhost():
                    # Allow standard header auth OR ?token= query param so <img src="..."> works in WebView
                    tok = state.auth_token
                    if tok:
                        supplied = (
                            self.headers.get("X-VoPort-Token")
                            or self.headers.get("X-Passport-Token")
                            or (qs.get("token") or [""])[0]
                            or ""
                        ).strip()
                        if not hmac.compare_digest(supplied, tok):
                            self._send_json({"ok": False, "error": "Unauthorized"}, status=401)
                            return
                raw_p = unquote(str((qs.get("path") or [""])[0] or "").strip())
                if raw_p.lower().startswith("file://"):
                    raw_p = raw_p[7:]
                    if len(raw_p) >= 3 and raw_p[0] == "/" and raw_p[2] == ":" and raw_p[1].isalpha():
                        raw_p = raw_p[1:]
                if not raw_p:
                    self.send_error(400)
                    return
                try:
                    img_path = Path(raw_p).expanduser().resolve()
                except Exception:
                    self.send_error(400)
                    return
                ext = img_path.suffix.lower()
                mime_map = {
                    ".png": "image/png",
                    ".jpg": "image/jpeg",
                    ".jpeg": "image/jpeg",
                    ".webp": "image/webp",
                    ".gif": "image/gif",
                    ".bmp": "image/bmp",
                    ".svg": "image/svg+xml",
                }
                ctype = mime_map.get(ext)
                if not ctype or not img_path.is_file():
                    self.send_error(404)
                    return
                try:
                    fsize = img_path.stat().st_size
                    if fsize <= 0 or fsize > 20 * 1024 * 1024:
                        self.send_error(413)
                        return
                    data = img_path.read_bytes()
                except OSError:
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "private, max-age=300")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(data)
                return
            if parsed.path == "/api/update/check":
                if not self._is_localhost() and not self._check_auth():
                    return
                qs = parse_qs(parsed.query)
                force = str((qs.get("force") or ["0"])[0]).strip().lower() in ("1", "true", "yes")
                import updater as _updater
                res = _updater.check_for_updates(force=force)
                self._send_json(res)
                return
            if parsed.path == "/api/update/download":
                if not self._is_localhost() and not self._check_auth():
                    return
                qs = parse_qs(parsed.query)
                asset = str((qs.get("asset") or [_updater.ASSET_ANDROID if "_updater" in locals() else "VoPort-Android.apk"])[0]).strip()
                tag = str((qs.get("tag") or [""])[0]).strip()
                expected_sha = str((qs.get("sha256") or [""])[0]).strip()
                import updater as _updater
                try:
                    if not tag:
                        chk = _updater.check_for_updates(force=False)
                        if not chk.get("ok"):
                            raise RuntimeError(chk.get("error") or "update check failed")
                        tag = str(chk["latest_tag"])
                        if not expected_sha:
                            expected_sha = str(((chk.get("assets") or {}).get(asset) or {}).get("sha256") or "")
                    fpath = _updater.download_verified_asset(tag, asset, expected_sha256=expected_sha)
                    ctype = (
                        "application/vnd.android.package-archive"
                        if asset.endswith(".apk")
                        else "application/octet-stream"
                    )
                    self.send_response(200)
                    self.send_header("Content-Type", ctype)
                    self.send_header("Content-Length", str(fpath.stat().st_size))
                    self.send_header("Content-Disposition", f'attachment; filename="{asset}"')
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Connection", "close")
                    self.end_headers()
                    with fpath.open("rb") as fh:
                        while True:
                            chunk = fh.read(256 * 1024)
                            if not chunk:
                                break
                            self.wfile.write(chunk)
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=502)
                return
            if parsed.path.startswith("/api/agent-icon/"):
                if not self._require_localhost():
                    return
                fname = Path(unquote(parsed.path[len("/api/agent-icon/"):])).name
                if not fname or not re.fullmatch(r"[A-Za-z0-9._\-]+\.(svg|png)", fname):
                    self.send_error(404)
                    return
                icon_path = None
                meipass = getattr(sys, "_MEIPASS", None)
                icon_dirs = []
                if meipass:
                    icon_dirs.append(Path(meipass) / "assets" / "icons")
                icon_dirs.extend([
                    Path(__file__).resolve().parent.parent / "assets" / "icons",
                    ROOT / "assets" / "icons",
                    ROOT / "android" / "app" / "src" / "main" / "assets" / "www" / "assets" / "icons",
                ])
                for base_dir in icon_dirs:
                    cand = base_dir / fname
                    if cand.is_file():
                        icon_path = cand
                        break
                if icon_path is None:
                    self.send_error(404)
                    return
                ctype = "image/svg+xml" if fname.endswith(".svg") else "image/png"
                raw = icon_path.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Connection", "close")
                self.send_header("Cache-Control", "public, max-age=86400")
                self.end_headers()
                self.wfile.write(raw)
                self.close_connection = True
                return

            if parsed.path in ("/voport.apk", "/api/apk") or (
                parsed.path.startswith("/VoPort-Android-") and parsed.path.endswith(".apk")
            ):
                apk = None
                if parsed.path.startswith("/VoPort-Android-"):
                    cand = ROOT / "android" / "build" / Path(parsed.path).name
                    if cand.is_file():
                        apk = cand
                if apk is None:
                    apk = find_apk_path()
                if apk is None:
                    self._send_json({"ok": False, "error": "本机未找到已构建的 APK"}, status=404)
                    return
                dl_name = apk.name
                if dl_name == "voport.apk":
                    ver_apks = sorted(
                        (apk.parent).glob("VoPort-Android-v*-b*.apk"),
                        key=lambda p: p.stat().st_mtime,
                        reverse=True,
                    )
                    if ver_apks:
                        dl_name = ver_apks[0].name
                try:
                    raw = apk.read_bytes()
                except OSError:
                    self._send_json({"ok": False, "error": "APK 读取失败"}, status=500)
                    return
                try:
                    self.send_response(200)
                    self.send_header("Content-Type", "application/vnd.android.package-archive")
                    self.send_header("Content-Disposition", f'attachment; filename="{dl_name}"')
                    self.send_header("Content-Length", str(len(raw)))
                    self.send_header("Connection", "close")
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(raw)
                    self.close_connection = True
                except (BrokenPipeError, ConnectionResetError):
                    pass
                return

            if not self._check_auth():
                return
            if parsed.path == "/api/health":
                self._send_json(state.health(http_port))
            elif parsed.path == "/api/agents":
                self._send_json({"ok": True, "agents": state.agents_catalog})
            elif parsed.path == "/api/agents/rescan":
                fresh = state.refresh_agents_catalog()
                installed_count = sum(1 for a in fresh if a.get("installed"))
                self._send_json({"ok": True, "agents": fresh, "installed_count": installed_count})
            elif parsed.path == "/api/quota-providers":
                self._send_json({
                    "ok": True,
                    "templates": quota_store.PROVIDER_TEMPLATES,
                    "providers": state.quota_store.list_providers(include_secret=False),
                })
            elif parsed.path == "/api/attachments/check":
                sha = str(qs.get("sha256", [""])[0] or "").strip().lower()
                hit = state.quota_store.lookup_upload_hash(sha) if sha else None
                if hit:
                    self._send_json({
                        "ok": True,
                        "exists": True,
                        "deduplicated": True,
                        "sha256": hit["sha256"],
                        "path": hit["path"],
                        "filename": hit["filename"],
                        "size": hit["size"],
                        "mime": hit["mime"],
                    })
                else:
                    self._send_json({"ok": True, "exists": False, "sha256": sha})
            elif parsed.path == "/api/skills":
                agent_q = qs.get("agent", ["codex"])[0]
                try:
                    self._send_json(state.get_skills(agent_q))
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=500)
            elif parsed.path == "/api/prompt":
                agent_q = qs.get("agent", ["antigravity"])[0]
                sid_q = qs.get("session_id", [""])[0].strip()
                try:
                    self._send_json(state.get_interactive_prompt(agent_q, session_id=sid_q))
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=500)
            elif parsed.path == "/api/composer/state":
                agent_q = qs.get("agent", ["codex"])[0]
                sid_q = qs.get("session_id", [""])[0].strip() or None
                force_q = qs.get("force", ["0"])[0] in ("1", "true", "yes")
                try:
                    if agent_q.strip().lower() in ("all", "*"):
                        self._send_json(state.get_all_composer_queues())
                    else:
                        self._send_json(state.get_composer_state(agent_q, session_id=sid_q, force=force_q))
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=500)
            elif parsed.path == "/api/composer/models":
                agent_q = qs.get("agent", ["codex"])[0]
                refresh_q = qs.get("refresh", ["0"])[0] in ("1", "true", "yes")
                try:
                    self._send_json(state.list_composer_models(agent_q, refresh=refresh_q))
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=500)
            elif parsed.path == "/api/quotas":
                force = qs.get("force", ["0"])[0] in ("1", "true", "yes")
                try:
                    self._send_json(state.get_quotas(force=force))
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=500)
            elif parsed.path == "/api/sessions/reply":
                sid = qs.get("id", [""])[0]
                turns_raw = qs.get("turns", ["3"])[0]
                try:
                    turns_n = max(1, min(100, int(turns_raw)))
                except ValueError:
                    turns_n = 3
                try:
                    self._send_json(state.get_session_reply(sid, max_turns=turns_n))
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=500)
            elif parsed.path == "/api/sessions":
                force = qs.get("force", ["0"])[0] in ("1", "true", "yes")
                agent_filter = qs.get("agent", [""])[0]
                desktop_only = qs.get("desktop_only", ["0"])[0] in ("1", "true", "yes")
                since_etag = (qs.get("since_etag", [""])[0] or self.headers.get("If-None-Match") or "").strip().strip('"')
                try:
                    payload = state.get_sessions(agent=agent_filter, force=force, desktop_only=desktop_only)
                    sig_items = [
                        (
                            s.get("id"),
                            s.get("agent"),
                            s.get("lifecycle"),
                            s.get("activity"),
                            s.get("project"),
                            s.get("title"),
                            s.get("latest_step"),
                            s.get("reply_preview"),
                            s.get("ghost_prompt"),
                            s.get("updated_at"),
                            (s.get("token_usage") or {}).get("total") if isinstance(s.get("token_usage"), dict) else None,
                        )
                        for s in (payload.get("sessions") or [])
                    ]
                    etag = hashlib.sha1(
                        json.dumps(
                            {"c": payload.get("counts"), "s": sig_items},
                            ensure_ascii=False,
                            separators=(",", ":"),
                        ).encode("utf-8")
                    ).hexdigest()[:16]
                    if since_etag and since_etag == etag and not force:
                        self._send_json(
                            {
                                "ok": True,
                                "unchanged": True,
                                "etag": etag,
                                "fetched_at_epoch": payload.get("fetched_at_epoch"),
                                "fetched_at_label": payload.get("fetched_at_label"),
                            }
                        )
                    else:
                        out = dict(payload)
                        out["etag"] = etag
                        self._send_json(out)
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=500)
            elif parsed.path == "/api/chat/drafts":
                self._send_json(
                    {
                        "ok": True,
                        "drafts": state.get_drafts(),
                        "history": state.get_history(),
                        "history_limit": MAX_HISTORY_ITEMS,
                    }
                )
            else:
                self._send_json({"ok": False, "error": "Not found"}, status=404)

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            qs = parse_qs(parsed.query)
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                self._send_json({"ok": False, "error": "Invalid Content-Length"}, status=400)
                return

            # Localhost-only pairing token management endpoints
            if parsed.path == "/api/ui-wake":
                if not self._require_localhost():
                    return
                if length > 0:
                    self.rfile.read(min(length, 4096))
                next_seq = getattr(state, "_ui_wake_seq", 0) + 1
                state._ui_wake_seq = next_seq
                self._send_json({"ok": True, "wake_seq": next_seq}, allow_cors=False)
                return
            if parsed.path == "/api/models-download":
                if not self._require_localhost():
                    return
                mirror = "cn"
                if length > 0 and length <= 1024 * 64:
                    try:
                        body_obj = json.loads(self.rfile.read(length).decode("utf-8"))
                        if isinstance(body_obj, dict) and body_obj.get("mirror"):
                            mirror = str(body_obj["mirror"])
                    except Exception:
                        pass
                self._send_json(state.start_model_download(mirror=mirror), allow_cors=False)
                return
            if parsed.path == "/api/system-fix":
                if not self._require_localhost():
                    return
                if length > 0:
                    self.rfile.read(min(length, 4096))
                self._send_json(state.run_system_fix(http_port), allow_cors=False)
                return
            if parsed.path == "/api/local-clients/revoke":
                if not self._require_localhost():
                    return
                body_obj = {}
                if length > 0 and length <= 16384:
                    try:
                        body_obj = json.loads(self.rfile.read(length).decode("utf-8", errors="replace"))
                    except Exception:
                        body_obj = {}
                res = state.revoke_client(str(body_obj.get("client_id") or ""))
                self._send_json(res, allow_cors=False)
                return
            if parsed.path == "/api/local-update/apply":
                if not self._require_localhost():
                    return
                if length > 0 and length <= 16384:
                    try:
                        self.rfile.read(length)
                    except Exception:
                        pass
                import updater as _updater
                res = _updater.start_desktop_update_async(force_check=True)
                self._send_json(res, allow_cors=False)
                return
            if parsed.path == "/api/pair-ack":
                # Fresh QR code pairing re-authorizes a previously revoked client_id
                if not self._check_auth(allow_revoked=True):
                    return
                if length > 0 and length <= 16384:
                    try:
                        self.rfile.read(length)
                    except Exception:
                        pass
                cid, cname, ip = self._client_identity()
                if cid:
                    state.unrevoke_client(cid)
                    state.record_connected_client(cid, cname, ip)
                self._send_json({"ok": True, "client_id": cid})
                return
            if parsed.path == "/api/local-queues/cancel":
                if not self._require_localhost():
                    return
                body_obj = {}
                if length > 0 and length <= 16384:
                    try:
                        body_obj = json.loads(self.rfile.read(length).decode("utf-8", errors="replace"))
                    except Exception:
                        body_obj = {}
                aid_c = state._resolve_agent(str(body_obj.get("agent") or "codex"))["id"]
                state._clear_queued_messages(
                    aid_c,
                    session_id=str(body_obj.get("session_id") or "").strip() or None,
                    queue_id=str(body_obj.get("queue_id") or "").strip(),
                )
                state._invalidate_composer_cache(aid_c)
                self._send_json(state.get_local_queues_summary(), allow_cors=False)
                return
            if parsed.path == "/api/uploads-cleanup":
                if not self._require_localhost():
                    return
                body_obj = {}
                if length > 0 and length <= 16384:
                    try:
                        parsed_body = json.loads(self.rfile.read(length).decode("utf-8"))
                        if isinstance(parsed_body, dict):
                            body_obj = parsed_body
                    except Exception:
                        pass
                try:
                    res = state.update_upload_cleanup_policy(
                        enabled=body_obj.get("enabled") if "enabled" in body_obj else None,
                        days=body_obj.get("days") if "days" in body_obj else None,
                        run_now=bool(body_obj.get("run_now", False)),
                    )
                    self._send_json(res, allow_cors=False)
                except ValueError as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=400, allow_cors=False)
                return
            if parsed.path == "/api/open-logs":
                if not self._require_localhost():
                    return
                if length > 0:
                    self.rfile.read(min(length, 1024 * 16))
                log_dir = Path.home() / ".voport"
                try:
                    log_dir.mkdir(parents=True, exist_ok=True)
                    if sys.platform == "darwin":
                        subprocess.Popen(["open", str(log_dir)], stdin=subprocess.DEVNULL)
                    elif sys.platform == "win32":
                        os.startfile(str(log_dir))  # type: ignore[attr-defined]
                    else:
                        subprocess.Popen(["xdg-open", str(log_dir)], stdin=subprocess.DEVNULL)
                    self._send_json({"ok": True, "path": str(log_dir)}, allow_cors=False)
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=500, allow_cors=False)
                return
            if parsed.path in ("/api/pair-rotate", "/api/pair-disable"):
                if not self._require_localhost():
                    return
                if length > 1024 * 64:
                    self._send_json(
                        {"ok": False, "error": "Payload too large"},
                        status=413,
                        allow_cors=False,
                    )
                    return
                if length > 0:
                    self.rfile.read(length)
                if parsed.path == "/api/pair-rotate":
                    state.rotate_auth_token()
                else:
                    state.disable_auth_token()
                self._send_json(state.pair_info(http_port), allow_cors=False)
                return

            if not self._check_auth():
                return

            if parsed.path == "/api/attachments/upload-raw":
                if length <= 0 or length > 20 * 1024 * 1024:
                    self._send_json(
                        {"ok": False, "error": "附件大小超出允许范围（最大 20 MB）"},
                        status=400,
                    )
                    return
                raw_bytes = self.rfile.read(length)
                fname = qs.get("filename", ["attachment.jpg"])[0]
                mime = self.headers.get("Content-Type", "")
                try:
                    res = state.save_uploaded_bytes(fname, raw_bytes, mime=mime)
                    self._send_json(res)
                except ValueError as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=400)
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=500)
                return

            if parsed.path == "/api/voice/transcribe":
                if length <= 0 or length > MAX_AUDIO_BYTES:
                    self._send_json(
                        {"ok": False, "error": "音频大小超出允许范围（最大 3 分钟）"},
                        status=400,
                    )
                    return
                pcm = self.rfile.read(length)
                agent_key = qs.get("agent", ["codex"])[0].lower()
                auto_send = qs.get("auto_send", ["0"])[0] in ("1", "true", "yes")
                inject = qs.get("inject", ["1"])[0] not in ("0", "false", "no")
                session_id = qs.get("session_id", [""])[0].strip() or None
                session_title = qs.get("session_title", [""])[0].strip() or None
                new_session = qs.get("new_session", ["0"])[0] in ("1", "true", "yes")
                project_name = qs.get("project_name", [""])[0].strip() or None
                project_cwd = qs.get("project_cwd", [""])[0].strip() or None
                try:
                    res = state.transcribe_and_inject(
                        pcm,
                        agent_key,
                        auto_send=auto_send,
                        inject=inject,
                        target_session_id=session_id,
                        target_session_title=session_title,
                        new_session=new_session,
                        project_name=project_name,
                        project_cwd=project_cwd,
                    )
                    self._send_json(res, status=200)
                except ValueError as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=400)
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=500)
                return

            if length > 1024 * 256:
                self._send_json({"ok": False, "error": "Payload too large"}, status=413)
                return
            raw_body = self.rfile.read(length) if length > 0 else b"{}"
            try:
                data = json.loads(raw_body.decode("utf-8")) if raw_body else {}
                if isinstance(data, str):
                    # Backwards-compat: older clients double-encoded JSON body strings
                    data = json.loads(data) if data.strip() else {}
            except Exception:
                self._send_json({"ok": False, "error": "Invalid JSON body"}, status=400)
                return
            if not isinstance(data, dict):
                self._send_json({"ok": False, "error": "JSON body must be an object"}, status=400)
                return

            agent_key = str(data.get("agent") or "codex").lower()
            try:
                if parsed.path == "/api/chat/inject":
                    raw_skills = data.get("skills")
                    skills_list = raw_skills if isinstance(raw_skills, list) else []
                    raw_mcps = data.get("mcps")
                    mcps_list = raw_mcps if isinstance(raw_mcps, list) else []
                    raw_atts = data.get("attachments")
                    atts_list = raw_atts if isinstance(raw_atts, list) else []
                    res = state.inject_text(
                        agent_key,
                        str(data.get("text") or ""),
                        auto_send=bool(data.get("auto_send", False)),
                        client_msg_id=str(data.get("client_msg_id") or "") or None,
                        target_session_id=str(data.get("session_id") or "").strip() or None,
                        target_session_title=str(data.get("session_title") or "").strip() or None,
                        skills=skills_list,
                        mcps=mcps_list,
                        attachments=atts_list,
                        interrupt_first=bool(data.get("interrupt_first", False)),
                        new_session=bool(data.get("new_session", False)),
                        project_name=str(data.get("project_name") or "").strip() or None,
                        project_cwd=str(data.get("project_cwd") or "").strip() or None,
                    )
                    self._send_json(res)
                elif parsed.path == "/api/agents/rescan":
                    fresh = state.refresh_agents_catalog()
                    installed_count = sum(1 for a in fresh if a.get("installed"))
                    self._send_json({"ok": True, "agents": fresh, "installed_count": installed_count})
                elif parsed.path == "/api/quota-providers":
                    saved = state.quota_store.upsert_provider(data)
                    full_p = state.quota_store.get_provider(saved["id"], include_secret=True) or saved
                    bal = quota_store.query_provider_balance(full_p, timeout=6.0)
                    if bal.get("ok"):
                        state.quota_store.save_snapshot(saved["id"], bal)
                    state._quota_fetched_at = 0.0
                    self._send_json({"ok": True, "provider": saved, "balance": bal})
                elif parsed.path == "/api/quota-providers/test":
                    probe = dict(data)
                    if probe.get("id") and not probe.get("api_key"):
                        existing = state.quota_store.get_provider(str(probe["id"]), include_secret=True)
                        if existing:
                            probe["api_key"] = existing.get("api_key") or ""
                    bal = quota_store.query_provider_balance(probe, timeout=6.0)
                    self._send_json({"ok": bool(bal.get("ok")), "balance": bal})
                elif parsed.path == "/api/quota-providers/delete":
                    pid = str(data.get("id") or "").strip()
                    deleted = state.quota_store.delete_provider(pid) if pid else False
                    state._quota_fetched_at = 0.0
                    self._send_json({"ok": deleted, "id": pid})
                elif parsed.path == "/api/composer/model":
                    res = state.switch_composer_model(
                        agent_key=agent_key,
                        model_name=str(data.get("model") or ""),
                    )
                    self._send_json(res)
                elif parsed.path == "/api/composer/stop":
                    res = state.stop_composer_generation(
                        agent_key=agent_key,
                        session_id=str(data.get("session_id") or "").strip() or None,
                    )
                    self._send_json(res)
                elif parsed.path == "/api/sessions/retry":
                    res = state.retry_session(
                        agent_key=agent_key,
                        session_id=str(data.get("session_id") or "").strip() or None,
                        session_title=str(data.get("session_title") or "").strip() or None,
                    )
                    self._send_json(res)
                elif parsed.path == "/api/composer/steer":
                    res = state.steer_queued_message(
                        agent_key=agent_key,
                        queue_id=str(data.get("queue_id") or "").strip(),
                        text=str(data.get("text") or ""),
                        session_id=str(data.get("session_id") or "").strip() or None,
                        session_title=str(data.get("session_title") or "").strip() or None,
                    )
                    self._send_json(res)
                elif parsed.path == "/api/composer/queue-dismiss":
                    aid = state._resolve_agent(agent_key)["id"]
                    state._clear_queued_messages(
                        aid,
                        session_id=str(data.get("session_id") or "").strip() or None,
                        queue_id=str(data.get("queue_id") or "").strip(),
                    )
                    state._invalidate_composer_cache(aid)
                    self._send_json({"ok": True})
                elif parsed.path == "/api/attachments/upload":
                    res = state.save_uploaded_attachment(
                        filename=str(data.get("filename") or "attachment"),
                        content_b64=str(data.get("content_base64") or ""),
                        mime=str(data.get("mime") or ""),
                    )
                    self._send_json(res)
                elif parsed.path == "/api/sessions/respond":
                    raw_idx = data.get("option_indices")
                    idx_list = [int(x) for x in raw_idx] if isinstance(raw_idx, list) else []
                    raw_answers = data.get("answers")
                    res = state.respond_interactive_prompt(
                        agent_key=agent_key,
                        action=str(data.get("action") or "select"),
                        option_indices=idx_list,
                        option_label=str(data.get("option_label") or ""),
                        custom_text=str(data.get("custom_text") or ""),
                        answers=raw_answers if isinstance(raw_answers, list) else None,
                        session_id=str(data.get("session_id") or "").strip(),
                    )
                    self._send_json(res)
                elif parsed.path == "/api/chat/submit":
                    self._send_json(state.submit_chat(agent_key))
                elif parsed.path == "/api/chat/clear":
                    d_copy, h_copy = state.clear_drafts(agent_key)
                    self._send_json({"ok": True, "drafts": d_copy, "history": h_copy})
                else:
                    self._send_json({"ok": False, "error": "Not found"}, status=404)
            except ValueError as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=500)

    return Handler


def main() -> None:
    p = argparse.ArgumentParser(description="VoPort Mobile Companion HTTP + UDP Server")
    p.add_argument("--bind", default="0.0.0.0")
    p.add_argument("--port", type=int, default=DEFAULT_HTTP_PORT)
    p.add_argument("--discover-port", type=int, default=DEFAULT_DISCOVER_PORT)
    p.add_argument("--asr", choices=["auto", "sensevoice", "whisper"], default="auto")
    p.add_argument(
        "--no-asr",
        "--lightweight",
        dest="no_asr",
        action="store_true",
        help="Lightweight mode: skip loading offline ASR models",
    )
    p.add_argument("--hotwords", default=None)
    p.add_argument("--token", default=_env_first("VOPORT_TOKEN", "AI_PASSPORT_TOKEN"))
    p.add_argument(
        "--auto-token",
        action="store_true",
        help="Auto-generate and persist access token on first run if none is configured",
    )
    p.add_argument(
        "--quiet-qr",
        action="store_true",
        help="Do not print compact terminal pairing QR code on startup",
    )
    args = p.parse_args()

    effective_token = resolve_startup_token(cli_token=args.token, auto_token=args.auto_token)
    # Raise soft open-file limit above macOS launchd's tiny default (256) to prevent EMFILE stalls
    try:
        import resource as _resource
        _soft, _hard = _resource.getrlimit(_resource.RLIMIT_NOFILE)
        _target = min(4096, _hard) if _hard > 0 else 4096
        if _soft < _target:
            _resource.setrlimit(_resource.RLIMIT_NOFILE, (_target, _hard))
    except Exception:
        pass

    state = MobileCompanionState(
        asr_engine=args.asr,
        hotwords_path=args.hotwords,
        auth_token=effective_token,
        no_asr=args.no_asr,
    )
    state.warmup_asr_async()
    state.warmup_quotas_async()
    state.start_queue_dispatcher()

    _start_log_cap_watchdog()

    udp = UdpDiscoveryResponder(
        args.bind, args.discover_port, args.port, state.hostname, state.os_name
    )
    udp.start()

    server = VoPortHTTPServer((args.bind, args.port), make_handler(state, args.port))
    pair_data = state.pair_info(args.port)
    ips = ", ".join(pair_data["hosts"]) or "unavailable"
    mode_tag = "lightweight (--no-asr)" if state.lightweight_mode else f"asr={args.asr}"
    auth_tag = "token=enabled" if pair_data["auth_required"] else "token=off"
    print(
        f"[mobile] VoPort Mobile Server ({state.os_name}, {mode_tag}, {auth_tag}) "
        f"listening on HTTP :{args.port} / UDP :{udp.discover_port} | LAN IPs: {ips}",
        flush=True,
    )
    print(
        f"[mobile] Pair page (localhost only): http://127.0.0.1:{args.port}/pair",
        flush=True,
    )
    if not args.quiet_qr:
        try:
            print("[mobile] Scan QR with VoPort mobile app:", flush=True)
            print(pairing.render_terminal_qr(pair_data["uri"]), flush=True)
        except Exception as exc:
            print(f"[mobile] Terminal QR render skipped: {exc}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        udp.close()
        state.close()


if __name__ == "__main__":
    main()
