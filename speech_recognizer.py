#!/usr/bin/env python3
"""
speech_recognizer.py - Low-Latency Bilingual ASR (Bengali & English)
====================================================================
Transcribes incoming audio streams in Bengali (bn-BD) and English (en-US).
Queries both language models concurrently for sub-400ms intent resolution.
Includes instant verbal kill-word detection to trigger immediate aborts.
"""

import io
import re
import wave
import concurrent.futures
import speech_recognition as sr
from typing import Tuple, Optional

HALT_KEYWORDS_BN = ["থামো", "দাঁড়াও", "বন্ধ কর", "হল্ট", "থামাও", "অপেক্ষা কর", "বাতিল", "বন্ধ করো", "থাম"]
HALT_KEYWORDS_EN = ["stop", "halt", "pause", "cancel", "terminate", "kill", "shut down", "abort", "wait"]

# Words that strongly indicate a real command in each language. These keep the
# Bengali recognizer from "winning" with gibberish when the user spoke English.
COMMAND_HINTS_BN = [
    "খোলো", "খুলো", "খুলে", "বন্ধ", "ক্লিক", "টাইপ", "লেখো", "চাপো", "মাউস",
    "কার্সার", "ভলিউম", "শব্দ", "স্ক্রিন", "স্ক্রল", "নাও", "করো", "কর",
    "চালাও", "দেখাও", "যাও", "আনো", "সেটিংস", "টার্মিনাল", "ফায়ারফক্স",
    "ব্রাউজার", "ফাইল", "ক্যালকুলেটর", "গান", "ভিডিও", "সার্চ", "খোঁজো",
    "তারপর", "এরপর", "একটু", "উপরে", "নিচে", "ডানে", "বামে", "লক", "স্ক্রিনশট",
]
COMMAND_HINTS_EN = [
    "open", "close", "quit", "launch", "click", "type", "write", "press", "move",
    "scroll", "drag", "volume", "mute", "lock", "screenshot", "battery", "wifi",
    "workspace", "play", "pause", "next", "previous", "search", "switch", "show",
    "list", "right", "double", "terminal", "firefox", "browser", "settings",
    "file", "calculator", "youtube", "google", "what", "which", "then", "and",
    "mouse", "cursor", "screen", "song", "video",
]



class BilingualSpeechRecognizer:
    def __init__(self, sample_rate: int = 16000):
        self.sample_rate = sample_rate
        self.recognizer = sr.Recognizer()
        self.recognizer.energy_threshold = 200
        self.recognizer.dynamic_energy_threshold = True
        self.executor = concurrent.futures.ThreadPoolExecutor(max_workers=2)

    def is_halt_command(self, text: str) -> bool:
        """Checks if text contains an explicit verbal stop/kill instruction."""
        cleaned = text.lower().strip()
        for kw in HALT_KEYWORDS_BN:
            if kw in cleaned:
                return True
        for kw in HALT_KEYWORDS_EN:
            if kw in cleaned:
                return True
        return False

    def pcm_to_audio_data(self, pcm_bytes: bytes) -> sr.AudioData:
        """Converts raw 16kHz 16-bit Mono PCM bytes to SpeechRecognition AudioData."""
        return sr.AudioData(pcm_bytes, self.sample_rate, 2)

    def _recognize_single(self, audio: sr.AudioData, lang: str) -> Tuple[str, Optional[str]]:
        try:
            text = self.recognizer.recognize_google(audio, language=lang)
            if text and text.strip():
                return lang, text.strip()
        except sr.UnknownValueError:
            pass
        except Exception as e:
            print(f"⚠️ [ASR {lang} Network/API Error]: {e}")
        return lang, None

    @staticmethod
    def _hint_score(text: str, hints) -> int:
        low = (text or "").lower()
        return 4 * sum(1 for word in hints if word in low)

    def choose_transcript(self, txt_bn: Optional[str], txt_en: Optional[str]) -> Tuple[str, str]:
        """Pick the more plausible of two parallel recognitions."""
        txt_bn = (txt_bn or "").strip()
        txt_en = (txt_en or "").strip()
        if not txt_bn:
            return txt_en, "en-US"
        if not txt_en:
            return txt_bn, "bn-BD"

        bn_score = 1 + self._hint_score(txt_bn, COMMAND_HINTS_BN)
        en_score = 1 + self._hint_score(txt_en, COMMAND_HINTS_EN)

        if bn_score > en_score:
            return txt_bn, "bn-BD"
        if en_score > bn_score:
            return txt_en, "en-US"
        # Tie: Bengali script is a strong signal unless English found a command.
        has_bn = bool(re.search(r"[\u0980-\u09FF]", txt_bn))
        en_has_hint = self._hint_score(txt_en, COMMAND_HINTS_EN) > 0
        if has_bn and not en_has_hint:
            return txt_bn, "bn-BD"
        return txt_en, "en-US"

    def transcribe(self, pcm_bytes: bytes, preferred_lang: Optional[str] = None) -> Tuple[str, str]:
        """
        Transcribes audio by dispatching parallel recognition for Bengali and English.
        Returns: (transcribed_text, detected_language)
        """
        if not pcm_bytes or len(pcm_bytes) < 2400:  # Less than 75ms
            return "", ""

        audio = self.pcm_to_audio_data(pcm_bytes)

        # Dispatch bn-BD and en-US concurrently with safe timeout
        future_bn = self.executor.submit(self._recognize_single, audio, "bn-BD")
        future_en = self.executor.submit(self._recognize_single, audio, "en-US")

        try:
            res_bn = future_bn.result(timeout=5.0)
        except Exception:
            res_bn = ("bn-BD", None)

        try:
            res_en = future_en.result(timeout=5.0)
        except Exception:
            res_en = ("en-US", None)

        txt_bn = res_bn[1]
        txt_en = res_en[1]

        # If English recognized a halt keyword, return immediately
        if txt_en and any(k in txt_en.lower() for k in HALT_KEYWORDS_EN):
            return txt_en, "en-US"

        return self.choose_transcript(txt_bn, txt_en)


# Singleton instance
speech_recognizer = BilingualSpeechRecognizer()
