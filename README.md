<p align="center">
  <img src="assets/logo_squircle.png" width="150" alt="MadCoder Agent Logo" />
</p>

<h1 align="center">MadCoder System Agent</h1>

<p align="center">
  <b>Native GNOME GTK4 / Libadwaita AI Terminal Workspace, Multi-API Coding Agent, Live Model Limit Fetcher, Visual Browser Automator &amp; Bilingual Telegram/Voice Remote Controller for Linux</b>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Platform-Linux%20(GNOME%20Wayland%20%2F%20X11)-3584e4?style=for-the-badge&logo=linux&logoColor=white" alt="Linux Platform" />
  <img src="https://img.shields.io/badge/UI-GTK4%20%2B%20Libadwaita-4a86cf?style=for-the-badge&logo=gnome&logoColor=white" alt="GTK4 Libadwaita" />
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776ab?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.10+" />
  <img src="https://img.shields.io/badge/AI-Multi--Provider%20%2B%20Free%20APIs-10b981?style=for-the-badge" alt="Multi-Provider AI" />
  <img src="https://img.shields.io/badge/Voice-EN%20%26%20%E0%A6%AC%E0%A6%BE%E0%A6%82%E0%A6%B2%E0%A6%BE%20(Silero%20VAD)-a78bfa?style=for-the-badge" alt="Bilingual Voice" />
</p>

---

## 📑 Table of Contents

