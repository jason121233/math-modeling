#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""APMCM 提交物基准评测器（离线、纯标准库、确定性）。

用途：给 dsh-ultramath 插件产出的论文 + 求解目录打一个可复现的总分，用来回答
"插件到底有没有变好"，而不是凭感觉。

用法::

    python scripts/bench_apmcm.py --submission 2023B            # 打印摘要
    python scripts/bench_apmcm.py --submission 2023B \\
        --problem benchmarks/apmcm/problems/2023/B.md \\
        --json bench-2023B.json --report bench-2023B.md
    python scripts/bench_apmcm.py --submission 2026C/求解        # 直接指向求解目录
    python scripts/bench_apmcm.py --self-test                   # 1.3.0 起只跑 2026C fixtures

五个维度（合 100 分，全部确定性、每项扣分都带 文件:行）：

1. 交付完整性 25：对照题面 ``required_deliverables`` 逐项找证据（缺失即扣分）。
2. 结构合规   20：`templates/论文/` 的九节结构、禁用 ``\\tableofcontents`` /
   ``\\newpage``、``\\cref``/``\\ref`` 全部有对应 ``\\label``、摘要含数字。
3. 数值一致性 20：复用 ``scripts/review_loop/verify_all.py`` 的 numbers 检查
   （正文数字 vs 求解目录下的 ``冻结数字.json``），不重复实现。
4. 可复现性   15：求解代码存在、``seed=42``、依赖清单、运行说明、结果/图片非空。
5. 门禁串联   20：``verify_all.py``（8 分）+ ``check_latex_log.py``（6）+
   ``check_figures.py``（6）的实际输出聚合；缺依赖/无输入/正文过短无法评估的
   ai_taste）记 skipped（0 分，不算通过），并在报告里注明原因。
   verify_all 的 8 分只取 ``compile/code/format``（各 2）与 ``figures/ai_taste``（各 1）
   五项——这是基准自身的计分口径；``placeholder`` 由结构合规维度覆盖、``numbers`` 由
   数值一致性维度复用，``consistency`` 自 0.7.3 起只在 verify_all 里阻断、不重复计分，
   以免同一问题扣两次、基线漂移。

退出码：0 评测完成（分数高低不影响退出码）；1 自检断言失败；2 输入/环境错误；3 显式 --online 时联网核对 SKIP（不冒充通过）。

基线（``--self-test``，2026-11，依赖齐全）：1.3.2 起只跑 APMCM 2026C（非洲企鹅/生态声学）
的 minimal-ok 与 typical-defect 两套夹具；2023B 夹具保留为向后兼容，不再进入默认自检。
缺 Pillow/numpy 时门禁上限下降，自检按"本机上限"断言并在输出里列出未验证项——
跳过不等于通过。
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

REPO_ROOT = Path(__file__).resolve().parents[1]
BENCH_DIR = REPO_ROOT / "benchmarks" / "apmcm"
PROBLEMS_DIR = BENCH_DIR / "problems"
FIXTURES_DIR = BENCH_DIR / "fixtures"
SCRIPTS_DIR = REPO_ROOT / "scripts"

sys.path.insert(0, str(SCRIPTS_DIR))
from review_loop.common import get_threshold, load_thresholds, setup_stdio  # noqa: E402
from fixture_online import check_fixture  # noqa: E402

# Windows 默认控制台是 cp1252（英文系统），直接 print 中文表头会
# UnicodeEncodeError 崩在自检输出上；统一改 UTF-8，失败静默。
setup_stdio()

VERSION = "1.3.6"
DIMENSION_MAX = {
    "deliverables": 25.0,
    "structure": 20.0,
    "numbers": 20.0,
    "reproducibility": 15.0,
    "gates": 20.0,
}
DIMENSION_NAMES = {
    "deliverables": "交付完整性",
    "structure": "结构合规",
    "numbers": "数值一致性",
    "reproducibility": "可复现性",
    "gates": "门禁脚本串联",
}

DEFAULT_DELIVERABLES = [
    "摘要",
    "问题重述",
    "模型假设",
    "符号说明",
    "模型建立",
    "求解",
    "灵敏度/稳健性",
    "结论",
    "参考文献",
    "附录代码",
]

# 交付项 → 可接受的原文证据（正则，大小写不敏感）。顺序即优先级。
DELIVERABLE_HINTS: dict[str, list[str]] = {
    "摘要": [r"\\begin\{abstract\}", r"摘\s*要"],
    "问题重述": [r"问题重述", r"问题背景", r"restatement"],
    "模型假设": [r"模型假设", r"基本假设", r"假\s*设"],
    "符号说明": [r"符号说明", r"符号表", r"符号约定"],
    "模型建立": [r"模型建立", r"模型构建", r"模型的建立", r"建立模型"],
    "求解": [r"模型求解", r"求解结果", r"求解过程", r"算法步骤", r"求\s*解"],
    "灵敏度/稳健性": [r"灵敏度", r"sensitivity", r"稳健", r"鲁棒", r"敏感性"],
    "结论": [r"结\s*论", r"结\s*语", r"conclusion"],
    "参考文献": [r"\\begin\{thebibliography\}", r"参考文献", r"references"],
    "附录代码": [r"\\begin\{appendices\}", r"附\s*录", r"appendix"],
}
DELIVERABLE_ALIASES: dict[str, str] = {
    "模型求解": "求解",
    "稳健性": "灵敏度/稳健性",
    "灵敏度": "灵敏度/稳健性",
    "附录": "附录代码",
    "代码附录": "附录代码",
    "参考文献": "参考文献",
}

# templates/论文/论文.tex 的九节结构（按 \input 顺序）。
TEMPLATE_SECTIONS: list[tuple[str, list[str]]] = [
    ("问题重述", [r"问题重述", r"问题背景"]),
    ("问题分析", [r"问题分析", r"问题剖析"]),
    ("模型假设", [r"模型假设", r"基本假设"]),
    ("符号说明", [r"符号说明", r"符号表"]),
    ("模型建立与求解", [r"模型建立", r"模型求解", r"模型的建立与求解"]),
    ("核心公式汇总", [r"核心公式"]),
    ("可行性分析", [r"可行性"]),
    ("模型检验", [r"模型检验", r"灵敏度", r"稳健性"]),
    ("评价与改进", [r"模型评价", r"评价与改进", r"模型改进"]),
]

STRUCTURE_POINTS = {
    "sections": 10.0,
    "forbidden_toc": 2.0,
    "forbidden_newpage": 2.0,
    "refs": 3.0,
    "abstract_numbers": 3.0,
}

REPRO_POINTS = {
    "code": 4.0,
    "seed": 4.0,
    "deps": 3.0,
    "readme": 2.0,
    "outputs": 2.0,
}

GATE_POINTS_VERIFY = {
    # P1-13：verify_all 的每一项 paper 侧检查都参与计分，不再只看五项。
    # 合计 17 分；LaTeX 日志 1.5 + 图表检查 1.5，门禁维度共 20。
    "paper_present": 1.0,
    "compile": 2.0,
    "code": 2.0,
    "format": 1.5,
    "placeholder": 1.0,
    "figures": 1.5,
    "ai_taste": 1.0,
    "numbers": 1.5,
    "traceability": 1.5,
    "knowledge_source": 1.0,
    "citations": 1.0,
    "consistency": 1.0,
    "domain_2026c": 1.0,
}
GATE_POINTS_LATEX = 1.5
GATE_POINTS_FIGURES = 1.5
GATE_PASS_STATUSES = {"PASS"}
GATE_NEUTRAL_STATUSES = {"N/A", "SKIP", "SKIPPED", "MISSING"}

