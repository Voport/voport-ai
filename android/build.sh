#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
ANDROID_DIR="$ROOT_DIR/android"
APP_MAIN="$ANDROID_DIR/app/src/main"
BUILD_DIR="$ANDROID_DIR/build"

if [ -d "$ROOT_DIR/toolchain/android/jdk/Contents/Home" ]; then
  JAVA_HOME="$ROOT_DIR/toolchain/android/jdk/Contents/Home"
elif [ -z "${JAVA_HOME:-}" ]; then
  JAVA_HOME="$(dirname "$(dirname "$(readlink -f "$(command -v javac)")")")"
fi

if [ -d "$ROOT_DIR/toolchain/android/sdk" ]; then
  SDK="$ROOT_DIR/toolchain/android/sdk"
elif [ -n "${ANDROID_HOME:-}" ]; then
  SDK="$ANDROID_HOME"
elif [ -n "${ANDROID_SDK_ROOT:-}" ]; then
  SDK="$ANDROID_SDK_ROOT"
else
  echo "Error: Android SDK not found in toolchain/android/sdk, ANDROID_HOME, or ANDROID_SDK_ROOT" >&2
  exit 1
fi

BUILD_TOOLS="$SDK/build-tools/34.0.0"
ANDROID_JAR="$SDK/platforms/android-34/android.jar"
LIBS_DIR="$ANDROID_DIR/libs"

export PATH="$JAVA_HOME/bin:$BUILD_TOOLS:$PATH"

if [ -f "$ROOT_DIR/locales/voport_i18n.json" ]; then
  mkdir -p "$APP_MAIN/assets/www/i18n"
  cp "$ROOT_DIR/locales/voport_i18n.json" "$APP_MAIN/assets/www/i18n/voport_i18n.json"
fi

if command -v node >/dev/null 2>&1 && [ -f "$ANDROID_DIR/test_frontend_logic.mjs" ]; then
  echo "[0/6] Running frontend regression tests..."
  node --test "$ANDROID_DIR/test_frontend_logic.mjs"
fi

rm -rf "$BUILD_DIR"
mkdir -p "$BUILD_DIR/res_compiled" "$BUILD_DIR/gen" "$BUILD_DIR/classes" "$BUILD_DIR/dex"

LIB_JARS=()
JAVAC_CP="$ANDROID_JAR"
if [ -d "$LIBS_DIR" ]; then
  while IFS= read -r jar_path; do
    LIB_JARS+=("$jar_path")
    JAVAC_CP="$JAVAC_CP:$jar_path"
  done < <(find "$LIBS_DIR" -maxdepth 1 -name "*.jar" | sort)
fi

JAVA_SOURCES=("$BUILD_DIR/gen/com/voport/app/R.java")
while IFS= read -r java_path; do
  JAVA_SOURCES+=("$java_path")
done < <(find "$APP_MAIN/java" -name "*.java" | sort)

echo "[1/6] Compiling resources with aapt2..."
aapt2 compile --dir "$APP_MAIN/res" -o "$BUILD_DIR/res_compiled/resources.zip"

echo "[2/6] Linking resources & assets..."
aapt2 link \
  -o "$BUILD_DIR/app-unaligned.apk" \
  -I "$ANDROID_JAR" \
  --manifest "$APP_MAIN/AndroidManifest.xml" \
  -A "$APP_MAIN/assets" \
  --java "$BUILD_DIR/gen" \
  --min-sdk-version 26 \
  --target-sdk-version 34 \
  "$BUILD_DIR/res_compiled/resources.zip"

echo "[3/6] Compiling Java sources..."
javac -source 11 -target 11 \
  -classpath "$JAVAC_CP" \
  -d "$BUILD_DIR/classes" \
  "${JAVA_SOURCES[@]}"

echo "[4/6] Converting bytecode to DEX with d8..."
CLASS_FILES=()
while IFS= read -r class_path; do
  CLASS_FILES+=("$class_path")
done < <(find "$BUILD_DIR/classes" -name "*.class" | sort)

d8 --min-api 26 --lib "$ANDROID_JAR" --output "$BUILD_DIR/dex" \
  "${CLASS_FILES[@]}" \
  "${LIB_JARS[@]}"

echo "[5/6] Packaging & zipalign..."
(cd "$BUILD_DIR/dex" && zip -q -u "$BUILD_DIR/app-unaligned.apk" *.dex)
zipalign -f -p 4 "$BUILD_DIR/app-unaligned.apk" "$BUILD_DIR/app-aligned.apk"

if [ -z "${VOPORT_ANDROID_KEYSTORE:-}" ] && [ -f "$HOME/.voport/voport-release.env" ]; then
  # Automatically use the persistent local release keystore matching GitHub Releases
  # so local test builds always upgrade in-place without signature conflicts.
  set -a
  # shellcheck disable=SC1091
  source "$HOME/.voport/voport-release.env"
  set +a
fi

KEYSTORE="${VOPORT_ANDROID_KEYSTORE:-$ANDROID_DIR/debug.keystore}"
KEY_ALIAS="${VOPORT_ANDROID_KEY_ALIAS:-androiddebugkey}"
STORE_PASS="${VOPORT_ANDROID_STORE_PASS:-android}"
KEY_PASS="${VOPORT_ANDROID_KEY_PASS:-$STORE_PASS}"

if [ "$KEYSTORE" = "$ANDROID_DIR/debug.keystore" ]; then
  echo "[6/6] Signing APK with debug keystore ($KEY_ALIAS)..."
else
  echo "[6/6] Signing APK with release keystore ($KEY_ALIAS)..."
fi

if [ ! -f "$KEYSTORE" ]; then
  keytool -genkeypair -v \
    -keystore "$KEYSTORE" \
    -storepass "$STORE_PASS" -keypass "$KEY_PASS" \
    -alias "$KEY_ALIAS" \
    -keyalg RSA -keysize 2048 -validity 10000 \
    -dname "CN=VoPort Local,O=VoPort,C=CN" >/dev/null 2>&1
fi

echo "[6/6] Signing APK..."
apksigner sign \
  --ks "$KEYSTORE" \
  --ks-pass "pass:$STORE_PASS" \
  --key-pass "pass:$KEY_PASS" \
  --ks-key-alias "$KEY_ALIAS" \
  --out "$BUILD_DIR/voport.apk" \
  "$BUILD_DIR/app-aligned.apk"

apksigner verify --verbose "$BUILD_DIR/voport.apk" | grep -E "Verifies|Verified"

VER_NAME="$(sed -n 's/.*android:versionName="\([^"]*\)".*/\1/p' "$APP_MAIN/AndroidManifest.xml" | head -n 1)"
VER_CODE="$(sed -n 's/.*android:versionCode="\([^"]*\)".*/\1/p' "$APP_MAIN/AndroidManifest.xml" | head -n 1)"
if [ -n "$VER_NAME" ] && [ -n "$VER_CODE" ]; then
  VERSIONED_APK="$BUILD_DIR/VoPort-Android-v${VER_NAME}-b${VER_CODE}.apk"
  cp "$BUILD_DIR/voport.apk" "$VERSIONED_APK"
  ls -lh "$BUILD_DIR/voport.apk" "$VERSIONED_APK"
else
  ls -lh "$BUILD_DIR/voport.apk"
fi
