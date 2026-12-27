#!/usr/bin/env python3
"""
core.post_edit_verify - Automatic Post-Edit Project Verification & Self-Healing
================================================================================
After the agy agent creates/edits/removes/adds files in a project, this module:
1. Detects the project type (Python, Node/React/Vite, Flask/FastAPI, static HTML, etc.)
2. Runs the appropriate test/build/lint commands
3. Collects all errors, warnings, and failures
4. Builds a focused follow-up fix prompt for the agent
5. Optionally launches the app and inspects it via Helium CDP

The pipeline runs automatically after each agent turn that modifies files,
creating a continuous create → test → fix loop until the project passes cleanly.
"""

import json
import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from core.config import get_extended_env

# Maximum iterations to prevent infinite fix loops
MAX_FIX_ITERATIONS = 5

# File extensions the agent typically modifies
_CODE_EXTENSIONS = {
    ".py", ".js", ".jsx", ".ts", ".tsx", ".vue", ".svelte",
    ".html", ".css", ".scss", ".json", ".yaml", ".yml",
    ".sh", ".bash", ".go", ".rs", ".java", ".kt", ".rb",
    ".c", ".cpp", ".h", ".hpp",
}


@dataclass
class VerifyResult:
    """Holds the result of a post-edit verification run."""
    project_type: str = ""
    tests_ran: List[str] = field(default_factory=list)
    passed: bool = True
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    files_modified: List[str] = field(default_factory=list)
    server_url: str = ""
    browser_problems: List[str] = field(default_factory=list)
    fix_prompt: str = ""
    iteration: int = 0
    elapsed: float = 0.0

    @property
    def has_problems(self) -> bool:
        return bool(self.errors) or bool(self.browser_problems)

    def summary(self) -> str:
        lines = [f"Project Type: {self.project_type}"]
        if self.tests_ran:
            lines.append(f"Tests Run: {', '.join(self.tests_ran)}")
        lines.append(f"Status: {'PASS ✓' if self.passed else 'FAIL ✗'}")
        if self.errors:
            lines.append(f"Errors ({len(self.errors)}):")
            for e in self.errors[:10]:
                lines.append(f"  • {e[:200]}")
        if self.warnings:
            lines.append(f"Warnings ({len(self.warnings)}):")
            for w in self.warnings[:5]:
                lines.append(f"  • {w[:200]}")
        if self.browser_problems:
            lines.append(f"Browser Issues ({len(self.browser_problems)}):")
            for b in self.browser_problems[:5]:
                lines.append(f"  • {b[:200]}")
        if self.elapsed:
            lines.append(f"Time: {self.elapsed:.1f}s")
        return "\n".join(lines)


