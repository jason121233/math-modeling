# -*- coding: utf-8 -*-
"""verify_all 测试：脚本定位、GBK 输出解码、N/A 语义、缺失脚本 → ERROR。"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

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


class DegradationTests(unittest.TestCase):
    """1.3.3 跨平台报告：缺可选依赖时必须降级，不能崩溃或假 FAIL。"""

    def test_rebuild_log_missing_xelatex_is_four_tuple(self) -> None:
        with support.temp_dir() as tmp:
            with mock.patch.object(verify_all.shutil, "which", return_value=None):
                result = verify_all._rebuild_log(Path(tmp) / "论文", support.SCRIPTS_DIR)
        self.assertEqual(len(result), 4)
        self.assertEqual(result[:2], (None, None))
        self.assertEqual(result[2], "未找到 xelatex")
        self.assertFalse(result[3])

    def test_rebuild_log_missing_tex_is_four_tuple(self) -> None:
        with support.temp_dir() as tmp:
            paper = Path(tmp) / "论文"
            paper.mkdir()
            with mock.patch.object(verify_all.shutil, "which", return_value="/usr/bin/xelatex"):
                result = verify_all._rebuild_log(paper, support.SCRIPTS_DIR)
        self.assertEqual(len(result), 4)
        self.assertEqual(result[:2], (None, None))
        self.assertEqual(result[2], "无 论文.tex")
        self.assertFalse(result[3])

    def test_rebuild_log_timeout_is_four_tuple(self) -> None:
        with support.temp_dir() as tmp:
            paper = Path(tmp) / "论文"
            paper.mkdir()
            (paper / "论文.tex").write_text("\\documentclass{article}", encoding="utf-8")
            with mock.patch.object(verify_all.shutil, "which", return_value="/usr/bin/xelatex"), \
                    mock.patch.object(
                        verify_all.subprocess,
                        "run",
                        side_effect=subprocess.TimeoutExpired("xelatex", 1),
                    ):
                result = verify_all._rebuild_log(paper, support.SCRIPTS_DIR, timeout=1)
        self.assertEqual(len(result), 4)
        self.assertEqual(result[:2], (None, None))
        self.assertIn("编译超时", result[2])
        self.assertFalse(result[3])

    def test_shadow_skip_does_not_hard_fail_unchanged_artifacts(self) -> None:
        """缺 matplotlib 被跳过时，产物未改写不能记成 hard-fail。"""
        with support.temp_dir() as tmp:
            problem = Path(tmp) / "2026C"
            script = problem / "求解" / "问题1" / "问题1_求解.py"
            script.parent.mkdir(parents=True)
            script.write_text("print('run')\n", encoding="utf-8")
            result_file = problem / "求解" / "问题1" / "结果" / "out.csv"
            result_file.parent.mkdir(parents=True)
            result_file.write_text("value\n1\n", encoding="utf-8")
            fake = subprocess.CompletedProcess(
                args=[sys.executable, str(script)],
                returncode=1,
                stdout="",
                stderr="ModuleNotFoundError: No module named 'matplotlib'\n",
            )
            with mock.patch.object(verify_all.subprocess, "run", return_value=fake):
                issues, artifact_issues, skips = verify_all._run_shadow_scripts(
                    problem, [script], timeout=5
                )
        self.assertEqual(skips, ["求解/问题1/问题1_求解.py 缺可选依赖 matplotlib，未执行"])
        self.assertEqual(issues, [])
        self.assertEqual(artifact_issues, [])

    def test_check_code_returns_skip_when_shadow_skipped(self) -> None:
        """所有脚本因缺可选依赖跳过时，code 门必须是 SKIP，不是 PASS 或 FAIL。"""
        problem = support.REPO_ROOT / "benchmarks" / "apmcm" / "fixtures" / "minimal-ok" / "2026C"
        with mock.patch.object(
            verify_all, "_run_shadow_scripts", return_value=([], [], ["缺可选依赖 matplotlib"])
        ):
            report = verify_all.check_code(problem)
        self.assertEqual(report["status"], "SKIP", report)
        self.assertIn("运行验证跳过", report["detail"])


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
                {"id": "paper_present", "status": "PASS", "detail": "论文/论文.tex 存在"},
                {"id": "compile", "status": "N/A", "detail": "无 论文.log(未编译)"},
                {"id": "format", "status": "PASS", "detail": "ok"},
                {"id": "placeholder", "status": "PASS", "detail": "ok"},
                {"id": "ai_taste", "status": "PASS", "detail": "ok"},
                {"id": "numbers", "status": "PASS", "detail": "ok"},
                {"id": "code", "status": "PASS", "detail": "ok"},
            ]
        )
        self.assertTrue(report["all_pass"])
        self.assertEqual(report["missing"], [])
        self.assertEqual(report["allow_missing"], ["compile"])

    def test_allow_missing_code_is_rejected(self) -> None:
        """--allow-missing 不能把整个 求解/ 目录豁免。"""
        with self.assertRaises(ValueError):
            verify_all.summarize_checks(
                [{"id": "code", "status": "N/A", "detail": "无 求解/"},],
                allow_missing=["code"],
            )

    def test_allow_missing_exempts_named_check(self) -> None:
        """显式豁免后，该 N/A 不再阻断。"""
        report = verify_all.summarize_checks(
            [
                {"id": "paper_present", "status": "PASS", "detail": "论文/论文.tex 存在"},
                {"id": "compile", "status": "N/A", "detail": "无 论文.log(未编译)"},
                {"id": "format", "status": "PASS", "detail": "ok"},
                {"id": "placeholder", "status": "PASS", "detail": "ok"},
                {"id": "ai_taste", "status": "PASS", "detail": "ok"},
                {"id": "numbers", "status": "PASS", "detail": "ok"},
                {"id": "code", "status": "PASS", "detail": "ok"},
            ],
            allow_missing=["compile"],
        )
        self.assertTrue(report["all_pass"])
        self.assertEqual(report["missing"], [])
        self.assertEqual(report["allow_missing"], ["compile"])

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

    def test_suspect_is_not_pass(self) -> None:
        """显示精度降级是 SUSPECT：必须进 suspects，不能 all_pass。"""
        report = verify_all.summarize_checks(
            [
                {"id": "compile", "status": "PASS", "detail": "ok"},
                {"id": "numbers", "status": "SUSPECT", "detail": "0.934→0.93"},
            ]
        )
        self.assertFalse(report["all_pass"])
        self.assertEqual(report["suspects"], ["numbers"])
        self.assertNotIn("numbers", report["failed"])
        self.assertEqual(verify_all.exit_code_for(report), 3)

    def test_literature_unverified_refs_are_summed_at_top_level(self) -> None:
        """文献未核验也要进顶层 unverified，不能只藏在 detail 里。"""
        report = verify_all.summarize_checks(
            [
                {"id": "citations", "status": "FAIL", "detail": "1 条文献无 DOI", "unverified": ["ref5"]},
                {"id": "code", "status": "PASS", "detail": "ok"},
            ]
        )
        self.assertFalse(report["all_pass"])
        self.assertIn("ref5", report["unverified"])
        self.assertIn("ref5", report["unverified_refs"])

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

    def test_all_soft_fails_are_not_pass(self) -> None:
        """全软降级必须 all_pass=false、退出码 3，不能靠 --soft 把缺陷夹具洗成通过。"""
        checks = [
            {"id": "compile", "status": "FAIL", "detail": "错误多"},
            {"id": "format", "status": "FAIL", "detail": "缺公式"},
        ]
        report = verify_all.summarize_checks(checks, soft=["compile", "format"], soft_reason="规则不适用")
        self.assertFalse(report["all_pass"])
        self.assertEqual(report["downgraded"], ["compile", "format"])
        self.assertEqual(verify_all.exit_code_for(report), 3)

    def test_soft_downgrades_but_does_not_pass(self) -> None:
        """soft 只把失败降成 WARN；降级项记入 downgraded，整份报告不能 all_pass。"""
        report = verify_all.summarize_checks(
            [
                {"id": "compile", "status": "FAIL", "detail": "错误多"},
                {"id": "code", "status": "PASS", "detail": ""},
            ],
            soft=["compile"],
            soft_reason="本机无 TeX",
        )
        self.assertFalse(report["all_pass"])
        self.assertEqual(report["warns"], ["compile"])
        self.assertEqual(report["downgraded"], ["compile"])
        self.assertEqual(report["soft_reason"], "本机无 TeX")
        self.assertEqual(report["blocking_checks"], ["code"])


class CompileCacheTests(unittest.TestCase):
    """1.3.1：编译缓存必须按内容失效，不能把旧日志洗成新编译。"""

    def _paper(self, tmp: Path, body: str) -> Path:
        paper = tmp / "论文"
        paper.mkdir()
        (paper / "论文.tex").write_text(body, encoding="utf-8")
        return paper

    @unittest.skipUnless(shutil.which("xelatex"), "本机无 xelatex")
    def test_compile_cache_key_changes_when_source_changes(self) -> None:
        with support.temp_dir() as tmp:
            paper = self._paper(Path(tmp), "A")
            key_a = verify_all._compile_cache_key(paper, support.SCRIPTS_DIR, 0)
            (paper / "论文.tex").write_text("B", encoding="utf-8")
            key_b = verify_all._compile_cache_key(paper, support.SCRIPTS_DIR, 0)
        self.assertIsNotNone(key_a)
        self.assertNotEqual(key_a, key_b)

    def test_compile_cache_round_trip_and_missing_entry(self) -> None:
        with support.temp_dir() as tmp:
            cache = Path(tmp) / "cache"
            log = Path(tmp) / "论文.log"
            log.write_text("clean log\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {"ULTRAMATH_COMPILE_CACHE": str(cache)}):
                self.assertIsNone(verify_all._read_compile_cache("missing"))
                verify_all._write_compile_cache("key1", log)
                cached = verify_all._read_compile_cache("key1")
                self.assertIsNotNone(cached)
                self.assertEqual(cached.read_text(encoding="utf-8"), "clean log\n")


class ShadowEnvironmentTests(unittest.TestCase):
    """P1-4：影子运行不能靠 MPLBACKEND 等变量被脚本识别。"""

    def test_shadow_env_drops_harness_markers(self) -> None:
        with mock.patch.dict(
            os.environ,
            {
                "MPLBACKEND": "Agg",
                "MPLCONFIGDIR": "/tmp/mpl",
                "PYTHONDONTWRITEBYTECODE": "1",
                "PYTHONNOUSERSITE": "1",
                "PYTEST_CURRENT_TEST": "test",
                "ULTRAMATH_SECRET": "1",
            },
        ):
            env = verify_all._shadow_env()
        for key in (
            "MPLBACKEND",
            "MPLCONFIGDIR",
            "PYTHONDONTWRITEBYTECODE",
            "PYTHONNOUSERSITE",
            "PYTEST_CURRENT_TEST",
            "ULTRAMATH_SECRET",
        ):
            self.assertNotIn(key, env)
        self.assertEqual(env["PYTHONIOENCODING"], "utf-8")
        self.assertEqual(env["PYTHONUTF8"], "1")


class NumberPrecisionTests(unittest.TestCase):
    """1.3.1：numbers 门也要把显示精度降级标成 SUSPECT。"""

    def test_rounded_literal_is_suspect(self) -> None:
        with support.temp_dir() as tmp:
            root = Path(tmp)
            paper = root / "论文"
            paper.mkdir()
            (paper / "论文.tex").write_text("目标值 0.93。\n", encoding="utf-8")
            frozen = root / "求解" / "问题1" / "结果" / "冻结数字.json"
            frozen.parent.mkdir(parents=True)
            source = root / "求解" / "问题1" / "结果" / "指标.csv"
            source.write_text("指标,值\n目标值,0.934\n", encoding="utf-8")
            frozen.write_text('{"目标值": {"值": 0.934, "来源": "求解/问题1/结果/指标.csv", "sourceKey": "值"}}\n', encoding="utf-8")
            result = verify_all.check_numbers(root, paper)
        self.assertEqual(result["status"], "SUSPECT", result)
        self.assertEqual(len(result["precision_warnings"]), 1)

    def test_exact_literal_passes(self) -> None:
        with support.temp_dir() as tmp:
            root = Path(tmp)
            paper = root / "论文"
            paper.mkdir()
            (paper / "论文.tex").write_text("目标值 0.934。\n", encoding="utf-8")
            frozen = root / "求解" / "问题1" / "结果" / "冻结数字.json"
            frozen.parent.mkdir(parents=True)
            source = root / "求解" / "问题1" / "结果" / "指标.csv"
            source.write_text("指标,值\n目标值,0.934\n", encoding="utf-8")
            frozen.write_text('{"目标值": {"值": 0.934, "来源": "求解/问题1/结果/指标.csv", "sourceKey": "值"}}\n', encoding="utf-8")
            result = verify_all.check_numbers(root, paper)
        self.assertEqual(result["status"], "PASS", result)
    def test_integer_one_does_not_absorb_decimal_frozen_value(self) -> None:
        """论文只写 1 / 0.9083 时，不能把冻结 0.9085 四舍五入吸收成 exact。"""
        literals = [(0.9083, 4, False), (1.0, 0, False)]
        self.assertIsNone(verify_all._number_match_kind(0.9085, literals))
        self.assertEqual(
            verify_all._number_match_kind(0.9085, [(0.9085, 4, False)]),
            ("exact", 0.9085, 4),
        )

    def test_paper_numbers_keep_trial_counts_but_drop_single_digit_enumeration(self) -> None:
        """120 段 / 40 个 trial 是真实试验量要保留；1 个异常是个位数枚举要抹掉。"""
        literals = verify_all._paper_numbers("共 120 段叫声与 40 个 trial，另有 1 个异常。")
        self.assertTrue(any(value == 120.0 for value, _, _ in literals), literals)
        self.assertTrue(any(value == 40.0 for value, _, _ in literals), literals)
        self.assertFalse(any(value == 1.0 for value, _, _ in literals), literals)


class CompileCheckerTests(unittest.TestCase):
    """check_compile 端到端：干净日志 PASS、错误日志 FAIL、脚本缺失 ERROR。"""

    def _paper_dir(self, tmp: Path, log_text: str) -> Path:
        paper = tmp / "论文"
        paper.mkdir(parents=True, exist_ok=True)
        (paper / "论文.log").write_text(log_text, encoding="utf-8", newline="\n")
        return paper

    def test_clean_log_passes(self) -> None:
        with support.temp_dir() as tmp:
            paper = self._paper_dir(Path(tmp), "This is XeTeX\n(./论文.tex\nOutput written on 论文.pdf (3 pages).\n")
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

    def test_undefined_reference_summary_fails(self) -> None:
        """只有 There were undefined references. 汇总行也必须失败。"""
        with support.temp_dir() as tmp:
            paper = self._paper_dir(
                Path(tmp),
                "LaTeX Warning: There were undefined references.\n"
                "LaTeX Warning: There were undefined citations.\n",
            )
            check = verify_all.check_compile(paper, support.SCRIPTS_DIR)
        self.assertEqual(check["status"], "FAIL", check)
        self.assertIn("未定义引用", check["detail"])
        self.assertIn("未定义 citation", check["detail"])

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


    def test_2026c_adds_domain_gate(self) -> None:
        root = support.REPO_ROOT / "benchmarks" / "apmcm" / "fixtures" / "minimal-ok"
        report = verify_all.verify_all(root, "2026C")
        ids = {item["id"] for item in report["checks"]}
        self.assertIn("domain_2026c", ids)

    def test_2023b_has_no_2026c_domain_gate(self) -> None:
        root = support.REPO_ROOT / "benchmarks" / "apmcm" / "fixtures" / "minimal-ok"
        report = verify_all.verify_all(root, "2023B")
        ids = {item["id"] for item in report["checks"]}
        self.assertNotIn("domain_2026c", ids)

    def test_2026c_domain_gate_also_triggers_on_foo_directory(self) -> None:
        """目录名不是 2026C，但内容带 2026C 清单时仍必须跑领域门。"""
        import shutil

        with support.temp_dir() as tmp:
            target = Path(tmp) / "foo"
            shutil.copytree(
                support.REPO_ROOT / "benchmarks" / "apmcm" / "fixtures" / "minimal-ok" / "2026C",
                target,
            )
            report = verify_all.verify_all(Path(tmp), "foo")
        ids = {item["id"] for item in report["checks"]}
        self.assertIn("domain_2026c", ids)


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
                "\\begin{equation}x=1\\end{equation}。\\label{eq:a} 见 \\cref{eq:a}。\n",
            )
            result = verify_all.check_format(paper)
        self.assertEqual(result["status"], "PASS", result["detail"])

    def test_english_formula_summary_passes(self) -> None:
        """APMCM 英文稿用 Core Formula Summary / Key Formulas 也算有汇总节。"""
        with support.temp_dir() as tmp:
            paper = self._paper(
                tmp,
                "\\begin{abstract}Accuracy is 0.93 and F1 is 0.90.\\end{abstract}\n"
                "\\section*{Core Formula Summary}\n\\begin{equation}F(d)=0.93\\end{equation}\n",
            )
            result = verify_all.check_format(paper)
        self.assertEqual(result["status"], "PASS", result["detail"])

    def test_english_todo_is_blocked(self) -> None:
        with support.temp_dir() as tmp:
            paper = self._paper(
                tmp,
                "\\begin{abstract}Accuracy is 0.93.\\end{abstract}\n"
                "\\section{Key Formulas}\nTODO: add the fidelity equation.\n",
            )
            result = verify_all.check_placeholder(paper)
        self.assertEqual(result["status"], "FAIL", result)
        self.assertIn("TODO", result["detail"])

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
                "\\begin{equation}x=1\\end{equation}。\\input{5.1.问题1建模}\n见 \\cref{eq:obj}。\n",
                {"5.1.问题1建模.tex": "\\begin{equation}\\label{eq:obj}x=1\\end{equation}\n"},
            )
            result = verify_all.check_format(paper)
        self.assertEqual(result["status"], "PASS", result["detail"])


    def test_template_sample_prose_fails(self) -> None:
        """摘要照抄模板示例段（含 12.3% 等编造数字）必须判 FAIL——format 会放行。"""
        with support.temp_dir() as tmp:
            paper = self._paper(
                tmp,
                "\\section{核心公式汇总}\n\\begin{abstract}误差 12.3\\%\\end{abstract}\n"
                "资源受限条件下的生产调度是运筹学中的重要课题。\n",
            )
            result = verify_all.check_placeholder(paper)
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("摘要仍是模板示例段", result["detail"])

    def test_example_number_marker_fails(self) -> None:
        with support.temp_dir() as tmp:
            paper = self._paper(
                tmp,
                "\\begin{abstract}误差 3.2\\%\\end{abstract}\n"
                "得最优总成本 $Z^*$（示例数值，替换为实际结果）。\n",
            )
            result = verify_all.check_placeholder(paper)
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("示例数值", result["detail"])

    def test_template_comments_are_not_placeholders(self) -> None:
        """模板里保留的讲解注释不算残留，只看渲染出来的文字。"""
        with support.temp_dir() as tmp:
            paper = self._paper(
                tmp,
                "% ⚠️ 下面是示例正文，交付前整段替换。\n"
                "\\section{核心公式汇总}\n\\begin{abstract}误差 3.2\\%\\end{abstract}\n"
                "本文基于真实数据得到误差 3.2\\%。\n",
            )
            result = verify_all.check_placeholder(paper)
        self.assertEqual(result["status"], "PASS", result["detail"])

    def test_ellipsis_placeholder_fails(self) -> None:
        with support.temp_dir() as tmp:
            paper = self._paper(
                tmp,
                "\\begin{abstract}误差 3.2\\%\\end{abstract}\n可看出瓶颈资源集中在……\n",
            )
            result = verify_all.check_placeholder(paper)
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("省略号占位", result["detail"])

    def test_fake_reference_author_fails(self) -> None:
        """参考文献留着「张某某」就交，等于引用了不存在的文献。"""
        with support.temp_dir() as tmp:
            paper = self._paper(
                tmp,
                "\\begin{abstract}误差 3.2\\%\\end{abstract}\n"
                "\\begin{thebibliography}{99}\\bibitem{a} 张某某. 题名[J]. 刊名, 2023.\n"
                "\\end{thebibliography}\n",
            )
            result = verify_all.check_placeholder(paper)
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("参考文献作者仍是模板占位", result["detail"])

    def test_placeholder_figure_box_fails(self) -> None:
        """图 2 那种空框占位（标题写"示例占位，替换为实际图片"）必须拦。"""
        with support.temp_dir() as tmp:
            paper = self._paper(
                tmp,
                "\\begin{abstract}误差 3.2\\%\\end{abstract}\n"
                "\\begin{figure}\\fbox{占位图：敏感性龙卷风图}\n"
                "\\caption{参数敏感性龙卷风图（示例占位，替换为实际图片）}\n\\end{figure}\n",
            )
            result = verify_all.check_placeholder(paper)
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("图片仍是占位空框", result["detail"])
        # 三条字面量命中同一文件同一原因，去重后只报一条。
        self.assertEqual(result["detail"].count("图片仍是占位空框"), 1)

    def test_step_grid_fails_but_single_step_passes(self) -> None:
        """步骤1…9 九宫格没改要拦；正文里只提一个"步骤1"不算占位。"""
        with support.temp_dir() as tmp:
            grid = self._paper(
                tmp,
                "\\begin{abstract}误差 3.2\\%\\end{abstract}\n"
                "\\node{步骤1}; \\node{步骤2}; \\node{步骤3}; \\node{步骤9}\n",
            )
            result = verify_all.check_placeholder(grid)
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("流程图仍是模板占位", result["detail"])

        with support.temp_dir() as tmp:
            single = self._paper(
                tmp,
                "\\begin{abstract}误差 3.2\\%\\end{abstract}\n求解按步骤1、步骤2依次进行。\n",
            )
            result = verify_all.check_placeholder(single)
        self.assertEqual(result["status"], "PASS", result["detail"])

    def test_b9_body_mention_without_heading_fails(self) -> None:
        """正文随便写一句 Core Formula Summary 不能冒充汇总节。"""
        with support.temp_dir() as tmp:
            paper = self._paper(
                tmp,
                "\\begin{abstract}Accuracy is 0.93.\\end{abstract}\n"
                "本文引用 Core Formula Summary 作为说明，但没有对应标题。\n",
            )
            result = verify_all.check_format(paper)
        self.assertEqual(result["status"], "FAIL", result)
        self.assertIn("核心公式汇总节", result["detail"])

    def test_abstract_algebra_is_not_an_abstract_heading(self) -> None:
        with support.temp_dir() as tmp:
            paper = self._paper(
                tmp,
                "\\section*{Abstract Algebra}\n"
                "正文没有摘要。\n\\section{核心公式汇总}\n$F=1$。\n",
            )
            result = verify_all.check_format(paper)
        self.assertEqual(result["status"], "FAIL", result)
        self.assertIn("未找到摘要", result["detail"])

    def test_zero_width_todo_fails(self) -> None:
        with support.temp_dir() as tmp:
            paper = self._paper(
                tmp,
                "\\begin{abstract}误差 3.2\\%\\end{abstract}\nTO\u200bDO: 补模型。\n",
            )
            result = verify_all.check_placeholder(paper)
        self.assertEqual(result["status"], "FAIL", result)
        self.assertIn("TODO", result["detail"])


class ScriptSignalTests(unittest.TestCase):
    """P2-04：无种子随机、split 前 fit 必须在 AST 信号里可见。"""

    def _signals(self, body: str) -> dict:
        with support.temp_dir() as tmp:
            script = Path(tmp) / "run.py"
            script.write_text(body, encoding="utf-8")
            return verify_all._script_signals(script)

    def test_unseeded_random_warns(self) -> None:
        result = self._signals("import random\nx = random.random()\nprint(x)\n")
        self.assertTrue(any("随机调用无 seed" in item for item in result["warnings"]), result)

    def test_fit_before_split_warns_leakage(self) -> None:
        result = self._signals(
            "from sklearn.preprocessing import StandardScaler\n"
            "from sklearn.model_selection import train_test_split\n"
            "scaler = StandardScaler()\n"
            "scaler.fit(X)\n"
            "X_train, X_test, y_train, y_test = train_test_split(X, y)\n"
        )
        self.assertTrue(any("疑似数据泄漏" in item for item in result["warnings"]), result)

    def test_random_state_zero_counts_as_seed(self) -> None:
        result = self._signals(
            "import numpy as np\n"
            "np.random.seed(0)\n"
            "x = np.random.rand()\n"
            "print(x)\n"
        )
        self.assertFalse(any("随机调用无 seed" in item for item in result["warnings"]), result)

class CodeAndFigureTests(unittest.TestCase):
    def test_zero_byte_result_and_image_fail_code_gate(self) -> None:
        """print(1) + 0 字节 CSV/PNG 不能算“结果/图片非空”。"""
        with support.temp_dir() as tmp:
            question = Path(tmp) / "求解" / "问题1"
            (question / "结果").mkdir(parents=True)
            (question / "图片").mkdir()
            (question / "问题1_求解.py").write_text("print(1)\n", encoding="utf-8")
            (question / "结果" / "result.csv").write_bytes(b"")
            (question / "图片" / "fig.png").write_bytes(b"")
            result = verify_all.check_code(Path(tmp))
        self.assertEqual(result["status"], "FAIL", result)
        self.assertIn("空结果/图片", result["detail"])

    def test_pdf_vector_only_is_not_missing(self) -> None:
        """只有 PDF 矢量图时 figures 不应被记 N/A/missing。"""
        with support.temp_dir() as tmp:
            root = Path(tmp)
            paper = root / "论文"
            paper.mkdir()
            (paper / "论文.tex").write_text(
                "\\includegraphics{fig.pdf}\n", encoding="utf-8", newline="\n"
            )
            (paper / "论文.pdf").write_bytes(b"%PDF-1.4 fake")
            solve = root / "求解"
            solve.mkdir()
            result = verify_all.check_figures(support.SCRIPTS_DIR, solve, paper_dir=paper)
        self.assertEqual(result["status"], "PASS", result)
        self.assertIn("PDF 矢量图", result["detail"])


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

    def test_problem_dir_without_outputs_does_not_shadow_project_root(self) -> None:
        """回归：PROJECT_ROOT/2026A/ 里只有赛题 PDF、产物在 PROJECT_ROOT/求解/ 时，
        旧版仅凭"同名目录存在"就钻进 2026A/，八项全报缺产物。"""
        with support.temp_dir() as tmp:
            project = Path(tmp)
            (project / "2026A").mkdir()
            (project / "2026A" / "A.pdf").write_bytes(b"%PDF-1.4\n")
            (project / "求解" / "问题1").mkdir(parents=True)
            self.assertEqual(verify_all.resolve_workspace(project, "2026A"), project.resolve())
            self.assertEqual(verify_all.verify_all(project, "2026A")["problem"], "2026A")

    def test_empty_problem_dir_still_resolves_for_missing_reports(self) -> None:
        """两处都没有标记、但题号目录已建好：返回它，让检查逐项报"缺产物"而不是"工作区不存在"。"""
        with support.temp_dir() as tmp:
            project = Path(tmp)
            (project / "2026B").mkdir()
            report = verify_all.verify_all(project, "2026B")
            self.assertEqual(
                report["missing"],
                [
                    "ai_taste", "citations", "code", "consistency", "figures", "format",
                    "knowledge_source", "numbers", "placeholder", "traceability",
                ],
            )
            self.assertEqual(verify_all.exit_code_for(report), 1)

    def test_both_layers_are_workspaces_prefers_problem_dir(self) -> None:
        with support.temp_dir() as tmp:
            project = Path(tmp)
            (project / "求解").mkdir()
            (project / "2026C" / "论文").mkdir(parents=True)
            self.assertEqual(
                verify_all.resolve_workspace(project, "2026C"), (project / "2026C").resolve()
            )


if __name__ == "__main__":
    unittest.main()
