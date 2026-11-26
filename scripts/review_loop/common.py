"""审稿脚本共享基础设施 — UTF-8 输出、阈值单一源、子进程字节解码。

本模块只依赖标准库。所有 scripts/ 下的脚本都通过它获得:

1. ``setup_stdio()``：把 stdout/stderr 强制为 UTF-8 + replace，避免 cp936
   控制台遇到 ✅/❌/中文时抛 UnicodeEncodeError；3.7 以下无 reconfigure 时静默跳过。
2. ``load_thresholds()``：按固定优先级查找阈值文件（``--thresholds`` 参数 →
   ``$ULTRAMATH_THRESHOLDS`` → 技能根下 ``values/thresholds.json`` → 内置默认），并做深合并，
   保证缺键时仍有安全默认值；文件存在却解析不了 / 显式指定的路径不存在时报警
   （stderr + ``threshold_warnings()``，并随 ``print_json`` 进入 stdout JSON）。
3. ``decode_bytes()``：子进程一律以 bytes 捕获，再按 UTF-8（兼容 BOM）→ GB18030 →
   GBK → 本地编码 → mbcs 的顺序严格解码，彻底避开 Windows 上
   ``text=True, encoding="utf-8"`` 的假失败。
4. ``collect_tex_files()`` 等 LaTeX 源收集工具：各论文侧检查（format/placeholder/
   numbers/consistency）共用同一份"真正参与编译的 .tex"文件集与同一套剥注释规则。

退出码约定（写进各脚本 --help）: 0 通过 / 1 不通过 / 2 输入或环境错误 /
3 跳过（缺依赖、席位不足、规则不适用等——**跳过不等同于通过**）。
"""

from __future__ import annotations

import json
import locale
import os
import re
import sys
from pathlib import Path
from typing import Any, Iterable

# ── 退出码约定（全脚本统一） ────────────────────────────────
EXIT_OK = 0
EXIT_FAIL = 1
EXIT_INPUT = 2
EXIT_SKIP = 3

# ── 内置保守默认阈值（values/thresholds.json 缺失/缺键时兜底） ──
BUILTIN_THRESHOLDS: dict[str, Any] = {
    "verify": {"passBelow": 0.10, "failAbove": 0.30},
    "blindReview": {"awardScore": 85, "floor": 70, "spreadRecheck": 20, "seats": 3},
    "compile": {"runs": 2, "maxErrorLines": 0},
    "figures": {"minAvgScore": 80, "minDpi": 300},
    "aiTaste": {"minAvgScore": 80},
    "numbers": {"maxMismatch": 0},
    "traceability": {"maxUntraceable": 0, "maxKeyConflicts": 0},
    "citations": {
        "maxEmptyBrackets": 0,
        "maxUncited": 0,
        "maxOutOfRange": 0,
        "minDensityPer1000": 1.5,
        "submissionDate": "",
    },
    "knowledgeSource": {
        "minGrade": "A",
        "allowedGrades": ["A", "B"],
        "requireCrossCheckForGradeB": True,
        "gradesFile": "values/source_grades.json",
        "requireSourceForTypes": ["model", "formula", "parameter", "statistic", "data-caliber"],
        "keyFile": "",
        "submissionDate": "",
    },
    "consistency": {
        "absoluteMaxPercent": 95,
        "arithmeticTolerancePct": 0.5,
        "quoteNumberThreshold": 3,
        "tableStampMinNumbers": 12,
    },
}


def scripts_dir() -> Path:
    """返回随包 ``scripts/`` 目录（review_loop/ 的上一级）。"""
    return Path(__file__).resolve().parents[1]


def skill_root() -> Path:
    """返回技能/插件根目录（``scripts/`` 的上一级，内含 values/）。"""
    return scripts_dir().parent


def setup_stdio() -> None:
    """把标准输出/错误强制为 UTF-8，失败时静默（管道/重定向/旧版本 Python）。"""
    for name in ("stdout", "stderr"):
        stream = getattr(sys, name, None)
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):  # 不支持或流已关闭
            pass


def read_text(path: Path | str) -> str:
    """按 UTF-8（兼容 BOM）→ GB18030 → GBK → 本地编码 → mbcs 的顺序读取文本文件（论文/账本可能非 UTF-8）。

    行尾统一归一化为 ``\\n``：Windows 开发机 ``core.autocrlf=true`` 时磁盘上是
    CRLF，而各判据混用 ``$`` 锚点、``splitlines()`` 与逐行正则，尾部的 ``\\r``
    会让"行尾"匹配多一个空位，也让同一份文件在 Linux/Windows 上的哈希与逐字节
    比较分叉。归一化只在读入口做一次，调用方不必各自处理。
    """
    data = Path(path).read_bytes()
    text = decode_bytes(data)
    return text.replace("\r\n", "\n").replace("\r", "\n")


