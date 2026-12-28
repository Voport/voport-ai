#!/usr/bin/env bash
# Build macOS menu-bar app bundle (`VoPort.app`) and compressed `.dmg`.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/../.." && pwd)"
PACKAGING_DIR="$ROOT_DIR/packaging"
SPEC_FILE="$PACKAGING_DIR/pyinstaller.spec"
DEFAULT_VERSION="1.3.41"
if [ -f "$ROOT_DIR/VERSION" ]; then
  DEFAULT_VERSION="$(tr -d '[:space:]' < "$ROOT_DIR/VERSION")"
fi
VERSION="${VERSION:-${VOPORT_VERSION:-${AI_PASSPORT_VERSION:-$DEFAULT_VERSION}}}"
VERSION="${VERSION#v}"
OUT_DIR="${OUT_DIR:-$ROOT_DIR/dist/macos}"
WORK_DIR="$ROOT_DIR/build/pyinstaller-macos"
DIST_PYI="$ROOT_DIR/dist/pyinstaller-macos"
DMG_STAGING="$ROOT_DIR/build/dmg-staging"

if [ -n "${PYTHON_BIN:-}" ]; then
  PY="$PYTHON_BIN"
elif [ -x "$ROOT_DIR/.venv/bin/python" ]; then
  PY="$ROOT_DIR/.venv/bin/python"
else
  PY="$(command -v python3)"
fi

if [ "$(uname -s)" != "Darwin" ]; then
  echo "Error: packaging/macos/build_macos.sh must be run on macOS." >&2
  exit 1
fi

ARCH="$("$PY" -c 'import platform; print(platform.machine())')"
case "$ARCH" in
  x86_64) DMG_NAME="VoPort-macOS-x64.dmg" ;;
  arm64) DMG_NAME="VoPort-macOS.dmg" ;;
  *) echo "Unsupported macOS architecture: $ARCH" >&2; exit 1 ;;
esac
echo "==> Building VoPort v${VERSION} for macOS ($ARCH)"
echo "    Python: $PY"

if [ "${INSTALL_DEPS:-0}" = "1" ]; then
  echo "[1/5] Installing desktop dependencies and PyInstaller..."
  "$PY" -m pip install --upgrade pip
  "$PY" -m pip install -r "$PACKAGING_DIR/requirements-desktop.txt" "pyinstaller>=6.0.0"
else
  echo "[1/5] Verifying PyInstaller availability..."
  if ! "$PY" -m PyInstaller --version >/dev/null 2>&1; then
    echo "Error: PyInstaller is not installed for $PY." >&2
    echo "Run: $PY -m pip install -r packaging/requirements-desktop.txt pyinstaller" >&2
    echo "Or rerun with INSTALL_DEPS=1" >&2
    exit 1
  fi
fi

# Pre-compile macos_injector.swift so the .app works even without Xcode Command Line Tools.
SWIFT_SRC="$ROOT_DIR/host/macos_injector.swift"
HELPER_BIN="$ROOT_DIR/host/bin/voport-injector"
if [ -f "$SWIFT_SRC" ] && command -v swiftc >/dev/null 2>&1; then
  echo "[2/5] Pre-compiling macos_injector.swift -> host/bin/voport-injector..."
  mkdir -p "$ROOT_DIR/host/bin"
  swiftc -O "$SWIFT_SRC" -o "$HELPER_BIN"
else
  echo "[2/5] Skipping swiftc pre-compile (swiftc unavailable or source missing)."
fi

echo "[3/5] Running PyInstaller (slim bundle without models/)..."
rm -rf "$WORK_DIR" "$DIST_PYI"

# Generate crisp multi-resolution macOS .icns from our official app icon PNG
ICON_SRC="$ROOT_DIR/android/app/src/main/assets/www/assets/icons/app-icon-cerulean.png"
ICNS_PATH="$ROOT_DIR/build/VoPort.icns"
ICONSET_DIR="$ROOT_DIR/build/VoPort.iconset"
if [ -f "$ICON_SRC" ] && command -v sips >/dev/null 2>&1 && command -v iconutil >/dev/null 2>&1; then
  rm -rf "$ICONSET_DIR" "$ICNS_PATH"
  mkdir -p "$ICONSET_DIR"
  for sz in 16 32 128 256 512; do
    sips -z "$sz" "$sz" "$ICON_SRC" --out "$ICONSET_DIR/icon_${sz}x${sz}.png" >/dev/null 2>&1
    dbl=$((sz * 2))
    sips -z "$dbl" "$dbl" "$ICON_SRC" --out "$ICONSET_DIR/icon_${sz}x${sz}@2x.png" >/dev/null 2>&1
  done
  iconutil -c icns "$ICONSET_DIR" -o "$ICNS_PATH"
  rm -rf "$ICONSET_DIR"
  echo "    Generated macOS icon: $ICNS_PATH"
