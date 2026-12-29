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

import html
import json
import mimetypes
import os
import re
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


_TG_FENCE_RE = re.compile(r"```([a-zA-Z0-9_+-]*)[ \t]*\n(.*?)(?:```|$)", re.DOTALL)
_TG_INLINE_CODE_RE = re.compile(r"`([^`\n]+)`")
_TG_LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
_TG_BOLD_RE = re.compile(r"\*\*(.+?)\*\*|__(.+?)__")
_TG_STRIKE_RE = re.compile(r"~~(.+?)~~")
_TG_ITALIC_RE = re.compile(r"(?<!\*)\*(?!\s)([^*\n]+?)(?<!\s)\*(?!\*)")
_TG_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$")
_TG_BULLET_RE = re.compile(r"^(\s*)[-*+]\s+(.+)$")
_TG_HR_RE = re.compile(r"^\s{0,3}(?:---+|\*\*\*+|===+)\s*$")
_TG_QUOTE_RE = re.compile(r"^\s*>\s?(.*)$")
_TG_TAG_TOKEN_RE = re.compile(r"<(/?)(b|i|u|s|code|pre|blockquote|a)(?:\s+[^>]*)?>", re.IGNORECASE)


def markdown_to_telegram_html(text: str) -> str:
    """
    Converts Markdown text (headings, bold, italic, strikethrough, inline code,
    fenced code blocks, bullet lists, blockquotes, and links) into clean
    Telegram-compatible HTML.
    """
    raw = (text or "").replace("\r\n", "\n").strip()
    if not raw:
        return ""

    code_blocks: List[str] = []
    inline_codes: List[str] = []

    def _stash_fence(m: re.Match) -> str:
        lang = (m.group(1) or "").strip()
        code_body = html.escape(m.group(2).rstrip("\n"), quote=False)
        if lang and re.fullmatch(r"[a-zA-Z0-9_+-]+", lang):
            rendered = f'<pre><code class="language-{lang}">{code_body}</code></pre>'
        else:
            rendered = f"<pre><code>{code_body}</code></pre>"
        idx = len(code_blocks)
        code_blocks.append(rendered)
        return f"\x00TGFENCE{idx}\x00"

    def _stash_inline(m: re.Match) -> str:
        rendered = f"<code>{html.escape(m.group(1), quote=False)}</code>"
        idx = len(inline_codes)
        inline_codes.append(rendered)
        return f"\x00TGCODE{idx}\x00"

    staged = _TG_FENCE_RE.sub(_stash_fence, raw)
    staged = _TG_INLINE_CODE_RE.sub(_stash_inline, staged)
    staged = html.escape(staged, quote=False)

    def _format_inline(line: str) -> str:
        def _repl_link(m: re.Match) -> str:
            label = m.group(1)
            url = m.group(2)
            if url.startswith(("http://", "https://")):
                safe_url = url.replace('"', "%22")
                return f'<a href="{safe_url}">{label}</a>'
            return label

        out = _TG_LINK_RE.sub(_repl_link, line)
        out = _TG_BOLD_RE.sub(lambda m: f"<b>{m.group(1) if m.group(1) is not None else m.group(2)}</b>", out)
        out = _TG_STRIKE_RE.sub(r"<s>\1</s>", out)
        out = _TG_ITALIC_RE.sub(r"<i>\1</i>", out)
        return out

    lines = staged.split("\n")
    out_lines: List[str] = []
    quote_buf: List[str] = []

    def _flush_quote() -> None:
        if quote_buf:
            out_lines.append("<blockquote>" + "\n".join(quote_buf) + "</blockquote>")
            quote_buf.clear()

    for line in lines:
        qm = _TG_QUOTE_RE.match(line)
        if qm:
            quote_buf.append(_format_inline(qm.group(1)))
            continue
        _flush_quote()

        hm = _TG_HEADING_RE.match(line)
        if hm:
            heading_txt = _format_inline(hm.group(1))
            if out_lines and out_lines[-1] != "":
                out_lines.append("")
            out_lines.append(f"<b>{heading_txt}</b>")
            continue

        if _TG_HR_RE.match(line):
            out_lines.append("──────────")
            continue

        bm = _TG_BULLET_RE.match(line)
        if bm:
            indent = "  " if len(bm.group(1)) >= 2 else ""
            out_lines.append(f"{indent}• {_format_inline(bm.group(2))}")
            continue

        out_lines.append(_format_inline(line))

    _flush_quote()
    result = "\n".join(out_lines)

    for idx, snippet in enumerate(inline_codes):
        result = result.replace(f"\x00TGCODE{idx}\x00", snippet)
    for idx, block in enumerate(code_blocks):
        result = result.replace(f"\x00TGFENCE{idx}\x00", block)

    result = re.sub(r"\n{3,}", "\n\n", result)
    return result.strip()


