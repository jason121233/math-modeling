"""findings_schema.json 的最小校验器（标准库实现，不引入 jsonschema 依赖）。

职责:
1. 加载随包 ``findings_schema.json``（缓存），供 adjudicate/engine 真正校验；
2. ``coerce_finding()`` 把 LLM 常见写法归一化：``evidence_command`` ↔ ``evidence``、
   ``location`` ↔ ``file`` + ``line``、缺省 fixer 按 category 推导、``evidence_expect_exit``
   归一化为 0/1；
3. ``validate_finding()`` 返回可读错误列表（中文、带字段名），空列表 = 合法。

支持的 JSON Schema 子集够用即可: type（含字符串数组）、required、enum、
minLength、minimum、properties、需要时递归 items。
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

try:  # 包内导入；直接以模块方式加载时退回同级导入
    from review_loop.common import read_text
except ImportError:  # pragma: no cover - 仅供独立调试
    from common import read_text  # type: ignore[no-redef]

SCHEMA_FILENAME = "findings_schema.json"

# 枚举常量与 findings_schema.json 保持一致（tests 里有断言防漂移）
CATEGORIES: tuple[str, ...] = (
    "数学正确性", "假设合理性", "量纲一致性", "可复现性", "数值一致性",
    "代码质量", "论文表述", "格式合规", "创造性", "学术诚信", "其他",
)
SEVERITIES: tuple[str, ...] = ("BLOCK", "MAJOR", "MINOR", "NOTE")
BLOCKING_RULES: tuple[str, ...] = ("B1", "B2", "B3", "B4", "B5", "B6", "B7", "B8", "B9")
FIXERS: tuple[str, ...] = ("agent_m", "agent_e", "agent_w", "human", "none")
CATEGORY_FIXER: dict[str, str] = {
    "数学正确性": "agent_m",
    "假设合理性": "agent_m",
    "量纲一致性": "agent_m",
    "可复现性": "agent_e",
    "数值一致性": "agent_e",
    "代码质量": "agent_e",
    "论文表述": "agent_w",
    "格式合规": "agent_w",
    "创造性": "agent_w",
    "学术诚信": "human",
    "其他": "agent_w",
}
DEFAULT_FIXER = "agent_w"

_cached_schema: dict[str, Any] | None = None


def schema_path() -> Path:
    """返回随包 schema 路径（与本模块同目录）。"""
    return Path(__file__).resolve().with_name(SCHEMA_FILENAME)


def load_schema(path: Path | str | None = None) -> dict[str, Any]:
    """加载 schema（默认随包文件；显式 path 时不走缓存）。"""
    global _cached_schema
    if path is None and _cached_schema is not None:
        return _cached_schema
    target = Path(path) if path else schema_path()
    schema = json.loads(read_text(target))
    if not isinstance(schema, dict):
        raise ValueError(f"findings schema 不是 JSON 对象: {target}")
    if path is None:
        _cached_schema = schema
    return schema


def _type_ok(value: Any, expected: str) -> bool:
    """按 JSON Schema 的 type 名判断 Python 值。"""
    if expected == "null":
        return value is None
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "string":
        return isinstance(value, str)
    if expected == "array":
        return isinstance(value, list)
    if expected == "object":
        return isinstance(value, dict)
    return True


def _validate(instance: Any, schema: dict[str, Any], path: str, errors: list[str]) -> None:
    """递归校验，把可读错误追加到 errors。"""
    expected = schema.get("type")
    if expected is not None:
        options = expected if isinstance(expected, list) else [expected]
        if not any(_type_ok(instance, option) for option in options):
            errors.append(f"{path or 'finding'}: 类型应为 {'/'.join(map(str, options))}，实际 {type(instance).__name__}")
            return

    enum = schema.get("enum")
    if enum is not None and instance not in enum:
        allowed = "、".join("null" if item is None else str(item) for item in enum)
        errors.append(f"{path or 'finding'}: 取值 {instance!r} 不在枚举内（允许: {allowed}）")

    if isinstance(instance, str):
        min_length = schema.get("minLength")
        if isinstance(min_length, int) and len(instance) < min_length:
            errors.append(f"{path or 'finding'}: 长度 {len(instance)} < minLength {min_length}")

    if isinstance(instance, (int, float)) and not isinstance(instance, bool):
        minimum = schema.get("minimum")
        if isinstance(minimum, (int, float)) and instance < minimum:
            errors.append(f"{path or 'finding'}: {instance} < minimum {minimum}")

    if isinstance(instance, dict):
        for key in schema.get("required", []):
            if key not in instance:
                errors.append(f"{path + '.' if path else ''}{key}: 必填字段缺失")
        properties = schema.get("properties", {})
        for key, value in instance.items():
            if key in properties:
                _validate(value, properties[key], f"{path + '.' if path else ''}{key}", errors)

    if isinstance(instance, list):
        items = schema.get("items")
        if isinstance(items, dict):
            for index, value in enumerate(instance):
                _validate(value, items, f"{path}[{index}]", errors)


def validate_instance(instance: Any, schema: dict[str, Any] | None = None) -> list[str]:
    """校验任意实例，返回错误列表。"""
    errors: list[str] = []
    _validate(instance, schema if schema is not None else load_schema(), "", errors)
    return errors


_LOCATION_LINE = re.compile(r"^(?P<file>.+?):(?P<line>\d+)$")


def coerce_finding(raw: Any) -> dict[str, Any]:
    """把 LLM finding 归一化为 schema 期望的字段形状（不校验取值）。

    - ``evidence`` / ``evidence_command`` 互为别名，任一非空即双向补齐；
    - ``location``（"file:line" 或章节名）与 ``file`` + ``line`` 互相推导；
    - 缺 ``fixer`` 时按 category 映射默认修复角色（非法 category 不猜，留给校验报错）。
    """
    if not isinstance(raw, dict):
        return {}
    data = dict(raw)

    evidence = str(data.get("evidence") or "").strip()
    evidence_command = str(data.get("evidence_command") or "").strip()
    data["evidence"] = evidence or evidence_command
    data["evidence_command"] = evidence_command or evidence

    location = str(data.get("location") or "").strip()
    file_value = str(data.get("file") or "").strip()
    line_value = data.get("line")
    if not isinstance(line_value, int) or isinstance(line_value, bool):
        line_value = None
    if not file_value and location:
        match = _LOCATION_LINE.match(location)
        if match:
            file_value = match.group("file").strip()
            line_value = int(match.group("line"))
        else:
            file_value = location
    if file_value and not location:
        location = f"{file_value}:{line_value}" if line_value is not None else file_value
    data["file"] = file_value
    data["line"] = line_value
    data["location"] = location

    if not data.get("fixer"):
        category = data.get("category")
        if isinstance(category, str) and category in CATEGORY_FIXER:
            data["fixer"] = CATEGORY_FIXER[category]

    data["evidence_expect_exit"] = coerce_expect_exit(data.get("evidence_expect_exit"))
    return data


def coerce_expect_exit(value: Any) -> Any:
    """把 ``evidence_expect_exit`` 归一化为 0/1。

    缺省、null、空串、False → 0；1/1.0/True/"1" → 1；其余原样返回，留给 schema 报枚举错误。
    """
    if value is None or value == "":
        return 0
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)) and not isinstance(value, bool) and value in (0, 1):
        return int(value)
    if isinstance(value, str) and value.strip() in {"0", "1"}:
        return int(value.strip())
    return value


def validate_finding(raw: Any, schema: dict[str, Any] | None = None) -> list[str]:
    """校验（已 coerce 的）finding，返回可读错误列表。

    schema 之外补一条业务约束：BLOCK/MAJOR 必须携带非空 evidence，
    否则证据门禁无从执行，等同不可验证的阻断项。
    """
    coerced = coerce_finding(raw)
    errors = validate_instance(coerced, schema)
    if coerced.get("severity") in {"BLOCK", "MAJOR"} and not str(coerced.get("evidence") or "").strip():
        errors.append("evidence: BLOCK/MAJOR 必须提供非空 evidence（可运行的证据命令）")
    return errors
