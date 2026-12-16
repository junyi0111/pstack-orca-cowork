"""Unit tests for .pstack/scripts/verify_gate.py (unittest & pytest ready)."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import verify_gate  # noqa: E402


class VerifyGateTests(unittest.TestCase):
    """Test suite for deterministic pstack verification checks."""

    def test_load_gate_config_reads_overrides_and_handles_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            default_cfg = verify_gate.load_gate_config(root)
            self.assertEqual(default_cfg.timeout_seconds, 120)
            self.assertIn("main", default_cfg.protected_branches)

            cfg_dir = root / "config"
            cfg_dir.mkdir()
            (cfg_dir / "pstack.config.json").write_text(
                json.dumps(
                    {
                        "protected_branches": ["main", "release"],
                        "default_base_ref": "develop",
                        "timeout_seconds": 60,
                        "strict_tdd": True,
                        "test_command": "pytest -q",
                    }
                ),
                encoding="utf-8",
            )
            loaded = verify_gate.load_gate_config(root)
            self.assertEqual(loaded.timeout_seconds, 60)
            self.assertEqual(loaded.base_ref, "develop")
            self.assertTrue(loaded.strict_tdd)
            self.assertIn("release", loaded.protected_branches)
            self.assertEqual(loaded.test_command, "pytest -q")

    def test_git_isolation_blocks_main_and_allows_feature(self) -> None:
        with mock.patch.object(
            verify_gate,
            "_run_cmd",
            return_value=(0, "main\n", "", 0.01),
        ):
            main_res = verify_gate.check_git_isolation(
                Path("."),
                allow_main=False,
            )
            self.assertFalse(main_res.passed)

        with mock.patch.object(
            verify_gate,
            "_run_cmd",
            return_value=(0, "feat/TASK-001\n", "", 0.01),
        ):
            feat_res = verify_gate.check_git_isolation(
                Path("."),
                allow_main=False,
            )
            self.assertTrue(feat_res.passed)

    def test_unslop_detects_bare_except_and_breakpoint(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bad_file = root / "sample.py"
            bad_file.write_text(
                "def f():\n"
                "    try:\n"
                "        breakpoint()\n"
                "    except:\n"
                "        pass\n",
                encoding="utf-8",
            )
            result = verify_gate.check_unslop_artifacts(root)
            self.assertFalse(result.passed)
            self.assertTrue(any("debug_breakpoint" in d for d in result.details))
            self.assertTrue(any("bare_except" in d for d in result.details))

    def test_unslop_passes_on_clean_code(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            clean_file = root / "clean.py"
            clean_file.write_text(
                "def add(a: int, b: int) -> int:\n    return a + b\n",
                encoding="utf-8",
            )
            result = verify_gate.check_unslop_artifacts(root)
            self.assertTrue(result.passed)

    def test_tdd_commit_order_pass_and_strict_fail(self) -> None:
        impl_first_log = "__COMMIT__abc1234\napp.py\n"
        with mock.patch.object(
            verify_gate,
            "_run_cmd",
            return_value=(0, impl_first_log, "", 0.01),
        ):
            warn_res = verify_gate.check_tdd_commits(
                Path("."),
                base_ref="main",
                strict=False,
            )
            self.assertTrue(warn_res.passed)

            strict_res = verify_gate.check_tdd_commits(
                Path("."),
                base_ref="main",
                strict=True,
            )
            self.assertFalse(strict_res.passed)

        test_first_log = "__COMMIT__def5678\ntests/test_app.py\n"
        with mock.patch.object(
            verify_gate,
            "_run_cmd",
            return_value=(0, test_first_log, "", 0.01),
        ):
            pass_res = verify_gate.check_tdd_commits(
                Path("."),
                base_ref="main",
                strict=True,
            )
            self.assertTrue(pass_res.passed)

    def test_default_test_cmd_uses_pstack_scripts_tests(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".pstack" / "scripts" / "tests").mkdir(parents=True)
            with mock.patch.object(
                verify_gate.importlib.util,
                "find_spec",
                return_value=None,
            ):
                cmd = verify_gate._default_test_cmd(root)
            self.assertEqual(
                cmd,
                [
                    sys.executable,
                    "-m",
                    "unittest",
                    "discover",
                    "-s",
                    ".pstack/scripts/tests",
                ],
            )

    def test_markdown_report_renders_table(self) -> None:
        report = verify_gate.GateReport(
            repo_root="/demo/repo",
            passed=True,
            checks=[
                verify_gate.CheckResult("unit_tests", True, "5 passed", 0.42),
            ],
            total_duration_sec=0.42,
        )
        md = report.to_markdown()
        self.assertIn("### Verify Gate Report: **PASS**", md)
        self.assertIn("| `unit_tests` | PASS | 0.42s | 5 passed |", md)

    @unittest.skipUnless(shutil.which("git"), "git binary not installed")
    def test_real_git_repo_isolation_integration(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            subprocess.run(
                ["git", "init", "-b", "main"],
                cwd=str(root),
                check=True,
                capture_output=True,
            )
            res = verify_gate.check_git_isolation(root, allow_main=False)
            self.assertFalse(res.passed)

    def test_lint_fallback_fails_on_syntax_warning(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "bad_escape.py").write_text(
                'x = "\\|"\n',
                encoding="utf-8",
            )
            with mock.patch.object(
                verify_gate.shutil,
                "which",
                return_value=None,
            ):
                res = verify_gate.check_lint_and_syntax(root)
            self.assertFalse(res.passed)


if __name__ == "__main__":
    unittest.main()
