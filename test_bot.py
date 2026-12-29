#!/usr/bin/env python3
"""
Test Suite for remote-linux-agent core functions
"""

import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch
from pathlib import Path

# Import functions from bot.py
import bot


class TestAgentCore(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.state_file = Path(self.tmp_dir.name) / ".agent_state.json"
        self.state = bot.AgentState(state_file=self.state_file, load_persisted=False)

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_initial_state(self):
        self.assertTrue(os.path.isabs(self.state.cwd))
        self.assertTrue(os.path.isdir(self.state.cwd))
        self.assertEqual(self.state.cwd, os.path.expanduser("~"))

    def test_handle_cd_home(self):
        # Change away first
        self.state.cwd = "/tmp"
        success, msg = bot.handle_cd("~", self.state)
        self.assertTrue(success)
        self.assertEqual(self.state.cwd, os.path.expanduser("~"))

    def test_handle_cd_previous(self):
        initial = self.state.cwd
        success, _ = bot.handle_cd("/tmp", self.state)
        self.assertTrue(success)
        self.assertEqual(self.state.cwd, "/tmp")
        self.assertEqual(self.state.previous_cwd, initial)

        # cd - should go back to initial
        success, _ = bot.handle_cd("-", self.state)
        self.assertTrue(success)
        self.assertEqual(self.state.cwd, initial)

    def test_handle_cd_nonexistent(self):
        orig = self.state.cwd
        success, msg = bot.handle_cd("/path/does/not/exist_123456", self.state)
        self.assertFalse(success)
        self.assertIn("No such file or directory", msg)
        self.assertEqual(self.state.cwd, orig)

    def test_handle_cd_file_not_dir(self):
        with tempfile.NamedTemporaryFile() as tmp:
            success, msg = bot.handle_cd(tmp.name, self.state)
            self.assertFalse(success)
            self.assertIn("Not a directory", msg)

    def test_handle_cd_relative(self):
        self.state.cwd = "/var"
        success, _ = bot.handle_cd("log", self.state)
        self.assertTrue(success)
        self.assertEqual(self.state.cwd, "/var/log")

    def test_split_chunks(self):
        short_text = "Hello world"
        chunks = bot.split_chunks(short_text, chunk_size=100)
        self.assertEqual(chunks, ["Hello world"])

        # Long text
        lines = [f"Line {i:04d}: some log text here\n" for i in range(200)]
        long_text = "".join(lines)
        chunks = bot.split_chunks(long_text, chunk_size=500)
        self.assertTrue(len(chunks) > 1)
        reconstructed = "".join(chunks)
        self.assertEqual(reconstructed, long_text)

    def test_run_shell_success(self):
        code, out, err, timed_out = bot.run_shell("echo 'antigravity test'", "/tmp", 10)
        self.assertEqual(code, 0)
        self.assertEqual(out.strip(), "antigravity test")
        self.assertFalse(timed_out)

    def test_run_shell_stderr(self):
        code, out, err, timed_out = bot.run_shell("ls /nonexistent_directory_abcdef", "/tmp", 10)
        self.assertNotEqual(code, 0)
        self.assertIn("No such file or directory", err)
        self.assertFalse(timed_out)

    def test_run_shell_timeout(self):
        code, out, err, timed_out = bot.run_shell("sleep 3", "/tmp", 1)
        self.assertTrue(timed_out)

    def test_run_shell_agy_cli(self):
        agy_bin = shutil.which("agy") or os.path.expanduser("~/.local/bin/agy")
        if not agy_bin or not os.path.exists(agy_bin):
            self.skipTest("Antigravity CLI (agy) is not installed on this machine")
        code, out, err, timed_out = bot.run_shell("agy --version", "/tmp", 10)
        self.assertEqual(code, 0)
        self.assertRegex(out.strip(), r"^\d+\.\d+")

    def test_access_control(self):
        # Test parsing allowed user ids
        orig_raw = bot.ALLOWED_USER_ID_RAW
        try:
            bot.ALLOWED_USER_ID_RAW = "12345, 67890"
            ids = bot.get_allowed_user_ids()
            self.assertEqual(ids, {12345, 67890})

            # Check authorization helper
            bot.ALLOWED_USER_IDS = ids
            self.assertTrue(bot.is_authorized(12345))
            self.assertTrue(bot.is_authorized(67890))
            self.assertFalse(bot.is_authorized(99999))
            self.assertFalse(bot.is_authorized(None))
        finally:
            bot.ALLOWED_USER_ID_RAW = orig_raw
            bot.ALLOWED_USER_IDS = bot.get_allowed_user_ids()

    def test_agent_state_model(self):
        self.assertEqual(self.state.model, "gemini-4-hydrogen-high")
        self.assertEqual(self.state.model_name, "Gemini 4 Hydrogen (High)")
        self.assertEqual(self.state.mode, "Antigravity AI Agent")

    def test_instruction_engine_mode_and_model(self):
        try:
            import gnome_assistant
        except ModuleNotFoundError:
            self.skipTest("PyGObject (gi) not installed in current venv; available in system python")

        # Hermetic: the running desktop app persistently rewrites the shared
        # .agent_state.json (live model/cwd choices), so point the engine at a
        # scratch state file for this test instead of the user's real one.
        from core import engine as engine_mod
        scratch_state = Path(self.tmp_dir.name) / "engine_state.json"
        orig_state_file = engine_mod.STATE_FILE
        engine_mod.STATE_FILE = scratch_state
        try:
            engine = gnome_assistant.InstructionEngine()
            self.assertTrue(engine.agent_mode)
            self.assertEqual(engine.model_id, "gemini-4-hydrogen-high")
            self.assertEqual(engine.model_name, "Gemini 4 Hydrogen (High)")

            # Verify resolve_instruction uses active model for agy prompts
            intent, cmd, reply = engine.resolve_instruction("agy check system status")
            self.assertIn("--model gemini-4-hydrogen-high", cmd)

            # Verify switching model updates resolution
            engine.model_id = "gemini-4-hydrogen-xhigh"
            intent, cmd, reply = engine.resolve_instruction("agy check system status")
            self.assertIn("--model gemini-4-hydrogen-xhigh", cmd)
            engine.model_id = "gemini-4-hydrogen-high"
            engine.save_state()

            # Verify stale deprecated model ID in state file auto-migrates
            with open(scratch_state, "w", encoding="utf-8") as f:
                json.dump({"model_id": "gemini-3.8-flash-high", "model_name": "Gemini 3.8 Flash (High)"}, f)
            with patch("core.engine.refresh_builtin_models_from_agy", return_value=[]):
                migrated_engine = gnome_assistant.InstructionEngine()
            self.assertEqual(migrated_engine.model_id, "gemini-4-hydrogen-high")
        finally:
            engine_mod.STATE_FILE = orig_state_file

    def test_session_tabs_and_explorer(self):
        try:
            import gnome_assistant
        except ModuleNotFoundError:
            self.skipTest("PyGObject not available")

        engine = gnome_assistant.InstructionEngine()
        tab = gnome_assistant.SessionTab(tab_id=1, label="Session 1")
        self.assertEqual(tab.tab_id, 1)
        self.assertEqual(tab.label, "Session 1")
        self.assertIsNone(tab.conversation_id)

        explorer = gnome_assistant.VSCodeExplorerView(engine=engine)
        self.assertFalse(explorer.get_visible())

    def test_browser_agent_config_and_script(self):
        import browser_agent
        self.assertEqual(browser_agent.browser_agent.slow_mo, 500)
        self.assertIn("agy-element-highlight", browser_agent.INJECTED_HIGHLIGHT_SCRIPT)
        self.assertIn("agy-visual-cursor", browser_agent.INJECTED_HIGHLIGHT_SCRIPT)
        self.assertIn("window.__agyHighlight", browser_agent.INJECTED_HIGHLIGHT_SCRIPT)

    def test_cmd_addapi_loads_opencode_free_models(self):
        import asyncio
        import bot
        from bot import cmd_addapi
        from core.custom_models import CustomModelManager

        tmp_mgr = CustomModelManager(storage_path=Path(self.tmp_dir.name) / "custom_models.json")
        tmp_state = bot.AgentState(state_file=Path(self.tmp_dir.name) / "bot_state.json", load_persisted=False)

        mock_update = MagicMock()
        mock_update.effective_user.id = 12345
        reply_calls = []

        async def fake_reply(text, parse_mode=None):
            reply_calls.append(text)

        mock_update.message.reply_text = fake_reply

        mock_context = MagicMock()
        mock_context.args = ["opencode", "test-key-123"]

        with patch("bot.is_authorized", return_value=True), \
             patch("bot.custom_models_manager", tmp_mgr), \
             patch("bot.state", tmp_state):
            asyncio.run(cmd_addapi(mock_update, mock_context))

        self.assertTrue(len(reply_calls) > 0)
        call_text = reply_calls[0]
        self.assertIn("API Connected", call_text)
        self.assertIn("OPENCODE", call_text)
        self.assertIn("big-pickle", call_text)
        self.assertIn("[FREE]", call_text)

    def test_telegram_markdown_to_html_and_no_double_escape(self):
        from core.telegram_service import (
            format_telegram_action_item,
            format_telegram_agent_summary,
            markdown_to_telegram_html,
            split_telegram_html_chunks,
        )

        # Action summary from core.runner must not be double-escaped
        runner_action = '<b>Command:</b> <code>ss -tlnp 2&gt;/dev/null | grep &quot;:3000&quot; &amp;&amp; npm run start</code>'
        formatted_act = format_telegram_action_item(runner_action, max_code_len=120)
        self.assertIn("<b>Command:</b> <code>", formatted_act)
        self.assertNotIn("&lt;b&gt;", formatted_act)
        self.assertNotIn("&amp;gt;", formatted_act)
        self.assertNotIn("&amp;quot;", formatted_act)

        # Write-file action drops verbose <pre><code> block inside Actions bullet
        write_action = '<b>Wrote File:</b> <code>/tmp/app.py</code>\n<pre><code>print(1)</code></pre>'
        self.assertEqual(format_telegram_action_item(write_action), '<b>Wrote File:</b> <code>/tmp/app.py</code>')

        # Markdown response converts cleanly to Telegram HTML (not wrapped in <pre><code>)
        md = (
            "The server is running on `http://localhost:3000`.\n\n"
            "### What Was Done & Tested\n"
            "- **Local Server**: Started `npm run start`\n"
            "- See [Health](http://localhost:3000/health)\n"
            "```bash\ncurl -s http://localhost:3000/health\n```"
        )
        msg = format_telegram_agent_summary(
            head="Completed",
            elapsed=12.3,
            exit_code=0,
            model_name="Gemini 4 Hydrogen (High)",
            actions=[runner_action],
            response_md=md,
            ok=True,
        )
        self.assertIn("✅ <b>Completed</b>", msg)
        self.assertIn("• <b>Command:</b> <code>", msg)
        self.assertIn("<b>What Was Done &amp; Tested</b>", msg)
        self.assertIn("• <b>Local Server</b>: Started <code>npm run start</code>", msg)
        self.assertIn('<a href="http://localhost:3000/health">Health</a>', msg)
        self.assertIn('<pre><code class="language-bash">curl -s http://localhost:3000/health</code></pre>', msg)
        self.assertNotIn("<pre><code>The server is running", msg)

        # Chunking balances open tags across splits
        long_html = "<pre><code>" + "\n".join(f"line_{i} value" for i in range(120)) + "</code></pre>"
        chunks = split_telegram_html_chunks(long_html, max_len=350)
        self.assertGreater(len(chunks), 1)
        for ch in chunks:
            self.assertLessEqual(len(ch), 350)
            self.assertTrue(ch.startswith("<pre><code>"))
            self.assertTrue(ch.endswith("</code></pre>"))


if __name__ == "__main__":
    unittest.main()
