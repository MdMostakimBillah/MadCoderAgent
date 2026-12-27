#!/usr/bin/env python3
"""
core.custom_models - Custom AI Model & API Key Management System
=================================================================
Allows users to connect, configure, test, and use ANY LLM model
(OpenAI, DeepSeek, Anthropic Claude, Google Gemini, OpenRouter, Groq,
Ollama/Local, Mistral, or custom OpenAI-compatible endpoints) with
their own API keys and custom endpoints.
"""

import json
import logging
import os
import re
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("CustomModels")

BASE_DIR = Path(__file__).resolve().parent.parent
CUSTOM_MODELS_FILE = BASE_DIR / ".agent_custom_models.json"

# Supported Provider Specifications
SUPPORTED_PROVIDERS: Dict[str, Dict[str, Any]] = {
    "opencode": {
        "name": "OpenCode AI",
        "default_base": "https://opencode.ai/zen/v1",
        "env_key": "OPENCODE_API_KEY",
        "doc_url": "https://opencode.ai/console",
        "requires_key": True,
        "description": "OpenCode Zen coding models and free community models",
        "models": [
            {
                "id": "deepseek-v4-pro",
                "name": "OpenCode DeepSeek V4 Pro",
                "is_free": False,
                "badge": "PRO",
                "description": "Flagship coding AI via OpenCode Zen API",
            },
            {
                "id": "big-pickle",
                "name": "OpenCode Big Pickle",
                "is_free": True,
                "badge": "FREE",
                "description": "Free high-context open-weight coding model",
            },
            {
                "id": "deepseek-v4.1-flash-free",
                "name": "OpenCode DeepSeek V4.1 Flash Free",
                "is_free": True,
                "badge": "FREE",
                "description": "Free fast DeepSeek coding model via OpenCode Zen",
            },
            {
                "id": "mimo-v2.6-flash-free",
                "name": "OpenCode MiMo V2.6 Flash Free",
                "is_free": True,
                "badge": "FREE",
                "description": "Free fast MiMo reasoning model via OpenCode Zen",
            },
            {
                "id": "nemotron-3.5-super-vl-free",
                "name": "OpenCode Nemotron 3.5 Super VL Free",
                "is_free": True,
                "badge": "FREE",
                "description": "Free NVIDIA Nemotron 3.5 Super VL model via OpenCode Zen",
            },
            {
                "id": "claude-sonnet-5",
                "name": "OpenCode Claude Sonnet 5",
                "is_free": False,
                "badge": "PRO",
                "description": "Anthropic Claude Sonnet 5 via OpenCode Zen gateway",
            },
            {
                "id": "gemini-4-hydrogen",
                "name": "OpenCode Gemini 4 Hydrogen",
                "is_free": False,
                "badge": "PRO",
                "description": "Google Gemini 4 Hydrogen via OpenCode Zen gateway",
            },
            {
                "id": "kimi-k3",
                "name": "OpenCode Kimi K3",
                "is_free": False,
                "badge": "PRO",
                "description": "Moonshot Kimi K3 long-context coding model",
            },
        ],
        "popular_models": [
            "deepseek-v4-pro",
            "big-pickle",
            "deepseek-v4.1-flash-free",
            "mimo-v2.6-flash-free",
            "nemotron-3.5-super-vl-free",
            "claude-sonnet-5",
            "gemini-4-hydrogen",
            "kimi-k3",
        ],
    },
    "groq": {
        "name": "Groq Cloud",
        "default_base": "https://api.groq.com/openai/v1",
        "env_key": "GROQ_API_KEY",
        "doc_url": "https://console.groq.com/keys",
        "requires_key": True,
        "description": "Ultra-fast LPU inference with generous free tier",
        "models": [
            {
                "id": "llama-3.3-70b-versatile",
                "name": "Groq Llama 3.3 70B Versatile",
                "is_free": True,
                "badge": "FREE TIER",
                "description": "Fast 70B reasoning model on Groq LPU (Free Tier)",
            },
            {
                "id": "llama-3.1-8b-instant",
                "name": "Groq Llama 3.1 8B Instant",
                "is_free": True,
                "badge": "FREE TIER",
                "description": "Ultra-fast 8B model on Groq LPU (Free Tier)",
            },
            {
                "id": "qwen/qwen3-32b",
                "name": "Groq Qwen 3 32B",
                "is_free": True,
                "badge": "FREE TIER",
                "description": "Qwen 3 32B reasoning & coding on Groq LPU (Free Tier)",
            },
        ],
        "popular_models": [
            "llama-3.3-70b-versatile",
            "llama-3.1-8b-instant",
            "qwen/qwen3-32b",
        ],
    },
    "pollinations": {
        "name": "Pollinations AI (100% Free / No Key)",
        "default_base": "https://text.pollinations.ai/openai",
        "env_key": "",
        "doc_url": "https://pollinations.ai",
        "requires_key": False,
        "description": "Public community endpoints (100% Free, no API key required)",
        "models": [
            {
                "id": "openai",
                "name": "Pollinations OpenAI GPT",
                "is_free": True,
                "badge": "100% FREE",
                "description": "Keyless public GPT model endpoint",
            },
            {
                "id": "openai-fast",
                "name": "Pollinations OpenAI Fast",
                "is_free": True,
                "badge": "100% FREE",
                "description": "Keyless fast public OpenAI model endpoint",
            },
        ],
        "popular_models": ["openai", "openai-fast"],
    },
    "deepseek": {
        "name": "DeepSeek",
        "default_base": "https://api.deepseek.com",
        "env_key": "DEEPSEEK_API_KEY",
        "doc_url": "https://platform.deepseek.com/api_keys",
        "requires_key": True,
        "description": "Official DeepSeek API (V3 chat and R1 reasoning)",
        "models": [
            {
                "id": "deepseek-chat",
                "name": "DeepSeek Chat (V3)",
                "is_free": False,
                "badge": "PAYG",
                "description": "DeepSeek-V3 general chat and coding model",
            },
            {
                "id": "deepseek-reasoner",
                "name": "DeepSeek Reasoner (R1)",
                "is_free": False,
                "badge": "PAYG",
                "description": "DeepSeek-R1 full chain-of-thought reasoning model",
            },
        ],
        "popular_models": ["deepseek-chat", "deepseek-reasoner"],
    },
    "openai": {
        "name": "OpenAI",
        "default_base": "https://api.openai.com/v1",
        "env_key": "OPENAI_API_KEY",
        "doc_url": "https://platform.openai.com/api-keys",
        "requires_key": True,
        "description": "Official OpenAI API",
        "models": [
            {
                "id": "gpt-4o-mini",
                "name": "OpenAI GPT-4o Mini",
                "is_free": False,
                "badge": "FAST",
                "description": "Affordable, fast intelligence for everyday tasks",
            },
            {
                "id": "gpt-4o",
                "name": "OpenAI GPT-4o",
                "is_free": False,
                "badge": "FLAGSHIP",
                "description": "High-intelligence flagship multimodal model",
            },
            {
                "id": "o3-mini",
                "name": "OpenAI o3-mini",
                "is_free": False,
                "badge": "REASONING",
                "description": "High-speed STEM and coding reasoning model",
            },
            {
                "id": "o1",
                "name": "OpenAI o1",
                "is_free": False,
                "badge": "REASONING",
                "description": "Full complex problem-solving reasoning model",
            },
            {
                "id": "gpt-3.5-turbo",
                "name": "OpenAI GPT-3.5 Turbo",
                "is_free": False,
                "badge": "LEGACY",
                "description": "Legacy fast conversational model",
            },
        ],
        "popular_models": ["gpt-4o", "gpt-4o-mini", "o3-mini", "o1", "gpt-3.5-turbo"],
    },
    "gemini": {
        "name": "Google Gemini",
        "default_base": "https://generativelanguage.googleapis.com/v1beta",
        "env_key": "GEMINI_API_KEY",
        "doc_url": "https://aistudio.google.com/apikey",
        "requires_key": True,
        "description": "Google AI Studio API with free tier rate limits",
        "models": [
            {
                "id": "gemini-2.5-flash",
                "name": "Google Gemini 2.5 Flash",
                "is_free": True,
                "badge": "FREE QUOTA",
                "description": "Next-gen multimodal workhorse (Free tier in AI Studio)",
            },
            {
                "id": "gemini-2.5-pro",
                "name": "Google Gemini 2.5 Pro",
                "is_free": False,
                "badge": "PRO",
                "description": "Deep thinking and reasoning model",
            },
            {
                "id": "gemini-2.0-flash",
                "name": "Google Gemini 2.0 Flash",
                "is_free": True,
                "badge": "FREE QUOTA",
                "description": "High-speed multimodal intelligence",
            },
            {
                "id": "gemini-2.5-flash-lite",
                "name": "Google Gemini 2.5 Flash-Lite",
                "is_free": True,
                "badge": "FREE QUOTA",
                "description": "Fastest lightweight Gemini 2.5 model",
            },
        ],
        "popular_models": ["gemini-2.5-flash", "gemini-2.5-pro", "gemini-2.0-flash", "gemini-2.5-flash-lite"],
    },
    "anthropic": {
        "name": "Anthropic Claude",
        "default_base": "https://api.anthropic.com",
        "env_key": "ANTHROPIC_API_KEY",
        "doc_url": "https://console.anthropic.com/settings/keys",
        "requires_key": True,
        "description": "Anthropic Claude frontier models",
        "models": [
            {
                "id": "claude-sonnet-4-6",
                "name": "Claude Sonnet 4.6",
                "is_free": False,
                "badge": "FLAGSHIP",
                "description": "Latest Claude Sonnet for coding and agentic tasks",
            },
            {
                "id": "claude-opus-4-6",
                "name": "Claude Opus 4.6",
                "is_free": False,
                "badge": "PRO",
                "description": "Frontier Claude Opus deep reasoning model",
            },
            {
                "id": "claude-haiku-4-5-20251001",
                "name": "Claude Haiku 4.5",
                "is_free": False,
                "badge": "FAST",
                "description": "Ultra-fast lightweight Claude model",
            },
        ],
        "popular_models": ["claude-sonnet-4-6", "claude-opus-4-6", "claude-haiku-4-5-20251001"],
    },
    "openrouter": {
        "name": "OpenRouter",
        "default_base": "https://openrouter.ai/api/v1",
        "env_key": "OPENROUTER_API_KEY",
        "doc_url": "https://openrouter.ai/keys",
        "requires_key": True,
        "description": "Unified gateway to frontier and free models",
        "models": [
            {
                "id": "nvidia/nemotron-3.5-super-vl:free",
                "name": "OpenRouter Nemotron 3.5 Super VL Free",
                "is_free": True,
                "badge": "FREE",
                "description": "Free NVIDIA Nemotron 3.5 Super VL model on OpenRouter",
            },
            {
                "id": "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
                "name": "OpenRouter Nemotron 3 Nano Reasoning Free",
                "is_free": True,
                "badge": "FREE",
                "description": "Free NVIDIA Nemotron 3 Nano reasoning model on OpenRouter",
            },
            {
                "id": "baidu/ernie-5.5-flash-preview:free",
                "name": "OpenRouter ERNIE 5.5 Flash Free",
                "is_free": True,
                "badge": "FREE",
                "description": "Free Baidu ERNIE 5.5 Flash preview model on OpenRouter",
            },
            {
                "id": "google/gemma-4-31b-it:free",
                "name": "OpenRouter Gemma 4 31B Free",
                "is_free": True,
                "badge": "FREE",
                "description": "Free Google Gemma 4 31B instruction-tuned model",
            },
            {
                "id": "openrouter/auto",
                "name": "OpenRouter Auto Router",
                "is_free": False,
                "badge": "AUTO",
                "description": "Automatically routes prompt to best available provider",
            },
        ],
        "popular_models": [
            "openrouter/auto",
            "nvidia/nemotron-3.5-super-vl:free",
            "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
            "baidu/ernie-5.5-flash-preview:free",
            "google/gemma-4-31b-it:free",
        ],
    },
    "ollama": {
        "name": "Ollama / Local AI",
        "default_base": "http://localhost:11434/v1",
        "env_key": "",
        "doc_url": "https://ollama.com",
        "requires_key": False,
        "description": "Private local models running via Ollama (100% Free / Local)",
        "models": [
            {
                "id": "llama3.3",
                "name": "Ollama Llama 3.3",
                "is_free": True,
                "badge": "LOCAL FREE",
                "description": "Local Meta Llama 3.3 model",
            },
            {
                "id": "qwen2.5-coder",
                "name": "Ollama Qwen 2.5 Coder",
                "is_free": True,
                "badge": "LOCAL FREE",
                "description": "Local high-performance coding model",
            },
            {
                "id": "mistral",
                "name": "Ollama Mistral",
                "is_free": True,
                "badge": "LOCAL FREE",
                "description": "Local 7B fast reasoning model",
            },
            {
                "id": "deepseek-r1",
                "name": "Ollama DeepSeek R1",
                "is_free": True,
                "badge": "LOCAL FREE",
                "description": "Local DeepSeek reasoning model",
            },
            {
                "id": "phi4",
                "name": "Ollama Phi-4",
                "is_free": True,
                "badge": "LOCAL FREE",
                "description": "Local Microsoft Phi-4 model",
            },
        ],
        "popular_models": ["llama3.3", "qwen2.5-coder", "mistral", "deepseek-r1", "phi4"],
    },
    "mistral": {
        "name": "Mistral AI",
        "default_base": "https://api.mistral.ai/v1",
        "env_key": "MISTRAL_API_KEY",
        "doc_url": "https://console.mistral.ai/api-keys",
        "requires_key": True,
        "description": "Mistral AI European frontier LLMs",
        "models": [
            {
                "id": "mistral-small-latest",
                "name": "Mistral Small Latest",
                "is_free": True,
                "badge": "FREE TIER",
                "description": "Fast and lightweight enterprise model",
            },
            {
                "id": "codestral-latest",
                "name": "Mistral Codestral Latest",
                "is_free": False,
                "badge": "CODE",
                "description": "Specialized code generation and editing LLM",
            },
            {
                "id": "mistral-large-latest",
                "name": "Mistral Large Latest",
                "is_free": False,
                "badge": "FLAGSHIP",
                "description": "Top-tier reasoning flagship model",
            },
        ],
        "popular_models": ["mistral-small-latest", "codestral-latest", "mistral-large-latest"],
    },
    "custom": {
        "name": "Custom OpenAI-Compatible",
        "default_base": "https://api.example.com/v1",
        "env_key": "CUSTOM_API_KEY",
        "doc_url": "",
        "requires_key": True,
        "description": "Any self-hosted or private OpenAI-compatible endpoint",
        "models": [],
        "popular_models": [],
    },
}


