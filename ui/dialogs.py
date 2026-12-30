#!/usr/bin/env python3
"""
ui.dialogs - Libadwaita Preferences Dialogs
===========================================
- AccountManagerDialog: Multi-account Google Antigravity credential switcher
- ModelSelectorDialog: High/Medium/Low & Claude/GPT reasoning model selector
- TelegramConfigDialog: Bot token, User ID, and auto-sync settings
"""

import html
import json
import threading
import urllib.request
from typing import Optional, Callable, List

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("GLib", "2.0")
from gi.repository import Adw, GLib, Gtk, Gio, Pango

from core.accounts import AntigravityAccountManager
from core.config import BUILTIN_MODELS, AVAILABLE_MODELS, sync_available_models, refresh_builtin_models_from_agy, get_default_model
from core.custom_models import custom_models_manager, SUPPORTED_PROVIDERS
from core.model_limits import model_limit_fetcher
from core.settings import settings_manager, DEFAULT_SETTINGS, FONT_FAMILIES_MONO, FONT_FAMILIES_UI
from core.telegram_service import TelegramService


class AccountManagerDialog(Adw.PreferencesDialog):
    """Multi-account Google Antigravity credential management dialog."""

    def __init__(
        self,
        account_mgr: Optional[AntigravityAccountManager] = None,
        on_switched_cb: Optional[Callable] = None,
        account_manager: Optional[AntigravityAccountManager] = None,
        on_account_switched: Optional[Callable] = None,
        on_limits_updated_cb: Optional[Callable[[], None]] = None,
        *args,
        **kwargs,
    ):
        parent = kwargs.pop("parent", None)
        super().__init__(*args, **kwargs)
        self.set_title("Google Antigravity Accounts")
        self.account_mgr = account_manager or account_mgr
        self.on_switched_cb = on_account_switched or on_switched_cb
        self.on_limits_updated_cb = on_limits_updated_cb
        self._rendered_rows = []
        if parent and hasattr(self, "set_transient_for"):
            try:
                self.set_transient_for(parent)
            except Exception:
                pass
        self._build_ui()

    def _build_ui(self):
        page = Adw.PreferencesPage()
        self.add(page)

        # 1. Connected Accounts Group
        self.accounts_group = Adw.PreferencesGroup(
            title="Connected Google Accounts",
            description="Each account displays all available models and live quota. Switch with 1 click.",
        )
        if hasattr(self.accounts_group, "set_header_suffix"):
            self._fetch_all_accounts_btn = Gtk.Button(label="↻ Refresh All Accounts")
            self._fetch_all_accounts_btn.add_css_class("flat")
            self._fetch_all_accounts_btn.set_tooltip_text(
                "Fetch live available models and quota limits for every connected Google account"
            )
            self._fetch_all_accounts_btn.connect("clicked", self._on_fetch_all_accounts_clicked)
            self.accounts_group.set_header_suffix(self._fetch_all_accounts_btn)
        page.add(self.accounts_group)
        self._rebuild_account_rows()

        # 2. Add / Sign-In Account Group
        add_group = Adw.PreferencesGroup(
            title="Sign In or Connect Google Account",
            description="Sign in with your Google account via Antigravity OAuth or import credentials.",
        )
        page.add(add_group)

        # Direct 1-click Google OAuth Login Row (`agy login`)
        oauth_row = Adw.ActionRow(
            title="Sign in with Google (Browser OAuth)",
            subtitle="Opens Google sign-in via `agy login` and saves your session automatically",
        )
        oauth_btn_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6, valign=Gtk.Align.CENTER)
        self.google_login_btn = Gtk.Button(label="Sign in with Google")
        self.google_login_btn.add_css_class("suggested-action")
        self.google_login_btn.connect("clicked", self._on_google_login_clicked)
        oauth_btn_box.append(self.google_login_btn)

        self.google_logout_btn = Gtk.Button(label="Sign Out")
        self.google_logout_btn.add_css_class("flat")
        self.google_logout_btn.set_tooltip_text("Sign out of active Antigravity session (`agy logout`)")
        self.google_logout_btn.connect("clicked", self._on_google_logout_clicked)
        oauth_btn_box.append(self.google_logout_btn)

        oauth_row.add_suffix(oauth_btn_box)
        add_group.add(oauth_row)

        # Import JSON Expander
        self.json_row = Adw.EntryRow(title="Paste Account JSON")
        add_group.add(self.json_row)

        import_row = Adw.ActionRow(
            title="Import Credentials",
            subtitle="Save and connect the account from the JSON above",
        )
        import_btn = Gtk.Button(label="Connect Account", valign=Gtk.Align.CENTER)
        import_btn.connect("clicked", self._on_import_clicked)
        import_row.add_suffix(import_btn)
        add_group.add(import_row)

        # Helper Browser Login Row
        browser_row = Adw.ActionRow(
            title="Capture Active Keyring Login",
            subtitle="Sync credentials already stored in GNOME Keyring",
        )
        sync_keyring_btn = Gtk.Button(label="Capture Active Login", valign=Gtk.Align.CENTER)
        sync_keyring_btn.set_tooltip_text("Captures the account currently in GNOME Keyring into this manager")
        sync_keyring_btn.connect("clicked", self._on_sync_keyring_clicked)
        browser_row.add_suffix(sync_keyring_btn)
        add_group.add(browser_row)

        self.status_lbl = Gtk.Label(label="", xalign=0, margin_top=8, wrap=True)
        add_group.add(self.status_lbl)

        # 3. Live Model Limits & Quota Group
        self.limits_group = Adw.PreferencesGroup(
            title="Live Model Limits &amp; Quota",
            description="Real-time remaining quota fetched from Antigravity and connected AI APIs.",
        )
        if hasattr(self.limits_group, "set_header_suffix"):
            self._acc_fetch_limits_btn = Gtk.Button(label="↻ Fetch Limits")
            self._acc_fetch_limits_btn.add_css_class("flat")
            self._acc_fetch_limits_btn.connect("clicked", self._on_fetch_limits_clicked)
            self.limits_group.set_header_suffix(self._acc_fetch_limits_btn)
        page.add(self.limits_group)
        self._limit_rows: List[Gtk.Widget] = []
        self._rebuild_limit_rows()

        # 4. External AI API Accounts Group
        api_group = Adw.PreferencesGroup(
            title="External AI API Accounts (No Google Login Required)",
            description="Connect OpenCode AI, Groq, OpenRouter, OpenAI, Claude, Gemini, DeepSeek, Ollama, or Free Pollinations.",
        )
        page.add(api_group)

        api_row = Adw.ActionRow(
            title="Connect AI API Key and Models",
            subtitle="Use any AI agent API key or local/free model independently",
        )
        api_btn = Gtk.Button(label="+ Connect API Account", valign=Gtk.Align.CENTER)
        api_btn.add_css_class("suggested-action")
        api_btn.connect("clicked", self._on_connect_api_clicked)
        api_row.add_suffix(api_btn)
        api_group.add(api_row)

        self._refresh_limits_async(force=False)

    def _rebuild_account_rows(self):
        for r in self._rendered_rows:
            self.accounts_group.remove(r)
        self._rendered_rows = []

        accounts = self.account_mgr.get_accounts()
        for acc in accounts:
            email = acc["email"]
            is_active = acc.get("is_active", False)
            is_all_quota = acc.get("quota_exceeded", False)
            model_quotas = acc.get("model_quotas", {})
            limited_models = [m for m, v in model_quotas.items() if v.get("exceeded")]
            acct_models = model_limit_fetcher.get_account_models(email)

            exp = Adw.ExpanderRow()
            exp.set_title(html.escape(email))
            exp.set_expanded(True)

            lim_summary = model_limit_fetcher.summarize_agy_data(
                model_limit_fetcher.get_account_limits(email)
            )
            model_count_txt = (
                f"{len(acct_models)} model{'s' if len(acct_models) != 1 else ''}"
                if acct_models
                else "Models not fetched yet"
            )
            sub_parts: List[str] = []
            if is_all_quota:
                sub_parts.append("Quota Warning: All Models Limit Reached")
            elif limited_models:
                builtin_names = {m[0]: m[1] for m in BUILTIN_MODELS}
                m_list = ", ".join(builtin_names.get(m, m) for m in limited_models)
                sub_parts.append(f"Quota Limit: {m_list} (Other models active)")
            elif is_active:
                sub_parts.append("Active in GNOME Keyring")
            else:
                sub_parts.append(f"Standby • Last used: {acc.get('last_used', 'N/A')}")
            sub_parts.append(model_count_txt)
            if lim_summary:
                sub_parts.append(lim_summary)
            exp.set_subtitle(html.escape(" • ".join(sub_parts)))

            if is_active:
                badge = Gtk.Label(label="● Active", valign=Gtk.Align.CENTER)
                badge.add_css_class("pulse-dot")
                exp.add_suffix(badge)
            else:
                switch_btn = Gtk.Button(label="Switch", valign=Gtk.Align.CENTER)
                switch_btn.add_css_class("suggested-action")
                switch_btn.set_tooltip_text(f"Switch to {email} with 1 click")
                switch_btn.connect("clicked", self._create_switch_handler(email))
                exp.add_suffix(switch_btn)

            if len(accounts) > 1 and not is_active:
                del_btn = Gtk.Button(icon_name="user-trash-symbolic", valign=Gtk.Align.CENTER)
                del_btn.add_css_class("flat")
                del_btn.set_tooltip_text(f"Remove {email}")
                del_btn.connect("clicked", self._create_remove_handler(email))
                exp.add_suffix(del_btn)

            if acct_models:
                for m in acct_models:
                    mid = m.get("id", "")
                    mname = m.get("name", mid)
                    mlim = model_limit_fetcher.get_account_model_limit(email, mid, mname)
                    is_m_exhausted = bool(
                        mlim.get("is_exhausted")
                        or self.account_mgr.is_model_quota_exceeded(email, mid)
                    )
                    m_sub_parts: List[str] = []
                    if m.get("inferred"):
                        m_sub_parts.append("From quota group (click '↻ Refresh All Accounts' for exact IDs)")
                    elif mid:
                        m_sub_parts.append(mid)
                    if mlim.get("group_name"):
                        m_sub_parts.append(mlim["group_name"])
                    if is_m_exhausted:
                        m_sub_parts.append("Quota Limit Reached")
                    elif mlim.get("detail") and "not fetched yet" not in mlim["detail"].lower():
                        m_sub_parts.append(mlim["detail"])

                    mrow = Adw.ActionRow(
                        title=html.escape(mname),
                        subtitle=html.escape(" • ".join(m_sub_parts)),
                    )
                    badge_txt = mlim.get("badge") or ("LIMIT" if is_m_exhausted else "")
                    if badge_txt:
                        mbadge = Gtk.Label(label=badge_txt, valign=Gtk.Align.CENTER)
                        if is_m_exhausted:
                            mbadge.add_css_class("model-quota-exhausted-badge")
                        elif mlim.get("is_low"):
                            mbadge.add_css_class("model-quota-low-badge")
                        else:
                            mbadge.add_css_class("model-quota-ok-badge")
                        mrow.add_suffix(mbadge)
                    exp.add_row(mrow)
            else:
                empty_mrow = Adw.ActionRow(
                    title="Available models not cached yet",
                    subtitle="Click '↻ Refresh All Accounts' above or Switch to this account to load all models",
                )
                exp.add_row(empty_mrow)

            self.accounts_group.add(exp)
            self._rendered_rows.append(exp)

    def _create_switch_handler(self, email: str):
        def _handler(_):
            self.status_lbl.set_markup(
                f"<span color='#79b7ee'>Switching to {html.escape(email)} &amp; fetching live limits...</span>"
            )
            ok, msg = self.account_mgr.switch_account(email)
            if ok:
                self.status_lbl.set_markup(
                    f"<span color='#54d19b'>[OK] {html.escape(msg)} • Refreshing live limits...</span>"
                )
                self._rebuild_account_rows()
                self._rebuild_limit_rows()
                if self.on_switched_cb:
                    self.on_switched_cb(email)
                self._refresh_limits_async(force=True)
            else:
                self.status_lbl.set_markup(f"<span color='#ef7a85'>[ERR] {html.escape(msg)}</span>")
        return _handler

    def _create_remove_handler(self, email: str):
        def _handler(_):
            ok, msg = self.account_mgr.remove_account(email)
            if ok:
                self.status_lbl.set_markup(f"<span color='#79b7ee'>[INFO] {html.escape(msg)}</span>")
                self._rebuild_account_rows()
            else:
                self.status_lbl.set_markup(f"<span color='#ef7a85'>[ERR] {html.escape(msg)}</span>")
        return _handler

    def _on_import_clicked(self, _):
        text = self.json_row.get_text().strip()
        if not text:
            self.status_lbl.set_markup("<span color='#ef7a85'>Please paste account credentials JSON first.</span>")
            return
        ok, msg = self.account_mgr.add_account_json(text)
        if ok:
            self.status_lbl.set_markup(f"<span color='#54d19b'>[OK] {html.escape(msg)}</span>")
            self.json_row.set_text("")
            self._rebuild_account_rows()
        else:
            self.status_lbl.set_markup(f"<span color='#ef7a85'>[ERR] {html.escape(msg)}</span>")

    def _on_sync_keyring_clicked(self, _):
        self.account_mgr._sync_with_keyring()
        self._rebuild_account_rows()
        self.status_lbl.set_markup("<span color='#54d19b'>[OK] Synchronized with active GNOME Keyring account.</span>")

    def _on_connect_api_clicked(self, _):
        dlg = AddCustomModelDialog(parent=self)
        dlg.present(self)

    def _rebuild_limit_rows(self):
        for r in getattr(self, "_limit_rows", []):
            try:
                self.limits_group.remove(r)
            except Exception:
                pass
        self._limit_rows = []
        rows = model_limit_fetcher.format_limits_report(account_mgr=self.account_mgr)
        if not rows:
            r = Adw.ActionRow(
                title="No cached quota data yet",
                subtitle="Click '↻ Fetch Limits' to query live model limits",
            )
            self.limits_group.add(r)
            self._limit_rows.append(r)
            return
        for k, v in rows:
            r = Adw.ActionRow(title=html.escape(str(k)), subtitle=html.escape(str(v)))
            self.limits_group.add(r)
            self._limit_rows.append(r)

    def _on_fetch_all_accounts_clicked(self, _):
        if hasattr(self, "_fetch_all_accounts_btn"):
            self._fetch_all_accounts_btn.set_sensitive(False)
            self._fetch_all_accounts_btn.set_label("Fetching All...")
        self.status_lbl.set_markup(
            "<span color='#79b7ee'>Fetching available models &amp; limits across all connected accounts...</span>"
        )

        def _worker():
            res = model_limit_fetcher.fetch_all_accounts_models_and_limits(self.account_mgr)

            def _done():
                if hasattr(self, "_fetch_all_accounts_btn"):
                    self._fetch_all_accounts_btn.set_sensitive(True)
                    self._fetch_all_accounts_btn.set_label("↻ Refresh All Accounts")
                self._rebuild_account_rows()
                self._rebuild_limit_rows()
                self.status_lbl.set_markup(
                    f"<span color='#54d19b'>[OK] Refreshed models &amp; quotas for {len(res)} account(s).</span>"
                )
                if self.on_limits_updated_cb:
                    try:
                        self.on_limits_updated_cb()
                    except Exception:
                        pass
                return False

            GLib.idle_add(_done)

        threading.Thread(target=_worker, daemon=True).start()

    def _refresh_limits_async(self, force: bool = True):
        if hasattr(self, "_acc_fetch_limits_btn"):
            self._acc_fetch_limits_btn.set_sensitive(False)
            self._acc_fetch_limits_btn.set_label("Fetching...")

        def _worker():
            model_limit_fetcher.fetch_all_limits(
                force=force,
                probe_apis=False,
                account_mgr=self.account_mgr,
            )

            def _done():
                if hasattr(self, "_acc_fetch_limits_btn"):
                    self._acc_fetch_limits_btn.set_sensitive(True)
                    self._acc_fetch_limits_btn.set_label("↻ Fetch Limits")
                self._rebuild_account_rows()
                self._rebuild_limit_rows()
                if self.on_limits_updated_cb:
                    try:
                        self.on_limits_updated_cb()
                    except Exception:
                        pass
                return False

            GLib.idle_add(_done)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_fetch_limits_clicked(self, _):
        self.status_lbl.set_markup("<span color='#79b7ee'>Fetching live model limits...</span>")
        self._refresh_limits_async(force=True)

    def _on_google_login_clicked(self, _):
        self.google_login_btn.set_sensitive(False)
        self.google_login_btn.set_label("Signing in...")
        self.status_lbl.set_markup(
            "<span color='#79b7ee'>Opening Google sign-in (`agy login`). Complete authorization in your browser...</span>"
        )

        def _worker():
            ok, msg = self.account_mgr.login_with_agy()
            email = self.account_mgr.get_active_email()

            def _done():
                self.google_login_btn.set_sensitive(True)
                self.google_login_btn.set_label("Sign in with Google")
                if ok:
                    self.status_lbl.set_markup(f"<span color='#54d19b'>[OK] {html.escape(msg)}</span>")
                    self._rebuild_account_rows()
                    if email and self.on_switched_cb:
                        self.on_switched_cb(email)
                    self._refresh_limits_async(force=True)
                else:
                    self.status_lbl.set_markup(f"<span color='#ef7a85'>[ERR] {html.escape(msg)}</span>")
                return False

            GLib.idle_add(_done)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_google_logout_clicked(self, _):
        self.google_logout_btn.set_sensitive(False)

        def _worker():
            ok, msg = self.account_mgr.logout_agy()

            def _done():
                self.google_logout_btn.set_sensitive(True)
                if ok:
                    self.status_lbl.set_markup(f"<span color='#79b7ee'>[INFO] {html.escape(msg)}</span>")
                    self._rebuild_account_rows()
                    if self.on_switched_cb:
                        self.on_switched_cb("")
                    self._refresh_limits_async(force=True)
                else:
                    self.status_lbl.set_markup(f"<span color='#ef7a85'>[ERR] {html.escape(msg)}</span>")
                return False

            GLib.idle_add(_done)

        threading.Thread(target=_worker, daemon=True).start()


