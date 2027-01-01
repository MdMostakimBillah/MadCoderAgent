#!/usr/bin/env python3
"""
ui.pip_terminal - Picture-in-Picture Floating Live Stream Terminal & Chat Card
=============================================================================
Picture-in-Picture floating live-streaming terminal card draggable and resizable anywhere in the window:
- Pulsing '● LIVE STREAM' badge
- Agent status badge ('● Idle', 'Writing code...', 'Checking...')
- Stream View sharing the session's tab.term_buffer
- Auto-scroll to bottom on output with throttling
- Smooth parent-space coordinate dragging across the entire viewport (no oscillation)
- 8-way edge & corner resizing with bottom-right grip indicator
- View mode toggles: Maximize (full terminal), Split, Minimize
"""

from typing import Optional, Callable, Dict, List, Tuple
import os
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("GLib", "2.0")
gi.require_version("Graphene", "1.0")
gi.require_version("Pango", "1.0")
from gi.repository import Gdk, GLib, Graphene, Gtk, Pango

from ui.clipboard_attach import (
    build_attachment_pill,
    install_drop_target,
    install_entry_paste_support,
)
from ui.session_tab import SessionTab


class PipTerminalCard(Gtk.Box):
    """Picture-in-Picture floating live-streaming terminal card draggable and resizable anywhere in the window."""

    DEFAULT_WIDTH = 430
    DEFAULT_HEIGHT = 310
    MIN_WIDTH = 280
    MIN_HEIGHT = 190
    MINIMIZED_WIDTH = 240
    MINIMIZED_HEIGHT = 42

    def __init__(
        self,
        tab: SessionTab,
        on_execute_cb: Optional[Callable[[str], None]] = None,
        on_stop_cb: Optional[Callable[[], None]] = None,
        on_attach_cb: Optional[Callable[[str], None]] = None,
        on_remove_attach_cb: Optional[Callable[[str], None]] = None,
        on_import_files_cb: Optional[Callable[[], None]] = None,
    ):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.tab = tab
        self.on_execute_cb = on_execute_cb
        self.on_stop_cb = on_stop_cb
        self.on_attach_cb = on_attach_cb
        self.on_remove_attach_cb = on_remove_attach_cb
        self.on_import_files_cb = on_import_files_cb
        self._attached_files: List[str] = []
        self.is_minimized = False
        self._initial_positioned = False
        self._is_dragging = False
        self._is_resizing = False
        self._scroll_pending = False

        self._card_x = 16
        self._card_y = 16
        self._card_width = self.DEFAULT_WIDTH
        self._card_height = self.DEFAULT_HEIGHT

        self._drag_start_x = 16
        self._drag_start_y = 16
        self._drag_pointer_start_x = 0.0
        self._drag_pointer_start_y = 0.0
        self._drag_parent: Optional[Gtk.Widget] = None

        self._resize_start_geom: Tuple[int, int, int, int] = (16, 16, self.DEFAULT_WIDTH, self.DEFAULT_HEIGHT)
        self._resize_pointer_start_x = 0.0
        self._resize_pointer_start_y = 0.0
        self._resize_parent: Optional[Gtk.Widget] = None
        self.resize_handles: Dict[str, Gtk.Widget] = {}

        self.add_css_class("pip-terminal-card")
        self.set_halign(Gtk.Align.START)
        self.set_valign(Gtk.Align.START)
        self.set_margin_start(0)
        self.set_margin_top(0)
        self.set_size_request(self.MIN_WIDTH, self.MIN_HEIGHT)

        self.connect("notify::parent", self._on_parent_changed)

        self._build_ui()
        self._setup_drag()
        self._setup_resize_handles()

    @staticmethod
    def _set_cursor(widget: Gtk.Widget, cursor_name: str):
        try:
            widget.set_cursor(Gdk.Cursor.new_from_name(cursor_name, None))
        except Exception:
            pass

    @staticmethod
    def _is_hit_on_button(container: Gtk.Widget, x: float, y: float) -> bool:
        try:
            w = container.pick(x, y, Gtk.PickFlags.DEFAULT)
        except Exception:
            return False
        while w is not None:
            if isinstance(w, Gtk.Button):
                return True
            if w is container:
                break
            w = w.get_parent()
        return False

    @staticmethod
    def _to_parent_coords(widget: Gtk.Widget, parent: Optional[Gtk.Widget], lx: float, ly: float) -> Tuple[float, float]:
        """Converts widget-local coordinates into stationary parent coordinates."""
        if parent is not None:
            try:
                pt = Graphene.Point()
                pt.init(float(lx), float(ly))
                ok, out = widget.compute_point(parent, pt)
                if ok:
                    return float(out.x), float(out.y)
            except Exception:
                pass
        return float(lx), float(ly)

    def _on_parent_changed(self, _widget, _pspec):
        parent = self.get_parent()
        if isinstance(parent, Gtk.Overlay):
            self.set_halign(Gtk.Align.FILL)
            self.set_valign(Gtk.Align.FILL)
            self.set_margin_start(0)
            self.set_margin_top(0)
            if not getattr(parent, "_pip_pos_hooked", False):
                parent._pip_pos_hooked = True
                parent.connect("get-child-position", self._overlay_get_child_position)
            parent.queue_allocate()
        elif parent is not None:
            self.set_halign(Gtk.Align.START)
            self.set_valign(Gtk.Align.START)
            self.set_margin_start(self._card_x)
            self.set_margin_top(self._card_y)
            self.set_size_request(
                self.MINIMIZED_WIDTH if self.is_minimized else self._card_width,
                self.MINIMIZED_HEIGHT if self.is_minimized else self._card_height,
            )

    @staticmethod
    def _overlay_get_child_position(_overlay: Gtk.Overlay, widget: Gtk.Widget, allocation: Gdk.Rectangle) -> bool:
        if isinstance(widget, PipTerminalCard):
            return widget._get_overlay_allocation(allocation)
        return False

    def _get_overlay_allocation(self, allocation: Gdk.Rectangle) -> bool:
        parent = self.get_parent()
        pw = parent.get_width() if parent else 0
        ph = parent.get_height() if parent else 0

        if self.is_minimized:
            w = self.MINIMIZED_WIDTH
            h = self.MINIMIZED_HEIGHT
        else:
            w = self._card_width
            h = self._card_height
            if pw > 0:
                w = min(w, pw)
            if ph > 0:
                h = min(h, ph)
            w = max(self.MIN_WIDTH, w) if (pw == 0 or pw >= self.MIN_WIDTH) else max(1, pw)
            h = max(self.MIN_HEIGHT, h) if (ph == 0 or ph >= self.MIN_HEIGHT) else max(1, ph)

        x = self._card_x
        y = self._card_y
        if pw > 0:
            x = max(0, min(x, max(0, pw - w)))
        else:
            x = max(0, x)
        if ph > 0:
            y = max(0, min(y, max(0, ph - h)))
        else:
            y = max(0, y)

        self._card_x = int(x)
        self._card_y = int(y)

        allocation.x = int(x)
        allocation.y = int(y)
        allocation.width = int(w)
        allocation.height = int(h)
        return True

    def _apply_geometry(
        self,
        x: float,
        y: float,
        w: float,
        h: float,
        update_expanded_size: bool = True,
    ) -> None:
        parent = self.get_parent()
        pw = parent.get_width() if parent else 0
        ph = parent.get_height() if parent else 0

        if not self.is_minimized:
            max_w = pw if pw >= self.MIN_WIDTH else max(int(round(w)), self.MIN_WIDTH)
            max_h = ph if ph >= self.MIN_HEIGHT else max(int(round(h)), self.MIN_HEIGHT)
            cw = max(self.MIN_WIDTH, min(int(round(w)), max_w))
            ch = max(self.MIN_HEIGHT, min(int(round(h)), max_h))
            if update_expanded_size:
                self._card_width = cw
                self._card_height = ch
        else:
            cw = self.MINIMIZED_WIDTH
            ch = self.MINIMIZED_HEIGHT

        if pw > cw:
            cx = max(0, min(int(round(x)), pw - cw))
        else:
            cx = max(0, int(round(x)))
        if ph > ch:
            cy = max(0, min(int(round(y)), ph - ch))
        else:
            cy = max(0, int(round(y)))

        self._card_x = cx
        self._card_y = cy
        self._initial_positioned = True

        if isinstance(parent, Gtk.Overlay):
            if self.get_margin_start() != 0:
                self.set_margin_start(0)
            if self.get_margin_top() != 0:
                self.set_margin_top(0)
            parent.queue_allocate()
        else:
            self.set_margin_start(cx)
            self.set_margin_top(cy)
            self.set_size_request(cw, ch)

    def get_card_geometry(self) -> Tuple[int, int, int, int]:
        """Returns (x, y, width, height) of the floating card."""
        w = self.MINIMIZED_WIDTH if self.is_minimized else self._card_width
        h = self.MINIMIZED_HEIGHT if self.is_minimized else self._card_height
        return (self._card_x, self._card_y, w, h)

    def _setup_drag(self):
        """Attaches gesture drag controller strictly to the drag handle so header buttons receive clicks cleanly."""
        drag = Gtk.GestureDrag.new()
        drag.set_button(Gdk.BUTTON_PRIMARY)
        drag.set_propagation_phase(Gtk.PropagationPhase.BUBBLE)
        drag.connect("drag-begin", self._on_drag_begin)
        drag.connect("drag-update", self._on_drag_update)
        drag.connect("drag-end", self._on_drag_end)
        self.drag_handle_box.add_controller(drag)

    def _on_drag_begin(self, gesture, start_x, start_y):
        if self._is_hit_on_button(self.drag_handle_box, start_x, start_y):
            gesture.set_state(Gtk.EventSequenceState.DENIED)
            return

        gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        self._is_dragging = True
        self._initial_positioned = True
        parent = self.get_parent()
        self._drag_parent = parent
        self._drag_start_x = self._card_x
        self._drag_start_y = self._card_y
        self._drag_pointer_start_x, self._drag_pointer_start_y = self._to_parent_coords(
            self.drag_handle_box, parent, start_x, start_y
        )

        self.add_css_class("pip-dragging")
        self._set_cursor(self.drag_handle_box, "grabbing")

        self._cached_pw = parent.get_width() if parent else 1000
        self._cached_ph = parent.get_height() if parent else 800
        self._cached_cw = (
            self.MINIMIZED_WIDTH if self.is_minimized else (self.get_width() or self._card_width)
        )
        self._cached_ch = (
            self.MINIMIZED_HEIGHT if self.is_minimized else (self.get_height() or self._card_height)
        )

    def _on_drag_update(self, gesture, offset_x, offset_y):
        if not getattr(self, "_is_dragging", False):
            return

        parent = getattr(self, "_drag_parent", None) or self.get_parent()
        if parent is not None:
            ok, sx, sy = gesture.get_start_point()
            if not ok:
                sx, sy = 0.0, 0.0
            px, py = self._to_parent_coords(
                self.drag_handle_box, parent, sx + offset_x, sy + offset_y
            )
            dx = px - self._drag_pointer_start_x
            dy = py - self._drag_pointer_start_y
        else:
            dx = offset_x
            dy = offset_y

        new_x = self._drag_start_x + dx
        new_y = self._drag_start_y + dy

        pw = getattr(self, "_cached_pw", 0)
        ph = getattr(self, "_cached_ph", 0)
        cw = getattr(self, "_cached_cw", self._card_width)
        ch = getattr(self, "_cached_ch", self._card_height)

        if pw > cw:
            new_x = max(0, min(new_x, pw - cw))
        else:
            new_x = max(0, new_x)
        if ph > ch:
            new_y = max(0, min(new_y, ph - ch))
        else:
            new_y = max(0, new_y)

        ix = int(round(new_x))
        iy = int(round(new_y))
        if ix != self._card_x or iy != self._card_y:
            self._card_x = ix
            self._card_y = iy
            if isinstance(parent, Gtk.Overlay):
                parent.queue_allocate()
            else:
                self.set_margin_start(ix)
                self.set_margin_top(iy)

    def _on_drag_end(self, gesture, offset_x, offset_y):
        self._is_dragging = False
        self._drag_parent = None
        self.remove_css_class("pip-dragging")
        self._set_cursor(self.drag_handle_box, "grab")
        self.scroll_to_bottom()

    def _setup_resize_handles(self):
        """Adds 8 edge/corner resize handles so the floating stream window can be resized smoothly."""
        specs = [
            ("n", Gtk.Align.FILL, Gtk.Align.START, -1, 5, (12, 12, 0, 0), "n-resize"),
            ("s", Gtk.Align.FILL, Gtk.Align.END, -1, 6, (12, 12, 0, 0), "s-resize"),
            ("w", Gtk.Align.START, Gtk.Align.FILL, 6, -1, (0, 0, 12, 12), "w-resize"),
            ("e", Gtk.Align.END, Gtk.Align.FILL, 6, -1, (0, 0, 12, 12), "e-resize"),
            ("nw", Gtk.Align.START, Gtk.Align.START, 12, 12, (0, 0, 0, 0), "nw-resize"),
            ("ne", Gtk.Align.END, Gtk.Align.START, 7, 7, (0, 0, 0, 0), "ne-resize"),
            ("sw", Gtk.Align.START, Gtk.Align.END, 12, 12, (0, 0, 0, 0), "sw-resize"),
            ("se", Gtk.Align.END, Gtk.Align.END, 16, 16, (0, 0, 0, 0), "se-resize"),
        ]

        for edge, halign, valign, req_w, req_h, margins, cursor_name in specs:
            handle = Gtk.Box()
            handle.set_halign(halign)
            handle.set_valign(valign)
            if req_w > 0 or req_h > 0:
                handle.set_size_request(req_w, req_h)
            ml, mr, mt, mb = margins
            if ml:
                handle.set_margin_start(ml)
            if mr:
                handle.set_margin_end(mr)
            if mt:
                handle.set_margin_top(mt)
            if mb:
                handle.set_margin_bottom(mb)
            handle.add_css_class("pip-resize-handle")
            handle.add_css_class(f"pip-resize-{edge}")
            self._set_cursor(handle, cursor_name)

            if edge == "se":
                grip = Gtk.DrawingArea()
                grip.set_size_request(14, 14)
                grip.set_halign(Gtk.Align.END)
                grip.set_valign(Gtk.Align.END)
                grip.set_draw_func(self._draw_se_grip)
                grip.set_can_target(False)
                handle.append(grip)

            drag = Gtk.GestureDrag.new()
            drag.set_button(Gdk.BUTTON_PRIMARY)
            drag.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
            drag.connect("drag-begin", lambda g, sx, sy, e=edge, h=handle: self._on_resize_begin(e, h, g, sx, sy))
            drag.connect("drag-update", lambda g, ox, oy, e=edge, h=handle: self._on_resize_update(e, h, g, ox, oy))
            drag.connect("drag-end", lambda g, ox, oy, e=edge, h=handle: self._on_resize_end(e, h, g, ox, oy))
            handle.add_controller(drag)

            self._card_overlay.add_overlay(handle)
            self.resize_handles[edge] = handle

    @staticmethod
    def _draw_se_grip(_area, cr, width, height):
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.30)
        cr.set_line_width(1.2)
        cr.move_to(width - 11, height - 3)
        cr.line_to(width - 3, height - 11)
        cr.move_to(width - 7, height - 3)
        cr.line_to(width - 3, height - 7)
        cr.stroke()

    def _on_resize_begin(self, edge: str, handle: Gtk.Widget, gesture, start_x: float, start_y: float):
        if self.is_minimized:
            gesture.set_state(Gtk.EventSequenceState.DENIED)
            return
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        self._is_resizing = True
        self._initial_positioned = True
        parent = self.get_parent()
        self._resize_parent = parent
        cw = self.get_width() or self._card_width
        ch = self.get_height() or self._card_height
        self._resize_start_geom = (self._card_x, self._card_y, cw, ch)
        self._resize_pointer_start_x, self._resize_pointer_start_y = self._to_parent_coords(
            handle, parent, start_x, start_y
        )
        self._cached_pw = parent.get_width() if parent else 1000
        self._cached_ph = parent.get_height() if parent else 800
        self.add_css_class("pip-resizing")

    def _on_resize_update(self, edge: str, handle: Gtk.Widget, gesture, offset_x: float, offset_y: float):
        if not getattr(self, "_is_resizing", False):
            return

        parent = getattr(self, "_resize_parent", None) or self.get_parent()
        if parent is not None:
            ok, sx0, sy0 = gesture.get_start_point()
            if not ok:
                sx0, sy0 = 0.0, 0.0
            px, py = self._to_parent_coords(handle, parent, sx0 + offset_x, sy0 + offset_y)
            dx = px - self._resize_pointer_start_x
            dy = py - self._resize_pointer_start_y
        else:
            dx = offset_x
            dy = offset_y

        sx, sy, sw, sh = self._resize_start_geom
        pw = getattr(self, "_cached_pw", 0)
        ph = getattr(self, "_cached_ph", 0)

        x, y, w, h = float(sx), float(sy), float(sw), float(sh)

        if "e" in edge:
            max_w = (pw - sx) if pw > 0 else max(self.MIN_WIDTH, sw + dx)
            w = max(self.MIN_WIDTH, min(sw + dx, max(self.MIN_WIDTH, max_w)))
        if "s" in edge:
            max_h = (ph - sy) if ph > 0 else max(self.MIN_HEIGHT, sh + dy)
            h = max(self.MIN_HEIGHT, min(sh + dy, max(self.MIN_HEIGHT, max_h)))
        if "w" in edge:
            right_edge = sx + sw
            max_w = right_edge if pw > 0 else max(self.MIN_WIDTH, sw - dx)
            w = max(self.MIN_WIDTH, min(sw - dx, max(self.MIN_WIDTH, max_w)))
            x = right_edge - w
        if "n" in edge:
            bottom_edge = sy + sh
            max_h = bottom_edge if ph > 0 else max(self.MIN_HEIGHT, sh - dy)
            h = max(self.MIN_HEIGHT, min(sh - dy, max(self.MIN_HEIGHT, max_h)))
            y = bottom_edge - h

        self._apply_geometry(x, y, w, h)

    def _on_resize_end(self, _edge: str, _handle: Gtk.Widget, _gesture, _offset_x: float, _offset_y: float):
        self._is_resizing = False
        self._resize_parent = None
        self.remove_css_class("pip-resizing")
        self.scroll_to_bottom()

    def _clamp_position_to_parent(self, cw: int, ch: int):
        self._apply_geometry(self._card_x, self._card_y, cw, ch, update_expanded_size=not self.is_minimized)

    def position_default_bottom_right(self):
        """Positions the PiP card in the lower-right corner with 20px padding."""
        if self._initial_positioned:
            return False
        parent = self.get_parent()
        if not parent:
            return False
        pw = parent.get_width()
        ph = parent.get_height()
        cw = self.MINIMIZED_WIDTH if self.is_minimized else self._card_width
        ch = self.MINIMIZED_HEIGHT if self.is_minimized else self._card_height
        if pw > cw + 32 and ph > ch + 32:
            self._apply_geometry(
                max(0, pw - cw - 20),
                max(0, ph - ch - 20),
                cw,
                ch,
                update_expanded_size=not self.is_minimized,
            )
            self._initial_positioned = True
        return False

    def _build_ui(self):
        self._card_overlay = Gtk.Overlay()
        self._card_overlay.set_hexpand(True)
        self._card_overlay.set_vexpand(True)
        self.append(self._card_overlay)

        self._card_content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self._card_content.set_hexpand(True)
        self._card_content.set_vexpand(True)
        self._card_overlay.set_child(self._card_content)

        # 1. Header Bar (Drag Handle + Separate Button Box)
        self.header_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.header_box.add_css_class("pip-header")

        self.drag_handle_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.drag_handle_box.set_hexpand(True)
        self._set_cursor(self.drag_handle_box, "grab")

        live_lbl = Gtk.Label()
        live_lbl.set_markup("<span color='#79b7ee'>●</span> <span weight='bold' size='smaller'>LIVE STREAM</span>")
        live_lbl.set_can_target(False)
        self.drag_handle_box.append(live_lbl)

        self.status_lbl = Gtk.Label(label="● Idle")
        self.status_lbl.add_css_class("pip-status-badge")
        self.status_lbl.set_can_target(False)
        self.status_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        self.status_lbl.set_max_width_chars(18)
        self.tab.pip_status_lbl = self.status_lbl
        self.drag_handle_box.append(self.status_lbl)

        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        spacer.set_can_target(False)
        self.drag_handle_box.append(spacer)

        self.header_box.append(self.drag_handle_box)

        self.buttons_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        self.buttons_box.set_valign(Gtk.Align.CENTER)

        # Toggle to Split
        self.split_btn = Gtk.Button(icon_name="view-dual-symbolic", tooltip_text="Switch to Side-by-Side Split View")
        self.split_btn.add_css_class("flat")
        self.split_btn.add_css_class("pip-header-btn")
        self._set_cursor(self.split_btn, "pointer")
        self.split_btn.connect("clicked", lambda _: self.tab.set_view_mode("split", user_initiated=True))
        self.buttons_box.append(self.split_btn)

        # Expand to Full Terminal
        self.expand_btn = Gtk.Button(icon_name="view-fullscreen-symbolic", tooltip_text="Restore Full Terminal")
        self.expand_btn.add_css_class("flat")
        self.expand_btn.add_css_class("pip-header-btn")
        self._set_cursor(self.expand_btn, "pointer")
        self.expand_btn.connect("clicked", lambda _: self.tab.set_view_mode("terminal", user_initiated=True))
        self.buttons_box.append(self.expand_btn)

        # Minimize / Collapse
        self.min_btn = Gtk.Button(icon_name="window-minimize-symbolic", tooltip_text="Minimize / Expand Live Stream")
        self.min_btn.add_css_class("flat")
        self.min_btn.add_css_class("pip-header-btn")
        self._set_cursor(self.min_btn, "pointer")
        self.min_btn.connect("clicked", self._toggle_minimize)
        self.buttons_box.append(self.min_btn)

        self.header_box.append(self.buttons_box)
        self._card_content.append(self.header_box)

        # 2. Main Scrolled Stream Body + Embedded Compact Prompt Input Area
        self.body_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.body_box.set_vexpand(True)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_vexpand(True)
        scrolled.set_hexpand(True)
        scrolled.set_margin_start(4)
        scrolled.set_margin_end(4)
        scrolled.set_margin_bottom(2)
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        self.pip_view = Gtk.TextView.new_with_buffer(self.tab.term_buffer)
        self.pip_view.set_editable(False)
        self.pip_view.set_cursor_visible(False)
        self.pip_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.pip_view.add_css_class("pip-stream-view")
        self.pip_view.add_css_class("terminal-view")
        self.tab.pip_view = self.pip_view

        scrolled.set_child(self.pip_view)
        from ui.terminal_renderer import TerminalRenderer
        TerminalRenderer.ensure_autoscroll_attached(self.pip_view)
        TerminalRenderer.ensure_activity_handlers_attached(self.pip_view)

        self.body_box.append(scrolled)
        self.scrolled_window = scrolled

        # Embedded Prompt Input Area inside the streaming window
        self.pip_input_wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.pip_input_wrap.add_css_class("pip-input-wrap")
        self.pip_input_wrap.set_margin_start(8)
        self.pip_input_wrap.set_margin_end(14)
        self.pip_input_wrap.set_margin_top(4)
        self.pip_input_wrap.set_margin_bottom(8)

        self.pip_attached_files_box = Gtk.FlowBox()
        self.pip_attached_files_box.add_css_class("attached-flowbox")
        self.pip_attached_files_box.set_selection_mode(Gtk.SelectionMode.NONE)
        self.pip_attached_files_box.set_homogeneous(False)
        self.pip_attached_files_box.set_row_spacing(3)
        self.pip_attached_files_box.set_column_spacing(4)
        self.pip_attached_files_box.set_max_children_per_line(8)
        self.pip_attached_files_box.set_margin_bottom(4)
        self.pip_attached_files_box.set_visible(False)
        self.pip_attached_files_box.set_hexpand(True)
        self.pip_input_wrap.append(self.pip_attached_files_box)

        self.pip_input_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        self.pip_input_box.add_css_class("pip-input-pill")
        self.pip_input_box.set_hexpand(True)
        self.pip_input_box.set_baseline_position(Gtk.BaselinePosition.CENTER)

        if self.on_import_files_cb:
            self.pip_attach_btn = Gtk.Button()
            self.pip_attach_btn.add_css_class("flat")
            self.pip_attach_btn.add_css_class("pip-attach-btn")
            self.pip_attach_btn.set_valign(Gtk.Align.CENTER)
            self.pip_attach_btn.set_icon_name("mail-attachment-symbolic")
            self.pip_attach_btn.set_tooltip_text("Attach file or paste screenshot/file (Ctrl+V)")
            self._set_cursor(self.pip_attach_btn, "pointer")
            self.pip_attach_btn.connect("clicked", lambda _: self.on_import_files_cb())
            self.pip_input_box.append(self.pip_attach_btn)

        self.pip_entry = Gtk.Entry()
        self.pip_entry.set_hexpand(True)
        self.pip_entry.set_valign(Gtk.Align.CENTER)
        self.pip_entry.add_css_class("flat")
        self.pip_entry.set_placeholder_text("Type a prompt, paste file/screenshot (Ctrl+V)...")
        self.pip_entry.connect("activate", self._on_pip_send)

        install_entry_paste_support(self.pip_entry, self._on_pip_attach, on_key_extra=self._on_pip_key_pressed)
        install_drop_target(self.pip_input_wrap, self._on_pip_attach)
        self.pip_input_box.append(self.pip_entry)

        self.pip_spinner = Gtk.Spinner()
        self.pip_spinner.set_valign(Gtk.Align.CENTER)
        self.pip_spinner.set_size_request(14, 14)
        self.pip_spinner.set_visible(False)
        self.pip_input_box.append(self.pip_spinner)

        self.pip_stop_btn = Gtk.Button()
        self.pip_stop_btn.add_css_class("pip-stop-btn")
        self.pip_stop_btn.set_valign(Gtk.Align.CENTER)
        self.pip_stop_btn.set_icon_name("process-stop-symbolic")
        self.pip_stop_btn.set_tooltip_text("Stop active execution")
        self.pip_stop_btn.set_visible(False)
        self._set_cursor(self.pip_stop_btn, "pointer")
        self.pip_stop_btn.connect("clicked", lambda _: self._on_pip_stop())
        self.pip_input_box.append(self.pip_stop_btn)

        self.pip_send_btn = Gtk.Button()
        self.pip_send_btn.add_css_class("pip-send-btn")
        self.pip_send_btn.set_valign(Gtk.Align.CENTER)
        self.pip_send_btn.set_icon_name("mail-send-symbolic")
        self.pip_send_btn.set_tooltip_text("Send  (Enter)")
        self._set_cursor(self.pip_send_btn, "pointer")
        self.pip_send_btn.connect("clicked", self._on_pip_send)
        self.pip_input_box.append(self.pip_send_btn)

        self.pip_input_wrap.append(self.pip_input_box)
        self.body_box.append(self.pip_input_wrap)

        self._card_content.append(self.body_box)

    def _on_pip_attach(self, file_path: str):
        if not file_path:
            return
        abs_p = os.path.abspath(file_path)
        if not os.path.exists(abs_p):
            return
        if self.on_attach_cb:
            self.on_attach_cb(abs_p)
        elif abs_p not in self._attached_files:
            self._attached_files.append(abs_p)
            self._refresh_pip_attachments()

    def _on_pip_remove_attach(self, file_path: str):
        if self.on_remove_attach_cb:
            self.on_remove_attach_cb(file_path)
        elif file_path in self._attached_files:
            self._attached_files.remove(file_path)
            self._refresh_pip_attachments()

    def sync_attachments(self, files: List[str]):
        self._attached_files = list(files)
        self._refresh_pip_attachments()

    def _refresh_pip_attachments(self):
        if not hasattr(self, "pip_attached_files_box"):
            return
        while child := self.pip_attached_files_box.get_first_child():
            self.pip_attached_files_box.remove(child)
        if not self._attached_files:
            self.pip_attached_files_box.set_visible(False)
            return
        self.pip_attached_files_box.set_visible(True)
        for p in self._attached_files:
            self.pip_attached_files_box.append(
                build_attachment_pill(p, self._on_pip_remove_attach, compact=True)
            )

    def _on_pip_send(self, _widget=None):
        text = self.pip_entry.get_text().strip()
        if not text and not self._attached_files:
            return
        if text:
            hist = getattr(self.tab, "cmd_history", None)
            if isinstance(hist, list):
                if not hist or hist[-1] != text:
                    hist.append(text)
                self.tab.history_index = len(hist)
        self.pip_entry.set_text("")
        if self.on_execute_cb:
            self.on_execute_cb(text)

    def _on_pip_stop(self):
        if self.on_stop_cb:
            self.on_stop_cb()

    def _on_pip_key_pressed(self, _ctrl, keyval, _keycode, _state) -> bool:
        hist = getattr(self.tab, "cmd_history", None)
        if not isinstance(hist, list) or not hist:
            return False
        idx = getattr(self.tab, "history_index", len(hist))
        if idx < 0 or idx > len(hist):
            idx = len(hist)
        if keyval == Gdk.KEY_Up:
            if idx > 0:
                idx -= 1
                self.tab.history_index = idx
                self.pip_entry.set_text(hist[idx])
                self.pip_entry.set_position(-1)
                return True
        elif keyval == Gdk.KEY_Down:
            if idx < len(hist) - 1:
                idx += 1
                self.tab.history_index = idx
                self.pip_entry.set_text(hist[idx])
                self.pip_entry.set_position(-1)
                return True
            else:
                self.tab.history_index = len(hist)
                self.pip_entry.set_text("")
                return True
        return False

    def set_busy(self, is_busy: bool, hint: str = ""):
        if not hasattr(self, "pip_spinner"):
            return
        if is_busy:
            self.pip_spinner.set_visible(True)
            self.pip_spinner.start()
            self.pip_stop_btn.set_visible(True)
            if hint:
                self.pip_entry.set_placeholder_text(hint)
        else:
            self.pip_spinner.stop()
            self.pip_spinner.set_visible(False)
            self.pip_stop_btn.set_visible(False)
            self.pip_entry.set_placeholder_text("Type a prompt, paste file/screenshot (Ctrl+V)...")

    def _toggle_minimize(self, _):
        self.is_minimized = not self.is_minimized
        self.body_box.set_visible(not self.is_minimized)
        for handle in self.resize_handles.values():
            handle.set_visible(not self.is_minimized)

        if self.is_minimized:
            self.add_css_class("pip-terminal-card-minimized")
            self.set_size_request(self.MINIMIZED_WIDTH, self.MINIMIZED_HEIGHT)
            self.min_btn.set_icon_name("window-maximize-symbolic")
            self.min_btn.set_tooltip_text("Restore Live Stream Size")
            self._apply_geometry(
                self._card_x,
                self._card_y,
                self.MINIMIZED_WIDTH,
                self.MINIMIZED_HEIGHT,
                update_expanded_size=False,
            )
        else:
            self.remove_css_class("pip-terminal-card-minimized")
            self.set_size_request(self.MIN_WIDTH, self.MIN_HEIGHT)
            self.min_btn.set_icon_name("window-minimize-symbolic")
            self.min_btn.set_tooltip_text("Minimize / Expand Live Stream")
            self._apply_geometry(
                self._card_x,
                self._card_y,
                self._card_width,
                self._card_height,
                update_expanded_size=True,
            )
            self.scroll_to_bottom()

    def scroll_to_bottom(self):
        # Skip auto-scrolling during drag/resize to ensure 60fps smoothness
        if getattr(self, "_is_dragging", False) or getattr(self, "_is_resizing", False):
            return
        if hasattr(self, "pip_view") and self.pip_view:
            from ui.terminal_renderer import TerminalRenderer
            TerminalRenderer.scroll_to_bottom(self.pip_view, self.tab.term_buffer)

    def set_status(self, text: str):
        if hasattr(self, "status_lbl") and self.status_lbl:
            self.status_lbl.set_text(text)
