"""Inject transcribed voice text directly into AI agent chat windows on Windows.

Imports cleanly on macOS, Linux, and Windows: all Win32 ``ctypes.windll`` calls
are strictly guarded behind ``sys.platform == "win32"`` so unit tests and
cross-platform tooling work everywhere.
"""
from __future__ import annotations

from dataclasses import dataclass
import ctypes
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any, Callable, Protocol, Sequence

from chat_injector import (
    AGENT_TARGETS,
    ChatInjectionError,
    InjectionResult,
    TargetAppNotRunningError,
)
from wire import AGENT_ANTIGRAVITY, AGENT_CODEX

# Standard Windows terminal executables (used both for terminal fallback routing
# and for selecting Ctrl+Shift+V paste mode instead of plain Ctrl+V).
DEFAULT_TERMINAL_PROCESSES: tuple[str, ...] = (
    "WindowsTerminal.exe",
    "pwsh.exe",
    "powershell.exe",
    "cmd.exe",
    "wezterm-gui.exe",
    "wezterm.exe",
    "alacritty.exe",
)

EXTRA_TERMINAL_PROCESSES: tuple[str, ...] = (
    "conhost.exe",
    "mintty.exe",
    "Hyper.exe",
    "Tabby.exe",
)

TERMINAL_BUNDLE_IDS: frozenset[str] = frozenset(
    {
        "com.apple.terminal",
        "com.googlecode.iterm2",
        "com.mitchellh.ghostty",
        "net.kovidgoyal.kitty",
        "com.github.wez.wezterm",
        "org.alacritty",
        "dev.warp.warp-stable",
        "windows.terminal",
    }
)

# Win32 constants (pure integers, safe on all platforms)
CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002
SW_SHOW = 5
SW_RESTORE = 9
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
INPUT_HARDWARE = 2

KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_RETURN = 0x0D
VK_INSERT = 0x2D
VK_V = 0x56


@dataclass(frozen=True)
class WindowInfo:
    """Snapshot of a visible top-level Windows window."""

    hwnd: int
    pid: int
    process_name: str
    title: str
    is_minimized: bool = False
    z_order: int = -1


@dataclass(frozen=True)
class WindowsAgentTarget:
    """Mapping from a CC Switch agent to Windows process names & title patterns."""

    key: str
    display_name: str
    env_key: str
    processes: tuple[str, ...]
    title_patterns: tuple[str, ...]
    bundle_ids: tuple[str, ...] = ()
    aliases: tuple[str, ...] = ()
    terminal_fallback: bool = False


# All 18 CC Switch agents mapped to Windows process names & window title patterns.
# Each entry can be overridden via:
#   VOPORT_WIN_<ENV_KEY>_PROCESS="Exe1.exe,Exe2.exe"
#   VOPORT_WIN_<ENV_KEY>_TITLE="pattern1,pattern2"
WINDOWS_AGENT_TARGETS: tuple[WindowsAgentTarget, ...] = (
    WindowsAgentTarget(
        key="codex",
        display_name="Codex",
        env_key="CODEX",
        processes=("Codex.exe", "OpenAI.Codex.exe", "ChatGPT.exe"),
        title_patterns=("codex", "chatgpt"),
        bundle_ids=("com.openai.codex", "com.openai.chat"),
        aliases=("codex", "openai codex"),
        terminal_fallback=False,
    ),
    WindowsAgentTarget(
        key="antigravity",
        display_name="Antigravity",
        env_key="ANTIGRAVITY",
        processes=("Antigravity.exe", "GoogleAntigravity.exe"),
        title_patterns=("antigravity", r"\bagy\b"),
        bundle_ids=("com.google.antigravity",),
        aliases=("antigravity", "agy"),
        terminal_fallback=False,
    ),
    WindowsAgentTarget(
        key="claude",
        display_name="Claude Code",
        env_key="CLAUDE_CODE",
        processes=(),
        title_patterns=("claude code", "claude"),
        bundle_ids=(),
        aliases=("claude", "claude code", "claude-code"),
        terminal_fallback=True,
    ),
    WindowsAgentTarget(
        key="claude-desktop",
        display_name="Claude Desktop",
        env_key="CLAUDE_DESKTOP",
        processes=("Claude.exe", "ClaudeDesktop.exe"),
        title_patterns=("claude",),
        bundle_ids=("com.anthropic.claudefordesktop",),
        aliases=("claude-desktop", "claude desktop"),
        terminal_fallback=False,
    ),
    WindowsAgentTarget(
        key="gemini",
        display_name="Gemini CLI",
        env_key="GEMINI",
        processes=(),
        title_patterns=("gemini cli", "gemini"),
        bundle_ids=(),
        aliases=("gemini", "gemini cli", "gemini-cli"),
        terminal_fallback=True,
    ),
    WindowsAgentTarget(
        key="grokbuild",
        display_name="Grok Build",
        env_key="GROKBUILD",
        processes=(),
        title_patterns=("grok build", "grokbuild", r"\bgrok\b"),
        bundle_ids=(),
        aliases=("grokbuild", "grok build", "grok"),
        terminal_fallback=True,
    ),
    WindowsAgentTarget(
        key="opencode",
        display_name="OpenCode",
        env_key="OPENCODE",
        processes=("OpenCode.exe",),
        title_patterns=("opencode", "open code"),
        bundle_ids=(),
        aliases=("opencode", "open code"),
        terminal_fallback=True,
    ),
    WindowsAgentTarget(
        key="openclaw",
        display_name="OpenClaw",
        env_key="OPENCLAW",
        processes=("OpenClaw.exe",),
        title_patterns=("openclaw", "open claw"),
        bundle_ids=(),
        aliases=("openclaw", "open claw"),
        terminal_fallback=True,
    ),
    WindowsAgentTarget(
        key="hermes",
        display_name="Hermes",
        env_key="HERMES",
        processes=("Hermes.exe",),
        title_patterns=("hermes",),
        bundle_ids=("com.nousresearch.hermes",),
        aliases=("hermes",),
        terminal_fallback=True,
    ),
    WindowsAgentTarget(
        key="pi",
        display_name="Pi",
        env_key="PI",
        processes=(),
        title_patterns=(r"\bpi\b", "pi-coding"),
        bundle_ids=(),
        aliases=("pi",),
        terminal_fallback=True,
    ),
    WindowsAgentTarget(
        key="mcode",
        display_name="MiniMax Code",
        env_key="MCODE",
        processes=(),
        title_patterns=("minimax code", "minimax", r"\bmcode\b"),
        bundle_ids=(),
        aliases=("mcode", "minimax code", "minimax"),
        terminal_fallback=True,
    ),
    WindowsAgentTarget(
        key="kimi",
        display_name="Kimi Code",
        env_key="KIMI",
        processes=(),
        title_patterns=("kimi code", r"\bkimi\b"),
        bundle_ids=(),
        aliases=("kimi", "kimi code"),
        terminal_fallback=True,
    ),
    WindowsAgentTarget(
        key="dsh",
        display_name="DeepSeek Harness",
        env_key="DSH",
        processes=(),
        title_patterns=("deepseek harness", "deepseek", r"\bdsh\b"),
        bundle_ids=(),
        aliases=("dsh", "deepseek harness", "deepseek"),
        terminal_fallback=True,
    ),
    WindowsAgentTarget(
        key="omp",
        display_name="Oh My Pi",
        env_key="OMP",
        processes=(),
        title_patterns=("oh my pi", "oh-my-pi", r"\bomp\b"),
        bundle_ids=(),
        aliases=("omp", "oh my pi", "oh-my-pi"),
        terminal_fallback=True,
    ),
    WindowsAgentTarget(
        key="copilot",
        display_name="Copilot CLI",
        env_key="COPILOT",
        processes=(),
        title_patterns=("copilot cli", "github copilot", "copilot"),
        bundle_ids=(),
        aliases=("copilot", "copilot cli", "github copilot"),
        terminal_fallback=True,
    ),
    WindowsAgentTarget(
        key="workbuddy",
        display_name="WorkBuddy",
        env_key="WORKBUDDY",
        processes=("WorkBuddy.exe", "WorkBuddy-app.exe"),
        title_patterns=("workbuddy", "work buddy"),
        bundle_ids=("com.tencent.workbuddy",),
        aliases=("workbuddy", "work buddy"),
        terminal_fallback=False,
    ),
    WindowsAgentTarget(
        key="workbuddy-ai",
        display_name="WorkBuddy AI",
        env_key="WORKBUDDY_AI",
        processes=("WorkBuddy AI.exe", "WorkBuddyAI.exe", "WorkBuddy-AI.exe", "WorkBuddyAI-app.exe"),
        title_patterns=("workbuddy ai",),
        bundle_ids=("com.workbuddy.workbuddy-ai",),
        aliases=("workbuddy-ai", "workbuddy ai"),
        terminal_fallback=False,
    ),
    WindowsAgentTarget(
        key="codebuddy",
        display_name="CodeBuddy",
        env_key="CODEBUDDY",
        processes=("CodeBuddy.exe", "CodeBuddy CN.exe", "CodeBuddyCN.exe"),
        title_patterns=("codebuddy", "code buddy"),
        bundle_ids=("com.tencent.codebuddy",),
        aliases=("codebuddy", "code buddy", "codebuddy cn"),
        terminal_fallback=False,
    ),
    WindowsAgentTarget(
        key="zcode",
        display_name="ZCode",
        env_key="ZCODE",
        processes=("ZCode.exe",),
        title_patterns=("zcode",),
        bundle_ids=(),
        aliases=("zcode",),
        terminal_fallback=True,
    ),
)

