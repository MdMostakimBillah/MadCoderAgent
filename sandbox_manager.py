#!/usr/bin/env python3
"""
sandbox_manager.py - Strict Directory Sandboxing & Process Group Isolation
==========================================================================
Enforces directory whitelisting (ALLOWED_DIRECTORIES) for all file operations
and runs subprocesses inside dedicated process groups (os.setsid) so they can
be instantly halted via os.killpg(SIGKILL) upon voice barge-in.
"""

import os
import signal
import subprocess
import asyncio
from pathlib import Path
from typing import List, Optional, Set, Callable
from dotenv import load_dotenv

# Load environment configuration
BASE_DIR = Path(__file__).resolve().parent
ENV_PATH = BASE_DIR / ".env"
load_dotenv(dotenv_path=ENV_PATH, override=True)


class SecuritySandboxError(PermissionError):
    """Raised when an operation attempts to access an unauthorized filesystem path."""
    pass


class SandboxManager:
    """
    Manages filesystem whitelist enforcement and isolated process execution.
    """

    DEFAULT_ALLOWED = [
        Path.home().resolve(),
        BASE_DIR.resolve(),
        (Path.home() / "Desktop" / "Workspace").resolve(),
        Path("/tmp").resolve(),
        Path("/tmp/agent_sandboxed").resolve(),
    ]

    def __init__(self, allowed_dirs: Optional[List[Path]] = None):
        if allowed_dirs:
            self.allowed_directories = [p.resolve() for p in allowed_dirs]
        else:
            self.allowed_directories = self._load_allowed_directories()

        # Ensure sandbox directories exist
        for d in self.allowed_directories:
            try:
                d.mkdir(parents=True, exist_ok=True)
            except Exception:
                pass

        # Active tracked process IDs
        self.active_pids: Set[int] = set()

    def _load_allowed_directories(self) -> List[Path]:
        """Loads allowed directories from ALLOWED_DIRECTORIES in .env or defaults."""
        raw = os.getenv("ALLOWED_DIRECTORIES", "").strip()
        if not raw:
            return self.DEFAULT_ALLOWED.copy()

        paths = []
        for entry in raw.split(","):
            cleaned = entry.strip()
            if cleaned:
                try:
                    resolved = Path(cleaned).expanduser().resolve()
                    paths.append(resolved)
                except Exception:
                    pass
        if Path.home().resolve() not in paths:
            paths.insert(0, Path.home().resolve())
        tmp_path = Path("/tmp").resolve()
        if tmp_path not in paths:
            paths.append(tmp_path)
        return paths or self.DEFAULT_ALLOWED.copy()

    def is_path_allowed(self, target_path: str | Path) -> bool:
        """
        Check if target_path is within any allowed root directory.
        Resolves symlinks and '..' components to prevent directory traversal.
        """
        try:
            resolved = Path(target_path).expanduser().resolve()
            return any(
                resolved == root or root in resolved.parents 
                for root in self.allowed_directories
            )
        except Exception:
            return False

    def validate_path(self, target_path: str | Path, operation_name: str = "Access") -> Path:
        """
        Validate that the target path resides within an allowed directory.
        Raises SecuritySandboxError if access is denied.
        """
        resolved = Path(target_path).expanduser().resolve()
        if not self.is_path_allowed(resolved):
            allowed_str = ", ".join([str(d) for d in self.allowed_directories])
            raise SecuritySandboxError(
                f"[SECURITY ALERT] {operation_name} Denied for path '{resolved}'. "
                f"Operation is restricted to allowed directories: [{allowed_str}]"
            )
        return resolved

    def register_pid(self, pid: int) -> None:
        """Registers a spawned subprocess PID for process group tracking."""
        self.active_pids.add(pid)

    def unregister_pid(self, pid: int) -> None:
        """Unregisters a completed subprocess PID."""
        self.active_pids.discard(pid)

    def kill_all_active_processes(self) -> int:
        """
        Sends SIGKILL to all active process groups.
        Halts runaway browser/desktop/terminal tasks instantly (< 10ms).
        """
        killed_count = 0
        for pid in list(self.active_pids):
            try:
                pgid = os.getpgid(pid)
                os.killpg(pgid, signal.SIGKILL)
                killed_count += 1
            except (ProcessLookupError, PermissionError):
                pass
            except Exception as e:
                print(f"[KILL ERROR] Failed to signal PGID for PID {pid}: {e}")
        self.active_pids.clear()
        return killed_count

    async def execute_sandboxed_command(
        self,
        cmd: str,
        cwd: Optional[str | Path] = None,
        timeout: int = 60,
        extra_env: Optional[dict] = None
    ) -> tuple[int, str, str]:
        """
        Executes a bash command in a validated directory with process group isolation.
        Returns: (exit_code, stdout, stderr)
        """
        # Validate working directory
        target_cwd = cwd or self.allowed_directories[0]
        safe_cwd = self.validate_path(target_cwd, operation_name="Command Execution CWD")

        env = os.environ.copy()
        if extra_env:
            env.update(extra_env)

        # Spawn in a new process group (os.setsid)
        proc = subprocess.Popen(
            cmd,
            shell=True,
            cwd=str(safe_cwd),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            preexec_fn=os.setsid,
            env=env,
            text=True
        )

        self.register_pid(proc.pid)
        try:
            loop = asyncio.get_running_loop()
            stdout, stderr = await asyncio.wait_for(
                loop.run_in_executor(None, proc.communicate),
                timeout=timeout
            )
            return proc.returncode, stdout or "", stderr or ""
        except asyncio.TimeoutError:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except Exception:
                pass
            return 124, "", f"Command timed out after {timeout} seconds."
        except asyncio.CancelledError:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except Exception:
                pass
            raise
        finally:
            self.unregister_pid(proc.pid)


# Singleton instance
sandbox_manager = SandboxManager()