class AddCustomModelDialog(Adw.PreferencesDialog):
    """Dialog allowing users to connect and configure any AI model with their private API key."""

    def __init__(
        self,
        on_model_saved_cb: Optional[Callable[[str, str], None]] = None,
        parent: Optional[Gtk.Widget] = None,
        initial_provider: Optional[str] = None,
        connect_all: bool = True,
        *args,
        **kwargs,
    ):
        super().__init__(*args, **kwargs)
        self.set_title("Connect Custom AI Model and API")
        self.on_model_saved_cb = on_model_saved_cb
        self._connect_all = connect_all
        if parent and hasattr(self, "set_transient_for"):
            try:
                self.set_transient_for(parent)
            except Exception:
                pass

        self._provider_keys = list(SUPPORTED_PROVIDERS.keys())
        self._provider_labels = [SUPPORTED_PROVIDERS[k]["name"] for k in self._provider_keys]
        self._current_pop_models = []
        self._discovered_models_spec: List[dict] = []
        self._auto_display_label: str = ""

        page = Adw.PreferencesPage()
        self.add(page)

        # -------------------------------------------------------------
        # 1. Provider and Scope Info Group
        # -------------------------------------------------------------
        info_group = Adw.PreferencesGroup(
            title="Model Provider and Connection Scope",
            description="Select the AI provider and choose whether to load all free models or a specific model.",
        )
        page.add(info_group)

        self.provider_row = Adw.ComboRow(title="API Provider / Ecosystem")
        self.provider_row.set_model(Gtk.StringList.new(self._provider_labels))
        info_group.add(self.provider_row)

        self.scope_row = Adw.ComboRow(title="Connection Scope")
        self.scope_row.set_model(Gtk.StringList.new([
            "Connect All Provider Models (Recommended - Loads all free & standard models)",
            "Connect Specific Single Model Identifier",
        ]))
        self.scope_row.set_selected(0 if connect_all else 1)
        info_group.add(self.scope_row)

        self.preview_row = Adw.ActionRow(
            title="Models Included",
            subtitle="",
        )
        self.fetch_models_btn = Gtk.Button(label="↻ Fetch Live", valign=Gtk.Align.CENTER)
        self.fetch_models_btn.add_css_class("flat")
        self.fetch_models_btn.set_tooltip_text("Fetch live available models from provider /models endpoint")
        self.fetch_models_btn.connect("clicked", self._on_fetch_live_models_clicked)
        self.preview_row.add_suffix(self.fetch_models_btn)
        info_group.add(self.preview_row)

        self.preset_row = Adw.ComboRow(title="Popular Model Preset")
        self.preset_fetch_btn = Gtk.Button(icon_name="view-refresh-symbolic", valign=Gtk.Align.CENTER)
        self.preset_fetch_btn.add_css_class("flat")
        self.preset_fetch_btn.set_tooltip_text("Fetch live models from provider API")
        self.preset_fetch_btn.connect("clicked", self._on_fetch_live_models_clicked)
        self.preset_row.add_suffix(self.preset_fetch_btn)
        info_group.add(self.preset_row)

        self.model_name_row = Adw.EntryRow(title="Model Identifier (e.g. opencode/deepseek-v4-pro, gpt-4o, claude-3-7-sonnet)")
        self.model_name_row.connect("changed", self._on_model_name_changed)
        info_group.add(self.model_name_row)

        self.display_name_row = Adw.EntryRow(title="Display Label (e.g. OpenCode DeepSeek, DeepSeek V3, My GPT-4o)")
        info_group.add(self.display_name_row)

        # -------------------------------------------------------------
        # 2. Credentials & Base URL Group
        # -------------------------------------------------------------
        cred_group = Adw.PreferencesGroup(
            title="API Credentials and Endpoint",
            description="Enter your private API key and custom API endpoint base URL.",
        )
        page.add(cred_group)

        self.api_key_row = Adw.PasswordEntryRow(title="API Key / Token")
        cred_group.add(self.api_key_row)

        self.api_base_row = Adw.EntryRow(title="API Base URL (Endpoint)")
        self.api_base_row.set_text(SUPPORTED_PROVIDERS[self._provider_keys[0]]["default_base"])
        cred_group.add(self.api_base_row)

        self.doc_row = Adw.ActionRow(
            title="API Documentation / Console",
            subtitle="",
        )
        self.doc_btn = Gtk.Button(label="Open Web Console", valign=Gtk.Align.CENTER)
        self.doc_btn.add_css_class("flat")
        self.doc_btn.connect("clicked", self._on_doc_btn_clicked)
        self.doc_row.add_suffix(self.doc_btn)
        cred_group.add(self.doc_row)

        test_row = Adw.ActionRow(
            title="Verify API Connection",
            subtitle="Send a quick test ping to verify credentials and reachability",
        )
        self.test_btn = Gtk.Button(label="Test Connection", valign=Gtk.Align.CENTER)
        self.test_btn.connect("clicked", self._on_test_connection_clicked)
        test_row.add_suffix(self.test_btn)
        cred_group.add(test_row)

        self.status_lbl = Gtk.Label(label="", xalign=0, margin_top=6, wrap=True)
        cred_group.add(self.status_lbl)

        # -------------------------------------------------------------
        # 3. Actions Group
        # -------------------------------------------------------------
        action_group = Adw.PreferencesGroup()
        page.add(action_group)

        save_row = Adw.ActionRow(
            title="Save and Connect Models",
            subtitle="Persist API credentials and load all available models into selection list",
        )
        self.save_btn = Gtk.Button(label="Connect & Load Models", valign=Gtk.Align.CENTER)
        self.save_btn.add_css_class("suggested-action")
        self.save_btn.connect("clicked", self._on_save_clicked)
        save_row.add_suffix(self.save_btn)
        action_group.add(save_row)

        # Connect signals
        self.provider_row.connect("notify::selected", self._on_provider_changed)
        self.scope_row.connect("notify::selected", self._on_scope_changed)
        self.preset_row.connect("notify::selected", self._on_preset_changed)

        # Initialize selection
        initial_idx = 0
        if initial_provider and initial_provider.lower() in self._provider_keys:
            initial_idx = self._provider_keys.index(initial_provider.lower())
        self.provider_row.set_selected(initial_idx)
        self._update_provider_fields(self._provider_keys[initial_idx])
        self._update_scope_visibility()

    def _update_scope_visibility(self):
        is_all = (self.scope_row.get_selected() == 0)
        self.preview_row.set_visible(is_all)
        self.preset_row.set_visible(not is_all)
        self.model_name_row.set_visible(not is_all)
        self.display_name_row.set_visible(not is_all)
        if is_all:
            self.save_btn.set_label("Connect & Load All Models")
        else:
            self.save_btn.set_label("Save & Connect Model")

    def _on_scope_changed(self, combo, _):
        self._update_scope_visibility()

    def _apply_models_catalog_to_ui(self, prov_key: str, models_spec: list, pop: list):
        prov_info = SUPPORTED_PROVIDERS.get(prov_key, SUPPORTED_PROVIDERS["custom"])
        self._current_pop_models = list(pop)
        self._discovered_models_spec = list(models_spec)

        preview_parts = []
        for m in models_spec[:10]:
            badge = f" [{m['badge']}]" if m.get("badge") else ""
            preview_parts.append(f"{m['name']}{badge}")
        if len(models_spec) > 10:
            preview_parts.append(f"+{len(models_spec) - 10} more")
        if preview_parts:
            self.preview_row.set_subtitle(" • ".join(preview_parts))
        else:
            self.preview_row.set_subtitle(f"Connects custom endpoints for {prov_info['name']}")

        preset_items = ["(Custom / Manual entry)"] + pop
        self.preset_row.set_model(Gtk.StringList.new(preset_items))
        if pop:
            self.preset_row.set_selected(1)
            self.model_name_row.set_text(pop[0])
            auto_lbl = f"{prov_info['name']} {pop[0]}"
            self._auto_display_label = auto_lbl
            self.display_name_row.set_text(auto_lbl)
        else:
            self.preset_row.set_selected(0)
            self.model_name_row.set_text("")
            self._auto_display_label = ""
            self.display_name_row.set_text("")

    def _update_provider_fields(self, prov_key: str):
        prov_info = SUPPORTED_PROVIDERS.get(prov_key, SUPPORTED_PROVIDERS["custom"])
        saved_key, saved_base = custom_models_manager.get_provider_credentials(prov_key)
        self.api_base_row.set_text(saved_base or prov_info.get("default_base", ""))
        self.api_key_row.set_text(saved_key or "")
        pop = prov_info.get("popular_models", [])
        models_spec = prov_info.get("models", [])
        self._apply_models_catalog_to_ui(prov_key, models_spec, pop)

        if prov_key in ("pollinations", "ollama"):
            self.api_key_row.set_title("API Key (Optional / Free tier)")
        elif prov_key == "opencode":
            self.api_key_row.set_title("API Key (from opencode.ai/console)")
        elif prov_key == "groq":
            self.api_key_row.set_title("API Key (from console.groq.com)")
        else:
            self.api_key_row.set_title("API Key / Token")

        doc_url = prov_info.get("doc_url", "")
        if doc_url:
            self.doc_row.set_subtitle(doc_url)
            self.doc_row.set_visible(True)
        else:
            self.doc_row.set_visible(False)

    def _on_fetch_live_models_clicked(self, _):
        sel_idx = self.provider_row.get_selected()
        prov_key = self._provider_keys[sel_idx] if 0 <= sel_idx < len(self._provider_keys) else "custom"
        api_key = self.api_key_row.get_text().strip()
        api_base = self.api_base_row.get_text().strip()

        self.status_lbl.set_markup("<span color='#79b7ee'>Fetching live model catalog...</span>")
        self.fetch_models_btn.set_sensitive(False)
        self.preset_fetch_btn.set_sensitive(False)

        def _worker():
            ok, msg, models = custom_models_manager.fetch_provider_models(prov_key, api_key, api_base)

            def _apply():
                self.fetch_models_btn.set_sensitive(True)
                self.preset_fetch_btn.set_sensitive(True)
                if ok and models:
                    pop = [m["id"] for m in models]
                    self._apply_models_catalog_to_ui(prov_key, models, pop)
                    self.status_lbl.set_markup(f"<span color='#54d19b'>✓ {html.escape(msg)}</span>")
                else:
                    self.status_lbl.set_markup(f"<span color='#ef7a85'>✗ {html.escape(msg)}</span>")
                return False

            GLib.idle_add(_apply)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_doc_btn_clicked(self, _):
        sel_idx = self.provider_row.get_selected()
        if 0 <= sel_idx < len(self._provider_keys):
            prov_key = self._provider_keys[sel_idx]
            url = SUPPORTED_PROVIDERS.get(prov_key, {}).get("doc_url", "")
            if url:
                try:
                    Gio.AppInfo.launch_default_for_uri(url, None)
                except Exception:
                    pass

    def _on_provider_changed(self, combo, _):
        sel_idx = combo.get_selected()
        if 0 <= sel_idx < len(self._provider_keys):
            prov_key = self._provider_keys[sel_idx]
            self._update_provider_fields(prov_key)

    def _on_preset_changed(self, combo, _):
        sel_idx = combo.get_selected()
        prov_idx = self.provider_row.get_selected()
        prov_key = self._provider_keys[prov_idx] if 0 <= prov_idx < len(self._provider_keys) else "custom"
        prov_info = SUPPORTED_PROVIDERS.get(prov_key, {})
        pop = getattr(self, "_current_pop_models", [])
        if 1 <= sel_idx <= len(pop):
            chosen = pop[sel_idx - 1]
            self.model_name_row.set_text(chosen)
            auto_lbl = f"{prov_info.get('name', 'Custom')} {chosen}"
            self._auto_display_label = auto_lbl
            self.display_name_row.set_text(auto_lbl)

    def _on_model_name_changed(self, entry):
        text = entry.get_text().strip()
        cur_disp = self.display_name_row.get_text().strip()
        if text and (not cur_disp or cur_disp == getattr(self, "_auto_display_label", "")):
            sel_idx = self.provider_row.get_selected()
            prov_name = self._provider_labels[sel_idx] if 0 <= sel_idx < len(self._provider_labels) else "Custom"
            auto_lbl = f"{prov_name} {text}"
            self._auto_display_label = auto_lbl
            self.display_name_row.set_text(auto_lbl)

    def _pick_test_model(self, prov_key: str) -> str:
        if self.scope_row.get_selected() == 0:
            models_spec = self._discovered_models_spec or SUPPORTED_PROVIDERS.get(prov_key, {}).get("models", [])
            free_m = next((m["id"] for m in models_spec if m.get("is_free")), None)
            if free_m:
                return free_m
            if models_spec:
                return models_spec[0]["id"]
        model_name = self.model_name_row.get_text().strip()
        if not model_name:
            pop = self._current_pop_models or SUPPORTED_PROVIDERS.get(prov_key, {}).get("popular_models", [])
            model_name = pop[0] if pop else "default"
        return model_name

    def _on_test_connection_clicked(self, _):
        sel_idx = self.provider_row.get_selected()
        prov_key = self._provider_keys[sel_idx] if 0 <= sel_idx < len(self._provider_keys) else "custom"
        model_name = self._pick_test_model(prov_key)
        api_key = self.api_key_row.get_text().strip()
        api_base = self.api_base_row.get_text().strip()

        self.status_lbl.set_markup(f"<span color='#79b7ee'>Testing connection with '{html.escape(model_name)}'...</span>")
        self.test_btn.set_sensitive(False)

        def run_test():
            ok, msg = custom_models_manager.test_connection(prov_key, model_name, api_key, api_base)
            def update_ui():
                self.test_btn.set_sensitive(True)
                if ok:
                    self.status_lbl.set_markup(f"<span color='#54d19b'>✓ {html.escape(msg)}</span>")
                else:
                    self.status_lbl.set_markup(f"<span color='#ef7a85'>✗ {html.escape(msg)}</span>")
            GLib.idle_add(update_ui)

        threading.Thread(target=run_test, daemon=True).start()

    def _on_save_clicked(self, _):
        sel_idx = self.provider_row.get_selected()
        prov_key = self._provider_keys[sel_idx] if 0 <= sel_idx < len(self._provider_keys) else "custom"
        prov_info = SUPPORTED_PROVIDERS.get(prov_key, SUPPORTED_PROVIDERS["custom"])
        api_key = self.api_key_row.get_text().strip()
        api_base = self.api_base_row.get_text().strip()
        is_all_scope = (self.scope_row.get_selected() == 0)

        default_base = prov_info.get("default_base", "").rstrip("/")
        is_custom_base = bool(api_base and api_base.rstrip("/") != default_base)
        if prov_info.get("requires_key") and not api_key and not is_custom_base and prov_key != "opencode":
            self.status_lbl.set_markup(
                f"<span color='#ef7a85'>API key is required for {html.escape(prov_info['name'])}.</span>"
            )
            return

        if is_all_scope and prov_key != "custom":
            ok, msg, entries = custom_models_manager.add_provider_models(
                provider=prov_key,
                api_key=api_key,
                api_base=api_base,
            )
            if ok and entries:
                # Pick the first free model, or first model as active
                chosen = next((m for m in entries if m.get("is_free")), entries[0])
                if self.on_model_saved_cb:
                    self.on_model_saved_cb(chosen["id"], chosen["name"])
                self.close()
            elif ok:
                self.close()
            else:
                self.status_lbl.set_markup(f"<span color='#ef7a85'>{html.escape(msg)}</span>")
        else:
            model_name = self.model_name_row.get_text().strip()
            display_name = self.display_name_row.get_text().strip()

            if not model_name:
                self.status_lbl.set_markup("<span color='#ef7a85'>Model identifier is required.</span>")
                return

            ok, msg, entry = custom_models_manager.add_custom_model(
                name=display_name,
                model_name=model_name,
                provider=prov_key,
                api_key=api_key,
                api_base=api_base,
            )

            if ok:
                if self.on_model_saved_cb:
                    self.on_model_saved_cb(entry["id"], entry["name"])
                self.close()
            else:
                self.status_lbl.set_markup(f"<span color='#ef7a85'>{html.escape(msg)}</span>")


