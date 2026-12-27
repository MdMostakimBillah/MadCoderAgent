#!/usr/bin/env bash
# =============================================================================
# MadCoder Agent - Portable First-Time Installer for Linux (Fedora/Ubuntu/Arch)
# =============================================================================
set -e

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_DIR"

echo "=========================================================="
echo "  MadCoder System Agent - Quick Setup"
echo "  Directory: $PROJECT_DIR"
echo "=========================================================="

# 1. Create .env from template if missing
if [ ! -f "$PROJECT_DIR/.env" ]; then
    cp "$PROJECT_DIR/.env.example" "$PROJECT_DIR/.env"
    echo "[OK] Created .env from .env.example"
else
    echo "[OK] Existing .env preserved"
fi

# 2. Check Python 3 & PyGObject / GTK4 / Libadwaita
if ! command -v python3 >/dev/null 2>&1; then
    echo "[ERR] python3 is required. Please install Python 3.10+ first."
    exit 1
fi

PY_VER="$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"
echo "[OK] Detected Python $PY_VER"

if ! python3 -c "import gi; gi.require_version('Gtk', '4.0'); gi.require_version('Adw', '1')" 2>/dev/null; then
    echo "[INFO] GTK4 / Libadwaita Python bindings not detected."
    if command -v dnf >/dev/null 2>&1; then
        echo "  Fedora/RHEL install command:"
        echo "    sudo dnf install -y python3-gobject gtk4 libadwaita gtksourceview5 python3-cairo python3-psutil ffmpeg python3-onnxruntime"
    elif command -v apt-get >/dev/null 2>&1; then
        echo "  Ubuntu/Debian install command:"
        echo "    sudo apt-get update && sudo apt-get install -y python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 gir1.2-gtksource-5 python3-cairo python3-psutil ffmpeg"
    elif command -v pacman >/dev/null 2>&1; then
        echo "  Arch Linux install command:"
        echo "    sudo pacman -S --needed python-gobject gtk4 libadwaita gtksourceview5 python-cairo python-psutil ffmpeg"
    fi
fi

# 3. Create/rebuild .venv inheriting system GTK packages (--system-site-packages)
if [ "${1:-}" != "--skip-venv" ]; then
    NEED_VENV=0
    if [ ! -d "$PROJECT_DIR/.venv" ] || ! "$PROJECT_DIR/.venv/bin/python" -c "import sys" >/dev/null 2>&1; then
        NEED_VENV=1
    elif [ ! -d "$PROJECT_DIR/.venv/lib/python${PY_VER}" ] && [ ! -d "$PROJECT_DIR/.venv/lib64/python${PY_VER}" ]; then
        echo "[INFO] Existing .venv targets a different Python version; rebuilding for Python ${PY_VER}..."
        rm -rf "$PROJECT_DIR/.venv"
        NEED_VENV=1
    fi

    if [ "$NEED_VENV" -eq 1 ]; then
        echo "[INFO] Creating .venv with --system-site-packages..."
        python3 -m venv --system-site-packages "$PROJECT_DIR/.venv" || true
    fi

    if [ -x "$PROJECT_DIR/.venv/bin/pip" ]; then
        echo "[INFO] Installing Python dependencies into .venv..."
        "$PROJECT_DIR/.venv/bin/pip" install --upgrade pip >/dev/null 2>&1 || true
        "$PROJECT_DIR/.venv/bin/pip" install -r "$PROJECT_DIR/requirements.txt" || \
            echo "[WARN] Some optional pip packages failed to install; Desktop GUI still works via system python3."
    fi
fi

# 4. Ensure scripts are executable
chmod +x \
    "$PROJECT_DIR/run_assistant.sh" \
    "$PROJECT_DIR/install_service.sh" \
    "$PROJECT_DIR/setup_desktop_control.sh" \
    "$PROJECT_DIR/update.sh" \
    "$PROJECT_DIR/bot.py" \
    "$PROJECT_DIR/gnome_assistant.py" \
    "$PROJECT_DIR/run_voice_server.py" \
    "$PROJECT_DIR/desktop_control.py" \
    "$PROJECT_DIR/browser_agent.py" 2>/dev/null || true

# Record baseline GitHub version so ZIP installs also auto-update seamlessly
RECORD_PY="$PROJECT_DIR/.venv/bin/python3"
[ -x "$RECORD_PY" ] || RECORD_PY="python3"
"$RECORD_PY" -m core.updater --record-version >/dev/null 2>&1 || true

# 5. Install desktop application launcher & icon in user profile
if [ "${1:-}" != "--no-desktop-entry" ] && [ "${2:-}" != "--no-desktop-entry" ]; then
    APPS_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
    ICONS_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor"
    mkdir -p "$APPS_DIR" "$ICONS_DIR/512x512/apps" "$ICONS_DIR/scalable/apps"

    if [ -f "$PROJECT_DIR/assets/logo_squircle.png" ]; then
        cp "$PROJECT_DIR/assets/logo_squircle.png" "$ICONS_DIR/512x512/apps/io.github.antigravity.SystemChatAgent.png"
    fi
    if [ -f "$PROJECT_DIR/assets/logo.svg" ]; then
        cp "$PROJECT_DIR/assets/logo.svg" "$ICONS_DIR/scalable/apps/io.github.antigravity.SystemChatAgent.svg"
    fi

    cat > "$APPS_DIR/io.github.antigravity.SystemChatAgent.desktop" <<EOF
[Desktop Entry]
Name=MadCoder Agent
GenericName=AI System Assistant & Terminal
Comment=AI coding agent, live model limit fetcher, GNOME workspace & Telegram/voice remote control
Exec=$PROJECT_DIR/run_assistant.sh
Icon=$PROJECT_DIR/assets/logo_squircle.png
Terminal=false
Type=Application
Categories=GNOME;GTK;Development;System;Utility;
Keywords=madcoder;assistant;ai;terminal;bash;gnome;agent;
StartupNotify=true
StartupWMClass=io.github.antigravity.SystemChatAgent
EOF
    chmod +x "$APPS_DIR/io.github.antigravity.SystemChatAgent.desktop" 2>/dev/null || true
    echo "[OK] Installed desktop launcher: $APPS_DIR/io.github.antigravity.SystemChatAgent.desktop"
fi

echo ""
echo "=========================================================="
echo "  Setup Complete!"
echo "=========================================================="
echo "Launch the Desktop Assistant:"
echo "  ./run_assistant.sh"
echo ""
echo "Inside the app you can:"
echo "  1. Click the top-right Account button (or type /login) to sign in with Google (agy)"
echo "  2. Click the Model card (or type /model) to connect ANY AI API key"
echo "     (OpenAI, Claude, Gemini, DeepSeek, Groq, OpenRouter, OpenCode, Ollama, or Free Pollinations)"
echo "  3. Type /limits or /usage (or open Select Model) to fetch live model quotas & rate limits"
echo ""
echo "Optional: To run the Telegram bot too, edit .env and run:"
echo "  ./.venv/bin/python bot.py"
echo "=========================================================="
