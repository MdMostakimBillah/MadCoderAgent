#!/usr/bin/env python3
"""
GNOME System AI Assistant (gnome-assistant)
===========================================
A native GTK4 / Libadwaita desktop interface where:
1. Terminal Playground: Working canvas with rich syntax, diffs, and live agent thinking.
2. Minimal Input Dock: Libadwaita pill entry with command history, file attachments, and stdin support.
3. Modular Sidebar: Tactile navigation cards, conversation sessions list, and colored resource gauges.
4. Telegram Task Queue: Two-way synchronization banner with real-time automated task execution.
"""

import atexit
import html
import json
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

# Force rock-solid and ultra-fast OpenGL renderer on Linux
if sys.platform.startswith("linux"):
    os.environ.setdefault("GSK_RENDERER", "gl")

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Pango", "1.0")

try:
    gi.require_version("GtkSource", "5")
    from gi.repository import GtkSource
    HAS_GTKSOURCE = True
except Exception:
    HAS_GTKSOURCE = False

from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango

try:
    import psutil
    HAS_PSUTIL = True
except ImportError:
    HAS_PSUTIL = False

try:
    import voice_manager
except Exception:
    voice_manager = None

import helium_helper

# Core & UI Modular Architecture Imports
from core.config import (
    BASE_DIR,
    PROJECT_DIR,
    ENV_FILE,
    TASKS_FILE,
    STATE_FILE,
    SAVED_SESSIONS_FILE,
    ACTIVE_INSTRUCTION_FILE,
    OFFSET_FILE,
    LOGO_PATH,
    ASSETS_DIR,
    AVAILABLE_MODELS,
    AVAILABLE_MODES,
    BUILTIN_MODELS,
    SLASH_COMMANDS,
    SPINNER_FRAMES,
    format_relative_time,
    get_default_model,
    get_extended_env,
    get_allowed_user_ids,
    refresh_builtin_models_from_agy,
)
from core.settings import settings_manager
from core.autodev import (
    augment_prompt_for_autodev,
    format_helium_report_for_terminal,
    needs_autonomous_browser_workflow,
)
from core.decorators import safe_call, measure_time, debounce, glib_idle, ttl_cache
from core.icons import KoraIconManager, SystemIconManager
from core.tasks import TelegramTaskManager, task_manager
from core.telegram_service import (
    TelegramService,
    format_telegram_agent_summary,
    markdown_to_telegram_html,
    telegram_service,
)
from core.accounts import AntigravityAccountManager
from core.engine import InstructionEngine
from core.runner import (
    build_agy_args,
    parse_step,
    run_shell_command,
    kill_process_safely,
    clean_val,
    ToolAction,
    ParsedTranscriptStep,
)

from core.custom_models import custom_models_manager
from core.model_limits import model_limit_fetcher
from core.updater import updater, auto_update_enabled, reexec_current_process
from ui.css import CUSTOM_CSS, load_custom_css
from ui.session_tab import SessionTab
from ui.dialogs import AccountManagerDialog, ModelSelectorDialog, AddCustomModelDialog, TelegramConfigDialog, SettingsDialog
from ui.pip_terminal import PipTerminalCard
from ui.code_viewer import AgentCodeViewer
from ui.explorer import VSCodeExplorerView
from ui.workspace_layout import (
    WorkspaceLayoutManager,
    WorkspaceSectionPane,
    build_tree_from_preset,
    detect_preset_id,
    flatten_tree_leaves,
    normalize_layout_tree,
)
from ui.terminal_renderer import TerminalRenderer
from ui.popovers import (
    create_account_popover,
    create_mode_popover,
    create_voice_popover,
    create_workspace_layout_popover,
)
from ui.task_banner import TelegramTaskBanner
from ui.input_dock import InputDock
from ui.sidebar import AssistantSidebar


