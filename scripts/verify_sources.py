#!/usr/bin/env python3
"""独立知识来源核验脚本：联网抓取 DOI/URL，生成带签名的核验缓存。

用法::

    python scripts/verify_sources.py 2026C --root .
    python scripts/verify_sources.py 2026C --root . --sources results/sources.json
    python scripts/verify_sources.py 2026C --root . --json

它只负责“回访来源、记录证据、签名缓存”，不改论文、不改注册表。门禁
``scripts/review_loop/verify_all.py`` 只认本脚本生成且签名有效的
``source_verification.json``；手写 DOI/URL + 日期 + sha256 不能通过。

退出码：0 全部核验通过 / 1 至少一条不可解析或分级不符 / 2 输入错误 /
3 无网络（外部来源整门只能 SKIP，不能当 PASS）。
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import socket
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urljoin, urlparse
from urllib.request import Request, urlopen

_SCRIPTS_DIR = Path(__file__).resolve().parent
for _candidate in (_SCRIPTS_DIR.parent, _SCRIPTS_DIR):
    if str(_candidate) not in sys.path:
        sys.path.insert(0, str(_candidate))

from review_loop.common import load_thresholds, print_json, read_text, setup_stdio, skill_root  # noqa: E402
from review_loop.source_verify import (  # noqa: E402
    SCHEMA_VERSION,
    VERIFIER_NAME,
    classify_url,
    is_doi_resolver,
    is_preprint_url,
    key_path,
    load_grade_config,
    load_or_create_key,
    sign_record,
)

setup_stdio()

_MAX_BODY_BYTES = 20 * 1024 * 1024
_DOI_RE = re.compile(r"(?i)^10\.\d{4,9}/\S+$")
_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
_META_RE = re.compile(r"<meta\b[^>]*>", re.I)
_ATTR_RE = re.compile(r"([\w:.-]+)\s*=\s*(?:\"([^\"]*)\"|'([^']*)'|([^\s>]+))", re.I)

_REGISTRY_NAMES = (
    "results/sources.json",
    "求解/results/sources.json",
    "求解/模型推导/知识来源登记.json",
    "知识来源登记.json",
)


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _find_registry(workspace: Path, explicit: str | None = None) -> Path | None:
    if explicit:
        path = Path(explicit).expanduser()
        if not path.is_absolute():
            path = (workspace / path).resolve()
        return path if path.is_file() else None
    for name in _REGISTRY_NAMES:
        path = workspace / name
        if path.is_file():
            return path
    return None


def _load_registry(path: Path) -> dict[str, Any]:
    payload = json.loads(read_text(path))
    if isinstance(payload, list):
        return {"schemaVersion": SCHEMA_VERSION, "entries": payload}
    if not isinstance(payload, dict):
        raise ValueError(f"来源登记表顶层必须是对象或数组: {path}")
    entries = payload.get("entries")
    if not isinstance(entries, list):
        raise ValueError(f"来源登记表缺 entries 数组: {path}")
    return payload


def _meta_value(html_text: str, names: tuple[str, ...]) -> str:
    for tag in _META_RE.findall(html_text):
        attrs: dict[str, str] = {}
        for match in _ATTR_RE.finditer(tag):
            key = (match.group(1) or "").lower()
            value = match.group(2) if match.group(2) is not None else match.group(3) if match.group(3) is not None else match.group(4)
            attrs[key] = html.unescape(value or "")
        name = (attrs.get("name") or attrs.get("property") or "").lower()
        if name in names and attrs.get("content"):
            return attrs["content"].strip()
    return ""


def _page_title(html_text: str) -> str:
    meta = _meta_value(html_text, ("citation_title", "dc.title", "og:title"))
    if meta:
        return meta
    match = _TITLE_RE.search(html_text)
    if not match:
        return ""
    return html.unescape(re.sub(r"\s+", " ", match.group(1))).strip()


def _publisher(html_text: str, final_url: str) -> str:
    meta = _meta_value(
        html_text,
        (
            "citation_publisher",
            "dc.publisher",
            "og:site_name",
            "application-name",
        ),
    )
    if meta:
        return meta
    host = urlparse(final_url).hostname or ""
    return host.removeprefix("www.")


def _decode_body(data: bytes, content_type: str) -> str:
    match = re.search(r"charset\s*=\s*([\w-]+)", content_type or "", re.I)
    candidates = [match.group(1)] if match else []
    candidates.extend(["utf-8", "gb18030", "latin-1"])
    for encoding in candidates:
        try:
            return data.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
    return data.decode("utf-8", errors="replace")


def _request_url(source: dict[str, Any]) -> tuple[str, str]:
    """返回 ``(request_url, doi)``。DOI 优先解析到出版社落地页。"""
    doi = str(source.get("doi") or "").strip().removeprefix("doi:").strip()
    url = str(source.get("url") or source.get("link") or "").strip()
    if doi:
        return f"https://doi.org/{quote(doi, safe='/')}", doi
    return url, ""


def _fetch_one(
    entry: dict[str, Any],
    grades: dict[str, Any],
    timeout: float,
) -> dict[str, Any]:
    key = str(entry.get("key") or "").strip()
    source = entry.get("source") if isinstance(entry.get("source"), dict) else {}
    request_url, doi = _request_url(source)
    declared_grade = str(source.get("grade") or "").strip().upper()
    record: dict[str, Any] = {
        "key": key,
        "doi": doi,
        "requestedUrl": request_url,
        "finalUrl": "",
        "httpStatus": 0,
        "fetchedAt": _now(),
        "title": "",
        "publisher": "",
        "contentType": "",
        "bodySha256": "",
        "bodyBytes": 0,
        "grade": declared_grade,
        "observedGrade": "UNKNOWN",
        "preprint": False,
        "errorKind": "",
        "error": "",
    }

    if not request_url:
        record.update({"errorKind": "input", "error": "条目没有 URL/DOI"})
        return record

    record["preprint"] = is_preprint_url(request_url, grades)
    request = Request(
        request_url,
        headers={
            "User-Agent": "UltraMathSourceVerifier/1.3.1 (+offline gate)",
            "Accept": "text/html,application/xhtml+xml,application/pdf;q=0.9,*/*;q=0.8",
        },
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            status = int(getattr(response, "status", 200) or 200)
            final_url = str(response.geturl() or request_url)
            content_type = str(response.headers.get("Content-Type") or "")
            body = response.read(_MAX_BODY_BYTES + 1)
            if len(body) > _MAX_BODY_BYTES:
                record.update(
                    {
                        "httpStatus": status,
                        "finalUrl": final_url,
                        "contentType": content_type,
                        "errorKind": "body",
                        "error": f"响应体超过 {_MAX_BODY_BYTES} 字节，拒绝生成核验缓存",
                    }
                )
                return record
    except HTTPError as error:
        record.update(
            {
                "httpStatus": int(error.code or 0),
                "finalUrl": str(error.geturl() or request_url),
                "contentType": str(error.headers.get("Content-Type") or "") if error.headers else "",
                "errorKind": "http",
                "error": f"HTTP {error.code} {error.reason}",
            }
        )
        return record
    except (URLError, TimeoutError, socket.timeout, OSError) as error:
        record.update({"errorKind": "network", "error": f"网络不可用/超时: {error}"})
        return record

    text = _decode_body(body, content_type)
    observed_grade, domain = classify_url(final_url, grades)
    record.update(
        {
            "httpStatus": status,
            "finalUrl": final_url,
            "contentType": content_type,
            "title": _page_title(text),
            "publisher": _publisher(text, final_url),
            "bodySha256": hashlib.sha256(body).hexdigest(),
            "bodyBytes": len(body),
            "observedGrade": observed_grade or "UNLISTED",
            "preprint": is_preprint_url(final_url, grades) or record["preprint"],
        }
    )

    if status != 200:
        record.update({"errorKind": "http", "error": f"HTTP {status}，不是 200"})
        return record
    if not record["title"]:
        record.update({"errorKind": "content", "error": "页面没有可解析标题"})
        return record
    if not record["publisher"]:
        record.update({"errorKind": "content", "error": "页面没有发布者/机构"})
        return record
    if doi and is_doi_resolver(final_url, grades):
        record.update({"errorKind": "doi", "error": "DOI 仍停在解析器，未到出版社落地页"})
        return record
    if observed_grade == "BLACKLIST":
        record.update({"errorKind": "blacklist", "error": "落地页命中黑名单域名"})
        return record
    if observed_grade not in {"A", "B"}:
        record.update({"errorKind": "grade", "error": f"落地页域名不在 A/B 分级表: {domain}"})
        return record
    if declared_grade not in {"A", "B"}:
        record.update({"errorKind": "grade", "error": f"登记表分级非法: {declared_grade or '空'}"})
        return record
    if observed_grade != declared_grade:
        record.update(
            {
                "errorKind": "grade",
                "error": f"登记分级 {declared_grade} 与落地页实际分级 {observed_grade} 不一致",
            }
        )
        return record
    if record["preprint"] and not bool(source.get("preprint")):
        record.update({"errorKind": "preprint", "error": "预印本必须显式标注 preprint: true"})
        return record

    record.update({"errorKind": "", "error": ""})
    return record


def verify_registry(
    registry_path: Path,
    cache_path: Path,
    thresholds: dict[str, Any] | None = None,
    key_file: str | Path | None = None,
    timeout: float = 20.0,
    grades: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """核验注册表中的外部来源并写签名缓存。"""
    payload = _load_registry(registry_path)
    grade_config = grades or load_grade_config(thresholds)
    key = load_or_create_key(key_path(thresholds, key_file))
    records: list[dict[str, Any]] = []
    errors: list[str] = []
    for entry in payload.get("entries", []):
        if not isinstance(entry, dict):
            errors.append("注册表条目不是对象")
            continue
        source = entry.get("source") if isinstance(entry.get("source"), dict) else {}
        if not (source.get("doi") or source.get("url") or source.get("link")):
            continue
        record = _fetch_one(entry, grade_config, timeout)
        record["signature"] = sign_record(record, key)
        records.append(record)
        if record.get("errorKind"):
            errors.append(f"{record.get('key')}: {record.get('error')}")

    cache_payload = {
        "schemaVersion": SCHEMA_VERSION,
        "generatedBy": VERIFIER_NAME,
        "generatedAt": _now(),
        "records": records,
    }
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(cache_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"ok": not errors, "errors": errors, "records": records, "cache": str(cache_path)}


def verification_exit_code(result: dict[str, Any]) -> int:
    """0 通过 / 1 有不可解析或分级不符 / 3 仅网络不可用（门禁应 SKIP）。"""
    records = [record for record in result.get("records", []) if isinstance(record, dict)]
    if result.get("ok"):
        return 0
    if records and all(record.get("errorKind") == "network" for record in records):
        return 3
    return 1


def _resolve_workspace(root: Path, problem: str) -> Path:
    root = root.resolve()
    direct = (root / problem).resolve()
    if direct.is_dir() and any((direct / marker).is_dir() for marker in ("求解", "论文")):
        return direct
    if root.is_dir() and any((root / marker).is_dir() for marker in ("求解", "论文")):
        return root
    if direct.is_dir():
        return direct
    raise ValueError(f"工作区不存在: {direct}（也没有 {root} 的 求解/论文 目录）")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="知识来源联网核验（生成签名缓存）")
    parser.add_argument("problem", help="赛题工作区，如 2026C")
    parser.add_argument("--root", default=".", help="项目根目录")
    parser.add_argument("--sources", default=None, help="来源登记表路径；默认自动查找 results/sources.json")
    parser.add_argument("--cache", default=None, help="核验缓存输出路径；默认与登记表同目录的 source_verification.json")
    parser.add_argument("--key-file", default=None, help="HMAC 密钥路径（默认 ~/.dsh/ultramath/source_verify.key）")
    parser.add_argument("--thresholds", default=None, help="thresholds.json 路径")
    parser.add_argument("--timeout", type=float, default=20.0, help="单条请求超时秒数")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    try:
        workspace = _resolve_workspace(Path(args.root), args.problem)
        registry = _find_registry(workspace, args.sources)
        if registry is None:
            print("错误：找不到来源登记表 results/sources.json", file=sys.stderr)
            raise SystemExit(2)
        thresholds = load_thresholds(args.thresholds)
        cache = Path(args.cache).expanduser() if args.cache else registry.parent / "source_verification.json"
        if not cache.is_absolute():
            cache = workspace / cache
        result = verify_registry(
            registry,
            cache,
            thresholds=thresholds,
            key_file=args.key_file,
            timeout=max(1.0, args.timeout),
        )
        if args.json:
            print_json(result)
        else:
            print(f"登记表: {registry}")
            print(f"核验缓存: {cache}")
            print(f"外部来源: {len(result['records'])} 条，失败 {len(result['errors'])} 条")
            for item in result["errors"][:8]:
                print(f"  - {item}")
            if not result["errors"]:
                print("全部通过；缓存已签名，可在门禁中验证。")
            elif verification_exit_code(result) == 3:
                print("网络不可用：仅记录网络失败，门禁对外部来源记 SKIP；不得当 PASS。")
        raise SystemExit(verification_exit_code(result))
    except SystemExit:
        raise
    except Exception as error:  # noqa: BLE001 - CLI 边界统一提示
        print(f"错误：{error}", file=sys.stderr)
        raise SystemExit(2)


if __name__ == "__main__":
    main()
