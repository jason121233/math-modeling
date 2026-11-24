"""审稿脚本共享基础设施 — UTF-8 输出、阈值单一源、子进程字节解码。

本模块只依赖标准库。所有 scripts/ 下的脚本都通过它获得:

1. ``setup_stdio()``：把 stdout/stderr 强制为 UTF-8 + replace，避免 cp936
   控制台遇到 ✅/❌/中文时抛 UnicodeEncodeError；3.7 以下无 reconfigure 时静默跳过。
2. ``load_thresholds()``：按固定优先级查找 ``values/thresholds.json``
   （``$ULTRAMATH_THRESHOLDS`` → 仓库根 → SKILL_ROOT → 内置默认），并做深合并，
   保证缺键时仍有安全默认值。
3. ``decode_bytes()``：子进程一律以 bytes 捕获，再按 UTF-8 / 本地编码 /
   GBK 顺序严格解码，彻底避开 Windows 上 ``text=True, encoding="utf-8"`` 的假失败。

退出码约定（写进各脚本 --help）: 0 通过 / 1 不通过 / 2 输入或环境错误 /
3 跳过（缺依赖、无标定数据等）。
"""

from __future__ import annotations

import json
import locale
import os
import sys
from pathlib import Path
from typing import Any, Iterable

# ── 退出码约定（全脚本统一） ────────────────────────────────
EXIT_OK = 0
EXIT_FAIL = 1
EXIT_INPUT = 2
EXIT_SKIP = 3

# ── 内置保守默认阈值（values/thresholds.json 缺失/缺键时兜底） ──
BUILTIN_THRESHOLDS: dict[str, Any] = {
    "verify": {"passBelow": 0.10, "failAbove": 0.30},
    "blindReview": {"awardScore": 85, "floor": 70, "spreadRecheck": 20, "seats": 3},
    "compile": {"runs": 2, "maxErrorLines": 0},
    "figures": {"minAvgScore": 80, "minDpi": 300},
    "aiTaste": {"minAvgScore": 80},
    "numbers": {"maxMismatch": 0},
}


def scripts_dir() -> Path:
    """返回随包 ``scripts/`` 目录（review_loop/ 的上一级）。"""
    return Path(__file__).resolve().parents[1]


def skill_root() -> Path:
    """返回技能/插件根目录（``scripts/`` 的上一级，内含 values/）。"""
    return scripts_dir().parent


def setup_stdio() -> None:
    """把标准输出/错误强制为 UTF-8，失败时静默（管道/重定向/旧版本 Python）。"""
    for name in ("stdout", "stderr"):
        stream = getattr(sys, name, None)
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):  # 不支持或流已关闭
            pass


def read_text(path: Path | str) -> str:
    """按 UTF-8 → 本地编码 → GBK 顺序读取文本文件（论文/账本可能非 UTF-8）。"""
    data = Path(path).read_bytes()
    return decode_bytes(data)


def decode_bytes(data: bytes, encodings: Iterable[str] | None = None) -> str:
    """把子进程/文件字节解码为文本。

    UTF-8 优先：本包脚本自身已 ``reconfigure("utf-8")``，先试 UTF-8 才不会把
    UTF-8 字节按 GBK 解成乱码；UTF-8 严格解码失败后，先试 GB18030（兼容 GBK），
    再试本地编码与 mbcs，最后用 UTF-8 replace 兜底（保证永不抛异常）。

    GB 系编码必须排在 ``locale`` 之前：英文 Windows 上 ``getpreferredencoding()``
    返回 cp1252，而单字节代码页几乎能"成功"解码任意字节，会把 GBK 中文静默解成
    ``ÖÐÎÄÍ¨¹ý`` 这类乱码，且不抛异常。
    """
    if not data:
        return ""
    candidates: list[str] = []
    if encodings:
        candidates.extend(encodings)
    candidates.extend(["utf-8", "gb18030", "gbk", locale.getpreferredencoding(False) or "", "mbcs"])
    tried: set[str] = set()
    for encoding in candidates:
        if not encoding:
            continue
        key = encoding.lower()
        if key in tried:
            continue
        tried.add(key)
        try:
            return data.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
    return data.decode("utf-8", errors="replace")


def decode_output(stdout: bytes, stderr: bytes) -> tuple[str, str]:
    """分别解码子进程 stdout/stderr。"""
    return decode_bytes(stdout), decode_bytes(stderr)


def threshold_candidates(explicit: Path | str | None = None) -> list[Path]:
    """阈值文件候选路径（按优先级），去重后返回。"""
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit))
    env_value = os.environ.get("ULTRAMATH_THRESHOLDS")
    if env_value:
        candidates.append(Path(env_value))
    root = skill_root()
    candidates.append(root / "values" / "thresholds.json")
    # 兼容内部工作区把 values/ 放在仓库根上一级的布局
    candidates.append(root.parent / "values" / "thresholds.json")
    seen: set[str] = set()
    unique: list[Path] = []
    for candidate in candidates:
        key = str(candidate.resolve()) if candidate.exists() else str(candidate)
        if key in seen:
            continue
        seen.add(key)
        unique.append(candidate)
    return unique


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """递归合并字典，override 优先（不修改入参）。"""
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def load_thresholds(explicit: Path | str | None = None) -> dict[str, Any]:
    """加载阈值并深合并到内置默认；找不到或解析失败时返回内置默认。"""
    for candidate in threshold_candidates(explicit):
        try:
            if not candidate.is_file():
                continue
            data = json.loads(read_text(candidate))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            return _deep_merge(BUILTIN_THRESHOLDS, data)
    return json.loads(json.dumps(BUILTIN_THRESHOLDS))


def threshold_source(explicit: Path | str | None = None) -> str:
    """返回实际生效的阈值文件路径（找不到则为 ``内置默认``），用于结果溯源。"""
    for candidate in threshold_candidates(explicit):
        if candidate.is_file():
            return str(candidate)
    return "内置默认"


def get_threshold(
    thresholds: dict[str, Any] | None,
    section: str,
    key: str,
    default: Any = None,
) -> Any:
    """读取 ``thresholds[section][key]``，缺失时回退 default/内置默认。"""
    source = thresholds if isinstance(thresholds, dict) else load_thresholds()
    value = source.get(section, {}).get(key) if isinstance(source.get(section), dict) else None
    if value is not None:
        return value
    builtin = BUILTIN_THRESHOLDS.get(section, {}).get(key)
    return builtin if builtin is not None else default


def print_json(payload: Any) -> None:
    """以 UTF-8 JSON 输出（ensure_ascii=False，中文可读）。"""
    print(json.dumps(payload, ensure_ascii=False, indent=2))
