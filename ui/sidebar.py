#!/usr/bin/env python3
"""
ui.sidebar - Previous Authentic Style GNOME Sidebar
===================================================
Faithfully restored to the original clean layout:
- MadCoder branding header with 30px icon and crisp typography (fixed at top)
- Side-by-side 2-column navigation cards (Model, Workspace) with symbolic icons
- Clean "Recent Sessions" section with "+" button and maximum session history (scrollable)
- System Hardware meters: 3 items side-by-side with 3 distinct colors (CPU, RAM, SSD)
- Blue avatar symbolic icon + active Google account email row
"""

import math
import os
from typing import Any, Callable, Dict, List, Optional, Tuple

import cairo
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gtk, Pango

from core.config import AVAILABLE_MODES
from core.accounts import AntigravityAccountManager
from core.engine import InstructionEngine


class MiniMeterBar(Gtk.DrawingArea):
    """Compact flat hairline progress bar for CPU / RAM / SSD telemetry."""

    def __init__(self, fraction: float = 0.0):
        super().__init__()
        self.fraction = max(0.0, min(1.0, fraction))
        self.set_size_request(-1, 4)
        self.set_hexpand(True)
        self.set_valign(Gtk.Align.CENTER)
        self.set_draw_func(self._draw)

    def set_fraction(self, fraction: float, custom_text: Optional[str] = None) -> None:
        self.fraction = max(0.0, min(1.0, float(fraction)))
        self.queue_draw()

    def get_fraction(self) -> float:
        return self.fraction

    def _draw(self, _area, cr: cairo.Context, width: int, height: int) -> None:
        if width <= 2 or height <= 0:
            return
        bar_h = min(3.0, float(height))
        y = (height - bar_h) / 2.0
        r = bar_h / 2.0

        def _rounded_rect(x0, y0, w, h, rad):
            rad = min(rad, w / 2.0, h / 2.0)
            cr.new_sub_path()
            cr.arc(x0 + w - rad, y0 + rad, rad, -math.pi / 2.0, 0.0)
            cr.arc(x0 + w - rad, y0 + h - rad, rad, 0.0, math.pi / 2.0)
            cr.arc(x0 + rad, y0 + h - rad, rad, math.pi / 2.0, math.pi)
            cr.arc(x0 + rad, y0 + rad, rad, math.pi, 3.0 * math.pi / 2.0)
            cr.close_path()

        # Recessed micro-track with delicate bottom catchlight
        _rounded_rect(0.0, y, float(width), bar_h, r)
        cr.set_source_rgba(0.0, 0.0, 0.0, 0.42)
        cr.fill()
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.06)
        cr.set_line_width(0.6)
        cr.move_to(r, y + bar_h)
        cr.line_to(float(width) - r, y + bar_h)
        cr.stroke()

        # Top-lit cylindrical micro-3D fill (neutral -> amber >= 75% -> coral >= 90%)
        fill_w = max(0.0, float(width) * self.fraction)
        if fill_w >= 1.5:
            _rounded_rect(0.0, y, fill_w, bar_h, r)
            if self.fraction >= 0.90:
                top_c = (0.98, 0.56, 0.60, 0.96)
                bot_c = (0.82, 0.36, 0.42, 0.96)
            elif self.fraction >= 0.75:
                top_c = (0.90, 0.73, 0.40, 0.96)
                bot_c = (0.72, 0.54, 0.24, 0.96)
            else:
                top_c = (0.92, 0.92, 0.95, 0.92)
                bot_c = (0.72, 0.72, 0.77, 0.90)
            pat = cairo.LinearGradient(0.0, y, 0.0, y + bar_h)
            pat.add_color_stop_rgba(0.0, *top_c)
            pat.add_color_stop_rgba(1.0, *bot_c)
            cr.set_source(pat)
            cr.fill()


