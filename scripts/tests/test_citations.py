# -*- coding: utf-8 -*-
"""G3 引用闸门测试。"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

sys.path.insert(0, str(support.SCRIPTS_DIR))
from review_loop.citations import check_citations  # noqa: E402
from review_loop.source_verify import load_or_create_key, sign_record  # noqa: E402

_FILLER = (
    "本文对充电需求与选址问题进行建模，先核对单位与数据口径，再比较不同情景下的结果。"
    "模型输入来自赛题附件，输出写入结果文件，正文只复述注册表中的数值。"
    "预测阶段采用树模型，优化阶段采用混合整数规划，两个阶段共享同一套网格与时段定义。"
)


def _paper_body(cites: str = r"\cite{ref1}\cite{ref2}", extra: str = "", bib: str | None = None) -> str:
    """构造一篇正文足够长、带引用的论文；bib=None 用默认文献表，bib="" 表示不放文献表。"""
    if bib is None:
        bib = (
            "\\begin{thebibliography}{9}\n"
            "\\bibitem{ref1} Zhang S. Charging site planning[J]. 2022. ISBN 978-7-04-012345-6\n"
            "\\bibitem{ref2} Chen L. Demand forecasting[J]. 2021. ISBN 978-7-03-012345-9\n"
            "\\end{thebibliography}\n"
        )
    return (
        "\\documentclass{article}\n"
        "\\begin{document}\n"
        "\\begin{abstract}\n"
        f"本文研究充电需求与选址问题{cites}，误差为 0.064。\n"
        "\\end{abstract}\n"
        "\\section{模型建立与求解}\n"
        + _FILLER * 5
        + extra
        + "\n"
        + bib
        + "\\end{document}\n"
    )


class CitationGateTests(unittest.TestCase):
    def _check(self, tmp: str, body: str, **kwargs):
        workspace = Path(tmp)
        paper = workspace / "论文"
        paper.mkdir(parents=True, exist_ok=True)
        (paper / "论文.tex").write_text(body, encoding="utf-8", newline="\n")
        return check_citations(workspace, paper, **kwargs)

    def test_good_paper_passes(self) -> None:
        with support.temp_dir() as tmp:
            result = self._check(tmp, _paper_body(), submission_date="2025-09-30")
        self.assertEqual(result["status"], "PASS", result)
        self.assertEqual(result["empty_brackets"], 0)
        self.assertEqual(result["bibliography_entries"], 2)

    def test_book_note_without_isbn_fails(self) -> None:
        """note={编的书} 不是可核验来源；没有 ISBN/标准号必须 FAIL 并列 unverified。"""
        bib = (
            "\\begin{thebibliography}{9}\n"
            "\\bibitem{ref1} 假作者. 编造的书[M]. 北京: 虚构出版社, 2023. note = {编的书}\n"
            "\\end{thebibliography}\n"
        )
        with support.temp_dir() as tmp:
            result = self._check(tmp, _paper_body(cites=r"\cite{ref1}", bib=bib))
        self.assertEqual(result["status"], "FAIL", result)
        self.assertEqual(result["unverified_bibliography"], 1, result)
        self.assertEqual(result["unverified"], ["ref1"], result)

    def test_external_doi_is_skip_not_pass(self) -> None:
        """带 DOI/URL 但未本地核验，只能 SKIP；不能靠结构合法就判 PASS。"""
        bib = (
            "\\begin{thebibliography}{9}\n"
            "\\bibitem{ref1} Zhang S. Charging site planning[J]. 2022. doi:10.9999/fake.2022.001.\n"
            "\\bibitem{ref2} Chen L. Demand forecasting[J]. 2021. ISBN 978-7-03-012345-9\n"
            "\\end{thebibliography}\n"
        )
        with support.temp_dir() as tmp:
            result = self._check(tmp, _paper_body(bib=bib), submission_date="2025-09-30")
        self.assertEqual(result["status"], "SKIP", result)
        self.assertEqual(result["external_unverified"], 1)
        self.assertIn("未本地核验", result["detail"])

    def test_verified_true_self_claim_cannot_pass(self) -> None:
        """bib 里写 verified=true 只是作者自证；没有本地缓存仍只能 SKIP。"""
        bib = (
            "\\begin{thebibliography}{9}\n"
            "\\bibitem{ref1} Zhang S. Charging site planning[J]. 2022. "
            "doi:10.9999/fake.2026.001, note={verified=true}.\n"
            "\\bibitem{ref2} Chen L. Demand forecasting[J]. 2021. ISBN 978-7-03-012345-9\n"
            "\\end{thebibliography}\n"
        )
        with support.temp_dir() as tmp:
            result = self._check(tmp, _paper_body(bib=bib), submission_date="2025-09-30")
        self.assertEqual(result["status"], "SKIP", result)
        self.assertEqual(result["external_unverified"], 1)

    def test_unsigned_local_cache_fails(self) -> None:
        """本地缓存即使带 DOI、抓取时间、响应 sha256，没有核验脚本签名就 FAIL。"""
        bib = (
            "\\begin{thebibliography}{9}\n"
            "\\bibitem{ref1} Zhang S. Charging site planning[J]. 2022. doi:10.9999/fake.2026.001.\n"
            "\\bibitem{ref2} Chen L. Demand forecasting[J]. 2021. ISBN 978-7-03-012345-9\n"
            "\\end{thebibliography}\n"
        )
        with support.temp_dir() as tmp:
            workspace = Path(tmp)
            (workspace / "审稿").mkdir(parents=True)
            (workspace / "审稿" / "citation_verification.json").write_text(
                json.dumps(
                    {
                        "entries": [
                            {
                                "doi": "10.9999/fake.2026.001",
                                "url": "https://example.org/paper",
                                "fetched_at": "2025-01-01",
                                "sha256": "a" * 64,
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            result = self._check(tmp, _paper_body(bib=bib), submission_date="2025-09-30")
        self.assertEqual(result["status"], "FAIL", result)
        self.assertIn("核验缓存不合法", result["detail"])
        self.assertEqual(result["external_unverified"], 1)

    def test_cache_without_hash_fails(self) -> None:
        """缓存只写 verified=true、没有响应哈希，签名字段也不全，必须 FAIL。"""
        bib = (
            "\\begin{thebibliography}{9}\n"
            "\\bibitem{ref1} Zhang S. Charging site planning[J]. 2022. doi:10.9999/fake.2026.001.\n"
            "\\bibitem{ref2} Chen L. Demand forecasting[J]. 2021. ISBN 978-7-03-012345-9\n"
            "\\end{thebibliography}\n"
        )
        with support.temp_dir() as tmp:
            workspace = Path(tmp)
            (workspace / "审稿").mkdir(parents=True)
            (workspace / "审稿" / "citation_verification.json").write_text(
                json.dumps({"entries": [{"doi": "10.9999/fake.2026.001", "verified": True}]}),
                encoding="utf-8",
            )
            result = self._check(tmp, _paper_body(bib=bib), submission_date="2025-09-30")
        self.assertEqual(result["status"], "FAIL", result)
        self.assertIn("核验缓存不合法", result["detail"])
        self.assertEqual(result["external_unverified"], 1)

    def test_signed_verification_cache_passes(self) -> None:
        """只有 verify_sources.py 生成的签名缓存（HTTP 200/字段齐全）才能 PASS。"""
        bib = (
            "\\begin{thebibliography}{9}\n"
            "\\bibitem{ref1} Zhang S. Charging site planning[J]. 2022. doi:10.9999/fake.2026.001.\n"
            "\\bibitem{ref2} Chen L. Demand forecasting[J]. 2021. ISBN 978-7-03-012345-9\n"
            "\\end{thebibliography}\n"
        )
        with support.temp_dir() as tmp:
            workspace = Path(tmp)
            key_path = workspace / "source.key"
            key = load_or_create_key(key_path)
            record = {
                "key": "ref1",
                "doi": "10.9999/fake.2026.001",
                "requestedUrl": "https://doi.org/10.9999/fake.2026.001",
                "finalUrl": "https://publisher.example.org/paper",
                "httpStatus": 200,
                "fetchedAt": "2025-01-01T00:00:00+08:00",
                "title": "Charging site planning",
                "publisher": "Publisher",
                "contentType": "text/html",
                "bodySha256": "a" * 64,
                "bodyBytes": 12,
                "grade": "A",
                "observedGrade": "A",
                "preprint": False,
                "errorKind": "",
                "error": "",
            }
            record["signature"] = sign_record(record, key)
            (workspace / "results").mkdir(parents=True)
            (workspace / "results" / "source_verification.json").write_text(
                json.dumps(
                    {
                        "schemaVersion": "1.3.0",
                        "generatedBy": "verify_sources.py",
                        "records": [record],
                    }
                ),
                encoding="utf-8",
            )
            result = self._check(
                tmp,
                _paper_body(bib=bib),
                submission_date="2025-09-30",
                thresholds={"knowledgeSource": {"keyFile": str(key_path)}},
                key_file=key_path,
            )
        self.assertEqual(result["status"], "PASS", result)
        self.assertEqual(result["external_verified"], 1)

    def test_empty_bracket_fails(self) -> None:
        body = _paper_body().replace("输出写入结果文件", "输出写入结果文件 [ ]")
        with support.temp_dir() as tmp:
            result = self._check(tmp, body)
        self.assertEqual(result["status"], "FAIL", result)
        self.assertIn("空括号", result["detail"])

    def test_uncited_reference_fails(self) -> None:
        with support.temp_dir() as tmp:
            result = self._check(tmp, _paper_body(cites=r"\cite{ref1}"))
        self.assertEqual(result["status"], "FAIL", result)
        self.assertIn("未被引用", result["detail"])

    def test_numeric_citation_out_of_range_fails(self) -> None:
        bib = (
            "\\begin{thebibliography}{9}\n"
            "\\bibitem{ref1} Zhang S. Charging site planning[J]. 2022.\n"
            "\\end{thebibliography}\n"
        )
        body = _paper_body(cites="", bib=bib, extra="\n文献 [9] 给出了相关结论。\n")
        with support.temp_dir() as tmp:
            result = self._check(tmp, body)
        self.assertEqual(result["status"], "FAIL", result)
        self.assertIn("越界", result["detail"])

    def test_access_date_later_than_submission_fails(self) -> None:
        bib = (
            "\\begin{thebibliography}{9}\n"
            "\\bibitem{ref1} Zhang S. Charging site planning[J/OL]. 2022. "
            "\\url{https://example.com/a}, accessed 2026-11-25.\n"
            "\\end{thebibliography}\n"
        )
        with support.temp_dir() as tmp:
            result = self._check(
                tmp, _paper_body(cites=r"\cite{ref1}", bib=bib), submission_date="2025-09-30"
            )
        self.assertEqual(result["status"], "FAIL", result)
        self.assertIn("访问日期晚于提交日期", result["detail"])

    def test_access_date_without_submission_is_skip(self) -> None:
        bib = (
            "\\begin{thebibliography}{9}\n"
            "\\bibitem{ref1} Zhang S. Charging site planning[J/OL]. 2022. "
            "\\url{https://example.com/a}, accessed 2026-11-25.\n"
            "\\end{thebibliography}\n"
        )
        with support.temp_dir() as tmp:
            result = self._check(tmp, _paper_body(cites=r"\cite{ref1}", bib=bib))
        self.assertEqual(result["status"], "SKIP", result)
        self.assertIn("未提供提交日期", result["detail"])

    def test_no_bibliography_fails(self) -> None:
        with support.temp_dir() as tmp:
            result = self._check(tmp, _paper_body(bib=""))
        self.assertEqual(result["status"], "FAIL", result)
        self.assertIn("没有文献表", result["detail"])

    def test_low_density_fails(self) -> None:
        long_body = _paper_body(
            cites=r"\cite{ref1}",
            bib=(
                "\\begin{thebibliography}{9}\n"
                "\\bibitem{ref1} Zhang S. Charging site planning[J]. 2022.\n"
                "\\end{thebibliography}\n"
            ),
            extra="\n" + _FILLER * 12,
        )
        with support.temp_dir() as tmp:
            result = self._check(tmp, long_body)
        self.assertEqual(result["status"], "FAIL", result)
        self.assertIn("引用密度", result["detail"])

    def test_bib_file_and_bibliography_command(self) -> None:
        with support.temp_dir() as tmp:
            workspace = Path(tmp)
            paper = workspace / "论文"
            paper.mkdir(parents=True, exist_ok=True)
            (paper / "refs.bib").write_text(
                "@article{ref1, author={Zhang, S.}, title={Charging site planning}, year={2022}, isbn={978-7-04-012345-6}}\n"
                "@article{ref2, author={Chen, L.}, title={Demand forecasting}, year={2021}, isbn={978-7-03-012345-9}}\n",
                encoding="utf-8",
            )
            body = _paper_body(bib="\\bibliography{refs}\n")
            result = self._check(tmp, body)
        self.assertEqual(result["status"], "PASS", result)
        self.assertEqual(result["bibliography_entries"], 2)

    def test_bibliography_json(self) -> None:
        with support.temp_dir() as tmp:
            workspace = Path(tmp)
            results = workspace / "求解" / "results"
            results.mkdir(parents=True)
            (results / "bibliography.json").write_text(
                json.dumps(
                    {
                        "entries": [
                            {"key": "ref1", "title": "Charging site planning", "year": 2022, "isbn": "978-7-04-012345-6"},
                            {"key": "ref2", "title": "Demand forecasting", "year": 2021, "isbn": "978-7-03-012345-9"},
                        ]
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            result = self._check(tmp, _paper_body(bib=""))
        self.assertEqual(result["status"], "PASS", result)
        self.assertEqual(result["bibliography_entries"], 2)

    def test_numeric_citation_maps_to_entry(self) -> None:
        bib = (
            "\\begin{thebibliography}{9}\n"
            "\\bibitem{ref1} Zhang S. Charging site planning[J]. 2022. ISBN 978-7-04-012345-6\n"
            "\\bibitem{ref2} Chen L. Demand forecasting[J]. 2021. ISBN 978-7-03-012345-9\n"
            "\\end{thebibliography}\n"
        )
        body = _paper_body(cites="", bib=bib, extra="\n已有研究 [1,2] 给出该结论。\n")
        with support.temp_dir() as tmp:
            result = self._check(tmp, body)
        self.assertEqual(result["status"], "PASS", result)


if __name__ == "__main__":
    unittest.main()
