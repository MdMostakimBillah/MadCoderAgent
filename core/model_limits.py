#!/usr/bin/env python3
"""
core.model_limits - Live Model Quota & Rate Limit Fetcher
=========================================================
Fetches, normalizes, and caches real-time model limits and remaining quotas across:
1. Google Antigravity CLI (`agy usage --json`) — 5-hour & weekly remaining % + reset timers
2. OpenRouter (`/api/v1/key`) — credit limit, remaining balance, usage, free-tier status
3. Google Gemini API (`/models/<id>`) — context/output token limits + rate-limit status
4. Ollama Local (`/api/tags`) — local availability & free unlimited status
5. OpenAI-compatible & Anthropic APIs — live HTTP rate-limit headers
   (`x-ratelimit-*`, `anthropic-ratelimit-*`, `retry-after`) captured automatically
   on API calls/tests or probed on demand.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

from core.config import (
    BASE_DIR,
    DATA_DIR,
    BUILTIN_MODELS,
    get_extended_env,
    invalidate_agy_model_cache,
    parse_agy_models_output,
    refresh_builtin_models_from_agy,
    set_builtin_models,
)

logger = logging.getLogger("ModelLimits")

LIMITS_CACHE_FILE = DATA_DIR / ".agent_model_limits.json"


def _parse_iso_reset(reset_str: str) -> str:
    """Formats an ISO-8601 UTC timestamp into a concise local reset countdown/time."""
    raw = (reset_str or "").strip()
    if not raw:
        return ""
    try:
        iso = raw[:-1] + "+00:00" if raw.endswith("Z") else raw
        dt = datetime.fromisoformat(iso)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        now = datetime.now(timezone.utc)
        diff = (dt - now).total_seconds()
        local_dt = dt.astimezone()
        local_str = local_dt.strftime("%b %d %H:%M")
        if diff <= 0:
            return f"resetting now ({local_str})"
        mins = int(diff // 60)
        hours = mins // 60
        days = hours // 24
        if days >= 1:
            rem_h = hours % 24
            return f"in {days}d {rem_h}h ({local_str})"
        if hours >= 1:
            rem_m = mins % 60
            return f"in {hours}h {rem_m}m ({local_dt.strftime('%H:%M')})"
        return f"in {max(1, mins)}m ({local_dt.strftime('%H:%M')})"
    except Exception:
        return raw


def _format_compact_num(val: Any) -> str:
    """Formats integer/float limits concisely (e.g. 120000 -> 120K, 1048576 -> 1M)."""
    try:
        num = float(val)
    except (TypeError, ValueError):
        return str(val or "")
    if num >= 1_000_000:
        s = f"{num / 1_000_000:.1f}".rstrip("0").rstrip(".")
        return f"{s}M"
    if num >= 1_000:
        s = f"{num / 1_000:.1f}".rstrip("0").rstrip(".")
        return f"{s}K"
    if num.is_integer():
        return str(int(num))
    return f"{num:.2f}"


def _ascii_bar(pct: float, width: int = 12) -> str:
    """Renders a compact ASCII progress bar for remaining quota percentage."""
    clamped = max(0.0, min(100.0, float(pct)))
    filled = int(round((clamped / 100.0) * width))
    return "█" * filled + "░" * (width - filled)


def _extract_json_object(raw_text: str) -> Optional[Dict[str, Any]]:
    """Extracts the first valid JSON object from CLI stdout (ignoring ANSI spinners)."""
    clean = re.sub(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])", "", raw_text or "")
    for line in clean.splitlines():
        s = line.strip()
        if s.startswith("{") and s.endswith("}"):
            try:
                parsed = json.loads(s)
                if isinstance(parsed, dict):
                    return parsed
            except Exception:
                pass
    idx = clean.find("{")
    if idx != -1:
        try:
            parsed = json.loads(clean[idx:])
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            pass
    return None


class ModelLimitFetcher:
    """Fetches, tracks, and formats model limits for Antigravity and external AI APIs."""

    def __init__(self, cache_path: Path = LIMITS_CACHE_FILE):
        self.cache_path = cache_path
        self._lock = threading.RLock()
        self._agy_cache: Dict[str, Any] = {}
        self._agy_by_email: Dict[str, Dict[str, Any]] = {}
        self._agy_fetched_at: float = 0.0
        self._agy_switch_epoch: int = 0
        self._provider_limits: Dict[str, Dict[str, Any]] = {}
        self._model_headers: Dict[str, Dict[str, Any]] = {}
        self._load_cache()

    @staticmethod
    def _norm_email(email: str) -> str:
        return (email or "").strip().lower()

    def _load_cache(self) -> None:
        if not self.cache_path.exists():
            return
        try:
            with open(self.cache_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                self._agy_cache = data.get("agy", {}) or {}
                raw_by_email = data.get("agy_by_email", {}) or {}
                if isinstance(raw_by_email, dict):
                    self._agy_by_email = {
                        self._norm_email(k): v
                        for k, v in raw_by_email.items()
                        if k and isinstance(v, dict)
                    }
                if self._agy_cache.get("email") and self._agy_cache.get("groups"):
                    ek = self._norm_email(self._agy_cache["email"])
                    if ek and ek not in self._agy_by_email:
                        self._agy_by_email[ek] = dict(self._agy_cache)
                self._agy_fetched_at = float(data.get("agy_fetched_at", 0.0) or 0.0)
                self._provider_limits = data.get("providers", {}) or {}
                self._model_headers = data.get("model_headers", {}) or {}
        except Exception:
            pass

    def _save_cache(self) -> None:
        try:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "agy": self._agy_cache,
                "agy_by_email": self._agy_by_email,
                "agy_fetched_at": self._agy_fetched_at,
                "providers": self._provider_limits,
                "model_headers": self._model_headers,
                "updated_at": time.time(),
            }
            tmp = tempfile.NamedTemporaryFile(
                "w", dir=self.cache_path.parent, delete=False, encoding="utf-8"
            )
            json.dump(payload, tmp, indent=2)
            tmp.close()
            os.replace(tmp.name, self.cache_path)
            os.chmod(self.cache_path, 0o600)
        except Exception:
            pass

    @staticmethod
    def _normalize_models_list(models: Any) -> List[Dict[str, str]]:
        """Normalizes tuples or dicts into [{'id', 'name', 'description'}, ...] without dropping entries."""
        out: List[Dict[str, str]] = []
        seen = set()
        for item in models or []:
            if isinstance(item, dict):
                mid = str(item.get("id") or "").strip()
                mname = str(item.get("name") or mid).strip()
                mdesc = str(item.get("description") or "").strip()
            elif isinstance(item, (tuple, list)) and len(item) >= 2:
                mid = str(item[0] or "").strip()
                mname = str(item[1] or mid).strip()
                mdesc = str(item[2] or "").strip() if len(item) > 2 else ""
            else:
                continue
            if not mid or mid in seen:
                continue
            seen.add(mid)
            out.append({"id": mid, "name": mname, "description": mdesc})
        return out

    @staticmethod
    def _extract_models_from_groups(groups: List[Dict[str, Any]]) -> List[Dict[str, str]]:
        """Extracts model family names from `agy usage --json` group descriptions as fallback."""
        out: List[Dict[str, str]] = []
        seen = set()
        for grp in groups or []:
            if not isinstance(grp, dict):
                continue
            gname = str(grp.get("name") or "").strip()
            desc = str(grp.get("description") or "").strip()
            m = re.search(r"Models(?:\s+within\s+this\s+group)?\s*:\s*(.+)$", desc, re.IGNORECASE)
            if not m:
                continue
            raw_list = m.group(1).strip().rstrip(".")
            for part in raw_list.split(","):
                name = part.strip()
                if not name:
                    continue
                key = name.lower()
                if key in seen:
                    continue
                seen.add(key)
                slug = re.sub(r"[^a-z0-9]+", "-", key).strip("-")
                out.append({
                    "id": slug,
                    "name": name,
                    "description": gname or "Antigravity model group",
                    "inferred": True,
                })
        return out

    def record_account_models(self, email: str, models: Any) -> None:
        """Stores all available Antigravity models for a specific Google account."""
        key = self._norm_email(email)
        norm_models = self._normalize_models_list(models)
        if not key or not norm_models:
            return
        now = time.time()
        with self._lock:
            existing = dict(self._agy_by_email.get(key) or {})
            if not existing:
                existing = {
                    "installed": True,
                    "logged_in": True,
                    "email": (email or "").strip(),
                    "status": "ok",
                    "groups": [],
                }
            existing["models"] = norm_models
            existing["models_fetched_at"] = now
            self._agy_by_email[key] = existing
            if self._norm_email(self._agy_cache.get("email", "")) == key:
                self._agy_cache["models"] = list(norm_models)
                self._agy_cache["models_fetched_at"] = now
            self._save_cache()

    def get_account_models(self, email: str, include_group_fallback: bool = True) -> List[Dict[str, str]]:
        """Returns all known available models for a specific account."""
        entry = self.get_account_limits(email)
        stored = self._normalize_models_list(entry.get("models") or [])
        groups = entry.get("groups") or []
        if stored:
            if include_group_fallback and groups:
                # If usage groups list any extra model family not represented in stored models, include it
                stored_hay = " ".join(f"{m['id']} {m['name']}".lower() for m in stored)
                for inferred in self._extract_models_from_groups(groups):
                    iname = inferred["name"].lower()
                    if iname not in stored_hay:
                        stored.append(inferred)
            return stored
        if include_group_fallback and groups:
            return self._extract_models_from_groups(groups)
        return []

    def get_account_limits(self, email: str) -> Dict[str, Any]:
        """Returns the last fetched Antigravity quota payload for a specific email."""
        key = self._norm_email(email)
        if not key:
            return {}
        with self._lock:
            entry = self._agy_by_email.get(key)
            if entry:
                return dict(entry)
            if self._norm_email(self._agy_cache.get("email", "")) == key:
                return dict(self._agy_cache)
        return {}

    @staticmethod
    def _format_group_buckets_compact(grp: Dict[str, Any]) -> str:
        buckets = grp.get("buckets") or []
        parts: List[str] = []
        for b in buckets:
            win = str(b.get("window") or b.get("name", ""))
            pct = int(round(float(b.get("remaining_pct", 100.0))))
            short_w = "5h" if "5h" in win.lower() else ("wk" if "week" in win.lower() else win[:6])
            parts.append(f"{short_w} {pct}%")
        if parts:
            return " · ".join(parts)
        min_pct = grp.get("min_remaining_pct")
        if min_pct is not None:
            return f"{int(round(float(min_pct)))}% left"
        return ""

    @classmethod
    def summarize_agy_data(cls, agy_data: Dict[str, Any]) -> str:
        """Builds a compact human-readable quota summary across all model groups."""
        if not isinstance(agy_data, dict):
            return ""
        groups = agy_data.get("groups") or []
        if not groups:
            return ""
        if len(groups) == 1:
            return cls._format_group_buckets_compact(groups[0])
        group_summaries: List[str] = []
        for grp in groups:
            if not isinstance(grp, dict):
                continue
            bucket_str = cls._format_group_buckets_compact(grp)
            if not bucket_str:
                continue
            gname = str(grp.get("name") or "Models").strip()
            short_g = re.sub(r"\s+models$", "", gname, flags=re.IGNORECASE).strip() or gname
            group_summaries.append(f"{short_g}: {bucket_str}")
        return " | ".join(group_summaries)

    def on_active_account_switched(self, email: str) -> None:
        """Clears stale previous-account limits immediately when active Google account changes."""
        clean_email = (email or "").strip()
        key = self._norm_email(clean_email)
        invalidate_agy_model_cache()
        with self._lock:
            installed = bool(self._agy_cache.get("installed", True))
            # Bump epoch so any older in-flight fetch cannot overwrite the new account's cache
            self._agy_switch_epoch += 1
            # Force next fetch_agy_limits(...) to hit live CLI rather than stale TTL cache
            self._agy_fetched_at = 0.0
            cached_models = (self._agy_by_email.get(key) or {}).get("models") if key else None
            if not key:
                self._agy_cache = {
                    "installed": installed,
                    "logged_in": False,
                    "email": "",
                    "status": "logged_out",
                    "message": "Not signed in to Antigravity. Click 'Sign in with Google' or run /login.",
                    "groups": [],
                    "models": [],
                    "fetched_at": 0.0,
                }
            else:
                self._agy_cache = {
                    "installed": installed,
                    "logged_in": True,
                    "email": clean_email,
                    "status": "pending",
                    "message": f"Fetching live quota for {clean_email}...",
                    "groups": [],
                    "models": list(cached_models or []),
                    "fetched_at": 0.0,
                }
            self._save_cache()
        if cached_models:
            tuples = [(m["id"], m["name"], m.get("description", "")) for m in self._normalize_models_list(cached_models)]
            if tuples:
                set_builtin_models(tuples, account_email=clean_email)

    # ------------------------------------------------------------------
    # 1. Antigravity CLI (`agy usage --json`) Live Quota Fetcher
    # ------------------------------------------------------------------
    def fetch_agy_limits(
        self,
        force: bool = False,
        ttl_seconds: float = 60.0,
        timeout: float = 15.0,
        account_mgr: Any = None,
    ) -> Dict[str, Any]:
        """Fetches live quota usage from `agy usage --json`."""
        now = time.time()
        expected_email = ""
        if account_mgr and hasattr(account_mgr, "get_active_email"):
            try:
                expected_email = (account_mgr.get_active_email() or "").strip()
            except Exception:
                expected_email = ""
        expected_key = self._norm_email(expected_email)

        with self._lock:
            start_epoch = self._agy_switch_epoch
            cached_key = self._norm_email(self._agy_cache.get("email", ""))
            email_matches = (not expected_key) or (cached_key == expected_key)
            if (
                not force
                and email_matches
                and self._agy_cache
                and self._agy_cache.get("status") not in ("pending", "error", "timeout", "mismatch")
                and self._agy_fetched_at
                and (now - self._agy_fetched_at) < ttl_seconds
            ):
                return dict(self._agy_cache)

        agy_bin = shutil.which("agy") or os.path.expanduser("~/.local/bin/agy")
        if not agy_bin or not os.path.exists(agy_bin):
            res = {
                "installed": False,
                "logged_in": False,
                "email": "",
                "status": "not_installed",
                "message": "Antigravity CLI (agy) is not installed. Use any AI API key below!",
                "groups": [],
                "fetched_at": now,
            }
            with self._lock:
                if self._agy_switch_epoch != start_epoch:
                    return res
                self._agy_cache = res
                self._agy_fetched_at = now
                self._save_cache()
            return res

        # Check login status quickly if possible
        email = ""
        logged_in = True
        try:
            st_proc = subprocess.run(
                [agy_bin, "login", "--status"],
                capture_output=True,
                text=True,
                timeout=6.0,
                env=get_extended_env(),
            )
            st_out = ((st_proc.stdout or "") + "\n" + (st_proc.stderr or "")).strip()
            if st_proc.returncode != 0:
                logged_in = False
            m_em = re.search(r"([a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,})", st_out)
            if m_em:
                email = m_em.group(1)
        except Exception:
            pass

        if not logged_in:
            res = {
                "installed": True,
                "logged_in": False,
                "email": email,
                "status": "logged_out",
                "message": "Not signed in to Antigravity. Click 'Sign in with Google' or run /login.",
                "groups": [],
                "fetched_at": now,
            }
            with self._lock:
                if self._agy_switch_epoch != start_epoch:
                    return res
                self._agy_cache = res
                self._agy_fetched_at = now
                self._save_cache()
            return res

        if expected_key and email and self._norm_email(email) != expected_key:
            res = {
                "installed": True,
                "logged_in": True,
                "email": email,
                "expected_email": expected_email,
                "status": "mismatch",
                "message": f"Antigravity CLI is signed in as {email} (expected {expected_email}). Re-switch or sign in.",
                "groups": [],
                "fetched_at": now,
            }
            with self._lock:
                if self._agy_switch_epoch != start_epoch:
                    return res
                self._agy_cache = res
                self._agy_fetched_at = 0.0
                self._save_cache()
            return res

        try:
            proc = subprocess.run(
                [agy_bin, "usage", "--json"],
                capture_output=True,
                text=True,
                timeout=timeout,
                env=get_extended_env(),
            )
            raw_out = (proc.stdout or "") + "\n" + (proc.stderr or "")
            parsed = _extract_json_object(raw_out)

            if not parsed:
                low = raw_out.lower()
                is_auth_err = any(k in low for k in ("not signed in", "login", "unauthorized", "authenticate"))
                res = {
                    "installed": True,
                    "logged_in": not is_auth_err,
                    "email": email,
                    "status": "logged_out" if is_auth_err else "error",
                    "message": (raw_out.strip() or "Could not parse `agy usage --json` output.")[:200],
                    "groups": [],
                    "fetched_at": now,
                }
                with self._lock:
                    if self._agy_switch_epoch != start_epoch:
                        return res
                    self._agy_cache = res
                    self._agy_fetched_at = now
                return res

            cmd_data = (parsed.get("command") or {}).get("data") or {}
            raw_groups = cmd_data.get("groups") or []
            norm_groups: List[Dict[str, Any]] = []

            for grp in raw_groups:
                if not isinstance(grp, dict):
                    continue
                g_name = str(grp.get("name") or "Antigravity Models")
                g_desc = str(grp.get("description") or "")
                buckets_out: List[Dict[str, Any]] = []
                min_frac: Optional[float] = None
                for b in grp.get("buckets") or []:
                    if not isinstance(b, dict):
                        continue
                    try:
                        frac = float(b.get("remaining_fraction", 1.0))
                    except (TypeError, ValueError):
                        frac = 1.0
                    frac = max(0.0, min(1.0, frac))
                    if min_frac is None or frac < min_frac:
                        min_frac = frac
                    pct = round(frac * 100.0, 1)
                    reset_iso = str(b.get("reset_time") or "")
                    buckets_out.append({
                        "id": str(b.get("id") or ""),
                        "name": str(b.get("name") or ""),
                        "window": str(b.get("window") or ""),
                        "remaining_fraction": frac,
                        "remaining_pct": pct,
                        "reset_time": reset_iso,
                        "reset_human": _parse_iso_reset(reset_iso),
                        "description": str(b.get("description") or ""),
                    })

                norm_groups.append({
                    "name": g_name,
                    "description": g_desc,
                    "min_remaining_pct": round((min_frac if min_frac is not None else 1.0) * 100.0, 1),
                    "buckets": buckets_out,
                })

            res_email = email or expected_email
            res = {
                "installed": True,
                "logged_in": True,
                "email": res_email,
                "status": "ok",
                "message": str(cmd_data.get("description") or "Live Antigravity quota fetched."),
                "groups": norm_groups,
                "fetched_at": now,
            }

            with self._lock:
                if self._agy_switch_epoch != start_epoch:
                    return res
                if res_email:
                    prev_entry = self._agy_by_email.get(self._norm_email(res_email)) or {}
                    if prev_entry.get("models"):
                        res["models"] = list(prev_entry["models"])
                        res["models_fetched_at"] = prev_entry.get("models_fetched_at", 0.0)
                    self._agy_by_email[self._norm_email(res_email)] = dict(res)
                self._agy_cache = res
                self._agy_fetched_at = now
                self._save_cache()

            if account_mgr and res["email"]:
                self._sync_agy_to_account_manager(account_mgr, res["email"], norm_groups)

            return res

        except subprocess.TimeoutExpired:
            fallback_groups = []
            with self._lock:
                if not expected_key or self._norm_email(self._agy_cache.get("email", "")) == expected_key:
                    fallback_groups = self._agy_cache.get("groups", [])
            return {
                "installed": True,
                "logged_in": logged_in,
                "email": email or expected_email,
                "status": "timeout",
                "message": "Timed out fetching live quota from `agy usage --json`.",
                "groups": fallback_groups,
                "fetched_at": now,
            }
        except Exception as e:
            fallback_groups = []
            with self._lock:
                if not expected_key or self._norm_email(self._agy_cache.get("email", "")) == expected_key:
                    fallback_groups = self._agy_cache.get("groups", [])
            return {
                "installed": True,
                "logged_in": logged_in,
                "email": email or expected_email,
                "status": "error",
                "message": f"Failed to fetch Antigravity quota: {str(e)[:140]}",
                "groups": fallback_groups,
                "fetched_at": now,
            }

    @staticmethod
    def _match_agy_group(model_id: str, display_name: str, groups: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        if not groups:
            return None
        hay_m = f"{model_id} {display_name}".lower()
        base_name = re.sub(r"\s*\([^)]*\)\s*$", "", display_name or "").strip().lower()
        for grp in groups:
            grp_hay = f"{grp.get('name', '')} {grp.get('description', '')}".lower()
            if base_name and len(base_name) >= 3 and base_name in grp_hay:
                return grp
            for kw in (
                "gemini", "helium", "hydrogen", "neon", "carbon", "argon",
                "claude", "sonnet", "opus", "haiku",
                "gpt", "openai", "o1", "o3", "o4",
                "deepseek", "llama", "qwen", "grok",
            ):
                if kw in hay_m and kw in grp_hay:
                    return grp
        if len(groups) == 1:
            return groups[0]
        return None

    def _sync_agy_to_account_manager(
        self, account_mgr: Any, email: str, groups: List[Dict[str, Any]]
    ) -> None:
        """Synchronizes live `agy usage` exhaustion back into local account_mgr flags."""
        try:
            for mid, mname, _ in BUILTIN_MODELS:
                grp = self._match_agy_group(mid, mname, groups)
                if not grp:
                    continue
                min_pct = float(grp.get("min_remaining_pct", 100.0))
                if min_pct <= 0.0:
                    account_mgr.mark_model_quota_exceeded(email, mid, f"{grp.get('name', 'Model')} limit reached (0%)")
                elif account_mgr.is_model_quota_exceeded(email, mid):
                    account_mgr.clear_model_quota(email, mid)
        except Exception:
            pass

    # ------------------------------------------------------------------
    # 2. HTTP Rate-Limit Header Recorder (OpenAI, Groq, Anthropic, etc.)
    # ------------------------------------------------------------------
    @staticmethod
    def _headers_to_lower_dict(headers: Any) -> Dict[str, str]:
        if not headers:
            return {}
        out: Dict[str, str] = {}
        try:
            items = headers.items() if hasattr(headers, "items") else dict(headers).items()
            for k, v in items:
                if k:
                    out[str(k).lower().strip()] = str(v).strip()
        except Exception:
            pass
        return out

    def record_http_headers(
        self,
        provider: str,
        model_name: str,
        headers: Optional[Mapping[str, str]] = None,
        status_code: int = 200,
        error_msg: str = "",
    ) -> Dict[str, Any]:
        """Captures rate-limit headers from any API call or HTTPError response."""
        clean_prov = (provider or "custom").lower().strip()
        clean_model = (model_name or "").strip()
        h = self._headers_to_lower_dict(headers)

        req_limit = h.get("x-ratelimit-limit-requests") or h.get("anthropic-ratelimit-requests-limit") or ""
        req_rem = h.get("x-ratelimit-remaining-requests") or h.get("anthropic-ratelimit-requests-remaining") or ""
        req_reset = h.get("x-ratelimit-reset-requests") or h.get("anthropic-ratelimit-requests-reset") or ""

        tok_limit = h.get("x-ratelimit-limit-tokens") or h.get("anthropic-ratelimit-tokens-limit") or ""
        tok_rem = h.get("x-ratelimit-remaining-tokens") or h.get("anthropic-ratelimit-tokens-remaining") or ""
        tok_reset = h.get("x-ratelimit-reset-tokens") or h.get("anthropic-ratelimit-tokens-reset") or ""

        retry_after = h.get("retry-after") or ""

        has_rl = any([req_limit, req_rem, tok_limit, tok_rem, retry_after]) or status_code == 429
        if not has_rl and status_code < 400:
            return {}

        min_pct: Optional[float] = None
        for rem_s, lim_s in ((req_rem, req_limit), (tok_rem, tok_limit)):
            try:
                rem_f = float(rem_s)
                lim_f = float(lim_s)
                if lim_f > 0:
                    pct = max(0.0, min(100.0, (rem_f / lim_f) * 100.0))
                    if min_pct is None or pct < min_pct:
                        min_pct = pct
            except (TypeError, ValueError):
                pass

        if status_code == 429:
            min_pct = 0.0

        parts: List[str] = []
        if status_code == 429:
            parts.append(f"RATE LIMIT (retry {retry_after}s)" if retry_after else "RATE LIMIT (429)")
        if req_rem or req_limit:
            parts.append(f"Req {req_rem or '?'}/{req_limit or '?'}")
        if tok_rem or tok_limit:
            parts.append(f"Tok {_format_compact_num(tok_rem) if tok_rem else '?'}/{_format_compact_num(tok_limit) if tok_limit else '?'}")
        if retry_after and status_code != 429:
            parts.append(f"Retry {retry_after}s")

        entry = {
            "provider": clean_prov,
            "model_name": clean_model,
            "status_code": status_code,
            "requests_limit": req_limit,
            "requests_remaining": req_rem,
            "requests_reset": req_reset,
            "tokens_limit": tok_limit,
            "tokens_remaining": tok_rem,
            "tokens_reset": tok_reset,
            "retry_after": retry_after,
            "remaining_pct": round(min_pct, 1) if min_pct is not None else None,
            "summary": " • ".join(parts) if parts else error_msg[:100],
            "is_exhausted": status_code == 429 or (min_pct is not None and min_pct <= 0.0),
            "updated_at": time.time(),
        }

        key = f"{clean_prov}::{clean_model}" if clean_model else clean_prov
        with self._lock:
            self._model_headers[key] = entry
            self._provider_limits.setdefault(clean_prov, {})
            if clean_model:
                self._provider_limits[clean_prov].setdefault("models", {})[clean_model] = entry
            self._save_cache()
        return entry

    # ------------------------------------------------------------------
    # 3. External Provider Live Limit / Credit Fetchers
    # ------------------------------------------------------------------
    def fetch_provider_limits(
        self,
        provider: str,
        api_key: str = "",
        api_base: str = "",
        model_name: str = "",
        timeout: int = 10,
        probe_ping: bool = False,
    ) -> Dict[str, Any]:
        """Fetches live limits/credits/context window for an external AI provider."""
        clean_prov = (provider or "custom").lower().strip()
        clean_key = (api_key or "").strip()
        now = time.time()

        result: Dict[str, Any] = {
            "provider": clean_prov,
            "status": "ok",
            "badge": "",
            "summary": "",
            "remaining_pct": None,
            "is_free": clean_prov in ("pollinations", "ollama"),
            "is_exhausted": False,
            "details": {},
            "fetched_at": now,
        }

        try:
            if clean_prov == "openrouter":
                base = (api_base or "https://openrouter.ai/api/v1").strip().rstrip("/")
                if not clean_key:
                    result["status"] = "no_key"
                    result["badge"] = "NO KEY"
                    result["summary"] = "Add OpenRouter API key to check credit balance"
                else:
                    data_obj = None
                    for ep in (f"{base}/key", f"{base}/auth/key"):
                        try:
                            req = urllib.request.Request(
                                ep,
                                headers={
                                    "Authorization": f"Bearer {clean_key}",
                                    "User-Agent": "MadCoderAgent/1.0",
                                },
                                method="GET",
                            )
                            with urllib.request.urlopen(req, timeout=timeout) as resp:
                                raw = json.loads(resp.read().decode("utf-8"))
                            data_obj = raw.get("data") if isinstance(raw, dict) and "data" in raw else raw
                            if isinstance(data_obj, dict):
                                break
                        except urllib.error.HTTPError as he:
                            if he.code in (401, 403):
                                raise
                            continue
                    if isinstance(data_obj, dict):
                        lim = data_obj.get("limit")
                        rem = data_obj.get("limit_remaining")
                        usage = data_obj.get("usage")
                        is_free_tier = bool(data_obj.get("is_free_tier", False))
                        rl = data_obj.get("rate_limit") or {}
                        rl_str = ""
                        if isinstance(rl, dict) and rl.get("requests"):
                            rl_str = f"{rl['requests']} req/{rl.get('interval', 'min')}"
                        if lim is not None and rem is not None and float(lim) > 0:
                            lim_f = float(lim)
                            rem_f = max(0.0, float(rem))
                            pct = round((rem_f / lim_f) * 100.0, 1)
                            result["remaining_pct"] = pct
                            result["is_exhausted"] = rem_f <= 0
                            result["badge"] = f"${rem_f:.2f} / ${lim_f:.2f}"
                            result["summary"] = f"Credits remaining: ${rem_f:.2f} of ${lim_f:.2f} ({pct}%)"
                            if rl_str:
                                result["summary"] += f" • {rl_str}"
                        elif is_free_tier:
                            result["is_free"] = True
                            result["badge"] = "FREE TIER"
                            used_s = f"${float(usage):.3f} used" if usage is not None else "Free tier"
                            result["summary"] = f"OpenRouter Free Tier ({used_s})" + (f" • {rl_str}" if rl_str else "")
                        else:
                            used_s = f"${float(usage):.3f} used" if usage is not None else "Active"
                            result["badge"] = used_s
                            result["summary"] = f"OpenRouter {used_s} (No spend cap)" + (f" • {rl_str}" if rl_str else "")
                        result["details"] = data_obj

            elif clean_prov == "gemini":
                base = (api_base or "https://generativelanguage.googleapis.com/v1beta").strip().rstrip("/")
                if not clean_key:
                    result["status"] = "no_key"
                    result["badge"] = "NO KEY"
                    result["summary"] = "Add Gemini API key to fetch model token limits"
                else:
                    target_m = (model_name or "gemini-2.5-flash").replace("models/", "").strip()
                    safe_key = urllib.parse.quote(clean_key, safe="")
                    req = urllib.request.Request(
                        f"{base}/models/{target_m}?key={safe_key}",
                        headers={"User-Agent": "MadCoderAgent/1.0"},
                    )
                    with urllib.request.urlopen(req, timeout=timeout) as resp:
                        mdata = json.loads(resp.read().decode("utf-8"))
                    in_lim = mdata.get("inputTokenLimit")
                    out_lim = mdata.get("outputTokenLimit")
                    parts = []
                    if in_lim:
                        parts.append(f"{_format_compact_num(in_lim)} ctx")
                    if out_lim:
                        parts.append(f"{_format_compact_num(out_lim)} out")
                    result["badge"] = " · ".join(parts) if parts else "READY"
                    result["summary"] = f"Gemini {target_m}: " + (" • ".join(parts) if parts else "API Active")
                    result["details"] = {"inputTokenLimit": in_lim, "outputTokenLimit": out_lim}

            elif clean_prov == "ollama":
                root = (api_base or "http://localhost:11434").strip().rstrip("/")
                if root.endswith("/v1"):
                    root = root[:-3]
                req = urllib.request.Request(f"{root}/api/tags", headers={"User-Agent": "MadCoderAgent/1.0"})
                with urllib.request.urlopen(req, timeout=min(timeout, 5)) as resp:
                    tdata = json.loads(resp.read().decode("utf-8"))
                count = len(tdata.get("models") or [])
                result["is_free"] = True
                result["remaining_pct"] = 100.0
                result["badge"] = f"LOCAL • {count} models"
                result["summary"] = f"Ollama local server online ({count} models, unlimited)"

            elif clean_prov == "pollinations":
                result["is_free"] = True
                result["remaining_pct"] = 100.0
                result["badge"] = "100% FREE"
                result["summary"] = "Pollinations AI public keyless endpoint (Free)"

            else:
                # Check if we already captured rate-limit headers for this provider/model
                cached_hdr = self._find_cached_header(clean_prov, model_name)
                if probe_ping and (clean_key or clean_prov in ("opencode", "ollama", "pollinations")) and model_name:
                    from core.custom_models import custom_models_manager
                    ok, ping_msg = custom_models_manager.test_connection(
                        clean_prov, model_name, clean_key, api_base or None
                    )
                    cached_hdr = self._find_cached_header(clean_prov, model_name)
                    if not ok and not cached_hdr:
                        result["status"] = "error"
                        result["badge"] = "ERR"
                        result["summary"] = ping_msg[:140]
                if cached_hdr:
                    result["remaining_pct"] = cached_hdr.get("remaining_pct")
                    result["is_exhausted"] = bool(cached_hdr.get("is_exhausted", False))
                    result["badge"] = cached_hdr.get("summary") or "ACTIVE"
                    result["summary"] = cached_hdr.get("summary") or "Rate limits tracked"
                    result["details"] = cached_hdr
                elif not result["summary"]:
                    result["badge"] = "READY" if clean_key else "NO KEY"
                    result["summary"] = (
                        "Configured • Rate-limit headers appear after first ping/request"
                        if clean_key
                        else "Add API key to inspect rate limits"
                    )

        except urllib.error.HTTPError as e:
            self.record_http_headers(clean_prov, model_name, getattr(e, "headers", None), status_code=e.code)
            result["status"] = "rate_limited" if e.code == 429 else "error"
            result["is_exhausted"] = (e.code == 429)
            result["remaining_pct"] = 0.0 if e.code == 429 else None
            result["badge"] = "RATE LIMIT" if e.code == 429 else f"HTTP {e.code}"
            result["summary"] = f"HTTP {e.code} while checking {clean_prov} limits"
        except Exception as e:
            result["status"] = "error"
            result["badge"] = "OFFLINE" if clean_prov == "ollama" else "UNAVAILABLE"
            result["summary"] = f"Could not reach {clean_prov}: {str(e)[:100]}"

        with self._lock:
            existing = self._provider_limits.get(clean_prov, {})
            models_sub = existing.get("models", {})
            result["models"] = models_sub
            self._provider_limits[clean_prov] = result
            self._save_cache()

        return result

    def _find_cached_header(self, provider: str, model_name: str = "") -> Optional[Dict[str, Any]]:
        with self._lock:
            if model_name:
                exact = self._model_headers.get(f"{provider}::{model_name}")
                if exact:
                    return exact
            prefix = f"{provider}::"
            for k, v in self._model_headers.items():
                if k == provider or k.startswith(prefix):
                    return v
        return None

    # ------------------------------------------------------------------
    # 4. Unified Fetch-All & Model Lookup
    # ------------------------------------------------------------------
    def _parse_agy_usage_groups(self, parsed: Dict[str, Any]) -> Tuple[str, List[Dict[str, Any]]]:
        cmd_data = (parsed.get("command") or {}).get("data") or {}
        raw_groups = cmd_data.get("groups") or []
        norm_groups: List[Dict[str, Any]] = []
        for grp in raw_groups:
            if not isinstance(grp, dict):
                continue
            g_name = str(grp.get("name") or "Antigravity Models")
            g_desc = str(grp.get("description") or "")
            buckets_out: List[Dict[str, Any]] = []
            min_frac: Optional[float] = None
            for b in grp.get("buckets") or []:
                if not isinstance(b, dict):
                    continue
                try:
                    frac = float(b.get("remaining_fraction", 1.0))
                except (TypeError, ValueError):
                    frac = 1.0
                frac = max(0.0, min(1.0, frac))
                if min_frac is None or frac < min_frac:
                    min_frac = frac
                pct = round(frac * 100.0, 1)
                reset_iso = str(b.get("reset_time") or "")
                buckets_out.append({
                    "id": str(b.get("id") or ""),
                    "name": str(b.get("name") or ""),
                    "window": str(b.get("window") or ""),
                    "remaining_fraction": frac,
                    "remaining_pct": pct,
                    "reset_time": reset_iso,
                    "reset_human": _parse_iso_reset(reset_iso),
                    "description": str(b.get("description") or ""),
                })
            norm_groups.append({
                "name": g_name,
                "description": g_desc,
                "min_remaining_pct": round((min_frac if min_frac is not None else 1.0) * 100.0, 1),
                "buckets": buckets_out,
            })
        return str(cmd_data.get("description") or "Live Antigravity quota fetched."), norm_groups

    def _fetch_agy_snapshot_direct(self, agy_bin: str, expected_email: str = "", timeout: float = 15.0) -> Optional[Dict[str, Any]]:
        """Queries `agy usage --json` and `agy models` for the currently active keyring credential."""
        now = time.time()
        email = expected_email
        try:
            st_proc = subprocess.run(
                [agy_bin, "login", "--status"],
                capture_output=True, text=True, timeout=6.0, env=get_extended_env(),
            )
            st_out = ((st_proc.stdout or "") + "\n" + (st_proc.stderr or "")).strip()
            if st_proc.returncode != 0:
                return None
            m_em = re.search(r"([a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,})", st_out)
            if m_em:
                email = m_em.group(1)
        except Exception:
            pass

        groups: List[Dict[str, Any]] = []
        desc_msg = "Live Antigravity quota fetched."
        try:
            u_proc = subprocess.run(
                [agy_bin, "usage", "--json"],
                capture_output=True, text=True, timeout=timeout, env=get_extended_env(),
            )
            parsed = _extract_json_object((u_proc.stdout or "") + "\n" + (u_proc.stderr or ""))
            if parsed:
                desc_msg, groups = self._parse_agy_usage_groups(parsed)
        except Exception:
            pass

        models_norm: List[Dict[str, str]] = []
        try:
            m_proc = subprocess.run(
                [agy_bin, "models"],
                capture_output=True, text=True, timeout=timeout, env=get_extended_env(),
            )
            models_norm = self._normalize_models_list(
                parse_agy_models_output(m_proc.stdout or m_proc.stderr or "")
            )
        except Exception:
            pass

        if not email:
            return None
        return {
            "installed": True,
            "logged_in": True,
            "email": email,
            "status": "ok",
            "message": desc_msg,
            "groups": groups,
            "models": models_norm,
            "models_fetched_at": now if models_norm else 0.0,
            "fetched_at": now,
        }

    def fetch_all_accounts_models_and_limits(
        self,
        account_mgr: Any,
        timeout: float = 15.0,
    ) -> Dict[str, Dict[str, Any]]:
        """Refreshes live available models & quotas for every connected Google account, restoring the active account afterwards."""
        results: Dict[str, Dict[str, Any]] = {}
        if not account_mgr:
            return results

        active_email = (account_mgr.get_active_email() or "").strip()
        active_res = self.fetch_agy_limits(force=True, timeout=timeout, account_mgr=account_mgr)
        if active_res.get("logged_in") and active_res.get("status") not in ("mismatch", "not_installed", "logged_out"):
            em = active_res.get("email") or active_email
            discovered = refresh_builtin_models_from_agy(force=True, timeout=timeout, account_email=em)
            if em:
                self.record_account_models(em, discovered)
                active_res = self.get_account_limits(em) or active_res
                results[em] = active_res

        agy_bin = shutil.which("agy") or os.path.expanduser("~/.local/bin/agy")
        if not agy_bin or not os.path.exists(agy_bin):
            return results

        accounts = account_mgr.get_accounts() if hasattr(account_mgr, "get_accounts") else []
        standby_accounts = [
            acc for acc in accounts
            if acc.get("email") and self._norm_email(acc["email"]) != self._norm_email(active_email) and acc.get("raw_secret")
        ]
        if not standby_accounts:
            return results

        orig_secret_pair = account_mgr.get_keyring_secret()
        orig_raw = orig_secret_pair[0] if orig_secret_pair else None
        if not orig_raw and active_email:
            for acc in accounts:
                if self._norm_email(acc.get("email", "")) == self._norm_email(active_email):
                    orig_raw = acc.get("raw_secret")
                    break

        try:
            for acc in standby_accounts:
                em = acc["email"]
                raw = acc.get("raw_secret")
                if not raw:
                    continue
                if not account_mgr.set_keyring_secret(raw):
                    continue
                snap = self._fetch_agy_snapshot_direct(agy_bin, expected_email=em, timeout=timeout)
                if snap and self._norm_email(snap.get("email", "")) == self._norm_email(em):
                    with self._lock:
                        prev = dict(self._agy_by_email.get(self._norm_email(em)) or {})
                        if not snap.get("models") and prev.get("models"):
                            snap["models"] = prev["models"]
                            snap["models_fetched_at"] = prev.get("models_fetched_at", 0.0)
                        if not snap.get("groups") and prev.get("groups"):
                            snap["groups"] = prev["groups"]
                        self._agy_by_email[self._norm_email(em)] = dict(snap)
                        self._save_cache()
                    results[em] = snap
        finally:
            if orig_raw:
                account_mgr.set_keyring_secret(orig_raw)
            if active_email:
                active_cached = self.get_account_models(active_email, include_group_fallback=False)
                if active_cached:
                    set_builtin_models(
                        [(m["id"], m["name"], m.get("description", "")) for m in active_cached],
                        account_email=active_email,
                    )

        return results

    def fetch_all_limits(
        self,
        force: bool = False,
        probe_apis: bool = False,
        account_mgr: Any = None,
    ) -> Dict[str, Any]:
        """Fetches limits for Antigravity CLI AND all configured custom API providers."""
        agy_res = self.fetch_agy_limits(force=force, account_mgr=account_mgr)
        if agy_res.get("logged_in") and agy_res.get("status") not in ("mismatch", "not_installed", "logged_out"):
            em = (agy_res.get("email") or "").strip()
            existing_models = self.get_account_models(em, include_group_fallback=False) if em else []
            acct_entry = self.get_account_limits(em) if em else {}
            models_age = time.time() - float(acct_entry.get("models_fetched_at", 0.0) or 0.0)
            if force or not existing_models or models_age >= 60.0:
                discovered = refresh_builtin_models_from_agy(force=True, account_email=em)
                if em and discovered:
                    self.record_account_models(em, discovered)
                    agy_res["models"] = self.get_account_models(em, include_group_fallback=False)
            elif existing_models:
                set_builtin_models(
                    [(m["id"], m["name"], m.get("description", "")) for m in existing_models],
                    account_email=em,
                )
                agy_res["models"] = existing_models

        providers_out: Dict[str, Any] = {}
        try:
            from core.custom_models import custom_models_manager
            customs = custom_models_manager.get_custom_models()
            by_prov: Dict[str, Dict[str, Any]] = {}
            for cm in customs:
                prov = (cm.get("provider") or "custom").lower().strip()
                if prov not in by_prov:
                    by_prov[prov] = cm
            for prov, sample in by_prov.items():
                providers_out[prov] = self.fetch_provider_limits(
                    provider=prov,
                    api_key=sample.get("api_key", ""),
                    api_base=sample.get("api_base", ""),
                    model_name=sample.get("model_name", ""),
                    probe_ping=probe_apis,
                )
        except Exception:
            pass

        return {
            "agy": agy_res,
            "providers": providers_out,
            "fetched_at": time.time(),
        }

    def _build_agy_model_limit_info(
        self, agy: Dict[str, Any], model_id: str, display_name: str = ""
    ) -> Dict[str, Any]:
        groups = agy.get("groups") or []
        grp = self._match_agy_group(model_id, display_name, groups)
        if grp:
            buckets = grp.get("buckets") or []
            min_pct = float(grp.get("min_remaining_pct", 100.0))
            short_parts: List[str] = []
            detail_parts: List[str] = []
            for b in buckets:
                win = b.get("window") or b.get("name", "")
                pct = int(round(float(b.get("remaining_pct", 100.0))))
                short_w = "5h" if "5h" in win.lower() else ("wk" if "week" in win.lower() else win[:6])
                short_parts.append(f"{short_w} {pct}%")
                rst = b.get("reset_human") or b.get("reset_time") or ""
                detail_parts.append(f"{b.get('name', win)}: {pct}% ({rst})" if rst else f"{b.get('name', win)}: {pct}%")

            badge = " · ".join(short_parts) if short_parts else f"{int(round(min_pct))}%"
            if min_pct <= 0.0:
                badge = "LIMIT (0%)"
            return {
                "badge": badge,
                "detail": " | ".join(detail_parts),
                "group_name": grp.get("name", ""),
                "remaining_pct": min_pct,
                "is_exhausted": min_pct <= 0.0,
                "is_low": 0.0 < min_pct <= 15.0,
                "source": "agy",
            }
        return {}

    def get_account_model_limit(self, email: str, model_id: str, display_name: str = "") -> Dict[str, Any]:
        """Returns normalized limit info for a specific account and model."""
        agy = self.get_account_limits(email)
        matched = self._build_agy_model_limit_info(agy, model_id, display_name)
        if matched:
            return matched
        return {
            "badge": "",
            "detail": "Quota not fetched yet for this account",
            "group_name": "",
            "remaining_pct": None,
            "is_exhausted": False,
            "is_low": False,
            "source": "agy",
        }

    def get_model_limit_info(self, model_id: str, display_name: str = "") -> Dict[str, Any]:
        """Returns normalized limit display info for a built-in or custom model ID."""
        # 1. Check if it's a custom API model
        try:
            from core.custom_models import custom_models_manager
            cm = custom_models_manager.get_model(model_id)
        except Exception:
            cm = None

        if cm:
            prov = (cm.get("provider") or "custom").lower().strip()
            mname = cm.get("model_name", "")
            with self._lock:
                hdr = self._model_headers.get(f"{prov}::{mname}")
                prov_info = self._provider_limits.get(prov) or {}

            if hdr:
                pct = hdr.get("remaining_pct")
                exhausted = bool(hdr.get("is_exhausted", False))
                return {
                    "badge": hdr.get("summary") or ("LIMIT" if exhausted else "ACTIVE"),
                    "detail": hdr.get("summary") or "",
                    "remaining_pct": pct,
                    "is_exhausted": exhausted,
                    "is_low": pct is not None and 0 < pct <= 15.0,
                    "source": prov,
                }
            if prov_info:
                pct = prov_info.get("remaining_pct")
                exhausted = bool(prov_info.get("is_exhausted", False))
                return {
                    "badge": prov_info.get("badge") or "",
                    "detail": prov_info.get("summary") or "",
                    "remaining_pct": pct,
                    "is_exhausted": exhausted,
                    "is_low": pct is not None and 0 < pct <= 15.0,
                    "source": prov,
                }
            if cm.get("is_free") or prov in ("pollinations", "ollama"):
                return {
                    "badge": "LOCAL FREE" if prov == "ollama" else "FREE",
                    "detail": "Free tier / local model",
                    "remaining_pct": 100.0 if prov in ("pollinations", "ollama") else None,
                    "is_exhausted": False,
                    "is_low": False,
                    "source": prov,
                }
            return {
                "badge": "",
                "detail": "Click 'Fetch Limits' to check live quota",
                "remaining_pct": None,
                "is_exhausted": False,
                "is_low": False,
                "source": prov,
            }

        # 2. Built-in Antigravity model
        with self._lock:
            agy = dict(self._agy_cache)
        matched = self._build_agy_model_limit_info(agy, model_id, display_name)
        if matched:
            return matched

        if agy.get("status") == "pending":
            return {
                "badge": "...",
                "detail": agy.get("message", "Fetching live Antigravity quota..."),
                "remaining_pct": None,
                "is_exhausted": False,
                "is_low": False,
                "source": "agy",
            }
        if agy.get("status") == "mismatch":
            return {
                "badge": "RE-SYNC",
                "detail": agy.get("message", "Account session mismatch detected. Re-switch account."),
                "remaining_pct": None,
                "is_exhausted": False,
                "is_low": True,
                "source": "agy",
            }
        if agy.get("status") == "logged_out":
            return {
                "badge": "SIGN IN",
                "detail": agy.get("message", "Sign in with Google to see live quota"),
                "remaining_pct": None,
                "is_exhausted": False,
                "is_low": False,
                "source": "agy",
            }
        if agy.get("status") == "not_installed":
            return {
                "badge": "CLI N/A",
                "detail": agy.get("message", "Antigravity CLI not installed"),
                "remaining_pct": None,
                "is_exhausted": False,
                "is_low": False,
                "source": "agy",
            }

        return {
            "badge": "",
            "detail": "Click 'Fetch Limits' to query live Antigravity quota",
            "remaining_pct": None,
            "is_exhausted": False,
            "is_low": False,
            "source": "agy",
        }

    def format_limits_report(
        self,
        limits_data: Optional[Dict[str, Any]] = None,
        account_mgr: Any = None,
    ) -> List[Tuple[str, str]]:
        """Formats live fetched limits & per-account available models into [(label, value), ...] rows."""
        data = limits_data or {
            "agy": self._agy_cache,
            "providers": self._provider_limits,
        }
        agy = data.get("agy") or {}
        providers = data.get("providers") or {}
        rows: List[Tuple[str, str]] = []

        if agy.get("installed"):
            email = agy.get("email") or "not signed in"
            rows.append(("Antigravity Account", email))
            groups = agy.get("groups") or []
            if groups:
                for grp in groups:
                    gname = grp.get("name", "Models")
                    for b in grp.get("buckets") or []:
                        pct = float(b.get("remaining_pct", 0.0))
                        bar = _ascii_bar(pct)
                        rst = b.get("reset_human") or b.get("reset_time") or ""
                        win_lbl = f"{gname} ({b.get('window') or b.get('name', '')})"
                        val = f"{bar} {pct:.0f}% remaining" + (f" · resets {rst}" if rst else "")
                        rows.append((win_lbl, val))
            else:
                rows.append(("Antigravity Quota", agy.get("message", "Unavailable")))

            if email and email != "not signed in":
                active_models = self.get_account_models(email)
                if active_models:
                    m_names = ", ".join(m["name"] for m in active_models)
                    rows.append((f"Models ({len(active_models)})", m_names))
        else:
            rows.append(("Antigravity CLI", "Not installed (API providers active)"))

        # Show every connected account's available models & quota summary
        seen_emails = set()
        account_emails: List[Tuple[str, bool]] = []
        active_email = (agy.get("email") or "").strip()
        if account_mgr and hasattr(account_mgr, "get_accounts"):
            try:
                for acc in account_mgr.get_accounts():
                    em = (acc.get("email") or "").strip()
                    if em and self._norm_email(em) not in seen_emails:
                        seen_emails.add(self._norm_email(em))
                        account_emails.append((em, bool(acc.get("is_active"))))
            except Exception:
                pass
        with self._lock:
            for k, v in self._agy_by_email.items():
                em = (v.get("email") or k).strip()
                if em and self._norm_email(em) not in seen_emails:
                    seen_emails.add(self._norm_email(em))
                    account_emails.append((em, self._norm_email(em) == self._norm_email(active_email)))

        if len(account_emails) > 1 or (account_emails and not agy.get("groups")):
            for em, is_act in account_emails:
                acc_data = self.get_account_limits(em)
                acc_models = self.get_account_models(em)
                q_sum = self.summarize_agy_data(acc_data)
                tag = "Active" if is_act else "Standby"
                if acc_models:
                    m_str = ", ".join(m["name"] for m in acc_models)
                    val = f"[{tag}] {len(acc_models)} models: {m_str}"
                else:
                    val = f"[{tag}] Models not fetched yet"
                if q_sum:
                    val += f" · {q_sum}"
                rows.append((f"Account · {em}", val))

        if providers:
            for prov, info in providers.items():
                summary = info.get("summary") or info.get("badge") or "Active"
                pct = info.get("remaining_pct")
                if pct is not None:
                    summary = f"{_ascii_bar(pct)} {pct:.0f}% · {summary}"
                rows.append((f"API · {prov.upper()}", summary))
        else:
            rows.append(("Connected APIs", "None yet (use /model or + Connect API)"))

        return rows


# Global singleton instance
model_limit_fetcher = ModelLimitFetcher()
