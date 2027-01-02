# Changelog

All notable changes to **VoPort AI** will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]
### Improved
- **Smooth Carousel Lightbox & Zoom Gestures**: Upgraded the full-screen image lightbox to a GPU-accelerated horizontal carousel track (`translate3d`, immediate neighbor preloading, 1:1 drag follow, flick velocity switching, and edge rubber-band damping) so multi-image swiping glides smoothly without abrupt image swaps. Absorbed pinch zoom (1×–6×), multi-level double-tap zoom (1× → 2.2× → 3.96× → 1×), clamped pan while zoomed, desktop wheel/double-click zoom, and the synthetic `dblclick` suppression fix (preventing touch double-tap snap-back) from PR #11 (thanks @shaodong618!).

### Fixed
- **Codex Goal Mode User Message Preservation**: Preserve active `<codex_internal_context source="user_goal">` entries as clean `/goal <objective>` user turns (with HTML entity decoding and fenced code block protection) instead of stripping them and merging the subsequent assistant reply into the previous turn; recover full text from `goal_objective` tool outputs when omitted while keeping internal `source="goal"` continuation reminders hidden and skipping inactive goal states (`paused` / `completed` / `cleared` / `cancelled`).

## [1.5.7] - 2026-12-31
### Added
- **OpenCode v2 T1 Adapter with SSE Live State Cache**: Added dedicated `host/adapters/opencode.py` connecting directly to OpenCode v2's local HTTP API and read-only SQLite database (`opencode.db`) with zero focus stealing:
  - Server-filtered SSE subscription (`GET /api/event?types=...`) driving sub-millisecond in-memory caches for active sessions, session models, permissions, forms, and model/skill/MCP catalogs, with exponential backoff reconnect and single retry for idempotent `GET` requests.
  - Project-scoped session creation using `location: {directory}` (preventing sessions from falling back into uncategorized `/Users/ava`), empty-project discovery (`agent_projects`), and explicit `opencode_api_error` failure instead of blind desktop fallback.
  - Native routing for `/compact`, `/plan` (`agent-switched`), `/goal`/`/review`/`/init`/`/automation` commands, live `/api/skill` attachments (`skills: [{id}]`), multimodal file attachments (`files`), model listing/switching with `session_id`, and `/interrupt` stop control.
  - Per-session permission approvals (`resources[]`) and interactive single-select, multi-select, and boolean forms (`/form`) keyed accurately by `field.key` and 0-based `option.index`.
- **WorkBuddy & WorkBuddy AI Native Deep-Link Session Switching**: Implemented `workbuddy://chat/<id>` and `workbuddy-ai://chat/<id>` deep links in `host/adapters/workbuddy.py` so both macOS and Windows jump straight to the exact target conversation even inside collapsed project groups.

### Fixed
- **OpenCode Form & Prompt Safety**: Fixed `(NaN)` option badges and `TypeError: int() ... NoneType` crashes when `option_indices` contains `null`, fixed 0-based option index matching and boolean JSON answer conversion, skipped `hidden` and `external` form fields, routed `custom_focus` to `#immersiveDraftInput` in full-screen chat, and supported `once`/`always`/`reject`/`approve`/`deny` permission actions.
- **OpenCode Session Monitoring & Full Reply Reader**: Added message-level model fallback (`assistant` / `model-switched`), surfaced `Step interrupted` for interrupted sessions, skipped internal message types (`model-switched`, `agent-switched`, `location-switched`, `compaction`, `revert`), reconstructed inline user image thumbnails from `md.files`, and extracted `/goal` `synthetic` `<untrusted_objective>` wrappers into clean user turns.
- **Model Pill Truncation, Pure-Image Optimistic Bubble & Nested Markdown**: Stripped redundant matching `agent/` prefixes in narrow model pills (`formatCompactModelLabel`) while keeping the `▾` caret and new-session project badge visible, enabled local preview URLs (`blob:`/`content://`) strictly for optimistic user bubbles (`allowLocalPreview`), and looped inline Markdown placeholder expansion to eliminate unexpanded `MDTOK` tokens.
- **Web/PWA QR Photo Decode**: Added Otsu histogram thresholding, `createImageBitmap` → `<img>` fallback, white canvas background fill, and larger QR matrices so photos of dark-mode monitors decode reliably on iOS PWA.
- **Windows Cross-Drive & Cold-Start Deep-Link Hardening**: Shared multi-hop `resolve_dir_safe()` across 6 host modules, waited for newly spawned WorkBuddy cold-start helper processes before re-resolving window handles, preserved `win=` title logging and `1.35s` settle timing, fixed single-line Windows attachment paths, and sanitized test fixtures.
- **WorkBuddy, Claude Desktop & Codex E2E Fixes**: Raised `.snackbar` z-index to `260`, returned honest unsupported status for Windows WorkBuddy model listing, filtered permission button labels out of Claude model detection, isolated Claude interrupt/abort rules into `host/adapters/claude.py`, protected fenced code blocks from Codex `<heartbeat>` / `<in-app-browser-context>` stripping, honored `CODEX_HOME` and `ANTIGRAVITY_BRAIN_DIR` in `reply_reader.py`, and served `HEAD /m/*` static assets with traversal protection.
- **6-Language i18n Cleanup**: Moved remaining hardcoded Chinese strings across model switching, voice capture, interactive prompts, new-session readiness, and `service_not_running` into `locales/voport_i18n.json` (synced to Android and iOS).

