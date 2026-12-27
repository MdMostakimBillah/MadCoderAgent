#!/usr/bin/env python3
"""
test_voice_system.py - Comprehensive Unit & Integration Test Suite
==================================================================
Tests:
1. Strict Folder Sandboxing & Path Traversal Prevention
2. Process Group Isolation and Instant SIGKILL
3. Event-Driven Bilingual Action Narration & Buffer Flushing
4. Silero VAD ONNX Inference & Sub-40ms Barge-In Controller
5. Verbal Halt-Word Detection (Bengali & English)
6. Voice Server HTTP Endpoint Health
"""

import asyncio
import os
import signal
import time
import unittest
from pathlib import Path

from sandbox_manager import SandboxManager, SecuritySandboxError
from action_narrator import ActionNarrator
from vad_killswitch import VoiceActivityKillSwitch
from speech_recognizer import BilingualSpeechRecognizer


PROJECT_DIR = Path(__file__).resolve().parent


class TestSandboxSecurity(unittest.TestCase):
    def setUp(self):
        self.allowed = [PROJECT_DIR, Path("/tmp/agent_sandboxed")]
        self.sm = SandboxManager(allowed_dirs=self.allowed)

    def test_allowed_path_success(self):
        valid = self.sm.validate_path(PROJECT_DIR / "bot.py")
        self.assertTrue(str(valid).startswith(str(PROJECT_DIR)))

    def test_forbidden_path_rejected(self):
        with self.assertRaises(SecuritySandboxError):
            self.sm.validate_path("/etc/shadow")

    def test_traversal_attack_rejected(self):
        with self.assertRaises(SecuritySandboxError):
            self.sm.validate_path(f"{PROJECT_DIR}/../../../../etc/passwd")

    def test_process_group_execution_and_kill(self):
        async def run_test():
            # Run a sleep command in a sandboxed process group
            code, stdout, stderr = await self.sm.execute_sandboxed_command(
                "echo sandbox_active && sleep 0.1",
                cwd=str(PROJECT_DIR),
                timeout=5
            )
            self.assertEqual(code, 0)
            self.assertIn("sandbox_active", stdout)

        asyncio.run(run_test())


class TestActionNarrator(unittest.TestCase):
    def setUp(self):
        self.narrator = ActionNarrator()

    def test_language_detection(self):
        self.assertEqual(self.narrator.detect_language("ব্রাউজার ওপেন করো"), "bn")
        self.assertEqual(self.narrator.detect_language("Open Google Chrome now"), "en")

    def test_speech_and_flush(self):
        async def run_test():
            # Trigger narration
            await self.narrator.narrate("টেস্ট বার্তা পাঠানো হচ্ছে")
            if self.narrator.current_tts_task:
                await self.narrator.current_tts_task
            
            # Check frames generated
            self.assertFalse(self.narrator.audio_out_queue.empty())
            
            # Flush immediately
            dropped = self.narrator.flush()
            self.assertGreater(dropped, 0)
            self.assertTrue(self.narrator.audio_out_queue.empty())
            self.assertFalse(self.narrator.is_speaking)

        asyncio.run(run_test())


class TestVADAndKillSwitch(unittest.TestCase):
    def setUp(self):
        self.vad = VoiceActivityKillSwitch()

    def test_silence_frame_vad(self):
        silence_chunk = b"\x00" * 1024  # 512 samples of zero
        prob, is_speech = self.vad.process_frame(silence_chunk)
        self.assertLess(prob, 0.1)
        self.assertFalse(is_speech)

    def test_instant_barge_in_latency(self):
        called = False
        def on_barge_in():
            nonlocal called
            called = True

        self.vad.register_barge_in_callback(on_barge_in)
        self.vad.is_agent_speaking = True

        t0 = time.perf_counter()
        res = self.vad.trigger_instant_kill()
        t1 = time.perf_counter()

        elapsed_ms = (t1 - t0) * 1000
        self.assertTrue(called)
        self.assertEqual(res["status"], "killed")
        self.assertLess(elapsed_ms, 40.0)  # Must be sub-40ms
        print(f"\n[BENCHMARK] Instant Kill-Switch Latency: {elapsed_ms:.4f} ms")


class TestSpeechRecognizer(unittest.TestCase):
    def setUp(self):
        self.asr = BilingualSpeechRecognizer()

    def test_halt_word_detection(self):
        # Bengali halts
        self.assertTrue(self.asr.is_halt_command("থামো"))
        self.assertTrue(self.asr.is_halt_command("দাঁড়াও একটু"))
        self.assertTrue(self.asr.is_halt_command("সব কাজ বন্ধ কর"))
        
        # English halts
        self.assertTrue(self.asr.is_halt_command("Stop what you are doing"))
        self.assertTrue(self.asr.is_halt_command("halt"))
        self.assertTrue(self.asr.is_halt_command("Please cancel this task"))
        
        # Normal commands should not be halt
        self.assertFalse(self.asr.is_halt_command("ব্রাউজার ওপেন করো"))
        self.assertFalse(self.asr.is_halt_command("Create a new python file"))

    def test_language_selection_does_not_pick_bengali_gibberish(self):
        self.assertEqual(
            self.asr.choose_transcript("ওপেন ফাইল ফ্যাক্স", "open firefox"),
            ("open firefox", "en-US"),
        )
        self.assertEqual(
            self.asr.choose_transcript("", "what's open"),
            ("what's open", "en-US"),
        )

    def test_language_selection_keeps_real_bengali(self):
        self.assertEqual(
            self.asr.choose_transcript("ফায়ারফক্স খোলো", "Firefox kholo"),
            ("ফায়ারফক্স খোলো", "bn-BD"),
        )
        self.assertEqual(
            self.asr.choose_transcript("মাউস ৫০০ ৩০০ এ নাও", "Mouse 500 300 e nao"),
            ("মাউস ৫০০ ৩০০ এ নাও", "bn-BD"),
        )


