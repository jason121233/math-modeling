# -*- coding: utf-8 -*-
"""控制台编码回归：Windows 默认单字节代码页，脚本必须自带 UTF-8 兜底。

英文 Windows 的 ``sys.stdout`` 是 cp1252，任何中文/emoji 输出都会抛
``UnicodeEncodeError``。Linux 上默认 UTF-8，这类问题只有 CI 的 Windows
作业才会暴露，所以用 ``PYTHONIOENCODING=cp1252`` 在本地复现同一场景。
"""

from __future__ import annotations

import os
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402


class ConsoleEncodingTests(unittest.TestCase):
    """打印中文的入口脚本必须能在 cp1252 控制台下跑完。"""

    def test_bench_self_test_survives_single_byte_console(self) -> None:
        env = dict(os.environ, PYTHONIOENCODING="cp1252", PYTHONUTF8="0", ULTRAMATH_FAST_SELFTEST="1")
        # 不要用 text=True：Windows 上它会按 cp1252 解子进程输出，UTF-8 字节会直接
        # 抛 UnicodeDecodeError，把"脚本崩了"和"测试读崩了"混在一起。
        proc = subprocess.run(
            [sys.executable, str(support.SCRIPTS_DIR / "bench_apmcm.py"), "--self-test"],
            capture_output=True,
            env=env,
            timeout=300,
        )
        output = (proc.stdout or b"").decode("utf-8", errors="replace")
        error = (proc.stderr or b"").decode("utf-8", errors="replace")
        self.assertEqual(proc.returncode, 0, (output + error)[-800:])


if __name__ == "__main__":
    unittest.main()
