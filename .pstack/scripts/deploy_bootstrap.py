"""Idempotent deployment & verification script for Claude Orca deployment.

Capabilities:
1. Safely deploy `.pstack/`, `config/`, `orca_souls/`, `CLAUDE.md`, and
   `.env.example` into a target repository with `--dry-run`, `--backup`,
   and conflict protection (never overwrites differing files unless `--force`).
2. Validate deployment integrity (`--verify-only`):
   - Required directories and files exist and are non-empty.
   - `config/orca_team_config.json`, `config/pstack.config.json`, and
     `config/jev_guard.config.json` parse cleanly and satisfy schema rules.
   - Every referenced `soul_file` and playbook path resolves on disk.
   - Exactly one bot has `can_write_production_code: true` (Single Owner rule).
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import sys
from typing import Any, Sequence


MANAGED_PATHS: tuple[str, ...] = (
    ".pstack",
    "config",
    "orca_souls",
    "CLAUDE.md",
    "CLAUDE_DEPLOY_RUNBOOK.md",
    ".env.example",
)

REQUIRED_CONFIG_FILES: tuple[str, ...] = (
    "config/orca_team_config.json",
    "config/pstack.config.json",
    "config/jev_guard.config.json",
)


@dataclass(frozen=True)
class FileAction:
    """Planned or executed action for a single relative file path."""

    rel_path: str
    status: str  # "create" | "unchanged" | "conflict" | "overwrite" | "copied"
    backup_path: str | None = None


@dataclass(frozen=True)
class DeploySummary:
    """Result of a dry-run or live deployment pass."""

    kit_dir: str
    target_repo: str
    dry_run: bool
    ok: bool
    actions: list[FileAction] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class ValidationReport:
    """Structured schema & filesystem integrity report for a target repo."""

    target_repo: str
    passed: bool
    checks_passed: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def to_markdown(self) -> str:
        """Render Markdown verification output for Claude's final report."""
        badge = "PASS" if self.passed else "FAIL"
        lines = [
            f"### Deployment Integrity Check: **{badge}**",
            f"- **Target Repo**: `{self.target_repo}`",
            f"- **Passed Checks**: {len(self.checks_passed)}",
            f"- **Errors**: {len(self.errors)}",
        ]
        if self.checks_passed:
            lines.append("")
            lines.append("#### Passed")
            for item in self.checks_passed:
                lines.append(f"- [x] {item}")
        if self.errors:
            lines.append("")
            lines.append("#### Errors")
            for err in self.errors:
                lines.append(f"- [ ] {err}")
        return "\n".join(lines)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _iter_kit_files(kit_dir: Path) -> list[Path]:
    files: list[Path] = []
    for entry in MANAGED_PATHS:
        candidate = kit_dir / entry
        if candidate.is_file():
            files.append(candidate)
        elif candidate.is_dir():
            for child in sorted(candidate.rglob("*")):
                if "__pycache__" in child.parts or child.suffix == ".pyc":
                    continue
                if child.is_file():
                    files.append(child)
    return sorted(files)