class ModelSelectorDialog(Adw.PreferencesDialog):
    """AI Model selection dialog supporting built-in and user-added custom models."""

    def __init__(
        self,
        current_model_id: str = "",
        on_model_selected_cb: Optional[Callable] = None,
        account_mgr: Optional[AntigravityAccountManager] = None,
        on_model_selected: Optional[Callable] = None,
        account_manager: Optional[AntigravityAccountManager] = None,
        on_limits_updated_cb: Optional[Callable] = None,
        *args,
        **kwargs,
    ):
        parent = kwargs.pop("parent", None)
        super().__init__(*args, **kwargs)
        self.set_title("Select AI Model")
        self.on_model_selected_cb = on_model_selected or on_model_selected_cb or (lambda mid, mname: None)
        self.on_limits_updated_cb = on_limits_updated_cb
        self.current_model_id = current_model_id
        self.account_mgr = account_manager or account_mgr
        self._parent_widget = parent
        if parent and hasattr(self, "set_transient_for"):
            try:
                self.set_transient_for(parent)
            except Exception:
                pass

        self._page = Adw.PreferencesPage()
        self.add(self._page)
        self._groups: List[Adw.PreferencesGroup] = []
        self._refreshing_models: bool = False
        self._fetching_limits: bool = False
        self._search_query: str = ""
        self._filter_mode: str = "all"  # "all" | "free" | "builtin" | "custom"
        self._status_message: str = ""
        self._status_is_error: bool = False
        self._build_search_group()
        self._rebuild_groups()
        # Automatically fetch live limits in background on open (cached with 60s TTL)
        self._fetch_limits_async(force=False, probe_apis=False)

    def _build_search_group(self):
        """Builds persistent search and filter bar at the top of the model selector."""
        self._search_group = Adw.PreferencesGroup(
            title="Find &amp; Filter Models",
            description="Search across built-in Antigravity models and connected API providers.",
        )
        self._page.add(self._search_group)

        search_row = Adw.ActionRow(title="Search Models")
        self._search_entry = Gtk.SearchEntry()
        self._search_entry.set_placeholder_text("Filter by model name, provider, or ID...")
        self._search_entry.set_hexpand(True)
        self._search_entry.set_valign(Gtk.Align.CENTER)
        self._search_entry.set_size_request(240, -1)
        self._search_entry.connect("changed", self._on_search_changed)
        search_row.add_suffix(self._search_entry)
        self._search_group.add(search_row)

        filter_row = Adw.ActionRow(title="Category Filter")
        filter_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4, valign=Gtk.Align.CENTER)
        filter_box.add_css_class("linked")
        self._filter_buttons = {}
        first_btn = None
        for key, label in (("all", "All"), ("free", "Free"), ("builtin", "Built-in"), ("custom", "API")):
            btn = Gtk.ToggleButton(label=label)
            if first_btn is None:
                first_btn = btn
            else:
                btn.set_group(first_btn)
            btn.set_active(key == self._filter_mode)
            btn.connect("toggled", self._create_filter_handler(key))
            filter_box.append(btn)
            self._filter_buttons[key] = btn
        filter_row.add_suffix(filter_box)
        self._search_group.add(filter_row)

        self._limits_row = Adw.ActionRow(
            title="Live Model Limits Fetcher",
            subtitle="Checking remaining quota &amp; API rate limits...",
        )
        self._fetch_limits_btn = Gtk.Button(label="↻ Fetch Limits", valign=Gtk.Align.CENTER)
        self._fetch_limits_btn.add_css_class("suggested-action")
        self._fetch_limits_btn.set_tooltip_text("Fetch live model quotas from Antigravity CLI and connected APIs")
        self._fetch_limits_btn.connect("clicked", lambda _: self._fetch_limits_async(force=True, probe_apis=True))
        self._limits_row.add_suffix(self._fetch_limits_btn)
        self._search_group.add(self._limits_row)
        self._update_limits_summary_row()

        self._model_status_lbl = Gtk.Label(label="", xalign=0, margin_top=4, wrap=True)
        self._model_status_lbl.set_visible(False)
        self._search_group.add(self._model_status_lbl)

    def _update_limits_summary_row(self):
        if not hasattr(self, "_limits_row"):
            return
        rows = model_limit_fetcher.format_limits_report(account_mgr=self.account_mgr)
        if rows:
            summary = " • ".join(f"{k}: {v}" for k, v in rows[:2])
            self._limits_row.set_subtitle(html.escape(summary[:220]))
        else:
            self._limits_row.set_subtitle("Click '↻ Fetch Limits' to inspect live model quotas & API rate limits.")

    def _fetch_limits_async(self, force: bool = True, probe_apis: bool = False):
        if getattr(self, "_fetching_limits", False):
            return
        self._fetching_limits = True
        if hasattr(self, "_fetch_limits_btn") and self._fetch_limits_btn:
            try:
                self._fetch_limits_btn.set_sensitive(False)
                self._fetch_limits_btn.set_label("Fetching...")
            except Exception:
                pass
        if force:
            self._set_status("Fetching live model limits across Antigravity & connected APIs...")

        def _worker():
            data = model_limit_fetcher.fetch_all_limits(
                force=force,
                probe_apis=probe_apis,
                account_mgr=self.account_mgr,
            )

            def _done():
                self._fetching_limits = False
                if hasattr(self, "_fetch_limits_btn") and self._fetch_limits_btn:
                    try:
                        self._fetch_limits_btn.set_sensitive(True)
                        self._fetch_limits_btn.set_label("↻ Fetch Limits")
                    except Exception:
                        pass
                self._update_limits_summary_row()
                if force:
                    agy_msg = (data.get("agy") or {}).get("message", "")
                    prov_cnt = len(data.get("providers") or {})
                    self._set_status(f"✓ Limits refreshed ({prov_cnt} API provider(s)). {agy_msg[:90]}")
                self._rebuild_groups()
                if self.on_limits_updated_cb:
                    try:
                        self.on_limits_updated_cb()
                    except Exception:
                        pass
                return False

            GLib.idle_add(_done)

        threading.Thread(target=_worker, daemon=True).start()

    def _create_filter_handler(self, key: str):
        def _on_toggled(btn):
            if btn.get_active() and self._filter_mode != key:
                self._filter_mode = key
                self._rebuild_groups()
        return _on_toggled

    def _on_search_changed(self, entry):
        self._search_query = entry.get_text().strip().lower()
        self._rebuild_groups()

    def _set_status(self, msg: str, is_error: bool = False):
        self._status_message = msg
        self._status_is_error = is_error
        if hasattr(self, "_model_status_lbl") and self._model_status_lbl:
            if msg:
                color = "#ef7a85" if is_error else "#54d19b"
                self._model_status_lbl.set_markup(f"<span color='{color}'>{html.escape(msg)}</span>")
                self._model_status_lbl.set_visible(True)
            else:
                self._model_status_lbl.set_visible(False)

    def _clear_groups(self):
        for g in self._groups:
            try:
                self._page.remove(g)
            except Exception:
                pass
        self._groups = []

    def _on_refresh_models_clicked(self, btn=None):
        if self._refreshing_models:
            return
        self._refreshing_models = True
        if btn is not None:
            try:
                btn.set_sensitive(False)
                btn.set_label("Refreshing...")
            except Exception:
                pass

        def _worker():
            before = [m[0] for m in BUILTIN_MODELS]
            active_email = self.account_mgr.get_active_email() if self.account_mgr else ""
            refresh_builtin_models_from_agy(force=True, timeout=12.0, account_email=active_email)
            after = [m[0] for m in BUILTIN_MODELS]

            def _apply():
                self._refreshing_models = False
                if before != after:
                    self._set_status(f"✓ Synced {len(after)} built-in models from agy.")
                else:
                    self._set_status(f"✓ Built-in models are up to date ({len(after)} models).")
                self._rebuild_groups()
                return False

            GLib.idle_add(_apply)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_reset_quotas_clicked(self, _):
        if self.account_mgr:
            active_email = self.account_mgr.get_active_email()
            if active_email:
                self.account_mgr.clear_quota(active_email)
                self._set_status(f"✓ Cleared local quota limit flags for {active_email}.")
                self._rebuild_groups()

    def _matches_query(self, *fields: str) -> bool:
        if not self._search_query:
            return True
        hay = " ".join(fields).lower()
        return all(tok in hay for tok in self._search_query.split() if tok)

    def _rebuild_groups(self):
        self._clear_groups()
        active_email = self.account_mgr.get_active_email() if self.account_mgr else ""

        # -------------------------------------------------------------
        # 1. Built-in Antigravity Reasoning Models Group
        # -------------------------------------------------------------
        if self._filter_mode in ("all", "builtin"):
            all_builtin_models = list(BUILTIN_MODELS)
            if active_email:
                seen_ids = {m[0] for m in all_builtin_models}
                for cm in model_limit_fetcher.get_account_models(active_email, include_group_fallback=False):
                    cid = cm.get("id", "")
                    if cid and cid not in seen_ids:
                        seen_ids.add(cid)
                        all_builtin_models.append((cid, cm.get("name", cid), cm.get("description", "Available Antigravity CLI model")))

            filtered_builtins = [
                (mid, mname, mdesc)
                for mid, mname, mdesc in all_builtin_models
                if self._matches_query(mid, mname, mdesc, "antigravity", "builtin")
            ]
            if filtered_builtins or not self._search_query:
                builtin_desc = (
                    f"Account: {active_email} • {len(all_builtin_models)} available models (synced via `agy models`)."
                    if active_email
                    else "Active Antigravity CLI models (automatically synced via `agy models`)."
                )
                builtin_group = Adw.PreferencesGroup(
                    title="Antigravity Reasoning Models (Latest &amp; Built-in)",
                    description=html.escape(builtin_desc),
                )
                if hasattr(builtin_group, "set_header_suffix"):
                    hdr_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4, valign=Gtk.Align.CENTER)
                    any_limited = bool(
                        self.account_mgr
                        and active_email
                        and any(self.account_mgr.is_model_quota_exceeded(active_email, m[0]) for m in BUILTIN_MODELS)
                    )
                    if any_limited:
                        clear_q_btn = Gtk.Button(label="Reset Limits")
                        clear_q_btn.add_css_class("flat")
                        clear_q_btn.set_tooltip_text("Clear local quota exceeded flags")
                        clear_q_btn.connect("clicked", self._on_reset_quotas_clicked)
                        hdr_box.append(clear_q_btn)

                    refresh_btn = Gtk.Button(label="Refresh")
                    refresh_btn.set_icon_name("view-refresh-symbolic")
                    refresh_btn.add_css_class("flat")
                    refresh_btn.set_tooltip_text("Fetch latest models from `agy models`")
                    refresh_btn.connect("clicked", self._on_refresh_models_clicked)
                    hdr_box.append(refresh_btn)
                    builtin_group.set_header_suffix(hdr_box)

                self._page.add(builtin_group)
                self._groups.append(builtin_group)

                for m_id, m_name, m_desc in filtered_builtins:
                    lim_info = model_limit_fetcher.get_model_limit_info(m_id, m_name)
                    is_limit = bool(
                        lim_info.get("is_exhausted")
                        or (
                            self.account_mgr
                            and active_email
                            and self.account_mgr.is_model_quota_exceeded(active_email, m_id)
                        )
                    )
                    detail_txt = lim_info.get("detail") or ""
                    if is_limit:
                        sub = f"Quota Limit Reached • {detail_txt or m_desc}"
                    elif detail_txt and "Click 'Fetch Limits'" not in detail_txt:
                        sub = f"{detail_txt} • {m_desc}"
                    else:
                        sub = m_desc
                    row = Adw.ActionRow(title=html.escape(m_name), subtitle=html.escape(sub))
                    row.set_activatable(True)

                    if "hydrogen" in m_id.lower():
                        new_badge = Gtk.Label(label="LATEST", valign=Gtk.Align.CENTER)
                        new_badge.add_css_class("model-free-badge")
                        row.add_suffix(new_badge)

                    lim_badge_txt = lim_info.get("badge") or ""
                    if lim_badge_txt:
                        q_badge = Gtk.Label(label=lim_badge_txt, valign=Gtk.Align.CENTER)
                        if is_limit or lim_info.get("is_exhausted"):
                            q_badge.add_css_class("model-quota-exhausted-badge")
                        elif lim_info.get("is_low"):
                            q_badge.add_css_class("model-quota-low-badge")
                        elif lim_badge_txt in ("SIGN IN", "CLI N/A"):
                            q_badge.add_css_class("model-pro-badge")
                        else:
                            q_badge.add_css_class("model-quota-ok-badge")
                        if detail_txt:
                            q_badge.set_tooltip_text(detail_txt)
                        row.add_suffix(q_badge)

                    if m_id == self.current_model_id:
                        if is_limit:
                            badge = Gtk.Label(label="Active (Limit)", valign=Gtk.Align.CENTER)
                            badge.add_css_class("model-limit-badge")
                        else:
                            badge = Gtk.Image.new_from_icon_name("emblem-ok-symbolic")
                            badge.set_valign(Gtk.Align.CENTER)
                            badge.add_css_class("accent")
                        row.add_suffix(badge)
                    elif is_limit and not lim_badge_txt:
                        badge = Gtk.Label(label="LIMIT", valign=Gtk.Align.CENTER)
                        badge.add_css_class("model-limit-badge")
                        row.add_suffix(badge)

                    btn = Gtk.Button(label="Selected" if m_id == self.current_model_id else "Select")
                    btn.set_valign(Gtk.Align.CENTER)
                    if m_id == self.current_model_id:
                        btn.set_sensitive(False)
                    btn.connect("clicked", self._create_selector(m_id, m_name))
                    row.connect("activated", self._create_selector(m_id, m_name))
                    row.add_suffix(btn)
                    builtin_group.add(row)

        # -------------------------------------------------------------
        # 2. Connected API Models (Grouped & Collapsible by Provider)
        # -------------------------------------------------------------
        if self._filter_mode in ("all", "free", "custom"):
            custom_models = custom_models_manager.get_custom_models()
            filtered_customs = []
            for cm in custom_models:
                if self._filter_mode == "free" and not cm.get("is_free"):
                    continue
                if self._matches_query(
                    cm.get("id", ""),
                    cm.get("name", ""),
                    cm.get("model_name", ""),
                    cm.get("provider", ""),
                    cm.get("badge", ""),
                ):
                    filtered_customs.append(cm)

            if filtered_customs:
                custom_list_group = Adw.PreferencesGroup(
                    title=f"Connected API Models ({len(filtered_customs)})",
                    description="Grouped by provider — click a provider to expand, test, or remove.",
                )
                self._page.add(custom_list_group)
                self._groups.append(custom_list_group)

                grouped: dict = {}
                for cm in filtered_customs:
                    prov_key = (cm.get("provider") or "custom").lower()
                    grouped.setdefault(prov_key, []).append(cm)

                for prov_key, models_in_prov in grouped.items():
                    prov_title = SUPPORTED_PROVIDERS.get(prov_key, {}).get("name", prov_key.upper())
                    free_cnt = sum(1 for m in models_in_prov if m.get("is_free"))
                    sub_parts = [f"{len(models_in_prov)} model{'s' if len(models_in_prov) != 1 else ''}"]
                    if free_cnt:
                        sub_parts.append(f"{free_cnt} free")
                    has_active = any(m["id"] == self.current_model_id for m in models_in_prov)

                    prov_lim = getattr(model_limit_fetcher, "_provider_limits", {}).get(prov_key) or {}
                    prov_lim_badge = prov_lim.get("badge") or ""
                    if prov_lim.get("summary"):
                        sub_parts.append(prov_lim["summary"])

                    exp = Adw.ExpanderRow(
                        title=html.escape(prov_title),
                        subtitle=html.escape(" • ".join(sub_parts)),
                    )
                    exp.set_expanded(bool(self._search_query or has_active or len(grouped) == 1))

                    if prov_lim_badge:
                        pl_lbl = Gtk.Label(label=prov_lim_badge, valign=Gtk.Align.CENTER)
                        if prov_lim.get("is_exhausted"):
                            pl_lbl.add_css_class("model-quota-exhausted-badge")
                        elif prov_lim.get("remaining_pct") is not None and prov_lim["remaining_pct"] <= 15.0:
                            pl_lbl.add_css_class("model-quota-low-badge")
                        else:
                            pl_lbl.add_css_class("model-quota-ok-badge")
                        exp.add_suffix(pl_lbl)

                    # Provider-level Test & Remove actions
                    sample_model = next((m for m in models_in_prov if m.get("is_free")), models_in_prov[0])
                    test_prov_btn = Gtk.Button(label="Test", valign=Gtk.Align.CENTER)
                    test_prov_btn.add_css_class("flat")
                    test_prov_btn.set_tooltip_text(f"Test {prov_title} API connection")
                    test_prov_btn.connect(
                        "clicked",
                        self._create_provider_test_handler(prov_key, prov_title, sample_model, test_prov_btn),
                    )
                    exp.add_suffix(test_prov_btn)

                    del_prov_btn = Gtk.Button(icon_name="user-trash-symbolic", valign=Gtk.Align.CENTER)
                    del_prov_btn.add_css_class("flat")
                    del_prov_btn.set_tooltip_text(f"Disconnect all {prov_title} models")
                    del_prov_btn.connect(
                        "clicked",
                        self._create_provider_delete_handler(prov_key, prov_title, models_in_prov),
                    )
                    exp.add_suffix(del_prov_btn)

                    for cm in models_in_prov:
                        cid = cm["id"]
                        cname = cm["name"]
                        cmodel = cm.get("model_name", "")
                        is_free = cm.get("is_free", False)
                        badge_text = cm.get("badge", "")
                        cm_lim = model_limit_fetcher.get_model_limit_info(cid, cname)
                        cm_sub = cmodel
                        if cm_lim.get("detail") and "Click 'Fetch Limits'" not in cm_lim["detail"]:
                            cm_sub = f"{cmodel} • {cm_lim['detail']}"

                        row = Adw.ActionRow(
                            title=html.escape(cname),
                            subtitle=html.escape(cm_sub),
                        )
                        row.set_activatable(True)

                        if cm_lim.get("badge") and cm_lim["badge"] not in (badge_text, "FREE", "LOCAL FREE"):
                            ql_badge = Gtk.Label(label=cm_lim["badge"], valign=Gtk.Align.CENTER)
                            if cm_lim.get("is_exhausted"):
                                ql_badge.add_css_class("model-quota-exhausted-badge")
                            elif cm_lim.get("is_low"):
                                ql_badge.add_css_class("model-quota-low-badge")
                            else:
                                ql_badge.add_css_class("model-quota-ok-badge")
                            row.add_suffix(ql_badge)

                        if is_free or badge_text:
                            f_badge = Gtk.Label(label=badge_text or "FREE", valign=Gtk.Align.CENTER)
                            if is_free or "free" in badge_text.lower():
                                f_badge.add_css_class("model-free-badge")
                            else:
                                f_badge.add_css_class("model-pro-badge")
                            row.add_suffix(f_badge)

                        if cid == self.current_model_id:
                            badge = Gtk.Image.new_from_icon_name("emblem-ok-symbolic")
                            badge.set_valign(Gtk.Align.CENTER)
                            badge.add_css_class("accent")
                            badge.set_tooltip_text("Currently active model")
                            row.add_suffix(badge)

                        sel_btn = Gtk.Button(label="Selected" if cid == self.current_model_id else "Select")
                        sel_btn.set_valign(Gtk.Align.CENTER)
                        if cid == self.current_model_id:
                            sel_btn.set_sensitive(False)
                        sel_btn.connect("clicked", self._create_selector(cid, cname))
                        row.connect("activated", self._create_selector(cid, cname))
                        row.add_suffix(sel_btn)

                        del_btn = Gtk.Button(icon_name="user-trash-symbolic", valign=Gtk.Align.CENTER)
                        del_btn.add_css_class("flat")
                        del_btn.set_tooltip_text(f"Delete custom model {cname}")
                        del_btn.connect("clicked", self._create_delete_handler(cid, cname))
                        row.add_suffix(del_btn)

                        exp.add_row(row)

                    custom_list_group.add(exp)

        # -------------------------------------------------------------
        # 3. Connect External AI Accounts & APIs
        # -------------------------------------------------------------
        custom_action_group = Adw.PreferencesGroup(
            title="Connect External AI Accounts and APIs",
            description="Add your API key for OpenCode AI, Groq, OpenAI, DeepSeek, Claude, Gemini, Pollinations, or Ollama.",
        )
        self._page.add(custom_action_group)
        self._groups.append(custom_action_group)

        connect_account_row = Adw.ActionRow(
            title="Connect API Account and Load Models",
            subtitle="Connect OpenCode, Groq, OpenAI, DeepSeek, etc. with your API key to load all models",
        )
        connect_btn = Gtk.Button(label="+ Connect API Account", valign=Gtk.Align.CENTER)
        connect_btn.add_css_class("suggested-action")
        connect_btn.connect("clicked", lambda _: self._on_add_model_clicked(connect_all=True))
        connect_account_row.add_suffix(connect_btn)
        custom_action_group.add(connect_account_row)

        add_custom_row = Adw.ActionRow(
            title="Add Single Custom Model Identifier",
            subtitle="Configure a private model with custom model ID and base URL",
        )
        add_btn = Gtk.Button(label="+ Add Other Model", valign=Gtk.Align.CENTER)
        add_btn.connect("clicked", lambda _: self._on_add_model_clicked(connect_all=False))
        add_custom_row.add_suffix(add_btn)
        custom_action_group.add(add_custom_row)

    def _create_provider_test_handler(self, prov_key: str, prov_title: str, sample_model: dict, btn: Gtk.Button):
        def _on_test(_):
            btn.set_sensitive(False)
            self._set_status(f"Testing {prov_title} ({sample_model.get('model_name', '')})...")

            def _worker():
                ok, msg = custom_models_manager.test_connection(
                    prov_key,
                    sample_model.get("model_name", ""),
                    sample_model.get("api_key", ""),
                    sample_model.get("api_base", ""),
                )

                def _done():
                    btn.set_sensitive(True)
                    prefix = "✓ " if ok else "✗ "
                    self._set_status(prefix + msg, is_error=not ok)
                    return False

                GLib.idle_add(_done)

            threading.Thread(target=_worker, daemon=True).start()
        return _on_test

    def _create_provider_delete_handler(self, prov_key: str, prov_title: str, models_in_prov: list):
        def _on_del(_):
            removed_ids = {m["id"] for m in models_in_prov}
            count = custom_models_manager.remove_provider_models(prov_key)
            if self.current_model_id in removed_ids:
                fallback_id, fallback_name = get_default_model()
                self.current_model_id = fallback_id
                self.on_model_selected_cb(fallback_id, fallback_name)
            self._set_status(f"Removed {count} models for {prov_title}.")
            self._rebuild_groups()
        return _on_del

    def _create_selector(self, m_id: str, m_name: str):
        def on_click(_):
            self.on_model_selected_cb(m_id, m_name)
            self.close()
        return on_click

    def _on_add_model_clicked(self, widget=None, initial_provider: Optional[str] = None, connect_all: bool = True):
        def on_added(mid: str, mname: str):
            self.on_model_selected_cb(mid, mname)
            self.close()

        dlg = AddCustomModelDialog(
            on_model_saved_cb=on_added,
            parent=self,
            initial_provider=initial_provider,
            connect_all=connect_all,
        )
        dlg.present(self)

    def _create_delete_handler(self, mid: str, mname: str):
        def on_del(_):
            custom_models_manager.remove_custom_model(mid)
            if self.current_model_id == mid:
                fallback_id, fallback_name = get_default_model()
                self.current_model_id = fallback_id
                self.on_model_selected_cb(fallback_id, fallback_name)
            self._set_status(f"Removed custom model '{mname}'.")
            self._rebuild_groups()
        return on_del


