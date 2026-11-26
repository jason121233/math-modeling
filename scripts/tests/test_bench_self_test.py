# -*- coding: utf-8 -*-
"""bench 自检的环境假设：缺 Pillow/numpy 时按"本机上限"断言，而不是假红。

旧自检硬性要求合规 fixture 门禁满分 20。缺 Pillow 的机器上 ``check_figures``
与 ``verify_all`` 的 figures 只能记 SKIP=0，自检于是必然失败——把"没装依赖"
误报成"合规样例被门禁误扣"（真实案例：Windows 开发机自检 93.0 而非 100.0）。
这里用 ``PYTHONPATH`` 桩稳定复现缺 Pillow 的环境：断言自检仍能跑通，且输出里
明确列出未验证项，避免"降级"变成"静默通过"。
"""

from __future__ import annotations

import os
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

SCRIPT = support.SCRIPTS_DIR / "bench_apmcm.py"


class SelfTestDependencyTests(unittest.TestCase):
    """自检必须报告"本机验证到哪一步"，而不是假装依赖齐全。"""

    def test_self_test_passes_without_pillow(self) -> None:
        with support.temp_dir() as stub_dir:
            # 同名桩模块：import PIL 直接抛 ImportError，与"未安装"等价且确定性
            (Path(stub_dir) / "PIL.py").write_text(
                "raise ImportError('stub: Pillow 未安装')\n", encoding="utf-8"
            )
            env = dict(os.environ)
            env["PYTHONPATH"] = str(stub_dir)
            env["ULTRAMATH_FAST_SELFTEST"] = "1"
            proc = subprocess.run(
                [sys.executable, str(SCRIPT), "--self-test"],
                capture_output=True,
                env=env,
                timeout=900,
            )
            output = (proc.stdout or b"").decode("utf-8", errors="replace")
            error = (proc.stderr or b"").decode("utf-8", errors="replace")
        self.assertEqual(proc.returncode, 0, (output + error)[-1200:])
        self.assertIn("[PASS]", output)
        # 降级不等于静默：未验证项与上限必须出现在输出里
        self.assertIn("缺 Pillow/numpy", output)
        self.assertIn("上限", output)


if __name__ == "__main__":
    unittest.main()