def deploy_kit(
    kit_dir: Path,
    target_repo: Path,
    *,
    dry_run: bool = False,
    force: bool = False,
    backup: bool = False,
) -> DeploySummary:
    """Deploy managed kit files into target_repo with conflict safety."""
    src_root = kit_dir.resolve()
    dst_root = target_repo.resolve()

    if not src_root.is_dir():
        return DeploySummary(
            kit_dir=str(src_root),
            target_repo=str(dst_root),
            dry_run=dry_run,
            ok=False,
            errors=[f"Kit directory does not exist: {src_root}"],
        )

    if not dst_root.is_dir():
        return DeploySummary(
            kit_dir=str(src_root),
            target_repo=str(dst_root),
            dry_run=dry_run,
            ok=False,
            errors=[f"Target repository does not exist: {dst_root}"],
        )

    kit_files = _iter_kit_files(src_root)
    if not kit_files:
        return DeploySummary(
            kit_dir=str(src_root),
            target_repo=str(dst_root),
            dry_run=dry_run,
            ok=False,
            errors=[f"No deployable kit files found in {src_root}"],
        )

    if src_root == dst_root:
        actions = [
            FileAction(f.relative_to(src_root).as_posix(), "unchanged")
            for f in kit_files
        ]
        return DeploySummary(
            kit_dir=str(src_root),
            target_repo=str(dst_root),
            dry_run=dry_run,
            ok=True,
            actions=actions,
        )

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    actions: list[FileAction] = []
    errors: list[str] = []

    for src_file in kit_files:
        rel = src_file.relative_to(src_root).as_posix()
        dst_file = dst_root / rel

        if not dst_file.exists():
            if dry_run:
                actions.append(FileAction(rel, "create"))
            else:
                try:
                    dst_file.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src_file, dst_file)
                    actions.append(FileAction(rel, "copied"))
                except OSError as exc:
                    errors.append(f"Failed copying {rel}: {exc}")
            continue

        if _sha256(src_file) == _sha256(dst_file):
            actions.append(FileAction(rel, "unchanged"))
            continue

        if not force:
            actions.append(FileAction(rel, "conflict"))
            errors.append(
                f"Conflict on existing differing file '{rel}'. "
                "Re-run with --backup --force after reviewing diff."
            )
            continue

        backup_rel: str | None = None
        if dry_run:
            actions.append(FileAction(rel, "overwrite"))
            continue

        try:
            if backup:
                backup_target = (
                    dst_root / ".pstack_backups" / timestamp / rel
                )
                backup_target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(dst_file, backup_target)
                backup_rel = backup_target.relative_to(dst_root).as_posix()
            shutil.copy2(src_file, dst_file)
            actions.append(
                FileAction(rel, "overwrite", backup_path=backup_rel)
            )
        except OSError as exc:
            errors.append(f"Failed overwriting {rel}: {exc}")

    return DeploySummary(
        kit_dir=str(src_root),
        target_repo=str(dst_root),
        dry_run=dry_run,
        ok=not errors,
        actions=actions,
        errors=errors,
    )


def _load_json(path: Path, errors: list[str]) -> dict[str, Any] | None:
    if not path.is_file():
        errors.append(f"Missing required JSON file: {path}")
        return None
    try:
        data: Any = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        errors.append(f"Invalid JSON in {path.name}: {exc}")
        return None
    if not isinstance(data, dict):
        errors.append(f"Expected JSON object in {path.name}")
        return None
    return data


