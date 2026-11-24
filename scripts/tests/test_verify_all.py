# -*- coding: utf-8 -*-
"""verify_all 测试：脚本定位、GBK 输出解码、N/A 语义、缺失脚本 → ERROR。"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

sys.path.insert(0, str(support.SCRIPTS_DIR))
from review_loop import verify_all  # noqa: E402


class ScriptLocationTests(unittest.TestCase):
    """检查脚本随包位于 scripts/，不能按用户项目 cwd 拼接。"""

    def test_default_scripts_dir_is_package_scripts(self) -> None:
        resolved = verify_all.default_scripts_dir()
        self.assertEqual(resolved, support.SCRIPTS_DIR)
        self.assertTrue((resolved / "check_ai_taste.py").is_file())
        self.assertTrue((resolved / "check_latex_log.py").is_file())

    def test_scripts_dir_independent_of_root(self) -> None:
        """即使用户项目根不存在 scripts/，默认脚本目录仍指向包内。"""
        with support.temp_dir() as tmp:
            self.assertFalse((Path(tmp) / "scripts").exists())
            self.assertNotEqual(verify_all.default_scripts_dir(), Path(tmp) / "scripts")
            self.assertTrue((verify_all.default_scripts_dir() / "check_figures.py").is_file())


class _FakeCheckerMixin:
    def make_checker(self, directory: Path, name: str, body: str) -> Path:
        script = directory / name
        script.write_text(body, encoding="utf-8", newline="\n")
        return script


class GbkDecodeTests(_FakeCheckerMixin, unittest.TestCase):
    """子脚本按 GBK 写 JSON 时，verify_all 仍能解析出中文。"""

    def test_gbk_json_payload_decoded(self) -> None:
        with support.temp_dir() as tmp:
            scripts = Path(tmp)
            self.make_checker(
                scripts,
                "legacy_check.py",
                "import json, sys\n"
                "payload = {'status': 'ok', 'detail': '中文通过'}\n"
                "sys.stdout.buffer.write(json.dumps(payload, ensure_ascii=False).encode('gbk'))\n",
            )
            result = verify_all._run_checker(scripts, "legacy_check.py", ["--json"])
        self.assertEqual(result["state"], "ok")
        self.assertEqual(result["payload"]["detail"], "中文通过")

    def test_non_json_output_is_unparsable(self) -> None:
        with support.temp_dir() as tmp:
            scripts = Path(tmp)
            self.make_checker(scripts, "noise.py", "print('hello')\n")
            result = verify_all._run_checker(scripts, "noise.py", [])
        self.assertEqual(result["state"], "unparsable")


class SummarizeSemanticsTests(unittest.TestCase):
    """N/A（缺必备产物）记 missing 阻断；SKIP（缺依赖）记 unverified；ERROR 算失败。"""

    def test_na_without_allowance_blocks(self) -> None:
        """format 因论文不存在而 N/A → missing 阻断（compile 是唯一默认豁免项）。"""
        report = verify_all.summarize_checks(
            [
                {"id": "format", "status": "N/A", "detail": "无 论文.tex"},
                {"id": "code", "status": "PASS", "detail": "ok"},
            ]
        )
        self.assertFalse(report["all_pass"])
        self.assertEqual(report["missing"], ["format"])
        self.assertEqual(report["skipped"], ["format"])
        self.assertEqual(report["failed"], [])

    def test_compile_na_is_allowed_by_default(self) -> None:
        """没有 TeX 环境时 compile 恒 N/A，不应把整份报告判成失败。"""
        report = verify_all.summarize_checks(
            [
                {"id": "compile", "status": "N/A", "detail": "无 论文.log(未编译)"},
                {"id": "code", "status": "PASS", "detail": "ok"},
            ]
        )
        self.assertTrue(report["all_pass"])
        self.assertEqual(report["missing"], [])
        self.assertEqual(report["allow_missing"], ["compile"])

    def test_allow_missing_exempts_named_check(self) -> None:
        """显式豁免后，该 N/A 不再阻断。"""
        report = verify_all.summarize_checks(
            [
                {"id": "format", "status": "N/A", "detail": "无 论文.tex"},
                {"id": "code", "status": "PASS", "detail": "ok"},
            ],
            allow_missing=["format"],
        )
        self.assertTrue(report["all_pass"])
        self.assertEqual(report["missing"], [])
        self.assertEqual(report["allow_missing"], ["compile", "format"])

    def test_missing_paper_blocks_even_if_rest_passes(self) -> None:
        """整个 论文/ 不存在（format/ai_taste/numbers 全 N/A）必须阻断。"""
        report = verify_all.summarize_checks(
            [
                {"id": "code", "status": "PASS", "detail": "ok"},
                {"id": "figures", "status": "PASS", "detail": "ok"},
                {"id": "format", "status": "N/A", "detail": "无 论文.tex"},
                {"id": "ai_taste", "status": "N/A", "detail": "无 论文.tex"},
                {"id": "numbers", "status": "N/A", "detail": "无 论文.tex"},
            ]
        )
        self.assertFalse(report["all_pass"])
        self.assertEqual(report["missing"], ["ai_taste", "format", "numbers"])

    def test_dependency_skip_is_not_pass(self) -> None:
        """产物在但缺依赖（SKIP）→ 计入 unverified，不能冒充通过。"""
        report = verify_all.summarize_checks(
            [
                {"id": "figures", "status": "SKIP", "detail": "缺 Pillow"},
                {"id": "code", "status": "PASS", "detail": "ok"},
            ]
        )
        self.assertFalse(report["all_pass"])
        self.assertEqual(report["skipped"], ["figures"])
        self.assertEqual(report["unverified"], ["figures"])
        self.assertEqual(report["failed"], [])

    def test_all_na_is_not_pass(self) -> None:
        """全部 N/A 说明该有结果却没有 → 不能算通过。"""
        report = verify_all.summarize_checks(
            [
                {"id": "compile", "status": "N/A", "detail": ""},
                {"id": "format", "status": "N/A", "detail": ""},
            ]
        )
        self.assertFalse(report["all_pass"])
        self.assertEqual(report["skipped_count"], 2)

    def test_error_blocks(self) -> None:
        report = verify_all.summarize_checks(
            [
                {"id": "compile", "status": "ERROR", "detail": "脚本缺失"},
                {"id": "code", "status": "PASS", "detail": ""},
            ]
        )
        self.assertFalse(report["all_pass"])
        self.assertIn("compile", report["failed"])

    def test_soft_downgrades_to_warn(self) -> None:
        report = verify_all.summarize_checks(
            [
                {"id": "compile", "status": "FAIL", "detail": "错误多"},
                {"id": "code", "status": "PASS", "detail": ""},
            ],
            soft=["compile"],
        )
        self.assertTrue(report["all_pass"])
        self.assertEqual(report["warns"], ["compile"])
        self.assertEqual(report["blocking_checks"], ["code"])


class CompileCheckerTests(unittest.TestCase):
    """check_compile 端到端：干净日志 PASS、错误日志 FAIL、脚本缺失 ERROR。"""

    def _paper_dir(self, tmp: Path, log_text: str) -> Path:
        paper = tmp / "论文"
        paper.mkdir(parents=True, exist_ok=True)
        (paper / "论文.log").write_text(log_text, encoding="utf-8", newline="\n")
        return paper

    def test_clean_log_passes(self) -> None:
        with support.temp_dir() as tmp:
            paper = self._paper_dir(Path(tmp), "This is XeTeX\nOutput written on 论文.pdf (3 pages).\n")
            check = verify_all.check_compile(paper, support.SCRIPTS_DIR)
        self.assertEqual(check["status"], "PASS", check)

    def test_error_log_fails(self) -> None:
        with support.temp_dir() as tmp:
            paper = self._paper_dir(Path(tmp), "! Undefined control sequence.\n")
            check = verify_all.check_compile(paper, support.SCRIPTS_DIR)
        self.assertEqual(check["status"], "FAIL", check)

    def test_missing_checker_is_error(self) -> None:
        """该有结果却没有（脚本缺失）必须是 ERROR，而不是 N/A 或 WARN。"""
        with support.temp_dir() as tmp:
            paper = self._paper_dir(Path(tmp), "clean\n")
            empty_scripts = Path(tmp) / "empty-scripts"
            empty_scripts.mkdir()
            check = verify_all.check_compile(paper, empty_scripts)
        self.assertEqual(check["status"], "ERROR")
        self.assertIn("check_latex_log.py", check["detail"])

    def test_no_log_is_na(self) -> None:
        with support.temp_dir() as tmp:
            paper = Path(tmp) / "论文"
            paper.mkdir()
            check = verify_all.check_compile(paper, support.SCRIPTS_DIR)
        self.assertEqual(check["status"], "N/A")


class SoftParsingTests(unittest.TestCase):
    def test_comma_and_space(self) -> None:
        self.assertEqual(verify_all._parse_soft(["compile,code", "format"]), ["compile", "code", "format"])

    def test_unknown_soft_rejected(self) -> None:
        with self.assertRaises(ValueError):
            verify_all._parse_soft(["不存在"])


class VerifyAllIntegrationTests(unittest.TestCase):
    """空项目：不得报 all_pass，且缺依赖项以 SKIP 计入 skipped。"""

    def test_empty_project_not_pass_and_skip_counted(self) -> None:
        with support.temp_dir() as tmp:
            (Path(tmp) / "2026A").mkdir()
            report = verify_all.verify_all(Path(tmp), "2026A")
        self.assertFalse(report["all_pass"])
        self.assertTrue(report["skipped"])  # N/A 项进入 skipped
        self.assertTrue(report["thresholds"])  # 阈值来源可溯源

    def test_json_serializable(self) -> None:
        with support.temp_dir() as tmp:
            (Path(tmp) / "2026A").mkdir()
            report = verify_all.verify_all(Path(tmp), "2026A")
        json.dumps(report, ensure_ascii=False)


class FormatCheckTests(unittest.TestCase):
    """格式门：命令级匹配（不吃注释）、\\input 递归、悬空引用与重复标签。"""

    def _paper(self, tmp: str, body: str, extra: dict[str, str] | None = None) -> Path:
        paper = Path(tmp) / "论文"
        paper.mkdir(parents=True, exist_ok=True)
        (paper / "论文.tex").write_text(body, encoding="utf-8", newline="\n")
        for name, text in (extra or {}).items():
            (paper / name).write_text(text, encoding="utf-8", newline="\n")
        return paper

    def test_comment_with_forbidden_word_passes(self) -> None:
        with support.temp_dir() as tmp:
            paper = self._paper(
                tmp,
                "% 这里不写 \\newpage 也不写 \\tableofcontents\n"
                "\\section{核心公式汇总}\n\\begin{abstract}误差 3.2\\%\\end{abstract}\n"
                "\\label{eq:a} 见 \\cref{eq:a}。\n",
            )
            result = verify_all.check_format(paper)
        self.assertEqual(result["status"], "PASS", result["detail"])

    def test_dangling_cref_and_duplicate_label_fail(self) -> None:
        with support.temp_dir() as tmp:
            paper = self._paper(
                tmp,
                "\\section{核心公式汇总}\n\\begin{abstract}0.97\\end{abstract}\n"
                "\\label{eq:a} \\label{eq:a} 见 \\cref{eq:a,fig:missing}。\n",
            )
            result = verify_all.check_format(paper)
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("重复 \\label", result["detail"])
        self.assertIn("fig:missing", result["detail"])
        self.assertNotIn("eq:a)", result["detail"].split("悬空引用")[-1])

    def test_input_files_are_scanned(self) -> None:
        """标签写在被 \\input 的子文件里，也不得判成悬空。"""
        with support.temp_dir() as tmp:
            paper = self._paper(
                tmp,
                "\\section{核心公式汇总}\n\\begin{abstract}1.5\\end{abstract}\n"
                "\\input{5.1.问题1建模}\n见 \\cref{eq:obj}。\n",
                {"5.1.问题1建模.tex": "\\begin{equation}\\label{eq:obj}x=1\\end{equation}\n"},
            )
            result = verify_all.check_format(paper)
        self.assertEqual(result["status"], "PASS", result["detail"])


class WorkspaceResolutionTests(unittest.TestCase):
    """root/problem 与 root 自身即项目目录两种布局都要认。"""

    def test_nested_layout_wins(self) -> None:
        with support.temp_dir() as tmp:
            nested = Path(tmp) / "2023B"
            nested.mkdir(parents=True)
            (nested / "求解").mkdir()
            self.assertEqual(verify_all.resolve_workspace(Path(tmp), "2023B"), nested.resolve())

    def test_project_dir_layout_falls_back_to_root(self) -> None:
        """在 PROJECT_ROOT 里直接跑（SKILL.md 的 PROJECT_ROOT/求解/ 布局）。"""
        with support.temp_dir() as tmp:
            project = Path(tmp) / "2026A"
            (project / "求解" / "问题1").mkdir(parents=True)
            (project / "论文").mkdir()
            self.assertEqual(
                verify_all.resolve_workspace(project, "2026A"),
                project.resolve(),
            )

    def test_unknown_layout_raises_with_hint(self) -> None:
        with support.temp_dir() as tmp:
            empty = Path(tmp) / "空目录"
            empty.mkdir()
            with self.assertRaises(ValueError) as ctx:
                verify_all.resolve_workspace(empty, "2023B")
            message = str(ctx.exception)
        self.assertIn("2023B", message)
        self.assertIn("求解", message)


if __name__ == "__main__":
    unittest.main()
