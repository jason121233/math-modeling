# -*- coding: utf-8 -*-
"""P1-14：6 个隐蔽缺陷夹具必须在 bench 中真实存在且可被识别。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402


class NegativeFixtureTests(unittest.TestCase):
    def test_negative_fixtures_exist(self) -> None:
        for name in ("defect-pdf", "defect-log", "defect-numbers", "defect-citations", "defect-source", "defect-ai"):
            path = support.REPO_ROOT / "benchmarks" / "apmcm" / "fixtures" / name / "2026C"
            self.assertTrue(path.is_dir(), name)
            self.assertTrue((path / "论文" / "论文.tex").is_file(), name)

    def test_self_test_cases_cover_negative_fixtures(self) -> None:
        source = (support.SCRIPTS_DIR / "bench_apmcm.py").read_text(encoding="utf-8")
        for name in ("defect-pdf", "defect-log", "defect-numbers", "defect-citations", "defect-source", "defect-ai"):
            self.assertIn(f'"{name}"', source)
        self.assertIn('default=30.0', source)


if __name__ == "__main__":
    unittest.main()
