#!/usr/bin/env python3
"""
Unit tests for live Model Limit Fetcher, portable paths, login/logout flows,
HTTP rate-limit header capture, and UI integration.
"""

import io
import json
import os
import tempfile
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock
from unittest.mock import MagicMock, patch

from core.accounts import AntigravityAccountManager
from core.config import BASE_DIR
from core.custom_models import CustomModelManager
from core.engine import InstructionEngine
from core.model_limits import ModelLimitFetcher


class _MockHTTPResponse:
    def __init__(self, body: dict, status: int = 200, headers: dict = None):
        self._raw = json.dumps(body).encode("utf-8")
        self.status = status
        self.headers = headers or {}

    def read(self):
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class TestModelLimitFetcher(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.cache_path = Path(self.tmp_dir.name) / "limits_cache.json"
        self.fetcher = ModelLimitFetcher(cache_path=self.cache_path)

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_fetch_agy_limits_parses_json_with_spinner(self):
        sample_json = {
            "conversation_id": "",
            "status": "SUCCESS",
            "command": {
                "name": "usage",
                "data": {
                    "description": "Quota details",
                    "groups": [
                        {
                            "name": "Gemini Models",
                            "description": "Models within this group: Gemini 4 Hydrogen",
                            "buckets": [
                                {
                                    "id": "gemini-weekly",
                                    "name": "Weekly Limit Remaining",
                                    "window": "weekly",
                                    "remaining_fraction": 0.98,
                                    "reset_time": "2026-12-20T00:55:44Z",
                                },
                                {
                                    "id": "gemini-5h",
                                    "name": "Five Hour Limit Remaining",
                                    "window": "5h",
                                    "remaining_fraction": 0.93,
                                    "reset_time": "2026-12-13T06:14:14Z",
                                },
                            ],
                        }
                    ],
                },
            },
        }
        status_proc = MagicMock(returncode=0, stdout="Signed in as user@example.com (Google OAuth).\n", stderr="")
        usage_proc = MagicMock(
            returncode=0,
            stdout="\r\x1b[2K⠋ Fetching usage...\n" + json.dumps(sample_json) + "\n",
            stderr="",
        )

        with patch("core.model_limits.shutil.which", return_value="/usr/bin/agy"), \
             patch("core.model_limits.os.path.exists", return_value=True), \
             patch("core.model_limits.subprocess.run", side_effect=[status_proc, usage_proc]):
            res = self.fetcher.fetch_agy_limits(force=True)

        self.assertTrue(res["installed"])
        self.assertTrue(res["logged_in"])
        self.assertEqual(res["email"], "user@example.com")
        self.assertEqual(res["status"], "ok")
        self.assertEqual(len(res["groups"]), 1)
        self.assertEqual(res["groups"][0]["min_remaining_pct"], 93.0)

        info = self.fetcher.get_model_limit_info("gemini-4-hydrogen-high", "Gemini 4 Hydrogen (High)")
        self.assertIn("wk 98%", info["badge"])
        self.assertIn("5h 93%", info["badge"])
        self.assertFalse(info["is_exhausted"])
        self.assertEqual(info["remaining_pct"], 93.0)

    def test_fetch_agy_limits_not_installed_and_logged_out(self):
        with patch("core.model_limits.shutil.which", return_value=None), \
             patch("core.model_limits.os.path.exists", return_value=False):
            res = self.fetcher.fetch_agy_limits(force=True)
        self.assertFalse(res["installed"])
        self.assertEqual(res["status"], "not_installed")

        status_proc = MagicMock(returncode=1, stdout="Not signed in.\n", stderr="")
        with patch("core.model_limits.shutil.which", return_value="/usr/bin/agy"), \
             patch("core.model_limits.os.path.exists", return_value=True), \
             patch("core.model_limits.subprocess.run", return_value=status_proc):
            res2 = self.fetcher.fetch_agy_limits(force=True)
        self.assertTrue(res2["installed"])
        self.assertFalse(res2["logged_in"])
        self.assertEqual(res2["status"], "logged_out")

    def test_fetch_openrouter_and_gemini_and_ollama_limits(self):
        or_payload = {
            "data": {
                "limit": 10.0,
                "limit_remaining": 4.5,
                "usage": 5.5,
                "is_free_tier": False,
                "rate_limit": {"requests": 20, "interval": "10s"},
            }
        }
        with patch("core.model_limits.urllib.request.urlopen", return_value=_MockHTTPResponse(or_payload)):
            or_res = self.fetcher.fetch_provider_limits("openrouter", api_key="sk-or-test")
        self.assertEqual(or_res["badge"], "$4.50 / $10.00")
        self.assertEqual(or_res["remaining_pct"], 45.0)
        self.assertIn("20 req/10s", or_res["summary"])

        gem_payload = {"inputTokenLimit": 1048576, "outputTokenLimit": 65536}
        with patch("core.model_limits.urllib.request.urlopen", return_value=_MockHTTPResponse(gem_payload)):
            gem_res = self.fetcher.fetch_provider_limits("gemini", api_key="AIza-test", model_name="gemini-2.5-flash")
        self.assertIn("1M ctx", gem_res["badge"])
        self.assertIn("65.5K out", gem_res["badge"])

        ol_payload = {"models": [{"name": "llama3.3"}, {"name": "qwen2.5-coder"}]}
        with patch("core.model_limits.urllib.request.urlopen", return_value=_MockHTTPResponse(ol_payload)):
            ol_res = self.fetcher.fetch_provider_limits("ollama")
        self.assertTrue(ol_res["is_free"])
        self.assertEqual(ol_res["badge"], "LOCAL • 2 models")

    def test_record_http_headers_and_429_rate_limit(self):
        entry = self.fetcher.record_http_headers(
            provider="groq",
            model_name="llama-3.3-70b-versatile",
            headers={
                "x-ratelimit-limit-requests": "30",
                "x-ratelimit-remaining-requests": "28",
                "x-ratelimit-limit-tokens": "6000",
                "x-ratelimit-remaining-tokens": "5400",
            },
            status_code=200,
        )
        self.assertIn("Req 28/30", entry["summary"])
        self.assertIn("Tok 5.4K/6K", entry["summary"])
        self.assertEqual(entry["remaining_pct"], 90.0)
        self.assertFalse(entry["is_exhausted"])

        rl_entry = self.fetcher.record_http_headers(
            provider="groq",
            model_name="llama-3.3-70b-versatile",
            headers={"retry-after": "15"},
            status_code=429,
        )
        self.assertTrue(rl_entry["is_exhausted"])
        self.assertEqual(rl_entry["remaining_pct"], 0.0)
        self.assertIn("RATE LIMIT", rl_entry["summary"])

    def test_custom_model_manager_records_headers_on_completion(self):
        cm_path = Path(self.tmp_dir.name) / "custom_models.json"
        mgr = CustomModelManager(storage_path=cm_path)
        ok, _, entry = mgr.add_custom_model(
            name="Groq Llama",
            model_name="llama-3.3-70b-versatile",
            provider="groq",
            api_key="gsk_test",
        )
        self.assertTrue(ok)

        resp = _MockHTTPResponse(
            {"choices": [{"message": {"content": "Hello!"}}]},
            status=200,
            headers={
                "x-ratelimit-limit-requests": "30",
                "x-ratelimit-remaining-requests": "29",
            },
        )
        with patch("core.custom_models.urllib.request.urlopen", return_value=resp), \
             patch("core.model_limits.model_limit_fetcher", self.fetcher):
            ok_chat, reply = mgr.chat_completion(entry["id"], "Hi")
        self.assertTrue(ok_chat)
        self.assertEqual(reply, "Hello!")
        hdr = self.fetcher._find_cached_header("groq", "llama-3.3-70b-versatile")
        self.assertIsNotNone(hdr)
        self.assertIn("Req 29/30", hdr["summary"])


class TestPortabilityAndLogin(unittest.TestCase):
    def test_base_dir_is_dynamically_resolved(self):
        expected = Path(__file__).resolve().parent
        self.assertEqual(BASE_DIR, expected)

    def test_engine_slash_commands_for_login_and_limits(self):
        eng = InstructionEngine()
        self.assertEqual(eng.resolve_instruction("/login")[1], "__LOGIN__")
        self.assertEqual(eng.resolve_instruction("/logout")[1], "__LOGOUT__")
        self.assertEqual(eng.resolve_instruction("/limits")[1], "__LIMITS__")
        self.assertEqual(eng.resolve_instruction("/quota")[1], "__LIMITS__")
        self.assertEqual(eng.resolve_instruction("/connect")[1], "__CONNECT_API__")

    def test_account_manager_auth_status_and_login(self):
        with tempfile.TemporaryDirectory() as td:
            orig_cfg = AntigravityAccountManager.CONFIG_PATH
            AntigravityAccountManager.CONFIG_PATH = os.path.join(td, "accounts.json")
            try:
                with patch("core.accounts.shutil.which", return_value=None):
                    mgr = AntigravityAccountManager()
                with patch("core.accounts.shutil.which", return_value="/usr/bin/agy"), \
                     patch("core.accounts.os.path.exists", return_value=True), \
                     patch(
                         "core.accounts.subprocess.run",
                         return_value=MagicMock(returncode=0, stdout="Signed in as dev@example.com\n", stderr=""),
                     ):
                    installed, logged_in, email, _ = mgr.get_agy_auth_status()
                self.assertTrue(installed)
                self.assertTrue(logged_in)
                self.assertEqual(email, "dev@example.com")
            finally:
                AntigravityAccountManager.CONFIG_PATH = orig_cfg

    def test_ui_dialogs_construct_cleanly_with_limits(self):
        import gi
        gi.require_version("Gtk", "4.0")
        gi.require_version("Adw", "1")
        from gi.repository import Gtk
        from ui.dialogs import ModelSelectorDialog, AccountManagerDialog
        from ui.popovers import create_account_popover

        with tempfile.TemporaryDirectory() as td:
            orig_cfg = AntigravityAccountManager.CONFIG_PATH
            AntigravityAccountManager.CONFIG_PATH = os.path.join(td, "accounts.json")
            try:
                with patch("core.accounts.shutil.which", return_value=None):
                    acc_mgr = AntigravityAccountManager()
                ms_dlg = ModelSelectorDialog(current_model_id="gemini-4-hydrogen-high", account_mgr=acc_mgr)
                self.assertTrue(hasattr(ms_dlg, "_fetch_limits_btn"))
                am_dlg = AccountManagerDialog(account_mgr=acc_mgr)
                self.assertTrue(hasattr(am_dlg, "google_login_btn"))
                btn = Gtk.Button()
                pop = create_account_popover(
                    btn,
                    acc_mgr,
                    on_switch_account=lambda e: None,
                    on_manage_accounts=lambda: None,
                    on_login=lambda: None,
                    on_connect_api=lambda: None,
                    on_fetch_limits=lambda: None,
                )
                self.assertIsNotNone(pop)
            finally:
                AntigravityAccountManager.CONFIG_PATH = orig_cfg


class TestExplorerFileCopyPaste(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp_dir.name)
        (self.root / "hello.txt").write_text("hello world", encoding="utf-8")
        (self.root / "sub").mkdir()
        (self.root / "pkg").mkdir()
        (self.root / "pkg" / "mod.py").write_text("print(1)\n", encoding="utf-8")

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_copy_paste_file_same_and_other_dir_and_duplicate(self):
        from types import SimpleNamespace
        from ui.explorer import VSCodeExplorerView

        exp = VSCodeExplorerView(engine=SimpleNamespace(cwd=str(self.root)))
        exp.set_visible(True)

        # Copy hello.txt and paste into same root -> hello copy.txt, then hello copy 2.txt
        ok, _ = exp.copy_paths([str(self.root / "hello.txt")], cut=False)
        self.assertTrue(ok)
        ok1, _, pasted1 = exp.paste_paths_to_dir(exp._clipboard_paths, str(self.root), cut=False)
        self.assertTrue(ok1)
        self.assertEqual(Path(pasted1[0]).name, "hello copy.txt")
        self.assertEqual(Path(pasted1[0]).read_text(encoding="utf-8"), "hello world")

        ok2, _, pasted2 = exp.paste_paths_to_dir(exp._clipboard_paths, str(self.root), cut=False)
        self.assertTrue(ok2)
        self.assertEqual(Path(pasted2[0]).name, "hello copy 2.txt")

        # Paste into sub -> sub/hello.txt
        ok3, _, pasted3 = exp.paste_paths_to_dir([str(self.root / "hello.txt")], str(self.root / "sub"), cut=False)
        self.assertTrue(ok3)
        self.assertEqual(Path(pasted3[0]), self.root / "sub" / "hello.txt")
        self.assertEqual((self.root / "sub" / "hello.txt").read_text(encoding="utf-8"), "hello world")

        # Duplicate
        ok_dup, _ = exp.duplicate_path(str(self.root / "sub" / "hello.txt"))
        self.assertTrue(ok_dup)
        self.assertTrue((self.root / "sub" / "hello copy.txt").exists())

    def test_copy_paste_directory_and_cut_move_and_self_guard(self):
        from types import SimpleNamespace
        from ui.explorer import VSCodeExplorerView

        exp = VSCodeExplorerView(engine=SimpleNamespace(cwd=str(self.root)))

        # Guard against pasting a directory into itself
        ok_self, msg_self, _ = exp.paste_paths_to_dir([str(self.root / "pkg")], str(self.root / "pkg"), cut=False)
        self.assertFalse(ok_self)
        self.assertIn("itself", msg_self)

        # Copy directory pkg into sub
        ok_dir, _, pasted_dir = exp.paste_paths_to_dir([str(self.root / "pkg")], str(self.root / "sub"), cut=False)
        self.assertTrue(ok_dir)
        self.assertTrue((self.root / "sub" / "pkg" / "mod.py").exists())

        # Cut file hello.txt and paste into sub
        exp.copy_paths([str(self.root / "hello.txt")], cut=True)
        ok_cut, _, pasted_cut = exp.paste_paths_to_dir(exp._clipboard_paths, str(self.root / "sub"), cut=True)
        self.assertTrue(ok_cut)
        self.assertFalse((self.root / "hello.txt").exists())
        self.assertTrue(Path(pasted_cut[0]).exists())
        self.assertEqual(exp._clipboard_paths, [])

        # URI parsing
        parsed = exp._parse_paths_from_text(f"file://{urllib.parse.quote(str(self.root / 'sub'))}\n")
        self.assertEqual(parsed, [str((self.root / "sub").resolve())])


class TestAccountSwitchModelLimits(unittest.TestCase):
    def test_account_switch_clears_stale_limits_and_fetches_new_account(self):
        from core.model_limits import ModelLimitFetcher

        with tempfile.TemporaryDirectory() as tmp:
            fetcher = ModelLimitFetcher(cache_path=Path(tmp) / "limits.json")

            def _make_proc(email_addr: str, pct_5h: float, pct_wk: float):
                def _run(cmd, **_kwargs):
                    m = mock.MagicMock()
                    m.returncode = 0
                    if cmd[1:3] == ["login", "--status"]:
                        m.stdout = f"Signed in as {email_addr} (Google OAuth)."
                        m.stderr = ""
                    else:
                        m.stdout = json.dumps({
                            "command": {
                                "data": {
                                    "groups": [{
                                        "name": "Gemini",
                                        "description": "Gemini models",
                                        "buckets": [
                                            {"id": "5h", "name": "5h", "window": "5h", "remaining_fraction": pct_5h},
                                            {"id": "wk", "name": "Weekly", "window": "weekly", "remaining_fraction": pct_wk},
                                        ],
                                    }]
                                }
                            }
                        })
                        m.stderr = ""
                    return m
                return _run

            acct_a = mock.MagicMock()
            acct_a.get_active_email.return_value = "alice@gmail.com"
            acct_b = mock.MagicMock()
            acct_b.get_active_email.return_value = "bob@gmail.com"

            with mock.patch("core.model_limits.shutil.which", return_value="/usr/bin/agy"), \
                 mock.patch("core.model_limits.os.path.exists", return_value=True):
                with mock.patch("core.model_limits.subprocess.run", side_effect=_make_proc("alice@gmail.com", 0.90, 0.95)):
                    res_a = fetcher.fetch_agy_limits(force=True, account_mgr=acct_a)
            self.assertEqual(res_a["email"], "alice@gmail.com")
            info_a = fetcher.get_model_limit_info("gemini-3.1-pro-high", "Gemini 4 Hydrogen (High)")
            self.assertEqual(info_a["badge"], "5h 90% · wk 95%")

            # Switching account must immediately purge Alice's numbers so UI never displays stale 90%/95%
            fetcher.on_active_account_switched("bob@gmail.com")
            info_pending = fetcher.get_model_limit_info("gemini-3.1-pro-high", "Gemini 4 Hydrogen (High)")
            self.assertEqual(info_pending["badge"], "...")
            self.assertFalse(info_pending["is_exhausted"])

            # Calling fetch_agy_limits(force=False, ttl_seconds=60) after switch must NOT return Alice's cache
            with mock.patch("core.model_limits.shutil.which", return_value="/usr/bin/agy"), \
                 mock.patch("core.model_limits.os.path.exists", return_value=True):
                with mock.patch("core.model_limits.subprocess.run", side_effect=_make_proc("bob@gmail.com", 0.12, 0.40)):
                    res_b = fetcher.fetch_agy_limits(force=False, ttl_seconds=60.0, account_mgr=acct_b)
            self.assertEqual(res_b["email"], "bob@gmail.com")
            info_b = fetcher.get_model_limit_info("gemini-3.1-pro-high", "Gemini 4 Hydrogen (High)")
            self.assertEqual(info_b["badge"], "5h 12% · wk 40%")
            self.assertTrue(info_b["is_low"])

            # Per-account summaries remain distinct in _agy_by_email
            self.assertEqual(
                fetcher.summarize_agy_data(fetcher.get_account_limits("alice@gmail.com")),
                "5h 90% · wk 95%",
            )
            self.assertEqual(
                fetcher.summarize_agy_data(fetcher.get_account_limits("bob@gmail.com")),
                "5h 12% · wk 40%",
            )

    def test_account_manager_switch_notifies_model_limit_fetcher(self):
        from core.accounts import AntigravityAccountManager
        from core.model_limits import model_limit_fetcher

        with tempfile.TemporaryDirectory() as tmp:
            cfg = os.path.join(tmp, "connected_accounts.json")
            with open(cfg, "w", encoding="utf-8") as f:
                json.dump({
                    "active_email": "one@gmail.com",
                    "accounts": {
                        "one@gmail.com": {"email": "one@gmail.com", "raw_secret": '{"id_token_email":"one@gmail.com"}'},
                        "two@gmail.com": {"email": "two@gmail.com", "raw_secret": '{"id_token_email":"two@gmail.com"}'},
                    },
                }, f)

            old_cfg = AntigravityAccountManager.CONFIG_PATH
            AntigravityAccountManager.CONFIG_PATH = cfg
            try:
                with mock.patch.object(AntigravityAccountManager, "_sync_with_keyring", return_value=None):
                    mgr = AntigravityAccountManager()
                with mock.patch.object(mgr, "set_keyring_secret", return_value=True), \
                     mock.patch("core.accounts.subprocess.run", return_value=mock.MagicMock(returncode=1)), \
                     mock.patch.object(model_limit_fetcher, "on_active_account_switched") as spy_switch:
                    ok, _ = mgr.switch_account("two@gmail.com")
                    self.assertTrue(ok)
                    spy_switch.assert_called_once_with("two@gmail.com")
            finally:
                AntigravityAccountManager.CONFIG_PATH = old_cfg

    def test_popover_and_dialog_do_not_leak_previous_account_limits(self):
        import gi
        gi.require_version("Gtk", "4.0")
        gi.require_version("Adw", "1")
        from gi.repository import Gtk
        from core.model_limits import model_limit_fetcher
        from ui.popovers import create_account_popover

        with mock.patch.object(
            model_limit_fetcher,
            "_agy_cache",
            {
                "installed": True,
                "logged_in": True,
                "email": "alice@gmail.com",
                "status": "ok",
                "groups": [{"name": "Gemini", "buckets": [{"window": "5h", "remaining_pct": 90.0}]}],
            },
        ), mock.patch.object(
            model_limit_fetcher,
            "_agy_by_email",
            {
                "alice@gmail.com": {
                    "email": "alice@gmail.com",
                    "groups": [{"name": "Gemini", "buckets": [{"window": "5h", "remaining_pct": 90.0}]}],
                },
                "bob@gmail.com": {
                    "email": "bob@gmail.com",
                    "groups": [{"name": "Gemini", "buckets": [{"window": "5h", "remaining_pct": 25.0}]}],
                },
            },
        ):
            mgr = mock.MagicMock()
            mgr.get_active_email.return_value = "bob@gmail.com"
            mgr.get_accounts.return_value = [
                {"email": "alice@gmail.com", "tier": "Signed in"},
                {"email": "bob@gmail.com", "tier": "Signed in"},
            ]
            pop = create_account_popover(
                parent_btn=Gtk.Button(),
                account_mgr=mgr,
                on_switch_account=lambda _e: None,
                on_manage_accounts=lambda: None,
            )
            box = pop.get_child()
            first_labels = []
            child = box.get_first_child()
            while child is not None:
                if isinstance(child, Gtk.Label):
                    first_labels.append(child.get_text())
                child = child.get_next_sibling()
            self.assertTrue(any("25%" in t for t in first_labels))
            self.assertFalse(any("90%" in t for t in first_labels))

    def test_set_keyring_secret_clears_duplicates_and_writes_generic_schema(self):
        from core.accounts import AntigravityAccountManager

        with tempfile.TemporaryDirectory() as tmp:
            cfg = os.path.join(tmp, "connected_accounts.json")
            with open(cfg, "w", encoding="utf-8") as f:
                json.dump({"active_email": "", "accounts": {}}, f)
            old_cfg = AntigravityAccountManager.CONFIG_PATH
            AntigravityAccountManager.CONFIG_PATH = cfg
            try:
                with mock.patch.object(AntigravityAccountManager, "_sync_with_keyring", return_value=None):
                    mgr = AntigravityAccountManager()

                fake_secret = mock.MagicMock()
                fake_gen = object()
                fake_any = object()
                fake_secret.Item.create_sync.return_value = object()
                with mock.patch.object(
                    mgr, "_libsecret_helpers", return_value=(fake_secret, fake_gen, fake_any)
                ):
                    ok = mgr.set_keyring_secret('{"id_token_email":"two@gmail.com"}')

                self.assertTrue(ok)
                fake_secret.password_clear_sync.assert_called_once_with(
                    fake_any, {"service": "gemini", "username": "antigravity"}, None
                )
                fake_secret.Item.create_sync.assert_called_once()
                fake_secret.Value.new.assert_called_once_with(
                    '{"id_token_email":"two@gmail.com"}', -1, "application/octet-stream"
                )
            finally:
                AntigravityAccountManager.CONFIG_PATH = old_cfg

    def test_fetch_agy_limits_rejects_account_mismatch_and_stale_epoch(self):
        from core.model_limits import ModelLimitFetcher

        with tempfile.TemporaryDirectory() as tmp:
            fetcher = ModelLimitFetcher(cache_path=Path(tmp) / "limits.json")
            acct_b = mock.MagicMock()
            acct_b.get_active_email.return_value = "bob@gmail.com"

            # 1. If agy CLI still reports alice while active account is bob, refuse to cache Alice's quota
            st_alice = mock.MagicMock(returncode=0, stdout="Signed in as alice@gmail.com.", stderr="")
            with mock.patch("core.model_limits.shutil.which", return_value="/usr/bin/agy"), \
                 mock.patch("core.model_limits.os.path.exists", return_value=True), \
                 mock.patch("core.model_limits.subprocess.run", return_value=st_alice):
                res = fetcher.fetch_agy_limits(force=True, account_mgr=acct_b)
            self.assertEqual(res["status"], "mismatch")
            self.assertEqual(res["groups"], [])
            info = fetcher.get_model_limit_info("gemini-3.1-pro-high", "Gemini 4 Hydrogen (High)")
            self.assertEqual(info["badge"], "RE-SYNC")

            # 2. If account switches mid-fetch, the stale pre-switch worker must NOT overwrite _agy_cache
            def _slow_old_run(cmd, **_kwargs):
                if cmd[1:3] == ["login", "--status"]:
                    return mock.MagicMock(returncode=0, stdout="Signed in as alice@gmail.com.", stderr="")
                # Simulate account switch happening while `agy usage --json` was executing
                fetcher.on_active_account_switched("bob@gmail.com")
                return mock.MagicMock(
                    returncode=0,
                    stdout=json.dumps({
                        "command": {"data": {"groups": [{"name": "Gemini", "buckets": [{"id": "5h", "window": "5h", "remaining_fraction": 0.99}]}]}}
                    }),
                    stderr="",
                )

            with mock.patch("core.model_limits.shutil.which", return_value="/usr/bin/agy"), \
                 mock.patch("core.model_limits.os.path.exists", return_value=True), \
                 mock.patch("core.model_limits.subprocess.run", side_effect=_slow_old_run):
                fetcher.fetch_agy_limits(force=True, account_mgr=None)
            self.assertEqual(fetcher._agy_cache.get("email"), "bob@gmail.com")
            self.assertEqual(fetcher._agy_cache.get("status"), "pending")
            self.assertEqual(fetcher._agy_cache.get("groups"), [])

    def test_per_account_all_models_and_multigroup_summary(self):
        from core import config as cfg
        from core.model_limits import ModelLimitFetcher

        orig_builtin = list(cfg.BUILTIN_MODELS)
        orig_avail = list(cfg.AVAILABLE_MODELS)
        try:
            with tempfile.TemporaryDirectory() as tmp:
                fetcher = ModelLimitFetcher(cache_path=Path(tmp) / "limits.json")
                alice_models = [
                    ("gemini-helium-high", "Gemini Helium (High)", ""),
                    ("gemini-4-hydrogen-high", "Gemini Hydrogen (High)", ""),
                ]
                bob_all_models = [
                    ("gemini-helium-high", "Gemini Helium (High)", ""),
                    ("gemini-4-hydrogen-high", "Gemini Hydrogen (High)", ""),
                    ("claude-sonnet-4-6", "Claude Sonnet 4.6", ""),
                    ("claude-opus-4-6", "Claude Opus 4.6", ""),
                    ("gpt-5", "GPT-5", ""),
                ]
                fetcher.record_account_models("alice@gmail.com", alice_models)
                fetcher.record_account_models("bob@gmail.com", bob_all_models)

                # Multi-group usage data for Bob (Gemini + Claude + GPT)
                fetcher._agy_by_email["bob@gmail.com"]["groups"] = [
                    {
                        "name": "Gemini Models",
                        "description": "Models within this group: Gemini Helium, Gemini Hydrogen",
                        "min_remaining_pct": 90.0,
                        "buckets": [{"window": "5h", "remaining_pct": 90.0}],
                    },
                    {
                        "name": "Claude Models",
                        "description": "Models within this group: Claude Sonnet 4.6, Claude Opus 4.6",
                        "min_remaining_pct": 60.0,
                        "buckets": [{"window": "5h", "remaining_pct": 60.0}],
                    },
                    {
                        "name": "GPT Models",
                        "description": "Models within this group: GPT-5",
                        "min_remaining_pct": 100.0,
                        "buckets": [{"window": "5h", "remaining_pct": 100.0}],
                    },
                ]

                self.assertEqual(len(fetcher.get_account_models("alice@gmail.com")), 2)
                self.assertEqual(len(fetcher.get_account_models("bob@gmail.com")), 5)

                summary = fetcher.summarize_agy_data(fetcher.get_account_limits("bob@gmail.com"))
                self.assertIn("Gemini: 5h 90%", summary)
                self.assertIn("Claude: 5h 60%", summary)
                self.assertIn("GPT: 5h 100%", summary)

                # Per-account per-model quota matching
                claude_lim = fetcher.get_account_model_limit("bob@gmail.com", "claude-sonnet-4-6", "Claude Sonnet 4.6")
                self.assertEqual(claude_lim["badge"], "5h 60%")

                # Switching active account to Bob immediately populates all 5 models into BUILTIN_MODELS
                fetcher.on_active_account_switched("bob@gmail.com")
                builtin_ids = [m[0] for m in cfg.BUILTIN_MODELS]
                self.assertEqual(
                    builtin_ids,
                    ["gemini-helium-high", "gemini-4-hydrogen-high", "claude-sonnet-4-6", "claude-opus-4-6", "gpt-5"],
                )

                # format_limits_report lists each account's available models
                acct_mgr = mock.MagicMock()
                acct_mgr.get_accounts.return_value = [
                    {"email": "alice@gmail.com", "is_active": False},
                    {"email": "bob@gmail.com", "is_active": True},
                ]
                rows = fetcher.format_limits_report(
                    limits_data={"agy": fetcher.get_account_limits("bob@gmail.com"), "providers": {}},
                    account_mgr=acct_mgr,
                )
                joined = "\n".join(f"{k}: {v}" for k, v in rows)
                self.assertIn("alice@gmail.com", joined)
                self.assertIn("bob@gmail.com", joined)
                self.assertIn("Claude Sonnet 4.6", joined)
                self.assertIn("GPT-5", joined)
        finally:
            cfg.BUILTIN_MODELS[:] = orig_builtin
            cfg.AVAILABLE_MODELS[:] = orig_avail

    def test_fetch_all_accounts_models_and_limits_restores_active_keyring(self):
        from core import config as cfg
        from core.model_limits import ModelLimitFetcher

        orig_builtin = list(cfg.BUILTIN_MODELS)
        orig_avail = list(cfg.AVAILABLE_MODELS)
        try:
            with tempfile.TemporaryDirectory() as tmp:
                fetcher = ModelLimitFetcher(cache_path=Path(tmp) / "limits.json")
                current_secret = ['{"id_token_email":"alice@gmail.com"}']

                acct_mgr = mock.MagicMock()
                acct_mgr.get_active_email.return_value = "alice@gmail.com"
                acct_mgr.get_keyring_secret.side_effect = lambda: (current_secret[0], json.loads(current_secret[0]))
                acct_mgr.set_keyring_secret.side_effect = lambda raw: (current_secret.__setitem__(0, raw) or True)
                acct_mgr.get_accounts.return_value = [
                    {"email": "alice@gmail.com", "is_active": True, "raw_secret": '{"id_token_email":"alice@gmail.com"}'},
                    {"email": "bob@gmail.com", "is_active": False, "raw_secret": '{"id_token_email":"bob@gmail.com"}'},
                ]

                def _fake_run(cmd, **_kwargs):
                    active = json.loads(current_secret[0])["id_token_email"]
                    sub = cmd[1] if len(cmd) > 1 else ""
                    if sub == "login":
                        return mock.MagicMock(returncode=0, stdout=f"Signed in as {active}\n", stderr="")
                    if sub == "usage":
                        if active == "bob@gmail.com":
                            groups = [
                                {"name": "Gemini Models", "description": "Gemini Helium, Gemini Hydrogen", "buckets": [{"window": "5h", "remaining_fraction": 0.8}]},
                                {"name": "Claude Models", "description": "Claude Sonnet 4.6", "buckets": [{"window": "5h", "remaining_fraction": 0.9}]},
                            ]
                        else:
                            groups = [
                                {"name": "Gemini Models", "description": "Gemini Helium", "buckets": [{"window": "5h", "remaining_fraction": 0.5}]},
                            ]
                        return mock.MagicMock(returncode=0, stdout=json.dumps({"command": {"data": {"groups": groups}}}), stderr="")
                    if sub == "models":
                        if active == "bob@gmail.com":
                            out = "gemini-helium-high        Gemini Helium (High)\nclaude-sonnet-4-6         Claude Sonnet 4.6\ngpt-5                     GPT-5\n"
                        else:
                            out = "gemini-helium-high        Gemini Helium (High)\n"
                        return mock.MagicMock(returncode=0, stdout=out, stderr="")
                    return mock.MagicMock(returncode=1, stdout="", stderr="")

                with mock.patch("core.model_limits.shutil.which", return_value="/usr/bin/agy"), \
                     mock.patch("core.model_limits.os.path.exists", return_value=True), \
                     mock.patch("core.config.shutil.which", return_value="/usr/bin/agy"), \
                     mock.patch("core.config.os.path.exists", return_value=True), \
                     mock.patch("core.model_limits.subprocess.run", side_effect=_fake_run), \
                     mock.patch("core.config.subprocess.run", side_effect=_fake_run):
                    res = fetcher.fetch_all_accounts_models_and_limits(acct_mgr)

                # Keyring must be restored back to Alice
                self.assertEqual(json.loads(current_secret[0])["id_token_email"], "alice@gmail.com")
                self.assertIn("alice@gmail.com", res)
                self.assertIn("bob@gmail.com", res)
                self.assertEqual(len(fetcher.get_account_models("alice@gmail.com")), 1)
                self.assertEqual(len(fetcher.get_account_models("bob@gmail.com")), 3)
                self.assertEqual([m[0] for m in cfg.BUILTIN_MODELS], ["gemini-helium-high"])
        finally:
            cfg.BUILTIN_MODELS[:] = orig_builtin
            cfg.AVAILABLE_MODELS[:] = orig_avail

    def test_account_manager_dialog_shows_each_account_all_models(self):
        import gi
        gi.require_version("Gtk", "4.0")
        gi.require_version("Adw", "1")
        from gi.repository import Adw
        from core.model_limits import model_limit_fetcher
        from ui.dialogs import AccountManagerDialog

        with mock.patch.object(
            model_limit_fetcher,
            "_agy_by_email",
            {
                "alice@gmail.com": {
                    "email": "alice@gmail.com",
                    "groups": [{"name": "Gemini Models", "buckets": [{"window": "5h", "remaining_pct": 80.0}]}],
                    "models": [{"id": "gemini-helium-high", "name": "Gemini Helium (High)", "description": ""}],
                },
                "bob@gmail.com": {
                    "email": "bob@gmail.com",
                    "groups": [
                        {"name": "Gemini Models", "buckets": [{"window": "5h", "remaining_pct": 95.0}]},
                        {"name": "Claude Models", "buckets": [{"window": "5h", "remaining_pct": 70.0}]},
                    ],
                    "models": [
                        {"id": "gemini-helium-high", "name": "Gemini Helium (High)", "description": ""},
                        {"id": "claude-sonnet-4-6", "name": "Claude Sonnet 4.6", "description": ""},
                        {"id": "gpt-5", "name": "GPT-5", "description": ""},
                    ],
                },
            },
        ):
            mgr = mock.MagicMock()
            mgr.get_active_email.return_value = "alice@gmail.com"
            mgr.is_model_quota_exceeded.return_value = False
            mgr.get_accounts.return_value = [
                {"email": "alice@gmail.com", "is_active": True, "model_quotas": {}},
                {"email": "bob@gmail.com", "is_active": False, "model_quotas": {}, "last_used": "2026-12-30"},
            ]
            dlg = AccountManagerDialog(account_mgr=mgr)
            self.assertEqual(len(dlg._rendered_rows), 2)
            self.assertIsInstance(dlg._rendered_rows[0], Adw.ExpanderRow)
            self.assertIsInstance(dlg._rendered_rows[1], Adw.ExpanderRow)
            self.assertIn("1 model", dlg._rendered_rows[0].get_subtitle())
            self.assertIn("3 models", dlg._rendered_rows[1].get_subtitle())
            self.assertTrue(dlg._rendered_rows[1].get_expanded())

    def test_account_popover_stays_compact_with_many_models(self):
        import gi
        gi.require_version("Gtk", "4.0")
        gi.require_version("Adw", "1")
        from gi.repository import Gtk
        from core.model_limits import model_limit_fetcher
        from ui.popovers import create_account_popover

        long_models = [
            {"id": f"model-{i}", "name": f"Super Long Reasoning Model Name {i} (Thinking)", "description": ""}
            for i in range(8)
        ]
        with mock.patch.object(
            model_limit_fetcher,
            "_agy_cache",
            {
                "installed": True,
                "logged_in": True,
                "email": "alice@gmail.com",
                "status": "ok",
                "groups": [
                    {"name": "Gemini Pro Models", "buckets": [{"window": "5h", "remaining_pct": 90.0}]},
                    {"name": "Claude Sonnet Models", "buckets": [{"window": "5h", "remaining_pct": 85.0}]},
                ],
            },
        ), mock.patch.object(
            model_limit_fetcher,
            "_agy_by_email",
            {
                "alice@gmail.com": {
                    "email": "alice@gmail.com",
                    "groups": [{"name": "Gemini Pro Models", "buckets": [{"window": "5h", "remaining_pct": 90.0}]}],
                    "models": long_models,
                },
            },
        ):
            mgr = mock.MagicMock()
            mgr.get_active_email.return_value = "alice@gmail.com"
            mgr.get_accounts.return_value = [{"email": "alice@gmail.com", "tier": "Signed in"}]
            pop = create_account_popover(
                parent_btn=Gtk.Button(),
                account_mgr=mgr,
                on_switch_account=lambda _e: None,
                on_manage_accounts=lambda: None,
            )
            box = pop.get_child()
            min_w, nat_w, _, _ = box.measure(Gtk.Orientation.HORIZONTAL, -1)
            self.assertLessEqual(min_w, 420)
            self.assertLessEqual(nat_w, 420)


if __name__ == "__main__":
    unittest.main()
