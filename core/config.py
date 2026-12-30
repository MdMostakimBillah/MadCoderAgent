#!/usr/bin/env python3
"""
core.config - Centralized Configuration and Environment Definitions
===================================================================
Provides shared configurations, environment variables, path references,
execution modes, supported models, and slash commands for the Antigravity Agent.
"""

import os
import re
import shutil
import subprocess
import time
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

# Base Directories and Paths (resolved dynamically so cloning anywhere or running as AppImage works)
BASE_DIR = Path(__file__).resolve().parent.parent
PROJECT_DIR = str(BASE_DIR)
ASSETS_DIR = BASE_DIR / "assets"
LOGO_PATH = ASSETS_DIR / "logo_squircle.png"


def is_appimage_mode() -> bool:
    """Returns True when running inside an AppImage or a read-only bundle directory."""
    if os.environ.get("APPIMAGE") or os.environ.get("APPDIR"):
        return True
    try:
        return not os.access(BASE_DIR, os.W_OK)
    except Exception:
        return False


def get_data_dir() -> Path:
    """
    Returns the writable directory for runtime state, .env, sessions, and settings.
    - When running inside a writable checkout, uses BASE_DIR directly.
    - When running inside a read-only AppImage (or MADCODER_DATA_DIR is set),
      uses ~/.config/madcoder-agent (or $XDG_CONFIG_HOME/madcoder-agent) and seeds .env.
    """
    override = os.environ.get("MADCODER_DATA_DIR", "").strip()
    if override:
        data_dir = Path(os.path.expanduser(override)).resolve()
    elif is_appimage_mode():
        xdg_cfg = os.environ.get("XDG_CONFIG_HOME", "").strip()
        cfg_root = Path(os.path.expanduser(xdg_cfg)) if xdg_cfg else (Path.home() / ".config")
        data_dir = cfg_root / "madcoder-agent"
    else:
        return BASE_DIR

    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        env_target = data_dir / ".env"
        env_example = BASE_DIR / ".env.example"
        if not env_target.exists() and env_example.exists():
            shutil.copy2(env_example, env_target)
    except Exception:
        pass
    return data_dir


DATA_DIR = get_data_dir()
ENV_FILE = DATA_DIR / ".env"
TASKS_FILE = DATA_DIR / ".telegram_tasks.json"
STATE_FILE = DATA_DIR / ".agent_state.json"
OFFSET_FILE = DATA_DIR / ".telegram_offset"
SAVED_SESSIONS_FILE = DATA_DIR / ".agent_sessions.json"
ACTIVE_INSTRUCTION_FILE = DATA_DIR / ".active_instruction.json"

# Known rich descriptions for Antigravity CLI models
MODEL_DESCRIPTIONS: Dict[str, str] = {
    "gemini-4-hydrogen-high": "Default • High reasoning power for multi-step build, test and fix",
    "gemini-4-hydrogen-xhigh": "Maximum reasoning depth, autonomous coding and browser verification",
    "gemini-4-hydrogen-medium": "Balanced Gemini 4 Hydrogen speed and reasoning",
    "gemini-4-hydrogen-low": "Ultra-fast Gemini 4 Hydrogen responses",
}

# Built-in Default LLM Models (ID, Display Name, Description)
BUILTIN_MODELS: List[Tuple[str, str, str]] = [
    ("gemini-4-hydrogen-high", "Gemini 4 Hydrogen (High)", MODEL_DESCRIPTIONS["gemini-4-hydrogen-high"]),
    ("gemini-4-hydrogen-xhigh", "Gemini 4 Hydrogen (XHigh)", MODEL_DESCRIPTIONS["gemini-4-hydrogen-xhigh"]),
    ("gemini-4-hydrogen-medium", "Gemini 4 Hydrogen (Medium)", MODEL_DESCRIPTIONS["gemini-4-hydrogen-medium"]),
    ("gemini-4-hydrogen-low", "Gemini 4 Hydrogen (Low)", MODEL_DESCRIPTIONS["gemini-4-hydrogen-low"]),
]

DEFAULT_MODEL_ID: str = BUILTIN_MODELS[0][0]
DEFAULT_MODEL_NAME: str = BUILTIN_MODELS[0][1]

# Mutable active models list containing Built-in + User Custom Models
AVAILABLE_MODELS: List[Tuple[str, str, str]] = list(BUILTIN_MODELS)
_LAST_AGY_MODEL_REFRESH: float = 0.0
_LAST_AGY_MODEL_EMAIL: str = ""


