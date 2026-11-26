"""确定性阶段门禁 — 供 ultramath workflow 的 runner agent 调用。

v0.7.0 起门禁逻辑**内联**在本文件（不再执行仓库里不存在的
``scripts/run_quality_gates.py``），每道门都返回结构化
``{"gate", "passed", "checks": [{id, status, detail}], ...}`` 并映射退出码。

    python scripts/review_loop/gates.py framework <题号> [--root ROOT]
    python scripts/review_loop/gates.py derivation <题号> [--root ROOT]
    python scripts/review_loop/gates.py coding <题号> [--root ROOT]
    python scripts/review_loop/gates.py verifier <题号> [--root ROOT]
    python scripts/review_loop/gates.py paper <题号> [--root ROOT]

各门判定口径：
- framework：``求解/模型推导/框架设计.md`` 存在且含 核心思想/核心量/递进/命题树；
- derivation：每个 ``问题*_数学推导.md`` 非空（≥200 字符）且含量纲/单位分析；
- coding：每个 ``求解/问题*/`` 都有可编译的 ``.py`` 脚本，且 ``结果/``、``图片/`` 非空；
- verifier：``求解/verifier-report.md`` 非空，且报告里的"分歧率"按 ``thresholds.verify``
  判定——< passBelow PASS；passBelow~failAbove 为 SUSPECT，**必须出现仲裁结论**；
  > failAbove FAIL（回退 Phase 2）。报告里找不到"分歧率: x%"只记 WARN（不阻断）；
- paper：编译产物存在 + ``verify_all`` 十一项里的论文侧全部通过。编译产物缺失（无 TeX）与
  上游产物（``code``/``figures``）允许 N/A；``format``/``placeholder``/``ai_taste``/
  ``numbers``/``consistency`` 缺产物即失败——论文本身没写完不能算过。

退出码: 0 通过 / 1 不通过 / 2 输入或环境错误 / 3 有检查项未能验证（仅 paper 门：缺依赖、规则不适用）。
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Any

# 直接运行本脚本时,scripts/ 不在 sys.path,先引导以便导入 review_loop 包
_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT / "scripts"))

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
from review_loop.verify_all import (  # noqa: E402
    _dir_has_files,
    _pdf_artifact_issues,
    expected_questions,
    _syntax_check,
    exit_code_for,
    resolve_workspace,
    summarize_checks,
    verify_all,
)

setup_stdio()

FRAMEWORK_KEYS = ("核心思想", "核心量", "递进", "命题树")
_CHECK_STATUSES = {"PASS", "FAIL", "SUSPECT", "WARN", "SKIP", "N/A", "ERROR"}
# paper 门允许缺失（N/A）的上游/环境项：无 TeX、求解侧代码与图片由 coding 门禁负责
PAPER_ALLOWED_MISSING = ("compile", "code", "figures")
_MIN_REPORT_CHARS = 100
# 验算报告里的分歧率：只认带分隔符的写法（"分歧率：8.0%" / "- **分歧率**: 0.08"），
# 避免把阈值说明"分歧率 <10% 判 PASS"误读成实测值
_RATE_PATTERNS = (
    re.compile(r"\*\*\s*分歧率\s*\*\*\s*[:：=]\s*([0-9]+(?:\.[0-9]+)?)\s*(%|％)?"),
    re.compile(r"^\s*[-*>\s]*(?:分歧率|不一致率|差异率)\s*[:：=]\s*([0-9]+(?:\.[0-9]+)?)\s*(%|％)?", re.M),
)


_ARBITRATION_RE = re.compile(r"仲裁(?:结论|结果)\s*[:：]\s*(.+)", re.M)
_FORBIDDEN_ARBITRATION_RE = re.compile(r"(?:未仲裁|没有仲裁|无需仲裁|不做仲裁|直接采信)")
_ARBITRATION_POINTER_RE = re.compile(r"(?:[A-Z]{1,4}-\d{1,3}|表\s*\d+|图\s*\d+|§\s*\d+(?:\.\d+)*)")
_ARBITRATION_EVIDENCE_RE = re.compile(r"(?:采信|依据|证据)")


def _check_arbitration(text: str) -> tuple[bool, str]:
    forbidden = _FORBIDDEN_ARBITRATION_RE.search(text)
    if forbidden:
        return False, f"出现禁止表述「{forbidden.group(0)}」"
    match = _ARBITRATION_RE.search(text)
    if match is None:
        return False, "缺「仲裁结论：」或「仲裁结果：」独立结论"
    section = match.group(1).strip()
    if not _ARBITRATION_EVIDENCE_RE.search(section):
        return False, "仲裁结论必须写明采信/依据/证据"
    if not _ARBITRATION_POINTER_RE.search(section):
        return False, "仲裁结论必须指向 finding ID 或表号/图号/节号"
    return True, "仲裁结论结构化并通过"


def _check(check_id: str, status: str, detail: str, **extra: Any) -> dict[str, Any]:
    """构造一条结构化检查结果。"""
    if status not in _CHECK_STATUSES:
        raise ValueError(f"非法检查状态: {status}")
    payload: dict[str, Any] = {"id": check_id, "status": status, "detail": detail}
    payload.update(extra)
    return payload


def _finish(gate: str, checks: list[dict[str, Any]], **extra: Any) -> dict[str, Any]:
    """汇总门禁结果：无失败且至少一项 PASS 才通过。"""
    failed = [item["id"] for item in checks if item["status"] in {"FAIL", "ERROR"}]
    skipped = [item["id"] for item in checks if item["status"] in {"N/A", "SKIP"}]
    passed = not failed and any(item["status"] == "PASS" for item in checks)
    payload: dict[str, Any] = {
        "gate": gate,
        "passed": passed,
        "checks": checks,
        "failed": failed,
        "skipped": skipped,
        "detail": "; ".join(f"{item['id']}={item['status']}" for item in checks),
    }
    payload.update(extra)
    return payload


_FRAMEWORK_SECTION_RE = re.compile(r"^\s*#{1,6}\s*([^\n]+)$", re.M)


def _section_map(text: str) -> dict[str, str]:
    """按 Markdown 标题切段，键为归一化标题。"""
    matches = list(_FRAMEWORK_SECTION_RE.finditer(text))
    sections: dict[str, str] = {}
    for index, match in enumerate(matches):
        title = re.sub(r"\s+", "", match.group(1)).lower()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        sections[title] = text[match.end():end].strip()
    return sections


def _section_for(sections: dict[str, str], key: str) -> str:
    """先精确命中标题，再选“最短的包含 key 的标题”，避免文档大标题吞掉子节。"""
    normalized = re.sub(r"\s+", "", key).lower()
    if normalized in sections:
        return sections[normalized]
    matches = [(title, body) for title, body in sections.items() if normalized in title]
    if not matches:
        return ""
    return min(matches, key=lambda item: len(item[0]))[1]


def _framework_checks(text: str) -> list[str]:
    issues: list[str] = []
    if "暂无" in text:
        issues.append("内容含“暂无”")
    sections = _section_map(text)
    core = _section_for(sections, "核心思想")
    if len(re.sub(r"\s+", "", core)) < 30:
        issues.append("核心思想不足 30 字或缺失")
    quantity = _section_for(sections, "核心量")
    if not re.search(r"\$[^$]+\$|\\[A-Za-z@]+(?:\s*\{[^{}]*\}|\s*\[[^\]]*\])?", quantity):
        issues.append("核心量缺符号（LaTeX/公式）")
    if not re.search(r"单位\s*[:：]?\s*(?!无)[^\n，。；;]{1,20}", quantity):
        issues.append("核心量缺单位")
    table = _section_for(sections, "递进")
    rows = [line for line in table.splitlines() if line.strip().startswith("|") and "---" not in line]
    data_rows = rows[1:] if rows else []
    if len(data_rows) < 2:
        issues.append("N 问递进表缺失或少于 2 行")
    if data_rows:
        header_cells = [cell.strip() for cell in rows[0].strip("|").split("|")]
        if not all(any(word in cell for cell in header_cells) for word in ("输入", "模型", "输出")):
            issues.append("递进表表头缺 输入/模型/输出 三列")
    for row in data_rows:
        cells = [cell.strip() for cell in row.strip("|").split("|")]
        if len(cells) < 3 or any(not cell for cell in cells):
            issues.append(f"递进表存在空单元格: {row[:60]}")
            break
    tree = _section_for(sections, "命题树")
    tree_lines = [line for line in tree.splitlines() if line.strip()]
    depth = 0
    for line in tree_lines:
        if re.match(r"^\s{2,}(?:[-*+]|[├└│])", line):
            depth += 1
    if depth < 1 or len(tree_lines) < 3:
        issues.append("命题树不足 2 层或节点不足")
    return issues


def gate_framework(workspace: Path) -> dict[str, Any]:
    """框架设计门禁：四项不仅有标题，还要有可检查的实体内容（P1-06）。"""
    path = workspace / "求解/模型推导/框架设计.md"
    if not path.is_file():
        return _finish(
            "framework",
            [_check("framework_file", "FAIL", "框架设计.md 缺失（求解/模型推导/）")],
            missing=list(FRAMEWORK_KEYS),
        )
    text = read_text(path)
    missing = [key for key in FRAMEWORK_KEYS if key not in text]
    issues = _framework_checks(text)
    return _finish(
        "framework",
        [_check("framework_quality", "PASS" if not issues else "FAIL",
                "四项齐全且有实体内容" if not issues else "; ".join(issues), missing=missing)],
        missing=missing,
    )


def gate_derivation(workspace: Path) -> dict[str, Any]:
    """推导门禁:每问推导文件存在、非空、含量纲/单位分析（内联,无外部脚本）。"""
    derive_dir = workspace / "求解/模型推导"
    files: list[Path] = []
    if derive_dir.is_dir():
        for pattern in ("问题*_数学推导.md", "Q*_数学推导.md", "*_derivation.md"):
            files.extend(derive_dir.glob(pattern))
    files = sorted(set(files))
    if not files:
        return _finish(
            "derivation",
            [_check("derivation_files", "FAIL", "无 问题*_数学推导.md / Q*_数学推导.md / *_derivation.md")],
            files=[],
        )
    checks: list[dict[str, Any]] = []
    for path in files:
        text = read_text(path)
        issues: list[str] = []
        if len(text.strip()) < 200:
            issues.append("内容过短(<200 字符)")
        if "量纲分析" not in text:
            issues.append("缺“量纲分析”专节")
        if not re.search(r"\|.*符号.*\|.*单位.*\|.*量纲.*\|", text):
            issues.append("缺单位表（表头需含 符号/单位/量纲）")
        if "单位：无" in text or "单位: 无" in text:
            issues.append("单位写成“无”，不能证明量纲")
        if not re.search(r"\[.*?\]|\\begin\{equation\}|\$\$", text, re.S):
            issues.append("缺至少一个公式块")
        checks.append(
            _check(
                f"derivation:{path.name}",
                "PASS" if not issues else "FAIL",
                "; ".join(issues) or "量纲、单位表、公式块齐全",
            )
        )
    return _finish("derivation", checks, files=[item.name for item in files])


def gate_coding(workspace: Path) -> dict[str, Any]:
    """编码门禁:每个问题都有可编译的 .py 脚本，且 结果/ 与 图片/ 均非空。"""
    solve_dir = workspace / "求解"
    if not solve_dir.is_dir():
        return _finish("coding", [_check("coding_dir", "FAIL", "无 求解/")], empty=["求解"])
    required, question_source = expected_questions(workspace)
    if not required:
        return _finish("coding", [_check("coding_dir", "FAIL", "无法判定每问题号")], empty=["问题*"])
    checks: list[dict[str, Any]] = []
    empty: list[str] = []
    for number in required:
        question_dir = solve_dir / f"问题{number}"
        if not question_dir.is_dir():
            checks.append(_check(f"coding:问题{number}", "FAIL", "缺 问题目录"))
            empty.append(f"问题{number}(目录)")
            continue
        missing = [
            name
            for name in ("结果", "图片")
            if not _dir_has_files(question_dir / name)
        ]
        if missing:
            empty.append(f"{question_dir.name}({','.join(missing)})")
        # P3-01：至少一个 问题X_求解.py；兼容 run.py，但 run.py 必须有 README 说明。
        scripts = sorted(question_dir.glob("*.py"))
        preferred = [path for path in scripts if re.fullmatch(r"问题\d+_求解\.py", path.name)]
        run_py = [path for path in scripts if path.name == "run.py"]
        problems: list[str] = []
        if preferred:
            scripts_to_check = preferred
        elif run_py and (question_dir / "README.md").is_file():
            scripts_to_check = run_py
        else:
            scripts_to_check = scripts
            problems.append("无 问题X_求解.py；run.py 需同目录 README 说明")
        if not scripts:
            problems.append("无 .py 脚本（约定 问题X_求解.py）")
        else:
            problems.extend(_syntax_check(scripts_to_check))
        status = "PASS" if not missing and not problems else "FAIL"
        detail = []
        detail.append("结果/图片非空" if not missing else "空: " + ", ".join(missing))
        detail.append(f"{len(scripts)} 个脚本语法通过" if scripts and not problems else "; ".join(problems))
        checks.append(_check(f"coding:{question_dir.name}", status, "; ".join(detail)))
    return _finish("coding", checks, empty=empty, required_questions=required, question_source=question_source)


def parse_disagreement_rate(text: str) -> float | None:
    """从验算报告里取"分歧率"（百分数）。

    接受 ``分歧率：8.0%``、``分歧率: 8``、``- **分歧率**: 0.08``（≤1 且无 % 视为小数）；
    只认带 ``:``/``：``/``=`` 分隔符的写法，取第一处。找不到返回 None。
    """
    for pattern in _RATE_PATTERNS:
        match = pattern.search(text)
        if match is None:
            continue
        value = float(match.group(1))
        percent = match.group(2) is not None
        if not percent and value <= 1.0:
            value *= 100.0
        return round(value, 4)
    return None


def _rate_verdict(rate: float, thresholds: dict[str, Any] | None) -> tuple[str, str]:
    """按 thresholds.verify 判定分歧率：< passBelow PASS；区间内 SUSPECT；> failAbove FAIL。"""
    pass_below = float(get_threshold(thresholds, "verify", "passBelow", 0.10)) * 100.0
    fail_above = float(get_threshold(thresholds, "verify", "failAbove", 0.30)) * 100.0
    epsilon = 1e-9
    if rate < pass_below - epsilon:
        return "PASS", f"分歧率 {rate:g}% < {pass_below:g}%"
    if rate > fail_above + epsilon:
        return "FAIL", f"分歧率 {rate:g}% > {fail_above:g}%（回退 Phase 2）"
    return "SUSPECT", f"分歧率 {rate:g}% 在 [{pass_below:g}%, {fail_above:g}%] 区间"


def gate_verifier(workspace: Path, thresholds: dict[str, Any] | None = None) -> dict[str, Any]:
    """验算门禁:verifier-report.md 存在、非空，且分歧率落在 PASS 区间（SUSPECT 须附仲裁）。"""
    path = workspace / "求解/verifier-report.md"
    if not path.is_file():
        return _finish("verifier", [_check("verifier_report", "FAIL", "verifier-report.md 缺失")])
    text = read_text(path)
    length = len(text.strip())
    checks: list[dict[str, Any]] = [
        _check(
            "verifier_report",
            "PASS" if length >= _MIN_REPORT_CHARS else "FAIL",
            f"验算报告 {length} 字符" + ("" if length >= _MIN_REPORT_CHARS else "(过短)"),
        )
    ]
    rate = parse_disagreement_rate(text)
    if rate is None:
        checks.append(
            _check(
                "verifier_rate",
                "FAIL",
                "未找到形如「分歧率：8.0%」的实测值；验算报告必须写明分歧率，缺失不得判通过",
                rate=None,
            )
        )
        return _finish("verifier", checks, rate=None)

    verdict, detail = _rate_verdict(rate, thresholds)
    checks.append(_check("verifier_rate", verdict, detail, rate=rate, verdict=verdict))
    # P1-04：不论分歧率落在哪一档，报告都必须有结构化仲裁结论；缺失/空话/直接采信都 FAIL。
    ok, arbitration_detail = _check_arbitration(text)
    checks.append(_check("verifier_arbitration", "PASS" if ok else "FAIL", arbitration_detail))
    return _finish("verifier", checks, rate=rate)


def gate_paper(
    root: Path,
    problem: str,
    scripts_dir: Path | str | None = None,
    thresholds: dict[str, Any] | None = None,
    soft: Any = (),
    soft_reason: str = "",
) -> dict[str, Any]:
    """论文门禁:编译产物存在 + 论文侧检查（格式/占位符/AI 味/数字一致/跨处一致）全部通过。

    论文门禁只对论文侧负责,上游产物（``求解/`` 的代码与图片）由 coding 门禁管,
    无 TeX 属环境事实,因此 ``compile``/``code``/``figures`` 允许 N/A;但 ``format``/
    ``placeholder``/``ai_taste``/``numbers``/``knowledge_source``/``consistency`` 缺产物即失败——论文本身
    没写完不能算过。产物在但没验证成（缺依赖、正文过短）计入 ``unverified``，
    CLI 退出码为 3，不能当通过。

    ``soft`` 与 ``verify_all`` 同义：显式降级的检查项失败降 WARN，但 **soft 不是通过**，
    降级项记入 ``dowgraded``，``passed`` 仍为 false，CLI 退出码 3。英文论文正常参与
    AI 味判定（中英文规则自动切换），只有正文过短这类"确实无法判定"的情况才该用
    ``--soft ai_taste``，且必须在交付摘要注明——不是为了变绿。
    """
    allowed_missing = PAPER_ALLOWED_MISSING
    workspace = resolve_workspace(root, problem)
    tex_path = workspace / "论文/论文.tex"
    pdf_path = workspace / "论文/论文.pdf"
    if not tex_path.is_file():
        artifact = _check("compile_artifact", "N/A", "无 论文.tex")
    else:
        issues, info = _pdf_artifact_issues(workspace / "论文", reference_pdf=None)
        artifact = _check(
            "compile_artifact",
            "FAIL" if issues else "PASS",
            "; ".join(issues) if issues else f"论文.pdf 存在且内容可读（{info.get('pages')} 页，{info.get('text_chars')} 字符）",
            **info,
        )

    report = verify_all(
        root,
        problem,
        soft=soft,
        allow_missing=allowed_missing,
        scripts_dir=scripts_dir,
        thresholds=thresholds,
        soft_reason=soft_reason,
        allow_code_missing=True,
    )
    summary = summarize_checks(
        [artifact, *report["checks"]],
        soft=soft,
        allow_missing=allowed_missing,
        soft_reason=soft_reason,
        allow_code_missing=True,
    )
    summary.update({"gate": "paper", "passed": summary["all_pass"]})
    return summary


def _run_gate(
    name: str,
    root: Path,
    problem: str,
    scripts_dir: Path | str | None = None,
    thresholds: dict[str, Any] | None = None,
    soft: Any = (),
    soft_reason: str = "",
) -> dict[str, Any]:
    """按子命令名分派门禁。"""
    workspace = resolve_workspace(root, problem)
    dispatch = {
        "framework": lambda: gate_framework(workspace),
        "derivation": lambda: gate_derivation(workspace),
        "coding": lambda: gate_coding(workspace),
        "verifier": lambda: gate_verifier(workspace, thresholds),
        "paper": lambda: gate_paper(root, problem, scripts_dir, thresholds, soft, soft_reason),
    }
    if name not in dispatch:
        raise ValueError(f"未知门禁: {name}")
    return dispatch[name]()


def exit_code_for_gate(payload: dict[str, Any]) -> int:
    """门禁结果 → 退出码。paper 门沿用 verify_all 口径（未能验证 → 3），其余 0/1。"""
    if payload.get("gate") == "paper":
        return exit_code_for(payload)
    return EXIT_OK if payload.get("passed", False) else EXIT_FAIL


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="UltraMath 确定性阶段门禁（输出结构化 JSON）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "verifier 门: 报告须写明「分歧率：x%」；< passBelow PASS，passBelow~failAbove 须附仲裁，> failAbove FAIL。\n"
            "paper 门包含: 编译产物存在性、check_latex_log 结果、图表/占位符/AI 味分数、数字一致性、跨处数字一致。\n"
            "paper 门支持 --soft <检查项>（与 verify_all 同义）：确属规则不适用（如正文过短无法判定 AI 味）时显式降级；soft 不是通过，退出码仍为 3。\n"
            "退出码: 0 通过 / 1 不通过 / 2 输入或环境错误 / 3 有检查项未能验证(paper 门)。"
        ),
    )
    parser.add_argument("gate", choices=["framework", "derivation", "coding", "verifier", "paper"])
    parser.add_argument("problem", help="赛题工作区,如 2026A")
    parser.add_argument("--root", default=".", help="项目根目录(默认当前目录)")
    parser.add_argument("--scripts-dir", default=None, help="检查脚本目录(默认随包 scripts/)")
    parser.add_argument("--thresholds", default=None, help="thresholds.json 路径(默认按约定查找)")
    parser.add_argument(
        "--soft",
        action="append",
        default=[],
        metavar="CHECK",
        help="仅 paper 门: 降级为 WARN 的检查项(可重复),例如正文过短时降级 ai_taste",
    )
    parser.add_argument(
        "--soft-reason",
        default="",
        help="仅 paper 门: --soft 的理由（写入报告；soft 不是通过）",
    )
    parser.add_argument("--json", action="store_true", help="输出 JSON(默认行为,保留此开关兼容调用方)")
    return parser


def main() -> None:
    """CLI 入口,输出统一 JSON。"""
    args = _build_parser().parse_args()
    root = Path(args.root).resolve()
    if args.soft and args.gate != "paper":
        print_json(
            {
                "gate": args.gate,
                "passed": False,
                "error": "--soft 仅 paper 门支持；其余门禁请直接修好，或用 verify_all 显式降级",
            }
        )
        sys.exit(EXIT_INPUT)
    try:
        thresholds = load_thresholds(args.thresholds)
        payload = _run_gate(
            args.gate,
            root,
            args.problem,
            args.scripts_dir,
            thresholds,
            args.soft,
            args.soft_reason,
        )
    except (ValueError, OSError) as error:
        print_json({"gate": args.gate, "passed": False, "error": str(error)})
        sys.exit(EXIT_INPUT)
    print_json(payload)
    sys.exit(exit_code_for_gate(payload))


if __name__ == "__main__":
    main()
