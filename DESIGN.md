# Design System — VoPort AI (v1.4+ Cross-Platform)

## Architecture Summary (4 Tabs × 4 Skins)

- **4 Bottom Destinations**: **Quotas (额度)** · **Activity (动态)** · **Chat (对话)** · **Settings (设置)**.
- **4 Structural Skins** (all supporting Light / Dark / System polarity and bound per-computer):
  1. **Taste (`taste`, Default)**: 270° circular SVG gauges + capsule tabs; dark mode uses pure Midnight Obsidian (`#0B0D11` / `#14171E`).
  2. **AgentPager (`agentpager`)**: Zero-radius OLED 8-bit pixel terminal matrix with amber accents.
  3. **Impeccable (`impeccable`)**: Borderless warm-paper editorial serif with terracotta hairlines.
  4. **Apex (`classic`)**: 20-segment RPM linear racing telemetry gauges.
- **Multi-Device Home Overview (Scheme C)**: On 2+ paired computers, Quotas defaults to **All Devices (`全部设备`)** following the user's drag-sorted computer order, with a 2-state **By Device / By Agent** toggle next to Battle Record. Sparse single-account devices collapse into compact horizontal cards (`hm-sparse-card`), offline hosts render inline retry/scan cards without obscuring online hosts, top-right exposes a minimal QR scan icon (`#scanTopBtn`), and refresh moves to damped **Pull-to-Refresh** (`#homePtrIndicator`) across all 4 skins.
- **Full-Screen Chat (Default Input Mode)**: Clean collapsed session list → tap any session to open full-screen GFM Markdown chat with per-reply timestamps + copy icon, floating `↓` scroll-to-bottom button, live `■ Stop` & `↻ Retry` controls, and unified upward 4-tab `+` tray.
- **Scoped Settings Directory (Scheme B)**: Top **My Computers** object list (tap to switch, tap `皮肤与 Agent ›` for all-in-one per-computer connection/rename/delete/agents/skin) + **Global Preferences** + **About & Updates**; full-width Level-2 pages on phone portrait (`< 720px`) and automatic left-right split layout on wide screens (`>= 720px`).

## Visual World & Mode

- **Surface Mode:** Operate (desktop/mobile engineering utility)
- **Theme Polarity:** Adaptive Light ("Instrument Paper") and Dark ("Obsidian Instrument"), automatically synced to Android system `uiMode` with manual override in Connection & Preferences.
- **Core Aesthetic:** Precision desktop instrument console. Crisp structural hairlines, generous spacing, tabular numerals, calibrated linear gauge scales with 25/50/75% detents, zero violet/lavender hues, zero nested cards, zero decorative glass blur or fake rings.

## Color Tokens

### Light — Instrument Paper
| Token | Hex / Value | Role |
|---|---|---|
| `--bg` | `#F3F4F0` | Primary mineral alabaster canvas |
| `--surface` | `#FFFFFF` | Agent telemetry module & sheet surface |
| `--surface-2` | `#E8EBE4` | Recessed meter well, segmented switcher track, model chips |
| `--surface-3` | `#DFE3DA` | Active press state / switch off-track |
| `--ink` | `#12171B` | Primary text & primary record button fill |
| `--ink-2` | `#46515B` | Secondary descriptions & metadata |
| `--ink-3` | `#5C6773` | Timestamps & subtle helper copy |
| `--line` | `rgba(18, 23, 27, 0.09)` | Internal module hairline dividers |
| `--line-strong` | `rgba(18, 23, 27, 0.16)` | Outer structural borders & controls |

### Dark — Obsidian Instrument
| Token | Hex / Value | Role |
|---|---|---|
| `--bg` | `#0C1014` | Primary obsidian-slate canvas |
| `--surface` | `#141A21` | Agent telemetry module & sheet surface |
| `--surface-2` | `#1C242E` | Recessed meter well, segmented switcher track, model chips |
| `--surface-3` | `#242E3B` | Active press state / switch off-track |
| `--ink` | `#F1F5F8` | Primary text & primary record button fill |
| `--ink-2` | `#A2AFBC` | Secondary descriptions & metadata |
| `--ink-3` | `#8391A0` | Timestamps & subtle helper copy |
| `--line` | `rgba(241, 245, 248, 0.09)` | Internal module hairline dividers |
| `--line-strong` | `rgba(241, 245, 248, 0.16)` | Outer structural borders & controls |

### Brand & Semantic Roles (No Violet/Lavender)
| Role | Light | Dark | Usage |
|---|---|---|---|
| Codex (`--accent-codex`) | `#0369A1` | `#38BDF8` | Codex gauge fill, active nav pill, Codex Send action |
| Gemini (`--accent-gemini`) | `#0F766E` | `#2DD4BF` | Antigravity mark, Gemini gauge fill, Antigravity Send action |
| Claude & GPT (`--accent-claude`) | `#B45309` | `#F59E0B` | Claude & GPT gauge fill |
| Healthy (`--ok`) | `#15803D` | `#34D399` | Online dot, sufficient quota (>35%), ready state |
| Caution (`--warn`) | `#B45309` | `#FBBF24` | Low quota (16–35%), connecting/transcribing state |
| Critical (`--crit`) | `#BE123C` | `#FB7185` | Critical quota (≤15%), active recording, offline alert |

