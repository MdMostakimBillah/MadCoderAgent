#!/usr/bin/env bash
# =============================================================================
# build_appimage.sh - Build Portable AppImage Software for MadCoder System Agent
# =============================================================================
# Produces: dist/MadCoderAgent-<arch>.AppImage (+ .sha256 checksum)
# Usage:
#   ./build_appimage.sh [--no-deps] [--arch x86_64|aarch64] [--output PATH]
# =============================================================================
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_DIR"

ARCH="${ARCH:-$(uname -m)}"
SKIP_DEPS=0
OUTPUT_PATH=""

while [ $# -gt 0 ]; do
    case "$1" in
        --no-deps)
            SKIP_DEPS=1
            shift
            ;;
        --arch)
            ARCH="${2:?Missing architecture after --arch}"
            shift 2
            ;;
        --output|-o)
            OUTPUT_PATH="${2:?Missing output path after --output}"
            shift 2
            ;;
        -h|--help)
            sed -n '2,10p' "$0"
            exit 0
            ;;
        *)
            echo "[ERR] Unknown argument: $1" >&2
            exit 1
            ;;
    esac
done

case "$ARCH" in
    x86_64|amd64) ARCH="x86_64" ;;
    aarch64|arm64) ARCH="aarch64" ;;
    *)
        echo "[ERR] Unsupported architecture: $ARCH (expected x86_64 or aarch64)" >&2
        exit 1
        ;;
esac

BUILD_DIR="$PROJECT_DIR/build/appimage"
APPDIR="$BUILD_DIR/MadCoderAgent.AppDir"
TOOLS_DIR="$PROJECT_DIR/build/tools"
DIST_DIR="$PROJECT_DIR/dist"
if [ -z "$OUTPUT_PATH" ]; then
    OUTPUT_PATH="$DIST_DIR/MadCoderAgent-${ARCH}.AppImage"
fi

mkdir -p "$BUILD_DIR" "$TOOLS_DIR" "$(dirname "$OUTPUT_PATH")"
rm -rf "$APPDIR"

APP_HOME="$APPDIR/usr/share/madcoder-agent"
PURE_DEPS="$APPDIR/usr/lib/python-pure"
mkdir -p \
    "$APP_HOME" \
    "$PURE_DEPS" \
    "$APPDIR/usr/bin" \
    "$APPDIR/usr/share/applications" \
    "$APPDIR/usr/share/metainfo" \
    "$APPDIR/usr/share/icons/hicolor/scalable/apps"

echo "=========================================================="
echo "  Building MadCoder Agent AppImage ($ARCH)"
echo "=========================================================="

# 1. Copy production Python modules & assets (no secrets, logs, .git, or .venv)
TOP_PY_FILES=(
    gnome_assistant.py
    bot.py
    run_voice_server.py
    action_narrator.py
    atspi_bridge.py
    banner.py
    browser_agent.py
    desktop_control.py
    desktop_executor.py
    helium_helper.py
    sandbox_manager.py
    speech_recognizer.py
    vad_killswitch.py
    voice_call_server.py
    voice_intents.py
    voice_manager.py
    voice_orchestrator.py
    voice_persona.py
)

for f in "${TOP_PY_FILES[@]}"; do
    if [ -f "$PROJECT_DIR/$f" ]; then
        cp "$PROJECT_DIR/$f" "$APP_HOME/$f"
    fi
done

for extra in .env.example requirements.txt README.md DESKTOP_CONTROL.md; do
    [ -f "$PROJECT_DIR/$extra" ] && cp "$PROJECT_DIR/$extra" "$APP_HOME/$extra"
done

# Copy core/ and ui/ without __pycache__
mkdir -p "$APP_HOME/core" "$APP_HOME/ui"
cp -a "$PROJECT_DIR/core/." "$APP_HOME/core/"
cp -a "$PROJECT_DIR/ui/." "$APP_HOME/ui/"
find "$APP_HOME" -type d -name "__pycache__" -exec rm -rf {} +
find "$APP_HOME" -type f \( -name "*.pyc" -o -name "*.pyo" \) -delete

# Copy production assets (exclude design scratch variants)
if [ -d "$PROJECT_DIR/assets" ]; then
    mkdir -p "$APP_HOME/assets"
    for asset in \
        logo.png logo_squircle.png logo.svg madcoder_watermark.svg \
        logo_16.png logo_24.png logo_32.png logo_48.png logo_64.png \
        logo_96.png logo_128.png logo_192.png logo_256.png logo_512.png; do
        [ -f "$PROJECT_DIR/assets/$asset" ] && cp "$PROJECT_DIR/assets/$asset" "$APP_HOME/assets/$asset"
    done
fi

# Copy Silero VAD ONNX model if present
if [ -d "$PROJECT_DIR/models" ]; then
    mkdir -p "$APP_HOME/models"
    cp -a "$PROJECT_DIR/models/." "$APP_HOME/models/"
fi

# Ensure entry scripts are executable
chmod +x "$APP_HOME/gnome_assistant.py" "$APP_HOME/bot.py" "$APP_HOME/run_voice_server.py" \
    "$APP_HOME/browser_agent.py" "$APP_HOME/desktop_control.py" 2>/dev/null || true

# Bake build commit SHA so the AppImage knows its baseline version for live GitHub updates
if command -v git >/dev/null 2>&1 && [ -d "$PROJECT_DIR/.git" ]; then
    git -C "$PROJECT_DIR" rev-parse HEAD > "$APP_HOME/.bundled_sha" 2>/dev/null || true
fi

