#!/usr/bin/env python3
"""
ui.workspace_layout - Reorderable 3-Section Workspace Layout Manager
====================================================================
Manages the three primary application workspace sections:
1. File Explorer Section ("explorer")
2. Terminal Section ("terminal")
3. File View Section ("code_viewer")

Enables smooth mouse dragging and reordering of all three sections in any order:
- Native GTK4 Drag & Drop (Gtk.DragSource + Gtk.DropTarget)
- Direct Mouse Dragging gesture (Gtk.GestureDrag)
- Visual drop indicator guides on left and right borders during drag
- Direct mouse drag & drop reordering of sections (grab header / grip to move)
- Dual nested Gtk.Paned with persistent splitter positions
- Automatic persistence to .agent_settings.json
"""

import os
from typing import Callable, Dict, List, Optional
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, GObject, Gtk, Pango

from core.icons import KoraIconManager
from core.settings import settings_manager


class WorkspaceSectionPane(Gtk.Box):
    """
    A workspace section container with a draggable header bar and visual drop zones.
    Supports mouse dragging, GTK drag-and-drop, and 1-click reordering.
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

        self.add_css_class("section-drag-pane")
        self.add_css_class(f"section-pane-{section_id}")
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
        self.grip.set_tooltip_text("Drag with mouse to reorder section")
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

        # Float compact header as an overlay so it only occupies its own pill bounds
        # and does not reserve a full-width dead strip above content_box.
        self._pane_overlay = Gtk.Overlay()
        self._pane_overlay.set_hexpand(True)
        self._pane_overlay.set_vexpand(True)
        self._pane_overlay.set_valign(Gtk.Align.FILL)
        self._pane_overlay.set_child(self.content_box)
        self._pane_overlay.add_overlay(self.header)
        self.append(self._pane_overlay)

        # 3. Setup Drag and Drop Controllers
        self._setup_dnd()
        self._setup_gesture_drag()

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
    ) -> None:
        """Dynamically updates the section header with file name, icon, path, and agent status."""
        if icon_path and os.path.exists(icon_path):
            self.icon_img.set_from_file(icon_path)
        else:
            self.icon_img.set_from_icon_name(self.icon_name)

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
        """No-op: left/right arrow buttons removed in favor of direct mouse drag reordering."""
        pass

    # ---------------------------------------------------------------------------
    # Drag & Drop Implementation (Gtk.DragSource + Gtk.DropTarget)
    # ---------------------------------------------------------------------------
    def _setup_dnd(self) -> None:
        # Drag Source on header and grip
        self.drag_source = Gtk.DragSource.new()
        self.drag_source.set_actions(Gdk.DragAction.MOVE)

        def _on_prepare(src, x, y):
            if self._is_hit_on_button(self.header, x, y):
                return None
            val = GObject.Value(GObject.TYPE_STRING, self.section_id)
            return Gdk.ContentProvider.new_for_value(val)

        def _on_drag_begin(src, drag):
            self.add_css_class("section-is-dragging")
            self._set_widget_cursor(self.grip, "grabbing")
            if self.header.has_css_class("section-drag-header-compact"):
                self._set_widget_cursor(self.header, "grabbing")

        def _on_drag_end(src, drag, delete_data):
            self.remove_css_class("section-is-dragging")
            self.layout_manager.clear_all_drop_indicators()
            self._set_widget_cursor(self.grip, "grab")
            if self.header.has_css_class("section-drag-header-compact"):
                self._set_widget_cursor(self.header, "grab")

        self.drag_source.connect("prepare", _on_prepare)
        self.drag_source.connect("drag-begin", _on_drag_begin)
        self.drag_source.connect("drag-end", _on_drag_end)
        self.header.add_controller(self.drag_source)

        # Drop Target on the whole section pane
        self.drop_target = Gtk.DropTarget.new(GObject.TYPE_STRING, Gdk.DragAction.MOVE)

        def _on_enter(target, x, y):
            return Gdk.DragAction.MOVE

        def _on_motion(target, x, y):
            w = self.get_width()
            if w <= 0:
                return Gdk.DragAction.MOVE
            if x < w / 2:
                self.add_css_class("drop-indicator-left")
                self.remove_css_class("drop-indicator-right")
            else:
                self.add_css_class("drop-indicator-right")
                self.remove_css_class("drop-indicator-left")
            return Gdk.DragAction.MOVE

        def _on_leave(target):
            self.remove_css_class("drop-indicator-left")
            self.remove_css_class("drop-indicator-right")

        def _on_drop(target, value, x, y):
            self.remove_css_class("drop-indicator-left")
            self.remove_css_class("drop-indicator-right")
            src_id = str(value)
            if src_id and src_id != self.section_id:
                w = self.get_width()
                place_after = (x >= w / 2)
                self.layout_manager.reorder(src_id, self.section_id, place_after=place_after)
                return True
            return False

        self.drop_target.connect("enter", _on_enter)
        self.drop_target.connect("motion", _on_motion)
        self.drop_target.connect("leave", _on_leave)
        self.drop_target.connect("drop", _on_drop)
        self.add_controller(self.drop_target)

    # ---------------------------------------------------------------------------
    # Mouse Drag Gesture Implementation (Gtk.GestureDrag)
    # ---------------------------------------------------------------------------
    def _setup_gesture_drag(self) -> None:
        self.gesture_drag = Gtk.GestureDrag.new()
        self.gesture_drag.set_button(Gdk.BUTTON_PRIMARY)

        def _on_drag_begin(gesture, start_x, start_y):
            if self._is_hit_on_button(self.header, start_x, start_y):
                gesture.set_state(Gtk.EventSequenceState.DENIED)
                return
            self.add_css_class("section-is-dragging")

        def _on_drag_update(gesture, offset_x, offset_y):
            if offset_x > 60:
                self.add_css_class("drop-indicator-right")
                self.remove_css_class("drop-indicator-left")
            elif offset_x < -60:
                self.add_css_class("drop-indicator-left")
                self.remove_css_class("drop-indicator-right")
            else:
                self.remove_css_class("drop-indicator-left")
                self.remove_css_class("drop-indicator-right")

        def _on_drag_end(gesture, offset_x, offset_y):
            self.remove_css_class("section-is-dragging")
            self.remove_css_class("drop-indicator-left")
            self.remove_css_class("drop-indicator-right")
            if offset_x > 75:
                self.layout_manager.shift_section(self.section_id, 1)
            elif offset_x < -75:
                self.layout_manager.shift_section(self.section_id, -1)

        self.gesture_drag.connect("drag-begin", _on_drag_begin)
        self.gesture_drag.connect("drag-update", _on_drag_update)
        self.gesture_drag.connect("drag-end", _on_drag_end)
        self.header.add_controller(self.gesture_drag)


class WorkspaceLayoutManager(GObject.Object):
    """
    Manages the 3-section workspace layout (File Explorer, Terminal, File View).
    Houses 2 nested Gtk.Paned with persistent divider positions and real-time mouse drag reordering.
    """

    def __init__(self, on_layout_changed: Optional[Callable[[], None]] = None):
        super().__init__()
        self.on_layout_changed = on_layout_changed

        # Load persisted layout or default
        saved_layout = settings_manager.get_workspace_layout()
        default_order = ["explorer", "terminal", "code_viewer"]
        self.order: List[str] = saved_layout.get("section_order", default_order)
        # Ensure all 3 valid sections exist
        for s in default_order:
            if s not in self.order:
                self.order.append(s)
        self.order = self.order[:3]

        self.pos_0 = saved_layout.get("paned_pos_0", 220)
        self.pos_1 = saved_layout.get("paned_pos_1", 620)

        # Section pane instances registry
        self.sections: Dict[str, WorkspaceSectionPane] = {}

        # 3-way Paned Structure:
        # self.paned_outer
        #   ├── start_child: order[0]
        #   └── end_child: self.paned_inner
        #         ├── start_child: order[1]
        #         └── end_child: order[2]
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

        # Overlay wrapper allowing floating widgets (like PiP card) across the workspace
        self.overlay = Gtk.Overlay()
        self.overlay.set_hexpand(True)
        self.overlay.set_vexpand(True)
        self.overlay.set_valign(Gtk.Align.FILL)
        self.overlay.set_margin_bottom(0)
        self.overlay.set_child(self.paned_outer)

    @property
    def widget(self) -> Gtk.Widget:
        """Returns the root container widget of the workspace layout."""
        return self.overlay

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

    def rebuild_layout(self) -> None:
        """Re-attaches section panes into the nested paneds based on current self.order."""
        if len(self.sections) < 3:
            return

        # Detach existing children cleanly
        self.paned_outer.set_start_child(None)
        self.paned_outer.set_end_child(None)
        self.paned_inner.set_start_child(None)
        self.paned_inner.set_end_child(None)

        s0_id, s1_id, s2_id = self.order[0], self.order[1], self.order[2]
        s0 = self.sections[s0_id]
        s1 = self.sections[s1_id]
        s2 = self.sections[s2_id]

        # Update reorder button sensitivity
        s0.update_reorder_buttons(can_move_left=False, can_move_right=True)
        s1.update_reorder_buttons(can_move_left=True, can_move_right=True)
        s2.update_reorder_buttons(can_move_left=True, can_move_right=False)

        # Mount into Paned tree
        self.paned_outer.set_start_child(s0)
        self.paned_inner.set_start_child(s1)
        self.paned_inner.set_end_child(s2)
        self.paned_outer.set_end_child(self.paned_inner)

        # Re-claim/expand spans for whatever is currently visible
        self._sync_paned_visibility()

        # Restore divider positions
        self.paned_outer.set_position(self.pos_0)
        self.paned_inner.set_position(self.pos_1)

        # Persist layout
        settings_manager.save_workspace_layout(
            section_order=self.order,
            pos_0=self.pos_0,
            pos_1=self.pos_1,
        )

        if self.on_layout_changed:
            self.on_layout_changed()

    def reorder(self, src_id: str, target_id: str, place_after: bool = False) -> None:
        """Reorders sections by placing src_id before or after target_id."""
        if src_id not in self.order or target_id not in self.order or src_id == target_id:
            return

        self.order.remove(src_id)
        target_idx = self.order.index(target_id)
        if place_after:
            target_idx += 1
        self.order.insert(target_idx, src_id)
        self.rebuild_layout()

    def shift_section(self, section_id: str, direction: int) -> None:
        """Shifts section left (-1) or right (+1) in the sequence."""
        if section_id not in self.order:
            return
        idx = self.order.index(section_id)
        new_idx = idx + direction
        if 0 <= new_idx < len(self.order):
            self.order[idx], self.order[new_idx] = self.order[new_idx], self.order[idx]
            self.rebuild_layout()

    def set_section_visible(self, section_id: str, visible: bool) -> None:
        """Shows or hides a specific section pane and reclaims its width."""
        if section_id not in self.sections:
            return
        pane = self.sections[section_id]
        if pane.get_visible() == visible:
            return
        pane.set_visible(visible)
        self._sync_paned_visibility()

    def _sync_paned_visibility(self) -> None:
        """
        Collapses paneds whose children are ALL hidden.

        Gtk.Paned keeps allocating its saved divider position to a child that is
        merely an empty (fully hidden) paned, which leaves a dead strip of width
        instead of letting the remaining section expand. Hiding the empty inner
        paned makes Gtk.Paned hand the whole span to the visible section again.
        """
        if len(self.sections) < 3:
            return
        s1 = self.sections[self.order[1]]
        s2 = self.sections[self.order[2]]
        inner_visible = s1.get_visible() or s2.get_visible()
        if self.paned_inner.get_visible() != inner_visible:
            self.paned_inner.set_visible(inner_visible)
        # Re-apply the saved divider positions once the paneds are mapped again
        # (Gtk clamps positions while a paned is hidden).
        GLib.idle_add(self._restore_positions)

    def _restore_positions(self) -> bool:
        self.paned_outer.set_position(self.pos_0)
        self.paned_inner.set_position(self.pos_1)
        return False

    def is_section_visible(self, section_id: str) -> bool:
        """Checks if a section pane is visible."""
        if section_id in self.sections:
            return self.sections[section_id].get_visible()
        return False

    def clear_all_drop_indicators(self) -> None:
        """Clears drag/drop highlights from all registered section panes."""
        for pane in self.sections.values():
            pane.remove_css_class("drop-indicator-left")
            pane.remove_css_class("drop-indicator-right")
            pane.remove_css_class("section-is-dragging")

    def _on_paned_pos_changed(self, paned: Gtk.Paned, _) -> None:
        """Persists splitter positions when dragged by user."""
        pos = paned.get_position()
        if pos <= 0:
            return
        # Never persist positions measured while a pane of this paned is hidden:
        # Gtk clamps the divider then, which would corrupt the saved split.
        start = paned.get_start_child()
        end = paned.get_end_child()
        if not (start and start.get_visible() and end and end.get_visible()):
            return
        if paned == self.paned_outer:
            self.pos_0 = pos
        elif paned == self.paned_inner:
            self.pos_1 = pos
        settings_manager.save_workspace_layout(
            section_order=self.order,
            pos_0=self.pos_0,
            pos_1=self.pos_1,
        )
