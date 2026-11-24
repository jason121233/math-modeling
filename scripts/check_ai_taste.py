#!/usr/bin/env python3
"""去 AI 味检测 — 输出 AI 味指数（0-100，越低越好）与质量分（100-指数）。

用法::

    python scripts/check_ai_taste.py 论文/论文.tex
    python scripts/check_ai_taste.py --dir 论文/
    python scripts/check_ai_taste.py 论文/论文.tex --threshold 80 --json

v0.7.0 修复:
- 顶部强制 UTF-8 输出（cp936 控制台不再因 ✅/🔴 抛 UnicodeEncodeError），
  控制台标记改为纯 ASCII 的 [PASS]/[WARN]/[FAIL]；
- ``--threshold`` 真正生效：达标线是**质量分**（=100-AI味指数）下限，
  默认从 values/thresholds.json 的 ``aiTaste.minAvgScore`` 读取（缺省 80）；
- 文件不存在/空文件 → 退出码 2 并说明；新增 ``--json`` 机器可读输出。

退出码: 0 通过 / 1 不通过 / 2 输入或环境错误 / 3 跳过（本脚本不需要第三方依赖）。
"""

from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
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


# ── 检测规则 ────────────────────────────────────────────────

# AI 高频词（直接扣分）
AI_PHRASES = [
    "值得注意的是",
    "综上所述",
    "在当今社会",
    "随着科技的发展",
    "随着社会的进步",
    "具有重要意义",
    "发挥着重要作用",
    "取得了显著成效",
    "提供了有力支撑",
    "具有广阔的应用前景",
    "为了解决这一问题",
    "本文提出了一种新的",
    "通过以上分析可以看出",
    "总而言之",
    "由此可见",
    "不难发现",
    "显而易见",
    "众所周知",
]

# 模板化连接词（单字连接词只在"首先/其次/最后"三件套同时出现时才计分）
TEMPLATE_PHRASES = [
    "本文首先",
    "针对问题一",
    "针对问题二",
    "针对问题三",
    "针对问题四",
    "针对问题五",
]

# 问题罗列模式
PROBLEM_LIST_PATTERN = re.compile(r"针对问题[一二三四五六七八九十\d]")

# ── LaTeX 感知的正文抽取 ────────────────────────────────────
# v0.7.0 修复：旧版直接在 .tex 源码上做"句首 5 字符"统计，`\begin{`/`\input`/
# `\memb...` 这类命令片段被当成重复句式，任何结构完整的论文都会拿 0 质量分。
# 现在先剥掉注释、数学环境、verbatim/代码、命令名与花括号，只在**中文正文**上
# 做句式与段落统计。

_MATH_ENV_RE = re.compile(
    r"\\begin\{(equation|align|gather|eqnarray|multline|alignat)\*?\}.*?\\end\{\1\*?\}",
    re.S,
)
_VERBATIM_ENV_RE = re.compile(r"\\begin\{(verbatim|lstlisting|minted|comment)\}.*?\\end\{\1\}", re.S)
_DISPLAY_MATH_RE = re.compile(r"\\\[.*?\\\]", re.S)
_INLINE_MATH_RE = re.compile(r"\$[^$\n]*\$")
_COMMENT_RE = re.compile(r"(?<!\\)%.*$", re.M)
_COMMAND_WITH_ARGS_RE = re.compile(r"\\(?:[A-Za-z@]+|.)\*?(?:\[[^\]]*\])?(?:\{[^{}]*\})?")
_BRACES_RE = re.compile(r"[{}]")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def extract_prose(text: str) -> str:
    """把 .tex 源码压成中文正文：去注释/数学/代码/命令名，只留可读句子。"""
    stripped = _COMMENT_RE.sub(" ", text)
    stripped = _VERBATIM_ENV_RE.sub(" ", stripped)
    stripped = _MATH_ENV_RE.sub(" ", stripped)
    stripped = _DISPLAY_MATH_RE.sub(" ", stripped)
    stripped = _INLINE_MATH_RE.sub(" ", stripped)
    stripped = _COMMAND_WITH_ARGS_RE.sub(" ", stripped)
    stripped = _BRACES_RE.sub(" ", stripped)
    lines = []
    for line in stripped.splitlines():
        line = line.strip()
        # 中文正文行：中文占比足够，排除表格/路径/参数等碎片行
        if len(_CJK_RE.findall(line)) >= 6:
            lines.append(line)
    return "\n".join(lines)


def prose_sentences(prose: str) -> list[str]:
    """切句（中文标点 + 换行），只保留含 ≥10 个汉字的句子。"""
    out = []
    for part in re.split(r"[。！？；!?;\n]", prose):
        part = part.strip()
        if len(_CJK_RE.findall(part)) >= 10:
            out.append(part)
    return out



# ── 检测函数 ────────────────────────────────────────────────

