#!/usr/bin/env python3
"""Cross-platform desktop companion tray/menu-bar launcher for VoPort.

Runs ``mobile_server.py`` in the background and exposes a native macOS menu-bar
or Windows/Linux system tray icon via ``pystray`` + ``Pillow``. When ``pystray``
is unavailable (or ``--no-tray`` is passed), falls back cleanly to a terminal
runner with optional ``--open-pair`` browser launch.
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path
from typing import Any, Callable

# Ensure sibling modules in host/ are importable both from repo root and PyInstaller bundle.
if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
    _BUNDLE_ROOT = Path(sys._MEIPASS)  # type: ignore[attr-defined]
    APP_ROOT = _BUNDLE_ROOT
    HOST_DIR = _BUNDLE_ROOT / "host" if (_BUNDLE_ROOT / "host").is_dir() else _BUNDLE_ROOT
else:
    HOST_DIR = Path(__file__).resolve().parent
    APP_ROOT = HOST_DIR.parent

for _p in (str(HOST_DIR), str(APP_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

DEFAULT_HTTP_PORT = 8768
DEFAULT_DISCOVER_PORT = 8769
DEFAULT_UI_WIDTH = 920
DEFAULT_UI_HEIGHT = 660
MIN_UI_WIDTH = 680
MIN_UI_HEIGHT = 520
INTERNAL_SERVER_FLAG = "--_internal-mobile-server"
INTERNAL_UI_WINDOW_FLAG = "--_internal-ui-window"
TRAY_PID_FILE = Path.home() / ".voport" / "tray.pid"
UI_WINDOW_STATE_FILE = Path.home() / ".voport" / "ui_window_state.json"
SENSE_VOICE_DIR_NAME = "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17"
SILERO_VAD_FILENAME = "silero_vad.onnx"
MACOS_ACCESSIBILITY_URL = (
    "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility"
)


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def default_models_dir() -> Path:
    env_override = (
        os.environ.get("VOPORT_MODELS_DIR", "").strip()
        or os.environ.get("AI_PASSPORT_MODELS_DIR", "").strip()
    )
    if env_override:
        return Path(env_override).expanduser()
    if is_frozen():
        if sys.platform == "darwin":
            return Path.home() / "Library" / "Application Support" / "VoPort" / "models"
        if sys.platform == "win32":
            base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
            return Path(base) / "VoPort" / "models"
        xdg = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
        return Path(xdg) / "voport" / "models"
    return APP_ROOT / "models"


def check_models_ready(models_dir: Path | None = None) -> dict[str, Any]:
    target = Path(models_dir) if models_dir else default_models_dir()
    try:
        import model_downloader  # type: ignore[import-not-found]

        return model_downloader.check_models_status(models_dir=target)
    except Exception:
        sv_dir = target / SENSE_VOICE_DIR_NAME
        sv_model = sv_dir / "model.int8.onnx"
        sv_tokens = sv_dir / "tokens.txt"
        vad_model = target / SILERO_VAD_FILENAME
        sv_ok = (
            sv_model.is_file()
            and sv_model.stat().st_size > 0
            and sv_tokens.is_file()
            and sv_tokens.stat().st_size > 0
        )
        vad_ok = vad_model.is_file() and vad_model.stat().st_size > 0
        missing: list[str] = []
        if not sv_ok:
            missing.append(SENSE_VOICE_DIR_NAME)
        if not vad_ok:
            missing.append(SILERO_VAD_FILENAME)
        return {
            "ready": sv_ok and vad_ok,
            "sensevoice_ready": sv_ok,
            "vad_ready": vad_ok,
            "missing": missing,
            "models_dir": str(target),
        }


def get_lan_ips() -> list[str]:
    try:
        import mobile_server  # type: ignore[import-not-found]

        ips = mobile_server.local_lan_ips()
        if ips:
            return list(ips)
    except Exception:
        pass

    ips_out: list[str] = []
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.connect(("8.8.8.8", 80))
            ip = sock.getsockname()[0]
            if ip and not ip.startswith("127."):
                ips_out.append(ip)
        finally:
            sock.close()
    except OSError:
        pass
    return ips_out


def get_primary_lan_ip() -> str:
    ips = get_lan_ips()
    return ips[0] if ips else "127.0.0.1"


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


def _find_chromium_app_browser() -> str | None:
    """Locate Edge or Chrome executable for standalone chromeless --app window fallback."""
    candidates: list[str] = []
    if sys.platform == "win32":
        for root in (
            os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"),
            os.environ.get("PROGRAMFILES", r"C:\Program Files"),
            os.environ.get("LOCALAPPDATA", ""),
        ):
            if not root:
                continue
            candidates.extend(
                [
                    str(Path(root) / "Microsoft" / "Edge" / "Application" / "msedge.exe"),
                    str(Path(root) / "Google" / "Chrome" / "Application" / "chrome.exe"),
                ]
            )
    elif sys.platform == "darwin":
        candidates.extend(
            [
                "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
                "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            ]
        )
    for c in candidates:
        if Path(c).is_file():
            return c
    return None


def load_ui_window_size(state_file: Path | None = None) -> tuple[int, int]:
    """Load last saved desktop console window dimensions, clamped to safe bounds."""
    path = state_file or UI_WINDOW_STATE_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        w = int(data.get("width", DEFAULT_UI_WIDTH))
        h = int(data.get("height", DEFAULT_UI_HEIGHT))
        w = max(MIN_UI_WIDTH, min(2400, w))
        h = max(MIN_UI_HEIGHT, min(1600, h))
        return w, h
    except Exception:
        return DEFAULT_UI_WIDTH, DEFAULT_UI_HEIGHT


def save_ui_window_size(width: int, height: int, state_file: Path | None = None) -> None:
    """Persist desktop console window dimensions atomically."""
    path = state_file or UI_WINDOW_STATE_FILE
    try:
        w = max(MIN_UI_WIDTH, min(2400, int(width)))
        h = max(MIN_UI_HEIGHT, min(1600, int(height)))
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"width": w, "height": h}), encoding="utf-8")
        os.replace(tmp, path)
    except Exception:
        pass


def open_logs_folder() -> bool:
    """Open ~/.voport directory containing bridge logs and runtime state."""
    target = Path.home() / ".voport"
    try:
        target.mkdir(parents=True, exist_ok=True)
        if sys.platform == "darwin":
            subprocess.Popen(["open", str(target)], stdin=subprocess.DEVNULL)
            return True
        if sys.platform == "win32":
            os.startfile(str(target))  # type: ignore[attr-defined]
            return True
        subprocess.Popen(["xdg-open", str(target)], stdin=subprocess.DEVNULL)
        return True
    except Exception:
        return False


def open_standalone_app_window(url: str) -> bool:
    """Fallback: open URL in a standalone chromeless app window (Edge/Chrome --app), never a messy tab."""
    browser = _find_chromium_app_browser()
    if browser:
        try:
            if sys.platform == "win32":
                base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
                profile_dir = Path(base) / "VoPort" / "app-window-profile"
            else:
                profile_dir = Path.home() / ".config" / "voport" / "app-window-profile"
            profile_dir.mkdir(parents=True, exist_ok=True)
            win_w, win_h = load_ui_window_size()
            subprocess.Popen(
                [
                    browser,
                    f"--app={url}",
                    f"--window-size={win_w},{win_h}",
                    f"--user-data-dir={profile_dir}",
                    "--no-first-run",
                    "--no-default-browser-check",
                ],
                stdin=subprocess.DEVNULL,
                **_win_no_window_kwargs(),
            )
            return True
        except Exception:
            pass
    try:
        webbrowser.open(url)
        return True
    except Exception:
        return False


def send_ui_wake(port: int, timeout: float = 1.0) -> bool:
    """Ask an already-running local companion instance to bring its native window to front."""
    url = f"http://127.0.0.1:{port}/api/ui-wake"
    req = urllib.request.Request(url, data=b"{}", method="POST")
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status == 200
    except Exception:
        return False


def fetch_ui_wake_seq(port: int, timeout: float = 0.8) -> int | None:
    url = f"http://127.0.0.1:{port}/api/ui-wake"
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
            return int(data.get("wake_seq", 0))
    except Exception:
        return None


def probe_health(port: int, timeout: float = 1.5) -> dict[str, Any] | None:
    url = f"http://127.0.0.1:{port}/api/health"
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
            return json.loads(raw)
    except urllib.error.HTTPError as exc:
        # HTTP 401 means server is alive and enforcing X-VoPort-Token auth!
        if exc.code == 401:
            return {"ok": True, "auth_required": True}
        return None
    except Exception:
        return None


def open_macos_accessibility_settings() -> bool:
    if sys.platform != "darwin":
        return False
    try:
        subprocess.Popen(["open", MACOS_ACCESSIBILITY_URL], stdin=subprocess.DEVNULL)
        return True
    except Exception:
        return False


def configure_windows_firewall_elevated(
    port: int = DEFAULT_HTTP_PORT,
    discover_port: int = DEFAULT_DISCOVER_PORT,
) -> tuple[bool, str]:
    """Request native Windows UAC elevation to add inbound LAN firewall rules (no .cmd/.ps1 files)."""
    if sys.platform != "win32":
        return False, "仅 Windows 系统需要配置防火墙规则。"
    try:
        import ctypes

        exe_rule = ""
        if is_frozen():
            exe_escaped = sys.executable.replace('"', '""')
            exe_rule = (
                'netsh advfirewall firewall delete rule name="VoPort (App)" >nul 2>&1 & '
                'netsh advfirewall firewall delete rule name="AI Passport Companion (App)" >nul 2>&1 & '
                f'netsh advfirewall firewall add rule name="VoPort (App)" dir=in action=allow program="{exe_escaped}" enable=yes profile=private,domain >nul 2>&1 & '
            )
        cmd_args = (
            f'/c {exe_rule}'
            'netsh advfirewall firewall delete rule name="VoPort (HTTP 8768)" >nul 2>&1 & '
            'netsh advfirewall firewall delete rule name="AI Passport Companion (HTTP 8768)" >nul 2>&1 & '
            f'netsh advfirewall firewall add rule name="VoPort (HTTP 8768)" dir=in action=allow protocol=TCP localport={int(port)} profile=private,domain >nul 2>&1 & '
            'netsh advfirewall firewall delete rule name="VoPort (UDP Discovery 8769)" >nul 2>&1 & '
            'netsh advfirewall firewall delete rule name="AI Passport Companion (UDP Discovery 8769)" >nul 2>&1 & '
            f'netsh advfirewall firewall add rule name="VoPort (UDP Discovery 8769)" dir=in action=allow protocol=UDP localport={int(discover_port)} profile=private,domain >nul 2>&1'
        )
        rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", "cmd.exe", cmd_args, None, 0)
        if int(rc) > 32:
            return True, f"已请求系统放行局域网端口（TCP {port} / UDP {discover_port}）。"
        return False, "防火墙授权被取消，如需局域网连接可在托盘菜单重试。"
    except Exception as exc:
        return False, f"配置防火墙失败：{exc}"


def build_macos_template_icon_image(
    size: int = 36,
    *,
    online: bool = True,
):
    """Render a crisp monochrome macOS menu-bar template silhouette matching the VoPort logo
    (5 vertical voice-wave bars + top-right paper plane on transparent background)."""
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        return None

    scale = 4
    s = size * scale
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    alpha = 255 if online else 115
    fg = (0, 0, 0, alpha)

    # 5 vertical rounded voice waveform bars (matching app-icon-cerulean.png proportions)
    bar_w = max(2, int(s * 0.105))
    r = bar_w // 2
    bars = [
        (0.14, 0.44, 0.72),
        (0.30, 0.30, 0.80),
        (0.46, 0.20, 0.88),
        (0.62, 0.33, 0.79),
        (0.78, 0.50, 0.76),
    ]
    for cx_r, top_r, bot_r in bars:
        cx = int(s * cx_r)
        x0 = cx - bar_w // 2
        x1 = x0 + bar_w
        y0 = int(s * top_r)
        y1 = int(s * bot_r)
        draw.rounded_rectangle([x0, y0, x1, y1], radius=r, fill=fg)

    # Sleek paper airplane launching from top-right (matching app-icon-cerulean.png)
    plane = [
        (int(s * 0.94), int(s * 0.10)),
        (int(s * 0.62), int(s * 0.24)),
        (int(s * 0.77), int(s * 0.30)),
        (int(s * 0.83), int(s * 0.44)),
    ]
    draw.polygon(plane, fill=fg)

    return img.resize((size, size), Image.LANCZOS)


def _apply_macos_template_icon(active_icon: Any, *, online: bool = True) -> None:
    """Apply a @2x Retina monochrome template NSImage directly to the macOS NSStatusItem."""
    if sys.platform != "darwin":
        return
    try:
        import io
        import AppKit  # type: ignore[import-not-found]
        import Foundation  # type: ignore[import-not-found]

        pil_img = build_macos_template_icon_image(size=36, online=online)
        if pil_img is None:
            return
        buf = io.BytesIO()
        pil_img.save(buf, "PNG")
        data = Foundation.NSData.dataWithBytes_length_(buf.getvalue(), len(buf.getvalue()))
        ns_img = AppKit.NSImage.alloc().initWithData_(data)
        ns_img.setSize_((18, 18))
        ns_img.setTemplate_(True)
        status_item = getattr(active_icon, "_status_item", None)
        if status_item is not None and status_item.button() is not None:
            active_icon._icon_image = ns_img
            status_item.button().setImage_(ns_img)
    except Exception:
        pass


def build_tray_icon_image(
    size: int = 64,
    online: bool = True,
    lightweight: bool = False,
):
    """Render the official VoPort brand icon (Cerulean Blue badge + white 5-bar voice wave + paper plane)."""
    if sys.platform == "darwin":
        return build_macos_template_icon_image(size=36, online=online)
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        return None

    scale = 4
    s = size * scale
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    pad = max(2, int(s * 0.04))
    radius = int(s * 0.24)
    # Cerulean Blue brand background when online; muted slate when offline
    bg_color = (29, 140, 248, 255) if online else (71, 85, 105, 255)
    draw.rounded_rectangle(
        [pad, pad, s - pad, s - pad],
        radius=radius,
        fill=bg_color,
    )

    fg = (255, 255, 255, 255 if online else 190)
    # 5 vertical rounded voice waveform bars (matching app-icon-cerulean.png)
    bar_w = max(4, int(s * 0.088))
    r = bar_w // 2
    bars = [
        (0.22, 0.48, 0.72),
        (0.35, 0.35, 0.78),
        (0.48, 0.25, 0.84),
        (0.61, 0.37, 0.77),
        (0.74, 0.52, 0.74),
    ]
    for cx_r, top_r, bot_r in bars:
        cx = int(s * cx_r)
        x0 = cx - bar_w // 2
        x1 = x0 + bar_w
        y0 = int(s * top_r)
        y1 = int(s * bot_r)
        draw.rounded_rectangle([x0, y0, x1, y1], radius=r, fill=fg)

    # Paper airplane launching from top-right
    plane = [
        (int(s * 0.86), int(s * 0.16)),
        (int(s * 0.60), int(s * 0.28)),
        (int(s * 0.72), int(s * 0.33)),
        (int(s * 0.77), int(s * 0.45)),
    ]
    draw.polygon(plane, fill=fg)

    return img.resize((size, size), Image.LANCZOS)


class CompanionServerController:
    """Manages the mobile_server subprocess and companion actions."""

    def __init__(
        self,
        *,
        bind: str = "0.0.0.0",
        port: int = DEFAULT_HTTP_PORT,
        discover_port: int = DEFAULT_DISCOVER_PORT,
        token: str = "",
        no_auth: bool = False,
        lightweight: bool = False,
        asr: str = "auto",
        hotwords: str | None = None,
        models_dir: Path | None = None,
        mirror: str = "auto",
        quiet_qr: bool = False,
        hide_console: bool = False,
        external_server: bool = False,
    ) -> None:
        self.bind = bind
        self.port = int(port)
        self.discover_port = int(discover_port)
        self.token = (token or "").strip()
        self.no_auth = bool(no_auth)
        self.force_lightweight = bool(lightweight)
        self.asr = asr
        self.hotwords = hotwords
        self.models_dir = Path(models_dir) if models_dir else default_models_dir()
        self.mirror = mirror
        self.quiet_qr = bool(quiet_qr)
        self.hide_console = bool(hide_console)
        self.external_server = bool(external_server)

        self._lock = threading.Lock()
        self._proc: subprocess.Popen[bytes] | None = None
        self._active_lightweight: bool = False
        self._downloading_models: bool = False
        self._download_progress_text: str = ""
        self._last_online: bool = False
        self._last_ip: str = get_primary_lan_ip()

    @property
    def pair_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/pair"

    @property
    def active_lightweight(self) -> bool:
        return self._active_lightweight

    def build_server_args(self) -> tuple[list[str], dict[str, str], bool]:
        model_status = check_models_ready(self.models_dir)
        use_lightweight = self.force_lightweight or (not model_status.get("ready", False))

        args: list[str] = [
            "--bind",
            self.bind,
            "--port",
            str(self.port),
            "--discover-port",
            str(self.discover_port),
            "--asr",
            self.asr,
        ]
        if self.hotwords:
            args.extend(["--hotwords", self.hotwords])

        env = os.environ.copy()
        env["PYTHONUNBUFFERED"] = "1"
        env["VOPORT_MODELS_DIR"] = str(self.models_dir)

        if self.no_auth:
            env.pop("VOPORT_TOKEN", None)
            env.pop("AI_PASSPORT_TOKEN", None)
        elif self.token:
            args.extend(["--token", self.token])
        elif not (env.get("VOPORT_TOKEN") or env.get("AI_PASSPORT_TOKEN")):
            args.append("--auto-token")

        if use_lightweight:
            args.append("--no-asr")
        if self.quiet_qr:
            args.append("--quiet-qr")

        if is_frozen():
            cmd = [sys.executable, INTERNAL_SERVER_FLAG, *args]
        else:
            server_script = HOST_DIR / "mobile_server.py"
            cmd = [sys.executable, "-u", str(server_script), *args]
        return cmd, env, use_lightweight

    def start(self) -> subprocess.Popen[bytes] | None:
        if self.external_server:
            self._last_online = probe_health(self.port, timeout=1.0) is not None
            return None
        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                return self._proc
            cmd, env, use_lightweight = self.build_server_args()
            self._active_lightweight = use_lightweight

            popen_kwargs: dict[str, Any] = {
                "cwd": str(APP_ROOT) if APP_ROOT.is_dir() else None,
                "env": env,
            }
            if sys.platform == "win32" and self.hide_console:
                popen_kwargs.update(_win_no_window_kwargs())

            self._proc = subprocess.Popen(cmd, **popen_kwargs)
            return self._proc

    def stop(self, timeout: float = 5.0) -> None:
        with self._lock:
            proc = self._proc
            self._proc = None
        if proc is None or proc.poll() is not None:
            return
        try:
            proc.terminate()
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            try:
                proc.kill()
                proc.wait(timeout=2.0)
            except Exception:
                pass
        except Exception:
            pass
        self._last_online = False

    def restart(self) -> None:
        self.stop()
        self.start()
        self.wait_until_ready(timeout=8.0)

    def is_running(self) -> bool:
        if self.external_server:
            return True
        with self._lock:
            return self._proc is not None and self._proc.poll() is None

    def wait_until_ready(self, timeout: float = 10.0) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if not self.is_running():
                self._last_online = False
                return False
            if probe_health(self.port, timeout=0.8) is not None:
                self._last_online = True
                self._last_ip = get_primary_lan_ip()
                return True
            time.sleep(0.25)
        self._last_online = probe_health(self.port, timeout=0.8) is not None
        return self._last_online

    def refresh_status(self) -> bool:
        alive = self.is_running() and (probe_health(self.port, timeout=1.0) is not None)
        self._last_online = alive
        self._last_ip = get_primary_lan_ip()
        return alive

    def status_line(self) -> str:
        if self._downloading_models:
            suffix = f" ({self._download_progress_text})" if self._download_progress_text else ""
            return f"正在下载离线语音模型...{suffix}"
        if not self.is_running():
            return "服务已停止"
        state_label = "在线" if self._last_online else "启动中"
        mode_label = "轻量模式" if self._active_lightweight else "离线语音就绪"
        return f"{state_label} · {self._last_ip}:{self.port} ({mode_label})"

    def open_pair_page(self) -> None:
        open_standalone_app_window(self.pair_url)

    def download_models_async(
        self,
        on_state_change: Callable[[str | None], None] | None = None,
    ) -> bool:
        if self._downloading_models:
            if on_state_change:
                on_state_change("离线语音模型已在下载中，请稍候。")
            return False

        def _worker() -> None:
            self._downloading_models = True
            self._download_progress_text = "准备中"
            if on_state_change:
                on_state_change(None)
            try:
                status = check_models_ready(self.models_dir)
                if status.get("ready"):
                    if self._active_lightweight and not self.force_lightweight:
                        self.restart()
                    if on_state_change:
                        on_state_change("离线语音模型已就绪，无需重复下载。")
                    return

                try:
                    import model_downloader  # type: ignore[import-not-found]
                except ImportError as exc:
                    if on_state_change:
                        on_state_change(f"未找到 model_downloader 模块：{exc}")
                    return

                def _progress(*args: Any, **kwargs: Any) -> None:
                    if len(args) >= 1 and isinstance(args[0], dict):
                        info = args[0]
                        model = str(info.get("model") or "").strip()
                        pct = info.get("percent")
                        stage = str(info.get("stage") or "").strip()
                        if pct is not None:
                            label = f"{model} {int(pct)}%" if model else f"{int(pct)}%"
                            self._download_progress_text = label
                        elif stage:
                            self._download_progress_text = f"{model} {stage}".strip()
                    elif (
                        len(args) >= 3
                        and isinstance(args[1], (int, float))
                        and isinstance(args[2], (int, float))
                        and args[2] > 0
                    ):
                        pct = int(min(100, (args[1] / args[2]) * 100))
                        self._download_progress_text = f"{pct}%"
                    elif len(args) >= 1:
                        self._download_progress_text = str(args[0])[:24]
                    if on_state_change:
                        on_state_change(None)

                model_downloader.ensure_models(
                    models_dir=self.models_dir,
                    mirror=self.mirror,
                    progress_cb=_progress,
                )
                was_lightweight = self._active_lightweight
                if was_lightweight and not self.force_lightweight:
                    self.restart()
                if on_state_change:
                    on_state_change("离线语音模型下载完成，已启用完整语音识别。")
            except Exception as exc:
                if on_state_change:
                    on_state_change(f"下载离线语音模型失败：{exc}")
            finally:
                self._downloading_models = False
                self._download_progress_text = ""
                if on_state_change:
                    on_state_change(None)

        threading.Thread(target=_worker, name="model-download", daemon=True).start()
        return True

    def check_accessibility_async(
        self,
        on_result: Callable[[str], None] | None = None,
    ) -> None:
        if sys.platform != "darwin":
            if on_result:
                on_result("当前系统无需 macOS 辅助功能权限。")
            return

        def _worker() -> None:
            trusted = False
            error_msg = ""
            try:
                from chat_injector import MacChatInjector  # type: ignore[import-not-found]

                perm_res = MacChatInjector().check_permission(prompt=True)
                trusted = bool(perm_res[0]) if isinstance(perm_res, tuple) else bool(perm_res)
            except Exception as exc:
                error_msg = str(exc)

            if trusted:
                msg = "辅助功能权限已授予，可正常向桌面 Agent 聊天框自动输入。"
            else:
                open_macos_accessibility_settings()
                if error_msg:
                    msg = f"未能验证辅助功能权限（{error_msg}），已打开系统设置。"
                else:
                    msg = "尚未授予辅助功能权限，已打开「隐私与安全性 → 辅助功能」设置。"
            if on_result:
                on_result(msg)

        threading.Thread(target=_worker, name="ax-check", daemon=True).start()


def _safe_notify(icon: Any, title: str, message: str) -> None:
    try:
        icon.notify(message, title)
    except Exception:
        print(f"[tray] {title}: {message}", flush=True)


def run_tray(
    controller: CompanionServerController,
    open_pair: bool = False,
    start_minimized: bool = False,
) -> int:
    try:
        import pystray
    except ImportError:
        return run_headless(controller, open_pair=open_pair)

    icon_image = build_tray_icon_image(
        online=True, lightweight=controller.active_lightweight
    )
    if icon_image is None:
        return run_headless(controller, open_pair=open_pair)

    stop_event = threading.Event()
    exiting = [False]
    window_ref: list[Any] = [None]
    ui_proc_ref: list[subprocess.Popen[bytes] | None] = [None]
    show_window_on_start = (not start_minimized) or open_pair

    controller.start()
    ready_initial = controller.wait_until_ready(timeout=10.0)
    icon_image = build_tray_icon_image(
        online=ready_initial, lightweight=controller.active_lightweight
    )

    def _activate_macos_pid(pid: int) -> bool:
        if sys.platform != "darwin":
            return False
        try:
            from AppKit import NSApplicationActivateIgnoringOtherApps, NSRunningApplication  # type: ignore

            app_obj = NSRunningApplication.runningApplicationWithProcessIdentifier_(int(pid))
            if app_obj is not None:
                return bool(app_obj.activateWithOptions_(NSApplicationActivateIgnoringOtherApps))
        except Exception:
            pass
        return False

    def _launch_or_focus_macos_ui_window() -> None:
        proc = ui_proc_ref[0]
        if proc is not None and proc.poll() is None:
            if _activate_macos_pid(proc.pid):
                return
        try:
            if getattr(sys, "frozen", False):
                cmd = [sys.executable, INTERNAL_UI_WINDOW_FLAG, "--port", str(controller.port)]
            else:
                cmd = [sys.executable, str(Path(__file__).resolve()), INTERNAL_UI_WINDOW_FLAG, "--port", str(controller.port)]
            ui_proc_ref[0] = subprocess.Popen(cmd, cwd=str(APP_ROOT), stdin=subprocess.DEVNULL)
        except Exception:
            controller.open_pair_page()

    def _show_native_or_fallback() -> None:
        if sys.platform == "darwin":
            _launch_or_focus_macos_ui_window()
            return
        win = window_ref[0]
        if win is not None:
            try:
                win.show()
                if hasattr(win, "restore"):
                    win.restore()
                return
            except Exception:
                pass
        controller.open_pair_page()

    def _on_open_pair(icon: Any, _item: Any) -> None:
        _show_native_or_fallback()

    def _on_download_models(icon: Any, _item: Any) -> None:
        def _state_cb(msg: str | None) -> None:
            try:
                if sys.platform == "darwin":
                    _apply_macos_template_icon(icon, online=controller._last_online)
                else:
                    icon.icon = build_tray_icon_image(
                        online=controller._last_online,
                        lightweight=controller.active_lightweight,
                    )
                icon.update_menu()
            except Exception:
                pass
            if msg:
                _safe_notify(icon, "VoPort 离线语音模型", msg)

        controller.download_models_async(on_state_change=_state_cb)

    def _on_check_accessibility(icon: Any, _item: Any) -> None:
        controller.check_accessibility_async(
            on_result=lambda msg: _safe_notify(icon, "VoPort 辅助功能权限", msg)
        )

    def _on_allow_firewall(icon: Any, _item: Any) -> None:
        _ok, msg = configure_windows_firewall_elevated(
            port=controller.port, discover_port=controller.discover_port
        )
        _safe_notify(icon, "VoPort 防火墙", msg)

    def _on_quit(icon: Any, _item: Any) -> None:
        exiting[0] = True
        stop_event.set()
        controller.stop()
        uproc = ui_proc_ref[0]
        if uproc is not None and uproc.poll() is None:
            try:
                uproc.terminate()
            except Exception:
                pass
        win = window_ref[0]
        if win is not None:
            try:
                win.destroy()
            except Exception:
                pass
        try:
            icon.stop()
        except Exception:
            pass

    def _on_check_updates(_icon: Any, _item: Any) -> None:
        def _run() -> None:
            try:
                import updater as _updater
                res = _updater.check_for_updates(force=True)
                if not res.get("ok"):
                    _safe_notify(icon, "VoPort 检查更新", f"检查失败：{res.get('error') or '请检查网络'}")
                elif res.get("has_update"):
                    _safe_notify(
                        icon,
                        "发现新版本",
                        f"VoPort {res.get('latest_tag')} 已发布（当前 v{res.get('current_version')}），已打开升级页。",
                    )
                    _on_open_pair(_icon, _item)
                else:
                    _safe_notify(
                        icon,
                        "VoPort 已是最新版本",
                        f"当前版本 v{res.get('current_version')} 已是最新。",
                    )
            except Exception as exc:
                _safe_notify(icon, "VoPort 检查更新", f"检查失败：{exc}")

        threading.Thread(target=_run, name="tray-update-check", daemon=True).start()

    def _on_restart_bridge(icon: Any, _item: Any) -> None:
        def _run() -> None:
            try:
                controller.restart()
                alive = controller.refresh_status()
                if sys.platform == "darwin":
                    _apply_macos_template_icon(icon, online=alive)
                else:
                    icon.icon = build_tray_icon_image(
                        online=alive, lightweight=controller.active_lightweight
                    )
                icon.update_menu()
                _safe_notify(
                    icon,
                    "VoPort AI",
                    "桥接服务已重启。" if alive else "桥接服务重启完成，正在等待就绪。",
                )
            except Exception as exc:
                _safe_notify(icon, "VoPort AI", f"重启桥接服务失败：{exc}")

        threading.Thread(target=_run, name="tray-restart-bridge", daemon=True).start()

    def _on_open_logs(_icon: Any, _item: Any) -> None:
        if not open_logs_folder():
            _safe_notify(icon, "VoPort AI", "无法打开日志目录 (~/.voport)。")

    from i18n import t as _t
    from version import APP_VERSION as _APP_VERSION

    menu_items: list[Any] = [
        pystray.MenuItem(lambda _item: controller.status_line(), None, enabled=False),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem(_t("host.tray.open_pair"), _on_open_pair, default=True),
        pystray.MenuItem("重启桥接服务", _on_restart_bridge),
        pystray.MenuItem("打开日志目录", _on_open_logs),
        pystray.MenuItem(f"检查更新 (v{_APP_VERSION})", _on_check_updates),
        pystray.MenuItem("检查/下载离线语音模型", _on_download_models),
    ]
    if sys.platform == "darwin":
        menu_items.append(pystray.MenuItem("检查辅助功能权限", _on_check_accessibility))
    elif sys.platform == "win32":
        menu_items.append(pystray.MenuItem("放行局域网防火墙", _on_allow_firewall))
    menu_items.extend(
        [
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(_t("host.tray.quit"), _on_quit),
        ]
    )

    icon = pystray.Icon(
        "voport",
        icon_image,
        "VoPort AI",
        menu=pystray.Menu(*menu_items),
    )

    def _start_background_watchers(active_icon: Any) -> None:
        last_wake = [fetch_ui_wake_seq(controller.port) or 0]

        def _watcher() -> None:
            tick = 0
            while not stop_event.wait(1.2):
                tick += 1
                seq = fetch_ui_wake_seq(controller.port)
                if seq is not None and seq > last_wake[0]:
                    last_wake[0] = seq
                    _show_native_or_fallback()
                if tick % 12 == 0:
                    alive = controller.refresh_status()
                    try:
                        if sys.platform == "darwin":
                            _apply_macos_template_icon(active_icon, online=alive)
                        else:
                            active_icon.icon = build_tray_icon_image(
                                online=alive, lightweight=controller.active_lightweight
                            )
                        active_icon.update_menu()
                    except Exception:
                        pass

        threading.Thread(target=_watcher, name="tray-health-watcher", daemon=True).start()

    def _handle_signal(_signum: int, _frame: Any) -> None:
        _on_quit(icon, None)

    for _sig in (signal.SIGINT, getattr(signal, "SIGTERM", None)):
        if _sig is not None:
            try:
                signal.signal(_sig, _handle_signal)
            except (AttributeError, ValueError):
                pass

    # On macOS, AppKit requires pystray to own the main NSApplication loop, so we
    # spawn the native WKWebView window via a lightweight --_internal-ui-window subprocess.
    # On Windows, pystray runs detached while Edge WebView2 owns the main thread.
    webview_mod = None
    if sys.platform != "darwin":
        try:
            import webview as _wv  # type: ignore[import-not-found]

            webview_mod = _wv
        except Exception:
            webview_mod = None

    if webview_mod is not None:
        try:
            def _tray_setup(active_icon: Any) -> None:
                active_icon.visible = True
                _start_background_watchers(active_icon)

            icon.run_detached(setup=_tray_setup)

            win_w, win_h = load_ui_window_size()
            win = webview_mod.create_window(
                "VoPort AI",
                url=controller.pair_url,
                width=win_w,
                height=win_h,
                min_size=(MIN_UI_WIDTH, MIN_UI_HEIGHT),
                resizable=True,
                hidden=not show_window_on_start,
            )
            window_ref[0] = win

            def _on_window_resized(w: int, h: int) -> None:
                save_ui_window_size(w, h)

            try:
                win.events.resized += _on_window_resized
            except Exception:
                pass

            def _on_window_closing() -> bool:
                if exiting[0]:
                    return True
                try:
                    win.hide()
                except Exception:
                    pass
                return False

            win.events.closing += _on_window_closing

            start_kwargs: dict[str, Any] = {}
            if sys.platform == "win32":
                start_kwargs["gui"] = "edgechromium"
            elif sys.platform == "darwin":
                start_kwargs["gui"] = "cocoa"

            webview_mod.start(**start_kwargs)
            return 0
        except Exception as exc:
            print(f"[tray] Native WebView unavailable ({exc}); falling back to app window mode.", flush=True)
            window_ref[0] = None
            try:
                icon.stop()
            except Exception:
                pass
            # Rebuild icon cleanly for standard tray loop + chromeless Edge/Chrome --app window
            icon = pystray.Icon(
                "voport",
                icon_image,
                "VoPort AI",
                menu=pystray.Menu(*menu_items),
            )
        finally:
            if exiting[0] or window_ref[0] is not None:
                stop_event.set()
                controller.stop()
                try:
                    icon.stop()
                except Exception:
                    pass

    # Fallback (and primary path on macOS): pystray main loop + native WKWebView / standalone window
    _macos_reopen_delegate: list[Any] = [None]
    if sys.platform == "darwin":
        try:
            import AppKit  # type: ignore
            import Foundation  # type: ignore

            _last_reopen_ts = [0.0]

            def _trigger_reopen() -> None:
                now = time.monotonic()
                if now - _last_reopen_ts[0] < 0.6:
                    return
                _last_reopen_ts[0] = now
                threading.Thread(
                    target=_show_native_or_fallback,
                    name="macos-reopen-ui",
                    daemon=True,
                ).start()

            class _VoPortReopenDelegate(Foundation.NSObject):
                def applicationShouldHandleReopen_hasVisibleWindows_(self, _app: Any, _flag: bool) -> bool:
                    _trigger_reopen()
                    return True

                def handleReopenAppleEvent_withReplyEvent_(self, _event: Any, _reply: Any) -> None:
                    _trigger_reopen()

            delegate = _VoPortReopenDelegate.alloc().init()
            _macos_reopen_delegate[0] = delegate
            ns_app = AppKit.NSApplication.sharedApplication()
            ns_app.setDelegate_(delegate)
            try:
                # kCoreEventClass ('aevt') = 0x61657674, kAEReopenApplication ('rapp') = 0x72617070
                Foundation.NSAppleEventManager.sharedAppleEventManager().setEventHandler_andSelector_forEventClass_andEventID_(
                    delegate,
                    "handleReopenAppleEvent:withReplyEvent:",
                    0x61657674,
                    0x72617070,
                )
            except Exception:
                pass
        except Exception:
            pass

    def _setup(active_icon: Any) -> None:
        active_icon.visible = True
        if sys.platform == "darwin":
            _apply_macos_template_icon(active_icon, online=ready_initial)
        _start_background_watchers(active_icon)
        if show_window_on_start:
            _show_native_or_fallback()

    try:
        icon.run(setup=_setup)
    finally:
        stop_event.set()
        uproc = ui_proc_ref[0]
        if uproc is not None and uproc.poll() is None:
            try:
                uproc.terminate()
            except Exception:
                pass
        controller.stop()
    return 0


def run_headless(controller: CompanionServerController, open_pair: bool = False) -> int:
    controller.quiet_qr = False
    controller.hide_console = False
    proc = controller.start()

    if open_pair:
        def _open_when_ready() -> None:
            if controller.wait_until_ready(timeout=12.0):
                controller.open_pair_page()

        threading.Thread(target=_open_when_ready, name="open-pair", daemon=True).start()

    def _handle_signal(_signum: int, _frame: Any) -> None:
        controller.stop()

    for _sig in (signal.SIGINT, getattr(signal, "SIGTERM", None)):
        if _sig is not None:
            try:
                signal.signal(_sig, _handle_signal)
            except (AttributeError, ValueError):
                pass

    print(
        f"[tray] Running in terminal mode (pystray unavailable or --no-tray). "
        f"Pair URL: {controller.pair_url}",
        flush=True,
    )
    try:
        return int(proc.wait())
    except KeyboardInterrupt:
        controller.stop()
        return 0
    finally:
        controller.stop()


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="VoPort Desktop Companion (macOS menu bar / Windows system tray)"
    )
    p.add_argument("--bind", default="0.0.0.0", help="HTTP/UDP bind address (default: 0.0.0.0)")
    p.add_argument(
        "--port",
        type=int,
        default=DEFAULT_HTTP_PORT,
        help=f"HTTP companion port (default: {DEFAULT_HTTP_PORT})",
    )
    p.add_argument(
        "--discover-port",
        type=int,
        default=DEFAULT_DISCOVER_PORT,
        help=f"UDP LAN discovery port (default: {DEFAULT_DISCOVER_PORT})",
    )
    p.add_argument(
        "--token",
        default=os.environ.get("VOPORT_TOKEN", "") or os.environ.get("AI_PASSPORT_TOKEN", ""),
        help="Explicit shared access token (overrides --auto-token)",
    )
    p.add_argument(
        "--no-auth",
        action="store_true",
        help="Disable default --auto-token authentication for trusted local networks",
    )
    p.add_argument(
        "--lightweight",
        "--no-asr",
        dest="lightweight",
        action="store_true",
        help="Start in lightweight mode without loading offline ASR models",
    )
    p.add_argument(
        "--asr",
        choices=["auto", "sensevoice", "whisper"],
        default="auto",
        help="Offline ASR engine when models are available (default: auto)",
    )
    p.add_argument("--hotwords", default=None, help="Optional custom hotwords.json path")
    p.add_argument(
        "--models-dir",
        default=None,
        help="Directory for offline ASR models (overrides VOPORT_MODELS_DIR)",
    )
    p.add_argument(
        "--mirror",
        choices=["auto", "github", "cn"],
        default="auto",
        help="Download mirror for offline ASR models (default: auto)",
    )
    p.add_argument(
        "--open-pair",
        action="store_true",
        help="Show the desktop pairing window immediately on startup",
    )
    p.add_argument(
        "--minimized",
        "--start-minimized",
        dest="minimized",
        action="store_true",
        help="Start quietly minimized in the system tray (used for OS auto-start)",
    )
    p.add_argument(
        "--no-tray",
        action="store_true",
        help="Run in terminal mode without creating a tray/menu-bar icon",
    )
    return p


def _dispatch_internal_server(argv: list[str]) -> int:
    """Internal entry point used by frozen PyInstaller builds to spawn mobile_server."""
    import mobile_server  # type: ignore[import-not-found]

    sys.argv = [sys.argv[0], *argv]
    mobile_server.main()
    return 0


def _dispatch_internal_ui_window(argv: list[str]) -> int:
    """Standalone native WKWebView window process used on macOS alongside the menu-bar icon."""
    port = DEFAULT_HTTP_PORT
    for i, tok in enumerate(argv):
        if tok == "--port" and i + 1 < len(argv):
            try:
                port = int(argv[i + 1])
            except ValueError:
                pass
    url = f"http://127.0.0.1:{port}/pair"
    try:
        import webview  # type: ignore[import-not-found]

        if sys.platform == "darwin":
            try:
                from AppKit import NSApplication, NSApplicationActivationPolicyRegular  # type: ignore

                app = NSApplication.sharedApplication()
                app.setActivationPolicy_(NSApplicationActivationPolicyRegular)
                app.activateIgnoringOtherApps_(True)
            except Exception:
                pass

        class _ConsoleWindowApi:
            def set_window_theme(self, mode: str = "dark") -> bool:
                if sys.platform != "darwin":
                    return False
                try:
                    from AppKit import NSApplication, NSAppearance  # type: ignore
                    from PyObjCTools import AppHelper  # type: ignore

                    target_name = "NSAppearanceNameDarkAqua" if str(mode).lower() == "dark" else "NSAppearanceNameAqua"

                    def _apply() -> None:
                        try:
                            app = NSApplication.sharedApplication()
                            appearance = NSAppearance.appearanceNamed_(target_name)
                            if appearance is not None:
                                app.setAppearance_(appearance)
                                for w in app.windows():
                                    w.setAppearance_(appearance)
                        except Exception:
                            pass

                    AppHelper.callAfter(_apply)
                    return True
                except Exception:
                    return False

        win_w, win_h = load_ui_window_size()
        win = webview.create_window(
            "VoPort AI",
            url=url,
            width=win_w,
            height=win_h,
            min_size=(MIN_UI_WIDTH, MIN_UI_HEIGHT),
            resizable=True,
            frameless=(sys.platform == "darwin"),
            easy_drag=False,
            js_api=_ConsoleWindowApi(),
        )

        def _on_resized(w: int, h: int) -> None:
            save_ui_window_size(w, h)

        try:
            win.events.resized += _on_resized
        except Exception:
            pass

        def _restore_mac_traffic_lights() -> None:
            if sys.platform != "darwin":
                return
            try:
                import AppKit  # type: ignore
                from PyObjCTools import AppHelper  # type: ignore

                def _unhide() -> None:
                    try:
                        for w in AppKit.NSApplication.sharedApplication().windows():
                            for btn_id in (
                                AppKit.NSWindowCloseButton,
                                AppKit.NSWindowMiniaturizeButton,
                                AppKit.NSWindowZoomButton,
                            ):
                                b = w.standardWindowButton_(btn_id)
                                if b is not None:
                                    b.setHidden_(False)
                    except Exception:
                        pass

                AppHelper.callAfter(_unhide)
            except Exception:
                pass

        webview.start(
            _restore_mac_traffic_lights,
            gui="cocoa" if sys.platform == "darwin" else None,
        )
        return 0
    except Exception:
        open_standalone_app_window(url)
        return 0


def _is_tray_process_alive() -> bool:
    try:
        if not TRAY_PID_FILE.is_file():
            return False
        pid = int(TRAY_PID_FILE.read_text(encoding="utf-8").strip())
        if pid <= 0 or pid == os.getpid():
            return False
        os.kill(pid, 0)
        return True
    except Exception:
        return False


def _register_tray_pid() -> None:
    try:
        TRAY_PID_FILE.parent.mkdir(parents=True, exist_ok=True)
        TRAY_PID_FILE.write_text(str(os.getpid()), encoding="utf-8")
    except Exception:
        pass

    def _cleanup() -> None:
        try:
            if TRAY_PID_FILE.is_file() and TRAY_PID_FILE.read_text(encoding="utf-8").strip() == str(os.getpid()):
                TRAY_PID_FILE.unlink()
        except Exception:
            pass

    import atexit

    atexit.register(_cleanup)


def main(argv: list[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    if raw_argv and raw_argv[0] == INTERNAL_SERVER_FLAG:
        return _dispatch_internal_server(raw_argv[1:])
    if raw_argv and raw_argv[0] == INTERNAL_UI_WINDOW_FLAG:
        return _dispatch_internal_ui_window(raw_argv[1:])

    args = build_arg_parser().parse_args(raw_argv)
    use_tray = not args.no_tray

    server_already_up = probe_health(args.port, timeout=0.6) is not None
    # Single-instance check: ALWAYS exit early if another tray UI process is alive
    # (regardless of whether the HTTP server has finished starting yet).
    if use_tray and _is_tray_process_alive():
        if not args.minimized:
            if not send_ui_wake(args.port, timeout=1.0):
                open_standalone_app_window(f"http://127.0.0.1:{args.port}/pair")
        return 0

    # Cross-process advisory lock / Win32 Named Mutex prevents duplicate tray icons during simultaneous launches
    _tray_lock_fh = None
    _win_mutex_handle = None
    if use_tray:
        if sys.platform == "win32":
            try:
                import ctypes
                kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
                _win_mutex_handle = kernel32.CreateMutexW(None, False, "Local\\VoPortTraySingleton")
                ERROR_ALREADY_EXISTS = 183
                if _win_mutex_handle and ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
                    kernel32.CloseHandle(_win_mutex_handle)
                    _win_mutex_handle = None
                    if not args.minimized:
                        if not send_ui_wake(args.port, timeout=1.0):
                            open_standalone_app_window(f"http://127.0.0.1:{args.port}/pair")
                    return 0
            except Exception:
                pass
        else:
            try:
                import fcntl
                _lock_path = Path.home() / ".voport" / "tray.lock"
                _lock_path.parent.mkdir(parents=True, exist_ok=True)
                _tray_lock_fh = open(_lock_path, "w")
                fcntl.flock(_tray_lock_fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                if not args.minimized:
                    send_ui_wake(args.port, timeout=1.0)
                return 0
            except ImportError:
                pass

    if use_tray:
        try:
            import pystray  # noqa: F401
        except ImportError:
            use_tray = False

    if use_tray:
        _register_tray_pid()

    controller = CompanionServerController(
        bind=args.bind,
        port=args.port,
        discover_port=args.discover_port,
        token=args.token,
        no_auth=args.no_auth,
        lightweight=args.lightweight,
        asr=args.asr,
        hotwords=args.hotwords,
        models_dir=Path(args.models_dir).expanduser() if args.models_dir else None,
        mirror=args.mirror,
        quiet_qr=use_tray,
        hide_console=use_tray,
        external_server=server_already_up,
    )
    if use_tray:
        return run_tray(
            controller,
            open_pair=args.open_pair,
            start_minimized=args.minimized,
        )
    return run_headless(controller, open_pair=args.open_pair)


if __name__ == "__main__":
    raise SystemExit(main())
