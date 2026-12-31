"""Unified cross-platform binary & desktop app discovery (AGENTS.md §2.2).

Never rely solely on ``shutil.which()``. Resolves CLI binaries and desktop apps
across:
  1. Explicit environment variables (e.g. CODEX_BIN, AGY_BIN)
  2. Current PATH (shutil.which)
  3. Windows Registry (HKCU/HKLM Uninstall & App Paths) + MSIX Packages
  4. Platform standard application directories & embedded CLIs
  5. Common user toolchain directories (Homebrew, cargo, npm, bun, nvm)
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

# Mapping of agent_id -> registry DisplayName / App Paths executable keywords on Windows
_WIN_REGISTRY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "codex": ("openai codex", "codex", "chatgpt"),
    "antigravity": ("antigravity",),
    "claude-desktop": ("claude",),
    "workbuddy": ("workbuddy",),
    "workbuddy-ai": ("workbuddy ai",),
    "codebuddy": ("codebuddy",),
    "dsh": ("deepseek harness", "deepseek"),
    "grokbuild": ("grok bot", "grok"),
    "muse": ("muse",),
    "opencode": ("opencode", "open code"),
}

_WIN_APP_EXE_NAMES: dict[str, tuple[str, ...]] = {
    "codex": ("codex.exe", "chatgpt.exe"),
    "antigravity": ("antigravity.exe",),
    "claude-desktop": ("claude.exe",),
    "workbuddy": ("workbuddy.exe",),
    "workbuddy-ai": ("workbuddy ai.exe", "workbuddy-ai.exe"),
    "codebuddy": ("codebuddy.exe",),
    "dsh": ("deepseek harness.exe", "deepseek-harness.exe", "deepseek.exe", "dsh.exe"),
    "grokbuild": ("grok bot.exe", "grok.exe"),
    "muse": ("muse.exe",),
    "opencode": ("opencode.exe",),
}


def _strip_reg_path(raw: str) -> str:
    """Clean a Windows registry path value (quotes, trailing ',0' icon index, args)."""
    s = (raw or "").strip()
    if not s:
        return ""
    if s.startswith('"'):
        end = s.find('"', 1)
        if end > 1:
            s = s[1:end]
    else:
        # Remove trailing icon index like C:\foo\bar.exe,0
        if "," in s:
            s = s.split(",", 1)[0].strip()
    return s.strip().strip('"')


def _iter_windows_registry_install_dirs(keywords: tuple[str, ...], exe_names: tuple[str, ...] = ()) -> list[Path]:
    """Scan HKCU/HKLM Uninstall & App Paths for matching installed apps (supports D:/, E:/, custom paths)."""
    if sys.platform != "win32":
        return []
    try:
        import winreg
    except ImportError:
        return []

    found_dirs: list[Path] = []
    seen: set[str] = set()
    kw_lower = tuple(k.lower() for k in keywords if k)
    exe_lower = tuple(e.lower() for e in exe_names if e)

    def _add_dir(p: Path) -> None:
        try:
            key = str(p).lower()
            if key not in seen and p.exists():
                seen.add(key)
                found_dirs.append(p)
        except OSError:
            pass

    uninstall_paths = (
        (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
    )
    for hive, subkey_path in uninstall_paths:
        try:
            with winreg.OpenKey(hive, subkey_path) as root_key:
                idx = 0
                while True:
                    try:
                        sub_name = winreg.EnumKey(root_key, idx)
                        idx += 1
                    except OSError:
                        break
                    try:
                        with winreg.OpenKey(root_key, sub_name) as app_key:
                            disp = ""
                            try:
                                disp = str(winreg.QueryValueEx(app_key, "DisplayName")[0] or "")
                            except OSError:
                                pass
                            disp_l = disp.lower()
                            sub_l = sub_name.lower()
                            if not any(k in disp_l or k in sub_l for k in kw_lower):
                                continue
                            for val_name in ("InstallLocation", "DisplayIcon", "UninstallString"):
                                try:
                                    raw_val = str(winreg.QueryValueEx(app_key, val_name)[0] or "")
                                except OSError:
                                    continue
                                cleaned = _strip_reg_path(raw_val)
                                if not cleaned:
                                    continue
                                p = Path(cleaned)
                                if p.is_dir():
                                    _add_dir(p)
                                elif p.is_file():
                                    _add_dir(p.parent)
                    except OSError:
                        continue
        except OSError:
            continue

    app_paths_hives = (
        (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\App Paths"),
        (winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\App Paths"),
    )
    for exe in exe_lower:
        for hive, base_path in app_paths_hives:
            try:
                with winreg.OpenKey(hive, f"{base_path}\\{exe}") as key:
                    raw_val = str(winreg.QueryValueEx(key, "")[0] or "")
                    cleaned = _strip_reg_path(raw_val)
                    if cleaned:
                        p = Path(cleaned)
                        if p.is_file():
                            _add_dir(p.parent)
                        elif p.is_dir():
                            _add_dir(p)
            except OSError:
                continue

    return found_dirs


def _is_windows_process_running(exe_names: tuple[str, ...]) -> bool:
    """Fast check via Win32 CreateToolhelp32Snapshot (no subprocess spawn)."""
    if sys.platform != "win32" or not exe_names:
        return False
    try:
        import ctypes
        from ctypes import wintypes

        TH32CS_SNAPPROCESS = 0x00000002

        class PROCESSENTRY32W(ctypes.Structure):
            _fields_ = [
                ("dwSize", wintypes.DWORD),
                ("cntUsage", wintypes.DWORD),
                ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.c_size_t),
                ("th32ModuleID", wintypes.DWORD),
                ("cntThreads", wintypes.DWORD),
                ("th32ParentProcessID", wintypes.DWORD),
                ("pcPriClassBase", wintypes.LONG),
                ("dwFlags", wintypes.DWORD),
                ("szExeFile", wintypes.WCHAR * 260),
            ]

        kernel32 = ctypes.windll.kernel32
        snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if snap == wintypes.HANDLE(-1).value:
            return False
        try:
            entry = PROCESSENTRY32W()
            entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
            targets = {e.lower() for e in exe_names}
            if kernel32.Process32FirstW(snap, ctypes.byref(entry)):
                while True:
                    if str(entry.szExeFile).lower() in targets:
                        return True
                    if not kernel32.Process32NextW(snap, ctypes.byref(entry)):
                        break
        finally:
            kernel32.CloseHandle(snap)
    except Exception:
        return False
    return False


def is_windows_app_installed(agent_id: str) -> bool:
    """Check whether a desktop agent app is installed on Windows (standard dirs, MSIX, Registry, running process)."""
    if sys.platform != "win32":
        return False
    home = Path.home()
    local_app = Path(os.environ.get("LOCALAPPDATA") or (home / "AppData" / "Local"))
    prog_files = Path(os.environ.get("ProgramFiles") or r"C:\Program Files")
    prog_files_x86 = Path(os.environ.get("ProgramFiles(x86)") or r"C:\Program Files (x86)")
    pkgs_dir = local_app / "Packages"

    if agent_id == "codex":
        if (local_app / "OpenAI" / "Codex").is_dir() or (local_app / "Programs" / "Codex").is_dir():
            return True
        if pkgs_dir.is_dir():
            try:
                if any(pkgs_dir.glob("OpenAI.Codex_*")) or any(pkgs_dir.glob("OpenAI.ChatGPT-Desktop_*")):
                    return True
            except OSError:
                pass
    elif agent_id == "antigravity":
        if (
            (local_app / "Programs" / "Antigravity" / "Antigravity.exe").is_file()
            or (prog_files / "Antigravity" / "Antigravity.exe").is_file()
            or (prog_files_x86 / "Antigravity" / "Antigravity.exe").is_file()
            or (local_app / "Programs" / "Antigravity").is_dir()
        ):
            return True
    elif agent_id == "claude-desktop":
        if (local_app / "AnthropicClaude").is_dir() or (local_app / "Programs" / "Claude").is_dir():
            return True
    elif agent_id == "workbuddy":
        if (
            (local_app / "Programs" / "WorkBuddy").is_dir()
            or (prog_files / "WorkBuddy").is_dir()
            or (prog_files_x86 / "WorkBuddy").is_dir()
        ):
            return True
    elif agent_id == "workbuddy-ai":
        if (
            (local_app / "Programs" / "WorkBuddy AI").is_dir()
            or (prog_files / "WorkBuddy AI").is_dir()
            or (prog_files_x86 / "WorkBuddy AI").is_dir()
        ):
            return True
    elif agent_id == "grokbuild":
        if (
            (local_app / "Programs" / "Grok Bot").is_dir()
            or (local_app / "Programs" / "Grok").is_dir()
            or (prog_files / "Grok Bot").is_dir()
        ):
            return True
    elif agent_id == "muse":
        if (
            (local_app / "Programs" / "Muse").is_dir()
            or (prog_files / "Muse").is_dir()
        ):
            return True
    elif agent_id == "codebuddy":
        if (
            (local_app / "Programs" / "CodeBuddy").is_dir()
            or (prog_files / "CodeBuddy").is_dir()
            or (prog_files_x86 / "CodeBuddy").is_dir()
        ):
            return True
    elif agent_id == "dsh":
        if (
            (local_app / "Programs" / "DeepSeek Harness").is_dir()
            or (local_app / "DeepSeek Harness").is_dir()
            or (prog_files / "DeepSeek Harness").is_dir()
            or (prog_files_x86 / "DeepSeek Harness").is_dir()
        ):
            return True

    # Fallback: Windows Registry (handles D:\, E:\, or arbitrary custom install paths)
    keywords = _WIN_REGISTRY_KEYWORDS.get(agent_id, ())
    exe_names = _WIN_APP_EXE_NAMES.get(agent_id, ())
    if keywords and _iter_windows_registry_install_dirs(keywords, exe_names):
        return True
    if exe_names and _is_windows_process_running(exe_names):
        return True
    return False


def build_enriched_path_env(base_env: dict[str, str] | None = None) -> dict[str, str]:
    """Return a copy of env with common user/toolchain bin dirs appended to PATH.

    Prevents npm/nvm/Homebrew CLI shims (e.g. `#!/usr/bin/env node` codex/agy)
    from silently failing with `env: node: No such file or directory` when
    VoPort is launched from macOS Finder/LaunchServices or Windows shortcuts.
    """
    env = dict(base_env if base_env is not None else os.environ)
    path_key = "PATH"
    for k in env:
        if k.lower() == "path":
            path_key = k
            break
    raw_path = env.get(path_key, "")
    parts = [p for p in raw_path.split(os.pathsep) if p]
    seen = {p.lower() if sys.platform == "win32" else p for p in parts}

    home = Path.home()
    extra_dirs: list[Path] = [
        home / ".local" / "bin",
        home / ".cargo" / "bin",
        home / ".npm-global" / "bin",
        home / ".bun" / "bin",
        home / ".volta" / "bin",
        home / ".asdf" / "shims",
        home / ".local" / "share" / "mise" / "shims",
    ]
    if sys.platform == "win32":
        appdata = Path(os.environ.get("APPDATA") or (home / "AppData" / "Roaming"))
        local_app = Path(os.environ.get("LOCALAPPDATA") or (home / "AppData" / "Local"))
        prog_files = Path(os.environ.get("ProgramFiles") or r"C:\Program Files")
        extra_dirs.extend([
            appdata / "npm",
            prog_files / "nodejs",
            home / "scoop" / "shims",
            local_app / "pnpm",
            local_app / "Programs" / "nodejs",
        ])
    else:
        extra_dirs.extend([
            Path("/opt/homebrew/bin"),
            Path("/opt/homebrew/sbin"),
            Path("/usr/local/bin"),
            Path("/usr/local/sbin"),
        ])

    nvm_versions = home / ".nvm" / "versions" / "node"
    if nvm_versions.is_dir():
        try:
            for ver_dir in sorted(nvm_versions.iterdir(), reverse=True)[:5]:
                extra_dirs.append(ver_dir / "bin")
        except OSError:
            pass

    for d in extra_dirs:
        try:
            if d.is_dir():
                ds = str(d)
                key = ds.lower() if sys.platform == "win32" else ds
                if key not in seen:
                    seen.add(key)
                    parts.append(ds)
        except OSError:
            continue

    env[path_key] = os.pathsep.join(parts)
    return env


def resolve_binary(name: str, env_var: str | None = None) -> str | None:
    """Resolve a CLI binary across env var, PATH, Registry/MSIX, platform apps, and toolchain dirs."""
    if env_var:
        override = (os.environ.get(env_var) or "").strip()
        if override and Path(override).is_file():
            return override
    found = shutil.which(name)
    if found:
        return found

    home = Path.home()
    candidates: list[Path] = [
        home / ".local" / "bin" / name,
        Path("/opt/homebrew/bin") / name,
        Path("/usr/local/bin") / name,
        home / ".cargo" / "bin" / name,
        home / ".npm-global" / "bin" / name,
        home / ".bun" / "bin" / name,
    ]

    if sys.platform == "win32":
        appdata = Path(os.environ.get("APPDATA") or (home / "AppData" / "Roaming"))
        local_app = Path(os.environ.get("LOCALAPPDATA") or (home / "AppData" / "Local"))
        prog_files = Path(os.environ.get("ProgramFiles") or r"C:\Program Files")
        for ext in (".exe", ".cmd", ".bat"):
            candidates.extend([
                home / ".local" / "bin" / f"{name}{ext}",
                home / "scoop" / "shims" / f"{name}{ext}",
                home / ".volta" / "bin" / f"{name}{ext}",
                local_app / "pnpm" / f"{name}{ext}",
                appdata / "npm" / f"{name}{ext}",
                local_app / "Programs" / name / f"{name}{ext}",
            ])
        if name == "codex":
            for ext in (".exe", ".cmd"):
                candidates.extend([
                    home / ".codex" / "bin" / f"codex{ext}",
                    local_app / "Microsoft" / "WindowsApps" / f"codex{ext}",
                    local_app / "Programs" / "Codex" / f"codex{ext}",
                    local_app / "Programs" / "Codex" / "resources" / "codex-cli" / "bin" / f"codex{ext}",
                    prog_files / "OpenAI" / "Codex" / f"codex{ext}",
                    prog_files / "Codex" / f"codex{ext}",
                ])
            codex_bin_root = local_app / "OpenAI" / "Codex" / "bin"
            if codex_bin_root.is_dir():
                try:
                    sub_exes = sorted(
                        codex_bin_root.glob("*/codex.exe"),
                        key=lambda p: p.stat().st_mtime,
                        reverse=True,
                    )
                    candidates.extend(sub_exes)
                except OSError:
                    pass
            # Microsoft Store / MSIX installs (OpenAI.Codex_* / OpenAI.ChatGPT-Desktop_*)
            for msix_root in (prog_files / "WindowsApps", local_app / "Packages"):
                if msix_root.is_dir():
                    try:
                        for pattern in ("OpenAI.Codex_*", "OpenAI.ChatGPT-Desktop_*"):
                            for pkg in sorted(msix_root.glob(pattern), reverse=True)[:4]:
                                for rel in (
                                    "codex.exe",
                                    "app/codex.exe",
                                    "app/resources/codex.exe",
                                    "app/resources/codex-cli/bin/codex.exe",
                                    "resources/codex.exe",
                                    "resources/codex-cli/bin/codex.exe",
                                ):
                                    candidates.append(pkg / rel)
                    except OSError:
                        pass
            for reg_dir in _iter_windows_registry_install_dirs(("openai codex", "codex", "chatgpt"), ("codex.exe", "chatgpt.exe")):
                for ext in (".exe", ".cmd"):
                    candidates.extend([
                        reg_dir / f"codex{ext}",
                        reg_dir / "bin" / f"codex{ext}",
                        reg_dir / "resources" / f"codex{ext}",
                        reg_dir / "resources" / "codex-cli" / "bin" / f"codex{ext}",
                    ])
        elif name == "agy":
            for ext in (".exe", ".cmd"):
                candidates.extend([
                    home / ".gemini" / "antigravity" / "bin" / f"agy{ext}",
                    home / ".gemini" / "bin" / f"agy{ext}",
                    home / ".antigravity" / "bin" / f"agy{ext}",
                    home / "bin" / f"agy{ext}",
                    home / "scoop" / "shims" / f"agy{ext}",
                    appdata / "Antigravity" / "bin" / f"agy{ext}",
                    local_app / "Programs" / "Antigravity" / "bin" / f"agy{ext}",
                    local_app / "Programs" / "Antigravity" / "resources" / "bin" / f"agy{ext}",
                    local_app / "Programs" / "Antigravity" / "resources" / "app" / "bin" / f"agy{ext}",
                    prog_files / "Antigravity" / "bin" / f"agy{ext}",
                    prog_files / "Antigravity" / "resources" / "bin" / f"agy{ext}",
                    prog_files / "Antigravity" / "resources" / "app" / "bin" / f"agy{ext}",
                ])
            for reg_dir in _iter_windows_registry_install_dirs(("antigravity",), ("antigravity.exe", "agy.exe")):
                for ext in (".exe", ".cmd"):
                    candidates.extend([
                        reg_dir / f"agy{ext}",
                        reg_dir / "bin" / f"agy{ext}",
                        reg_dir / "resources" / "bin" / f"agy{ext}",
                        reg_dir / "resources" / "app" / "bin" / f"agy{ext}",
                    ])

    if name == "codex":
        candidates.extend([
            home / ".codex" / "bin" / "codex",
            home / ".local" / "share" / "mise" / "shims" / "codex",
            home / ".asdf" / "shims" / "codex",
            home / ".volta" / "bin" / "codex",
            Path("/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex"),
            home / "Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex",
            Path("/Applications/ChatGPT.app/Contents/Resources/codex"),
            home / "Applications/ChatGPT.app/Contents/Resources/codex",
            Path("/Applications/Codex.app/Contents/Resources/codex"),
            home / "Applications/Codex.app/Contents/Resources/codex",
            Path("/Applications/Codex.app/Contents/Resources/codex-cli/bin/codex"),
            home / "Applications/Codex.app/Contents/Resources/codex-cli/bin/codex",
        ])
    elif name == "agy":
        candidates.extend([
            home / ".gemini" / "antigravity" / "bin" / "agy",
            home / ".gemini" / "bin" / "agy",
            home / ".antigravity" / "bin" / "agy",
            home / "bin" / "agy",
            home / ".local" / "share" / "mise" / "shims" / "agy",
            home / ".asdf" / "shims" / "agy",
            home / ".volta" / "bin" / "agy",
            home / "Library" / "Application Support" / "Antigravity" / "bin" / "agy",
            Path("/Applications/Antigravity.app/Contents/Resources/app/bin/agy"),
            home / "Applications/Antigravity.app/Contents/Resources/app/bin/agy",
            Path("/Applications/Antigravity.app/Contents/Resources/bin/agy"),
            home / "Applications/Antigravity.app/Contents/Resources/bin/agy",
        ])

    nvm_versions = home / ".nvm" / "versions" / "node"
    if nvm_versions.is_dir():
        try:
            for ver_dir in sorted(nvm_versions.iterdir(), reverse=True):
                candidates.append(ver_dir / "bin" / name)
        except OSError:
            pass

    for cand in candidates:
        try:
            if cand.is_file() and (sys.platform == "win32" or os.access(cand, os.X_OK)):
                return str(cand)
        except OSError:
            continue
    return None
