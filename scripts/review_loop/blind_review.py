# -*- coding: utf-8 -*-
"""三席独立盲评的结构化校验与计分 — 让 Phase 4 从"口头约定"变成可执行门禁。

输入：``<workspace>/审稿/seat-{a,b,c}.json``，每席一份，格式见
``templates/审稿/评分卡.md``（维度、权重、锚点以 ``benchmarks/apmcm/rubric.json`` 为准）：

    {
      "seat": "A",                       // A 旗舰通审 / B 创新与决策 / C 正确性可复现
      "problem": "2023B",
      "dimensions": [
        {"id": "summary",   "score": 82, "weight": 0.25, "evidence": "论文 §1 摘要…"},
        ...
      ],
      "blockers": [{"id": "B3", "claim": "假设与符号矛盾", "evidence": "§3.2 与 §4 表1"}]
    }

兼容写法：``criteria`` 作为 ``dimensions`` 的别名、``name`` 作为 ``id`` 的别名
（rubric 的 output_schema 用的是这两个名字）；``blockers`` 里允许直接写非空字符串。

校验（任一条不满足 → ``invalid``）：
- 席名合法且与文件名一致；
- 维度 id 必须是九维之一（summary/modeling/results/writing/completeness/innovation/
  evidence/correctness/reproducibility），同一份内不得重复，且**恰好是该席位的维度集**；
- 每个维度的权重 = 该席位在 rubric 里的权重（±0.005），整份权重和 = 1.00（±0.01）；
- score 是 0–100 的有限数字（NaN/Infinity/布尔/字符串均非法）；
- 每个维度都带 evidence（≥4 字符，盲评必须有原文依据）；
- blockers 是数组，每条 claim 非空；
- 卡里若自带 ``weighted_total``，必须与机器计算值一致（±0.05），防止手填虚高。

计分：weighted_total = Σ score×weight；阈值全部来自 ``values/thresholds.json`` 的
``blindReview``（seats=3、floor=70、awardScore=85、spreadRecheck=20）：
- 任一席 ``blockers`` 非空 → **不通过**（阻断项一票否决，不能被加权分抵消）；
- 任一席 weighted_total < floor → 不通过；
- 任一席 weighted_total >= awardScore **且该席无单维 < floor** → 国一档（award）；
- 否则 pass（各席均过 floor 但未达 award 档）；
- 同一维度席间极差 > spreadRecheck → 记入 recheck，要求带证据重评，**不取平均**；
- 同一维度席间极差 < 5（``near_identical``）只作提示：疑似三席未独立盲评，不改变判定。

席位不足：缺席 → ``incomplete``；用 ``--seats 1/2`` 明确要求更少席位时照常判定，但输出
``degraded: true`` 且退出码 3——降级评审不能被下游当成"三席盲评通过"。

用法::

    python scripts/review_loop/blind_review.py <workspace> [--json] [--thresholds PATH]
    python scripts/review_loop/blind_review.py <workspace> --require-award   # 争国一时
    python scripts/review_loop/blind_review.py <workspace> --seats 1         # 单席降级评审（退出码 3）

退出码：0 通过（含 award 档）/ 1 不通过（有阻断项、有席位低于 floor 或数据非法）/
2 输入错误 / 3 席位不足或降级评审（``--seats`` 小于 3）。
"""

from __future__ import annotations

import argparse
import json
import math
import re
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
SCORE_MIN, SCORE_MAX = 0, 100
WEIGHT_TOLERANCE = 0.01  # 整份权重和
WEIGHT_ITEM_TOLERANCE = 0.005  # 单维权重与席位基准的容差
DECLARED_TOTAL_TOLERANCE = 0.05  # 卡内自带 weighted_total 与计算值的容差
NEAR_IDENTICAL_SPREAD = 5  # 同维席间差 < 5 视为"三席分数几乎一样"
MIN_SEATS, MAX_SEATS = 1, len(SEAT_IDS)

