<h1 align="center">VoPort AI</h1>

<p align="center">
  <strong>Code from the couch. Keep your AI agents on your desk.</strong><br/>
  <strong>躺在沙发上写代码，把 AI 编程助手留在电脑桌面。</strong><br/>
  A warm, local-first companion for macOS, Windows, Android, and iOS — live quotas, offline voice input, remote prompts, and 4 playful built-in skins.
</p>

<p align="center">
  <a href="https://github.com/Voport/voport-ai/releases"><img src="https://img.shields.io/github/v/release/Voport/voport-ai?style=flat-square&color=0284c7" alt="Latest Release" /></a>
  <a href="https://github.com/Voport/voport-ai/actions"><img src="https://img.shields.io/github/actions/workflow/status/Voport/voport-ai/ci.yml?branch=main&style=flat-square&label=CI" alt="CI" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-AGPL--3.0%20%2B%20Commercial-blue.svg?style=flat-square" alt="License" /></a>
  <a href="#installation--downloads"><img src="https://img.shields.io/badge/Platforms-macOS%20%7C%20Windows%20%7C%20Android%20%7C%20iOS-0f766e?style=flat-square" alt="Platforms" /></a>
</p>

<p align="center">
  <strong>English</strong> · <a href="README.zh-CN.md">简体中文</a>
</p>

<p align="center">
  <img src="assets/images/hero-workflow.jpg" alt="VoPort AI — Desk Sidekick, Talk Don't Type, Tap to Decide" width="100%" />
</p>

VoPort turns your phone into a tactile mission control &amp; offline voice console for the AI coding agents running on your computers — **zero cloud middleman, zero audio upload, instant QR pairing, and automatic LAN / USB / Tailscale failover**.

> **简体中文简介**：**VoPort AI** 是一款**本地优先、零云端中转**的多设备 AI 编程伴侣，把你的手机变成电脑端 AI Agent（Codex、Antigravity、Claude Code、WorkBuddy 等 20 款）的远程控制台——支持**实时额度监控、本机离线语音转写、会话队列与远程多题弹窗确认、全屏桌面看板**以及 **4 套深/浅色皮肤**；支持 **macOS / Windows / Android** 客户端，以及 **iPhone 免安装 Safari 网页版（添加到主屏幕即可全屏运行）**。👉 **[阅读完整简体中文文档 (`README.zh-CN.md`)](README.zh-CN.md)**

---

## 4 Playful Built-in Skins

Switch your console's entire personality in one tap — **Taste** (watch dials), **AgentPager** (90s retro pixel terminal with a live pixel sprite), **Impeccable** (warm editorial paper), and **Racing Telemetry** (pit-wall gauges), each crafted for both **Light** and **Dark** modes.

<p align="center">
  <img src="assets/images/skins-showcase.svg" alt="VoPort AI 4 Built-in Skins: Taste, AgentPager Pixel, Impeccable Warm Paper, Racing Telemetry" width="100%" />
</p>

---

## Architecture

<p align="center">
  <img src="assets/images/architecture-flow.svg" alt="VoPort AI Local-First Zero-Cloud Architecture" width="100%" />
</p>

---

## Key Features

### 1. Live Quota Telemetry, Balance Ledger & Multi-Agent Monitoring
- **Real-time Quota & Balance Tracking**:
  - **Codex**: Plan tier, Weekly & 5-hour dual-window dials, reset countdowns, rate-limit badges, and Credit balance.
  - **Antigravity**: Dual-group live telemetry for **Gemini** and **Claude/GPT** model groups (Weekly & 5-hour windows), plus one-tap **↻ Retry** on failed turns.
  - **Unified 4-Skin Balance Ledger & Built-in SQLite Relay Center**: Live balances for **DeepSeek**, **WorkBuddy / WorkBuddy AI**, **OpenRouter**, **SiliconFlow**, and custom **One API / New API** relays stored locally in `~/.voport/voport.db` (keys never leave your PC) and displayed in a compact, skin-native ledger beneath quota cards.
- **Unified Activity Feed & Rich GFM Full Reader**: Monitor running, waiting, and completed tasks across multiple computers with accurate per-turn durations, rich GFM Markdown (tables, code copy, diff highlighting, callouts), and **Safe Reading Font Scale** (`Compact` / `Standard` / `Large` / `XL` + instant `A-`/`A+` in the reader without breaking UI layout).
- **Remote Interactive Choice & Approval Cards**: Read and answer multi-question prompts (such as Antigravity `ask_question` dialogs) and desktop approval prompts directly from your phone.

