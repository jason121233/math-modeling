# -*- coding: utf-8 -*-
"""知识来源门测试：分级、B 级交叉印证、黑名单、签名缓存、自推导。"""

from __future__ import annotations

import json
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

sys.path.insert(0, str(support.SCRIPTS_DIR))
from review_loop.knowledge_source import check_knowledge_source  # noqa: E402
from review_loop.source_verify import (  # noqa: E402
    load_or_create_key,
    sign_record,
)

_PAPER = r"""\documentclass{article}
\begin{document}
\section{模型}
\begin{equation}
F(d)=\exp(-\alpha d)S
\label{eq:a}
\end{equation}
\end{document}
"""

_DERIVATION = "# 自推导\n\n指数衰减采用通用方法推导，未外部核验。\n"


def _write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _base_workspace(tmp: str) -> Path:
    workspace = Path(tmp)
    (workspace / "论文").mkdir(parents=True)
    (workspace / "论文" / "论文.tex").write_text(_PAPER, encoding="utf-8", newline="\n")
    (workspace / "求解" / "模型推导").mkdir(parents=True)
    (workspace / "求解" / "模型推导" / "问题1_数学推导.md").write_text(
        _DERIVATION, encoding="utf-8", newline="\n"
    )
    return workspace


def _grades(tmp: str, a_domains: list[str] | None = None) -> Path:
    path = Path(tmp) / "source_grades.json"
    _write_json(
        path,
        {
            "schemaVersion": "1.3.0",
            "grades": {
                "A": {"domains": a_domains or []},
                "B": {"domains": ["b.example.org"]},
            },
            "blacklist": {"domains": ["csdn.net", "zhihu.com"]},
            "preprintDomains": ["arxiv.org"],
            "doiResolverDomains": ["doi.org"],
        },
    )
    return path


def _thresholds(tmp: str, grades_path: Path, key_path: Path) -> dict:
    return {
        "knowledgeSource": {
            "gradesFile": str(grades_path),
            "keyFile": str(key_path),
            "requireSourceForTypes": ["model", "formula", "parameter", "statistic", "data-caliber"],
        }
    }


class _Handler(BaseHTTPRequestHandler):
    body = (
        "<html><head><title>A Grade Paper</title>"
        "<meta name=\"citation_publisher\" content=\"Test Publisher\">"
        "</head><body>ok</body></html>"
    ).encode("utf-8")

    def do_GET(self) -> None:  # noqa: N802
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(self.body)))
        self.end_headers()
        self.wfile.write(self.body)

    def log_message(self, *args: object) -> None:  # noqa: N802
        return