def detect_project_type(cwd: str) -> Dict[str, Any]:
    """
    Detects the project type and available test/build commands
    by inspecting files in the working directory.
    """
    info: Dict[str, Any] = {
        "type": "unknown",
        "has_tests": False,
        "test_cmd": "",
        "build_cmd": "",
        "lint_cmd": "",
        "server_cmd": "",
        "server_url": "",
        "files": [],
    }

    cwd_path = Path(cwd)

    # Collect relevant project files
    pkg_json = cwd_path / "package.json"
    pyproject = cwd_path / "pyproject.toml"
    setup_py = cwd_path / "setup.py"
    requirements = cwd_path / "requirements.txt"
    cargo_toml = cwd_path / "Cargo.toml"
    go_mod = cwd_path / "go.mod"
    makefile = cwd_path / "Makefile"
    index_html = cwd_path / "index.html"
    vite_config = cwd_path / "vite.config.ts"
    vite_config_js = cwd_path / "vite.config.js"
    next_config = cwd_path / "next.config.js"
    next_config_mjs = cwd_path / "next.config.mjs"

    # === Node.js / React / Vue / Vite / Next.js ===
    if pkg_json.exists():
        try:
            with open(pkg_json, "r") as f:
                pkg = json.load(f)
            scripts = pkg.get("scripts", {})
            deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}

            if "next" in deps:
                info["type"] = "nextjs"
            elif "vite" in deps or vite_config.exists() or vite_config_js.exists():
                info["type"] = "vite"
            elif "react-scripts" in deps:
                info["type"] = "cra"  # Create React App
            elif "vue" in deps:
                info["type"] = "vue"
            elif "svelte" in deps:
                info["type"] = "svelte"
            else:
                info["type"] = "node"

            # Test command
            if "test" in scripts:
                info["has_tests"] = True
                test_script = scripts["test"]
                # Skip "no test specified" placeholder
                if "no test" not in test_script.lower() and "echo" not in test_script.lower():
                    info["test_cmd"] = "npm test -- --watchAll=false 2>&1 || true"
                else:
                    info["has_tests"] = False

            # Build command
            if "build" in scripts:
                info["build_cmd"] = "npm run build 2>&1"

            # Lint command
            if "lint" in scripts:
                info["lint_cmd"] = "npm run lint 2>&1 || true"

            # Dev server
            if "dev" in scripts:
                info["server_cmd"] = "npm run dev"
                info["server_url"] = "http://localhost:5173"
                if info["type"] == "nextjs":
                    info["server_url"] = "http://localhost:3000"
                elif info["type"] == "cra":
                    info["server_url"] = "http://localhost:3000"
            elif "start" in scripts:
                info["server_cmd"] = "npm start"
                info["server_url"] = "http://localhost:3000"

            # Check if node_modules exists
            if not (cwd_path / "node_modules").exists():
                info["needs_install"] = True

        except Exception:
            info["type"] = "node"

    # === Python ===
    elif any(p.exists() for p in [pyproject, setup_py, requirements]):
        info["type"] = "python"

        # Detect test framework
        test_dirs = ["tests", "test", "test_*.py"]
        has_pytest = False
        has_unittest = False

        for item in cwd_path.iterdir():
            name = item.name
            if name.startswith("test_") and name.endswith(".py"):
                has_unittest = True
            if name in ("tests", "test") and item.is_dir():
                has_pytest = True
                has_unittest = True

        if pyproject.exists():
            try:
                content = pyproject.read_text()
                if "pytest" in content:
                    has_pytest = True
            except Exception:
                pass

        if has_pytest:
            pytest_bin = shutil.which("pytest")
            if pytest_bin:
                info["has_tests"] = True
                info["test_cmd"] = "python3 -m pytest -v --tb=short 2>&1 || true"
            elif has_unittest:
                info["has_tests"] = True
                info["test_cmd"] = "python3 -m unittest discover -v 2>&1 || true"
        elif has_unittest:
            info["has_tests"] = True
            info["test_cmd"] = "python3 -m unittest discover -v 2>&1 || true"

        # Lint
        if shutil.which("ruff"):
            info["lint_cmd"] = "ruff check . 2>&1 || true"
        elif shutil.which("flake8"):
            info["lint_cmd"] = "flake8 . --max-line-length=120 2>&1 || true"

        # Detect Flask/FastAPI/Django server
        for py_file in cwd_path.glob("*.py"):
            try:
                content = py_file.read_text(errors="replace")[:5000]
                if "flask" in content.lower() or "Flask(" in content:
                    info["server_cmd"] = f"python3 {py_file.name}"
                    info["server_url"] = "http://localhost:5000"
                    break
                elif "fastapi" in content.lower() or "FastAPI(" in content:
                    info["server_cmd"] = f"uvicorn {py_file.stem}:app --host 0.0.0.0 --port 8000"
                    info["server_url"] = "http://localhost:8000"
                    break
                elif "django" in content.lower():
                    info["server_cmd"] = "python3 manage.py runserver"
                    info["server_url"] = "http://localhost:8000"
                    break
            except Exception:
                continue

    # === Rust ===
    elif cargo_toml.exists():
        info["type"] = "rust"
        info["has_tests"] = True
        info["test_cmd"] = "cargo test 2>&1 || true"
        info["build_cmd"] = "cargo build 2>&1"
        info["lint_cmd"] = "cargo clippy 2>&1 || true"

    # === Go ===
    elif go_mod.exists():
        info["type"] = "go"
        info["has_tests"] = True
        info["test_cmd"] = "go test ./... 2>&1 || true"
        info["build_cmd"] = "go build ./... 2>&1"
        info["lint_cmd"] = "go vet ./... 2>&1 || true"

    # === Static HTML ===
    elif index_html.exists():
        info["type"] = "static-html"
        info["server_cmd"] = "python3 -m http.server 8080"
        info["server_url"] = "http://localhost:8080"

    # === Makefile ===
    elif makefile.exists():
        info["type"] = "make"
        try:
            content = makefile.read_text(errors="replace")
            if "test:" in content:
                info["has_tests"] = True
                info["test_cmd"] = "make test 2>&1 || true"
            info["build_cmd"] = "make 2>&1"
        except Exception:
            pass

    return info


