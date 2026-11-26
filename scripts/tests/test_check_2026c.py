# -*- coding: utf-8 -*-
"""2026 C 领域门测试：Q1–Q4 结构表 + 39 项清单。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

sys.path.insert(0, str(support.SCRIPTS_DIR))
from review_loop.check_2026c import check_2026c  # noqa: E402

_FIXTURES = support.REPO_ROOT / "benchmarks" / "apmcm" / "fixtures"


class Check2026CTests(unittest.TestCase):
    def test_minimal_ok_passes(self) -> None:
        result = check_2026c(_FIXTURES / "minimal-ok" / "2026C")
        self.assertEqual(result["status"], "PASS", result)
        self.assertEqual(result["checklist_checked"], 39)

    def test_missing_q2_q4_fails(self) -> None:
        result = check_2026c(_FIXTURES / "typical-defect" / "2026C")
        self.assertEqual(result["status"], "FAIL", result)
        self.assertIn("2026c_q2", result["failed"])
        self.assertIn("2026c_q4", result["failed"])

    def test_missing_paired_test_fails(self) -> None:
        """只有响应模型、没有配对检验时，Q3 不能算过。"""
        import tempfile
        import shutil

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "2026C"
            shutil.copytree(_FIXTURES / "minimal-ok" / "2026C", root)
            (root / "求解" / "问题1" / "结果" / "配对检验.csv").unlink()
            result = check_2026c(root)
        self.assertEqual(result["status"], "FAIL", result)
        self.assertIn("2026c_q3", result["failed"])


if __name__ == "__main__":
    unittest.main()
