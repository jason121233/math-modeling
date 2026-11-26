# -*- coding: utf-8 -*-
"""G1 数字单一来源闸门测试。"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

sys.path.insert(0, str(support.SCRIPTS_DIR))
from review_loop.number_trace import check_traceability  # noqa: E402


def _paper(text: str) -> str:
    return (
        "\\documentclass{article}\n"
        "\\begin{document}\n"
        "\\begin{abstract}\n"
        f"{text}\n"
        "\\end{abstract}\n"
        "\\section{核心公式汇总}\n"
        f"{text}\n"
        "\\end{document}\n"
    )


def _write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


class NumberTraceTests(unittest.TestCase):
    def _check(self, tmp: str, body: str, registry: object | None = None, path: str = "求解/问题1/结果/冻结数字.json"):
        workspace = Path(tmp)
        paper = workspace / "论文"
        paper.mkdir(parents=True, exist_ok=True)
        (paper / "论文.tex").write_text(body, encoding="utf-8", newline="\n")
        if registry is not None:
            source = workspace / "求解" / "问题1" / "结果" / "指标.csv"
            source.parent.mkdir(parents=True, exist_ok=True)
            rows = [("指标", "值")]
            entries: dict[str, object] = {}
            for key, value in registry.items() if isinstance(registry, dict) else []:
                raw = value.get("value", value.get("值")) if isinstance(value, dict) else value
                if isinstance(raw, (int, float)) and not isinstance(raw, bool):
                    rows.append((key, str(raw)))
                    if isinstance(value, dict):
                        value = dict(value)
                        value.setdefault("值", raw)
                    else:
                        value = {"值": raw}
                    value["来源"] = "求解/问题1/结果/指标.csv"
                    value.setdefault("sourceKey", "值")
                    entries[key] = value
                else:
                    entries[key] = value
            source.write_text("\n".join(",".join(row) for row in rows) + "\n", encoding="utf-8")
            _write_json(workspace / path, entries)
        return check_traceability(workspace, paper)

    def test_registry_value_traceable(self) -> None:
        with support.temp_dir() as tmp:
            result = self._check(tmp, _paper("目标值 0.8051，误差 3.2\\%。"), {"目标值": 0.8051, "误差": 3.2})
        self.assertEqual(result["status"], "PASS", result)

    def test_metric_name_must_match_value(self) -> None:
        """召回率 0.93 不能靠数值追到 accuracy=0.93。"""
        with support.temp_dir() as tmp:
            result = self._check(
                tmp,
                _paper("模型召回率 0.93，准确率 0.88。"),
                {"accuracy": 0.93, "recall": 0.88},
            )
        self.assertEqual(result["status"], "FAIL", result)
        self.assertIn("0.93", result["detail"])

    def test_matching_metric_name_passes(self) -> None:
        with support.temp_dir() as tmp:
            result = self._check(
                tmp,
                _paper("模型召回率 0.93，准确率 0.88。"),
                {"accuracy": 0.88, "recall": 0.93},
            )
        self.assertEqual(result["status"], "PASS", result)

    def test_untraceable_number_fails(self) -> None:
        with support.temp_dir() as tmp:
            result = self._check(tmp, _paper("目标值 0.2622。"), {"目标值": 0.2327})
        self.assertEqual(result["status"], "FAIL", result)
        self.assertIn("0.2622", result["detail"])

    def test_decimal_after_di_bu_shi_jie_gou_bian_hao(self) -> None:
        """“第 0.93 项”不是章节编号，不能当结构数字跳过。"""
        with support.temp_dir() as tmp:
            result = self._check(tmp, _paper("第 0.93 项给出结果。"), {"x": 1})
        self.assertEqual(result["status"], "FAIL", result)
        self.assertIn("0.93", result["detail"])

    def test_metric_label_outside_36_chars_still_binds(self) -> None:
        """指标名与数字之间隔开 36 字符以上，也不能把召回率追到 accuracy。"""
        filler = "本文先核对单位与数据口径再比较情景结果" * 3
        with support.temp_dir() as tmp:
            result = self._check(
                tmp,
                _paper(f"召回率{filler} 0.93。"),
                {"accuracy": 0.93},
            )
        self.assertEqual(result["status"], "FAIL", result)
        self.assertIn("0.93", result["detail"])

    def test_integer_token_does_not_match_fraction(self) -> None:
        """0 不能靠四舍五入匹配 0.064——这是旧 numbers 检查最危险的假绿。"""
        with support.temp_dir() as tmp:
            result = self._check(tmp, _paper("共 0 个样本。"), {"误差": 0.064})
        self.assertEqual(result["status"], "FAIL", result)
        self.assertIn("0", result["detail"])

    def test_same_key_conflict_fails(self) -> None:
        with support.temp_dir() as tmp:
            workspace = Path(tmp)
            paper = workspace / "论文"
            paper.mkdir(parents=True)
            (paper / "论文.tex").write_text(_paper("目标值 0.1。"), encoding="utf-8")
            _write_json(workspace / "求解/问题1/冻结数字.json", {"目标值": 0.1})
            _write_json(workspace / "求解/问题2/冻结数字.json", {"目标值": 0.2})
            result = check_traceability(workspace, paper)
        self.assertEqual(result["status"], "FAIL", result)
        self.assertIn("同 key 不同值", result["detail"])

    def test_unknown_placeholder_fails(self) -> None:
        with support.temp_dir() as tmp:
            result = self._check(tmp, _paper("目标值 {{missing}}。"), {"objective": 0.8051})
        self.assertEqual(result["status"], "FAIL", result)
        self.assertIn("未知占位", result["detail"])

    def test_known_placeholder_passes(self) -> None:
        with support.temp_dir() as tmp:
            result = self._check(tmp, _paper("目标值 {{objective}}。"), {"objective": 0.8051})
        self.assertEqual(result["status"], "PASS", result)

    def test_structural_numbers_are_whitelisted(self) -> None:
        with support.temp_dir() as tmp:
            result = self._check(
                tmp,
                _paper("2025 年，第 3 步，表 5，结果 1。"),
                {"x": 1},
            )
        self.assertEqual(result["status"], "PASS", result)

    def test_negative_range_is_whitelisted(self) -> None:
        with support.temp_dir() as tmp:
            result = self._check(tmp, _paper("采用 0-1 变量，结果 1。"), {"x": 1})
        self.assertEqual(result["status"], "PASS", result)

    def test_numbers_json_in_results_dir(self) -> None:
        with support.temp_dir() as tmp:
            result = self._check(
                tmp,
                _paper("目标值 0.8051。"),
                {"目标值": {"value": 0.8051, "unit": "1"}},
                path="求解/问题1/结果/numbers.json",
            )
        self.assertEqual(result["status"], "PASS", result)

    def test_broken_registry_fails(self) -> None:
        with support.temp_dir() as tmp:
            workspace = Path(tmp)
            paper = workspace / "论文"
            paper.mkdir(parents=True)
            (paper / "论文.tex").write_text(_paper("目标值 0.8051。"), encoding="utf-8")
            (workspace / "求解/问题1/冻结数字.json").parent.mkdir(parents=True)
            (workspace / "求解/问题1/冻结数字.json").write_text("{broken", encoding="utf-8")
            result = check_traceability(workspace, paper)
        self.assertEqual(result["status"], "FAIL", result)

    def test_no_registry_is_na(self) -> None:
        with support.temp_dir() as tmp:
            result = self._check(tmp, _paper("目标值 0.8051。"))
        self.assertEqual(result["status"], "N/A", result)

    def test_percent_conversion(self) -> None:
        with support.temp_dir() as tmp:
            result = self._check(tmp, _paper("占比 12.3\\%。"), {"占比": 0.123})
        self.assertEqual(result["status"], "PASS", result)

    def test_display_precision_loss_is_suspect(self) -> None:
        """0.934 写成 0.93 是显示精度降级，不能静默 PASS。"""
        with support.temp_dir() as tmp:
            result = self._check(tmp, _paper("目标值 0.93。"), {"目标值": 0.934})
        self.assertEqual(result["status"], "SUSPECT", result)
        self.assertGreaterEqual(len(result["precision_warnings"]), 1)
        warning = result["precision_warnings"][0]
        self.assertAlmostEqual(warning["entry_value"], 0.934)
        self.assertEqual(warning["entry_decimals"], 3)
        self.assertEqual(warning["token_decimals"], 2)

    def test_display_precision_exact_value_still_passes(self) -> None:
        with support.temp_dir() as tmp:
            result = self._check(tmp, _paper("目标值 0.934。"), {"目标值": 0.934})
        self.assertEqual(result["status"], "PASS", result)
        self.assertEqual(result["precision_warnings"], [])


if __name__ == "__main__":
    unittest.main()