def invalidate_agy_model_cache() -> None:
    """Invalidates the cached `agy models` TTL so the next refresh queries live."""
    global _LAST_AGY_MODEL_REFRESH, _LAST_AGY_MODEL_EMAIL
    _LAST_AGY_MODEL_REFRESH = 0.0
    _LAST_AGY_MODEL_EMAIL = ""


def set_builtin_models(models: List[Tuple[str, str, str]], account_email: str = "") -> None:
    """Replaces BUILTIN_MODELS & AVAILABLE_MODELS in-place from a pre-fetched list."""
    global _LAST_AGY_MODEL_EMAIL
    if not models:
        return
    BUILTIN_MODELS[:] = list(models)
    sync_available_models()
    if account_email:
        _LAST_AGY_MODEL_EMAIL = account_email.strip().lower()


def get_default_model() -> Tuple[str, str]:
    """Returns the active default built-in model ID and display name."""
    for mid, mname, _ in BUILTIN_MODELS:
        if mid == DEFAULT_MODEL_ID:
            return mid, mname
    if BUILTIN_MODELS:
        return BUILTIN_MODELS[0][0], BUILTIN_MODELS[0][1]
    return DEFAULT_MODEL_ID, DEFAULT_MODEL_NAME


def parse_agy_models_output(raw_output: str) -> List[Tuple[str, str, str]]:
    """Parses `agy models` stdout into [(model_id, display_name, description), ...]."""
    clean = re.sub(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])", "", raw_output or "")
    parsed: List[Tuple[str, str, str]] = []
    seen: Set[str] = set()
    for segment in re.split(r"[\r\n]+", clean):
        line = segment.strip()
        if not line or "Fetching available models" in line:
            continue
        if line.startswith(("Error", "Warning", "Not ", "Sign ", "Signed ", "Usage", "No ")):
            continue
        m = re.match(r"^([a-zA-Z0-9._:/-]+)(?:\t|\s{2,})(.+?)\s*$", line)
        if not m:
            # Handle long model IDs separated from display name by a single space
            m = re.match(r"^([a-zA-Z0-9._:/-]+)\s+(.+?)\s*$", line)
            if not m or not re.search(r"[-_.:/0-9]", m.group(1)):
                continue
        m_id = m.group(1).strip()
        m_name = m.group(2).strip()
        if m_id.endswith(":"):
            continue
        if m_id.lower() in ("id", "model", "model_id", "name") and m_name.lower() in ("name", "display name", "description"):
            continue
        if not m_id or m_id in seen:
            continue
        seen.add(m_id)
        desc = MODEL_DESCRIPTIONS.get(m_id, "Latest Antigravity CLI model")
        parsed.append((m_id, m_name, desc))
    return parsed


def refresh_builtin_models_from_agy(
    force: bool = False,
    timeout: float = 12.0,
    ttl_seconds: float = 120.0,
    account_email: str = "",
) -> List[Tuple[str, str, str]]:
    """Queries `agy models` and replaces BUILTIN_MODELS & AVAILABLE_MODELS in-place."""
    global _LAST_AGY_MODEL_REFRESH, _LAST_AGY_MODEL_EMAIL
    now = time.time()
    norm_email = (account_email or "").strip().lower()
    email_changed = bool(norm_email and norm_email != _LAST_AGY_MODEL_EMAIL)
    if (
        not force
        and not email_changed
        and _LAST_AGY_MODEL_REFRESH
        and (now - _LAST_AGY_MODEL_REFRESH) < ttl_seconds
    ):
        return list(BUILTIN_MODELS)

    agy_bin = shutil.which("agy") or os.path.expanduser("~/.local/bin/agy")
    if not agy_bin or not os.path.exists(agy_bin):
        return list(BUILTIN_MODELS)

    try:
        proc = subprocess.run(
            [agy_bin, "models"],
            capture_output=True,
            text=True,
            timeout=timeout,
            env=get_extended_env(),
        )
        discovered = parse_agy_models_output(proc.stdout or proc.stderr or "")
        if discovered:
            # Use the live authoritative list from `agy models` so deprecated models are pruned
            BUILTIN_MODELS[:] = list(discovered)
            sync_available_models()
            _LAST_AGY_MODEL_REFRESH = now
            if norm_email:
                _LAST_AGY_MODEL_EMAIL = norm_email
                try:
                    from core.model_limits import model_limit_fetcher
                    model_limit_fetcher.record_account_models(account_email, discovered)
                except Exception:
                    pass
    except Exception:
        pass
    return list(BUILTIN_MODELS)


