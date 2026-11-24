# -*- coding: utf-8 -*-
"""tex 合并脚本：将拆分的 tex 子文件合并为一个完整的单文件。

用法::

    python merge_tex.py 论文.tex 论文_完整版.tex
    python merge_tex.py 论文.tex --json

v0.7.0 修复:
- 行首 ``\\input{}`` 允许前导空白；**被 ``%`` 注释掉的 ``\\input`` 也会展开**
  （合并"完整版"时需要包含被注释的章节），可用 ``--keep-commented`` 保留注释；
- 循环检测改用"当前路径栈"（祖先链），不再用一个全局 ``seen`` 集合：
  兄弟节点各自引用同一个文件是合法的，不再被误跳过；
- 缩进只在 ``\\input`` 所在行的行首叠加一次，后续行不再重复加缩进行。

退出码: 0 成功 / 2 输入错误（源文件不存在、读取失败）。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

try:  # 控制台编码兜底：cp936 下也不因中文/符号崩溃
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except (AttributeError, ValueError):  # pragma: no cover - 老 Python/特殊流
    pass

EXIT_OK = 0
EXIT_INPUT = 2
MAX_DEPTH = 10

# 行首（允许前导空白、允许 % 注释）的 \input{...}；\input {x} 也兼容
INPUT_PATTERN = re.compile(
    r"^(?P<indent>[ \t]*)(?P<comment>%[ \t]*)?\\input\s*\{(?P<target>[^}]+)\}",
    re.MULTILINE,
)
# 统计"仍未展开"的 input 时排除注释行
REMAINING_PATTERN = re.compile(r"^[ \t]*(?!%)[^\n]*?\\input\s*\{", re.MULTILINE)


def _read_text(path: str) -> str:
    """读取 tex 源文件，统一为 LF。"""
    with open(path, "r", encoding="utf-8", errors="replace") as handle:
        return handle.read().replace("\r\n", "\n").replace("\r", "\n")


def _normalize_target(target: str) -> str:
    """补全 .tex 后缀（大小写不敏感）。"""
    target = target.strip()
    if not target.lower().endswith(".tex"):
        target += ".tex"
    return target


def merge_tex(
    filepath: str,
    base_dir: str | None = None,
    stack: list[str] | None = None,
    keep_commented: bool = False,
) -> str:
    """递归展开 ``\\input{}`` 为实际文件内容。

    ``stack`` 是当前递归路径（祖先链），仅用于循环检测；不同分支引用同一文件
    不会被跳过。
    """
    if stack is None:
        stack = []
    if base_dir is None:
        base_dir = os.path.dirname(os.path.abspath(filepath))

    filepath_abs = os.path.normpath(
        os.path.join(base_dir, filepath) if not os.path.isabs(filepath) else filepath
    )
    display = os.path.basename(filepath_abs)

    if filepath_abs in stack:
        return f"% [跳过循环引用: {display}]\n"
    if len(stack) > MAX_DEPTH:
        return f"% [跳过: 递归过深 {display}]\n"
    if not os.path.isfile(filepath_abs):
        return f"% [未找到: {filepath}]\n"

    content = _read_text(filepath_abs)
    current_stack = stack + [filepath_abs]
    inner_base = os.path.dirname(filepath_abs)

    def replacer(match: re.Match) -> str:
        indent = match.group("indent") or ""
        is_commented = bool(match.group("comment"))
        if is_commented and keep_commented:
            return match.group(0)
        target = _normalize_target(match.group("target"))
        if is_commented and not os.path.isfile(os.path.normpath(os.path.join(inner_base, target))):
            # 注释掉的引用且文件不存在：保留原注释行，不制造"未找到"噪声
            return match.group(0)
        merged = merge_tex(target, inner_base, current_stack, keep_commented)
        lines = merged.splitlines(True)
        if not lines:
            return ""
        # 行首缩进只叠加一次：只有被替换的第一行继承 \input 行的缩进
        return indent + lines[0] + "".join(lines[1:])

    return INPUT_PATTERN.sub(replacer, content)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="把拆分 tex 合并为单文件（递归展开 \\input）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "示例:\n"
            "  python merge_tex.py 论文.tex 论文_完整版.tex\n"
            "  python merge_tex.py 论文.tex --keep-commented\n"
            "退出码: 0 成功 / 2 输入错误。"
        ),
    )
    parser.add_argument("source", nargs="?", default="论文.tex", help="主 tex 文件（默认 论文.tex）")
    parser.add_argument("output", nargs="?", default="论文_完整版.tex", help="输出文件（默认 论文_完整版.tex）")
    parser.add_argument(
        "--keep-commented",
        action="store_true",
        help="保留 %% 注释掉的 \\input（默认展开，便于生成完整版）",
    )
    parser.add_argument("--json", action="store_true", help="输出机器可读 JSON")
    parser.epilog = ((parser.epilog or "") + "\n" +
                     "统一退出码: 0 通过 / 1 不通过 / 2 输入或环境错误 / 3 跳过（缺依赖，仅部分脚本使用）").strip()
    return parser


def main() -> None:
    args = _build_parser().parse_args()

    if not os.path.isfile(args.source):
        payload = {"status": "error", "reason": f"源文件不存在: {args.source}"}
        print(json.dumps(payload, ensure_ascii=False, indent=2) if args.json else f"[FAIL] {payload['reason']}")
        sys.exit(EXIT_INPUT)

    merged = merge_tex(args.source, keep_commented=args.keep_commented)
    output_dir = os.path.dirname(os.path.abspath(args.output))
    try:
        os.makedirs(output_dir, exist_ok=True)
        with open(args.output, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(merged)
    except OSError as error:
        payload = {"status": "error", "reason": f"写入失败: {error}"}
        print(json.dumps(payload, ensure_ascii=False, indent=2) if args.json else f"[FAIL] {payload['reason']}")
        sys.exit(EXIT_INPUT)

    lines = merged.count("\n")
    inputs_remaining = len(REMAINING_PATTERN.findall(merged))
    payload = {
        "status": "ok",
        "output": args.output,
        "lines": lines,
        "remaining_inputs": inputs_remaining,
        "keep_commented": args.keep_commented,
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"已合并: {args.output} ({lines}行, 剩余未展开input: {inputs_remaining})")
    sys.exit(EXIT_OK)


if __name__ == "__main__":
    main()