### 2. Zero-Config QR Pairing & Multi-Host Failover
- **Scan Once, Connect Anywhere**: Launch the desktop companion and scan the local pairing QR code (`http://127.0.0.1:8768/pair`, strictly loopback-only) to import host metadata, LAN + Tailscale endpoints, and a persistent auth token.
- **Automatic Multi-Transport Failover**: Seamlessly prefers **USB Direct (`adb reverse`)** → **Wi-Fi LAN** → **Tailscale / Custom Host**, with instant link indicators and silent screen-wake reconnection.
- **Token Management**: Always-on persistent access token (`--auto-token`) with one-click rotation on the local pairing page (disabling authentication is permanently blocked).

### 3. 20 AI Agent Shortcuts, Dual Input Modes & Restart-Safe Queues
- Built-in support for 20 coding agents with official icons (plus pixel-art variants for AgentPager): **Codex**, **Antigravity**, **Claude Code**, **Claude Desktop**, **Gemini CLI**, **Grok Bot**, **Muse**, **OpenCode**, **OpenClaw**, **Hermes**, **Pi**, **MiniMax Code**, **Kimi Code**, **DeepSeek Harness**, **Oh My Pi**, **Copilot CLI**, **WorkBuddy**, **WorkBuddy AI**, **CodeBuddy**, and **ZCode** — with long-press drag-to-reorder on both mobile apps and web browsers.
- **Dual Input Modes & Per-Session Isolation**: Switch between **Immersive Chat** (default full-screen conversation) and **Inline List** modes, with per-session draft isolation, SHA-256 attachment deduplication, host-managed queues persisted across server restarts (`~/.voport/hosted_queues.json`), model switcher, stop/steer controls, ghost prompts, and project-scoped new sessions.
- **Cross-Platform Desktop Injection**:
  - **macOS**: Native Accessibility helper (`host/macos_injector.swift`) with multi-window targeting and clipboard preservation.
  - **Windows**: Native Win32 + UIA injector (`host/win_injector.py`) distinguishing terminal (`Ctrl+Shift+V`) vs GUI (`Ctrl+V`) targets.

### 4. Local Offline Speech Recognition (Zero Cloud Upload)
- **Lightweight Mode (`--no-asr`)**: Starts immediately without downloading speech models (~30–50 MB slim desktop installer) — ideal for quota telemetry and mobile text input.
- **Full Offline Voice Mode**: Powered by **SenseVoiceSmall int8 (`sherpa-onnx`) + Silero VAD** (optional `whisper.cpp` fallback). 100% local processing, temporary audio deleted immediately after transcription, up to 180s hold-to-talk with slide-up cancel and custom hotwords (`host/hotwords.json`).

### 5. Immersive Desk Mode, 4 Skins & 6 Languages
- **Immersive Fullscreen Desk Mode**: Landscape golden-ratio dashboard (clock + live quotas on the left, KPI & active tasks on the right) and portrait task wall, with wake-lock, battery telemetry, and sound packs.
- **4 Structural Skins × Light / Dark / System**:
  1. **Taste** — 270° circular SVG gauge dials & floating pill bar.
  2. **AgentPager** — Crisp zero-radius pixel terminal matrix.
  3. **Impeccable** — Frameless editorial hairline list.
  4. **Racing Telemetry** — Precision linear gauge instrument panel.
- **6 Built-in Languages**: English, Simplified Chinese, Traditional Chinese, Japanese, Korean, and Spanish.

---

## Installation & Downloads

