#!/usr/bin/env python3
"""
ui.workspace_layout - 2D Reorderable 3-Section Workspace Layout Manager
=======================================================================
Manages the three primary application workspace sections:
1. File Explorer Section ("explorer")
2. Terminal Section ("terminal")
3. File View Section ("code_viewer")

Supports flexible 2D tiling via drag-and-drop AND 1-click presets:
- Side-by-Side (3 Columns): Explorer | Terminal | Code Viewer
- 2 Top Side-by-Side + 1 Bottom Full Width
- 1 Top Full Width + 2 Bottom Side-by-Side
- 1 Left Full Height + 2 Right Stacked Top/Bottom (Bottom Single Width)
- 2 Left Stacked Top/Bottom (Bottom Single Width) + 1 Right Full Height
- Stacked Top-to-Bottom (3 Rows)
- Drag any pane onto Left, Right, Top, Bottom, or outer Full-Width / Full-Height edges
- Dual nested Gtk.Paned with persistent split tree and divider ratios in .agent_settings.json
"""

from __future__ import annotations

import copy
import math
import os
from typing import Any, Callable, Dict, List, Optional, Tuple
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Graphene", "1.0")
from gi.repository import Gdk, GLib, GObject, Graphene, Gtk, Pango

from core.settings import settings_manager

DEFAULT_SECTION_ORDER: Tuple[str, str, str] = ("explorer", "terminal", "code_viewer")

LAYOUT_PRESETS: List[Dict[str, Any]] = [
    {
        "id": "columns",
        "title": "Side-by-Side (3 Columns)",
        "subtitle": "Explorer | Terminal | File View side by side",
        "glyph": "[ A | B | C ]",
    },
    {
        "id": "top_two_bottom_one",
        "title": "2 Top + 1 Bottom (Full Width)",
        "subtitle": "Two panes side by side on top, third spans full bottom width",
        "glyph": "[A|B] / [ C ]",
    },
    {
        "id": "top_one_bottom_two",
        "title": "1 Top (Full Width) + 2 Bottom",
        "subtitle": "First pane spans full top width, two side by side below",
        "glyph": "[ A ] / [B|C]",
    },
    {
        "id": "left_full_right_stack",
        "title": "Left Full + Right Stacked (Bottom Single Width)",
        "subtitle": "Left full height; right column split top/bottom (single width)",
        "glyph": "[A | B/C]",
    },
    {
        "id": "left_stack_right_full",
        "title": "Left Stacked + Right Full (Bottom Single Width)",
        "subtitle": "Left column split top/bottom (single width); right full height",
        "glyph": "[A/B | C]",
    },
    {
        "id": "rows",
        "title": "Stacked Top-to-Bottom (3 Rows)",
        "subtitle": "All three panes stacked vertically",
        "glyph": "[A] / [B] / [C]",
    },
]

_DROP_BORDER_CLASSES = (
    "drop-indicator-left",
    "drop-indicator-right",
    "drop-indicator-top",
    "drop-indicator-bottom",
)


def _split(orientation: str, a: Any, b: Any) -> Dict[str, Any]:
    return {
        "type": "split",
        "orientation": "v" if orientation == "v" else "h",
        "children": [a, b],
    }


