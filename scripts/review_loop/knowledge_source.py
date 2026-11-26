#!/usr/bin/env python3
"""知识来源门（knowledge_source）：关键模型/公式/参数必须有来源或显式自推导。

它不是“引用格式门”，而是防“公式写得很漂亮、模型名很权威、出处却是凭记忆编的”：

- 登记表 ``results/sources.json``（或 ``求解/模型推导/知识来源登记.json``）逐条登记；
- 关键条目（model/formula/parameter/statistic/data-caliber）缺来源且没有显式
  ``generic-self-derived`` 标注 → FAIL；
- ``generic-self-derived`` 必须给出真实存在的自推导文件锚点 → 否则 FAIL；
- A/B 级来源命中黑名单域名 → FAIL；B 级没有 A 级交叉印证 → FAIL；
- 外部 A/B 来源必须有 ``verify_sources.py`` 生成的签名缓存；无缓存 → SKIP（不是 PASS）；
- 缓存字段不全、手写哈希、签名无效 → FAIL；
- 论文中每个 ``\\label{eq:...}`` 必须被至少一个登记条目的 ``paperRefs`` 覆盖，否则 FAIL。

用法::

    python scripts/check_knowledge_source.py 2026C --root .
"""

from __future__ import annotations

import json
import os
import re
from datetime import date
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
    strip_tex_comments,
)
from .source_verify import (
    classify_url,
    date_in_future,
    is_preprint_url,
    is_doi_resolver,
    load_grade_config,
    load_verification_cache,
    record_matches,
)

_REGISTRY_NAMES = (
    "results/sources.json",
    "求解/results/sources.json",
    "求解/模型推导/知识来源登记.json",
    "知识来源登记.json",
)

_CACHE_NAMES = (
    "source_verification.json",
    "results/source_verification.json",
    "求解/results/source_verification.json",
    "审稿/source_verification.json",
    "求解/审稿/source_verification.json",
)

_GENERIC_STATUS = {
    "generic",
    "self-derived",
    "generic-self-derived",
    "generic_self_derived",
    "通用",
    "通用方法",
    "自推导",
    "通用方法+自推导",
    "通用方法与自推导",
}

_OFFLINE_STATUS = {
    "not-externally-verified",
    "not_externally_verified",
    "未外部核验",
    "未核验",
    "offline",
}

_TYPE_ALIASES = {
    "model": "model",
    "模型": "model",
    "formula": "formula",
    "公式": "formula",
    "parameter": "parameter",
    "参数": "parameter",
    "statistic": "statistic",
    "统计量": "statistic",
    "data-caliber": "data-caliber",
    "data_caliber": "data-caliber",
    "数据口径": "data-caliber",
    "reference": "reference",
    "文献": "reference",
}

_DEFAULT_CRITICAL_TYPES = ("model", "formula", "parameter", "statistic", "data-caliber")
_EQ_LABEL_RE = re.compile(r"\\label\s*\{\s*((?:eq|Eq|EQ)[:_][^{}]+)\}")


def _norm_type(value: Any) -> str:
    text = str(value or "").strip().lower()
    return _TYPE_ALIASES.get(text, _TYPE_ALIASES.get(text.replace("_", "-"), text.replace("_", "-")))


def _as_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return []


def _find_registry(workspace: Path, explicit: str | Path | None = None) -> Path | None:
    if explicit:
        path = Path(explicit).expanduser()
        if not path.is_absolute():
            path = workspace / path
        return path if path.is_file() else None
    for name in _REGISTRY_NAMES:
        path = workspace / name
        if path.is_file():
            return path
    return None


def _load_registry(path: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    payload = json.loads(read_text(path))
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)], {}
    if not isinstance(payload, dict):
        raise ValueError("来源登记表顶层必须是对象或数组")
    entries = payload.get("entries")
    if not isinstance(entries, list):
        raise ValueError("来源登记表缺 entries 数组")
    return [item for item in entries if isinstance(item, dict)], payload


def _paper_text(paper_dir: Path) -> str:
    return "\n".join(strip_tex_comments(read_text(path)) for path in collect_tex_files(paper_dir))


def _paper_eq_labels(paper_dir: Path) -> list[str]:
    text = _paper_text(paper_dir)
    return sorted(set(_EQ_LABEL_RE.findall(text)))


