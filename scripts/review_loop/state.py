"""评审循环状态账本读写。

账本落在 <题号>/审稿结果/review-loop-state.json,记录每轮 findings、
修复、验证结果与收敛原因,供审计与回溯。字段命名与 findings_schema 对齐。

v0.7.0 修复: ``record_round`` 幂等 upsert（同一轮重跑覆盖而非追加，
避免 rounds 变成 [1,1] 把收敛判定带偏），并校验新轮次严格递增。

v0.7.4: 账本读写改用 ``common.read_text``（兼容带 BOM / 非 UTF-8 的手工编辑账本），
``save_state`` 仍统一写 UTF-8 + LF。
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

_SCRIPTS_DIR = Path(__file__).resolve().parent.parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from review_loop.common import EXIT_INPUT, EXIT_OK, print_json, read_text, setup_stdio  # noqa: E402

setup_stdio()

STATE_FILENAME = "review-loop-state.json"


@dataclass
class ReviewLoopState:
    """一轮评审闭环的持久状态。"""

    problem_id: str
    max_rounds: int = 3
    max_no_new_rounds: int = 2
    rounds: list[dict[str, Any]] = field(default_factory=list)
    known_findings: list[str] = field(default_factory=list)
    converged: bool = False
    status: str = "running"
    converge_reason: str | None = None
    final_report: str | None = None
    schema_version: str = "1.0"
    updated_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        """导出可序列化字典,刷新时间戳。"""
        payload = asdict(self)
        payload["updated_at"] = datetime.now().isoformat(timespec="seconds")
        return payload


def new_state(
    problem_id: str, max_rounds: int = 3, max_no_new_rounds: int = 2
) -> ReviewLoopState:
    """创建空的循环状态。"""
    return ReviewLoopState(
        problem_id=problem_id,
        max_rounds=max_rounds,
        max_no_new_rounds=max_no_new_rounds,
        updated_at=datetime.now().isoformat(timespec="seconds"),
    )


def load_state(path: Path) -> ReviewLoopState:
    """读取账本;字段缺失时回退默认值,便于手工改本。"""
    data = json.loads(read_text(path))
    return ReviewLoopState(
        problem_id=str(data.get("problem_id", "")),
        max_rounds=int(data.get("max_rounds", 3)),
        max_no_new_rounds=int(data.get("max_no_new_rounds", 2)),
        rounds=list(data.get("rounds", [])),
        known_findings=[str(item) for item in data.get("known_findings", [])],
        converged=bool(data.get("converged", False)),
        status=str(data.get("status", "converged" if data.get("converged") else "running")),
        converge_reason=data.get("converge_reason"),
        final_report=data.get("final_report"),
        schema_version=str(data.get("schema_version", "1.0")),
        updated_at=str(data.get("updated_at", "")),
    )


def save_state(state: ReviewLoopState, path: Path) -> Path:
    """原子写入账本(tmp + replace),避免并发读到半写文件；统一 LF。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    tmp_path.write_text(
        json.dumps(state.to_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
        newline="\n",
    )
    tmp_path.replace(path)
    return path


def record_round(state: ReviewLoopState, round_no: int, payload: dict[str, Any]) -> None:
    """幂等记录一轮：同 round 覆盖原记录，新 round 必须严格递增。

    - 同一轮重跑（例如 findings 修正后重放）不会产生 [1,1]，而是原地覆盖；
    - 新轮次必须大于账本中已有的最大轮次，否则抛 ValueError（防乱序写账）。
    """
    if not isinstance(round_no, int) or isinstance(round_no, bool) or round_no < 1:
        raise ValueError(f"非法轮次: {round_no!r}（必须为正整数）")
    payload = dict(payload)
    payload.pop("round", None)
    entry = {"round": round_no, **payload}

    existing_index = next(
        (index for index, item in enumerate(state.rounds) if item.get("round") == round_no),
        None,
    )
    if existing_index is not None:
        state.rounds[existing_index] = entry
    else:
        last_round = max((int(item.get("round", 0)) for item in state.rounds), default=0)
        if round_no <= last_round:
            raise ValueError(
                f"轮次必须严格递增: 新轮次 {round_no} <= 已有最大轮次 {last_round}"
            )
        state.rounds.append(entry)
    state.updated_at = datetime.now().isoformat(timespec="seconds")


def state_path_for(problem_dir: Path) -> Path:
    """按项目约定定位账本路径:<题号>/审稿结果/review-loop-state.json。"""
    return Path(problem_dir) / "审稿结果" / STATE_FILENAME


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="评审循环账本查看/校验",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="退出码: 0 正常 / 1 账本轮次不合法 / 2 输入错误。",
    )
    parser.add_argument("--show", metavar="STATE", help="打印账本 JSON")
    parser.add_argument("--json", action="store_true", help="输出 JSON(默认行为)")
    parser.epilog = ((parser.epilog or "") + "\n" +
                     "统一退出码: 0 通过 / 1 不通过 / 2 输入或环境错误 / 3 跳过（缺依赖，仅部分脚本使用）").strip()
    return parser


def main() -> None:
    """CLI 入口：打印账本并校验轮次严格递增。"""
    args = _build_parser().parse_args()
    if not args.show:
        _build_parser().print_help()
        sys.exit(EXIT_INPUT)
    path = Path(args.show)
    if not path.is_file():
        print_json({"error": f"账本不存在: {path}"})
        sys.exit(EXIT_INPUT)
    try:
        state = load_state(path)
        rounds = [int(item.get("round", 0)) for item in state.rounds]
        increasing = all(later > earlier for earlier, later in zip(rounds, rounds[1:]))
        payload = state.to_dict()
        payload["rounds_monotonic"] = increasing
    except (OSError, ValueError, TypeError) as error:
        print_json({"error": str(error)})
        sys.exit(EXIT_INPUT)
    print_json(payload)
    sys.exit(EXIT_OK if increasing else 1)


if __name__ == "__main__":
    main()
