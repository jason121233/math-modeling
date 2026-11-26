# -*- coding: utf-8 -*-
"""P0-02：论文门禁必须拒绝缺失/空白 PDF。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402
from review_loop import gates  # noqa: E402


class PaperPdfTests(unittest.TestCase):
    def test_missing_pdf_fails(self) -> None:
        with support.temp_dir() as tmp:
            root = Path(tmp)
            (root / "论文").mkdir()
            result = gates.gate_paper(root, "2026A")
        self.assertFalse(result["passed"])
        self.assertTrue(any(item["status"] == "FAIL" for item in result["checks"]))

    def test_blank_pdf_fails(self) -> None:
        with support.temp_dir() as tmp:
            root = Path(tmp)
            (root / "论文").mkdir()
            (root / "论文" / "论文.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")
            result = gates.gate_paper(root, "2026A")
        self.assertFalse(result["passed"])


if __name__ == "__main__":
    unittest.main()
