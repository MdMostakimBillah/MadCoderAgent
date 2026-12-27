#!/usr/bin/env python3
"""
core.autodev - Autonomous Web Dev, Helium CDP Testing & Self-Healing Orchestration
==================================================================================
Provides unified intent routing, prompt augmentation for `agy` autonomous loops,
and diagnostic report formatting for Helium CDP inspections.
"""

import re
from pathlib import Path
from typing import Any, Dict, List

BASE_DIR = Path(__file__).resolve().parent.parent
HELIUM_HELPER_PATH = str(BASE_DIR / "helium_helper.py")

# Action verbs indicating the user wants code creation, debugging, fixing, or multi-step testing
_AGENT_ACTION_RE = re.compile(
    r"\b("
    r"fix|solve|repair|debug|patch|refactor|resolve|"
    r"create|build|make|write|generate|develop|implement|update|edit|modify|"
    r"auto|autofix|automate|verify|"
    r"find\s+(?:the\s+)?(?:problem|problems|bug|bugs|error|errors|issue|issues)|"
    r"(?:and|then)\s+(?:test|check|fix|solve|verify|debug|run|inspect)|"
    r"run\s+(?:the\s+)?(?:app|server|site|page|project|code)|"
    r"start\s+(?:the\s+)?(?:app|server|site|page|project)"
    r")\b",
    re.IGNORECASE,
)

# Cues indicating web / browser / UI testing involvement
_WEB_BROWSER_CUE_RE = re.compile(
    r"(?:"
    r"https?://|localhost(?::\d+)?|127\.0\.0\.1(?::\d+)?|"
    r"\b(?:browser|helium|cdp|webpage|web\s+page|web\s+app|webapp|website|site|url|page|"
    r"frontend|html|css|dom|react|vite|next\.?js|vue|svelte|flask|django|fastapi|express|"
    r"console|table|button|form|image|img|ui|server|app)\b"
    r")",
    re.IGNORECASE,
)

_VERIFY_OR_BUILD_CUE_RE = re.compile(
    r"\b("
    r"test|check|inspect|open|run|start|launch|create|build|make|write|"
    r"fix|solve|debug|repair|problem|problems|error|errors|bug|bugs|issue|issues|"
    r"broken|not\s+showing|not\s+working|not\s+loading|fail|failing|verify|auto|autofix"
    r")\b",
    re.IGNORECASE,
)


def should_route_to_agent_over_browser(raw_text: str) -> bool:
    """
    Determines whether a URL-containing command like
    `open http://localhost:5173 and test find problem then fix`
    should run through the autonomous `agy` agent rather than a simple browser open.
    """
    text = (raw_text or "").strip()
    if not text:
        return False

    lower = text.lower()
    if lower.startswith("/autofix"):
        return True

    if lower.startswith("/browser ") or lower.startswith("/helium "):
        rest = text.split(None, 1)[1] if len(text.split(None, 1)) > 1 else ""
        return bool(_AGENT_ACTION_RE.search(rest))

    if _AGENT_ACTION_RE.search(text):
        return True

    # e.g. "test http://localhost:5173" or "inspect http://localhost:5173" with extra instructions
    parts = text.split()
    if len(parts) > 3:
        return True
    return False


def needs_autonomous_browser_workflow(prompt: str) -> bool:
    """
    Returns True when a user instruction should be augmented with the
    Autonomous Helium CDP create -> run -> inspect -> test -> fix loop.
    """
    text = (prompt or "").strip()
    if not text:
        return False
    lower = text.lower()
    if lower.startswith("/autofix") or lower.startswith("/webtest"):
        return True
    has_web = bool(_WEB_BROWSER_CUE_RE.search(text))
    has_action = bool(_VERIFY_OR_BUILD_CUE_RE.search(text))
    return has_web and has_action


def strip_autodev_slash_prefix(prompt: str) -> str:
    """Strips `/autofix`, `/webtest`, or `/browser autofix` prefix while keeping the core user request."""
    text = (prompt or "").strip()
    m = re.match(r"^/(?:autofix|webtest|browser\s+autofix|helium\s+autofix)\b(.*)$", text, re.IGNORECASE | re.DOTALL)
    if m:
        rem = (m.group(1) or "").strip()
        return rem or "Inspect the project in the current workspace, run it, open in Helium browser, test for problems, and fix any issues automatically."
    return text


