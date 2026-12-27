#!/usr/bin/env python3
"""
core.accounts - Google Antigravity Multi-Account Manager & 1-Click Switcher
==========================================================================
Manages multiple Google Antigravity accounts stored securely in GNOME Keyring.
Supports:
- 1-click active account switching
- Model-specific quota tracking and automatic alternative account recommendation
- JSON credential import/export
- GNOME Keyring synchronization
"""

import json
import os
import re
import shutil
import subprocess
import time
from datetime import datetime
from typing import Callable, Dict, List, Optional, Tuple

from core.config import AVAILABLE_MODELS, BUILTIN_MODELS, DEFAULT_MODEL_ID, get_extended_env
from core.decorators import safe_call


class AntigravityAccountManager:
    """Manages connected Google accounts, Keyring integration, and quota tracking."""

    CONFIG_PATH = os.path.expanduser("~/.config/antigravity/connected_accounts.json")

    def __init__(self, on_account_changed_cb: Optional[Callable[[str], None]] = None):
        os.makedirs(os.path.dirname(self.CONFIG_PATH), exist_ok=True)
        self.on_account_changed_cb = on_account_changed_cb
        self.accounts_data = self._load_data()
        self._sync_with_keyring()

    def _load_data(self) -> dict:
        data = {"active_email": "", "accounts": {}}
        if os.path.exists(self.CONFIG_PATH):
            try:
                with open(self.CONFIG_PATH, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except Exception:
                pass

        changed = False
        accounts = data.get("accounts", {})
        for em, acc in accounts.items():
            if "model_quotas" not in acc:
                acc["model_quotas"] = {}
                changed = True
            if acc.get("quota_exceeded", False):
                acc["quota_exceeded"] = False
                msg = acc.get("quota_message", "Individual model quota reached.")
                acc["model_quotas"][DEFAULT_MODEL_ID] = {
                    "exceeded": True,
                    "message": msg,
                    "timestamp": acc.get("last_used", ""),
                }
                changed = True
        if changed:
            self._save_data()
        return data

    def _save_data(self) -> None:
        try:
            with open(self.CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(self.accounts_data, f, indent=2)
            os.chmod(self.CONFIG_PATH, 0o600)
        except Exception:
            pass

    @staticmethod
    def _libsecret_helpers():
        try:
            import gi
            gi.require_version("Secret", "1")
            from gi.repository import Secret

            gen_schema = Secret.Schema.new(
                "org.freedesktop.Secret.Generic",
                Secret.SchemaFlags.NONE,
                {
                    "service": Secret.SchemaAttributeType.STRING,
                    "username": Secret.SchemaAttributeType.STRING,
                },
            )
            any_schema = Secret.Schema.new(
                "org.freedesktop.Secret.Generic",
                Secret.SchemaFlags.DONT_MATCH_NAME,
                {
                    "service": Secret.SchemaAttributeType.STRING,
                    "username": Secret.SchemaAttributeType.STRING,
                },
            )
            return Secret, gen_schema, any_schema
        except Exception:
            return None

    @safe_call(default=None)
    def get_keyring_secret(self) -> Optional[Tuple[str, dict]]:
        attrs = {"service": "gemini", "username": "antigravity"}
        ls = self._libsecret_helpers()
        if ls is not None:
            Secret, gen_schema, any_schema = ls
            raw = (
                Secret.password_lookup_sync(gen_schema, attrs, None)
                or Secret.password_lookup_sync(any_schema, attrs, None)
                or ""
            ).strip()
            if raw:
                return raw, json.loads(raw)

        if not shutil.which("secret-tool"):
            return None
        res = subprocess.run(
            ["secret-tool", "lookup", "service", "gemini", "username", "antigravity"],
            capture_output=True, text=True, timeout=5
        )
        if res.returncode == 0 and res.stdout.strip():
            raw = res.stdout.strip()
            parsed = json.loads(raw)
            return raw, parsed
        return None

    @safe_call(default=False)
    def set_keyring_secret(self, raw_secret: str) -> bool:
        attrs = {"service": "gemini", "username": "antigravity"}
        label = "Password for 'antigravity' on 'gemini'"
        ls = self._libsecret_helpers()
        if ls is not None:
            Secret, gen_schema, any_schema = ls
            # Clear ALL matching entries (both xdg:schema-less secret-tool duplicates and Generic entries)
            Secret.password_clear_sync(any_schema, attrs, None)
            svc = Secret.Service.get_sync(
                Secret.ServiceFlags.OPEN_SESSION | Secret.ServiceFlags.LOAD_COLLECTIONS,
                None,
            )
            col = Secret.Collection.for_alias_sync(
                svc, Secret.COLLECTION_DEFAULT, Secret.CollectionFlags.LOAD_ITEMS, None
            )
            val = Secret.Value.new(raw_secret, -1, "application/octet-stream")
            item = Secret.Item.create_sync(
                col, gen_schema, attrs, label, val, Secret.ItemCreateFlags.REPLACE, None
            )
            if item is not None:
                return True

        if not shutil.which("secret-tool"):
            return False
        # Fallback: clear stale items before storing
        subprocess.run(
            ["secret-tool", "clear", "service", "gemini", "username", "antigravity"],
            capture_output=True, text=True, timeout=5,
        )
        p = subprocess.run(
            ["secret-tool", "store", f"--label={label}", "service", "gemini", "username", "antigravity"],
            input=raw_secret,
            text=True,
            capture_output=True,
            timeout=5
        )
        return p.returncode == 0

    @staticmethod
    def get_agy_auth_status() -> Tuple[bool, bool, str, str]:
        """
        Checks `agy login --status`.
        Returns: (agy_installed, is_logged_in, email, status_message)
        """
        agy_bin = shutil.which("agy") or os.path.expanduser("~/.local/bin/agy")
        if not agy_bin or not os.path.exists(agy_bin):
            return False, False, "", "Antigravity CLI (agy) is not installed."
        try:
            res = subprocess.run(
                [agy_bin, "login", "--status"],
                capture_output=True,
                text=True,
                timeout=8,
                env=get_extended_env(),
            )
            out = ((res.stdout or "") + "\n" + (res.stderr or "")).strip()
            m_em = re.search(r"([a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,})", out)
            email = m_em.group(1) if m_em else ""
            if res.returncode == 0:
                return True, True, email, out or f"Signed in as {email}"
            return True, False, email, out or "Not signed in."
        except Exception as e:
            return True, False, "", f"Auth status check failed: {e}"

    def login_with_agy(self, timeout: float = 180.0) -> Tuple[bool, str]:
        """Runs interactive browser OAuth `agy login` and captures the signed-in account."""
        agy_bin = shutil.which("agy") or os.path.expanduser("~/.local/bin/agy")
        if not agy_bin or not os.path.exists(agy_bin):
            return False, "Antigravity CLI (agy) is not installed. Use '+ Connect API Account' to use any AI API key."
        try:
            proc = subprocess.run(
                [agy_bin, "login"],
                capture_output=True,
                text=True,
                timeout=timeout,
                env=get_extended_env(),
            )
            out = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
            if proc.returncode == 0:
                self._sync_with_keyring()
                email = self.get_active_email()
                if not email:
                    _, _, email, _ = self.get_agy_auth_status()
                self._notify_limit_fetcher_switch(email)
                if email and self.on_account_changed_cb:
                    try:
                        self.on_account_changed_cb(email)
                    except Exception:
                        pass
                return True, f"Signed in as {email}" if email else (out or "Signed in successfully!")
            return False, out or f"Login failed (exit {proc.returncode})."
        except subprocess.TimeoutExpired:
            return False, "Login timed out waiting for browser authorization."
        except Exception as e:
            return False, f"Login failed: {e}"

    def logout_agy(self) -> Tuple[bool, str]:
        """Signs out of the active `agy` session."""
        agy_bin = shutil.which("agy") or os.path.expanduser("~/.local/bin/agy")
        if not agy_bin or not os.path.exists(agy_bin):
            return False, "Antigravity CLI (agy) is not installed."
        try:
            proc = subprocess.run(
                [agy_bin, "logout"],
                capture_output=True,
                text=True,
                timeout=10,
                env=get_extended_env(),
            )
            out = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
            if proc.returncode == 0:
                self.accounts_data["active_email"] = ""
                self._save_data()
                self._notify_limit_fetcher_switch("")
                if self.on_account_changed_cb:
                    try:
                        self.on_account_changed_cb("")
                    except Exception:
                        pass
                return True, out or "Signed out successfully."
            return False, out or "Logout failed."
        except Exception as e:
            return False, f"Logout failed: {e}"

    def _sync_with_keyring(self) -> None:
        res = self.get_keyring_secret()
        if not res:
            return
        raw, parsed = res
        email = parsed.get("id_token_email")
        if not email:
            return

        if "accounts" not in self.accounts_data:
            self.accounts_data["accounts"] = {}

        prev_email = (self.accounts_data.get("active_email") or "").strip()
        self.accounts_data["active_email"] = email
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        if email not in self.accounts_data["accounts"]:
            self.accounts_data["accounts"][email] = {
                "email": email,
                "raw_secret": raw,
                "token_expiry": parsed.get("token", {}).get("expiry", ""),
                "auth_method": parsed.get("auth_method", "consumer"),
                "added_at": now_str,
                "last_used": now_str,
                "quota_exceeded": False,
                "quota_message": "",
                "model_quotas": {},
                "label": "Primary Account",
            }
        else:
            self.accounts_data["accounts"][email]["raw_secret"] = raw
            self.accounts_data["accounts"][email]["token_expiry"] = parsed.get("token", {}).get("expiry", "")
            self.accounts_data["accounts"][email]["last_used"] = now_str
            if "model_quotas" not in self.accounts_data["accounts"][email]:
                self.accounts_data["accounts"][email]["model_quotas"] = {}

        self._save_data()
        if email and prev_email.lower() != email.lower():
            self._notify_limit_fetcher_switch(email)

    @staticmethod
    def _notify_limit_fetcher_switch(email: str) -> None:
        try:
            from core.model_limits import model_limit_fetcher
            model_limit_fetcher.on_active_account_switched(email)
        except Exception:
            pass

    def get_active_email(self) -> str:
        return self.accounts_data.get("active_email", "")

    def get_active_account_email(self) -> str:
        """Alias for get_active_email."""
        return self.get_active_email()

    def switch_active_account(self, email: str) -> Tuple[bool, str]:
        """Alias for switch_account."""
        return self.switch_account(email)

    def get_accounts(self) -> List[dict]:
        active = self.get_active_email()
        accs = []
        for em, info in self.accounts_data.get("accounts", {}).items():
            item = dict(info)
            item["is_active"] = (em == active)
            accs.append(item)
        return accs

    def switch_account(self, email: str) -> Tuple[bool, str]:
        if email not in self.accounts_data.get("accounts", {}):
            return False, f"Account {email} not found in connected accounts."

        acc = self.accounts_data["accounts"][email]
        raw = acc.get("raw_secret")
        if not raw:
            return False, f"Account {email} has no credentials saved."

        ok = self.set_keyring_secret(raw)
        if not ok:
            return False, "Failed to store credentials in GNOME Keyring."

        self.accounts_data["active_email"] = email
        acc["last_used"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self._save_data()

        # Restart background language server / hub daemon so new credentials take effect
        try:
            pk = subprocess.run(["pkill", "-f", "agy --hub"], capture_output=True)
            if pk.returncode == 0:
                time.sleep(0.15)
        except Exception:
            pass

        self._notify_limit_fetcher_switch(email)

        if self.on_account_changed_cb:
            try:
                self.on_account_changed_cb(email)
            except Exception:
                pass

        return True, f"Successfully switched to {email}"

    def mark_model_quota_exceeded(self, email: str, model_id: str, msg: str = "") -> None:
        """Marks an individual model quota as exceeded without locking the entire account."""
        if email in self.accounts_data.get("accounts", {}):
            acc = self.accounts_data["accounts"][email]
            if "model_quotas" not in acc:
                acc["model_quotas"] = {}
            acc["model_quotas"][model_id] = {
                "exceeded": True,
                "message": msg,
                "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            }
            all_known = [m[0] for m in BUILTIN_MODELS] or [m[0] for m in AVAILABLE_MODELS]
            all_exhausted = bool(all_known) and all(
                acc["model_quotas"].get(mid, {}).get("exceeded", False) for mid in all_known
            )
            acc["quota_exceeded"] = all_exhausted
            acc["quota_message"] = msg
            self._save_data()
            if self.on_account_changed_cb:
                try:
                    self.on_account_changed_cb(email)
                except Exception:
                    pass

    def mark_quota_exceeded(self, email: str, msg: str = "") -> None:
        from core.config import DEFAULT_MODEL_ID
        self.mark_model_quota_exceeded(email, DEFAULT_MODEL_ID, msg)

    def is_model_quota_exceeded(self, email: str, model_id: str) -> bool:
        acc = self.accounts_data.get("accounts", {}).get(email, {})
        return acc.get("model_quotas", {}).get(model_id, {}).get("exceeded", False)

    def get_model_quota_message(self, email: str, model_id: str) -> str:
        acc = self.accounts_data.get("accounts", {}).get(email, {})
        return acc.get("model_quotas", {}).get(model_id, {}).get("message", "")

    def clear_model_quota(self, email: str, model_id: str) -> None:
        if email in self.accounts_data.get("accounts", {}):
            acc = self.accounts_data["accounts"][email]
            if "model_quotas" in acc and model_id in acc["model_quotas"]:
                del acc["model_quotas"][model_id]
            acc["quota_exceeded"] = False
            self._save_data()

    def get_alternative_model(self, current_model_id: str, email: str) -> Optional[Tuple[str, str]]:
        acc = self.accounts_data.get("accounts", {}).get(email, {})
        model_quotas = acc.get("model_quotas", {})
        for m_id, m_name, _ in BUILTIN_MODELS:
            if m_id != current_model_id and not model_quotas.get(m_id, {}).get("exceeded", False):
                return m_id, m_name
        for m_id, m_name, _ in AVAILABLE_MODELS:
            if m_id != current_model_id and not model_quotas.get(m_id, {}).get("exceeded", False):
                return m_id, m_name
        return None

    def clear_quota(self, email: str) -> None:
        if email in self.accounts_data.get("accounts", {}):
            acc = self.accounts_data["accounts"][email]
            acc["quota_exceeded"] = False
            acc["quota_message"] = ""
            acc["model_quotas"] = {}
            self._save_data()

    def get_alternative_account(self, exclude_email: str) -> Optional[dict]:
        """Finds another connected account that hasn't hit full quota."""
        for em, info in self.accounts_data.get("accounts", {}).items():
            if em != exclude_email and not info.get("quota_exceeded"):
                return info
        for em, info in self.accounts_data.get("accounts", {}).items():
            if em != exclude_email:
                return info
        return None

    def add_account_json(self, raw_secret: str, label: str = "") -> Tuple[bool, str]:
        try:
            parsed = json.loads(raw_secret.strip())
            email = parsed.get("id_token_email")
            if not email or "@" not in email:
                return False, "Invalid account JSON: Missing 'id_token_email'"
            if "token" not in parsed:
                return False, "Invalid account JSON: Missing 'token' object"

            if "accounts" not in self.accounts_data:
                self.accounts_data["accounts"] = {}

            now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            self.accounts_data["accounts"][email] = {
                "email": email,
                "raw_secret": json.dumps(parsed),
                "token_expiry": parsed.get("token", {}).get("expiry", ""),
                "auth_method": parsed.get("auth_method", "consumer"),
                "added_at": now_str,
                "last_used": now_str,
                "quota_exceeded": False,
                "quota_message": "",
                "label": label or "Connected Account",
            }
            self._save_data()
            return True, f"Successfully connected account {email}"
        except Exception as e:
            return False, f"Failed to parse account JSON: {e}"

    def remove_account(self, email: str) -> Tuple[bool, str]:
        if email not in self.accounts_data.get("accounts", {}):
            return False, "Account not found."
        if len(self.accounts_data["accounts"]) <= 1:
            return False, "Cannot remove the only connected account."

        del self.accounts_data["accounts"][email]
        if self.accounts_data.get("active_email") == email:
            remaining = list(self.accounts_data["accounts"].keys())[0]
            self.switch_account(remaining)
        else:
            self._save_data()
            if self.on_account_changed_cb:
                self.on_account_changed_cb(self.get_active_email())
        return True, f"Removed {email}"
