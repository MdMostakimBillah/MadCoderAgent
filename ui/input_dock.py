#!/usr/bin/env python3
"""
ui.input_dock - Libadwaita Authentic Minimal Input Dock
======================================================
Modern, flat pill-style dock containing:
- Integrated mode selector trigger
- File attachment badges
- Command history navigation (Up/Down arrow keys)
- Responsive Send and Stop action buttons
- Real-time animated Gtk.Spinner
"""

from typing import Callable, List, Optional
import os

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("GLib", "2.0")
from gi.repository import Gdk, GLib, Gtk

from core.config import AVAILABLE_MODES
from ui.clipboard_attach import (
    build_attachment_pill,
    install_drop_target,
    install_entry_paste_support,
)


class InputDock(Gtk.Box):
    """Pill-shaped input dock with embedded mode trigger, entry, and execution controls."""

    def __init__(
        self,
        on_send: Callable[[str], None],
        on_stop: Callable[[], None],
        on_mode_trigger: Callable[[Gtk.Widget], None],
        on_import_files: Optional[Callable[[], None]] = None,
        on_busy_change: Optional[Callable[[bool, str], None]] = None,
        on_attachments_change: Optional[Callable[[List[str]], None]] = None,
    ):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.add_css_class("input-dock")
        self.set_hexpand(True)
        self.set_halign(Gtk.Align.FILL)
        self.set_valign(Gtk.Align.END)
        self.set_margin_bottom(0)
        self.on_send = on_send
        self.on_stop = on_stop
        self.on_mode_trigger = on_mode_trigger
        self.on_import_files = on_import_files
        self.on_busy_change = on_busy_change
        self.on_attachments_change = on_attachments_change

        self.cmd_history: List[str] = []
        self.history_index: int = -1
        self.attached_files: List[str] = []

        # 1. Attached Files Box (wraps cleanly when multiple screenshots/docs are pasted)
        self.attached_files_box = Gtk.FlowBox()
        self.attached_files_box.add_css_class("attached-flowbox")
        self.attached_files_box.set_selection_mode(Gtk.SelectionMode.NONE)
        self.attached_files_box.set_homogeneous(False)
        self.attached_files_box.set_row_spacing(4)
        self.attached_files_box.set_column_spacing(6)
        self.attached_files_box.set_max_children_per_line(12)
        self.attached_files_box.set_margin_bottom(6)
        self.attached_files_box.set_visible(False)
        self.attached_files_box.set_hexpand(True)
        self.append(self.attached_files_box)

        # 2. Main Pill Container
        self.pill_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.pill_box.add_css_class("dock-pill-entry")
        self.pill_box.set_hexpand(True)
        self.pill_box.set_margin_bottom(8)
        # Force geometric center alignment — prevents GTK4 baseline-pull on text widgets
        self.pill_box.set_baseline_position(Gtk.BaselinePosition.CENTER)

        # ── Left: Mode Trigger Button ──────────────────────────────────────
        self.mode_btn = Gtk.Button()
        self.mode_btn.add_css_class("mode-badge-btn")
        self.mode_btn.set_valign(Gtk.Align.CENTER)
        self.mode_btn.set_margin_start(2)

        mode_btn_content = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=5)
        mode_btn_content.set_valign(Gtk.Align.CENTER)
        mode_btn_content.set_halign(Gtk.Align.CENTER)
        self.mode_btn_icon = Gtk.Image.new_from_icon_name("system-run-symbolic")
        self.mode_btn_icon.set_pixel_size(14)
        self.mode_btn_icon.set_valign(Gtk.Align.CENTER)
        self.mode_btn_lbl = Gtk.Label(label="Auto ▾")
        self.mode_btn_lbl.set_valign(Gtk.Align.CENTER)
        self.mode_btn_lbl.add_css_class("heading")
        mode_btn_content.append(self.mode_btn_icon)
        mode_btn_content.append(self.mode_btn_lbl)
        self.mode_btn.set_child(mode_btn_content)
        self.mode_btn.connect("clicked", lambda btn: self.on_mode_trigger(btn))
        self.pill_box.append(self.mode_btn)

        # ── Import File Button (optional) ──────────────────────────────────
        if self.on_import_files:
            self.attach_btn = Gtk.Button()
            self.attach_btn.add_css_class("flat")
            self.attach_btn.add_css_class("dock-attach-btn")
            self.attach_btn.set_valign(Gtk.Align.CENTER)
            self.attach_btn.set_tooltip_text("Attach file to session context")
            self.attach_btn.set_icon_name("mail-attachment-symbolic")
            self.attach_btn.connect("clicked", lambda _: self.on_import_files())
            self.pill_box.append(self.attach_btn)

        # ── Main Text Entry ────────────────────────────────────────────────
        self.entry = Gtk.Entry()
        self.entry.set_hexpand(True)
        self.entry.set_valign(Gtk.Align.CENTER)
        self.entry.add_css_class("flat")
        self.entry.set_placeholder_text("Type an instruction, paste file/screenshot (Ctrl+V), or /help...")
        self.entry.connect("activate", self._on_activate)

        install_entry_paste_support(self.entry, self.add_attachment, on_key_extra=self._on_key_pressed)
        install_drop_target(self.pill_box, self.add_attachment)
        self.pill_box.append(self.entry)

        # ── Activity Spinner ───────────────────────────────────────────────
        self.spinner = Gtk.Spinner()
        self.spinner.set_valign(Gtk.Align.CENTER)
        self.spinner.set_size_request(18, 18)
        self.spinner.set_visible(False)
        self.pill_box.append(self.spinner)

        # ── Stop Button ────────────────────────────────────────────────────
        self.stop_btn = Gtk.Button()
        self.stop_btn.add_css_class("stop-btn")
        self.stop_btn.set_valign(Gtk.Align.CENTER)
        self.stop_btn.set_icon_name("process-stop-symbolic")
        self.stop_btn.set_tooltip_text("Stop active execution")
        self.stop_btn.set_visible(False)
        self.stop_btn.connect("clicked", lambda _: self.on_stop())
        self.pill_box.append(self.stop_btn)

        # ── Send Button (round pill, right edge) ───────────────────────────
        self.send_btn = Gtk.Button()
        self.send_btn.add_css_class("send-btn")
        self.send_btn.set_valign(Gtk.Align.CENTER)
        self.send_btn.set_icon_name("mail-send-symbolic")
        self.send_btn.set_tooltip_text("Send  (Enter)")
        self.send_btn.connect("clicked", lambda _: self._on_activate(self.entry))
        self.pill_box.append(self.send_btn)

        self.append(self.pill_box)

    def _on_activate(self, _entry: Gtk.Entry) -> None:
        text = self.get_text()
        if not text and not self.attached_files:
            return
        if text:
            if not self.cmd_history or self.cmd_history[-1] != text:
                self.cmd_history.append(text)
            self.history_index = len(self.cmd_history)
        self.on_send(text)

    def _on_key_pressed(self, _ctrl, keyval, _keycode, _state) -> bool:
        if keyval == Gdk.KEY_Up:
            if self.cmd_history and self.history_index > 0:
                self.history_index -= 1
                self.set_text(self.cmd_history[self.history_index])
                return True
        elif keyval == Gdk.KEY_Down:
            if self.cmd_history and self.history_index < len(self.cmd_history) - 1:
                self.history_index += 1
                self.set_text(self.cmd_history[self.history_index])
                return True
            else:
                self.history_index = len(self.cmd_history)
                self.set_text("")
                return True
        return False

    def get_text(self) -> str:
        return self.entry.get_text().strip()

    def set_text(self, text: str) -> None:
        self.entry.set_text(text)
        self.entry.set_position(-1)

    def set_placeholder(self, text: str) -> None:
        self.entry.set_placeholder_text(text)

    def set_mode_info(self, mode_id: str) -> None:
        info = AVAILABLE_MODES.get(mode_id, AVAILABLE_MODES.get("auto", {}))
        self.mode_btn_icon.set_from_icon_name(info.get("icon", "system-run-symbolic"))
        clean_name = info.get("name", "Auto Mode").split()[0]
        self.mode_btn_lbl.set_text(f"{clean_name} ▾")

    def set_busy(self, is_busy: bool, hint: str = "") -> None:
        if is_busy:
            self.spinner.set_visible(True)
            self.spinner.start()
            self.stop_btn.set_visible(True)
            if hint:
                self.set_placeholder(hint)
        else:
            self.spinner.stop()
            self.spinner.set_visible(False)
            self.stop_btn.set_visible(False)
            self.set_placeholder("Type an instruction, paste file/screenshot (Ctrl+V), or /help...")
        if self.on_busy_change:
            try:
                self.on_busy_change(is_busy, hint)
            except Exception:
                pass

    def add_attachment(self, file_path: str) -> None:
        if not file_path:
            return
        abs_p = os.path.abspath(file_path)
        if not os.path.exists(abs_p) or abs_p in self.attached_files:
            return
        self.attached_files.append(abs_p)
        self._refresh_attached_box()

    def remove_attachment(self, file_path: str) -> None:
        if file_path in self.attached_files:
            self.attached_files.remove(file_path)
            self._refresh_attached_box()

    def clear_attachments(self) -> None:
        self.attached_files.clear()
        self._refresh_attached_box()

    def _refresh_attached_box(self) -> None:
        # Clear existing pills
        while child := self.attached_files_box.get_first_child():
            self.attached_files_box.remove(child)

        if not self.attached_files:
            self.attached_files_box.set_visible(False)
        else:
            self.attached_files_box.set_visible(True)
            for p in self.attached_files:
                self.attached_files_box.append(build_attachment_pill(p, self.remove_attachment))

        if self.on_attachments_change:
            try:
                self.on_attachments_change(list(self.attached_files))
            except Exception:
                pass