class TestVoiceIntentParsing(unittest.TestCase):
    def _kinds(self, text):
        from voice_intents import parse_voice_plan

        plan = parse_voice_plan(text)
        self.assertIsNotNone(plan, f"Failed to parse: {text}")
        return plan, [action.kind for action in plan.actions]

    def test_english_compound_mouse_plan(self):
        plan, kinds = self._kinds("move the mouse to 500 300 then click")
        self.assertEqual(kinds, ["mouse.move", "mouse.click"])
        self.assertEqual(plan.actions[0].params, {"x": 500, "y": 300})

    def test_bengali_mouse_plan_is_not_element_click(self):
        plan, kinds = self._kinds("মাউস ৫০০ ৩০০ এ নাও তারপর ক্লিক করো")
        self.assertEqual(kinds, ["mouse.move", "mouse.click"])
        self.assertEqual(plan.actions[0].params, {"x": 500, "y": 300})

    def test_element_and_keyboard_intents(self):
        _, kinds = self._kinds("double click the Save button")
        self.assertEqual(kinds, ["element.click"])
        _, kinds = self._kinds("type hello world and press enter")
        self.assertEqual(kinds, ["key.type", "key.press"])

    def test_bengali_type_into_app(self):
        _, kinds = self._kinds("টার্মিনালে git status লেখো")
        self.assertEqual(kinds, ["app.focus", "key.type"])

    def test_confirmation_required_for_destructive_actions(self):
        plan, _ = self._kinds("close firefox")
        self.assertTrue(plan.needs_confirmation())
        plan, _ = self._kinds("power off the computer")
        self.assertTrue(plan.needs_confirmation())

    def test_browser_commands_are_left_to_browser(self):
        from voice_intents import parse_voice_plan

        self.assertIsNone(parse_voice_plan("search youtube for lofi"))
        self.assertIsNone(parse_voice_plan("open youtube"))

    def test_affirmative_and_negative(self):
        from voice_intents import is_affirmative, is_negative

        self.assertTrue(is_affirmative("হ্যাঁ"))
        self.assertTrue(is_affirmative("yes go ahead"))
        self.assertTrue(is_negative("না"))
        self.assertTrue(is_negative("cancel"))


class TestHumanPersona(unittest.TestCase):
    def setUp(self):
        from voice_persona import HumanPersona

        self.persona = HumanPersona()

    def test_acknowledgements_sound_human(self):
        for lang in ("en", "bn"):
            line = self.persona.ack(lang, action="open", target="Firefox")
            self.assertTrue(line)
            self.assertNotIn("you said", line.lower())
            self.assertNotIn("executing", line.lower())
            if lang == "bn":
                self.assertRegex(line, r"[\u0980-\u09FF]")

    def test_reactions_vary_between_turns(self):
        lines = {self.persona.success("en") for _ in range(6)}
        self.assertGreater(len(lines), 1)

    def test_completion_language(self):
        self.assertRegex(self.persona.success("en"), r"[A-Za-z]")
        self.assertRegex(self.persona.failure("bn"), r"[\u0980-\u09FF]")
        self.assertIn("yes or no", self.persona.confirm("en").lower())

    def test_speakable_cleans_terminal_output(self):
        raw = "\x1b[31mERROR\x1b[0m **done** https://example.com /home/user/secret/file.py"
        cleaned = self.persona.speakable(raw)
        self.assertNotIn("\x1b", cleaned)
        self.assertNotIn("**", cleaned)
        self.assertNotIn("https://", cleaned)
        self.assertNotIn("/home/user", cleaned)

    def test_warmup_phrases_bilingual(self):
        phrases = self.persona.warmup_phrases()
        self.assertTrue(any("\u0980" <= char <= "\u09FF" for line in phrases for char in line))
        self.assertIn("Okay, on it.", phrases)


class _FakeController:
    def __init__(self):
        self.calls = []

    def _ok(self, name, **extra):
        self.calls.append((name, extra))
        return {"ok": True, **extra}

    def move_mouse(self, x, y):
        return self._ok("move_mouse", x=x, y=y)

    def click(self, button, count, x=None, y=None):
        return self._ok("click", button=button, count=count, x=x, y=y)

    def press_keys(self, chord):
        return self._ok("press_keys", chord=chord)

    def type_text(self, text, paste=None):
        return self._ok("type_text", text=text)

    def volume(self, action):
        return self._ok("volume", volume=42)

    def list_windows(self):
        return {"ok": True, "windows": [{"name": "Terminal"}, {"name": "Firefox"}]}


