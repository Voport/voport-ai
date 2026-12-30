#!/usr/bin/env python3
"""GitHub Release update checker & self-updater for VoPort AI.

Supports:
- Rate-limit-free latest version discovery via ``/releases/latest`` redirect
  (with optional GitHub REST API enrichment for release notes).
- ``SHA256SUMS.txt`` parsing and mandatory SHA-256 verification before install.
- Windows silent user-scope self-update (``/VERYSILENT /NORESTART``).
- macOS DMG download + automatic ``/Applications/VoPort.app`` replacement (or
  graceful DMG Finder fallback when running from source / read-only dir).
- Desktop proxy download cache for mobile APK updates when direct GitHub access
  is slow on mobile networks.
"""
from __future__ import annotations

import hashlib
import http.client
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from version import APP_VERSION

GITHUB_REPO = os.environ.get("VOPORT_GITHUB_REPO", "Voport/voport-ai").strip() or "Voport/voport-ai"
RELEASES_LATEST_URL = f"https://github.com/{GITHUB_REPO}/releases/latest"
RELEASES_DOWNLOAD_BASE = f"https://github.com/{GITHUB_REPO}/releases/download"
RELEASES_API_BASE = f"https://api.github.com/repos/{GITHUB_REPO}/releases"

ASSET_MACOS = "VoPort-macOS.dmg"
ASSET_MACOS_INTEL = "VoPort-macOS-x64.dmg"
ASSET_WINDOWS = "VoPort-Windows-x64-Setup.exe"
ASSET_WINDOWS_ZIP = "VoPort-Windows-x64.zip"
ASSET_ANDROID = "VoPort-Android.apk"
ASSET_SHA256 = "SHA256SUMS.txt"

ALLOWED_PROXY_ASSETS = {ASSET_ANDROID, ASSET_MACOS, ASSET_MACOS_INTEL, ASSET_WINDOWS, ASSET_WINDOWS_ZIP}
UPDATE_CACHE_TTL_SEC = 300.0
UPDATE_CACHE_DIR = Path.home() / ".voport" / "updates"

_TAG_FROM_URL_RE = re.compile(r"/releases/tag/([^/?#]+)")
_SEMVER_RE = re.compile(r"(\d+)\.(\d+)(?:\.(\d+))?")
_SHA_LINE_RE = re.compile(r"^([0-9a-fA-F]{64})\s+\*?(.+?)\s*$")

_cache_lock = threading.Lock()
_cached_check: dict[str, Any] | None = None
_cached_check_at: float = 0.0

_apply_lock = threading.Lock()
_apply_state: dict[str, Any] = {
    "status": "idle",  # idle | downloading | verifying | installing | ready | error
    "progress": 0,
    "target_version": "",
    "message": "",
    "error": "",
    "updated_at": 0.0,
}


def parse_semver(version_str: str) -> tuple[int, int, int]:
    """Parse ``v1.4.0`` or ``1.3.50`` into a 3-tuple of ints."""
    m = _SEMVER_RE.search(str(version_str or "").strip())
    if not m:
        return (0, 0, 0)
    return (int(m.group(1)), int(m.group(2)), int(m.group(3) or 0))


def is_newer_version(latest: str, current: str) -> bool:
    return parse_semver(latest) > parse_semver(current)