def build_tree_from_preset(
    preset_id: str,
    order: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Builds a 3-leaf binary split tree for a named layout preset."""
    leaves = [s for s in (order or list(DEFAULT_SECTION_ORDER)) if s in DEFAULT_SECTION_ORDER]
    for s in DEFAULT_SECTION_ORDER:
        if s not in leaves:
            leaves.append(s)
    s0, s1, s2 = leaves[0], leaves[1], leaves[2]

    if preset_id == "top_two_bottom_one":
        return _split("v", _split("h", s0, s1), s2)
    if preset_id == "top_one_bottom_two":
        return _split("v", s0, _split("h", s1, s2))
    if preset_id == "left_full_right_stack":
        return _split("h", s0, _split("v", s1, s2))
    if preset_id == "left_stack_right_full":
        return _split("h", _split("v", s0, s1), s2)
    if preset_id == "rows":
        return _split("v", s0, _split("v", s1, s2))
    # Default: "columns"
    return _split("h", s0, _split("h", s1, s2))


def flatten_tree_leaves(node: Any) -> List[str]:
    """Returns leaf section IDs in left-to-right / top-to-bottom traversal order."""
    if isinstance(node, str):
        return [node]
    if isinstance(node, dict) and node.get("type") == "split":
        out: List[str] = []
        for ch in node.get("children") or []:
            out.extend(flatten_tree_leaves(ch))
        return out
    return []


def normalize_layout_tree(
    tree: Any,
    fallback_order: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Validates and normalizes a layout tree so it has the exact 3 section leaves."""
    order = [s for s in (fallback_order or list(DEFAULT_SECTION_ORDER)) if s in DEFAULT_SECTION_ORDER]
    for s in DEFAULT_SECTION_ORDER:
        if s not in order:
            order.append(s)

    if not isinstance(tree, dict) or tree.get("type") != "split":
        return build_tree_from_preset("columns", order)

    leaves = flatten_tree_leaves(tree)
    if len(leaves) != 3 or set(leaves) != set(DEFAULT_SECTION_ORDER):
        return build_tree_from_preset("columns", order)

    children = tree.get("children") or []
    if len(children) != 2:
        return build_tree_from_preset("columns", order)

    c0, c1 = children[0], children[1]
    is_c0_split = isinstance(c0, dict) and c0.get("type") == "split" and len(c0.get("children") or []) == 2
    is_c1_split = isinstance(c1, dict) and c1.get("type") == "split" and len(c1.get("children") or []) == 2
    if is_c0_split == is_c1_split:
        return build_tree_from_preset("columns", order)

    return copy.deepcopy(tree)


def _replace_tree_leaves(node: Any, new_order_iter) -> Any:
    if isinstance(node, str):
        return next(new_order_iter)
    if isinstance(node, dict) and node.get("type") == "split":
        return _split(
            node.get("orientation", "h"),
            _replace_tree_leaves(node["children"][0], new_order_iter),
            _replace_tree_leaves(node["children"][1], new_order_iter),
        )
    return node


def remove_leaf_from_tree(node: Any, target_id: str) -> Any:
    """Removes a leaf from the split tree, collapsing its immediate parent split."""
    if isinstance(node, str):
        return None if node == target_id else node
    if isinstance(node, dict) and node.get("type") == "split":
        left = remove_leaf_from_tree(node["children"][0], target_id)
        right = remove_leaf_from_tree(node["children"][1], target_id)
        if left is None:
            return right
        if right is None:
            return left
        return _split(node.get("orientation", "h"), left, right)
    return node


def insert_leaf_relative(node: Any, src_id: str, target_id: str, position: str) -> Any:
    """Replaces leaf `target_id` with a binary split pairing `src_id` and `target_id`."""
    if isinstance(node, str):
        if node != target_id:
            return node
        if position == "left":
            return _split("h", src_id, target_id)
        if position == "right":
            return _split("h", target_id, src_id)
        if position == "top":
            return _split("v", src_id, target_id)
        return _split("v", target_id, src_id)
    if isinstance(node, dict) and node.get("type") == "split":
        return _split(
            node.get("orientation", "h"),
            insert_leaf_relative(node["children"][0], src_id, target_id, position),
            insert_leaf_relative(node["children"][1], src_id, target_id, position),
        )
    return node


def detect_preset_id(tree: Dict[str, Any]) -> str:
    """Identifies the matching preset ID for a normalized 3-leaf split tree."""
    norm = normalize_layout_tree(tree)
    o_root = norm.get("orientation", "h")
    c0, c1 = norm["children"]
    c0_split = isinstance(c0, dict) and c0.get("type") == "split"
    c_inner = c0 if c0_split else c1
    o_inner = c_inner.get("orientation", "h")

    if o_root == "h" and o_inner == "h":
        return "columns"
    if o_root == "v" and o_inner == "v":
        return "rows"
    if o_root == "v" and o_inner == "h":
        return "top_two_bottom_one" if c0_split else "top_one_bottom_two"
    if o_root == "h" and o_inner == "v":
        return "left_stack_right_full" if c0_split else "left_full_right_stack"
    return "columns"


class WorkspaceSectionPane(Gtk.Box):
    """
    A workspace section container with a draggable header bar and 4-way visual drop zones.
    Supports mouse dragging (left/right/top/bottom + full-width/full-height outer edges).
    """

    def __init__(
        self,
        section_id: str,
        title: str,
        icon_name: str,
        layout_manager: "WorkspaceLayoutManager",
        content_widget: Optional[Gtk.Widget] = None,
    ):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.section_id = section_id
        self.title = title
        self.icon_name = icon_name
        self.layout_manager = layout_manager
        self.content_widget = content_widget
        self._drag_active = False
        self._drag_cancelled = False
        self._drag_start_x = 0.0
        self._drag_start_y = 0.0
        self._last_drop_zone = "right"
        self._header_expanded = False
        self._handle_dragging = False
        self._handle_drag_start_y = 0.0
        self._handle_drag_initial_expanded = False

        self.add_css_class("section-drag-pane")
        self.add_css_class(f"section-pane-{section_id}")
        self.set_size_request(120, 90)
        self.set_hexpand(True)
        self.set_vexpand(True)
        self.set_valign(Gtk.Align.FILL)
        self.set_margin_bottom(0)

        # 1. Draggable Section Header Bar (compact floating pill across all workspace sections)
        self.header = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL,
            spacing=5,
        )
        self.header.add_css_class("section-drag-header")
        self.header.add_css_class("section-drag-header-compact")
        self.header.set_valign(Gtk.Align.START)
        self.header.set_halign(Gtk.Align.CENTER)
        self.header.set_hexpand(False)
        self._set_widget_cursor(self.header, "grab")

        # Drag grip handle (dots / grip icon)
        self.grip = Gtk.Image.new_from_icon_name("view-grid-symbolic")
        self.grip.set_pixel_size(12)
        self.grip.add_css_class("section-drag-handle")
        self.grip.set_tooltip_text("Drag left, right, top, or bottom to organize panes")
        self._set_widget_cursor(self.grip, "grab")
        self.header.append(self.grip)

        # Section Icon
        self.icon_img = Gtk.Image.new_from_icon_name(icon_name)
        self.icon_img.set_pixel_size(15)
        self.icon_img.add_css_class("section-header-icon")
        self.header.append(self.icon_img)

        # Title & Subpath Box
        self.title_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.title_box.set_valign(Gtk.Align.CENTER)

        self.title_lbl = Gtk.Label(label=title)
        self.title_lbl.add_css_class("section-drag-title")
        self.title_lbl.set_halign(Gtk.Align.START)
        self.title_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        self.title_lbl.set_max_width_chars(24)
        self.title_box.append(self.title_lbl)

        self.subpath_lbl = Gtk.Label(label="")
        self.subpath_lbl.add_css_class("code-viewer-subpath")
        self.subpath_lbl.set_halign(Gtk.Align.START)
        self.subpath_lbl.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        self.subpath_lbl.set_max_width_chars(22)
        self.subpath_lbl.set_visible(False)
        self.title_box.append(self.subpath_lbl)
        self.header.append(self.title_box)

        # Status Badge / Pill (e.g. Agent Thinking, Writing, Updating)
        self.status_pill = Gtk.Label(label="")
        self.status_pill.add_css_class("code-viewer-status-pill")
        self.status_pill.set_valign(Gtk.Align.CENTER)
        self.status_pill.set_visible(False)
        self.header.append(self.status_pill)

        # Custom Action Buttons Box (populated per section type)
        self.custom_actions_box = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL,
            spacing=3,
        )
        self.custom_actions_box.set_valign(Gtk.Align.CENTER)
        self.header.append(self.custom_actions_box)

        # 2. Content Container
        self.content_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.content_box.set_hexpand(True)
        self.content_box.set_vexpand(True)
        self.content_box.set_valign(Gtk.Align.FILL)
        self.content_box.set_margin_bottom(0)
        if content_widget:
            self.content_box.append(content_widget)

        # Float compact header inside an auto-hiding top-center dock with a small pull handle
        self._header_dock = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self._header_dock.add_css_class("section-header-dock")
        self._header_dock.set_valign(Gtk.Align.START)
        self._header_dock.set_halign(Gtk.Align.CENTER)
        self._header_dock.set_hexpand(False)
        self._header_dock.set_vexpand(False)

        self._header_revealer = Gtk.Revealer()
        self._header_revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_DOWN)
        self._header_revealer.set_transition_duration(160)
        self._header_revealer.set_reveal_child(False)
        self._header_revealer.set_can_target(False)
        self._header_revealer.set_halign(Gtk.Align.CENTER)
        self._header_revealer.set_valign(Gtk.Align.START)
        self._header_revealer.set_child(self.header)
        self._header_dock.append(self._header_revealer)

        self.pull_handle = Gtk.CenterBox()
        self.pull_handle.add_css_class("section-pull-handle")
        self.pull_handle.set_size_request(56, 11)
        self.pull_handle.set_halign(Gtk.Align.CENTER)
        self.pull_handle.set_valign(Gtk.Align.START)
        self.pull_handle.set_hexpand(False)
        self.pull_handle.set_tooltip_text("Grab and drag down to open bar")
        self._set_widget_cursor(self.pull_handle, "grab")

        self._pull_bar = Gtk.Box()
        self._pull_bar.add_css_class("section-pull-bar")
        self._pull_bar.set_size_request(24, 3)
        self._pull_bar.set_halign(Gtk.Align.CENTER)
        self._pull_bar.set_valign(Gtk.Align.CENTER)
        self.pull_handle.set_center_widget(self._pull_bar)
        self._header_dock.append(self.pull_handle)

        self._pane_overlay = Gtk.Overlay()
        self._pane_overlay.set_hexpand(True)
        self._pane_overlay.set_vexpand(True)
        self._pane_overlay.set_valign(Gtk.Align.FILL)
        self._pane_overlay.set_child(self.content_box)
        self._pane_overlay.add_overlay(self._header_dock)
        self.append(self._pane_overlay)

        # 3. Setup Grab-and-Drag Handle & Pane Drag Gestures (no hover auto-open)
        self._setup_header_pull_handle()
        self._setup_gesture_drag()
        self.connect("notify::visible", self._on_pane_visible_changed)

    @staticmethod
    def _set_widget_cursor(widget: Gtk.Widget, cursor_name: str) -> None:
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

    def set_content(self, widget: Gtk.Widget) -> None:
        """Sets or replaces the content area widget."""
        while child := self.content_box.get_first_child():
            self.content_box.remove(child)
        self.content_widget = widget
        if widget:
            self.content_box.append(widget)

    def add_custom_action(self, button: Gtk.Button) -> None:
        """Appends a custom action button to the section header."""
        self._set_widget_cursor(button, "pointer")
        self.custom_actions_box.append(button)

    def update_file_info(
        self,
        filename: str = "",
        subpath: str = "",
        icon_path: Optional[str] = None,
        status_text: str = "",
        is_writing: bool = False,
        icon_name: Optional[str] = None,
    ) -> None:
        """Dynamically updates the section header with file name, icon, path, and agent status."""
        if icon_path and os.path.exists(icon_path):
            self.icon_img.set_from_file(icon_path)
        else:
            self.icon_img.set_from_icon_name(icon_name or self.icon_name)

        display_name = filename if filename else self.title
        self.title_lbl.set_text(display_name)

        if subpath and subpath != "." and subpath != display_name:
            self.subpath_lbl.set_text(subpath)
            self.subpath_lbl.set_visible(True)
        else:
            self.subpath_lbl.set_visible(False)

        if status_text:
            self.status_pill.set_text(status_text)
            self.status_pill.set_visible(True)
            if is_writing:
                self.status_pill.add_css_class("status-writing")
            else:
                self.status_pill.remove_css_class("status-writing")
        else:
            self.status_pill.set_visible(False)

    def update_reorder_buttons(self, can_move_left: bool, can_move_right: bool) -> None:
        """No-op kept for backward compatibility."""
        pass

    def _set_border_indicator(self, side: Optional[str]) -> None:
        for cls in _DROP_BORDER_CLASSES:
            self.remove_css_class(cls)
        if side in ("left", "right", "top", "bottom"):
            self.add_css_class(f"drop-indicator-{side}")

    def _on_pane_visible_changed(self, *_args) -> None:
        if not self.get_visible() and self._header_expanded:
            self.set_header_expanded(False, animate=False)

    def is_header_expanded(self) -> bool:
        """Returns True when the top dragging bar is currently revealed."""
        return bool(self._header_expanded)

    def set_header_expanded(self, expanded: bool, pinned: bool = False, animate: bool = True) -> None:
        """Shows or hides the top dragging bar while keeping the small pull handle accessible."""
        expanded = bool(expanded)
        self._header_expanded = expanded

        if hasattr(self, "_header_revealer") and self._header_revealer:
            self._header_revealer.set_transition_duration(160 if animate else 0)
            self._header_revealer.set_reveal_child(expanded)
            self._header_revealer.set_can_target(expanded)

        if hasattr(self, "pull_handle") and self.pull_handle:
            if expanded:
                self.pull_handle.add_css_class("section-pull-handle-open")
                self.pull_handle.set_size_request(44, 8)
                self.pull_handle.set_tooltip_text("Grab and drag up (or click) to hide bar")
            else:
                self.pull_handle.remove_css_class("section-pull-handle-open")
                self.pull_handle.set_size_request(56, 11)
                self.pull_handle.set_tooltip_text("Grab and drag down to open bar")

        if self.content_widget and hasattr(self.content_widget, "on_section_header_toggled"):
            try:
                self.content_widget.on_section_header_toggled(expanded)
            except Exception:
                pass

    def _setup_header_pull_handle(self) -> None:
        """Opens the top dragging bar only on grab-and-drag-down; drag up or click when open hides it."""
        self.handle_drag = Gtk.GestureDrag.new()
        self.handle_drag.set_button(Gdk.BUTTON_PRIMARY)

        def _on_handle_drag_begin(gesture, _start_x, start_y):
            self._handle_dragging = True
            self._handle_drag_start_y = float(start_y)
            self._handle_drag_initial_expanded = bool(self._header_expanded)
            self._set_widget_cursor(self.pull_handle, "grabbing")
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)

        def _on_handle_drag_update(_gesture, _offset_x, offset_y):
            if not self._handle_drag_initial_expanded:
                if not self._header_expanded and float(offset_y) >= 6.0:
                    self.set_header_expanded(True)
            else:
                if self._header_expanded and float(offset_y) <= -8.0:
                    self.set_header_expanded(False)

        def _on_handle_drag_end(_gesture, offset_x, offset_y):
            self._handle_dragging = False
            self._set_widget_cursor(self.pull_handle, "grab")
            dist2 = float(offset_x) * float(offset_x) + float(offset_y) * float(offset_y)
            if dist2 < 25.0 and self._handle_drag_initial_expanded and self._header_expanded:
                self.set_header_expanded(False)

        def _on_handle_drag_cancel(_gesture, _seq):
            self._handle_dragging = False
            self._set_widget_cursor(self.pull_handle, "grab")

        self.handle_drag.connect("drag-begin", _on_handle_drag_begin)
        self.handle_drag.connect("drag-update", _on_handle_drag_update)
        self.handle_drag.connect("drag-end", _on_handle_drag_end)
        self.handle_drag.connect("cancel", _on_handle_drag_cancel)
        self.pull_handle.add_controller(self.handle_drag)

    def _finish_drag_ui(self) -> None:
        self._drag_active = False
        self.remove_css_class("section-is-dragging")
        self._set_widget_cursor(self.grip, "grab")
        if self.header.has_css_class("section-drag-header-compact"):
            self._set_widget_cursor(self.header, "grab")
        if hasattr(self.layout_manager, "overlay") and self.layout_manager.overlay:
            try:
                self.layout_manager.overlay.set_cursor(None)
            except Exception:
                pass

    def cancel_active_drag(self) -> None:
        """Cancels an in-progress header drag without committing a layout drop."""
        self._drag_cancelled = True
        self._finish_drag_ui()
        if hasattr(self, "gesture_drag") and self.gesture_drag:
            try:
                self.gesture_drag.reset()
            except Exception:
                pass

    def _header_point_to_overlay(self, lx: float, ly: float) -> Tuple[float, float]:
        overlay = getattr(self.layout_manager, "overlay", None)
        if overlay is not None:
            try:
                pt_in = Graphene.Point()
                pt_in.init(float(lx), float(ly))
                ok, pt = self.header.compute_point(overlay, pt_in)
                if ok:
                    return float(pt.x), float(pt.y)
            except Exception:
                pass
            try:
                ok_b, rect = self.compute_bounds(overlay)
                if ok_b:
                    return float(rect.origin.x) + float(lx), float(rect.origin.y) + float(ly)
            except Exception:
                pass
        return float(lx), float(ly)

    # ---------------------------------------------------------------------------
    # Unified Mouse / Touch Drag Implementation (Gtk.GestureDrag)
    # ---------------------------------------------------------------------------
    def _setup_gesture_drag(self) -> None:
        self.gesture_drag = Gtk.GestureDrag.new()
        self.gesture_drag.set_button(Gdk.BUTTON_PRIMARY)
        self.gesture_drag.set_propagation_phase(Gtk.PropagationPhase.BUBBLE)

        def _on_drag_begin(gesture, start_x, start_y):
            if self._is_hit_on_button(self.header, start_x, start_y):
                gesture.set_state(Gtk.EventSequenceState.DENIED)
                return
            self._drag_active = False
            self._drag_cancelled = False
            self._drag_start_x = float(start_x)
            self._drag_start_y = float(start_y)
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)

        def _on_drag_update(gesture, offset_x, offset_y):
            if self._drag_cancelled:
                return
            if not self._drag_active:
                if (offset_x * offset_x + offset_y * offset_y) < 64.0:
                    return
                self._drag_active = True
                self.layout_manager.set_active_drag_source(self.section_id)
                self.add_css_class("section-is-dragging")
                self._set_widget_cursor(self.grip, "grabbing")
                if self.header.has_css_class("section-drag-header-compact"):
                    self._set_widget_cursor(self.header, "grabbing")
                if hasattr(self.layout_manager, "overlay") and self.layout_manager.overlay:
                    self._set_widget_cursor(self.layout_manager.overlay, "grabbing")

            wx, wy = self._header_point_to_overlay(
                self._drag_start_x + float(offset_x),
                self._drag_start_y + float(offset_y),
            )
            self.layout_manager.update_drag_hover(self, wx, wy)

        def _on_drag_cancel(gesture, _sequence):
            self._drag_cancelled = True
            self._finish_drag_ui()
            self.layout_manager.set_active_drag_source(None)
            self.layout_manager.clear_all_drop_indicators()

        def _on_drag_end(gesture, offset_x, offset_y):
            should_drop = self._drag_active and not self._drag_cancelled
            wx, wy = (0.0, 0.0)
            if should_drop:
                wx, wy = self._header_point_to_overlay(
                    self._drag_start_x + float(offset_x),
                    self._drag_start_y + float(offset_y),
                )
            self._finish_drag_ui()
            self._drag_cancelled = False
            self.layout_manager.set_active_drag_source(None)
            self.layout_manager.clear_all_drop_indicators()
            if should_drop:
                self.layout_manager.finish_drag_drop(self, wx, wy)

        self.gesture_drag.connect("drag-begin", _on_drag_begin)
        self.gesture_drag.connect("drag-update", _on_drag_update)
        self.gesture_drag.connect("cancel", _on_drag_cancel)
        self.gesture_drag.connect("drag-end", _on_drag_end)
        self.header.add_controller(self.gesture_drag)


