#!/usr/bin/env python3
"""Extract version-specific release notes from CHANGELOG.md for GitHub Releases."""
from __future__ import annotations

import argparse
import re
from pathlib import Path


def extract_section(changelog_text: str, version: str) -> str:
    """Return the markdown body under ``## [<version>]`` until the next ``## [`` heading."""
    ver = version.lstrip("vV").strip()
    pattern = re.compile(
        rf"^##\s+\[{re.escape(ver)}\][^\n]*\n(.*?)(?=^##\s+\[|\Z)",
        re.MULTILINE | re.DOTALL,
    )
    match = pattern.search(changelog_text)
    if not match:
        return ""
    return match.group(1).strip()


def build_release_notes(tag: str, changelog_path: Path) -> str:
    ver = tag.lstrip("vV").strip()
    clean_tag = f"v{ver}"
    text = changelog_path.read_text(encoding="utf-8") if changelog_path.is_file() else ""
    body = extract_section(text, ver)
    if not body:
        body = f"Maintenance release `{clean_tag}`. See `CHANGELOG.md` and commit history for details."

    return f"""## What's New in VoPort AI {clean_tag}

{body}

---

<details>
<summary><strong>Downloads & Quick Start</strong></summary>

### Downloads
- **macOS (Menu-Bar Companion)**: Apple Silicon `VoPort-macOS.dmg`, Intel `VoPort-macOS-x64.dmg` — Drag `VoPort.app` into `Applications`.
- **Windows x64 (One-Click User Installer, No UAC)**: `VoPort-Windows-x64-Setup.exe` — Installs to `%LOCALAPPDATA%\\Programs\\VoPort` without Administrator privileges (supports silent upgrade via `/VERYSILENT /NORESTART`, or `/ALLUSERS` for machine-wide install + Firewall rules).
- **Windows x64 (Portable ZIP)**: `VoPort-Windows-x64.zip` — Extract anywhere and run `VoPort.exe` directly.
- **Android Companion App**: `VoPort-Android.apk` — Android 8.0+ (API 26+), signed with the persistent VoPort release key for seamless in-place upgrades.
- **iOS (iPhone / iPad — Zero-Install Web PWA)**: Switch the desktop `/pair` console to **iOS / Browser**, scan with iPhone Camera, and tap Safari **Share → Add to Home Screen**.
- **Checksums**: `SHA256SUMS.txt`

### Quick Start
1. Launch VoPort on macOS or Windows and open **Pairing QR** from the menu bar / system tray (or visit `http://127.0.0.1:8768/pair`).
2. Open the Android or iOS app → **Settings → My Computers → Scan QR Code** to import LAN + Tailscale endpoints and your auth token automatically.
3. **Lightweight vs Full Offline ASR**: Slim desktop installers (~30–50 MB) work immediately for quota telemetry, remote text input, and QR pairing. Download the optional offline voice model (~230 MB SenseVoiceSmall + Silero VAD) anytime from the tray menu or desktop Settings.

</details>
"""


def main() -> int:
    parser = argparse.ArgumentParser(description="Build GitHub Release notes from CHANGELOG.md")
    parser.add_argument("--tag", required=True, help="Release tag, e.g. v1.4.4")
    parser.add_argument("--changelog", default="CHANGELOG.md", help="Path to CHANGELOG.md")
    parser.add_argument("--out", default="", help="Optional output markdown file path")
    args = parser.parse_args()

    notes = build_release_notes(args.tag, Path(args.changelog))
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(notes, encoding="utf-8")
    else:
        print(notes)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
