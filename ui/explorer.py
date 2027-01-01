#!/usr/bin/env python3
"""
ui.explorer - VS Code-Style File System Explorer & Live Agent Robot Runner
=========================================================================
- Collapsible directories with '▾' (expanded) and '▸' (collapsed)
- Theme-aware symbolic file & folder icons from the active GTK icon theme
- Live Agent Status Badge (symbolic icon): tracks files the agent is checking or editing
- Modified / Added status indicators ('M' in amber, 'A' in green)
- Smooth auto-scroll tracking active AI target files
- Lazy rendering when hidden (dirty flag) for zero idle overhead
"""

import os
import shutil
import urllib.parse
from typing import Optional, Callable, Set, Dict, List, Tuple

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("GLib", "2.0")
gi.require_version("Pango", "1.0")
from gi.repository import Gdk, Gio, GLib, GObject, Gtk, Pango

from core.icons import SystemIconManager


class VSCodeExplorerView(Gtk.Box):
    """Visual Studio Code-style Hierarchical File System Explorer."""

    def __init__(
        self,
        engine: object,
        on_file_selected_cb: Optional[Callable[[str], None]] = None,
        on_navigate_dir_cb: Optional[Callable[[str], None]] = None,
    ):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.add_css_class("vscode-explorer-pane")
        self.set_size_request(130, -1)
        self.set_vexpand(True)
        self.set_visible(False)

        self.engine = engine
        self.on_file_selected_cb = on_file_selected_cb
        self.on_navigate_dir_cb = on_navigate_dir_cb

        self.agent_active_file: Optional[str] = None
        self.agent_action: str = ""
        self.agent_edited_files: Dict[str, str] = {}
        self.expanded_paths: Set[str] = set()
        self.active_row_widget: Optional[Gtk.Widget] = None
        self.active_row_index: int = -1
        self._current_row_count: int = 0
        self._row_widgets: Dict[str, Gtk.Widget] = {}
        self._row_indices: Dict[str, int] = {}
        self._debounced_scan_id: Optional[int] = None
        self._dirty: bool = False
        self.selected_path: Optional[str] = None
        self._clipboard_paths: List[str] = []
        self._clipboard_mode: str = "copy"  # "copy" | "cut"
        self._active_context_pop: Optional[Gtk.Popover] = None
        self.section_pane: Optional[object] = None

        self.set_focusable(True)

        self._build_header()
        self._build_robot_banner()
        self._build_tree_scroll()
        self._setup_keyboard_shortcuts()
        self.connect("notify::visible", self._on_visible_changed)

    def set_section_pane(self, pane: Optional[object]) -> None:
        """Associates this explorer with its WorkspaceSectionPane and hides the duplicate inner header."""
        self.section_pane = pane
        if hasattr(self, "header_box") and self.header_box:
            self.header_box.set_visible(pane is None)
        is_compact_pane = bool(
            pane is not None
            and hasattr(pane, "header")
            and pane.header is not None
            and pane.header.has_css_class("section-drag-header-compact")
        )
        if is_compact_pane:
            self.add_css_class("vscode-explorer-compact-header")
        else:
            self.remove_css_class("vscode-explorer-compact-header")
        expanded = bool(
            is_compact_pane
            and hasattr(pane, "is_header_expanded")
            and pane.is_header_expanded()
        )
        self.on_section_header_toggled(expanded)
        self.sync_header()

    def on_section_header_toggled(self, expanded: bool) -> None:
        """Adjusts the agent status banner spacing when the floating top bar opens or hides."""
        is_compact = self.has_css_class("vscode-explorer-compact-header")
        if hasattr(self, "robot_banner") and self.robot_banner:
            if not is_compact:
                self.robot_banner.set_margin_top(0)
            else:
                self.robot_banner.set_margin_top(49 if expanded else 14)

    def sync_header(self) -> None:
        """Pushes active workspace folder name to the single section pane header."""
        if self.section_pane and hasattr(self.section_pane, "update_file_info"):
            root = getattr(self.engine, "cwd", os.getcwd())
            folder_name = os.path.basename(root) or "WORKSPACE"
            self.section_pane.update_file_info(
                filename="Explorer",
                subpath=folder_name,
            )

    def _on_visible_changed(self, *_):
        if self.get_visible() and self._dirty:
            self._dirty = False
            self.rescan(force=True)

    def _build_header(self):
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        header.add_css_class("vscode-explorer-header")
        self.header_box = header

        # Workspace Title
        title_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        ico = SystemIconManager.get_folder_icon_image("workspace", is_open=True, pixel_size=15)
        ico.add_css_class("vscode-folder-icon")
        cwd = getattr(self.engine, "cwd", os.getcwd())
        self.workspace_lbl = Gtk.Label(label=f"EXPLORER: {os.path.basename(cwd) or 'WORKSPACE'}")
        self.workspace_lbl.add_css_class("vscode-explorer-title")
        self.workspace_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        self.workspace_lbl.set_hexpand(True)
        self.workspace_lbl.set_xalign(0)
        title_box.append(ico)
        title_box.append(self.workspace_lbl)
        header.append(title_box)

        # Action buttons: Copy, Cut, Paste, Refresh
        copy_btn = Gtk.Button(tooltip_text="Copy Selected File/Folder (Ctrl+C)")
        copy_btn.set_child(SystemIconManager.get_action_icon_image("edit-copy", 14))
        copy_btn.add_css_class("flat")
        copy_btn.add_css_class("vscode-explorer-icon-btn")
        copy_btn.connect("clicked", lambda _: self.copy_selected(cut=False))
        header.append(copy_btn)

        paste_btn = Gtk.Button(tooltip_text="Paste File/Folder (Ctrl+V)")
        paste_btn.set_child(SystemIconManager.get_action_icon_image("edit-paste", 14))
        paste_btn.add_css_class("flat")
        paste_btn.add_css_class("vscode-explorer-icon-btn")
        paste_btn.connect("clicked", lambda _: self.paste_from_clipboard())
        header.append(paste_btn)

        ref_btn = Gtk.Button(tooltip_text="Refresh File Tree")
        ref_btn.set_child(SystemIconManager.get_action_icon_image("view-refresh", 14))
        ref_btn.add_css_class("flat")
        ref_btn.add_css_class("vscode-explorer-icon-btn")
        ref_btn.connect("clicked", lambda _: self.rescan())
        header.append(ref_btn)

        self.append(header)

    def _build_robot_banner(self):
        self.robot_banner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.robot_banner.add_css_class("vscode-robot-banner")

        self.robot_ico = SystemIconManager.get_agent_icon_image(pixel_size=15)
        self.robot_ico.add_css_class("vscode-robot-icon")
        self.robot_lbl = Gtk.Label(label="Agent Idle • No active file checks")
        self.robot_lbl.add_css_class("vscode-robot-status")
        self.robot_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        self.robot_lbl.set_hexpand(True)
        self.robot_lbl.set_xalign(0)

        self.robot_banner.append(self.robot_ico)
        self.robot_banner.append(self.robot_lbl)

        banner_click = Gtk.GestureClick()
        def _on_banner_clicked(*_):
            if self.agent_active_file and self.on_file_selected_cb:
                self.on_file_selected_cb(self.agent_active_file)
        banner_click.connect("pressed", _on_banner_clicked)
        self.robot_banner.add_controller(banner_click)

        self.append(self.robot_banner)

    def _build_tree_scroll(self):
        self.tree_scroll = Gtk.ScrolledWindow()
        self.tree_scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        self.tree_scroll.set_vexpand(True)
        self.tree_scroll.set_hexpand(True)

        self.tree_container = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        self.tree_container.add_css_class("vscode-tree-container")

        bg_rclick = Gtk.GestureClick()
        bg_rclick.set_button(Gdk.BUTTON_SECONDARY)
        bg_rclick.connect(
            "pressed",
            lambda g, n, x, y: self._show_context_menu(self.tree_container, x, y, target_path=None),
        )
        self.tree_container.add_controller(bg_rclick)

        self.tree_scroll.set_child(self.tree_container)
        self.append(self.tree_scroll)

    def _setup_keyboard_shortcuts(self) -> None:
        key_ctrl = Gtk.EventControllerKey()

        def _on_key_pressed(_ctrl, keyval, _keycode, state):
            ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
            if not ctrl:
                return False
            if keyval in (Gdk.KEY_c, Gdk.KEY_C):
                self.copy_selected(cut=False)
                return True
            if keyval in (Gdk.KEY_x, Gdk.KEY_X):
                self.copy_selected(cut=True)
                return True
            if keyval in (Gdk.KEY_v, Gdk.KEY_V):
                self.paste_from_clipboard()
                return True
            if keyval in (Gdk.KEY_d, Gdk.KEY_D):
                if self.selected_path:
                    self.duplicate_path(self.selected_path)
                return True
            return False

        key_ctrl.connect("key-pressed", _on_key_pressed)
        self.add_controller(key_ctrl)

    # ------------------------------------------------------------------
    # File Copy / Cut / Paste / Duplicate Engine
    # ------------------------------------------------------------------
    def _set_status_note(self, msg: str) -> None:
        if hasattr(self, "robot_lbl") and self.robot_lbl:
            self.robot_lbl.set_text(msg)

    @staticmethod
    def _resolve_unique_dest(dest_dir: str, name: str) -> str:
        """Generates a non-colliding target path in dest_dir (e.g. 'file copy.py')."""
        candidate = os.path.join(dest_dir, name)
        if not os.path.exists(candidate):
            return candidate
        base, ext = os.path.splitext(name) if not os.path.isdir(os.path.join(dest_dir, name)) else (name, "")
        idx = 1
        while True:
            suffix = " copy" if idx == 1 else f" copy {idx}"
            cand = os.path.join(dest_dir, f"{base}{suffix}{ext}")
            if not os.path.exists(cand):
                return cand
            idx += 1

    def _get_target_paste_dir(self, context_path: Optional[str] = None) -> str:
        target = context_path or self.selected_path
        if target:
            abs_t = os.path.abspath(target)
            if os.path.isdir(abs_t):
                return abs_t
            parent = os.path.dirname(abs_t)
            if os.path.isdir(parent):
                return parent
        return os.path.abspath(getattr(self.engine, "cwd", os.getcwd()))

    @staticmethod
    def _write_paths_to_system_clipboard(paths: List[str]) -> None:
        try:
            display = Gdk.Display.get_default()
            if not display:
                return
            clipboard = display.get_clipboard()
            if not clipboard:
                return
            gfiles = [Gio.File.new_for_path(p) for p in paths if os.path.exists(p)]
            if not gfiles:
                return
            providers = []
            if hasattr(Gdk, "FileList"):
                fl = Gdk.FileList.new_from_list(gfiles)
                providers.append(Gdk.ContentProvider.new_for_value(GObject.Value(Gdk.FileList, fl)))
            uri_list = "\r\n".join(gf.get_uri() for gf in gfiles) + "\r\n"
            providers.append(Gdk.ContentProvider.new_for_bytes("text/uri-list", GLib.Bytes.new(uri_list.encode("utf-8"))))
            providers.append(Gdk.ContentProvider.new_for_value(GObject.Value(GObject.TYPE_STRING, "\n".join(paths))))
            clipboard.set_content(Gdk.ContentProvider.new_union(providers))
        except Exception:
            pass

    def copy_paths(self, paths: List[str], cut: bool = False) -> Tuple[bool, str]:
        valid = [os.path.abspath(p) for p in paths if p and os.path.exists(p)]
        if not valid:
            return False, "No valid file or folder selected to copy."
        self._clipboard_paths = valid
        self._clipboard_mode = "cut" if cut else "copy"
        self._write_paths_to_system_clipboard(valid)
        verb = "Cut" if cut else "Copied"
        label = os.path.basename(valid[0]) if len(valid) == 1 else f"{len(valid)} items"
        msg = f"{verb} {label} • Press Ctrl+V or right-click to paste"
        self._set_status_note(msg)
        if cut:
            self.rescan(force=True)
        return True, msg

    def copy_selected(self, cut: bool = False) -> Tuple[bool, str]:
        if not self.selected_path or not os.path.exists(self.selected_path):
            msg = "Select a file or folder in Explorer first."
            self._set_status_note(msg)
            return False, msg
        return self.copy_paths([self.selected_path], cut=cut)

    def copy_path_text(self, path: str) -> None:
        abs_p = os.path.abspath(path)
        try:
            display = Gdk.Display.get_default()
            if display and display.get_clipboard():
                display.get_clipboard().set(abs_p)
        except Exception:
            pass
        self._set_status_note(f"Copied path: {os.path.basename(abs_p)}")

    def paste_paths_to_dir(
        self,
        src_paths: List[str],
        dest_dir: str,
        cut: bool = False,
    ) -> Tuple[bool, str, List[str]]:
        abs_dest_dir = os.path.abspath(dest_dir)
        if not os.path.isdir(abs_dest_dir):
            return False, f"Destination folder not found: {abs_dest_dir}", []

        pasted: List[str] = []
        errors: List[str] = []

        for raw_src in src_paths:
            src = os.path.abspath(raw_src)
            if not os.path.exists(src):
                errors.append(f"Missing: {os.path.basename(src)}")
                continue

            # Guard against copying/moving a folder into itself or its descendant
            if os.path.isdir(src) and (abs_dest_dir == src or abs_dest_dir.startswith(src + os.sep)):
                errors.append(f"Cannot paste '{os.path.basename(src)}' inside itself")
                continue

            base_name = os.path.basename(src)
            if cut and os.path.dirname(src) == abs_dest_dir:
                # Moving into same folder is a no-op
                pasted.append(src)
                continue

            target = self._resolve_unique_dest(abs_dest_dir, base_name)
            try:
                if cut:
                    shutil.move(src, target)
                elif os.path.isdir(src):
                    shutil.copytree(src, target, symlinks=True)
                else:
                    shutil.copy2(src, target)
                pasted.append(target)
            except Exception as e:
                errors.append(f"{base_name}: {e}")

        if cut and pasted:
            self._clipboard_paths = []
            self._clipboard_mode = "copy"

        if pasted:
            self.selected_path = pasted[-1]
            self.expanded_paths.add(abs_dest_dir)
            self.rescan(force=True)
            names = ", ".join(os.path.basename(p) for p in pasted[:3])
            if len(pasted) > 3:
                names += f" (+{len(pasted) - 3})"
            verb = "Moved" if cut else "Pasted"
            msg = f"{verb} {names} into {os.path.basename(abs_dest_dir) or abs_dest_dir}"
            if errors:
                msg += f" ({len(errors)} error)"
            self._set_status_note(msg)
            return True, msg, pasted

        err_msg = "; ".join(errors) if errors else "Nothing pasted."
        self._set_status_note(err_msg)
        return False, err_msg, []

    @staticmethod
    def _parse_paths_from_text(raw: str) -> List[str]:
        paths: List[str] = []
        for line in (raw or "").splitlines():
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            if s.startswith("file://"):
                parsed = urllib.parse.urlparse(s)
                p = urllib.parse.unquote(parsed.path)
                if p and os.path.exists(p):
                    paths.append(os.path.abspath(p))
            elif os.path.exists(s):
                paths.append(os.path.abspath(s))
        return paths

    def paste_from_clipboard(
        self,
        dest_dir: Optional[str] = None,
        on_done: Optional[Callable[[bool, str], None]] = None,
    ) -> None:
        """Pastes files from system Gdk.Clipboard (or internal Explorer clipboard) into dest_dir."""
        target_dir = self._get_target_paste_dir(dest_dir)

        def _finish_with_paths(paths: List[str], cut: bool):
            ok, msg, _ = self.paste_paths_to_dir(paths, target_dir, cut=cut)
            if on_done:
                on_done(ok, msg)

        try:
            display = Gdk.Display.get_default()
            clipboard = display.get_clipboard() if display else None
        except Exception:
            clipboard = None

        if clipboard is not None:
            formats = clipboard.get_formats()
            if hasattr(Gdk, "FileList") and formats and formats.contain_gtype(Gdk.FileList):
                def _on_files_read(cb, res):
                    try:
                        val = cb.read_value_finish(res)
                        files = val.get_files() if val else []
                        sys_paths = [os.path.abspath(gf.get_path()) for gf in files if gf and gf.get_path()]
                    except Exception:
                        sys_paths = []
                    if sys_paths:
                        use_cut = (self._clipboard_mode == "cut" and sys_paths == self._clipboard_paths)
                        _finish_with_paths(sys_paths, use_cut)
                    elif self._clipboard_paths:
                        _finish_with_paths(list(self._clipboard_paths), self._clipboard_mode == "cut")
                    else:
                        self._set_status_note("Clipboard has no files to paste.")
                        if on_done:
                            on_done(False, "Clipboard has no files to paste.")

                clipboard.read_value_async(Gdk.FileList, GLib.PRIORITY_DEFAULT, None, _on_files_read)
                return

            if formats and (formats.contain_mime_type("text/uri-list") or formats.contain_gtype(GObject.TYPE_STRING)):
                def _on_text_read(cb, res):
                    try:
                        txt = cb.read_text_finish(res) or ""
                    except Exception:
                        txt = ""
                    sys_paths = self._parse_paths_from_text(txt)
                    if sys_paths:
                        use_cut = (self._clipboard_mode == "cut" and sys_paths == self._clipboard_paths)
                        _finish_with_paths(sys_paths, use_cut)
                    elif self._clipboard_paths:
                        _finish_with_paths(list(self._clipboard_paths), self._clipboard_mode == "cut")
                    else:
                        self._set_status_note("Clipboard has no files to paste.")
                        if on_done:
                            on_done(False, "Clipboard has no files to paste.")

                clipboard.read_text_async(None, _on_text_read)
                return

        if self._clipboard_paths:
            _finish_with_paths(list(self._clipboard_paths), self._clipboard_mode == "cut")
        else:
            self._set_status_note("Clipboard is empty. Copy a file first (Ctrl+C).")
            if on_done:
                on_done(False, "Clipboard is empty.")

    def duplicate_path(self, path: str) -> Tuple[bool, str]:
        abs_p = os.path.abspath(path)
        if not os.path.exists(abs_p):
            return False, "File or folder no longer exists."
        ok, msg, _ = self.paste_paths_to_dir([abs_p], os.path.dirname(abs_p), cut=False)
        return ok, msg

    def _show_context_menu(
        self,
        anchor_widget: Gtk.Widget,
        x: float,
        y: float,
        target_path: Optional[str],
    ) -> None:
        if self._active_context_pop is not None:
            try:
                self._active_context_pop.popdown()
            except Exception:
                pass
            self._active_context_pop = None

        if target_path:
            self.selected_path = os.path.abspath(target_path)

        pop = Gtk.Popover()
        pop.set_parent(anchor_widget)
        pop.set_has_arrow(False)
        pop.set_autohide(True)
        try:
            rect = Gdk.Rectangle()
            rect.x = int(x)
            rect.y = int(y)
            rect.width = 1
            rect.height = 1
            pop.set_pointing_to(rect)
        except Exception:
            pass

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        box.add_css_class("vscode-context-menu")
        box.set_size_request(190, -1)

        def _add_item(label: str, icon_name: str, callback: Callable[[], None], sensitive: bool = True):
            btn = Gtk.Button()
            btn.add_css_class("flat")
            btn.add_css_class("vscode-context-btn")
            btn.set_sensitive(sensitive)
            row_b = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            ico = Gtk.Image.new_from_icon_name(icon_name)
            ico.set_pixel_size(14)
            lbl = Gtk.Label(label=label, xalign=0)
            lbl.set_hexpand(True)
            row_b.append(ico)
            row_b.append(lbl)
            btn.set_child(row_b)

            def _clicked(_):
                pop.popdown()
                callback()

            btn.connect("clicked", _clicked)
            box.append(btn)

        paste_dir = self._get_target_paste_dir(target_path)
        has_internal = bool(self._clipboard_paths)
        has_sys = False
        try:
            disp = Gdk.Display.get_default()
            cb = disp.get_clipboard() if disp else None
            if cb:
                fmts = cb.get_formats()
                has_sys = bool(
                    fmts and (
                        (hasattr(Gdk, "FileList") and fmts.contain_gtype(Gdk.FileList))
                        or fmts.contain_mime_type("text/uri-list")
                        or fmts.contain_gtype(GObject.TYPE_STRING)
                    )
                )
        except Exception:
            pass

        if target_path:
            abs_p = os.path.abspath(target_path)
            _add_item("Copy  (Ctrl+C)", "edit-copy-symbolic", lambda p=abs_p: self.copy_paths([p], cut=False))
            _add_item("Cut  (Ctrl+X)", "edit-cut-symbolic", lambda p=abs_p: self.copy_paths([p], cut=True))
            _add_item(
                "Paste Here  (Ctrl+V)",
                "edit-paste-symbolic",
                lambda d=paste_dir: self.paste_from_clipboard(dest_dir=d),
                sensitive=(has_internal or has_sys),
            )
            _add_item("Duplicate  (Ctrl+D)", "edit-copy-symbolic", lambda p=abs_p: self.duplicate_path(p))
            box.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))
            _add_item("Copy Path", "edit-paste-symbolic", lambda p=abs_p: self.copy_path_text(p))
        else:
            _add_item(
                "Paste into Workspace  (Ctrl+V)",
                "edit-paste-symbolic",
                lambda d=paste_dir: self.paste_from_clipboard(dest_dir=d),
                sensitive=(has_internal or has_sys),
            )
            _add_item("Refresh", "view-refresh-symbolic", lambda: self.rescan(force=True))

        pop.set_child(box)

        def _on_closed(_p):
            if self._active_context_pop is pop:
                self._active_context_pop = None
            GLib.idle_add(lambda: (pop.unparent(), False)[1])

        pop.connect("closed", _on_closed)
        self._active_context_pop = pop
        pop.popup()

    def rescan(self, force: bool = False):
        if not force and not self.get_visible():
            self._dirty = True
            return
        self._dirty = False

        root = getattr(self.engine, "cwd", os.getcwd())
        self.workspace_lbl.set_text(f"EXPLORER: {os.path.basename(root) or 'ROOT'}")
        self.sync_header()

        self.active_row_widget = None
        self.active_row_index = -1
        self._current_row_count = 0
        self._row_widgets.clear()
        self._row_indices.clear()
        if self._debounced_scan_id:
            try:
                GLib.source_remove(self._debounced_scan_id)
            except Exception:
                pass
            self._debounced_scan_id = None

        while child := self.tree_container.get_first_child():
            self.tree_container.remove(child)

        if not os.path.isdir(root):
            empty_lbl = Gtk.Label(label="Folder not found")
            empty_lbl.add_css_class("dim-label")
            self.tree_container.append(empty_lbl)
            return

        self._render_dir(root, depth=0)

        if self.agent_active_file and (self.active_row_widget or self.active_row_index >= 0):
            self.scroll_to_active_file()

    def _render_dir(self, dir_path: str, depth: int):
        if depth > 5:
            return

        try:
            items = sorted(os.listdir(dir_path))
        except Exception:
            return

        dirs = [
            i for i in items
            if not i.startswith(".")
            and i not in ("node_modules", ".venv", "__pycache__", "dist", "build")
            and os.path.isdir(os.path.join(dir_path, i))
        ]
        files = [
            i for i in items
            if not i.startswith(".")
            and not os.path.isdir(os.path.join(dir_path, i))
        ]

        for d in dirs:
            p = os.path.join(dir_path, d)
            abs_p = os.path.abspath(p)
            is_active_dir = bool(self.agent_active_file and self.agent_active_file == abs_p)
            is_ancestor = bool(self.agent_active_file and (self.agent_active_file.startswith(abs_p + os.sep) or is_active_dir))
            is_expanded = (p in self.expanded_paths) or is_ancestor

            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
            row.add_css_class("vscode-tree-row")
            row.add_css_class("vscode-folder-row")
            if self.selected_path == abs_p:
                row.add_css_class("vscode-row-selected")
            if self._clipboard_mode == "cut" and abs_p in self._clipboard_paths:
                row.add_css_class("vscode-row-cut")
            if is_ancestor:
                row.add_css_class("vscode-folder-active-ancestor")
            if is_active_dir:
                self.active_row_widget = row
                self.active_row_index = self._current_row_count
                row.add_css_class("vscode-row-active-agent")
                act = self.agent_action.lower()
                if "check" in act:
                    row.add_css_class("vscode-row-active-checking")
                elif "writ" in act or "creat" in act:
                    row.add_css_class("vscode-row-active-writing")
                else:
                    row.add_css_class("vscode-row-active-updating")

            row.set_margin_start(depth * 14 + 6)

            chev = Gtk.Label(label="▾" if is_expanded else "▸")
            chev.add_css_class("vscode-chev-icon")
            row.append(chev)

            ico = SystemIconManager.get_folder_icon_image(d, is_open=is_expanded, pixel_size=15)
            ico.add_css_class("vscode-folder-icon")
            if is_active_dir or is_ancestor:
                ico.add_css_class("vscode-icon-active")
            row.append(ico)

            lbl = Gtk.Label(label=d)
            lbl.add_css_class("vscode-item-name")
            if is_active_dir:
                lbl.add_css_class("vscode-item-name-active")
            lbl.set_ellipsize(Pango.EllipsizeMode.END)
            lbl.set_xalign(0)
            row.append(lbl)

            spacer = Gtk.Box()
            spacer.set_hexpand(True)
            row.append(spacer)

            if is_ancestor:
                bot_badge = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=3)
                bot_badge.add_css_class("vscode-badge-robot-box")
                badge_ico = SystemIconManager.get_agent_icon_image(pixel_size=12)
                badge_ico.add_css_class("vscode-badge-robot-icon")
                bot_badge.append(badge_ico)
                row.append(bot_badge)

            click = Gtk.GestureClick()
            def on_dir_clicked(gesture, n_press, x, y, path=p, abs_path=abs_p):
                self.grab_focus()
                self.selected_path = abs_path
                if n_press == 2 and self.on_navigate_dir_cb:
                    self.on_navigate_dir_cb(path)
                else:
                    if path in self.expanded_paths:
                        self.expanded_paths.remove(path)
                    else:
                        self.expanded_paths.add(path)
                    self.rescan()
            click.connect("pressed", on_dir_clicked)
            row.add_controller(click)

            rclick = Gtk.GestureClick()
            rclick.set_button(Gdk.BUTTON_SECONDARY)
            rclick.connect(
                "pressed",
                lambda g, n, x, y, r=row, ap=abs_p: (
                    self.grab_focus(),
                    self._show_context_menu(r, x, y, target_path=ap),
                ),
            )
            row.add_controller(rclick)

            self._row_widgets[abs_p] = row
            self._row_indices[abs_p] = self._current_row_count
            self.tree_container.append(row)
            self._current_row_count += 1

            if is_expanded:
                self._render_dir(p, depth + 1)

        for f in files:
            p = os.path.join(dir_path, f)
            abs_p = os.path.abspath(p)
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
            row.add_css_class("vscode-tree-row")
            row.add_css_class("vscode-file-row")
            if self.selected_path == abs_p:
                row.add_css_class("vscode-row-selected")
            if self._clipboard_mode == "cut" and abs_p in self._clipboard_paths:
                row.add_css_class("vscode-row-cut")
            row.set_margin_start(depth * 14 + 18)

            is_agent_active = bool(self.agent_active_file and self.agent_active_file == abs_p)
            if is_agent_active:
                self.active_row_widget = row
                self.active_row_index = self._current_row_count
                row.add_css_class("vscode-row-active-agent")
                act = self.agent_action.lower()
                if "check" in act:
                    row.add_css_class("vscode-row-active-checking")
                elif "writ" in act or "creat" in act:
                    row.add_css_class("vscode-row-active-writing")
                else:
                    row.add_css_class("vscode-row-active-updating")

            ico = SystemIconManager.get_file_icon_image(f, pixel_size=15)
            ico.add_css_class("vscode-file-icon")
            if is_agent_active:
                ico.add_css_class("vscode-icon-active")
            row.append(ico)

            lbl = Gtk.Label(label=f)
            lbl.add_css_class("vscode-item-name")
            if is_agent_active:
                lbl.add_css_class("vscode-item-name-active")
            lbl.set_ellipsize(Pango.EllipsizeMode.END)
            lbl.set_xalign(0)
            row.append(lbl)

            spacer = Gtk.Box()
            spacer.set_hexpand(True)
            row.append(spacer)

            if is_agent_active:
                act = self.agent_action.lower()
                if "check" in act:
                    act_badge_cls = "vscode-badge-robot-checking"
                    act_text = "checking"
                elif "writ" in act or "creat" in act:
                    act_badge_cls = "vscode-badge-robot-writing"
                    act_text = "creating"
                else:
                    act_badge_cls = "vscode-badge-robot-updating"
                    act_text = "updating"

                bot_badge = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
                bot_badge.add_css_class(act_badge_cls)
                badge_ico = SystemIconManager.get_agent_icon_image(pixel_size=12)
                badge_ico.add_css_class("vscode-badge-robot-icon")
                bot_badge.append(badge_ico)
                bot_lbl = Gtk.Label(label=act_text)
                bot_lbl.add_css_class("vscode-badge-robot-text")
                bot_badge.append(bot_lbl)
                row.append(bot_badge)
            elif abs_p in self.agent_edited_files:
                act = self.agent_edited_files[abs_p]
                mod_lbl = "● M" if act == "edit" else "● A"
                mod_badge = Gtk.Label(label=mod_lbl)
                mod_badge.add_css_class("vscode-badge-mod" if act == "edit" else "vscode-badge-new")
                mod_badge.set_tooltip_text(f"Agent {act}ed file")
                row.append(mod_badge)

            click = Gtk.GestureClick()
            def on_file_clicked(gesture, n_press, x, y, path=p, abs_path=abs_p):
                self.grab_focus()
                self.selected_path = abs_path
                if self.on_file_selected_cb:
                    self.on_file_selected_cb(path)
                self.rescan()
            click.connect("pressed", on_file_clicked)
            row.add_controller(click)

            rclick = Gtk.GestureClick()
            rclick.set_button(Gdk.BUTTON_SECONDARY)
            rclick.connect(
                "pressed",
                lambda g, n, x, y, r=row, ap=abs_p: (
                    self.grab_focus(),
                    self._show_context_menu(r, x, y, target_path=ap),
                ),
            )
            row.add_controller(rclick)

            self._row_widgets[abs_p] = row
            self._row_indices[abs_p] = self._current_row_count
            self.tree_container.append(row)
            self._current_row_count += 1

    @staticmethod
    def _apply_row_agent_css(row: Optional[Gtk.Widget], action: str, active: bool) -> None:
        """Toggles agent active highlight classes in O(1) without rebuilding the tree."""
        if not row:
            return
        for cls_name in (
            "vscode-row-active-agent",
            "vscode-row-active-checking",
            "vscode-row-active-writing",
            "vscode-row-active-updating",
        ):
            row.remove_css_class(cls_name)
        if not active:
            return
        row.add_css_class("vscode-row-active-agent")
        act = (action or "").lower()
        if "check" in act:
            row.add_css_class("vscode-row-active-checking")
        elif "writ" in act or "creat" in act:
            row.add_css_class("vscode-row-active-writing")
        else:
            row.add_css_class("vscode-row-active-updating")

    def _schedule_debounced_rescan(self) -> None:
        """Coalesces rapid Explorer tree rebuilds during multi-step agent runs."""
        if self._debounced_scan_id:
            return

        def _run():
            self._debounced_scan_id = None
            if self.get_visible():
                self.rescan(force=True)
            else:
                self._dirty = True
            return False

        self._debounced_scan_id = GLib.timeout_add(320, _run)

    def _normalize_agent_path(self, path: str) -> str:
        cwd = getattr(self.engine, "cwd", None) or os.getcwd()
        p = os.path.expanduser((path or "").strip())
        if not os.path.isabs(p):
            return os.path.abspath(os.path.join(cwd, p))
        return os.path.abspath(p)

    def mark_edited_file(self, path: str, action: str) -> None:
        """Records an edited/written file path without triggering a rescan."""
        if not path:
            return
        abs_p = self._normalize_agent_path(path)
        act_lower = (action or "").lower()
        if "edit" in act_lower or "updat" in act_lower:
            self.agent_edited_files[abs_p] = "edit"
        elif "writ" in act_lower or "creat" in act_lower:
            self.agent_edited_files[abs_p] = "write"

    def set_agent_activity(self, path: str, action: str):
        """
        Highlights the file the agent is currently working on cleanly and cheaply:
        uses O(1) in-place CSS row highlighting if already visible in the tree,
        avoiding full directory tree rebuilds.
        """
        cwd = getattr(self.engine, "cwd", os.getcwd())
        abs_p = self._normalize_agent_path(path)

        prev_row = self.active_row_widget
        self.agent_active_file = abs_p
        self.agent_action = action

        self.mark_edited_file(abs_p, action)

        parent = os.path.dirname(abs_p)
        while parent and parent.startswith(cwd) and parent != cwd:
            self.expanded_paths.add(parent)
            parent = os.path.dirname(parent)

        rel = os.path.relpath(abs_p, cwd)
        fn = os.path.basename(abs_p)
        self.robot_ico.set_from_icon_name(SystemIconManager.get_agent_icon_name())
        self.robot_lbl.set_text(f"AI {action.capitalize()}: {rel or fn}")
        self.robot_banner.add_css_class("vscode-robot-banner-active")

        if not self.get_visible():
            self._dirty = True
            return

        # Fast path: file row already rendered in tree -> update highlight in place
        existing_row = self._row_widgets.get(abs_p)
        if existing_row is not None and existing_row.get_parent() is self.tree_container:
            if prev_row is not None and prev_row is not existing_row:
                self._apply_row_agent_css(prev_row, "", False)
            self._apply_row_agent_css(existing_row, action, True)
            self.active_row_widget = existing_row
            self.active_row_index = self._row_indices.get(abs_p, -1)
            self.scroll_to_active_file()
            return

        self._schedule_debounced_rescan()

    def scroll_to_active_file(self):
        """Automatically scrolls the file tree to show the active file."""
        row_widget = self.active_row_widget
        row_idx = self.active_row_index
        if not row_widget and row_idx < 0:
            return

        def _do_scroll():
            vadj = self.tree_scroll.get_vadjustment()
            if not vadj:
                return False

            page_size = vadj.get_page_size()
            target_y = None
            target_h = 24.0

            if row_widget and row_widget.get_parent():
                try:
                    success, bounds = row_widget.compute_bounds(self.tree_container)
                    if success and bounds.get_height() > 0:
                        target_y = bounds.get_y()
                        target_h = bounds.get_height()
                except Exception:
                    pass

            if target_y is None and row_idx >= 0:
                target_y = row_idx * 27.0

            if target_y is not None:
                max_val = max(0.0, vadj.get_upper() - page_size)
                center_pos = target_y - (page_size / 2.0) + (target_h / 2.0)
                final_val = max(0.0, min(center_pos, max_val))
                vadj.set_value(final_val)

            return False

        GLib.idle_add(_do_scroll)

    def clear_agent_active(self):
        if self._debounced_scan_id:
            try:
                GLib.source_remove(self._debounced_scan_id)
            except Exception:
                pass
            self._debounced_scan_id = None
        prev_row = self.active_row_widget
        self.agent_active_file = None
        self.agent_action = ""
        self.active_row_widget = None
        self.active_row_index = -1
        self.robot_ico.set_from_icon_name(SystemIconManager.get_agent_icon_name())
        edited_count = len(self.agent_edited_files)
        self.robot_lbl.set_text(f"Agent Idle • {edited_count} file(s) modified in session")
        self.robot_banner.remove_css_class("vscode-robot-banner-active")

        if not self.get_visible():
            self._dirty = True
            return

        if not self.agent_edited_files and prev_row is not None:
            self._apply_row_agent_css(prev_row, "", False)
            return

        self.rescan(force=True)
