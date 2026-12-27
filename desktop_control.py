#!/usr/bin/env python3
"""
desktop_control.py - Native Desktop Control for the Voice Agent
===============================================================
Pixel-perfect mouse, keyboard, application and window control on
Fedora / GNOME Wayland (and X11).

Backends
--------
  input : dotool  (recommended, uinput, works on Wayland)
          ydotool (uinput fallback)
          xdotool (X11 only)
  apps  : .desktop catalog + gtk-launch
  ui    : AT-SPI2 semantic bridge (atspi_bridge.py) -> click real buttons
  system: pactl, playerctl, loginctl, nmcli, portal screenshot

Everything is also exposed as a JSON CLI so the Antigravity agent (agy)
can compose arbitrary multi-step desktop actions:

    python3 desktop_control.py mouse move 500 300
    python3 desktop_control.py mouse click left --count 2
    python3 desktop_control.py keyboard type "hello world"
    python3 desktop_control.py keyboard key ctrl+c
    python3 desktop_control.py app open firefox
    python3 desktop_control.py element click "Save"
    python3 desktop_control.py doctor

Run `./setup_desktop_control.sh` once to grant /dev/uinput access.
"""

from __future__ import annotations

import argparse
import configparser
import glob
import json
import os
import re
import select
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

BASE_DIR = Path(__file__).resolve().parent
ATSPI_BRIDGE = BASE_DIR / "atspi_bridge.py"
SYSTEM_PYTHON = "/usr/bin/python3" if Path("/usr/bin/python3").exists() else "python3"
SCREENSHOT_DIR = Path("/tmp/madcoder_screenshots")

# Friendly key aliases -------------------------------------------------------
KEY_ALIASES = {
    "enter": "Return",
    "return": "Return",
    "esc": "Escape",
    "escape": "Escape",
    "tab": "Tab",
    "space": "space",
    "spacebar": "space",
    "backspace": "BackSpace",
    "delete": "Delete",
    "del": "Delete",
    "insert": "Insert",
    "home": "Home",
    "end": "End",
    "pageup": "Page_Up",
    "page_up": "Page_Up",
    "pagedown": "Page_Down",
    "page_down": "Page_Down",
    "up": "Up",
    "down": "Down",
    "left": "Left",
    "right": "Right",
    "printscreen": "Print",
    "print": "Print",
    "menu": "Menu",
    "pause": "Pause",
    "capslock": "Caps_Lock",
    "numlock": "Num_Lock",
    "super": "super",
    "meta": "super",
    "win": "super",
    "windows": "super",
    "ctrl": "ctrl",
    "control": "ctrl",
    "alt": "alt",
    "altgr": "altgr",
    "shift": "shift",
}

# Human hotkey names ---------------------------------------------------------
HOTKEYS = {
    "copy": "ctrl+c",
    "paste": "ctrl+v",
    "cut": "ctrl+x",
    "undo": "ctrl+z",
    "redo": "ctrl+shift+z",
    "select all": "ctrl+a",
    "selectall": "ctrl+a",
    "save": "ctrl+s",
    "save as": "ctrl+shift+s",
    "find": "ctrl+f",
    "find next": "ctrl+g",
    "new tab": "ctrl+t",
    "close tab": "ctrl+w",
    "reopen tab": "ctrl+shift+t",
    "new window": "ctrl+n",
    "close window": "alt+F4",
    "quit": "alt+F4",
    "fullscreen": "F11",
    "switch window": "alt+Tab",
    "next window": "alt+Tab",
    "previous window": "alt+shift+Tab",
    "switch app": "super+Tab",
    "minimize": "super+h",
    "maximize": "super+Up",
    "unmaximize": "super+Down",
    "restore": "super+Down",
    "show desktop": "super+d",
    "lock": "super+l",
    "lock screen": "super+l",
    "screenshot": "Print",
    "terminal": "ctrl+alt+t",
    "file manager": "super+e",
    "activities": "super",
    "settings": "super+i",
    "workspace left": "ctrl+alt+Left",
    "workspace right": "ctrl+alt+Right",
    "workspace up": "ctrl+alt+Up",
    "workspace down": "ctrl+alt+Down",
    "zoom in": "ctrl+plus",
    "zoom out": "ctrl+minus",
    "zoom reset": "ctrl+0",
}

APP_ALIASES = {
    "browser": ["browser", "web browser", "internet", "ব্রাউজার", "ইন্টারনেট"],
    "org.mozilla.firefox": ["firefox", "mozilla", "ফায়ারফক্স"],
    "com.microsoft.VSCode": ["code", "vscode", "vs code", "editor", "visual studio code", "কোড"],
    "org.gnome.Nautilus": ["files", "file manager", "nautilus", "folder", "ফাইল", "ফাইল ম্যানেজার"],
    "org.gnome.Terminal": ["terminal", "console", "shell", "টার্মিনাল", "কনসোল"],
    "org.gnome.TextEditor": ["text editor", "gedit", "editor", "টেক্সট এডিটর"],
    "org.gnome.Calculator": ["calculator", "calc", "ক্যালকুলেটর"],
    "org.gnome.Settings": ["settings", "control center", "system settings", "সেটিংস"],
    "org.gnome.Software": ["software", "app store", "store", "সফটওয়্যার"],
    "org.gnome.clocks": ["clock", "clocks", "alarm", "ঘড়ি"],
    "org.gnome.Calendar": ["calendar", "ক্যালেন্ডার"],
    "org.gnome.Music": ["music", "গান", "মিউজিক"],
    "org.gnome.Screenshot": ["screenshot tool"],
    "com.spotify.Client": ["spotify", "স্পটিফাই"],
    "org.telegram.desktop": ["telegram", "টেলিগ্রাম"],
    "com.discordapp.Discord": ["discord", "ডিসকর্ড"],
    "com.jetbrains.pycharm": ["pycharm", "পাইচার্ম"],
    "org.gnome.Evince": ["pdf", "document viewer", "evince"],
    "org.gnome.Loupe": ["image viewer", "photos", "loupe", "ছবি"],
}

# Friendly alias -> xrandr-independent defaults
VOLUME_STEP = "5%"


# ---------------------------------------------------------------------------
# Result helpers
# ---------------------------------------------------------------------------
def result(ok: bool = True, **kwargs) -> Dict[str, Any]:
    payload = {"ok": bool(ok)}
    payload.update(kwargs)
    return payload


def _norm_window(value: str) -> str:
    return re.sub(r"[^a-z0-9\u0980-\u09FF]+", " ", (value or "").lower()).strip()


