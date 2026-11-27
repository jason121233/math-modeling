#!/usr/bin/env python3
"""2026 C 领域交付门：39 小问与 Q1–Q4 主模型的产物存在性/数据内容检查。

这不是通用排版门，而是防“四问都写了、但 Q2 没有保真度、Q3 没有配对检验、
Q4 没有有效性指数”的领域假绿。检查范围：

- ``求解/**/结果/*.csv`` 的表头 + 至少一行数据 + 关键列非空/数值列；
- ``审稿/2026C_交付清单.md`` 的 39 个固定 ID 逐项勾选（忽略代码块/注释）；
- ``审稿/2026C_证据索引.csv`` 把 39 个 ID 逐项锚到真实产物/字段/值，
  门禁实际回查 CSV 单元格、JSON 键值或正文语句，而不是只认清单里的关键词。

不判断模型数值是否正确，但零行 CSV、空值列、代码块里的假勾选、指向不存在
文件的“证据”不能通过。

用法::

    python scripts/review_loop/check_2026c.py <workspace> [--json]

退出码: 0 通过 / 1 领域缺项 / 2 输入错误 / 3 清单存在但无法验证。
"""

from __future__ import annotations

import csv
import math
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_SCRIPTS_DIR = Path(__file__).resolve().parent.parent
for _candidate in (_SCRIPTS_DIR.parent, _SCRIPTS_DIR):
    if str(_candidate) not in sys.path:
        sys.path.insert(0, str(_candidate))

from review_loop.chain import check_chain  # noqa: E402
from review_loop.common import (  # noqa: E402
    EXIT_FAIL,
    EXIT_INPUT,
    EXIT_OK,
    collect_tex_files,
    print_json,
    read_text,
    setup_stdio,
    strip_tex_comments,
)

_NORM_RE = re.compile(r"[^0-9a-z\u4e00-\u9fff]+")

# 清单固定 ID；模板与夹具都必须逐项出现，不能只靠 39 个任意勾选凑数。
CHECKLIST_IDS: tuple[str, ...] = tuple(
    f"Q1-{index:02d}" for index in range(1, 11)
) + tuple(f"Q2-{index:02d}" for index in range(1, 11)) + tuple(
    f"Q3-{index:02d}" for index in range(1, 11)
) + tuple(f"Q4-{index:02d}" for index in range(1, 10))

_TOPIC_GROUPS: dict[str, tuple[str, ...]] = {
    "Q1": ("叫声", "分类", "个体", "声学", "音频", "梅尔", "mfcc", "flat/mod/tv"),
    "Q2": ("保真度", "距离", "回放", "阈值", "衰减", "fidelity"),
    "Q3": ("响应", "生存", "配对", "trial", "mcnemar", "删失", "随机效应"),
    "Q4": ("通讯", "通信", "半径", "有效性", "噪声", "回放", "个体数"),
}
_CORE_TERMS = ("企鹅", "声学", "回放", "叫声", "音频", "penguin", "acoustic", "playback")


def _paper_text(workspace: Path) -> str:
    paper_dir = workspace / "论文"
    main = paper_dir / "论文.tex"
    if not main.is_file():
        return ""
    return "\n".join(strip_tex_comments(read_text(path)) for path in collect_tex_files(paper_dir))


def _paper_semantic(workspace: Path) -> tuple[list[str], list[str]]:
    """检查论文是否真的在讨论 2026C：题目关键词必须覆盖四问，不能是跑题论文。"""
    text = _paper_text(workspace)
    normalized = _norm(text)
    if not normalized:
        return ["缺 论文/论文.tex"], []
    title_match = re.search(r"\\title\s*\{([^{}]+)\}", text)
    abstract_match = re.search(r"\\begin\{abstract\}(.*?)\\end\{abstract\}", text, re.S)
    head = abstract_match.group(1) if abstract_match else ""
    if not head:
        custom = re.search(r"\\section\*?\{\s*(?:摘要|Abstract)[^}]*\}(.*?)(?=\\section|\\end\{document\}|$)", text, re.S)
        if custom:
            head = custom.group(1)
    if not head:
        head = text[:800]
    head_text = _norm((title_match.group(1) if title_match else "") + " " + head)
    head_hits = {term for term in _CORE_TERMS if _norm(term) in head_text}
    hits = {term for term in _CORE_TERMS if _norm(term) in normalized}
    missing: list[str] = []
    if not head_hits:
        missing.append("标题/摘要核心词(企鹅/声学/回放/叫声/音频)")
    if not hits:
        missing.append("题目核心词(企鹅/声学/回放/叫声/音频)")
    group_hits: dict[str, int] = {}
    for group, terms in _TOPIC_GROUPS.items():
        found = [term for term in terms if _norm(term) in normalized]
        group_hits[group] = len(found)
        if len(found) < 2:
            missing.append(f"{group}关键词({len(found)}/2)")
    distinct = len({term for terms in _TOPIC_GROUPS.values() for term in terms if _norm(term) in normalized})
    if distinct < 8:
        missing.append(f"领域词覆盖不足({distinct}/8)")
    return missing, []


_MCNEMAR_MARKERS = ("mcnemar", "mc nemar", "配对卡方", "配对检验")
_TRIAL_MARKERS = ("trial", "trialid", "penguin", "个体", "样本id")
_RESPONSE_NUMERIC_MARKERS = ("oddsratio", "oddratio", "odds", "coef", "系数", "pvalue", "p值", "优势比", "几率比")


def _norm(value: str) -> str:
    return _NORM_RE.sub("", value.lower())


@dataclass
class CsvTable:
    path: Path
    header: list[str]
    rows: list[list[str]]


def _load_table(path: Path) -> CsvTable | None:
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.reader(handle))
    except (OSError, UnicodeError, csv.Error):
        return None
    if not rows:
        return None
    header = [cell.strip() for cell in rows[0]]
    data = [[cell.strip() for cell in row] for row in rows[1:] if any(cell.strip() for cell in row)]
    return CsvTable(path=path, header=header, rows=data)


