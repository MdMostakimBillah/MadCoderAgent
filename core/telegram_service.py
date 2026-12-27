#!/usr/bin/env python3
"""
core.telegram_service - Telegram Bot API Communication Service
==============================================================
Provides resilient two-way communication with Telegram:
- Updates fetching via long-polling with atomic offset persistence
- sendMessage with HTML formatting and disable_web_page_preview
- sendPhoto with multipart file uploads
- Non-blocking network connectivity probing with cached state
"""

import json
import mimetypes
import os
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Any, Dict, List, Optional, Tuple

try:
    import requests
except ImportError:
    requests = None

from core.config import ENV_FILE, OFFSET_FILE
from core.decorators import safe_call


class TelegramService:
    """Handles communication with the Telegram Bot API."""

    def __init__(self):
        self.bot_token: str = ""
        self.allowed_user_id: str = ""
        self.auto_sync: bool = True
        self._is_online: bool = True
        self._last_online_check: float = 0.0
        self._check_event = threading.Event()
        self._stop_event = threading.Event()
        self._worker_thread: Optional[threading.Thread] = None
        self.load_credentials()
        self._start_online_checker()

    def _start_online_checker(self) -> None:
        """Starts a single, persistent, lightweight background thread to monitor connectivity."""
        def worker_loop():
            # Initial probe
            try:
                self._is_online = self.is_online(timeout=1.5)
            except Exception:
                self._is_online = False

            while not self._stop_event.is_set():
                # Sleep for 6 seconds or wake up on forced check
                triggered = self._check_event.wait(timeout=6.0)
                if self._stop_event.is_set():
                    break
                self._check_event.clear()
                try:
                    self._is_online = self.is_online(timeout=1.5)
                except Exception:
                    self._is_online = False

        self._worker_thread = threading.Thread(target=worker_loop, daemon=True, name="TelegramOnlineChecker")
        self._worker_thread.start()

    def stop(self) -> None:
        """Stops the background connectivity checker thread cleanly."""
        self._stop_event.set()
        self._check_event.set()

    def load_credentials(self) -> None:
        """Loads bot token and allowed user ID from .env."""
        if ENV_FILE.exists():
            try:
                with open(ENV_FILE, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if line.startswith("TELEGRAM_BOT_TOKEN="):
                            self.bot_token = line.split("=", 1)[1].strip()
                        elif line.startswith("ALLOWED_USER_ID="):
                            self.allowed_user_id = line.split("=", 1)[1].strip()
            except Exception:
                pass

    def save_credentials(self, token: str, user_id: str) -> None:
        """Persists updated credentials to .env file."""
        self.bot_token = token.strip()
        self.allowed_user_id = user_id.strip()

        lines: List[str] = []
        token_found = False
        id_found = False

        if ENV_FILE.exists():
            try:
                with open(ENV_FILE, "r", encoding="utf-8") as f:
                    for line in f:
                        if line.startswith("TELEGRAM_BOT_TOKEN="):
                            lines.append(f"TELEGRAM_BOT_TOKEN={self.bot_token}\n")
                            token_found = True
                        elif line.startswith("ALLOWED_USER_ID="):
                            lines.append(f"ALLOWED_USER_ID={self.allowed_user_id}\n")
                            id_found = True
                        else:
                            lines.append(line)
            except Exception:
                pass

        if not token_found:
            lines.append(f"TELEGRAM_BOT_TOKEN={self.bot_token}\n")
        if not id_found:
            lines.append(f"ALLOWED_USER_ID={self.allowed_user_id}\n")

        try:
            with open(ENV_FILE, "w", encoding="utf-8") as f:
                f.writelines(lines)
        except Exception:
            pass

    def is_configured(self) -> bool:
        """Returns True if bot token and allowed user ID are set."""
        return (
            bool(self.bot_token)
            and self.bot_token != "YOUR_TELEGRAM_BOT_TOKEN_HERE"
            and bool(self.allowed_user_id)
            and self.allowed_user_id != "YOUR_TELEGRAM_USER_ID_HERE"
        )

    def is_authorized(self, user_id: Any) -> bool:
        """Checks if Telegram user ID is authorized in ALLOWED_USER_ID."""
        if not self.allowed_user_id or self.allowed_user_id == "YOUR_TELEGRAM_USER_ID_HERE":
            return True
        allowed_set = {uid.strip() for uid in str(self.allowed_user_id).split(",") if uid.strip()}
        return str(user_id).strip() in allowed_set

    def is_online(self, timeout: float = 2.0) -> bool:
        """Low-level check if Telegram servers or external network is reachable."""
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.settimeout(timeout)
            s.connect(("api.telegram.org", 443))
            s.close()
            return True
        except Exception:
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                s.settimeout(timeout)
                s.connect(("1.1.1.1", 53))
                s.close()
                return True
            except Exception:
                return False

    def check_online(self, force: bool = False) -> bool:
        """Instant non-blocking status check maintained by single background worker."""
        if force:
            self._check_event.set()
        return self._is_online

    def get_last_offset(self) -> int:
        if OFFSET_FILE.exists():
            try:
                with open(OFFSET_FILE, "r", encoding="utf-8") as f:
                    return int(f.read().strip())
            except Exception:
                pass
        return 0

    def save_last_offset(self, offset: int) -> None:
        """Atomically persists update offset."""
        try:
            tmp_path = OFFSET_FILE.with_name(f"{OFFSET_FILE.name}.tmp")
            with open(tmp_path, "w", encoding="utf-8") as f:
                f.write(str(offset))
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, OFFSET_FILE)
        except Exception:
            pass

    def fetch_updates(self, offset: int, timeout: int = 12) -> Tuple[bool, List[Dict], int]:
        """Polls Telegram Bot API for incoming updates using long polling."""
        if not self.is_configured():
            return False, [], offset

        url = f"https://api.telegram.org/bot{self.bot_token}/getUpdates?offset={offset}&timeout={timeout}"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Antigravity-Agent/1.0"})
            with urllib.request.urlopen(req, timeout=timeout + 6) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                if data.get("ok"):
                    updates = data.get("result", [])
                    next_offset = offset
                    for u in updates:
                        u_id = u.get("update_id", 0)
                        if u_id >= next_offset:
                            next_offset = u_id + 1
                    return True, updates, next_offset
                return False, [], offset
        except urllib.error.HTTPError:
            return False, [], offset
        except Exception:
            return False, [], offset

    def send_message(self, text: str) -> Tuple[bool, str]:
        """Sends an HTML formatted text message to the primary Telegram user."""
        if not self.is_configured():
            return False, "Telegram credentials not configured in .env"

        url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
        payload = json.dumps(
            {
                "chat_id": self.allowed_user_id,
                "text": text,
                "parse_mode": "HTML",
                "disable_web_page_preview": True,
            }
        ).encode("utf-8")

        req = urllib.request.Request(
            url,
            data=payload,
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                if data.get("ok"):
                    return True, "Delivered to Telegram"
                return False, data.get("description", "Error sending message")
        except Exception as exc:
            return False, f"Network Error: {exc}"

    def send_photo(self, photo_path: str, caption: str = "") -> Tuple[bool, str]:
        """Uploads and sends a photo file to the primary Telegram user."""
        if not self.is_configured():
            return False, "Telegram credentials not configured in .env"
        if not os.path.exists(photo_path):
            return False, f"File not found: {photo_path}"

        url = f"https://api.telegram.org/bot{self.bot_token}/sendPhoto"
        try:
            if requests is not None:
                with open(photo_path, "rb") as f:
                    data = {
                        "chat_id": self.allowed_user_id,
                        "caption": caption,
                        "parse_mode": "HTML",
                    }
                    files = {"photo": f}
                    resp = requests.post(url, data=data, files=files, timeout=15)
                    res_json = resp.json()
            else:
                boundary = f"----MadCoderBoundary{uuid.uuid4().hex}"
                parts: List[bytes] = []
                for field_name, field_val in (
                    ("chat_id", self.allowed_user_id),
                    ("caption", caption),
                    ("parse_mode", "HTML"),
                ):
                    parts.append(
                        (
                            f"--{boundary}\r\n"
                            f'Content-Disposition: form-data; name="{field_name}"\r\n\r\n'
                            f"{field_val}\r\n"
                        ).encode("utf-8")
                    )
                mime_type = mimetypes.guess_type(photo_path)[0] or "application/octet-stream"
                filename = os.path.basename(photo_path)
                with open(photo_path, "rb") as f:
                    file_bytes = f.read()
                parts.append(
                    (
                        f"--{boundary}\r\n"
                        f'Content-Disposition: form-data; name="photo"; filename="{filename}"\r\n'
                        f"Content-Type: {mime_type}\r\n\r\n"
                    ).encode("utf-8")
                    + file_bytes
                    + b"\r\n"
                )
                parts.append(f"--{boundary}--\r\n".encode("utf-8"))
                body = b"".join(parts)
                req = urllib.request.Request(
                    url,
                    data=body,
                    headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=15) as resp:
                    res_json = json.loads(resp.read().decode("utf-8"))

            if res_json.get("ok"):
                return True, "Photo delivered to Telegram"
            return False, res_json.get("description", "Error sending photo")
        except Exception as exc:
            return False, f"Network Error: {exc}"


# Global singleton instance
telegram_service = TelegramService()
