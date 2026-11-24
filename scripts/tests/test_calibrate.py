# -*- coding: utf-8 -*-
"""calibrate 测试：外部标定 JSON 加载、缺文件回退提示、对比指标。"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

sys.path.insert(0, str(support.SCRIPTS_DIR))
import calibrate  # noqa: E402

SCRIPT = support.SCRIPTS_DIR / "calibrate.py"


class CalibrationLoadingTests(unittest.TestCase):
    def test_scores_mapping(self) -> None:
        with support.temp_dir() as tmp:
            path = Path(tmp) / "calibration.json"
            path.write_text(
                json.dumps({"scores": {"2025A196": 88, "2024B012": 76}}),
                encoding="utf-8",
                newline="\n",
            )
            scores, source, warning = calibrate.load_calibration(str(path))
        self.assertEqual(scores, {"2025A196": 88.0, "2024B012": 76.0})
        self.assertEqual(source, str(path))
        self.assertIsNone(warning)

    def test_top_level_mapping_and_list(self) -> None:
        with support.temp_dir() as tmp:
            mapping = Path(tmp) / "m.json"
            mapping.write_text(json.dumps({"2025A196": 90}), encoding="utf-8", newline="\n")
            listed = Path(tmp) / "l.json"
            listed.write_text(
                json.dumps([{"name": "2025A196", "score": 85}]), encoding="utf-8", newline="\n"
            )
            self.assertEqual(calibrate.load_calibration(str(mapping))[0], {"2025A196": 90.0})
            self.assertEqual(calibrate.load_calibration(str(listed))[0], {"2025A196": 85.0})

    def test_missing_file_falls_back_with_warning(self) -> None:
        scores, source, warning = calibrate.load_calibration("不存在的-calibration.json")
        self.assertEqual(scores, {})
        self.assertEqual(source, "内置默认")
        self.assertIsNotNone(warning)
        self.assertIn("--calibration", warning or "")

    def test_invalid_scores_ignored(self) -> None:
        with support.temp_dir() as tmp:
            path = Path(tmp) / "bad.json"
            path.write_text(
                json.dumps({"scores": {"ok": 70, "too_high": 120, "not_a_number": "x"}}),
                encoding="utf-8",
                newline="\n",
            )
            scores, _source, _warning = calibrate.load_calibration(str(path))
        self.assertEqual(scores, {"ok": 70.0})


class CompareTests(unittest.TestCase):
    def test_compare_metrics_and_report(self) -> None:
        with support.temp_dir() as tmp:
            results = Path(tmp) / "审稿结果"
            results.mkdir()
            (results / "2025A196.md").write_text("总分 85/100\n", encoding="utf-8", newline="\n")
            (results / "2024B012.md").write_text("总分 60/100\n", encoding="utf-8", newline="\n")
            report_path = Path(tmp) / "报告.md"
            payload = calibrate.compare_results(
                str(results),
                str(report_path),
                {"2025A196": 88, "2024B012": 70},
                json_mode=True,
            )
            report_text = report_path.read_text(encoding="utf-8")
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["matched"], 2)
        self.assertEqual(payload["within_5_pct"], 50.0)
        self.assertIn("重测信度", report_text)

    def test_unparsable_results_is_error(self) -> None:
        with support.temp_dir() as tmp:
            results = Path(tmp) / "审稿结果"
            results.mkdir()
            (results / "x.md").write_text("没有分数\n", encoding="utf-8", newline="\n")
            payload = calibrate.compare_results(
                str(results), str(Path(tmp) / "r.md"), {"x": 80}, json_mode=True
            )
        self.assertEqual(payload["status"], "error")


class CliTests(unittest.TestCase):
    def test_compare_without_calibration_is_skip(self) -> None:
        with support.temp_dir() as tmp:
            results = Path(tmp) / "审稿结果"
            results.mkdir()
            (results / "x.md").write_text("总分 80/100\n", encoding="utf-8", newline="\n")
            result = support.run_script(
                SCRIPT,
                "--compare",
                str(results),
                "--calibration",
                str(Path(tmp) / "missing.json"),
                "--json",
            )
        self.assertEqual(result.returncode, 3)
        payload = json.loads(support.decode(result.stdout))
        self.assertEqual(payload["status"], "skipped")

    def test_help_mentions_exit_codes(self) -> None:
        result = support.run_script(SCRIPT, "--help")
        text = support.decode(result.stdout)
        self.assertEqual(result.returncode, 0)
        self.assertIn("0 通过", text)
        self.assertIn("3 跳过", text)


if __name__ == "__main__":
    unittest.main()