def validate_deployment(target_repo: Path) -> ValidationReport:
    """Validate configs, soul.md references, playbooks, and pstack rules."""
    root = target_repo.resolve()
    checks_passed: list[str] = []
    errors: list[str] = []

    if not root.is_dir():
        return ValidationReport(
            target_repo=str(root),
            passed=False,
            errors=[f"Target repo directory not found: {root}"],
        )

    team_cfg = _load_json(root / "config" / "orca_team_config.json", errors)
    pstack_cfg = _load_json(root / "config" / "pstack.config.json", errors)
    jev_cfg = _load_json(root / "config" / "jev_guard.config.json", errors)

    if team_cfg is not None:
        bots = team_cfg.get("bots")
        if not isinstance(bots, list) or len(bots) != 3:
            errors.append("orca_team_config.json must define exactly 3 bots.")
        else:
            writers = 0
            seen_mentions: set[str] = set()
            for bot in bots:
                if not isinstance(bot, dict):
                    errors.append("Bot entry must be a JSON object.")
                    continue
                mention = str(bot.get("mention", ""))
                soul_rel = str(bot.get("soul_file", ""))
                if not mention.startswith("@"):
                    errors.append(f"Invalid bot mention: '{mention}'")
                elif mention in seen_mentions:
                    errors.append(f"Duplicate bot mention: '{mention}'")
                seen_mentions.add(mention)

                soul_path = root / soul_rel
                if not soul_rel or not soul_path.is_file():
                    errors.append(f"Missing soul file for {mention}: {soul_rel}")
                elif not soul_path.read_text(encoding="utf-8").strip():
                    errors.append(f"Empty soul file for {mention}: {soul_rel}")

                if bot.get("can_write_production_code") is True:
                    writers += 1

            if writers != 1:
                errors.append(
                    "Single-Owner violation: expected exactly 1 bot with "
                    f"can_write_production_code=true, found {writers}."
                )
            else:
                checks_passed.append(
                    "orca_team_config.json valid (3 bots, Single-Owner verified)"
                )

    if pstack_cfg is not None:
        principles_rel = str(pstack_cfg.get("principles_file", ""))
        if not principles_rel or not (root / principles_rel).is_file():
            errors.append(f"Missing principles file: {principles_rel}")

        playbooks = pstack_cfg.get("playbooks")
        if not isinstance(playbooks, dict) or not playbooks:
            errors.append("pstack.config.json missing 'playbooks' mapping.")
        else:
            missing_pb = [
                f"{name} -> {rel}"
                for name, rel in playbooks.items()
                if not isinstance(rel, str) or not (root / rel).is_file()
            ]
            if missing_pb:
                errors.append(f"Missing playbook files: {', '.join(missing_pb)}")
            else:
                checks_passed.append(
                    f"pstack.config.json valid ({len(playbooks)} playbooks verified)"
                )

    if jev_cfg is not None:
        cp = jev_cfg.get("cascade_policy")
        if not isinstance(cp, dict):
            errors.append("jev_guard.config.json missing 'cascade_policy'.")
        else:
            s_thr = cp.get("safety_allow_threshold")
            r_thr = cp.get("route_threshold")
            if not (
                isinstance(s_thr, (int, float))
                and 0.5 <= float(s_thr) <= 1.0
                and isinstance(r_thr, (int, float))
                and 0.5 <= float(r_thr) <= 1.0
            ):
                errors.append(
                    "jev_guard.config.json thresholds must be in [0.5, 1.0]."
                )
            else:
                checks_passed.append(
                    "jev_guard.config.json valid (cascade thresholds in range)"
                )

    for script_rel in (
        ".pstack/scripts/verify_gate.py",
        ".pstack/scripts/jev_guard.py",
        "CLAUDE.md",
        "CLAUDE_DEPLOY_RUNBOOK.md",
    ):
        if not (root / script_rel).is_file():
            errors.append(f"Missing required artifact: {script_rel}")
    if not any("Missing required artifact" in e for e in errors):
        checks_passed.append("Core scripts and Claude runbook present")

    return ValidationReport(
        target_repo=str(root),
        passed=not errors,
        checks_passed=checks_passed,
        errors=errors,
    )


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Deploy & verify pstack x Orca kit for Claude execution."
    )
    parser.add_argument(
        "--kit-dir",
        type=Path,
        default=Path.cwd(),
        help="Source directory containing unpacked deployment kit.",
    )
    parser.add_argument(
        "--target-repo",
        type=Path,
        required=True,
        help="Destination repository root.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview file actions without modifying disk.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Overwrite differing destination files.",
    )
    parser.add_argument(
        "--backup",
        action="store_true",
        help="Backup overwritten files under .pstack_backups/.",
    )
    parser.add_argument(
        "--verify-only",
        action="store_true",
        help="Skip copying; only validate target repo integrity.",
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
        help="Output Markdown summary (with --verify-only).",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint."""
    args = _parse_args(argv)
    if args.verify_only:
        report = validate_deployment(args.target_repo)
        if args.json:
            print(json.dumps(asdict(report), indent=2, ensure_ascii=False))
        else:
            print(report.to_markdown())
        return 0 if report.passed else 1

    summary = deploy_kit(
        args.kit_dir,
        args.target_repo,
        dry_run=args.dry_run,
        force=args.force,
        backup=args.backup,
    )
    print(json.dumps(asdict(summary), indent=2, ensure_ascii=False))
    return 0 if summary.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