def format_telegram_action_item(action_html: str, max_code_len: int = 120) -> str:
    """
    Normalizes an already-HTML action summary (from core.runner) for Telegram display:
    - Never double-escapes existing HTML tags
    - Drops multi-line write_file code previews so Actions stay compact
    - Truncates overly long inline <code>...</code> commands cleanly
    """
    raw = (action_html or "").strip()
    if not raw:
        return ""

    # Strip multi-line <pre><code>...</code></pre> preview blocks from file-write summaries
    compact = re.sub(r"\s*<pre><code>.*?</code></pre>", "", raw, flags=re.DOTALL).strip()

    # If the input didn't contain our expected HTML tags, escape it safely
    if not re.search(r"</?(?:b|i|code|pre|u|s|a)\b", compact, re.IGNORECASE):
        text = html.escape(compact, quote=False)
        return (text[:max_code_len] + "…") if len(text) > max_code_len else text

    def _trim_code(m: re.Match) -> str:
        inner_plain = html.unescape(m.group(1))
        inner_plain = " ".join(inner_plain.splitlines()).strip()
        if len(inner_plain) > max_code_len:
            inner_plain = inner_plain[: max_code_len - 1].rstrip() + "…"
        return f"<code>{html.escape(inner_plain, quote=False)}</code>"

    return re.sub(r"<code>(.*?)</code>", _trim_code, compact, flags=re.DOTALL)


def format_telegram_agent_summary(
    head: str,
    elapsed: float,
    exit_code: int,
    model_name: str,
    actions: Optional[List[str]] = None,
    response_md: str = "",
    error_text: str = "",
    ok: bool = True,
    max_actions: int = 6,
) -> str:
    """Builds a clean, readable Telegram HTML summary for completed agent runs."""
    emoji = "✅" if ok else "❌"
    parts: List[str] = [
        f"{emoji} <b>{html.escape(head, quote=False)}</b> · {elapsed:.1f}s · "
        f"exit {exit_code} · <code>{html.escape(model_name, quote=False)}</code>"
    ]

    formatted_actions = [
        format_telegram_action_item(a) for a in (actions or [])[:max_actions] if (a or "").strip()
    ]
    formatted_actions = [a for a in formatted_actions if a]
    if formatted_actions:
        parts.append("<b>Actions</b>\n" + "\n".join(f"• {a}" for a in formatted_actions))

    if response_md and response_md.strip():
        resp_html = markdown_to_telegram_html(response_md.strip())
        if resp_html:
            parts.append(f"<b>Response</b>\n{resp_html}")
    elif error_text and error_text.strip():
        short_err = error_text.strip()
        if len(short_err) > 1500:
            short_err = short_err[:1500] + "…"
        parts.append(f"<b>Error</b>\n<pre><code>{html.escape(short_err, quote=False)}</code></pre>")

    return "\n\n".join(parts)


