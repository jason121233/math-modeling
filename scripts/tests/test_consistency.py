# -*- coding: utf-8 -*-
"""consistency 检查测试：绝对化措辞、区间算术、溯源哈希、手抄引文。"""

from __future__ import annotations

import hashlib
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

sys.path.insert(0, str(support.SCRIPTS_DIR))
from review_loop.consistency import check_consistency  # noqa: E402


def _write_paper(directory: Path, body: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    tex = directory / "论文.tex"
    tex.write_text(body, encoding="utf-8")
    return tex


def _status(directory: Path) -> tuple[str, str]:
    result = check_consistency(directory)
    return str(result["status"]), str(result["detail"])


class CleanPaperTests(unittest.TestCase):
    def test_plain_paper_passes(self) -> None:
        with support.temp_dir() as tmp:
            _write_paper(
                Path(tmp),
                "\\section{摘要}\n"
                "China sold 9.495 million NEVs in 2023, 31.6\\% of all new cars.\n"
                "The fleet reaches 85.75\\% of new sales in 2033.\n",
            )
            self.assertEqual(_status(Path(tmp))[0], "PASS")


class AbsoluteClaimTests(unittest.TestCase):
    def test_full_electrification_on_half_the_fleet_fails(self) -> None:
        with support.temp_dir() as tmp:
            _write_paper(
                Path(tmp),
                "We model one year of a fully electrified city at the 50.07\\% share.\n",
            )
            status, detail = _status(Path(tmp))
            self.assertEqual(status, "FAIL")
            self.assertIn("绝对化", detail)
            self.assertIn("50.07", detail)

    def test_hundred_percent_is_allowed(self) -> None:
        with support.temp_dir() as tmp:
            _write_paper(
                Path(tmp),
                "Buses reach 100\\% electrification; taxis reach 95\\%.\n",
            )
            self.assertEqual(_status(Path(tmp))[0], "PASS")

    def test_absolute_word_without_percent_is_allowed(self) -> None:
        with support.temp_dir() as tmp:
            _write_paper(
                Path(tmp),
                "The evening peak of 128.9 MW is fully shaveable by V2G.\n",
            )
            self.assertEqual(_status(Path(tmp))[0], "PASS")

    def test_code_block_is_ignored(self) -> None:
        with support.temp_dir() as tmp:
            _write_paper(
                Path(tmp),
                "\\begin{lstlisting}\nb = np.full(m, 10.0)  % 50\\% placeholder\n\\end{lstlisting}\n",
            )
            self.assertEqual(_status(Path(tmp))[0], "PASS")


class ArithmeticTests(unittest.TestCase):
    def test_consistent_range_passes(self) -> None:
        with support.temp_dir() as tmp:
            _write_paper(
                Path(tmp),
                "It cuts CO$_2$ from 529\\,241.7 to 394\\,414.2 t/yr "
                "(134\\,827.6 t, 25.5\\%, 134.8 kg per person).\n",
            )
            self.assertEqual(_status(Path(tmp))[0], "PASS")

    def test_stale_endpoint_fails(self) -> None:
        with support.temp_dir() as tmp:
            _write_paper(
                Path(tmp),
                "It cuts CO$_2$ from 529\\,241.7 to 395\\,957.6 t/yr "
                "(134\\,827.6 t, 25.5\\%).\n",
            )
            status, detail = _status(Path(tmp))
            self.assertEqual(status, "FAIL")
            self.assertIn("区间算术不符", detail)

    def test_percent_mismatch_fails(self) -> None:
        with support.temp_dir() as tmp:
            _write_paper(
                Path(tmp),
                "It cuts CO$_2$ from 529\\,241.7 to 394\\,414.2 t/yr "
                "(134\\,827.6 t, 20.0\\%).\n",
            )
            status, detail = _status(Path(tmp))
            self.assertEqual(status, "FAIL")
            self.assertIn("降幅不符", detail)

    def test_chinese_variant_fails(self) -> None:
        with support.temp_dir() as tmp:
            _write_paper(
                Path(tmp),
                "全市碳排放从 529241.7 降至 395957.6（134827.6，25.5\\%）。\n",
            )
            status, detail = _status(Path(tmp))
            self.assertEqual(status, "FAIL")
            self.assertIn("区间算术不符", detail)


class ProvenanceTests(unittest.TestCase):
    def test_matching_hash_passes(self) -> None:
        with support.temp_dir() as tmp:
            root = Path(tmp)
            data = root / "表5.csv"
            data.write_text("2024,35.37\n", encoding="utf-8")
            digest = hashlib.sha256(data.read_bytes()).hexdigest()
            _write_paper(
                root,
                f"% frozen-source: 表5.csv sha256:{digest}\n"
                "\\begin{table}\\begin{tabular}{cc}2024 & 35.37\\\\\\end{tabular}\\end{table}\n",
            )
            self.assertEqual(_status(root)[0], "PASS")

    def test_changed_source_fails(self) -> None:
        with support.temp_dir() as tmp:
            root = Path(tmp)
            data = root / "表5.csv"
            data.write_text("2024,33.12\n", encoding="utf-8")
            digest = hashlib.sha256(data.read_bytes()).hexdigest()
            _write_paper(
                root,
                f"% frozen-source: 表5.csv sha256:{digest}\n"
                "\\begin{table}\\begin{tabular}{cc}2024 & 35.37\\\\\\end{tabular}\\end{table}\n",
            )
            data.write_text("2024,35.37\n", encoding="utf-8")
            status, detail = _status(root)
            self.assertEqual(status, "FAIL")
            self.assertIn("未重新生成", detail)

    def test_missing_source_fails(self) -> None:
        with support.temp_dir() as tmp:
            _write_paper(
                Path(tmp),
                "% frozen-source: 不存在.csv sha256:" + "0" * 64 + "\n正文\n",
            )
            status, detail = _status(Path(tmp))
            self.assertEqual(status, "FAIL")
            self.assertIn("不存在", detail)


class QuoteTests(unittest.TestCase):
    def test_hand_copied_quote_with_numbers_fails(self) -> None:
        with support.temp_dir() as tmp:
            _write_paper(
                Path(tmp),
                "\\begin{quote}\n"
                "One year saves 134,828 t of CO$_2$; that is 7,367,626 trees "
                "or 57,539 cars off the road.\n"
                "\\end{quote}\n",
            )
            status, detail = _status(Path(tmp))
            self.assertEqual(status, "FAIL")
            self.assertIn("手抄", detail)

    def test_small_quote_without_numbers_passes(self) -> None:
        with support.temp_dir() as tmp:
            _write_paper(
                Path(tmp),
                "\\begin{quote}\nDear neighbours, our city is about to decide.\\end{quote}\n",
            )
            self.assertEqual(_status(Path(tmp))[0], "PASS")

    def test_stamped_quote_passes(self) -> None:
        with support.temp_dir() as tmp:
            root = Path(tmp)
            letter = root / "open_letter.md"
            letter.write_text("134,828 t; 7,367,626 trees; 57,539 cars.\n", encoding="utf-8")
            digest = hashlib.sha256(letter.read_bytes()).hexdigest()
            _write_paper(
                root,
                f"% frozen-source: open_letter.md sha256:{digest}\n"
                "\\begin{quote}\n134,828 t; 7,367,626 trees; 57,539 cars.\n\\end{quote}\n",
            )
            self.assertEqual(_status(root)[0], "PASS")


class ClaimTableTests(unittest.TestCase):
    """Q6 那类"信里印旧数、产物是新数"必须由映射表自身暴露。"""

    def _workspace(self, tmp: str, claims: str, frozen: str) -> Path:
        root = Path(tmp)
        results = root / "求解" / "问题6" / "结果"
        results.mkdir(parents=True)
        (root / "求解" / "冻结数字.json").write_text(frozen, encoding="utf-8")
        (results / "letter_claims.csv").write_text(
            "信中数字,来源\n" + claims, encoding="utf-8"
        )
        _write_paper(root / "论文", "\\section{摘要}\nThe letter is 692 words.\n")
        return root

    def test_stale_claim_value_fails(self) -> None:
        with support.temp_dir() as tmp:
            root = self._workspace(
                tmp,
                '"133,284 t CO2",Q5.co2_saved_t\n',
                '{"Q5": {"co2_saved_t": 134827.6}}\n',
            )
            status, detail = _status(root / "论文")
            self.assertEqual(status, "FAIL")
            self.assertIn("133,284", detail)

    def test_matching_claim_value_passes(self) -> None:
        with support.temp_dir() as tmp:
            root = self._workspace(
                tmp,
                '"134,828 t CO2",Q5.co2_saved_t\n',
                '{"Q5": {"co2_saved_t": 134827.6}}\n',
            )
            self.assertEqual(_status(root / "论文")[0], "PASS")

    def test_unknown_frozen_key_fails(self) -> None:
        with support.temp_dir() as tmp:
            root = self._workspace(
                tmp,
                '"575 t CO",Q5.no_such_key\n',
                '{"Q5": {"co2_saved_t": 134827.6}}\n',
            )
            status, detail = _status(root / "论文")
            self.assertEqual(status, "FAIL")
            self.assertIn("冻结键不存在", detail)

    def test_claims_in_unrelated_parent_dir_are_ignored(self) -> None:
        """论文目录的**兄弟**位置有别人完整的求解产物时不能误报。

        旧实现在没有 求解/ 时退回 ``workspace.rglob``，而 workspace 默认是
        ``paper_dir.parent``：论文放在 %TEMP% 或跨项目共享目录里，就会把机器上
        残留的测试产物（别人的 冻结数字.json + letter_claims.csv）当成本项目的
        映射表，报出与本文无关的"冻结键不存在"——同一份干净论文在 CI 通过、
        在开发机失败，且 detail 让人无从排查。
        """
        with support.temp_dir() as tmp:
            root = Path(tmp)
            paper = root / "论文"
            _write_paper(paper, "\\section{摘要}\nChina sold 9.495 million NEVs in 2023.\n")
            # 污染源：兄弟目录里上一次测试留下的完整产物（键与本文无关）
            stale = root / "apmcm_claim_test" / "求解" / "问题1" / "结果"
            stale.mkdir(parents=True)
            (stale.parents[1] / "冻结数字.json").write_text(
                '{"Q5": {"other_key": 1}}\n', encoding="utf-8"
            )
            (stale / "letter_claims.csv").write_text(
                "信中数字,来源\n\"575 t CO\",Q5.co2_saved_t\n", encoding="utf-8"
            )
            self.assertEqual(_status(paper)[0], "PASS")

    def test_claims_next_to_paper_are_still_checked(self) -> None:
        """收窄搜索范围不等于不检查：论文目录里的映射表照样要核对。"""
        with support.temp_dir() as tmp:
            paper = Path(tmp) / "论文"
            _write_paper(paper, "\\section{摘要}\nThe letter is 692 words.\n")
            (paper / "冻结数字.json").write_text(
                '{"Q5": {"co2_saved_t": 134827.6}}\n', encoding="utf-8"
            )
            (paper / "letter_claims.csv").write_text(
                "信中数字,来源\n\"133,284 t CO2\",Q5.co2_saved_t\n", encoding="utf-8"
            )
            status, detail = _status(paper)
            self.assertEqual(status, "FAIL")
            self.assertIn("133,284", detail)


class TableStampTests(unittest.TestCase):
    """数字表格必须显式声明来源，否则重算后旧行会静默留在论文里。"""

    BIG_TABLE = (
        "\\begin{table}[H]\n\\centering\n\\begin{tabular}{cccccc}\n"
        "2024 & 35.37 & 26.1 & 47.1 & 1,085.7 & 3,295.2 \\\\\n"
        "2033 & 85.75 & 78.3 & 93.7 & 3,145.7 & 20,519.4 \\\\\n"
        "\\end{tabular}\n\\end{table}\n"
    )

    def test_big_numeric_table_without_stamp_fails(self) -> None:
        with support.temp_dir() as tmp:
            _write_paper(Path(tmp), self.BIG_TABLE)
            status, detail = _status(Path(tmp))
            self.assertEqual(status, "FAIL")
            self.assertIn("未声明 frozen-source", detail)

    def test_manual_stamp_goes_to_human_review(self) -> None:
        with support.temp_dir() as tmp:
            _write_paper(Path(tmp), "% frozen-source: manual（手填，无 CSV）\n" + self.BIG_TABLE)
            status, detail = _status(Path(tmp))
            self.assertEqual(status, "SKIP")
            self.assertIn("人工复核", detail)

    def test_small_symbol_table_is_ignored(self) -> None:
        with support.temp_dir() as tmp:
            _write_paper(
                Path(tmp),
                "\\begin{table}\n\\begin{tabular}{cl}\n符号 & 含义 \\\\\n$d_{it}$ & 需求 \\\\\n"
                "\\end{tabular}\n\\end{table}\n",
            )
            self.assertEqual(_status(Path(tmp))[0], "PASS")


if __name__ == "__main__":
    unittest.main()
