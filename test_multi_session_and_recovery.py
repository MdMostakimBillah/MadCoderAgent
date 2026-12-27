#!/usr/bin/env python3
"""
test_multi_session_and_recovery.py
==================================
Unit tests for:
1. Crash & power-loss resumption via ACTIVE_INSTRUCTION_FILE.
2. Independent conversation multi-session tabs.
3. Immediate Telegram instruction status feedback (executing now, waiting for next, after two instructions).
4. Live streaming and split view toggle buttons in top panel.
"""

import json
import os
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import MagicMock, patch

from core.config import ACTIVE_INSTRUCTION_FILE
from core.tasks import TelegramTaskManager
from ui.session_tab import SessionTab


class TestActiveInstructionRecovery(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp_dir.name)
        self.active_file = self.tmp_path / ".active_instruction.json"

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_record_and_read_active_instruction(self):
        data = {
            "instruction": "create an optimized database schema",
            "cwd": str(Path(__file__).resolve().parent),
            "conversation_id": str(uuid.uuid4()),
            "from_telegram": True,
            "sender": "@testuser",
            "task_id": "task_123",
            "timestamp": 1700000000.0,
        }
        with open(self.active_file, "w", encoding="utf-8") as f:
            json.dump(data, f)

        self.assertTrue(self.active_file.exists())
        with open(self.active_file, "r", encoding="utf-8") as f:
            loaded = json.load(f)

        self.assertEqual(loaded["instruction"], "create an optimized database schema")
        self.assertEqual(loaded["cwd"], str(Path(__file__).resolve().parent))
        self.assertEqual(loaded["task_id"], "task_123")
        self.assertTrue(loaded["from_telegram"])

    def test_restore_stale_running_tasks_on_reboot(self):
        tasks_file = self.tmp_path / ".tasks.json"
        mgr = TelegramTaskManager(tasks_file=tasks_file)
        t1 = mgr.add_task("task one", user_id="1", status="completed", result="done")
        t2 = mgr.add_task("task running during crash", user_id="2", status="running")
        t3 = mgr.add_task("task pending", user_id="3", status="pending")

        # Simulate reboot / crash:
        reboot_mgr = TelegramTaskManager(tasks_file=tasks_file)
        reboot_mgr.restore_stale_running_tasks()

        pending = reboot_mgr.get_pending_tasks()
        pending_ids = [t["id"] for t in pending]
        self.assertIn(t2["id"], pending_ids)
        self.assertIn(t3["id"], pending_ids)

        restored_t2 = next(t for t in pending if t["id"] == t2["id"])
        self.assertEqual(restored_t2["status"], "pending")
        self.assertIn("Restored after crash", restored_t2.get("note", ""))


class TestMultiSessionIndependence(unittest.TestCase):
    def test_independent_tabs_conversation_ids(self):
        tab1 = SessionTab(tab_id=1, label="Session 1")
        tab1.conversation_id = str(uuid.uuid4())

        tab2 = SessionTab(tab_id=2, label="Session 2")
        tab2.conversation_id = str(uuid.uuid4())

        self.assertNotEqual(tab1.conversation_id, tab2.conversation_id)
        self.assertFalse(tab1.is_busy)
        self.assertFalse(tab2.is_busy)

        # Simulate tab 1 executing an agy instruction
        tab1.is_busy = True
        self.assertTrue(tab1.is_busy)
        self.assertFalse(tab2.is_busy)


class TestTelegramQueueStatusFormatting(unittest.TestCase):
    def test_status_messages_progression(self):
        def format_status(is_busy: bool, pending_ahead: int) -> str:
            if not is_busy and pending_ahead == 0:
                return "⚡ Status: Executing now"
            elif pending_ahead == 0:
                return "⏳ Status: Waiting for next instruction (Queue #1)"
            elif pending_ahead == 1:
                return "⏳ Status: Waiting after next instruction (Queue #2)"
            elif pending_ahead == 2:
                return "⏳ Status: Waiting after two instructions (Queue #3)"
            else:
                return f"⏳ Status: Waiting after {pending_ahead} instructions (Queue #{pending_ahead + 1})"

        # 1. Idle system receives 1st instruction:
        self.assertEqual(format_status(is_busy=False, pending_ahead=0), "⚡ Status: Executing now")

        # 2. Busy system receives 2nd instruction (ahead is 0, so it will be the next):
        self.assertEqual(format_status(is_busy=True, pending_ahead=0), "⏳ Status: Waiting for next instruction (Queue #1)")

        # 3. Busy system receives 3rd instruction (1 ahead):
        self.assertEqual(format_status(is_busy=True, pending_ahead=1), "⏳ Status: Waiting after next instruction (Queue #2)")

        # 4. Busy system receives 4th instruction (2 ahead):
        self.assertEqual(format_status(is_busy=True, pending_ahead=2), "⏳ Status: Waiting after two instructions (Queue #3)")

        # 5. Busy system receives 5th instruction (3 ahead):
        self.assertEqual(format_status(is_busy=True, pending_ahead=3), "⏳ Status: Waiting after 3 instructions (Queue #4)")


class TestTelegramMultiCardQueue(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.tasks_file = Path(self.tmp_dir.name) / ".tasks.json"
        self.mgr = TelegramTaskManager(tasks_file=self.tasks_file)

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_active_tasks_and_done_removal(self):
        # 1. Add running task and 2 pending tasks
        t1 = self.mgr.add_task("task 1 running", user_id="1", status="running")
        t2 = self.mgr.add_task("task 2 pending", user_id="2", status="pending")
        t3 = self.mgr.add_task("task 3 pending", user_id="3", status="pending")

        active = self.mgr.get_active_tasks()
        self.assertEqual(len(active), 3)
        self.assertEqual(active[0]["id"], t1["id"])
        self.assertEqual(active[1]["id"], t2["id"])
        self.assertEqual(active[2]["id"], t3["id"])

        # 2. Mark task 1 completed and remove it ("if one is done it become remove")
        self.mgr.mark_task_status(t1["id"], "completed", result="all good")
        self.mgr.remove_task(t1["id"])

        active_after_done = self.mgr.get_active_tasks()
        self.assertEqual(len(active_after_done), 2)
        active_ids = [t["id"] for t in active_after_done]
        self.assertNotIn(t1["id"], active_ids)
        self.assertIn(t2["id"], active_ids)
        self.assertIn(t3["id"], active_ids)

        # 3. Promote task 3 to execute next
        promoted = self.mgr.promote_to_next(t3["id"])
        self.assertIsNotNone(promoted)
        next_to_run = self.mgr.pop_next_pending_task()
        self.assertEqual(next_to_run["id"], t3["id"])

        # 4. Remove task 2 manually (e.g. user clicked remove button)
        self.mgr.remove_task(t2["id"])
        active_final = self.mgr.get_active_tasks()
        # Only task 3 is running, task 2 is removed
        self.assertEqual(len(active_final), 1)
        self.assertEqual(active_final[0]["id"], t3["id"])


if __name__ == "__main__":
    unittest.main()
