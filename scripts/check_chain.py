#!/usr/bin/env python3
"""跨表链式校验 CLI。"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from review_loop.chain import check_chain  # noqa: E402
from review_loop.common import EXIT_FAIL, EXIT_INPUT, EXIT_OK, print_json, setup_stdio  # noqa: E402

setup_stdio()


def main() -> int:
    parser = argparse.ArgumentParser(description="Q1–Q4 跨表链式校验")
    parser.add_argument("workspace", type=Path, help="赛题目录，如 2026C")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    workspace = args.workspace.resolve()
    if not workspace.is_dir():
        result = {"id": "chain", "status": "ERROR", "detail": f"目录不存在: {workspace}"}
        print_json(result) if args.json else print(result["detail"])
        return EXIT_INPUT
    result = check_chain(workspace)
    if args.json:
        print_json(result)
    else:
        print(f"{result['status']}: {result['detail']}")
    return EXIT_OK if result["status"] in {"PASS", "SKIP"} else EXIT_FAIL


if __name__ == "__main__":
    raise SystemExit(main())
