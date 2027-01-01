#!/usr/bin/env python3
"""
ui.css - Adwaita & Custom Dark Styling for GNOME Assistant
==========================================================
Clean, native Libadwaita styling for terminal cards, code viewer,
breadcrumb bars, file explorer, session tabs, and dialogs.
"""

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gtk

try:
    gi.require_version("Adw", "1")
    from gi.repository import Adw
except Exception:
    Adw = None

CUSTOM_CSS = """
/* =========================================================================
   Console Dark Charcoal Theme (Unified Surface, Hairline Borders & Neutral)
   ========================================================================= */
@define-color window_bg_color #121212;
@define-color window_fg_color #ededed;
@define-color view_bg_color #121212;
@define-color view_fg_color #ededed;
@define-color headerbar_bg_color #141414;
@define-color headerbar_fg_color #ededed;
@define-color headerbar_border_color #242424;
@define-color headerbar_backdrop_color #121212;
@define-color card_bg_color #181818;
@define-color card_fg_color #ededed;
@define-color card_shade_color rgba(0, 0, 0, 0.30);
@define-color popover_bg_color #191919;
@define-color popover_fg_color #ededed;
@define-color dialog_bg_color #121212;
@define-color dialog_fg_color #ededed;
@define-color sidebar_bg_color #141414;
@define-color sidebar_fg_color #e6e6e6;
@define-color sidebar_border_color #242424;
@define-color sidebar_backdrop_color #121212;
@define-color accent_bg_color #ededed;
@define-color accent_fg_color #111111;
@define-color accent_color #5b7cfa;

/* Window and Layout */
.chat-window {
    background-color: #121212;
    color: #ededed;
    margin-bottom: 0px;
    padding-bottom: 0px;
}

/* Window-level reset — remove any default GNOME/Adwaita window padding */
window {
    margin: 0;
    padding: 0;
    background-color: #121212;
    color: #ededed;
}

/* Global Buttons — Refined Micro-3D Shading (soft overhead light + hairline rim) */
button {
    background-color: #1d1d20;
    background-image: linear-gradient(to bottom, #212125, #19191c);
    border: 1px solid rgba(255, 255, 255, 0.075);
    border-bottom-color: rgba(0, 0, 0, 0.45);
    border-radius: 7px;
    color: #ededed;
    box-shadow: inset 0 1px 0 0 rgba(255, 255, 255, 0.035), 0 1px 2px rgba(0, 0, 0, 0.26);
    transition: background-image 130ms ease, border-color 130ms ease, color 130ms ease;
}

button:hover {
    background-color: #242428;
    background-image: linear-gradient(to bottom, #27272c, #1f1f23);
    border-color: rgba(255, 255, 255, 0.11);
    border-bottom-color: rgba(0, 0, 0, 0.50);
    color: #ffffff;
    box-shadow: inset 0 1px 0 0 rgba(255, 255, 255, 0.05), 0 2px 4px rgba(0, 0, 0, 0.32);
}

button:active {
    background-color: #17171a;
    background-image: linear-gradient(to bottom, #161619, #1b1b1f);
    border-color: rgba(255, 255, 255, 0.09);
    box-shadow: inset 0 1px 3px rgba(0, 0, 0, 0.45);
}

button:disabled {
    background-color: #171719;
    background-image: none;
    border-color: rgba(255, 255, 255, 0.05);
    color: #666668;
    box-shadow: none;
}

button.flat {
    background-color: transparent;
    background-image: none;
    border: 1px solid transparent;
    box-shadow: none;
    color: #b4b4b8;
}

button.flat:hover {
    background-color: rgba(255, 255, 255, 0.055);
    background-image: linear-gradient(to bottom, rgba(255, 255, 255, 0.07), rgba(255, 255, 255, 0.035));
    border-color: rgba(255, 255, 255, 0.06);
    box-shadow: inset 0 1px 0 0 rgba(255, 255, 255, 0.03);
    color: #ededed;
}

button.flat:active {
    background-color: rgba(255, 255, 255, 0.08);
    background-image: none;
    border-color: rgba(255, 255, 255, 0.05);
    box-shadow: inset 0 1px 2px rgba(0, 0, 0, 0.35);
}

button.suggested-action {
    background-color: #ededed;
    background-image: none;
    border: 1px solid #ffffff;
    color: #111111;
    font-weight: 600;
    box-shadow: none;
}

button.suggested-action:hover {
    background-color: #ffffff;
    border-color: #ffffff;
    color: #0b0b0b;
}

button.suggested-action:active {
    background-color: #d6d6d8;
    border-color: #e4e4e6;
    color: #111111;
}

button.destructive-action {
    background-color: rgba(239, 122, 133, 0.14);
    background-image: none;
    border: 1px solid rgba(239, 122, 133, 0.36);
    color: #f28b95;
    box-shadow: none;
}

button.destructive-action:hover {
    background-color: rgba(239, 122, 133, 0.24);
    border-color: rgba(239, 122, 133, 0.52);
    color: #ffb3ba;
}

/* Segmented Tabs, Linked Toggle Groups & Header Session Tabs */
.linked > button,
.linked > togglebutton {
    background-color: #161616;
    border: 1px solid #282828;
    color: #8e8e93;
    box-shadow: none;
}

.linked > button:hover,
.linked > togglebutton:hover {
    background-color: #202020;
    color: #e4e4e7;
}

.linked > button:checked,
.linked > togglebutton:checked,
togglebutton:checked {
    background-color: #242428;
    background-image: linear-gradient(to bottom, #28282d, #202024);
    border-color: rgba(255, 255, 255, 0.09);
    border-bottom-color: rgba(0, 0, 0, 0.45);
    box-shadow: inset 0 1px 0 0 rgba(255, 255, 255, 0.04), 0 1px 2px rgba(0, 0, 0, 0.25);
    color: #f4f4f5;
    font-weight: 600;
}

.header-tabs-strip {
    background-color: #151518;
    border: 1px solid rgba(255, 255, 255, 0.065);
    border-radius: 8px;
    padding: 2px;
    box-shadow: inset 0 1px 2px rgba(0, 0, 0, 0.35);
}

headerbar .header-tab-btn,
headerbar.minimal-top-panel .header-tab-btn,
button.header-tab-btn,
.header-tab-btn {
    background-color: transparent;
    background-image: none;
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 1px 4px 1px 6px;
    min-height: 25px;
    color: #8e8e93;
    font-size: 8.3pt;
    font-weight: 500;
    box-shadow: none;
}

headerbar .header-tab-btn:hover,
headerbar.minimal-top-panel .header-tab-btn:hover,
button.header-tab-btn:hover,
.header-tab-btn:hover {
    background-color: rgba(255, 255, 255, 0.05);
    background-image: linear-gradient(to bottom, rgba(255, 255, 255, 0.06), rgba(255, 255, 255, 0.03));
    border-color: rgba(255, 255, 255, 0.05);
    color: #e4e4e7;
}

headerbar .header-tab-btn.active-tab,
headerbar.minimal-top-panel .header-tab-btn.active-tab,
button.header-tab-btn.active-tab,
.header-tab-btn.active-tab {
    background-color: #232327;
    background-image: linear-gradient(to bottom, #27272c, #1f1f23);
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-bottom-color: rgba(0, 0, 0, 0.42);
    box-shadow: inset 0 1px 0 0 rgba(255, 255, 255, 0.04), 0 1px 2px rgba(0, 0, 0, 0.25);
    color: #f4f4f5;
    font-weight: 600;
}

headerbar.minimal-top-panel .header-tab-btn button.header-tab-switch-btn,
headerbar .header-tab-btn button.header-tab-switch-btn,
.header-tab-btn button.header-tab-switch-btn {
    min-width: 0px;
    min-height: 22px;
    padding: 1px 5px;
    margin: 0px;
    border: none;
    border-radius: 4px;
    background: transparent;
    background-image: none;
    box-shadow: none;
    color: inherit;
    font-size: inherit;
    font-weight: inherit;
}

headerbar.minimal-top-panel .header-tab-btn button.header-tab-switch-btn:hover,
headerbar .header-tab-btn button.header-tab-switch-btn:hover,
.header-tab-btn button.header-tab-switch-btn:hover {
    background: transparent;
    background-image: none;
    border: none;
    color: inherit;
}

headerbar.minimal-top-panel .header-tab-btn button.header-tab-close-btn,
headerbar .header-tab-btn button.header-tab-close-btn,
headerbar .header-tab-btn button.flat,
.header-tab-btn button.flat {
    min-width: 18px;
    min-height: 18px;
    padding: 0px;
    margin: 0px 1px;
    border: none;
    border-radius: 5px;
    background: transparent;
    background-image: none;
    box-shadow: none;
    color: #8e8e93;
}

headerbar.minimal-top-panel .header-tab-btn button.header-tab-close-btn:hover,
headerbar .header-tab-btn button.header-tab-close-btn:hover,
headerbar .header-tab-btn button.flat:hover,
.header-tab-btn button.flat:hover {
    background-color: rgba(255, 255, 255, 0.14);
    background-image: none;
    border-color: transparent;
    color: #ffffff;
}

/* Adwaita ViewSwitcher / TabBar Tabs */
viewswitcher button,
tabbar tab {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 8px;
    color: #8e8e93;
}

viewswitcher button:hover,
tabbar tab:hover {
    background-color: #1e1e1e;
    color: #e4e4e7;
}

viewswitcher button:checked,
tabbar tab:selected {
    background-color: #242424;
    border: 1px solid #343434;
    color: #f4f4f5;
}

/* Inputs, SearchEntries, ComboBoxes & Preferences Cards */
entry,
searchentry {
    background-color: #111111;
    border: 1px solid #2b2b2b;
    border-radius: 8px;
    color: #ededed;
    caret-color: #ededed;
    box-shadow: none;
}

entry:focus-within,
searchentry:focus-within {
    border-color: #4a4a4e;
    box-shadow: none;
}

preferencesdialog,
preferencespage,
window.dialog {
    background-color: #121212;
    color: #ededed;
}

list.boxed-list {
    background-color: #18181b;
    background-image: linear-gradient(to bottom, #1b1b1f, #161619);
    border: 1px solid rgba(255, 255, 255, 0.065);
    border-radius: 10px;
    box-shadow: inset 0 1px 0 0 rgba(255, 255, 255, 0.03), 0 2px 8px rgba(0, 0, 0, 0.28);
}

list.boxed-list > row {
    background-color: transparent;
    border-bottom: 1px solid #232323;
    color: #ededed;
}

list.boxed-list > row:last-child {
    border-bottom: none;
}

list.boxed-list > row.activatable:hover {
    background-color: #1e1e1e;
}

list.boxed-list > row .subtitle,
.dim-label {
    color: #8e8e93;
}

popover > contents {
    background-color: #181818;
    border: 1px solid #2b2b2b;
    border-radius: 12px;
    color: #ededed;
    box-shadow: 0 14px 36px rgba(0, 0, 0, 0.65);
}

/* Sidebar — Clean Neutral Charcoal (#141414 + hairline right border) */
.minimal-sidebar {
    background-color: #141414;
    color: #e6e6e6;
    padding: 8px 6px;
    border-right: 1px solid #242424;
    box-shadow: none;
}

.minimal-sidebar scrolledwindow,
.minimal-sidebar scrolledwindow viewport {
    background-color: transparent;
    background: transparent;
}

/* Sidebar navigation rows — Subtle micro-3D shading (soft overhead light + hairline edge) */
.sidebar-pill-card,
button.sidebar-pill-card {
    background-color: #19191c;
    background-image: linear-gradient(to bottom, #1d1d21, #17171a);
    border: 1px solid rgba(255, 255, 255, 0.065);
    border-bottom-color: rgba(0, 0, 0, 0.42);
    border-radius: 8px;
    padding: 5px 8px;
    min-height: 29px;
    box-shadow: inset 0 1px 0 0 rgba(255, 255, 255, 0.032), 0 1px 2px rgba(0, 0, 0, 0.24);
    transition: background-image 130ms ease, border-color 130ms ease;
}

.sidebar-pill-card:hover,
button.sidebar-pill-card:hover {
    background-color: #212125;
    background-image: linear-gradient(to bottom, #242429, #1d1d21);
    border-color: rgba(255, 255, 255, 0.10);
    border-bottom-color: rgba(0, 0, 0, 0.46);
    box-shadow: inset 0 1px 0 0 rgba(255, 255, 255, 0.045), 0 2px 4px rgba(0, 0, 0, 0.30);
}

button.sidebar-col-card,
.sidebar-col-card,
button.sidebar-model-card,
button.sidebar-dir-card,
.sidebar-model-card,
.sidebar-dir-card {
    background-color: #19191c;
    background-image: linear-gradient(to bottom, #1d1d21, #17171a);
    border: 1px solid rgba(255, 255, 255, 0.065);
    border-bottom-color: rgba(0, 0, 0, 0.42);
    border-radius: 8px;
    padding: 5px 8px;
    min-height: 29px;
    margin: 0px 0px 3px 0px;
    box-shadow: inset 0 1px 0 0 rgba(255, 255, 255, 0.032), 0 1px 2px rgba(0, 0, 0, 0.24);
    color: #ededed;
    transition: background-image 130ms ease, border-color 130ms ease;
}

button.sidebar-col-card:hover,
.sidebar-col-card:hover,
button.sidebar-model-card:hover,
button.sidebar-dir-card:hover {
    background-color: #212125;
    background-image: linear-gradient(to bottom, #242429, #1d1d21);
    border-color: rgba(255, 255, 255, 0.10);
    border-bottom-color: rgba(0, 0, 0, 0.46);
    box-shadow: inset 0 1px 0 0 rgba(255, 255, 255, 0.045), 0 2px 4px rgba(0, 0, 0, 0.30);
}

button.sidebar-col-card:active,
.sidebar-col-card:active,
button.sidebar-model-card:active,
button.sidebar-dir-card:active {
    background-color: #151518;
    background-image: linear-gradient(to bottom, #151518, #19191d);
    border-color: rgba(255, 255, 255, 0.08);
    box-shadow: inset 0 1px 3px rgba(0, 0, 0, 0.42);
}

.sidebar-pill-title {
    font-size: 8.8pt;
    font-weight: 600;
    color: @sidebar_fg_color;
    line-height: 1.1;
}

.sidebar-col-title {
    font-size: 8.8pt;
    font-weight: 500;
    color: @sidebar_fg_color;
    line-height: 1.1;
}

.sidebar-row-chev {
    color: alpha(@sidebar_fg_color, 0.45);
    margin-left: 4px;
}

.sidebar-pill-icon-white,
.sidebar-model-card image,
.sidebar-dir-card image {
    color: alpha(@sidebar_fg_color, 0.85);
}

.sidebar-pill-icon-yellow {
    color: @warning_color;
}

.sidebar-pill-icon-pink {
    color: @error_color;
}

.sidebar-pill-icon-folder {
    color: @card_fg_color;
}

/* Sidebar Section Headers (shared: Recent Sessions, Telegram Queue, ...)
   GNOME Settings style: plain dim label, hairline separators between groups. */
.sidebar-section-hdr {
    margin-top: 6px;
    margin-bottom: 1px;
    padding-bottom: 2px;
}

.sidebar-section-title,
.sessions-header-title {
    font-size: 8.2pt;
    font-weight: 700;
    letter-spacing: 0.4px;
    color: alpha(@sidebar_fg_color, 0.55);
    margin-top: 2px;
}

.sessions-add-btn {
    min-width: 20px;
    min-height: 20px;
    padding: 0;
    margin-left: 2px;
    border-radius: 10px;
    color: alpha(@sidebar_fg_color, 0.50);
    background-color: transparent;
    border: none;
    box-shadow: none;
}

.sessions-add-btn:hover {
    color: @accent_color;
    background-color: alpha(@accent_color, 0.16);
    border-radius: 10px;
}

.sessions-add-btn:active {
    background-color: alpha(@accent_color, 0.26);
}

/* Hairline divider between sidebar sections */
.sidebar-sep {
    min-height: 1px;
    background-color: alpha(@sidebar_fg_color, 0.10);
    margin-top: 6px;
    margin-bottom: 2px;
}

/* Session Rows — Clean by default, gentle micro-3D shading on hover/active */
button.session-item-card,
.session-item-card,
button.session-item-btn,
.session-item-btn {
    background-color: transparent;
    background-image: none;
    border: 1px solid transparent;
    outline: none;
    border-radius: 7px;
    padding: 5px 8px;
    min-height: 28px;
    box-shadow: none;
    color: @sidebar_fg_color;
    margin-bottom: 1px;
    transition: background-color 120ms ease, border-color 120ms ease;
}

button.session-item-card:hover,
.session-item-card:hover,
button.session-item-btn:hover,
.session-item-btn:hover {
    background-color: #1d1d21;
    background-image: linear-gradient(to bottom, #202025, #1a1a1e);
    border: 1px solid rgba(255, 255, 255, 0.06);
    border-bottom-color: rgba(0, 0, 0, 0.35);
    box-shadow: inset 0 1px 0 0 rgba(255, 255, 255, 0.03), 0 1px 2px rgba(0, 0, 0, 0.22);
    outline: none;
}

button.session-item-card:active,
.session-item-card:active,
button.session-item-btn:active,
.session-item-btn:active {
    background-color: #161619;
    background-image: none;
    border: 1px solid rgba(255, 255, 255, 0.06);
    outline: none;
    box-shadow: inset 0 1px 2px rgba(0, 0, 0, 0.38);
}

button.session-item-card:focus,
button.session-item-card:focus-visible,
.session-item-card:focus,
.session-item-card:focus-visible,
button.session-item-btn:focus,
button.session-item-btn:focus-visible,
.session-item-btn:focus,
.session-item-btn:focus-visible {
    border: 1px solid transparent;
    outline: none;
    box-shadow: none;
}

button.session-item-card-active,
.session-item-card-active,
button.session-item-btn-active,
.session-item-btn-active {
    background-color: #212126;
    background-image: linear-gradient(to bottom, #25252a, #1e1e22);
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-bottom-color: rgba(0, 0, 0, 0.42);
    outline: none;
    border-radius: 7px;
    padding-left: 8px;
    box-shadow: inset 0 1px 0 0 rgba(255, 255, 255, 0.04), 0 1px 3px rgba(0, 0, 0, 0.26);
}

button.session-item-card-active:hover,
.session-item-card-active:hover,
button.session-item-btn-active:hover,
.session-item-btn-active:hover {
    background-color: #26262c;
    background-image: linear-gradient(to bottom, #2a2a30, #222227);
    border: 1px solid rgba(255, 255, 255, 0.11);
    outline: none;
    box-shadow: inset 0 1px 0 0 rgba(255, 255, 255, 0.05), 0 2px 4px rgba(0, 0, 0, 0.30);
}

button.session-item-card-active:focus,
button.session-item-card-active:focus-visible,
.session-item-card-active:focus,
.session-item-card-active:focus-visible,
button.session-item-btn-active:focus,
button.session-item-btn-active:focus-visible,
.session-item-btn-active:focus,
.session-item-btn-active:focus-visible {
    border: none;
    border-width: 0px;
    outline: none;
    box-shadow: none;
}

/* Icon: plain symbolic, no chip / highlight box */
.session-card-icon-box {
    background-color: transparent;
    border: none;
    border-radius: 0px;
    padding: 0px;
    min-width: 20px;
    min-height: 20px;
}

button.session-item-card-active .session-card-icon-box,
.session-item-card-active .session-card-icon-box,
button.session-item-btn-active .session-card-icon-box,
.session-item-btn-active .session-card-icon-box {
    background-color: transparent;
    border: none;
}

.session-card-icon {
    color: alpha(@sidebar_fg_color, 0.65);
}

button.session-item-card-active .session-card-icon,
.session-item-card-active .session-card-icon,
button.session-item-btn-active .session-card-icon,
.session-item-btn-active .session-card-icon {
    color: @accent_color;
}

.session-card-title,
.session-item-title {
    font-size: 9pt;
    font-weight: 500;
    color: @sidebar_fg_color;
}

button.session-item-card-active .session-card-title,
.session-item-card-active .session-card-title,
button.session-item-btn-active .session-item-title,
.session-item-btn-active .session-item-title {
    color: @sidebar_fg_color;
    font-weight: 600;
}

/* Legacy meta/time line (hidden — rows show icon + prompt only) */
.session-card-meta,
.session-card-time,
.session-item-sub {
    font-size: 6.3pt;
    font-weight: 400;
    color: alpha(@sidebar_fg_color, 0.50);
    font-family: monospace;
}

.sessions-empty-lbl {
    font-size: 8pt;
    color: alpha(@sidebar_fg_color, 0.55);
    padding: 6px 4px;
    font-style: italic;
}

/* Sidebar Telegram Queue Section (Positioned directly below Recent Sessions) */
.sidebar-task-queue-box {
    margin-top: 6px;
    margin-bottom: 4px;
}

.task-card-remove-btn {
    min-height: 16px;
    min-width: 16px;
    padding: 0 2px;
    margin: 0;
    opacity: 0.45;
    border-radius: 4px;
    transition: opacity 120ms ease, background-color 120ms ease;
}

.task-card-remove-btn:hover {
    opacity: 1.0;
    background-color: alpha(@error_color, 0.25);
    color: @error_color;
}

.task-running-badge {
    font-size: 7pt;
    font-weight: 700;
    letter-spacing: 0.4px;
    color: @warning_color;
}

.sidebar-task-queue-card {
    background-color: transparent;
    border: none;
    border-radius: 8px;
    padding: 6px 8px;
    box-shadow: none;
    transition: background-color 140ms ease;
}

.sidebar-task-queue-card:hover {
    background-color: alpha(@sidebar_fg_color, 0.07);
}

.sidebar-task-status-lbl {
    font-size: 8.5pt;
    font-weight: 700;
    color: @sidebar_fg_color;
}

.sidebar-task-desc-lbl {
    font-size: 7.5pt;
    color: alpha(@sidebar_fg_color, 0.55);
}

.sidebar-task-dir-lbl {
    font-size: 7.5pt;
    font-weight: 600;
    color: @accent_color;
}

.sidebar-task-exec-btn {
    margin-top: 4px;
    padding: 3px 8px;
    font-size: 8pt;
    font-weight: 600;
    border-radius: 5px;
}

/* Agent Active File Action Banner (flat row, no card chrome) */
.agent-active-file-banner {
    background-color: transparent;
    border: none;
    border-radius: 8px;
    padding: 4px 8px;
    margin: 4px 8px 2px 8px;
    box-shadow: none;
}

.agent-active-file-label {
    font-size: 8.5pt;
    font-weight: 600;
    color: @sidebar_fg_color;
}

.agent-banner-action-btn {
    padding: 3px 8px;
    font-size: 8pt;
    font-weight: 600;
    border-radius: 6px;
}

.agent-banner-close-btn {
    padding: 2px 4px;
    min-width: 20px;
    min-height: 20px;
    border-radius: 4px;
    color: alpha(@card_fg_color, 0.60);
}

/* Hardware Resource Telemetry: Compact 3-Column Strip with Micro-3D Depth */
.hw-side-box,
.hw-cards-section {
    margin-top: 2px;
    margin-bottom: 1px;
}

.hw-side-tile,
button.hw-side-tile,
button.flat.hw-side-tile {
    min-width: 0px;
    min-height: 0px;
    margin: 0px;
    background-color: #18181b;
    background-image: linear-gradient(to bottom, #1b1b1f, #161619);
    border: 1px solid rgba(255, 255, 255, 0.06);
    border-bottom-color: rgba(0, 0, 0, 0.40);
    border-radius: 6px;
    padding: 4px 6px 5px 6px;
    box-shadow: inset 0 1px 0 0 rgba(255, 255, 255, 0.028), 0 1px 2px rgba(0, 0, 0, 0.22);
    transition: background-image 140ms ease, border-color 140ms ease;
}

.hw-side-tile:hover,
button.hw-side-tile:hover,
button.flat.hw-side-tile:hover {
    background-color: #1e1e22;
    background-image: linear-gradient(to bottom, #212126, #1b1b1f);
    border-color: rgba(255, 255, 255, 0.09);
    border-bottom-color: rgba(0, 0, 0, 0.45);
    box-shadow: inset 0 1px 0 0 rgba(255, 255, 255, 0.04), 0 2px 4px rgba(0, 0, 0, 0.26);
}

.hw-side-tile.hw-tile-active,
button.hw-side-tile.hw-tile-active,
button.flat.hw-side-tile.hw-tile-active {
    background-color: #222228;
    background-image: linear-gradient(to bottom, #26262c, #1d1d22);
    border-color: rgba(255, 255, 255, 0.20);
    border-bottom-color: rgba(0, 0, 0, 0.50);
    box-shadow: inset 0 1px 0 0 rgba(255, 255, 255, 0.06), 0 2px 8px rgba(0, 0, 0, 0.36);
}

/* Hardware Details Popover (CPU / RAM / SSD Inspector) */
popover.hw-detail-popover {
    padding: 4px;
    background-color: transparent;
}

popover.hw-detail-popover > contents {
    background-color: #161619;
    background-image: linear-gradient(to bottom, #19191d, #141417);
    color: #ededed;
    border: 1px solid rgba(255, 255, 255, 0.10);
    border-bottom-color: rgba(0, 0, 0, 0.55);
    border-radius: 12px;
    box-shadow: 0 16px 40px rgba(0, 0, 0, 0.72);
    padding: 12px;
}

.hw-pop-root {
    min-width: 324px;
}

.hw-pop-hdr-icon-box {
    background-color: #222227;
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 8px;
    padding: 0px;
    min-width: 32px;
    min-height: 32px;
}

.hw-pop-hdr-icon {
    color: #ededed;
}

.hw-pop-title {
    font-size: 9.8pt;
    font-weight: 700;
    color: #f4f4f5;
}

.hw-pop-sub {
    font-size: 7.4pt;
    color: #8e8e93;
}

.hw-pop-seg {
    background-color: #111113;
    border: 1px solid rgba(255, 255, 255, 0.07);
    border-radius: 8px;
    padding: 2px;
}

button.hw-pop-seg-btn {
    min-height: 22px;
    min-width: 36px;
    padding: 2px 8px;
    border-radius: 6px;
    font-size: 7.2pt;
    font-weight: 700;
    letter-spacing: 0.4px;
    color: #8e8e93;
    background-color: transparent;
    border: none;
    box-shadow: none;
    transition: all 120ms ease;
}

button.hw-pop-seg-btn:hover {
    color: #e4e4e7;
    background-color: rgba(255, 255, 255, 0.06);
}

button.hw-pop-seg-btn.hw-pop-seg-btn-active {
    color: #ffffff;
    background-color: #28282e;
    box-shadow: inset 0 1px 0 0 rgba(255, 255, 255, 0.08), 0 1px 3px rgba(0, 0, 0, 0.35);
}

.hw-pop-hero {
    background-color: #1b1b20;
    background-image: linear-gradient(to bottom, #1f1f25, #18181c);
    border: 1px solid rgba(255, 255, 255, 0.07);
    border-bottom-color: rgba(0, 0, 0, 0.45);
    border-radius: 10px;
    padding: 10px 12px;
    box-shadow: inset 0 1px 0 0 rgba(255, 255, 255, 0.04);
}

.hw-pop-hero-val {
    font-size: 13pt;
    font-weight: 700;
    font-family: monospace;
    color: #ffffff;
}

.hw-pop-hero-meta {
    font-size: 7.6pt;
    color: #a1a1aa;
}

.hw-pop-card {
    background-color: #19191d;
    border: 1px solid rgba(255, 255, 255, 0.06);
    border-radius: 9px;
    padding: 8px 10px;
}

.hw-pop-section-lbl {
    font-size: 6.8pt;
    font-weight: 700;
    letter-spacing: 0.7px;
    color: #71717a;
}

.hw-pop-section-meta {
    font-size: 7.2pt;
    font-family: monospace;
    color: #a1a1aa;
}

.hw-pop-chip {
    background-color: #19191d;
    border: 1px solid rgba(255, 255, 255, 0.06);
    border-radius: 8px;
    padding: 6px 8px;
}

.hw-pop-chip-lbl {
    font-size: 6.5pt;
    font-weight: 700;
    letter-spacing: 0.6px;
    color: #71717a;
}

.hw-pop-chip-val {
    font-size: 8.2pt;
    font-weight: 600;
    font-family: monospace;
    color: #f4f4f5;
}

.hw-pop-row-lbl {
    font-size: 7.6pt;
    color: #d4d4d8;
}

.hw-pop-row-val {
    font-size: 7.6pt;
    font-weight: 600;
    font-family: monospace;
    color: #ededed;
}

.hw-pop-core-lbl {
    font-size: 7.0pt;
    font-family: monospace;
    color: #a1a1aa;
}

.hw-pop-core-val {
    font-size: 7.0pt;
    font-weight: 600;
    font-family: monospace;
    color: #e4e4e7;
}

.hw-pop-proc-name {
    font-size: 7.6pt;
    font-weight: 500;
    color: #e4e4e7;
}

.hw-pop-proc-pid {
    font-size: 7.0pt;
    font-family: monospace;
    color: #71717a;
}

.hw-pop-proc-val {
    font-size: 7.6pt;
    font-weight: 600;
    font-family: monospace;
    color: #f4f4f5;
}

.hw-pop-kv-key {
    font-size: 7.5pt;
    color: #8e8e93;
}

.hw-pop-kv-val {
    font-size: 7.5pt;
    font-weight: 600;
    font-family: monospace;
    color: #e4e4e7;
}

.hw-pop-live-dot {
    font-size: 7pt;
    color: #54d19b;
}

.hw-pop-live-lbl {
    font-size: 7.1pt;
    color: #71717a;
}

button.hw-pop-refresh-btn {
    min-width: 24px;
    min-height: 24px;
    padding: 2px 6px;
    border-radius: 6px;
    color: #a1a1aa;
}

button.hw-pop-refresh-btn:hover {
    color: #ffffff;
    background-color: rgba(255, 255, 255, 0.08);
}

.hw-tile-tag-cpu,
.hw-tile-tag-ram,
.hw-tile-tag-storage {
    font-size: 6.8pt;
    font-weight: 700;
    letter-spacing: 0.6px;
    color: alpha(@sidebar_fg_color, 0.50);
    margin: 0;
    padding: 0;
}

.hw-tile-val {
    font-size: 7.6pt;
    font-weight: 600;
    font-family: monospace;
    color: alpha(@sidebar_fg_color, 0.88);
    margin: 0;
    padding: 0;
}

.hw-tile-bar {
    min-height: 3px;
    margin-top: 2px;
}

.hw-tile-bar trough {
    min-height: 3px;
    background-color: alpha(@card_fg_color, 0.14);
    border-radius: 2px;
    border: none;
}

.hw-tile-bar progress {
    min-height: 3px;
    border-radius: 2px;
    border: none;
    background-color: @accent_color;
}

.hw-tile-bar.cpu-bar progress {
    background-color: @accent_color;
}

.hw-tile-bar.ram-bar progress {
    background-color: @accent_color;
}

.hw-tile-bar.storage-bar progress {
    background-color: @accent_color;
}

.hardware-metric-lbl {
    font-size: 8.5pt;
    font-weight: 500;
    color: @card_fg_color;
    margin-bottom: 2px;
}

.hardware-progress-bar {
    min-height: 4px;
    margin-bottom: 4px;
}

.hardware-progress-bar trough {
    min-height: 4px;
    background-color: alpha(@card_fg_color, 0.12);
    border-radius: 2px;
    border: none;
}

.hardware-progress-bar progress {
    min-height: 4px;
    background-color: @accent_color;
    border-radius: 2px;
    border: none;
}

/* Modern Resizable Paned Separator Handle (Clean Hairline Divider, Zero Hover Effect, Modern Libadwaita Style) */
paned > separator,
paned.sidebar-resizable-paned > separator {
    min-width: 5px;
    background-color: transparent;
    background-image: none;
    border: none;
    border-left: 1px solid alpha(@card_fg_color, 0.08);
    box-shadow: none;
    margin: 0;
    padding: 0;
}

paned > separator:active,
paned.sidebar-resizable-paned > separator:active {
    background-color: transparent;
    border-left: 1px solid alpha(@card_fg_color, 0.16);
}

paned.vertical > separator {
    min-width: unset;
    min-height: 5px;
    border-left: none;
    border-top: 1px solid alpha(@card_fg_color, 0.08);
    background-color: transparent;
    box-shadow: none;
    margin: 0;
    padding: 0;
}

paned.vertical > separator:active {
    background-color: transparent;
    border-top: 1px solid alpha(@card_fg_color, 0.16);
}

.cpu-bar > trough,
.cpu-bar > trough > progress,
.ram-bar > trough,
.ram-bar > trough > progress,
.storage-bar > trough,
.storage-bar > trough > progress {
    min-width: 10px;
}

.runtime-details-btn,
.runtime-toggle-btn,
.runtime-model-btn {
    min-width: 20px;
}

.sidebar-title {
    font-weight: 800;
    font-size: 7.5pt;
    letter-spacing: 0.8px;
    color: alpha(@card_fg_color, 0.65);
    margin-bottom: 5px;
    margin-top: 2px;
    padding-left: 6px;
}

/* Micro-3D Sidebar Cards */
.hw-3d-card,
.sidebar-task-card,
.task-banner-card,
.task-banner-idle,
.cwd-3d-card,
.sessions-3d-card,
.runtime-3d-card {
    background-color: #18181b;
    background-image: linear-gradient(to bottom, #1b1b1f, #161619);
    border: 1px solid rgba(255, 255, 255, 0.06);
    border-bottom-color: rgba(0, 0, 0, 0.42);
    border-radius: 8px;
    padding: 7px 9px;
    margin-bottom: 6px;
    box-shadow: inset 0 1px 0 0 rgba(255, 255, 255, 0.028), 0 1px 3px rgba(0, 0, 0, 0.24);
}

.hw-3d-card {
    margin-top: 6px;
}

.cwd-body-box {
    background-color: alpha(@card_fg_color, 0.04);
    border: 1px solid alpha(@card_fg_color, 0.08);
    border-radius: 8px;
    padding: 5px 8px;
}

.cwd-label {
    font-family: monospace;
    font-size: 8pt;
    font-weight: 600;
    color: @card_fg_color;
}

.browse-icon-btn {
    padding: 2px 4px;
    min-width: 20px;
    min-height: 20px;
    border-radius: 6px;
    color: alpha(@card_fg_color, 0.65);
}

.browse-icon-btn:hover {
    color: @card_fg_color;
    background-color: alpha(@card_fg_color, 0.10);
}

/* Sidebar Saved Conversation Sessions (/resume) */
.sidebar-sess-icon-btn {
    padding: 2px 4px;
    border-radius: 5px;
    color: alpha(@card_fg_color, 0.6);
    min-height: 20px;
    min-width: 20px;
}

.sidebar-sess-icon-btn:hover {
    color: @card_fg_color;
    background-color: alpha(@card_fg_color, 0.1);
}

.sidebar-sessions-scroll {
    background: transparent;
    border: none;
    margin-bottom: 4px;
}

.session-resume-card {
    background-color: alpha(@card_fg_color, 0.04);
    border: none;
    border-radius: 8px;
    padding: 5px 8px;
    margin-bottom: 3px;
    transition: all 120ms ease;
}

.session-resume-card:hover {
    background-color: alpha(@card_fg_color, 0.08);
    border: none;
}

.session-resume-card-active {
    background-color: alpha(@card_fg_color, 0.12);
    border: none;
}

.session-resume-title {
    font-size: 8pt;
    font-weight: 600;
    color: @card_fg_color;
}

.session-resume-subtitle {
    font-size: 6.8pt;
    font-family: monospace;
    color: alpha(@card_fg_color, 0.5);
    margin-top: 1px;
}

.session-resume-id {
    font-size: 6.8pt;
    font-family: monospace;
    color: alpha(@card_fg_color, 0.7);
    background-color: alpha(@card_fg_color, 0.08);
    padding: 0px 4px;
    border-radius: 3px;
    margin-top: 1px;
}

.session-card-icon {
    color: alpha(@card_fg_color, 0.75);
}

.runtime-mode-val {
    font-size: 8.5pt;
    font-weight: 700;
    color: @card_fg_color;
}

.runtime-model-val {
    font-family: monospace;
    font-size: 7.8pt;
    font-weight: 600;
    color: alpha(@card_fg_color, 0.85);
}

.runtime-status-ready {
    background-color: rgba(84, 209, 155, 0.15);
    color: #54d19b;
    border-radius: 8px;
    padding: 1px 7px;
    font-size: 7.5pt;
    font-weight: 700;
}

.runtime-status-busy {
    background-color: rgba(208, 165, 87, 0.2);
    color: #d0a557;
    border-radius: 8px;
    padding: 1px 7px;
    font-size: 7.5pt;
    font-weight: 700;
}

.runtime-activity-text {
    font-size: 7.5pt;
    color: alpha(@card_fg_color, 0.6);
    font-style: italic;
}

.runtime-toggle-btn {
    padding: 2px 7px;
    font-size: 7.5pt;
    font-weight: 600;
    border-radius: 8px;
    min-height: 20px;
    background-color: alpha(@accent_color, 0.12);
    color: @accent_color;
}

.runtime-toggle-btn:hover {
    background-color: alpha(@accent_color, 0.22);
}

.runtime-model-btn {
    padding: 1px 5px;
    font-size: 7pt;
    border-radius: 6px;
    min-height: 18px;
    color: alpha(@card_fg_color, 0.65);
}

.runtime-model-btn:hover {
    color: @accent_color;
    background-color: alpha(@accent_color, 0.12);
}

.runtime-summary-text {
    font-size: 8pt;
    font-weight: 700;
    color: @card_fg_color;
}

.runtime-details-btn {
    padding: 1px 6px;
    font-size: 7pt;
    font-weight: 600;
    border-radius: 6px;
    min-height: 18px;
    color: alpha(@card_fg_color, 0.65);
}

.runtime-details-btn:hover {
    color: @accent_color;
    background-color: alpha(@accent_color, 0.12);
}

.runtime-details-box {
    border-top: 1px solid alpha(@card_fg_color, 0.08);
    padding-top: 5px;
    margin-top: 3px;
}

/* Loading Spinners */
.sidebar-spinner {
    color: #5b9bd5;
}

.term-spinner {
    color: #d0a557;
    margin-right: 4px;
}

.dock-spinner {
    color: @accent_color;
    margin-right: 6px;
}

.task-spinner {
    color: #5b9bd5;
    margin-right: 4px;
}

/* Micro-3D Navigation Cards */
.nav-3d-card {
    background-color: #18181b;
    background-image: linear-gradient(to bottom, #1c1c20, #161619);
    border: 1px solid rgba(255, 255, 255, 0.06);
    border-bottom-color: rgba(0, 0, 0, 0.40);
    border-radius: 7px;
    padding: 6px 10px;
    margin-bottom: 4px;
    box-shadow: inset 0 1px 0 0 rgba(255, 255, 255, 0.03), 0 1px 2px rgba(0, 0, 0, 0.22);
    transition: background-image 120ms ease, border-color 120ms ease;
}

.nav-3d-card:hover {
    background-color: #202024;
    background-image: linear-gradient(to bottom, #232328, #1c1c20);
    border-color: rgba(255, 255, 255, 0.095);
    box-shadow: inset 0 1px 0 0 rgba(255, 255, 255, 0.045), 0 2px 4px rgba(0, 0, 0, 0.28);
}

.nav-3d-card:active {
    box-shadow: inset 0 1px 2px rgba(0, 0, 0, 0.40);
    background-color: #161619;
}

.nav-item-icon {
    color: alpha(@card_fg_color, 0.85);
}

.nav-card-title {
    font-size: 8.5pt;
    font-weight: 600;
    color: @card_fg_color;
}

.nav-card-chevron {
    color: alpha(@card_fg_color, 0.35);
}

/* Micro-3D Hardware Resources Card */
.hw-3d-card {
    background-color: #18181b;
    background-image: linear-gradient(to bottom, #1b1b1f, #161619);
    border: 1px solid rgba(255, 255, 255, 0.06);
    border-bottom-color: rgba(0, 0, 0, 0.40);
    border-radius: 8px;
    padding: 7px 9px;
    margin-top: 4px;
    box-shadow: inset 0 1px 0 0 rgba(255, 255, 255, 0.028), 0 1px 3px rgba(0, 0, 0, 0.24);
}

.hw-header-title {
    font-size: 7.5pt;
    font-weight: 800;
    letter-spacing: 0.8px;
    color: alpha(@card_fg_color, 0.65);
}

.pulse-dot {
    color: #5b9bd5;
    font-size: 6.5pt;
    margin-right: 2px;
}

.meter-row {
    margin-bottom: 2px;
    margin-top: 3px;
}

.meter-label {
    font-size: 7.8pt;
    font-weight: 600;
    color: alpha(@card_fg_color, 0.85);
}

.meter-val {
    font-size: 7.2pt;
    color: alpha(@card_fg_color, 0.65);
    font-family: monospace;
}

/* GNOME Adwaita Theme Meter Bars */
.cpu-bar trough {
    min-height: 5px;
    border-radius: 3px;
    background-color: rgba(0, 0, 0, 0.25);
    box-shadow: inset 0 1px 2px rgba(0, 0, 0, 0.3);
}
.cpu-bar progress {
    min-height: 5px;
    border-radius: 3px;
    background-color: #5b9bd5;
}

.ram-bar trough {
    min-height: 5px;
    border-radius: 3px;
    background-color: rgba(0, 0, 0, 0.25);
    box-shadow: inset 0 1px 2px rgba(0, 0, 0, 0.3);
}
.ram-bar progress {
    min-height: 5px;
    border-radius: 3px;
    background-color: #d0a557;
}

.storage-bar trough {
    min-height: 5px;
    border-radius: 3px;
    background-color: rgba(0, 0, 0, 0.25);
    box-shadow: inset 0 1px 2px rgba(0, 0, 0, 0.3);
}
.storage-bar progress {
    min-height: 5px;
    border-radius: 3px;
    background-color: #54d19b;
}

/* Micro-3D Telegram Incoming Instructions Card & Queue */
.sidebar-task-card,
.task-banner-card,
.task-banner-idle {
    background-color: #18181b;
    background-image: linear-gradient(to bottom, #1b1b1f, #161619);
    border: 1px solid rgba(255, 255, 255, 0.06);
    border-bottom-color: rgba(0, 0, 0, 0.40);
    border-radius: 8px;
    padding: 7px 9px;
    margin-bottom: 6px;
    box-shadow: inset 0 1px 0 0 rgba(255, 255, 255, 0.028), 0 1px 3px rgba(0, 0, 0, 0.24);
}

.task-badge {
    background-color: alpha(@card_fg_color, 0.08);
    color: @card_fg_color;
    border-radius: 6px;
    padding: 2px 7px;
    font-size: 7.5pt;
    font-weight: 700;
}

.task-banner-card .task-badge {
    background-color: alpha(@card_fg_color, 0.10);
    color: @card_fg_color;
    border: 1px solid alpha(@card_fg_color, 0.12);
}

.task-count-pill {
    background-color: alpha(@card_fg_color, 0.08);
    color: alpha(@card_fg_color, 0.7);
    border-radius: 6px;
    padding: 2px 6px;
    font-size: 7pt;
    font-weight: 700;
    margin-left: 2px;
}

.task-active-box {
    background-color: alpha(@card_fg_color, 0.04);
    border: 1px solid alpha(@card_fg_color, 0.08);
    border-radius: 8px;
    padding: 6px 8px;
    margin-top: 4px;
    margin-bottom: 3px;
}

.task-active-label {
    font-family: monospace;
    font-size: 7.5pt;
    font-weight: 700;
    color: @card_fg_color;
}

.task-queue-scroll {
    margin-top: 2px;
}

.task-queue-row {
    padding: 2px 4px;
    border-radius: 5px;
    margin-bottom: 2px;
    background-color: alpha(@card_fg_color, 0.03);
    border: 1px solid alpha(@card_fg_color, 0.05);
}

.task-queue-num {
    font-size: 6.8pt;
    font-weight: 800;
    color: alpha(@card_fg_color, 0.70);
    margin-right: 4px;
    font-family: monospace;
}

.task-queue-cmd {
    font-family: monospace;
    font-size: 7.2pt;
    color: @card_fg_color;
}

.task-queue-time {
    font-size: 6.5pt;
    color: alpha(@card_fg_color, 0.5);
    margin-left: 4px;
}

.task-queue-path {
    font-size: 6.2pt;
    font-weight: 700;
    color: alpha(@card_fg_color, 0.75);
    background-color: alpha(@card_fg_color, 0.08);
    border-radius: 4px;
    padding: 0 4px;
    margin-right: 4px;
    font-family: monospace;
}

.task-active-path {
    font-size: 6.8pt;
    color: alpha(@card_fg_color, 0.65);
    font-family: monospace;
    margin-top: 1px;
}

.sidebar-task-text {
    font-size: 8pt;
    color: alpha(@card_fg_color, 0.75);
    margin-top: 2px;
    margin-bottom: 2px;
}

.task-run-btn {
    padding: 1px 7px;
    font-size: 7.5pt;
    font-weight: 700;
    border-radius: 8px;
    min-height: 20px;
}

/* =========================================================================
   Terminal Playground Canvas (Main Working Area — Neutral Console Charcoal)
   ========================================================================= */
.terminal-canvas {
    background-color: #121212;
    border: 1px solid #252529;
    border-radius: 9px;
    margin: 6px 14px 0px 14px;
    box-shadow: none;
}

.terminal-canvas scrolledwindow,
.terminal-canvas viewport {
    background-color: #121212;
}

.terminal-header {
    background-color: #181818;
    border-bottom: 1px solid #262626;
    padding: 6px 12px;
}

.dot-red { color: #ef7a85; font-size: 7.5pt; margin-right: 3px; }
.dot-yellow { color: #d0a557; font-size: 7.5pt; margin-right: 3px; }
.dot-green { color: #54d19b; font-size: 7.5pt; margin-right: 8px; }

.term-title-text {
    font-size: 7.5pt;
    font-weight: 800;
    letter-spacing: 0.8px;
    color: #8e8e93;
}

.term-cwd-pill {
    background-color: #1f1f1f;
    border: 1px solid #2e2e2e;
    border-radius: 8px;
    padding: 1px 7px;
    font-family: monospace;
    font-size: 7.5pt;
    color: #54d19b;
}

.term-status-pill {
    background-color: rgba(84, 209, 155, 0.14);
    color: #54d19b;
    border-radius: 8px;
    padding: 1px 7px;
    font-size: 7.5pt;
    font-weight: 700;
}

.term-status-pill-running {
    background-color: rgba(205, 147, 9, 0.18);
    color: #d0a557;
    border-radius: 8px;
    padding: 1px 7px;
    font-size: 7.5pt;
    font-weight: 700;
}

.terminal-view,
textview.terminal-view,
textview.terminal-view text,
.terminal-view text {
    background-color: #121212;
    color: #ededed;
    line-height: 1.6;
    font-feature-settings: "calt" 1, "zero" 1;
    caret-color: #ededed;
}

textview.terminal-view selection,
.terminal-view selection {
    background-color: rgba(91, 124, 250, 0.32);
    color: #ffffff;
}

button.floating-collapse-btn {
    background-color: rgba(24, 24, 28, 0.94);
    background-image: linear-gradient(to bottom, #24262e, #1a1b20);
    border: 1px solid rgba(121, 183, 238, 0.42);
    border-radius: 14px;
    padding: 3px 11px;
    min-height: 24px;
    font-size: 8pt;
    font-weight: 700;
    color: #79b7ee;
    box-shadow: 0 3px 10px rgba(0, 0, 0, 0.45);
}

button.floating-collapse-btn:hover {
    background-color: #262b36;
    background-image: none;
    border-color: #79b7ee;
    color: #ffffff;
}

/* =========================================================================
   Bottom Input Dock (Neutral Console Input Bar)
   ========================================================================= */
.input-dock {
    background-color: #121212;
    border-top: 1px solid #242424;
    padding: 6px 14px 10px 14px;
    margin-bottom: 0px;
}

/* Ensure zero bottom margin/padding on all input dock sub-elements */
.input-dock > box,
.dock-pill-box,
.input-pill-box {
    margin-bottom: 0px;
    padding-bottom: 0px;
}

.input-pill-box {
    background-color: #181818;
    border: 1px solid #2b2b2b;
    border-radius: 12px;
    padding: 3px 6px 3px 8px;
    box-shadow: none;
    transition: border-color 150ms ease;
}

.input-pill-box:focus-within {
    border-color: #46464a;
    box-shadow: none;
}

/* =========================================================================
   Thematic Prompt Dock — pill entry, mode badge, send/stop, file pills
   ========================================================================= */
.dock-pill-entry {
    background-color: #161619;
    background-image: linear-gradient(to bottom, #151518, #19191c);
    border: 1px solid rgba(255, 255, 255, 0.065);
    border-bottom-color: rgba(255, 255, 255, 0.085);
    border-radius: 10px;
    padding: 3px 5px 3px 10px;
    min-height: 38px;
    box-shadow: inset 0 1px 3px rgba(0, 0, 0, 0.36), 0 1px 0 rgba(255, 255, 255, 0.025);
    transition: border-color 150ms ease, background-color 150ms ease;
}

.dock-pill-entry:focus-within {
    background-color: #18181b;
    background-image: linear-gradient(to bottom, #17171a, #1b1b1f);
    border-color: rgba(255, 255, 255, 0.13);
    box-shadow: inset 0 1px 3px rgba(0, 0, 0, 0.40), 0 0 0 1px rgba(255, 255, 255, 0.03);
}

.dock-pill-entry entry,
.dock-pill-entry entry.flat {
    background-color: transparent;
    background-image: none;
    border: none;
    box-shadow: none;
    outline: none;
    padding: 0px 6px;
    min-height: 34px;
    color: #ededed;
    caret-color: #ededed;
    font-size: 9pt;
}

.dock-pill-entry entry:focus,
.dock-pill-entry entry:focus-visible,
.dock-pill-entry entry.flat:focus,
.dock-pill-entry entry.flat:focus-visible {
    background-color: transparent;
    border: none;
    box-shadow: none;
    outline: none;
}

.dock-pill-entry entry placeholder,
.dock-pill-entry entry.flat placeholder {
    color: #71717a;
    font-style: normal;
}

button.mode-badge-btn,
.mode-badge-btn {
    background-color: #212125;
    background-image: linear-gradient(to bottom, #25252a, #1d1d21);
    border: 1px solid rgba(255, 255, 255, 0.075);
    border-bottom-color: rgba(0, 0, 0, 0.45);
    border-radius: 7px;
    padding: 5px 11px;
    min-height: 0;
    margin: 0;
    color: #ededed;
    box-shadow: inset 0 1px 0 0 rgba(255, 255, 255, 0.035), 0 1px 2px rgba(0, 0, 0, 0.26);
    transition: background-image 140ms ease, border-color 140ms ease;
}

button.mode-badge-btn:hover,
.mode-badge-btn:hover {
    background-color: #29292e;
    background-image: linear-gradient(to bottom, #2c2c32, #232328);
    border-color: rgba(255, 255, 255, 0.11);
    color: #ffffff;
}

button.mode-badge-btn label,
.mode-badge-btn label {
    font-size: 7.8pt;
    font-weight: 600;
    letter-spacing: 0.2px;
    color: inherit;
}

button.dock-attach-btn,
.dock-attach-btn {
    background-color: transparent;
    border: 1px solid transparent;
    color: #8e8e93;
    min-width: 26px;
    min-height: 26px;
    padding: 0px;
    border-radius: 8px;
}

button.dock-attach-btn:hover,
.dock-attach-btn:hover {
    background-color: #242424;
    border-color: #323232;
    color: #ffffff;
}

button.send-btn,
.send-btn {
    background-color: #ededed;
    background-image: none;
    border: 1px solid #ffffff;
    color: #111111;
    border-radius: 8px;
    min-width: 32px;
    min-height: 32px;
    padding: 0px;
    margin: 0px;
    box-shadow: none;
    transition: background-color 140ms ease;
}

button.send-btn:hover,
.send-btn:hover {
    background-color: #ffffff;
    box-shadow: none;
}

button.send-btn:active,
.send-btn:active {
    background-color: #d4d4d8;
    box-shadow: none;
}

button.stop-btn,
.stop-btn {
    background-color: rgba(239, 122, 133, 0.16);
    border: 1px solid rgba(239, 122, 133, 0.45);
    color: #ef7a85;
    border-radius: 9999px;
    min-width: 34px;
    min-height: 34px;
    padding: 0px;
    margin: 0px;
    box-shadow: 0 1px 3px rgba(239, 122, 133, 0.15);
    transition: background-color 140ms ease, box-shadow 140ms ease;
}

button.stop-btn:hover,
.stop-btn:hover {
    background-color: rgba(239, 122, 133, 0.30);
    color: #ffb3ba;
    box-shadow: 0 2px 5px rgba(239, 122, 133, 0.25);
}

.dock-pill-entry spinner {
    color: #5b9bd5;
    min-width: 20px;
    min-height: 20px;
}

.input-dock > box {
    margin-bottom: 0px;
}

.attached-flowbox,
.attached-flowbox > flowboxchild {
    background: transparent;
    border: none;
    padding: 0px;
    margin: 0px;
    outline: none;
}

.file-pill {
    background-color: rgba(255, 255, 255, 0.07);
    border: 1px solid rgba(255, 255, 255, 0.10);
    border-radius: 9999px;
    padding: 2px 4px 2px 8px;
    min-height: 22px;
}

.file-pill.file-pill-compact {
    padding: 1px 4px 1px 7px;
    min-height: 20px;
}

.file-pill-icon {
    color: rgba(255, 255, 255, 0.70);
}

.file-pill label {
    font-size: 7.4pt;
    color: rgba(255, 255, 255, 0.80);
}

.file-pill button,
.file-pill button.flat {
    min-width: 18px;
    min-height: 18px;
    padding: 0px;
    border-radius: 9999px;
    background-color: transparent;
    border: none;
    color: rgba(255, 255, 255, 0.55);
}

.file-pill button:hover,
.file-pill button.flat:hover {
    background-color: rgba(255, 255, 255, 0.10);
    color: #ffffff;
}

/* Execution Mode & Slash Commands Dropdown Button in Input Dock */
.mode-pill-btn {
    background-color: alpha(@accent_color, 0.09);
    border: 1px solid alpha(@accent_color, 0.22);
    border-radius: 9999px;
    padding: 2px 9px 2px 8px;
    margin: 1px 4px 1px 0px;
    font-size: 8.5pt;
    font-weight: 700;
    color: @accent_color;
    transition: all 140ms ease-in-out;
}

.mode-pill-btn:hover {
    background-color: alpha(@accent_color, 0.18);
    border-color: @accent_color;
}

.mode-pill-btn:active {
    background-color: alpha(@accent_color, 0.28);
}

/* Mode and Slash Commands Popover (Opaque Solid GNOME Dark Surface) */
popover.mode-popover,
.mode-popover {
    padding: 6px;
    background-color: transparent;
}

popover.mode-popover > contents,
.mode-popover > contents,
.mode-popover contents {
    background-color: #181818;
    background: #181818;
    color: #ededed;
    border: 1px solid #2c2c2c;
    border-radius: 12px;
    box-shadow: 0 14px 36px rgba(0, 0, 0, 0.65);
    padding: 6px;
}

.popover-root-box {
    background-color: #181818;
    border-radius: 10px;
    padding: 2px;
}

.popover-search {
    margin: 2px 4px 6px 4px;
    min-height: 32px;
}

.popover-section-title {
    font-size: 7.5pt;
    font-weight: 800;
    letter-spacing: 0.8px;
    color: alpha(@card_fg_color, 0.55);
    margin: 6px 6px 2px 6px;
}

.popover-group-box {
    background-color: alpha(@card_fg_color, 0.03);
    border: 1px solid alpha(@card_fg_color, 0.07);
    border-radius: 8px;
    padding: 3px;
}

.popover-row-btn {
    border-radius: 6px;
    padding: 5px 8px;
    transition: background-color 120ms ease;
}

.popover-row-btn:hover {
    background-color: alpha(@accent_color, 0.12);
}

.popover-row-title {
    font-size: 8.5pt;
    font-weight: 700;
    color: @card_fg_color;
}

.popover-row-desc {
    font-size: 7.5pt;
    color: alpha(@card_fg_color, 0.65);
}

.popover-row-icon {
    color: @accent_color;
    margin-right: 4px;
}

.popover-row-check {
    color: @accent_color;
}

.popover-badge {
    font-family: monospace;
    font-size: 8pt;
    font-weight: 700;
    color: @accent_color;
    background-color: alpha(@accent_color, 0.12);
    border-radius: 4px;
    padding: 1px 6px;
}

.term-prompt-symbol {
    color: @accent_color;
    font-family: monospace;
    font-weight: 700;
    font-size: 11pt;
    margin-right: 4px;
}

/* Ensure Gtk.Entry completely integrates with NO inner border, background, or outline */
entry.chat-entry,
entry.chat-entry.flat,
entry.chat-entry:focus,
entry.chat-entry:focus-within,
entry.chat-entry:active,
entry.chat-entry > text,
entry.chat-entry > text:focus,
entry.chat-entry > text > placeholder {
    background: none;
    background-color: transparent;
    border: none;
    border-width: 0px;
    border-color: transparent;
    border-style: none;
    box-shadow: none;
    outline: none;
    outline-width: 0px;
    font-size: 10.5pt;
    font-family: monospace;
    color: @card_fg_color;
    padding-top: 0;
    padding-bottom: 0;
    min-height: 28px;
}

.term-send-btn {
    background-color: @accent_bg_color;
    color: @accent_fg_color;
    border-radius: 9999px;
    min-width: 32px;
    min-height: 30px;
    padding: 0 8px;
    margin: 1px 2px;
    border: none;
    box-shadow: none;
    transition: all 150ms ease-in-out;
}

.term-send-btn:hover {
    background-color: alpha(@accent_bg_color, 0.88);
}

.term-send-btn:active {
    background-color: alpha(@accent_bg_color, 0.72);
}

.term-stop-btn {
    background-color: @destructive_bg_color;
    color: @destructive_fg_color;
    border-radius: 9999px;
    min-width: 32px;
    min-height: 30px;
    padding: 0 8px;
    margin: 1px 2px;
    border: none;
    box-shadow: none;
    transition: all 150ms ease-in-out;
}

.term-stop-btn:hover {
    background-color: alpha(@destructive_bg_color, 0.88);
}

.term-stop-btn:active {
    background-color: alpha(@destructive_bg_color, 0.72);
}

/* =========================================================================
   Top Panel — Neutral Charcoal Console HeaderBar
   ========================================================================= */
headerbar.minimal-top-panel,
.minimal-top-panel {
    min-height: 40px;
    padding-top: 5px;
    padding-bottom: 5px;
    padding-left: 12px;
    padding-right: 12px;
    background-color: #141414;
    border-bottom: 1px solid #242424;
    box-shadow: none;
}

headerbar.minimal-top-panel windowhandle,
headerbar.minimal-top-panel > windowhandle {
    min-height: 34px;
    padding-top: 2px;
    padding-bottom: 2px;
    background-color: transparent;
    background: transparent;
}

headerbar.minimal-top-panel windowhandle > box,
headerbar.minimal-top-panel > windowhandle > box {
    min-height: 34px;
    padding-top: 2px;
    padding-bottom: 2px;
}

headerbar.minimal-top-panel button,
headerbar.minimal-top-panel menubutton > button {
    min-height: 28px;
    min-width: 28px;
    padding: 0px 8px;
    margin: 0px;
}

headerbar.minimal-top-panel menubutton {
    min-height: 0px;
    min-width: 0px;
    padding: 0px;
    margin: 0px;
    background: transparent;
    border: none;
    box-shadow: none;
}

headerbar.minimal-top-panel windowcontrols {
    margin: 0px;
    padding: 0px;
    border-spacing: 4px;
}

headerbar.minimal-top-panel windowcontrols > button,
headerbar.minimal-top-panel windowcontrols button {
    min-height: 28px;
    min-width: 28px;
    padding: 0px;
    margin: 0px 2px;
    border-radius: 7px;
    background-color: #1c1c1f;
    background-image: linear-gradient(to bottom, #202024, #19191c);
    border: 1px solid rgba(255, 255, 255, 0.07);
    border-bottom-color: rgba(0, 0, 0, 0.44);
    color: #ededed;
    box-shadow: inset 0 1px 0 0 rgba(255, 255, 255, 0.032), 0 1px 2px rgba(0, 0, 0, 0.24);
}

headerbar.minimal-top-panel windowcontrols > button:hover,
headerbar.minimal-top-panel windowcontrols button:hover {
    background-color: #252529;
    background-image: linear-gradient(to bottom, #28282d, #202024);
    border-color: rgba(255, 255, 255, 0.11);
    color: #ffffff;
}

headerbar.minimal-top-panel windowcontrols > button.close:hover,
headerbar.minimal-top-panel windowcontrols button.close:hover {
    background-color: rgba(239, 122, 133, 0.22);
    background-image: none;
    border-color: rgba(239, 122, 133, 0.42);
    color: #ffb3ba;
}

headerbar.minimal-top-panel windowcontrols > button > image,
headerbar.minimal-top-panel windowcontrols button > image {
    background-color: transparent;
    background-image: none;
    border: none;
    box-shadow: none;
    border-radius: 0px;
    margin: 0px;
    padding: 0px;
    min-width: 16px;
    min-height: 16px;
    color: inherit;
}

/* Brand button: clicking logo toggles Assistant Sidebar (completely borderless clean logo) */
headerbar.minimal-top-panel button.top-panel-brand-btn,
headerbar button.top-panel-brand-btn,
button.top-panel-brand-btn,
.top-panel-brand-btn {
    background: none;
    background-color: transparent;
    border: none;
    border-width: 0;
    outline: none;
    box-shadow: none;
    padding: 0px 4px;
    margin: 0px 4px 0px 0px;
    min-height: 32px;
    min-width: 32px;
    border-radius: 6px;
    transition: background-color 140ms ease, opacity 140ms ease;
}

headerbar.minimal-top-panel button.top-panel-brand-btn:hover,
headerbar button.top-panel-brand-btn:hover,
button.top-panel-brand-btn:hover,
.top-panel-brand-btn:hover {
    background-color: rgba(255, 255, 255, 0.08);
    border: none;
    border-width: 0;
    outline: none;
    box-shadow: none;
}

headerbar.minimal-top-panel button.top-panel-brand-btn:focus,
headerbar button.top-panel-brand-btn:focus,
button.top-panel-brand-btn:focus {
    outline: none;
    box-shadow: none;
    border: none;
}

headerbar.minimal-top-panel button.top-panel-brand-btn:active,
headerbar button.top-panel-brand-btn:active,
button.top-panel-brand-btn:active,
.top-panel-brand-btn:active {
    background-color: rgba(255, 255, 255, 0.14);
    border: none;
    border-width: 0;
    outline: none;
    box-shadow: none;
}

/* Brand block: logo */
.top-panel-center-widget {
    padding: 0px;
    border: none;
    box-shadow: none;
    border-radius: 0px;
}

.top-panel-software-logo {
    border: none;
    border-width: 0;
    box-shadow: none;
    outline: none;
    padding: 0px;
}

.top-panel-title-box {
    padding: 0px;
}

.top-panel-main-title {
    font-size: 9.2pt;
    font-weight: 800;
    color: @headerbar_fg_color;
    letter-spacing: 0.3px;
    line-height: 1.1;
}

.top-panel-sub-path {
    font-size: 6.8pt;
    font-family: "Source Code Pro", "Fira Code", monospace;
    color: alpha(@card_fg_color, 0.58);
    letter-spacing: 0.2px;
    line-height: 1.1;
}

/* MadCoder watermark — line-art SVG, subtle bottom-right corner branding */
.madcoder-watermark {
    opacity: 0.55;
    margin-right: 14px;
    margin-bottom: 0px;
    margin-top: 0px;
    margin-left: 0px;
}

/* Top-panel account switcher (subtle micro-3D shading) */
headerbar.minimal-top-panel button.top-panel-account-btn,
headerbar button.top-panel-account-btn,
button.top-panel-account-btn,
.top-panel-account-btn {
    background-color: #1c1c1f;
    background-image: linear-gradient(to bottom, #202024, #19191c);
    border: 1px solid rgba(255, 255, 255, 0.07);
    border-bottom-color: rgba(0, 0, 0, 0.44);
    border-radius: 7px;
    padding: 0px 10px;
    margin: 0px 2px;
    min-height: 28px;
    color: #ededed;
    box-shadow: inset 0 1px 0 0 rgba(255, 255, 255, 0.032), 0 1px 2px rgba(0, 0, 0, 0.24);
    transition: background-image 140ms ease, border-color 140ms ease;
}

headerbar.minimal-top-panel button.top-panel-account-btn:hover,
headerbar button.top-panel-account-btn:hover,
button.top-panel-account-btn:hover,
.top-panel-account-btn:hover {
    background-color: #252529;
    background-image: linear-gradient(to bottom, #28282d, #202024);
    border-color: rgba(255, 255, 255, 0.11);
}

headerbar.minimal-top-panel .top-panel-account-email,
headerbar .top-panel-account-email,
label.top-panel-account-email,
.top-panel-account-email {
    font-size: 8.5pt;
    font-weight: 600;
    color: alpha(@card_fg_color, 0.90);
}

.top-panel-account-icon {
    color: alpha(@accent_color, 0.90);
}

.top-panel-account-chev {
    color: alpha(@card_fg_color, 0.40);
    margin-left: 2px;
}


.top-panel-files-btn,
button.top-panel-files-btn {
    min-height: 24px;
    padding: 1px 8px;
    border-radius: 7px;
    margin: 1px 2px;
    background-color: #222222;
    border: 1px solid #323232;
    color: #ededed;
    box-shadow: none;
    transition: all 130ms cubic-bezier(0.25, 0.1, 0.25, 1);
}

.top-panel-files-btn:hover,
button.top-panel-files-btn:hover {
    background-color: #2b2b2b;
    border-color: #424242;
    color: #ffffff;
    box-shadow: none;
}

.top-panel-files-btn:active,
.top-panel-files-btn:checked,
button.top-panel-files-btn:active,
button.top-panel-files-btn:checked {
    background-color: #2c2c2c;
    border-color: #4a4a4e;
    color: #ffffff;
    box-shadow: none;
}

.top-panel-files-label {
    font-size: 7.6pt;
    font-weight: 600;
}

menubutton.top-panel-icon-btn {
    background: transparent;
    background-image: none;
    border: none;
    box-shadow: none;
    padding: 0px;
    margin: 0px;
}

button.top-panel-icon-btn,
headerbar.minimal-top-panel menubutton.top-panel-icon-btn > button {
    min-width: 28px;
    min-height: 28px;
    padding: 0px;
    border-radius: 7px;
    margin: 0px 2px;
    background-color: #1c1c1f;
    background-image: linear-gradient(to bottom, #202024, #19191c);
    border: 1px solid rgba(255, 255, 255, 0.07);
    border-bottom-color: rgba(0, 0, 0, 0.44);
    color: #ededed;
    box-shadow: inset 0 1px 0 0 rgba(255, 255, 255, 0.032), 0 1px 2px rgba(0, 0, 0, 0.24);
    outline: none;
    transition: background-image 130ms ease, border-color 130ms ease, color 130ms ease;
}

button.top-panel-icon-btn:hover,
headerbar.minimal-top-panel menubutton.top-panel-icon-btn > button:hover {
    background-color: #252529;
    background-image: linear-gradient(to bottom, #28282d, #202024);
    border-color: rgba(255, 255, 255, 0.11);
    color: #ffffff;
}

button.top-panel-icon-btn:active,
button.top-panel-icon-btn:checked,
headerbar.minimal-top-panel menubutton.top-panel-icon-btn > button:active,
headerbar.minimal-top-panel menubutton.top-panel-icon-btn > button:checked {
    background-color: #18181a;
    background-image: none;
    border-color: rgba(255, 255, 255, 0.10);
    color: #ffffff;
}

/* Consolidated top-panel dropdown: every icon action lives in one popover as
   a full-width [icon] [label] row (GNOME app-menu style). */
.popover.header-actions-popover {
    padding: 4px;
}

.menu-row-btn,
button.menu-row-btn {
    min-height: 30px;
    min-width: 190px;
    padding: 4px 8px;
    border-radius: 8px;
    background-color: transparent;
    border: none;
    outline: none;
    box-shadow: none;
    color: @sidebar_fg_color;
    transition: background-color 120ms ease, color 120ms ease;
}

.menu-row-btn:hover,
button.menu-row-btn:hover {
    background-color: alpha(@sidebar_fg_color, 0.10);
    color: @sidebar_fg_color;
}

.menu-row-btn:active,
button.menu-row-btn:active {
    background-color: alpha(@sidebar_fg_color, 0.16);
    color: @sidebar_fg_color;
}

.menu-row-btn:checked,
button.menu-row-btn:checked {
    background-color: alpha(@accent_color, 0.18);
    color: @accent_color;
}

.menu-row-btn image {
    color: alpha(@sidebar_fg_color, 0.75);
}

.menu-row-btn:checked image {
    color: @accent_color;
}

.telegram-small-btn,
button.telegram-small-btn {
    min-width: 30px;
    min-height: 30px;
    padding: 0px;
    border-radius: 9px;
    margin: 2px 3px;
    background-color: @card_bg_color;
    border: 1px solid alpha(@card_fg_color, 0.08);
    color: @card_fg_color;
    box-shadow: 0 1px 3px rgba(0, 0, 0, 0.12), 0 1px 1px rgba(0, 0, 0, 0.06);
    outline: none;
    transition: all 130ms cubic-bezier(0.25, 0.1, 0.25, 1);
}

.telegram-small-btn:hover,
button.telegram-small-btn:hover {
    background-color: alpha(@card_fg_color, 0.09);
    border-color: alpha(@card_fg_color, 0.16);
    color: #ffffff;
    box-shadow: 0 2px 5px rgba(0, 0, 0, 0.16);
}

.telegram-small-btn:active,
button.telegram-small-btn:active {
    background-color: alpha(@card_fg_color, 0.14);
    border-color: alpha(@card_fg_color, 0.22);
    outline: none;
    box-shadow: inset 0 1px 2px rgba(0, 0, 0, 0.22);
}

.telegram-small-btn:focus,
.telegram-small-btn:focus-visible,
button.telegram-small-btn:focus,
button.telegram-small-btn:focus-visible {
    outline: none;
    box-shadow: none;
    border-color: alpha(#5b9bd5, 0.40);
}

.telegram-btn-active,
button.telegram-btn-active {
    background-color: @card_bg_color;
    border: 1px solid alpha(#5b9bd5, 0.38);
    box-shadow: 0 1px 4px rgba(91, 155, 213, 0.18), 0 1px 2px rgba(0, 0, 0, 0.06);
}

.telegram-btn-active:hover,
button.telegram-btn-active:hover {
    background-color: alpha(#5b9bd5, 0.12);
    border-color: #5b9bd5;
    box-shadow: 0 2px 6px rgba(91, 155, 213, 0.25);
}

.telegram-status-text {
    font-size: 8.5pt;
    font-weight: 600;
    color: @headerbar_fg_color;
}

.voice-small-btn,
button.voice-small-btn {
    min-width: 30px;
    min-height: 30px;
    padding: 0px;
    border-radius: 9px;
    margin: 2px 3px;
    background-color: @card_bg_color;
    border: 1px solid alpha(@card_fg_color, 0.08);
    color: @card_fg_color;
    box-shadow: 0 1px 3px rgba(0, 0, 0, 0.12), 0 1px 1px rgba(0, 0, 0, 0.06);
    outline: none;
    transition: all 130ms cubic-bezier(0.25, 0.1, 0.25, 1);
}

.voice-small-btn:hover,
button.voice-small-btn:hover {
    background-color: alpha(#79b7ee, 0.10);
    border-color: alpha(#79b7ee, 0.35);
    color: #79b7ee;
    box-shadow: 0 2px 5px rgba(121, 183, 238, 0.16);
}

.voice-btn-active,
button.voice-btn-active {
    background-color: @card_bg_color;
    border: 1px solid alpha(#79b7ee, 0.50);
    color: #79b7ee;
    box-shadow: 0 1px 6px rgba(121, 183, 238, 0.22), 0 1px 2px rgba(0, 0, 0, 0.06);
}

.voice-btn-active:hover,
button.voice-btn-active:hover {
    background-color: alpha(#79b7ee, 0.15);
    border-color: #79b7ee;
    box-shadow: 0 2px 8px rgba(121, 183, 238, 0.35);
}

/* =========================================================================
   Left Sidebar Terminal Session Tabs (Matching System Hardware Box Style)
   ========================================================================= */
.sessions-3d-card {
    background-color: @card_bg_color;
    border: 1px solid alpha(@card_fg_color, 0.08);
    border-radius: 12px;
    padding: 8px 10px;
    margin-bottom: 8px;
    box-shadow: 0 1px 4px rgba(0, 0, 0, 0.11), 0 1px 2px rgba(0, 0, 0, 0.06);
}

.sidebar-session-tab {
    background-color: alpha(@card_fg_color, 0.04);
    border: none;
    border-radius: 8px;
    padding: 4px 8px;
    margin: 2px 0;
    transition: all 120ms ease;
}

.sidebar-session-tab:hover {
    background-color: alpha(@card_fg_color, 0.08);
    border: none;
}

.sidebar-session-tab-active {
    background-color: alpha(@card_fg_color, 0.10);
    border: none;
    box-shadow: none;
}

.sidebar-session-tab-active:hover {
    background-color: alpha(@card_fg_color, 0.14);
    border: none;
}

.sidebar-session-title {
    font-size: 8pt;
    font-weight: 600;
    color: @card_fg_color;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
}

.sidebar-session-tab-active .sidebar-session-title {
    color: #ffffff;
    font-weight: 700;
}

.sidebar-session-badge {
    font-size: 7.2pt;
    font-weight: 700;
    color: #54d19b;
    background-color: rgba(84, 209, 155, 0.14);
    border: 1px solid rgba(84, 209, 155, 0.28);
    border-radius: 6px;
    padding: 2px 6px;
    margin-right: 2px;
}

.sidebar-session-close {
    padding: 2px 4px;
    border-radius: 4px;
    opacity: 0.5;
    min-height: 18px;
    min-width: 18px;
    color: alpha(@card_fg_color, 0.5);
}

.sidebar-session-close:hover {
    opacity: 1.0;
    background-color: rgba(239, 122, 133, 0.20);
    color: #ef7a85;
}

/* =========================================================================
   File Explorer Pane (Neutral Console Charcoal)
   ========================================================================= */
.vscode-explorer-pane {
    background-color: #141414;
    border-right: 1px solid #242424;
    min-width: 210px;
}

.vscode-explorer-pane scrolledwindow,
.vscode-explorer-pane viewport {
    background-color: #141414;
}

.vscode-explorer-header {
    background-color: #181818;
    border-bottom: 1px solid #262626;
    padding: 6px 10px;
}

.vscode-explorer-title {
    font-size: 7.5pt;
    font-weight: 700;
    letter-spacing: 0.7px;
    color: #8e8e93;
    font-family: system-ui, sans-serif;
}

.vscode-explorer-icon-btn {
    padding: 2px 4px;
    min-width: 22px;
    min-height: 22px;
    border-radius: 6px;
    color: #a1a1aa;
}

.vscode-explorer-icon-btn:hover {
    color: #ffffff;
    background-color: #242424;
}

.vscode-robot-banner {
    background-color: #181818;
    border-bottom: 1px solid #242424;
    padding: 4px 10px;
    transition: all 200ms ease;
}

.vscode-explorer-pane.vscode-explorer-compact-header .vscode-robot-banner {
    border-top: 1px solid #242424;
}

.vscode-robot-banner-active {
    background-color: rgba(208, 165, 87, 0.14);
    border-bottom: 1px solid rgba(208, 165, 87, 0.35);
}

.vscode-robot-status {
    font-size: 7.2pt;
    font-weight: 600;
    color: #a1a1aa;
    font-family: monospace;
}

.vscode-tree-container {
    background-color: #141414;
    padding: 4px 0px;
}

.vscode-tree-row {
    padding: 3px 8px;
    border-radius: 6px;
    margin: 1px 4px;
    border: 1px solid transparent;
    transition: background-color 120ms ease, border-color 120ms ease;
}

.vscode-tree-row:hover {
    background-color: #1e1e1e;
}

.vscode-row-selected {
    background-color: #242424;
    border: 1px solid #363636;
}

.vscode-row-cut {
    opacity: 0.55;
}

.vscode-context-menu {
    padding: 4px;
}

.vscode-context-btn {
    padding: 5px 10px;
    border-radius: 6px;
}

.vscode-row-active-agent {
    background-color: rgba(91, 155, 213, 0.22);
    border-left: 3px solid #5b9bd5;
}

.vscode-row-active-checking {
    background: linear-gradient(90deg, rgba(91, 155, 213, 0.35), rgba(91, 155, 213, 0.08));
    border-left: 3px solid #5b9bd5;
}

.vscode-row-active-updating,
.vscode-row-active-editing {
    background: linear-gradient(90deg, rgba(208, 165, 87, 0.35), rgba(208, 165, 87, 0.08));
    border-left: 3px solid #d0a557;
}

.vscode-row-active-writing,
.vscode-row-active-creating {
    background: linear-gradient(90deg, rgba(84, 209, 155, 0.35), rgba(84, 209, 155, 0.08));
    border-left: 3px solid #54d19b;
}

.vscode-item-name-active {
    font-weight: 800;
    color: #ffffff;
}

.vscode-badge-robot-checking {
    background-color: rgba(91, 155, 213, 0.22);
    color: #5b9bd5;
    border: 1px solid rgba(91, 155, 213, 0.45);
    border-radius: 6px;
    padding: 1px 7px;
    font-size: 7.2pt;
    font-weight: 700;
    font-family: monospace;
}

.vscode-badge-robot-updating,
.vscode-badge-robot-editing {
    background-color: rgba(208, 165, 87, 0.22);
    color: #d0a557;
    border: 1px solid rgba(208, 165, 87, 0.45);
    border-radius: 6px;
    padding: 1px 7px;
    font-size: 7.2pt;
    font-weight: 700;
    font-family: monospace;
}

.vscode-badge-robot-writing,
.vscode-badge-robot-creating {
    background-color: rgba(84, 209, 155, 0.22);
    color: #54d19b;
    border: 1px solid rgba(84, 209, 155, 0.45);
    border-radius: 6px;
    padding: 1px 7px;
    font-size: 7.2pt;
    font-weight: 700;
    font-family: monospace;
}

.vscode-folder-active-ancestor {
    background-color: rgba(91, 155, 213, 0.08);
    border-left: 2px solid rgba(91, 155, 213, 0.5);
}

.vscode-chev-icon {
    font-size: 7.5pt;
    color: rgba(255, 255, 255, 0.45);
    min-width: 10px;
}

.vscode-item-name {
    color: #d7e1f0;
}

.vscode-folder-icon {
    color: #9bb7d4;
}

.vscode-file-icon {
    color: #9ca3af;
}

.vscode-tree-row:hover .vscode-folder-icon,
.vscode-row-selected .vscode-folder-icon {
    color: #c5dcf3;
}

.vscode-tree-row:hover .vscode-file-icon,
.vscode-row-selected .vscode-file-icon {
    color: #ededed;
}

.vscode-folder-active-ancestor .vscode-folder-icon,
.vscode-row-active-agent .vscode-folder-icon,
.vscode-row-active-agent .vscode-file-icon,
.vscode-icon-active {
    color: #ffffff;
}

.vscode-row-active-checking .vscode-icon-active {
    color: #5b9bd5;
}

.vscode-row-active-updating .vscode-icon-active,
.vscode-row-active-editing .vscode-icon-active {
    color: #d0a557;
}

.vscode-row-active-writing .vscode-icon-active,
.vscode-row-active-creating .vscode-icon-active {
    color: #54d19b;
}

.vscode-robot-icon {
    color: #a1a1aa;
}

.vscode-robot-banner-active .vscode-robot-icon {
    color: #d0a557;
}

.vscode-badge-robot-icon {
    color: inherit;
}

.vscode-badge-mod {
    background-color: rgba(224, 185, 104, 0.22);
    color: #e0b968;
    border-radius: 4px;
    padding: 0px 5px;
    font-size: 7pt;
    font-weight: 700;
}

.vscode-badge-new {
    background-color: rgba(84, 209, 155, 0.22);
    color: #54d19b;
    border-radius: 4px;
    padding: 0px 5px;
    font-size: 7pt;
    font-weight: 700;
}

.vscode-badge-robot {
    font-size: 8pt;
}

.vscode-robot-banner-emoji {
    font-size: 11pt;
    margin-right: 2px;
}

.vscode-badge-robot-emoji {
    font-size: 8.5pt;
    margin-right: 1px;
}

.vscode-badge-robot-box {
    background-color: rgba(91, 155, 213, 0.20);
    border: 1px solid rgba(91, 155, 213, 0.45);
    border-radius: 6px;
    padding: 1px 5px;
}

.vscode-badge-robot-text {
    font-size: 7.2pt;
    font-weight: 700;
    font-family: monospace;
}

.vscode-badge-robot-active {
    background-color: rgba(91, 155, 213, 0.25);
    color: #5b9bd5;
    border-radius: 6px;
    padding: 1px 6px;
    font-size: 7pt;
    font-weight: 700;
    font-family: monospace;
}

.editor-breadcrumb-icon {
    margin-right: 3px;
}

.session-card-icon {
    margin-right: 2px;
}

/* =========================================================================
   Code Editor Styled Terminal
   ========================================================================= */
.editor-breadcrumb-bar {
    background-color: #141414;
    border-bottom: 1px solid #242424;
    padding: 3px 12px;
}

.editor-breadcrumb-text {
    font-family: monospace;
    font-size: 7.8pt;
    color: #a1a1aa;
}

.editor-breadcrumb-stats {
    font-family: monospace;
    font-size: 7.5pt;
    color: #71717a;
}

.terminal-editor-statusbar {
    background-color: #141414;
    border-top: 1px solid #242424;
    padding: 2px 12px;
}

.editor-statusbar-text {
    font-family: monospace;
    font-size: 7.2pt;
    color: #71717a;
}

.session-explorer-toggle-btn {
    padding: 2px 8px;
    font-size: 8pt;
    font-weight: 600;
    border-radius: 6px;
    margin-right: 6px;
    color: #ededed;
    background-color: #222222;
    border: 1px solid #323232;
}

.session-explorer-toggle-btn:hover {
    background-color: #2b2b2b;
    border-color: #424242;
}

/* =========================================================================
   Live Code / File Display Pane & Typing Animation
   ========================================================================= */
.agent-code-viewer,
.agent-code-viewer scrolledwindow,
.agent-code-viewer viewport,
.code-viewer-scrolled,
.code-viewer-scrolled viewport,
.code-viewer-text,
textview.code-viewer-text,
textview.code-viewer-text text,
.code-viewer-text text,
textview.code-viewer-text gutter,
textview.code-viewer-text gutter > *,
textview.code-viewer-text gutter line-numbers {
    background-color: #121212;
}

.agent-code-viewer {
    border-left: 1px solid #242424;
    border-radius: 0px;
    margin: 0px;
    box-shadow: none;
}

textview.code-viewer-text gutter,
textview.code-viewer-text gutter > * {
    color: #52525b;
}

.code-viewer-header {
    opacity: 0;
    min-height: 0px;
    padding: 0px;
    margin: 0px;
}

.code-viewer-filename {
    font-size: 8.5pt;
    font-weight: 700;
    color: #ffffff;
}

.code-viewer-subpath {
    font-size: 7.2pt;
    color: alpha(#cbd5e1, 0.55);
    font-family: monospace;
    margin-top: 1px;
}

.code-viewer-status-pill {
    font-size: 7.2pt;
    font-weight: 700;
    color: #5b9bd5;
    background-color: rgba(91, 155, 213, 0.16);
    border: 1px solid rgba(91, 155, 213, 0.35);
    border-radius: 6px;
    padding: 2px 7px;
    margin-left: 8px;
}

.code-viewer-status-pill.status-writing {
    color: #54d19b;
    background-color: rgba(84, 209, 155, 0.16);
    border-color: rgba(84, 209, 155, 0.35);
}

.code-viewer-btn {
    padding: 2px 5px;
    min-height: 22px;
    min-width: 22px;
    border-radius: 6px;
    color: alpha(@card_fg_color, 0.7);
}

.code-viewer-btn:hover {
    color: #ffffff;
    background-color: rgba(255, 255, 255, 0.1);
}

.code-viewer-text,
textview.code-viewer-text,
textview.code-viewer-text text,
.code-viewer-text text {
    color: #d7e1f0;
    padding: 8px 10px;
}

/* File Import Fetcher & Attached Files */
.term-fetch-btn {
    padding: 3px 6px;
    border-radius: 8px;
    color: alpha(@card_fg_color, 0.75);
}

.term-fetch-btn:hover {
    color: #5b9bd5;
    background-color: rgba(91, 155, 213, 0.15);
}

.attached-files-container {
    padding: 4px 14px 2px 14px;
}

.attached-file-chip {
    background-color: rgba(91, 155, 213, 0.14);
    border: 1px solid rgba(91, 155, 213, 0.35);
    border-radius: 8px;
    padding: 2px 7px;
}

.attached-file-chip-name {
    font-size: 7.5pt;
    font-weight: 600;
    color: #5b9bd5;
    font-family: monospace;
}

.attached-file-chip-close {
    padding: 0px 3px;
    min-height: 14px;
    min-width: 14px;
    border-radius: 4px;
    color: alpha(#5b9bd5, 0.7);
}

.attached-file-chip-close:hover {
    color: #ef7a85;
    background-color: rgba(239, 122, 133, 0.2);
}

/* Sidebar Running Session Badge */
.sidebar-session-badge {
    font-size: 6.8pt;
    font-weight: 700;
    color: #54d19b;
    background-color: rgba(84, 209, 155, 0.16);
    border: 1px solid rgba(84, 209, 155, 0.35);
    border-radius: 4px;
    padding: 1px 4px;
    margin-right: 4px;
}

/* Google Antigravity Multi-Account Top Switcher (System Hardware Box Thematic Style) */
.account-small-btn,
menubutton.account-small-btn,
menubutton.account-small-btn > button,
menubutton.account-small-btn button {
    min-width: 30px;
    min-height: 30px;
    padding: 0px;
    border-radius: 9px;
    margin: 2px 3px;
    background-color: @card_bg_color;
    border: 1px solid alpha(@card_fg_color, 0.08);
    color: @card_fg_color;
    box-shadow: 0 1px 3px rgba(0, 0, 0, 0.12), 0 1px 1px rgba(0, 0, 0, 0.06);
    outline: none;
    transition: all 130ms cubic-bezier(0.25, 0.1, 0.25, 1);
}

.account-small-btn:hover,
menubutton.account-small-btn:hover,
menubutton.account-small-btn > button:hover,
menubutton.account-small-btn button:hover {
    background-color: alpha(@card_fg_color, 0.09);
    border-color: alpha(@card_fg_color, 0.16);
    color: #ffffff;
    box-shadow: 0 2px 5px rgba(0, 0, 0, 0.16);
}

.account-small-btn:active,
.account-small-btn:checked,
menubutton.account-small-btn:active,
menubutton.account-small-btn:checked,
menubutton.account-small-btn > button:active,
menubutton.account-small-btn > button:checked,
menubutton.account-small-btn button:active,
menubutton.account-small-btn button:checked {
    background-color: alpha(@card_fg_color, 0.14);
    border-color: alpha(@card_fg_color, 0.22);
    box-shadow: inset 0 1px 2px rgba(0, 0, 0, 0.22);
    outline: none;
}

.account-small-btn:focus,
.account-small-btn:focus-visible,
menubutton.account-small-btn:focus,
menubutton.account-small-btn:focus-visible,
menubutton.account-small-btn > button:focus,
menubutton.account-small-btn > button:focus-visible,
menubutton.account-small-btn button:focus,
menubutton.account-small-btn button:focus-visible {
    outline: none;
    box-shadow: none;
    border-color: alpha(#5b9bd5, 0.40);
}

.account-btn-active,
menubutton.account-btn-active > button,
menubutton.account-btn-active button {
    background-color: @card_bg_color;
    border: 1px solid alpha(#5b9bd5, 0.38);
    box-shadow: 0 1px 4px rgba(91, 155, 213, 0.18), 0 1px 2px rgba(0, 0, 0, 0.06);
}

.account-btn-active:hover,
menubutton.account-btn-active > button:hover,
menubutton.account-btn-active button:hover {
    background-color: alpha(#5b9bd5, 0.12);
    border-color: #5b9bd5;
    box-shadow: 0 2px 6px rgba(91, 155, 213, 0.25);
}

.account-btn-quota,
menubutton.account-btn-quota > button {
    background-color: @card_bg_color;
    border: 1px solid alpha(@card_fg_color, 0.12);
    box-shadow: 0 1px 2px rgba(0, 0, 0, 0.06);
    color: @headerbar_fg_color;
}

.account-btn-quota:hover,
menubutton.account-btn-quota > button:hover {
    background-color: alpha(@card_fg_color, 0.08);
    border-color: alpha(#5b9bd5, 0.35);
    box-shadow: 0 1px 4px rgba(0, 0, 0, 0.12);
}

.top-status-dot-active {
    min-width: 6px;
    min-height: 6px;
    border-radius: 3px;
    background-color: #54d19b;
    box-shadow: 0 0 3px rgba(84, 209, 155, 0.85);
    margin: 1px;
}

.top-status-dot-quota {
    min-width: 6px;
    min-height: 6px;
    border-radius: 3px;
    background-color: #d0a557;
    box-shadow: 0 0 3px rgba(208, 165, 87, 0.85);
    margin: 1px;
}

.account-dot-active {
    color: #54d19b;
    font-size: 8pt;
}

.account-status-text {
    font-size: 8.5pt;
    font-weight: 600;
    color: @headerbar_fg_color;
}

.account-status-quota {
    font-size: 8.5pt;
    font-weight: 700;
    color: #d0a557;
}

.account-arrow {
    font-size: 7.5pt;
    color: alpha(@headerbar_fg_color, 0.6);
}

/* Merged Top Switcher Popover (Thematic System Hardware Box Style) */
.account-popover {
    padding: 6px;
}

.account-popover-box {
    background-color: @card_bg_color;
    border: 1px solid alpha(@card_fg_color, 0.08);
    border-radius: 12px;
    padding: 10px 12px;
    min-width: 330px;
    box-shadow: 0 4px 16px rgba(0, 0, 0, 0.25);
}

.account-popover-title {
    font-size: 7.5pt;
    font-weight: 800;
    letter-spacing: 0.8px;
    color: alpha(@card_fg_color, 0.75);
}

.account-popover-sub {
    font-size: 7.2pt;
    color: alpha(@card_fg_color, 0.45);
}

.account-row-btn,
button.account-row-btn {
    padding: 6px 10px;
    border-radius: 8px;
    margin: 2px 0;
    background-color: alpha(@card_fg_color, 0.04);
    border: 1px solid alpha(@card_fg_color, 0.08);
    box-shadow: 0 1px 2px rgba(0, 0, 0, 0.06);
    outline: none;
    transition: all 120ms ease;
}

.account-row-btn:hover,
button.account-row-btn:hover {
    background-color: alpha(@card_fg_color, 0.08);
    border-color: alpha(#5b9bd5, 0.45);
}

.account-row-btn:focus,
.account-row-btn:focus-visible,
button.account-row-btn:focus,
button.account-row-btn:focus-visible {
    outline: none;
    box-shadow: none;
    border-color: alpha(#5b9bd5, 0.40);
}

.account-row-btn.active-row,
button.account-row-btn.active-row {
    background-color: alpha(#5b9bd5, 0.14);
    border-color: #5b9bd5;
    box-shadow: 0 1px 3px rgba(91, 155, 213, 0.20);
}

.account-switch-hint {
    font-size: 7.5pt;
    font-weight: 700;
    color: #5b9bd5;
    padding: 1px 6px;
    border-radius: 4px;
    background-color: rgba(91, 155, 213, 0.12);
}

.account-switch-btn {
    font-size: 7.5pt;
    font-weight: 700;
    padding: 3px 9px;
    border-radius: 6px;
    background-color: #5b9bd5;
    color: #ffffff;
}

.account-switch-btn:hover {
    background-color: #4a86c8;
}

.account-manage-btn,
button.account-manage-btn {
    padding: 5px 10px;
    border-radius: 8px;
    font-size: 8pt;
    font-weight: 600;
    margin-top: 4px;
    background-color: alpha(@card_fg_color, 0.04);
    border: 1px solid alpha(@card_fg_color, 0.08);
    color: alpha(@card_fg_color, 0.80);
    box-shadow: 0 1px 2px rgba(0, 0, 0, 0.06);
    outline: none;
    transition: all 120ms ease;
}

.account-manage-btn:hover,
button.account-manage-btn:hover {
    background-color: alpha(@card_fg_color, 0.09);
    border-color: alpha(@card_fg_color, 0.16);
    color: @card_fg_color;
}

.account-manage-btn:focus,
.account-manage-btn:focus-visible,
button.account-manage-btn:focus,
button.account-manage-btn:focus-visible {
    outline: none;
    box-shadow: none;
    border-color: alpha(@card_fg_color, 0.16);
}

.model-limit-badge {
    font-size: 7.8pt;
    font-weight: 600;
    color: #e6be6a;
    background-color: #1c1c1f;
    background-image: none;
    border: 1px solid rgba(208, 165, 87, 0.28);
    border-radius: 6px;
    padding: 4px 10px;
    min-height: 18px;
    box-shadow: none;
}

.model-free-badge {
    font-size: 7.8pt;
    font-weight: 600;
    color: #62d6a3;
    background-color: #1c1c1f;
    background-image: none;
    border: 1px solid rgba(84, 209, 155, 0.26);
    border-radius: 6px;
    padding: 4px 10px;
    min-height: 18px;
    box-shadow: none;
}

.model-pro-badge {
    font-size: 7.8pt;
    font-weight: 600;
    color: #8abdf0;
    background-color: #1c1c1f;
    background-image: none;
    border: 1px solid rgba(121, 183, 238, 0.26);
    border-radius: 6px;
    padding: 4px 10px;
    min-height: 18px;
    box-shadow: none;
}

.model-quota-ok-badge {
    font-size: 7.8pt;
    font-weight: 600;
    color: #62d6a3;
    background-color: #1c1c1f;
    background-image: none;
    border: 1px solid rgba(84, 209, 155, 0.26);
    border-radius: 6px;
    padding: 4px 10px;
    min-height: 18px;
    box-shadow: none;
}

.model-quota-low-badge {
    font-size: 7.8pt;
    font-weight: 600;
    color: #f5b942;
    background-color: #1c1c1f;
    background-image: none;
    border: 1px solid rgba(245, 185, 66, 0.30);
    border-radius: 6px;
    padding: 4px 10px;
    min-height: 18px;
    box-shadow: none;
}

.model-quota-exhausted-badge {
    font-size: 7.8pt;
    font-weight: 600;
    color: #ef7a85;
    background-color: #1c1c1f;
    background-image: none;
    border: 1px solid rgba(239, 122, 133, 0.32);
    border-radius: 6px;
    padding: 4px 10px;
    min-height: 18px;
    box-shadow: none;
}

.sidebar-model-limit-pill {
    font-size: 7.0pt;
    font-weight: 700;
    color: #54d19b;
    background-color: rgba(84, 209, 155, 0.12);
    border-radius: 4px;
    padding: 1px 5px;
}

.sidebar-model-limit-low {
    color: #f5b942;
    background-color: rgba(245, 185, 66, 0.14);
}

.sidebar-model-limit-err {
    color: #ef7a85;
    background-color: rgba(239, 122, 133, 0.16);
}

/* GNOME Theme Animated Cursor */
.agent-cursor-pulse {
    font-weight: 900;
    color: #ffffff;
    background-color: #5b9bd5;
    border-radius: 3px;
    padding: 1px 4px;
}

.quota-warning-banner {
    background-color: rgba(205, 147, 9, 0.14);
    border: 1px solid rgba(205, 147, 9, 0.45);
    border-radius: 8px;
    padding: 8px 12px;
    margin: 6px 0;
}

/* Picture-in-Picture (PiP) Floating Live Stream Terminal */
.pip-terminal-card {
    background-color: #18181b;
    background-image: linear-gradient(to bottom, #1c1c20, #151518);
    border: 1px solid rgba(255, 255, 255, 0.085);
    border-bottom-color: rgba(0, 0, 0, 0.55);
    border-radius: 10px;
    box-shadow: inset 0 1px 0 0 rgba(255, 255, 255, 0.04), 0 12px 28px rgba(0, 0, 0, 0.48), 0 2px 6px rgba(0, 0, 0, 0.28);
    min-width: 280px;
    min-height: 190px;
}
.pip-terminal-card-minimized {
    min-height: 42px;
    min-width: 240px;
}
.pip-terminal-card-minimized .pip-header {
    border-bottom: none;
    border-radius: 10px;
}
.pip-header {
    padding: 7px 10px 6px 10px;
    background-color: #1d1d21;
    background-image: linear-gradient(to bottom, #212126, #1a1a1e);
    border-bottom: 1px solid rgba(0, 0, 0, 0.45);
    box-shadow: inset 0 -1px 0 0 rgba(255, 255, 255, 0.04);
    border-top-left-radius: 10px;
    border-top-right-radius: 10px;
}
.pip-live-badge {
    font-size: 8pt;
    font-weight: 700;
    color: #5b9bd5;
    letter-spacing: 0.5px;
}
.pip-status-badge {
    font-size: 7.5pt;
    color: alpha(@card_fg_color, 0.70);
}
.pip-header-btn {
    min-height: 22px;
    min-width: 22px;
    padding: 2px 4px;
    border-radius: 4px;
    color: alpha(@card_fg_color, 0.70);
}
.pip-header-btn:hover {
    color: #ffffff;
    background-color: alpha(@card_fg_color, 0.12);
}
.pip-stream-view {
    font-family: monospace;
    font-size: 8pt;
    background-color: #121212;
    color: #ededed;
    padding: 6px 8px;
}
.pip-input-pill {
    background-color: #131316;
    background-image: linear-gradient(to bottom, #121215, #16161a);
    border: 1px solid rgba(255, 255, 255, 0.075);
    border-radius: 8px;
    padding: 2px 4px 2px 8px;
    min-height: 32px;
    box-shadow: inset 0 1px 2px rgba(0, 0, 0, 0.40);
}
.pip-input-pill:focus-within {
    border-color: rgba(121, 183, 238, 0.45);
    background-color: #16161a;
}
.pip-input-pill entry,
.pip-input-pill entry.flat {
    background-color: transparent;
    background-image: none;
    border: none;
    box-shadow: none;
    outline: none;
    padding: 0px 4px;
    min-height: 26px;
    color: #ededed;
    caret-color: #ededed;
    font-size: 8.5pt;
}
.pip-input-pill entry placeholder {
    color: #71717a;
}
button.pip-send-btn,
.pip-send-btn {
    background-color: #ededed;
    background-image: none;
    border: 1px solid #ffffff;
    color: #111111;
    border-radius: 7px;
    min-width: 26px;
    min-height: 26px;
    padding: 0px;
}
button.pip-send-btn:hover,
.pip-send-btn:hover {
    background-color: #ffffff;
}
button.pip-attach-btn,
.pip-attach-btn {
    background-color: transparent;
    border: 1px solid transparent;
    color: #8e8e93;
    min-width: 24px;
    min-height: 24px;
    padding: 0px;
    border-radius: 6px;
}
button.pip-attach-btn:hover,
.pip-attach-btn:hover {
    background-color: rgba(255, 255, 255, 0.08);
    color: #ffffff;
}
button.pip-stop-btn,
.pip-stop-btn {
    background-color: rgba(239, 122, 133, 0.16);
    border: 1px solid rgba(239, 122, 133, 0.45);
    color: #ef7a85;
    border-radius: 9999px;
    min-width: 26px;
    min-height: 26px;
    padding: 0px;
}
button.pip-stop-btn:hover,
.pip-stop-btn:hover {
    background-color: rgba(239, 122, 133, 0.30);
    color: #ffb3ba;
}
.pip-dragging,
.pip-resizing {
    opacity: 0.94;
    border-color: rgba(121, 183, 238, 0.35);
    box-shadow: 0 4px 14px rgba(0, 0, 0, 0.40);
}

/* =========================================================================
   Reorderable Workspace Layout & Mouse Dragging Styles
   ========================================================================= */

.workspace-3way-paned {
    background-color: transparent;
}

.section-drag-pane {
    background-color: #121212;
    transition: all 180ms ease;
}

.section-drag-header {
    background-color: #181818;
    border-bottom: 1px solid #262626;
    box-shadow: none;
    padding: 5px 10px 5px 8px;
    min-height: 32px;
}

.section-drag-header.section-drag-header-compact {
    background-color: rgba(24, 24, 28, 0.94);
    background-image: linear-gradient(to bottom, rgba(34, 34, 39, 0.96), rgba(24, 24, 28, 0.94));
    border: 1px solid rgba(255, 255, 255, 0.09);
    border-bottom-color: rgba(0, 0, 0, 0.48);
    border-radius: 9px;
    padding: 3px 8px;
    min-height: 28px;
    margin-top: 6px;
    margin-bottom: 0px;
    box-shadow: inset 0 1px 0 0 rgba(255, 255, 255, 0.04), 0 4px 12px rgba(0, 0, 0, 0.42);
}

.section-header-dock {
    background: transparent;
}

.section-pull-handle {
    min-width: 44px;
    min-height: 6px;
    padding: 2px 6px;
    margin-top: 0px;
    background-color: rgba(24, 24, 28, 0.90);
    border: 1px solid rgba(255, 255, 255, 0.10);
    border-top: none;
    border-radius: 0px 0px 8px 8px;
    box-shadow: 0 3px 8px rgba(0, 0, 0, 0.36);
    transition: background-color 140ms ease, border-color 140ms ease, min-width 140ms ease;
}

.section-pull-handle:hover {
    background-color: rgba(34, 34, 40, 0.96);
    border-color: rgba(121, 183, 238, 0.45);
}

.section-pull-handle.section-pull-handle-open {
    min-width: 36px;
    min-height: 4px;
    padding: 2px 5px;
    margin-top: 3px;
    border-top: 1px solid rgba(255, 255, 255, 0.09);
    border-radius: 999px;
}

.section-pull-bar {
    min-width: 24px;
    min-height: 3px;
    border-radius: 999px;
    background-color: rgba(237, 237, 237, 0.36);
    transition: background-color 140ms ease, min-width 140ms ease;
}

.section-pull-handle:hover .section-pull-bar,
.section-pull-handle.section-pull-handle-open .section-pull-bar {
    background-color: #79b7ee;
    min-width: 28px;
}

.section-drag-handle {
    color: #71717a;
    padding: 2px 4px;
    border-radius: 4px;
    transition: color 150ms ease, background-color 150ms ease;
}

.section-drag-handle:hover {
    color: #ededed;
    background-color: #262626;
}

.section-header-icon {
    color: #a1a1aa;
    margin-right: 2px;
}

.section-drag-title {
    font-size: 11px;
    font-weight: 600;
    letter-spacing: 0.3px;
    color: #ededed;
}

.section-reorder-controls {
    margin-left: 6px;
}

.section-reorder-btn {
    min-width: 22px;
    min-height: 22px;
    padding: 2px 6px;
    border-radius: 6px;
    font-size: 10px;
    color: #a1a1aa;
    background-color: #222222;
    border: 1px solid #323232;
    transition: all 140ms ease;
}

.section-reorder-btn:hover {
    color: #ffffff;
    background-color: #2b2b2b;
    border-color: #424242;
}

.section-reorder-btn:active {
    background-color: #333333;
    border-color: #4d4d4d;
}

.section-reorder-btn:disabled {
    opacity: 0.25;
}

.section-is-dragging {
    opacity: 0.72;
    outline: 2px dashed #5b9bd5;
    outline-offset: -2px;
}

.drop-indicator-left {
    box-shadow: inset 3px 0 0 0 #5b9bd5;
    background-color: rgba(91, 155, 213, 0.05);
}

.drop-indicator-right {
    box-shadow: inset -3px 0 0 0 #5b9bd5;
    background-color: rgba(91, 155, 213, 0.05);
}

.drop-indicator-top {
    box-shadow: inset 0 3px 0 0 #5b9bd5;
    background-color: rgba(91, 155, 213, 0.05);
}

.drop-indicator-bottom {
    box-shadow: inset 0 -3px 0 0 #5b9bd5;
    background-color: rgba(91, 155, 213, 0.05);
}

.drop-preview-overlay {
    background-color: rgba(91, 155, 213, 0.14);
    border: 2px dashed rgba(121, 183, 238, 0.85);
    border-radius: 10px;
}

.drop-preview-pill {
    background-color: rgba(20, 26, 36, 0.94);
    color: #eaf3ff;
    border: 1px solid rgba(121, 183, 238, 0.55);
    border-radius: 999px;
    padding: 4px 12px;
    font-size: 11px;
    font-weight: 700;
    box-shadow: 0 4px 14px rgba(0, 0, 0, 0.45);
}

.drag-ghost-pill {
    background-color: rgba(24, 28, 38, 0.96);
    color: #eaf3ff;
    border: 1px solid rgba(121, 183, 238, 0.72);
    border-radius: 9px;
    padding: 5px 11px;
    box-shadow: 0 8px 20px rgba(0, 0, 0, 0.52);
}

.workspace-layout-preset-btn {
    padding: 6px 10px;
    border-radius: 8px;
}

.workspace-layout-glyph {
    font-family: monospace;
    font-size: 10px;
    color: #79b7ee;
    background-color: rgba(91, 155, 213, 0.10);
    border: 1px solid rgba(91, 155, 213, 0.25);
    border-radius: 5px;
    padding: 2px 6px;
}
"""


