#!/usr/bin/env python3
"""
Test Suite for Antigravity Modular Core & UI Architecture
=========================================================
Tests core configuration, safe decorators, icon manager, task manager,
accounts manager, instruction engine, session tab buffer bounds, and UI widgets.
"""

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

import core
from core.config import (
    BASE_DIR,
    ENV_FILE,
    AVAILABLE_MODELS,
    AVAILABLE_MODES,
    SLASH_COMMANDS,
    get_extended_env,
    get_allowed_user_ids,
    format_relative_time,
)
from core.decorators import safe_call, measure_time, debounce
from core.icons import KoraIconManager, SystemIconManager
from core.tasks import TelegramTaskManager
from core.accounts import AntigravityAccountManager
from core.engine import InstructionEngine


class TestCoreConfig(unittest.TestCase):
    def test_models_defined(self):
        self.assertGreaterEqual(len(AVAILABLE_MODELS), 4)
        model_ids = [m[0] for m in AVAILABLE_MODELS]
        self.assertIn("gemini-4-hydrogen-high", model_ids)
        self.assertIn("gemini-4-hydrogen-xhigh", model_ids)

    def test_modes_defined(self):
        self.assertIn("auto", AVAILABLE_MODES)
        self.assertIn("plan", AVAILABLE_MODES)
        self.assertIn("accept-edits", AVAILABLE_MODES)
        self.assertIn("interactive", AVAILABLE_MODES)
        self.assertIn("shell", AVAILABLE_MODES)

    def test_slash_commands(self):
        cmds = [c["cmd"] for c in SLASH_COMMANDS]
        self.assertIn("/plan", cmds)
        self.assertIn("/call", cmds)
        self.assertIn("/voice", cmds)
        self.assertIn("/auto", cmds)

    def test_get_extended_env(self):
        env = get_extended_env()
        self.assertIn("PATH", env)
        self.assertIn("/usr/bin", env["PATH"])
        self.assertEqual(env.get("LANG"), "en_US.UTF-8")

    def test_format_relative_time(self):
        now = time.time()
        self.assertEqual(format_relative_time(now - 10), "Just now")
        self.assertIn("m ago", format_relative_time(now - 300))


class TestDecorators(unittest.TestCase):
    def test_safe_call_success(self):
        @safe_call(default="failed")
        def add(a, b):
            return a + b
        self.assertEqual(add(2, 3), 5)

    def test_safe_call_exception(self):
        @safe_call(default="recovered")
        def bomb():
            raise RuntimeError("crash")
        self.assertEqual(bomb(), "recovered")

    def test_measure_time(self):
        called = False

        def on_bench(name, duration):
            nonlocal called
            called = True
            self.assertGreater(duration, 0.0)

        @measure_time(callback=on_bench)
        def fast_func():
            time.sleep(0.005)
            return "done"

        self.assertEqual(fast_func(), "done")
        self.assertTrue(called)

    def test_debounce(self):
        call_count = 0

        @debounce(wait_seconds=0.1)
        def increment():
            nonlocal call_count
            call_count += 1

        increment()
        increment()
        increment()
        time.sleep(0.15)
        self.assertEqual(call_count, 1)

    def test_ttl_cache(self):
        from core.decorators import ttl_cache
        runs = 0

        @ttl_cache(ttl_seconds=0.2)
        def compute_val(x):
            nonlocal runs
            runs += 1
            return x * 2

        self.assertEqual(compute_val(5), 10)
        self.assertEqual(compute_val(5), 10)
        self.assertEqual(runs, 1)  # Cached

        time.sleep(0.25)
        self.assertEqual(compute_val(5), 10)
        self.assertEqual(runs, 2)  # Expired and recomputed

    def test_retry(self):
        from core.decorators import retry
        attempts = 0

        @retry(max_attempts=3, delay=0.01, backoff=1.0)
        def flaky():
            nonlocal attempts
            attempts += 1
            if attempts < 3:
                raise ValueError("temporary error")
            return "recovered"

        self.assertEqual(flaky(), "recovered")
        self.assertEqual(attempts, 3)


class TestIconManager(unittest.TestCase):
    def test_icon_paths(self):
        py_icon = KoraIconManager.get_file_icon_path("test.py")
        self.assertTrue(py_icon.endswith(".svg") or py_icon != "")

        folder_icon = KoraIconManager.get_folder_icon_path("src")
        self.assertTrue(folder_icon.endswith(".svg") or folder_icon != "")

        logo = KoraIconManager.get_software_logo_path()
        self.assertTrue(os.path.exists(logo))

    def test_system_icon_manager(self):
        self.assertEqual(SystemIconManager.ROBOT_EMOJI, "AI")
        try:
            import gi
            gi.require_version("Gtk", "4.0")
            from gi.repository import Gtk
        except (ImportError, ModuleNotFoundError, ValueError):
            self.skipTest("PyGObject (gi) not installed in venv; available in system python")
        gicon = SystemIconManager.get_file_gicon("main.py")
        self.assertIsNotNone(gicon)
        self.assertTrue(SystemIconManager.get_file_icon_name("main.py").endswith("-symbolic"))
        self.assertTrue(SystemIconManager.get_file_icon_name("config.json").endswith("-symbolic"))
        self.assertTrue(SystemIconManager.get_file_icon_name("run.sh").endswith("-symbolic"))
        self.assertTrue(SystemIconManager.get_folder_icon_name("src", is_open=False).endswith("-symbolic"))
        self.assertTrue(SystemIconManager.get_folder_icon_name("src", is_open=True).endswith("-symbolic"))
        self.assertTrue(SystemIconManager.get_agent_icon_name().endswith("-symbolic"))
        file_img = SystemIconManager.get_file_icon_image("main.py")
        self.assertIsNotNone(file_img)
        self.assertTrue((file_img.get_icon_name() or "").endswith("-symbolic"))
        folder_img = SystemIconManager.get_folder_icon_image("src", is_open=False)
        self.assertIsNotNone(folder_img)
        self.assertTrue((folder_img.get_icon_name() or "").endswith("-symbolic"))
        folder_open_img = SystemIconManager.get_folder_icon_image("src", is_open=True)
        self.assertIsNotNone(folder_open_img)
        self.assertTrue((folder_open_img.get_icon_name() or "").endswith("-symbolic"))
        act_img = SystemIconManager.get_action_icon_image("view-refresh")
        self.assertIsNotNone(act_img)
        self.assertTrue((act_img.get_icon_name() or "").endswith("-symbolic"))


class TestTelegramTaskManager(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.tasks_file = Path(self.tmp_dir.name) / ".test_tasks.json"
        self.task_mgr = TelegramTaskManager(tasks_file=self.tasks_file)

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_add_and_get_tasks(self):
        self.assertEqual(len(self.task_mgr.get_tasks()), 0)
        t1 = self.task_mgr.add_task("pytest test_voice_system.py", user_id="123")
        self.assertIsNotNone(t1)
        self.assertEqual(t1["instruction"], "pytest test_voice_system.py")
        self.assertEqual(t1["status"], "pending")

        pending = self.task_mgr.get_pending_tasks()
        self.assertEqual(len(pending), 1)

    def test_pop_and_mark_status(self):
        t1 = self.task_mgr.add_task("run command", user_id="123")
        next_t = self.task_mgr.pop_next_pending_task()
        self.assertEqual(next_t["id"], t1["id"])
        self.assertEqual(next_t["status"], "running")

        self.task_mgr.mark_task_status(t1["id"], "completed", result="success")
        tasks = self.task_mgr.get_tasks()
        self.assertEqual(tasks[0]["status"], "completed")
        self.assertEqual(tasks[0]["result"], "success")

    def test_mtime_caching(self):
        self.task_mgr.add_task("task 1")
        tasks1 = self.task_mgr.get_tasks()
        tasks2 = self.task_mgr.get_tasks()
        self.assertIs(tasks1, tasks2)  # Identical cached object because mtime didn't change


class TestInstructionEngine(unittest.TestCase):
    def setUp(self):
        self.engine = InstructionEngine()

    def test_set_mode(self):
        self.engine.set_execution_mode("auto")
        self.assertEqual(self.engine.execution_mode, "auto")
        self.engine.set_execution_mode("plan")
        self.assertEqual(self.engine.execution_mode, "plan")

    def test_resolve_instruction(self):
        action, target, full_inst = self.engine.resolve_instruction("cd /tmp")
        self.assertIn("Directory Changed", action)
        self.assertIn("/tmp", full_inst)

        label, cmd, note = self.engine.resolve_instruction("/plan create microservice")
        self.assertIn("/plan create microservice", cmd)


class TestRunnerAndRenderer(unittest.TestCase):
    def test_build_agy_args(self):
        from core.runner import build_agy_args
        args = build_agy_args(
            prompt="make a script",
            model_id="gemini-4-hydrogen-high",
            conv_id="abc-123",
        )
        self.assertIn("-p", args)
        self.assertIn("make a script", args)
        self.assertIn("--conversation", args)
        self.assertIn("abc-123", args)
        self.assertIn("--model", args)
        self.assertIn("gemini-4-hydrogen-high", args)

    def test_parse_transcript_step(self):
        from core.runner import parse_step
        step_dict = {
            "step_index": 1,
            "type": "PLANNER_RESPONSE",
            "thinking": "analyzing request",
            "tool_calls": [
                {
                    "name": "write_file",
                    "args": {"Path": "/tmp/test.py", "Content": "print('hello')"},
                }
            ],
            "content": "Done creating file.",
        }
        parsed = parse_step(step_dict)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed.thinking, "analyzing request")
        self.assertEqual(len(parsed.tool_actions), 1)
        self.assertEqual(parsed.tool_actions[0].name, "write_file")
        self.assertEqual(parsed.tool_actions[0].file_path, "/tmp/test.py")
        self.assertEqual(parsed.final_response, "Done creating file.")

    def test_terminal_renderer_help(self):
        try:
            import gi
        except (ImportError, ModuleNotFoundError):
            self.skipTest("PyGObject (gi) not installed in venv; available in system python")
        from ui.terminal_renderer import TerminalRenderer
        help_text = TerminalRenderer.get_slash_help()
        self.assertIn("ANTIGRAVITY", help_text)
        self.assertIn("/plan", help_text)
        self.assertIn("/call", help_text)

    def test_terminal_renderer_welcome_banner(self):
        try:
            import gi
            gi.require_version("Gtk", "4.0")
            from gi.repository import Gtk
        except (ImportError, ModuleNotFoundError):
            self.skipTest("PyGObject (gi) not installed in venv; available in system python")
        from ui.terminal_renderer import TerminalRenderer

        tb = Gtk.TextBuffer()
        TerminalRenderer.setup_tags(tb)
        TerminalRenderer.print_welcome_banner(tb, None, str(BASE_DIR), "auto", "gemini-2.5-pro")

        text = tb.get_text(tb.get_start_iter(), tb.get_end_iter(), False)
        self.assertIn("Antigravity 2.0", text)
        self.assertIn(BASE_DIR.name, text)
        self.assertIn("Auto Mode", text)
        self.assertIn("Dropdown", text)

        # Verify horizontal + vertical centering inside a real Gtk.TextView viewport
        from gi.repository import GLib
        win = Gtk.Window()
        win.set_default_size(1000, 650)
        scroll = Gtk.ScrolledWindow()
        view = Gtk.TextView()
        view.set_monospace(True)
        view.set_left_margin(16)
        view.set_right_margin(16)
        view.set_top_margin(12)
        view.set_bottom_margin(12)
        vbuf = view.get_buffer()
        TerminalRenderer.print_welcome_banner(vbuf, view, str(BASE_DIR), "auto", "gemini-2.5-pro")
        scroll.set_child(view)
        win.set_child(scroll)
        win.present()

        for _ in range(25):
            loop = GLib.MainLoop()
            GLib.timeout_add(20, lambda: (loop.quit(), False)[1])
            loop.run()
            if view.get_top_margin() > 12:
                break
        # Allow one extra frame tick for allocation/layout settle
        loop_settle = GLib.MainLoop()
        GLib.timeout_add(30, lambda: (loop_settle.quit(), False)[1])
        loop_settle.run()

        vh = scroll.get_height()
        vw = scroll.get_width()
        lines = vbuf.get_slice(vbuf.get_start_iter(), vbuf.get_end_iter(), True).splitlines()
        non_empty = [i for i, l in enumerate(lines) if l.strip()]
        _, it_first = vbuf.get_iter_at_line(non_empty[0])
        _, it_last = vbuf.get_iter_at_line(non_empty[-1])
        r_first = view.get_iter_location(it_first)
        r_last = view.get_iter_location(it_last)
        _, wy_top = view.buffer_to_window_coords(Gtk.TextWindowType.WIDGET, r_first.x, r_first.y)
        _, wy_bot = view.buffer_to_window_coords(Gtk.TextWindowType.WIDGET, r_last.x, r_last.y + r_last.height)

        # Top gap and bottom gap should match within 2px (vertically centered)
        self.assertAlmostEqual(wy_top, vh - wy_bot, delta=2.0)

        # Logo anchor should be horizontally centered inside the viewport
        self.assertAlmostEqual(r_first.x + r_first.width / 2.0, vw / 2.0, delta=2.0)

        # Inserting a prompt disables welcome centering and restores default top_margin (12)
        TerminalRenderer.insert_prompt(vbuf, view, "hello")
        loop2 = GLib.MainLoop()
        GLib.timeout_add(40, lambda: (loop2.quit(), False)[1])
        loop2.run()
        self.assertEqual(view.get_top_margin(), 12)
        win.destroy()

    def test_recent_sessions_max_5_and_render_transcript(self):
        try:
            import gi
            gi.require_version("Gtk", "4.0")
            from gi.repository import Gtk
        except (ImportError, ModuleNotFoundError):
            self.skipTest("PyGObject (gi) not installed in venv; available in system python")
        from core.engine import InstructionEngine
        from ui.terminal_renderer import TerminalRenderer

        engine = InstructionEngine()
        sessions = engine.get_saved_conversations(limit=5)
        self.assertLessEqual(len(sessions), 5)

        tb = Gtk.TextBuffer()
        TerminalRenderer.setup_tags(tb)
        # Test with dummy transcript file
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as f:
            f.write('{"type": "USER_INPUT", "content": "<USER_REQUEST>hello test</USER_REQUEST>"}\n')
            f.write('{"type": "PLANNER_RESPONSE", "thinking": "analyzing", "content": "hello reply"}\n')
            temp_path = f.name

        try:
            rendered = TerminalRenderer.render_transcript(tb, None, temp_path, "test-conv-123", "hello test")
            self.assertTrue(rendered)
            text = tb.get_text(tb.get_start_iter(), tb.get_end_iter(), True)
            self.assertIn("hello test", text)
            self.assertIn("hello reply", text)
        finally:
            if os.path.exists(temp_path):
                os.remove(temp_path)


