# Security Policy

VoPort AI interacts directly with local desktop environments and AI coding agents. We treat **local-first privacy, strict loopback isolation, and zero-knowledge encryption** as foundational security invariants.

---

## 1. Security & Privacy Architecture

1. **Local-First & Offline Speech Recognition**
   - Offline speech recognition (`SenseVoiceSmall` + `Silero VAD` / `whisper.cpp`) runs 100% locally on your machine. Audio is never uploaded to any third-party or official server, and temporary audio buffers are deleted immediately after transcription.
2. **Loopback-Only Pairing & Token Auth**
   - The local pairing page (`/pair`) and token management endpoints (`/api/pair-info`, `/api/pair-rotate`, `/api/pair-disable`) strictly accept loopback connections (`127.0.0.1` / `::1`) and reject external or `X-Forwarded-For` proxied requests.
   - Persistent authentication tokens (`--auto-token`) are enabled by default and can be rotated at any time.
3. **Zero-Knowledge E2EE Cloud Relay (Planned)**
   - Future VoPort Cloud relays derive session keys on-device (`X25519` + `HKDF-SHA256` + `AES-256-GCM` / `XChaCha20-Poly1305`). Private keys never leave user devices, and relay nodes forward ciphertext purely in memory without logging or persisting plaintext prompts, audio, or code.

---

## 2. Supported Versions

Security fixes are provided for the latest release branch:

| Version | Supported |
| :--- | :---: |
| Latest Release (`v1.3.x+`) | ✅ Supported |
| Older Releases | ❌ Upgrade to latest |

---

## 3. Reporting a Vulnerability

**Please do NOT disclose unpatched security vulnerabilities in public GitHub Issues, Pull Requests, or Discussions.**

If you discover a security issue (such as authentication bypass, loopback isolation bypass, path traversal, command injection, or E2EE flaws), please report it privately:

1. **Preferred Channel**: Open a private report via **GitHub Security Advisories** on the repository homepage (**Security → Advisories → Report a vulnerability**).
2. **Helpful Details**:
   - Affected component (macOS/Windows/Linux host, Android/iOS client, or protocol) and version;
   - Reproduction steps or minimal proof of concept (PoC);
   - Suggested remediation, if any.

### Response Timeline
- **Acknowledgement**: We aim to acknowledge receipt within **72 hours**.
- **Fix & Coordinated Disclosure**: Once confirmed, we prioritize a patch, release a new build with a security advisory, and credit reporters with their consent.
