#!/usr/bin/env python3
"""
browser_agent.py - Visual Desktop Browser Automation Module
============================================================
Designed for Telegram-connected Antigravity agents on Linux (Fedora/GNOME).

Key Features:
1. Visible GUI Mode: Strictly headless=False, maximized desktop window,
   pops up directly on the active desktop screen (:0).
2. Human-Like Pacing: slow_mo=500ms, realistic typing delays, smooth stepped scrolling.
3. Visual Element Highlighting: Injects an animated glowing red indicator box and
   visual pointer on target elements before clicks/typing.
4. Persistent Window: The browser session remains open across consecutive Telegram
   commands until explicitly requested to close via close().
"""

import asyncio
import json
import logging
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("browser-agent")

# Ensure DISPLAY and WAYLAND are set for Linux desktop GUI
if "DISPLAY" not in os.environ:
    os.environ["DISPLAY"] = ":0"

# Visual Highlighter & Cursor Helper Script injected into pages
INJECTED_HIGHLIGHT_SCRIPT = """
(() => {
    // Inject custom animation styles if not present
    if (!document.getElementById('__antigravity_browser_helper_styles__')) {
        const style = document.createElement('style');
        style.id = '__antigravity_browser_helper_styles__';
        style.textContent = `
            @keyframes agyPulseGlow {
                0% { box-shadow: 0 0 0 0 rgba(255, 23, 68, 0.85); outline-color: #ff1744; }
                50% { box-shadow: 0 0 20px 6px rgba(255, 23, 68, 0.95); outline-color: #ff5252; }
                100% { box-shadow: 0 0 0 0 rgba(255, 23, 68, 0.85); outline-color: #ff1744; }
            }
            .agy-element-highlight {
                outline: 3px solid #ff1744 !important;
                outline-offset: 3px !important;
                animation: agyPulseGlow 1s infinite !important;
                transition: outline 0.2s ease, box-shadow 0.2s ease !important;
                z-index: 2147483640 !important;
            }
            #agy-visual-cursor {
                position: fixed;
                width: 22px;
                height: 22px;
                background: radial-gradient(circle, #ff1744 35%, rgba(255, 23, 68, 0.4) 75%);
                border: 2px solid #ffffff;
                border-radius: 50%;
                pointer-events: none;
                z-index: 2147483647;
                transition: left 0.35s cubic-bezier(0.25, 1, 0.5, 1),
                            top 0.35s cubic-bezier(0.25, 1, 0.5, 1),
                            transform 0.15s ease;
                box-shadow: 0 2px 10px rgba(0, 0, 0, 0.45);
                transform: translate(-50%, -50%);
            }
            #agy-visual-cursor.clicked {
                transform: translate(-50%, -50%) scale(1.6);
                background: #ffea00;
            }
        `;
        document.head.appendChild(style);
    }

    // Create or retrieve floating visual cursor pointer
    let cursor = document.getElementById('agy-visual-cursor');
    if (!cursor) {
        cursor = document.createElement('div');
        cursor.id = 'agy-visual-cursor';
        document.body.appendChild(cursor);
    }

    window.__agyHighlight = function(element, durationMs = 1200) {
        if (!element || !(element instanceof HTMLElement)) return;

        // Smoothly scroll into viewport center if needed
        element.scrollIntoView({ behavior: 'smooth', block: 'center', inline: 'center' });

        // Apply highlighting class
        element.classList.add('agy-element-highlight');

        // Move visual cursor to element center
        const rect = element.getBoundingClientRect();
        const cursorX = rect.left + (rect.width / 2);
        const cursorY = rect.top + (rect.height / 2);

        cursor.style.display = 'block';
        cursor.style.left = `${cursorX}px`;
        cursor.style.top = `${cursorY}px`;

        // Pulse cursor on click
        cursor.classList.add('clicked');
        setTimeout(() => cursor.classList.remove('clicked'), 250);

        // Remove element highlight after delay
        if (durationMs > 0) {
            setTimeout(() => {
                element.classList.remove('agy-element-highlight');
            }, durationMs);
        }
    };
})();
"""


