#!/usr/bin/env python3
"""
test_appimage.py - Tests for AppImage-safe runtime paths, live-overlay auto-updater, and packaging assets
"""

import io
import os
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import core.config as cfg
from core.updater import GitHubUpdater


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


class TestAppImageRuntimeAndPackaging(unittest.TestCase):
    def test_get_data_dir_uses_xdg_config_when_appimage_env_set(self):
        with tempfile.TemporaryDirectory() as tmp:
            xdg_cfg = Path(tmp) / "xdg_cfg"
            env_patch = {
                "APPIMAGE": "/tmp/FakeMadCoder.AppImage",
                "APPDIR": "/tmp/.mount_FakeMadCoder",
                "XDG_CONFIG_HOME": str(xdg_cfg),
            }
            with patch.dict(os.environ, env_patch, clear=False):
                os.environ.pop("MADCODER_DATA_DIR", None)
                self.assertTrue(cfg.is_appimage_mode())
                data_dir = cfg.get_data_dir()
                self.assertEqual(data_dir, xdg_cfg / "madcoder-agent")
                self.assertTrue(data_dir.is_dir())
                if (cfg.BASE_DIR / ".env.example").exists():
                    self.assertTrue((data_dir / ".env").exists())

    def test_get_data_dir_respects_madcoder_data_dir_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            custom = Path(tmp) / "custom_data"
            with patch.dict(os.environ, {"MADCODER_DATA_DIR": str(custom)}, clear=False):
                data_dir = cfg.get_data_dir()
                self.assertEqual(data_dir, custom.resolve())
                self.assertTrue(data_dir.is_dir())

    def test_updater_live_syncs_appimage_into_overlay_without_touching_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bundled = root / "squashfs_app"
            bundled.mkdir()
            old_sha = "1" * 40
            new_sha = "2" * 40
            (bundled / ".bundled_sha").write_text(old_sha, encoding="utf-8")
            (bundled / "gnome_assistant.py").write_text("# bundled v1\n", encoding="utf-8")
            overlay = root / "overlay_app"
            state_file = root / "cfg" / ".agent_updater.json"
            state_file.parent.mkdir(parents=True, exist_ok=True)

            upd = GitHubUpdater(base_dir=bundled, state_file=state_file)
            tar_bytes = _make_tar_gz({
                "gnome_assistant.py": b"# updated v2\n",
                "core/new_mod.py": b"READY = True\n",
                ".env": b"SHOULD_NOT_COPY\n",
            })

            def fake_urlopen(req, timeout=10):
                url = getattr(req, "full_url", str(req))
                if "info/refs" in url:
                    return _FakeHTTPResp(f"003d{new_sha} refs/heads/main\n".encode("utf-8"))
                if "archive/refs/heads" in url:
                    return _FakeHTTPResp(tar_bytes)
                raise AssertionError(f"Unexpected URL: {url}")

            env_patch = {
                "APPIMAGE": "/tmp/MadCoderAgent-x86_64.AppImage",
                "APPDIR": str(root / "mount"),
                "MADCODER_BUNDLED_HOME": str(bundled),
                "MADCODER_OVERLAY_HOME": str(overlay),
            }
            with patch.dict(os.environ, env_patch, clear=False), \
                 patch.object(upd, "is_appimage", return_value=True), \
                 patch("core.updater.urllib.request.urlopen", side_effect=fake_urlopen):
                chk = upd.check_for_updates(timeout=2.0)
                self.assertTrue(chk["ok"])
                self.assertTrue(chk["update_available"])
                self.assertEqual(chk["mode"], "appimage-overlay")
                self.assertEqual(chk["local_sha"], old_sha)
                self.assertEqual(chk["remote_sha"], new_sha)

                res = upd.check_and_apply_update(quick=True, sync_deps=False, force=True)
                self.assertTrue(res["ok"])
                self.assertTrue(res["updated"])
                self.assertEqual(res["mode"], "appimage-overlay")

                # Read-only bundled directory stays untouched; overlay receives new code
                self.assertEqual((bundled / "gnome_assistant.py").read_text(encoding="utf-8"), "# bundled v1\n")
                self.assertEqual((overlay / "gnome_assistant.py").read_text(encoding="utf-8"), "# updated v2\n")
                self.assertTrue((overlay / "core" / "new_mod.py").exists())
                self.assertFalse((overlay / ".env").exists())
                self.assertEqual((overlay / ".installed_sha").read_text(encoding="utf-8"), new_sha)
                self.assertEqual((overlay / ".base_bundled_sha").read_text(encoding="utf-8"), old_sha)
                self.assertEqual(upd.get_local_sha(), new_sha)

                # Subsequent check sees it is now up to date
                chk2 = upd.check_for_updates(timeout=2.0)
                self.assertFalse(chk2["update_available"])

    def test_packaging_files_and_desktop_entry_valid(self):
        root = cfg.BASE_DIR
        self.assertTrue((root / "build_appimage.sh").is_file())
        self.assertTrue((root / "packaging" / "appimage" / "AppRun").is_file())
        desktop = root / "packaging" / "appimage" / "io.github.antigravity.SystemChatAgent.desktop"
        self.assertTrue(desktop.is_file())
        metainfo = root / "packaging" / "appimage" / "io.github.antigravity.SystemChatAgent.metainfo.xml"
        self.assertTrue(metainfo.is_file())

        proc = subprocess.run(["desktop-file-validate", str(desktop)], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)


if __name__ == "__main__":
    unittest.main()