def sync_available_models() -> None:
    """Synchronizes custom models from custom_models_manager into AVAILABLE_MODELS."""
    try:
        from core.custom_models import custom_models_manager
        custom_models_manager.sync_to_available_models()
    except Exception:
        pass


def get_available_models() -> List[Tuple[str, str, str]]:
    """Returns the latest list of all models, including user custom models."""
    sync_available_models()
    return AVAILABLE_MODELS

# Execution Modes
AVAILABLE_MODES: Dict[str, Dict] = {
    "auto": {
        "id": "auto",
        "name": "Auto Mode",
        "short_name": "Auto",
        "badge": "Auto",
        "icon": "system-run-symbolic",
        "desc": "Autonomous execution • Auto-approves tools without prompt",
        "flags": ["--mode", "auto", "--dangerously-skip-permissions"],
        "placeholder": "Ask Agent (Auto Mode)... or type / for slash commands",
    },
    "plan": {
        "id": "plan",
        "name": "Plan Mode",
        "short_name": "Plan",
        "badge": "Plan",
        "icon": "view-list-symbolic",
        "desc": "Plan Mode • Formulates detailed roadmap before writing code",
        "flags": ["--mode", "plan"],
        "placeholder": "Plan Mode: Describe your goal to generate a step-by-step plan...",
    },
    "accept-edits": {
        "id": "accept-edits",
        "name": "Accept-Edits Mode",
        "short_name": "Edits",
        "badge": "Accept-Edits",
        "icon": "document-edit-symbolic",
        "desc": "Accept Edits • Automatically applies file edits and writes",
        "flags": ["--mode", "accept-edits"],
        "placeholder": "Accept-Edits Mode: Instruct agent to write/refactor with auto-apply...",
    },
    "interactive": {
        "id": "interactive",
        "name": "Interactive Safe Mode",
        "short_name": "Safe",
        "badge": "Safe",
        "icon": "security-high-symbolic",
        "desc": "Safe Mode • Asks for confirmation before running tools or edits",
        "flags": [],
        "placeholder": "Safe Mode: Agent asks permission before modifying files or running commands...",
    },
    "shell": {
        "id": "shell",
        "name": "Linux Bash Shell",
        "short_name": "Shell",
        "badge": "Shell",
        "icon": "utilities-terminal-symbolic",
        "desc": "Native Bash • Directly runs raw shell commands in /bin/bash",
        "flags": [],
        "placeholder": "Enter command or instruction... (e.g. ls -la, git status, cd ~, df -h)",
    },
}