def extract_modified_files(transcript_path: str, since_pos: int = 0) -> List[str]:
    """
    Reads the agent's transcript file and extracts all files that were
    created, edited, or deleted since `since_pos` byte offset.
    """
    modified: List[str] = []
    if not transcript_path or not os.path.exists(transcript_path):
        return modified

    try:
        with open(transcript_path, "r", encoding="utf-8") as f:
            if since_pos:
                f.seek(since_pos)
            for line in f:
                if not line.strip():
                    continue
                try:
                    step = json.loads(line.strip())
                except Exception:
                    continue
                for tc in step.get("tool_calls", []):
                    name = tc.get("name", "")
                    args = tc.get("args", {})
                    if name in ("write_file", "edit_file", "apply_patch"):
                        fp = args.get("Path", "")
                        if fp and fp not in modified:
                            modified.append(fp)
                    elif name == "run_command":
                        cmd = args.get("CommandLine", "")
                        # Detect file-modifying commands
                        if any(tok in cmd for tok in ("rm ", "mv ", "cp ", "mkdir ", "touch ")):
                            modified.append(f"[shell: {cmd[:60]}]")
    except Exception:
        pass
    return modified


def _run_check(cmd: str, cwd: str, timeout: int = 60) -> Tuple[int, str]:
    """Runs a check command and returns (exit_code, combined_output)."""
    env = get_extended_env()
    try:
        proc = subprocess.run(
            cmd,
            shell=True,
            cwd=cwd,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
            executable="/bin/bash",
            env=env,
        )
        output = (proc.stdout or "") + (proc.stderr or "")
        return proc.returncode, output.strip()
    except subprocess.TimeoutExpired:
        return -1, f"Command timed out after {timeout}s: {cmd}"
    except Exception as exc:
        return -1, f"Error running command: {exc}"


def _parse_errors(output: str, project_type: str) -> Tuple[List[str], List[str]]:
    """Extracts errors and warnings from command output."""
    errors: List[str] = []
    warnings: List[str] = []

    for line in output.splitlines():
        line_stripped = line.strip()
        if not line_stripped:
            continue

        lower = line_stripped.lower()

        # Skip benign lines
        if any(skip in lower for skip in [
            "passed", "ok", "success", "npm warn", "deprecation",
            "node_modules", "✓", "✔", "done",
        ]):
            if "warn" in lower and "deprecat" not in lower:
                warnings.append(line_stripped)
            continue

        # Error patterns
        is_error = any(pat in lower for pat in [
            "error", "fail", "traceback", "syntaxerror", "typeerror",
            "referenceerror", "importerror", "modulenotfounderror",
            "nameerror", "attributeerror", "keyerror", "valueerror",
            "indentationerror", "exception", "panic", "fatal",
            "cannot find", "not found", "unexpected token",
            "enoent", "eacces", "build failed",
        ])

        is_warning = any(pat in lower for pat in [
            "warning", "warn", "deprecated",
        ])

        if is_error:
            errors.append(line_stripped)
        elif is_warning:
            warnings.append(line_stripped)

    return errors, warnings


