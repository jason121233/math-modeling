# -*- coding: utf-8 -*-
"""P0-01：--allow-missing 只能豁免 compile/figures/paper，且 paper 要显式声明。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402
from review_loop import verify_all  # noqa: E402


class AllowMissingTests(unittest.TestCase):
    def test_whitelist_is_minimal(self) -> None:
        self.assertEqual(verify_all._ALLOW_MISSING_WHITELIST, frozenset({"compile", "figures", "paper"}))

    def test_paper_requires_explicit_flag(self) -> None:
        with support.temp_dir() as tmp:
            root = Path(tmp)
            with self.assertRaises(ValueError):
                verify_all.summarize_checks([], allow_missing=["paper"], allow_no_paper=False)


if __name__ == "__main__":
    unittest.main()