class WorkspaceLayoutManager(GObject.Object):
    """
    Manages the 2D 3-section workspace layout (File Explorer, Terminal, File View).
    Supports left/right side-by-side, top/bottom stacking, 2+1 full-width/single-width
    splits, mouse drag-and-drop reordering, and persistent divider ratios.
    """

    def __init__(self, on_layout_changed: Optional[Callable[[], None]] = None):
        super().__init__()
        self.on_layout_changed = on_layout_changed
        self.active_drag_source: Optional[str] = None
        self._rebuilding = False
        self._save_timer_id: Optional[int] = None
        self._preview_rect: Tuple[int, int, int, int] = (0, 0, 80, 80)
        self._ghost_pos: Tuple[int, int] = (0, 0)

        saved_layout = settings_manager.get_workspace_layout()
        default_order = list(DEFAULT_SECTION_ORDER)
        saved_order = list(saved_layout.get("section_order", default_order))
        for s in default_order:
            if s not in saved_order:
                saved_order.append(s)
        saved_order = saved_order[:3]

        self.layout_tree: Dict[str, Any] = normalize_layout_tree(
            saved_layout.get("layout_tree"),
            fallback_order=saved_order,
        )
        self.order: List[str] = flatten_tree_leaves(self.layout_tree)

        self.pos_0 = int(saved_layout.get("paned_pos_0", 220) or 220)
        self.pos_1 = int(saved_layout.get("paned_pos_1", 620) or 620)
        self.ratio_0 = float(saved_layout.get("paned_ratio_0", 0.24) or 0.24)
        self.ratio_1 = float(saved_layout.get("paned_ratio_1", 0.50) or 0.50)

        self.sections: Dict[str, WorkspaceSectionPane] = {}

        # Dual nested Gtk.Paned whose orientations & nesting mirror self.layout_tree
        self.paned_outer = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        self.paned_outer.add_css_class("workspace-3way-paned")
        self.paned_outer.set_shrink_start_child(False)
        self.paned_outer.set_shrink_end_child(False)
        self.paned_outer.set_hexpand(True)
        self.paned_outer.set_vexpand(True)
        self.paned_outer.set_valign(Gtk.Align.FILL)
        self.paned_outer.set_margin_bottom(0)
        self.paned_outer.set_position(self.pos_0)

        self.paned_inner = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        self.paned_inner.add_css_class("workspace-3way-paned")
        self.paned_inner.set_shrink_start_child(False)
        self.paned_inner.set_shrink_end_child(False)
        self.paned_inner.set_hexpand(True)
        self.paned_inner.set_vexpand(True)
        self.paned_inner.set_valign(Gtk.Align.FILL)
        self.paned_inner.set_margin_bottom(0)
        self.paned_inner.set_position(self.pos_1)

        self.paned_outer.connect("notify::position", self._on_paned_pos_changed)
        self.paned_inner.connect("notify::position", self._on_paned_pos_changed)

        # Floating drop preview overlay (visualizes exact landing region)
        self.drop_preview_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.drop_preview_box.add_css_class("drop-preview-overlay")
        self.drop_preview_box.set_halign(Gtk.Align.FILL)
        self.drop_preview_box.set_valign(Gtk.Align.FILL)
        self.drop_preview_box.set_can_target(False)
        self.drop_preview_box.set_visible(False)

        self.drop_preview_label = Gtk.Label(label="")
        self.drop_preview_label.add_css_class("drop-preview-pill")
        self.drop_preview_label.set_halign(Gtk.Align.CENTER)
        self.drop_preview_label.set_valign(Gtk.Align.CENTER)
        self.drop_preview_label.set_hexpand(True)
        self.drop_preview_label.set_vexpand(True)
        self.drop_preview_box.append(self.drop_preview_label)

        # Floating cursor drag pill (tracks pointer smoothly across all panes & separators)
        self.drag_ghost_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.drag_ghost_box.add_css_class("drag-ghost-pill")
        self.drag_ghost_box.set_halign(Gtk.Align.FILL)
        self.drag_ghost_box.set_valign(Gtk.Align.FILL)
        self.drag_ghost_box.set_can_target(False)
        self.drag_ghost_box.set_visible(False)

        self.drag_ghost_icon = Gtk.Image.new_from_icon_name("view-grid-symbolic")
        self.drag_ghost_icon.set_pixel_size(14)
        self.drag_ghost_box.append(self.drag_ghost_icon)

        self.drag_ghost_label = Gtk.Label(label="")
        self.drag_ghost_label.add_css_class("section-drag-title")
        self.drag_ghost_box.append(self.drag_ghost_label)

        # Overlay wrapper allowing floating widgets (PiP card + drop preview + drag ghost)
        self.overlay = Gtk.Overlay()
        self.overlay.set_hexpand(True)
        self.overlay.set_vexpand(True)
        self.overlay.set_valign(Gtk.Align.FILL)
        self.overlay.set_margin_bottom(0)
        self.overlay.set_child(self.paned_outer)
        self.overlay.add_overlay(self.drop_preview_box)
        self.overlay.add_overlay(self.drag_ghost_box)
        self.overlay.connect("get-child-position", self._on_overlay_get_child_position)

        key_ctrl = Gtk.EventControllerKey.new()
        key_ctrl.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        key_ctrl.connect("key-pressed", self._on_overlay_key_pressed)
        self.overlay.add_controller(key_ctrl)

    def _on_overlay_key_pressed(self, _ctrl, keyval: int, _keycode: int, _state) -> bool:
        if keyval == Gdk.KEY_Escape and self.active_drag_source:
            self.cancel_active_drag()
            return True
        return False

    def cancel_active_drag(self) -> None:
        """Cancels any active pane drag and clears all visual guides."""
        src_id = self.active_drag_source
        self.active_drag_source = None
        if src_id and src_id in self.sections:
            self.sections[src_id].cancel_active_drag()
        self.clear_all_drop_indicators()

    def _on_overlay_get_child_position(
        self,
        overlay: Gtk.Overlay,
        widget: Gtk.Widget,
        allocation: Gdk.Rectangle,
    ) -> bool:
        if widget is self.drop_preview_box:
            ow = max(40, overlay.get_width())
            oh = max(40, overlay.get_height())
            x, y, w, h = self._preview_rect
            w = max(40, min(int(w), ow))
            h = max(40, min(int(h), oh))
            x = max(0, min(int(x), max(0, ow - w)))
            y = max(0, min(int(y), max(0, oh - h)))
            allocation.x = x
            allocation.y = y
            allocation.width = w
            allocation.height = h
            return True

        if widget is self.drag_ghost_box:
            ow = max(40, overlay.get_width())
            oh = max(40, overlay.get_height())
            min_w, nat_w, _, _ = widget.measure(Gtk.Orientation.HORIZONTAL, -1)
            min_h, nat_h, _, _ = widget.measure(Gtk.Orientation.VERTICAL, -1)
            w = max(60, min(max(min_w, nat_w), ow))
            h = max(24, min(max(min_h, nat_h), oh))
            px, py = self._ghost_pos
            gx = max(4, min(int(round(px - w / 2.0)), max(4, ow - w - 4)))
            gy = max(4, min(int(round(py + 14.0)), max(4, oh - h - 4)))
            allocation.x = gx
            allocation.y = gy
            allocation.width = w
            allocation.height = h
            return True

        return False

    @property
    def widget(self) -> Gtk.Widget:
        """Returns the root container widget of the workspace layout."""
        return self.overlay

    def set_active_drag_source(self, section_id: Optional[str]) -> None:
        self.active_drag_source = section_id

    def show_drop_preview(self, label: str, x: int, y: int, width: int, height: int) -> None:
        rect = (max(0, int(x)), max(0, int(y)), max(40, int(width)), max(40, int(height)))
        changed = (rect != self._preview_rect) or (self.drop_preview_label.get_text() != label)
        if self.drop_preview_label.get_text() != label:
            self.drop_preview_label.set_text(label)
        self._preview_rect = rect
        if not self.drop_preview_box.get_visible():
            self.drop_preview_box.set_visible(True)
            changed = True
        if changed:
            self.overlay.queue_allocate()

    def hide_drop_preview(self) -> None:
        if self.drop_preview_box.get_visible():
            self.drop_preview_box.set_visible(False)

    def show_drag_ghost(self, title: str, icon_name: str, wx: float, wy: float) -> None:
        if self.drag_ghost_label.get_text() != title:
            self.drag_ghost_label.set_text(title)
        if icon_name:
            self.drag_ghost_icon.set_from_icon_name(icon_name)
        self._ghost_pos = (int(round(wx)), int(round(wy)))
        if not self.drag_ghost_box.get_visible():
            self.drag_ghost_box.set_visible(True)
        self.overlay.queue_allocate()

    def hide_drag_ghost(self) -> None:
        if self.drag_ghost_box.get_visible():
            self.drag_ghost_box.set_visible(False)

    def register_section(
        self,
        section_id: str,
        title: str,
        icon_name: str,
        content_widget: Gtk.Widget,
    ) -> WorkspaceSectionPane:
        """Registers a section widget and wraps it in a draggable pane."""
        pane = WorkspaceSectionPane(
            section_id=section_id,
            title=title,
            icon_name=icon_name,
            layout_manager=self,
            content_widget=content_widget,
        )
        self.sections[section_id] = pane
        return pane

    def _sync_tree_leaves_from_order(self) -> None:
        """Syncs leaves when external callers mutate `self.order` directly."""
        self.layout_tree = normalize_layout_tree(self.layout_tree, fallback_order=self.order)
        tree_leaves = flatten_tree_leaves(self.layout_tree)
        if len(self.order) == 3 and set(self.order) == set(DEFAULT_SECTION_ORDER) and self.order != tree_leaves:
            self.layout_tree = _replace_tree_leaves(self.layout_tree, iter(self.order))
        self.order = flatten_tree_leaves(self.layout_tree)

    def _default_ratios_for_tree(self) -> Tuple[float, float]:
        o_root = self.layout_tree.get("orientation", "h")
        c0, c1 = self.layout_tree["children"]
        c0_split = isinstance(c0, dict) and c0.get("type") == "split"
        c_inner = c0 if c0_split else c1
        o_inner = c_inner.get("orientation", "h")

        # Explorer side-column defaults to a sleek ~24%, equal splits default to 50%
        if o_root == "h":
            r0 = 0.24 if (not c0_split and c0 == "explorer") else (0.76 if (c0_split and c1 == "explorer") else 0.50)
        else:
            r0 = 0.50

        if o_inner == "h":
            inner_leaves = flatten_tree_leaves(c_inner)
            r1 = 0.26 if inner_leaves and inner_leaves[0] == "explorer" else (0.74 if inner_leaves and inner_leaves[1] == "explorer" else 0.50)
        else:
            r1 = 0.50
        return r0, r1

    def rebuild_layout(self) -> None:
        """Re-attaches section panes into the nested paneds based on self.layout_tree."""
        if len(self.sections) < 3:
            return

        self._sync_tree_leaves_from_order()
        self._rebuilding = True
        try:
            self.paned_outer.set_start_child(None)
            self.paned_outer.set_end_child(None)
            self.paned_inner.set_start_child(None)
            self.paned_inner.set_end_child(None)

            o_root = self.layout_tree.get("orientation", "h")
            c0, c1 = self.layout_tree["children"]
            c0_is_split = isinstance(c0, dict) and c0.get("type") == "split"
            c_inner = c0 if c0_is_split else c1
            o_inner = c_inner.get("orientation", "h")

            self.paned_outer.set_orientation(
                Gtk.Orientation.VERTICAL if o_root == "v" else Gtk.Orientation.HORIZONTAL
            )
            self.paned_inner.set_orientation(
                Gtk.Orientation.VERTICAL if o_inner == "v" else Gtk.Orientation.HORIZONTAL
            )

            inner_0 = self.sections[c_inner["children"][0]]
            inner_1 = self.sections[c_inner["children"][1]]
            self.paned_inner.set_start_child(inner_0)
            self.paned_inner.set_end_child(inner_1)

            if c0_is_split:
                self.paned_outer.set_start_child(self.paned_inner)
                self.paned_outer.set_end_child(self.sections[c1])
            else:
                self.paned_outer.set_start_child(self.sections[c0])
                self.paned_outer.set_end_child(self.paned_inner)

            self._sync_paned_visibility()
            self._apply_ratio_positions()
        finally:
            self._rebuilding = False

        if self._save_timer_id:
            GLib.source_remove(self._save_timer_id)
            self._save_timer_id = None

        settings_manager.save_workspace_layout(
            section_order=self.order,
            pos_0=self.pos_0,
            pos_1=self.pos_1,
            layout_tree=self.layout_tree,
            ratio_0=self.ratio_0,
            ratio_1=self.ratio_1,
        )

        if self.on_layout_changed:
            self.on_layout_changed()

    def apply_preset(self, preset_id: str, order: Optional[List[str]] = None) -> None:
        """Applies a named 2D or 1D layout preset and resets balanced split ratios."""
        target_order = list(order) if order else list(self.order)
        self.layout_tree = build_tree_from_preset(preset_id, target_order)
        self.order = flatten_tree_leaves(self.layout_tree)
        self.ratio_0, self.ratio_1 = self._default_ratios_for_tree()
        self.rebuild_layout()

    def get_current_preset_id(self) -> str:
        return detect_preset_id(self.layout_tree)

    def _compute_visible_pane_count(self) -> int:
        return sum(1 for p in self.sections.values() if p.get_visible())

    def classify_drop(
        self,
        target_pane: WorkspaceSectionPane,
        local_x: float,
        local_y: float,
        src_id: Optional[str] = None,
    ) -> Tuple[str, str, Tuple[int, int, int, int]]:
        """
        Determines the drop zone and live preview rectangle for a pointer inside `target_pane`.
        Outer workspace edges dock full-width / full-height; interior edges split the hovered pane.
        """
        w = max(1, target_pane.get_width())
        h = max(1, target_pane.get_height())
        root_w = max(w, self.overlay.get_width())
        root_h = max(h, self.overlay.get_height())

        # Compute pointer coords relative to root overlay
        wx, wy = float(local_x), float(local_y)
        tx, ty = 0.0, 0.0
        try:
            pt_in = Graphene.Point()
            pt_in.init(float(local_x), float(local_y))
            ok, pt = target_pane.compute_point(self.overlay, pt_in)
            if ok:
                wx, wy = float(pt.x), float(pt.y)
            pt_orig = Graphene.Point()
            pt_orig.init(0.0, 0.0)
            ok2, origin = target_pane.compute_point(self.overlay, pt_orig)
            if ok2:
                tx, ty = float(origin.x), float(origin.y)
        except Exception:
            pass

        visible_cnt = self._compute_visible_pane_count()
        top_edge = 10.0
        edge_margin = max(14.0, min(22.0, 0.04 * min(root_w, root_h)))

        # Outer workspace edges -> Full-Width top/bottom or Full-Height left/right
        if visible_cnt >= 2:
            if wy <= top_edge:
                return "root_top", "Top · Full Width", (4, 4, max(80, root_w - 8), max(80, root_h // 2 - 6))
            if wy >= root_h - edge_margin:
                bh = max(80, root_h // 2 - 6)
                return "root_bottom", "Bottom · Full Width", (4, max(4, root_h - bh - 4), max(80, root_w - 8), bh)
            if wx <= edge_margin:
                return "root_left", "Left · Full Height", (4, 4, max(80, root_w // 3), max(80, root_h - 8))
            if wx >= root_w - edge_margin:
                rw = max(80, root_w // 3)
                return "root_right", "Right · Full Height", (max(4, root_w - rw - 4), 4, rw, max(80, root_h - 8))

        # Interior edges -> relative split inside target_pane
        nx = max(0.0, min(1.0, local_x / float(w)))
        ny = max(0.0, min(1.0, local_y / float(h)))
        dists = {
            "left": nx,
            "right": 1.0 - nx,
            "top": ny,
            "bottom": 1.0 - ny,
        }
        zone = min(dists, key=dists.get)
        single_width = w < int(root_w * 0.85)
        ix, iy = int(round(tx)), int(round(ty))

        if zone == "top":
            lbl = f"Top of {target_pane.title}" + (" · Single Width" if single_width else "")
            return "top", lbl, (ix + 4, iy + 4, max(60, w - 8), max(60, h // 2 - 6))
        if zone == "bottom":
            lbl = f"Bottom of {target_pane.title}" + (" · Single Width" if single_width else "")
            bh = max(60, h // 2 - 6)
            return "bottom", lbl, (ix + 4, iy + max(4, h - bh - 4), max(60, w - 8), bh)
        if zone == "left":
            return "left", f"Left of {target_pane.title}", (ix + 4, iy + 4, max(60, w // 2 - 6), max(60, h - 8))
        rw = max(60, w // 2 - 6)
        return "right", f"Right of {target_pane.title}", (ix + max(4, w - rw - 4), iy + 4, rw, max(60, h - 8))

    def _compute_next_tree(self, src_id: str, target_id: str, position: str) -> Optional[Dict[str, Any]]:
        if src_id not in DEFAULT_SECTION_ORDER:
            return None

        if position.startswith("root_"):
            remaining = remove_leaf_from_tree(self.layout_tree, src_id)
            if remaining is None:
                return None
            if position == "root_top":
                return _split("v", src_id, remaining)
            if position == "root_bottom":
                return _split("v", remaining, src_id)
            if position == "root_left":
                return _split("h", src_id, remaining)
            if position == "root_right":
                return _split("h", remaining, src_id)
            return None

        if target_id not in DEFAULT_SECTION_ORDER or src_id == target_id:
            return None
        if position not in ("left", "right", "top", "bottom"):
            position = "right"

        trimmed = remove_leaf_from_tree(self.layout_tree, src_id)
        if trimmed is None:
            return None
        return normalize_layout_tree(
            insert_leaf_relative(trimmed, src_id, target_id, position),
            fallback_order=self.order,
        )

    def would_drop_change_layout(self, src_id: str, target_id: str, position: str) -> bool:
        """Returns True if dropping `src_id` onto `target_id` at `position` changes the split tree."""
        next_tree = self._compute_next_tree(src_id, target_id, position)
        return next_tree is not None and next_tree != self.layout_tree

    def find_pane_at_overlay_point(
        self,
        wx: float,
        wy: float,
    ) -> Tuple[Optional[WorkspaceSectionPane], float, float]:
        """Resolves a workspace-overlay pointer coordinate to the hovered (or nearest) visible pane."""
        root_w = max(1, self.overlay.get_width())
        root_h = max(1, self.overlay.get_height())
        cx = max(0.0, min(float(root_w - 1), float(wx)))
        cy = max(0.0, min(float(root_h - 1), float(wy)))

        best_pane: Optional[WorkspaceSectionPane] = None
        best_local = (0.0, 0.0)
        best_dist2 = math.inf

        for pane in self.sections.values():
            if not pane.get_visible():
                continue
            try:
                ok, rect = pane.compute_bounds(self.overlay)
            except Exception:
                ok = False
                rect = None
            if not ok or rect is None:
                continue

            px = float(rect.origin.x)
            py = float(rect.origin.y)
            pw = max(1.0, float(rect.size.width))
            ph = max(1.0, float(rect.size.height))

            if px <= cx <= px + pw and py <= cy <= py + ph:
                return pane, cx - px, cy - py

            dx = max(px - cx, 0.0, cx - (px + pw))
            dy = max(py - cy, 0.0, cy - (py + ph))
            dist2 = dx * dx + dy * dy
            if dist2 < best_dist2:
                best_dist2 = dist2
                best_pane = pane
                best_local = (
                    max(0.0, min(pw, cx - px)),
                    max(0.0, min(ph, cy - py)),
                )

        if best_pane is not None:
            return best_pane, best_local[0], best_local[1]
        return None, 0.0, 0.0

    def update_drag_hover(self, src_pane: WorkspaceSectionPane, wx: float, wy: float) -> None:
        """Updates floating ghost pill, border indicator, and drop preview during pointer drag."""
        root_w = max(1, self.overlay.get_width())
        root_h = max(1, self.overlay.get_height())
        cx = max(0.0, min(float(root_w - 1), float(wx)))
        cy = max(0.0, min(float(root_h - 1), float(wy)))

        self.show_drag_ghost(src_pane.title, src_pane.icon_name, cx, cy)
        target_pane, local_x, local_y = self.find_pane_at_overlay_point(cx, cy)
        if target_pane is None:
            self.hide_drop_preview()
            for p in self.sections.values():
                p._set_border_indicator(None)
            return

        zone, label, rect = self.classify_drop(target_pane, local_x, local_y, src_id=src_pane.section_id)
        target_pane._last_drop_zone = zone
        if not self.would_drop_change_layout(src_pane.section_id, target_pane.section_id, zone):
            self.hide_drop_preview()
            for p in self.sections.values():
                p._set_border_indicator(None)
            return

        border_side = zone[5:] if zone.startswith("root_") else zone
        for p in self.sections.values():
            p._set_border_indicator(border_side if p is target_pane else None)
        self.show_drop_preview(label, *rect)

    def finish_drag_drop(self, src_pane: WorkspaceSectionPane, wx: float, wy: float) -> bool:
        """Commits the drop resolved at `(wx, wy)` in overlay coordinates."""
        target_pane, local_x, local_y = self.find_pane_at_overlay_point(wx, wy)
        if target_pane is None:
            return False
        zone, _, _ = self.classify_drop(target_pane, local_x, local_y, src_id=src_pane.section_id)
        if not self.would_drop_change_layout(src_pane.section_id, target_pane.section_id, zone):
            return False
        return self.drop_section(src_pane.section_id, target_pane.section_id, zone)

    def drop_section(self, src_id: str, target_id: str, position: str) -> bool:
        """Applies a 2D drop operation (`left`, `right`, `top`, `bottom`, or `root_*`)."""
        next_tree = self._compute_next_tree(src_id, target_id, position)
        if next_tree is None:
            return False
        self.layout_tree = next_tree
        self.order = flatten_tree_leaves(self.layout_tree)
        self.ratio_0, self.ratio_1 = self._default_ratios_for_tree()
        self.rebuild_layout()
        return True

    def reorder(
        self,
        src_id: str,
        target_id: str,
        place_after: bool = False,
        position: Optional[str] = None,
    ) -> None:
        """Reorders sections cleanly; supports 2D `position` and legacy `place_after`."""
        if position:
            self.drop_section(src_id, target_id, position)
            return

        if src_id not in self.order or target_id not in self.order or src_id == target_id:
            return

        # Keep existing 1D linear sequence behavior when called via legacy place_after API
        new_order = list(self.order)
        new_order.remove(src_id)
        target_idx = new_order.index(target_id)
        if place_after:
            target_idx += 1
        new_order.insert(target_idx, src_id)
        self.layout_tree = _replace_tree_leaves(self.layout_tree, iter(new_order))
        self.order = flatten_tree_leaves(self.layout_tree)
        self.rebuild_layout()

    def shift_section(self, section_id: str, direction: int) -> None:
        """Shifts section backward (-1) or forward (+1) in leaf order."""
        if section_id not in self.order:
            return
        idx = self.order.index(section_id)
        new_idx = idx + direction
        if 0 <= new_idx < len(self.order):
            new_order = list(self.order)
            new_order[idx], new_order[new_idx] = new_order[new_idx], new_order[idx]
            self.layout_tree = _replace_tree_leaves(self.layout_tree, iter(new_order))
            self.order = flatten_tree_leaves(self.layout_tree)
            self.rebuild_layout()

    def set_section_visible(self, section_id: str, visible: bool) -> None:
        """Shows or hides a specific section pane and reclaims its space."""
        if section_id not in self.sections:
            return
        pane = self.sections[section_id]
        if pane.get_visible() == visible:
            return
        pane.set_visible(visible)
        self._sync_paned_visibility()

    def _sync_paned_visibility(self) -> None:
        """Collapses paned_inner when both of its leaf panes are hidden."""
        if len(self.sections) < 3:
            return
        inner_a = self.paned_inner.get_start_child()
        inner_b = self.paned_inner.get_end_child()
        inner_visible = bool(
            (inner_a and inner_a.get_visible()) or (inner_b and inner_b.get_visible())
        )
        if self.paned_inner.get_visible() != inner_visible:
            self.paned_inner.set_visible(inner_visible)
        GLib.idle_add(self._restore_positions)

    def _paned_span(self, paned: Gtk.Paned) -> int:
        return paned.get_height() if paned.get_orientation() == Gtk.Orientation.VERTICAL else paned.get_width()

    def _apply_ratio_positions(self) -> None:
        span0 = self._paned_span(self.paned_outer)
        if span0 > 80:
            p0 = max(100, min(span0 - 100, int(round(self.ratio_0 * span0))))
            self.pos_0 = p0
        else:
            p0 = self.pos_0
        self.paned_outer.set_position(p0)

        o_root = self.paned_outer.get_orientation()
        o_inner = self.paned_inner.get_orientation()
        if span0 > 80:
            if o_root == o_inner:
                c0_is_split = self.paned_outer.get_start_child() is self.paned_inner
                span1 = p0 if c0_is_split else max(0, span0 - p0)
            else:
                span1 = (
                    self.paned_outer.get_height()
                    if o_inner == Gtk.Orientation.VERTICAL
                    else self.paned_outer.get_width()
                )
        else:
            span1 = self._paned_span(self.paned_inner)

        if span1 > 80:
            p1 = max(100, min(span1 - 100, int(round(self.ratio_1 * span1))))
            self.pos_1 = p1
        else:
            p1 = self.pos_1
        self.paned_inner.set_position(p1)

    def _restore_positions(self) -> bool:
        if len(self.sections) < 3:
            return False
        self._rebuilding = True
        try:
            self._apply_ratio_positions()
        finally:
            self._rebuilding = False
        return False

    def is_section_visible(self, section_id: str) -> bool:
        """Checks if a section pane is visible."""
        if section_id in self.sections:
            return self.sections[section_id].get_visible()
        return False

    def clear_all_drop_indicators(self) -> None:
        """Clears drag/drop highlights, ghost pill, and preview overlay from all panes."""
        self.hide_drop_preview()
        self.hide_drag_ghost()
        for pane in self.sections.values():
            pane._set_border_indicator(None)
            pane.remove_css_class("section-is-dragging")

    def _flush_debounced_save(self) -> bool:
        self._save_timer_id = None
        settings_manager.save_workspace_layout(
            section_order=self.order,
            pos_0=self.pos_0,
            pos_1=self.pos_1,
            layout_tree=self.layout_tree,
            ratio_0=self.ratio_0,
            ratio_1=self.ratio_1,
        )
        return False

    def _on_paned_pos_changed(self, paned: Gtk.Paned, _) -> None:
        """Persists splitter positions and ratios when dragged by user."""
        if self._rebuilding:
            return
        pos = paned.get_position()
        if pos <= 0:
            return
        start = paned.get_start_child()
        end = paned.get_end_child()
        if not (start and start.get_visible() and end and end.get_visible()):
            return
        span = self._paned_span(paned)
        if span <= 80:
            return
        ratio = max(0.08, min(0.92, float(pos) / float(span)))
        if paned == self.paned_outer:
            self.pos_0 = pos
            self.ratio_0 = ratio
        elif paned == self.paned_inner:
            self.pos_1 = pos
            self.ratio_1 = ratio
        if self._save_timer_id:
            GLib.source_remove(self._save_timer_id)
        self._save_timer_id = GLib.timeout_add(250, self._flush_debounced_save)
