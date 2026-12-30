#!/usr/bin/env python3
"""
Telegram-Controlled Remote Linux AI Agent (remote-linux-agent)
==============================================================
A secure, stateful Telegram bot for remote Linux system administration
and local CLI automation (e.g., Antigravity CLI 'agy') on Fedora Linux.

Features:
- Strict User ID Authentication
- Stateful Working Directory (cd and pwd support)
- Command execution with timeout and output capture
- Smart chunking and document fallback for large outputs
- Persistent background execution via systemd
"""

import asyncio
import html
import io
import json
import logging
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from dotenv import load_dotenv
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    ApplicationBuilder,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    CallbackQueryHandler,
    filters,
)
import voice_manager

# ---------------------------------------------------------------------------
# Logging Configuration
# ---------------------------------------------------------------------------
logging.basicConfig(
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    level=logging.INFO,
    handlers=[
        logging.StreamHandler(sys.stdout),
    ],
)
logger = logging.getLogger("remote-linux-agent")

# ---------------------------------------------------------------------------
# Environment and Configuration (imported from core)
# ---------------------------------------------------------------------------
from core.config import (
    BASE_DIR,
    ENV_FILE,
    STATE_FILE,
    TASKS_FILE,
    get_allowed_user_ids as core_get_allowed_user_ids,
    get_extended_env,
    BUILTIN_MODELS,
    AVAILABLE_MODELS,
    DEFAULT_MODEL_ID,
    DEFAULT_MODEL_NAME,
    get_available_models,
    sync_available_models,
    refresh_builtin_models_from_agy,
)
from core.autodev import (
    augment_prompt_for_autodev,
    needs_autonomous_browser_workflow,
    should_route_to_agent_over_browser,
)
from core.runner import build_agy_args
from core.custom_models import custom_models_manager, SUPPORTED_PROVIDERS
from core.model_limits import model_limit_fetcher
from core.accounts import AntigravityAccountManager
from core.telegram_service import markdown_to_telegram_html, split_telegram_html_chunks
from core.updater import updater, auto_update_enabled, reexec_current_process
from core.tasks import (
    task_manager,
    record_task_for_desktop as core_record_task_for_desktop,
    mark_task_status as core_mark_task_status,
)
from core.decorators import safe_call, measure_time

ENV_PATH = ENV_FILE
load_dotenv(dotenv_path=ENV_PATH, override=True)

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
ALLOWED_USER_ID_RAW = os.getenv("ALLOWED_USER_ID", "").strip()
COMMAND_TIMEOUT = int(os.getenv("COMMAND_TIMEOUT", "60"))
MAX_MESSAGE_LENGTH = 3800  # Safe boundary below Telegram's 4096 character limit
FILE_FALLBACK_THRESHOLD = 12000  # Outputs larger than this will be sent as a file


def get_allowed_user_ids(allowed_str: Optional[str] = None) -> Set[int]:
    """Parse ALLOWED_USER_ID as a set of integer Telegram user IDs."""
    if allowed_str is None:
        allowed_str = globals().get("ALLOWED_USER_ID_RAW", os.getenv("ALLOWED_USER_ID", ""))
    return core_get_allowed_user_ids(allowed_str)


ALLOWED_USER_IDS = get_allowed_user_ids()


