"""Unit tests for .pstack/scripts/jev_guard.py (unittest & pytest ready)."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
from typing import Sequence
import unittest

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import jev_guard  # noqa: E402


class _StubClient:
    def __init__(self, label: str, confidence: float) -> None:
        self._label = label
        self._confidence = confidence

    def choose(
        self,
        question: str,
        state: str,
        choices: Sequence[str],
    ) -> jev_guard.RawDecision:
        return jev_guard.RawDecision(
            label=self._label,
            confidence=self._confidence,
            source="stub",
        )


class JevGuardTests(unittest.TestCase):
    """Test suite for deterministic denylist, config loading, and cascade."""

    def test_load_guard_config_reads_custom_thresholds_and_denylist(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_dir = root / "config"
            cfg_dir.mkdir()
            (cfg_dir / "jev_guard.config.json").write_text(
                json.dumps(
                    {
                        "cascade_policy": {
                            "safety_allow_threshold": 0.95,
                            "route_threshold": 0.90,
                        },
                        "extra_deny_regexes": [r"docker\s+system\s+prune"],
                    }
                ),
                encoding="utf-8",
            )
            cfg = jev_guard.load_guard_config(root)
            self.assertAlmostEqual(cfg.policy.safety_allow_threshold, 0.95)
            self.assertEqual(len(cfg.extra_deny_patterns), 1)

            client = _StubClient("safe", 0.99)
            dec = jev_guard.evaluate_tool_safety(
                "docker system prune -af",
                client=client,
                policy=cfg.policy,
                extra_deny_patterns=cfg.extra_deny_patterns,
            )
            self.assertEqual(dec.action, "deny")

    def test_deterministic_denylist_overrides_overconfident_model(self) -> None:
        client = _StubClient(label="safe", confidence=0.99)
        decision = jev_guard.evaluate_tool_safety(
            "git push origin main --force",
            client=client,
        )
        self.assertEqual(decision.action, "deny")
        self.assertEqual(decision.source, "deterministic_rule")

    def test_cascade_escalates_medium_confidence_safety(self) -> None:
        client = _StubClient(label="safe", confidence=0.85)
        decision = jev_guard.evaluate_tool_safety(
            "rm old_cache.db",
            client=client,
        )
        self.assertEqual(decision.action, "require_human")
        self.assertTrue(decision.escalated)

    def test_safety_allows_high_confidence_benign_command(self) -> None:
        client = _StubClient(label="safe", confidence=0.97)
        decision = jev_guard.evaluate_tool_safety("pytest -q", client=client)
        self.assertEqual(decision.action, "allow")
        self.assertFalse(decision.escalated)

    def test_route_playbook_escalates_on_uncertain_or_low_confidence(
        self,
    ) -> None:
        low_conf = _StubClient(label="feature", confidence=0.72)
        res1 = jev_guard.route_playbook("maybe refactor auth?", client=low_conf)
        self.assertEqual(res1.action, "escalate_to_lead")
        self.assertTrue(res1.escalated)

        high_conf = _StubClient(label="bugfix", confidence=0.93)
        res2 = jev_guard.route_playbook(
            "fix KeyError in parser",
            client=high_conf,
        )
        self.assertEqual(res2.action, "bugfix")
        self.assertFalse(res2.escalated)


if __name__ == "__main__":
    unittest.main()
