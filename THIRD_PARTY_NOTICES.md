# Third-Party Notices

VoPort incorporates or relies on the following third-party open-source software, pretrained models, icon sets, and fonts. Please retain these notices and abide by the respective licenses when redistributing or using VoPort commercially.

---

## Offline Speech Recognition & Audio Runtime

### 1. sherpa-onnx
- **Project:** https://github.com/k2-fsa/sherpa-onnx
- **Copyright:** Copyright (c) Xiaomi Corporation / k2-fsa Contributors
- **License:** Apache License 2.0 (https://www.apache.org/licenses/LICENSE-2.0)
- **Usage:** Cross-platform offline ONNX speech recognition and voice activity detection runtime (`host/asr.py`).

### 2. Silero VAD
- **Project:** https://github.com/snakers4/silero-vad
- **Copyright:** Copyright (c) 2020–2024 Silero Team
- **License:** MIT License (https://opensource.org/licenses/MIT)
- **Usage:** Local voice activity detection model (`silero_vad.onnx`) used for speech segmentation and silence filtering.

### 3. SenseVoiceSmall
- **Project:** https://github.com/FunAudioLLM/SenseVoice (Alibaba / FunAudioLLM / FunASR)
- **Copyright:** Copyright (c) Alibaba Group / FunAudioLLM Contributors
- **License:** FunASR Model License (https://github.com/FunAudioLLM/SenseVoice/blob/main/MODEL_LICENSE)
- **Notes:** Commercial use is permitted in accordance with the FunASR Model License, subject to retaining proper attribution and complying with its acceptable-use and license terms. Model weights are downloaded separately on demand via `host/model_downloader.py` and are not bundled in the repository or slim desktop installers.

### 4. whisper.cpp (Optional Fallback ASR Engine)
- **Project:** https://github.com/ggml-org/whisper.cpp
- **Copyright:** Copyright (c) 2023–2026 Georgi Gerganov and contributors
- **License:** MIT License (https://opensource.org/licenses/MIT)
- **Usage:** Optional local fallback speech-to-text backend supported in `host/asr.py`.

---

## Android Client Libraries

### 5. ZXing (`com.google.zxing:core`)
- **Project:** https://github.com/zxing/zxing
- **Copyright:** Copyright (c) ZXing Authors
- **License:** Apache License 2.0 (https://www.apache.org/licenses/LICENSE-2.0)
- **Usage:** Pure-Java QR code decoding in the native Android QR pairing scanner (`android/libs/`).

---

## Icons & Typography

### 6. Lobe Icons (`@lobehub/icons`)
- **Project:** https://github.com/lobehub/lobe-icons
- **Copyright:** Copyright (c) LobeHub Contributors
- **License:** MIT License (https://opensource.org/licenses/MIT)
- **Usage:** AI vendor and agent brand icons bundled in the Android UI. All product names, trademarks, and logos remain the property of their respective owners.

### 7. Manrope Font
- **Project:** https://github.com/sharanda/manrope
- **Copyright:** Copyright (c) Mikhail Sharanda
- **License:** SIL Open Font License 1.1 (SIL OFL 1.1 — https://openfontlicense.org/)
- **Usage:** Self-hosted primary UI sans-serif typeface in the Android companion WebView.

### 8. Onest Font
- **Project:** https://github.com/simpals/onest
- **Copyright:** Copyright (c) Simpals / Dmitry Voloshin and contributors
- **License:** SIL Open Font License 1.1 (SIL OFL 1.1 — https://openfontlicense.org/)
- **Usage:** Self-hosted sans-serif typeface used in UI themes.

### 9. JetBrains Mono Font
- **Project:** https://github.com/JetBrains/JetBrainsMono
- **Copyright:** Copyright (c) 2020–2026 JetBrains s.r.o.
- **License:** SIL Open Font License 1.1 (SIL OFL 1.1 — https://openfontlicense.org/)
- **Usage:** Self-hosted monospace typeface with tabular numerals for quota telemetry, LAN addresses, and timers.

### 10. Fusion Pixel Font (`fusion-pixel-12px-zh_hans`)
- **Project:** https://github.com/TakWolf/fusion-pixel-font
- **Copyright:** Copyright (c) TakWolf and contributors
- **License:** SIL Open Font License 1.1 (SIL OFL 1.1 — https://openfontlicense.org/)
- **Usage:** Self-hosted subsetted CJK pixel bitmap typeface for the AgentPager Pixel Terminal skin.

### 11. Silkscreen Font
- **Project:** https://github.com/jckottke/silkscreen
- **Copyright:** Copyright (c) Jason Kottke
- **License:** SIL Open Font License 1.1 (SIL OFL 1.1 — https://openfontlicense.org/)
- **Usage:** Self-hosted uppercase pixel typeface for compact badges and headers in the AgentPager Pixel Terminal skin.

### 12. Antonio & Glow Sans SC Condensed (`未来荧黑`)
- **Projects:** https://github.com/vernnobile/AntonioFont / https://github.com/welai/glow-sans
- **License:** SIL Open Font License 1.1 (SIL OFL 1.1 — https://openfontlicense.org/)
- **Usage:** Self-hosted upright condensed Latin + Simplified Chinese typeface pairing for the Classic Racing Telemetry skin.

---

## Desktop Companion Python Dependencies

When packaged via `packaging/requirements-desktop.txt`, the desktop companion also uses:
- **NumPy** — BSD-3-Clause License (https://numpy.org/)
- **Pillow** — MIT-CMU License (https://python-pillow.org/)
- **pystray** — LGPL-3.0 License (https://github.com/moses-palmer/pystray; optional UI tray dependency, not required for headless CLI operation)