class CircularProgressGauge(Gtk.DrawingArea):
    """Minimal flat circular progress ring."""

    def __init__(
        self,
        color_rgba: Tuple[float, float, float, float] = (1.0, 1.0, 1.0, 0.95),
        track_rgba: Tuple[float, float, float, float] = (1.0, 1.0, 1.0, 0.09),
        fraction: float = 0.0,
        size: int = 44,
        line_width: float = 3.4,
    ):
        super().__init__()
        self.color_rgba = color_rgba
        self.track_rgba = track_rgba
        self.fraction = max(0.0, min(1.0, fraction))
        self.size = size
        self.line_width = line_width
        self.custom_text: Optional[str] = None

        self.set_size_request(size, size)
        self.set_halign(Gtk.Align.CENTER)
        self.set_valign(Gtk.Align.CENTER)
        self.set_draw_func(self._draw)

    def set_fraction(self, fraction: float, custom_text: Optional[str] = None) -> None:
        self.fraction = max(0.0, min(1.0, fraction))
        if custom_text is not None:
            self.custom_text = custom_text
        self.queue_draw()

    def get_fraction(self) -> float:
        return self.fraction

    def _draw(self, area, cr: cairo.Context, width: int, height: int) -> None:
        cx = width / 2.0
        cy = height / 2.0
        radius = min(width, height) / 2.0 - self.line_width / 2.0 - 2.0
        if radius <= 0:
            return

        cr.set_antialias(cairo.ANTIALIAS_BEST)

        # Flat track ring
        cr.set_line_width(self.line_width)
        cr.set_source_rgba(*self.track_rgba)
        cr.arc(cx, cy, radius, 0.0, 2.0 * math.pi)
        cr.stroke()

        # Flat progress arc
        if self.fraction > 0.005:
            start_angle = -math.pi / 2.0
            end_angle = start_angle + (2.0 * math.pi * self.fraction)
            cr.set_line_cap(cairo.LINE_CAP_ROUND)
            cr.set_line_width(self.line_width)
            cr.set_source_rgba(*self.color_rgba)
            cr.arc(cx, cy, radius, start_angle, end_angle)
            cr.stroke()

        # Centered percentage text
        text = self.custom_text if self.custom_text else f"{int(round(self.fraction * 100))}%"
        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        cr.set_font_size((self.size * 0.22) if len(text) <= 3 else (self.size * 0.18))
        extents = cr.text_extents(text)
        tx = cx - (extents.width / 2.0 + extents.x_bearing)
        ty = cy - (extents.height / 2.0 + extents.y_bearing)
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.90)
        cr.move_to(tx, ty)
        cr.show_text(text)


