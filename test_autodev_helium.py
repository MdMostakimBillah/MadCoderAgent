#!/usr/bin/env python3
"""
test_autodev_helium.py
======================
Tests for:
1. Latest `agy models` discovery & catalog (`core.config`).
2. Autonomous web dev + Helium CDP routing & prompt augmentation (`core.autodev`, `core.engine`).
3. Helium CDP WebSocket framing, diagnostic event collection, DOM summary & URL wait (`helium_helper`).
4. ModelSelectorDialog latest model visibility when PyGObject/Adwaita is available.
"""

import http.server
import json
import socket
import struct
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from core import config as cfg
from core import engine as engine_mod
from core.autodev import (
    augment_prompt_for_autodev,
    format_helium_report_for_terminal,
    needs_autonomous_browser_workflow,
    should_route_to_agent_over_browser,
)
import helium_helper


class TestLatestAgyModels(unittest.TestCase):
    def test_builtin_models_include_gemini_4_hydrogen(self):
        ids = [m[0] for m in cfg.BUILTIN_MODELS]
        for expected in (
            "gemini-4-hydrogen-high",
            "gemini-4-hydrogen-xhigh",
            "gemini-4-hydrogen-medium",
            "gemini-4-hydrogen-low",
        ):
            self.assertIn(expected, ids)
        self.assertNotIn("gemini-3.8-flash-high", ids)

    def test_parse_agy_models_output_strips_spinner_and_ansi(self):
        sample = (
            "\r\x1b[2K⠋ Fetching available models...\r\x1b[2K"
            "gemini-5-nova-ultra       Gemini 5 Nova (Ultra)\n"
            "gemini-4-hydrogen-xhigh   Gemini 4 Hydrogen (XHigh)\n"
            "gemini-4-hydrogen-high    Gemini 4 Hydrogen (High)\n"
            "claude-opus-4-6-thinking-max Claude Opus 4.6 (Thinking Max)\n"
            "Error: temporary warning\n"
        )
        parsed = cfg.parse_agy_models_output(sample)
        ids = [m[0] for m in parsed]
        self.assertEqual(
            ids,
            [
                "gemini-5-nova-ultra",
                "gemini-4-hydrogen-xhigh",
                "gemini-4-hydrogen-high",
                "claude-opus-4-6-thinking-max",
            ],
        )
        self.assertEqual(parsed[0][1], "Gemini 5 Nova (Ultra)")
        self.assertEqual(parsed[3][1], "Claude Opus 4.6 (Thinking Max)")

    def test_refresh_builtin_models_from_agy_replaces_with_live(self):
        orig_builtin = list(cfg.BUILTIN_MODELS)
        orig_avail = list(cfg.AVAILABLE_MODELS)
        orig_ts = cfg._LAST_AGY_MODEL_REFRESH
        try:
            fake_proc = unittest.mock.MagicMock()
            fake_proc.stdout = (
                "gemini-4-hydrogen-xhigh   Gemini 4 Hydrogen (XHigh)\n"
                "gemini-4.5-test-pro       Gemini 4.5 Test (Pro)\n"
            )
            with patch("core.config.shutil.which", return_value="/usr/bin/agy"), \
                 patch("core.config.os.path.exists", return_value=True), \
                 patch("core.config.subprocess.run", return_value=fake_proc):
                models = cfg.refresh_builtin_models_from_agy(force=True)
            ids = [m[0] for m in models]
            self.assertEqual(ids, ["gemini-4-hydrogen-xhigh", "gemini-4.5-test-pro"])
            self.assertIn("gemini-4.5-test-pro", [m[0] for m in cfg.AVAILABLE_MODELS])
        finally:
            cfg.BUILTIN_MODELS[:] = orig_builtin
            cfg.AVAILABLE_MODELS[:] = orig_avail
            cfg._LAST_AGY_MODEL_REFRESH = orig_ts


