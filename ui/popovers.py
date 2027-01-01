#!/usr/bin/env python3
"""
ui.popovers - Reusable Popovers for Mode Selection, Voice Gateway, and Multi-Accounts
====================================================================================
Modular Adwaita popovers with clean touch/click targets and instant state updates.
"""

from typing import Any, Callable, Dict, List, Optional, Tuple
import html
import os
import platform

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, Gtk, Pango

try:
    import psutil
    HAS_PSUTIL = True
except Exception:
    psutil = None
    HAS_PSUTIL = False

from core.config import AVAILABLE_MODES, SLASH_COMMANDS
from core.accounts import AntigravityAccountManager


def create_mode_popover(
    parent_btn: Gtk.Widget,
    current_mode: str,
    on_mode_selected: Callable[[str], None],
    on_command_selected: Callable[[str], None],
) -> Gtk.Popover:
    """Builds the Mode Selection and Slash Command popover."""
    pop = Gtk.Popover()
    pop.set_parent(parent_btn)
    pop.set_position(Gtk.PositionType.TOP)
    pop.set_has_arrow(True)

    scroll = Gtk.ScrolledWindow()
    scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    scroll.set_max_content_height(420)
    scroll.set_propagate_natural_height(True)

    root_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    root_box.set_margin_top(8)
    root_box.set_margin_bottom(8)
    root_box.set_margin_start(8)
    root_box.set_margin_end(8)
    root_box.set_size_request(310, -1)

    # Header
    hdr_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    hdr_lbl = Gtk.Label(label="Execution Mode & Tools")
    hdr_lbl.add_css_class("heading")
    hdr_lbl.set_halign(Gtk.Align.START)
    hdr_box.append(hdr_lbl)
    root_box.append(hdr_box)

    # 1. Execution Modes Group
    modes_group = Adw.PreferencesGroup()
    modes_group.set_title("Agent Runtimes")

    for mode_id, info in AVAILABLE_MODES.items():
        row = Adw.ActionRow()
        row.set_title(html.escape(info.get("name", mode_id)))
        row.set_subtitle(html.escape(info.get("desc", "")))
        row.set_activatable(True)

        ico_img = Gtk.Image.new_from_icon_name(info.get("icon", "system-run-symbolic"))
        ico_img.set_pixel_size(16)
        row.add_prefix(ico_img)

        if mode_id == current_mode:
            check = Gtk.Image.new_from_icon_name("emblem-ok-symbolic")
            check.add_css_class("accent")
            row.add_suffix(check)

        def make_select_mode(mid=mode_id):
            def handler(_):
                pop.popdown()
                on_mode_selected(mid)
            return handler

        row.connect("activated", make_select_mode())
        modes_group.add(row)

    root_box.append(modes_group)

    # 2. Quick Slash Commands Group
    cmd_group = Adw.PreferencesGroup()
    cmd_group.set_title("Slash Commands")

    for cmd_info in SLASH_COMMANDS[:7]:
        c_row = Adw.ActionRow()
        c_row.set_title(html.escape(cmd_info.get("cmd", "")))
        c_row.set_subtitle(html.escape(cmd_info.get("desc", "")))
        c_row.set_activatable(True)

        badge_val = cmd_info.get("badge")
        if badge_val:
            c_prefix = Gtk.Label(label=badge_val)
        else:
            icon_name = cmd_info.get("icon", "system-run-symbolic")
            c_prefix = Gtk.Image.new_from_icon_name(icon_name)
        c_row.add_prefix(c_prefix)

        def make_select_cmd(cmd_text=cmd_info.get("cmd", "")):
            def handler(_):
                pop.popdown()
                on_command_selected(cmd_text)
            return handler

        c_row.connect("activated", make_select_cmd())
        cmd_group.add(c_row)

    root_box.append(cmd_group)
    scroll.set_child(root_box)
    pop.set_child(scroll)
    return pop


def create_voice_popover(
    parent_btn: Gtk.Widget,
    is_running: bool,
    voice_url: str,
    on_action_clicked: Callable[[], None],
    on_open_clicked: Callable[[], None],
) -> Gtk.Popover:
    """Builds the Voice Call Server Gateway status and control popover."""
    pop = Gtk.Popover()
    pop.set_parent(parent_btn)
    pop.set_position(Gtk.PositionType.BOTTOM)
    pop.set_has_arrow(True)

    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
    box.set_margin_top(12)
    box.set_margin_bottom(12)
    box.set_margin_start(12)
    box.set_margin_end(12)
    box.set_size_request(280, -1)

    title_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    title_ico = Gtk.Image.new_from_icon_name("audio-input-microphone-symbolic")
    title_ico.set_pixel_size(18)
    title_lbl = Gtk.Label(label="Live Voice Gateway")
    title_lbl.add_css_class("heading")
    title_box.append(title_ico)
    title_box.append(title_lbl)
    box.append(title_box)

    status_str = "Online" if is_running else "Stopped"
    status_row = Adw.ActionRow()
    status_row.set_title("Service Status")
    status_row.set_subtitle(status_str)
    status_ico = Gtk.Image.new_from_icon_name("network-transmit-receive-symbolic" if is_running else "network-offline-symbolic")
    status_row.add_prefix(status_ico)
    box.append(status_row)

    if is_running and voice_url:
        url_row = Adw.ActionRow()
        url_row.set_title("Call URL")
        short_url = voice_url if len(voice_url) <= 32 else voice_url[:30] + "..."
        url_row.set_subtitle(short_url)
        url_ico = Gtk.Image.new_from_icon_name("web-browser-symbolic")
        url_row.add_prefix(url_ico)
        box.append(url_row)

    btn_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    btn_box.set_homogeneous(True)

    toggle_btn = Gtk.Button(label="Stop Service" if is_running else "Start Service")
    toggle_btn.set_icon_name("media-playback-stop-symbolic" if is_running else "media-playback-start-symbolic")
    if is_running:
        toggle_btn.add_css_class("destructive-action")
    else:
        toggle_btn.add_css_class("suggested-action")

    def handle_toggle(_):
        pop.popdown()
        on_action_clicked()

    toggle_btn.connect("clicked", handle_toggle)
    btn_box.append(toggle_btn)

    if is_running and voice_url:
        open_btn = Gtk.Button(label="Open Web UI")
        open_btn.set_icon_name("web-browser-symbolic")
        open_btn.add_css_class("accent")

        def handle_open(_):
            pop.popdown()
            on_open_clicked()

        open_btn.connect("clicked", handle_open)
        btn_box.append(open_btn)

    box.append(btn_box)
    pop.set_child(box)
    return pop


