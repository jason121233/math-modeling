#!/usr/bin/env python3
"""审稿 Agent 校准工具（重测信度 + 区分度）。

用途：测量 UltraMath 内部质量评分卡的审稿一致性和区分度。
原理：
  - 重测信度：同一篇论文审两次 → 评分差 ≤5 分 → 一致性 ≥80%
  - 区分度：质量明显不同的论文，分数差 ≥15 分

用法::

    python scripts/calibrate.py --collect 参照论文/ --prompt-dir 审稿结果/
    python scripts/calibrate.py --compare 审稿结果/ --output 校准报告.md

v0.7.0 修复:
- 参考分不再硬编码在源码里，改为读外部 calibration JSON
  （``--calibration``，默认 ``benchmarks/apmcm/calibration.json``）；文件不存在时
  使用内置保守默认（无参考分）并明确提示，绝不假装校准成功；
- 控制台输出改为纯 ASCII 状态标记 + UTF-8 输出，cp936 下不再因 ❌ 崩溃；
- 新增 ``--json``；PDF 提取依赖缺失时跳过（exit 3）而不是静默产出空 prompt。

退出码: 0 通过 / 1 未达标 / 2 输入错误 / 3 跳过（缺 PDF 依赖或无标定数据）。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parent.parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from review_loop.common import (  # noqa: E402
    EXIT_FAIL,
    EXIT_INPUT,
    EXIT_OK,
    EXIT_SKIP,
    print_json,
    read_text,
    setup_stdio,
)

setup_stdio()

# 外部标定文件默认位置（相对仓库根/当前目录）
DEFAULT_CALIBRATION_PATH = Path("benchmarks") / "apmcm" / "calibration.json"

# 内置保守默认：不提供任何参考分（避免把作者的主观分数伪装成"事实"）
FALLBACK_CALIBRATION: dict = {
    "version": "0",
    "note": "内置保守默认：无外部标定，不提供参考分",
    "scores": {},
}

# 信度/区分度目标（暂未纳入 values/thresholds.json，如纳入再统一切换）
RELIABILITY_TARGET = 80.0  # 误差 ≤5 分的论文占比目标（%）
SPREAD_TARGET = 15.0  # Agent 评分跨度目标（分）

# 评分判定的文本解析模式
VERDICT_PATTERN = re.compile(r"(?:判定|verdict|总分)\D*(\d{1,3}(?:\.\d)?)\s*/?\s*100")


# ── 标定文件加载 ───────────────────────────────────────────

def _calibration_candidates(explicit: str | None) -> list[Path]:
    """标定文件候选路径：显式参数优先，其次 cwd，其次仓库根。"""
    if explicit:
        return [Path(explicit)]
    return [Path.cwd() / DEFAULT_CALIBRATION_PATH, Path(__file__).resolve().parents[1] / DEFAULT_CALIBRATION_PATH]


def _parse_calibration(data: object) -> dict[str, float]:
    """兼容 {scores:{名:分}}、{名:分}、[{name,score}] 三种写法。"""
    scores: dict[str, float] = {}
    items: object = data
    if isinstance(data, dict) and isinstance(data.get("scores"), (dict, list)):
        items = data["scores"]
    if isinstance(items, dict):
        pairs = items.items()
    elif isinstance(items, list):
        pairs = [
            (item.get("name") or item.get("paper"), item.get("score", item.get("value")))
            for item in items
            if isinstance(item, dict)
        ]
    else:
        return scores
    for name, value in pairs:
        if not isinstance(name, str) or not name.strip():
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        if not 0 <= float(value) <= 100:
            continue
        scores[name.strip()] = float(value)
    return scores


def load_calibration(explicit: str | None = None) -> tuple[dict[str, float], str, str | None]:
    """加载标定分数，返回 ``(scores, source, warning)``。

    source 为实际使用的文件路径，或 ``内置默认``；warning 在回退时给出明确提示。
    """
    for candidate in _calibration_candidates(explicit):
        if not candidate.is_file():
            continue
        try:
            data = json.loads(read_text(candidate))
        except (OSError, ValueError) as error:
            return {}, str(candidate), f"标定文件不可解析，改用内置默认: {error}"
        scores = _parse_calibration(data)
        if scores:
            return scores, str(candidate), None
        return {}, str(candidate), f"标定文件未含有效分数（0-100），改用内置默认: {candidate}"
    fallback_scores = _parse_calibration(FALLBACK_CALIBRATION)
    return fallback_scores, "内置默认", (
        "未找到 calibration JSON（默认 benchmarks/apmcm/calibration.json）；"
        "使用内置保守默认（无参考分）。请用 --calibration 指定标定文件。"
    )


# ── Phase 1: 文本提取 ─────────────────────────────────────

def pdf_backend() -> str | None:
    """返回可用的 PDF 文本提取后端名；都不可用时返回 None。"""
    for module_name in ("fitz", "pdfplumber", "PyPDF2"):
        try:
            __import__(module_name)
            return module_name
        except ImportError:
            continue
    return None


def extract_text_from_pdf(pdf_path: str) -> str:
    """从 PDF 提取文本。需要 PyMuPDF(fitz) / pdfplumber / PyPDF2 之一。"""
    text = ""

    try:
        import pymupdf as fitz

        document = fitz.open(pdf_path)
        for page in document:
            text += page.get_text()
        document.close()
        if text.strip():
            return text
    except ImportError:
        pass
    except Exception as error:
        print(f"  [WARN] pymupdf 提取失败: {error}")

    try:
        import pdfplumber

        with pdfplumber.open(pdf_path) as pdf:
            for page in pdf.pages:
                page_text = page.extract_text()
                if page_text:
                    text += page_text + "\n"
        if text.strip():
            return text
    except ImportError:
        pass
    except Exception as error:
        print(f"  [WARN] pdfplumber 提取失败: {error}")

    try:
        from PyPDF2 import PdfReader

        reader = PdfReader(pdf_path)
        for page in reader.pages:
            text += page.extract_text() or ""
        return text
    except ImportError:
        pass
    except Exception as error:
        print(f"  [WARN] PyPDF2 提取失败: {error}")

    return text


def generate_review_prompt(paper_name: str, paper_text: str, output_dir: str) -> Path:
    """生成审稿 prompt 文件，供审稿 Agent 使用。"""
    lines = paper_text.split("\n")
    abstract_start = -1
    for index, line in enumerate(lines):
        if re.search(r"摘\s*要|abstract", line, re.IGNORECASE):
            abstract_start = index
            break

    if abstract_start > 0:
        prefix = "\n".join(lines[: min(50, abstract_start)])
        body = "\n".join(lines[abstract_start : abstract_start + 300])
        truncated = prefix + "\n...\n" + body
    else:
        truncated = paper_text[:8000]

    prompt = f"""## 校准审稿任务

