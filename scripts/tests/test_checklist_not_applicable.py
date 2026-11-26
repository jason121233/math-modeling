# -*- coding: utf-8 -*-
"""P1-01：2026C 清单的“不适用”必须有理由/锚点，且核心交付不得标不适用。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402
from review_loop import check_2026c  # noqa: E402


class ChecklistNotApplicableTests(unittest.TestCase):
    def _write(self, root: Path, lines: list[str]) -> None:
        (root / "审稿").mkdir(parents=True)
        (root / "审稿" / "2026C_交付清单.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    def test_more_than_three_not_applicable_rejected(self) -> None:
        with support.temp_dir() as tmp:
            root = Path(tmp)
            lines = [
                f"- [x] {item} 不适用：本数据集无该字段，见 `求解/数据/segments.csv` 表 1"
                for item in check_2026c.CHECKLIST_IDS[3:7]
            ]
            self._write(root, lines)
            _checked, _missing, unanchored, _path = check_2026c._checklist(root)
        self.assertTrue(any("上限 3" in item for item in unanchored), unanchored)

    def test_core_item_not_applicable_rejected(self) -> None:
        with support.temp_dir() as tmp:
            root = Path(tmp)
            self._write(root, ["- [x] Q1-01 不适用：本数据无该字段，见 `求解/数据/segments.csv` 表 1"])
            _checked, _missing, unanchored, _path = check_2026c._checklist(root)
        self.assertTrue(any("核心交付不得标不适用" in item for item in unanchored), unanchored)


if __name__ == "__main__":
    unittest.main()
