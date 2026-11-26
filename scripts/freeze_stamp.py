# -*- coding: utf-8 -*-
"""为 冻结数字.json 补全来源哈希与 CSV 行号。

用法:
  python3 scripts/freeze_stamp.py 2026C --root benchmarks/apmcm/fixtures/minimal-ok
  python3 scripts/freeze_stamp.py 2026C --root <工作区> --check
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from review_loop.common import EXIT_FAIL, EXIT_INPUT, EXIT_OK, print_json, read_text  # noqa: E402

number_re = re.compile(r"-?\d+(?:\.\d+)?")


def _find_workspace(root: Path, problem: str) -> Path:
    root = root.expanduser().resolve()
    direct = root / problem
    if direct.is_dir():
        return direct
    return root


def _float(raw: Any) -> float | None:
    if isinstance(raw, bool) or raw is None:
        return None
    if isinstance(raw, (int, float)):
        return float(raw)
    text = str(raw).strip().replace("%", "").replace("％", "").replace(",", "")
    try:
        return float(text)
    except ValueError:
        return None


def _rows(path: Path) -> list[list[str]]:
    try:
        with path.open(encoding="utf-8-sig", newline="") as handle:
            return list(csv.reader(handle))
    except (OSError, UnicodeError, csv.Error):
        return []


def _locate_csv(path: Path, value: float, key: str) -> tuple[int, str] | None:
    rows = _rows(path)
    if len(rows) < 2:
        return None
    header = [cell.strip() for cell in rows[0]]
    normalized = re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", key.lower())
    preferred = [
        index
        for index, cell in enumerate(header)
        if normalized and normalized in re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", cell.lower())
    ]
    for row_index, row in enumerate(rows[1:], start=1):
        values = [(index, _float(cell), cell) for index, cell in enumerate(row)]
        for index, number, _raw in values:
            if number is not None and abs(number - value) <= 1e-9 and (index in preferred or not preferred):
                return row_index, header[index] if index < len(header) else str(index)
    return None


def _locate_json(path: Path, value: float) -> bool:
    def walk(node: Any) -> bool:
        number = _float(node)
        if number is not None and abs(number - value) <= 1e-9:
            return True
        if isinstance(node, dict):
            return any(walk(child) for child in node.values())
        if isinstance(node, list):
            return any(walk(child) for child in node)
        return False

    try:
        return walk(json.loads(read_text(path)))
    except (OSError, ValueError):
        return False


def stamp(workspace: Path, check_only: bool) -> dict[str, Any]:
    files = sorted((workspace / "求解").rglob("结果/冻结数字.json"))
    if not files:
        return {"status": "FAIL", "detail": "未找到 求解/**/结果/冻结数字.json", "files": []}
    issues: list[str] = []
    changed = 0
    for path in files:
        try:
            payload = json.loads(read_text(path))
        except (OSError, ValueError) as error:
            issues.append(f"{path}: 不可解析: {error}")
            continue
        if not isinstance(payload, dict):
            issues.append(f"{path}: 顶层必须是对象")
            continue
        for key, entry in payload.items():
            if not isinstance(entry, dict):
                payload[key] = {"值": entry}
                entry = payload[key]
            raw_value = entry.get("值", entry.get("value"))
            value = _float(raw_value)
            if value is None:
                issues.append(f"{path}:{key}: 缺少数值")
                continue
            source = str(entry.get("来源") or entry.get("source") or "").strip()
            if not source:
                issues.append(f"{path}:{key}: 缺来源")
                continue
            source_path = (workspace / source).resolve()
            try:
                source_path.relative_to(workspace.resolve())
            except ValueError:
                issues.append(f"{path}:{key}: 来源越界 {source}")
                continue
            if not source_path.is_file():
                issues.append(f"{path}:{key}: 来源不存在 {source}")
                continue
            if "结果" not in source_path.parts or source_path.suffix.lower() not in {".csv", ".json"}:
                issues.append(f"{path}:{key}: 来源必须是 求解/**/结果/*.csv|*.json")
                continue
            digest = hashlib.sha256(source_path.read_bytes()).hexdigest()
            row = None
            column = None
            if source_path.suffix.lower() == ".csv":
                located = _locate_csv(source_path, value, str(entry.get("sourceKey") or key))
                if located is None:
                    issues.append(f"{path}:{key}: CSV 中找不到同值 {value:g}")
                    continue
                row, column = located
            elif not _locate_json(source_path, value):
                issues.append(f"{path}:{key}: JSON 中找不到同值 {value:g}")
                continue
            updates = {"来源": source, "source_sha256": digest, "sourceKey": column or entry.get("sourceKey")}
            if row is not None:
                updates["sourceRow"] = row
            if not check_only:
                entry.update(updates)
                changed += 1
        if not check_only:
            path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    status = "PASS" if not issues else "FAIL"
    return {
        "status": status,
        "detail": f"冻结文件 {len(files)} 个；{'校验' if check_only else '补全'} {changed} 条" + (f"；问题 {len(issues)} 处" if issues else ""),
        "files": [path.relative_to(workspace).as_posix() for path in files],
        "issues": issues,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("problem")
    parser.add_argument("--root", default=".")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    workspace = _find_workspace(Path(args.root), args.problem)
    if not workspace.is_dir():
        print(f"工作区不存在: {workspace}", file=sys.stderr)
        return EXIT_INPUT
    report = stamp(workspace, args.check)
    if args.json:
        print_json(report)
    else:
        print(f"{report['status']}: {report['detail']}")
        for issue in report.get("issues", []):
            print(f"  - {issue}")
    return EXIT_OK if report["status"] == "PASS" else EXIT_FAIL


if __name__ == "__main__":
    raise SystemExit(main())
