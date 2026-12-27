#!/usr/bin/env bash
# =============================================================================
# Installation script for Remote Linux Agent Systemd Service (Portable)
# =============================================================================
set -e

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CURRENT_USER="${USER:-$(id -un)}"
CURRENT_GROUP="$(id -gn)"
USER_HOME="${HOME:-$(eval echo "~$CURRENT_USER")}"
TARGET_PATH="/etc/systemd/system/remote-agent.service"

echo "=========================================================="
echo "Installing Remote Linux Agent Systemd Service"
echo "  Project: $PROJECT_DIR"
echo "  User:    $CURRENT_USER ($CURRENT_GROUP)"
echo "=========================================================="

if [ ! -f "$PROJECT_DIR/.env" ]; then
    echo "⚠️ .env file not found. Creating from .env.example..."
    cp "$PROJECT_DIR/.env.example" "$PROJECT_DIR/.env"
fi

if grep -q "YOUR_TELEGRAM_BOT_TOKEN_HERE" "$PROJECT_DIR/.env"; then
    echo "⚠️ NOTICE: Please edit $PROJECT_DIR/.env and set your TELEGRAM_BOT_TOKEN"
    echo "and ALLOWED_USER_ID before starting the Telegram bot service!"
    echo "Run: nano $PROJECT_DIR/.env"
fi

PYTHON_BIN="$PROJECT_DIR/.venv/bin/python3"
if [ ! -x "$PYTHON_BIN" ]; then
    PYTHON_BIN="$(command -v python3)"
fi

TMP_SERVICE="$(mktemp)"
sed \
    -e "s|__USER__|$CURRENT_USER|g" \
    -e "s|__GROUP__|$CURRENT_GROUP|g" \
    -e "s|__HOME__|$USER_HOME|g" \
    -e "s|__PROJECT_DIR__|$PROJECT_DIR|g" \
    -e "s|__PYTHON_BIN__|$PYTHON_BIN|g" \
    "$PROJECT_DIR/remote-agent.service" > "$TMP_SERVICE"

echo "Copying rendered service file to $TARGET_PATH (sudo required)..."
sudo cp "$TMP_SERVICE" "$TARGET_PATH"
rm -f "$TMP_SERVICE"
sudo chmod 644 "$TARGET_PATH"

echo "Reloading systemd daemon..."
sudo systemctl daemon-reload

echo "Enabling service on system boot..."
sudo systemctl enable remote-agent.service

echo "Starting service..."
sudo systemctl restart remote-agent.service

echo "=========================================================="
echo "Service status:"
sudo systemctl status remote-agent.service --no-pager || true
echo "=========================================================="
echo "To check live logs, run:"
echo "  journalctl -u remote-agent.service -f"
