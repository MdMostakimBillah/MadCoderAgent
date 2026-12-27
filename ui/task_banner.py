#!/usr/bin/env python3
"""
ui.task_banner - Telegram Task Queue Multi-Card Widget
======================================================
Compact, Adwaita-styled sidebar section displaying every incoming Telegram
instruction as an individual card (styled identically to conversation session cards).
Active/running instructions display glowing active state; when finished ("done"),
cards are automatically removed.
"""

import html
import os
from typing import Callable, Optional

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk, Pango

from core.tasks import TelegramTaskManager


class TelegramTaskBanner(Gtk.Box):
    """Sidebar Task Queue displaying each bot instruction as an independent card (like sessions)."""

    def __init__(
        self,
        task_manager: TelegramTaskManager,
        on_execute_task: Callable[[], None],
        on_simulate_task: Callable[[], None],
        on_clear_queue: Callable[[], None],
        on_execute_specific_task: Optional[Callable[[str], None]] = None,
        on_remove_task: Optional[Callable[[str], None]] = None,
    ):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.task_manager = task_manager
        self.on_execute_task = on_execute_task
        self.on_simulate_task = on_simulate_task
        self.on_clear_queue = on_clear_queue
        self.on_execute_specific_task = on_execute_specific_task
        self.on_remove_task = on_remove_task

        self.add_css_class("sidebar-task-queue-box")
        self.set_margin_top(6)
        self.set_margin_bottom(2)

        # 1. Header Row: "Telegram Queue" Title + Action Buttons (+, clear)
        hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        hdr.add_css_class("sidebar-section-hdr")

        self.hdr_lbl = Gtk.Label(label="Telegram Queue")
        self.hdr_lbl.add_css_class("sidebar-section-title")
        self.hdr_lbl.add_css_class("sessions-header-title")
        self.hdr_lbl.set_halign(Gtk.Align.START)
        self.hdr_lbl.set_hexpand(True)
        self.hdr_lbl.set_xalign(0.0)
        hdr.append(self.hdr_lbl)

        # Action: Simulate task (+)
        self.sim_btn = Gtk.Button()
        self.sim_btn.set_icon_name("list-add-symbolic")
        self.sim_btn.add_css_class("flat")
        self.sim_btn.add_css_class("sessions-add-btn")
        self.sim_btn.set_tooltip_text("Simulate incoming Telegram instruction")
        self.sim_btn.connect("clicked", lambda _: self.on_simulate_task())
        hdr.append(self.sim_btn)

        # Action: Clear queue (clear)
        self.clear_btn = Gtk.Button()
        self.clear_btn.set_icon_name("edit-clear-symbolic")
        self.clear_btn.add_css_class("flat")
        self.clear_btn.add_css_class("sessions-add-btn")
        self.clear_btn.set_tooltip_text("Clear all pending Telegram instructions")
        self.clear_btn.connect("clicked", lambda _: self.on_clear_queue())
        hdr.append(self.clear_btn)

        self.append(hdr)

        # 2. Container for specific instruction cards (identical to sessions_box)
        self.tasks_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.append(self.tasks_box)

        # 3. Empty state indicator (identical to sessions-empty-lbl)
        self.no_tasks_lbl = Gtk.Label(label="No pending Telegram tasks")
        self.no_tasks_lbl.add_css_class("sessions-empty-lbl")
        self.no_tasks_lbl.set_halign(Gtk.Align.START)
        self.no_tasks_lbl.set_visible(False)
        self.append(self.no_tasks_lbl)
        self._last_state_sig = None

    def refresh(self, is_online: bool = True, is_busy: bool = False) -> None:
        """Reloads the active tasks list, displaying each running/pending instruction as a card."""
        active_tasks = self.task_manager.get_active_tasks() if is_online else []
        state_sig = (is_online, is_busy, [(t.get("id"), t.get("status"), t.get("instruction")) for t in active_tasks])
        if state_sig == getattr(self, "_last_state_sig", None):
            return
        self._last_state_sig = state_sig

        while child := self.tasks_box.get_first_child():
            self.tasks_box.remove(child)

        if not is_online:
            self.no_tasks_lbl.set_text("Offline • Waiting for network...")
            self.no_tasks_lbl.set_visible(True)
            return

        if not active_tasks:
            self.no_tasks_lbl.set_text("No pending Telegram tasks")
            self.no_tasks_lbl.set_visible(True)
            return

        self.no_tasks_lbl.set_visible(False)
        home = os.path.expanduser("~")

        running_task = self.task_manager.get_running_task()
        running_id = running_task.get("id") if running_task else None

        # Build individual cards for each instruction
        for idx, task in enumerate(active_tasks):
            tid = task.get("id", "")
            inst = task.get("instruction", "").strip()
            cwd = task.get("cwd", "")
            sender = task.get("sender", "@TelegramUser")
            time_str = task.get("timestamp", "")
            status = task.get("status", "pending")
            is_running = (status == "running") or (is_busy and tid == running_id)

            short_cwd = "~" + cwd[len(home):] if cwd.startswith(home) else cwd

            btn = Gtk.Button()
            btn.add_css_class("session-item-btn")
            btn.add_css_class("session-item-card")
            if is_running:
                btn.add_css_class("session-item-btn-active")
                btn.add_css_class("session-item-card-active")

            tooltip_lines = [
                f"Instruction: {inst}",
                f"Directory: {short_cwd}",
                f"Sender: {sender}",
                f"Status: {'Executing now (Running)' if is_running else f'Queued (#{idx + 1})'}",
            ]
            if time_str:
                tooltip_lines.append(f"Received: {time_str}")
            if not is_running:
                tooltip_lines.append("Click to execute immediately")
            btn.set_tooltip_text("\n".join(tooltip_lines))

            # Card layout mirrors session cards: [icon] [ title / meta ]
            main_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)

            # 1. Left Icon Badge
            icon_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            icon_box.add_css_class("session-card-icon-box")
            icon_box.set_valign(Gtk.Align.CENTER)

            if is_running:
                icon = Gtk.Image.new_from_icon_name("system-run-symbolic")
            else:
                icon = Gtk.Image.new_from_icon_name("send-to-symbolic")
            icon.set_pixel_size(12)
            icon.add_css_class("session-card-icon")
            icon_box.append(icon)
            main_row.append(icon_box)

            # 2. Text column: instruction on top, sender/time meta underneath
            text_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
            text_col.add_css_class("session-card-text")
            text_col.set_hexpand(True)

            p_lbl = Gtk.Label(label=inst)
            p_lbl.add_css_class("session-item-title")
            p_lbl.add_css_class("session-card-title")
            p_lbl.set_halign(Gtk.Align.START)
            p_lbl.set_xalign(0.0)
            p_lbl.set_ellipsize(Pango.EllipsizeMode.END)
            p_lbl.set_max_width_chars(22)
            text_col.append(p_lbl)

            if is_running:
                status_txt = "Running now"
            else:
                status_txt = f"#{idx + 1}" if not running_task else f"#{idx}"
            meta_bits = [b for b in (status_txt, sender, time_str) if b]
            m_lbl = Gtk.Label(label="  ·  ".join(meta_bits))
            m_lbl.add_css_class("session-card-meta")
            if is_running:
                m_lbl.add_css_class("task-running-badge")
            m_lbl.set_halign(Gtk.Align.START)
            m_lbl.set_xalign(0.0)
            m_lbl.set_ellipsize(Pango.EllipsizeMode.END)
            text_col.append(m_lbl)

            main_row.append(text_col)

            # 3. Remove / Cancel button for pending instructions
            if not is_running:
                del_btn = Gtk.Button()
                del_btn.add_css_class("flat")
                del_btn.add_css_class("task-card-remove-btn")
                del_btn.set_valign(Gtk.Align.CENTER)
                del_btn.set_icon_name("window-close-symbolic")
                del_btn.set_tooltip_text("Cancel and remove instruction from queue")

                def make_del_handler(target_id=tid):
                    return lambda _: self._on_card_remove(target_id)
                del_btn.connect("clicked", make_del_handler())
                main_row.append(del_btn)

            btn.set_child(main_row)

            # Card click handler
            if not is_running:
                def make_click_handler(target_id=tid):
                    return lambda _: self._on_card_clicked(target_id)
                btn.connect("clicked", make_click_handler())

            self.tasks_box.append(btn)

    def _on_card_clicked(self, task_id: str) -> None:
        """Promotes task to top of queue and triggers execution."""
        if self.on_execute_specific_task:
            self.on_execute_specific_task(task_id)
        else:
            self.task_manager.promote_to_next(task_id)
            self.on_execute_task()

    def _on_card_remove(self, task_id: str) -> None:
        """Removes specific instruction from queue."""
        self._last_state_sig = None
        if self.on_remove_task:
            self.on_remove_task(task_id)
        else:
            self.task_manager.remove_task(task_id)
            self.refresh(is_online=True, is_busy=False)

    def update_queue_count(self, count: int = 0) -> None:
        """Convenience helper to update banner status."""
        self.refresh(is_online=True, is_busy=False)