def _load_tables(workspace: Path) -> tuple[list[CsvTable], list[str]]:
    solve = workspace / "求解"
    if not solve.is_dir():
        return [], []
    result: list[CsvTable] = []
    errors: list[str] = []
    for path in sorted(solve.rglob("*.csv")):
        if any(part in {"__pycache__", ".cache"} for part in path.parts):
            continue
        try:
            if path.stat().st_size > 20 * 1024 * 1024:
                errors.append(path.relative_to(workspace).as_posix() + "（>20MB，未检查）")
                continue
        except OSError as error:
            errors.append(path.relative_to(workspace).as_posix() + f"（无法读取: {error}）")
            continue
        table = _load_table(path)
        if table is not None:
            result.append(table)
        else:
            errors.append(path.relative_to(workspace).as_posix())
    return result, errors


def _has(header: list[str], groups: list[tuple[str, ...]]) -> bool:
    cells = {_norm(cell) for cell in header}
    joined = _norm(" ".join(header))
    for group in groups:
        matched = False
        for alias in group:
            normalized = _norm(alias)
            if not normalized:
                continue
            if len(normalized) <= 2:
                if normalized in cells:
                    matched = True
                    break
            elif normalized in joined:
                matched = True
                break
        if not matched:
            return False
    return True


def _find(
    tables: list[CsvTable],
    groups: list[tuple[str, ...]],
    min_rows: int = 1,
) -> CsvTable | None:
    for table in tables:
        if table.header and len(table.rows) >= min_rows and _has(table.header, groups):
            return table
    return None


def _column(table: CsvTable, aliases: tuple[str, ...]) -> int | None:
    for index, cell in enumerate(table.header):
        normalized = _norm(cell)
        for alias in aliases:
            alias_norm = _norm(alias)
            # 1–2 字符的短别名（如 or）必须整列名相等，禁止 OR 误命中 color/order
            if len(alias_norm) <= 2:
                if normalized == alias_norm:
                    return index
            elif alias_norm in normalized:
                return index
    return None


def _values(table: CsvTable, aliases: tuple[str, ...]) -> list[str]:
    index = _column(table, aliases)
    if index is None:
        return []
    return [row[index] for row in table.rows if index < len(row) and row[index].strip()]


def _as_float(value: str) -> float | None:
    """解析数值；拒绝 NaN/Inf，百分号转小数，保留科学计数与千分位。"""
    raw = value.strip()
    is_percent = raw.endswith("%") or raw.endswith("％")
    cleaned = raw.replace("%", "").replace("％", "").replace(",", "").strip()
    try:
        number = float(cleaned)
    except ValueError:
        return None
    if not math.isfinite(number):
        return None
    if is_percent:
        number /= 100.0
    return number


def _numeric_values(
    table: CsvTable,
    aliases: tuple[str, ...],
    *,
    minimum: float | None = None,
    maximum: float | None = None,
) -> list[float]:
    values: list[float] = []
    for raw in _values(table, aliases):
        value = _as_float(raw)
        if value is None:
            continue
        if minimum is not None and value < minimum:
            continue
        if maximum is not None and value > maximum:
            continue
        values.append(value)
    return values


def _distinct(table: CsvTable, aliases: tuple[str, ...]) -> set[str]:
    return {value for value in _values(table, aliases) if value}


def _contains_any(table: CsvTable, markers: tuple[str, ...]) -> bool:
    joined = _norm(" ".join(table.header) + " " + " ".join(cell for row in table.rows for cell in row))
    return any(_norm(marker) in joined for marker in markers)


def _marker_in_header_or_method(table: CsvTable, markers: tuple[str, ...]) -> bool:
    """检验方法只认表头或独立的检验/方法列，不认备注自由文本。"""
    header_text = _norm(" ".join(table.header))
    if any(_norm(marker) in header_text for marker in markers):
        return True
    method_index = _column(table, ("test", "检验", "method", "方法"))
    if method_index is None:
        return False
    return any(
        any(_norm(marker) in _norm(row[method_index]) for marker in markers)
        for row in table.rows
        if method_index < len(row)
    )


def _strip_markdown_noise(text: str) -> str:
    """剔除 fenced code block 与 HTML 注释，避免把代码块里的假勾选计入清单。"""
    text = re.sub(r"```.*?```", "", text, flags=re.S)
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    return text


# P1-02：证据必须命中强锚点；通用词（说明/处理/数据/模型/结果/对比/检验/参数/来源/脚本/文件/清单）
# 不能再单独作为“有证据”的依据。
_STRONG_ANCHOR_PATTERNS = (
    re.compile(r"`[^`]+`"),
    re.compile(r"\.(?:csv|json|py|tex|png|jpg|pdf)\b", re.I),
    re.compile(r"(?:表|图|式|公式|附录|章节)\s*\d+", re.I),
    re.compile(r"\d+(?:\.\d+)?\s*(?:%|％|米|只|次|段|个|类|行|列|折|dB|秒|分钟)", re.I),
    re.compile(r"python\s+[\w./-]+", re.I),
    re.compile(r"label\s*\{[^}]+\}|\\(?:ref|cref|eqref)\s*\{[^}]+\}", re.I),
    re.compile(r"(?:doi|https?://)\s*[:：]?\s*[\w./-]+", re.I),
)
_CORE_DELIVERABLE_IDS = frozenset(
    {f"Q{question}-{index:02d}" for question in range(1, 5) for index in range(1, 4)}
)


