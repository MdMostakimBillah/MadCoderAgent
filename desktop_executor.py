#!/usr/bin/env python3
"""
desktop_executor.py - Runs a VoicePlan on the real desktop
=========================================================
Converts `voice_intents.VoiceAction` objects into `desktop_control`
calls, off the asyncio event loop. Returns spoken-ready summaries in
English and Bengali plus structured data for the UI.
"""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from desktop_control import get_controller
from voice_intents import VoiceAction, VoicePlan


@dataclass
class StepResult:
    ok: bool
    action: VoiceAction
    summary_en: str = ""
    summary_bn: str = ""
    data: Dict[str, Any] = field(default_factory=dict)
    fallback_browser: bool = False

    def summary(self, lang: str) -> str:
        if lang == "bn" and self.summary_bn:
            return self.summary_bn
        return self.summary_en


@dataclass
class PlanExecution:
    ok: bool
    steps: List[StepResult]
    summary_en: str = ""
    summary_bn: str = ""
    noisy: bool = False

    def summary(self, lang: str) -> str:
        if lang == "bn" and self.summary_bn:
            return self.summary_bn
        return self.summary_en

    @property
    def failed_step(self) -> Optional[StepResult]:
        for step in self.steps:
            if not step.ok:
                return step
        return None


def _short(text: str, limit: int = 120) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    return text if len(text) <= limit else text[: limit - 3].rsplit(" ", 1)[0] + "..."


