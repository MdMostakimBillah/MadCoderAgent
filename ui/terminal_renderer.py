#!/usr/bin/env python3
"""
ui.terminal_renderer - Terminal TextBuffer Formatting & Rendering Engine
========================================================================
Provides rich styling, syntax-colored code diffs, agent thinking blocks,
ASCII welcome banners, command cheat-sheets, and safe line-capped text buffer
operations to prevent memory leaks during long-running tasks.
"""

import difflib
import getpass
import html
import json
import os
import re
import socket
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Pango", "1.0")
from gi.repository import GLib, Gtk, Pango

from core.config import AVAILABLE_MODES, DEFAULT_MODEL_NAME, SLASH_COMMANDS
from core.decorators import safe_call


@dataclass
class ActivitySection:
    """Collapsible line-by-line agent activity & execution history block in a TextBuffer."""
    section_id: int
    buffer: Gtk.TextBuffer
    title: str
    header_tag: Gtk.TextTag
    details_tag: Gtk.TextTag
    header_start_mark: Gtk.TextMark
    header_end_mark: Gtk.TextMark
    details_start_mark: Gtk.TextMark
    details_end_mark: Gtk.TextMark
    footer_start_mark: Gtk.TextMark
    footer_end_mark: Gtk.TextMark
    category: str = "activity"
    entries: List[str] = field(default_factory=list)
    collapsed: bool = False
    is_running: bool = True
    step_count: int = 0
    elapsed: Optional[float] = None
    view: Optional[Gtk.TextView] = None


@dataclass
class ActivityTracker:
    """Groups consecutive agent actions into separate per-action collapsible terminal items."""
    buffer: Gtk.TextBuffer
    view: Optional[Gtk.TextView]
    insert_mark: Gtk.TextMark
    model_name: str = ""
    collapsed_default: bool = True
    store_details: bool = True
    placeholder_start: Optional[Gtk.TextMark] = None
    placeholder_end: Optional[Gtk.TextMark] = None
    current_item: Optional[ActivitySection] = None
    items: List[ActivitySection] = field(default_factory=list)
    finished: bool = False


