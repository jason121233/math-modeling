#!/usr/bin/env python3
"""知识来源门 CLI 包装：python scripts/check_knowledge_source.py 2026C --root ."""

from __future__ import annotations

import sys
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from review_loop.knowledge_source import main  # noqa: E402

if __name__ == "__main__":
    main()