def run_cmd(
    args: List[str],
    timeout: float = 8.0,
    input_text: Optional[str] = None,
    env: Optional[Dict[str, str]] = None,
) -> Tuple[int, str, str]:
    try:
        proc = subprocess.run(
            args,
            input=input_text,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=timeout,
            env={**os.environ, **(env or {})},
        )
        return proc.returncode, proc.stdout, proc.stderr
    except subprocess.TimeoutExpired:
        return 124, "", f"timeout after {timeout}s"
    except FileNotFoundError:
        return 127, "", f"command not found: {args[0]}"
    except Exception as exc:
        return 1, "", str(exc)


def get_screen_size() -> Tuple[int, int]:
    """Logical desktop size (falls back to common values)."""
    code, out, _ = run_cmd(["xrandr", "--current"], timeout=3)
    if code == 0:
        match = re.search(r"current\s+(\d+)\s*x\s*(\d+)", out)
        if match:
            return int(match.group(1)), int(match.group(2))
    try:
        width = int(os.getenv("DESKTOP_WIDTH", "0"))
        height = int(os.getenv("DESKTOP_HEIGHT", "0"))
        if width > 0 and height > 0:
            return width, height
    except ValueError:
        pass
    return 1920, 1080


# ---------------------------------------------------------------------------
# Input backends
# ---------------------------------------------------------------------------
class InputBackend:
    name = "none"
    available = False
    reason = "not initialized"

    def mouse_to(self, x: int, y: int) -> Dict[str, Any]:
        raise NotImplementedError

    def mouse_relative(self, dx: int, dy: int) -> Dict[str, Any]:
        raise NotImplementedError

    def click(self, button: str = "left", count: int = 1) -> Dict[str, Any]:
        raise NotImplementedError

    def button_down(self, button: str) -> Dict[str, Any]:
        raise NotImplementedError

    def button_up(self, button: str) -> Dict[str, Any]:
        raise NotImplementedError

    def scroll(self, amount: int, horizontal: bool = False) -> Dict[str, Any]:
        raise NotImplementedError

    def key(self, chord: str) -> Dict[str, Any]:
        raise NotImplementedError

    def type_text(self, text: str) -> Dict[str, Any]:
        raise NotImplementedError


class DotoolBackend(InputBackend):
    """
    Persistent `dotool` process. One long-running instance avoids the ~50ms
    uinput device registration cost on every command, so actions feel instant.
    """

    name = "dotool"

    # dotool uses Linux input key names, not XKB names. Map the aliases our
    # normalizer produces so Return/Escape/Super actually press something.
    _KEY_ALIASES = {
        "return": "enter",
        "escape": "esc",
        "del": "delete",
        "ins": "insert",
        "pgup": "pageup",
        "pgdn": "pagedown",
        "page_up": "pageup",
        "page_down": "pagedown",
        "print": "sysrq",
        "printscreen": "sysrq",
    }
    _MODIFIERS = {"ctrl", "alt", "shift", "super", "altgr"}
    _MODIFIER_KEYS = {
        "ctrl": "leftctrl",
        "alt": "leftalt",
        "shift": "leftshift",
        "super": "leftmeta",
        "meta": "leftmeta",
    }

    @classmethod
    def _dotool_chord(cls, chord: str) -> str:
        parts = [part for part in (chord or "").split("+") if part]
        if not parts:
            return chord
        mapped: List[str] = []
        for index, part in enumerate(parts):
            low = part.lower()
            is_last = index == len(parts) - 1
            if len(parts) > 1 and low in cls._MODIFIERS:
                mapped.append(low)
            elif len(parts) == 1 and low in cls._MODIFIER_KEYS:
                mapped.append(cls._MODIFIER_KEYS[low])
            else:
                mapped.append(cls._KEY_ALIASES.get(low, part))
        return "+".join(mapped)


    def __init__(self):
        self.proc: Optional[subprocess.Popen] = None
        self.available = shutil.which("dotool") is not None
        if not self.available:
            self.reason = "dotool is not installed (run setup_desktop_control.sh)"
        elif not os.access("/dev/uinput", os.W_OK):
            self.available = False
            self.reason = "no write access to /dev/uinput (run setup_desktop_control.sh)"
        else:
            self.reason = "ready"

    def _ensure(self) -> bool:
        if self.proc and self.proc.poll() is None:
            return True
        if not self.available:
            return False
        try:
            self.proc = subprocess.Popen(
                ["dotool"],
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                text=True,
                bufsize=1,
            )
            return True
        except Exception as exc:
            self.available = False
            self.reason = f"could not start dotool: {exc}"
            return False

    def _send(self, *lines: str, settle: float = 0.02) -> Dict[str, Any]:
        if not self._ensure():
            return result(False, error=self.reason, backend=self.name)
        try:
            for line in lines:
                self.proc.stdin.write(line + "\n")  # type: ignore[union-attr]
            self.proc.stdin.flush()  # type: ignore[union-attr]
            if settle:
                time.sleep(settle)
            return result(True, backend=self.name)
        except Exception as exc:
            self.proc = None
            return result(False, error=f"dotool write failed: {exc}", backend=self.name)

    def mouse_to(self, x: int, y: int) -> Dict[str, Any]:
        width, height = get_screen_size()
        px = max(0.0, min(1.0, x / max(width, 1)))
        py = max(0.0, min(1.0, y / max(height, 1)))
        return self._send(f"mouseto {px:.6f} {py:.6f}")

    def mouse_relative(self, dx: int, dy: int) -> Dict[str, Any]:
        return self._send(f"mousemove {int(dx)} {int(dy)}")

    def click(self, button: str = "left", count: int = 1) -> Dict[str, Any]:
        button = button if button in ("left", "middle", "right") else "left"
        count = max(1, min(int(count), 5))
        lines = [f"click {button}"] * count
        return self._send(*lines, settle=0.03 * count)

    def button_down(self, button: str) -> Dict[str, Any]:
        return self._send(f"buttondown {button}")

    def button_up(self, button: str) -> Dict[str, Any]:
        return self._send(f"buttonup {button}")

    def scroll(self, amount: int, horizontal: bool = False) -> Dict[str, Any]:
        action = "hwheel" if horizontal else "wheel"
        return self._send(f"{action} {int(amount)}")

    def key(self, chord: str) -> Dict[str, Any]:
        return self._send(f"key {self._dotool_chord(chord)}")

    def type_text(self, text: str) -> Dict[str, Any]:
        # dotool cannot type newlines or non-ASCII Unicode reliably.
        if any(ord(ch) > 127 for ch in text):
            return result(False, error="non-ascii text requires clipboard", backend=self.name)
        lines: List[str] = []
        for index, chunk in enumerate(text.split("\n")):
            if index:
                lines.append("key enter")
            if chunk:
                lines.append(f"type {chunk}")
        if not lines:
            return result(True, backend=self.name)
        return self._send(*lines, settle=min(0.2, 0.02 + len(text) * 0.001))