# ---------------------------------------------------------------------------
# Stateful Agent Tracking
# ---------------------------------------------------------------------------
class AgentState:
    """Maintains stateful context across Telegram requests."""

    def __init__(self, state_file: Optional[Path] = None, load_persisted: bool = True):
        self.state_file = state_file or STATE_FILE
        default_dir = os.path.expanduser("~")
        self.cwd: str = default_dir if os.path.isdir(default_dir) else "/"
        self.previous_cwd: str = self.cwd
        self.mode: str = "Antigravity AI Agent"
        self.model: str = DEFAULT_MODEL_ID
        self.model_name: str = DEFAULT_MODEL_NAME
        self.lock = asyncio.Lock()
        if load_persisted:
            self.load_state()

    def load_state(self):
        """Loads persisted active working directory from state file."""
        if self.state_file.exists():
            try:
                with open(self.state_file, "r") as f:
                    data = json.load(f)
                    p = data.get("cwd", "")
                    if p and os.path.isdir(p):
                        self.cwd = os.path.abspath(p)
                    prev = data.get("previous_cwd", "")
                    if prev and os.path.isdir(prev):
                        self.previous_cwd = os.path.abspath(prev)
                    if "model_id" in data:
                        self.model = data["model_id"]
                    elif "model" in data:
                        self.model = data["model"]
                    if "model_name" in data:
                        self.model_name = data["model_name"]
                    builtin_ids = {m[0] for m in BUILTIN_MODELS}
                    if self.model not in builtin_ids and not custom_models_manager.is_custom_model(self.model):
                        self.model = DEFAULT_MODEL_ID
                        self.model_name = DEFAULT_MODEL_NAME
            except Exception:
                pass

    def save_state(self):
        """Atomically persists active working directory so application close/reboot never resets path."""
        try:
            data = {
                "cwd": self.cwd,
                "previous_cwd": self.previous_cwd,
                "execution_mode": "auto",
                "mode": self.mode,
                "model_id": self.model,
                "model": self.model,
                "model_name": self.model_name,
                "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            }
            tmp = self.state_file.with_name(f"{self.state_file.name}.tmp")
            with open(tmp, "w") as f:
                json.dump(data, f, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.state_file)
        except Exception:
            pass

    def save(self):
        """Convenience alias for save_state()."""
        return self.save_state()


state = AgentState()


# ---------------------------------------------------------------------------
# Security & Access Verification
# ---------------------------------------------------------------------------
def is_authorized(user_id: Optional[int]) -> bool:
    """Check if the requesting Telegram user ID is authorized."""
    if user_id is None:
        return False
    # If ALLOWED_USER_IDS is empty, no user is permitted until configured
    return user_id in ALLOWED_USER_IDS


async def reject_unauthorized(update: Update) -> None:
    """Handle unauthorized message attempts with logging and a helpful message."""
    user = update.effective_user
    user_id = user.id if user else "Unknown"
    username = f"@{user.username}" if (user and user.username) else "No Username"
    full_name = user.full_name if user else "Unknown"

    logger.warning(
        f"Unauthorized access attempt from User ID: {user_id} ({full_name}, {username})"
    )

    if update.effective_message:
        reply = (
            "⛔ <b>Access Denied: Unauthorized User</b>\n\n"
            f"Your Telegram User ID is: <code>{user_id}</code>\n"
            "This agent only accepts commands from configured administrators.\n\n"
            "<i>To authorize yourself, add this ID to <code>ALLOWED_USER_ID</code> in <code>.env</code>.</i>"
        )
        await update.effective_message.reply_text(reply, parse_mode=ParseMode.HTML)


# ---------------------------------------------------------------------------
# Stateful Directory Navigation (cd & pwd)
# ---------------------------------------------------------------------------
def handle_cd(target_arg: str, agent_state: AgentState) -> tuple[bool, str]:
    """
    Parse and execute a directory change (cd), updating persistent state.
    Supports:
      - cd or cd ~        -> Home directory
      - cd -              -> Previous working directory
      - cd /abs/path      -> Absolute path
      - cd relative/path  -> Relative path resolved from active CWD
      - smart lookup      -> Deep subdirectory resolution (e.g. 'edutech', 'Code')
    """
    dest = target_arg.strip().strip("\"' \t\n\r")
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
        target = agent_state.previous_cwd if (agent_state.previous_cwd and os.path.isdir(agent_state.previous_cwd)) else home
    elif dest.startswith("~/"):
        target = os.path.join(home, dest[2:])
    elif os.path.isabs(dest):
        target = dest
    else:
        cand = os.path.join(agent_state.cwd, dest)
        if os.path.isdir(cand):
            target = cand
        else:
            cand_home = os.path.join(home, dest)
            if os.path.isdir(cand_home):
                target = cand_home
            elif agent_state.previous_cwd and os.path.isdir(os.path.join(agent_state.previous_cwd, dest)):
                target = os.path.join(agent_state.previous_cwd, dest)
            else:
                norm_target = dest.strip("/")
                search_roots = [agent_state.cwd, os.path.join(home, "Documents"), home]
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

    # Validation checks
    if not os.path.exists(target):
        return False, f"bash: cd: {target_arg}: No such file or directory"
    if not os.path.isdir(target):
        return False, f"bash: cd: {target_arg}: Not a directory"
    if not os.access(target, os.X_OK):
        return False, f"bash: cd: {target_arg}: Permission denied"

    # Update persistent state
    agent_state.previous_cwd = agent_state.cwd
    agent_state.cwd = target
    agent_state.save_state()
    return True, f"📁 <b>Working Directory Changed:</b>\n<code>{html.escape(agent_state.cwd)}</code>"


# ---------------------------------------------------------------------------
# Shell Execution Engine
# ---------------------------------------------------------------------------
def run_shell(command: str, cwd: str, timeout: int) -> tuple[int, str, str, bool]:
    """
    Execute a shell command via subprocess.run within the active CWD.
    Returns: (exit_code, stdout, stderr, timed_out)
    """
    env = get_extended_env()
    try:
        proc = subprocess.run(
            command,
            shell=True,
            cwd=cwd,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
            executable="/bin/bash",
            env=env,
        )
        return proc.returncode, proc.stdout, proc.stderr, False
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout if isinstance(exc.stdout, str) else (
            exc.stdout.decode("utf-8", "replace") if exc.stdout else ""
        )
        stderr = exc.stderr if isinstance(exc.stderr, str) else (
            exc.stderr.decode("utf-8", "replace") if exc.stderr else ""
        )
        return -1, stdout, stderr, True
    except Exception as exc:
        return -1, "", str(exc), False


def run_agy_agent(prompt: str, cwd: str, timeout: int = 120, model: str = "") -> Tuple[int, str, str, bool]:
    """Runs Antigravity CLI or custom model API and extracts agent thinking, code writing, and response."""
    if not model:
        try:
            state.load_state()
        except Exception:
            pass
    active_model = model or getattr(state, "model", DEFAULT_MODEL_ID)

    # If active model is a user-added custom model, execute directly via API (multi-step agent loop)
    if custom_models_manager.is_custom_model(active_model):
        sys_prompt = (
            f"You are MadCoder AI agent operating on Linux in directory '{cwd}'.\n"
            "Respond helpfully and clearly to the user.\n"
            "When you need to run shell commands or inspect/edit files, wrap each command in a ```bash ... ``` block.\n"
            "Command outputs will be returned to you so you can continue and finish the task."
        )
        messages_hist: List[Dict[str, str]] = [{"role": "user", "content": prompt}]
        out_sections: List[str] = []
        last_reply = ""
        for _turn in range(4):
            ok, reply = custom_models_manager.chat_completion(
                model_id=active_model,
                prompt=prompt,
                system_prompt=sys_prompt,
                timeout=timeout,
                messages=messages_hist,
            )
            if not ok:
                if out_sections:
                    return -1, "\n\n".join(out_sections), f"Custom Model Error: {reply}", False
                return -1, "", f"Custom Model Error: {reply}", False

            last_reply = reply
            messages_hist.append({"role": "assistant", "content": reply})
            blocks = [b.strip() for b in re.findall(r"```(?:bash|sh)?\n(.*?)```", reply, re.DOTALL) if b.strip()]
            if not blocks:
                break
            obs_parts: List[str] = []
            for c in blocks:
                rc, stdout, stderr, to = run_shell(c, cwd, timeout=60)
                combined = (stdout or stderr or "(no output)").strip()
                out_sections.append(
                    f"⚡ <b>Executed:</b> <code>{html.escape(c)}</code> (exit {rc})\n"
                    f"<pre><code>{html.escape(combined[:1000])}</code></pre>"
                )
                obs_parts.append(f"$ {c}\nexit_code={rc}\n{combined[:2500]}")
            messages_hist.append({
                "role": "user",
                "content": "Command results:\n" + "\n---\n".join(obs_parts) + "\n\nContinue if more steps are needed, or provide the final answer without bash blocks.",
            })

        if last_reply:
            out_sections.insert(0, f"🤖 <b>Agent Response ({html.escape(active_model)}):</b>\n{markdown_to_telegram_html(last_reply)}")
        return 0, "\n\n".join(out_sections), "", False

    agy_bin = shutil.which("agy") or os.path.expanduser("~/.local/bin/agy")
    if not agy_bin or not os.path.exists(agy_bin):
        return (
            -1,
            "",
            "Antigravity CLI (agy) is not installed on this machine.\n"
            "Connect any AI API instead using /addapi <provider> [api_key] (e.g. /addapi pollinations or /addapi openrouter <key>).",
            False,
        )

    env = get_extended_env(active_model)
    agent_prompt = augment_prompt_for_autodev(prompt, cwd) if needs_autonomous_browser_workflow(prompt) else prompt
    cmd = build_agy_args(
        prompt=agent_prompt,
        model_id=active_model,
        flags=["--mode", "auto", "--dangerously-skip-permissions"],
        output_format="stream-json",
    )
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
            env=env,
        )
    except Exception as exc:
        return -1, "", f"Failed to start agy: {exc}", False

    conv_id = None
    result_error = ""
    start_t = time.time()
    for line in proc.stdout:
        line_str = line.strip()
        if not line_str:
            continue
        try:
            ev = json.loads(line_str)
            if ev.get("event") == "init":
                conv_id = ev.get("conversation_id")
                break
            if ev.get("event") == "result":
                err = (ev.get("result") or {}).get("error", "")
                if err:
                    result_error = str(err).strip()
        except Exception:
            pass
        if time.time() - start_t > 15:
            break

    try:
        stdout_rem, stderr_rem = proc.communicate(timeout=timeout)
        timed_out = False
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.communicate()
        timed_out = True

    sections = []
    if conv_id:
        transcript_path_full = os.path.expanduser(
            f"~/.gemini/antigravity-cli/brain/{conv_id}/.system_generated/logs/transcript_full.jsonl"
        )
        transcript_path_compact = os.path.expanduser(
            f"~/.gemini/antigravity-cli/brain/{conv_id}/.system_generated/logs/transcript.jsonl"
        )
        transcript_path = (
            transcript_path_full
            if os.path.exists(transcript_path_full)
            else transcript_path_compact
        )
        if os.path.exists(transcript_path):
            try:
                def clean_val(val):
                    if not isinstance(val, str):
                        return str(val) if val is not None else ""
                    val = val.strip()
                    if (val.startswith('"') and val.endswith('"')) or (val.startswith("'") and val.endswith("'")):
                        try:
                            decoded = json.loads(val)
                            if isinstance(decoded, str):
                                val = decoded
                        except Exception:
                            pass
                    if val.startswith('"'):
                        val = val[1:]
                        if val.endswith('"'):
                            val = val[:-1]
                    elif val.startswith("'"):
                        val = val[1:]
                        if val.endswith("'"):
                            val = val[:-1]
                    if "\\n" in val or "\\r" in val or "\\t" in val or '\\"' in val or "\\'" in val:
                        try:
                            val = (
                                val.replace("\\r\\n", "\n")
                                .replace("\\n", "\n")
                                .replace("\\r", "\n")
                                .replace("\\t", "\t")
                                .replace('\\"', '"')
                                .replace("\\'", "'")
                            )
                        except Exception:
                            pass
                    return val

                with open(transcript_path, "r", encoding="utf-8") as f:
                    for l in f:
                        l = l.strip()
                        if not l:
                            continue
                        step = json.loads(l)
                        thinking = step.get("thinking", "").strip()
                        if thinking:
                            sections.append(f"🤔 <b>Agent Thinking:</b>\n<i>{html.escape(thinking)}</i>")
                        tool_calls = step.get("tool_calls", [])
                        for tc in tool_calls:
                            t_name = tc.get("name")
                            t_args = tc.get("args", {})
                            if t_name == "write_file":
                                p = clean_val(t_args.get("Path", "file"))
                                c = clean_val(t_args.get("Content", ""))
                                sections.append(f"📝 <b>Wrote Code ({html.escape(p)}):</b>\n<pre><code>{html.escape(c)}</code></pre>")
                            elif t_name == "edit_file":
                                p = clean_val(t_args.get("Path", "file"))
                                tgt = clean_val(t_args.get("Target", ""))
                                repl = clean_val(t_args.get("Replacement", ""))
                                from core.runner import find_edit_position
                                start_ln = find_edit_position(p, tgt, repl)
                                ln_badge = f" Ln {start_ln}" if start_ln > 1 else ""
                                sections.append(f"✏️ <b>Edited Code ({html.escape(p)}{ln_badge}):</b>\n<pre><code>{html.escape(repl)}</code></pre>")
                            elif t_name == "run_command":
                                cmd_str = clean_val(t_args.get("CommandLine", ""))
                                sections.append(f"⚙️ <b>Command:</b> <code>{html.escape(cmd_str)}</code>")
                        if step.get("type") == "GENERIC" and step.get("content"):
                            sections.append(f"<b>Output:</b>\n<pre><code>{html.escape(step['content'].strip())}</code></pre>")
                        if step.get("type") == "PLANNER_RESPONSE" and step.get("content"):
                            sections.append(f"💬 <b>Response:</b>\n{markdown_to_telegram_html(step['content'].strip())}")
            except Exception:
                pass

    if sections:
        output_str = "\n\n".join(sections)
    elif result_error or (proc.returncode and stderr_rem):
        output_str = f"❌ <b>Agent Error:</b>\n<pre><code>{html.escape((result_error or stderr_rem).strip())}</code></pre>"
    else:
        output_str = stdout_rem or "(No output produced)"

    return proc.returncode, output_str, stderr_rem, timed_out