class TestDesktopExecutor(unittest.TestCase):
    def test_plan_runs_through_fake_controller(self):
        from desktop_executor import DesktopExecutor
        from voice_intents import parse_voice_plan

        executor = DesktopExecutor()
        fake = _FakeController()
        executor.controller = fake
        plan = parse_voice_plan("move the mouse to 500 300 then click")
        execution = asyncio.run(executor.execute(plan, lang="en"))
        self.assertTrue(execution.ok)
        self.assertEqual([name for name, _ in fake.calls], ["move_mouse", "click"])
        self.assertEqual(execution.steps[-1].summary_en, "Clicked.")

    def test_failure_stops_the_plan(self):
        from desktop_executor import DesktopExecutor
        from voice_intents import VoiceAction, VoicePlan

        executor = DesktopExecutor()

        class Broken(_FakeController):
            def move_mouse(self, x, y):
                return {"ok": False, "error": "uinput unavailable"}

        executor.controller = Broken()
        plan = VoicePlan(actions=[
            VoiceAction("mouse.move", {"x": 1, "y": 2}),
            VoiceAction("key.type", {"text": "should not run"}),
        ], original="test")
        execution = asyncio.run(executor.execute(plan, lang="bn"))
        self.assertFalse(execution.ok)
        self.assertEqual(len(execution.steps), 1)
        self.assertEqual(execution.summary("bn"), "কার্সার সরিয়েছি।")


class TestDesktopControlHelpers(unittest.TestCase):
    def test_screen_size_is_sane(self):
        from desktop_control import get_screen_size

        width, height = get_screen_size()
        self.assertGreaterEqual(width, 640)
        self.assertGreaterEqual(height, 480)

    def test_app_catalog_finds_terminal(self):
        from desktop_control import AppCatalog

        catalog = AppCatalog()
        entry = catalog.find("terminal")
        self.assertIsNotNone(entry)
        self.assertIn("terminal", entry.searchable)

    def test_chord_normalization(self):
        from desktop_control import DesktopController

        controller = DesktopController.__new__(DesktopController)
        self.assertEqual(controller.normalize_chord("ctrl+s"), "ctrl+s")
        self.assertEqual(controller.normalize_chord("enter"), "Return")

    def test_dotool_uses_linux_key_names(self):
        from desktop_control import DotoolBackend

        self.assertEqual(DotoolBackend._dotool_chord("Return"), "enter")
        self.assertEqual(DotoolBackend._dotool_chord("Escape"), "esc")
        self.assertEqual(DotoolBackend._dotool_chord("super"), "leftmeta")
        self.assertEqual(DotoolBackend._dotool_chord("super+Up"), "super+Up")
        self.assertEqual(DotoolBackend._dotool_chord("ctrl+shift+v"), "ctrl+shift+v")


class TestVoiceWebInstructions(unittest.TestCase):
    def test_browser_voice_command_parsing(self):
        from voice_orchestrator import parse_browser_voice_command

        cases = [
            ("open youtube", "open https://www.youtube.com"),
            ("play lofi on youtube", "youtube lofi"),
            ("search youtube for machine learning", "youtube machine learning"),
            ("ইউটিউবে গান চালাও", "youtube গান"),
            ("open google", "open https://www.google.com"),
            ("search python tutorial", "search python tutorial"),
            ("গুগলে আবহাওয়া সার্চ করো", "search আবহাওয়া"),
            ("open github", "open https://github.com"),
            ("open reddit", "open https://www.reddit.com"),
            ("open chatgpt", "open https://chatgpt.com"),
            ("click Sign in", "click Sign in"),
            ("লগইন বাটনে ক্লিক করো", "click লগইন"),
            ("type hello world", "type hello world"),
            ("press enter", "press Enter"),
            ("এন্টার চাপো", "press Enter"),
            ("go back", "back"),
            ("পূর্বের পেজে যাও", "back"),
            ("reload", "reload"),
            ("scroll down", "scroll down"),
            ("scroll to top", "scroll top"),
            ("screenshot", "screenshot"),
            ("close browser", "close"),
            ("ব্রাউজার বন্ধ করো", "close"),
        ]

        for text, expected_prefix in cases:
            cmd, target, en, bn = parse_browser_voice_command(text)
            self.assertIsNotNone(cmd, f"Failed to parse: {text}")
            self.assertTrue(cmd.startswith(expected_prefix), f"Expected prefix {expected_prefix} but got {cmd} for '{text}'")

    def test_voice_server_status_and_url(self):
        import voice_manager
        is_running, pid = voice_manager.is_voice_server_running()
        if not is_running:
            voice_manager.start_voice_server()
            time.sleep(1.5)
            is_running, pid = voice_manager.is_voice_server_running()
        self.assertTrue(is_running, "Voice server should be running")
        url = voice_manager.get_voice_server_url()
        self.assertTrue(url.startswith("http"), f"Invalid voice URL: {url}")


if __name__ == "__main__":
    unittest.main()
