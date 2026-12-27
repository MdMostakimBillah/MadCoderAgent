#!/usr/bin/env python3
"""
voice_orchestrator.py - Master Voice & Tool Orchestration Engine
===============================================================
Binds real-time voice input, bilingual intent routing, human-like reactions,
event-driven action narration, native desktop control (mouse, keyboard, apps,
windows, UI elements), visual browser automation, and strict sandboxing.

Flow
----
1. Human acknowledgement (never a robotic "You said ... Executing now")
2. Deterministic desktop plan (voice_intents) when the instruction is a
   mouse / keyboard / app / window / system command
3. Playwright browser automation for web instructions
4. Instruction engine (diagnostics, shell, directories)
5. Antigravity agent fallback for open-ended work
"""

import asyncio
import os
import re
import time
import urllib.parse
from collections import deque
from typing import Any, Dict, List, Optional, Tuple

from vad_killswitch import vad_controller
from action_narrator import action_narrator
from sandbox_manager import sandbox_manager
from voice_persona import persona
from voice_intents import parse_voice_plan, is_affirmative, is_negative, VoiceAction, VoicePlan
from desktop_executor import desktop_executor
import voice_call_server


KNOWN_SITES = {
    "youtube": "https://www.youtube.com",
    "ইউটিউব": "https://www.youtube.com",
    "google": "https://www.google.com",
    "গুগল": "https://www.google.com",
    "github": "https://github.com",
    "গিটহাব": "https://github.com",
    "facebook": "https://www.facebook.com",
    "ফেসবুক": "https://www.facebook.com",
    "twitter": "https://twitter.com",
    "টুইটার": "https://twitter.com",
    "x": "https://x.com",
    "reddit": "https://www.reddit.com",
    "রেডিট": "https://www.reddit.com",
    "wikipedia": "https://www.wikipedia.org",
    "উইকিপিডিয়া": "https://www.wikipedia.org",
    "chatgpt": "https://chatgpt.com",
    "gemini": "https://gemini.google.com",
    "netflix": "https://www.netflix.com",
    "নেটফ্লিক্স": "https://www.netflix.com",
    "amazon": "https://www.amazon.com",
    "আমাজন": "https://www.amazon.com",
    "linkedin": "https://www.linkedin.com",
    "লিঙ্কডইন": "https://www.linkedin.com",
    "stackoverflow": "https://stackoverflow.com",
    "স্ট্যাকওভারফ্লো": "https://stackoverflow.com",
    "gmail": "https://mail.google.com",
    "জিমেইল": "https://mail.google.com",
    "duckduckgo": "https://duckduckgo.com",
    "yahoo": "https://www.yahoo.com",
}