_typography_provider = None


def generate_typography_css(settings: dict = None) -> str:
    """Generates dynamic CSS rules based on active typography settings."""
    try:
        from core.settings import settings_manager, DEFAULT_SETTINGS
        if settings is None:
            settings = settings_manager.get_all()
        d_typo = DEFAULT_SETTINGS["typography"]
    except Exception:
        settings = {}
        d_typo = {
            "terminal": {"font_family": "Fira Code", "font_size": 10.0},
            "code_viewer": {"font_family": "JetBrains Mono", "font_size": 9.0},
            "file_explorer": {"font_family": "Fira Code", "font_size": 8.5},
            "ui": {"font_family": "system-ui", "font_size": 9.5},
        }

    typo = settings.get("typography", {}) if isinstance(settings, dict) else {}
    term = typo.get("terminal", d_typo["terminal"])
    code = typo.get("code_viewer", d_typo["code_viewer"])
    file_exp = typo.get("file_explorer", d_typo["file_explorer"])
    ui_cfg = typo.get("ui", d_typo["ui"])

    term_fam = term.get("font_family", d_typo["terminal"]["font_family"])
    term_sz = term.get("font_size", d_typo["terminal"]["font_size"])

    code_fam = code.get("font_family", d_typo["code_viewer"]["font_family"])
    code_sz = code.get("font_size", d_typo["code_viewer"]["font_size"])

    file_fam = file_exp.get("font_family", d_typo["file_explorer"]["font_family"])
    file_sz = file_exp.get("font_size", d_typo["file_explorer"]["font_size"])

    ui_fam = ui_cfg.get("font_family", d_typo["ui"]["font_family"])
    ui_sz = ui_cfg.get("font_size", d_typo["ui"]["font_size"])

    return f"""
/* =========================================================================
   Dynamic User-Customized Typography (Terminal, Code View, Files, UI)
   ========================================================================= */

/* 1. General UI Typography
   NOTE: only element selectors here. Label/class selectors are intentionally
   left out so the design system in CUSTOM_CSS (session cards, top panel,
   section headers) keeps control of its own font sizes — font-family still
   inherits from window/button for every child widget. */
window,
.chat-window,
headerbar,
dialog,
popover,
button,
entry {{
    font-family: "{ui_fam}", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    font-size: {ui_sz}pt;
}}

/* 2. Interactive Terminal Output Typography */
.terminal-view,
textview.terminal-view,
textview.terminal-view text,
.pip-stream-view,
textview.pip-stream-view,
textview.pip-stream-view text {{
    font-family: "{term_fam}", "Fira Code", "JetBrains Mono", "Cascadia Code", "Source Code Pro", "Adwaita Mono", monospace;
    font-size: {term_sz}pt;
    line-height: 1.55;
    font-feature-settings: "calt" 1, "zero" 1;
}}

/* 3. Code & File Viewer Typography */
.code-viewer-text,
textview.code-viewer-text,
textview.code-viewer-text text {{
    font-family: "{code_fam}", "JetBrains Mono", monospace;
    font-size: {code_sz}pt;
}}

/* 4. Directory File Structure Typography */
.vscode-explorer-pane label,
.vscode-tree-container label,
.vscode-tree-row label,
.vscode-item-name,
label.vscode-item-name {{
    font-family: "{file_fam}", "Source Code Pro", monospace;
    font-size: {file_sz}pt;
}}
"""