def _prose_of(text: str, prose: str | None) -> str:
    return prose if prose is not None else extract_prose(text)


def check_ai_phrases(text: str, prose: str | None = None) -> dict:
    """检测AI高频词（只统计正文，注释/数学环境里的词不计）"""
    target = _prose_of(text, prose)
    found = []
    for phrase in AI_PHRASES:
        count = target.count(phrase)
        if count > 0:
            found.append({"phrase": phrase, "count": count})
    total = sum(f["count"] for f in found)
    return {
        "name": "AI高频词",
        "found": found,
        "total": total,
        "score": min(60, total * 4),  # 每次出现扣4分，单类最多扣60
    }


def check_template_phrases(text: str, prose: str | None = None) -> dict:
    """检测模板化连接词；"首先/其次/最后"三件套同时出现才额外计分。"""
    target = _prose_of(text, prose)
    found = []
    for phrase in TEMPLATE_PHRASES:
        count = target.count(phrase)
        if count > 0:
            found.append({"phrase": phrase, "count": count})
    total = sum(f["count"] for f in found)
    triad = all(word in target for word in ("首先", "其次", "最后"))
    if triad:
        found.append({"phrase": "首先/其次/最后 三件套", "count": 1})
        total += 1
    return {
        "name": "模板化连接词",
        "found": found,
        "total": total,
        "score": min(30, total * 3),
    }


def check_problem_list(text: str, prose: str | None = None) -> dict:
    """检测问题罗列模式：正常论文用 3-5 次是结构需要，超过 6 次才判模板化。"""
    target = _prose_of(text, prose)
    matches = PROBLEM_LIST_PATTERN.findall(target)
    excess = max(0, len(matches) - 6)
    return {
        "name": "问题罗列",
        "found": [{"phrase": m, "count": 1} for m in matches[:5]],
        "total": len(matches),
        "score": min(25, excess * 5),
    }


def check_sentence_repetition(text: str, prose: str | None = None) -> dict:
    """检测句式重复度（只在中文正文上统计，命令/数学不计入）。"""
    sentences = prose_sentences(_prose_of(text, prose))
    if len(sentences) < 5:
        return {"name": "句式重复", "found": [], "total": 0, "score": 0}

    starts = Counter(s[:6] for s in sentences)
    repeated = {k: v for k, v in starts.items() if v >= 3}
    duplicates = {s: c for s, c in Counter(sentences).items() if c >= 2}

    found = [{"phrase": k, "count": v} for k, v in repeated.items()]
    found += [{"phrase": s[:24], "count": c} for s, c in duplicates.items()]
    penalty = sum(v - 2 for v in repeated.values()) * 3
    penalty += sum(c - 1 for c in duplicates.values()) * 6
    return {
        "name": "句式重复",
        "found": found,
        "total": len(found),
        "score": min(50, penalty),
    }


def check_paragraph_length(text: str, prose: str | None = None) -> dict:
    """检测段落长度分布（AI 生成的段落长度往往高度一致）。"""
    target = _prose_of(text, prose)
    paragraphs = [p.strip() for p in target.split("\n") if len(_CJK_RE.findall(p)) >= 30]
    if len(paragraphs) < 3:
        return {"name": "段落长度", "found": [], "total": 0, "score": 0}

    lengths = [len(p) for p in paragraphs]
    avg = sum(lengths) / len(lengths)
    std = (sum((length - avg) ** 2 for length in lengths) / len(lengths)) ** 0.5

    if std < 40:
        return {
            "name": "段落长度",
            "found": [{"phrase": f"段落长度标准差={std:.0f}（过小）", "count": 1}],
            "total": 1,
            "score": 20,
        }

    return {"name": "段落长度", "found": [], "total": 0, "score": 0}


# ── 主流程 ──────────────────────────────────────────────────

def _grade_of(index: int) -> str:
    """按 AI 味指数给出 ASCII 安全的分级标记（cp936 控制台可打印）。"""
    if index < 20:
        return "[PASS] 优秀"
    if index < 50:
        return "[WARN] 一般"
    return "[FAIL] 较差"


def analyze_file(filepath: str | Path) -> dict:
    """分析单个文件，返回指数（越低越好）与质量分（越高越好）。"""
    text = read_text(filepath)
    prose = extract_prose(text)
    checks = [
        check_ai_phrases(text, prose),
        check_template_phrases(text, prose),
        check_problem_list(text, prose),
        check_sentence_repetition(text, prose),
        check_paragraph_length(text, prose),
    ]
    total_score = min(100, sum(check["score"] for check in checks))
    total_issues = sum(check["total"] for check in checks)
    return {
        "file": str(filepath),
        "total_score": total_score,
        "quality_score": 100 - total_score,
        "total_issues": total_issues,
        "checks": check_issues(checks),
        "grade": _grade_of(total_score),
    }