def parse_browser_voice_command(text: str) -> Tuple[Optional[str], Optional[str], Optional[str], Optional[str]]:
    """
    Parses natural bilingual voice instructions into Playwright browser actions.
    Returns: (browser_action_cmd, target_or_query, en_narration, bn_narration)
    """
    cleaned = text.strip()
    lower = cleaned.lower()

    # 0. Single word site or direct site navigation
    for site, url in KNOWN_SITES.items():
        if lower == site or (site in lower and any(v in lower for v in ["open", "go to", "visit", "launch", "start", "খোলো", "ওপেন", "যাও", "দেখাও", "চালু"])):
            return f"open {url}", site, f"Opening {site} on desktop...", f"মনিটরে {site} খোলা হচ্ছে..."

    # 1. Close browser
    if any(k in lower for k in ["close browser", "exit browser", "close window", "quit browser", "ব্রাউজার বন্ধ", "উইন্ডো বন্ধ"]):
        return "close", "", "Closing browser window...", "ব্রাউজার উইন্ডো বন্ধ করা হচ্ছে..."

    # 2. Screenshot
    if any(k in lower for k in ["screenshot", "snap", "capture screen", "স্ক্রিনশট", "ছবি তোলো"]):
        return "screenshot", "", "Capturing browser screenshot on desktop...", "ব্রাউজারের স্ক্রিনশট নেওয়া হচ্ছে..."

    # 3. Navigation History & Refresh
    if any(k in lower for k in ["go back", "back page", "previous page", "পিছনে যাও", "পূর্বের পেজে যাও", "পেছনে যাও"]):
        return "back", "", "Navigating back to previous page...", "পূর্ববর্তী পেজে ফিরে যাওয়া হচ্ছে..."

    if any(k in lower for k in ["go forward", "forward page", "next page", "সামনে যাও", "পরের পেজে যাও"]):
        return "forward", "", "Navigating forward to next page...", "পরবর্তী পেজে যাওয়া হচ্ছে..."

    if any(k in lower for k in ["reload", "refresh", "refresh page", "রিফ্রেশ", "রিলোড"]):
        return "reload", "", "Reloading the current page...", "পেজটি রিফ্রেশ করা হচ্ছে..."

    # 4. Keyboard Keys (Enter)
    if any(k in lower for k in ["press enter", "hit enter", "enter button", "এন্টার চাপো", "এন্টার প্রেস করো"]):
        return "press Enter", "Enter", "Pressing Enter key...", "এন্টার চাপ দেওয়া হচ্ছে..."

    # 5. YouTube Search & Playback
    yt_search_bn = re.search(r"ইউটিউবে\s*(.+?)\s*(?:সার্চ|খুঁজুন|অনুসন্ধান|চালাও|দেখাও)", cleaned, re.IGNORECASE)
    if yt_search_bn:
        q = yt_search_bn.group(1).strip()
        return f"youtube {q}", q, f"Searching YouTube for '{q}'...", f"ইউটিউবে '{q}' খোঁজা হচ্ছে..."

    play_bn = re.search(r"(.+?)\s*(?:গান|ভিডিও)\s*(?:চালাও|দেখাও)", cleaned, re.IGNORECASE)
    if play_bn:
        q = play_bn.group(1).replace("ইউটিউবে", "").strip()
        return f"youtube {q}", q, f"Playing '{q}' on YouTube...", f"ইউটিউবে '{q}' চালানো হচ্ছে..."

    if any(k in cleaned for k in ["গান চালাও", "ভিডিও চালাও", "চালিয়ে দাও"]):
        q = cleaned.replace("গান", "").replace("ভিডিও", "").replace("চালাও", "").replace("চালিয়ে দাও", "").replace("ইউটিউবে", "").strip()
        q = q or "music"
        return f"youtube {q}", q, f"Playing '{q}' on YouTube...", f"ইউটিউবে '{q}' চালানো হচ্ছে..."

    yt_search_en = re.search(r"(?:search\s+youtube\s+for|search\s+on\s+youtube|play|watch)\s+(.+)", cleaned, re.IGNORECASE)
    if yt_search_en:
        q = yt_search_en.group(1).replace("on youtube", "").replace("on yt", "").strip()
        return f"youtube {q}", q, f"Searching YouTube for '{q}'...", f"ইউটিউবে '{q}' খোঁজা হচ্ছে..."

    if lower.startswith("play ") or "play " in lower:
        q = lower.split("play ", 1)[1].replace("on youtube", "").strip()
        if q:
            return f"youtube {q}", q, f"Playing '{q}' on YouTube...", f"ইউটিউবে '{q}' চালানো হচ্ছে..."

    if "youtube" in lower and any(v in lower for v in ["search", "play", "find"]):
        q = lower.replace("search", "").replace("youtube", "").replace("for", "").replace("on", "").replace("play", "").strip()
        if q:
            return f"youtube {q}", q, f"Searching YouTube for '{q}'...", f"ইউটিউবে '{q}' খোঁজা হচ্ছে..."

    # 6. Scroll
    if any(k in lower for k in ["scroll to top", "scroll top", "একদম উপরে যাও", "টপে যাও"]):
        return "scroll top", "top", "Scrolling to page top...", "পেজের একদম উপরে যাওয়া হচ্ছে..."

    if any(k in lower for k in ["scroll to bottom", "scroll bottom", "একদম নিচে যাও", "নিচে নামাও"]):
        return "scroll bottom", "bottom", "Scrolling to page bottom...", "পেজের একদম নিচে যাওয়া হচ্ছে..."

    if any(k in lower for k in ["scroll down", "নিচে স্ক্রোল", "নিচে যাও", "নিচে নামাও", "স্ক্রোল করো"]):
        return "scroll down", "down", "Scrolling page down...", "পেজটি নিচে স্ক্রোল করা হচ্ছে..."

    if any(k in lower for k in ["scroll up", "উপরে স্ক্রোল", "উপরে যাও", "উপরে তোলো"]):
        return "scroll up", "up", "Scrolling page up...", "পেজটি উপরে স্ক্রোল করা হচ্ছে..."

    # 7. Open Known Sites
    for site, url in KNOWN_SITES.items():
        if site in lower and any(v in lower for v in ["open", "go to", "visit", "launch", "start", "খোলো", "ওপেন", "যাও", "দেখাও", "চালু"]):
            return f"open {url}", site, f"Opening {site} on desktop...", f"মনিটরে {site} খোলা হচ্ছে..."

    # 8. Click on element or text
    click_bn = re.search(r"(.+?)\s*(?:এ|তে|বাটনে)?\s*ক্লিক\s*করো", cleaned, re.IGNORECASE)
    if click_bn:
        target = click_bn.group(1).replace("বাটন", "").strip()
        return f"click {target}", target, f"Locating and clicking '{target}' on screen...", f"স্ক্রিনে '{target}' বাটনে ক্লিক করা হচ্ছে..."

    click_en = re.search(r"(?:click|tap|press)(?:\s+on)?\s+(.+)", cleaned, re.IGNORECASE)
    if click_en:
        target = click_en.group(1).strip()
        return f"click {target}", target, f"Locating and clicking '{target}' on screen...", f"স্ক্রিনে '{target}' বাটনে ক্লিক করা হচ্ছে..."

    # 9. Type / Input text
    type_bn = re.search(r"(.+?)\s*(?:টাইপ\s*করো|লেখো)", cleaned, re.IGNORECASE)
    if type_bn:
        text_content = type_bn.group(1).replace("সার্চ বক্সে", "").replace("টেক্সট", "").strip()
        return f"type {text_content}", text_content, f"Typing '{text_content}' on page...", f"পেজে '{text_content}' টাইপ করা হচ্ছে..."

    type_en = re.search(r"(?:type|enter|input|write)\s+(.+)", cleaned, re.IGNORECASE)
    if type_en:
        text_content = type_en.group(1).replace("in search", "").replace("text", "").strip()
        return f"type {text_content}", text_content, f"Typing '{text_content}' on page...", f"পেজে '{text_content}' টাইপ করা হচ্ছে..."

    # 10. Google Search
    search_bn = re.search(r"(?:গুগলে\s*)?(.+?)\s*(?:সার্চ|খুঁজুন|অনুসন্ধান)\s*করো", cleaned, re.IGNORECASE)
    if search_bn:
        q = search_bn.group(1).replace("গুগলে", "").strip()
        return f"search {q}", q, f"Searching Google for '{q}' on your screen...", f"গুগলে '{q}' সার্চ করা হচ্ছে..."

    search_en = re.search(r"(?:search(?:\s+for|\s+on\s+google)?|google|find)\s+(.+)", cleaned, re.IGNORECASE)
    if search_en:
        q = search_en.group(1).strip()
        return f"search {q}", q, f"Searching Google for '{q}' on your screen...", f"গুগলে '{q}' সার্চ করা হচ্ছে..."

    # 11. Direct URL / Open Navigation
    open_en = re.search(r"(?:open|go to|navigate to|visit)\s+(.+)", cleaned, re.IGNORECASE)
    if open_en:
        dest = open_en.group(1).strip()
        url = dest if dest.startswith("http") else f"https://{dest}" if "." in dest else f"https://www.google.com/search?q={urllib.parse.quote_plus(dest)}"
        return f"open {url}", dest, f"Navigating to {dest}...", f"ব্রাউজারে {dest} খোলা হচ্ছে..."

    # 12. General Browser or Web App Fallback
    if any(k in lower for k in ["browser", "chrome", "web app", "webapp", "web", "ব্রাউজার", "ওয়েব"]):
        return "open https://www.google.com", "Google", "Opening browser homepage on your screen...", "মনিটরে ব্রাউজার খোলা হচ্ছে..."

    return None, None, None, None