请用 UltraMath 四维度定性框架审稿以下论文。

**论文名称**: {paper_name}
**已知信息**: 这是一篇历年 CUMCM 获奖论文（用于校准对比）。

### 论文内容（截取）

{truncated}

---

### 请输出

```markdown
## 校准审稿：{paper_name}

### 分档判定：{{国一候选 / 国二 / 省一 / 需重做}}

### 阻断项检查
- [ ] 摘要空洞：{{是/否}}
- [ ] 核心结果不可复现：{{是/否}}
- [ ] 假设严重不合理：{{是/否}}
- [ ] 结构残缺：{{是/否}}

### 四维度评估
| 维度 | 判定 |
|------|------|
| 假设的合理性 | {{通过/需改进/缺陷}} |
| 建模的创造性 | {{通过/需改进/缺陷}} |
| 结果的正确性 | {{通过/需改进/缺陷}} |
| 表述的清晰性 | {{通过/需改进/缺陷}} |
```
"""
    os.makedirs(output_dir, exist_ok=True)
    safe_name = re.sub(r"[^\w\-.]", "_", paper_name)
    output_path = Path(output_dir) / f"prompt_{safe_name}.md"
    with open(output_path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(prompt)
    return output_path


def phase1_collect(ref_dir: str, prompt_dir: str, quiet: bool = False) -> tuple[list[str], int]:
    """Phase 1: 遍历参照论文目录，提取文本，生成审稿 prompt。

    返回 ``(成功论文名列表, PDF 总数)``；PDF 存在但全部提取失败时列表为空。
    ``quiet=True``（--json）时不往 stdout 打人类可读进度，保证 stdout 是纯 JSON。
    """
    pdf_files = sorted(Path(ref_dir).glob("*.pdf"))
    if not pdf_files:
        return [], 0

    if not quiet:
        print(f"[INFO] 找到 {len(pdf_files)} 篇论文")
    paper_names: list[str] = []
    for pdf_path in pdf_files:
        name = pdf_path.stem
        if not quiet:
            print(f"[INFO] 处理 {name}")
        text = extract_text_from_pdf(str(pdf_path))
        if not text.strip():
            if not quiet:
                print("  [WARN] 文本提取失败，跳过")
            continue
        if not quiet:
            print(f"  [INFO] 提取 {len(text)} 字符")
        output_path = generate_review_prompt(name, text, prompt_dir)
        if not quiet:
            print(f"  [OK] prompt -> {output_path}")
        paper_names.append(name)
    return paper_names, len(pdf_files)


# ── Phase 2: 结果对比 ─────────────────────────────────────

def parse_review_result(md_path: str) -> dict | None:
    """从审稿 Agent 输出的 markdown 中提取分档判定和四维度评估。"""
    try:
        content = read_text(md_path)
    except OSError:
        return None

    result: dict = {}
    verdict = ""
    header = content[:6000]
    patterns = [
        (r"分档判定[：:]\s*国一候选", 0),
        (r"分档判定[：:]\s*国二", 0),
        (r"分档判定[：:]\s*省一", 0),
        (r"分档判定[：:]\s*需重做", 0),
        (r"\|\s*国一候选", 0),
        (r"\|\s*国二", 0),
        (r"\|\s*省[一奖]", 0),
        (r"\|\s*需重做", 0),
        (r"综合定档.*?(需重做)", 1),
        (r"综合定档.*?(省[一奖])", 1),
        (r"[│|]\s*.*?(省一)[/／]省二", 1),
        (r"审稿等级建议[：:]\s*省一", 0),
        (r"\*\*\s*(需重做)\s*\*", 1),
    ]
    for pattern, group_index in patterns:
        match = re.search(pattern, header, re.MULTILINE)
        if match:
            raw = match.group(group_index) if group_index else match.group(0)
            if "国一" in raw:
                verdict = "国一候选"
            elif "国二" in raw:
                verdict = "国二"
            elif "省" in raw:
                verdict = "省一"
            elif "需重做" in raw:
                verdict = "需重做"
            break
    result["verdict"] = verdict or "解析失败"

    result["blocking"] = []
    blocking_patterns = {
        "摘要空洞": r"摘要空洞[：:]\s*\*{0,2}(是|否)\*{0,2}",
        "核心结果不可复现": r"核心结果不可复现[：:]\s*\*{0,2}(是|否)\*{0,2}",
        "假设严重不合理": r"假设严重不合理[：:]\s*\*{0,2}(是|否)\*{0,2}",
        "结构残缺": r"结构残缺[：:]\s*\*{0,2}(是|否)\*{0,2}",
    }
    for item, pattern in blocking_patterns.items():
        match = re.search(pattern, content)
        if match and match.group(1) == "是":
            result["blocking"].append(item)

    dim_patterns = {
        "假设的合理性": r"假设的合理性\s*\|?\s*(通过|需改进|缺陷)",
        "建模的创造性": r"建模的创造性\s*\|?\s*(通过|需改进|缺陷)",
        "结果的正确性": r"结果的正确性\s*\|?\s*(通过|需改进|缺陷)",
        "表述的清晰性": r"表述的清晰性\s*\|?\s*(通过|需改进|缺陷)",
    }
    for dimension, pattern in dim_patterns.items():
        match = re.search(pattern, content)
        if match:
            result[f"dim_{dimension}"] = match.group(1)
    return result


def _load_agent_scores(results_dir: Path) -> dict[str, float]:
    """从审稿结果 markdown 中解析 "总分 XX/100"。"""
    scores: dict[str, float] = {}
    for md_file in sorted(results_dir.glob("*.md")):
        if md_file.stem.startswith("prompt_"):
            continue
        try:
            content = read_text(md_file)
        except OSError:
            continue
        match = VERDICT_PATTERN.search(content)
        if match:
            try:
                scores[md_file.stem] = float(match.group(1))
            except ValueError:
                continue
    return scores


def compare_results(
    results_dir: str,
    output_path: str,
    reference_scores: dict[str, float],
    json_mode: bool = False,
) -> dict:
    """Phase 2: 测量重测信度 + 区分度，返回结构化结果。"""
    score_map = _load_agent_scores(Path(results_dir))
    if not score_map:
        return {"status": "error", "reason": "未从审稿结果中解析到有效分数（格式：总分 XX/100）"}

    matched: dict[str, dict] = {}
    for name, ref_score in reference_scores.items():
        for result_name, agent_score in score_map.items():
            if name in result_name or result_name in name:
                matched[name] = {"ref": ref_score, "agent": agent_score, "file": result_name}
                break
    if not matched:
        return {"status": "error", "reason": "未找到匹配的论文名（检查标定文件名与审稿结果文件名）"}

    differences = [abs(item["ref"] - item["agent"]) for item in matched.values()]
    mean_diff = sum(differences) / len(differences)
    within_5 = sum(1 for diff in differences if diff <= 5)
    within_5_pct = within_5 / len(differences) * 100
    reliability = f"{within_5}/{len(differences)} ({within_5_pct:.0f}%)"

    agent_scores = [item["agent"] for item in matched.values()]
    ref_scores = [item["ref"] for item in matched.values()]
    agent_spread = max(agent_scores) - min(agent_scores)
    ref_spread = max(ref_scores) - min(ref_scores)
    reliability_ok = within_5_pct >= RELIABILITY_TARGET
    spread_ok = agent_spread >= SPREAD_TARGET
    passed = reliability_ok and spread_ok

    lines = [
        "# 审稿 Agent 校准报告（重测信度版）",
        "",
        "> 本报告测量的是 UltraMath 内部评分卡的**重测信度**和**区分度**，",
        "> 不是\"预测准确率\"——我们不再假装能预测 CUMCM 评委。",
        "",
        f"**匹配论文数**: {len(matched)}/{len(reference_scores)}",
        "",
        "## 重测信度",
        "",
        f"- **平均绝对误差**: {mean_diff:.1f} 分",
        f"- **误差 ≤5 分**: {reliability}  (目标: ≥{RELIABILITY_TARGET:.0f}%)",
        f"- **结论**: {'[PASS] 通过' if reliability_ok else '[FAIL] 需改进' if within_5_pct >= 60 else '[FAIL] 不合格'}",
        "",
        "## 区分度",
        "",
        f"- **Agent 评分跨度**: {agent_spread:.0f} 分（最低 {min(agent_scores):.0f} → 最高 {max(agent_scores):.0f}）",
        f"- **参考评分跨度**: {ref_spread:.0f} 分（最低 {min(ref_scores):.0f} → 最高 {max(ref_scores):.0f}）",
        f"- **结论**: {'[PASS] 区分度合格' if spread_ok else '[FAIL] 区分度不足'}",
        "",
        "## 逐篇对比",
        "",
        "| 论文 | 参考分 | Agent 分 | 误差 | 判定 |",
        "|------|-------|---------|------|------|",
    ]
    sorted_papers = sorted(matched.items(), key=lambda item: abs(item[1]["ref"] - item[1]["agent"]), reverse=True)
    for name, item in sorted_papers:
        diff = abs(item["ref"] - item["agent"])
        marker = "[OK]" if diff <= 5 else "[WARN]" if diff <= 10 else "[FAIL]"
        lines.append(f"| {name} | {item['ref']:.0f} | {item['agent']:.0f} | {diff:.0f} 分 | {marker} |")

    lines.extend(["", "## 校准建议", ""])
    if reliability_ok:
        lines.append("[PASS] 重测信度达标，评分卡稳定可用。")
    elif within_5_pct >= 60:
        lines.append("[WARN] 重测信度中等。以下论文误差较大：")
        for name, item in sorted_papers:
            diff = abs(item["ref"] - item["agent"])
            if diff > 5:
                direction = "偏低" if item["agent"] < item["ref"] else "偏高"
                lines.append(f"  - **{name}**: Agent {item['agent']:.0f} 分 vs 参考 {item['ref']:.0f} 分（{direction} {diff:.0f} 分）")
        lines.extend(["", "建议：检查这些论文的审稿 prompt 和评分卡加载是否正确。"])
    else:
        lines.extend(
            [
                "[FAIL] 重测信度不合格，建议：",
                "1. 确认审稿 prompt 完整加载了评分卡",
                "2. 检查每项评分标准是否在 prompt 中清晰表述",
                "3. 对误差最大的几篇论文进行人工复核",
            ]
        )
    if not spread_ok:
        lines.extend(["", f"[WARN] 区分度不足：Agent 评分跨度 <{SPREAD_TARGET:.0f} 分，无法有效区分高低质量论文。"])

    with open(output_path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write("\n".join(lines))

    payload = {
        "status": "ok",
        "matched": len(matched),
        "mean_diff": round(mean_diff, 1),
        "within_5_pct": round(within_5_pct, 1),
        "reliability": reliability,
        "agent_spread": round(agent_spread, 1),
        "ref_spread": round(ref_spread, 1),
        "reliability_ok": reliability_ok,
        "spread_ok": spread_ok,
        "passed": passed,
        "report": output_path,
    }
    if not json_mode:
        print(f"[OK] 校准报告 -> {output_path}")
        print(f"  重测信度: {reliability} | 区分度: {agent_spread:.0f} 分")
    return payload


# ── 主入口 ─────────────────────────────────────────────────

def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="UltraMath 审稿 Agent 校准工具（重测信度 + 区分度）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "示例:\n"
            "  python scripts/calibrate.py --collect 参照论文/ --prompt-dir 审稿结果/\n"
            "  python scripts/calibrate.py --compare 审稿结果/ --calibration benchmarks/apmcm/calibration.json\n"
            "退出码: 0 通过 / 1 未达标 / 2 输入错误 / 3 跳过（缺 PDF 依赖或无标定数据）。"
        ),
    )
    parser.add_argument("--collect", help="Phase 1: 参照论文 PDF 目录")
    parser.add_argument("--prompt-dir", default="审稿结果/", help="审稿 prompt 输出目录")
    parser.add_argument("--compare", help="Phase 2: Agent 审稿结果目录")
    parser.add_argument("--output", default="校准报告.md", help="校准报告输出路径")
    parser.add_argument(
        "--calibration",
        default=None,
        help=f"标定 JSON（默认 {DEFAULT_CALIBRATION_PATH.as_posix()}；不存在则用内置保守默认）",
    )
    parser.add_argument("--json", action="store_true", help="输出机器可读 JSON")
    return parser


def main() -> None:
    """CLI 入口。"""
    parser = _build_parser()
    args = parser.parse_args()

    if args.collect:
        reference_dir = Path(args.collect)
        if not reference_dir.is_dir():
            payload = {"status": "error", "reason": f"目录不存在: {reference_dir}"}
            print_json(payload) if args.json else print(f"[FAIL] {payload['reason']}")
            sys.exit(EXIT_INPUT)
        backend = pdf_backend()
        if backend is None:
            payload = {
                "status": "skipped",
                "reason": "缺少 PDF 文本提取依赖（PyMuPDF/pdfplumber/PyPDF2），Phase 1 跳过",
            }
            print_json(payload) if args.json else print(f"[SKIP] {payload['reason']}")
            sys.exit(EXIT_SKIP)
        papers, pdf_total = phase1_collect(str(reference_dir), args.prompt_dir, quiet=args.json)
        if pdf_total == 0:
            payload = {"status": "error", "reason": f"{reference_dir} 下未找到 PDF 文件"}
            print_json(payload) if args.json else print(f"[FAIL] {payload['reason']}")
            sys.exit(EXIT_INPUT)
        if not papers:
            payload = {
                "status": "skipped",
                "reason": "所有 PDF 文本提取失败（可能为扫描件）",
                "backend": backend,
                "pdf_total": pdf_total,
            }
            print_json(payload) if args.json else print(f"[SKIP] {payload['reason']}")
            sys.exit(EXIT_SKIP)
        if args.json:
            print_json({"status": "ok", "backend": backend, "papers": papers, "pdf_total": pdf_total})
        else:
            print(f"[OK] 共处理 {len(papers)} 篇论文，prompt 位于 {args.prompt_dir}")
            print(f"下一步：把 Agent 输出存到同一目录后运行 --compare {args.prompt_dir}")
        sys.exit(EXIT_OK)

    if args.compare:
        results_dir = Path(args.compare)
        if not results_dir.is_dir():
            payload = {"status": "error", "reason": f"目录不存在: {results_dir}"}
            print_json(payload) if args.json else print(f"[FAIL] {payload['reason']}")
            sys.exit(EXIT_INPUT)
        reference_scores, source, warning = load_calibration(args.calibration)
        if warning:
            # --json 时人类提示走 stderr，保证 stdout 是纯 JSON
            print(f"[WARN] {warning}", file=sys.stderr if args.json else sys.stdout)
        if not reference_scores:
            payload = {
                "status": "skipped",
                "reason": "无参考分标定数据，无法计算重测信度（见 --calibration）",
                "calibration_source": source,
            }
            print_json(payload) if args.json else print(f"[SKIP] {payload['reason']}")
            sys.exit(EXIT_SKIP)
        if not args.json:
            print(f"[INFO] 参考分数: {len(reference_scores)} 篇（来源: {source}）")
        result = compare_results(args.compare, args.output, reference_scores, json_mode=args.json)
        if args.json:
            print_json({**result, "calibration_source": source})
        if result.get("status") == "error":
            if not args.json:
                print(f"[FAIL] {result['reason']}")
            sys.exit(EXIT_INPUT)
        sys.exit(EXIT_OK if result.get("passed") else EXIT_FAIL)

    parser.print_help()
    sys.exit(EXIT_INPUT)


if __name__ == "__main__":
    main()
