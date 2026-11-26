#!/usr/bin/env python3
"""LaTeX 编译日志硬错误门禁。

用法::

    python scripts/check_latex_log.py 论文.log [--expect 0] [--json]

统计三类信号:
1. ``errors``：以 ``!`` 开头的错误行（LaTeX 硬错误的真实标志，而不是 grep "Error"）；
2. ``undefined_references``：``LaTeX Warning: Reference ... undefined``（含跨行折行）；
3. ``missing_characters``：``Missing character``（字体缺字）。

``--expect N`` 是错误行数的**上限**：``errors <= N`` 才通过（默认取
values/thresholds.json 的 ``compile.maxErrorLines``，即 0），超过则退出码 1。
**未定义引用 ``undefined_references`` 与 ``missing_characters`` 必须为 0**；
``--expect`` 不能把它们放宽，否则含“Reference undefined / Missing character”
的日志会假绿。

退出码: 0 通过 / 1 不通过（错误行数 > expect，或存在未定义引用/缺字）/ 2 输入或环境错误。
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import datetime
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parent.parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from review_loop.common import (  # noqa: E402
    EXIT_FAIL,
    EXIT_INPUT,
    EXIT_OK,
    get_threshold,
    load_thresholds,
    print_json,
    read_text,
    setup_stdio,
)

setup_stdio()

_ERROR_LINE = re.compile(r"(?m)^\s*!")
_UNDEFINED_REFERENCE = "LaTeX Warning: Reference"
_UNDEFINED_REFERENCE_SUMMARY_RE = re.compile(r"There were undefined references", re.I)
_UNDEFINED_CITATION_RE = re.compile(r"(?i)LaTeX Warning:\s*Citation.*undefined|Citation.*undefined")
_UNDEFINED_CITATION_SUMMARY_RE = re.compile(r"There were undefined citations", re.I)
_MISSING_CHARACTER = "Missing character"
_ANY_WARNING = re.compile(r"(?m)^LaTeX Warning:")
_OVERFULL = re.compile(r"(?m)^Overfull \\hbox")


def count_undefined_references(lines: list[str]) -> int:
    """统计未定义引用警告数（日志会在 79 列折行，这里合并后续两行再判定）。"""
    count = 0
    for index, line in enumerate(lines):
        if _UNDEFINED_REFERENCE not in line:
            continue
        joined = " ".join(lines[index : index + 3])
        if "undefined" in joined:
            count += 1
    return count


def count_undefined_citations(text: str) -> int:
    """统计未定义 citation 明细行与汇总行。"""
    return len(_UNDEFINED_CITATION_RE.findall(text)) + len(
        _UNDEFINED_CITATION_SUMMARY_RE.findall(text)
    )


def analyze_log(text: str) -> dict[str, Any]:
    """统计日志中的硬错误/未定义引用/未定义 citation/缺字/警告/溢出盒数量，以及是否真的产出 PDF。"""
    lines = text.splitlines()
    summary_refs = len(_UNDEFINED_REFERENCE_SUMMARY_RE.findall(text))
    return {
        "errors": len(_ERROR_LINE.findall(text)),
        "undefined_references": count_undefined_references(lines) + summary_refs,
        "undefined_citations": count_undefined_citations(text),
        "missing_characters": text.count(_MISSING_CHARACTER),
        "warnings": len(_ANY_WARNING.findall(text)),
        "overfull": len(_OVERFULL.findall(text)),
        "has_output_written": bool(re.search(r"(?m)^Output written on .*\((\d+) pages?\)", text)),
        "has_tex_source": bool(re.search(r"\(\./.*?\.tex", text)),
        "pdf_pages": int(match.group(1)) if (match := re.search(r"(?m)^Output written on .*\((\d+) pages?\)", text)) else 0,
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="LaTeX 日志硬错误门禁（统计 ^! 错误行、未定义引用、缺字）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "示例: python scripts/check_latex_log.py 论文/论文.log --expect 0 --json\n"
            "退出码: 0 通过（错误行数 <= --expect）/ 1 不通过（错误行数 > --expect）/ 2 输入或环境错误。"
        ),
    )
    parser.add_argument("log", help="LaTeX 日志文件（通常为 论文.log）")
    parser.add_argument(
        "--expect",
        type=int,
        default=None,
        metavar="N",
        help="允许的错误行数上限 errors <= N（默认取 thresholds compile.maxErrorLines，即 0）",
    )
    parser.add_argument("--thresholds", default=None, help="thresholds.json 路径(默认按约定查找)")
    parser.add_argument("--tex", default=None, help="对应 论文.tex；用于检查日志是否早于源文件（默认取日志同目录 论文.tex）")
    parser.add_argument("--json", action="store_true", help="输出机器可读 JSON")
    return parser


def main() -> None:
    """CLI 入口。"""
    args = _build_parser().parse_args()
    log_path = Path(args.log)
    if not log_path.is_file():
        payload = {"file": str(log_path), "error": "日志文件不存在"}
        if args.json:
            print_json(payload)
        else:
            print(f"[FAIL] 日志文件不存在: {log_path}")
        sys.exit(EXIT_INPUT)

    try:
        text = read_text(log_path)
    except OSError as error:
        payload = {"file": str(log_path), "error": f"无法读取: {error}"}
        if args.json:
            print_json(payload)
        else:
            print(f"[FAIL] 无法读取日志: {error}")
        sys.exit(EXIT_INPUT)

    expected = args.expect
    if expected is None:
        expected = int(get_threshold(load_thresholds(args.thresholds), "compile", "maxErrorLines", 0))
    if expected < 0:
        payload = {"file": str(log_path), "error": f"--expect 不能为负数: {expected}"}
        if args.json:
            print_json(payload)
        else:
            print(f"[FAIL] --expect 不能为负数: {expected}")
        sys.exit(EXIT_INPUT)
    counts = analyze_log(text)
    failure_reasons: list[str] = []
    if not counts["has_output_written"]:
        failure_reasons.append("缺 Output written on … (N pages)")
    if not counts["has_tex_source"]:
        failure_reasons.append("缺 (./论文.tex 编译入口证据")
    tex = Path(args.tex) if args.tex else log_path.with_name("论文.tex")
    if tex.is_file() and log_path.stat().st_mtime + 1.0 < tex.stat().st_mtime:
        failure_reasons.append("日志早于 论文.tex，旧日志冒充")
    if counts["errors"] > expected:
        failure_reasons.append(f"错误行 {counts['errors']} > 上限 {expected}")
    if counts["undefined_references"]:
        failure_reasons.append(f"未定义引用 {counts['undefined_references']} 处")
    if counts["undefined_citations"]:
        failure_reasons.append(f"未定义 citation {counts['undefined_citations']} 处")
    if counts["missing_characters"]:
        failure_reasons.append(f"缺字 {counts['missing_characters']} 处")
    passed = not failure_reasons
    result = {
        "file": str(log_path),
        **counts,
        "max_error_lines": expected,
        "expected_errors": expected,
        "failure_reasons": failure_reasons,
        "passed": passed,
    }

    if args.json:
        print_json(result)
    else:
        print(f"LaTeX 日志: {log_path}")
        print(f"  错误行(^!): {counts['errors']}（上限 {expected}）")
        print(f"  未定义引用: {counts['undefined_references']}")
        print(f"  未定义 citation: {counts['undefined_citations']}")
        print(f"  缺字(Missing character): {counts['missing_characters']}")
        print(f"  其他警告: {counts['warnings']}；Overfull hbox: {counts['overfull']}")
        print("[PASS] 编译日志通过" if passed else "[FAIL] 编译日志未通过")
    sys.exit(EXIT_OK if passed else EXIT_FAIL)


if __name__ == "__main__":
    main()