async def _safe_send_ws(websocket, data: dict):
    if websocket:
        try:
            await websocket.send_json(data)
        except Exception:
            pass


class VoiceOrchestrator:
    def __init__(self):
        self.active_task: Optional[asyncio.Task] = None
        self._last_cmd_text: str = ""
        self._last_cmd_time: float = 0.0
        self._last_plan: Optional[VoicePlan] = None
        self._last_summary: str = ""
        self._history: deque = deque(maxlen=20)

        # Pending destructive action awaiting "yes"
        self.pending_plan: Optional[VoicePlan] = None
        self.pending_lang: str = "en"
        self.pending_ws: Any = None
        self.pending_text: str = ""

        # Register this orchestrator as the voice handler
        voice_call_server.register_agent_dispatcher(self.handle_voice_instruction)

        # Barge-in silences TTS; the narrator already flushes itself.
        vad_controller.register_barge_in_callback(self.on_barge_in)

    def on_barge_in(self):
        """Speech is silenced instantly; current tool work keeps running."""
        print("⚡ [ORCHESTRATOR] User barged in — speech silenced, task continues.")

    def cancel_active_task(self):
        if self.active_task and not self.active_task.done():
            self.active_task.cancel()
            print("🛑 [ORCHESTRATOR] Cancelled active tool execution task.")

    # ------------------------------------------------------------------
    # Entry point
    # ------------------------------------------------------------------
    async def handle_voice_instruction(self, text: str, lang: str, websocket=None):
        now = time.time()
        cleaned = text.strip().lower()
        is_bn = persona.is_bengali(lang, text)

        # Confirmation replies take priority
        if self.pending_plan is not None:
            if is_affirmative(text):
                plan = self.pending_plan
                pending_lang = self.pending_lang
                pending_ws = self.pending_ws
                self._clear_pending()
                self._start(self._run_desktop_plan(plan, pending_lang, pending_ws, confirmed=True))
                return
            if is_negative(text):
                pending_lang = self.pending_lang or lang
                self._clear_pending()
                msg = persona.cancelled(pending_lang)
                await action_narrator.narrate(msg, mood="calm")
                await _safe_send_ws(websocket, {"type": "narration", "text": msg, "status": "cancelled"})
                return
            # A different command cancels the pending question.
            self._clear_pending()

        # Deduplicate identical instruction received within 3.5 seconds
        if cleaned and cleaned == self._last_cmd_text and (now - self._last_cmd_time) < 3.5:
            print(f"⚡ [ORCHESTRATOR] Deduplicating rapid repeat instruction: '{cleaned}'")
            return
        self._last_cmd_text = cleaned
        self._last_cmd_time = now

        # Explicit verbal halt
        from speech_recognizer import speech_recognizer
        if speech_recognizer.is_halt_command(text):
            self.cancel_active_task()
            halt_ack = persona.halt(lang)
            await action_narrator.narrate(halt_ack, mood="serious")
            await _safe_send_ws(websocket, {"type": "narration", "text": halt_ack, "status": "halted"})
            return

        # Lightweight memory commands
        if re.match(r"^(repeat( that| last command| last)?|again|আবার করো|আবার বলো)$", cleaned):
            if self._last_plan:
                self._start(self._run_desktop_plan(self._last_plan, lang, websocket))
            else:
                msg = "I haven't done anything yet." if not is_bn else "আমি এখনো কিছু করিনি।"
                await action_narrator.narrate(msg, mood="calm")
            return
        if re.search(r"\b(what did you do|what happened|last action|কী করলে|কি করেছ)\b", cleaned):
            msg = self._last_summary or ("Nothing yet." if not is_bn else "এখনো কিছু করিনি।")
            await action_narrator.narrate(msg, mood="calm")
            return

        # A brand-new instruction replaces the ongoing task
        if self.active_task and not self.active_task.done():
            print(f"🔄 [ORCHESTRATOR] Replacing ongoing task with new instruction: '{text}'")
            self.active_task.cancel()

        self._start(self._execute_workflow(text, lang, websocket))

    def _start(self, coro):
        self.active_task = asyncio.create_task(coro)

    def _clear_pending(self):
        self.pending_plan = None
        self.pending_ws = None
        self.pending_text = ""

    # ------------------------------------------------------------------
    # Main dispatcher
    # ------------------------------------------------------------------
    async def _execute_workflow(self, text: str, lang: str, websocket=None):
        vad_controller.is_tool_running = True
        is_bn = persona.is_bengali(lang, text)
        try:
            plan = None
            try:
                plan = parse_voice_plan(text)
            except Exception as exc:
                print(f"⚠️ [INTENT PARSER] {exc}")

            if plan and plan.needs_confirmation():
                self._ask_confirmation(plan, lang, websocket, text)
                return

            if plan:
                await self._run_desktop_plan(plan, lang, websocket)
                return

            # Web / browser instructions
            if await self._run_browser_workflow(text, lang, websocket):
                return

            # Diagnostics / terminal / Antigravity
            if await self._run_engine_workflow(text, lang, websocket):
                return

            # Open-ended agent fallback
            await self._run_agent_workflow(text, lang, websocket)

        except asyncio.CancelledError:
            print("⚠️ [ORCHESTRATOR] Task aborted due to voice barge-in.")
        except Exception as exc:
            err_msg = persona.failure(lang, str(exc))
            await action_narrator.narrate(err_msg, mood="sorry")
            await _safe_send_ws(websocket, {"type": "narration", "text": err_msg, "status": "error"})
        finally:
            vad_controller.is_tool_running = False

    def _ask_confirmation(self, plan: VoicePlan, lang: str, websocket, text: str):
        self.pending_plan = plan
        self.pending_lang = lang
        self.pending_ws = websocket
        self.pending_text = text
        label = plan.confirmation_label(lang)
        message = persona.confirm(lang, label)
        print(f"❓ [CONFIRMATION] {message}")
        asyncio.create_task(action_narrator.narrate(message, mood="serious"))
        asyncio.create_task(_safe_send_ws(websocket, {
            "type": "narration",
            "text": message,
            "status": "confirm",
        }))

    # ------------------------------------------------------------------
    # Desktop plan execution
    # ------------------------------------------------------------------
    async def _run_desktop_plan(self, plan: VoicePlan, lang: str, websocket=None, confirmed: bool = False):
        vad_controller.is_tool_running = True
        try:
            first = plan.actions[0]
            ack = persona.action_ack(lang, self._ack_kind(first), self._ack_target(first))
            await action_narrator.narrate(ack, mood="friendly")
            await _safe_send_ws(websocket, {
                "type": "transcription",
                "text": plan.original,
                "repeat": ack,
                "lang": lang,
            })

            async def on_progress(phase: str, item, index: int):
                if phase == "start" and index > 0 and isinstance(item, VoiceAction):
                    step_ack = persona.action_ack(lang, self._ack_kind(item), self._ack_target(item))
                    await action_narrator.narrate(step_ack, mood="friendly")
                    await _safe_send_ws(websocket, {"type": "narration", "text": step_ack, "status": "working"})

            # Locking or powering off stops audio playback; let the ack finish.
            if first.kind in ("system.lock", "system.power"):
                await asyncio.sleep(1.6)

            execution = await desktop_executor.execute(plan, lang, on_progress)
            last = execution.steps[-1] if execution.steps else None

            if not execution.ok and last is not None:
                # If the UI element wasn't accessible, try browser automation.
                fallback = last.fallback_browser or last.action.kind == "system.screenshot"
                if fallback and self._browser_ready():
                    print("↩️ [DESKTOP] Falling back to browser automation.")
                    handled = await self._run_browser_workflow(plan.original, lang, websocket, quiet_ack=True)
                    if handled:
                        return

                msg = persona.failure(lang, last.summary(lang))
                await action_narrator.narrate(msg, mood="sorry")
                await _safe_send_ws(websocket, {
                    "type": "narration",
                    "text": msg,
                    "status": "error",
                    "data": last.data,
                })
                self._last_summary = msg
                return

            self._last_plan = plan
            self._history.append({"text": plan.original, "at": time.time(), "ok": True})

            # Locking / powering off ends the session; do not talk over it.
            if last and last.action.kind in ("system.lock", "system.power"):
                self._last_summary = last.summary(lang)
                return

            kind = self._done_kind(last.action) if last else "generic"
            target = self._ack_target(last.action) if last else ""
            detail = self._spoken_detail(execution, lang)
            if last and last.action.kind in (
                "window.list", "system.battery", "system.wifi", "system.volume", "system.workspace",
            ) and last.summary(lang):
                done = last.summary(lang)
            else:
                done = persona.action_done(lang, kind, target=target, detail=detail)
            await action_narrator.narrate(done, mood="happy")

            await _safe_send_ws(websocket, {
                "type": "desktop_output",
                "title": "Desktop Action",
                "text": execution.summary(lang) or done,
                "steps": [
                    {
                        "kind": step.action.kind,
                        "params": step.action.params,
                        "ok": step.ok,
                        "summary": step.summary(lang),
                    }
                    for step in execution.steps
                ],
            })
            self._last_summary = done

        except asyncio.CancelledError:
            raise
        except Exception as exc:
            msg = persona.failure(lang, str(exc))
            await action_narrator.narrate(msg, mood="sorry")
            await _safe_send_ws(websocket, {"type": "narration", "text": msg, "status": "error"})
        finally:
            vad_controller.is_tool_running = False

    def _browser_ready(self) -> bool:
        try:
            import browser_agent
            return bool(browser_agent.is_daemon_running())
        except Exception:
            return False

    @staticmethod
    def _looks_like_shell(command: str) -> bool:
        import shlex
        import shutil
        try:
            first = shlex.split(command)[0]
        except Exception:
            return False
        builtins = {
            "cd", "ls", "cat", "echo", "pwd", "grep", "find", "mkdir", "rm", "cp", "mv",
            "chmod", "chown", "touch", "df", "free", "ps", "kill", "git", "python3",
            "python", "pip", "dnf", "systemctl", "journalctl", "ip", "curl", "clear",
        }
        return bool(shutil.which(first)) or first in builtins or first.startswith(("./", "/", "~/"))

    @staticmethod
    def _ack_kind(action: VoiceAction) -> str:
        kind = action.kind
        if kind in ("app.open", "app.open_path"):
            return "open"
        if kind in ("app.close", "browser.close"):
            return "close"
        if kind == "app.focus":
            return "focus"
        if kind == "mouse.click" or kind == "element.click":
            return "click"
        if kind == "mouse.scroll":
            return "scroll"
        if kind.startswith("mouse."):
            return "mouse"
        if kind == "key.type" or kind == "element.type":
            return "type"
        if kind == "key.press":
            return "key"
        if kind.startswith("system."):
            return "system"
        return "generic"

    @staticmethod
    def _done_kind(action: VoiceAction) -> str:
        kind = action.kind
        if kind in ("app.open", "app.open_path"):
            return "open"
        if kind in ("app.close", "browser.close"):
            return "close"
        if kind in ("app.focus", "window.focus"):
            return "focus"
        if kind in ("mouse.click", "element.click"):
            return "click"
        if kind == "mouse.scroll":
            return "scroll"
        if kind.startswith("mouse."):
            return "mouse"
        if kind in ("key.type", "element.type"):
            return "type"
        if kind == "key.press":
            return "key"
        if kind.startswith("system.") or kind == "window.list":
            return "system"
        return "generic"

    @staticmethod
    def _ack_target(action: VoiceAction) -> str:
        p = action.params
        if action.kind in ("app.open", "app.open_path"):
            return p.get("name") or os.path.basename(p.get("path", "")) or ""
        if action.kind in ("app.close", "app.focus", "window.focus"):
            return p.get("name", "")
        if action.kind in ("element.click", "element.type"):
            return p.get("name", "")
        return ""

    @staticmethod
    def _spoken_detail(execution, lang: str) -> str:
        steps = execution.steps
        if not steps:
            return ""
        if len(steps) == 1:
            summary = steps[0].summary(lang)
            # Avoid repeating "Done — Done"
            if summary.lower() in ("done.", "clicked it.", "moved the cursor.", "scrolled.", "typed it."):
                return ""
            return summary.rstrip(".")
        return ""

    # ------------------------------------------------------------------
    # Browser workflow
    # ------------------------------------------------------------------
    async def _run_browser_workflow(self, text: str, lang: str, websocket=None, quiet_ack: bool = False) -> bool:
        browser_cmd, target, en_narr, bn_narr = parse_browser_voice_command(text)
        if not browser_cmd:
            return False

        is_bn = persona.is_bengali(lang, text)
        if not quiet_ack:
            ack_kind = "search" if browser_cmd.startswith(("search", "youtube")) else (
                "play" if browser_cmd.startswith("open https://www.youtube") else "open"
            )
            ack = persona.action_ack(lang, ack_kind, target or "")
            await action_narrator.narrate(ack, mood="friendly")
            await _safe_send_ws(websocket, {
                "type": "transcription",
                "text": text,
                "repeat": ack,
                "lang": lang,
            })

        pre_msg = bn_narr if is_bn else en_narr
        await action_narrator.narrate(pre_msg, mood="friendly")
        await _safe_send_ws(websocket, {
            "type": "narration",
            "text": pre_msg,
            "action": browser_cmd,
            "target": target,
        })

        import browser_agent
        res = await browser_agent.client_send_instruction(browser_cmd)

        if res.get("status") == "error":
            err_msg = res.get("message", "Action failed")
            post_msg = persona.failure(lang, err_msg)
            await action_narrator.narrate(post_msg, mood="sorry")
            await _safe_send_ws(websocket, {"type": "narration", "text": post_msg, "status": "error"})
            self._last_summary = post_msg
            return True

        title = res.get("title", "")
        if browser_cmd.startswith("youtube"):
            done = persona.action_done(lang, "search", target=target or "")
        elif browser_cmd.startswith("search"):
            done = persona.action_done(lang, "search", target=target or "")
        elif browser_cmd.startswith("click"):
            done = persona.action_done(lang, "click", target=target or "")
        elif browser_cmd.startswith("type"):
            done = persona.action_done(lang, "type")
        elif browser_cmd.startswith("press"):
            done = persona.action_done(lang, "key")
        elif browser_cmd == "back":
            done = "আগের পেজে ফিরে এসেছি।" if is_bn else "Back to the previous page."
        elif browser_cmd == "forward":
            done = "পরের পেজে গেলাম।" if is_bn else "Went forward."
        elif browser_cmd == "reload":
            done = "পেজটি রিফ্রেশ করেছি।" if is_bn else "Page reloaded."
        elif browser_cmd.startswith("scroll"):
            done = persona.action_done(lang, "scroll")
        elif browser_cmd == "close":
            done = persona.action_done(lang, "close", target="browser")
        elif browser_cmd == "screenshot":
            done = "স্ক্রিনশট সেভ করেছি।" if is_bn else "Screenshot saved."
        elif browser_cmd.startswith("open"):
            done = persona.action_done(lang, "open", target=title or target or "")
        else:
            done = persona.success(lang, title)

        await action_narrator.narrate(done, mood="happy")
        await _safe_send_ws(websocket, {
            "type": "terminal_output" if browser_cmd == "screenshot" else "agent_output",
            "title": f"Browser: {browser_cmd[:40]}",
            "text": done,
            "data": res,
        })
        self._last_summary = done
        return True

    # ------------------------------------------------------------------
    # Instruction engine / shell / diagnostics
    # ------------------------------------------------------------------
    async def _run_engine_workflow(self, text: str, lang: str, websocket=None) -> bool:
        from core.engine import InstructionEngine
        engine = InstructionEngine()
        title, resolved_cmd, direct_desc = engine.resolve_instruction(text)

        if direct_desc:
            clean_speech = re.sub(r"<[^>]+>", "", direct_desc).strip()
            first_line = persona.speakable(clean_speech.splitlines()[0] if clean_speech else "", 160)
            if first_line:
                await action_narrator.narrate(first_line, mood="calm")
            await _safe_send_ws(websocket, {
                "type": "terminal_output",
                "title": title or "System Output",
                "stdout": clean_speech,
            })
            self._last_summary = first_line
            return True

        if not resolved_cmd:
            return False

        if resolved_cmd.startswith("agy "):
            await self._run_agent_command(resolved_cmd, title or "AI task", lang, websocket)
            return True

        if resolved_cmd.startswith("__"):
            return False

        # The engine falls back to echoing unknown text as a shell command.
        # Only run it if it really looks like a shell command.
        if resolved_cmd.strip() == text.strip() and not self._looks_like_shell(resolved_cmd):
            return False

        ack = persona.action_ack(lang, "system", title or "")
        await action_narrator.narrate(ack, mood="friendly")
        await _safe_send_ws(websocket, {"type": "narration", "text": ack, "command": resolved_cmd})

        exit_code, stdout, stderr = await self._run_with_progress(
            resolved_cmd, cwd=engine.cwd, timeout=30, lang=lang, subject=title or "that"
        )
        clean_out = (stdout or "").strip()
        first_line = persona.speakable(clean_out.splitlines()[0] if clean_out else "", 140)
        done = persona.success(lang, first_line) if first_line else persona.success(lang)
        await action_narrator.narrate(done, mood="happy")
        await _safe_send_ws(websocket, {
            "type": "terminal_output",
            "title": title,
            "command": resolved_cmd,
            "stdout": clean_out,
            "stderr": stderr,
        })
        self._last_summary = done
        return True

    async def _run_agent_workflow(self, text: str, lang: str, websocket=None) -> None:
        from core.engine import InstructionEngine
        from core.custom_models import custom_models_manager
        import shlex
        engine = InstructionEngine()
        if custom_models_manager.is_custom_model(engine.model_id):
            ack = persona.thinking(lang)
            await action_narrator.narrate(ack, mood="calm")
            await _safe_send_ws(websocket, {"type": "narration", "text": ack, "title": f"Voice Instruction: {text[:35]}"})
            ok, reply = await asyncio.to_thread(
                custom_models_manager.chat_completion,
                engine.model_id,
                text,
            )
            clean_out = (reply or "").strip()
            summary = persona.speakable(clean_out, 180)
            done = persona.success(lang, summary) if (ok and summary) else (clean_out or persona.success(lang))
            await action_narrator.narrate(done, mood="happy" if ok else "calm")
            await _safe_send_ws(websocket, {
                "type": "agent_output",
                "title": f"Voice Instruction: {text[:35]}",
                "text": clean_out or done,
            })
            self._last_summary = done
            return

        flags = engine.get_mode_flags()
        flags_str = " ".join(flags) if flags else ""
        desktop_ctl = os.path.join(os.path.dirname(os.path.abspath(__file__)), "desktop_control.py")
        desktop_hint = (
            "\n\nIf this request needs desktop control, use the JSON CLI: "
            f"python3 {shlex.quote(desktop_ctl)} <mouse|keyboard|app|window|element|system> ..."
        )
        agy_cmd = f"agy {flags_str} --model {engine.model_id} -p {shlex.quote(text + desktop_hint)}".strip()
        await self._run_agent_command(agy_cmd, f"Voice Instruction: {text[:35]}", lang, websocket)

    async def _run_agent_command(self, agy_cmd: str, title: str, lang: str, websocket=None) -> None:
        ack = persona.thinking(lang)
        await action_narrator.narrate(ack, mood="calm")
        await _safe_send_ws(websocket, {"type": "narration", "text": ack, "title": title})

        exit_code, stdout, stderr = await self._run_with_progress(
            agy_cmd, cwd=os.path.dirname(os.path.abspath(__file__)), timeout=120, lang=lang, subject=title
        )
        clean_out = re.sub(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])", "", stdout or stderr or "").strip()
        lines = [ln.strip() for ln in clean_out.splitlines() if ln.strip()]
        summary = persona.speakable(lines[-1] if lines else "", 180)
        done = persona.success(lang, summary) if summary else persona.success(lang)
        await action_narrator.narrate(done, mood="happy")
        await _safe_send_ws(websocket, {
            "type": "agent_output",
            "title": title,
            "text": clean_out or done,
        })
        self._last_summary = done

    async def _run_with_progress(self, command: str, cwd: str, timeout: int, lang: str, subject: str = ""):
        """Runs a command, narrating a human 'still working' line if it drags."""
        task = asyncio.create_task(
            sandbox_manager.execute_sandboxed_command(command, cwd=cwd, timeout=timeout)
        )
        started = time.monotonic()
        next_nudge = 7.0
        while True:
            done, _ = await asyncio.wait({task}, timeout=next_nudge)
            if task in done:
                return await task
            elapsed = time.monotonic() - started
            if elapsed >= timeout:
                task.cancel()
                return 124, "", f"timeout after {timeout}s"
            await action_narrator.narrate(persona.working(lang, subject), mood="calm")
            next_nudge = 10.0


# Singleton instance
voice_orchestrator = VoiceOrchestrator()