class CustomModelManager:
    """Manages persistent storage, testing, and invocation of user-added custom models."""

    def __init__(self, storage_path: Path = CUSTOM_MODELS_FILE):
        self.storage_path = storage_path
        self._lock = threading.RLock()
        self._ensure_file()

    def _ensure_file(self) -> None:
        """Ensures the custom models JSON file exists and contains valid JSON."""
        try:
            if not self.storage_path.exists() or self.storage_path.stat().st_size == 0:
                self.storage_path.parent.mkdir(parents=True, exist_ok=True)
                with open(self.storage_path, "w", encoding="utf-8") as f:
                    json.dump([], f, indent=2)
        except Exception as e:
            logger.error(f"Failed to initialize custom models file: {e}")

    def get_custom_models(self) -> List[Dict[str, Any]]:
        """Returns all configured custom models."""
        with self._lock:
            try:
                if not self.storage_path.exists():
                    return []
                with open(self.storage_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    return data if isinstance(data, list) else []
            except Exception as e:
                logger.warning(f"Error reading custom models: {e}")
                return []

    def get_model(self, model_id: str) -> Optional[Dict[str, Any]]:
        """Retrieves a custom model configuration by its ID."""
        for m in self.get_custom_models():
            if m.get("id") == model_id:
                return m
        return None

    def is_custom_model(self, model_id: str) -> bool:
        """Checks if a given model_id is a custom user-added model."""
        return self.get_model(model_id) is not None

    def add_custom_model(
        self,
        name: str,
        model_name: str,
        provider: str,
        api_key: str,
        api_base: Optional[str] = None,
        description: Optional[str] = None,
        is_free: Optional[bool] = None,
        badge: Optional[str] = None,
    ) -> Tuple[bool, str, Dict[str, Any]]:
        """
        Adds or updates a custom model.
        Returns: (success: bool, message: str, model_dict: dict)
        """
        clean_model = model_name.strip()
        if not clean_model:
            return False, "Model name / identifier cannot be empty.", {}

        clean_provider = provider.lower().strip()
        if clean_provider not in SUPPORTED_PROVIDERS:
            clean_provider = "custom"

        prov_info = SUPPORTED_PROVIDERS[clean_provider]
        clean_name = name.strip() or f"{prov_info['name']} {clean_model}"
        clean_api_key = api_key.strip()
        clean_api_base = (api_base or "").strip() or prov_info["default_base"]
        clean_desc = (description or "").strip() or f"User Custom • {clean_model} via {clean_provider.upper()}"

        # Auto-detect is_free and badge if not explicitly provided
        if is_free is None or badge is None:
            detected_free = "free" in clean_model.lower() or clean_provider in ("pollinations", "ollama")
            detected_badge = "FREE" if detected_free else ""
            for ms in prov_info.get("models", []):
                if ms["id"] == clean_model:
                    detected_free = ms.get("is_free", detected_free)
                    detected_badge = ms.get("badge", detected_badge)
                    break
            if is_free is None:
                is_free = detected_free
            if badge is None:
                badge = detected_badge

        # Generate a slug ID
        slug_raw = f"custom-{clean_provider}-{clean_model}"
        slug_id = re.sub(r"[^a-zA-Z0-9_-]", "-", slug_raw).lower().strip("-")

        entry = {
            "id": slug_id,
            "name": clean_name,
            "model_name": clean_model,
            "provider": clean_provider,
            "api_key": clean_api_key,
            "api_base": clean_api_base,
            "description": clean_desc,
            "is_free": bool(is_free),
            "badge": str(badge or ""),
            "updated_at": time.time(),
        }

        with self._lock:
            models = self.get_custom_models()
            # Replace existing if ID matches
            replaced = False
            for idx, existing in enumerate(models):
                if existing.get("id") == slug_id:
                    models[idx] = entry
                    replaced = True
                    break
            if not replaced:
                models.append(entry)

            try:
                temp_file = tempfile.NamedTemporaryFile("w", dir=self.storage_path.parent, delete=False, encoding="utf-8")
                json.dump(models, temp_file, indent=2)
                temp_file.close()
                os.replace(temp_file.name, self.storage_path)
            except Exception as e:
                return False, f"Failed to persist custom model: {e}", {}

        # Sync with global AVAILABLE_MODELS list
        self.sync_to_available_models()
        msg = f"Model '{clean_name}' ({slug_id}) saved successfully."
        return True, msg, entry

    def add_provider_models(
        self,
        provider: str,
        api_key: str,
        api_base: Optional[str] = None,
        only_free: bool = False,
    ) -> Tuple[bool, str, List[Dict[str, Any]]]:
        """
        Adds all free and available models for the given provider under the user's API credentials.
        Returns: (success: bool, message: str, list_of_model_entries: list)
        """
        clean_provider = provider.lower().strip()
        if clean_provider not in SUPPORTED_PROVIDERS:
            clean_provider = "custom"

        prov_info = SUPPORTED_PROVIDERS[clean_provider]
        models_spec = prov_info.get("models", [])
        if not models_spec and prov_info.get("popular_models"):
            models_spec = [
                {
                    "id": m_id,
                    "name": f"{prov_info['name']} {m_id.split('/')[-1]}",
                    "is_free": "free" in m_id.lower(),
                    "badge": "FREE" if "free" in m_id.lower() else "PRO",
                    "description": f"{prov_info['name']} model {m_id}",
                }
                for m_id in prov_info["popular_models"]
            ]

        if only_free:
            models_spec = [m for m in models_spec if m.get("is_free")]

        clean_key = (api_key or "").strip()
        clean_base = (api_base or "").strip()
        default_base = prov_info.get("default_base", "").strip()
        is_custom_base = bool(clean_base and clean_base.rstrip("/") != default_base.rstrip("/"))
        if prov_info.get("requires_key") and not clean_key and not is_custom_base and clean_provider != "opencode":
            return False, f"API key is required for {prov_info['name']}.", []

        if not models_spec:
            return False, f"No model specifications found for {prov_info['name']}", []

        added = []
        for m in models_spec:
            ok, _, entry = self.add_custom_model(
                name=m["name"],
                model_name=m["id"],
                provider=clean_provider,
                api_key=clean_key,
                api_base=api_base,
                description=m.get("description", ""),
                is_free=m.get("is_free", False),
                badge=m.get("badge", ""),
            )
            if ok:
                added.append(entry)

        free_count = sum(1 for m in added if m.get("is_free"))
        msg = f"Connected {len(added)} models for {prov_info['name']} (including {free_count} free models)."
        return True, msg, added

    def get_provider_credentials(self, provider: str) -> Tuple[str, str]:
        """Returns saved (api_key, api_base) for a provider, falling back to env and defaults."""
        clean = provider.lower().strip()
        prov_info = SUPPORTED_PROVIDERS.get(clean, SUPPORTED_PROVIDERS["custom"])
        default_base = prov_info.get("default_base", "")
        saved_models = self.get_provider_models(clean)
        saved_key = next((m.get("api_key", "") for m in saved_models if m.get("api_key")), "")
        saved_base = next((m.get("api_base", "") for m in saved_models if m.get("api_base")), "")
        if not saved_key:
            env_key = prov_info.get("env_key", "")
            if env_key:
                saved_key = os.getenv(env_key, "").strip()
        return saved_key, saved_base or default_base

    def update_provider_credentials(
        self,
        provider: str,
        api_key: str,
        api_base: Optional[str] = None,
    ) -> int:
        """Updates API key and optional base URL across all saved models for a provider."""
        clean = provider.lower().strip()
        clean_key = (api_key or "").strip()
        clean_base = (api_base or "").strip()
        updated = 0
        with self._lock:
            models = self.get_custom_models()
            for m in models:
                if m.get("provider", "").lower() == clean:
                    m["api_key"] = clean_key
                    if clean_base:
                        m["api_base"] = clean_base
                    m["updated_at"] = time.time()
                    updated += 1
            if updated > 0:
                try:
                    temp_file = tempfile.NamedTemporaryFile("w", dir=self.storage_path.parent, delete=False, encoding="utf-8")
                    json.dump(models, temp_file, indent=2)
                    temp_file.close()
                    os.replace(temp_file.name, self.storage_path)
                except Exception as e:
                    logger.error(f"Failed to update provider credentials: {e}")
                    return 0
        if updated > 0:
            self.sync_to_available_models()
        return updated

    def fetch_provider_models(
        self,
        provider: str,
        api_key: str = "",
        api_base: Optional[str] = None,
        timeout: int = 10,
    ) -> Tuple[bool, str, List[Dict[str, Any]]]:
        """
        Queries live /models (or Ollama /api/tags) from a provider endpoint.
        Falls back cleanly to SUPPORTED_PROVIDERS catalog if live discovery fails.
        """
        clean_provider = provider.lower().strip()
        prov_info = SUPPORTED_PROVIDERS.get(clean_provider, SUPPORTED_PROVIDERS["custom"])
        base = (api_base or "").strip() or prov_info.get("default_base", "")
        clean_key = (api_key or "").strip()
        fallback = list(prov_info.get("models", []))

        try:
            discovered: List[Dict[str, Any]] = []
            if clean_provider == "ollama":
                root = base.rstrip("/")
                if root.endswith("/v1"):
                    root = root[:-3]
                req = urllib.request.Request(f"{root}/api/tags", headers={"User-Agent": "MadCoderAgent/1.0"})
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                for item in data.get("models", []) or []:
                    mid = (item.get("name") or item.get("model") or "").strip()
                    if mid:
                        discovered.append({
                            "id": mid,
                            "name": f"Ollama {mid}",
                            "is_free": True,
                            "badge": "LOCAL FREE",
                            "description": f"Local Ollama model ({mid})",
                        })
            elif clean_provider == "gemini":
                safe_key = urllib.parse.quote(clean_key, safe="")
                req = urllib.request.Request(
                    f"{base.rstrip('/')}/models?key={safe_key}",
                    headers={"User-Agent": "MadCoderAgent/1.0"},
                )
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                for item in data.get("models", []) or []:
                    methods = item.get("supportedGenerationMethods", []) or []
                    if methods and "generateContent" not in methods:
                        continue
                    raw_id = (item.get("name") or "").replace("models/", "").strip()
                    disp = (item.get("displayName") or raw_id).strip()
                    if raw_id:
                        is_free = "flash" in raw_id.lower()
                        discovered.append({
                            "id": raw_id,
                            "name": disp if disp.lower().startswith("gemini") else f"Google {disp}",
                            "is_free": is_free,
                            "badge": "FREE QUOTA" if is_free else "PRO",
                            "description": (item.get("description") or f"Google Gemini {raw_id}")[:120],
                        })
            elif clean_provider != "anthropic":
                endpoint = self._resolve_openai_base(clean_provider, base).rstrip("/") + "/models"
                headers = self._build_openai_headers(clean_provider, clean_key)
                req = urllib.request.Request(endpoint, headers=headers, method="GET")
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                raw_list = data.get("data", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
                for item in raw_list:
                    if not isinstance(item, dict):
                        continue
                    mid = (item.get("id") or "").strip()
                    if not mid:
                        continue
                    is_free = (
                        ":free" in mid.lower()
                        or "-free" in mid.lower()
                        or clean_provider in ("pollinations", "ollama")
                    )
                    label_tail = mid.split("/")[-1]
                    discovered.append({
                        "id": mid,
                        "name": (item.get("name") or f"{prov_info['name']} {label_tail}").strip(),
                        "is_free": is_free,
                        "badge": "FREE" if is_free else prov_info["name"].split()[0].upper(),
                        "description": (item.get("description") or f"{prov_info['name']} model {mid}")[:120],
                    })

            if discovered:
                return True, f"Discovered {len(discovered)} live models from {prov_info['name']}.", discovered
            return bool(fallback), f"Using {len(fallback)} curated {prov_info['name']} models.", fallback
        except Exception as e:
            err_txt = str(e)[:120]
            if fallback:
                return True, f"Live fetch unavailable ({err_txt}); using {len(fallback)} curated models.", fallback
            return False, f"Could not fetch models from {prov_info['name']}: {err_txt}", []

    def get_provider_models(self, provider: str) -> List[Dict[str, Any]]:
        """Returns all currently registered custom models belonging to the given provider."""
        clean = provider.lower().strip()
        return [m for m in self.get_custom_models() if m.get("provider", "").lower() == clean]

    def remove_provider_models(self, provider: str) -> int:
        """Removes all registered custom models belonging to the given provider."""
        clean = provider.lower().strip()
        with self._lock:
            models = self.get_custom_models()
            filtered = [m for m in models if m.get("provider", "").lower() != clean]
            count = len(models) - len(filtered)
            if count > 0:
                try:
                    temp_file = tempfile.NamedTemporaryFile("w", dir=self.storage_path.parent, delete=False, encoding="utf-8")
                    json.dump(filtered, temp_file, indent=2)
                    temp_file.close()
                    os.replace(temp_file.name, self.storage_path)
                except Exception as e:
                    logger.error(f"Failed to remove provider models: {e}")
                    return 0
        self.sync_to_available_models()
        return count

    def remove_custom_model(self, model_id: str) -> bool:
        """Removes a custom model by ID."""
        with self._lock:
            models = self.get_custom_models()
            filtered = [m for m in models if m.get("id") != model_id]
            if len(filtered) == len(models):
                return False

            try:
                temp_file = tempfile.NamedTemporaryFile("w", dir=self.storage_path.parent, delete=False, encoding="utf-8")
                json.dump(filtered, temp_file, indent=2)
                temp_file.close()
                os.replace(temp_file.name, self.storage_path)
            except Exception as e:
                logger.error(f"Failed to delete custom model: {e}")
                return False

        self.sync_to_available_models()
        return True

    def get_env(self, model_id: str) -> Dict[str, str]:
        """Provides execution environment variables for the specified model."""
        model = self.get_model(model_id)
        if not model:
            return {}

        provider = model.get("provider", "custom")
        api_key = model.get("api_key", "")
        api_base = model.get("api_base", "")

        env = {}
        if api_key:
            env["OPENAI_API_KEY"] = api_key
            env["CUSTOM_MODEL_API_KEY"] = api_key
            if provider == "deepseek":
                env["DEEPSEEK_API_KEY"] = api_key
            elif provider == "anthropic":
                env["ANTHROPIC_API_KEY"] = api_key
            elif provider == "gemini":
                env["GEMINI_API_KEY"] = api_key
                env["GOOGLE_API_KEY"] = api_key
            elif provider == "openrouter":
                env["OPENROUTER_API_KEY"] = api_key
            elif provider == "groq":
                env["GROQ_API_KEY"] = api_key
            elif provider == "mistral":
                env["MISTRAL_API_KEY"] = api_key
            elif provider == "opencode":
                env["OPENCODE_API_KEY"] = api_key

        if api_base:
            env["OPENAI_BASE_URL"] = api_base
            env["CUSTOM_MODEL_BASE_URL"] = api_base
            if provider == "ollama":
                env["OLLAMA_HOST"] = api_base
            elif provider == "opencode":
                env["OPENCODE_BASE_URL"] = api_base

        return env

    def sync_to_available_models(self) -> None:
        """Dynamically synchronizes custom models with core.config.AVAILABLE_MODELS."""
        try:
            from core.config import AVAILABLE_MODELS, BUILTIN_MODELS
            customs = self.get_custom_models()
            custom_entries = [
                (
                    m["id"],
                    f"{m['name']} [{'FREE' if m.get('is_free') else m.get('provider', 'API').upper()}]",
                    f"{m.get('description', '')} (API: {m.get('model_name', '')})",
                )
                for m in customs
            ]
            # In-place update preserving identity
            AVAILABLE_MODELS[:] = list(BUILTIN_MODELS) + custom_entries
        except Exception as e:
            logger.warning(f"Could not sync AVAILABLE_MODELS: {e}")

    @staticmethod
    def _resolve_openai_base(provider: str, base_url: str) -> str:
        """Normalizes OpenAI-compatible base URL (including Ollama root without /v1)."""
        prov = (provider or "").lower().strip()
        prov_default = SUPPORTED_PROVIDERS.get(prov, {}).get("default_base", "")
        base = (base_url or prov_default).strip().rstrip("/")
        if base.endswith("/chat/completions"):
            base = base[:-len("/chat/completions")].rstrip("/")
        if prov == "ollama" and base and not base.endswith("/v1") and not base.endswith("/api"):
            base = f"{base}/v1"
        return base

    @staticmethod
    def _resolve_anthropic_endpoint(base_url: str) -> str:
        endpoint = (base_url or SUPPORTED_PROVIDERS["anthropic"]["default_base"]).strip().rstrip("/")
        if endpoint.endswith("/messages"):
            return endpoint
        if endpoint.endswith("/v1"):
            return f"{endpoint}/messages"
        return f"{endpoint}/v1/messages"

    @staticmethod
    def _normalize_api_model(provider: str, model_name: str) -> str:
        """Normalizes model identifier for provider-specific API quirks."""
        clean = (model_name or "").strip()
        prov = (provider or "").lower().strip()
        # OpenCode Zen /chat/completions expects model IDs without the 'opencode/' prefix
        if prov == "opencode" and clean.lower().startswith("opencode/"):
            return clean[len("opencode/"):]
        return clean

    @staticmethod
    def _build_openai_headers(provider: str, api_key: str) -> Dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "User-Agent": "MadCoderAgent/1.0",
        }
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        if (provider or "").lower().strip() == "openrouter":
            headers["HTTP-Referer"] = "https://localhost"
            headers["X-Title"] = "MadCoder Agent"
        return headers

    @staticmethod
    def _extract_error_message(err_body: str, fallback: str = "") -> str:
        try:
            err_json = json.loads(err_body)
            if isinstance(err_json, dict):
                err_obj = err_json.get("error")
                if isinstance(err_obj, dict):
                    return err_obj.get("message") or str(err_obj)
                if isinstance(err_obj, str):
                    return err_obj
                return err_json.get("message") or err_body
        except Exception:
            pass
        cleaned = (err_body or "").strip()
        if cleaned.startswith("<") and ">" in cleaned:
            cleaned = re.sub(r"<[^>]+>", " ", cleaned)
            cleaned = re.sub(r"\s+", " ", cleaned).strip()
        return cleaned or fallback

    @staticmethod
    def _extract_openai_text(res_data: Dict[str, Any]) -> Tuple[bool, str]:
        if isinstance(res_data.get("error"), dict):
            msg = res_data["error"].get("message") or str(res_data["error"])
            return False, f"API Error: {msg}"
        if isinstance(res_data.get("error"), str) and res_data["error"]:
            return False, f"API Error: {res_data['error']}"
        choices = res_data.get("choices", [])
        if not choices:
            return False, "Model returned no choices in response."
        msg = choices[0].get("message", {}) or {}
        content = msg.get("content")
        if isinstance(content, list):
            parts = []
            for blk in content:
                if isinstance(blk, dict) and blk.get("text"):
                    parts.append(str(blk["text"]))
                elif isinstance(blk, str):
                    parts.append(blk)
            content = "".join(parts)
        if not content:
            content = msg.get("reasoning_content") or msg.get("reasoning") or ""
        return True, (content or "[Empty response]")

    @staticmethod
    def _record_rate_limits(
        provider: str,
        model_name: str,
        headers: Any,
        status_code: int = 200,
        error_msg: str = "",
    ) -> None:
        try:
            from core.model_limits import model_limit_fetcher
            model_limit_fetcher.record_http_headers(
                provider=provider,
                model_name=model_name,
                headers=headers,
                status_code=status_code,
                error_msg=error_msg,
            )
        except Exception:
            pass

    # --------------------------------------------------------------------------
    # API Verification & Test Ping Engine
    # --------------------------------------------------------------------------
    def test_connection(
        self,
        provider: str,
        model_name: str,
        api_key: str,
        api_base: Optional[str] = None,
    ) -> Tuple[bool, str]:
        """
        Sends a lightweight test ping to verify credentials and model availability.
        Returns: (success: bool, status_message: str)
        """
        clean_model = model_name.strip()
        if not clean_model:
            return False, "Model name / ID is required."

        clean_provider = provider.lower().strip()
        prov_info = SUPPORTED_PROVIDERS.get(clean_provider, SUPPORTED_PROVIDERS["custom"])
        base_url = (api_base or "").strip() or prov_info["default_base"]
        clean_key = api_key.strip()

        try:
            if clean_provider == "anthropic":
                return self._test_anthropic(clean_model, clean_key, base_url)
            elif clean_provider == "gemini":
                return self._test_gemini(clean_model, clean_key, base_url)
            else:
                # OpenAI-compatible (OpenAI, DeepSeek, OpenRouter, Groq, Mistral, Ollama, OpenCode, Pollinations, Custom)
                return self._test_openai_compatible(clean_model, clean_key, base_url, provider=clean_provider)
        except urllib.error.HTTPError as e:
            try:
                err_body = e.read().decode("utf-8", errors="replace") if e.fp else ""
                msg = self._extract_error_message(err_body, str(e))
            except Exception:
                msg = str(e)
            self._record_rate_limits(clean_provider, clean_model, getattr(e, "headers", None), status_code=e.code, error_msg=msg)
            return False, f"API Error (HTTP {e.code}): {msg[:180]}"
        except urllib.error.URLError as e:
            return False, f"Network / URL Connection Failed: {e.reason}"
        except Exception as e:
            return False, f"Test failed: {str(e)[:160]}"

    def _test_openai_compatible(
        self, model: str, api_key: str, base_url: str, provider: str = ""
    ) -> Tuple[bool, str]:
        base = self._resolve_openai_base(provider, base_url)
        endpoint = f"{base}/chat/completions"

        api_model = self._normalize_api_model(provider, model)
        headers = self._build_openai_headers(provider, api_key)

        def _do_ping(token_key: str) -> Tuple[int, Dict[str, Any]]:
            payload = {
                "model": api_model,
                "messages": [{"role": "user", "content": "Ping"}],
                token_key: 16,
            }
            req = urllib.request.Request(
                endpoint,
                data=json.dumps(payload).encode("utf-8"),
                headers=headers,
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=12) as response:
                self._record_rate_limits(provider, model, getattr(response, "headers", None), status_code=response.status)
                return response.status, json.loads(response.read().decode("utf-8"))

        try:
            status, res_data = _do_ping("max_tokens")
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="replace") if e.fp else ""
            if e.code == 400 and ("max_completion_tokens" in err_body or "unsupported_parameter" in err_body):
                status, res_data = _do_ping("max_completion_tokens")
            else:
                msg = self._extract_error_message(err_body, str(e))
                self._record_rate_limits(provider, model, getattr(e, "headers", None), status_code=e.code, error_msg=msg)
                return False, f"API Error (HTTP {e.code}): {msg[:180]}"

        if isinstance(res_data, dict) and res_data.get("error"):
            err_msg = self._extract_error_message(json.dumps(res_data))
            return False, f"API Error: {err_msg[:180]}"
        if isinstance(res_data, dict) and "choices" in res_data:
            return True, f"Connection verified! Model '{api_model}' responded with HTTP {status}."
        return True, f"Connected to endpoint successfully (HTTP {status})."

    def _test_anthropic(self, model: str, api_key: str, base_url: str) -> Tuple[bool, str]:
        endpoint = self._resolve_anthropic_endpoint(base_url)

        headers = {
            "Content-Type": "application/json",
            "User-Agent": "MadCoderAgent/1.0",
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
        }
        payload = {
            "model": model,
            "messages": [{"role": "user", "content": "Ping"}],
            "max_tokens": 5,
        }

        req = urllib.request.Request(
            endpoint,
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=12) as response:
            self._record_rate_limits("anthropic", model, getattr(response, "headers", None), status_code=response.status)
            return True, f"Anthropic Claude connection verified for '{model}' (HTTP {response.status})."

    def _test_gemini(self, model: str, api_key: str, base_url: str) -> Tuple[bool, str]:
        clean_model = model.replace("models/", "")
        base = (base_url or SUPPORTED_PROVIDERS["gemini"]["default_base"]).rstrip("/")
        safe_key = urllib.parse.quote(api_key, safe="")
        endpoint = f"{base}/models/{clean_model}:generateContent?key={safe_key}"
        headers = {
            "Content-Type": "application/json",
            "User-Agent": "MadCoderAgent/1.0",
        }
        payload = {"contents": [{"parts": [{"text": "Ping"}]}]}

        req = urllib.request.Request(
            endpoint,
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=12) as response:
            self._record_rate_limits("gemini", clean_model, getattr(response, "headers", None), status_code=response.status)
            return True, f"Google Gemini API verified for '{clean_model}' (HTTP {response.status})."

    # --------------------------------------------------------------------------
    # Direct Chat Completion Execution
    # --------------------------------------------------------------------------
    def chat_completion(
        self,
        model_id: str,
        prompt: str,
        system_prompt: str = "",
        max_tokens: int = 2048,
        timeout: int = 35,
        messages: Optional[List[Dict[str, str]]] = None,
    ) -> Tuple[bool, str]:
        """
        Executes a prompt (or multi-turn message history) against the configured custom model.
        Returns: (success: bool, response_text: str)
        """
        model = self.get_model(model_id)
        if not model:
            return False, f"Custom model '{model_id}' not found."

        provider = model.get("provider", "custom")
        model_name = model.get("model_name", "")
        api_key = model.get("api_key", "")
        api_base = model.get("api_base", "")

        chat_messages: List[Dict[str, str]] = []
        if messages:
            for msg in messages:
                role = msg.get("role", "user")
                content = msg.get("content", "")
                if role in ("user", "assistant", "system") and content:
                    chat_messages.append({"role": role, "content": content})
        if not chat_messages or chat_messages[-1].get("role") != "user":
            if prompt:
                chat_messages.append({"role": "user", "content": prompt})

        try:
            if provider == "anthropic":
                endpoint = self._resolve_anthropic_endpoint(api_base)
                headers = {
                    "Content-Type": "application/json",
                    "User-Agent": "MadCoderAgent/1.0",
                    "x-api-key": api_key,
                    "anthropic-version": "2023-06-01",
                }
                anth_msgs = [m for m in chat_messages if m["role"] in ("user", "assistant")]
                if not anth_msgs:
                    anth_msgs = [{"role": "user", "content": prompt}]
                payload: Dict[str, Any] = {
                    "model": model_name,
                    "messages": anth_msgs,
                    "max_tokens": max_tokens,
                }
                if system_prompt:
                    payload["system"] = system_prompt

                req = urllib.request.Request(endpoint, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    self._record_rate_limits(provider, model_name, getattr(resp, "headers", None), status_code=resp.status)
                    data = json.loads(resp.read().decode("utf-8"))
                    if isinstance(data.get("error"), dict):
                        return False, f"API Error: {data['error'].get('message') or data['error']}"
                    blocks = data.get("content", [])
                    out_text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
                    return True, out_text or "[Empty response from Anthropic]"

            elif provider == "gemini":
                clean_model = model_name.replace("models/", "")
                base = (api_base or SUPPORTED_PROVIDERS["gemini"]["default_base"]).rstrip("/")
                safe_key = urllib.parse.quote(api_key, safe="")
                endpoint = f"{base}/models/{clean_model}:generateContent?key={safe_key}"
                headers = {
                    "Content-Type": "application/json",
                    "User-Agent": "MadCoderAgent/1.0",
                }
                contents = []
                for m in chat_messages:
                    if m["role"] == "system":
                        continue
                    gem_role = "model" if m["role"] == "assistant" else "user"
                    contents.append({"role": gem_role, "parts": [{"text": m["content"]}]})
                if not contents:
                    contents = [{"role": "user", "parts": [{"text": prompt}]}]

                payload: Dict[str, Any] = {
                    "contents": contents,
                    "generationConfig": {"maxOutputTokens": max_tokens},
                }
                if system_prompt:
                    payload["systemInstruction"] = {"parts": [{"text": system_prompt}]}

                req = urllib.request.Request(endpoint, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    self._record_rate_limits(provider, clean_model, getattr(resp, "headers", None), status_code=resp.status)
                    data = json.loads(resp.read().decode("utf-8"))
                    if isinstance(data.get("error"), dict):
                        return False, f"API Error: {data['error'].get('message') or data['error']}"
                    cands = data.get("candidates", [])
                    if cands:
                        parts = cands[0].get("content", {}).get("parts", [])
                        out_text = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
                        if out_text:
                            return True, out_text
                        reason = cands[0].get("finishReason", "")
                        if reason and reason != "STOP":
                            return False, f"Gemini stopped with reason: {reason}"
                        return True, "[Empty response from Gemini]"
                    block_reason = (data.get("promptFeedback") or {}).get("blockReason")
                    if block_reason:
                        return False, f"Gemini blocked prompt ({block_reason})."
                    return False, "Gemini returned no candidates."

            else:
                # OpenAI-compatible format
                base = self._resolve_openai_base(provider, api_base)
                endpoint = f"{base}/chat/completions"

                api_model = self._normalize_api_model(provider, model_name)
                headers = self._build_openai_headers(provider, api_key)

                oai_messages: List[Dict[str, str]] = []
                if system_prompt and not any(m["role"] == "system" for m in chat_messages):
                    oai_messages.append({"role": "system", "content": system_prompt})
                oai_messages.extend(chat_messages)

                def _do_chat(token_key: str) -> Dict[str, Any]:
                    payload = {
                        "model": api_model,
                        "messages": oai_messages,
                        token_key: max_tokens,
                    }
                    req = urllib.request.Request(
                        endpoint, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST"
                    )
                    with urllib.request.urlopen(req, timeout=timeout) as resp:
                        self._record_rate_limits(provider, model_name, getattr(resp, "headers", None), status_code=resp.status)
                        return json.loads(resp.read().decode("utf-8"))

                try:
                    data = _do_chat("max_tokens")
                except urllib.error.HTTPError as e:
                    err_body = e.read().decode("utf-8", errors="replace") if e.fp else ""
                    if e.code == 400 and ("max_completion_tokens" in err_body or "unsupported_parameter" in err_body):
                        data = _do_chat("max_completion_tokens")
                    else:
                        msg = self._extract_error_message(err_body, str(e))
                        self._record_rate_limits(provider, model_name, getattr(e, "headers", None), status_code=e.code, error_msg=msg)
                        return False, f"API Error (HTTP {e.code}): {msg}"

                return self._extract_openai_text(data)

        except urllib.error.HTTPError as e:
            try:
                err_body = e.read().decode("utf-8", errors="replace") if e.fp else ""
                msg = self._extract_error_message(err_body, str(e))
            except Exception:
                msg = str(e)
            self._record_rate_limits(provider, model_name, getattr(e, "headers", None), status_code=e.code, error_msg=msg)
            return False, f"API Error (HTTP {e.code}): {msg}"
        except Exception as e:
            return False, f"Execution failed: {e}"


# Global Singleton Instance
custom_models_manager = CustomModelManager()
