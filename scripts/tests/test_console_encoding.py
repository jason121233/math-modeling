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
        env = dict(os.environ, PYTHONIOENCODING="cp1252", PYTHONUTF8="0")
        proc = subprocess.run(
            [sys.executable, str(support.SCRIPTS_DIR / "bench_apmcm.py"), "--self-test"],
            capture_output=True,
            text=True,
            env=env,
            timeout=180,
        )
        self.assertEqual(proc.returncode, 0, (proc.stdout + proc.stderr)[-800:])


if __name__ == "__main__":
    unittest.main()