def create_account_popover(
    parent_btn: Gtk.Widget,
    account_mgr: AntigravityAccountManager,
    on_switch_account: Callable[[str], None],
    on_manage_accounts: Callable[[], None],
    on_login: Optional[Callable[[], None]] = None,
    on_connect_api: Optional[Callable[[], None]] = None,
    on_fetch_limits: Optional[Callable[[], None]] = None,
) -> Gtk.Popover:
    """Builds the Account, Login & Live Quota switcher popover."""
    pop = Gtk.Popover()
    pop.set_parent(parent_btn)
    pop.set_position(Gtk.PositionType.BOTTOM)
    pop.set_has_arrow(True)

    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    box.set_margin_top(10)
    box.set_margin_bottom(10)
    box.set_margin_start(10)
    box.set_margin_end(10)
    box.set_size_request(350, -1)

    title_lbl = Gtk.Label(label="Accounts, Login & Model Limits")
    title_lbl.add_css_class("heading")
    title_lbl.set_halign(Gtk.Align.START)
    title_lbl.set_max_width_chars(38)
    title_lbl.set_ellipsize(Pango.EllipsizeMode.END)
    box.append(title_lbl)

    accounts = account_mgr.get_accounts() if account_mgr else []
    active_email = ""
    if account_mgr:
        if hasattr(account_mgr, "get_active_email"):
            active_email = account_mgr.get_active_email()
        elif hasattr(account_mgr, "get_active_account_email"):
            active_email = account_mgr.get_active_account_email()

    # Show cached live limit summary ONLY if it belongs to the active account
    try:
        from core.model_limits import model_limit_fetcher
        agy_cache = getattr(model_limit_fetcher, "_agy_cache", {}) or {}
        cache_email = str(agy_cache.get("email") or "").strip().lower()
        act_lower = (active_email or "").strip().lower()
        if act_lower and cache_email != act_lower:
            agy_cache = model_limit_fetcher.get_account_limits(active_email) or {}
        summary = model_limit_fetcher.summarize_agy_data(agy_cache)
        if summary:
            q_lbl = Gtk.Label(label=f"Quota · {summary}")
            q_lbl.add_css_class("dim-label")
            q_lbl.set_halign(Gtk.Align.START)
            q_lbl.set_xalign(0.0)
            q_lbl.set_wrap(True)
            q_lbl.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
            q_lbl.set_max_width_chars(44)
            box.append(q_lbl)
        elif agy_cache.get("status") == "pending" and active_email:
            q_lbl = Gtk.Label(label=f"Quota · Fetching live limits for {active_email}...")
            q_lbl.add_css_class("dim-label")
            q_lbl.set_halign(Gtk.Align.START)
            q_lbl.set_xalign(0.0)
            q_lbl.set_wrap(True)
            q_lbl.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
            q_lbl.set_max_width_chars(44)
            box.append(q_lbl)
    except Exception:
        pass

    group_scroll = Gtk.ScrolledWindow()
    group_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    group_scroll.set_propagate_natural_width(False)
    group_scroll.set_propagate_natural_height(True)
    group_scroll.set_max_content_height(320)
    group_scroll.set_size_request(340, -1)

    group = Adw.PreferencesGroup()
    if accounts:
        for acc in accounts:
            email = acc.get("email", "")
            row = Adw.ActionRow()
            row.set_title(html.escape(email))
            if hasattr(row, "set_title_lines"):
                row.set_title_lines(1)
            lim_summary = ""
            models_summary = ""
            try:
                from core.model_limits import model_limit_fetcher
                lim_summary = model_limit_fetcher.summarize_agy_data(
                    model_limit_fetcher.get_account_limits(email)
                )
                acct_models = model_limit_fetcher.get_account_models(email)
                if acct_models:
                    m_names = ", ".join(m.get("name") or m.get("id", "") for m in acct_models)
                    models_summary = f"{len(acct_models)} models: {m_names}"
            except Exception:
                lim_summary = ""
                models_summary = ""
            base_sub = acc.get("tier", "Signed in") if email == active_email else "Standby account"
            sub_parts = [base_sub]
            if lim_summary:
                sub_parts.append(lim_summary)
            if models_summary:
                sub_parts.append(models_summary)
            if hasattr(row, "set_subtitle_lines"):
                row.set_subtitle_lines(3)
            row.set_subtitle(html.escape(" • ".join(sub_parts)))
            row.set_activatable(True)

            if email == active_email:
                check = Gtk.Image.new_from_icon_name("emblem-ok-symbolic")
                check.add_css_class("accent")
                row.add_suffix(check)

            def make_switch(target_email=email):
                def handler(_):
                    pop.popdown()
                    on_switch_account(target_email)
                return handler

            row.connect("activated", make_switch())
            group.add(row)
    else:
        empty_row = Adw.ActionRow()
        empty_row.set_title("Not signed in")
        empty_row.set_subtitle("Sign in with Google or connect any AI API key")
        group.add(empty_row)

    group_scroll.set_child(group)
    box.append(group_scroll)

    if on_login:
        login_btn = Gtk.Button(label="Sign in with Google (agy login)")
        login_btn.set_icon_name("avatar-default-symbolic")
        login_btn.add_css_class("suggested-action")

        def handle_login(_):
            pop.popdown()
            on_login()

        login_btn.connect("clicked", handle_login)
        box.append(login_btn)

    if on_connect_api:
        api_btn = Gtk.Button(label="Connect Any AI API Key...")
        api_btn.set_icon_name("network-server-symbolic")
        api_btn.add_css_class("flat")

        def handle_api(_):
            pop.popdown()
            on_connect_api()

        api_btn.connect("clicked", handle_api)
        box.append(api_btn)

    if on_fetch_limits:
        lim_btn = Gtk.Button(label="↻ Fetch Live Model Limits")
        lim_btn.add_css_class("flat")

        def handle_limits(_):
            pop.popdown()
            on_fetch_limits()

        lim_btn.connect("clicked", handle_limits)
        box.append(lim_btn)

    manage_btn = Gtk.Button(label="Manage Accounts...")
    manage_btn.set_icon_name("emblem-system-symbolic")
    manage_btn.add_css_class("flat")

    def handle_manage(_):
        pop.popdown()
        on_manage_accounts()

    manage_btn.connect("clicked", handle_manage)
    box.append(manage_btn)

    pop.set_child(box)
    return pop