# Slash Commands Reference
SLASH_COMMANDS: List[Dict] = [
    # 1. Core Reasoning & Modes
    {
        "cmd": "/plan",
        "title": "/plan — Plan Mode & Strategic Roadmap",
        "desc": "Formulate step-by-step architecture and implementation plan",
        "icon": "view-list-symbolic",
        "cat": "core",
        "cat_title": "CORE REASONING & MODES",
    },
    {
        "cmd": "/boost",
        "title": "/boost — Deep Reasoning & Verification",
        "desc": "Engage deep thinking, multiple perspectives, and rigorous verification",
        "icon": "dialog-information-symbolic",
        "cat": "core",
        "cat_title": "CORE REASONING & MODES",
    },
    {
        "cmd": "/grill-me",
        "title": "/grill-me — Interactive Design Interview",
        "desc": "Interactive interview to clarify requirements and design decisions",
        "icon": "help-about-symbolic",
        "cat": "core",
        "cat_title": "CORE REASONING & MODES",
    },
    {
        "cmd": "/goal",
        "title": "/goal — Goal-Oriented Autonomous Task",
        "desc": "Execute long-running or overnight tasks with self-reflection",
        "icon": "emblem-important-symbolic",
        "cat": "core",
        "cat_title": "CORE REASONING & MODES",
    },
    {
        "cmd": "/auto",
        "title": "/auto — Autonomous Execution Loop",
        "desc": "Run autonomously without stopping or tool confirmation prompts",
        "icon": "system-run-symbolic",
        "cat": "core",
        "cat_title": "CORE REASONING & MODES",
    },
    {
        "cmd": "/accept-edits",
        "title": "/accept-edits — Auto-apply File Edits",
        "desc": "Automatically approve and apply all file modifications & code writes",
        "icon": "document-edit-symbolic",
        "cat": "core",
        "cat_title": "CORE REASONING & MODES",
    },

    # 2. Autonomous Agents & Automation
    {
        "cmd": "/agents",
        "title": "/agents — List & Manage Custom Agents",
        "desc": "Inspect available custom agents, subagents, and agent personas",
        "icon": "avatar-default-symbolic",
        "cat": "agents",
        "cat_title": "AUTONOMOUS AGENTS & AUTOMATION",
    },
    {
        "cmd": "/teamwork",
        "title": "/teamwork — Multi-Agent Team Swarm",
        "desc": "Deploy multiple autonomous subagents to collaborate on tasks",
        "icon": "system-users-symbolic",
        "cat": "agents",
        "cat_title": "AUTONOMOUS AGENTS & AUTOMATION",
    },
    {
        "cmd": "/autofix",
        "title": "/autofix — Auto Build, Run, Helium Test & Fix",
        "desc": "Create or inspect code, run app, test in Helium (CDP), find problems & fix automatically",
        "icon": "applications-engineering-symbolic",
        "cat": "agents",
        "cat_title": "AUTONOMOUS AGENTS & AUTOMATION",
    },
    {
        "cmd": "/browser",
        "title": "/browser — Helium CDP Browser & Diagnostics",
        "desc": "Open URL in Helium (CDP) and inspect console, network & DOM issues",
        "icon": "web-browser-symbolic",
        "cat": "agents",
        "cat_title": "AUTONOMOUS AGENTS & AUTOMATION",
    },
    {
        "cmd": "/call",
        "title": "/call — Two-Way Live Voice Call",
        "desc": "Initiate full-duplex hands-free voice call with live action narration & kill-switch",
        "icon": "call-start-symbolic",
        "cat": "agents",
        "cat_title": "AUTONOMOUS AGENTS & AUTOMATION",
    },
    {
        "cmd": "/voice",
        "title": "/voice — Live Voice Server Gateway",
        "desc": "Alias for /call: start voice server gateway and connect live audio stream",
        "icon": "audio-input-microphone-symbolic",
        "cat": "agents",
        "cat_title": "AUTONOMOUS AGENTS & AUTOMATION",
    },
    {
        "cmd": "/schedule",
        "title": "/schedule — Timer & Cron Jobs",
        "desc": "Schedule recurring cron jobs or one-time timer instructions",
        "icon": "alarm-symbolic",
        "cat": "agents",
        "cat_title": "AUTONOMOUS AGENTS & AUTOMATION",
    },
    {
        "cmd": "/skills",
        "title": "/skills — Builtin & Custom Skills",
        "desc": "List all active skills and dynamic capabilities available to agy",
        "icon": "application-certificate-symbolic",
        "cat": "agents",
        "cat_title": "AUTONOMOUS AGENTS & AUTOMATION",
    },
    {
        "cmd": "/learn",
        "title": "/learn — Project Memory & Custom Rules",
        "desc": "Save custom habits, rules, and workspace patterns for future tasks",
        "icon": "starred-symbolic",
        "cat": "agents",
        "cat_title": "AUTONOMOUS AGENTS & AUTOMATION",
    },

    # 3. Code Intelligence & Git
    {
        "cmd": "/review",
        "title": "/review — Code Review & Diff Audit",
        "desc": "Inspect modified files, staged diffs, and code architecture",
        "icon": "edit-find-symbolic",
        "cat": "code",
        "cat_title": "CODE INTELLIGENCE & GIT",
    },
    {
        "cmd": "/commit",
        "title": "/commit — Git Commit & Message Generator",
        "desc": "Draft smart commit message and commit staged changes to git",
        "icon": "document-save-symbolic",
        "cat": "code",
        "cat_title": "CODE INTELLIGENCE & GIT",
    },
    {
        "cmd": "/workflow",
        "title": "/workflow — Automated Developer Workflows",
        "desc": "Run pre-configured multi-step developer and testing workflows",
        "icon": "media-playlist-repeat-symbolic",
        "cat": "code",
        "cat_title": "CODE INTELLIGENCE & GIT",
    },

    # 4. Extensions & Protocols
    {
        "cmd": "/mcp",
        "title": "/mcp — Model Context Protocol Servers",
        "desc": "Inspect, list, and call external MCP tools and server protocols",
        "icon": "network-server-symbolic",
        "cat": "protocols",
        "cat_title": "EXTENSIONS & PROTOCOLS",
    },
    {
        "cmd": "/plugin",
        "title": "/plugin — Plugins & Extensions",
        "desc": "Manage installed plugins, accounts, and integration toolsets",
        "icon": "application-x-addon-symbolic",
        "cat": "protocols",
        "cat_title": "EXTENSIONS & PROTOCOLS",
    },
    {
        "cmd": "/hooks",
        "title": "/hooks — Tool Event Hooks",
        "desc": "Manage hook configurations for tool lifecycle events",
        "icon": "emblem-shared-symbolic",
        "cat": "protocols",
        "cat_title": "EXTENSIONS & PROTOCOLS",
    },
    {
        "cmd": "/permissions",
        "title": "/permissions — Security & Tool Approvals",
        "desc": "Manage tool permissions, allowlists, and execution policy",
        "icon": "security-high-symbolic",
        "cat": "protocols",
        "cat_title": "EXTENSIONS & PROTOCOLS",
    },

    # 5. Model & Reasoning Control
    {
        "cmd": "/model",
        "title": "/model — Change Active AI Model",
        "desc": "Switch LLM model (Gemini 4 Hydrogen High/XHigh/Medium/Low, or Custom API)",
        "icon": "cpu-symbolic",
        "cat": "model",
        "cat_title": "MODEL & REASONING CONTROL",
    },
    {
        "cmd": "/effort",
        "title": "/effort — Adjust Reasoning Effort",
        "desc": "Set reasoning depth for thinking models (low, medium, high, max)",
        "icon": "emblem-synchronizing-symbolic",
        "cat": "model",
        "cat_title": "MODEL & REASONING CONTROL",
    },
    {
        "cmd": "/usage",
        "title": "/usage — Live Model Quota & Rate Limits",
        "desc": "Fetch live model quota percentages, reset timers, and API rate limits",
        "icon": "dialog-information-symbolic",
        "cat": "model",
        "cat_title": "MODEL & REASONING CONTROL",
    },
    {
        "cmd": "/limits",
        "title": "/limits — Fetch Live Model Limits",
        "desc": "Run the live Model Limit Fetcher across Antigravity and all connected APIs",
        "icon": "view-refresh-symbolic",
        "cat": "model",
        "cat_title": "MODEL & REASONING CONTROL",
    },
    {
        "cmd": "/login",
        "title": "/login — Sign in with Google / Connect API",
        "desc": "Sign in to Antigravity (agy login) or connect any AI API key",
        "icon": "avatar-default-symbolic",
        "cat": "model",
        "cat_title": "MODEL & REASONING CONTROL",
    },
    {
        "cmd": "/credits",
        "title": "/credits — Remaining G1 Credits",
        "desc": "Show remaining G1 credits, plan tier, and account billing balance",
        "icon": "emblem-default-symbolic",
        "cat": "model",
        "cat_title": "MODEL & REASONING CONTROL",
    },

    # 6. Session & Environment
    {
        "cmd": "/status",
        "title": "/status — Live Session Diagnostics",
        "desc": "Display active model, mode, PID, CWD, and system health status",
        "icon": "utilities-system-monitor-symbolic",
        "cat": "session",
        "cat_title": "SESSION & ENVIRONMENT",
    },
    {
        "cmd": "/about",
        "title": "/about, /logo — Software Logo & Specifications",
        "desc": "Display MadCoder software logo and Adwaita About window",
        "icon": "help-about-symbolic",
        "cat": "session",
        "cat_title": "SESSION & ENVIRONMENT",
    },
    {
        "cmd": "/settings",
        "title": "/settings — Agent Configuration",
        "desc": "View and edit Antigravity settings and JSON configurations",
        "icon": "emblem-system-symbolic",
        "cat": "session",
        "cat_title": "SESSION & ENVIRONMENT",
    },
    {
        "cmd": "/update",
        "title": "/update — Check & Install GitHub Updates",
        "desc": "Pull latest features and fixes from GitHub without manual re-download",
        "icon": "software-update-available-symbolic",
        "cat": "session",
        "cat_title": "SESSION & ENVIRONMENT",
    },
    {
        "cmd": "/font",
        "title": "/font — Terminal Font & Downloaded Font Link",
        "desc": "Change terminal font family, size, or link a downloaded font file path",
        "icon": "preferences-desktop-font-symbolic",
        "cat": "session",
        "cat_title": "SESSION & ENVIRONMENT",
    },
    {
        "cmd": "/changelog",
        "title": "/changelog — Release Notes & Updates",
        "desc": "Show release notes, recent changes, and new features in agy",
        "icon": "text-x-generic-symbolic",
        "cat": "session",
        "cat_title": "SESSION & ENVIRONMENT",
    },
    {
        "cmd": "/resume",
        "title": "/resume — Resume Saved Conversation Session",
        "desc": "List and resume previous conversation sessions by ID",
        "icon": "chat-bubble-symbolic",
        "cat": "session",
        "cat_title": "SESSION & ENVIRONMENT",
    },
    {
        "cmd": "/compact",
        "title": "/compact — Compact Conversation History",
        "desc": "Summarize and compact conversation to free context tokens",
        "icon": "edit-cut-symbolic",
        "cat": "session",
        "cat_title": "SESSION & ENVIRONMENT",
    },
    {
        "cmd": "/clear",
        "title": "/clear — Clear Terminal Canvas",
        "desc": "Clear terminal output screen and reset playground view",
        "icon": "edit-clear-symbolic",
        "cat": "session",
        "cat_title": "SESSION & ENVIRONMENT",
    },
    {
        "cmd": "/help",
        "title": "/help — Antigravity Command & Mode Guide",
        "desc": "Display full reference guide of all agy features and slash commands",
        "icon": "help-browser-symbolic",
        "cat": "session",
        "cat_title": "SESSION & ENVIRONMENT",
    },
    {
        "cmd": "/exit",
        "title": "/exit — Exit Agent Session",
        "desc": "Terminate active agent session or stop running foreground command",
        "icon": "application-exit-symbolic",
        "cat": "session",
        "cat_title": "SESSION & ENVIRONMENT",
    },
]

