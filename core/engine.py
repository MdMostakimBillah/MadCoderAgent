#!/usr/bin/env python3
"""
core.engine - Natural Language and Slash Command Resolution Engine
==================================================================
Translates human natural language instructions, directory navigation,
system diagnostic intents, and slash commands into Antigravity CLI invocations
or direct bash shell executions. Maintains persistent workspace state.
"""

import atexit
import html
import json
import os
import re
import shlex
import shutil
import time
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from core.autodev import should_route_to_agent_over_browser, strip_autodev_slash_prefix
from core.config import (
    AVAILABLE_MODES,
    AVAILABLE_MODELS,
    BASE_DIR,
    BUILTIN_MODELS,
    DEFAULT_MODEL_ID,
    DEFAULT_MODEL_NAME,
    SAVED_SESSIONS_FILE,
    STATE_FILE,
    format_relative_time,
    get_available_models,
    get_default_model,
    is_appimage_mode,
    refresh_builtin_models_from_agy,
)
from core.decorators import safe_call


class InstructionEngine:
    """Core instruction and command dispatching engine with persistent state."""

    def __init__(self):
        self.cwd: str = os.path.expanduser("~")
        self.previous_cwd: str = self.cwd
        self.execution_mode: str = "auto"
        self.agent_mode: bool = True
        self.model_id: str = DEFAULT_MODEL_ID
        self.model_name: str = DEFAULT_MODEL_NAME
        self.sidebar_width: int = 260
        self.active_conversation_id: Optional[str] = None
        self.recent_sessions: List[Dict] = []
        # Reasoning effort for thinking models (/effort low|medium|high|xhigh|max)
        self.reasoning_effort: Optional[str] = None
        self.load_state()

        try:
            atexit.register(self.save_state)
            atexit.register(self.save_sessions_cache)
        except Exception:
            pass

    def load_state(self) -> None:
        """Loads persisted active working directory and agent configuration from disk."""
        if STATE_FILE.exists():
            try:
                with open(STATE_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    saved_cwd = data.get("cwd", "")
                    if saved_cwd and os.path.isdir(saved_cwd):
                        self.cwd = os.path.abspath(saved_cwd)
                    saved_prev = data.get("previous_cwd", "")
                    if saved_prev and os.path.isdir(saved_prev):
                        self.previous_cwd = os.path.abspath(saved_prev)
                    if "execution_mode" in data and data["execution_mode"] in AVAILABLE_MODES:
                        self.set_execution_mode(data["execution_mode"], save=False)
                    if "model_id" in data:
                        self.model_id = data["model_id"]
                    if "model_name" in data:
                        self.model_name = data["model_name"]
                    self._validate_active_model()
                    if "sidebar_width" in data:
                        try:
                            w = int(data["sidebar_width"])
                            if 80 <= w <= 2000:
                                self.sidebar_width = w
                        except (ValueError, TypeError):
                            pass
                    if "active_conversation_id" in data:
                        self.active_conversation_id = data["active_conversation_id"]
                    saved_effort = data.get("reasoning_effort")
                    if saved_effort in ("low", "medium", "high", "xhigh", "max"):
                        self.reasoning_effort = saved_effort
            except Exception:
                pass

    def _validate_active_model(self) -> None:
        """Ensures loaded model_id is a valid built-in or custom model; migrates stale IDs."""
        mid = (self.model_id or "").strip()
        if not mid:
            self.model_id = DEFAULT_MODEL_ID
            self.model_name = DEFAULT_MODEL_NAME
            return

        builtin_map = {m[0]: m[1] for m in BUILTIN_MODELS}
        if mid in builtin_map:
            if not self.model_name:
                self.model_name = builtin_map[mid]
            return

        try:
            from core.custom_models import custom_models_manager
            cm = custom_models_manager.get_model(mid)
            if cm:
                if not self.model_name:
                    self.model_name = cm.get("name", mid)
                return
        except Exception:
            pass

        # Not in default built-ins or custom models; check live `agy models` once
        try:
            refreshed = refresh_builtin_models_from_agy(timeout=12.0)
            refreshed_map = {m[0]: m[1] for m in refreshed}
            if mid in refreshed_map:
                if not self.model_name:
                    self.model_name = refreshed_map[mid]
                return
        except Exception:
            pass

        # Stale/removed model ID -> migrate to default valid built-in model
        self.model_id, self.model_name = get_default_model()
        self.save_state()

    def save_state(self) -> None:
        """Atomically persists active state to disk."""
        try:
            data = {
                "cwd": self.cwd,
                "previous_cwd": self.previous_cwd,
                "execution_mode": self.execution_mode,
                "model_id": self.model_id,
                "model_name": self.model_name,
                "sidebar_width": getattr(self, "sidebar_width", 260),
                "active_conversation_id": getattr(self, "active_conversation_id", None),
                "reasoning_effort": getattr(self, "reasoning_effort", None),
                "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            }
            tmp = STATE_FILE.with_name(f"{STATE_FILE.name}.tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, STATE_FILE)
        except Exception:
            pass

    def get_persisted_sidebar_width(self, default: int = 260) -> int:
        w = getattr(self, "sidebar_width", default)
        return w if isinstance(w, int) and 80 <= w <= 2000 else default

    @staticmethod
    def _conversations_dir() -> str:
        return os.path.expanduser("~/.gemini/antigravity-cli/conversations")

    def conversation_exists(self, conv_id: str) -> bool:
        """Checks whether a conversation ID exists in the local Antigravity store."""
        cid = (conv_id or "").strip()
        if not cid:
            return False
        conv_dir = self._conversations_dir()
        if os.path.isdir(conv_dir):
            return os.path.isfile(os.path.join(conv_dir, f"{cid}.db"))
        brain_dir = os.path.expanduser("~/.gemini/antigravity-cli/brain")
        return os.path.isdir(os.path.join(brain_dir, cid))

    def resolve_conversation_id(self, query: str) -> Optional[str]:
        """Resolves an exact conversation ID or unambiguous prefix (e.g. 8-char ID) to its full UUID."""
        q = (query or "").strip()
        if not q:
            return None
        if self.conversation_exists(q):
            return q

        candidates: List[str] = []
        conv_dir = self._conversations_dir()
        if os.path.isdir(conv_dir):
            try:
                for entry in os.scandir(conv_dir):
                    if entry.is_file() and entry.name.endswith(".db"):
                        cid = entry.name[:-3]
                        if cid.startswith(q):
                            candidates.append(cid)
            except Exception:
                pass
        else:
            for s in self.get_saved_conversations(limit=100, filter_cwd=False):
                cid = s.get("id", "")
                if cid.startswith(q) and cid not in candidates:
                    candidates.append(cid)

        if len(candidates) == 1:
            return candidates[0]
        return None

    def get_saved_conversations(self, limit: int = 5, target_cwd: Optional[str] = None, filter_cwd: bool = True) -> List[Dict]:
        """Retrieves recent conversation sessions scoped to active or target working directory."""
        conv_dir = self._conversations_dir()
        has_conv_store = os.path.isdir(conv_dir)

        def _is_valid_cid(cid: str) -> bool:
            if not cid:
                return False
            if has_conv_store:
                return os.path.isfile(os.path.join(conv_dir, f"{cid}.db"))
            return True

        brain_dir = os.path.expanduser("~/.gemini/antigravity-cli/brain")
        dirs = []
        if os.path.isdir(brain_dir):
            try:
                for entry in os.scandir(brain_dir):
                    if entry.is_dir() and not entry.name.startswith(".") and _is_valid_cid(entry.name):
                        dirs.append((entry.stat().st_mtime, entry.path, entry.name))
            except Exception:
                pass

        dirs.sort(reverse=True, key=lambda x: x[0])
        sessions: List[Dict] = []
        seen_ids = set()

        for s in getattr(self, "recent_sessions", []):
            cid = s.get("id")
            if cid and cid not in seen_ids and _is_valid_cid(cid):
                seen_ids.add(cid)
                sessions.append(s)

        if SAVED_SESSIONS_FILE.exists():
            try:
                with open(SAVED_SESSIONS_FILE, "r", encoding="utf-8") as f:
                    cached = json.load(f)
                    for c in cached:
                        cid = c.get("id")
                        if cid and cid not in seen_ids and _is_valid_cid(cid):
                            seen_ids.add(cid)
                            sessions.append(c)
            except Exception:
                pass

        default_dir = os.path.expanduser("~") if is_appimage_mode() else str(BASE_DIR)

        for mtime, path, cid in dirs[:max(limit * 3, 50)]:
            if cid in seen_ids:
                continue
            log_file = os.path.join(path, ".system_generated", "logs", "transcript.jsonl")
            prompt = ""
            if os.path.exists(log_file):
                try:
                    with open(log_file, "r", encoding="utf-8") as f:
                        for line in f:
                            d = json.loads(line)
                            if d.get("type") == "USER_INPUT":
                                c = d.get("content", "")
                                if "<USER_REQUEST>" in c:
                                    c = c.split("<USER_REQUEST>")[1].split("</USER_REQUEST>")[0]
                                prompt = c.strip()
                                if prompt:
                                    break
                except Exception:
                    pass
            if not prompt:
                prompt = f"Conversation {cid[:8]}"

            clean_p = " ".join(prompt.split())
            sessions.append({
                "id": cid,
                "prompt": clean_p,
                "mtime": mtime,
                "time_str": format_relative_time(mtime),
                "full_prompt": prompt,
                "cwd": default_dir,
            })
            seen_ids.add(cid)

        if not filter_cwd:
            sessions.sort(key=lambda x: x.get("mtime", 0.0), reverse=True)
            return sessions[:limit]

        # Filter sessions by directory (each directory shows its own specific sessions)
        cwd_filter = os.path.abspath(target_cwd) if target_cwd else (os.path.abspath(self.cwd) if getattr(self, "cwd", None) else None)

        filtered: List[Dict] = []
        for s in sessions:
            s_cwd = s.get("cwd")
            if s_cwd:
                try:
                    if cwd_filter and os.path.samefile(s_cwd, cwd_filter):
                        filtered.append(s)
                except (FileNotFoundError, OSError):
                    if cwd_filter and os.path.abspath(s_cwd) == cwd_filter:
                        filtered.append(s)
            else:
                # Sessions without an explicit cwd recorded belong to the default project workspace
                if not cwd_filter or cwd_filter == default_dir:
                    filtered.append(s)

        filtered.sort(key=lambda x: x.get("mtime", 0.0), reverse=True)
        return filtered[:limit]

    def record_conversation_session(self, conv_id: str, prompt: str) -> None:
        """Records an active conversation session into memory and state cache."""
        if not conv_id:
            return
        if not hasattr(self, "recent_sessions"):
            self.recent_sessions = []

        # Preserve initial session title across follow-up turns in the same conversation
        existing = next((s for s in self.recent_sessions if s.get("id") == conv_id), None)
        if not existing and SAVED_SESSIONS_FILE.exists():
            try:
                with open(SAVED_SESSIONS_FILE, "r", encoding="utf-8") as f:
                    cached = json.load(f)
                existing = next((c for c in cached if c.get("id") == conv_id), None)
            except Exception:
                existing = None

        existing_prompt = (existing or {}).get("prompt", "")
        has_real_title = bool(existing_prompt and not existing_prompt.startswith("Conversation "))
        clean_p = existing_prompt if has_real_title else (" ".join(prompt.split()) if prompt else f"Conversation {conv_id[:8]}")
        full_p = (existing or {}).get("full_prompt") if has_real_title else prompt

        mtime = time.time()
        item = {
            "id": conv_id,
            "prompt": clean_p,
            "mtime": mtime,
            "time_str": format_relative_time(mtime),
            "full_prompt": full_p,
            "cwd": self.cwd,
        }
        self.recent_sessions = [s for s in self.recent_sessions if s.get("id") != conv_id]
        self.recent_sessions.insert(0, item)
        self.save_sessions_cache()

    def save_sessions_cache(self) -> None:
        """Saves recent conversation sessions across all directories to disk."""
        try:
            sessions = self.get_saved_conversations(limit=100, filter_cwd=False)
            tmp = SAVED_SESSIONS_FILE.with_name(f"{SAVED_SESSIONS_FILE.name}.tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(sessions, f, indent=2)
            os.replace(tmp, SAVED_SESSIONS_FILE)
        except Exception:
            pass

    def set_cwd(self, target: str) -> None:
        """Safely updates active working directory and persists to state file."""
        if target and os.path.isdir(target):
            self.previous_cwd = self.cwd
            self.cwd = os.path.abspath(target)
            self.save_state()

    def get_mode_flags(self) -> List[str]:
        info = AVAILABLE_MODES.get(self.execution_mode)
        if info:
            flags = list(info.get("flags", []))
        else:
            flags = ["--mode", "auto", "--dangerously-skip-permissions"]
        effort = getattr(self, "reasoning_effort", None)
        if effort in ("low", "medium", "high", "xhigh", "max"):
            flags.extend(["--effort", effort])
        return flags

    def set_execution_mode(self, mode_id: str, save: bool = True) -> None:
        if mode_id in AVAILABLE_MODES:
            self.execution_mode = mode_id
            self.agent_mode = (mode_id != "shell")
            if save:
                self.save_state()

    def _short_path(self, p: str) -> str:
        home = os.path.expanduser("~")
        if p.startswith(home):
            return "~" + p[len(home):]
        return p

    @staticmethod
    def _match_model(query: str, all_models: List[Tuple[str, str, str]]) -> Optional[Tuple[str, str]]:
        """Matches a model by exact ID/name, raw custom model_name, or unambiguous substring."""
        q = (query or "").strip().lower()
        if not q:
            return None
        for mid, mname, _ in all_models:
            if mid.lower() == q or mname.lower() == q:
                return mid, mname
        # Strip bracket badge like "[FREE]" / "[OPENROUTER]" from display name
        for mid, mname, _ in all_models:
            base_name = re.sub(r"\s*\[[^\]]+\]\s*$", "", mname).strip().lower()
            if base_name == q:
                return mid, mname
        # Unambiguous partial match
        partials = [
            (mid, mname)
            for mid, mname, _ in all_models
            if q in mid.lower() or q in mname.lower()
        ]
        if len(partials) == 1:
            return partials[0]
        return None

    def resolve_instruction(self, text: str) -> Tuple[str, Optional[str], Optional[str]]:
        """Resolves natural language instruction, slash command, or raw shell command."""
        raw = text.strip()
        lower = raw.lower()

        # 0. Immediate Slash Commands
        resume_match = re.match(r"^/resume(?:\s+([a-zA-Z0-9_\-]+))?$", raw.strip(), re.IGNORECASE)
        if resume_match:
            target_id = resume_match.group(1) or ""
            return "Resume Conversation Session", f"__RESUME__{target_id}", None

        if raw == "/clear" or lower == "clear screen":
            return "Clear Terminal", "__CLEAR__", None

        if raw == "/help" or lower in ["help", "commands", "/commands"]:
            return "Antigravity Command Guide", "__HELP__", None

        if raw in ["/about", "/logo"] or lower in ["/about", "/logo", "show logo", "software logo", "display logo"]:
            return "About MadCoder Agent & Logo", "__ABOUT__", None

        # Voice Call & Gateway
        if raw in ["/call", "/voice"] or lower in ["call", "voice", "voice call", "/call", "/voice", "open call", "start call"]:
            return "Live Voice Call", "__CALL__", None

        # Desktop App Shortcuts
        if re.match(r"^(?:open|launch|show)\s+(?:the\s+)?(?:system\s+)?(?:settings?|control\s+center)$", lower):
            return "Open System Settings", "gnome-control-center &", "⚙️ Opening GNOME System Settings on your desktop..."

        if re.match(r"^(?:open|launch|show)\s+(?:the\s+)?(?:file\s+manager|files|nautilus)$", lower):
            return "Open Files", "nautilus ~ &", "📁 Opening GNOME Files (Nautilus)..."

        if re.match(r"^(?:open|launch|show)\s+(?:the\s+)?(?:terminal|console)$", lower):
            return "Open Terminal", "gnome-terminal &", "💻 Opening GNOME Terminal..."

        # Browser Helper & Autonomous Dev/Test/Fix Routing
        if re.match(r"^/(?:autofix|webtest)(?:\s+.*)?$", raw, re.IGNORECASE):
            if self.execution_mode != "auto":
                self.set_execution_mode("auto")
            clean_req = strip_autodev_slash_prefix(raw)
            flags = self.get_mode_flags()
            flags_str = " ".join(flags) if flags else ""
            safe_prompt = shlex.quote(clean_req)
            shell_cmd = f"agy {flags_str} --model {self.model_id} -p {safe_prompt}".strip()
            return f"Autonomous Auto-Fix: {clean_req}", shell_cmd, None

        browser_match = re.match(r"^/(?:browser|preview|web|helium)(?:\s+(.*))?$", raw, re.IGNORECASE)
        if browser_match:
            browser_arg = (browser_match.group(1) or "").strip() or "http://localhost:5173"
            if should_route_to_agent_over_browser(raw):
                if self.execution_mode != "auto":
                    self.set_execution_mode("auto")
                flags = self.get_mode_flags()
                flags_str = " ".join(flags) if flags else ""
                safe_prompt = shlex.quote(browser_arg)
                shell_cmd = f"agy {flags_str} --model {self.model_id} -p {safe_prompt}".strip()
                return f"Autonomous Browser Test & Fix: {browser_arg}", shell_cmd, None
            return "Helium Browser Helper", f"__HELIUM__{browser_arg}", None

        site_match = re.match(
            r"^(?:open|check|test|inspect|visit)\s+(?:the\s+)?(?:website|site|url|page|web|browser)?\s*(https?://[^\s]+|localhost:[0-9]+[^\s]*|[0-9]{1,3}(?:\.[0-9]{1,3}){3}(?::[0-9]+)?[^\s]*)(?:\s+(?:and\s+)?(.*))?$",
            raw,
            re.IGNORECASE,
        )
        if site_match and not should_route_to_agent_over_browser(raw):
            target_url = site_match.group(1).strip()
            extra_inst = (site_match.group(2) or "").strip()
            verb = raw.split()[0].lower()
            prefix = "inspect " if verb in ("inspect", "check", "test") else ""
            return "Helium Browser Helper", f"__HELIUM__{prefix}{target_url} {extra_inst}".strip(), None

        if raw == "/status" or lower in ["status", "session status", "/info"]:
            return "Antigravity Session Status", "__STATUS__", None

        if raw == "/model" or lower in ["change model", "select model", "/models"]:
            return "Antigravity Model Selection", "__MODEL__", None

        if lower.startswith("/model "):
            req_model = raw.split(None, 1)[1].strip()
            all_models = get_available_models()
            matched = self._match_model(req_model, all_models)
            if not matched:
                refresh_builtin_models_from_agy(timeout=5.0)
                all_models = get_available_models()
                matched = self._match_model(req_model, all_models)
            if matched:
                self.model_id, self.model_name = matched
                self.save_state()
                return "Model Switched", f"__MODEL_SET__{self.model_id}|{self.model_name}", f"🤖 Model switched to: <b>{html.escape(self.model_name)}</b> (<code>{html.escape(self.model_id)}</code>)"
            avail = ", ".join(m[0] for m in all_models)
            return "Model Not Found", None, f"⚠️ Unknown model '{html.escape(req_model)}'. Available: {html.escape(avail)}"

        if raw in ["/settings", "/config"] or lower in ["settings", "config"]:
            return "Antigravity Settings", "__SETTINGS__", None

        if raw in ["/update", "/upgrade"] or lower in ["check for updates", "check updates", "update app", "update software", "self update"]:
            return "Check & Install GitHub Updates", "__UPDATE__", None

        # Font customization (/font [path_or_family] [size])
        if raw == "/font" or lower in ["/fonts", "change font", "font settings"]:
            return "Typography & Font Settings", "__FONT__", None
        if raw.startswith("/font ") or raw.startswith("/setfont "):
            arg = raw.split(" ", 1)[1].strip()
            return f"Font Setting: {arg}", f"__FONT__{arg}", None

        if raw in ["/accounts", "/account"] or lower in ["accounts", "account", "switch account"]:
            return "Google Antigravity Accounts", "__ACCOUNTS__", None

        if raw in ["/login", "/signin"] or lower in ["login", "sign in", "signin"]:
            return "Sign in to Antigravity / Connect API", "__LOGIN__", None

        if raw in ["/logout", "/signout"] or lower in ["logout", "sign out", "signout"]:
            return "Sign out of Antigravity", "__LOGOUT__", None

        if raw in ["/limits", "/limit", "/quota", "/quotas"] or lower in ["limits", "model limits", "fetch limits", "quota"]:
            return "Fetch Live Model Limits", "__LIMITS__", None

        if raw in ["/connect", "/addapi"] or lower in ["connect api", "add api"]:
            return "Connect AI API Provider", "__CONNECT_API__", None

        if raw.startswith("/switch"):
            return "Switch Account", f"__SWITCH__{raw[7:].strip()}", None

        if raw in ["/exit", "/quit"] or lower in ["exit", "quit"]:
            return "Exit Session", "__EXIT__", None

        # Mode quick text shortcuts
        if lower in ["/auto", "mode auto"]:
            self.set_execution_mode("auto")
            return "Switched to Auto Mode", None, "⚡ Execution mode set to: <b>Auto Mode</b> (--mode auto, auto-approved tools)"

        if lower in ["/plan", "mode plan"]:
            self.set_execution_mode("plan")
            return "Switched to Plan Mode", None, "📋 Execution mode set to: <b>Plan Mode</b> (--mode plan, strategic roadmap formulation)"

        if lower in ["/accept-edits", "mode accept-edits", "mode edits"]:
            self.set_execution_mode("accept-edits")
            return "Switched to Accept-Edits Mode", None, "✏️ Execution mode set to: <b>Accept-Edits Mode</b> (--mode accept-edits, auto-apply file modifications)"

        if lower in ["/safe", "mode safe", "mode interactive"]:
            self.set_execution_mode("interactive")
            return "Switched to Safe Mode", None, "🛡️ Execution mode set to: <b>Interactive Safe Mode</b> (prompts before actions)"

        if lower in ["shell", "bash", "terminal mode", "/shell"]:
            self.set_execution_mode("shell")
            return "Shell Mode Activated", None, "🐚 Switched back to Standard Linux Shell mode. (Prompt: ❯)"

        # Reasoning Effort (/effort [low|medium|high|xhigh|max])
        eff_match = re.match(r"^/effort(?:\s+(low|medium|high|xhigh|max))?$", raw, re.IGNORECASE)
        if eff_match:
            level = (eff_match.group(1) or "").lower()
            if level:
                self.reasoning_effort = level
                self.save_state()
                return (
                    "Reasoning Effort Updated",
                    None,
                    f"🧠 Reasoning effort set to: <b>{level.upper()}</b> "
                    f"(--effort {level}) — applied to every agy request.",
                )
            current = getattr(self, "reasoning_effort", None) or "default (CLI standard)"
            return (
                "Reasoning Effort",
                None,
                f"🧠 Active reasoning effort: <b>{current}</b>\n"
                "Usage: /effort low | medium | high | xhigh | max",
            )

        # Directory Navigation
        if lower in ["pwd", "where am i", "current dir", "current directory"]:
            return "Current working directory", None, f"📂 Active Directory:\n<b>{html.escape(self.cwd)}</b>"

        is_cd_cmd = False
        target_path = None
        cd_match = re.match(
            r"^(?:cd|navigate to|go to|change dir to|switch to)(?:\s+(?:the\s+)?(?:file\s+)?(?:directory|folder|dir|path))?[:\s]*(.*)$",
            raw,
            re.IGNORECASE,
        )
        if cd_match:
            is_cd_cmd = True
            dest = cd_match.group(1).strip()
            if dest.lower().startswith("to "):
                dest = dest[3:].strip()
            sub_cd = re.search(r"\bcd\s+([~/\w.\-]+(?:/[~/\w.\-]+)*|\"[^\"]+\"|'[^']+')", dest, re.IGNORECASE)
            if sub_cd:
                dest = sub_cd.group(1).strip("\"' \t")
            target_path = dest.strip("\"' \t")
        elif re.search(r"(?:go\s+to|navigate\s+to|change\s+dir\s+to|switch\s+to).*?\bcd\s+([~/\w.\-]+(?:/[~/\w.\-]+)*|\"[^\"]+\"|'[^']+')", raw, re.IGNORECASE):
            emb_match = re.search(r"(?:go\s+to|navigate\s+to|change\s+dir\s+to|switch\s+to).*?\bcd\s+([~/\w.\-]+(?:/[~/\w.\-]+)*|\"[^\"]+\"|'[^']+')", raw, re.IGNORECASE)
            if emb_match:
                is_cd_cmd = True
                target_path = emb_match.group(1).strip("\"' \t")

        if is_cd_cmd and target_path is not None:
            return self._handle_cd(target_path)

        # Antigravity Agent Mode
        if lower in ["agy", "open agy", "launch agy", "antigravity", "open antigravity"]:
            self.set_execution_mode("auto")
            banner = (
                "┌────────────────────────────────────────────────────────┐\n"
                "│ ⚡ Antigravity AI Agent (agy) Active                    │\n"
                f"│ Workspace: {self._short_path(self.cwd):<44}│\n"
                f"│ Mode: {AVAILABLE_MODES[self.execution_mode]['name']:<46}│\n"
                f"│ Active Model: {self.model_name:<41}│\n"
                "│ Dropdown [ ⚡ Mode ▾ ] allows selecting all agy modes  │\n"
                "│ (/plan, /goal, /accept-edits, /compact, /browser, etc.)│\n"
                "└────────────────────────────────────────────────────────┘"
            )
            return "Antigravity Agent Mode Activated", None, banner

        if lower.startswith("agy ") or lower.startswith("antigravity "):
            prefix_len = 4 if lower.startswith("agy ") else 12
            user_prompt = raw[prefix_len:].strip()
            first_tok = user_prompt.split()[0] if user_prompt else ""
            if user_prompt.startswith("-") or first_tok in [
                "acp", "agent", "agents", "changelog", "conversations", "help",
                "install", "mcp", "mic-serve", "models", "plugin", "plugins",
                "remote-control", "update", "usage",
            ]:
                return "Antigravity CLI", raw, None
            else:
                flags = self.get_mode_flags()
                flags_str = " ".join(flags) if flags else ""
                safe_prompt = shlex.quote(user_prompt)
                shell_cmd = f"agy {flags_str} --model {self.model_id} -p {safe_prompt}".strip()
                return f"Antigravity Agent: {user_prompt}", shell_cmd, None

        if any(w in lower for w in ["antigravity status", "check agy"]):
            return "Antigravity CLI Status", "agy --version && agy --help | head -n 15", None

        # Slash command or Agent instruction
        if raw.startswith("/") or self.agent_mode:
            first_word = raw.split()[0] if raw.split() else ""
            tokens = raw.split()
            is_shell_cmd = (
                bool(shutil.which(first_word))
                or first_word in [
                    "ls", "cat", "echo", "pwd", "grep", "find", "mkdir", "rm", "cp", "mv",
                    "chmod", "chown", "touch", "df", "free", "ps", "top", "kill", "git",
                    "python3", "python", "pip", "dnf", "systemctl", "journalctl", "ip", "curl", "clear"
                ]
            )
            # Words like "test" and "find" are POSIX shell commands, so treat "test <page/app>"
            # without CLI flags as an autonomous agent instruction rather than /usr/bin/test.
            if first_word in ("test", "find") and not any(t.startswith("-") for t in tokens[1:]):
                is_shell_cmd = False
            if raw.startswith("/") or not is_shell_cmd or len(tokens) > 3:
                flags = self.get_mode_flags()
                flags_str = " ".join(flags) if flags else ""
                safe_prompt = shlex.quote(raw)
                shell_cmd = f"agy {flags_str} --model {self.model_id} -p {safe_prompt}".strip()
                return f"Antigravity Agent: {raw}", shell_cmd, None

        # Quick System Diagnostics
        if any(w in lower for w in ["check disk", "disk space", "storage", "free disk"]):
            return "Filesystem Storage Usage", "df -h / /home", None

        if any(w in lower for w in ["check ram", "ram usage", "memory usage", "free ram"]):
            return "RAM & Memory Utilization", "free -h", None

        if any(w in lower for w in ["system info", "fedora version", "os info", "kernel version"]):
            return "Fedora System & Kernel Info", "cat /etc/os-release | grep PRETTY_NAME && uname -srmo", None

        if any(w in lower for w in ["uptime", "how long system running"]):
            return "System Uptime", "uptime -p && uptime", None

        if any(w in lower for w in ["top cpu", "cpu usage", "cpu processes", "what is using cpu"]):
            return "Top 10 CPU Consumers", "ps aux --sort=-%cpu | head -n 11", None

        if any(w in lower for w in ["top ram", "top memory", "memory processes"]):
            return "Top 10 Memory Consumers", "ps aux --sort=-%mem | head -n 11", None

        if any(w in lower for w in ["my ip", "ip address", "network ip", "network interfaces"]):
            return "Network IP Addresses", "ip -br a", None

        if any(w in lower for w in ["public ip", "external ip"]):
            return "Public Internet IP", "curl -s --max-time 5 ifconfig.me || curl -s --max-time 5 icanhazip.com", None

        if any(w in lower for w in ["check updates", "system update", "dnf update"]):
            return "Available Fedora Updates", "dnf check-update", None

        if any(w in lower for w in ["list files", "show files", "what files are here"]):
            return "Directory Contents", "ls -lah --color=never", None

        if any(w in lower for w in ["open nautilus", "open files", "file manager"]):
            return "Launch GNOME Files (Nautilus)", f"nautilus '{self.cwd}' >/dev/null 2>&1 & echo 'Launched GNOME Files in {self.cwd}'", None

        # Direct Shell command fallback
        return f"Shell Command: {raw}", raw, None

    def _handle_cd(self, dest: str) -> Tuple[str, Optional[str], Optional[str]]:
        dest = dest.strip().strip("\"' \t\n\r")
        lower = dest.lower()
        for pfx in [
            "go to the file directory. cd ", "go to the file directory.", "go to directory ",
            "go to folder ", "go to dir ", "go to the directory ", "go to the folder ",
            "to the file directory. cd ", "to directory ", "to folder ", "to ",
            "the file directory. cd ", "the directory ", "the folder ", "directory ", "folder ", "dir ",
        ]:
            if lower.startswith(pfx):
                dest = dest[len(pfx):].strip().strip("\"' \t\n\r")
                lower = dest.lower()
                break

        sub_cd = re.search(r"\bcd\s+([~/\w.\-]+(?:/[~/\w.\-]+)*|\"[^\"]+\"|'[^']+')", dest, re.IGNORECASE)
        if sub_cd:
            dest = sub_cd.group(1).strip("\"' \t")

        dest = dest.rstrip(".!?;:,")
        home = os.path.expanduser("~")

        if not dest or dest == "~":
            target = home
        elif dest == "-":
            target = self.previous_cwd if (self.previous_cwd and os.path.isdir(self.previous_cwd)) else home
        elif dest.startswith("~/"):
            target = os.path.join(home, dest[2:])
        elif os.path.isabs(dest):
            target = dest
        else:
            cand = os.path.join(self.cwd, dest)
            if os.path.isdir(cand):
                target = cand
            else:
                cand_home = os.path.join(home, dest)
                if os.path.isdir(cand_home):
                    target = cand_home
                elif self.previous_cwd and os.path.isdir(os.path.join(self.previous_cwd, dest)):
                    target = os.path.join(self.previous_cwd, dest)
                else:
                    norm_target = dest.strip("/")
                    search_roots = [self.cwd, os.path.join(home, "Documents"), home]
                    found = None
                    for root in search_roots:
                        if not os.path.isdir(root):
                            continue
                        for dirpath, dirnames, _ in os.walk(root):
                            dirnames[:] = [d for d in dirnames if not d.startswith(".") and d not in ("node_modules", ".venv", "__pycache__", "dist", "build")]
                            depth = dirpath[len(root):].count(os.sep)
                            if depth > 4:
                                dirnames.clear()
                                continue
                            if dirpath.endswith("/" + norm_target) or os.path.basename(dirpath) == norm_target:
                                found = dirpath
                                break
                        if found:
                            break
                    target = found if found else cand

        target = os.path.abspath(target)

        if not os.path.exists(target):
            return "Directory Error", None, f"bash: cd: {dest}: No such file or directory"
        if not os.path.isdir(target):
            return "Directory Error", None, f"bash: cd: {dest}: Not a directory"
        if not os.access(target, os.X_OK):
            return "Directory Error", None, f"bash: cd: {dest}: Permission denied"

        self.previous_cwd = self.cwd
        self.cwd = target
        self.save_state()
        return "Directory Changed", None, f"📁 Directory changed to: {self.cwd}"
