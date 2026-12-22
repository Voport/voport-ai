# Contributing to VoPort AI

Thank you for your interest in contributing to **VoPort AI**!

## Contributor License Agreement (CLA)

By submitting a Pull Request or patch to this repository, you agree to the [Contributor License Agreement (CLA)](CLA.md). You retain copyright ownership of your contributions while allowing VoPort AI to distribute them under both GNU AGPL-3.0 and Commercial Dual Licensing.

---

## Development Setup

### 1. Desktop Companion (`host/`)
```bash
python3 -m venv .venv
source .venv/bin/activate        # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r packaging/requirements-desktop.txt

# Run all host unit tests
python -m unittest discover -s host -p "test_*.py"
```

### 2. Mobile Frontend (`android/` & `ios/`)
- The Android and iOS apps share the same offline web bundle (`android/app/src/main/assets/www/`) and unified 6-language dictionary (`locales/voport_i18n.json`).
- After editing web assets or locales, validate syntax and regression tests:
```bash
node --check android/app/src/main/assets/www/app.js
node --test android/test_frontend_logic.mjs
```
- When building Android locally:
```bash
./android/build.sh
```
- When syncing web assets to iOS:
```bash
bash ios/sync_www.sh
```

---

## Adding a New AI Agent Adapter

VoPort isolates every agent's protocol quirks in `host/adapters/<agent>.py` so shared layers stay clean:

1. Subclass `AgentAdapter` in `host/adapters/<agent>.py` and declare `AgentCapabilities` (`native_modes`, `skill_trigger`, `has_quota`, `sidebar_switchable`, etc.).
2. Register the adapter in `host/adapters/__init__.py`.
3. Add unit tests in `host/test_adapters.py` covering capability flags, message cleaning, or local prompt parsing.

---

## Pull Request Checklist

- All UI changes should be checked across all **4 skins** (`taste`, `agentpager`, `impeccable`, `racing`) in both **Light** and **Dark** modes.
- Keep user-facing docs, templates, and release notes in clear English.
- Ensure `node --check`, `node --test android/test_frontend_logic.mjs`, and `python -m unittest discover -s host` pass before opening a PR.
