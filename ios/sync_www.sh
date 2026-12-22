#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SRC_WWW="$ROOT/android/app/src/main/assets/www"
DST_WWW="$ROOT/ios/VoPort/www"
I18N_SRC="$ROOT/locales/voport_i18n.json"
MANIFEST="$ROOT/android/app/src/main/AndroidManifest.xml"
INFO_PLIST="$ROOT/ios/VoPort/Info.plist"

echo "[ios] Syncing unified 6-language pack..."
mkdir -p "$SRC_WWW/i18n"
cp "$I18N_SRC" "$SRC_WWW/i18n/voport_i18n.json"

echo "[ios] Syncing offline web bundle -> ios/VoPort/www ..."
rm -rf "$DST_WWW"
mkdir -p "$DST_WWW"
cp -R "$SRC_WWW/"* "$DST_WWW/"

# Keep iOS AppIcon in sync with primary cerulean icon (ensure 1024x1024)
ICON_SRC="$SRC_WWW/assets/icons/app-icon-cerulean.png"
ICON_DST="$ROOT/ios/VoPort/Assets.xcassets/AppIcon.appiconset/AppIcon.png"
if [ -f "$ICON_SRC" ]; then
  if command -v sips >/dev/null 2>&1; then
    sips -z 1024 1024 "$ICON_SRC" --out "$ICON_DST" >/dev/null
  else
    cp "$ICON_SRC" "$ICON_DST"
  fi
fi

# Sync versionName & versionCode from AndroidManifest.xml -> Info.plist
VER_NAME=$(grep -oE 'android:versionName="[^"]+"' "$MANIFEST" | head -n1 | sed -E 's/.*"([^"]+)"/\1/' || true)
VER_CODE=$(grep -oE 'android:versionCode="[^"]+"' "$MANIFEST" | head -n1 | sed -E 's/.*"([^"]+)"/\1/' || true)
if [ -n "$VER_NAME" ] && [ -n "$VER_CODE" ] && [ -x /usr/libexec/PlistBuddy ]; then
  /usr/libexec/PlistBuddy -c "Set :CFBundleShortVersionString $VER_NAME" "$INFO_PLIST"
  /usr/libexec/PlistBuddy -c "Set :CFBundleVersion $VER_CODE" "$INFO_PLIST"
  echo "[ios] Synced version -> v$VER_NAME (Build $VER_CODE)"
fi

echo "[ios] Sync complete."
