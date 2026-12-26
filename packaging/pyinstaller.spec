# -*- mode: python ; coding: utf-8 -*-
"""Slim PyInstaller spec for VoPort Desktop Companion (macOS / Windows).

Bundles ``host/tray_app.py`` + ``host/*.py`` + ``host/hotwords.json`` + (on macOS)
``host/macos_injector.swift`` while explicitly excluding heavy or private directories
(``models/``, ``backups/``, ``toolchain/``, ``android/``, ``firmware/``) so installers
stay lightweight (~30-50 MB). Offline ASR models are downloaded on demand via
``host/model_downloader.py``.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs

SPEC_DIR = Path(SPECPATH).resolve()
REPO_ROOT = SPEC_DIR.parent
HOST_DIR = REPO_ROOT / "host"
_VERSION_FILE = REPO_ROOT / "VERSION"
_DEFAULT_VERSION = _VERSION_FILE.read_text(encoding="utf-8").strip().lstrip("vV") if _VERSION_FILE.is_file() else "1.3.41"
VERSION = (os.environ.get("VOPORT_VERSION") or os.environ.get("AI_PASSPORT_VERSION") or _DEFAULT_VERSION).strip() or _DEFAULT_VERSION

# Never include these top-level directories in the desktop installer.
EXCLUDED_PROJECT_DIRS = (
    "models",
    "backups",
    "toolchain",
    "android",
    "firmware",
    "conversation",
)

# Discover companion runtime Python modules in host/ (skip unit tests & ESP32 flash tools).
SKIP_HOST_STEMS = {
    "backup",
    "restore",
    "render",
    "probe_codex",
    "smoke_chat",
    "bridge",
    "launch",
}
host_modules = sorted(
    {
        p.stem
        for p in HOST_DIR.glob("*.py")
        if not p.stem.startswith("test_") and p.stem not in SKIP_HOST_STEMS
    }
    | {
        "tray_app",
        "mobile_server",
        "pairing",
        "asr",
        "chat_injector",
        "win_injector",
        "model_downloader",
        "codex_client",
        "antigravity_client",
        "antigravity_usage",
        "wire",
    }
)

hidden_imports = [
    *host_modules,
    "adapters",
    "adapters.base",
    "adapters.codex",
    "adapters.antigravity",
    "adapters.workbuddy",
    "adapters.claude",
    "ghost_prompt",
    "battle_record",
    "i18n",
    "reply_reader",
    "updater",
    "pystray",
    "PIL",
    "PIL.Image",
    "PIL.ImageDraw",
    "webview",
    "sherpa_onnx",
    "numpy",
    "zoneinfo",
]
if sys.platform == "darwin":
    hidden_imports.extend(["pystray._darwin", "webview.platforms.cocoa", "AppKit", "Foundation", "objc"])
elif sys.platform == "win32":
    hidden_imports.extend([
        "pystray._win32",
        "ctypes.wintypes",
        "webview.platforms.edgechromium",
        "webview.platforms.winforms",
        "clr_loader",
        "pythonnet",
    ])
else:
    hidden_imports.extend(["pystray._xorg", "pystray._appindicator"])

datas: list[tuple[str, str]] = []
for rel_src, dest_dir in (
    (REPO_ROOT / "VERSION", "."),
    (REPO_ROOT / "locales" / "voport_i18n.json", "locales"),
    (HOST_DIR / "hotwords.json", "host"),
    (HOST_DIR / "agents.example.json", "host"),
    (HOST_DIR / "pair_console.html", "host"),
):
    if rel_src.is_file():
        datas.append((str(rel_src), dest_dir))

_AGENT_ICONS_DIR = REPO_ROOT / "android" / "app" / "src" / "main" / "assets" / "www" / "assets" / "icons"
if _AGENT_ICONS_DIR.is_dir():
    for _ic in sorted(_AGENT_ICONS_DIR.iterdir()):
        if _ic.is_file() and _ic.suffix in (".svg", ".png") and not _ic.name.startswith("app-icon-"):
            datas.append((str(_ic), "assets/icons"))

# Bundle offline mobile web app for zero-install browser / iOS PWA mode (/m/)
_WEB_APP_DIR = REPO_ROOT / "android" / "app" / "src" / "main" / "assets" / "www"
if _WEB_APP_DIR.is_dir():
    for _wf in sorted(_WEB_APP_DIR.rglob("*")):
        if _wf.is_file():
            _rel_parent = _wf.relative_to(_WEB_APP_DIR).parent
            _dest = "web_app" if str(_rel_parent) == "." else f"web_app/{_rel_parent.as_posix()}"
            datas.append((str(_wf), _dest))

_ico_data = (os.environ.get("VOPORT_ICON_ICO") or os.environ.get("AI_PASSPORT_ICON_ICO") or "").strip()
if _ico_data and Path(_ico_data).is_file():
    datas.append((_ico_data, "."))

for _pkg in ("webview", "clr_loader", "pythonnet"):
    try:
        datas.extend(collect_data_files(_pkg))
    except Exception:
        pass

if sys.platform == "darwin":
    swift_src = HOST_DIR / "macos_injector.swift"
    if swift_src.is_file():
        datas.append((str(swift_src), "host"))
    prebuilt_helper = HOST_DIR / "bin" / "voport-injector"
    if not prebuilt_helper.is_file():
        prebuilt_helper = HOST_DIR / "bin" / "passport-injector"
    if prebuilt_helper.is_file():
        datas.append((str(prebuilt_helper), "host/bin"))

binaries: list[tuple[str, str]] = []
for _pkg in ("sherpa_onnx", "webview", "pythonnet", "clr_loader"):
    try:
        binaries.extend(collect_dynamic_libs(_pkg))
    except Exception:
        pass

excludes = [
    *EXCLUDED_PROJECT_DIRS,
    "tkinter",
    "_tkinter",
    "matplotlib",
    "scipy",
    "pandas",
    "pytest",
    "unittest",
    "IPython",
    "jupyter",
    "esptool",
    "serial",
    "pyserial",
    "fontTools",
    "cryptography",
    "bitstring",
    "bitarray",
    "intelhex",
    "ecdsa",
]

a = Analysis(
    [str(HOST_DIR / "tray_app.py")],
    pathex=[str(HOST_DIR)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hidden_imports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)

# Defensive filter: guarantee excluded project directories never enter bundled datas.
def _is_excluded_asset(entry: tuple[str, str, str]) -> bool:
    dest, src, _kind = entry
    norm_dest = dest.replace("\\", "/").lstrip("./")
    if norm_dest.startswith("assets/icons/") or norm_dest.startswith("web_app/"):
        return False
    norm_src = src.replace("\\", "/")
    for folder in EXCLUDED_PROJECT_DIRS:
        if norm_dest == folder or norm_dest.startswith(f"{folder}/"):
            return True
        if f"/{folder}/" in norm_src and str(REPO_ROOT).replace("\\", "/") in norm_src:
            return True
    return False


a.datas = [entry for entry in a.datas if not _is_excluded_asset(entry)]

pyz = PYZ(a.pure)

_ico_env = (os.environ.get("VOPORT_ICON_ICO") or os.environ.get("AI_PASSPORT_ICON_ICO") or "").strip()
_exe_icon = _ico_env if (_ico_env and Path(_ico_env).is_file()) else None

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="VoPort",
    icon=_exe_icon,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=os.environ.get("MACOS_CODESIGN_IDENTITY") or None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="VoPort",
)

if sys.platform == "darwin":
    _icns_env = (os.environ.get("VOPORT_ICON_ICNS") or os.environ.get("AI_PASSPORT_ICON_ICNS") or "").strip()
    _icns_icon = _icns_env if (_icns_env and Path(_icns_env).is_file()) else None
    app = BUNDLE(
        coll,
        name="VoPort.app",
        icon=_icns_icon,
        bundle_identifier="com.voport.companion",
        info_plist={
            "CFBundleName": "VoPort",
            "CFBundleDisplayName": "VoPort",
            "CFBundleIdentifier": "com.voport.companion",
            "CFBundleShortVersionString": VERSION,
            "CFBundleVersion": VERSION,
            "CFBundlePackageType": "APPL",
            "LSMinimumSystemVersion": "12.0",
            "LSUIElement": True,
            "NSHighResolutionCapable": True,
            "NSAppleEventsUsageDescription": (
                "VoPort needs Automation permission to interact with "
                "supported AI coding apps on your Mac."
            ),
            "NSLocalNetworkUsageDescription": (
                "VoPort listens on local HTTP :8768 and UDP :8769 "
                "for pairing and communication with the VoPort mobile app."
            ),
        },
    )