def _inspect_browser(url: str, cwd: str) -> List[str]:
    """Runs Helium CDP inspect on a URL and returns problems found."""
    problems: List[str] = []
    try:
        import helium_helper
        controller = helium_helper.HeliumController()
        report = controller.inspect_website(
            url,
            wait_seconds=3.0,
            screenshot_path="/tmp/autoverify_inspect.png",
        )
        if report.get("has_problems"):
            for e in (report.get("errors") or [])[:5]:
                problems.append(f"[Console] {e.get('text', '')[:200]}")
            for n in (report.get("network_errors") or [])[:5]:
                detail = f"HTTP {n['status']}" if n.get("status") else n.get("errorText", "failed")
                problems.append(f"[Network] {detail} — {n.get('url', '')[:120]}")
            for d in (report.get("dom_issues") or [])[:5]:
                problems.append(f"[DOM] {d[:200]}")
    except Exception as exc:
        problems.append(f"[Helium CDP unavailable: {exc}]")
    return problems


def run_post_edit_verification(
    cwd: str,
    modified_files: Optional[List[str]] = None,
    run_browser: bool = True,
    iteration: int = 0,
) -> VerifyResult:
    """
    Main entry: detects project type, runs tests/build/lint, optionally
    inspects in browser, and returns a structured VerifyResult.
    """
    start = time.time()
    result = VerifyResult(iteration=iteration)
    result.files_modified = modified_files or []

    proj = detect_project_type(cwd)
    result.project_type = proj["type"]

    if proj["type"] == "unknown":
        result.passed = True
        result.elapsed = time.time() - start
        return result

    # Install dependencies if needed
    if proj.get("needs_install"):
        code, out = _run_check("npm install 2>&1", cwd, timeout=120)
        result.tests_ran.append("npm install")
        if code != 0:
            errs, warns = _parse_errors(out, proj["type"])
            result.errors.extend(errs[:5])
            result.warnings.extend(warns[:3])

    # Run syntax / import check for Python
    if proj["type"] == "python":
        # Quick syntax check on modified .py files
        for fp in (modified_files or []):
            if fp.endswith(".py") and os.path.exists(fp):
                code, out = _run_check(f"python3 -c \"import py_compile; py_compile.compile('{fp}', doraise=True)\" 2>&1", cwd, timeout=10)
                if code != 0:
                    result.errors.append(f"Syntax Error in {fp}: {out[:200]}")
                    result.tests_ran.append(f"syntax-check {os.path.basename(fp)}")

    # Run build
    if proj.get("build_cmd"):
        code, out = _run_check(proj["build_cmd"], cwd, timeout=120)
        result.tests_ran.append("build")
        if code != 0:
            errs, warns = _parse_errors(out, proj["type"])
            result.errors.extend(errs[:10])
            result.warnings.extend(warns[:5])

    # Run lint
    if proj.get("lint_cmd"):
        code, out = _run_check(proj["lint_cmd"], cwd, timeout=60)
        result.tests_ran.append("lint")
        errs, warns = _parse_errors(out, proj["type"])
        result.errors.extend(errs[:5])
        result.warnings.extend(warns[:5])

    # Run tests
    if proj.get("has_tests") and proj.get("test_cmd"):
        code, out = _run_check(proj["test_cmd"], cwd, timeout=120)
        result.tests_ran.append("test")
        if code != 0:
            errs, warns = _parse_errors(out, proj["type"])
            result.errors.extend(errs[:10])
            result.warnings.extend(warns[:5])
            # Capture the full test failure output for context
            if len(out) > 100:
                result.errors.append(f"[Full test output tail]\n{out[-500:]}")

    # Browser inspection for web projects
    if run_browser and proj.get("server_url"):
        result.server_url = proj["server_url"]
        problems = _inspect_browser(proj["server_url"], cwd)
        result.browser_problems = problems

    result.passed = not result.has_problems
    result.elapsed = time.time() - start

    # Build fix prompt if problems were found
    if result.has_problems:
        result.fix_prompt = build_fix_prompt(result, cwd)

    return result


