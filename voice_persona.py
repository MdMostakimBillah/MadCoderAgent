#!/usr/bin/env python3
"""
voice_persona.py - Human-Like Voice Reactions
=============================================
Turns machine events into short, natural, non-repetitive speech.

Design rules
------------
* Speak like a person: contractions, small reactions, no robot phrases
  such as "You said ... Executing now".
* Never repeat the same line twice in a row.
* Match the user's language (English / Bengali), including natural
  code-switching that Bangla speakers actually use.
* Keep spoken lines short so TTS starts fast. Details belong on screen.
* Give every tool event a human reaction: ack, thinking, success, failure,
  surprise, clarification, confirmation.
"""

from __future__ import annotations

import random
import re
from collections import deque
from dataclasses import dataclass
from typing import Deque, Dict, List, Optional


@dataclass
class Mood:
    """Prosody hints consumed by the TTS layer."""
    name: str = "friendly"
    rate: str = "+4%"
    pitch: str = "+2Hz"
    volume: str = "+0%"


MOODS: Dict[str, Mood] = {
    "friendly": Mood("friendly", "+4%", "+2Hz", "+0%"),
    "happy": Mood("happy", "+8%", "+6Hz", "+0%"),
    "calm": Mood("calm", "-2%", "-1Hz", "+0%"),
    "serious": Mood("serious", "-4%", "-4Hz", "+0%"),
    "sorry": Mood("sorry", "-6%", "-5Hz", "+0%"),
    "excited": Mood("excited", "+11%", "+8Hz", "+0%"),
}