def decode_bytes(data: bytes, encodings: Iterable[str] | None = None) -> str:
    """把子进程/文件字节解码为文本。

    UTF-8 优先：本包脚本自身已 ``reconfigure("utf-8")``，先试 UTF-8 才不会把
    UTF-8 字节按 GBK 解成乱码。首选用 ``utf-8-sig``：不带 BOM 时与 ``utf-8``
    完全等价，带 BOM 时顺带去掉开头的 U+FEFF（PowerShell ``>`` 重定向、部分编辑器
    另存的 JSON/CSV 常带 BOM，不去掉会让 ``json.loads`` 直接报错、CSV 表头错位）。
    UTF-8 严格解码失败后，先试 GB18030（兼容 GBK），再试本地编码与 mbcs，
    最后用 UTF-8 replace 兜底（保证永不抛异常）。

    GB 系编码必须排在 ``locale`` 之前：英文 Windows 上 ``getpreferredencoding()``
    返回 cp1252，而单字节代码页几乎能"成功"解码任意字节，会把 GBK 中文静默解成
    ``ÖÐÎÄÍ¨¹ý`` 这类乱码，且不抛异常。
    """
    if not data:
        return ""
    candidates: list[str] = []
    if encodings:
        candidates.extend(encodings)
    candidates.extend(["utf-8-sig", "gb18030", "gbk", locale.getpreferredencoding(False) or "", "mbcs"])
    tried: set[str] = set()
    for encoding in candidates:
        if not encoding:
            continue
        key = encoding.lower()
        if key in tried:
            continue
        tried.add(key)
        try:
            return data.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
    return data.decode("utf-8", errors="replace")


def decode_output(stdout: bytes, stderr: bytes) -> tuple[str, str]:
    """分别解码子进程 stdout/stderr。"""
    return decode_bytes(stdout), decode_bytes(stderr)


def threshold_candidates(explicit: Path | str | None = None) -> list[Path]:
    """阈值文件候选路径（按优先级），去重后返回。"""
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit))
    env_value = os.environ.get("ULTRAMATH_THRESHOLDS")
    if env_value:
        candidates.append(Path(env_value))
    root = skill_root()
    candidates.append(root / "values" / "thresholds.json")
    # 兼容内部工作区把 values/ 放在仓库根上一级的布局
    candidates.append(root.parent / "values" / "thresholds.json")
    seen: set[str] = set()
    unique: list[Path] = []
    for candidate in candidates:
        key = str(candidate.resolve()) if candidate.exists() else str(candidate)
        if key in seen:
            continue
        seen.add(key)
        unique.append(candidate)
    return unique


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """递归合并字典，override 优先（不修改入参）。"""
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def load_thresholds(explicit: Path | str | None = None) -> dict[str, Any]:
    """加载阈值并深合并到内置默认；找不到或解析失败时返回内置默认。

    回退必须让人看见：阈值文件存在却读不出/解析不了，或用户显式指定的路径
    （``--thresholds`` / ``$ULTRAMATH_THRESHOLDS``）不存在时，记入 ``threshold_warnings()``
    并写 **stderr**，然后继续找下一个候选；之后的 ``print_json`` 输出会带上
    ``threshold_warnings``。否则"把 awardScore 调严了却多打一个逗号"会悄悄按默认阈值放行。
    """
    configured = _configured_threshold_paths(explicit)
    for candidate in threshold_candidates(explicit):
        try:
            if not candidate.is_file():
                # 约定位置没有文件属正常；显式指定的路径不存在是配置错误，必须报出来
                if str(candidate) in configured:
                    _warn_threshold_file(candidate, "文件不存在")
                continue
            data = json.loads(read_text(candidate))
        except (OSError, ValueError) as exc:
            _warn_threshold_file(candidate, f"读取或解析失败: {str(exc)[:160]}")
            continue
        if isinstance(data, dict):
            return _deep_merge(BUILTIN_THRESHOLDS, data)
        _warn_threshold_file(candidate, "顶层不是 JSON 对象")
    return json.loads(json.dumps(BUILTIN_THRESHOLDS))


# 同一进程里 load_thresholds 会被反复调用：同一个文件只报警一次，避免刷屏
_warned_threshold_files: set[str] = set()
# 本进程内记下的阈值文件报警（去重后的原文），由 print_json 带进机器可读输出
_threshold_warnings: list[str] = []


def threshold_warnings() -> list[str]:
    """返回本进程内记录的阈值文件报警（副本）；空列表 = 所有阈值文件都正常生效。"""
    return list(_threshold_warnings)


def _configured_threshold_paths(explicit: Path | str | None) -> set[str]:
    """用户显式指定的阈值路径（``explicit`` 参数与 ``$ULTRAMATH_THRESHOLDS``），与约定位置区分开。"""
    paths = {str(Path(explicit))} if explicit else set()
    env_value = os.environ.get("ULTRAMATH_THRESHOLDS")
    if env_value:
        paths.add(str(Path(env_value)))
    return paths


def _warn_threshold_file(path: Path | str, reason: str) -> None:
    """阈值文件配置了却用不上：写 stderr，并留给 print_json 带进 stdout JSON。"""
    key = str(path)
    if key in _warned_threshold_files:
        return
    _warned_threshold_files.add(key)
    message = f"阈值文件用不上，改用后续候选或内置默认: {path}（{reason}）"
    _threshold_warnings.append(message)
    print(f"[WARN] {message}", file=sys.stderr)