class DesktopExecutor:
    def __init__(self):
        self.controller = get_controller()

    async def execute(self, plan: VoicePlan, lang: str = "en", on_progress=None) -> PlanExecution:
        steps: List[StepResult] = []
        for index, action in enumerate(plan.actions):
            if on_progress:
                await on_progress("start", action, index)
            try:
                step = await asyncio.to_thread(self._run, action, lang)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                step = StepResult(False, action, summary_en=f"Error: {exc}", summary_bn=f"ত্রুটি: {exc}", data={"error": str(exc)})
            steps.append(step)
            if on_progress:
                await on_progress("done" if step.ok else "error", step, index)
            if not step.ok:
                break

        ok = all(step.ok for step in steps) and len(steps) == len(plan.actions)
        summary_en = steps[-1].summary_en if steps else ""
        summary_bn = steps[-1].summary_bn if steps else ""
        return PlanExecution(ok=ok, steps=steps, summary_en=summary_en, summary_bn=summary_bn)

    # ------------------------------------------------------------------
    def _run(self, action: VoiceAction, lang: str) -> StepResult:
        kind = action.kind
        p = action.params
        c = self.controller

        if kind == "app.open":
            name = p.get("name", "")
            res = c.open_app(name, wait=0.15)
            if not res.get("ok"):
                error = res.get("error", "App not found")
                suggestions = res.get("suggestions") or []
                if suggestions:
                    error += f" Try: {', '.join(suggestions[:3])}."
                return StepResult(False, action, error, error, res)
            app_name = res.get("app", name)
            return StepResult(True, action, f"{app_name} is open.", f"{app_name} খোলা হয়েছে।", res)

        if kind == "app.open_path":
            res = c.open_path(p.get("path", ""))
            label = os.path.basename(res.get("path", p.get("path", ""))) or p.get("path", "")
            if not res.get("ok"):
                return StepResult(False, action, res.get("error", "Not found"), res.get("error", "পাওয়া যায়নি"), res)
            return StepResult(True, action, f"Opened {label}.", f"{label} খোলা হয়েছে।", res)

        if kind == "app.close":
            res = c.close_app(p.get("name", ""))
            name = (res.get("app") or p.get("name", "")).split("/")[-1].split(".")[-1]
            if not res.get("ok"):
                return StepResult(False, action, res.get("error", "Could not close it"), res.get("error", "বন্ধ করা যায়নি"), res)
            return StepResult(True, action, f"{name} is closed.", f"{name} বন্ধ করা হয়েছে।", res)

        if kind == "app.focus":
            res = c.focus_app(p.get("name", ""))
            if not res.get("ok"):
                return StepResult(False, action, res.get("error", "Could not focus it"), res.get("error", "ফোকাস করা যায়নি"), res)
            app_name = res.get("app") or p.get("name", "")
            return StepResult(True, action, f"Switched to {app_name}.", f"{app_name}-এ switch করেছি।", res)

        if kind == "window.list":
            res = c.list_windows()
            windows = res.get("windows", [])
            names = []
            for window in windows:
                title = window.get("name") or window.get("app", "").split(".")[-1]
                if title and title not in names and title != "Main stage":
                    names.append(title)
            listing = ", ".join(names[:5]) if names else "nothing"
            return StepResult(
                True, action,
                f"You have {len(names)} windows open: {listing}.",
                f"{len(names)}টি উইন্ডো খোলা আছে: {listing}.",
                res,
            )

        if kind == "window.focus":
            res = c.focus_window(p.get("name", ""))
            return StepResult(res.get("ok", False), action, f"Focused {p.get('name', 'the window')}.", "উইন্ডোতে গেলাম।", res)

        if kind == "mouse.move":
            res = c.move_mouse(int(p.get("x", 0)), int(p.get("y", 0)))
            return StepResult(res.get("ok", False), action, "Moved the cursor.", "কার্সার সরিয়েছি।", res)

        if kind == "mouse.move_rel":
            res = c.move_mouse_relative(int(p.get("dx", 0)), int(p.get("dy", 0)))
            return StepResult(res.get("ok", False), action, "Moved the cursor.", "কার্সার সরিয়েছি।", res)

        if kind == "mouse.click":
            res = c.click(p.get("button", "left"), int(p.get("count", 1)), p.get("x"), p.get("y"))
            label = "Double-clicked." if int(p.get("count", 1)) == 2 else "Clicked."
            return StepResult(res.get("ok", False), action, label, "ক্লিক করেছি।", res)

        if kind == "mouse.drag":
            if "x1" in p:
                res = c.drag(int(p["x1"]), int(p["y1"]), int(p.get("x2", 0)), int(p.get("y2", 0)))
            else:
                res = c.drag_to(int(p.get("x2", 0)), int(p.get("y2", 0)))
            return StepResult(res.get("ok", False), action, "Dragged it.", "ড্র্যাগ করেছি।", res)

        if kind == "mouse.scroll":
            res = c.scroll(int(p.get("amount", -5)), p.get("x"), p.get("y"))
            return StepResult(res.get("ok", False), action, "Scrolled.", "স্ক্রল করেছি।", res)

        if kind == "key.press":
            res = c.press_keys(p.get("chord", "Return"))
            chord = p.get("chord", "")
            return StepResult(res.get("ok", False), action, f"Pressed {chord}.", f"{chord} চেপেছি।", res)

        if kind == "key.type":
            text = p.get("text", "")
            res = c.type_text(text)
            if not res.get("ok"):
                return StepResult(False, action, res.get("error", "Could not type"), "টাইপ করা যায়নি", res)
            return StepResult(True, action, "Typed it.", "লিখে দিয়েছি।", res)

        if kind == "element.click":
            name = p.get("name", "")
            res = c.click_element(name, p.get("app"), count=int(p.get("count", 1)))
            if not res.get("ok"):
                return StepResult(
                    False, action,
                    f"I couldn't find {name} on screen.",
                    f"{name} স্ক্রিনে খুঁজে পাইনি।",
                    res,
                    fallback_browser=action.fallback_browser,
                )
            return StepResult(True, action, f"Clicked {name}.", f"{name}-এ ক্লিক করেছি।", res)

        if kind == "element.type":
            name = p.get("name", "")
            text = p.get("text", "")
            res = c.atspi.call("set_text", name=name, text=text, app=p.get("app"))
            if not res.get("ok"):
                return StepResult(False, action, f"I couldn't find the {name} field.", f"{name} ফিল্ড পাইনি।", res)
            if res.get("method") == "paste":
                paste = c.type_text(text, paste=True)
                if not paste.get("ok"):
                    return StepResult(False, action, paste.get("error", "Paste failed"), "পেস্ট করা যায়নি", paste)
            return StepResult(True, action, f"Typed into {name}.", f"{name}-এ লিখেছি।", res)

        if kind == "system.volume":
            res = c.volume(p.get("value", "status"))
            if not res.get("ok"):
                return StepResult(False, action, res.get("error", "Volume failed"), "ভলিউম বদলানো যায়নি", res)
            if res.get("muted"):
                return StepResult(True, action, "Muted.", "মিউট করা আছে।", res)
            volume = res.get("volume", 0)
            return StepResult(True, action, f"Volume is at {volume} percent.", f"ভলিউম এখন {volume} শতাংশ।", res)

        if kind == "system.media":
            res = c.media(p.get("value", "play-pause"))
            if not res.get("ok"):
                return StepResult(False, action, res.get("error", "No media player"), "মিডিয়া প্লেয়ার পাওয়া যায়নি", res)
            return StepResult(True, action, "Done.", "হয়ে গেছে।", res)

        if kind == "system.lock":
            res = c.lock_screen()
            if not res.get("ok"):
                return StepResult(False, action, res.get("error", "Lock failed"), "লক করা যায়নি", res)
            return StepResult(True, action, "Screen locked.", "স্ক্রিন লক করা হয়েছে।", res)

        if kind == "system.screenshot":
            res = c.screenshot()
            if not res.get("ok"):
                return StepResult(False, action, res.get("error", "Screenshot failed"), "স্ক্রিনশট নেওয়া যায়নি", res)
            return StepResult(True, action, "Screenshot saved.", "স্ক্রিনশট সেভ করেছি।", res)

        if kind == "system.battery":
            res = c.battery()
            if not res.get("ok"):
                return StepResult(False, action, res.get("error", "No battery"), "ব্যাটারি পাওয়া যায়নি", res)
            percent = res.get("percent", -1)
            status = res.get("status", "")
            return StepResult(True, action, f"Battery is at {percent} percent, {status.lower()}.", f"ব্যাটারি {percent} শতাংশ, {status.lower()}।", res)

        if kind == "system.wifi":
            res = c.wifi(p.get("value", "status"))
            if not res.get("ok"):
                return StepResult(False, action, res.get("error", "Wi-Fi action failed"), "ওয়াইফাই কাজ করেনি", res)
            if "wifi" in res:
                state = "on" if res.get("wifi") else "off"
                return StepResult(True, action, f"Wi-Fi is {state}.", f"ওয়াইফাই {state}।", res)
            return StepResult(True, action, f"Wi-Fi turned {p.get('value')}.", f"ওয়াইফাই {p.get('value')} করা হয়েছে।", res)

        if kind == "system.workspace":
            res = c.switch_workspace(direction=p.get("direction"), index=p.get("index"))
            if not res.get("ok"):
                return StepResult(False, action, res.get("error", "Workspace switch failed"), "ওয়ার্কস্পেস বদলানো যায়নি", res)
            return StepResult(True, action, "Switched workspace.", "ওয়ার্কস্পেস বদলেছি।", res)

        if kind == "system.power":
            value = p.get("value", "poweroff")
            command = ["systemctl", "reboot"] if value == "reboot" else ["systemctl", "poweroff"]
            try:
                subprocess.Popen(command, start_new_session=True)
                return StepResult(True, action, "Shutting down now.", "বন্ধ করে দিচ্ছি।", {"command": command})
            except Exception as exc:
                return StepResult(False, action, str(exc), str(exc), {"error": str(exc)})

        if kind == "shell":
            return StepResult(False, action, "shell handled upstream", "shell handled upstream", {"delegate": "shell"})

        if kind.startswith("browser."):
            return StepResult(False, action, "browser handled upstream", "browser handled upstream", {"delegate": "browser"})

        return StepResult(False, action, f"Unsupported action: {kind}", f"অসমর্থিত অ্যাকশন: {kind}", {})


# Singleton
desktop_executor = DesktopExecutor()