class TestAutoDevRouting(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.orig_state_file = engine_mod.STATE_FILE
        engine_mod.STATE_FILE = Path(self.tmp_dir.name) / ".agent_state.json"
        self.engine = engine_mod.InstructionEngine()

    def tearDown(self):
        engine_mod.STATE_FILE = self.orig_state_file
        self.tmp_dir.cleanup()

    def test_simple_open_routes_to_helium_while_test_and_fix_routes_to_agy(self):
        _, cmd_simple, _ = self.engine.resolve_instruction("open http://localhost:5173")
        self.assertEqual(cmd_simple, "__HELIUM__http://localhost:5173")

        _, cmd_fix, _ = self.engine.resolve_instruction(
            "open http://localhost:5173 and test find problem then fix"
        )
        self.assertIsNotNone(cmd_fix)
        self.assertTrue(cmd_fix.startswith("agy "), f"Expected agy routing, got: {cmd_fix}")

    def test_autofix_slash_command_forces_auto_mode(self):
        self.engine.set_execution_mode("plan", save=False)
        label, cmd, _ = self.engine.resolve_instruction(
            "/autofix create a dashboard page, run it, test in browser and fix errors"
        )
        self.assertEqual(self.engine.execution_mode, "auto")
        self.assertIn("Autonomous Auto-Fix", label)
        self.assertTrue(cmd.startswith("agy "))
        self.assertNotIn("/autofix", cmd)

    def test_model_slash_command_switches_to_hydrogen(self):
        label, cmd, reply = self.engine.resolve_instruction("/model gemini-4-hydrogen-xhigh")
        self.assertEqual(label, "Model Switched")
        self.assertEqual(cmd, "__MODEL_SET__gemini-4-hydrogen-xhigh|Gemini 4 Hydrogen (XHigh)")
        self.assertEqual(self.engine.model_id, "gemini-4-hydrogen-xhigh")
        self.assertIn("Gemini 4 Hydrogen (XHigh)", reply)

    def test_test_page_not_treated_as_posix_test_binary(self):
        _, cmd, _ = self.engine.resolve_instruction("test app")
        self.assertTrue(cmd.startswith("agy "))

    def test_needs_autonomous_workflow_and_augmentation(self):
        self.assertTrue(
            needs_autonomous_browser_workflow(
                "create code run browser open this page and test find problem then fix"
            )
        )
        self.assertFalse(needs_autonomous_browser_workflow("git status"))
        self.assertTrue(should_route_to_agent_over_browser("/browser autofix http://localhost:5173"))
        self.assertFalse(should_route_to_agent_over_browser("/browser http://localhost:5173"))

        augmented = augment_prompt_for_autodev(
            "/autofix build a counter app and test it",
            "/tmp/my_app",
        )
        self.assertIn("helium_helper.py inspect", augmented)
        self.assertIn("helium_helper.py wait", augmented)
        self.assertIn("/tmp/my_app", augmented)


class TestHeliumDiagnosticsAndWebSocket(unittest.TestCase):
    def test_cdp_event_collection_and_dom_diagnostics(self):
        ctrl = helium_helper.HeliumController()
        result = {
            "url": "http://localhost:5173",
            "title": "Exam App",
            "logs": [],
            "errors": [],
            "exceptions": [],
            "warnings": [],
            "network_errors": [],
            "dom": {
                "title": "Exam App",
                "url": "http://localhost:5173",
                "bodyTextLength": 120,
                "brokenImages": [{"src": "/uploads/student1.jpg", "alt": "Student"}],
                "emptyRoot": False,
                "horizontalOverflow": True,
                "viewport": {"width": 1280, "scrollWidth": 1450},
                "windowErrors": [{"kind": "error", "message": "ReferenceError: foo is not defined"}],
                "visibleErrorHints": [],
            },
            "status": "ok",
        }

        ctrl._record_cdp_event(
            {
                "method": "Runtime.consoleAPICalled",
                "params": {"type": "error", "args": [{"value": "Uncaught TypeError: cannot read img"}]},
            },
            result,
        )
        ctrl._record_cdp_event(
            {
                "method": "Runtime.exceptionThrown",
                "params": {
                    "exceptionDetails": {
                        "text": "Uncaught",
                        "exception": {"description": "SyntaxError: Unexpected token"},
                        "url": "http://localhost:5173/app.js",
                        "lineNumber": 9,
                        "columnNumber": 4,
                    }
                },
            },
            result,
        )
        ctrl._record_cdp_event(
            {
                "method": "Network.responseReceived",
                "params": {
                    "type": "Image",
                    "response": {"status": 404, "statusText": "Not Found", "url": "http://localhost:5173/uploads/student1.jpg"},
                },
            },
            result,
        )

        final = ctrl._finalize_diagnostic_result(result)
        self.assertTrue(final["has_problems"])
        self.assertEqual(len(final["errors"]), 2)
        self.assertEqual(len(final["network_errors"]), 1)
        self.assertEqual(len(final["dom_issues"]), 3)  # broken image + overflow + windowError
        self.assertIn("FOUND", final["summary"])

        term_txt = format_helium_report_for_terminal(final)
        self.assertIn("Console/JS Errors (2)", term_txt)
        self.assertIn("Network Errors (1)", term_txt)
        self.assertIn("DOM Issues (3)", term_txt)

    def test_websocket_fragmented_frames_and_ping_pong(self):
        s1, s2 = socket.socketpair()
        try:
            ws = helium_helper.MinimalCDPWebSocket("127.0.0.1", 9222, "/devtools/page/1")
            ws.sock = s1
            ws._connected = True

            # Server sends Ping frame (0x89), then fragmented text frames (0x01 then 0x80)
            ping_frame = bytes([0x89, 0x02]) + b"hi"
            payload = json.dumps({"id": 7, "result": {"ok": True}}).encode("utf-8")
            mid = len(payload) // 2
            frag1 = bytes([0x01, mid]) + payload[:mid]
            frag2 = bytes([0x80, len(payload) - mid]) + payload[mid:]
            s2.sendall(ping_frame + frag1 + frag2)

            msg = ws.recv_json(timeout=2.0)
            self.assertEqual(msg, {"id": 7, "result": {"ok": True}})

            # Verify Pong frame was written back to s2
            pong_hdr = s2.recv(2)
            self.assertEqual(pong_hdr[0] & 0x0F, 0x0A)
        finally:
            s1.close()
            s2.close()

    def test_wait_for_url_against_local_http_server(self):
        class QuietHandler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"ok")

            def log_message(self, format, *args):
                pass

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), QuietHandler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            res = helium_helper.HeliumController.wait_for_url(f"http://127.0.0.1:{port}/", timeout=3.0)
            self.assertEqual(res["status"], "ready")
            self.assertEqual(res["http_status"], 200)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_model_selector_dialog_shows_latest_hydrogen_models(self):
        try:
            import gi
            gi.require_version("Gtk", "4.0")
            gi.require_version("Adw", "1")
            from gi.repository import Adw
            Adw.init()
        except (ImportError, ModuleNotFoundError):
            self.skipTest("PyGObject / Adwaita not installed in current python")

        from ui.dialogs import ModelSelectorDialog
        dlg = ModelSelectorDialog(current_model_id="gemini-4-hydrogen-xhigh")
        self.assertEqual(dlg.get_title(), "Select AI Model")
        self.assertGreaterEqual(len(dlg._groups), 2)


if __name__ == "__main__":
    unittest.main()