def _parse_date(raw: Any) -> date | None:
    text = str(raw or "").strip().replace("年", "-").replace("月", "-").replace("日", "").replace("/", "-")
    parts = [part for part in text.split("-") if part]
    if len(parts) != 3:
        return None
    try:
        return date(int(parts[0]), int(parts[1]), int(parts[2]))
    except ValueError:
        return None


def _submission_date(thresholds: dict[str, Any], explicit: str | date | None) -> date | None:
    if isinstance(explicit, date):
        return explicit
    raw: Any = explicit
    if raw is None:
        section = thresholds.get("knowledgeSource") if isinstance(thresholds, dict) else None
        if isinstance(section, dict):
            raw = section.get("submissionDate") or section.get("submission_date")
    if raw is None:
        citations = thresholds.get("citations") if isinstance(thresholds, dict) else None
        if isinstance(citations, dict):
            raw = citations.get("submissionDate") or citations.get("submission_date")
    if raw is None:
        raw = os.environ.get("ULTRAMATH_SUBMISSION_DATE")
    return _parse_date(raw) if raw else None


def _norm_anchor(text: str) -> str:
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", text.lower())


def _derive_path_ok(
    workspace: Path,
    raw: Any,
    statement: str = "",
    terms: list[str] | None = None,
) -> tuple[bool, str]:
    text = str(raw or "").strip()
    if not text:
        return False, "缺 derivationRef"
    path_text, _, anchor = text.partition("#")
    path_text = path_text.strip()
    anchor = anchor.strip()
    if not path_text:
        return False, "derivationRef 缺文件路径"
    path = Path(path_text)
    if not path.is_absolute():
        path = workspace / path
    try:
        path.resolve().relative_to(workspace.resolve())
    except ValueError:
        return False, f"derivationRef 越界: {path_text}"
    if not path.is_file():
        return False, f"derivationRef 指向的文件不存在: {path_text}"
    content = read_text(path)
    if anchor:
        headings = [
            _norm_anchor(match.group(1))
            for match in re.finditer(r"^#{1,6}\s+(.+)$", content, re.M)
        ]
        normalized = _norm_anchor(anchor)
        if not any(normalized == heading or normalized in heading or heading in normalized for heading in headings if heading):
            return False, f"derivationRef 锚点不存在: #{anchor}"
    keywords = [item.strip() for item in (terms or []) if item.strip()]
    if not keywords:
        keywords = [
            item for item in re.findall(r"[A-Za-z]{3,}|[\u4e00-\u9fff]{2,}", statement)
            if item not in {"本文", "方法", "模型", "公式", "其中", "通用", "自推导", "适用", "条件"}
        ]
    matched = [item for item in keywords if item.lower() in content.lower()]
    if len(set(matched)) < min(2, len(set(keywords)) or 2):
        return False, f"derivationRef 内容与 statement/paperTerms 不匹配（命中 {len(set(matched))} 个关键词）"
    return True, ""


def _source_urls(source: dict[str, Any]) -> tuple[str, str]:
    doi = str(source.get("doi") or "").strip().removeprefix("doi:").strip()
    url = str(source.get("url") or source.get("link") or "").strip()
    if doi:
        return f"https://doi.org/{doi}", doi
    return url, ""


