"""跨位置一致性检查 — 把"表/引文/措辞与最新产物不同步"变成可判定的规则。

背景（C 席 71.80 的四类扣分里，有三类现有门禁抓不到）:

- ``numbers`` 只校验"文中数字能在冻结库里找到"，同一量在两处取值不同仍会 PASS；
- ``format`` 只查摘要含数字，不查数字彼此是否自洽；
- ``placeholder`` 只覆盖占位符，不覆盖"情景标签说满、数值却只有一半"。

本模块补六个高精度判据:

1. **绝对化措辞**：``full/fully/complete/entire/100%/全部/完全/彻底/全面`` 落在
   "可部分化"的普及/电动化/渗透率类名词上，且与 0<p<95 的百分数同句 → FAIL
   （"full electrification" 标在 50.07% 上就是这一类）。为压误报：绝对词前有
   否定/近似词（not fully、nearly、接近）、或两个数字带不同年份锚点时不报；
2. **区间算术**：``from A to B (C, P%)`` 必须满足 ``C≈|A−B|`` 且 ``P≈C/A``；
   两端都是年份时按年份跨度判（``2011→2023`` 为 12 或含首尾 13 年），不套降幅公式；
   旧数、手改单个端点都会在这里露出来；
3. **生成物溯源**：``% frozen-source: <path> sha256:<64hex>`` 的哈希必须与
   源文件当前内容一致——表/引文是旧副本时源文件已变、哈希不匹配；
4. **手抄引文**：``quote`` 块里出现 ≥N 个"带千分位/小数"的数却没有
   ``frozen-source`` 声明 → FAIL（提醒改用 ``\\lstinputlisting`` 或补戳）；
5. **claim 映射表**：``letter_claims.csv``/``表18_信函数字核对.csv`` 里
   "信中数字 → 冻结键" 的字面量必须等于冻结值（冻结存分数、信里印百分数也算对）；
6. **数字表格溯源**：含 ≥N 个数字的 ``table`` 必须声明 ``frozen-source``（哈希或 ``manual``）。

只读从 ``论文.tex`` 沿 ``\\input`` 递归收集到的文件（与 format/numbers 同一口径，
目录里未参与编译的旧稿不算论文），不改任何文件。
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
from pathlib import Path
from typing import Any

from review_loop.common import (
    collect_tex_files,
    get_threshold,
    read_text,
    strip_tex_non_content,
)

# ── 判据 1：绝对化措辞 ────────────────────────────────────────────────
_ABSOLUTE_EN = re.compile(
    r"(?<![A-Za-z])(?:full|fully|complete|completely|entire|entirely)(?![A-Za-z])", re.IGNORECASE
)
_ABSOLUTE_CN = re.compile(r"全部|完全|彻底|全面")
_HUNDRED = re.compile(r"(?<![\d.])(?:100|100\.0+)\s*\\?%")
_PERCENT = re.compile(r"([0-9]+(?:\.[0-9]+)?)\s*\\?%")
# 只有"整体可以只完成一部分"的名词（电动化/渗透率/普及/转型…）才可能与 <95% 的占比矛盾；
# "full sample covers 62.19%"、"全面分析"这类搭配里的绝对词不描述完成度，不报。
_SHARE_NOUN_EN = (
    r"(?:electrif\w*|decarboniz\w*|penetrat\w*|adopt\w*|coverage|shares?|transition\w*|"
    r"compliance|participation|attainment|saturat\w*|replacement|substitution|conversion)(?![A-Za-z])"
)
_SHARE_NOUN_CN = (
    r"(?:电动化|电气化|脱碳|普及|转型|渗透|达标|覆盖|取代|替代|占比|份额|占有率|"
    r"渗透率|普及率|覆盖率|采纳率|达标率|保有量|装机)"
)
# 否定/近似/目标语气：绝对词前面是这些词时，说的不是"已经全部完成"。
# 近似词对 full/complete 和 100% 都适用；纯数量限定词（under/below/only…）只修饰 100%。
_HEDGE_GENERAL_EN = re.compile(
    r"(?:\b(?:not|no|never|without|hardly|barely|nearly|almost|about|around|roughly|approximately|"
    r"close\s+to|near\s+to|up\s+to|towards?|if|when|once|until)\s+)(?:\S+\s+){0,4}$",
    re.IGNORECASE,
)
_HEDGE_NUMERIC_EN = re.compile(
    r"(?:\b(?:as\s+much\s+as|at\s+most|less\s+than|under|below|only|just)\s+)(?:\S+\s+){0,2}$",
    re.IGNORECASE,
)
_HEDGE_GENERAL_CN = re.compile(r"(?:尚未|并未|没有|非|未|目标|计划|有望|预计|难以|无法|不能|不会|接近|约|将近|近|超过|达到)[^，。；]{0,6}$")
_HEDGE_NUMERIC_CN = re.compile(r"(?:至少|不超过|小于|低于|到|至)[^，。；]{0,6}$")
_YEAR_RE = re.compile(r"(?<!\d)(?:18|19|20)\d{2}(?!\d)")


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


def _sentences(text: str):
    """按句末标点切句；``e.g.``/``Fig.`` 这类缩写后的点不算句末，小数点后的点不算句末。"""
    start = 0
    for match in re.finditer(r"[。！？]|[.!?](?=\s+[A-Z0-9\\(])", text):
        if match.group(0) in ".!?":
            tail = text[max(0, match.start() - 6) : match.end()].lower()
            if tail.endswith(_ABBREVATIONS):
                continue
        yield start, match.end()
        start = match.end()
    if start < len(text):
        yield start, len(text)


_ABBREVATIONS = (
    "e.g.", "i.e.", "cf.", "vs.", "et al.", "fig.", "figs.", "tab.", "eq.", "eqs.", "sec.",
    "ref.", "refs.", "no.", "approx.", "resp.", "ca.", "min.", "max.",
)


def _year_near(text: str, position: int, window: int = 30) -> str | None:
    """取 position 附近最近的年份：优先取其后 window 字符内的第一个，否则取其前最近的一个。

    "62.3\\% in 2030 and 100\\% by 2050"：百分数后面的年份才是它的时间锚点，
    两个数字锚在不同年份时是时间轴叙述，不算矛盾。
    """
    after = text[position : position + window]
    match = _YEAR_RE.search(after)
    if match:
        return match.group(0)
    before = text[max(0, position - window) : position]
    matches = _YEAR_RE.findall(before)
    return matches[-1] if matches else None


def _hedged(before: str, numeric_only: bool = False) -> bool:
    """绝对词前是否出现否定/近似词；``numeric_only`` 为真时再叠加纯数量限定词。"""
    if _HEDGE_GENERAL_EN.search(before) or _HEDGE_GENERAL_CN.search(before):
        return True
    return numeric_only and bool(_HEDGE_NUMERIC_EN.search(before) or _HEDGE_NUMERIC_CN.search(before))


def _linked_to_share_noun(sentence: str, match: re.Match[str], chinese: bool) -> bool:
    """绝对词是否紧邻"可部分化"的名词（英文 3 词以内，中文 2 字以内）。"""
    after = sentence[match.end() : match.end() + 48]
    before = sentence[max(0, match.start() - 48) : match.start()]
    if chinese:
        if re.match(r"[\u4e00-\u9fff]{0,2}" + _SHARE_NOUN_CN, after):
            return True
        return bool(re.search(_SHARE_NOUN_CN + r"[\u4e00-\u9fff]{0,4}$", before))
    if re.match(r"\s+(?:\w+\s+){0,2}" + _SHARE_NOUN_EN, after, re.IGNORECASE):
        return True
    if re.match(r"\s*(?:of\s+)?(?:the\s+)?(?:\w+\s+){0,2}" + _SHARE_NOUN_EN, after, re.IGNORECASE):
        return True
    return bool(re.search(_SHARE_NOUN_EN + r"\s+(?:\w+\s+){0,2}$", before, re.IGNORECASE))


def _check_absolute(text: str, filename: str, maximum: float) -> list[str]:
    issues: list[str] = []
    for start, end in _sentences(text):
        sentence = text[start:end]
        absolutes: list[tuple[re.Match[str], bool]] = [
            (match, False) for match in _ABSOLUTE_EN.finditer(sentence)
        ]
        absolutes += [(match, True) for match in _ABSOLUTE_CN.finditer(sentence)]
        absolutes += [(match, False) for match in _HUNDRED.finditer(sentence)]
        for word, chinese in absolutes:
            before = sentence[max(0, word.start() - 24) : word.start()]
            if _hedged(before, numeric_only=word.re is _HUNDRED):
                continue
            if not _linked_to_share_noun(sentence, word, chinese):
                continue
            word_year = _year_near(sentence, word.start())
            for percent_match in _PERCENT.finditer(sentence):
                value = float(percent_match.group(1))
                if not 0 < value < maximum:
                    continue
                if percent_match.start() < word.end() and percent_match.end() > word.start():
                    continue  # 100% 自身
                percent_year = _year_near(sentence, percent_match.start())
                if word_year and percent_year and word_year != percent_year:
                    continue  # "2030 年 62%、2050 年 100%" 是时间轴，不是矛盾
                line = _line_of(text, start + word.start())
                issues.append(
                    f"{filename}:{line} 绝对化措辞「{word.group(0)}」与 {value:g}% 同句（<{maximum:g}%）"
                )
                break
    return issues


# ── 判据 2：区间算术 ──────────────────────────────────────────────────
_NUM = r"[0-9][0-9,]*(?:\.[0-9]+)?"
_FROM_TO_EN = re.compile(
    rf"from\s+({_NUM})\s+to\s+({_NUM})\s*[^\n(]{{0,40}}\(\s*({_NUM})\s*[^\n,)]{{0,25}},\s*({_NUM})\s*\\?%",
    re.IGNORECASE,
)
_FROM_TO_CN = re.compile(
    rf"从\s*({_NUM})\s*(?:降至|降到|减少到|下降至)\s*({_NUM})\s*[（(]\s*({_NUM})\s*[^，,)]{{0,25}}[，,]\s*({_NUM})\s*\\?%"
)


def _is_year_span(begin: float, end: float) -> bool:
    """两端都是 1800–2100 的整数年份且相距不超过 200 年 → 当作时间跨度。"""
    return (
        begin == int(begin)
        and end == int(end)
        and 1800 <= begin <= 2100
        and 1800 <= end <= 2100
        and abs(begin - end) <= 200
    )


def _check_arithmetic(text: str, filename: str, tolerance: float) -> list[str]:
    issues: list[str] = []
    for pattern in (_FROM_TO_EN, _FROM_TO_CN):
        for match in pattern.finditer(text):
            begin, end, saved, percent = (_to_float(item) for item in match.groups())
            line = _line_of(text, match.start())
            if _is_year_span(begin, end):
                # "from 2011 to 2023 (13 years, 31.6%)"：13 = 含首尾计数，降幅公式不适用
                span = abs(begin - end)
                if abs(span - saved) > 1:
                    issues.append(
                        f"{filename}:{line} 年份跨度不符: {begin:g} → {end:g} 为 {span:g} 年"
                        f"（含首尾 {span + 1:g} 年），文中写 {saved:g}"
                    )
                continue
            # 升幅同样适用：只比较幅度，不要求 begin > end
            expected_amount = abs(begin - end)
            allowed = max(0.5, abs(saved) * tolerance / 100.0)
            if abs(expected_amount - saved) > allowed:
                issues.append(
                    f"{filename}:{line} 区间算术不符: {begin:g} → {end:g} 之差应为 {begin - end:g}，文中写 {saved:g}"
                )
                continue
            if begin:
                expected = saved / abs(begin) * 100.0
                if abs(expected - percent) > tolerance:
                    issues.append(
                        f"{filename}:{line} 降幅不符: {saved:g}/{begin:g} = {expected:.2f}%，文中写 {percent:g}%"
                    )
    return issues


# ── 判据 3：生成物溯源 ────────────────────────────────────────────────
_SOURCE_STAMP = re.compile(r"%\s*frozen-source:\s*(\S+)\s+sha256:([0-9a-fA-F]{64})")
_RICH_NUMBER = re.compile(r"\d{1,3}(?:,\d{3})+|\d+\.\d+")
_HASH_CHUNK = 1 << 20

_CODE_BLOCK = re.compile(r"\\begin\{(?:lstlisting|minted|verbatim\*?)\}.*?\\end\{(?:lstlisting|minted|verbatim\*?)\}", re.DOTALL)
_QUOTE_BLOCK = re.compile(r"\\begin\{quote\}(.*?)\\end\{quote\}", re.DOTALL)

# ── 判据 5/6：claim 映射表与数字表格 ─────────────────────────────────
_CLAIM_NUMBER = re.compile(r"[0-9]+(?:,[0-9]{3})*(?:\.[0-9]+)?")
_CLAIM_NAMES = ("letter_claims.csv", "表18_信函数字核对.csv")
_TABLE_BLOCK = re.compile(r"\\begin\{table\}(.*?)\\end\{table\}", re.DOTALL)
_MANUAL_STAMP = re.compile(r"%\s*frozen-source:\s*manual\b", re.IGNORECASE)


def _sha256_file(path: Path) -> str:
    """分块计算 sha256（数据集/CSV 可能有几十 MB，不能一次 read_bytes）。"""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(_HASH_CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _check_sources(paper_dir: Path, text: str, filename: str) -> list[str]:
    """text 必须是原文（含注释），否则 frozen-source 会被注释剥离吃掉。"""
    issues: list[str] = []
    roots = [paper_dir, paper_dir.parent]
    for match in _SOURCE_STAMP.finditer(text):
        raw_path, digest = match.group(1), match.group(2).lower()
        line = _line_of(text, match.start())
        target = None
        for root in roots:
            try:
                candidate = (root / raw_path).resolve()
            except OSError:
                continue
            if candidate.is_file():
                target = candidate
                break
        if target is None:
            issues.append(f"{filename}:{line} frozen-source 指向的文件不存在: {raw_path}")
            continue
        try:
            actual = _sha256_file(target)
        except OSError as error:
            issues.append(f"{filename}:{line} frozen-source 源文件无法读取（{error.__class__.__name__}）: {raw_path}")
            continue
        if actual != digest:
            issues.append(
                f"{filename}:{line} 源文件已更新但本段未重新生成（sha256 不匹配）: {raw_path}"
            )
    return issues


def _check_quotes(raw: str, filename: str, minimum: int) -> list[str]:
    """raw 必须是原文：溯源戳写在注释里，剥注释后就看不到。"""
    issues: list[str] = []
    for match in _QUOTE_BLOCK.finditer(raw):
        # 先归一化再数：134\\,828 这类 LaTeX 千分位写法也是"带千分位的数"
        rich = _RICH_NUMBER.findall(_normalize(match.group(1)))
        if len(rich) < minimum:
            continue
        line = _line_of(raw, match.start())
        # 溯源戳允许写在 \begin{quote} 前 5 行内，或块内首行
        prefix = raw[: match.start()].splitlines()[-5:]
        if any("frozen-source" in item for item in prefix) or "frozen-source" in match.group(1):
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


def _check_table_stamps(raw: str, filename: str, minimum: int) -> tuple[list[str], list[str]]:
    """数字表格必须声明来源：要么 frozen-source + sha256，要么显式 manual。

    manual 只表示“承认手填”，不能等价于 PASS：它进入人工复核清单，本门返回
    SKIP；不声明来源的大表仍然 FAIL。
    """
    issues: list[str] = []
    manual_tables: list[str] = []
    for match in _TABLE_BLOCK.finditer(raw):
        body = _normalize(_clean(match.group(1)))
        count = len(_CLAIM_NUMBER.findall(strip_tex_non_content(body)))
        if count < minimum:
            continue
        line = _line_of(raw, match.start())
        prefix = raw[: match.start()].splitlines()[-8:]
        has_hash = any(_SOURCE_STAMP.search(item) for item in prefix) or _SOURCE_STAMP.search(match.group(1))
        has_manual = any(_MANUAL_STAMP.search(item) for item in prefix) or _MANUAL_STAMP.search(match.group(1))
        if not (has_hash or has_manual):
            issues.append(
                f"{filename}:{line} 表格含 {count} 个数字但未声明 frozen-source（重算后易残留旧行）"
            )
        elif has_manual and not has_hash:
            manual_tables.append(f"{filename}:{line} 含 {count} 个数字，manual 需人工核对来源")
    return issues, manual_tables


def _check_claims(workspace: Path, paper_dir: Path) -> list[str]:
    """claim 映射表（信中数字 → 冻结键）的数值必须与冻结值一致。

    这是 Q6 那类"信里印 56,880、产物是 57,539"的直接判据：映射表自己
    写着期望值，和冻结数字一比就露馅，不依赖正文有没有出现新值。
    冻结存分数、信里印百分数（0.8575 ↔ ``85.75%``）视为一致。

    搜索范围只认约定的 ``<工作区>/求解/``；工作区里没有 求解/ 时只看
    ``paper_dir`` 本身，绝不向 ``paper_dir.parent`` 兜底。旧实现是在缺
    求解/ 时退回 ``workspace.rglob``，于是论文目录被放在共享位置（%TEMP%、
    跨项目文件夹）时，会把**别人的** letter_claims.csv 当成本项目的产物，
    报出与本文无关的"冻结键不存在"——同一份论文在 CI 通过、在残留过测试
    产物的开发机上失败，且失败原因完全不可见。

    找不到 冻结数字.json 时本判据无从核对（返回空表）：冻结数字缺失由
    ``numbers`` 门禁负责报出，这里不重复刷屏。
    """
    solve_dir = workspace / "求解"
    if solve_dir.is_dir():
        search_root = solve_dir
    elif workspace.name == "求解":
        search_root = workspace
    else:
        search_root = paper_dir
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
        except (OSError, csv.Error):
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
            printed = float(literal.replace(",", ""))
            candidates = [expected]
            if "%" in label or "％" in label:
                candidates.append(expected * 100.0)
            if all(abs(round(value, decimals) - printed) > 1e-9 for value in candidates):
                issues.append(
                    f"{path.name} 「{label}」与 {key}={expected:g} 不符"
                )
    return issues


def check_consistency(
    paper_dir: Path,
    thresholds: dict[str, Any] | None = None,
    workspace: Path | None = None,
) -> dict[str, Any]:
    """跑六个判据，返回 ``{"id": "consistency", "status", "detail"}``。"""
    if not (paper_dir / "论文.tex").is_file():
        return {"id": "consistency", "status": "N/A", "detail": "无 论文.tex"}
    files = collect_tex_files(paper_dir)
    if not files:
        return {"id": "consistency", "status": "N/A", "detail": "无 论文.tex"}

    maximum = float(get_threshold(thresholds, "consistency", "absoluteMaxPercent", 95))
    tolerance = float(get_threshold(thresholds, "consistency", "arithmeticTolerancePct", 0.5))
    quote_minimum = int(get_threshold(thresholds, "consistency", "quoteNumberThreshold", 3))
    table_minimum = int(get_threshold(thresholds, "consistency", "tableStampMinNumbers", 12))
    root = Path(workspace) if workspace else paper_dir.parent

    issues: list[str] = []
    manual_tables: list[str] = []
    for path in files:
        try:
            raw = read_text(path)
        except OSError as error:
            issues.append(f"{path.name} 无法读取（{error.__class__.__name__}）")
            continue
        text = _normalize(_clean(raw))
        issues += _check_absolute(text, path.name, maximum)
        issues += _check_arithmetic(text, path.name, tolerance)
        issues += _check_sources(paper_dir, raw, path.name)
        issues += _check_quotes(raw, path.name, quote_minimum)
        table_issues, table_manual = _check_table_stamps(raw, path.name, table_minimum)
        issues += table_issues
        manual_tables += table_manual
    issues += _check_claims(root, paper_dir)

    status = "FAIL" if issues else ("SKIP" if manual_tables else "PASS")
    detail = f"跨位置一致性 {len(issues)} 处冲突" if issues else "绝对化措辞/区间算术/生成物溯源/引文/claim 映射/表格溯源六类均未命中"
    if not issues and manual_tables:
        detail = "manual 表需人工复核: " + "; ".join(manual_tables[:3])
    if issues:
        detail += ": " + "; ".join(issues[:3])
        if len(issues) > 3:
            detail += f" …(+{len(issues) - 3})"
    return {"id": "consistency", "status": status, "detail": detail}
