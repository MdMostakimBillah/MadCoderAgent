#!/usr/bin/env python3
"""
run_voice_server.py - Standalone Entrypoint for Telegram Voice Call Gateway
===========================================================================
Boots the FastAPI WebAudio/WebSocket server with Uvicorn and initializes
the Master Voice Orchestrator.
"""

import os
import sys
import uvicorn
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
ENV_PATH = BASE_DIR / ".env"
load_dotenv(dotenv_path=ENV_PATH, override=True)

# Import orchestrator to register workflow dispatcher
import voice_orchestrator
from voice_call_server import app

def main():
    if "unittest" not in sys.modules and os.getenv("MADCODER_UPDATED_REEXEC") != "1":
        try:
            from core.updater import updater
            res = updater.check_and_apply_update(quick=True, sync_deps=True, force=False)
            if res.get("updated"):
                print(f"🔄 [UPDATER] {res.get('message', 'Updated from GitHub.')} Restarting voice server...")
                os.environ["MADCODER_UPDATED_REEXEC"] = "1"
                os.execv(sys.executable, [sys.executable, *sys.argv])
        except Exception:
            pass

    port = int(os.getenv("VOICE_CALL_PORT", "8765"))
    host = os.getenv("VOICE_CALL_HOST", "0.0.0.0")

    print("=" * 65)
    print("🎙️ Antigravity Telegram Live Voice Call Server")
    print("=" * 65)
    print(f"📡 Listening on: http://{host}:{port}/call")
    print("🔊 Features: Talk-While-Working, Silero VAD, Sub-40ms Barge-In")
    print("🌐 Languages: Bengali (bn-BD) & English (en-US)")
    print("🔒 Sandbox: Strict ALLOWED_DIRECTORIES enforcement")
    print("=" * 65)

    uvicorn.run(app, host=host, port=port, log_level="info")

if __name__ == "__main__":
    main()
