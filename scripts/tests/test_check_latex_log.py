# -*- coding: utf-8 -*-
"""check_latex_log 测试：三类计数与退出码（不需要 xelatex）。"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

sys.path.insert(0, str(support.SCRIPTS_DIR))
import check_latex_log  # noqa: E402

SAMPLE_LOG = """This is XeTeX, Version 3.141592653
(./论文.tex
! Undefined control sequence.
l.42 \\badmacro
! Emergency stop.
LaTeX Warning: Reference `fig:a' on page 1 undefined on input line 12.
Missing character: There is no 中 in font SimSun!
LaTeX Warning: Citation `ref1' undefined on input line 3.
Overfull \\hbox (3.0pt too wide) in paragraph at lines 8--9
Output written on 论文.pdf (3 pages).
"""


class AnalyzeTests(unittest.TestCase):
    def test_counts(self) -> None:
        counts = check_latex_log.analyze_log(SAMPLE_LOG)
        self.assertEqual(counts["errors"], 2)
        self.assertEqual(counts["undefined_references"], 1)
        self.assertEqual(counts["missing_characters"], 1)
        self.assertEqual(counts["warnings"], 2)
        self.assertEqual(counts["overfull"], 1)

    def test_wrapped_undefined_reference(self) -> None:
        text = "LaTeX Warning: Reference `tab:long' on page 2 undefined on input\nline 77.\n"
        self.assertEqual(check_latex_log.analyze_log(text)["undefined_references"], 1)

    def test_clean_log(self) -> None:
        counts = check_latex_log.analyze_log("Output written on 论文.pdf (1 page).\n")
        self.assertEqual(counts["errors"], 0)


CLEAN_LOG = """This is XeTeX, Version 3.141592653
(./论文.tex
Output written on 论文.pdf (1 page).
"""


class ExitCodeTests(unittest.TestCase):
    def _run(self, log_text: str, *args: str):
        with support.temp_dir() as tmp:
            log = Path(tmp) / "论文.log"
            log.write_text(log_text, encoding="utf-8", newline="\n")
            return support.run_script(support.SCRIPTS_DIR / "check_latex_log.py", str(log), *args)

    def test_default_expect_zero_fails_on_errors(self) -> None:
        result = self._run(SAMPLE_LOG, "--json")
        self.assertEqual(result.returncode, 1)
        payload = json.loads(support.decode(result.stdout))
        self.assertEqual(payload["errors"], 2)
        self.assertFalse(payload["passed"])

    def test_expect_does_not_mask_undefined_or_missing(self) -> None:
        """--expect 只放宽 ^! 行数；未定义引用/缺字必须仍然 FAIL。"""
        result = self._run(SAMPLE_LOG, "--expect", "2", "--json")
        self.assertEqual(result.returncode, 1)
        payload = json.loads(support.decode(result.stdout))
        self.assertFalse(payload["passed"])
        self.assertIn("未定义引用", " ".join(payload["failure_reasons"]))
        self.assertIn("缺字", " ".join(payload["failure_reasons"]))

    def test_clean_log_passes(self) -> None:
        self.assertEqual(self._run(CLEAN_LOG, "--json").returncode, 0)

    def test_missing_file_is_input_error(self) -> None:
        result = support.run_script(
            support.SCRIPTS_DIR / "check_latex_log.py", "不存在的.log", "--json"
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("不存在", support.decode(result.stdout))

    def test_human_output_ascii_markers(self) -> None:
        result = self._run(CLEAN_LOG)
        text = support.decode(result.stdout)
        self.assertIn("[PASS]", text)
        self.assertNotIn("\u2705", text)


if __name__ == "__main__":
    unittest.main()
