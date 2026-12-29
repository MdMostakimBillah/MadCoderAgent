"""
Core package for Antigravity Agent & Assistant.
Provides centralized config, safe decorators, icon management, task management,
account management, instruction engine, and telegram integration.
"""

from core.config import (
    BASE_DIR,
    DATA_DIR,
    PROJECT_DIR,
    ENV_FILE,
    TASKS_FILE,
    STATE_FILE,
    OFFSET_FILE,
    ASSETS_DIR,
    LOGO_PATH,
    BUILTIN_MODELS,
    AVAILABLE_MODELS,
    AVAILABLE_MODES,
    SLASH_COMMANDS,
    get_data_dir,
    is_appimage_mode,
    get_extended_env,
    get_allowed_user_ids,
    format_relative_time,
    sync_available_models,
    get_available_models,
    refresh_builtin_models_from_agy,
)
from core.custom_models import (
    custom_models_manager,
    CustomModelManager,
    SUPPORTED_PROVIDERS,
)
from core.model_limits import (
    model_limit_fetcher,
    ModelLimitFetcher,
)
from core.decorators import (
    safe_call,
    measure_time,
    debounce,
    require_authorized_user,
    glib_idle,
    ttl_cache,
    retry,
)
from core.icons import KoraIconManager, SystemIconManager
from core.tasks import (
    TelegramTaskManager,
    task_manager,
    record_task_for_desktop,
    mark_task_status,
)
from core.telegram_service import TelegramService
from core.accounts import AntigravityAccountManager
from core.engine import InstructionEngine
from core.settings import (
    settings_manager,
    FONT_FAMILIES_MONO,
    FONT_FAMILIES_UI,
)
from core.autodev import (
    should_route_to_agent_over_browser,
    needs_autonomous_browser_workflow,
    augment_prompt_for_autodev,
    format_helium_report_for_terminal,
)
from core.post_edit_verify import (
    detect_project_type,
    run_post_edit_verification,
    extract_modified_files,
    should_auto_verify,
    format_verify_result_for_terminal,
    build_fix_prompt,
    VerifyResult,
    MAX_FIX_ITERATIONS,
)
from core.runner import (
    build_agy_args,
    parse_step,
    run_shell_command,
    kill_process_safely,
    clean_val,
    ToolAction,
    ParsedTranscriptStep,
)

__all__ = [
    "BASE_DIR",
    "DATA_DIR",
    "PROJECT_DIR",
    "get_data_dir",
    "is_appimage_mode",
    "ENV_FILE",
    "TASKS_FILE",
    "STATE_FILE",
    "OFFSET_FILE",
    "ASSETS_DIR",
    "LOGO_PATH",
    "BUILTIN_MODELS",
    "AVAILABLE_MODELS",
    "AVAILABLE_MODES",
    "SLASH_COMMANDS",
    "get_extended_env",
    "get_allowed_user_ids",
    "format_relative_time",
    "sync_available_models",
    "get_available_models",
    "refresh_builtin_models_from_agy",
    "custom_models_manager",
    "CustomModelManager",
    "SUPPORTED_PROVIDERS",
    "model_limit_fetcher",
    "ModelLimitFetcher",
    "safe_call",
    "measure_time",
    "debounce",
    "require_authorized_user",
    "glib_idle",
    "ttl_cache",
    "retry",
    "KoraIconManager",
    "SystemIconManager",
    "TelegramTaskManager",
    "task_manager",
    "record_task_for_desktop",
    "mark_task_status",
    "TelegramService",
    "AntigravityAccountManager",
    "InstructionEngine",
    "settings_manager",
    "FONT_FAMILIES_MONO",
    "FONT_FAMILIES_UI",
    "build_agy_args",
    "parse_step",
    "run_shell_command",
    "kill_process_safely",
    "clean_val",
    "ToolAction",
    "ParsedTranscriptStep",
    "should_route_to_agent_over_browser",
    "needs_autonomous_browser_workflow",
    "augment_prompt_for_autodev",
    "format_helium_report_for_terminal",
    "detect_project_type",
    "run_post_edit_verification",
    "extract_modified_files",
    "should_auto_verify",
    "format_verify_result_for_terminal",
    "build_fix_prompt",
    "VerifyResult",
    "MAX_FIX_ITERATIONS",
]