class TelegramConfigDialog(Adw.PreferencesDialog):
    """Telegram Bot credentials and synchronization configuration dialog."""

    def __init__(
        self,
        telegram_service: Optional[TelegramService] = None,
        on_saved_cb: Optional[Callable] = None,
        on_saved: Optional[Callable] = None,
        *args,
        **kwargs,
    ):
        parent = kwargs.pop("parent", None)
        super().__init__(*args, **kwargs)
        self.set_title("Telegram Bot Integration")
        self.telegram_service = telegram_service
        self.on_saved_cb = on_saved or on_saved_cb
        if parent and hasattr(self, "set_transient_for"):
            try:
                self.set_transient_for(parent)
            except Exception:
                pass

        page = Adw.PreferencesPage()
        self.add(page)

        cred_group = Adw.PreferencesGroup(
            title="Bot Credentials",
            description="Instructions from Telegram show at the top-left, and terminal outputs sync to your bot.",
        )
        page.add(cred_group)

        self.token_row = Adw.EntryRow(title="Bot Token (from @BotFather)")
        if self.telegram_service and self.telegram_service.bot_token and self.telegram_service.bot_token != "YOUR_TELEGRAM_BOT_TOKEN_HERE":
            self.token_row.set_text(self.telegram_service.bot_token)
        cred_group.add(self.token_row)

        self.user_id_row = Adw.EntryRow(title="Your Telegram User ID")
        if self.telegram_service and self.telegram_service.allowed_user_id and self.telegram_service.allowed_user_id != "YOUR_TELEGRAM_USER_ID_HERE":
            self.user_id_row.set_text(self.telegram_service.allowed_user_id)
        cred_group.add(self.user_id_row)

        self.sync_switch_row = Adw.SwitchRow(
            title="Auto-Forward Instructions &amp; Output",
            subtitle="Send execution outputs to Telegram automatically",
        )
        if self.telegram_service:
            self.sync_switch_row.set_active(self.telegram_service.auto_sync)
        cred_group.add(self.sync_switch_row)

        action_group = Adw.PreferencesGroup(title="Actions")
        page.add(action_group)

        test_row = Adw.ActionRow(title="Test Connection", subtitle="Send test verification ping")
        test_btn = Gtk.Button(label="Send Test Ping", valign=Gtk.Align.CENTER)
        test_btn.connect("clicked", self._on_test_clicked)
        test_row.add_suffix(test_btn)
        action_group.add(test_row)

        save_row = Adw.ActionRow(title="Save Settings")
        save_btn = Gtk.Button(label="Save", valign=Gtk.Align.CENTER)
        save_btn.add_css_class("suggested-action")
        save_btn.connect("clicked", self._on_save_clicked)
        save_row.add_suffix(save_btn)
        action_group.add(save_row)

        self.status_row = Adw.ActionRow(title="Status", subtitle="Ready")
        action_group.add(self.status_row)

    def _on_test_clicked(self, _):
        token = self.token_row.get_text().strip()
        user_id = self.user_id_row.get_text().strip()
        if not token or not user_id:
            self.status_row.set_subtitle("Please fill in Bot Token and User ID first.")
            return

        self.status_row.set_subtitle("Pinging Telegram Bot...")

        def ping_worker():
            url = f"https://api.telegram.org/bot{token}/sendMessage"
            payload = json.dumps(
                {
                    "chat_id": user_id,
                    "text": "<b>Fedora Terminal Assistant:</b> Connection successful! Telegram sync is active.",
                    "parse_mode": "HTML",
                }
            ).encode("utf-8")
            req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=8) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                    if data.get("ok"):
                        GLib.idle_add(
                            self.status_row.set_subtitle,
                            "Success! Test message delivered to your Telegram bot.",
                        )
                        return
                    GLib.idle_add(
                        self.status_row.set_subtitle,
                        f"Telegram error: {data.get('description')}",
                    )
            except Exception as e:
                GLib.idle_add(
                    self.status_row.set_subtitle,
                    f"Connection failed: {html.escape(str(e))}",
                )

        threading.Thread(target=ping_worker, daemon=True).start()

    def _on_save_clicked(self, _):
        token = self.token_row.get_text().strip()
        user_id = self.user_id_row.get_text().strip()
        if self.telegram_service:
            self.telegram_service.save_credentials(token, user_id)
            self.telegram_service.auto_sync = self.sync_switch_row.get_active()
        if self.on_saved_cb:
            self.on_saved_cb()
        self.close()