# 九个评审维度（benchmarks/apmcm/rubric.json 的 dimensions；tests 里有断言防漂移）
RUBRIC_DIMENSIONS: tuple[str, ...] = (
    "summary",
    "modeling",
    "results",
    "writing",
    "completeness",
    "innovation",
    "evidence",
    "correctness",
    "reproducibility",
)

# 各席位的维度与权重（与 rubric.json 的 seats[].weights、presets 逐字一致；tests 里有断言防漂移）
SEAT_WEIGHTS: dict[str, dict[str, float]] = {
    "A": {"summary": 0.25, "modeling": 0.25, "results": 0.20, "writing": 0.15, "completeness": 0.15},
    "B": {"summary": 0.15, "modeling": 0.20, "results": 0.15, "innovation": 0.30, "evidence": 0.20},
    "C": {"correctness": 0.35, "reproducibility": 0.25, "summary": 0.10, "modeling": 0.15, "results": 0.15},
}


def seat_path(workspace: Path, seat: str) -> Path:
    """席位评分卡的约定路径。"""
    return workspace / REVIEW_DIR / SEAT_FILES[seat]


def _number(value: Any) -> float | None:
    """有限数字才返回 float；None/布尔/字符串/NaN/Infinity 一律返回 None。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _load_seat(path: Path) -> tuple[dict[str, Any] | None, list[str]]:
    """读取并解析一份评分卡，返回 (payload, issues)。

    文件缺席不算结构错误（返回 ``(None, [])``，由调用方记入 ``missing_seats``）——
    ``--seats 1/2`` 的降级评审里，缺席席位不应把到场席位的合法评分卡判成 invalid。
    """
    if not path.is_file():
        return None, []
    try:
        payload = json.loads(read_text(path))
    except (OSError, ValueError) as error:
        return None, [f"{path.name} 不是合法 JSON: {error}"]
    if not isinstance(payload, dict):
        return None, [f"{path.name} 顶层必须是对象"]
    return payload, []


def _raw_dimensions(payload: dict[str, Any]) -> Any:
    """取维度数组：``dimensions`` 优先，兼容 rubric output_schema 的 ``criteria``。"""
    if "dimensions" in payload:
        return payload.get("dimensions")
    return payload.get("criteria")


def _parse_dimensions(seat: str, payload: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    """逐维校验并取出合法维度，返回 (合法维度列表, issues)。

    非法维度不进入计分；调用方只要 issues 非空即判 invalid。
    """
    issues: list[str] = []
    raw = _raw_dimensions(payload)
    if not isinstance(raw, list) or not raw:
        return [], [f"席 {seat}: dimensions 缺失或为空"]

    expected = SEAT_WEIGHTS.get(seat, {})
    parsed: list[dict[str, Any]] = []
    seen: set[str] = set()
    total_weight = 0.0
    for index, dim in enumerate(raw):
        if not isinstance(dim, dict):
            issues.append(f"席 {seat}: dimensions[{index}] 不是对象")
            continue
        dim_id = str(dim.get("id", dim.get("name", "")) or "").strip()
        label = dim_id or f"dimensions[{index}]"
        if not dim_id:
            issues.append(f"席 {seat}: dimensions[{index}] 缺 id")
        elif dim_id in seen:
            issues.append(f"席 {seat}: 维度 {dim_id} 重复")
        seen.add(dim_id)
        if dim_id and dim_id not in RUBRIC_DIMENSIONS:
            issues.append(f"席 {seat}: 维度 {dim_id} 不在九维之内（{'/'.join(RUBRIC_DIMENSIONS)}）")

        score = _number(dim.get("score"))
        if score is None:
            issues.append(f"席 {seat}: {label} 的 score 不是数字")
        elif not (SCORE_MIN <= score <= SCORE_MAX):
            issues.append(f"席 {seat}: {label} 的 score 越界（{score}）")

        weight = _number(dim.get("weight"))
        if weight is None:
            issues.append(f"席 {seat}: {label} 的 weight 不是有限数字")
        else:
            if weight < 0:
                issues.append(f"席 {seat}: {label} 的 weight 为负")
            total_weight += weight
            benchmark = expected.get(dim_id)
            if benchmark is not None and abs(weight - benchmark) > WEIGHT_ITEM_TOLERANCE:
                issues.append(
                    f"席 {seat}: {label} 的 weight={weight:g} 与席位基准 {benchmark:.2f} 不符"
                    "（权重以 rubric 为准，不得自行改权重凑分）"
                )

        evidence = str(dim.get("evidence", "") or "").strip()
        if len(evidence) < 20:
            issues.append(f"席 {seat}: {label} 的 evidence 少于 20 字符（需引节号/表号/图号/数字/原文）")
        elif not re.search(r'(?:§\s*\d+(?:\.\d+)*|第\s*\d+\s*[节章]|表\s*\d+|图\s*\d+|\d+(?:\.\d+)?\s*[%％]?|["“][^"”]{6,}["”])', evidence):
            issues.append(f"席 {seat}: {label} 的 evidence 未命中节号/表号/图号/数字/原文引号")

        if dim_id and score is not None and weight is not None:
            parsed.append({"id": dim_id, "score": score, "weight": weight, "evidence": evidence})

    if expected:
        missing_dims = sorted(set(expected) - {item["id"] for item in parsed})
        extra_dims = sorted({item["id"] for item in parsed} - set(expected))
        if missing_dims:
            issues.append(f"席 {seat}: 缺少席位维度 {', '.join(missing_dims)}（该席必须评：{', '.join(expected)}）")
        if extra_dims:
            issues.append(f"席 {seat}: 含不属于该席的维度 {', '.join(extra_dims)}")
    if abs(total_weight - 1.0) > WEIGHT_TOLERANCE:
        issues.append(f"席 {seat}: 权重和 {total_weight:.2f} ≠ 1.00")
    return parsed, issues


def _blocker_items(payload: dict[str, Any]) -> list[Any]:
    """取出 blockers 数组（缺省为空）；不是数组时返回空列表，问题由 _check_blockers 报。"""
    blockers = payload.get("blockers", [])
    return blockers if isinstance(blockers, list) else []


def _check_blockers(seat: str, payload: dict[str, Any]) -> list[str]:
    """blockers 必须是数组；每条要么是非空字符串，要么是 claim 非空的对象。"""
    issues: list[str] = []
    blockers = payload.get("blockers", [])
    if blockers is None or blockers == []:
        return issues
    if not isinstance(blockers, list):
        return [f"席 {seat}: blockers 必须是数组"]
    for index, blocker in enumerate(blockers):
        if isinstance(blocker, str):
            if not blocker.strip():
                issues.append(f"席 {seat}: blockers[{index}] 是空字符串")
        elif not isinstance(blocker, dict) or not str(blocker.get("claim", "") or "").strip():
            issues.append(f"席 {seat}: blockers[{index}] 缺 claim")
    return issues


def _check_declared_total(seat: str, payload: dict[str, Any], computed: float) -> list[str]:
    """卡内自带 weighted_total 时必须与计算值一致，防止手填虚高。"""
    if "weighted_total" not in payload:
        return []
    declared = _number(payload.get("weighted_total"))
    if declared is None:
        return [f"席 {seat}: weighted_total 不是数字"]
    if abs(declared - computed) > DECLARED_TOTAL_TOLERANCE:
        return [f"席 {seat}: 卡内 weighted_total={declared:g} 与机器计算 {computed:.2f} 不符"]
    return []


def _weighted_total(dimensions: list[dict[str, Any]]) -> float:
    """加权总分（只对已校验的合法维度求和）。"""
    return round(sum(item["score"] * item["weight"] for item in dimensions), 2)


def _dimension_table(validated: dict[str, list[dict[str, Any]]]) -> dict[str, dict[str, float]]:
    """维度 → {席位: 分数}，用于找席间分歧。"""
    table: dict[str, dict[str, float]] = {}
    for seat, dimensions in validated.items():
        for dim in dimensions:
            table.setdefault(dim["id"], {})[seat] = round(dim["score"], 2)
    return table


def _evidence_texts(payload: dict[str, Any]) -> set[str]:
    raw = _raw_dimensions(payload)
    if not isinstance(raw, list):
        return set()
    tokens: set[str] = set()
    for dim in raw:
        if not isinstance(dim, dict):
            continue
        text = str(dim.get("evidence", "") or "")
        # 字符二元组做 Jaccard：中文分词不可靠，二元组足以识别复制粘贴
        compact = re.sub(r"\s+", "", text).lower()
        tokens.update(compact[index:index + 2] for index in range(max(0, len(compact) - 1)))
    return tokens


def _evidence_jaccard(payloads: dict[str, dict[str, Any]]) -> list[tuple[str, str, float]]:
    pairs: list[tuple[str, str, float]] = []
    seats = sorted(payloads)
    for left_index, left in enumerate(seats):
        for right in seats[left_index + 1:]:
            a = _evidence_texts(payloads[left])
            b = _evidence_texts(payloads[right])
            union = a | b
            score = len(a & b) / len(union) if union else 0.0
            pairs.append((left, right, score))
    return pairs


def review(
    workspace: Path,
    thresholds: dict[str, Any] | None = None,
    required_seats: int | None = None,
    require_award: bool = False,
    thresholds_path: Path | str | None = None,
) -> dict[str, Any]:
    """校验并汇总三席盲评。"""
    seats_expected = int(required_seats or get_threshold(thresholds, "blindReview", "seats", 3))
    seats_expected = max(MIN_SEATS, min(MAX_SEATS, seats_expected))
    floor = float(get_threshold(thresholds, "blindReview", "floor", 70))
    award = float(get_threshold(thresholds, "blindReview", "awardScore", 85))
    spread_limit = float(get_threshold(thresholds, "blindReview", "spreadRecheck", 20))

    payloads: dict[str, dict[str, Any]] = {}
    validated: dict[str, list[dict[str, Any]]] = {}
    blockers: dict[str, list[Any]] = {}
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
        dimensions, dimension_issues = _parse_dimensions(seat, payload)
        issues.extend(dimension_issues)
        issues.extend(_check_blockers(seat, payload))
        totals_hint = _weighted_total(dimensions)
        if not dimension_issues:
            issues.extend(_check_declared_total(seat, payload, totals_hint))
        payloads[seat] = payload
        validated[seat] = dimensions
        blockers[seat] = _blocker_items(payload)

    totals = {seat: _weighted_total(dimensions) for seat, dimensions in validated.items()}
    min_dimension = {
        seat: (min(item["score"] for item in dimensions) if dimensions else 0.0)
        for seat, dimensions in validated.items()
    }
    below_floor = sorted(seat for seat, total in totals.items() if total < floor)
    # 国一档：加权总分达线，且该席没有任何单维低于 floor（避免靠一维高分拉起来）
    at_award = sorted(
        seat for seat, total in totals.items() if total >= award and min_dimension[seat] >= floor
    )
    seats_with_blockers = sorted(seat for seat, items in blockers.items() if items)

    table = _dimension_table(validated)
    recheck = {}
    near_identical = []
    for dim_id, scores in table.items():
        if len(scores) < 2:
            continue
        spread = max(scores.values()) - min(scores.values())
        if spread > spread_limit:
            recheck[dim_id] = scores
        elif spread < NEAR_IDENTICAL_SPREAD:
            near_identical.append(dim_id)

    # P1-05：三席盲评不能只换名字。任一维度三席分数几乎一致，或三席 evidence 高度重叠，判无效。
    if len(near_identical) >= 3:
        issues.append(f"近同维度 {len(near_identical)} 个（{', '.join(sorted(near_identical))}），三席评分不是独立盲评")
    jaccard_pairs = _evidence_jaccard(payloads)
    for left, right, score in jaccard_pairs:
        if score > 0.8:
            issues.append(f"席 {left}/{right} evidence Jaccard={score:.2f}>0.80，疑似复制粘贴")

    degraded = len(payloads) < len(SEAT_IDS)
    # 席位不足：到场席位数 < 要求席位数。--seats 1/2 时缺的席位不再算 incomplete，只标 degraded。
    if len(payloads) < seats_expected:
        verdict = "incomplete"
        issues.append(f"席位不足：到场 {len(payloads)}/{seats_expected}，缺席 {('、'.join(missing_seats) or '无')}")
    elif issues:
        verdict = "invalid"
    elif seats_with_blockers:
        verdict = "fail"
        issues.append(
            "席 "
            + "、".join(seats_with_blockers)
            + " 存在阻断项（一票否决，不能用加权分抵消）"
        )
    elif below_floor:
        verdict = "fail"
        issues.append(
            "席 "
            + "、".join(f"{seat}（{totals[seat]:.2f} < floor {floor:g}）" for seat in below_floor)
            + " 加权总分低于 floor（任一席低于 floor 即不通过，不取平均）"
        )
    elif require_award:
        verdict = "award" if at_award else "fail"
        if not at_award:
            issues.append(
                f"要求 award 档（任一席 ≥ {award:g} 且该席无单维 < {floor:g}），"
                f"实测最高 {max(totals.values()) if totals else 0:.2f}"
            )
    elif at_award:
        verdict = "award"
    else:
        verdict = "pass"

    passed = verdict in {"pass", "award"}
    return {
        "seats_found": sorted(payloads),
        "missing_seats": missing_seats,
        "seats_expected": seats_expected,
        "degraded": degraded,
        "totals": totals,
        "min_dimension": {seat: round(value, 2) for seat, value in min_dimension.items()},
        "floor": floor,
        "award_score": award,
        "spread_limit": spread_limit,
        "below_floor": below_floor,
        "at_award": at_award,
        "seats_with_blockers": seats_with_blockers,
        "dimension_scores": table,
        "recheck_dimensions": recheck,
        "near_identical": sorted(near_identical),
        "issues": issues,
        "verdict": verdict,
        "passed": passed,
        "review_dir": str(workspace / REVIEW_DIR),
        "thresholds": threshold_source(thresholds_path),
    }


def exit_code_for(report: dict[str, Any]) -> int:
    """判定 → 退出码：fail/invalid → 1；incomplete 或降级评审 → 3；其余（pass/award）→ 0。"""
    if report["verdict"] in {"fail", "invalid"}:
        return EXIT_FAIL
    if report["verdict"] == "incomplete" or report.get("degraded"):
        return EXIT_SKIP
    return EXIT_OK


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="三席独立盲评校验（输出 JSON）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "退出码: 0 通过(含 award) / 1 不通过(阻断项一票否决、有席 < floor 或数据非法) / "
            "2 输入错误 / 3 席位不足，或 --seats 1/2 的降级评审(degraded=true)。"
        ),
    )
    parser.add_argument("workspace", help="赛题工作区（含 审稿/seat-*.json）")
    parser.add_argument("--thresholds", default=None, help="thresholds.json 路径")
    parser.add_argument(
        "--seats",
        type=int,
        choices=tuple(range(MIN_SEATS, MAX_SEATS + 1)),
        default=None,
        help="要求的席位数（默认取 thresholds，即 3）；1/2 为降级评审：照常判定但 degraded=true、退出码 3",
    )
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
        thresholds_path=args.thresholds,
    )
    print_json(report)
    sys.exit(exit_code_for(report))


if __name__ == "__main__":
    main()
