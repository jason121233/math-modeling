#!/usr/bin/env python3
"""G1 数字闸门 CLI：全文数字回溯 numbers.json / 冻结数字.json。

用法::

    python scripts/check_numbers.py 2026A --root .
    python scripts/check_numbers.py 2026A --root . --json

退出码：0 通过 / 1 不通过 / 2 输入或工作区错误。
"""

from __future__ import annotations

import sys
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from review_loop.number_trace import main  # noqa: E402

if __name__ == "__main__":
    main()