class TestWorkspaceLayout(unittest.TestCase):
    def test_workspace_layout_reorder_and_persistence(self):
        try:
            import gi
            gi.require_version("Gtk", "4.0")
            from gi.repository import Gtk
        except (ImportError, ModuleNotFoundError):
            self.skipTest("PyGObject (gi) not installed")
        import copy
        from core.settings import settings_manager
        from ui.workspace_layout import WorkspaceLayoutManager

        orig_ws = copy.deepcopy(settings_manager.get_workspace_layout())
        try:
            mgr = WorkspaceLayoutManager()
            w1 = Gtk.Box()
            w2 = Gtk.Box()
            w3 = Gtk.Box()

            p1 = mgr.register_section("explorer", "File Explorer", "folder-symbolic", w1)
            p2 = mgr.register_section("terminal", "Terminal", "utilities-terminal-symbolic", w2)
            p3 = mgr.register_section("code_viewer", "File View", "text-x-generic-symbolic", w3)

            self.assertEqual(len(mgr.sections), 3)
            self.assertIn("explorer", mgr.sections)
            self.assertIn("terminal", mgr.sections)
            self.assertIn("code_viewer", mgr.sections)

            mgr.apply_preset("columns", ["explorer", "terminal", "code_viewer"])
            self.assertEqual(mgr.order, ["explorer", "terminal", "code_viewer"])

            # Verify paned structure
            self.assertEqual(mgr.paned_outer.get_start_child(), p1)
            self.assertEqual(mgr.paned_inner.get_start_child(), p2)
            self.assertEqual(mgr.paned_inner.get_end_child(), p3)

            # Test shift left/right
            mgr.shift_section("terminal", -1)
            self.assertEqual(mgr.order, ["terminal", "explorer", "code_viewer"])
            self.assertEqual(mgr.paned_outer.get_start_child(), p2)

            mgr.shift_section("terminal", 1)
            self.assertEqual(mgr.order, ["explorer", "terminal", "code_viewer"])

            # Test drag-and-drop reorder
            mgr.reorder("code_viewer", "explorer", place_after=False)
            self.assertEqual(mgr.order, ["code_viewer", "explorer", "terminal"])
            self.assertEqual(mgr.paned_outer.get_start_child(), p3)

            # Test visibility toggling
            mgr.set_section_visible("code_viewer", False)
            self.assertFalse(mgr.is_section_visible("code_viewer"))
            mgr.set_section_visible("code_viewer", True)
            self.assertTrue(mgr.is_section_visible("code_viewer"))
        finally:
            settings_manager.save_workspace_layout(
                orig_ws.get("section_order", ["explorer", "terminal", "code_viewer"]),
                orig_ws.get("paned_pos_0", 260),
                orig_ws.get("paned_pos_1", 600),
                layout_tree=orig_ws.get("layout_tree"),
                ratio_0=orig_ws.get("paned_ratio_0", 0.24),
                ratio_1=orig_ws.get("paned_ratio_1", 0.55),
            )

    def test_compact_centered_section_headers(self):
        """File Explorer, Terminal, and File View headers all share the compact centered floating pill design."""
        try:
            import gi
            gi.require_version("Gtk", "4.0")
            from gi.repository import Gtk
        except (ImportError, ModuleNotFoundError):
            self.skipTest("PyGObject (gi) not installed")
        from types import SimpleNamespace
        from ui.workspace_layout import WorkspaceLayoutManager
        from ui.explorer import VSCodeExplorerView

        mgr = WorkspaceLayoutManager()
        exp = VSCodeExplorerView(engine=SimpleNamespace(cwd="/tmp/edutech"))
        exp.set_visible(True)
        p_exp = mgr.register_section("explorer", "File Explorer", "folder-symbolic", exp)
        exp.set_section_pane(p_exp)
        p_term = mgr.register_section("terminal", "Terminal", "utilities-terminal-symbolic", Gtk.Box())
        p_code = mgr.register_section("code_viewer", "File View", "text-x-generic-symbolic", Gtk.Box())

        # All three section headers should be compact, centered, and draggable
        for pane in (p_exp, p_term, p_code):
            self.assertEqual(pane.header.get_halign(), Gtk.Align.CENTER)
            self.assertFalse(pane.header.get_hexpand())
            self.assertTrue(pane.header.has_css_class("section-drag-header-compact"))
            self.assertIsNotNone(pane.header.get_cursor())
            self.assertEqual(pane.header.get_cursor().get_name(), "grab")
            child = pane.header.get_first_child()
            while child is not None:
                self.assertFalse(child.get_hexpand(), "Compact header must not contain hexpand spacer")
                child = child.get_next_sibling()

        self.assertTrue(exp.has_css_class("vscode-explorer-compact-header"))

        # Compact headers float via Gtk.Overlay so content_box fills full pane height from y=0
        win = Gtk.Window()
        win.set_default_size(800, 500)
        win.set_child(p_code)
        win.present()
        from gi.repository import GLib

        def _wait_alloc(widget):
            for _ in range(25):
                loop = GLib.MainLoop()
                GLib.timeout_add(20, lambda: (loop.quit(), False)[1])
                loop.run()
                if widget.get_width() > 0 and widget.get_height() > 0:
                    break
            settle = GLib.MainLoop()
            GLib.timeout_add(20, lambda: (settle.quit(), False)[1])
            settle.run()

        _wait_alloc(p_code)

        # Collapsed by default: top dragging bar is hidden, small pull handle is visible & line is centered
        self.assertFalse(p_code.is_header_expanded())
        self.assertFalse(hasattr(p_code, "_handle_motion_ctrl"))
        self.assertTrue(p_code.pull_handle.get_visible())
        _, content_b = p_code.content_box.compute_bounds(p_code)
        _, collapsed_rev_b = p_code._header_revealer.compute_bounds(p_code)
        _, handle_b = p_code.pull_handle.compute_bounds(p_code)
        _, bar_b = p_code._pull_bar.compute_bounds(p_code)
        self.assertAlmostEqual(content_b.origin.y, 0.0, delta=0.5)
        self.assertAlmostEqual(content_b.size.height, float(p_code.get_height()), delta=0.5)
        self.assertLessEqual(collapsed_rev_b.size.height, 1.0)
        self.assertGreater(handle_b.size.height, 4.0)
        self.assertLessEqual(handle_b.size.height, 20.0)
        # Handle is horizontally centered in the pane, and line bar is centered inside the handle
        self.assertAlmostEqual(
            handle_b.origin.x + handle_b.size.width / 2.0,
            float(p_code.get_width()) / 2.0,
            delta=1.5,
        )
        self.assertAlmostEqual(
            bar_b.origin.x + bar_b.size.width / 2.0,
            handle_b.origin.x + handle_b.size.width / 2.0,
            delta=1.0,
        )
        self.assertAlmostEqual(
            bar_b.origin.y + bar_b.size.height / 2.0,
            handle_b.origin.y + handle_b.size.height / 2.0,
            delta=1.5,
        )

        # Clicking collapsed handle without dragging down must NOT open the bar
        p_code.handle_drag.emit("drag-begin", 10.0, 4.0)
        p_code.handle_drag.emit("drag-end", 0.0, 1.0)
        _wait_alloc(p_code)
        self.assertFalse(p_code.is_header_expanded())

        # Grabbing and dragging down opens the bar
        p_code.handle_drag.emit("drag-begin", 10.0, 4.0)
        p_code.handle_drag.emit("drag-update", 0.0, 12.0)
        p_code.handle_drag.emit("drag-end", 0.0, 12.0)
        _wait_alloc(p_code)
        self.assertTrue(p_code.is_header_expanded())
        _, header_b = p_code.header.compute_bounds(p_code)
        self.assertLess(header_b.size.width, float(p_code.get_width()) * 0.6)
        self.assertGreaterEqual(header_b.size.height, 18.0)

        # Verify File Explorer starts collapsed cleanly above robot_banner and opens on grab & drag down
        win.set_child(p_exp)
        _wait_alloc(p_exp)

        self.assertFalse(p_exp.is_header_expanded())
        _, exp_content_b = p_exp.content_box.compute_bounds(p_exp)
        _, exp_handle_b = p_exp.pull_handle.compute_bounds(p_exp)
        _, robot_b_collapsed = exp.robot_banner.compute_bounds(p_exp)
        self.assertAlmostEqual(exp_content_b.origin.y, 0.0, delta=0.5)
        self.assertGreaterEqual(robot_b_collapsed.origin.y, exp_handle_b.origin.y + exp_handle_b.size.height)

        # Grab & drag down on pull_handle opens the bar; drag up closes it
        p_exp.handle_drag.emit("drag-begin", 10.0, 4.0)
        p_exp.handle_drag.emit("drag-update", 0.0, 12.0)
        p_exp.handle_drag.emit("drag-end", 0.0, 12.0)
        _wait_alloc(p_exp)
        self.assertTrue(p_exp.is_header_expanded())

        _, exp_header_b = p_exp.header.compute_bounds(p_exp)
        _, robot_b = exp.robot_banner.compute_bounds(p_exp)
        self.assertLess(exp_header_b.size.width, float(p_exp.get_width()) * 0.6)
        self.assertGreaterEqual(robot_b.origin.y, exp_header_b.origin.y + exp_header_b.size.height)

        p_exp.handle_drag.emit("drag-begin", 10.0, 4.0)
        p_exp.handle_drag.emit("drag-update", 0.0, -14.0)
        p_exp.handle_drag.emit("drag-end", 0.0, -14.0)
        _wait_alloc(p_exp)
        self.assertFalse(p_exp.is_header_expanded())
        win.destroy()

    def test_pip_terminal_buttons_work_independently_of_drag(self):
        """Minimize, maximize (full terminal), and split buttons in PipTerminalCard emit clicked and switch modes."""
        try:
            import gi
            gi.require_version("Gtk", "4.0")
            from gi.repository import Gtk
        except (ImportError, ModuleNotFoundError):
            self.skipTest("PyGObject (gi) not installed")
        from ui.workspace_layout import WorkspaceLayoutManager
        from ui.session_tab import SessionTab
        from ui.pip_terminal import PipTerminalCard

        mgr = WorkspaceLayoutManager()
        term_w = Gtk.Box()
        code_w = Gtk.Box()
        mgr.register_section("explorer", "File Explorer", "folder-symbolic", Gtk.Box())
        mgr.register_section("terminal", "Terminal", "utilities-terminal-symbolic", term_w)
        mgr.register_section("code_viewer", "File View", "text-x-generic-symbolic", code_w)
        mgr.rebuild_layout()

        tv = Gtk.TextView()
        tab = SessionTab(
            tab_id=1,
            label="Session 1",
            term_view=tv,
            term_buffer=tv.get_buffer(),
            terminal_canvas=term_w,
            code_viewer=code_w,
            workspace_layout=mgr,
        )
        pip = PipTerminalCard(tab=tab)
        tab.pip_card = pip

        # Drag controller must live on drag_handle_box, not header_box or buttons_box
        def _has_drag_ctrl(widget):
            ctrl_model = widget.observe_controllers()
            for i in range(ctrl_model.get_n_items()):
                if isinstance(ctrl_model.get_item(i), Gtk.GestureDrag):
                    return True
            return False

        self.assertTrue(_has_drag_ctrl(pip.drag_handle_box))
        self.assertFalse(_has_drag_ctrl(pip.header_box))
        self.assertFalse(_has_drag_ctrl(pip.buttons_box))

        # Enter PiP live stream mode
        tab.set_view_mode("pip", user_initiated=True)
        self.assertEqual(tab.view_mode, "pip")
        self.assertTrue(pip.get_visible())
        self.assertFalse(mgr.is_section_visible("terminal"))
        self.assertTrue(mgr.is_section_visible("code_viewer"))

        # 1. Minimize / restore button
        pip.min_btn.emit("clicked")
        self.assertTrue(pip.is_minimized)
        self.assertFalse(pip.body_box.get_visible())
        self.assertTrue(pip.has_css_class("pip-terminal-card-minimized"))

        pip.min_btn.emit("clicked")
        self.assertFalse(pip.is_minimized)
        self.assertTrue(pip.body_box.get_visible())
        self.assertFalse(pip.has_css_class("pip-terminal-card-minimized"))

        # 2. Split button
        pip.split_btn.emit("clicked")
        self.assertEqual(tab.view_mode, "split")
        self.assertFalse(pip.get_visible())
        self.assertTrue(mgr.is_section_visible("terminal"))
        self.assertTrue(mgr.is_section_visible("code_viewer"))

        # Re-enter PiP and test 3. Maximize / Full Terminal button
        tab.set_view_mode("pip", user_initiated=True)
        self.assertTrue(pip.get_visible())
        pip.expand_btn.emit("clicked")
        self.assertEqual(tab.view_mode, "terminal")
        self.assertFalse(pip.get_visible())
        self.assertTrue(mgr.is_section_visible("terminal"))
        self.assertFalse(mgr.is_section_visible("code_viewer"))

    def test_pip_terminal_overlay_drag_and_resize(self):
        """PipTerminalCard drags smoothly in overlay space and supports 8-way resizing + size persistence across minimize."""
        try:
            import gi
            gi.require_version("Gtk", "4.0")
            gi.require_version("Gdk", "4.0")
            gi.require_version("GLib", "2.0")
            from gi.repository import Gdk, GLib, Gtk
        except (ImportError, ModuleNotFoundError):
            self.skipTest("PyGObject (gi) not installed")
        from ui.workspace_layout import WorkspaceLayoutManager
        from ui.session_tab import SessionTab
        from ui.pip_terminal import PipTerminalCard

        mgr = WorkspaceLayoutManager()
        term_w = Gtk.Box()
        code_w = Gtk.Box()
        mgr.register_section("explorer", "File Explorer", "folder-symbolic", Gtk.Box())
        mgr.register_section("terminal", "Terminal", "utilities-terminal-symbolic", term_w)
        mgr.register_section("code_viewer", "File View", "text-x-generic-symbolic", code_w)
        mgr.rebuild_layout()

        tv = Gtk.TextView()
        tab = SessionTab(
            tab_id=1,
            label="Session 1",
            term_view=tv,
            term_buffer=tv.get_buffer(),
            terminal_canvas=term_w,
            code_viewer=code_w,
            workspace_layout=mgr,
        )
        pip = PipTerminalCard(tab=tab)
        tab.pip_card = pip
        mgr.overlay.add_overlay(pip)

        win = Gtk.Window()
        win.set_default_size(1000, 700)
        win.set_child(mgr.widget)
        win.present()

        def _pump(ms: int = 40):
            loop = GLib.MainLoop()
            GLib.timeout_add(ms, lambda: (loop.quit(), False)[1])
            loop.run()

        tab.set_view_mode("pip", user_initiated=True)
        for _ in range(15):
            _pump(30)
            if mgr.overlay.get_width() > 0 and pip._initial_positioned:
                break

        # Should have all 8 resize handles with GestureDrag
        self.assertEqual(set(pip.resize_handles.keys()), {"n", "s", "e", "w", "nw", "ne", "sw", "se"})
        for edge, handle in pip.resize_handles.items():
            ctrls = handle.observe_controllers()
            has_drag = any(isinstance(ctrls.get_item(i), Gtk.GestureDrag) for i in range(ctrls.get_n_items()))
            self.assertTrue(has_drag, f"Resize handle {edge} missing Gtk.GestureDrag")
            self.assertTrue(handle.get_visible())

        # Drag should update card position via overlay allocation without mutating margins
        start_x, start_y, start_w, start_h = pip.get_card_geometry()
        self.assertEqual(pip.get_margin_start(), 0)
        self.assertEqual(pip.get_margin_top(), 0)

        # Verify monotonic smooth move via _apply_geometry without mutating margins
        pip._apply_geometry(100, 80, start_w, start_h)
        _pump(50)
        self.assertEqual(pip.get_card_geometry()[:2], (100, 80))
        self.assertEqual(pip.get_margin_start(), 0)
        self.assertEqual(pip.get_margin_top(), 0)

        # Verify parent-space coordinate drag helper does not oscillate as card moves
        pip._is_dragging = True
        pip._drag_parent = mgr.overlay
        pip._drag_start_x = 100
        pip._drag_start_y = 80
        pip._cached_pw = mgr.overlay.get_width()
        pip._cached_ph = mgr.overlay.get_height()
        pip._cached_cw = start_w
        pip._cached_ch = start_h
        px_origin, py_origin = pip._to_parent_coords(pip.drag_handle_box, pip, 0.0, 0.0)
        px0, py0 = pip._to_parent_coords(pip.drag_handle_box, mgr.overlay, 20.0, 10.0)
        self.assertAlmostEqual(px0, 100.0 + px_origin + 20.0, delta=1.0)
        self.assertAlmostEqual(py0, 80.0 + py_origin + 10.0, delta=1.0)
        pip._is_dragging = False

        # Verify resizing larger and smaller (clamped to MIN_WIDTH / MIN_HEIGHT and parent bounds)
        pip._apply_geometry(100, 80, 560, 390)
        _pump(50)
        self.assertEqual(pip.get_card_geometry(), (100, 80, 560, 390))
        _, pip_bounds = pip.compute_bounds(mgr.overlay)
        self.assertEqual(int(round(pip_bounds.size.width)), 560)
        self.assertEqual(int(round(pip_bounds.size.height)), 390)

        pip._apply_geometry(100, 80, 50, 50)
        _pump(50)
        self.assertEqual(pip.get_card_geometry()[2:], (PipTerminalCard.MIN_WIDTH, PipTerminalCard.MIN_HEIGHT))
        _, pip_bounds_min = pip.compute_bounds(mgr.overlay)
        self.assertEqual(int(round(pip_bounds_min.size.width)), PipTerminalCard.MIN_WIDTH)
        self.assertEqual(int(round(pip_bounds_min.size.height)), PipTerminalCard.MIN_HEIGHT)

        # Resize to custom dimensions, minimize (hides handles), then restore (keeps custom dimensions)
        pip._apply_geometry(120, 90, 520, 340)
        _pump(40)
        pip.min_btn.emit("clicked")
        _pump(40)
        self.assertTrue(pip.is_minimized)
        for handle in pip.resize_handles.values():
            self.assertFalse(handle.get_visible())

        pip.min_btn.emit("clicked")
        for _ in range(10):
            _pump(30)
            _, pip_bounds_restored = pip.compute_bounds(mgr.overlay)
            if int(round(pip_bounds_restored.size.width)) == 520:
                break
        self.assertFalse(pip.is_minimized)
        self.assertEqual(pip.get_card_geometry()[2:], (520, 340))
        self.assertEqual(int(round(pip_bounds_restored.size.width)), 520)
        self.assertEqual(int(round(pip_bounds_restored.size.height)), 340)
        for handle in pip.resize_handles.values():
            self.assertTrue(handle.get_visible())

        win.destroy()

    def test_pip_terminal_embedded_prompt_input_area(self):
        """Streaming PiP window shows an embedded prompt input area that sends commands, stops execution, and syncs busy state."""
        try:
            import gi
            gi.require_version("Gtk", "4.0")
            gi.require_version("GLib", "2.0")
            from gi.repository import GLib, Gtk
        except (ImportError, ModuleNotFoundError):
            self.skipTest("PyGObject (gi) not installed")
        from ui.workspace_layout import WorkspaceLayoutManager
        from ui.session_tab import SessionTab
        from ui.pip_terminal import PipTerminalCard
        from ui.input_dock import InputDock

        mgr = WorkspaceLayoutManager()
        term_w = Gtk.Box()
        code_w = Gtk.Box()
        mgr.register_section("explorer", "File Explorer", "folder-symbolic", Gtk.Box())
        mgr.register_section("terminal", "Terminal", "utilities-terminal-symbolic", term_w)
        mgr.register_section("code_viewer", "File View", "text-x-generic-symbolic", code_w)
        mgr.rebuild_layout()

        sent = []
        stopped = []

        tv = Gtk.TextView()
        tab = SessionTab(
            tab_id=1,
            label="Session 1",
            term_view=tv,
            term_buffer=tv.get_buffer(),
            terminal_canvas=term_w,
            code_viewer=code_w,
            workspace_layout=mgr,
        )
        pip = PipTerminalCard(
            tab=tab,
            on_execute_cb=lambda txt: sent.append(txt),
            on_stop_cb=lambda: stopped.append(True),
        )
        tab.pip_card = pip
        mgr.overlay.add_overlay(pip)

        dock = InputDock(
            on_send=lambda _t: None,
            on_stop=lambda: None,
            on_mode_trigger=lambda _b: None,
            on_busy_change=lambda busy, hint: pip.set_busy(busy, hint),
        )

        win = Gtk.Window()
        win.set_default_size(960, 640)
        win.set_child(mgr.widget)
        win.present()

        def _pump(ms: int = 40):
            loop = GLib.MainLoop()
            GLib.timeout_add(ms, lambda: (loop.quit(), False)[1])
            loop.run()

        tab.set_view_mode("pip", user_initiated=True)
        _pump(60)

        self.assertFalse(mgr.is_section_visible("terminal"))
        self.assertTrue(mgr.is_section_visible("code_viewer"))
        self.assertTrue(pip.get_visible())
        self.assertTrue(pip.pip_input_box.get_visible())
        self.assertTrue(pip.pip_entry.get_visible())
        self.assertTrue(pip.pip_entry.get_mapped())
        self.assertTrue(pip.pip_send_btn.get_visible())
        self.assertFalse(pip.pip_stop_btn.get_visible())

        # Send prompt from inside the small streaming window
        pip.pip_entry.set_text("explain this function")
        pip.pip_send_btn.emit("clicked")
        self.assertEqual(sent, ["explain this function"])
        self.assertEqual(pip.pip_entry.get_text(), "")
        self.assertEqual(tab.cmd_history, ["explain this function"])

        # Busy state syncs spinner + stop button inside streaming window
        dock.set_busy(True, hint="Agent thinking...")
        self.assertTrue(pip.pip_spinner.get_visible())
        self.assertTrue(pip.pip_stop_btn.get_visible())
        pip.pip_stop_btn.emit("clicked")
        self.assertEqual(stopped, [True])

        dock.set_busy(False)
        self.assertFalse(pip.pip_spinner.get_visible())
        self.assertFalse(pip.pip_stop_btn.get_visible())

        win.destroy()

    def test_sidebar_compact_telemetry_and_minimal_css(self):
        """Sidebar bottom CPU/RAM/SSD uses compact MiniMeterBar (low height) and minimal CSS parses cleanly."""
        try:
            import gi
            gi.require_version("Gtk", "4.0")
            from gi.repository import Gtk
        except (ImportError, ModuleNotFoundError):
            self.skipTest("PyGObject (gi) not installed")
        from types import SimpleNamespace
        from ui.sidebar import AssistantSidebar, MiniMeterBar
        from ui.css import CUSTOM_CSS

        provider = Gtk.CssProvider()
        errors = []
        provider.connect("parsing-error", lambda _p, _s, err: errors.append(str(err)))
        provider.load_from_data(CUSTOM_CSS.encode("utf-8"))
        self.assertEqual(errors, [])

        eng = SimpleNamespace(
            model_name="Gemini 4 Hydrogen",
            cwd="/tmp",
            execution_mode="auto",
            active_conversation_id=None,
            get_saved_conversations=lambda limit=5: [],
        )
        sb = AssistantSidebar(engine=eng, account_mgr=None)
        self.assertIsInstance(sb.cpu_graph, MiniMeterBar)
        self.assertIsInstance(sb.ram_graph, MiniMeterBar)
        self.assertIsInstance(sb.storage_graph, MiniMeterBar)

        sb.update_metrics("CPU 12.4%", 0.124, "RAM 3.7/8.0 GB", 0.46, "Storage 20.9 GB free", 0.80)
        self.assertEqual(sb.cpu_lbl.get_text(), "12.4%")
        self.assertAlmostEqual(sb.cpu_graph.get_fraction(), 0.124, places=3)
        self.assertEqual(sb.ram_lbl.get_text(), "3.7G")
        self.assertAlmostEqual(sb.ram_graph.get_fraction(), 0.46, places=2)
        self.assertEqual(sb.storage_lbl.get_text(), "20.9G")
        self.assertAlmostEqual(sb.storage_graph.get_fraction(), 0.80, places=2)

    def test_sidebar_hardware_details_popovers(self):
        """Clicking CPU, RAM, or SSD tiles opens a live detailed hardware inspector popover."""
        try:
            import gi
            gi.require_version("Gtk", "4.0")
            from gi.repository import GLib, Gtk
        except (ImportError, ModuleNotFoundError):
            self.skipTest("PyGObject (gi) not installed")
        from types import SimpleNamespace
        from ui.sidebar import AssistantSidebar
        from ui.popovers import collect_hardware_details

        details = collect_hardware_details(str(BASE_DIR))
        self.assertIn("cpu", details)
        self.assertIn("ram", details)
        self.assertIn("ssd", details)
        self.assertGreaterEqual(details["cpu"]["logical_cores"], 1)
        self.assertGreater(details["ssd"]["active_mount"]["total_bytes"], 0)

        eng = SimpleNamespace(
            model_name="Gemini 4 Hydrogen",
            cwd=str(BASE_DIR),
            execution_mode="auto",
            active_conversation_id=None,
            get_saved_conversations=lambda limit=5: [],
        )
        sb = AssistantSidebar(engine=eng, account_mgr=None)

        # Each metric tile has pointer cursor and click controller
        for tile in (sb.cpu_tile, sb.ram_tile, sb.storage_tile):
            self.assertIsNotNone(tile.get_cursor())
            self.assertEqual(tile.get_cursor().get_name(), "pointer")
            ctrls = tile.observe_controllers()
            has_click = any(isinstance(ctrls.get_item(i), Gtk.GestureClick) for i in range(ctrls.get_n_items()))
            self.assertTrue(has_click)

        win = Gtk.Window()
        win.set_default_size(400, 600)
        win.set_child(sb)
        win.present()

        def _pump(ms=60):
            loop = GLib.MainLoop()
            GLib.timeout_add(ms, lambda: (loop.quit(), False)[1])
            loop.run()

        _pump(60)
        h_before = (sb.cpu_tile.get_height(), sb.ram_tile.get_height(), sb.storage_tile.get_height())

        # Clicking CPU tile opens CPU popover without expanding tile height
        sb.cpu_tile.emit("clicked")
        pop = sb._active_hw_popover
        self.assertIsNotNone(pop)
        _pump(60)
        self.assertTrue(pop.get_visible())
        self.assertEqual(pop.active_section(), "cpu")
        self.assertTrue(sb.cpu_tile.has_css_class("hw-tile-active"))
        self.assertEqual(
            (sb.cpu_tile.get_height(), sb.ram_tile.get_height(), sb.storage_tile.get_height()),
            h_before,
        )

        # Header icon must be centered horizontally and vertically inside icon_wrap
        icon_wrap = pop.get_child().get_first_child().get_first_child()
        hdr_icon = icon_wrap.get_first_child()
        _, icon_b = hdr_icon.compute_bounds(icon_wrap)
        self.assertAlmostEqual(
            icon_b.origin.x + icon_b.size.width / 2.0,
            icon_wrap.get_width() / 2.0,
            delta=1.0,
        )
        self.assertAlmostEqual(
            icon_b.origin.y + icon_b.size.height / 2.0,
            icon_wrap.get_height() / 2.0,
            delta=1.0,
        )

        # Switch to RAM and SSD inside the popover
        pop.select_section("ram")
        self.assertEqual(pop.active_section(), "ram")
        self.assertTrue(sb.ram_tile.has_css_class("hw-tile-active"))
        self.assertFalse(sb.cpu_tile.has_css_class("hw-tile-active"))

        pop.select_section("ssd")
        self.assertEqual(pop.active_section(), "ssd")
        self.assertTrue(sb.storage_tile.has_css_class("hw-tile-active"))

        # Opening SSD tile again toggles it closed and cleans up active highlight
        toggled = sb.open_hardware_popover("ssd")
        self.assertIsNone(toggled)
        _pump(40)
        self.assertFalse(sb.storage_tile.has_css_class("hw-tile-active"))
        win.destroy()

    def test_headerbar_right_controls_same_height_and_alignment(self):
        """Top-panel account, 3-dots menu, minimize, and close buttons share identical height and vertical bounds."""
        try:
            import gi
            gi.require_version("Gtk", "4.0")
            gi.require_version("Adw", "1")
            from gi.repository import Adw, Gdk, GLib, Gtk
            Adw.init()
        except (ImportError, ModuleNotFoundError):
            self.skipTest("PyGObject / Adwaita not installed")
        from types import SimpleNamespace
        import gnome_assistant
        from ui.css import CUSTOM_CSS

        provider = Gtk.CssProvider()
        provider.load_from_data(CUSTOM_CSS.encode("utf-8"))
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

        win = Adw.ApplicationWindow()
        win.set_default_size(800, 400)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        win.set_content(box)

        hb = Adw.HeaderBar()
        hb.add_css_class("minimal-top-panel")
        hb.set_size_request(-1, 40)
        box.append(hb)

        mb = Gtk.MenuButton()
        mb.add_css_class("flat")
        mb.add_css_class("top-panel-icon-btn")
        mb.set_icon_name("open-menu-symbolic")
        mb.set_valign(Gtk.Align.CENTER)
        hb.pack_end(mb)

        ab = Gtk.Button(label="user@example.com")
        ab.add_css_class("flat")
        ab.add_css_class("top-panel-account-btn")
        ab.set_valign(Gtk.Align.CENTER)
        hb.pack_end(ab)

        dummy = SimpleNamespace(header=hb, menu_btn=mb, account_btn=ab)
        gnome_assistant.SystemAssistantWindow._align_header_controls(dummy)

        win.present()
        loop = GLib.MainLoop()
        GLib.timeout_add(120, lambda: (loop.quit(), False)[1])
        loop.run()

        _, ab_b = ab.compute_bounds(hb)
        _, mb_b = mb.get_first_child().compute_bounds(hb)

        wc_btns = []
        def _find_wc(w):
            if w.get_css_name() == "windowcontrols":
                c = w.get_first_child()
                while c is not None:
                    if c.get_width() > 0:
                        wc_btns.append(c)
                    c = c.get_next_sibling()
            c = w.get_first_child()
            while c is not None:
                _find_wc(c)
                c = c.get_next_sibling()
        _find_wc(hb)

        self.assertGreaterEqual(len(wc_btns), 1)
        self.assertEqual(ab.get_height(), mb.get_first_child().get_height())
        self.assertAlmostEqual(ab_b.origin.y, mb_b.origin.y, delta=0.5)
        self.assertAlmostEqual(ab_b.size.height, mb_b.size.height, delta=0.5)
        for wc_btn in wc_btns:
            _, wc_b = wc_btn.compute_bounds(hb)
            self.assertEqual(wc_btn.get_height(), ab.get_height())
            self.assertAlmostEqual(wc_b.origin.y, ab_b.origin.y, delta=0.5)
            self.assertAlmostEqual(wc_b.size.height, ab_b.size.height, delta=0.5)

        win.destroy()

    def test_prompt_paste_screenshots_and_copied_documents(self):
        """Prompt area supports pasting screenshots (Gdk.Texture / image bytes), Gdk.FileList, and URI-list documents."""
        try:
            import gi
            gi.require_version("Gtk", "4.0")
            gi.require_version("Gdk", "4.0")
            gi.require_version("GdkPixbuf", "2.0")
            gi.require_version("GLib", "2.0")
            from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk
        except (ImportError, ModuleNotFoundError):
            self.skipTest("PyGObject / GdkPixbuf not installed")
        from ui.clipboard_attach import (
            attach_from_clipboard,
            parse_clipboard_file_paths,
            save_clipboard_image_bytes,
            save_clipboard_texture,
        )
        from ui.input_dock import InputDock
        from ui.pip_terminal import PipTerminalCard
        from ui.session_tab import SessionTab

        with tempfile.TemporaryDirectory() as tmp:
            doc_path = os.path.join(tmp, "project spec.pdf")
            with open(doc_path, "wb") as f:
                f.write(b"%PDF-1.4\n")
            txt_path = os.path.join(tmp, "notes.txt")
            with open(txt_path, "w", encoding="utf-8") as f:
                f.write("hello")

            # 1. Parsing copied files (x-special/gnome-copied-files, file:// with spaces, plain path, normal text)
            uri_raw = f"copy\nfile://{doc_path.replace(' ', '%20')}\n{txt_path}\n"
            self.assertEqual(parse_clipboard_file_paths(uri_raw), [os.path.abspath(doc_path), os.path.abspath(txt_path)])
            self.assertEqual(parse_clipboard_file_paths("just some normal prompt text"), [])
            self.assertEqual(parse_clipboard_file_paths("https://example.com/file.pdf"), [])

            # 2. Saving screenshot Gdk.Texture & raw image bytes
            pb = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, True, 8, 8, 8)
            pb.fill(0x336699ff)
            tex = Gdk.Texture.new_for_pixbuf(pb)
            shot_path = save_clipboard_texture(tex)
            self.assertIsNotNone(shot_path)
            self.assertTrue(os.path.exists(shot_path))
            self.assertTrue(shot_path.endswith(".png"))

            jpg_path = save_clipboard_image_bytes(b"\xff\xd8\xff\xe0test", mime_type="image/jpeg")
            self.assertIsNotNone(jpg_path)
            self.assertTrue(os.path.exists(jpg_path))
            self.assertTrue(jpg_path.endswith(".jpg"))

            # 3. Real Gdk.Clipboard texture + FileList attach flow into InputDock & synced PipTerminalCard
            sent_prompts = []
            tv = Gtk.TextView()
            tab = SessionTab(tab_id=1, label="S1", term_view=tv, term_buffer=tv.get_buffer())
            pip_ref = [None]
            dock = InputDock(
                on_send=lambda txt: sent_prompts.append((txt, list(dock.attached_files))),
                on_stop=lambda: None,
                on_mode_trigger=lambda _b: None,
                on_attachments_change=lambda files: pip_ref[0].sync_attachments(files) if pip_ref[0] else None,
            )
            pip = PipTerminalCard(
                tab=tab,
                on_execute_cb=dock.on_send,
                on_attach_cb=dock.add_attachment,
                on_remove_attach_cb=dock.remove_attachment,
            )
            pip_ref[0] = pip

            disp = Gdk.Display.get_default()
            cb = disp.get_clipboard() if disp else None
            if cb is not None:
                def _pump(ms: int = 40):
                    loop = GLib.MainLoop()
                    GLib.timeout_add(ms, lambda: (loop.quit(), False)[1])
                    loop.run()

                # Put screenshot texture on clipboard and paste
                cb.set_content(Gdk.ContentProvider.new_for_value(tex))
                ok_tex = attach_from_clipboard(cb, dock.add_attachment)
                self.assertTrue(ok_tex)
                _pump(60)
                self.assertEqual(len(dock.attached_files), 1)
                self.assertTrue(dock.attached_files[0].endswith(".png"))
                self.assertEqual(pip._attached_files, dock.attached_files)

                # Put copied FileList (PDF + txt) on clipboard and paste into PiP
                if hasattr(Gdk, "FileList"):
                    fl = Gdk.FileList.new_from_list([
                        Gio.File.new_for_path(doc_path),
                        Gio.File.new_for_path(txt_path),
                    ])
                    cb.set_content(Gdk.ContentProvider.new_for_value(fl))
                    ok_fl = attach_from_clipboard(cb, pip._on_pip_attach)
                    self.assertTrue(ok_fl)
                    _pump(60)
                    self.assertIn(os.path.abspath(doc_path), dock.attached_files)
                    self.assertIn(os.path.abspath(txt_path), dock.attached_files)
                    self.assertEqual(pip._attached_files, dock.attached_files)

                # Put plain text on clipboard and paste into InputDock entry (empty & selection replace)
                cb.set("hello\nworld")
                dock.entry.get_delegate().emit("paste-clipboard")
                _pump(80)
                self.assertEqual(dock.entry.get_text(), "hello world")

                dock.entry.set_text("fix old bug")
                dock.entry.select_region(4, 7)
                cb.set("new")
                dock.entry.get_delegate().emit("paste-clipboard")
                _pump(80)
                self.assertEqual(dock.entry.get_text(), "fix new bug")

            # Sending from PipTerminalCard with attachments even when entry is empty succeeds
            dock.add_attachment(doc_path)
            pip._on_pip_send()
            self.assertEqual(len(sent_prompts), 1)
            self.assertIn(os.path.abspath(doc_path), sent_prompts[0][1])

            for p in (shot_path, jpg_path):
                if p and os.path.exists(p):
                    os.unlink(p)

    def test_explorer_hides_duplicate_inner_header_when_mounted(self):
        """Mounting VSCodeExplorerView into explorer_pane hides the duplicate inner header and syncs folder name."""
        try:
            import gi
            gi.require_version("Gtk", "4.0")
            from gi.repository import Gtk
        except (ImportError, ModuleNotFoundError):
            self.skipTest("PyGObject (gi) not installed")
        from types import SimpleNamespace
        from ui.workspace_layout import WorkspaceLayoutManager
        from ui.explorer import VSCodeExplorerView

        mgr = WorkspaceLayoutManager()
        exp = VSCodeExplorerView(engine=SimpleNamespace(cwd="/tmp/edutech"))
        self.assertTrue(exp.header_box.get_visible())

        pane = mgr.register_section("explorer", "File Explorer", "folder-symbolic", exp)
        exp.set_section_pane(pane)

        self.assertFalse(exp.header_box.get_visible())
        self.assertEqual(pane.title_lbl.get_text(), "Explorer")
        self.assertEqual(pane.subpath_lbl.get_text(), "edutech")
        self.assertTrue(pane.subpath_lbl.get_visible())

    def test_explorer_and_code_viewer_use_theme_symbolic_icons(self):
        """File Explorer folders, files, agent banner, and Code Viewer header use GTK symbolic icons, not SVG files."""
        try:
            import gi
            gi.require_version("Gtk", "4.0")
            from gi.repository import Gtk
        except (ImportError, ModuleNotFoundError):
            self.skipTest("PyGObject (gi) not installed")
        from types import SimpleNamespace
        from ui.explorer import VSCodeExplorerView
        from ui.code_viewer import AgentCodeViewer
        from ui.workspace_layout import WorkspaceLayoutManager

        with tempfile.TemporaryDirectory() as tmpdir:
            sub = os.path.join(tmpdir, "src")
            os.makedirs(sub, exist_ok=True)
            py_file = os.path.join(sub, "app.py")
            with open(py_file, "w") as f:
                f.write("print('ok')\n")

            exp = VSCodeExplorerView(engine=SimpleNamespace(cwd=tmpdir))
            exp.expanded_paths.add(sub)
            exp.set_visible(True)
            exp.rescan(force=True)

            # Banner icon uses symbolic icon_name
            self.assertEqual(exp.robot_ico.get_storage_type(), Gtk.ImageType.ICON_NAME)
            self.assertTrue((exp.robot_ico.get_icon_name() or "").endswith("-symbolic"))

            # Collect all Gtk.Image icons in tree rows
            images = []
            row = exp.tree_container.get_first_child()
            while row is not None:
                child = row.get_first_child()
                while child is not None:
                    if isinstance(child, Gtk.Image):
                        images.append(child)
                    child = child.get_next_sibling()
                row = row.get_next_sibling()

            self.assertGreaterEqual(len(images), 2)
            for img in images:
                self.assertEqual(img.get_storage_type(), Gtk.ImageType.ICON_NAME)
                self.assertTrue((img.get_icon_name() or "").endswith("-symbolic"))

            # Agent activity updates keep symbolic icon_name
            exp.set_agent_activity(py_file, "editing")
            self.assertEqual(exp.robot_ico.get_storage_type(), Gtk.ImageType.ICON_NAME)
            self.assertTrue((exp.robot_ico.get_icon_name() or "").endswith("-symbolic"))
            exp.clear_agent_active()
            self.assertEqual(exp.robot_ico.get_storage_type(), Gtk.ImageType.ICON_NAME)
            self.assertTrue((exp.robot_ico.get_icon_name() or "").endswith("-symbolic"))

            # Code viewer pane header also stays symbolic
            mgr = WorkspaceLayoutManager()
            cv = AgentCodeViewer(engine=SimpleNamespace(cwd=tmpdir))
            pane = mgr.register_section("code_viewer", "File View", "text-x-generic-symbolic", cv)
            cv.set_section_pane(pane)
            cv.open_file(py_file, user_initiated=False)
            self.assertEqual(pane.icon_img.get_storage_type(), Gtk.ImageType.ICON_NAME)
            self.assertTrue((pane.icon_img.get_icon_name() or "").endswith("-symbolic"))

    def test_custom_model_manager_crud_and_env(self):
        """Tests CustomModelManager creation, storage, environment export, and deletion."""
        from pathlib import Path
        from core.custom_models import CustomModelManager

        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            temp_path = Path(f.name)

        try:
            mgr = CustomModelManager(temp_path)
            # Add DeepSeek model
            ok, msg, entry = mgr.add_custom_model(
                name="DeepSeek V3",
                model_name="deepseek-chat",
                provider="deepseek",
                api_key="sk-test-key-12345",
                api_base="https://api.deepseek.com",
            )
            self.assertTrue(ok)
            self.assertEqual(entry["id"], "custom-deepseek-deepseek-chat")
            self.assertTrue(mgr.is_custom_model(entry["id"]))

            # Verify environment export
            env = mgr.get_env(entry["id"])
            self.assertEqual(env.get("DEEPSEEK_API_KEY"), "sk-test-key-12345")
            self.assertEqual(env.get("OPENAI_BASE_URL"), "https://api.deepseek.com")

            # Remove model
            del_ok = mgr.remove_custom_model(entry["id"])
            self.assertTrue(del_ok)
            self.assertFalse(mgr.is_custom_model(entry["id"]))
        finally:
            if temp_path.exists():
                os.remove(temp_path)

    def test_custom_model_dialogs(self):
        """Tests AddCustomModelDialog and ModelSelectorDialog UI classes."""
        try:
            import gi
            gi.require_version("Gtk", "4.0")
            gi.require_version("Adw", "1")
            from gi.repository import Gtk, Adw
            Adw.init()
        except (ImportError, ModuleNotFoundError):
            self.skipTest("PyGObject / Adwaita not installed in venv")

        from ui.dialogs import AddCustomModelDialog, ModelSelectorDialog
        from core.custom_models import custom_models_manager

        dlg_add = AddCustomModelDialog()
        self.assertIn("Custom AI Model", dlg_add.get_title())

        # Test AddCustomModelDialog with opencode initial_provider
        dlg_opencode = AddCustomModelDialog(initial_provider="opencode")
        self.assertIn("Custom AI Model", dlg_opencode.get_title())
        self.assertEqual(dlg_opencode.api_base_row.get_text(), "https://opencode.ai/zen/v1")
        self.assertEqual(dlg_opencode.model_name_row.get_text(), "deepseek-v4-pro")

        # Test with custom model added
        ok, msg, entry = custom_models_manager.add_custom_model(
            name="Unit Test Model",
            model_name="gpt-4o",
            provider="openai",
            api_key="sk-unit-test",
        )
        self.assertTrue(ok)

        try:
            chosen = []
            dlg_sel = ModelSelectorDialog(
                current_model_id=entry["id"],
                on_model_selected=lambda mid, mname: chosen.append((mid, mname)),
            )
            self.assertEqual(dlg_sel.get_title(), "Select AI Model")
        finally:
            custom_models_manager.remove_custom_model(entry["id"])

        # Test connecting OpenCode provider loads all free and pro models in ModelSelectorDialog
        ok, msg, opencode_entries = custom_models_manager.add_provider_models("opencode", "test-api-key")
        self.assertTrue(ok)
        self.assertGreaterEqual(len(opencode_entries), 5)

        try:
            dlg_models = ModelSelectorDialog(current_model_id="gemini-4-hydrogen-high")
            self.assertEqual(dlg_models.get_title(), "Select AI Model")
            # Verify custom models exist
            custom_models = custom_models_manager.get_custom_models()
            opencode_models = [m for m in custom_models if m.get("provider") == "opencode"]
            self.assertEqual(len(opencode_models), len(opencode_entries))
            # Verify free models are flagged with is_free=True
            free_models = [m for m in opencode_models if m.get("is_free")]
            self.assertGreaterEqual(len(free_models), 3)
        finally:
            custom_models_manager.remove_provider_models("opencode")

    def test_font_path_linking_and_typography(self):
        """Tests linking downloaded font paths, isolated persistence, and backup recovery across updates."""
        from pathlib import Path
        from core.settings import SettingsManager

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_root = Path(tmpdir)
            primary_file = tmp_root / ".agent_settings.json"
            backup_file = tmp_root / "backup" / "settings.json"
            mgr = SettingsManager(file_path=primary_file, backup_file_path=backup_file)

            font_path = "~/.fonts/Fira Code/FiraCode-Regular.ttf"
            if os.path.exists(os.path.expanduser(font_path)):
                entry = mgr.import_font_file(font_path, set_as_terminal_font=True)
                self.assertIsNotNone(entry)
                self.assertEqual(entry["family"], "Fira Code")
                self.assertEqual(mgr.get_typography("terminal")["font_family"], "Fira Code")
                mgr.remove_custom_font("Fira Code")

            mgr.set_typography("terminal", "Courier Prime", 12.5, save=True)
            mgr.set_typography("code_viewer", "JetBrains Mono", 11.0, save=True)
            self.assertEqual(mgr.get_typography("terminal")["font_family"], "Courier Prime")
            self.assertEqual(mgr.get_typography("terminal")["font_size"], 12.5)
            self.assertTrue(primary_file.exists())
            self.assertTrue(backup_file.exists())

            # Simulate fresh install / missing primary file or corrupt primary JSON -> recovers from backup
            primary_file.unlink()
            recovered = SettingsManager(file_path=primary_file, backup_file_path=backup_file)
            self.assertEqual(recovered.get_typography("terminal")["font_family"], "Courier Prime")
            self.assertEqual(recovered.get_typography("terminal")["font_size"], 12.5)
            self.assertEqual(recovered.get_typography("code_viewer")["font_family"], "JetBrains Mono")
            self.assertEqual(recovered.get_typography("code_viewer")["font_size"], 11.0)

            primary_file.write_text("{CORRUPT JSON", encoding="utf-8")
            recovered2 = SettingsManager(file_path=primary_file, backup_file_path=backup_file)
            self.assertEqual(recovered2.get_typography("terminal")["font_family"], "Courier Prime")
            self.assertEqual(recovered2.get_typography("terminal")["font_size"], 12.5)

    def test_terminal_renderer_agent_response_formatting(self):
        """Tests professional agent response text rendering with markdown tags."""
        try:
            import gi
            gi.require_version("Gtk", "4.0")
            from gi.repository import Gtk
        except (ImportError, ModuleNotFoundError):
            self.skipTest("PyGObject / GTK4 not available")

        from ui.terminal_renderer import TerminalRenderer

        buf = Gtk.TextBuffer()
        TerminalRenderer.setup_tags(buf)

        sample_reply = (
            "# Agent Response Summary\n"
            "This is **critical** information with `sample_code()` inside.\n"
            "- Step 1: Run tests\n"
            "- Step 2: Deploy\n"
            "> Note: Always verify in staging\n"
            "```python\n"
            "print('Hello World')\n"
            "```\n"
        )

        TerminalRenderer.insert_formatted_reply(buf, None, sample_reply)
        text_out = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), True)
        self.assertIn("Agent Response Summary", text_out)
        self.assertIn("critical", text_out)
        self.assertIn("sample_code()", text_out)
        self.assertIn("Step 1: Run tests", text_out)
        self.assertIn("Hello World", text_out)

    def test_font_slash_command(self):
        """Tests /font slash command resolution in execution engine."""
        from core.engine import InstructionEngine
        engine = InstructionEngine()

        label, cmd, reply = engine.resolve_instruction("/font")
        self.assertEqual(cmd, "__FONT__")

        label, cmd, reply = engine.resolve_instruction("/font ~/.fonts/Fira Code/FiraCode-Regular.ttf")
        self.assertTrue(cmd.startswith("__FONT__"))
        self.assertIn("FiraCode-Regular.ttf", cmd)

        label, cmd, reply = engine.resolve_instruction("/font 11pt")
        self.assertEqual(cmd, "__FONT__11pt")

    def test_clean_val_and_clean_text_unescaping(self):
        """Tests that escaped newlines, quotes, and JSON representations are properly unescaped."""
        from core.runner import clean_val
        from ui.terminal_renderer import TerminalRenderer

        escaped = '"# Architecture Plan\\n\\nVerdict: **Approved**\\nLine 2"'
        cleaned_val = clean_val(escaped)
        cleaned_text = TerminalRenderer.clean_text(escaped)

        self.assertNotIn("\\n", cleaned_val)
        self.assertIn("\n\nVerdict: **Approved**\n", cleaned_val)
        self.assertFalse(cleaned_val.startswith('"'))

        self.assertNotIn("\\n", cleaned_text)
        self.assertIn("\n\nVerdict: **Approved**\n", cleaned_text)
        self.assertFalse(cleaned_text.startswith('"'))

    def test_markdown_rendering_in_code_write(self):
        """Tests that markdown files in insert_code_write are rendered with headings instead of raw code lines."""
        try:
            import gi
            gi.require_version("Gtk", "4.0")
            from gi.repository import Gtk
        except (ImportError, ModuleNotFoundError):
            self.skipTest("PyGObject (gi) not installed in venv; available in system python")
        from ui.terminal_renderer import TerminalRenderer

        tb = Gtk.TextBuffer()
        TerminalRenderer.setup_tags(tb)

        md_content = "# Project Overview\n\n## Section 1\nThis is a **vital** detail.\n```bash\necho 123\n```\n"
        TerminalRenderer.insert_code_write(tb, None, "README.md", md_content)

        text = tb.get_text(tb.get_start_iter(), tb.get_end_iter(), True)
        self.assertIn("Project Overview", text)
        self.assertIn("Section 1", text)
        self.assertNotIn("# Project Overview", text)
        self.assertNotIn("## Section 1", text)
        self.assertIn("vital", text)
        self.assertIn("README.md", text)
        self.assertIn("[Markdown]", text)

    def test_thematic_code_write_editor_formatting(self):
        """Code writing editor in terminal uses thematic neutral dark palette, open-right framing, and TS highlighting."""
        try:
            import gi
            gi.require_version("Gtk", "4.0")
            from gi.repository import Gtk
        except (ImportError, ModuleNotFoundError):
            self.skipTest("PyGObject (gi) not installed in venv; available in system python")
        from ui.terminal_renderer import TerminalRenderer

        tb = Gtk.TextBuffer()
        TerminalRenderer.setup_tags(tb)

        long_path = "/tmp/very/long/project/workspace/edutech/apps/api/src/runtime.ts"
        ts_code = "import type { Express } from 'express'\nconst client = new PrismaClient()\n"
        TerminalRenderer.insert_code_write(tb, None, long_path, ts_code)

        text = tb.get_text(tb.get_start_iter(), tb.get_end_iter(), True)
        self.assertIn("runtime.ts", text)
        self.assertIn("[TypeScript]", text)
        self.assertIn(f"Path: {long_path}", text)
        # No broken right-hand box closing corners
        self.assertNotIn("╮", text)
        self.assertNotIn("┤", text)
        self.assertNotIn("╯", text)

        # Verify neutral dark surface colors match terminal theme
        self.assertEqual(TerminalRenderer.TAG_DEFINITIONS["code_block"]["paragraph-background"], "#161618")
        self.assertEqual(TerminalRenderer.TAG_DEFINITIONS["code_editor_title"]["paragraph-background"], "#1b1b1f")

        # Verify TS 'type' keyword and PascalCase 'Express'/'PrismaClient' types tokenize properly
        tokens = dict((t, k) for t, k in TerminalRenderer._tokenize_code_line(ts_code.splitlines()[0]) if k)
        self.assertEqual(tokens.get("import"), "kw")
        self.assertEqual(tokens.get("type"), "kw")
        self.assertEqual(tokens.get("Express"), "type")
        self.assertEqual(tokens.get("'express'"), "str")

    def test_multi_edit_file_diff_rendering(self):
        """Multi-edit edit_file calls using Edits list must extract hunks and render real diffs, not +0 -0."""
        try:
            import gi
            gi.require_version("Gtk", "4.0")
            from gi.repository import Gtk
        except (ImportError, ModuleNotFoundError):
            self.skipTest("PyGObject (gi) not installed in venv; available in system python")
        from core.runner import parse_step, extract_edit_pairs
        from ui.terminal_renderer import TerminalRenderer

        step = {
            "step_index": 4,
            "type": "PLANNER_RESPONSE",
            "tool_calls": [
                {
                    "name": "edit_file",
                    "args": {
                        "Path": "/tmp/LoginPage.tsx",
                        "Edits": [
                            {"Target": "const oldTitle = 'A'", "Replacement": "const newTitle = 'B'"},
                            {"Target": "return <div />", "Replacement": "return <main />\n"},
                        ],
                    },
                }
            ],
        }
        parsed = parse_step(step)
        self.assertIsNotNone(parsed)
        self.assertEqual(len(parsed.tool_actions), 1)
        pairs = extract_edit_pairs(parsed.tool_actions[0].args)
        self.assertEqual(len(pairs), 2)

        tb = Gtk.TextBuffer()
        TerminalRenderer.setup_tags(tb)
        TerminalRenderer.insert_code_diff(
            tb, None, "/tmp/LoginPage.tsx", pairs[0][0], pairs[0][1], edits=pairs
        )
        text = tb.get_text(tb.get_start_iter(), tb.get_end_iter(), True)
        self.assertIn("Diff · LoginPage.tsx", text)
        self.assertIn("+2 -2 lines", text)
        self.assertIn("const newTitle = 'B'", text)
        self.assertIn("return <main />", text)
        self.assertNotIn("+0 -0 lines", text)

    def test_code_viewer_shows_when_data_added_in_file(self):
        """Tests that when any data is added inside a file, code_viewer reveals in split mode showing line additions."""
        try:
            import gi
            gi.require_version("Gtk", "4.0")
            from gi.repository import Gtk
        except (ImportError, ModuleNotFoundError):
            self.skipTest("PyGObject (gi) not installed in venv; available in system python")
        from ui.session_tab import SessionTab
        from ui.code_viewer import AgentCodeViewer

        tab = SessionTab(tab_id=1, label="Test")
        tab.view_mode = "terminal"

        viewer = AgentCodeViewer(tab=tab)

        # 1. Checking a file must NOT force split mode open if user is in terminal view
        import tempfile, os
        with tempfile.NamedTemporaryFile("w", delete=False, suffix=".py") as tf:
            tf.write("line 1\nline 2\n")
            tf.flush()
            tmp_check = tf.name
        try:
            viewer.show_agent_checking(tmp_check, focus_line=1)
            self.assertEqual(tab.view_mode, "terminal")
            self.assertFalse(viewer.get_visible())
        finally:
            if os.path.exists(tmp_check):
                os.remove(tmp_check)

        # 2. When data is added via show_agent_writing, must reveal split mode and show line adding
        viewer.show_agent_writing("/tmp/test_write.py", "x = 10\ny = 20\n")
        self.assertEqual(tab.view_mode, "split", "Writing code must reveal split mode so the added lines are visible!")
        self.assertTrue(viewer.get_visible())
        self.assertIn("Agent Writing", viewer.status_text)

        # 3. When data is added via show_agent_editing, must reveal split mode and show line adding
        tab.view_mode = "terminal"
        viewer.set_visible(False)
        viewer.show_agent_editing("/tmp/test_write.py", "x = 10\n", "x = 10\nx_new = 15\n")
        self.assertEqual(tab.view_mode, "split", "Editing to add data must reveal split mode!")
        self.assertTrue(viewer.get_visible())
        self.assertIn("Ln", viewer.status_text)

    def test_find_edit_position_and_code_viewer_line_accuracy(self):
        """Tests that multi-line edits and disk-applied edits resolve to the exact line number, not line 1."""
        from core.runner import find_edit_position
        sample_code = "\n".join([f"line_{i} = {i}" for i in range(1, 101)])
        # Line 50 is 'line_50 = 50'
        # Multi-line target at line 50
        target = "line_50 = 50\nline_51 = 51"
        replacement = "line_50 = 500\nline_51 = 510\nline_51_extra = 999"

        ln = find_edit_position("/fake/path.py", target, replacement, content=sample_code)
        self.assertEqual(ln, 50, "Multi-line edit must resolve to line 50, not line 1!")

        # Test when target was already replaced on disk by the tool
        modified_code = sample_code.replace(target, replacement)
        ln_mod = find_edit_position("/fake/path.py", target, replacement, content=modified_code)
        self.assertEqual(ln_mod, 50, "Replacement in content must resolve to line 50 even when target is gone!")

        try:
            import gi
            gi.require_version("Gtk", "4.0")
            from gi.repository import Gtk
        except (ImportError, ModuleNotFoundError):
            self.skipTest("PyGObject (gi) not installed in venv; available in system python")
        from ui.session_tab import SessionTab
        from ui.code_viewer import AgentCodeViewer
        from ui.terminal_renderer import TerminalRenderer

        tab = SessionTab(tab_id=2, label="Test2")
        tab.view_mode = "split"
        viewer = AgentCodeViewer(tab=tab)

        import tempfile
        with tempfile.NamedTemporaryFile("w", delete=False, suffix=".py") as tf:
            tf.write(sample_code)
            tf.flush()
            tmp_path = tf.name

        try:
            viewer.show_agent_editing(tmp_path, target, replacement)
            self.assertIn("Ln 50", viewer.status_text, "Status text must reflect Ln 50!")

            # Also verify TerminalRenderer displays Ln 50 in diff
            tb = Gtk.TextBuffer()
            TerminalRenderer.setup_tags(tb)
            TerminalRenderer.insert_code_diff(tb, None, tmp_path, target, replacement, 50)
            diff_text = tb.get_text(tb.get_start_iter(), tb.get_end_iter(), False)
            self.assertIn("Ln 50", diff_text)
            self.assertIn("50", diff_text)
        finally:
            import os
            if os.path.exists(tmp_path):
                os.remove(tmp_path)

    def test_code_viewer_append_and_add_lines_display(self):
        """Tests that appending and adding lines display with accurate line positions and diff_add tags."""
        try:
            import gi
            gi.require_version("Gtk", "4.0")
            from gi.repository import Gtk
        except (ImportError, ModuleNotFoundError):
            self.skipTest("PyGObject (gi) not installed in venv; available in system python")
        from ui.session_tab import SessionTab
        from ui.code_viewer import AgentCodeViewer
        import tempfile, os

        tab = SessionTab(tab_id=3, label="Test3")
        tab.view_mode = "terminal"
        viewer = AgentCodeViewer(tab=tab)

        # 1. Test Append to existing file
        with tempfile.NamedTemporaryFile("w", delete=False, suffix=".py") as tf:
            # File on disk already has the appended content from Antigravity write_file tool
            tf.write("line 1\nline 2\nadded line 3\n")
            tf.flush()
            tmp_file = tf.name

        try:
            # When agent appends 'added line 3\n'
            viewer.show_agent_writing(tmp_file, "added line 3\n", is_append=True)
            self.assertEqual(tab.view_mode, "split", "Appending data must switch tab to split mode!")
            self.assertTrue(viewer.get_visible())
            self.assertIn("Ln 3", viewer.status_text, "Start line must reflect Ln 3!")

            # 2. Test Editing to add lines inside file
            viewer.show_agent_editing(tmp_file, "line 2\n", "line 2\nnew line 2.5\n")
            self.assertIn("Ln 3", viewer.status_text, "Status text must reflect Ln 3 for added line!")
            self.assertTrue(viewer.get_visible())
        finally:
            if os.path.exists(tmp_file):
                os.remove(tmp_file)

    def test_markdown_rich_elements_tables_alerts_tasks(self):
        """Tests that tables, GitHub alerts, task checklists, and strikethrough are fully parsed and formatted."""
        try:
            import gi
            gi.require_version("Gtk", "4.0")
            from gi.repository import Gtk
        except (ImportError, ModuleNotFoundError):
            self.skipTest("PyGObject (gi) not installed in venv; available in system python")
        from ui.terminal_renderer import TerminalRenderer

        tb = Gtk.TextBuffer()
        TerminalRenderer.setup_tags(tb)

        md = (
            "> [!TIP]\n"
            "> Use Cloudflare Pages for instant edge deploys.\n\n"
            "- [ ] Task 1\n"
            "- [x] Task 2\n\n"
            "| Service | Cost |\n"
            "| :--- | :--- |\n"
            "| Cloudflare | $0 |\n"
            "| Render | $7 |\n\n"
            "Review ~~old approach~~ with ***priority***!\n"
        )

        TerminalRenderer.insert_formatted_reply(tb, None, md)
        text = tb.get_text(tb.get_start_iter(), tb.get_end_iter(), True)

        # Table box drawing characters and contents
        self.assertIn("┌", text)
        self.assertIn("Service", text)
        self.assertIn("Cost", text)
        self.assertIn("Cloudflare", text)
        self.assertIn("$7", text)
        self.assertIn("└", text)

        # Alert header
        self.assertIn("💡 TIP", text)
        self.assertIn("Use Cloudflare Pages", text)

        # Checklist boxes
        self.assertIn("☐", text)
        self.assertIn("Task 1", text)
        self.assertIn("☑", text)
        self.assertIn("Task 2", text)

        # Strikethrough & inline
        self.assertIn("old approach", text)
        self.assertIn("priority", text)

    def test_multi_turn_transcript_prescan_and_final_response(self):
        """Tests that pre-scanning multi-turn transcripts prevents replaying Turn 1 on Turn 2."""
        from core.runner import parse_step
        import tempfile
        import json

        with tempfile.NamedTemporaryFile("w+", encoding="utf-8", delete=False) as tf:
            t_path = tf.name
            # Turn 1
            tf.write(json.dumps({"step_index": 0, "type": "USER_INPUT", "content": "hello turn 1"}) + "\n")
            tf.write(json.dumps({"step_index": 1, "type": "PLANNER_RESPONSE", "content": "Turn 1 Done"}) + "\n")
            tf.flush()

        try:
            # 1. Pre-scan Turn 1 steps
            processed_steps = set()
            with open(t_path, "r", encoding="utf-8") as f:
                for line in f:
                    sd = json.loads(line.strip())
                    processed_steps.add(f"{sd['step_index']}_{sd['type']}")
                last_pos = f.tell()

            self.assertIn("0_USER_INPUT", processed_steps)
            self.assertIn("1_PLANNER_RESPONSE", processed_steps)

            # 2. Append Turn 2
            with open(t_path, "a", encoding="utf-8") as f:
                f.write(json.dumps({"step_index": 2, "type": "USER_INPUT", "content": "hello turn 2"}) + "\n")
                f.write(json.dumps({"step_index": 3, "type": "PLANNER_RESPONSE", "content": "Turn 2 Instant Terminal Response"}) + "\n")

            # 3. Read slice from last_pos
            new_responses = []
            with open(t_path, "r", encoding="utf-8") as f:
                f.seek(last_pos)
                for line in f:
                    sd = json.loads(line.strip())
                    parsed = parse_step(sd, processed_steps)
                    if parsed and parsed.final_response:
                        new_responses.append(parsed.final_response)

            self.assertEqual(len(new_responses), 1)
            self.assertEqual(new_responses[0], "Turn 2 Instant Terminal Response")
        finally:
            if os.path.exists(t_path):
                os.remove(t_path)

    def test_stream_replacement_into_formatted_markdown(self):
        """Tests that raw streamed text is cleanly replaced by the final formatted response block."""
        try:
            import gi
            gi.require_version("Gtk", "4.0")
            from gi.repository import Gtk
        except (ImportError, ModuleNotFoundError):
            self.skipTest("PyGObject (gi) not installed in venv; available in system python")
        from ui.terminal_renderer import TerminalRenderer

        tb = Gtk.TextBuffer()
        TerminalRenderer.setup_tags(tb)
        tb.set_text("System prompt\n")

        # Start streaming simulation
        end_iter = tb.get_end_iter()
        mark = tb.create_mark("stream_start", end_iter, True)
        TerminalRenderer.insert_response_header(tb, None)
        TerminalRenderer.insert_text(tb, None, "raw stream token 1 ", "reply_text")
        TerminalRenderer.insert_text(tb, None, "raw stream token 2", "reply_text")

        mid_text = tb.get_text(tb.get_start_iter(), tb.get_end_iter(), True)
        self.assertIn("raw stream token 1", mid_text)

        # Replace stream with formatted markdown block
        s_iter = tb.get_iter_at_mark(mark)
        e_iter = tb.get_end_iter()
        tb.delete(s_iter, e_iter)
        tb.delete_mark(mark)

        TerminalRenderer.insert_response_block(tb, None, "## Final Header\n\n- [x] Complete task")
        final_text = tb.get_text(tb.get_start_iter(), tb.get_end_iter(), True)

        self.assertNotIn("raw stream token 1", final_text)
        self.assertIn("Final Header", final_text)
        self.assertIn("Complete task", final_text)
        self.assertIn("☑", final_text)

    def test_terminal_autoscroll_attached_and_manual_scroll_tracking(self):
        """Tests that ensure_autoscroll_attached tracks user scroll and pauses/resumes autoscroll."""
        try:
            import gi
            gi.require_version("Gtk", "4.0")
            from gi.repository import Gtk
        except (ImportError, ModuleNotFoundError):
            self.skipTest("PyGObject (gi) not installed in venv; available in system python")
        from ui.terminal_renderer import TerminalRenderer

        class DummyView:
            def __init__(self, adj):
                self._adj = adj
            def get_vadjustment(self):
                return self._adj

        adj = Gtk.Adjustment()
        adj.configure(800, 0, 1000, 10, 50, 200)
        view = DummyView(adj)

        TerminalRenderer.ensure_autoscroll_attached(view)
        self.assertTrue(getattr(view, "_autoscroll_initialized", False))
        self.assertTrue(getattr(view, "_autoscroll", False))

        # User scrolls up to value=200 (distance = 1000 - 200 - 200 = 600 > 35)
        adj.set_value(200)
        self.assertFalse(getattr(view, "_autoscroll", True))

        # Non-forced scroll_to_bottom (e.g. from streaming text) must NOT override pause
        TerminalRenderer.scroll_to_bottom(view)
        self.assertFalse(getattr(view, "_autoscroll", True))
        self.assertEqual(adj.get_value(), 200.0)

        # User scrolls back to bottom (value=800, distance = 0 <= 35)
        adj.set_value(800)
        self.assertTrue(getattr(view, "_autoscroll", False))

        # Buffer growing at bottom (upper 1000 -> 1300) must keep autoscroll ON and scroll to 1100
        from gi.repository import GLib
        adj.set_upper(1300)
        ctx = GLib.MainContext.default()
        while ctx.pending():
            ctx.iteration(False)
        self.assertTrue(getattr(view, "_autoscroll", False))
        self.assertEqual(adj.get_value(), 1100.0)

        # Real Gtk.ScrolledWindow + Gtk.TextView stays pinned to exact bottom as new steps arrive,
        # and stays paused if the user scrolls up manually.
        win = Gtk.Window()
        win.set_default_size(480, 220)
        sw = Gtk.ScrolledWindow()
        real_tv = Gtk.TextView()
        real_tv.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        real_tv.set_bottom_margin(12)
        real_buf = real_tv.get_buffer()
        TerminalRenderer.setup_tags(real_buf)
        sw.set_child(real_tv)
        TerminalRenderer.ensure_autoscroll_attached(real_tv)
        win.set_child(sw)
        win.present()

        def _pump(ms: int = 40):
            loop = GLib.MainLoop()
            GLib.timeout_add(ms, lambda: (loop.quit(), False)[1])
            loop.run()

        _pump(60)
        for i in range(15):
            TerminalRenderer.insert_text(real_buf, real_tv, f"Line {i}: checking bottom autoscroll\n", "out")
        _pump(80)
        r_adj = real_tv.get_vadjustment()
        r_target = max(0.0, float(r_adj.get_upper()) - float(r_adj.get_page_size()))
        self.assertTrue(getattr(real_tv, "_autoscroll", False))
        self.assertAlmostEqual(float(r_adj.get_value()), r_target, delta=1.5)

        # User scrolls up: reading position must remain intact across new writes
        r_adj.set_value(25.0)
        _pump(40)
        self.assertFalse(getattr(real_tv, "_autoscroll", True))
        TerminalRenderer.insert_text(real_buf, real_tv, "Another new line while user reads top\n", "out")
        _pump(60)
        self.assertAlmostEqual(float(r_adj.get_value()), 25.0, delta=1.5)
        win.destroy()

        # Forced scroll_to_bottom (e.g. on new prompt) resumes autoscroll
        adj.set_value(200)
        self.assertFalse(getattr(view, "_autoscroll", True))
        TerminalRenderer.scroll_to_bottom(view, force=True)
        self.assertTrue(getattr(view, "_autoscroll", False))

    def test_scroll_to_bottom_debouncing_and_smooth_update(self):
        """Tests that scroll_to_bottom debounces multiple consecutive calls to prevent terminal jumping."""
        try:
            import gi
            gi.require_version("Gtk", "4.0")
            from gi.repository import Gtk, GLib
        except (ImportError, ModuleNotFoundError):
            self.skipTest("PyGObject (gi) not installed in venv; available in system python")
        from ui.terminal_renderer import TerminalRenderer

        class DummyView:
            def __init__(self, adj):
                self._adj = adj
            def get_vadjustment(self):
                return self._adj

        adj = Gtk.Adjustment()
        adj.configure(0, 0, 800, 10, 50, 300)
        view = DummyView(adj)

        TerminalRenderer.ensure_autoscroll_attached(view)

        # Call scroll_to_bottom repeatedly
        TerminalRenderer.scroll_to_bottom(view)
        self.assertTrue(getattr(view, "_scroll_pending", False))
        # Second call should be throttled (debounced)
        TerminalRenderer.scroll_to_bottom(view)
        self.assertTrue(getattr(view, "_scroll_pending", False))

        # Pump the GLib main loop until idle handlers execute
        ctx = GLib.MainContext.default()
        while ctx.pending():
            ctx.iteration(False)

        self.assertFalse(getattr(view, "_scroll_pending", True))
        # Target should be 800 - 300 = 500
        self.assertEqual(adj.get_value(), 500.0)

    def test_settings_dialog_collapsible_fonts_and_search_fetcher(self):
        """Tests that SettingsDialog collapses downloaded fonts by default and supports searching fetcher."""
        try:
            import gi
            gi.require_version("Gtk", "4.0")
            gi.require_version("Adw", "1")
            from gi.repository import Adw
            Adw.init()
        except (ImportError, ModuleNotFoundError):
            self.skipTest("PyGObject / Adwaita not installed in venv")

        from core.settings import settings_manager
        from ui.dialogs import SettingsDialog

        # Search backend test
        all_hits = settings_manager.search_fonts("", include_system=True)
        self.assertGreater(len(all_hits), 0)
        mono_hits = settings_manager.search_fonts("mono", include_system=True)
        self.assertTrue(any("mono" in h["family"].lower() for h in mono_hits))

        dlg = SettingsDialog()
        self.assertFalse(dlg.downloaded_expander.get_expanded())
        self.assertFalse(dlg.import_expander.get_expanded())

        # Typing into search entry auto-expands downloaded fonts & filters
        dlg.font_search_entry.set_text("Fira")
        self.assertTrue(dlg.downloaded_expander.get_expanded())

        # Clearing search collapses it back
        dlg.font_search_entry.set_text("")
        self.assertFalse(dlg.downloaded_expander.get_expanded())

    def test_model_selector_search_and_delete_keeps_dialog_open(self):
        """Tests ModelSelectorDialog search filter and in-place group rebuild on delete."""
        try:
            import gi
            gi.require_version("Gtk", "4.0")
            gi.require_version("Adw", "1")
            from gi.repository import Adw
            Adw.init()
        except (ImportError, ModuleNotFoundError):
            self.skipTest("PyGObject / Adwaita not installed in venv")

        from core.custom_models import custom_models_manager
        from ui.dialogs import ModelSelectorDialog
        from unittest.mock import patch

        ok, _, entry = custom_models_manager.add_custom_model(
            name="Searchable Test Model",
            model_name="searchable-v1",
            provider="custom",
            api_key="sk-test",
        )
        self.assertTrue(ok)
        try:
            dlg = ModelSelectorDialog(current_model_id=entry["id"])
            dlg._search_entry.set_text("searchable")
            self.assertEqual(len(dlg._groups), 2)  # Connected API Models + Connect External APIs
            # Delete handler should rebuild groups rather than closing dialog
            with patch.object(dlg, "close") as mock_close:
                dlg._create_delete_handler(entry["id"], entry["name"])(None)
                mock_close.assert_not_called()
        finally:
            custom_models_manager.remove_custom_model(entry["id"])

    def test_new_tab_has_no_fake_conversation_id_and_recovers_missing_conv(self):
        """New tabs must start with conversation_id=None and retry fresh if a conv is not found."""
        try:
            import gi
            gi.require_version("Gtk", "4.0")
            gi.require_version("Adw", "1")
            from gi.repository import Adw, GLib, Gtk
            Adw.init()
        except (ImportError, ModuleNotFoundError):
            self.skipTest("PyGObject / Adwaita not installed in venv")

        import io
        from types import SimpleNamespace
        from unittest.mock import patch
        import gnome_assistant
        from ui.session_tab import SessionTab

        # 1. Verify _add_session_tab leaves tab.conversation_id as None
        dummy_win = SimpleNamespace(
            _tab_counter=0,
            tabs=[],
            _active_tab_id=1,
            _active_tab=None,
            tabs_bar_box=Gtk.Box(),
            terminal_stack=Gtk.Stack(),
            code_viewer_stack=Gtk.Stack(),
            engine=SimpleNamespace(
                cwd="/tmp",
                execution_mode="auto",
                model_name="Test Model",
                model_id="gemini-4-hydrogen-high",
                active_conversation_id="stale-conv-from-prior-session",
                get_mode_flags=lambda: ["--mode", "auto"],
                save_state=lambda: None,
                record_conversation_session=lambda cid, p: None,
            ),
            input_dock=SimpleNamespace(set_busy=lambda *a, **k: None, set_mode_info=lambda *a: None),
            workspace_layout=None,
            code_viewer_pane=None,
            _sync_tab_bar_visibility=lambda: None,
            _sync_code_viewer_header=lambda: None,
            _reveal_code_area=lambda tab: None,
            _on_attach_current_file=lambda: None,
            _on_close_code_viewer=lambda: None,
            _close_session_tab=lambda tid: None,
        )
        def _switch(tid):
            dummy_win._active_tab = next((t for t in dummy_win.tabs if t.tab_id == tid), None)
            return gnome_assistant.SystemAssistantWindow._switch_session_tab(dummy_win, tid)

        dummy_win._switch_session_tab = _switch
        tab = gnome_assistant.SystemAssistantWindow._add_session_tab(dummy_win, label="Session 1")
        self.assertIsNone(tab.conversation_id)
        self.assertIsNone(dummy_win.engine.active_conversation_id)

        # Verify tab close button is NOT nested inside another Gtk.Button and closes newly created sessions
        dummy_win._sync_tab_bar_visibility = lambda: gnome_assistant.SystemAssistantWindow._sync_tab_bar_visibility(dummy_win)
        dummy_win._close_session_tab = lambda tid: gnome_assistant.SystemAssistantWindow._close_session_tab(dummy_win, tid)
        tab2 = gnome_assistant.SystemAssistantWindow._add_session_tab(dummy_win, label="Session 2")
        self.assertEqual(len(dummy_win.tabs), 2)
        self.assertTrue(dummy_win.tabs_bar_box.get_visible())
        self.assertIsNotNone(tab.close_btn)
        self.assertIsNotNone(tab2.close_btn)
        self.assertTrue(tab.close_btn.get_visible())
        self.assertTrue(tab2.close_btn.get_visible())
        # Ensure close_btn has no ancestor Gtk.Button
        anc = tab2.close_btn.get_parent()
        while anc is not None:
            self.assertNotIsInstance(anc, Gtk.Button)
            anc = anc.get_parent()

        # Clicking close button on Session 2 closes it and hides single-tab bar
        tab2.close_btn.emit("clicked")
        self.assertEqual(len(dummy_win.tabs), 1)
        self.assertEqual(dummy_win.tabs[0].tab_id, tab.tab_id)
        self.assertFalse(dummy_win.tabs_bar_box.get_visible())

        # 2. Verify _run_agy_in_terminal ignores stale engine.active_conversation_id
        #    and retries once without --conversation when a stored conv_id is not found.
        launched_cmds = []

        class FakeProc:
            def __init__(self, stdout_lines, stderr_lines, returncode):
                self.stdout = io.StringIO("\n".join(stdout_lines) + ("\n" if stdout_lines else ""))
                self.stderr = io.StringIO("\n".join(stderr_lines) + ("\n" if stderr_lines else ""))
                self.stdin = io.StringIO()
                self.returncode = returncode

            def poll(self):
                return self.returncode

        import subprocess as _subproc
        real_popen = _subproc.Popen

        def fake_popen(cmd, **kwargs):
            if "-p" not in cmd:
                return real_popen(cmd, **kwargs)
            launched_cmds.append(list(cmd))
            if "--conversation" in cmd:
                return FakeProc([], ['conversation "355d03c3-1a75-4d98-bced-9e6bf4258b5c" not found'], 1)
            return FakeProc(
                [
                    '{"event":"init","conversation_id":"real-conv-123"}',
                    '{"event":"result","result":{"response":"ok"}}',
                ],
                [],
                0,
            )

        tab.conversation_id = "355d03c3-1a75-4d98-bced-9e6bf4258b5c"
        dummy_win.engine.active_conversation_id = "355d03c3-1a75-4d98-bced-9e6bf4258b5c"
        dummy_win.account_manager = None
        dummy_win.explorer = None
        dummy_win.sidebar = SimpleNamespace(refresh_sessions=lambda: None)
        dummy_win.telegram = SimpleNamespace(auto_sync=False)
        dummy_win._clear_active_instruction = lambda: None
        dummy_win._finish_sync_task = lambda *a, **k: None
        dummy_win._run_agy_in_terminal = lambda *a, **k: gnome_assistant.SystemAssistantWindow._run_agy_in_terminal(dummy_win, *a, **k)

        with patch("gnome_assistant.subprocess.Popen", side_effect=fake_popen):
            dummy_win._run_agy_in_terminal("hello", "hello", tab=tab, synced_tg=False)
            deadline = __import__("time").time() + 5.0
            ctx = GLib.MainContext.default()
            while __import__("time").time() < deadline:
                while ctx.pending():
                    ctx.iteration(False)
                if len(launched_cmds) >= 2 and not tab.is_busy:
                    break
                __import__("time").sleep(0.05)

        self.assertEqual(len(launched_cmds), 2)
        self.assertIn("--conversation", launched_cmds[0])
        self.assertNotIn("--conversation", launched_cmds[1])
        self.assertEqual(tab.conversation_id, "real-conv-123")

    def test_engine_conversation_resolution_filtering_and_cli_routing(self):
        """Tests conversation_exists, prefix resolution, stale filtering, title preservation, and agy CLI routing."""
        import json
        from unittest.mock import patch
        from core.engine import InstructionEngine
        import core.engine as engine_mod

        with tempfile.TemporaryDirectory() as tmp:
            conv_dir = os.path.join(tmp, "conversations")
            os.makedirs(conv_dir)
            valid_id = "abcd1234-1111-2222-3333-444455556666"
            deleted_id = "deadbeef-0000-0000-0000-000000000000"
            open(os.path.join(conv_dir, f"{valid_id}.db"), "w").close()

            sessions_file = Path(tmp) / "sessions.json"
            sessions_file.write_text(json.dumps([
                {"id": valid_id, "prompt": "Initial task title", "mtime": 100.0, "time_str": "1m ago", "full_prompt": "Initial task title", "cwd": tmp},
                {"id": deleted_id, "prompt": "Deleted session", "mtime": 200.0, "time_str": "Just now", "full_prompt": "Deleted session", "cwd": tmp},
            ]))

            orig_sessions_file = engine_mod.SAVED_SESSIONS_FILE
            engine_mod.SAVED_SESSIONS_FILE = sessions_file
            try:
                with patch("core.engine.refresh_builtin_models_from_agy", return_value=[]):
                    eng = InstructionEngine()
                eng.cwd = tmp

                with patch.object(InstructionEngine, "_conversations_dir", return_value=conv_dir):
                    self.assertTrue(eng.conversation_exists(valid_id))
                    self.assertFalse(eng.conversation_exists(deleted_id))
                    self.assertEqual(eng.resolve_conversation_id("abcd1234"), valid_id)
                    self.assertIsNone(eng.resolve_conversation_id("deadbeef"))

                    saved = eng.get_saved_conversations(limit=10)
                    saved_ids = [s["id"] for s in saved]
                    self.assertIn(valid_id, saved_ids)
                    self.assertNotIn(deleted_id, saved_ids)

                    # Follow-up prompt should preserve the original session title
                    eng.record_conversation_session(valid_id, "ok thanks")
                    updated = eng.get_saved_conversations(limit=10)
                    matched = next(s for s in updated if s["id"] == valid_id)
                    self.assertEqual(matched["prompt"], "Initial task title")

                label, cmd, _ = eng.resolve_instruction("agy conversations list")
                self.assertEqual(label, "Antigravity CLI")
                self.assertEqual(cmd, "agy conversations list")
            finally:
                engine_mod.SAVED_SESSIONS_FILE = orig_sessions_file

    def test_resume_conversation_resolves_prefix_and_rejects_missing(self):
        """_resume_conversation_session resolves short prefixes, switches cwd across dirs, and rejects missing IDs."""
        try:
            import gi
            gi.require_version("Gtk", "4.0")
            gi.require_version("Adw", "1")
            from gi.repository import Adw, Gtk
            Adw.init()
        except (ImportError, ModuleNotFoundError):
            self.skipTest("PyGObject / Adwaita not installed in venv")

        from types import SimpleNamespace
        from unittest.mock import patch
        import gnome_assistant

        with tempfile.TemporaryDirectory() as tmp_a, tempfile.TemporaryDirectory() as tmp_b:
            full_id = "cafe1234-aaaa-bbbb-cccc-ddddeeeeffff"
            conv_dir = os.path.join(tmp_a, "conversations")
            os.makedirs(conv_dir)
            open(os.path.join(conv_dir, f"{full_id}.db"), "w").close()

            eng = gnome_assistant.InstructionEngine.__new__(gnome_assistant.InstructionEngine)
            eng.cwd = tmp_a
            eng.previous_cwd = tmp_a
            eng.execution_mode = "auto"
            eng.model_name = "Test"
            eng.active_conversation_id = None
            eng.recent_sessions = [
                {"id": full_id, "prompt": "Session in B", "mtime": 100.0, "time_str": "Just now", "full_prompt": "Session in B", "cwd": tmp_b}
            ]
            eng.set_cwd = lambda target: setattr(eng, "cwd", target)

            tab = gnome_assistant.SessionTab(tab_id=1, label="Session 1")
            tab.term_buffer = Gtk.TextBuffer()
            tab.term_view = None
            tab.scroll_to_bottom = lambda: None

            win = SimpleNamespace(
                _active_tab=tab,
                tabs=[tab],
                engine=eng,
                sidebar=SimpleNamespace(
                    refresh_sessions=lambda: None,
                    update_runtime_state=lambda *a: None,
                ),
                explorer=None,
                _find_transcript_path=lambda cid: None,
            )

            with patch.object(gnome_assistant.InstructionEngine, "_conversations_dir", return_value=conv_dir):
                # 1. Missing ID should fail and keep tab.conversation_id as None
                ok_bad = gnome_assistant.SystemAssistantWindow._resume_conversation_session(win, "00000000", "")
                self.assertFalse(ok_bad)
                self.assertIsNone(tab.conversation_id)

                # 2. Short prefix should resolve to full UUID and switch cwd across directories
                ok_good = gnome_assistant.SystemAssistantWindow._resume_conversation_session(win, "cafe1234", "")
                self.assertTrue(ok_good)
                self.assertEqual(tab.conversation_id, full_id)
                self.assertEqual(eng.active_conversation_id, full_id)
                self.assertEqual(eng.cwd, tmp_b)

    def test_workspace_2d_layouts_top_bottom_and_drag(self):
        """Tests 2D top/bottom/left/right dragging, full-width vs single-width arrangements, and paned collapsing."""
        try:
            import gi
            gi.require_version("Gtk", "4.0")
            from gi.repository import Gtk
        except (ImportError, ModuleNotFoundError):
            self.skipTest("PyGObject (gi) not installed")

        import copy
        from core.settings import settings_manager
        from ui.workspace_layout import WorkspaceLayoutManager, detect_preset_id, flatten_tree_leaves

        orig_ws = copy.deepcopy(settings_manager.get_workspace_layout())
        try:
            mgr = WorkspaceLayoutManager()
            p1 = mgr.register_section("explorer", "File Explorer", "folder-symbolic", Gtk.Box())
            p2 = mgr.register_section("terminal", "Terminal", "utilities-terminal-symbolic", Gtk.Box())
            p3 = mgr.register_section("code_viewer", "File View", "text-x-generic-symbolic", Gtk.Box())

            # 1. Start in 3-column horizontal mode
            mgr.apply_preset("columns", ["explorer", "terminal", "code_viewer"])
            self.assertEqual(mgr.get_current_preset_id(), "columns")
            self.assertEqual(mgr.paned_outer.get_orientation(), Gtk.Orientation.HORIZONTAL)
            self.assertEqual(mgr.paned_inner.get_orientation(), Gtk.Orientation.HORIZONTAL)

            # 2. Drag File View onto bottom of Terminal -> Left full + Right stacked (bottom single width)
            moved = mgr.drop_section("code_viewer", "terminal", "bottom")
            self.assertTrue(moved)
            self.assertEqual(mgr.get_current_preset_id(), "left_full_right_stack")
            self.assertEqual(mgr.order, ["explorer", "terminal", "code_viewer"])
            self.assertEqual(mgr.paned_outer.get_orientation(), Gtk.Orientation.HORIZONTAL)
            self.assertEqual(mgr.paned_outer.get_start_child(), p1)
            self.assertEqual(mgr.paned_outer.get_end_child(), mgr.paned_inner)
            self.assertEqual(mgr.paned_inner.get_orientation(), Gtk.Orientation.VERTICAL)
            self.assertEqual(mgr.paned_inner.get_start_child(), p2)
            self.assertEqual(mgr.paned_inner.get_end_child(), p3)

            # 3. Drag File View to outer root bottom -> 2 Top side-by-side + 1 Bottom full width
            moved = mgr.drop_section("code_viewer", "code_viewer", "root_bottom")
            self.assertTrue(moved)
            self.assertEqual(mgr.get_current_preset_id(), "top_two_bottom_one")
            self.assertEqual(mgr.paned_outer.get_orientation(), Gtk.Orientation.VERTICAL)
            self.assertEqual(mgr.paned_outer.get_start_child(), mgr.paned_inner)
            self.assertEqual(mgr.paned_outer.get_end_child(), p3)
            self.assertEqual(mgr.paned_inner.get_orientation(), Gtk.Orientation.HORIZONTAL)
            self.assertEqual(mgr.paned_inner.get_start_child(), p1)
            self.assertEqual(mgr.paned_inner.get_end_child(), p2)

            # 4. Visibility collapsing when paned_inner is start_child
            mgr.set_section_visible("terminal", False)
            self.assertTrue(mgr.paned_inner.get_visible())
            self.assertTrue(mgr.paned_outer.get_visible())
            mgr.set_section_visible("explorer", False)
            self.assertFalse(mgr.paned_inner.get_visible())
            self.assertTrue(mgr.paned_outer.get_visible())
            mgr.set_section_visible("explorer", True)
            mgr.set_section_visible("terminal", True)
            self.assertTrue(mgr.paned_inner.get_visible())

            # 5. Other 2D presets: 1 Top + 2 Bottom, Left Stacked + Right Full, 3 Rows
            mgr.apply_preset("top_one_bottom_two", ["terminal", "explorer", "code_viewer"])
            self.assertEqual(mgr.get_current_preset_id(), "top_one_bottom_two")
            self.assertEqual(mgr.paned_outer.get_orientation(), Gtk.Orientation.VERTICAL)
            self.assertEqual(mgr.paned_outer.get_start_child(), p2)
            self.assertEqual(mgr.paned_inner.get_orientation(), Gtk.Orientation.HORIZONTAL)
            self.assertEqual(mgr.paned_inner.get_start_child(), p1)
            self.assertEqual(mgr.paned_inner.get_end_child(), p3)

            mgr.apply_preset("left_stack_right_full", ["explorer", "code_viewer", "terminal"])
            self.assertEqual(mgr.get_current_preset_id(), "left_stack_right_full")
            self.assertEqual(mgr.paned_outer.get_orientation(), Gtk.Orientation.HORIZONTAL)
            self.assertEqual(mgr.paned_outer.get_start_child(), mgr.paned_inner)
            self.assertEqual(mgr.paned_outer.get_end_child(), p2)
            self.assertEqual(mgr.paned_inner.get_orientation(), Gtk.Orientation.VERTICAL)

            mgr.apply_preset("rows", ["explorer", "terminal", "code_viewer"])
            self.assertEqual(mgr.get_current_preset_id(), "rows")
            self.assertEqual(mgr.paned_outer.get_orientation(), Gtk.Orientation.VERTICAL)
            self.assertEqual(mgr.paned_inner.get_orientation(), Gtk.Orientation.VERTICAL)
            self.assertEqual(flatten_tree_leaves(mgr.layout_tree), ["explorer", "terminal", "code_viewer"])

            # 6. Drag Terminal onto Top of Explorer + 2D drop zone classifier on realized window
            moved = mgr.drop_section("terminal", "explorer", "top")
            self.assertTrue(moved)
            self.assertEqual(mgr.order[0], "terminal")
            self.assertEqual(detect_preset_id(mgr.layout_tree), mgr.get_current_preset_id())

            from gi.repository import GLib
            mgr.apply_preset("columns", ["explorer", "terminal", "code_viewer"])
            win = Gtk.Window()
            win.set_default_size(1000, 700)
            win.set_child(mgr.widget)
            win.present()
            try:
                def _pump(ms: int = 35):
                    loop = GLib.MainLoop()
                    GLib.timeout_add(ms, lambda: (loop.quit(), False)[1])
                    loop.run()

                for _ in range(15):
                    _pump(25)
                    if p2.get_width() > 50 and p2.get_height() > 100:
                        break

                pw = max(1.0, float(p2.get_width()))
                ph = max(1.0, float(p2.get_height()))
                # Interior edges away from outer window frame trigger interior 2D splits
                pos_top, hint_top, _ = mgr.classify_drop(p2, pw * 0.5, min(70.0, ph * 0.25), src_id="code_viewer")
                self.assertEqual(pos_top, "top")
                self.assertIn("Top of", hint_top)
                pos_right, _, _ = mgr.classify_drop(p2, pw * 0.9, ph * 0.5, src_id="code_viewer")
                self.assertEqual(pos_right, "right")
                # Outer window bottom edge triggers full-width root_bottom
                pos_root_bot, hint_root_bot, _ = mgr.classify_drop(p2, pw * 0.5, ph - 6.0, src_id="code_viewer")
                self.assertEqual(pos_root_bot, "root_bottom")
                self.assertIn("Full Width", hint_root_bot)
            finally:
                win.destroy()
        finally:
            settings_manager.save_workspace_layout(
                orig_ws.get("section_order", ["explorer", "terminal", "code_viewer"]),
                orig_ws.get("paned_pos_0", 260),
                orig_ws.get("paned_pos_1", 600),
                layout_tree=orig_ws.get("layout_tree"),
                ratio_0=orig_ws.get("paned_ratio_0", 0.24),
                ratio_1=orig_ws.get("paned_ratio_1", 0.55),
            )

    def test_workspace_layout_popover_and_settings_dialog_2d(self):
        """Tests create_workspace_layout_popover callbacks, SettingsDialog 2D shape saving, and window helpers."""
        try:
            import gi
            gi.require_version("Gtk", "4.0")
            gi.require_version("Adw", "1")
            from gi.repository import Adw, Gtk
            Adw.init()
        except (ImportError, ModuleNotFoundError):
            self.skipTest("PyGObject / Adwaita not installed in venv")

        import copy
        from types import SimpleNamespace
        from core.settings import settings_manager
        from ui.dialogs import SettingsDialog
        from ui.popovers import create_workspace_layout_popover
        from ui.workspace_layout import WorkspaceLayoutManager, detect_preset_id
        import gnome_assistant

        orig_ws = copy.deepcopy(settings_manager.get_workspace_layout())
        try:
            anchor = Gtk.Button()
            applied = []
            toggled = []
            pop = create_workspace_layout_popover(
                parent_btn=anchor,
                current_preset="columns",
                current_order=["explorer", "terminal", "code_viewer"],
                visible_sections={"explorer": True, "terminal": True, "code_viewer": True},
                on_apply_preset=lambda pid, ord_list, show_all: applied.append((pid, ord_list, show_all)),
                on_toggle_section=lambda sid, vis: toggled.append((sid, vis)),
            )
            self.assertIsInstance(pop, Gtk.Popover)

            # Activate 2 Top + 1 Bottom preset row inside the popover
            def _find_rows(widget):
                out = []
                if isinstance(widget, Adw.ActionRow):
                    out.append(widget)
                child = widget.get_first_child() if hasattr(widget, "get_first_child") else None
                while child is not None:
                    out.extend(_find_rows(child))
                    child = child.get_next_sibling()
                return out

            rows = _find_rows(pop.get_child())
            target_row = next(r for r in rows if "2 Top + 1 Bottom" in r.get_title())
            target_row.emit("activated")
            self.assertEqual(len(applied), 1)
            self.assertEqual(applied[0][0], "top_two_bottom_one")
            self.assertTrue(applied[0][2])
            if pop.get_parent() is not None:
                pop.unparent()

            # Test SettingsDialog 2D shape + slot order callback (ensure starting shape != index 1)
            from ui.workspace_layout import build_tree_from_preset
            settings_manager.save_workspace_layout(
                ["explorer", "terminal", "code_viewer"],
                layout_tree=build_tree_from_preset("columns", ["explorer", "terminal", "code_viewer"]),
            )
            cb_orders = []
            dlg = SettingsDialog(on_reset_layout_cb=lambda o: cb_orders.append(list(o)))
            self.assertTrue(hasattr(dlg, "ws_shape_combo"))
            self.assertTrue(hasattr(dlg, "ws_order_combo"))
            # Select top_two_bottom_one (index 1 in LAYOUT_PRESETS)
            dlg.ws_shape_combo.set_selected(1)
            saved_ws = settings_manager.get_workspace_layout()
            self.assertEqual(detect_preset_id(saved_ws.get("layout_tree")), "top_two_bottom_one")
            self.assertEqual(len(cb_orders), 1)

            # Verify SystemAssistantWindow._on_workspace_layout_changed syncs layout_tree from settings
            mgr = WorkspaceLayoutManager()
            mgr.register_section("explorer", "File Explorer", "folder-symbolic", Gtk.Box())
            mgr.register_section("terminal", "Terminal", "utilities-terminal-symbolic", Gtk.Box())
            mgr.register_section("code_viewer", "File View", "text-x-generic-symbolic", Gtk.Box())
            dummy_win = SimpleNamespace(workspace_layout=mgr)
            gnome_assistant.SystemAssistantWindow._on_workspace_layout_changed(dummy_win, cb_orders[0])
            self.assertEqual(mgr.get_current_preset_id(), "top_two_bottom_one")
            self.assertEqual(mgr.paned_outer.get_orientation(), Gtk.Orientation.VERTICAL)
        finally:
            settings_manager.save_workspace_layout(
                orig_ws.get("section_order", ["explorer", "terminal", "code_viewer"]),
                orig_ws.get("paned_pos_0", 260),
                orig_ws.get("paned_pos_1", 600),
                layout_tree=orig_ws.get("layout_tree"),
                ratio_0=orig_ws.get("paned_ratio_0", 0.24),
                ratio_1=orig_ws.get("paned_ratio_1", 0.55),
            )

    def test_workspace_header_gesture_drag_over_textview_and_2d_drop(self):
        """Tests unified GestureDrag dragging across TextView/SourceView/InputDock, ghost pill, preview, and Escape cancel."""
        try:
            import gi
            gi.require_version("Gtk", "4.0")
            from gi.repository import GLib, Gtk
        except (ImportError, ModuleNotFoundError):
            self.skipTest("PyGObject (gi) not installed")

        import copy
        from core.settings import settings_manager
        from ui.code_viewer import AgentCodeViewer
        from ui.input_dock import InputDock
        from ui.workspace_layout import WorkspaceLayoutManager

        orig_ws = copy.deepcopy(settings_manager.get_workspace_layout())
        try:
            mgr = WorkspaceLayoutManager()
            p_exp = mgr.register_section("explorer", "File Explorer", "folder-symbolic", Gtk.Box())

            tbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            tv = Gtk.TextView()
            tv.set_editable(False)
            tv.set_vexpand(True)
            tbox.append(tv)
            dock = InputDock(lambda _t: None, lambda: None, lambda _b: None)
            tbox.append(dock)
            p_term = mgr.register_section("terminal", "Terminal", "utilities-terminal-symbolic", tbox)

            cv = AgentCodeViewer()
            p_code = mgr.register_section("code_viewer", "File View", "text-x-generic-symbolic", cv)

            btn = Gtk.Button(icon_name="view-grid-symbolic")
            p_exp.add_custom_action(btn)

            # Header should use GestureDrag without conflicting DragSource / DropTarget
            for pane in (p_exp, p_term, p_code):
                self.assertFalse(hasattr(pane, "drag_source"))
                self.assertFalse(hasattr(pane, "drop_target"))
                self.assertTrue(hasattr(pane, "gesture_drag"))
                self.assertTrue(pane.header.has_css_class("section-drag-header-compact"))
                self.assertFalse(pane.header.get_hexpand())
                self.assertEqual(pane.header.get_halign(), Gtk.Align.CENTER)

            mgr.apply_preset("columns", ["explorer", "terminal", "code_viewer"])

            win = Gtk.Window()
            win.set_default_size(1100, 700)
            win.set_child(mgr.widget)
            win.present()
            try:
                def _pump(ms: int = 25):
                    loop = GLib.MainLoop()
                    GLib.timeout_add(ms, lambda: (loop.quit(), False)[1])
                    loop.run()

                for _ in range(15):
                    _pump(25)
                    if p_term.get_width() > 100 and p_code.get_width() > 100:
                        break

                # Reveal explorer header bar before testing button vs grip hit-testing
                p_exp.set_header_expanded(True, pinned=True, animate=False)
                for _ in range(15):
                    _pump(20)
                    if p_exp.header.get_width() > 0 and p_exp.header.get_height() > 0:
                        break

                # Clicking an action button on the header must NOT start dragging
                _, btn_b = btn.compute_bounds(p_exp.header)
                self.assertTrue(
                    p_exp._is_hit_on_button(
                        p_exp.header,
                        btn_b.origin.x + btn_b.size.width / 2.0,
                        btn_b.origin.y + btn_b.size.height / 2.0,
                    )
                )
                _, grip_b = p_exp.grip.compute_bounds(p_exp.header)
                self.assertFalse(
                    p_exp._is_hit_on_button(
                        p_exp.header,
                        grip_b.origin.x + grip_b.size.width / 2.0,
                        grip_b.origin.y + grip_b.size.height / 2.0,
                    )
                )

                # Header pill height (y=20) on a top pane should select interior 'top', not 'root_top'
                z_hdr, _, _ = mgr.classify_drop(p_term, p_term.get_width() * 0.5, 20.0, src_id="explorer")
                self.assertEqual(z_hdr, "top")
                z_bezel, _, _ = mgr.classify_drop(p_term, p_term.get_width() * 0.5, 6.0, src_id="explorer")
                self.assertEqual(z_bezel, "root_top")

                # Simulate dragging Explorer over File View (GtkSource.View) bottom half
                _, code_b = p_code.compute_bounds(mgr.overlay)
                drop_x = code_b.origin.x + code_b.size.width * 0.5
                drop_y = code_b.origin.y + code_b.size.height - 45.0

                mgr.set_active_drag_source("explorer")
                mgr.update_drag_hover(p_exp, drop_x, drop_y)
                _pump(20)
                self.assertTrue(mgr.drag_ghost_box.get_visible())
                self.assertTrue(mgr.drop_preview_box.get_visible())
                self.assertTrue(p_code.has_css_class("drop-indicator-bottom"))
                self.assertFalse(p_term.has_css_class("drop-indicator-bottom"))

                # Escape cancels active drag without modifying layout
                mgr.cancel_active_drag()
                self.assertIsNone(mgr.active_drag_source)
                self.assertFalse(mgr.drop_preview_box.get_visible())
                self.assertFalse(mgr.drag_ghost_box.get_visible())
                self.assertEqual(mgr.get_current_preset_id(), "columns")

                # Dragging Explorer onto bottom of Terminal (Gtk.TextView + InputDock) commits 2D drop
                _, term_b = p_term.compute_bounds(mgr.overlay)
                t_drop_x = term_b.origin.x + term_b.size.width * 0.5
                t_drop_y = term_b.origin.y + term_b.size.height - 45.0
                mgr.update_drag_hover(p_exp, t_drop_x, t_drop_y)
                self.assertTrue(p_term.has_css_class("drop-indicator-bottom"))
                committed = mgr.finish_drag_drop(p_exp, t_drop_x, t_drop_y)
                mgr.clear_all_drop_indicators()
                self.assertTrue(committed)
                self.assertEqual(dock.get_text(), "")
                self.assertEqual(mgr.get_current_preset_id(), "left_stack_right_full")
                self.assertEqual(mgr.paned_outer.get_orientation(), Gtk.Orientation.HORIZONTAL)
                self.assertEqual(mgr.paned_inner.get_orientation(), Gtk.Orientation.VERTICAL)
                self.assertEqual(mgr.paned_inner.get_start_child(), p_term)
                self.assertEqual(mgr.paned_inner.get_end_child(), p_exp)

                # Dragging Terminal to outer top edge (< 0 clamped) docks full-width top
                mgr.update_drag_hover(p_term, term_b.origin.x + 120.0, -15.0)
                self.assertEqual(mgr.drop_preview_label.get_text(), "Top · Full Width")
                committed_top = mgr.finish_drag_drop(p_term, term_b.origin.x + 120.0, -15.0)
                mgr.clear_all_drop_indicators()
                self.assertTrue(committed_top)
                self.assertEqual(mgr.get_current_preset_id(), "top_one_bottom_two")
                self.assertEqual(mgr.paned_outer.get_start_child(), p_term)

                # Re-dragging already full-width top Terminal to outer top edge is a no-op
                self.assertFalse(mgr.would_drop_change_layout("terminal", "terminal", "root_top"))
                mgr.update_drag_hover(p_term, 300.0, 2.0)
                self.assertFalse(mgr.drop_preview_box.get_visible())
                mgr.clear_all_drop_indicators()
            finally:
                if mgr._save_timer_id:
                    GLib.source_remove(mgr._save_timer_id)
                    mgr._save_timer_id = None
                win.destroy()
        finally:
            settings_manager.save_workspace_layout(
                orig_ws.get("section_order", ["explorer", "terminal", "code_viewer"]),
                orig_ws.get("paned_pos_0", 260),
                orig_ws.get("paned_pos_1", 600),
                layout_tree=orig_ws.get("layout_tree"),
                ratio_0=orig_ws.get("paned_ratio_0", 0.24),
                ratio_1=orig_ws.get("paned_ratio_1", 0.55),
            )

    def test_collapsible_agent_activity_history(self):
        try:
            import gi
            gi.require_version("Gtk", "4.0")
            from gi.repository import Gtk
        except (ImportError, ModuleNotFoundError):
            self.skipTest("PyGObject (gi) not installed")
        from ui.terminal_renderer import TerminalRenderer

        tb = Gtk.TextBuffer()
        tv = Gtk.TextView.new_with_buffer(tb)
        TerminalRenderer.setup_tags(tb)

        sec = TerminalRenderer.begin_activity_section(
            tb, tv, title="Agent · Test Model", collapsed=True
        )
        TerminalRenderer.append_activity_detail(
            sec, tb, tv,
            lambda: TerminalRenderer.insert_thinking_block(tb, tv, "Inspecting files line by line"),
        )
        TerminalRenderer.append_activity_detail(
            sec, tb, tv,
            lambda: TerminalRenderer.insert_tool_line(tb, tv, "Check File: app.py (Ln 1)"),
        )
        TerminalRenderer.insert_response_block(tb, tv, "Final answer stays visible.")

        # Default collapsed: clean summary without Show/Hide clutter + decorated final output
        vis_default = tb.get_text(tb.get_start_iter(), tb.get_end_iter(), False)
        self.assertNotIn("Show details", vis_default)
        self.assertNotIn("Hide details", vis_default)
        self.assertNotIn("Inspecting files line by line", vis_default)
        self.assertNotIn("Check File: app.py (Ln 1)", vis_default)
        self.assertIn("✦ Agent Response", vis_default)
        self.assertIn("Final answer stays visible.", vis_default)

        # Expand programmatically: details appear without Show/Hide clutter
        TerminalRenderer.set_activity_collapsed(sec, False)
        vis_open = tb.get_text(tb.get_start_iter(), tb.get_end_iter(), False)
        self.assertNotIn("Hide details", vis_open)
        self.assertNotIn("End of 2 steps", vis_open)
        self.assertIn("Inspecting files line by line", vis_open)
        self.assertIn("Check File: app.py (Ln 1)", vis_open)
        self.assertIn("Final answer stays visible.", vis_open)

        # Collapse programmatically: hides all details, keeps summary header & final answer
        TerminalRenderer.set_activity_collapsed(sec, True)
        vis_collapsed = tb.get_text(tb.get_start_iter(), tb.get_end_iter(), False)
        self.assertNotIn("Show details", vis_collapsed)
        self.assertNotIn("Inspecting files line by line", vis_collapsed)
        self.assertNotIn("Check File: app.py (Ln 1)", vis_collapsed)
        self.assertIn("Final answer stays visible.", vis_collapsed)

        # Appending new step while collapsed keeps details hidden
        TerminalRenderer.append_activity_detail(
            sec, tb, tv,
            lambda: TerminalRenderer.insert_tool_line(tb, tv, "Run: $ pytest -q"),
        )
        vis_still_collapsed = tb.get_text(tb.get_start_iter(), tb.get_end_iter(), False)
        self.assertIn("3 steps", vis_still_collapsed)
        self.assertNotIn("Run: $ pytest -q", vis_still_collapsed)

        # Expand again: all details (including new step) become visible
        TerminalRenderer.toggle_activity_section(sec)
        TerminalRenderer.finish_activity_section(sec, elapsed=1.5)
        vis_reopened = tb.get_text(tb.get_start_iter(), tb.get_end_iter(), False)
        self.assertIn("1.5s", vis_reopened)
        self.assertIn("Inspecting files line by line", vis_reopened)
        self.assertIn("Check File: app.py (Ln 1)", vis_reopened)
        self.assertIn("Run: $ pytest -q", vis_reopened)

        # Restored transcript renders clean 1-line summaries (no Show/Hide) + decorated final output
        tb_restored = Gtk.TextBuffer()
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as tf:
            tf.write('{"type": "USER_INPUT", "content": "<USER_REQUEST>check app</USER_REQUEST>"}\n')
            tf.write(
                '{"type": "PLANNER_RESPONSE", "thinking": "hidden thought", '
                '"tool_calls": ['
                '{"name": "read_file", "args": {"Path": "app.py", "StartLine": 1}},'
                '{"name": "read_file", "args": {"Path": "css.py", "StartLine": 5}},'
                '{"name": "run_command", "args": {"CommandLine": "pytest -q"}}'
                ']}\n'
            )
            tf.write('{"type": "GENERIC", "content": "12 passed in 0.4s"}\n')
            tf.write('{"type": "PLANNER_RESPONSE", "content": "## Summary\\n\\n- First item\\n- Second item"}\n')
            tpath = tf.name
        try:
            TerminalRenderer.render_transcript(tb_restored, None, tpath, "conv-collapsed-1", "check app")
            vis_restored = tb_restored.get_text(tb_restored.get_start_iter(), tb_restored.get_end_iter(), False)
            self.assertIn("✦ Agent Response", vis_restored)
            self.assertIn("Summary", vis_restored)
            self.assertNotIn("## Summary", vis_restored)
            self.assertIn("• First item", vis_restored)
            self.assertIn("Thought", vis_restored)
            self.assertIn("Explored 2 files (app.py, css.py)", vis_restored)
            self.assertIn("Bash(pytest -q)", vis_restored)
            self.assertNotIn(" Show ", vis_restored)
            self.assertNotIn(" Hide ", vis_restored)
            self.assertNotIn("Check File: app.py", vis_restored)
            self.assertNotIn("12 passed in 0.4s", vis_restored)
        finally:
            if os.path.exists(tpath):
                os.remove(tpath)

    def test_activity_tracker_separate_category_items(self):
        try:
            import gi
            gi.require_version("Gtk", "4.0")
            from gi.repository import Gtk
        except (ImportError, ModuleNotFoundError):
            self.skipTest("PyGObject (gi) not installed")
        from ui.terminal_renderer import TerminalRenderer

        tb = Gtk.TextBuffer()
        tv = Gtk.TextView.new_with_buffer(tb)
        TerminalRenderer.setup_tags(tb)

        tr = TerminalRenderer.begin_activity_tracker(tb, tv, model_name="Gemini", collapsed_default=True)
        self.assertIn("Working (Gemini)", tb.get_text(tb.get_start_iter(), tb.get_end_iter(), False))

        TerminalRenderer.add_activity_item_step(
            tr, "ran", "ls -la",
            lambda: TerminalRenderer.insert_tool_line(tb, tv, "Run: $ ls -la"),
            title="Ran",
        )
        TerminalRenderer.add_activity_item_step(
            tr, "ran", "pytest",
            lambda: TerminalRenderer.insert_tool_line(tb, tv, "Run: $ pytest"),
            title="Ran",
        )
        TerminalRenderer.add_activity_item_step(
            tr, "explored", "ui/css.py",
            lambda: TerminalRenderer.insert_tool_line(tb, tv, "Check File: ui/css.py (Ln 1)"),
            title="Explored",
        )
        TerminalRenderer.add_activity_item_step(
            tr, "edited", "gnome_assistant.py",
            lambda: TerminalRenderer.insert_tool_line(tb, tv, "Edit: gnome_assistant.py"),
            title="Edited",
        )
        TerminalRenderer.finish_activity_tracker(tr, elapsed=2.0)

        vis = tb.get_text(tb.get_start_iter(), tb.get_end_iter(), False)
        self.assertNotIn("Working (Gemini)", vis)
        self.assertNotIn(" Show ", vis)
        self.assertNotIn(" Hide ", vis)
        self.assertIn("Ran 2 commands (ls -la, pytest)", vis)
        self.assertIn("Explored ui/css.py", vis)
        self.assertIn("Edited gnome_assistant.py", vis)
        self.assertNotIn("Check File: ui/css.py (Ln 1)", vis)

        # Verify decorated final response card strips raw markdown hashes and frames clearly
        TerminalRenderer.insert_response_block(
            tb, tv,
            "# Overview\n\n### Key Points\n- Clean item\n> Helpful quote\n",
            elapsed=1.2,
        )
        full_vis = tb.get_text(tb.get_start_iter(), tb.get_end_iter(), False)
        self.assertIn("✦ Agent Response · 1.2s", full_vis)
        self.assertIn("Overview", full_vis)
        self.assertIn("Key Points", full_vis)
        self.assertNotIn("# Overview", full_vis)
        self.assertNotIn("### Key Points", full_vis)
        self.assertIn("• Clean item", full_vis)
        self.assertIn("┃ Helpful quote", full_vis)

    def test_non_scrolling_lightweight_agent_execution(self):
        """Tests lightweight 1-line live steps, O(1) Explorer highlight, non-animated CodeViewer, and non-streaming agy runner."""
        try:
            import gi
            gi.require_version("Gtk", "4.0")
            from gi.repository import Gtk
        except (ImportError, ModuleNotFoundError):
            self.skipTest("PyGObject (gi) not installed")
        import inspect
        import tempfile
        from types import SimpleNamespace
        import gnome_assistant
        from ui.terminal_renderer import TerminalRenderer
        from ui.explorer import VSCodeExplorerView
        from ui.code_viewer import AgentCodeViewer
        from ui.session_tab import SessionTab

        tb = Gtk.TextBuffer()
        tv = Gtk.TextView.new_with_buffer(tb)
        TerminalRenderer.setup_tags(tb)

        tr = TerminalRenderer.begin_activity_tracker(
            tb, tv, model_name="Gemini", collapsed_default=True, store_details=False
        )
        initial_lines = tb.get_line_count()

        # In-place updates must replace the same single line without growing buffer lines
        TerminalRenderer.update_activity_placeholder(tr, "Working (Gemini)… 2s")
        TerminalRenderer.update_activity_placeholder(tr, "Working (Gemini)… 5s")
        self.assertEqual(tb.get_line_count(), initial_lines)

        # store_details=False renders compact 1-line summaries while skipping hidden dumps
        TerminalRenderer.add_activity_item_step(
            tr, "explored", "auth.py", lambda: None, "Explored", None, True
        )
        TerminalRenderer.add_activity_item_step(
            tr, "edited", "auth.py", lambda: None, "Edited", None, True
        )
        TerminalRenderer.add_activity_narration(tr, "Intermediate noisy prose")
        TerminalRenderer.add_activity_output(
            tr, lambda: TerminalRenderer.insert_text(tb, tv, "huge noisy stdout\n", "tool_out")
        )
        TerminalRenderer.finish_activity_tracker(tr, elapsed=5.0)
        TerminalRenderer.insert_response_block(tb, tv, "## Final Answer\n\n- Ready\n", elapsed=5.0)
        self.assertFalse(getattr(tb, "_suppress_autoscroll", False))
        final_txt = tb.get_text(tb.get_start_iter(), tb.get_end_iter(), True)
        self.assertIn("Explored auth.py", final_txt)
        self.assertIn("Edited auth.py", final_txt)
        self.assertNotIn("Intermediate noisy prose", final_txt)
        self.assertNotIn("huge noisy stdout", final_txt)
        self.assertIn("✦ Agent Response · 5.0s", final_txt)

        # O(1) Explorer highlight reuses existing row widget without destroying/rebuilding the tree
        with tempfile.TemporaryDirectory() as tmpdir:
            f1 = os.path.join(tmpdir, "a.py")
            f2 = os.path.join(tmpdir, "b.py")
            with open(f1, "w") as fp:
                fp.write("a = 1\n")
            with open(f2, "w") as fp:
                fp.write("b = 2\n")
            exp = VSCodeExplorerView(engine=SimpleNamespace(cwd=tmpdir))
            exp.set_visible(True)
            exp.rescan(force=True)
            row_a_before = exp._row_widgets.get(os.path.abspath(f1))
            exp.set_agent_activity(f1, "checking")
            self.assertIs(exp.active_row_widget, row_a_before)
            self.assertTrue(row_a_before.has_css_class("vscode-row-active-agent"))
            exp.set_agent_activity(f2, "editing")
            self.assertFalse(row_a_before.has_css_class("vscode-row-active-agent"))
            self.assertTrue(exp._row_widgets[os.path.abspath(f2)].has_css_class("vscode-row-active-agent"))

            exp.mark_edited_file("a.py", "editing")
            self.assertIn(os.path.abspath(f1), exp.agent_edited_files)

            # Lightweight non-animated CodeViewer resolves relative paths via engine.cwd
            tab = SessionTab(tab_id=9, label="Live")
            cv = AgentCodeViewer(tab=tab, engine=SimpleNamespace(cwd=tmpdir))
            cv.show_agent_writing("a.py", "x = 42\ny = 99\n", animate=False)
            self.assertIsNone(cv._anim_timer_id)
            cv_txt = cv.text_buffer.get_text(cv.text_buffer.get_start_iter(), cv.text_buffer.get_end_iter(), True)
            self.assertIn("x = 42", cv_txt)
            cv.show_agent_checking("b.py", focus_line=1, enable_pulse=False)
            self.assertIsNone(cv._pulse_timer_id)
            self.assertIn("b = 2", cv.text_buffer.get_text(cv.text_buffer.get_start_iter(), cv.text_buffer.get_end_iter(), True))

        # Runner uses batched updates with store_details=False and non-animated code updates, never streaming tokens
        src = inspect.getsource(gnome_assistant.SystemAssistantWindow._run_agy_in_terminal)
        self.assertNotIn("step_update", src)
        self.assertNotIn("add_activity_narration", src)
        self.assertIn("store_details=False", src)
        self.assertIn("animate=False", src)
        self.assertIn("enable_pulse=False", src)


if __name__ == "__main__":
    unittest.main()
