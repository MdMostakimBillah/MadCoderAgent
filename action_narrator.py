#!/usr/bin/env python3
"""
action_narrator.py - Real-Time Human Voice Narration
====================================================
Low-latency, non-blocking bilingual Text-to-Speech (Edge-TTS) for the live
voice loop. Designed to sound like a person, not a status machine:

* short spoken lines with natural prosody (rate / pitch / volume moods)
* sequential speech queue so lines are never clipped mid-sentence
* disk + memory cache for instant common reactions ("Okay, on it.")
* sentence streaming: audio starts as soon as the first sentence is ready
* sub-40ms barge-in flush that cancels synthesis and drains playback
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import os
import re
import subprocess
import time
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional

import edge_tts

# Default Voices & Fallbacks
VOICE_CANDIDATES = {
    "bn": ["bn-BD-PradeepNeural", "bn-IN-BashkarNeural", "bn-BD-NabanitaNeural"],
    "en": ["en-US-ChristopherNeural", "en-US-GuyNeural"],
}
VOICE_BN = os.getenv("VOICE_BN", VOICE_CANDIDATES["bn"][0])
VOICE_EN = os.getenv("VOICE_EN", VOICE_CANDIDATES["en"][0])

# Audio Specs for Live Streaming
PCM_SAMPLE_RATE = 16000  # 16kHz for speech recognition / Mini App WebRTC
PCM_CHANNELS = 1         # Mono
FRAME_MS = 20
FRAME_BYTES = int(PCM_SAMPLE_RATE * (FRAME_MS / 1000) * PCM_CHANNELS * 2)

CACHE_DIR = Path(os.getenv("VOICE_CACHE_DIR", str(Path.home() / ".cache" / "madcoder_voice")))
CACHE_DIR.mkdir(parents=True, exist_ok=True)


def split_sentences(text: str, max_len: int = 170) -> List[str]:
    """Split speech into natural sentences so playback can start sooner."""
    text = re.sub(r"\s+", " ", (text or "").strip())
    if not text:
        return []
    if len(text) <= max_len:
        return [text]
    parts = re.split(r"(?<=[.!?।])\s+", text)
    sentences: List[str] = []
    buffer = ""
    for part in parts:
        part = part.strip()
        if not part:
            continue
        candidate = f"{buffer} {part}".strip()
        if len(candidate) <= max_len:
            buffer = candidate
            continue
        if buffer:
            sentences.append(buffer)
        buffer = part
    if buffer:
        sentences.append(buffer)

    # Further split over-long pieces at commas / spaces.
    final: List[str] = []
    for sentence in sentences:
        if len(sentence) <= max_len:
            final.append(sentence)
            continue
        while len(sentence) > max_len:
            window = sentence[:max_len]
            split_at = max(window.rfind(", "), window.rfind("; "), window.rfind(" "))
            if split_at < max_len // 2:
                split_at = max_len
            final.append(sentence[:split_at].strip())
            sentence = sentence[split_at:].strip(" ,;")
        if sentence:
            final.append(sentence)
    return [item for item in final if item]


class ActionNarrator:
    """
    Event-driven human narrator with a persistent speech cache and a
    sequential playback queue.
    """

    def __init__(self, on_barge_in_register: Optional[Callable[[Callable[[], None]], None]] = None):
        self.audio_out_queue: asyncio.Queue[bytes] = asyncio.Queue()
        self.current_tts_task: Optional[asyncio.Task] = None
        self.is_speaking: bool = False
        self._listeners: list[Callable[[bytes], None]] = []

        self._tasks: set[asyncio.Task] = set()
        self._lock: Optional[asyncio.Lock] = None
        self._generation = 0
        self._cache: Dict[str, bytes] = {}
        self._warm_started = False
        self._speaking_deadline = 0.0
        self._watch_task: Optional[asyncio.Task] = None

        # Hook barge-in prompt flush if controller is passed
        if on_barge_in_register:
            on_barge_in_register(self.flush)

    # ------------------------------------------------------------------
    # Public helpers
    # ------------------------------------------------------------------
    def register_audio_listener(self, listener: Callable[[bytes], None]) -> None:
        """Register a callback for generated audio chunks (e.g. WebSocket)."""
        self._listeners.append(listener)

    def detect_language(self, text: str) -> str:
        if re.search(r"[\u0980-\u09FF]", text or ""):
            return "bn"
        return "en"

    def get_voice_for_text(self, text: str) -> str:
        return VOICE_BN if self.detect_language(text) == "bn" else VOICE_EN

    def _get_lock(self) -> asyncio.Lock:
        if self._lock is None:
            self._lock = asyncio.Lock()
        return self._lock

    # ------------------------------------------------------------------
    # Barge-in
    # ------------------------------------------------------------------
    def flush(self) -> int:
        """
        Drop every pending audio frame and cancel in-flight synthesis.
        Called the instant the user starts speaking.
        """
        self._generation += 1

        for task in list(self._tasks):
            if not task.done():
                task.cancel()
        self._tasks.clear()
        self.current_tts_task = None

        dropped_frames = 0
        while not self.audio_out_queue.empty():
            try:
                self.audio_out_queue.get_nowait()
                dropped_frames += 1
            except asyncio.QueueEmpty:
                break

        self.is_speaking = False
        self._speaking_deadline = 0.0
        self._set_vad_speaking(False)

        if dropped_frames > 0:
            print(f"🔇 [NARRATOR FLUSHED] Dropped {dropped_frames} pending audio frames.")
        return dropped_frames

    # ------------------------------------------------------------------
    # Speech entry point
    # ------------------------------------------------------------------
    async def narrate(self, message: str, mood: str = "friendly") -> None:
        """
        Queue a human-sounding spoken line. Returns immediately; the audio
        is synthesized and appended to `audio_out_queue` by a background task.
        """
        clean_msg = (message or "").strip()
        if not clean_msg:
            return

        print(f"🗣️ [NARRATING LIVE]: {clean_msg}")
        self._ensure_warmup()

        task = asyncio.create_task(self._render(clean_msg, mood))
        self._tasks.add(task)
        self.current_tts_task = task

        def _cleanup(done: asyncio.Task) -> None:
            self._tasks.discard(done)
            if self.current_tts_task is done:
                self.current_tts_task = None

        task.add_done_callback(_cleanup)

    # ------------------------------------------------------------------
    # Rendering pipeline
    # ------------------------------------------------------------------
    async def _render(self, text: str, mood: str) -> None:
        generation = self._generation
        lang = self.detect_language(text)
        voice = VOICE_BN if lang == "bn" else VOICE_EN
        try:
            from voice_persona import persona
            prosody = persona.mood_for(mood)
        except Exception:
            prosody = None

        rate = getattr(prosody, "rate", "+4%")
        pitch = getattr(prosody, "pitch", "+2Hz")
        volume = getattr(prosody, "volume", "+0%")

        try:
            async with self._get_lock():
                total_frames = 0
                for sentence in split_sentences(text):
                    if generation != self._generation:
                        return
                    pcm = await self._synthesize(sentence, voice, rate, pitch, volume)
                    if not pcm or generation != self._generation:
                        continue
                    for index in range(0, len(pcm), FRAME_BYTES):
                        frame = pcm[index:index + FRAME_BYTES]
                        if len(frame) < FRAME_BYTES:
                            frame = frame + b"\x00" * (FRAME_BYTES - len(frame))
                        await self.audio_out_queue.put(frame)
                        for listener in self._listeners:
                            try:
                                listener(frame)
                            except Exception:
                                pass
                        total_frames += 1
                if total_frames:
                    self._begin_speaking(total_frames * FRAME_MS / 1000.0)
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            print(f"[NARRATOR ERROR] Synthesis error: {exc}")

    async def _synthesize(self, text: str, voice: str, rate: str, pitch: str, volume: str) -> bytes:
        key = f"{voice}|{rate}|{pitch}|{volume}|{text}"
        cached = self._cache.get(key)
        if cached is not None:
            return cached

        digest = hashlib.sha1(key.encode("utf-8")).hexdigest()
        cache_path = CACHE_DIR / f"{digest}.pcm"
        if cache_path.exists():
            try:
                data = cache_path.read_bytes()
                if data:
                    self._cache[key] = data
                    return data
            except Exception:
                pass

        mp3_bytes = await self._edge_tts(text, voice, rate, pitch, volume)
        if not mp3_bytes:
            return b""

        pcm = await self._to_pcm(mp3_bytes)
        if not pcm:
            return b""

        self._cache[key] = pcm
        try:
            cache_path.write_bytes(pcm)
        except Exception:
            pass
        return pcm

    async def _edge_tts(self, text: str, voice: str, rate: str, pitch: str, volume: str) -> bytes:
        try:
            communicate = edge_tts.Communicate(
                text,
                voice=voice,
                rate=rate,
                pitch=pitch,
                volume=volume,
            )
            buffer = io.BytesIO()
            async for chunk in communicate.stream():
                if chunk.get("type") == "audio" and chunk.get("data"):
                    buffer.write(chunk["data"])
            return buffer.getvalue()
        except Exception as exc:
            print(f"[NARRATOR] Edge-TTS voice '{voice}' failed: {exc}")
            # Fall back to the alternate voices for this language.
            lang = "bn" if voice.startswith("bn") else "en"
            for fallback in VOICE_CANDIDATES.get(lang, []):
                if fallback == voice:
                    continue
                try:
                    communicate = edge_tts.Communicate(
                        text, voice=fallback, rate=rate, pitch=pitch, volume=volume
                    )
                    buffer = io.BytesIO()
                    async for chunk in communicate.stream():
                        if chunk.get("type") == "audio" and chunk.get("data"):
                            buffer.write(chunk["data"])
                    if buffer.getvalue():
                        return buffer.getvalue()
                except Exception:
                    continue
            return b""

    async def _to_pcm(self, mp3_bytes: bytes) -> bytes:
        try:
            process = subprocess.Popen(
                [
                    "ffmpeg", "-hide_banner", "-loglevel", "error", "-i", "pipe:0",
                    "-f", "s16le", "-acodec", "pcm_s16le",
                    "-ar", str(PCM_SAMPLE_RATE), "-ac", str(PCM_CHANNELS),
                    "pipe:1",
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            )
            loop = asyncio.get_running_loop()
            raw_pcm, _ = await loop.run_in_executor(None, process.communicate, mp3_bytes)
            if len(raw_pcm) % 2:
                raw_pcm = raw_pcm[:-1]
            return raw_pcm
        except Exception as exc:
            print(f"[NARRATOR] ffmpeg transcode failed: {exc}")
            return b""

    # ------------------------------------------------------------------
    # Speaking state (used by VAD to ignore the agent's own voice)
    # ------------------------------------------------------------------
    def _set_vad_speaking(self, speaking: bool) -> None:
        try:
            from vad_killswitch import vad_controller
            vad_controller.is_agent_speaking = speaking
        except Exception:
            pass

    def _begin_speaking(self, seconds: float) -> None:
        self.is_speaking = True
        self._set_vad_speaking(True)
        self._speaking_deadline = max(self._speaking_deadline, time.monotonic() + seconds + 0.25)
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        if self._watch_task is None or self._watch_task.done():
            self._watch_task = loop.create_task(self._watch_speaking())

    async def _watch_speaking(self) -> None:
        try:
            while True:
                remaining = self._speaking_deadline - time.monotonic()
                if remaining <= 0:
                    break
                await asyncio.sleep(min(remaining, 0.4))
        except asyncio.CancelledError:
            return
        finally:
            if time.monotonic() >= self._speaking_deadline:
                self.is_speaking = False
                self._set_vad_speaking(False)

    # ------------------------------------------------------------------
    # Cache warmup
    # ------------------------------------------------------------------
    def _ensure_warmup(self) -> None:
        if self._warm_started:
            return
        self._warm_started = True
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        loop.create_task(self.warm_cache())

    async def warm_cache(self, phrases: Optional[Iterable[str]] = None) -> None:
        """Pre-synthesize common reactions so the first reply is instant."""
        if phrases is None:
            try:
                from voice_persona import persona
                phrases = persona.warmup_phrases()
            except Exception:
                phrases = ["Okay, on it.", "Done.", "One second.", "আচ্ছা, করে দিচ্ছি।", "হয়ে গেছে।"]

        semaphore = asyncio.Semaphore(2)

        async def warm(text: str) -> None:
            async with semaphore:
                voice = self.get_voice_for_text(text)
                try:
                    from voice_persona import persona
                    prosody = persona.mood_for("friendly")
                except Exception:
                    prosody = None
                key = f"{voice}|{getattr(prosody, 'rate', '+4%')}|{getattr(prosody, 'pitch', '+2Hz')}|{getattr(prosody, 'volume', '+0%')}|{text}"
                digest = hashlib.sha1(key.encode("utf-8")).hexdigest()
                if key in self._cache or (CACHE_DIR / f"{digest}.pcm").exists():
                    return
                try:
                    await self._synthesize(
                        text, voice,
                        getattr(prosody, "rate", "+4%"),
                        getattr(prosody, "pitch", "+2Hz"),
                        getattr(prosody, "volume", "+0%"),
                    )
                except Exception:
                    pass

        await asyncio.gather(*(warm(text) for text in phrases), return_exceptions=True)


# Singleton instance
action_narrator = ActionNarrator()