class YdotoolBackend(DotoolBackend):
    """Fallback using ydotool. Requires a running ydotoold daemon."""

    name = "ydotool"

    def __init__(self):
        self.proc = None
        self.available = shutil.which("ydotool") is not None
        self.socket = os.getenv("YDOTOOL_SOCKET", f"/run/user/{os.getuid()}/.ydotool_socket")
        self.reason = "ready" if self.available else "ydotool is not installed"
        if self.available and not os.path.exists(self.socket) and not os.getenv("YDOTOOL_SOCKET"):
            self.reason = "ydotoold socket not found"

    def _ensure(self) -> bool:
        return self.available

    def _send(self, *lines: str, settle: float = 0.02) -> Dict[str, Any]:
        return result(False, error="ydotool backend not implemented", backend=self.name)

    def mouse_to(self, x: int, y: int) -> Dict[str, Any]:
        code, _, err = run_cmd(["ydotool", "mousemove", "--absolute", "-x", str(x), "-y", str(y)])
        return result(code == 0, error=err.strip(), backend=self.name)

    def mouse_relative(self, dx: int, dy: int) -> Dict[str, Any]:
        code, _, err = run_cmd(["ydotool", "mousemove", "-x", str(dx), "-y", str(dy)])
        return result(code == 0, error=err.strip(), backend=self.name)

    def click(self, button: str = "left", count: int = 1) -> Dict[str, Any]:
        codes = {"left": "0xC0", "right": "0xC1", "middle": "0xC2"}
        args = ["ydotool", "click"]
        for _ in range(max(1, min(int(count), 5))):
            args.append(codes.get(button, "0xC0"))
        code, _, err = run_cmd(args)
        return result(code == 0, error=err.strip(), backend=self.name)


class XdotoolBackend(InputBackend):
    name = "xdotool"

    def __init__(self):
        self.available = bool(shutil.which("xdotool")) and os.getenv("DISPLAY") is not None
        self.reason = "ready" if self.available else "xdotool unavailable or not on X11"

    def _run(self, args: List[str]) -> Dict[str, Any]:
        code, _, err = run_cmd(["xdotool", *args])
        return result(code == 0, error=err.strip(), backend=self.name)

    def mouse_to(self, x: int, y: int) -> Dict[str, Any]:
        return self._run(["mousemove", str(x), str(y)])

    def mouse_relative(self, dx: int, dy: int) -> Dict[str, Any]:
        return self._run(["mousemove_relative", "--", str(dx), str(dy)])

    def click(self, button: str = "left", count: int = 1) -> Dict[str, Any]:
        nums = {"left": "1", "middle": "2", "right": "3"}
        return self._run(["click", "--repeat", str(max(1, count)), nums.get(button, "1")])

    def button_down(self, button: str) -> Dict[str, Any]:
        return self._run(["mousedown", {"left": "1", "middle": "2", "right": "3"}.get(button, "1")])

    def button_up(self, button: str) -> Dict[str, Any]:
        return self._run(["mouseup", {"left": "1", "middle": "2", "right": "3"}.get(button, "1")])

    def scroll(self, amount: int, horizontal: bool = False) -> Dict[str, Any]:
        button = "6" if amount > 0 else "7"
        if horizontal:
            button = "4" if amount < 0 else "5"
        return self._run(["click", "--repeat", str(abs(int(amount))), button])

    def key(self, chord: str) -> Dict[str, Any]:
        return self._run(["key", chord])

    def type_text(self, text: str) -> Dict[str, Any]:
        return self._run(["type", "--delay", "12", "--", text])


def get_input_backend() -> InputBackend:
    forced = os.getenv("DESKTOP_INPUT_BACKEND", "").strip().lower()
    candidates = {
        "dotool": DotoolBackend,
        "ydotool": YdotoolBackend,
        "xdotool": XdotoolBackend,
    }
    if forced in candidates:
        return candidates[forced]()
    for key in ("dotool", "ydotool", "xdotool"):
        backend = candidates[key]()
        if backend.available:
            return backend
    return DotoolBackend()