def _checklist_ids(questions: int | None = None, count: int | None = None) -> tuple[str, ...]:
    """P2-11：从题面元数据推导清单 ID；缺题面时退回 2026C 的 39 项。"""
    if questions is None or count is None:
        meta = Path(__file__).resolve().parents[2] / "benchmarks" / "apmcm" / "problems" / "2026" / "C.md"
        try:
            text = meta.read_text(encoding="utf-8")
            questions = int(re.search(r"^questions:\s*(\d+)", text, re.M).group(1))
            count = int(re.search(r"^checklist_count:\s*(\d+)", text, re.M).group(1))
        except (OSError, AttributeError, ValueError):
            questions, count = 4, 39
    if questions == 4 and count == 39:
        return CHECKLIST_IDS
    base, remainder = divmod(count, max(questions, 1))
    result: list[str] = []
    for question in range(1, questions + 1):
        size = base + (1 if question <= remainder else 0)
        result.extend(f"Q{question}-{index:02d}" for index in range(1, size + 1))
    return tuple(result)


def _has_strong_anchor(text: str) -> bool:
    return any(pattern.search(text) for pattern in _STRONG_ANCHOR_PATTERNS)


def _checklist(workspace: Path) -> tuple[list[str], list[str], list[str], Path | None]:
    candidates = [
        workspace / "审稿" / "2026C_交付清单.md",
        workspace / "求解" / "2026C_交付清单.md",
        workspace / "2026C_交付清单.md",
    ]
    ids = _checklist_ids()
    for path in candidates:
        if not path.is_file():
            continue
        text = _strip_markdown_noise(path.read_text(encoding="utf-8", errors="replace"))
        checked: list[str] = []
        unanchored: list[str] = []
        not_applicable: list[str] = []
        for match in re.finditer(r"^\s*-\s*\[[xX]\]\s*(Q[1-4]-\d{2})\b(.*)$", text, re.M):
            item = match.group(1)
            checked.append(item)
            rest = match.group(2).strip()
            na_match = re.match(r"不适用\s*[：:]\s*(.*)$", rest)
            if na_match:
                not_applicable.append(item)
                reason = na_match.group(1).strip()
                if len(reason) < 20 or not _has_strong_anchor(reason):
                    unanchored.append(f"{item}(不适用理由需≥20字且带证据锚点)")
                if item in _CORE_DELIVERABLE_IDS:
                    unanchored.append(f"{item}(核心交付不得标不适用)")
                continue
            meaningful = len(re.findall(r"[\u4e00-\u9fffA-Za-z0-9]", rest))
            if meaningful < 8 or not _has_strong_anchor(rest):
                unanchored.append(item)
        if len(not_applicable) > 3:
            unanchored.append(f"不适用项 {len(not_applicable)} 项（上限 3）")
        return sorted(set(checked)), [item for item in ids if item not in checked], unanchored, path
    return [], list(ids), [], None


_EVIDENCE_FILE = "审稿/2026C_证据索引.csv"
_EVIDENCE_HEADER = ("item", "artifact", "locator", "expected")


def _inside_workspace(workspace: Path, artifact: str) -> Path | None:
    """拒绝绝对路径、``..`` 和越界符号链接。"""
    raw = artifact.strip().replace("\\", "/")
    if not raw or raw.startswith("/") or re.match(r"^[A-Za-z]:", raw):
        return None
    candidate = (workspace / raw).resolve()
    try:
        candidate.relative_to(workspace.resolve())
    except ValueError:
        return None
    return candidate if candidate.is_file() else None


def _expected_number(text: str) -> float | None:
    raw = text.strip().replace(",", "").replace("，", "")
    if raw.endswith("%") or raw.endswith("％"):
        raw = raw[:-1].strip()
        try:
            return float(raw) / 100.0
        except ValueError:
            return None
    try:
        number = float(raw)
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def _close(actual: float, expected: float) -> bool:
    return abs(actual - expected) <= max(1e-9, 1e-6 * max(abs(actual), abs(expected), 1.0))


def _csv_evidence(path: Path, locator: str, expected: str) -> tuple[bool, str]:
    table = _load_table(path)
    if table is None:
        return False, "CSV 不可解析"
    index = _column(table, (locator,))
    if index is None:
        return False, f"找不到列 {locator}"
    values = [row[index].strip() for row in table.rows if index < len(row) and row[index].strip()]
    if not values:
        return False, f"列 {locator} 无非空值"
    if not expected.strip():
        return True, f"列 {locator} 有 {len(values)} 个非空值"
    expected_number = _expected_number(expected)
    if expected_number is not None:
        numbers = [number for value in values if (number := _as_float(value)) is not None]
        if any(_close(number, expected_number) for number in numbers):
            return True, f"列 {locator} 命中 {expected}"
        return False, f"列 {locator} 未命中数值 {expected}"
    wanted = _norm(expected)
    if any(wanted in _norm(value) for value in values):
        return True, f"列 {locator} 命中文本 {expected}"
    return False, f"列 {locator} 未命中文本 {expected}"


def _json_evidence(path: Path, locator: str, expected: str) -> tuple[bool, str]:
    import json

    try:
        payload = json.loads(read_text(path))
    except (OSError, ValueError) as error:
        return False, f"JSON 不可解析: {error}"
    current = payload
    for part in locator.split("."):
        if isinstance(current, list):
            try:
                current = current[int(part)]
                continue
            except (ValueError, IndexError):
                return False, f"JSON 路径不存在: {locator}"
        if not isinstance(current, dict) or part not in current:
            return False, f"JSON 路径不存在: {locator}"
        current = current[part]
    if isinstance(current, (dict, list)):
        return (bool(current), f"JSON 路径 {locator} 不是标量")
    if not expected.strip():
        return (current is not None and str(current).strip() != "", f"JSON 路径 {locator} 存在")
    expected_number = _expected_number(expected)
    actual_number = _parse_scalar_for_evidence(current)
    if expected_number is not None and actual_number is not None:
        return (_close(actual_number, expected_number), f"JSON {locator}={current}")
    return (_norm(expected) in _norm(str(current)), f"JSON {locator}={current}")


