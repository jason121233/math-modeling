# -*- coding: utf-8 -*-
"""check_ai_taste 测试：缺失/空文件 exit 2、--threshold 生效、cp936 不崩溃。"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

sys.path.insert(0, str(support.SCRIPTS_DIR))
import check_ai_taste  # noqa: E402

SCRIPT = support.SCRIPTS_DIR / "check_ai_taste.py"

# 含多个 AI 高频词，确保质量分 < 100
AI_ISH_TEXT = "综上所述，" + "值得注意的是，" * 3 + "本文旨在研究该问题。\n" + "显而易见，结果成立。\n"


class AnalyzeTests(unittest.TestCase):
    def test_score_range_and_quality(self) -> None:
        with support.temp_dir() as tmp:
            path = Path(tmp) / "论文.tex"
            path.write_text(AI_ISH_TEXT, encoding="utf-8", newline="\n")
            result = check_ai_taste.analyze_file(path)
        self.assertGreater(result["total_score"], 0)
        self.assertEqual(result["quality_score"], 100 - result["total_score"])
        self.assertTrue(result["grade"].startswith("["))

    def test_latex_commands_are_not_sentence_repetition(self) -> None:
        """回归：LaTeX 命令片段（\\begin{figure}/\\includegraphics/\\input）曾被误判为句式重复，
        导致任何结构完整的论文质量分 0。"""
        tex = (
            "\\section{模型建立}\\label{sec:model}\n"
            + "\\begin{figure}\\centering\\includegraphics[width=0.8\\textwidth]{a.png}"
            "\\caption{图}\\end{figure}\n" * 4
            + "\\begin{equation}\\label{eq:1}x=1\\end{equation}\n" * 3
            + "\\input{5.1.问题1建模}\n\\input{5.2.问题2建模}\n"
            + "正文只有一句话。\n"
        )
        with support.temp_dir() as tmp:
            path = Path(tmp) / "论文.tex"
            path.write_text(tex, encoding="utf-8", newline="\n")
            result = check_ai_taste.analyze_file(path)
        self.assertEqual(result["total_score"], 0, result["checks"])
        self.assertEqual(result["quality_score"], 100)

    def test_ai_flavored_prose_is_caught(self) -> None:
        """真 AI 味正文仍要判不通过（不能因为放宽命令噪声而失去判别力）。"""
        paragraphs = [
            "首先，我们建立了层次分析模型。其次，我们对权重进行了归一化处理。最后，我们得到了综合评分。",
            "首先，考虑数据预处理环节。其次，对缺失值进行插补。最后，形成完整数据集。",
            "首先，分析各因素之间的相关性。其次，构建回归方程。最后，验证模型显著性。",
            "综上所述，该体系具有重要的现实意义。值得注意的是，模型具有广阔的应用前景。",
        ]
        with support.temp_dir() as tmp:
            path = Path(tmp) / "论文.tex"
            path.write_text("\n\n".join(paragraphs), encoding="utf-8", newline="\n")
            result = check_ai_taste.analyze_file(path)
        self.assertGreaterEqual(result["total_score"], 20)
        self.assertLess(result["quality_score"], 80)

    def test_comments_do_not_count(self) -> None:
        """注释里的 AI 高频词不算进正文。"""
        tex = "% 综上所述，值得注意的是，显而易见，众所周知。\n" + "本文给出了一个具体的算例与结果。\n"
        with support.temp_dir() as tmp:
            path = Path(tmp) / "论文.tex"
            path.write_text(tex, encoding="utf-8", newline="\n")
            result = check_ai_taste.analyze_file(path)
        self.assertEqual(result["total_score"], 0, result["checks"])


class CliTests(unittest.TestCase):
    def test_missing_file_exit_2(self) -> None:
        result = support.run_script(SCRIPT, "不存在.tex", "--json")
        self.assertEqual(result.returncode, 2)
        self.assertIn("不存在", support.decode(result.stdout))

    def test_empty_file_exit_2(self) -> None:
        with support.temp_dir() as tmp:
            path = Path(tmp) / "empty.tex"
            path.write_text("", encoding="utf-8", newline="\n")
            result = support.run_script(SCRIPT, str(path), "--json")
        self.assertEqual(result.returncode, 2)
        self.assertIn("空文件", support.decode(result.stdout))

    def test_threshold_is_enforced(self) -> None:
        with support.temp_dir() as tmp:
            path = Path(tmp) / "论文.tex"
            path.write_text(AI_ISH_TEXT, encoding="utf-8", newline="\n")
            strict = support.run_script(SCRIPT, str(path), "--threshold", "100", "--json")
            lenient = support.run_script(SCRIPT, str(path), "--threshold", "0", "--json")
        self.assertEqual(strict.returncode, 1)
        self.assertEqual(lenient.returncode, 0)

    def test_json_fields(self) -> None:
        with support.temp_dir() as tmp:
            path = Path(tmp) / "论文.tex"
            path.write_text(AI_ISH_TEXT, encoding="utf-8", newline="\n")
            result = support.run_script(SCRIPT, str(path), "--json")
        payload = json.loads(support.decode(result.stdout))
        self.assertEqual(payload["status"], "ok")
        self.assertIn("avg_quality", payload)
        self.assertIn("threshold", payload)

    def test_cp936_console_does_not_raise_unicode_error(self) -> None:
        """模拟 cp936 控制台（PYTHONIOENCODING=gbk）：旧版 ✅/🔴 会 UnicodeEncodeError。"""
        with support.temp_dir() as tmp:
            path = Path(tmp) / "论文.tex"
            path.write_text(AI_ISH_TEXT, encoding="utf-8", newline="\n")
            result = support.run_script(
                SCRIPT, str(path), env={"PYTHONIOENCODING": "gbk", "PYTHONUTF8": "0"}
            )
        stderr = support.decode(result.stderr)
        self.assertNotIn("UnicodeEncodeError", stderr)
        self.assertIn(result.returncode, (0, 1))
        self.assertIn("AI味", support.decode(result.stdout))


if __name__ == "__main__":
    unittest.main()
