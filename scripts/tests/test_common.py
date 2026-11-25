# -*- coding: utf-8 -*-
"""共享基础设施测试：字节解码顺序、阈值查找顺序/深合并/坏文件报警、LaTeX 源收集。"""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

sys.path.insert(0, str(support.SCRIPTS_DIR))
from review_loop import common  # noqa: E402


class DecodeBytesTests(unittest.TestCase):
    """子进程/文件字节必须能按 UTF-8 与 GBK 正确解码。"""

    def test_utf8_decoded(self) -> None:
        self.assertEqual(common.decode_bytes("中文通过".encode("utf-8")), "中文通过")

    def test_gbk_decoded(self) -> None:
        # Windows 上子脚本若按 cp936 输出，旧版硬编码 utf-8 会解析失败
        self.assertEqual(common.decode_bytes("中文通过".encode("gbk")), "中文通过")

    def test_gbk_decoded_when_locale_is_single_byte_codepage(self) -> None:
        # 英文 Windows 的 locale.getpreferredencoding() 是 cp1252：单字节代码页能把
        # 任意字节"成功"解码成乱码且不抛异常，故 GB 系编码必须排在 locale 之前。
        with mock.patch.object(common.locale, "getpreferredencoding", return_value="cp1252"):
            self.assertEqual(common.decode_bytes("中文通过".encode("gbk")), "中文通过")
            self.assertEqual(common.decode_bytes("中文通过".encode("utf-8")), "中文通过")

    def test_empty_bytes(self) -> None:
        self.assertEqual(common.decode_bytes(b""), "")

    def test_undecodable_never_raises(self) -> None:
        self.assertIsInstance(common.decode_bytes(b"\xff\xfe\x00\x81"), str)

    def test_explicit_encoding_first(self) -> None:
        self.assertEqual(common.decode_bytes("中文".encode("gbk"), encodings=["gbk"]), "中文")


class ThresholdTests(unittest.TestCase):
    """阈值查找顺序：$ULTRAMATH_THRESHOLDS → 仓库根 values/ → 内置默认。"""

    def test_repo_thresholds_loaded(self) -> None:
        thresholds = common.load_thresholds()
        self.assertEqual(thresholds["verify"]["passBelow"], 0.1)
        self.assertEqual(thresholds["figures"]["minAvgScore"], 80)
        self.assertIn("values", common.threshold_source().replace("\\", "/"))

    def test_env_override_wins(self) -> None:
        with support.temp_dir() as tmp:
            override = Path(tmp) / "thresholds.json"
            override.write_text(
                json.dumps({"aiTaste": {"minAvgScore": 42}}), encoding="utf-8", newline="\n"
            )
            old = os.environ.get("ULTRAMATH_THRESHOLDS")
            os.environ["ULTRAMATH_THRESHOLDS"] = str(override)
            try:
                thresholds = common.load_thresholds()
                self.assertEqual(common.get_threshold(thresholds, "aiTaste", "minAvgScore"), 42)
                # 深合并：缺的键回退内置默认
                self.assertEqual(thresholds["verify"]["passBelow"], 0.1)
                self.assertEqual(common.threshold_source(), str(override))
            finally:
                if old is None:
                    os.environ.pop("ULTRAMATH_THRESHOLDS", None)
                else:
                    os.environ["ULTRAMATH_THRESHOLDS"] = old

    def test_missing_file_falls_back_to_builtin(self) -> None:
        thresholds = common.load_thresholds(Path("不存在的-thresholds.json"))
        self.assertEqual(thresholds["compile"]["maxErrorLines"], 0)

    def test_bom_prefixed_thresholds_file_is_parsed(self) -> None:
        # PowerShell 的 > 重定向、部分编辑器另存的 JSON 带 BOM：不去掉会让 json.loads 报错，
        # 于是用户改过的阈值被静默丢弃、门禁按内置默认放行。
        with support.temp_dir() as tmp:
            path = Path(tmp) / "thresholds.json"
            path.write_bytes(
                b"\xef\xbb\xbf" + json.dumps({"figures": {"minAvgScore": 91}}).encode("utf-8")
            )
            self.assertFalse(common.read_text(path).startswith("\ufeff"))
            with contextlib.redirect_stderr(io.StringIO()) as err:
                thresholds = common.load_thresholds(path)
            self.assertEqual(common.get_threshold(thresholds, "figures", "minAvgScore"), 91)
            self.assertEqual(common.threshold_source(path), str(path))
            self.assertEqual(err.getvalue(), "", "文件合法时不应报警")

    def test_broken_thresholds_file_warns_and_is_not_used(self) -> None:
        # 把 awardScore 调严了却多打一个逗号：必须让人看见，不能悄悄按默认阈值放行
        with support.temp_dir() as tmp:
            path = Path(tmp) / "thresholds.json"
            path.write_text('{"blindReview": {"awardScore": 90,},}', encoding="utf-8")
            with contextlib.redirect_stderr(io.StringIO()) as err:
                common.load_thresholds(path)
            self.assertIn("[WARN]", err.getvalue())
            self.assertIn(str(path), err.getvalue())
            self.assertNotEqual(common.threshold_source(path), str(path), "坏文件不能被当成生效来源")

    def test_non_object_thresholds_file_warns(self) -> None:
        with support.temp_dir() as tmp:
            path = Path(tmp) / "thresholds.json"
            path.write_text("[1, 2, 3]", encoding="utf-8")
            with contextlib.redirect_stderr(io.StringIO()) as err:
                thresholds = common.load_thresholds(path)
            self.assertIn("顶层不是 JSON 对象", err.getvalue())
            self.assertEqual(thresholds["compile"]["maxErrorLines"], 0)

    def test_missing_explicit_file_warns(self) -> None:
        # 报警按路径去重，这里用一个本文件里独占的路径，不依赖用例执行顺序
        with contextlib.redirect_stderr(io.StringIO()) as err:
            common.load_thresholds(Path("不存在的-explicit-thresholds.json"))
        self.assertIn("文件不存在", err.getvalue())

    def test_missing_env_file_warns(self) -> None:
        old = os.environ.get("ULTRAMATH_THRESHOLDS")
        os.environ["ULTRAMATH_THRESHOLDS"] = str(Path("不存在的-env-thresholds.json"))
        try:
            with contextlib.redirect_stderr(io.StringIO()) as err:
                common.load_thresholds()
            self.assertIn("不存在的-env-thresholds.json", err.getvalue())
        finally:
            if old is None:
                os.environ.pop("ULTRAMATH_THRESHOLDS", None)
            else:
                os.environ["ULTRAMATH_THRESHOLDS"] = old


