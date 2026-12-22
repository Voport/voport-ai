#!/usr/bin/env python3
"""Cross-platform offline ASR model manager and atomic downloader for VoPort.

Manages:
  - SenseVoiceSmall int8 (`sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/model.int8.onnx` + `tokens.txt`)
  - Silero VAD (`silero_vad.onnx`)

Zero external pip dependencies (uses Python standard library only).
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass, field
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tarfile
import tempfile
import urllib.error
import urllib.request
from typing import Any, Callable, Sequence

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MODELS_DIR = ROOT / "models"

SENSE_VOICE_DIR_NAME = "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17"
SENSE_VOICE_REQUIRED_FILES: tuple[str, ...] = ("model.int8.onnx", "tokens.txt")
SILERO_VAD_FILENAME = "silero_vad.onnx"

VALID_MIRRORS: tuple[str, ...] = ("auto", "github", "cn")

GITHUB_RELEASE_BASE = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models"
)
GITHUB_SENSEVOICE_TARBALL = f"{GITHUB_RELEASE_BASE}/{SENSE_VOICE_DIR_NAME}.tar.bz2"
GITHUB_VAD_URL = f"{GITHUB_RELEASE_BASE}/{SILERO_VAD_FILENAME}"

GH_PROXY_PREFIX = "https://gh-proxy.com/"

MODELSCOPE_SENSEVOICE_BASE = (
    f"https://modelscope.cn/models/mariolux/{SENSE_VOICE_DIR_NAME}/resolve/master"
)
HF_MIRROR_SENSEVOICE_BASE = (
    f"https://hf-mirror.com/csukuangfj/{SENSE_VOICE_DIR_NAME}/resolve/main"
)

MODELSCOPE_VAD_URL = (
    f"https://modelscope.cn/models/manyeyes/silero-vad-onnx/resolve/master/{SILERO_VAD_FILENAME}"
)
HF_MIRROR_VAD_URL = (
    f"https://hf-mirror.com/csukuangfj/sherpa-onnx-vad/resolve/main/{SILERO_VAD_FILENAME}"
)

USER_AGENT = "VoPort-ModelDownloader/1.0"
DOWNLOAD_CHUNK_BYTES = 65536


class ModelDownloadError(RuntimeError):
    """Raised when downloading, extracting, or verifying an offline ASR model fails."""


@dataclass(frozen=True)
class DownloadSource:
    """Describes one download candidate for a model (tarball, single file, or file map)."""

    name: str
    kind: str  # "tarball" | "file" | "files"
    url: str = ""
    files: dict[str, str] = field(default_factory=dict)
    sha256: str | None = None


def resolve_models_dir(models_dir: str | os.PathLike[str] | None = None) -> Path:
    """Resolve the models directory, honoring explicit argument then VOPORT_MODELS_DIR."""
    if models_dir is not None:
        return Path(models_dir).expanduser().resolve()
    env_dir = (
        (os.environ.get("VOPORT_MODELS_DIR") or "").strip()
        or (os.environ.get("AI_PASSPORT_MODELS_DIR") or "").strip()
    )
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    return DEFAULT_MODELS_DIR.resolve()


def _is_nonempty_file(path: Path) -> bool:
    try:
        return path.is_file() and path.stat().st_size > 0
    except OSError:
        return False


def check_models_status(models_dir: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    """Inspect local offline ASR model files and return readiness status."""
    base = resolve_models_dir(models_dir)
    sv_dir = base / SENSE_VOICE_DIR_NAME
    sv_model = sv_dir / "model.int8.onnx"
    sv_tokens = sv_dir / "tokens.txt"
    vad_file = base / SILERO_VAD_FILENAME

    missing: list[str] = []
    total_bytes = 0

    if _is_nonempty_file(sv_model):
        total_bytes += sv_model.stat().st_size
    else:
        missing.append(f"{SENSE_VOICE_DIR_NAME}/model.int8.onnx")

    if _is_nonempty_file(sv_tokens):
        total_bytes += sv_tokens.stat().st_size
    else:
        missing.append(f"{SENSE_VOICE_DIR_NAME}/tokens.txt")

    sensevoice_ready = _is_nonempty_file(sv_model) and _is_nonempty_file(sv_tokens)

    if _is_nonempty_file(vad_file):
        total_bytes += vad_file.stat().st_size
        vad_ready = True
    else:
        missing.append(SILERO_VAD_FILENAME)
        vad_ready = False

    return {
        "ready": sensevoice_ready and vad_ready,
        "sensevoice_ready": sensevoice_ready,
        "vad_ready": vad_ready,
        "missing": missing,
        "models_dir": str(base),
        "total_mb": round(total_bytes / (1024.0 * 1024.0), 2),
    }


def resolve_model_sources(model_key: str, mirror: str = "auto") -> list[DownloadSource]:
    """Return ordered download candidate sources for *model_key* ('sensevoice' or 'vad')."""
    mirror_norm = (mirror or "auto").strip().lower()
    if mirror_norm not in VALID_MIRRORS:
        raise ValueError(f"Unsupported mirror '{mirror}'. Expected one of: {', '.join(VALID_MIRRORS)}")

    effective_mirror = mirror_norm
    if mirror_norm == "auto":
        env_mirror = (
            (os.environ.get("VOPORT_MIRROR") or "").strip().lower()
            or (os.environ.get("AI_PASSPORT_MIRROR") or "").strip().lower()
        )
        if env_mirror in ("github", "cn"):
            effective_mirror = env_mirror

    if model_key == "sensevoice":
        custom = (
            (os.environ.get("VOPORT_SENSEVOICE_URL") or "").strip()
            or (os.environ.get("AI_PASSPORT_SENSEVOICE_URL") or "").strip()
        )
        if custom:
            return [DownloadSource(name="custom", kind="tarball", url=custom)]

        github_sources = [
            DownloadSource(
                name="github",
                kind="tarball",
                url=GITHUB_SENSEVOICE_TARBALL,
            )
        ]
        cn_sources = [
            DownloadSource(
                name="cn-modelscope",
                kind="files",
                url=MODELSCOPE_SENSEVOICE_BASE,
                files={
                    fname: f"{MODELSCOPE_SENSEVOICE_BASE}/{fname}"
                    for fname in SENSE_VOICE_REQUIRED_FILES
                },
            ),
            DownloadSource(
                name="cn-hf-mirror",
                kind="files",
                url=HF_MIRROR_SENSEVOICE_BASE,
                files={
                    fname: f"{HF_MIRROR_SENSEVOICE_BASE}/{fname}"
                    for fname in SENSE_VOICE_REQUIRED_FILES
                },
            ),
            DownloadSource(
                name="cn-ghproxy",
                kind="tarball",
                url=f"{GH_PROXY_PREFIX}{GITHUB_SENSEVOICE_TARBALL}",
            ),
        ]
    elif model_key == "vad":
        custom = (
            (os.environ.get("VOPORT_VAD_URL") or "").strip()
            or (os.environ.get("AI_PASSPORT_VAD_URL") or "").strip()
        )
        if custom:
            return [DownloadSource(name="custom", kind="file", url=custom)]

        github_sources = [
            DownloadSource(
                name="github",
                kind="file",
                url=GITHUB_VAD_URL,
            )
        ]
        cn_sources = [
            DownloadSource(
                name="cn-modelscope",
                kind="file",
                url=MODELSCOPE_VAD_URL,
            ),
            DownloadSource(
                name="cn-hf-mirror",
                kind="file",
                url=HF_MIRROR_VAD_URL,
            ),
            DownloadSource(
                name="cn-ghproxy",
                kind="file",
                url=f"{GH_PROXY_PREFIX}{GITHUB_VAD_URL}",
            ),
        ]
    else:
        raise ValueError(f"Unknown model key: {model_key}")

    if effective_mirror == "github":
        return github_sources
    if effective_mirror == "cn":
        return cn_sources
    # mirror == "auto": prefer official GitHub release, auto-fallback to China mirrors.
    return github_sources + cn_sources


def resolve_model_urls(model_key: str, mirror: str = "auto") -> list[str]:
    """Return ordered primary URLs for *model_key* under *mirror*."""
    return [src.url for src in resolve_model_sources(model_key, mirror=mirror) if src.url]


def sha256_file(path: str | os.PathLike[str]) -> str:
    """Compute SHA-256 hex digest of a file using streaming reads."""
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(DOWNLOAD_CHUNK_BYTES)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _emit_progress(
    progress_cb: Callable[[dict[str, Any]], None] | None,
    *,
    model: str,
    stage: str,
    message: str = "",
    url: str = "",
    downloaded_bytes: int = 0,
    total_bytes: int = 0,
) -> None:
    if progress_cb is None:
        return
    pct = (
        round((downloaded_bytes / total_bytes) * 100.0, 1)
        if total_bytes > 0
        else (100.0 if stage in ("done", "skipped") else None)
    )
    progress_cb(
        {
            "model": model,
            "stage": stage,
            "message": message,
            "url": url,
            "downloaded_bytes": downloaded_bytes,
            "total_bytes": total_bytes,
            "percent": pct,
        }
    )


def _download_url_to_file(
    url: str,
    dest_path: Path,
    *,
    model_key: str,
    timeout: float = 60.0,
    opener: Callable[..., Any] | None = None,
    progress_cb: Callable[[dict[str, Any]], None] | None = None,
    expected_sha256: str | None = None,
) -> str:
    """Stream *url* into *dest_path*, verifying completeness and optional SHA-256."""
    open_fn = opener or urllib.request.urlopen
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    digest = hashlib.sha256()
    downloaded = 0
    total_bytes = 0

    try:
        with open_fn(req, timeout=timeout) as resp:
            headers = getattr(resp, "headers", None)
            if headers is not None:
                raw_len = headers.get("Content-Length")
                if raw_len and str(raw_len).isdigit():
                    total_bytes = int(raw_len)

            _emit_progress(
                progress_cb,
                model=model_key,
                stage="downloading",
                message=f"Downloading {dest_path.name}",
                url=url,
                downloaded_bytes=0,
                total_bytes=total_bytes,
            )

            with open(dest_path, "wb") as out:
                while True:
                    chunk = resp.read(DOWNLOAD_CHUNK_BYTES)
                    if not chunk:
                        break
                    out.write(chunk)
                    digest.update(chunk)
                    downloaded += len(chunk)
                    _emit_progress(
                        progress_cb,
                        model=model_key,
                        stage="downloading",
                        message=f"Downloading {dest_path.name}",
                        url=url,
                        downloaded_bytes=downloaded,
                        total_bytes=total_bytes,
                    )

        if downloaded <= 0:
            raise ModelDownloadError(f"Downloaded file is empty: {url}")
        if total_bytes > 0 and downloaded != total_bytes:
            raise ModelDownloadError(
                f"Incomplete download for {url}: expected {total_bytes} bytes, got {downloaded}"
            )

        actual_sha256 = digest.hexdigest()
        if expected_sha256 and actual_sha256.lower() != expected_sha256.lower():
            raise ModelDownloadError(
                f"SHA-256 mismatch for {dest_path.name}: expected {expected_sha256}, got {actual_sha256}"
            )
        return actual_sha256
    except Exception:
        try:
            if dest_path.exists():
                dest_path.unlink()
        except OSError:
            pass
        raise


def safe_extract_tarball(
    archive_path: str | os.PathLike[str],
    extract_dir: str | os.PathLike[str],
    required_files: Sequence[str] = SENSE_VOICE_REQUIRED_FILES,
    expected_root_name: str = SENSE_VOICE_DIR_NAME,
) -> Path:
    """Safely extract a tar archive (blocking path traversal/symlinks) and verify files.

    Returns the extracted directory containing all *required_files*.
    """
    archive_path = Path(archive_path)
    dest_root = Path(extract_dir).resolve()
    dest_root.mkdir(parents=True, exist_ok=True)

    with tarfile.open(archive_path, mode="r:*") as tf:
        members = tf.getmembers()
        for member in members:
            name = member.name.replace("\\", "/")
            if not name or name in (".", "./"):
                continue
            if name.startswith("/") or ".." in Path(name).parts:
                raise ModelDownloadError(f"Unsafe archive path rejected: {member.name}")
            if member.issym() or member.islnk() or member.isdev():
                raise ModelDownloadError(f"Unsafe archive entry type rejected: {member.name}")

            target = (dest_root / name).resolve()
            try:
                target.relative_to(dest_root)
            except ValueError as exc:
                raise ModelDownloadError(f"Archive path escapes target dir: {member.name}") from exc

            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
            elif member.isfile():
                target.parent.mkdir(parents=True, exist_ok=True)
                src_fh = tf.extractfile(member)
                if src_fh is None:
                    raise ModelDownloadError(f"Unable to read archive member: {member.name}")
                with src_fh, open(target, "wb") as dst_fh:
                    shutil.copyfileobj(src_fh, dst_fh, length=DOWNLOAD_CHUNK_BYTES)

    # Locate the model root directory inside extract_dir.
    candidates: list[Path] = []
    preferred = dest_root / expected_root_name
    if preferred.is_dir():
        candidates.append(preferred)
    candidates.append(dest_root)
    for child in sorted(dest_root.iterdir()):
        if child.is_dir() and child not in candidates:
            candidates.append(child)

    for cand in candidates:
        if all(_is_nonempty_file(cand / req) for req in required_files):
            return cand

    missing = [
        req
        for req in required_files
        if not any(_is_nonempty_file(cand / req) for cand in candidates)
    ]
    raise ModelDownloadError(
        f"Extracted archive is missing required non-empty files: {', '.join(missing)}"
    )


def _atomic_replace_dir(staged_dir: Path, target_dir: Path) -> None:
    """Atomically move *staged_dir* into *target_dir* (both on the same filesystem)."""
    target_dir.parent.mkdir(parents=True, exist_ok=True)
    if not target_dir.exists():
        os.replace(staged_dir, target_dir)
        return

    backup_dir = Path(
        tempfile.mkdtemp(prefix=f".bak-{target_dir.name}-", dir=str(target_dir.parent))
    )
    # Remove the empty temp dir so os.replace can rename target_dir onto backup_dir.
    backup_dir.rmdir()
    os.replace(target_dir, backup_dir)
    try:
        os.replace(staged_dir, target_dir)
    except Exception:
        # Roll back previous directory on failure.
        if not target_dir.exists() and backup_dir.exists():
            os.replace(backup_dir, target_dir)
        raise
    else:
        shutil.rmtree(backup_dir, ignore_errors=True)


def _install_sensevoice(
    models_dir: Path,
    sources: Sequence[DownloadSource],
    *,
    timeout: float,
    opener: Callable[..., Any] | None,
    progress_cb: Callable[[dict[str, Any]], None] | None,
) -> None:
    target_dir = models_dir / SENSE_VOICE_DIR_NAME
    errors: list[str] = []

    for source in sources:
        tmp_work = Path(tempfile.mkdtemp(prefix=".tmp-sensevoice-", dir=str(models_dir)))
        try:
            if source.kind == "tarball":
                archive_path = tmp_work / f"{SENSE_VOICE_DIR_NAME}.tar.bz2"
                _download_url_to_file(
                    source.url,
                    archive_path,
                    model_key="sensevoice",
                    timeout=timeout,
                    opener=opener,
                    progress_cb=progress_cb,
                    expected_sha256=source.sha256,
                )
                _emit_progress(
                    progress_cb,
                    model="sensevoice",
                    stage="extracting",
                    message="Extracting SenseVoice archive",
                    url=source.url,
                )
                extract_root = tmp_work / "extracted"
                verified_dir = safe_extract_tarball(
                    archive_path,
                    extract_root,
                    required_files=SENSE_VOICE_REQUIRED_FILES,
                    expected_root_name=SENSE_VOICE_DIR_NAME,
                )
                staged_dir = tmp_work / "staged"
                if verified_dir == extract_root:
                    os.replace(extract_root, staged_dir)
                else:
                    os.replace(verified_dir, staged_dir)
            elif source.kind == "files":
                staged_dir = tmp_work / "staged"
                staged_dir.mkdir(parents=True, exist_ok=True)
                for rel_name, file_url in source.files.items():
                    dst = staged_dir / rel_name
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    _download_url_to_file(
                        file_url,
                        dst,
                        model_key="sensevoice",
                        timeout=timeout,
                        opener=opener,
                        progress_cb=progress_cb,
                    )
                _emit_progress(
                    progress_cb,
                    model="sensevoice",
                    stage="verifying",
                    message="Verifying SenseVoice files",
                    url=source.url,
                )
                for req in SENSE_VOICE_REQUIRED_FILES:
                    if not _is_nonempty_file(staged_dir / req):
                        raise ModelDownloadError(f"Missing or empty SenseVoice file: {req}")
            else:
                raise ModelDownloadError(f"Unsupported source kind: {source.kind}")

            _atomic_replace_dir(staged_dir, target_dir)
            _emit_progress(
                progress_cb,
                model="sensevoice",
                stage="done",
                message=f"SenseVoice ready ({source.name})",
                url=source.url,
            )
            return
        except Exception as exc:
            errors.append(f"{source.name}: {exc}")
            _emit_progress(
                progress_cb,
                model="sensevoice",
                stage="error",
                message=f"Source {source.name} failed: {exc}",
                url=source.url,
            )
        finally:
            shutil.rmtree(tmp_work, ignore_errors=True)

    raise ModelDownloadError(
        "Failed to download SenseVoice model from all mirrors: " + " | ".join(errors)
    )


def _install_vad(
    models_dir: Path,
    sources: Sequence[DownloadSource],
    *,
    timeout: float,
    opener: Callable[..., Any] | None,
    progress_cb: Callable[[dict[str, Any]], None] | None,
) -> None:
    target_file = models_dir / SILERO_VAD_FILENAME
    errors: list[str] = []

    for source in sources:
        tmp_work = Path(tempfile.mkdtemp(prefix=".tmp-vad-", dir=str(models_dir)))
        try:
            staged_file = tmp_work / SILERO_VAD_FILENAME
            _download_url_to_file(
                source.url,
                staged_file,
                model_key="vad",
                timeout=timeout,
                opener=opener,
                progress_cb=progress_cb,
                expected_sha256=source.sha256,
            )
            _emit_progress(
                progress_cb,
                model="vad",
                stage="verifying",
                message="Verifying Silero VAD model",
                url=source.url,
            )
            if not _is_nonempty_file(staged_file):
                raise ModelDownloadError("Downloaded Silero VAD model is empty")

            os.replace(staged_file, target_file)
            _emit_progress(
                progress_cb,
                model="vad",
                stage="done",
                message=f"Silero VAD ready ({source.name})",
                url=source.url,
            )
            return
        except Exception as exc:
            errors.append(f"{source.name}: {exc}")
            _emit_progress(
                progress_cb,
                model="vad",
                stage="error",
                message=f"Source {source.name} failed: {exc}",
                url=source.url,
            )
        finally:
            shutil.rmtree(tmp_work, ignore_errors=True)

    raise ModelDownloadError(
        "Failed to download Silero VAD model from all mirrors: " + " | ".join(errors)
    )


def ensure_models(
    models_dir: str | os.PathLike[str] | None = None,
    mirror: str = "auto",
    progress_cb: Callable[[dict[str, Any]], None] | None = None,
    *,
    force: bool = False,
    timeout: float = 60.0,
    opener: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Ensure SenseVoiceSmall int8 and Silero VAD models exist in *models_dir*.

    Downloads missing models atomically via temp staging directories so partial
    or corrupted files are never left in place. Returns ``check_models_status()``.
    """
    # Validate mirror eagerly even if models are already present.
    sv_sources = resolve_model_sources("sensevoice", mirror=mirror)
    vad_sources = resolve_model_sources("vad", mirror=mirror)

    base = resolve_models_dir(models_dir)
    base.mkdir(parents=True, exist_ok=True)
    status = check_models_status(base)

    if force or not status["sensevoice_ready"]:
        _install_sensevoice(
            base,
            sv_sources,
            timeout=timeout,
            opener=opener,
            progress_cb=progress_cb,
        )
    else:
        _emit_progress(
            progress_cb,
            model="sensevoice",
            stage="skipped",
            message="SenseVoice already installed",
        )

    if force or not status["vad_ready"]:
        _install_vad(
            base,
            vad_sources,
            timeout=timeout,
            opener=opener,
            progress_cb=progress_cb,
        )
    else:
        _emit_progress(
            progress_cb,
            model="vad",
            stage="skipped",
            message="Silero VAD already installed",
        )

    return check_models_status(base)


