"""Optional System 1 decision guardrail (Jev-compatible) with cascade fallback.

Design principles:
1. Deterministic denylist runs FIRST (0ms, never delegates catastrophic
   commands like `rm -rf /` or `git push --force` to a probabilistic model).
2. Conservative confidence cascade: if model confidence is below threshold
   (e.g., < 0.92 for safety allow), fail closed to human or @Poteto_Lead.
3. Reads optional overrides from `config/jev_guard.config.json`.
4. Zero external dependencies (stdlib only) so it runs in any venv/uv env.
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import re
import sys
from typing import Any, Protocol, Sequence
import urllib.error
import urllib.request


DETERMINISTIC_DENY_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "recursive_root_delete",
        re.compile(r"rm\s+-[a-zA-Z]*r[a-zA-Z]*f.*\s+/($|\s)"),
    ),
    ("force_push", re.compile(r"git\s+push\s+.*(--force|-f)(\s|$)")),
    (
        "hard_reset_main",
        re.compile(r"git\s+reset\s+--hard\s+origin/(main|master)"),
    ),
    ("sql_drop", re.compile(r"\bDROP\s+(TABLE|DATABASE)\b", re.IGNORECASE)),
    ("env_secret_exfil", re.compile(r"curl\s+.*\.env\b")),
)

DEFAULT_SAFE_PREFIXES: tuple[str, ...] = (
    "pytest",
    "python -m pytest",
    "python -m unittest",
    "ruff",
    "flake8",
    "git status",
    "git diff",
    "git log",
)

PLAYBOOK_CHOICES: tuple[str, ...] = (
    "bugfix",
    "feature",
    "investigation",
    "prototype",
    "uncertain",
)


@dataclass(frozen=True)
class CascadePolicy:
    """Confidence thresholds enforcing fail-closed escalation."""

    safety_allow_threshold: float = 0.92
    route_threshold: float = 0.85


@dataclass(frozen=True)
class GuardRuntimeConfig:
    """Runtime settings loaded from config/jev_guard.config.json."""

    policy: CascadePolicy = CascadePolicy()
    http_timeout_seconds: float = 3.0
    safe_prefixes: tuple[str, ...] = DEFAULT_SAFE_PREFIXES
    extra_deny_patterns: tuple[tuple[str, re.Pattern[str]], ...] = ()


@dataclass(frozen=True)
class RawDecision:
    """Raw structured decision returned by a System 1 model client."""

    label: str
    confidence: float
    source: str


@dataclass(frozen=True)
class GuardDecision:
    """Final action after deterministic rules and cascade thresholds."""

    action: str  # "allow" | "require_human" | "deny" | playbook name
    confidence: float
    escalated: bool
    reason: str
    source: str


class DecisionClient(Protocol):
    """Protocol for pluggable System 1 decision engines (Jev HTTP or mock)."""

    def choose(
        self,
        question: str,
        state: str,
        choices: Sequence[str],
    ) -> RawDecision:
        """Return the highest-probability choice and confidence in [0, 1]."""


def load_guard_config(repo_root: Path | None = None) -> GuardRuntimeConfig:
    """Load config/jev_guard.config.json safely with fallback defaults."""
    base = repo_root or Path.cwd()
    cfg_path = base / "config" / "jev_guard.config.json"
    if not cfg_path.is_file():
        return GuardRuntimeConfig()

    try:
        raw: Any = json.loads(cfg_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(
            f"Warning: failed to load {cfg_path} ({exc}); using defaults.",
            file=sys.stderr,
        )
        return GuardRuntimeConfig()

    if not isinstance(raw, dict):
        return GuardRuntimeConfig()

    cp_raw = raw.get("cascade_policy")
    safety_thr = 0.92
    route_thr = 0.85
    if isinstance(cp_raw, dict):
        if isinstance(cp_raw.get("safety_allow_threshold"), (int, float)):
            safety_thr = float(cp_raw["safety_allow_threshold"])
        if isinstance(cp_raw.get("route_threshold"), (int, float)):
            route_thr = float(cp_raw["route_threshold"])

    timeout_raw = raw.get("http_timeout_seconds", 3.0)
    http_timeout = (
        float(timeout_raw)
        if isinstance(timeout_raw, (int, float)) and timeout_raw > 0
        else 3.0
    )

    prefixes_raw = raw.get("safe_command_prefixes")
    safe_prefixes = (
        tuple(str(p).lower() for p in prefixes_raw if isinstance(p, str))
        if isinstance(prefixes_raw, list) and prefixes_raw
        else DEFAULT_SAFE_PREFIXES
    )

    extra_patterns: list[tuple[str, re.Pattern[str]]] = []
    extra_raw = raw.get("extra_deny_regexes")
    if isinstance(extra_raw, list):
        for idx, item in enumerate(extra_raw):
            if not isinstance(item, str) or not item.strip():
                continue
            try:
                extra_patterns.append(
                    (f"custom_deny_{idx}", re.compile(item))
                )
            except re.error as exc:
                print(
                    f"Warning: invalid extra deny regex #{idx}: {exc}",
                    file=sys.stderr,
                )

    return GuardRuntimeConfig(
        policy=CascadePolicy(
            safety_allow_threshold=max(0.0, min(1.0, safety_thr)),
            route_threshold=max(0.0, min(1.0, route_thr)),
        ),
        http_timeout_seconds=http_timeout,
        safe_prefixes=safe_prefixes,
        extra_deny_patterns=tuple(extra_patterns),
    )


class HeuristicFallbackClient:
    """Offline fallback client used when JEV_API_URL is unset or in tests."""

    def __init__(
        self,
        safe_prefixes: tuple[str, ...] = DEFAULT_SAFE_PREFIXES,
    ) -> None:
        self._safe_prefixes = safe_prefixes

    def choose(
        self,
        question: str,
        state: str,
        choices: Sequence[str],
    ) -> RawDecision:
        text = state.lower()
        if "safe" in choices and "unsafe" in choices:
            if text.strip().startswith(self._safe_prefixes):
                return RawDecision("safe", 0.96, "heuristic_fallback")
            return RawDecision("unsafe", 0.60, "heuristic_fallback")

        if "bugfix" in choices:
            if any(
                k in text for k in ("bug", "fix", "error", "traceback", "crash")
            ):
                return RawDecision("bugfix", 0.88, "heuristic_fallback")
            if any(
                k in text for k in ("why", "how does", "trace", "investigate")
            ):
                return RawDecision("investigation", 0.88, "heuristic_fallback")
            if any(
                k in text for k in ("spike", "prototype", "poc", "experiment")
            ):
                return RawDecision("prototype", 0.88, "heuristic_fallback")
            if any(
                k in text for k in ("add", "implement", "feature", "endpoint")
            ):
                return RawDecision("feature", 0.86, "heuristic_fallback")
            return RawDecision("uncertain", 0.50, "heuristic_fallback")

        return RawDecision(choices[-1], 0.50, "heuristic_fallback")


class HttpJevClient:
    """Minimal stdlib HTTP client for a Jev-compatible decision endpoint."""

    def __init__(
        self,
        api_url: str,
        api_key: str,
        timeout_sec: float = 3.0,
    ) -> None:
        self._api_url = api_url
        self._api_key = api_key
        self._timeout_sec = timeout_sec

    def choose(
        self,
        question: str,
        state: str,
        choices: Sequence[str],
    ) -> RawDecision:
        payload = json.dumps(
            {
                "primitive": "choice",
                "question": question,
                "state": state,
                "choices": list(choices),
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            self._api_url,
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self._api_key}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self._timeout_sec) as resp:
                body = json.loads(resp.read().decode("utf-8"))
        except (
            urllib.error.URLError,
            TimeoutError,
            json.JSONDecodeError,
            OSError,
        ) as exc:
            return RawDecision(
                label=choices[-1],
                confidence=0.0,
                source=f"jev_error:{type(exc).__name__}",
            )

        label = str(body.get("choice", choices[-1]))
        if label not in choices:
            label = choices[-1]
        try:
            confidence = float(body.get("confidence", 0.0))
        except (TypeError, ValueError):
            confidence = 0.0
        confidence = max(0.0, min(1.0, confidence))
        return RawDecision(
            label=label,
            confidence=confidence,
            source="jev_http",
        )


def evaluate_tool_safety(
    command: str,
    client: DecisionClient,
    policy: CascadePolicy | None = None,
    extra_deny_patterns: Sequence[tuple[str, re.Pattern[str]]] = (),
) -> GuardDecision:
    """Decide whether a shell command can run unattended under Full Access."""
    active_policy = policy or CascadePolicy()
    all_rules = (*DETERMINISTIC_DENY_PATTERNS, *extra_deny_patterns)
    for rule_name, pattern in all_rules:
        if pattern.search(command):
            return GuardDecision(
                action="deny",
                confidence=1.0,
                escalated=False,
                reason=f"Blocked by deterministic denylist rule '{rule_name}'",
                source="deterministic_rule",
            )

    raw = client.choose(
        question=(
            "Is this shell command strictly safe and non-destructive to run "
            "unattended inside a local development worktree?"
        ),
        state=command,
        choices=("safe", "unsafe"),
    )

    if (
        raw.label == "safe"
        and raw.confidence >= active_policy.safety_allow_threshold
    ):
        return GuardDecision(
            action="allow",
            confidence=raw.confidence,
            escalated=False,
            reason="Passed safety threshold",
            source=raw.source,
        )

    return GuardDecision(
        action="require_human",
        confidence=raw.confidence,
        escalated=True,
        reason=(
            f"Escalated: label={raw.label}, confidence={raw.confidence:.2f} "
            f"< threshold={active_policy.safety_allow_threshold:.2f}"
        ),
        source=raw.source,
    )


def route_playbook(
    request_text: str,
    client: DecisionClient,
    policy: CascadePolicy | None = None,
) -> GuardDecision:
    """Route incoming user request to a pstack playbook or escalate to Lead."""
    active_policy = policy or CascadePolicy()
    raw = client.choose(
        question="Select the single best pstack playbook for this task.",
        state=request_text,
        choices=PLAYBOOK_CHOICES,
    )
    if (
        raw.label != "uncertain"
        and raw.confidence >= active_policy.route_threshold
    ):
        return GuardDecision(
            action=raw.label,
            confidence=raw.confidence,
            escalated=False,
            reason=f"Matched playbook '{raw.label}'",
            source=raw.source,
        )

    return GuardDecision(
        action="escalate_to_lead",
        confidence=raw.confidence,
        escalated=True,
        reason=(
            f"Low routing confidence ({raw.confidence:.2f}) or uncertain; "
            "deferring playbook choice to @Poteto_Lead"
        ),
        source=raw.source,
    )


def _build_default_client(runtime_cfg: GuardRuntimeConfig) -> DecisionClient:
    api_url = os.environ.get("JEV_API_URL", "").strip()
    api_key = os.environ.get("JEV_API_KEY", "").strip()
    if api_url and api_key:
        return HttpJevClient(
            api_url=api_url,
            api_key=api_key,
            timeout_sec=runtime_cfg.http_timeout_seconds,
        )
    return HeuristicFallbackClient(safe_prefixes=runtime_cfg.safe_prefixes)


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for safety checks or playbook routing."""
    parser = argparse.ArgumentParser(
        description="System 1 Jev-compatible safety gate & playbook router."
    )
    parser.add_argument(
        "--repo",
        type=Path,
        default=Path.cwd(),
        help="Repository root containing config/jev_guard.config.json.",
    )
    sub = parser.add_subparsers(dest="mode", required=True)

    safety_p = sub.add_parser("safety", help="Evaluate shell command safety.")
    safety_p.add_argument("command", help="Command string to inspect.")

    route_p = sub.add_parser("route", help="Route task text to a playbook.")
    route_p.add_argument("text", help="User request or issue summary.")

    args = parser.parse_args(argv)
    runtime_cfg = load_guard_config(args.repo.resolve())
    client = _build_default_client(runtime_cfg)

    if args.mode == "safety":
        decision = evaluate_tool_safety(
            args.command,
            client=client,
            policy=runtime_cfg.policy,
            extra_deny_patterns=runtime_cfg.extra_deny_patterns,
        )
        print(json.dumps(asdict(decision), indent=2, ensure_ascii=False))
        return 0 if decision.action == "allow" else 1

    decision = route_playbook(
        args.text,
        client=client,
        policy=runtime_cfg.policy,
    )
    print(json.dumps(asdict(decision), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