_CPU_MODEL_CACHE: Optional[str] = None
_PROC_CACHE: Dict[int, Any] = {}


def _get_cpu_model_name() -> str:
    """Returns a concise human-readable CPU model string."""
    global _CPU_MODEL_CACHE
    if _CPU_MODEL_CACHE is not None:
        return _CPU_MODEL_CACHE
    name = ""
    try:
        with open("/proc/cpuinfo", "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                if line.lower().startswith("model name"):
                    name = line.split(":", 1)[1].strip()
                    break
    except Exception:
        pass
    if not name:
        name = platform.processor() or platform.machine() or "Processor"
    for junk in ("(R)", "(TM)", "(tm)", "CPU "):
        name = name.replace(junk, "")
    _CPU_MODEL_CACHE = " ".join(name.split())
    return _CPU_MODEL_CACHE


def _fmt_gb(num_bytes: int) -> str:
    return f"{max(0, num_bytes) / (1024 ** 3):.1f} GB"


def _fmt_proc_mem(rss_bytes: int) -> str:
    mb = max(0, rss_bytes) / (1024 ** 2)
    if mb >= 1024.0:
        return f"{mb / 1024.0:.2f} GB"
    return f"{mb:.0f} MB"


def _gauge_color(fraction: float) -> Tuple[float, float, float, float]:
    """Matches MiniMeterBar threshold colors (neutral -> amber >= 75% -> coral >= 90%)."""
    if fraction >= 0.90:
        return (0.98, 0.45, 0.50, 0.96)
    if fraction >= 0.75:
        return (0.90, 0.73, 0.40, 0.96)
    return (0.93, 0.93, 0.96, 0.94)


def collect_hardware_details(cwd: Optional[str] = None) -> Dict[str, Any]:
    """Collects non-blocking live CPU, RAM, and SSD/partition telemetry."""
    target_cwd = os.path.abspath(cwd or os.getcwd())
    if not os.path.exists(target_cwd):
        target_cwd = "/"

    cpu_data: Dict[str, Any] = {
        "model": _get_cpu_model_name(),
        "percent": 0.0,
        "per_core": [],
        "phys_cores": os.cpu_count() or 1,
        "logical_cores": os.cpu_count() or 1,
        "freq_cur_ghz": None,
        "freq_max_ghz": None,
        "load_avg": (0.0, 0.0, 0.0),
        "temp_c": None,
        "proc_count": 0,
        "top_procs": [],
    }
    ram_data: Dict[str, Any] = {
        "percent": 0.0,
        "total_bytes": 0,
        "used_bytes": 0,
        "available_bytes": 0,
        "cached_bytes": 0,
        "free_bytes": 0,
        "swap_total_bytes": 0,
        "swap_used_bytes": 0,
        "swap_pct": 0.0,
        "top_procs": [],
    }
    ssd_data: Dict[str, Any] = {
        "cwd": target_cwd,
        "active_mount": {
            "device": "/",
            "mountpoint": "/",
            "fstype": "fs",
            "total_bytes": 0,
            "used_bytes": 0,
            "free_bytes": 0,
            "percent": 0.0,
        },
        "volumes": [],
    }

    try:
        cpu_data["load_avg"] = os.getloadavg()
    except Exception:
        pass

    if not HAS_PSUTIL:
        try:
            st = os.statvfs(target_cwd)
            total = st.f_frsize * st.f_blocks
            free = st.f_frsize * st.f_bavail
            used = max(0, total - st.f_frsize * st.f_bfree)
            pct = (used / total * 100.0) if total > 0 else 0.0
            ssd_data["active_mount"].update(
                {"total_bytes": total, "used_bytes": used, "free_bytes": free, "percent": pct}
            )
        except Exception:
            pass
        return {"cpu": cpu_data, "ram": ram_data, "ssd": ssd_data}

    # --- CPU ---
    try:
        cpu_data["percent"] = float(psutil.cpu_percent(interval=None))
        cpu_data["per_core"] = [float(v) for v in psutil.cpu_percent(interval=None, percpu=True)]
        cpu_data["phys_cores"] = psutil.cpu_count(logical=False) or cpu_data["phys_cores"]
        cpu_data["logical_cores"] = psutil.cpu_count(logical=True) or cpu_data["logical_cores"]
        freq = psutil.cpu_freq()
        if freq:
            if getattr(freq, "current", 0):
                cpu_data["freq_cur_ghz"] = freq.current / 1000.0
            if getattr(freq, "max", 0):
                cpu_data["freq_max_ghz"] = freq.max / 1000.0
    except Exception:
        pass

    try:
        if hasattr(psutil, "sensors_temperatures"):
            temps = psutil.sensors_temperatures() or {}
            for key in ("coretemp", "k10temp", "zenpower", "cpu_thermal", "acpitz"):
                entries = temps.get(key)
                if entries:
                    pkg = next((e for e in entries if "package" in (e.label or "").lower() or "tctl" in (e.label or "").lower()), entries[0])
                    if pkg and pkg.current and pkg.current > 0:
                        cpu_data["temp_c"] = float(pkg.current)
                        break
            if cpu_data["temp_c"] is None:
                for entries in temps.values():
                    if entries and entries[0].current and entries[0].current > 0:
                        cpu_data["temp_c"] = float(entries[0].current)
                        break
    except Exception:
        pass

    # --- Processes (Top CPU & Top RAM via persistent Process cache) ---
    try:
        live_pids = set(psutil.pids())
        cpu_data["proc_count"] = len(live_pids)
        for dead in [pid for pid in _PROC_CACHE if pid not in live_pids]:
            _PROC_CACHE.pop(dead, None)

        proc_cpu_list: List[Dict[str, Any]] = []
        proc_ram_list: List[Dict[str, Any]] = []
        for pid in live_pids:
            try:
                p = _PROC_CACHE.get(pid)
                if p is None:
                    p = psutil.Process(pid)
                    _PROC_CACHE[pid] = p
                    p.cpu_percent(interval=None)
                with p.oneshot():
                    pname = p.name()
                    cpct = float(p.cpu_percent(interval=None))
                    rss = int(p.memory_info().rss)
                    mpct = float(p.memory_percent())
                proc_cpu_list.append({"name": pname, "pid": pid, "cpu_pct": cpct})
                proc_ram_list.append({"name": pname, "pid": pid, "rss_bytes": rss, "mem_pct": mpct})
            except Exception:
                _PROC_CACHE.pop(pid, None)
                continue

        proc_cpu_list.sort(key=lambda item: item["cpu_pct"], reverse=True)
        proc_ram_list.sort(key=lambda item: item["rss_bytes"], reverse=True)
        cpu_data["top_procs"] = proc_cpu_list[:3]
        ram_data["top_procs"] = proc_ram_list[:3]
    except Exception:
        pass

    # --- RAM ---
    try:
        vm = psutil.virtual_memory()
        cached = int(getattr(vm, "cached", 0)) + int(getattr(vm, "buffers", 0))
        ram_data.update({
            "percent": float(vm.percent),
            "total_bytes": int(vm.total),
            "used_bytes": int(vm.used),
            "available_bytes": int(vm.available),
            "cached_bytes": cached,
            "free_bytes": int(vm.free),
        })
        swap = psutil.swap_memory()
        ram_data.update({
            "swap_total_bytes": int(swap.total),
            "swap_used_bytes": int(swap.used),
            "swap_pct": float(swap.percent),
        })
    except Exception:
        pass

    # --- SSD / Storage ---
    try:
        ignore_fs = {"squashfs", "tmpfs", "devtmpfs", "overlay", "autofs", "ramfs", "proc", "sysfs"}
        parts = psutil.disk_partitions(all=False)
        volumes: List[Dict[str, Any]] = []
        seen_keys = set()
        best_match: Optional[Dict[str, Any]] = None
        best_len = -1

        for part in parts:
            fs = (part.fstype or "").lower()
            mp = part.mountpoint or ""
            dev = part.device or ""
            if fs in ignore_fs or "/snap/" in mp or dev.startswith("/dev/loop"):
                continue
            try:
                usage = psutil.disk_usage(mp)
            except Exception:
                continue
            vol = {
                "device": dev,
                "mountpoint": mp,
                "fstype": part.fstype or "fs",
                "total_bytes": int(usage.total),
                "used_bytes": int(usage.used),
                "free_bytes": int(usage.free),
                "percent": float(usage.percent),
            }
            if target_cwd == mp or target_cwd.startswith(mp.rstrip("/") + "/") or mp == "/":
                if len(mp) > best_len:
                    best_len = len(mp)
                    best_match = vol
            key = (dev, mp)
            if key not in seen_keys and usage.total > 0:
                seen_keys.add(key)
                volumes.append(vol)

        if best_match is None:
            usage = psutil.disk_usage(target_cwd)
            best_match = {
                "device": "disk",
                "mountpoint": "/",
                "fstype": "fs",
                "total_bytes": int(usage.total),
                "used_bytes": int(usage.used),
                "free_bytes": int(usage.free),
                "percent": float(usage.percent),
            }
        ssd_data["active_mount"] = best_match
        ssd_data["volumes"] = volumes[:4] if volumes else [best_match]
    except Exception:
        pass

    return {"cpu": cpu_data, "ram": ram_data, "ssd": ssd_data}


def create_hardware_popover(
    parent_widget: Gtk.Widget,
    initial_section: str = "cpu",
    cwd: Optional[str] = None,
    on_section_changed: Optional[Callable[[str], None]] = None,
    on_closed_cb: Optional[Callable[[], None]] = None,
) -> Gtk.Popover:
    """Builds a live, detailed Hardware Inspector popover for CPU, RAM, and SSD."""
    from ui.sidebar import CircularProgressGauge, MiniMeterBar

    pop = Gtk.Popover()
    pop.set_parent(parent_widget)
    pop.set_position(Gtk.PositionType.TOP)
    pop.set_has_arrow(True)
    pop.set_autohide(True)
    pop.add_css_class("hw-detail-popover")

    root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
    root.add_css_class("hw-pop-root")
    root.set_size_request(340, -1)

    # --- Header: Icon + Title/Subtitle + Segmented CPU|RAM|SSD Switcher ---
    hdr_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)

    icon_wrap = Gtk.Box()
    icon_wrap.add_css_class("hw-pop-hdr-icon-box")
    icon_wrap.set_halign(Gtk.Align.CENTER)
    icon_wrap.set_valign(Gtk.Align.CENTER)
    icon_wrap.set_size_request(32, 32)
    hdr_icon = Gtk.Image.new_from_icon_name("cpu-symbolic")
    hdr_icon.set_pixel_size(16)
    hdr_icon.set_halign(Gtk.Align.CENTER)
    hdr_icon.set_valign(Gtk.Align.CENTER)
    hdr_icon.set_hexpand(True)
    hdr_icon.set_vexpand(True)
    hdr_icon.add_css_class("hw-pop-hdr-icon")
    icon_wrap.append(hdr_icon)
    hdr_row.append(icon_wrap)

    title_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
    title_col.set_valign(Gtk.Align.CENTER)
    title_col.set_hexpand(True)
    hdr_title = Gtk.Label(label="Processor")
    hdr_title.add_css_class("hw-pop-title")
    hdr_title.set_halign(Gtk.Align.START)
    hdr_sub = Gtk.Label(label="")
    hdr_sub.add_css_class("hw-pop-sub")
    hdr_sub.set_halign(Gtk.Align.START)
    hdr_sub.set_ellipsize(Pango.EllipsizeMode.END)
    hdr_sub.set_max_width_chars(24)
    title_col.append(hdr_title)
    title_col.append(hdr_sub)
    hdr_row.append(title_col)

    seg_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
    seg_box.add_css_class("hw-pop-seg")
    seg_box.set_valign(Gtk.Align.CENTER)
    seg_btns: Dict[str, Gtk.Button] = {}
    for sec_id, sec_lbl in (("cpu", "CPU"), ("ram", "RAM"), ("ssd", "SSD")):
        sb = Gtk.Button(label=sec_lbl)
        sb.add_css_class("flat")
        sb.add_css_class("hw-pop-seg-btn")
        try:
            sb.set_cursor(Gdk.Cursor.new_from_name("pointer", None))
        except Exception:
            pass
        seg_box.append(sb)
        seg_btns[sec_id] = sb
    hdr_row.append(seg_box)
    root.append(hdr_row)

    # --- Shared Card / Row Builders ---
    def _make_hero():
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        box.add_css_class("hw-pop-hero")
        gauge = CircularProgressGauge(size=58, line_width=4.4)
        box.append(gauge)
        info_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        info_col.set_valign(Gtk.Align.CENTER)
        info_col.set_hexpand(True)
        val_lbl = Gtk.Label(label="0.0%")
        val_lbl.add_css_class("hw-pop-hero-val")
        val_lbl.set_halign(Gtk.Align.START)
        meta1 = Gtk.Label(label="")
        meta1.add_css_class("hw-pop-hero-meta")
        meta1.set_halign(Gtk.Align.START)
        meta1.set_ellipsize(Pango.EllipsizeMode.END)
        meta2 = Gtk.Label(label="")
        meta2.add_css_class("hw-pop-hero-meta")
        meta2.set_halign(Gtk.Align.START)
        meta2.set_ellipsize(Pango.EllipsizeMode.END)
        info_col.append(val_lbl)
        info_col.append(meta1)
        info_col.append(meta2)
        box.append(info_col)
        return box, gauge, val_lbl, meta1, meta2

    def _make_card(title_text: str, right_lbl: Optional[Gtk.Label] = None):
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        card.add_css_class("hw-pop-card")
        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        t_lbl = Gtk.Label(label=title_text)
        t_lbl.add_css_class("hw-pop-section-lbl")
        t_lbl.set_halign(Gtk.Align.START)
        t_lbl.set_hexpand(True)
        top.append(t_lbl)
        if right_lbl is not None:
            right_lbl.add_css_class("hw-pop-section-meta")
            right_lbl.set_halign(Gtk.Align.END)
            top.append(right_lbl)
        card.append(top)
        return card

    def _make_meter_row(label_text: str):
        row = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        l_lbl = Gtk.Label(label=label_text)
        l_lbl.add_css_class("hw-pop-row-lbl")
        l_lbl.set_halign(Gtk.Align.START)
        l_lbl.set_hexpand(True)
        v_lbl = Gtk.Label(label="0.0 GB")
        v_lbl.add_css_class("hw-pop-row-val")
        v_lbl.set_halign(Gtk.Align.END)
        top.append(l_lbl)
        top.append(v_lbl)
        bar = MiniMeterBar(fraction=0.0)
        row.append(top)
        row.append(bar)
        return row, v_lbl, bar

    def _make_proc_rows(container: Gtk.Box, count: int = 3):
        rows = []
        for _ in range(count):
            r = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            name_lbl = Gtk.Label(label="—")
            name_lbl.add_css_class("hw-pop-proc-name")
            name_lbl.set_halign(Gtk.Align.START)
            name_lbl.set_hexpand(True)
            name_lbl.set_ellipsize(Pango.EllipsizeMode.END)
            name_lbl.set_max_width_chars(20)
            pid_lbl = Gtk.Label(label="")
            pid_lbl.add_css_class("hw-pop-proc-pid")
            val_lbl = Gtk.Label(label="")
            val_lbl.add_css_class("hw-pop-proc-val")
            val_lbl.set_halign(Gtk.Align.END)
            r.append(name_lbl)
            r.append(pid_lbl)
            r.append(val_lbl)
            container.append(r)
            rows.append((name_lbl, pid_lbl, val_lbl))
        return rows

    def _make_kv_row(container: Gtk.Box, key: str):
        r = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        k_lbl = Gtk.Label(label=key)
        k_lbl.add_css_class("hw-pop-kv-key")
        k_lbl.set_halign(Gtk.Align.START)
        v_lbl = Gtk.Label(label="—")
        v_lbl.add_css_class("hw-pop-kv-val")
        v_lbl.set_halign(Gtk.Align.END)
        v_lbl.set_hexpand(True)
        v_lbl.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        v_lbl.set_max_width_chars(28)
        r.append(k_lbl)
        r.append(v_lbl)
        container.append(r)
        return v_lbl

    # --- Stack Pages ---
    stack = Gtk.Stack()
    stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
    stack.set_transition_duration(140)
    stack.set_vhomogeneous(False)

    # 1. CPU Page
    cpu_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    cpu_hero, cpu_gauge, cpu_hero_val, cpu_meta1, cpu_meta2 = _make_hero()
    cpu_page.append(cpu_hero)

    cpu_freq_lbl = Gtk.Label(label="")
    cores_card = _make_card("PER-CORE LOAD", cpu_freq_lbl)
    cores_grid = Gtk.Grid(column_spacing=10, row_spacing=6, column_homogeneous=True)
    cores_card.append(cores_grid)
    core_widgets: List[Tuple[Gtk.Label, MiniMeterBar]] = []
    cpu_page.append(cores_card)

    chips_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6, homogeneous=True)
    chip_vals: Dict[str, Gtk.Label] = {}
    for cid, clbl in (("load", "LOAD AVG"), ("temp", "TEMP"), ("procs", "TASKS")):
        chip = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        chip.add_css_class("hw-pop-chip")
        k = Gtk.Label(label=clbl)
        k.add_css_class("hw-pop-chip-lbl")
        k.set_halign(Gtk.Align.START)
        v = Gtk.Label(label="—")
        v.add_css_class("hw-pop-chip-val")
        v.set_halign(Gtk.Align.START)
        v.set_ellipsize(Pango.EllipsizeMode.END)
        chip.append(k)
        chip.append(v)
        chips_row.append(chip)
        chip_vals[cid] = v
    cpu_page.append(chips_row)

    cpu_procs_card = _make_card("TOP PROCESSES (CPU)")
    cpu_proc_rows = _make_proc_rows(cpu_procs_card, 3)
    cpu_page.append(cpu_procs_card)
    stack.add_named(cpu_page, "cpu")

    # 2. RAM Page
    ram_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    ram_hero, ram_gauge, ram_hero_val, ram_meta1, ram_meta2 = _make_hero()
    ram_page.append(ram_hero)

    ram_card = _make_card("MEMORY BREAKDOWN")
    r_used_row, r_used_val, r_used_bar = _make_meter_row("Active Used")
    r_cache_row, r_cache_val, r_cache_bar = _make_meter_row("Cached & Buffers")
    r_avail_row, r_avail_val, r_avail_bar = _make_meter_row("Available")
    r_swap_row, r_swap_val, r_swap_bar = _make_meter_row("Swap")
    for r in (r_used_row, r_cache_row, r_avail_row, r_swap_row):
        ram_card.append(r)
    ram_page.append(ram_card)

    ram_procs_card = _make_card("TOP PROCESSES (MEMORY)")
    ram_proc_rows = _make_proc_rows(ram_procs_card, 3)
    ram_page.append(ram_procs_card)
    stack.add_named(ram_page, "ram")

    # 3. SSD Page
    ssd_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    ssd_hero, ssd_gauge, ssd_hero_val, ssd_meta1, ssd_meta2 = _make_hero()
    ssd_page.append(ssd_hero)

    ws_card = _make_card("WORKSPACE PARTITION")
    kv_path = _make_kv_row(ws_card, "Workspace")
    kv_mount = _make_kv_row(ws_card, "Mount")
    kv_fs = _make_kv_row(ws_card, "Filesystem")
    kv_dev = _make_kv_row(ws_card, "Device")
    ssd_page.append(ws_card)

    vols_card = _make_card("MOUNTED VOLUMES")
    vols_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    vols_card.append(vols_box)
    ssd_page.append(vols_card)
    stack.add_named(ssd_page, "ssd")

    stack_scroll = Gtk.ScrolledWindow()
    stack_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    stack_scroll.set_max_content_height(420)
    stack_scroll.set_propagate_natural_height(True)
    stack_scroll.set_child(stack)
    root.append(stack_scroll)

    # --- Footer: Live Indicator + Refresh ---
    footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    live_dot = Gtk.Label(label="●")
    live_dot.add_css_class("hw-pop-live-dot")
    live_lbl = Gtk.Label(label="Live telemetry · 1s refresh")
    live_lbl.add_css_class("hw-pop-live-lbl")
    live_lbl.set_halign(Gtk.Align.START)
    live_lbl.set_hexpand(True)

    ref_btn = Gtk.Button(tooltip_text="Refresh hardware telemetry now")
    ref_btn.set_icon_name("view-refresh-symbolic")
    ref_btn.add_css_class("flat")
    ref_btn.add_css_class("hw-pop-refresh-btn")
    try:
        ref_btn.set_cursor(Gdk.Cursor.new_from_name("pointer", None))
    except Exception:
        pass
    footer.append(live_dot)
    footer.append(live_lbl)
    footer.append(ref_btn)
    root.append(footer)

    pop.set_child(root)

    # --- State & Refresh Logic ---
    state = {
        "section": initial_section if initial_section in ("cpu", "ram", "ssd") else "cpu",
        "latest": None,
        "warm_timer": None,
        "live_timer": None,
        "closed": False,
    }

    def _sync_header(data: Optional[Dict[str, Any]] = None) -> None:
        sec = state["section"]
        for k, btn in seg_btns.items():
            if k == sec:
                btn.add_css_class("hw-pop-seg-btn-active")
            else:
                btn.remove_css_class("hw-pop-seg-btn-active")

        if sec == "cpu":
            hdr_icon.set_from_icon_name("cpu-symbolic")
            hdr_title.set_text("Processor")
            model = (data or {}).get("cpu", {}).get("model") or _get_cpu_model_name()
            hdr_sub.set_text(model)
        elif sec == "ram":
            hdr_icon.set_from_icon_name("memory-symbolic")
            hdr_title.set_text("Memory")
            tot = (data or {}).get("ram", {}).get("total_bytes", 0)
            hdr_sub.set_text(f"{_fmt_gb(tot)} Physical RAM" if tot else "System Memory")
        else:
            hdr_icon.set_from_icon_name("drive-harddisk-solidstate-symbolic")
            hdr_title.set_text("Storage")
            am = (data or {}).get("ssd", {}).get("active_mount", {})
            dev = am.get("device") or "disk"
            fs = am.get("fstype") or "fs"
            hdr_sub.set_text(f"{dev} · {fs}")

    def _ensure_core_widgets(core_count: int) -> None:
        shown = min(max(core_count, 1), 16)
        if len(core_widgets) == shown:
            return
        while child := cores_grid.get_first_child():
            cores_grid.remove(child)
        core_widgets.clear()
        for idx in range(shown):
            cell = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
            c_lbl = Gtk.Label(label=f"C{idx}")
            c_lbl.add_css_class("hw-pop-core-lbl")
            c_lbl.set_halign(Gtk.Align.START)
            c_lbl.set_hexpand(True)
            v_lbl = Gtk.Label(label="0%")
            v_lbl.add_css_class("hw-pop-core-val")
            v_lbl.set_halign(Gtk.Align.END)
            top.append(c_lbl)
            top.append(v_lbl)
            bar = MiniMeterBar(fraction=0.0)
            cell.append(top)
            cell.append(bar)
            cores_grid.attach(cell, idx % 2, idx // 2, 1, 1)
            core_widgets.append((v_lbl, bar))

    def refresh_data() -> None:
        data = collect_hardware_details(cwd=cwd)
        state["latest"] = data
        _sync_header(data)

        # CPU
        c = data["cpu"]
        c_frac = max(0.0, min(1.0, c["percent"] / 100.0))
        cpu_gauge.color_rgba = _gauge_color(c_frac)
        cpu_gauge.set_fraction(c_frac, f"{c['percent']:.0f}%")
        cpu_hero_val.set_text(f"{c['percent']:.1f}%")
        freq_s = f"{c['freq_cur_ghz']:.2f} GHz" if c["freq_cur_ghz"] else "N/A"
        cpu_meta1.set_text(f"{c['phys_cores']} Cores · {c['logical_cores']} Threads · {freq_s}")
        temp_s = f"{c['temp_c']:.0f}°C" if c["temp_c"] is not None else "N/A"
        cpu_meta2.set_text(f"Load {c['load_avg'][0]:.2f} · Temp {temp_s} · {c['proc_count']} tasks")
        if c["freq_cur_ghz"] and c["freq_max_ghz"]:
            cpu_freq_lbl.set_text(f"{c['freq_cur_ghz']:.2f} / {c['freq_max_ghz']:.2f} GHz")
        elif c["freq_cur_ghz"]:
            cpu_freq_lbl.set_text(f"{c['freq_cur_ghz']:.2f} GHz")
        else:
            cpu_freq_lbl.set_text(f"{c['logical_cores']} Threads")

        cores = c["per_core"] or [c["percent"]]
        _ensure_core_widgets(len(cores))
        for idx, (v_lbl, bar) in enumerate(core_widgets):
            val = cores[idx] if idx < len(cores) else 0.0
            v_lbl.set_text(f"{val:.0f}%")
            bar.set_fraction(max(0.0, min(1.0, val / 100.0)))

        chip_vals["load"].set_text(f"{c['load_avg'][0]:.2f} · {c['load_avg'][1]:.2f}")
        chip_vals["temp"].set_text(f"{c['temp_c']:.1f} °C" if c["temp_c"] is not None else "N/A")
        chip_vals["procs"].set_text(str(c["proc_count"] or "—"))

        for i, (n_lbl, p_lbl, v_lbl) in enumerate(cpu_proc_rows):
            if i < len(c["top_procs"]):
                pr = c["top_procs"][i]
                n_lbl.set_text(pr["name"])
                p_lbl.set_text(f"#{pr['pid']}")
                v_lbl.set_text(f"{pr['cpu_pct']:.1f}%")
            else:
                n_lbl.set_text("—")
                p_lbl.set_text("")
                v_lbl.set_text("")

        # RAM
        r = data["ram"]
        r_tot = max(1, r["total_bytes"])
        r_frac = max(0.0, min(1.0, r["percent"] / 100.0))
        ram_gauge.color_rgba = _gauge_color(r_frac)
        ram_gauge.set_fraction(r_frac, f"{r['percent']:.0f}%")
        ram_hero_val.set_text(f"{_fmt_gb(r['used_bytes'])} / {_fmt_gb(r['total_bytes'])}")
        ram_meta1.set_text(f"Available: {_fmt_gb(r['available_bytes'])} · Free: {_fmt_gb(r['free_bytes'])}")
        ram_meta2.set_text(f"Cached: {_fmt_gb(r['cached_bytes'])} · Swap: {_fmt_gb(r['swap_used_bytes'])}")

        r_used_val.set_text(f"{_fmt_gb(r['used_bytes'])} ({r['percent']:.0f}%)")
        r_used_bar.set_fraction(r_frac)
        cache_frac = min(1.0, r["cached_bytes"] / r_tot)
        r_cache_val.set_text(f"{_fmt_gb(r['cached_bytes'])} ({cache_frac * 100:.0f}%)")
        r_cache_bar.set_fraction(cache_frac)
        avail_frac = min(1.0, r["available_bytes"] / r_tot)
        r_avail_val.set_text(f"{_fmt_gb(r['available_bytes'])} ({avail_frac * 100:.0f}%)")
        r_avail_bar.set_fraction(avail_frac)
        swap_frac = min(1.0, r["swap_pct"] / 100.0) if r["swap_total_bytes"] > 0 else 0.0
        r_swap_val.set_text(
            f"{_fmt_gb(r['swap_used_bytes'])} / {_fmt_gb(r['swap_total_bytes'])}"
            if r["swap_total_bytes"] > 0
            else "Disabled"
        )
        r_swap_bar.set_fraction(swap_frac)

        for i, (n_lbl, p_lbl, v_lbl) in enumerate(ram_proc_rows):
            if i < len(r["top_procs"]):
                pr = r["top_procs"][i]
                n_lbl.set_text(pr["name"])
                p_lbl.set_text(f"#{pr['pid']}")
                v_lbl.set_text(_fmt_proc_mem(pr["rss_bytes"]))
            else:
                n_lbl.set_text("—")
                p_lbl.set_text("")
                v_lbl.set_text("")

        # SSD
        s = data["ssd"]
        am = s["active_mount"]
        s_frac = max(0.0, min(1.0, am["percent"] / 100.0))
        ssd_gauge.color_rgba = _gauge_color(s_frac)
        ssd_gauge.set_fraction(s_frac, f"{am['percent']:.0f}%")
        ssd_hero_val.set_text(f"{_fmt_gb(am['free_bytes'])} free")
        ssd_meta1.set_text(f"Used: {_fmt_gb(am['used_bytes'])} of {_fmt_gb(am['total_bytes'])}")
        ssd_meta2.set_text(f"Mount: {am['mountpoint']} · {am['fstype']}")

        home = os.path.expanduser("~")
        short_ws = "~" + s["cwd"][len(home):] if s["cwd"].startswith(home) else s["cwd"]
        kv_path.set_text(short_ws)
        kv_mount.set_text(am["mountpoint"])
        kv_fs.set_text(am["fstype"])
        kv_dev.set_text(am["device"])

        while child := vols_box.get_first_child():
            vols_box.remove(child)
        for vol in s["volumes"]:
            v_row = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
            v_top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            v_lbl = Gtk.Label(label=f"{vol['mountpoint']} ({vol['fstype']})")
            v_lbl.add_css_class("hw-pop-row-lbl")
            v_lbl.set_halign(Gtk.Align.START)
            v_lbl.set_hexpand(True)
            v_lbl.set_ellipsize(Pango.EllipsizeMode.END)
            v_val = Gtk.Label(label=f"{_fmt_gb(vol['used_bytes'])} / {_fmt_gb(vol['total_bytes'])}")
            v_val.add_css_class("hw-pop-row-val")
            v_val.set_halign(Gtk.Align.END)
            v_top.append(v_lbl)
            v_top.append(v_val)
            v_bar = MiniMeterBar(fraction=max(0.0, min(1.0, vol["percent"] / 100.0)))
            v_row.append(v_top)
            v_row.append(v_bar)
            vols_box.append(v_row)

    def select_section(section_id: str) -> None:
        sec = section_id if section_id in ("cpu", "ram", "ssd") else "cpu"
        state["section"] = sec
        stack.set_visible_child_name(sec)
        _sync_header(state["latest"])
        if on_section_changed:
            on_section_changed(sec)

    for sec_id, sb in seg_btns.items():
        sb.connect("clicked", lambda _, s=sec_id: select_section(s))

    ref_btn.connect("clicked", lambda _: refresh_data())

    # Initial populate + warm delta + 1s live refresh while open
    refresh_data()
    select_section(state["section"])

    def _tick_warm():
        state["warm_timer"] = None
        if state["closed"]:
            return False
        refresh_data()
        return False

    def _tick_live():
        if state["closed"]:
            state["live_timer"] = None
            return False
        if not pop.get_visible():
            return True
        refresh_data()
        return True

    def _cleanup(*_args):
        if state["closed"]:
            return
        state["closed"] = True
        for key in ("warm_timer", "live_timer"):
            tid = state.get(key)
            state[key] = None
            if tid:
                try:
                    GLib.source_remove(tid)
                except Exception:
                    pass
        if on_closed_cb:
            on_closed_cb()

    state["warm_timer"] = GLib.timeout_add(300, _tick_warm)
    state["live_timer"] = GLib.timeout_add(1000, _tick_live)
    pop.connect("closed", _cleanup)
    pop.connect("destroy", _cleanup)

    pop.select_section = select_section
    pop.refresh_data = refresh_data
    pop.active_section = lambda: state["section"]
    return pop


def create_workspace_layout_popover(
    parent_btn: Gtk.Widget,
    current_preset: str,
    current_order: List[str],
    visible_sections: Dict[str, bool],
    on_apply_preset: Callable[[str, Optional[List[str]], bool], None],
    on_toggle_section: Optional[Callable[[str, bool], None]] = None,
) -> Gtk.Popover:
    """Builds a visual 2D workspace layout organization popover (side-by-side, top/bottom, 2+1 full/single width)."""
    pop = Gtk.Popover()
    pop.set_parent(parent_btn)
    pop.set_position(Gtk.PositionType.BOTTOM)
    pop.set_has_arrow(True)

    scroll = Gtk.ScrolledWindow()
    scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    scroll.set_max_content_height(480)
    scroll.set_propagate_natural_height(True)

    root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    root.set_margin_top(10)
    root.set_margin_bottom(10)
    root.set_margin_start(10)
    root.set_margin_end(10)
    root.set_size_request(355, -1)

    hdr = Gtk.Label(label="Organize Workspace Panes")
    hdr.add_css_class("heading")
    hdr.set_halign(Gtk.Align.START)
    root.append(hdr)

    hint = Gtk.Label(
        label="Pick a 2D layout below or drag any pane header to Top, Bottom, Left, Right, or outer edges."
    )
    hint.add_css_class("dim-label")
    hint.set_wrap(True)
    hint.set_xalign(0.0)
    root.append(hint)

    presets = [
        (
            "columns",
            ["explorer", "terminal", "code_viewer"],
            "Side-by-Side (3 Columns)",
            "Explorer | Terminal | File View",
            "[ E | T | C ]",
        ),
        (
            "top_two_bottom_one",
            ["explorer", "terminal", "code_viewer"],
            "2 Top + 1 Bottom (Full Width · File View)",
            "Explorer | Terminal on top · File View spans full width below",
            "[E|T] / [ C ]",
        ),
        (
            "top_two_bottom_one",
            ["explorer", "code_viewer", "terminal"],
            "2 Top + 1 Bottom (Full Width · Terminal)",
            "Explorer | File View on top · Terminal spans full width below",
            "[E|C] / [ T ]",
        ),
        (
            "top_one_bottom_two",
            ["terminal", "explorer", "code_viewer"],
            "1 Top (Full Width) + 2 Bottom",
            "Terminal spans full width on top · Explorer | File View below",
            "[ T ] / [E|C]",
        ),
        (
            "left_full_right_stack",
            ["explorer", "terminal", "code_viewer"],
            "Left Full + Right Stacked (Bottom Single Width)",
            "Explorer full height left · Terminal over File View right",
            "[E | T/C]",
        ),
        (
            "left_stack_right_full",
            ["explorer", "code_viewer", "terminal"],
            "Left Stacked + Right Full (Bottom Single Width)",
            "Explorer over File View left · Terminal full height right",
            "[E/C | T]",
        ),
        (
            "rows",
            ["explorer", "terminal", "code_viewer"],
            "Top-to-Bottom (3 Stacked Rows)",
            "Explorer / Terminal / File View stacked vertically",
            "[E]/[T]/[C]",
        ),
    ]

    group = Adw.PreferencesGroup(title="Layout Arrangements")
    for p_id, p_order, title, sub, glyph in presets:
        row = Adw.ActionRow(title=html.escape(title), subtitle=html.escape(sub))
        row.set_activatable(True)

        glyph_lbl = Gtk.Label(label=glyph)
        glyph_lbl.add_css_class("workspace-layout-glyph")
        glyph_lbl.set_valign(Gtk.Align.CENTER)
        row.add_prefix(glyph_lbl)

        is_active = (p_id == current_preset and list(p_order) == list(current_order))
        if is_active:
            chk = Gtk.Image.new_from_icon_name("emblem-ok-symbolic")
            chk.add_css_class("accent")
            row.add_suffix(chk)

        def _make_handler(pid=p_id, ord_list=list(p_order)):
            def _on_act(_):
                pop.popdown()
                on_apply_preset(pid, ord_list, True)
            return _on_act

        row.connect("activated", _make_handler())
        group.add(row)

    root.append(group)

    if on_toggle_section:
        vis_group = Adw.PreferencesGroup(title="Visible Panes")
        names = [
            ("explorer", "File Explorer", "folder-symbolic"),
            ("terminal", "Terminal", "utilities-terminal-symbolic"),
            ("code_viewer", "File View", "text-x-generic-symbolic"),
        ]
        for sid, label, icon_name in names:
            s_row = Adw.SwitchRow(title=label)
            ico = Gtk.Image.new_from_icon_name(icon_name)
            ico.set_pixel_size(16)
            s_row.add_prefix(ico)
            s_row.set_active(bool(visible_sections.get(sid, False)))

            def _on_sw(sw, _pspec, sec_id=sid):
                on_toggle_section(sec_id, bool(sw.get_active()))

            s_row.connect("notify::active", _on_sw)
            vis_group.add(s_row)
        root.append(vis_group)

    scroll.set_child(root)
    pop.set_child(scroll)
    pop.connect("closed", lambda p: GLib.idle_add(lambda: (p.unparent() if p.get_parent() else None, False)[1]))
    return pop