_TARGETS_BY_ALIAS: dict[str, WindowsAgentTarget] = {}
_TARGETS_BY_BUNDLE: dict[str, WindowsAgentTarget] = {}
for _t in WINDOWS_AGENT_TARGETS:
    _TARGETS_BY_ALIAS[_t.key.lower()] = _t
    _TARGETS_BY_ALIAS[_t.display_name.lower()] = _t
    for _alias in _t.aliases:
        _TARGETS_BY_ALIAS[_alias.lower()] = _t
    for _bid in _t.bundle_ids:
        _TARGETS_BY_BUNDLE[_bid.lower()] = _t


def _parse_csv_env(env_name: str) -> tuple[str, ...]:
    raw = (os.environ.get(env_name) or "").strip()
    if not raw:
        return ()
    return tuple(part.strip() for part in raw.split(",") if part.strip())


def get_terminal_processes() -> tuple[str, ...]:
    """Return configured Windows terminal executable names (env-overridable)."""
    override = _parse_csv_env("VOPORT_WIN_TERMINAL_PROCESSES") or _parse_csv_env("PASSPORT_WIN_TERMINAL_PROCESSES")
    if override:
        return override
    return DEFAULT_TERMINAL_PROCESSES


def is_terminal_process(process_name: str) -> bool:
    """Return True if *process_name* is a known Windows terminal emulator."""
    low = (process_name or "").strip().lower()
    if not low:
        return False
    configured = {p.lower() for p in get_terminal_processes()}
    extras = {p.lower() for p in EXTRA_TERMINAL_PROCESSES}
    return low in configured or low in extras


def resolve_agent_target(bundle_id: str, agent_name: str) -> WindowsAgentTarget:
    """Resolve a target agent profile (with env var overrides applied)."""
    name_norm = (agent_name or "").strip().lower()
    bid_norm = (bundle_id or "").strip().lower()

    base: WindowsAgentTarget | None = _TARGETS_BY_ALIAS.get(name_norm)
    if base is None and bid_norm:
        base = _TARGETS_BY_BUNDLE.get(bid_norm)

    if base is None:
        # Dynamic fallback for custom agents added in host/agents.json (e.g., Cursor, Windsurf).
        slug = re.sub(r"[^a-z0-9]+", "_", name_norm or bid_norm).strip("_") or "custom"
        env_key = slug.upper()
        procs: list[str] = []
        if bid_norm.endswith(".exe"):
            procs.append(bundle_id.strip())
        elif name_norm:
            compact = re.sub(r"\s+", "", agent_name.strip())
            if compact:
                procs.append(f"{compact}.exe")
        patterns = tuple(p for p in (name_norm,) if p)
        is_term_bundle = bid_norm in TERMINAL_BUNDLE_IDS
        base = WindowsAgentTarget(
            key=slug,
            display_name=agent_name or bundle_id or "Custom Agent",
            env_key=env_key,
            processes=tuple(procs),
            title_patterns=patterns,
            bundle_ids=(bundle_id,) if bundle_id else (),
            aliases=(name_norm,) if name_norm else (),
            terminal_fallback=is_term_bundle,
        )

    proc_override = _parse_csv_env(f"VOPORT_WIN_{base.env_key}_PROCESS") or _parse_csv_env(f"PASSPORT_WIN_{base.env_key}_PROCESS")
    title_override = _parse_csv_env(f"VOPORT_WIN_{base.env_key}_TITLE") or _parse_csv_env(f"PASSPORT_WIN_{base.env_key}_TITLE")
    if not proc_override and not title_override:
        return base
    return WindowsAgentTarget(
        key=base.key,
        display_name=base.display_name,
        env_key=base.env_key,
        processes=proc_override or base.processes,
        title_patterns=title_override or base.title_patterns,
        bundle_ids=base.bundle_ids,
        aliases=base.aliases,
        terminal_fallback=base.terminal_fallback,
    )


def _title_matches(title: str, patterns: Sequence[str]) -> bool:
    if not title or not patterns:
        return False
    low = title.lower()
    for pat in patterns:
        p = (pat or "").strip()
        if not p:
            continue
        if any(ch in p for ch in ("\\", "^", "$", "[", "]", "(", ")", "|", "?", "*", "+")):
            try:
                if re.search(p, title, flags=re.IGNORECASE):
                    return True
            except re.error:
                if p.lower() in low:
                    return True
        else:
            if p.lower() in low:
                return True
    return False


def _is_generic_app_window_title(title: str) -> bool:
    t = (title or "").strip().lower()
    return t in {
        "",
        "workbuddy",
        "workbuddy ai",
        "codebuddy",
        "claude",
        "codex",
        "chatgpt",
        "antigravity",
        "deepseek",
        "deepseek harness",
        "muse",
        "grok",
    }


def _strip_project_prefix(title: str) -> str:
    raw = (title or "").strip()
    if "·" in raw:
        tail = raw.split("·", 1)[1].strip()
        if len(tail) >= 2:
            return tail
    return raw


def _window_title_matches_session(window_title: str, session_title: str) -> bool:
    wt = (window_title or "").strip().lower()
    st = _strip_project_prefix(session_title).strip().lower()
    if not wt or not st or _is_generic_app_window_title(wt):
        return False
    if wt == st or st in wt or wt in st:
        return True
    wt_clean = wt.rstrip(".… ")
    st_clean = st.rstrip(".… ")
    if len(wt_clean) >= 6 and (st_clean.startswith(wt_clean) or wt_clean.startswith(st_clean)):
        return True
    return False