class VisualBrowserManager:
    """
    Singleton Manager for Playwright Browser instances.
    Keeps the browser window open across commands until explicitly closed.
    """

    _instance: Optional["VisualBrowserManager"] = None

    def __init__(self, slow_mo: int = 500):
        self.slow_mo = slow_mo
        self.playwright = None
        self.browser = None
        self.context = None
        self.page = None
        self._lock = asyncio.Lock()
        self.last_action_time = time.time()
        self.is_running = False

    @classmethod
    def get_instance(cls, slow_mo: int = 500) -> "VisualBrowserManager":
        if cls._instance is None:
            cls._instance = cls(slow_mo=slow_mo)
        return cls._instance

    async def ensure_browser(self, slow_mo: Optional[int] = None) -> Any:
        """
        Launches or retrieves the persistent visible GUI browser.
        Strictly headless=False and full desktop viewport.
        """
        async with self._lock:
            if slow_mo is not None:
                self.slow_mo = slow_mo

            # Verify if existing page is still open and alive
            if self.page is not None and not self.page.is_closed():
                return self.page

            from playwright.async_api import async_playwright

            if self.playwright is None:
                self.playwright = await async_playwright().start()

            # Determine browser executable (prefer system Chromium/Helium/Firefox, fallback to Playwright Chromium)
            chromium_args = [
                "--start-maximized",
                "--no-default-browser-check",
                "--no-first-run",
                "--disable-blink-features=AutomationControlled",
                "--disable-infobars",
            ]

            logger.info(f"Launching visible GUI browser (slowMo={self.slow_mo}ms)...")

            # Try launching Chromium first; if not installed, fall back to installed Firefox or Helium
            try:
                self.browser = await self.playwright.chromium.launch(
                    headless=False,
                    slow_mo=self.slow_mo,
                    args=chromium_args,
                )
            except Exception as chromium_err:
                logger.warning(f"Chromium launch failed ({chromium_err}), checking Firefox...")
                try:
                    self.browser = await self.playwright.firefox.launch(
                        headless=False,
                        slow_mo=self.slow_mo,
                    )
                except Exception as ff_err:
                    raise RuntimeError(
                        f"Failed to launch visible browser. Chromium: {chromium_err}. Firefox: {ff_err}. "
                        "Please run `playwright install chromium` or verify display access."
                    )

            # Viewport null with no_viewport=True lets the browser take the full desktop size
            self.context = await self.browser.new_context(
                no_viewport=True,
                viewport=None,
            )

            # Automatically inject highlighter and cursor script on every new page or navigation
            await self.context.add_init_script(INJECTED_HIGHLIGHT_SCRIPT)

            self.page = await self.context.new_page()
            self.is_running = True
            self.last_action_time = time.time()
            return self.page

    async def highlight_element(self, selector_or_locator: Any, duration_ms: int = 1200):
        """Highlights the targeted element with a glowing red box and animated cursor."""
        try:
            if isinstance(selector_or_locator, str):
                locator = self.page.locator(selector_or_locator).first
            else:
                locator = selector_or_locator

            handle = await locator.element_handle()
            if handle:
                await self.page.evaluate(
                    """([el, dur]) => {
                        if (window.__agyHighlight) {
                            window.__agyHighlight(el, dur);
                        }
                    }""",
                    [handle, duration_ms],
                )
                # Small pause so human eye registers the highlighted element
                await asyncio.sleep(0.4)
        except Exception as e:
            logger.debug(f"Highlight ignored: {e}")

    async def navigate(self, url: str) -> Dict[str, Any]:
        """Navigate to a URL visually."""
        page = await self.ensure_browser()
        if not url.startswith("http://") and not url.startswith("https://") and not url.startswith("file://"):
            url = f"https://{url}"

        logger.info(f"Navigating to {url}")
        await page.goto(url, wait_until="domcontentloaded", timeout=45000)
        # Ensure our helper script is active
        try:
            await page.evaluate(INJECTED_HIGHLIGHT_SCRIPT)
        except Exception:
            pass

        title = await page.title()
        current_url = page.url
        return {"status": "success", "url": current_url, "title": title}

    async def human_type(self, selector_or_text: Optional[str] = None, text: Optional[str] = None, delay_ms: int = 85, clear_first: bool = True) -> Dict[str, Any]:
        """Type into an input field or active element with human-like delays and visual highlighting."""
        page = await self.ensure_browser()

        # Handle single argument as text to type into active/focused element
        if text is None:
            actual_text = selector_or_text or ""
            target_selector = None
        else:
            actual_text = text
            target_selector = selector_or_text

        locator = None
        if target_selector and target_selector.lower() not in ["active", "focused", "search", "input", "here"]:
            try:
                cand = page.locator(target_selector).first
                if await cand.count() > 0 and await cand.is_visible():
                    locator = cand
            except Exception:
                pass

        if locator is None:
            # Look for active/focused element, or standard search / text input fields
            for s in [
                "textarea[name='q']",
                "input[name='q']",
                "input[type='search']",
                "input[type='text']:visible",
                "textarea:visible",
                "input:not([type='hidden']):visible",
            ]:
                try:
                    cand = page.locator(s).first
                    if await cand.count() > 0 and await cand.is_visible():
                        locator = cand
                        break
                except Exception:
                    pass

        if locator:
            await locator.wait_for(state="visible", timeout=8000)
            await self.highlight_element(locator)
            if clear_first:
                try:
                    await locator.fill("")
                except Exception:
                    pass
            await locator.type(actual_text, delay=delay_ms)
            return {"status": "success", "action": "type", "typed": actual_text}
        else:
            # Fallback: type directly into page using active keyboard focus
            await page.keyboard.type(actual_text, delay=delay_ms)
            return {"status": "success", "action": "type_keyboard", "typed": actual_text}

    async def human_click(self, selector_or_text: str, timeout: int = 10000) -> Dict[str, Any]:
        """Click a button, link, or element with visual highlighting and pacing."""
        page = await self.ensure_browser()
        locator = None

        # 1. Try role button or link by text
        for role in ["button", "link", "menuitem", "tab"]:
            try:
                cand = page.get_by_role(role, name=selector_or_text, exact=False).first
                if await cand.count() > 0 and await cand.is_visible():
                    locator = cand
                    break
            except Exception:
                pass

        # 2. Try visible text
        if locator is None:
            try:
                cand = page.get_by_text(selector_or_text, exact=False).first
                if await cand.count() > 0 and await cand.is_visible():
                    locator = cand
            except Exception:
                pass

        # 3. Try CSS/XPath selector
        if locator is None:
            try:
                cand = page.locator(selector_or_text).first
                if await cand.count() > 0:
                    locator = cand
            except Exception:
                pass

        # 4. Fallback to get_by_text without strict visibility filter
        if locator is None:
            try:
                cand = page.get_by_text(selector_or_text, exact=False).first
                if await cand.count() > 0:
                    locator = cand
            except Exception:
                pass

        if locator is None:
            return {"status": "error", "message": f"Could not find element matching '{selector_or_text}'"}

        await locator.wait_for(state="visible", timeout=timeout)
        await self.highlight_element(locator)
        await locator.click()
        return {"status": "success", "action": "click", "clicked": selector_or_text}

    async def human_scroll(self, direction: str = "down", distance: int = 500, steps: int = 6) -> Dict[str, Any]:
        """Smoothly scroll the page in increments so the user can watch the content move."""
        page = await self.ensure_browser()
        d_lower = direction.lower().strip()

        if d_lower in ["top", "to top"]:
            await page.evaluate("window.scrollTo({ top: 0, behavior: 'smooth' });")
            await asyncio.sleep(0.4)
            return {"status": "success", "direction": "top", "current_scroll_y": 0}

        if d_lower in ["bottom", "to bottom"]:
            await page.evaluate("window.scrollTo({ top: document.body.scrollHeight, behavior: 'smooth' });")
            await asyncio.sleep(0.4)
            scroll_y = await page.evaluate("window.scrollY")
            return {"status": "success", "direction": "bottom", "current_scroll_y": scroll_y}

        delta = (distance // steps) if d_lower in ["down"] else -(distance // steps)

        for _ in range(steps):
            await page.evaluate(f"window.scrollBy({{ top: {delta}, behavior: 'smooth' }});")
            await asyncio.sleep(0.18)

        scroll_y = await page.evaluate("window.scrollY")
        return {"status": "success", "direction": direction, "current_scroll_y": scroll_y}

    async def search_google(self, query: str) -> Dict[str, Any]:
        """Convenience action: Open Google, highlight search bar, type query with pacing, and press Enter."""
        page = await self.ensure_browser()
        await self.navigate("https://www.google.com")

        # Handle cookie consent button if present
        try:
            reject_btn = page.locator("button:has-text('Reject all'), button:has-text('Reject')").first
            if await reject_btn.is_visible():
                await self.highlight_element(reject_btn)
                await reject_btn.click()
        except Exception:
            pass

        # Locate search bar (name='q' or textarea/input)
        search_box = page.locator("textarea[name='q'], input[name='q']").first
        await search_box.wait_for(state="visible", timeout=10000)

        # Highlight & type
        await self.highlight_element(search_box)
        await search_box.type(query, delay=90)
        await asyncio.sleep(0.4)

        # Submit
        await search_box.press("Enter")
        await page.wait_for_load_state("domcontentloaded")
        return {"status": "success", "action": "search", "query": query, "title": await page.title()}

    async def search_youtube(self, query: str) -> Dict[str, Any]:
        """Navigate to YouTube and search for video/music query."""
        import urllib.parse
        encoded = urllib.parse.quote_plus(query)
        url = f"https://www.youtube.com/results?search_query={encoded}"
        res = await self.navigate(url)
        return {"status": "success", "action": "youtube", "query": query, "url": res.get("url"), "title": res.get("title")}

    async def press_key(self, key: str) -> Dict[str, Any]:
        """Presses a keyboard key (e.g. Enter, Escape, ArrowDown, Backspace)."""
        page = await self.ensure_browser()
        await page.keyboard.press(key)
        return {"status": "success", "action": "press_key", "key": key}

    async def go_back(self) -> Dict[str, Any]:
        """Navigates back to the previous page."""
        page = await self.ensure_browser()
        await page.go_back(wait_until="domcontentloaded", timeout=15000)
        return {"status": "success", "action": "back", "title": await page.title(), "url": page.url}

    async def go_forward(self) -> Dict[str, Any]:
        """Navigates forward to the next page."""
        page = await self.ensure_browser()
        await page.go_forward(wait_until="domcontentloaded", timeout=15000)
        return {"status": "success", "action": "forward", "title": await page.title(), "url": page.url}

    async def reload_page(self) -> Dict[str, Any]:
        """Reloads the active browser page."""
        page = await self.ensure_browser()
        await page.reload(wait_until="domcontentloaded", timeout=20000)
        return {"status": "success", "action": "reload", "title": await page.title(), "url": page.url}

    async def capture_screenshot(self, save_path: Optional[str] = None) -> str:
        """Captures a screenshot of the currently open desktop browser."""
        page = await self.ensure_browser()
        if not save_path:
            save_path = f"/tmp/browser_screenshot_{int(time.time())}.png"
        await page.screenshot(path=save_path)
        return save_path

    async def get_page_summary(self) -> Dict[str, Any]:
        """Returns details about the currently active browser page."""
        if self.page is None or self.page.is_closed():
            return {"open": False, "status": "Browser window is not open"}

        title = await self.page.title()
        url = self.page.url
        return {
            "open": True,
            "title": title,
            "url": url,
            "headless": False,
            "slow_mo": self.slow_mo,
        }

    async def execute_instruction(self, raw_instruction: str) -> Dict[str, Any]:
        """
        Interprets and executes a visual browser instruction.
        Supports:
          - open/goto/navigate <url>
          - search <query>
          - click <selector or visible text>
          - type/fill <selector> <text>
          - scroll [down/up] [distance]
          - screenshot [optional path]
          - slowmo <ms>
          - status / info
          - close / quit / exit
        """
        inst = raw_instruction.strip()
        lower = inst.lower()

        # 1. Close / Exit
        if lower in ["close", "exit", "quit", "stop", "close browser", "close window"]:
            msg = await self.close()
            return {"status": "success", "message": msg, "open": False}

        # 2. Status / Info
        if lower in ["status", "info", "page", "summary"]:
            return await self.get_page_summary()

        # 3. Navigation History & Refresh
        if lower in ["back", "go back", "previous"]:
            return await self.go_back()

        if lower in ["forward", "go forward", "next"]:
            return await self.go_forward()

        if lower in ["reload", "refresh", "refresh page", "reload page"]:
            return await self.reload_page()

        # 4. Keyboard Keys
        press_match = re.match(r"^(?:press|hit|key)\s+([a-zA-Z0-9_\-]+)$", inst, re.IGNORECASE)
        if press_match:
            key_name = press_match.group(1).capitalize()
            return await self.press_key(key_name)

        if lower in ["enter", "press enter", "hit enter"]:
            return await self.press_key("Enter")

        # 5. SlowMo adjustment
        slowmo_match = re.match(r"^slowmo\s+(\d+)$", inst, re.IGNORECASE)
        if slowmo_match:
            self.slow_mo = int(slowmo_match.group(1))
            return {"status": "success", "message": f"Visual pacing delay updated to slowMo={self.slow_mo}ms"}

        # 6. Screenshot
        if lower.startswith("screenshot") or lower.startswith("snap"):
            parts = inst.split(maxsplit=1)
            path = parts[1] if len(parts) > 1 else None
            saved = await self.capture_screenshot(path)
            return {"status": "success", "action": "screenshot", "file": saved}

        # 7. YouTube Search & Play
        yt_match = re.match(r"^(?:youtube|play|watch)\s+(.+)$", inst, re.IGNORECASE)
        if yt_match:
            q = yt_match.group(1).strip()
            return await self.search_youtube(q)

        # 8. Google / General Search
        search_match = re.match(r"^(?:search|google|find)\s+(.+)$", inst, re.IGNORECASE)
        if search_match:
            query = search_match.group(1).strip()
            return await self.search_google(query)

        # 9. Navigate / Open URL
        nav_match = re.match(r"^(?:open|goto|navigate|visit)\s+(.+)$", inst, re.IGNORECASE)
        if nav_match:
            url = nav_match.group(1).strip()
            return await self.navigate(url)

        # 10. Click
        click_match = re.match(r"^(?:click|press|tap)\s+(.+)$", inst, re.IGNORECASE)
        if click_match:
            target = click_match.group(1).strip().strip("\"'")
            return await self.human_click(target)

        # 11. Type / Fill
        type_two_match = re.match(r"^(?:type|fill|input)\s+([^\s]+)\s+(.+)$", inst, re.IGNORECASE)
        if type_two_match:
            selector = type_two_match.group(1).strip()
            text_to_type = type_two_match.group(2).strip().strip("\"'")
            return await self.human_type(selector, text_to_type)

        type_one_match = re.match(r"^(?:type|fill|input|enter)\s+(.+)$", inst, re.IGNORECASE)
        if type_one_match:
            text_to_type = type_one_match.group(1).strip().strip("\"'")
            return await self.human_type(None, text_to_type)

        # 12. Scroll
        scroll_match = re.match(r"^(?:scroll)\s*(down|up|top|bottom)?(?:\s+(\d+))?$", inst, re.IGNORECASE)
        if scroll_match:
            direction = scroll_match.group(1) or "down"
            dist = int(scroll_match.group(2)) if scroll_match.group(2) else 500
            return await self.human_scroll(direction=direction, distance=dist)

        # 13. Direct URL check
        if lower.startswith("http://") or lower.startswith("https://") or "localhost:" in lower or lower.startswith("www."):
            return await self.navigate(inst)

        # Default fallback: Treat as a Google search query
        return await self.search_google(inst)

    async def close(self) -> str:
        """Explicitly closes the browser window and cleans up resources."""
        async with self._lock:
            msg = "Browser was not running."
            if self.context:
                try:
                    await self.context.close()
                except Exception:
                    pass
                self.context = None

            if self.browser:
                try:
                    await self.browser.close()
                    msg = "Browser window closed successfully."
                except Exception:
                    pass
                self.browser = None

            if self.playwright:
                try:
                    await self.playwright.stop()
                except Exception:
                    pass
                self.playwright = None

            self.page = None
            self.is_running = False
            return msg


# Module-level convenience singleton
browser_agent = VisualBrowserManager.get_instance(slow_mo=500)

SOCKET_PATH = "/tmp/agy_browser.sock"


async def run_daemon():
    """Runs the persistent browser daemon listening on a Unix domain socket."""
    if os.path.exists(SOCKET_PATH):
        try:
            os.remove(SOCKET_PATH)
        except Exception:
            pass

    server_running = True

    async def _handle_request(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        nonlocal server_running
        try:
            data = await reader.read(65536)
            if not data:
                return
            req = json.loads(data.decode("utf-8"))
            action = req.get("action", "execute")
            instruction = req.get("instruction", "")

            if action == "execute":
                res = await browser_agent.execute_instruction(instruction)
            elif action == "status":
                res = await browser_agent.get_page_summary()
            elif action == "close":
                msg = await browser_agent.close()
                res = {"status": "success", "message": msg, "open": False}
                server_running = False
            else:
                res = {"status": "error", "message": f"Unknown action: {action}"}

            resp_bytes = json.dumps(res).encode("utf-8")
            writer.write(resp_bytes)
            await writer.drain()
        except Exception as err:
            err_b = json.dumps({"status": "error", "message": str(err)}).encode("utf-8")
            writer.write(err_b)
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()
            if not server_running:
                logger.info("Daemon received close command. Exiting...")
                asyncio.get_event_loop().call_later(0.5, lambda: sys.exit(0))

    server = await asyncio.start_unix_server(_handle_request, path=SOCKET_PATH)
    logger.info(f"Visual Browser Daemon running on {SOCKET_PATH}")

    async with server:
        await server.serve_forever()


def is_daemon_running() -> bool:
    """Checks if the browser daemon Unix socket is responding."""
    if not os.path.exists(SOCKET_PATH):
        return False
    import socket
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        s.settimeout(1.0)
        s.connect(SOCKET_PATH)
        s.close()
        return True
    except Exception:
        try:
            os.remove(SOCKET_PATH)
        except Exception:
            pass
        return False


def start_daemon_background():
    """Spawns the browser daemon as a detached background process."""
    env = os.environ.copy()
    if "DISPLAY" not in env:
        env["DISPLAY"] = ":0"
    if "WAYLAND_DISPLAY" not in env and os.path.exists("/run/user/1000/wayland-0"):
        env["WAYLAND_DISPLAY"] = "wayland-0"

    python_bin = sys.executable
    subprocess.Popen(
        [python_bin, str(Path(__file__).resolve()), "--daemon"],
        env=env,
        start_new_session=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    # Wait up to 5s for socket
    for _ in range(25):
        time.sleep(0.2)
        if is_daemon_running():
            return True
    return False


async def client_send_instruction(instruction: str, timeout: float = 60.0) -> Dict[str, Any]:
    """Sends an instruction to the persistent browser daemon."""
    if not is_daemon_running():
        started = start_daemon_background()
        if not started:
            # Fallback to local in-process execution
            return await browser_agent.execute_instruction(instruction)

    reader, writer = await asyncio.open_unix_connection(SOCKET_PATH)
    req = {"action": "execute", "instruction": instruction}
    writer.write(json.dumps(req).encode("utf-8"))
    await writer.drain()

    raw_resp = await asyncio.wait_for(reader.read(65536), timeout=timeout)
    writer.close()
    await writer.wait_closed()
    return json.loads(raw_resp.decode("utf-8"))


# CLI Entrypoint
async def _main():
    if "--daemon" in sys.argv:
        logging.basicConfig(level=logging.INFO)
        await run_daemon()
        return

    if len(sys.argv) < 2:
        print("Usage:")
        print("  python3 browser_agent.py <instruction>")
        print("Examples:")
        print("  python3 browser_agent.py 'search facebook.com'")
        print("  python3 browser_agent.py 'open https://facebook.com'")
        print("  python3 browser_agent.py 'click Log In'")
        print("  python3 browser_agent.py status")
        print("  python3 browser_agent.py close")
        sys.exit(1)

    instruction = " ".join(sys.argv[1:])
    print(f"[*] Dispatching instruction to persistent visual browser: {instruction}")
    res = await client_send_instruction(instruction)
    print(f"[+] Result: {json.dumps(res, indent=2)}")


if __name__ == "__main__":
    asyncio.run(_main())