def _entry_source_state(
    entry: dict[str, Any],
    *,
    workspace: Path,
    grades: dict[str, Any],
    cache: dict[str, Any],
    submission: date | None,
) -> dict[str, Any]:
    """返回单个条目的状态：``kind`` = generic/verified/unverified/fail/skip/none。"""
    key = str(entry.get("key") or "").strip()
    entry_type = _norm_type(entry.get("type") or entry.get("kind"))
    source = entry.get("source") if isinstance(entry.get("source"), dict) else {}
    status_raw = str(entry.get("sourceStatus") or entry.get("source_status") or "").strip().lower()
    status_normalized = status_raw.replace(" ", "")
    urls = _source_urls(source)
    source_url, doi = urls
    has_external = bool(source_url)

    if status_raw in _GENERIC_STATUS or status_normalized in _GENERIC_STATUS:
        if has_external:
            return {"kind": "fail", "reason": f"{key}: generic-self-derived 条目不得挂外部 URL/DOI"}
        if not str(entry.get("statement") or entry.get("claim") or "").strip():
            return {"kind": "fail", "reason": f"{key}: 通用条目缺 statement/claim"}
        ok, reason = _derive_path_ok(
            workspace,
            entry.get("derivationRef") or entry.get("derivation_ref"),
            str(entry.get("statement") or entry.get("claim") or ""),
            _as_list(entry.get("paperTerms") or entry.get("paper_terms")),
        )
        if not ok:
            return {"kind": "fail", "reason": f"{key}: {reason}"}
        return {"kind": "generic", "reason": ""}

    if status_raw in _OFFLINE_STATUS or status_normalized in _OFFLINE_STATUS:
        kind = str(source.get("kind") or "").strip().lower()
        if kind == "textbook":
            fields = ("title", "authorOrOrg", "author_or_org", "publisher", "year", "pages")
            if not all(str(source.get(field) or "").strip() for field in fields):
                return {"kind": "fail", "reason": f"{key}: 教材来源字段不全（title/作者/出版社/年份/页码）"}
            return {"kind": "offline", "reason": ""}
        if not has_external:
            ok, reason = _derive_path_ok(
                workspace,
                entry.get("derivationRef") or entry.get("derivation_ref"),
                str(entry.get("statement") or entry.get("claim") or ""),
                _as_list(entry.get("paperTerms") or entry.get("paper_terms")),
            )
            if not ok:
                return {"kind": "fail", "reason": f"{key}: {reason}"}
            return {"kind": "generic", "reason": ""}
        # 有外部来源但没核验：不能直接 PASS，交给缓存分支记 SKIP/FAIL。
        status_raw = ""

    if not has_external:
        if entry_type in _DEFAULT_CRITICAL_TYPES or entry.get("critical") is True:
            return {"kind": "fail", "reason": f"{key}: 关键 {entry_type or '条目'} 缺来源，也未标 generic-self-derived"}
        return {"kind": "none", "reason": ""}

    declared = str(source.get("grade") or "").strip().upper()
    if declared not in {"A", "B"}:
        return {"kind": "fail", "reason": f"{key}: 来源分级非法（需 A/B，实际 {declared or '空'}）"}
    observed, domain = classify_url(source_url, grades)
    if observed == "BLACKLIST":
        return {"kind": "fail", "reason": f"{key}: 来源域名命中黑名单 {domain}"}
    if is_preprint_url(source_url, grades) and not bool(source.get("preprint")):
        return {"kind": "fail", "reason": f"{key}: 预印本必须显式标 preprint: true"}
    if declared == "B":
        cross = _as_list(source.get("crosscheckKeys") or source.get("crosscheck_keys"))
        if not cross:
            return {"kind": "fail", "reason": f"{key}: B 级来源缺 A 级 crosscheckKeys 交叉印证"}

    record = next(
        (item for item in cache.get("records", {}).values() if record_matches(item, key=key, url=source_url, doi=doi)),
        None,
    )
    if record is None:
        return {"kind": "unverified", "reason": f"{key}: 外部来源没有 verify_sources.py 签名缓存（{source_url}）"}
    if record.get("errorKind") == "network":
        return {"kind": "unverified", "reason": f"{key}: 上次核验网络不可用（{record.get('error')}）"}
    if record.get("errorKind"):
        return {"kind": "fail", "reason": f"{key}: 核验失败（{record.get('errorKind')}）{record.get('error')}"}
    try:
        http_status = int(record.get("httpStatus"))
    except (TypeError, ValueError):
        return {"kind": "fail", "reason": f"{key}: 缓存 httpStatus 非法"}
    if http_status != 200:
        return {"kind": "fail", "reason": f"{key}: HTTP {http_status}，不是 200"}
    record_grade = str(record.get("observedGrade") or "").strip().upper()
    if record_grade != declared:
        return {"kind": "fail", "reason": f"{key}: 登记分级 {declared} 与核验落地页 {record_grade or '空'} 不一致"}
    if record_grade not in {"A", "B"}:
        return {"kind": "fail", "reason": f"{key}: 核验落地页分级不在 A/B"}
    if is_preprint_url(str(record.get("finalUrl") or ""), grades) and not bool(source.get("preprint")):
        return {"kind": "fail", "reason": f"{key}: 落地页是预印本但未标 preprint"}
    if date_in_future(record.get("fetchedAt"), submission):
        return {"kind": "fail", "reason": f"{key}: 核验抓取时间晚于提交日期"}
    accessed = _parse_date(source.get("accessed") or source.get("accessedAt"))
    if accessed and submission and accessed > submission:
        return {"kind": "fail", "reason": f"{key}: 登记访问日期晚于提交日期"}
    return {"kind": "verified", "reason": ""}