## [1.5.6] - 2026-12-30
### Fixed
- **Windows Anti-Misrouting & Process Safety**: Prevent `match_target_window` from matching unrelated browser/Explorer windows via title fallback when a dedicated desktop app (WorkBuddy, Codex, Antigravity, Claude Desktop, etc.) is not running; strictly return `app_not_running` instead.
- **Windows Foreground & Session Switch Verification**: Verify `GetForegroundWindow()` belongs to the target process before sending any input (`focus_failed`), add UIA sidebar session switching with Base64-safe arguments, and abort with `session_switch_unverified` whenever a generic-titled desktop window cannot confirm switching to the requested session (eliminates cross-session delivery from A to B).
- **Windows Encoding & Project Guard**: Add explicit UTF-8 decoding/encoding across Windows UIA PowerShell calls and `asr.py` transcript reads, and abort with `project_new_session_not_found` when `strict_project_new_session` fails to locate a project button.
- **Claude Desktop Electron AX & Ungrouped Fix**: Fix cold-start `AXManualAccessibility` races in `macos_injector.swift` with polling warmup, verify session switches via `AXWebArea` title, filter static `"Reply"` / `"Write your prompt to Claude"` composer placeholders, and normalize `/private/var/empty` sessions to ungrouped.

### Added
- **Claude Desktop T1 Parity & Claude Code Upgrade**: Add local `AskUserQuestion` choice-card extraction from `audit.jsonl` / `*.jsonl`, `system/status` & `result.is_error` lifecycle tracking (`failed` / `waiting_answer`), capability-driven one-tap Retry (`supports_retry`), Claude Desktop plugin skills (`skills-plugin/*/*/skills`) + `claude_desktop_config.json` MCP discovery, and built-in `goal` / `compact` slash modes.
- **i18n Error Guidance**: Add 6-language strings for `chat.session_switch_unverified`, `chat.focus_failed`, and `chat.project_new_session_not_found`.

## [1.5.5] - 2026-12-30