- [📥 Download & Install](#-download--install)
- [🔄 Automatic Live GitHub Updates](#-automatic-live-github-updates)
- [✨ Software Features](#-software-features)
- [🚀 Launching & Connecting AI Providers](#-launching--connecting-ai-providers)
- [⌨️ Slash & Bot Command Reference](#️-slash--bot-command-reference)
- [🖱️ Wayland Desktop Control & Voice Call](#️-wayland-desktop-control--voice-call)
- [⚙️ Configuration & Systemd Service](#️-configuration--systemd-service)
- [📂 Project Structure](#-project-structure)
- [🧪 Running Tests](#-running-tests)

---

## 📥 Download & Install

Anyone can download **MadCoder Agent** as a portable Linux **AppImage** or install directly from GitHub source.

### Option A — Download Portable AppImage Software (Recommended for End Users)

1. Open **[GitHub Releases](https://github.com/MdMostakimBillah/MadCoderAgent/releases)** and download `MadCoderAgent-x86_64.AppImage`
2. Make it executable and launch:
   ```bash
   chmod +x MadCoderAgent-x86_64.AppImage
   ./MadCoderAgent-x86_64.AppImage
   ```
3. *(Optional)* Add it to your GNOME App Grid / desktop menu:
   ```bash
   ./MadCoderAgent-x86_64.AppImage --install-desktop
   ```
4. *(Optional)* Launch Telegram Bot or Voice Call Server directly from the same AppImage:
   ```bash
   ./MadCoderAgent-x86_64.AppImage --bot
   ./MadCoderAgent-x86_64.AppImage --voice
   ```

> **AppImage Auto-Updates & Data Directory:**
> - **Automatic Live Updates:** Whenever new commits are pushed to GitHub `main`, your installed AppImage automatically syncs the latest updates on launch and in the background into `~/.local/share/madcoder-agent/app/` (revert anytime with `--reset-update`).
> - **Persistent Config:** Your `.env`, API keys, custom models, sessions, and settings are persisted safely outside the read-only bundle in `~/.config/madcoder-agent/` (inspect via `--data-dir`).

#### Build the AppImage Yourself from Source

```bash
chmod +x build_appimage.sh
./build_appimage.sh
# Outputs: dist/MadCoderAgent-x86_64.AppImage (+ .sha256)
```

---

### Option B — Clone with Git (Auto-Updating Source Install)

```bash
git clone https://github.com/MdMostakimBillah/MadCoderAgent.git
cd MadCoderAgent
```

### Option C — Download ZIP from GitHub

1. Open **[github.com/MdMostakimBillah/MadCoderAgent](https://github.com/MdMostakimBillah/MadCoderAgent)**
2. Click **`<> Code`** → **`Download ZIP`**
3. Extract the archive and open a terminal inside the extracted folder:
   ```bash
   unzip MadCoderAgent-main.zip
   cd MadCoderAgent-main
   ```

---

### Step 1: Install Linux System Dependencies

MadCoder uses native **GTK4**, **Libadwaita**, **GtkSourceView 5**, and **FFmpeg** (for live voice audio). Install the system packages for your distribution first:

<details open>
<summary><b>Fedora / RHEL</b></summary>

```bash
sudo dnf install -y python3-gobject gtk4 libadwaita gtksourceview5 python3-cairo python3-psutil ffmpeg python3-onnxruntime
```

</details>

<details>
<summary><b>Ubuntu / Debian</b></summary>

```bash
sudo apt-get update
sudo apt-get install -y python3-venv python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 gir1.2-gtksource-5 python3-cairo python3-psutil ffmpeg
```

</details>

<details>
<summary><b>Arch Linux</b></summary>

```bash
sudo pacman -S --needed python-gobject gtk4 libadwaita gtksourceview5 python-cairo python-psutil ffmpeg
```

</details>

---

### Step 2: Run the Portable Setup Script

```bash
chmod +x install.sh
./install.sh
```

What `./install.sh` automatically sets up for you:
- Creates `.env` from `.env.example` (preserving any existing `.env`)
- Creates `.venv` with `--system-site-packages` (so it shares system GTK4/Libadwaita bindings cleanly)
- Installs Python dependencies from `requirements.txt` (`python-dotenv`, `requests`, `psutil`, `fonttools`, `python-telegram-bot`, `fastapi`, `uvicorn`, `websockets`, `edge-tts`, `SpeechRecognition`, `numpy`, `onnxruntime`, `playwright`)
- Marks helper scripts executable and installs a desktop launcher (`MadCoder Agent`) into `~/.local/share/applications/`

---

### Step 3: Launch the Desktop Assistant

```bash
./run_assistant.sh
```

> **Optional Extras:**
> - **Visual Browser Automation (Playwright):**
>   ```bash
>   ./.venv/bin/playwright install chromium
>   ```
> - **Wayland Desktop Mouse/Keyboard Control:**
>   ```bash
>   ./setup_desktop_control.sh
>   ```
> - **Telegram Bot Service (24/7 Background Mode):**
>   Edit `.env` with your bot token and Telegram User ID, then run:
>   ```bash
>   ./install_service.sh
>   ```

---

## 🔄 Automatic Live GitHub Updates

Once downloaded (via `git clone` **or** GitHub ZIP), users **never need to manually re-download** when new updates are pushed to GitHub:

- **Auto-Sync on Launch:** Running `./run_assistant.sh`, `bot.py`, or `run_voice_server.py` checks GitHub automatically on startup and pulls any new updates cleanly before booting.
- **Background Live Sync:** Both the Desktop GUI and the Telegram Bot daemon watch upstream `main` in the background, notify/restart cleanly when new changes arrive, and automatically reinstall `requirements.txt` if dependencies changed.
- **Works for Both Git & ZIP Installs:** Uses fast-forward `git` sync when `.git/` is present and verified tarball updates when downloaded as a ZIP—strictly preserving your local `.env`, API keys, `.agent_*.json` state, certificates, logs, and `.venv/`.
- **Manual Trigger Anytime:** Run `/update` inside the Desktop terminal or Telegram bot, click **Menu → Check for Updates**, or run `./update.sh`. *(Set `AUTO_UPDATE=0` in `.env` to opt out.)*

---

## ✨ Software Features

### 📊 1. Live Model Limit & Quota Fetcher (`core/model_limits.py`)
Stay ahead of rate limits and credits across every connected provider:
- **Antigravity CLI Quota (`agy usage --json`):** Live 5-hour and weekly remaining percentages with local reset countdowns and per-account tracking.
- **OpenRouter Credit Tracker:** Queries `/api/v1/key` to show spend limit, remaining USD balance, usage, and free-tier status.
- **Google Gemini Token Inspector:** Fetches real-time context & output token limits directly from the Gemini API.
- **Ollama Local Status:** Detects running local models and displays offline/unlimited availability.
- **Live HTTP Rate-Limit Capture:** Automatically records `x-ratelimit-*`, `anthropic-ratelimit-*`, and `retry-after` headers from OpenAI, Anthropic, Groq, DeepSeek, Mistral, OpenCode, and custom endpoints.
- **1-Click Refresh:** View live limit pills right on the sidebar model card, inside the Model Selector (`↻ Fetch Limits`), or via `/limits` and `/usage`.

---

### 🤖 2. Multi-Provider AI & Autonomous Coding Engine
Works **standalone with any API key** (or **100% free without a key** via Pollinations / local Ollama) as well as with **Google Antigravity CLI (`agy`)**:
- **Supported Providers:** Google Antigravity, **OpenAI**, **Anthropic Claude**, **Google Gemini**, **DeepSeek**, **Groq**, **OpenRouter**, **OpenCode AI**, **Mistral AI**, **Ollama (Local)**, **Pollinations AI (Keyless Free)**, and any custom OpenAI-compatible URL.
- **Multi-Account Switcher (`core/accounts.py`):** 1-click Google Antigravity account switching via GNOME Keyring (`libsecret` / `secret-tool`) with automatic per-account quota isolation.
- **Execution Modes:** Switch seamlessly between **Auto Mode**, **Plan Mode**, **Accept-Edits Mode**, **Interactive Safe Mode**, and **Linux Bash Shell**.
- **Post-Edit Auto-Verification (`core/post_edit_verify.py`):** Automatically detects project type (Python, Node/Vite/React/Next, Rust, Go, static HTML), runs syntax/build/lint/test checks after edits, and feeds errors back for self-healing.

---

### 🖥️ 3. Native GNOME GTK4 / Libadwaita Workspace (`gnome_assistant.py`)
Designed to feel native on modern Linux desktops:
- **Flexible 2D 3-Pane Workspace (`ui/workspace_layout.py`):** Drag any pane header to **Top, Bottom, Left, Right, or outer edges** (or pick 1-click presets from **Menu → Workspace Layout** / pane header grid icons) to arrange **File Explorer**, **Terminal Playground**, and **Code Viewer** side-by-side, top-to-bottom rows, 2 top side-by-side + 1 full-width bottom, 1 full-width top + 2 bottom, or full-height + single-width stacked with persisted splitter ratios.
- **Live Terminal Playground (`ui/terminal_renderer.py`):**
  - Streams live **Agent Thinking** blocks, syntax-highlighted **Code Writes & Line-Accurate Diffs**, shell outputs, and Markdown-formatted final replies.
  - Supports command history (`Up`/`Down`), interactive `stdin` prompts, multi-session browser-style tabs, and session resumption (`/resume`).
- **VS Code-Style File Explorer (`ui/explorer.py`):** Collapsible directory tree with Kora/FreeDesktop file icons, copy/cut/paste shortcuts, and live robot indicator showing files the agent is reading or editing.
- **GtkSourceView 5 Code Viewer (`ui/code_viewer.py`):** 180+ language syntax highlighting (`Adwaita-dark`), line numbers, and live animated cursor tracking agent writes.
- **Picture-in-Picture (PiP) Floating Terminal (`ui/pip_terminal.py`):** Draggable, 8-way resizable floating live stream window over the code viewer.
- **Clipboard Screenshots & Drag-and-Drop (`ui/clipboard_attach.py`):** Paste screenshots (`Ctrl+V`), copied files from Nautilus/Dolphin, or drag-and-drop documents straight into the prompt bar.
- **Typography & Font Fetcher (`core/settings.py`):** Customize font family & size independently for Terminal, Code Viewer, Explorer, and UI, or search and import `.ttf`/`.otf`/`.woff`/`.woff2` fonts dynamically.
- **Live Hardware Telemetry (`ui/sidebar.py`):** Compact CPU, RAM, and SSD gauges pinned in the sidebar with clickable detailed inspector popovers.

---

### 🌐 4. Visual Browser Automation & Helium CDP Auto-Debug
- **Helium CDP Diagnostics (`helium_helper.py`, `core/autodev.py`):** `/autofix` and `/browser` inspect local or live web apps via Chrome DevTools Protocol for JS console errors, failed network requests (`HTTP >= 400`), blank DOM roots, broken images, and interactive click/type tests.
- **Visible Playwright Browser (`browser_agent.py`):** Launches a real desktop browser window (`headless=False`, `slowMo=500ms`) with glowing red element highlights and an animated visual pointer across commands (`/browser open`, `search`, `click`, `type`, `scroll`, `screenshot`).

---

### 📱 5. Telegram Bot & Two-Way Task Queue (`bot.py`, `core/tasks.py`)
Control your Linux workstation securely from anywhere:
- **Strict User ID Allowlist (`ALLOWED_USER_ID`):** Rejects unauthorized Telegram users and logs attempts.
- **Persistent Working Directory:** Maintains `cd`, `cd -`, `cd ~`, and `pwd` state synchronized between Telegram and the Desktop UI.
- **Desktop Task Queue Sync:** Incoming Telegram tasks appear in the Desktop UI queue with live progress and automatic two-way result delivery (smart HTML chunking + `output.log` document fallback for outputs > 12,000 chars).

---

### 🎙️ 6. Bilingual Live Voice Call (EN & বাংলা) + Sub-40ms Kill-Switch
- **Full-Duplex Telegram Mini App (`voice_call_server.py`):** Real-time Web Audio / WebSocket call stream with optional automatic HTTPS quick tunnel via `cloudflared` (`voice_manager.py`).
- **Talk-While-Working Narration (`action_narrator.py`, `voice_persona.py`):** Natural Edge-TTS speech in **English** and **Bengali (বাংলা)** with cached instant reactions and sentence streaming.
- **Silero VAD Barge-In (`vad_killswitch.py`, `speech_recognizer.py`):** 512-sample (32ms) ONNX voice activity detection that immediately flushes TTS audio and halts running process groups (`os.killpg(SIGKILL)`) in **under 40ms** when you interrupt or say *"Stop"* / *"থামো"*.

---

### 🖱️ 7. Wayland Desktop Control & Security Sandbox
- **Voice & CLI Desktop Control (`desktop_control.py`, `atspi_bridge.py`):** Smooth mouse movement, clicks, drags, scrolling, typing (ASCII + Bengali clipboard paste), `.desktop` app launcher, window management, volume/media keys, screenshots, and AT-SPI2 semantic button/field clicking. Confirmation required before destructive actions. See **[DESKTOP_CONTROL.md](DESKTOP_CONTROL.md)**.
- **Strict Directory Sandbox (`sandbox_manager.py`):** Enforces `ALLOWED_DIRECTORIES` path validation against traversal attacks and isolates subprocesses in dedicated process groups.

---

## 🚀 Launching & Connecting AI Providers

1. **Launch the Desktop GUI:**
   ```bash
   ./run_assistant.sh
   ```
2. **Choose how to power the AI:**
   - **Option A — Google Antigravity Login:** Click **Sign in / API** in the top-right header (or run `/login` in the terminal) to sign in via Google OAuth (`agy login`).
   - **Option B — Any AI API Key (Standalone):** Click **Model** in the sidebar (or type `/connect` / `/model`) and add **OpenAI**, **Anthropic Claude**, **Google Gemini**, **DeepSeek**, **Groq**, **OpenRouter**, **OpenCode AI**, **Mistral**, **Ollama (Local)**, or **Pollinations (100% Free, No Key)**.
3. **Check Live Quotas & Rate Limits:**
   - Open **Select AI Model** and click **↻ Fetch Limits**, or run `/limits` / `/usage` in the terminal or Telegram bot.

---

## ⌨️ Slash & Bot Command Reference

### Desktop Terminal Slash Commands

| Command | Action |
| :--- | :--- |
| `/model` / `/model <id>` | Open Model Selector or switch active AI model |
| `/limits` / `/usage` | Run the Live Model Limit & Quota Fetcher |
| `/login` / `/accounts` | Sign in with Google (`agy`) or manage connected accounts |
| `/connect` / `/addapi` | Connect an external AI API provider |
| `/auto` / `/plan` / `/accept-edits` / `/safe` / `/shell` | Switch execution mode |
| `/effort <low\|medium\|high\|xhigh\|max>` | Set reasoning effort for thinking models |
| `/autofix <goal>` | Autonomous create/run/Helium CDP inspect/fix loop |
| `/browser [inspect] <url>` | Open or inspect URL in Helium CDP |
| `/call` / `/voice` | Start/open the live voice call gateway |
| `/font` / `/settings` | Open Typography & Font Fetcher / Preferences dialog |
| `/update` | Check & install latest updates directly from GitHub |
| `/resume [id]` | Resume a previous conversation session |
| `/status` / `/credits` | Show active session diagnostics or account credits |
| `/clear` / `/help` / `/about` | Clear terminal, show command guide, or display welcome banner |

### Telegram Bot Commands

| Command | Action |
| :--- | :--- |
| `/start` / `/help` | Welcome banner, authenticated user ID, and command guide |
| `/addapi <provider> [key]` | Connect a provider API and load its free & standard models |
| `/addmodel <provider> <model> [key] [label]` | Add a single custom model |
| `/model [id]` / `/delmodel <id>` | List, switch, or remove active AI models |
| `/limits` / `/usage` / `/quota` | Fetch live quotas & rate limits (pass `probe` to ping APIs) |
| `/login` | Check Antigravity auth status or get API setup guidance |
| `/call` / `/voice` / `/voiceserver [start\|stop\|status]` | Launch and open the two-way live voice call Mini App |
| `/browser <action>` | Control visible desktop Playwright browser |
| `/update` | Pull latest updates from GitHub & restart bot |
| `/status` / `/cwd` / `/logo` | System health metrics, active CWD, and software logo |

---

## 🖱️ Wayland Desktop Control & Voice Call

Enable optional desktop mouse/keyboard/AT-SPI2 control:

```bash
./setup_desktop_control.sh
./.venv/bin/python desktop_control.py doctor --human
```

Example voice phrases (English & Bengali):
- *"Move the mouse to 500 300, then click."* / *"মাউস ৫০০ ৩০০ এ নাও তারপর ক্লিক করো"*
- *"Open Firefox and type hello world."* / *"টার্মিনালে git status লেখো"*
- *"Double click the Save button."* / *"Volume down, then take a screenshot."*

Full guide & troubleshooting: **[DESKTOP_CONTROL.md](DESKTOP_CONTROL.md)**.

---

## ⚙️ Configuration & Systemd Service

Edit `.env` (created automatically by `./install.sh` from `.env.example`):

```ini
# Optional: Telegram Bot API Token from @BotFather
TELEGRAM_BOT_TOKEN=YOUR_TELEGRAM_BOT_TOKEN_HERE

# Optional: Authorized Telegram User ID(s), comma-separated
ALLOWED_USER_ID=YOUR_TELEGRAM_USER_ID_HERE

# Subprocess timeout in seconds
COMMAND_TIMEOUT=60

# Strict Security Whitelist for File & CLI Operations
ALLOWED_DIRECTORIES=~/MadCoderAgent,~/Desktop/Workspace,/tmp/agent_sandboxed

# Voice Call Server
VOICE_CALL_PORT=8765
VOICE_CALL_URL=http://localhost:8765/call
```

### Run Telegram Bot Manually
```bash
./.venv/bin/python bot.py
```

### Run Telegram Bot as a Systemd Service (Auto-Start on Boot)
```bash
./install_service.sh
sudo systemctl status remote-agent.service
journalctl -u remote-agent.service -f
```

---

## 📂 Project Structure

```text
MadCoderAgent/
├── core/
│   ├── accounts.py          # Google Antigravity OAuth login, GNOME Keyring & multi-account switcher
│   ├── autodev.py           # Autonomous web dev & Helium CDP prompt/routing logic
│   ├── config.py            # Portable paths, modes, built-in models, slash commands
│   ├── custom_models.py     # Multi-provider AI API manager & HTTP rate-limit capture
│   ├── decorators.py        # Safe call, timing, debounce & GLib helpers
│   ├── engine.py            # Natural language & slash command dispatcher
│   ├── icons.py             # Kora & FreeDesktop icon theme manager
│   ├── model_limits.py      # Live Model Limit & Quota Fetcher (agy, OpenRouter, Gemini, RPM/TPM)
│   ├── post_edit_verify.py  # Automatic post-edit syntax/build/lint/test/browser verification
│   ├── runner.py            # Antigravity CLI runner & transcript stream parser
│   ├── settings.py          # Persistent preferences, typography & font fetcher
│   ├── tasks.py             # Atomic FIFO Telegram/Desktop task queue
│   ├── telegram_service.py  # Telegram Bot API poller & message/photo sender
│   └── updater.py           # Automatic GitHub sync & self-updater (Git + ZIP)
├── ui/
│   ├── clipboard_attach.py  # Clipboard screenshot/file paste & drag-and-drop
│   ├── code_viewer.py       # GtkSourceView 5 live syntax-highlighted file viewer
│   ├── css.py               # Adwaita-inspired dark styling & dynamic typography CSS
│   ├── dialogs.py           # Model Selector (with live limits), Account Login, API Connector, Settings
│   ├── explorer.py          # VS Code-style hierarchical file explorer
│   ├── input_dock.py        # Minimal Libadwaita pill input dock
│   ├── pip_terminal.py      # Movable/resizable Picture-in-Picture floating live terminal
│   ├── popovers.py          # Mode, voice, account & hardware inspector popovers
│   ├── session_tab.py       # Per-tab terminal/viewer state & buffer limits
│   ├── sidebar.py           # Model card + live limit pill, workspace, sessions, hardware gauges
│   ├── task_banner.py       # Sidebar Telegram task queue cards
│   ├── terminal_renderer.py # Rich terminal tags, code boxes, diffs, thinking blocks & banner
│   └── workspace_layout.py  # Reorderable 3-pane workspace manager
├── assets/                  # Official MadCoder SVG/PNG logos & watermark
├── models/                  # Silero VAD ONNX model (silero_vad.onnx)
├── gnome_assistant.py       # Native GTK4 / Libadwaita Desktop UI entrypoint
├── bot.py                   # Telegram Bot controller & remote agent
├── banner.py                # Terminal ASCII/Unicode welcome banner
├── browser_agent.py         # Visible Playwright desktop browser automation
├── helium_helper.py         # Helium Chrome DevTools Protocol (CDP) inspector
├── sandbox_manager.py       # Directory whitelist & process group isolation
├── run_voice_server.py      # Voice Call Gateway launcher
├── voice_call_server.py     # FastAPI Telegram Mini App WebAudio/WebSocket server
├── voice_manager.py         # Voice server & Cloudflare HTTPS tunnel lifecycle manager
├── voice_orchestrator.py    # Master voice, desktop, browser & agent orchestrator
├── voice_intents.py         # Bilingual (EN/BN) desktop command parser
├── voice_persona.py         # Natural bilingual responses, moods & prosody
├── action_narrator.py       # Event-driven Edge-TTS narrator with sub-40ms flush
├── vad_killswitch.py        # Silero VAD ONNX detector & SIGKILL barge-in controller
├── speech_recognizer.py     # Bilingual Bengali/English ASR & verbal halt detector
├── desktop_control.py       # Wayland/X11 mouse, keyboard, app, window & system controller
├── desktop_executor.py      # Async desktop action plan executor
├── atspi_bridge.py          # AT-SPI2 semantic UI accessibility bridge
├── packaging/appimage/      # AppRun, .desktop, and AppStream metadata for AppImage builds
├── build_appimage.sh        # Portable Linux AppImage software builder (dist/MadCoderAgent-*.AppImage)
├── install.sh               # Portable first-time setup & desktop launcher installer
├── run_assistant.sh         # Desktop GUI launcher (auto-syncs updates on launch)
├── update.sh                # Standalone GitHub update CLI helper
├── install_service.sh       # Systemd service installer
├── setup_desktop_control.sh # One-time uinput & dotool setup script
├── remote-agent.service     # Systemd unit template
├── requirements.txt         # Python dependencies
├── .env.example             # Portable environment template
├── DESKTOP_CONTROL.md       # Desktop control setup, commands & troubleshooting
└── README.md                # Project documentation
```

---

## 🧪 Running Tests

Run the automated test suite using your virtual environment (which includes both pip dependencies and system GTK4 bindings):

```bash
./.venv/bin/python -m unittest \
  test_bot \
  test_autodev_helium \
  test_custom_models \
  test_model_limits \
  test_multi_session_and_recovery \
  test_modular_core_ui \
  test_voice_system \
  test_updater -v
```