# ---------------------------------------------------------------------------
# Telegram Response Sender & Smart Chunking
# ---------------------------------------------------------------------------
def split_chunks(text: str, chunk_size: int = MAX_MESSAGE_LENGTH) -> list[str]:
    """Split long text into safe chunks without cutting in awkward places."""
    chunks = []
    lines = text.splitlines(keepends=True)
    current_chunk = []
    current_len = 0

    for line in lines:
        if current_len + len(line) > chunk_size:
            if current_chunk:
                chunks.append("".join(current_chunk))
                current_chunk = []
                current_len = 0
            # If a single line itself exceeds chunk_size, split by characters
            while len(line) > chunk_size:
                chunks.append(line[:chunk_size])
                line = line[chunk_size:]
        current_chunk.append(line)
        current_len += len(line)

    if current_chunk:
        chunks.append("".join(current_chunk))
    return chunks


async def send_formatted_output(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    header: str,
    output: str,
    footer: str = "",
    is_html: bool = False,
) -> None:
    """
    Deliver command outputs to Telegram using HTML code blocks or rich HTML formatting.
    If the output is exceedingly large, it sends a preview message and
    attaches the complete raw log as a downloadable document.
    """
    chat_id = update.effective_chat.id
    clean_output = output.strip()

    if not clean_output:
        message = f"{header}\n\n<i>(No output produced)</i>"
        if footer:
            message += f"\n\n{footer}"
        await context.bot.send_message(
            chat_id=chat_id,
            text=message,
            parse_mode=ParseMode.HTML,
        )
        return

    # If output is too massive for a few text messages, send document
    if len(clean_output) > FILE_FALLBACK_THRESHOLD:
        if is_html:
            preview_body = split_telegram_html_chunks(clean_output, MAX_MESSAGE_LENGTH)[0]
        else:
            preview_body = f"<pre><code>{html.escape(clean_output[:MAX_MESSAGE_LENGTH])}</code></pre>"
        preview_msg = (
            f"{header}\n"
            f"⚠️ <i>Output length ({len(clean_output)} chars) exceeds display limit. "
            f"Showing preview below; full output attached as document.</i>\n\n"
            f"{preview_body}\n"
            f"<i>... [truncated]</i>\n\n{footer}"
        )
        await context.bot.send_message(
            chat_id=chat_id,
            text=preview_msg,
            parse_mode=ParseMode.HTML,
        )

        # Send full output as document attachment
        doc_bytes = clean_output.encode("utf-8")
        bio = io.BytesIO(doc_bytes)
        bio.name = "output.log"
        await context.bot.send_document(
            chat_id=chat_id,
            document=bio,
            caption="📄 Full Command Output Log",
        )
        return

    # Output fits in standard chunks
    chunks = split_telegram_html_chunks(clean_output, MAX_MESSAGE_LENGTH) if is_html else split_chunks(clean_output, MAX_MESSAGE_LENGTH)
    for i, chunk in enumerate(chunks):
        if i == 0:
            prefix = f"{header}\n\n"
        else:
            prefix = f"<b>[Part {i + 1}/{len(chunks)}]</b>\n"

        suffix = f"\n\n{footer}" if (i == len(chunks) - 1 and footer) else ""
        if is_html:
            formatted = f"{prefix}{chunk}{suffix}"
        else:
            formatted = f"{prefix}<pre><code>{html.escape(chunk)}</code></pre>{suffix}"

        await context.bot.send_message(
            chat_id=chat_id,
            text=formatted,
            parse_mode=ParseMode.HTML,
        )


# ---------------------------------------------------------------------------
# Command Handlers
# ---------------------------------------------------------------------------
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /start command."""
    user = update.effective_user
    user_id = user.id if user else 0

    if not is_authorized(user_id):
        await reject_unauthorized(update)
        return

    welcome_text = (
        "🤖 <b>Remote Linux AI Agent Connected</b>\n\n"
        f"👤 <b>Authenticated User:</b> <code>{user_id}</code>\n"
        f"📂 <b>Current Working Directory:</b>\n<code>{html.escape(state.cwd)}</code>\n\n"
        "<b>Available Actions:</b>\n"
        "• <code>cd &lt;path&gt;</code> - Navigate directories persistently\n"
        "• <code>pwd</code> - Show current working directory\n"
        "• <code>agy &lt;command&gt;</code> - Execute Antigravity CLI\n"
        "• Any text message is executed as a Linux bash shell command!\n\n"
        "Type /help for system stats and syntax examples."
    )
    logo_file = Path(__file__).resolve().parent / "assets" / "logo_squircle.png"
    if logo_file.exists():
        try:
            with open(logo_file, "rb") as photo:
                await update.message.reply_photo(photo=photo, caption=welcome_text, parse_mode=ParseMode.HTML)
                return
        except Exception as e:
            logger.warning(f"Could not send start photo: {e}")
    await update.message.reply_text(welcome_text, parse_mode=ParseMode.HTML)


async def cmd_logo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /logo command to display the official software logo."""
    user = update.effective_user
    user_id = user.id if user else 0
    if not is_authorized(user_id):
        await reject_unauthorized(update)
        return

    logo_file = Path(__file__).resolve().parent / "assets" / "logo_squircle.png"
    caption = (
        "🛡️ <b>MadCoder Agent Official Logo</b>\n\n"
        "• <b>Mascot:</b> MadCoder Hooded Terminal Specialist\n"
        "• <b>Core:</b> Glowing Antigravity Holographic Cube\n"
        "• <b>Style:</b> GNOME Adwaita & Kora Compatible Squircle\n"
        "• <b>Resolutions:</b> 16px to 512px + SVG vector"
    )
    if logo_file.exists():
        try:
            with open(logo_file, "rb") as photo:
                await update.message.reply_photo(photo=photo, caption=caption, parse_mode=ParseMode.HTML)
                return
        except Exception as e:
            logger.warning(f"Could not send logo photo: {e}")
    await update.message.reply_text(caption, parse_mode=ParseMode.HTML)


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /help command."""
    if not is_authorized(update.effective_user.id if update.effective_user else 0):
        await reject_unauthorized(update)
        return

    help_text = (
        "📖 <b>Remote Linux Agent Reference</b>\n\n"
        "<b>Directory Navigation:</b>\n"
        "• <code>cd /var/log</code> - Absolute path\n"
        "• <code>cd projects</code> - Relative path\n"
        "• <code>cd ..</code> - Move up one level\n"
        "• <code>cd ~</code> or <code>cd</code> - Go to home directory\n"
        "• <code>cd -</code> - Return to previous directory\n"
        "• <code>pwd</code> - Print working directory\n\n"
        "<b>Shell & CLI Tools:</b>\n"
        "• <code>ls -la</code> - List detailed directory contents\n"
        "• <code>agy --help</code> - Antigravity CLI commands\n"
        "• <code>systemctl status ...</code> - Check service status\n"
        "• <code>git status</code> - Git workflow\n\n"
        "<b>Bot Commands:</b>\n"
        "• /call - Two-way live voice call with real-time narration & kill-switch\n"
        "• /voice - Alias for /call\n"
        "• /status - System resources, uptime, mode, and model\n"
        "• /model - View or switch active AI model\n"
        "• /limits (or /usage) - Fetch live model quotas & API rate limits\n"
        "• /login - Check or initiate Antigravity sign-in\n"
        "• /addapi - Connect any AI API key (OpenRouter, Groq, OpenAI, etc.)\n"
        "• /browser - Visual desktop browser automation\n"
        "• /update - Pull latest updates from GitHub & restart bot\n"
        "• /cwd - Current working directory path\n"
        "• /help - Display this manual"
    )
    await update.message.reply_text(help_text, parse_mode=ParseMode.HTML)


async def cmd_browser(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /browser command for Desktop Visual Playwright Automation."""
    user = update.effective_user
    user_id = user.id if user else 0
    if not is_authorized(user_id):
        await reject_unauthorized(update)
        return

    import browser_agent

    args = " ".join(context.args).strip() if context.args else ""
    if not args:
        summary = await browser_agent.browser_agent.get_page_summary()
        status_text = "🟢 Active (Open on Desktop)" if summary.get("open") else "⚪ Inactive (Window closed)"
        current_url = summary.get("url", "None")
        page_title = summary.get("title", "None")

        help_msg = (
            "🌐 <b>Antigravity Visual Browser Automation</b>\n\n"
            f"<b>Window Status:</b> {status_text}\n"
            f"<b>Current Page:</b> {html.escape(page_title)}\n"
            f"<b>URL:</b> <code>{html.escape(current_url)}</code>\n"
            f"<b>Pacing:</b> slowMo={browser_agent.browser_agent.slow_mo}ms\n\n"
            "<b>Controls (Visual & Persistent on screen):</b>\n"
            "• <code>/browser open &lt;url&gt;</code> - Navigate visible window\n"
            "• <code>/browser search &lt;query&gt;</code> - Google search with human pacing\n"
            "• <code>/browser click &lt;text or selector&gt;</code> - Highlight & click element\n"
            "• <code>/browser type &lt;selector&gt; &lt;text&gt;</code> - Highlight & type with delay\n"
            "• <code>/browser scroll [down|up]</code> - Smooth stepped scroll\n"
            "• <code>/browser screenshot</code> - Send visual screenshot\n"
            "• <code>/browser slowmo 500</code> - Set pacing delay (ms)\n"
            "• <code>/browser close</code> - Close desktop browser window\n\n"
            "<i>Window remains open on your desktop across commands.</i>"
        )
        await update.message.reply_text(help_msg, parse_mode=ParseMode.HTML)
        return

    sender_name = f"@{user.username}" if (user and user.username) else f"User {user_id}"
    task_id = record_task_for_desktop(f"/browser {args}", user_id, sender_name, cwd=state.cwd, status="running")

    try:
        res = await browser_agent.client_send_instruction(args)
        if args.lower().startswith("screenshot") and res.get("file"):
            with open(res["file"], "rb") as pf:
                await update.message.reply_photo(
                    photo=pf,
                    caption=f"📸 <b>Desktop Screenshot</b>\n<code>{html.escape(args)}</code>",
                    parse_mode=ParseMode.HTML,
                )
            mark_task_status(task_id, "completed", result=f"Screenshot saved to {res['file']}")
            return

        out_lines = [
            "🌐 <b>Browser Action Completed</b>\n",
            f"<b>Action:</b> <code>{html.escape(args)}</code>",
            f"<b>Status:</b> {html.escape(res.get('status', 'ok'))}",
        ]
        if res.get("title"):
            out_lines.append(f"<b>Page Title:</b> {html.escape(res['title'])}")
        if res.get("url"):
            out_lines.append(f"<b>URL:</b> <code>{html.escape(res['url'])}</code>")
        if res.get("message"):
            out_lines.append(f"<b>Detail:</b> {html.escape(res['message'])}")
        out_lines.append("\n<i>Window kept open on your desktop for next action or manual inspection.</i>")

        reply_str = "\n".join(out_lines)
        mark_task_status(task_id, "completed", result=reply_str)
        await update.message.reply_text(reply_str, parse_mode=ParseMode.HTML)
    except Exception as exc:
        err_msg = f"❌ Browser Error: {exc}"
        mark_task_status(task_id, "failed", result=err_msg)
        await update.message.reply_text(
            f"❌ <b>Browser Automation Error:</b>\n<pre><code>{html.escape(str(exc))}</code></pre>",
            parse_mode=ParseMode.HTML,
        )


