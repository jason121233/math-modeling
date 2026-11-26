#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""夹具在线核对：在显式 ``--online`` 时联网检索，与夹具声明的“当前情况”比对。

默认离线、确定性测试不依赖网络。每个夹具可以在根目录放
``online_checks.json``，声明至少一条可联网核对的检索：

```json
{
  "schemaVersion": "1.3.2",
  "checks": [
    {
      "id": "2026c-penguin-acoustic",
      "provider": "crossref",
      "query": "African penguin acoustic communication",
      "rows": 3,
      "expectTitleAll": ["penguin", "acoustic"],
      "minYear": 2000
    }
  ]
}
```

支持 ``crossref``（Crossref 文献检索）和 ``url``（直接抓页面读 title）两种
provider。网络不可用/429 重试耗尽记 ``SKIP``（不能冒充 PASS）；检索到结果但
标题/年份不符合声明记 ``MISMATCH``（FAIL）。它不替代 ``verify_sources.py``
的签名缓存，只回答“夹具声明的外部事实，现在还能不能搜到同方向的结果”。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import quote_plus, urlparse
from urllib.request import Request, urlopen

_SCHEMA = "1.3.2"
_CHECK_NAMES = ("online_checks.json", "results/online_checks.json")
_TIMEOUT_DEFAULT = 20.0
_MAX_RETRY = 3
_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
_TAG_RE = re.compile(r"<[^>]+>")


class OnlineError(RuntimeError):
    """网络层失败；调用方应记 SKIP 而不是 FAIL。"""

    def __init__(self, message: str):
        super().__init__(message)
        self.kind = "network"


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _normalize(text: Any) -> str:
    cleaned = _TAG_RE.sub(" ", str(text or ""))
    return re.sub(r"\s+", " ", cleaned).strip().lower()


def _find_checks_file(fixture_dir: Path) -> Path | None:
    for relative in _CHECK_NAMES:
        path = fixture_dir / relative
        if path.is_file():
            return path
    return None


def _year_of(item: dict[str, Any]) -> int | None:
    for field in ("published", "published-print", "published-online", "issued"):
        raw = item.get(field)
        if not isinstance(raw, dict):
            continue
        parts = raw.get("date-parts")
        if isinstance(parts, list) and parts and isinstance(parts[0], list) and parts[0]:
            try:
                return int(parts[0][0])
            except (TypeError, ValueError):
                continue
    value = item.get("publication_year") or item.get("year")
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _doi_of(item: dict[str, Any]) -> str:
    for field in ("DOI", "doi"):
        value = str(item.get(field) or "").strip()
        if value:
            return value
    return ""


def _title_of(item: dict[str, Any]) -> str:
    title = item.get("title")
    if isinstance(title, list) and title:
        return _normalize(title[0])
    if isinstance(title, str):
        return _normalize(title)
    return ""


