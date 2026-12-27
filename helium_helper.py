#!/usr/bin/env python3
"""
helium_helper.py - Helium Browser Automation & Console/Network/DOM Diagnostic Helper
Uses native Chrome DevTools Protocol (CDP) to automate the user's Helium browser
(Chromium-based AppImage at ~/.local/share/applications/helium.appimage).

Features:
- Launch or connect to Helium with remote debugging (CDP port 9222)
- Open websites, navigate routes (e.g., localhost:5173, /online-class)
- Capture console.log, console.error, console.warn, uncaught Runtime exceptions
- Capture failed network requests and HTTP >= 400 responses
- Comprehensive DOM diagnostics (broken images, empty root, overflow, interactive elements)
- Interactive click, type, JS evaluation, wait-for-URL, and screenshots via CDP
- JSON CLI for autonomous agent test-find-fix workflows
"""

import argparse
import base64
import json
import os
import re
import socket
import ssl
import struct
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

HELIUM_APPIMAGE = Path(
    os.environ.get("HELIUM_APPIMAGE", str(Path.home() / ".local" / "share" / "applications" / "helium.appimage"))
).expanduser()
HELIUM_PROFILE_DIR = Path(
    os.environ.get("HELIUM_PROFILE_DIR", str(Path.home() / ".config" / "helium-agent-profile"))
).expanduser()
DEFAULT_CDP_PORT = 9222

EARLY_ERROR_HOOK_JS = r"""
(() => {
    if (window.__agyErrorHookInstalled) return;
    window.__agyErrorHookInstalled = true;
    window.__agyErrors = window.__agyErrors || [];
    window.addEventListener('error', (ev) => {
        try {
            window.__agyErrors.push({
                kind: 'error',
                message: ev.message || (ev.target && ev.target.tagName ? ('Failed to load <' + ev.target.tagName.toLowerCase() + '> ' + (ev.target.src || ev.target.href || '')) : 'Unknown error'),
                source: ev.filename || '',
                line: ev.lineno || 0,
                col: ev.colno || 0
            });
        } catch (e) {}
    }, true);
    window.addEventListener('unhandledrejection', (ev) => {
        try {
            const reason = ev.reason;
            window.__agyErrors.push({
                kind: 'unhandledrejection',
                message: reason && reason.message ? reason.message : String(reason || 'Unhandled promise rejection'),
                source: '',
                line: 0,
                col: 0
            });
        } catch (e) {}
    });
})();
"""

DOM_DIAGNOSTIC_JS = r"""
(() => {
    const body = document.body;
    const docEl = document.documentElement;
    const text = body ? (body.innerText || '').trim() : '';
    const imgs = Array.from(document.querySelectorAll('img'));
    const brokenImages = imgs
        .filter(img => !img.complete || img.naturalWidth === 0)
        .slice(0, 30)
        .map(img => ({
            src: img.getAttribute('src') || img.src || '',
            currentSrc: img.currentSrc || '',
            alt: img.alt || '',
            id: img.id || '',
            className: typeof img.className === 'string' ? img.className : ''
        }));

    const rootMount = document.querySelector('#root, #app, main');
    const emptyRoot = !!(rootMount && (rootMount.innerText || '').trim().length === 0 && rootMount.children.length === 0);
    const horizontalOverflow = docEl ? (docEl.scrollWidth > window.innerWidth + 2) : false;

    const tables = Array.from(document.querySelectorAll('table')).slice(0, 10).map(t => ({
        id: t.id || '',
        rows: t.querySelectorAll('tr').length,
        headers: Array.from(t.querySelectorAll('th')).slice(0, 12).map(th => (th.innerText || '').trim()),
        images: t.querySelectorAll('img').length,
        brokenImages: Array.from(t.querySelectorAll('img')).filter(i => !i.complete || i.naturalWidth === 0).length
    }));

    const buttons = Array.from(document.querySelectorAll('button, input[type="submit"], input[type="button"], [role="button"]'))
        .slice(0, 25)
        .map(b => ({
            text: ((b.innerText || b.value || b.getAttribute('aria-label') || '')).trim().slice(0, 80),
            id: b.id || '',
            disabled: !!b.disabled
        }));

    const inputs = Array.from(document.querySelectorAll('input:not([type="hidden"]), textarea, select'))
        .slice(0, 25)
        .map(el => ({
            tag: el.tagName.toLowerCase(),
            type: el.type || '',
            name: el.name || '',
            id: el.id || '',
            placeholder: el.placeholder || ''
        }));

    const visibleErrorHints = Array.from(document.querySelectorAll('[role="alert"], .error, .alert-danger, .text-danger, .toast-error'))
        .map(el => (el.innerText || '').trim())
        .filter(Boolean)
        .slice(0, 10);

    return JSON.stringify({
        title: document.title || '',
        url: location.href || '',
        readyState: document.readyState || '',
        bodyTextLength: text.length,
        bodySnippet: text.slice(0, 600),
        totalImages: imgs.length,
        brokenImages,
        emptyRoot,
        horizontalOverflow,
        viewport: { width: window.innerWidth, height: window.innerHeight, scrollWidth: docEl ? docEl.scrollWidth : 0 },
        tables,
        buttons,
        inputs,
        linkCount: document.querySelectorAll('a').length,
        visibleErrorHints,
        windowErrors: Array.isArray(window.__agyErrors) ? window.__agyErrors.slice(0, 30) : []
    });
})()
"""


