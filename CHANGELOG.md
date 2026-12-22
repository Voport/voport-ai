# Changelog

All notable changes to **VoPort AI** will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [1.4.1] - 2026-12-22

### Added
- **In-App & Desktop One-Click Updater**: Check for the latest GitHub Release directly from mobile Settings ("About & Updates"), desktop pairing console, and macOS/Windows tray menus, with SHA-256 verification and desktop-proxied APK download acceleration.
- **Rich Full-Reply Reader**: Clickable links, inline generated images, and fullscreen lightbox preview across all AI Agents (including Codex generated image extraction).
- **Persistent Android Release Signing**: Official release APKs are signed with a persistent release keystore so users can upgrade in-place without losing settings or pairing tokens.
- **Windows User-Scope Installer & Portable ZIP**: No-UAC user-scope Windows Setup EXE plus portable ZIP archive.

### Fixed
- **Antigravity Hosted Queue Dispatch**: Reliably detects running/non-idle Antigravity sessions so queued messages never dispatch prematurely.

### Changed
- **Visual Refresh**: Updated README and organization profile with warm editorial artwork and a 4-skin showcase (`Taste`, `AgentPager`, `Impeccable`, `Racing Telemetry`).

## [1.3.92] - 2026-12-22

### Added
- Initial public open-source release of **VoPort AI** under GNU AGPL-3.0 + Commercial Dual Licensing.
- Cross-platform desktop companion (`macOS .dmg`, `Windows .exe`), native `Android` (`com.voport.app`) and `iOS` (`com.voport.app`) companion apps.
- Live quota telemetry for Codex, Antigravity (Gemini + Claude/GPT), and WorkBuddy.
- Local offline speech recognition via SenseVoiceSmall + Silero VAD (zero cloud audio upload).
- 18 AI agent adapters, remote multi-question interactive prompt cards (Antigravity `ask_question`), full multi-turn response reader, and golden-ratio fullscreen Desk Mode.
- 4 structural UI skins (Light/Dark/System) and 6 built-in languages.
