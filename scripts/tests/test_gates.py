# -*- coding: utf-8 -*-
"""gates 测试：门禁逻辑内联（不再调用不存在的 run_quality_gates.py）。"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

sys.path.insert(0, str(support.SCRIPTS_DIR))
from review_loop import gates  # noqa: E402

SCRIPT = support.SCRIPTS_DIR / "review_loop" / "gates.py"
FRAMEWORK_TEXT = "# 框架设计\n\n核心思想：……\n核心量：$x_t$\n递进：问题一→二→三\n命题树：……\n"


def _filler(count: int = 12) -> str:
    """中性正文：句首各不相同、段落长短不一、不含 AI 高频词（check_ai_taste 指数为 0）。

    check_ai_taste 只对中文正文 ≥200 字的论文做判定（否则 SKIP → paper 门"未能验证"），
    所以"论文侧齐即过"的夹具必须长到可评估，且本身不能带 AI 味。
    """
    sizes = [1, 3, 2, 4]
    paragraphs: list[str] = []
    index, slot = 1, 0
    while index <= count:
        size = sizes[slot % len(sizes)]
        end = min(index + size, count + 1)
        paragraphs.append(
            "".join(
                f"第{step}步把上一步的输出当作输入，核对单位后代入公式，结果写回结果文件并保留四位小数。"
                for step in range(index, end)
            )
        )
        index, slot = end, slot + 1
    return "\n".join(paragraphs)


PAPER_BODY = (
    "\\documentclass{article}\n"
    "\\begin{document}\n"
    "\\begin{abstract}\n针对问题一建立规划模型，最优目标值 0.8051，误差 3.2\\%。\n\\end{abstract}\n"
    "\\section{核心公式汇总与建模思路回顾}\n"
    "最优目标值 0.8051\\cite{ref-a}，误差 3.2\\%\\cite{ref-b}。\n"
    + _filler()
    + "\n\\begin{thebibliography}{9}\n\\bibitem{ref-a}\n\\bibitem{ref-b}\n\\end{thebibliography}\n"
    + "\\end{document}\n"
)


def _report(rate_line: str, extra: str = "") -> str:
    filler = "独立验算员用不同方法复算了关键数值，逐项与求解输出比对。" * 4
    return f"# 验算报告\n\n{rate_line}\n\n{filler}\n{extra}\n"


def _write_paper_sources(workspace: Path) -> None:
    """paper 门夹具的知识来源登记：本文没有公式，登记一条通用说明即可 PASS。"""
    derivation = workspace / "审稿" / "知识来源自推导.md"
    derivation.parent.mkdir(parents=True, exist_ok=True)
    derivation.write_text("# 说明\n\n本文只做定性讨论，未采用外部模型。\n", encoding="utf-8", newline="\n")
    registry = workspace / "results" / "sources.json"
    registry.parent.mkdir(parents=True, exist_ok=True)
    registry.write_text(
        json.dumps(
            {
                "schemaVersion": "1.3.0",
                "entries": [
                    {
                        "key": "paper-only",
                        "type": "reference",
                        "statement": "本文不含关键模型或公式",
                        "sourceStatus": "generic-self-derived",
                        "derivationRef": "审稿/知识来源自推导.md",
                    }
                ],
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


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
            (question / "问题1_求解.py").write_text("print('ok')\n", encoding="utf-8")
            result = gates.gate_coding(workspace)
        self.assertTrue(result["passed"], result)

    def test_question_without_script_fails(self) -> None:
        """结果/图片都在但没有求解脚本：无法复现，编码门不过。"""
        with support.temp_dir() as tmp:
            workspace = Path(tmp) / "2026A"
            question = workspace / "求解" / "问题1"
            (question / "结果").mkdir(parents=True)
            (question / "图片").mkdir(parents=True)
            (question / "结果" / "out.csv").write_text("1,2\n", encoding="utf-8")
            (question / "图片" / "fig.png").write_bytes(b"x")
            result = gates.gate_coding(workspace)
        self.assertFalse(result["passed"])
        self.assertIn(".py 脚本", result["checks"][0]["detail"])

    def test_syntax_error_script_fails(self) -> None:
        with support.temp_dir() as tmp:
            workspace = Path(tmp) / "2026A"
            question = workspace / "求解" / "问题1"
            (question / "结果").mkdir(parents=True)
            (question / "图片").mkdir(parents=True)
            (question / "结果" / "out.csv").write_text("1,2\n", encoding="utf-8")
            (question / "图片" / "fig.png").write_bytes(b"x")
            (question / "问题1_求解.py").write_text("def broken(:\n    pass\n", encoding="utf-8")
            result = gates.gate_coding(workspace)
        self.assertFalse(result["passed"])
        self.assertIn("问题1_求解.py:1", result["checks"][0]["detail"])


class VerifierGateTests(unittest.TestCase):
    def _run(self, text: str, thresholds: dict | None = None) -> dict:
        with support.temp_dir() as tmp:
            workspace = Path(tmp) / "2026A"
            target = workspace / "求解" / "verifier-report.md"
            target.parent.mkdir(parents=True)
            target.write_text(text, encoding="utf-8")
            return gates.gate_verifier(workspace, thresholds)

    def test_missing_report_fails(self) -> None:
        with support.temp_dir() as tmp:
            result = gates.gate_verifier(Path(tmp) / "2026A")
        self.assertFalse(result["passed"])
        self.assertIn("verifier_report", result["failed"])

    def test_low_rate_passes(self) -> None:
        result = self._run(_report("- **分歧率**：8.0%"))
        self.assertTrue(result["passed"], result)
        self.assertEqual(result["rate"], 8.0)
        self.assertEqual(result["checks"][1]["verdict"], "PASS")

    def test_fraction_rate_is_normalized(self) -> None:
        self.assertEqual(gates.parse_disagreement_rate("分歧率: 0.08"), 8.0)
        self.assertEqual(gates.parse_disagreement_rate("分歧率：8"), 8.0)
        self.assertEqual(gates.parse_disagreement_rate("不一致率 = 12.5％"), 12.5)
        self.assertEqual(gates.parse_disagreement_rate("差异率: 0.5"), 50.0)

    def test_threshold_prose_is_not_mistaken_for_a_value(self) -> None:
        """阈值说明「分歧率 <10% 判 PASS」没有分隔符，不能被当成实测值。"""
        self.assertIsNone(gates.parse_disagreement_rate("分歧率 <10% 判 PASS；>30% 判 FAIL"))

    def test_high_rate_fails(self) -> None:
        result = self._run(_report("分歧率：31%"))
        self.assertFalse(result["passed"])
        self.assertEqual(result["checks"][1]["verdict"], "FAIL")

    def test_suspect_band_requires_arbitration(self) -> None:
        no_arbitration = self._run(_report("分歧率：15%"))
        self.assertFalse(no_arbitration["passed"])
        self.assertIn("verifier_arbitration", no_arbitration["failed"])
        arbitrated = self._run(_report("分歧率：15%", extra="## 仲裁\n经第三方复算，差异来自舍入，采信原结果。"))
        self.assertTrue(arbitrated["passed"], arbitrated)

    def test_boundaries_follow_threshold_note(self) -> None:
        """恰好 10% / 30% 都落在 SUSPECT 区间（PASS 要求 <10%，FAIL 要求 >30%）。"""
        self.assertEqual(gates._rate_verdict(10.0, None)[0], "SUSPECT")
        self.assertEqual(gates._rate_verdict(30.0, None)[0], "SUSPECT")
        self.assertEqual(gates._rate_verdict(9.99, None)[0], "PASS")
        self.assertEqual(gates._rate_verdict(30.01, None)[0], "FAIL")
        self.assertEqual(gates._rate_verdict(20.0, {"verify": {"passBelow": 0.05, "failAbove": 0.25}})[0], "SUSPECT")
        self.assertEqual(gates._rate_verdict(24.0, {"verify": {"passBelow": 0.05, "failAbove": 0.25}})[0], "SUSPECT")
        self.assertEqual(gates._rate_verdict(26.0, {"verify": {"passBelow": 0.05, "failAbove": 0.25}})[0], "FAIL")

    def test_missing_rate_fails(self) -> None:
        """SKILL 要求验算报告必须写分歧率；缺分歧率不能再靠 report 的 PASS 混过去。"""
        result = self._run("# 验算报告\n\n全部关键数值一致，未发现差异。\n" + "说明" * 80)
        self.assertFalse(result["passed"], result)
        self.assertEqual(result["checks"][1]["status"], "FAIL")
        self.assertIn("必须写明分歧率", result["checks"][1]["detail"])

    def test_too_short_report_fails(self) -> None:
        result = self._run("分歧率：5%")
        self.assertFalse(result["passed"])


class PaperGateTests(unittest.TestCase):
    def test_missing_pdf_fails(self) -> None:
        with support.temp_dir() as tmp:
            workspace = Path(tmp) / "2026A"
            (workspace / "论文").mkdir(parents=True)
            (workspace / "论文" / "论文.tex").write_text("\\documentclass{article}\n", encoding="utf-8")
            result = gates.gate_paper(Path(tmp), "2026A")
        self.assertFalse(result["passed"])

    def test_artifact_present_passes(self) -> None:
        """论文侧齐（tex/pdf/摘要数字/冻结数字）即过；求解侧由 coding 门禁负责。"""
        with support.temp_dir() as tmp:
            workspace = Path(tmp) / "2026A"
            paper = workspace / "论文"
            paper.mkdir(parents=True)
            (paper / "论文.tex").write_text(PAPER_BODY, encoding="utf-8")
            (paper / "论文.pdf").write_bytes(b"%PDF-1.4 fake")
            (workspace / "冻结数字.json").write_text(
                json.dumps({"目标值": 0.8051, "误差%": 3.2}, ensure_ascii=False),
                encoding="utf-8",
            )
            _write_paper_sources(workspace)
            result = gates.gate_paper(Path(tmp), "2026A")
        self.assertTrue(result["passed"], result)
        self.assertEqual(gates.exit_code_for_gate(result), 0)
        self.assertEqual({item["id"]: item["status"] for item in result["checks"]}["ai_taste"], "PASS")

    def _short_paper_workspace(self, tmp: str) -> Path:
        """正文过短（英文 <200 词）的工作区：只有 ai_taste 无法评估，其余项齐。"""
        workspace = Path(tmp) / "2026A"
        paper = workspace / "论文"
        paper.mkdir(parents=True)
        (paper / "论文.tex").write_text(
            "\\documentclass{article}\n\\begin{document}\n"
            "\\begin{abstract}We obtain an objective of 0.8051 with an error of 3.2\\%.\\end{abstract}\n"
            "\\section{核心公式汇总}\nThe objective is 0.8051\\cite{ref-a} and the error is 3.2\\%.\n"
            + "All computations were repeated on a second machine and the tables were regenerated.\n" * 8
            + "\\begin{thebibliography}{9}\n\\bibitem{ref-a}\n\\end{thebibliography}\n"
            + "\\end{document}\n",
            encoding="utf-8",
        )
        (paper / "论文.pdf").write_bytes(b"%PDF-1.4 fake")
        (workspace / "冻结数字.json").write_text(
            json.dumps({"objective": 0.8051, "error_pct": 3.2}), encoding="utf-8"
        )
        _write_paper_sources(workspace)
        return workspace

    def test_short_paper_leaves_ai_taste_unverified(self) -> None:
        """正文过短（中英文都不足下限）时 ai_taste 无法评估：paper 门不得假绿，退出码 3。"""
        with support.temp_dir() as tmp:
            self._short_paper_workspace(tmp)
            result = gates.gate_paper(Path(tmp), "2026A")
        self.assertEqual(result["failed"], [])
        self.assertEqual(result["missing"], [])
        self.assertEqual(result["unverified"], ["ai_taste", "citations"], result)
        self.assertEqual(gates.exit_code_for_gate(result), 3)

    def test_soft_ai_taste_is_skip_not_pass(self) -> None:
        """显式 --soft ai_taste 只把 SKIP 记成降级；paper 门仍 exit 3，不能变绿。"""
        with support.temp_dir() as tmp:
            self._short_paper_workspace(tmp)
            result = gates.gate_paper(Path(tmp), "2026A", soft=("ai_taste",), soft_reason="正文过短")
        self.assertEqual(result["failed"], [])
        self.assertEqual(result["unverified"], ["citations"], result)
        self.assertEqual(result["downgraded"], ["ai_taste"], result)
        self.assertEqual(gates.exit_code_for_gate(result), 3)
        statuses = {item["id"]: item["status"] for item in result["checks"]}
        self.assertEqual(statuses["ai_taste"], "SKIP")  # SKIP 就是 SKIP，不改写成 PASS
        self.assertFalse(
            {item["id"]: item["blocking"] for item in result["checks"]}["ai_taste"]
        )

    def test_cli_soft_is_scoped_to_paper_gate(self) -> None:
        """CLI：paper 门接受 --soft；别的门禁传 --soft 必须报输入错误（2），不得静默忽略。"""
        with support.temp_dir() as tmp:
            self._short_paper_workspace(tmp)
            ok = support.run_script(
                SCRIPT, "paper", "2026A", "--root", tmp, "--soft", "ai_taste", "--json"
            )
            wrong = support.run_script(SCRIPT, "framework", "2026A", "--root", tmp, "--soft", "ai_taste", "--json")
        self.assertEqual(ok.returncode, 3, support.decode(ok.stdout))
        self.assertEqual(wrong.returncode, 2)
        self.assertIn("仅 paper 门", json.loads(support.decode(wrong.stdout))["error"])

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
                "\\begin{abstract}正文 1.0。\\end{abstract}\n"
                "\\section{核心公式汇总}\n正文 1.0。\n\\end{document}\n",
                encoding="utf-8",
            )
            (paper / "论文.pdf").write_bytes(b"%PDF-1.4 fake")
            result = gates.gate_paper(Path(tmp), "2026A")
        self.assertFalse(result["passed"])
        self.assertIn("numbers", result["missing"])

    def test_paper_without_abstract_fails_format(self) -> None:
        with support.temp_dir() as tmp:
            workspace = Path(tmp) / "2026A"
            paper = workspace / "论文"
            paper.mkdir(parents=True)
            (paper / "论文.tex").write_text(
                "\\documentclass{article}\n\\begin{document}\n\\section{核心公式汇总}\n正文 1.0。\n\\end{document}\n",
                encoding="utf-8",
            )
            (paper / "论文.pdf").write_bytes(b"%PDF-1.4 fake")
            (workspace / "冻结数字.json").write_text(json.dumps({"x": 1.0}), encoding="utf-8")
            result = gates.gate_paper(Path(tmp), "2026A")
        self.assertFalse(result["passed"])
        self.assertIn("format", result["failed"])

    def test_unverified_paper_gate_exits_3(self) -> None:
        """产物在、没有失败项、但有检查项未能验证：退出码 3，不是 0 也不是 1。"""
        payload = {
            "gate": "paper",
            "passed": False,
            "failed": [],
            "missing": [],
            "unverified": ["ai_taste"],
            "all_pass": False,
        }
        self.assertEqual(gates.exit_code_for_gate(payload), 3)
        failed = dict(payload, failed=["format"], unverified=[])
        self.assertEqual(gates.exit_code_for_gate(failed), 1)
        self.assertEqual(gates.exit_code_for_gate({"gate": "framework", "passed": False}), 1)
        self.assertEqual(gates.exit_code_for_gate({"gate": "coding", "passed": True}), 0)


class CliTests(unittest.TestCase):
    def test_inline_no_external_script(self) -> None:
        """gates 不再依赖 root/scripts/run_quality_gates.py。"""
        source = SCRIPT.read_text(encoding="utf-8")
        self.assertNotIn("import subprocess", source)

    def test_missing_workspace_exit_2(self) -> None:
        result = support.run_script(SCRIPT, "framework", "不存在", "--root", ".")
        self.assertEqual(result.returncode, 2)

    def test_verifier_cli_pass(self) -> None:
        with support.temp_dir() as tmp:
            workspace = Path(tmp) / "2026A"
            (workspace / "求解").mkdir(parents=True)
            (workspace / "求解" / "verifier-report.md").write_text(_report("分歧率：5%"), encoding="utf-8")
            done = support.run_script(SCRIPT, "verifier", "2026A", "--root", tmp)
        self.assertEqual(done.returncode, 0, support.decode(done.stderr))
        self.assertEqual(json.loads(support.decode(done.stdout))["rate"], 5.0)


if __name__ == "__main__":
    unittest.main()