### Fixed
- **Windows Cross-Drive NTFS Junction Session Discovery**: Upgraded `_resolve_dir_safe()` to walk ancestor symlink/junction segments (stripping `\\?\` and `\\?\UNC\` prefixes) and wired it into `_default_agent_roots()`, `_scan_recent_files()`, and `_load_codex_thread_names()`, fixing empty session lists when `~/.codex` (or other agent directories) is mounted on another drive (`D:\`, `E:\`).
- **Compact Multi-Host QR Codes for Reliable iOS Web Scanning**: Trimmed QR `hosts=` to the primary host plus up to one Tailscale IP and one secondary LAN IP (omitting redundant `:8768`), removed center logo cutouts on dense multi-host QRs (`size >= 45`), and added a `1800px` pass plus high-contrast binarized `jsQR` fallback pass.

### Changed
- **Desktop Console Listening Addresses Layout & Cleanup**: Aligned the Refresh button with the Listening Addresses heading, converted stacked IP bars into a responsive 2-column grid, unified active badge styling across SSR and live refresh, added the missing `.badge-err` style, and removed obsolete Codex multi-account tab hooks and unused i18n keys.

## [1.5.4] - 2026-12-30

### Added
- **Intel Mac (`x86_64`) Release Build (`VoPort-macOS-x64.dmg`)**: Added a GitHub Actions matrix target on `macos-15-intel` alongside Apple Silicon (`VoPort-macOS.dmg`), targeting macOS 12.0+ (`SWIFTC_TARGET=x86_64-apple-macos12.0`), with architecture-aware auto-update selection in `host/updater.py` (closes #3).

### Fixed
- **Prevent Accidental Archiving During New-Session Creation**: Removed the unlabeled right-edge hover-button fallback in `host/macos_injector.swift`, tightened vertical row matching, restricted project-row fallback matching to exact/prefix labels, and filtered destructive labels (`archive`, `delete`, `remove`, `more`, `pin`, `rename`, etc.) on both macOS and Windows.
- **Desktop Quota Hub Stuck on "Syncing…" (#14)**: Trusted non-cross-site loopback requests from the desktop `/pair` console for `/api/quotas` and `/api/quota-providers*` without requiring legacy master tokens, stopped sending legacy master tokens from `pair_console.html`, and added explicit error + Retry UI instead of silent `catch (_) {}`.
- **Listening Addresses Inert After QR Auto-Refresh (#12)**: Preserved `data-select-host`, `role="button"`, `tabindex="0"`, active styling, `selected_host`, click handlers, and Enter/Space activation inside `renderHosts()` and `applyInfo()`.
- **Devices & Queue Stale Records & Delivery Errors (#13)**: Collapsed duplicate offline history records sharing the same device name into an expandable group, updated badge wording to distinguish online devices from historical pairing records, and surfaced `last_error` on failed queued prompts.
- **Full Reply Reader Markdown & CSS Cleanup**: Stopped bare URL matching before Markdown/CJK delimiters (fixing `**http://...**` swallowing bold text), fixed `&amp;` query-string matching in HTML `<img>`/`<a>`, supported optional titles and emphasis inside links, supported tab-indented nested lists, unified `renderMdLink()`/`applyMdEmphasis()` helpers, and removed the duplicate `.md-code-inline` override from `styles-compose.css`.

## [1.5.3] - 2026-12-29

### Fixed
- **Android WebView Bridge Deadlock & Raw i18n Keys Regression (Hotfix for v1.5.2)**:
  - Removed blocking `runOnUiThread` + `CountDownLatch` calls inside `MainActivity.NativeBridge.isTrustedBridgeCaller()`, replacing them with a non-blocking volatile `currentMainFrameUrl` updated in `onPageStarted` / `onPageFinished` so synchronous JS bridge calls (`getPref`, `setPref`, `httpRequestWithToken`, `uploadContentUri`, `pickSystemFile`, `startQrScan`) never deadlock or silently fail while keeping origin verification intact.
  - Added `NativeBridge.getI18nPackJson()` to load bundled `assets/www/i18n/voport_i18n.json` directly inside Android without re-enabling `setAllowFileAccessFromFileURLs`, fixing the regression where all Android UI labels fell back to raw i18n keys.
  - Updated `i18n.js` to read `window.NativeBridge` (falling back to legacy `window.VoPortNative` and XHR for Web/PWA and iOS).
- **Antigravity Uncategorized & Unarchived Session Cap**: Raised the unarchived Antigravity desktop session cap from 20 to 60 so uncategorized and older active project chats stay visible on mobile.

## [1.5.2] - 2026-12-29

### Added
- **Read-Only Local Document Preview Drawer (`/api/reply-doc`)**: Tap Markdown/text file links inside Full-Screen Chat to preview allowlisted local documents right on your phone without leaving the conversation, backed by strict root allowlists and sensitive-path denylists.
- **Claude Desktop `present_files` Attachment Preview**: Automatically extracts both historical and newly presented files from Claude Desktop replies so they can be previewed cleanly on mobile.

### Security
- **Deep Defense-in-Depth Hardening (Round-6 Review & Follow-Up Fixes)**: Closed cross-site rate-limit bypasses (`S1`/`S2`), enforced root allowlists & sensitive-file denylists on `/api/reply-doc` (`S4`), aligned error & authenticated CORS headers for `/api/reply-media` and `/api/reply-doc`, hardened Android JS bridge origin checks, restricted iOS `openExternalUrl` schemes, and resolved Round-6 audit items (`H2`, `M7`–`M9`, `L2`, `L7`–`L11`, `L14`, `L19`, `Origin: null`).

### Fixed
- **Codex CLI Discovery & Diagnostics on macOS & Windows**: Enriched subprocess `PATH`, expanded macOS `.app` and Windows MSIX discovery chains, captured `stderr` diagnostics, and surfaced clear error rows when Codex CLI cannot be launched.
- **Antigravity Unarchived Sessions Past 14 Days**: Preserved unarchived DB-tracked Antigravity sessions even when older than 14 days so active long-running conversations never vanish from the session list.
- **Angle-Bracket Image Links with Spaces**: Fixed Markdown reader parsing for `<path with spaces>` image and file links inside replies.

## [1.5.1] - 2026-12-29

### Added
- **Multi-Device Home Overview (Scheme C), Top-Right QR Scan & Pull-to-Refresh**: On 2+ paired computers, the Home Quotas tab now defaults to an **All Devices** overview with a **By Device / By Agent** toggle across all 4 skins (Taste / AgentPager / Impeccable / Classic). Single-account sparse devices collapse into compact horizontal summary cards, cross-device Agent views highlight the host with the most remaining quota, offline hosts stay isolated inline with partial-offline resilience, the top-right bar exposes a minimal QR scan button, and Home refresh uses damped pull-to-refresh.
- **Per-Session Delta Battle Record & Calibrated USD Pricing (`schema_version = 2`)**: Replaced cumulative cross-day `MAX` bucketing with a per-session watermark ledger (`session_usage_ledger`) so multi-day sessions only record true daily deltas, calibrated GPT-5/Codex cached input reference pricing (`$1.25 / $0.125 / $10.00` per 1M tokens), stored pure USD directly, and added automatic self-healing v1 → v2 migration preserving balance history.
- **Instant Optimistic Chat Bubbles, 64px Thumbnails & Clipboard-Free Inline Images**: Full-Screen Chat now displays an instant optimistic user bubble reconciled cleanly with desktop logs, enlarges compose thumbnails to `64×64px` with tap-to-preview lightbox and a dedicated `×` remove button, and renders uploaded attachment images inline in mobile user bubbles without touching the desktop clipboard.
- **Desktop Companion Polish**: Added instant auto-refresh of one-time QR codes after a device pairs, inline device renaming with source IP hover tooltips, mobile client version display in the paired devices list, an Open Uploads Folder shortcut, clickable Agent footer tooltips, and Auto (Recommended) ASR mirror defaults.

### Security
- **Round-6 Security Hardening & Per-Device Token Enforcement**: Patched Round-6 high, medium, and low security findings across host endpoints, enforced per-device independent tokens exclusively, split the `pair_code` exchange rate-limit bucket so valid one-time codes bypass stale-token IP limits, sanitized `client_version` / decoded client names, eliminated ghost paired devices, and isolated test state.

### Fixed
- **Windows WorkBuddy & Clipboard-Free Injection (#9)**: Added `WorkBuddy-app.exe` discovery, UIA composer focus, and clipboard-free `KEYEVENTF_UNICODE` text injection on Windows while keeping unit tests fast and cross-platform.
- **iOS Web/PWA Viewport, QR & Onboarding Reliability**: Fixed `100lvh` bottom black bar, splash status-bar seam, lingering document scrollbar, `visualViewport.offsetTop` tracking when scrolling long composer text, `renderQuotas(null)` crash on isolated Home Screen PWA storage, and connected-square ISO quiet-zone QR rendering so iOS Web/PWA `jsQR` decodes desktop QR codes 100% reliably; added Scan QR reconnect cards on unreachable hosts and 6-language PWA isolated-storage onboarding guidance.
- **Android Safe Area, Back Gesture & Keyboard Cushion**: Applied `--inset-top` safe area to the Battle Record full-page view and image lightbox, closed image/Mermaid lightboxes before Full-Screen Chat on Back gesture, and added a breathing cushion above the IME keyboard.
- **macOS Self-Updater & Codebase Hygiene**: Updated the macOS self-updater to quit the old `VoPort.app` before replacing the bundle with `ditto` and relaunching; removed retired dead code, localized remaining Settings toasts across all 6 languages, and muted Android-native-only Settings items in Web mode.

## [1.5.0] - 2026-12-28

**Big milestone! VoPort AI hits `1.5.0` — and this one is all about two things we care deeply about: reading AI answers should feel like a joy, and controlling your computer from your phone should feel rock-solid safe.**

Over the past few releases we've been shipping nonstop, and `v1.5.0` brings that whole wave of polish together into our sharpest, safest, most fun-to-use release yet.

### Highlights & Reading Experience
- **Crisp Offline Mermaid Diagrams on Your Phone**: Tired of staring at raw `mermaid` code blocks when your Agent draws an architecture graph or sequence diagram? VoPort now renders Mermaid diagrams completely offline right inside Full-Screen Chat — tap any diagram to jump into a fullscreen pinch-to-zoom & pan viewer with true SVG layout resizing (so every box and arrow stays Retina-sharp instead of turning into a blurry zoomed bitmap!).
- **Polished 6-Language Experience Everywhere**: Cleaned up every last untranslated wallet label (`Trial` / `Pay-as-you-go`), Settings subpage header, and Reader copy/send toast so switching languages feels genuinely native from top to bottom.

### Security Built for Real Peace of Mind
- **One-Time QR Pairing & Per-Device Independent Tokens**: Scanning a QR code now exchanges a short-lived, single-use `pair_code` for a dedicated per-phone access token — revoke one phone anytime without kicking off your other devices.
- **Zero-Idle Expiring QR & Cleaner Desktop Console**: No more plaintext tokens sitting on screen and no more background QR polling. Expired QR codes gently frost over in both light and dark mode until you tap to refresh; UDP broadcast chatter is turned off, `401` brute-force rate-limiting is on, and media endpoints require proper header authentication.
- **Clipboard-Free macOS Message Injection**: Normal text messages on macOS are now typed cleanly via `CGEvent` Unicode without ever touching your system clipboard — say goodbye to stale clipboard snippets accidentally getting pasted into the wrong chat!

### Desktop Companion Polish
- **Persistent Paired Devices with Live Presence**: Your paired phones now stay cleanly remembered across desktop restarts with live green online / muted offline status dots.
- **Dedicated About & Updates Tab**: Split System & Version into its own clean **About & Updates** sidebar tab and trimmed redundant tray menu clutter so the desktop app feels calm and effortless.

## [1.4.9] - 2026-12-28

### Security
- **Localhost CSRF, SVG CSP & Android WebView Hardening**: Hardened local-only endpoints against cross-site request forgery, added strict CSP headers for served SVG media, and tightened Android WebView security settings in `MainActivity.java`.

### Fixed
- **Non-Destructive Immediate Steer Across All Agents**: Changed `AgentAdapter.steer_submit_shortcut()` default to `"enter"` (with explicit `"enter"` on `CodexAdapter` and `"alt+enter"` on `AntigravityAdapter`), added timer-wait `Option+Return` steer handling, and recorded `steer_enter` strategy in `host/macos_injector.swift`, so clicking **Send Now** on queued messages in Codex, WorkBuddy, WorkBuddy AI, CodeBuddy, Claude Desktop, and Antigravity sends immediately without cancelling the active turn first.
- **Claude / Claude Desktop Auto-Compaction & OpenCode Reader**: Added `ClaudeCodeAdapter` alongside `ClaudeDesktopAdapter` in `host/adapters/claude.py` and a unified `AgentAdapter.is_internal_user_event()` hook to filter Claude's internal auto-compaction summaries in Full-Screen Chat and session previews; hardened OpenCode full-reply reading in `host/reply_reader.py`.
- **Single-Account Codex Cleanup & Docs Sync**: Removed unreachable `_refresh_codex_custom_profiles`, legacy `/api/codex-accounts` routes, and dead JS in `host/pair_console.html`; updated `README.md` / `README.zh-CN.md` for always-on access tokens and skipped missing-font / missing-ASR-model tests cleanly on Linux runners.

## [1.4.8] - 2026-12-27

### Added
- **Non-Destructive Immediate Steer for Antigravity**: Added `Option+Return` (macOS) / `Alt+Enter` (Windows) immediate steer submission for Antigravity so queued prompts can be injected immediately without cancelling the active turn, alongside deduplication for concurrent steer requests on the same `queue_id`.
- **Full-Screen Chat Interactive Choice Card & Codex `request_user_input` Support**: Mounted and live-polled the interactive choice/approval card directly inside Full-Screen Chat, parsed Codex `request_user_input` tool prompts, and localized running tool step indicators.

### Fixed
- **Full-Screen Chat `+` Tray & Queue Action Reliability**: Stopped the 3-second live polling loop from auto-closing the open `+` attachment/mode tray in Full-Screen Chat, and fixed click handling for queued message Cancel / Steer actions.
- **Interrupt-First Steer & Localized Stop Matching**: Improved `--interrupt-first` desktop injection with bottom-half Stop button fallback, idle wait loops, and localized Antigravity Cancel/Stop button matching on macOS.
- **Codex Scheduled Automation Replies**: Preserved `<heartbeat><message>` replies from Codex scheduled automation runs when no outer prose is present.
- **Security & Codebase Cleanup + CI Reliability**: Removed legacy no-auth / disable-token remnants and dead code while syncing bilingual desktop UI copy; mocked `ensure_helper_built` in `ChatInjectorTests` for Linux/Windows CI runners and updated the Chromium E2E pairing-link test to target `#pastePairLinkBtn`.

## [1.4.7] - 2026-12-27

### Fixed
- **Codex Memory Citation Cleanup**: Stripped Codex internal `<oai-mem-citation>...</oai-mem-citation>` metadata blocks (including unclosed trailing tags during streaming) from assistant replies across live rollout reads (`host/adapters/codex.py`) and SQLite thread history fallbacks (`host/reply_reader.py`) while keeping fenced code blocks intact.
- **Resilient Self-Updater Downloads**: Added `Content-Length` completeness checks and automatic retries with backoff in `host/updater.py` (`download_verified_asset`) so truncated GitHub Release downloads retry cleanly and surface clear incomplete-download errors instead of misleading SHA-256 mismatches.
- **Full-Screen Chat Markdown Fenced Code & Inline Backtick Parsing**: Replaced naive `split(/```/)` in `renderSimpleMarkdown()` with CommonMark line-start fenced code block parsing (supporting 3+ backticks) and exact-length multi-backtick inline code spans in `formatInlineMd()`, preventing inline triple backticks from swallowing the rest of a reply into a code block.

## [1.4.6] - 2026-12-26

### Added
- **Single Universal QR Pairing & Photo-QR / Paste-Link Onboarding**: Unified the desktop `/pair` console into a single universal QR code (`http://<ip>:<port>/m/#token=...&name=...&os=...&hosts=...`) compatible with both mobile cameras (for instant Web/PWA access) and the VoPort mobile app; added offline `jsQR` photo/gallery QR decoding for iOS & Web browsers and one-tap **Paste Link / Manual** pairing.
- **Battle Record Analytics**: Added a full-screen cross-device compute value & balance runway view (`/api/battle-record?days=180`) with a Top-6 radar chart, 180-day activity heatmap, 30-day trend bar chart, real Agent icons on the cross-device account leaderboard, and offline cache fallback.
- **Full-Screen Chat Live Perception & Swipeable Multi-Image Lightbox**: Added live thinking status, silent auto-refresh, a floating "New reply ↓" pill when scrolled up, an in-app background completion banner for other sessions, a back-button unread count badge, and per-message swipeable image lightbox gallery navigation with slide counters and keyboard/arrow controls.
- **Unified macOS Desktop Console & Quota Hub**: Upgraded the macOS desktop console to a true unified frameless titlebar with native traffic lights, inline top-right language picker popover (60+ synced ZH/EN keys) & light/dark toggle, zero-scrollbar Connect home with hover-QR APK download bar, and a streamlined **Quota Hub** displaying all locally recognized accounts alongside compliant pay-as-you-go **+ Add API** balance providers.
- **Full-Screen Settings, Full-Screen Activity & Drag-to-Reorder Computers**: Hid the redundant global top bar on both the Settings and Activity tabs (preserving safe-area insets), added 6-dot handle drag-to-reorder for multi-computer lists, replaced native `<select>` filters on Activity with clickable status pills + a custom device Bottom Sheet, and consolidated expanded Activity card actions into a single mode-aware **Enter Chat** button.
- **Always-On Access Token Security & 401 Re-Pair Guidance**: Enabled persistent auto-generated 256-bit access tokens by default on startup, permanently disabled `/api/pair-disable` (`403`), removed unauthenticated LAN blind-scan pairing from mobile Settings, and added localized 6-language `401` re-pair prompts whenever a host token is rotated or newly enabled.

### Fixed
- **Multi-Agent Targeted Stop & Send-Target Locking**: Locked Full-Screen Chat text and voice sends strictly to the open session (`readerSessionMeta`), forwarded `session_title` across all adapters for targeted Stop generation, and synced history/voice backfills cleanly into the full-screen draft input.
- **Offline Device Switch Isolation & Quota Card Demotion**: Immediately switched skin and cleared previous host quotas/sessions when switching to an offline or `401` computer (preventing stale UI bleed-through), demoted no-quota engines cleanly to compact shortcuts across all 4 Home skins, and fixed Android hardware Back button z-order across all drawers and modals.
- **Real-Browser Visual E2E & Hardware E2E Gates**: Added 16 Chromium visual geometry/interaction E2E tests (`host/test_visual_e2e.py`) wired into CI and a 7-step Pixel hardware E2E suite (`android/test_android_device_e2e.py`).

## [1.4.5] - 2026-12-26

### Added
- **Full 3-Pack Web Audio Sound Effects & iOS Safari/PWA Playback**: Ported all 3 built-in sound packs (`8-Bit Arcade`, `Zen Glass`, `Sci-Fi Console`) to Web Audio with an iOS Safari singleton unlock and in-memory PCM WAV synthesis via `HTMLAudioElement` so notification chimes play reliably on iPhone Safari and Home Screen PWAs.
- **Full-Screen Chat Scroll-to-Bottom Button**: Added a floating downward arrow button (`↓`) centered above the composer whenever the user scrolls up to read older turns, allowing one-tap smooth return to the latest reply across all 4 skins.
- **Full-Screen Chat Live Stop, Inline Retry, Per-Reply Copy & Timestamps**: Added a live **■ Stop** button inside the full-screen composer pill while running, an inline **↻ Retry** bar above the composer when an Antigravity turn fails, and compact per-reply timestamps (`HH:MM` / `MM-DD HH:MM`) with a one-tap Copy icon beneath every assistant reply.
- **Automated CHANGELOG Extraction in Release Workflow**: Added `packaging/extract_release_notes.py` and updated `.github/workflows/release.yml` so every GitHub Release automatically displays its version-specific changelog notes with a collapsible Downloads & Quick Start drawer.
- **Extracted Desktop `/pair` Template & Expanded CI Coverage**: Extracted the desktop pairing console into `host/pair_console.html` for cleaner maintainability and expanded `.github/workflows/ci.yml` to run `test_adapters`, `test_session_monitor`, `test_i18n`, `test_sounds`, `test_cli_discovery`, plus a dedicated Node.js `frontend-tests` job for `android/test_frontend_logic.mjs`.

### Fixed
- **Security — DNS Rebinding, `/api/reply-media` Allowlist & Security Headers**: Validated the `Host` header against localhost values (`localhost`, `127.0.0.1`, `[::1]`) in `is_localhost_request()` (rejecting missing `Host` headers) to block DNS rebinding on local-only endpoints; enforced token authentication and a reply-referenced/uploads path allowlist on `/api/reply-media` while removing wildcard `Access-Control-Allow-Origin: *`; added `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, and `HEAD` support across `/m`, `/pair`, and manifest endpoints, documented in `SECURITY.md`.
- **iOS Web/PWA Full-Screen Chat Top Bleed-Through & Toast Layering**: Stopped applying `visualViewport.offsetTop` to `#replyReaderDrawer` and locked `html/body` overscroll while full-screen chat is open; raised toast `z-index` above Full-Screen Chat (`z-index: 90`) and added localized `app_not_running` prompts across all 6 languages.
- **Electron / WebView & Claude Desktop Session Targeting**: Generalized session URL matching across all Electron/WebView agents (preferring internal app `AXWebArea` over embedded browser tabs), matched `/cowork/local_<uuid>` URLs for Claude Desktop, resolved Claude Desktop Space/Project names from `spaces.json`, and fixed cross-platform `claude-desktop` data roots.
- **Agent Monitor & Injector Hardening**: Filtered leaked WorkBuddy automation sessions, added reply timestamps for DeepSeek Harness (`dsh`) & Hermes, marked `dsh` as targetable, fixed double `JSON.stringify` in `retryDesktopSession`, marked transient pasteboard writes and tightened the paste race window in `macos_injector.swift`, and fixed `UPLOADS_DIR`, upload hash collision, and blob draft stripping edge cases.

## [1.4.4] - 2026-12-26

### Added
- **Unified Compact 4-Skin Balance Ledger**: Consolidated currency and credit balances (DeepSeek, WorkBuddy, WorkBuddy AI, custom relays) into a single compact, skin-native ledger beneath rate-limit cards across all 4 skins (`Taste`, `AgentPager`, `Impeccable`, `Racing`) with right-aligned tabular numerals, zero nested boxes, zero fake progress bars, neutral display for positive balances, and full-row tap-to-chat.
- **Safe Scoped Reading Font Size (`--read-scale`)**: Added a 4-stop reading font size selector (`Compact`, `Standard`, `Large`, `XL`) in Mobile Settings with live preview plus quick `A-` / `A+` buttons in the Full Reply Reader header, strictly scoped to flowing reading text and draft input so navigation chrome, dials, and balance ledgers never overflow.
- **Antigravity Failed-Turn One-Tap Retry**: Added `--click-retry` in `macos_injector.swift`, `POST /api/sessions/retry` in `mobile_server.py`, and a `↻ Retry` action button on failed Antigravity session cards and the Full Reply Reader footer.
- **Resizable Desktop Console & Tray Diagnostics**: Unlocked `resizable=True` (`min_size=(680, 520)`, default `920×660`) with persisted window dimensions (`~/.voport/ui_window_state.json`), reorganized the desktop `/pair` console into 4 sidebar views with live badges and bilingual `EN / ZH` switcher, fixed dark-mode hardcoded text colors, and added **Restart Bridge** and **Open Logs Folder** actions.
- **Host-Managed Queue Persistence Across Restarts**: Atomically persisted queued prompts to `~/.voport/hosted_queues.json` so restarting or upgrading the bridge server automatically restores pending items without losing messages.
- **Per-Reply Copy Button & Timestamps in Full-Screen Chat / Reader**: Exposed per-turn Unix timestamps (`ts`) from `host/reply_reader.py`, replaced the top-right `⋯` "Copy latest reply" menu item with a compact footer below every assistant reply showing its reply timestamp (`HH:MM` or `MM-DD HH:MM`) and a one-tap Copy icon button for copying any individual reply.
- **Full-Screen Chat Stop & Retry Controls**: Added a live red **■ Stop** button directly inside the full-screen composer pill whenever the active session is running (with confirmation modal, also fixing a `t` variable shadowing bug in `openStopConfirmModal`) and an inline **↻ Retry** action bar directly above the full-screen composer whenever an Antigravity session fails.
- **Scoped Settings Directory & Responsive Split Layout (Scheme B)**: Replaced the crowded top 4-tab bar in Mobile Settings with a clean scoped directory: **My Computers** at top (tap a computer to switch active host, or tap `Skins & Agents ›` for an all-in-one per-computer page combining connection details, rename/delete with confirmation dialog, per-host Agent roster, and per-host Skin & Theme), followed by **Global Preferences** (`Display & Language`, `Chat & Input`, `Notifications & Sound`, `General & Device`) and **About & Updates** with live summary values, automatic red-dot update badges, and a GitHub ★ Star support card (also added to the Desktop `/pair` console).
- **Fixed Mobile GitHub Update Check & Button Styling**: Replaced undefined `getDeviceBaseUrl()` with `state.activeBaseUrl` plus direct GitHub Releases API check, added styled tactile buttons for Check/Install Update, and added silent background release checks that surface a red dot when a newer version is available.
- **Dual Input Modes (Immersive Chat default & Inline List)**: Renamed input modes to **Immersive Chat** (now default) and **Inline List**, strictly isolated both modes (in Immersive Chat, the session list stays clean without expanding cards or showing a bottom compose box), and added a live queued-messages bar directly above the full-screen composer with one-tap Steer and Cancel actions.
- **Per-Session Draft Isolation**: Draft text, attached images, and selected skills/modes are now saved independently per `(device, agent, session)` so switching sessions never leaks or mis-sends drafts, with a subtle `[Draft]` badge on session cards.
- **Attachment Upload Progress & SHA-256 Deduplication**: Added real-time upload progress bars on attachment thumbnails plus client/server SHA-256 deduplication backed by `~/.voport/voport.db` (`upload_hashes` table + `GET /api/attachments/check`) for instant zero-byte reuse of previously uploaded images.
- **Built-in SQLite Quota Store (`~/.voport/voport.db`) & Relay/Provider Balance Center**: Added `host/quota_store.py` (WAL SQLite, zero external deps) supporting 5 built-in templates (**DeepSeek**, **OpenRouter**, **SiliconFlow**, **One API / New API**, and **Custom HTTP JSON**) with local-only key storage, masked API responses, live connection test, desktop `/pair` + mobile management UI, and automatic Balance Ledger integration across all 4 skins.
- **Long-press drag-to-reorder on Mobile & Web Agent Rail**: Long-press any Agent icon on the left switcher rail with haptic feedback and drag vertically to customize display order, persisted locally across restarts on both native apps and mobile/desktop web browsers.
- **Codex 5-hour / dual-window quota layout**: Upgraded `splitQuotaWindows()` and all 4 Home skins (`Taste`, `AgentPager`, `Swiss`, `Classic`) so Codex Free/Basic 5h-only accounts show accurate `5h` labels/countdowns and Codex Plus/Team/Pro dual-window (`5h + 7d`) accounts render symmetric dual dials in the default Rings skin (plus rate-limit warning pill when exhausted).
- **DeepSeek Harness (`dsh`) live balance & WorkBuddy / WorkBuddy AI balances**: Added `host/deepseek_quota.py` to discover standard DeepSeek `sk-` API keys and query live balance with persistent snapshot caching, integrated alongside WorkBuddy (China) and WorkBuddy AI (International).
- **Rich GFM Markdown rendering in Full Reply Reader**: Added horizontally scrollable GFM tables with column alignment, code block header bars with language labels + one-tap Copy + diff `+`/`-` line highlighting, `h1`–`h6` headings, `<hr>` dividers, distinct ordered (`<ol>`) / unordered (`<ul>`) / nested / task-checkbox (`- [x]`) lists, merged multi-line blockquotes with GitHub-style `[!NOTE]`/`[!TIP]`/`[!IMPORTANT]`/`[!WARNING]`/`[!CAUTION]` callouts, strikethrough (`~~`), italics (`*`), and angle-bracket local path links (`[title](</path/to/file>)`) styled consistently across all 4 skins in light and dark modes.

### Fixed
- **Antigravity AX False-Positive Choice Prompts**: Filtered localized feedback buttons (Good/Bad response) and IDE diff view toggles (`Display the source diff` / `Display the rich diff`) in `macos_injector.swift`, added vertical stacking geometry checks, and restricted Antigravity AX fallback to genuine approval dialogs.
- **AgentPager Pixel `Muse` Icon & Fallback**: Added missing 16×16 pixel-art `assets/icons/pixel/muse.svg` and added `onerror` fallback to regular vector icons in `iconHtml()`.
- **Claude Desktop (`claude-desktop`) session discovery**: Scan both `Claude` and `Claude-3p` data directories (`local-agent-mode-sessions` + `claude-code-sessions`), merge `local_<uuid>.json` metadata (titles, `userSelectedFolders` project grouping, canonical session IDs) with `<short8>/audit.jsonl`, handle `command_lifecycle` / `result` completion events, and support full-reply expansion for `audit.jsonl`.
- **DeepSeek Harness (`dsh`) session discovery**: Read `~/.dsh/storages/session_projcache/sessions/session-*.json` and `workspace.json` (in addition to plain `*.jsonl` fallback) so DeepSeek Harness desktop sessions, titles, project grouping, live running/waiting states, and full-reply turns appear on mobile.

## [1.4.3] - 2026-12-25

### Added
- **Redesigned Desktop `/pair` Console (v2 Left-Sidebar Layout)**: Reorganized the desktop companion console into 3 calm sidebar views (`Connect Phone`, `Devices & Queue`, `Host Settings`) with pure adaptive VoPort vector branding, real installed Agent icons, Telegram-style rounded QR codes, and a dedicated Android APK download bar.
- **Dynamic Agent Discovery & Manual Rescan**: The desktop bridge now passively rescans installed Agents every 60 seconds (covering both `/Applications` and `~/Applications` on macOS plus Windows paths/Registry/processes, no login required), exposes `POST /api/agents/rescan`, and adds a one-tap **Rescan** button in Mobile Settings → Agent Management.
- **Expanded Desktop Agent Detection**: Added independent detection for **WorkBuddy AI** (international, `com.workbuddy.workbuddy-ai`, #7), **Muse** (`com.meta.endo`), and **Grok Bot** (`com.anysphere.sand`).
- **Zero-Device First-Launch Onboarding**: When no paired computer exists yet, the mobile UI now shows a clean neutral `No device paired` status pill and a dedicated onboarding card (3-step guide, prominent `Scan to Connect Computer` CTA, manual address entry, desktop download guide modal, and actionable Wi-Fi/firewall troubleshooting on connection failure) across all 4 skins, light/dark modes, and 6 languages.
- **Desktop `/pair` Android APK Download QR**: Added a subtle collapsible "Download latest Android APK" QR drawer beneath the main Web/App QR card pointing directly to GitHub Latest Releases so new Android users can grab the APK without cluttering the primary pairing QR.

### Fixed
- **Mobile In-App Update Button**: Fixed `$("#btnCheckUpdate")` selector typo in `app.js` (where `$` is `document.getElementById`) that prevented the Check/Install Update buttons from responding to taps.
- **Android WebView 83 Compatibility (#1)**: Replaced `String.prototype.replaceAll` in `i18n.js` (with a safe polyfill) and registered an early boot-splash fail-safe timer so older Android System WebView builds never freeze on the blue splash screen.
- **macOS Packaged `VoPort.app` Injector Lookup (#2)**: Resolved bundled `voport-injector` under `sys._MEIPASS/host/bin/` (and `Contents/Frameworks/host/bin/`) in `host/chat_injector.py` instead of looking only in `Contents/Frameworks/bin/`, and retained transient hosted-queue dispatch failures with bounded retries instead of silently dropping items.
- **Windows Targeted Session Routing Signature (#4)**: Accepted `deeplink_url` and `project_hint` in `WindowsChatInjector.inject_target()` (opening valid `codex://` deep links safely on Windows) to eliminate `unexpected keyword argument 'deeplink_url'` errors.
- **Multi-NIC Web Pairing IP Selector (#5)**: Added `?host=<ip>` selection support to `/api/pair` and made network address rows on desktop `/pair` clickable so multi-homed hosts can switch the Web PWA QR code and URL to any reachable LAN or Tailscale address.
- **Windows DeepSeek Harness Desktop Discovery (#6)**: Added Windows GUI install paths, Registry lookup keywords, running-process detection, and macOS `.app` path for DeepSeek Harness (`dsh`).
- **Codex Scheduled Task (`automation_run` / `<heartbeat>`) Turns**: Parsed `response_item(type="function_call_output", name="automation_run")` into standalone Scheduled Task turns in `reply_reader.py` so scheduled prompts appear cleanly and no longer merge consecutive AI replies together, and stripped trailing `<heartbeat>...</heartbeat>` metadata blocks from Codex assistant replies.
- **Host-Managed Queue Premature Dispatch & Stuck Drafts**: Fixed `_is_target_busy()` reading stale session cache, added a 3s post-send busy grace window and 2-poll consecutive-idle debounce in `dispatch_due_hosted_queues()`, and added an atomic `--require-idle` pre-paste composer check in `macos_injector.swift` that aborts without pasting (`target_session_busy`) and re-queues the message at the head if the desktop app is still generating.
- **macOS Codex Project-Targeted New Session**: Switched project-scoped new-session lookup in `macos_injector.swift` to sidebar-first DFS with right-pane spatial pruning so huge open chat transcripts no longer exhaust the AX node budget, and added a strict `project_new_session_not_found` guard so multi-project windows never silently fall back to global `Cmd+N` into the wrong default project.
- **Codex Full-Reply User Attachment Cleanup**: Stripped Codex Desktop's internal `# Files mentioned by the user: ... ## My request:` wrapper and raw `<image ...></image>` tags in `host/adapters/codex.py` (condensing non-image attachments to a compact `📎 <filename>` line while keeping inline rendered images intact).

## [1.4.2] - 2026-12-23

### Added
- **Zero-Install iOS & Browser Web PWA (`/m/`)**: The desktop companion now serves the full offline mobile UI at `http://<PC-IP>:8768/m/` with `manifest.webmanifest`, `#token=` auto-pairing, browser photo/file upload (`/api/attachments/upload-raw`), iOS Safari Dynamic Island & virtual keyboard adaptation, and per-browser client revocation.
- **Dual QR Pairing Console**: Desktop `/pair` now offers one-click switching between **App QR** (`voport://`) and **iOS / Browser Zero-Install QR** (`http://<PC-IP>:8768/m/#token=...`).
- **Illustrated iOS Setup Guide**: Added a 4-step visual "Add to Home Screen" guide in `README.md` and `README.zh-CN.md` (iOS users can use the built-in Web PWA directly with zero Xcode signing).

### Changed
- **Default Dark Theme Refresh (Midnight Obsidian)**: Updated the default `Taste` skin dark mode from forest green to a clean, universal Midnight Obsidian (`#0B0D11` / `#14171E`) palette with cerulean blue accents.
- **Cleaner Grouped Session Titles**: Stripped redundant `<Project> · ` prefixes from session cards inside project folders to maximize narrow-screen readability.
- **Full-Reply Reader Spacing**: Removed the inherited `56vh` height cap and double bottom inset padding so the Reader adapts cleanly across all phone screen heights.

### Fixed
- **macOS Sidebar Session Switching**: Fixed Antigravity long-title truncation & project-header collisions, and fixed Codex desktop SPA routing (`app://-/index.html`) being misclassified as a verifiable URL route.
- **Android IME Keyboard Layout**: Removed global `min-height: 100dvh` on `.app-shell` so the Android soft keyboard reliably lifts the composer box into view.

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
