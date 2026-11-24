# -*- coding: utf-8 -*-
"""merge_tex 测试：缩进只叠加一次、兄弟节点重复引用、循环引用、% 注释行。"""

from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

MERGE_PATH = support.REPO_ROOT / "templates" / "论文" / "merge_tex.py"


def load_merge_module():
    """按文件路径加载模板内的 merge_tex（目录名含中文，避免包名假设）。"""
    spec = importlib.util.spec_from_file_location("merge_tex_under_test", MERGE_PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


merge_tex = load_merge_module()


class IndentationTests(unittest.TestCase):
    def test_indent_applied_once(self) -> None:
        with support.temp_dir() as tmp:
            root = Path(tmp)
            (root / "sub.tex").write_text("line1\nline2\n", encoding="utf-8", newline="\n")
            (root / "main.tex").write_text("before\n  \\input{sub.tex}\nafter\n", encoding="utf-8", newline="\n")
            merged = merge_tex.merge_tex(str(root / "main.tex"))
        self.assertIn("  line1\nline2\n", merged)
        self.assertNotIn("  line2", merged)

    def test_nested_indent_not_accumulated(self) -> None:
        with support.temp_dir() as tmp:
            root = Path(tmp)
            (root / "deep.tex").write_text("deep-line\n", encoding="utf-8", newline="\n")
            (root / "mid.tex").write_text("    \\input{deep.tex}\n", encoding="utf-8", newline="\n")
            (root / "main.tex").write_text("  \\input{mid.tex}\n", encoding="utf-8", newline="\n")
            merged = merge_tex.merge_tex(str(root / "main.tex"))
        # 内层 4 空格来自 mid.tex 自身；外层 2 空格只作用于替换的第一行
        self.assertIn("      deep-line", merged)
        self.assertNotIn("        deep-line", merged)

    def test_commented_input_expanded_by_default(self) -> None:
        with support.temp_dir() as tmp:
            root = Path(tmp)
            (root / "sec.tex").write_text("section-body\n", encoding="utf-8", newline="\n")
            (root / "main.tex").write_text("% \\input{sec.tex}\n", encoding="utf-8", newline="\n")
            merged = merge_tex.merge_tex(str(root / "main.tex"))
        self.assertIn("section-body", merged)

    def test_commented_input_kept_when_requested(self) -> None:
        with support.temp_dir() as tmp:
            root = Path(tmp)
            (root / "sec.tex").write_text("section-body\n", encoding="utf-8", newline="\n")
            (root / "main.tex").write_text("% \\input{sec.tex}\n", encoding="utf-8", newline="\n")
            merged = merge_tex.merge_tex(str(root / "main.tex"), keep_commented=True)
        self.assertIn("% \\input{sec.tex}", merged)
        self.assertNotIn("section-body", merged)


class GraphTests(unittest.TestCase):
    def test_sibling_may_include_same_file(self) -> None:
        """a.tex 与 b.tex 都引用 common.tex 是合法的，不能被 seen 误跳。"""
        with support.temp_dir() as tmp:
            root = Path(tmp)
            (root / "common.tex").write_text("COMMON\n", encoding="utf-8", newline="\n")
            (root / "a.tex").write_text("A\n\\input{common.tex}\n", encoding="utf-8", newline="\n")
            (root / "b.tex").write_text("B\n\\input{common.tex}\n", encoding="utf-8", newline="\n")
            (root / "main.tex").write_text("\\input{a.tex}\n\\input{b.tex}\n", encoding="utf-8", newline="\n")
            merged = merge_tex.merge_tex(str(root / "main.tex"))
        self.assertEqual(merged.count("COMMON"), 2)

    def test_cycle_detected_without_recursion_error(self) -> None:
        with support.temp_dir() as tmp:
            root = Path(tmp)
            (root / "a.tex").write_text("A\n\\input{b.tex}\n", encoding="utf-8", newline="\n")
            (root / "b.tex").write_text("B\n\\input{a.tex}\n", encoding="utf-8", newline="\n")
            merged = merge_tex.merge_tex(str(root / "a.tex"))
        self.assertIn("跳过循环引用", merged)
        self.assertEqual(merged.count("A\n"), 1)

    def test_missing_commented_include_kept_as_comment(self) -> None:
        """注释掉且文件缺失的 \\input 保持原样，不替换成"未找到"标记。"""
        with support.temp_dir() as tmp:
            root = Path(tmp)
            (root / "main.tex").write_text("% \\input{缺失.tex}\n", encoding="utf-8", newline="\n")
            merged = merge_tex.merge_tex(str(root / "main.tex"))
        self.assertIn("% \\input{缺失.tex}", merged)
        self.assertNotIn("未找到", merged)

    def test_missing_include_marked(self) -> None:
        with support.temp_dir() as tmp:
            root = Path(tmp)
            (root / "main.tex").write_text("\\input{缺失.tex}\n", encoding="utf-8", newline="\n")
            merged = merge_tex.merge_tex(str(root / "main.tex"))
        self.assertIn("未找到", merged)


class CliTests(unittest.TestCase):
    def test_missing_source_exit_2(self) -> None:
        result = support.run_script(
            MERGE_PATH, "不存在的.tex", "--json", cwd=str(MERGE_PATH.parent)
        )
        self.assertEqual(result.returncode, 2)

    def test_merge_writes_lf(self) -> None:
        with support.temp_dir() as tmp:
            root = Path(tmp)
            (root / "sub.tex").write_text("x\n", encoding="utf-8", newline="\n")
            (root / "main.tex").write_text("\\input{sub.tex}\n", encoding="utf-8", newline="\n")
            out = root / "out.tex"
            result = support.run_script(MERGE_PATH, str(root / "main.tex"), str(out), "--json")
            raw = out.read_bytes()
        self.assertEqual(result.returncode, 0)
        self.assertNotIn(b"\r\n", raw)
        self.assertIn(b"x", raw)


if __name__ == "__main__":
    unittest.main()
