# -*- coding: utf-8 -*-
"""三席独立盲评的结构化校验与计分 — 让 Phase 4 从"口头约定"变成可执行门禁。

输入：``<workspace>/审稿/seat-{a,b,c}.json``，每席一份，格式见
``templates/审稿/评分卡.md``：

    {
      "seat": "A",                       // A 旗舰通审 / B 创新与决策 / C 正确性可复现
      "problem": "2023B",
      "dimensions": [
        {"id": "summary",   "score": 82, "weight": 0.25, "evidence": "论文 §1 摘要…"},
        ...
      ],
      "blockers": [{"id": "B3", "claim": "假设与符号矛盾", "evidence": "§3.2 与 §4 表1"}]
    }

校验：席名合法且唯一、维度权重和 = 1.00（±0.01，与 preset 里的 brief 一致）、
分数 0–100、每个维度都带 evidence（盲评必须有原文依据）、blockers 的 claim 非空。
计分：weighted_total = Σ score×weight；阈值全部来自 ``values/thresholds.json`` 的
``blindReview``：
- 任一席 weighted_total < floor（默认 70）→ 不通过；
- 每席都 >= floor 且至少一席 >= awardScore（默认 85）→ 国一档（award）；
- 否则 pass（过 floor 但未达 award 档）；
- 同一维度席间极差 > spreadRecheck（默认 20）→ 记入 recheck，要求带证据重评，
  **不取平均**（门禁仍可过，但报告里必须列出这些维度）。

用法::

    python scripts/review_loop/blind_review.py <workspace> [--json] [--thresholds PATH]
    python scripts/review_loop/blind_review.py <workspace> --require-award   # 争国一时

退出码：0 通过（含 award 档）/ 1 不通过（有席位低于 floor 或数据非法）/ 2 输入错误 / 3 席位不足。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

_SCRIPTS_DIR = Path(__file__).resolve().parent.parent
for _candidate in (_SCRIPTS_DIR.parent, _SCRIPTS_DIR):
    if str(_candidate) not in sys.path:
        sys.path.insert(0, str(_candidate))

from review_loop.common import (  # noqa: E402
    EXIT_FAIL,
    EXIT_INPUT,
    EXIT_OK,
    EXIT_SKIP,
    get_threshold,
    load_thresholds,
    print_json,
    read_text,
    setup_stdio,
    threshold_source,
)

setup_stdio()

SEAT_IDS = ("A", "B", "C")
SEAT_FILES = {"A": "seat-a.json", "B": "seat-b.json", "C": "seat-c.json"}
REVIEW_DIR = "审稿"
WEIGHT_TOLERANCE = 0.01
SCORE_MIN, SCORE_MAX = 0, 100


def seat_path(workspace: Path, seat: str) -> Path:
    """席位评分卡的约定路径。"""
    return workspace / REVIEW_DIR / SEAT_FILES[seat]


def _load_seat(path: Path) -> tuple[dict[str, Any] | None, list[str]]:
    """读取并解析一份评分卡，返回 (payload, issues)。"""
    if not path.is_file():
        return None, [f"缺少评分卡: {path.name}"]
    try:
        payload = json.loads(read_text(path))
    except (OSError, ValueError) as error:
        return None, [f"{path.name} 不是合法 JSON: {error}"]
    if not isinstance(payload, dict):
        return None, [f"{path.name} 顶层必须是对象"]
    return payload, []


def _check_dimensions(seat: str, payload: dict[str, Any]) -> list[str]:
    """校验维度结构、权重和、分数区间与证据。"""
    issues: list[str] = []
    dimensions = payload.get("dimensions")
    if not isinstance(dimensions, list) or not dimensions:
        return [f"席 {seat}: dimensions 缺失或为空"]

    total_weight = 0.0
    for index, dim in enumerate(dimensions):
        if not isinstance(dim, dict):
            issues.append(f"席 {seat}: dimensions[{index}] 不是对象")
            continue
        dim_id = str(dim.get("id", "")).strip()
        if not dim_id:
            issues.append(f"席 {seat}: dimensions[{index}] 缺 id")
        try:
            score = float(dim.get("score"))
        except (TypeError, ValueError):
            issues.append(f"席 {seat}: {dim_id or index} 的 score 不是数字")
            score = None
        if score is not None and not (SCORE_MIN <= score <= SCORE_MAX):
            issues.append(f"席 {seat}: {dim_id or index} 的 score 越界（{score}）")
        try:
            weight = float(dim.get("weight"))
        except (TypeError, ValueError):
            issues.append(f"席 {seat}: {dim_id or index} 的 weight 不是数字")
            weight = 0.0
        if weight < 0:
            issues.append(f"席 {seat}: {dim_id or index} 的 weight 为负")
        total_weight += weight
        evidence = str(dim.get("evidence", "")).strip()
        if len(evidence) < 4:
            issues.append(f"席 {seat}: {dim_id or index} 缺 evidence（盲评必须引原文）")

    if abs(total_weight - 1.0) > WEIGHT_TOLERANCE:
        issues.append(f"席 {seat}: 权重和 {total_weight:.2f} ≠ 1.00")

    blockers = payload.get("blockers", [])
    if blockers and not isinstance(blockers, list):
        issues.append(f"席 {seat}: blockers 必须是数组")
    else:
        for index, blocker in enumerate(blockers or []):
            if not isinstance(blocker, dict) or not str(blocker.get("claim", "")).strip():
                issues.append(f"席 {seat}: blockers[{index}] 缺 claim")
    return issues


def _weighted_total(payload: dict[str, Any]) -> float:
    total = 0.0
    for dim in payload.get("dimensions", []):
        total += float(dim.get("score", 0)) * float(dim.get("weight", 0))
    return round(total, 2)


def _dimension_table(payloads: dict[str, dict[str, Any]]) -> dict[str, dict[str, float]]:
    """维度 → {席位: 分数}，用于找席间分歧。"""
    table: dict[str, dict[str, float]] = {}
    for seat, payload in payloads.items():
        for dim in payload.get("dimensions", []):
            dim_id = str(dim.get("id", "")).strip()
            if not dim_id:
                continue
            table.setdefault(dim_id, {})[seat] = round(float(dim.get("score", 0)), 2)
    return table


def review(
    workspace: Path,
    thresholds: dict[str, Any] | None = None,
    required_seats: int | None = None,
    require_award: bool = False,
) -> dict[str, Any]:
    """校验并汇总三席盲评。"""
    seats_expected = int(required_seats or get_threshold(thresholds, "blindReview", "seats", 3))
    floor = float(get_threshold(thresholds, "blindReview", "floor", 70))
    award = float(get_threshold(thresholds, "blindReview", "awardScore", 85))
    spread_limit = float(get_threshold(thresholds, "blindReview", "spreadRecheck", 20))

    payloads: dict[str, dict[str, Any]] = {}
    issues: list[str] = []
    missing_seats: list[str] = []

    for seat in SEAT_IDS:
        path = seat_path(workspace, seat)
        payload, load_issues = _load_seat(path)
        issues.extend(load_issues)
        if payload is None:
            missing_seats.append(seat)
            continue
        declared = str(payload.get("seat", seat)).strip().upper()
        if declared != seat:
            issues.append(f"席 {seat}: 文件声明的是 seat={declared}，与文件名不符")
        issues.extend(_check_dimensions(seat, payload))
        payloads[seat] = payload

    totals = {seat: _weighted_total(payload) for seat, payload in payloads.items()}
    below_floor = sorted(seat for seat, total in totals.items() if total < floor)
    at_award = sorted(seat for seat, total in totals.items() if total >= award)

    table = _dimension_table(payloads)
    recheck = {
        dim_id: scores
        for dim_id, scores in table.items()
        if len(scores) >= 2 and (max(scores.values()) - min(scores.values())) > spread_limit
    }

    if missing_seats or len(payloads) < seats_expected:
        verdict = "incomplete"
    elif issues:
        verdict = "invalid"
    elif below_floor:
        verdict = "fail"
    elif at_award or require_award:
        verdict = "award" if at_award else "pass"
    else:
        verdict = "pass"

    if require_award and verdict == "pass":
        verdict = "fail"
        issues.append(f"要求 award 档（任一席 ≥ {award:g}），实测最高 {max(totals.values()) if totals else 0:.2f}")

    passed = verdict in {"pass", "award"}
    return {
        "seats_found": sorted(payloads),
        "missing_seats": missing_seats,
        "seats_expected": seats_expected,
        "totals": totals,
        "floor": floor,
        "award_score": award,
        "spread_limit": spread_limit,
        "below_floor": below_floor,
        "at_award": at_award,
        "dimension_scores": table,
        "recheck_dimensions": recheck,
        "issues": issues,
        "verdict": verdict,
        "passed": passed,
        "review_dir": str(workspace / REVIEW_DIR),
        "thresholds": threshold_source(),
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="三席独立盲评校验（输出 JSON）")
    parser.add_argument("workspace", help="赛题工作区（含 审稿/seat-*.json）")
    parser.add_argument("--thresholds", default=None, help="thresholds.json 路径")
    parser.add_argument("--seats", type=int, default=None, help="要求的席位数（默认取 thresholds）")
    parser.add_argument("--require-award", action="store_true", help="必须达到 award 档（争国一时用）")
    parser.add_argument("--json", action="store_true", help="输出 JSON（默认就是 JSON）")
    return parser


def main() -> None:
    args = _build_parser().parse_args()
    workspace = Path(args.workspace).expanduser().resolve()
    if not workspace.is_dir():
        print_json({"error": f"工作区不存在: {workspace}", "passed": False})
        sys.exit(EXIT_INPUT)
    thresholds = load_thresholds(args.thresholds)
    report = review(
        workspace,
        thresholds=thresholds,
        required_seats=args.seats,
        require_award=args.require_award,
    )
    print_json(report)
    if report["passed"]:
        sys.exit(EXIT_OK)
    if report["verdict"] == "incomplete":
        sys.exit(EXIT_SKIP)
    sys.exit(EXIT_FAIL)


if __name__ == "__main__":
    main()
