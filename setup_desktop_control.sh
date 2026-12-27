#!/usr/bin/env bash
# ============================================================================
# setup_desktop_control.sh - One-time setup for voice-driven desktop control
# ============================================================================
# Run this in YOUR terminal (it will ask for your sudo password):
#
#     cd ~/MadCoderAgent && ./setup_desktop_control.sh
#
# What it does
#   1. Installs dotool (uinput input injection for Wayland + X11)
#   2. Adds a udev rule so /dev/uinput is writable by the input group
#   3. Adds you to the input group and grants access to the current session
#   4. Enables GTK accessibility so the agent can click real UI elements
#   5. Verifies everything with a live test
#
# Nothing here touches your files or personal data.
# ============================================================================
set -euo pipefail

# Works both when run normally (uses sudo) and when launched through pkexec
# (already root). PKEXEC_UID identifies the desktop user in the latter case.
if [[ $EUID -eq 0 ]]; then
    TARGET_UID="${PKEXEC_UID:-${SUDO_UID:-}}"
    if [[ -z "$TARGET_UID" ]]; then
        fail "Run this as your desktop user, or launch it with pkexec from that user."
        exit 1
    fi
    USER_NAME="$(getent passwd "$TARGET_UID" | cut -d: -f1)"
    as_root() { "$@"; }
else
    USER_NAME="${SUDO_USER:-$USER}"
    as_root() { sudo "$@"; }
fi
USER_HOME="$(getent passwd "$USER_NAME" | cut -d: -f6)"
USER_UID="$(id -u "$USER_NAME")"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RULE_FILE="/etc/udev/rules.d/99-uinput.rules"

as_user() {
    if [[ $EUID -eq 0 ]]; then
        runuser -u "$USER_NAME" -- env \
            DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/${USER_UID}/bus" "$@"
    else
        "$@"
    fi
}

info()  { printf '\033[1;36m[setup]\033[0m %s\n' "$*"; }
ok()    { printf '\033[1;32m  ✓\033[0m %s\n' "$*"; }
warn()  { printf '\033[1;33m  !\033[0m %s\n' "$*"; }
fail()  { printf '\033[1;31m  ✗ %s\033[0m\n' "$*"; }

info "Installing desktop-control packages (you may be asked for your password)..."
if command -v dnf >/dev/null 2>&1; then
    as_root dnf install -y dotool ydotool wmctrl at-spi2-core wl-clipboard python3-pyatspi 2>/dev/null || \
        as_root dnf install -y dotool at-spi2-core wl-clipboard
elif command -v apt-get >/dev/null 2>&1; then
    as_root apt-get update -qq
    as_root apt-get install -y dotool ydotool wmctrl at-spi2-core wl-clipboard python3-pyatspi
elif command -v pacman >/dev/null 2>&1; then
    as_root pacman -S --needed --noconfirm dotool wmctrl at-spi2-core wl-clipboard python-atspi
else
    warn "Unknown package manager. Install dotool manually, then rerun."
fi

info "Configuring /dev/uinput for group 'input'..."
as_root groupadd -f input
as_root tee "$RULE_FILE" >/dev/null <<'EOF'
# Allow the 'input' group to inject mouse/keyboard events through uinput.
KERNEL=="uinput", SUBSYSTEM=="misc", GROUP="input", MODE="0660", OPTIONS+="static_node=uinput"
EOF
as_root modprobe uinput || true
echo "uinput" | as_root tee /etc/modules-load.d/uinput.conf >/dev/null
as_root udevadm control --reload-rules
as_root udevadm trigger --name-match=uinput || true

info "Adding $USER_NAME to the input group..."
as_root usermod -aG input "$USER_NAME"

# Make it work immediately in this session, not only after re-login.
as_root setfacl -m "u:${USER_NAME}:rw" /dev/uinput 2>/dev/null || true
as_root chmod 0660 /dev/uinput 2>/dev/null || true
as_root chgrp input /dev/uinput 2>/dev/null || true

info "Enabling GTK accessibility (lets the agent find buttons and fields)..."
as_user gsettings set org.gnome.desktop.interface toolkit-accessibility true 2>/dev/null || \
    warn "Could not set toolkit-accessibility (non-GNOME session?)"
ok "Accessibility enabled (restart already-open apps to expose their controls)."

info "Verifying..."
if command -v dotool >/dev/null 2>&1; then
    ok "dotool installed: $(dotool --version 2>/dev/null || echo present)"
else
    fail "dotool is still missing."
fi

if as_user test -w /dev/uinput; then
    ok "/dev/uinput is writable."
else
    warn "/dev/uinput is not writable yet. Log out and back in (or reboot), then rerun."
fi

if as_user bash -c "printf 'mousemove 0 0\n' | dotool" >/dev/null 2>&1; then
    ok "Input injection works (dotool test passed)."
else
    warn "dotool test failed. Log out/in so the 'input' group applies, then test:"
    warn "    printf 'mousemove 0 0\\n' | dotool"
fi

if /usr/bin/python3 -c 'import pyatspi' >/dev/null 2>&1; then
    ok "AT-SPI accessibility bridge available."
else
    fail "pyatspi missing. Install at-spi2-core / python3-pyatspi."
fi

echo
info "Doctor report:"
as_user "$SCRIPT_DIR/.venv/bin/python" "$SCRIPT_DIR/desktop_control.py" doctor --human 2>/dev/null || \
    as_user python3 "$SCRIPT_DIR/desktop_control.py" doctor --human || true

echo
ok "Setup finished."
echo "  Try:  cd \"$SCRIPT_DIR\" && ./.venv/bin/python desktop_control.py mouse move 400 300"
echo "  Then: say \"move the mouse to 400 300\" in the voice call."
echo
warn "If mouse control still fails, log out and back in once (group change), then rerun."