def match_target_window(
    windows: Sequence[WindowInfo],
    target: WindowsAgentTarget,
) -> tuple[WindowInfo, str] | None:
    """Pick the best matching visible window for *target*.

    Returns ``(window, match_strategy)`` or ``None`` if no matching window is open.
    Ranking (highest priority first, preferring non-minimized windows, tie-broken by Z-order):
      1. ``win32_process_title``: process matches target AND title matches target
      2. ``win32_process``: process matches target
      3. ``win32_terminal_title``: terminal window whose title mentions target
      4. ``win32_title``: non-terminal window whose title matches target
         (ONLY allowed when the target has no dedicated desktop process list or allows terminal fallback;
          never misroute a closed desktop app like WorkBuddy into a browser tab or Explorer folder!)
      5. ``win32_terminal_fallback``: any active terminal window (only if ``target.terminal_fallback``)
    """
    proc_set = {p.lower() for p in target.processes if p}
    allow_title_only_match = target.terminal_fallback or not proc_set
    terminal_set = {p.lower() for p in get_terminal_processes()}
    all_terminal_set = terminal_set | {p.lower() for p in EXTRA_TERMINAL_PROCESSES}

    best: tuple[int, int, int, WindowInfo, str] | None = None

    def _consider(rank: int, win: WindowInfo, strategy: str) -> None:
        nonlocal best
        cand = (rank, 1 if win.is_minimized else 0, win.z_order, win, strategy)
        if best is None or (cand[0], cand[1], cand[2]) < (best[0], best[1], best[2]):
            best = cand

    for idx, win in enumerate(windows):
        z = win.z_order if win.z_order >= 0 else idx
        w = WindowInfo(
            hwnd=win.hwnd,
            pid=win.pid,
            process_name=win.process_name,
            title=win.title,
            is_minimized=win.is_minimized,
            z_order=z,
        )
        proc_low = (w.process_name or "").lower()
        title_hit = _title_matches(w.title, target.title_patterns)
        is_proc_hit = bool(proc_set) and proc_low in proc_set
        is_term = proc_low in all_terminal_set

        if is_proc_hit and title_hit:
            _consider(1, w, "win32_process_title")
        elif is_proc_hit and (w.title.strip() or not target.terminal_fallback):
            # For Copilot CLI where Code.exe is shared with VS Code, prefer title match
            # over plain Code.exe unless no title-matched window exists.
            _consider(2, w, "win32_process")
        elif is_term and title_hit:
            _consider(3, w, "win32_terminal_title")
        elif allow_title_only_match and (not is_term) and title_hit:
            _consider(4, w, "win32_title")
        elif target.terminal_fallback and proc_low in terminal_set:
            _consider(5, w, "win32_terminal_fallback")
        elif target.terminal_fallback and is_term:
            _consider(6, w, "win32_terminal_fallback")

    if best is None:
        return None
    return best[3], best[4]


class Win32BackendProtocol(Protocol):
    """Abstract Win32 operations so WindowsChatInjector is cleanly mockable."""

    def enum_windows(self) -> list[WindowInfo]: ...
    def get_foreground_window(self) -> int:
        return int(self._user32.GetForegroundWindow() or 0)

    def get_window_pid(self, hwnd: int) -> int:
        if not hwnd:
            return 0
        pid = self._wintypes.DWORD(0)
        self._user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return int(pid.value)

    def focus_window(self, hwnd: int) -> bool: ...
    def get_clipboard_text(self) -> str | None: ...
    def set_clipboard_text(self, text: str) -> bool: ...
    def send_key_combo(self, vk_codes: Sequence[int]) -> bool: ...


# ---------------------------------------------------------------------------
# Win32 ctypes structures (defined unconditionally for cross-platform testing;
# actual DLL access is strictly guarded behind sys.platform == "win32").
# ---------------------------------------------------------------------------

ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_int32),
        ("dy", ctypes.c_int32),
        ("mouseData", ctypes.c_uint32),
        ("dwFlags", ctypes.c_uint32),
        ("time", ctypes.c_uint32),
        ("dwExtraInfo", ULONG_PTR),
    ]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.c_uint16),
        ("wScan", ctypes.c_uint16),
        ("dwFlags", ctypes.c_uint32),
        ("time", ctypes.c_uint32),
        ("dwExtraInfo", ULONG_PTR),
    ]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", ctypes.c_uint32),
        ("wParamL", ctypes.c_uint16),
        ("wParamH", ctypes.c_uint16),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", _MOUSEINPUT),
        ("ki", _KEYBDINPUT),
        ("hi", _HARDWAREINPUT),
    ]


class _INPUT(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_uint32),
        ("union", _INPUT_UNION),
    ]


def build_key_combo_inputs(vk_codes: Sequence[int]) -> list[_INPUT]:
    """Build Win32 SendInput KEYBDINPUT sequence for pressing & releasing *vk_codes*."""
    events: list[_INPUT] = []
    for vk in vk_codes:
        inp = _INPUT()
        inp.type = INPUT_KEYBOARD
        inp.union.ki = _KEYBDINPUT(wVk=int(vk), wScan=0, dwFlags=0, time=0, dwExtraInfo=0)
        events.append(inp)
    for vk in reversed(vk_codes):
        inp = _INPUT()
        inp.type = INPUT_KEYBOARD
        inp.union.ki = _KEYBDINPUT(
            wVk=int(vk), wScan=0, dwFlags=KEYEVENTF_KEYUP, time=0, dwExtraInfo=0
        )
        events.append(inp)
    return events


def build_unicode_text_inputs(text: str) -> list[_INPUT]:
    """Build Win32 SendInput KEYEVENTF_UNICODE sequence (clipboard-free; Shift+Enter for newlines)."""
    normalized = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    events: list[_INPUT] = []
    for ch in normalized:
        if ch == "\n":
            events.extend(build_key_combo_inputs((VK_SHIFT, VK_RETURN)))
            continue
        raw = ch.encode("utf-16-le")
        for i in range(0, len(raw), 2):
            code_unit = int.from_bytes(raw[i : i + 2], "little")
            down = _INPUT()
            down.type = INPUT_KEYBOARD
            down.union.ki = _KEYBDINPUT(
                wVk=0, wScan=code_unit, dwFlags=KEYEVENTF_UNICODE, time=0, dwExtraInfo=0
            )
            up = _INPUT()
            up.type = INPUT_KEYBOARD
            up.union.ki = _KEYBDINPUT(
                wVk=0,
                wScan=code_unit,
                dwFlags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP,
                time=0,
                dwExtraInfo=0,
            )
            events.append(down)
            events.append(up)
    return events