class ThresholdWarningOutputTests(unittest.TestCase):
    """阈值报警除了 stderr，还要跟着 print_json 进 stdout——下游（runner/闭环）只解析 stdout JSON。"""

    def test_print_json_carries_warnings(self) -> None:
        # 全局报警列表按进程累积，这里换成空列表，免得别处触发过的报警混进来
        with mock.patch.object(common, "_threshold_warnings", []), support.temp_dir() as tmp:
            path = Path(tmp) / "thresholds.json"
            path.write_text("{bad json", encoding="utf-8")
            with contextlib.redirect_stderr(io.StringIO()):
                common.load_thresholds(path)
            self.assertEqual(len(common.threshold_warnings()), 1)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                common.print_json({"verdict": "award"})
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["verdict"], "award", "原有字段不能被改动")
        self.assertEqual(len(payload["threshold_warnings"]), 1)
        self.assertIn(str(path), payload["threshold_warnings"][0])

    def test_print_json_untouched_without_warnings(self) -> None:
        with mock.patch.object(common, "_threshold_warnings", []):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                common.print_json({"a": 1})
            self.assertEqual(json.loads(out.getvalue()), {"a": 1})
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                common.print_json([1, 2])
            self.assertEqual(json.loads(out.getvalue()), [1, 2])

    def test_cli_json_output_carries_threshold_warnings(self) -> None:
        # 端到端：--thresholds 指向坏文件时，子进程 --json 的 stdout 与 stderr 都要看得见
        with support.temp_dir() as tmp:
            broken = Path(tmp) / "thresholds.json"
            broken.write_text('{"compile": {"maxErrorLines": 0,}}', encoding="utf-8")
            log = Path(tmp) / "论文.log"
            log.write_text("This is XeTeX\nNo pages of output.\n", encoding="utf-8")
            done = support.run_script(
                support.SCRIPTS_DIR / "check_latex_log.py", str(log), "--json", "--thresholds", str(broken)
            )
            stderr = support.decode(done.stderr)
            payload = json.loads(support.decode(done.stdout))
            self.assertIn("[WARN]", stderr)
            self.assertTrue(
                any(str(broken) in item for item in payload.get("threshold_warnings", [])),
                payload.get("threshold_warnings"),
            )