def build_fix_prompt(result: VerifyResult, cwd: str) -> str:
    """
    Constructs a focused agent prompt that tells agy exactly what
    broke and asks it to fix only those issues.
    """
    lines = [
        "[AUTO-VERIFY: POST-EDIT VERIFICATION FAILED — FIX REQUIRED]",
        f"Workspace: {cwd}",
        f"Project Type: {result.project_type}",
        f"Iteration: {result.iteration + 1} of {MAX_FIX_ITERATIONS}",
        "",
    ]

    if result.files_modified:
        lines.append("Files modified in last edit:")
        for f in result.files_modified[:15]:
            lines.append(f"  • {f}")
        lines.append("")

    if result.errors:
        lines.append(f"ERRORS FOUND ({len(result.errors)}):")
        for e in result.errors[:15]:
            lines.append(f"  ✗ {e}")
        lines.append("")

    if result.browser_problems:
        lines.append(f"BROWSER PROBLEMS ({len(result.browser_problems)}):")
        for b in result.browser_problems[:10]:
            lines.append(f"  ✗ {b}")
        lines.append("")

    if result.warnings:
        lines.append(f"Warnings ({len(result.warnings)}):")
        for w in result.warnings[:5]:
            lines.append(f"  ⚠ {w}")
        lines.append("")

    lines.extend([
        "INSTRUCTIONS:",
        "1. Read the error messages above carefully.",
        "2. Open and inspect the failing files.",
        "3. Fix ALL errors — syntax, import, logic, type, and runtime issues.",
        "4. Do NOT introduce new files or features. Only fix the problems listed above.",
        "5. After fixing, the system will automatically re-verify.",
        "",
        f"Tests that ran: {', '.join(result.tests_ran)}",
    ])

    return "\n".join(lines)


def should_auto_verify(modified_files: List[str]) -> bool:
    """
    Returns True if the agent modified code files that warrant
    automatic verification. Skips if only config/docs were changed.
    """
    if not modified_files:
        return False

    for fp in modified_files:
        if fp.startswith("[shell:"):
            return True
        ext = os.path.splitext(fp)[1].lower()
        if ext in _CODE_EXTENSIONS:
            return True
    return False


def format_verify_result_for_terminal(result: VerifyResult) -> str:
    """Formats a VerifyResult into a boxed terminal display string."""
    lines: List[str] = []
    icon = "✓" if result.passed else "✗"
    status = "PASS" if result.passed else "FAIL"
    lines.append(f"  Status     : {icon} {status}")
    lines.append(f"  Project    : {result.project_type}")
    if result.tests_ran:
        lines.append(f"  Tests Run  : {', '.join(result.tests_ran)}")
    if result.files_modified:
        count = len(result.files_modified)
        names = ", ".join(os.path.basename(f) for f in result.files_modified[:5])
        if count > 5:
            names += f", +{count - 5} more"
        lines.append(f"  Modified   : {names}")

    if result.errors:
        lines.append(f"  Errors ({len(result.errors)}):")
        for e in result.errors[:6]:
            lines.append(f"    • {e[:140]}")
    if result.browser_problems:
        lines.append(f"  Browser ({len(result.browser_problems)}):")
        for b in result.browser_problems[:4]:
            lines.append(f"    • {b[:140]}")
    if result.warnings and not result.errors:
        lines.append(f"  Warnings   : {len(result.warnings)}")

    lines.append(f"  Time       : {result.elapsed:.1f}s")
    if result.iteration > 0:
        lines.append(f"  Fix Loop   : iteration {result.iteration}")
    return "\n".join(lines) + "\n"