async def cmd_model(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /model command: View or switch active AI model."""
    if not is_authorized(update.effective_user.id if update.effective_user else 0):
        await reject_unauthorized(update)
        return

    sync_available_models()
    await asyncio.to_thread(refresh_builtin_models_from_agy)
    all_models = get_available_models()
    models_map = {m_id: m_name for m_id, m_name, _ in all_models}

    if context.args:
        req_model = " ".join(context.args).strip()
        matched_id = None
        for m_id, m_name in models_map.items():
            if m_id.lower() == req_model.lower() or m_name.lower() == req_model.lower():
                matched_id = m_id
                break

        if matched_id:
            state.model = matched_id
            state.model_name = models_map[matched_id]
            state.save()
            await update.message.reply_text(
                f"✅ Switched active AI model to: <b>{html.escape(state.model_name)}</b> (<code>{matched_id}</code>)",
                parse_mode=ParseMode.HTML,
            )
            return
        else:
            options = "\n".join([f"• <code>{k}</code> — {html.escape(v)}" for k, v in models_map.items()])
            await update.message.reply_text(
                f"⚠️ Unknown model <code>{html.escape(req_model)}</code>.\n\n<b>Available Models:</b>\n{options}\n\n"
                "<i>To add a custom model, run:</i>\n"
                "<code>/addmodel &lt;provider&gt; &lt;model_name&gt; &lt;api_key&gt; [label]</code>",
                parse_mode=ParseMode.HTML,
            )
            return

    options = "\n".join([
        f"• <code>{k}</code> — {html.escape(v)}" + (" <b>[Active]</b>" if k == state.model else "")
        for k, v in models_map.items()
    ])
    msg = (
        f"🤖 <b>Active AI Model:</b> {html.escape(state.model_name)} (<code>{state.model}</code>)\n"
        f"⚡ <b>Mode:</b> {state.mode}\n\n"
        f"<b>To switch model, run:</b>\n"
        f"<code>/model &lt;model_id&gt;</code>\n\n"
        f"<b>Available Models:</b>\n{options}\n\n"
        f"💡 <i>Tip: Add any API provider (OpenCode, Groq, DeepSeek, OpenAI, etc.) via /addapi &lt;provider&gt; [api_key]</i>"
    )
    await update.message.reply_text(msg, parse_mode=ParseMode.HTML)


async def cmd_limits(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /limits or /usage command: Fetch live model quotas and API rate limits."""
    if not is_authorized(update.effective_user.id if update.effective_user else 0):
        await reject_unauthorized(update)
        return

    wait_msg = await update.message.reply_text("⏳ Fetching live model limits & quotas...")
    probe = bool(context.args and context.args[0].lower() in ("probe", "full", "all"))
    acc_mgr = AntigravityAccountManager()
    limits_data = await asyncio.to_thread(
        model_limit_fetcher.fetch_all_limits, True, probe, acc_mgr
    )
    rows = model_limit_fetcher.format_limits_report(limits_data, account_mgr=acc_mgr)
    active_info = model_limit_fetcher.get_model_limit_info(state.model, state.model_name)

    lines = [
        "📊 <b>Live Model Limit &amp; Quota Fetcher</b>",
        f"🤖 <b>Active Model:</b> {html.escape(state.model_name)} (<code>{html.escape(state.model)}</code>)",
    ]
    if active_info.get("badge"):
        lines.append(f"🎯 <b>Active Limit:</b> <code>{html.escape(active_info['badge'])}</code>")
    lines.append("")
    for k, v in rows:
        lines.append(f"• <b>{html.escape(k)}:</b> <code>{html.escape(v)}</code>")
    lines.append("\n<i>Tip: Run /limits probe to also ping configured APIs for live RPM/TPM headers.</i>")

    try:
        await wait_msg.edit_text("\n".join(lines), parse_mode=ParseMode.HTML)
    except Exception:
        await update.message.reply_text("\n".join(lines), parse_mode=ParseMode.HTML)


async def cmd_accounts(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /accounts command: Show each connected account and all its available models."""
    if not is_authorized(update.effective_user.id if update.effective_user else 0):
        await reject_unauthorized(update)
        return

    acc_mgr = AntigravityAccountManager()
    accounts = acc_mgr.get_accounts()
    if not accounts:
        await update.message.reply_text("ℹ️ No Google Antigravity accounts connected yet. Run /login.")
        return

    lines = ["👤 <b>Connected Accounts &amp; Available Models</b>\n"]
    for acc in accounts:
        em = acc.get("email", "")
        tag = "● Active" if acc.get("is_active") else "Standby"
        models = model_limit_fetcher.get_account_models(em)
        q_sum = model_limit_fetcher.summarize_agy_data(model_limit_fetcher.get_account_limits(em))
        lines.append(f"<b>{html.escape(em)}</b> (<i>{tag}</i>)")
        if q_sum:
            lines.append(f"  Quota: <code>{html.escape(q_sum)}</code>")
        if models:
            lines.append(f"  Available Models ({len(models)}):")
            for m in models:
                lines.append(f"   • {html.escape(m.get('name') or m.get('id', ''))} (<code>{html.escape(m.get('id', ''))}</code>)")
        else:
            lines.append("  <i>Models not fetched yet (run /limits after switching to this account)</i>")
        lines.append("")

    await update.message.reply_text("\n".join(lines), parse_mode=ParseMode.HTML)


async def cmd_login(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /login command: Check auth status or guide user to sign in / connect APIs."""
    if not is_authorized(update.effective_user.id if update.effective_user else 0):
        await reject_unauthorized(update)
        return

    installed, logged_in, email, msg = await asyncio.to_thread(
        AntigravityAccountManager.get_agy_auth_status
    )
    if installed and logged_in:
        await update.message.reply_text(
            f"✅ <b>Signed in to Antigravity</b>\n"
            f"👤 <b>Account:</b> <code>{html.escape(email or 'Active')}</code>\n\n"
            f"Run /limits to inspect remaining quota, or /addapi to connect additional AI APIs.",
            parse_mode=ParseMode.HTML,
        )
    elif installed:
        await update.message.reply_text(
            "⚠️ <b>Not signed in to Antigravity CLI</b>\n"
            f"<code>{html.escape(msg)}</code>\n\n"
            "• On your desktop app: click the top-right Account button or run <code>/login</code>.\n"
            "• Or use any external AI API key right away with:\n"
            "<code>/addapi &lt;provider&gt; [api_key]</code> (e.g. <code>/addapi pollinations</code>)",
            parse_mode=ParseMode.HTML,
        )
    else:
        await update.message.reply_text(
            "ℹ️ <b>Antigravity CLI is not installed</b>\n"
            "You can connect ANY AI provider API directly via:\n"
            "<code>/addapi &lt;provider&gt; [api_key]</code>\n"
            "Example (100% Free, no key): <code>/addapi pollinations</code>",
            parse_mode=ParseMode.HTML,
        )


async def cmd_addmodel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /addmodel <provider> <model_name> [api_key] [display_name]"""
    if not is_authorized(update.effective_user.id if update.effective_user else 0):
        await reject_unauthorized(update)
        return

    if not context.args or len(context.args) < 2:
        provs = ", ".join(SUPPORTED_PROVIDERS.keys())
        msg = (
            "<b>Usage:</b>\n"
            "<code>/addmodel &lt;provider&gt; &lt;model_name&gt; [api_key] [label]</code>\n\n"
            f"<b>Supported Providers:</b>\n<code>{provs}</code>\n\n"
            "<b>Examples:</b>\n"
            "<code>/addmodel opencode deepseek-v4-pro your-api-key \"OpenCode DeepSeek\"</code>\n"
            "<code>/addmodel opencode big-pickle (Free tier)</code>\n"
            "<code>/addmodel pollinations openai (100% Free / No Key)</code>\n"
            "<code>/addmodel deepseek deepseek-chat sk-1234567890 \"DeepSeek V3\"</code>\n"
            "<code>/addmodel openai gpt-4o sk-proj-1234567890 \"GPT-4o\"</code>\n"
            "<code>/addmodel ollama llama3.3 local \"Local Llama 3.3\"</code>"
        )
        await update.message.reply_text(msg, parse_mode=ParseMode.HTML)
        return

    provider = context.args[0].lower().strip()
    model_name = context.args[1].strip()

    if provider in ("pollinations", "ollama", "opencode") and len(context.args) == 2:
        api_key = ""
        label = f"{SUPPORTED_PROVIDERS.get(provider, {}).get('name', provider.upper())} {model_name}"
    elif len(context.args) >= 3:
        api_key = context.args[2].strip()
        label = " ".join(context.args[3:]).strip() if len(context.args) > 3 else f"{provider.upper()} {model_name}"
    else:
        api_key = ""
        label = f"{provider.upper()} {model_name}"

    ok, res_msg, entry = custom_models_manager.add_custom_model(
        name=label,
        model_name=model_name,
        provider=provider,
        api_key=api_key,
    )
    if ok:
        state.model = entry["id"]
        state.model_name = entry["name"]
        state.save()
        await update.message.reply_text(
            f"🎉 <b>Custom Model Connected &amp; Activated!</b>\n\n"
            f"• <b>Model:</b> {html.escape(entry['name'])}\n"
            f"• <b>Identifier:</b> <code>{entry['id']}</code>\n"
            f"• <b>Provider:</b> {entry['provider'].upper()}\n"
            f"• <b>Status:</b> Active for all future instructions",
            parse_mode=ParseMode.HTML,
        )
    else:
        await update.message.reply_text(f"❌ Failed to add model: {html.escape(res_msg)}", parse_mode=ParseMode.HTML)


async def cmd_addapi(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /addapi <provider> [api_key] to connect an API and auto-load all models."""
    if not is_authorized(update.effective_user.id if update.effective_user else 0):
        await reject_unauthorized(update)
        return

    if not context.args:
        provs = ", ".join(SUPPORTED_PROVIDERS.keys())
        msg = (
            "<b>Usage:</b>\n"
            "<code>/addapi &lt;provider&gt; [api_key]</code>\n\n"
            "Connect an API account and automatically register all free and standard models for that provider.\n\n"
            f"<b>Supported Providers:</b>\n<code>{provs}</code>\n\n"
            "<b>Examples:</b>\n"
            "<code>/addapi opencode your-api-key</code> (Loads all OpenCode models & free models)\n"
            "<code>/addapi groq your-groq-key</code> (Loads all Groq Free Tier models)\n"
            "<code>/addapi pollinations</code> (100% Free / No Key Required)\n"
            "<code>/addapi deepseek your-deepseek-key</code>"
        )
        await update.message.reply_text(msg, parse_mode=ParseMode.HTML)
        return

    provider = context.args[0].lower().strip()
    api_key = context.args[1].strip() if len(context.args) > 1 else ""

    ok, res_msg, entries = custom_models_manager.add_provider_models(
        provider=provider,
        api_key=api_key,
    )
    if ok and entries:
        chosen = next((m for m in entries if m.get("is_free")), entries[0])
        state.model = chosen["id"]
        state.model_name = chosen["name"]
        state.save()

        model_lines = "\n".join(
            f"• <code>{m['id']}</code> — {html.escape(m['name'])}" + (" <b>[FREE]</b>" if m.get("is_free") else "")
            for m in entries
        )
        await update.message.reply_text(
            f"🎉 <b>API Connected &amp; Models Loaded!</b>\n\n"
            f"<b>Provider:</b> {provider.upper()}\n"
            f"<b>Active Model:</b> {html.escape(chosen['name'])}\n\n"
            f"<b>Available Models from {provider.upper()}:</b>\n{model_lines}\n\n"
            f"<i>Switch anytime with:</i> <code>/model &lt;model_id&gt;</code>",
            parse_mode=ParseMode.HTML,
        )
    else:
        await update.message.reply_text(f"❌ Failed to connect API: {html.escape(res_msg)}", parse_mode=ParseMode.HTML)


async def cmd_delmodel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /delmodel <model_id>"""
    if not is_authorized(update.effective_user.id if update.effective_user else 0):
        await reject_unauthorized(update)
        return

    if not context.args:
        await update.message.reply_text("<b>Usage:</b> <code>/delmodel &lt;model_id&gt;</code>", parse_mode=ParseMode.HTML)
        return

    target_id = context.args[0].strip()
    if custom_models_manager.remove_custom_model(target_id):
        if state.model == target_id:
            state.model = DEFAULT_MODEL_ID
            state.model_name = DEFAULT_MODEL_NAME
            state.save()
        await update.message.reply_text(f"🗑️ Removed custom model <code>{html.escape(target_id)}</code>.", parse_mode=ParseMode.HTML)
    else:
        await update.message.reply_text(f"⚠️ Custom model <code>{html.escape(target_id)}</code> not found.", parse_mode=ParseMode.HTML)


async def cmd_pwd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /cwd or pwd command."""
    if not is_authorized(update.effective_user.id if update.effective_user else 0):
        await reject_unauthorized(update)
        return

    async with state.lock:
        state.load_state()

    await update.message.reply_text(
        f"📂 <b>Current Working Directory:</b>\n<code>{html.escape(state.cwd)}</code>",
        parse_mode=ParseMode.HTML,
    )


def build_voice_server_keyboard(is_running: bool, voice_url: str) -> InlineKeyboardMarkup:
    """Builds inline action buttons for starting/stopping server and opening call."""
    buttons = []
    if is_running:
        if voice_url.startswith("https://"):
            buttons.append([InlineKeyboardButton("📞 Open Live Call (Mini App)", web_app=WebAppInfo(url=voice_url))])
            buttons.append([InlineKeyboardButton("🌐 Open in Mobile Browser (HTTPS)", url=voice_url)])
        else:
            buttons.append([InlineKeyboardButton("📞 Open Live Call WebApp", url=voice_url)])
        buttons.append([InlineKeyboardButton("⏹️ Stop Voice Server", callback_data="voice_stop")])
    else:
        buttons.append([InlineKeyboardButton("▶️ Run Voice Server", callback_data="voice_start")])
    return InlineKeyboardMarkup(buttons)


async def cmd_call(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /call or /voice command: Initiate Two-Way Live Voice Call."""
    user = update.effective_user
    user_id = user.id if user else 0
    if not is_authorized(user_id):
        await reject_unauthorized(update)
        return

    is_running, pid = voice_manager.is_voice_server_running()
    voice_url = voice_manager.get_voice_server_url()
    reply_markup = build_voice_server_keyboard(is_running, voice_url)

    status_badge = f"🟢 <b>Status: ONLINE (PID: {pid})</b>" if is_running else "⚪ <b>Status: OFFLINE (Stopped)</b>"

    call_msg = (
        "🎙️ <b>Antigravity Two-Way Live Voice Call</b>\n\n"
        f"{status_badge}\n"
        f"🔗 <b>Call URL:</b> <code>{html.escape(voice_url)}</code>\n\n"
        "<b>Active Voice Features:</b>\n"
        "• <b>Bilingual Support:</b> Speak naturally in Bengali (বাংলা) or English\n"
        "• <b>Talk-While-Working:</b> Real-time audio narration during browser and desktop actions\n"
        "• <b>Sub-40ms Barge-In:</b> Say <i>'Stop'</i> or <i>'থামো'</i> anytime to immediately kill tasks and halt speech\n"
        "• <b>Directory Sandboxing:</b> Secure execution strictly inside <code>ALLOWED_DIRECTORIES</code>\n\n"
        "<i>Tap below to run the server or connect to the live call stream:</i>"
    )

    await update.message.reply_text(call_msg, parse_mode=ParseMode.HTML, reply_markup=reply_markup)


async def cmd_voiceserver(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /voiceserver command to start, stop, or check voice server."""
    user = update.effective_user
    user_id = user.id if user else 0
    if not is_authorized(user_id):
        await reject_unauthorized(update)
        return

    action = context.args[0].lower().strip() if context.args else "status"

    if action == "start":
        ok, msg = voice_manager.start_voice_server()
        badge = "✅" if ok else "❌"
        is_running, _ = voice_manager.is_voice_server_running()
        markup = build_voice_server_keyboard(is_running, voice_manager.get_voice_server_url())
        await update.message.reply_text(f"{badge} <b>{html.escape(msg)}</b>", parse_mode=ParseMode.HTML, reply_markup=markup)
        return
    elif action == "stop":
        ok, msg = voice_manager.stop_voice_server()
        badge = "🛑" if ok else "❌"
        is_running, _ = voice_manager.is_voice_server_running()
        markup = build_voice_server_keyboard(is_running, voice_manager.get_voice_server_url())
        await update.message.reply_text(f"{badge} <b>{html.escape(msg)}</b>", parse_mode=ParseMode.HTML, reply_markup=markup)
        return

    # Status / Default view
    is_running, pid = voice_manager.is_voice_server_running()
    url = voice_manager.get_voice_server_url()
    markup = build_voice_server_keyboard(is_running, url)
    status_str = f"🟢 <b>ONLINE</b> (PID: {pid})" if is_running else "⚪ <b>OFFLINE</b> (Stopped)"

    msg = (
        f"🎙️ <b>Voice Call Server Status:</b> {status_str}\n"
        f"🌐 <b>Endpoint:</b> <code>{html.escape(url)}</code>\n\n"
        "<b>Commands:</b>\n"
        "• <code>/voiceserver start</code> - Launch voice server daemon\n"
        "• <code>/voiceserver stop</code> - Halt voice server daemon\n"
        "• <code>/call</code> - Open two-way live voice call\n\n"
        "<i>Or use the interactive buttons below:</i>"
    )
    await update.message.reply_text(msg, parse_mode=ParseMode.HTML, reply_markup=markup)


async def callback_voiceserver(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle inline button clicks for running and stopping voice server."""
    query = update.callback_query
    if not query:
        return
    await query.answer()

    user_id = query.from_user.id if query.from_user else 0
    if not is_authorized(user_id):
        await query.edit_message_text("⛔ Unauthorized.")
        return

    data = query.data
    url = voice_manager.get_voice_server_url()

    if data == "voice_start":
        ok, msg = voice_manager.start_voice_server()
        is_running, pid = voice_manager.is_voice_server_running()
        markup = build_voice_server_keyboard(is_running, url)
        new_text = (
            f"✅ <b>Voice Server Started!</b>\n\n"
            f"🟢 <b>Status: ONLINE (PID: {pid})</b>\n"
            f"🔗 <b>Call URL:</b> <code>{html.escape(url)}</code>\n\n"
            "<i>Tap below to open the live voice call:</i>"
        )
        await query.edit_message_text(new_text, parse_mode=ParseMode.HTML, reply_markup=markup)

    elif data == "voice_stop":
        ok, msg = voice_manager.stop_voice_server()
        markup = build_voice_server_keyboard(False, url)
        new_text = (
            f"🛑 <b>Voice Server Stopped.</b>\n\n"
            f"⚪ <b>Status: OFFLINE</b>\n\n"
            "<i>Tap below to run the voice server again:</i>"
        )
        await query.edit_message_text(new_text, parse_mode=ParseMode.HTML, reply_markup=markup)


async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /status command: Report Fedora host details, load, memory, disk."""
    if not is_authorized(update.effective_user.id if update.effective_user else 0):
        await reject_unauthorized(update)
        return

    async with state.lock:
        state.load_state()

    cmd = (
        "echo '=== Host & Kernel ===' && uname -srmo && "
        "cat /etc/os-release | grep PRETTY_NAME | cut -d= -f2 | tr -d '\"' && "
        "echo -e '\n=== Uptime & Load ===' && uptime && "
        "echo -e '\n=== Memory Usage ===' && free -h && "
        "echo -e '\n=== Disk Usage (/) ===' && df -h /"
    )
    code, stdout, stderr, _ = await asyncio.to_thread(
        run_shell, cmd, state.cwd, 10
    )
    out = stdout if stdout else stderr
    header = (
        "📊 <b>System & AI Agent Status</b>\n"
        f"⚡ <b>Mode:</b> {state.mode}\n"
        f"🤖 <b>AI Model:</b> {state.model_name} (<code>{state.model}</code>)\n"
    )
    footer = f"📂 <b>Active CWD:</b> <code>{html.escape(state.cwd)}</code>"
    await send_formatted_output(update, context, header, out, footer)


def record_task_for_desktop(
    instruction: str,
    user_id: int,
    sender: str = "",
    cwd: str = "",
    status: str = "pending",
    result: Optional[str] = None,
) -> str:
    """Records incoming message into shared queue for the desktop UI along with working directory path."""
    return core_record_task_for_desktop(
        instruction=instruction,
        user_id=user_id,
        sender=sender,
        cwd=cwd or state.cwd,
        status=status,
        result=result,
    )


def mark_task_status(task_id: str, status: str, result: Optional[str] = None) -> None:
    """Updates task status in TASKS_FILE."""
    core_mark_task_status(task_id=task_id, status=status, result=result)


# ---------------------------------------------------------------------------
# Message Handler (Directory Navigation & Shell Execution)
# ---------------------------------------------------------------------------
async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Primary handler for incoming user messages."""
    user = update.effective_user
    user_id = user.id if user else 0

    # 1. Access Control
    if not is_authorized(user_id):
        await reject_unauthorized(update)
        return

    raw_text = update.message.text if update.message else ""
    if not raw_text:
        return

    clean_text = raw_text.strip()

    # Always reload state from disk so bot is 100% in sync with desktop UI
    async with state.lock:
        state.load_state()

    logger.info(f"Command from user {user_id} in {state.cwd}: {clean_text}")
    sender_name = f"@{user.username}" if (user and user.username) else f"User {user_id}"

    # 2. Check for standard 'pwd'
    if clean_text.lower() in ["pwd", "pwd/", "where am i", "current dir", "current directory"]:
        await update.message.reply_text(
            f"📂 <b>Current Working Directory:</b>\n<code>{html.escape(state.cwd)}</code>",
            parse_mode=ParseMode.HTML,
        )
        record_task_for_desktop(
            clean_text, user_id, sender_name, cwd=state.cwd, status="completed", result=state.cwd
        )
        return

    # 3. Check for 'cd' navigation commands & conversational path switching
    # Check embedded cd first
    target_path = None
    embedded_cd = re.search(r"\bcd\s+([~/\w.\-]+(?:/[~/\w.\-]+)*|\"[^\"]+\"|'[^']+')", clean_text, re.IGNORECASE)
    if embedded_cd:
        target_path = embedded_cd.group(1).strip("\"' \t")
    else:
        cd_match = re.match(
            r"^(?:cd|navigate to|go to|change dir to|switch to)(?:\s+(?:the\s+)?(?:file\s+)?(?:directory|folder|dir|path))?[:\s]*(.*)$",
            clean_text,
            re.IGNORECASE,
        )
        if cd_match:
            dest = cd_match.group(1).strip()
            if dest.lower().startswith("to "):
                dest = dest[3:].strip()
            sub_cd = re.search(r"\bcd\s+([~/\w.\-]+(?:/[~/\w.\-]+)*|\"[^\"]+\"|'[^']+')", dest, re.IGNORECASE)
            if sub_cd:
                dest = sub_cd.group(1).strip("\"' \t")
            target_path = dest.strip("\"' \t")

    if target_path is not None:
        async with state.lock:
            success, message = handle_cd(target_path, state)
        # Record completed task for desktop UI with latest cwd
        record_task_for_desktop(
            clean_text,
            user_id,
            sender_name,
            cwd=state.cwd,
            status="completed" if success else "failed",
            result=message,
        )
        if success:
            await update.message.reply_text(message, parse_mode=ParseMode.HTML)
        else:
            await update.message.reply_text(
                f"❌ <pre><code>{html.escape(message)}</code></pre>",
                parse_mode=ParseMode.HTML,
            )
        return

    # Record active running task for desktop UI
    task_id = record_task_for_desktop(
        clean_text, user_id, sender_name, cwd=state.cwd, status="running"
    )

    # Immediate status feedback
    home = os.path.expanduser("~")
    short_cwd = "~" + state.cwd[len(home):] if state.cwd.startswith(home) else state.cwd
    await update.message.reply_text(
        f"⚡ <b>Status:</b> Executing now\n"
        f"📁 <b>Directory:</b> <code>{html.escape(short_cwd)}</code>\n"
        f"📝 <b>Instruction:</b> <code>{html.escape(clean_text[:300])}</code>",
        parse_mode=ParseMode.HTML,
    )

    # 3.5. Direct Desktop Application & Visual Browser Intent Routing
    lower_text = clean_text.lower()

    # GNOME System Settings
    if re.match(r"^(?:open|launch|show)\s+(?:the\s+)?(?:system\s+)?(?:settings?|control\s+center)$", lower_text):
        env = get_extended_env()
        env["DISPLAY"] = env.get("DISPLAY", ":0")
        env["WAYLAND_DISPLAY"] = env.get("WAYLAND_DISPLAY", "wayland-0")
        subprocess.Popen(["gnome-control-center"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        reply = "⚙️ <b>Opened GNOME System Settings on your desktop</b>"
        mark_task_status(task_id, "completed", result=reply)
        await update.message.reply_text(reply, parse_mode=ParseMode.HTML)
        return

    # GNOME File Manager
    if re.match(r"^(?:open|launch|show)\s+(?:the\s+)?(?:file\s+manager|files|nautilus)$", lower_text):
        env = get_extended_env()
        env["DISPLAY"] = env.get("DISPLAY", ":0")
        env["WAYLAND_DISPLAY"] = env.get("WAYLAND_DISPLAY", "wayland-0")
        subprocess.Popen(["nautilus", os.path.expanduser("~")], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        reply = "📁 <b>Opened File Manager (Nautilus) on your desktop</b>"
        mark_task_status(task_id, "completed", result=reply)
        await update.message.reply_text(reply, parse_mode=ParseMode.HTML)
        return

    # GNOME Terminal
    if re.match(r"^(?:open|launch|show)\s+(?:the\s+)?(?:terminal|console)$", lower_text):
        env = get_extended_env()
        env["DISPLAY"] = env.get("DISPLAY", ":0")
        env["WAYLAND_DISPLAY"] = env.get("WAYLAND_DISPLAY", "wayland-0")
        subprocess.Popen(["gnome-terminal"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        reply = "💻 <b>Opened GNOME Terminal on your desktop</b>"
        mark_task_status(task_id, "completed", result=reply)
        await update.message.reply_text(reply, parse_mode=ParseMode.HTML)
        return

    # Visual Browser Commands (only simple browser-only commands; test/fix/create tasks route to agy)
    is_browser_cmd = False
    browser_instruction = ""
    browser_search = re.match(r"^(?:open\s+(?:the\s+)?browser(?:\s+(?:and|,)?\s*)?)?(?:search|google|find)\s+(.+)$", clean_text, re.IGNORECASE)
    browser_open = re.match(r"^(?:open\s+(?:the\s+)?browser(?:\s+(?:and|,)?\s*)?)?(?:go\s+to|visit|open|navigate\s+to)\s+(https?://\S+|www\.\S+|localhost:\d+\S*|\S+\.\S+)$", clean_text, re.IGNORECASE)
    browser_direct = re.match(r"^/browser\s+(.+)$", clean_text, re.IGNORECASE)

    if browser_direct:
        if not should_route_to_agent_over_browser(clean_text):
            is_browser_cmd = True
            browser_instruction = browser_direct.group(1).strip()
    elif browser_search:
        if not re.search(r"\b(?:problem|problems|bug|bugs|error|errors|issue|issues|fix|debug|test|code|localhost)\b", clean_text, re.IGNORECASE):
            is_browser_cmd = True
            browser_instruction = f"search {browser_search.group(1).strip()}"
    elif browser_open:
        if not should_route_to_agent_over_browser(clean_text):
            is_browser_cmd = True
            browser_instruction = f"open {browser_open.group(1).strip()}"

    if is_browser_cmd:
        import browser_agent
        try:
            res = await browser_agent.client_send_instruction(browser_instruction)
            out_lines = [
                "🌐 <b>Browser Action Completed</b>\n",
                f"<b>Action:</b> <code>{html.escape(browser_instruction)}</code>",
                f"<b>Status:</b> {html.escape(res.get('status', 'ok'))}",
            ]
            if res.get("title"):
                out_lines.append(f"<b>Page:</b> {html.escape(res['title'])}")
            if res.get("url"):
                out_lines.append(f"<b>URL:</b> <code>{html.escape(res['url'])}</code>")
            out_lines.append("\n<i>Window kept open on your desktop for next action.</i>")
            reply_str = "\n".join(out_lines)
            mark_task_status(task_id, "completed", result=reply_str)
            await update.message.reply_text(reply_str, parse_mode=ParseMode.HTML)
            return
        except Exception as exc:
            err_msg = f"❌ Browser Error: {exc}"
            mark_task_status(task_id, "failed", result=err_msg)
            await update.message.reply_text(f"❌ <b>Browser Error:</b>\n<code>{html.escape(str(exc))}</code>", parse_mode=ParseMode.HTML)
            return

    # 4. Antigravity CLI & Generic Shell Execution
    is_agent_prompt = False
    agent_prompt_text = ""
    command_to_run = clean_text

    if clean_text.lower() in ["agy", "antigravity"]:
        reply = (
            "⚡ <b>Antigravity CLI (agy) Remote Agent Active</b>\n\n"
            f"📂 <b>Workspace:</b> <code>{html.escape(state.cwd)}</code>\n\n"
            "Send any prompt or instruction:\n"
            "<code>agy &lt;your instruction&gt;</code>\n\n"
            "<b>Examples:</b>\n"
            "• <code>agy list recent git commits and explain them</code>\n"
            "• <code>agy check system logs for errors</code>\n"
            "• <code>agy create a backup script in ~/bin</code>"
        )
        mark_task_status(task_id, "completed", result=reply)
        await update.message.reply_text(reply, parse_mode=ParseMode.HTML)
        return

    if clean_text.lower().startswith("agy ") or clean_text.lower().startswith("antigravity ") or clean_text.lower().startswith("ai "):
        prefix_len = 4 if (clean_text.lower().startswith("agy ") or clean_text.lower().startswith("ai ")) else 12
        agy_prompt = clean_text[prefix_len:].strip()
        first_tok = agy_prompt.split()[0] if agy_prompt else ""
        if not agy_prompt.startswith("-") and first_tok not in [
            "acp", "agent", "agents", "changelog", "help", "install", "mcp",
            "mic-serve", "models", "plugin", "plugins", "remote-control", "update"
        ]:
            is_agent_prompt = True
            agent_prompt_text = agy_prompt
        else:
            command_to_run = clean_text
    else:
        # Check if user typed a natural language prompt instead of shell command
        first_tok = clean_text.split()[0] if clean_text.split() else ""
        is_known_cmd = bool(shutil.which(first_tok)) or first_tok in [
            "ls", "cat", "echo", "pwd", "grep", "find", "mkdir", "rm", "cp", "mv",
            "chmod", "chown", "touch", "df", "free", "ps", "top", "kill", "git",
            "python3", "python", "pip", "dnf", "systemctl", "journalctl", "ip", "curl", "clear"
        ]
        if not is_known_cmd and len(clean_text.split()) >= 2:
            is_agent_prompt = True
            agent_prompt_text = clean_text
        else:
            command_to_run = clean_text

    async with state.lock:
        active_cwd = state.cwd
        if is_agent_prompt:
            agent_timeout = max(COMMAND_TIMEOUT * 3, 240) if needs_autonomous_browser_workflow(agent_prompt_text) else COMMAND_TIMEOUT * 2
            returncode, output_str, stderr, timed_out = await asyncio.to_thread(
                run_agy_agent, agent_prompt_text, active_cwd, agent_timeout
            )
            is_html_mode = True
        else:
            returncode, stdout, stderr, timed_out = await asyncio.to_thread(
                run_shell, command_to_run, active_cwd, COMMAND_TIMEOUT
            )
            is_html_mode = False
            combined_output = []
            if stdout:
                combined_output.append(stdout)
            if stderr:
                if stdout:
                    combined_output.append("\n[stderr]\n")
                combined_output.append(stderr)
            output_str = "".join(combined_output)

    # Update task queue status on desktop
    mark_task_status(
        task_id, "completed" if returncode == 0 else "failed", result=output_str
    )

    # Status badge
    if timed_out:
        status_icon = "⏱️"
        status_text = f"Timed Out after {COMMAND_TIMEOUT}s"
    elif returncode == 0:
        status_icon = "✅"
        status_text = "Success (exit code 0)"
    else:
        status_icon = "❌"
        status_text = f"Exit code {returncode}"

    escaped_cmd = html.escape(clean_text)
    header = (
        f"{status_icon} <b>Command:</b> <code>{escaped_cmd}</code>\n"
        f"<b>Status:</b> {status_text}\n"
        f"📂 <b>CWD:</b> <code>{html.escape(active_cwd)}</code>"
    )

    await send_formatted_output(update, context, header, output_str, is_html=is_html_mode)


# ---------------------------------------------------------------------------
# Application Startup & Entrypoint
# ---------------------------------------------------------------------------
async def cmd_update(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /update command: Pull latest updates from GitHub and restart bot."""
    if not is_authorized(update.effective_user.id if update.effective_user else 0):
        await reject_unauthorized(update)
        return

    wait_msg = await update.message.reply_text("🔄 Checking GitHub for latest updates...")
    res = await asyncio.to_thread(updater.check_and_apply_update, False, True, True)
    msg = html.escape(res.get("message", "Update check completed."))

    if res.get("updated"):
        text = f"✅ <b>Updated from GitHub!</b>\n<code>{msg}</code>\n\n♻️ Restarting bot to load new changes..."
        try:
            await wait_msg.edit_text(text, parse_mode=ParseMode.HTML)
        except Exception:
            await update.message.reply_text(text, parse_mode=ParseMode.HTML)
        state._restart_after_stop = True
        try:
            context.application.stop_running()
        except Exception:
            pass
    elif res.get("ok"):
        text = f"✓ <b>Already up to date</b>\n<code>{msg}</code>"
        try:
            await wait_msg.edit_text(text, parse_mode=ParseMode.HTML)
        except Exception:
            await update.message.reply_text(text, parse_mode=ParseMode.HTML)
    else:
        text = f"⚠️ <b>Update check issue</b>\n<code>{msg}</code>"
        try:
            await wait_msg.edit_text(text, parse_mode=ParseMode.HTML)
        except Exception:
            await update.message.reply_text(text, parse_mode=ParseMode.HTML)


def main() -> None:
    """Validate environment and start the Telegram bot polling loop."""
    if "unittest" not in sys.modules and os.getenv("MADCODER_UPDATED_REEXEC") != "1":
        try:
            upd_res = updater.check_and_apply_update(quick=True, sync_deps=True, force=False)
            if upd_res.get("updated"):
                print(f"🔄 [UPDATER] {upd_res.get('message', 'Updated from GitHub.')} Restarting bot...")
                reexec_current_process("--bot")
        except Exception:
            pass

    try:
        from banner import main as print_banner
        print_banner()
    except Exception:
        print("=" * 60)
        print("Remote Linux AI Agent (remote-linux-agent)")
        print("=" * 60)

    if not TELEGRAM_BOT_TOKEN or TELEGRAM_BOT_TOKEN == "YOUR_TELEGRAM_BOT_TOKEN_HERE":
        print("\n❌ ERROR: TELEGRAM_BOT_TOKEN is missing or not set!")
        print(f"Please configure your token in: {ENV_PATH}")
        print("Example:")
        print("  TELEGRAM_BOT_TOKEN=123456789:ABCdefGhIJKlmNoPQRstuVWXyz")
        print("  ALLOWED_USER_ID=987654321\n")
        sys.exit(1)

    if not ALLOWED_USER_IDS:
        print("\n⚠️ WARNING: ALLOWED_USER_ID is not configured!")
        print("The bot will reject all incoming commands until an ID is specified.")
        print(f"Update ALLOWED_USER_ID in {ENV_PATH} with your Telegram User ID.")
    else:
        print(f"🔒 Allowed User IDs: {sorted(list(ALLOWED_USER_IDS))}")

    print(f"📂 Initial Working Directory: {state.cwd}")
    print(f"⏱️ Command Timeout: {COMMAND_TIMEOUT} seconds")

    state._restart_after_stop = False
    application = ApplicationBuilder().token(TELEGRAM_BOT_TOKEN).build()

    # Register command handlers
    application.add_handler(CommandHandler("start", cmd_start))
    application.add_handler(CommandHandler("logo", cmd_logo))
    application.add_handler(CommandHandler("about", cmd_logo))
    application.add_handler(CommandHandler("help", cmd_help))
    application.add_handler(CommandHandler("status", cmd_status))
    application.add_handler(CommandHandler("model", cmd_model))
    application.add_handler(CommandHandler("models", cmd_model))
    application.add_handler(CommandHandler("limits", cmd_limits))
    application.add_handler(CommandHandler("usage", cmd_limits))
    application.add_handler(CommandHandler("quota", cmd_limits))
    application.add_handler(CommandHandler("accounts", cmd_accounts))
    application.add_handler(CommandHandler("login", cmd_login))
    application.add_handler(CommandHandler("addapi", cmd_addapi))
    application.add_handler(CommandHandler("addmodel", cmd_addmodel))
    application.add_handler(CommandHandler("delmodel", cmd_delmodel))
    application.add_handler(CommandHandler("browser", cmd_browser))
    application.add_handler(CommandHandler("update", cmd_update))
    application.add_handler(CommandHandler("cwd", cmd_pwd))
    application.add_handler(CommandHandler("call", cmd_call))
    application.add_handler(CommandHandler("voice", cmd_call))
    application.add_handler(CommandHandler("voiceserver", cmd_voiceserver))

    # Register callback query handler for inline button clicks
    application.add_handler(CallbackQueryHandler(callback_voiceserver, pattern=r"^voice_"))

    # Register message handler for bash commands and directory navigation
    application.add_handler(
        MessageHandler(filters.TEXT & (~filters.COMMAND), handle_message)
    )

    # Background auto-update watcher: applies upstream pushes cleanly while idle
    import threading
    stop_watcher = threading.Event()

    def _auto_update_watcher() -> None:
        while not stop_watcher.wait(timeout=1200):
            if not auto_update_enabled(ENV_PATH):
                continue
            try:
                if state.lock.locked():
                    continue
                res = updater.check_and_apply_update(quick=True, sync_deps=True, force=False)
                if res.get("updated"):
                    logger.info(f"[UPDATER] {res.get('message', 'Updated from GitHub.')} Restarting bot...")
                    state._restart_after_stop = True
                    application.stop_running()
                    break
            except Exception:
                pass

    if "unittest" not in sys.modules:
        threading.Thread(target=_auto_update_watcher, daemon=True, name="BotAutoUpdater").start()

    print("🚀 Bot is polling for Telegram updates...")
    try:
        application.run_polling(drop_pending_updates=True)
    finally:
        stop_watcher.set()

    if getattr(state, "_restart_after_stop", False):
        reexec_current_process("--bot")


if __name__ == "__main__":
    main()