# ---------------------------------------------------------------------------
# AT-SPI bridge
# ---------------------------------------------------------------------------
class AtspiBridge:
    """
    Talks to atspi_bridge.py over a persistent JSON-lines pipe. Starting the
    system Python + pyatspi takes seconds; keeping it warm makes element
    lookups and clicks feel instant.
    """

    def __init__(self):
        self.available = ATSPI_BRIDGE.exists()
        self.last_error = "" if self.available else "atspi_bridge.py missing"
        self._proc: Optional[subprocess.Popen] = None
        self._lock = threading.Lock()
        self._persistent = True

    def _stop(self) -> None:
        proc, self._proc = self._proc, None
        if proc is None:
            return
        try:
            proc.kill()
        except Exception:
            pass
        try:
            proc.wait(timeout=1)
        except Exception:
            pass

    def _ensure(self) -> bool:
        if self._proc is not None and self._proc.poll() is None:
            return True
        self._stop()
        try:
            self._proc = subprocess.Popen(
                [SYSTEM_PYTHON, str(ATSPI_BRIDGE), "--server"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                bufsize=1,
            )
            return True
        except Exception as exc:
            self.last_error = f"could not start AT-SPI bridge: {exc}"
            self._persistent = False
            return False

    def warm(self) -> bool:
        """Start the bridge ahead of the first command."""
        if not self.available:
            return False
        with self._lock:
            return self._ensure()

    def _call_persistent(self, payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        if not self._ensure():
            return None
        try:
            self._proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")  # type: ignore[union-attr]
            self._proc.stdin.flush()  # type: ignore[union-attr]
            ready, _, _ = select.select([self._proc.stdout], [], [], 10)
            if not ready:
                self._stop()
                return result(False, error="AT-SPI query timed out")
            raw = self._proc.stdout.readline()  # type: ignore[union-attr]
            if not raw:
                self._stop()
                return None
            data = json.loads(raw.strip() or "{}")
            return data if isinstance(data, dict) else result(False, error="invalid atspi response")
        except Exception as exc:
            self._stop()
            self.last_error = f"AT-SPI pipe error: {exc}"
            return None

    def _call_once(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        try:
            proc = subprocess.run(
                [SYSTEM_PYTHON, str(ATSPI_BRIDGE)],
                input=json.dumps(payload, ensure_ascii=False),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=15,
            )
            if proc.returncode != 0:
                return result(False, error=proc.stderr.strip() or "atspi bridge failed")
            data = json.loads(proc.stdout.strip() or "{}")
            if not isinstance(data, dict):
                return result(False, error="invalid atspi response")
            return data
        except subprocess.TimeoutExpired:
            return result(False, error="AT-SPI query timed out")
        except Exception as exc:
            return result(False, error=f"AT-SPI error: {exc}")

    def call(self, op: str, **payload) -> Dict[str, Any]:
        if not self.available:
            return result(False, error=self.last_error)
        payload["op"] = op
        with self._lock:
            if self._persistent:
                data = self._call_persistent(payload)
                if data is not None:
                    return data
                # The long-lived process died; fall back to one-shot mode.
                self._persistent = False
            return self._call_once(payload)

    def close(self) -> None:
        with self._lock:
            self._stop()


# ---------------------------------------------------------------------------
# Application catalog
# ---------------------------------------------------------------------------
@dataclass
class AppEntry:
    desktop_id: str
    name: str
    generic_name: str = ""
    comment: str = ""
    exec_line: str = ""
    keywords: List[str] = field(default_factory=list)
    terminal: bool = False
    categories: List[str] = field(default_factory=list)
    path: str = ""
    icon: str = ""

    @property
    def searchable(self) -> str:
        return " ".join(
            [self.name, self.generic_name, self.comment, " ".join(self.keywords), self.desktop_id]
        ).lower()


class AppCatalog:
    def __init__(self):
        self.entries: List[AppEntry] = []
        self._loaded_at = 0.0
        self.reload()

    def reload(self) -> None:
        found: Dict[str, AppEntry] = {}
        directories = [
            "/usr/share/applications",
            "/usr/local/share/applications",
            os.path.expanduser("~/.local/share/applications"),
            "/var/lib/flatpak/exports/share/applications",
            os.path.expanduser("~/.local/share/flatpak/exports/share/applications"),
        ]
        for directory in directories:
            for path in glob.glob(os.path.join(directory, "*.desktop")):
                entry = self._parse(path)
                if entry:
                    found[entry.desktop_id] = entry
        self.entries = sorted(found.values(), key=lambda item: item.name.lower())
        self._loaded_at = time.time()

    @staticmethod
    def _parse(path: str) -> Optional[AppEntry]:
        try:
            parser = configparser.RawConfigParser(interpolation=None, strict=False)
            parser.read(path, encoding="utf-8")
        except Exception:
            return None
        section = "Desktop Entry"
        if not parser.has_section(section):
            return None
        try:
            if parser.get(section, "Type", fallback="Application") != "Application":
                return None
            if parser.getboolean(section, "NoDisplay", fallback=False):
                return None
            name = parser.get(section, "Name", fallback="").strip()
            if not name:
                return None
            keywords_raw = parser.get(section, "Keywords", fallback="")
            keywords = [
                item.strip()
                for item in re.split(r"[;,]", keywords_raw)
                if item.strip() and not re.search(r"[\u0980-\u09FF]", item)
            ]
            categories = [
                item.strip()
                for item in re.split(r"[;,]", parser.get(section, "Categories", fallback=""))
                if item.strip()
            ]
            return AppEntry(
                desktop_id=os.path.basename(path).removesuffix(".desktop"),
                name=name,
                generic_name=parser.get(section, "GenericName", fallback="").strip(),
                comment=parser.get(section, "Comment", fallback="").strip(),
                exec_line=parser.get(section, "Exec", fallback="").strip(),
                keywords=keywords,
                terminal=parser.getboolean(section, "Terminal", fallback=False),
                categories=categories,
                path=path,
                icon=parser.get(section, "Icon", fallback="").strip(),
            )
        except Exception:
            return None

    def default_browser_id(self) -> str:
        code, out, _ = run_cmd(["xdg-settings", "get", "default-web-browser"], timeout=3)
        if code == 0 and out.strip():
            return out.strip().removesuffix(".desktop")
        return ""

    def find(self, query: str) -> Optional[AppEntry]:
        entry = self._find_once(query)
        if entry:
            return entry
        low = (query or "").strip().lower()
        # Bengali locative suffix: "কোডে" -> "কোড", "টার্মিনালে" -> "টার্মিনাল"
        stripped = re.sub(r"(?:তে|ে)$", "", low)
        if stripped and stripped != low:
            return self._find_once(stripped)
        return None

    def _find_once(self, query: str) -> Optional[AppEntry]:
        q = re.sub(r"\s+", " ", (query or "").strip()).lower()
        if not q:
            return None
        q = re.sub(r"^(open|launch|start|run|show)\s+", "", q).strip()
        q = re.sub(r"\s+(app|application)$", "", q).strip()

        # Exact desktop id / name
        for entry in self.entries:
            if q in (entry.desktop_id.lower(), entry.name.lower()):
                return entry

        # Alias table (supports Bengali)
        for desktop_hint, aliases in APP_ALIASES.items():
            if q in aliases or any(alias in q for alias in aliases):
                if desktop_hint == "browser":
                    browser_id = self.default_browser_id()
                    for entry in self.entries:
                        if browser_id and entry.desktop_id == browser_id:
                            return entry
                    for entry in self.entries:
                        if "webbrowser" in entry.categories or "browser" in entry.searchable:
                            return entry
                else:
                    for entry in self.entries:
                        if entry.desktop_id == desktop_hint:
                            return entry
                    for entry in self.entries:
                        if desktop_hint.lower() in entry.desktop_id.lower():
                            return entry

        # Fuzzy: all query tokens must appear in the searchable text
        tokens = [token for token in q.split() if token]
        scored: List[Tuple[int, AppEntry]] = []
        for entry in self.entries:
            text = entry.searchable
            if all(token in text for token in tokens):
                score = 0
                if entry.name.lower().startswith(q):
                    score += 50
                if q in entry.name.lower():
                    score += 30
                if "utility" in [category.lower() for category in entry.categories]:
                    score -= 5
                scored.append((score, entry))
        if scored:
            scored.sort(key=lambda item: (-item[0], len(item[1].name)))
            return scored[0][1]
        return None

    def suggest(self, query: str, limit: int = 5) -> List[str]:
        tokens = set((query or "").lower().split())
        scored = []
        for entry in self.entries:
            overlap = len(tokens & set(entry.name.lower().split()))
            if overlap:
                scored.append((overlap, entry.name))
        scored.sort(reverse=True)
        return [name for _, name in scored[:limit]]


# ---------------------------------------------------------------------------
# Main controller
# ---------------------------------------------------------------------------
class DesktopController:
    def __init__(self, input_backend: Optional[InputBackend] = None):
        self.input = input_backend or get_input_backend()
        self.atspi = AtspiBridge()
        self.apps = AppCatalog()
        self._focus_hint: Tuple[str, float] = ("", 0.0)

    def _remember_focus(self, label: str) -> None:
        self._focus_hint = ((label or "").lower(), time.time())

    # -- mouse ------------------------------------------------------------
    def move_mouse(self, x: int, y: int, smooth: bool = True) -> Dict[str, Any]:
        """Move to absolute coordinates. Smooth mode glides the cursor."""
        width, height = get_screen_size()
        x = max(0, min(int(x), width - 1))
        y = max(0, min(int(y), height - 1))
        if not smooth:
            return self.input.mouse_to(x, y)
        # dotool mouseto lands instantly; glide in relative steps instead.
        current = self._cursor_position()
        if current is None:
            moved = self.input.mouse_to(x, y)
            moved.update(x=x, y=y, mode="absolute")
            return moved
        cx, cy = current
        steps = 14
        moved = result(True, backend=self.input.name)
        for index in range(1, steps + 1):
            nx = cx + (x - cx) * index / steps
            ny = cy + (y - cy) * index / steps
            moved = self.input.mouse_to(int(nx), int(ny))
            if not moved.get("ok"):
                return moved
            time.sleep(0.008)
        moved.update(x=x, y=y, mode="glide")
        return moved

    def _cursor_position(self) -> Optional[Tuple[int, int]]:
        """Best-effort cursor position (X11/XWayland only)."""
        if not shutil.which("xdotool") or not os.getenv("DISPLAY"):
            return None
        code, out, _ = run_cmd(["xdotool", "getmouselocation", "--shell"], timeout=2)
        if code != 0:
            return None
        values = dict(
            line.split("=", 1) for line in out.strip().splitlines() if "=" in line
        )
        try:
            return int(values["X"]), int(values["Y"])
        except (KeyError, ValueError):
            return None

    def move_mouse_relative(self, dx: int, dy: int) -> Dict[str, Any]:
        return self.input.mouse_relative(dx, dy)

    def click(self, button: str = "left", count: int = 1, x: Optional[int] = None, y: Optional[int] = None) -> Dict[str, Any]:
        if x is not None and y is not None:
            self.move_mouse(x, y, smooth=False)
        return self.input.click(button, count)

    def click_element(self, name: str, app: Optional[str] = None, role: Optional[str] = None, count: int = 1) -> Dict[str, Any]:
        found = self.atspi.call("click", name=name, app=app, role=role)
        if not found.get("ok"):
            return found
        if found.get("fallback_click"):
            x, y = found["fallback_click"]
            self.move_mouse(x, y, smooth=False)
            time.sleep(0.05)
            click_result = self.input.click("left", max(1, int(count)))
            click_result["method"] = "coordinates"
            click_result["element"] = found.get("element")
            return click_result
        if count > 1:
            # The accessibility action already fired once; add the rest.
            for _ in range(count - 1):
                time.sleep(0.08)
                self.atspi.call("click", name=name, app=app, role=role)
        return found

    def drag(self, x1: int, y1: int, x2: int, y2: int, button: str = "left") -> Dict[str, Any]:
        self.move_mouse(x1, y1, smooth=False)
        time.sleep(0.08)
        self.input.button_down(button)
        time.sleep(0.08)
        current_x, current_y = x1, y1
        steps = 18
        for index in range(1, steps + 1):
            nx = int(x1 + (x2 - x1) * index / steps)
            ny = int(y1 + (y2 - y1) * index / steps)
            self.input.mouse_relative(nx - current_x, ny - current_y)
            current_x, current_y = nx, ny
            time.sleep(0.012)
        self.input.button_up(button)
        return result(True, backend=self.input.name, from_xy=[x1, y1], to_xy=[x2, y2])

    def drag_to(self, x2: int, y2: int, button: str = "left") -> Dict[str, Any]:
        current = self._cursor_position()
        if current is None:
            return result(False, error="current cursor position is unknown on this compositor")
        return self.drag(current[0], current[1], x2, y2, button)

    def scroll(self, amount: int, x: Optional[int] = None, y: Optional[int] = None) -> Dict[str, Any]:
        if x is not None and y is not None:
            self.move_mouse(x, y, smooth=False)
        return self.input.scroll(amount)

    # -- keyboard ---------------------------------------------------------
    def normalize_chord(self, chord: str) -> str:
        chord = (chord or "").strip()
        lower = chord.lower()
        if lower in HOTKEYS:
            return HOTKEYS[lower]
        parts = [part.strip() for part in chord.split("+") if part.strip()]
        normalized: List[str] = []
        for part in parts:
            low = part.lower()
            if low in KEY_ALIASES:
                normalized.append(KEY_ALIASES[low])
            elif re.fullmatch(r"f\d{1,2}", low):
                normalized.append(low.upper())
            elif low in ("plus", "+"):
                normalized.append("shift+equal")
            elif low == "minus":
                normalized.append("minus")
            elif len(part) == 1:
                normalized.append(part)
            else:
                normalized.append(part)
        return "+".join(normalized)

    def press_keys(self, chord: str) -> Dict[str, Any]:
        return self.input.key(self.normalize_chord(chord))

    def type_text(self, text: str, paste: Optional[bool] = None) -> Dict[str, Any]:
        if not text:
            return result(True)
        use_clipboard = paste
        if use_clipboard is None:
            use_clipboard = any(ord(ch) > 127 for ch in text) or len(text) > 120 or "\n" in text
        if use_clipboard:
            return self._paste_text(text)
        typed = self.input.type_text(text)
        if typed.get("ok"):
            return typed
        return self._paste_text(text)

    def _focused_is_terminal(self) -> bool:
        windows = self.atspi.call("windows")
        for window in windows.get("windows", []):
            app = window.get("app", "")
            if window.get("active") and "gnome-shell" not in app.lower():
                label = f"{app} {window.get('name', '')}"
                self._remember_focus(label)
                return "terminal" in label.lower()
        # GNOME's AT-SPI state can report the shell as active while a terminal
        # really has focus. Fall back to the last app we focused ourselves.
        hint, stamp = self._focus_hint
        if hint and (time.time() - stamp) < 30:
            return "terminal" in hint
        return False

    @staticmethod
    def _wl_copy(text: str) -> bool:
        """Copy text without waiting on wl-copy's forked clipboard daemon."""
        try:
            proc = subprocess.run(
                ["wl-copy", "--", text],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=3,
            )
            return proc.returncode == 0
        except Exception:
            return False

    def _paste_text(self, text: str) -> Dict[str, Any]:
        if not shutil.which("wl-copy"):
            return result(False, error="clipboard tool wl-copy not found")
        previous = None
        if shutil.which("wl-paste"):
            code, out, _ = run_cmd(["wl-paste", "--no-newline"], timeout=2)
            if code == 0:
                previous = out
        if not self._wl_copy(text):
            return result(False, error="clipboard copy failed")
        time.sleep(0.08)
        chord = "ctrl+shift+v" if self._focused_is_terminal() else "ctrl+v"
        paste_result = self.input.key(chord)
        time.sleep(0.25)
        if previous is not None:
            self._wl_copy(previous)
        paste_result["method"] = f"clipboard:{chord}"
        return paste_result

    # -- applications -----------------------------------------------------
    def open_app(self, name: str, args: Optional[List[str]] = None, wait: float = 0.0) -> Dict[str, Any]:
        entry = self.apps.find(name)
        if not entry:
            if shutil.which(name.split()[0]):
                command = name.split() + list(args or [])
                try:
                    proc = subprocess.Popen(command, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    self._remember_focus(name)
                    return result(True, app=name, method="command", pid=proc.pid)
                except Exception as exc:
                    return result(False, error=str(exc))
            return result(
                False,
                error=f"I couldn't find an app called '{name}'.",
                suggestions=self.apps.suggest(name),
            )
        command = ["gtk-launch", entry.desktop_id] + list(args or [])
        try:
            proc = subprocess.Popen(
                command,
                start_new_session=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except Exception as exc:
            return result(False, error=f"launch failed: {exc}")
        if wait > 0:
            time.sleep(wait)
        self._remember_focus(entry.name)
        return result(
            True,
            app=entry.name,
            desktop_id=entry.desktop_id,
            pid=proc.pid,
            method="gtk-launch",
        )

    def list_apps(self) -> Dict[str, Any]:
        running = self.atspi.call("apps")
        return result(
            True,
            installed=[{"name": entry.name, "id": entry.desktop_id} for entry in self.apps.entries],
            running=running.get("apps", []),
        )

    def open_path(self, path: str) -> Dict[str, Any]:
        raw = (path or "").strip().strip("\"'")
        raw = os.path.expandvars(os.path.expanduser(raw))
        candidates = [raw]
        if not os.path.isabs(raw):
            candidates.extend(
                str(Path.home() / raw),
                str(Path.home() / raw.capitalize()),
                str(Path.home() / "Desktop" / raw),
                str(Path.home() / "Documents" / raw),
                str(Path.home() / "Downloads" / raw),
            )
        target = next((item for item in candidates if os.path.exists(item)), None)
        if not target:
            return result(False, error=f"could not find '{path}'")
        code, _, err = run_cmd(["gio", "open", target], timeout=8)
        return result(code == 0, path=target, method="gio open", error=err.strip())

    def list_windows(self) -> Dict[str, Any]:
        return self.atspi.call("windows")

    def focus_window(self, name: str, app: Optional[str] = None) -> Dict[str, Any]:
        if app:
            activated = self.atspi.call("activate_app", name=app)
            if activated.get("ok"):
                return activated
        return self.atspi.call("activate_window", name=name, app=app)

    def focus_app(self, name: str) -> Dict[str, Any]:
        entry = self.apps.find(name)
        lookup = entry.name if entry else name
        before = self._active_window()
        activated = self.atspi.call("activate_app", name=lookup)
        time.sleep(0.3)
        after = self._active_window()
        if activated.get("ok") and after and (after != before or _norm_window(lookup) in _norm_window(after)):
            self._remember_focus(lookup)
            return result(True, app=lookup, method="atspi", active=after)
        # Wayland: GNOME's overview search is a reliable focus/raise path.
        if self.input.available:
            if self._overview_focus(lookup):
                self._remember_focus(lookup)
                return result(True, app=lookup, method="overview")
        return result(False, error=f"could not focus '{name}'")

    def _active_window(self) -> str:
        for window in self.list_windows().get("windows", []):
            if window.get("active"):
                return f"{window.get('app', '')} {window.get('name', '')}"
        return ""

    def _overview_focus(self, name: str) -> bool:
        """Super -> type app name -> Enter (works on GNOME Wayland)."""
        try:
            self.input.key("super")
            time.sleep(0.45)
            ok = self.type_text(name, paste=False)
            time.sleep(0.6)
            self.input.key("Return")
            time.sleep(0.5)
            return bool(ok.get("ok"))
        except Exception:
            return False

    def close_app(self, name: str, force: bool = False) -> Dict[str, Any]:
        entry = self.apps.find(name)
        lookup = entry.name if entry else name
        windows = self.atspi.call("windows")
        targets = [
            window
            for window in windows.get("windows", [])
            if _norm_window(lookup) in _norm_window(window.get("app", ""))
            or _norm_window(lookup) in _norm_window(window.get("name", ""))
        ]
        for window in targets:
            closed = self.atspi.call(
                "close_window",
                name=window.get("name", ""),
                app=window.get("app", ""),
            )
            if closed.get("ok"):
                return result(True, app=window.get("app"), method="atspi")
        if targets:
            self.focus_window(targets[0].get("name", ""), targets[0].get("app"))
            time.sleep(0.2)
            if self.input.available:
                self.input.key("alt+F4")
                return result(True, app=targets[0].get("app"), method="alt+F4")
        if force and entry and entry.exec_line:
            executable = entry.exec_line.split()[0].lstrip("/")
            code, _, err = run_cmd(["pkill", "-TERM", "-f", executable], timeout=4)
            return result(code == 0, app=lookup, method="pkill", error=err.strip())
        return result(False, error=f"'{name}' does not appear to be open.")

    def switch_workspace(self, direction: Optional[str] = None, index: Optional[int] = None) -> Dict[str, Any]:
        if not self.input.available:
            return result(False, error="workspace switching needs keyboard control (run setup_desktop_control.sh)")
        if index is not None:
            # Go to the first workspace, then step right to the requested one.
            for _ in range(10):
                self.input.key("ctrl+alt+Left")
                time.sleep(0.12)
            for _ in range(max(0, min(int(index) - 1, 9))):
                self.input.key("ctrl+alt+Right")
                time.sleep(0.18)
            return result(True, workspace=index)
        chord = "ctrl+alt+Right" if (direction or "right").lower() in ("right", "next", "down") else "ctrl+alt+Left"
        self.input.key(chord)
        return result(True, direction=direction or "right")

    # -- system -----------------------------------------------------------
    def volume(self, action: str = "status") -> Dict[str, Any]:
        action = action.lower().strip()
        if action in ("up", "raise", "+"):
            code, _, err = run_cmd(["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"+{VOLUME_STEP}"])
        elif action in ("down", "lower", "-"):
            code, _, err = run_cmd(["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"-{VOLUME_STEP}"])
        elif action in ("mute", "unmute", "toggle"):
            code, _, err = run_cmd(["pactl", "set-sink-mute", "@DEFAULT_SINK@", "toggle"])
        else:
            code, err = 0, ""
        info_code, info, _ = run_cmd(["pactl", "get-sink-volume", "@DEFAULT_SINK@"], timeout=3)
        mute_code, mute, _ = run_cmd(["pactl", "get-sink-mute", "@DEFAULT_SINK@"], timeout=3)
        percent = 0
        match = re.search(r"(\d+)%", info)
        if match:
            percent = int(match.group(1))
        muted = "yes" in mute.lower()
        return result(code == 0, action=action, volume=percent, muted=muted, error=err.strip())

    def media(self, action: str) -> Dict[str, Any]:
        mapping = {
            "play": "play",
            "pause": "pause",
            "play-pause": "play-pause",
            "playpause": "play-pause",
            "toggle": "play-pause",
            "next": "next",
            "previous": "previous",
            "prev": "previous",
            "stop": "stop",
        }
        command = mapping.get(action.lower().strip())
        if not command:
            return result(False, error=f"unknown media action '{action}'")
        if not shutil.which("playerctl"):
            return result(False, error="playerctl is not installed")
        code, out, err = run_cmd(["playerctl", command], timeout=4)
        status = ""
        if code == 0:
            _, status, _ = run_cmd(["playerctl", "status"], timeout=2)
        return result(code == 0, action=command, status=status.strip(), error=err.strip())

    def lock_screen(self) -> Dict[str, Any]:
        code, _, err = run_cmd(["loginctl", "lock-session"], timeout=4)
        return result(code == 0, error=err.strip())

    def notify(self, text: str, title: str = "MadCoder") -> Dict[str, Any]:
        code, _, err = run_cmd(
            [
                "gdbus", "call", "--session",
                "--dest", "org.freedesktop.Notifications",
                "--object-path", "/org/freedesktop/Notifications",
                "--method", "org.freedesktop.Notifications.Notify",
                title, "0", "", "MadCoder", text, "[]", "{}", "4000",
            ],
            timeout=4,
        )
        return result(code == 0, error=err.strip())

    def wifi(self, action: str = "status") -> Dict[str, Any]:
        action = action.lower().strip()
        if action in ("on", "off"):
            code, _, err = run_cmd(["nmcli", "radio", "wifi", action], timeout=8)
            return result(code == 0, action=action, error=err.strip())
        code, out, _ = run_cmd(["nmcli", "-t", "-f", "WIFI", "radio"], timeout=3)
        enabled = "enabled" in out.lower()
        return result(code == 0, wifi=enabled)

    def battery(self) -> Dict[str, Any]:
        batteries = glob.glob("/sys/class/power_supply/BAT*")
        if not batteries:
            return result(False, error="no battery detected")
        capacity_path = Path(batteries[0]) / "capacity"
        status_path = Path(batteries[0]) / "status"
        try:
            capacity = int(capacity_path.read_text().strip())
        except Exception:
            capacity = -1
        try:
            status = status_path.read_text().strip()
        except Exception:
            status = ""
        return result(True, percent=capacity, status=status)

    def screenshot(self) -> Dict[str, Any]:
        SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
        timestamp = time.strftime("%Y%m%d-%H%M%S")
        target = SCREENSHOT_DIR / f"screen-{timestamp}.png"

        # 1. grim (wlroots compositors)
        if shutil.which("grim"):
            code, _, err = run_cmd(["grim", str(target)], timeout=5)
            if code == 0 and target.exists():
                return result(True, path=str(target), method="grim")

        # 2. xdg-desktop-portal (GNOME asks for permission the first time)
        code, out, err = run_cmd(
            [
                "gdbus", "call", "--session",
                "--dest", "org.freedesktop.portal.Desktop",
                "--object-path", "/org/freedesktop/portal/desktop",
                "--method", "org.freedesktop.portal.Screenshot.Screenshot",
                "", '{"interactive": <false>, "modal": <false>}',
            ],
            timeout=10,
        )
        if code == 0:
            match = re.search(r"file://([^'\"]+)", out)
            if match:
                source = Path(match.group(1))
                if source.exists():
                    shutil.copy2(source, target)
                    return result(True, path=str(target), method="portal")

        # 3. gnome-screenshot (legacy)
        if shutil.which("gnome-screenshot"):
            code, _, err = run_cmd(["gnome-screenshot", "-f", str(target)], timeout=6)
            if code == 0 and target.exists():
                return result(True, path=str(target), method="gnome-screenshot")

        return result(
            False,
            error="Screenshot needs permission on GNOME Wayland. "
            "Enable it once in the desktop prompt, or use the browser screenshot command.",
            hint="portal",
        )

    def describe_screen(self) -> Dict[str, Any]:
        """A textual snapshot the AI can reason about."""
        windows = self.atspi.call("windows")
        focused = self.atspi.call("focused")
        return result(
            True,
            screen=get_screen_size(),
            windows=windows.get("windows", [])[:12],
            focused=focused.get("element"),
            input_backend=self.input.name,
            input_ready=self.input.available,
        )

    # -- capability report ------------------------------------------------
    def doctor(self) -> Dict[str, Any]:
        apps = self.atspi.call("apps")
        atspi_ok = bool(apps.get("ok"))
        screen = get_screen_size()
        backend = self.input
        ready = bool(backend.available and atspi_ok)
        fixes: List[str] = []
        if not backend.available:
            fixes.append("Run ./setup_desktop_control.sh once (installs dotool and grants /dev/uinput).")
        if not atspi_ok:
            fixes.append("AT-SPI bridge failed; check that at-spi2-core is installed and the session bus is available.")
        return result(
            ready,
            session=os.getenv("XDG_SESSION_TYPE", "unknown"),
            desktop=os.getenv("XDG_CURRENT_DESKTOP", "unknown"),
            screen={"width": screen[0], "height": screen[1]},
            input={
                "backend": backend.name,
                "available": backend.available,
                "reason": backend.reason,
            },
            atspi={"available": atspi_ok, "apps": len(apps.get("apps", []))},
            screenshot=bool(shutil.which("grim") or shutil.which("gnome-screenshot")),
            apps_known=len(self.apps.entries),
            fixes=fixes,
        )


# Module-level singleton (voice orchestrator uses this)
_controller: Optional[DesktopController] = None


def get_controller() -> DesktopController:
    global _controller
    if _controller is None:
        _controller = DesktopController()
    return _controller


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="MadCoder desktop control")
    parser.add_argument("--human", action="store_true", help="human-readable output")
    sub = parser.add_subparsers(dest="area", required=True)

    mouse = sub.add_parser("mouse", help="mouse control")
    mouse_sub = mouse.add_subparsers(dest="action", required=True)
    move = mouse_sub.add_parser("move")
    move.add_argument("x", type=int)
    move.add_argument("y", type=int)
    move.add_argument("--instant", action="store_true")
    rel = mouse_sub.add_parser("move-rel")
    rel.add_argument("dx", type=int)
    rel.add_argument("dy", type=int)
    click = mouse_sub.add_parser("click")
    click.add_argument("button", nargs="?", default="left", choices=["left", "right", "middle"])
    click.add_argument("--count", type=int, default=1)
    click.add_argument("--x", type=int)
    click.add_argument("--y", type=int)
    drag = mouse_sub.add_parser("drag")
    drag.add_argument("x1", type=int)
    drag.add_argument("y1", type=int)
    drag.add_argument("x2", type=int)
    drag.add_argument("y2", type=int)
    scroll = mouse_sub.add_parser("scroll")
    scroll.add_argument("amount", type=int, help="positive = up, negative = down")
    scroll.add_argument("--x", type=int)
    scroll.add_argument("--y", type=int)

    keyboard = sub.add_parser("keyboard", help="keyboard control")
    keyboard_sub = keyboard.add_subparsers(dest="action", required=True)
    type_cmd = keyboard_sub.add_parser("type")
    type_cmd.add_argument("text")
    type_cmd.add_argument("--paste", action="store_true")
    key_cmd = keyboard_sub.add_parser("key")
    key_cmd.add_argument("chord", help="e.g. ctrl+c, Return, alt+Tab")

    app = sub.add_parser("app", help="application control")
    app_sub = app.add_subparsers(dest="action", required=True)
    app_sub.add_parser("list")
    open_cmd = app_sub.add_parser("open")
    open_cmd.add_argument("name")
    open_cmd.add_argument("--wait", type=float, default=0.0)
    close_cmd = app_sub.add_parser("close")
    close_cmd.add_argument("name")
    close_cmd.add_argument("--force", action="store_true")
    focus_cmd = app_sub.add_parser("focus")
    focus_cmd.add_argument("name")

    window = sub.add_parser("window", help="window control")
    window_sub = window.add_subparsers(dest="action", required=True)
    window_sub.add_parser("list")
    focus_win = window_sub.add_parser("focus")
    focus_win.add_argument("name")
    window_sub.add_parser("describe")

    element = sub.add_parser("element", help="AT-SPI element control")
    element_sub = element.add_subparsers(dest="action", required=True)
    find_cmd = element_sub.add_parser("find")
    find_cmd.add_argument("name")
    find_cmd.add_argument("--app")
    find_cmd.add_argument("--role")
    click_el = element_sub.add_parser("click")
    click_el.add_argument("name")
    click_el.add_argument("--app")
    click_el.add_argument("--role")
    type_el = element_sub.add_parser("type")
    type_el.add_argument("name")
    type_el.add_argument("text")
    type_el.add_argument("--app")

    system = sub.add_parser("system", help="system actions")
    system_sub = system.add_subparsers(dest="action", required=True)
    volume = system_sub.add_parser("volume")
    volume.add_argument("value", nargs="?", default="status", choices=["up", "down", "mute", "toggle", "status"])
    media = system_sub.add_parser("media")
    media.add_argument("value", choices=["play", "pause", "play-pause", "next", "previous", "stop"])
    system_sub.add_parser("lock")
    system_sub.add_parser("screenshot")
    system_sub.add_parser("battery")
    wifi = system_sub.add_parser("wifi")
    wifi.add_argument("value", nargs="?", default="status", choices=["on", "off", "status"])
    notify = system_sub.add_parser("notify")
    notify.add_argument("text")

    sub.add_parser("doctor", help="capability report")
    sub.add_parser("apps", help="list installed and running apps")

    return parser


def _human_doctor(payload: Dict[str, Any]) -> str:
    ok = payload.get("ok", False)
    input_info = payload.get("input") or {}
    atspi = payload.get("atspi") or {}
    screen = payload.get("screen") or {}
    lines = [
        "✅ Desktop control is ready" if ok else "⚠️ Desktop control needs attention",
        f"   Session   : {payload.get('session', 'unknown')} ({payload.get('desktop', 'unknown')})",
        f"   Screen    : {screen.get('width', '?')}x{screen.get('height', '?')}",
        f"   Input     : {input_info.get('backend', 'none')} — {input_info.get('reason', '')}",
        f"   AT-SPI    : {'available' if atspi.get('available') else 'unavailable'}"
        + (f" ({atspi.get('apps')} apps)" if atspi.get("apps") is not None else ""),
        f"   Screenshot: {'yes' if payload.get('screenshot') else 'no'}",
        f"   Apps      : {payload.get('apps_known', 0)} known",
    ]
    fixes = payload.get("fixes") or []
    if fixes:
        lines.append("   Fixes needed:")
        lines.extend(f"     - {fix}" for fix in fixes)
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    # --human is accepted anywhere on the command line.
    human_output = "--human" in raw_argv
    raw_argv = [item for item in raw_argv if item != "--human"]
    parser = _build_parser()
    args = parser.parse_args(raw_argv)
    args.human = human_output
    controller = get_controller()

    if args.area == "doctor":
        payload = controller.doctor()
    elif args.area == "apps":
        payload = controller.list_apps()
    elif args.area == "mouse":
        if args.action == "move":
            payload = controller.move_mouse(args.x, args.y, smooth=not args.instant)
        elif args.action == "move-rel":
            payload = controller.move_mouse_relative(args.dx, args.dy)
        elif args.action == "click":
            payload = controller.click(args.button, args.count, args.x, args.y)
        elif args.action == "drag":
            payload = controller.drag(args.x1, args.y1, args.x2, args.y2)
        elif args.action == "scroll":
            payload = controller.scroll(args.amount, args.x, args.y)
        else:
            payload = result(False, error="unknown mouse action")
    elif args.area == "keyboard":
        if args.action == "type":
            payload = controller.type_text(args.text, paste=args.paste or None)
        else:
            payload = controller.press_keys(args.chord)
    elif args.area == "app":
        if args.action == "list":
            payload = controller.list_apps()
        elif args.action == "open":
            payload = controller.open_app(args.name, wait=args.wait)
        elif args.action == "close":
            payload = controller.close_app(args.name, force=args.force)
        else:
            payload = controller.focus_app(args.name)
    elif args.area == "window":
        if args.action == "list":
            payload = controller.list_windows()
        elif args.action == "describe":
            payload = controller.describe_screen()
        else:
            payload = controller.focus_window(args.name)
    elif args.area == "element":
        if args.action == "find":
            payload = controller.atspi.call("find", name=args.name, app=args.app, role=args.role)
        elif args.action == "click":
            payload = controller.click_element(args.name, app=args.app, role=args.role)
        else:
            payload = controller.atspi.call("set_text", name=args.name, text=args.text, app=args.app)
    elif args.area == "system":
        if args.action == "volume":
            payload = controller.volume(args.value)
        elif args.action == "media":
            payload = controller.media(args.value)
        elif args.action == "lock":
            payload = controller.lock_screen()
        elif args.action == "screenshot":
            payload = controller.screenshot()
        elif args.action == "battery":
            payload = controller.battery()
        elif args.action == "wifi":
            payload = controller.wifi(args.value)
        else:
            payload = controller.notify(args.text)
    else:
        payload = result(False, error="unknown command")

    if args.human:
        if args.area == "doctor":
            print(_human_doctor(payload))
        else:
            print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        print(json.dumps(payload, ensure_ascii=False))
    return 0 if payload.get("ok", False) else 1


if __name__ == "__main__":
    sys.exit(main())
