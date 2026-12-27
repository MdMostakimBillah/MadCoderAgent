# 🖱️ Desktop Control

MadCoder can drive your Fedora GNOME Wayland desktop from the live voice call:
move the mouse, click real UI elements, type, launch and switch apps, manage
windows, and run system actions such as volume, media, screenshots and
workspaces.

Everything is routed deterministically before browser automation, so ordinary
requests like "open Firefox" or "click Save" do not spin up Playwright.

---

## 1. One-time setup

Mouse and keyboard injection on Wayland needs access to `/dev/uinput`, which is
root-only by default. Run the setup script **in your own terminal** so it can
ask for your sudo password:

```bash
cd ~/MadCoderAgent
./setup_desktop_control.sh
```

The script:

1. installs `dotool`, `ydotool`, `wmctrl` and `at-spi2-core`;
2. adds a udev rule granting the `input` group access to `/dev/uinput`;
3. adds you to the `input` group and applies the change to the current session;
4. enables GTK accessibility (`toolkit-accessibility`);
5. runs a live input-injection test and prints a capability report.

> If input still fails after setup, log out and back in once (group membership
> only applies to new sessions), then rerun the script.

### Verify

```bash
cd ~/MadCoderAgent
./.venv/bin/python desktop_control.py doctor --human
```

A healthy report looks like:

```
✅ Desktop control is ready
   Session   : wayland (GNOME)
   Screen    : 1366x768
   Input     : dotool — ready
   AT-SPI    : available (8 apps)
   Screenshot: yes
   Apps      : 63 known
```

---

## 2. Try it from the terminal

```bash
# Mouse
./.venv/bin/python desktop_control.py mouse move 500 300
./.venv/bin/python desktop_control.py mouse click left
./.venv/bin/python desktop_control.py mouse click right --x 700 --y 400
./.venv/bin/python desktop_control.py mouse scroll -5

# Keyboard
./.venv/bin/python desktop_control.py keyboard type "hello world"
./.venv/bin/python desktop_control.py keyboard key ctrl+s

# Apps and windows
./.venv/bin/python desktop_control.py app list
./.venv/bin/python desktop_control.py app open firefox
./.venv/bin/python desktop_control.py app focus code
./.venv/bin/python desktop_control.py window list
./.venv/bin/python desktop_control.py element click "Save" --app firefox

# System
./.venv/bin/python desktop_control.py system volume down
./.venv/bin/python desktop_control.py system media play-pause
./.venv/bin/python desktop_control.py system screenshot
./.venv/bin/python desktop_control.py system battery
```

Add `--human` for readable output, or omit it for JSON.

---

## 3. Voice phrases

Commands work in English and Bengali. Compound steps are supported with
"then", "and", "তারপর" or "এরপর".

| Goal | English | Bengali |
| --- | --- | --- |
| Move pointer | "move the mouse to 500 300" | "মাউস ৫০০ ৩০০ এ নাও" |
| Click | "click", "right click at 700 400" | "ক্লিক করো" |
| Double-click | "double click the Save button" | "সেভ বাটনে ডাবল ক্লিক করো" |
| Drag | "drag from 100 100 to 600 400" | "১০০ ১০০ থেকে ৬০০ ৪০০ এ ড্র্যাগ করো" |
| Scroll | "scroll down a bit" | "একটু নিচে স্ক্রল করো" |
| Type | "type hello world and press enter" | "টার্মিনালে git status লেখো" |
| Shortcut | "press ctrl+s" | "কন্ট্রোল এস চাপো" |
| Open app | "open firefox" | "ফায়ারফক্স খোলো" |
| Focus app | "switch to code" | "কোডে যাও" |
| Close app | "close firefox" | "ফায়ারফক্স বন্ধ করো" |
| List windows | "what's open" | "কী কী খোলা" |
| Volume | "volume down", "mute" | "ভলিউম কমাও" |
| Media | "play", "next track" | "পরের গান" |
| System | "take a screenshot", "lock the screen" | "স্ক্রিনশট নাও" |
| Workspace | "go to workspace 2" | "ওয়ার্কস্পেস ২ এ যাও" |

### Confirmations

Destructive commands ask first and wait for a yes/no answer:

- closing an app (`close firefox`)
- shutting down or rebooting (`shut down`, `reboot`)
- killing an app process

Say **"yes" / "হ্যাঁ"** to continue or **"no" / "না"** to cancel. Anything else
cancels safely.

---

## 4. How it works

| Layer | Backend | Purpose |
| --- | --- | --- |
| Low-level input | `dotool` → `ydotool` → `xdotool` | Mouse movement, clicks, keys, text |
| Semantic UI | AT-SPI2 via system Python | Find and click real buttons, links and fields |
| Windows | GNOME Shell / `wmctrl` fallback | List and focus windows |
| Apps | `.desktop` catalog | Resolve names, aliases and launch commands |
| System | `wpctl`, `playerctl`, `gsettings`, `nmcli`, Portal | Volume, media, lock, battery, Wi-Fi, screenshots |

The voice pipeline is:

```
speech → voice_intents (bilingual plan) → desktop_executor → desktop_control
       ↘ browser automation / shell / agent fallback when no desktop match
```

If a semantic element click fails, the orchestrator can fall back to the
browser automation path when the original phrase looks web-related.

### Cursor movement

`move_mouse` glides the cursor in small steps for a natural look. Use
`--instant` on the CLI (or `smooth=False` in code) to jump directly.

### Text typing

Typing uses clipboard paste for non-ASCII text (including Bengali) and
keystrokes for short ASCII strings. In terminals it prefers paste to avoid
triggering shell completion or hotkeys.

---

## 5. Troubleshooting

**`dotool is not installed`**
Run `./setup_desktop_control.sh` and enter your password.

**`/dev/uinput` is not writable**
Log out and back in, then check:

```bash
ls -l /dev/uinput        # should be group input, mode 0660
id                       # should include input
printf 'mousemove 0 0\n' | dotool
```

**Mouse moves but clicks do nothing**
Make sure the target window is focused. On Wayland, some apps ignore synthetic
events until focused.

**Element not found**
Enable accessibility and restart the target app:

```bash
gsettings set org.gnome.desktop.interface toolkit-accessibility true
```

GTK apps expose their controls only after a restart.

**Screenshot fails**
GNOME Shell's screenshot API is often denied to background processes, and the
XDG portal may show a permission dialog. Approve the dialog, or use the
`grim`/`gnome-screenshot` fallback if installed.

**Wrong app opened**
Check the resolved name:

```bash
./.venv/bin/python desktop_control.py app list | grep -i <name>
```

---

## 6. Security notes

- Input injection only affects the current graphical session.
- Destructive actions require explicit voice confirmation.
- Shell commands still pass through the existing `ALLOWED_DIRECTORIES` sandbox.
- The setup script changes only `/dev/uinput` permissions and GTK
  accessibility; it does not touch personal files.
