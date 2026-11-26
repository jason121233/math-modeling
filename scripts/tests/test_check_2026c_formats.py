# -*- coding: utf-8 -*-
"""P2-02/P3-03：阈值别名统一、宽矩阵与三问题面清单。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402
from review_loop import check_2026c  # noqa: E402


class Check2026CFormatTests(unittest.TestCase):
    def test_wide_confusion_metrics(self) -> None:
        table = check_2026c.CsvTable(
            path=Path("matrix.csv"),
            header=["true", "flat", "mod", "tv"],
            rows=[["flat", "10", "1", "0"], ["mod", "1", "9", "1"], ["tv", "0", "1", "10"]],
        )
        metrics = check_2026c._confusion_metrics(table)
        self.assertIsNotNone(metrics)
        accuracy, balanced, macro_f1 = metrics
        self.assertGreater(accuracy, 0.8)
        self.assertGreater(balanced, 0.8)
        self.assertGreater(macro_f1, 0.8)

    def test_q2_threshold_alias_is_numeric(self) -> None:
        table = check_2026c.CsvTable(
            path=Path("threshold.csv"),
            header=["档位", "门槛", "保真度"],
            rows=[["可用", "0.50", "0.92"], ["可识别", "0.70", "0.78"], ["高可信", "0.85", "0.56"]],
        )
        self.assertEqual(check_2026c._numeric_values(table, ("threshold", "阈值", "门槛", "档位值", "门槛值")), [0.5, 0.7, 0.85])
        # 门槛是数值列；档位是标签列，不能被 _column 误取成阈值
        self.assertEqual(check_2026c._column(table, ("threshold", "阈值", "门槛")), 1)

    def test_checklist_ids_follow_problem_metadata(self) -> None:
        ids = check_2026c._checklist_ids(questions=3, count=30)
        self.assertEqual(len(ids), 30)
        self.assertEqual(ids[0], "Q1-01")
        self.assertEqual(ids[-1], "Q3-10")
        self.assertNotIn("Q4-01", ids)


if __name__ == "__main__":
    unittest.main()
