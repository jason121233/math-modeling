#!/usr/bin/env python3
"""G3 引用闸门 CLI。

用法::

    python scripts/check_citations.py 2026A --root .
    python scripts/check_citations.py 2026A --root . --submission-date 2025-09-30
    python scripts/check_citations.py 2026A --root . --json

退出码：0 通过 / 1 不通过 / 2 输入或工作区错误 / 3 有访问日期但缺提交日期（未能验证）。
"""

from __future__ import annotations

import sys
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from review_loop.citations import main  # noqa: E402

if __name__ == "__main__":
    main()
