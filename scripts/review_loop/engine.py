"""循环控制器 — 汇总裁决、收敛判定、账本写入。

确定性 CLI,由 ultramath workflow 的 runner agent 调用（``--root`` 默认当前目录,通常即项目根）:

    python scripts/review_loop/engine.py init 2026A --rounds 3 --max-no-new 2 [--force]
    python scripts/review_loop/engine.py round 2026A --in-dir 审稿结果/round-1 --round 1
    python scripts/review_loop/engine.py record 2026A --round 1 --blocking 2 --new 3 --findings 审稿结果/round-1-adjudicated.json [--verify <json>] [--rejected N] [--errors N]
    python scripts/review_loop/engine.py verify 2026A
    python scripts/review_loop/engine.py reverify 2026A
    python scripts/review_loop/engine.py status 2026A
    python scripts/review_loop/engine.py finalize 2026A --report 审稿结果/终审报告.md [--force]

所有子命令读写 <题号>/审稿结果/review-loop-state.json,输出紧凑 JSON。
``--in-dir`` 先按赛题工作区解析,再按项目根解析（两种布局都能写到 findings 目录）。

v0.7.0 修复:
- ``init`` 对已存在账本拒绝覆盖（除非 ``--force``），避免一键清空历史；
- ``round`` 在每轮结束时把 round 摘要写回账本（此前只算不写，账本永远空）；
- findings 非法/坏 JSON 不再中断整轮，错误进入 ``rejected``/``errors``。

v0.7.4 修复:
- **阻断数跨轮结转**：``round`` 的阻断数 = 历史未修阻断项（账本里 fix_status=OPEN、
  BLOCK/MAJOR、证据 PASS 或 UNAVAILABLE）+ 本轮新证实/待复验项。此前只数本轮
  去重后的新 finding，上一轮没修的 BLOCK 在下一轮被去重后阻断数归零，被判
  "无 BLOCK/MAJOR 阻断项"假收敛；
- 评审文件坏 JSON（``errors``）与非法 finding 一样阻止收敛；
- 证据不可用（UNAVAILABLE）的阻断项不降级，计入阻断数，直到复验出结果；
- ``verify`` 退出码与 verify_all 一致（有检查项未能验证 → 3）；
- ``finalize`` 不再无条件把账本标成已收敛：未收敛时拒绝，``--force`` 可强制登记。

退出码: 0 成功 / 1 门禁不通过或操作被拒绝 / 2 输入或环境错误 / 3 有检查项未能验证（仅 verify）。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

# 直接运行本脚本时,scripts/ 不在 sys.path,先引导以便导入 review_loop 包
_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT / "scripts"))

from review_loop.adjudicate import (  # noqa: E402
    DEFAULT_EVIDENCE_TIMEOUT,
    adjudicate,
    reverify_open,
)
from review_loop.common import (  # noqa: E402
    EXIT_FAIL,
    EXIT_INPUT,
    EXIT_OK,
    print_json,
    read_text,
    setup_stdio,
)
from review_loop.state import (  # noqa: E402
    STATE_FILENAME,
    ReviewLoopState,
    load_state,
    new_state,
    record_round,
    save_state,
    state_path_for,
)
from review_loop.verify_all import (  # noqa: E402
    exit_code_for,
    resolve_workspace,
    verify_all,
)
from review_loop.verify_all import _parse_check_list, _parse_soft  # noqa: E402

setup_stdio()

# 仍算"未解决阻断项"的证据状态：已证实，或上次没验证成（待复验，未降级）
_OPEN_BLOCKING_STATUSES = frozenset({"PASS", "UNAVAILABLE"})
_BLOCKING_SEVERITIES = frozenset({"BLOCK", "MAJOR"})


def open_blocking(state: ReviewLoopState, before_round: int | None = None) -> list[dict[str, Any]]:
    """账本里仍未解决的阻断项（跨轮结转用）。

    条件：``fix_status == OPEN``、severity ∈ {BLOCK, MAJOR}、evidence_status ∈ {PASS, UNAVAILABLE}。
    ``before_round`` 给定时只看早于该轮的记录（本轮自己的 finding 由本轮汇总计入，避免重复）。
    """
    items: list[dict[str, Any]] = []
    for payload in state.rounds:
        if before_round is not None and int(payload.get("round", 0)) >= before_round:
            continue
        for finding in payload.get("findings", []):
            if not isinstance(finding, dict):
                continue
            if (
                finding.get("fix_status") == "OPEN"
                and finding.get("severity") in _BLOCKING_SEVERITIES
                and finding.get("evidence_status") in _OPEN_BLOCKING_STATUSES
            ):
                items.append(finding)
    return items


def _resolve_findings_dir(workspace: Path, root: Path, in_dir: str) -> Path:
    """``--in-dir`` 先按赛题工作区解析，再按项目根解析；都不存在时返回工作区下的路径（用于报错）。"""
    candidates = [Path(workspace) / in_dir, Path(root) / in_dir, Path(in_dir)]
    for candidate in candidates:
        if candidate.is_dir():
            return candidate.resolve()
    return (Path(workspace) / in_dir).resolve()


def run_round(
    workspace: Path,
    findings_dir: Path,
    state: ReviewLoopState,
    round_no: int,
    scripts_dir: Path | str | None = None,
    timeout: int = DEFAULT_EVIDENCE_TIMEOUT,
) -> dict[str, Any]:
    """汇总 <findings_dir> 下所有评审视角的 finding,并入账本 known 集。

    ``blocking_count`` = 本轮已证实 + 本轮证据不可用（未降级）的 BLOCK/MAJOR 数；
    历史未修阻断项由调用方用 :func:`open_blocking` 结转，不在这里重复计。
    """
    known = set(state.known_findings)
    summary: dict[str, Any] = {
        "round": round_no,
        "new_findings": [],
        "verified_blocking": [],
        "pending_blocking": [],
        "false_positives": [],
        "rejected": [],
        "errors": [],
        "by_reviewer": {},
    }
    # 同名 reviewer 跨文件时编号顺延，避免 finding_id 重复
    index_offsets: dict[str, int] = {}
    for path in sorted(findings_dir.glob("*.json")):
        if path.name == STATE_FILENAME or path.name.startswith("."):
            continue  # 账本自身/临时文件不是评审输入
        try:
            data = json.loads(read_text(path))
        except (OSError, ValueError) as error:
            summary["errors"].append({"file": path.name, "error": str(error)})
            continue
        reviewer = str(data.get("reviewer", path.stem)) if isinstance(data, dict) else path.stem
        raws = data.get("findings", data) if isinstance(data, dict) else data
        if not isinstance(raws, list):
            summary["errors"].append({"file": path.name, "error": "findings 不是数组"})
            continue
        offset = index_offsets.get(reviewer, 0)
        index_offsets[reviewer] = offset + len(raws)
        result = adjudicate(
            raws,
            known,
            workspace,
            reviewer=reviewer,
            round_no=round_no,
            scripts_dir=scripts_dir,
            index_offset=offset,
            timeout=timeout,
        )
        summary["new_findings"].extend(result["findings"])
        summary["verified_blocking"].extend(result["verified_blocking"])
        summary["pending_blocking"].extend(result["pending_blocking"])
        summary["false_positives"].extend(result["false_positives"])
        summary["rejected"].extend(result["rejected"])
        slot = summary["by_reviewer"].setdefault(
            reviewer, {"total": 0, "blocking": 0, "pending": 0, "false_positives": 0, "rejected": 0}
        )
        slot["total"] += len(result["findings"])
        slot["blocking"] += len(result["verified_blocking"]) + len(result["pending_blocking"])
        slot["pending"] += len(result["pending_blocking"])
        slot["false_positives"] += len(result["false_positives"])
        slot["rejected"] += result["rejected_count"]
    state.known_findings = sorted(known)
    summary["blocking_count"] = len(summary["verified_blocking"]) + len(summary["pending_blocking"])
    summary["new_count"] = len(summary["new_findings"])
    summary["rejected_count"] = len(summary["rejected"])
    summary["error_count"] = len(summary["errors"])
    return summary


def _trailing_no_new_rounds(state: ReviewLoopState) -> int:
    """从账本尾部数连续 new_count=0 的轮数。"""
    streak = 0
    for payload in reversed(state.rounds):
        if payload.get("new_count", 1) == 0:
            streak += 1
        else:
            break
    return streak


def _decide_convergence(
    state: ReviewLoopState,
    blocking_count: int,
    rejected_count: int = 0,
    error_count: int = 0,
) -> tuple[bool, str]:
    """收敛判定:无阻断 / 连续无新 finding / 达到预算。

    有非法 finding（schema 校验失败被跳过）或评审文件无法解析（坏 JSON）时本轮不算收敛——
    评审输入不完整，把"全被拒绝/没读到"当成"无阻断"会假收敛。
    ``blocking_count`` 含历史结转的未修阻断项与证据不可用的待复验项。
    """
    if rejected_count:
        return False, f"存在 {rejected_count} 条非法 finding，本轮不判定收敛"
    if error_count:
        return False, f"存在 {error_count} 个评审文件无法解析，本轮不判定收敛"
    if blocking_count == 0:
        return True, "无 BLOCK/MAJOR 阻断项"
    reason = f"仍有 {blocking_count} 项 BLOCK/MAJOR 阻断项未解决"
    # P0-05：预算耗尽/连续无新 finding 只表示“停止”，绝不等于收敛。
    streak = _trailing_no_new_rounds(state)
    if streak >= state.max_no_new_rounds:
        return False, f"连续 {state.max_no_new_rounds} 轮无新 finding，停止自动循环（{reason}，需人工介入）"
    if len(state.rounds) >= state.max_rounds:
        return False, f"达到迭代预算({state.max_rounds} 轮)，停止自动循环（{reason}，需人工介入）"
    return False, reason


def _budget_stopped(state: ReviewLoopState, blocking_count: int) -> bool:
    """预算/连续无新 finding 只触发 stopped_for_human，不是 converged。"""
    if blocking_count <= 0:
        return False
    return (
        _trailing_no_new_rounds(state) >= state.max_no_new_rounds
        or len(state.rounds) >= state.max_rounds
    )


def _load_round_findings(path: Path) -> list[dict[str, Any]]:
    """读取 ``record --findings``：adjudicate CLI 的输出（含 findings 数组）或裸 findings 数组。"""
    payload = json.loads(read_text(path))
    items = payload.get("findings") if isinstance(payload, dict) else payload
    if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
        raise ValueError(f"findings 文件既不是 adjudicate 输出也不是 finding 数组: {path}")
    return items


def record_and_converge(
    state: ReviewLoopState,
    round_no: int,
    blocking_count: int,
    new_count: int,
    verify_report: dict[str, Any] | None = None,
    fixes: list[dict[str, Any]] | None = None,
    rejected_count: int = 0,
    error_count: int = 0,
    carried_blocking: int = 0,
    findings: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """写入一轮记录并更新收敛状态,返回收敛结果。

    ``blocking_count`` 应为"结转 + 本轮"的合计；``carried_blocking`` 单独记账以便审计。
    ``findings`` 是本轮裁决后的 finding（含 evidence_status/fix_status），写进账本后才会被
    下一轮结转与 ``reverify`` 复验——只记数字不记 finding，未修阻断项就无从追踪。
    """
    round_payload: dict[str, Any] = {
        "blocking_count": blocking_count,
        "carried_blocking_count": carried_blocking,
        "new_count": new_count,
        "findings": findings or [],
        "verify": verify_report,
        "fixes": fixes or [],
        "rejected_count": rejected_count,
        "error_count": error_count,
    }
    record_round(state, round_no, round_payload)
    converged, reason = _decide_convergence(state, blocking_count, rejected_count, error_count)
    stopped = _budget_stopped(state, blocking_count)
    state.converged = converged
    state.status = "converged" if converged else ("stopped_for_human" if stopped else "running")
    state.converge_reason = reason
    return {
        "converged": converged,
        "stopped": stopped,
        "needs_human": stopped or (blocking_count > 0 and not converged),
        "status": state.status,
        "reason": reason,
    }


def run_reverify(
    workspace: Path,
    state: ReviewLoopState,
    scripts_dir: Path | str | None = None,
    timeout: int = DEFAULT_EVIDENCE_TIMEOUT,
) -> list[dict[str, Any]]:
    """复验所有可复验的 OPEN finding,证据翻转即标记 FIXED。"""
    known = set(state.known_findings)
    resolved = reverify_open(state.rounds, workspace, known, scripts_dir=scripts_dir, timeout=timeout)
    state.known_findings = sorted(known)
    return resolved


def _load_or_create_state(workspace: Path, problem_id: str) -> ReviewLoopState:
    """加载既有账本;不存在则新建。"""
    path = state_path_for(workspace)
    if path.is_file():
        return load_state(path)
    return new_state(problem_id=problem_id)


# ─── CLI 子命令 ────────────────────────────────────────────────

def _cmd_init(args: argparse.Namespace, root: Path) -> int:
    """初始化账本；已存在时拒绝覆盖，除非 --force。"""
    workspace = resolve_workspace(root, args.problem)
    path = state_path_for(workspace)
    existed = path.is_file()
    if existed and not args.force:
        print_json(
            {
                "error": f"账本已存在，拒绝覆盖: {path}",
                "hint": "如需重建请加 --force（会清空既有轮次与 known_findings）",
                "converged": False,
            }
        )
        return EXIT_FAIL
    state = new_state(
        problem_id=args.problem,
        max_rounds=args.rounds,
        max_no_new_rounds=args.max_no_new,
    )
    state.status = "running"
    save_state(state, path)
    print_json({"state": str(path), "converged": False, "status": state.status, "forced": existed and bool(args.force)})
    return EXIT_OK


def _cmd_round(args: argparse.Namespace, root: Path) -> int:
    """汇总一批评审 finding，并把本轮摘要写回账本。"""
    workspace = resolve_workspace(root, args.problem)
    state = _load_or_create_state(workspace, args.problem)
    findings_dir = _resolve_findings_dir(workspace, root, args.in_dir)
    if not findings_dir.is_dir():
        print_json({"error": f"findings 目录不存在: {findings_dir}"})
        return EXIT_INPUT
    # 先取历史未修阻断项（不含本轮），再加本轮新证实/待复验项
    carried = open_blocking(state, before_round=args.round)
    summary = run_round(
        workspace,
        findings_dir,
        state,
        args.round,
        scripts_dir=args.scripts_dir,
        timeout=args.evidence_timeout,
    )
    total_blocking = len(carried) + summary["blocking_count"]
    record_round(
        state,
        args.round,
        {
            "blocking_count": total_blocking,
            "carried_blocking_count": len(carried),
            "carried_blocking": sorted({str(item.get("finding_id", "")) for item in carried}),
            "round_blocking_count": summary["blocking_count"],
            "new_count": summary["new_count"],
            "findings": summary["new_findings"],
            "false_positives": summary["false_positives"],
            "pending_blocking": [
                {key: item.get(key) for key in ("finding_id", "severity", "claim", "evidence_detail")}
                for item in summary["pending_blocking"]
            ],
            "rejected": summary["rejected"],
            "rejected_count": summary["rejected_count"],
            "errors": summary["errors"],
            "error_count": summary["error_count"],
            "by_reviewer": summary["by_reviewer"],
        },
    )
    converged, reason = _decide_convergence(
        state, total_blocking, summary["rejected_count"], summary["error_count"]
    )
    stopped = _budget_stopped(state, total_blocking)
    state.converged = converged
    state.status = "converged" if converged else ("stopped_for_human" if stopped else "running")
    state.converge_reason = reason
    save_state(state, state_path_for(workspace))
    summary["blocking_count"] = total_blocking
    summary["carried_blocking_count"] = len(carried)
    summary["round_blocking_count"] = len(summary["verified_blocking"]) + len(summary["pending_blocking"])
    summary["pending_blocking_count"] = len(summary["pending_blocking"])
    summary["converged"] = converged
    summary["stopped"] = stopped
    summary["status"] = state.status
    summary["converge_reason"] = reason
    summary["needs_human"] = bool(stopped or total_blocking)
    summary["rounds_recorded"] = len(state.rounds)
    print_json(summary)
    return EXIT_OK


def _cmd_record(args: argparse.Namespace, root: Path) -> int:
    workspace = resolve_workspace(root, args.problem)
    state = _load_or_create_state(workspace, args.problem)
    verify_report = json.loads(args.verify) if args.verify else None
    fixes = json.loads(args.fixes) if args.fixes else None
    findings = _load_round_findings(Path(args.findings)) if args.findings else []
    carried = len(open_blocking(state, before_round=args.round))
    result = record_and_converge(
        state,
        round_no=args.round,
        blocking_count=carried + max(args.blocking, 0),
        new_count=max(args.new, 0),
        verify_report=verify_report,
        fixes=fixes,
        rejected_count=max(args.rejected, 0),
        error_count=max(args.errors, 0),
        carried_blocking=carried,
        findings=findings,
    )
    save_state(state, state_path_for(workspace))
    result["carried_blocking_count"] = carried
    print_json(result)
    return EXIT_OK


def _cmd_verify(args: argparse.Namespace, root: Path) -> int:
    """跑确定性验证门；退出码与 verify_all 一致（0 通过 / 1 不通过 / 2 输入错误 / 3 未能验证）。"""
    try:
        # 与 verify_all CLI 同一套解析/校验：未知检查项直接报输入错误，而不是被静默忽略
        soft = _parse_soft(args.soft)
        allow_missing = _parse_check_list(args.allow_missing, "--allow-missing")
        report = verify_all(
            root,
            args.problem,
            soft=soft,
            allow_missing=allow_missing,
            soft_reason=args.soft_reason,
            scripts_dir=args.scripts_dir,
            thresholds_path=args.thresholds,
        )
    except ValueError as error:
        print_json({"error": str(error), "all_pass": False})
        return EXIT_INPUT
    print_json(report)
    return exit_code_for(report)


def _cmd_reverify(args: argparse.Namespace, root: Path) -> int:
    workspace = resolve_workspace(root, args.problem)
    state = _load_or_create_state(workspace, args.problem)
    resolved = run_reverify(workspace, state, scripts_dir=args.scripts_dir, timeout=args.evidence_timeout)
    save_state(state, state_path_for(workspace))
    remaining = len(open_blocking(state))
    print_json(
        {
            "resolved": len(resolved),
            "findings": resolved,
            "open_blocking": remaining,
        }
    )
    return EXIT_OK


def _cmd_finalize(args: argparse.Namespace, root: Path) -> int:
    """记录终审报告路径到账本。

    账本尚未收敛时拒绝登记（终审只能在循环收敛后进行）；确需人工强制终审加 ``--force``，
    此时如实保留 ``converged`` 的真实值，不把账本伪标成已收敛。
    """
    workspace = resolve_workspace(root, args.problem)
    state = _load_or_create_state(workspace, args.problem)
    open_items = open_blocking(state)
    last_round = state.rounds[-1] if state.rounds else {}
    rejected = int(last_round.get("rejected_count", 0) or 0)
    errors = int(last_round.get("error_count", 0) or 0)
    clean = state.converged and not open_items and rejected == 0 and errors == 0
    if not clean:
        print_json(
            {
                "error": "未收敛，需人工介入；拒绝登记终审报告",
                "converge_reason": state.converge_reason,
                "status": state.status,
                "open_blocking": len(open_items),
                "rejected_count": rejected,
                "error_count": errors,
                "converged": False,
            }
        )
        return 3
    state.final_report = args.report
    state.status = "converged"
    save_state(state, state_path_for(workspace))
    print_json({"final_report": state.final_report, "converged": True, "forced": False, "status": state.status})
    return EXIT_OK


def _cmd_status(args: argparse.Namespace, root: Path) -> int:
    workspace = resolve_workspace(root, args.problem)
    state = _load_or_create_state(workspace, args.problem)
    print_json(
        {
            "problem": state.problem_id,
            "rounds_done": len(state.rounds),
            "rounds": [item.get("round") for item in state.rounds],
            "known_findings": len(state.known_findings),
            "open_blocking": len(open_blocking(state)),
            "converged": state.converged,
            "status": state.status,
            "converge_reason": state.converge_reason,
            "final_report": state.final_report,
        }
    )
    return EXIT_OK


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="评审循环确定性控制器",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="退出码: 0 成功 / 1 门禁不通过或操作被拒绝 / 2 输入或环境错误 / 3 有检查项未能验证(verify)。",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    def add_common(sub: argparse.ArgumentParser) -> None:
        sub.add_argument("problem", help="赛题工作区,如 2026A")
        sub.add_argument("--root", default=".", help="项目根目录(默认当前目录)")
        sub.add_argument("--scripts-dir", default=None, help="证据脚本目录(默认随包 scripts/；显式指定视为可信覆盖)")
        sub.add_argument("--thresholds", default=None, help="thresholds.json 路径(默认按约定查找)")
        sub.add_argument(
            "--evidence-timeout",
            type=int,
            default=DEFAULT_EVIDENCE_TIMEOUT,
            help=f"单条证据命令超时秒数(默认 {DEFAULT_EVIDENCE_TIMEOUT})",
        )

    init_parser = subparsers.add_parser("init", help="初始化状态账本（已存在需 --force）")
    add_common(init_parser)
    init_parser.add_argument("--rounds", type=int, default=3)
    init_parser.add_argument("--max-no-new", type=int, default=2)
    init_parser.add_argument("--force", action="store_true", help="覆盖已存在的账本")

    round_parser = subparsers.add_parser("round", help="汇总一批评审 finding")
    add_common(round_parser)
    round_parser.add_argument("--in-dir", required=True, help="findings JSON 目录(先按赛题工作区、再按项目根解析)")

    round_parser.add_argument("--round", type=int, required=True)

    record_parser = subparsers.add_parser("record", help="记录一轮并判定收敛")
    add_common(record_parser)
    record_parser.add_argument("--round", type=int, required=True)
    record_parser.add_argument("--blocking", type=int, default=0, help="本轮阻断数(已证实 + 证据不可用)")
    record_parser.add_argument("--new", type=int, default=0)
    record_parser.add_argument("--rejected", type=int, default=0, help="本轮非法 finding 数")
    record_parser.add_argument("--errors", type=int, default=0, help="本轮无法解析的评审文件数")
    record_parser.add_argument("--verify", help="verify_all 结果 JSON 字符串")
    record_parser.add_argument("--fixes", help="本轮修复清单 JSON 字符串")
    record_parser.add_argument(
        "--findings",
        help="adjudicate 输出 JSON（或 finding 数组）路径：写入账本，供下一轮结转与 reverify 复验；不传则本轮只有计数、没有可追踪的 finding",
    )

    verify_parser = subparsers.add_parser("verify", help="运行确定性验证门")
    add_common(verify_parser)
    verify_parser.add_argument(
        "--soft",
        action="append",
        default=[],
        metavar="CHECK",
        help="降级为 WARN 的检查项(可重复): compile/code/format/placeholder/figures/ai_taste/numbers/consistency；降级不等于通过，退出码仍为 3",
    )
    verify_parser.add_argument(
        "--soft-reason",
        default="",
        help="--soft 的理由（写入 verify 报告）",
    )
    verify_parser.add_argument(
        "--allow-missing",
        action="append",
        default=[],
        metavar="CHECK",
        help="显式豁免必备产物缺失(可重复)",
    )

    reverify_parser = subparsers.add_parser("reverify", help="复验 OPEN findings")
    add_common(reverify_parser)

    status_parser = subparsers.add_parser("status", help="查看账本摘要")
    add_common(status_parser)

    finalize_parser = subparsers.add_parser("finalize", help="记录终审报告路径")
    add_common(finalize_parser)
    finalize_parser.add_argument("--report", required=True, help="终审报告路径")
    finalize_parser.add_argument("--force", action="store_true", help="账本未收敛时仍强制登记终审报告")

    return parser


def main() -> None:
    """CLI 入口。--root 默认当前目录(通常即项目根)。"""
    args = _build_parser().parse_args()
    repo_root = Path(args.root).resolve()
    dispatch = {
        "init": _cmd_init,
        "round": _cmd_round,
        "record": _cmd_record,
        "verify": _cmd_verify,
        "reverify": _cmd_reverify,
        "status": _cmd_status,
        "finalize": _cmd_finalize,
    }
    try:
        exit_code = dispatch[args.command](args, repo_root)
    except (ValueError, OSError, json.JSONDecodeError) as error:
        print_json({"error": str(error)})
        sys.exit(EXIT_INPUT)
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