class Win32Backend:
    """Real Windows Win32 API backend implemented via stdlib ``ctypes``."""

    def __init__(self) -> None:
        if sys.platform != "win32":
            raise RuntimeError("Win32Backend requires Windows (sys.platform == 'win32')")

        from ctypes import wintypes

        self._user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._wintypes = wintypes

        # Configure explicit 64-bit safe argtypes / restype signatures
        self._WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        self._user32.EnumWindows.argtypes = [self._WNDENUMPROC, wintypes.LPARAM]
        self._user32.EnumWindows.restype = wintypes.BOOL

        self._user32.IsWindowVisible.argtypes = [wintypes.HWND]
        self._user32.IsWindowVisible.restype = wintypes.BOOL

        self._user32.IsIconic.argtypes = [wintypes.HWND]
        self._user32.IsIconic.restype = wintypes.BOOL

        self._user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
        self._user32.GetWindowTextLengthW.restype = ctypes.c_int

        self._user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        self._user32.GetWindowTextW.restype = ctypes.c_int

        self._user32.GetWindowThreadProcessId.argtypes = [
            wintypes.HWND,
            ctypes.POINTER(wintypes.DWORD),
        ]
        self._user32.GetWindowThreadProcessId.restype = wintypes.DWORD

        self._user32.GetForegroundWindow.argtypes = []
        self._user32.GetForegroundWindow.restype = wintypes.HWND

        self._user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        self._user32.ShowWindow.restype = wintypes.BOOL

        self._user32.BringWindowToTop.argtypes = [wintypes.HWND]
        self._user32.BringWindowToTop.restype = wintypes.BOOL

        self._user32.SetForegroundWindow.argtypes = [wintypes.HWND]
        self._user32.SetForegroundWindow.restype = wintypes.BOOL

        self._user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
        self._user32.AttachThreadInput.restype = wintypes.BOOL

        self._user32.OpenClipboard.argtypes = [wintypes.HWND]
        self._user32.OpenClipboard.restype = wintypes.BOOL

        self._user32.CloseClipboard.argtypes = []
        self._user32.CloseClipboard.restype = wintypes.BOOL

        self._user32.EmptyClipboard.argtypes = []
        self._user32.EmptyClipboard.restype = wintypes.BOOL

        self._user32.IsClipboardFormatAvailable.argtypes = [wintypes.UINT]
        self._user32.IsClipboardFormatAvailable.restype = wintypes.BOOL

        self._user32.GetClipboardData.argtypes = [wintypes.UINT]
        self._user32.GetClipboardData.restype = wintypes.HANDLE

        self._user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
        self._user32.SetClipboardData.restype = wintypes.HANDLE

        self._user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(_INPUT), ctypes.c_int]
        self._user32.SendInput.restype = wintypes.UINT

        self._kernel32.GetCurrentThreadId.argtypes = []
        self._kernel32.GetCurrentThreadId.restype = wintypes.DWORD

        self._kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        self._kernel32.OpenProcess.restype = wintypes.HANDLE

        self._kernel32.QueryFullProcessImageNameW.argtypes = [
            wintypes.HANDLE,
            wintypes.DWORD,
            wintypes.LPWSTR,
            ctypes.POINTER(wintypes.DWORD),
        ]
        self._kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL

        self._kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        self._kernel32.CloseHandle.restype = wintypes.BOOL

        self._kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
        self._kernel32.GlobalAlloc.restype = ctypes.c_void_p

        self._kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
        self._kernel32.GlobalLock.restype = ctypes.c_void_p

        self._kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
        self._kernel32.GlobalUnlock.restype = wintypes.BOOL

        self._kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
        self._kernel32.GlobalFree.restype = ctypes.c_void_p

    def _get_process_name(self, pid: int) -> str:
        if not pid:
            return ""
        handle = self._kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return ""
        try:
            buf_size = self._wintypes.DWORD(1024)
            buf = ctypes.create_unicode_buffer(buf_size.value)
            ok = self._kernel32.QueryFullProcessImageNameW(
                handle, 0, buf, ctypes.byref(buf_size)
            )
            if not ok:
                return ""
            return Path(buf.value).name
        finally:
            self._kernel32.CloseHandle(handle)

    def enum_windows(self) -> list[WindowInfo]:
        results: list[WindowInfo] = []
        order = 0

        def _callback(hwnd: int, _lparam: int) -> bool:
            nonlocal order
            if not self._user32.IsWindowVisible(hwnd):
                return True
            length = self._user32.GetWindowTextLengthW(hwnd)
            title = ""
            if length > 0:
                buf = ctypes.create_unicode_buffer(length + 1)
                self._user32.GetWindowTextW(hwnd, buf, length + 1)
                title = buf.value
            pid = self._wintypes.DWORD(0)
            self._user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            proc_name = self._get_process_name(int(pid.value))
            is_min = bool(self._user32.IsIconic(hwnd))
            if proc_name or title:
                results.append(
                    WindowInfo(
                        hwnd=int(hwnd),
                        pid=int(pid.value),
                        process_name=proc_name,
                        title=title,
                        is_minimized=is_min,
                        z_order=order,
                    )
                )
                order += 1
            return True

        self._user32.EnumWindows(self._WNDENUMPROC(_callback), 0)
        return results

    def get_foreground_window(self) -> int:
        return int(self._user32.GetForegroundWindow() or 0)

    def get_window_pid(self, hwnd: int) -> int:
        if not hwnd:
            return 0
        pid = self._wintypes.DWORD(0)
        self._user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return int(pid.value)

    def focus_window(self, hwnd: int) -> bool:
        fg_hwnd = self._user32.GetForegroundWindow()
        cur_tid = int(self._kernel32.GetCurrentThreadId())
        fg_tid = (
            int(self._user32.GetWindowThreadProcessId(fg_hwnd, None)) if fg_hwnd else 0
        )
        target_tid = int(self._user32.GetWindowThreadProcessId(hwnd, None))

        attached_fg = False
        attached_target = False
        if fg_tid and fg_tid != cur_tid:
            attached_fg = bool(self._user32.AttachThreadInput(cur_tid, fg_tid, True))
        if target_tid and target_tid != cur_tid and target_tid != fg_tid:
            attached_target = bool(self._user32.AttachThreadInput(cur_tid, target_tid, True))

        try:
            if self._user32.IsIconic(hwnd):
                self._user32.ShowWindow(hwnd, SW_RESTORE)
            else:
                self._user32.ShowWindow(hwnd, SW_SHOW)
            self._user32.BringWindowToTop(hwnd)
            ok = bool(self._user32.SetForegroundWindow(hwnd))
            return ok or int(self._user32.GetForegroundWindow() or 0) == int(hwnd)
        finally:
            if attached_target:
                self._user32.AttachThreadInput(cur_tid, target_tid, False)
            if attached_fg:
                self._user32.AttachThreadInput(cur_tid, fg_tid, False)

    def _open_clipboard_retry(self, attempts: int = 10, delay: float = 0.015) -> bool:
        for _ in range(attempts):
            if self._user32.OpenClipboard(None):
                return True
            time.sleep(delay)
        return False

    def get_clipboard_text(self) -> str | None:
        if not self._open_clipboard_retry():
            return None
        try:
            if not self._user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
                return None
            handle = self._user32.GetClipboardData(CF_UNICODETEXT)
            if not handle:
                return None
            ptr = self._kernel32.GlobalLock(handle)
            if not ptr:
                return None
            try:
                return ctypes.wstring_at(ptr)
            finally:
                self._kernel32.GlobalUnlock(handle)
        finally:
            self._user32.CloseClipboard()

    def set_clipboard_text(self, text: str) -> bool:
        if not self._open_clipboard_retry():
            return False
        try:
            encoded = (text + "\0").encode("utf-16-le")
            hmem = self._kernel32.GlobalAlloc(GMEM_MOVEABLE, len(encoded))
            if not hmem:
                return False
            ptr = self._kernel32.GlobalLock(hmem)
            if not ptr:
                self._kernel32.GlobalFree(hmem)
                return False
            try:
                ctypes.memmove(ptr, encoded, len(encoded))
            finally:
                self._kernel32.GlobalUnlock(hmem)
            self._user32.EmptyClipboard()
            if not self._user32.SetClipboardData(CF_UNICODETEXT, hmem):
                self._kernel32.GlobalFree(hmem)
                return False
            return True
        finally:
            self._user32.CloseClipboard()

    def send_key_combo(self, vk_codes: Sequence[int]) -> bool:
        events = build_key_combo_inputs(vk_codes)
        if not events:
            return False
        arr = (_INPUT * len(events))(*events)
        sent = self._user32.SendInput(len(events), arr, ctypes.sizeof(_INPUT))
        return int(sent) == len(events)

    def send_unicode_text(self, text: str) -> bool:
        events = build_unicode_text_inputs(text)
        if not events:
            return False
        # Send in batches of 64 inputs so Electron/Chromium processes smoothly without dropping events
        batch_size = 64
        for offset in range(0, len(events), batch_size):
            chunk = events[offset : offset + batch_size]
            arr = (_INPUT * len(chunk))(*chunk)
            sent = self._user32.SendInput(len(chunk), arr, ctypes.sizeof(_INPUT))
            if int(sent) != len(chunk):
                return False
            if offset + batch_size < len(events):
                time.sleep(0.01)
        return True


