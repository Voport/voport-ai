# Security Policy

VoPort AI interacts directly with local desktop environments and AI coding agents. We treat **local-first privacy, strict loopback isolation, and zero-knowledge encryption** as foundational security invariants.

---

## 1. Security & Privacy Architecture

1. **Local-First & Offline Speech Recognition**
   - Offline speech recognition (`SenseVoiceSmall` + `Silero VAD` / `whisper.cpp`) runs 100% locally on your machine. Audio is never uploaded to any third-party or official server, and temporary audio buffers are deleted immediately after transcription.
2. **Loopback-Only Pairing, DNS Rebinding Defense & Always-On Token Auth**
   - The local pairing page (`/pair`) and host-management endpoints (`/api/pair-info`, `/api/pair-rotate`, `/api/local-*`) strictly verify loopback origin (`127.0.0.1` / `::1`), reject `X-Forwarded-For` proxied requests, and strictly validate the HTTP `Host` header against `localhost` / `127.0.0.1` / `[::1]` (rejecting missing or external `Host` headers to prevent DNS rebinding).
   - Persistent authentication tokens are **always enabled by default** (auto-generated on first launch, embedded automatically into the Single Universal QR / pairing link) and can be rotated at any time via `/api/pair-rotate`; disabling token authentication via `/api/pair-disable` is permanently rejected (`403`).
   - `/api/reply-media` enforces token authentication even from loopback, restricts readable paths to the local uploads directory and images explicitly referenced by recent session replies (returning `403` for arbitrary disk paths), and omits wildcard `Access-Control-Allow-Origin: *`.
   - All JSON POST bodies are capped at 256 KB (`413` on overflow); local API keys in `~/.voport/voport.db` are stored with `0600` file permissions and returned masked; responses include `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, and `X-Frame-Options: DENY` on HTML consoles.
3. **Zero-Knowledge E2EE Cloud Relay (Planned)**
   - Future VoPort Cloud relays derive session keys on-device (`X25519` + `HKDF-SHA256` + `AES-256-GCM` / `XChaCha20-Poly1305`). Private keys never leave user devices, and relay nodes forward ciphertext purely in memory without logging or persisting plaintext prompts, audio, or code.

---

## 2. Supported Versions

Security fixes are provided for the latest release branch:

| Version | Supported |
| :--- | :---: |
| Latest Release (`v1.4.x+`) | ✅ Supported |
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
