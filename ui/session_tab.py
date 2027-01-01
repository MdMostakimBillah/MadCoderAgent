#!/usr/bin/env python3
"""
ui.session_tab - Session Tab Data Model & Buffer Management
===========================================================
Holds all per-tab terminal, input, process, and code viewer state.
Includes buffer size limits to prevent runaway memory usage during large outputs.
"""

from dataclasses import dataclass, field as dc_field
from typing import Optional, List
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("GLib", "2.0")
from gi.repository import GLib, Gtk


@dataclass
class SessionTab:
    """All state that belongs to one browser-style session tab."""
    tab_id: int
    label: str
    term_view: object = None          # Gtk.TextView
    term_buffer: object = None        # Gtk.TextBuffer
    term_scroll: object = None        # Gtk.ScrolledWindow
    container: object = None          # Gtk.Box (overall session container)
    session_paned: object = None      # Gtk.Paned (splits Terminal & Code Viewer)
    code_viewer: object = None        # AgentCodeViewer (live file viewer)
    session_overlay: object = None    # Gtk.Overlay (PiP live streaming canvas)
    terminal_canvas: object = None    # Gtk.Box (terminal container)
    pip_card: object = None           # PipTerminalCard (movable floating live stream terminal)
    pip_view: object = None           # Gtk.TextView in PiP
    pip_status_lbl: object = None     # Gtk.Label in PiP
    view_mode: str = "terminal"       # "terminal", "pip", "split"
    tab_row: object = None            # Gtk.Box (the row in the left sidebar)
    tab_btn: object = None            # the button inside the row
    close_btn: object = None          # the close button
    tab_lbl: object = None            # Gtk.Label
    tab_status_badge: object = None   # Gtk.Label (shows Active when busy)
    conversation_id: Optional[str] = None # Independent conversation session ID
    cmd_history: list = dc_field(default_factory=list)
    history_index: int = -1
    active_process: object = None     # Independent subprocess.Popen
    active_thread: object = None      # Independent worker thread
    breadcrumb_lbl: object = None
    breadcrumb_ico: object = None
    status_mode_lbl: object = None
    status_state_lbl: object = None

    # Input dock for this session
    input_dock: object = None
    chat_entry: object = None
    send_btn: object = None
    stop_btn: object = None
    mode_btn: object = None
    mode_btn_icon: object = None
    mode_btn_lbl: object = None
    mode_popover: object = None
    dock_spinner: object = None
    fetch_btn: object = None
    attached_files_box: object = None
    attached_files: list = dc_field(default_factory=list)

    # Per-session execution and thinking animation state
    is_busy: bool = False
    anim_timer_id: Optional[int] = None
    anim_phase: int = 0
    anim_start_time: float = 0.0
    anim_mark: object = None
    anim_active: bool = False
    response_hdr_printed: bool = False
    tokens_streamed: int = 0
    code_anim_timer_id: Optional[int] = None
    code_anim_active: bool = False
    cursor_mark: object = None
    user_locked_split: bool = False
    last_agent_file: Optional[str] = None
    workspace_layout: object = None

    def append_output(self, text: str, max_lines: int = 5000):
        """
        Thread-safe helper to append text to the session's buffer.
        Clamps the buffer to `max_lines` to ensure lightweight memory footprint.
        """
        if not self.term_buffer:
            return

        end_iter = self.term_buffer.get_end_iter()
        self.term_buffer.insert(end_iter, text)

        # Buffer trim protection against runaway terminal outputs
        try:
            line_count = self.term_buffer.get_line_count()
            if line_count > max_lines:
                excess = line_count - max_lines
                start_iter = self.term_buffer.get_start_iter()
                res = self.term_buffer.get_iter_at_line(excess)
                cut_iter = res.iter if hasattr(res, "iter") else (res[1] if isinstance(res, (tuple, list)) else res)
                self.term_buffer.delete(start_iter, cut_iter)
        except Exception:
            pass

    def scroll_to_bottom(self, force: bool = False):
        """Scrolls this session terminal completely to the bottom (latest prompt and response)."""
        if self.term_view:
            from ui.terminal_renderer import TerminalRenderer
            TerminalRenderer.scroll_to_bottom(self.term_view, self.term_buffer, force=force)
        if self.pip_card and hasattr(self.pip_card, "scroll_to_bottom"):
            self.pip_card.scroll_to_bottom()

    def set_view_mode(self, mode: str, user_initiated: bool = False):
        """Toggles between 'terminal' (full terminal), 'pip' (full code + draggable live stream), and 'split'."""
        self.view_mode = mode
        if self.workspace_layout:
            if mode == "split":
                if user_initiated:
                    self.user_locked_split = True
                self.workspace_layout.set_section_visible("terminal", True)
                self.workspace_layout.set_section_visible("code_viewer", True)
                if self.pip_card:
                    self.pip_card.set_visible(False)
            elif mode == "pip":
                if user_initiated:
                    self.user_locked_split = False
                self.workspace_layout.set_section_visible("terminal", False)
                self.workspace_layout.set_section_visible("code_viewer", True)
                if self.pip_card:
                    self.pip_card.set_visible(True)
                    if hasattr(self.pip_card, "position_default_bottom_right") and not getattr(self.pip_card, "_initial_positioned", False):
                        GLib.idle_add(self.pip_card.position_default_bottom_right)
                    if hasattr(self.pip_card, "scroll_to_bottom"):
                        self.pip_card.scroll_to_bottom()
            elif mode == "terminal":
                if user_initiated:
                    self.user_locked_split = False
                self.workspace_layout.set_section_visible("terminal", True)
                self.workspace_layout.set_section_visible("code_viewer", False)
                if self.pip_card:
                    self.pip_card.set_visible(False)

        if mode == "split":
            if user_initiated:
                self.user_locked_split = True
            if self.terminal_canvas:
                self.terminal_canvas.set_visible(True)
            if self.code_viewer:
                self.code_viewer.set_visible(True)
            if self.session_paned:
                w = self.session_paned.get_width()
                pos = max(350, int(w * 0.5)) if w > 500 else 550
                self.session_paned.set_position(pos)
            if self.pip_card:
                self.pip_card.set_visible(False)
        elif mode == "pip":
            if user_initiated:
                self.user_locked_split = False
            if self.terminal_canvas:
                self.terminal_canvas.set_visible(False)
            if self.code_viewer:
                self.code_viewer.set_visible(True)
            if self.pip_card:
                self.pip_card.set_visible(True)
                if hasattr(self.pip_card, "position_default_bottom_right") and not getattr(self.pip_card, "_initial_positioned", False):
                    GLib.idle_add(self.pip_card.position_default_bottom_right)
                if hasattr(self.pip_card, "scroll_to_bottom"):
                    self.pip_card.scroll_to_bottom()
        elif mode == "terminal":
            if user_initiated:
                self.user_locked_split = False
            if self.terminal_canvas:
                self.terminal_canvas.set_visible(True)
            if self.code_viewer:
                self.code_viewer.set_visible(False)
            if self.pip_card:
                self.pip_card.set_visible(False)

        if mode in ("terminal", "split"):
            GLib.idle_add(self.scroll_to_bottom)

    def cleanup_timers(self):
        """Safely stops active animation timers."""
        if self.anim_timer_id:
            try:
                GLib.source_remove(self.anim_timer_id)
            except Exception:
                pass
            self.anim_timer_id = None
            self.anim_active = False

        if self.code_anim_timer_id:
            try:
                GLib.source_remove(self.code_anim_timer_id)
            except Exception:
                pass
            self.code_anim_timer_id = None
            self.code_anim_active = False
