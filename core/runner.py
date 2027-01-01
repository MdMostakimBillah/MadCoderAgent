#!/usr/bin/env python3
"""
core.runner - Execution Runner & Transcript Stream Processor
============================================================
Provides unified, decoupled process execution for both the GTK4 Desktop UI
and Telegram Bot service:
- Antigravity CLI invocation builder
- Live stream-json event and transcript.jsonl step parser
- Process group isolation and graceful signal termination
- Shell execution with configurable timeouts
"""

import html
import json
import os
import shlex
import shutil
import signal
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from core.config import get_extended_env
from core.decorators import safe_call, measure_time


@dataclass
class ToolAction:
    """Represents a discrete tool invocation by the agent."""
    name: str
    args: Dict[str, Any]
    summary_text: str = ""
    file_path: str = ""
    is_file_op: bool = False
    op_type: str = ""  # "writing", "editing", "checking", "command", "other"


@dataclass
class ParsedTranscriptStep:
    """Parsed and normalized step from transcript.jsonl."""
    step_index: int
    step_type: str
    key: str
    thinking: str = ""
    tool_actions: List[ToolAction] = field(default_factory=list)
    generic_output: str = ""
    final_response: str = ""
    is_new: bool = True


def clean_val(val: Any) -> Any:
    """Unquotes, deserializes, and unescapes stringified JSON or string values."""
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


def extract_edit_pairs(t_args: Dict[str, Any]) -> List[Tuple[str, str]]:
    """
    Extracts normalized (target, replacement) pairs from an edit_file args dict.
    Supports both single-edit (Target/Replacement) and multi-edit (Edits list) payloads.
    """
    if not isinstance(t_args, dict):
        return []

    pairs: List[Tuple[str, str]] = []
    edits_raw = t_args.get("Edits", t_args.get("edits"))
    if isinstance(edits_raw, str):
        try:
            edits_raw = json.loads(edits_raw)
        except Exception:
            edits_raw = None

    if isinstance(edits_raw, list):
        for item in edits_raw:
            if not isinstance(item, dict):
                continue
            tgt = clean_val(item.get("Target", item.get("target", item.get("old_string", ""))))
            rpl = clean_val(item.get("Replacement", item.get("replacement", item.get("new_string", ""))))
            if tgt or rpl:
                pairs.append((tgt, rpl))

    if not pairs:
        tgt = clean_val(t_args.get("Target", t_args.get("target", t_args.get("old_string", ""))))
        rpl = clean_val(t_args.get("Replacement", t_args.get("replacement", t_args.get("new_string", ""))))
        if tgt or rpl:
            pairs.append((tgt, rpl))

    return pairs


def find_edit_position(
    file_path: str,
    target: str = "",
    replacement: str = "",
    content: Optional[str] = None,
) -> int:
    """
    Finds the 1-based start line number of an edit in a file.
    Works whether target is multi-line, single-line, has whitespace variations,
    or whether the edit was already applied to the file on disk.
    """
    if content is None:
        if file_path and os.path.exists(file_path) and os.path.isfile(file_path):
            try:
                with open(file_path, "r", encoding="utf-8", errors="replace") as f:
                    content = f.read(500000)
            except Exception:
                content = ""
        else:
            content = ""

    if not content:
        return 1

    clean_target = clean_val(target) if target else ""
    clean_replacement = clean_val(replacement) if replacement else ""

    # 1. Exact match of target
    if clean_target and clean_target in content:
        pos = content.find(clean_target)
        return content[:pos].count("\n") + 1

    # 2. Stripped match of target
    tgt_s = clean_target.strip()
    if tgt_s and tgt_s in content:
        pos = content.find(tgt_s)
        return content[:pos].count("\n") + 1

    # 3. First significant line of target in content
    for line in clean_target.splitlines():
        line_s = line.strip()
        if len(line_s) >= 3 and line_s in content:
            pos = content.find(line_s)
            return content[:pos].count("\n") + 1

    # 4. If target was already replaced on disk by edit_file tool, check replacement
    if clean_replacement and clean_replacement in content:
        pos = content.find(clean_replacement)
        return content[:pos].count("\n") + 1

    rpl_s = clean_replacement.strip()
    if rpl_s and rpl_s in content:
        pos = content.find(rpl_s)
        return content[:pos].count("\n") + 1

    for line in clean_replacement.splitlines():
        line_s = line.strip()
        if len(line_s) >= 3 and line_s in content:
            pos = content.find(line_s)
            return content[:pos].count("\n") + 1

    # 5. Line-by-line fuzzy/trimmed search
    content_lines = content.splitlines()
    tgt_lines = [l.strip() for l in clean_target.splitlines() if l.strip()]
    if tgt_lines:
        first_t = tgt_lines[0]
        for idx, cl in enumerate(content_lines, start=1):
            if first_t in cl:
                return idx

    rpl_lines = [l.strip() for l in clean_replacement.splitlines() if l.strip()]
    if rpl_lines:
        first_r = rpl_lines[0]
        for idx, cl in enumerate(content_lines, start=1):
            if first_r in cl:
                return idx

    return 1


def build_agy_args(
    prompt: str,
    model_id: str,
    flags: Optional[List[str]] = None,
    conv_id: Optional[str] = None,
    output_format: str = "stream-json",
) -> List[str]:
    """Constructs CLI arguments for launching Antigravity CLI."""
    agy_bin = shutil.which("agy") or os.path.expanduser("~/.local/bin/agy")
    mode_flags = flags or ["--mode", "auto", "--dangerously-skip-permissions"]

    args = [agy_bin, *mode_flags]
    if conv_id:
        args.extend(["--conversation", conv_id])
    if model_id:
        args.extend(["--model", model_id])
    if output_format:
        args.extend(["--output-format", output_format])
    args.extend(["-p", prompt])
    return args