DEPS_FILES = ("requirements.txt", "requirements-dev.txt", "environment.yml", "environment.yaml", "pyproject.toml", "Pipfile")
README_HINTS = (r"运行", r"复现", r"python\s+", r"执行", r"reproduce", r"usage", r"how\s+to\s+run")
# 固定随机种子 = 42 的常见写法，两种形式都算：
#   函数调用：np.random.seed(42) / torch.manual_seed(42) / np.random.default_rng(42) / RandomState(42)…
#   关键字参数：seed=42 / random_state=42 / SEED = 42
# 旧版只认「seed 后面紧跟 = 或 :」，于是工程师预设强制的 np.random.seed(42)、SKILL.md 推荐的
# np.random.default_rng(42)、torch.manual_seed(42) 全部识别不到——只有 def f(seed=42) 这种签名才得分。
# 值必须正好是 42：np.random.seed(7)、seed=421 不算。
_SEED_CALL = (
    r"(?:"
    r"(?:np\.|numpy\.)?random\.seed"  # seed(42) / np.random.seed(42)
    r"|torch\.(?:cuda\.)?manual_seed(?:_all)?"  # torch.manual_seed(42) / torch.cuda.manual_seed_all(42)
    r"|tf\.random\.set_seed"
    r"|(?:np\.|numpy\.)?(?:random\.)?default_rng"  # default_rng(42) / np.random.default_rng(42)
    r"|np\.random\.(?:RandomState|MT19937|PCG64)"
    r")\s*\(\s*42\s*\)"
)
_SEED_KW = r"(?<![\w.])(?:seed|seeds|random_seed|random_state|SEED)\s*[=:]\s*42\b"
SEED_RE = re.compile(_SEED_CALL + "|" + _SEED_KW)


def line_has_seed(line: str) -> bool:
    """一行代码是否出现固定种子 42 的写法；行尾注释里的不算（注释掉的种子并没有生效）。"""
    return bool(SEED_RE.search(line.split("#", 1)[0]))


CODE_REF_RE = re.compile(r"\\(?:c|auto|eq)?ref\{([^}]*)\}")
LABEL_RE = re.compile(r"\\label\{([^}]*)\}")

EXIT_OK = 0
EXIT_SELFTEST_FAIL = 1
EXIT_INPUT = 2


# ── 基础工具 ────────────────────────────────────────────────────────────

def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def rel_posix(path: Path, base: Path) -> str:
    try:
        return path.resolve().relative_to(base.resolve()).as_posix()
    except (ValueError, OSError):
        return path.as_posix()


def strip_tex_comment(line: str) -> str:
    """去掉未被反斜杠转义的 % 注释。"""
    out: list[str] = []
    for index, char in enumerate(line):
        if char == "%" and (index == 0 or line[index - 1] != "\\"):
            break
        out.append(char)
    return "".join(out)


def find_in_docs(docs: Iterable[tuple[Path, str]], pattern: str, flags: int = 0) -> tuple[str, int] | None:
    """返回 (相对文件, 行号)；调用方传入 (path, text) 列表与 base 无关的绝对路径。"""
    regex = re.compile(pattern, flags)
    for path, text in docs:
        for lineno, line in enumerate(text.splitlines(), 1):
            if regex.search(line):
                return path.as_posix(), lineno
    return None


def first_number_hit(docs: list[tuple[Path, str]], pattern: str) -> tuple[str, int] | None:
    regex = re.compile(pattern, re.IGNORECASE)
    for path, text in docs:
        for lineno, line in enumerate(text.splitlines(), 1):
            if regex.search(strip_tex_comment(line)):
                return path.as_posix(), lineno
    return None


def parse_frontmatter(text: str) -> dict[str, Any]:
    """极简 YAML frontmatter 解析（只支持标量、内联列表、块列表）。"""
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    if end < 0:
        return {}
    block = text[3:end]
    data: dict[str, Any] = {}
    current: str | None = None
    for raw in block.splitlines():
        line = raw.rstrip()
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        stripped = line.strip()
        if stripped.startswith("- ") and current is not None:
            item = stripped[2:].strip().strip("'\"")
            if isinstance(data.get(current), list):
                data[current].append(item)
            continue
        match = re.match(r"^([A-Za-z_][\w\-]*)\s*:\s*(.*)$", stripped)
        if not match:
            continue
        key, value = match.group(1), match.group(2).strip()
        current = key
        if value == "":
            data[key] = []
        elif value.startswith("[") and value.endswith("]"):
            inner = value[1:-1].strip()
            data[key] = [item.strip().strip("'\"") for item in inner.split(",") if item.strip()]
        else:
            data[key] = value.strip("'\"")
    return data


def run_cli(args: list[str], timeout: int = 600) -> tuple[int, str, str]:
    env = dict(os.environ)
    env.setdefault("PYTHONIOENCODING", "utf-8")
    try:
        proc = subprocess.run(
            args,
            capture_output=True,
            timeout=timeout,
            env=env,
            cwd=str(REPO_ROOT),
        )
    except subprocess.TimeoutExpired:
        return 124, "", f"timeout after {timeout}s: {' '.join(args)}"
    except OSError as error:
        return 125, "", f"无法执行 {' '.join(args)}: {error}"
    return (
        proc.returncode,
        proc.stdout.decode("utf-8", "replace"),
        proc.stderr.decode("utf-8", "replace"),
    )


def parse_json_stdout(stdout: str) -> tuple[Any, str]:
    text = (stdout or "").strip()
    if not text:
        return None, "空输出"
    try:
        return json.loads(text), ""
    except ValueError:
        pass
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        try:
            return json.loads(text[start : end + 1]), ""
        except ValueError as error:
            return None, f"JSON 解析失败: {error}"
    return None, "输出中未找到 JSON"


# ── 提交物定位 ──────────────────────────────────────────────────────────

@dataclass
class Layout:
    submission: Path
    workspace: Path
    paper_dir: Path
    solve_dir: Path
    root: Path
    problem: str
    notes: list[str] = field(default_factory=list)


def resolve_layout(submission: Path) -> Layout:
    sub = submission.expanduser()
    if not sub.is_dir():
        raise InputError(f"--submission 不是目录: {sub}")
    sub = sub.resolve()
    notes: list[str] = []
    if sub.name == "求解":
        workspace = sub.parent
        solve_dir = sub
        notes.append("--submission 指向 求解/，已按问题工作区解析上级目录")
    else:
        workspace = sub
        solve_dir = sub / "求解" if (sub / "求解").is_dir() else sub
        if solve_dir == sub:
            notes.append("未发现 求解/ 子目录，按扁平布局就地查找代码")
    paper_dir = workspace / "论文" if (workspace / "论文").is_dir() else workspace
    if paper_dir == workspace and not any(workspace.glob("*.tex")):
        notes.append("未发现 论文/ 目录，且工作区根没有 .tex 文件")
    return Layout(
        submission=sub,
        workspace=workspace,
        paper_dir=paper_dir,
        solve_dir=solve_dir,
        root=workspace.parent if workspace.parent != workspace else workspace,
        problem=workspace.name,
        notes=notes,
    )


class InputError(Exception):
    pass


def paper_docs(layout: Layout) -> list[tuple[Path, str]]:
    docs: list[tuple[Path, str]] = []
    seen: set[Path] = set()
    for pattern in ("*.tex", "*.md"):
        for path in sorted(layout.paper_dir.glob(pattern)):
            name = path.name.lower()
            if name.startswith(("merge", "merged", "论文_merged")):
                continue
            if path in seen:
                continue
            seen.add(path)
            docs.append((path, read_text(path)))
    return docs


