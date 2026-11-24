"""跨位置一致性检查 — 把"表/引文/措辞与最新产物不同步"变成可判定的规则。

背景（C 席 71.80 的四类扣分里，有三类现有门禁抓不到）:

- ``numbers`` 只校验"文中数字能在冻结库里找到"，同一量在两处取值不同仍会 PASS；
- ``format`` 只查摘要含数字，不查数字彼此是否自洽；
- ``placeholder`` 只覆盖占位符，不覆盖"情景标签说满、数值却只有一半"。

本模块补四个高精度判据:

1. **绝对化措辞**：``full/fully/complete/100%/全部/完全/彻底`` 与 0<p<95 的
   百分数同句 → FAIL（"full electrification" 标在 50.07% 上就是这一类）；
2. **区间算术**：``from A to B (C, P%)`` 必须满足 ``C≈A−B`` 且 ``P≈C/A``；
   旧数、手改单个端点都会在这里露出来；
3. **生成物溯源**：``% frozen-source: <path> sha256:<64hex>`` 的哈希必须与
   源文件当前内容一致——表/引文是旧副本时源文件已变、哈希不匹配；
4. **手抄引文**：``quote`` 块里出现 ≥N 个"带千分位/小数"的数却没有
   ``frozen-source`` 声明 → FAIL（提醒改用 ``\\lstinputlisting`` 或补戳）。

只读论文.tex（含分章 \\input 文件），不改任何文件。
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

from review_loop.common import get_threshold, read_text

# ── 判据 1：绝对化措辞 ────────────────────────────────────────────────
_ABSOLUTE = re.compile(
    r"(?<![A-Za-z])(?:full|fully|complete|completely|entire|entirely)(?![A-Za-z])"
    r"|100\s*\\?%"
    r"|全部|完全|彻底|全面",
    re.IGNORECASE,
)
_PERCENT = re.compile(r"([0-9]+(?:\.[0-9]+)?)\s*\\?%")

# ── 判据 2：区间算术 ──────────────────────────────────────────────────
_NUM = r"[0-9][0-9,]*(?:\.[0-9]+)?"
_FROM_TO_EN = re.compile(
    rf"from\s+({_NUM})\s+to\s+({_NUM})\s*[^\n(]{{0,40}}\(\s*({_NUM})\s*[^\n,)]{{0,25}},\s*({_NUM})\s*\\?%",
    re.IGNORECASE,
)
_FROM_TO_CN = re.compile(
    rf"从\s*({_NUM})\s*(?:降至|降到|减少到|下降至)\s*({_NUM})\s*[（(]\s*({_NUM})\s*[^，,)]{{0,25}}[，,]\s*({_NUM})\s*\\?%"
)

# ── 判据 3：生成物溯源 ────────────────────────────────────────────────
_SOURCE_STAMP = re.compile(r"%\s*frozen-source:\s*(\S+)\s+sha256:([0-9a-fA-F]{64})")
_RICH_NUMBER = re.compile(r"\d{1,3}(?:,\d{3})+|\d+\.\d+")

_CODE_BLOCK = re.compile(r"\\begin\{(?:lstlisting|minted|verbatim)\}.*?\\end\{(?:lstlisting|minted|verbatim)\}", re.DOTALL)
_QUOTE_BLOCK = re.compile(r"\\begin\{quote\}(.*?)\\end\{quote\}", re.DOTALL)

# ── 判据 5：claim 映射表 ──────────────────────────────────────────────
_CLAIM_NUMBER = re.compile(r"[0-9]+(?:,[0-9]{3})*(?:\.[0-9]+)?")
_CLAIM_NAMES = ("letter_claims.csv", "表18_信函数字核对.csv")
_TABLE_BLOCK = re.compile(r"\\begin\{table\}(.*?)\\end\{table\}", re.DOTALL)
_MANUAL_STAMP = re.compile(r"%\s*frozen-source:\s*manual\b", re.IGNORECASE)


def _strip_comment(line: str) -> str:
    """去掉未转义的 ``%`` 之后的内容（``\\%`` 是正文里的百分号）。"""
    index = 0
    while True:
        index = line.find("%", index)
        if index < 0:
            return line
        backslashes = 0
        cursor = index - 1
        while cursor >= 0 and line[cursor] == "\\":
            backslashes += 1
            cursor -= 1
        if backslashes % 2 == 0:
            return line[:index]
        index += 1


def _clean(text: str) -> str:
    """剥注释与代码块，保留行数（便于报行号）。"""
    text = _CODE_BLOCK.sub(lambda match: "\n" * match.group(0).count("\n"), text)
    return "\n".join(_strip_comment(line) for line in text.splitlines())


def _normalize(text: str) -> str:
    """把 LaTeX 的千分位 ``\\,`` 与不断行空格 ``~`` 换成普通字符（行数不变）。"""
    return text.replace("\\,", ",").replace("~", " ")


def _line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def _to_float(literal: str) -> float:
    return float(literal.replace(",", "").replace("\\,", "").replace(" ", ""))


def _iter_tex_files(paper_dir: Path) -> list[Path]:
    main = paper_dir / "论文.tex"
    files = [main] if main.is_file() else []
    for path in sorted(paper_dir.glob("*.tex")):
        if path != main and path.is_file():
            files.append(path)
    return files


def _sentences(text: str):
    """按句号切句；小数点后的点不算句末（后面紧跟数字或空白+小写不算）。"""
    start = 0
    for match in re.finditer(r"[。！？]|[.!?](?=\s+[A-Z0-9\\(])", text):
        yield start, match.end()
        start = match.end()
    if start < len(text):
        yield start, len(text)


def _check_absolute(text: str, filename: str, maximum: float) -> list[str]:
    issues: list[str] = []
    for start, end in _sentences(text):
        sentence = text[start:end]
        word = _ABSOLUTE.search(sentence)
        if not word:
            continue
        for percent_match in _PERCENT.finditer(sentence):
            value = float(percent_match.group(1))
            if 0 < value < maximum:
                line = _line_of(text, start + word.start())
                issues.append(
                    f"{filename}:{line} 绝对化措辞「{word.group(0)}」与 {value:g}% 同句（<{maximum:g}%）"
                )
                break
    return issues


def _check_arithmetic(text: str, filename: str, tolerance: float) -> list[str]:
    issues: list[str] = []
    for pattern in (_FROM_TO_EN, _FROM_TO_CN):
        for match in pattern.finditer(text):
            begin, end, saved, percent = (_to_float(item) for item in match.groups())
            line = _line_of(text, match.start())
            delta = abs((begin - end) - saved)
            allowed = max(0.5, abs(saved) * tolerance / 100.0)
            if delta > allowed:
                issues.append(
                    f"{filename}:{line} 区间算术不符: {begin:g} → {end:g} 之差应为 {begin - end:g}，文中写 {saved:g}"
                )
                continue
            if begin:
                expected = saved / begin * 100.0
                if abs(expected - percent) > tolerance:
                    issues.append(
                        f"{filename}:{line} 降幅不符: {saved:g}/{begin:g} = {expected:.2f}%，文中写 {percent:g}%"
                    )
    return issues


def _check_sources(paper_dir: Path, text: str, filename: str) -> list[str]:
    """text 必须是原文（含注释），否则 frozen-source 会被注释剥离吃掉。"""
    issues: list[str] = []
    roots = [paper_dir, paper_dir.parent]
    for match in _SOURCE_STAMP.finditer(text):
        raw_path, digest = match.group(1), match.group(2).lower()
        line = _line_of(text, match.start())
        target = None
        for root in roots:
            candidate = (root / raw_path).resolve()
            if candidate.is_file():
                target = candidate
                break
        if target is None:
            issues.append(f"{filename}:{line} frozen-source 指向的文件不存在: {raw_path}")
            continue
        actual = hashlib.sha256(target.read_bytes()).hexdigest()
        if actual != digest:
            issues.append(
                f"{filename}:{line} 源文件已更新但本段未重新生成（sha256 不匹配）: {raw_path}"
            )
    return issues


def _check_quotes(text: str, filename: str, minimum: int) -> list[str]:
    """text 必须是原文：溯源戳写在注释里，剥注释后就看不到。"""
    issues: list[str] = []
    for match in _QUOTE_BLOCK.finditer(text):
        body = match.group(1)
        rich = _RICH_NUMBER.findall(body)
        if len(rich) < minimum:
            continue
        line = _line_of(text, match.start())
        # 溯源戳允许写在 \begin{quote} 前 5 行内，或块内首行
        prefix = text[: match.start()].splitlines()[-5:]
        if any("frozen-source" in item for item in prefix) or "frozen-source" in body:
            continue
        issues.append(
            f"{filename}:{line} 引文含 {len(rich)} 个数字但未声明 frozen-source（手抄易与生成文件分叉）"
        )
    return issues


def _flatten_numbers(node: Any, prefix: str, out: dict[str, float]) -> None:
    """把冻结数字 JSON 摊平成 ``Q5.co2_saved_t -> 134827.6``。"""
    if isinstance(node, bool):
        return
    if isinstance(node, (int, float)):
        out[prefix] = float(node)
        return
    if isinstance(node, dict):
        for key, value in node.items():
            _flatten_numbers(value, f"{prefix}.{key}" if prefix else str(key), out)
        return
    if isinstance(node, str):
        text = node.strip()
        if _CLAIM_NUMBER.fullmatch(text):
            out[prefix] = float(text.replace(",", ""))


def _check_table_stamps(text: str, filename: str, minimum: int) -> list[str]:
    """数字表格必须声明来源：要么 frozen-source + sha256，要么显式 manual。

    表格是"重算后最容易忘"的产物——q2.py 重跑、表没重新生成，旧行就留在
    论文里。要求作者对大表做一次显式选择：可溯源（哈希会校验）或承认手填。
    """
    issues: list[str] = []
    for match in _TABLE_BLOCK.finditer(text):
        body = _clean(match.group(1))
        count = len(_CLAIM_NUMBER.findall(body))
        if count < minimum:
            continue
        line = _line_of(text, match.start())
        prefix = text[: match.start()].splitlines()[-8:]
        has_hash = any(_SOURCE_STAMP.search(item) for item in prefix) or _SOURCE_STAMP.search(body)
        has_manual = any(_MANUAL_STAMP.search(item) for item in prefix) or _MANUAL_STAMP.search(body)
        if not (has_hash or has_manual):
            issues.append(
                f"{filename}:{line} 表格含 {count} 个数字但未声明 frozen-source（重算后易残留旧行）"
            )
    return issues


def _check_claims(workspace: Path) -> list[str]:
    """claim 映射表（信中数字 → 冻结键）的数值必须与冻结值一致。

    这是 Q6 那类"信里印 56,880、产物是 57,539"的直接判据：映射表自己
    写着期望值，和冻结数字一比就露馅，不依赖正文有没有出现新值。
    """
    import csv
    import json

    solve_dir = workspace / "求解"
    search_root = solve_dir if solve_dir.is_dir() else workspace
    frozen: dict[str, float] = {}
    for path in sorted(search_root.rglob("冻结数字.json")):
        try:
            payload = json.loads(read_text(path))
        except (OSError, ValueError):
            continue
        _flatten_numbers(payload, "", frozen)
    if not frozen:
        return []

    issues: list[str] = []
    for path in sorted(search_root.rglob("*.csv")):
        if path.name not in _CLAIM_NAMES:
            continue
        try:
            rows = list(csv.reader(read_text(path).splitlines()))
        except OSError:
            continue
        for row in rows[1:]:
            if len(row) < 2:
                continue
            label, key = row[0].strip(), row[1].strip()
            literals = _CLAIM_NUMBER.findall(label)
            if not literals or not key:
                continue
            expected = frozen.get(key)
            if expected is None:
                issues.append(f"{path.name} 冻结键不存在: {key}")
                continue
            literal = literals[0]
            decimals = len(literal.split(".")[1]) if "." in literal else 0
            if abs(round(expected, decimals) - float(literal.replace(",", ""))) > 1e-9:
                issues.append(
                    f"{path.name} 「{label}」与 {key}={expected:g} 不符"
                )
    return issues


def check_consistency(
    paper_dir: Path,
    thresholds: dict[str, Any] | None = None,
    workspace: Path | None = None,
) -> dict[str, Any]:
    """跑五个判据，返回 ``{"id": "consistency", "status", "detail"}``。"""
    files = _iter_tex_files(paper_dir)
    if not files:
        return {"id": "consistency", "status": "N/A", "detail": "无 论文.tex"}

    maximum = float(get_threshold(thresholds, "consistency", "absoluteMaxPercent", 95))
    tolerance = float(get_threshold(thresholds, "consistency", "arithmeticTolerancePct", 0.5))
    quote_minimum = int(get_threshold(thresholds, "consistency", "quoteNumberThreshold", 3))
    table_minimum = int(get_threshold(thresholds, "consistency", "tableStampMinNumbers", 12))
    root = Path(workspace) if workspace else paper_dir.parent

    issues: list[str] = []
    for path in files:
        raw = read_text(path)
        text = _normalize(_clean(raw))
        issues += _check_absolute(text, path.name, maximum)
        issues += _check_arithmetic(text, path.name, tolerance)
        issues += _check_sources(paper_dir, raw, path.name)
        issues += _check_quotes(raw, path.name, quote_minimum)
        issues += _check_table_stamps(raw, path.name, table_minimum)
    issues += _check_claims(root)

    status = "FAIL" if issues else "PASS"
    detail = f"跨位置一致性 {len(issues)} 处冲突" if issues else "绝对化措辞/区间算术/生成物溯源/引文/claim 映射六类均未命中"
    if issues:
        detail += ": " + "; ".join(issues[:3])
        if len(issues) > 3:
            detail += f" …(+{len(issues) - 3})"
    return {"id": "consistency", "status": status, "detail": detail}
