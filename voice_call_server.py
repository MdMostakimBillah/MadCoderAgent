#!/usr/bin/env python3
"""
voice_call_server.py - Telegram Mini App Live Audio Call Server
==============================================================
Hosts the real-time two-way voice communication channel for Telegram and web.
Connects the Telegram Mini App (Web Audio API) over low-latency full-duplex
WebSockets to the Silero VAD, Action Narrator, and Agent Execution loop.
"""

import asyncio
import collections
import json
import os
import re
from pathlib import Path
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, FileResponse, Response
from fastapi.middleware.cors import CORSMiddleware
from starlette.requests import Request
import uvicorn

from vad_killswitch import vad_controller
from action_narrator import action_narrator
from speech_recognizer import speech_recognizer
from sandbox_manager import sandbox_manager

app = FastAPI(title="Antigravity Telegram Voice Call Gateway")


@app.on_event("startup")
async def _warm_voice_reactions() -> None:
    """Pre-synthesize common human reactions so the first reply is instant."""
    try:
        asyncio.create_task(action_narrator.warm_cache())
    except Exception as exc:
        print(f"⚠️ [VOICE] Cache warmup skipped: {exc}")
    try:
        # Keep the system-Python AT-SPI bridge alive so the first UI command
        # does not pay the multi-second pyatspi startup cost.
        from desktop_executor import desktop_executor
        asyncio.create_task(asyncio.to_thread(desktop_executor.controller.atspi.warm))
    except Exception as exc:
        print(f"⚠️ [VOICE] AT-SPI warmup skipped: {exc}")

# Enable full CORS for webview & mobile browsers
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Enforce Permissions-Policy to explicitly grant microphone access in webviews and iframes
@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["Permissions-Policy"] = "microphone=*, camera=*, autoplay=*"
    response.headers["Access-Control-Allow-Origin"] = "*"
    return response

# Hook narrator flush into VAD barge-in
vad_controller.register_barge_in_callback(action_narrator.flush)

