#!/usr/bin/env python3
"""
voice_manager.py - Voice Server Lifecycle & HTTPS Tunnel Manager
================================================================
Shared utility to inspect, start, and stop the Telegram Voice Call Server
from both the GNOME Desktop Assistant GUI and the Telegram Bot.
Includes automatic Cloudflare HTTPS Tunnel provisioning so mobile devices
(iOS Safari & Android Chrome) have secure WebRTC/microphone permissions.
"""

import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.request
import json
from pathlib import Path
from typing import Optional, Tuple

from core.config import BASE_DIR, DATA_DIR

PYTHON_EXE = BASE_DIR / ".venv" / "bin" / "python3"
if not PYTHON_EXE.exists():
    PYTHON_EXE = Path(sys.executable)

RUN_SCRIPT = BASE_DIR / "run_voice_server.py"
PID_FILE = DATA_DIR / ".voice_server.pid"
TUNNEL_PID_FILE = DATA_DIR / ".voice_tunnel.pid"
URL_FILE = DATA_DIR / ".voice_server.url"
DEFAULT_PORT = 8765

CLOUDFLARED_BIN = shutil.which("cloudflared") or os.path.expanduser("~/.local/bin/cloudflared")


def get_local_ip() -> str:
    """Detect primary LAN IP address."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.2)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def get_voice_server_url() -> str:
    """
    Returns active HTTPS tunnel URL if provisioned,
    otherwise returns local network URL.
    """
    if URL_FILE.exists():
        try:
            cached = URL_FILE.read_text().strip()
            if cached.startswith("http"):
                return cached
        except Exception:
            pass

    ip = get_local_ip()
    port = int(os.getenv("VOICE_CALL_PORT", str(DEFAULT_PORT)))
    return f"http://{ip}:{port}/call"


def is_port_in_use(port: int = DEFAULT_PORT) -> bool:
    """Check if the port is already bound."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def get_running_pid() -> Optional[int]:
    """Retrieve PID from PID file or verify if process is still active."""
    if PID_FILE.exists():
        try:
            pid = int(PID_FILE.read_text().strip())
            os.kill(pid, 0)
            return pid
        except (ValueError, ProcessLookupError, PermissionError):
            try:
                PID_FILE.unlink(missing_ok=True)
            except Exception:
                pass

    try:
        out = subprocess.check_output(["pgrep", "-f", "run_voice_server.py"], text=True)
        pids = [int(p) for p in out.strip().split() if p.isdigit()]
        if pids:
            PID_FILE.write_text(str(pids[0]))
            return pids[0]
    except Exception:
        pass

    return None


def is_voice_server_running(port: int = DEFAULT_PORT) -> Tuple[bool, Optional[int]]:
    """Check if voice server is responding over HTTP and return its PID."""
    pid = get_running_pid()
    if is_port_in_use(port):
        try:
            url = f"http://127.0.0.1:{port}/status"
            with urllib.request.urlopen(url, timeout=1.0) as resp:
                data = json.loads(resp.read().decode())
                if data.get("status") == "online":
                    return True, pid
        except Exception:
            return True, pid
    return False, None


def start_cloudflared_tunnel(port: int = DEFAULT_PORT) -> Optional[str]:
    """Starts cloudflared quick tunnel to provide free, trusted HTTPS for mobile mic access."""
    if not os.path.exists(CLOUDFLARED_BIN):
        return None

    # Check if already running
    if TUNNEL_PID_FILE.exists():
        try:
            t_pid = int(TUNNEL_PID_FILE.read_text().strip())
            os.kill(t_pid, 0)
            if URL_FILE.exists():
                return URL_FILE.read_text().strip()
        except Exception:
            TUNNEL_PID_FILE.unlink(missing_ok=True)

    tunnel_log = DATA_DIR / "cloudflared.log"
    log_fp = open(tunnel_log, "w", encoding="utf-8")

    proc = subprocess.Popen(
        [CLOUDFLARED_BIN, "tunnel", "--url", f"http://127.0.0.1:{port}"],
        stdout=log_fp,
        stderr=subprocess.STDOUT,
        preexec_fn=os.setsid
    )

    TUNNEL_PID_FILE.write_text(str(proc.pid))

    https_url = None
    t0 = time.time()
    while time.time() - t0 < 10:
        time.sleep(0.3)
        if tunnel_log.exists():
            content = tunnel_log.read_text(encoding="utf-8", errors="ignore")
            m = re.search(r'(https://[a-zA-Z0-9.-]*\.trycloudflare\.com)', content)
            if m:
                https_url = f"{m.group(1)}/call"
                URL_FILE.write_text(https_url)
                break

    return https_url