class TextFileTests(unittest.TestCase):
    """read_text：论文、账本、代码可能带 BOM 或根本不是 UTF-8。"""

    def test_read_text_strips_bom(self) -> None:
        with support.temp_dir() as tmp:
            path = Path(tmp) / "note.md"
            path.write_bytes(b"\xef\xbb\xbf" + "标题".encode("utf-8"))
            self.assertEqual(common.read_text(path), "标题")

    def test_read_text_decodes_gbk(self) -> None:
        with support.temp_dir() as tmp:
            path = Path(tmp) / "账本.json"
            payload = json.dumps({"note": "已修复：图 3 的纵轴改为对数坐标"}, ensure_ascii=False)
            path.write_bytes(payload.encode("gbk"))
            self.assertEqual(json.loads(common.read_text(path))["note"], "已修复：图 3 的纵轴改为对数坐标")

    def test_read_text_normalizes_crlf(self) -> None:
        # Windows 开发机（core.autocrlf=true）磁盘上是 CRLF；各判据混用 $ 锚点与
        # splitlines()，尾部 \r 会让"行尾"多一个空位。读入口统一归一化。
        with support.temp_dir() as tmp:
            path = Path(tmp) / "论文.tex"
            path.write_bytes("第一行\r\n第二行\r\n".encode("utf-8"))
            self.assertEqual(common.read_text(path), "第一行\n第二行\n")
            # 老式 Mac 的 lone CR 同样归一化，不留 \r
            path.write_bytes(b"a\rb")
            self.assertEqual(common.read_text(path), "a\nb")


class TexSourceTests(unittest.TestCase):
    """论文侧各检查共用的文件集与剥除规则（口径必须只有一份）。"""

    def test_collect_follows_input_and_skips_commented_or_stray_files(self) -> None:
        with support.temp_dir() as tmp:
            paper = Path(tmp)
            (paper / "论文.tex").write_text(
                "\\input{1.摘要}\n"
                "% \\input{旧稿}\n"
                "\\input{5.1.问题1建模}\n"
                "\\includegraphics[width=0.8\\textwidth]{f.png}\n",
                encoding="utf-8",
            )
            for name in ("1.摘要.tex", "5.1.问题1建模.tex", "旧稿.tex"):
                (paper / name).write_text("正文\n", encoding="utf-8")
            files = [path.name for path in common.collect_tex_files(paper)]
            # 注释里的 \input 与目录里没被引用的旧稿都不算论文；带点的中文名不能被当成扩展名切开
            self.assertEqual(files, ["论文.tex", "1.摘要.tex", "5.1.问题1建模.tex"])

    def test_collect_without_main_file_is_empty(self) -> None:
        with support.temp_dir() as tmp:
            self.assertEqual(common.collect_tex_files(Path(tmp)), [])

    def test_collect_survives_missing_included_file(self) -> None:
        with support.temp_dir() as tmp:
            (Path(tmp) / "论文.tex").write_text("\\input{不存在}\n", encoding="utf-8")
            self.assertEqual([path.name for path in common.collect_tex_files(Path(tmp))], ["论文.tex"])

    def test_collect_terminates_on_circular_input(self) -> None:
        with support.temp_dir() as tmp:
            (Path(tmp) / "论文.tex").write_text("\\input{a}\n", encoding="utf-8")
            (Path(tmp) / "a.tex").write_text("\\input{论文}\n", encoding="utf-8")
            self.assertEqual(len(common.collect_tex_files(Path(tmp))), 2)

    def test_strip_comments_keeps_escaped_percent_and_line_count(self) -> None:
        text = "增长率 50\\% 以上 % 注释里的 99.9% 不算\n第二行\n"
        stripped = common.strip_tex_comments(text)
        self.assertIn("50\\%", stripped)
        self.assertNotIn("99.9", stripped)
        self.assertEqual(stripped.count("\n"), text.count("\n"))

    def test_strip_non_content_drops_command_arguments_only(self) -> None:
        text = (
            "如图\\cref{fig:12}所示，共 134{,}827 人\\cite{a1}\\label{tab:3}\n"
            "\\includegraphics[width=0.9\\textwidth]{fig2_v3.png}\n"
        )
        stripped = common.strip_tex_non_content(text)
        for token in ("fig:12", "a1", "tab:3", "fig2_v3.png", "0.9"):
            self.assertNotIn(token, stripped, token)
        self.assertIn("134{,}827", stripped)
        self.assertEqual(stripped.count("\n"), text.count("\n"))

    def test_strip_code_blocks_blanks_listings_but_keeps_line_count(self) -> None:
        text = "前\n\\begin{lstlisting}\n# \\tableofcontents\nseed = 99\n\\end{lstlisting}\n后\n"
        stripped = common.strip_tex_code_blocks(text)
        self.assertNotIn("tableofcontents", stripped)
        self.assertNotIn("seed = 99", stripped)
        self.assertEqual(stripped.count("\n"), text.count("\n"))


if __name__ == "__main__":
    unittest.main()
