"""Unit tests for .pstack/scripts/deploy_bootstrap.py."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import deploy_bootstrap  # noqa: E402


KIT_SOURCE_ROOT = Path(__file__).resolve().parents[3]


class DeployBootstrapTests(unittest.TestCase):
    """Tests for dry-run, conflict protection, backup, and schema validation."""

    def test_dry_run_does_not_write_to_target(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp)
            summary = deploy_bootstrap.deploy_kit(
                KIT_SOURCE_ROOT,
                target,
                dry_run=True,
            )
            self.assertTrue(summary.ok)
            self.assertGreater(len(summary.actions), 5)
            self.assertEqual(list(target.iterdir()), [])

    def test_live_deploy_is_idempotent_and_passes_validation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp)
            first = deploy_bootstrap.deploy_kit(KIT_SOURCE_ROOT, target)
            self.assertTrue(first.ok, first.errors)

            second = deploy_bootstrap.deploy_kit(KIT_SOURCE_ROOT, target)
            self.assertTrue(second.ok)
            self.assertTrue(
                all(a.status == "unchanged" for a in second.actions)
            )

            report = deploy_bootstrap.validate_deployment(target)
            self.assertTrue(report.passed, report.errors)
            self.assertIn("Deployment Integrity Check: **PASS**", report.to_markdown())

    def test_conflict_blocks_without_force_and_backs_up_with_force(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp)
            (target / "CLAUDE.md").write_text("# custom rules\n", encoding="utf-8")

            blocked = deploy_bootstrap.deploy_kit(
                KIT_SOURCE_ROOT,
                target,
                force=False,
            )
            self.assertFalse(blocked.ok)
            self.assertTrue(any("CLAUDE.md" in e for e in blocked.errors))

            forced = deploy_bootstrap.deploy_kit(
                KIT_SOURCE_ROOT,
                target,
                force=True,
                backup=True,
            )
            self.assertTrue(forced.ok, forced.errors)
            overwritten = [
                a for a in forced.actions if a.rel_path == "CLAUDE.md"
            ]
            self.assertEqual(len(overwritten), 1)
            self.assertIsNotNone(overwritten[0].backup_path)
            backup_file = target / str(overwritten[0].backup_path)
            self.assertTrue(backup_file.is_file())
            self.assertEqual(
                backup_file.read_text(encoding="utf-8"),
                "# custom rules\n",
            )

    def test_validation_catches_single_owner_violation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp)
            deploy_bootstrap.deploy_kit(KIT_SOURCE_ROOT, target)
            team_path = target / "config" / "orca_team_config.json"
            data = json.loads(team_path.read_text(encoding="utf-8"))
            for bot in data["bots"]:
                bot["can_write_production_code"] = True
            team_path.write_text(json.dumps(data), encoding="utf-8")

            report = deploy_bootstrap.validate_deployment(target)
            self.assertFalse(report.passed)
            self.assertTrue(
                any("Single-Owner violation" in e for e in report.errors)
            )


if __name__ == "__main__":
    unittest.main()
