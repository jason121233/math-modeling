# -*- coding: utf-8 -*-
"""2026 C 领域门测试：Q1–Q4 结构表 + 39 项清单。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

sys.path.insert(0, str(support.SCRIPTS_DIR))
from review_loop.check_2026c import CHECKLIST_IDS, check_2026c, _mcnemar_exact_p  # noqa: E402

_FIXTURES = support.REPO_ROOT / "benchmarks" / "apmcm" / "fixtures"


class Check2026CTests(unittest.TestCase):
    def test_minimal_ok_passes(self) -> None:
        result = check_2026c(_FIXTURES / "minimal-ok" / "2026C")
        self.assertEqual(result["status"], "PASS", result)
        self.assertEqual(result["checklist_checked"], 39)

    def test_missing_q2_q4_fails(self) -> None:
        """缺 Q2/Q4 结果表时必须 FAIL；不再依赖 typical-defect 的残缺底稿。"""
        import tempfile
        import shutil

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "2026C"
            shutil.copytree(_FIXTURES / "minimal-ok" / "2026C", root)
            shutil.rmtree(root / "求解" / "问题2" / "结果")
            shutil.rmtree(root / "求解" / "问题4" / "结果")
            result = check_2026c(root)
        self.assertEqual(result["status"], "FAIL", result)
        self.assertIn("2026c_q2", result["failed"])
        self.assertIn("2026c_q4", result["failed"])

    def test_q2_increasing_fidelity_fails(self) -> None:
        """距离增加、保真度反而上升时必须 FAIL，不能用无符号 R² 放行。"""
        import tempfile
        import shutil

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "2026C"
            shutil.copytree(_FIXTURES / "minimal-ok" / "2026C", root)
            table = root / "求解" / "问题2" / "结果" / "保真度.csv"
            table.write_text(
                "﻿call_type,distance,fidelity\n"
                + "".join(
                    f"{call},{distance},{fidelity}\n"
                    for call in ("flat", "mod", "tv")
                    for distance, fidelity in ((10, 0.10), (50, 0.50), (100, 0.90), (150, 0.95))
                ),
                encoding="utf-8",
            )
            result = check_2026c(root)
        self.assertEqual(result["status"], "FAIL", result)
        self.assertIn("2026c_q2_consistency", result["failed"])

    def test_mcnemar_exact_p_stdlib_fallback(self) -> None:
        """缺 scipy 时也必须用标准库算出 p=0.0072，不能变成 0.0 假 FAIL。"""
        self.assertAlmostEqual(_mcnemar_exact_p(4, 17), 0.0072, places=4)
        self.assertEqual(_mcnemar_exact_p(0, 0), 1.0)
        self.assertEqual(_mcnemar_exact_p(1000, 1000), 1.0)

    def test_q2_decreasing_fidelity_passes(self) -> None:
        """正常递减仍应 PASS；非严格单调才允许看带符号 r。"""
        import tempfile
        import shutil

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "2026C"
            shutil.copytree(_FIXTURES / "minimal-ok" / "2026C", root)
            table = root / "求解" / "问题2" / "结果" / "保真度.csv"
            table.write_text(
                "﻿call_type,distance,fidelity\n"
                + "".join(
                    f"{call},{distance},{fidelity}\n"
                    for call in ("flat", "mod", "tv")
                    for distance, fidelity in ((10, 0.90), (50, 0.50), (100, 0.10), (150, 0.05))
                ),
                encoding="utf-8",
            )
            result = check_2026c(root)
        q2 = next(item for item in result["checks"] if item["id"] == "2026c_q2_consistency")
        self.assertEqual(q2["status"], "PASS", result)

    def test_header_only_table_and_code_block_checkmarks_fail(self) -> None:
        """只有表头 0 行数据 + 代码块里的 39 个假勾选，Q1–Q4/清单全部不能过。"""
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "2026C"
            result_dir = root / "求解" / "问题1" / "结果"
            result_dir.mkdir(parents=True)
            header = (
                "accuracy,f1,true,pred,feature,importance,distance,fidelity,threshold,"
                "call_type,p_value,mcnemar,response,odds_ratio,scenario,effectiveness,radius,expected\n"
            )
            (result_dir / "all.csv").write_text(header, encoding="utf-8")
            (root / "审稿").mkdir()
            fake_checks = "\n".join(f"- [x] {item}" for item in CHECKLIST_IDS)
            (root / "审稿" / "2026C_交付清单.md").write_text(
                "```markdown\n" + fake_checks + "\n```\n", encoding="utf-8"
            )
            result = check_2026c(root)
        self.assertEqual(result["status"], "FAIL", result)
        self.assertEqual(result["table_count"], 1)
        for check_id in ("2026c_q1", "2026c_q2", "2026c_q3", "2026c_q4", "2026c_checklist"):
            self.assertIn(check_id, result["failed"], result)

    def test_generic_test_table_does_not_satisfy_q3(self) -> None:
        """p_value,test,response,oddsratio 的普通 test 表没有 McNemar，Q3 不能过。"""
        import tempfile
        import shutil

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "2026C"
            shutil.copytree(_FIXTURES / "minimal-ok" / "2026C", root)
            (root / "求解" / "问题3" / "结果" / "配对检验.csv").unlink()
            (root / "求解" / "问题1" / "结果" / "配对检验.csv").write_text(
                "p_value,test,response,oddsratio\n0.03,demo,head_up,1.8\n", encoding="utf-8"
            )
            result = check_2026c(root)
        self.assertEqual(result["status"], "FAIL", result)
        self.assertIn("2026c_q3", result["failed"])

    def test_missing_paired_test_fails(self) -> None:
        """只有响应模型、没有配对检验时，Q3 不能算过。"""
        import tempfile
        import shutil

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "2026C"
            shutil.copytree(_FIXTURES / "minimal-ok" / "2026C", root)
            (root / "求解" / "问题3" / "结果" / "配对检验.csv").unlink()
            result = check_2026c(root)
        self.assertEqual(result["status"], "FAIL", result)
        self.assertIn("2026c_q3", result["failed"])

    def test_missing_evidence_index_fails(self) -> None:
        """39 项只勾清单、没有证据索引 → 领域门不能过。"""
        import tempfile
        import shutil

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "2026C"
            shutil.copytree(_FIXTURES / "minimal-ok" / "2026C", root)
            (root / "审稿" / "2026C_证据索引.csv").unlink()
            result = check_2026c(root)
        self.assertEqual(result["status"], "FAIL", result)
        self.assertIn("2026c_evidence", result["failed"])
        evidence = next(item for item in result["checks"] if item["id"] == "2026c_evidence")
        self.assertIn("缺 审稿/2026C_证据索引.csv", evidence["detail"])

    def test_evidence_value_mismatch_fails(self) -> None:
        """证据指向真实 CSV，但 expected 与单元格不符 → 不能过。"""
        import tempfile
        import shutil

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "2026C"
            shutil.copytree(_FIXTURES / "minimal-ok" / "2026C", root)
            index = root / "审稿" / "2026C_证据索引.csv"
            text = index.read_text(encoding="utf-8")
            index.write_text(text.replace("Q1-02,求解/问题1/结果/数据质量.csv,records,120", "Q1-02,求解/问题1/结果/数据质量.csv,records,121"), encoding="utf-8")
            result = check_2026c(root)
        self.assertEqual(result["status"], "FAIL", result)
        self.assertIn("2026c_evidence", result["failed"])

    def test_evidence_path_traversal_fails(self) -> None:
        """证据路径不能逃出工作区。"""
        import tempfile
        import shutil

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "2026C"
            shutil.copytree(_FIXTURES / "minimal-ok" / "2026C", root)
            index = root / "审稿" / "2026C_证据索引.csv"
            text = index.read_text(encoding="utf-8")
            index.write_text(text.replace("Q1-02,求解/问题1/结果/数据质量.csv,records,120", "Q1-02,../outside.csv,records,120"), encoding="utf-8")
            result = check_2026c(root)
        self.assertEqual(result["status"], "FAIL", result)
        self.assertIn("2026c_evidence", result["failed"])


if __name__ == "__main__":
    unittest.main()
