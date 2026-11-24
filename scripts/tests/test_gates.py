# -*- coding: utf-8 -*-
"""gates 测试：门禁逻辑内联（不再调用不存在的 run_quality_gates.py）。"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

sys.path.insert(0, str(support.SCRIPTS_DIR))
from review_loop import gates  # noqa: E402

SCRIPT = support.SCRIPTS_DIR / "review_loop" / "gates.py"
FRAMEWORK_TEXT = "# 框架设计\n\n核心思想：……\n核心量：$x_t$\n递进：问题一→二→三\n命题树：……\n"


class FrameworkGateTests(unittest.TestCase):
    def test_complete_framework_passes(self) -> None:
        with support.temp_dir() as tmp:
            workspace = Path(tmp) / "2026A"
            target = workspace / "求解" / "模型推导" / "框架设计.md"
            target.parent.mkdir(parents=True)
            target.write_text(FRAMEWORK_TEXT, encoding="utf-8", newline="\n")
            result = gates.gate_framework(workspace)
        self.assertTrue(result["passed"], result)
        self.assertEqual(result["failed"], [])

    def test_missing_framework_fails(self) -> None:
        with support.temp_dir() as tmp:
            result = gates.gate_framework(Path(tmp) / "2026A")
        self.assertFalse(result["passed"])
        self.assertIn("framework_file", result["failed"])


class CodingGateTests(unittest.TestCase):
    def test_empty_question_dir_fails(self) -> None:
        with support.temp_dir() as tmp:
            workspace = Path(tmp) / "2026A"
            (workspace / "求解" / "问题1").mkdir(parents=True)
            result = gates.gate_coding(workspace)
        self.assertFalse(result["passed"])

    def test_non_empty_dirs_pass(self) -> None:
        with support.temp_dir() as tmp:
            workspace = Path(tmp) / "2026A"
            question = workspace / "求解" / "问题1"
            (question / "结果").mkdir(parents=True)
            (question / "图片").mkdir(parents=True)
            (question / "结果" / "out.csv").write_text("1,2\n", encoding="utf-8")
            (question / "图片" / "fig.png").write_bytes(b"x")
            result = gates.gate_coding(workspace)
        self.assertTrue(result["passed"], result)


class PaperGateTests(unittest.TestCase):
    def test_missing_pdf_fails(self) -> None:
        with support.temp_dir() as tmp:
            workspace = Path(tmp) / "2026A"
            (workspace / "论文").mkdir(parents=True)
            (workspace / "论文" / "论文.tex").write_text("\\documentclass{article}\n", encoding="utf-8")
            result = gates.gate_paper(Path(tmp), "2026A")
        self.assertFalse(result["passed"])

    def test_artifact_present_passes(self) -> None:
        """论文侧三件齐（tex/pdf/数字一致）即过；求解侧由 coding 门禁负责。"""
        with support.temp_dir() as tmp:
            workspace = Path(tmp) / "2026A"
            paper = workspace / "论文"
            paper.mkdir(parents=True)
            (paper / "论文.tex").write_text(
                "\\documentclass{article}\n"
                "\\begin{document}\n"
                "\\section{核心公式汇总与建模思路回顾}\n"
                "最优目标值 0.8051，误差 3.2\\%。\n"
                "\\end{document}\n",
                encoding="utf-8",
            )
            (paper / "论文.pdf").write_bytes(b"%PDF-1.4 fake")
            (workspace / "冻结数字.json").write_text(
                json.dumps({"目标值": 0.8051, "误差%": 3.2}, ensure_ascii=False),
                encoding="utf-8",
            )
            result = gates.gate_paper(Path(tmp), "2026A")
        self.assertTrue(result["passed"], result)

    def test_missing_paper_artifact_blocks(self) -> None:
        """论文根本不存在时不能因为"其他项 N/A"而假绿。"""
        with support.temp_dir() as tmp:
            workspace = Path(tmp) / "2026A"
            (workspace / "求解").mkdir(parents=True)
            result = gates.gate_paper(Path(tmp), "2026A")
        self.assertFalse(result["passed"])
        self.assertIn("format", result["missing"])

    def test_numbers_missing_blocks_paper_gate(self) -> None:
        """论文写了但没交 冻结数字.json —— 数字一致性无从验证，不算过。"""
        with support.temp_dir() as tmp:
            workspace = Path(tmp) / "2026A"
            paper = workspace / "论文"
            paper.mkdir(parents=True)
            (paper / "论文.tex").write_text(
                "\\documentclass{article}\n\\begin{document}\n"
                "\\section{核心公式汇总}\n正文 1.0。\n\\end{document}\n",
                encoding="utf-8",
            )
            (paper / "论文.pdf").write_bytes(b"%PDF-1.4 fake")
            result = gates.gate_paper(Path(tmp), "2026A")
        self.assertFalse(result["passed"])
        self.assertIn("numbers", result["missing"])


class CliTests(unittest.TestCase):
    def test_inline_no_external_script(self) -> None:
        """gates 不再依赖 root/scripts/run_quality_gates.py。"""
        source = SCRIPT.read_text(encoding="utf-8")
        self.assertNotIn("import subprocess", source)

    def test_missing_workspace_exit_2(self) -> None:
        result = support.run_script(SCRIPT, "framework", "不存在", "--root", ".")
        self.assertEqual(result.returncode, 2)


if __name__ == "__main__":
    unittest.main()