def threshold_source(explicit: Path | str | None = None) -> str:
    """返回实际生效的阈值文件路径（找不到可解析的文件则为 ``内置默认``），用于结果溯源。

    与 ``load_thresholds`` 同口径：存在但解析失败的文件不算"生效来源"。
    """
    for candidate in threshold_candidates(explicit):
        if not candidate.is_file():
            continue
        try:
            data = json.loads(read_text(candidate))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            return str(candidate)
    return "内置默认"


def get_threshold(
    thresholds: dict[str, Any] | None,
    section: str,
    key: str,
    default: Any = None,
) -> Any:
    """读取 ``thresholds[section][key]``，缺失时回退 default/内置默认。"""
    source = thresholds if isinstance(thresholds, dict) else load_thresholds()
    value = source.get(section, {}).get(key) if isinstance(source.get(section), dict) else None
    if value is not None:
        return value
    builtin = BUILTIN_THRESHOLDS.get(section, {}).get(key)
    return builtin if builtin is not None else default


def print_json(payload: Any) -> None:
    """以 UTF-8 JSON 输出（ensure_ascii=False，中文可读）。

    本进程加载阈值时若有文件用不上（见 ``load_thresholds``），在对象型 payload 里附上
    ``threshold_warnings``：stderr 只有终端看得到，下游（runner / 评审闭环 / 基准）
    往往只解析 stdout——否则"你把 awardScore 调到 90、文件却坏了"这种误配，
    会以默认阈值判出的 verdict 悄悄传下去。
    """
    if isinstance(payload, dict) and _threshold_warnings and "threshold_warnings" not in payload:
        payload = {**payload, "threshold_warnings": list(_threshold_warnings)}
    print(json.dumps(payload, ensure_ascii=False, indent=2))


# ─── LaTeX 源文件收集（论文侧各检查共用，保证口径一致） ───────────────
# 只收集"真正参与编译"的 .tex：从 论文.tex 出发沿 \input/\include 递归。
# 目录里躺着的旧稿/备份稿不参与编译，不应参与任何论文侧检查。
_TEX_COMMENT_RE = re.compile(r"(?<!\\)%.*$", re.M)
_TEX_INPUT_RE = re.compile(r"\\(?:input|include)\s*\{([^{}]+)\}")
_CODE_BLOCK_RE = re.compile(r"\\begin\{(lstlisting|minted|verbatim\*?)\}.*?\\end\{\1\}", re.S)
# 代码/图表/交叉引用类命令：参数里的数字（文件名版本号、label 编号）不是"论文数字"
_NON_CONTENT_COMMAND_RE = re.compile(
    r"\\(?:label|ref|cref|Cref|eqref|autoref|pageref|cite\w*|includegraphics|input|include|"
    r"lstinputlisting|url|href|usepackage|graphicspath|bibliography|bibliographystyle|"
    r"setCJKmainfont|setmainfont|setsansfont|setmonofont)\*?"
    r"(?:\[[^\]]*\])?(?:\{[^{}]*\})"
)


def strip_tex_comments(text: str) -> str:
    """去掉 LaTeX 注释（保留 ``\\%`` 转义，保留行号），避免注释里的字面量被判违规。"""
    return _TEX_COMMENT_RE.sub("", text)


def strip_tex_code_blocks(text: str) -> str:
    """把 lstlisting/minted/verbatim 代码块整体抹成等量空行（保留行号）。"""
    return _CODE_BLOCK_RE.sub(lambda match: "\n" * match.group(0).count("\n"), text)


def strip_tex_non_content(text: str) -> str:
    """去掉代码块与"非正文数字"来源（label/ref/cite/文件名等命令的参数），保留行号。"""
    stripped = _NON_CONTENT_COMMAND_RE.sub("", strip_tex_code_blocks(text))
    return stripped + "\n" * (text.count("\n") - stripped.count("\n"))


def collect_tex_files(paper_dir: Path) -> list[Path]:
    """从 ``论文.tex`` 出发，按 ``\\input``/``\\include`` 递归收集实际参与编译的 .tex。

    任何论文侧检查（format/placeholder/numbers/consistency）都应基于同一份文件集，
    否则会出现"数字门只看被 \\input 的章节、consistency 却把目录里的旧稿也算进去"的口径不一致。
    """
    main = (paper_dir / "论文.tex").resolve()
    seen: set[Path] = set()
    order: list[Path] = []

    def visit(path: Path) -> None:
        try:
            resolved = path.resolve()
        except OSError:
            return
        if resolved in seen or not resolved.is_file():
            return
        seen.add(resolved)
        order.append(resolved)
        for raw in _TEX_INPUT_RE.findall(strip_tex_comments(read_text(resolved))):
            name = raw.strip()
            # 注意不能用 Path.with_suffix：中文文件名里的点会被当成扩展名分隔符
            # （"5.1.问题1建模" 的 suffix 是 ".问题1建模"），只能按字符串补后缀。
            target = resolved.parent / (name if name.lower().endswith(".tex") else name + ".tex")
            visit(target)

    visit(main)
    return order