class AssistantSidebar(Gtk.Box):
    """Clean, authentic Libadwaita sidebar matching previous style with icons."""

    def __init__(
        self,
        engine: InstructionEngine,
        account_mgr: AntigravityAccountManager,
        on_toggle_mode: Optional[Callable[[], None]] = None,
        on_change_model: Optional[Callable[[], None]] = None,
        on_browse_workspace: Optional[Callable[[], None]] = None,
        on_resume_session: Optional[Callable[[str, str], None]] = None,
        on_new_session: Optional[Callable[[], None]] = None,
        on_switch_account: Optional[Callable[[], None]] = None,
    ):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.engine = engine
        self.account_mgr = account_mgr
        self.on_toggle_mode = on_toggle_mode
        self.on_change_model = on_change_model
        self.on_browse_workspace = on_browse_workspace
        self.on_resume_session = on_resume_session
        self.on_new_session = on_new_session
        self.on_switch_account = on_switch_account

        self.add_css_class("minimal-sidebar")
        self.set_size_request(240, -1)
        self.set_vexpand(True)
        self.set_valign(Gtk.Align.FILL)
        self.set_margin_bottom(0)

        # 1. Fixed Top Row: 2-Column Model/Path Row (Never scrolls away)
        #    (Branding header + account button now live in the top panel.)
        self.top_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        runtime_row = self._build_runtime_cards()
        self.top_box.append(runtime_row)
        self.append(self.top_box)
        self.append(self._make_sep())

        # 2. Scrolled Middle Container for Sessions (Maximum Sessions View)
        self.scroller = Gtk.ScrolledWindow()
        self.scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.scroller.set_vexpand(True)

        self.inner_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self._build_sessions_section()

        self.scroller.set_child(self.inner_box)
        self.append(self.scroller)

        # 3. Fixed Bottom Section (3-Item Side-by-Side Hardware Gauges + Account Row)
        self._build_bottom_section()

    def _build_runtime_cards(self) -> Gtk.Box:
        """GNOME Settings-style stacked full-width navigation rows: Model, Workspace."""
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        col.set_margin_start(2)
        col.set_margin_end(2)
        col.set_margin_top(0)
        col.set_margin_bottom(2)

        # 1. Model Row
        self.model_btn = Gtk.Button()
        self.model_btn.add_css_class("flat")
        self.model_btn.add_css_class("sidebar-col-card")
        self.model_btn.add_css_class("sidebar-model-card")
        self.model_btn.set_size_request(-1, 30)
        self.model_btn.set_tooltip_text(f"Model: {self.engine.model_name}\nClick to change AI Reasoning Model (/model)")
        self.model_btn.set_hexpand(True)

        model_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=7)
        self.model_icon = Gtk.Image.new_from_icon_name("cpu-symbolic")
        self.model_icon.set_pixel_size(15)
        self.model_icon.add_css_class("sidebar-pill-icon-white")

        self.model_label = Gtk.Label(label=self.engine.model_name)
        self.model_label.add_css_class("sidebar-col-title")
        self.model_label.set_halign(Gtk.Align.START)
        self.model_label.set_hexpand(True)
        self.model_label.set_ellipsize(Pango.EllipsizeMode.END)

        self.model_limit_pill = Gtk.Label(label="")
        self.model_limit_pill.add_css_class("sidebar-model-limit-pill")
        self.model_limit_pill.set_valign(Gtk.Align.CENTER)
        self.model_limit_pill.set_visible(False)

        model_chev = Gtk.Image.new_from_icon_name("pan-end-symbolic")
        model_chev.set_pixel_size(10)
        model_chev.add_css_class("sidebar-row-chev")

        model_box.append(self.model_icon)
        model_box.append(self.model_label)
        model_box.append(self.model_limit_pill)
        model_box.append(model_chev)
        self.model_btn.set_child(model_box)
        if self.on_change_model:
            self.model_btn.connect("clicked", lambda _: self.on_change_model())
        col.append(self.model_btn)

        # 2. Workspace / Path Row
        self.ws_btn = Gtk.Button()
        self.ws_btn.add_css_class("flat")
        self.ws_btn.add_css_class("sidebar-col-card")
        self.ws_btn.add_css_class("sidebar-dir-card")
        self.ws_btn.set_size_request(-1, 30)
        self.ws_btn.set_tooltip_text(f"Workspace: {self.engine.cwd}\nClick to browse directory")
        self.ws_btn.set_hexpand(True)

        ws_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=7)
        self.ws_icon = Gtk.Image.new_from_icon_name("folder-symbolic")
        self.ws_icon.set_pixel_size(15)
        self.ws_icon.add_css_class("sidebar-pill-icon-white")

        home = os.path.expanduser("~")
        short_cwd = "~" + self.engine.cwd[len(home):] if self.engine.cwd.startswith(home) else self.engine.cwd
        self.ws_label = Gtk.Label(label=short_cwd)
        self.ws_label.add_css_class("sidebar-col-title")
        self.ws_label.set_halign(Gtk.Align.START)
        self.ws_label.set_hexpand(True)
        self.ws_label.set_ellipsize(Pango.EllipsizeMode.MIDDLE)

        ws_chev = Gtk.Image.new_from_icon_name("pan-end-symbolic")
        ws_chev.set_pixel_size(10)
        ws_chev.add_css_class("sidebar-row-chev")

        ws_box.append(self.ws_icon)
        ws_box.append(self.ws_label)
        ws_box.append(ws_chev)
        self.ws_btn.set_child(ws_box)
        if self.on_browse_workspace:
            self.ws_btn.connect("clicked", lambda _: self.on_browse_workspace())
        col.append(self.ws_btn)

        return col

    @staticmethod
    def _make_sep() -> Gtk.Box:
        """Hairline divider used between sidebar sections."""
        sep = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        sep.add_css_class("sidebar-sep")
        sep.set_margin_start(4)
        sep.set_margin_end(4)
        return sep

    def _section_header(
        self,
        title: str,
        on_add: Optional[Callable[[], None]] = None,
        add_tooltip: str = "",
        add_icon: str = "list-add-symbolic",
    ) -> Gtk.Box:
        """
        Shared sidebar section header: small tracked-out title on the left,
        optional circular flat add button on the right, with a hairline
        separator underneath so every section lines up the same way.
        """
        hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        hdr.add_css_class("sidebar-section-hdr")

        lbl = Gtk.Label(label=title)
        lbl.add_css_class("sidebar-section-title")
        lbl.add_css_class("sessions-header-title")
        lbl.set_halign(Gtk.Align.START)
        lbl.set_hexpand(True)
        lbl.set_xalign(0.0)
        hdr.append(lbl)

        if on_add:
            btn = Gtk.Button()
            btn.add_css_class("flat")
            btn.add_css_class("sessions-add-btn")
            btn.set_icon_name(add_icon)
            btn.set_tooltip_text(add_tooltip or title)
            btn.connect("clicked", lambda _: on_add())
            hdr.append(btn)

        return hdr

    def _build_sessions_section(self) -> None:
        """Recent Sessions section with maximum session view."""
        self.sess_container = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.sess_container.set_margin_top(2)

        self.sess_container.append(
            self._section_header(
                "Recent Sessions",
                on_add=self.on_new_session,
                add_tooltip="Start new conversation session",
            )
        )

        self.sessions_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        self.sess_container.append(self.sessions_box)

        # Empty state indicator when directory has no prior sessions
        self.no_sessions_lbl = Gtk.Label(label="No sessions in this directory")
        self.no_sessions_lbl.add_css_class("sessions-empty-lbl")
        self.no_sessions_lbl.set_halign(Gtk.Align.START)
        self.no_sessions_lbl.set_visible(False)
        self.sess_container.append(self.no_sessions_lbl)

        self.inner_box.append(self.sess_container)

        # Telegram Queue Section (Positioned Directly Below Recent Sessions)
        self.queue_container = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.inner_box.append(self.queue_container)

        self.refresh_sessions()

    def set_task_banner(self, banner: Gtk.Widget) -> None:
        """Embeds the Telegram task banner below the recent sessions section."""
        while child := self.queue_container.get_first_child():
            self.queue_container.remove(child)
        self.queue_container.append(banner)

    def refresh_sessions(self) -> None:
        """Reloads conversation sessions list from the engine showing maximum 5 sessions for current directory."""
        while child := self.sessions_box.get_first_child():
            self.sessions_box.remove(child)

        sessions = self.engine.get_saved_conversations(limit=5)
        if not sessions:
            self.no_sessions_lbl.set_visible(True)
        else:
            self.no_sessions_lbl.set_visible(False)

        active_cid = getattr(self.engine, "active_conversation_id", None)
        for s in sessions:
            cid = s.get("id", "")
            prompt = s.get("prompt", f"Session {cid[:8]}")
            time_str = s.get("time_str", "")

            btn = Gtk.Button()
            btn.add_css_class("session-item-btn")
            btn.add_css_class("session-item-card")
            if active_cid and active_cid == cid:
                btn.add_css_class("session-item-btn-active")
                btn.add_css_class("session-item-card-active")

            btn.set_tooltip_text(f"Session: {cid}\n{prompt}\n{time_str}\nClick to resume (/resume)")

            # GNOME Settings-style row: [icon] [ prompt ] — single line,
            # no meta/time chrome.
            main_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)

            # 1. Plain symbolic icon (no chip / highlight box)
            icon_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            icon_box.add_css_class("session-card-icon-box")
            icon_box.set_valign(Gtk.Align.CENTER)
            icon_box.set_size_request(20, -1)
            icon = Gtk.Image.new_from_icon_name("utilities-terminal-symbolic")
            icon.set_pixel_size(16)
            icon.add_css_class("session-card-icon")
            icon_box.append(icon)
            main_row.append(icon_box)

            # 2. Prompt label (single line)
            p_lbl = Gtk.Label(label=prompt)
            p_lbl.add_css_class("session-item-title")
            p_lbl.add_css_class("session-card-title")
            p_lbl.set_halign(Gtk.Align.START)
            p_lbl.set_xalign(0.0)
            p_lbl.set_hexpand(True)
            p_lbl.set_ellipsize(Pango.EllipsizeMode.END)
            p_lbl.set_max_width_chars(24)
            main_row.append(p_lbl)
            btn.set_child(main_row)

            if self.on_resume_session:
                def make_handler(target_id=cid, target_p=prompt):
                    return lambda _: self.on_resume_session(target_id, target_p)
                btn.connect("clicked", make_handler())

            self.sessions_box.append(btn)

    def _build_bottom_section(self) -> None:
        """Builds compact, minimal bottom hardware telemetry bar (CPU, RAM, SSD)."""
        self.append(self._make_sep())
        bottom_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        bottom_box.add_css_class("sidebar-bottom-section")
        bottom_box.set_margin_top(2)
        bottom_box.set_margin_bottom(2)
        bottom_box.set_margin_start(2)
        bottom_box.set_margin_end(2)

        # Compact 3-column inline telemetry strip (label + value on 1 row, 3px hairline bar below)
        meters_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, homogeneous=True)
        meters_box.add_css_class("hw-side-box")
        meters_box.add_css_class("hw-cards-section")

        def _make_metric_tile(sec_id: str, css_cls: str, tag_css: str, tag_text: str, init_val: str, init_frac: float, tooltip: str):
            tile = Gtk.Button()
            tile.add_css_class("flat")
            tile.add_css_class("hw-side-tile")
            tile.add_css_class(css_cls)
            tile.set_valign(Gtk.Align.CENTER)
            tile.set_tooltip_text(f"{tooltip} · Click for details")
            try:
                tile.set_cursor(Gdk.Cursor.new_from_name("pointer", None))
            except Exception:
                pass

            inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
            top_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
            tag = Gtk.Label(label=tag_text)
            tag.add_css_class(tag_css)
            tag.set_halign(Gtk.Align.START)
            tag.set_hexpand(True)

            val_lbl = Gtk.Label(label=init_val)
            val_lbl.add_css_class("hw-tile-val")
            val_lbl.set_halign(Gtk.Align.END)

            top_row.append(tag)
            top_row.append(val_lbl)

            bar = MiniMeterBar(fraction=init_frac)
            inner.append(top_row)
            inner.append(bar)
            tile.set_child(inner)

            tile.connect("clicked", lambda _btn, s=sec_id: self.open_hardware_popover(s))
            return tile, bar, val_lbl

        self.cpu_tile, self.cpu_graph, self.cpu_lbl = _make_metric_tile(
            "cpu", "hw-cpu-tile", "hw-tile-tag-cpu", "CPU", "7.0%", 0.07, "CPU Utilization"
        )
        self.cpu_bar = self.cpu_graph
        meters_box.append(self.cpu_tile)

        self.ram_tile, self.ram_graph, self.ram_lbl = _make_metric_tile(
            "ram", "hw-ram-tile", "hw-tile-tag-ram", "RAM", "0.0G", 0.0, "RAM Memory Usage"
        )
        self.ram_bar = self.ram_graph
        meters_box.append(self.ram_tile)

        self.storage_tile, self.storage_graph, self.storage_lbl = _make_metric_tile(
            "ssd", "hw-storage-tile", "hw-tile-tag-storage", "SSD", "0.0G", 0.0, "Disk Storage Space"
        )
        self.storage_bar = self.storage_graph
        meters_box.append(self.storage_tile)

        self._hw_tiles = {
            "cpu": self.cpu_tile,
            "ram": self.ram_tile,
            "ssd": self.storage_tile,
        }
        self._active_hw_popover = None
        self._active_hw_section = None

        bottom_box.append(meters_box)

        # Account switcher moved to the top panel; `account_email_label` is set
        # by the window to the top-panel button label so it stays in sync here.
        self.append(bottom_box)

    def _sync_hw_active_tile(self, active_sec: Optional[str]) -> None:
        self._active_hw_section = active_sec
        for sec_id, tile in getattr(self, "_hw_tiles", {}).items():
            if sec_id == active_sec:
                tile.add_css_class("hw-tile-active")
            else:
                tile.remove_css_class("hw-tile-active")

    def open_hardware_popover(self, section_id: str = "cpu"):
        """Opens (or toggles) the detailed CPU / RAM / SSD hardware inspector popover."""
        sec = section_id if section_id in ("cpu", "ram", "ssd") else "cpu"
        prev_pop = getattr(self, "_active_hw_popover", None)
        if prev_pop is not None:
            was_same = (getattr(self, "_active_hw_section", None) == sec) and prev_pop.get_visible()
            self._active_hw_popover = None
            try:
                prev_pop.popdown()
            except Exception:
                pass
            if was_same:
                self._sync_hw_active_tile(None)
                return None

        anchor = self._hw_tiles.get(sec, self.cpu_tile)
        from ui.popovers import create_hardware_popover

        cwd = getattr(self.engine, "cwd", os.getcwd()) if self.engine else os.getcwd()

        def _on_section_changed(new_sec: str):
            self._sync_hw_active_tile(new_sec)

        def _on_closed():
            if getattr(self, "_active_hw_popover", None) is pop:
                self._active_hw_popover = None
                self._sync_hw_active_tile(None)

        pop = create_hardware_popover(
            parent_widget=anchor,
            initial_section=sec,
            cwd=cwd,
            on_section_changed=_on_section_changed,
            on_closed_cb=_on_closed,
        )
        self._active_hw_popover = pop
        self._sync_hw_active_tile(sec)
        pop.popup()
        return pop

    def update_metrics(
        self,
        cpu_text: str,
        cpu_fraction: float,
        ram_text: str,
        ram_fraction: float,
        disk_text: str,
        disk_fraction: float,
    ) -> None:
        """Updates hardware resource circular gauges and labels with distinct colors."""
        # CPU (monochrome white gauge — trusted-agent chrome)
        cpu_val = cpu_text.replace("CPU ", "").strip()
        self.cpu_lbl.set_text(cpu_val)
        if hasattr(self, "cpu_graph"):
            self.cpu_graph.set_fraction(cpu_fraction)
        self.cpu_tile.set_tooltip_text(f"CPU Utilization: {cpu_text} · Click for details")

        # RAM (monochrome white gauge)
        ram_val = ram_text.replace("RAM ", "").replace(" GB", "G").strip()
        if "/" in ram_val:
            parts = ram_val.split("/")
            ram_short = parts[0] + "G"
        else:
            ram_short = ram_val
        self.ram_lbl.set_text(ram_short)
        if hasattr(self, "ram_graph"):
            self.ram_graph.set_fraction(ram_fraction)
        self.ram_tile.set_tooltip_text(f"RAM Usage: {ram_text} · Click for details")

        # Storage (monochrome white gauge)
        disk_val = disk_text.replace("Storage ", "").replace(" GB free", "G").replace(" free", "").strip()
        self.storage_lbl.set_text(disk_val)
        if hasattr(self, "storage_graph"):
            self.storage_graph.set_fraction(disk_fraction)
        self.storage_tile.set_tooltip_text(f"Disk Storage: {disk_text} · Click for details")

    def update_runtime_state(self, mode_id: str, model_name: str, cwd: str) -> None:
        """Updates model and working directory badges with clean symbolic icons."""
        self.model_label.set_text(model_name)
        if hasattr(self, "model_btn"):
            self.model_btn.set_tooltip_text(f"Model: {model_name}\nClick to change AI Reasoning Model (/model)")

        home = os.path.expanduser("~")
        short_cwd = "~" + cwd[len(home):] if cwd.startswith(home) else cwd
        self.ws_label.set_text(short_cwd)
        if hasattr(self, "ws_btn"):
            self.ws_btn.set_tooltip_text(f"Workspace: {cwd}\nClick to browse directory")

        active_email = ""
        if self.account_mgr:
            if hasattr(self.account_mgr, "get_active_email"):
                active_email = self.account_mgr.get_active_email()
            elif hasattr(self.account_mgr, "get_active_account_email"):
                active_email = self.account_mgr.get_active_account_email()
        acc_lbl = getattr(self, "acc_email_lbl", None) or getattr(self, "account_email_label", None)
        if acc_lbl is not None:
            acc_lbl.set_text(active_email or "Sign in / API")

        # Automatically refresh recent sessions to show directory-specific conversations
        self.refresh_sessions()

    def update_model_limit_badge(
        self,
        badge_text: str,
        detail_text: str = "",
        is_low: bool = False,
        is_exhausted: bool = False,
    ) -> None:
        """Updates the compact live limit indicator pill on the sidebar Model card."""
        pill = getattr(self, "model_limit_pill", None)
        if pill is None:
            return
        clean = (badge_text or "").strip()
        pill.remove_css_class("sidebar-model-limit-low")
        pill.remove_css_class("sidebar-model-limit-err")
        if not clean:
            pill.set_visible(False)
            return
        pill.set_text(clean)
        if is_exhausted:
            pill.add_css_class("sidebar-model-limit-err")
        elif is_low:
            pill.add_css_class("sidebar-model-limit-low")
        pill.set_visible(True)
        if hasattr(self, "model_btn"):
            tip = f"Model: {self.engine.model_name}"
            if detail_text:
                tip += f"\nLimit: {detail_text}"
            elif clean:
                tip += f"\nLimit: {clean}"
            tip += "\nClick to change AI Model or Fetch Limits (/model, /limits)"
            self.model_btn.set_tooltip_text(tip)
