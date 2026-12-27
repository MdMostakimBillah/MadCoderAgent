#!/usr/bin/env python3
"""Comprehensive test suite for Custom Models & AI API Integration."""

import io
import json
import os
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import MagicMock, patch

from core.custom_models import (
    CustomModelManager,
    SUPPORTED_PROVIDERS,
)
from core.config import AVAILABLE_MODELS, BUILTIN_MODELS


class TestCustomModelManager(unittest.TestCase):
    """Unit tests for CustomModelManager core operations."""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.storage_file = Path(self.temp_dir.name) / ".agent_custom_models.json"
        self.mgr = CustomModelManager(storage_path=self.storage_file)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_initial_state(self):
        self.assertTrue(self.storage_file.exists())
        self.assertEqual(self.mgr.get_custom_models(), [])
        self.assertFalse(self.mgr.is_custom_model("non-existent"))

    def test_add_and_get_model(self):
        ok, msg, entry = self.mgr.add_custom_model(
            name="DeepSeek V3 Live",
            model_name="deepseek-chat",
            provider="deepseek",
            api_key="sk-test-deepseek-123",
            api_base="https://api.deepseek.com/v1",
            description="DeepSeek V3 conversational model",
        )
        self.assertTrue(ok)
        self.assertIn("custom-deepseek-deepseek-chat", entry["id"])
        self.assertEqual(entry["name"], "DeepSeek V3 Live")
        self.assertEqual(entry["model_name"], "deepseek-chat")
        self.assertEqual(entry["provider"], "deepseek")
        self.assertEqual(entry["api_key"], "sk-test-deepseek-123")

        # Verify retrieval
        m = self.mgr.get_model(entry["id"])
        self.assertIsNotNone(m)
        self.assertEqual(m["name"], "DeepSeek V3 Live")
        self.assertTrue(self.mgr.is_custom_model(entry["id"]))

    def test_add_model_validation(self):
        # Empty model name should fail
        ok, msg, entry = self.mgr.add_custom_model(
            name="Invalid",
            model_name="   ",
            provider="openai",
            api_key="sk-123",
        )
        self.assertFalse(ok)
        self.assertIn("cannot be empty", msg)

    def test_remove_model(self):
        ok, _, entry = self.mgr.add_custom_model(
            name="Temp Model",
            model_name="temp-1",
            provider="custom",
            api_key="sk-temp",
        )
        model_id = entry["id"]
        self.assertTrue(self.mgr.is_custom_model(model_id))

        removed = self.mgr.remove_custom_model(model_id)
        self.assertTrue(removed)
        self.assertFalse(self.mgr.is_custom_model(model_id))
        self.assertEqual(len(self.mgr.get_custom_models()), 0)

        # Removing non-existent returns False
        self.assertFalse(self.mgr.remove_custom_model("non-existent-id"))

    def test_environment_variable_injection(self):
        providers_to_test = {
            "openai": ("OPENAI_API_KEY", "OPENAI_BASE_URL"),
            "deepseek": ("DEEPSEEK_API_KEY", "OPENAI_BASE_URL"),
            "anthropic": ("ANTHROPIC_API_KEY", "OPENAI_BASE_URL"),
            "gemini": ("GEMINI_API_KEY", "OPENAI_BASE_URL"),
            "openrouter": ("OPENROUTER_API_KEY", "OPENAI_BASE_URL"),
            "groq": ("GROQ_API_KEY", "OPENAI_BASE_URL"),
            "mistral": ("MISTRAL_API_KEY", "OPENAI_BASE_URL"),
            "opencode": ("OPENCODE_API_KEY", "OPENAI_BASE_URL"),
            "ollama": ("OPENAI_API_KEY", "OLLAMA_HOST"),
        }

        for prov, (expected_key_env, expected_base_env) in providers_to_test.items():
            ok, _, entry = self.mgr.add_custom_model(
                name=f"Test {prov}",
                model_name=f"{prov}-model",
                provider=prov,
                api_key=f"key-{prov}",
                api_base=f"https://api.{prov}.com",
            )
            env = self.mgr.get_env(entry["id"])
            self.assertEqual(env.get(expected_key_env), f"key-{prov}")
            self.assertEqual(env.get(expected_base_env), f"https://api.{prov}.com")
            self.assertEqual(env.get("CUSTOM_MODEL_API_KEY"), f"key-{prov}")

    def test_sync_to_available_models(self):
        self.mgr.add_custom_model(
            name="Custom Synced Model",
            model_name="synced-v1",
            provider="custom",
            api_key="dummy",
        )
        self.mgr.sync_to_available_models()
        model_ids = [m[0] for m in AVAILABLE_MODELS]
        self.assertIn("custom-custom-synced-v1", model_ids)

    @patch("urllib.request.urlopen")
    def test_connection_openai_compatible_success(self, mock_urlopen):
        mock_response = MagicMock()
        mock_response.status = 200
        mock_response.read.return_value = json.dumps({
            "choices": [{"message": {"role": "assistant", "content": "Pong"}}]
        }).encode("utf-8")
        mock_urlopen.return_value.__enter__.return_value = mock_response

        ok, msg = self.mgr.test_connection(
            provider="custom",
            model_name="gpt-4o-mini",
            api_key="sk-test",
            api_base="https://api.openai.com/v1",
        )
        self.assertTrue(ok)
        self.assertIn("Connection verified", msg)

    @patch("urllib.request.urlopen")
    def test_connection_http_error(self, mock_urlopen):
        err = urllib.error.HTTPError(
            url="https://api.openai.com/v1/chat/completions",
            code=401,
            msg="Unauthorized",
            hdrs={},
            fp=io.BytesIO(b'{"error": {"message": "Invalid API key provided."}}')
        )
        mock_urlopen.side_effect = err

        ok, msg = self.mgr.test_connection(
            provider="openai",
            model_name="gpt-4o",
            api_key="invalid-key",
        )
        self.assertFalse(ok)
        self.assertIn("HTTP 401", msg)
        self.assertIn("Invalid API key", msg)

    @patch("urllib.request.urlopen")
    def test_chat_completion_openai_compatible(self, mock_urlopen):
        ok, _, entry = self.mgr.add_custom_model(
            name="Qwen 2.5 Coder",
            model_name="qwen-coder",
            provider="custom",
            api_key="dummy",
            api_base="https://custom.endpoint/v1",
        )

        mock_resp = MagicMock()
        mock_resp.status = 200
        mock_resp.read.return_value = json.dumps({
            "choices": [{"message": {"role": "assistant", "content": "print('hello world')"}}]
        }).encode("utf-8")
        mock_urlopen.return_value.__enter__.return_value = mock_resp

        success, reply = self.mgr.chat_completion(
            model_id=entry["id"],
            prompt="Write hello world",
        )
        self.assertTrue(success)
        self.assertEqual(reply, "print('hello world')")

    @patch("urllib.request.urlopen")
    def test_chat_completion_anthropic(self, mock_urlopen):
        ok, _, entry = self.mgr.add_custom_model(
            name="Claude 3.7",
            model_name="claude-3-7-sonnet-20250219",
            provider="anthropic",
            api_key="sk-ant-test",
        )

        mock_resp = MagicMock()
        mock_resp.status = 200
        mock_resp.read.return_value = json.dumps({
            "content": [{"type": "text", "text": "Anthropic Claude response here"}]
        }).encode("utf-8")
        mock_urlopen.return_value.__enter__.return_value = mock_resp

        success, reply = self.mgr.chat_completion(
            model_id=entry["id"],
            prompt="Hello Claude",
        )
        self.assertTrue(success)
        self.assertEqual(reply, "Anthropic Claude response here")

    @patch("urllib.request.urlopen")
    def test_chat_completion_gemini(self, mock_urlopen):
        ok, _, entry = self.mgr.add_custom_model(
            name="Gemini 2.5 Flash",
            model_name="gemini-2.5-flash",
            provider="gemini",
            api_key="AIzaSyDummyKey",
        )

        mock_resp = MagicMock()
        mock_resp.status = 200
        mock_resp.read.return_value = json.dumps({
            "candidates": [{
                "content": {
                    "parts": [{"text": "Gemini 2.5 Flash response"}]
                }
            }]
        }).encode("utf-8")
        mock_urlopen.return_value.__enter__.return_value = mock_resp

        success, reply = self.mgr.chat_completion(
            model_id=entry["id"],
            prompt="Hello Gemini",
        )
        self.assertTrue(success)
        self.assertEqual(reply, "Gemini 2.5 Flash response")

    def test_opencode_provider_specs(self):
        self.assertIn("opencode", SUPPORTED_PROVIDERS)
        spec = SUPPORTED_PROVIDERS["opencode"]
        self.assertEqual(spec["name"], "OpenCode AI")
        self.assertEqual(spec["default_base"], "https://opencode.ai/zen/v1")
        self.assertEqual(spec["env_key"], "OPENCODE_API_KEY")
        self.assertEqual(spec["doc_url"], "https://opencode.ai/console")
        self.assertIn("deepseek-v4-pro", spec["popular_models"])
        self.assertIn("big-pickle", spec["popular_models"])
        self.assertIn("deepseek-v4.1-flash-free", spec["popular_models"])

    @patch("urllib.request.urlopen")
    def test_opencode_add_and_chat(self, mock_urlopen):
        ok, msg, entry = self.mgr.add_custom_model(
            name="OpenCode DeepSeek V4 Pro",
            model_name="opencode/deepseek-v4-pro",
            provider="opencode",
            api_key="opencode-test-token-12345",
            api_base="https://opencode.ai/zen/v1",
            description="OpenCode Flagship Coding AI",
        )
        self.assertTrue(ok)
        self.assertIn("custom-opencode-opencode-deepseek-v4-pro", entry["id"])

        env = self.mgr.get_env(entry["id"])
        self.assertEqual(env.get("OPENCODE_API_KEY"), "opencode-test-token-12345")
        self.assertEqual(env.get("OPENCODE_BASE_URL"), "https://opencode.ai/zen/v1")
        self.assertEqual(env.get("OPENAI_BASE_URL"), "https://opencode.ai/zen/v1")

        mock_resp = MagicMock()
        mock_resp.status = 200
        mock_resp.read.return_value = json.dumps({
            "choices": [{"message": {"role": "assistant", "content": "OpenCode response ready"}}]
        }).encode("utf-8")
        mock_urlopen.return_value.__enter__.return_value = mock_resp

        success, reply = self.mgr.chat_completion(
            model_id=entry["id"],
            prompt="Hello OpenCode",
        )
        self.assertTrue(success)
        self.assertEqual(reply, "OpenCode response ready")
        # Verify opencode/ prefix was stripped in the actual API payload
        sent_req = mock_urlopen.call_args[0][0]
        sent_payload = json.loads(sent_req.data.decode("utf-8"))
        self.assertEqual(sent_payload["model"], "deepseek-v4-pro")

    def test_add_provider_models_opencode_all_free_included(self):
        """Tests that connecting OpenCode provider registers all models including all free models."""
        ok, msg, entries = self.mgr.add_provider_models(
            provider="opencode",
            api_key="sk-opencode-test-key",
        )
        self.assertTrue(ok)
        self.assertGreaterEqual(len(entries), 5)
        self.assertIn("including", msg)

        # Verify free models are registered with is_free=True and badge="FREE"
        free_models = [m for m in entries if m.get("is_free")]
        self.assertGreaterEqual(len(free_models), 3)

        free_ids = [m["model_name"] for m in free_models]
        self.assertIn("big-pickle", free_ids)
        self.assertIn("deepseek-v4.1-flash-free", free_ids)
        self.assertIn("mimo-v2.6-flash-free", free_ids)

        for fm in free_models:
            self.assertTrue(fm["is_free"])
            self.assertEqual(fm["badge"], "FREE")
            self.assertEqual(fm["api_key"], "sk-opencode-test-key")

        # Verify query by provider
        prov_models = self.mgr.get_provider_models("opencode")
        self.assertEqual(len(prov_models), len(entries))

        # Test remove_provider_models
        removed_count = self.mgr.remove_provider_models("opencode")
        self.assertEqual(removed_count, len(entries))
        self.assertEqual(len(self.mgr.get_provider_models("opencode")), 0)

    def test_add_provider_models_groq_and_pollinations(self):
        """Tests connecting other providers (Groq, Pollinations) registers their free models."""
        # Test Groq
        ok, _, groq_entries = self.mgr.add_provider_models("groq", "gsk-test-groq")
        self.assertTrue(ok)
        self.assertGreaterEqual(len(groq_entries), 3)
        groq_free = [m for m in groq_entries if m.get("is_free")]
        self.assertEqual(len(groq_free), 3)

        # Test Pollinations (keyless)
        ok, _, pol_entries = self.mgr.add_provider_models("pollinations", "")
        self.assertTrue(ok)
        self.assertGreaterEqual(len(pol_entries), 2)
        for m in pol_entries:
            self.assertTrue(m.get("is_free"))

        self.mgr.remove_provider_models("groq")
        self.mgr.remove_provider_models("pollinations")

    @patch("urllib.request.urlopen")
    def test_http_200_error_payload_and_reasoning_fallback(self, mock_urlopen):
        mock_err_resp = MagicMock()
        mock_err_resp.status = 200
        mock_err_resp.read.return_value = json.dumps({
            "error": {"message": "Upstream quota exceeded"}
        }).encode("utf-8")
        mock_urlopen.return_value.__enter__.return_value = mock_err_resp

        ok, msg = self.mgr.test_connection("openrouter", "openrouter/auto", "sk-or-test")
        self.assertFalse(ok)
        self.assertIn("Upstream quota exceeded", msg)

        _, _, entry = self.mgr.add_custom_model("Reasoner", "r-model", "openrouter", "sk-or-test")
        mock_reason_resp = MagicMock()
        mock_reason_resp.status = 200
        mock_reason_resp.read.return_value = json.dumps({
            "choices": [{"message": {"role": "assistant", "content": None, "reasoning": "Final reasoned text"}}]
        }).encode("utf-8")
        mock_urlopen.return_value.__enter__.return_value = mock_reason_resp

        ok, reply = self.mgr.chat_completion(entry["id"], "Think")
        self.assertTrue(ok)
        self.assertEqual(reply, "Final reasoned text")

    @patch("urllib.request.urlopen")
    def test_gemini_custom_api_base_honored(self, mock_urlopen):
        mock_resp = MagicMock()
        mock_resp.status = 200
        mock_resp.read.return_value = json.dumps({"candidates": [{"content": {"parts": [{"text": "OK"}]}}]}).encode("utf-8")
        mock_urlopen.return_value.__enter__.return_value = mock_resp

        ok, _ = self.mgr.test_connection(
            provider="gemini",
            model_name="gemini-2.5-flash",
            api_key="test-key",
            api_base="https://custom.gemini.proxy/v1beta",
        )
        self.assertTrue(ok)
        req = mock_urlopen.call_args[0][0]
        self.assertTrue(req.full_url.startswith("https://custom.gemini.proxy/v1beta/models/gemini-2.5-flash:generateContent"))

    @patch("urllib.request.urlopen")
    def test_fetch_provider_models_ollama_and_credentials(self, mock_urlopen):
        mock_resp = MagicMock()
        mock_resp.status = 200
        mock_resp.read.return_value = json.dumps({
            "models": [{"name": "qwen3:8b"}, {"name": "deepseek-r1:14b"}]
        }).encode("utf-8")
        mock_urlopen.return_value.__enter__.return_value = mock_resp

        ok, msg, models = self.mgr.fetch_provider_models("ollama", api_base="http://localhost:11434/v1")
        self.assertTrue(ok)
        self.assertEqual([m["id"] for m in models], ["qwen3:8b", "deepseek-r1:14b"])

        # Missing API key validation for key-required provider
        ok_req, err_req, empty_entries = self.mgr.add_provider_models("openai", api_key="")
        self.assertFalse(ok_req)
        self.assertIn("API key is required", err_req)
        self.assertEqual(empty_entries, [])

        # Save & update provider credentials
        self.mgr.add_provider_models("groq", api_key="gsk-old")
        k, b = self.mgr.get_provider_credentials("groq")
        self.assertEqual(k, "gsk-old")
        updated = self.mgr.update_provider_credentials("groq", api_key="gsk-new")
        self.assertGreaterEqual(updated, 3)
        k2, _ = self.mgr.get_provider_credentials("groq")
        self.assertEqual(k2, "gsk-new")

    @patch("urllib.request.urlopen")
    def test_gemini_system_instruction_and_anthropic_v1_base(self, mock_urlopen):
        _, _, gem_entry = self.mgr.add_custom_model("Gem", "gemini-2.5-flash", "gemini", "gem-key")
        mock_gem = MagicMock()
        mock_gem.status = 200
        mock_gem.read.return_value = json.dumps({
            "candidates": [{"content": {"parts": [{"text": "Gemini OK"}]}}]
        }).encode("utf-8")
        mock_urlopen.return_value.__enter__.return_value = mock_gem

        ok, reply = self.mgr.chat_completion(
            gem_entry["id"],
            prompt="Hi",
            system_prompt="Be concise",
            messages=[{"role": "user", "content": "Prev"}, {"role": "assistant", "content": "Ack"}, {"role": "user", "content": "Hi"}],
        )
        self.assertTrue(ok)
        self.assertEqual(reply, "Gemini OK")
        gem_payload = json.loads(mock_urlopen.call_args[0][0].data.decode("utf-8"))
        self.assertEqual(gem_payload["systemInstruction"]["parts"][0]["text"], "Be concise")
        self.assertEqual(len(gem_payload["contents"]), 3)

        # Verify Anthropic base URL ending with /v1 doesn't produce /v1/v1/messages
        self.assertEqual(
            self.mgr._resolve_anthropic_endpoint("https://api.anthropic.com/v1"),
            "https://api.anthropic.com/v1/messages",
        )
        self.assertEqual(
            self.mgr._resolve_openai_base("ollama", "http://localhost:11434"),
            "http://localhost:11434/v1",
        )


if __name__ == "__main__":
    unittest.main()
