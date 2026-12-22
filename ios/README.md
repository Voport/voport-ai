# VoPort AI — Native iOS Client

This directory contains the native iOS companion app (`Swift` + `WKWebView`, iOS 15.0+, Bundle ID `com.voport.app`). It shares the unified offline web bundle from `android/app/src/main/assets/www/` and `locales/voport_i18n.json`, implementing the same `window.AiPassportNative` bridge on iOS:

- `URLSession` LAN / Tailscale HTTP proxy (bypasses WebView CORS restrictions)
- `AVFoundation` native QR code scanner for instant pairing
- `AVAudioRecorder` 16 kHz mono 16-bit PCM offline voice recording & upload
- LAN UDP `:8769` host discovery
- `UNUserNotificationCenter` local notifications & app icon badge
- Photo library / Files attachment picker, haptics, battery telemetry, fullscreen desk mode orientation & wake-lock

---

## Prerequisites

1. Install **Xcode** from the Mac App Store (launch once to accept licenses and finish iOS SDK setup).
2. Whenever web assets or locales are updated, run the sync script (also executed automatically during Xcode builds):
   ```bash
   bash ios/sync_www.sh
   ```

---

## Option A: Direct Install with a Free Apple ID (USB)

1. Connect your iPhone to your Mac via USB, tap **Trust This Computer**, and enable **Settings → Privacy & Security → Developer Mode** on your iPhone (requires a reboot).
2. Open `ios/VoPort.xcodeproj` in Xcode.
3. Select the **VoPort** project → **VoPort** target → **Signing & Capabilities**:
   - Check **Automatically manage signing**;
   - Select your Apple ID under **Team** (or click `Add an Account…`);
   - If the Bundle Identifier is already claimed, change `com.voport.app` to your own unique ID (e.g. `com.yourname.voport`).
4. Choose your connected iPhone as the run destination and press **⌘R** to build and install.
5. On first launch, trust your developer certificate under **Settings → General → VPN & Device Management**.

> Note: Apps signed with a free personal Apple ID expire after **7 days**. Reconnect via USB and press **⌘R** to renew without losing app data.

---

## Option B: TestFlight & App Store Distribution

1. Enroll in the **Apple Developer Program** (\$99/year) and create an app record in **App Store Connect** matching your Bundle ID.
2. Select your paid developer **Team** under **Signing & Capabilities**.
3. Set the run destination to **Any iOS Device (arm64)**.
4. Choose **Product → Archive** from the Xcode menu bar.
5. In the Organizer window, click **Distribute App → TestFlight & App Store → Upload** (`Info.plist` already sets `ITSAppUsesNonExemptEncryption = false`).
6. Once processing completes (~5–10 minutes), install via Apple's **TestFlight** app (builds remain valid for **90 days** and can be submitted directly to the App Store).