def _check_b_crosschecks(
    entries: list[dict[str, Any]],
    states: dict[str, dict[str, Any]],
    grades: dict[str, Any],
    cache: dict[str, Any],
    submission: date | None,
) -> list[str]:
    issues: list[str] = []
    for entry in entries:
        source = entry.get("source") if isinstance(entry.get("source"), dict) else {}
        if str(source.get("grade") or "").strip().upper() != "B":
            continue
        key = str(entry.get("key") or "").strip()
        if states.get(key, {}).get("kind") != "verified":
            continue
        cross = _as_list(source.get("crosscheckKeys") or source.get("crosscheck_keys"))
        matched = False
        for cross_key in cross:
            other = next((item for item in entries if str(item.get("key") or "").strip() == cross_key), None)
            if other is None:
                issues.append(f"{key}: crosscheck 键不存在 {cross_key}")
                continue
            other_source = other.get("source") if isinstance(other.get("source"), dict) else {}
            if str(other_source.get("grade") or "").strip().upper() != "A":
                issues.append(f"{key}: crosscheck {cross_key} 不是 A 级")
                continue
            if states.get(cross_key, {}).get("kind") == "verified":
                matched = True
            else:
                issues.append(f"{key}: crosscheck {cross_key} 未通过 A 级核验")
        if cross and not matched:
            issues.append(f"{key}: B 级来源没有任何一条 A 级交叉印证通过核验")
    return issues


def check_knowledge_source(
    problem_dir: Path,
    paper_dir: Path,
    thresholds: dict[str, Any] | None = None,
    submission_date: str | date | None = None,
    registry_path: str | Path | None = None,
    key_file: str | Path | None = None,
) -> dict[str, Any]:
    """知识来源门；返回 ``id=knowledge_source`` 的检查结果。"""
    thresholds = thresholds or {}
    main = (paper_dir / "论文.tex").resolve()
    if not main.is_file():
        return {"id": "knowledge_source", "status": "N/A", "detail": "无 论文.tex"}

    registry = _find_registry(problem_dir, registry_path)
    if registry is None:
        eq_labels = _paper_eq_labels(paper_dir)
        if eq_labels:
            return {
                "id": "knowledge_source",
                "status": "FAIL",
                "detail": "未找到 results/sources.json 或 求解/模型推导/知识来源登记.json；"
                f"公式标签未登记来源: {', '.join(eq_labels[:5])}",
                "registry": "",
            }
        return {
            "id": "knowledge_source",
            "status": "SKIP",
            "detail": "未找到 results/sources.json 或 求解/模型推导/知识来源登记.json；知识来源门未验证（SKIP 不是通过）",
            "registry": "",
        }

    try:
        entries, payload = _load_registry(registry)
    except (OSError, ValueError) as error:
        return {"id": "knowledge_source", "status": "FAIL", "detail": f"来源登记表不可解析: {error}", "registry": str(registry)}

    issues: list[str] = []
    if not entries:
        eq_labels = _paper_eq_labels(paper_dir)
        if eq_labels:
            return {
                "id": "knowledge_source",
                "status": "FAIL",
                "detail": "来源登记表为空但论文存在公式标签: " + ", ".join(eq_labels[:5]),
                "registry": str(registry),
                "entries": 0,
            }
        return {
            "id": "knowledge_source",
            "status": "SKIP",
            "detail": "来源登记表为空；知识来源门未验证（SKIP 不是通过）",
            "registry": str(registry),
            "entries": 0,
        }

    keys = [str(entry.get("key") or "").strip() for entry in entries]
    if any(not key for key in keys):
        issues.append("存在没有 key 的登记条目")
    duplicates = sorted({key for key in keys if key and keys.count(key) > 1})
    if duplicates:
        issues.append("登记键重复: " + ", ".join(duplicates[:5]))

    try:
        grades = load_grade_config(thresholds)
    except (OSError, ValueError) as error:
        return {"id": "knowledge_source", "status": "FAIL", "detail": f"来源分级配置不可用: {error}", "registry": str(registry)}

    submission = _submission_date(thresholds, submission_date)
    cache_paths = [problem_dir / name for name in _CACHE_NAMES]
    # 登记表同目录下的缓存也认（fixture 或用户把两者放在一起时）
    cache_paths.append(registry.parent / "source_verification.json")
    cache = load_verification_cache(cache_paths, thresholds, key_file)
    if cache["exists"] and not cache["valid"]:
        issues.append("核验缓存不合法: " + "; ".join(cache["issues"][:3]))

    critical_types = set(
        str(item).strip()
        for item in (
            get_threshold(thresholds, "knowledgeSource", "requireSourceForTypes", _DEFAULT_CRITICAL_TYPES)
            or _DEFAULT_CRITICAL_TYPES
        )
    )
    critical_types = {_norm_type(item) for item in critical_types}
    states: dict[str, dict[str, Any]] = {}
    critical_count = 0
    generic_count = 0
    verified_count = 0
    unverified: list[str] = []
    external_count = 0

    for entry in entries:
        key = str(entry.get("key") or "").strip()
        entry_type = _norm_type(entry.get("type") or entry.get("kind"))
        if entry_type in critical_types or entry.get("critical") is True:
            critical_count += 1
        source = entry.get("source") if isinstance(entry.get("source"), dict) else {}
        if source.get("doi") or source.get("url") or source.get("link"):
            external_count += 1
        state = _entry_source_state(
            entry,
            workspace=problem_dir,
            grades=grades,
            cache=cache,
            submission=submission,
        )
        states[key] = state
        if state["kind"] == "fail":
            issues.append(state["reason"])
        elif state["kind"] == "unverified":
            unverified.append(state["reason"])
        elif state["kind"] == "generic":
            generic_count += 1
        elif state["kind"] == "verified":
            verified_count += 1

    issues.extend(_check_b_crosschecks(entries, states, grades, cache, submission))

    # 每个公式标签都要有登记条目覆盖
    eq_labels = _paper_eq_labels(paper_dir)
    covered: set[str] = set()
    for entry in entries:
        refs = _as_list(entry.get("paperRefs") or entry.get("paper_refs") or entry.get("refs"))
        covered.update(refs)
    missing_labels = [label for label in eq_labels if label not in covered]
    if missing_labels:
        issues.append("公式标签未登记来源: " + ", ".join(missing_labels[:5]))

    status = "FAIL" if issues else ("SKIP" if unverified else "PASS")
    detail_parts = [
        f"登记={len(entries)}",
        f"关键={critical_count}",
        f"外部={external_count}",
        f"已验证={verified_count}",
        f"通用自推导={generic_count}",
        f"公式={len(eq_labels)}",
    ]
    if issues:
        detail_parts.append("; ".join(issues[:5]))
    elif unverified:
        detail_parts.append("; ".join(unverified[:3]))
    elif not external_count and not eq_labels:
        detail_parts.append("无外部知识条目")
    return {
        "id": "knowledge_source",
        "status": status,
        "detail": ", ".join(detail_parts),
        "registry": str(registry),
        "entries": len(entries),
        "critical_entries": critical_count,
        "external_entries": external_count,
        "verified_entries": verified_count,
        "generic_entries": generic_count,
        "unverified_entries": len(unverified),
        "equation_labels": len(eq_labels),
        "cache": cache.get("path", ""),
    }