class WindowsChatInjector:
    """Windows desktop chat-box injector matching ``MacChatInjector``'s interface."""

    supports_model_switch: bool = False

    def __init__(
        self,
        backend: Win32BackendProtocol | None = None,
        terminal_paste_mode: str | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        restore_clipboard: bool = True,
    ) -> None:
        self._backend = backend
        self._terminal_paste_mode = (
            (
                terminal_paste_mode
                or os.environ.get("VOPORT_WIN_TERMINAL_PASTE")
                or os.environ.get("PASSPORT_WIN_TERMINAL_PASTE")
                or "ctrl+shift+v"
            )
            .strip()
            .lower()
        )
        self._sleep = sleep_fn
        self._restore_clipboard = restore_clipboard

    def _get_backend(self) -> Win32BackendProtocol:
        if self._backend is not None:
            return self._backend
        if sys.platform != "win32":
            raise ChatInjectionError(
                "当前系统不是 Windows，无法调用 Win32 窗口注入器。",
                code="platform_unsupported",
            )
        self._backend = Win32Backend()
        return self._backend

    def check_permission(self, prompt: bool = False) -> tuple[bool, str | None]:
        """Windows does not require macOS-style Accessibility consent."""
        del prompt
        if self._backend is not None or sys.platform == "win32":
            return (True, None)
        return (False, "Windows 窗口注入器仅支持在 Windows 系统上运行")

    def _paste_shortcut_for(self, window: WindowInfo) -> tuple[tuple[int, ...], str]:
        if is_terminal_process(window.process_name):
            if self._terminal_paste_mode in ("ctrl+v", "ctrl_v"):
                return ((VK_CONTROL, VK_V), "ctrl+v")
            if self._terminal_paste_mode in ("shift+insert", "shift_insert"):
                return ((VK_SHIFT, VK_INSERT), "shift+insert")
            return ((VK_CONTROL, VK_SHIFT, VK_V), "ctrl+shift+v")
        return ((VK_CONTROL, VK_V), "ctrl+v")

    def _copy_fallback(self, backend: Win32BackendProtocol, text: str) -> bool:
        try:
            return bool(backend.set_clipboard_text(text))
        except Exception:
            return False

    def inject(
        self,
        agent: int,
        text: str,
        auto_send: bool = False,
        prompt_permission: bool = False,
    ) -> InjectionResult:
        if agent not in AGENT_TARGETS:
            raise ChatInjectionError(f"未知 Agent: {agent}", code="unknown_agent")
        agent_name, bundle_id = AGENT_TARGETS[agent]
        return self.inject_target(
            bundle_id=bundle_id,
            agent_name=agent_name,
            text=text,
            auto_send=auto_send,
            agent_id=agent,
            prompt_permission=prompt_permission,
        )

    def inject_target(
        self,
        bundle_id: str,
        agent_name: str,
        text: str,
        auto_send: bool = False,
        agent_id: int = -1,
        prompt_permission: bool = False,
        session_title: str = "",
        session_id: str = "",
        window_title: str = "",
        require_window_match: bool = False,
        skills: Sequence[str] | None = None,
        interrupt_first: bool = False,
        new_session: bool = False,
        strict_project_new_session: bool = False,
        require_idle: bool = False,
        project_name: str = "",
        deeplink_url: str = "",
        project_hint: str = "",
        submit_shortcut: str = "",
    ) -> InjectionResult:
        del prompt_permission, require_window_match, require_idle
        target_session_id = (session_id or "").strip()
        target_session_title = (session_title or "").strip()
        proj_hint = (project_name or project_hint or window_title or "").strip()
        clean_deeplink = (deeplink_url or "").strip()
        clean = (text or "").strip()
        skill_tokens = [str(s).strip() for s in (skills or []) if str(s or "").strip()]
        if skill_tokens:
            prefix = " ".join(tok for tok in skill_tokens if tok not in clean)
            if prefix:
                clean = f"{prefix} {clean}".strip() if clean else prefix
        if not clean:
            raise ChatInjectionError("没有识别到有效文字", code="empty_text")

        backend = self._get_backend()
        target = resolve_agent_target(bundle_id, agent_name)
        windows = backend.enum_windows()
        matched = match_target_window(windows, target)
        if matched is None:
            copied = self._copy_fallback(backend, clean)
            hint = (
                "（可打开 Windows Terminal / PowerShell 或对应应用窗口）"
                if target.terminal_fallback
                else f"（{bundle_id or target.display_name}）"
            )
            raise TargetAppNotRunningError(
                f"{agent_name} 桌面应用未运行{hint}。"
                + ("文字已复制到剪贴板，请手动按 Ctrl+V 粘贴。" if copied else ""),
                code="app_not_running",
                copied_to_clipboard=copied,
            )

        win, match_strategy = matched
        previous_clip: str | None = None
        if self._restore_clipboard:
            try:
                previous_clip = backend.get_clipboard_text()
            except Exception:
                previous_clip = None

        deeplink_switched = False
        _allowed_dl = ("codex://", "workbuddy://", "workbuddy-ai://", "codebuddy://")
        if clean_deeplink and clean_deeplink.lower().startswith(_allowed_dl) and hasattr(os, "startfile"):
            try:
                is_wb_dl = clean_deeplink.lower().startswith(("workbuddy://", "workbuddy-ai://", "codebuddy://"))
                pre_pids: set[int] = set()
                if is_wb_dl:
                    try:
                        pre_pids = {w.pid for w in backend.enum_windows() if w.pid}
                    except Exception:
                        pre_pids = set()
                os.startfile(clean_deeplink)  # type: ignore[attr-defined]
                self._sleep(1.35 if is_wb_dl else 0.50)
                deeplink_switched = True
                # If a newly spawned protocol helper window appeared briefly during single-instance handoff,
                # wait up to ~3.5s for it to settle before re-resolving the target hwnd.
                if is_wb_dl and pre_pids:
                    for _ in range(7):
                        try:
                            cur_wins = backend.enum_windows()
                        except Exception:
                            break
                        helper_pending = any(
                            w.pid not in pre_pids
                            and (w.process_name or "").lower() == (win.process_name or "").lower()
                            and w.hwnd != win.hwnd
                            for w in cur_wins
                        )
                        if not helper_pending:
                            break
                        self._sleep(0.5)
                # Re-resolve the live target hwnd after deep-link dispatch in case the app swapped/recreated its window.
                try:
                    rematched = match_target_window(backend.enum_windows(), target)
                    if rematched is not None:
                        win, match_strategy = rematched
                except Exception:
                    pass
            except Exception:
                pass

        if not backend.focus_window(win.hwnd):
            copied = self._copy_fallback(backend, clean)
            raise ChatInjectionError(
                f"无法将 {agent_name}（{win.process_name or win.title}）窗口置前。"
                + ("文字已复制到剪贴板，请手动粘贴。" if copied else ""),
                code="focus_failed",
                copied_to_clipboard=copied,
            )
        self._sleep(0.08)

        # Real foreground check: never blind-type when Windows blocked focus stealing.
        if not self._verify_foreground_belongs_to(backend, win):
            copied = self._copy_fallback(backend, clean)
            raise ChatInjectionError(
                f"未能将 {agent_name} 窗口真正切到前台，已中止发送以免误发到其他应用。",
                code="focus_failed",
                copied_to_clipboard=copied,
            )

        is_term = is_terminal_process(win.process_name)
        session_switch_strategy = "deeplink_switch" if deeplink_switched else ""
        if (
            not new_session
            and not is_term
            and not deeplink_switched
            and (target_session_title or target_session_id)
            and isinstance(backend, Win32Backend)
        ):
            pure_title = _strip_project_prefix(target_session_title)
            if _window_title_matches_session(win.title, target_session_title):
                session_switch_strategy = "window_already_matched"
            else:
                sw_status = self._try_uia_switch_session(win.hwnd, pure_title, proj_hint)
                if sw_status in ("already_open", "switched"):
                    session_switch_strategy = f"uia_{sw_status}"
                    self._sleep(0.28)
                elif _is_generic_app_window_title(win.title) or (
                    pure_title and not _window_title_matches_session(win.title, pure_title)
                ):
                    # Refuse to blind-send session A's message into whatever session B happens to be open!
                    reason = (
                        f"Windows 上 {agent_name} 暂未开放可读取的界面树，无法自动切换到指定会话「{pure_title or target_session_id}」"
                        if sw_status == "uia_unavailable"
                        else f"未能在 {agent_name} 侧边栏定位到目标会话「{pure_title or target_session_id}」"
                    )
                    raise ChatInjectionError(
                        f"{reason}，已中止发送以免误发到其他会话。请先在电脑桌面切换到该会话后再试。",
                        code="session_switch_unverified",
                        copied_to_clipboard=False,
                    )

        if new_session and not is_term:
            # Prefer clicking the project-scoped "New chat in <project>" button via UIA when project_name is given
            used_uia = False
            if proj_hint:
                used_uia = self._try_uia_project_new_session(win.hwnd, proj_hint)
            if used_uia:
                self._sleep(0.36)
            elif strict_project_new_session and proj_hint:
                raise ChatInjectionError(
                    f"未在 Windows {agent_name} 侧边栏找到项目「{proj_hint}」的新建会话按钮，已中止发送以免误发到其他项目。",
                    code="project_new_session_not_found",
                    copied_to_clipboard=False,
                )
            else:
                # Fallback: trigger Ctrl+N in desktop app to open a fresh conversation before pasting
                VK_N = 0x4E
                backend.send_key_combo((VK_CONTROL, VK_N))
                self._sleep(0.28)
        elif interrupt_first:
            VK_ESCAPE = 0x1B
            backend.send_key_combo((VK_ESCAPE,))
            self._sleep(0.24)

        composer_focused = False
        if not is_term:
            composer_focused = self._try_uia_focus_composer(win.hwnd)
            if composer_focused:
                self._sleep(0.08)

        # Re-verify foreground right before typing (in case focus jumped during UIA/sleep).
        if not self._verify_foreground_belongs_to(backend, win):
            copied = self._copy_fallback(backend, clean)
            raise ChatInjectionError(
                f"{agent_name} 窗口已失去前台焦点，已中止输入以免误发到其他应用。",
                code="focus_failed",
                copied_to_clipboard=copied,
            )

        utf16_units = len(clean.encode("utf-16-le")) // 2
        used_unicode = False
        shortcut_label = "unicode_direct"
        if not is_term and utf16_units <= 600 and hasattr(backend, "send_unicode_text"):
            try:
                used_unicode = bool(backend.send_unicode_text(clean))
            except Exception:
                used_unicode = False

        if used_unicode:
            self._sleep(0.14)
        else:
            if not backend.set_clipboard_text(clean):
                raise ChatInjectionError(
                    f"写入 Windows 剪贴板失败，无法粘贴到 {agent_name}。",
                    code="clipboard_failed",
                    copied_to_clipboard=False,
                )

            shortcut_keys, shortcut_label = self._paste_shortcut_for(win)
            paste_ok = backend.send_key_combo(shortcut_keys)
            if not paste_ok:
                raise ChatInjectionError(
                    f"向 {agent_name} 发送粘贴快捷键（{shortcut_label}）失败。文字已保留在剪贴板，请手动粘贴。",
                    code="send_input_failed",
                    copied_to_clipboard=True,
                )

            # Give busy Electron/Chromium renderers extra settle time before submitting/restoring clipboard
            self._sleep(0.28)

        if auto_send:
            sc = (submit_shortcut or "").strip().lower()
            if sc == "alt+enter":
                submit_keys: tuple[int, ...] = (VK_MENU, VK_RETURN)
            elif sc == "ctrl+enter":
                submit_keys = (VK_CONTROL, VK_RETURN)
            else:
                submit_keys = (VK_RETURN,)
            if not backend.send_key_combo(submit_keys):
                raise ChatInjectionError(
                    f"文字已粘贴到 {agent_name}，但自动发送回车失败，请手动按 Enter 发送。",
                    code="submit_failed",
                    copied_to_clipboard=not used_unicode,
                )
            self._sleep(0.08)

        if not used_unicode and self._restore_clipboard and previous_clip is not None:
            self._sleep(0.12)
            try:
                backend.set_clipboard_text(previous_clip)
            except Exception:
                pass

        strategy_parts = [match_strategy]
        if session_switch_strategy:
            strategy_parts.append(session_switch_strategy)
        if composer_focused:
            strategy_parts.append("uia_composer")
        strategy_parts.append(shortcut_label)
        return InjectionResult(
            agent=agent_id,
            agent_name=agent_name,
            bundle_id=bundle_id,
            app_name=win.process_name or agent_name,
            focus_strategy=":".join(strategy_parts),
            focused_role="terminal" if is_term else ("composer" if composer_focused else "window"),
            focused_label=win.title,
            paste_verified=bool(
                composer_focused or is_term or not isinstance(backend, Win32Backend)
            ),
            window_title=win.title,
        )

    def _verify_foreground_belongs_to(self, backend: Win32BackendProtocol, win: WindowInfo) -> bool:
        get_fg = getattr(backend, "get_foreground_window", None)
        if not callable(get_fg):
            return True
        try:
            fg_hwnd = int(get_fg() or 0)
        except Exception:
            return False
        if not fg_hwnd:
            return False
        if fg_hwnd == int(win.hwnd):
            return True
        get_pid = getattr(backend, "get_window_pid", None)
        if callable(get_pid) and win.pid:
            try:
                return int(get_pid(fg_hwnd) or 0) == int(win.pid)
            except Exception:
                return False
        return False

    def _try_uia_switch_session(self, hwnd: int, session_title: str, project_hint: str = "") -> str:
        """Attempt to switch to a target session via Windows UIA left sidebar.

        Returns one of: ``'switched'``, ``'already_open'``, ``'uia_unavailable'``, ``'not_found'``.
        """
        title = (session_title or "").strip()
        if not title or sys.platform != "win32" or not isinstance(self._backend, Win32Backend):
            return "not_found"
        import base64 as _b64
        import subprocess as _sp

        title_b64 = _b64.b64encode(title.encode("utf-8")).decode("ascii")
        proj_b64 = _b64.b64encode((project_hint or "").strip().encode("utf-8")).decode("ascii")
        ps_script = (
            "Add-Type -AssemblyName UIAutomationClient; "
            "Add-Type -TypeDefinition 'using System; using System.Runtime.InteropServices; "
            "public class VoPortSw { "
            "[DllImport(\"user32.dll\")] public static extern bool SetCursorPos(int X, int Y); "
            "[DllImport(\"user32.dll\")] public static extern void mouse_event(uint f, int dx, int dy, uint d, UIntPtr e); "
            "[DllImport(\"user32.dll\")] public static extern IntPtr SendMessageTimeoutW(IntPtr h, uint m, UIntPtr w, IntPtr l, uint fl, uint to, out UIntPtr r); "
            "}'; "
            f"$hwnd = [IntPtr]{int(hwnd)}; "
            "$r = [UIntPtr]::Zero; "
            "[VoPortSw]::SendMessageTimeoutW($hwnd, 0x003D, [UIntPtr]::Zero, [IntPtr](-4), 2, 800, [ref]$r) | Out-Null; "
            "Start-Sleep -Milliseconds 120; "
            "$root = [System.Windows.Automation.AutomationElement]::FromHandle($hwnd); "
            "if ($null -eq $root) { Write-Output 'uia_unavailable'; exit 0 }; "
            "$all = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition); "
            "if ($all.Count -le 4) { Write-Output 'uia_unavailable'; exit 0 }; "
            f"$target = [System.Text.Encoding]::UTF8.GetString([System.Convert]::FromBase64String('{title_b64}')).Trim().ToLowerInvariant(); "
            f"$proj = [System.Text.Encoding]::UTF8.GetString([System.Convert]::FromBase64String('{proj_b64}')).Trim().ToLowerInvariant(); "
            "$wr = $root.Current.BoundingRectangle; "
            "$best = $null; $bestScore = 0; "
            "foreach ($e in $all) { "
            "  try { "
            "    if (-not $e.Current.IsEnabled -or $e.Current.IsOffscreen) { continue }; "
            "    $n = ($e.Current.Name + '').Trim().ToLowerInvariant(); "
            "    if (-not $n -or $n.Length -gt 120) { continue }; "
            "    if ($n -match 'archive|归档|delete|删除|remove|移除|rename|重命名|more options|更多操作') { continue }; "
            "    $er = $e.Current.BoundingRectangle; "
            "    if ($er.Width -lt 20 -or $er.Height -lt 12) { continue }; "
            "    $relX = if ($wr.Width -gt 0) { ($er.Left - $wr.Left) / $wr.Width } else { 0.0 }; "
            "    if ($relX -gt 0.45) { continue }; "
            "    $ct = $e.Current.ControlType; "
            "    $isClick = ($ct -eq [System.Windows.Automation.ControlType]::ListItem -or $ct -eq [System.Windows.Automation.ControlType]::Button -or $ct -eq [System.Windows.Automation.ControlType]::Hyperlink -or $ct -eq [System.Windows.Automation.ControlType]::TreeItem); "
            "    $sc = 0; "
            "    if ($n -eq $target) { $sc = 200 } "
            "    elseif ($target.Length -ge 4 -and ($n.StartsWith($target) -or $target.StartsWith($n.TrimEnd('.','…')))) { $sc = 140 } "
            "    elseif ($target.Length -ge 4 -and $n.Contains($target)) { $sc = 110 } "
            "    if ($sc -gt 0) { "
            "      if ($isClick) { $sc += 25 }; "
            "      if ($sc -gt $bestScore) { $bestScore = $sc; $best = $e } "
            "    } "
            "  } catch {} "
            "}; "
            "if ($null -eq $best) { Write-Output 'not_found'; exit 0 }; "
            "$clicked = $false; "
            "try { $inv = $best.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern); $inv.Invoke(); $clicked = $true } catch {}; "
            "if (-not $clicked) { "
            "  try { $sel = $best.GetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern); $sel.Select(); $clicked = $true } catch {}; "
            "}; "
            "$br = $best.Current.BoundingRectangle; "
            "if ($br.Width -gt 4 -and $br.Height -gt 4) { "
            "  $cx = [int]($br.Left + $br.Width * 0.45); "
            "  $cy = [int]($br.Top + $br.Height * 0.50); "
            "  [VoPortSw]::SetCursorPos($cx, $cy) | Out-Null; "
            "  [VoPortSw]::mouse_event(0x0002, 0, 0, 0, [UIntPtr]::Zero); "
            "  [VoPortSw]::mouse_event(0x0004, 0, 0, 0, [UIntPtr]::Zero); "
            "  $clicked = $true; "
            "}; "
            "if ($clicked) { Write-Output 'switched' } else { Write-Output 'not_found' }"
        )
        try:
            si = _sp.STARTUPINFO()
            si.dwFlags |= _sp.STARTF_USESHOWWINDOW
            si.wShowWindow = 0
            res = _sp.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
                stdin=_sp.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=4.5,
                creationflags=getattr(_sp, "CREATE_NO_WINDOW", 0x08000000),
                startupinfo=si,
            )
            out = (res.stdout or "").strip().splitlines()
            status = out[-1].strip().lower() if out else "not_found"
            if status in ("switched", "already_open", "uia_unavailable", "not_found"):
                return status
            return "not_found"
        except Exception:
            return "uia_unavailable"

    def inspect_prompt(self, bundle_id: str) -> dict[str, object]:
        del bundle_id
        return {"ok": True, "found": False}

    def respond_prompt(
        self,
        bundle_id: str,
        action: str = "select",
        option_indices: Sequence[int] | None = None,
        option_label: str = "",
        answers: Sequence[dict[str, object]] | None = None,
    ) -> dict[str, object]:
        del bundle_id, action, option_indices, option_label, answers
        return {"ok": False, "error": "windows_prompt_fallback_to_chat"}

    def _try_uia_focus_composer(self, hwnd: int) -> bool:
        """Best-effort Windows UIA focus & click on the bottom main chat composer input."""
        if sys.platform != "win32" or not isinstance(self._backend, Win32Backend):
            return False
        import subprocess as _sp

        ps_script = (
            "Add-Type -AssemblyName UIAutomationClient; "
            "Add-Type -TypeDefinition 'using System; using System.Runtime.InteropServices; "
            "public class VoPortMouse { "
            "[DllImport(\"user32.dll\")] public static extern bool SetCursorPos(int X, int Y); "
            "[DllImport(\"user32.dll\")] public static extern void mouse_event(uint f, int dx, int dy, uint d, UIntPtr e); "
            "}'; "
            f"$root = [System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]{int(hwnd)}); "
            "if ($null -eq $root) { exit 2 }; "
            "$wr = $root.Current.BoundingRectangle; "
            "$condEdit = New-Object System.Windows.Automation.PropertyCondition("
            "[System.Windows.Automation.AutomationElement]::ControlTypeProperty, "
            "[System.Windows.Automation.ControlType]::Edit); "
            "$condDoc = New-Object System.Windows.Automation.PropertyCondition("
            "[System.Windows.Automation.AutomationElement]::ControlTypeProperty, "
            "[System.Windows.Automation.ControlType]::Document); "
            "$cond = New-Object System.Windows.Automation.OrCondition($condEdit, $condDoc); "
            "$els = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cond); "
            "$best = $null; $bestScore = -1.0; "
            "foreach ($e in $els) { "
            "  try { "
            "    if (-not $e.Current.IsEnabled -or $e.Current.IsOffscreen) { continue } "
            "    $r = $e.Current.BoundingRectangle; "
            "    if ($r.Width -lt 120 -or $r.Height -lt 16) { continue } "
            "    $relY = if ($wr.Height -gt 0) { (($r.Top + $r.Height/2) - $wr.Top) / $wr.Height } else { 0.5 }; "
            "    $relW = if ($wr.Width -gt 0) { $r.Width / $wr.Width } else { 0.5 }; "
            "    if ($relY -lt 0.40) { continue } "
            "    $score = $relY * 100.0 + $relW * 60.0; "
            "    if ($e.Current.ControlType -eq [System.Windows.Automation.ControlType]::Edit) { $score += 25.0 } "
            "    if ($score -gt $bestScore) { $bestScore = $score; $best = $e } "
            "  } catch {} "
            "}; "
            "if ($null -ne $best) { "
            "  try { $best.SetFocus() } catch {}; "
            "  $br = $best.Current.BoundingRectangle; "
            "  $cx = [int]($br.Left + [Math]::Min([Math]::Max($br.Width * 0.55, 24), $br.Width - 16)); "
            "  $cy = [int]($br.Top + [Math]::Min([Math]::Max($br.Height * 0.45, 10), $br.Height - 8)); "
            "  [VoPortMouse]::SetCursorPos($cx, $cy) | Out-Null; "
            "  [VoPortMouse]::mouse_event(0x0002, 0, 0, 0, [UIntPtr]::Zero); "
            "  [VoPortMouse]::mouse_event(0x0004, 0, 0, 0, [UIntPtr]::Zero); "
            "  exit 0 "
            "}; "
            "if ($wr.Width -gt 240 -and $wr.Height -gt 220) { "
            "  $fx = [int]($wr.Left + $wr.Width * 0.58); "
            "  $fy = [int]($wr.Bottom - 118); "
            "  [VoPortMouse]::SetCursorPos($fx, $fy) | Out-Null; "
            "  [VoPortMouse]::mouse_event(0x0002, 0, 0, 0, [UIntPtr]::Zero); "
            "  [VoPortMouse]::mouse_event(0x0004, 0, 0, 0, [UIntPtr]::Zero); "
            "  exit 0 "
            "}; "
            "exit 1"
        )
        try:
            si = _sp.STARTUPINFO()
            si.dwFlags |= _sp.STARTF_USESHOWWINDOW
            si.wShowWindow = 0
            res = _sp.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
                stdin=_sp.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=3.5,
                creationflags=getattr(_sp, "CREATE_NO_WINDOW", 0x08000000),
                startupinfo=si,
            )
            return res.returncode == 0
        except Exception:
            return False

    def _try_uia_project_new_session(self, hwnd: int, project_hint: str) -> bool:
        """Best-effort Windows UIA click on project-scoped 'New chat in <project>' button."""
        hint = (project_hint or "").strip()
        if not hint or sys.platform != "win32":
            return False
        import base64 as _b64
        import subprocess as _sp

        hint_b64 = _b64.b64encode(hint.encode("utf-8")).decode("ascii")
        ps_script = (
            "Add-Type -AssemblyName UIAutomationClient; "
            "$root = [System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]"
            + str(int(hwnd))
            + "); "
            "if ($null -eq $root) { exit 2 }; "
            f"$hint = [System.Text.Encoding]::UTF8.GetString([System.Convert]::FromBase64String('{hint_b64}')).ToLowerInvariant(); "
            "$cond = New-Object System.Windows.Automation.PropertyCondition("
            "[System.Windows.Automation.AutomationElement]::ControlTypeProperty, "
            "[System.Windows.Automation.ControlType]::Button); "
            "$btns = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cond); "
            "foreach ($b in $btns) { "
            "  $n = ($b.Current.Name + '').Trim().ToLowerInvariant(); "
            "  if ($n.Contains($hint) -and -not ($n.Contains('archive') -or $n.Contains('归档') -or $n.Contains('delete') -or $n.Contains('删除') -or $n.Contains('remove') -or $n.Contains('移除')) -and ($n.Contains('开始新聊天') -or $n.Contains('新聊天') -or $n.Contains('新建会话') -or $n.Contains('new chat') -or $n.Contains('new thread') -or $n.Contains('new conversation'))) { "
            "    try { $inv = $b.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern); $inv.Invoke(); exit 0 } catch { exit 3 } "
            "  } "
            "}; exit 1"
        )
        try:
            si = _sp.STARTUPINFO()
            si.dwFlags |= _sp.STARTF_USESHOWWINDOW
            si.wShowWindow = 0
            res = _sp.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
                stdin=_sp.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=4.5,
                creationflags=getattr(_sp, "CREATE_NO_WINDOW", 0x08000000),
                startupinfo=si,
            )
            return res.returncode == 0
        except Exception:
            return False

    def inspect_composer(self, bundle_id: str) -> dict[str, object]:
        win_title = ""
        try:
            backend = self._get_backend()
            target = resolve_agent_target(bundle_id, bundle_id)
            matched = match_target_window(backend.enum_windows(), target)
            if matched is not None:
                win_title = matched[0].title or ""
        except Exception:
            pass
        return {
            "ok": True,
            "windowTitle": win_title,
            "currentModel": "",
            "hasModelPicker": False,
            "isBusy": False,
            "canSteerNow": False,
            "queuedMessages": [],
            "ghostPrompt": "",
        }

    def list_models(self, bundle_id: str) -> dict[str, object]:
        del bundle_id
        return {"ok": False, "currentModel": "", "models": [], "message": "Windows 端暂不支持读取桌面模型列表"}

    def switch_model(self, bundle_id: str, model_name: str) -> dict[str, object]:
        del bundle_id, model_name
        return {"ok": False, "message": "Windows 端暂不支持远程切换模型"}

    def stop_generation(self, bundle_id: str, session_id: str = "", session_title: str = "") -> dict[str, object]:
        del session_id, session_title
        try:
            backend = self._get_backend()
            target = resolve_agent_target(bundle_id, bundle_id)
            windows = backend.enum_windows()
            matched = match_target_window(windows, target)
            if matched is None:
                return {"ok": False, "message": "未找到正在运行的目标桌面窗口"}
            win, _ = matched
            if not backend.focus_window(win.hwnd) or not self._verify_foreground_belongs_to(backend, win):
                return {"ok": False, "message": "无法置前目标桌面窗口"}
            self._sleep(0.06)
            VK_ESCAPE = 0x1B
            backend.send_key_combo((VK_ESCAPE,))
            return {"ok": True, "message": "已在 Windows 桌面端发送中断指令（Esc）", "strategy": "win_escape"}
        except Exception as exc:
            return {"ok": False, "message": f"Windows 中断失败：{exc}"}

    def steer_queued(self, bundle_id: str) -> dict[str, object]:
        del bundle_id
        return {"ok": False, "message": "Windows 端暂不支持远程插队发送"}

    def submit(self, agent: int, prompt_permission: bool = False) -> InjectionResult:
        if agent not in AGENT_TARGETS:
            raise ChatInjectionError(f"未知 Agent: {agent}", code="unknown_agent")
        agent_name, bundle_id = AGENT_TARGETS[agent]
        return self.submit_target(
            bundle_id=bundle_id,
            agent_name=agent_name,
            agent_id=agent,
            prompt_permission=prompt_permission,
        )

    def submit_target(
        self,
        bundle_id: str,
        agent_name: str,
        agent_id: int = -1,
        prompt_permission: bool = False,
    ) -> InjectionResult:
        del prompt_permission
        backend = self._get_backend()
        target = resolve_agent_target(bundle_id, agent_name)
        windows = backend.enum_windows()
        matched = match_target_window(windows, target)
        if matched is None:
            hint = (
                "（请确认终端窗口已打开）"
                if target.terminal_fallback
                else f"（{bundle_id or target.display_name}）"
            )
            raise TargetAppNotRunningError(
                f"{agent_name} 桌面应用未运行{hint}，无法触发发送。",
                code="app_not_running",
            )

        win, match_strategy = matched
        if not backend.focus_window(win.hwnd) or not self._verify_foreground_belongs_to(backend, win):
            raise ChatInjectionError(
                f"无法将 {agent_name}（{win.process_name or win.title}）窗口置前，无法触发发送。",
                code="focus_failed",
            )
        self._sleep(0.08)

        if not backend.send_key_combo((VK_RETURN,)):
            raise ChatInjectionError(
                f"向 {agent_name} 发送 Enter 键失败。",
                code="submit_failed",
            )

        return InjectionResult(
            agent=agent_id,
            agent_name=agent_name,
            bundle_id=bundle_id,
            app_name=win.process_name or agent_name,
            focus_strategy=f"{match_strategy}:enter",
            focused_role="terminal" if is_terminal_process(win.process_name) else "window",
            focused_label=win.title,
            paste_verified=True,
        )


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Test or inspect Windows chat-box injector")
    parser.add_argument("--check", action="store_true", help="Check Windows injection readiness")
    parser.add_argument("--list-windows", action="store_true", help="List visible Windows windows")
    parser.add_argument("--send", choices=["codex", "antigravity"], help="Inject test text")
    parser.add_argument("--submit", choices=["codex", "antigravity"], help="Press Enter in target")
    parser.add_argument("--text", default="VoPort 语音输入测试", help="Text for --send")
    parser.add_argument("--auto-send", action="store_true", help="Press Enter after pasting")
    args = parser.parse_args()

    injector = WindowsChatInjector()
    if args.check:
        ok, err = injector.check_permission()
        print(json.dumps({"ok": ok, "error": err}, ensure_ascii=False))
    elif args.list_windows:
        wins = injector._get_backend().enum_windows()
        print(
            json.dumps(
                [w.__dict__ for w in wins],
                ensure_ascii=False,
                indent=2,
            )
        )
    elif args.submit:
        ag = AGENT_CODEX if args.submit == "codex" else AGENT_ANTIGRAVITY
        res = injector.submit(ag)
        print(json.dumps(res.__dict__, ensure_ascii=False, indent=2))
    elif args.send:
        ag = AGENT_CODEX if args.send == "codex" else AGENT_ANTIGRAVITY
        res = injector.inject(ag, args.text, auto_send=args.auto_send)
        print(json.dumps(res.__dict__, ensure_ascii=False, indent=2))
    else:
        parser.print_help()