# HTML5 Telegram Mini App with Full-Duplex Web Audio Streaming & Hands-Free Web Instruction Control
# HTML5 Telegram Mini App: Clean Voice Call Screen matching reference image
# Only Avatar with Wave Rings, MadCoder title, Status subtitle, and single circular Mic Toggle button
MINI_APP_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no, viewport-fit=cover">
    <meta http-equiv="Permissions-Policy" content="microphone=*, camera=*, autoplay=*">
    <title>MadCoder Voice</title>
    <link rel="icon" type="image/png" href="/logo.png">
    <script src="https://telegram.org/js/telegram-web-app.js"></script>
    <style>
        * {
            box-sizing: border-box;
            margin: 0;
            padding: 0;
            -webkit-tap-highlight-color: transparent;
            user-select: none;
            -webkit-user-select: none;
        }
        html, body {
            width: 100%;
            height: 100%;
            min-height: 100vh;
            min-height: 100dvh;
            overflow: hidden;
            font-family: -apple-system, BlinkMacSystemFont, "SF Pro Display", "SF Pro Text", "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
            background: linear-gradient(180deg, #2b59c3 0%, #3069e2 45%, #1e4bbd 100%);
            color: #ffffff;
            display: flex;
            flex-direction: column;
            justify-content: space-between;
            align-items: center;
            position: relative;
        }

        /* Top Safe Area Spacer */
        .call-top-bar {
            width: 100%;
            height: 48px;
            display: flex;
            align-items: center;
            justify-content: center;
            padding-top: max(14px, env(safe-area-inset-top));
        }

        /* Center Call Area */
        .call-center-container {
            display: flex;
            flex-direction: column;
            align-items: center;
            justify-content: center;
            position: relative;
            margin-top: -30px;
        }

        /* Concentric Pulse & Soundwave Ripple Rings */
        .avatar-aura-wrapper {
            position: relative;
            width: 240px;
            height: 240px;
            display: flex;
            align-items: center;
            justify-content: center;
        }

        .pulse-ring {
            position: absolute;
            border-radius: 50%;
            border: 1.5px solid rgba(255, 255, 255, 0.25);
            pointer-events: none;
            transition: transform 0.12s ease-out, opacity 0.2s ease, border-color 0.25s ease;
        }

        .pulse-ring.ring-1 {
            width: 154px;
            height: 154px;
            background: rgba(255, 255, 255, 0.07);
            opacity: 0.65;
            animation: pulseGentle 3.4s infinite ease-in-out;
        }

        .pulse-ring.ring-2 {
            width: 194px;
            height: 194px;
            background: rgba(255, 255, 255, 0.035);
            opacity: 0.45;
            animation: pulseGentle 3.4s infinite ease-in-out 1.1s;
        }

        .pulse-ring.ring-3 {
            width: 234px;
            height: 234px;
            background: rgba(255, 255, 255, 0.015);
            opacity: 0.25;
            animation: pulseGentle 3.4s infinite ease-in-out 2.2s;
        }

        @keyframes pulseGentle {
            0%, 100% { transform: scale(1); opacity: 0.45; }
            50% { transform: scale(1.08); opacity: 0.85; }
        }

        /* Listening & Active Soundwave States */
        .avatar-aura-wrapper.listening .pulse-ring {
            border-color: rgba(255, 255, 255, 0.45);
        }

        .avatar-aura-wrapper.hearing .pulse-ring {
            border-color: rgba(0, 255, 136, 0.70);
            background: rgba(0, 255, 136, 0.06);
        }

        .avatar-aura-wrapper.speaking .pulse-ring {
            border-color: rgba(255, 255, 255, 0.65);
            background: rgba(255, 255, 255, 0.10);
            animation: speakingWave 1.4s infinite ease-in-out;
        }

        @keyframes speakingWave {
            0% { transform: scale(0.96); opacity: 0.5; }
            50% { transform: scale(1.15); opacity: 0.95; }
            100% { transform: scale(0.96); opacity: 0.5; }
        }

        /* Circular Profile Avatar */
        .avatar-circle {
            width: 124px;
            height: 124px;
            border-radius: 50%;
            overflow: hidden;
            box-shadow: 0 12px 36px rgba(0, 0, 0, 0.35), 0 0 0 4px rgba(255, 255, 255, 0.20);
            position: relative;
            z-index: 5;
            display: flex;
            align-items: center;
            justify-content: center;
            background: #1b3a88;
            transition: transform 0.12s ease-out, box-shadow 0.2s ease;
        }

        .avatar-circle img {
            width: 100%;
            height: 100%;
            object-fit: cover;
            display: block;
        }

        /* Name and Status */
        .contact-title {
            font-size: 25px;
            font-weight: 700;
            color: #ffffff;
            margin-top: 24px;
            letter-spacing: 0.2px;
            text-shadow: 0 2px 8px rgba(0, 0, 0, 0.25);
        }

        .status-subtitle {
            font-size: 14.5px;
            font-weight: 400;
            color: rgba(255, 255, 255, 0.85);
            margin-top: 8px;
            letter-spacing: 0.2px;
            max-width: 86vw;
            text-align: center;
            line-height: 1.4;
            min-height: 22px;
            word-break: break-word;
            transition: color 0.2s ease;
        }

        /* Bottom Controls (Only the Single Circular Mic Button) */
        .call-bottom-controls {
            width: 100%;
            display: flex;
            flex-direction: column;
            align-items: center;
            justify-content: center;
            padding-bottom: max(56px, env(safe-area-inset-bottom));
        }

        /* Text command fallback (works even when browser ASR is unavailable) */
        .text-command-bar {
            width: min(92%, 540px);
            display: flex;
            gap: 8px;
            margin-bottom: 18px;
        }

        .text-command-input {
            flex: 1;
            min-width: 0;
            padding: 14px 18px;
            border-radius: 999px;
            border: 1.5px solid rgba(255, 255, 255, 0.28);
            background: rgba(255, 255, 255, 0.14);
            color: #ffffff;
            font-size: 15px;
            outline: none;
            backdrop-filter: blur(16px);
            -webkit-backdrop-filter: blur(16px);
        }

        .text-command-input::placeholder {
            color: rgba(255, 255, 255, 0.65);
        }

        .text-command-input:focus {
            border-color: rgba(255, 255, 255, 0.65);
            background: rgba(255, 255, 255, 0.22);
        }

        .text-command-send {
            padding: 0 20px;
            border: none;
            border-radius: 999px;
            background: #ffffff;
            color: #1e4bbd;
            font-size: 15px;
            font-weight: 700;
            cursor: pointer;
        }

        .text-command-send:active {
            transform: scale(0.96);
        }

        .call-hint {
            margin-top: 14px;
            font-size: 13px;
            opacity: 0.75;
            text-align: center;
        }

        .mic-toggle-btn {
            width: 76px;
            height: 76px;
            border-radius: 50%;
            border: none;
            outline: none;
            cursor: pointer;
            display: flex;
            align-items: center;
            justify-content: center;
            background: rgba(255, 255, 255, 0.20);
            backdrop-filter: blur(20px);
            -webkit-backdrop-filter: blur(20px);
            box-shadow: 0 10px 28px rgba(0, 0, 0, 0.25), 0 0 0 1.5px rgba(255, 255, 255, 0.25);
            color: #ffffff;
            transition: all 0.25s cubic-bezier(0.175, 0.885, 0.32, 1.275);
        }

        .mic-toggle-btn:active {
            transform: scale(0.92);
        }

        .mic-toggle-btn.active {
            background: #00d26a;
            box-shadow: 0 10px 32px rgba(0, 210, 106, 0.55), 0 0 0 6px rgba(0, 210, 106, 0.28);
            animation: activeMicPulse 2s infinite;
        }

        @keyframes activeMicPulse {
            0% { box-shadow: 0 10px 32px rgba(0, 210, 106, 0.55), 0 0 0 0px rgba(0, 210, 106, 0.4); }
            70% { box-shadow: 0 10px 32px rgba(0, 210, 106, 0.55), 0 0 0 14px rgba(0, 210, 106, 0); }
            100% { box-shadow: 0 10px 32px rgba(0, 210, 106, 0.55), 0 0 0 0px rgba(0, 210, 106, 0); }
        }

        .mic-icon-svg {
            width: 34px;
            height: 34px;
            fill: #ffffff;
            transition: transform 0.2s ease;
        }
    </style>
</head>
<body>
    <div class="call-top-bar"></div>

    <div class="call-center-container">
        <div class="avatar-aura-wrapper" id="auraWrapper">
            <div class="pulse-ring ring-1" id="ring1"></div>
            <div class="pulse-ring ring-2" id="ring2"></div>
            <div class="pulse-ring ring-3" id="ring3"></div>
            <div class="avatar-circle" id="avatarCircle">
                <img src="/logo.png" alt="Avatar">
            </div>
        </div>

        <div class="contact-title">MadCoder</div>
        <div class="status-subtitle" id="statusLabel">Waiting . .</div>
    </div>

    <div class="call-bottom-controls">
        <form class="text-command-bar" id="textCommandForm" autocomplete="off">
            <input class="text-command-input" id="textCommandInput" type="text"
                   placeholder="Type a command — e.g. open firefox" />
            <button class="text-command-send" type="submit">Send</button>
        </form>
        <button class="mic-toggle-btn" id="micBtn" aria-label="Toggle Microphone">
            <svg class="mic-icon-svg" id="micIcon" viewBox="0 0 24 24">
                <path d="M12 14c1.66 0 3-1.34 3-3V5c0-1.66-1.34-3-3-3S9 3.34 9 5v6c0 1.66 1.34 3 3 3z"/>
                <path d="M17 11c0 2.76-2.24 5-5 5s-5-2.24-5-5H5c0 3.53 2.61 6.43 6 6.92V21h2v-3.08c3.39-.49 6-3.39 6-6.92h-2z"/>
            </svg>
        </button>
        <div class="call-hint">Tap the mic, speak, then tap again — or type a command above</div>
    </div>

    <script>
        // Expand Telegram WebApp full viewport
        try {
            if (window.Telegram?.WebApp) {
                window.Telegram.WebApp.ready();
                window.Telegram.WebApp.expand();
            }
        } catch (e) {}

        const statusLabel = document.getElementById('statusLabel');
        const micBtn = document.getElementById('micBtn');
        const auraWrapper = document.getElementById('auraWrapper');
        const avatarCircle = document.getElementById('avatarCircle');
        const ring1 = document.getElementById('ring1');
        const ring2 = document.getElementById('ring2');
        const ring3 = document.getElementById('ring3');

        let isListening = false;
        let ws = null;
        let audioCtx = null;
        let micStream = null;
        let scriptProcessor = null;
        let analyser = null;
        let speechRec = null;
        let animFrameId = null;
        let nextPlayTime = 0;
        let isAgentSpeaking = false;
        let speakingTimeout = null;
        let pendingChunks = [];

        function setStatus(text) {
            if (statusLabel) {
                statusLabel.innerText = text;
            }
        }

        // -------------------------------------------------------------
        // WebSocket Full-Duplex Connection (Connected on page load)
        // -------------------------------------------------------------
        function connectWebSocket() {
            if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) {
                return;
            }
            const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
            const wsUrl = protocol + "//" + window.location.host + "/ws/voice";
            ws = new WebSocket(wsUrl);
            ws.binaryType = "arraybuffer";

            ws.onopen = () => {
                console.log("Connected to voice server.");
                while (pendingChunks.length > 0) {
                    ws.send(pendingChunks.shift());
                }
            };

            ws.onmessage = (event) => {
                handleWsMessage(event);
            };

            ws.onerror = (e) => {
                console.warn("WS error:", e);
            };

            ws.onclose = () => {
                setTimeout(connectWebSocket, 1500);
            };
        }

        function handleWsMessage(event) {
            if (typeof event.data === "string") {
                try {
                    const msg = JSON.parse(event.data);
                    if (msg.type === "transcription") {
                        const dispText = msg.repeat || ('"' + msg.text + '"');
                        setStatus(dispText);
                        auraWrapper.classList.remove("hearing");
                    } else if (msg.type === "processing") {
                        setStatus("Processing . .");
                        auraWrapper.classList.remove("hearing");
                    } else if (msg.type === "narration" || msg.type === "speaking") {
                        setStatus(msg.text || "Speaking . .");
                        auraWrapper.classList.add("speaking");
                    } else if (msg.type === "agent_output" || msg.type === "terminal_output") {
                        setStatus(msg.text || msg.title || "Task completed.");
                        setTimeout(() => {
                            if (!isListening && !isAgentSpeaking) setStatus("Waiting . .");
                        }, 5000);
                    } else if (msg.type === "status") {
                        if (msg.status === "listening" && isListening && !isAgentSpeaking) {
                            setStatus("Listening . .");
                            auraWrapper.classList.remove("hearing", "speaking");
                        }
                    } else if (msg.type === "barge_in") {
                        stopAllAudioPlayback();
                        if (isListening) {
                            setStatus("Listening . .");
                            auraWrapper.classList.remove("hearing", "speaking");
                        }
                    }
                } catch (e) {}
            } else if (event.data instanceof ArrayBuffer) {
                playPcmChunk(event.data);
            } else if (event.data instanceof Blob) {
                event.data.arrayBuffer().then(buf => playPcmChunk(buf));
            }
        }

        // -------------------------------------------------------------
        // Audio Playback Pipeline (Agent TTS)
        // -------------------------------------------------------------
        function playPcmChunk(arrayBuffer) {
            if (!audioCtx) {
                audioCtx = new (window.AudioContext || window.webkitAudioContext)();
            }
            if (audioCtx.state === 'suspended') {
                audioCtx.resume();
            }
            const int16 = new Int16Array(arrayBuffer);
            if (int16.length === 0) return;
            const float32 = new Float32Array(int16.length);
            for (let i = 0; i < int16.length; i++) {
                float32[i] = int16[i] / 32768.0;
            }
            const buffer = audioCtx.createBuffer(1, float32.length, 16000);
            buffer.getChannelData(0).set(float32);
            const source = audioCtx.createBufferSource();
            source.buffer = buffer;
            source.connect(audioCtx.destination);

            const now = audioCtx.currentTime;
            if (nextPlayTime < now) {
                nextPlayTime = now + 0.04;
            }
            source.start(nextPlayTime);
            nextPlayTime += buffer.duration;

            isAgentSpeaking = true;
            setStatus("Speaking . .");
            auraWrapper.classList.add("speaking");

            if (speakingTimeout) clearTimeout(speakingTimeout);
            const remainingMs = Math.max(100, (nextPlayTime - audioCtx.currentTime) * 1000);
            speakingTimeout = setTimeout(() => {
                isAgentSpeaking = false;
                auraWrapper.classList.remove("speaking");
                if (isListening) {
                    setStatus("Listening . .");
                }
            }, remainingMs);
        }

        function stopAllAudioPlayback() {
            if (audioCtx) {
                nextPlayTime = audioCtx.currentTime;
            }
            isAgentSpeaking = false;
            if (speakingTimeout) clearTimeout(speakingTimeout);
            auraWrapper.classList.remove("speaking");
        }

        // -------------------------------------------------------------
        // Audio Capture & Live Soundwave Energy Visualization
        // -------------------------------------------------------------
        function downsampleBuffer(buffer, sampleRate, outSampleRate = 16000) {
            if (outSampleRate === sampleRate) return buffer;
            const ratio = sampleRate / outSampleRate;
            const newLength = Math.round(buffer.length / ratio);
            const result = new Float32Array(newLength);
            let offsetResult = 0, offsetBuffer = 0;
            while (offsetResult < result.length) {
                const nextOffsetBuffer = Math.round((offsetResult + 1) * ratio);
                let accum = 0, count = 0;
                for (let i = offsetBuffer; i < nextOffsetBuffer && i < buffer.length; i++) {
                    accum += buffer[i];
                    count++;
                }
                result[offsetResult] = count > 0 ? (accum / count) : 0;
                offsetResult++;
                offsetBuffer = nextOffsetBuffer;
            }
            return result;
        }

        async function startMicrophone() {
            if (micStream) return;
            const stream = await navigator.mediaDevices.getUserMedia({
                audio: {
                    echoCancellation: true,
                    noiseSuppression: true,
                    autoGainControl: true,
                }
            });
            micStream = stream;

            if (!audioCtx) {
                audioCtx = new (window.AudioContext || window.webkitAudioContext)();
            }
            if (audioCtx.state === 'suspended') {
                await audioCtx.resume();
            }

            const source = audioCtx.createMediaStreamSource(stream);

            analyser = audioCtx.createAnalyser();
            analyser.fftSize = 64;
            source.connect(analyser);

            const dataArray = new Uint8Array(analyser.frequencyBinCount);
            function animateAura() {
                if (!isListening || !analyser) return;
                analyser.getByteFrequencyData(dataArray);
                let sum = 0;
                for (let i = 0; i < dataArray.length; i++) sum += dataArray[i];
                const avg = sum / dataArray.length;
                const norm = avg / 255.0;

                if (!isAgentSpeaking) {
                    if (norm > 0.02) {
                        auraWrapper.classList.add("hearing");
                        setStatus("Hearing voice . .");
                        const scale = 1.0 + Math.min(norm * 0.65, 0.40);
                        avatarCircle.style.transform = "scale(" + scale + ")";
                        ring1.style.transform = "scale(" + (scale * 1.06) + ")";
                        ring2.style.transform = "scale(" + (scale * 1.16) + ")";
                        ring3.style.transform = "scale(" + (scale * 1.26) + ")";
                    } else {
                        auraWrapper.classList.remove("hearing");
                        if (statusLabel.innerText === "Hearing voice . .") {
                            setStatus("Listening . .");
                        }
                        avatarCircle.style.transform = "scale(1)";
                        ring1.style.transform = "scale(1)";
                        ring2.style.transform = "scale(1)";
                        ring3.style.transform = "scale(1)";
                    }
                }
                animFrameId = requestAnimationFrame(animateAura);
            }
            animFrameId = requestAnimationFrame(animateAura);

            // Active MediaStreamDestination sink ensures browser audio thread never idles or mutes node
            scriptProcessor = audioCtx.createScriptProcessor(2048, 1, 1);
            const silentSink = audioCtx.createMediaStreamDestination();
            source.connect(scriptProcessor);
            scriptProcessor.connect(silentSink);

            // Save global references to prevent V8 garbage collection
            window._spNode = scriptProcessor;
            window._audioSrc = source;
            window._silentSink = silentSink;
            window._micStream = stream;
            window._audioCtx = audioCtx;

            scriptProcessor.onaudioprocess = (e) => {
                if (!isListening) return;
                const inputData = e.inputBuffer.getChannelData(0);
                const downsampled = downsampleBuffer(inputData, audioCtx.sampleRate, 16000);
                const pcm16 = new Int16Array(downsampled.length);
                for (let i = 0; i < downsampled.length; i++) {
                    const amp = Math.max(-1.0, Math.min(1.0, downsampled[i] * 1.50));
                    pcm16[i] = amp < 0 ? amp * 0x8000 : amp * 0x7FFF;
                }
                if (ws && ws.readyState === WebSocket.OPEN) {
                    while (pendingChunks.length > 0) {
                        ws.send(pendingChunks.shift());
                    }
                    ws.send(pcm16.buffer);
                } else if (pendingChunks.length < 15) {
                    pendingChunks.push(pcm16.buffer);
                }
            };
        }

        function stopMicrophone() {
            if (animFrameId) {
                cancelAnimationFrame(animFrameId);
                animFrameId = null;
            }
            if (micStream) {
                micStream.getTracks().forEach(t => t.stop());
                micStream = null;
            }
            if (scriptProcessor) {
                try { scriptProcessor.disconnect(); } catch (e) {}
                scriptProcessor = null;
            }
            if (analyser) {
                try { analyser.disconnect(); } catch (e) {}
                analyser = null;
            }
            avatarCircle.style.transform = "scale(1)";
            ring1.style.transform = "scale(1)";
            ring2.style.transform = "scale(1)";
            ring3.style.transform = "scale(1)";
            auraWrapper.classList.remove("hearing", "listening", "speaking");
        }

        // -------------------------------------------------------------
        // Continuous Bilingual Speech Recognition (Web Speech API)
        // -------------------------------------------------------------
        let pendingTranscript = "";

        function startContinuousASR() {
            const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
            if (!SpeechRec) {
                console.log("Native SpeechRecognition unavailable; relying on backend VAD & ASR.");
                return;
            }

            try {
                if (speechRec) {
                    try { speechRec.abort(); } catch (e) {}
                }
                speechRec = new SpeechRec();
                speechRec.continuous = true;
                speechRec.interimResults = true;
                speechRec.lang = (navigator.language && navigator.language.startsWith('bn')) ? 'bn-BD' : 'en-US';

                speechRec.onresult = (event) => {
                    if (!isListening) return;
                    let interim = '';
                    let finalTrans = '';
                    for (let i = event.resultIndex; i < event.results.length; ++i) {
                        if (event.results[i].isFinal) {
                            finalTrans += event.results[i][0].transcript;
                        } else {
                            interim += event.results[i][0].transcript;
                        }
                    }
                    if (interim) {
                        pendingTranscript = interim.trim();
                        setStatus('"' + pendingTranscript + '"');
                        auraWrapper.classList.add("hearing");
                    }
                    if (finalTrans && finalTrans.trim()) {
                        const clean = finalTrans.trim();
                        pendingTranscript = '';
                        setStatus('"' + clean + '"');
                        auraWrapper.classList.remove("hearing");
                        if (ws && ws.readyState === WebSocket.OPEN) {
                            ws.send(JSON.stringify({ type: "instruction", text: clean }));
                        }
                    }
                };

                speechRec.onend = () => {
                    if (isListening) {
                        try { speechRec.start(); } catch (e) {}
                    }
                };

                speechRec.onerror = (e) => {
                    if (e.error === 'no-speech' || e.error === 'network') {
                        speechRec.lang = (speechRec.lang === 'bn-BD') ? 'en-US' : 'bn-BD';
                    }
                    if (isListening && e.error !== 'not-allowed') {
                        setTimeout(() => {
                            try { if (isListening) speechRec.start(); } catch (err) {}
                        }, 300);
                    }
                };

                speechRec.start();
            } catch (e) {
                console.warn("SpeechRec start note:", e);
            }
        }

        function stopContinuousASR() {
            if (speechRec) {
                try { speechRec.abort(); } catch (e) {}
                speechRec = null;
            }
        }

        // -------------------------------------------------------------
        // Single Mic Toggle Control
        // -------------------------------------------------------------
        async function toggleMic() {
            if (!isListening) {
                // Synchronously unlock and resume AudioContext on user interaction
                if (!audioCtx) {
                    audioCtx = new (window.AudioContext || window.webkitAudioContext)();
                }
                if (audioCtx.state === 'suspended') {
                    try { audioCtx.resume(); } catch (e) {}
                }

                isListening = true;
                pendingTranscript = "";
                micBtn.classList.add("active");
                auraWrapper.classList.add("listening");
                setStatus("Listening . .");

                connectWebSocket();
                try {
                    await startMicrophone();
                } catch (err) {
                    console.warn("Microphone access error:", err);
                    setStatus("Mic permission denied");
                    isListening = false;
                    micBtn.classList.remove("active");
                    auraWrapper.classList.remove("listening");
                    return;
                }
                // Backend VAD + bilingual ASR handles the transcript. The
                // browser's own SpeechRecognition is intentionally NOT used:
                // on many phones it forces one language and sends wrong text.
            } else {
                // User clicks to stop listening (Instruction complete)
                isListening = false;
                micBtn.classList.remove("active");
                auraWrapper.classList.remove("listening", "hearing");

                // Ask the backend to transcribe the captured audio now.
                if (ws && ws.readyState === WebSocket.OPEN) {
                    ws.send(JSON.stringify({ type: "commit" }));
                }

                stopContinuousASR();
                stopMicrophone();
            }
        }

        // -------------------------------------------------------------
        // Text command fallback (no browser speech recognition required)
        // -------------------------------------------------------------
        const textCommandForm = document.getElementById("textCommandForm");
        const textCommandInput = document.getElementById("textCommandInput");

        function sendTextInstruction(text, attempt) {
            if (!text) return;
            if (ws && ws.readyState === WebSocket.OPEN) {
                ws.send(JSON.stringify({ type: "instruction", text: text }));
                setStatus('"' + text + '"');
                return;
            }
            connectWebSocket();
            if ((attempt || 0) < 12) {
                setTimeout(() => sendTextInstruction(text, (attempt || 0) + 1), 400);
            } else {
                setStatus("Server offline — reload the page");
            }
        }

        if (textCommandForm) {
            textCommandForm.addEventListener("submit", (event) => {
                event.preventDefault();
                const text = textCommandInput.value.trim();
                if (!text) return;
                textCommandInput.value = "";
                sendTextInstruction(text, 0);
            });
        }

        micBtn.addEventListener("click", toggleMic);

        // Pre-connect WebSocket on initial load
        connectWebSocket();
    </script>