class SettingsDialog(Adw.PreferencesDialog):
    """Application Settings: Organized Typography, Collapsible Font Fetcher, Layout & Integrations."""

    def __init__(
        self,
        on_saved_cb: Optional[Callable] = None,
        current_model_name: str = "",
        on_open_models_cb: Optional[Callable] = None,
        on_open_accounts_cb: Optional[Callable] = None,
        on_open_telegram_cb: Optional[Callable] = None,
        on_reset_layout_cb: Optional[Callable] = None,
        *args,
        **kwargs,
    ):
        parent = kwargs.pop("parent", None)
        super().__init__(*args, **kwargs)
        self.set_title("Settings & Preferences")
        self.on_saved_cb = on_saved_cb
        self._current_model_name = current_model_name
        self._on_open_models_cb = on_open_models_cb
        self._on_open_accounts_cb = on_open_accounts_cb
        self._on_open_telegram_cb = on_open_telegram_cb
        self._on_reset_layout_cb = on_reset_layout_cb
        if parent and hasattr(self, "set_transient_for"):
            try:
                self.set_transient_for(parent)
            except Exception:
                pass
        self._suppress_live_update = False
        self._mono_families = settings_manager.get_font_choices(is_mono=True)
        self._ui_families = settings_manager.get_font_choices(is_mono=False)
        self._custom_rows = []
        self._font_search_query = ""
        self._font_include_system = False
        self._fetching_fonts = False
        self._auto_expanded_by_search = False
        self._build_ui()
        if hasattr(self, "connect"):
            try:
                self.connect("closed", lambda *_: settings_manager.save())
            except Exception:
                pass

    def _build_ui(self):
        self._build_typography_page()
        self._build_workspace_page()
        self._build_integrations_page()

    def _build_typography_page(self):
        page = Adw.PreferencesPage()
        page.set_title("Fonts & Typography")
        page.set_icon_name("preferences-desktop-font-symbolic")
        self.add(page)

        defaults = DEFAULT_SETTINGS["typography"]
        typo = settings_manager.get_all().get("typography", {})
        term_cfg = typo.get("terminal", defaults["terminal"])
        code_cfg = typo.get("code_viewer", defaults["code_viewer"])
        file_cfg = typo.get("file_explorer", defaults["file_explorer"])
        ui_cfg = typo.get("ui", defaults["ui"])

        # -------------------------------------------------------------
        # 1. Terminal View Typography Group (TOP — Immediately accessible)
        # -------------------------------------------------------------
        term_group = Adw.PreferencesGroup(
            title="Terminal Output Typography",
            description="Font family and size for the interactive execution terminal.",
        )
        page.add(term_group)

        self.term_font_row = Adw.ComboRow(title="Terminal Font Family")
        self.term_font_row.set_model(Gtk.StringList.new(self._mono_families))
        self._select_family(
            self.term_font_row,
            self._mono_families,
            term_cfg.get("font_family", defaults["terminal"]["font_family"]),
        )
        self.term_font_row.connect("notify::selected", lambda *_: self._on_value_changed())

        term_browse_btn = Gtk.Button(label="Browse System...", valign=Gtk.Align.CENTER)
        term_browse_btn.set_tooltip_text("Pick from all installed system fonts")
        term_browse_btn.connect("clicked", lambda *_: self._on_browse_system_fonts("terminal"))
        self.term_font_row.add_suffix(term_browse_btn)
        term_group.add(self.term_font_row)

        term_adj = Gtk.Adjustment(
            value=float(term_cfg.get("font_size", defaults["terminal"]["font_size"])),
            lower=7.0,
            upper=26.0,
            step_increment=0.5,
            page_increment=1.0,
        )
        self.term_size_row = Adw.SpinRow(title="Terminal Font Size (pt)", adjustment=term_adj, digits=1)
        self.term_size_row.connect("notify::value", lambda *_: self._on_value_changed())
        term_group.add(self.term_size_row)

        # -------------------------------------------------------------
        # 2. Code Viewer Typography Group
        # -------------------------------------------------------------
        code_group = Adw.PreferencesGroup(
            title="Code and File Viewer Typography",
            description="Font family and size for syntax-highlighted code editor and file inspector.",
        )
        page.add(code_group)

        self.code_font_row = Adw.ComboRow(title="Code Viewer Font Family")
        self.code_font_row.set_model(Gtk.StringList.new(self._mono_families))
        self._select_family(
            self.code_font_row,
            self._mono_families,
            code_cfg.get("font_family", defaults["code_viewer"]["font_family"]),
        )
        self.code_font_row.connect("notify::selected", lambda *_: self._on_value_changed())

        code_browse_btn = Gtk.Button(label="Browse System...", valign=Gtk.Align.CENTER)
        code_browse_btn.set_tooltip_text("Pick from all installed system fonts")
        code_browse_btn.connect("clicked", lambda *_: self._on_browse_system_fonts("code_viewer"))
        self.code_font_row.add_suffix(code_browse_btn)
        code_group.add(self.code_font_row)

        code_adj = Gtk.Adjustment(
            value=float(code_cfg.get("font_size", defaults["code_viewer"]["font_size"])),
            lower=6.5,
            upper=22.0,
            step_increment=0.5,
            page_increment=1.0,
        )
        self.code_size_row = Adw.SpinRow(title="Code Viewer Font Size (pt)", adjustment=code_adj, digits=1)
        self.code_size_row.connect("notify::value", lambda *_: self._on_value_changed())
        code_group.add(self.code_size_row)

        # -------------------------------------------------------------
        # 3. File Explorer Typography Group
        # -------------------------------------------------------------
        file_group = Adw.PreferencesGroup(
            title="Directory File Structure Typography",
            description="Font family and size for the workspace file explorer tree.",
        )
        page.add(file_group)

        self.file_font_row = Adw.ComboRow(title="File Explorer Font Family")
        self.file_font_row.set_model(Gtk.StringList.new(self._mono_families))
        self._select_family(
            self.file_font_row,
            self._mono_families,
            file_cfg.get("font_family", defaults["file_explorer"]["font_family"]),
        )
        self.file_font_row.connect("notify::selected", lambda *_: self._on_value_changed())

        file_browse_btn = Gtk.Button(label="Browse System...", valign=Gtk.Align.CENTER)
        file_browse_btn.set_tooltip_text("Pick from all installed system fonts")
        file_browse_btn.connect("clicked", lambda *_: self._on_browse_system_fonts("file_explorer"))
        self.file_font_row.add_suffix(file_browse_btn)
        file_group.add(self.file_font_row)

        file_adj = Gtk.Adjustment(
            value=float(file_cfg.get("font_size", defaults["file_explorer"]["font_size"])),
            lower=6.5,
            upper=18.0,
            step_increment=0.5,
            page_increment=1.0,
        )
        self.file_size_row = Adw.SpinRow(title="File Explorer Font Size (pt)", adjustment=file_adj, digits=1)
        self.file_size_row.connect("notify::value", lambda *_: self._on_value_changed())
        file_group.add(self.file_size_row)

        # -------------------------------------------------------------
        # 4. General UI Typography Group
        # -------------------------------------------------------------
        ui_group = Adw.PreferencesGroup(
            title="General Interface Typography",
            description="Font family and size for headers, sidebars, tabs, and general interface text.",
        )
        page.add(ui_group)

        self.ui_font_row = Adw.ComboRow(title="Interface Font Family")
        self.ui_font_row.set_model(Gtk.StringList.new(self._ui_families))
        self._select_family(
            self.ui_font_row,
            self._ui_families,
            ui_cfg.get("font_family", defaults["ui"]["font_family"]),
        )
        self.ui_font_row.connect("notify::selected", lambda *_: self._on_value_changed())

        ui_browse_btn = Gtk.Button(label="Browse System...", valign=Gtk.Align.CENTER)
        ui_browse_btn.set_tooltip_text("Pick from all installed system fonts")
        ui_browse_btn.connect("clicked", lambda *_: self._on_browse_system_fonts("ui"))
        self.ui_font_row.add_suffix(ui_browse_btn)
        ui_group.add(self.ui_font_row)

        ui_adj = Gtk.Adjustment(
            value=float(ui_cfg.get("font_size", defaults["ui"]["font_size"])),
            lower=7.5,
            upper=16.0,
            step_increment=0.5,
            page_increment=1.0,
        )
        self.ui_size_row = Adw.SpinRow(title="Interface Font Size (pt)", adjustment=ui_adj, digits=1)
        self.ui_size_row.connect("notify::value", lambda *_: self._on_value_changed())
        ui_group.add(self.ui_size_row)

        # -------------------------------------------------------------
        # 5. Downloaded Fonts — Collapsible & Searching Fetcher
        # -------------------------------------------------------------
        self.custom_group = Adw.PreferencesGroup(
            title="Downloaded Fonts &amp; Searching Fetcher",
            description="Search, fetch, and manage downloaded font sets (.ttf, .otf, .woff, .woff2) cleanly.",
        )
        page.add(self.custom_group)

        # Searching Fetcher Row (Search + Scope + Fetch Button)
        search_fetcher_row = Adw.ActionRow(
            title="Search &amp; Fetch Fonts",
            subtitle="Filter downloaded fonts or search all installed system fonts",
        )
        fetcher_controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6, valign=Gtk.Align.CENTER)

        self.font_search_entry = Gtk.SearchEntry()
        self.font_search_entry.set_placeholder_text("Search font name or path...")
        self.font_search_entry.set_size_request(210, -1)
        self.font_search_entry.connect("changed", self._on_font_search_changed)
        fetcher_controls.append(self.font_search_entry)

        self.font_scope_dropdown = Gtk.DropDown.new_from_strings(["Downloaded", "All + System"])
        self.font_scope_dropdown.set_valign(Gtk.Align.CENTER)
        self.font_scope_dropdown.set_tooltip_text("Choose whether to search downloaded fonts only or include all system fonts")
        self.font_scope_dropdown.connect("notify::selected", self._on_font_scope_changed)
        fetcher_controls.append(self.font_scope_dropdown)

        self.fetch_fonts_btn = Gtk.Button(label="↻ Fetch", valign=Gtk.Align.CENTER)
        self.fetch_fonts_btn.add_css_class("suggested-action")
        self.fetch_fonts_btn.set_tooltip_text("Scan ~/.local/share/fonts, ~/.fonts, ~/Documents/Fonts, and ~/Downloads")
        self.fetch_fonts_btn.connect("clicked", self._on_fetch_downloaded_fonts_clicked)
        fetcher_controls.append(self.fetch_fonts_btn)

        search_fetcher_row.add_suffix(fetcher_controls)
        self.custom_group.add(search_fetcher_row)

        # Collapsible Downloaded Fonts Container (Collapsed by default!)
        self.downloaded_expander = Adw.ExpanderRow(
            title="Downloaded &amp; Custom Fonts",
            subtitle="",
        )
        self.downloaded_expander.set_expanded(False)

        self._downloaded_list_box = Gtk.ListBox()
        self._downloaded_list_box.set_selection_mode(Gtk.SelectionMode.NONE)
        self._downloaded_list_box.add_css_class("boxed-list")

        self._downloaded_scroll = Gtk.ScrolledWindow()
        self._downloaded_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self._downloaded_scroll.set_max_content_height(300)
        self._downloaded_scroll.set_propagate_natural_height(True)
        self._downloaded_scroll.set_margin_top(6)
        self._downloaded_scroll.set_margin_bottom(6)
        self._downloaded_scroll.set_margin_start(8)
        self._downloaded_scroll.set_margin_end(8)
        self._downloaded_scroll.set_child(self._downloaded_list_box)

        self._downloaded_container_row = Adw.PreferencesRow()
        self._downloaded_container_row.set_activatable(False)
        self._downloaded_container_row.set_selectable(False)
        self._downloaded_container_row.set_child(self._downloaded_scroll)
        self.downloaded_expander.add_row(self._downloaded_container_row)
        self.custom_group.add(self.downloaded_expander)

        # Collapsible Import / Link Font Expander (Collapsed by default!)
        self.import_expander = Adw.ExpanderRow(
            title="Import or Link Font File / Folder",
            subtitle="Link a downloaded font path or browse .ttf, .otf, .woff, .woff2 files",
        )
        self.import_expander.set_expanded(False)

        self.font_path_row = Adw.EntryRow(title="Link Downloaded Font File Path")
        self.font_path_row.set_tooltip_text("Enter or paste the path to a downloaded font file (e.g. ~/Downloads/FiraCode-Regular.ttf)")

        link_font_btn = Gtk.Button(label="+ Link & Apply", valign=Gtk.Align.CENTER)
        link_font_btn.add_css_class("suggested-action")
        link_font_btn.set_tooltip_text("Load and immediately apply this downloaded font to the terminal")
        link_font_btn.connect("clicked", self._on_link_font_path_clicked)
        self.font_path_row.add_suffix(link_font_btn)
        self.font_path_row.connect("entry-activated", self._on_link_font_path_clicked)
        self.import_expander.add_row(self.font_path_row)

        import_row = Adw.ActionRow(
            title="Browse Files on Disk",
            subtitle="Choose a .ttf, .otf, .woff, or .woff2 file using graphical file browser",
        )
        import_btn = Gtk.Button(label="Browse File...", valign=Gtk.Align.CENTER)
        import_btn.set_tooltip_text("Select a font file from disk to install and use immediately")
        import_btn.connect("clicked", self._on_import_font_clicked)
        import_row.add_suffix(import_btn)
        self.import_expander.add_row(import_row)

        self.custom_group.add(self.import_expander)

        self.font_status_lbl = Gtk.Label(label="", xalign=0, margin_top=4, wrap=True)
        self.custom_group.add(self.font_status_lbl)

        self._rebuild_custom_font_rows()

        # -------------------------------------------------------------
        # 6. Actions Group
        # -------------------------------------------------------------
        action_group = Adw.PreferencesGroup(title="Actions and Management")
        page.add(action_group)

        action_row = Adw.ActionRow(
            title="Apply and Save Preferences",
            subtitle="Changes apply instantly in real-time across all views",
        )

        reset_btn = Gtk.Button(label="Reset Defaults", valign=Gtk.Align.CENTER)
        reset_btn.connect("clicked", self._on_reset_clicked)
        action_row.add_suffix(reset_btn)

        save_btn = Gtk.Button(label="Save", valign=Gtk.Align.CENTER)
        save_btn.add_css_class("suggested-action")
        save_btn.connect("clicked", self._on_save_clicked)
        action_row.add_suffix(save_btn)

        action_group.add(action_row)

    def _build_workspace_page(self):
        """Organized Workspace & 2D Pane Layout preferences page."""
        from ui.workspace_layout import (
            LAYOUT_PRESETS,
            build_tree_from_preset,
            detect_preset_id,
            normalize_layout_tree,
        )

        page = Adw.PreferencesPage()
        page.set_title("Workspace")
        page.set_icon_name("view-grid-symbolic")
        self.add(page)

        layout = settings_manager.get_workspace_layout()
        order = list(layout.get("section_order", ["explorer", "terminal", "code_viewer"]))
        tree = normalize_layout_tree(layout.get("layout_tree"), fallback_order=order)
        current_shape = detect_preset_id(tree)
        labels = {"explorer": "File Explorer", "terminal": "Terminal", "code_viewer": "File View"}

        layout_group = Adw.PreferencesGroup(
            title="Pane Layout &amp; 2D Arrangement",
            description="Arrange File Explorer, Terminal, and File View side by side, top/bottom, or 2+1 full/single width. You can also drag any pane header directly.",
        )
        page.add(layout_group)

        shape_titles = {p["id"]: p["title"] for p in LAYOUT_PRESETS}
        self._layout_status_row = Adw.ActionRow(
            title="Active Arrangement",
            subtitle=f"{shape_titles.get(current_shape, 'Columns')} · " + " → ".join(labels.get(k, k.title()) for k in order),
        )
        layout_group.add(self._layout_status_row)

        shape_row = Adw.ComboRow(
            title="2D Split Shape",
            subtitle="Side-by-side columns, top/bottom rows, or 2+1 full/single width",
        )
        shape_row.set_model(Gtk.StringList.new([f"{p['glyph']}  {p['title']}" for p in LAYOUT_PRESETS]))
        shape_idx = next((i for i, p in enumerate(LAYOUT_PRESETS) if p["id"] == current_shape), 0)
        shape_row.set_selected(shape_idx)
        layout_group.add(shape_row)

        order_presets = [
            ("Explorer · Terminal · File View", ["explorer", "terminal", "code_viewer"]),
            ("Explorer · File View · Terminal", ["explorer", "code_viewer", "terminal"]),
            ("Terminal · File View · Explorer", ["terminal", "code_viewer", "explorer"]),
            ("Terminal · Explorer · File View", ["terminal", "explorer", "code_viewer"]),
            ("File View · Terminal · Explorer", ["code_viewer", "terminal", "explorer"]),
        ]
        preset_row = Adw.ComboRow(
            title="Pane Slot Assignment",
            subtitle="Assigns which pane occupies slots A · B · C in the chosen shape",
        )
        preset_row.set_model(Gtk.StringList.new([p[0] for p in order_presets]))
        cur_idx = next((idx for idx, (_, p_order) in enumerate(order_presets) if p_order == order), 0)
        preset_row.set_selected(cur_idx)
        layout_group.add(preset_row)

        def _apply_combined(*_args):
            s_idx = shape_row.get_selected()
            o_idx = preset_row.get_selected()
            shape_id = LAYOUT_PRESETS[s_idx]["id"] if 0 <= s_idx < len(LAYOUT_PRESETS) else "columns"
            new_order = list(order_presets[o_idx][1]) if 0 <= o_idx < len(order_presets) else list(order)
            new_tree = build_tree_from_preset(shape_id, new_order)
            settings_manager.save_workspace_layout(new_order, layout_tree=new_tree)
            self._layout_status_row.set_subtitle(
                f"{shape_titles.get(shape_id, shape_id)} · " + " → ".join(labels.get(k, k.title()) for k in new_order)
            )
            if self._on_reset_layout_cb:
                self._on_reset_layout_cb(new_order)

        shape_row.connect("notify::selected", _apply_combined)
        preset_row.connect("notify::selected", _apply_combined)
        self.ws_shape_combo = shape_row
        self.ws_order_combo = preset_row

    def _build_integrations_page(self):
        """Organized AI Models, Accounts & Integrations quick-hub page."""
        page = Adw.PreferencesPage()
        page.set_title("Models & Integrations")
        page.set_icon_name("applications-system-symbolic")
        self.add(page)

        model_group = Adw.PreferencesGroup(
            title="AI Models &amp; APIs",
            description="Switch active reasoning model or connect external AI API keys.",
        )
        page.add(model_group)

        model_row = Adw.ActionRow(
            title="Active AI Model",
            subtitle=html.escape(self._current_model_name or "Configured via /model or sidebar"),
        )
        if self._on_open_models_cb:
            m_btn = Gtk.Button(label="Select Model...", valign=Gtk.Align.CENTER)
            m_btn.add_css_class("suggested-action")
            m_btn.connect("clicked", lambda _: (self.close(), self._on_open_models_cb()))
            model_row.add_suffix(m_btn)
        model_group.add(model_row)

        integ_group = Adw.PreferencesGroup(
            title="Accounts &amp; Remote Sync",
            description="Manage Google Antigravity accounts and Telegram bot integration.",
        )
        page.add(integ_group)

        acc_row = Adw.ActionRow(
            title="Google Antigravity Accounts",
            subtitle="1-click account switching and model quota status (/accounts)",
        )
        if self._on_open_accounts_cb:
            a_btn = Gtk.Button(label="Manage Accounts...", valign=Gtk.Align.CENTER)
            a_btn.connect("clicked", lambda _: (self.close(), self._on_open_accounts_cb()))
            acc_row.add_suffix(a_btn)
        integ_group.add(acc_row)

        tg_row = Adw.ActionRow(
            title="Telegram Bot Integration",
            subtitle="Remote task forwarding and execution notifications",
        )
        if self._on_open_telegram_cb:
            t_btn = Gtk.Button(label="Configure Bot...", valign=Gtk.Align.CENTER)
            t_btn.connect("clicked", lambda _: (self.close(), self._on_open_telegram_cb()))
            tg_row.add_suffix(t_btn)
        integ_group.add(tg_row)

    def _on_font_search_changed(self, entry):
        self._font_search_query = entry.get_text().strip()
        if self._font_search_query:
            if not self.downloaded_expander.get_expanded():
                self._auto_expanded_by_search = True
            self.downloaded_expander.set_expanded(True)
        elif self._auto_expanded_by_search and not self._font_include_system:
            self._auto_expanded_by_search = False
            self.downloaded_expander.set_expanded(False)
        self._rebuild_custom_font_rows()

    def _on_font_scope_changed(self, dropdown, _):
        self._font_include_system = (dropdown.get_selected() == 1)
        if self._font_include_system or self._font_search_query:
            self.downloaded_expander.set_expanded(True)
        self._rebuild_custom_font_rows()

    def _rebuild_custom_font_rows(self):
        """Displays filtered downloaded/system fonts inside the collapsible expander."""
        while child := self._downloaded_list_box.get_first_child():
            self._downloaded_list_box.remove(child)
        self._custom_rows = []

        total_downloaded = len(settings_manager.get_custom_fonts())
        matches = settings_manager.search_fonts(
            query=self._font_search_query,
            include_system=self._font_include_system,
        )

        if self._font_search_query or self._font_include_system:
            self.downloaded_expander.set_title(f"Matching Fonts ({len(matches)})")
            self.downloaded_expander.set_subtitle(
                f"{len(matches)} match{'es' if len(matches) != 1 else ''} • {total_downloaded} downloaded on disk"
            )
        else:
            self.downloaded_expander.set_title(f"Downloaded &amp; Custom Fonts ({total_downloaded})")
            self.downloaded_expander.set_subtitle(
                f"{total_downloaded} font families discovered • Expand or search above"
            )

        if not matches:
            empty_row = Adw.ActionRow(
                title="No matching fonts found",
                subtitle="Try a different search query or click '↻ Fetch' to scan font folders.",
            )
            self._downloaded_list_box.append(empty_row)
            self._custom_rows.append(empty_row)
            return

        max_render = 80
        for cf in matches[:max_render]:
            fam = cf.get("family", "Unknown Font")
            fname = cf.get("filename", "")
            source = cf.get("source", "Custom")
            is_custom = bool(cf.get("path"))
            sub = f"{source} • {fname}" if fname else f"{source} font"
            row = Adw.ActionRow(title=html.escape(fam), subtitle=html.escape(sub))

            # 1-click Apply to Terminal
            apply_btn = Gtk.Button(label="Terminal", valign=Gtk.Align.CENTER)
            apply_btn.add_css_class("flat")
            apply_btn.set_tooltip_text(f"Apply {fam} to Terminal")
            apply_btn.connect("clicked", self._create_apply_font_target_handler(fam, "terminal"))
            row.add_suffix(apply_btn)

            # Target MenuButton (Apply to Code / Explorer / UI)
            target_menu = Gtk.MenuButton(label="Apply to ▾", valign=Gtk.Align.CENTER)
            target_menu.add_css_class("flat")
            target_pop = Gtk.Popover()
            t_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            t_box.set_margin_top(4)
            t_box.set_margin_bottom(4)
            t_box.set_margin_start(4)
            t_box.set_margin_end(4)
            for part_key, part_lbl in (
                ("terminal", "Terminal Output"),
                ("code_viewer", "Code & File Viewer"),
                ("file_explorer", "File Explorer"),
                ("ui", "General Interface (UI)"),
            ):
                p_btn = Gtk.Button(label=part_lbl)
                p_btn.add_css_class("flat")
                p_btn.connect(
                    "clicked",
                    lambda _, p=part_key, f=fam, pop=target_pop: (
                        pop.popdown(),
                        self._apply_font_to_target(f, p),
                    ),
                )
                t_box.append(p_btn)
            target_pop.set_child(t_box)
            target_menu.set_popover(target_pop)
            row.add_suffix(target_menu)

            if is_custom:
                del_btn = Gtk.Button(icon_name="user-trash-symbolic", valign=Gtk.Align.CENTER)
                del_btn.add_css_class("flat")
                del_btn.set_tooltip_text(f"Remove {fam} from downloaded fonts list")
                del_btn.connect("clicked", self._create_remove_custom_font_handler(fam))
                row.add_suffix(del_btn)

            self._downloaded_list_box.append(row)
            self._custom_rows.append(row)

        if len(matches) > max_render:
            more_row = Adw.ActionRow(
                title=f"Showing first {max_render} of {len(matches)} fonts",
                subtitle="Type in the search box above to narrow down results.",
            )
            self._downloaded_list_box.append(more_row)
            self._custom_rows.append(more_row)

    def _apply_font_to_target(self, fam: str, part: str):
        self._set_font_for_part(part, fam)
        part_title = part.replace("_", " ").title()
        self.font_status_lbl.set_markup(
            f"<span color='#54d19b'>✓ Applied <b>{html.escape(fam)}</b> to {html.escape(part_title)}</span>"
        )

    def _create_apply_font_target_handler(self, fam: str, part: str = "terminal"):
        def _handler(_):
            self._apply_font_to_target(fam, part)
        return _handler

    def _create_apply_custom_font_handler(self, fam: str):
        return self._create_apply_font_target_handler(fam, "terminal")

    def _create_remove_custom_font_handler(self, fam: str):
        def _handler(_):
            settings_manager.remove_custom_font(fam)
            self.font_status_lbl.set_markup(f"<span color='#ef7a85'>Removed {html.escape(fam)} from custom fonts</span>")
            self._refresh_models()
            self._rebuild_custom_font_rows()
            self._on_value_changed()
        return _handler

    def _on_link_font_path_clicked(self, _):
        """Links and installs a downloaded font path directly from user input."""
        raw_path = self.font_path_row.get_text().strip()
        if not raw_path:
            self.font_status_lbl.set_markup("<span color='#ef7a85'>Please enter a font file path (e.g. ~/Downloads/FiraCode-Regular.ttf)</span>")
            return
        entry = settings_manager.import_font_file(raw_path, set_as_terminal_font=True)
        if entry:
            fam = entry["family"]
            self.font_path_row.set_text("")
            self.font_status_lbl.set_markup(f"<span color='#54d19b'>✓ Successfully linked and applied font: <b>{html.escape(fam)}</b></span>")
            self._refresh_models()
            self._rebuild_custom_font_rows()
            self._select_family(self.term_font_row, self._mono_families, fam)
            self._on_value_changed()
        else:
            self.font_status_lbl.set_markup(f"<span color='#ef7a85'>✗ Could not load font from: {html.escape(raw_path)} (file not found or unsupported format)</span>")

    def _on_import_font_clicked(self, _):
        """Opens file dialog to import a .ttf/.otf/.woff font file."""
        try:
            dialog = Gtk.FileDialog.new()
            dialog.set_title("Select Custom Font File (.ttf, .otf, .woff, .woff2)")

            filter_font = Gtk.FileFilter.new()
            filter_font.set_name("Font Files (*.ttf, *.otf, *.woff, *.woff2)")
            filter_font.add_pattern("*.ttf")
            filter_font.add_pattern("*.otf")
            filter_font.add_pattern("*.woff")
            filter_font.add_pattern("*.woff2")

            filters = Gio.ListStore.new(Gtk.FileFilter)
            filters.append(filter_font)
            dialog.set_filters(filters)

            def _on_file_selected(d, res):
                try:
                    gfile = d.open_finish(res)
                    if gfile:
                        path = gfile.get_path()
                        entry = settings_manager.import_font_file(path, set_as_terminal_font=True)
                        if entry:
                            fam = entry["family"]
                            self.font_status_lbl.set_markup(f"<span color='#54d19b'>✓ Imported and applied font: <b>{html.escape(fam)}</b></span>")
                            self._refresh_models()
                            self._rebuild_custom_font_rows()
                            self._select_family(self.term_font_row, self._mono_families, fam)
                            self._on_value_changed()
                        else:
                            self.font_status_lbl.set_markup("<span color='#ef7a85'>✗ Could not import font file</span>")
                except Exception:
                    pass

            dialog.open(self, None, _on_file_selected)
        except Exception as e:
            self.font_status_lbl.set_markup(f"<span color='#ef7a85'>✗ Error opening file picker: {html.escape(str(e))}</span>")

    def _on_fetch_downloaded_fonts_clicked(self, _):
        """Scans and fetches all custom downloaded font sets from disk asynchronously."""
        if self._fetching_fonts:
            return
        self._fetching_fonts = True
        self.fetch_fonts_btn.set_sensitive(False)
        self.fetch_fonts_btn.set_label("Scanning...")
        self.font_status_lbl.set_markup("<span color='#79b7ee'>Scanning downloaded font folders...</span>")

        def _worker():
            try:
                fonts = settings_manager.fetch_downloaded_fonts(auto_save=True)
                err = None
            except Exception as e:
                fonts = []
                err = str(e)

            def _apply():
                self._fetching_fonts = False
                self.fetch_fonts_btn.set_sensitive(True)
                self.fetch_fonts_btn.set_label("↻ Fetch")
                if err:
                    self.font_status_lbl.set_markup(f"<span color='#ef7a85'>✗ Error scanning fonts: {html.escape(err)}</span>")
                    return False
                count = len(fonts)
                fams = ", ".join(f["family"] for f in fonts[:5])
                if count > 5:
                    fams += f", +{count - 5} more"
                self.font_status_lbl.set_markup(
                    f"<span color='#54d19b'>✓ Found and linked {count} font sets: <b>{html.escape(fams)}</b></span>"
                )
                self._refresh_models()
                self._rebuild_custom_font_rows()
                self._on_value_changed()
                self.downloaded_expander.set_expanded(True)
                return False

            GLib.idle_add(_apply)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_browse_system_fonts(self, part: str):
        """Opens native FontDialog to browse and choose from all installed system fonts."""
        try:
            font_dialog = Gtk.FontDialog.new()
            part_name = part.replace("_", " ").title()
            font_dialog.set_title(f"Select Font for {part_name}")

            def _on_font_selected(d, res):
                try:
                    family = d.choose_family_finish(res)
                    if family:
                        fam_name = family.get_name()
                        self._set_font_for_part(part, fam_name)
                        self.font_status_lbl.set_markup(f"<span color='#54d19b'>✓ Set {part_name} font to: <b>{html.escape(fam_name)}</b></span>")
                except Exception:
                    pass

            font_dialog.choose_family(self, None, None, _on_font_selected)
        except Exception as e:
            self.font_status_lbl.set_markup(f"<span color='#ef7a85'>✗ Font picker error: {html.escape(str(e))}</span>")

    def _set_font_for_part(self, part: str, font_family: str):
        """Sets selected font for a specific UI section and triggers instant live update."""
        is_ui = (part == "ui")
        families = self._ui_families if is_ui else self._mono_families
        if font_family not in families:
            families.insert(0, font_family)

        self._suppress_live_update = True
        try:
            if part == "terminal":
                self.term_font_row.set_model(Gtk.StringList.new(self._mono_families))
                self._select_family(self.term_font_row, self._mono_families, font_family)
            elif part == "code_viewer":
                self.code_font_row.set_model(Gtk.StringList.new(self._mono_families))
                self._select_family(self.code_font_row, self._mono_families, font_family)
            elif part == "file_explorer":
                self.file_font_row.set_model(Gtk.StringList.new(self._mono_families))
                self._select_family(self.file_font_row, self._mono_families, font_family)
            elif part == "ui":
                self.ui_font_row.set_model(Gtk.StringList.new(self._ui_families))
                self._select_family(self.ui_font_row, self._ui_families, font_family)
        finally:
            self._suppress_live_update = False

        self._on_value_changed()

    def _refresh_models(self):
        """Refreshes all ComboRow models with current font choices."""
        term_cur = self._get_selected_family(self.term_font_row, self._mono_families)
        code_cur = self._get_selected_family(self.code_font_row, self._mono_families)
        file_cur = self._get_selected_family(self.file_font_row, self._mono_families)
        ui_cur = self._get_selected_family(self.ui_font_row, self._ui_families)

        self._mono_families = settings_manager.get_font_choices(is_mono=True)
        self._ui_families = settings_manager.get_font_choices(is_mono=False)

        self._suppress_live_update = True
        try:
            self.term_font_row.set_model(Gtk.StringList.new(self._mono_families))
            self._select_family(self.term_font_row, self._mono_families, term_cur)

            self.code_font_row.set_model(Gtk.StringList.new(self._mono_families))
            self._select_family(self.code_font_row, self._mono_families, code_cur)

            self.file_font_row.set_model(Gtk.StringList.new(self._mono_families))
            self._select_family(self.file_font_row, self._mono_families, file_cur)

            self.ui_font_row.set_model(Gtk.StringList.new(self._ui_families))
            self._select_family(self.ui_font_row, self._ui_families, ui_cur)
        finally:
            self._suppress_live_update = False

    def _select_family(self, combo: Adw.ComboRow, families: List[str], current: str):
        for idx, fam in enumerate(families):
            if fam.lower() == current.lower():
                combo.set_selected(idx)
                return
        combo.set_selected(0)

    def _get_selected_family(self, combo: Adw.ComboRow, families: List[str]) -> str:
        idx = combo.get_selected()
        if 0 <= idx < len(families):
            return families[idx]
        return families[0]

    def _on_value_changed(self):
        if self._suppress_live_update:
            return
        # Collect values
        term_fam = self._get_selected_family(self.term_font_row, self._mono_families)
        term_sz = self.term_size_row.get_value()

        code_fam = self._get_selected_family(self.code_font_row, self._mono_families)
        code_sz = self.code_size_row.get_value()

        file_fam = self._get_selected_family(self.file_font_row, self._mono_families)
        file_sz = self.file_size_row.get_value()

        ui_fam = self._get_selected_family(self.ui_font_row, self._ui_families)
        ui_sz = self.ui_size_row.get_value()

        settings_manager.set_typography("terminal", term_fam, term_sz)
        settings_manager.set_typography("code_viewer", code_fam, code_sz)
        settings_manager.set_typography("file_explorer", file_fam, file_sz)
        settings_manager.set_typography("ui", ui_fam, ui_sz)
        settings_manager.save()

        # Apply live CSS update instantly
        from ui.css import apply_typography_settings
        apply_typography_settings(settings_manager.get_all())

    def _on_reset_clicked(self, _):
        self._suppress_live_update = True
        try:
            defaults = settings_manager.reset_to_defaults()
            typo = defaults.get("typography", {})
            d_typo = DEFAULT_SETTINGS["typography"]
            term_cfg = typo.get("terminal", d_typo["terminal"])
            code_cfg = typo.get("code_viewer", d_typo["code_viewer"])
            file_cfg = typo.get("file_explorer", d_typo["file_explorer"])
            ui_cfg = typo.get("ui", d_typo["ui"])

            self._select_family(self.term_font_row, self._mono_families, term_cfg.get("font_family", d_typo["terminal"]["font_family"]))
            self.term_size_row.set_value(float(term_cfg.get("font_size", d_typo["terminal"]["font_size"])))

            self._select_family(self.code_font_row, self._mono_families, code_cfg.get("font_family", d_typo["code_viewer"]["font_family"]))
            self.code_size_row.set_value(float(code_cfg.get("font_size", d_typo["code_viewer"]["font_size"])))

            self._select_family(self.file_font_row, self._mono_families, file_cfg.get("font_family", d_typo["file_explorer"]["font_family"]))
            self.file_size_row.set_value(float(file_cfg.get("font_size", d_typo["file_explorer"]["font_size"])))

            self._select_family(self.ui_font_row, self._ui_families, ui_cfg.get("font_family", d_typo["ui"]["font_family"]))
            self.ui_size_row.set_value(float(ui_cfg.get("font_size", d_typo["ui"]["font_size"])))

            from ui.css import apply_typography_settings
            apply_typography_settings(defaults)
        finally:
            self._suppress_live_update = False

    def _on_save_clicked(self, _):
        self._on_value_changed()
        settings_manager.save()
        if self.on_saved_cb:
            self.on_saved_cb()
        self.close()