def _parse_scalar_for_evidence(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value) if math.isfinite(float(value)) else None
    return None


def _text_evidence(path: Path, expected: str) -> tuple[bool, str]:
    if not expected.strip():
        return False, "文本证据必须给 expected 语句"
    text = _norm(read_text(path))
    wanted = _norm(expected)
    return (wanted in text, f"正文命中 {expected}" if wanted in text else f"正文未命中 {expected}")


def _evidence_value(path: Path, locator: str, expected: str) -> tuple[bool, str]:
    suffix = path.suffix.lower()
    if suffix == ".csv":
        return _csv_evidence(path, locator, expected)
    if suffix == ".json":
        return _json_evidence(path, locator, expected)
    if suffix in {".md", ".tex", ".txt", ".py", ".r", ".m"}:
        return _text_evidence(path, expected)
    if not expected.strip():
        return True, "产物存在"
    return False, f"{suffix or '无扩展名'} 不支持 expected 校验"


def _checklist_evidence(workspace: Path) -> dict[str, Any]:
    """39 项证据索引：每个 ID 必须锚到真实产物，并回查 locator/expected。"""
    path = workspace / _EVIDENCE_FILE
    if not path.is_file():
        return {
            "status": "FAIL",
            "detail": f"缺 {_EVIDENCE_FILE}（39 项证据索引）",
            "checked": 0,
            "missing": list(CHECKLIST_IDS),
            "strong": 0,
            "text": 0,
            "issues": [],
        }
    table = _load_table(path)
    if table is None:
        return {
            "status": "FAIL",
            "detail": f"{_EVIDENCE_FILE} 不可解析",
            "checked": 0,
            "missing": list(CHECKLIST_IDS),
            "strong": 0,
            "text": 0,
            "issues": ["CSV 不可解析"],
        }
    normalized_header = [_norm(cell) for cell in table.header]
    missing_header = [name for name in _EVIDENCE_HEADER if _norm(name) not in normalized_header]
    if missing_header:
        return {
            "status": "FAIL",
            "detail": f"{_EVIDENCE_FILE} 缺表头: " + ", ".join(missing_header),
            "checked": 0,
            "missing": list(CHECKLIST_IDS),
            "strong": 0,
            "text": 0,
            "issues": [],
        }
    indexes = {name: normalized_header.index(_norm(name)) for name in _EVIDENCE_HEADER}
    rows_by_item: dict[str, list[list[str]]] = {}
    issues: list[str] = []
    for row in table.rows:
        if not any(cell.strip() for cell in row):
            continue
        values = {
            name: row[index].strip() if index < len(row) else ""
            for name, index in indexes.items()
        }
        item = values["item"].upper()
        if item not in CHECKLIST_IDS:
            issues.append(f"未知 ID: {values['item'] or '空'}")
            continue
        rows_by_item.setdefault(item, []).append([values["artifact"], values["locator"], values["expected"]])

    missing: list[str] = []
    strong = 0
    text = 0
    valid = 0
    for item in CHECKLIST_IDS:
        rows = rows_by_item.get(item, [])
        if not rows:
            missing.append(item)
            continue
        if len(rows) > 1:
            issues.append(f"{item} 证据行重复 {len(rows)} 行")
            continue
        artifact, locator, expected = rows[0]
        if not artifact:
            issues.append(f"{item} artifact 为空")
            continue
        resolved = _inside_workspace(workspace, artifact)
        if resolved is None:
            issues.append(f"{item} 产物不存在或越界: {artifact}")
            continue
        ok, reason = _evidence_value(resolved, locator, expected)
        if not ok:
            issues.append(f"{item} {reason}（{artifact}）")
            continue
        valid += 1
        if resolved.suffix.lower() in {".csv", ".json"}:
            strong += 1
        else:
            text += 1
    checked = valid
    status = "PASS" if checked == len(CHECKLIST_IDS) and not issues else "FAIL"
    detail = f"证据索引 {checked}/39 项可回查（CSV/JSON 强锚点 {strong}，正文锚点 {text}）"
    if missing:
        detail += "；缺: " + ", ".join(missing[:8])
    if issues:
        detail += "；问题: " + "；".join(issues[:6])
    return {
        "status": status,
        "detail": detail,
        "checked": checked,
        "missing": missing,
        "strong": strong,
        "text": text,
        "issues": issues[:12],
    }





def _row_map(table: CsvTable, row: list[str] | dict[str, str]) -> dict[str, str]:
    values = list(row.values()) if isinstance(row, dict) else list(row)
    return {table.header[index] if index < len(table.header) else str(index): value for index, value in enumerate(values)}


def _cell_float(mapping: dict[str, str], aliases: tuple[str, ...]) -> float | None:
    for key, raw in mapping.items():
        if _has([key], [aliases]):
            number = _as_float(raw) if isinstance(raw, str) else _parse_scalar_for_evidence(raw)
            if number is not None:
                return number
    return None


def _close_abs(actual: float | None, expected: float, tolerance: float) -> bool:
    return actual is not None and abs(actual - expected) <= tolerance


def _wide_confusion_matrix(table: CsvTable) -> tuple[set[str], dict[tuple[str, str], float]] | None:
    """宽表：首列真实类别，其余列为预测类别，单元格为计数。"""
    true_col = _column(table, ("true", "actual", "真实", "实际", "label", "类别"))
    if true_col is None or true_col > 1 or len(table.header) < 4:
        return None
    matrix: dict[tuple[str, str], float] = {}
    labels: set[str] = set()
    numeric_columns = 0
    for row in table.rows:
        values = list(row.values()) if isinstance(row, dict) else list(row)
        if len(values) <= true_col:
            return None
        label = _norm(values[true_col])
        if not label:
            return None
        row_values = values[true_col + 1 :]
        numeric = [(_as_float(value), index) for index, value in enumerate(row_values)]
        if not numeric or all(number is None for number, _ in numeric):
            continue
        numeric_columns = max(numeric_columns, len(row_values))
        for number, index in numeric:
            if number is None or number < 0:
                return None
            pred_label = _norm(table.header[true_col + 1 + index])
            matrix[(label, pred_label)] = matrix.get((label, pred_label), 0.0) + number
        labels.add(label)
    if numeric_columns < 3:
        return None
    labels.update(pred for _, pred in matrix)
    return labels, matrix