</body>
</html>
"""


SECURITY_HEADERS = {
    "Permissions-Policy": "microphone=*, camera=*, autoplay=*",
    "Access-Control-Allow-Origin": "*",
    "Cache-Control": "no-cache, no-store, must-revalidate",
}

@app.api_route("/logo.png", methods=["GET", "HEAD"])
@app.api_route("/favicon.ico", methods=["GET", "HEAD"])
async def get_app_logo():
    """Serves the application logo."""
    logo_path = Path(__file__).resolve().parent / "assets" / "logo_squircle.png"
    if logo_path.exists():
        return FileResponse(str(logo_path), media_type="image/png")
    return Response(status_code=404)


@app.api_route("/", methods=["GET", "HEAD"])
@app.api_route("/call", methods=["GET", "HEAD"])
async def get_call_ui():
    """Serves the full-screen Telegram Mini App Call UI with explicit microphone permissions."""
    return HTMLResponse(MINI_APP_HTML, headers=SECURITY_HEADERS)


@app.api_route("/status", methods=["GET", "HEAD"])
async def get_system_status():
    import voice_manager
    return {
        "status": "online",
        "is_agent_speaking": vad_controller.is_agent_speaking,
        "is_tool_running": vad_controller.is_tool_running,
        "active_processes": len(sandbox_manager.active_pids),
        "https_url": voice_manager.get_voice_server_url(),
    }


# Global reference to agent workflow handler (injected by orchestrator)
AGENT_WORKFLOW_DISPATCHER = None


_last_instruction_text: str = ""
_last_instruction_time: float = 0.0

def _is_duplicate_instruction(text: str) -> bool:
    global _last_instruction_text, _last_instruction_time
    import time
    now = time.time()
    cleaned = text.strip().lower()
    if cleaned and cleaned == _last_instruction_text and (now - _last_instruction_time) < 1.8:
        return True
    _last_instruction_text = cleaned
    _last_instruction_time = now
    return False

def register_agent_dispatcher(dispatcher):
    global AGENT_WORKFLOW_DISPATCHER
    AGENT_WORKFLOW_DISPATCHER = dispatcher


@app.websocket("/ws/voice")
async def voice_websocket_endpoint(websocket: WebSocket):
    """Full-duplex real-time audio communication channel."""
    await websocket.accept()
    print("📞 [LIVE VOICE CALL CONNECTED] Telegram Mini App / Web client connected.")

    # Ensure agent dispatcher is registered
    global AGENT_WORKFLOW_DISPATCHER
    if AGENT_WORKFLOW_DISPATCHER is None:
        try:
            import voice_orchestrator
        except Exception as e:
            print(f"⚠️ [DISPATCHER IMPORT ERROR] {e}")

    # Drain any lingering frames from previous sessions
    while not action_narrator.audio_out_queue.empty():
        try:
            action_narrator.audio_out_queue.get_nowait()
        except asyncio.QueueEmpty:
            break

    # Audio forwarder: pipes narrator output frames to the Telegram / Web client
    async def forward_audio_to_client():
        try:
            while True:
                chunk = await action_narrator.audio_out_queue.get()
                await websocket.send_bytes(chunk)
        except (asyncio.CancelledError, WebSocketDisconnect):
            pass
        except Exception as e:
            print(f"⚠️ [AUDIO FORWARD ERROR] {e}")

    audio_task = asyncio.create_task(forward_audio_to_client())

    inbound_pcm_stream = bytearray()
    audio_accumulator = bytearray()
    pre_roll_buffer = collections.deque(maxlen=10)  # 10 frames @ 32ms = 320ms circular buffer
    silence_frames = 0
    phrase_in_progress = False

    try:
        while True:
            message = await websocket.receive()
            
            # Text control signals (Stop button or Direct instruction)
            if "text" in message:
                try:
                    data = json.loads(message["text"])
                    mtype = data.get("type")
                    if mtype == "commit":
                        # User stopped speaking via mic toggle or client commit
                        if len(audio_accumulator) >= 2400:
                            phrase_bytes = bytes(audio_accumulator)
                            audio_accumulator.clear()
                            phrase_in_progress = False
                            silence_frames = 0
                            print(f"🎤 [AUDIO COMMITTED] User committed speech: {len(phrase_bytes)} bytes. Transcribing...")
                            await websocket.send_json({"type": "processing", "message": "Processing . ."})
                            asyncio.create_task(_handle_spoken_phrase(phrase_bytes, websocket))
                    elif mtype == "HALT":
                        vad_controller.trigger_instant_kill()
                        try:
                            import voice_orchestrator
                            voice_orchestrator.voice_orchestrator.cancel_active_task()
                        except Exception:
                            pass
                        await websocket.send_json({"type": "barge_in", "message": "Halted."})
                    elif mtype == "instruction":
                        inst_text = data.get("text", "").strip()
                        if inst_text:
                            lang = "bn-BD" if re.search(r"[\u0980-\u09FF]", inst_text) else "en-US"
                            print(f"\n👤 [WEB INSTRUCTION RECEIVED ({lang})]: {inst_text}")
                            await websocket.send_json({"type": "transcription", "text": inst_text, "lang": lang})
                            if speech_recognizer.is_halt_command(inst_text):
                                vad_controller.trigger_instant_kill()
                                try:
                                    import voice_orchestrator
                                    voice_orchestrator.voice_orchestrator.cancel_active_task()
                                except Exception:
                                    pass
                                halt_ack = "সব কাজ থামানো হয়েছে।" if "bn" in lang.lower() else "All operations halted immediately."
                                await action_narrator.narrate(halt_ack)
                            elif AGENT_WORKFLOW_DISPATCHER and not _is_duplicate_instruction(inst_text):
                                asyncio.create_task(AGENT_WORKFLOW_DISPATCHER(inst_text, lang, websocket))
                except Exception as e:
                    print(f"⚠️ [CONTROL TEXT MSG ERROR] {e}")
                continue

            # Binary audio chunk
            if "bytes" in message:
                chunk = message["bytes"]
                if not chunk:
                    continue

                inbound_pcm_stream.extend(chunk)

                # Process all complete 512-sample (1024-byte) frames
                while len(inbound_pcm_stream) >= 1024:
                    frame = bytes(inbound_pcm_stream[:1024])
                    del inbound_pcm_stream[:1024]

                    # Run Silero VAD (32ms / 512 samples)
                    prob, is_speech = vad_controller.process_frame(frame)

                    if is_speech:
                        silence_frames = 0
                        if not phrase_in_progress:
                            phrase_in_progress = True
                            # Prepend pre-roll buffer to preserve word onsets
                            for pre_f in pre_roll_buffer:
                                audio_accumulator.extend(pre_f)
                            pre_roll_buffer.clear()
                        audio_accumulator.extend(frame)

                        # Safety cap on phrase duration (12 seconds)
                        if len(audio_accumulator) >= 16000 * 2 * 12:
                            phrase_in_progress = False
                            silence_frames = 0
                            phrase_bytes = bytes(audio_accumulator)
                            audio_accumulator.clear()
                            if len(phrase_bytes) >= 4800:
                                asyncio.create_task(_handle_spoken_phrase(phrase_bytes, websocket))
                    else:
                        pre_roll_buffer.append(frame)
                        if phrase_in_progress:
                            silence_frames += 1
                            audio_accumulator.extend(frame)

                            # Silence detected after speech (25 frames @ 32ms ~= 800ms)
                            if silence_frames >= 25:
                                phrase_in_progress = False
                                silence_frames = 0
                                phrase_bytes = bytes(audio_accumulator)
                                audio_accumulator.clear()

                                if len(phrase_bytes) >= 4800:  # At least 150ms
                                    print(f"🎤 [AUDIO RECEIVED] Captured phrase: {len(phrase_bytes)} bytes. Transcribing...")
                                    try:
                                        await websocket.send_json({"type": "processing", "message": "Processing . ."})
                                    except Exception:
                                        pass
                                    asyncio.create_task(
                                        _handle_spoken_phrase(phrase_bytes, websocket)
                                    )

    except (WebSocketDisconnect, Exception) as e:
        print(f"📞 [LIVE VOICE CALL DISCONNECTED]")
    finally:
        audio_task.cancel()


async def _handle_spoken_phrase(pcm_bytes: bytes, websocket: WebSocket):
    """Transcribes phrase and invokes the agent execution loop."""
    loop = asyncio.get_running_loop()
    text, lang = await loop.run_in_executor(None, speech_recognizer.transcribe, pcm_bytes)

    if not text:
        print("⚠️ [ASR] Phrase could not be recognized or was silent.")
        try:
            await websocket.send_json({"type": "status", "status": "listening", "text": "Listening . ."})
        except Exception:
            pass
        return

    print(f"\n👤 [VOICE INSTRUCTION RECOGNIZED ({lang})]: {text}")
    try:
        await websocket.send_json({"type": "transcription", "text": text, "lang": lang})
    except Exception:
        pass

    # Check for emergency kill keywords
    if speech_recognizer.is_halt_command(text):
        vad_controller.trigger_instant_kill()
        try:
            import voice_orchestrator
            voice_orchestrator.voice_orchestrator.cancel_active_task()
        except Exception:
            pass
        halt_ack = "সব কাজ থামানো হয়েছে।" if "bn" in lang.lower() else "All operations halted immediately."
        await action_narrator.narrate(halt_ack)
        return

    # Dispatch to agent execution engine
    if not _is_duplicate_instruction(text):
        print(f"🚀 [DISPATCHING TO AGENT]: {text}")
        if AGENT_WORKFLOW_DISPATCHER:
            asyncio.create_task(AGENT_WORKFLOW_DISPATCHER(text, lang, websocket))
        else:
            try:
                import voice_orchestrator
                asyncio.create_task(voice_orchestrator.voice_orchestrator.handle_voice_instruction(text, lang, websocket))
            except Exception as e:
                print(f"⚠️ [DISPATCH ERROR]: {e}")


# Auto-register voice_orchestrator on startup
try:
    import voice_orchestrator
except Exception as _e:
    pass

