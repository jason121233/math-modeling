# -*- coding: utf-8 -*-
"""check_ai_taste 测试：缺失/空文件 exit 2、--threshold 生效、cp936 不崩溃、适用性（非中文/过短 → skip）。"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

sys.path.insert(0, str(support.SCRIPTS_DIR))
import check_ai_taste  # noqa: E402

SCRIPT = support.SCRIPTS_DIR / "check_ai_taste.py"

# 中性填充：把中文正文拉过适用性下限（200 字），本身不含 AI 高频词。
# 每句句首 6 字各不相同（编号不同），避免被"句式重复"检查命中——那是检查器该抓的。
_CLEAN_SENTENCE = "第{index}组算例的结果已逐项核对，数值与表格保持一致，误差落在允许范围之内。"


def clean_text(start: int, count: int) -> str:
    """段落长短不一（每段句数按 1/3/2/5/4 循环），避免触发"段落长度标准差过小"。"""
    sizes = [1, 3, 2, 5, 4]
    paragraphs: list[str] = []
    index, slot = start, 0
    while index < start + count:
        size = sizes[slot % len(sizes)]
        end = min(index + size, start + count)
        paragraphs.append("".join(_CLEAN_SENTENCE.format(index=i) for i in range(index, end)))
        index, slot = end, slot + 1
    return "\n".join(paragraphs)


# 含多个 AI 高频词，确保质量分 < 100
AI_ISH_TEXT = (
    "综上所述，" + "值得注意的是，" * 3 + "本文旨在研究该问题。\n" + "显而易见，结果成立。\n" + clean_text(101, 12)
)
CLEAN_TEXT = clean_text(1, 30)
ENGLISH_TEXT = "\n".join(
    "We build a optimization model for the hourly dispatch problem and report the numerical results "
    "with units for every sub-question in this section of the paper." for _ in range(12)
)


class ApplicabilityTests(unittest.TestCase):
    def test_short_text_is_not_applicable(self) -> None:
        """回归：提取不到中文时旧版得到"全 0 → 质量分 100"的空洞 PASS。"""
        stats = check_ai_taste.language_stats(["综上所述，值得注意的是，本文旨在研究该问题。"])
        self.assertLess(stats["cjk_chars"], check_ai_taste.CJK_MIN_CHARS)
        self.assertIn("正文过短", check_ai_taste.applicability(stats))

    def test_english_paper_is_not_applicable(self) -> None:
        stats = check_ai_taste.language_stats([ENGLISH_TEXT])
        self.assertIn("非中文论文", check_ai_taste.applicability(stats))

    def test_chinese_paper_is_applicable(self) -> None:
        self.assertIsNone(check_ai_taste.applicability(check_ai_taste.language_stats([AI_ISH_TEXT])))

    def test_latex_commands_are_not_counted_as_english_words(self) -> None:
        """主文件只有 \\input/\\section 等命令：不能因此被判成"非中文论文"。"""
        stats = check_ai_taste.language_stats(["\\documentclass{article}\n\\input{1.摘要}\n\\input{2.问题重述}\n"])
        self.assertLess(stats["cjk_chars"], check_ai_taste.CJK_MIN_CHARS)
        self.assertLess(stats["latin_words"], check_ai_taste.LATIN_MIN_WORDS)
        self.assertIn("正文过短", check_ai_taste.applicability(stats))


class AnalyzeTests(unittest.TestCase):
    def test_score_range_and_quality(self) -> None:
        with support.temp_dir() as tmp:
            path = Path(tmp) / "论文.tex"
            path.write_text(AI_ISH_TEXT, encoding="utf-8", newline="\n")
            result = check_ai_taste.analyze_file(path)
        self.assertGreater(result["total_score"], 0)
        self.assertEqual(result["quality_score"], 100 - result["total_score"])
        self.assertTrue(result["grade"].startswith("["))
        self.assertGreater(result["cjk_chars"], 200)

    def test_latex_commands_are_not_sentence_repetition(self) -> None:
        """回归：LaTeX 命令片段（\\begin{figure}/\\includegraphics/\\input）曾被误判为句式重复，
        导致任何结构完整的论文质量分 0。"""
        tex = (
            "\\section{模型建立}\\label{sec:model}\n"
            + "\\begin{figure}\\centering\\includegraphics[width=0.8\\textwidth]{a.png}"
            "\\caption{图}\\end{figure}\n" * 4
            + "\\begin{equation}\\label{eq:1}x=1\\end{equation}\n" * 3
            + "\\input{5.1.问题1建模}\n\\input{5.2.问题2建模}\n"
            + CLEAN_TEXT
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
        tex = "% 综上所述，值得注意的是，显而易见，众所周知。\n" + CLEAN_TEXT
        with support.temp_dir() as tmp:
            path = Path(tmp) / "论文.tex"
            path.write_text(tex, encoding="utf-8", newline="\n")
            result = check_ai_taste.analyze_file(path)
        self.assertEqual(result["total_score"], 0, result["checks"])
        self.assertNotIn("综上所述", "\n".join(item["phrase"] for check in result["checks"] for item in check["found"]))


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
        self.assertGreaterEqual(payload["language"]["cjk_chars"], 200)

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

    def test_english_paper_exits_3_not_pass(self) -> None:
        """英文论文（APMCM）：规则不适用 → 退出码 3，绝不能输出 PASS 100。"""
        with support.temp_dir() as tmp:
            path = Path(tmp) / "paper.tex"
            path.write_text(ENGLISH_TEXT, encoding="utf-8", newline="\n")
            result = support.run_script(SCRIPT, str(path), "--json")
        self.assertEqual(result.returncode, 3)
        payload = json.loads(support.decode(result.stdout))
        self.assertEqual(payload["status"], "skip")
        self.assertIn("非中文论文", payload["reason"])
        self.assertFalse(payload["passed"])

    def test_short_chinese_text_exits_3(self) -> None:
        with support.temp_dir() as tmp:
            path = Path(tmp) / "论文.tex"
            path.write_text("综上所述，本文建立了模型。", encoding="utf-8", newline="\n")
            result = support.run_script(SCRIPT, str(path), "--json")
        self.assertEqual(result.returncode, 3)
        self.assertIn("正文过短", json.loads(support.decode(result.stdout))["reason"])

    def test_multiple_files_are_weighted_by_chinese_length(self) -> None:
        """分章论文：短而 AI 味重的章节不应与长而干净的章节等权。"""
        with support.temp_dir() as tmp:
            clean = Path(tmp) / "clean.tex"
            flavored = Path(tmp) / "flavored.tex"
            clean.write_text(clean_text(200, 60), encoding="utf-8", newline="\n")
            flavored.write_text(AI_ISH_TEXT, encoding="utf-8", newline="\n")
            result = support.run_script(SCRIPT, str(clean), str(flavored), "--json")
        self.assertEqual(result.returncode, 0, support.decode(result.stderr))
        payload = json.loads(support.decode(result.stdout))
        by_file = {Path(item["file"]).name: item for item in payload["files"]}
        self.assertEqual(by_file["clean.tex"]["index"], 0)
        flavored_index = by_file["flavored.tex"]["index"]
        self.assertGreater(flavored_index, 0)
        expected = round(
            flavored_index * by_file["flavored.tex"]["cjk_chars"]
            / (by_file["clean.tex"]["cjk_chars"] + by_file["flavored.tex"]["cjk_chars"]),
            1,
        )
        self.assertEqual(payload["avg_index"], expected)
        self.assertLess(expected, round(flavored_index / 2, 1), "加权后应明显低于等权平均")


if __name__ == "__main__":
    unittest.main()