class HumanPersona:
    """Context-aware bilingual reaction generator."""

    def __init__(self, name: str = "MadCoder"):
        self.name = name
        self._recent: Dict[str, Deque[str]] = {}
        self._turn = 0

    # ------------------------------------------------------------------
    # Core picking machinery
    # ------------------------------------------------------------------
    @staticmethod
    def is_bengali(lang: str = "", text: str = "") -> bool:
        if lang and ("bn" in lang.lower() or "bangla" in lang.lower()):
            return True
        return bool(re.search(r"[\u0980-\u09FF]", text or ""))

    def _pick(self, key: str, options: List[str]) -> str:
        if not options:
            return ""
        recent = self._recent.setdefault(key, deque(maxlen=3))
        available = [line for line in options if line not in recent]
        choice = random.choice(available or options)
        recent.append(choice)
        self._turn += 1
        return choice

    def _say(self, lang: str, en: List[str], bn: List[str], key: str) -> str:
        return self._pick(key, bn if self.is_bengali(lang) else en)

    # ------------------------------------------------------------------
    # Reactions
    # ------------------------------------------------------------------
    def ack(self, lang: str = "en", action: str = "generic", target: str = "") -> str:
        """Instant human acknowledgement, spoken while work starts."""
        target = (target or "").strip()
        key = f"ack:{action}"
        if self.is_bengali(lang):
            pools = {
                "open": [f"আচ্ছা, {target} খুলে দিচ্ছি।" if target else "আচ্ছা, খুলে দিচ্ছি।",
                         f"ঠিক আছে, {target} আনি।" if target else "ঠিক আছে, আনি।",
                         f"ওকে, {target} চালু করছি।" if target else "ওকে, চালু করছি।"],
                "click": [f"আচ্ছা, {target}-এ ক্লিক করছি।" if target else "আচ্ছা, ক্লিক করছি।",
                          "ঠিক আছে, ওখানে ক্লিক করছি।",
                          "দেখছি... ক্লিক করে দিচ্ছি।"],
                "type": ["আচ্ছা, লিখে দিচ্ছি।", "ঠিক আছে, টাইপ করছি।", "ওকে, লেখা শুরু করলাম।"],
                "focus": [f"আচ্ছা, {target}-এ যাচ্ছি।" if target else "আচ্ছা, সামনে আনছি।",
                          f"ঠিক আছে, {target} সামনে আনছি।" if target else "ঠিক আছে, আনছি।"],
                "key": ["আচ্ছা, কী চাপ দিচ্ছি।", "ঠিক আছে।"],
                "scroll": ["আচ্ছা, স্ক্রল করছি।", "দেখছি, স্ক্রল করে দিচ্ছি।"],
                "mouse": ["আচ্ছা, কার্সার সরাচ্ছি।", "ঠিক আছে, মাউস নিচ্ছি।"],
                "search": [f"আচ্ছা, {target} খুঁজে দেখছি।" if target else "আচ্ছা, খুঁজে দেখছি।",
                           "ঠিক আছে, খোঁজা শুরু করলাম।"],
                "play": [f"ওকে, {target} চালাই।" if target else "ওকে, চালাই।", "আচ্ছা, চালিয়ে দিচ্ছি।"],
                "system": ["আচ্ছা, ঠিক করে দিচ্ছি।", "ওকে, এক সেকেন্ড।"],
                "close": [f"আচ্ছা, {target} বন্ধ করছি।" if target else "আচ্ছা, বন্ধ করছি।", "ঠিক আছে, বন্ধ করে দিচ্ছি।"],
                "generic": ["আচ্ছা, করে দিচ্ছি।", "ঠিক আছে, একটু দেখি।", "ওকে, শুরু করছি।", "হ্যাঁ, এইমাত্র।"],
            }
        else:
            pools = {
                "open": [f"Okay, opening {target}." if target else "Okay, opening it now.",
                         f"Sure, {target} coming up." if target else "Sure, coming up.",
                         f"Alright, launching {target}." if target else "Alright, launching it."],
                "click": [f"Okay, clicking {target}." if target else "Okay, clicking it.",
                          "Alright, clicking there.",
                          "On it — clicking that now."],
                "type": ["Okay, typing that.", "Sure, let me type it.", "Alright, typing now."],
                "focus": [f"Okay, bringing up {target}." if target else "Okay, bringing it up.",
                          f"Sure, switching to {target}." if target else "Sure, switching over."],
                "key": ["Okay, pressing that.", "Got it."],
                "scroll": ["Okay, scrolling.", "Sure, scrolling now."],
                "mouse": ["Okay, moving the cursor.", "Got it, moving the mouse."],
                "search": [f"Let me search for {target}." if target else "Let me search that.",
                           "Okay, searching now."],
                "play": [f"Okay, playing {target}." if target else "Okay, playing it.", "Sure, let's play it."],
                "system": ["Okay, doing that now.", "Sure, one second."],
                "close": [f"Okay, closing {target}." if target else "Okay, closing it.", "Alright, closing it."],
                "generic": ["Okay, on it.", "Got it — doing that now.", "Sure thing.", "Alright, let me handle that.",
                            "Okay, here we go."],
            }
        return self._say(lang, pools["generic"], pools["generic"], key) if action not in pools else self._say(
            lang, pools[action], pools[action], key
        )

    def thinking(self, lang: str = "en", subject: str = "") -> str:
        en = ["Hmm, let me think for a second.", "Okay, let me take a look.", "Give me a moment.",
              "Let me figure that out.", "Alright, checking now."]
        bn = ["একটু ভেবে দেখি...", "দাঁড়ান, দেখি...", "এক সেকেন্ড...", "আচ্ছা, দেখে নিচ্ছি।"]
        return self._say(lang, en, bn, "thinking")

    def working(self, lang: str = "en", subject: str = "") -> str:
        en = [f"Still working on {subject}." if subject else "Still working on it.",
              "Almost there.", "Just a little longer.", "Working on it."]
        bn = [f"{subject} নিয়ে কাজ করছি।" if subject else "কাজ চলছে।", "প্রায় হয়ে গেছে।", "একটু সময় লাগছে।"]
        return self._say(lang, en, bn, "working")

    def success(self, lang: str = "en", detail: str = "") -> str:
        detail = (detail or "").strip().rstrip(".")
        en = [f"Done — {detail}." if detail else "Done.", "There you go.", "All set.",
              f"Okay, that's done. {detail}." if detail else "Okay, that's done.",
              "Nice, it worked.", "Finished."]
        bn = [f"হয়ে গেছে — {detail}।" if detail else "হয়ে গেছে।", "এইতো, হয়ে গেল।",
              "বেশ, কাজ শেষ।", f"ঠিক আছে, {detail}।" if detail else "ঠিক আছে, হয়ে গেছে।",
              "দেখুন, হয়ে গেছে।"]
        return self._say(lang, en, bn, "success")

    def failure(self, lang: str = "en", reason: str = "") -> str:
        reason = self._short_reason(reason)
        en = [f"Hmm, that didn't work. {reason}".strip(), f"Sorry, I hit a snag. {reason}".strip(),
              f"That failed. {reason}".strip(), "Hmm, something went wrong there."]
        bn = [f"উফ, কাজটা হলো না। {reason}".strip(), f"দুঃখিত, একটু সমস্যা হয়েছে। {reason}".strip(),
              f"পারলাম না। {reason}".strip(), "হুম, কোথাও গোলমাল হয়েছে।"]
        return self._say(lang, en, bn, "failure")

    def not_found(self, lang: str = "en", name: str = "") -> str:
        name = (name or "").strip()
        en = [f"I couldn't find {name}." if name else "I couldn't find that.",
              f"Hmm, I don't see {name} anywhere." if name else "Hmm, I don't see it.",
              f"Sorry, no {name} on screen." if name else "Sorry, it's not on screen."]
        bn = [f"{name} খুঁজে পাচ্ছি না।" if name else "ওটা খুঁজে পাচ্ছি না।",
              f"হুম, {name} তো দেখা যাচ্ছে না।" if name else "হুম, দেখা যাচ্ছে না।",
              f"দুঃখিত, {name} পেলাম না।" if name else "দুঃখিত, পেলাম না।"]
        return self._say(lang, en, bn, "not_found")

    def surprise(self, lang: str = "en", note: str = "") -> str:
        note = (note or "").strip()
        en = [f"Oh, {note}" if note else "Oh, interesting.", "Ah, that's already open.",
              "Hmm, looks like it was already running."]
        bn = [f"ওহ, {note}" if note else "ওহ, Interesting!", "আরে, এটা তো আগেই খোলা ছিল।",
              "হুম, মনে হচ্ছে আগে থেকেই চলছিল।"]
        return self._say(lang, en, bn, "surprise")

    def confirm(self, lang: str = "en", action: str = "") -> str:
        action = (action or "").strip()
        en = [f"Just to be sure — {action}? Say yes or no." if action else "Are you sure? Say yes or no.",
              f"Do you really want me to {action}? Yes or no?" if action else "Should I go ahead? Yes or no."]
        bn = [f"নিশ্চিত তো? {action}? হ্যাঁ বা না বলুন।" if action else "আপনি নিশ্চিত? হ্যাঁ বা না বলুন।",
              f"সত্যিই {action} করব? হ্যাঁ বা না বলুন।" if action else "আমি এগিয়ে যাব? হ্যাঁ বা না বলুন।"]
        return self._say(lang, en, bn, "confirm")

    def cancelled(self, lang: str = "en") -> str:
        en = ["Okay, cancelled.", "No problem — I won't do it.", "Alright, leaving it alone."]
        bn = ["ঠিক আছে, বাতিল করলাম।", "আচ্ছা, করব না তাহলে।", "ঠিক আছে, থাক।"]
        return self._say(lang, en, bn, "cancelled")

    def clarify(self, lang: str = "en", what: str = "") -> str:
        what = (what or "").strip()
        en = [f"Sorry, {what} Could you say that again?" if what else "Sorry, I didn't catch that. Say it again?",
              "Hmm, I'm not sure what you mean. One more time?",
              "Could you rephrase that for me?"]
        bn = [f"দুঃখিত, {what} আবার বলবেন?" if what else "দুঃখিত, ঠিক বুঝতে পারিনি। আবার বলবেন?",
              "হুম, কী বলতে চাইছেন ঠিক বুঝলাম না। আরেকবার?",
              "একটু অন্যভাবে বলবেন?"]
        return self._say(lang, en, bn, "clarify")

    def listening(self, lang: str = "en") -> str:
        en = ["I'm listening.", "Go ahead.", "Yes?"]
        bn = ["বলুন, শুনছি।", "হ্যাঁ, বলুন।", "বলুন।"]
        return self._say(lang, en, bn, "listening")

    def halt(self, lang: str = "en") -> str:
        en = ["Stopped.", "Okay, I've stopped.", "All done — I stopped everything."]
        bn = ["থামিয়েছি।", "ঠিক আছে, সব থামিয়ে দিয়েছি।", "আচ্ছা, থেমে গেছি।"]
        return self._say(lang, en, bn, "halt")

    # ------------------------------------------------------------------
    # Action-specific phrasing for the executor
    # ------------------------------------------------------------------
    def action_ack(self, lang: str, action: str, target: str = "") -> str:
        return self.ack(lang, action=action, target=target)

    def action_done(self, lang: str, action: str, target: str = "", detail: str = "") -> str:
        target = (target or "").strip()
        detail = (detail or "").strip().rstrip(".")
        bangla = self.is_bengali(lang)
        key = f"done:{action}"

        if action == "open":
            pool_en = [f"{target} is open." if target else "It's open.", "Opened it.", "There it is."]
            pool_bn = [f"{target} খোলা হয়েছে।" if target else "খুলে দিয়েছি।", "এইতো, খুলে গেছে।", "খোলা হয়ে গেছে।"]
        elif action == "click":
            pool_en = ["Clicked it.", "Done — clicked.", "That's clicked."]
            pool_bn = ["ক্লিক করা হয়েছে।", "হয়ে গেছে, ক্লিক করেছি।", "ক্লিক হয়ে গেল।"]
        elif action == "type":
            pool_en = ["Typed it in.", "Done typing.", "Text is in."]
            pool_bn = ["লিখে দিয়েছি।", "টাইপ করা শেষ।", "লেখা হয়ে গেছে।"]
        elif action == "key":
            pool_en = ["Pressed it.", "Done."]
            pool_bn = ["চাপ দেওয়া হয়েছে।", "হয়ে গেছে।"]
        elif action == "scroll":
            pool_en = ["Scrolled.", "There you go."]
            pool_bn = ["স্ক্রল করেছি।", "এইতো।"]
        elif action == "close":
            pool_en = [f"{target} is closed." if target else "Closed it.", "Closed."]
            pool_bn = [f"{target} বন্ধ করা হয়েছে।" if target else "বন্ধ করে দিয়েছি।", "বন্ধ হয়ে গেছে।"]
        elif action == "focus":
            pool_en = [f"Switched to {target}." if target else "Switched over.", "There it is."]
            pool_bn = [f"{target}-এ চলে গেছি।" if target else "সুইচ করেছি।", "এইতো, সামনে এনেছি।"]
        elif action == "search":
            pool_en = [f"Here are the results for {target}." if target else "Here are the results.",
                       "Results are up.", "Found it."]
            pool_bn = [f"{target}-এর ফলাফল দেখাচ্ছে।" if target else "ফলাফল দেখাচ্ছে।", "ফলাফল এসে গেছে।"]
        elif action == "play":
            pool_en = [f"Playing {target}." if target else "It's playing.", "Started playing."]
            pool_bn = [f"{target} চালাচ্ছি।" if target else "চালিয়ে দিয়েছি।", "শুরু হয়ে গেছে।"]
        elif action == "system":
            pool_en = [f"Done — {detail}." if detail else "Done.", f"Okay. {detail}." if detail else "All set.",
                       "Okay, that's done."]
            pool_bn = [f"হয়ে গেছে — {detail}।" if detail else "হয়ে গেছে।", f"ঠিক আছে। {detail}।" if detail else "ঠিক আছে।"]
        else:
            pool_en = [f"Done — {detail}." if detail else "Done.", "All set.", "That's done."]
            pool_bn = [f"হয়ে গেছে — {detail}।" if detail else "হয়ে গেছে।", "ঠিক আছে, হয়ে গেছে।"]

        return self._pick(key, pool_bn if bangla else pool_en)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _short_reason(reason: str) -> str:
        reason = re.sub(r"<[^>]+>", "", reason or "").strip()
        reason = re.sub(r"\s+", " ", reason)
        if len(reason) > 90:
            reason = reason[:87].rsplit(" ", 1)[0] + "..."
        return reason

    @staticmethod
    def speakable(text: str, limit: int = 180) -> str:
        """Convert terminal/markdown output into a short spoken sentence."""
        text = re.sub(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])", "", text or "")
        text = re.sub(r"<[^>]+>", " ", text)
        text = re.sub(r"```.*?```", " ", text, flags=re.S)
        text = re.sub(r"[*_#`>|]", " ", text)
        text = re.sub(r"https?://\S+", "the link", text)
        text = re.sub(r"/[\w./-]{4,}", "the file", text)
        text = re.sub(r"\s+", " ", text).strip()
        if len(text) > limit:
            cut = text[:limit]
            if ". " in cut:
                cut = cut.rsplit(". ", 1)[0] + "."
            else:
                cut = cut.rsplit(" ", 1)[0] + "..."
            text = cut
        return text

    @staticmethod
    def mood_for(event: str) -> Mood:
        return MOODS.get(event, MOODS["friendly"])

    def warmup_phrases(self) -> List[str]:
        """Common short lines pre-synthesized at startup for instant speech."""
        return [
            "Okay, on it.",
            "Got it — doing that now.",
            "Sure thing.",
            "One second.",
            "Done.",
            "There you go.",
            "All set.",
            "Hmm, that didn't work.",
            "আচ্ছা, করে দিচ্ছি।",
            "ঠিক আছে, একটু দেখি।",
            "ওকে, শুরু করছি।",
            "এক সেকেন্ড...",
            "হয়ে গেছে।",
            "এইতো, হয়ে গেল।",
            "বেশ, কাজ শেষ।",
            "উফ, কাজটা হলো না।",
        ]


# Singleton used by the orchestrator
persona = HumanPersona()
