"""G3 引用闸门：空括号、未引文献、[n] 越界、引用密度、访问日期。

输入是 ``论文/论文.tex`` 实际参与编译的章节，以及它引用的文献表：
``\\begin{thebibliography}`` / ``.bib`` / ``bibliography.json`` 三种形态都认。
只读，不修改论文。

判据（阈值见 ``values/thresholds.json`` 的 ``citations`` 段）：

* 空括号 ``[ ]`` / ``[ , ]`` = 0；
* 未被正文引用的文献 = 0；
* 数字引用 ``[n]`` 越界 = 0；
* 每千字（中文按字、英文按词）引用数 >= ``minDensityPer1000``；
* 文献里的访问日期不得晚于提交日期；有访问日期但没给提交日期时记 SKIP，
  不能当作通过；
* 带 DOI/URL 的外部文献必须匹配 ``verify_sources.py`` 的签名缓存（HTTP 200、
  A/B 落地页、响应体哈希完整）；无缓存 SKIP，unsigned/字段不全/黑名单 FAIL。
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Iterable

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
from .source_verify import (
    CACHE_NAMES,
    classify_url,
    date_in_future,
    load_grade_config,
    load_verification_cache,
    record_matches,
)

# ── 文献表解析 ──────────────────────────────────────────────
_BIB_ENV_RE = re.compile(r"\\begin\{thebibliography\}\s*(?:\{[^{}]*\})?(.*?)\\end\{thebibliography\}", re.S)
_BIBITEM_RE = re.compile(r"\\bibitem(?:\[[^\]]*\])?\{([^{}]+)\}")
_BIB_FILE_CMD_RE = re.compile(r"\\(?:bibliography|addbibresource)\s*(?:\[[^\]]*\])?\s*\{([^{}]+)\}")
_BIB_ENTRY_RE = re.compile(r"@(?!string\b|comment\b|preamble\b)(\w+)\s*[{(]\s*([^,\s]+)\s*,", re.I)
_JSON_ENTRY_KEYS = ("key", "id", "citekey", "citation_key", "citation-key")

# ── 正文引用 ────────────────────────────────────────────────
_CITE_CMD_RE = re.compile(
    r"\\(?:cite|citep|citet|citealp|citeauthor|citeyear|citeyearpar|autocite|parencite|"
    r"textcite|footcite|smartcite|supercite|nocite)\*?"
    r"(?:\s*\[[^\]]*\]){0,2}\s*\{([^{}]*)\}",
    re.I,
)
_NOCITE_ALL_RE = re.compile(r"\\nocite\s*\{\s*\*\s*\}", re.I)
_NUM_CITE_RE = re.compile(r"(?<![\w\\])\[\s*(\d+(?:\s*[-,–]\s*\d+)*)\s*\]")
_EMPTY_BRACKET_RE = re.compile(r"(?<!\\)\[\s*(?:,\s*)*\]")

# ── 访问日期 ────────────────────────────────────────────────
_ACCESS_DATE_RE = re.compile(
    r"(?i)(?:urldate|accessdate|access_date|accessed|访问日期|检索日期|引用日期)"
    r"\s*(?:[=:：]\s*)?\{?\s*([0-9]{4}\s*[-/年]\s*[0-9]{1,2}\s*[-/月]\s*[0-9]{1,2}\s*日?)"
)

# ── 文本清洗（只用于统计密度/空括号，不用于文献解析）────────
_MATH_ENV_RE = re.compile(
    r"\\begin{(equation|align|alignat|gather|multline|eqnarray|split|array|matrix|"
    r"pmatrix|bmatrix|vmatrix|Vmatrix|smallmatrix)\*?}.*?\\end{\1\*?}",
    re.S,
)
_DISPLAY_MATH_RE = re.compile(r"\\\[.*?\\\]", re.S)
_INLINE_MATH_RE = re.compile(r"\\\(.*?\\\)", re.S)
_DOLLAR_MATH_RE = re.compile(r"\$\$.*?\$\$|\$[^$]*\$", re.S)
_STRUCT_CMD_RE = re.compile(
    r"\\(?:section|subsection|subsubsection|paragraph|subparagraph|caption|title|author|date|"
    r"thanks|begin|end|item|label|ref|cref|Cref|eqref|autoref|pageref|includegraphics|"
    r"vspace|hspace|setlength|addtolength|fontsize|rule|texttt|verb|url|href)\*?"
    r"(?:\s*\[[^\]]*\])?(?:\s*\{[^{}]*\})?"
)
_URL_RE = re.compile(r"https?://\S+|doi:\s*\S+", re.I)
_DOI_RE = re.compile(r"(?i)\b10\.\d{4,9}/[^\s{}]+")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_LATIN_WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9_-]*")

# 本地核验缓存：只认“有 DOI/URL、抓取时间、响应哈希”的记录。
# 作者在 bib 里写 verified=true 不是证据——那只是自证。
_CACHE_NAMES = (
    "citation_verification.json",
    "citations_verified.json",
    "citation_verification_cache.json",
)
_CACHE_FETCH_KEYS = ("fetched_at", "fetchedAt", "retrieved_at", "retrievedAt", "accessed", "抓取时间")
_CACHE_HASH_KEYS = ("sha256", "response_sha256", "response_hash", "responseHash", "hash", "响应哈希")
_SHA256_RE = re.compile(r"[0-9a-fA-F]{64}")

# 书籍/标准的纸质来源只认可核验编号：ISBN 校验位或标准号。
# 旧版只要 note 后 40 字出现“书/标准”就豁免，note={编的书} 即可绕过。
_ISBN_RE = re.compile(
    r"(?i)\bISBN(?:-1[03])?\s*[\"']?\s*(?:[:：=]\s*)?\{?\s*[\"']?\s*([0-9Xx][0-9Xx\-\s]{8,20})"
)
_STANDARD_RE = re.compile(r"(?i)\b(?:GB(?:/T)?|ISO|IEC|ANSI|ASTM)\s*[A-Z/]*\s*\d+(?:\.\d+)*(?:\s*[-–:]\s*\d{2,4})?\b")



@dataclass
class BibEntry:
    key: str
    text: str
    source: str
    index: int
    access_dates: list[date] = field(default_factory=list)


def _parse_date(raw: str) -> date | None:
    """解析 ``2025-09-30`` / ``2025/9/30`` / ``2025年9月30日``。"""
    text = raw.strip()
    text = text.replace("年", "-").replace("月", "-").replace("日", "")
    text = text.replace("/", "-")
    parts = [part.strip() for part in text.split("-") if part.strip()]
    if len(parts) != 3:
        return None
    try:
        return date(int(parts[0]), int(parts[1]), int(parts[2]))
    except ValueError:
        return None


def _access_dates(text: str) -> list[date]:
    dates: list[date] = []
    for match in _ACCESS_DATE_RE.finditer(text):
        parsed = _parse_date(match.group(1))
        if parsed is not None:
            dates.append(parsed)
    return dates


def _bib_entries_from_tex(path: Path) -> list[BibEntry]:
    text = strip_tex_comments(read_text(path))
    entries: list[BibEntry] = []
    for block in _BIB_ENV_RE.finditer(text):
        body = block.group(1)
        matches = list(_BIBITEM_RE.finditer(body))
        for index, match in enumerate(matches):
            start = match.end()
            end = matches[index + 1].start() if index + 1 < len(matches) else len(body)
            entry_text = body[start:end].strip()
            entries.append(
                BibEntry(
                    key=match.group(1).strip(),
                    text=entry_text,
                    source=str(path),
                    index=0,
                    access_dates=_access_dates(entry_text),
                )
            )
    return entries


def _bib_entries_from_bib(path: Path) -> list[BibEntry]:
    text = read_text(path)
    starts = list(_BIB_ENTRY_RE.finditer(text))
    entries: list[BibEntry] = []
    for index, match in enumerate(starts):
        start = match.end()
        end = starts[index + 1].start() if index + 1 < len(starts) else len(text)
        entry_text = text[start:end]
        entries.append(
            BibEntry(
                key=match.group(2).strip(),
                text=entry_text,
                source=str(path),
                index=0,
                access_dates=_access_dates(entry_text),
            )
        )
    return entries


def _entry_key(item: dict[str, Any], fallback: str) -> str:
    for key in _JSON_ENTRY_KEYS:
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return fallback


def _bib_entries_from_json(path: Path) -> list[BibEntry]:
    payload = json.loads(read_text(path))
    items: list[tuple[str, Any]] = []
    if isinstance(payload, list):
        items = [(str(index), item) for index, item in enumerate(payload)]
    elif isinstance(payload, dict):
        entries = payload.get("entries")
        if isinstance(entries, list):
            items = [(str(index), item) for index, item in enumerate(entries)]
        else:
            items = [(str(key), value) for key, value in payload.items() if not str(key).startswith("$")]
    entries: list[BibEntry] = []
    for fallback, item in items:
        if isinstance(item, dict):
            text = json.dumps(item, ensure_ascii=False, sort_keys=True)
            key = _entry_key(item, fallback)
        else:
            text = str(item)
            key = fallback
        entries.append(
            BibEntry(
                key=key,
                text=text,
                source=str(path),
                index=0,
                access_dates=_access_dates(text),
            )
        )
    return entries


def _resolve_bib_path(raw: str, bases: Iterable[Path]) -> Path | None:
    name = raw.strip()
    if not name:
        return None
    candidates = [name]
    if not name.lower().endswith(".bib"):
        candidates.append(name + ".bib")
    for base in bases:
        for candidate in candidates:
            path = (base / candidate)
            if path.is_file():
                return path.resolve()
    return None


def _collect_bib_entries(paper_dir: Path, workspace: Path) -> tuple[list[BibEntry], list[str]]:
    """收集文献表；返回 ``(entries, issues)``。"""
    tex_files = collect_tex_files(paper_dir)
    entries: list[BibEntry] = []
    issues: list[str] = []
    seen_files: set[Path] = set()

    for path in tex_files:
        entries.extend(_bib_entries_from_tex(path))
        text = strip_tex_comments(read_text(path))
        for raw in _BIB_FILE_CMD_RE.findall(text):
            for name in raw.split(","):
                resolved = _resolve_bib_path(name, [path.parent, paper_dir, workspace])
                if resolved is None:
                    issues.append(f"\\bibliography 指向的文献文件不存在: {name.strip()}")
                elif resolved not in seen_files:
                    seen_files.add(resolved)
                    entries.extend(_bib_entries_from_bib(resolved))

    # 没有 \bibliography 命令时也接受放好的 .bib / bibliography.json
    for path in sorted(paper_dir.rglob("*.bib")):
        if path.is_file() and path.resolve() not in seen_files:
            seen_files.add(path.resolve())
            entries.extend(_bib_entries_from_bib(path))
    for path in sorted(workspace.rglob("bibliography.json")):
        if path.is_file():
            try:
                entries.extend(_bib_entries_from_json(path))
            except (OSError, ValueError) as error:
                issues.append(f"bibliography.json 不可解析: {path.name}: {error}")

    # 文献编号按出现顺序重排（[n] 与 \bibitem 序号一致）
    for index, entry in enumerate(entries, start=1):
        entry.index = index
    return entries, issues


def _strip_for_prose(text: str) -> str:
    """去掉文献表、代码、数学、命令，只留下可读正文（用于空括号/密度）。"""
    text = strip_tex_comments(text)
    text = _BIB_ENV_RE.sub(" ", text)
    text = strip_tex_code_blocks(text)
    text = _MATH_ENV_RE.sub(" ", text)
    text = _DISPLAY_MATH_RE.sub(" ", text)
    text = _INLINE_MATH_RE.sub(" ", text)
    text = _DOLLAR_MATH_RE.sub(" ", text)
    text = strip_tex_non_content(text)
    text = _STRUCT_CMD_RE.sub(" ", text)
    text = _URL_RE.sub(" ", text)
    return text


def _citation_keys(text: str) -> tuple[list[str], int, bool]:
    """返回 ``(keys, 出现次数, 是否有 nocite*)``。"""
    keys: list[str] = []
    occurrences = 0
    for match in _CITE_CMD_RE.finditer(text):
        raw = match.group(1)
        for part in raw.split(","):
            key = part.strip()
            if not key or key == "*":
                continue
            keys.append(key)
            occurrences += 1
    return keys, occurrences, bool(_NOCITE_ALL_RE.search(text))


def _numeric_citations(prose: str) -> tuple[list[int], int]:
    """解析 ``[1]`` / ``[1,2]`` / ``[3-5]``；返回 ``(编号列表, 出现次数)``。"""
    numbers: list[int] = []
    occurrences = 0
    for match in _NUM_CITE_RE.finditer(prose):
        raw = match.group(1)
        for part in re.split(r",", raw):
            part = part.strip()
            if not part:
                continue
            if re.search(r"[–-]", part):
                bounds = re.split(r"[–-]", part, maxsplit=1)
                try:
                    low, high = int(bounds[0].strip()), int(bounds[1].strip())
                except ValueError:
                    continue
                if low > high:
                    low, high = high, low
                for number in range(low, high + 1):
                    numbers.append(number)
                    occurrences += 1
            else:
                try:
                    value = int(part)
                except ValueError:
                    continue
                # 四位数年份不是 [n] 引用（如 [2025]）
                if 1900 <= value <= 2100:
                    continue
                numbers.append(value)
                occurrences += 1
    return numbers, occurrences


def _text_units(prose: str) -> int:
    """中文字符数 + 英文词数；用于“每千字”密度。"""
    cjk = len(_CJK_RE.findall(prose))
    latin = len(_LATIN_WORD_RE.findall(prose))
    return cjk + latin


def _submission_date(
    thresholds: dict[str, Any] | None,
    explicit: str | date | None = None,
) -> tuple[date | None, str | None]:
    raw: Any = explicit
    if raw is None and isinstance(thresholds, dict):
        section = thresholds.get("citations")
        if isinstance(section, dict):
            raw = section.get("submissionDate") or section.get("submission_date") or section.get("提交日期")
    if raw is None:
        raw = os.environ.get("ULTRAMATH_SUBMISSION_DATE")
    if raw is None or str(raw).strip() == "":
        return None, None
    if isinstance(raw, date):
        return raw, None
    parsed = _parse_date(str(raw))
    if parsed is None:
        return None, f"提交日期无法解析: {raw}"
    return parsed, None


def _cache_paths(problem_dir: Path, paper_dir: Path) -> list[Path]:
    paths: list[Path] = []
    for base in (problem_dir, paper_dir):
        paths.extend(base / name for name in CACHE_NAMES)
    return paths


def _normalize_ref(ref: str) -> tuple[str, str]:
    text = ref.strip().rstrip(".,;）)")
    if text.lower().startswith("doi:"):
        text = text[4:].strip()
    if re.fullmatch(r"10\.\d{4,9}/[^\s{}]+", text, re.I):
        return "doi", text.lower()
    if text.lower().startswith(("http://", "https://")):
        return "url", text.rstrip("/").lower()
    return "doi", text.lower()


def _cache_record_for(ref: str, records: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    kind, value = _normalize_ref(ref)
    for record in records.values():
        if record_matches(record, url=value if kind == "url" else "", doi=value if kind == "doi" else ""):
            return record
    return None


def _valid_isbn(raw: str) -> bool:
    """ISBN-10/13 校验位必须成立；只“长得像”不算可核验。"""
    compact = re.sub(r"[^0-9Xx]", "", raw).upper()
    if len(compact) == 10:
        if not compact[:9].isdigit() or not (compact[9].isdigit() or compact[9] == "X"):
            return False
        total = sum((10 - index) * (10 if char == "X" else int(char)) for index, char in enumerate(compact))
        return total % 11 == 0
    if len(compact) == 13:
        if not compact.isdigit() or not compact.startswith(("978", "979")):
            return False
        total = sum((1 if index % 2 == 0 else 3) * int(char) for index, char in enumerate(compact))
        return total % 10 == 0
    return False


def _has_verifiable_identifier(text: str) -> bool:
    """条目是否带可核验的 ISBN（校验位成立）或标准号。"""
    for match in _ISBN_RE.finditer(text):
        if _valid_isbn(match.group(1)):
            return True
    return bool(_STANDARD_RE.search(text))


def _external_refs(entries: list[BibEntry]) -> list[str]:
    refs: list[str] = []
    for entry in entries:
        for match in _DOI_RE.finditer(entry.text):
            refs.append(match.group(0).rstrip(".,;"))
        for match in re.finditer(r"https?://[^\s{}]+", entry.text, re.I):
            refs.append(match.group(0).rstrip(".,;"))
    return list(dict.fromkeys(refs))

def check_citations(
    problem_dir: Path,
    paper_dir: Path,
    thresholds: dict[str, Any] | None = None,
    submission_date: str | date | None = None,
    key_file: str | Path | None = None,
) -> dict[str, Any]:
    """G3 引用闸门（返回 ``id=citations`` 的检查结果）。"""
    main = (paper_dir / "论文.tex").resolve()
    if not main.is_file():
        return {"id": "citations", "status": "N/A", "detail": "无 论文.tex"}

    tex_files = collect_tex_files(paper_dir)
    full_text = "\n".join(strip_tex_comments(read_text(path)) for path in tex_files)
    prose = _strip_for_prose(full_text)
    entries, parse_issues = _collect_bib_entries(paper_dir, problem_dir)

    keys, key_occurrences, nocite_all = _citation_keys(full_text)
    numeric, numeric_occurrences = _numeric_citations(prose)
    empty_brackets = len(_EMPTY_BRACKET_RE.findall(prose))
    units = _text_units(prose)

    issues: list[str] = list(parse_issues)
    soft_issues: list[str] = []

    # 文献键去重与顺序
    entry_keys = [entry.key for entry in entries]
    duplicate_keys = sorted({key for key in entry_keys if entry_keys.count(key) > 1})
    if duplicate_keys:
        issues.append("文献键重复: " + ", ".join(duplicate_keys[:5]))

    if not entries and (keys or numeric):
        issues.append(f"正文有 {len(keys) + len(numeric)} 处引用，但没有文献表")
    elif not entries:
        issues.append("没有文献表，正文也没有引用")
    elif not keys and not numeric and not nocite_all:
        issues.append(f"{len(entries)} 条文献全部未被正文引用")
    elif entries:
        cited_keys = set(keys)
        if nocite_all:
            cited_keys.update(entry_keys)
        # 数字引用按文献表顺序映射
        max_out_of_range = int(get_threshold(thresholds, "citations", "maxOutOfRange", 0))
        out_of_range = [number for number in numeric if number < 1 or number > len(entries)]
        if len(out_of_range) > max_out_of_range:
            worst = max(out_of_range) if out_of_range else 0
            issues.append(
                f"数字引用越界 {len(out_of_range)} 处（上限 {max_out_of_range}；最大 [{worst}]，"
                f"文献表只有 {len(entries)} 条）"
            )
        for number in numeric:
            if 1 <= number <= len(entries):
                cited_keys.add(entry_keys[number - 1])
        uncited = [key for key in entry_keys if key not in cited_keys]
        max_uncited = int(get_threshold(thresholds, "citations", "maxUncited", 0))
        if len(uncited) > max_uncited:
            issues.append(
                f"{len(uncited)} 条文献未被引用（上限 {max_uncited}）: " + ", ".join(uncited[:5])
            )

    unknown_keys = sorted({key for key in keys if key not in set(entry_keys)})
    if unknown_keys:
        issues.append("\\cite 键不在文献表: " + ", ".join(unknown_keys[:5]))

    max_empty = int(get_threshold(thresholds, "citations", "maxEmptyBrackets", 0))
    if empty_brackets > max_empty:
        issues.append(f"空括号 {empty_brackets} 处（上限 {max_empty}）")

    submission, submission_error = _submission_date(thresholds, submission_date)
    if submission_error:
        issues.append(submission_error)

    # DOI/URL 只能证明“长得像文献”，不能证明文献真实存在。作者在 bib 里写
    # verified=true 只是自证；缓存必须由 scripts/verify_sources.py 联网抓取并
    # 用本机密钥签名。签名有效且 HTTP 200/分级合法才 PASS；缓存缺失只能 SKIP；
    # 缓存字段不全或签名无效直接 FAIL，防止手写 sha256 自证。
    external_refs = _external_refs(entries)
    unverified_refs = list(external_refs)
    verified_external = 0
    # P1-12：没有 DOI/URL 的条目也列入 unverified；书籍/标准允许 note 说明纸质来源。
    unidentified = [
        entry.key
        for entry in entries
        if not _external_refs([entry]) and not _has_verifiable_identifier(entry.text)
    ]
    if unidentified:
        issues.append(
            f"{len(unidentified)} 条文献无 DOI/URL/可核验 ISBN/标准号（unverified）: "
            + ", ".join(unidentified[:5])
        )
    if external_refs:
        try:
            grades = load_grade_config(thresholds)
        except (OSError, ValueError) as error:
            issues.append(f"来源分级配置不可用: {error}")
            grades = {}
        cache = load_verification_cache(_cache_paths(problem_dir, paper_dir), thresholds, key_file)
        if cache["exists"] and not cache["valid"]:
            issues.append("核验缓存不合法: " + "; ".join(cache["issues"][:3]))
        remaining: list[str] = []
        for ref in external_refs:
            kind, value = _normalize_ref(ref)
            if kind == "url" and grades:
                grade, domain = classify_url(value, grades)
                if grade == "BLACKLIST":
                    issues.append(f"外部文献命中黑名单域名 {domain}: {value}")
                    continue
            record = _cache_record_for(ref, cache.get("records", {}))
            if record is None:
                remaining.append(ref)
                continue
            if record.get("errorKind") == "network":
                remaining.append(ref)
                continue
            if record.get("errorKind"):
                issues.append(f"外部文献核验失败 {ref}: {record.get('error')}")
                continue
            try:
                http_status = int(record.get("httpStatus"))
            except (TypeError, ValueError):
                issues.append(f"外部文献缓存 httpStatus 非法: {ref}")
                continue
            if http_status != 200:
                issues.append(f"外部文献 HTTP {http_status}，不是 200: {ref}")
                continue
            observed = str(record.get("observedGrade") or "").strip().upper()
            if observed not in {"A", "B"}:
                issues.append(f"外部文献落地页分级不在 A/B: {ref}（{observed or '空'}）")
                continue
            if grades and record.get("finalUrl"):
                final_grade, final_domain = classify_url(str(record.get("finalUrl")), grades)
                if final_grade == "BLACKLIST":
                    issues.append(f"外部文献落地页命中黑名单域名 {final_domain}: {ref}")
                    continue
            if date_in_future(record.get("fetchedAt"), submission):
                issues.append(f"外部文献核验抓取时间晚于提交日期: {ref}")
                continue
            verified_external += 1
        unverified_refs = remaining
        if remaining:
            soft_issues.append(
                f"含 {len(remaining)} 个 DOI/URL 未本地核验（无有效签名缓存）；"
                f"G3 记 SKIP 需人工复核（示例: {remaining[0]}）"
            )

    minimum_density = float(get_threshold(thresholds, "citations", "minDensityPer1000", 1.5))
    citation_occurrences = key_occurrences + numeric_occurrences
    density = (citation_occurrences / units * 1000.0) if units else 0.0
    if units >= 200 and density < minimum_density:
        issues.append(f"引用密度 {density:.2f}/千字（低于 {minimum_density:g}）")
    density_note = f"正文过短（{units} 字/词），引用密度未判定" if units < 200 else ""
    if density_note:
        # 短正文不能判 PASS：密度没算，等价于“未验证”，必须降级为 SKIP。
        soft_issues.append(density_note)

    submission, submission_error = _submission_date(thresholds, submission_date)
    if submission_error:
        issues.append(submission_error)
    access_dates = [day for entry in entries for day in entry.access_dates]
    if access_dates:
        if submission is None:
            soft_issues.append("文献含访问日期，但未提供提交日期，无法验证先后")
        else:
            late = [day for day in access_dates if day > submission]
            if late:
                issues.append(
                    "访问日期晚于提交日期: "
                    + ", ".join(day.isoformat() for day in sorted(set(late))[:5])
                )
    elif not entries:
        soft_issues.append("无文献表，访问日期未验证")

    citation_warns = [f"{len(unidentified)} 条文献无 DOI/URL（unverified）: " + ", ".join(unidentified[:5])] if unidentified else []
    status = "FAIL" if issues else ("SKIP" if soft_issues else "PASS")
    detail_parts = [
        f"空括号={empty_brackets}",
        f"文献={len(entries)}",
        f"引用={citation_occurrences}",
        f"密度={density:.2f}/千字",
    ]
    if issues:
        detail_parts.append("; ".join(issues[:5]))
    elif soft_issues:
        detail_parts.append("; ".join(soft_issues[:3]))
    elif citation_warns:
        detail_parts.append("; ".join(citation_warns))
    elif density_note:
        detail_parts.append(density_note)
    return {
        "id": "citations",
        "status": status,
        "detail": ", ".join(detail_parts),
        "empty_brackets": empty_brackets,
        "bibliography_entries": len(entries),
        "citation_occurrences": citation_occurrences,
        "density_per_1000": round(density, 3),
        "external_unverified": len(unverified_refs),
        "total_unverified": len(unverified_refs) + len(unidentified),
        "external_verified": verified_external,
        "unverified_bibliography": len(unidentified),
        "unverified": sorted(set(unverified_refs) | set(unidentified)),
        "warns": citation_warns,
    }


# ── CLI ────────────────────────────────────────────────────
def _parser():
    import argparse

    parser = argparse.ArgumentParser(description="G3 引用闸门（空括号/未引文献/越界/密度/访问日期）")
    parser.add_argument("problem", help="赛题工作区，如 2026A")
    parser.add_argument("--root", default=".", help="项目根目录（默认当前目录）")
    parser.add_argument("--submission-date", default=None, help="提交日期 YYYY-MM-DD（默认读 thresholds/env）")
    parser.add_argument("--thresholds", default=None, help="thresholds.json 路径（默认按约定查找）")
    parser.add_argument("--json", action="store_true", help="输出 JSON（默认行为）")
    return parser


def main() -> None:
    from .verify_all import resolve_workspace

    args = _parser().parse_args()
    try:
        workspace = resolve_workspace(Path(args.root).resolve(), args.problem)
        result = check_citations(
            workspace,
            workspace / "论文",
            load_thresholds(args.thresholds),
            submission_date=args.submission_date,
        )
    except ValueError as error:
        print_json({"id": "citations", "status": "ERROR", "detail": str(error)})
        raise SystemExit(EXIT_INPUT)
    print_json(result)
    raise SystemExit({"PASS": EXIT_OK, "SKIP": EXIT_SKIP}.get(result["status"], EXIT_FAIL))


if __name__ == "__main__":
    setup_stdio()
    main()