def _strip_html_to_plain(html_text: str) -> str:
    no_tags = re.sub(r"</?(?:b|i|u|s|code|pre|blockquote|a)(?:\s+[^>]*)?>", "", html_text or "", flags=re.IGNORECASE)
    return html.unescape(no_tags)


def split_telegram_html_chunks(text: str, max_len: int = 4000) -> List[str]:
    """
    Splits an HTML-formatted Telegram message into chunks <= max_len while closing
    and reopening any open HTML tags across chunk boundaries.
    """
    raw = text or ""
    if len(raw) <= max_len:
        return [raw] if raw else []

    chunks: List[str] = []
    pos = 0
    open_tags: List[Tuple[str, str]] = []  # (tag_name_lower, full_open_tag)

    while pos < len(raw):
        reopen_prefix = "".join(full for _, full in open_tags)
        budget = max(200, max_len - len(reopen_prefix) - 64)
        if pos + budget >= len(raw):
            body = raw[pos:]
            pos = len(raw)
        else:
            slice_end = pos + budget
            # Prefer breaking on a double newline or single newline, avoiding inside a <tag>
            split_at = raw.rfind("\n\n", pos, slice_end)
            if split_at <= pos + budget // 3:
                split_at = raw.rfind("\n", pos, slice_end)
            if split_at <= pos + budget // 4:
                split_at = raw.rfind(" ", pos, slice_end)
            if split_at <= pos:
                split_at = slice_end
            # Avoid splitting in the middle of an HTML tag `<...>`
            last_lt = raw.rfind("<", pos, split_at)
            last_gt = raw.rfind(">", pos, split_at)
            if last_lt > last_gt and last_lt > pos:
                split_at = last_lt
            body = raw[pos:split_at]
            pos = split_at
            while pos < len(raw) and raw[pos] == "\n":
                pos += 1

        chunk = reopen_prefix + body
        # Update tag stack over `body` to compute close suffix & next reopen prefix
        for m in _TG_TAG_TOKEN_RE.finditer(body):
            is_close = bool(m.group(1))
            tname = m.group(2).lower()
            if not is_close:
                open_tags.append((tname, m.group(0)))
            else:
                for i in range(len(open_tags) - 1, -1, -1):
                    if open_tags[i][0] == tname:
                        open_tags.pop(i)
                        break

        close_suffix = "".join(f"</{tname}>" for tname, _ in reversed(open_tags))
        chunks.append((chunk + close_suffix).strip())

    return [c for c in chunks if c]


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

    def _post_send_message(self, text: str, parse_mode: Optional[str] = "HTML") -> Tuple[bool, str]:
        url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
        body: Dict[str, Any] = {
            "chat_id": self.allowed_user_id,
            "text": text,
            "disable_web_page_preview": True,
        }
        if parse_mode:
            body["parse_mode"] = parse_mode
        payload = json.dumps(body).encode("utf-8")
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
        except urllib.error.HTTPError as exc:
            err_body = ""
            try:
                err_body = exc.read().decode("utf-8", errors="replace")
            except Exception:
                pass
            if parse_mode and exc.code == 400 and ("parse entities" in err_body.lower() or "tag" in err_body.lower()):
                plain = _strip_html_to_plain(text)[:4090]
                return self._post_send_message(plain, parse_mode=None)
            return False, f"HTTP {exc.code}: {err_body or exc}"
        except Exception as exc:
            return False, f"Network Error: {exc}"

    def send_message(self, text: str) -> Tuple[bool, str]:
        """Sends an HTML formatted text message (safely chunked) to the primary Telegram user."""
        if not self.is_configured():
            return False, "Telegram credentials not configured in .env"

        chunks = split_telegram_html_chunks(text, max_len=4000)
        if not chunks:
            return True, "Delivered to Telegram"

        for chunk in chunks:
            ok, msg = self._post_send_message(chunk, parse_mode="HTML")
            if not ok:
                return False, msg
        return True, "Delivered to Telegram"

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