def _parser():
    import argparse

    parser = argparse.ArgumentParser(description="知识来源门（knowledge_source）")
    parser.add_argument("problem", help="赛题工作区，如 2026C")
    parser.add_argument("--root", default=".", help="项目根目录")
    parser.add_argument("--sources", default=None, help="来源登记表路径")
    parser.add_argument("--submission-date", default=None, help="提交日期 YYYY-MM-DD")
    parser.add_argument("--thresholds", default=None, help="thresholds.json 路径")
    parser.add_argument("--key-file", default=None, help="核验签名密钥路径（默认读环境变量/thresholds）")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    return parser


def main() -> None:
    from .verify_all import resolve_workspace

    args = _parser().parse_args()
    try:
        workspace = resolve_workspace(Path(args.root).resolve(), args.problem)
        result = check_knowledge_source(
            workspace,
            workspace / "论文",
            load_thresholds(args.thresholds),
            args.submission_date,
            args.sources,
            key_file=args.key_file,
        )
    except Exception as error:  # noqa: BLE001 - CLI 边界
        print_json({"id": "knowledge_source", "status": "ERROR", "detail": str(error)})
        raise SystemExit(EXIT_INPUT)
    print_json(result)
    raise SystemExit(EXIT_OK if result["status"] in {"PASS", "N/A"} else EXIT_FAIL if result["status"] in {"FAIL", "ERROR"} else EXIT_SKIP)


if __name__ == "__main__":
    setup_stdio()
    main()
