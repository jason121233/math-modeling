"""确定性阶段门禁 — 供 ultramath workflow 的 runner agent 调用。

v0.7.0 起门禁逻辑**内联**在本文件（不再执行仓库里不存在的
``scripts/run_quality_gates.py``），每道门都返回结构化
``{"gate", "passed", "checks": [{id, status, detail}], ...}`` 并映射退出码。

    python scripts/review_loop/gates.py framework <题号> [--root ROOT]
    python scripts/review_loop/gates.py derivation <题号> [--root ROOT]
    python scripts/review_loop/gates.py coding <题号> [--root ROOT]
    python scripts/review_loop/gates.py verifier <题号> [--root ROOT]
    python scripts/review_loop/gates.py paper <题号> [--root ROOT]

paper 门禁至少覆盖：编译产物存在性、check_latex_log 结果、图表/AI 味分数、
数字一致性（后四项由 verify_all 汇总）。

退出码: 0 通过 / 1 不通过 / 2 输入或环境错误。
"""

from __future__ import annotations

import argparse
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
    load_thresholds,
    print_json,
    read_text,
    setup_stdio,
)
from review_loop.verify_all import (  # noqa: E402
    _dir_has_files,
    resolve_workspace,
    summarize_checks,
    verify_all,
)

setup_stdio()

FRAMEWORK_KEYS = ("核心思想", "核心量", "递进", "命题树")
_CHECK_STATUSES = {"PASS", "FAIL", "WARN", "SKIP", "N/A", "ERROR"}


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


def gate_framework(workspace: Path) -> dict[str, Any]:
    """框架设计门禁:文件存在且四项齐全。"""
    path = workspace / "求解/模型推导/框架设计.md"
    if not path.is_file():
        return _finish(
            "framework",
            [_check("framework_file", "FAIL", "框架设计.md 缺失（求解/模型推导/）")],
            missing=list(FRAMEWORK_KEYS),
        )
    text = read_text(path)
    missing = [key for key in FRAMEWORK_KEYS if key not in text]
    checks = [
        _check(
            "framework_keys",
            "PASS" if not missing else "FAIL",
            "核心思想/核心量/递进/命题树 四项齐全" if not missing else "缺: " + ", ".join(missing),
        )
    ]
    return _finish("framework", checks, missing=missing)


def gate_derivation(workspace: Path) -> dict[str, Any]:
    """推导门禁:每问推导文件存在、非空、含量纲/单位分析（内联,无外部脚本）。"""
    derive_dir = workspace / "求解/模型推导"
    files = sorted(derive_dir.glob("问题*_数学推导.md")) if derive_dir.is_dir() else []
    if not files:
        return _finish(
            "derivation",
            [_check("derivation_files", "FAIL", "无 问题*_数学推导.md")],
            files=[],
        )
    checks: list[dict[str, Any]] = []
    for path in files:
        text = read_text(path)
        issues: list[str] = []
        if len(text.strip()) < 200:
            issues.append("内容过短(<200 字符)")
        if "量纲" not in text and "单位" not in text:
            issues.append("缺量纲/单位分析")
        checks.append(
            _check(
                f"derivation:{path.name}",
                "PASS" if not issues else "FAIL",
                "; ".join(issues) or "非空且含量纲分析",
            )
        )
    return _finish("derivation", checks, files=[item.name for item in files])


def gate_coding(workspace: Path) -> dict[str, Any]:
    """编码门禁:每个问题的 结果/ 与 图片/ 均非空。"""
    solve_dir = workspace / "求解"
    if not solve_dir.is_dir():
        return _finish("coding", [_check("coding_dir", "FAIL", "无 求解/")], empty=["求解"])
    question_dirs = sorted(solve_dir.glob("问题*/"))
    if not question_dirs:
        return _finish("coding", [_check("coding_dir", "FAIL", "求解/ 下无 问题*/")], empty=["问题*"])
    checks: list[dict[str, Any]] = []
    empty: list[str] = []
    for question_dir in question_dirs:
        missing = [
            name
            for name in ("结果", "图片")
            if not _dir_has_files(question_dir / name)
        ]
        if missing:
            empty.append(f"{question_dir.name}({','.join(missing)})")
        checks.append(
            _check(
                f"coding:{question_dir.name}",
                "PASS" if not missing else "FAIL",
                "结果/图片非空" if not missing else "空: " + ", ".join(missing),
            )
        )
    return _finish("coding", checks, empty=empty)