def start_voice_server(port: int = DEFAULT_PORT) -> Tuple[bool, str]:
    """Starts run_voice_server.py and provision HTTPS tunnel."""
    running, pid = is_voice_server_running(port)
    if running:
        url = get_voice_server_url()
        return True, f"Voice server is already running (PID: {pid}) at {url}"

    log_path = DATA_DIR / "voice_server.log"
    log_file = open(log_path, "a", encoding="utf-8")

    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"

    proc = subprocess.Popen(
        [str(PYTHON_EXE), str(RUN_SCRIPT)],
        cwd=str(BASE_DIR),
        stdout=log_file,
        stderr=subprocess.STDOUT,
        preexec_fn=os.setsid,
        env=env
    )

    PID_FILE.write_text(str(proc.pid))

    # Wait up to 3 seconds for port to open
    server_ready = False
    for _ in range(30):
        time.sleep(0.1)
        running, _ = is_voice_server_running(port)
        if running:
            server_ready = True
            break

    if not server_ready and proc.poll() is not None:
        return False, f"Voice server failed to start (exit code {proc.returncode}). Check voice_server.log."

    # Provision HTTPS Tunnel for Mobile & Telegram Mini App
    tunnel_url = start_cloudflared_tunnel(port)
    final_url = tunnel_url or get_voice_server_url()

    return True, f"Voice server online (PID: {proc.pid}) with HTTPS at {final_url}"


def stop_voice_server(port: int = DEFAULT_PORT) -> Tuple[bool, str]:
    """Stops the active voice server and tunnel processes."""
    # 1. Stop Cloudflare Tunnel
    if TUNNEL_PID_FILE.exists():
        try:
            t_pid = int(TUNNEL_PID_FILE.read_text().strip())
            os.killpg(os.getpgid(t_pid), signal.SIGTERM)
        except Exception:
            pass
        TUNNEL_PID_FILE.unlink(missing_ok=True)
    URL_FILE.unlink(missing_ok=True)

    # 2. Stop Voice Server
    pid = get_running_pid()
    if pid:
        try:
            pgid = os.getpgid(pid)
            os.killpg(pgid, signal.SIGTERM)
            time.sleep(0.3)
            try:
                os.killpg(pgid, signal.SIGKILL)
            except Exception:
                pass
        except Exception:
            pass

    try:
        subprocess.run(["pkill", "-f", "run_voice_server.py"], timeout=2)
        subprocess.run(["pkill", "-f", "cloudflared tunnel"], timeout=2)
    except Exception:
        pass

    PID_FILE.unlink(missing_ok=True)
    return True, "Voice server and HTTPS tunnel stopped successfully."


if __name__ == "__main__":
    if len(sys.argv) > 1:
        cmd = sys.argv[1].lower()
        if cmd == "start":
            ok, msg = start_voice_server()
            print(msg)
            sys.exit(0 if ok else 1)
        elif cmd == "stop":
            ok, msg = stop_voice_server()
            print(msg)
            sys.exit(0 if ok else 1)
        elif cmd == "status":
            running, pid = is_voice_server_running()
            if running:
                print(f"ONLINE (PID: {pid}) - {get_voice_server_url()}")
            else:
                print("OFFLINE")
            sys.exit(0 if running else 1)
    else:
        print("Usage: voice_manager.py [start|stop|status]")
