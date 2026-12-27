#!/usr/bin/env python3
"""
Interactive & Automated Free AI API Tester for MadCoder Agent.
==============================================================
Tests free AI API endpoints (such as Pollinations.ai keyless endpoint),
verifies reachability, measures latency, and optionally registers the model
directly into your local MadCoder Agent configuration.
"""

import re
import sys
import time
from pathlib import Path
from core.custom_models import custom_models_manager, SUPPORTED_PROVIDERS
from bot import state


def print_header(title: str):
    print("\n" + "=" * 60)
    print(f"  {title}")
    print("=" * 60)


def test_free_pollinations(model_name: str = "openai") -> bool:
    print_header(f"Testing Free AI API (Pollinations.ai · Model: {model_name})")
    prov = "pollinations"
    base_url = SUPPORTED_PROVIDERS[prov]["default_base"]
    
    print(f"[1/5] Endpoint: {base_url}")
    print(f"      Model:    {model_name}")
    print(f"      API Key:  [None Required - 100% Free Public Tier]")
    
    # 1. Connection Ping
    print("\n[2/5] Sending Connection Verification Ping...")
    t0 = time.time()
    ok, msg = custom_models_manager.test_connection(
        provider=prov,
        model_name=model_name,
        api_key="",
        api_base=base_url,
    )
    latency = (time.time() - t0) * 1000
    if not ok:
        print(f"      ❌ Connection Failed ({latency:.1f}ms): {msg}")
        return False
    print(f"      ✓ Connection Verified! Latency: {latency:.1f}ms")
    print(f"      Status: {msg}")

    # 2. Add / Register Model
    print("\n[3/5] Registering Model in Agent System...")
    disp_name = f"Free AI ({model_name.capitalize()})"
    ok, reg_msg, entry = custom_models_manager.add_custom_model(
        name=disp_name,
        model_name=model_name,
        provider=prov,
        api_key="",
        api_base=base_url,
        description=f"Free Public AI Model ({model_name}) via Pollinations.ai",
    )
    if not ok:
        print(f"      ❌ Registration Failed: {reg_msg}")
        return False
    model_id = entry["id"]
    print(f"      ✓ Model Registered: '{entry['name']}' (ID: {model_id})")

    # 3. Live Chat Completion Query
    print("\n[4/5] Sending Live Test Prompt...")
    test_prompt = "Say 'Hello from Free AI API!' and give one fun Linux tip in 20 words or less."
    print(f"      Prompt: \"{test_prompt}\"")
    
    t1 = time.time()
    ok, reply = custom_models_manager.chat_completion(
        model_id=model_id,
        prompt=test_prompt,
        system_prompt="You are MadCoder, a helpful Linux AI assistant. Keep responses brief.",
        max_tokens=150,
    )

    # Automatic rate-limit cooldown wait for free public tier
    if not ok and ("Retry after" in reply or "402" in reply or "429" in reply):
        match = re.search(r"Retry after (\d+)s", reply, re.IGNORECASE)
        wait_s = int(match.group(1)) + 2 if match else 25
        print(f"\n      ⏳ Free tier rate-limit cooldown: waiting {wait_s}s...")
        for i in range(wait_s, 0, -1):
            print(f"\r      ⏳ Resuming in {i}s... ", end="", flush=True)
            time.sleep(1)
        print("\r      ⏳ Retrying prompt query now...          ")
        t1 = time.time()
        ok, reply = custom_models_manager.chat_completion(
            model_id=model_id,
            prompt=test_prompt,
            system_prompt="You are MadCoder, a helpful Linux AI assistant. Keep responses brief.",
            max_tokens=150,
        )

    reply_time = time.time() - t1
    if not ok:
        print(f"      ❌ Execution Failed ({reply_time:.2f}s): {reply}")
        return False
    
    print(f"      ✓ Response Received in {reply_time:.2f}s:")
    print("-" * 50)
    print(reply.strip())
    print("-" * 50)

    # 4. Agent Engine Integration Test
    print("\n[4/5] Testing Agent Engine Integration (bot.run_agy_agent)...")
    from bot import run_agy_agent
    project_dir = str(Path(__file__).resolve().parent)
    rc, bot_out, thinking, timed_out = run_agy_agent(
        "Give a 1-sentence motivational quote for a coder.",
        project_dir,
        timeout=30,
        model=model_id,
    )
    if rc != 0 and ("Retry after" in thinking or "402" in thinking or "429" in thinking):
        match = re.search(r"Retry after (\d+)s", thinking, re.IGNORECASE)
        wait_s = int(match.group(1)) + 2 if match else 25
        print(f"\n      ⏳ Rate-limit cooldown: waiting {wait_s}s for agent execution...")
        for i in range(wait_s, 0, -1):
            print(f"\r      ⏳ Resuming in {i}s... ", end="", flush=True)
            time.sleep(1)
        print("\r      ⏳ Retrying agent execution now...       ")
        rc, bot_out, thinking, timed_out = run_agy_agent(
            "Give a 1-sentence motivational quote for a coder.",
            project_dir,
            timeout=30,
            model=model_id,
        )

    if rc == 0 and not timed_out:
        print("      ✓ Agent Engine Successfully Executed Custom Model:")
        print("-" * 50)
        # Strip HTML tags for clean terminal print
        clean_out = re.sub(r"<[^>]+>", "", bot_out).strip()
        print(clean_out)
        print("-" * 50)
    else:
        print(f"      ⚠️ Agent execution returned code {rc}: {bot_out or thinking}")

    # 5. Activate in state
    print("\n[5/5] Activating in System State...")
    state.model = model_id
    state.model_name = entry["name"]
    state.save_state()
    print(f"🎉 Successfully activated '{entry['name']}' as the active agent model!")
    print(f"   Model ID: {model_id}")
    print(f"   You can now use this model in the GUI assistant and Telegram bot.\n")
    return True


