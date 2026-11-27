"""确定性验证门 — 编译/代码可跑/格式/占位/图表/AI味/数字一致/知识来源 → 机器可读 JSON。

评审循环的"证据基线":BLOCK/MAJOR finding 的证据命令、每轮修复后的强制复验,
都以本门为准。只读现有产物,不修改任何文件。

v0.7.0 修复要点:
- 检查脚本路径由 ``Path(__file__)`` 推导到随包 ``scripts/``（不再拼用户项目
  的 ``--root/scripts``，那永远找不到；``--scripts-dir`` 可覆盖）；
- 子进程以 bytes 捕获后按 UTF-8/GB18030/GBK/本地编码解码（Windows 控制台是 cp936）；
- 所有 check 默认参与阻断，``--soft`` 列表可降级为 WARN；
- **必备产物缺失（该跑的检查项因产物不存在而 N/A）记为 missing 并阻断**：
  ``format``/``placeholder``/``ai_taste``/``numbers``/``consistency`` 要 ``论文/论文.tex``，
  ``code`` 要 ``求解/``，``figures`` 要 ``求解/`` 下的 PNG。只有 ``compile`` 允许 N/A
  （无 TeX 环境是合法事实），其余项要用 ``--allow-missing format,numbers`` 显式豁免；
  ``code`` 是建模产物，不允许用 ``--allow-missing`` 豁免（否则只留论文就能洗成全过）；
  否则「整个 论文/ 目录不存在」会被判成"全过"，那是门禁最危险的一种假绿；
- 但"该有结果却没有"（检查脚本缺失/崩溃/输出不可解析）记为 ERROR，必须算失败；
  SKIP（产物在、缺依赖或规则不适用而没验证成）计入 unverified，不算通过。
- 论文侧各检查共用 ``common.collect_tex_files`` 的同一份文件集与同一套剥注释规则：
  只看从 ``论文.tex`` 沿 ``\\input`` 真正参与编译的章节，目录里的旧稿/备份稿不算论文。
- 题号/工作区含 2026C 时追加 ``domain_2026c`` 领域门：Q1 分类/混淆/重要性、Q2
  保真度/阈值/三类对比、Q3 配对/响应模型、Q4 有效性指数/半径/期望个体数、39 项
  清单任一缺失都不能 ``all_pass``。
- 1.3.0 追加 ``knowledge_source``：关键模型/公式/参数/统计量/数据口径必须有来源
  或显式 ``generic-self-derived`` + 真实推导锚点；外部来源只认 ``verify_sources.py``
  的签名缓存，无缓存 SKIP，黑名单/B 级无交叉印证/字段不全/签名无效 FAIL。

退出码: 0 全部通过 / 1 存在阻断失败或必备产物缺失 / 2 输入或环境错误 /
3 有检查项未能验证（缺依赖、规则不适用、SUSPECT；必须人工复核，不得并入 0）。
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import stat
import os
import re
import shutil
import subprocess
import tempfile
import time
from collections import Counter
import sys
from pathlib import Path
from typing import Any

# 直接运行本脚本时,scripts/ 不在 sys.path,先引导以便导入 review_loop 包
_SCRIPTS_DIR = Path(__file__).resolve().parent.parent
for _candidate in (_SCRIPTS_DIR.parent, _SCRIPTS_DIR):
    if str(_candidate) not in sys.path:
        sys.path.insert(0, str(_candidate))

from review_loop.common import (  # noqa: E402
    EXIT_FAIL,
    EXIT_INPUT,
    EXIT_OK,
    EXIT_SKIP,
    collect_tex_files,
    decode_output,
    get_threshold,
    load_thresholds,
    print_json,
    read_text,
    setup_stdio,
    strip_tex_code_blocks,
    strip_tex_comments,
    strip_tex_non_content,
    threshold_source,
)
from review_loop.consistency import check_consistency  # noqa: E402
from review_loop.citations import check_citations  # noqa: E402
from review_loop.check_2026c import check_2026c  # noqa: E402
from review_loop.knowledge_source import check_knowledge_source  # noqa: E402
from review_loop.number_trace import check_traceability  # noqa: E402

setup_stdio()

# 交由子脚本解析的检查器（随包于 scripts/）
_CHECKER_SCRIPTS = ("check_figures.py", "check_ai_taste.py", "check_latex_log.py")

# N/A 与 SKIP 都不算失败（skipped 单独计数）
_SKIPPED_STATUSES = {"N/A", "SKIP"}
# 阻断失败状态
_FAILED_STATUSES = {"FAIL", "ERROR"}

# 默认允许"因环境缺失而 N/A"的检查项：无 TeX 环境编译不出 PDF 是合法事实，
# 论文侧缺产物由 gate_paper 的 compile_artifact 兜（论文.pdf 缺失即 FAIL）。
# 其它项（format/ai_taste/numbers/code/figures）缺产物一律记 missing 阻断。
_DEFAULT_ALLOWED_MISSING = frozenset({"compile"})


_CHECK_IDS = (
    "compile",
    "code",
    "format",
    "placeholder",
    "figures",
    "ai_taste",
    "numbers",
    "traceability",
    "knowledge_source",
    "citations",
    "consistency",
)

# --allow-missing 只允许豁免“论文侧可选检查”；code 是建模竞赛的必备产物，
# 不允许用 --allow-missing code 把整个 求解/ 目录豁免掉。
# 1.3.3 起只允许环境类 compile/figures；paper 是特殊闸，必须与 --allow-no-paper
# 同时使用才生效，不能靠 --allow-missing paper 单独把“没论文”洗成通过。
_ALLOW_MISSING_WHITELIST = frozenset({"compile", "figures", "paper"})
_PAPER_SIDE_CHECKS = frozenset(
    {"format", "placeholder", "ai_taste", "numbers", "traceability", "knowledge_source", "citations", "consistency"}
)
_PAPER_MIN_PASS = 4

# 模板自带的示例正文与占位标记。只匹配"渲染出来"的文字——注释已被
# strip_tex_comments 剥掉，所以模板里保留的讲解注释不会误报。
# 为什么要单独一门：模板为了让"打开即能编译"自带了示例正文，示例里的
# 12.3%/82.1% 之类数字会让 format 的"摘要含数值"判定直接通过，论文看着
# 有数据、其实是编的。这类残留必须在交付前被拦下。
_PLACEHOLDER_MARKERS: tuple[tuple[str, str], ...] = (
    ("论文标题", "标题仍是模板占位"),
    ("关键词1", "关键词仍是模板占位"),
    ("示例数值", "正文仍标注示例数值"),
    ("替换为实际结果", "正文仍保留替换提示"),
    ("……", "正文仍留省略号占位"),
    ("资源受限条件下的生产调度是运筹学中的重要课题", "摘要仍是模板示例段"),
    ("制造业普遍采用多品种、小批量的生产方式", "问题重述仍是模板示例段"),
    ("本文建立的线性规划模型在结构清晰性与可求解性方面", "模型评价仍是模板示例段"),
    ("本文模型可推广至【", "推广场景仍是占位"),
    ("【描述该问题要求做什么】", "问题提出仍是占位"),
    ("占位图", "图片仍是占位空框"),
    ("示例占位", "图片仍是占位空框"),
    ("替换为实际图片", "图片仍是占位空框"),
    ("张某某", "参考文献作者仍是模板占位"),
    ("李某某", "参考文献作者仍是模板占位"),
    ("王某某", "参考文献作者仍是模板占位"),
    ("TODO", "仍有 TODO 待办"),
    ("TBD", "仍有 TBD 待定"),
    ("FIXME", "仍有 FIXME 待修"),
    ("结论待补", "结论仍待补"),
    ("待补充", "正文仍有待补充占位"),
    ("待补齐", "正文仍有待补齐占位"),
    ("待补", "正文仍有待补占位"),
    ("待完善", "正文仍有待完善占位"),
    ("待定稿", "正文仍待定稿"),
    ("后续补充", "正文仍标注后续补充"),
    ("请补充", "正文仍有请补充占位"),
    ("此处补充", "正文仍有此处补充占位"),
    ("placeholder", "仍有 placeholder 占位文本"),
    ("???", "仍有 ??? 占位"),
    ("【】", "仍有空方括号占位"),
    ("Lorem ipsum", "仍有 Lorem ipsum 占位文本"),
)

# 流程图占位：模板画的是「步骤1…步骤9」九宫格。单看一个"步骤1"可能是正文里
# 的正常表述，同时出现 3 个以上才算没改图。
_STEP_RE = re.compile(r"步骤\s*([1-9])")
# 零宽/软连字符可把 TODO、TBD 拆成看不见的字符；占位门先移除再比对。
_INVISIBLE_RE = re.compile(r"[\u200b-\u200d\u2060\ufeff\u00ad]")



def default_scripts_dir() -> Path:
    """随包检查脚本目录：``scripts/``（本文件位于 ``scripts/review_loop/``）。"""
    return Path(__file__).resolve().parent.parent


_WORKSPACE_MARKERS = ("求解", "论文")


def _is_workspace(path: Path) -> bool:
    """目录存在且含 ``求解/`` 或 ``论文/`` 之一。"""
    return path.is_dir() and any((path / marker).is_dir() for marker in _WORKSPACE_MARKERS)


def resolve_workspace(root: Path, problem: str) -> Path:
    """定位赛题工作区。

    两种布局都接受,与实际写作习惯一致:

    * ``root/<problem>/求解/`` —— 一个根目录下放多道题(基准夹具、历年合集);
    * ``root/求解/`` —— 直接在某道题的项目目录里跑(SKILL.md 的
      ``PROJECT_ROOT/求解/``),此时 ``problem`` 只用于报告标注。

    判定顺序:带工作区标记(``求解/`` 或 ``论文/``)的目录优先。旧版只看
    ``root/<problem>`` 这个同名目录存不存在——``PROJECT_ROOT/2026A/`` 里只放了赛题
    PDF、产物写在 ``PROJECT_ROOT/求解/`` 时会钻进 ``2026A/``,全部检查项报"缺产物"。
    两处都没有标记时,题号目录若存在仍返回它,让后续检查逐项报"缺产物",
    而不是报"工作区不存在"(刚建好的空题号目录正是这种情况)。
    """
    root = root.resolve()
    direct = (root / problem).resolve()
    if _is_workspace(direct):
        return direct  # 两层都是工作区时取更具体的题号目录
    if _is_workspace(root):
        return root
    if direct.is_dir():
        return direct
    raise ValueError(
        f"工作区不存在: {direct};"
        f" 也没有把 {root} 当作项目目录(缺 {'/'.join(_WORKSPACE_MARKERS)} 子目录)"
    )


def _dir_has_files(directory: Path) -> bool:
    """目录存在且含非隐藏、非空文件（0 字节占位文件不算产物）。"""
    if not directory.is_dir():
        return False
    try:
        return any(
            path.is_file()
            and not path.name.startswith(".")
            and path.stat().st_size > 0
            for path in directory.iterdir()
        )
    except OSError:
        return False


def _tail(text: str, limit: int = 4) -> str:
    """截取输出末尾 N 个非空行,避免长日志撑爆结果。"""
    lines = [line.strip() for line in text.strip().splitlines() if line.strip()]
    return " | ".join(lines[-limit:])


def _run_checker(
    scripts_dir: Path,
    script_name: str,
    args: list[str],
    timeout: int = 300,
) -> dict[str, Any]:
    """执行随包检查脚本并解析其 JSON 输出。

    返回 ``{"state": ok|missing|timeout|error|unparsable, ...}``:
    - ``ok``: 进程正常退出（0 或 1），payload 为解析后的 JSON；
    - ``missing``: 脚本不存在（该有结果却没有 → 上层记 ERROR）；
    - ``timeout``/``error``: 无法完成；
    - ``unparsable``: 输出不是 JSON。
    """
    script_path = scripts_dir / script_name
    if not script_path.is_file():
        return {"state": "missing", "reason": f"检查脚本缺失: {script_path}"}
    command = [sys.executable, str(script_path), *args]
    env = _child_env()
    try:
        proc = subprocess_run(command, timeout=timeout, env=env)
    except TimeoutError:
        return {"state": "timeout", "reason": f"{script_name} 超时({timeout}s)"}
    except OSError as error:
        return {"state": "error", "reason": f"无法执行 {script_name}: {error}"}
    stdout, stderr = decode_output(proc.stdout, proc.stderr)
    payload = _parse_json_output(stdout)
    if payload is None:
        return {
            "state": "unparsable",
            "reason": f"{script_name} 输出不可解析: {_tail(stdout + stderr) or '空输出'}",
            "exit_code": proc.returncode,
        }
    return {
        "state": "ok",
        "exit_code": proc.returncode,
        "payload": payload,
        "output": stdout,
        "stderr": stderr,
    }


def _child_env() -> dict[str, str]:
    """子进程环境:强制 UTF-8 输出（子脚本自身也会 reconfigure,双保险）。"""
    import os

    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    return env


def subprocess_run(command: list[str], timeout: int, env: dict[str, str]):
    """以 bytes 捕获子进程输出（不用 text=True,避免编码假设）。

    独立成函数便于测试替换；超时抛内置 ``TimeoutError``。
    """
    import subprocess

    try:
        return subprocess.run(
            command,
            capture_output=True,
            timeout=timeout,
            env=env,
            check=False,
        )
    except subprocess.TimeoutExpired as error:
        raise TimeoutError(str(error)) from error


def _parse_json_output(text: str) -> dict[str, Any] | None:
    """从输出中解析 JSON 对象（容忍前后的无关行）。"""
    stripped = text.strip()
    if not stripped:
        return None
    candidates = [stripped]
    start, end = stripped.find("{"), stripped.rfind("}")
    if start >= 0 and end > start:
        candidates.append(stripped[start : end + 1])
    for candidate in candidates:
        try:
            payload = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(payload, dict):
            return payload
    return None


def _compile_log_payload(log_path: Path, scripts_dir: Path, thresholds: dict[str, Any] | None) -> dict[str, Any]:
    max_errors = int(get_threshold(thresholds, "compile", "maxErrorLines", 0))
    result = _run_checker(scripts_dir, "check_latex_log.py", [str(log_path), "--json"])
    if result["state"] != "ok":
        return {"id": "compile", "status": "ERROR", "detail": result["reason"]}
    payload = result["payload"]
    errors = payload.get("errors")
    if not isinstance(errors, int):
        return {"id": "compile", "status": "ERROR", "detail": "check_latex_log 未返回 errors 计数"}
    undefined = payload.get("undefined_references")
    undefined_citations = payload.get("undefined_citations")
    missing = payload.get("missing_characters")
    undefined = undefined if isinstance(undefined, int) else -1
    undefined_citations = undefined_citations if isinstance(undefined_citations, int) else -1
    missing = missing if isinstance(missing, int) else -1
    status = (
        "PASS"
        if payload.get("passed") is not False
        and errors <= max_errors
        and undefined == 0
        and undefined_citations == 0
        else "FAIL"
    )
    detail = (
        f"错误行数={errors}(上限 {max_errors});"
        f"未定义引用={payload.get('undefined_references', '?')};"
        f"未定义citation={payload.get('undefined_citations', '?')};"
        f"Missing character={payload.get('missing_characters', '?')}"
    )
    # check_latex_log 的“日志真实性”结论必须进入 compile，而不是只看 errors/undefined。
    failure_reasons = payload.get("failure_reasons")
    if payload.get("passed") is False and isinstance(failure_reasons, list) and failure_reasons:
        detail = "；日志核验: " + "; ".join(str(item) for item in failure_reasons[:2]) + "；" + detail
    if undefined != 0:
        detail += "；未定义引用必须为 0"
    if undefined_citations != 0:
        detail += "；未定义 citation 必须为 0"
    if missing != 0:
        detail += "；缺字仅提示，不判编译失败"
    return {"id": "compile", "status": status, "detail": detail}


_TEX_ENV_ERROR_RE = re.compile(
    r"^! LaTeX Error: File [`'][^`']+[`'] not found|"
    r"^! Font \\[^ ]+ not loadable|"
    r"^! Emergency stop",
    re.MULTILINE,
)

_COMPILE_CACHE_SKIP_SUFFIXES = {
    ".log", ".aux", ".out", ".toc", ".lof", ".lot", ".fls", ".fdb_latexmk",
    ".synctex.gz", ".xdv", ".pdf", ".bbl", ".blg", ".nav", ".snm", ".vrb",
}
_COMPILE_CACHE_TEXT_SUFFIXES = {
    ".tex", ".cls", ".sty", ".bib", ".bst", ".def", ".cfg", ".clo", ".fd",
}


def _compile_cache_root() -> Path | None:
    """编译缓存目录；``ULTRAMATH_COMPILE_CACHE=0`` 可关闭。"""
    raw = os.environ.get("ULTRAMATH_COMPILE_CACHE", "").strip()
    if raw in {"0", "off", "none", "false"}:
        return None
    if raw:
        base = Path(raw).expanduser()
    else:
        cache_home = os.environ.get("XDG_CACHE_HOME", "").strip()
        base = Path(cache_home).expanduser() / "ultramath" / "compile" if cache_home else Path.home() / ".cache" / "ultramath" / "compile"
    try:
        base.mkdir(parents=True, exist_ok=True)
    except OSError:
        return None
    return base


def _digest_file(path: Path, *, content: bool = True) -> str:
    hasher = hashlib.sha256()
    try:
        if content and path.suffix.lower() in _COMPILE_CACHE_TEXT_SUFFIXES:
            hasher.update(path.read_bytes())
        else:
            stat = path.stat()
            hasher.update(f"{stat.st_size}:{stat.st_mtime_ns}".encode("ascii"))
    except OSError as error:
        hasher.update(f"error:{error}".encode("utf-8"))
    return hasher.hexdigest()


def _compile_cache_key(paper_dir: Path, scripts_dir: Path, max_errors: int, runs: int = 2) -> str | None:
    """源文件闭包 + 模板 + 引擎 + 解析器 + 阈值的 SHA-256。"""
    xelatex = shutil.which("xelatex")
    if not xelatex:
        return None
    hasher = hashlib.sha256()
    hasher.update(f"xelatex={Path(xelatex).resolve()}\n".encode("utf-8"))
    try:
        stat = Path(xelatex).stat()
        hasher.update(f"engine:{stat.st_size}:{stat.st_mtime_ns}\n".encode("ascii"))
    except OSError:
        pass
    hasher.update(f"texinputs={os.environ.get('TEXINPUTS', '')}\n".encode("utf-8"))
    hasher.update(f"maxErrors={max_errors}\n".encode("ascii"))
    hasher.update(f"runs={runs}\n".encode("ascii"))
    parser = scripts_dir / "check_latex_log.py"
    if parser.is_file():
        hasher.update(b"parser:" + _digest_file(parser).encode("ascii") + b"\n")
    template_dir = scripts_dir.parent / "templates" / "论文"
    if template_dir.is_dir():
        for path in sorted(template_dir.rglob("*")):
            if path.is_file():
                hasher.update(
                    f"template:{path.relative_to(template_dir).as_posix()}:{_digest_file(path)}\n".encode("utf-8")
                )
    for path in sorted(paper_dir.rglob("*")):
        if not path.is_file() or path.suffix.lower() in _COMPILE_CACHE_SKIP_SUFFIXES:
            continue
        if any(part.startswith(".ultramath") for part in path.parts):
            continue
        relative = path.relative_to(paper_dir).as_posix()
        hasher.update(f"source:{relative}:{_digest_file(path)}\n".encode("utf-8"))
    return hasher.hexdigest()


def _read_compile_cache(key: str) -> Path | None:
    root = _compile_cache_root()
    if root is None:
        return None
    log_path = root / key / "论文.log"
    meta_path = root / key / "meta.json"
    if not log_path.is_file() or not meta_path.is_file():
        return None
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if meta.get("key") != key or int(meta.get("bytes", -1)) != log_path.stat().st_size:
            return None
    except (OSError, ValueError):
        return None
    return log_path


def _cache_dir(key: str) -> Path | None:
    root = _compile_cache_root()
    if root is None:
        return None
    path = root / key
    path.mkdir(parents=True, exist_ok=True)
    return path


def _cached_pdf(key: str) -> Path | None:
    directory = _cache_dir(key)
    if directory is None:
        return None
    path = directory / "论文.pdf"
    return path if path.is_file() and path.stat().st_size > 0 else None


def _write_compile_cache(key: str, log_path: Path, pdf_path: Path | None = None) -> None:
    root = _compile_cache_root()
    if root is None:
        return
    target = root / key
    try:
        target.mkdir(parents=True, exist_ok=True)
        data = log_path.read_bytes()
        # 并发 self-test / 多进程评审会同时写同一个 key：先写临时文件再原子替换，
        # 避免 meta.json 指向只写了一半的日志。
        log_tmp = target / f".论文-{os.getpid()}-{time.time_ns()}.tmp"
        meta_tmp = target / f".meta-{os.getpid()}-{time.time_ns()}.tmp"
        log_tmp.write_bytes(data)
        meta_tmp.write_text(
            json.dumps({"key": key, "bytes": len(data)}, ensure_ascii=False), encoding="utf-8"
        )
        os.replace(log_tmp, target / "论文.log")
        os.replace(meta_tmp, target / "meta.json")
    except OSError:
        pass


def _plain_tex_text(text: str) -> str:
    """提取标题/摘要里的可读文字，供 PDF 命中检查。"""
    text = re.sub(r"\\[a-zA-Z@]+\*?(?:\[[^]]*\])?(?:\{[^{}]*\})?", "", text)
    text = text.replace("{", "").replace("}", "")
    return re.sub(r"\\s+", " ", text).strip()


def _paper_head_text(paper_dir: Path) -> tuple[str, str]:
    tex = paper_dir / "论文.tex"
    if not tex.is_file():
        return "", ""
    text = strip_tex_comments(read_text(tex))
    title = re.search(r"\\title\s*\{([^{}]+)\}", text)
    abstract = re.search(r"\\begin\{abstract\}(.*?)\\end\{abstract\}", text, re.S)
    if abstract is None:
        abstract = re.search(r"\\(?:sub)*section\*?\s*\{\s*摘要\s*\}(.*?)(?=\\(?:sub)*section|\\begin\{keywords\}|\\end\{document\})", text, re.S)
    return (
        _plain_tex_text(title.group(1)) if title else "",
        _plain_tex_text(abstract.group(1)) if abstract else "",
    )


def _pdf_probe(path: Path) -> dict[str, Any]:
    """PyMuPDF 取页数/文字；缺依赖时返回 error，不静默通过。"""
    if not path.is_file():
        return {"exists": False, "pages": 0, "text": "", "error": "文件不存在"}
    try:
        import pymupdf as fitz  # type: ignore
    except ImportError:
        return {"exists": True, "pages": 0, "text": "", "error": "缺 PyMuPDF，无法读取 PDF 内容"}
    try:
        doc = fitz.open(path)
        pages = int(doc.page_count)
        text = "\n".join(page.get_text() for page in doc)
        doc.close()
    except Exception as error:  # noqa: BLE001 - 第三方 PDF 解析错误统一转成 FAIL 证据
        return {"exists": True, "pages": 0, "text": "", "error": f"PDF 不可解析: {error}"}
    return {"exists": True, "pages": pages, "text": text, "error": ""}


def _compact_text(text: str) -> str:
    return re.sub(r"\s+", "", _plain_tex_text(text)).lower()


def _pdf_artifact_issues(paper_dir: Path, reference_pdf: Path | None = None) -> tuple[list[str], dict[str, Any]]:
    """P0-02：提交 PDF 必须非空、可提取文字、含标题/摘要前 20 字，且与临时重编 PDF 同页数。"""
    pdf_path = paper_dir / "论文.pdf"
    issues: list[str] = []
    info: dict[str, Any] = {}
    probe = _pdf_probe(pdf_path)
    info["pages"] = probe.get("pages")
    info["text_chars"] = len(probe.get("text") or "")
    if probe.get("error"):
        issues.append(str(probe["error"]))
        return issues, info
    if int(probe.get("pages") or 0) < 1:
        issues.append("PDF 页数必须 ≥1")
    if len(re.sub(r"\s+", "", probe.get("text") or "")) < 200:
        issues.append("PDF 可提取文字 <200 字符（空白/图片 PDF）")
    title, abstract = _paper_head_text(paper_dir)
    compact_pdf = _compact_text(probe.get("text") or "")
    for label, source in (("标题", title), ("摘要", abstract)):
        head = _compact_text(source)[:20]
        if head and head not in compact_pdf:
            issues.append(f"PDF 未命中{label}前 20 字")
    if not title and not abstract:
        issues.append("论文无标题/摘要，无法核对 PDF 内容")
    tex_files = collect_tex_files(paper_dir)
    if tex_files:
        newest = max(path.stat().st_mtime for path in tex_files)
        if pdf_path.stat().st_mtime + 1.0 < newest:
            issues.append("论文.pdf 早于 .tex 源文件，未同步更新")
    if reference_pdf is not None:
        ref = _pdf_probe(reference_pdf)
        if ref.get("error"):
            issues.append(f"临时重编 PDF 不可读: {ref['error']}")
        else:
            info["reference_pages"] = ref.get("pages")
            info["reference_text_chars"] = len(ref.get("text") or "")
            if int(ref.get("pages") or 0) != int(probe.get("pages") or 0):
                issues.append(f"PDF 页数 {probe.get('pages')} 与临时重编 {ref.get('pages')} 不一致")
            ref_len = len(re.sub(r"\s+", "", ref.get("text") or ""))
            cur_len = len(re.sub(r"\s+", "", probe.get("text") or ""))
            if ref_len and cur_len and not (0.75 <= cur_len / ref_len <= 1.25):
                issues.append(f"PDF 文字长度 {cur_len} 与临时重编 {ref_len} 差异过大")
    return issues, info


def _rebuild_log(
    paper_dir: Path,
    scripts_dir: Path,
    timeout: int = 120,
    max_errors: int = 0,
    runs: int = 2,
) -> tuple[Path | None, Path | None, str | None, bool]:
    """重编两遍或命中内容哈希缓存；返回 (日志, 环境级错误, 是否缓存命中)。"""
    xelatex = shutil.which("xelatex")
    if not xelatex:
        return None, None, "未找到 xelatex", False
    tex = paper_dir / "论文.tex"
    if not tex.is_file():
        return None, None, "无 论文.tex", False
    key = _compile_cache_key(paper_dir, scripts_dir, max_errors, runs)
    cached_pdf = None
    if key:
        cached = _read_compile_cache(key)
        cached_pdf = _cached_pdf(key)
        if cached is not None and cached_pdf is not None:
            return cached, cached_pdf, None, True
    temp_dir = Path(tempfile.mkdtemp(prefix="ultramath-tex-"))
    started = time.time()
    env = os.environ.copy()
    template_dir = scripts_dir.parent / "templates" / "论文"
    if template_dir.is_dir():
        # 当前目录必须排第一，否则论文.tex 会被模板目录里的同名示例抢走。
        env["TEXINPUTS"] = "." + os.pathsep + str(template_dir) + os.pathsep + env.get("TEXINPUTS", "")
    command = [
        xelatex,
        "-interaction=nonstopmode",
        "-halt-on-error",
        "-output-directory",
        str(temp_dir),
        "./" + tex.name,
    ]
    for _ in range(max(1, runs)):
        try:
            result = subprocess.run(
                command,
                cwd=str(paper_dir),
                env=env,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            return None, None, f"编译超时（>{timeout}s）", False
        except OSError as error:
            return None, None, f"无法执行 xelatex: {error}", False
    missfont = paper_dir / "missfont.log"
    if missfont.is_file() and missfont.stat().st_mtime >= started:
        try:
            missfont.unlink()
        except OSError:
            pass
    log_path = temp_dir / "论文.log"
    pdf_path = temp_dir / "论文.pdf"
    if not log_path.is_file():
        tail = (result.stderr or result.stdout or "").strip().splitlines()[-1:] or [""]
        return None, None, f"未生成日志: {tail[0][:160]}", False
    if not pdf_path.is_file() or pdf_path.stat().st_size == 0:
        return log_path, None, "编译完成但未生成 论文.pdf", False
    try:
        log_text = read_text(log_path)
    except OSError as error:
        return None, None, f"日志不可读: {error}", False
    if _TEX_ENV_ERROR_RE.search(log_text):
        return log_path, pdf_path, "TeX 环境缺模板/宏包/字体，未完成重编", False
    if key:
        _write_compile_cache(key, log_path, pdf_path)
    return log_path, pdf_path, None, False


def check_compile(
    paper_dir: Path,
    scripts_dir: Path,
    thresholds: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """重编论文而不是信旧 log；无 TeX 时校验 log 新鲜度并记 SKIP。"""
    tex_files = collect_tex_files(paper_dir) if paper_dir.is_dir() else []
    log_path = paper_dir / "论文.log"
    if tex_files:
        newest = max(path.stat().st_mtime for path in tex_files)
        max_errors = int(get_threshold(thresholds, "compile", "maxErrorLines", 0))
        rebuilt_log, rebuilt_pdf, env_error, cache_hit = _rebuild_log(
            paper_dir,
            scripts_dir,
            int(get_threshold(thresholds, "compile", "maxSeconds", 120)),
            max_errors,
            int(get_threshold(thresholds, "compile", "runs", 2)),
        )
        if rebuilt_log is not None and env_error is None:
            result = _compile_log_payload(rebuilt_log, scripts_dir, thresholds)
            # 提交物自带的 论文.log 也必须真实：重编只能证明临时目录能编译，
            # 不能证明交付的日志不是一行 "ok" 的假日志。
            submitted_log = paper_dir / "论文.log"
            if submitted_log.is_file():
                submitted = _run_checker(
                    scripts_dir,
                    "check_latex_log.py",
                    [str(submitted_log), "--json", "--expect", str(max_errors)],
                )
                if submitted["state"] == "ok":
                    submitted_payload = submitted["payload"]
                    if submitted_payload.get("passed") is False:
                        reasons = submitted_payload.get("failure_reasons")
                        reason_text = "; ".join(str(item) for item in reasons[:2]) if isinstance(reasons, list) and reasons else "提交日志未通过"
                        result["status"] = "FAIL"
                        result["detail"] = "提交日志: " + reason_text + "；" + result["detail"]
            pdf_issues, pdf_info = _pdf_artifact_issues(paper_dir, reference_pdf=rebuilt_pdf)
            if pdf_issues:
                result["status"] = "FAIL"
                result["detail"] = "PDF 内容/同步: " + "; ".join(pdf_issues) + "；" + result["detail"]
            result["pdf"] = pdf_info
            result["log_path"] = str(rebuilt_log)
            result["detail"] = ("已命中编译缓存；" if cache_hit else "已重编两遍；") + result["detail"]
            if cache_hit:
                result["compile_cache_hit"] = True
            return result
        if env_error and "未找到 xelatex" in env_error:
            if not log_path.is_file():
                return {"id": "compile", "status": "SKIP", "detail": "无 xelatex，且无 论文.log，未编译"}
            if log_path.stat().st_mtime + 1.0 < newest:
                return {
                    "id": "compile",
                    "status": "FAIL",
                    "detail": "论文.log 早于 .tex 源文件（旧日志冒充），且本机无 xelatex，无法重编",
                }
            return {"id": "compile", "status": "SKIP", "detail": "无 xelatex，未重编；旧日志仅作参考"}
        if env_error:
            return {"id": "compile", "status": "SKIP", "detail": env_error}
        return {"id": "compile", "status": "ERROR", "detail": "重编失败且未生成日志"}

    if not log_path.is_file():
        return {"id": "compile", "status": "N/A", "detail": "无 论文.log(未编译)"}
    return _compile_log_payload(log_path, scripts_dir, thresholds)




_MODEL_IMPORTS = frozenset({
    "numpy", "pandas", "scipy", "sklearn", "statsmodels", "pulp", "matplotlib", "seaborn",
})
_MODEL_CALLS = frozenset({
    "fit", "fit_predict", "predict", "predict_proba", "transform", "solve", "minimize", "linprog",
    "curve_fit", "least_squares", "read_csv", "read_excel", "read_json", "loadtxt", "genfromtxt",
    "groupby", "agg", "describe", "corr", "ttest_ind", "chi2_contingency", "ols", "arima",
    "LpProblem", "LpVariable", "linprog", "bootstrap", "cross_val_score",
})
_INPUT_CALLS = frozenset({
    "read_csv", "read_excel", "read_json", "read_table", "loadtxt", "genfromtxt", "imread",
    "load", "loadmat", "read_sql", "json.load", "loads", "open",
})
_OUTPUT_CALLS = frozenset({
    "to_csv", "to_excel", "to_json", "writerow", "writerows", "savefig", "save_figure", "save_fig",
    "to_png", "write_png", "imsave", "write_text", "write_bytes", "json.dump", "save",
})


def _call_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        parent = _call_name(node.value)
        return f"{parent}.{node.attr}" if parent else node.attr
    return ""


def _open_is_read(node: ast.Call) -> bool:
    """open(..., "w") 是写文件；无 mode 或 "r"/"rb" 才是输入读取。

    Path.open("w") 的 mode 是第一个参数（file 已由对象提供），与内置
    open(file, mode) 的位置不同；两种都要认。
    """
    positional_mode = None
    if isinstance(node.func, ast.Attribute) and node.func.attr == "open":
        if node.args and isinstance(node.args[0], ast.Constant):
            positional_mode = str(node.args[0].value)
    elif len(node.args) >= 2 and isinstance(node.args[1], ast.Constant):
        positional_mode = str(node.args[1].value)
    for keyword in node.keywords:
        if keyword.arg == "mode" and isinstance(keyword.value, ast.Constant):
            positional_mode = str(keyword.value.value)
    if positional_mode is None:
        return True
    return positional_mode.lower().startswith("r")


def _is_path_division(node: ast.BinOp) -> bool:
    """Path / "结果" / Path(...) 是路径拼接，不是数值运算。"""
    if not isinstance(node.op, ast.Div):
        return False
    for side in (node.left, node.right):
        if isinstance(side, ast.Constant) and isinstance(side.value, str):
            return True
        if isinstance(side, ast.Call) and _call_name(side.func) in {"Path", "PurePath"}:
            return True
    return False


_ABS_PATH_RE = re.compile(r"^(?:/|[A-Za-z]:[\\/]|~[\\/])")


def _literal_write_call(calls: list[ast.Call]) -> bool:
    """write_csv(...) 的第二参数若全为字面量，是硬编码不是计算。"""
    for call in calls:
        name = _call_name(call.func)
        if name.split(".")[-1] not in {"write_csv", "write_json"}:
            continue
        if len(call.args) < 2:
            continue
        body = call.args[-1]
        if isinstance(body, (ast.List, ast.Tuple)):
            elements = body.elts
            if elements and all(isinstance(item, ast.Constant) for item in elements):
                return True
            if all(
                isinstance(item, (ast.List, ast.Tuple))
                and item.elts
                and all(isinstance(cell, ast.Constant) for cell in item.elts)
                for item in elements
            ):
                return True
    return False


def _script_signals(script: Path) -> dict[str, Any]:
    """AST 证据：脚本是否读入、是否发生运算/建模、是否声明产物输出。"""
    try:
        tree = ast.parse(script.read_bytes(), filename=str(script))
    except (SyntaxError, OSError, ValueError) as error:
        return {"parsed": False, "error": str(error)}
    imports: set[str] = set()
    calls: list[ast.Call] = []
    absolute_paths: list[str] = []
    has_arithmetic = False
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.add(node.module.split(".")[0])
        elif isinstance(node, ast.BinOp):
            if not _is_path_division(node):
                has_arithmetic = True
        elif isinstance(node, ast.AugAssign):
            has_arithmetic = True
        elif isinstance(node, ast.Call):
            calls.append(node)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if _ABS_PATH_RE.match(node.value.strip()) and not node.value.strip().startswith(("http://", "https://")):
                absolute_paths.append(node.value.strip()[:80])
    call_names = {_call_name(call.func) for call in calls}
    # P2-04：可复现性/数据泄漏是“警告”而非硬失败；不替作者猜随机性，
    # 但无种子的随机调用、split 前 fit 必须在 code detail 中可见。
    signal_warnings: list[str] = []
    seed_calls = {
        "random.seed", "numpy.random.seed", "np.random.seed",
        "torch.manual_seed", "torch.cuda.manual_seed", "torch.cuda.manual_seed_all",
        "random.seed", "default_rng", "RandomState",
    }
    has_seed = any(
        name in seed_calls or name.split(".")[-1] in {"seed", "manual_seed", "default_rng", "RandomState"}
        for name in call_names
    )
    for call in calls:
        for keyword in call.keywords:
            if keyword.arg in {"seed", "random_state"} and isinstance(keyword.value, ast.Constant):
                if keyword.value.value is not None:
                    has_seed = True
    random_calls = [
        call for call in calls
        if (
            (_call_name(call.func).startswith(("random.", "np.random.", "numpy.random.", "torch.rand"))
             or _call_name(call.func).split(".")[-1] in {"random", "rand", "randn", "randint", "choice", "shuffle", "sample"})
            and _call_name(call.func) not in seed_calls
        )
    ]
    if random_calls and not has_seed:
        first = random_calls[0]
        signal_warnings.append(
            f"{script.name}:{getattr(first, 'lineno', '?')}: 随机调用无 seed/random_state，复现性不可保证"
        )
    split_lines = [
        getattr(call, "lineno", 0)
        for call in calls
        if _call_name(call.func).split(".")[-1] == "train_test_split"
    ]
    fit_lines = [
        getattr(call, "lineno", 0)
        for call in calls
        if _call_name(call.func).split(".")[-1] in {"fit", "fit_transform"}
    ]
    if split_lines and fit_lines and min(fit_lines) < min(split_lines):
        signal_warnings.append(
            f"{script.name}:{min(fit_lines)}: fit/fit_transform 出现在 train_test_split 之前，疑似数据泄漏"
        )
    has_input = False
    for call in calls:
        name = _call_name(call.func)
        if isinstance(call.func, ast.Attribute) and call.func.attr == "open":
            has_input = has_input or _open_is_read(call)
        elif name in _INPUT_CALLS or name.split(".")[-1] in _INPUT_CALLS:
            has_input = True
    has_model = bool(imports & _MODEL_IMPORTS) or bool(call_names & _MODEL_CALLS)
    has_output = any(name in _OUTPUT_CALLS or name.split(".")[-1] in _OUTPUT_CALLS for name in call_names)
    # P1-08：读入 + 运算 + 输出三件事必须同时成立，任一缺失都不算真实计算脚本。
    substantive = has_arithmetic and has_input and (has_model or has_output)
    hardcoded_output = _literal_write_call(calls)
    return {
        "parsed": True,
        "imports": sorted(imports),
        "calls": sorted(call_names),
        "has_arithmetic": has_arithmetic,
        "has_input": has_input,
        "has_model": has_model,
        "has_output": has_output,
        "absolute_paths": sorted(set(absolute_paths)),
        "hardcoded_output": hardcoded_output,
        "substantive": substantive,
        "warnings": signal_warnings,
    }


def _numeric_equal(left: float, right: float) -> bool:
    return abs(left - right) <= max(1e-9, 1e-6 * max(abs(left), abs(right)))


def _compare_cell(left: str, right: str) -> bool:
    try:
        return _numeric_equal(float(left), float(right))
    except (TypeError, ValueError):
        return left.strip() == right.strip()


def _compare_csv(original: Path, shadow: Path) -> bool:
    import csv

    try:
        with original.open("r", encoding="utf-8-sig", newline="") as handle:
            left = list(csv.reader(handle))
        with shadow.open("r", encoding="utf-8-sig", newline="") as handle:
            right = list(csv.reader(handle))
    except (OSError, UnicodeError, csv.Error):
        return False
    if len(left) != len(right):
        return False
    for left_row, right_row in zip(left, right):
        if len(left_row) != len(right_row):
            return False
        if not all(_compare_cell(a, b) for a, b in zip(left_row, right_row)):
            return False
    return True


def _missing_json_keys(left: Any, right: Any, prefix: str = "") -> list[str]:
    if isinstance(left, dict):
        if not isinstance(right, dict):
            return [prefix or "<root>"]
        missing: list[str] = []
        for key, value in left.items():
            child = f"{prefix}.{key}" if prefix else str(key)
            if key not in right:
                missing.append(child)
            else:
                missing.extend(_missing_json_keys(value, right[key], child))
        return missing
    if isinstance(left, list) and isinstance(right, list):
        missing = []
        for index in range(min(len(left), len(right))):
            missing.extend(_missing_json_keys(left[index], right[index], f"{prefix}[{index}]"))
        return missing
    return []


def _json_key_coverage(workspace: Path, shadow_root: Path, artifacts: list[str]) -> list[str]:
    """原 JSON 的每个键都必须由脚本写出，包括 params 与嵌套键。"""
    issues: list[str] = []
    for rel in artifacts:
        if not rel.lower().endswith(".json"):
            continue
        original = workspace / rel
        shadow = shadow_root / rel
        if not shadow.is_file():
            continue  # 缺文件已由重写检查报
        try:
            left = json.loads(read_text(original))
            right = json.loads(read_text(shadow))
        except (OSError, ValueError):
            issues.append(f"{rel} JSON 不可解析")
            continue
        missing = _missing_json_keys(left, right)
        if missing:
            issues.append(f"{rel} 手填键未由脚本生成: " + ", ".join(missing[:6]))
    return issues


def _compare_json(original: Path, shadow: Path) -> bool:
    """脚本生成的值必须一致；注册表额外手填的参数允许保留。

    原文件里多出来的键（例如运行环境、算法参数）不是脚本产物，不能因此判失败；
    但脚本实际写出的每个键/值都必须和原文件一致，手改数值仍会被抓住。
    """
    try:
        left = json.loads(read_text(original))
        right = json.loads(read_text(shadow))
    except (OSError, ValueError):
        return False

    def equal(a: Any, b: Any) -> bool:
        if isinstance(a, (int, float)) and isinstance(b, (int, float)):
            return _numeric_equal(float(a), float(b))
        if isinstance(a, dict) and isinstance(b, dict):
            return all(key in a and equal(a[key], b[key]) for key in b)
        if isinstance(a, list) and isinstance(b, list):
            return len(a) == len(b) and all(equal(x, y) for x, y in zip(a, b))
        return a == b

    return equal(left, right)


def _snapshot_files(root: Path) -> dict[str, tuple[int, int, str]]:
    """记录文件大小、mtime 与内容哈希；哈希防 mtime 恢复式伪造。"""
    snapshot: dict[str, tuple[int, int, str]] = {}
    for path in root.rglob("*"):
        if path.is_file():
            try:
                stat = path.stat()
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
            except OSError:
                continue
            snapshot[path.relative_to(root).as_posix()] = (stat.st_size, stat.st_mtime_ns, digest)
    return snapshot


def _compare_artifacts(workspace: Path, shadow_root: Path, changed: set[str]) -> list[str]:
    """只比对脚本实际改写的 结果/图片 文件；手工注册表不算脚本产物。"""
    issues: list[str] = []
    original_files = sorted(
        path for path in workspace.rglob("*")
        if path.is_file()
        and ("结果" in path.parts or "图片" in path.parts)
        and path.relative_to(workspace).as_posix() in changed
    )
    for original in original_files:
        rel = original.relative_to(workspace)
        shadow = shadow_root / rel
        if not shadow.is_file():
            issues.append(f"{rel.as_posix()} 未被脚本复现")
            continue
        suffix = original.suffix.lower()
        if suffix == ".csv":
            if not _compare_csv(original, shadow):
                issues.append(f"{rel.as_posix()} 与脚本实际输出不一致")
        elif suffix == ".json":
            if not _compare_json(original, shadow):
                issues.append(f"{rel.as_posix()} 与脚本实际输出不一致")
        elif suffix in {".png", ".jpg", ".jpeg", ".svg", ".pdf"}:
            # 图片只核对存在与扩展名，避免像素/元数据差异造成误杀；内容分叉由 figures 门兜底。
            if shadow.stat().st_size == 0:
                issues.append(f"{rel.as_posix()} 脚本输出为空")
        elif original.stat().st_size != shadow.stat().st_size:
            issues.append(f"{rel.as_posix()} 与脚本实际输出不一致")
    return issues


_OPTIONAL_RUN_DEPS = frozenset({"PIL", "matplotlib", "numpy", "scipy", "pandas", "seaborn"})


def _optional_dependency_error(stderr: str) -> str:
    """识别"本机缺绘图/数值依赖"导致的导入失败；用户脚本自己的坏 import 不算。"""
    tail = (stderr or "").strip().splitlines()[-1] if stderr.strip() else ""
    match = re.search(r"(?:ModuleNotFoundError|ImportError):.*?['\"]?([A-Za-z_][A-Za-z0-9_]*)", tail)
    if match and match.group(1) in _OPTIONAL_RUN_DEPS:
        return match.group(1)
    for name in _OPTIONAL_RUN_DEPS:
        if f"'{name}'" in tail or f'"{name}"' in tail:
            return name
    return ""


def _make_tree_writable(root: Path) -> dict[Path, int]:
    """把影子副本改成可写；返回原模式，finally 恢复。"""
    modes: dict[Path, int] = {}
    for path in [root, *root.rglob("*")]:
        try:
            mode = path.stat().st_mode
        except OSError:
            continue
        modes[path] = mode
        try:
            if path.is_dir():
                path.chmod(mode | stat.S_IWUSR | stat.S_IXUSR)
            else:
                path.chmod(mode | stat.S_IWUSR)
        except OSError:
            pass
    return modes


def _restore_modes(modes: dict[Path, int]) -> None:
    for path, mode in modes.items():
        try:
            path.chmod(mode)
        except OSError:
            pass


def _shadow_env() -> dict[str, str]:
    """影子运行环境：不注入可被脚本用于“认出测试环境”的标志。

    P1-4：旧实现写 ``MPLBACKEND=Agg``，脚本只要看到这个变量就知道自己在
    影子副本里，可以走一条只在门禁中生效的假输出分支。这里从用户环境出发，
    删掉评测器自己可能带入的变量；绘图后端由脚本自己负责（无显示器时
    matplotlib 默认会选 Agg，或脚本显式 ``matplotlib.use("Agg")``）。
    """
    env = os.environ.copy()
    for key in (
        "MPLBACKEND",
        "MPLCONFIGDIR",
        "PYTHONDONTWRITEBYTECODE",
        "PYTHONNOUSERSITE",
        "PYTEST_CURRENT_TEST",
        "COVERAGE_PROCESS_START",
    ):
        env.pop(key, None)
    for key in list(env):
        if key.startswith("ULTRAMATH_"):
            env.pop(key, None)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    return env


def _run_shadow_scripts(workspace: Path, scripts: list[Path], timeout: int) -> tuple[list[str], list[str], list[str]]:
    """把工作区复制到临时目录，逐脚本运行并比对 结果/图片 产物。

    返回 (运行错误, 产物分叉, 因缺可选依赖而跳过的说明)。脚本看不到原工作区，
    不能借手工文件蒙混。
    """
    temp_root = Path(tempfile.mkdtemp(prefix="ultramath-shadow-"))
    shadow = temp_root / "workspace"
    modes: dict[Path, int] = {}
    try:
        shutil.copytree(
            workspace,
            shadow,
            ignore=shutil.ignore_patterns(".git", "node_modules", "__pycache__", "*.pyc"),
        )
        modes = _make_tree_writable(shadow)
        before = _snapshot_files(shadow)
        artifact_prefixes = {"结果", "图片"}
        artifact_suffixes = {".csv", ".json", ".png", ".jpg", ".jpeg", ".svg", ".pdf"}
        original_artifacts = [
            rel for rel in before
            if any(part in artifact_prefixes for part in Path(rel).parts)
            and Path(rel).suffix.lower() in artifact_suffixes
            and Path(rel).name != "冻结数字.json"
        ]
        run_issues: list[str] = []
        run_skips: list[str] = []
        env = _shadow_env()
        hidden = workspace.with_name(workspace.name + ".shadow_hidden")
        renamed = False
        try:
            if not hidden.exists():
                workspace.rename(hidden)
                renamed = True
        except OSError:
            pass
        try:
            for script in scripts:
                rel = script.relative_to(workspace)
                shadow_script = shadow / rel
                if not shadow_script.is_file():
                    run_issues.append(f"{rel.as_posix()} 复制失败")
                    continue
                try:
                    result = subprocess.run(
                        [sys.executable, str(shadow_script)],
                        cwd=str(shadow),
                        env=env,
                        capture_output=True,
                        text=True,
                        timeout=timeout,
                    )
                except subprocess.TimeoutExpired:
                    run_issues.append(f"{rel.as_posix()} 运行超时（>{timeout}s）")
                    continue
                except OSError as error:
                    run_issues.append(f"{rel.as_posix()} 无法执行: {error}")
                    continue
                if result.returncode != 0:
                    tail = (result.stderr or result.stdout or "").strip().splitlines()[-1:] or [""]
                    missing = _optional_dependency_error(result.stderr or result.stdout or "")
                    if missing:
                        run_skips.append(f"{rel.as_posix()} 缺可选依赖 {missing}，未执行")
                    else:
                        run_issues.append(f"{rel.as_posix()} 退出码 {result.returncode}: {tail[0][:120]}")
        finally:
            if renamed:
                hidden.rename(workspace)
        after = _snapshot_files(shadow)
        changed = {name for name, stamp in after.items() if before.get(name) != stamp}
        # 有脚本因缺可选依赖被跳过时，“产物未改写”是跳过的直接后果，
        # 不能反过来把本应 SKIP 的验证记成 hard-fail。真正跑过的脚本仍由
        # _compare_artifacts/_json_key_coverage 核对实际输出。
        if not run_skips:
            for rel in original_artifacts:
                if rel not in after:
                    run_issues.append(f"{rel} 原始产物未被脚本重写")
                    continue
                if after[rel] == before[rel]:
                    run_issues.append(f"{rel} 原始产物未被脚本改写（内容/时间戳均未变）")
        json_issues = _json_key_coverage(workspace, shadow, original_artifacts)
        artifact_issues = _compare_artifacts(workspace, shadow, set(original_artifacts))
        artifact_issues.extend(json_issues)
        return run_issues, artifact_issues, run_skips
    finally:
        _restore_modes(modes)
        shutil.rmtree(temp_root, ignore_errors=True)


_QUESTION_RE = re.compile(r"(?:问题|Q)\s*([1-9])(?![0-9])", re.I)


def expected_questions(workspace: Path) -> tuple[list[int], str]:
    """从框架设计.md 的 N 问递进表解析题号；2026C 无框架时至少要求 4 问。"""
    framework = workspace / "求解" / "模型推导" / "框架设计.md"
    numbers: list[int] = []
    if framework.is_file():
        text = read_text(framework)
        numbers = [int(value) for value in _QUESTION_RE.findall(text)]
    if numbers:
        highest = max(numbers)
        return list(range(1, highest + 1)), f"框架设计.md 解析到 {highest} 问"
    existing = [int(path.name[2:]) for path in (workspace / "求解").glob("问题*") if path.is_dir() and path.name[2:].isdigit()]
    if re.search(r"2026\s*[-_]?C", f"{workspace.name} {workspace}", re.I):
        return [1, 2, 3, 4], "2026C 无框架设计时按 4 问兜底"
    if existing:
        return list(range(1, max(existing) + 1)), "无框架设计，按现有问题目录"
    return [], "无框架设计且无法判定 N"


def check_code(
    problem_dir: Path,
    thresholds: dict[str, Any] | None = None,
    allow_missing_scripts: bool = False,
) -> dict[str, Any]:
    """每个问题脚本语法正确、实际可运行、能复现结果/图片，且不是纯字面量写文件。"""
    solve_dir = problem_dir / "求解"
    if not solve_dir.is_dir():
        return {"id": "code", "status": "N/A", "detail": "无 求解/"}
    scripts = sorted(
        path for path in solve_dir.rglob("*.py")
        if "__pycache__" not in path.parts and ".cache" not in path.parts
    )
    if not scripts:
        if allow_missing_scripts:
            return {"id": "code", "status": "N/A", "detail": "求解/ 下无 .py；论文门不替代码门负责"}
        return {"id": "code", "status": "FAIL", "detail": "未找到 .py 求解脚本"}
    syntax_issues = _syntax_check(scripts)
    required, question_source = expected_questions(problem_dir)
    structure_issues: list[str] = []
    empty_dirs: list[str] = []
    for number in required:
        question_dir = solve_dir / f"问题{number}"
        if not question_dir.is_dir():
            structure_issues.append(f"缺 求解/问题{number}/")
            continue
        if not any(question_dir.glob("*.py")):
            structure_issues.append(f"求解/问题{number}/ 无 .py")
        if not _dir_has_files(question_dir / "结果"):
            empty_dirs.append(f"问题{number}(结果)")
        if not _dir_has_files(question_dir / "图片"):
            empty_dirs.append(f"问题{number}(图片)")
    if not required:
        empty_dirs.extend(
            sorted(
                question_dir.name
                for question_dir in solve_dir.glob("问题*/")
                if not _dir_has_files(question_dir / "结果") or not _dir_has_files(question_dir / "图片")
            )
        )

    evidence_issues: list[str] = []
    code_warnings: list[str] = []
    if structure_issues:
        evidence_issues.extend(["题号结构: " + item for item in structure_issues])
    for script in scripts:
        signals = _script_signals(script)
        if not signals.get("parsed"):
            continue  # 语法错误已在 syntax_issues 里报告
        if not signals.get("has_output"):
            evidence_issues.append(f"{script.relative_to(problem_dir).as_posix()} 未声明结果/图片输出")
        if not signals.get("substantive"):
            evidence_issues.append(
                f"{script.relative_to(problem_dir).as_posix()} 未同时具备读入/运算/输出（疑似硬编码）"
            )
        if signals.get("hardcoded_output"):
            evidence_issues.append(
                f"{script.relative_to(problem_dir).as_posix()} write_csv/write_json 写入全字面量（硬编码）"
            )
        if signals.get("absolute_paths"):
            evidence_issues.append(
                f"{script.relative_to(problem_dir).as_posix()} 含绝对路径常量: {', '.join(signals['absolute_paths'][:2])}"
            )
        code_warnings.extend(str(item) for item in signals.get("warnings", []))

    run_issues: list[str] = []
    if not syntax_issues and not evidence_issues and scripts:
        timeout = int(get_threshold(thresholds, "code", "maxSeconds", 120))
        run_issues, artifact_issues, run_skips = _run_shadow_scripts(problem_dir, scripts, timeout)
        run_issues.extend(artifact_issues)
    else:
        run_skips = []

    detail = _code_detail(syntax_issues, empty_dirs, evidence_issues, run_issues, run_skips)
    detail += f"；每问要求={required or '未判定'}（{question_source}）"
    if code_warnings:
        detail += "；提示: " + "; ".join(code_warnings[:3])
    hard_fail = any([syntax_issues, empty_dirs, evidence_issues, run_issues])
    status = "FAIL" if hard_fail else ("SKIP" if run_skips else "PASS")
    return {
        "id": "code",
        "status": status,
        "detail": detail,
        "required_questions": required,
        "question_source": question_source,
        "warns": code_warnings,
    }


def _syntax_check(scripts: list[Path]) -> list[str]:
    """用内置 compile() 做只读语法检查（不写 __pycache__,不污染用户项目）。"""
    issues: list[str] = []
    for script in scripts:
        try:
            compile(script.read_bytes(), str(script), "exec")
        except SyntaxError as error:
            issues.append(f"{script.name}:{error.lineno}:{error.msg}")
        except (OSError, ValueError) as error:
            issues.append(f"{script.name}:无法读取({error})")
    return issues


def _code_detail(
    syntax_issues: list[str],
    empty_dirs: list[str],
    evidence_issues: list[str] | None = None,
    run_issues: list[str] | None = None,
    run_skips: list[str] | None = None,
) -> str:
    """组装代码检查的详情文本。"""
    parts: list[str] = []
    if syntax_issues:
        parts.append("语法: " + "; ".join(syntax_issues))
    if empty_dirs:
        parts.append("空结果/图片: " + "; ".join(empty_dirs))
    if evidence_issues:
        parts.append("运行证据: " + "; ".join(evidence_issues))
    if run_issues:
        parts.append("实际运行/产物: " + "; ".join(run_issues))
    if run_skips:
        parts.append("运行验证跳过: " + "; ".join(run_skips))
    return "; ".join(parts) if parts else "全部脚本可编译,实际运行并复现结果/图片"


_FORBIDDEN_COMMANDS = (
    ("\\tableofcontents", r"\\tableofcontents\b", "B8"),
    ("\\newpage", r"\\newpage\b", ""),
    ("\\pagebreak", r"\\pagebreak\b", ""),
)
_LABEL_RE = re.compile(r"\\label\s*\{([^{}]+)\}")
_REF_RE = re.compile(r"\\(?:cref|Cref|ref|eqref)\s*\{([^{}]+)\}")

# 摘要锚点（B1）：依次认 abstract/summary 环境 → 「摘要 / Abstract / Summary」标题
# （\section*{Summary}、{\large\bfseries Summary}、\begin{center}{\large\bfseries 摘\quad 要}）。
# 只认 abstract 环境时，用自定义版式（APMCM 英文赛论文常见）的论文会被静默放行。
_ABSTRACT_ENV_RE = re.compile(r"\\begin\{(abstract|summary)\}(.*?)\\end\{\1\}", re.S | re.I)
_ABSTRACT_TITLE_RE = (
    r"(?:摘\s*(?:\\qquad\s*|\\quad\s*)?要|[Aa][Bb][Ss][Tt][Rr][Aa][Cc][Tt]|SUMMARY|Summary|summary)"
)
_ABSTRACT_HEADING_RE = re.compile(
    r"\\(?:sub)*section\*?\s*\{\s*" + _ABSTRACT_TITLE_RE + r"\s*\}"
    r"|\\bfseries\s*(?:\\[a-zA-Z]+\s*)*(?:\\quad\s*|\\qquad\s*)?\{?\s*"
    + _ABSTRACT_TITLE_RE
    + r"(?=\s*(?:\}|\\|$))"
)
# 标题后紧跟的 "}"/\end{center} 不属于摘要正文，先跳过
_ABSTRACT_TAIL_RE = re.compile(r"^\s*\}?[^\\\n]{0,4}\n?\s*(?:\\end\{center\})?\s*")
_ABSTRACT_STOP_RE = re.compile(
    r"\\(?:sub)*section\*?\s*\{|\\appendix\b|\\newpage\b|\\clearpage\b|\\begin\{(?:keywords?|IEEEkeywords)\}"
    r"|\\textbf\{\s*(?:关键词|关键字|Key\s*words?|Keywords?)"
    r"|(?<![\w\u4e00-\u9fff])(?:关键词|关键字|Key\s*words?|Keywords?)\s*[：:]",
    re.I,
)
_TEX_INPUT_INLINE_RE = re.compile(r"\\(?:input|include)\s*\{([^{}]+)\}")
# 去掉命令名及其参数后剩下的"内容数字"才算摘要里的数值：
# \input{0.摘要.tex} 的文件名编号、\vspace{1em}、12pt 之类都不是结果数字。
_TEX_COMMAND_RE = re.compile(r"\\[a-zA-Z@]+\*?(?:\[[^\]]*\])?(?:\{[^{}]*\})?")


def _inline_inputs(body: str, texts: dict[Path, str], base: Path) -> str:
    """把 ``\\input{X}`` 原地替换成 X 的正文（只展开一层；不在文件集里则替换为空串）。"""
    resolved_texts = texts

    def expand(match: "re.Match[str]") -> str:
        raw = match.group(1).strip()
        target = (base / (raw if raw.lower().endswith(".tex") else raw + ".tex")).resolve()
        for path, text in resolved_texts.items():
            if path == target:
                return text
        return ""

    return _TEX_INPUT_INLINE_RE.sub(expand, body)


def _abstract_body(main_text: str, texts: dict[Path, str], main: Path) -> str | None:
    """返回摘要正文（已展开其中的 ``\\input``）；完全找不到摘要锚点时返回 None。"""
    match = _ABSTRACT_ENV_RE.search(main_text)
    if match:
        # 分章模板把摘要写在 0.摘要.tex：不展开的话"摘要含数值"只会看到文件名里的数字
        return _inline_inputs(match.group(2), texts, main.parent)

    # 自定义版式：按标题定位，截到下一个 \section / 关键词行 / 分页为止
    for path, text in texts.items():
        heading = _ABSTRACT_HEADING_RE.search(text)
        if not heading:
            continue
        rest = text[heading.end():]
        tail = _ABSTRACT_TAIL_RE.match(rest)
        if tail:
            rest = rest[tail.end():]
        body = _inline_inputs(rest, texts, path.parent)
        stop = _ABSTRACT_STOP_RE.search(body)
        return body[: stop.start()] if stop else body[:6000]
    return None


def _content_numbers(text: str) -> int:
    """统计文本里"内容数字"的个数（先剥掉 LaTeX 命令及其参数）。"""
    return len(re.findall(r"\d", _TEX_COMMAND_RE.sub("", strip_tex_code_blocks(text))))


_RESULT_NUMBER_RE = re.compile(
    r"\d+\.\d+|\d+\s*(?:\\%|[%％])|\d+\s*(?:个|只|米|次|段|类|行|列|折|dB|秒|分钟)"
)


def _result_numbers(text: str) -> int:
    """B1 只认结果数字：小数、百分号、带单位；年份/章节/公式号不算。"""
    cleaned = _TEX_COMMAND_RE.sub("", strip_tex_code_blocks(text))
    return len(_RESULT_NUMBER_RE.findall(cleaned))


def _label_counts(labels: Counter[str]) -> dict[str, int]:
    counts = {"tab": 0, "fig": 0, "sec": 0, "app": 0}
    for label in labels:
        for prefix in counts:
            if label.lower().startswith(prefix + ":"):
                counts[prefix] += 1
    return counts


def _summary_section_body(texts: dict[Path, str], summary_keys: set[str]) -> str:
    for text in texts.values():
        matches = list(re.finditer(r"\\(?:sub)*section\*?\s*\{([^{}]*)\}", text))
        for index, match in enumerate(matches):
            heading = _heading_key(match.group(1))
            if any(_heading_key(key) in heading for key in summary_keys):
                end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
                return text[match.end():end]
    return ""


def _heading_key(text: str) -> str:
    """把标题节点归一化：去 LaTeX 命令、空白与大小写，只用于精确标题匹配。"""
    text = re.sub(r"\\[a-zA-Z@]+\*?(?:\[[^]]*\])?(?:\{[^{}]*\})?", "", text)
    return re.sub(r"\s+", "", text).lower()


def _section_title_keys(text: str) -> set[str]:
    return {_heading_key(match.group(1)) for match in re.finditer(r"\\(?:sub)*section\*?\s*\{([^{}]*)\}", text)}


def check_format(paper_dir: Path) -> dict[str, Any]:
    """格式合规:无目录页/newpage/分页符、含核心公式汇总节、摘要含数值、无悬空引用与重复标签。"""

    main = (paper_dir / "论文.tex").resolve()
    if not main.is_file():
        return {"id": "format", "status": "N/A", "detail": "无 论文.tex"}
    files = collect_tex_files(paper_dir)
    texts = {path: strip_tex_comments(read_text(path)) for path in files}
    issues: list[str] = []

    for path, text in texts.items():
        for literal, pattern, code in _FORBIDDEN_COMMANDS:
            if re.search(pattern, text):
                suffix = f" ({code})" if code else ""
                issues.append(f"{path.name}: 含 {literal}{suffix}")

    summary_titles = (
        "核心公式汇总",
        "Core Formula Summary",
        "Key Formulas",
        "Formula Summary",
        "Summary of Key Formulas",
    )
    summary_keys = {_heading_key(title) for title in summary_titles}
    found_summary_heading = any(
        any(key in heading for key in summary_keys)
        for text in texts.values()
        for heading in _section_title_keys(text)
    )
    if not found_summary_heading:
        issues.append("缺核心公式汇总节 (B9；中文「核心公式汇总」或英文 Core Formula Summary/Key Formulas 标题节点)")
    else:
        summary_body = _summary_section_body(texts, summary_keys)
        formula_count = len(re.findall(r"\\begin\{(?:equation|align|gather|eqnarray|multline)\*?\}", summary_body))
        ref_count = len(_REF_RE.findall(summary_body))
        if formula_count < 1 and ref_count < 3:
            issues.append("核心公式汇总节既无公式环境也无 ≥3 个 \\ref (B9 空节)")

    abstract = _abstract_body(texts.get(main, ""), texts, main)
    if abstract is None:
        issues.append("未找到摘要（abstract/summary 环境或 摘要/Abstract/Summary 标题）(B1)")
    elif _result_numbers(abstract) == 0:
        issues.append("摘要无结果数字（小数/百分号/带单位；年份与章节号不算）(B1)")

    labels: Counter[str] = Counter()
    references: list[str] = []
    for text in texts.values():
        labels.update(name.strip() for name in _LABEL_RE.findall(text))
        for group in _REF_RE.findall(text):
            references.extend(name.strip() for name in group.split(",") if name.strip())
    duplicated = sorted(name for name, count in labels.items() if count > 1)
    if duplicated:
        issues.append("重复 \\label: " + ", ".join(duplicated[:8]))
    dangling = sorted({name for name in references if name not in labels})
    if dangling:
        issues.append("悬空引用（无对应 \\label）: " + ", ".join(dangling[:8]))
    label_counts = _label_counts(labels)
    textual_refs = []
    for text in texts.values():
        for match in re.finditer(r"(?:表|图)\s*(\d+)", text):
            textual_refs.append((match.group(0), match.group(1), "tab" if "表" in match.group(0) else "fig"))
        for match in re.finditer(r"(?:§|第\s*)(\d+)(?:\s*节)?", text):
            textual_refs.append((match.group(0), match.group(1), "sec"))
        for match in re.finditer(r"附录\s*([A-Z])", text, re.I):
            textual_refs.append((match.group(0), match.group(1), "app"))
    missing_refs = []
    for raw, number, kind in textual_refs:
        if kind == "app":
            exists = any(label.lower().startswith("app:") and number.lower() in label.lower() for label in labels)
        else:
            exists = label_counts.get(kind, 0) >= int(number)
        if not exists:
            missing_refs.append(raw)
    if missing_refs:
        issues.append("正文引用了不存在的表/图/节/附录: " + ", ".join(sorted(set(missing_refs))[:8]))

    status = "PASS" if not issues else "FAIL"
    return {"id": "format", "status": status, "detail": "; ".join(issues) or "格式合规"}


def check_placeholder(paper_dir: Path) -> dict[str, Any]:
    """占位残留：模板自带的示例正文/占位标记不得出现在交付论文里。

    与 ``format`` 分开成一门，是因为两者的失败性质不同：format 管"格式像不像
    论文"，本门管"内容是不是真的"。示例数字能骗过 format 的"摘要含数值"，
    却骗不过这里——命中即 FAIL，并指出改哪一处。
    """
    main = (paper_dir / "论文.tex").resolve()
    if not main.is_file():
        return {"id": "placeholder", "status": "N/A", "detail": "无 论文.tex"}

    hits: list[str] = []
    seen: set[tuple[str, str]] = set()

    def report(name: str, reason: str) -> None:
        key = (name, reason)
        if key in seen:
            return
        seen.add(key)
        hits.append(f"{name}: {reason}")

    for path in collect_tex_files(paper_dir):
        text = _INVISIBLE_RE.sub("", strip_tex_comments(read_text(path)))
        for literal, reason in _PLACEHOLDER_MARKERS:
            if re.search(re.escape(literal), text, re.I):
                report(path.name, reason)
        steps = sorted({int(value) for value in _STEP_RE.findall(text)})
        if len(steps) >= 3:
            report(path.name, f"流程图仍是模板占位（步骤{steps[0]}–{steps[-1]}）")

    detail = "; ".join(hits[:6]) if hits else "无占位残留"
    if len(hits) > 6:
        detail += f" …(+{len(hits) - 6})"
    return {"id": "placeholder", "status": "FAIL" if hits else "PASS", "detail": detail}



def _has_png(directory: Path) -> bool:
    """按扩展名递归判断是否含 PNG（不要求目录名含"图片"）。"""
    try:
        return any(path.is_file() and path.suffix.lower() == ".png" for path in directory.rglob("*"))
    except OSError:
        return False


def _has_vector_figures(paper_dir: Path) -> bool:
    """有 论文.pdf 且 tex 里有 includegraphics/tikz/pgfplots 时视为图源存在。"""
    if not (paper_dir / "论文.pdf").is_file():
        return False
    for path in collect_tex_files(paper_dir):
        text = strip_tex_comments(read_text(path))
        if re.search(r"\\includegraphics|\\begin\{tikzpicture\}|\\begin\{pgfplots\}", text):
            return True
    return False


def check_figures(
    scripts_dir: Path,
    solve_dir: Path,
    thresholds: dict[str, Any] | None = None,
    paper_dir: Path | None = None,
) -> dict[str, Any]:
    """复用随包 check_figures.py 的 JSON 输出判定图表平均分（百分制阈值）。"""
    if solve_dir.is_dir() and _has_png(solve_dir):
        result = _run_checker(scripts_dir, "check_figures.py", [str(solve_dir), "--json"])
    else:
        if paper_dir is not None and _has_vector_figures(paper_dir):
            return {
                "id": "figures",
                "status": "PASS",
                "detail": "仅有 PDF 矢量图；按论文图源放行（未逐图评分）",
            }
        if not solve_dir.is_dir():
            return {"id": "figures", "status": "N/A", "detail": "无 求解/"}
        return {"id": "figures", "status": "N/A", "detail": "求解/ 下无 PNG 图表"}
    if result["state"] != "ok":
        return {"id": "figures", "status": "ERROR", "detail": result["reason"]}
    payload = result["payload"]
    if result["exit_code"] == 3:
        reason = payload.get("reason") or "缺少 Pillow/numpy"
        return {"id": "figures", "status": "SKIP", "detail": f"跳过(未能验证): {reason}"}
    if result["exit_code"] == 2:
        return {"id": "figures", "status": "ERROR", "detail": f"检查器输入错误: {payload.get('reason') or _tail(result['output'])}"}
    average = payload.get("avg_score")
    if not isinstance(average, (int, float)):
        return {"id": "figures", "status": "ERROR", "detail": "check_figures 未返回 avg_score"}
    minimum = float(get_threshold(thresholds, "figures", "minAvgScore", 80))
    min_image = float(get_threshold(thresholds, "figures", "minImageScore", 60))
    require_source = bool(get_threshold(thresholds, "figures", "requireSource", True))
    min_dpi = float(get_threshold(thresholds, "figures", "minDpi", 300))
    items = payload.get("results")
    if not isinstance(items, list) or not items:
        return {"id": "figures", "status": "ERROR", "detail": "check_figures 未返回逐图 results"}
    failures: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        name = str(item.get("file") or item.get("name") or "?")
        overall = item.get("overall")
        if isinstance(overall, (int, float)) and float(overall) * 10 < min_image:
            failures.append(f"{name} 仅 {float(overall):g}/10（逐图下限 {min_image:g}/100）")
        issues = " ".join(str(value) for value in item.get("issues") or [])
        if any(marker in issues for marker in ("极端像素", "疑似空白", "文件过小", "尺寸过小", "无法读取")):
            failures.append(f"{name} 空白/损坏/尺寸异常")
        details = item.get("details") if isinstance(item.get("details"), dict) else {}
        if require_source and (details.get("source_missing") or details.get("source_unmapped")):
            failures.append(f"{name} 未找到绘图源码/源码未映射当前图")
        dpi = item.get("dpi")
        dpi_value = float(dpi) if isinstance(dpi, (int, float)) else 0.0
        if dpi_value + 0.5 < min_dpi:
            failures.append(f"{name} DPI={dpi_value:g} < {min_dpi:g}")
    average_100 = round(float(average) * 10, 1)
    if average_100 < minimum:
        failures.append(f"平均分 {average_100:g}/100 < {minimum:g}")
    status = "PASS" if not failures else "FAIL"
    detail = f"平均分={average}/10({average_100:.0f}/100,阈值 {minimum:g})"
    if failures:
        detail += "；" + "；".join(failures[:5])
    return {
        "id": "figures",
        "status": status,
        "detail": detail,
    }


def check_ai_taste(
    scripts_dir: Path,
    paper_dir: Path,
    thresholds: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """复用随包 check_ai_taste.py 的 JSON 输出判定 AI 味质量分。

    传入的是沿 ``\\input`` 实际参与编译的全部 .tex（与 format/numbers/consistency 同一份文件集），
    分章论文不再只查主文件。中英文论文均判定（中文 ≥200 字走中文词表，否则英文 ≥200 词走
    英文规则）；只有正文过短时检查器退出码 3 → SKIP（不算通过）。
    """
    tex_path = paper_dir / "论文.tex"
    if not tex_path.is_file():
        return {"id": "ai_taste", "status": "N/A", "detail": "无 论文.tex"}
    tex_files = collect_tex_files(paper_dir)
    result = _run_checker(
        scripts_dir, "check_ai_taste.py", [*[str(path) for path in tex_files], "--json"]
    )
    if result["state"] != "ok":
        return {"id": "ai_taste", "status": "ERROR", "detail": result["reason"]}
    payload = result["payload"]
    if result["exit_code"] == 3:
        return {"id": "ai_taste", "status": "SKIP", "detail": f"跳过(未能验证): {payload.get('reason') or '未知'}"}
    if result["exit_code"] == 2:
        return {"id": "ai_taste", "status": "ERROR", "detail": f"检查器输入错误: {payload.get('reason') or _tail(result['output'])}"}
    quality = payload.get("avg_quality")
    index = payload.get("avg_index")
    if not isinstance(quality, (int, float)):
        return {"id": "ai_taste", "status": "ERROR", "detail": "check_ai_taste 未返回 avg_quality"}
    minimum = float(get_threshold(thresholds, "aiTaste", "minAvgScore", 80))
    status = "PASS" if float(quality) >= minimum else "FAIL"
    return {
        "id": "ai_taste",
        "status": status,
        "detail": f"AI味指数={index}/100(质量分={quality}/100,阈值 {minimum:g})",
    }


# ── 数字一致性（冻结数字.json ↔ 论文） ──────────────────────
_NUMBER_RE = re.compile(r"^[-+]?\d+(?:\.\d+)?$")
_VALUE_KEYS = ("值", "value", "数值", "结果")
# 冻结文件里常见的"非结果数字"键（精度、序号、行号、轮次等）：论文里不必出现
_META_KEYS = frozenset(
    {
        "digits", "decimals", "precision", "sig", "sig_figs", "significant", "round", "rounding",
        "id", "index", "idx", "no", "num", "order", "rank", "version", "rev", "iteration", "seed",
        "行号", "序号", "编号", "精度", "小数位", "小数位数", "有效数字", "有效位", "轮次", "版本", "随机种子",
    }
)
# 论文数字的三种写法：LaTeX 科学计数法（1.23\times 10^{5}）、e 记法（1.23e5）、普通字面量
_PAPER_SCI_TEX_RE = re.compile(
    r"(?<![\w.])([-+]?\d+(?:\.\d+)?)\s*(?:\\times|\\cdot|\*)\s*10\s*\^\s*\{?\s*([-+]?\d+)\s*\}?"
)
_PAPER_SCI_E_RE = re.compile(r"(?<![\w.])([-+]?\d+(?:\.\d+)?)[eE]([-+]?\d+)(?![\w.])")
# 只抹掉个位数枚举（1 个/3 条/2 页），避免把“40 个 trial / 120 段 / 1000 次”
# 这类真实试验量误删；段/次也保留，与冻结登记对齐。
_PAPER_COUNT_UNIT_RE = re.compile(r"(?<![A-Za-z0-9.])[-+]?[0-9]\s*(?:个|条|页|轮|人|项)")
_PAPER_PLAIN_RE = re.compile(r"[-+]?\d+(?:\.\d+)?")
_PAPER_PERCENT_RE = re.compile(r"[-+]?\d+(?:\.\d+)?\s*(?:\\%|[%％])")


def _decimals_of(literal: str) -> int:
    """数字字面量的小数位数（决定比较精度：论文印几位就按几位比）。"""
    return len(literal.split(".")[1]) if "." in literal else 0


def _norm_thousands(text: str) -> str:
    """归一化千分位：``134\\,827.6`` → ``134827.6``、``134,827.6`` → ``134827.6``。

    否则 ``134\\,827.6`` 会被切成 ``134`` 与 ``827.6`` 两个字面量，
    只以千分位形式出现的冻结值会被误报"论文缺失"。
    """
    text = text.replace("\\,", "").replace("{,}", "")
    return re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", text)


def _collect_frozen_numbers(node: Any, out: list[float], key: str | None = None) -> None:
    """递归提取冻结数字:识别 值/value/数值/结果 键,其余按结构下钻（跳过精度/序号类元数据键）。"""
    if isinstance(node, bool):
        return
    if isinstance(node, (int, float)):
        out.append(float(node))
        return
    if isinstance(node, str):
        text = node.strip()
        if _NUMBER_RE.match(text):
            out.append(float(text))
        return
    if isinstance(node, dict):
        for value_key in _VALUE_KEYS:
            if value_key in node:
                _collect_frozen_numbers(node[value_key], out, value_key)
                return
        for child_key, value in node.items():
            if str(child_key).strip().lower() in _META_KEYS:
                continue
            _collect_frozen_numbers(value, out, str(child_key))
        return
    if isinstance(node, list):
        for item in node:
            _collect_frozen_numbers(item, out, key)


def _paper_numbers(text: str) -> list[tuple[float, int, bool]]:
    """提取论文中的数字，返回 ``(数值, 小数位数, 是否百分数)`` 列表。

    先剥掉 LaTeX 行注释、代码块与 label/ref/cite/文件名等非正文命令：
    附录代码里的 ``seed=42``、图片名里的 ``v2`` 不是"论文数字"。
    科学计数法（``1.23\\times 10^{5}``、``1.23e5``）折算成普通数值参与比较，
    小数位取尾数的位数；按"长写法优先"分阶段识别，已识别的片段从文本中抹掉。
    """
    body = _norm_thousands(strip_tex_non_content(re.sub(r"(?<!\\)%.*", "", text)))
    found: list[tuple[float, int, bool]] = []

    def to_value(mantissa: str, exponent: str | None) -> float | None:
        try:
            value = float(mantissa)
            if exponent is not None:
                value *= 10.0 ** int(exponent)
        except (ValueError, OverflowError):
            return None
        if value != value or value in (float("inf"), float("-inf")):
            return None
        return value

    def blank(source: str, matches: list[re.Match[str]]) -> str:
        chars = list(source)
        for match in matches:
            for index in range(*match.span()):
                chars[index] = " "
        return "".join(chars)

    sci_tex = list(_PAPER_SCI_TEX_RE.finditer(body))
    for match in sci_tex:
        value = to_value(match.group(1), match.group(2))
        if value is not None:
            found.append((value, _decimals_of(match.group(1)), False))
    stage = blank(body, sci_tex)

    sci_e = list(_PAPER_SCI_E_RE.finditer(stage))
    for match in sci_e:
        value = to_value(match.group(1), match.group(2))
        if value is not None:
            found.append((value, _decimals_of(match.group(1)), False))
    stage = blank(stage, sci_e)

    percents = list(_PAPER_PERCENT_RE.finditer(stage))
    for match in percents:
        numeral = re.search(r"[-+]?\d+(?:\.\d+)?", match.group(0))
        if numeral is None:
            continue
        value = to_value(numeral.group(0), None)
        if value is not None:
            found.append((value, _decimals_of(numeral.group(0)), True))
    stage = blank(stage, percents)

    # 个位数计数单位（1 个/3 条/2 页）多是枚举，抹掉；
    # 40 个 trial / 120 段 / 1000 次是真实试验量，必须保留并与冻结登记对齐。
    stage = blank(stage, list(_PAPER_COUNT_UNIT_RE.finditer(stage)))
    for match in _PAPER_PLAIN_RE.finditer(stage):
        value = to_value(match.group(0), None)
        if value is not None:
            found.append((value, _decimals_of(match.group(0)), False))
    return found


def _value_decimals(value: float) -> int:
    """冻结值的小数位；0.934 为 3，0.93 为 2。"""
    if value != value or value in (float("inf"), float("-inf")):
        return 0
    if value.is_integer():
        return 0
    text = format(abs(value), ".15f").rstrip("0")
    return len(text.split(".")[1]) if "." in text else 0


def _number_match_kind(
    value: float, paper_numbers: list[tuple[float, int, bool]]
) -> tuple[str, float, int] | None:
    """返回 (exact/rounded, 论文值, 论文小数位)；rounded 表示精度降级。"""
    for literal, decimals, is_percent in paper_numbers:
        try:
            candidates = [(value, _value_decimals(value))]
            if is_percent and abs(value) < 1.0:
                candidates.append((value * 100.0, _value_decimals(value)))
            for actual, entry_decimals in candidates:
                if abs(actual - literal) <= 1e-9:
                    return ("exact", literal, decimals)
                # 论文只写到整数（1 / 0）时不能把 0.9085 四舍五入“吸”进去：
                # decimals==0 只允许严格相等，否则 1 会吸收所有 0~1 的冻结值。
                if decimals < 1:
                    continue
                if abs(round(actual, decimals) - literal) >= 1e-9:
                    continue
                # 能 round 上说明论文精度更低；一律记 rounded，绝不记 exact。
                return ("rounded", literal, decimals)
        except (ValueError, OverflowError):
            continue
    return None


def _number_matches(value: float, paper_numbers: list[tuple[float, int, bool]]) -> bool:
    """冻结值是否在论文中出现（按论文数字的小数位四舍五入比较）。

    另接受"冻结存分数、论文印百分数"的写法：冻结 0.8575 对应论文 ``85.75\\%``
    （仅当论文字面量带 % 号，避免 0.5 被任意一个 50 冒充）。
    """
    return _number_match_kind(value, paper_numbers) is not None


def check_numbers(
    problem_dir: Path,
    paper_dir: Path,
    thresholds: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """论文关键数字必须与 求解/**/冻结数字.json 一致（缺一即 mismatch）。"""
    tex_path = paper_dir / "论文.tex"
    if not tex_path.is_file():
        return {"id": "numbers", "status": "N/A", "detail": "无 论文.tex"}
    solve_dir = problem_dir / "求解"
    search_root = solve_dir if solve_dir.is_dir() else problem_dir
    # 新结构 results/numbers.json 与旧结构 求解/**/冻结数字.json 都认；
    # 两种同时存在时都读，具体冲突由 traceability 检查负责。
    frozen_files = sorted(
        [path for path in search_root.rglob("numbers.json") if path.is_file()]
        + [path for path in search_root.rglob("冻结数字.json") if path.is_file()]
    )
    if not frozen_files:
        return {"id": "numbers", "status": "N/A", "detail": "无 numbers.json 或 冻结数字.json"}

    from review_loop.number_trace import load_registry
    registry = load_registry(problem_dir)
    source_issues = list(registry.source_issues)
    frozen: list[float] = []
    for frozen_file in frozen_files:
        try:
            payload = json.loads(read_text(frozen_file))
        except (OSError, ValueError) as error:
            return {"id": "numbers", "status": "ERROR", "detail": f"冻结数字不可解析: {frozen_file.name}: {error}"}
        _collect_frozen_numbers(payload, frozen)
    unique_values = sorted({round(value, 6) for value in frozen})
    if not unique_values:
        return {"id": "numbers", "status": "N/A", "detail": f"{len(frozen_files)} 个冻结文件未含可识别数值"}

    # 分章模板（0.摘要.tex … 9.评价改进.tex + \input）里的数字同样要算数：
    # 只读 论文.tex 会让"照模板分章写"的论文数字全部不可见，直接判 FAIL。
    paper_text = "\n".join(read_text(path) for path in collect_tex_files(paper_dir))
    literals = _paper_numbers(paper_text)
    missing: list[float] = []
    precision: list[dict[str, Any]] = []
    for value in unique_values:
        kind = _number_match_kind(value, literals)
        if kind is None:
            missing.append(value)
        elif kind[0] == "rounded":
            precision.append(
                {
                    "value": value,
                    "literal": kind[1],
                    "paper_decimals": kind[2],
                    "registry_decimals": _value_decimals(value),
                }
            )
    maximum = int(get_threshold(thresholds, "numbers", "maxMismatch", 0))
    if source_issues:
        status = "FAIL"
    elif len(missing) > maximum:
        status = "FAIL"
    elif precision:
        status = "SUSPECT"
    else:
        status = "PASS"
    detail = f"注册值 {len(unique_values)} 个,论文缺失 {len(missing)} 个(上限 {maximum})"
    if source_issues:
        detail += "；来源回源失败: " + "; ".join(source_issues[:4])
    if missing:
        detail += ";缺: " + ", ".join(f"{value:g}" for value in missing[:5])
        if len(missing) > 5:
            detail += f" …(+{len(missing) - 5})"
    if precision:
        detail += "；显示精度降级 " + str(len(precision)) + " 个（如 " + ", ".join(
            f"{item['value']:g}→{item['literal']:g}" for item in precision[:3]
        ) + "），须人工确认四舍五入策略"
    return {
        "id": "numbers",
        "status": status,
        "detail": detail,
        "precision_warnings": precision,
        "source_issues": source_issues,
    }


def summarize_checks(
    checks: list[dict[str, Any]],
    soft: Any = (),
    allow_missing: Any = (),
    soft_reason: str = "",
    allow_code_missing: bool = False,
    allow_no_paper: bool = False,
) -> dict[str, Any]:
    """汇总检查结果。

    - **必备产物缺失**（检查项因产物不存在而 N/A，且不在 ``allow_missing`` 里）
      记入 ``missing`` 并阻断通过——否则「整个 论文/ 目录不存在」会假绿；
    - SKIP（产物存在但缺依赖，没能真正验证）也计入 skipped，但**不算通过**，
      单独记入 ``unverified``——"该有结果却没有"不能当通过；
    - soft 名单里的检查项失败降级 WARN，但 ``--soft`` 只是"不判失败"，
      不等于"通过"：降级项记入 ``dowgraded``，整份报告不能 all_pass，退出码 3。
    """
    soft_set = {str(item) for item in (soft or [])}
    requested_missing = {str(item) for item in (allow_missing or ())}
    permitted_missing = set(_ALLOW_MISSING_WHITELIST)
    if allow_code_missing:
        permitted_missing.add("code")
    blocked_missing = sorted(requested_missing - permitted_missing)
    if blocked_missing:
        raise ValueError(
            "--allow-missing 不允许豁免: " + ", ".join(blocked_missing)
            + "（code/领域门属于必备产物；允许项: "
            + ", ".join(sorted(permitted_missing))
            + "）"
        )
    if "paper" in requested_missing and not allow_no_paper:
        raise ValueError("--allow-missing paper 必须同时显式加 --allow-no-paper（并在输出标 degraded=true）")
    allowed_missing = set(_DEFAULT_ALLOWED_MISSING) | requested_missing
    if allow_no_paper:
        allowed_missing.add("paper_present")
    result_checks: list[dict[str, Any]] = []
    failed: list[str] = []
    skipped: list[str] = []
    missing: list[str] = []
    unverified: list[str] = []
    unverified_refs: list[str] = []
    warns: list[str] = []
    suspects: list[str] = []
    blocking: list[str] = []
    downgraded: list[str] = []
    executed_pass = False
    paper_side_pass = 0

    for item in checks:
        check = dict(item)
        check_id = str(check.get("id", "unknown"))
        is_blocking = check_id not in soft_set
        check["blocking"] = is_blocking
        status = str(check.get("status", "ERROR"))
        if is_blocking:
            blocking.append(check_id)
        elif status != "PASS":
            downgraded.append(check_id)
            if status in _FAILED_STATUSES:
                check["status"] = "WARN"
                check["detail"] = f"{check.get('detail', '')}(--soft 降级，不是通过)".strip()
                status = "WARN"
        if status in _SKIPPED_STATUSES:
            skipped.append(check_id)
            if status == "SKIP" and is_blocking:
                unverified.append(check_id)
            elif status == "N/A" and is_blocking and check_id not in allowed_missing:
                missing.append(check_id)
        elif status in _FAILED_STATUSES:
            failed.append(check_id)
        elif status == "SUSPECT":
            suspects.append(check_id)
        elif status == "WARN":
            warns.append(check_id)
        elif status == "PASS" and is_blocking:
            executed_pass = True
            if check_id in _PAPER_SIDE_CHECKS:
                paper_side_pass += 1
        refs = check.get("unverified")
        if isinstance(refs, list):
            unverified_refs.extend(str(item) for item in refs if str(item).strip())
        result_checks.append(check)

    return {
        "checks": result_checks,
        "all_pass": not failed and executed_pass and not unverified and not missing and not downgraded
        and not suspects and paper_side_pass >= _PAPER_MIN_PASS,
        "paper_side_pass": paper_side_pass,
        "paper_side_min": _PAPER_MIN_PASS,
        "paper_side_insufficient": paper_side_pass < _PAPER_MIN_PASS,
        "degraded": bool(allow_no_paper and "paper_present" in allowed_missing),
        "failed": failed,
        "skipped": skipped,
        "skipped_count": len(skipped),
        "missing": sorted(missing),
        "unverified": sorted(set(unverified) | set(unverified_refs)),
        "unverified_refs": sorted(set(unverified_refs)),
        "suspects": sorted(suspects),
        "warns": warns,
        "blocking_checks": blocking,
        "soft": sorted(soft_set),
        "soft_reason": soft_reason.strip(),
        "downgraded": sorted(downgraded),
        "allow_missing": sorted(allowed_missing),
    }


def _is_2026c(problem: str, workspace: Path) -> bool:
    """题号/工作区名或内容证据指向 2026C 时启用领域门。

    不能只看目录名：把同一份 2026C 内容放到 ``foo/`` 时也必须触发领域门。
    """
    if re.search(r"2026\s*[-_]?c\b", f"{problem} {workspace.name}", re.I):
        return True
    if re.search(r"202[0-9]\s*[-_]?[A-Za-z]\b", problem) and not re.search(r"2026\s*[-_]?c\b", problem, re.I):
        return False
    for relative in ("审稿/2026C_交付清单.md", "求解/2026C_交付清单.md", "2026C_交付清单.md"):
        if (workspace / relative).is_file():
            return True
    paper_dir = workspace / "论文"
    if paper_dir.is_dir():
        for path in collect_tex_files(paper_dir):
            text = strip_tex_comments(read_text(path))
            if re.search(r"2026\s*[-_]?C\b|APMCM\s*2026|保真度|通讯有效性|McNemar", text, re.I):
                return True
    solve_dir = workspace / "求解"
    if solve_dir.is_dir():
        for path in solve_dir.rglob("*.csv"):
            try:
                header = read_text(path).splitlines()[0].lower()
            except (OSError, UnicodeError, TypeError, IndexError):
                continue
            markers = ("fidelity", "effectiveness", "call_type", "mcnemar", "保真度", "叫声类型", "通讯")
            if sum(1 for marker in markers if marker in header) >= 2:
                return True
    return False



def verify_all(
    root: Path,
    problem: str,
    soft: Any = (),
    allow_missing: Any = (),
    soft_reason: str = "",
    scripts_dir: Path | str | None = None,
    thresholds: dict[str, Any] | None = None,
    thresholds_path: Path | str | None = None,
    submission_date: str | None = None,
    allow_code_missing: bool = False,
    allow_no_paper: bool = False,
) -> dict[str, Any]:
    """汇总确定性检查为机器可读结果。"""
    workspace = resolve_workspace(root, problem)
    paper_dir = workspace / "论文"
    solve_dir = workspace / "求解"
    resolved_scripts = Path(scripts_dir).resolve() if scripts_dir else default_scripts_dir()
    resolved_thresholds = thresholds if isinstance(thresholds, dict) else load_thresholds(thresholds_path)
    paper_tex = paper_dir / "论文.tex"
    if paper_tex.is_file():
        paper_check = {"id": "paper_present", "status": "PASS", "detail": "论文/论文.tex 存在（仅查 tex；PDF 真实性由 compile 管）"}
    elif allow_no_paper:
        paper_check = {"id": "paper_present", "status": "N/A", "detail": "无 论文.tex（仅查 tex；PDF 由 compile 管）；显式 --allow-no-paper，degraded=true"}
    else:
        paper_check = {"id": "paper_present", "status": "FAIL", "detail": "论文/论文.tex 缺失，all_pass 必须 False"}
    checks = [
        paper_check,
        check_compile(paper_dir, resolved_scripts, resolved_thresholds),
        check_code(workspace, resolved_thresholds, allow_missing_scripts=allow_code_missing),
        check_format(paper_dir),
        check_placeholder(paper_dir),
        check_figures(resolved_scripts, solve_dir, resolved_thresholds, paper_dir),
        check_ai_taste(resolved_scripts, paper_dir, resolved_thresholds),
        check_numbers(workspace, paper_dir, resolved_thresholds),
        check_traceability(workspace, paper_dir, resolved_thresholds),
        check_knowledge_source(workspace, paper_dir, resolved_thresholds, submission_date),
        check_citations(workspace, paper_dir, resolved_thresholds, submission_date),
        check_consistency(paper_dir, resolved_thresholds, workspace),
    ]
    if _is_2026c(problem, workspace):
        checks.append(check_2026c(workspace))
    report = summarize_checks(
        checks, soft, allow_missing, soft_reason,
        allow_code_missing=allow_code_missing, allow_no_paper=allow_no_paper,
    )
    report.update(
        {
            "problem": problem,
            "scripts_dir": str(resolved_scripts),
            "thresholds": threshold_source(thresholds_path),
        }
    )
    return report


def _parse_check_list(values: list[str] | None, flag: str, permitted: frozenset[str] | None = None) -> list[str]:
    """展开 --soft / --allow-missing 的逗号/空格写法。"""
    result: list[str] = []
    for value in values or []:
        for part in re.split(r"[,\s]+", str(value).strip()):
            if part:
                result.append(part)
    known = set(_CHECK_IDS) | ({"paper"} if flag == "--allow-missing" else set())
    unknown = [item for item in result if item not in known]
    if unknown:
        raise ValueError(f"{flag} 含未知检查项: {', '.join(unknown)}（可用: {', '.join(_CHECK_IDS)}）")
    if permitted is not None:
        blocked = [item for item in result if item not in permitted]
        if blocked:
            raise ValueError(
                f"{flag} 不允许豁免: {', '.join(blocked)}（允许项: {', '.join(sorted(permitted))}）"
            )
    return result


def _parse_soft(values: list[str] | None) -> list[str]:
    return _parse_check_list(values, "--soft")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="评审循环确定性验证门（输出 JSON）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "检查项: " + ", ".join(_CHECK_IDS) + "\n"
            "默认所有检查项都参与阻断；--soft 列出的检查项失败只记 WARN，但 soft 不是通过："
            "降级项记入 downgraded，整份报告 all_pass=false、退出码 3。\n"
            "N/A（前置产物缺失）计入 skipped；除 compile 外的必备产物缺失记 missing 并阻断，"
            "可用 --allow-missing 显式豁免。\n"
            "SKIP（产物在但缺依赖或规则不适用，没真正验证）计入 skipped/unverified，不算通过。\n"
            "检查脚本缺失/崩溃/输出不可解析记 ERROR，算失败。\n"
            "退出码: 0 通过 / 1 不通过 / 2 输入或环境错误 / 3 有检查项未能验证（缺依赖、规则不适用、SUSPECT）。"
        ),
    )
    parser.add_argument("problem", help="赛题工作区,如 2026A")
    parser.add_argument("--root", default=".", help="项目根目录(默认当前目录)")
    parser.add_argument(
        "--scripts-dir",
        default=None,
        help="检查脚本目录(默认=本文件同级的 scripts/,通常无需指定)",
    )
    parser.add_argument(
        "--soft",
        action="append",
        default=[],
        metavar="CHECK",
        help="降级为 WARN 的检查项(可重复或逗号分隔): " + ", ".join(_CHECK_IDS),
    )
    parser.add_argument(
        "--soft-reason",
        default="",
        help="--soft 的理由（记录在报告里；soft 降级不等于通过，整份报告仍按 exit 3）",
    )
    parser.add_argument(
        "--allow-missing",
        action="append",
        default=[],
        metavar="CHECK",
        help="显式豁免必备产物缺失(可重复或逗号分隔),例如无 TeX 环境豁免 compile: "
        + ", ".join(_CHECK_IDS),
    )
    parser.add_argument("--thresholds", default=None, help="thresholds.json 路径(默认按约定查找)")
    parser.add_argument(
        "--submission-date",
        default=None,
        help="论文提交日期 YYYY-MM-DD（G3 访问日期上限；默认读 thresholds/env）",
    )
    parser.add_argument(
        "--allow-no-paper",
        action="store_true",
        help="显式允许无 论文/论文.tex（必须与 --allow-missing paper 同用；报告标 degraded=true，all_pass 仍为 false，退出码 3；降级交付不等于通过）",
    )
    parser.add_argument("--json", action="store_true", help="输出 JSON(默认行为,保留此开关兼容调用方)")
    return parser


def exit_code_for(report: dict[str, Any]) -> int:
    """把 verify_all 报告映射为退出码（engine verify 等调用方复用同一口径）。

    0 通过 / 3 有检查项未能验证（无失败、无缺失，但存在 unverified、soft 降级或
    SUSPECT）/ 1 其余不通过。
    """
    if report.get("all_pass"):
        return EXIT_OK
    if (
        not report.get("failed")
        and not report.get("missing")
        and (
            report.get("unverified")
            or report.get("downgraded")
            or report.get("suspects")
            or report.get("degraded")
        )
    ):
        # 产物在、依赖缺/soft 降级/精度降级/无纸化降级：没真正验证过，
        # 按"跳过"退出（3），绝不冒充通过。
        return EXIT_SKIP
    return EXIT_FAIL


def main() -> None:
    """CLI 入口: python scripts/review_loop/verify_all.py <题号> [--root] [--soft ...]"""
    args = _build_parser().parse_args()
    try:
        soft = _parse_soft(args.soft)
        allow_missing = _parse_check_list(
            args.allow_missing, "--allow-missing", _ALLOW_MISSING_WHITELIST
        )
        report = verify_all(
            Path(args.root).resolve(),
            args.problem,
            soft=soft,
            allow_missing=allow_missing,
            soft_reason=args.soft_reason,
            scripts_dir=args.scripts_dir,
            thresholds_path=args.thresholds,
            submission_date=args.submission_date,
            allow_no_paper=args.allow_no_paper,
        )
    except ValueError as error:
        print_json({"error": str(error), "all_pass": False})
        sys.exit(EXIT_INPUT)
    print_json(report)
    sys.exit(exit_code_for(report))


if __name__ == "__main__":
    main()
