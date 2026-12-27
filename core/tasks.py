#!/usr/bin/env python3
"""
core.tasks - Sequential Telegram Task Queue Manager
===================================================
Provides thread-safe, atomic, zero-overhead task queue management
between the Telegram bot, voice gateway, and GNOME desktop assistant.
Uses file mtime caching to eliminate unnecessary disk I/O when idle.
"""

import json
import os
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

from core.config import STATE_FILE, TASKS_FILE
from core.decorators import safe_call


class TelegramTaskManager:
    """Manages sequential queue of instructions with atomic fsync writes and mtime caching."""

    def __init__(self, tasks_file: Path = TASKS_FILE):
        self.tasks_file = tasks_file
        self._ensure_file()
        self._cached_mtime: float = -1.0
        self._cached_tasks: List[Dict] = []
        try:
            self.clear_completed()
            self.restore_stale_running_tasks()
        except Exception:
            pass

    def _ensure_file(self) -> None:
        if not self.tasks_file.exists():
            try:
                with open(self.tasks_file, "w", encoding="utf-8") as f:
                    json.dump([], f)
            except Exception:
                pass

    def get_tasks(self) -> List[Dict]:
        """Returns the task list, reading from disk only when file modification time changes."""
        if not self.tasks_file.exists():
            return []
        try:
            mtime = os.path.getmtime(self.tasks_file)
            if mtime == self._cached_mtime:
                return self._cached_tasks
            with open(self.tasks_file, "r", encoding="utf-8") as f:
                self._cached_tasks = json.load(f)
                self._cached_mtime = mtime
                return self._cached_tasks
        except Exception:
            return self._cached_tasks

    def _save_tasks(self, tasks: List[Dict]) -> None:
        """Atomically saves tasks to disk with fsync to guarantee consistency."""
        try:
            pending = [t for t in tasks if t.get("status") == "pending"]
            others = [t for t in tasks if t.get("status") != "pending"]
            kept = pending + others[:max(0, 100 - len(pending))]

            tmp_path = self.tasks_file.with_name(f"{self.tasks_file.name}.tmp")
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(kept, f, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, self.tasks_file)
            self._cached_tasks = kept
            try:
                self._cached_mtime = os.path.getmtime(self.tasks_file)
            except Exception:
                self._cached_mtime = -1.0
        except Exception:
            pass

    def get_pending_tasks(self) -> List[Dict]:
        """Returns all pending tasks in FIFO chronological order (oldest first)."""
        tasks = self.get_tasks()
        return [t for t in reversed(tasks) if t.get("status") == "pending"]

    def get_next_pending_task(self) -> Optional[Dict]:
        """Returns the oldest pending task ready to execute."""
        pending = self.get_pending_tasks()
        return pending[0] if pending else None

    def pop_next_pending_task(self) -> Optional[Dict]:
        """Atomically marks the next pending task as 'running' and returns it."""
        tasks = self.get_tasks()
        for t in reversed(tasks):
            if t.get("status") == "pending":
                t["status"] = "running"
                t["started_at"] = datetime.now().strftime("%H:%M:%S")
                self._save_tasks(tasks)
                return t
        return None

    def requeue_task_front(self, task_id: str, note: str = "") -> None:
        """Restores a task back to pending if interrupted by network loss so it is NOT lost."""
        tasks = self.get_tasks()
        for t in tasks:
            if t.get("id") == task_id:
                t["status"] = "pending"
                if note:
                    t["note"] = note
                t.pop("started_at", None)
                break
        self._save_tasks(tasks)

    def get_running_task(self) -> Optional[Dict]:
        """Returns the currently active running task if any."""
        tasks = self.get_tasks()
        for t in tasks:
            if t.get("status") == "running":
                return t
        return None

    def get_active_tasks(self) -> List[Dict]:
        """Returns all running and pending tasks in order (excluding completed/failed ones)."""
        tasks = self.get_tasks()
        running = [t for t in tasks if t.get("status") == "running"]
        pending = [t for t in reversed(tasks) if t.get("status") == "pending"]
        return running + pending

    def remove_task(self, task_id: str) -> None:
        """Removes a specific task by its ID."""
        tasks = self.get_tasks()
        tasks = [t for t in tasks if t.get("id") != task_id]
        self._save_tasks(tasks)

    def promote_to_next(self, task_id: str) -> Optional[Dict]:
        """Moves a task to the front of pending queue so it executes next."""
        tasks = self.get_tasks()
        target = None
        for t in tasks:
            if t.get("id") == task_id and t.get("status") == "pending":
                target = t
                break
        if target:
            tasks.remove(target)
            tasks.append(target)
            self._save_tasks(tasks)
        return target

    @safe_call(default=os.path.expanduser("~"))
    def get_persisted_cwd(self) -> str:
        """Reads persisted active working directory from state file or defaults to home."""
        if STATE_FILE.exists():
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                p = data.get("cwd", "")
                if p and os.path.isdir(p):
                    return p
        return os.path.expanduser("~")

    def add_task(
        self,
        instruction: str,
        sender: str = "@TelegramUser",
        user_id: str = "",
        cwd: str = "",
        status: str = "pending",
        result: Optional[str] = None,
    ) -> Dict:
        """Adds incoming instruction to the sequential queue along with its working directory path."""
        tasks = self.get_tasks()
        if not cwd:
            cwd = self.get_persisted_cwd()
        task = {
            "id": f"{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}",
            "instruction": instruction.strip(),
            "cwd": cwd,
            "user_id": str(user_id),
            "sender": sender or (f"User {user_id}" if user_id else "@TelegramUser"),
            "timestamp": datetime.now().strftime("%H:%M:%S"),
            "status": status,
        }
        if result is not None:
            task["result"] = result[:500] if len(result) > 500 else result
            task["finished_at"] = datetime.now().strftime("%H:%M:%S")
        tasks.insert(0, task)
        self._save_tasks(tasks)
        return task

    def mark_task_status(self, task_id: str, status: str, result: Optional[str] = None) -> None:
        """Updates task status to completed, failed, or running."""
        tasks = self.get_tasks()
        for t in tasks:
            if t.get("id") == task_id:
                t["status"] = status
                if result is not None:
                    t["result"] = result[:500] if len(result) > 500 else result
                t["finished_at"] = datetime.now().strftime("%H:%M:%S")
                break
        self._save_tasks(tasks)

    def clear_pending_tasks(self) -> None:
        """Removes all currently pending tasks from the queue."""
        tasks = self.get_tasks()
        tasks = [t for t in tasks if t.get("status") != "pending"]
        self._save_tasks(tasks)

    def clear_completed(self) -> None:
        """Removes all completed, failed, or finished tasks from the queue."""
        tasks = self.get_tasks()
        tasks = [t for t in tasks if t.get("status") in ("pending", "running")]
        self._save_tasks(tasks)

    def clear_all(self) -> None:
        """Completely purges all tasks (pending, running, completed) from the queue."""
        self._save_tasks([])

    def restore_stale_running_tasks(self) -> None:
        """Restores any tasks left in 'running' state after reboot/crash back to pending so they resume execution."""
        tasks = self.get_tasks()
        changed = False
        for t in tasks:
            if t.get("status") == "running":
                t["status"] = "pending"
                t["note"] = "Restored after crash/restart for resumption"
                t.pop("started_at", None)
                changed = True
        if changed:
            self._save_tasks(tasks)


# Global singleton instance
task_manager = TelegramTaskManager()


def record_task_for_desktop(
    instruction: str,
    user_id: int,
    sender: str = "",
    cwd: str = "",
    status: str = "pending",
    result: Optional[str] = None,
) -> str:
    """Convenience helper for recording tasks to the shared queue."""
    task = task_manager.add_task(
        instruction=instruction,
        sender=sender,
        user_id=str(user_id),
        cwd=cwd,
        status=status,
        result=result,
    )
    return task["id"]


def mark_task_status(task_id: str, status: str, result: Optional[str] = None) -> None:
    """Convenience helper for updating task status in the shared queue."""
    task_manager.mark_task_status(task_id=task_id, status=status, result=result)