def _build_desktop_env() -> Dict[str, str]:
    """Builds an environment guaranteed to carry desktop display variables for Helium."""
    env = os.environ.copy()
    env.setdefault("DISPLAY", ":0")
    uid = os.getuid() if hasattr(os, "getuid") else 1000
    xdg_runtime = env.get("XDG_RUNTIME_DIR") or f"/run/user/{uid}"
    if os.path.isdir(xdg_runtime):
        env.setdefault("XDG_RUNTIME_DIR", xdg_runtime)
        if "WAYLAND_DISPLAY" not in env and os.path.exists(os.path.join(xdg_runtime, "wayland-0")):
            env["WAYLAND_DISPLAY"] = "wayland-0"
    return env


def _cleanup_stale_singleton_locks(profile_dir: Path) -> None:
    """Removes stale Chromium SingletonLock if its target PID is no longer alive."""
    lock_path = profile_dir / "SingletonLock"
    if not lock_path.is_symlink():
        return
    try:
        target = os.readlink(lock_path)
        # Format is typically "<hostname>-<pid>"
        if "-" not in target:
            return
        pid_str = target.rsplit("-", 1)[-1]
        if not pid_str.isdigit():
            return
        pid = int(pid_str)
        if not os.path.exists(f"/proc/{pid}"):
            for name in ("SingletonLock", "SingletonCookie", "SingletonSocket"):
                p = profile_dir / name
                if p.is_symlink() or p.exists():
                    try:
                        p.unlink()
                    except Exception:
                        pass
    except Exception:
        pass


class MinimalCDPWebSocket:
    """Lightweight RFC 6455 WebSocket client using pure Python socket."""

    def __init__(self, host: str, port: int, path: str, timeout: float = 5.0):
        self.host = host
        self.port = port
        self.path = path
        self.timeout = timeout
        self.sock: Optional[socket.socket] = None
        self._connected = False
        self._lock = threading.Lock()

    def connect(self) -> bool:
        try:
            self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self.sock.settimeout(self.timeout)
            self.sock.connect((self.host, self.port))

            key = base64.b64encode(os.urandom(16)).decode("ascii")
            req = (
                f"GET {self.path} HTTP/1.1\r\n"
                f"Host: {self.host}:{self.port}\r\n"
                f"Upgrade: websocket\r\n"
                f"Connection: Upgrade\r\n"
                f"Sec-WebSocket-Key: {key}\r\n"
                f"Sec-WebSocket-Version: 13\r\n"
                f"Origin: http://{self.host}:{self.port}\r\n\r\n"
            )
            self.sock.sendall(req.encode("ascii"))
            resp = b""
            while b"\r\n\r\n" not in resp:
                chunk = self.sock.recv(4096)
                if not chunk:
                    break
                resp += chunk
                if len(resp) > 65536:
                    break
            if b"101" not in resp.split(b"\r\n", 1)[0]:
                self.close()
                return False
            self._connected = True
            return True
        except Exception:
            self.close()
            return False

    def _send_frame(self, opcode: int, payload: bytes) -> None:
        if not self._connected or not self.sock:
            return
        length = len(payload)
        mask = os.urandom(4)
        first_byte = 0x80 | (opcode & 0x0F)
        if length <= 125:
            header = bytes([first_byte, 0x80 | length]) + mask
        elif length <= 65535:
            header = bytes([first_byte, 0x80 | 126]) + struct.pack(">H", length) + mask
        else:
            header = bytes([first_byte, 0x80 | 127]) + struct.pack(">Q", length) + mask
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        with self._lock:
            try:
                self.sock.sendall(header + masked)
            except Exception:
                self.close()

    def send_json(self, data: Dict[str, Any]) -> None:
        payload = json.dumps(data).encode("utf-8")
        self._send_frame(0x01, payload)

    def _recv_exact(self, n: int) -> bytes:
        buf = bytearray()
        while len(buf) < n:
            chunk = self.sock.recv(n - len(buf))
            if not chunk:
                raise EOFError("WebSocket closed")
            buf.extend(chunk)
        return bytes(buf)

    def recv_json(self, timeout: Optional[float] = None) -> Optional[Dict[str, Any]]:
        if not self._connected or not self.sock:
            return None
        if timeout is not None:
            self.sock.settimeout(timeout)

        assembled = bytearray()
        try:
            while True:
                header = self._recv_exact(2)
                b0, b1 = header[0], header[1]
                fin = (b0 & 0x80) != 0
                opcode = b0 & 0x0F
                masked = (b1 & 0x80) != 0
                length = b1 & 0x7F

                if length == 126:
                    length = struct.unpack(">H", self._recv_exact(2))[0]
                elif length == 127:
                    length = struct.unpack(">Q", self._recv_exact(8))[0]

                mask = self._recv_exact(4) if masked else b""
                payload = self._recv_exact(length) if length > 0 else b""
                if masked and payload:
                    payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))

                if opcode == 0x08:  # Close
                    self.close()
                    return None
                if opcode == 0x09:  # Ping -> reply Pong
                    self._send_frame(0x0A, payload)
                    continue
                if opcode == 0x0A:  # Pong
                    continue

                assembled.extend(payload)
                if fin:
                    break

            text = assembled.decode("utf-8", errors="replace").strip()
            if not text:
                return None
            return json.loads(text)
        except (socket.timeout, TimeoutError):
            return None
        except Exception:
            self.close()
            return None

    def close(self) -> None:
        self._connected = False
        if self.sock:
            try:
                self.sock.close()
            except Exception:
                pass
            self.sock = None