def apply_typography_settings(settings: dict = None) -> Gtk.CssProvider:
    """Applies dynamic typography CSS to the active GDK display with user priority."""
    global _typography_provider
    display = Gdk.Display.get_default()
    if not display:
        return None

    dynamic_css = generate_typography_css(settings)

    if _typography_provider is not None:
        try:
            Gtk.StyleContext.remove_provider_for_display(display, _typography_provider)
        except Exception:
            pass

    _typography_provider = Gtk.CssProvider()
    _typography_provider.load_from_string(dynamic_css)
    Gtk.StyleContext.add_provider_for_display(
        display,
        _typography_provider,
        Gtk.STYLE_PROVIDER_PRIORITY_USER,
    )

    # Instantly trigger layout recalculation across all active application windows
    try:
        app = Gtk.Application.get_default()
        if app:
            for win in app.get_windows():
                win.queue_resize()
                win.queue_draw()
    except Exception:
        pass

    return _typography_provider


def load_custom_css() -> Gtk.CssProvider:
    """Loads and registers CUSTOM_CSS with the default GDK display."""
    if Adw is not None:
        try:
            Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
        except Exception:
            pass
    css_provider = Gtk.CssProvider()
    css_provider.load_from_string(CUSTOM_CSS)
    display = Gdk.Display.get_default()
    if display:
        Gtk.StyleContext.add_provider_for_display(
            display,
            css_provider,
            Gtk.STYLE_PROVIDER_PRIORITY_USER,
        )
        try:
            apply_typography_settings()
        except Exception as e:
            print(f"[CSS] Failed to apply typography settings: {e}")
    return css_provider
