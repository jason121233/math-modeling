# -*- coding: utf-8 -*-
"""Q1–Q4 跨表链式校验：枚举、主键、取值范围、单位口径。"""
from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import Any

from .common import read_text


def _read_csv(path: Path) -> tuple[list[str], list[list[str]]]:
    text = read_text(path)
    rows = list(csv.reader(text.splitlines()))
    if not rows:
        return [], []
    return [cell.strip() for cell in rows[0]], rows[1:]


def _column(header: list[str], aliases: tuple[str, ...]) -> int | None:
    """列名子串匹配，并去掉单位后缀：距离(m) → 距离。"""
    normalized = [
        re.sub(r"（[^）]*）|\([^)]*\)|\[[^]]*\]|（|）", "", cell).lower().replace("_", "").replace("-", "").strip()
        for cell in header
    ]
    for alias in aliases:
        key = alias.lower().replace("_", "").replace("-", "").strip()
        if not key:
            continue
        if key in normalized:
            return normalized.index(key)
        for index, cell in enumerate(normalized):
            if len(key) >= 2 and key in cell:
                return index
    return None


def _values(table: tuple[list[str], list[list[str]]], aliases: tuple[str, ...]) -> list[str]:
    header, rows = table
    index = _column(header, aliases)
    if index is None:
        return []
    return [row[index].strip() for row in rows if index < len(row) and row[index].strip()]


def _number(value: str) -> float | None:
    text = value.strip()
    percent = text.endswith("%") or text.endswith("％")
    text = text.rstrip("%％").strip()
    try:
        number = float(text)
    except ValueError:
        return None
    if percent:
        number /= 100.0
    return number if number == number and abs(number) != float("inf") else None


def check_chain(workspace: Path) -> dict[str, Any]:
    result_dir = workspace / "求解"
    paths = sorted(result_dir.rglob("结果/*.csv")) if result_dir.is_dir() else []
    if not paths:
        return {"id": "chain", "status": "SKIP", "detail": "无 求解/**/结果/*.csv"}
    tables: dict[str, tuple[list[str], list[list[str]]]] = {}
    errors: list[str] = []
    for path in paths:
        try:
            tables[path.name] = _read_csv(path)
        except OSError as error:
            errors.append(f"{path.name}: {error}")
    issues: list[str] = list(errors)

    call_values: set[str] = set()
    for name, table in tables.items():
        values = {value.lower() for value in _values(table, ("call_type", "叫声类型", "type"))}
        if values:
            call_values |= values
    if call_values and len(call_values) < 3:
        issues.append(f"call_type 枚举不足 3 类: {sorted(call_values)}")
    if not call_values:
        issues.append("缺 call_type 枚举（Q1/Q2 无法对齐）")

    trial_sets: dict[str, set[str]] = {}
    for name, table in tables.items():
        trials = set(_values(table, ("trial_id", "trialid", "trial", "个体id")))
        if trials:
            trial_sets[name] = trials
    if len(trial_sets) >= 2:
        common = set.intersection(*trial_sets.values())
        if not common:
            issues.append("多张表的 trial/个体主键无交集: " + ", ".join(sorted(trial_sets)))
    elif len(trial_sets) == 1:
        issues.append("只有一张表带 trial/个体主键，无法做跨表链校验")

    ranges = {
        "fidelity": (("fidelity", "保真度", "composite"), 0.0, 1.0),
        "threshold": (("threshold", "阈值"), 0.0, 1.0),
        "effectiveness": (("effectiveness_index", "effectiveness", "有效性", "指数"), 0.0, 1.0),
        "distance": (("distance", "距离"), 0.0, None),
        "radius": (("communication_radius", "radius", "半径"), 0.0, None),
    }
    for label, (aliases, low, high) in ranges.items():
        for name, table in tables.items():
            values = [_number(value) for value in _values(table, aliases)]
            for value in values:
                if value is None:
                    issues.append(f"{name}.{label} 含非数值")
                    break
                if low is not None and value < low:
                    issues.append(f"{name}.{label}={value:g} < {low:g}")
                    break
                if high is not None and value > high:
                    issues.append(f"{name}.{label}={value:g} > {high:g}")
                    break

    status = "FAIL" if issues else "PASS"
    detail = f"表 {len(tables)} 张；call_type={sorted(call_values)}；主键表={len(trial_sets)}"
    if issues:
        detail += "；" + "；".join(issues[:5])
    return {"id": "chain", "status": status, "detail": detail, "issues": issues}
