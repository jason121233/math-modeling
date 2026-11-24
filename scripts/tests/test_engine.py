# -*- coding: utf-8 -*-
"""engine 测试：非法 finding 不算收敛、收敛判定与轮次写回。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

sys.path.insert(0, str(support.SCRIPTS_DIR))
from review_loop import engine  # noqa: E402
from review_loop import state as state_mod  # noqa: E402


class ConvergenceTests(unittest.TestCase):
    def test_rejected_findings_prevent_convergence(self) -> None:
        """非法 finding 被跳过时不能当"无阻断"收敛。"""
        review_state = state_mod.new_state("2026A")
        converged, reason = engine._decide_convergence(review_state, 0, rejected_count=1)
        self.assertFalse(converged)
        self.assertIn("非法 finding", reason)

    def test_no_blocking_converges(self) -> None:
        review_state = state_mod.new_state("2026A")
        converged, reason = engine._decide_convergence(review_state, 0, rejected_count=0)
        self.assertTrue(converged)
        self.assertIn("无 BLOCK/MAJOR", reason)

    def test_record_and_converge_writes_round(self) -> None:
        review_state = state_mod.new_state("2026A")
        result = engine.record_and_converge(review_state, 1, 0, 2)
        self.assertTrue(result["converged"])
        self.assertEqual([item["round"] for item in review_state.rounds], [1])
        self.assertEqual(review_state.rounds[0]["new_count"], 2)

    def test_record_and_converge_rerun_same_round_upserts(self) -> None:
        review_state = state_mod.new_state("2026A")
        engine.record_and_converge(review_state, 1, 0, 2)
        engine.record_and_converge(review_state, 1, 0, 0)
        self.assertEqual([item["round"] for item in review_state.rounds], [1])
        self.assertEqual(review_state.rounds[0]["new_count"], 0)


if __name__ == "__main__":
    unittest.main()
