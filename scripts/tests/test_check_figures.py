# -*- coding: utf-8 -*-
"""check_figures 测试：按扩展名递归收集、空结果 exit 2、默认不写报告。"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

sys.path.insert(0, str(support.SCRIPTS_DIR))
import check_figures  # noqa: E402

SCRIPT = support.SCRIPTS_DIR / "check_figures.py"

try:
    from PIL import Image  # type: ignore

    PIL_AVAILABLE = True
except ImportError:  # pragma: no cover - 本机有 PIL
    PIL_AVAILABLE = False


class SourceHeuristicTests(unittest.TestCase):
    """源码启发式：有源码才评分；无源码按中性计，不因"没找到 .py"扣分。"""

    def test_missing_source_is_neutral_not_zero(self) -> None:
        with support.temp_dir() as tmp:
            root = Path(tmp) / "求解"
            (root / "图片").mkdir(parents=True)
            info = check_figures.check_py_source("fig.png", str(root))
        self.assertTrue(info.get("source_missing"))
        self.assertEqual(info["score"], 2.0)

    def test_pillow_style_save_and_labels_are_recognised(self) -> None:
        """PIL 渲染器用 save_figure/text_xy 之类命名也算规范保存与轴标签。"""
        with support.temp_dir() as tmp:
            root = Path(tmp) / "求解"
            (root / "问题1").mkdir(parents=True)
            (root / "问题1" / "问题1_求解.py").write_text(
                "def save_figure(path):\n    pass\n\n\n"
                "def plot():\n    text_xy(0, 0, 'ok')\n    draw_text(1, 1)\n",
                encoding="utf-8",
            )
            (root / "问题1" / "fig.png").write_bytes(b"x")
            info = check_figures.check_py_source("fig.png", str(root), str(Path("问题1") / "fig.png"))
        self.assertFalse(info.get("source_missing"))
        self.assertTrue(info["details"]["uses_save_figure"])
        self.assertTrue(info["details"]["has_axis_labels"])
        self.assertGreater(info["score"], 1.0)


    def test_source_filename_mapping(self) -> None:
        """同一份 run.py 只有保存 fig2 的名字时，fig1 不能算已映射。"""
        with support.temp_dir() as tmp:
            source = Path(tmp) / "run.py"
            source.write_text('fig.savefig("fig2.png", dpi=300)\n', encoding="utf-8")
            self.assertTrue(check_figures._source_mentions_figure([str(source)], "fig2.png"))
            self.assertFalse(check_figures._source_mentions_figure([str(source)], "fig1.png"))


class UnicodeBoxTests(unittest.TestCase):
    def test_near_blank_image_is_flagged(self) -> None:
        """99% 以上纯白 + 一条 4px 线不能被当成正常图。"""
        if not PIL_AVAILABLE:
            self.skipTest("Pillow 未安装")
        with support.temp_dir() as tmp:
            path = Path(tmp) / "blank.png"
            image = Image.new("RGB", (500, 500), "white")
            for x in range(4):
                for y in range(500):
                    image.putpixel((x, y), (0, 0, 0))
            image.save(path)
            info = check_figures.check_unicode_boxes(str(path))
        self.assertTrue(info["has_boxes"], info)
        self.assertGreater(info["ratio"], 99.0)


class CollectTests(unittest.TestCase):
    def test_recursive_by_extension_not_directory_name(self) -> None:
        """目录名不含"图片"也必须被收集（旧版静默空结果 exit 0）。"""
        with support.temp_dir() as tmp:
            root = Path(tmp) / "求解"
            (root / "图表" / "nested").mkdir(parents=True)
            (root / "图表" / "a.png").write_bytes(b"x")
            (root / "图表" / "nested" / "b.PNG").write_bytes(b"x")
            (root / "图表" / "notes.txt").write_text("x", encoding="utf-8")
            collected = check_figures._collect_pngs(root, "*.png")
        names = sorted(path.name for path in collected)
        self.assertEqual(names, ["a.png", "b.PNG"])

    def test_glob_pattern(self) -> None:
        with support.temp_dir() as tmp:
            root = Path(tmp)
            (root / "fig").mkdir()
            (root / "fig" / "x.png").write_bytes(b"x")
            (root / "fig" / "y.jpg").write_bytes(b"x")
            self.assertEqual(len(check_figures._collect_pngs(root, "*.jpg")), 1)


class CliTests(unittest.TestCase):
    def test_empty_directory_exit_2(self) -> None:
        with support.temp_dir() as tmp:
            result = support.run_script(SCRIPT, tmp, "--json")
        self.assertEqual(result.returncode, 2)
        payload = json.loads(support.decode(result.stdout))
        self.assertEqual(payload["status"], "error")
        self.assertIn("未找到", payload["reason"])

    def test_missing_directory_exit_2(self) -> None:
        result = support.run_script(SCRIPT, "不存在的目录", "--json")
        self.assertEqual(result.returncode, 2)

    @unittest.skipUnless(PIL_AVAILABLE, "需要 Pillow 生成测试 PNG")
    def test_default_does_not_write_report(self) -> None:
        with support.temp_dir() as tmp:
            root = Path(tmp) / "求解"
            (root / "图表").mkdir(parents=True)
            image = Image.new("RGB", (800, 600), (255, 255, 255))
            image.save(root / "图表" / "fig1.png", dpi=(300, 300))
            result = support.run_script(SCRIPT, str(root), "--json")
            payload = json.loads(support.decode(result.stdout))
            report_exists = (root / "图表质量报告.md").exists()
        self.assertIn(result.returncode, (0, 1))
        self.assertEqual(payload["status"], "ok")
        self.assertFalse(report_exists, "默认不得向用户目录写报告")

    @unittest.skipUnless(PIL_AVAILABLE, "需要 Pillow 生成测试 PNG")
    def test_report_written_only_when_requested(self) -> None:
        with support.temp_dir() as tmp:
            root = Path(tmp) / "求解"
            (root / "图表").mkdir(parents=True)
            Image.new("RGB", (800, 600), (250, 250, 250)).save(root / "图表" / "fig1.png", dpi=(300, 300))
            report = Path(tmp) / "出" / "报告.md"
            result = support.run_script(SCRIPT, str(root), "--report", str(report), "--json")
            self.assertTrue(report.is_file(), "显式 --report 时必须写报告")
        self.assertIn(result.returncode, (0, 1))

    def test_missing_dependency_exit_3(self) -> None:
        """缺 Pillow/numpy → 退出码 3、status=skipped（跳过不是通过）。

        用 ``PYTHONPATH`` 放一个一导入就抛 ImportError 的 PIL / numpy 桩来稳定复现"缺依赖"：
        旧写法只在恰好没装 Pillow 的机器上才真正断言，装了 Pillow 的 CI 上永远是 skipped。
        """
        with support.temp_dir() as tmp:
            root = Path(tmp)
            stubs = root / "stubs"
            stubs.mkdir()
            for module in ("PIL", "numpy"):
                (stubs / f"{module}.py").write_text(
                    'raise ImportError("simulated missing dependency (test stub)")\n', encoding="utf-8"
                )
            (root / "a.png").write_bytes(b"x")
            result = support.run_script(SCRIPT, tmp, "--json", env={"PYTHONPATH": str(stubs)})
        self.assertEqual(result.returncode, 3, support.decode(result.stderr))
        payload = json.loads(support.decode(result.stdout))
        self.assertEqual(payload["status"], "skipped")
        self.assertIn("缺少 Pillow/numpy", json.dumps(payload, ensure_ascii=False), "必须说明跳过原因")


if __name__ == "__main__":
    unittest.main()