## Typography

- **UI Sans (`--font-sans`):** Self-hosted `Manrope` (variable WOFF2 400–800) paired with system CJK stack (`HarmonyOS Sans SC`, `Noto Sans CJK SC`, `PingFang SC`, `Roboto`).
- **Telemetry Mono (`--font-mono`):** Self-hosted `JetBrains Mono` (variable WOFF2 400–700) with `font-variant-numeric: tabular-nums`, reserved strictly for quota percentages, credits, timestamps, LAN IP/port readouts, and the `00:00 / 03:00` recording clock.
- **Scale & Hierarchy:** Top bar `h1` `1.375rem` (800), Module `h2` `1.0625rem` (800), Group `h3` `0.9375rem` (700), Primary metric `1.75rem` / Compact metric `1.375rem`, Body `0.9375rem–1rem`, Metadata `0.78rem–0.8125rem`. WebView `setTextZoom` dynamically follows Android `Configuration.fontScale` (0.85×–1.35×).

## Signature Component & Android Conventions

- **Calibrated Linear Gauge Scale:** Full-width 10px recessed track with 25% / 50% / 75% hairline detents, exponential ease-out fill (`380ms cubic-bezier(0.16, 1, 0.3, 1)`), and semantic threshold color shift when remaining quota drops to ≤35% or ≤15%. Reserved strictly for bounded `0–100%` quota windows (Codex, Antigravity).
- **Unified Compact Balance Ledger (No Fake Progress Bar, No Nested Cards, No Arbitrary Low Thresholds):** All unbounded currency or credit balance agents (DeepSeek, WorkBuddy, WorkBuddy AI, custom API balances) consolidate into a single compact, skin-native ledger placed directly beneath the rate-limit cards—zero progress bars, zero circular dials, zero card-inside-card wells, and zero arbitrary "low balance" warnings on positive balances (only `<= 0` depleted balances trigger alert color). Rows use right-aligned `tabular-nums`, quiet inline subtitles (top-up/bonus for currency; clean plan/credits label without arbitrary total-ratio percentages for credits), and full-row tap-to-chat (`Taste` rounded hairline-divided ledger card, `AgentPager` dashed-row monospace ledger module, `Impeccable` frameless double-rule editorial statement, `Racing` pit-wall reserve table with 6px status pips). Every agent in `ICON_MAP` ships both a regular icon and a `pixel/<key>.svg` icon with `onerror` fallback protection.
- **Safe Reading Font Scale (`--read-scale`):** User-adjustable reading font size (`0.92`, `1.0`, `1.15`, `1.30`) exposed in Settings and directly in the Full Reply Reader header (`A-` / `A+`). Strictly scoped to flowing reading surfaces (`.reply-reader-body` text/code/tables, `.mini-sess-qtext`, `.sess-reply`, and moderated `.compose-input`) while keeping global `rem`, navigation chrome, quota dials, balance ledgers, and buttons locked so no skin can overflow or break.
- **Antigravity Failed-Turn Retry Action:** When an Antigravity session enters `failed` state, a compact skin-consistent `↻ Retry` button renders inside the error detail block and Full Reply Reader footer, triggering native desktop Retry click via `POST /api/sessions/retry`.
- **Battle Record Fullscreen Analytics Drawer (Quotas Entry):** Accessed from the Quotas header bar, rendering a skin-native Compute Value & ROI Hero Card (two-tone Cost vs Net Savings bar), 6-vertex square-root-smoothed Agent Radar SVG, 180-day rounded activity heatmap (26×7), 30-day monochrome continuous trend bars, and cross-device Account Leaderboard with 14-day smoothed balance runway pills and click-to-filter cross-chart linking.
- **Flat Module Composition:** Single outer container per Agent (`Codex`, `Antigravity`) divided internally by 1px hairlines; zero nested cards.
- **Android Hardware Ergonomics:** Edge-to-edge `WindowInsets` (`statusBars | displayCutout` and `navigationBars | ime`) consumed natively and forwarded to CSS `--inset-top` / `--inset-bottom`; Material 3 4-destination bottom navigation bar; native Android Back gesture routing (Sheet → Dashboard → Double-back exit); ≥44–60px touch targets with native `HapticFeedbackConstants`.
- **Icons & Provenance:** Real official SVG logos fetched via `design-taste-frontend/scripts/icons.mjs` (`openai.svg`, `gemini.svg`, `claude.svg` — CC0-1.0 SVG Logos) and the official Antigravity app mark (`antigravity.png`, extracted with transparent alpha matte from `/Applications/Antigravity.app/Contents/Resources/icon.icns`); custom geometric 1.85–2.0px stroke SVGs for UI actions; custom generated launcher icon `ic_launcher.png` in obsidian/cyan/teal/amber.