def parse_sha256sums(text: str) -> dict[str, str]:
    """Parse standard ``sha256sum`` output into ``{filename: lowercase_hex}``."""
    out: dict[str, str] = {}
    for line in (text or "").splitlines():
        m = _SHA_LINE_RE.match(line.strip())
        if m:
            digest = m.group(1).lower()
            name = Path(m.group(2).strip()).name
            out[name] = digest
    return out


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(256 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest().lower()


def _http_headers(accept: str = "*/*") -> dict[str, str]:
    return {
        "User-Agent": f"VoPort/{APP_VERSION}",
        "Accept": accept,
    }


def _resolve_latest_tag(timeout: float = 10.0) -> tuple[str, str]:
    """Resolve the latest GitHub Release tag without consuming REST API quota.

    Returns ``(tag_name, html_url)`` e.g. ``("v1.4.0", "https://github.com/.../releases/tag/v1.4.0")``.
    """
    req = urllib.request.Request(RELEASES_LATEST_URL, headers=_http_headers("text/html"))
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        final_url = resp.geturl() or RELEASES_LATEST_URL
    m = _TAG_FROM_URL_RE.search(final_url)
    if not m:
        raise RuntimeError(f"Could not determine latest release tag from {final_url}")
    tag = m.group(1).strip()
    return tag, final_url


def _fetch_release_notes(tag: str, timeout: float = 6.0) -> tuple[str, str]:
    """Best-effort fetch of release notes & published_at via GitHub REST API."""
    url = f"{RELEASES_API_BASE}/tags/{tag}"
    req = urllib.request.Request(url, headers=_http_headers("application/vnd.github+json"))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        body = str(data.get("body") or "").strip()
        published_at = str(data.get("published_at") or "").strip()
        return body[:1800], published_at
    except Exception:
        return "", ""


def _fetch_sha256sums(tag: str, timeout: float = 8.0) -> dict[str, str]:
    url = f"{RELEASES_DOWNLOAD_BASE}/{tag}/{ASSET_SHA256}"
    req = urllib.request.Request(url, headers=_http_headers("text/plain"))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read(256 * 1024).decode("utf-8", errors="replace")
        return parse_sha256sums(raw)
    except Exception:
        return {}


def current_platform_asset() -> str:
    if sys.platform == "darwin":
        machine = platform.machine()
        if machine == "x86_64":
            # Rosetta reports x86_64 even on Apple Silicon.
            translated = subprocess.run(
                ["/usr/sbin/sysctl", "-in", "sysctl.proc_translated"],
                capture_output=True, text=True, check=True,
            )
            return ASSET_MACOS if translated.stdout.strip() == "1" else ASSET_MACOS_INTEL
        return ASSET_MACOS if machine == "arm64" else ""
    if sys.platform == "win32":
        return ASSET_WINDOWS
    return ""


def get_apply_state() -> dict[str, Any]:
    with _apply_lock:
        return dict(_apply_state)


def _set_apply_state(**kwargs: Any) -> None:
    with _apply_lock:
        _apply_state.update(kwargs)
        _apply_state["updated_at"] = time.time()


def check_for_updates(
    *,
    force: bool = False,
    current_version: str = APP_VERSION,
    timeout: float = 10.0,
) -> dict[str, Any]:
    """Check GitHub Releases for a newer VoPort version (cached for 5 min)."""
    global _cached_check, _cached_check_at
    now = time.time()
    with _cache_lock:
        if (
            not force
            and _cached_check is not None
            and (now - _cached_check_at) < UPDATE_CACHE_TTL_SEC
            and _cached_check.get("current_version") == current_version
        ):
            res = dict(_cached_check)
            res["apply_state"] = get_apply_state()
            return res

    try:
        tag, release_url = _resolve_latest_tag(timeout=timeout)
        latest_ver = tag.lstrip("vV")
        notes, published_at = _fetch_release_notes(tag, timeout=min(timeout, 6.0))
        checksums = _fetch_sha256sums(tag, timeout=min(timeout, 8.0))
        assets = {
            name: {
                "name": name,
                "url": f"{RELEASES_DOWNLOAD_BASE}/{tag}/{name}",
                "sha256": checksums.get(name, ""),
            }
            for name in (ASSET_MACOS, ASSET_MACOS_INTEL, ASSET_WINDOWS, ASSET_WINDOWS_ZIP, ASSET_ANDROID)
        }
        plat_asset = current_platform_asset()
        result: dict[str, Any] = {
            "ok": True,
            "repo": GITHUB_REPO,
            "current_version": current_version,
            "latest_tag": tag,
            "latest_version": latest_ver,
            "has_update": is_newer_version(latest_ver, current_version),
            "release_url": release_url,
            "published_at": published_at,
            "notes": notes,
            "platform_asset": plat_asset,
            "assets": assets,
            "checked_at": now,
            "apply_state": get_apply_state(),
        }
        with _cache_lock:
            _cached_check = dict(result)
            _cached_check_at = now
        return result
    except Exception as exc:
        return {
            "ok": False,
            "repo": GITHUB_REPO,
            "current_version": current_version,
            "has_update": False,
            "release_url": RELEASES_LATEST_URL,
            "error": str(exc),
            "checked_at": now,
            "apply_state": get_apply_state(),
        }


def download_verified_asset(
    tag: str,
    asset_name: str,
    *,
    expected_sha256: str = "",
    dest_dir: Path | None = None,
    progress_cb=None,
    timeout: float = 60.0,
    max_attempts: int = 3,
    retry_delay: float = 0.5,
) -> Path:
    """Download a GitHub Release asset atomically and verify length + SHA-256 with retries."""
    if asset_name not in ALLOWED_PROXY_ASSETS:
        raise ValueError(f"Unsupported asset: {asset_name}")
    clean_tag = str(tag or "").strip()
    if not clean_tag or "/" in clean_tag or "\\" in clean_tag or ".." in clean_tag:
        raise ValueError(f"Invalid release tag: {tag}")

    target_dir = (dest_dir or (UPDATE_CACHE_DIR / clean_tag)).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)
    final_path = target_dir / asset_name

    exp = (expected_sha256 or "").strip().lower()
    if not exp:
        checksums = _fetch_sha256sums(clean_tag, timeout=8.0)
        exp = checksums.get(asset_name, "")
    if not exp or len(exp) != 64:
        raise ValueError(f"Missing official SHA-256 checksum for {asset_name}; refusing unverified download")

    if not re.fullmatch(r"[0-9a-f]{64}", exp):
        raise ValueError(f"Missing or invalid SHA-256 for {asset_name}")

    if final_path.is_file() and final_path.stat().st_size > 1024:
        if sha256_file(final_path) == exp:
            if progress_cb:
                progress_cb(100)
            return final_path

    url = f"{RELEASES_DOWNLOAD_BASE}/{clean_tag}/{asset_name}"
    attempts = max(1, int(max_attempts))
    last_err: Exception | None = None

    for attempt in range(1, attempts + 1):
        req = urllib.request.Request(url, headers=_http_headers())
        tmp_path = target_dir / f".{asset_name}.{os.getpid()}.part"
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                total = int(resp.headers.get("Content-Length") or 0)
                downloaded = 0
                h = hashlib.sha256()
                with tmp_path.open("wb") as out:
                    while True:
                        chunk = resp.read(256 * 1024)
                        if not chunk:
                            break
                        out.write(chunk)
                        h.update(chunk)
                        downloaded += len(chunk)
                        if progress_cb and total > 0:
                            pct = min(99, int(downloaded * 100 / total))
                            progress_cb(pct)
            if total > 0 and downloaded != total:
                raise OSError(
                    f"Incomplete download for {asset_name}: received {downloaded} of {total} bytes"
                )
            actual_sha = h.hexdigest().lower()
            if actual_sha != exp:
                if total == 0 and attempt < attempts:
                    raise OSError(
                        f"Incomplete or mismatched stream for {asset_name}: "
                        f"expected {exp[:12]}, got {actual_sha[:12]}"
                    )
                raise ValueError(
                    f"SHA-256 mismatch for {asset_name}: expected {exp[:12]}, got {actual_sha[:12]}"
                )
            os.replace(tmp_path, final_path)
            if progress_cb:
                progress_cb(100)
            return final_path
        except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError) as exc:
            last_err = exc
            try:
                if tmp_path.exists():
                    tmp_path.unlink()
            except OSError:
                pass
            if attempt < attempts:
                if retry_delay > 0:
                    time.sleep(min(3.0, retry_delay * attempt))
                continue
            raise OSError(f"{exc} (after {attempts} attempts)") from exc
        except Exception:
            try:
                if tmp_path.exists():
                    tmp_path.unlink()
            except OSError:
                pass
            raise

    assert last_err is not None
    raise last_err