class KnowledgeSourceTests(unittest.TestCase):
    def _check(self, workspace: Path, thresholds: dict, submission: str | None = None):
        # 抓取时间由本机时钟生成；提交日期必须跟着今天走，否则跨零点会误判“未来抓取”。
        if submission is None:
            submission = date.today().isoformat()
        return check_knowledge_source(
            workspace,
            workspace / "论文",
            thresholds,
            submission_date=submission,
            registry_path=workspace / "results" / "sources.json",
        )

    def test_generic_self_derived_explicit_passes(self) -> None:
        with support.temp_dir() as tmp:
            workspace = _base_workspace(tmp)
            _write_json(
                workspace / "results" / "sources.json",
                {
                    "schemaVersion": "1.3.0",
                    "entries": [
                        {
                            "key": "generic_a",
                            "type": "formula",
                            "statement": "指数衰减 通用 自推导",
                            "sourceStatus": "generic-self-derived",
                            "derivationRef": "求解/模型推导/问题1_数学推导.md#自推导",
                            "paperRefs": ["eq:a"],
                        }
                    ],
                },
            )
            result = self._check(workspace, _thresholds(tmp, _grades(tmp), Path(tmp) / "key"))
        self.assertEqual(result["status"], "PASS", result)

    def test_critical_formula_without_source_fails(self) -> None:
        with support.temp_dir() as tmp:
            workspace = _base_workspace(tmp)
            _write_json(
                workspace / "results" / "sources.json",
                {
                    "schemaVersion": "1.3.0",
                    "entries": [
                        {"key": "missing", "type": "formula", "statement": "没有出处", "paperRefs": ["eq:a"]}
                    ],
                },
            )
            result = self._check(workspace, _thresholds(tmp, _grades(tmp), Path(tmp) / "key"))
        self.assertEqual(result["status"], "FAIL", result)
        self.assertIn("缺来源", result["detail"])

    def test_blacklist_domain_fails(self) -> None:
        with support.temp_dir() as tmp:
            workspace = _base_workspace(tmp)
            _write_json(
                workspace / "results" / "sources.json",
                {
                    "schemaVersion": "1.3.0",
                    "entries": [
                        {
                            "key": "blog",
                            "type": "formula",
                            "statement": "来自博客",
                            "source": {
                                "grade": "A",
                                "kind": "url",
                                "url": "https://blog.csdn.net/x",
                            },
                            "paperRefs": ["eq:a"],
                        }
                    ],
                },
            )
            result = self._check(workspace, _thresholds(tmp, _grades(tmp), Path(tmp) / "key"))
        self.assertEqual(result["status"], "FAIL", result)
        self.assertIn("黑名单", result["detail"])

    def test_b_grade_without_a_crosscheck_fails(self) -> None:
        with support.temp_dir() as tmp:
            workspace = _base_workspace(tmp)
            _write_json(
                workspace / "results" / "sources.json",
                {
                    "schemaVersion": "1.3.0",
                    "entries": [
                        {
                            "key": "b_only",
                            "type": "model",
                            "statement": "B 级线索",
                            "source": {
                                "grade": "B",
                                "kind": "url",
                                "url": "https://b.example.org/paper",
                            },
                            "paperRefs": ["eq:a"],
                        }
                    ],
                },
            )
            result = self._check(workspace, _thresholds(tmp, _grades(tmp), Path(tmp) / "key"))
        self.assertEqual(result["status"], "FAIL", result)
        self.assertIn("交叉印证", result["detail"])

    def test_unsigned_cache_fails(self) -> None:
        with support.temp_dir() as tmp:
            workspace = _base_workspace(tmp)
            _write_json(
                workspace / "results" / "sources.json",
                {
                    "schemaVersion": "1.3.0",
                    "entries": [
                        {
                            "key": "a_src",
                            "type": "formula",
                            "statement": "A 级来源",
                            "source": {
                                "grade": "A",
                                "kind": "url",
                                "url": "https://a.example.org/paper",
                            },
                            "paperRefs": ["eq:a"],
                        }
                    ],
                },
            )
            key_path = Path(tmp) / "key"
            load_or_create_key(key_path)
            _write_json(
                workspace / "results" / "source_verification.json",
                {
                    "schemaVersion": "1.3.0",
                    "generatedBy": "verify_sources.py",
                    "records": [
                        {
                            "key": "a_src",
                            "requestedUrl": "https://a.example.org/paper",
                            "httpStatus": 200,
                            "fetchedAt": "2026-11-20T00:00:00+08:00",
                            "grade": "A",
                            "observedGrade": "A",
                            "finalUrl": "https://a.example.org/paper",
                            "title": "Paper",
                            "publisher": "Publisher",
                            "contentType": "text/html",
                            "bodySha256": "a" * 64,
                            "bodyBytes": 12,
                        }
                    ],
                },
            )
            result = self._check(workspace, _thresholds(tmp, _grades(tmp, ["a.example.org"]), Path(tmp) / "key"))
        self.assertEqual(result["status"], "FAIL", result)
        self.assertIn("核验缓存不合法", result["detail"])

    def test_unresolvable_doi_cache_fails(self) -> None:
        with support.temp_dir() as tmp:
            workspace = _base_workspace(tmp)
            key_path = Path(tmp) / "key"
            key = load_or_create_key(key_path)
            _write_json(
                workspace / "results" / "sources.json",
                {
                    "schemaVersion": "1.3.0",
                    "entries": [
                        {
                            "key": "bad_doi",
                            "type": "formula",
                            "statement": "DOI 不可解析",
                            "source": {
                                "grade": "A",
                                "kind": "doi",
                                "doi": "10.9999/nonexistent.2026.001",
                            },
                            "paperRefs": ["eq:a"],
                        }
                    ],
                },
            )
            record = {
                "key": "bad_doi",
                "doi": "10.9999/nonexistent.2026.001",
                "requestedUrl": "https://doi.org/10.9999/nonexistent.2026.001",
                "finalUrl": "https://doi.org/10.9999/nonexistent.2026.001",
                "httpStatus": 404,
                "fetchedAt": "2026-11-20T00:00:00+08:00",
                "title": "",
                "publisher": "",
                "contentType": "text/html",
                "bodySha256": "",
                "bodyBytes": 0,
                "grade": "A",
                "observedGrade": "UNKNOWN",
                "preprint": False,
                "errorKind": "http",
                "error": "HTTP 404",
            }
            record["signature"] = sign_record(record, key)
            _write_json(
                workspace / "results" / "source_verification.json",
                {
                    "schemaVersion": "1.3.0",
                    "generatedBy": "verify_sources.py",
                    "records": [record],
                },
            )
            result = self._check(workspace, _thresholds(tmp, _grades(tmp, ["doi.org"]), key_path))
        self.assertEqual(result["status"], "FAIL", result)
        self.assertIn("HTTP 404", result["detail"])

    def test_a_grade_with_signed_live_cache_passes(self) -> None:
        with support.temp_dir() as tmp:
            workspace = _base_workspace(tmp)
            server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                port = server.server_address[1]
                grades_path = _grades(tmp, ["127.0.0.1"])
                key_path = Path(tmp) / "key"
                thresholds = _thresholds(tmp, grades_path, key_path)
                _write_json(
                    workspace / "results" / "sources.json",
                    {
                        "schemaVersion": "1.3.0",
                        "entries": [
                            {
                                "key": "live",
                                "type": "formula",
                                "statement": "本地 HTTP 模拟 A 级落地页",
                                "source": {
                                    "grade": "A",
                                    "kind": "url",
                                    "url": f"http://127.0.0.1:{port}/paper",
                                    "title": "A Grade Paper",
                                    "authorOrOrg": "Test Publisher",
                                    "accessed": "2026-11-20",
                                },
                                "paperRefs": ["eq:a"],
                            }
                        ],
                    },
                )
                from review_loop.source_verify import load_grade_config
                from verify_sources import verify_registry

                grades = load_grade_config(thresholds)
                result = verify_registry(
                    workspace / "results" / "sources.json",
                    workspace / "results" / "source_verification.json",
                    thresholds=thresholds,
                    key_file=key_path,
                    timeout=3,
                    grades=grades,
                )
                self.assertTrue(result["ok"], result)
                gate = self._check(workspace, thresholds)
            finally:
                server.shutdown()
                server.server_close()
        self.assertEqual(gate["status"], "PASS", gate)

    def test_no_registry_is_skip_only_without_formulas(self) -> None:
        with support.temp_dir() as tmp:
            workspace = _base_workspace(tmp)
            paper = workspace / "论文" / "论文.tex"
            paper.write_text(
                "\\documentclass{article}\n\\begin{document}\n本文只做定性讨论，不写公式。\n\\end{document}\n",
                encoding="utf-8",
                newline="\n",
            )
            result = self._check(workspace, _thresholds(tmp, _grades(tmp), Path(tmp) / "key"))
        self.assertEqual(result["status"], "SKIP", result)

    def test_no_registry_with_formulas_fails(self) -> None:
        with support.temp_dir() as tmp:
            workspace = _base_workspace(tmp)
            result = self._check(workspace, _thresholds(tmp, _grades(tmp), Path(tmp) / "key"))
        self.assertEqual(result["status"], "FAIL", result)
        self.assertIn("eq:a", result["detail"])

    def test_verifier_exit_code_separates_network_from_bad_source(self) -> None:
        from verify_sources import verification_exit_code

        self.assertEqual(verification_exit_code({"ok": False, "records": [{"errorKind": "network"}]}), 3)
        self.assertEqual(verification_exit_code({"ok": False, "records": [{"errorKind": "http"}]}), 1)
        self.assertEqual(verification_exit_code({"ok": True, "records": []}), 0)

    def test_unregistered_eq_label_fails(self) -> None:
        with support.temp_dir() as tmp:
            workspace = _base_workspace(tmp)
            paper = workspace / "论文" / "论文.tex"
            paper.write_text(
                _PAPER.replace(
                    "\\end{document}",
                    "\\begin{equation}x=1\\label{eq:b}\\end{equation}\n\\end{document}",
                ),
                encoding="utf-8",
                newline="\n",
            )
            _write_json(
                workspace / "results" / "sources.json",
                {
                    "schemaVersion": "1.3.0",
                    "entries": [
                        {
                            "key": "generic_a",
                            "type": "formula",
                            "statement": "只登记 eq:a",
                            "sourceStatus": "generic-self-derived",
                            "derivationRef": "求解/模型推导/问题1_数学推导.md",
                            "paperRefs": ["eq:a"],
                        }
                    ],
                },
            )
            result = self._check(workspace, _thresholds(tmp, _grades(tmp), Path(tmp) / "key"))
        self.assertEqual(result["status"], "FAIL", result)
        self.assertIn("eq:b", result["detail"])

    def test_network_error_cache_is_skip_not_pass(self) -> None:
        with support.temp_dir() as tmp:
            workspace = _base_workspace(tmp)
            key_path = Path(tmp) / "key"
            key = load_or_create_key(key_path)
            _write_json(
                workspace / "results" / "sources.json",
                {
                    "schemaVersion": "1.3.0",
                    "entries": [
                        {
                            "key": "offline",
                            "type": "formula",
                            "statement": "联网时才有来源",
                            "source": {
                                "grade": "A",
                                "kind": "url",
                                "url": "https://a.example.org/paper",
                            },
                            "paperRefs": ["eq:a"],
                        }
                    ],
                },
            )
            record = {
                "key": "offline",
                "requestedUrl": "https://a.example.org/paper",
                "finalUrl": "",
                "httpStatus": 0,
                "fetchedAt": "2026-11-20T00:00:00+08:00",
                "title": "",
                "publisher": "",
                "contentType": "",
                "bodySha256": "",
                "bodyBytes": 0,
                "grade": "A",
                "observedGrade": "UNKNOWN",
                "preprint": False,
                "errorKind": "network",
                "error": "网络不可用",
            }
            record["signature"] = sign_record(record, key)
            _write_json(
                workspace / "results" / "source_verification.json",
                {"schemaVersion": "1.3.0", "generatedBy": "verify_sources.py", "records": [record]},
            )
            result = self._check(workspace, _thresholds(tmp, _grades(tmp, ["a.example.org"]), key_path))
        self.assertEqual(result["status"], "SKIP", result)
        self.assertIn("网络", result["detail"])

    def test_b_grade_with_verified_a_crosscheck_passes(self) -> None:
        with support.temp_dir() as tmp:
            workspace = _base_workspace(tmp)
            key_path = Path(tmp) / "key"
            key = load_or_create_key(key_path)
            _write_json(
                workspace / "results" / "sources.json",
                {
                    "schemaVersion": "1.3.0",
                    "entries": [
                        {
                            "key": "a_src",
                            "type": "formula",
                            "statement": "A 级原始来源",
                            "source": {
                                "grade": "A",
                                "kind": "url",
                                "url": "https://a.example.org/paper",
                            },
                            "paperRefs": ["eq:a"],
                        },
                        {
                            "key": "b_src",
                            "type": "model",
                            "statement": "B 级线索，由 A 级交叉印证",
                            "source": {
                                "grade": "B",
                                "kind": "url",
                                "url": "https://b.example.org/paper",
                                "crosscheckKeys": ["a_src"],
                            },
                        },
                    ],
                },
            )
            records = []
            for key_name, url, grade in (
                ("a_src", "https://a.example.org/paper", "A"),
                ("b_src", "https://b.example.org/paper", "B"),
            ):
                record = {
                    "key": key_name,
                    "requestedUrl": url,
                    "finalUrl": url,
                    "httpStatus": 200,
                    "fetchedAt": "2026-11-20T00:00:00+08:00",
                    "title": f"{grade} Paper",
                    "publisher": "Test Publisher",
                    "contentType": "text/html",
                    "bodySha256": "b" * 64,
                    "bodyBytes": 12,
                    "grade": grade,
                    "observedGrade": grade,
                    "preprint": False,
                    "errorKind": "",
                    "error": "",
                }
                record["signature"] = sign_record(record, key)
                records.append(record)
            _write_json(
                workspace / "results" / "source_verification.json",
                {"schemaVersion": "1.3.0", "generatedBy": "verify_sources.py", "records": records},
            )
            result = self._check(
                workspace,
                _thresholds(tmp, _grades(tmp, ["a.example.org"]), key_path),
            )
        self.assertEqual(result["status"], "PASS", result)


if __name__ == "__main__":
    unittest.main()
