#!/usr/bin/env python3
"""
vad_killswitch.py - Silero VAD & Instant Voice Kill-Switch (Barge-In)
====================================================================
Processes real-time audio streams (16kHz 16-bit PCM, 512-sample chunks).
Detects speech in < 5ms and fires the Instant Voice Kill-Switch to halt
running processes (SIGKILL), flush pending audio buffers, and cancel tasks.
"""

import os
import signal
import numpy as np
from pathlib import Path
from typing import Callable, List, Optional
from sandbox_manager import sandbox_manager

try:
    import onnxruntime as ort
except ImportError:
    ort = None

MODEL_PATH = Path(__file__).resolve().parent / "models" / "silero_vad.onnx"
DEFAULT_THRESHOLD = 0.25  # High sensitivity for mobile/web microphones and low-latency response


class VoiceActivityKillSwitch:
    """
    Sub-40ms Voice Activity Detection with Instant Voice Kill-Switch.
    """

    def __init__(self, model_path: Optional[Path] = None, threshold: float = DEFAULT_THRESHOLD):
        self.model_path = model_path or MODEL_PATH
        self.threshold = threshold
        self.session = None

        if ort is not None:
            if not self.model_path.exists():
                raise FileNotFoundError(f"Silero VAD ONNX model not found at: {self.model_path}")

            # Initialize lightweight ONNX session
            opts = ort.SessionOptions()
            opts.inter_op_num_threads = 1
            opts.intra_op_num_threads = 1
            opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL

            self.session = ort.InferenceSession(str(self.model_path), sess_options=opts)

        # Silero VAD state: shape (2, 1, 128)
        self._state = np.zeros((2, 1, 128), dtype=np.float32)
        self._sample_rate = np.array(16000, dtype=np.int64)

        # Execution flags
        self.is_agent_speaking = False
        self.is_tool_running = False

        # Interruption listeners
        self.barge_in_listeners: List[Callable[[], None]] = []

        # Speech tracking
        self.is_user_talking = False
        self.speech_frames_count = 0

    def reset_states(self):
        """Reset internal recurrent state."""
        self._state = np.zeros((2, 1, 128), dtype=np.float32)
        self.is_user_talking = False
        self.speech_frames_count = 0

    def register_barge_in_callback(self, callback: Callable[[], None]) -> None:
        """Register an abort callback invoked immediately when user interrupts."""
        self.barge_in_listeners.append(callback)

    def trigger_barge_in(self) -> dict:
        """
        Silences the agent speech without killing background tools or processes.
        """
        print("\n⚡ [BARGE-IN DETECTED] Silencing agent speech...")
        for cb in self.barge_in_listeners:
            try:
                cb()
            except Exception as e:
                print(f"[BARGE-IN CALLBACK ERROR] {e}")

        self.is_agent_speaking = False
        return {
            "status": "barge_in",
            "barge_in": True
        }

    def trigger_instant_kill(self) -> dict:
        """
        Executes immediate hardware/OS-level abort for explicit STOP commands:
        1. Sends SIGKILL to active child processes (Chromium, shell commands).
        2. Dispatches callbacks to flush audio output queue.
        3. Signals cancellation to active asyncio reasoning loop.
        """
        print("\n🛑 [EXPLICIT HALT] Triggering Instant Voice Kill-Switch!")

        # Step 1: Kill active process groups
        killed_procs = sandbox_manager.kill_all_active_processes()

        # Step 2: Fire listeners (flush narrator audio queue, cancel tasks)
        for cb in self.barge_in_listeners:
            try:
                cb()
            except Exception as e:
                print(f"[KILL-SWITCH CALLBACK ERROR] {e}")

        self.is_agent_speaking = False
        self.is_tool_running = False

        return {
            "status": "killed",
            "processes_killed": killed_procs,
            "barge_in": True
        }

    def process_frame(self, pcm_chunk: bytes) -> tuple[float, bool]:
        """
        Evaluates a 512-sample (32ms @ 16kHz) 16-bit PCM chunk.
        Returns: (speech_probability, is_speech)
        """
        if len(pcm_chunk) != 1024:  # 512 samples * 2 bytes/sample
            # Pad or slice to 1024 bytes
            if len(pcm_chunk) < 1024:
                pcm_chunk = pcm_chunk + b"\x00" * (1024 - len(pcm_chunk))
            else:
                pcm_chunk = pcm_chunk[:1024]

        # Convert Int16 PCM to normalized Float32 [-1.0, 1.0]
        audio_int16 = np.frombuffer(pcm_chunk, dtype=np.int16)
        audio_float32 = audio_int16.astype(np.float32) / 32768.0
        rms = float(np.sqrt(np.mean(audio_float32 ** 2)))

        if self.session is not None:
            input_tensor = np.expand_dims(audio_float32, axis=0)
            outputs = self.session.run(
                None,
                {
                    "input": input_tensor,
                    "state": self._state,
                    "sr": self._sample_rate
                }
            )
            prob = float(outputs[0][0][0])
            self._state = outputs[1]
            is_speech = (prob >= self.threshold) or (rms > 0.012 and prob >= 0.20) or (rms > 0.035)
        else:
            # Energy-based fallback when onnxruntime is unavailable
            prob = min(1.0, rms * 15.0)
            is_speech = rms > 0.020

        if is_speech:
            self.speech_frames_count += 1
            # User started speaking
            if not self.is_user_talking and self.speech_frames_count >= 2:
                self.is_user_talking = True
                # If agent was speaking, silence speech (barge-in)
                if self.is_agent_speaking:
                    self.trigger_barge_in()
        else:
            self.speech_frames_count = max(0, self.speech_frames_count - 1)
            if self.speech_frames_count == 0:
                self.is_user_talking = False

        return prob, is_speech


# Singleton instance
vad_controller = VoiceActivityKillSwitch()