def _fetch_crossref(check: dict[str, Any], timeout: float) -> list[dict[str, Any]]:
    query = str(check.get("query") or "").strip()
    if not query:
        raise ValueError("crossref check 缺少 query")
    rows = max(1, min(10, int(check.get("rows", 3))))
    endpoint = (
        "https://api.crossref.org/works?query.bibliographic="
        + quote_plus(query)
        + f"&rows={rows}&select=DOI,title,published,published-print,published-online"
    )
    request = Request(
        endpoint,
        headers={
            "User-Agent": "UltraMathFixtureOnline/1.3.2 (+offline gate; mailto:ultramath@example.invalid)",
            "Accept": "application/json",
        },
    )
    last_error = ""
    for attempt in range(_MAX_RETRY):
        try:
            with urlopen(request, timeout=timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
            items = payload.get("message", {}).get("items", [])
            if not isinstance(items, list):
                raise ValueError("Crossref 返回 message.items 不是数组")
            return [item for item in items if isinstance(item, dict)]
        except HTTPError as error:
            last_error = f"HTTP {error.code} {error.reason}"
            if error.code not in {429, 500, 502, 503, 504} or attempt + 1 >= _MAX_RETRY:
                break
            retry_after = error.headers.get("Retry-After") if error.headers else None
            try:
                delay = float(retry_after) if retry_after else 1.0 * (attempt + 1)
            except ValueError:
                delay = 1.0 * (attempt + 1)
            time.sleep(min(8.0, max(1.0, delay)))
        except (URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError) as error:
            last_error = f"网络/解析失败: {error}"
            if attempt + 1 < _MAX_RETRY:
                time.sleep(1.0 * (attempt + 1))
                continue
            break
    raise OnlineError(last_error or "Crossref 请求失败")


def _fetch_url(check: dict[str, Any], timeout: float) -> list[dict[str, Any]]:
    url = str(check.get("url") or "").strip()
    if not url:
        raise ValueError("url check 缺少 url")
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("url check 只支持 http(s)")
    request = Request(
        url,
        headers={
            "User-Agent": "UltraMathFixtureOnline/1.3.2 (+offline gate)",
            "Accept": "text/html,application/xhtml+xml",
        },
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            body = response.read(4 * 1024 * 1024).decode("utf-8", errors="replace")
    except (HTTPError, URLError, TimeoutError, OSError) as error:
        raise OnlineError(f"页面抓取失败: {error}") from error
    match = _TITLE_RE.search(body)
    title = re.sub(r"\s+", " ", match.group(1)).strip() if match else ""
    return [{"title": title, "DOI": "", "url": url, "publication_year": None}]


_FETCHERS: dict[str, Callable[[dict[str, Any], float], list[dict[str, Any]]]] = {
    "crossref": _fetch_crossref,
    "url": _fetch_url,
}


def _matches(item: dict[str, Any], check: dict[str, Any]) -> bool:
    title = _title_of(item)
    all_terms = [_normalize(term) for term in check.get("expectTitleAll", []) if _normalize(term)]
    any_terms = [_normalize(term) for term in check.get("expectTitleAny", []) if _normalize(term)]
    if all_terms and not all(term in title for term in all_terms):
        return False
    if any_terms and not any(term in title for term in any_terms):
        return False
    minimum = check.get("minYear")
    if minimum is not None:
        year = _year_of(item)
        # Crossref 的检索结果不总是带 published；缺年份时不拿它当反证，
        # 只拦“明确早于声明下限”的结果。
        if year is not None and year < int(minimum):
            return False
    return True


def _check_one(
    check: dict[str, Any],
    timeout: float,
    fetcher: Callable[[dict[str, Any], float], list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    check_id = str(check.get("id") or "check")
    provider = str(check.get("provider") or "crossref").strip().lower()
    base = {
        "id": check_id,
        "provider": provider,
        "query": check.get("query") or check.get("url") or "",
    }
    if provider not in _FETCHERS:
        return {**base, "status": "FAIL", "detail": f"未知 provider: {provider}"}
    all_terms = [_normalize(term) for term in check.get("expectTitleAll", []) if _normalize(term)]
    any_terms = [_normalize(term) for term in check.get("expectTitleAny", []) if _normalize(term)]
    if not all_terms and not any_terms:
        return {**base, "status": "FAIL", "detail": "必须声明 expectTitleAll 或 expectTitleAny，不能空条件放行"}
    fetch = fetcher or _FETCHERS[provider]
    try:
        items = fetch(check, timeout)
    except OnlineError as error:
        return {**base, "status": "SKIP", "detail": str(error), "latest": None}
    except (ValueError, TypeError) as error:
        return {**base, "status": "FAIL", "detail": str(error), "latest": None}

    matched = [item for item in items if _matches(item, check)]
    # 命中项里优先展示年份最新的，避免“声明已对上，但展示的是 1999 年旧文”。
    matched_sorted = sorted(matched, key=lambda item: _year_of(item) or -1, reverse=True)
    top = matched_sorted[0] if matched_sorted else (items[0] if items else {})
    latest = {
        "title": _title_of(top) if top else "",
        "doi": _doi_of(top) if top else "",
        "year": _year_of(top) if top else None,
        "url": str(top.get("url") or "") if top else "",
    }
    if matched:
        return {**base, "status": "CURRENT", "detail": "检索到符合声明的当前结果", "latest": latest, "matched": len(matched)}
    return {
        **base,
        "status": "MISMATCH",
        "detail": "检索到结果，但没有标题/年份符合声明",
        "latest": latest,
        "matched": 0,
    }


def check_fixture(
    fixture_dir: Path,
    timeout: float = _TIMEOUT_DEFAULT,
    fetcher: Callable[[dict[str, Any], float], list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """检查单个夹具的 ``online_checks.json``；无文件时 SKIP。"""
    path = _find_checks_file(fixture_dir)
    if path is None:
        return {"fixture": f"{fixture_dir.parent.name}/{fixture_dir.name}", "status": "SKIP", "detail": "无 online_checks.json", "checks": []}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        return {"fixture": f"{fixture_dir.parent.name}/{fixture_dir.name}", "status": "FAIL", "detail": f"online_checks.json 不可读: {error}", "checks": []}
    checks = payload.get("checks") if isinstance(payload, dict) else None
    if not isinstance(checks, list) or not checks:
        return {"fixture": f"{fixture_dir.parent.name}/{fixture_dir.name}", "status": "FAIL", "detail": "checks 必须是非空数组", "checks": []}

    results = [_check_one(check, timeout, fetcher) for check in checks if isinstance(check, dict)]
    if not results:
        return {"fixture": f"{fixture_dir.parent.name}/{fixture_dir.name}", "status": "FAIL", "detail": "checks 中没有合法对象", "checks": []}
    statuses = {item["status"] for item in results}
    if "FAIL" in statuses:
        status = "FAIL"
    elif "MISMATCH" in statuses:
        status = "FAIL"
    elif "SKIP" in statuses:
        status = "SKIP"
    else:
        status = "PASS"
    detail = f"{sum(1 for item in results if item['status'] == 'CURRENT')}/{len(results)} 条命中当前结果"
    return {"fixture": f"{fixture_dir.parent.name}/{fixture_dir.name}", "status": status, "detail": detail, "checks": results, "checksFile": str(path)}


def exit_code_for(result: dict[str, Any]) -> int:
    return {"PASS": 0, "SKIP": 3}.get(str(result.get("status")), 1)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="夹具在线核对（显式 --online 才联网）")
    parser.add_argument("--root", default="benchmarks/apmcm/fixtures", help="夹具根目录")
    parser.add_argument("--fixture", default=None, help="只核对指定夹具目录（如 2026C/minimal-ok）")
    parser.add_argument("--timeout", type=float, default=_TIMEOUT_DEFAULT, help="单次请求超时秒数")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    return parser


def main() -> None:
    args = _build_parser().parse_args()
    root = Path(args.root)
    if args.fixture:
        raw = Path(args.fixture)
        candidates = [root / raw]
        if len(raw.parts) == 2:
            # 兼容 ``2026C/minimal-ok`` 与 ``minimal-ok/2026C`` 两种写法。
            candidates.append(root / raw.parts[1] / raw.parts[0])
        targets = [path for path in candidates if path.is_dir()]
        if not targets:
            print(f"错误：夹具不存在: {root / raw}", file=sys.stderr)
            raise SystemExit(2)
    else:
        targets = sorted(path.parent for path in root.glob("*/*/online_checks.json"))
    results = [check_fixture(path, timeout=max(1.0, args.timeout)) for path in targets]
    if args.json:
        print(json.dumps({"root": str(root), "results": results}, ensure_ascii=False, indent=2))
    else:
        for result in results:
            print(f"{result['fixture']}: {result['status']} ({result['detail']})")
            for check in result.get("checks", []):
                latest = check.get("latest") or {}
                print(
                    f"  - {check['id']}: {check['status']} | {check.get('detail', '')}"
                    + (f" | {latest.get('title', '')[:100]}" if latest.get("title") else "")
                )
    if not results:
        raise SystemExit(2)
    worst = 1 if any(result["status"] == "FAIL" for result in results) else 3 if any(result["status"] == "SKIP" for result in results) else 0
    raise SystemExit(worst)


if __name__ == "__main__":
    main()