def gate_verifier(workspace: Path) -> dict[str, Any]:
    """验算门禁:verifier-report.md 存在且非空。"""
    path = workspace / "求解/verifier-report.md"
    if not path.is_file():
        return _finish("verifier", [_check("verifier_report", "FAIL", "verifier-report.md 缺失")])
    length = len(read_text(path).strip())
    return _finish(
        "verifier",
        [_check("verifier_report", "PASS" if length >= 100 else "FAIL", f"验算报告 {length} 字符" + ("" if length >= 100 else "(过短)"))],
    )


def gate_paper(
    root: Path,
    problem: str,
    scripts_dir: Path | str | None = None,
    thresholds: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """论文门禁:编译产物存在 + 论文侧检查（格式/AI 味/数字一致）全部通过。

    论文门禁只对论文侧负责,上游产物（``求解/`` 的代码与图片）由 coding 门禁管,
    因此 ``compile``/``code``/``figures`` 允许 N/A;但 ``format``/``ai_taste``/
    ``numbers`` 缺产物即失败——论文本身没写完不能算过。
    """
    allowed_missing = ("compile", "code", "figures")
    workspace = resolve_workspace(root, problem)
    tex_path = workspace / "论文/论文.tex"
    pdf_path = workspace / "论文/论文.pdf"
    if not tex_path.is_file():
        artifact = _check("compile_artifact", "N/A", "无 论文.tex")
    elif not pdf_path.is_file():
        artifact = _check("compile_artifact", "FAIL", "论文.pdf 缺失（需先 xelatex 编译）")
    else:
        artifact = _check("compile_artifact", "PASS", "论文.pdf 存在")

    report = verify_all(
        root,
        problem,
        allow_missing=allowed_missing,
        scripts_dir=scripts_dir,
        thresholds=thresholds,
    )
    summary = summarize_checks([artifact, *report["checks"]], allow_missing=allowed_missing)
    summary.update({"gate": "paper", "passed": summary["all_pass"]})
    return summary


def _run_gate(
    name: str,
    root: Path,
    problem: str,
    scripts_dir: Path | str | None = None,
    thresholds: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """按子命令名分派门禁。"""
    workspace = resolve_workspace(root, problem)
    dispatch = {
        "framework": lambda: gate_framework(workspace),
        "derivation": lambda: gate_derivation(workspace),
        "coding": lambda: gate_coding(workspace),
        "verifier": lambda: gate_verifier(workspace),
        "paper": lambda: gate_paper(root, problem, scripts_dir, thresholds),
    }
    if name not in dispatch:
        raise ValueError(f"未知门禁: {name}")
    return dispatch[name]()


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="UltraMath 确定性阶段门禁（输出结构化 JSON）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "paper 门禁包含: 编译产物存在性、check_latex_log 结果、图表/AI 味分数、数字一致性。\n"
            "退出码: 0 通过 / 1 不通过 / 2 输入或环境错误。"
        ),
    )
    parser.add_argument("gate", choices=["framework", "derivation", "coding", "verifier", "paper"])
    parser.add_argument("problem", help="赛题工作区,如 2026A")
    parser.add_argument("--root", default=".", help="项目根目录(默认当前目录)")
    parser.add_argument("--scripts-dir", default=None, help="检查脚本目录(默认随包 scripts/)")
    parser.add_argument("--thresholds", default=None, help="thresholds.json 路径(默认按约定查找)")
    parser.add_argument("--json", action="store_true", help="输出 JSON(默认行为,保留此开关兼容调用方)")
    return parser


def main() -> None:
    """CLI 入口,输出统一 JSON。"""
    args = _build_parser().parse_args()
    root = Path(args.root).resolve()
    try:
        thresholds = load_thresholds(args.thresholds)
        payload = _run_gate(args.gate, root, args.problem, args.scripts_dir, thresholds)
    except (ValueError, OSError) as error:
        print_json({"gate": args.gate, "passed": False, "error": str(error)})
        sys.exit(EXIT_INPUT)
    print_json(payload)
    sys.exit(EXIT_OK if payload.get("passed", False) else EXIT_FAIL)


if __name__ == "__main__":
    main()