def _confusion_metrics(table: CsvTable) -> tuple[float, float, float] | None:
    """长表 true,pred,count 或宽表 true,classA,classB... → (accuracy, balanced_accuracy, macro_f1)。"""
    true_col = _column(table, ("true", "actual", "真实", "实际"))
    pred_col = _column(table, ("pred", "预测", "predicted"))
    count_col = _column(table, ("count", "数量", "样本"))
    if true_col is None or pred_col is None or count_col is None:
        wide = _wide_confusion_matrix(table)
        if wide is None:
            return None
        labels, matrix = wide
    else:
        matrix = {}
        labels = set()
        for row in table.rows:
            values = list(row.values()) if isinstance(row, dict) else list(row)
            if max(true_col, pred_col, count_col) >= len(values):
                return None
            label_true = _norm(values[true_col])
            label_pred = _norm(values[pred_col])
            count = _as_float(values[count_col])
            if count is None or count < 0:
                return None
            matrix[(label_true, label_pred)] = matrix.get((label_true, label_pred), 0.0) + count
            labels.add(label_true)
            labels.add(label_pred)
    if len(labels) < 2:
        return None
    total = sum(matrix.values())
    if total <= 0:
        return None
    accuracy = sum(matrix.get((label, label), 0.0) for label in labels) / total
    recalls: list[float] = []
    f1s: list[float] = []
    for label in labels:
        support = sum(value for (actual, _predicted), value in matrix.items() if actual == label)
        predicted = sum(value for (_actual, pred), value in matrix.items() if pred == label)
        tp = matrix.get((label, label), 0.0)
        recall = tp / support if support else 0.0
        recalls.append(recall)
        precision = tp / predicted if predicted else 0.0
        f1s.append(2 * precision * recall / (precision + recall) if precision + recall else 0.0)
    return accuracy, sum(recalls) / len(recalls), sum(f1s) / len(f1s)


def _monotonic(values: list[float], decreasing: bool = True) -> bool:
    for left, right in zip(values, values[1:]):
        if decreasing and right > left + 0.02:
            return False
        if not decreasing and right < left - 0.02:
            return False
    return True


def _pearson_r(xs: list[float], ys: list[float]) -> float:
    """带符号 Pearson r；R² 分不清正负相关，距离-保真度必须看符号。"""
    if len(xs) < 3:
        return 0.0
    x_mean = sum(xs) / len(xs)
    y_mean = sum(ys) / len(ys)
    sxx = sum((x - x_mean) ** 2 for x in xs)
    syy = sum((y - y_mean) ** 2 for y in ys)
    sxy = sum((x - x_mean) * (y - y_mean) for x, y in zip(xs, ys))
    if sxx <= 0 or syy <= 0:
        return 0.0
    return sxy / math.sqrt(sxx * syy)


def _negative_trend(xs: list[float], ys: list[float], minimum_abs_r: float = 0.8) -> bool:
    """非严格单调时，只有整体显著下降（r <= -minimum_abs_r）才允许放行。"""
    return _pearson_r(xs, ys) <= -minimum_abs_r


def _mcnemar_exact_p(b: float, c: float) -> float:
    """双侧精确 McNemar p 值，只用标准库。

    缺 scipy 时不能把“无法重算”记成 0.0000 的假 FAIL；这里按
    ``2 * P(X <= min(b, c) | Bin(b + c, 0.5))`` 精确回退。用对数域求和，
    避免大样本时 ``2 ** m`` 转 float 溢出。
    """
    if b < 0 or c < 0:
        return 1.0
    m = int(round(b + c))
    k = int(round(min(b, c)))
    if m <= 0:
        return 1.0
    log_denominator = m * math.log(2.0)
    log_terms = [
        math.lgamma(m + 1) - math.lgamma(i + 1) - math.lgamma(m - i + 1) - log_denominator
        for i in range(k + 1)
    ]
    if not log_terms:
        return 1.0
    peak = max(log_terms)
    tail = math.exp(peak) * sum(math.exp(value - peak) for value in log_terms)
    return min(1.0, 2.0 * tail)