class SystemAssistantWindow(Adw.ApplicationWindow):
    """Primary Window featuring Terminal Playground & Content-Height Sidebar."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.set_default_size(1040, 780)
        self.set_size_request(450, 500)
        self.set_title("System Assistant")
        try:
            self.set_icon_name("io.github.antigravity.SystemChatAgent")
        except Exception:
            pass

        # Core Services
        self.engine = InstructionEngine()
        self.account_manager = AntigravityAccountManager()
        self.task_manager = task_manager
        self.telegram = telegram_service

        # Multi-Session Tabs State
        self.tabs: List[SessionTab] = []
        self._active_tab_id: int = 1
        self._tab_counter: int = 0
        self._running: bool = True
        self._network_offline: bool = False
        self._is_executing_task: bool = False
        self._pending_restart_update: Optional[Dict[str, Any]] = None

        self.connect("close-request", self._on_window_close_request)

        # Build UI & Tabs
        self._build_ui()
        self._add_session_tab(label="Session 1")

        # Global Window Shortcut Controller (Ctrl+B for sidebar toggle, Ctrl+Shift+E for explorer)
        key_ctrl = Gtk.EventControllerKey()
        key_ctrl.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        def _on_key_pressed(controller, keyval, keycode, state):
            ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
            shift = bool(state & Gdk.ModifierType.SHIFT_MASK)
            if ctrl and not shift and keyval in (Gdk.KEY_b, Gdk.KEY_B):
                self._toggle_sidebar()
                return True
            if ctrl and shift and keyval in (Gdk.KEY_e, Gdk.KEY_E):
                self.explorer_toggle_btn.set_active(not self.explorer_toggle_btn.get_active())
                return True
            if ctrl and keyval in (Gdk.KEY_o, Gdk.KEY_O):
                tab = self._active_tab
                buf = tab.term_buffer if tab else None
                sections = list((getattr(buf, "_activity_sections", None) or {}).values()) if buf else []
                live_secs = [s for s in sections if not s.header_start_mark.get_deleted()]
                if live_secs:
                    if shift:
                        any_open = any(not s.collapsed for s in live_secs)
                        for s in live_secs:
                            TerminalRenderer.set_activity_collapsed(s, any_open)
                    else:
                        TerminalRenderer.toggle_activity_section(live_secs[-1])
                    return True
            return False
        key_ctrl.connect("key-pressed", _on_key_pressed)
        self.add_controller(key_ctrl)

        # Start non-blocking background pollers
        self._start_metrics_poller()
        self._start_telegram_task_poller()
        self._start_telegram_api_worker()
        self._start_update_poller()

        # Check and resume interrupted task if crashed or power was lost
        GLib.idle_add(self._check_and_resume_crashed_instruction)
        # Warm latest `agy models`, live model limits, and downloaded fonts asynchronously in background
        active_email = self.account_manager.get_active_email() if self.account_manager else ""
        threading.Thread(target=lambda: refresh_builtin_models_from_agy(timeout=12.0, account_email=active_email), daemon=True).start()
        threading.Thread(target=lambda: settings_manager.fetch_downloaded_fonts(auto_save=True), daemon=True).start()
        threading.Thread(target=self._warm_model_limits_worker, daemon=True).start()

    # ---------------------------------------------------------------------------
    # Active Session Tab Property Accessors (Backward compatibility)
    # ---------------------------------------------------------------------------
    @property
    def _active_tab(self) -> Optional[SessionTab]:
        for tab in self.tabs:
            if tab.tab_id == self._active_tab_id:
                return tab
        return self.tabs[0] if self.tabs else None

    @property
    def term_view(self) -> Optional[Gtk.TextView]:
        t = self._active_tab
        return t.term_view if t else None

    @property
    def term_buffer(self) -> Optional[Gtk.TextBuffer]:
        t = self._active_tab
        return t.term_buffer if t else None

    @property
    def term_scroll(self) -> Optional[Gtk.ScrolledWindow]:
        t = self._active_tab
        return t.term_scroll if t else None

    @property
    def active_process(self):
        t = self._active_tab
        return t.active_process if t else None

    @active_process.setter
    def active_process(self, v):
        t = self._active_tab
        if t:
            t.active_process = v

    @property
    def active_thread(self):
        t = self._active_tab
        return t.active_thread if t else None

    @active_thread.setter
    def active_thread(self, v):
        t = self._active_tab
        if t:
            t.active_thread = v

    # ---------------------------------------------------------------------------
    # UI Layout Construction
    # ---------------------------------------------------------------------------
    def _build_ui(self):
        root_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        root_box.add_css_class("chat-window")
        root_box.set_vexpand(True)
        root_box.set_hexpand(True)
        root_box.set_valign(Gtk.Align.FILL)
        root_box.set_margin_bottom(0)
        self.set_content(root_box)

        # 1. HeaderBar — default Adwaita top panel:
        #    [sidebar toggle] [logo + MadCoder Agent] [session tabs] … [account] [menu ▾]
        self.header = Adw.HeaderBar()
        self.header.add_css_class("minimal-top-panel")
        self.header.set_size_request(-1, 40)
        self.header.set_margin_bottom(0)
        root_box.append(self.header)

        # Software branding button (clicking logo toggles Assistant Sidebar)
        self.brand_btn = Gtk.Button()
        self.brand_btn.add_css_class("flat")
        self.brand_btn.add_css_class("top-panel-brand-btn")
        self.brand_btn.set_cursor_from_name("pointer")
        self.brand_btn.set_tooltip_text("Toggle Assistant Sidebar (Ctrl+B)")
        self.brand_btn.set_valign(Gtk.Align.CENTER)
        self.brand_btn.connect("clicked", lambda _: self._toggle_sidebar())

        brand_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        brand_box.add_css_class("top-panel-center-widget")
        brand_box.set_valign(Gtk.Align.CENTER)
        if LOGO_PATH.exists():
            logo_img = Gtk.Image.new_from_file(str(LOGO_PATH))
            logo_img.set_pixel_size(24)
            logo_img.add_css_class("top-panel-software-logo")
            brand_box.append(logo_img)
        else:
            fallback_ico = Gtk.Image.new_from_icon_name("system-run-symbolic")
            fallback_ico.set_pixel_size(22)
            brand_box.append(fallback_ico)

        title_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        title_box.add_css_class("top-panel-title-box")
        title_box.set_valign(Gtk.Align.CENTER)
        main_title = Gtk.Label(label="MadCoder Agent")
        main_title.add_css_class("top-panel-main-title")
        main_title.set_halign(Gtk.Align.START)
        sub_title = Gtk.Label(label="v1.5.3")
        sub_title.add_css_class("top-panel-sub-path")
        sub_title.set_halign(Gtk.Align.START)
        title_box.append(main_title)
        title_box.append(sub_title)
        brand_box.append(title_box)

        self.brand_btn.set_child(brand_box)
        self.brand_btn.set_valign(Gtk.Align.CENTER)
        self.header.pack_start(self.brand_btn)

        # Directory File Structure Sidebar Toggle Button (closed on first launch)
        self.explorer_toggle_btn = Gtk.ToggleButton()
        self.explorer_toggle_btn.add_css_class("flat")
        self.explorer_toggle_btn.add_css_class("menu-row-btn")
        self.explorer_toggle_btn.set_active(False)
        self.explorer_toggle_btn.set_tooltip_text("Toggle Directory File Structure (Ctrl+Shift+E)")

        # Session tab strip — hidden while a single session is open so the
        # top panel stays clean; it appears automatically once a second
        # session exists. ("New Session" lives in the dropdown.)
        self.tabs_bar_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        self.tabs_bar_box.add_css_class("header-tabs-strip")
        self.tabs_bar_box.set_visible(False)
        self.header.pack_start(self.tabs_bar_box)

        # Connect toggles after the widgets they control are declared safe to touch.
        self.explorer_toggle_btn.connect("toggled", self._on_explorer_toggled)

        # ------------------------------------------------------------------
        # One consolidated dropdown for every top-panel icon action:
        # sidebar / explorer / split / stream toggles, new session, clear
        # terminal, voice gateway, Telegram and settings. The only icon left
        # in the header is the menu button itself.
        # ------------------------------------------------------------------
        menu_pop = Gtk.Popover()
        menu_pop.add_css_class("header-actions-popover")
        menu_pop.set_autohide(True)

        menu_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        menu_box.set_margin_top(4)
        menu_box.set_margin_bottom(4)
        menu_box.set_margin_start(4)
        menu_box.set_margin_end(4)

        def _menu_row(btn: Gtk.Widget, icon_name: str, label: str) -> Gtk.Widget:
            """Lay an action button out as a full-width [icon] [label] row."""
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            ico = Gtk.Image.new_from_icon_name(icon_name)
            ico.set_pixel_size(16)
            row.append(ico)
            lbl = Gtk.Label(label=label)
            lbl.set_halign(Gtk.Align.START)
            lbl.set_hexpand(True)
            lbl.set_ellipsize(Pango.EllipsizeMode.END)
            row.append(lbl)
            btn.set_child(row)
            btn.set_hexpand(True)
            return btn

        def _menu_action(fn) -> None:
            """Dismiss the dropdown, then run the action."""
            def _handler(_btn):
                menu_pop.popdown()
                fn()
            return _handler

        def _menu_sep() -> None:
            sep = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
            sep.set_margin_top(4)
            sep.set_margin_bottom(4)
            menu_box.append(sep)

        # --- Pane toggles (menu stays open so their state stays visible) ---
        menu_sidebar_btn = Gtk.Button()
        menu_sidebar_btn.add_css_class("flat")
        menu_sidebar_btn.add_css_class("menu-row-btn")
        menu_sidebar_btn.set_tooltip_text("Toggle Assistant Sidebar (Ctrl+B)")
        menu_sidebar_btn.connect(
            "clicked",
            _menu_action(self._toggle_sidebar)
        )
        _menu_row(menu_sidebar_btn, "sidebar-show-symbolic", "Assistant Sidebar")
        menu_box.append(menu_sidebar_btn)

        _menu_row(self.explorer_toggle_btn, "folder-symbolic", "File Explorer")
        menu_box.append(self.explorer_toggle_btn)

        _menu_sep()

        # --- View toggles (dismiss: the point is to see the view change) ---
        self.split_toggle_btn = Gtk.Button()
        self.split_toggle_btn.add_css_class("flat")
        self.split_toggle_btn.add_css_class("menu-row-btn")
        self.split_toggle_btn.set_tooltip_text("Toggle Side-by-Side Split View (Terminal & Code File)")
        self.split_toggle_btn.connect("clicked", _menu_action(self._on_toggle_split_view))
        _menu_row(self.split_toggle_btn, "view-dual-symbolic", "Split View")
        menu_box.append(self.split_toggle_btn)

        self.stream_toggle_btn = Gtk.Button()
        self.stream_toggle_btn.add_css_class("flat")
        self.stream_toggle_btn.add_css_class("menu-row-btn")
        self.stream_toggle_btn.set_tooltip_text("Toggle Live Streaming View (Code View + Floating Stream Terminal)")
        self.stream_toggle_btn.connect("clicked", _menu_action(self._on_toggle_stream_view))
        _menu_row(self.stream_toggle_btn, "window-pop-out-symbolic", "Live Stream View")
        menu_box.append(self.stream_toggle_btn)

        self.layout_menu_btn = Gtk.Button()
        self.layout_menu_btn.add_css_class("flat")
        self.layout_menu_btn.add_css_class("menu-row-btn")
        self.layout_menu_btn.set_tooltip_text(
            "Organize Workspace Panes (Side-by-Side, Top/Bottom, 2+1 Full Width & Single Width)"
        )

        def _layout_from_menu(_btn) -> None:
            menu_pop.popdown()
            GLib.idle_add(lambda: (self._on_workspace_layout_btn_clicked(self.menu_btn), False)[1])

        self.layout_menu_btn.connect("clicked", _layout_from_menu)
        _menu_row(self.layout_menu_btn, "view-grid-symbolic", "Workspace Layout")
        menu_box.append(self.layout_menu_btn)

        _menu_sep()

        # --- Sessions ---
        self.new_tab_btn = Gtk.Button()
        self.new_tab_btn.add_css_class("flat")
        self.new_tab_btn.add_css_class("menu-row-btn")
        self.new_tab_btn.set_tooltip_text("New Independent Conversation Session")
        self.new_tab_btn.connect("clicked", _menu_action(self._add_session_tab))
        _menu_row(self.new_tab_btn, "tab-new-symbolic", "New Session")
        menu_box.append(self.new_tab_btn)

        self.clear_btn = Gtk.Button()
        self.clear_btn.add_css_class("flat")
        self.clear_btn.add_css_class("menu-row-btn")
        self.clear_btn.set_tooltip_text("Clear terminal output")
        self.clear_btn.connect("clicked", _menu_action(self._clear_terminal))
        _menu_row(self.clear_btn, "edit-clear-symbolic", "Clear Terminal")
        menu_box.append(self.clear_btn)

        _menu_sep()

        # --- Tools ---
        self.model_menu_btn = Gtk.Button()
        self.model_menu_btn.add_css_class("flat")
        self.model_menu_btn.add_css_class("menu-row-btn")
        self.model_menu_btn.set_tooltip_text(f"Switch AI Model ({self.engine.model_name})")
        self.model_menu_btn.connect("clicked", _menu_action(self._on_change_model_clicked))
        _menu_row(self.model_menu_btn, "cpu-symbolic", f"AI Model: {self.engine.model_name}")
        menu_box.append(self.model_menu_btn)

        self.voice_btn = Gtk.Button()
        self.voice_btn.add_css_class("flat")
        self.voice_btn.add_css_class("menu-row-btn")
        self.voice_btn.set_tooltip_text("Live Voice Gateway")

        def _voice_from_menu(_btn) -> None:
            # Dismiss first, then anchor the voice popover to the dropdown
            # button — the row itself is unmapped once the menu is gone.
            menu_pop.popdown()
            GLib.idle_add(lambda: (self._on_voice_btn_clicked(self.menu_btn), False)[1])

        self.voice_btn.connect("clicked", _voice_from_menu)
        _menu_row(self.voice_btn, "audio-headset-symbolic", "Voice Gateway")
        menu_box.append(self.voice_btn)

        self.telegram_btn = Gtk.Button()
        self.telegram_btn.add_css_class("flat")
        self.telegram_btn.add_css_class("menu-row-btn")
        self.telegram_btn.set_tooltip_text("Configure Telegram Bot")
        self.telegram_btn.connect("clicked", _menu_action(lambda: self._on_telegram_btn_clicked(None)))
        _menu_row(self.telegram_btn, "send-to-symbolic", "Telegram Bot")
        menu_box.append(self.telegram_btn)

        self.settings_btn = Gtk.Button()
        self.settings_btn.add_css_class("flat")
        self.settings_btn.add_css_class("menu-row-btn")
        self.settings_btn.set_tooltip_text("Settings & Typography Preferences (/settings)")
        self.settings_btn.connect("clicked", _menu_action(self._on_settings_btn_clicked))
        _menu_row(self.settings_btn, "emblem-system-symbolic", "Settings")
        menu_box.append(self.settings_btn)

        self.update_btn = Gtk.Button()
        self.update_btn.add_css_class("flat")
        self.update_btn.add_css_class("menu-row-btn")
        self.update_btn.set_tooltip_text("Check & install latest GitHub updates (/update)")
        self.update_btn.connect("clicked", _menu_action(self._on_check_updates_clicked))
        self._update_menu_lbl_box = _menu_row(self.update_btn, "software-update-available-symbolic", "Check for Updates")
        menu_box.append(self.update_btn)

        menu_pop.set_child(menu_box)

        # The single top-panel dropdown button (only icon left in the header).
        self.menu_btn = Gtk.MenuButton()
        self.menu_btn.add_css_class("flat")
        self.menu_btn.add_css_class("top-panel-icon-btn")
        self.menu_btn.set_icon_name("open-menu-symbolic")
        self.menu_btn.set_tooltip_text(
            "Menu — sidebar, explorer, views, sessions, voice, Telegram, settings"
        )
        self.menu_btn.set_valign(Gtk.Align.CENTER)
        self.menu_btn.set_popover(menu_pop)
        self.menu_pop = menu_pop
        # pack_end: the first packed widget renders rightmost, so packing the
        # menu now (before account_btn below) leaves it at the far right,
        # immediately left of the window controls.
        self.header.pack_end(self.menu_btn)

        # Account Switcher (moved out of the sidebar into the top panel)
        self.account_btn = Gtk.Button()
        self.account_btn.add_css_class("flat")
        self.account_btn.add_css_class("top-panel-account-btn")
        self.account_btn.set_valign(Gtk.Align.CENTER)
        self.account_btn.set_tooltip_text("Switch or manage Google Accounts (/account)")

        acct_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=7)
        acct_ico = Gtk.Image.new_from_icon_name("avatar-default-symbolic")
        acct_ico.set_pixel_size(16)
        acct_ico.add_css_class("top-panel-account-icon")
        acct_row.append(acct_ico)

        active_email = ""
        if self.account_manager:
            if hasattr(self.account_manager, "get_active_email"):
                active_email = self.account_manager.get_active_email()
            elif hasattr(self.account_manager, "get_active_account_email"):
                active_email = self.account_manager.get_active_account_email()

        self.account_btn_lbl = Gtk.Label(label=active_email or "Sign in / API")
        self.account_btn_lbl.add_css_class("top-panel-account-email")
        self.account_btn_lbl.set_halign(Gtk.Align.START)
        self.account_btn_lbl.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        self.account_btn_lbl.set_max_width_chars(30)
        acct_row.append(self.account_btn_lbl)

        acct_chev = Gtk.Image.new_from_icon_name("pan-end-symbolic")
        acct_chev.set_pixel_size(12)
        acct_chev.add_css_class("top-panel-account-chev")
        acct_row.append(acct_chev)

        self.account_btn.set_child(acct_row)
        self.account_btn.connect("clicked", lambda _: self._on_account_btn_clicked())
        self.header.pack_end(self.account_btn)

        # Hidden until a background GitHub update has been downloaded and awaits restart
        self.update_ready_btn = Gtk.Button(label="↻ Update Ready")
        self.update_ready_btn.add_css_class("suggested-action")
        self.update_ready_btn.set_valign(Gtk.Align.CENTER)
        self.update_ready_btn.set_tooltip_text("Latest update downloaded from GitHub — click to restart & apply")
        self.update_ready_btn.set_visible(False)
        self.update_ready_btn.connect("clicked", lambda _: self._restart_application())
        self.header.pack_end(self.update_ready_btn)

        # Ensure Adw.HeaderBar windowcontrols (minimize/close) vertically center
        # at the exact same height and baseline as account_btn and menu_btn.
        self._align_header_controls()
        self.header.connect("realize", lambda _: self._align_header_controls())

        # 2. Main Resizable Paned (Sidebar <-> Main Playground)
        #    Uses an Overlay so the watermark floats on top without taking
        #    vertical layout space (prevents bottom gap).
        self.content_overlay = Gtk.Overlay()
        self.content_overlay.set_vexpand(True)
        self.content_overlay.set_hexpand(True)
        self.content_overlay.set_valign(Gtk.Align.FILL)
        self.content_overlay.set_margin_bottom(0)
        root_box.append(self.content_overlay)

        self.paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        self.paned.add_css_class("sidebar-resizable-paned")
        self.paned.set_shrink_start_child(False)
        self.paned.set_shrink_end_child(False)
        self.paned.set_vexpand(True)
        self.paned.set_hexpand(True)
        self.paned.set_valign(Gtk.Align.FILL)
        self.paned.set_margin_bottom(0)
        self.paned.set_position(self.engine.get_persisted_sidebar_width(260))
        self.paned.connect("notify::position", self._on_paned_position_changed)
        self.content_overlay.set_child(self.paned)

        # Subtle MadCoder watermark (bottom-right corner) — line-art SVG
        WATERMARK_PATH = ASSETS_DIR / "madcoder_watermark.svg"
        if WATERMARK_PATH.exists():
            self.watermark_img = Gtk.Image.new_from_file(str(WATERMARK_PATH))
            self.watermark_img.add_css_class("madcoder-watermark")
            self.watermark_img.set_halign(Gtk.Align.END)
            self.watermark_img.set_valign(Gtk.Align.END)
            self.watermark_img.set_hexpand(True)
            self.watermark_img.set_vexpand(True)
            self.watermark_img.set_margin_bottom(0)
            self.content_overlay.add_overlay(self.watermark_img)

        # 3. Modular Sidebar
        self.sidebar = AssistantSidebar(
            engine=self.engine,
            account_mgr=self.account_manager,
            on_toggle_mode=self._on_toggle_mode_clicked,
            on_change_model=self._on_change_model_clicked,
            on_browse_workspace=self._on_browse_workspace_clicked,
            on_resume_session=self._resume_conversation_session,
            on_new_session=self._add_session_tab,
            on_switch_account=self._on_account_btn_clicked,
        )
        # Sidebar keeps the account e-mail label in sync for the top-panel button.
        self.sidebar.account_email_label = self.account_btn_lbl
        self.paned.set_start_child(self.sidebar)

        # 4. Draggable 3-Section Workspace Layout Manager
        self.workspace_layout = WorkspaceLayoutManager()

        # Section 1: File Explorer Section
        self.explorer = VSCodeExplorerView(
            engine=self.engine,
            on_file_selected_cb=self._on_explorer_file_selected,
            on_navigate_dir_cb=self._on_explorer_navigate_dir,
        )
        self.explorer.set_visible(True)
        self.explorer.rescan(force=True)
        self.explorer_pane = self.workspace_layout.register_section(
            section_id="explorer",
            title="File Explorer",
            icon_name="folder-symbolic",
            content_widget=self.explorer,
        )
        self.explorer.set_section_pane(self.explorer_pane)
        copy_exp_btn = Gtk.Button(tooltip_text="Copy Selected File/Folder (Ctrl+C)")
        copy_exp_btn.set_icon_name("edit-copy-symbolic")
        copy_exp_btn.add_css_class("flat")
        copy_exp_btn.add_css_class("section-reorder-btn")
        copy_exp_btn.connect("clicked", lambda _: self.explorer.copy_selected(cut=False))
        self.explorer_pane.add_custom_action(copy_exp_btn)

        paste_exp_btn = Gtk.Button(tooltip_text="Paste File/Folder (Ctrl+V)")
        paste_exp_btn.set_icon_name("edit-paste-symbolic")
        paste_exp_btn.add_css_class("flat")
        paste_exp_btn.add_css_class("section-reorder-btn")
        paste_exp_btn.connect("clicked", lambda _: self.explorer.paste_from_clipboard())
        self.explorer_pane.add_custom_action(paste_exp_btn)

        def _make_layout_btn() -> Gtk.Button:
            btn = Gtk.Button(
                tooltip_text="Organize Workspace Panes (Top/Bottom, Side-by-Side, 2+1 Full Width)"
            )
            btn.set_icon_name("view-grid-symbolic")
            btn.add_css_class("flat")
            btn.add_css_class("section-reorder-btn")
            btn.connect("clicked", lambda b: self._on_workspace_layout_btn_clicked(b))
            return btn

        ref_btn = Gtk.Button(tooltip_text="Refresh File Tree")
        ref_btn.set_icon_name("view-refresh-symbolic")
        ref_btn.add_css_class("flat")
        ref_btn.add_css_class("section-reorder-btn")
        ref_btn.connect("clicked", lambda _: self.explorer.rescan())
        self.explorer_pane.add_custom_action(ref_btn)
        self.explorer_pane.add_custom_action(_make_layout_btn())

        # Telegram Task Banner (Positioned inside Sidebar directly below Recent Sessions)
        self.task_banner = TelegramTaskBanner(
            task_manager=self.task_manager,
            on_execute_task=self._run_next_queued_task,
            on_simulate_task=self._on_simulate_task_clicked,
            on_clear_queue=self._on_clear_queue_clicked,
            on_execute_specific_task=self._on_execute_specific_telegram_task,
            on_remove_task=self._on_remove_telegram_task,
        )
        self.sidebar.set_task_banner(self.task_banner)

        # Section 2: Terminal Section
        self.terminal_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.terminal_box.set_hexpand(True)
        self.terminal_box.set_vexpand(True)
        self.terminal_box.set_valign(Gtk.Align.FILL)
        self.terminal_box.set_margin_bottom(0)

        self.terminal_stack = Gtk.Stack()
        self.terminal_stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.terminal_stack.set_hexpand(True)
        self.terminal_stack.set_vexpand(True)
        self.terminal_stack.set_valign(Gtk.Align.FILL)
        self.terminal_stack.set_margin_bottom(0)
        self.terminal_box.append(self.terminal_stack)

        # Input Dock
        self.input_dock = InputDock(
            on_send=self._on_input_send,
            on_stop=self._on_input_stop,
            on_mode_trigger=self._on_input_mode_trigger,
            on_import_files=self._on_import_files_clicked,
            on_busy_change=self._sync_pip_busy_state,
            on_attachments_change=self._sync_pip_attachments,
        )
        self.terminal_box.append(self.input_dock)

        self.terminal_pane = self.workspace_layout.register_section(
            section_id="terminal",
            title="Terminal",
            icon_name="utilities-terminal-symbolic",
            content_widget=self.terminal_box,
        )

        split_btn = Gtk.Button(tooltip_text="Toggle Split View (Terminal & File View)")
        split_btn.set_icon_name("view-dual-symbolic")
        split_btn.add_css_class("flat")
        split_btn.add_css_class("section-reorder-btn")
        split_btn.connect("clicked", lambda _: self._on_toggle_split_view())
        self.terminal_pane.add_custom_action(split_btn)
        self.terminal_pane.add_custom_action(_make_layout_btn())

        # Section 3: File View Section
        self.code_viewer_stack = Gtk.Stack()
        self.code_viewer_stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.code_viewer_stack.set_vexpand(True)

        self.code_viewer_pane = self.workspace_layout.register_section(
            section_id="code_viewer",
            title="File View",
            icon_name="text-x-generic-symbolic",
            content_widget=self.code_viewer_stack,
        )
        self.code_viewer_pane.set_visible(False)

        attach_btn = Gtk.Button(tooltip_text="Attach this file to Prompt (Ctrl+O)")
        attach_btn.set_icon_name("mail-attachment-symbolic")
        attach_btn.add_css_class("flat")
        attach_btn.add_css_class("section-reorder-btn")
        attach_btn.connect("clicked", lambda _: self._on_attach_current_file())
        self.code_viewer_pane.add_custom_action(attach_btn)

        pip_btn = Gtk.Button(tooltip_text="Floating Live Stream Terminal Overlay (PiP)")
        pip_btn.set_icon_name("window-pop-out-symbolic")
        pip_btn.add_css_class("flat")
        pip_btn.add_css_class("section-reorder-btn")
        pip_btn.connect("clicked", lambda _: self._on_toggle_stream_view())
        self.code_viewer_pane.add_custom_action(pip_btn)

        split_btn = Gtk.Button(tooltip_text="Toggle Split View")
        split_btn.set_icon_name("view-dual-symbolic")
        split_btn.add_css_class("flat")
        split_btn.add_css_class("section-reorder-btn")
        split_btn.connect("clicked", lambda _: self._on_toggle_split_view())
        self.code_viewer_pane.add_custom_action(split_btn)
        self.code_viewer_pane.add_custom_action(_make_layout_btn())

        close_btn = Gtk.Button(tooltip_text="Close File View & Restore Terminal")
        close_btn.set_icon_name("window-close-symbolic")
        close_btn.add_css_class("flat")
        close_btn.add_css_class("section-reorder-btn")
        close_btn.connect("clicked", lambda _: self._on_close_code_viewer())
        self.code_viewer_pane.add_custom_action(close_btn)

        # Mount workspace layout
        self.workspace_layout.rebuild_layout()
        self.workspace_paned = self.workspace_layout.paned_outer
        self.tab_stack = self.terminal_stack
        self.paned.set_end_child(self.workspace_layout.widget)

        # First-launch workspace: sidebar + File Explorer closed, terminal full-screen.
        self.sidebar.set_visible(False)
        self.explorer.set_visible(False)
        self.workspace_layout.set_section_visible("explorer", False)
        self.workspace_layout.set_section_visible("code_viewer", False)
        self.workspace_layout.set_section_visible("terminal", True)

    def _align_header_controls(self):
        """Centers windowcontrols and headerbar buttons so user, menu, minimize, and close match height."""
        if getattr(self, "menu_btn", None) is not None:
            self.menu_btn.set_valign(Gtk.Align.CENTER)
            inner = self.menu_btn.get_first_child()
            if inner is not None:
                inner.set_valign(Gtk.Align.CENTER)
        if getattr(self, "account_btn", None) is not None:
            self.account_btn.set_valign(Gtk.Align.CENTER)

        def _walk(w):
            if w.get_css_name() == "windowcontrols":
                w.set_valign(Gtk.Align.CENTER)
                c = w.get_first_child()
                while c is not None:
                    c.set_valign(Gtk.Align.CENTER)
                    c = c.get_next_sibling()
            c = w.get_first_child()
            while c is not None:
                _walk(c)
                c = c.get_next_sibling()

        if getattr(self, "header", None) is not None:
            _walk(self.header)

    # ---------------------------------------------------------------------------
    # Session Tabs Management
    # ---------------------------------------------------------------------------
    def _sync_tab_bar_visibility(self):
        """Show the header tab strip only while more than one session is open."""
        multi = len(getattr(self, "tabs", [])) > 1
        if getattr(self, "tabs_bar_box", None) is not None:
            self.tabs_bar_box.set_visible(multi)
        for t in getattr(self, "tabs", []):
            if getattr(t, "close_btn", None) is not None:
                t.close_btn.set_visible(multi)

    def _add_session_tab(self, label: Optional[str] = None):
        self._tab_counter += 1
        tid = self._tab_counter
        tab_label = label or f"Session {tid}"

        tab = SessionTab(tab_id=tid, label=tab_label)
        # Leave tab.conversation_id as None so the first agy run creates a real
        # conversation and captures its ID from the stream-json `init` event.

        # Terminal Playground
        # IMPORTANT: `term_box` must stay parentless here. It is mounted into
        # `self.terminal_stack` further below, and GTK4 allows only one parent —
        # parenting it to any other container first makes
        # `terminal_stack.add_named(...)` fail silently (Gtk-CRITICAL) and leaves
        # the terminal area completely blank.
        tab.session_paned = None  # layout is handled by WorkspaceLayoutManager
        term_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        term_box.set_hexpand(True)
        term_box.set_vexpand(True)
        term_box.set_valign(Gtk.Align.FILL)
        term_box.set_margin_bottom(0)
        tab.terminal_canvas = term_box

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scroll.set_hexpand(True)
        scroll.set_vexpand(True)
        scroll.set_valign(Gtk.Align.FILL)
        scroll.set_margin_bottom(0)
        tab.term_scroll = scroll

        view = Gtk.TextView()
        view.add_css_class("terminal-view")
        view.set_monospace(True)
        view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        view.set_editable(False)
        view.set_cursor_visible(False)
        view.set_left_margin(16)
        view.set_right_margin(16)
        view.set_top_margin(12)
        view.set_bottom_margin(12)
        tab.term_view = view
        tab.term_buffer = view.get_buffer()

        TerminalRenderer.setup_tags(tab.term_buffer)
        scroll.set_child(view)
        TerminalRenderer.ensure_autoscroll_attached(view)
        TerminalRenderer.ensure_activity_handlers_attached(view)

        term_overlay = Gtk.Overlay()
        term_overlay.set_hexpand(True)
        term_overlay.set_vexpand(True)
        term_overlay.set_child(scroll)

        hide_details_btn = Gtk.Button(label="▴ Hide details")
        hide_details_btn.add_css_class("floating-collapse-btn")
        hide_details_btn.set_halign(Gtk.Align.END)
        hide_details_btn.set_valign(Gtk.Align.START)
        hide_details_btn.set_margin_top(10)
        hide_details_btn.set_margin_end(16)
        hide_details_btn.set_cursor_from_name("pointer")
        hide_details_btn.set_tooltip_text("Collapse expanded agent activity details")
        hide_details_btn.set_visible(False)
        hide_details_btn._target_section = None
        tab.floating_hide_details_btn = hide_details_btn

        def _sync_floating_hide_btn(*_args):
            sections = getattr(tab.term_buffer, "_activity_sections", None)
            if not sections:
                hide_details_btn._target_section = None
                hide_details_btn.set_visible(False)
                return
            try:
                vr = view.get_visible_rect()
                if vr.height <= 0:
                    hide_details_btn._target_section = None
                    hide_details_btn.set_visible(False)
                    return
                target = None
                for sec in sections.values():
                    if sec.collapsed or sec.step_count <= 0:
                        continue
                    if sec.header_start_mark.get_deleted() or sec.details_end_mark.get_deleted():
                        continue
                    hl = view.get_iter_location(tab.term_buffer.get_iter_at_mark(sec.header_start_mark))
                    end_mark = sec.footer_end_mark if not sec.footer_end_mark.get_deleted() else sec.details_end_mark
                    el = view.get_iter_location(tab.term_buffer.get_iter_at_mark(end_mark))
                    if hl.y + hl.height < vr.y and (el.y + el.height) > vr.y:
                        target = sec
                hide_details_btn._target_section = target
                hide_details_btn.set_visible(target is not None)
            except Exception:
                hide_details_btn._target_section = None
                hide_details_btn.set_visible(False)

        def _on_floating_hide_clicked(_btn):
            sec = getattr(hide_details_btn, "_target_section", None)
            if sec is not None:
                TerminalRenderer.set_activity_collapsed(sec, True)
            _sync_floating_hide_btn()

        hide_details_btn.connect("clicked", _on_floating_hide_clicked)
        tab.term_buffer._on_activity_visibility_changed = lambda: GLib.idle_add(lambda: (_sync_floating_hide_btn(), False)[1])
        vadj = scroll.get_vadjustment()
        if vadj:
            vadj.connect("value-changed", _sync_floating_hide_btn)
            vadj.connect("changed", _sync_floating_hide_btn)
        term_overlay.add_overlay(hide_details_btn)
        term_box.append(term_overlay)

        # Code Viewer
        code_viewer = AgentCodeViewer(tab=tab, engine=self.engine)
        if hasattr(self, "code_viewer_pane") and self.code_viewer_pane:
            code_viewer.set_section_pane(self.code_viewer_pane)
        tab.code_viewer = code_viewer

        # PiP Live Stream Overlay (with embedded prompt input & attachment/stop callbacks)
        dock = getattr(self, "input_dock", None)
        pip_card = PipTerminalCard(
            tab=tab,
            on_execute_cb=getattr(self, "_on_input_send", None),
            on_stop_cb=getattr(self, "_on_input_stop", None),
            on_attach_cb=getattr(dock, "add_attachment", None) if dock else None,
            on_remove_attach_cb=getattr(dock, "remove_attachment", None) if dock else None,
            on_import_files_cb=getattr(self, "_on_import_files_clicked", None),
        )
        pip_card.set_visible(False)
        tab.pip_card = pip_card
        if hasattr(self, "workspace_layout") and self.workspace_layout:
            self.workspace_layout.overlay.add_overlay(pip_card)

        tab.workspace_layout = getattr(self, "workspace_layout", None)

        self.tabs.append(tab)
        self.terminal_stack.add_named(term_box, f"tab_{tid}")
        self.code_viewer_stack.add_named(code_viewer, f"tab_{tid}")

        # Add Tab pill in header bar (switch button + close button as siblings,
        # never nested Gtk.Button inside Gtk.Button because GTK4 captures clicks).
        tab_pill = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        tab_pill.add_css_class("header-tab-btn")
        tab_pill.set_valign(Gtk.Align.CENTER)

        switch_btn = Gtk.Button()
        switch_btn.add_css_class("flat")
        switch_btn.add_css_class("header-tab-switch-btn")
        switch_btn.set_valign(Gtk.Align.CENTER)
        switch_btn.set_cursor_from_name("pointer")
        lbl = Gtk.Label(label=tab_label)
        tab.tab_lbl = lbl
        switch_btn.set_child(lbl)
        switch_btn.connect("clicked", lambda _, t_id=tid: self._switch_session_tab(t_id))
        tab_pill.append(switch_btn)

        close_btn = Gtk.Button(tooltip_text=f"Close {tab_label}")
        close_btn.add_css_class("flat")
        close_btn.add_css_class("header-tab-close-btn")
        close_btn.set_icon_name("window-close-symbolic")
        close_btn.set_valign(Gtk.Align.CENTER)
        close_btn.set_cursor_from_name("pointer")
        close_btn.connect("clicked", lambda _, t_id=tid: self._close_session_tab(t_id))
        close_btn.set_visible(len(self.tabs) > 1)
        tab.close_btn = close_btn
        tab_pill.append(close_btn)

        tab.tab_btn = tab_pill

        self.tabs_bar_box.append(tab_pill)
        self._sync_tab_bar_visibility()

        # Print welcome banner into new tab
        TerminalRenderer.print_welcome_banner(
            tab.term_buffer,
            tab.term_view,
            cwd=self.engine.cwd,
            mode_id=self.engine.execution_mode,
            model_name=self.engine.model_name,
        )

        # First-run onboarding tip if user hasn't signed in or connected an API yet
        if len(self.tabs) == 1:
            acc_mgr = getattr(self, "account_manager", None)
            has_acc = bool(acc_mgr and acc_mgr.get_active_email())
            has_custom = bool(custom_models_manager.get_custom_models())
            if not has_acc and not has_custom:
                tip = (
                    "\n" + TerminalRenderer._box_header("Quick Start · Login & Any AI API") +
                    "  • Google Login : Click 'Sign in / API' (top-right) or type /login\n"
                    "  • Any AI API   : Click Model (sidebar) or type /connect (OpenAI, Claude,\n"
                    "                   Gemini, DeepSeek, Groq, OpenRouter, Ollama, or Free Pollinations)\n"
                    "  • Model Limits : Type /limits or /usage to fetch live remaining quotas\n" +
                    TerminalRenderer._box_footer() + "\n"
                )
                TerminalRenderer.insert_text(tab.term_buffer, tab.term_view, tip, "system")

        self._switch_session_tab(tid)
        return tab

    def _switch_session_tab(self, target: Any):
        if hasattr(target, "tab_id"):
            tab_id = target.tab_id
        else:
            try:
                tab_id = int(target)
            except (ValueError, TypeError):
                return

        self._active_tab_id = tab_id
        if hasattr(self, "terminal_stack") and self.terminal_stack:
            self.terminal_stack.set_visible_child_name(f"tab_{tab_id}")
        if hasattr(self, "code_viewer_stack") and self.code_viewer_stack:
            self.code_viewer_stack.set_visible_child_name(f"tab_{tab_id}")

        for t in self.tabs:
            if t.tab_btn:
                if t.tab_id == tab_id:
                    t.tab_btn.add_css_class("active-tab")
                else:
                    t.tab_btn.remove_css_class("active-tab")
            if getattr(t, "pip_card", None):
                t.pip_card.set_visible(
                    t.tab_id == tab_id and getattr(t, "view_mode", "terminal") == "pip"
                )

        tab = self._active_tab
        if tab:
            self.engine.active_conversation_id = tab.conversation_id
            hint = f"Session {tab.tab_id} is running..." if tab.is_busy else "Type an instruction, /command, or agent prompt..."
            self.input_dock.set_busy(tab.is_busy, hint=hint)
            self.input_dock.set_mode_info(self.engine.execution_mode)
            self._sync_code_viewer_header()
            tab.scroll_to_bottom()

    def _sync_pip_busy_state(self, is_busy: bool, hint: str = ""):
        """Mirrors active tab busy/idle state into its floating PipTerminalCard prompt bar."""
        tab = self._active_tab
        if tab and getattr(tab, "pip_card", None) and hasattr(tab.pip_card, "set_busy"):
            tab.pip_card.set_busy(is_busy, hint=hint)

    def _sync_pip_attachments(self, files: List[str]):
        """Mirrors attached files/screenshots into the active tab's PipTerminalCard."""
        for t in getattr(self, "tabs", []):
            if getattr(t, "pip_card", None) and hasattr(t.pip_card, "sync_attachments"):
                t.pip_card.sync_attachments(files)

    def _switch_to_tab(self, target: Any):
        """Alias for _switch_session_tab."""
        return self._switch_session_tab(target)

    def _sync_code_viewer_header(self):
        """Pushes active tab's file info and status to the File View section header."""
        if not hasattr(self, "code_viewer_pane"):
            return
        tab = self._active_tab
        if tab and hasattr(tab, "code_viewer") and tab.code_viewer:
            tab.code_viewer.set_section_pane(self.code_viewer_pane)

    def _on_attach_current_file(self):
        """Attaches active code viewer file to agent prompt dock."""
        tab = self._active_tab
        if tab and hasattr(tab, "code_viewer") and tab.code_viewer:
            fp = tab.code_viewer.current_file_path
            if fp and os.path.exists(fp):
                self.input_dock.add_attachment(fp)

    def _on_close_code_viewer(self):
        """Closes the File View pane and returns to full terminal mode."""
        tab = self._active_tab
        if tab:
            if hasattr(tab, "code_viewer") and tab.code_viewer:
                tab.code_viewer._cancel_animation()
            tab.set_view_mode("terminal", user_initiated=True)
        if hasattr(self, "workspace_layout") and self.workspace_layout:
            self.workspace_layout.set_section_visible("code_viewer", False)
            self.workspace_layout.set_section_visible("terminal", True)

    def _close_session_tab(self, tab_id: int):
        target = next((t for t in self.tabs if t.tab_id == tab_id), None)
        if not target or len(self.tabs) <= 1:
            return

        if target.active_process:
            kill_process_safely(target.active_process)
            target.active_process = None

        target.cleanup_timers()
        if target.tab_btn:
            self.tabs_bar_box.remove(target.tab_btn)
        if hasattr(self, "terminal_stack") and target.terminal_canvas:
            self.terminal_stack.remove(target.terminal_canvas)
        if hasattr(self, "code_viewer_stack") and target.code_viewer:
            self.code_viewer_stack.remove(target.code_viewer)
        if hasattr(self, "workspace_layout") and self.workspace_layout and target.pip_card:
            try:
                self.workspace_layout.overlay.remove_overlay(target.pip_card)
            except Exception:
                pass

        self.tabs.remove(target)
        self._sync_tab_bar_visibility()
        if self._active_tab_id == tab_id:
            self._switch_session_tab(self.tabs[0].tab_id)

    # ---------------------------------------------------------------------------
    # Execution & Instruction Handling
    # ---------------------------------------------------------------------------
    def _on_input_send(self, text: str):
        target_tab = self._active_tab
        if not target_tab:
            return

        # If a process is running, deliver input directly to its stdin
        if target_tab.active_process and target_tab.active_process.poll() is None:
            try:
                target_tab.active_process.stdin.write(text + "\n")
                target_tab.active_process.stdin.flush()
                TerminalRenderer.insert_prompt(target_tab.term_buffer, target_tab.term_view, text)
                self.input_dock.set_text("")
                return
            except Exception as e:
                TerminalRenderer.insert_text(target_tab.term_buffer, target_tab.term_view, f"\n[stdin error: {e}]\n", "stderr")

        self.input_dock.set_text("")
        self._execute_instruction(text, tab=target_tab)

    def _on_input_stop(self):
        tab = self._active_tab
        self._clear_active_instruction()
        if not tab:
            return
        stopped = False
        cancel_ev = getattr(tab, "custom_cancel_event", None)
        if cancel_ev is not None and not cancel_ev.is_set():
            cancel_ev.set()
            stopped = True
        if tab.active_process:
            kill_process_safely(tab.active_process)
            tab.active_process = None
            stopped = True
        if stopped or tab.is_busy:
            tab.is_busy = False
            tab.cleanup_timers()
            if hasattr(tab, "tab_lbl") and tab.tab_lbl:
                tab.tab_lbl.set_text(tab.label)
            if hasattr(tab, "pip_card") and tab.pip_card:
                tab.pip_card.set_status("● Idle")
            self.input_dock.set_busy(False)
            TerminalRenderer.insert_text(tab.term_buffer, tab.term_view, "\n✗ Stopped by user · manual interrupt\n\n", "status_err")

    def _record_active_instruction(
        self,
        instruction: str,
        cwd: str,
        conv_id: str,
        from_telegram: bool = False,
        sender: str = "",
        task_id: Optional[str] = None,
    ):
        """Atomically saves running instruction to disk for crash/power-loss recovery."""
        try:
            data = {
                "instruction": instruction,
                "cwd": cwd,
                "conversation_id": conv_id,
                "from_telegram": from_telegram,
                "sender": sender,
                "task_id": task_id,
                "timestamp": time.time(),
            }
            tmp = ACTIVE_INSTRUCTION_FILE.with_name(f"{ACTIVE_INSTRUCTION_FILE.name}.tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, ACTIVE_INSTRUCTION_FILE)
        except Exception:
            pass

    def _clear_active_instruction(self):
        """Clears active running instruction file upon completion or stop."""
        try:
            if ACTIVE_INSTRUCTION_FILE.exists():
                ACTIVE_INSTRUCTION_FILE.unlink(missing_ok=True)
        except Exception:
            pass

    def _check_and_resume_crashed_instruction(self):
        """Detects if an instruction was executing when the system closed/crashed, and resumes it."""
        if not ACTIVE_INSTRUCTION_FILE.exists():
            return
        try:
            with open(ACTIVE_INSTRUCTION_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)

            # Check if reasonably fresh (within last 48 hours)
            if time.time() - data.get("timestamp", 0) > 172800:
                self._clear_active_instruction()
                return

            inst = data.get("instruction")
            cwd = data.get("cwd")
            conv_id = data.get("conversation_id")
            from_tg = data.get("from_telegram", False)
            sender = data.get("sender", "")
            task_id = data.get("task_id")

            if not inst:
                self._clear_active_instruction()
                return

            if task_id:
                self._current_task_id = task_id
                self.task_manager.mark_task_status(task_id, "running")

            tab = self._active_tab
            if not tab:
                return

            if cwd and os.path.isdir(cwd):
                self.engine.set_cwd(cwd)
                self.sidebar.update_runtime_state(self.engine.execution_mode, self.engine.model_name, self.engine.cwd)
                if hasattr(self, "explorer") and self.explorer:
                    self.explorer.rescan(force=True)

            if conv_id and self.engine.conversation_exists(conv_id):
                tab.conversation_id = conv_id

            home = os.path.expanduser("~")
            short_d = "~" + cwd[len(home):] if (cwd and cwd.startswith(home)) else (cwd or "")

            TerminalRenderer.insert_text(
                tab.term_buffer,
                tab.term_view,
                f"\n[Crash / Power-Off Recovery: Resuming interrupted prompt in {short_d}]\n",
                "system",
            )

            if from_tg and self.telegram.is_configured():
                try:
                    self.telegram.send_message(
                        f"<b>Assistant Resumed After Restart</b>\n"
                        f"Continuing interrupted instruction in <code>{html.escape(cwd or '')}</code>:\n"
                        f"<code>{html.escape(inst)}</code>"
                    )
                except Exception:
                    pass

            GLib.idle_add(lambda: self._execute_instruction(
                inst,
                from_telegram=from_tg,
                tab=tab,
                task_sender=sender,
                task_cwd=cwd,
            ))
        except Exception:
            pass

    def _execute_instruction(
        self,
        text: str,
        from_telegram: bool = False,
        tab: Optional[SessionTab] = None,
        task_sender: Optional[str] = None,
        task_cwd: Optional[str] = None,
    ):
        target_tab = tab or self._active_tab
        if not target_tab:
            return

        # Append attachments if present
        attachments = list(self.input_dock.attached_files)
        if attachments:
            if not text.strip():
                text = "Please inspect the attached file(s)."
            text = f"{text}\n\n[Attached Context Files]: " + ", ".join(attachments)
            self.input_dock.clear_attachments()

        # Echo user prompt in terminal with clear directory and sender context
        if from_telegram:
            sender = task_sender or "Telegram"
            curr_d = task_cwd or self.engine.cwd
            home = os.path.expanduser("~")
            short_d = "~" + curr_d[len(home):] if curr_d.startswith(home) else curr_d
            TerminalRenderer.insert_prompt(
                target_tab.term_buffer, target_tab.term_view, text,
                source=sender, cwd=short_d,
            )
        else:
            TerminalRenderer.insert_prompt(
                target_tab.term_buffer, target_tab.term_view, text
            )
        TerminalRenderer.insert_text(target_tab.term_buffer, target_tab.term_view, "\n", "prompt")

        action_label, target_cmd, immediate_reply = self.engine.resolve_instruction(text)

        # 1. Immediate replies (help, banner, clear, model, etc.)
        if target_cmd == "__CLEAR__":
            target_tab.term_buffer.set_text("")
            return
        elif target_cmd == "__HELP__":
            TerminalRenderer.insert_text(target_tab.term_buffer, target_tab.term_view, TerminalRenderer.get_slash_help(), "code_block")
            return
        elif target_cmd == "__MODEL__":
            self._on_change_model_clicked()
            return
        elif target_cmd == "__ACCOUNTS__":
            self._on_manage_accounts_dialog()
            if from_telegram:
                rows = model_limit_fetcher.format_limits_report(account_mgr=self.account_manager)
                self._sync_immediate_reply(
                    from_telegram,
                    "Connected Accounts & Models:\n" + "\n".join(f"{k}: {v}" for k, v in rows),
                )
            return
        elif target_cmd == "__LOGIN__":
            self._handle_login_command(target_tab, from_telegram=from_telegram)
            return
        elif target_cmd == "__LOGOUT__":
            self._handle_logout_command(target_tab, from_telegram=from_telegram)
            return
        elif target_cmd == "__LIMITS__":
            self._render_quota_block(False, target_tab, from_telegram=from_telegram, probe_apis=True)
            return
        elif target_cmd == "__CONNECT_API__":
            self._on_connect_api_dialog()
            return
        elif target_cmd == "__SETTINGS__":
            self._on_settings_btn_clicked()
            return
        elif target_cmd == "__UPDATE__":
            self._handle_update_command(target_tab, from_telegram=from_telegram)
            return
        elif target_cmd and target_cmd.startswith("__FONT__"):
            arg = target_cmd[len("__FONT__"):].strip()
            self._handle_font_command(arg, target_tab, from_telegram=from_telegram)
            return
        elif target_cmd == "__CALL__":
            self._handle_voice_call_command()
            return
        elif target_cmd == "__ABOUT__":
            # Software logo + specifications banner (moved to the top panel too).
            TerminalRenderer.print_welcome_banner(
                target_tab.term_buffer,
                target_tab.term_view,
                cwd=self.engine.cwd,
                mode_id=self.engine.execution_mode,
                model_name=self.engine.model_name,
            )
            return
        elif target_cmd == "__STATUS__":
            self._render_session_status(target_tab, from_telegram=from_telegram)
            return
        elif target_cmd == "__EXIT__":
            self._handle_exit_command(target_tab, from_telegram=from_telegram)
            return
        elif target_cmd and target_cmd.startswith("__RESUME__"):
            self._handle_resume_command(
                target_cmd[len("__RESUME__"):], target_tab, from_telegram=from_telegram
            )
            return
        elif target_cmd and target_cmd.startswith("__SWITCH__"):
            self._handle_switch_command(
                target_cmd[len("__SWITCH__"):], target_tab, from_telegram=from_telegram
            )
            return
        elif target_cmd and target_cmd.startswith("__HELIUM__"):
            self._handle_helium_command(
                target_cmd[len("__HELIUM__"):], target_tab, from_telegram=from_telegram
            )
            return
        elif target_cmd and target_cmd.startswith("__MODEL_SET__"):
            self.sidebar.update_runtime_state(self.engine.execution_mode, self.engine.model_name, self.engine.cwd)
            self._sync_model_menu_label()
            clean_msg = re.sub(r"<[^>]+>", "", immediate_reply or "")
            TerminalRenderer.insert_text(target_tab.term_buffer, target_tab.term_view, f"{clean_msg}\n\n", "status_ok")
            self._sync_immediate_reply(from_telegram, clean_msg)
            return
        elif immediate_reply:
            TerminalRenderer.insert_text(target_tab.term_buffer, target_tab.term_view, f"{immediate_reply}\n\n", "system")
            if "Directory changed" in immediate_reply:
                self.sidebar.update_runtime_state(self.engine.execution_mode, self.engine.model_name, self.engine.cwd)
                if hasattr(self, "explorer") and self.explorer:
                    self.explorer.rescan(force=True)
            if from_telegram:
                try:
                    self.telegram.send_message(f"<b>Response</b>\n{markdown_to_telegram_html(immediate_reply)}")
                except Exception:
                    pass
                self._finish_sync_task("completed", immediate_reply)
            return

        if not target_cmd:
            return

        # 1b. Local slash commands backed by agy sub-commands or desktop state
        #     (kept out of the agent prompt so they always execute for real).
        if not self._dispatch_local_slash_command(text, target_tab, from_telegram):
            # 2. Dispatch execution: Antigravity CLI vs Direct Bash Shell
            self._record_active_instruction(
                instruction=text,
                cwd=task_cwd or self.engine.cwd,
                conv_id=target_tab.conversation_id,
                from_telegram=from_telegram,
                sender=task_sender or "",
                task_id=getattr(self, "_current_task_id", None),
            )

            if action_label != "Antigravity CLI" and (target_cmd.startswith("agy ") or self.engine.agent_mode):
                self._run_agy_in_terminal(text, target_cmd, tab=target_tab, synced_tg=from_telegram)
            else:
                self._run_shell_in_terminal(text, target_cmd, tab=target_tab, synced_tg=from_telegram)

    # ---------------------------------------------------------------------------
    # Slash Command Support — every "/" command in SLASH_COMMANDS is workable
    # ---------------------------------------------------------------------------
    def _sync_immediate_reply(self, from_telegram: bool, message: str) -> None:
        """Mirrors an immediate (non-shell) reply to Telegram when requested."""
        if not from_telegram:
            return
        try:
            self.telegram.send_message(f"<b>Response</b>\n{markdown_to_telegram_html(message)}")
        except Exception:
            pass
        self._finish_sync_task("completed", message)

    def _dispatch_local_slash_command(self, text: str, tab: SessionTab, from_telegram: bool = False) -> bool:
        """
        Handles slash commands that must run locally instead of as an agent
        prompt: agy sub-commands (/mcp, /plugin, /changelog, /agents) and
        locally computed quota reports (/usage, /credits).
        Returns True when the command was consumed.
        """
        stripped = text.strip()
        if not stripped.startswith("/"):
            return False
        tokens = stripped.split()
        first = tokens[0].lower()
        rest = " ".join(tokens[1:])

        if first in ("/usage", "/credits"):
            self._render_quota_block(first == "/credits", tab, from_telegram=from_telegram)
            return True

        shell_map = {
            "/mcp": f"agy mcp {rest or 'list'}",
            "/plugin": f"agy plugin {rest or 'list'}",
            "/plugins": f"agy plugin {rest or 'list'}",
            "/changelog": "agy changelog",
            "/agents": "agy agents",
        }
        if first in shell_map:
            self._record_active_instruction(
                instruction=text,
                cwd=self.engine.cwd,
                conv_id=tab.conversation_id,
                from_telegram=from_telegram,
                sender="",
                task_id=getattr(self, "_current_task_id", None),
            )
            self._run_shell_in_terminal(text, shell_map[first], tab=tab, synced_tg=from_telegram)
            return True
        return False

    @staticmethod
    def _format_status_rows(rows: List[Tuple[str, str]]) -> str:
        key_w = max((len(k) for k, _ in rows), default=0)
        return "".join(f"  {k.ljust(key_w)}  {v}\n" for k, v in rows)

    def _render_session_status(self, tab: SessionTab, from_telegram: bool = False) -> None:
        """`/status` — framed live session diagnostics block."""
        mode_info = AVAILABLE_MODES.get(
            self.engine.execution_mode,
            {"name": self.engine.execution_mode, "short_name": self.engine.execution_mode},
        )
        email = ""
        if self.account_manager and hasattr(self.account_manager, "get_active_email"):
            email = self.account_manager.get_active_email()

        conv_id = tab.conversation_id or "not started"
        rows = [
            ("Model", f"{self.engine.model_name} ({self.engine.model_id})"),
            ("Mode", f"{mode_info.get('name', 'Auto')} [{self.engine.execution_mode}]"),
            ("Effort", getattr(self.engine, "reasoning_effort", None) or "default"),
            ("Workspace", self.engine.cwd),
            ("Conversation", conv_id),
            ("Open Sessions", str(len(self.tabs))),
            ("Active Account", email or "none"),
            ("Antigravity", shutil.which("agy") or "agy not found"),
            ("App PID", str(os.getpid())),
            ("Time", datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        ]
        block = (
            "\n" + TerminalRenderer._box_header("Session Status") +
            self._format_status_rows(rows) +
            TerminalRenderer._box_footer() + "\n"
        )
        TerminalRenderer.insert_text(tab.term_buffer, tab.term_view, block, "system")
        self._sync_immediate_reply(from_telegram, "Session status:\n" + "\n".join(f"{k}: {v}" for k, v in rows))

    def _refresh_sidebar_limit_badge(self) -> None:
        """Updates the sidebar Model card's compact limit pill from cached/live limits."""
        try:
            info = model_limit_fetcher.get_model_limit_info(
                self.engine.model_id, self.engine.model_name
            )
            if hasattr(self, "sidebar") and self.sidebar:
                self.sidebar.update_model_limit_badge(
                    badge_text=info.get("badge", ""),
                    detail_text=info.get("detail", ""),
                    is_low=bool(info.get("is_low")),
                    is_exhausted=bool(info.get("is_exhausted")),
                )
        except Exception:
            pass

    def _warm_model_limits_worker(self, force: bool = False) -> None:
        try:
            model_limit_fetcher.fetch_all_limits(
                force=force,
                probe_apis=False,
                account_mgr=self.account_manager,
            )
            GLib.idle_add(self._refresh_sidebar_limit_badge)
            GLib.idle_add(self._sync_model_menu_label)
        except Exception:
            pass

    def _on_connect_api_dialog(self) -> None:
        def on_added(mid: str, mname: str):
            self.engine.model_id = mid
            self.engine.model_name = mname
            self.engine.save_state()
            self.sidebar.update_runtime_state(self.engine.execution_mode, self.engine.model_name, self.engine.cwd)
            self._sync_model_menu_label()
            self._refresh_sidebar_limit_badge()
            TerminalRenderer.insert_text(self.term_buffer, self.term_view, f"API Model Connected & Active: {mname}\n\n", "status_ok")

        dlg = AddCustomModelDialog(on_model_saved_cb=on_added, parent=self)
        dlg.present(self)

    def _handle_login_command(self, tab: SessionTab, from_telegram: bool = False) -> None:
        """`/login` — triggers `agy login` browser OAuth or opens Account Manager."""
        if not shutil.which("agy") and not os.path.exists(os.path.expanduser("~/.local/bin/agy")):
            msg = (
                "Antigravity CLI (agy) is not installed.\n"
                "Opening API Account connector so you can use any AI API (OpenAI, Claude, Gemini, DeepSeek, Groq, OpenRouter, Ollama, Free Pollinations)..."
            )
            TerminalRenderer.insert_text(tab.term_buffer, tab.term_view, f"\n{msg}\n\n", "system")
            self._sync_immediate_reply(from_telegram, msg)
            self._on_connect_api_dialog()
            return

        TerminalRenderer.insert_text(
            tab.term_buffer,
            tab.term_view,
            "\n⏳ Launching Google OAuth sign-in (`agy login`). Complete sign-in in your browser...\n",
            "system",
        )

        def _worker():
            ok, msg = self.account_manager.login_with_agy()
            email = self.account_manager.get_active_email()
            if ok:
                model_limit_fetcher.fetch_all_limits(force=True, probe_apis=False, account_mgr=self.account_manager)

            def _done():
                tag = "status_ok" if ok else "stderr"
                TerminalRenderer.insert_text(tab.term_buffer, tab.term_view, f"{msg}\n\n", tag)
                if ok:
                    self.sidebar.update_runtime_state(self.engine.execution_mode, self.engine.model_name, self.engine.cwd)
                    self._sync_model_menu_label()
                    if getattr(self, "account_btn_lbl", None):
                        self.account_btn_lbl.set_text(email or "Signed In")
                    self._refresh_sidebar_limit_badge()
                self._sync_immediate_reply(from_telegram, msg)
                return False

            GLib.idle_add(_done)

        threading.Thread(target=_worker, daemon=True).start()

    def _handle_logout_command(self, tab: SessionTab, from_telegram: bool = False) -> None:
        """`/logout` — signs out of active Antigravity session."""
        def _worker():
            ok, msg = self.account_manager.logout_agy()

            def _done():
                tag = "system" if ok else "stderr"
                TerminalRenderer.insert_text(tab.term_buffer, tab.term_view, f"\n{msg}\n\n", tag)
                if ok:
                    self.sidebar.update_runtime_state(self.engine.execution_mode, self.engine.model_name, self.engine.cwd)
                    if getattr(self, "account_btn_lbl", None):
                        self.account_btn_lbl.set_text("Sign in / API")
                    self._refresh_sidebar_limit_badge()
                self._sync_immediate_reply(from_telegram, msg)
                return False

            GLib.idle_add(_done)

        threading.Thread(target=_worker, daemon=True).start()

    def _render_quota_block(
        self,
        want_credits: bool,
        tab: SessionTab,
        from_telegram: bool = False,
        probe_apis: bool = False,
    ) -> None:
        """`/usage`, `/limits`, `/credits` — live model quota & API rate-limit fetcher."""
        title = "G1 Credits & Billing" if want_credits else "Live Model Limits & Quota Fetcher"
        TerminalRenderer.insert_text(
            tab.term_buffer,
            tab.term_view,
            "\n⏳ Fetching live model limits across Antigravity & connected APIs...\n",
            "system",
        )

        def _worker():
            limits_data = model_limit_fetcher.fetch_all_limits(
                force=True,
                probe_apis=probe_apis,
                account_mgr=self.account_manager,
            )
            rows: List[Tuple[str, str]] = [
                ("Active Model", f"{self.engine.model_name} ({self.engine.model_id})"),
            ]
            active_info = model_limit_fetcher.get_model_limit_info(
                self.engine.model_id, self.engine.model_name
            )
            if active_info.get("badge"):
                rows.append(("Active Limit", active_info["badge"]))
            rows.extend(model_limit_fetcher.format_limits_report(limits_data, account_mgr=self.account_manager))

            if want_credits:
                rows.append(("Billing", "Antigravity credits are billed via Google; external APIs via their consoles"))

            block = (
                "\n" + TerminalRenderer._box_header(title) +
                self._format_status_rows(rows) +
                TerminalRenderer._box_footer() + "\n"
            )

            def _done():
                TerminalRenderer.insert_text(tab.term_buffer, tab.term_view, block, "system")
                self._refresh_sidebar_limit_badge()
                self._sync_immediate_reply(
                    from_telegram,
                    f"{title}:\n" + "\n".join(f"{k}: {v}" for k, v in rows),
                )
                return False

            GLib.idle_add(_done)

        threading.Thread(target=_worker, daemon=True).start()

    def _handle_font_command(self, arg: str, tab: SessionTab, from_telegram: bool = False) -> None:
        """
        `/font [path_or_family_or_fetch] [size]`
        - /font: opens Settings Dialog typography page
        - /font fetch (or scan): auto-fetches all downloaded font sets from disk
        - /font /path/to/font: links downloaded font file or font set directory
        - /font <family>: sets terminal font family
        - /font <size>pt: sets terminal font size
        """
        arg = (arg or "").strip()
        if not arg:
            self._on_settings_btn_clicked()
            return

        if arg.lower() in ("fetch", "scan", "--fetch", "--scan"):
            fonts = settings_manager.fetch_downloaded_fonts(auto_save=True)
            count = len(fonts)
            names = ", ".join(f["family"] for f in fonts[:8])
            msg = f"✓ Discovered and registered {count} custom font sets:\n{names}"
            if count > 8:
                msg += f", and {count - 8} more."
            TerminalRenderer.insert_text(tab.term_buffer, tab.term_view, f"{msg}\n\n", "status_ok")
            self._sync_immediate_reply(from_telegram, msg)
            return

        if arg.lower().startswith("search "):
            q = arg[len("search "):].strip()
            hits = settings_manager.search_fonts(q, include_system=True)
            if hits:
                lines = [f"• {f['family']} ({f.get('source', 'Custom')})" for f in hits[:15]]
                if len(hits) > 15:
                    lines.append(f"... +{len(hits) - 15} more")
                msg = f"Font search '{q}' ({len(hits)} matches):\n" + "\n".join(lines)
            else:
                msg = f"No fonts matched '{q}'."
            TerminalRenderer.insert_text(tab.term_buffer, tab.term_view, f"{msg}\n\n", "system")
            self._sync_immediate_reply(from_telegram, msg)
            return

        clean_path = os.path.expanduser(os.path.expandvars(arg.strip("'\"")))
        if os.path.exists(clean_path) or any(clean_path.lower().endswith(ext) for ext in (".ttf", ".otf", ".woff", ".woff2")):
            entry = settings_manager.import_font_file(clean_path, set_as_terminal_font=True)
            if entry:
                fam = entry["family"]
                msg = f"✓ Terminal font updated to: {fam} (linked from {entry['filename']})"
                TerminalRenderer.insert_text(tab.term_buffer, tab.term_view, f"{msg}\n\n", "status_ok")
                self._sync_immediate_reply(from_telegram, msg)
                return
            else:
                msg = f"✗ Failed to load font from: {arg}"
                TerminalRenderer.insert_text(tab.term_buffer, tab.term_view, f"{msg}\n\n", "status_err")
                self._sync_immediate_reply(from_telegram, msg)
                return

        size_match = re.match(r"^(\d+(?:\.\d+)?)\s*(?:pt|px)?$", arg, re.IGNORECASE)
        if size_match:
            new_sz = float(size_match.group(1))
            cur_fam = settings_manager.get_typography("terminal").get("font_family", "Fira Code")
            settings_manager.set_typography("terminal", cur_fam, new_sz)
            settings_manager.save()
            from ui.css import apply_typography_settings
            apply_typography_settings(settings_manager.get_all())
            msg = f"✓ Terminal font size set to: {new_sz}pt ({cur_fam})"
            TerminalRenderer.insert_text(tab.term_buffer, tab.term_view, f"{msg}\n\n", "status_ok")
            self._sync_immediate_reply(from_telegram, msg)
            return

        cur_sz = settings_manager.get_typography("terminal").get("font_size", 10.0)
        settings_manager.set_typography("terminal", arg, cur_sz)
        settings_manager.save()
        from ui.css import apply_typography_settings
        apply_typography_settings(settings_manager.get_all())
        msg = f"✓ Terminal font family set to: {arg} ({cur_sz}pt)"
        TerminalRenderer.insert_text(tab.term_buffer, tab.term_view, f"{msg}\n\n", "status_ok")
        self._sync_immediate_reply(from_telegram, msg)

    def _handle_resume_command(self, conv_id: str, tab: SessionTab, from_telegram: bool = False) -> None:
        """`/resume [id]` — resume a session, or the most recent one when omitted."""
        conv_id = (conv_id or "").strip()
        if conv_id:
            ok = self._resume_conversation_session(conv_id, "", tab=tab)
            if ok:
                resolved = self.engine.resolve_conversation_id(conv_id) or conv_id
                self._sync_immediate_reply(from_telegram, f"Resuming session {resolved[:8]}")
            else:
                self._sync_immediate_reply(from_telegram, f"Conversation '{conv_id}' not found.")
            return
        sessions = self.engine.get_saved_conversations(limit=1)
        if sessions:
            latest = sessions[0]
            ok = self._resume_conversation_session(latest.get("id", ""), latest.get("prompt", ""), tab=tab)
            if ok:
                self._sync_immediate_reply(
                    from_telegram, f"Resumed latest session {latest.get('id', '')[:8]}"
                )
            else:
                self._sync_immediate_reply(from_telegram, "Failed to resume latest session.")
        else:
            msg = (
                TerminalRenderer._box_header("Resume Session") +
                f"  No saved conversation sessions in {self.engine.cwd}\n" +
                f"  Usage: /resume <session-id>   (list: Recent Sessions in sidebar)\n" +
                TerminalRenderer._box_footer() + "\n"
            )
            TerminalRenderer.insert_text(tab.term_buffer, tab.term_view, msg, "system")
            self._sync_immediate_reply(from_telegram, "No saved sessions in this directory.")

    def _handle_switch_command(self, email: str, tab: SessionTab, from_telegram: bool = False) -> None:
        """`/switch <email>` — switch the active Google account."""
        email = (email or "").strip()
        if not email:
            self._on_account_btn_clicked()
            return
        ok, msg = self.account_manager.switch_active_account(email)
        if not ok:
            TerminalRenderer.insert_text(tab.term_buffer, tab.term_view, f"{msg}\n\n", "stderr")
            self._sync_immediate_reply(from_telegram, msg)
            return

        if getattr(self, "account_btn_lbl", None):
            self.account_btn_lbl.set_text(email)
        if hasattr(self, "sidebar") and self.sidebar:
            self.sidebar.update_runtime_state(
                self.engine.execution_mode, self.engine.model_name, self.engine.cwd
            )
        self._refresh_sidebar_limit_badge()
        TerminalRenderer.insert_text(
            tab.term_buffer,
            tab.term_view,
            f"{msg}\n⏳ Fetching live model limits for {email}...\n",
            "system",
        )

        def _worker():
            limits_data = model_limit_fetcher.fetch_all_limits(
                force=True,
                probe_apis=False,
                account_mgr=self.account_manager,
            )
            agy_summary = model_limit_fetcher.summarize_agy_data(limits_data.get("agy") or {})
            acct_models = model_limit_fetcher.get_account_models(email)
            info = model_limit_fetcher.get_model_limit_info(
                self.engine.model_id, self.engine.model_name
            )
            detail = info.get("badge") or agy_summary or (limits_data.get("agy") or {}).get("message", "")
            models_txt = f"{len(acct_models)} models: {', '.join(m['name'] for m in acct_models)}" if acct_models else ""

            def _done():
                self._refresh_sidebar_limit_badge()
                self._sync_model_menu_label()
                parts = []
                if detail:
                    parts.append(f"✓ {email} limits: {detail}")
                if models_txt:
                    parts.append(f"✓ {email} available ({models_txt})")
                summary_line = ("\n".join(parts) + "\n\n") if parts else "\n"
                TerminalRenderer.insert_text(tab.term_buffer, tab.term_view, summary_line, "status_ok")
                self._sync_immediate_reply(
                    from_telegram,
                    f"{msg}\n" + "\n".join(parts) if parts else msg,
                )
                return False

            GLib.idle_add(_done)

        threading.Thread(target=_worker, daemon=True).start()

    def _handle_helium_command(self, arg: str, tab: SessionTab, from_telegram: bool = False) -> None:
        """`/browser [inspect] [url] [instruction]` — launch/connect Helium (CDP) and run diagnostics."""
        raw_arg = (arg or "").strip()
        inspect_mode = False
        if raw_arg.lower().startswith("inspect "):
            inspect_mode = True
            raw_arg = raw_arg[len("inspect "):].strip()
        elif raw_arg.lower() == "inspect":
            inspect_mode = True
            raw_arg = ""

        parts = raw_arg.split(None, 1)
        url = parts[0] if parts else "http://localhost:5173"
        extra = parts[1].strip() if len(parts) > 1 else ""
        if not re.match(r"^(?:[a-z]+://|localhost|\d+\.)", url, re.IGNORECASE):
            url = "http://" + url

        tab.is_busy = True
        if tab == self._active_tab:
            self.input_dock.set_busy(True, hint=f"Opening & inspecting {url} in Helium (CDP)...")

        def _worker():
            opened_via = ""
            report: Dict[str, Any] = {}
            try:
                controller = helium_helper.HeliumController()
                wait_sec = 3.0 if inspect_mode else 2.0
                shot_path = "/tmp/helium_inspect.png" if inspect_mode else None
                report = controller.inspect_website(
                    url,
                    wait_seconds=wait_sec,
                    screenshot_path=shot_path,
                )
                if report.get("status") == "ok":
                    opened_via = "Helium (CDP)"
            except Exception as exc:
                report = {"url": url, "status": f"error: {exc}"}

            if not opened_via:
                try:
                    Gio.AppInfo.launch_default_for_uri(url, None)
                    opened_via = "default browser (CDP unavailable)"
                except Exception:
                    opened_via = ""

            def _on_done():
                tab.is_busy = False
                if tab == self._active_tab:
                    self.input_dock.set_busy(False)

                if opened_via:
                    if report.get("status") == "ok":
                        body = format_helium_report_for_terminal(report, opened_via=opened_via)
                        has_probs = bool(report.get("has_problems"))
                        tag = "stderr" if has_probs else "status_ok"
                    else:
                        detail = f"  Instruction: {extra}\n" if extra else ""
                        body = f"  URL        : {url}\n  Opened in  : {opened_via}\n{detail}"
                        tag = "system"

                    block = (
                        "\n" + TerminalRenderer._box_header("Helium Browser Helper (CDP)") +
                        body +
                        TerminalRenderer._box_footer() + "\n"
                    )
                    TerminalRenderer.insert_text(tab.term_buffer, tab.term_view, block, tag)
                    tg_summary = report.get("summary") or f"Opened {url} in {opened_via}"
                    will_autofix = bool(
                        extra and re.search(r"\b(fix|solve|debug|repair|update|edit|auto)\b", extra, re.IGNORECASE)
                    )

                    # If caller requested an auto-fix/follow-up, chain straight to agy
                    # without prematurely completing the Telegram task.
                    if will_autofix:
                        followup = (
                            f"Target URL: {url}\nUser request: {extra}\n"
                            f"Initial Helium CDP diagnostic summary: {tg_summary}"
                        )
                        self._run_agy_in_terminal(followup, followup, tab=tab, synced_tg=from_telegram)
                    else:
                        self._sync_immediate_reply(from_telegram, f"{tg_summary}\nURL: {url}")
                else:
                    block = (
                        "\n" + TerminalRenderer._box_header("Helium Browser Helper (CDP)") +
                        f"  ✗ Could not open {url}\n" +
                        "  Verify ~/.local/share/applications/helium.appimage or CDP port 9222.\n" +
                        TerminalRenderer._box_footer() + "\n"
                    )
                    TerminalRenderer.insert_text(tab.term_buffer, tab.term_view, block, "stderr")
                    self._sync_immediate_reply(from_telegram, f"Failed to open {url}")
                return False

            GLib.idle_add(_on_done)

        t = threading.Thread(target=_worker, daemon=True)
        tab.active_thread = t
        t.start()

    def _handle_exit_command(self, tab: SessionTab, from_telegram: bool = False) -> None:
        """`/exit` — stop any running process, then close the session window."""
        if tab.active_process:
            try:
                kill_process_safely(tab.active_process)
            except Exception:
                pass
            tab.active_process = None
        block = (
            "\n" + TerminalRenderer._box_header("Session Exit") +
            "  Active process stopped. Closing MadCoder Agent…\n" +
            "  Thank you for running Antigravity.\n" +
            TerminalRenderer._box_footer() + "\n"
        )
        TerminalRenderer.insert_text(tab.term_buffer, tab.term_view, block, "system")
        self._sync_immediate_reply(from_telegram, "Exiting MadCoder Agent session.")
        GLib.idle_add(self.close)

    def _run_agy_in_terminal(
        self,
        prompt: str,
        command: str,
        tab: SessionTab,
        synced_tg: bool = False,
        _retried_fresh_conv: bool = False,
    ):
        """Executes Antigravity CLI and streams agent thinking and tool operations."""
        if custom_models_manager.is_custom_model(self.engine.model_id):
            self._run_custom_model_in_terminal(prompt, tab, synced_tg)
            return

        agy_bin = shutil.which("agy") or os.path.expanduser("~/.local/bin/agy")
        if not agy_bin or not os.path.exists(agy_bin):
            msg = (
                "Antigravity CLI (`agy`) is not installed on this machine.\n"
                "You can still use this assistant with ANY AI API key (or 100% free Pollinations / local Ollama):\n"
                "  • Click Model in the sidebar (or type /connect) to add an API provider\n"
                "  • Or select a free model and send your prompt again!"
            )
            TerminalRenderer.insert_text(tab.term_buffer, tab.term_view, f"\n⚠️ {msg}\n\n", "stderr")
            self._clear_active_instruction()
            self._sync_immediate_reply(synced_tg, msg)
            return

        is_autodev = needs_autonomous_browser_workflow(prompt)
        agent_prompt = augment_prompt_for_autodev(prompt, self.engine.cwd) if is_autodev else prompt

        tab.is_busy = True
        if hasattr(tab, "tab_lbl") and tab.tab_lbl:
            tab.tab_lbl.set_text(tab.label)
        if tab == self._active_tab:
            busy_hint = (
                "Autonomous Dev + Helium CDP testing & fixing..."
                if is_autodev
                else "Antigravity thinking... Type input or stop"
            )
            self.input_dock.set_busy(True, hint=busy_hint)

        conv_id = tab.conversation_id
        cmd_args = build_agy_args(
            prompt=agent_prompt,
            model_id=self.engine.model_id,
            flags=self.engine.get_mode_flags(),
            conv_id=conv_id,
            output_format="stream-json",
        )

        tracker = TerminalRenderer.begin_activity_tracker(
            tab.term_buffer,
            tab.term_view,
            model_name=self.engine.model_name,
            collapsed_default=True,
        )

        start_time = time.time()
        env = get_extended_env(self.engine.model_id)

        try:
            proc = subprocess.Popen(
                cmd_args,
                cwd=self.engine.cwd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
                env=env,
                start_new_session=True,
            )
            tab.active_process = proc
        except Exception as exc:
            tab.is_busy = False
            self.input_dock.set_busy(False)
            TerminalRenderer.insert_text(tab.term_buffer, tab.term_view, f"\n✗ Failed to launch agent: {exc}\n\n", "stderr")
            return

        def worker():
            processed_steps: Set[str] = set()
            summary_pieces: List[str] = []
            final_resp: str = ""
            result_error: str = ""
            stderr_lines: List[str] = []
            active_conv_id: Optional[str] = conv_id
            transcript_path: Optional[str] = None
            last_file_pos = 0
            stream_state = {"hdr": False, "full": False, "footer": False, "mark": None}

            # Pre-scan existing transcript if continuing an existing conversation
            # so we NEVER re-process previous turns' steps or previous final responses!
            if active_conv_id:
                cand_full = os.path.expanduser(
                    f"~/.gemini/antigravity-cli/brain/{active_conv_id}/.system_generated/logs/transcript_full.jsonl"
                )
                cand = os.path.expanduser(
                    f"~/.gemini/antigravity-cli/brain/{active_conv_id}/.system_generated/logs/transcript.jsonl"
                )
                t_cand = cand_full if os.path.exists(cand_full) else (cand if os.path.exists(cand) else None)
                if t_cand and os.path.exists(t_cand):
                    transcript_path = t_cand
                    try:
                        with open(t_cand, "r", encoding="utf-8") as tf:
                            for line in tf:
                                if not line.strip():
                                    continue
                                try:
                                    step_dict = json.loads(line.strip())
                                    s_idx = step_dict.get("step_index", 0)
                                    s_type = step_dict.get("type", "")
                                    processed_steps.add(f"{s_idx}_{s_type}")
                                except Exception:
                                    pass
                            last_file_pos = tf.tell()
                    except Exception:
                        try:
                            last_file_pos = os.path.getsize(t_cand)
                        except Exception:
                            last_file_pos = 0

            def render_final_response(resp_text: str, elapsed: Optional[float] = None):
                nonlocal final_resp
                if not resp_text or stream_state["full"]:
                    return
                stream_state["full"] = True
                final_resp = resp_text

                # If streamed tokens were inserted, remove the temporary unformatted stream
                if stream_state.get("mark") and hasattr(stream_state["mark"], "get_deleted") and not stream_state["mark"].get_deleted():
                    try:
                        m = stream_state["mark"]
                        s_iter = tab.term_buffer.get_iter_at_mark(m)
                        e_iter = tab.term_buffer.get_end_iter()
                        tab.term_buffer.delete(s_iter, e_iter)
                        tab.term_buffer.delete_mark(m)
                    except Exception:
                        pass
                    stream_state["mark"] = None
                elif stream_state.get("hdr") and not stream_state.get("footer"):
                    TerminalRenderer.insert_response_footer(tab.term_buffer, tab.term_view)
                    stream_state["footer"] = True
                    return

                TerminalRenderer.finish_activity_tracker(tracker, elapsed)
                TerminalRenderer.insert_response_block(
                    tab.term_buffer, tab.term_view, resp_text, elapsed
                )
                tab.response_hdr_printed = False
                if hasattr(tab, "scroll_to_bottom"):
                    tab.scroll_to_bottom()

            def stdout_reader():
                nonlocal active_conv_id, final_resp, result_error
                for line in proc.stdout:
                    s_line = line.strip()
                    if not s_line:
                        continue
                    try:
                        ev = json.loads(s_line)
                    except Exception:
                        continue
                    if ev.get("event") == "init":
                        active_conv_id = ev.get("conversation_id")
                        if active_conv_id:
                            tab.conversation_id = active_conv_id
                            def _record_init_conv(cid=active_conv_id):
                                if tab == self._active_tab:
                                    self.engine.active_conversation_id = cid
                                self.engine.record_conversation_session(cid, prompt)
                                if hasattr(self, "sidebar") and self.sidebar:
                                    self.sidebar.refresh_sessions()
                                return False
                            GLib.idle_add(_record_init_conv)
                    elif ev.get("event") == "step_update":
                        delta = ev.get("step_update", {}).get("text_delta")
                        if delta:
                            if stream_state["full"]:
                                continue
                            if not stream_state["hdr"]:
                                stream_state["hdr"] = True
                                tab.response_hdr_printed = True
                                def _start_streaming():
                                    end_iter = tab.term_buffer.get_end_iter()
                                    stream_state["mark"] = tab.term_buffer.create_mark(None, end_iter, True)
                                    TerminalRenderer.insert_response_header(tab.term_buffer, tab.term_view)
                                GLib.idle_add(_start_streaming)
                            GLib.idle_add(TerminalRenderer.insert_text, tab.term_buffer, tab.term_view, delta, "reply_text")
                    elif ev.get("event") == "result":
                        res_obj = ev.get("result", {}) or {}
                        res_resp = res_obj.get("response", "")
                        res_err = res_obj.get("error", "")
                        if res_err:
                            result_error = str(res_err).strip()
                        if res_resp:
                            final_resp = res_resp
                            if not stream_state["full"]:
                                elapsed = time.time() - start_time
                                GLib.idle_add(render_final_response, final_resp, elapsed)

            def stderr_reader():
                if not proc.stderr:
                    return
                for line in proc.stderr:
                    if line:
                        stderr_lines.append(line)

            out_t = threading.Thread(target=stdout_reader, daemon=True)
            err_t = threading.Thread(target=stderr_reader, daemon=True)
            out_t.start()
            err_t.start()

            def process_transcript_slice():
                nonlocal last_file_pos, final_resp
                if not transcript_path or not os.path.exists(transcript_path):
                    return
                try:
                    with open(transcript_path, "r", encoding="utf-8") as tf:
                        tf.seek(last_file_pos)
                        lines = tf.readlines()
                        last_file_pos = tf.tell()

                    for nl in lines:
                        if not nl.strip():
                            continue
                        try:
                            step_dict = json.loads(nl.strip())
                        except Exception:
                            continue
                        parsed = parse_step(step_dict, processed_steps)
                        if not parsed:
                            continue

                        if parsed.thinking:
                            elapsed = time.time() - start_time
                            th_preview = " ".join(parsed.thinking.splitlines()[0].split())[:64]
                            GLib.idle_add(
                                TerminalRenderer.add_activity_item_step,
                                tracker,
                                "thought",
                                th_preview,
                                lambda th=parsed.thinking, el=elapsed: TerminalRenderer.insert_thinking_block(
                                    tab.term_buffer, tab.term_view, th, el
                                ),
                                "Thought",
                                elapsed,
                                False,
                            )
                            if hasattr(tab, "pip_card") and tab.pip_card:
                                GLib.idle_add(tab.pip_card.set_status, "Agent Thinking...")
                            if hasattr(self, "explorer") and self.explorer:
                                def _set_thinking():
                                    if hasattr(self.explorer, "robot_lbl"):
                                        self.explorer.robot_lbl.set_text("Agent Thinking...")
                                    if hasattr(self.explorer, "robot_banner"):
                                        self.explorer.robot_banner.add_css_class("vscode-robot-banner-active")
                                GLib.idle_add(_set_thinking)

                        for action in parsed.tool_actions:
                            if action.file_path:
                                tab.last_agent_file = action.file_path
                                if hasattr(self, "explorer") and self.explorer:
                                    GLib.idle_add(self.explorer.set_agent_activity, action.file_path, action.op_type)

                            if action.op_type == "writing":
                                c = clean_val(action.args.get("Content", ""))
                                is_append = bool(action.args.get("Append", action.args.get("_is_append", False)))
                                fp = action.file_path
                                fn = os.path.basename(fp) or fp
                                GLib.idle_add(self._reveal_code_area, tab)
                                GLib.idle_add(
                                    TerminalRenderer.add_activity_item_step,
                                    tracker,
                                    "wrote",
                                    fn,
                                    lambda p=fp, body=c: TerminalRenderer.insert_code_write(
                                        tab.term_buffer, tab.term_view, p, body
                                    ),
                                    "Wrote",
                                )
                                GLib.idle_add(tab.code_viewer.show_agent_writing, fp, c, is_append)
                                if hasattr(tab, "pip_card") and tab.pip_card:
                                    status_msg = f"Adding Lines to {fn}" if is_append else f"Writing {fn}"
                                    GLib.idle_add(tab.pip_card.set_status, status_msg)
                            elif action.op_type == "editing":
                                from core.runner import extract_edit_pairs
                                edit_pairs = action.args.get("_edit_pairs") or extract_edit_pairs(action.args)
                                tgt, rpl = edit_pairs[0] if edit_pairs else (
                                    clean_val(action.args.get("Target", "")),
                                    clean_val(action.args.get("Replacement", "")),
                                )
                                start_ln = action.args.get("_start_line")
                                fp = action.file_path
                                fn = os.path.basename(fp) or fp
                                GLib.idle_add(self._reveal_code_area, tab)
                                GLib.idle_add(
                                    TerminalRenderer.add_activity_item_step,
                                    tracker,
                                    "edited",
                                    fn,
                                    lambda p=fp, t=tgt, r=rpl, sl=start_ln, ep=edit_pairs: TerminalRenderer.insert_code_diff(
                                        tab.term_buffer,
                                        tab.term_view,
                                        p,
                                        t,
                                        r,
                                        sl,
                                        ep or None,
                                    ),
                                    "Edited",
                                )
                                GLib.idle_add(tab.code_viewer.show_agent_editing, fp, tgt, rpl, start_ln)
                                if hasattr(tab, "pip_card") and tab.pip_card:
                                    ln_info = f" (Ln {start_ln})" if start_ln else ""
                                    GLib.idle_add(tab.pip_card.set_status, f"Updating {fn}{ln_info}")
                            elif action.op_type == "checking":
                                start_ln = action.args.get("StartLine", 1)
                                try:
                                    start_ln = int(start_ln)
                                except Exception:
                                    start_ln = 1
                                fp = action.file_path
                                fn = os.path.basename(fp) or fp
                                GLib.idle_add(
                                    TerminalRenderer.add_activity_item_step,
                                    tracker,
                                    "explored",
                                    fn,
                                    lambda p=fp, sl=start_ln: TerminalRenderer.insert_tool_line(
                                        tab.term_buffer, tab.term_view, f"Check File: {p} (Ln {sl})"
                                    ),
                                    "Explored",
                                )
                                GLib.idle_add(tab.code_viewer.show_agent_checking, fp, "", start_ln)
                                if hasattr(tab, "pip_card") and tab.pip_card:
                                    GLib.idle_add(tab.pip_card.set_status, f"Checking {fn} (Ln {start_ln})")
                            elif action.op_type == "updating":
                                fp = action.file_path
                                fn = os.path.basename(fp) or fp
                                GLib.idle_add(
                                    TerminalRenderer.add_activity_item_step,
                                    tracker,
                                    "edited",
                                    fn,
                                    lambda p=fp: TerminalRenderer.insert_tool_line(
                                        tab.term_buffer, tab.term_view, f"Patch File: {p}"
                                    ),
                                    "Edited",
                                )
                            elif action.op_type == "command":
                                cmd_line = clean_val(action.args.get("CommandLine", ""))
                                cmd_short = " ".join(cmd_line.split())[:48]
                                GLib.idle_add(
                                    TerminalRenderer.add_activity_item_step,
                                    tracker,
                                    "ran",
                                    cmd_short or "command",
                                    lambda c_str=cmd_line: TerminalRenderer.insert_tool_line(
                                        tab.term_buffer, tab.term_view, f"Run: $ {c_str}"
                                    ),
                                    "Ran",
                                )
                                if hasattr(tab, "pip_card") and tab.pip_card:
                                    GLib.idle_add(tab.pip_card.set_status, f"Run: {cmd_line[:24]}")
                            elif action.op_type == "subagent":
                                sub_role = clean_val(action.args.get("Role", "Subagent"))
                                sub_prompt = clean_val(action.args.get("Prompt", "")).splitlines()[0][:80] if action.args.get("Prompt") else ""
                                msg_txt = f"Subagent ({sub_role}): {sub_prompt}" if sub_prompt else f"Subagent: {sub_role}"
                                GLib.idle_add(
                                    TerminalRenderer.add_activity_item_step,
                                    tracker,
                                    "tool",
                                    sub_role,
                                    lambda mt=msg_txt: TerminalRenderer.insert_tool_line(
                                        tab.term_buffer, tab.term_view, mt
                                    ),
                                    f"Subagent ({sub_role})",
                                    None,
                                    False,
                                )
                            else:
                                tname = action.name
                                GLib.idle_add(
                                    TerminalRenderer.add_activity_item_step,
                                    tracker,
                                    "tool",
                                    tname,
                                    lambda tn=tname: TerminalRenderer.insert_tool_line(
                                        tab.term_buffer, tab.term_view, f"Tool: {tn}"
                                    ),
                                    f"Tool: {tname}",
                                    None,
                                    False,
                                )
                            summary_pieces.append(action.summary_text)

                        if parsed.generic_output:
                            out_lines = parsed.generic_output.splitlines()
                            if len(out_lines) > 30:
                                out_preview = "\n".join(out_lines[:30]) + f"\n... ({len(out_lines) - 30} more output lines) ...\n\n"
                            else:
                                out_preview = parsed.generic_output + "\n\n"
                            GLib.idle_add(
                                TerminalRenderer.add_activity_output,
                                tracker,
                                lambda op=out_preview: TerminalRenderer.insert_text(
                                    tab.term_buffer, tab.term_view, op, "tool_out"
                                ),
                            )

                        if parsed.final_response:
                            final_resp = parsed.final_response
                            if parsed.tool_actions:
                                GLib.idle_add(
                                    TerminalRenderer.add_activity_narration,
                                    tracker,
                                    parsed.final_response,
                                )
                            elif not stream_state["full"] and proc.poll() is not None:
                                elapsed = time.time() - start_time
                                GLib.idle_add(render_final_response, final_resp, elapsed)

                except Exception:
                    pass

            while proc.poll() is None:
                if not transcript_path and active_conv_id:
                    cand_full = os.path.expanduser(f"~/.gemini/antigravity-cli/brain/{active_conv_id}/.system_generated/logs/transcript_full.jsonl")
                    cand = os.path.expanduser(f"~/.gemini/antigravity-cli/brain/{active_conv_id}/.system_generated/logs/transcript.jsonl")
                    if os.path.exists(cand_full):
                        transcript_path = cand_full
                    elif os.path.exists(cand):
                        transcript_path = cand
                    if transcript_path and last_file_pos == 0 and not processed_steps:
                        try:
                            with open(transcript_path, "r", encoding="utf-8") as tf:
                                for line in tf:
                                    if not line.strip():
                                        continue
                                    try:
                                        sd = json.loads(line.strip())
                                        s_idx = sd.get("step_index", 0)
                                        s_type = sd.get("type", "")
                                        processed_steps.add(f"{s_idx}_{s_type}")
                                    except Exception:
                                        pass
                                last_file_pos = tf.tell()
                        except Exception:
                            pass

                process_transcript_slice()
                time.sleep(0.3)

            # Flush final transcript updates
            if not transcript_path and active_conv_id:
                cand_full = os.path.expanduser(f"~/.gemini/antigravity-cli/brain/{active_conv_id}/.system_generated/logs/transcript_full.jsonl")
                cand = os.path.expanduser(f"~/.gemini/antigravity-cli/brain/{active_conv_id}/.system_generated/logs/transcript.jsonl")
                if os.path.exists(cand_full):
                    transcript_path = cand_full
                elif os.path.exists(cand):
                    transcript_path = cand
            process_transcript_slice()

            out_t.join(timeout=1.0)
            err_t.join(timeout=1.0)
            proc.poll()
            elapsed_total = time.time() - start_time
            code = proc.returncode or 0

            def on_done():
                was_active = tab.active_process is proc
                err_text = (result_error or "".join(stderr_lines)).strip()
                err_low = err_text.lower()
                if (
                    conv_id
                    and code != 0
                    and not _retried_fresh_conv
                    and was_active
                    and tab in self.tabs
                    and "conversation" in err_low
                    and "not found" in err_low
                ):
                    tab.conversation_id = None
                    TerminalRenderer.finish_activity_tracker(tracker, elapsed_total)
                    tab.is_busy = False
                    tab.active_process = None
                    tab.response_hdr_printed = False
                    if self.engine.active_conversation_id == conv_id:
                        self.engine.active_conversation_id = None
                        self.engine.save_state()
                    TerminalRenderer.insert_text(
                        tab.term_buffer,
                        tab.term_view,
                        f"\n↻ Conversation '{conv_id[:8]}' was not found; starting a fresh conversation…\n",
                        "system",
                    )
                    self._run_agy_in_terminal(
                        prompt,
                        command,
                        tab=tab,
                        synced_tg=synced_tg,
                        _retried_fresh_conv=True,
                    )
                    return

                TerminalRenderer.finish_activity_tracker(tracker, elapsed_total)
                tab.is_busy = False
                tab.active_process = None
                self._clear_active_instruction()
                if hasattr(tab, "tab_lbl") and tab.tab_lbl:
                    tab.tab_lbl.set_text(tab.label)
                if tab == self._active_tab:
                    self.input_dock.set_busy(False)
                if hasattr(tab, "pip_card") and tab.pip_card:
                    tab.pip_card.set_status("● Idle")

                # Fallback: if final_resp still not retrieved, inspect transcript file on disk
                nonlocal final_resp
                if not final_resp and transcript_path and os.path.exists(transcript_path):
                    try:
                        with open(transcript_path, "r", encoding="utf-8") as tf:
                            for line in tf:
                                if not line.strip():
                                    continue
                                sd = json.loads(line.strip())
                                if sd.get("type") == "PLANNER_RESPONSE" and sd.get("content"):
                                    final_resp = sd["content"].strip()
                    except Exception:
                        pass

                # Guarantee the final response is rendered into the terminal playground
                if final_resp and not stream_state["full"]:
                    render_final_response(final_resp, elapsed_total)
                elif stream_state.get("hdr") and not stream_state.get("footer"):
                    TerminalRenderer.insert_response_footer(tab.term_buffer, tab.term_view)
                    stream_state["footer"] = True

                active_email = self.account_manager.get_active_email() if self.account_manager else ""
                if code == 0 and self.account_manager and active_email:
                    if self.account_manager.is_model_quota_exceeded(active_email, self.engine.model_id):
                        self.account_manager.clear_model_quota(active_email, self.engine.model_id)

                if err_text and (code != 0 or not final_resp):
                    TerminalRenderer.insert_text(tab.term_buffer, tab.term_view, f"\n✗ {err_text}\n", "stderr")
                    err_low = err_text.lower()
                    if "not recognized as a known model" in err_low:
                        def _refresh_and_recover():
                            models = refresh_builtin_models_from_agy(force=True, timeout=12.0)
                            known_ids = {m[0] for m in models}
                            if self.engine.model_id not in known_ids:
                                new_id, new_name = get_default_model()
                                def _apply_fallback():
                                    self.engine.model_id = new_id
                                    self.engine.model_name = new_name
                                    self.engine.save_state()
                                    self.sidebar.update_runtime_state(self.engine.execution_mode, self.engine.model_name, self.engine.cwd)
                                    self._sync_model_menu_label()
                                    TerminalRenderer.insert_text(
                                        tab.term_buffer,
                                        tab.term_view,
                                        f"↻ Automatically migrated to available model: {new_name} ({new_id})\n",
                                        "system",
                                    )
                                    return False
                                GLib.idle_add(_apply_fallback)
                        threading.Thread(target=_refresh_and_recover, daemon=True).start()
                    elif any(k in err_low for k in ("quota", "rate limit", "exhausted", "resource_exhausted", "429")):
                        if self.account_manager and active_email:
                            self.account_manager.mark_model_quota_exceeded(active_email, self.engine.model_id, err_text[:200])
                            alt = self.account_manager.get_alternative_model(self.engine.model_id, active_email)
                            if alt:
                                TerminalRenderer.insert_text(
                                    tab.term_buffer,
                                    tab.term_view,
                                    f"💡 Tip: Model '{self.engine.model_name}' hit quota. Switch via `/model {alt[0]}` ({alt[1]}) or `/accounts`.\n",
                                    "system",
                                )

                tab.response_hdr_printed = False

                status_ok = code == 0
                status_icon = "OK" if status_ok else "ERROR"
                TerminalRenderer.insert_status(
                    tab.term_buffer, tab.term_view,
                    ok=status_ok, exit_code=code, elapsed=elapsed_total,
                )
                if hasattr(tab, "scroll_to_bottom"):
                    tab.scroll_to_bottom()

                if hasattr(self, "explorer") and self.explorer:
                    self.explorer.clear_agent_active()
                    self.explorer.rescan(force=True)

                # Sync back to Telegram if task originated from bot
                if synced_tg or self.telegram.auto_sync:
                    try:
                        head = "Completed" if status_ok else "Failed"
                        tg_text = format_telegram_agent_summary(
                            head=head,
                            elapsed=elapsed_total,
                            exit_code=code,
                            model_name=self.engine.model_name,
                            actions=summary_pieces,
                            response_md=final_resp or "",
                            error_text=err_text or "",
                            ok=status_ok,
                        )
                        self.telegram.send_message(tg_text)
                    except Exception:
                        pass
                if synced_tg or getattr(self, "_current_task_id", None):
                    self._finish_sync_task(
                        "completed" if code == 0 else "failed",
                        final_resp or err_text or "Finished",
                    )

            GLib.idle_add(on_done)

        t = threading.Thread(target=worker, daemon=True)
        tab.active_thread = t
        t.start()

    def _run_custom_model_in_terminal(self, prompt: str, tab: SessionTab, synced_tg: bool = False):
        """Executes instruction directly using user-added custom model API without blocking GTK UI."""
        tab.is_busy = True
        cancel_ev = threading.Event()
        tab.custom_cancel_event = cancel_ev
        if not hasattr(tab, "custom_chat_history") or tab.custom_chat_history is None:
            tab.custom_chat_history = []

        if hasattr(tab, "tab_lbl") and tab.tab_lbl:
            tab.tab_lbl.set_text(tab.label)
        if tab == self._active_tab:
            self.input_dock.set_busy(True, hint=f"{self.engine.model_name} thinking... Type input or stop")

        TerminalRenderer.insert_text(
            tab.term_buffer,
            tab.term_view,
            "\n" + TerminalRenderer._box_header(f"Custom Model · {self.engine.model_name}") + "\n",
            "system",
        )

        start_time = time.time()
        if hasattr(tab, "pip_card") and tab.pip_card:
            GLib.idle_add(tab.pip_card.set_status, f"Querying {self.engine.model_name}...")

        def _finish_ui():
            tab.is_busy = False
            tab.custom_cancel_event = None
            if hasattr(tab, "tab_lbl") and tab.tab_lbl:
                tab.tab_lbl.set_text(tab.label)
            if hasattr(tab, "pip_card") and tab.pip_card:
                tab.pip_card.set_status("● Idle")
            if tab == self._active_tab:
                self.input_dock.set_busy(False)
            return False

        def custom_worker():
            sys_prompt = (
                f"You are MadCoder, an expert AI coding and system automation agent on Linux.\n"
                f"Active Workspace: '{self.engine.cwd}'\n"
                "Execute the user request accurately and thoroughly.\n"
                "When you need to inspect files, run tests, edit code, or run shell commands, "
                "output each command in a ```bash ... ``` code block. Commands are executed on the machine "
                "and their stdout/stderr will be returned to you in the next turn so you can verify and finish."
            )
            messages_hist = list(tab.custom_chat_history[-16:]) + [{"role": "user", "content": prompt}]
            final_reply = ""
            max_agent_turns = 5

            for turn_idx in range(max_agent_turns):
                ok, reply = custom_models_manager.chat_completion(
                    model_id=self.engine.model_id,
                    prompt=prompt,
                    system_prompt=sys_prompt,
                    max_tokens=2048,
                    messages=messages_hist,
                )

                if cancel_ev.is_set():
                    GLib.idle_add(_finish_ui)
                    return

                if not ok:
                    def _on_api_error(err_msg=reply):
                        self._clear_active_instruction()
                        self._refresh_sidebar_limit_badge()
                        TerminalRenderer.insert_text(tab.term_buffer, tab.term_view, f"\n✗ Custom Model API Error:\n{err_msg}\n\n", "stderr")
                        if synced_tg or getattr(self, "_current_task_id", None):
                            self._sync_immediate_reply(synced_tg, f"❌ Model API Error:\n{err_msg}")
                            self._finish_sync_task("failed", err_msg)
                        _finish_ui()
                        return False

                    GLib.idle_add(_on_api_error)
                    return

                final_reply = reply
                messages_hist.append({"role": "assistant", "content": reply})

                def _render_reply(txt=reply, first_turn=(turn_idx == 0)):
                    if first_turn:
                        TerminalRenderer.insert_response_header(tab.term_buffer, tab.term_view)
                    TerminalRenderer.insert_formatted_reply(tab.term_buffer, tab.term_view, txt)
                    return False

                GLib.idle_add(_render_reply)

                blocks = [b.strip() for b in re.findall(r"```(?:bash|sh)?\n(.*?)```", reply, re.DOTALL) if b.strip()]
                if not blocks:
                    break

                obs_parts: List[str] = []
                for cmd in blocks:
                    if cancel_ev.is_set():
                        break
                    GLib.idle_add(TerminalRenderer.insert_tool_line, tab.term_buffer, tab.term_view, f"Run: $ {cmd}")
                    t0 = time.time()
                    retcode, stdout, stderr, timed_out = run_shell_command(
                        cmd,
                        cwd=self.engine.cwd,
                        timeout=60,
                        env=get_extended_env(self.engine.model_id),
                    )
                    elapsed = time.time() - t0

                    def _render_cmd_out(out=stdout, err=stderr, rc=retcode, el=elapsed):
                        if out:
                            TerminalRenderer.insert_text(tab.term_buffer, tab.term_view, out + ("\n" if not out.endswith("\n") else ""), "out")
                        if err:
                            TerminalRenderer.insert_text(tab.term_buffer, tab.term_view, err + ("\n" if not err.endswith("\n") else ""), "stderr")
                        TerminalRenderer.insert_status(tab.term_buffer, tab.term_view, ok=(rc == 0), exit_code=rc, elapsed=el)
                        return False

                    GLib.idle_add(_render_cmd_out)
                    combined = (stdout or stderr or "(no output)").strip()
                    obs_parts.append(f"$ {cmd}\nexit_code={retcode}\n{combined[:3000]}")

                if cancel_ev.is_set():
                    break
                messages_hist.append({
                    "role": "user",
                    "content": "Command results:\n" + "\n---\n".join(obs_parts) + "\n\nContinue with more ```bash``` commands if needed, or provide the final answer without bash blocks.",
                })

            # Save conversation turn in tab history
            tab.custom_chat_history.append({"role": "user", "content": prompt})
            tab.custom_chat_history.append({"role": "assistant", "content": final_reply})
            if len(tab.custom_chat_history) > 20:
                tab.custom_chat_history = tab.custom_chat_history[-20:]

            total_elapsed = time.time() - start_time

            def _on_all_done():
                self._clear_active_instruction()
                self._refresh_sidebar_limit_badge()
                if not cancel_ev.is_set():
                    TerminalRenderer.insert_response_footer(tab.term_buffer, tab.term_view)
                    TerminalRenderer.insert_status(
                        tab.term_buffer,
                        tab.term_view,
                        ok=True,
                        elapsed=total_elapsed,
                        detail=f"custom-api · {self.engine.model_name}",
                    )
                    if hasattr(self, "explorer") and self.explorer:
                        self.explorer.rescan(force=True)
                    if synced_tg or getattr(self, "_current_task_id", None):
                        self._sync_immediate_reply(synced_tg, final_reply)
                        self._finish_sync_task("completed", final_reply)
                _finish_ui()
                return False

            GLib.idle_add(_on_all_done)

        t = threading.Thread(target=custom_worker, daemon=True)
        tab.active_thread = t
        t.start()

    def _run_shell_in_terminal(self, prompt: str, command: str, tab: SessionTab, synced_tg: bool = False):
        """Runs a direct bash shell command with real-time output capture."""
        tab.is_busy = True
        if hasattr(tab, "tab_lbl") and tab.tab_lbl:
            tab.tab_lbl.set_text(tab.label)
        if tab == self._active_tab:
            self.input_dock.set_busy(True, hint="Running shell command...")
        start_time = time.time()

        def worker():
            code, stdout, stderr, timed_out = run_shell_command(command, cwd=self.engine.cwd, timeout=60)
            elapsed = time.time() - start_time

            def on_done():
                tab.is_busy = False
                tab.active_process = None
                self._clear_active_instruction()
                if hasattr(tab, "tab_lbl") and tab.tab_lbl:
                    tab.tab_lbl.set_text(tab.label)
                if tab == self._active_tab:
                    self.input_dock.set_busy(False)

                if stdout:
                    TerminalRenderer.insert_text(tab.term_buffer, tab.term_view, stdout + ("\n" if not stdout.endswith("\n") else ""), "out")
                if stderr:
                    TerminalRenderer.insert_text(tab.term_buffer, tab.term_view, stderr + ("\n" if not stderr.endswith("\n") else ""), "stderr")

                status_ok = code == 0
                status_icon = "OK" if status_ok else "ERROR"
                TerminalRenderer.insert_status(
                    tab.term_buffer, tab.term_view,
                    ok=status_ok, exit_code=code, elapsed=elapsed,
                )

                if hasattr(self, "explorer") and self.explorer:
                    self.explorer.rescan(force=True)

                if synced_tg:
                    try:
                        emoji = "✅" if status_ok else "❌"
                        head = "Completed" if status_ok else "Failed"
                        out_content = stdout or stderr or "Done."
                        short_out = out_content[:1500] if len(out_content) <= 1500 else out_content[:1450] + "…"
                        self.telegram.send_message(
                            f"{emoji} <b>{head}</b> · {elapsed:.1f}s · exit {code}\n\n"
                            f"<pre><code>{html.escape(short_out)}</code></pre>"
                        )
                    except Exception:
                        pass
                if synced_tg or getattr(self, "_current_task_id", None):
                    self._finish_sync_task("completed" if code == 0 else "failed", stdout or stderr or "Finished")

            GLib.idle_add(on_done)

        t = threading.Thread(target=worker, daemon=True)
        tab.active_thread = t
        t.start()

    # ---------------------------------------------------------------------------
    # Navigation & Popover Triggers
    # ---------------------------------------------------------------------------
    def _on_input_mode_trigger(self, btn: Gtk.Widget):
        pop = create_mode_popover(
            parent_btn=btn,
            current_mode=self.engine.execution_mode,
            on_mode_selected=self._on_mode_selected,
            on_command_selected=lambda cmd: self._execute_instruction(cmd),
        )
        pop.popup()

    def _on_mode_selected(self, mode_id: str):
        self.engine.set_execution_mode(mode_id)
        self.sidebar.update_runtime_state(self.engine.execution_mode, self.engine.model_name, self.engine.cwd)
        self.input_dock.set_mode_info(mode_id)
        TerminalRenderer.insert_text(self.term_buffer, self.term_view, f"[Mode] Switched Mode: {AVAILABLE_MODES[mode_id]['name']}\n\n", "system")

    def _on_toggle_mode_clicked(self):
        modes = list(AVAILABLE_MODES.keys())
        idx = (modes.index(self.engine.execution_mode) + 1) % len(modes) if self.engine.execution_mode in modes else 0
        self._on_mode_selected(modes[idx])

    def _sync_model_menu_label(self):
        btn = getattr(self, "model_menu_btn", None)
        if not btn:
            return
        btn.set_tooltip_text(f"Switch AI Model ({self.engine.model_name})")
        child = btn.get_child()
        if isinstance(child, Gtk.Box):
            nxt = child.get_first_child()
            while nxt is not None:
                if isinstance(nxt, Gtk.Label):
                    nxt.set_text(f"AI Model: {self.engine.model_name}")
                    break
                nxt = nxt.get_next_sibling()

    def _on_change_model_clicked(self):
        def on_chosen(model_id: str, model_name: str):
            self.engine.model_id = model_id
            self.engine.model_name = model_name
            self.engine.save_state()
            self.sidebar.update_runtime_state(self.engine.execution_mode, self.engine.model_name, self.engine.cwd)
            self._sync_model_menu_label()
            self._refresh_sidebar_limit_badge()
            TerminalRenderer.insert_text(self.term_buffer, self.term_view, f"Model set to: {model_name}\n\n", "system")

        dlg = ModelSelectorDialog(
            current_model_id=self.engine.model_id,
            on_model_selected=on_chosen,
            account_mgr=self.account_manager,
            on_limits_updated_cb=self._refresh_sidebar_limit_badge,
        )
        dlg.present(self)

    def _on_browse_workspace_clicked(self):
        chooser = Gtk.FileChooserNative.new(
            "Select Working Directory",
            self,
            Gtk.FileChooserAction.SELECT_FOLDER,
            "Select",
            "Cancel",
        )
        chooser.set_current_folder(Gio.File.new_for_path(self.engine.cwd))

        def on_response(dialog, response_id):
            if response_id == Gtk.ResponseType.ACCEPT:
                gfile = dialog.get_file()
                if gfile:
                    self.engine.set_cwd(gfile.get_path())
                    self.sidebar.update_runtime_state(self.engine.execution_mode, self.engine.model_name, self.engine.cwd)
                    TerminalRenderer.insert_text(self.term_buffer, self.term_view, f"Directory changed to: {self.engine.cwd}\n\n", "system")
                    if hasattr(self, "explorer") and self.explorer:
                        self.explorer.rescan(force=True)

        chooser.connect("response", on_response)
        chooser.show()

    def _on_workspace_layout_changed(self, new_order: List[str]):
        if hasattr(self, "workspace_layout") and self.workspace_layout and new_order:
            cfg = settings_manager.get_workspace_layout()
            cfg_tree = normalize_layout_tree(cfg.get("layout_tree"), new_order)
            preset_id = detect_preset_id(cfg_tree)
            if flatten_tree_leaves(cfg_tree) != list(new_order):
                cfg_tree = build_tree_from_preset(preset_id, new_order)
            self.workspace_layout.order = list(new_order)
            self.workspace_layout.layout_tree = cfg_tree
            self.workspace_layout.ratio_0, self.workspace_layout.ratio_1 = (
                self.workspace_layout._default_ratios_for_tree()
            )
            self.workspace_layout.rebuild_layout()

    def _on_workspace_layout_btn_clicked(self, anchor_btn: Gtk.Widget):
        """Opens the 2D workspace layout switcher popover anchored to a header or menu button."""
        if not hasattr(self, "workspace_layout") or not self.workspace_layout:
            return
        wl = self.workspace_layout
        visible = {
            sid: wl.is_section_visible(sid)
            for sid in ("explorer", "terminal", "code_viewer")
        }
        pop = create_workspace_layout_popover(
            parent_btn=anchor_btn,
            current_preset=wl.get_current_preset_id(),
            current_order=list(wl.order),
            visible_sections=visible,
            on_apply_preset=self._on_apply_workspace_preset,
            on_toggle_section=self._on_toggle_workspace_section,
        )
        pop.popup()

    def _ensure_code_viewer_loaded_for_tab(self, tab: Optional[SessionTab]) -> None:
        if not tab or not getattr(tab, "code_viewer", None):
            return
        target_f = getattr(tab, "last_agent_file", None)
        if not tab.code_viewer.current_file_path and target_f:
            tab.code_viewer.open_file(target_f)
        tab.code_viewer.set_visible(True)

    def _on_apply_workspace_preset(
        self,
        preset_id: str,
        order: Optional[List[str]] = None,
        show_all: bool = False,
    ):
        """Applies a 1D/2D workspace split preset and optionally reveals all three panes."""
        wl = getattr(self, "workspace_layout", None)
        if not wl:
            return
        wl.apply_preset(preset_id, order=order)
        if not show_all:
            return

        if hasattr(self, "explorer_toggle_btn") and self.explorer_toggle_btn:
            if not self.explorer_toggle_btn.get_active():
                self.explorer_toggle_btn.set_active(True)
            else:
                wl.set_section_visible("explorer", True)
                if hasattr(self, "explorer") and self.explorer:
                    self.explorer.set_visible(True)
        else:
            wl.set_section_visible("explorer", True)

        tab = getattr(self, "_active_tab", None)
        if tab:
            self._ensure_code_viewer_loaded_for_tab(tab)
            tab.set_view_mode("split", user_initiated=True)
            wl.set_section_visible("terminal", True)
            wl.set_section_visible("code_viewer", True)
            self._sync_code_viewer_header()
        else:
            wl.set_section_visible("terminal", True)
            wl.set_section_visible("code_viewer", True)

    def _on_toggle_workspace_section(self, section_id: str, visible: bool):
        """Shows or hides an individual workspace pane while keeping tab view mode synchronized."""
        wl = getattr(self, "workspace_layout", None)
        if not wl:
            return

        if section_id == "explorer":
            if hasattr(self, "explorer_toggle_btn") and self.explorer_toggle_btn:
                if self.explorer_toggle_btn.get_active() != visible:
                    self.explorer_toggle_btn.set_active(visible)
                    return
            wl.set_section_visible("explorer", visible)
            if hasattr(self, "explorer") and self.explorer:
                self.explorer.set_visible(visible)
                if visible:
                    self.explorer.rescan(force=True)
            return

        tab = getattr(self, "_active_tab", None)
        if section_id == "code_viewer":
            if visible:
                self._ensure_code_viewer_loaded_for_tab(tab)
                if tab and wl.is_section_visible("terminal"):
                    tab.set_view_mode("split", user_initiated=True)
                wl.set_section_visible("code_viewer", True)
                self._sync_code_viewer_header()
            else:
                wl.set_section_visible("code_viewer", False)
                if tab and wl.is_section_visible("terminal"):
                    tab.set_view_mode("terminal", user_initiated=True)
            return

        if section_id == "terminal":
            wl.set_section_visible("terminal", visible)
            if visible and tab:
                mode = "split" if wl.is_section_visible("code_viewer") else "terminal"
                tab.set_view_mode(mode, user_initiated=True)
                wl.set_section_visible("terminal", True)
                wl.set_section_visible("code_viewer", mode == "split")

    def _on_settings_btn_clicked(self, _=None):
        try:
            dlg = SettingsDialog(
                parent=self,
                on_saved_cb=self._on_settings_saved,
                current_model_name=self.engine.model_name,
                on_open_models_cb=self._on_change_model_clicked,
                on_open_accounts_cb=self._on_manage_accounts_dialog,
                on_open_telegram_cb=lambda: self._on_telegram_btn_clicked(None),
                on_reset_layout_cb=self._on_workspace_layout_changed,
            )
            dlg.present(self)
        except Exception as e:
            print(f"Error presenting SettingsDialog: {e}")

    def _on_check_updates_clicked(self):
        if self._pending_restart_update:
            self._restart_application()
            return
        tab = self._active_tab
        if tab:
            self._handle_update_command(tab, from_telegram=False)

    def _handle_update_command(self, tab: SessionTab, from_telegram: bool = False) -> None:
        """Checks GitHub for updates, applies them cleanly, and restarts when idle."""
        TerminalRenderer.insert_text(
            tab.term_buffer, tab.term_view,
            "🔄 Checking GitHub for latest MadCoderAgent updates...\n", "system"
        )

        def _worker():
            res = updater.check_and_apply_update(quick=False, sync_deps=True, force=True)

            def _apply():
                msg = res.get("message", "Update check completed.")
                if res.get("updated"):
                    self._pending_restart_update = res
                    TerminalRenderer.insert_text(
                        tab.term_buffer, tab.term_view,
                        f"✓ {msg}\n♻️ Restarting MadCoder Agent to apply update...\n\n", "status_ok"
                    )
                    self._sync_immediate_reply(from_telegram, f"Updated from GitHub: {msg}")
                    if not tab.is_busy and not self._is_executing_task:
                        GLib.timeout_add(450, lambda: (self._restart_application(), False)[1])
                    else:
                        self._show_update_ready_ui(res)
                elif res.get("ok"):
                    TerminalRenderer.insert_text(
                        tab.term_buffer, tab.term_view, f"✓ {msg}\n\n", "status_ok"
                    )
                    self._sync_immediate_reply(from_telegram, msg)
                else:
                    TerminalRenderer.insert_text(
                        tab.term_buffer, tab.term_view, f"⚠ {msg}\n\n", "status_err"
                    )
                    self._sync_immediate_reply(from_telegram, msg)
                return False

            GLib.idle_add(_apply)

        threading.Thread(target=_worker, daemon=True, name="ManualUpdater").start()

    def _show_update_ready_ui(self, res: Dict[str, Any]) -> None:
        self._pending_restart_update = res
        if hasattr(self, "update_ready_btn") and self.update_ready_btn:
            self.update_ready_btn.set_visible(True)
        if hasattr(self, "update_btn") and self.update_btn:
            row = self.update_btn.get_child()
            if row:
                child = row.get_first_child()
                while child is not None:
                    if isinstance(child, Gtk.Label):
                        child.set_text("Restart to Apply Update")
                        break
                    child = child.get_next_sibling()

    def _restart_application(self) -> None:
        """Saves session state and re-execs the desktop app with newly updated code."""
        self._on_window_close_request(None)
        reexec_current_process()

    def _start_update_poller(self) -> None:
        """Background GitHub update poller so downloaded apps sync automatically on push."""
        if "unittest" in sys.modules or not auto_update_enabled():
            return

        def _run_check() -> None:
            if not self._running or self._pending_restart_update:
                return
            try:
                res = updater.check_and_apply_update(quick=True, sync_deps=True, force=False)
                if res.get("updated"):
                    def _notify():
                        if not self._running:
                            return False
                        self._show_update_ready_ui(res)
                        tab = self._active_tab
                        if tab and tab.term_buffer:
                            TerminalRenderer.insert_text(
                                tab.term_buffer, tab.term_view,
                                f"\n🔄 Update downloaded from GitHub ({res.get('message', '')}). "
                                "Click '↻ Update Ready' or run /update to restart.\n\n",
                                "system",
                            )
                        return False
                    GLib.idle_add(_notify)
            except Exception:
                pass

        # Initial check 4s after window appears, then every 15 minutes
        GLib.timeout_add_seconds(4, lambda: (threading.Thread(target=_run_check, daemon=True).start(), False)[1])

        def _periodic():
            if not self._running:
                return GLib.SOURCE_REMOVE
            threading.Thread(target=_run_check, daemon=True).start()
            return GLib.SOURCE_CONTINUE

        GLib.timeout_add_seconds(900, _periodic)

    def _on_settings_saved(self):
        """Immediately updates layouts, queues redraws, and refreshes the tree after saving preferences."""
        try:
            self.queue_resize()
            self.queue_draw()
            if hasattr(self, "explorer") and self.explorer:
                self.explorer.rescan(force=True)
            for tab in self.tabs:
                if hasattr(tab, "term_view") and tab.term_view:
                    tab.term_view.queue_resize()
                    tab.term_view.queue_draw()
                if hasattr(tab, "code_viewer") and tab.code_viewer and hasattr(tab.code_viewer, "text_view"):
                    tab.code_viewer.text_view.queue_resize()
                    tab.code_viewer.text_view.queue_draw()
                if hasattr(tab, "pip_view") and tab.pip_view:
                    tab.pip_view.queue_resize()
                    tab.pip_view.queue_draw()
        except Exception as e:
            print(f"[SETTINGS] Post-save UI refresh note: {e}")

    def _on_voice_btn_clicked(self, btn: Gtk.Widget):
        if voice_manager:
            is_running, _ = voice_manager.is_voice_server_running()
        else:
            is_running = False
        url = voice_manager.get_voice_server_url() if voice_manager else ""

        def on_action():
            if is_running:
                voice_manager.stop_voice_server()
            else:
                voice_manager.start_voice_server()

        def on_open():
            if url:
                Gio.AppInfo.launch_default_for_uri(url, None)

        pop = create_voice_popover(btn, bool(is_running), url, on_action, on_open)
        pop.popup()

    def _handle_voice_call_command(self):
        if voice_manager:
            running, _ = voice_manager.is_voice_server_running()
            if not running:
                voice_manager.start_voice_server()
            url = voice_manager.get_voice_server_url()
            TerminalRenderer.insert_text(self.term_buffer, self.term_view, f"[Voice] Voice Call Gateway Online:\n{url}\n\n", "system")
            Gio.AppInfo.launch_default_for_uri(url, None)

    def _on_account_btn_clicked(self):
        parent_btn = getattr(self, "account_btn", None) or getattr(self.sidebar, "acc_btn", None)
        pop = create_account_popover(
            parent_btn=parent_btn,
            account_mgr=self.account_manager,
            on_switch_account=self._on_switch_account,
            on_manage_accounts=self._on_manage_accounts_dialog,
            on_login=lambda: self._handle_login_command(self._active_tab) if self._active_tab else None,
            on_connect_api=self._on_connect_api_dialog,
            on_fetch_limits=lambda: self._render_quota_block(False, self._active_tab, probe_apis=True) if self._active_tab else None,
        )
        pop.popup()

    def _on_switch_account(self, email: str, already_switched: bool = False, fetch_limits: bool = True):
        if email and not already_switched:
            ok, msg = self.account_manager.switch_active_account(email)
            if not ok:
                TerminalRenderer.insert_text(self.term_buffer, self.term_view, f"{msg}\n\n", "stderr")
                return
        if email:
            TerminalRenderer.insert_text(
                self.term_buffer,
                self.term_view,
                f"Active Account Switched: {email} (refreshing live model limits...)\n\n",
                "system",
            )
        self.sidebar.update_runtime_state(self.engine.execution_mode, self.engine.model_name, self.engine.cwd)
        if getattr(self, "account_btn_lbl", None):
            self.account_btn_lbl.set_text(email or "Sign in / API")
        self._refresh_sidebar_limit_badge()
        if fetch_limits:
            threading.Thread(target=self._warm_model_limits_worker, args=(True,), daemon=True).start()

    def _on_manage_accounts_dialog(self):
        try:
            dlg = AccountManagerDialog(
                account_mgr=self.account_manager,
                account_manager=self.account_manager,
                on_switched_cb=lambda em: self._on_switch_account(em, already_switched=True, fetch_limits=False),
                on_account_switched=lambda em: self._on_switch_account(em, already_switched=True, fetch_limits=False),
                on_limits_updated_cb=self._refresh_sidebar_limit_badge,
            )
            dlg.present(self)
        except Exception as e:
            print(f"Error presenting AccountManagerDialog: {e}")

    def _on_telegram_btn_clicked(self, _):
        dlg = TelegramConfigDialog(telegram_service=self.telegram)
        dlg.present(self)

    def _on_import_files_clicked(self):
        chooser = Gtk.FileChooserNative.new(
            "Attach Context Files",
            self,
            Gtk.FileChooserAction.OPEN,
            "Attach",
            "Cancel",
        )
        chooser.set_select_multiple(True)

        def on_response(dialog, response_id):
            if response_id == Gtk.ResponseType.ACCEPT:
                gfiles = dialog.get_files()
                for i in range(gfiles.get_n_items()):
                    gf = gfiles.get_item(i)
                    self.input_dock.add_attachment(gf.get_path())

        chooser.connect("response", on_response)
        chooser.show()

    def _on_simulate_task_clicked(self):
        self.task_manager.add_task(
            "Check disk space and system uptime",
            user_id="simulated",
            sender="Local Simulator",
            cwd=self.engine.cwd,
        )
        is_busy = (self._active_tab.is_busy if self._active_tab else False) or self._is_executing_task
        self.task_banner.refresh(is_online=True, is_busy=is_busy)
        if not is_busy:
            self._run_next_queued_task()

    def _on_clear_queue_clicked(self):
        if hasattr(self.task_manager, "clear_all"):
            self.task_manager.clear_all()
        elif hasattr(self.task_manager, "clear_completed"):
            self.task_manager.clear_completed()
        self._is_executing_task = False
        self._current_task_id = None
        self.task_banner.refresh(is_online=self.telegram.check_online(), is_busy=False)

    def _on_execute_specific_telegram_task(self, task_id: str):
        self.task_manager.promote_to_next(task_id)
        is_busy = (self._active_tab.is_busy if self._active_tab else False) or self._is_executing_task
        if not is_busy:
            self._run_next_queued_task()

    def _on_remove_telegram_task(self, task_id: str):
        self.task_manager.remove_task(task_id)
        is_busy = (self._active_tab.is_busy if self._active_tab else False) or self._is_executing_task
        self.task_banner.refresh(is_online=self.telegram.check_online(), is_busy=is_busy)

    def _run_next_queued_task(self):
        next_t = self.task_manager.pop_next_pending_task()
        if not next_t:
            return
        self._is_executing_task = True
        inst = next_t.get("instruction", "")
        task_cwd = next_t.get("cwd")
        sender = next_t.get("sender", "Telegram")
        self._current_task_id = next_t.get("id")
        tab = self._active_tab

        # Switch to task working directory if specified and valid
        if task_cwd and os.path.isdir(task_cwd) and os.path.abspath(self.engine.cwd) != os.path.abspath(task_cwd):
            self.engine.set_cwd(task_cwd)
            self.sidebar.update_runtime_state(self.engine.execution_mode, self.engine.model_name, self.engine.cwd)
            if hasattr(self, "explorer") and self.explorer:
                self.explorer.rescan(force=True)

        self.task_banner.refresh(is_online=True, is_busy=True)

        # Notify Telegram that queued instruction has started executing
        if self.telegram.is_configured():
            try:
                home = os.path.expanduser("~")
                short_d = "~" + self.engine.cwd[len(home):] if self.engine.cwd.startswith(home) else self.engine.cwd
                self.telegram.send_message(
                    f"<b>Started Executing Instruction</b>\n"
                    f"<b>Directory:</b> <code>{html.escape(short_d)}</code>\n"
                    f"<code>{html.escape(inst[:300])}</code>"
                )
            except Exception:
                pass

        try:
            self._execute_instruction(
                inst,
                from_telegram=True,
                tab=tab,
                task_sender=sender,
                task_cwd=self.engine.cwd,
            )
            if tab and not tab.is_busy:
                self._finish_sync_task("completed", "Immediate command finished")
        except Exception as exc:
            self._finish_sync_task("failed", str(exc))

    def _finish_sync_task(self, status: str = "completed", result: Optional[str] = None):
        tid = getattr(self, "_current_task_id", None)
        if tid:
            self.task_manager.mark_task_status(tid, status, result)
            if status == "completed":
                self.task_manager.remove_task(tid)
            self._current_task_id = None
        self._is_executing_task = False
        self._clear_active_instruction()
        is_busy = self._active_tab.is_busy if self._active_tab else False
        GLib.idle_add(lambda: self.task_banner.refresh(is_online=self.telegram.check_online(), is_busy=is_busy))

    def _find_transcript_path(self, conv_id: str) -> Optional[str]:
        """Locates the transcript_full.jsonl (or transcript.jsonl) path for a conversation ID in the Antigravity brain directory."""
        brain_dir = os.path.expanduser("~/.gemini/antigravity-cli/brain")
        direct_full = os.path.join(brain_dir, conv_id, ".system_generated", "logs", "transcript_full.jsonl")
        if os.path.exists(direct_full):
            return direct_full
        direct = os.path.join(brain_dir, conv_id, ".system_generated", "logs", "transcript.jsonl")
        if os.path.exists(direct):
            return direct
        if os.path.isdir(brain_dir):
            try:
                for entry in os.scandir(brain_dir):
                    if entry.is_dir() and entry.name.startswith(conv_id):
                        cand_full = os.path.join(entry.path, ".system_generated", "logs", "transcript_full.jsonl")
                        if os.path.exists(cand_full):
                            return cand_full
                        cand = os.path.join(entry.path, ".system_generated", "logs", "transcript.jsonl")
                        if os.path.exists(cand):
                            return cand
            except Exception:
                pass
        return None

    def _resume_conversation_session(self, conv_id: str, prompt: str, tab: Optional[SessionTab] = None) -> bool:
        target_tab = tab or self._active_tab
        if not target_tab:
            return False

        raw_id = (conv_id or "").strip()
        resolved_id = self.engine.resolve_conversation_id(raw_id)
        if not resolved_id or not self.engine.conversation_exists(resolved_id):
            TerminalRenderer.insert_text(
                target_tab.term_buffer,
                target_tab.term_view,
                f"✗ Conversation '{raw_id or '(empty)'}' not found.\n\n",
                "stderr",
            )
            if hasattr(self, "sidebar") and self.sidebar:
                self.sidebar.refresh_sessions()
            return False

        if target_tab.is_busy:
            target_tab = self._add_session_tab(label=f"Session {resolved_id[:6]}")

        conv_id = resolved_id
        target_tab.conversation_id = conv_id
        self.engine.active_conversation_id = conv_id

        # If the session belongs to a specific directory, switch to it
        for s in self.engine.get_saved_conversations(limit=100, filter_cwd=False):
            if s.get("id") == conv_id:
                if not prompt and s.get("prompt"):
                    prompt = s["prompt"]
                if s.get("cwd") and os.path.isdir(s["cwd"]):
                    if os.path.abspath(self.engine.cwd) != os.path.abspath(s["cwd"]):
                        self.engine.set_cwd(s["cwd"])
                        self.sidebar.update_runtime_state(self.engine.execution_mode, self.engine.model_name, self.engine.cwd)
                        if hasattr(self, "explorer") and self.explorer:
                            self.explorer.rescan(force=True)
                break

        if hasattr(self, "sidebar") and self.sidebar:
            self.sidebar.refresh_sessions()

        transcript_path = self._find_transcript_path(conv_id)
        if transcript_path:
            rendered = TerminalRenderer.render_transcript(
                buffer=target_tab.term_buffer,
                view=target_tab.term_view,
                transcript_path=transcript_path,
                conv_id=conv_id,
                prompt=prompt,
            )
            if not rendered:
                TerminalRenderer.insert_text(
                    target_tab.term_buffer,
                    target_tab.term_view,
                    f"[Resuming Session {conv_id[:8]} • '{prompt}']\n\n",
                    "system",
                )
        else:
            target_tab.term_buffer.set_text("")
            TerminalRenderer.insert_text(
                target_tab.term_buffer,
                target_tab.term_view,
                f"[Resuming Session {conv_id[:8]} • '{prompt}']\n\n(Transcript log file not found on disk)\n\n",
                "system",
            )

        # Always scroll to the very bottom to display latest prompt and latest result
        if getattr(target_tab, "term_view", None) is not None:
            target_tab.term_view._autoscroll = True
        target_tab.scroll_to_bottom()
        return True

    def _clear_terminal(self):
        tab = self._active_tab
        if tab and tab.term_buffer:
            tab.term_buffer.set_text("")

    def _reveal_code_area(self, tab: Optional[SessionTab] = None):
        """
        Ensures agent-written or edited code is visible in the File View code
        area: switches the session to split (Terminal | File View) when data is added
        inside a file while the code area is hidden.
        """
        target = tab or self._active_tab
        if not target:
            return
        if getattr(target, "view_mode", "terminal") == "split":
            if target.code_viewer:
                target.code_viewer.set_visible(True)
            if hasattr(self, "workspace_layout") and self.workspace_layout:
                self.workspace_layout.set_section_visible("code_viewer", True)
            self._sync_code_viewer_header()
            return
        wl = getattr(target, "workspace_layout", None) or getattr(self, "workspace_layout", None)
        if wl and wl.is_section_visible("code_viewer"):
            return  # already visible (e.g. PiP mode) — don't fight the user's view
        target.set_view_mode("split", user_initiated=False)
        if hasattr(self, "workspace_layout") and self.workspace_layout:
            self.workspace_layout.set_section_visible("code_viewer", True)
        if target.code_viewer:
            target.code_viewer.set_visible(True)
        self._sync_code_viewer_header()

    def _on_toggle_split_view(self):
        """Toggles between side-by-side split view and full terminal mode."""
        tab = self._active_tab
        if not tab:
            return
        if getattr(tab, "view_mode", "terminal") == "split":
            tab.set_view_mode("terminal", user_initiated=True)
            if hasattr(self, "workspace_layout") and self.workspace_layout:
                self.workspace_layout.set_section_visible("code_viewer", False)
        else:
            target_f = getattr(tab, "last_agent_file", None)
            if tab.code_viewer and not tab.code_viewer.current_file_path and target_f:
                tab.code_viewer.open_file(target_f)
            tab.set_view_mode("split", user_initiated=True)
            if hasattr(self, "workspace_layout") and self.workspace_layout:
                self.workspace_layout.set_section_visible("code_viewer", True)
            self._sync_code_viewer_header()

    def _on_toggle_stream_view(self):
        """Toggles between live streaming view (PiP floating stream) and full terminal mode."""
        tab = self._active_tab
        if not tab:
            return
        if getattr(tab, "view_mode", "terminal") == "pip":
            tab.set_view_mode("terminal", user_initiated=True)
            if hasattr(self, "workspace_layout") and self.workspace_layout:
                self.workspace_layout.set_section_visible("code_viewer", False)
                self.workspace_layout.set_section_visible("terminal", True)
        else:
            target_f = getattr(tab, "last_agent_file", None)
            if tab.code_viewer and not tab.code_viewer.current_file_path and target_f:
                tab.code_viewer.open_file(target_f)
            tab.set_view_mode("pip", user_initiated=True)
            if hasattr(self, "workspace_layout") and self.workspace_layout:
                self.workspace_layout.set_section_visible("code_viewer", True)
                self.workspace_layout.set_section_visible("terminal", False)
            self._sync_code_viewer_header()

    def _toggle_sidebar(self):
        new_state = not self.sidebar.get_visible()
        self.sidebar.set_visible(new_state)
        if hasattr(self, "brand_btn") and self.brand_btn:
            self.brand_btn.set_tooltip_text(
                "Collapse Assistant Sidebar (Ctrl+B)" if new_state else "Expand Assistant Sidebar (Ctrl+B)"
            )

    def _on_sidebar_toggled(self, btn: Any = None):
        self._toggle_sidebar()

    def _on_explorer_toggled(self, btn: Gtk.ToggleButton):
        active = btn.get_active()
        if hasattr(self, "workspace_layout") and self.workspace_layout:
            self.workspace_layout.set_section_visible("explorer", active)
        # The pane wrapper and the explorer widget have independent visibility:
        # both must be shown together or the section renders as an empty frame.
        self.explorer.set_visible(active)
        if active:
            self.explorer.rescan(force=True)

    def _on_explorer_file_selected(self, file_path: str):
        tab = self._active_tab
        if tab and tab.code_viewer:
            tab.code_viewer.open_file(file_path)
            tab.code_viewer.set_visible(True)
            if hasattr(self, "workspace_layout") and self.workspace_layout:
                self.workspace_layout.set_section_visible("code_viewer", True)

    def _on_explorer_navigate_dir(self, dir_path: str):
        self.engine.set_cwd(dir_path)
        self.sidebar.update_runtime_state(self.engine.execution_mode, self.engine.model_name, self.engine.cwd)
        TerminalRenderer.insert_text(self.term_buffer, self.term_view, f"Directory changed to: {self.engine.cwd}\n\n", "system")
        self.explorer.rescan(force=True)

    def _on_paned_position_changed(self, paned, _):
        pos = paned.get_position()
        if 80 <= pos <= 1800:
            self.engine.sidebar_width = pos

    # ---------------------------------------------------------------------------
    # Lightweight Background Pollers
    # ---------------------------------------------------------------------------
    def _start_metrics_poller(self):
        """Monitors system hardware gauges every 3.5s with zero thread leak."""
        def metrics_loop():
            while self._running:
                if HAS_PSUTIL:
                    try:
                        cpu = psutil.cpu_percent(interval=None)
                        ram = psutil.virtual_memory()
                        disk = psutil.disk_usage(self.engine.cwd if os.path.exists(self.engine.cwd) else "/")

                        cpu_text = f"{cpu:.1f}%"
                        cpu_fraction = max(0.0, min(1.0, cpu / 100.0))

                        ram_gb = ram.used / (1024**3)
                        ram_total_gb = ram.total / (1024**3)
                        ram_text = f"{ram_gb:.1f}/{ram_total_gb:.1f} GB"
                        ram_fraction = max(0.0, min(1.0, ram.percent / 100.0))

                        disk_free_gb = disk.free / (1024**3)
                        disk_text = f"{disk_free_gb:.1f} GB free"
                        disk_fraction = max(0.0, min(1.0, disk.percent / 100.0))

                        GLib.idle_add(
                            self.sidebar.update_metrics,
                            cpu_text,
                            cpu_fraction,
                            ram_text,
                            ram_fraction,
                            disk_text,
                            disk_fraction,
                        )
                    except Exception:
                        pass
                time.sleep(3.5)

        t = threading.Thread(target=metrics_loop, daemon=True, name="MetricsPoller")
        t.start()

    def _start_telegram_task_poller(self):
        """Polls task queue and checks for online pending tasks every 1800ms."""
        def poll():
            if not self._running:
                return GLib.SOURCE_REMOVE

            is_online = self.telegram.check_online()
            is_busy = (self._active_tab.is_busy if self._active_tab else False) or self._is_executing_task

            self.task_banner.refresh(is_online=is_online, is_busy=is_busy)

            if is_online and not is_busy and self.task_manager.get_pending_tasks():
                self._run_next_queued_task()

            return GLib.SOURCE_CONTINUE

        GLib.timeout_add(1500, poll)

    def _on_cwd_changed_external(self, new_dir: str):
        """Called when working directory is updated via remote command."""
        self.sidebar.update_runtime_state(self.engine.execution_mode, self.engine.model_name, self.engine.cwd)
        TerminalRenderer.insert_text(self.term_buffer, self.term_view, f"[DIR] Directory changed via Telegram: {new_dir}\n\n", "system")
        if hasattr(self, "explorer") and self.explorer:
            self.explorer.rescan(force=True)

    def _start_telegram_api_worker(self):
        """Polls Telegram Bot API in background and enqueues authorized messages."""
        if not self.telegram.is_configured():
            return

        def tg_loop():
            offset = self.telegram.get_last_offset()
            while self._running:
                try:
                    success, updates, next_offset = self.telegram.fetch_updates(offset, timeout=8)
                    if success and updates:
                        has_new = False
                        for u in updates:
                            msg = u.get("message", {})
                            text = msg.get("text", "").strip()
                            user = msg.get("from", {})
                            uid = user.get("id")
                            if text and self.telegram.is_authorized(uid):
                                sender = f"@{user.get('username')}" if user.get("username") else f"User {uid}"

                                # 1. Directory Change Commands
                                cd_match = re.match(r"^(?:/cd|cd)(?:\s+(.+))?$", text, re.IGNORECASE)
                                if cd_match:
                                    target_dir = (cd_match.group(1) or "").strip()
                                    if not target_dir or target_dir == "~":
                                        target_dir = os.path.expanduser("~")
                                    elif target_dir.startswith("~"):
                                        target_dir = os.path.expanduser(target_dir)
                                    else:
                                        target_dir = os.path.abspath(os.path.join(self.engine.cwd, target_dir))

                                    if os.path.isdir(target_dir):
                                        self.engine.set_cwd(target_dir)
                                        GLib.idle_add(self._on_cwd_changed_external, target_dir)
                                        reply = f"<b>Working directory changed to:</b>\n<code>{html.escape(target_dir)}</code>"
                                    else:
                                        reply = f"<b>Directory not found:</b>\n<code>{html.escape(target_dir)}</code>"

                                    try:
                                        self.telegram.send_message(reply)
                                    except Exception:
                                        pass

                                    self.task_manager.add_task(
                                        instruction=text,
                                        user_id=str(uid),
                                        sender=sender,
                                        cwd=self.engine.cwd,
                                        status="completed",
                                        result=reply,
                                    )
                                    has_new = True
                                    continue

                                # 2. Regular Instruction: Determine queue position and status
                                is_busy = (self._active_tab.is_busy if self._active_tab else False) or self._is_executing_task
                                pending_ahead = len(self.task_manager.get_pending_tasks())

                                self.task_manager.add_task(
                                    instruction=text,
                                    user_id=str(uid),
                                    sender=sender,
                                    cwd=self.engine.cwd,
                                    status="pending",
                                )
                                has_new = True

                                # Immediate feedback to Telegram user
                                home = os.path.expanduser("~")
                                short_d = "~" + self.engine.cwd[len(home):] if self.engine.cwd.startswith(home) else self.engine.cwd

                                if not is_busy and pending_ahead == 0:
                                    status_text = "<b>Status:</b> Executing now"
                                elif pending_ahead == 0:
                                    status_text = "<b>Status:</b> Waiting for next instruction (Queue #1)"
                                elif pending_ahead == 1:
                                    status_text = "<b>Status:</b> Waiting after next instruction (Queue #2)"
                                elif pending_ahead == 2:
                                    status_text = "<b>Status:</b> Waiting after two instructions (Queue #3)"
                                else:
                                    status_text = f"<b>Status:</b> Waiting after {pending_ahead} instructions (Queue #{pending_ahead + 1})"

                                reply_msg = (
                                    f"{status_text}\n"
                                    f"<b>Directory:</b> <code>{html.escape(short_d)}</code>\n"
                                    f"<b>Instruction:</b> <code>{html.escape(text[:300])}</code>"
                                )
                                try:
                                    self.telegram.send_message(reply_msg)
                                except Exception:
                                    pass

                        offset = next_offset
                        self.telegram.save_last_offset(offset)
                        if has_new:
                            is_busy = (self._active_tab.is_busy if self._active_tab else False) or self._is_executing_task
                            GLib.idle_add(lambda: self.task_banner.refresh(is_online=True, is_busy=is_busy))
                except Exception:
                    time.sleep(3)
                time.sleep(1)

        t = threading.Thread(target=tg_loop, daemon=True, name="TelegramApiPoller")
        t.start()

    def _on_window_close_request(self, _):
        """Clean shutdown handler."""
        self._running = False
        for tab in self.tabs:
            if tab.active_process:
                kill_process_safely(tab.active_process)
            tab.cleanup_timers()
        self.engine.save_state()
        settings_manager.save()
        return False


class SystemAssistantApp(Adw.Application):
    """Application wrapper with Adwaita styling initialization."""

    def __init__(self):
        super().__init__(
            application_id="io.github.antigravity.SystemChatAgent",
            flags=Gio.ApplicationFlags.NON_UNIQUE,
        )

    def do_startup(self):
        Adw.Application.do_startup(self)
        load_custom_css()
        SystemIconManager.init_theme()
        KoraIconManager.init_theme()

    def do_activate(self):
        win = self.props.active_window
        if not win:
            try:
                win = SystemAssistantWindow(application=self)
            except Exception as e:
                import traceback
                traceback.print_exc()
                self.quit()
                return
        win.present()

    def do_shutdown(self):
        Adw.Application.do_shutdown(self)


def main():
    app = SystemAssistantApp()
    return app.run(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
