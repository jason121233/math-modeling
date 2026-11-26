# -*- coding: utf-8 -*-
"""P0-05：blocking / rejected / errors 任一非零都不得收敛。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402
from review_loop import engine  # noqa: E402
from review_loop import state as state_mod  # noqa: E402


class ConvergenceTests(unittest.TestCase):
    def test_blocking_prevents_convergence(self) -> None:
        for blocking in (1, 2):
            converged, _reason = engine._decide_convergence(state_mod.new_state("2026A"), blocking, rejected_count=0)
            self.assertFalse(converged)

    def test_rejected_prevents_convergence(self) -> None:
        converged, _reason = engine._decide_convergence(state_mod.new_state("2026A"), 0, rejected_count=1)
        self.assertFalse(converged)

    def test_zero_blocking_converges(self) -> None:
        converged, reason = engine._decide_convergence(state_mod.new_state("2026A"), 0, rejected_count=0)
        self.assertTrue(converged, reason)


if __name__ == "__main__":
    unittest.main()
