#!/usr/bin/env python3
"""
test_appimage.py - Tests for AppImage-safe runtime paths, updater mode, and packaging assets
"""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import core.config as cfg
from core.updater import GitHubUpdater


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

    def test_updater_skips_source_overwrite_in_appimage_mode(self):
        upd = GitHubUpdater(base_dir=cfg.BASE_DIR)
        with patch.dict(os.environ, {"APPIMAGE": "/tmp/MadCoderAgent-x86_64.AppImage"}, clear=False):
            self.assertTrue(upd.is_appimage())
            with patch("core.updater.urllib.request.urlopen", side_effect=OSError("offline")):
                res = upd.apply_update(timeout=2.0)
            self.assertTrue(res["ok"])
            self.assertFalse(res["updated"])
            self.assertEqual(res["mode"], "appimage")
            self.assertIn("AppImage", res["message"])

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