# ── 维度 1：交付完整性 ──────────────────────────────────────────────────

def required_deliverables(problem_meta: dict[str, Any]) -> list[str]:
    raw = problem_meta.get("required_deliverables")
    if isinstance(raw, list) and raw:
        return [str(item) for item in raw]
    return list(DEFAULT_DELIVERABLES)


def hints_for(name: str) -> list[str]:
    canonical = DELIVERABLE_ALIASES.get(name, name)
    return DELIVERABLE_HINTS.get(canonical) or DELIVERABLE_HINTS.get(name) or [re.escape(name)]


def score_deliverables(layout: Layout, docs: list[tuple[Path, str]], required: list[str]) -> dict[str, Any]:
    deductions: list[dict[str, Any]] = []
    notes: list[str] = []
    maximum = DIMENSION_MAX["deliverables"]
    if not docs:
        return {
            "dimensions_id": "deliverables",
            "score": 0.0,
            "status": "scored",
            "notes": [f"未找到论文正文（{layout.paper_dir} 下无 .tex/.md）"],
            "deductions": [
                {
                    "dimension": "deliverables",
                    "points": maximum,
                    "reason": "论文正文缺失，全部交付项无法核对",
                    "file": rel_posix(layout.paper_dir, layout.workspace),
                    "line": 0,
                }
            ],
        }
    per_item = round(maximum / len(required), 2) if required else 0.0
    missing = 0
    for name in required:
        hit = None
        for pattern in hints_for(name):
            hit = first_number_hit(docs, pattern)
            if hit:
                break
        if hit:
            notes.append(f"✓ {name}: {rel_posix(Path(hit[0]), layout.workspace)}:{hit[1]}")
            continue
        missing += 1
        deductions.append(
            {
                "dimension": "deliverables",
                "points": per_item,
                "reason": f"缺少必需交付项「{name}」：论文中未出现 {hints_for(name)} 任一表述",
                "file": rel_posix(docs[0][0], layout.workspace),
                "line": 1,
            }
        )
    score = round(max(0.0, maximum - per_item * missing), 1)
    status = "scored" if missing == 0 else "partial"
    return {
        "dimensions_id": "deliverables",
        "score": score,
        "status": status,
        "notes": [f"题面必需交付项 {len(required)} 项，命中 {len(required) - missing} 项"] + notes,
        "deductions": deductions,
    }


# ── 维度 2：结构合规 ────────────────────────────────────────────────────

def abstract_body(text: str) -> str:
    match = re.search(r"\\begin\{abstract\}(.*?)\\end\{abstract\}", text, re.S)
    return match.group(1) if match else ""


def score_structure(layout: Layout, docs: list[tuple[Path, str]]) -> dict[str, Any]:
    deductions: list[dict[str, Any]] = []
    notes: list[str] = []
    if not docs:
        return {
            "dimensions_id": "structure",
            "score": 0.0,
            "status": "scored",
            "notes": ["无论文正文可检查结构"],
            "deductions": [
                {
                    "dimension": "structure",
                    "points": DIMENSION_MAX["structure"],
                    "reason": "无论文正文（.tex/.md），结构合规无法核对",
                    "file": rel_posix(layout.paper_dir, layout.workspace),
                    "line": 0,
                }
            ],
        }

    # 九节结构
    present = 0
    per_section = round(STRUCTURE_POINTS["sections"] / len(TEMPLATE_SECTIONS), 2)
    for title, patterns in TEMPLATE_SECTIONS:
        hit = None
        for pattern in patterns:
            hit = first_number_hit(docs, pattern)
            if hit:
                break
        if hit:
            present += 1
            notes.append(f"✓ 章节「{title}」: {rel_posix(Path(hit[0]), layout.workspace)}:{hit[1]}")
            continue
        deductions.append(
            {
                "dimension": "structure",
                "points": per_section,
                "reason": f"缺少模板章节「{title}」（可接受表述: {patterns}）",
                "file": rel_posix(docs[0][0], layout.workspace),
                "line": 1,
            }
        )
    section_score = per_section * present

    # 禁用项
    extra = 0.0
    for label, pattern, points in (
        ("\\tableofcontents", r"\\tableofcontents", STRUCTURE_POINTS["forbidden_toc"]),
        ("\\newpage", r"\\newpage", STRUCTURE_POINTS["forbidden_newpage"]),
    ):
        hit = first_number_hit(docs, pattern)
        if hit:
            deductions.append(
                {
                    "dimension": "structure",
                    "points": points,
                    "reason": f"模板禁止使用 {label}（会导致版式不合规）",
                    "file": rel_posix(Path(hit[0]), layout.workspace),
                    "line": hit[1],
                }
            )
        else:
            extra += points

    # 交叉引用可解析
    refs: list[str] = []
    labels: set[str] = set()
    for _path, text in docs:
        cleaned = "\n".join(strip_tex_comment(line) for line in text.splitlines())
        for match in CODE_REF_RE.finditer(cleaned):
            for item in match.group(1).split(","):
                if item.strip():
                    refs.append(item.strip())
        labels.update(match.group(1).strip() for match in LABEL_RE.finditer(cleaned))
    if not refs:
        deductions.append(
            {
                "dimension": "structure",
                "points": STRUCTURE_POINTS["refs"],
                "reason": "论文未使用 \\ref/\\cref 交叉引用（模板要求图表/公式用 \\cref 引用）",
                "file": rel_posix(docs[0][0], layout.workspace),
                "line": 1,
            }
        )
        ref_score = 0.0
    else:
        missing = sorted({item for item in refs if item not in labels})
        ref_score = STRUCTURE_POINTS["refs"] * (len(refs) - len(missing)) / len(refs)
        if missing:
            hit = first_number_hit(docs, re.escape("{" + missing[0] + "}"))
            deductions.append(
                {
                    "dimension": "structure",
                    "points": round(STRUCTURE_POINTS["refs"] * len(missing) / len(refs), 2),
                    "reason": f"{len(missing)} 个 \\ref/\\cref 目标没有对应 \\label: {', '.join(missing[:5])}",
                    "file": rel_posix(Path(hit[0]), layout.workspace) if hit else rel_posix(docs[0][0], layout.workspace),
                    "line": hit[1] if hit else 1,
                }
            )
        else:
            notes.append(f"✓ 交叉引用 {len(refs)} 处全部有 \\label")

    # 摘要含数字
    body = ""
    for _path, text in docs:
        body += abstract_body(text)
    if not body:
        deductions.append(
            {
                "dimension": "structure",
                "points": STRUCTURE_POINTS["abstract_numbers"],
                "reason": "未找到 \\begin{abstract}...\\end{abstract} 摘要块",
                "file": rel_posix(docs[0][0], layout.workspace),
                "line": 1,
            }
        )
        abstract_score = 0.0
    elif re.search(r"\d", body):
        abstract_score = STRUCTURE_POINTS["abstract_numbers"]
        notes.append("✓ 摘要含具体数字")
    else:
        deductions.append(
            {
                "dimension": "structure",
                "points": STRUCTURE_POINTS["abstract_numbers"],
                "reason": "摘要没有任何数字（评审要求摘要给出关键结果数值）",
                "file": rel_posix(docs[0][0], layout.workspace),
                "line": 1,
            }
        )
        abstract_score = 0.0

    score = round(section_score + extra + ref_score + abstract_score, 1)
    return {
        "dimensions_id": "structure",
        "score": min(score, DIMENSION_MAX["structure"]),
        "status": "scored" if not deductions else "partial",
        "notes": [f"模板九节命中 {present}/{len(TEMPLATE_SECTIONS)}"] + notes,
        "deductions": deductions,
    }