class HeliumController:
    """Manages automation, inspection, and self-healing diagnostics of the Helium browser."""

    def __init__(
        self,
        port: int = DEFAULT_CDP_PORT,
        appimage_path: Optional[Path] = None,
        profile_dir: Optional[Path] = None,
    ):
        self.port = port
        self.appimage_path = appimage_path or HELIUM_APPIMAGE
        self.profile_dir = profile_dir or HELIUM_PROFILE_DIR
        self.process: Optional[subprocess.Popen] = None
        self._active_ws: Optional[MinimalCDPWebSocket] = None
        self._cmd_counter = 0

    def _next_id(self) -> int:
        self._cmd_counter += 1
        return self._cmd_counter

    def is_cdp_available(self) -> bool:
        """Checks if Helium CDP is responding on the configured port."""
        try:
            url = f"http://127.0.0.1:{self.port}/json/version"
            req = urllib.request.urlopen(url, timeout=1.0)
            return req.status == 200
        except Exception:
            return False

    def launch_or_connect(self, headless: bool = False, target_url: str = "about:blank") -> bool:
        """Ensures Helium is running with remote debugging enabled."""
        if self.is_cdp_available():
            return True

        if not self.appimage_path.exists():
            return False

        self.profile_dir.mkdir(parents=True, exist_ok=True)
        _cleanup_stale_singleton_locks(self.profile_dir)

        cmd = [
            str(self.appimage_path),
            f"--remote-debugging-port={self.port}",
            "--remote-allow-origins=*",
            "--ignore-certificate-errors",
            f"--user-data-dir={self.profile_dir}",
            "--no-first-run",
            "--no-default-browser-check",
        ]
        if headless:
            cmd.append("--headless=new")
        cmd.append(target_url)

        try:
            self.process = subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
                env=_build_desktop_env(),
            )
        except Exception:
            return False

        # Wait up to 8s for AppImage mount + CDP endpoint to open
        for _ in range(40):
            time.sleep(0.2)
            if self.is_cdp_available():
                return True
        return False

    def list_tabs(self) -> List[Dict[str, Any]]:
        """Returns list of open tabs from Helium."""
        try:
            url = f"http://127.0.0.1:{self.port}/json/list"
            req = urllib.request.urlopen(url, timeout=2.0)
            return json.loads(req.read().decode("utf-8"))
        except Exception:
            return []

    def open_tab(self, url: str) -> Optional[Dict[str, Any]]:
        """Creates a new tab navigating to the specified URL."""
        if not self.launch_or_connect():
            return None
        encoded_url = urllib.parse.quote(url, safe=":/?#[]@!$&'()*+,;=")
        new_url = f"http://127.0.0.1:{self.port}/json/new?{encoded_url}"
        for method in ("PUT", "GET"):
            try:
                req = urllib.request.Request(new_url, method=method)
                resp = urllib.request.urlopen(req, timeout=3.0)
                return json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as e:
                if e.code == 405 and method == "PUT":
                    continue
                return None
            except Exception:
                return None
        return None

    def activate_tab(self, target_id: str) -> bool:
        try:
            url = f"http://127.0.0.1:{self.port}/json/activate/{target_id}"
            req = urllib.request.urlopen(url, timeout=2.0)
            return req.status == 200
        except Exception:
            return False

    def close_tab(self, target_id: str) -> bool:
        try:
            url = f"http://127.0.0.1:{self.port}/json/close/{target_id}"
            req = urllib.request.urlopen(url, timeout=2.0)
            return req.status == 200
        except Exception:
            return False

    def connect_tab_cdp(self, ws_url: str) -> Optional[MinimalCDPWebSocket]:
        """Connects a WebSocket to the given tab's webSocketDebuggerUrl."""
        parts = ws_url.split(f":{self.port}")
        path = parts[-1] if len(parts) > 1 else "/devtools/page/"
        ws = MinimalCDPWebSocket("127.0.0.1", self.port, path)
        if ws.connect():
            return ws
        return None

    def _get_or_create_page_tab(self, prefer_url: str = "") -> Optional[Dict[str, Any]]:
        tabs = [t for t in self.list_tabs() if t.get("type") == "page" and t.get("webSocketDebuggerUrl")]
        if prefer_url:
            for t in tabs:
                if t.get("url") == prefer_url:
                    return t
        if tabs:
            return tabs[0]
        return self.open_tab("about:blank")

    def _send_cdp_cmd(
        self,
        ws: MinimalCDPWebSocket,
        method: str,
        params: Optional[Dict[str, Any]] = None,
        timeout: float = 5.0,
        on_event: Optional[Callable[[Dict[str, Any]], None]] = None,
    ) -> Optional[Dict[str, Any]]:
        cmd_id = self._next_id()
        payload: Dict[str, Any] = {"id": cmd_id, "method": method}
        if params is not None:
            payload["params"] = params
        ws.send_json(payload)

        deadline = time.time() + timeout
        while time.time() < deadline:
            remaining = max(0.05, deadline - time.time())
            msg = ws.recv_json(timeout=min(0.4, remaining))
            if not msg:
                continue
            if msg.get("id") == cmd_id:
                return msg
            if on_event and "method" in msg:
                on_event(msg)
        return None

    @staticmethod
    def _record_cdp_event(
        msg: Dict[str, Any],
        result: Dict[str, Any],
        on_log_cb: Optional[Callable[[str, str], None]] = None,
    ) -> bool:
        """Records console/exception/log/network events into `result`. Returns True if Page.loadEventFired."""
        method = msg.get("method")
        params = msg.get("params", {})

        if method == "Page.loadEventFired":
            return True

        if method == "Runtime.consoleAPICalled":
            lvl = params.get("type", "log").lower()
            args = [
                str(a.get("value", a.get("description", "")))
                for a in params.get("args", [])
            ]
            line = " ".join(args).strip()
            entry = {"type": lvl, "source": "console", "text": line, "timestamp": time.time()}
            if lvl in ("error", "assert"):
                result["errors"].append(entry)
            elif lvl == "warning":
                result["warnings"].append(entry)
            else:
                result["logs"].append(entry)
            if on_log_cb:
                on_log_cb(lvl, line)

        elif method == "Runtime.exceptionThrown":
            details = params.get("exceptionDetails", {}) or {}
            exc_obj = details.get("exception", {}) or {}
            text = exc_obj.get("description") or details.get("text") or "Uncaught JS exception"
            src_url = details.get("url", "")
            line_no = details.get("lineNumber", 0)
            col_no = details.get("columnNumber", 0)
            loc = f"{src_url}:{line_no + 1}:{col_no + 1}" if src_url else ""
            full_text = f"{text} ({loc})".strip() if loc else text
            entry = {
                "type": "exception",
                "source": "runtime",
                "text": full_text,
                "url": src_url,
                "line": line_no + 1,
                "col": col_no + 1,
                "timestamp": time.time(),
            }
            result["errors"].append(entry)
            result.setdefault("exceptions", []).append(entry)
            if on_log_cb:
                on_log_cb("exception", full_text)

        elif method == "Log.entryAdded":
            entry_dict = params.get("entry", {}) or {}
            lvl = entry_dict.get("level", "info").lower()
            text = entry_dict.get("text", "")
            src_url = entry_dict.get("url", "")
            entry = {"type": lvl, "source": entry_dict.get("source", "browser"), "text": text, "url": src_url, "timestamp": time.time()}
            if lvl == "error":
                result["errors"].append(entry)
            elif lvl == "warning":
                result["warnings"].append(entry)
            else:
                result["logs"].append(entry)
            if on_log_cb:
                on_log_cb(lvl, text)

        elif method == "Network.responseReceived":
            resp = params.get("response", {}) or {}
            status = int(resp.get("status", 0) or 0)
            if status >= 400:
                net_entry = {
                    "type": "http_error",
                    "status": status,
                    "statusText": resp.get("statusText", ""),
                    "url": resp.get("url", ""),
                    "resourceType": params.get("type", ""),
                    "timestamp": time.time(),
                }
                result.setdefault("network_errors", []).append(net_entry)

        elif method == "Network.loadingFailed":
            if not params.get("canceled", False):
                net_entry = {
                    "type": "loading_failed",
                    "errorText": params.get("errorText", "Request failed"),
                    "blockedReason": params.get("blockedReason", ""),
                    "url": "",
                    "resourceType": params.get("type", ""),
                    "requestId": params.get("requestId", ""),
                    "timestamp": time.time(),
                }
                # Resolve URL if captured on Network.requestWillBeSent
                req_urls = result.get("_request_urls", {})
                if net_entry["requestId"] in req_urls:
                    net_entry["url"] = req_urls[net_entry["requestId"]]
                result.setdefault("network_errors", []).append(net_entry)

        elif method == "Network.requestWillBeSent":
            req_id = params.get("requestId")
            req_url = (params.get("request", {}) or {}).get("url", "")
            if req_id and req_url:
                result.setdefault("_request_urls", {})[req_id] = req_url

        return False

    @staticmethod
    def _summarize_dom_issues(dom: Dict[str, Any], result: Dict[str, Any]) -> List[str]:
        issues: List[str] = []
        if dom.get("bodyTextLength", 0) == 0 and not dom.get("buttons") and not dom.get("inputs"):
            issues.append("Page rendered blank body (0 characters of visible text)")
        if dom.get("emptyRoot"):
            issues.append("App root container (#root/#app/main) is empty")
        broken = dom.get("brokenImages") or []
        if broken:
            sample = ", ".join((b.get("src") or b.get("alt") or "<no src>") for b in broken[:5])
            issues.append(f"{len(broken)} broken image(s) failed to load: {sample}")
        if dom.get("horizontalOverflow"):
            vp = dom.get("viewport") or {}
            issues.append(
                f"Horizontal layout overflow detected (scrollWidth={vp.get('scrollWidth')} > innerWidth={vp.get('width')})"
            )
        for werr in dom.get("windowErrors") or []:
            msg = werr.get("message", "")
            if msg and not any(msg in e.get("text", "") for e in result.get("errors", [])):
                issues.append(f"Uncaught window {werr.get('kind', 'error')}: {msg}")
        for hint in dom.get("visibleErrorHints") or []:
            issues.append(f"Visible error banner/alert on page: {hint[:160]}")
        return issues

    def _finalize_diagnostic_result(self, result: Dict[str, Any]) -> Dict[str, Any]:
        result.pop("_request_urls", None)
        dom = result.get("dom") or {}
        dom_issues = self._summarize_dom_issues(dom, result)
        result["dom_issues"] = dom_issues

        err_count = len(result.get("errors", []))
        net_count = len(result.get("network_errors", []))
        dom_count = len(dom_issues)
        result["problem_count"] = err_count + net_count + dom_count
        result["has_problems"] = result["problem_count"] > 0

        if not result["has_problems"]:
            result["summary"] = (
                f"OK: {result.get('url')} loaded cleanly with 0 console/runtime errors, "
                f"0 network errors, and 0 DOM issues."
            )
        else:
            parts = []
            if err_count:
                parts.append(f"{err_count} console/JS error(s)")
            if net_count:
                parts.append(f"{net_count} network/HTTP error(s)")
            if dom_count:
                parts.append(f"{dom_count} DOM/visual issue(s)")
            result["summary"] = f"FOUND {result['problem_count']} PROBLEM(S): " + ", ".join(parts)
        return result

    def inspect_website(
        self,
        url: str,
        wait_seconds: float = 3.0,
        on_log_cb: Optional[Callable[[str, str], None]] = None,
        screenshot_path: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Navigates Helium to the URL, monitors real-time console/JS/network events,
        evaluates DOM diagnostics & broken assets, and returns a complete diagnostic report.
        """
        result: Dict[str, Any] = {
            "url": url,
            "title": "",
            "logs": [],
            "errors": [],
            "exceptions": [],
            "warnings": [],
            "network_errors": [],
            "dom": {},
            "dom_issues": [],
            "screenshot": "",
            "status": "ok",
        }

        if not self.launch_or_connect(headless=False, target_url="about:blank"):
            result["status"] = "failed_to_launch_helium"
            return self._finalize_diagnostic_result(result)

        target_tab = self._get_or_create_page_tab()
        if not target_tab or not target_tab.get("webSocketDebuggerUrl"):
            result["status"] = "tab_unavailable"
            return self._finalize_diagnostic_result(result)

        if target_tab.get("id"):
            self.activate_tab(target_tab["id"])

        ws = self.connect_tab_cdp(target_tab["webSocketDebuggerUrl"])
        if not ws:
            result["status"] = "cdp_connection_failed"
            return self._finalize_diagnostic_result(result)

        try:
            def _collector(ev: Dict[str, Any]) -> None:
                self._record_cdp_event(ev, result, on_log_cb)

            # 1. Enable CDP domains BEFORE navigating so initial load errors are never missed
            self._send_cdp_cmd(ws, "Runtime.enable", timeout=3.0, on_event=_collector)
            self._send_cdp_cmd(ws, "Log.enable", timeout=3.0, on_event=_collector)
            self._send_cdp_cmd(ws, "Network.enable", timeout=3.0, on_event=_collector)
            self._send_cdp_cmd(ws, "Page.enable", timeout=3.0, on_event=_collector)
            self._send_cdp_cmd(
                ws,
                "Page.addScriptToEvaluateOnNewDocument",
                {"source": EARLY_ERROR_HOOK_JS},
                timeout=3.0,
                on_event=_collector,
            )

            # 2. Navigate to target URL
            nav_resp = self._send_cdp_cmd(
                ws, "Page.navigate", {"url": url}, timeout=8.0, on_event=_collector
            )
            nav_error = ((nav_resp or {}).get("result") or {}).get("errorText")
            if nav_error:
                result["errors"].append({
                    "type": "navigation_error",
                    "source": "page",
                    "text": f"Navigation failed: {nav_error}",
                    "timestamp": time.time(),
                })

            # 3. Wait for loadEventFired (up to 10s) then settle window (wait_seconds)
            load_deadline = time.time() + 10.0
            loaded = False
            while time.time() < load_deadline and not loaded:
                msg = ws.recv_json(timeout=0.25)
                if not msg:
                    continue
                if "method" in msg:
                    if self._record_cdp_event(msg, result, on_log_cb):
                        loaded = True

            settle_deadline = time.time() + max(0.5, float(wait_seconds))
            while time.time() < settle_deadline:
                msg = ws.recv_json(timeout=0.2)
                if msg and "method" in msg:
                    self._record_cdp_event(msg, result, on_log_cb)

            # 4. Evaluate DOM diagnostic probe
            eval_resp = self._send_cdp_cmd(
                ws,
                "Runtime.evaluate",
                {"expression": DOM_DIAGNOSTIC_JS, "returnByValue": True},
                timeout=4.0,
                on_event=_collector,
            )
            if eval_resp:
                val_str = (
                    (eval_resp.get("result") or {})
                    .get("result", {})
                    .get("value", "")
                )
                if isinstance(val_str, str) and val_str:
                    try:
                        dom = json.loads(val_str)
                        result["dom"] = dom
                        result["title"] = dom.get("title", "")
                        if dom.get("url"):
                            result["url"] = dom["url"]
                    except Exception:
                        pass

            # 5. Optional screenshot capture
            if screenshot_path:
                shot_resp = self._send_cdp_cmd(
                    ws,
                    "Page.captureScreenshot",
                    {"format": "png"},
                    timeout=6.0,
                    on_event=_collector,
                )
                data_b64 = ((shot_resp or {}).get("result") or {}).get("data", "")
                if data_b64:
                    Path(screenshot_path).parent.mkdir(parents=True, exist_ok=True)
                    Path(screenshot_path).write_bytes(base64.b64decode(data_b64))
                    result["screenshot"] = str(screenshot_path)
        finally:
            ws.close()

        return self._finalize_diagnostic_result(result)

    def _connect_active_tab(self, url: Optional[str] = None) -> Tuple[Optional[Dict[str, Any]], Optional[MinimalCDPWebSocket]]:
        if not self.launch_or_connect(headless=False, target_url=url or "about:blank"):
            return None, None
        tab = self._get_or_create_page_tab(prefer_url=url or "")
        if not tab or not tab.get("webSocketDebuggerUrl"):
            return None, None
        if tab.get("id"):
            self.activate_tab(tab["id"])
        ws = self.connect_tab_cdp(tab["webSocketDebuggerUrl"])
        if not ws:
            return None, None
        if url and tab.get("url") != url:
            self._send_cdp_cmd(ws, "Page.enable", timeout=3.0)
            self._send_cdp_cmd(ws, "Page.navigate", {"url": url}, timeout=8.0)
            time.sleep(1.0)
        return tab, ws

    def click_element(self, target: str, url: Optional[str] = None, wait_seconds: float = 1.5) -> Dict[str, Any]:
        """Highlights and clicks an element matching CSS selector or visible text via CDP."""
        result: Dict[str, Any] = {
            "status": "ok",
            "action": "click",
            "target": target,
            "clicked": False,
            "url": url or "",
            "title": "",
            "logs": [],
            "errors": [],
            "exceptions": [],
            "warnings": [],
            "network_errors": [],
        }
        _, ws = self._connect_active_tab(url=url)
        if not ws:
            result["status"] = "cdp_connection_failed"
            return result

        try:
            _collector = lambda ev: self._record_cdp_event(ev, result)
            self._send_cdp_cmd(ws, "Runtime.enable", timeout=3.0, on_event=_collector)
            self._send_cdp_cmd(ws, "Log.enable", timeout=3.0, on_event=_collector)
            self._send_cdp_cmd(ws, "Network.enable", timeout=3.0, on_event=_collector)

            js = f"""
            (() => {{
                const q = {json.dumps(target)};
                let el = null;
                try {{ el = document.querySelector(q); }} catch (e) {{}}
                if (!el) {{
                    const ql = q.toLowerCase();
                    const candidates = Array.from(document.querySelectorAll('button, a, input[type="submit"], input[type="button"], [role="button"], [role="tab"], [role="menuitem"], label'));
                    el = candidates.find(c => ((c.innerText || c.value || c.getAttribute('aria-label') || '')).trim().toLowerCase() === ql)
                      || candidates.find(c => ((c.innerText || c.value || c.getAttribute('aria-label') || '')).trim().toLowerCase().includes(ql));
                }}
                if (!el) return JSON.stringify({{found: false}});
                el.scrollIntoView({{behavior: 'smooth', block: 'center'}});
                const prevOutline = el.style.outline;
                el.style.outline = '3px solid #ff1744';
                setTimeout(() => {{ el.style.outline = prevOutline; }}, 1000);
                el.click();
                return JSON.stringify({{
                    found: true,
                    tag: el.tagName.toLowerCase(),
                    text: (el.innerText || el.value || '').trim().slice(0, 80),
                    title: document.title,
                    url: location.href
                }});
            }})()
            """
            resp = self._send_cdp_cmd(
                ws, "Runtime.evaluate", {"expression": js, "returnByValue": True}, timeout=4.0, on_event=_collector
            )
            val_str = ((resp or {}).get("result") or {}).get("result", {}).get("value", "{}")
            info = json.loads(val_str) if isinstance(val_str, str) else {}
            if not info.get("found"):
                result["status"] = "element_not_found"
                return result

            result["clicked"] = True
            result["matched"] = info

            deadline = time.time() + max(0.3, wait_seconds)
            while time.time() < deadline:
                msg = ws.recv_json(timeout=0.2)
                if msg and "method" in msg:
                    self._record_cdp_event(msg, result)

            meta_resp = self._send_cdp_cmd(
                ws,
                "Runtime.evaluate",
                {"expression": "JSON.stringify({title: document.title, url: location.href})", "returnByValue": True},
                timeout=3.0,
                on_event=_collector,
            )
            meta_str = ((meta_resp or {}).get("result") or {}).get("result", {}).get("value", "{}")
            meta = json.loads(meta_str) if isinstance(meta_str, str) else {}
            result["title"] = meta.get("title", "")
            result["url"] = meta.get("url", result["url"])
        finally:
            ws.close()
        return result

    def type_text(
        self,
        selector: str,
        text: str,
        submit: bool = False,
        wait_seconds: float = 1.0,
    ) -> Dict[str, Any]:
        """Focuses an input/textarea, sets value with React-compatible events, and optionally submits."""
        result: Dict[str, Any] = {
            "status": "ok",
            "action": "type",
            "selector": selector,
            "typed": False,
            "logs": [],
            "errors": [],
            "exceptions": [],
            "warnings": [],
            "network_errors": [],
        }
        _, ws = self._connect_active_tab()
        if not ws:
            result["status"] = "cdp_connection_failed"
            return result

        try:
            _collector = lambda ev: self._record_cdp_event(ev, result)
            self._send_cdp_cmd(ws, "Runtime.enable", timeout=3.0, on_event=_collector)
            self._send_cdp_cmd(ws, "Network.enable", timeout=3.0, on_event=_collector)

            js = f"""
            (() => {{
                const sel = {json.dumps(selector)};
                const val = {json.dumps(text)};
                const shouldSubmit = {json.dumps(bool(submit))};
                let el = null;
                try {{ el = document.querySelector(sel); }} catch (e) {{}}
                if (!el) {{
                    const ql = sel.toLowerCase();
                    el = Array.from(document.querySelectorAll('input, textarea, select')).find(c =>
                        (c.name || '').toLowerCase() === ql ||
                        (c.id || '').toLowerCase() === ql ||
                        (c.placeholder || '').toLowerCase().includes(ql)
                    );
                }}
                if (!el) return JSON.stringify({{found: false}});
                el.scrollIntoView({{behavior: 'smooth', block: 'center'}});
                el.focus();
                const proto = el.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : (el.tagName === 'SELECT' ? HTMLSelectElement.prototype : HTMLInputElement.prototype);
                const desc = Object.getOwnPropertyDescriptor(proto, 'value');
                if (desc && desc.set) desc.set.call(el, val);
                else el.value = val;
                el.dispatchEvent(new Event('input', {{ bubbles: true }}));
                el.dispatchEvent(new Event('change', {{ bubbles: true }}));
                if (shouldSubmit) {{
                    if (el.form && typeof el.form.requestSubmit === 'function') el.form.requestSubmit();
                    else if (el.form) el.form.submit();
                    else el.dispatchEvent(new KeyboardEvent('keydown', {{ key: 'Enter', code: 'Enter', bubbles: true }}));
                }}
                return JSON.stringify({{found: true, tag: el.tagName.toLowerCase(), name: el.name || el.id || ''}});
            }})()
            """
            resp = self._send_cdp_cmd(
                ws, "Runtime.evaluate", {"expression": js, "returnByValue": True}, timeout=4.0, on_event=_collector
            )
            val_str = ((resp or {}).get("result") or {}).get("result", {}).get("value", "{}")
            info = json.loads(val_str) if isinstance(val_str, str) else {}
            if not info.get("found"):
                result["status"] = "element_not_found"
                return result
            result["typed"] = True
            result["matched"] = info

            deadline = time.time() + max(0.2, wait_seconds)
            while time.time() < deadline:
                msg = ws.recv_json(timeout=0.2)
                if msg and "method" in msg:
                    self._record_cdp_event(msg, result)
        finally:
            ws.close()
        return result

    def eval_js(self, expression: str) -> Dict[str, Any]:
        """Evaluates JavaScript on the active Helium tab via CDP."""
        _, ws = self._connect_active_tab()
        if not ws:
            return {"status": "cdp_connection_failed", "value": None}
        try:
            self._send_cdp_cmd(ws, "Runtime.enable", timeout=3.0)
            resp = self._send_cdp_cmd(
                ws,
                "Runtime.evaluate",
                {"expression": expression, "returnByValue": True, "awaitPromise": True},
                timeout=6.0,
            )
            res = (resp or {}).get("result", {})
            if "exceptionDetails" in res:
                return {"status": "exception", "exception": res["exceptionDetails"]}
            return {"status": "ok", "value": res.get("result", {}).get("value")}
        finally:
            ws.close()

    def take_screenshot(self, output_path: str) -> bool:
        """Captures page screenshot of active tab to a PNG file."""
        tabs = [t for t in self.list_tabs() if t.get("type") == "page"]
        if not tabs:
            return False
        ws = self.connect_tab_cdp(tabs[0]["webSocketDebuggerUrl"])
        if not ws:
            return False
        try:
            self._send_cdp_cmd(ws, "Page.enable", timeout=3.0)
            resp = self._send_cdp_cmd(
                ws, "Page.captureScreenshot", {"format": "png"}, timeout=6.0
            )
            data_b64 = ((resp or {}).get("result") or {}).get("data", "")
            if data_b64:
                Path(output_path).parent.mkdir(parents=True, exist_ok=True)
                Path(output_path).write_bytes(base64.b64decode(data_b64))
                return True
            return False
        finally:
            ws.close()

    @staticmethod
    def wait_for_url(url: str, timeout: float = 15.0) -> Dict[str, Any]:
        """Polls an HTTP(S) URL until the server accepts connections."""
        start = time.time()
        last_err = ""
        while time.time() - start < timeout:
            try:
                req = urllib.request.Request(url, method="GET")
                ctx = ssl._create_unverified_context() if url.startswith("https") else None
                with urllib.request.urlopen(req, timeout=2.0, context=ctx) as resp:
                    return {
                        "status": "ready",
                        "url": url,
                        "http_status": resp.status,
                        "elapsed": round(time.time() - start, 2),
                    }
            except urllib.error.HTTPError as e:
                # Server is up and responding even if route returned 4xx/5xx
                return {
                    "status": "ready",
                    "url": url,
                    "http_status": e.code,
                    "elapsed": round(time.time() - start, 2),
                }
            except Exception as e:
                last_err = str(e)
                time.sleep(0.4)
        return {"status": "timeout", "url": url, "error": last_err, "elapsed": round(time.time() - start, 2)}

    def get_doctor_report(self) -> Dict[str, Any]:
        """Checks Helium AppImage, desktop environment, and CDP connectivity."""
        return {
            "appimage_path": str(self.appimage_path),
            "appimage_exists": self.appimage_path.exists(),
            "profile_dir": str(HELIUM_PROFILE_DIR),
            "cdp_port": self.port,
            "cdp_running": self.is_cdp_available(),
            "open_tabs": len([t for t in self.list_tabs() if t.get("type") == "page"]) if self.is_cdp_available() else 0,
            "env": {k: _build_desktop_env().get(k, "") for k in ("DISPLAY", "WAYLAND_DISPLAY", "XDG_RUNTIME_DIR")},
        }


# Global singleton instance for helper tasks
helium_agent = HeliumController()


def _main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Helium CDP Browser Automation & Diagnostic CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_inspect = sub.add_parser("inspect", help="Open URL in Helium (CDP) and inspect console/network/DOM")
    p_inspect.add_argument("url")
    p_inspect.add_argument("--wait", type=float, default=3.0)
    p_inspect.add_argument("--screenshot", default="")

    p_open = sub.add_parser("open", help="Open URL in Helium (CDP)")
    p_open.add_argument("url")

    p_click = sub.add_parser("click", help="Click element by selector or visible text")
    p_click.add_argument("target")
    p_click.add_argument("--url", default="")
    p_click.add_argument("--wait", type=float, default=1.5)

    p_type = sub.add_parser("type", help="Type into an input field")
    p_type.add_argument("selector")
    p_type.add_argument("text")
    p_type.add_argument("--submit", action="store_true")
    p_type.add_argument("--wait", type=float, default=1.0)

    p_eval = sub.add_parser("eval", help="Evaluate JavaScript in active Helium tab")
    p_eval.add_argument("expression")

    p_shot = sub.add_parser("screenshot", help="Capture screenshot of active Helium tab")
    p_shot.add_argument("output", nargs="?", default="/tmp/helium_screenshot.png")

    p_wait = sub.add_parser("wait", help="Wait until an HTTP URL is reachable")
    p_wait.add_argument("url")
    p_wait.add_argument("--timeout", type=float, default=15.0)

    sub.add_parser("tabs", help="List open Helium tabs")
    sub.add_parser("doctor", help="Check Helium & CDP environment readiness")

    args = parser.parse_args(argv)
    ctrl = HeliumController()

    if args.command == "inspect":
        out = ctrl.inspect_website(
            args.url,
            wait_seconds=args.wait,
            screenshot_path=args.screenshot or None,
        )
    elif args.command == "open":
        ok = ctrl.launch_or_connect(target_url=args.url)
        tab = ctrl.open_tab(args.url) if ok else None
        if tab and tab.get("id"):
            ctrl.activate_tab(tab["id"])
        out = {"status": "ok" if tab else "failed", "url": args.url, "tab": tab}
    elif args.command == "click":
        out = ctrl.click_element(args.target, url=args.url or None, wait_seconds=args.wait)
    elif args.command == "type":
        out = ctrl.type_text(args.selector, args.text, submit=args.submit, wait_seconds=args.wait)
    elif args.command == "eval":
        out = ctrl.eval_js(args.expression)
    elif args.command == "screenshot":
        ok = ctrl.take_screenshot(args.output)
        out = {"status": "ok" if ok else "failed", "file": args.output if ok else ""}
    elif args.command == "wait":
        out = ctrl.wait_for_url(args.url, timeout=args.timeout)
    elif args.command == "tabs":
        out = {"status": "ok", "tabs": ctrl.list_tabs()}
    elif args.command == "doctor":
        out = ctrl.get_doctor_report()
    else:
        out = {"status": "unknown_command"}

    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(_main())