def _install_windows_exe(exe_path: Path) -> str:
    flags = 0
    if sys.platform == "win32":
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen(
        [str(exe_path), "/VERYSILENT", "/NORESTART"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=flags,
        close_fds=True,
    )
    return "installing_silent"


def _install_macos_dmg(dmg_path: Path) -> str:
    target_app = Path("/Applications/VoPort.app")
    is_frozen_app = bool(getattr(sys, "frozen", False))
    can_replace = is_frozen_app and (
        (target_app.exists() and os.access(target_app, os.W_OK))
        or (not target_app.exists() and os.access(target_app.parent, os.W_OK))
    )
    if not can_replace:
        subprocess.Popen(
            ["open", str(dmg_path)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return "opened_dmg"

    script = f"""#!/bin/sh
set -e
LOG="$HOME/.voport/update.log"
mkdir -p "$HOME/.voport"
exec >"$LOG" 2>&1
echo "[updater] Starting macOS update at $(date)"
sleep 1.2
MNT=$(mktemp -d /tmp/voport-mnt.XXXXXX)
cleanup() {{
  hdiutil detach -force -quiet "$MNT" 2>/dev/null || true
  rmdir "$MNT" 2>/dev/null || true
}}
trap cleanup EXIT
hdiutil attach -nobrowse -quiet -mountpoint "$MNT" "{dmg_path}"
if [ ! -d "$MNT/VoPort.app" ]; then
  echo "[updater] VoPort.app not found inside DMG"
  exit 1
fi
rm -rf "/Applications/VoPort.app.new"
ditto "$MNT/VoPort.app" "/Applications/VoPort.app.new"
xattr -dr com.apple.quarantine "/Applications/VoPort.app.new" 2>/dev/null || true
# Stop the old VoPort.app processes so tray.lock & HTTP port are released before relaunch
pkill -TERM -f "/Applications/VoPort.app/Contents/MacOS/VoPort" 2>/dev/null || true
for _ in 1 2 3 4 5 6 7 8 9 10; do
  if ! pgrep -f "/Applications/VoPort.app/Contents/MacOS/VoPort" >/dev/null 2>&1; then
    break
  fi
  sleep 0.3
done
pkill -KILL -f "/Applications/VoPort.app/Contents/MacOS/VoPort" 2>/dev/null || true
sleep 0.4
rm -rf "/Applications/VoPort.app"
mv "/Applications/VoPort.app.new" "/Applications/VoPort.app"
cleanup
trap - EXIT
open -n "/Applications/VoPort.app"
echo "[updater] Relaunched /Applications/VoPort.app successfully"
"""
    script_dir = Path.home() / ".voport"
    script_dir.mkdir(parents=True, exist_ok=True)
    fd, raw_script_path = tempfile.mkstemp(prefix="voport_apply_update_", suffix=".sh", dir=str(script_dir))
    script_path = Path(raw_script_path)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(script)
    os.chmod(script_path, 0o700)
    subprocess.Popen(
        ["/bin/sh", str(script_path)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    return "replacing_app"


def start_desktop_update_async(*, force_check: bool = True) -> dict[str, Any]:
    """Start background download + SHA-256 verification + OS installer launch."""
    with _apply_lock:
        if _apply_state["status"] in ("downloading", "verifying", "installing"):
            return {"ok": True, "already_running": True, "apply_state": dict(_apply_state)}
        _apply_state.update({
            "status": "downloading",
            "progress": 2,
            "message": "正在获取最新版本信息…",
            "error": "",
            "updated_at": time.time(),
        })

    def _worker() -> None:
        try:
            info = check_for_updates(force=force_check)
            if not info.get("ok"):
                raise RuntimeError(info.get("error") or "无法连接 GitHub Releases")
            asset_name = current_platform_asset()
            if not asset_name:
                raise RuntimeError(f"当前平台（{sys.platform}）暂不支持一键安装，请前往 GitHub Release 手动下载")
            tag = str(info["latest_tag"])
            asset_info = (info.get("assets") or {}).get(asset_name) or {}
            expected_sha = str(asset_info.get("sha256") or "")
            _set_apply_state(
                status="downloading",
                progress=5,
                target_version=str(info.get("latest_version") or tag),
                message="正在下载更新…",
            )
            file_path = download_verified_asset(
                tag,
                asset_name,
                expected_sha256=expected_sha,
                progress_cb=lambda pct: _set_apply_state(
                    status="verifying" if pct >= 100 else "downloading",
                    progress=pct,
                    message="正在校验安装包…" if pct >= 100 else "正在下载更新…",
                ),
            )
            _set_apply_state(status="installing", progress=100, message="正在安装更新…")
            if sys.platform == "win32":
                _install_windows_exe(file_path)
                _set_apply_state(status="ready", progress=100, message="正在安装并重启，请稍候…")
            elif sys.platform == "darwin":
                action = _install_macos_dmg(file_path)
                msg = (
                    "正在安装并重启，请稍候…"
                    if action == "replacing_app"
                    else "已打开安装包，请拖入“应用程序”完成更新"
                )
                _set_apply_state(status="ready", progress=100, message=msg)
            else:
                _set_apply_state(status="ready", progress=100, message="更新包已下载完成")
        except Exception as exc:
            _set_apply_state(status="error", error=str(exc), message=f"升级失败：{exc}")

    t = threading.Thread(target=_worker, name="voport-updater", daemon=True)
    t.start()
    return {"ok": True, "started": True, "apply_state": get_apply_state()}