def parse_step(step_dict: Dict[str, Any], processed_steps: Optional[Set[str]] = None) -> Optional[ParsedTranscriptStep]:
    """
    Parses a single transcript JSONL dictionary into a structured ParsedTranscriptStep.
    Deduplicates against processed_steps if provided.
    """
    step_idx = step_dict.get("step_index", 0)
    step_type = step_dict.get("type", "")
    step_key = f"{step_idx}_{step_type}"

    if processed_steps is not None and step_key in processed_steps:
        return None

    if processed_steps is not None:
        processed_steps.add(step_key)

    result = ParsedTranscriptStep(
        step_index=step_idx,
        step_type=step_type,
        key=step_key,
    )

    # 1. Internal Thinking
    thinking = step_dict.get("thinking", "").strip()
    if thinking:
        result.thinking = thinking

    # 2. Tool Calls
    tool_calls = step_dict.get("tool_calls", [])
    for tc in tool_calls:
        t_name = tc.get("name", "tool")
        t_args = tc.get("args", {})
        action = ToolAction(name=t_name, args=t_args)

        if t_name == "write_file":
            action.file_path = clean_val(t_args.get("Path", t_args.get("path", t_args.get("file_path", t_args.get("TargetFile", "file")))))
            c = clean_val(t_args.get("Content", ""))
            action.is_file_op = True
            action.op_type = "writing"
            is_append = bool(t_args.get("Append", False))
            action.args["_is_append"] = is_append
            code_preview = c if len(c) <= 200 else c[:190] + "..."
            op_label = "Appended to File" if is_append else "Wrote File"
            action.summary_text = f"<b>{op_label}:</b> <code>{html.escape(action.file_path)}</code>\n<pre><code>{html.escape(code_preview)}</code></pre>"

        elif t_name == "edit_file":
            action.file_path = clean_val(t_args.get("Path", t_args.get("path", t_args.get("file_path", t_args.get("TargetFile", "file")))))
            action.is_file_op = True
            action.op_type = "editing"
            edit_pairs = extract_edit_pairs(t_args)
            tgt, rpl = edit_pairs[0] if edit_pairs else ("", "")
            start_ln = find_edit_position(action.file_path, tgt, rpl)
            action.args["_start_line"] = start_ln
            action.args["_edit_pairs"] = edit_pairs
            if not t_args.get("Target") and tgt:
                action.args["Target"] = tgt
            if not t_args.get("Replacement") and rpl:
                action.args["Replacement"] = rpl
            action.summary_text = f"<b>Edited File:</b> <code>{html.escape(action.file_path)}</code> (Ln {start_ln})"

        elif t_name == "read_file":
            action.file_path = clean_val(t_args.get("Path", t_args.get("path", t_args.get("file_path", t_args.get("AbsolutePath", "file")))))
            action.is_file_op = True
            action.op_type = "checking"
            start_ln = clean_val(t_args.get("StartLine", 1))
            action.summary_text = f"<b>Checked File:</b> <code>{html.escape(action.file_path)}</code> (Ln {start_ln})"

        elif t_name == "apply_patch":
            action.file_path = clean_val(t_args.get("Path", t_args.get("file_path", "file")))
            action.is_file_op = True
            action.op_type = "updating"
            action.summary_text = f"<b>Patched File:</b> <code>{html.escape(action.file_path)}</code>"

        elif t_name == "run_command":
            c_line = clean_val(t_args.get("CommandLine", ""))
            action.op_type = "command"
            action.summary_text = f"<b>Command:</b> <code>{html.escape(c_line)}</code>"

        elif t_name == "invoke_subagent":
            sub_role = clean_val(t_args.get("Role", "Subagent"))
            sub_prompt = clean_val(t_args.get("Prompt", ""))[:60]
            action.op_type = "subagent"
            action.summary_text = f"<b>Subagent ({html.escape(sub_role)}):</b> <i>{html.escape(sub_prompt)}...</i>"

        else:
            action.op_type = "other"
            action.summary_text = f"<b>Tool:</b> <code>{html.escape(t_name)}</code>"

        result.tool_actions.append(action)

    # 3. Generic Command Output
    if step_type == "GENERIC":
        result.generic_output = step_dict.get("content", "").strip()

    # 4. Planner Response
    if step_type == "PLANNER_RESPONSE" and step_dict.get("content"):
        result.final_response = clean_val(step_dict["content"]).strip()

    return result


@safe_call(default=(-1, "", "Process execution error", False))
def run_shell_command(
    command: str,
    cwd: str,
    timeout: int = 60,
    env: Optional[Dict[str, str]] = None,
) -> Tuple[int, str, str, bool]:
    """
    Executes a shell command inside a new process group with strict timeout.
    Returns (returncode, stdout, stderr, timed_out).
    """
    active_env = env or get_extended_env()

    try:
        proc = subprocess.Popen(
            ["/bin/bash", "-c", command],
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
            env=active_env,
            start_new_session=True,
        )
    except Exception as exc:
        return -1, "", f"Execution failure: {exc}", False

    try:
        stdout, stderr = proc.communicate(timeout=timeout)
        return proc.returncode, stdout or "", stderr or "", False
    except subprocess.TimeoutExpired:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        proc.communicate()
        return -1, "", f"Command timed out after {timeout} seconds.", True


def kill_process_safely(proc: Optional[subprocess.Popen]) -> None:
    """Terminates a process and its process group safely."""
    if proc is None:
        return
    try:
        if proc.poll() is None:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            except Exception:
                try:
                    proc.terminate()
                except Exception:
                    pass
            # Give short grace period before SIGKILL
            time.sleep(0.05)
            if proc.poll() is None:
                try:
                    os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
    except Exception:
        pass