Prebuilt installers and `SHA256SUMS.txt` are published automatically on [GitHub Releases](https://github.com/Voport/voport-ai/releases):

| Platform | Package | Notes |
| --- | --- | --- |
| **macOS** | `VoPort-macOS.dmg` | Menu-bar companion app (`VoPort.app`, `LSUIElement=true`), ~30–50 MB slim build |
| **Windows x64** | `VoPort-Windows-x64-Setup.exe` / `VoPort-Windows-x64.zip` | User-scope installer (no UAC required, installs to `%LOCALAPPDATA%\Programs\VoPort`, supports silent upgrade) & portable ZIP |
| **Android** | `VoPort-Android.apk` | Native Android app (`com.voport.app`, Android 8.0 / API 26+, built-in QR scanner) |
| **iOS** | **Web PWA** (`http://<PC-IP>:8768/m/`) | **Recommended — Zero install!** Built into the desktop companion; open in Safari and tap **Add to Home Screen** (no App Store / Xcode signing needed) |

### Quick Start
1. **macOS**: Open `VoPort-macOS.dmg`, drag `VoPort.app` into **Applications**, launch it, and click **Open Pairing QR** from the menu bar (grant **Accessibility** permission in System Settings for desktop chat injection).
2. **Windows**: Run `VoPort-Windows-x64-Setup.exe` (no Administrator/UAC prompt needed — installs to `%LOCALAPPDATA%\Programs\VoPort`; for unattended/AI-driven silent upgrades run `VoPort-Windows-x64-Setup.exe /VERYSILENT /NORESTART`, or use `VoPort-Windows-x64.zip` portable build), right-click the tray icon, and click **Open Pairing QR**.
3. **Android**: Open VoPort → **Settings → Computers → Scan QR Code** to pair instantly.
4. **iOS (iPhone / iPad — Zero-Install Web PWA)**: No `.ipa` or Xcode signing required! Switch the desktop `/pair` QR card to **iOS / Browser**, scan with your iPhone Camera to open `http://<PC-IP>:8768/m/` in Safari (auto-pairs via `#token=`), then tap **Share (`↑`) → Add to Home Screen** to run VoPort AI full-screen like a native app.

<p align="center">
  <img src="assets/images/ios-pwa-guide.svg" alt="iOS Zero-Install Add to Home Screen 4-Step Guide" width="100%" />
</p>

5. *(Optional)* Click **Check / Download Offline Voice Model** from the tray menu to download SenseVoiceSmall + Silero VAD (~230 MB) on demand. *(Tip for iPhone Web PWA users: use iOS's built-in keyboard microphone dictation for instant offline voice-to-text.)*

---

## Running & Building from Source

### 1. Desktop Companion (`host/`)
```bash
python3 -m venv .venv
source .venv/bin/activate        # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r packaging/requirements-desktop.txt

# Optional: download offline ASR models (~230 MB)
python host/model_downloader.py --download --mirror auto

# Start tray companion with automatic pairing token
python host/tray_app.py --open-pair

# Or run headless server in lightweight mode (no ASR)
python host/mobile_server.py --auto-token --no-asr
```

### 2. Build Installers & Mobile Apps
- **macOS `.dmg`**: `INSTALL_DEPS=1 ./packaging/macos/build_macos.sh`
- **Windows `.exe`**: `powershell -ExecutionPolicy Bypass -File packaging/windows/build_windows.ps1 -InstallDeps`
- **Android `.apk`** (no Gradle required; needs JDK 17 + Android SDK 34 / Build-Tools 34.0.0): `./android/build.sh`
- **iOS**: Run `./ios/sync_www.sh` and open `ios/VoPort.xcodeproj` in Xcode (see [`ios/README.md`](ios/README.md)).

---

## Repository Structure

- `android/` — Native Android app (`com.voport.app`), Camera2/ZXing QR scanner, offline web bundle & 4 skins, `build.sh`.
- `ios/` — Native iOS Swift shell (`com.voport.app`) sharing the unified offline web UI.
- `host/` — Cross-platform companion server (`mobile_server.py`), per-agent adapters (`host/adapters/`), session monitor, QR pairing, tray app, offline ASR, macOS/Windows injectors, and unit tests.
- `locales/` — Unified 6-language dictionary (`voport_i18n.json`).
- `packaging/` — PyInstaller spec and macOS/Windows installer build scripts.
- `.github/workflows/` — Cross-platform CI (`ci.yml`) and multi-platform Release automation (`release.yml`).
- `LICENSE` / `COMMERCIAL_LICENSE.md` / `CLA.md` / `SECURITY.md` / `THIRD_PARTY_NOTICES.md` — Legal, licensing, security, and attribution notices.

---

## Licensing, Open Core & Security

- **Open Source License (GNU AGPL-3.0)**: VoPort is licensed under **[GNU AGPL-3.0](LICENSE)**. Personal use and AGPL-3.0 compliant open-source projects are free to use, modify, and redistribute. Any modified version, integrated product, or network service built on VoPort must disclose its full corresponding source code under AGPL-3.0.
- **Commercial Dual License, Open Core & Trademarks**: For closed-source integration, OEM/white-label redistribution, or commercial SaaS without AGPL-3.0 obligations — and for Open Core boundaries & `VoPort` trademark rules — see **[COMMERCIAL_LICENSE.md](COMMERCIAL_LICENSE.md)**.
- **Contributor License Agreement (CLA)**: Submitting a Pull Request constitutes agreement to **[CLA.md](CLA.md)**.
- **Security Policy**: Please report vulnerabilities privately via GitHub Security Advisories as described in **[SECURITY.md](SECURITY.md)**.
- **Third-Party Notices**: Full attribution for `sherpa-onnx`, `Silero VAD`, `SenseVoiceSmall`, `whisper.cpp`, `ZXing`, `Lobe Icons`, fonts, and Python dependencies is listed in **[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)**.