def check_issues(checks: list[dict]) -> list[dict]:
    """只保留有命中的检查项，压缩 JSON 体积。"""
    return [
        {
            "name": check["name"],
            "score": check["score"],
            "total": check["total"],
            "found": check["found"][:5],
        }
        for check in checks
        if check["total"] > 0
    ]


def print_report(result: dict, threshold: float) -> None:
    """打印人类可读报告（纯 ASCII 状态标记 + 中文正文，UTF-8 输出）。"""
    print(f"\n{'=' * 60}")
    print(f"AI味检测报告：{Path(result['file']).name}")
    print(f"{'=' * 60}")
    print(f"AI味指数：{result['total_score']}/100 — {result['grade']}")
    print(f"质量分：{result['quality_score']}/100（达标线 {threshold:g}）")
    print(f"问题总数：{result['total_issues']}")
    print()
    for check in result["checks"]:
        print(f"  {check['name']}（扣{check['score']}分）：")
        for item in check["found"]:
            print(f"    - \"{item['phrase']}\" × {item['count']}")
        if check["total"] > len(check["found"]):
            print(f"    ... 还有 {check['total'] - len(check['found'])} 个")
    if not result["checks"]:
        print("  未发现 AI 写作痕迹")
    print()


def _collect_targets(args: argparse.Namespace) -> tuple[list[Path], str | None]:
    """收集待检测 .tex 文件；返回 (文件列表, 错误说明)。"""
    if args.dir:
        directory = Path(args.dir)
        if not directory.is_dir():
            return [], f"目录不存在: {directory}"
        files = sorted(path for path in directory.rglob("*.tex") if path.is_file())
        if not files:
            return [], f"目录下没有 .tex 文件: {directory}"
        return files, None
    if args.file:
        return [Path(args.file)], None
    return [], "必须提供 .tex 文件或 --dir 目录"


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="去AI味检测工具（输出 AI 味指数与质量分）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "阈值: --threshold 为达标所需的最低质量分（质量分=100-AI味指数），\n"
            "默认读 values/thresholds.json 的 aiTaste.minAvgScore（缺省 80）。\n"
            "退出码: 0 通过 / 1 不通过 / 2 输入或环境错误 / 3 跳过（缺依赖）。"
        ),
    )
    parser.add_argument("file", nargs="?", help="单个 .tex 文件")
    parser.add_argument("--dir", help="目录下所有 .tex 文件（递归）")
    parser.add_argument("--threshold", type=float, default=None, help="达标质量分（默认读 thresholds.json）")
    parser.add_argument("--thresholds", default=None, help="thresholds.json 路径(默认按约定查找)")
    parser.add_argument("--json", action="store_true", help="输出机器可读 JSON")
    return parser


def main() -> None:
    """CLI 入口。"""
    args = _build_parser().parse_args()
    files, error = _collect_targets(args)
    if error:
        payload = {"status": "error", "reason": error}
        if args.json:
            print_json(payload)
        else:
            print(f"[FAIL] {error}")
        sys.exit(EXIT_INPUT)

    # 文件不存在 / 空文件都属输入错误（旧版静默 exit 0）
    problems: list[str] = []
    for path in files:
        if not path.is_file():
            problems.append(f"文件不存在: {path}")
        elif not read_text(path).strip():
            problems.append(f"空文件: {path}")
    if problems:
        payload = {"status": "error", "reason": "; ".join(problems)}
        if args.json:
            print_json(payload)
        else:
            for problem in problems:
                print(f"[FAIL] {problem}")
        sys.exit(EXIT_INPUT)

    threshold = args.threshold
    if threshold is None:
        threshold = float(get_threshold(load_thresholds(args.thresholds), "aiTaste", "minAvgScore", 80))

    results = [analyze_file(path) for path in files]
    avg_index = round(sum(item["total_score"] for item in results) / len(results), 1)
    avg_quality = round(100 - avg_index, 1)
    passed = avg_quality >= threshold

    if args.json:
        print_json(
            {
                "status": "ok",
                "files": [
                    {
                        "file": item["file"],
                        "index": item["total_score"],
                        "quality": item["quality_score"],
                        "grade": item["grade"],
                        "issues": item["checks"],
                    }
                    for item in results
                ],
                "avg_index": avg_index,
                "avg_quality": avg_quality,
                "threshold": threshold,
                "passed": passed,
            }
        )
    else:
        for result in results:
            print_report(result, threshold)
        print(f"平均 AI 味指数：{avg_index}/100；平均质量分：{avg_quality}/100（达标线 {threshold:g}）")
        print("[PASS] 通过" if passed else "[FAIL] 不通过：AI 味偏重")
    sys.exit(EXIT_OK if passed else EXIT_FAIL)


if __name__ == "__main__":
    main()
