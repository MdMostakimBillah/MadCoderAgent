#!/usr/bin/env python3
"""
voice_intents.py - Bilingual Desktop Instruction Parser & Planner
=================================================================
Turns natural spoken instructions (English + Bengali) into a concrete,
ordered list of desktop actions: apps, windows, mouse, keyboard, UI
elements and system controls.

The parser is deterministic (no network round-trip) so the voice loop can
start acting immediately. When an instruction is not a desktop command it
returns None and the orchestrator falls back to browser automation, the
instruction engine, or the Antigravity agent.

Examples
--------
  "open firefox and go to github"          -> app.open + browser
  "move the mouse to 500 300 then click"   -> mouse.move + mouse.click
  "right click at 700 400"                 -> mouse.click(button=right)
  "double click the Save button"           -> element.click(count=2)
  "type hello world and press enter"       -> key.type + key.press
  "volume down, then lock the screen"      -> system.volume + system.lock
  "মাউস ৫০০ ৩০০ এ নাও তারপর ক্লিক করো"      -> mouse.move + mouse.click
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

BENGALI_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")

# Sites that must stay on the browser automation path
SITE_WORDS = {
    "youtube", "ইউটিউব", "google", "গুগল", "github", "গিটহাব", "facebook", "ফেসবুক",
    "twitter", "x.com", "reddit", "রেডিট", "wikipedia", "উইকিপিডিয়া", "chatgpt",
    "gemini", "netflix", "নেটফ্লিক্স", "amazon", "আমাজন", "linkedin", "linkedin",
    "stackoverflow", "gmail", "জিমেইল", "duckduckgo", "yahoo", "instagram",
    "whatsapp web", "messenger", "telegram web",
}

OPEN_VERBS = r"(?:open|launch|start|run|bring up|show me|খোলো|খুলে দাও|চালু করো|চালাও|ওপেন করো)"
CLOSE_VERBS = r"(?:close|quit|exit|kill|বন্ধ করো|বন্ধ|ক্লোজ করো)"
FOCUS_VERBS = r"(?:switch to|switch|focus|bring|go to|activate|সুইচ করো|ফোকাস করো|সামনে আনো)"

MODIFIER_WORDS = {
    "ctrl": "ctrl", "control": "ctrl", "alt": "alt", "shift": "shift",
    "super": "super", "meta": "super", "win": "super", "cmd": "super",
}

KEY_WORDS = {
    "enter": "Return", "return": "Return", "escape": "Escape", "esc": "Escape",
    "tab": "Tab", "space": "space", "spacebar": "space", "backspace": "BackSpace",
    "delete": "Delete", "del": "Delete", "insert": "Insert", "home": "Home",
    "end": "End", "pageup": "Page_Up", "page up": "Page_Up",
    "pagedown": "Page_Down", "page down": "Page_Down",
    "up": "Up", "down": "Down", "left": "Left", "right": "Right",
    "printscreen": "Print", "print screen": "Print", "capslock": "Caps_Lock",
}

HOTKEY_WORDS = {
    "copy": "ctrl+c", "paste": "ctrl+v", "cut": "ctrl+x", "undo": "ctrl+z",
    "redo": "ctrl+shift+z", "select all": "ctrl+a", "save": "ctrl+s",
    "find": "ctrl+f", "new tab": "ctrl+t", "close tab": "ctrl+w",
    "next tab": "ctrl+Tab", "previous tab": "ctrl+shift+Tab",
    "close window": "alt+F4", "minimize": "super+h", "minimize window": "super+h",
    "maximize": "super+Up", "maximize window": "super+Up",
    "unmaximize": "super+Down", "restore window": "super+Down",
    "show desktop": "super+d", "lock": "super+l", "lock screen": "super+l",
    "activities": "super", "file manager": "super+e", "settings": "super+i",
    "switch window": "alt+Tab", "next window": "alt+Tab",
    "previous window": "alt+shift+Tab",
}

CONFIRM_ACTIONS = {"app.close", "system.power", "app.kill"}


@dataclass
class VoiceAction:
    kind: str
    params: Dict[str, Any] = field(default_factory=dict)
    label: str = ""
    requires_confirmation: bool = False
    fallback_browser: bool = False

    def describe(self, lang: str = "en") -> str:
        if self.label:
            return self.label
        return self.kind.replace(".", " ")


@dataclass
class VoicePlan:
    actions: List[VoiceAction]
    original: str
    lang: str = "en"
    is_desktop: bool = True

    def needs_confirmation(self) -> bool:
        return any(action.requires_confirmation for action in self.actions)

    def confirmation_label(self, lang: str = "en") -> str:
        labels = [action.describe(lang) for action in self.actions if action.requires_confirmation]
        return ", ".join(labels) if labels else "do that"


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").translate(BENGALI_DIGITS)).strip()


def _lang(text: str) -> str:
    return "bn" if re.search(r"[\u0980-\u09FF]", text or "") else "en"


def _strip_punct(text: str) -> str:
    return text.strip().strip(" \t\r\n.,!?।;:\"'")


def _target_after(text: str, pattern: str) -> str:
    match = re.search(pattern, text, re.IGNORECASE)
    if not match:
        return ""
    return _strip_punct(match.group(1))


# ---------------------------------------------------------------------------
# Individual parsers
# ---------------------------------------------------------------------------
def _parse_number(text: str) -> Optional[int]:
    match = re.search(r"-?\d+", text)
    return int(match.group(0)) if match else None


def _parse_coords(text: str) -> Optional[Tuple[int, int]]:
    match = re.search(r"(\d{1,5})\s*(?:,|;|\bx\b|\s)\s*(\d{1,5})", text)
    if not match:
        return None
    return int(match.group(1)), int(match.group(2))


def _parse_mouse(segment: str, lang: str) -> Optional[List[VoiceAction]]:
    low = segment.lower()
    has_mouse_word = any(word in low for word in (
        "mouse", "cursor", "pointer", "মাউস", "কার্সার", "পয়েন্টার",
    ))

    # Drag (check before click)
    if re.search(r"\b(drag|ড্র্যাগ|টেনে)\b", low):
        coords = re.findall(r"(\d{1,5})\s*(?:,|;|\bx\b|\s)\s*(\d{1,5})", low)
        if len(coords) >= 2:
            (x1, y1), (x2, y2) = coords[0], coords[1]
            return [VoiceAction("mouse.drag", {"x1": int(x1), "y1": int(y1), "x2": int(x2), "y2": int(y2)}, "drag the mouse")]
        if len(coords) == 1:
            x2, y2 = int(coords[0][0]), int(coords[0][1])
            return [VoiceAction("mouse.drag", {"x2": x2, "y2": y2}, "drag the mouse")]

    # Click
    if re.search(r"\b(click|ক্লিক)\b", low):
        button = "left"
        count = 1
        if re.search(r"\b(right|রাইট)\b", low):
            button = "right"
        elif re.search(r"\b(middle|মিডল)\b", low):
            button = "middle"
        if re.search(r"\b(double|ডাবল|দুইবার|দুই বার)\b", low):
            count = 2
        elif re.search(r"\b(triple|ট্রিপল|তিনবার)\b", low):
            count = 3
        coords = _parse_coords(low)
        # "click Save" / "click Sign in" are element clicks, not blind clicks.
        target_match = re.search(r"(?:click|ক্লিক)\s+(?:on\s+)?(?:the\s+)?(.+)$", low)
        generic_target = target_match and target_match.group(1).strip() in (
            "here", "there", "now", "once", "twice", "it", "this", "that",
            "please", "করো", "কর", "দাও", "এখন", "এখানে", "ওখানে",
        )
        targeted = bool(target_match and re.search(r"[a-zA-Z\u0980-\u09FF]", target_match.group(1)) and not generic_target)
        if targeted and not coords and not has_mouse_word:
            return None
        params: Dict[str, Any] = {"button": button, "count": count}
        if coords:
            params["x"], params["y"] = coords
        label = f"{'double ' if count == 2 else ''}{button} click"
        return [VoiceAction("mouse.click", params, label)]

    # Scroll
    if re.search(r"\b(scroll|স্ক্রল|স্ক্রোল)\b", low):
        amount = 5
        direction = "down"
        if re.search(r"\b(up|উপরে|উপরে\s*স্ক্রল)\b", low):
            direction = "up"
        if re.search(r"\b(top|একদম উপরে)\b", low):
            return [VoiceAction("mouse.scroll", {"amount": 40}, "scroll to top")]
        if re.search(r"\b(bottom|একদম নিচে)\b", low):
            return [VoiceAction("mouse.scroll", {"amount": -40}, "scroll to bottom")]
        number = _parse_number(re.sub(r"\d{1,5}\s*(?:,|x)\s*\d{1,5}", "", low))
        if number:
            amount = max(1, min(abs(number), 60))
        if any(word in low for word in ("a bit", "little", "একটু", "slightly")):
            amount = 2
        amount = amount if direction == "up" else -amount
        params = {"amount": amount}
        coords = _parse_coords(low)
        if coords:
            params["x"], params["y"] = coords
        return [VoiceAction("mouse.scroll", params, f"scroll {direction}")]

    # Move
    if has_mouse_word or re.search(r"^(move|সরাও|নাও|নিয়ে যাও)", low):
        coords = _parse_coords(low)
        if coords:
            return [VoiceAction("mouse.move", {"x": coords[0], "y": coords[1]}, f"move the cursor to {coords[0]}, {coords[1]}")]
        direction_match = re.search(r"\b(up|down|left|right|উপরে|নিচে|বামে|ডানে)\b", low)
        if direction_match:
            direction = {"উপরে": "up", "নিচে": "down", "বামে": "left", "ডানে": "right"}.get(
                direction_match.group(1), direction_match.group(1)
            )
            amount = _parse_number(low) or 100
            amount = min(amount, 2000)
            dx = {"left": -amount, "right": amount}.get(direction, 0)
            dy = {"up": -amount, "down": amount}.get(direction, 0)
            return [VoiceAction("mouse.move_rel", {"dx": dx, "dy": dy}, f"move the cursor {direction}")]
    return None


def _parse_keyboard(segment: str, lang: str) -> Optional[List[VoiceAction]]:
    cleaned = _strip_punct(segment)
    low = cleaned.lower()

    # Type text
    type_match = re.match(
        r"^(?:type|write|enter text|টাইপ করো|টাইপ|লেখো|লিখে দাও)\s*[:,-]?\s*(.+)$",
        cleaned,
        re.IGNORECASE,
    )
    if type_match:
        content = type_match.group(1).strip()
        content = re.sub(r"^(?:the\s+)?(?:text|words?)\s+", "", content, flags=re.IGNORECASE)
        content = content.strip().strip("\"'")
        if content and not re.search(r"\b(in|into|on)\s+(?:the\s+)?(?:search|box|field|page|youtube|google)\b", content, re.IGNORECASE):
            return [VoiceAction("key.type", {"text": content}, f'type "{content[:40]}"')]

    # Explicit press/hit
    press_match = re.match(
        r"^(?:press|hit|tap|push|চাপো|চাপ দাও|প্রেস করো)\s+(?:the\s+)?(.+?)(?:\s+key|\s+বাটন)?$",
        cleaned,
        re.IGNORECASE,
    )
    if press_match:
        raw = press_match.group(1).strip().lower()
        raw = raw.replace(" plus ", "+").replace(" and ", "+").replace(" ", "+")
        parts = [part for part in raw.split("+") if part]
        mapped = []
        for part in parts:
            if part in MODIFIER_WORDS:
                mapped.append(MODIFIER_WORDS[part])
            elif part in KEY_WORDS:
                mapped.append(KEY_WORDS[part])
            elif re.fullmatch(r"f\d{1,2}", part):
                mapped.append(part.upper())
            elif len(part) == 1:
                mapped.append(part)
            else:
                mapped.append(part.capitalize())
        chord = "+".join(mapped)
        if chord:
            return [VoiceAction("key.press", {"chord": chord}, f"press {chord}")]

    # Named hotkeys (anchored so "lock the screen" is handled by the system parser)
    hotkey = None
    for name, chord in sorted(HOTKEY_WORDS.items(), key=lambda item: -len(item[0])):
        if re.match(rf"^(?:please\s+)?{re.escape(name)}\b", low):
            hotkey = (name, chord)
            break
    if hotkey:
        return [VoiceAction("key.press", {"chord": hotkey[1]}, f"press {hotkey[0]}")]

    # Bengali verb-final typing: "টার্মিনালে git status লেখো"
    bn_type = re.match(r"^(.*?)\s*(?:লেখো|টাইপ\s*করো|লিখে\s*দাও)\s*$", cleaned, re.IGNORECASE)
    if bn_type:
        content = _strip_punct(bn_type.group(1))
        if content:
            app_words = {
                "টার্মিনালে": "terminal", "টার্মিনাল": "terminal",
                "ফায়ারফক্সে": "firefox", "ফায়ারফক্স": "firefox",
                "ব্রাউজারে": "browser", "ব্রাউজার": "browser",
                "কোডে": "code", "কোড": "code",
                "ফাইলে": "files", "ফাইল": "files",
                "সেটিংসে": "settings", "সেটিংস": "settings",
            }
            for word, app_name in app_words.items():
                if content.startswith(word):
                    text = _strip_punct(content[len(word):])
                    if text:
                        return [
                            VoiceAction("app.focus", {"name": app_name}, f"switch to {app_name}"),
                            VoiceAction("key.type", {"text": text}, f'type "{text[:40]}"'),
                        ]
            # Plain "<text> লেখো"
            if not any(word in content for word in ("লেখা", "টেক্সট")):
                return [VoiceAction("key.type", {"text": content}, f'type "{content[:40]}"')]

    # Bare key names
    if low in KEY_WORDS:
        return [VoiceAction("key.press", {"chord": KEY_WORDS[low]}, f"press {low}")]

    return None


def _parse_element(segment: str, lang: str) -> Optional[List[VoiceAction]]:
    cleaned = _strip_punct(segment)
    low = cleaned.lower()
    ui_words = (
        "button", "icon", "link", "tab", "menu item", "menu", "checkbox",
        "check box", "field", "বাটন", "বাটনে", "আইকন", "লিংক", "মেনু", "ট্যাব", "ফিল্ড",
    )

    # "move the mouse to 500 300 then click" must go to the mouse parser, not
    # be mistaken for an element click on a phrase containing numbers.
    if re.search(r"(?:mouse|cursor|pointer|মাউস|কার্সার|পয়েন্টার)", low) and re.search(r"\d", low):
        return None

    # "click the Save button", "click Save in Firefox"
    click_match = re.search(
        r"(?:click|tap)\s+(?:on\s+)?(?:the\s+)?(.+?)(?:\s+(?:button|icon|link|tab|menu item|menu|checkbox|check box|field))?(?:\s+in\s+(.+))?$",
        cleaned,
        re.IGNORECASE,
    )
    if click_match:
        target = _strip_punct(click_match.group(1))
        app = _strip_punct(click_match.group(2) or "")
        explicit_ui = any(word in low for word in ui_words)
        # Bare "click at 500 300" belongs to the mouse parser; bare "click"
        # (no target) means click at the current pointer position.
        target_ok = bool(target) and not re.search(r"\d", target) and target.lower() not in (
            "here", "there", "now", "once", "twice", "it", "this", "that",
        )
        if target_ok and (explicit_ui or app or lang == "bn" or len(target.split()) <= 4):
            count = 2 if re.search(r"\b(double|ডাবল)\b", low) else 1
            params: Dict[str, Any] = {"name": target, "count": count}
            if app:
                params["app"] = app
            return [VoiceAction("element.click", params, f"click {target}", fallback_browser=True)]

    # Bengali verb-final: "<target> বাটনে ক্লিক করো"
    bn_click = re.search(
        r"(.+?)\s*(?:বাটনে|বাটন|আইকনে|আইকন|লিংকে|লিংক|মেনুতে|মেনু|ট্যাবে|ট্যাব|ফিল্ডে|ফিল্ড)?\s*ক্লিক\s*করো\s*$",
        cleaned,
        re.IGNORECASE,
    )
    if bn_click:
        target = _strip_punct(bn_click.group(1))
        target = re.sub(r"^(?:তারপর|এরপর|এবং)\s*", "", target).strip()
        if target and not re.fullmatch(r"(?:মাউস|কার্সার|পয়েন্টার)", target):
            count = 2 if re.search(r"ডাবল", cleaned) else 1
            return [VoiceAction("element.click", {"name": target, "count": count}, f"click {target}", fallback_browser=True)]

    # "type hello in the search box" / "search box এ hello লেখো"
    type_match = re.search(
        r"(?:type|write|লেখো|টাইপ করো)\s+(.+?)\s+(?:in|into|on|এ)\s+(?:the\s+)?(.+)$",
        cleaned,
        re.IGNORECASE,
    )
    if type_match:
        text = _strip_punct(type_match.group(1).strip("\"'"))
        field = _strip_punct(type_match.group(2))
        if text and field:
            return [VoiceAction("element.type", {"name": field, "text": text}, f"type in {field}")]

    return None


def _parse_app(segment: str, lang: str) -> Optional[List[VoiceAction]]:
    cleaned = _strip_punct(segment)
    low = cleaned.lower()

    # List windows / running apps
    if re.search(r"(what('| i)?s open|list (the )?windows|list (the )?apps|running apps|কী কী খোলা|কোন কোন অ্যাপ|উইন্ডো দেখাও)", low):
        return [VoiceAction("window.list", {}, "list open windows")]

    # Paths and folders
    path_match = re.search(r"(?:open|show|খোলো)\s+(?:the\s+)?(?:folder|directory|path|ফোল্ডার)\s+(.+)$", cleaned, re.IGNORECASE)
    if path_match:
        path = _strip_punct(path_match.group(1))
        return [VoiceAction("app.open_path", {"path": path}, f"open {path}")]

    # Close app
    close_match = re.match(rf"^{CLOSE_VERBS}\s+(?:the\s+)?(.+?)(?:\s+(?:app|application|window))?$", cleaned, re.IGNORECASE)
    if close_match:
        target = _strip_punct(close_match.group(1))
        if target and not any(site in target.lower() for site in SITE_WORDS):
            return [VoiceAction("app.close", {"name": target}, f"close {target}", requires_confirmation=True)]
        if target:
            return [VoiceAction("browser.close", {}, "close the browser")]

    # Focus / switch
    focus_match = re.match(rf"^{FOCUS_VERBS}\s+(?:the\s+)?(.+?)(?:\s+(?:app|application|window))?$", cleaned, re.IGNORECASE)
    if focus_match:
        target = _strip_punct(focus_match.group(1))
        if target and not any(site in target.lower() for site in SITE_WORDS) and "workspace" not in target.lower():
            return [VoiceAction("app.focus", {"name": target}, f"switch to {target}")]

    # Close app (Bengali verb-final)
    bn_close = re.match(r"^(.+?)\s*(?:বন্ধ\s*করো|বন্ধ\s*করে\s*দাও|ক্লোজ\s*করো)\s*$", cleaned, re.IGNORECASE)
    if bn_close:
        target = _strip_punct(bn_close.group(1))
        target = re.sub(r"^(?:সব|আমার)\s+", "", target).strip()
        if target and not any(site in target.lower() for site in SITE_WORDS):
            return [VoiceAction("app.close", {"name": target}, f"close {target}", requires_confirmation=True)]

    # Focus / switch (Bengali verb-final)
    bn_focus = re.match(r"^(.+?)\s*(?:সুইচ\s*করো|ফোকাস\s*করো|সামনে\s*আনো)\s*$", cleaned, re.IGNORECASE)
    if bn_focus:
        target = _strip_punct(bn_focus.group(1))
        if target:
            return [VoiceAction("app.focus", {"name": target}, f"switch to {target}")]

    # Open app (Bengali verb-final)
    bn_open = re.match(r"^(.+?)\s*(?:খোলো|খুলে\s*দাও|চালু\s*করো|ওপেন\s*করো|চালাও)\s*$", cleaned, re.IGNORECASE)
    if bn_open:
        target = _strip_punct(bn_open.group(1))
        target = re.sub(r"^(?:আমার|আমাকে)\s+", "", target).strip()
        lower_target = target.lower()
        if target and not any(site in lower_target for site in SITE_WORDS) \
                and not re.search(r"গান|ভিডিও|ওয়েবসাইট|ব্রাউজার", lower_target):
            return [VoiceAction("app.open", {"name": target}, f"open {target}")]

    # Open app
    open_match = re.match(rf"^{OPEN_VERBS}\s+(?:the\s+)?(.+?)(?:\s+(?:app|application))?$", cleaned, re.IGNORECASE)
    if open_match:
        target = _strip_punct(open_match.group(1))
        target = re.sub(r"^(?:my|আমার)\s+", "", target, flags=re.IGNORECASE).strip()
        if not target:
            return None
        lower_target = target.lower()
        # Website / search intents belong to browser automation.
        if any(site in lower_target for site in SITE_WORDS):
            return None
        if re.search(r"https?://|www\.|\.(com|org|net|io|dev|ai|bd|in)\b", lower_target):
            return None
        if re.search(r"\b(website|web page|url|link|browser|search|গান|ভিডিও)\b", lower_target):
            return None
        return [VoiceAction("app.open", {"name": target}, f"open {target}")]
    return None


def _parse_window(segment: str, lang: str) -> Optional[List[VoiceAction]]:
    low = segment.lower()
    if re.search(r"\b(minimi[sz]e|ছোট করো)\b", low):
        return [VoiceAction("key.press", {"chord": "super+h"}, "minimize the window")]
    if re.search(r"\b(maximi[sz]e|বড় করো)\b", low):
        return [VoiceAction("key.press", {"chord": "super+Up"}, "maximize the window")]
    if re.search(r"\b(show desktop|desktop দেখাও)\b", low):
        return [VoiceAction("key.press", {"chord": "super+d"}, "show the desktop")]
    return None


def _parse_system(segment: str, lang: str) -> Optional[List[VoiceAction]]:
    cleaned = _strip_punct(segment)
    low = cleaned.lower()

    if re.search(r"\b(volume|sound|শব্দ|ভলিউম)\b", low):
        if re.search(r"\b(mute|মিউট|চুপ)\b", low) or re.search(r"\bunmute\b", low):
            return [VoiceAction("system.volume", {"value": "toggle"}, "toggle mute")]
        if re.search(r"\b(up|increase|raise|বাড়াও|বাড়ান|বেশি)\b", low):
            return [VoiceAction("system.volume", {"value": "up"}, "turn the volume up")]
        if re.search(r"\b(down|decrease|lower|কমাও|কমান|কম)\b", low):
            return [VoiceAction("system.volume", {"value": "down"}, "turn the volume down")]
        return [VoiceAction("system.volume", {"value": "status"}, "check the volume")]

    if re.search(r"\b(play|pause|resume|next|previous|stop)\b", low) and re.search(r"\b(song|track|music|গান|মিউজিক)\b", low):
        if re.search(r"\bnext\b", low):
            value = "next"
        elif re.search(r"\bprevious|prev\b", low):
            value = "previous"
        elif re.search(r"\bpause\b", low):
            value = "pause"
        elif re.search(r"\bresume|play\b", low):
            value = "play-pause"
        else:
            value = "stop"
        return [VoiceAction("system.media", {"value": value}, f"music {value}")]

    if re.search(r"\b(lock|লক)\b", low) and re.search(r"\b(screen|pc|computer|desktop|স্ক্রিন)\b", low):
        return [VoiceAction("system.lock", {}, "lock the screen")]

    if re.search(r"\b(screenshot|screen shot|screen capture|স্ক্রিনশট)\b", low):
        return [VoiceAction("system.screenshot", {}, "take a screenshot")]

    if re.search(r"\b(battery|ব্যাটারি|চার্জ)\b", low):
        return [VoiceAction("system.battery", {}, "check the battery")]

    if re.search(r"\bwi-?fi\b", low):
        if re.search(r"\b(off|disable|বন্ধ)\b", low):
            return [VoiceAction("system.wifi", {"value": "off"}, "turn Wi-Fi off", requires_confirmation=True)]
        if re.search(r"\b(on|enable|চালু)\b", low):
            return [VoiceAction("system.wifi", {"value": "on"}, "turn Wi-Fi on")]
        return [VoiceAction("system.wifi", {"value": "status"}, "check Wi-Fi")]

    if re.search(r"\b(shut ?down|power off|reboot|restart|রিস্টার্ট|শাট\s*ডাউন|রিবুট|বন্ধ করে দাও)\b", low) and (
        re.search(r"\b(pc|computer|system|কম্পিউটার|পিসি|সিস্টেম)\b", low)
        or re.search(r"শাট\s*ডাউন|রিস্টার্ট|রিবুট", low)
    ):
        value = "reboot" if re.search(r"\b(reboot|restart|রিস্টার্ট|রিবুট)\b", low) else "poweroff"
        return [VoiceAction("system.power", {"value": value}, f"{value} the computer", requires_confirmation=True)]

    workspace = re.search(r"\bworkspace\s*(\d+)\b", low)
    if workspace:
        index = int(workspace.group(1))
        return [VoiceAction("system.workspace", {"index": index}, f"go to workspace {index}")]
    if re.search(r"\b(next workspace|switch workspace|পরের ওয়ার্কস্পেস)\b", low):
        return [VoiceAction("system.workspace", {"direction": "right"}, "switch workspace")]
    return None


def _parse_shell(segment: str) -> Optional[List[VoiceAction]]:
    cleaned = _strip_punct(segment)
    if re.match(r"^(run|execute|shell|bash|কমান্ড চালাও)\s+", cleaned, re.IGNORECASE):
        command = re.sub(r"^(run|execute|shell|bash|কমান্ড চালাও)\s+", "", cleaned, flags=re.IGNORECASE).strip()
        if command:
            return [VoiceAction("shell", {"command": command}, "run a command")]
    return None


# ---------------------------------------------------------------------------
# Step splitting & plan building
# ---------------------------------------------------------------------------
SPLIT_PATTERN = re.compile(
    r"\s*(?:,\s*(?=(?:and\s+)?(?:then\s+)?)|;\s*|।\s*|\bthen\b|\band then\b|\band also\b|\balso\b|\bতারপর\b|\bএরপর\b|\bএবং\b|\s+and\s+)\s*",
    re.IGNORECASE,
)

ACTION_HINTS = re.compile(
    r"(open|launch|close|quit|focus|switch|click|double|right|scroll|drag|move|type|write|press|hit|"
    r"copy|paste|undo|save|minimize|maximize|volume|mute|lock|screenshot|battery|wifi|workspace|"
    r"play|pause|next|previous|run|execute|list|show|খোলো|বন্ধ|ক্লিক|টাইপ|লেখো|চাপো|মাউস|কার্সার|"
    r"স্ক্রল|ভলিউম|শব্দ|মিউট|লক|স্ক্রিনশট|সুইচ|খোঁজো|চালাও)",
    re.IGNORECASE,
)


def _parse_segment(segment: str, lang: str) -> Optional[List[VoiceAction]]:
    segment = _strip_punct(segment)
    if not segment:
        return None
    # Order matters: mouse/element first (most specific), then keyboard,
    # apps, windows, system, shell.
    for parser in (_parse_element, _parse_mouse, _parse_app, _parse_window, _parse_system, _parse_keyboard):
        actions = parser(segment, lang)
        if actions:
            return actions
    return _parse_shell(segment)


def parse_voice_plan(text: str, max_steps: int = 6) -> Optional[VoicePlan]:
    """Parse a possibly compound instruction into an ordered action plan."""
    original = _norm(text)
    if not original:
        return None
    lang = _lang(original)

    # Never steal pure site/search/play commands from browser automation.
    lower = original.lower()
    if re.match(r"^(search|find|google|play|watch)\b", lower) and not re.search(r"\b(mouse|click|button|menu|key|press)\b", lower):
        return None
    if any(site in lower for site in SITE_WORDS) and re.search(r"\b(open|go to|visit|search|play|watch)\b", lower):
        return None

    # Split compound instructions, but only keep a split if every piece parses.
    pieces = [piece for piece in SPLIT_PATTERN.split(original) if piece and piece.strip()]
    if len(pieces) > 1:
        actions: List[VoiceAction] = []
        ok = True
        for piece in pieces[:max_steps]:
            parsed = _parse_segment(piece, lang)
            if not parsed:
                ok = False
                break
            actions.extend(parsed)
        if ok and actions:
            return VoicePlan(actions=actions, original=original, lang=lang)

    parsed = _parse_segment(original, lang)
    if parsed:
        return VoicePlan(actions=parsed, original=original, lang=lang)
    return None


def is_affirmative(text: str) -> bool:
    return bool(re.match(
        r"^(?:yes|yeah|yep|sure|okay|ok|do it|go ahead|confirm|হ্যাঁ|হা|ঠিক আছে|করো)(?=$|[\s,.!?।])",
        _norm(text).lower(),
    ))


def is_negative(text: str) -> bool:
    return bool(re.match(
        r"^(?:no|nope|don't|do not|cancel|stop|না|না না|বাতিল|করব না)(?=$|[\s,.!?।])",
        _norm(text).lower(),
    ))


# ---------------------------------------------------------------------------
# Self-test
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    samples = [
        "open firefox",
        "move the mouse to 500 300 then click",
        "right click at 700 400",
        "double click the Save button",
        "type hello world and press enter",
        "press ctrl+s",
        "volume down, then lock the screen",
        "close firefox",
        "switch to code",
        "scroll down a bit",
        "take a screenshot",
        "মাউস ৫০০ ৩০০ এ নাও তারপর ক্লিক করো",
        "সেটিংস খোলো",
        "টার্মিনালে git status লেখো",
        "search youtube for lofi",
        "open youtube",
        "play lofi on youtube",
        "open terminal and type ls",
        "what's open",
    ]
    for sample in samples:
        plan = parse_voice_plan(sample)
        print(f"{sample!r:55} -> " + ("None" if not plan else " | ".join(f"{a.kind}{a.params}" for a in plan.actions)))