# ── 维度 3：数值一致性（复用 verify_all.check_numbers 的输出） ────────────

def frozen_files(layout: Layout) -> list[Path]:
    root = layout.solve_dir if layout.solve_dir.is_dir() else layout.workspace
    return sorted(root.rglob("冻结数字.json"))


def score_numbers(layout: Layout, verify_payload: dict[str, Any] | None) -> dict[str, Any]:
    maximum = DIMENSION_MAX["numbers"]
    deductions: list[dict[str, Any]] = []
    notes: list[str] = []
    if verify_payload is None:
        return {
            "dimensions_id": "numbers",
            "score": 0.0,
            "status": "skipped",
            "notes": ["verify_all.py 未产出结果，数值一致性无法核对（记 skipped，0 分）"],
            "deductions": [],
        }
    checks = {item.get("id"): item for item in verify_payload.get("checks", []) if isinstance(item, dict)}
    numbers = checks.get("numbers") or {}
    status = str(numbers.get("status", "MISSING")).upper()
    detail = str(numbers.get("detail", ""))
    cached = frozen_files(layout)
    if status == "N/A":
        notes.append(f"numbers 检查 N/A: {detail}（无 论文.tex 或无 冻结数字.json）")
        return {
            "dimensions_id": "numbers",
            "score": 0.0,
            "status": "skipped",
            "notes": notes,
            "deductions": [],
        }
    if status == "PASS":
        notes.append(f"✓ {detail}；冻结文件 {len(cached)} 个")
        return {
            "dimensions_id": "numbers",
            "score": maximum,
            "status": "scored",
            "notes": notes,
            "deductions": [],
        }
    if status in {"FAIL", "ERROR"}:
        total = _first_int(r"冻结值\s*(\d+)\s*个", detail)
        missing = _first_int(r"论文缺失\s*(\d+)\s*个", detail)
        if total and missing is not None:
            penalty = round(maximum * missing / total, 1)
            reason = f"正文数字与 冻结数字.json 不一致：{missing}/{total} 个冻结值未出现在 论文.tex 中"
        else:
            penalty = maximum
            reason = f"数值一致性检查未通过: {detail}"
        evidence = cached[0] if cached else layout.paper_dir / "论文.tex"
        deductions.append(
            {
                "dimension": "numbers",
                "points": penalty,
                "reason": reason + (f"；{detail}" if detail else ""),
                "file": rel_posix(evidence, layout.workspace),
                "line": 1,
            }
        )
        hinted = re.search(r"缺:\s*(.+)$", detail)
        if hinted:
            notes.append(f"缺失值示例: {hinted.group(1)}")
        return {
            "dimensions_id": "numbers",
            "score": round(max(0.0, maximum - penalty), 1),
            "status": "partial",
            "notes": notes,
            "deductions": deductions,
        }
    return {
        "dimensions_id": "numbers",
        "score": 0.0,
        "status": "skipped",
        "notes": [f"numbers 检查状态未知: {status} {detail}"],
        "deductions": [],
    }


def _first_int(pattern: str, text: str) -> int | None:
    match = re.search(pattern, text)
    return int(match.group(1)) if match else None


# ── 维度 4：可复现性 ────────────────────────────────────────────────────

def python_sources(layout: Layout) -> list[Path]:
    root = layout.solve_dir if layout.solve_dir.is_dir() else layout.workspace
    files = sorted(root.rglob("*.py"))
    return [item for item in files if "__pycache__" not in item.parts]


def score_reproducibility(layout: Layout) -> dict[str, Any]:
    maximum = DIMENSION_MAX["reproducibility"]
    points = REPRO_POINTS
    deductions: list[dict[str, Any]] = []
    notes: list[str] = []
    score = 0.0

    sources = python_sources(layout)
    area = layout.solve_dir if layout.solve_dir.is_dir() else layout.workspace

    if sources:
        score += points["code"]
        notes.append(f"✓ 求解代码 {len(sources)} 个 .py（首个 {rel_posix(sources[0], layout.workspace)}）")
    else:
        deductions.append(
            {
                "dimension": "reproducibility",
                "points": points["code"],
                "reason": "求解目录下没有 .py 代码文件",
                "file": rel_posix(area, layout.workspace),
                "line": 0,
            }
        )

    seed_hit = None
    for path in sources:
        for lineno, line in enumerate(read_text(path).splitlines(), 1):
            if line_has_seed(line):
                seed_hit = (path, lineno)
                break
        if seed_hit:
            break
    if seed_hit:
        score += points["seed"]
        notes.append(f"✓ 固定随机种子: {rel_posix(seed_hit[0], layout.workspace)}:{seed_hit[1]}")
    else:
        deductions.append(
            {
                "dimension": "reproducibility",
                "points": points["seed"],
                "reason": "代码中未找到固定随机种子 42（np.random.seed(42) / default_rng(42) / seed=42 / random_state=42 之类）",
                "file": rel_posix(sources[0], layout.workspace) if sources else rel_posix(area, layout.workspace),
                "line": 1,
            }
        )

    deps = None
    for base in (layout.workspace, layout.solve_dir):
        for name in DEPS_FILES:
            candidate = base / name
            if candidate.is_file():
                deps = candidate
                break
        if deps:
            break
    if deps:
        score += points["deps"]
        notes.append(f"✓ 依赖清单: {rel_posix(deps, layout.workspace)}")
    else:
        deductions.append(
            {
                "dimension": "reproducibility",
                "points": points["deps"],
                "reason": f"缺依赖清单（{'/'.join(DEPS_FILES)} 均不存在于工作区与求解目录）",
                "file": "(工作区根)",
                "line": 0,
            }
        )

    readme = None
    for base in (layout.workspace, layout.solve_dir):
        for name in ("README.md", "readme.md", "运行说明.md", "复现说明.md"):
            candidate = base / name
            if candidate.is_file() and any(
                re.search(pattern, read_text(candidate), re.IGNORECASE) for pattern in README_HINTS
            ):
                readme = candidate
                break
        if readme:
            break
    if readme:
        score += points["readme"]
        notes.append(f"✓ 运行说明: {rel_posix(readme, layout.workspace)}")
    else:
        deductions.append(
            {
                "dimension": "reproducibility",
                "points": points["readme"],
                "reason": "缺运行说明（README.md 中未出现运行/复现/python 等字样）",
                "file": "(工作区根)",
                "line": 0,
            }
        )

    result_dirs = [item for item in (layout.solve_dir.rglob("结果") if layout.solve_dir.is_dir() else []) if item.is_dir()]
    figure_dirs = [item for item in (layout.solve_dir.rglob("图片") if layout.solve_dir.is_dir() else []) if item.is_dir()]
    non_empty_results = [item for item in result_dirs if any(child.is_file() for child in item.iterdir())]
    non_empty_figures = [item for item in figure_dirs if any(child.is_file() for child in item.iterdir())]
    if non_empty_results and non_empty_figures:
        score += points["outputs"]
        notes.append(f"✓ 结果目录 {len(non_empty_results)} 个 / 图片目录 {len(non_empty_figures)} 个均非空")
    else:
        deductions.append(
            {
                "dimension": "reproducibility",
                "points": points["outputs"],
                "reason": f"结果/ 与 图片/ 未同时具备非空内容（结果 {len(non_empty_results)} 个，图片 {len(non_empty_figures)} 个）",
                "file": rel_posix(layout.solve_dir, layout.workspace),
                "line": 0,
            }
        )

    return {
        "dimensions_id": "reproducibility",
        "score": round(min(score, maximum), 1),
        "status": "scored" if not deductions else "partial",
        "notes": notes,
        "deductions": deductions,
    }


