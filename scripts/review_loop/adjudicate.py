"""裁决层 — 校验、去重、证据门禁、分级、指派 fixer。

把多个评审视角的原始 finding 规范化后:
1. 按 findings_schema.json 校验（必填字段/枚举/fixer 白名单），非法项报错并跳过；
2. 去重(同指纹只计一次,跨轮跟踪);
3. 对 BLOCK/MAJOR 执行证据门禁(先白名单校验命令,真跑);
4. 按证据结果分级:
   - ``PASS``（退出码 == ``evidence_expect_exit``，claim 成立）→ 保留原严重程度，进入 verified_blocking;
   - ``FAIL``（退出码 == 证伪码，claim 被证伪）→ 误报，降为 NOTE;
   - ``UNAVAILABLE``（超时 / 退出码 2、3、负数 / git 安全拒绝）→ **保留原严重程度**，
     进入 pending_blocking——没验证成不等于没问题，既不降档也不允许静默收敛;
   - ``REJECTED``（命令不在白名单）→ 降一档（命令不可执行 = 无法证实，不能继续当阻断项），
     学术诚信类转人工。

证据退出码约定: 默认"退出码 0 = claim 成立、1 = 证伪"；门禁类脚本
（check_*.py / verify_all / gates 等，0=通过、非 0=问题存在）必须写
``"evidence_expect_exit": 1``，否则真问题会被当成误报降级。
其余退出码与超时一律 UNAVAILABLE。

退出码（CLI）: 0 正常裁决 / 2 输入错误。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

# 直接运行本脚本时,scripts/ 不在 sys.path,先引导以便导入 review_loop 包
_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT / "scripts"))

from review_loop.common import (  # noqa: E402
    EXIT_INPUT,
    EXIT_OK,
    print_json,
    read_text,
    setup_stdio,
)
from review_loop.evidence import run_evidence, validate_command  # noqa: E402
from review_loop.schema import (  # noqa: E402
    BLOCKING_RULES,
    CATEGORIES,
    CATEGORY_FIXER,
    DEFAULT_FIXER,
    FIXERS,
    SEVERITIES,
    coerce_finding,
    validate_finding,
)

setup_stdio()

# 单条证据命令的默认超时（秒）；门禁类脚本（如 check_figures）可能较慢，可按需调大
DEFAULT_EVIDENCE_TIMEOUT = 120

# 证据命令被白名单拒绝时按严重程度降一档
_DOWNGRADE: dict[str, str] = {
    "BLOCK": "MAJOR",
    "MAJOR": "MINOR",
    "MINOR": "NOTE",
    "NOTE": "NOTE",
}

# 可复验的证据状态：尚未执行(PENDING)、已证实(PASS)、上次不可用(UNAVAILABLE)
_REVERIFIABLE = frozenset({"PENDING", "PASS", "UNAVAILABLE"})


def normalize_finding(
    raw: dict[str, Any], reviewer: str, round_no: int, index: int
) -> dict[str, Any]:
    """补默认字段、约束取值,产出标准 finding 字典（调用前应已通过校验）。"""
    coerced = coerce_finding(raw)
    category = coerced.get("category", "其他")
    if category not in CATEGORIES:
        category = "其他"
    severity = coerced.get("severity", "NOTE")
    if severity not in SEVERITIES:
        severity = "NOTE"
    blocking_rule = coerced.get("blocking_rule")
    if blocking_rule not in BLOCKING_RULES:
        blocking_rule = None
    fixer = coerced.get("fixer") or CATEGORY_FIXER.get(category, DEFAULT_FIXER)
    if fixer not in FIXERS:
        fixer = CATEGORY_FIXER.get(category, DEFAULT_FIXER)
    return {
        "finding_id": f"R{round_no}-{reviewer}-{index:02d}",
        "round": round_no,
        "reviewer": reviewer,
        "category": category,
        "severity": severity,
        "blocking_rule": blocking_rule,
        "claim": str(coerced.get("claim", "")),
        "file": str(coerced.get("file", "")),
        "line": coerced.get("line") if isinstance(coerced.get("line"), int) else None,
        "location": str(coerced.get("location", "")),
        "evidence": str(coerced.get("evidence", "")),
        "evidence_command": str(coerced.get("evidence_command", "")),
        "evidence_expect_exit": 1 if coerced.get("evidence_expect_exit") == 1 else 0,
        "expected": str(coerced.get("expected", "")),
        "fixer": fixer,
        "fix_status": "OPEN",
        "evidence_status": "PENDING",
        "evidence_detail": "",
        "created_round": round_no,
        "resolved_round": None,
    }


def fingerprint_of(finding: dict[str, Any]) -> str:
    """同一问题的稳定指纹:类别 + 位置 + 归一化 claim 前 60 字。"""
    claim = re.sub(r"\s+", "", str(finding.get("claim", "")))[:60]
    key = json.dumps(
        [finding.get("category", ""), finding.get("location", ""), claim],
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def _apply_evidence_gate(
    finding: dict[str, Any],
    workspace: Path,
    scripts_dir: Path | str | None = None,
    timeout: int = DEFAULT_EVIDENCE_TIMEOUT,
) -> dict[str, Any]:
    """BLOCK/MAJOR 必须有证据;NOTE/MINOR 免证据。"""
    if finding["severity"] in {"NOTE", "MINOR"}:
        finding["evidence_status"] = "NA"
        return finding

    # 先白名单校验，再把**已校验的 argv** 交给 evidence 执行（不再传原始字符串）
    argv, reason = validate_command(finding.get("evidence_command", ""), scripts_dir)
    if argv is None:
        finding["evidence_status"] = "REJECTED"
        finding["evidence_detail"] = f"证据命令被白名单拒绝: {reason}"
        if finding["category"] == "学术诚信":
            finding["fixer"] = "human"
        finding["severity"] = _DOWNGRADE.get(finding["severity"], "NOTE")
        return finding

    expect_exit = 1 if finding.get("evidence_expect_exit") == 1 else 0
    result = run_evidence(
        workspace, argv, timeout=timeout, scripts_dir=scripts_dir, expect_exit=expect_exit
    )
    finding["evidence_status"] = result["status"]
    finding["evidence_detail"] = result["detail"]
    if result["status"] == "PASS":
        return finding
    if result["status"] == "FAIL":
        finding["severity"] = "NOTE"  # 证据未证实 → 误报降级
        finding["evidence_detail"] = "证据未证实(误报): " + result["detail"]
        return finding
    # UNAVAILABLE（或在执行期被安全策略拒绝）：没验证成 ≠ 没问题，保留原严重程度等待复验
    finding["evidence_status"] = "UNAVAILABLE"
    if finding["category"] == "学术诚信":
        finding["fixer"] = "human"  # 学术诚信存疑升级人工核
    finding["evidence_detail"] = "证据不可用(待复验，未降级): " + result["detail"]
    return finding


def _is_blocking(item: dict[str, Any], statuses: set[str]) -> bool:
    return (
        item["severity"] in {"BLOCK", "MAJOR"}
        and item["evidence_status"] in statuses
    )


def adjudicate(
    raw_findings: list[dict[str, Any]],
    known_fingerprints: set[str],
    workspace: Path,
    reviewer: str = "review",
    round_no: int = 1,
    scripts_dir: Path | str | None = None,
    index_offset: int = 0,
    timeout: int = DEFAULT_EVIDENCE_TIMEOUT,
) -> dict[str, Any]:
    """校验 + 规范化 + 去重 + 证据门禁。known_fingerprints 传引用并原地更新。

    ``index_offset``：同一 reviewer 的 finding 编号起点（多文件共用 reviewer 名时避免 id 重复）。
    """
    findings: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    duplicate_count = 0

    for index, raw in enumerate(raw_findings, start=1 + index_offset):
        errors = validate_finding(raw)
        if errors:
            claim = str(raw.get("claim", "")) if isinstance(raw, dict) else ""
            rejected.append(
                {
                    "index": index,
                    "claim": claim[:80],
                    "errors": errors,
                }
            )
            continue
        finding = normalize_finding(raw, reviewer, round_no, index)
        fingerprint = fingerprint_of(finding)
        if fingerprint in known_fingerprints:
            duplicate_count += 1
            continue  # 历史已见或本轮重复,不重复计
        known_fingerprints.add(fingerprint)
        findings.append(_apply_evidence_gate(finding, workspace, scripts_dir, timeout))

    verified_blocking = [item for item in findings if _is_blocking(item, {"PASS", "NA"})]
    pending_blocking = [item for item in findings if _is_blocking(item, {"UNAVAILABLE"})]
    return {
        "reviewer": reviewer,
        "round": round_no,
        "findings": findings,
        "verified_blocking": verified_blocking,
        "pending_blocking": pending_blocking,
        "false_positives": [item for item in findings if item["evidence_status"] == "FAIL"],
        "rejected": rejected,
        "rejected_count": len(rejected),
        "duplicate_count": duplicate_count,
    }


def reverify_open(
    state_rounds: list[dict[str, Any]],
    workspace: Path,
    fingerprints: set[str],
    scripts_dir: Path | str | None = None,
    timeout: int = DEFAULT_EVIDENCE_TIMEOUT,
) -> list[dict[str, Any]]:
    """复验未修复的 OPEN finding:证据命令翻转为 FAIL 说明问题已消失。

    只有确认 FIXED 的 finding 才从指纹集移除；证据仍成立（命令退出码等于
    ``evidence_expect_exit``）的未修项必须保留指纹，否则下一轮会把它当"新 finding"
    重复计入（假收敛）。上次 UNAVAILABLE 的项在这里重试，结果写回 evidence_status；
    NA（免证据）/REJECTED（命令被拒）/FAIL（误报）的项没有可复验的证据命令，直接跳过。
    """
    resolved: list[dict[str, Any]] = []
    for round_payload in state_rounds:
        for finding in round_payload.get("findings", []):
            if finding.get("fix_status") != "OPEN":
                continue
            if finding.get("evidence_status") not in _REVERIFIABLE:
                continue
            expect_exit = 1 if finding.get("evidence_expect_exit") == 1 else 0
            result = run_evidence(
                workspace,
                finding.get("evidence_command", ""),
                timeout=timeout,
                scripts_dir=scripts_dir,
                expect_exit=expect_exit,
            )
            if result["status"] == "FAIL":
                finding["fix_status"] = "FIXED"
                finding["resolved_round"] = round_payload.get("round")
                finding["evidence_status"] = "FAIL"
                finding["evidence_detail"] = "复验通过: " + result["detail"]
                resolved.append(finding)
                fingerprints.discard(fingerprint_of(finding))
            else:
                # PASS：问题仍在；UNAVAILABLE：仍没验证成（保持阻断，等待下次复验）
                finding["evidence_status"] = result["status"]
                finding["evidence_detail"] = result["detail"]
    return resolved


def _load_findings(path: Path) -> list[dict[str, Any]]:
    """读取 findings JSON（支持 {findings:[...]} 与裸数组两种写法）。"""
    payload = json.loads(read_text(path))
    if isinstance(payload, dict):
        payload = payload.get("findings", [])
    if not isinstance(payload, list):
        raise ValueError(f"findings 不是数组: {path}")
    return [item for item in payload if isinstance(item, dict)]


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="评审 finding 裁决器（schema 校验 + 去重 + 证据门禁）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "非法 finding（缺必填、枚举越界、fixer 不在白名单）在 rejected 中给出可读错误并跳过。\n"
            "证据退出码: 默认 0=claim 成立、1=证伪；门禁类脚本证据须在 finding 里写 \"evidence_expect_exit\": 1。\n"
            "UNAVAILABLE（超时/退出码 2、3）保留原严重程度并计入 pending_blocking_count，不降级。\n"
            "退出码: 0 正常裁决 / 2 输入错误。"
        ),
    )
    parser.add_argument("--findings", required=True, help="findings JSON 文件")
    parser.add_argument("--workspace", default=".", help="证据命令工作目录(默认当前目录)")
    parser.add_argument("--reviewer", default="review", help="评审视角名(默认 review)")
    parser.add_argument("--round", type=int, default=1, help="轮次(默认 1)")
    parser.add_argument("--scripts-dir", default=None, help="本包 scripts/ 目录(默认自动定位；显式指定视为可信覆盖)")
    parser.add_argument("--evidence-timeout", type=int, default=DEFAULT_EVIDENCE_TIMEOUT, help="单条证据命令超时秒数(默认 120)")
    parser.add_argument("--json", action="store_true", help="输出 JSON(默认行为)")
    return parser


def main() -> None:
    """CLI 入口：对一份 findings JSON 跑完整裁决，输出 JSON。"""
    args = _build_parser().parse_args()
    path = Path(args.findings)
    if not path.is_file():
        print_json({"error": f"findings 文件不存在: {path}"})
        sys.exit(EXIT_INPUT)
    try:
        raw_findings = _load_findings(path)
    except (OSError, ValueError) as error:
        print_json({"error": str(error)})
        sys.exit(EXIT_INPUT)
    result = adjudicate(
        raw_findings,
        set(),
        Path(args.workspace).resolve(),
        reviewer=args.reviewer,
        round_no=args.round,
        scripts_dir=args.scripts_dir,
        timeout=args.evidence_timeout,
    )
    print_json(
        {
            "reviewer": result["reviewer"],
            "round": result["round"],
            "new_count": len(result["findings"]),
            "blocking_count": len(result["verified_blocking"]) + len(result["pending_blocking"]),
            "verified_blocking_count": len(result["verified_blocking"]),
            "pending_blocking_count": len(result["pending_blocking"]),
            "false_positive_count": len(result["false_positives"]),
            "rejected_count": result["rejected_count"],
            "duplicate_count": result["duplicate_count"],
            "rejected": result["rejected"],
            "findings": result["findings"],
        }
    )
    sys.exit(EXIT_OK)


if __name__ == "__main__":
    main()