SPINNER_FRAMES = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"]


def get_extended_env(model_id: Optional[str] = None) -> Dict[str, str]:
    """Provides an execution environment including ~/.local/bin, antigravity CLI paths, and custom model API keys."""
    env = os.environ.copy()
    home = os.path.expanduser("~")
    extra_paths = [
        f"{home}/.local/bin",
        f"{home}/.gemini/antigravity-cli/bin",
        f"{home}/bin",
        "/usr/local/bin",
        "/usr/bin",
        "/bin",
        "/usr/sbin",
        "/sbin",
    ]
    current_path = env.get("PATH", "")
    for p in reversed(extra_paths):
        if p not in current_path and os.path.isdir(p):
            current_path = f"{p}:{current_path}"
    env["PATH"] = current_path
    env["PYTHONUNBUFFERED"] = "1"
    env["TERM"] = "xterm-256color"
    env.setdefault("DISPLAY", ":0")
    uid = os.getuid() if hasattr(os, "getuid") else 1000
    xdg_runtime = env.get("XDG_RUNTIME_DIR") or f"/run/user/{uid}"
    if os.path.isdir(xdg_runtime):
        env.setdefault("XDG_RUNTIME_DIR", xdg_runtime)
        if "WAYLAND_DISPLAY" not in env and os.path.exists(os.path.join(xdg_runtime, "wayland-0")):
            env["WAYLAND_DISPLAY"] = "wayland-0"

    # Inject custom model credentials and base URLs if a model is specified
    if model_id:
        try:
            from core.custom_models import custom_models_manager
            custom_env = custom_models_manager.get_env(model_id)
            if custom_env:
                env.update(custom_env)
        except Exception:
            pass

    return env


def get_allowed_user_ids(allowed_str: str = "") -> Set[int]:
    """Parses comma-separated ALLOWED_USER_ID into an integer set."""
    if not allowed_str:
        allowed_str = os.getenv("ALLOWED_USER_ID", "")
    ids: Set[int] = set()
    for part in allowed_str.split(","):
        part = part.strip()
        if part.isdigit():
            ids.add(int(part))
    return ids


def format_relative_time(ts: float) -> str:
    """Formats timestamp into relative human-readable string (e.g. 'Just now', '5m ago')."""
    try:
        now = time.time()
        diff = now - ts
        dt = datetime.fromtimestamp(ts)
        now_dt = datetime.now()
        if diff < 60:
            return "Just now"
        elif diff < 3600:
            mins = max(1, int(diff / 60))
            return f"{mins}m ago"
        elif dt.date() == now_dt.date():
            return dt.strftime("Today %H:%M")
        elif (now_dt.date() - dt.date()).days == 1:
            return dt.strftime("Yesterday %H:%M")
        else:
            return dt.strftime("%b %d, %H:%M")
    except Exception:
        return "Recent"

