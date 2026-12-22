# VoPort Dual Licensing, Open Core & Trademark Policy

VoPort (VoPort AI) is dual-licensed under the **GNU Affero General Public License v3.0 (AGPL-3.0)** and a **Commercial License**, following an **Open Core + Official Cloud** product strategy.

---

## 1. Open Source License (GNU AGPL-3.0)

Personal use, study, research, and open-source projects that fully comply with **GNU Affero General Public License v3.0 (AGPL-3.0)** may freely use, modify, and redistribute VoPort source code and binaries under the terms of [LICENSE](LICENSE).

Under AGPL-3.0, you must release the full corresponding source code of your derivative or integrated work under **AGPL-3.0** and preserve all original copyright notices and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) if you:
- Modify VoPort source code and distribute it (including repackaged mobile, desktop, or server builds);
- Integrate VoPort into another software product distributed to third parties;
- Operate a modified or unmodified VoPort service over a network (including hosted relays or SaaS).

---

## 2. Open Core Boundary & VoPort Cloud

To balance full developer self-hostability with a turnkey cloud experience, VoPort defines a clear Open Core boundary:

- **Open-Source Repository (GNU AGPL-3.0, permanently free & open source)**:
  - Desktop companion & bridge server (`host/`, including LAN Direct, USB Direct, Tailscale/custom host connections, offline speech recognition, per-agent adapters, and packaging scripts);
  - Mobile apps (`android/` and `ios/`);
  - Open relay & end-to-end encryption (E2EE) protocol specifications (`protocol-schema/`), encrypted relay tunnel client, and a basic self-hosted single-node relay server.
- **Official Commercial Cloud & Proprietary Extensions (`voport-cloud`, proprietary / subscription)**:
  - Hosted separately outside this open-source repository: multi-region relay POP orchestration, user accounts & multi-device cloud sync, billing & payment integration, encrypted offline command queues, push notifications (FCM / APNs), and operational monitoring.
  - VoPort Cloud enforces **Zero-Knowledge End-to-End Encryption (E2EE)**, and users remain free to use LAN Direct, Tailscale, or self-hosted relays with zero lock-in.

---

## 3. Commercial License

You must obtain a written **Commercial License** from the VoPort copyright holders if you wish to use VoPort without AGPL-3.0 copyleft obligations, including:
- Embedding VoPort into closed-source commercial software, hardware appliances, or internal commercial suites;
- Rebranding (white-label / OEM), repackaging, or reselling VoPort commercially;
- Offering VoPort as a commercial SaaS or managed relay service without open-sourcing your full service codebase.

---

## 4. Trademark & Brand Policy

**GNU AGPL-3.0 grants copyright and distribution permissions only; it does not grant any trademark or brand rights.**

- **Reserved Rights**: The names `VoPort` and `VoPort AI`, official logos, app icons, and visual brand assets are the exclusive property of the VoPort copyright holders.
- **Permitted Nominative Use**: You may truthfully state that a project is "Based on VoPort" or "Compatible with VoPort" in documentation, discussions, or reviews.
- **Prohibited Confusing Use**:
  - You may not publish modified binaries, apps, or unofficial hosted relays under the `VoPort` / `VoPort AI` brand or reuse official app icons / bundle IDs in a way that implies official endorsement;
  - Redistributed forks must adopt a distinct name and icon and clearly state that they are an unofficial fork.

---

## 5. Contact for Commercial Licensing

To inquire about a Commercial License, OEM/white-label agreement, or enterprise partnership, please open an inquiry via [GitHub Issues](https://github.com/Voport/voport-ai/issues/new?template=commercial_licensing.yml) or contact the maintainers via the official organization homepage.