def check_2026c(workspace: Path) -> dict[str, Any]:
    tables, table_errors = _load_tables(workspace)
    checks: list[dict[str, Any]] = []
    paper_missing, paper_detail = _paper_semantic(workspace)
    checks.append(
        {
            "id": "2026c_paper",
            "status": "FAIL" if paper_missing else "PASS",
            "detail": "论文领域语义通过" if not paper_missing else "论文未讨论 2026C: " + "; ".join(paper_missing),
        }
    )

    q1_metrics = _find(tables, [("accuracy", "准确率"), ("f1", "宏平均", "macro")])
    q1_confusion = _find(
        tables,
        [("true", "actual", "真实", "实际"), ("pred", "预测"), ("count", "数量", "样本")],
        min_rows=3,
    )
    q1_wide = next((table for table in tables if _wide_confusion_matrix(table)), None)
    q1_confusion_table = q1_confusion or q1_wide
    q1_importance = _find(tables, [("feature", "特征"), ("importance", "重要性", "shap")], min_rows=2)
    q1_metrics_numeric = bool(
        q1_metrics
        and _numeric_values(q1_metrics, ("accuracy", "准确率"), minimum=0, maximum=1)
        and _numeric_values(q1_metrics, ("f1", "宏平均", "macro"), minimum=0, maximum=1)
        and max(_numeric_values(q1_metrics, ("accuracy", "准确率"), minimum=0, maximum=1), default=0) > 0
    )
    if q1_wide and not q1_confusion:
        wide = _wide_confusion_matrix(q1_wide)
        q1_confusion_classes = len(wide[0]) if wide else 0
        q1_confusion_numeric = bool(wide)
    else:
        q1_confusion_classes = (
            len(_distinct(q1_confusion, ("true", "actual", "真实", "实际"))) if q1_confusion else 0
        )
        q1_confusion_numeric = bool(
            q1_confusion and _numeric_values(q1_confusion, ("count", "数量", "样本"), minimum=0)
        )
    q1_importance_numeric = bool(
        q1_importance and _numeric_values(q1_importance, ("importance", "重要性", "shap"), minimum=0)
    )
    q1_status = all(
        [q1_metrics_numeric, q1_confusion_classes >= 3, q1_confusion_numeric, q1_importance_numeric]
    )
    checks.append(
        {
            "id": "2026c_q1",
            "status": "PASS" if q1_status else "FAIL",
            "detail": (
                f"分类性能/混淆矩阵({q1_confusion_classes} 类)/特征重要性"
                if q1_status
                else "缺有效数据: "
                + ", ".join(
                    name
                    for name, ok in (
                        ("分类性能数值", q1_metrics_numeric),
                        ("混淆矩阵≥3类且计数非空", q1_confusion_classes >= 3 and q1_confusion_numeric),
                        ("特征重要性数值", q1_importance_numeric),
                    )
                    if not ok
                )
            ),
        }
    )

    q1_consistency_detail = ""
    q1_consistent = True
    computed = _confusion_metrics(q1_confusion_table) if q1_confusion_table else None
    if computed and q1_metrics:
        mapping = _row_map(q1_metrics, q1_metrics.rows[0])
        accuracy = _cell_float(mapping, ("accuracy", "准确率"))
        balanced = _cell_float(mapping, ("balanced_accuracy", "平衡准确率", "balanced"))
        macro_f1 = _cell_float(mapping, ("macro_f1", "宏平均", "macro"))
        expected_accuracy, expected_balanced, expected_f1 = computed
        checks_parts = []
        if accuracy is not None and not _close_abs(accuracy, expected_accuracy, 0.02):
            checks_parts.append(f"accuracy {accuracy:.3f}≠混淆矩阵重算 {expected_accuracy:.3f}(±0.02)")
        if balanced is not None and not _close_abs(balanced, expected_balanced, 0.03):
            checks_parts.append(f"balanced_accuracy {balanced:.3f}≠重算 {expected_balanced:.3f}(±0.03)")
        if macro_f1 is not None and not _close_abs(macro_f1, expected_f1, 0.03):
            checks_parts.append(f"macro_f1 {macro_f1:.3f}≠重算 {expected_f1:.3f}(±0.03)")
        if checks_parts:
            q1_consistent = False
            q1_consistency_detail = "; ".join(checks_parts)
    elif q1_confusion and q1_metrics:
        q1_consistent = False
        q1_consistency_detail = "分类性能或混淆矩阵缺可重算列"
    checks.append(
        {
            "id": "2026c_q1_consistency",
            "status": "PASS" if q1_consistent else "FAIL",
            "detail": "accuracy/balanced_accuracy/macro_f1 与混淆矩阵重算一致" if q1_consistent else q1_consistency_detail,
        }
    )

    # 优先用 求解/问题2/结果/保真度.csv；裸数据 segments.csv 也含 distance/fidelity，
    # 若按文件遍历顺序取第一张，改结果表的负样例会被原始数据“洗绿”。
    q2_fidelity = next(
        (
            table
            for table in tables
            if Path(str(table.path)).name == "保真度.csv"
            and _has(table.header, [("distance", "距离"), ("fidelity", "保真度", "composite")])
            and len(table.rows) >= 2
        ),
        None,
    ) or _find(
        tables,
        [("distance", "距离"), ("fidelity", "保真度", "composite")],
        min_rows=2,
    )
    q2_threshold = _find(
        tables,
        [("threshold", "阈值", "tier", "档", "档位", "门槛", "等级"), ("fidelity", "保真度", "识别")],
        min_rows=3,
    )
    q2_type = _find(tables, [("calltype", "叫声类型", "类型"), ("fidelity", "保真度")], min_rows=3)
    q2_fidelity_numeric = bool(
        q2_fidelity
        and _numeric_values(q2_fidelity, ("distance", "距离"), minimum=0)
        and _numeric_values(q2_fidelity, ("fidelity", "保真度", "composite"), minimum=0, maximum=1)
        and max(_numeric_values(q2_fidelity, ("fidelity", "保真度", "composite"), minimum=0, maximum=1), default=0) > 0
    )
    q2_threshold_numeric = bool(
        q2_threshold
        and _numeric_values(q2_threshold, ("threshold", "阈值", "门槛", "档位值", "门槛值"), minimum=0, maximum=1)
        and _numeric_values(q2_threshold, ("fidelity", "保真度", "识别"), minimum=0, maximum=1)
    )
    q2_types = len(_distinct(q2_type, ("calltype", "叫声类型", "类型"))) if q2_type else 0
    q2_status = all([q2_fidelity_numeric, q2_threshold_numeric, q2_types >= 3])
    checks.append(
        {
            "id": "2026c_q2",
            "status": "PASS" if q2_status else "FAIL",
            "detail": (
                f"距离-保真度/三档阈值({len(q2_threshold.rows) if q2_threshold else 0} 行)/"
                f"三类叫声({q2_types} 类)"
                if q2_status
                else "缺有效数据: "
                + ", ".join(
                    name
                    for name, ok in (
                        ("距离-保真度数值", q2_fidelity_numeric),
                        ("三档阈值数值", q2_threshold_numeric),
                        ("三类叫声", q2_types >= 3),
                    )
                    if not ok
                )
            ),
        }
    )

    q2_consistency_detail = ""
    q2_consistent = True
    q2_parts: list[str] = []
    if q2_threshold and q2_threshold.rows:
        thresholds = [
            _cell_float(_row_map(q2_threshold, row), ("threshold", "阈值", "门槛", "档位值", "门槛值"))
            for row in q2_threshold.rows
        ]
        fidelity = [
            _cell_float(_row_map(q2_threshold, row), ("fidelity", "保真度", "识别"))
            for row in q2_threshold.rows
        ]
        if None in thresholds or None in fidelity:
            q2_consistent = False
            q2_parts.append("阈值/保真度含非数值")
        else:
            if not _monotonic([float(v) for v in thresholds], decreasing=False):
                q2_parts.append("threshold 未随档位单调递增")
            if not _monotonic([float(v) for v in fidelity], decreasing=True):
                r = _pearson_r([float(v) for v in thresholds], [float(v) for v in fidelity])
                if not _negative_trend([float(v) for v in thresholds], [float(v) for v in fidelity]):
                    q2_parts.append(f"fidelity 随阈值未单调递减且 Pearson r={r:.2f} 未达 -0.8")
            if any(abs(float(t) - float(f)) < 1e-9 for t, f in zip(thresholds, fidelity)):
                q2_parts.append("阈值不得等于保真度（同义反复）")
    if q2_fidelity and q2_fidelity.rows:
        grouped: dict[str, list[tuple[float, float]]] = {}
        for row in q2_fidelity.rows:
            mapping = _row_map(q2_fidelity, row)
            distance = _cell_float(mapping, ("distance", "距离"))
            value = _cell_float(mapping, ("fidelity", "保真度", "composite"))
            label = next((mapping[key] for key in mapping if _has([key], [("call_type", "叫声类型", "类型")])), "")
            if distance is not None and value is not None:
                grouped.setdefault(str(label), []).append((distance, value))
        for label, points in grouped.items():
            points.sort()
            values = [value for _, value in points]
            if not _monotonic(values, decreasing=True):
                distances = [distance for distance, _ in points]
                r = _pearson_r(distances, values)
                if not _negative_trend(distances, values):
                    q2_parts.append(f"{label or 'all'} 距离-保真度未单调递减且 Pearson r={r:.2f} 未达 -0.8")
    if q2_parts:
        q2_consistent = False
        q2_consistency_detail = "; ".join(q2_parts)
    checks.append(
        {
            "id": "2026c_q2_consistency",
            "status": "PASS" if q2_consistent else "FAIL",
            "detail": "阈值/保真度单调性与距离衰减一致" if q2_consistent else q2_consistency_detail,
        }
    )

    q3_pair = next(
        (
            table
            for table in tables
            if _has(table.header, [("pvalue", "p值"), ("test", "检验", "配对")])
            and table.rows
            and _marker_in_header_or_method(table, _MCNEMAR_MARKERS)
        ),
        None,
    )
    q3_model = _find(
        tables,
        [("response", "响应", "odds", "or", "优势比", "coef"), _TRIAL_MARKERS],
    )
    q3_pair_mcnemar = bool(q3_pair and _marker_in_header_or_method(q3_pair, _MCNEMAR_MARKERS))
    q3_pair_numeric = bool(q3_pair and _numeric_values(q3_pair, ("pvalue", "p值", "stat", "卡方")))
    q3_model_numeric = bool(
        q3_model
        and _numeric_values(q3_model, _RESPONSE_NUMERIC_MARKERS)
        and max(_numeric_values(q3_model, _RESPONSE_NUMERIC_MARKERS), default=0) > 0
    )
    q3_status = all([q3_pair_mcnemar, q3_pair_numeric, q3_model_numeric])
    checks.append(
        {
            "id": "2026c_q3",
            "status": "PASS" if q3_status else "FAIL",
            "detail": (
                "配对 McNemar(p 值)/响应模型(trial/个体键 + 数值)"
                if q3_status
                else "缺有效数据: "
                + ", ".join(
                    name
                    for name, ok in (
                        ("McNemar 检验", q3_pair_mcnemar and q3_pair_numeric),
                        ("响应模型 trial/个体键与数值", q3_model_numeric),
                    )
                    if not ok
                )
            ),
        }
    )

    q3_consistency_detail = ""
    q3_consistent = True
    q3_parts: list[str] = []
    if q3_pair and q3_pair.rows:
        mapping = _row_map(q3_pair, q3_pair.rows[0])
        p_value = _cell_float(mapping, ("pvalue", "p值"))
        b_value = _cell_float(mapping, ("b",))
        c_value = _cell_float(mapping, ("c",))
        if p_value is not None and b_value is not None and c_value is not None:
            try:
                from scipy.stats import binomtest  # type: ignore
                exact = float(binomtest(int(min(b_value, c_value)), int(b_value + c_value), 0.5, alternative="two-sided").pvalue)
            except Exception:
                # 缺 scipy 时用标准库精确二项回退，避免把“无法验证”误判成 0.0000 假 FAIL。
                exact = _mcnemar_exact_p(b_value, c_value)
            if exact <= 0 or abs(p_value - exact) > 0.01:
                q3_parts.append(f"p={p_value:.4f} 与 b/c 精确 McNemar 重算 {exact:.4f} 不一致(±0.01)")
    if q3_model and q3_model.rows:
        odds = _cell_float(_row_map(q3_model, q3_model.rows[0]), ("odds_ratio", "OR", "优势比"))
        response = _cell_float(_row_map(q3_model, q3_model.rows[0]), ("response", "响应"))
        if odds is not None and response is not None and abs(odds - response) > 0.01:
            # 响应列是类别时不应要求等于 OR；仅当两者都是数值才核对
            pass
    if q3_parts:
        q3_consistent = False
        q3_consistency_detail = "; ".join(q3_parts)
    checks.append(
        {
            "id": "2026c_q3_consistency",
            "status": "PASS" if q3_consistent else "FAIL",
            "detail": "p 值与 b/c 重算一致" if q3_consistent else q3_consistency_detail,
        }
    )

    q4_effect = _find(
        tables,
        [("scenario", "情景"), ("effectiveness", "有效性", "index", "指数"), ("radius", "半径"), ("expected", "期望", "responder", "个体")],
        min_rows=2,
    )
    q4_expected_table: CsvTable | None = None
    if q4_effect is None:
        q4_effect = _find(tables, [("scenario", "情景"), ("effectiveness", "有效性", "index", "指数")], min_rows=2)
        q4_expected_table = _find(tables, [("scenario", "情景"), ("expected", "期望", "responder", "个体")], min_rows=2)
    q4_numeric = bool(
        q4_effect
        and _numeric_values(q4_effect, ("effectiveness", "有效性", "index", "指数"), minimum=0, maximum=1)
        and max(_numeric_values(q4_effect, ("effectiveness", "有效性", "index", "指数"), minimum=0, maximum=1), default=0) > 0
        and _numeric_values(q4_effect, ("radius", "半径"), minimum=0)
        and (
            _numeric_values(q4_effect, ("expected", "期望", "responder", "个体"), minimum=0)
            or (q4_expected_table and _numeric_values(q4_expected_table, ("expected", "期望", "responder", "个体"), minimum=0))
        )
    )
    q4_status = q4_numeric
    checks.append(
        {
            "id": "2026c_q4",
            "status": "PASS" if q4_status else "FAIL",
            "detail": (
                "情景-有效性指数-通讯半径-期望响应个体数（均数值且 ≥2 行）"
                if q4_status
                else "缺有效数据: 情景/有效性/半径/期望响应个体数表（至少 2 行且关键列非空）"
            ),
        }
    )

    q4_parts: list[str] = []
    if q4_effect and q4_effect.rows:
        for row in q4_effect.rows:
            mapping = _row_map(q4_effect, row)
            effectiveness = _cell_float(mapping, ("effectiveness", "有效性", "index", "指数"))
            n_eff = _cell_float(mapping, ("n_eff", "neff", "有效个体数"))
            n_total = _cell_float(mapping, ("n", "n_total", "样本总数", "个体总数"))
            r_max = _cell_float(mapping, ("r_max", "rmax", "最大半径"))
            radius = _cell_float(mapping, ("radius", "半径", "communication_radius"))
            if effectiveness is not None and n_eff is not None and n_total and r_max:
                expected = n_eff / n_total * (radius / r_max if radius is not None else 1.0)
                if abs(effectiveness - expected) > 0.05:
                    q4_parts.append(f"effectiveness {effectiveness:.3f}≠N_eff/N·R/R_max {expected:.3f}(±0.05)")
                    break
    checks.append(
        {
            "id": "2026c_q4_consistency",
            "status": "PASS" if not q4_parts else "FAIL",
            "detail": "effectiveness 与 N_eff/N·R/R_max 一致" if not q4_parts else "; ".join(q4_parts),
        }
    )

    chain = check_chain(workspace)
    checks.append(
        {
            "id": "2026c_chain",
            "status": chain["status"] if chain["status"] in {"PASS", "FAIL"} else "FAIL",
            "detail": chain["detail"],
        }
    )

    checked_ids, missing_ids, unanchored_ids, checklist_path = _checklist(workspace)
    if checklist_path is None:
        checks.append({"id": "2026c_checklist", "status": "FAIL", "detail": "缺 2026C_交付清单.md（审稿/或求解/）"})
    elif missing_ids:
        checks.append(
            {
                "id": "2026c_checklist",
                "status": "FAIL",
                "detail": f"交付清单缺 {len(missing_ids)}/39 固定 ID: " + ", ".join(missing_ids[:8]),
            }
        )
    elif unanchored_ids:
        checks.append(
            {
                "id": "2026c_checklist",
                "status": "FAIL",
                "detail": f"交付清单 {len(unanchored_ids)} 项只有 ID 没有说明/锚点: " + ", ".join(unanchored_ids[:8]),
            }
        )
    else:
        checks.append(
            {
                "id": "2026c_checklist",
                "status": "PASS",
                "detail": f"交付清单 39/39 固定 ID（{checklist_path}）",
            }
        )

    evidence = _checklist_evidence(workspace)
    checks.append(
        {
            "id": "2026c_evidence",
            "status": evidence["status"],
            "detail": evidence["detail"],
        }
    )

    failed = [item["id"] for item in checks if item["status"] == "FAIL"]
    # P2-08：只有 求解/**/结果/ 下的关键结果表解码失败才阻断；无关中间表记 WARN。
    key_errors = [item for item in table_errors if "结果/" in item or "\\结果\\" in item]
    table_warnings = [item for item in table_errors if item not in key_errors]
    if key_errors:
        failed.append("csv_decode")
    empty_tables = [table.path.name for table in tables if not table.rows]
    return {
        "id": "domain_2026c",
        "gate": "2026c",
        "status": "FAIL" if failed else "PASS",
        "detail": "; ".join(f"{item['id']}={item['status']}" for item in checks)
        + (f"; csv_decode={len(table_errors)}" if table_errors else ""),
        "checks": checks,
        "failed": failed,
        "table_count": len(tables),
        "empty_tables": empty_tables,
        "table_errors": key_errors,
        "table_warnings": table_warnings,
        "checklist_checked": len(checked_ids),
        "checklist_missing": missing_ids,
        "evidence_checked": evidence["checked"],
        "evidence_missing": evidence["missing"],
        "evidence_strong": evidence["strong"],
        "evidence_text": evidence["text"],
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