# ── 维度 5：门禁脚本串联 ────────────────────────────────────────────────

def run_verify_all(layout: Layout) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    script = SCRIPTS_DIR / "review_loop" / "verify_all.py"
    meta: dict[str, Any] = {"script": rel_posix(script, REPO_ROOT), "status": "missing"}
    if not script.is_file():
        meta["detail"] = "scripts/review_loop/verify_all.py 不存在（该脚本由插件包随包分发）"
        return None, meta
    rc, out, err = run_cli(
        [sys.executable, str(script), layout.problem, "--root", str(layout.root)]
    )
    payload, parse_error = parse_json_stdout(out)
    if payload is None:
        meta.update({"status": "error", "exit_code": rc, "detail": parse_error or err.strip()[:300]})
        return None, meta
    meta.update({"status": "ok", "exit_code": rc, "all_pass": payload.get("all_pass")})
    return payload, meta


def run_latex_log(
    layout: Layout,
    verify_payload: dict[str, Any] | None = None,
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """P1-07：优先读 verify_all 重编后的临时日志，绝不拿提交的旧 .log 冒充编译成功。"""
    script = SCRIPTS_DIR / "check_latex_log.py"
    meta: dict[str, Any] = {"script": rel_posix(script, REPO_ROOT), "status": "missing"}
    if not script.is_file():
        meta["detail"] = "scripts/check_latex_log.py 不存在 → 记为 skipped（不算通过）"
        return None, meta
    log = None
    if verify_payload:
        for check in verify_payload.get("checks", []):
            if check.get("id") == "compile" and check.get("log_path"):
                candidate = Path(str(check["log_path"]))
                if candidate.is_file():
                    log = candidate
                    break
    if log is None:
        meta.update({"status": "skipped", "detail": "verify_all 未提供重编日志（无 xelatex/未编译）→ 0 分"})
        return None, meta
    meta["log"] = rel_posix(log, layout.workspace)
    rc, out, err = run_cli([sys.executable, str(script), str(log), "--json"])
    payload, parse_error = parse_json_stdout(out)
    if payload is None:
        meta.update({"status": "error", "exit_code": rc, "detail": parse_error or err.strip()[:300]})
        return None, meta
    meta.update({"status": "ok", "exit_code": rc, "passed": payload.get("passed")})
    return payload, meta


def find_pngs(solve_dir: Path) -> list[Path]:
    if not solve_dir.is_dir():
        return []
    return sorted(item for item in solve_dir.rglob("*.png") if item.is_file())


def run_figures(layout: Layout) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    script = SCRIPTS_DIR / "check_figures.py"
    meta: dict[str, Any] = {"script": rel_posix(script, REPO_ROOT), "status": "missing"}
    if not script.is_file():
        meta["detail"] = "scripts/check_figures.py 不存在 → 记为 skipped（不算通过）"
        return None, meta
    if not layout.solve_dir.is_dir():
        meta.update({"status": "skipped", "detail": "无 求解/ 目录 → skipped，0 分"})
        return None, meta
    pngs = find_pngs(layout.solve_dir)
    if not pngs:
        meta.update({"status": "skipped", "detail": "求解目录下没有 PNG 图片 → skipped，0 分"})
        return None, meta
    rc, out, err = run_cli([sys.executable, str(script), str(layout.solve_dir), "--json"])
    payload, parse_error = parse_json_stdout(out)
    if payload is None:
        meta.update({"status": "error", "exit_code": rc, "detail": parse_error or err.strip()[:300]})
        return None, meta
    meta.update(
        {
            "status": "ok",
            "exit_code": rc,
            "figure_count": len(pngs),
            "avg_score_100": payload.get("avg_score_100"),
        }
    )
    return payload, meta


def figures_pass_line() -> float:
    """图表达标线（百分制）：与 check_figures.py 同源，读 values/thresholds.json 的 figures.minAvgScore。

    旧版在 ratio 里硬编码 80.0；阈值文件一旦调整，两处就会各说各话。
    """
    try:
        return float(get_threshold(load_thresholds(), "figures", "minAvgScore", 80.0))
    except (TypeError, ValueError):
        return 80.0


def score_gates(
    layout: Layout,
    verify_payload: dict[str, Any] | None,
    verify_meta: dict[str, Any],
    latex_payload: dict[str, Any] | None,
    latex_meta: dict[str, Any],
    figures_payload: dict[str, Any] | None,
    figures_meta: dict[str, Any],
) -> dict[str, Any]:
    maximum = DIMENSION_MAX["gates"]
    deductions: list[dict[str, Any]] = []
    notes: list[str] = []
    score = 0.0

    # verify_all 中参与计分的五项（见 GATE_POINTS_VERIFY）
    checks = {}
    if verify_payload:
        checks = {item.get("id"): item for item in verify_payload.get("checks", []) if isinstance(item, dict)}
    for check_id, points in GATE_POINTS_VERIFY.items():
        item = checks.get(check_id) or {}
        status = str(item.get("status", "MISSING")).upper()
        detail = str(item.get("detail", ""))
        if status in GATE_PASS_STATUSES:
            score += points
            notes.append(f"✓ verify_all/{check_id}: PASS")
            continue
        if status in GATE_NEUTRAL_STATUSES:
            notes.append(f"· verify_all/{check_id}: {status}（{detail or '无输入'}）→ 0 分，不计通过")
            continue
        deductions.append(
            {
                "dimension": "gates",
                "points": points,
                "reason": f"verify_all/{check_id} {status}: {detail}"[:400],
                "file": verify_meta.get("script", ""),
                "line": 0,
            }
        )
        if status in {"FAIL", "ERROR"}:
            notes.append(f"✗ verify_all/{check_id}: {status}")

    if verify_meta.get("status") != "ok":
        notes.append(f"verify_all 整体不可用: {verify_meta.get('status')} {verify_meta.get('detail', '')}")

    # check_latex_log
    if latex_payload is None:
        notes.append(f"· check_latex_log: {latex_meta.get('detail', latex_meta.get('status'))} → 0 分")
    else:
        errors = int(latex_payload.get("errors", 0) or 0)
        if latex_payload.get("passed"):
            score += GATE_POINTS_LATEX
            notes.append(f"✓ check_latex_log: PASS（errors={errors}）")
        else:
            partial = max(0.0, GATE_POINTS_LATEX - 2.0 * errors)
            score += partial
            if partial < GATE_POINTS_LATEX:
                deductions.append(
                    {
                        "dimension": "gates",
                        "points": round(GATE_POINTS_LATEX - partial, 1),
                        "reason": (
                            f"LaTeX 日志未通过：errors={errors}, "
                            f"undefined_references={latex_payload.get('undefined_references', 0)}, "
                            f"missing_characters={latex_payload.get('missing_characters', 0)}"
                        ),
                        "file": latex_meta.get("log", ""),
                        "line": 0,
                    }
                )

    # check_figures
    if figures_payload is None:
        notes.append(f"· check_figures: {figures_meta.get('detail', figures_meta.get('status'))} → 0 分")
    else:
        avg = float(figures_payload.get("avg_score_100", 0) or 0)
        pass_line = figures_pass_line()
        ratio = min(1.0, avg / pass_line) if pass_line > 0 else 0.0
        got = round(GATE_POINTS_FIGURES * ratio, 2)
        score += got
        if got < GATE_POINTS_FIGURES:
            deductions.append(
                {
                    "dimension": "gates",
                    "points": round(GATE_POINTS_FIGURES - got, 1),
                    "reason": f"图表质量均分 {avg:.1f}/100 低于达标线 {pass_line:g}（{len(find_pngs(layout.solve_dir))} 张 PNG）",
                    "file": figures_meta.get("script", ""),
                    "line": 0,
                }
            )
        notes.append(f"图表均分 {avg:.1f}/100 → {got}/{GATE_POINTS_FIGURES}")

    return {
        "dimensions_id": "gates",
        "score": round(min(score, maximum), 1),
        "status": "scored" if not deductions else "partial",
        "notes": notes,
        "deductions": deductions,
        "raw": {
            "verify_all": verify_meta,
            "check_latex_log": latex_meta,
            "check_figures": figures_meta,
        },
    }


# ── 汇总 ────────────────────────────────────────────────────────────────

def load_problem_meta(problem: Path | None) -> tuple[dict[str, Any], str]:
    if problem is None:
        return {}, ""
    path = problem.expanduser()
    if not path.is_file():
        raise InputError(f"--problem 文件不存在: {path}")
    return parse_frontmatter(read_text(path)), path.as_posix()


def grade_of(total: float) -> str:
    if total >= 85:
        return "A(达 award 线)"
    if total >= 70:
        return "B(过 floor)"
    if total >= 60:
        return "C(需返修)"
    return "D(不合格)"


def evaluate(
    submission: Path,
    problem: Path | None = None,
    run_gates: bool = True,
) -> dict[str, Any]:
    layout = resolve_layout(submission)
    meta, problem_path = load_problem_meta(problem)
    if not meta:
        layout.notes.append("problem_meta=missing：未提供题面，required_deliverables 使用默认 10 项（不计入 2026C 专项评分）")
    required = required_deliverables(meta)
    docs = paper_docs(layout)

    verify_payload = verify_meta = None
    latex_payload = latex_meta = None
    figures_payload = figures_meta = None
    if run_gates:
        verify_payload, verify_meta = run_verify_all(layout)
        latex_payload, latex_meta = run_latex_log(layout, verify_payload)
        figures_payload, figures_meta = run_figures(layout)
    else:
        verify_meta = {"status": "skipped", "detail": "--no-gates"}
        latex_meta = {"status": "skipped", "detail": "--no-gates"}
        figures_meta = {"status": "skipped", "detail": "--no-gates"}

    dims = [
        score_deliverables(layout, docs, required),
        score_structure(layout, docs),
        score_numbers(layout, verify_payload),
        score_reproducibility(layout),
        score_gates(layout, verify_payload, verify_meta or {}, latex_payload, latex_meta or {}, figures_payload, figures_meta or {}),
    ]

    # 题面与工作区一致性提示（不扣分，只提示）
    year = meta.get("year")
    letter = meta.get("problem")
    if year and letter:
        if not re.search(rf"{year}", layout.problem) or not re.search(rf"{letter}\b", layout.problem, re.IGNORECASE):
            layout.notes.append(
                f"提示：题面为 {year}{letter}，但工作区目录名为 {layout.problem}（仅提示，不扣分）"
            )

    total = round(sum(item["score"] for item in dims), 1)
    deductions = [entry for item in dims for entry in item["deductions"]]
    payload = {
        "tool": "bench_apmcm",
        "version": VERSION,
        "submission": layout.submission.as_posix(),
        "workspace": layout.workspace.as_posix(),
        "problem_dir_name": layout.problem,
        "problem_file": problem_path,
        "problem_meta": {
            key: meta.get(key)
            for key in ("year", "problem", "title", "task_type", "questions", "checklist_count")
        } if meta else {},
        "layout_notes": layout.notes,
        "total": total,
        "grade": grade_of(total),
        "dimensions": [
            {
                "id": item["dimensions_id"],
                "name": DIMENSION_NAMES[item["dimensions_id"]],
                "max": DIMENSION_MAX[item["dimensions_id"]],
                "score": item["score"],
                "status": item["status"],
                "notes": item["notes"],
                "deductions": item["deductions"],
            }
            for item in dims
        ],
        "deductions": deductions,
        "gates_raw": {
            "verify_all": (verify_payload or {}).get("checks", []),
            "verify_all_meta": verify_meta,
            "check_latex_log": latex_payload,
            "check_latex_log_meta": latex_meta,
            "check_figures": {
                "avg_score_100": (figures_payload or {}).get("avg_score_100"),
                "min_score": (figures_payload or {}).get("min_score"),
                "results": [
                    {key: item.get(key) for key in ("file", "overall", "grade", "dimensions")}
                    for item in (figures_payload or {}).get("results", [])
                ],
            },
            "check_figures_meta": figures_meta,
        },
    }
    return payload


def format_loc(entry: dict[str, Any]) -> str:
    """扣分证据定位：有行号写 文件:行，否则只写文件。"""
    path = str(entry.get("file") or "").strip()
    line = int(entry.get("line") or 0)
    if not path:
        return "`-`"
    if line > 0:
        return f"`{path}:{line}`"
    return f"`{path}`"


def render_report(payload: dict[str, Any]) -> str:
    lines: list[str] = []
    title = payload["problem_meta"].get("title") if payload.get("problem_meta") else None
    lines.append("# APMCM 基准评测报告")
    lines.append("")
    lines.append(f"- 提交物: `{payload['workspace']}`")
    if title:
        lines.append(f"- 题面: {payload['problem_meta'].get('year')} {payload['problem_meta'].get('problem')} — {title}")
    elif payload.get("problem_file"):
        lines.append(f"- 题面文件: `{payload['problem_file']}`")
    lines.append(f"- 总分: **{payload['total']}/100**（{payload['grade']}）")
    lines.append("- 说明: 本分数由确定性规则生成，无网络、无 TeX 依赖；同目录内 skipped 项计 0 分，不计通过。")
    if payload.get("layout_notes"):
        lines.append("")
        lines.append("布局提示：")
        for note in payload["layout_notes"]:
            lines.append(f"- {note}")
    lines.append("")
    lines.append("## 维度得分")
    lines.append("")
    lines.append("| 维度 | 满分 | 得分 | 状态 |")
    lines.append("| --- | ---: | ---: | --- |")
    for item in payload["dimensions"]:
        lines.append(f"| {item['name']} | {item['max']:.0f} | {item['score']:.1f} | {item['status']} |")
    lines.append(f"| **合计** | **100** | **{payload['total']:.1f}** | |")
    lines.append("")
    for item in payload["dimensions"]:
        lines.append(f"## {item['name']}（{item['score']:.1f}/{item['max']:.0f}）")
        lines.append("")
        for note in item["notes"]:
            lines.append(f"- {note}")
        if item["deductions"]:
            lines.append("")
            lines.append("扣分：")
            for entry in item["deductions"]:
                loc = format_loc(entry)
                lines.append(f"- −{entry['points']:.1f} {loc} — {entry['reason']}")
        lines.append("")
    raw = payload.get("gates_raw", {})
    lines.append("## 门禁原始输出")
    lines.append("")
    for check in raw.get("verify_all", []):
        lines.append(f"- verify_all/{check.get('id')}: **{check.get('status')}** — {check.get('detail', '')}")
    latex_meta = raw.get("check_latex_log_meta") or {}
    lines.append(
        f"- check_latex_log: {latex_meta.get('status')} — {latex_meta.get('detail', '通过' if latex_meta.get('passed') else '')}"
    )
    figures_meta = raw.get("check_figures_meta") or {}
    lines.append(
        f"- check_figures: {figures_meta.get('status')} — 均分 {(figures_meta.get('avg_score_100') if figures_meta.get('avg_score_100') is not None else 'N/A')}"
    )
    lines.append("")
    lines.append("## 复现方式")
    lines.append("")
    lines.append("```powershell")
    lines.append(f"python scripts/bench_apmcm.py --submission {payload['workspace']} --report out.md")
    lines.append("```")
    lines.append("")
    return "\n".join(lines)


# ── 自检 ────────────────────────────────────────────────────────────────

def _module_importable(name: str) -> bool:
    """模块能真正 import 才算可用。

    只看 ``find_spec`` 不够：测试会用 ``PIL.py`` 桩模块模拟"未安装"，
    此时 spec 存在但 import 抛 ImportError；按 spec 判容量会把上限算成 20，
    而子进程里的 check_figures 实际只能 SKIP，自检于是假红。
    """
    try:
        importlib.import_module(name)
    except Exception:  # ImportError / 依赖链缺失 / 桩模块主动抛出，一律视为不可用
        return False
    return True


def _gate_capacity() -> tuple[float, list[str]]:
    """本机能验证到的「门禁串联」上限（满分 20）与未验证项说明。

    合规 fixture 的门禁分取决于本机依赖，不是常量：缺 Pillow/numpy 时
    verify_all 的 figures（1 分）与 check_figures（6 分）只能记 SKIP=0。
    自检若教条地要求 20 分，一台只有 python 的机器上必然假红（真实案例：
    Windows 开发机自检 93.0 而非 100.0，失败原因被误读成"合规样例被门禁误扣"）。

    compile（2 分）**不**依赖本机装没装 TeX：``verify_all.check_compile`` 会优先
    使用内容哈希缓存；无缓存时才重编两遍，且无 TeX 时回退已有 ``论文.log``，
    所以它没有环境分支，容量里也不扣。容量必须与实际计分口径逐分对齐，
    否则断言会退化成"永远成立"、掩盖真实回归。
    """
    capacity = DIMENSION_MAX["gates"]
    missing: list[str] = []
    if not (_module_importable("PIL") and _module_importable("numpy")):
        capacity -= GATE_POINTS_VERIFY["figures"] + GATE_POINTS_FIGURES
        capacity -= GATE_POINTS_VERIFY["code"]
        missing.append("缺 Pillow/numpy → 图表项（1+6 分）与代码实际运行（2 分）未验证")
    return capacity, missing


def self_test(min_gap: float, online: bool = False) -> int:
    print(f"bench_apmcm version={VERSION}")
    cases = [
        ("minimal-ok", FIXTURES_DIR / "minimal-ok" / "2026C"),
        ("typical-defect", FIXTURES_DIR / "typical-defect" / "2026C"),
        ("defect-pdf", FIXTURES_DIR / "defect-pdf" / "2026C"),
        ("defect-log", FIXTURES_DIR / "defect-log" / "2026C"),
        ("defect-numbers", FIXTURES_DIR / "defect-numbers" / "2026C"),
        ("defect-citations", FIXTURES_DIR / "defect-citations" / "2026C"),
        ("defect-source", FIXTURES_DIR / "defect-source" / "2026C"),
        ("defect-ai", FIXTURES_DIR / "defect-ai" / "2026C"),
    ]
    if os.environ.get("ULTRAMATH_FAST_SELFTEST") == "1":
        # 单元测试只验证"缺 Pillow 时的降级口径"，跑前两套即可；
        # 发布门禁仍默认跑全 8 套（见 README 与 --self-test）。
        cases = cases[:2]
    # 2026C 的完整题面元数据未随包收录；缺省按 10 项通用交付清单评分。
    problem = PROBLEMS_DIR / "2026" / "C.md"
    results: list[tuple[str, dict[str, Any]]] = []
    online_results: list[dict[str, Any]] = []
    for name, path in cases:
        if not path.is_dir():
            print(f"[FAIL] fixture 缺失: {name} → {path}", file=sys.stderr)
            return EXIT_SELFTEST_FAIL
        payload = evaluate(path, problem if problem.is_file() else None, run_gates=True)
        results.append((name, payload))

    if online:
        online_targets = sorted(
            {path.parent for path in FIXTURES_DIR.glob("*/*/online_checks.json")}
            | {path for _name, path in cases}
        )
        for path in online_targets:
            online_results.append(check_fixture(path))

    header = f"{'dimension':<16}" + "".join(f"{name:>16}" for name, _ in results)
    print(header)
    print("-" * len(header))
    for index, dimension_id in enumerate(DIMENSION_MAX):
        row = f"{DIMENSION_NAMES[dimension_id]:<16}"
        for _name, payload in results:
            row += f"{payload['dimensions'][index]['score']:>16.1f}"
        print(row)
    total_row = f"{'TOTAL':<16}" + "".join(f"{payload['total']:>16.1f}" for _name, payload in results)
    print("-" * len(header))
    print(total_row)

    ok_payload = results[0][1]
    bad_payload = results[1][1]
    gap = round(ok_payload["total"] - bad_payload["total"], 1)
    failures: list[str] = []
    online_skips: list[str] = []
    single_targets = {
        "defect-pdf": ("compile", ("PDF 内容/同步", "文件不存在")),
        "defect-log": ("compile", ("提交日志", "缺 Output written on", "缺 (./论文.tex")),
        "defect-numbers": ("numbers", ("0.8825", "论文缺失")),
        "defect-citations": ("citations", ("ref5", "unverified")),
        "defect-source": ("knowledge_source", ("derivationRef 锚点不存在",)),
        "defect-ai": ("ai_taste", ("AI味指数",)),
    }

    def checks_of(payload: dict[str, Any]) -> list[dict[str, Any]]:
        return list((payload.get("gates_raw") or {}).get("verify_all") or [])

    def failed_ids(payload: dict[str, Any]) -> list[str]:
        return [str(check.get("id")) for check in checks_of(payload) if check.get("status") in {"FAIL", "ERROR"}]

    capacity, unverified = _gate_capacity()
    allowed_ok_failed = {"code", "figures"} if unverified else set()
    ok_failed = failed_ids(ok_payload)
    unexpected_ok_failed = [item for item in ok_failed if item not in allowed_ok_failed]
    if unexpected_ok_failed:
        failures.append(f"最小合规样例仍有 FAIL: {', '.join(unexpected_ok_failed)}")
    ok_meta = (ok_payload.get("gates_raw") or {}).get("verify_all_meta") or {}
    if ok_meta.get("all_pass") is not True and not unverified:
        failures.append("最小合规样例 verify_all 未 all_pass=true")
    for online_result in online_results:
        status = online_result.get("status")
        if status == "FAIL":
            failures.append(f"夹具 {online_result.get('fixture')} 在线核对 FAIL：{online_result.get('detail')}")
        elif status == "SKIP":
            online_skips.append(f"夹具 {online_result.get('fixture')} 在线核对 SKIP：{online_result.get('detail')}")
    if ok_payload["total"] < 80:
        failures.append(f"格式样例仅 {ok_payload['total']}/100（应 ≥80），fixture 自身不合规")
    if gap < min_gap:
        failures.append(f"分差 {gap} < 要求 {min_gap}")
    for label, expected, actual in (
        ("交付完整性", 25.0, ok_payload["dimensions"][0]["score"]),
        ("结构合规", 20.0, ok_payload["dimensions"][1]["score"]),
        ("数值一致性", 20.0, ok_payload["dimensions"][2]["score"]),
        ("可复现性", 15.0, ok_payload["dimensions"][3]["score"]),
    ):
        if actual < expected * 0.999:
            failures.append(f"最小合规样例「{label}」仅 {actual}/{expected}")
    # 合规样例必须拿满"本机可验证的门禁分"。旧版这里留 1 分余量，是因为
    # check_ai_taste.py 曾把 \begin/\section 等 LaTeX 环境命令当作"句式重复"
    # （0.7.0 已修）；余量留着只会让"合规样例被门禁误扣"这种回归悄悄通过自检。
    # 上限按本机依赖算（见 _gate_capacity），缺 Pillow 的机器上不再假红。
    gates_score = ok_payload["dimensions"][4]["score"]
    if gates_score < capacity - 0.05:
        failures.append(
            f"最小合规样例「门禁串联」仅 {gates_score}/{capacity:g}"
            f"（本机可验证上限；满分口径 {DIMENSION_MAX['gates']:g}）"
        )
    # 缺陷样例的门禁必须低于合规样例：证明门禁真的在区分好坏，而不是两边都给满分
    bad_gates = bad_payload["dimensions"][4]["score"]
    if bad_gates >= capacity - 0.05:
        failures.append(f"典型缺陷样例「门禁串联」拿到 {bad_gates}/{capacity:g}，门禁未识别出缺陷")
    if bad_payload["total"] > ok_payload["total"] - min_gap:
        failures.append(f"典型缺陷样例总分 {bad_payload['total']} 未比格式样例低 {min_gap} 分")
    bad_failed = failed_ids(bad_payload)
    if len(bad_failed) < 3:
        failures.append(f"典型缺陷样例只命中 {len(bad_failed)} 项检查，未体现“多缺陷综合”")

    # 单点夹具：目标检查唯一 FAIL，detail 命中目标关键词，其他检查不得 FAIL。
    for name, payload in results[2:]:
        target, keywords = single_targets.get(name, (None, ()))
        if target is None:
            failures.append(f"未知缺陷夹具: {name}")
            continue
        failed = failed_ids(payload)
        if failed != [target]:
            failures.append(f"缺陷夹具「{name}」FAIL 列表应为 [{target}]，实际 {failed}")
        target_check = next((check for check in checks_of(payload) if check.get("id") == target), None)
        if not target_check:
            failures.append(f"缺陷夹具「{name}」缺目标检查 {target}")
            continue
        if target_check.get("status") != "FAIL":
            failures.append(f"缺陷夹具「{name}」目标检查 {target} 状态为 {target_check.get('status')}，不是 FAIL")
        detail = str(target_check.get("detail") or "")
        if not any(keyword in detail for keyword in keywords):
            failures.append(f"缺陷夹具「{name}」目标检查 {target} 的 detail 未命中关键词 {keywords}: {detail[:120]}")
        for check in checks_of(payload):
            if check.get("id") == target:
                continue
            if check.get("status") in {"FAIL", "ERROR"}:
                failures.append(f"缺陷夹具「{name}」非目标检查 {check.get('id')} 失败: {check.get('detail')}")
        print(f"[TARGET] {name}: {target} 唯一 FAIL，detail 命中 {keywords[0]}")

    print()
    for online_result in online_results:
        print(f"[ONLINE] {online_result.get('fixture')}: {online_result.get('status')} ({online_result.get('detail')})")
        for check in online_result.get("checks", []):
            latest = check.get("latest") or {}
            suffix = f" | 当前: {latest.get('title', '')[:80]}" if latest.get("title") else ""
            print(f"  - {check['id']}: {check['status']} | {check.get('detail', '')}{suffix}")
    for item in unverified:
        print(f"[SKIP] {item}（本次按上限 {capacity:g}/20 断言）")
    print(f"格式样例: {ok_payload['total']}/100  缺陷样例: {bad_payload['total']}/100  分差: {gap}")
    if failures:
        for item in failures:
            print(f"[FAIL] {item}", file=sys.stderr)
        return EXIT_SELFTEST_FAIL
    if online_skips:
        for item in online_skips:
            print(f"[SKIP] {item}", file=sys.stderr)
        print("在线核对未全部完成；SKIP 不等于 PASS，退出码 3。", file=sys.stderr)
        return 3
    suffix = f"，门禁上限 {capacity:g}/20（缺依赖项见上方 [SKIP]）" if unverified else ""
    print(
        f"[PASS] 断言成立：格式样例分数 ≥80，典型缺陷落后 ≥{min_gap} 分（实际 {gap}）；"
        f"单点夹具目标检查唯一 FAIL（{', '.join(single_targets)}）{suffix}"
    )
    return EXIT_OK


# ── CLI ─────────────────────────────────────────────────────────────────

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bench_apmcm.py",
        description="APMCM 提交物基准评测器（离线、纯标准库、确定性）。",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "示例:\n"
            "  python scripts/bench_apmcm.py --submission 2023B\n"
            "  python scripts/bench_apmcm.py --submission 2023B --problem benchmarks/apmcm/problems/2023/B.md --json out.json --report out.md\n"
            "  python scripts/bench_apmcm.py --self-test\n"
        ),
    )
    parser.add_argument("--submission", type=Path, help="求解目录或问题工作区（含 论文/ 与 求解/）")
    parser.add_argument("--problem", type=Path, help="题面 Markdown（取 required_deliverables / 标题）")
    parser.add_argument("--json", dest="json_path", type=Path, help="把结构化结果写到该文件")
    parser.add_argument("--report", dest="report_path", type=Path, help="把 Markdown 报告写到该文件")
    parser.add_argument("--self-test", action="store_true", help="跑 fixtures 回归断言（合规 vs 缺陷分差 ≥ --min-gap）")
    parser.add_argument("--min-gap", type=float, default=30.0, help="自检要求的最小分差（默认 30）")
    parser.add_argument("--online", action="store_true", help="额外联网核对每个夹具的 online_checks.json（默认关闭，保持离线确定性）")
    parser.add_argument("--no-gates", action="store_true", help="跳过门禁脚本（仅调试评测器本体）")
    parser.add_argument("--quiet", action="store_true", help="只输出错误")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.self_test:
        return self_test(args.min_gap, online=args.online)
    if not args.submission:
        print("错误：需要 --submission（或使用 --self-test）", file=sys.stderr)
        return EXIT_INPUT
    try:
        payload = evaluate(args.submission, args.problem, run_gates=not args.no_gates)
    except InputError as error:
        print(f"错误：{error}", file=sys.stderr)
        return EXIT_INPUT

    report = render_report(payload)
    if args.json_path:
        args.json_path.parent.mkdir(parents=True, exist_ok=True)
        args.json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.report_path:
        args.report_path.parent.mkdir(parents=True, exist_ok=True)
        args.report_path.write_text(report, encoding="utf-8")

    if not args.quiet:
        print(f"提交物: {payload['workspace']}")
        print(f"总分: {payload['total']}/100（{payload['grade']}）")
        for item in payload["dimensions"]:
            print(f"  {item['name']:<10} {item['score']:>5.1f}/{item['max']:.0f}  [{item['status']}]")
        if payload["deductions"]:
            print("扣分明细:")
            for entry in payload["deductions"]:
                loc = format_loc(entry).strip("`")
                print(f"  -{entry['points']:.1f} {loc} — {entry['reason']}")
        if args.json_path:
            print(f"JSON: {args.json_path}")
        if args.report_path:
            print(f"报告: {args.report_path}")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