def test_opencode_api(model_name: str = "opencode/deepseek-v4-pro", api_key: str = "") -> bool:
    print_header(f"Testing OpenCode AI API · Model: {model_name}")
    prov = "opencode"
    base_url = SUPPORTED_PROVIDERS[prov]["default_base"]

    print(f"[1/4] Endpoint: {base_url}")
    print(f"      Model:    {model_name}")
    print(f"      API Key:  {'Provided (' + api_key[:6] + '...)' if api_key else '[None / Free Tier]'}")

    print("\n[2/4] Sending Connection Verification Ping...")
    t0 = time.time()
    ok, msg = custom_models_manager.test_connection(
        provider=prov,
        model_name=model_name,
        api_key=api_key,
        api_base=base_url,
    )
    latency = (time.time() - t0) * 1000
    if not ok:
        print(f"      ❌ Connection Failed ({latency:.1f}ms): {msg}")
        return False
    print(f"      ✓ Connection Verified! Latency: {latency:.1f}ms")
    print(f"      Status: {msg}")

    print("\n[3/4] Registering OpenCode Model in Agent System...")
    disp_name = f"OpenCode AI ({model_name.replace('opencode/', '')})"
    ok, reg_msg, entry = custom_models_manager.add_custom_model(
        name=disp_name,
        model_name=model_name,
        provider=prov,
        api_key=api_key,
        api_base=base_url,
        description=f"OpenCode AI Model ({model_name}) via OpenCode Zen API",
    )
    if not ok:
        print(f"      ❌ Registration Failed: {reg_msg}")
        return False
    model_id = entry["id"]
    print(f"      ✓ Model Registered: '{entry['name']}' (ID: {model_id})")

    print("\n[4/4] Sending Test Prompt...")
    test_prompt = "Say 'Hello from OpenCode AI API!' and give one key coding tip in 20 words or less."
    t1 = time.time()
    ok, reply = custom_models_manager.chat_completion(
        model_id=model_id,
        prompt=test_prompt,
        system_prompt="You are an expert AI code assistant. Keep replies brief.",
        max_tokens=150,
    )
    reply_time = time.time() - t1
    if not ok:
        print(f"      ❌ Execution Failed ({reply_time:.2f}s): {reply}")
        return False

    print(f"      ✓ Response Received in {reply_time:.2f}s:")
    print("-" * 50)
    print(reply.strip())
    print("-" * 50)
    return True


def main():
    target = sys.argv[1].lower() if len(sys.argv) > 1 else "pollinations"
    if target == "opencode":
        model = sys.argv[2] if len(sys.argv) > 2 else "opencode/deepseek-v4-pro"
        key = sys.argv[3] if len(sys.argv) > 3 else ""
        success = test_opencode_api(model_name=model, api_key=key)
    else:
        model = target if target != "pollinations" else (sys.argv[2] if len(sys.argv) > 2 else "openai")
        success = test_free_pollinations(model_name=model)
    sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()
