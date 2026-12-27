"""
ui package for Antigravity Agent & Assistant.
Provides styling, session tab data models, dialogs, floating picture-in-picture
terminal cards, live code viewer, and file system explorer.
"""

try:
    from ui.css import CUSTOM_CSS, load_custom_css
    from ui.session_tab import SessionTab
    from ui.dialogs import AccountManagerDialog, ModelSelectorDialog, AddCustomModelDialog, TelegramConfigDialog, SettingsDialog
    from ui.pip_terminal import PipTerminalCard
    from ui.code_viewer import AgentCodeViewer
    from ui.explorer import VSCodeExplorerView
    from ui.terminal_renderer import TerminalRenderer
    from ui.popovers import (
        create_mode_popover,
        create_voice_popover,
        create_account_popover,
        create_workspace_layout_popover,
    )
    from ui.task_banner import TelegramTaskBanner
    from ui.input_dock import InputDock
    from ui.sidebar import AssistantSidebar
except (ImportError, ModuleNotFoundError):
    CUSTOM_CSS = ""
    def load_custom_css(*args, **kwargs): pass
    SessionTab = None
    AccountManagerDialog = None
    ModelSelectorDialog = None
    TelegramConfigDialog = None
    SettingsDialog = None
    PipTerminalCard = None
    AgentCodeViewer = None
    VSCodeExplorerView = None
    TerminalRenderer = None
    create_mode_popover = None
    create_voice_popover = None
    create_account_popover = None
    create_workspace_layout_popover = None
    TelegramTaskBanner = None
    InputDock = None
    AssistantSidebar = None

__all__ = [
    "CUSTOM_CSS",
    "load_custom_css",
    "SessionTab",
    "AccountManagerDialog",
    "ModelSelectorDialog",
    "TelegramConfigDialog",
    "SettingsDialog",
    "PipTerminalCard",
    "AgentCodeViewer",
    "VSCodeExplorerView",
    "TerminalRenderer",
    "create_mode_popover",
    "create_voice_popover",
    "create_account_popover",
    "create_workspace_layout_popover",
    "TelegramTaskBanner",
    "InputDock",
    "AssistantSidebar",
]
