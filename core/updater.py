#!/usr/bin/env python3
"""
core.updater - Automatic GitHub Live Sync & Self-Updater
=========================================================
Keeps any downloaded installation (both `git clone` and GitHub ZIP downloads)
synchronized with the upstream GitHub repository (`main` branch) without
requiring manual re-downloads and without touching local user secrets/state.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from core.config import BASE_DIR, DATA_DIR, ENV_FILE, is_appimage_mode

GITHUB_OWNER = os.getenv("MADCODER_GITHUB_OWNER", "MdMostakimBillah").strip() or "MdMostakimBillah"
GITHUB_REPO = os.getenv("MADCODER_GITHUB_REPO", "MadCoderAgent").strip() or "MadCoderAgent"
GITHUB_BRANCH = os.getenv("MADCODER_GITHUB_BRANCH", "main").strip() or "main"

REPO_GIT_URL = f"https://github.com/{GITHUB_OWNER}/{GITHUB_REPO}.git"
INFO_REFS_URL = f"https://github.com/{GITHUB_OWNER}/{GITHUB_REPO}.git/info/refs?service=git-upload-pack"
ARCHIVE_URL = f"https://github.com/{GITHUB_OWNER}/{GITHUB_REPO}/archive/refs/heads/{GITHUB_BRANCH}.tar.gz"
TREE_API_URL = f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}/git/trees/{GITHUB_BRANCH}?recursive=1"
COMMIT_API_URL = f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}/commits/{GITHUB_BRANCH}"

RELEASES_LATEST_API_URL = f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}/releases/latest"
RELEASES_PAGE_URL = f"https://github.com/{GITHUB_OWNER}/{GITHUB_REPO}/releases/latest"

UPDATER_STATE_FILE = DATA_DIR / ".agent_updater.json"

EXECUTABLE_SCRIPTS: Tuple[str, ...] = (
    "install.sh",
    "install_service.sh",
    "run_assistant.sh",
    "setup_desktop_control.sh",
    "update.sh",
    "bot.py",
    "gnome_assistant.py",
    "run_voice_server.py",
    "desktop_control.py",
    "browser_agent.py",
)

PROTECTED_TOP_DIRS: Set[str] = {
    ".git",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
}

PROTECTED_EXACT_NAMES: Set[str] = {
    ".env",
    ".env.local",
    ".active_instruction.json",
    ".telegram_offset",
    ".telegram_tasks.json",
    ".voice_server.pid",
    ".voice_server.url",
    ".voice_tunnel.pid",
    "cloudflared.log",
    "voice_server.log",
}


def is_protected_path(rel_path: str) -> bool:
    """Returns True if a relative path holds local user secrets, state, logs, or venv files."""
    norm = (rel_path or "").replace("\\", "/").strip("/")
    if not norm:
        return True
    parts = norm.split("/")
    if any(p in PROTECTED_TOP_DIRS for p in parts):
        return True
    name = parts[-1]
    if name in PROTECTED_EXACT_NAMES:
        return True
    if name.startswith(".env.") and name != ".env.example":
        return True
    if name.startswith(".agent_") and name.endswith(".json"):
        return True
    if name.startswith("photo_") and name.endswith(".jpg"):
        return True
    if any(name.endswith(ext) for ext in (".pem", ".key", ".log", ".pid", ".db", ".sqlite", ".sqlite3", ".tmp", ".pyc")):
        return True
    return False


def _read_env_auto_update(env_path: Path = ENV_FILE) -> Optional[str]:
    """Reads AUTO_UPDATE directly from .env if not already in process environment."""
    if "AUTO_UPDATE" in os.environ:
        return os.environ["AUTO_UPDATE"]
    if env_path.exists():
        try:
            for line in env_path.read_text(encoding="utf-8", errors="replace").splitlines():
                s = line.strip()
                if not s or s.startswith("#"):
                    continue
                if s.startswith("AUTO_UPDATE="):
                    return s.split("=", 1)[1].strip().strip("\"'")
        except Exception:
            pass
    return None


def auto_update_enabled(env_path: Path = ENV_FILE) -> bool:
    """Returns True unless explicitly disabled via AUTO_UPDATE=0 or MADCODER_DISABLE_AUTO_UPDATE=1."""
    if os.getenv("MADCODER_DISABLE_AUTO_UPDATE", "").strip() in ("1", "true", "yes"):
        return False
    val = (_read_env_auto_update(env_path) or "1").strip().lower()
    return val not in ("0", "false", "no", "off")


def _file_sha256(path: Path) -> str:
    if not path.exists() or not path.is_file():
        return ""
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except Exception:
        return ""


def _git_blob_sha1(path: Path) -> str:
    if not path.exists() or not path.is_file():
        return ""
    data = path.read_bytes()
    header = f"blob {len(data)}\0".encode("utf-8")
    return hashlib.sha1(header + data).hexdigest()


def _chmod_executables(base_dir: Path) -> None:
    for rel in EXECUTABLE_SCRIPTS:
        p = base_dir / rel
        if p.exists() and p.is_file():
            try:
                p.chmod(p.stat().st_mode | 0o111)
            except Exception:
                pass


def reexec_current_process(mode_flag: str = "") -> None:
    """Re-execs the running application (routing through $APPIMAGE when inside an AppImage)."""
    os.environ["MADCODER_UPDATED_REEXEC"] = "1"
    appimage_path = os.environ.get("APPIMAGE", "").strip()
    if appimage_path and os.path.isfile(appimage_path) and os.access(appimage_path, os.X_OK):
        args = [appimage_path]
        if mode_flag and mode_flag not in sys.argv[1:]:
            args.append(mode_flag)
        args.extend(sys.argv[1:])
        os.execv(appimage_path, args)
    os.execv(sys.executable, [sys.executable, *sys.argv])


def _sync_requirements_if_changed(
    base_dir: Path,
    old_req_hash: str,
    target_pure_dir: Optional[Path] = None,
) -> Tuple[bool, str]:
    """Re-installs pip requirements into .venv (or AppImage pure-Python overlay) when requirements.txt changed."""
    new_req_hash = _file_sha256(base_dir / "requirements.txt")
    if not new_req_hash or new_req_hash == old_req_hash:
        return False, ""

    if target_pure_dir is not None:
        # AppImage overlay pure-Python sync using host pip if available
        pip_cmd: Optional[List[str]] = None
        if shutil.which("pip3"):
            pip_cmd = ["pip3"]
        elif shutil.which("pip"):
            pip_cmd = ["pip"]
        else:
            try:
                chk = subprocess.run([sys.executable, "-m", "pip", "--version"], capture_output=True, timeout=5)
                if chk.returncode == 0:
                    pip_cmd = [sys.executable, "-m", "pip"]
            except Exception:
                pass
        if not pip_cmd:
            return False, ""
        try:
            target_pure_dir.mkdir(parents=True, exist_ok=True)
            req_lines = []
            for raw in (base_dir / "requirements.txt").read_text(encoding="utf-8", errors="replace").splitlines():
                s = raw.strip()
                if not s or s.startswith("#") or ";" in s:
                    continue
                req_lines.append(s)
            if not req_lines:
                return False, ""
            proc = subprocess.run(
                [*pip_cmd, "install", "--target", str(target_pure_dir), "--platform", "any", "--only-binary=:all:", "--no-deps", "--upgrade", "--quiet", *req_lines],
                cwd=str(base_dir),
                capture_output=True,
                text=True,
                timeout=120,
            )
            if proc.returncode == 0:
                return True, "Updated portable Python packages."
        except Exception:
            pass
        return False, ""

    pip_bin = base_dir / ".venv" / "bin" / "pip"
    if not pip_bin.exists():
        return False, ""
    try:
        proc = subprocess.run(
            [str(pip_bin), "install", "-r", str(base_dir / "requirements.txt")],
            cwd=str(base_dir),
            capture_output=True,
            text=True,
            timeout=180,
        )
        if proc.returncode == 0:
            return True, "Updated Python dependencies from requirements.txt."
        return False, f"Dependency sync warning: {(proc.stderr or proc.stdout).strip()[:160]}"
    except Exception as exc:
        return False, f"Dependency sync skipped: {exc}"


def _parse_git_info_refs(raw_text: str, branch: str = GITHUB_BRANCH) -> Optional[str]:
    """Extracts the 40-char commit SHA for refs/heads/<branch> from Git smart-HTTP info/refs."""
    target_ref = f"refs/heads/{branch}"
    m = re.search(rf"([0-9a-f]{{40}})\s+{re.escape(target_ref)}(?:\x00|\s|$)", raw_text or "")
    return m.group(1) if m else None


class GitHubUpdater:
    """Checks and applies upstream GitHub updates for both git-cloned and ZIP installs."""

    def __init__(
        self,
        base_dir: Path = BASE_DIR,
        state_file: Optional[Path] = None,
        branch: str = GITHUB_BRANCH,
        repo_git_url: str = REPO_GIT_URL,
        info_refs_url: str = INFO_REFS_URL,
        archive_url: str = ARCHIVE_URL,
        tree_api_url: str = TREE_API_URL,
    ):
        self.base_dir = Path(base_dir)
        if state_file is not None:
            self.state_file = state_file
        elif self.base_dir == BASE_DIR:
            self.state_file = UPDATER_STATE_FILE
        else:
            self.state_file = self.base_dir / ".agent_updater.json"
        self.branch = branch
        self.repo_git_url = repo_git_url
        self.info_refs_url = info_refs_url
        self.archive_url = archive_url
        self.tree_api_url = tree_api_url

    def has_git_repo(self) -> bool:
        return (self.base_dir / ".git").exists() and bool(shutil.which("git"))

    def _load_state(self) -> Dict[str, Any]:
        if self.state_file.exists():
            try:
                data = json.loads(self.state_file.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
            except Exception:
                pass
        return {}

    def _save_state(self, data: Dict[str, Any]) -> None:
        try:
            tmp = tempfile.NamedTemporaryFile(
                "w", dir=self.state_file.parent, delete=False, encoding="utf-8"
            )
            json.dump(data, tmp, indent=2)
            tmp.close()
            os.replace(tmp.name, self.state_file)
        except Exception:
            pass

    def _run_git(self, args: List[str], timeout: float = 20.0) -> subprocess.CompletedProcess:
        env = os.environ.copy()
        env["GIT_TERMINAL_PROMPT"] = "0"
        return subprocess.run(
            ["git", *args],
            cwd=str(self.base_dir),
            capture_output=True,
            text=True,
            timeout=timeout,
            env=env,
        )

    def get_bundled_dir(self) -> Path:
        env_b = os.environ.get("MADCODER_BUNDLED_HOME", "").strip()
        return Path(env_b) if env_b else self.base_dir

    def get_overlay_dir(self) -> Path:
        env_o = os.environ.get("MADCODER_OVERLAY_HOME", "").strip()
        if env_o:
            return Path(os.path.expanduser(env_o))
        xdg_data = os.environ.get("XDG_DATA_HOME", "").strip()
        data_root = Path(os.path.expanduser(xdg_data)) if xdg_data else (Path.home() / ".local" / "share")
        return data_root / "madcoder-agent" / "app"

    def get_bundled_sha(self) -> str:
        for cand in (self.get_bundled_dir() / ".bundled_sha", self.base_dir / ".bundled_sha"):
            try:
                if cand.exists():
                    sha = cand.read_text(encoding="utf-8").strip()
                    if re.fullmatch(r"[0-9a-f]{40}", sha):
                        return sha
            except Exception:
                pass
        return ""

    def get_local_sha(self) -> str:
        if self.is_appimage():
            bundled_sha = self.get_bundled_sha()
            overlay_dir = self.get_overlay_dir()
            inst_file = overlay_dir / ".installed_sha"
            base_file = overlay_dir / ".base_bundled_sha"
            if inst_file.exists():
                try:
                    overlay_base = base_file.read_text(encoding="utf-8").strip() if base_file.exists() else ""
                    if not bundled_sha or not overlay_base or overlay_base == bundled_sha:
                        sha = inst_file.read_text(encoding="utf-8").strip()
                        if re.fullmatch(r"[0-9a-f]{40}", sha):
                            return sha
                except Exception:
                    pass
            if bundled_sha:
                return bundled_sha
            st = self._load_state()
            if not bundled_sha or st.get("base_bundled_sha") == bundled_sha:
                return str(st.get("installed_sha") or "").strip()
            return ""

        if self.has_git_repo():
            try:
                proc = self._run_git(["rev-parse", "HEAD"], timeout=5.0)
                if proc.returncode == 0:
                    sha = (proc.stdout or "").strip()
                    if re.fullmatch(r"[0-9a-f]{40}", sha):
                        return sha
            except Exception:
                pass
        return str(self._load_state().get("installed_sha") or "").strip()

    def get_remote_head_sha(self, timeout: float = 4.0) -> Optional[str]:
        """Fetches the latest commit SHA on GitHub main without hitting REST rate limits."""
        if self.has_git_repo():
            try:
                proc = self._run_git(["ls-remote", "origin", f"refs/heads/{self.branch}"], timeout=timeout)
                if proc.returncode == 0:
                    m = re.search(r"([0-9a-f]{40})\s+", proc.stdout or "")
                    if m:
                        return m.group(1)
            except Exception:
                pass

        try:
            req = urllib.request.Request(
                self.info_refs_url,
                headers={"User-Agent": "MadCoderAgent-Updater/1.0"},
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
            sha = _parse_git_info_refs(raw, self.branch)
            if sha:
                return sha
        except Exception:
            pass

        try:
            req = urllib.request.Request(
                COMMIT_API_URL,
                headers={"User-Agent": "MadCoderAgent-Updater/1.0", "Accept": "application/vnd.github+json"},
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            sha = str(data.get("sha") or "").strip()
            if re.fullmatch(r"[0-9a-f]{40}", sha):
                return sha
        except Exception:
            pass

        return None

    def _zip_matches_remote_tree(self, remote_sha: str, timeout: float = 6.0) -> Tuple[bool, List[str]]:
        """
        For ZIP installs without .agent_updater.json yet: compares local files against
        GitHub's git tree blob SHAs so up-to-date ZIP installs avoid re-downloading.
        """
        try:
            req = urllib.request.Request(
                self.tree_api_url,
                headers={"User-Agent": "MadCoderAgent-Updater/1.0", "Accept": "application/vnd.github+json"},
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            tree = data.get("tree") or []
            if not isinstance(tree, list) or not tree:
                return False, []
            tracked: List[str] = []
            all_match = True
            for item in tree:
                if item.get("type") != "blob":
                    continue
                rel = str(item.get("path") or "").strip("/")
                if not rel or is_protected_path(rel):
                    continue
                tracked.append(rel)
                if all_match:
                    local_file = self.base_dir / rel
                    if not local_file.exists() or _git_blob_sha1(local_file) != item.get("sha"):
                        all_match = False
            if all_match and tracked:
                self._save_state({
                    "installed_sha": remote_sha,
                    "tracked_files": tracked,
                    "source": "archive",
                    "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                })
            return all_match, tracked
        except Exception:
            return False, []

    def record_current_version(self, timeout: float = 5.0) -> bool:
        """Records the installed commit SHA after initial setup."""
        local_sha = self.get_local_sha()
        if local_sha and self.has_git_repo():
            self._save_state({
                "installed_sha": local_sha,
                "source": "git",
                "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            })
            return True

        remote_sha = self.get_remote_head_sha(timeout=timeout)
        if not remote_sha:
            return False

        matched, tracked = self._zip_matches_remote_tree(remote_sha, timeout=timeout)
        if matched:
            return True

        self._save_state({
            "installed_sha": remote_sha,
            "tracked_files": tracked,
            "source": "archive",
            "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        })
        return True

    def is_appimage(self) -> bool:
        """Returns True if this updater targets an AppImage runtime (bundled or live-overlay)."""
        try:
            if not is_appimage_mode():
                return False
            resolved = self.base_dir.resolve()
            if resolved == BASE_DIR.resolve():
                return True
            if resolved == self.get_overlay_dir().resolve() or resolved == self.get_bundled_dir().resolve():
                return True
            return False
        except Exception:
            return False

    def check_for_updates(self, timeout: float = 4.0) -> Dict[str, Any]:
        """Checks whether upstream GitHub `main` has commits newer than the local copy."""
        if self.is_appimage():
            mode = "appimage-overlay"
        elif self.has_git_repo():
            mode = "git"
        else:
            mode = "archive"
        local_sha = self.get_local_sha()
        remote_sha = self.get_remote_head_sha(timeout=timeout)

        if not remote_sha:
            return {
                "ok": False,
                "update_available": False,
                "local_sha": local_sha,
                "remote_sha": "",
                "mode": mode,
                "message": "Could not reach GitHub (offline or timed out).",
            }

        if not local_sha and mode in ("archive", "appimage-overlay"):
            matched, _ = self._zip_matches_remote_tree(remote_sha, timeout=timeout)
            if matched:
                local_sha = remote_sha

        if local_sha == remote_sha:
            return {
                "ok": True,
                "update_available": False,
                "local_sha": local_sha,
                "remote_sha": remote_sha,
                "mode": mode,
                "message": f"Already up to date ({remote_sha[:7]}).",
            }

        return {
            "ok": True,
            "update_available": True,
            "local_sha": local_sha,
            "remote_sha": remote_sha,
            "mode": mode,
            "message": f"Update available: {(local_sha[:7] if local_sha else 'unknown')} -> {remote_sha[:7]}",
        }

    def apply_update(self, timeout: float = 30.0, sync_deps: bool = True, remote_sha: str = "") -> Dict[str, Any]:
        """Downloads and applies the latest update from GitHub without touching user config/secrets."""
        appimage_mode = self.is_appimage()
        target_dir = self.get_overlay_dir() if appimage_mode else self.base_dir
        old_req_hash = _file_sha256(
            (target_dir / "requirements.txt") if (target_dir / "requirements.txt").exists() else (self.base_dir / "requirements.txt")
        )
        settings_path = target_dir / ".agent_settings.json"
        settings_snapshot: Optional[bytes] = None
        if not appimage_mode and settings_path.exists() and settings_path.is_file():
            try:
                settings_snapshot = settings_path.read_bytes()
            except Exception:
                settings_snapshot = None

        if appimage_mode:
            res = self._apply_archive_update(
                timeout=timeout,
                remote_sha=remote_sha,
                target_dir=target_dir,
                mode_label="appimage-overlay",
                base_bundled_sha=self.get_bundled_sha(),
            )
            if res.get("updated"):
                # Preserve bundled binary models if not overwritten
                bundled_models = self.get_bundled_dir() / "models"
                overlay_models = target_dir / "models"
                if bundled_models.is_dir() and not overlay_models.exists():
                    try:
                        shutil.copytree(bundled_models, overlay_models)
                    except Exception:
                        pass
        elif self.has_git_repo():
            res = self._apply_git_update(timeout=timeout)
        else:
            res = self._apply_archive_update(timeout=timeout, remote_sha=remote_sha)

        if settings_snapshot is not None:
            try:
                cur_bytes = settings_path.read_bytes() if settings_path.exists() else None
                if cur_bytes != settings_snapshot:
                    tmp = tempfile.NamedTemporaryFile(dir=settings_path.parent, delete=False)
                    tmp.write(settings_snapshot)
                    tmp.close()
                    os.replace(tmp.name, settings_path)
            except Exception:
                pass

        if res.get("updated"):
            _chmod_executables(target_dir)
            if sync_deps:
                pure_dir = (target_dir.parent / "python-pure") if appimage_mode else None
                deps_changed, deps_msg = _sync_requirements_if_changed(
                    target_dir,
                    old_req_hash,
                    target_pure_dir=pure_dir,
                )
                res["deps_updated"] = deps_changed
                if deps_msg:
                    res["message"] = f"{res['message']} {deps_msg}".strip()
        return res

    def _apply_git_update(self, timeout: float = 30.0) -> Dict[str, Any]:
        old_sha = self.get_local_sha()
        try:
            st = self._run_git(["status", "--porcelain", "--untracked-files=no"], timeout=6.0)
            if st.returncode == 0 and (st.stdout or "").strip():
                return {
                    "ok": False,
                    "updated": False,
                    "mode": "git",
                    "local_sha": old_sha,
                    "remote_sha": "",
                    "message": "Skipped auto-update: tracked local files have uncommitted edits.",
                }

            fetch = self._run_git(["fetch", "origin", self.branch], timeout=timeout)
            if fetch.returncode != 0:
                return {
                    "ok": False,
                    "updated": False,
                    "mode": "git",
                    "local_sha": old_sha,
                    "remote_sha": "",
                    "message": f"git fetch failed: {(fetch.stderr or fetch.stdout).strip()[:160]}",
                }

            merge = self._run_git(["merge", "--ff-only", f"origin/{self.branch}"], timeout=timeout)
            if merge.returncode != 0:
                return {
                    "ok": False,
                    "updated": False,
                    "mode": "git",
                    "local_sha": old_sha,
                    "remote_sha": "",
                    "message": f"Fast-forward merge failed: {(merge.stderr or merge.stdout).strip()[:160]}",
                }

            new_sha = self.get_local_sha()
            changed = bool(new_sha and new_sha != old_sha)
            self._save_state({
                "installed_sha": new_sha,
                "source": "git",
                "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            })
            return {
                "ok": True,
                "updated": changed,
                "mode": "git",
                "local_sha": old_sha,
                "remote_sha": new_sha,
                "message": (
                    f"Updated from {old_sha[:7] or 'old'} to {new_sha[:7]}."
                    if changed
                    else f"Already up to date ({new_sha[:7]})."
                ),
            }
        except Exception as exc:
            return {
                "ok": False,
                "updated": False,
                "mode": "git",
                "local_sha": old_sha,
                "remote_sha": "",
                "message": f"Git update error: {str(exc)[:160]}",
            }

    def _apply_archive_update(
        self,
        timeout: float = 30.0,
        remote_sha: str = "",
        target_dir: Optional[Path] = None,
        mode_label: str = "archive",
        base_bundled_sha: str = "",
    ) -> Dict[str, Any]:
        dest_dir = Path(target_dir) if target_dir is not None else self.base_dir
        dest_dir.mkdir(parents=True, exist_ok=True)
        prev_state = self._load_state()
        old_sha = self.get_local_sha() or str(prev_state.get("installed_sha") or "").strip()
        old_tracked = set(prev_state.get("tracked_files") or [])

        if not remote_sha:
            remote_sha = self.get_remote_head_sha(timeout=min(timeout, 6.0)) or ""

        try:
            req = urllib.request.Request(
                self.archive_url,
                headers={"User-Agent": "MadCoderAgent-Updater/1.0"},
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                archive_bytes = resp.read()

            with tempfile.TemporaryDirectory() as tmp_dir:
                tmp_root = Path(tmp_dir).resolve()
                with tarfile.open(fileobj=io.BytesIO(archive_bytes), mode="r:gz") as tf:
                    members_to_copy: List[Tuple[str, Path]] = []
                    for member in tf.getmembers():
                        if not member.isfile():
                            continue
                        raw_parts = Path(member.name).parts
                        if len(raw_parts) < 2:
                            continue
                        rel_path = "/".join(raw_parts[1:])
                        if is_protected_path(rel_path):
                            continue
                        dest_rel = Path(rel_path)
                        if dest_rel.is_absolute() or ".." in dest_rel.parts:
                            continue
                        extracted = tf.extractfile(member)
                        if extracted is None:
                            continue
                        stage_file = (tmp_root / dest_rel).resolve()
                        if tmp_root not in stage_file.parents and stage_file != tmp_root:
                            continue
                        stage_file.parent.mkdir(parents=True, exist_ok=True)
                        stage_file.write_bytes(extracted.read())
                        members_to_copy.append((rel_path, stage_file))

                new_tracked: List[str] = []
                for rel_path, stage_file in members_to_copy:
                    target = dest_dir / rel_path
                    target.parent.mkdir(parents=True, exist_ok=True)
                    tmp_out = tempfile.NamedTemporaryFile(
                        dir=target.parent, delete=False
                    )
                    tmp_out.write(stage_file.read_bytes())
                    tmp_out.close()
                    os.replace(tmp_out.name, target)
                    new_tracked.append(rel_path)

                # Clean up files that were removed upstream (only among previously tracked paths)
                new_tracked_set = set(new_tracked)
                for stale_rel in sorted(old_tracked - new_tracked_set):
                    if is_protected_path(stale_rel):
                        continue
                    stale_path = dest_dir / stale_rel
                    if stale_path.exists() and stale_path.is_file():
                        try:
                            stale_path.unlink()
                        except Exception:
                            pass

            final_sha = remote_sha or old_sha
            if mode_label == "appimage-overlay":
                if final_sha:
                    (dest_dir / ".installed_sha").write_text(final_sha, encoding="utf-8")
                if base_bundled_sha:
                    (dest_dir / ".base_bundled_sha").write_text(base_bundled_sha, encoding="utf-8")

            state_payload: Dict[str, Any] = {
                "installed_sha": final_sha,
                "tracked_files": new_tracked,
                "source": mode_label,
                "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            }
            if base_bundled_sha:
                state_payload["base_bundled_sha"] = base_bundled_sha
            self._save_state(state_payload)

            short_new = remote_sha[:7] if remote_sha else "latest"
            return {
                "ok": True,
                "updated": True,
                "mode": mode_label,
                "local_sha": old_sha,
                "remote_sha": remote_sha,
                "message": f"Updated {len(new_tracked)} files from GitHub ({short_new}).",
            }
        except Exception as exc:
            return {
                "ok": False,
                "updated": False,
                "mode": mode_label,
                "local_sha": old_sha,
                "remote_sha": remote_sha,
                "message": f"Archive update error: {str(exc)[:160]}",
            }

    def check_and_apply_update(
        self,
        quick: bool = False,
        sync_deps: bool = True,
        force: bool = False,
    ) -> Dict[str, Any]:
        """Checks upstream GitHub and automatically applies updates if newer commits exist."""
        env_path = ENV_FILE if self.base_dir == BASE_DIR else (self.base_dir / ".env")
        if not force and not auto_update_enabled(env_path):
            return {
                "ok": True,
                "updated": False,
                "skipped": True,
                "message": "Auto-update disabled (AUTO_UPDATE=0).",
            }

        check_timeout = 3.5 if quick else 8.0
        apply_timeout = 25.0 if quick else 60.0

        chk = self.check_for_updates(timeout=check_timeout)
        if not chk.get("ok"):
            return {
                "ok": False,
                "updated": False,
                "mode": chk.get("mode", "archive"),
                "local_sha": chk.get("local_sha", ""),
                "remote_sha": "",
                "message": chk.get("message", "Offline"),
            }

        if not chk.get("update_available"):
            return {
                "ok": True,
                "updated": False,
                "mode": chk.get("mode", "archive"),
                "local_sha": chk.get("local_sha", ""),
                "remote_sha": chk.get("remote_sha", ""),
                "message": chk.get("message", "Up to date."),
            }

        return self.apply_update(
            timeout=apply_timeout,
            sync_deps=sync_deps,
            remote_sha=chk.get("remote_sha", ""),
        )


updater = GitHubUpdater()


def main(argv: Optional[List[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)

    if "--record-version" in args:
        ok = updater.record_current_version()
        return 0 if ok else 0

    if "--check" in args:
        res = updater.check_for_updates(timeout=8.0)
        if "--json" in args:
            print(json.dumps(res, indent=2))
        else:
            print(res.get("message", ""))
        return 0 if res.get("ok") else 1

    if "--sync-quick" in args:
        res = updater.check_and_apply_update(quick=True, sync_deps=True, force=False)
        if res.get("updated"):
            print(f"[UPDATER] {res.get('message', 'Updated from GitHub.')}")
            return 42
        return 0

    # Default or --update: interactive check & apply
    res = updater.check_and_apply_update(quick=False, sync_deps=True, force=True)
    if "--json" in args:
        print(json.dumps(res, indent=2))
    else:
        print(res.get("message", ""))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
