# -*- coding: utf-8 -*-
"""评测器（bench_apmcm）里纯函数级的回归：固定随机种子识别。

种子规则曾是静默失效的：正则只认 ``seed`` 后面紧跟 ``=``/``:``，于是
``np.random.seed(42)``（工程师预设强制的写法）、``np.random.default_rng(42)``
（SKILL.md 与论文模板附录的写法）、``torch.manual_seed(42)`` 全部不得分。
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

sys.path.insert(0, str(support.SCRIPTS_DIR))
import bench_apmcm  # noqa: E402


class SeedPatternTests(unittest.TestCase):
    def test_function_call_forms_count(self) -> None:
        for line in (
            "np.random.seed(42)",
            "import numpy as np; np.random.seed(42)",
            "numpy.random.seed(42)",
            "random.seed(42)",
            "rng = np.random.default_rng(42)",
            "rng = numpy.random.default_rng( 42 )",
            "torch.manual_seed(42)",
            "torch.cuda.manual_seed_all(42)",
            "tf.random.set_seed(42)",
            "np.random.RandomState(42)",
        ):
            with self.subTest(line=line):
                self.assertTrue(bench_apmcm.line_has_seed(line), "应识别为固定种子")

    def test_keyword_forms_count(self) -> None:
        for line in (
            "def mc(sim, n=20_000, seed=42):",
            "est = RandomForestRegressor(random_state=42)",
            "SEED = 42",
            "pos = nx.spring_layout(G, seed=42)",
            "random_seed: 42",
        ):
            with self.subTest(line=line):
                self.assertTrue(bench_apmcm.line_has_seed(line), "应识别为固定种子")

    def test_other_values_do_not_count(self) -> None:
        for line in (
            "np.random.seed(7)",
            "torch.manual_seed(2024)",
            "seed = 421",
            "rng = np.random.default_rng()",
            "random_state=None",
        ):
            with self.subTest(line=line):
                self.assertFalse(bench_apmcm.line_has_seed(line), "不是 42 的种子不能得分")

    def test_commented_out_seed_does_not_count(self) -> None:
        # 被注释掉的种子没有生效；旧实现在这种代码上会给分。
        self.assertFalse(bench_apmcm.line_has_seed("# np.random.seed(42)"))
        self.assertFalse(bench_apmcm.line_has_seed("x = compute()  # seed=42"))
        self.assertTrue(bench_apmcm.line_has_seed("np.random.seed(42)  # 固定种子"))

    def test_lookalike_identifiers_do_not_count(self) -> None:
        # 挡住 ``myseed=42``、``n_seeds=42`` 这种只是"长得像"的标识符：
        # 关键字形式前面必须是行首或非单词字符，且名字要在白名单里。
        self.assertFalse(bench_apmcm.line_has_seed("n_seeds = 42"))
        self.assertFalse(bench_apmcm.line_has_seed("myseed = 42"))


if __name__ == "__main__":
    unittest.main()