class TerminalRenderer:
    """Manages text tags, formatting, and rendering for Adwaita terminal views."""

    # ==========================================================================
    # "Trusted Agent" palette
    # --------------------------------------------------------------------------
    # Deep slate-navy canvas, steel-blue structure, verified-green status and a
    # single restrained amber for operator actions. Low saturation + high
    # contrast reads as dependable infrastructure tooling rather than a neon
    # playground theme.
    # ==========================================================================
    NAME_COLORS = [(128, 128, 128), (255, 255, 255)]   # Mad (#808080) -> Coder (#ffffff)
    TAGLINE = "Build. Break. Fix. Repeat."

    # OpenCode-style 6-row block pixel grid for "MadCoder"
    # G / g = first word ("Mad") foreground & inner shadow
    # W / w = second word ("Coder") foreground & inner shadow
    LOGO_GRID = [
        ".".join(g[row] for g in (
            ["G...G", "GG.GG", "G.G.G", "GgGgG", "GgggG", "GgggG"],  # M
            ["....",  "GGGG",  "...G",  "GGGG",  "G..G",  "GGGG"],   # a
            ["...G",  "GGGG",  "G..G",  "GggG",  "GggG",  "GGGG"],   # d (Mad)
            ["WWWW",  "W...",  "Wwww",  "Wwww",  "Wwww",  "WWWW"],   # C
            ["....",  "WWWW",  "W..W",  "WwwW",  "WwwW",  "WWWW"],   # o
            ["...W",  "WWWW",  "W..W",  "WwwW",  "WwwW",  "WWWW"],   # d (Coder)
            ["....",  "WWWW",  "W..W",  "WWWW",  "Wwww",  "WWWW"],   # e
            ["....",  "WWW.",  "W..W",  "Www.",  "W...",  "W..."],   # r
        ))
        for row in range(6)
    ]
    LOGO_COLORS = {
        "G": "#808080",
        "g": "#2c2c2c",
        "W": "#ffffff",
        "w": "#4a4a4a",
    }

    @classmethod
    def _build_halfblock_rows(cls) -> List[List[Tuple[str, Optional[str], Optional[str]]]]:
        """Encodes LOGO_GRID into 3 terminal character rows of (char, fg_hex, bg_hex)."""
        rows: List[List[Tuple[str, Optional[str], Optional[str]]]] = []
        width = len(cls.LOGO_GRID[0])
        for pair_idx in range(0, len(cls.LOGO_GRID), 2):
            top_row = cls.LOGO_GRID[pair_idx]
            bot_row = cls.LOGO_GRID[pair_idx + 1] if pair_idx + 1 < len(cls.LOGO_GRID) else "." * width
            cells: List[Tuple[str, Optional[str], Optional[str]]] = []
            for top_code, bot_code in zip(top_row, bot_row):
                fg_top = cls.LOGO_COLORS.get(top_code)
                fg_bot = cls.LOGO_COLORS.get(bot_code)
                if fg_top is None and fg_bot is None:
                    cells.append((" ", None, None))
                elif fg_top == fg_bot:
                    cells.append(("█", fg_top, None))
                elif fg_top is not None and fg_bot is None:
                    cells.append(("▀", fg_top, None))
                elif fg_top is None and fg_bot is not None:
                    cells.append(("▄", fg_bot, None))
                else:
                    cells.append(("▀", fg_top, fg_bot))
            rows.append(cells)
        return rows

    MAD = [
        "█▄ ▄█ ▄▄▄   █",
        "█ ▀ █ █▄█ ▄▀█",
        "█   █ █▀█ █▄█",
    ]
    CODER = [
        " █▀▀ ▄▄▄   █ ▄▄▄ ▄▄ ",
        " █   █ █ ▄▀█ █▄█ █ ▀",
        " █▄▄ █▄█ █▄█ █▄▄ █  ",
    ]

    TAG_DEFINITIONS = {
        "time": {"foreground": "#68798f", "scale": 0.82},
        "user_host": {"foreground": "#60a5fa", "weight": Pango.Weight.BOLD},
        "path": {"foreground": "#34d399", "weight": Pango.Weight.BOLD},
        "prompt": {"foreground": "#38bdf8", "weight": Pango.Weight.BOLD},
        "cmd": {"foreground": "#f8fafc", "weight": Pango.Weight.BOLD},
        "out": {"foreground": "#e2e8f0"},
        "stderr": {"foreground": "#f43f5e"},
        "status_ok": {"foreground": "#10b981", "weight": Pango.Weight.BOLD},
        "status_err": {"foreground": "#f43f5e", "weight": Pango.Weight.BOLD},
        "telegram": {"foreground": "#38bdf8", "weight": Pango.Weight.BOLD},
        "system": {"foreground": "#94a3b8", "weight": Pango.Weight.BOLD},
        "banner": {"foreground": "#38bdf8"},
        "banner_rule": {"foreground": "#334155"},
        "banner_bold": {"foreground": "#f8fafc", "weight": Pango.Weight.BOLD},
        "banner_dim": {"foreground": "#64748b"},
        "banner_dot": {"foreground": "#475569"},
        "banner_info": {"foreground": "#94a3b8"},
        "banner_logo": {
            "foreground": "#f8fafc",
            "weight": Pango.Weight.BOLD,
            "scale": 2.0,
            "justification": Gtk.Justification.CENTER,
        },
        "banner_sub": {
            "foreground": "#93c5fd",
            "weight": Pango.Weight.BOLD,
            "justification": Gtk.Justification.CENTER,
        },
        "banner_ascii_center": {
            "justification": Gtk.Justification.CENTER,
        },
        "banner_center_info": {
            "foreground": "#cbd5e1",
            "justification": Gtk.Justification.CENTER,
        },
        "banner_center_hint": {
            "foreground": "#94a3b8",
            "justification": Gtk.Justification.CENTER,
        },
        "banner_center_divider": {
            "foreground": "#334155",
            "weight": Pango.Weight.BOLD,
            "justification": Gtk.Justification.CENTER,
        },
        # Agent reasoning, tool activity and reply blocks — clean, modern, professional
        "act_dot_thought": {
            "foreground": "#a78bfa",
            "weight": Pango.Weight.BOLD,
        },
        "act_dot_ran": {
            "foreground": "#34d399",
            "weight": Pango.Weight.BOLD,
        },
        "act_dot_explored": {
            "foreground": "#38bdf8",
            "weight": Pango.Weight.BOLD,
        },
        "act_dot_edited": {
            "foreground": "#f59e0b",
            "weight": Pango.Weight.BOLD,
        },
        "act_dot_wrote": {
            "foreground": "#10b981",
            "weight": Pango.Weight.BOLD,
        },
        "act_dot_tool": {
            "foreground": "#79b7ee",
            "weight": Pango.Weight.BOLD,
        },
        "act_hdr_chev": {
            "foreground": "#79b7ee",
            "weight": Pango.Weight.BOLD,
        },
        "act_hdr_title": {
            "foreground": "#e2e8f0",
            "weight": Pango.Weight.BOLD,
        },
        "act_hdr_meta": {
            "foreground": "#94a3b8",
        },
        "act_hdr_pill": {
            "foreground": "#79b7ee",
            "background": "#1d222c",
            "weight": Pango.Weight.BOLD,
        },
        "thinking_hdr": {"foreground": "#a78bfa", "weight": Pango.Weight.BOLD},
        "thinking": {"foreground": "#cbd5e1", "style": Pango.Style.ITALIC},
        "thinking_anim": {"foreground": "#a78bfa", "weight": Pango.Weight.BOLD},
        "tool_write_hdr": {"foreground": "#34d399", "weight": Pango.Weight.BOLD},
        # Thematic Neutral-Dark Code Editor Card (cohesive with #121212 terminal & #5b9bd5 accent)
        "code_block": {
            "foreground": "#e6edf3",
            "paragraph-background": "#161618",
        },
        "code_editor_hdr": {
            "foreground": "#79b7ee",
            "paragraph-background": "#1b1b1f",
            "weight": Pango.Weight.BOLD,
        },
        "code_editor_rule": {
            "foreground": "#2e2e34",
            "paragraph-background": "#1b1b1f",
        },
        "code_editor_title": {
            "foreground": "#f3f4f6",
            "paragraph-background": "#1b1b1f",
            "weight": Pango.Weight.BOLD,
        },
        "code_editor_path": {
            "foreground": "#8b949e",
            "paragraph-background": "#1b1b1f",
        },
        "code_editor_badge": {
            "foreground": "#79b7ee",
            "paragraph-background": "#1b1b1f",
            "weight": Pango.Weight.BOLD,
        },
        "code_dot_red": {
            "foreground": "#ff5f56",
            "paragraph-background": "#1b1b1f",
        },
        "code_dot_yellow": {
            "foreground": "#ffbd2e",
            "paragraph-background": "#1b1b1f",
        },
        "code_dot_green": {
            "foreground": "#27c93f",
            "paragraph-background": "#1b1b1f",
        },
        "code_editor_ftr": {
            "foreground": "#2e2e34",
            "paragraph-background": "#161618",
        },
        "code_gutter_frame": {
            "foreground": "#2e2e34",
            "paragraph-background": "#161618",
        },
        "code_line_num": {
            "foreground": "#5a6270",
            "paragraph-background": "#161618",
        },
        "code_gutter_sep": {
            "foreground": "#2c2c33",
            "paragraph-background": "#161618",
        },
        # Code Diff Tags (defined before code_* syntax tags so syntax highlighting layers cleanly)
        "diff_del": {
            "foreground": "#fecdd3",
            "paragraph-background": "#231418",
        },
        "diff_add": {
            "foreground": "#d1fae5",
            "paragraph-background": "#122119",
        },
        "diff_ctx": {
            "foreground": "#9ca3af",
            "paragraph-background": "#161618",
        },
        "diff_hdr": {"foreground": "#79b7ee", "weight": Pango.Weight.BOLD},
        "diff_chunk_hdr": {
            "foreground": "#79b7ee",
            "paragraph-background": "#181d26",
            "weight": Pango.Weight.BOLD,
        },
        "diff_file_hdr": {
            "foreground": "#8b949e",
            "paragraph-background": "#1b1b1f",
        },
        "diff_stat": {
            "foreground": "#e5c07b",
            "paragraph-background": "#1b1b1f",
            "weight": Pango.Weight.BOLD,
        },
        "diff_del_hdr": {
            "foreground": "#f87171",
            "paragraph-background": "#231418",
            "weight": Pango.Weight.BOLD,
        },
        "diff_add_hdr": {
            "foreground": "#34d399",
            "paragraph-background": "#122119",
            "weight": Pango.Weight.BOLD,
        },
        # Syntax Highlighting (Adwaita / GitHub-Dark inspired balanced palette)
        "code_kw": {"foreground": "#ff7b72", "weight": Pango.Weight.BOLD},
        "code_type": {"foreground": "#ffa657", "weight": Pango.Weight.BOLD},
        "code_fn": {"foreground": "#d2a8ff"},
        "code_str": {"foreground": "#85e89d"},
        "code_num": {"foreground": "#79c0ff"},
        "code_bool": {"foreground": "#79c0ff", "weight": Pango.Weight.BOLD},
        "code_self": {"foreground": "#ffa657", "style": Pango.Style.ITALIC},
        "code_dec": {"foreground": "#f2cc60"},
        "code_op": {"foreground": "#9ca3af"},
        "code_cmt": {"foreground": "#6e7681", "style": Pango.Style.ITALIC},
        "tool_cmd_hdr": {"foreground": "#38bdf8", "weight": Pango.Weight.BOLD},
        "tool_out": {"foreground": "#94a3b8"},
        "reply_hdr": {
            "foreground": "#38bdf8",
            "weight": Pango.Weight.BOLD,
            "paragraph-background": "#14171d",
        },
        "reply_card_rule": {
            "foreground": "#2e3748",
            "paragraph-background": "#181d26",
            "pixels-above-lines": 6,
            "pixels-below-lines": 5,
            "left-margin": 14,
            "right-margin": 14,
        },
        "reply_card_badge": {
            "foreground": "#34d399",
            "paragraph-background": "#181d26",
            "weight": Pango.Weight.BOLD,
        },
        "reply_card_title": {
            "foreground": "#f8fafc",
            "paragraph-background": "#181d26",
            "weight": Pango.Weight.BOLD,
        },
        "reply_card_meta": {
            "foreground": "#94a3b8",
            "paragraph-background": "#181d26",
        },
        "reply_card_ftr": {
            "foreground": "#2e3748",
            "paragraph-background": "#14171d",
            "pixels-above-lines": 4,
            "pixels-below-lines": 6,
            "left-margin": 14,
            "right-margin": 14,
        },
        "reply_text": {
            "foreground": "#e6edf3",
            "paragraph-background": "#14171d",
            "pixels-above-lines": 2,
            "pixels-below-lines": 3,
            "left-margin": 18,
            "right-margin": 18,
        },
        "reply_bold": {
            "foreground": "#ffffff",
            "weight": Pango.Weight.BOLD,
            "paragraph-background": "#14171d",
        },
        "reply_h1": {
            "foreground": "#7dd3fc",
            "weight": Pango.Weight.BOLD,
            "scale": 1.22,
            "paragraph-background": "#14171d",
            "pixels-above-lines": 8,
            "pixels-below-lines": 4,
            "left-margin": 18,
            "right-margin": 18,
        },
        "reply_h2": {
            "foreground": "#93c5fd",
            "weight": Pango.Weight.BOLD,
            "scale": 1.12,
            "paragraph-background": "#14171d",
            "pixels-above-lines": 6,
            "pixels-below-lines": 3,
            "left-margin": 18,
            "right-margin": 18,
        },
        "reply_h3": {
            "foreground": "#cbd5e1",
            "weight": Pango.Weight.BOLD,
            "scale": 1.04,
            "paragraph-background": "#14171d",
            "pixels-above-lines": 5,
            "pixels-below-lines": 2,
            "left-margin": 18,
            "right-margin": 18,
        },
        "reply_inline_code": {
            "foreground": "#7dd3fc",
            "background": "rgba(56, 189, 248, 0.14)",
            "weight": Pango.Weight.BOLD,
        },
        "reply_bullet": {
            "foreground": "#38bdf8",
            "weight": Pango.Weight.BOLD,
            "paragraph-background": "#14171d",
        },
        "reply_quote": {
            "foreground": "#94a3b8",
            "style": Pango.Style.ITALIC,
            "paragraph-background": "#14171d",
            "left-margin": 18,
            "right-margin": 18,
        },
        "reply_hr": {
            "foreground": "#2e3748",
            "paragraph-background": "#14171d",
            "pixels-above-lines": 4,
            "pixels-below-lines": 4,
            "left-margin": 18,
            "right-margin": 18,
        },
        "reply_italic": {"foreground": "#cbd5e1", "style": Pango.Style.ITALIC},
        "reply_link": {"foreground": "#38bdf8", "underline": Pango.Underline.SINGLE},
        "reply_strikethrough": {"strikethrough": True, "foreground": "#94a3b8"},
        "reply_bold_italic": {
            "weight": Pango.Weight.BOLD,
            "style": Pango.Style.ITALIC,
            "foreground": "#ffffff",
        },
        # Markdown Tables
        "table_hdr": {
            "foreground": "#38bdf8",
            "background": "rgba(56, 189, 248, 0.10)",
            "weight": Pango.Weight.BOLD,
        },
        "table_border": {"foreground": "#475569"},
        "table_cell": {"foreground": "#e2e8f0"},
        # Markdown Tasks
        "task_checked": {"foreground": "#34d399", "weight": Pango.Weight.BOLD},
        "task_unchecked": {"foreground": "#94a3b8"},
        # Markdown Alerts / Callouts
        "alert_note_hdr": {"foreground": "#38bdf8", "weight": Pango.Weight.BOLD},
        "alert_tip_hdr": {"foreground": "#34d399", "weight": Pango.Weight.BOLD},
        "alert_important_hdr": {"foreground": "#c084fc", "weight": Pango.Weight.BOLD},
        "alert_warning_hdr": {"foreground": "#fbbf24", "weight": Pango.Weight.BOLD},
        "alert_caution_hdr": {"foreground": "#f87171", "weight": Pango.Weight.BOLD},
        "agent_cursor_tag": {
            "foreground": "#0b0f19",
            "background": "#38bdf8",
            "weight": Pango.Weight.BOLD,
        },
        "quota_alert_hdr": {
            "foreground": "#ffffff",
            "background": "#b45309",
            "weight": Pango.Weight.BOLD,
        },
        "quota_alert_body": {"foreground": "#fde68a"},
    }

    # Lightweight, language-agnostic tokenizer for the Code Area. Order matters:
    # comments and strings win over keywords/numbers.
    CODE_TOKEN_RE = re.compile(
        r"""
        (?P<cmt>\#[^\n]*|//[^\n]*|/\*.*?\*/)
      | (?P<str>\"\"\"(?:[^"\\]|\\.)*\"\"\"|'''(?:[^'\\]|\\.)*'''
            |f\"(?:[^"\\\n]|\\.)*\"|f\'(?:[^'\\\n]|\\.)*\'
            |r\"(?:[^"\\\n]|\\.)*\"|r\'(?:[^'\\\n]|\\.)*\'
            |"(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*'|`(?:[^`\\]|\\.)*`)
      | (?P<dec>@[A-Za-z_][\w.]*)
      | (?P<kw>\b(?:def|class|import|from|as|return|if|elif|else|for|while|try|
            except|finally|raise|with|yield|lambda|pass|break|continue|and|or|
            not|in|is|async|await|global|nonlocal|assert|del|function|var|let|
            const|new|typeof|instanceof|export|default|switch|case|do|goto|
            struct|public|private|protected|static|override|package|namespace|
            using|interface|implements|extends|enum|type|declare|readonly|
            abstract|keyof|infer|satisfies|fn|pub|mut|impl|trait|use|mod|
            func|defer|chan|select|match|fi|then|done)\b)
      | (?P<bool>\b(?:True|False|None|true|false|null|undefined|nil)\b)
      | (?P<self>\b(?:self|cls|this|super)\b)
      | (?P<type>\b(?:int|float|double|str|string|bool|boolean|list|dict|tuple|
            set|bytes|bytearray|object|void|char|long|short|unsigned|number|
            Optional|List|Dict|Tuple|Set|Union|Any|Callable|Iterable|
            Iterator|Sequence|Mapping|Promise|Array|Map|Record|
            [A-Z][A-Za-z0-9]*[a-z][A-Za-z0-9_]*)\b)
      | (?P<fn>\b[A-Za-z_]\w*(?=\s*\())
      | (?P<num>\b(?:0[xX][0-9a-fA-F]+|0[bB][01]+|\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\b)
      | (?P<op>->|=>|===|!==|==|!=|<=|>=|\+=|-=|\*=|/=|&&|\|\||::)
        """,
        re.VERBOSE,
    )

    @classmethod
    def setup_tags(cls, buffer: Gtk.TextBuffer) -> None:
        """Initializes all Adwaita terminal tags on the target TextBuffer."""
        tt = buffer.get_tag_table()
        for name, props in cls.TAG_DEFINITIONS.items():
            if tt.lookup(name) is not None:
                continue
            tag = Gtk.TextTag(name=name)
            for k, v in props.items():
                tag.set_property(k, v)
            tt.add(tag)

        # Setup gradient tags for the MadCoder banner logo
        logo = [a + b for a, b in zip(cls.MAD, cls.CODER)]
        width = max(len(l) for l in logo)
        for i in range(width):
            tag_name = f"banner_grad_{i}"
            if tt.lookup(tag_name) is not None:
                continue
            t = i / max(width - 1, 1)
            r = int(cls.NAME_COLORS[0][0] + (cls.NAME_COLORS[1][0] - cls.NAME_COLORS[0][0]) * t)
            g = int(cls.NAME_COLORS[0][1] + (cls.NAME_COLORS[1][1] - cls.NAME_COLORS[0][1]) * t)
            b = int(cls.NAME_COLORS[0][2] + (cls.NAME_COLORS[1][2] - cls.NAME_COLORS[0][2]) * t)
            tag = Gtk.TextTag(name=tag_name)
            tag.set_property("foreground", f"#{r:02x}{g:02x}{b:02x}")
            tag.set_property("family", "monospace")
            tag.set_property("weight", Pango.Weight.BOLD)
            tt.add(tag)

    # --------------------------------------------------------------------------
    # Box / Rule helpers — every framed block is padded to the same column so
    # the right edge of the terminal always lines up.
    # --------------------------------------------------------------------------
    BOX_WIDTH = 74

    @classmethod
    def _rule(cls, char: str = "─") -> str:
        """A full-width horizontal rule."""
        return char * cls.BOX_WIDTH + "\n"

    @classmethod
    def _box_header(cls, title: str, elapsed: Optional[float] = None) -> str:
        """`╭─ Title · 1.2s ────────…` padded to BOX_WIDTH columns."""
        label = title if elapsed is None else f"{title} · {elapsed:.1f}s"
        fill = cls.BOX_WIDTH - len("╭─ ") - len(label) - 1
        if fill < 1:
            return f"╭─ {label}\n"
        return f"╭─ {label} {'─' * fill}\n"

    @classmethod
    def _box_footer(cls) -> str:
        """`╰──────…` — matches _box_header width."""
        return "╰" + "─" * (cls.BOX_WIDTH - 1) + "\n"

    @classmethod
    def _get_insert_iter(cls, buffer: Gtk.TextBuffer) -> Gtk.TextIter:
        """Returns the active insertion mark iter (e.g. inside an ActivitySection) or buffer end."""
        mark = getattr(buffer, "_active_insert_mark", None)
        if mark is not None and not mark.get_deleted():
            return buffer.get_iter_at_mark(mark)
        return buffer.get_end_iter()

    @classmethod
    def insert_text(
        cls,
        buffer: Gtk.TextBuffer,
        view: Optional[Gtk.TextView],
        text: str,
        tag_name: Optional[str] = None,
        max_lines: int = 5000,
    ) -> None:
        """
        Inserts text safely at the buffer end (or active insertion mark), clamps total lines to max_lines,
        and scrolls the view to bottom.
        """
        if not buffer:
            return

        end_iter = cls._get_insert_iter(buffer)
        if tag_name:
            tag = buffer.get_tag_table().lookup(tag_name)
            if tag:
                buffer.insert_with_tags(end_iter, text, tag)
            else:
                buffer.insert(end_iter, text)
        else:
            buffer.insert(end_iter, text)

        # Buffer trim protection against runaway terminal outputs
        try:
            line_count = buffer.get_line_count()
            if line_count > max_lines:
                excess = line_count - max_lines
                start_iter = buffer.get_start_iter()
                res = buffer.get_iter_at_line(excess)
                cut_iter = res.iter if hasattr(res, "iter") else (res[1] if isinstance(res, (tuple, list)) else res)
                buffer.delete(start_iter, cut_iter)
                sections = getattr(buffer, "_activity_sections", None)
                if sections:
                    stale = [
                        k for k, sec in sections.items()
                        if sec.header_start_mark.get_deleted()
                        or sec.details_end_mark.get_deleted()
                        or sec.footer_end_mark.get_deleted()
                    ]
                    for k in stale:
                        sections.pop(k, None)
        except Exception:
            pass

        if view and not getattr(buffer, "_suppress_autoscroll", False):
            cls.scroll_to_bottom(view, buffer)

    @classmethod
    def _find_activity_section_at(cls, view: Gtk.TextView, x: float, y: float) -> Optional[ActivitySection]:
        """Finds an ActivitySection header/footer at widget coordinates (x, y), anywhere on that row."""
        buf = view.get_buffer()
        sections = getattr(buf, "_activity_sections", None) if buf else None
        if not buf or not sections:
            return None
        try:
            bx, by = view.window_to_buffer_coords(Gtk.TextWindowType.WIDGET, int(round(x)), int(round(y)))
            if bx < 0 or by < 0:
                return None

            res = view.get_iter_at_location(bx, by)
            ok = res[0] if isinstance(res, (tuple, list)) else getattr(res, "found", True)
            it = res[1] if isinstance(res, (tuple, list)) else getattr(res, "iter", res)
            if ok and it is not None:
                for tag in it.get_tags():
                    tname = tag.get_property("name")
                    if tname in sections:
                        return sections[tname]

            # Fallback: allow clicking anywhere along the same visual header/footer row
            line_res = view.get_line_at_y(by)
            line_it = line_res[0] if isinstance(line_res, (tuple, list)) else getattr(line_res, "target_iter", None)
            if line_it is None:
                return None
            yr = view.get_line_yrange(line_it)
            ly = yr[0] if isinstance(yr, (tuple, list)) else getattr(yr, "y", 0)
            lh = yr[1] if isinstance(yr, (tuple, list)) else getattr(yr, "height", 0)
            if by < ly or by > ly + lh:
                return None
            scan = line_it.copy()
            while not scan.ends_line():
                for tag in scan.get_tags():
                    tname = tag.get_property("name")
                    if tname in sections:
                        return sections[tname]
                if not scan.forward_char():
                    break
        except Exception:
            pass
        return None

    @classmethod
    def ensure_activity_handlers_attached(cls, view: Optional[Gtk.TextView]) -> None:
        """Retained as a no-op compatibility hook (Show/Hide toggle UI removed)."""
        return

    @classmethod
    def _format_entry_preview(cls, entries: List[str], max_items: int = 3, max_chars: int = 68) -> str:
        """Formats a compact deduplicated summary list like 'css.py, terminal_renderer.py, +1'."""
        uniq: List[str] = []
        for e in entries:
            s = (e or "").strip()
            if s and s not in uniq:
                uniq.append(s)
        if not uniq:
            return ""
        shown = uniq[:max_items]
        extra = len(uniq) - len(shown)
        txt = ", ".join(shown)
        if extra > 0:
            txt += f", +{extra}"
        if len(txt) > max_chars:
            txt = txt[: max_chars - 1].rstrip() + "…"
        return txt

    @classmethod
    def begin_activity_section(
        cls,
        buffer: Gtk.TextBuffer,
        view: Optional[Gtk.TextView],
        title: str = "Agent Activity",
        collapsed: bool = False,
        category: str = "activity",
        insert_at_mark: Optional[Gtk.TextMark] = None,
    ) -> ActivitySection:
        """Creates a collapsible line-by-line agent activity & history item in the buffer."""
        cls.setup_tags(buffer)
        if view:
            cls.ensure_activity_handlers_attached(view)
        if insert_at_mark is None:
            cls._ensure_blank_line(buffer, view, "system")

        sid = getattr(buffer, "_next_activity_id", 0) + 1
        buffer._next_activity_id = sid
        tt = buffer.get_tag_table()

        hdr_name = f"act_hdr_{sid}"
        det_name = f"act_det_{sid}"
        header_tag = tt.lookup(hdr_name)
        if header_tag is None:
            header_tag = Gtk.TextTag(name=hdr_name)
            tt.add(header_tag)
        details_tag = tt.lookup(det_name)
        if details_tag is None:
            details_tag = Gtk.TextTag(name=det_name)
            tt.add(details_tag)
        details_tag.set_property("invisible", bool(collapsed))

        base_it = (
            buffer.get_iter_at_mark(insert_at_mark)
            if (insert_at_mark is not None and not insert_at_mark.get_deleted())
            else buffer.get_end_iter()
        )
        tmp_ins = buffer.create_mark(None, base_it, False)

        header_start_mark = buffer.create_mark(None, buffer.get_iter_at_mark(tmp_ins), True)
        header_end_mark = buffer.create_mark(None, buffer.get_iter_at_mark(tmp_ins), True)
        details_start_mark = buffer.create_mark(None, buffer.get_iter_at_mark(tmp_ins), True)
        details_end_mark = buffer.create_mark(None, buffer.get_iter_at_mark(tmp_ins), True)
        footer_start_mark = buffer.create_mark(None, buffer.get_iter_at_mark(tmp_ins), True)
        footer_end_mark = buffer.create_mark(None, buffer.get_iter_at_mark(tmp_ins), True)
        # Outer newline separates this item cleanly from any following item or response
        buffer.insert(buffer.get_iter_at_mark(tmp_ins), "\n")
        if insert_at_mark is not None and not insert_at_mark.get_deleted():
            buffer.move_mark(insert_at_mark, buffer.get_iter_at_mark(tmp_ins))
        buffer.delete_mark(tmp_ins)

        section = ActivitySection(
            section_id=sid,
            buffer=buffer,
            title=title,
            header_tag=header_tag,
            details_tag=details_tag,
            header_start_mark=header_start_mark,
            header_end_mark=header_end_mark,
            details_start_mark=details_start_mark,
            details_end_mark=details_end_mark,
            footer_start_mark=footer_start_mark,
            footer_end_mark=footer_end_mark,
            category=category,
            entries=[],
            collapsed=bool(collapsed),
            is_running=True,
            step_count=0,
            elapsed=None,
            view=view,
        )
        if not hasattr(buffer, "_activity_sections") or buffer._activity_sections is None:
            buffer._activity_sections = {}
        buffer._activity_sections[hdr_name] = section

        cls._render_activity_header(section)
        cls._render_activity_footer(section)
        if view and not getattr(buffer, "_suppress_autoscroll", False):
            cls.scroll_to_bottom(view, buffer)
        return section

    @classmethod
    def _render_activity_footer(cls, section: ActivitySection) -> None:
        """Clears any legacy footer marks (Show/Hide controls removed)."""
        buf = section.buffer
        if not buf or section.footer_start_mark.get_deleted() or section.footer_end_mark.get_deleted():
            return

        fs = buf.get_iter_at_mark(section.footer_start_mark)
        fe = buf.get_iter_at_mark(section.footer_end_mark)
        if fs.get_offset() != fe.get_offset():
            buf.delete(fs, fe)
        pos = buf.get_iter_at_mark(section.footer_start_mark)
        buf.move_mark(section.footer_end_mark, pos)

    @classmethod
    def _render_activity_header(cls, section: ActivitySection) -> None:
        """Re-renders the clickable header line of an ActivitySection in place."""
        buf = section.buffer
        if not buf or section.header_start_mark.get_deleted() or section.header_end_mark.get_deleted():
            return

        hs = buf.get_iter_at_mark(section.header_start_mark)
        he = buf.get_iter_at_mark(section.header_end_mark)
        details_was_empty = (
            not section.details_start_mark.get_deleted()
            and not section.details_end_mark.get_deleted()
            and buf.get_iter_at_mark(section.details_start_mark).get_offset()
            == buf.get_iter_at_mark(section.details_end_mark).get_offset()
        )
        buf.delete(hs, he)

        tmp_he = buf.create_mark(None, buf.get_iter_at_mark(section.header_start_mark), False)
        tt = buf.get_tag_table()

        def _put(text: str, style_tag_name: str) -> None:
            if not text:
                return
            it = buf.get_iter_at_mark(tmp_he)
            style_tag = tt.lookup(style_tag_name)
            if style_tag is not None:
                buf.insert_with_tags(it, text, section.header_tag, style_tag)
            else:
                buf.insert_with_tags(it, text, section.header_tag)

        cat = section.category
        if cat == "activity":
            if not section.is_running and section.step_count == 0:
                _put("· ", "act_hdr_meta")
                _put(section.title, "act_hdr_title")
                if section.elapsed is not None:
                    _put(f" · {section.elapsed:.1f}s", "act_hdr_meta")
            else:
                _put("● ", "act_hdr_chev")
                _put(section.title, "act_hdr_title")
                n = section.step_count
                meta_bits = []
                if n > 0 or not section.is_running:
                    meta_bits.append(f"{n} step{'s' if n != 1 else ''}")
                if section.is_running:
                    meta_bits.append("Working…")
                elif section.elapsed is not None:
                    meta_bits.append(f"{section.elapsed:.1f}s")
                _put(" · " + " · ".join(meta_bits), "act_hdr_meta")
        else:
            dot_tag = f"act_dot_{cat}" if tt.lookup(f"act_dot_{cat}") is not None else "act_hdr_chev"
            dot_char = "○ " if cat == "thought" else "● "
            _put(dot_char, dot_tag)
            n = max(len(section.entries), section.step_count)
            preview = cls._format_entry_preview(section.entries)

            if cat == "thought":
                _put("Thought", "act_hdr_title")
                if section.elapsed is not None:
                    _put(f" ({section.elapsed:.1f}s)", "act_hdr_meta")
                if preview:
                    _put(f" — {preview}", "act_hdr_meta")
            elif cat == "ran":
                if n <= 1 and preview:
                    _put("Bash", "act_hdr_title")
                    _put(f"({preview})", "act_hdr_meta")
                else:
                    _put(f"Ran {n} command{'s' if n != 1 else ''}", "act_hdr_title")
                    if preview:
                        _put(f" ({preview})", "act_hdr_meta")
            elif cat == "explored":
                if n <= 1 and preview:
                    _put("Explored ", "act_hdr_title")
                    _put(preview, "act_hdr_meta")
                else:
                    _put(f"Explored {n} file{'s' if n != 1 else ''}", "act_hdr_title")
                    if preview:
                        _put(f" ({preview})", "act_hdr_meta")
            elif cat == "edited":
                if n <= 1 and preview:
                    _put("Edited ", "act_hdr_title")
                    _put(preview, "act_hdr_meta")
                else:
                    _put(f"Edited {n} file{'s' if n != 1 else ''}", "act_hdr_meta")
                    if preview:
                        _put(f" ({preview})", "act_hdr_meta")
            elif cat == "wrote":
                if n <= 1 and preview:
                    _put("Wrote ", "act_hdr_title")
                    _put(preview, "act_hdr_meta")
                else:
                    _put(f"Wrote {n} file{'s' if n != 1 else ''}", "act_hdr_title")
                    if preview:
                        _put(f" ({preview})", "act_hdr_meta")
            else:
                _put(section.title, "act_hdr_title")
                if preview:
                    _put(f" ({preview})", "act_hdr_meta")

        new_he = buf.get_iter_at_mark(tmp_he)
        buf.move_mark(section.header_end_mark, new_he)
        if not section.details_start_mark.get_deleted():
            buf.move_mark(section.details_start_mark, new_he)
        if details_was_empty:
            if not section.details_end_mark.get_deleted():
                buf.move_mark(section.details_end_mark, new_he)
            if not section.footer_start_mark.get_deleted():
                buf.move_mark(section.footer_start_mark, new_he)
            if not section.footer_end_mark.get_deleted():
                buf.move_mark(section.footer_end_mark, new_he)
        buf.delete_mark(tmp_he)

    @classmethod
    def append_activity_detail(
        cls,
        section: Optional[ActivitySection],
        buffer: Gtk.TextBuffer,
        view: Optional[Gtk.TextView],
        render_fn: Callable[[], None],
        count_step: bool = True,
        entry_label: Optional[str] = None,
        skip_render: bool = False,
    ) -> None:
        """
        Appends a line-by-line detail block inside `section`.
        When `skip_render=True` (summary-only mode), updates only the compact
        header counters without inserting heavy hidden buffer tags/text.
        """
        if section is None or section.details_end_mark.get_deleted():
            if not skip_render:
                render_fn()
            return

        if not skip_render:
            # Remove bottom footer temporarily so new details land strictly before it
            if not section.footer_start_mark.get_deleted() and not section.footer_end_mark.get_deleted():
                fs = buffer.get_iter_at_mark(section.footer_start_mark)
                fe = buffer.get_iter_at_mark(section.footer_end_mark)
                if fs.get_offset() != fe.get_offset():
                    buffer.delete(fs, fe)

            is_first_detail = (
                buffer.get_iter_at_mark(section.details_start_mark).get_offset()
                == buffer.get_iter_at_mark(section.details_end_mark).get_offset()
            )
            ins_it = buffer.get_iter_at_mark(section.details_end_mark)
            tmp_start = buffer.create_mark(None, ins_it, True)
            tmp_end = buffer.create_mark(None, ins_it, False)

            prev_mark = getattr(buffer, "_active_insert_mark", None)
            prev_suppress = getattr(buffer, "_suppress_autoscroll", False)
            buffer._active_insert_mark = tmp_end
            buffer._suppress_autoscroll = bool(section.collapsed)
            try:
                if is_first_detail:
                    buffer.insert(buffer.get_iter_at_mark(tmp_end), "\n")
                render_fn()
                end_chk = buffer.get_iter_at_mark(tmp_end)
                p_chk = end_chk.copy()
                if not p_chk.backward_char() or buffer.get_text(p_chk, end_chk, True) != "\n":
                    buffer.insert(end_chk, "\n")
            finally:
                buffer._active_insert_mark = prev_mark
                buffer._suppress_autoscroll = prev_suppress

            start_it = buffer.get_iter_at_mark(tmp_start)
            end_it = buffer.get_iter_at_mark(tmp_end)
            buffer.apply_tag(section.details_tag, start_it, end_it)
            buffer.move_mark(section.details_end_mark, end_it)
            if not section.footer_start_mark.get_deleted():
                buffer.move_mark(section.footer_start_mark, end_it)
            if not section.footer_end_mark.get_deleted():
                buffer.move_mark(section.footer_end_mark, end_it)
            buffer.delete_mark(tmp_start)
            buffer.delete_mark(tmp_end)

        if entry_label:
            section.entries.append(entry_label)
        if count_step:
            section.step_count += 1
        cls._render_activity_header(section)
        cls._render_activity_footer(section)

        if view:
            cls.scroll_to_bottom(view, buffer)

    @classmethod
    def begin_activity_tracker(
        cls,
        buffer: Gtk.TextBuffer,
        view: Optional[Gtk.TextView],
        model_name: str = "",
        collapsed_default: bool = True,
        show_placeholder: bool = True,
        store_details: bool = True,
    ) -> ActivityTracker:
        """Starts an ActivityTracker that renders per-action items or a lightweight single-line status."""
        cls.setup_tags(buffer)
        if view:
            cls.ensure_activity_handlers_attached(view)
        cls._ensure_blank_line(buffer, view, "system")

        insert_mark = buffer.create_mark(None, buffer.get_end_iter(), True)
        p_start = None
        p_end = None
        if show_placeholder:
            p_start = buffer.create_mark(None, buffer.get_iter_at_mark(insert_mark), True)
            tmp_p = buffer.create_mark(None, buffer.get_iter_at_mark(insert_mark), False)
            tt = buffer.get_tag_table()
            dot_t = tt.lookup("act_dot_thought")
            meta_t = tt.lookup("act_hdr_meta")
            label = f"Working ({model_name})…\n" if model_name else "Working…\n"
            if dot_t:
                buffer.insert_with_tags(buffer.get_iter_at_mark(tmp_p), "○ ", dot_t)
            else:
                buffer.insert(buffer.get_iter_at_mark(tmp_p), "○ ")
            if meta_t:
                buffer.insert_with_tags(buffer.get_iter_at_mark(tmp_p), label, meta_t)
            else:
                buffer.insert(buffer.get_iter_at_mark(tmp_p), label)
            p_end = buffer.create_mark(None, buffer.get_iter_at_mark(tmp_p), True)
            buffer.move_mark(insert_mark, buffer.get_iter_at_mark(tmp_p))
            buffer.delete_mark(tmp_p)
            if view:
                cls.scroll_to_bottom(view, buffer)

        return ActivityTracker(
            buffer=buffer,
            view=view,
            insert_mark=insert_mark,
            model_name=model_name,
            collapsed_default=bool(collapsed_default),
            store_details=bool(store_details),
            placeholder_start=p_start,
            placeholder_end=p_end,
        )

    @classmethod
    def update_activity_placeholder(
        cls,
        tracker: Optional[ActivityTracker],
        status_text: str,
    ) -> None:
        """Updates the single non-scrolling Working placeholder line in place."""
        if not tracker or tracker.finished:
            return
        if not tracker.placeholder_start or not tracker.placeholder_end:
            return
        if tracker.placeholder_start.get_deleted() or tracker.placeholder_end.get_deleted():
            return
        buf = tracker.buffer
        ps = buf.get_iter_at_mark(tracker.placeholder_start)
        pe = buf.get_iter_at_mark(tracker.placeholder_end)
        clean = " ".join((status_text or "Working…").splitlines()).strip()
        if not clean.endswith("\n"):
            clean += "\n"
        prev_suppress = getattr(buf, "_suppress_autoscroll", False)
        buf._suppress_autoscroll = True
        try:
            if ps.get_offset() != pe.get_offset():
                buf.delete(ps, pe)
            tmp_p = buf.create_mark(None, buf.get_iter_at_mark(tracker.placeholder_start), False)
            tt = buf.get_tag_table()
            dot_t = tt.lookup("act_dot_thought")
            meta_t = tt.lookup("act_hdr_meta")
            if dot_t:
                buf.insert_with_tags(buf.get_iter_at_mark(tmp_p), "○ ", dot_t)
            else:
                buf.insert(buf.get_iter_at_mark(tmp_p), "○ ")
            if meta_t:
                buf.insert_with_tags(buf.get_iter_at_mark(tmp_p), clean, meta_t)
            else:
                buf.insert(buf.get_iter_at_mark(tmp_p), clean)
            end_it = buf.get_iter_at_mark(tmp_p)
            buf.move_mark(tracker.placeholder_end, end_it)
            if not tracker.insert_mark.get_deleted():
                buf.move_mark(tracker.insert_mark, end_it)
            buf.delete_mark(tmp_p)
        finally:
            buf._suppress_autoscroll = prev_suppress

    @classmethod
    def _clear_tracker_placeholder(cls, tracker: Optional[ActivityTracker]) -> None:
        if not tracker:
            return
        if tracker.placeholder_start and tracker.placeholder_end:
            if not tracker.placeholder_start.get_deleted() and not tracker.placeholder_end.get_deleted():
                ps = tracker.buffer.get_iter_at_mark(tracker.placeholder_start)
                pe = tracker.buffer.get_iter_at_mark(tracker.placeholder_end)
                if ps.get_offset() != pe.get_offset():
                    tracker.buffer.delete(ps, pe)
            try:
                tracker.buffer.delete_mark(tracker.placeholder_start)
                tracker.buffer.delete_mark(tracker.placeholder_end)
            except Exception:
                pass
        tracker.placeholder_start = None
        tracker.placeholder_end = None

    @classmethod
    def add_activity_item_step(
        cls,
        tracker: Optional[ActivityTracker],
        category: str,
        entry_label: str,
        render_fn: Callable[[], None],
        title: str = "",
        elapsed: Optional[float] = None,
        merge: bool = True,
    ) -> Optional[ActivitySection]:
        """Adds a step into a per-category collapsible item, grouping consecutive same-type steps."""
        if tracker is None or tracker.insert_mark.get_deleted():
            render_fn()
            return None

        cls._clear_tracker_placeholder(tracker)
        buf = tracker.buffer
        view = tracker.view

        can_merge = (
            merge
            and tracker.current_item is not None
            and tracker.current_item.category == category
            and not tracker.current_item.header_start_mark.get_deleted()
            and not tracker.current_item.details_end_mark.get_deleted()
        )
        if can_merge:
            sec = tracker.current_item
            if elapsed is not None:
                sec.elapsed = elapsed
            cls.append_activity_detail(
                sec,
                buf,
                view,
                render_fn,
                count_step=True,
                entry_label=entry_label,
                skip_render=(not tracker.store_details and sec.collapsed),
            )
            return sec

        if tracker.current_item is not None:
            cls.finish_activity_section(tracker.current_item)
            tracker.current_item = None

        sec = cls.begin_activity_section(
            buf,
            view,
            title=title or category.capitalize(),
            collapsed=tracker.collapsed_default,
            category=category,
            insert_at_mark=tracker.insert_mark,
        )
        sec.elapsed = elapsed
        tracker.items.append(sec)
        tracker.current_item = sec
        cls.append_activity_detail(
            sec,
            buf,
            view,
            render_fn,
            count_step=True,
            entry_label=entry_label,
            skip_render=(not tracker.store_details and sec.collapsed),
        )
        return sec

    @classmethod
    def add_activity_output(
        cls,
        tracker: Optional[ActivityTracker],
        render_fn: Callable[[], None],
    ) -> None:
        """Attaches command/tool output inside the active 'ran' item (or creates one)."""
        if tracker is None or tracker.insert_mark.get_deleted():
            render_fn()
            return
        if not tracker.store_details:
            return
        cls._clear_tracker_placeholder(tracker)
        if (
            tracker.current_item is not None
            and tracker.current_item.category == "ran"
            and not tracker.current_item.details_end_mark.get_deleted()
        ):
            cls.append_activity_detail(
                tracker.current_item, tracker.buffer, tracker.view, render_fn, count_step=False
            )
            return
        cls.add_activity_item_step(
            tracker, "ran", "output", render_fn, title="Command output", merge=False
        )

    @classmethod
    def add_activity_narration(
        cls,
        tracker: Optional[ActivityTracker],
        text: str,
    ) -> None:
        """Inserts visible intermediate agent narration between collapsible action items."""
        if tracker is not None and not tracker.store_details:
            return
        clean = (text or "").strip()
        if not clean:
            return
        if tracker is None or tracker.insert_mark.get_deleted():
            return
        cls._clear_tracker_placeholder(tracker)
        if tracker.current_item is not None:
            cls.finish_activity_section(tracker.current_item)
            tracker.current_item = None
        buf = tracker.buffer
        tmp = buf.create_mark(None, buf.get_iter_at_mark(tracker.insert_mark), False)
        prev_mark = getattr(buf, "_active_insert_mark", None)
        buf._active_insert_mark = tmp
        try:
            cls.insert_text(buf, tracker.view, f"\n{clean}\n\n", "reply_text")
        finally:
            buf._active_insert_mark = prev_mark
        buf.move_mark(tracker.insert_mark, buf.get_iter_at_mark(tmp))
        buf.delete_mark(tmp)

    @classmethod
    def finish_activity_tracker(
        cls,
        tracker: Optional[ActivityTracker],
        elapsed: Optional[float] = None,
    ) -> None:
        """Completes any open tracker item and cleans up its placeholder."""
        if not tracker or tracker.finished:
            return
        tracker.finished = True
        cls._clear_tracker_placeholder(tracker)
        if tracker.current_item is not None:
            cls.finish_activity_section(tracker.current_item, elapsed=elapsed)
            tracker.current_item = None
        for sec in tracker.items:
            if sec.is_running:
                cls.finish_activity_section(sec)

    @classmethod
    def _notify_activity_visibility_changed(cls, buffer: Gtk.TextBuffer) -> None:
        cb = getattr(buffer, "_on_activity_visibility_changed", None)
        if callable(cb):
            try:
                cb()
            except Exception:
                pass

    @classmethod
    def set_activity_collapsed(cls, section: Optional[ActivitySection], collapsed: bool) -> None:
        """Collapses or expands an ActivitySection, hiding or revealing all details."""
        if not section:
            return
        was_collapsed = section.collapsed
        section.collapsed = bool(collapsed)
        section.details_tag.set_property("invisible", section.collapsed)
        cls._render_activity_header(section)
        cls._render_activity_footer(section)
        cls._notify_activity_visibility_changed(section.buffer)
        if section.view is not None:
            try:
                section.view.queue_draw()
                if section.collapsed and not was_collapsed and not section.header_start_mark.get_deleted():
                    def _scroll_hdr():
                        try:
                            if not section.header_start_mark.get_deleted():
                                vr = section.view.get_visible_rect()
                                hl = section.view.get_iter_location(
                                    section.buffer.get_iter_at_mark(section.header_start_mark)
                                )
                                if vr.height > 0 and hl.y < vr.y:
                                    section.view.scroll_to_mark(section.header_start_mark, 0.08, False, 0.0, 0.0)
                        except Exception:
                            pass
                        return False
                    GLib.idle_add(_scroll_hdr)
                elif not section.collapsed and was_collapsed and not section.header_start_mark.get_deleted():
                    def _reveal_expanded():
                        try:
                            if not section.header_start_mark.get_deleted():
                                vr = section.view.get_visible_rect()
                                hl = section.view.get_iter_location(
                                    section.buffer.get_iter_at_mark(section.header_start_mark)
                                )
                                end_mark = section.footer_end_mark if not section.footer_end_mark.get_deleted() else section.details_end_mark
                                el = section.view.get_iter_location(section.buffer.get_iter_at_mark(end_mark))
                                if vr.height > 0 and hl.y >= vr.y and (el.y + el.height) > (vr.y + vr.height):
                                    section.view.scroll_to_mark(section.header_start_mark, 0.05, True, 0.0, 0.0)
                        except Exception:
                            pass
                        return False
                    GLib.idle_add(_reveal_expanded)
            except Exception:
                pass

    @classmethod
    def toggle_activity_section(cls, section: Optional[ActivitySection]) -> bool:
        """Toggles collapse/expand state of an ActivitySection and returns new collapsed state."""
        if not section:
            return False
        cls.set_activity_collapsed(section, not section.collapsed)
        return section.collapsed

    @classmethod
    def finish_activity_section(
        cls,
        section: Optional[ActivitySection],
        elapsed: Optional[float] = None,
    ) -> None:
        """Marks an ActivitySection as completed and refreshes its header."""
        if not section:
            return
        section.is_running = False
        if elapsed is not None:
            section.elapsed = elapsed
        cls._render_activity_header(section)
        cls._render_activity_footer(section)
        cls._notify_activity_visibility_changed(section.buffer)

    @classmethod
    def ensure_autoscroll_attached(cls, view: Optional[Gtk.TextView]) -> None:
        """
        Attaches jitter-free, smooth autoscroll tracking to the TextView's vertical adjustment.
        Keeps the viewport locked to the bottom during live streaming without scroll jumping.
        Detects if the user manually scrolled up (to read history) and pauses autoscroll until
        the user scrolls back near the bottom.
        """
        if not view:
            return

        if not getattr(view, "_autoscroll_initialized", False):
            view._autoscroll_initialized = True
            view._autoscroll = True
            view._programmatic_scroll = False
            view._scroll_pending = False
            if hasattr(view, "connect"):
                try:
                    view.connect("notify::vadjustment", lambda v, _p: cls._bind_autoscroll_adj(v))
                except Exception:
                    pass

        cls._bind_autoscroll_adj(view)

    @classmethod
    def _bind_autoscroll_adj(cls, view: Gtk.TextView) -> None:
        adj = view.get_vadjustment() if hasattr(view, "get_vadjustment") else None
        if not adj or getattr(adj, "_autoscroll_bound_view", None) is view:
            return
        adj._autoscroll_bound_view = view

        adj._last_scroll_val = float(adj.get_value())
        adj._last_upper = float(adj.get_upper())

        def _on_value_changed(a):
            cur_val = float(a.get_value())
            cur_upper = float(a.get_upper())
            if getattr(view, "_programmatic_scroll", False):
                a._last_scroll_val = cur_val
                a._last_upper = cur_upper
                return
            dist = cur_upper - float(a.get_page_size()) - cur_val
            prev_val = float(getattr(a, "_last_scroll_val", cur_val))
            prev_upper = float(getattr(a, "_last_upper", cur_upper))
            # Resume autoscroll as soon as user returns near the bottom
            if dist <= 35.0:
                view._autoscroll = True
            # Pause only when user actually scrolled up or dragged away (NOT when upper grew!)
            elif cur_val < prev_val - 1.5 or (abs(cur_upper - prev_upper) < 1.0 and dist > 35.0):
                view._autoscroll = False
            a._last_scroll_val = cur_val
            a._last_upper = cur_upper

        def _on_changed(a):
            a._last_upper = float(a.get_upper())
            buf = view.get_buffer() if hasattr(view, "get_buffer") else None
            if buf and (getattr(buf, "_welcome_centering", False) or getattr(buf, "_suppress_autoscroll", False)):
                return
            if getattr(view, "_autoscroll", True):
                view._programmatic_scroll = True
                try:
                    target = max(0.0, float(a.get_upper()) - float(a.get_page_size()))
                    if abs(float(a.get_value()) - target) > 0.5:
                        a.set_value(target)
                    a._last_scroll_val = float(a.get_value())
                finally:
                    view._programmatic_scroll = False

        adj.connect("value-changed", _on_value_changed)
        adj.connect("changed", _on_changed)

    @classmethod
    def scroll_to_bottom(
        cls,
        view: Optional[Gtk.TextView],
        buffer: Optional[Gtk.TextBuffer] = None,
        force: bool = False,
    ) -> None:
        """
        Smoothly and reliably scrolls the text view to the very end of the buffer without jumping.
        Respects user scroll position when `force=False` so reading top text is never interrupted.
        """
        if not view:
            return

        buf = buffer or (view.get_buffer() if hasattr(view, "get_buffer") else None)
        if buf and getattr(buf, "_welcome_centering", False) and not force:
            return

        cls.ensure_autoscroll_attached(view)
        if force:
            view._autoscroll = True
        elif not getattr(view, "_autoscroll", True):
            return

        if getattr(view, "_scroll_pending", False):
            return
        view._scroll_pending = True

        def _do_scroll():
            view._scroll_pending = False
            if not getattr(view, "_autoscroll", True):
                return False
            cur_buf = buffer or (view.get_buffer() if hasattr(view, "get_buffer") else None)
            if cur_buf and getattr(cur_buf, "_welcome_centering", False) and not force:
                return False
            try:
                adj = view.get_vadjustment()
                if adj:
                    view._programmatic_scroll = True
                    try:
                        target = max(0.0, float(adj.get_upper()) - float(adj.get_page_size()))
                        if abs(float(adj.get_value()) - target) > 0.5:
                            adj.set_value(target)
                        adj._last_scroll_val = float(adj.get_value())
                        adj._last_upper = float(adj.get_upper())
                    finally:
                        view._programmatic_scroll = False
                if hasattr(view, "scroll_to_mark") and cur_buf is not None:
                    end_m = getattr(cur_buf, "_end_scroll_mark", None)
                    if end_m is None or end_m.get_deleted():
                        end_m = cur_buf.create_mark(None, cur_buf.get_end_iter(), False)
                        cur_buf._end_scroll_mark = end_m
                    else:
                        cur_buf.move_mark(end_m, cur_buf.get_end_iter())
                    view._programmatic_scroll = True
                    try:
                        view.scroll_to_mark(end_m, 0.0, False, 0.0, 1.0)
                    finally:
                        view._programmatic_scroll = False
            except Exception:
                pass
            return False

        GLib.idle_add(_do_scroll)

    @classmethod
    def insert_thinking_block(
        cls,
        buffer: Gtk.TextBuffer,
        view: Optional[Gtk.TextView],
        thinking: str,
        elapsed: float = 0.0,
    ) -> None:
        """Renders the styled Agent Reasoning block in the terminal."""
        clean = thinking.strip()
        if not clean:
            return

        cls._ensure_blank_line(buffer, view, "thinking_hdr")
        cls.insert_text(buffer, view, cls._box_header("Reasoning", elapsed or None), "thinking_hdr")

        indented = "\n".join(f"│ {line}" for line in clean.splitlines()) + "\n"
        cls.insert_text(buffer, view, indented, "thinking")

        cls.insert_text(buffer, view, cls._box_footer(), "thinking_hdr")
        cls.insert_text(buffer, view, "\n", "thinking_hdr")

    @classmethod
    def clean_text(cls, val: Any) -> str:
        """Unquotes, deserializes, and unescapes stringified/escaped JSON or text content."""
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

    @classmethod
    def _detect_lang_from_path(cls, path: str) -> str:
        """Determines the display programming language from a file path."""
        ext = os.path.splitext(path)[1].lower()
        mapping = {
            ".py": "Python",
            ".js": "JavaScript",
            ".jsx": "React JSX",
            ".ts": "TypeScript",
            ".tsx": "React TSX",
            ".rs": "Rust",
            ".go": "Go",
            ".c": "C",
            ".h": "C Header",
            ".cpp": "C++",
            ".hpp": "C++ Header",
            ".cc": "C++",
            ".java": "Java",
            ".kt": "Kotlin",
            ".rb": "Ruby",
            ".php": "PHP",
            ".sh": "Bash",
            ".bash": "Bash",
            ".zsh": "Zsh",
            ".json": "JSON",
            ".yaml": "YAML",
            ".yml": "YAML",
            ".toml": "TOML",
            ".md": "Markdown",
            ".html": "HTML",
            ".css": "CSS",
            ".scss": "SCSS",
            ".sql": "SQL",
            ".xml": "XML",
            ".swift": "Swift",
            ".lua": "Lua",
            ".dart": "Dart",
        }
        return mapping.get(ext, ext.lstrip(".").upper() if ext else "Code")

    @classmethod
    def _tokenize_code_line(cls, line: str) -> list:
        """Tokenizes a line of code into (text, token_type) spans."""
        try:
            spans = []
            pos = 0
            for m in cls.CODE_TOKEN_RE.finditer(line):
                if m.start() > pos:
                    spans.append((line[pos:m.start()], None))
                spans.append((m.group(0), m.lastgroup))
                pos = m.end()
            if pos < len(line):
                spans.append((line[pos:], None))
            return spans
        except Exception:
            return [(line, None)]

    @classmethod
    def insert_code_diff(
        cls,
        buffer: Gtk.TextBuffer,
        view: Optional[Gtk.TextView],
        path: str,
        target: str = "",
        replacement: str = "",
        start_line: Optional[int] = None,
        edits: Optional[List[tuple]] = None,
    ) -> None:
        """Renders syntax-colored unified diff with left-side line numbers in Code Editor format."""
        def put(text: str, *tags: str) -> None:
            if not text:
                return
            it = cls._get_insert_iter(buffer)
            names = [t for t in tags if buffer.get_tag_table().lookup(t) is not None]
            if names:
                buffer.insert_with_tags_by_name(it, text, *names)
            else:
                buffer.insert(it, text)

        from core.runner import find_edit_position
        filename = os.path.basename(path)
        cls._ensure_blank_line(buffer, view, "diff_hdr")

        raw_pairs = list(edits) if edits else [(target, replacement)]
        raw_pairs = [(cls.clean_text(t), cls.clean_text(r)) for t, r in raw_pairs if (t or r)]

        hunks = []
        total_adds = 0
        total_dels = 0
        first_line = start_line if (start_line and start_line > 0) else 1

        for idx_pair, (tgt, rpl) in enumerate(raw_pairs):
            if idx_pair == 0 and start_line and start_line > 0:
                pair_line = start_line
            else:
                pair_line = find_edit_position(path, tgt, rpl)
            if idx_pair == 0:
                first_line = pair_line

            target_lines = [l if l.endswith("\n") else l + "\n" for l in (tgt.splitlines(keepends=True) if tgt else [])]
            repl_lines = [l if l.endswith("\n") else l + "\n" for l in (rpl.splitlines(keepends=True) if rpl else [])]
            diff = list(
                difflib.unified_diff(
                    target_lines,
                    repl_lines,
                    fromfile=f"a/{filename}",
                    tofile=f"b/{filename}",
                    n=2,
                )
            )
            total_adds += sum(1 for line in diff if line.startswith("+") and not line.startswith("+++"))
            total_dels += sum(1 for line in diff if line.startswith("-") and not line.startswith("---"))
            hunks.append((pair_line, diff))

        # Editor header bar with window dots (● ● ●) and open-right frame (never misaligns on long paths)
        put("╭─ ", "code_editor_rule")
        put("● ", "code_dot_red")
        put("● ", "code_dot_yellow")
        put("● ", "code_dot_green")
        title_text = f" Diff · {filename} (Ln {first_line}) " if first_line > 1 else f" Diff · {filename} "
        stat_badge = f"+{total_adds} -{total_dels} lines"
        used_len = len(f"╭─ ● ● ● {title_text} {stat_badge}")
        fill_count = max(2, cls.BOX_WIDTH - used_len - 1)
        put(title_text, "code_editor_title")
        put("─" * fill_count + " ", "code_editor_rule")
        put(stat_badge + "\n", "diff_stat")

        display_path = path
        home_dir = os.path.expanduser("~")
        if display_path.startswith(home_dir + os.sep):
            display_path = "~" + display_path[len(home_dir):]
        put("│ ", "code_editor_rule")
        put(f"Path: {display_path}\n", "diff_file_hdr")
        put("├" + "─" * (cls.BOX_WIDTH - 1) + "\n", "code_editor_rule")

        chunk_re = re.compile(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@")
        rendered_any = False

        for pair_line, diff in hunks:
            offset = max(0, pair_line - 1)
            cur_old = pair_line
            cur_new = pair_line
            for line in diff:
                raw = line.rstrip("\n")
                if raw.startswith("+++") or raw.startswith("---"):
                    continue
                m = chunk_re.match(raw)
                if m:
                    cur_old = int(m.group(1)) + offset
                    cur_new = int(m.group(2)) + offset
                    put(f"│ @@ -{cur_old} +{cur_new} @@ (Ln {cur_old})\n", "diff_chunk_hdr")
                    rendered_any = True
                    continue

                if raw.startswith("+"):
                    code_text = raw[1:]
                    put("│ +", "diff_add_hdr")
                    put(f"{cur_new:3d} ", "diff_add_hdr")
                    put("│ ", "diff_add_hdr")
                    spans = cls._tokenize_code_line(code_text)
                    for t, kind in spans:
                        if kind:
                            put(t, "diff_add", f"code_{kind}")
                        else:
                            put(t, "diff_add")
                    put("\n", "diff_add")
                    cur_new += 1
                    rendered_any = True
                elif raw.startswith("-"):
                    code_text = raw[1:]
                    put("│ -", "diff_del_hdr")
                    put(f"{cur_old:3d} ", "diff_del_hdr")
                    put("│ ", "diff_del_hdr")
                    spans = cls._tokenize_code_line(code_text)
                    for t, kind in spans:
                        if kind:
                            put(t, "diff_del", f"code_{kind}")
                        else:
                            put(t, "diff_del")
                    put("\n", "diff_del")
                    cur_old += 1
                    rendered_any = True
                else:
                    code_text = raw[1:] if raw.startswith(" ") else raw
                    put("│  ", "code_gutter_frame")
                    put(f"{cur_new:3d} ", "code_line_num")
                    put("│ ", "code_gutter_sep")
                    spans = cls._tokenize_code_line(code_text)
                    for t, kind in spans:
                        if kind:
                            put(t, "diff_ctx", f"code_{kind}")
                        else:
                            put(t, "diff_ctx")
                    put("\n", "diff_ctx")
                    cur_old += 1
                    cur_new += 1
                    rendered_any = True

        if not rendered_any:
            put("│  ", "code_gutter_frame")
            put("  · ", "code_line_num")
            put("│ ", "code_gutter_sep")
            put("Edit applied (no line diff details in transcript)\n", "diff_ctx")

        put("╰" + "─" * (cls.BOX_WIDTH - 1) + "\n", "code_editor_ftr")
        put("\n", "out")

    @classmethod
    def _insert_code_line(
        cls,
        buffer: Gtk.TextBuffer,
        view: Optional[Gtk.TextView],
        gutter: str,
        line: str,
        line_num: Optional[int] = None,
        max_digits: int = 3,
        gutter_prefix: str = "│ ",
        gutter_suffix: str = " │ ",
    ) -> None:
        """
        Inserts one Code Editor row: left gutter with line numbers + syntax-highlighted source.
        The `code_block` tag carries the paragraph background, so consecutive
        rows merge into a seamless code editor canvas.
        """
        def put(text: str, *tags: str) -> None:
            if not text:
                return
            it = cls._get_insert_iter(buffer)
            names = [t for t in tags if buffer.get_tag_table().lookup(t) is not None]
            if names:
                buffer.insert_with_tags_by_name(it, text, *names)
            else:
                buffer.insert(it, text)

        # 1. Left-side gutter with line numbers:
        if line_num is not None:
            put(gutter_prefix, "code_gutter_frame")
            put(f"{line_num:{max_digits}d}", "code_line_num")
            put(gutter_suffix, "code_gutter_sep")
        else:
            m_num = re.match(r"^(\s*│\s*)(\d+)(\s*│\s*)$", gutter)
            if m_num:
                f_pre, n_val, s_post = m_num.groups()
                put(f_pre, "code_gutter_frame")
                put(n_val, "code_line_num")
                put(s_post, "code_gutter_sep")
            else:
                m_bar = re.match(r"^(\s*)(│|┆)(\s*)$", gutter)
                if m_bar:
                    pre, bar, post = m_bar.groups()
                    put(pre, "code_gutter_frame")
                    put(bar, "code_gutter_sep")
                    put(post, "code_gutter_frame")
                else:
                    put(gutter, "code_gutter_frame")

        # 2. Syntax-highlighted source tokens:
        spans = cls._tokenize_code_line(line)
        for text, kind in spans:
            if kind:
                put(text, "code_block", f"code_{kind}")
            else:
                put(text, "code_block")
        put("\n", "code_block")

    @classmethod
    def insert_code_write(
        cls,
        buffer: Gtk.TextBuffer,
        view: Optional[Gtk.TextView],
        path: str,
        content: str,
    ) -> None:
        """
        Renders written code in authentic Code Editor format:
        - Titlebar with macOS / IDE window dots (● ○ ○), filename, and language badge
        - Left-side gutter with line numbers in muted slate gray and vertical separator
        - Rich syntax highlighting across all programming languages
        - Frame border and clean editor footer
        """
        def put(text: str, *tags: str) -> None:
            if not text:
                return
            it = cls._get_insert_iter(buffer)
            names = [t for t in tags if buffer.get_tag_table().lookup(t) is not None]
            if names:
                buffer.insert_with_tags_by_name(it, text, *names)
            else:
                buffer.insert(it, text)

        filename = os.path.basename(path)
        lang = cls._detect_lang_from_path(path)
        content = cls.clean_text(content)
        lines = content.splitlines()
        line_count = len(lines)
        cls._ensure_blank_line(buffer, view, "tool_write_hdr")

        # 1. Editor Titlebar Header: ╭─ ● ● ●  filename.py [Python] ────── Ln 1-N (N lines)
        put("╭─ ", "code_editor_rule")
        put("● ", "code_dot_red")
        put("● ", "code_dot_yellow")
        put("● ", "code_dot_green")
        put(f" {filename} ", "code_editor_title")
        put(f"[{lang}] ", "code_editor_badge")

        badge_info = f"Ln 1-{line_count} ({line_count} lines)"
        used_len = len(f"╭─ ● ● ●  {filename} [{lang}]  {badge_info}")
        fill_count = max(2, cls.BOX_WIDTH - used_len - 1)
        put("─" * fill_count + " ", "code_editor_rule")
        put(badge_info + "\n", "code_editor_path")

        # Path info line (shortens $HOME to ~ and uses open-right framing so long paths never misalign)
        display_path = path
        home_dir = os.path.expanduser("~")
        if display_path.startswith(home_dir + os.sep):
            display_path = "~" + display_path[len(home_dir):]
        put("│ ", "code_editor_rule")
        put(f"Path: {display_path}\n", "code_editor_path")

        # Titlebar bottom divider
        put("├" + "─" * (cls.BOX_WIDTH - 1) + "\n", "code_editor_rule")

        # 2. Markdown Document vs Code Editor Body:
        if lang == "Markdown":
            # For Markdown documents, render clean, readable, typographically rich content:
            max_md_lines = 160
            if len(lines) > max_md_lines:
                preview_text = "\n".join(lines[:max_md_lines])
                cls.insert_formatted_reply(buffer, view, preview_text)
                put(f"\n  ... ({len(lines) - max_md_lines} more lines in document) ...\n", "diff_ctx")
            else:
                cls.insert_formatted_reply(buffer, view, content)
        else:
            # Code Editor Body with left-side line numbers:
            preview = lines[:40]
            max_digits = max(2, len(str(min(line_count, 40))))
            for idx, line in enumerate(preview, 1):
                cls._insert_code_line(buffer, view, "", line, line_num=idx, max_digits=max_digits)

            if len(lines) > 40:
                put("│ ", "code_gutter_frame")
                put(" " * max_digits, "code_line_num")
                put(" ┆ ", "code_gutter_sep")
                put(f"... ({len(lines) - 40} more lines hidden) ...\n", "diff_ctx")

        # 3. Editor Footer: ╰───────────────────────────────────────────
        put("╰" + "─" * (cls.BOX_WIDTH - 1) + "\n", "code_editor_ftr")
        put("\n", "out")
        if view and not getattr(buffer, "_suppress_autoscroll", False):
            cls.scroll_to_bottom(view, buffer)

    # --------------------------------------------------------------------------
    # Structured delivery blocks — prompt echo, tool lines, agent response,
    # and exit status. Every terminal response goes through these so the
    # playground keeps one consistent, professional visual grammar.
    # --------------------------------------------------------------------------
    @classmethod
    def insert_prompt(
        cls,
        buffer: Gtk.TextBuffer,
        view: Optional[Gtk.TextView],
        text: str,
        source: Optional[str] = None,
        cwd: Optional[str] = None,
    ) -> None:
        """Echoes the user instruction: optional origin line + `› prompt` line."""
        cls._ensure_blank_line(buffer, view, "prompt")
        if source:
            origin = f"[Incoming · {source}]" + (f" · {cwd}" if cwd else "")
            cls.insert_text(buffer, view, f"{origin}\n", "system")
        cls.insert_text(buffer, view, f"› {text}\n", "prompt")
        if view:
            cls.scroll_to_bottom(view, buffer, force=True)

    @classmethod
    def insert_tool_line(
        cls,
        buffer: Gtk.TextBuffer,
        view: Optional[Gtk.TextView],
        text: str,
    ) -> None:
        """Single-line agent tool activity marker, e.g. `› Run: $ ls -la`."""
        cls._ensure_blank_line(buffer, view, "tool_cmd_hdr")
        cls.insert_text(buffer, view, f"› {text}\n\n", "tool_cmd_hdr")

    @classmethod
    def _ensure_blank_line(
        cls,
        buffer: Gtk.TextBuffer,
        view: Optional[Gtk.TextView],
        tag: str = "out",
    ) -> None:
        """Makes sure the buffer ends with exactly one blank line (\\n\\n)."""
        try:
            if not buffer or buffer.get_char_count() == 0:
                return
            end = cls._get_insert_iter(buffer)
            p1 = end.copy()
            if not p1.backward_char():
                cls.insert_text(buffer, view, "\n\n", tag)
                return
            last = buffer.get_text(p1, end, True)
            if last != "\n":
                cls.insert_text(buffer, view, "\n\n", tag)
                return
            p2 = p1.copy()
            if p2.backward_char():
                second_last = buffer.get_text(p2, p1, True)
                if second_last != "\n":
                    cls.insert_text(buffer, view, "\n", tag)
            else:
                cls.insert_text(buffer, view, "\n", tag)
        except Exception:
            pass

    @classmethod
    def insert_response_header(
        cls,
        buffer: Gtk.TextBuffer,
        view: Optional[Gtk.TextView],
        elapsed: Optional[float] = None,
    ) -> None:
        """Opens a well-decorated, framed agent response card header."""
        cls._ensure_blank_line(buffer, view, "reply_card_rule")
        cls.insert_text(buffer, view, "╭─ ", "reply_card_rule")
        cls.insert_text(buffer, view, "✦ ", "reply_card_badge")
        cls.insert_text(buffer, view, "Agent Response", "reply_card_title")
        meta = f" · {elapsed:.1f}s" if elapsed is not None else ""
        if meta:
            cls.insert_text(buffer, view, meta, "reply_card_meta")
        used = len("╭─ ✦ Agent Response") + len(meta)
        fill = max(2, cls.BOX_WIDTH - used - 1)
        cls.insert_text(buffer, view, " " + "─" * fill + "\n", "reply_card_rule")

    @classmethod
    def insert_response_footer(cls, buffer: Gtk.TextBuffer, view: Optional[Gtk.TextView]) -> None:
        """Closes an agent response block opened by insert_response_header."""
        try:
            if buffer and buffer.get_char_count() > 0:
                end = cls._get_insert_iter(buffer)
                prev = end.copy()
                if prev.backward_char():
                    last = buffer.get_text(prev, end, True)
                    if last not in ("\n", ""):
                        cls.insert_text(buffer, view, "\n", "reply_text")
        except Exception:
            pass
        cls.insert_text(buffer, view, cls._box_footer(), "reply_card_ftr")
        cls.insert_text(buffer, view, "\n", "out")

    @classmethod
    def _insert_code_editor_block(
        cls,
        buffer: Gtk.TextBuffer,
        view: Optional[Gtk.TextView],
        code_lang: str,
        lines: list,
        max_lines: int = 5000,
    ) -> None:
        """
        Renders an embedded markdown code block in authentic Code Editor format:
        - Editor header bar with macOS/IDE window dots (● ○ ○) and language badge
        - Left-side line numbers with muted slate gray color and subtle vertical separator
        - Rich syntax highlighting colors
        - Clean editor footer
        """
        def put(text: str, *tags: str) -> None:
            if not text:
                return
            it = cls._get_insert_iter(buffer)
            names = [t for t in tags if buffer.get_tag_table().lookup(t) is not None]
            if names:
                buffer.insert_with_tags_by_name(it, text, *names)
            else:
                buffer.insert(it, text)

        lang_name = code_lang.strip() or "code"
        line_count = len(lines)
        max_digits = max(2, len(str(line_count)))
        box_width = min(cls.BOX_WIDTH, 68)

        # 1. Titlebar Header:   ╭─ ● ● ●  lang ─────────────────────── (N lines)
        put("  ╭─ ", "code_editor_rule")
        put("● ", "code_dot_red")
        put("● ", "code_dot_yellow")
        put("● ", "code_dot_green")
        put(f" {lang_name} ", "code_editor_title")

        badge = f"({line_count} lines)" if line_count > 1 else "(1 line)"
        used_len = len(f"  ╭─ ● ● ●  {lang_name}  {badge}")
        fill_count = max(2, box_width - used_len - 1)
        put("─" * fill_count + " ", "code_editor_rule")
        put(badge + "\n", "code_editor_path")

        # 2. Rows with left-side line numbers:
        for idx, line in enumerate(lines, 1):
            cls._insert_code_line(
                buffer, view, "", line,
                line_num=idx, max_digits=max_digits,
                gutter_prefix="  │ ", gutter_suffix=" │ "
            )

        # 3. Footer:   ╰─────────────────────────────────────────────────
        put("  ╰" + "─" * (box_width - 3) + "\n", "code_editor_ftr")

    @classmethod
    def _insert_table_block(
        cls,
        buffer: Gtk.TextBuffer,
        view: Optional[Gtk.TextView],
        headers: list,
        rows: list,
        max_lines: int = 5000,
    ) -> None:
        """
        Renders a Markdown table as a beautifully aligned authentic box-drawn table
        with styled headers and inline token formatting inside cells.
        """
        def put(text: str, *tags: str) -> None:
            if not text:
                return
            it = cls._get_insert_iter(buffer)
            names = [t for t in tags if buffer.get_tag_table().lookup(t) is not None]
            if names:
                buffer.insert_with_tags_by_name(it, text, *names)
            else:
                buffer.insert(it, text)

        def md_display_len(text: str) -> int:
            clean = re.sub(r"\*\*\*([^*]+)\*\*\*", r"\1", text)
            clean = re.sub(r"\*\*([^*]+)\*\*", r"\1", clean)
            clean = re.sub(r"\*([^*]+)\*", r"\1", clean)
            clean = re.sub(r"`([^`]+)`", r"\1", clean)
            clean = re.sub(r"~~([^~]+)~~", r"\1", clean)
            clean = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", clean)
            return len(clean.strip())

        num_cols = len(headers)
        if num_cols == 0:
            return

        normalized_rows = []
        for r in rows:
            cells = list(r)
            while len(cells) < num_cols:
                cells.append("")
            normalized_rows.append(cells[:num_cols])

        col_widths = []
        for i in range(num_cols):
            w = md_display_len(headers[i])
            for r in normalized_rows:
                w = max(w, md_display_len(r[i]))
            col_widths.append(max(w, 3))

        max_box_w = max(cls.BOX_WIDTH, 88)
        border_overhead = (num_cols * 3) + 1  # "│ " + " │ " + ... + "│"
        avail_content = max_box_w - border_overhead
        total_content = sum(col_widths)

        if total_content > avail_content:
            excess = total_content - avail_content
            wide_cols = [i for i, w in enumerate(col_widths) if w > 14]
            if wide_cols:
                wide_sum = sum(col_widths[i] for i in wide_cols)
                for i in wide_cols:
                    reduction = int(excess * (col_widths[i] / wide_sum))
                    col_widths[i] = max(12, col_widths[i] - reduction)
            total_content = sum(col_widths)
            if total_content > avail_content and avail_content > (num_cols * 4):
                scaled = [max(4, int(w * avail_content / total_content)) for w in col_widths]
                diff = avail_content - sum(scaled)
                scaled[-1] = max(4, scaled[-1] + diff)
                col_widths = scaled

        # 1. Top border:  ┌────────┬────────┐
        put("\n  ┌" + "┬".join("─" * (w + 2) for w in col_widths) + "┐\n", "table_border")

        # 2. Header row:  │ Header │ Header │
        put("  │", "table_border")
        for i, h in enumerate(headers):
            h_len = md_display_len(h)
            col_w = col_widths[i]
            if h_len > col_w:
                plain = re.sub(r"[*`~\[\]]", "", h)
                h_text = plain[:col_w - 1] + "…"
                h_len = col_w
            else:
                h_text = h
            pad = max(0, col_w - h_len)
            put(" ", "table_border")
            cls._insert_inline_tokens(buffer, view, h_text, "table_hdr", max_lines)
            put(" " * (pad + 1), "table_hdr")
            put("│", "table_border")
        put("\n")

        # 3. Middle divider:  ├────────┼────────┤
        put("  ├" + "┼".join("─" * (w + 2) for w in col_widths) + "┤\n", "table_border")

        # 4. Data rows:  │ Cell   │ Cell   │
        for r in normalized_rows:
            put("  │", "table_border")
            for i, cell in enumerate(r):
                c_len = md_display_len(cell)
                col_w = col_widths[i]
                if c_len > col_w:
                    plain = re.sub(r"[*`~\[\]]", "", cell)
                    cell_text = plain[:col_w - 1] + "…"
                    c_len = col_w
                else:
                    cell_text = cell
                pad = max(0, col_w - c_len)
                put(" ")
                cls._insert_inline_tokens(buffer, view, cell_text, "reply_text", max_lines)
                put(" " * (pad + 1))
                put("│", "table_border")
            put("\n")

        # 5. Bottom border:  └────────┴────────┘
        put("  └" + "┴".join("─" * (w + 2) for w in col_widths) + "┘\n\n", "table_border")

    @classmethod
    def _insert_alert_block(
        cls,
        buffer: Gtk.TextBuffer,
        view: Optional[Gtk.TextView],
        kind: str,
        body_lines: list,
        max_lines: int = 5000,
    ) -> None:
        """Renders GitHub-style Markdown alerts ([!NOTE], [!TIP], [!IMPORTANT], [!WARNING], [!CAUTION])."""
        alert_info = {
            "NOTE": ("ℹ️ NOTE", "alert_note_hdr"),
            "TIP": ("💡 TIP", "alert_tip_hdr"),
            "IMPORTANT": ("⚡ IMPORTANT", "alert_important_hdr"),
            "WARNING": ("⚠️ WARNING", "alert_warning_hdr"),
            "CAUTION": ("🛑 CAUTION", "alert_caution_hdr"),
        }.get(kind.upper(), ("ℹ️ NOTE", "alert_note_hdr"))

        badge_text, hdr_tag = alert_info
        box_w = min(cls.BOX_WIDTH, 68)

        def put(text: str, *tags: str) -> None:
            if not text:
                return
            it = cls._get_insert_iter(buffer)
            names = [t for t in tags if buffer.get_tag_table().lookup(t) is not None]
            if names:
                buffer.insert_with_tags_by_name(it, text, *names)
            else:
                buffer.insert(it, text)

        put(f"\n  ╭── {badge_text} ", hdr_tag)
        used_len = len(f"  ╭── {badge_text} ──╮")
        fill_count = max(2, box_w - used_len)
        put("─" * fill_count + "──╮\n", hdr_tag)

        for l in body_lines:
            put("  │ ", hdr_tag)
            if l:
                cls._insert_inline_tokens(buffer, view, l, "reply_text", max_lines)
            put("\n")

        put("  ╰" + "─" * (box_w - 2) + "╯\n\n", hdr_tag)

    @classmethod
    def insert_formatted_reply(
        cls,
        buffer: Gtk.TextBuffer,
        view: Optional[Gtk.TextView],
        text: str,
        max_lines: int = 5000,
    ) -> None:
        """
        Renders agent response text with clean, professional markdown formatting:
        - Tables with box borders, aligned columns, and styled headers
        - Alerts / Callouts (> [!NOTE], > [!TIP], > [!WARNING], etc.)
        - Headings (#, ##, ###, ####, #####, ######)
        - Bullet, numbered, and checklist items (-, *, 1., - [ ], - [x])
        - Inline code (`code`), bold (**text**), italics (*text*), strikethrough (~~text~~), and links ([text](url))
        - Horizontal rules (---)
        - Multi-line code blocks (```lang ... ```) with syntax highlighting and left line numbers
        - Blockquotes (> text)
        """
        if not buffer or not text:
            return

        prev_suppress = getattr(buffer, "_suppress_autoscroll", False)
        buffer._suppress_autoscroll = True
        try:
            cls._insert_formatted_reply_body(buffer, view, text, max_lines)
        finally:
            buffer._suppress_autoscroll = prev_suppress
        if view and not prev_suppress:
            cls.scroll_to_bottom(view, buffer)

    @classmethod
    def _insert_formatted_reply_body(
        cls,
        buffer: Gtk.TextBuffer,
        view: Optional[Gtk.TextView],
        text: str,
        max_lines: int = 5000,
    ) -> None:
        """Internal implementation for markdown response rendering without per-token autoscroll."""

        text = cls.clean_text(text)
        lines = text.split("\n")
        in_code_block = False
        code_lang = ""
        code_block_lines = []

        def _is_table_sep(s: str) -> bool:
            stripped = s.strip().strip("|")
            parts = [p.strip() for p in stripped.split("|")]
            return bool(parts) and all(bool(re.match(r"^:?-+:?$", p)) for p in parts)

        i = 0
        while i < len(lines):
            line = lines[i]

            # Code block toggle
            if line.startswith("```"):
                if not in_code_block:
                    in_code_block = True
                    code_lang = line[3:].strip()
                    code_block_lines = []
                else:
                    in_code_block = False
                    cls._insert_code_editor_block(buffer, view, code_lang, code_block_lines, max_lines)
                    code_block_lines = []
                i += 1
                continue

            if in_code_block:
                code_block_lines.append(line)
                i += 1
                continue

            # Markdown Table detection
            if "|" in line and i + 1 < len(lines) and _is_table_sep(lines[i + 1]):
                raw_headers = [c.strip() for c in line.strip().strip("|").split("|")]
                j = i + 2
                table_rows = []
                while j < len(lines) and "|" in lines[j] and lines[j].strip():
                    row_cells = [c.strip() for c in lines[j].strip().strip("|").split("|")]
                    table_rows.append(row_cells)
                    j += 1
                cls._insert_table_block(buffer, view, raw_headers, table_rows, max_lines)
                i = j
                continue

            # Alert / Callout detection (> [!NOTE], > [!TIP], etc.)
            alert_m = re.match(r"^>\s*\[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION)\]\s*(.*)", line, re.IGNORECASE)
            if alert_m:
                kind = alert_m.group(1).upper()
                init_c = alert_m.group(2).strip()
                alert_body = [init_c] if init_c else []
                j = i + 1
                while j < len(lines) and re.match(r"^>\s*(.*)", lines[j]):
                    sm = re.match(r"^>\s*(.*)", lines[j])
                    alert_body.append(sm.group(1) if sm else "")
                    j += 1
                cls._insert_alert_block(buffer, view, kind, alert_body, max_lines)
                i = j
                continue

            # Horizontal rule (--- or *** or ___)
            if re.match(r"^\s*[-*_]{3,}\s*$", line):
                cls.insert_text(buffer, view, "─" * min(cls.BOX_WIDTH - 4, 62) + "\n", "reply_hr", max_lines)
                i += 1
                continue

            # Checklist / Task list item (- [ ] or - [x])
            task_m = re.match(r"^(\s*[-*•])\s+\[([ xX])\]\s+(.*)", line)
            if task_m:
                pfx = task_m.group(1)
                checked = task_m.group(2).lower() == "x"
                content = task_m.group(3)
                indent = " " * max(0, len(pfx) - 1)
                if checked:
                    cls.insert_text(buffer, view, f"{indent}☑ ", "task_checked", max_lines)
                    cls._insert_inline_tokens(buffer, view, content, "reply_quote", max_lines)
                else:
                    cls.insert_text(buffer, view, f"{indent}☐ ", "task_unchecked", max_lines)
                    cls._insert_inline_tokens(buffer, view, content, "reply_text", max_lines)
                cls.insert_text(buffer, view, "\n", "reply_text", max_lines)
                i += 1
                continue

            # Heading 1 (# Title)
            if re.match(r"^#\s+", line):
                content = re.sub(r"^#\s+", "", line).strip()
                cls._insert_inline_tokens(buffer, view, content, "reply_h1", max_lines)
                cls.insert_text(buffer, view, "\n", "reply_h1", max_lines)
                i += 1
                continue

            # Heading 2 (## Title)
            if re.match(r"^##\s+", line):
                content = re.sub(r"^##\s+", "", line).strip()
                cls._insert_inline_tokens(buffer, view, content, "reply_h2", max_lines)
                cls.insert_text(buffer, view, "\n", "reply_h2", max_lines)
                i += 1
                continue

            # Heading 3 (### Title)
            if re.match(r"^###\s+", line):
                content = re.sub(r"^###\s+", "", line).strip()
                cls._insert_inline_tokens(buffer, view, content, "reply_h3", max_lines)
                cls.insert_text(buffer, view, "\n", "reply_h3", max_lines)
                i += 1
                continue

            # Heading 4+ (#### Title)
            if re.match(r"^####+\s+", line):
                content = re.sub(r"^####+\s+", "", line).strip()
                cls._insert_inline_tokens(buffer, view, content, "reply_bold", max_lines)
                cls.insert_text(buffer, view, "\n", "reply_text", max_lines)
                i += 1
                continue

            # Blockquote (> Quote)
            if re.match(r"^>\s*", line):
                content = re.sub(r"^>\s*", "", line)
                cls.insert_text(buffer, view, "┃ ", "reply_hdr", max_lines)
                cls._insert_inline_tokens(buffer, view, content, "reply_quote", max_lines)
                cls.insert_text(buffer, view, "\n", "reply_quote", max_lines)
                i += 1
                continue

            # Bullet or numbered list item
            bullet_match = re.match(r"^(\s*)([-*•]|\d+\.)\s+(.*)", line)
            if bullet_match:
                indent_ws = bullet_match.group(1)
                marker = bullet_match.group(2)
                content = bullet_match.group(3)
                pretty_marker = "•" if marker in ("-", "*", "•") else marker
                cls.insert_text(buffer, view, f"{indent_ws}{pretty_marker} ", "reply_bullet", max_lines)
                cls._insert_inline_tokens(buffer, view, content, "reply_text", max_lines)
                cls.insert_text(buffer, view, "\n", "reply_text", max_lines)
                i += 1
                continue

            # Regular text line with inline bold / code parsing
            if line:
                cls._insert_inline_tokens(buffer, view, line, "reply_text", max_lines)
            cls.insert_text(buffer, view, "\n", "reply_text", max_lines)
            i += 1

        # Flush unclosed code block if response finished without trailing fence
        if in_code_block and code_block_lines:
            cls._insert_code_editor_block(buffer, view, code_lang, code_block_lines, max_lines)

    @classmethod
    def _insert_inline_tokens(
        cls,
        buffer: Gtk.TextBuffer,
        view: Optional[Gtk.TextView],
        line: str,
        base_tag: str,
        max_lines: int = 5000,
    ) -> None:
        """Parses and renders inline bold-italics, bold, code, strikethrough, italics, and links."""
        pattern = re.compile(
            r"(\*\*\*[^*]+\*\*\*|___[^_]+___|`[^`]+`|\*\*[^*]+\*\*|~~[^~]+~~|\[[^\]]+\]\([^)]+\)|\*[^*]+\*|_[^_]+_)"
        )
        parts = pattern.split(line)
        for part in parts:
            if not part:
                continue
            if (part.startswith("***") and part.endswith("***") and len(part) >= 6) or (
                part.startswith("___") and part.endswith("___") and len(part) >= 6
            ):
                cls.insert_text(buffer, view, part[3:-3], "reply_bold_italic", max_lines)
            elif part.startswith("`") and part.endswith("`") and len(part) >= 2:
                cls.insert_text(buffer, view, f" {part[1:-1]} ", "reply_inline_code", max_lines)
            elif part.startswith("**") and part.endswith("**") and len(part) >= 4:
                cls.insert_text(buffer, view, part[2:-2], "reply_bold", max_lines)
            elif part.startswith("~~") and part.endswith("~~") and len(part) >= 4:
                cls.insert_text(buffer, view, part[2:-2], "reply_strikethrough", max_lines)
            elif part.startswith("[") and "](" in part and part.endswith(")"):
                m_link = re.match(r"^\[([^\]]+)\]\(([^)]+)\)$", part)
                if m_link:
                    lbl, target = m_link.groups()
                    cls.insert_text(buffer, view, lbl, "reply_link", max_lines)
                else:
                    cls.insert_text(buffer, view, part, base_tag, max_lines)
            elif (part.startswith("*") and part.endswith("*") and len(part) >= 3) or (
                part.startswith("_") and part.endswith("_") and len(part) >= 3
            ):
                cls.insert_text(buffer, view, part[1:-1], "reply_italic", max_lines)
            else:
                cls.insert_text(buffer, view, part, base_tag, max_lines)

    @classmethod
    def insert_response_block(
        cls,
        buffer: Gtk.TextBuffer,
        view: Optional[Gtk.TextView],
        text: str,
        elapsed: Optional[float] = None,
    ) -> None:
        """Renders a complete, framed agent response (header + body + footer)."""
        body = (text or "").strip()
        if not body:
            return
        prev_suppress = getattr(buffer, "_suppress_autoscroll", False)
        buffer._suppress_autoscroll = True
        try:
            cls.insert_response_header(buffer, view, elapsed)
            cls.insert_formatted_reply(buffer, view, body)
            cls.insert_response_footer(buffer, view)
        finally:
            buffer._suppress_autoscroll = prev_suppress
        if view and not prev_suppress:
            cls.scroll_to_bottom(view, buffer)

    @classmethod
    def insert_status(
        cls,
        buffer: Gtk.TextBuffer,
        view: Optional[Gtk.TextView],
        ok: bool,
        exit_code: Optional[int] = None,
        elapsed: Optional[float] = None,
        detail: str = "",
    ) -> None:
        """Renders the terminal exit status line: `✓ Completed · exit 0 · 1.24s`."""
        parts = ["✓ Completed" if ok else "✗ Failed"]
        if detail:
            parts.append(detail)
        if exit_code is not None:
            parts.append(f"exit {exit_code}")
        if elapsed is not None:
            parts.append(f"{elapsed:.2f}s")
        cls._ensure_blank_line(buffer, view, "status_ok" if ok else "status_err")
        cls.insert_text(
            buffer,
            view,
            " · ".join(parts) + "\n\n",
            "status_ok" if ok else "status_err",
        )

    @classmethod
    def _get_os_info(cls) -> str:
        """Returns detected OS name and variant (e.g. Fedora Linux (Workstation Edition))."""
        try:
            import platform
            info = platform.freedesktop_os_release()
            name = info.get("NAME", "Linux")
            variant = info.get("VARIANT", "")
            if variant and variant not in name:
                return f"{name} ({variant})"
            return info.get("PRETTY_NAME", name)
        except Exception:
            try:
                import platform
                sys_name = platform.system()
                return "Linux" if sys_name == "Linux" else sys_name
            except Exception:
                return "Linux"

    @classmethod
    def _create_logo_widget(cls) -> Gtk.DrawingArea:
        """Creates a pixel-crisp OpenCode-style MadCoder block logo widget."""
        grid = cls.LOGO_GRID
        rows = len(grid)
        cols = len(grid[0]) if rows else 0
        cell_w, cell_h = 9, 10
        rgba_map = {
            "G": (128 / 255.0, 128 / 255.0, 128 / 255.0, 1.0),
            "g": (44 / 255.0, 44 / 255.0, 44 / 255.0, 1.0),
            "W": (1.0, 1.0, 1.0, 1.0),
            "w": (74 / 255.0, 74 / 255.0, 74 / 255.0, 1.0),
        }

        area = Gtk.DrawingArea()
        area.set_content_width(cols * cell_w)
        area.set_content_height(rows * cell_h)
        area.set_halign(Gtk.Align.CENTER)
        area.set_valign(Gtk.Align.CENTER)

        def _draw(_widget, cr, width: int, height: int) -> None:
            if cols <= 0 or rows <= 0 or width <= 0 or height <= 0:
                return
            cw = width / float(cols)
            ch = height / float(rows)
            for ry, line in enumerate(grid):
                y0 = round(ry * ch)
                y1 = round((ry + 1) * ch)
                for cx, code in enumerate(line):
                    rgba = rgba_map.get(code)
                    if rgba is not None:
                        x0 = round(cx * cw)
                        x1 = round((cx + 1) * cw)
                        cr.set_source_rgba(*rgba)
                        cr.rectangle(x0, y0, max(1, x1 - x0), max(1, y1 - y0))
                        cr.fill()

        area.set_draw_func(_draw)
        return area

    @classmethod
    def print_welcome_banner(
        cls,
        buffer: Gtk.TextBuffer,
        view: Optional[Gtk.TextView],
        cwd: str,
        mode_id: str,
        model_name: str,
    ) -> None:
        """Prints centered welcoming banner with OpenCode-style MadCoder block logo and session info."""
        cls.setup_tags(buffer)
        tt = buffer.get_tag_table()
        was_empty = buffer.get_char_count() == 0

        user = getpass.getuser() or os.getenv("USER", "user")
        home = os.path.expanduser("~")
        cwd = cwd or os.getcwd()
        short_cwd = "~" + cwd[len(home):] if cwd.startswith(home) else cwd
        os_info = cls._get_os_info()

        mode_info = AVAILABLE_MODES.get(
            mode_id,
            AVAILABLE_MODES.get("auto", {"name": "Auto Mode", "short_name": "Auto"})
        )
        mode_name = mode_info.get("name", "Auto Mode")
        dropdown_label = mode_info.get("short_name", (mode_id or "Auto").capitalize())
        model_display = model_name or DEFAULT_MODEL_NAME

        # 1. Leading newline & Centered OpenCode-style MadCoder Block Logo
        cls.insert_text(buffer, view, "\n")
        tag_center = tt.lookup("banner_ascii_center")
        if view is not None:
            anchor = buffer.create_child_anchor(buffer.get_end_iter())
            it_start = buffer.get_iter_at_child_anchor(anchor)
            it_end = it_start.copy()
            it_end.forward_char()
            if tag_center:
                buffer.apply_tag(tag_center, it_start, it_end)
            view.add_child_at_anchor(cls._create_logo_widget(), anchor)
            cls.insert_text(buffer, view, "\n")
        else:
            for row_cells in cls._build_halfblock_rows():
                end_iter = buffer.get_end_iter()
                if tag_center:
                    buffer.insert_with_tags(end_iter, "\u2800", tag_center)
                else:
                    buffer.insert(end_iter, "\u2800")
                for ch, fg_hex, bg_hex in row_cells:
                    end_iter = buffer.get_end_iter()
                    tags = [tag_center] if tag_center else []
                    if fg_hex or bg_hex:
                        tag_name = f"logo_px_{fg_hex or 'none'}_{bg_hex or 'none'}"
                        px_tag = tt.lookup(tag_name)
                        if px_tag is None:
                            px_tag = Gtk.TextTag(name=tag_name)
                            px_tag.set_property("family", "monospace")
                            if fg_hex:
                                px_tag.set_property("foreground", fg_hex)
                            if bg_hex:
                                px_tag.set_property("background", bg_hex)
                            tt.add(px_tag)
                        tags.append(px_tag)
                    if tags:
                        buffer.insert_with_tags(end_iter, ch, *tags)
                    else:
                        buffer.insert(end_iter, ch)
                end_iter = buffer.get_end_iter()
                if tag_center:
                    buffer.insert_with_tags(end_iter, "\u2800\n", tag_center)
                else:
                    buffer.insert(end_iter, "\u2800\n")

        # 2. Separator divider rule
        divider = "─" * cls.BOX_WIDTH + "\n"
        cls.insert_text(buffer, view, "\n")
        cls.insert_text(buffer, view, divider, "banner_center_divider")

        # 3. Centered OS & Session Environment Details
        cls.insert_text(buffer, view, f"{os_info} • Antigravity 2.0\n", "banner_center_info")
        cls.insert_text(buffer, view, f"Connected as {user} • Working Directory: {short_cwd}\n", "banner_center_info")
        cls.insert_text(
            buffer,
            view,
            f"Active Mode: {mode_name} ({model_display}) • Dropdown [ {dropdown_label}  ▼ ]\n\n",
            "banner_center_info",
        )

        if was_empty and view is not None:
            cls._enable_welcome_centering(buffer, view)

    @classmethod
    def _enable_welcome_centering(cls, buffer: Gtk.TextBuffer, view: Gtk.TextView) -> None:
        """Keeps the welcome banner vertically centered in the terminal until other output arrives."""
        buffer._welcome_centering = True
        buffer._welcome_char_count = buffer.get_char_count()

        if not getattr(buffer, "_welcome_buf_hooked", False):
            buffer._welcome_buf_hooked = True

            def _on_buf_changed(buf):
                if getattr(buf, "_welcome_centering", False):
                    if buf.get_char_count() != getattr(buf, "_welcome_char_count", -1):
                        buf._welcome_centering = False
                        target_view = getattr(buf, "_welcome_view", None)
                        if target_view is not None:
                            target_view.set_top_margin(12)

            buffer.connect("changed", _on_buf_changed)
        buffer._welcome_view = view

        if not getattr(view, "_welcome_view_hooked", False):
            view._welcome_view_hooked = True
            view._welcome_center_pending = False

            def _schedule_center(*_args):
                buf = view.get_buffer()
                if not buf or not getattr(buf, "_welcome_centering", False):
                    return
                if getattr(view, "_welcome_center_pending", False):
                    return
                view._welcome_center_pending = True

                def _apply():
                    view._welcome_center_pending = False
                    cls._update_welcome_vertical_center(view.get_buffer(), view)
                    return False

                GLib.idle_add(_apply)

            def _bind_vadj(adj):
                if not adj or getattr(adj, "_welcome_adj_hooked", False):
                    return
                adj._welcome_adj_hooked = True
                adj.connect("notify::page-size", _schedule_center)
                adj.connect("changed", _schedule_center)

            _bind_vadj(view.get_vadjustment())
            view.connect("notify::vadjustment", lambda v, _pspec: (_bind_vadj(v.get_vadjustment()), _schedule_center()))
            view.connect("map", _schedule_center)

        cls._update_welcome_vertical_center(buffer, view)
        GLib.idle_add(lambda: (cls._update_welcome_vertical_center(buffer, view), False)[1])

    @classmethod
    def _update_welcome_vertical_center(
        cls,
        buffer: Optional[Gtk.TextBuffer],
        view: Optional[Gtk.TextView],
    ) -> None:
        """Sets top_margin on view so the welcome block sits vertically centered in the viewport."""
        if not buffer or not view or not getattr(buffer, "_welcome_centering", False):
            return

        viewport_h = 0.0
        adj = view.get_vadjustment()
        if adj:
            viewport_h = float(adj.get_page_size() or 0.0)
        if viewport_h <= 1.0:
            parent = view.get_parent()
            if parent:
                viewport_h = float(parent.get_height() or 0.0)
        if viewport_h <= 1.0:
            viewport_h = float(view.get_height() or 0.0)
        if viewport_h <= 1.0:
            return

        try:
            start_iter = buffer.get_start_iter()
            end_iter = buffer.get_end_iter()
            text = buffer.get_slice(start_iter, end_iter, True)
            lines = text.splitlines()
            non_empty = [i for i, line in enumerate(lines) if line.strip()]
            if not non_empty:
                return
            first_idx, last_idx = non_empty[0], non_empty[-1]

            res_first = buffer.get_iter_at_line(first_idx)
            it_first = res_first.iter if hasattr(res_first, "iter") else (
                res_first[1] if isinstance(res_first, (tuple, list)) else res_first
            )
            res_last = buffer.get_iter_at_line(last_idx)
            it_last = res_last.iter if hasattr(res_last, "iter") else (
                res_last[1] if isinstance(res_last, (tuple, list)) else res_last
            )

            r_first = view.get_iter_location(it_first)
            r_last = view.get_iter_location(it_last)
            content_top = float(r_first.y)
            content_bottom = float(r_last.y + r_last.height)
            content_h = max(0.0, content_bottom - content_top)
            if content_h <= 0.0:
                return

            new_top_margin = max(12, int(round((viewport_h - content_h) / 2.0 - content_top)))
            if abs(view.get_top_margin() - new_top_margin) > 1:
                view.set_top_margin(new_top_margin)
        except Exception:
            pass

    @classmethod
    def get_slash_help(cls) -> str:
        """Returns comprehensive help text for slash commands and modes."""
        title = "ANTIGRAVITY (AGY) & EXECUTION MODES GUIDE"
        width = 81
        inner = width - 2
        pad = max(0, inner - len(title))
        left, right = pad // 2, pad - pad // 2
        header = (
            "╔" + "═" * inner + "╗\n"
            "║" + " " * left + title + " " * right + "║\n"
            "╚" + "═" * inner + "╝\n\n"
        )
        return (
            header +
            "[EXECUTION MODES] (Selectable via Dropdown [ Mode ▾ ]):\n"
            "  • Auto Mode (--mode auto)              Autonomous tool execution without prompts\n"
            "  • Plan Mode (--mode plan)              Strategic roadmap & architecture planning\n"
            "  • Accept-Edits (--mode accept-edits)   Automatically applies code modifications\n"
            "  • Interactive Mode                     Prompts for manual approvals before executing\n"
            "  • Linux Bash Shell                     Direct execution in native /bin/bash\n\n"
            "[CORE REASONING & MODES] (/):\n"
            "  • /plan <goal>            Generate step-by-step architecture & implementation plan\n"
            "  • /boost <prompt>         Engage deep reasoning, multiple perspectives & verification\n"
            "  • /grill-me <prompt>      Interactive interview to clarify requirements & design decisions\n"
            "  • /goal <objective>       Autonomous long-running task with self-reflection until done\n"
            "  • /auto <task>            Autonomous execution without tool confirmation prompts\n"
            "  • /accept-edits           Approve and auto-apply all file modifications & code writes\n\n"
            "[AUTONOMOUS AGENTS & AUTOMATION] (/):\n"
            "  • /autofix <goal>         Auto-create/edit code, run app, open Helium, test & fix bugs\n"
            "  • /call                   Initiate two-way live voice call with real-time audio & kill-switch\n"
            "  • /voice                  Alias for /call: start live voice server & launch call UI\n"
            "  • /agents                 Inspect available custom agents, subagents & personas\n"
            "  • /teamwork <task>        Deploy multiple autonomous subagents collaborating as a team\n"
            "  • /browser [inspect] <url> Open URL in Helium (CDP) and check console/network/DOM errors\n"
            "  • /preview [url]          Open in-app WebKit website preview with Picture-in-Picture live stream\n"
            "  • /schedule <cron>        Set timer or cron schedule for instructions\n"
            "  • /skills                 List all active skills and dynamic capabilities in agy\n"
            "  • /learn <rule>           Persist habits, project conventions & custom rules to memory\n\n"
            "[CODE INTELLIGENCE & GIT] (/):\n"
            "  • /review [files]         Inspect modified files, staged diffs & code quality audit\n"
            "  • /test [file/suite]      Run test runners with automatic error capture\n"
            "  • /git status             Run git commands directly with formatted output\n"
            "  • /resume [id]            Resume an existing Antigravity conversation session\n\n"
            "[ENVIRONMENT & UTILITIES] (/):\n"
            "  • /status                 Display active model, workspace, and account details\n"
            "  • /model [id]             Open model selector dialog or switch active AI model\n"
            "  • /settings               Open organized Settings (Fonts, Workspace, Integrations)\n"
            "  • /update                 Check and install latest updates directly from GitHub\n"
            "  • /font [fetch|search|pt] Manage downloaded fonts, search fetcher & terminal font\n"
            "  • /accounts               Open multi-account manager dialog\n"
            "  • /switch <email>         Switch active Google Antigravity account\n"
            "  • /clear                  Clear terminal playground screen\n\n"
            "[DIRECTORY NAVIGATION]:\n"
            "  • cd <path>               Change active directory (cd ~, cd -, cd relative/path)\n"
            "  • pwd                     Print current working directory\n"
        )

    @classmethod
    def render_transcript(
        cls,
        buffer: Gtk.TextBuffer,
        view: Optional[Gtk.TextView],
        transcript_path: str,
        conv_id: str,
        prompt: str = "",
    ) -> bool:
        """
        Loads and renders all conversation turns (user requests, thinking blocks,
        tool writes/diffs/commands, tool outputs, and agent replies) into the terminal.
        """
        if not buffer or not os.path.exists(transcript_path):
            return False

        # Prefer transcript_full.jsonl if available to avoid truncated fields
        if transcript_path.endswith("transcript.jsonl"):
            full_cand = transcript_path[:-16] + "transcript_full.jsonl"
            if os.path.exists(full_cand) and os.path.getsize(full_cand) > 0:
                transcript_path = full_cand

        cls.setup_tags(buffer)
        buffer.set_text("")

        short_id = conv_id[:8]
        display_prompt = prompt if prompt else f"Session {short_id}"
        cls.insert_text(buffer, view, f"[Session · {short_id} · Restored from transcript]\n", "system")
        cls.insert_text(buffer, view, f"› {display_prompt}\n", "prompt")
        cls.insert_text(buffer, view, "\n" + cls._rule() + "\n", "diff_chunk_hdr")

        has_content = False
        tracker: Optional[ActivityTracker] = None
        try:
            with open(transcript_path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        step_dict = json.loads(line)
                    except Exception:
                        continue

                    step_type = step_dict.get("type", "")

                    # 1. User Input Turn
                    if step_type == "USER_INPUT":
                        if tracker is not None:
                            cls.finish_activity_tracker(tracker)
                            tracker = None
                        content = step_dict.get("content", "")
                        if "<USER_REQUEST>" in content:
                            content = content.split("<USER_REQUEST>")[1].split("</USER_REQUEST>")[0]
                        clean_prompt = re.sub(r"<[^>]+>", "", content).strip()
                        if clean_prompt:
                            cls.insert_prompt(buffer, view, clean_prompt)
                            cls.insert_text(buffer, view, "\n", "prompt")
                            has_content = True

                    # 2. Planner / Agent Execution Turn
                    elif step_type == "PLANNER_RESPONSE":
                        thinking = cls.clean_text(step_dict.get("thinking", "")).strip()
                        tool_calls = step_dict.get("tool_calls", [])
                        resp = cls.clean_text(step_dict.get("content", "")).strip()

                        if (thinking or tool_calls) and tracker is None:
                            tracker = cls.begin_activity_tracker(
                                buffer, view, collapsed_default=True, show_placeholder=False, store_details=False
                            )

                        # Agent Thinking
                        if thinking:
                            th_preview = " ".join(thinking.splitlines()[0].split())[:64]
                            cls.add_activity_item_step(
                                tracker,
                                "thought",
                                th_preview,
                                lambda th=thinking: cls.insert_thinking_block(buffer, view, th),
                                title="Thought",
                                merge=False,
                            )
                            has_content = True

                        # Tool Calls
                        for tc in tool_calls:
                            name = tc.get("name", "")
                            args = tc.get("args", {})
                            if name == "write_file":
                                path = cls.clean_text(args.get("Path", "file"))
                                c = cls.clean_text(args.get("Content", ""))
                                # If c was truncated or empty, fallback to reading actual file from disk if present
                                if (not c or len(c) >= 1900) and os.path.exists(path) and os.path.isfile(path):
                                    try:
                                        with open(path, "r", encoding="utf-8", errors="replace") as f_disk:
                                            c = f_disk.read(200000)
                                    except Exception:
                                        pass
                                fn = os.path.basename(path) or path
                                cls.add_activity_item_step(
                                    tracker,
                                    "wrote",
                                    fn,
                                    lambda p=path, body=c: cls.insert_code_write(buffer, view, p, body),
                                    title="Wrote",
                                )
                            elif name == "edit_file":
                                from core.runner import extract_edit_pairs
                                path = cls.clean_text(args.get("Path", args.get("path", args.get("file_path", "file"))))
                                edit_pairs = extract_edit_pairs(args)
                                tgt, rpl = edit_pairs[0] if edit_pairs else ("", "")
                                start_ln = args.get("_start_line")
                                fn = os.path.basename(path) or path
                                cls.add_activity_item_step(
                                    tracker,
                                    "edited",
                                    fn,
                                    lambda p=path, t=tgt, r=rpl, sl=start_ln, ep=edit_pairs: cls.insert_code_diff(
                                        buffer, view, p, t, r, sl, edits=ep or None
                                    ),
                                    title="Edited",
                                )
                            elif name == "read_file":
                                path = cls.clean_text(args.get("Path", "file"))
                                start_ln = cls.clean_text(args.get("StartLine", 1))
                                fn = os.path.basename(path) or path
                                cls.add_activity_item_step(
                                    tracker,
                                    "explored",
                                    fn,
                                    lambda p=path, sl=start_ln: cls.insert_tool_line(buffer, view, f"Check File: {p} (Ln {sl})"),
                                    title="Explored",
                                )
                            elif name == "run_command":
                                cmd = cls.clean_text(args.get("CommandLine", ""))
                                cmd_short = " ".join(cmd.split())[:48]
                                cls.add_activity_item_step(
                                    tracker,
                                    "ran",
                                    cmd_short or "command",
                                    lambda c_str=cmd: cls.insert_tool_line(buffer, view, f"Run: $ {c_str}"),
                                    title="Ran",
                                )
                            else:
                                cls.add_activity_item_step(
                                    tracker,
                                    "tool",
                                    name,
                                    lambda n=name: cls.insert_tool_line(buffer, view, f"Tool: {n}"),
                                    title=name,
                                    merge=False,
                                )
                            has_content = True

                        # Agent Final Response (or intermediate narration if tool_calls present)
                        if resp:
                            if tool_calls and tracker is not None:
                                cls.add_activity_narration(tracker, resp)
                            else:
                                if tracker is not None:
                                    cls.finish_activity_tracker(tracker)
                                    tracker = None
                                cls.insert_response_block(buffer, view, resp)
                            has_content = True

                    # 3. Tool / Command Execution Output
                    elif step_type == "GENERIC":
                        out = step_dict.get("content", "").strip()
                        if out:
                            lines = out.splitlines()
                            if len(lines) > 20:
                                preview = "\n".join(lines[:20]) + f"\n... ({len(lines) - 20} more output lines) ...\n\n"
                            else:
                                preview = out + "\n\n"
                            if tracker is None:
                                tracker = cls.begin_activity_tracker(
                                    buffer, view, collapsed_default=True, show_placeholder=False, store_details=False
                                )
                            cls.add_activity_output(
                                tracker,
                                lambda p=preview: cls.insert_text(buffer, view, p, "tool_out"),
                            )
                            has_content = True

        except Exception as exc:
            cls.insert_text(buffer, view, f"[Error] Error parsing conversation log: {exc}\n\n", "stderr")
        finally:
            if tracker is not None:
                cls.finish_activity_tracker(tracker)
                tracker = None

        if not has_content:
            cls.insert_text(buffer, view, "[Info] No message history recorded in this session transcript.\n\n", "banner_center_hint")

        if view:
            cls.scroll_to_bottom(view, buffer, force=True)
        return True
