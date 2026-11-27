"""G1 数字闸门：全文数字必须能回溯到 numbers.json / 冻结数字.json。

只读。与旧 ``numbers`` 检查的分工：

* ``numbers``：注册表里的每个值都要在论文里出现（旧口径，防止"数字没写进正文"）；
* ``traceability``（本模块）：论文里的每个数字都要能在注册表里找到，
  且同一个 key 不得在不同注册表里取不同值。这是诊断文档里的 G1。

白名单只放过结构性数字（年份、章节/图表/公式号、``第N步``、页码等）；
结果数字、参数、百分比、区间端点都必须进注册表。
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .common import (
    EXIT_FAIL,
    EXIT_INPUT,
    EXIT_OK,
    EXIT_SKIP,
    collect_tex_files,
    get_threshold,
    load_thresholds,
    print_json,
    read_text,
    setup_stdio,
    strip_tex_code_blocks,
    strip_tex_comments,
    strip_tex_non_content,
)

_VALUE_KEYS = ("值", "value", "数值", "结果")
_UNIT_KEYS = ("单位", "unit")
_SOURCE_KEYS = ("来源", "source", "文件", "file")
_META_KEYS = frozenset(
    {
        "digits", "decimals", "precision", "sig", "sig_figs", "significant", "round", "rounding",
        "id", "index", "idx", "no", "num", "order", "rank", "version", "rev", "iteration", "seed",
        "行号", "序号", "编号", "精度", "小数位", "小数位数", "有效数字", "有效位", "轮次", "版本", "随机种子",
    }
)
_REGISTRY_NAMES = ("numbers.json", "冻结数字.json")

# 指标族：只比值不认指标，会把“召回率 0.93”追到 accuracy=0.93。
# 上下文和注册 key 都出现指标词且属于不同族时，直接判不匹配。
_METRIC_TERMS: dict[str, tuple[str, ...]] = {
    "accuracy": ("accuracy", "acc", "准确率", "准确度", "balanced accuracy", "平衡准确率"),
    "precision": ("precision", "精确率", "查准率"),
    "recall": ("recall", "召回率", "灵敏度", "sensitivity", "tpr"),
    "specificity": ("specificity", "特异度", "tnr"),
    "f1": ("f1", "f1-score", "f1 score", "f₁", "调和平均", "宏平均", "macro f1", "macro-f1"),
    "auc": ("auc", "roc auc", "曲线下面积"),
    "rmse": ("rmse", "均方根误差"),
    "mae": ("mae", "平均绝对误差"),
    "mape": ("mape", "平均绝对百分比误差"),
    "r2": ("r2", "r²", "r^2", "决定系数", "拟合优度"),
    "cindex": ("c-index", "cindex", "一致性指数"),
    "hr": ("hr", "hazard ratio", "风险比"),
    "or": ("odds ratio", "优势比", "几率比"),
    "pvalue": ("p-value", "p value", "p值", "显著性"),
}

_NUMBER_RE = re.compile(r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?")
_PLACEHOLDER_RE = re.compile(r"\{\{\s*([^{}]+?)\s*\}\}")
_PAPER_SCI_TEX_RE = re.compile(
    r"(?<![\w.])([-+]?\d+(?:\.\d+)?)\s*(?:\\times|\\cdot|\*)\s*10\s*\^\s*\{?\s*([-+]?\d+)\s*\}?"
)
_PAPER_SCI_E_RE = re.compile(r"(?<![\w.])([-+]?\d+(?:\.\d+)?)[eE]([-+]?\d+)(?![\w.])")
_PAPER_PERCENT_RE = re.compile(r"[-+]?\d+(?:\.\d+)?\s*(?:\\%|[%％])")
_PAPER_PLAIN_RE = re.compile(r"[-+]?\d+(?:\.\d+)?")
_NUM_BRACKET_RE = re.compile(r"\[\s*\d+(?:\s*[-,–]\s*\d+)*\s*\]")

_BIB_ENV_RE = re.compile(r"\\begin\{thebibliography\}\s*(?:\{[^{}]*\})?(.*?)\\end\{thebibliography\}", re.S)
_MATH_ENV_RE = re.compile(
    r"\\begin{(equation|align|alignat|gather|multline|eqnarray|split|array|matrix|"
    r"pmatrix|bmatrix|vmatrix|Vmatrix|smallmatrix)\*?}.*?\\end{\1\*?}",
    re.S,
)
_DISPLAY_MATH_RE = re.compile(r"\\\[.*?\\\]", re.S)
_INLINE_MATH_RE = re.compile(r"\\\(.*?\\\)", re.S)
_DOLLAR_MATH_RE = re.compile(r"\$\$.*?\$\$|\$[^$]*\$", re.S)
_VERB_RE = re.compile(r"\\verb\*?([^A-Za-z0-9*])(.*?)\1", re.S)
_STRUCT_CMD_RE = re.compile(
    r"\\(?:section|subsection|subsubsection|paragraph|subparagraph|caption|title|author|date|"
    r"thanks|begin|end|item|label|ref|cref|Cref|eqref|autoref|pageref|includegraphics|"
    r"vspace|hspace|setlength|addtolength|fontsize|rule|texttt|url|href)\*?"
    r"(?:\s*\[[^\]]*\])?(?:\s*\{[^{}]*\})?"
)
_URL_RE = re.compile(r"https?://\S+|doi:\s*\S+", re.I)
_PATH_RE = re.compile(r"(?:^|[\s(])(?:求解|论文|审稿|results|data|scripts)/[^\s，。；、）)]+")
_YEAR_RE = re.compile(r"(?<!\d)(?:19|20)\d{2}(?!\d)")
_STRUCT_BEFORE_RE = re.compile(
    r"(?:第|问题|表|图|式|公式|方程|附录|算法|定理|假设|定义|引理|步骤|阶段|章|节|部分|页|保留)\s*[（(]?\s*$"
)
_STRUCT_AFTER_RE = re.compile(
    r"^\s*(?:章|节|部分|步|问|阶段|次|类|种|条|项|页|列|行|位小数|折|个\s*(?:问题|阶段|步骤|变量))"
)
_DECIMAL_PLACES_RE = re.compile(r"^\s*位\s*(?:小数|有效数字|有效位)")
# 指标名与数字之间可能隔着“的/为/达到/约”等词；36 字符窗口会被刻意拉开距离绕过。
_METRIC_CONTEXT_CHARS = 80


@dataclass
class NumberEntry:
    key: str
    value: float
    unit: str
    source: str
    file: str
    ordinal: int = 0
    decimals: int = 0
    source_sha256: str = ""
    source_row: int | None = None
    source_key: str = ""


@dataclass
class NumberToken:
    value: float
    decimals: int
    is_percent: bool
    start: int
    end: int
    context: str = ""


@dataclass
class Registry:
    entries: list[NumberEntry] = field(default_factory=list)
    aliases: dict[str, list[NumberEntry]] = field(default_factory=dict)
    conflicts: list[dict[str, Any]] = field(default_factory=list)
    source_issues: list[str] = field(default_factory=list)
    files: list[str] = field(default_factory=list)


def _is_scalar(value: Any) -> bool:
    if isinstance(value, bool) or value is None:
        return False
    return isinstance(value, (int, float, str))


def _parse_scalar(value: Any) -> float | None:
    """把 int/float/带单位的字符串解析成有限浮点数。"""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        number = float(value)
    else:
        text = str(value).strip().replace(",", "").replace("，", "")
        # 注册表值必须是纯标量；禁止从“误差小于0.01，单位为1”这类句子里抠第一个数字。
        match = re.fullmatch(r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?\s*(?:%|％)?", text)
        if match is None:
            return None
        number_text = match.group(0).replace("%", "").replace("％", "").strip()
        try:
            number = float(number_text)
        except ValueError:
            return None
    if not math.isfinite(number):
        return None
    return number


def _decimals_of_value(value: Any) -> int:
    """注册表原始值的小数位；JSON 的 0.90 会被读成 0.9，此时按 1 位处理。"""
    if isinstance(value, bool) or value is None:
        return 0
    if isinstance(value, int):
        return 0
    if isinstance(value, float):
        if not math.isfinite(value) or value.is_integer():
            return 0
    text = str(value).strip().replace("%", "").replace("％", "").replace(",", "").replace("，", "")
    match = re.fullmatch(r"[-+]?\d+(?:\.(\d+))?(?:[eE][-+]?\d+)?", text)
    if match:
        return len(match.group(1) or "")
    try:
        decimal = format(abs(float(text)), ".15f").rstrip("0")
    except (ValueError, TypeError):
        return 0
    return len(decimal.split(".")[1]) if "." in decimal else 0


def _unit_of(node: dict[str, Any]) -> str:
    for key in _UNIT_KEYS:
        value = node.get(key)
        if isinstance(value, str):
            return value.strip()
    return ""


def _source_of(node: dict[str, Any]) -> str:
    for key in _SOURCE_KEYS:
        value = node.get(key)
        if isinstance(value, str):
            return value.strip()
    return ""


def _registry_files(workspace: Path) -> list[Path]:
    roots = [
        workspace / "results" / "numbers.json",
        workspace / "numbers.json",
        workspace / "求解" / "numbers.json",
        workspace / "论文" / "results" / "numbers.json",
        workspace / "论文" / "numbers.json",
    ]
    files: list[Path] = [path for path in roots if path.is_file()]
    for name in _REGISTRY_NAMES:
        for path in sorted(workspace.rglob(name)):
            if path.is_file() and path not in files:
                # 跳过依赖/缓存目录
                if any(part in {"node_modules", ".git", "__pycache__", ".venv", "venv"} for part in path.parts):
                    continue
                files.append(path)
    return files


def _flatten(
    node: Any,
    path: list[str],
    file: str,
    out: list[NumberEntry],
    aliases: dict[str, list[NumberEntry]],
) -> None:
    if isinstance(node, bool) or node is None:
        return
    if isinstance(node, (int, float, str)):
        number = _parse_scalar(node)
        if number is None:
            return
        key = ".".join(part for part in path if part) or "值"
        entry = NumberEntry(
            key=key,
            value=number,
            unit="",
            source="",
            file=file,
            decimals=_decimals_of_value(node),
        )
        out.append(entry)
        aliases.setdefault(path[-1] if path else key, []).append(entry)
        return
    if isinstance(node, list):
        for index, child in enumerate(node):
            _flatten(child, [*path, str(index)], file, out, aliases)
        return
    if not isinstance(node, dict):
        return

    value_key = None
    for candidate in _VALUE_KEYS:
        if candidate in node and _is_scalar(node[candidate]):
            value_key = candidate
            break
    if value_key is not None:
        number = _parse_scalar(node[value_key])
        if number is None:
            return
        key = ".".join(part for part in path if part) or value_key
        entry = NumberEntry(
            key=key,
            value=number,
            unit=_unit_of(node),
            source=_source_of(node),
            file=file,
            decimals=_decimals_of_value(node[value_key]),
            source_sha256=str(node.get("sha256") or node.get("哈希") or "").strip(),
            source_row=_parse_row(node.get("sourceRow") or node.get("行号") or node.get("row")),
            source_key=str(node.get("sourceKey") or node.get("键") or "").strip(),
        )
        out.append(entry)
        aliases.setdefault(path[-1] if path else key, []).append(entry)
        return

    for child_key, child in node.items():
        if str(child_key).strip().lower() in _META_KEYS:
            continue
        _flatten(child, [*path, str(child_key)], file, out, aliases)


def _parse_row(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        row = int(value)
    except (TypeError, ValueError):
        return None
    return row if row >= 1 else None


def _source_number_equal(left: float, right: float) -> bool:
    return abs(left - right) <= max(1e-9, 1e-6 * max(abs(left), abs(right), 1.0))


def _csv_has_value(path: Path, value: float, key: str, source_row: int | None) -> bool:
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle))
    except (OSError, UnicodeError, csv.Error):
        return False
    if not rows:
        return False
    normalized_key = _norm_for_source(key.split(".")[-1] if key else "")
    candidates = rows
    if source_row is not None and 1 <= source_row <= len(rows):
        candidates = [rows[source_row - 1]]
    for row in candidates:
        numeric = []
        for column, raw in row.items():
            number = _parse_scalar(raw)
            if number is not None:
                numeric.append((column, number, raw))
        matched = []
        if normalized_key:
            matched = [
                item for item in numeric
                if normalized_key and normalized_key in _norm_for_source(item[0])
            ]
        for _column, number, _raw in (matched or numeric):
            if _source_number_equal(number, value):
                return True
    return False


def _json_has_value(node: Any, value: float, key: str) -> bool:
    normalized_key = _norm_for_source(key.split(".")[-1] if key else "")
    if isinstance(node, bool) or node is None:
        return False
    if isinstance(node, (int, float)):
        return _source_number_equal(float(node), value)
    if isinstance(node, str):
        number = _parse_scalar(node)
        return number is not None and _source_number_equal(number, value)
    if isinstance(node, list):
        return any(_json_has_value(item, value, key) for item in node)
    if isinstance(node, dict):
        for child_key, child in node.items():
            if normalized_key and normalized_key not in _norm_for_source(str(child_key)):
                # 仍然允许按值搜索；key 只做优先匹配，不能因为 key 不同就漏掉合法同值
                pass
            if _json_has_value(child, value, key):
                return True
    return False


def _norm_for_source(text: str) -> str:
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", text.lower())


def _validate_source(workspace: Path, entry: NumberEntry) -> str | None:
    source = entry.source.strip().replace("\\", "/")
    if not source:
        return f"{entry.key}: 缺来源"
    if source.startswith("/") or re.match(r"^[A-Za-z]:", source) or ".." in Path(source).parts:
        return f"{entry.key}: 来源必须是工作区内相对路径: {source}"
    candidate = (workspace / source).resolve()
    try:
        relative = candidate.relative_to(workspace.resolve())
    except ValueError:
        return f"{entry.key}: 来源越界: {source}"
    if relative.parts and relative.parts[0] != "求解":
        return f"{entry.key}: 来源必须在 求解/**/结果/ 下: {source}"
    if "结果" not in relative.parts or candidate.suffix.lower() not in {".csv", ".json"}:
        return f"{entry.key}: 来源必须是 求解/**/结果/*.csv|*.json: {source}"
    if not candidate.is_file():
        return f"{entry.key}: 来源文件不存在: {source}"
    if entry.source_sha256:
        try:
            digest = hashlib.sha256(candidate.read_bytes()).hexdigest()
        except OSError as error:
            return f"{entry.key}: 来源不可读: {error}"
        if digest.lower() != entry.source_sha256.lower():
            return f"{entry.key}: 来源哈希不匹配: {source}"
    if candidate.suffix.lower() == ".csv":
        if not _csv_has_value(candidate, entry.value, entry.source_key or entry.key, entry.source_row):
            return f"{entry.key}: CSV 来源找不到同值 {entry.value:g}: {source}"
    else:
        try:
            payload = json.loads(read_text(candidate))
        except (OSError, ValueError) as error:
            return f"{entry.key}: JSON 来源不可读: {error}"
        if not _json_has_value(payload, entry.value, entry.source_key or entry.key):
            return f"{entry.key}: JSON 来源找不到同值 {entry.value:g}: {source}"
    return None


def load_registry(workspace: Path) -> Registry:
    registry = Registry()
    for path in _registry_files(workspace):
        registry.files.append(str(path))
        try:
            payload = json.loads(read_text(path))
        except (OSError, ValueError) as error:
            registry.conflicts.append(
                {"key": "", "values": [], "files": [str(path)], "reason": f"不可解析: {error}"}
            )
            continue
        _flatten(payload, [], str(path), registry.entries, registry.aliases)

    for index, entry in enumerate(registry.entries, start=1):
        entry.ordinal = index

    for entry in registry.entries:
        issue = _validate_source(workspace, entry)
        if issue:
            registry.source_issues.append(issue)

    by_key: dict[str, list[NumberEntry]] = {}
    for entry in registry.entries:
        by_key.setdefault(entry.key, []).append(entry)
    for key, entries in by_key.items():
        distinct = sorted({round(entry.value, 9) for entry in entries})
        if len(distinct) > 1:
            registry.conflicts.append(
                {
                    "key": key,
                    "values": distinct,
                    "files": sorted({entry.file for entry in entries}),
                    "reason": "同一 key 在不同位置取不同值",
                }
            )
    return registry


def _decimals_of(literal: str) -> int:
    return len(literal.split(".")[1]) if "." in literal else 0


_FULLWIDTH_TRANS = str.maketrans(
    "０１２３４５６７８９．，％＋－", "0123456789.,%+-"
)

_CN_DIGITS = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}

def _cn_small_int(text: str) -> int | None:
    """解析 0–9999 的中文整数（百分之九十三、千分之一这类）。"""
    if not text or any(char not in _CN_DIGITS and char not in "十百千" for char in text):
        return None
    total = 0
    current = 0
    for char in text:
        if char in _CN_DIGITS:
            current = _CN_DIGITS[char]
        else:
            unit = {"十": 10, "百": 100, "千": 1000}[char]
            total += (current or 1) * unit
            current = 0
    return total + current


def _normalize_numeric_chars(text: str) -> str:
    """全角数字/中文百分数/千分数 → ASCII 数字，避免非 ASCII 数字逃过数字门。"""
    text = text.translate(_FULLWIDTH_TRANS)
    def percent_repl(match: re.Match[str]) -> str:
        value = _cn_small_int(match.group(1))
        return f"{value}%" if value is not None else match.group(0)
    text = re.sub(r"百分之([零一二三四五六七八九十百千两]+)", percent_repl, text)
    def per_mille_repl(match: re.Match[str]) -> str:
        value = _cn_small_int(match.group(1))
        return f"{value / 1000:g}" if value is not None else match.group(0)
    text = re.sub(r"千分之([零一二三四五六七八九十百千两]+)", per_mille_repl, text)
    return text


def _norm_thousands(text: str) -> str:
    text = _normalize_numeric_chars(text).replace("\\,", "  ").replace("{,}", "  ")
    return re.sub(r"(?<=\d),(?=\d{3}(?!\d))", " ", text)


def _protect_bare_percent(text: str) -> str:
    """LaTeX 里裸 % 是注释；但作者常把 85% 直接写进正文，先保护成 \\%。"""
    return re.sub(r"(?<=\d)\s*%", "\\%", text)


def _strip_for_tokens(text: str) -> str:
    text = _protect_bare_percent(text)
    text = strip_tex_comments(text)
    text = _BIB_ENV_RE.sub(" ", text)
    text = strip_tex_code_blocks(text)
    text = _MATH_ENV_RE.sub(" ", text)
    text = _DISPLAY_MATH_RE.sub(" ", text)
    text = _INLINE_MATH_RE.sub(" ", text)
    text = _DOLLAR_MATH_RE.sub(" ", text)
    text = strip_tex_non_content(text)
    text = _VERB_RE.sub(" ", text)
    text = _STRUCT_CMD_RE.sub(" ", text)
    text = _NUM_BRACKET_RE.sub(" ", text)
    text = _URL_RE.sub(" ", text)
    text = _PATH_RE.sub(" ", text)
    return text


def _blank(source: str, matches: list[re.Match[str]]) -> str:
    chars = list(source)
    for match in matches:
        for index in range(*match.span()):
            chars[index] = " "
    return "".join(chars)


def _extract_tokens(text: str, already_stripped: bool = False) -> list[NumberToken]:
    body = _norm_thousands(text if already_stripped else _strip_for_tokens(text))
    found: list[NumberToken] = []

    def add(match: re.Match[str], value: float | None, decimals: int, is_percent: bool) -> None:
        if value is None or not math.isfinite(value):
            return
        start, end = match.span()
        context = body[max(0, start - _METRIC_CONTEXT_CHARS): min(len(body), end + _METRIC_CONTEXT_CHARS)].replace("\n", " ")
        found.append(
            NumberToken(
                value=value,
                decimals=decimals,
                is_percent=is_percent,
                start=start,
                end=end,
                context=context,
            )
        )

    sci_tex = list(_PAPER_SCI_TEX_RE.finditer(body))
    for match in sci_tex:
        try:
            value = float(match.group(1)) * 10.0 ** int(match.group(2))
        except (ValueError, OverflowError):
            value = None
        add(match, value, _decimals_of(match.group(1)), False)
    stage = _blank(body, sci_tex)

    sci_e = list(_PAPER_SCI_E_RE.finditer(stage))
    for match in sci_e:
        try:
            value = float(match.group(1)) * 10.0 ** int(match.group(2))
        except (ValueError, OverflowError):
            value = None
        add(match, value, _decimals_of(match.group(1)), False)
    stage = _blank(stage, sci_e)

    percents = list(_PAPER_PERCENT_RE.finditer(stage))
    for match in percents:
        numeral = re.search(r"[-+]?\d+(?:\.\d+)?", match.group(0))
        if numeral is None:
            continue
        add(match, _parse_scalar(numeral.group(0)), _decimals_of(numeral.group(0)), True)
    stage = _blank(stage, percents)

    for match in _PAPER_PLAIN_RE.finditer(stage):
        add(match, _parse_scalar(match.group(0)), _decimals_of(match.group(0)), False)
    return found


def _is_structural(token: NumberToken, text: str) -> bool:
    value = token.value
    before = text[max(0, token.start - 18): token.start]
    after = text[token.end: token.end + 24]
    # P0-04：1900–2100 的整数只有在明确年份上下文才放行。
    # “样本总数为 2026 段”不是年份，必须继续参与溯源。
    if abs(value - round(value)) < 1e-9 and 1900 <= value <= 2100:
        if re.match(r"^\s*(?:年|年度|年份)", after):
            return True
        if re.search(r"(?:年|年度|年份)\s*$", before):
            return True
        # 年份区间“2023–2025 年”的第二个数由前一数字上下文兜住
        if re.search(r"(?:19|20)\d{2}\s*[-–—~至]\s*$", before):
            return True
    # 0-1 变量、0–1 规划这类方法记号，负号不是结果的符号
    if value < 0 and before.rstrip()[-1:].isdigit():
        return True
    if abs(value - round(value)) < 1e-9 and re.match(r"^\s*[-–]\s*\d", after):
        return True
    if _STRUCT_BEFORE_RE.search(before) and (
        _DECIMAL_PLACES_RE.match(after)
        or (
            abs(value - round(value)) < 1e-9
            and (_STRUCT_AFTER_RE.match(after) is not None or abs(value) <= 99)
        )
        or (
            _STRUCT_AFTER_RE.match(after) is not None
            and re.match(r"^\s*(?:章|节|部分|式|公式|方程|表|图)", _STRUCT_AFTER_RE.match(after).group(0))
        )
    ):
        return True
    if (
        abs(value - round(value)) < 1e-9
        and _STRUCT_AFTER_RE.match(after)
        and abs(value) <= 99
    ):
        return True
    # 月份/日期：2023 年 1 月至 6 月、7 月数据
    if 1 <= abs(value) <= 31 and re.match(r"^\s*(?:月|日)", after):
        return True
    return False


def _metric_family(text: str) -> str | None:
    """从 key/上下文里识别指标族；只返回第一个命中的族。"""
    normalized = text.lower().replace("_", " ")
    for family, terms in _METRIC_TERMS.items():
        if any(term.lower() in normalized for term in terms):
            return family
    return None


def _metric_family_near(text: str, anchor: int) -> str | None:
    """取离数字最近的指标族。

    上下文窗口会同时包含“召回率 0.93，准确率 0.88”，不能按固定顺序取第一个族；
    否则 0.93 会被误判成 accuracy，或反过来。
    """
    hits: list[tuple[int, str]] = []
    boundary = "。！？；;\n"
    for family, terms in _METRIC_TERMS.items():
        for term in terms:
            for match in re.finditer(re.escape(term), text, re.I):
                distance = min(abs(match.start() - anchor), abs(match.end() - anchor))
                if distance > 60:
                    continue
                # 指标名与数字之间跨句号/分号/换行时，不是同一个指标，不能拿来做族匹配。
                if match.end() <= anchor:
                    between = text[match.end():anchor]
                else:
                    between = text[anchor:match.start()]
                if any(char in between for char in boundary):
                    continue
                hits.append((distance, family))
    return min(hits)[1] if hits else None


def _match_kind(entry: NumberEntry, token: NumberToken) -> str | None:
    """返回 exact / rounded；None 表示不匹配。

    ``rounded`` 不是数值不匹配，而是注册值有更高精度、论文只写了更少小数位。
    1.3.1 起把这种情况升级为 SUSPECT：0.934 写成 0.93 不能再静默 PASS。
    """
    # 指标名必须对得上：上下文写“召回率 0.93”，注册表只有 accuracy=0.93 时不能算追溯成功。
    context_start = max(0, token.start - _METRIC_CONTEXT_CHARS)
    context_family = _metric_family_near(token.context, token.start - context_start)
    entry_family = _metric_family(entry.key)
    # 正文有明确指标族、注册 key 却是 q1.score 这类中性名时，不能靠“没写错族”
    # 直接放行；要么 key 带指标族，要么该数字只能视为未溯源。
    if context_family and not entry_family:
        return None
    if context_family and entry_family and context_family != entry_family:
        return None
    try:
        # 整数 token 不能靠四舍五入“匹配”一个小数注册值：0 不应匹配 0.064。
        if (
            token.decimals == 0
            and abs(entry.value - round(entry.value)) > 1e-9
            and not (token.is_percent and abs(entry.value) < 1.0)
        ):
            return None
        candidates: list[tuple[float, int]] = [(entry.value, entry.decimals)]
        if token.is_percent and abs(entry.value) < 1.0:
            candidates.append((entry.value * 100.0, entry.decimals))
        if not token.is_percent and entry.unit.strip() in {"%", "％"} and abs(entry.value) >= 1.0:
            candidates.append((entry.value / 100.0, entry.decimals))
        for actual, entry_decimals in candidates:
            if abs(round(actual, token.decimals) - round(token.value, token.decimals)) >= 1e-9:
                continue
            if entry_decimals > token.decimals and token.decimals >= 1 and abs(actual - token.value) > 1e-12:
                return "rounded"
            return "exact"
    except (ValueError, OverflowError):
        return None
    return None


def _matches(entry: NumberEntry, token: NumberToken) -> bool:
    return _match_kind(entry, token) is not None


def _resolve_placeholder(key: str, registry: Registry) -> bool:
    exact = [entry for entry in registry.entries if entry.key == key]
    if exact:
        return True
    alias = registry.aliases.get(key) or []
    return len(alias) == 1


def check_traceability(
    problem_dir: Path,
    paper_dir: Path,
    thresholds: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """G1 检查（返回 ``id=traceability`` 的检查结果）。"""
    main = (paper_dir / "论文.tex").resolve()
    if not main.is_file():
        return {"id": "traceability", "status": "N/A", "detail": "无 论文.tex"}

    registry = load_registry(problem_dir)
    if not registry.files:
        # 有 {{key}} 占位但连注册表都没有：这是明确的失败，不是 N/A
        paper_text = "\n".join(strip_tex_comments(read_text(path)) for path in collect_tex_files(paper_dir))
        if _PLACEHOLDER_RE.search(paper_text):
            return {
                "id": "traceability",
                "status": "FAIL",
                "detail": "正文含 {{key}} 占位，但没有 numbers.json/冻结数字.json",
            }
        return {
            "id": "traceability",
            "status": "N/A",
            "detail": "无 numbers.json 或 冻结数字.json",
        }

    paper_text = "\n".join(
        strip_tex_comments(_protect_bare_percent(read_text(path))) for path in collect_tex_files(paper_dir)
    )
    placeholders = _PLACEHOLDER_RE.findall(paper_text)
    unknown_placeholders = sorted({value.strip() for value in placeholders if not _resolve_placeholder(value.strip(), registry)})
    # TeX 自身的嵌套花括号（如 \frac{a}{b}）会产生大量 }}，不能当作占位符；
    # 只有确实存在 {{key}} 占位时才要求括号计数闭合。
    malformed = bool(placeholders) and (
        paper_text.count("{{") != len(placeholders) or paper_text.count("}}") != len(placeholders)
    )

    # 占位符本身不参与数字 token 扫描（否则 {{q1}} 的 1 会被当成结果数字）
    token_text = _PLACEHOLDER_RE.sub(lambda match: " " * len(match.group(0)), paper_text)
    stripped_text = _norm_thousands(_strip_for_tokens(token_text))
    tokens = _extract_tokens(stripped_text, already_stripped=True)

    untraceable: list[dict[str, Any]] = []
    precision_warnings: list[dict[str, Any]] = []
    for token in tokens:
        if _is_structural(token, stripped_text):
            continue
        matched_kinds = [
            (entry, kind)
            for entry in registry.entries
            if (kind := _match_kind(entry, token)) is not None
        ]
        if not matched_kinds:
            untraceable.append(
                {
                    "value": token.value,
                    "percent": token.is_percent,
                    "decimals": token.decimals,
                    "context": token.context.strip()[:120],
                }
            )
            continue
        if any(kind == "exact" for _, kind in matched_kinds):
            continue
        entry = matched_kinds[0][0]
        precision_warnings.append(
            {
                "value": token.value,
                "entry_value": entry.value,
                "key": entry.key,
                "token_decimals": token.decimals,
                "entry_decimals": entry.decimals,
                "context": token.context.strip()[:120],
            }
        )

    issues: list[str] = []
    if unknown_placeholders:
        issues.append("未知占位 key: " + ", ".join(unknown_placeholders[:5]))
    if malformed:
        issues.append("{{key}} 占位括号不配对")
    if registry.source_issues:
        issues.append(f"来源回源失败 {len(registry.source_issues)} 处: " + "; ".join(registry.source_issues[:5]))
    max_key_conflicts = int(get_threshold(thresholds, "traceability", "maxKeyConflicts", 0))
    if len(registry.conflicts) > max_key_conflicts:
        issues.append(
            f"同 key 不同值 {len(registry.conflicts)} 处（上限 {max_key_conflicts}）: "
            + "; ".join(
                f"{item.get('key') or '?'}={item.get('values')}" for item in registry.conflicts[:5]
            )
        )

    max_untraceable = int(get_threshold(thresholds, "traceability", "maxUntraceable", 0))
    if len(untraceable) > max_untraceable:
        issues.append(f"未溯源数字 {len(untraceable)} 个（上限 {max_untraceable}）")

    status = "FAIL" if issues else ("SUSPECT" if precision_warnings else "PASS")
    detail = (
        f"数字 token={len(tokens)}，未溯源={len(untraceable)}，显示精度降级={len(precision_warnings)}；"
        f"注册键={len({entry.key for entry in registry.entries})}，同键冲突={len(registry.conflicts)}；"
        f"占位={len(placeholders)}，未知={len(unknown_placeholders)}"
    )
    if issues:
        detail += "；" + "；".join(issues[:4])
    if untraceable:
        samples = []
        for item in untraceable[:5]:
            samples.append(f"{item['value']:g}（{item['context'] or '无上下文'}）")
        detail += "；样例: " + "; ".join(samples)
    if precision_warnings:
        samples = []
        for item in precision_warnings[:5]:
            samples.append(
                f"{item['entry_value']:g}→{item['value']:g}（{item['key']}，"
                f"{item['entry_decimals']}→{item['token_decimals']} 位）"
            )
        detail += "；精度警示: " + "; ".join(samples)
    return {
        "id": "traceability",
        "status": status,
        "detail": detail,
        "tokens": len(tokens),
        "untraceable": untraceable,
        "registry_keys": len({entry.key for entry in registry.entries}),
        "key_conflicts": registry.conflicts,
        "source_issues": registry.source_issues,
        "placeholders": len(placeholders),
        "unknown_placeholders": unknown_placeholders,
        "precision_warnings": precision_warnings,
    }


def _parser():
    import argparse

    parser = argparse.ArgumentParser(description="G1 数字闸门（全文数字回溯 numbers.json）")
    parser.add_argument("problem", help="赛题工作区，如 2026A")
    parser.add_argument("--root", default=".", help="项目根目录（默认当前目录）")
    parser.add_argument("--thresholds", default=None, help="thresholds.json 路径（默认按约定查找）")
    parser.add_argument("--json", action="store_true", help="输出 JSON（默认行为）")
    return parser


def main() -> None:
    from .verify_all import resolve_workspace

    args = _parser().parse_args()
    try:
        workspace = resolve_workspace(Path(args.root).resolve(), args.problem)
        result = check_traceability(workspace, workspace / "论文", load_thresholds(args.thresholds))
    except ValueError as error:
        print_json({"id": "traceability", "status": "ERROR", "detail": str(error)})
        raise SystemExit(EXIT_INPUT)
    print_json(result)
    if result["status"] == "PASS":
        raise SystemExit(EXIT_OK)
    if result["status"] == "SUSPECT":
        raise SystemExit(EXIT_SKIP)
    raise SystemExit(EXIT_FAIL)


if __name__ == "__main__":
    setup_stdio()
    main()