fi

VOPORT_VERSION="$VERSION" VOPORT_ICON_ICNS="${ICNS_PATH}" "$PY" -m PyInstaller \
  --noconfirm \
  --clean \
  --workpath "$WORK_DIR" \
  --distpath "$DIST_PYI" \
  "$SPEC_FILE"

APP_BUNDLE="$DIST_PYI/VoPort.app"
if [ ! -d "$APP_BUNDLE" ]; then
  echo "Error: Expected app bundle not found at $APP_BUNDLE" >&2
  exit 1
fi

# Ensure Info.plist contains LSUIElement=true and AppleEvents/LocalNetwork usage descriptions.
INFO_PLIST="$APP_BUNDLE/Contents/Info.plist"
if command -v /usr/libexec/PlistBuddy >/dev/null 2>&1 && [ -f "$INFO_PLIST" ]; then
  /usr/libexec/PlistBuddy -c "Delete :LSUIElement" "$INFO_PLIST" >/dev/null 2>&1 || true
  /usr/libexec/PlistBuddy -c "Add :LSUIElement bool true" "$INFO_PLIST"
  /usr/libexec/PlistBuddy -c "Set :CFBundleShortVersionString $VERSION" "$INFO_PLIST" 2>/dev/null \
    || /usr/libexec/PlistBuddy -c "Add :CFBundleShortVersionString string $VERSION" "$INFO_PLIST"
fi

echo "[4/5] Signing app bundle..."
SIGN_ID="${MACOS_CODESIGN_IDENTITY:--}"
if command -v codesign >/dev/null 2>&1; then
  codesign --force --deep --sign "$SIGN_ID" "$APP_BUNDLE"
fi

test "$(lipo -archs "$APP_BUNDLE/Contents/MacOS/VoPort")" = "$ARCH"
if [ -f "$HELPER_BIN" ]; then
  lipo "$APP_BUNDLE/Contents/Frameworks/host/bin/voport-injector" -verify_arch "$ARCH"
fi
codesign --verify --deep --strict "$APP_BUNDLE"

echo "[5/5] Creating compressed DMG via hdiutil..."
mkdir -p "$OUT_DIR"
rm -rf "$DMG_STAGING"
mkdir -p "$DMG_STAGING"
cp -R "$APP_BUNDLE" "$DMG_STAGING/"
ln -s /Applications "$DMG_STAGING/Applications"

cat > "$DMG_STAGING/辅助功能权限说明.txt" <<'EOF'
VoPort (macOS) 使用说明
======================

1. 安装方式
   将 "VoPort.app" 拖入 "Applications" 文件夹，然后从「应用程序」启动。
   应用以菜单栏常驻模式运行（不会占用 Dock 图标）。

2. 首次启动 & 扫码配对
   点击顶部菜单栏中的 VoPort 图标 -> 选择「打开主界面 / 配对二维码」，
   使用手机端 VoPort App「设置 -> 电脑设备管理 -> 扫码配对」扫描二维码即可连接。

3. 授予辅助功能权限（自动输入到桌面 Agent 聊天框必需）
   点击菜单栏图标 -> 选择「检查辅助功能权限」，或手动打开：
   「系统设置 -> 隐私与安全性 -> 辅助功能」
   开启 "VoPort" 的开关。

4. 离线语音识别模型（按需下载）
   安装包采用轻量打包（约 30-50 MB），默认不包含 240 MB 离线语音模型。
   未下载模型时以轻量模式运行（支持额度查看、手机文字输入、扫码配对）；
   点击菜单栏「检查/下载离线语音模型」即可一键下载 SenseVoiceSmall + Silero VAD 并自动启用离线语音。
EOF

DMG_PATH="$OUT_DIR/$DMG_NAME"
rm -f "$DMG_PATH"
hdiutil create \
  -volname "VoPort" \
  -srcfolder "$DMG_STAGING" \
  -ov \
  -format UDZO \
  "$DMG_PATH"

cp -R "$APP_BUNDLE" "$OUT_DIR/" 2>/dev/null || true
rm -rf "$DMG_STAGING"

echo "==> Done!"
ls -lh "$DMG_PATH"
