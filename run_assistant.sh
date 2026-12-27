#!/usr/bin/env bash
# =============================================================================
# Launcher for GNOME System AI Assistant
# =============================================================================
BASE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export PYTHONUNBUFFERED=1

# Force rock-solid and ultra-fast OpenGL renderer for GTK4 (avoids Intel Ivy Bridge Vulkan stalls)
export GSK_RENDERER=gl

# Ensure local user binaries are in PATH
export PATH="$HOME/.local/bin:$HOME/.gemini/antigravity-cli/bin:$HOME/bin:$PATH"

PYTHON_BIN="python3"
if [ -x "$BASE_DIR/.venv/bin/python3" ] && \
   "$BASE_DIR/.venv/bin/python3" -c "import gi; gi.require_version('Gtk', '4.0'); gi.require_version('Adw', '1')" 2>/dev/null; then
    PYTHON_BIN="$BASE_DIR/.venv/bin/python3"
fi

exec "$PYTHON_BIN" "$BASE_DIR/gnome_assistant.py" "$@"