# 2. Bundle portable pure-Python packages (py3-none-any wheels)
if [ "$SKIP_DEPS" -eq 0 ]; then
    PIP_BIN=""
    if [ -x "$PROJECT_DIR/.venv/bin/pip" ]; then
        PIP_BIN="$PROJECT_DIR/.venv/bin/pip"
    elif command -v pip3 >/dev/null 2>&1; then
        PIP_BIN="pip3"
    elif command -v pip >/dev/null 2>&1; then
        PIP_BIN="pip"
    fi

    if [ -n "$PIP_BIN" ]; then
        echo "[INFO] Bundling portable pure-Python dependencies..."
        PURE_PKGS=(
            python-dotenv
            requests
            urllib3
            certifi
            idna
            charset-normalizer
            fonttools
            python-telegram-bot
            httpx
            httpcore
            h11
            anyio
            sniffio
            typing_extensions
            edge-tts
            SpeechRecognition
            tabulate
        )
        # Try --only-binary=:all: --platform any first for guaranteed pure-Python ABI independence
        "$PIP_BIN" install \
            --target "$PURE_DEPS" \
            --platform any \
            --only-binary=:all: \
            --no-deps \
            --upgrade \
            --quiet \
            "${PURE_PKGS[@]}" || \
        "$PIP_BIN" install \
            --target "$PURE_DEPS" \
            --no-deps \
            --upgrade \
            --quiet \
            python-dotenv requests urllib3 certifi idna charset-normalizer fonttools || \
            echo "[WARN] Optional pure-Python dependency bundling skipped; host packages will be used."
        find "$PURE_DEPS" -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
    else
        echo "[WARN] pip not found; skipping pure-Python package bundling."
    fi
fi

# 3. Install AppRun, desktop entry, icons, and AppStream metadata
cp "$PROJECT_DIR/packaging/appimage/AppRun" "$APPDIR/AppRun"
chmod +x "$APPDIR/AppRun"

ln -sf ../../AppRun "$APPDIR/usr/bin/madcoder-agent"

DESKTOP_ID="io.github.antigravity.SystemChatAgent"
cp "$PROJECT_DIR/packaging/appimage/${DESKTOP_ID}.desktop" "$APPDIR/${DESKTOP_ID}.desktop"
cp "$PROJECT_DIR/packaging/appimage/${DESKTOP_ID}.desktop" "$APPDIR/usr/share/applications/${DESKTOP_ID}.desktop"
cp "$PROJECT_DIR/packaging/appimage/${DESKTOP_ID}.metainfo.xml" "$APPDIR/usr/share/metainfo/${DESKTOP_ID}.metainfo.xml"

if command -v desktop-file-validate >/dev/null 2>&1; then
    desktop-file-validate "$APPDIR/${DESKTOP_ID}.desktop"
    echo "[OK] Validated desktop entry"
fi

for sz in 16 24 32 48 64 96 128 192 256 512; do
    if [ -f "$APP_HOME/assets/logo_${sz}.png" ]; then
        mkdir -p "$APPDIR/usr/share/icons/hicolor/${sz}x${sz}/apps"
        cp "$APP_HOME/assets/logo_${sz}.png" "$APPDIR/usr/share/icons/hicolor/${sz}x${sz}/apps/${DESKTOP_ID}.png"
    fi
done
if [ -f "$APP_HOME/assets/logo_squircle.png" ]; then
    cp "$APP_HOME/assets/logo_squircle.png" "$APPDIR/${DESKTOP_ID}.png"
    cp "$APP_HOME/assets/logo_squircle.png" "$APPDIR/.DirIcon"
fi
if [ -f "$APP_HOME/assets/logo.svg" ]; then
    cp "$APP_HOME/assets/logo.svg" "$APPDIR/usr/share/icons/hicolor/scalable/apps/${DESKTOP_ID}.svg"
fi

# 4. Obtain appimagetool (or download official release into build/tools/)
APPIMAGETOOL=""
if command -v appimagetool >/dev/null 2>&1; then
    APPIMAGETOOL="$(command -v appimagetool)"
else
    TOOL_CACHE="$TOOLS_DIR/appimagetool-${ARCH}.AppImage"
    if [ ! -x "$TOOL_CACHE" ]; then
        TOOL_URL="https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-${ARCH}.AppImage"
        echo "[INFO] Downloading appimagetool from $TOOL_URL ..."
        curl -fL --retry 3 -o "$TOOL_CACHE" "$TOOL_URL"
        chmod +x "$TOOL_CACHE"
    fi
    APPIMAGETOOL="$TOOL_CACHE"
fi

# 5. Build the final AppImage (--appimage-extract-and-run works inside containers/CI without FUSE)
echo "[INFO] Packing AppImage -> $OUTPUT_PATH"
rm -f "$OUTPUT_PATH"
if [[ "$APPIMAGETOOL" == *.AppImage ]]; then
    ARCH="$ARCH" "$APPIMAGETOOL" --appimage-extract-and-run --no-appstream "$APPDIR" "$OUTPUT_PATH"
else
    ARCH="$ARCH" "$APPIMAGETOOL" --no-appstream "$APPDIR" "$OUTPUT_PATH"
fi

chmod +x "$OUTPUT_PATH"
sha256sum "$OUTPUT_PATH" > "${OUTPUT_PATH}.sha256"

echo ""
echo "=========================================================="
echo "  AppImage Ready!"
echo "  File:   $OUTPUT_PATH"
echo "  Size:   $(du -h "$OUTPUT_PATH" | cut -f1)"
echo "  SHA256: $(cut -d' ' -f1 "${OUTPUT_PATH}.sha256")"
echo "=========================================================="
echo "Run it directly:"
echo "  $OUTPUT_PATH"
echo "Install desktop icon:"
echo "  $OUTPUT_PATH --install-desktop"
