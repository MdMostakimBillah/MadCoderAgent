#!/usr/bin/env python3
"""
test_updater.py - Unit tests for core.updater automatic GitHub sync
====================================================================
Verifies:
1. Protected path filtering (.env, .agent_*.json, *.pem, *.key, .venv, etc.)
2. Git smart HTTP info/refs parsing & remote check behavior
3. ZIP/tarball archive update without .git/ (preserves secrets & deletes stale files)
4. Path traversal defense during archive extraction
5. Git-mode update checks & dirty-tree safety guard
6. Engine /update slash command and AUTO_UPDATE=0 toggle
"""

import io
import json
import os
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core.updater import (
    GitHubUpdater,
    _git_blob_sha1,
    _parse_git_info_refs,
    auto_update_enabled,
    is_protected_path,
)
from core.engine import InstructionEngine


def _make_tar_gz(entries: dict[str, bytes], top_dir: str = "MadCoderAgent-main") -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for rel, data in entries.items():
            info = tarfile.TarInfo(name=f"{top_dir}/{rel}")
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
    return buf.getvalue()


class _FakeHTTPResp:
    def __init__(self, body: bytes):
        self.body = body

    def read(self) -> bytes:
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class TestGitHubUpdater(unittest.TestCase):
    def test_protected_paths_are_never_overwritten(self):
        self.assertTrue(is_protected_path(".env"))
        self.assertTrue(is_protected_path(".env.local"))
        self.assertTrue(is_protected_path(".env.prod"))
        self.assertFalse(is_protected_path(".env.example"))
        self.assertTrue(is_protected_path(".agent_settings.json"))
        self.assertTrue(is_protected_path(".agent_custom_models.json"))
        self.assertTrue(is_protected_path(".agent_updater.json"))
        self.assertTrue(is_protected_path("cert.pem"))
        self.assertTrue(is_protected_path("key.pem"))
        self.assertTrue(is_protected_path("voice_server.log"))
        self.assertTrue(is_protected_path(".venv/lib/site.py"))
        self.assertTrue(is_protected_path(".git/config"))
        self.assertFalse(is_protected_path("core/updater.py"))
        self.assertFalse(is_protected_path("README.md"))

    def test_parse_git_info_refs(self):
        sha = "a" * 40
        sample = (
            "001e# service=git-upload-pack\n"
            f"0000009b{sha} HEAD\x00multi_ack thin-pack\n"
            f"003d{sha} refs/heads/main\n"
        )
        self.assertEqual(_parse_git_info_refs(sample, "main"), sha)
        self.assertIsNone(_parse_git_info_refs(sample, "dev"))

    def test_archive_update_preserves_user_secrets_and_removes_stale_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Simulate user ZIP install with local secrets + an obsolete upstream file
            (root / ".env").write_text("TELEGRAM_BOT_TOKEN=REAL_SECRET\n", encoding="utf-8")
            (root / ".agent_settings.json").write_text('{"theme":"custom"}', encoding="utf-8")
            (root / "cert.pem").write_text("CERT", encoding="utf-8")
            (root / "old_removed.py").write_text("# obsolete\n", encoding="utf-8")
            (root / "core").mkdir()
            (root / "core" / "mod.py").write_text("VERSION = 1\n", encoding="utf-8")

            upd = GitHubUpdater(base_dir=root)
            upd._save_state({
                "installed_sha": "1" * 40,
                "tracked_files": ["core/mod.py", "old_removed.py"],
            })

            new_sha = "2" * 40
            tar_bytes = _make_tar_gz({
                "core/mod.py": b"VERSION = 2\n",
                "new_feature.py": b"ENABLED = True\n",
                ".env": b"SHOULD_NOT_OVERWRITE\n",
                "../../evil.txt": b"TRAVERSAL\n",
            })

            def fake_urlopen(req, timeout=10):
                url = getattr(req, "full_url", str(req))
                if "info/refs" in url:
                    return _FakeHTTPResp(f"003d{new_sha} refs/heads/main\n".encode("utf-8"))
                if "archive/refs/heads" in url:
                    return _FakeHTTPResp(tar_bytes)
                raise AssertionError(f"Unexpected URL: {url}")

            with patch("core.updater.urllib.request.urlopen", side_effect=fake_urlopen):
                res = upd.check_and_apply_update(quick=True, sync_deps=False, force=True)

            self.assertTrue(res["ok"])
            self.assertTrue(res["updated"])
            self.assertEqual(res["mode"], "archive")
            self.assertEqual((root / "core" / "mod.py").read_text(encoding="utf-8"), "VERSION = 2\n")
            self.assertEqual((root / "new_feature.py").read_text(encoding="utf-8"), "ENABLED = True\n")
            self.assertEqual((root / ".env").read_text(encoding="utf-8"), "TELEGRAM_BOT_TOKEN=REAL_SECRET\n")
            self.assertEqual((root / ".agent_settings.json").read_text(encoding="utf-8"), '{"theme":"custom"}')
            self.assertEqual((root / "cert.pem").read_text(encoding="utf-8"), "CERT")
            self.assertFalse((root / "old_removed.py").exists())
            self.assertFalse((root.parent / "evil.txt").exists())
            self.assertEqual(upd.get_local_sha(), new_sha)

            # Second check sees matching installed_sha -> no re-download
            with patch("core.updater.urllib.request.urlopen", side_effect=fake_urlopen):
                res2 = upd.check_and_apply_update(quick=True, sync_deps=False, force=True)
            self.assertTrue(res2["ok"])
            self.assertFalse(res2["updated"])

    def test_zip_first_run_tree_match_avoids_redundant_download(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "app.py").write_bytes(b"print('ok')\n")
            blob_sha = _git_blob_sha1(root / "app.py")
            remote_sha = "3" * 40

            tree_payload = json.dumps({
                "sha": remote_sha,
                "tree": [{"path": "app.py", "type": "blob", "sha": blob_sha}],
            }).encode("utf-8")

            def fake_urlopen(req, timeout=10):
                url = getattr(req, "full_url", str(req))
                if "info/refs" in url:
                    return _FakeHTTPResp(f"003d{remote_sha} refs/heads/main\n".encode("utf-8"))
                if "git/trees" in url:
                    return _FakeHTTPResp(tree_payload)
                raise AssertionError(f"Should not download archive when tree matches: {url}")

            upd = GitHubUpdater(base_dir=root)
            with patch("core.updater.urllib.request.urlopen", side_effect=fake_urlopen):
                chk = upd.check_for_updates(timeout=3.0)

            self.assertTrue(chk["ok"])
            self.assertFalse(chk["update_available"])
            self.assertEqual(upd.get_local_sha(), remote_sha)

    def test_git_mode_fast_forward_update_and_dirty_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            remote_repo = base / "remote.git"
            local_repo = base / "local"
            subprocess.run(["git", "init", "--bare", "-b", "main", str(remote_repo)], check=True, capture_output=True)

            seed = base / "seed"
            subprocess.run(["git", "clone", str(remote_repo), str(seed)], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(seed), "config", "user.name", "Test"], check=True)
            subprocess.run(["git", "-C", str(seed), "config", "user.email", "test@example.com"], check=True)
            (seed / "app.py").write_text("VER = 1\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(seed), "add", "app.py"], check=True)
            subprocess.run(["git", "-C", str(seed), "commit", "-m", "v1"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(seed), "push", "-u", "origin", "main"], check=True, capture_output=True)

            subprocess.run(["git", "clone", str(remote_repo), str(local_repo)], check=True, capture_output=True)
            (local_repo / ".env").write_text("SECRET=keep\n", encoding="utf-8")

            # Push v2 upstream
            (seed / "app.py").write_text("VER = 2\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(seed), "add", "app.py"], check=True)
            subprocess.run(["git", "-C", str(seed), "commit", "-m", "v2"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(seed), "push", "origin", "main"], check=True, capture_output=True)

            upd = GitHubUpdater(base_dir=local_repo)
            res = upd.check_and_apply_update(quick=False, sync_deps=False, force=True)
            self.assertTrue(res["ok"])
            self.assertTrue(res["updated"])
            self.assertEqual(res["mode"], "git")
            self.assertEqual((local_repo / "app.py").read_text(encoding="utf-8"), "VER = 2\n")
            self.assertEqual((local_repo / ".env").read_text(encoding="utf-8"), "SECRET=keep\n")

            # Dirty tracked modification blocks overwrite safely
            (seed / "app.py").write_text("VER = 3\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(seed), "add", "app.py"], check=True)
            subprocess.run(["git", "-C", str(seed), "commit", "-m", "v3"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(seed), "push", "origin", "main"], check=True, capture_output=True)

            (local_repo / "app.py").write_text("VER = 999\n", encoding="utf-8")
            res_dirty = upd.check_and_apply_update(quick=False, sync_deps=False, force=True)
            self.assertFalse(res_dirty["updated"])
            self.assertIn("uncommitted edits", res_dirty["message"])
            self.assertEqual((local_repo / "app.py").read_text(encoding="utf-8"), "VER = 999\n")

    def test_auto_update_env_toggle_and_engine_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            env_f = Path(tmp) / ".env"
            env_f.write_text("AUTO_UPDATE=0\n", encoding="utf-8")
            with patch.dict(os.environ, {}, clear=False):
                os.environ.pop("AUTO_UPDATE", None)
                os.environ.pop("MADCODER_DISABLE_AUTO_UPDATE", None)
                self.assertFalse(auto_update_enabled(env_f))

                env_f.write_text("AUTO_UPDATE=1\n", encoding="utf-8")
                self.assertTrue(auto_update_enabled(env_f))

        eng = InstructionEngine()
        _, cmd, _ = eng.resolve_instruction("/update")
        self.assertEqual(cmd, "__UPDATE__")

    def test_archive_and_git_update_preserve_typography_settings(self):
        """Updating via archive or git preserves saved font family & font size settings."""
        from core.settings import SettingsManager

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            backup_file = root / "xdg_backup" / "settings.json"
            settings_file = root / ".agent_settings.json"
            mgr = SettingsManager(file_path=settings_file, backup_file_path=backup_file)
            mgr.set_typography("terminal", "Courier Prime", 13.5)
            mgr.set_typography("ui", "Roboto", 10.5)
            mgr.save()

            (root / "app.py").write_text("V = 1\n", encoding="utf-8")
            upd = GitHubUpdater(base_dir=root)
            upd._save_state({"installed_sha": "1" * 40, "tracked_files": ["app.py"]})

            tar_bytes = _make_tar_gz({
                "app.py": b"V = 2\n",
                ".agent_settings.json": b'{"typography":{"terminal":{"font_family":"DEFAULT","font_size":8.0}}}',
            })

            def fake_urlopen(req, timeout=10):
                url = getattr(req, "full_url", str(req))
                if "info/refs" in url:
                    return _FakeHTTPResp(f"003d{'2' * 40} refs/heads/main\n".encode("utf-8"))
                if "archive/refs/heads" in url:
                    return _FakeHTTPResp(tar_bytes)
                raise AssertionError(f"Unexpected URL: {url}")

            with patch("core.updater.urllib.request.urlopen", side_effect=fake_urlopen):
                res = upd.check_and_apply_update(quick=True, sync_deps=False, force=True)

            self.assertTrue(res["ok"])
            self.assertTrue(res["updated"])
            reloaded = SettingsManager(file_path=settings_file, backup_file_path=backup_file)
            self.assertEqual(reloaded.get_typography("terminal")["font_family"], "Courier Prime")
            self.assertEqual(reloaded.get_typography("terminal")["font_size"], 13.5)
            self.assertEqual(reloaded.get_typography("ui")["font_family"], "Roboto")
            self.assertEqual(reloaded.get_typography("ui")["font_size"], 10.5)


if __name__ == "__main__":
    unittest.main()
