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
    head_text = _norm((title_match.group(1) if title_match else "") + " " + (abstract_match.group(1) if abstract_match else ""))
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
    joined = _norm(" ".join(header))
    return all(any(_norm(alias) in joined for alias in group) for group in groups)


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


_CHECKLIST_EVIDENCE_RE = re.compile(
    r"`[^`]+`|\.csv|\.json|\.png|\.tex|求解/|trial|call_?type|wav|特征表|缺失率|Kruskal|Dunn|Holm|"
    r"McNemar|bootstrap|AICc|LOOCV|ROC|CI|Urick|SNR|GLMM|AFT|LMM|Dirichlet|负二项|随机效应|"
    r"混淆矩阵|macro|balanced|recall|p\s*值|效应量|样本量|阈值|半径|N_eff|p_r|p_a|SD|地图|规则表|噪声|"
    r"监督|分组|接口|相关|曲线|拟合|响应|缺失|因果|模型|检验|数据|表|图|样本|报告|处理|条件|选择|"
    r"理由|说明|定义|来源|参数|残差|协变量|交叉|水平|个体|行为|分类|距离|权重|地图",
    re.I,
)


def _checklist(workspace: Path) -> tuple[list[str], list[str], list[str], Path | None]:
    candidates = [
        workspace / "审稿" / "2026C_交付清单.md",
        workspace / "求解" / "2026C_交付清单.md",
        workspace / "2026C_交付清单.md",
    ]
    for path in candidates:
        if not path.is_file():
            continue
        text = _strip_markdown_noise(path.read_text(encoding="utf-8", errors="replace"))
        checked: list[str] = []
        unanchored: list[str] = []
        for match in re.finditer(r"^\s*-\s*\[[xX]\]\s*(Q[1-4]-\d{2})\b(.*)$", text, re.M):
            item = match.group(1)
            checked.append(item)
            rest = match.group(2).strip()
            meaningful = len(re.findall(r"[\u4e00-\u9fffA-Za-z0-9]", rest))
            if not re.match(r"不适用\s*[：:]", rest) and (
                meaningful < 8 or not _CHECKLIST_EVIDENCE_RE.search(rest)
            ):
                unanchored.append(item)
        return sorted(set(checked)), [item for item in CHECKLIST_IDS if item not in checked], unanchored, path
    return [], list(CHECKLIST_IDS), [], None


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
        [("true", "actual", "真实", "实际"), ("pred", "预测")],
        min_rows=3,
    )
    q1_importance = _find(tables, [("feature", "特征"), ("importance", "重要性", "shap")], min_rows=2)
    q1_metrics_numeric = bool(
        q1_metrics
        and _numeric_values(q1_metrics, ("accuracy", "准确率"), minimum=0, maximum=1)
        and _numeric_values(q1_metrics, ("f1", "宏平均", "macro"), minimum=0, maximum=1)
        and max(_numeric_values(q1_metrics, ("accuracy", "准确率"), minimum=0, maximum=1), default=0) > 0
    )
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

    q2_fidelity = _find(
        tables,
        [("distance", "距离"), ("fidelity", "保真度", "composite")],
        min_rows=2,
    )
    q2_threshold = _find(
        tables,
        [("threshold", "阈值", "tier", "档"), ("fidelity", "保真度", "识别")],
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
        and _numeric_values(q2_threshold, ("threshold", "阈值"), minimum=0, maximum=1)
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
        [("response", "响应", "behavior", "行为"), _TRIAL_MARKERS],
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

    q4_effect = _find(
        tables,
        [("scenario", "情景"), ("effectiveness", "有效性", "index", "指数"), ("radius", "半径"), ("expected", "期望", "responder", "个体")],
        min_rows=2,
    )
    q4_numeric = bool(
        q4_effect
        and _numeric_values(q4_effect, ("effectiveness", "有效性", "index", "指数"), minimum=0, maximum=1)
        and max(_numeric_values(q4_effect, ("effectiveness", "有效性", "index", "指数"), minimum=0, maximum=1), default=0) > 0
        and _numeric_values(q4_effect, ("radius", "半径"), minimum=0)
        and _numeric_values(q4_effect, ("expected", "期望", "responder", "个体"), minimum=0)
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
    if table_errors:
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
        "table_errors": table_errors,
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
