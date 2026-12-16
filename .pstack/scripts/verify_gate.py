"""Deterministic verification gate for pstack x Orca Multi-Agent Cowork.

Runs fast, reproducible local checks before handoff or PR creation:
1. Git branch isolation check (prevents accidental commits on protected refs).
2. Static lint / syntax check (ruff -> flake8 -> stdlib compile fallback).
3. Unit test execution (pytest -> unittest fallback, or config/CLI command).
4. Anti-slop & debug artifact scan on Python files.
5. Optional TDD commit order check (test files modified before/with impl).

Automatically loads defaults from `config/pstack.config.json` when present;
explicit CLI arguments always override config file settings.
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass, field
import importlib.util
import json
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import time
from typing import Any, Sequence
import warnings


DEFAULT_PROTECTED_BRANCHES: frozenset[str] = frozenset({"main", "master"})
DEFAULT_TIMEOUT_SECONDS = 120
DEFAULT_BASE_REF = "main"

UNSLOP_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("debug_breakpoint", re.compile(r"\bbreakpoint\s*\(")),
    ("pdb_trace", re.compile(r"\bpdb\.set_trace\s*\(")),
    ("bare_except", re.compile(r"^\s*except\s*:\s*(#.*)?$")),
    ("temp_todo", re.compile(r"TODO\s*\(\s*temp\s*\)", re.IGNORECASE)),
)


@dataclass(frozen=True)
class GateConfig:
    """Loaded configuration for verify_gate."""

    protected_branches: frozenset[str] = DEFAULT_PROTECTED_BRANCHES
    base_ref: str = DEFAULT_BASE_REF
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS
    strict_tdd: bool = False
    test_command: str | None = None


@dataclass(frozen=True)
class CheckResult:
    """Structured outcome for a single verification check."""

    name: str
    passed: bool
    summary: str
    duration_sec: float = 0.0
    details: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class GateReport:
    """Aggregated report across all gate checks."""

    repo_root: str
    passed: bool
    checks: list[CheckResult]
    total_duration_sec: float

    def to_markdown(self) -> str:
        """Render a concise Markdown evidence block for Orca / PRs."""
        status_label = "PASS" if self.passed else "FAIL"
        lines = [
            f"### Verify Gate Report: **{status_label}** "
            f"({self.total_duration_sec:.2f}s)",
            f"- **Repo**: `{self.repo_root}`",
            "",
            "| Check | Status | Time | Summary |",
            "| :--- | :--- | ---: | :--- |",
        ]
        for check in self.checks:
            badge = "PASS" if check.passed else "FAIL"
            safe_summary = check.summary.replace("|", "\\|")
            lines.append(
                f"| `{check.name}` | {badge} | {check.duration_sec:.2f}s "
                f"| {safe_summary} |"
            )

        failed_or_noted = [c for c in self.checks if c.details]
        if failed_or_noted:
            lines.append("")
            lines.append("#### Details")
            for check in failed_or_noted:
                lines.append(f"- **`{check.name}`**:")
                for item in check.details[:15]:
                    lines.append(f"  - `{item}`")
                if len(check.details) > 15:
                    remaining = len(check.details) - 15
                    lines.append(f"  - ... ({remaining} more items truncated)")

        return "\n".join(lines)


def load_gate_config(repo_root: Path) -> GateConfig:
    """Load config/pstack.config.json safely, falling back to defaults."""
    cfg_path = repo_root / "config" / "pstack.config.json"
    if not cfg_path.is_file():
        return GateConfig()

    try:
        raw: Any = json.loads(cfg_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(
            f"Warning: failed to load {cfg_path} ({exc}); using defaults.",
            file=sys.stderr,
        )
        return GateConfig()

    if not isinstance(raw, dict):
        return GateConfig()

    branches = raw.get("protected_branches")
    protected = (
        frozenset(str(b) for b in branches if isinstance(b, str))
        if isinstance(branches, list) and branches
        else DEFAULT_PROTECTED_BRANCHES
    )
    base_ref = str(raw.get("default_base_ref", DEFAULT_BASE_REF))
    raw_timeout = raw.get("timeout_seconds", DEFAULT_TIMEOUT_SECONDS)
    timeout = (
        int(raw_timeout)
        if isinstance(raw_timeout, int) and raw_timeout > 0
        else DEFAULT_TIMEOUT_SECONDS
    )
    strict_tdd = bool(raw.get("strict_tdd", False))
    test_cmd_val = raw.get("test_command")
    test_command = (
        test_cmd_val
        if isinstance(test_cmd_val, str) and test_cmd_val.strip()
        else None
    )
    return GateConfig(
        protected_branches=protected,
        base_ref=base_ref,
        timeout_seconds=timeout,
        strict_tdd=strict_tdd,
        test_command=test_command,
    )


def _run_cmd(
    cmd: Sequence[str],
    cwd: Path,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
) -> tuple[int, str, str, float]:
    """Execute a subprocess safely with timeout and return code/output."""
    start = time.monotonic()
    try:
        completed = subprocess.run(
            list(cmd),
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        elapsed = time.monotonic() - start
        return completed.returncode, completed.stdout, completed.stderr, elapsed
    except FileNotFoundError as exc:
        elapsed = time.monotonic() - start
        return 127, "", f"Command not found: {exc}", elapsed
    except subprocess.TimeoutExpired as exc:
        elapsed = time.monotonic() - start
        return 124, "", f"Timed out after {timeout}s: {exc}", elapsed
    except OSError as exc:
        elapsed = time.monotonic() - start
        return 126, "", f"OS error running command: {exc}", elapsed


def check_git_isolation(
    repo_root: Path,
    allow_main: bool = False,
    protected_branches: frozenset[str] = DEFAULT_PROTECTED_BRANCHES,
) -> CheckResult:
    """Verify repository is on an isolated feature/fix branch."""
    code, out, err, elapsed = _run_cmd(
        ["git", "rev-parse", "--abbrev-ref", "HEAD"],
        cwd=repo_root,
        timeout=15,
    )
    if code != 0:
        return CheckResult(
            name="git_isolation",
            passed=allow_main,
            summary="Not a git repository or HEAD unavailable",
            duration_sec=elapsed,
            details=[err.strip()] if err.strip() else [],
        )

    branch = out.strip()
    if branch in protected_branches and not allow_main:
        return CheckResult(
            name="git_isolation",
            passed=False,
            summary=(
                f"On protected branch '{branch}'. "
                "Use an isolated feat/ or fix/ worktree/branch."
            ),
            duration_sec=elapsed,
        )

    return CheckResult(
        name="git_isolation",
        passed=True,
        summary=f"Active branch '{branch}' is isolated",
        duration_sec=elapsed,
    )


def _collect_python_files(repo_root: Path) -> list[Path]:
    """Collect local .py files excluding virtualenvs and sandbox spikes."""
    ignored_dirs = {
        ".git",
        ".venv",
        "venv",
        "__pycache__",
        "node_modules",
        ".mypy_cache",
        ".pytest_cache",
        "sandbox",
    }
    py_files: list[Path] = []
    for path in repo_root.rglob("*.py"):
        if any(part in ignored_dirs for part in path.parts):
            continue
        if path.is_file():
            py_files.append(path)
    return sorted(py_files)


def check_lint_and_syntax(
    repo_root: Path,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
) -> CheckResult:
    """Run ruff if available, else flake8, else stdlib compile check."""
    if shutil.which("ruff"):
        code, out, err, elapsed = _run_cmd(
            ["ruff", "check", "."],
            cwd=repo_root,
            timeout=timeout,
        )
        lines = [ln for ln in (out + "\n" + err).splitlines() if ln.strip()]
        return CheckResult(
            name="lint_pep8",
            passed=code == 0,
            summary="ruff check passed" if code == 0 else "ruff found issues",
            duration_sec=elapsed,
            details=[] if code == 0 else lines,
        )

    if shutil.which("flake8"):
        code, out, err, elapsed = _run_cmd(
            ["flake8", "--max-line-length=88", "."],
            cwd=repo_root,
            timeout=timeout,
        )
        lines = [ln for ln in (out + "\n" + err).splitlines() if ln.strip()]
        return CheckResult(
            name="lint_pep8",
            passed=code == 0,
            summary="flake8 passed" if code == 0 else "flake8 found issues",
            duration_sec=elapsed,
            details=[] if code == 0 else lines,
        )

    start = time.monotonic()
    py_files = _collect_python_files(repo_root)
    syntax_errors: list[str] = []
    for py_file in py_files:
        try:
            source = py_file.read_text(encoding="utf-8")
            with warnings.catch_warnings():
                warnings.simplefilter("error", SyntaxWarning)
                compile(source, str(py_file), "exec")
        except (
            SyntaxError,
            SyntaxWarning,
            UnicodeDecodeError,
            OSError,
        ) as exc:
            rel = py_file.relative_to(repo_root)
            syntax_errors.append(f"{rel}: {exc}")

    elapsed = time.monotonic() - start
    passed = not syntax_errors
    summary = (
        f"Syntax OK across {len(py_files)} Python files (ruff/flake8 absent)"
        if passed
        else f"Found {len(syntax_errors)} syntax errors"
    )
    return CheckResult(
        name="lint_pep8",
        passed=passed,
        summary=summary,
        duration_sec=elapsed,
        details=syntax_errors,
    )


def check_unslop_artifacts(repo_root: Path) -> CheckResult:
    """Scan Python files for debug leftovers, bare excepts, and temp TODOs."""
    start = time.monotonic()
    findings: list[str] = []
    py_files = _collect_python_files(repo_root)

    for py_file in py_files:
        if py_file.name in {"verify_gate.py", "test_verify_gate.py"}:
            continue
        try:
            content = py_file.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError) as exc:
            rel = py_file.relative_to(repo_root)
            findings.append(f"{rel}: unreadable ({exc})")
            continue

        rel = py_file.relative_to(repo_root)
        for lineno, line in enumerate(content.splitlines(), start=1):
            for label, pattern in UNSLOP_PATTERNS:
                if pattern.search(line):
                    findings.append(f"{rel}:{lineno} [{label}] {line.strip()}")

    elapsed = time.monotonic() - start
    return CheckResult(
        name="unslop_scan",
        passed=not findings,
        summary=(
            f"Clean across {len(py_files)} files"
            if not findings
            else f"Found {len(findings)} debug/slop artifacts"
        ),
        duration_sec=elapsed,
        details=findings,
    )


def _default_test_cmd(repo_root: Path) -> list[str]:
    """Prefer pytest if installed; otherwise fall back to stdlib unittest."""
    if importlib.util.find_spec("pytest") is not None:
        return [sys.executable, "-m", "pytest", "-q"]
    if (repo_root / "tests").is_dir():
        return [sys.executable, "-m", "unittest", "discover", "-s", "tests"]
    if (repo_root / ".pstack" / "scripts" / "tests").is_dir():
        return [
            sys.executable,
            "-m",
            "unittest",
            "discover",
            "-s",
            ".pstack/scripts/tests",
        ]
    return [sys.executable, "-m", "unittest", "discover"]


def check_tests(
    repo_root: Path,
    test_cmd: Sequence[str] | None = None,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
) -> CheckResult:
    """Run unit test suite and capture summary output."""
    cmd = list(test_cmd) if test_cmd else _default_test_cmd(repo_root)
    code, out, err, elapsed = _run_cmd(cmd, cwd=repo_root, timeout=timeout)

    combined = [ln for ln in (out + "\n" + err).splitlines() if ln.strip()]
    tail = combined[-1] if combined else f"exit code {code}"
    if code == 5 or "Ran 0 tests" in (out + err):
        return CheckResult(
            name="unit_tests",
            passed=False,
            summary="No tests collected (Fail-First TDD requires tests)",
            duration_sec=elapsed,
            details=combined,
        )

    return CheckResult(
        name="unit_tests",
        passed=code == 0,
        summary=tail if code == 0 else f"Tests failed: {tail}",
        duration_sec=elapsed,
        details=[] if code == 0 else combined[-20:],
    )


def check_tdd_commits(
    repo_root: Path,
    base_ref: str = DEFAULT_BASE_REF,
    strict: bool = False,
) -> CheckResult:
    """Check whether commits since base_ref include tests before/with impl."""
    code, out, err, elapsed = _run_cmd(
        [
            "git",
            "log",
            "--reverse",
            "--name-only",
            "--pretty=format:__COMMIT__%h",
            f"{base_ref}..HEAD",
        ],
        cwd=repo_root,
        timeout=15,
    )
    if code != 0:
        return CheckResult(
            name="tdd_commits",
            passed=not strict,
            summary=(
                f"Skipped TDD commit check (base ref '{base_ref}' unavailable)"
            ),
            duration_sec=elapsed,
            details=[err.strip()] if err.strip() else [],
        )

    commits: list[tuple[str, list[str]]] = []
    current_sha = ""
    current_files: list[str] = []
    for raw_line in out.splitlines():
        line = raw_line.strip()
        if line.startswith("__COMMIT__"):
            if current_sha:
                commits.append((current_sha, current_files))
            current_sha = line.replace("__COMMIT__", "", 1)
            current_files = []
        elif line:
            current_files.append(line)
    if current_sha:
        commits.append((current_sha, current_files))

    if not commits:
        return CheckResult(
            name="tdd_commits",
            passed=not strict,
            summary=f"No commits ahead of '{base_ref}' yet",
            duration_sec=elapsed,
        )

    first_sha, first_files = commits[0]
    has_test_first = any(
        "test" in Path(f).name.lower() or "tests" in Path(f).parts
        for f in first_files
    )
    if has_test_first:
        return CheckResult(
            name="tdd_commits",
            passed=True,
            summary=f"First commit ({first_sha}) includes test changes",
            duration_sec=elapsed,
        )

    return CheckResult(
        name="tdd_commits",
        passed=not strict,
        summary=(
            f"First commit ({first_sha}) touched no test files "
            "(Fail-First TDD warning)"
        ),
        duration_sec=elapsed,
        details=first_files,
    )


def run_all_gates(
    repo_root: Path,
    *,
    allow_main: bool = False,
    base_ref: str | None = None,
    strict_tdd: bool | None = None,
    test_cmd: Sequence[str] | None = None,
    timeout: int | None = None,
) -> GateReport:
    """Execute all deterministic verification gates and return a GateReport."""
    cfg = load_gate_config(repo_root)
    eff_base = base_ref if base_ref is not None else cfg.base_ref
    eff_strict = strict_tdd if strict_tdd is not None else cfg.strict_tdd
    eff_timeout = timeout if timeout is not None else cfg.timeout_seconds
    eff_test_cmd = (
        list(test_cmd)
        if test_cmd is not None
        else (shlex.split(cfg.test_command) if cfg.test_command else None)
    )

    start = time.monotonic()
    checks = [
        check_git_isolation(
            repo_root,
            allow_main=allow_main,
            protected_branches=cfg.protected_branches,
        ),
        check_lint_and_syntax(repo_root, timeout=eff_timeout),
        check_unslop_artifacts(repo_root),
        check_tests(repo_root, test_cmd=eff_test_cmd, timeout=eff_timeout),
        check_tdd_commits(repo_root, base_ref=eff_base, strict=eff_strict),
    ]
    total_elapsed = time.monotonic() - start
    overall_pass = all(c.passed for c in checks)
    return GateReport(
        repo_root=str(repo_root),
        passed=overall_pass,
        checks=checks,
        total_duration_sec=total_elapsed,
    )


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Deterministic verification gate for pstack Orca Cowork."
    )
    parser.add_argument(
        "--repo",
        type=Path,
        default=Path.cwd(),
        help="Path to the target repository root (default: cwd).",
    )
    parser.add_argument(
        "--allow-main",
        action="store_true",
        help="Allow running checks on protected branches or outside git.",
    )
    parser.add_argument(
        "--base-ref",
        default=None,
        help="Git base ref for TDD commit order check (overrides config).",
    )
    parser.add_argument(
        "--strict-tdd",
        action="store_true",
        default=None,
        help="Fail the gate if the first commit has no test files.",
    )
    parser.add_argument(
        "--test-cmd",
        default=None,
        help="Quoted override test command (e.g. 'pytest tests/ -q').",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=None,
        help="Timeout in seconds per check (overrides config).",
    )
    output_group = parser.add_mutually_exclusive_group()
    output_group.add_argument(
        "--json",
        action="store_true",
        help="Output machine-readable JSON.",
    )
    output_group.add_argument(
        "--markdown",
        action="store_true",
        help="Output Markdown table for Orca chat / PR description.",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint."""
    args = _parse_args(argv)
    repo_root = args.repo.resolve()
    if not repo_root.is_dir():
        print(f"Error: repo path does not exist: {repo_root}", file=sys.stderr)
        return 2

    parsed_test_cmd = shlex.split(args.test_cmd) if args.test_cmd else None
    report = run_all_gates(
        repo_root,
        allow_main=args.allow_main,
        base_ref=args.base_ref,
        strict_tdd=args.strict_tdd,
        test_cmd=parsed_test_cmd,
        timeout=args.timeout,
    )

    if args.json:
        print(json.dumps(asdict(report), indent=2, ensure_ascii=False))
    else:
        print(report.to_markdown())

    return 0 if report.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