def augment_prompt_for_autodev(prompt: str, cwd: str) -> str:
    """
    Wraps a web/browser/test/fix instruction with exact non-blocking server
    and Helium CDP diagnostic instructions for `agy` autonomous execution.
    """
    clean_prompt = strip_autodev_slash_prefix(prompt)
    if not needs_autonomous_browser_workflow(prompt):
        return clean_prompt

    return (
        f"{clean_prompt}\n\n"
        "[AUTONOMOUS DEV + HELIUM CDP TEST-FIND-FIX PROTOCOL]\n"
        f"Active Workspace: {cwd}\n"
        f"Helium CDP Diagnostic Tool: python3 {HELIUM_HELPER_PATH}\n"
        "Follow this end-to-end autonomous loop until everything passes with zero errors:\n"
        "1. CREATE / INSPECT CODE: Inspect existing project files or create the requested application code in the workspace.\n"
        "2. RUN APP / SERVER NON-BLOCKING: If the page/app requires a local server (e.g. Vite, Next, React, Flask, FastAPI, Node, Python http.server) and is not already listening, start it detached in the background with output logged to `/tmp/agy_dev_server.log` (`nohup <cmd> > /tmp/agy_dev_server.log 2>&1 < /dev/null &`) so your shell tool never hangs. Then wait for the URL using:\n"
        f"   python3 {HELIUM_HELPER_PATH} wait <url> --timeout 20\n"
        "   If it fails to bind or respond, read `/tmp/agy_dev_server.log`, fix startup errors, and retry.\n"
        "3. OPEN & INSPECT IN HELIUM (CDP): Run:\n"
        f"   python3 {HELIUM_HELPER_PATH} inspect <url> --wait 3.0 --screenshot /tmp/helium_inspect.png\n"
        "   Review the JSON report carefully for:\n"
        "   - `errors` (console.error, uncaught Runtime exceptions, browser log errors)\n"
        "   - `network_errors` (HTTP >= 400 responses, failed API/asset/image loads)\n"
        "   - `dom_issues` (blank body, empty #root/#app, broken <img> tags, horizontal overflow, visible error banners)\n"
        "   - `dom` (`tables`, `buttons`, `inputs`, `bodySnippet`)\n"
        "   You can also inspect `/tmp/helium_inspect.png` with `read_file` if visual verification is helpful.\n"
        "4. INTERACTIVE TESTING: Exercise key UI flows on the open Helium tab using:\n"
        f"   python3 {HELIUM_HELPER_PATH} type \"<css_or_name>\" \"<value>\"\n"
        f"   python3 {HELIUM_HELPER_PATH} click \"<css_or_button_text>\" --wait 2.0\n"
        f"   python3 {HELIUM_HELPER_PATH} eval \"<js_expression>\"\n"
        "5. DIAGNOSE & FIX LOOP: Whenever any code, server, console, network, DOM, image, or functional issue is found, edit/fix the source files, rebuild/restart the server if needed, and RE-RUN `inspect` + interactive tests in Helium until `has_problems` is false and every feature works.\n"
        "6. REPORT: Summarize created/modified files, the URL tested in Helium, all problems discovered, fixes applied, and final clean test verification."
    )


def format_helium_report_for_terminal(report: Dict[str, Any], opened_via: str = "Helium (CDP)") -> str:
    """Formats a HeliumController.inspect_website() report for terminal display."""
    lines: List[str] = []
    lines.append(f"  URL        : {report.get('url', '')}")
    if report.get("title"):
        lines.append(f"  Title      : {report.get('title')}")
    lines.append(f"  Browser    : {opened_via}")
    lines.append(f"  Status     : {report.get('status', 'ok')}")
    if report.get("summary"):
        lines.append(f"  Diagnostic : {report.get('summary')}")

    errors = report.get("errors") or []
    net_errors = report.get("network_errors") or []
    dom_issues = report.get("dom_issues") or []
    warnings = report.get("warnings") or []

    if errors:
        lines.append(f"  Console/JS Errors ({len(errors)}):")
        for e in errors[:6]:
            lines.append(f"    • [{e.get('type', 'error')}] {str(e.get('text', ''))[:140]}")
    if net_errors:
        lines.append(f"  Network Errors ({len(net_errors)}):")
        for n in net_errors[:6]:
            detail = f"HTTP {n['status']}" if n.get("status") else n.get("errorText", "failed")
            lines.append(f"    • {detail} — {str(n.get('url', ''))[:120]}")
    if dom_issues:
        lines.append(f"  DOM Issues ({len(dom_issues)}):")
        for d in dom_issues[:6]:
            lines.append(f"    • {d[:140]}")
    if warnings and not (errors or net_errors or dom_issues):
        lines.append(f"  Warnings   : {len(warnings)}")
    if report.get("screenshot"):
        lines.append(f"  Screenshot : {report['screenshot']}")

    return "\n".join(lines) + "\n"
