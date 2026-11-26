"""知识来源核验共享层：域名分级、签名密钥、核验缓存。

设计目标：
- 域名分级只从 ``values/source_grades.json`` 读取，脚本内不硬编码域名；
- 核验缓存必须由独立脚本 ``scripts/verify_sources.py`` 用本机密钥签名，
  门禁只认签名、HTTP 状态、页面标题、发布者、响应体哈希等完整字段；
- 缓存缺失时外部来源只能记 SKIP（不是 PASS）；缓存存在但字段不全/签名无效
  直接 FAIL，防止手写 ``sha256`` 自证。

密钥默认放在用户主目录 ``~/.dsh/ultramath/source_verify.key``，不在仓库内。
可用环境变量 ``ULTRAMATH_SOURCE_KEY_FILE`` 或 ``thresholds.knowledgeSource.keyFile``
覆盖（测试用）。
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import urlparse

from .common import get_threshold, read_text, skill_root

SCHEMA_VERSION = "1.3.0"
VERIFIER_NAME = "verify_sources.py"
KEY_ENV = "ULTRAMATH_SOURCE_KEY_FILE"
DEFAULT_KEY_PATH = Path.home() / ".dsh" / "ultramath" / "source_verify.key"
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$", re.I)
_HEX_RE = re.compile(r"^[0-9a-f]+$", re.I)

# 缓存记录允许的顶层文件位置（相对工作区）
CACHE_NAMES: tuple[str, ...] = (
    "source_verification.json",
    "results/source_verification.json",
    "求解/results/source_verification.json",
    "审稿/source_verification.json",
    "求解/审稿/source_verification.json",
    "citation_verification.json",
    "审稿/citation_verification.json",
)


def _normalized_domains(values: Any) -> list[str]:
    result: list[str] = []
    for value in values if isinstance(values, list) else []:
        text = str(value).strip().lower().lstrip(".")
        if not text:
            continue
        text = text.removeprefix("www.")
        result.append(text)
    return list(dict.fromkeys(result))


def load_grade_config(thresholds: dict[str, Any] | None = None) -> dict[str, Any]:
    """读取域名分级配置。

    路径优先取 ``knowledgeSource.gradesFile``；相对路径按技能根目录解析。
    默认 ``values/source_grades.json``。
    """
    section = thresholds.get("knowledgeSource") if isinstance(thresholds, dict) else None
    raw_path = None
    if isinstance(section, dict):
        raw_path = section.get("gradesFile") or section.get("sourceGradesFile")
    path = Path(raw_path).expanduser() if raw_path else skill_root() / "values" / "source_grades.json"
    if not path.is_absolute():
        path = skill_root() / path
    payload = json.loads(read_text(path))
    grades = payload.get("grades") if isinstance(payload, dict) else None
    if not isinstance(grades, dict):
        raise ValueError(f"来源分级配置缺 grades: {path}")
    blacklist = payload.get("blacklist") if isinstance(payload, dict) else None
    return {
        "path": str(path),
        "A": _normalized_domains((grades.get("A") or {}).get("domains")),
        "B": _normalized_domains((grades.get("B") or {}).get("domains")),
        "blacklist": _normalized_domains((blacklist or {}).get("domains")),
        "preprint": _normalized_domains(payload.get("preprintDomains")),
        "doiResolvers": _normalized_domains(payload.get("doiResolverDomains")),
    }


def domain_of(url: str) -> str:
    """从 URL 取小写 host；不是 http(s) 返回空串。"""
    parsed = urlparse(str(url or "").strip())
    if parsed.scheme.lower() not in {"http", "https"}:
        return ""
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    return host.removeprefix("www.")


def domain_hits(domain: str, candidates: Iterable[str]) -> bool:
    host = (domain or "").strip().lower().rstrip(".")
    if not host:
        return False
    host = host.removeprefix("www.")
    for candidate in candidates:
        item = str(candidate).strip().lower().rstrip(".")
        if not item:
            continue
        item = item.removeprefix("www.")
        if host == item or host.endswith("." + item):
            return True
    return False


def classify_url(url: str, grades: dict[str, Any]) -> tuple[str | None, str]:
    """返回 ``(grade, domain)``；grade 为 A/B/BLACKLIST/None。"""
    domain = domain_of(url)
    if not domain:
        return None, ""
    if domain_hits(domain, grades.get("blacklist", [])):
        return "BLACKLIST", domain
    if domain_hits(domain, grades.get("A", [])):
        return "A", domain
    if domain_hits(domain, grades.get("B", [])):
        return "B", domain
    return None, domain


def is_preprint_url(url: str, grades: dict[str, Any]) -> bool:
    domain = domain_of(url)
    return domain_hits(domain, grades.get("preprint", []))


def is_doi_resolver(url: str, grades: dict[str, Any]) -> bool:
    domain = domain_of(url)
    return domain_hits(domain, grades.get("doiResolvers", []))


def key_path(thresholds: dict[str, Any] | None = None, explicit: str | Path | None = None) -> Path:
    """解析核验签名密钥路径。"""
    if explicit:
        return Path(explicit).expanduser()
    env = os.environ.get(KEY_ENV)
    if env:
        return Path(env).expanduser()
    section = thresholds.get("knowledgeSource") if isinstance(thresholds, dict) else None
    raw = None
    if isinstance(section, dict):
        raw = section.get("keyFile") or section.get("key_file")
    if raw:
        return Path(str(raw)).expanduser()
    return DEFAULT_KEY_PATH


def load_or_create_key(path: str | Path) -> bytes:
    """读取或生成 32 字节 HMAC 密钥；文件内容为 64 位十六进制。"""
    target = Path(path).expanduser()
    if target.is_file():
        text = read_text(target).strip()
        if not text:
            raise ValueError(f"核验密钥为空: {target}")
        if _HEX_RE.fullmatch(text) and len(text) >= 64:
            try:
                return bytes.fromhex(text[:64])
            except ValueError as error:
                raise ValueError(f"核验密钥不是合法十六进制: {target}") from error
        raise ValueError(f"核验密钥格式错误（需 64 位十六进制）: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    key = secrets.token_bytes(32)
    target.write_text(key.hex(), encoding="utf-8", newline="\n")
    try:
        target.chmod(0o600)
    except OSError:
        pass
    return key


def read_key(path: str | Path) -> bytes:
    """只读密钥；不存在时抛出，门禁据此判无法验证。"""
    target = Path(path).expanduser()
    if not target.is_file():
        raise FileNotFoundError(f"核验密钥不存在: {target}")
    return load_or_create_key(target)


def canonical_record(record: dict[str, Any]) -> str:
    payload = {key: value for key, value in record.items() if key != "signature"}
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sign_record(record: dict[str, Any], key: bytes) -> str:
    return hmac.new(key, canonical_record(record).encode("utf-8"), hashlib.sha256).hexdigest()


def verify_record_signature(record: dict[str, Any], key: bytes) -> bool:
    signature = str(record.get("signature") or "").strip().lower()
    if not _SHA256_RE.fullmatch(signature):
        return False
    expected = sign_record(record, key)
    return hmac.compare_digest(signature, expected)


def _parse_iso_datetime(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None


def _record_shape_ok(record: dict[str, Any]) -> tuple[bool, str]:
    required = ("key", "requestedUrl", "httpStatus", "fetchedAt", "grade", "observedGrade", "signature")
    for field in required:
        if field not in record or str(record.get(field, "")).strip() == "":
            if field == "httpStatus" and record.get(field) == 0:
                continue
            return False, f"缺少字段 {field}"
    if _parse_iso_datetime(record.get("fetchedAt")) is None:
        return False, "fetchedAt 不是 ISO 时间"
    status = record.get("httpStatus")
    try:
        status_number = int(status)
    except (TypeError, ValueError):
        return False, "httpStatus 不是整数"
    if record.get("errorKind") == "network":
        return True, ""
    if status_number != 200:
        return True, ""
    for field in ("finalUrl", "title", "publisher", "contentType", "bodySha256", "bodyBytes"):
        if field not in record or str(record.get(field, "")).strip() == "":
            return False, f"HTTP 200 记录缺少字段 {field}"
    if not str(record.get("finalUrl", "")).startswith(("http://", "https://")):
        return False, "finalUrl 不是 http(s)"
    if not _SHA256_RE.fullmatch(str(record.get("bodySha256", "")).strip()):
        return False, "bodySha256 不是 64 位十六进制"
    try:
        if int(record.get("bodyBytes")) <= 0:
            return False, "bodyBytes 必须为正"
    except (TypeError, ValueError):
        return False, "bodyBytes 不是整数"
    if not str(record.get("title", "")).strip():
        return False, "页面标题为空"
    if not str(record.get("publisher", "")).strip():
        return False, "发布者/机构为空"
    return True, ""


def load_verification_cache(
    paths: Iterable[str | Path],
    thresholds: dict[str, Any] | None = None,
    key_file: str | Path | None = None,
) -> dict[str, Any]:
    """加载并校验签名缓存。

    返回 ``exists/valid/issues/records/path``。``records`` 是 key -> record。
    任一缓存文件解析失败、字段不全或签名不对，``valid=False``；门禁必须 FAIL。
    """
    key_path_value = key_path(thresholds, key_file)
    existing_paths: list[Path] = []
    seen_paths: set[str] = set()
    for path in paths:
        candidate = Path(path)
        if not candidate.is_file():
            continue
        identity = str(candidate.resolve())
        if identity in seen_paths:
            continue
        seen_paths.add(identity)
        existing_paths.append(candidate)
    if not existing_paths:
        return {"exists": False, "valid": True, "issues": [], "records": {}, "path": ""}
    try:
        key = read_key(key_path_value)
    except (OSError, ValueError) as error:
        return {
            "exists": True,
            "valid": False,
            "issues": [f"核验密钥不可用，无法验证缓存签名: {error}"],
            "records": {},
            "path": str(existing_paths[0]),
        }

    records: dict[str, dict[str, Any]] = {}
    issues: list[str] = []
    for path in existing_paths:
        try:
            payload = json.loads(read_text(path))
        except (OSError, ValueError) as error:
            issues.append(f"{path.name} 不可解析: {error}")
            continue
        if not isinstance(payload, dict):
            issues.append(f"{path.name} 顶层不是对象")
            continue
        if str(payload.get("schemaVersion", "")).strip() not in {"", SCHEMA_VERSION}:
            issues.append(f"{path.name} schemaVersion 不是 {SCHEMA_VERSION}")
        raw_records = payload.get("records")
        if not isinstance(raw_records, list):
            raw_records = payload.get("entries")
        if not isinstance(raw_records, list):
            issues.append(f"{path.name} 缺 records/entries 列表")
            continue
        for raw in raw_records:
            if not isinstance(raw, dict):
                issues.append(f"{path.name} 记录不是对象")
                continue
            shape_ok, reason = _record_shape_ok(raw)
            if not shape_ok:
                issues.append(f"{path.name}/{raw.get('key', '?')}: {reason}")
                continue
            if not verify_record_signature(raw, key):
                issues.append(f"{path.name}/{raw.get('key', '?')}: 签名无效（缓存不是核验脚本生成）")
                continue
            key_name = str(raw.get("key", "")).strip()
            if key_name in records:
                issues.append(f"{path.name}: 重复核验键 {key_name}")
                continue
            records[key_name] = raw
    return {
        "exists": True,
        "valid": not issues,
        "issues": issues,
        "records": records,
        "path": str(existing_paths[0]),
    }


def cache_key_for(key: str, requested_url: str = "", doi: str = "") -> str:
    """verifier 用注册表 key 作为缓存键；这里只做统一清洗。"""
    return str(key).strip()


def record_matches(
    record: dict[str, Any],
    key: str | None = None,
    url: str = "",
    doi: str = "",
) -> bool:
    if key and str(record.get("key", "")).strip() == str(key).strip():
        return True
    if doi:
        record_doi = str(record.get("doi", "")).strip().lower().removeprefix("doi:")
        if record_doi and record_doi == str(doi).strip().lower().removeprefix("doi:"):
            return True
    if url:
        target = str(url).strip().rstrip("/").lower()
        for field in ("requestedUrl", "finalUrl"):
            candidate = str(record.get(field, "")).strip().rstrip("/").lower()
            if candidate and candidate == target:
                return True
    return False


def date_in_future(value: Any, submission: date | None) -> bool:
    """抓取日期是否晚于提交日期；无提交日期时返回 False。"""
    parsed = _parse_iso_datetime(value)
    if parsed is None or submission is None:
        return False
    return parsed.date() > submission
