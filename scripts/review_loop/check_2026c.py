#!/usr/bin/env python3
"""2026 C 领域交付门：39 小问与 Q1–Q4 主模型的产物存在性/结构检查。

这不是通用排版门，而是防“四问都写了、但 Q2 没有保真度、Q3 没有配对检验、
Q4 没有有效性指数”的领域假绿。检查的是 ``求解/**/结果/*.csv`` 的表头与
``审稿/2026C_交付清单.md`` 的勾选数，不判断数值对错。

用法::

    python scripts/review_loop/check_2026c.py <workspace> [--json]

退出码: 0 通过 / 1 领域缺项 / 2 输入错误 / 3 清单存在但无法验证。
"""

from __future__ import annotations

import csv
import re
import sys
from pathlib import Path
from typing import Any

_SCRIPTS_DIR = Path(__file__).resolve().parent.parent
for _candidate in (_SCRIPTS_DIR.parent, _SCRIPTS_DIR):
    if str(_candidate) not in sys.path:
        sys.path.insert(0, str(_candidate))

from review_loop.common import EXIT_FAIL, EXIT_INPUT, EXIT_OK, print_json, setup_stdio  # noqa: E402

_NORM_RE = re.compile(r"[^0-9a-z\u4e00-\u9fff]+")


def _norm(value: str) -> str:
    return _NORM_RE.sub("", value.lower())


def _header(path: Path) -> list[str]:
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            return [cell.strip() for cell in next(csv.reader(handle), [])]
    except (OSError, UnicodeError, csv.Error):
        return []


def _tables(workspace: Path) -> list[Path]:
    solve = workspace / "求解"
    if not solve.is_dir():
        return []
    paths: list[Path] = []
    for path in sorted(solve.rglob("*.csv")):
        if any(part in {"__pycache__", ".cache"} for part in path.parts):
            continue
        if path.stat().st_size > 20 * 1024 * 1024:
            continue
        paths.append(path)
    return paths


def _has(header: list[str], groups: list[tuple[str, ...]]) -> bool:
    joined = _norm(" ".join(header))
    return all(any(_norm(alias) in joined for alias in group) for group in groups)


def _find(tables: list[Path], groups: list[tuple[str, ...]]) -> Path | None:
    for path in tables:
        header = _header(path)
        if header and _has(header, groups):
            return path
    return None


def _checklist(workspace: Path) -> tuple[int, Path | None]:
    candidates = [
        workspace / "审稿" / "2026C_交付清单.md",
        workspace / "求解" / "2026C_交付清单.md",
        workspace / "2026C_交付清单.md",
    ]
    for path in candidates:
        if path.is_file():
            text = path.read_text(encoding="utf-8", errors="replace")
            checked = len(re.findall(r"^\s*-\s*\[[xX]\]", text, re.M))
            return checked, path
    return 0, None


def check_2026c(workspace: Path) -> dict[str, Any]:
    tables = _tables(workspace)
    checks: list[dict[str, Any]] = []

    q1_metrics = _find(tables, [("accuracy", "准确率"), ("f1", "宏平均", "macro")])
    q1_confusion = _find(tables, [("true", "actual", "真实", "实际"), ("pred", "预测")])
    q1_importance = _find(tables, [("feature", "特征"), ("importance", "重要性", "shap")])
    q1_status = all([q1_metrics, q1_confusion, q1_importance])
    checks.append(
        {
            "id": "2026c_q1",
            "status": "PASS" if q1_status else "FAIL",
            "detail": "分类性能/混淆矩阵/特征重要性"
            + (
                "齐全"
                if q1_status
                else "缺: " + ", ".join(
                    name for name, path in (("分类性能", q1_metrics), ("混淆矩阵", q1_confusion), ("特征重要性", q1_importance)) if not path
                )
            ),
        }
    )

    q2_fidelity = _find(tables, [("distance", "距离"), ("fidelity", "保真度", "composite")])
    q2_threshold = _find(tables, [("threshold", "阈值", "tier", "档"), ("fidelity", "保真度", "识别")])
    q2_type = _find(tables, [("calltype", "叫声类型", "类型"), ("fidelity", "保真度")])
    q2_status = all([q2_fidelity, q2_threshold, q2_type])
    checks.append(
        {
            "id": "2026c_q2",
            "status": "PASS" if q2_status else "FAIL",
            "detail": "距离-保真度/三档阈值/三类叫声对比"
            + (
                "齐全"
                if q2_status
                else "缺: " + ", ".join(
                    name for name, path in (("距离-保真度", q2_fidelity), ("三档阈值", q2_threshold), ("三类叫声", q2_type)) if not path
                )
            ),
        }
    )

    q3_pair = _find(tables, [("pvalue", "p值"), ("mcnemar", "配对", "test", "检验")])
    q3_model = _find(tables, [("response", "响应", "behavior", "行为"), ("oddsratio", "or", "coef", "系数")])
    q3_status = all([q3_pair, q3_model])
    checks.append(
        {
            "id": "2026c_q3",
            "status": "PASS" if q3_status else "FAIL",
            "detail": "配对 McNemar/响应模型"
            + (
                "齐全"
                if q3_status
                else "缺: " + ", ".join(
                    name for name, path in (("配对检验", q3_pair), ("响应模型", q3_model)) if not path
                )
            ),
        }
    )

    q4_effect = _find(
        tables,
        [("scenario", "情景"), ("effectiveness", "有效性", "index", "指数"), ("radius", "半径"), ("expected", "期望", "responder", "个体")],
    )
    q4_status = q4_effect is not None
    checks.append(
        {
            "id": "2026c_q4",
            "status": "PASS" if q4_status else "FAIL",
            "detail": "情景-有效性指数-通讯半径-期望响应个体数" if q4_status else "缺情景/有效性指数/通讯半径/期望响应个体数表",
        }
    )

    checked, checklist_path = _checklist(workspace)
    if checklist_path is None:
        checks.append({"id": "2026c_checklist", "status": "FAIL", "detail": "缺 2026C_交付清单.md（审稿/或求解/）"})
    elif checked < 39:
        checks.append({"id": "2026c_checklist", "status": "FAIL", "detail": f"交付清单仅勾选 {checked}/39 项（{checklist_path}）"})
    else:
        checks.append({"id": "2026c_checklist", "status": "PASS", "detail": f"交付清单 {checked}/39 项（{checklist_path}）"})

    failed = [item["id"] for item in checks if item["status"] == "FAIL"]
    return {
        "id": "domain_2026c",
        "gate": "2026c",
        "status": "FAIL" if failed else "PASS",
        "detail": "; ".join(f"{item['id']}={item['status']}" for item in checks),
        "checks": checks,
        "failed": failed,
        "table_count": len(tables),
        "checklist_checked": checked,
    }


def main() -> None:
    setup_stdio()
    if len(sys.argv) < 2:
        print_json({"error": "用法: check_2026c.py <workspace> [--json]"})
        sys.exit(EXIT_INPUT)
    workspace = Path(sys.argv[1]).resolve()
    if not workspace.is_dir():
        print_json({"error": f"工作区不存在: {workspace}"})
        sys.exit(EXIT_INPUT)
    result = check_2026c(workspace)
    if "--json" in sys.argv[1:]:
        print_json(result)
    else:
        print(f"[{result['status']}] 2026 C 领域交付门")
        for item in result["checks"]:
            print(f"  [{item['status']}] {item['id']}: {item['detail']}")
    sys.exit(EXIT_OK if result["status"] == "PASS" else EXIT_FAIL)


if __name__ == "__main__":
    main()