def _cli_progress_printer() -> Callable[[dict[str, Any]], None]:
    last_pct: dict[str, int] = {}

    def _cb(event: dict[str, Any]) -> None:
        model = event.get("model", "model")
        stage = event.get("stage", "")
        msg = event.get("message", "")
        pct = event.get("percent")
        if stage == "downloading" and pct is not None:
            bucket = int(pct // 10) * 10
            if last_pct.get(model) == bucket and pct < 100.0:
                return
            last_pct[model] = bucket
            dl_mb = event.get("downloaded_bytes", 0) / (1024.0 * 1024.0)
            tot_mb = event.get("total_bytes", 0) / (1024.0 * 1024.0)
            print(
                f"[models] {model}: {pct:5.1f}% ({dl_mb:.1f}/{tot_mb:.1f} MB)",
                file=sys.stderr,
                flush=True,
            )
        else:
            print(f"[models] {model} [{stage}]: {msg}", file=sys.stderr, flush=True)

    return _cb


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Check or download VoPort offline ASR models (SenseVoiceSmall int8 + Silero VAD)"
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Check local model readiness and exit 0 if ready, 1 if missing",
    )
    parser.add_argument(
        "--download",
        action="store_true",
        help="Download any missing offline ASR models atomically",
    )
    parser.add_argument(
        "--mirror",
        choices=list(VALID_MIRRORS),
        default="auto",
        help="Download mirror strategy: auto (GitHub -> CN fallback), github, or cn",
    )
    parser.add_argument(
        "--models-dir",
        default=None,
        help="Override target models directory (defaults to VOPORT_MODELS_DIR or ./models)",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-download models even if already present",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=60.0,
        help="Per-request network timeout in seconds (default: 60)",
    )
    args = parser.parse_args(argv)

    if not args.check and not args.download:
        args.check = True

    if args.download:
        try:
            status = ensure_models(
                models_dir=args.models_dir,
                mirror=args.mirror,
                progress_cb=_cli_progress_printer(),
                force=args.force,
                timeout=args.timeout,
            )
        except Exception as exc:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
            return 1
        print(json.dumps(status, ensure_ascii=False, indent=2))
        return 0 if status["ready"] else 1

    status = check_models_status(args.models_dir)
    print(json.dumps(status, ensure_ascii=False, indent=2))
    return 0 if status["ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
