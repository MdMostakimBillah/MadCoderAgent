#!/usr/bin/env python3
"""
ui.code_viewer - Live Code & File Display with GtkSourceView 5 Syntax Highlighting
================================================================================
- Auto-detects 180+ languages and applies authentic Adwaita-dark syntax scheme.
- Native margin line numbers.
- Displays an animated Agent Cursor showing exactly where the agent is checking or writing.
- Live typing animation when agent writes or edits code.
- Auto-scrolls so the core writing or checking area is centered on the display.
- Toggle between PiP Live Stream mode and Side-by-Side Split mode.
- Lightweight timer lifecycle management to prevent CPU cycles while idle.
"""

import os
from typing import Optional, Dict, Callable

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("GLib", "2.0")
gi.require_version("Pango", "1.0")

try:
    gi.require_version("GtkSource", "5")
    from gi.repository import GtkSource
    HAS_GTKSOURCE = True
except Exception:
    HAS_GTKSOURCE = False

from gi.repository import Gdk, GLib, Gtk, Pango

from core.icons import SystemIconManager


class AgentCodeViewer(Gtk.Box):
    """Live Code & File Display Pane with GtkSourceView 5 Syntax Highlighting."""

    def __init__(self, tab: Optional[object] = None, engine: Optional[object] = None, on_attach_cb: Optional[Callable] = None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.tab = tab
        self.engine = engine
        self.on_attach_cb = on_attach_cb

        self.current_file_path: Optional[str] = None
        self.section_pane: Optional[object] = None
        self.current_filename: str = "File View"
        self.current_subpath: str = ""
        self.current_icon_path: Optional[str] = None
        self.current_icon_name: Optional[str] = None
        self.status_text: str = ""
        self.is_writing: bool = False

        self._anim_timer_id: Optional[int] = None
        self._pulse_timer_id: Optional[int] = None
        self._line_marks: Dict[int, Gtk.TextMark] = {}
        self._cursor_mark: Optional[Gtk.TextMark] = None
        self._cursor_text: str = ""

        self.add_css_class("agent-code-viewer")
        self.set_hexpand(True)
        self.set_vexpand(True)
        self.set_size_request(200, -1)

        # Internal dummy labels maintained for compatibility
        self.file_icon = Gtk.Image()
        self.filename_lbl = Gtk.Label(label="File View")
        self.path_lbl = Gtk.Label(label="")
        self.status_pill = Gtk.Label(label="")

        self._build_editor()

    def set_section_pane(self, pane: Optional[object]) -> None:
        """Associates this code viewer with the WorkspaceSectionPane header."""
        self.section_pane = pane
        self.sync_header()

    def sync_header(self) -> None:
        """Pushes active file info and agent status to the single top section header."""
        if self.section_pane and hasattr(self.section_pane, "update_file_info"):
            self.section_pane.update_file_info(
                filename=self.current_filename,
                subpath=self.current_subpath,
                icon_path=self.current_icon_path,
                icon_name=self.current_icon_name,
                status_text=self.status_text,
                is_writing=self.is_writing,
            )

    def _resolve_path(self, file_path: str) -> str:
        """Resolves relative and ~ paths against the active engine workspace directory."""
        if not file_path:
            return ""
        p = os.path.expanduser(file_path.strip())
        if not os.path.isabs(p):
            cwd = getattr(self.engine, "cwd", None) or os.getcwd()
            p = os.path.abspath(os.path.join(cwd, p))
        else:
            p = os.path.abspath(p)
        return p

    def _update_file_metadata(self, file_path: str) -> str:
        """Updates tracked file title, relative subpath, and symbolic theme icon."""
        resolved = self._resolve_path(file_path) or file_path
        fn = os.path.basename(resolved)
        cwd = getattr(self.engine, "cwd", os.getcwd())
        try:
            rel = os.path.relpath(resolved, cwd)
        except Exception:
            rel = fn
        self.current_filename = fn
        self.current_subpath = rel
        self.current_icon_path = None
        self.current_icon_name = SystemIconManager.get_file_icon_name(resolved)
        self.filename_lbl.set_text(fn)
        self.path_lbl.set_text(rel)
        return fn

    def get_header_widgets(self):
        """No-op: header widgets are now integrated into the section pane header."""
        return []

    def _build_editor(self):
        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scrolled.set_vexpand(True)
        scrolled.set_hexpand(True)
        scrolled.add_css_class("code-viewer-scrolled")

        if HAS_GTKSOURCE:
            self.text_buffer = GtkSource.Buffer()
            self.text_view = GtkSource.View.new_with_buffer(self.text_buffer)
            self.text_view.set_show_line_numbers(True)
            self.text_view.set_highlight_current_line(True)
            sm = GtkSource.StyleSchemeManager.get_default()
            scheme = sm.get_scheme("Adwaita-dark") or sm.get_scheme("Adwaita")
            if scheme:
                self.text_buffer.set_style_scheme(scheme)
            self.text_buffer.set_highlight_syntax(True)
            self.text_buffer.set_highlight_matching_brackets(True)
        else:
            self.text_view = Gtk.TextView()
            self.text_buffer = self.text_view.get_buffer()

        self.text_view.set_editable(False)
        self.text_view.set_cursor_visible(False)
        self.text_view.set_monospace(True)
        self.text_view.set_wrap_mode(Gtk.WrapMode.NONE)
        self.text_view.add_css_class("code-viewer-text")

        self._init_tags()

        scrolled.set_child(self.text_view)
        self.append(scrolled)
        self.scrolled_window = scrolled

    def _init_tags(self):
        tt = self.text_buffer.get_tag_table()
        tags = {
            "agent_cursor": {
                "background": "#5b9bd5",
                "foreground": "#0e141f",
                "weight": Pango.Weight.BOLD,
                "family": "monospace",
            },
            "agent_checking": {
                "background": "rgba(91, 155, 213, 0.25)",
                "weight": Pango.Weight.BOLD,
            },
            "agent_writing": {
                "background": "rgba(91, 155, 213, 0.25)",
            },
            "diff_del": {
                "background": "rgba(239, 122, 133, 0.25)",
                "foreground": "#ef7a85",
                "strikethrough": True,
            },
            "diff_add": {
                "background": "rgba(84, 209, 155, 0.25)",
                "foreground": "#54d19b",
                "weight": Pango.Weight.BOLD,
            },
        }
        for name, props in tags.items():
            t = Gtk.TextTag(name=name)
            for k, v in props.items():
                t.set_property(k, v)
            tt.add(t)

    def _clear_robot_cursor(self):
        """Removes the animated robot emoji cursor from the buffer."""
        if getattr(self, "_cursor_mark", None) and self.text_buffer:
            try:
                s_it = self.text_buffer.get_iter_at_mark(self._cursor_mark)
                e_it = s_it.copy()
                e_it.forward_chars(len(self._cursor_text))
                self.text_buffer.delete(s_it, e_it)
                self.text_buffer.delete_mark(self._cursor_mark)
            except Exception:
                pass
            self._cursor_mark = None
            self._cursor_text = ""

    def _place_robot_cursor(self, line_num: int, label: str = "AI ▋"):
        """Inserts an animated robot cursor at the specified line."""
        self._clear_robot_cursor()
        if not self.text_buffer:
            return
        try:
            res = self.text_buffer.get_iter_at_line(max(0, line_num - 1))
            it = res.iter if hasattr(res, "iter") else (res[1] if isinstance(res, tuple) else res)
            self._cursor_text = f" {label} "
            self._cursor_mark = self.text_buffer.create_mark(None, it, True)
            self.text_buffer.insert_with_tags_by_name(it, self._cursor_text, "agent_cursor")
        except Exception:
            pass

    def _on_attach_clicked(self, _):
        if self.current_file_path and self.on_attach_cb:
            self.on_attach_cb(self.current_file_path)

    def _on_close_clicked(self):
        self._cancel_animation()
        if hasattr(self.tab, "set_view_mode"):
            self.tab.set_view_mode("terminal")
        else:
            self.set_visible(False)

    def open_file(self, file_path: str, focus_line: int = 1, status_text: str = "Viewing", user_initiated: bool = True):
        file_path = self._resolve_path(file_path)
        if not file_path or not os.path.exists(file_path) or os.path.isdir(file_path):
            return

        self._cancel_animation()
        self.current_file_path = os.path.abspath(file_path)
        curr_mode = getattr(self.tab, "view_mode", "terminal")
        if user_initiated:
            if curr_mode == "terminal" and hasattr(self.tab, "set_view_mode"):
                self.tab.set_view_mode("split", user_initiated=True)
            else:
                self.set_visible(curr_mode in ("pip", "split"))
        else:
            self.set_visible(curr_mode in ("pip", "split"))

        self._update_file_metadata(file_path)
        self.status_text = f"● {status_text}"
        self.is_writing = False
        self.status_pill.set_text(self.status_text)
        self.sync_header()

        ext = os.path.splitext(file_path)[1].lower()
        if ext in (".md", ".markdown", ".txt", ".rst"):
            self.text_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        else:
            self.text_view.set_wrap_mode(Gtk.WrapMode.NONE)

        # Syntax Highlighting
        if HAS_GTKSOURCE:
            try:
                lm = GtkSource.LanguageManager.get_default()
                lang = lm.guess_language(file_path, None)
                self.text_buffer.set_language(lang)
            except Exception:
                pass

        try:
            with open(file_path, "r", encoding="utf-8", errors="replace") as f:
                content = f.read(300000)
        except Exception:
            content = "// Unable to load file\n"

        self.text_buffer.set_text(content)

        if focus_line and focus_line > 0:
            self._highlight_line(focus_line)
            self.scroll_to_line(focus_line)

        # Automatically enter appropriate view mode only if user initiated:
        if user_initiated and hasattr(self.tab, "set_view_mode"):
            if getattr(self.tab, "user_locked_split", False) or getattr(self.tab, "view_mode", "") == "split":
                self.tab.set_view_mode("split", user_initiated=True)
            elif getattr(self.tab, "view_mode", "") == "pip":
                self.tab.set_view_mode("pip", user_initiated=True)
            else:
                self.tab.set_view_mode("split", user_initiated=True)

    def _highlight_line(self, line_num: int):
        try:
            res = self.text_buffer.get_iter_at_line(max(0, line_num - 1))
            s_iter = res.iter if hasattr(res, "iter") else (res[1] if isinstance(res, tuple) else res)
            e_iter = s_iter.copy()
            e_iter.forward_to_line_end()
            self.text_buffer.apply_tag_by_name("agent_checking", s_iter, e_iter)
        except Exception:
            pass

    def scroll_to_line(self, line_num: int):
        def _do_scroll():
            try:
                res = self.text_buffer.get_iter_at_line(max(0, line_num - 1))
                iter_at = res.iter if hasattr(res, "iter") else (res[1] if isinstance(res, tuple) else res)
                self.text_view.scroll_to_iter(iter_at, 0.0, True, 0.0, 0.5)
            except Exception:
                pass
            return False

        GLib.idle_add(_do_scroll)

    def _start_checking_pulse(self, target_line: int):
        self._cancel_pulse()
        self._pulse_line = target_line
        self._pulse_phase = 0
        cursors = ["▋", "█", "▌", "▍", " "]

        def _pulse_step():
            if not self.get_visible() or not self.text_buffer:
                self._pulse_timer_id = None
                return GLib.SOURCE_REMOVE
            self._pulse_phase += 1
            cur = cursors[self._pulse_phase % len(cursors)]
            self.status_text = f"Agent Checking (Ln {target_line}) {cur}"
            self.is_writing = False
            self.status_pill.set_text(self.status_text)
            self.sync_header()
            self._place_robot_cursor(target_line, f"AI {cur}")
            return GLib.SOURCE_CONTINUE

        self._pulse_timer_id = GLib.timeout_add(250, _pulse_step)

    def _cancel_pulse(self):
        if self._pulse_timer_id:
            try:
                GLib.source_remove(self._pulse_timer_id)
            except Exception:
                pass
            self._pulse_timer_id = None
        self._clear_robot_cursor()

    def show_agent_checking(
        self,
        file_path: str,
        search_target: str = "",
        focus_line: int = 1,
        enable_pulse: bool = True,
    ):
        """Shows the file with syntax highlighting, centering the line the agent is checking."""
        file_path = self._resolve_path(file_path)
        if not file_path or not os.path.exists(file_path):
            return

        self._cancel_animation()
        self.current_file_path = os.path.abspath(file_path)
        curr_mode = getattr(self.tab, "view_mode", "terminal")
        pane_visible = bool(
            self.section_pane and hasattr(self.section_pane, "get_visible") and self.section_pane.get_visible()
        )
        # Preserve already-visible code pane without forcing terminal-only test mode open
        self.set_visible(pane_visible or curr_mode in ("pip", "split"))

        self._update_file_metadata(file_path)

        if HAS_GTKSOURCE:
            try:
                lm = GtkSource.LanguageManager.get_default()
                lang = lm.guess_language(file_path, None)
                self.text_buffer.set_language(lang)
            except Exception:
                pass

        try:
            with open(file_path, "r", encoding="utf-8", errors="replace") as f:
                content = f.read(100000)
        except Exception:
            content = ""

        self.text_buffer.set_text(content)

        lines = content.splitlines()
        target_line = focus_line if (focus_line and focus_line > 0) else 1
        if search_target:
            st = search_target.strip().lower()
            for idx, l in enumerate(lines, start=1):
                if st in l.lower():
                    target_line = idx
                    break

        self.status_text = f"Agent Checking (Ln {target_line})"
        self.is_writing = False
        self.status_pill.set_text(self.status_text)
        self.sync_header()
        self._highlight_line(target_line)
        self.scroll_to_line(target_line)
        self._place_robot_cursor(target_line, "AI ▋")
        if enable_pulse:
            self._start_checking_pulse(target_line)

        # Preserve split or pip mode if active, but default terminal mode remains full view
        if hasattr(self.tab, "set_view_mode"):
            curr_v = getattr(self.tab, "view_mode", "terminal")
            if curr_v == "split":
                self.tab.set_view_mode("split", user_initiated=False)
            elif curr_v == "pip":
                self.tab.set_view_mode("pip", user_initiated=False)
        if hasattr(self.tab, "pip_card") and self.tab.pip_card:
            self.tab.pip_card.set_status(f"Checking (Ln {target_line})")

    def show_agent_writing(
        self,
        file_path: str,
        new_content: str,
        is_append: bool = False,
        animate: bool = True,
    ):
        """Shows the agent writing code with syntax colorization (single-pass when animate=False)."""
        self._cancel_animation()
        file_path = self._resolve_path(file_path) or file_path
        self.current_file_path = os.path.abspath(file_path)

        # When data is added inside the file, reveal the coding view in split mode
        if hasattr(self.tab, "set_view_mode"):
            curr_v = getattr(self.tab, "view_mode", "terminal")
            if curr_v == "terminal":
                self.tab.set_view_mode("split", user_initiated=False)
        self.set_visible(True)

        fn = self._update_file_metadata(file_path)

        if HAS_GTKSOURCE:
            try:
                lm = GtkSource.LanguageManager.get_default()
                lang = lm.guess_language(file_path, None)
                self.text_buffer.set_language(lang)
            except Exception:
                pass

        ext = os.path.splitext(file_path)[1].lower()
        if ext in (".md", ".markdown", ".txt", ".rst"):
            self.text_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        else:
            self.text_view.set_wrap_mode(Gtk.WrapMode.NONE)

        from core.runner import clean_val
        new_content = clean_val(new_content)
        lines = new_content.splitlines(keepends=True) or ["\n"]

        existing_lines = 0
        if is_append and os.path.exists(file_path) and os.path.isfile(file_path):
            try:
                with open(file_path, "r", encoding="utf-8", errors="replace") as f_ex:
                    disk_content = f_ex.read(120000)
                if new_content and disk_content.endswith(new_content):
                    orig_content = disk_content[:-len(new_content)]
                elif new_content.strip() and disk_content.rstrip().endswith(new_content.strip()):
                    orig_content = disk_content[:disk_content.rfind(new_content.strip())]
                else:
                    orig_content = disk_content
                existing_lines = orig_content.count("\n") + (1 if orig_content and not orig_content.endswith("\n") else 0)
                self.text_buffer.set_text(orig_content)
            except Exception:
                self.text_buffer.set_text("")
                existing_lines = 0
        else:
            self.text_buffer.set_text("")
            existing_lines = 0

        start_line = max(1, existing_lines + 1)
        if not animate:
            batch_text = "".join(f"[+] {l}" if not l.startswith("[+] ") else l for l in lines)
            if not batch_text.endswith("\n"):
                batch_text += "\n"
            end_it = self.text_buffer.get_end_iter()
            self.text_buffer.insert_with_tags_by_name(end_it, batch_text, "diff_add")
            if is_append and existing_lines > 0:
                self.status_text = f"Agent Added {len(lines)} Lines (Ln {start_line})"
            else:
                self.status_text = f"Agent Wrote File ({len(lines)} lines)"
            self.is_writing = False
            self.status_pill.set_text(self.status_text)
            self.sync_header()
            self._place_robot_cursor(max(1, existing_lines + len(lines)), "AI ▋")
            self.scroll_to_line(start_line)
            if hasattr(self.tab, "pip_card") and self.tab.pip_card:
                pip_msg = f"Adding Lines to {fn} (Ln {start_line})" if (is_append and existing_lines > 0) else f"Writing {fn}"
                self.tab.pip_card.set_status(pip_msg)
            return

        if is_append and existing_lines > 0:
            self.status_text = f"Agent Adding Lines (Ln {start_line})..."
        else:
            self.status_text = f"Agent Writing ({len(lines)} lines)..."
        self.is_writing = True
        self.status_pill.set_text(self.status_text)
        self.sync_header()

        chunk_step = max(1, len(lines) // 25)
        curr_idx = [0]

        def _step():
            if curr_idx[0] >= len(lines):
                if is_append and existing_lines > 0:
                    self.status_text = f"Agent Added {len(lines)} Lines (Ln {start_line})"
                else:
                    self.status_text = f"Agent Wrote File ({len(lines)} lines)"
                self.is_writing = False
                self.status_pill.set_text(self.status_text)
                self.sync_header()
                self._anim_timer_id = None
                self.scroll_to_line(start_line)
                self._clear_robot_cursor()
                return GLib.SOURCE_REMOVE

            next_idx = min(len(lines), curr_idx[0] + chunk_step)
            batch_lines = lines[curr_idx[0]:next_idx]
            curr_idx[0] = next_idx

            batch_text = "".join(f"[+] {l}" if not l.startswith("[+] ") else l for l in batch_lines)
            if not batch_text.endswith("\n"):
                batch_text += "\n"

            end_it = self.text_buffer.get_end_iter()
            self.text_buffer.insert_with_tags_by_name(end_it, batch_text, "diff_add")

            target_pos = existing_lines + curr_idx[0]
            self._place_robot_cursor(max(1, target_pos), "AI ▋")
            self.scroll_to_line(target_pos)
            return GLib.SOURCE_CONTINUE

        self._anim_timer_id = GLib.timeout_add(25, _step)
        self.scroll_to_line(start_line)

        if hasattr(self.tab, "pip_card") and self.tab.pip_card:
            pip_msg = f"Adding Lines to {fn} (Ln {start_line})" if (is_append and existing_lines > 0) else f"Writing {fn}"
            self.tab.pip_card.set_status(pip_msg)

    def show_agent_editing(
        self,
        file_path: str,
        target: str,
        replacement: str,
        focus_line: Optional[int] = None,
        animate: bool = True,
    ):
        """Shows diff highlighting where target is replaced at the exact line position."""
        self._cancel_animation()
        file_path = self._resolve_path(file_path) or file_path
        self.current_file_path = os.path.abspath(file_path)

        # When data is added or updated inside the file, reveal the coding view in split mode
        if hasattr(self.tab, "set_view_mode"):
            curr_v = getattr(self.tab, "view_mode", "terminal")
            if curr_v == "terminal":
                self.tab.set_view_mode("split", user_initiated=False)
        self.set_visible(True)

        fn = self._update_file_metadata(file_path)

        if HAS_GTKSOURCE:
            try:
                lm = GtkSource.LanguageManager.get_default()
                lang = lm.guess_language(file_path, None)
                self.text_buffer.set_language(lang)
            except Exception:
                pass

        try:
            with open(file_path, "r", encoding="utf-8", errors="replace") as f:
                content = f.read(120000)
        except Exception:
            content = ""

        import difflib
        from core.runner import clean_val, find_edit_position
        target = clean_val(target)
        replacement = clean_val(replacement)

        if focus_line and focus_line > 0:
            target_line = focus_line
        else:
            target_line = find_edit_position(file_path, target, replacement, content)

        ext = os.path.splitext(file_path)[1].lower()
        if ext in (".md", ".markdown", ".txt", ".rst"):
            self.text_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        else:
            self.text_view.set_wrap_mode(Gtk.WrapMode.NONE)

        content_lines = content.splitlines(keepends=True)
        tgt_lines = [l if l.endswith("\n") else l + "\n" for l in (target.splitlines(keepends=True) if target else [])]
        repl_lines = [l if l.endswith("\n") else l + "\n" for l in (replacement.splitlines(keepends=True) if replacement else [])]

        target_in_content = bool(target and (target in content or target.strip() in content))
        num_tgt = max(1, len(tgt_lines)) if tgt_lines else 0
        num_repl = max(1, len(repl_lines)) if repl_lines else 0

        pre_lines = content_lines[:max(0, target_line - 1)]

        if target_in_content:
            del_lines_slice = content_lines[target_line - 1 : target_line - 1 + num_tgt]
            if not del_lines_slice:
                del_lines_slice = tgt_lines
            post_lines = content_lines[target_line - 1 + len(del_lines_slice):]
        else:
            if len(content_lines) >= target_line - 1 + num_repl:
                post_lines = content_lines[target_line - 1 + num_repl:]
            else:
                post_lines = content_lines[target_line:]

        # Fine-grained diff using difflib to isolate unchanged context vs additions/deletions
        diff = list(difflib.ndiff(tgt_lines, repl_lines))
        static_before = []
        del_lines = []
        add_lines = []
        static_after = []

        seen_change = False
        for item in diff:
            code = item[:2]
            line = item[2:]
            if not line.endswith("\n"):
                line += "\n"
            if code == "? ":
                continue
            elif code == "  ":
                if not seen_change:
                    static_before.append(line)
                else:
                    static_after.append(line)
            elif code == "- ":
                seen_change = True
                del_lines.append(line)
            elif code == "+ ":
                seen_change = True
                add_lines.append(line)

        if not seen_change:
            del_lines = tgt_lines
            add_lines = repl_lines

        pre_text = "".join(pre_lines) + "".join(static_before)
        post_text = "".join(static_after) + "".join(post_lines)

        self.text_buffer.set_text("")

        # 1. Pre-render lines up to edit point
        if pre_text:
            self.text_buffer.insert(self.text_buffer.get_end_iter(), pre_text)

        # 2. Insert target deletion lines (tagged with diff_del)
        for dl in del_lines:
            d_line = dl if dl.endswith("\n") else dl + "\n"
            del_start = self.text_buffer.get_end_iter()
            self.text_buffer.insert_with_tags_by_name(del_start, f"[-] {d_line}", "diff_del")

        # 3. Create mark at replacement insertion position (left_gravity=False ensures mark advances with inserted text)
        repl_mark = self.text_buffer.create_mark("diff_repl_pos", self.text_buffer.get_end_iter(), False)

        # 4. Insert post-edit lines so full file context is available immediately
        if post_text:
            self.text_buffer.insert(self.text_buffer.get_end_iter(), post_text)

        add_line = target_line + len(static_before)
        focus_line_target = add_line if not del_lines else (add_line + len(del_lines))

        if add_lines and not del_lines:
            self.status_text = f"Agent Adding Lines (Ln {add_line})..."
        elif add_lines and del_lines:
            self.status_text = f"Agent Updating (Ln {add_line})..."
        else:
            self.status_text = f"Agent Removing Lines (Ln {target_line})..."
        self.is_writing = True
        self.status_pill.set_text(self.status_text)
        self.sync_header()

        # Scroll to edit point and place robot cursor right at the added line
        self._place_robot_cursor(focus_line_target, "AI ▋")
        self.scroll_to_line(focus_line_target)

        if add_lines:
            if not animate:
                batch_text = "".join(f"[+] {l}" if not l.startswith("[+] ") else l for l in add_lines)
                if not batch_text.endswith("\n"):
                    batch_text += "\n"
                it = self.text_buffer.get_iter_at_mark(repl_mark)
                self.text_buffer.insert_with_tags_by_name(it, batch_text, "diff_add")
                if not del_lines:
                    self.status_text = f"Agent Added {len(add_lines)} Lines (Ln {add_line})"
                else:
                    self.status_text = f"Agent Updated File (Ln {add_line})"
                self.is_writing = False
                self.status_pill.set_text(self.status_text)
                self.sync_header()
                self._place_robot_cursor(add_line + len(add_lines), "AI ▋")
                self.scroll_to_line(add_line)
            else:
                curr_repl = [0]
                step_sz = max(1, len(add_lines) // 10)

                def _step_repl():
                    if curr_repl[0] >= len(add_lines):
                        if not del_lines:
                            self.status_text = f"Agent Added {len(add_lines)} Lines (Ln {add_line})"
                        else:
                            self.status_text = f"Agent Updated File (Ln {add_line})"
                        self.is_writing = False
                        self.status_pill.set_text(self.status_text)
                        self.sync_header()
                        self._anim_timer_id = None
                        self.scroll_to_line(add_line)
                        self._clear_robot_cursor()
                        return GLib.SOURCE_REMOVE

                    next_repl = min(len(add_lines), curr_repl[0] + step_sz)
                    batch_lines = add_lines[curr_repl[0]:next_repl]
                    curr_repl[0] = next_repl

                    batch_text = "".join(f"[+] {l}" if not l.startswith("[+] ") else l for l in batch_lines)
                    if not batch_text.endswith("\n"):
                        batch_text += "\n"

                    it = self.text_buffer.get_iter_at_mark(repl_mark)
                    self.text_buffer.insert_with_tags_by_name(it, batch_text, "diff_add")
                    curr_add_pos = add_line + curr_repl[0]
                    self._place_robot_cursor(curr_add_pos, "AI ▋")
                    self.scroll_to_line(curr_add_pos)
                    return GLib.SOURCE_CONTINUE

                self._anim_timer_id = GLib.timeout_add(25, _step_repl)
        else:
            self.status_text = f"Agent Removed Lines (Ln {target_line})"
            self.is_writing = False
            self.status_pill.set_text(self.status_text)
            self.sync_header()
            self._clear_robot_cursor()
            self.scroll_to_line(target_line)

        if hasattr(self.tab, "pip_card") and self.tab.pip_card:
            self.tab.pip_card.set_status(f"Updating {fn} (Ln {target_line})")

    def load_content(self, file_path: str, content: str):
        """Compatibility alias for show_agent_writing."""
        self.show_agent_writing(file_path, content)

    def load_diff(self, file_path: str, target: str, replacement: str):
        """Compatibility alias for show_agent_editing."""
        self.show_agent_editing(file_path, target, replacement)

    def _cancel_animation(self):
        self._cancel_pulse()
        if self._anim_timer_id:
            try:
                GLib.source_remove(self._anim_timer_id)
            except Exception:
                pass
            self._anim_timer_id = None

    def cleanup(self):
        """Full cleanup of active timers when tab or window closes."""
        self._cancel_animation()
        self._cancel_pulse()
