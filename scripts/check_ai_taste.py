#!/usr/bin/env python3
"""去 AI 味检测（中文 / 英文）— 输出 AI 味指数（0-100，越低越好）与质量分（100-指数）。

用法::

    python scripts/check_ai_taste.py 论文/论文.tex
    python scripts/check_ai_taste.py --dir 论文/
    python scripts/check_ai_taste.py 论文/论文.tex 论文/1.摘要.tex 论文/2.问题重述.tex   # 多文件
    python scripts/check_ai_taste.py 论文/论文.tex --threshold 80 --json

v0.7.0 修复:
- 顶部强制 UTF-8 输出（cp936 控制台不再因 ✅/🔴 抛 UnicodeEncodeError），
  控制台标记改为纯 ASCII 的 [PASS]/[WARN]/[FAIL]；
- ``--threshold`` 真正生效：达标线是**质量分**（=100-AI味指数）下限，
  默认从 values/thresholds.json 的 ``aiTaste.minAvgScore`` 读取（缺省 80）；
- 文件不存在/空文件 → 退出码 2 并说明；新增 ``--json`` 机器可读输出。

v0.7.4 修复:
- **只适用于中文论文**：本脚本的词表与句式规则全是中文的。中文正文（CJK 字符）不足
  200 字时不再"提取不到中文 → 全 0 → 空洞 PASS 100"，而是退出码 3：
  拉丁词 ≥200 判为"非中文论文（如 APMCM 英文论文），规则不适用"，否则判为"正文过短，
  无足够文本评估"。``verify_all`` 把它记为 SKIP/unverified（不算通过，需人工复核，
  可用 ``--soft ai_taste`` 显式降级）；
- 支持一次传多个 .tex 文件（``verify_all`` 传入的是沿 ``\\input`` 实际参与编译的全部文件，
  分章论文不再只查主文件）；多文件按各文件中文字数加权求平均，短文件不再稀释总分。

v0.7.5 新增:
- **英文论文不再一律 SKIP**：新增英文规则（AI 套话 / 句首连接词堆叠 / 句式重复 /
  段落长度过于均匀）。按正文自动选规则：中文 ≥200 字 → 中文词表；否则拉丁词
  ≥200 → 英文规则；两者都不足才 SKIP（正文过短，退出码 3）。英文论文的 AI 味分
  从此参与 ``verify_all`` / ``gates.py paper`` 判定，不再需要默认 ``--soft ai_taste``。
  英文词表只收"几乎只在生成式文本里高密度出现"的套话，不收 robust / holistic /
  leverage 这类在技术写作中合法的词，避免误伤正常论文。
- 英文段落按**空行**分段、段内硬换行并空格；此前 extract_prose_en 丢弃空行，整篇
  并成一段，"段落过于均匀"规则在 CLI 路径永不触发（已修）。
- 混合语言按**主导语言**判定（中文 ≥200 字且 1 字≈3 词折算后仍占优才判中文），
  英文论文夹中文图注不再被整体判成中文而空洞通过；``--language auto|zh|en`` 可强制。

退出码: 0 通过 / 1 不通过 / 2 输入或环境错误 / 3 跳过（正文过短，无足够文本评估——跳过不是通过）。
"""

from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parent.parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from review_loop.common import (  # noqa: E402
    EXIT_FAIL,
    EXIT_INPUT,
    EXIT_OK,
    EXIT_SKIP,
    get_threshold,
    load_thresholds,
    print_json,
    read_text,
    setup_stdio,
)

setup_stdio()


# ── 检测规则 ────────────────────────────────────────────────

# AI 高频词（直接扣分）
AI_PHRASES = [
    "值得注意的是",
    "综上所述",
    "在当今社会",
    "随着科技的发展",
    "随着社会的进步",
    "具有重要意义",
    "发挥着重要作用",
    "取得了显著成效",
    "提供了有力支撑",
    "具有广阔的应用前景",
    "为了解决这一问题",
    "本文提出了一种新的",
    "通过以上分析可以看出",
    "总而言之",
    "由此可见",
    "不难发现",
    "显而易见",
    "众所周知",
]

# 模板化连接词（单字连接词只在"首先/其次/最后"三件套同时出现时才计分）
TEMPLATE_PHRASES = [
    "本文首先",
    "针对问题一",
    "针对问题二",
    "针对问题三",
    "针对问题四",
    "针对问题五",
]

# 问题罗列模式
PROBLEM_LIST_PATTERN = re.compile(r"针对问题[一二三四五六七八九十\d]")

# P1-09：中文排比/八股词表（不是“涉嫌 AI”，而是模板化写作的硬信号）
PARALLEL_PHRASES = [
    "其一", "其二", "其三", "其四",
    "一方面", "另一方面",
    "不仅", "而且",
    "既", "又",
    "显著提高", "有效提升", "具有重要意义", "提供参考",
]

# ── LaTeX 感知的正文抽取 ────────────────────────────────────
# v0.7.0 修复：旧版直接在 .tex 源码上做"句首 5 字符"统计，`\begin{`/`\input`/
# `\memb...` 这类命令片段被当成重复句式，任何结构完整的论文都会拿 0 质量分。
# 现在先剥掉注释、数学环境、verbatim/代码、命令名与花括号，只在**中文正文**上
# 做句式与段落统计。

_MATH_ENV_RE = re.compile(
    r"\\begin\{(equation|align|gather|eqnarray|multline|alignat)\*?\}.*?\\end\{\1\*?\}",
    re.S,
)
_VERBATIM_ENV_RE = re.compile(r"\\begin\{(verbatim|lstlisting|minted|comment)\}.*?\\end\{\1\}", re.S)
_DISPLAY_MATH_RE = re.compile(r"\\\[.*?\\\]", re.S)
_INLINE_MATH_RE = re.compile(r"\$[^$\n]*\$")
_COMMENT_RE = re.compile(r"(?<!\\)%.*$", re.M)
_COMMAND_WITH_ARGS_RE = re.compile(r"\\(?:[A-Za-z@]+|.)\*?(?:\[[^\]]*\])?(?:\{[^{}]*\})?")
_BRACES_RE = re.compile(r"[{}]")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_LATIN_WORD_RE = re.compile(r"[A-Za-z]{2,}")

# 适用性判定：正文足够长才做判定（中文 ≥200 字走中文词表；否则英文 ≥200 词走英文规则）
CJK_MIN_CHARS = 200
LATIN_MIN_WORDS = 200
# 混合语言判定：1 个汉字的信息量约等于 3 个英文词。中文过线且按此折算仍占优才判中文，
# 避免英文论文里夹几百字中文图注/附录就被整体判成"中文论文"，英文规则完全不生效。
CJK_TO_LATIN_WORDS = 3

# ── 英文检测规则 ────────────────────────────────────────────
# 英文 AI 套话：只收"几乎只在生成式文本里高密度出现"的短语。robust / holistic /
# leverage / crucial 这类在技术写作中合法的词一律不收——检测器误伤正常论文的代价
# 比漏检高得多。匹配时统一小写。
AI_PHRASES_EN = (
    "delve into",
    "delves into",
    "delving into",
    "it is important to note",
    "it is worth noting",
    "it is crucial to note",
    "in the realm of",
    "in today's world",
    "a testament to",
    "plays a crucial role",
    "plays a vital role",
    "pivotal role",
    "underscores the importance",
    "shed light on",
    "unravel the",
    "intricate interplay",
    "multifaceted",
    "seamless integration",
    "game-changer",
    "paradigm shift",
    "at the forefront of",
    "comprehensive understanding",
    "ever-evolving landscape",
    "rapidly evolving landscape",
)
# 句首连接词：AI 英文的典型节奏是每段都以 Moreover / Furthermore / Additionally 起句。
CONNECTIVES_EN = (
    "moreover",
    "furthermore",
    "additionally",
    "in addition",
    "overall",
    "in conclusion",
    "to sum up",
    "firstly",
    "secondly",
    "thirdly",
    "finally",
    "on the other hand",
)
# 长论文里 8 次以内属正常行文，超出部分才扣分（避免把合法的数学写作判成 AI）
CONNECTIVE_FREE = 8

# 段落均匀度：英文段落词数标准差低于此值判"过于均匀"（AI 生成文本的段落长度往往一致）
EN_PARAGRAPH_MIN_WORDS = 25
EN_PARAGRAPH_STD_MIN = 15


def language_stats(texts: list[str]) -> dict:
    """统计去注释后的中文字数与拉丁词数（LaTeX 命令名不计入拉丁词）。"""
    cjk_chars = 0
    latin_words = 0
    for text in texts:
        stripped = _COMMENT_RE.sub(" ", text)
        cjk_chars += len(_CJK_RE.findall(stripped))
        latin_words += len(_LATIN_WORD_RE.findall(_COMMAND_WITH_ARGS_RE.sub(" ", stripped)))
    return {"cjk_chars": cjk_chars, "latin_words": latin_words}


def detect_language(stats: dict, forced: str | None = None) -> tuple[str | None, str | None]:
    """按正文自动选规则：中文占主导 → ``zh``；否则英文 ≥200 词 → ``en``。

    中文是否"占主导"不能只看中文字数：英文论文里夹 200+ 字中文图注/附录时，
    旧逻辑会整体判成中文，中文词表在英文正文上一条不命中，直接空洞 PASS 100。
    现在要求中文 ≥200 字**且** ``中文字数 × 3 ≥ 英文词数`` 才判中文；混合文档里
    英文占多数就走英文规则。确实判不准时用 ``--language`` 强制覆盖。

    ``forced`` 为 ``"zh"`` / ``"en"`` 时只跳过"自动选语言"，不跳过最短正文底线：
    强制语言仍要满足对应语种下限，否则同样 SKIP（短文本没有统计意义）。
    """
    cjk = stats["cjk_chars"]
    latin = stats["latin_words"]
    if forced == "zh":
        if cjk >= CJK_MIN_CHARS:
            return "zh", None
        return None, (
            f"指定 --language zh，但中文正文 {cjk} 字 < {CJK_MIN_CHARS}，无足够文本评估 AI 味"
        )
    if forced == "en":
        if latin >= LATIN_MIN_WORDS:
            return "en", None
        return None, (
            f"指定 --language en，但英文正文 {latin} 词 < {LATIN_MIN_WORDS}，无足够文本评估 AI 味"
        )
    if cjk >= CJK_MIN_CHARS and cjk * CJK_TO_LATIN_WORDS >= latin:
        return "zh", None
    if latin >= LATIN_MIN_WORDS:
        return "en", None
    if cjk >= CJK_MIN_CHARS:
        return "zh", None
    return None, (
        f"正文过短（中文 {cjk} 字 < {CJK_MIN_CHARS}，"
        f"英文 {latin} 词 < {LATIN_MIN_WORDS}），无足够文本评估 AI 味"
    )


def applicability(stats: dict) -> str | None:
    """兼容旧接口：返回不适用原因（仅"正文过短"一种）；适用返回 None。"""
    return detect_language(stats)[1]


def _strip_tex(text: str) -> str:
    """去注释 / 数学环境 / 代码 / 命令名 / 花括号，只留可读文字（中英文共用）。"""
    stripped = _COMMENT_RE.sub(" ", text)
    stripped = _VERBATIM_ENV_RE.sub(" ", stripped)
    stripped = _MATH_ENV_RE.sub(" ", stripped)
    stripped = _DISPLAY_MATH_RE.sub(" ", stripped)
    stripped = _INLINE_MATH_RE.sub(" ", stripped)
    stripped = _COMMAND_WITH_ARGS_RE.sub(" ", stripped)
    return _BRACES_RE.sub(" ", stripped)


def extract_prose(text: str) -> str:
    """把 .tex 源码压成中文正文：只留中文占比足够的行，排除表格/路径/参数碎片。"""
    stripped = _strip_tex(text)
    lines = []
    for line in stripped.splitlines():
        line = line.strip()
        if len(_CJK_RE.findall(line)) >= 6:
            lines.append(line)
    return "\n".join(lines)


def extract_prose_en(text: str) -> str:
    """把 .tex 源码压成英文正文，**保留空行分段**。

    判定一行是"正文"而不是表格/路径/参数：拉丁词 ≥6，且字母占非空白字符的一半以上
    （表格行数字多、字母少，会被排除）。同一段内的硬换行（.tex 常按 80 列折行）并成
    空格，空行作为段落边界保留——否则整篇会被并成一段，"段落长度过于均匀"永不触发。
    """
    stripped = _strip_tex(text)
    paragraphs: list[str] = []
    buffer: list[str] = []
    for line in stripped.splitlines():
        line = line.strip()
        if not line:
            if buffer:
                paragraphs.append(" ".join(buffer))
                buffer = []
            continue
        words = _LATIN_WORD_RE.findall(line)
        if len(words) < 6:
            continue
        compact = "".join(line.split())
        if not compact:
            continue
        letters = sum(1 for char in compact if char.isalpha())
        if letters < 0.5 * len(compact):
            continue
        buffer.append(line)
    if buffer:
        paragraphs.append(" ".join(buffer))
    return "\n\n".join(paragraphs)


def prose_sentences(prose: str) -> list[str]:
    """切句（中文标点 + 换行），只保留含 ≥10 个汉字的句子。"""
    out = []
    for part in re.split(r"[。！？；!?;\n]", prose):
        part = part.strip()
        if len(_CJK_RE.findall(part)) >= 10:
            out.append(part)
    return out


def prose_sentences_en(prose: str) -> list[str]:
    """切英文句（句号/问号/感叹号/分号 + 任意空白），只保留 ≥8 词的句子。

    不在换行处切句：.tex 源码常按 80 列硬换行，按 ``\\n`` 切会把一句话劈成两个
    不足 8 词的碎片而整句丢失（句式重复检测随之失灵）。``\\s+`` 已覆盖换行。
    ``e.g.`` / ``et al.`` 这类缩写会切出极短碎片，被词数下限自然过滤。
    """
    out = []
    for part in re.split(r"(?<=[.!?;])\s+", prose):
        part = part.strip()
        if len(_LATIN_WORD_RE.findall(part)) >= 8:
            out.append(part)
    return out



# ── 检测函数 ────────────────────────────────────────────────

def _prose_of(text: str, prose: str | None) -> str:
    return prose if prose is not None else extract_prose(text)


def check_ai_phrases(text: str, prose: str | None = None) -> dict:
    """检测AI高频词（只统计正文，注释/数学环境里的词不计）"""
    target = _prose_of(text, prose)
    found = []
    for phrase in AI_PHRASES:
        count = target.count(phrase)
        if count > 0:
            found.append({"phrase": phrase, "count": count})
    total = sum(f["count"] for f in found)
    return {
        "name": "AI高频词",
        "found": found,
        "total": total,
        "score": min(60, total * 4),  # 每次出现扣4分，单类最多扣60
    }


def check_template_phrases(text: str, prose: str | None = None) -> dict:
    """检测模板化连接词；"首先/其次/最后"三件套同时出现才额外计分。"""
    target = _prose_of(text, prose)
    found = []
    for phrase in TEMPLATE_PHRASES:
        count = target.count(phrase)
        if count > 0:
            found.append({"phrase": phrase, "count": count})
    total = sum(f["count"] for f in found)
    triad = all(word in target for word in ("首先", "其次", "最后"))
    if triad:
        found.append({"phrase": "首先/其次/最后 三件套", "count": 1})
        total += 1
    return {
        "name": "模板化连接词",
        "found": found,
        "total": total,
        "score": min(30, total * 3),
    }


def check_problem_list(text: str, prose: str | None = None) -> dict:
    """检测问题罗列模式：正常论文用 3-5 次是结构需要，超过 6 次才判模板化。"""
    target = _prose_of(text, prose)
    matches = PROBLEM_LIST_PATTERN.findall(target)
    excess = max(0, len(matches) - 6)
    return {
        "name": "问题罗列",
        "found": [{"phrase": m, "count": 1} for m in matches[:5]],
        "total": len(matches),
        "score": min(25, excess * 5),
    }


def check_parallelism_zh(text: str, prose: str | None = None) -> dict:
    """中文八股排比：其一/其二、首先/其次/再次/最后、一方面/另一方面等。"""
    target = _prose_of(text, prose)
    found = []
    for phrase in PARALLEL_PHRASES:
        count = target.count(phrase)
        if count:
            found.append({"phrase": phrase, "count": count})
    triad = all(word in target for word in ("首先", "其次", "最后"))
    if triad:
        found.append({"phrase": "首先/其次/最后", "count": 1})
    total = sum(item["count"] for item in found)
    return {
        "name": "中文排比/八股",
        "found": found,
        "total": total,
        "score": min(30, total * 3),
    }


def _paragraphs_zh(prose: str) -> list[str]:
    return [p.strip() for p in prose.split("\n") if len(_CJK_RE.findall(p)) >= 20]


def check_paragraph_uniformity_zh(text: str, prose: str | None = None) -> dict:
    """连续 4 段首句 4 字相同或句数相同，说明段落是模板批量生成的。"""
    target = _prose_of(text, prose)
    paragraphs = _paragraphs_zh(target)
    if len(paragraphs) < 4:
        return {"name": "段落模板化", "found": [], "total": 0, "score": 0}
    starts = [re.sub(r"^[\s，。；：、！？\-—]+", "", p)[:4] for p in paragraphs]
    sentence_counts = [len(re.split(r"[。！？；!?;]", p)) for p in paragraphs]
    hits: list[str] = []
    for index in range(len(paragraphs) - 3):
        if len(starts[index]) >= 2 and len(set(starts[index:index + 4])) == 1:
            hits.append(f"连续 4 段首句相同: {starts[index]}")
            break
    for index in range(len(paragraphs) - 3):
        if len(set(sentence_counts[index:index + 4])) == 1:
            hits.append(f"连续 4 段句数相同: {sentence_counts[index]}")
            break
    return {
        "name": "段落模板化",
        "found": [{"phrase": item, "count": 1} for item in hits],
        "total": len(hits),
        "score": min(20, len(hits) * 10),
    }


def check_sentence_repetition(text: str, prose: str | None = None) -> dict:
    """检测句式重复度（只在中文正文上统计，命令/数学不计入）。"""
    sentences = prose_sentences(_prose_of(text, prose))
    if len(sentences) < 5:
        return {"name": "句式重复", "found": [], "total": 0, "score": 0}

    starts = Counter(s[:6] for s in sentences)
    repeated = {k: v for k, v in starts.items() if v >= 3}
    duplicates = {s: c for s, c in Counter(sentences).items() if c >= 2}

    found = [{"phrase": k, "count": v} for k, v in repeated.items()]
    found += [{"phrase": s[:24], "count": c} for s, c in duplicates.items()]
    penalty = sum(v - 2 for v in repeated.values()) * 3
    penalty += sum(c - 1 for c in duplicates.values()) * 6
    return {
        "name": "句式重复",
        "found": found,
        "total": len(found),
        "score": min(50, penalty),
    }


def check_paragraph_length(text: str, prose: str | None = None) -> dict:
    """检测段落长度分布（AI 生成的段落长度往往高度一致）。"""
    target = _prose_of(text, prose)
    paragraphs = [p.strip() for p in target.split("\n") if len(_CJK_RE.findall(p)) >= 30]
    if len(paragraphs) < 3:
        return {"name": "段落长度", "found": [], "total": 0, "score": 0}

    lengths = [len(p) for p in paragraphs]
    avg = sum(lengths) / len(lengths)
    std = (sum((length - avg) ** 2 for length in lengths) / len(lengths)) ** 0.5

    if std < 40:
        return {
            "name": "段落长度",
            "found": [{"phrase": f"段落长度标准差={std:.0f}（过小）", "count": 1}],
            "total": 1,
            "score": 20,
        }

    return {"name": "段落长度", "found": [], "total": 0, "score": 0}


def check_ai_phrases_en(prose: str) -> dict:
    """英文 AI 套话：每命中一次扣 6 分，单类最多扣 60（4 处即不达标线）。"""
    lowered = prose.lower()
    found = []
    for phrase in AI_PHRASES_EN:
        count = lowered.count(phrase)
        if count > 0:
            found.append({"phrase": phrase, "count": count})
    total = sum(item["count"] for item in found)
    return {
        "name": "AI 套话（英文）",
        "found": found,
        "total": total,
        "score": min(60, total * 6),
    }


def check_connectives_en(prose: str) -> dict:
    """英文句首连接词堆叠：8 次以内不扣，超出部分每次 2 分，最多 20。

    只数**句首**的 Moreover / Furthermore / Additionally 这类词——它们出现在句中
    是正常行文，密集出现在段首才是模板化节奏。
    """
    counts: Counter[str] = Counter()
    total = 0
    for sentence in prose_sentences_en(prose):
        head = sentence.lstrip(" \t\"'([").lower()
        for connective in CONNECTIVES_EN:
            if not head.startswith(connective):
                continue
            tail = head[len(connective):]
            if tail and tail[0] not in " ,;:":
                continue
            counts[connective] += 1
            total += 1
            break
    excess = max(0, total - CONNECTIVE_FREE)
    return {
        "name": "连接词堆叠（英文）",
        "found": [{"phrase": key, "count": value} for key, value in counts.items()],
        "total": total,
        "score": min(20, excess * 2),
    }


def check_sentence_repetition_en(prose: str) -> dict:
    """英文句式重复：句首 4 词重复 ≥3 次、整句原样重复 ≥2 次才扣分。"""
    sentences = prose_sentences_en(prose)
    if len(sentences) < 5:
        return {"name": "句式重复（英文）", "found": [], "total": 0, "score": 0}

    openings = [" ".join(_LATIN_WORD_RE.findall(sentence.lower())[:4]) for sentence in sentences]
    starts = Counter(openings)
    repeated = {key: value for key, value in starts.items() if key and value >= 3}
    duplicates = {sentence: count for sentence, count in Counter(sentences).items() if count >= 2}

    found = [{"phrase": key, "count": value} for key, value in repeated.items()]
    found += [{"phrase": sentence[:60], "count": count} for sentence, count in duplicates.items()]
    penalty = sum(value - 2 for value in repeated.values()) * 3
    penalty += sum(count - 1 for count in duplicates.values()) * 6
    return {
        "name": "句式重复（英文）",
        "found": found,
        "total": len(found),
        "score": min(45, penalty),
    }


def check_paragraph_length_en(prose: str) -> dict:
    """英文段落长度过于均匀（标准差 <15 词）判 AI 味：正常学术写作的段落长短差异明显。

    段落按**空行**切分，段落内部的硬换行先并成空格——.tex 源码常按 80 列折行，
    按单个 ``\\n`` 切会把一段拆成多段、让"段落均匀"这条规则失效。
    """
    blocks = [re.sub(r"\s*\n\s*", " ", block).strip() for block in re.split(r"\n\s*\n", prose)]
    paragraphs = [
        paragraph
        for paragraph in blocks
        if len(_LATIN_WORD_RE.findall(paragraph)) >= EN_PARAGRAPH_MIN_WORDS
    ]
    if len(paragraphs) < 3:
        return {"name": "段落长度（英文）", "found": [], "total": 0, "score": 0}

    lengths = [len(_LATIN_WORD_RE.findall(paragraph)) for paragraph in paragraphs]
    average = sum(lengths) / len(lengths)
    std = (sum((length - average) ** 2 for length in lengths) / len(lengths)) ** 0.5
    if std < EN_PARAGRAPH_STD_MIN:
        return {
            "name": "段落长度（英文）",
            "found": [{"phrase": f"段落词数标准差={std:.0f}（过小）", "count": 1}],
            "total": 1,
            "score": 20,
        }
    return {"name": "段落长度（英文）", "found": [], "total": 0, "score": 0}


# ── 主流程 ──────────────────────────────────────────────────

def _grade_of(index: int) -> str:
    """按 AI 味指数给出 ASCII 安全的分级标记（cp936 控制台可打印）。"""
    if index < 20:
        return "[PASS] 优秀"
    if index < 50:
        return "[WARN] 一般"
    return "[FAIL] 较差"


def analyze_file(filepath: str | Path, language: str = "zh") -> dict:
    """分析单个文件，返回指数（越低越好）与质量分（越高越好）。

    ``language`` 决定规则集：``zh`` 用中文词表/句式规则，``en`` 用英文套话/连接词/
    句式/段落规则。加权用的长度字段随之切换（中文按字、英文按词）。
    """
    text = read_text(filepath)
    if language == "en":
        prose = extract_prose_en(text)
        checks = [
            check_ai_phrases_en(prose),
            check_connectives_en(prose),
            check_sentence_repetition_en(prose),
            check_paragraph_length_en(prose),
        ]
        words = len(_LATIN_WORD_RE.findall(prose))
    else:
        prose = extract_prose(text)
        checks = [
            check_ai_phrases(text, prose),
            check_template_phrases(text, prose),
            check_problem_list(text, prose),
            check_parallelism_zh(text, prose),
            check_sentence_repetition(text, prose),
            check_paragraph_length(text, prose),
            check_paragraph_uniformity_zh(text, prose),
        ]
        words = 0
    total_score = min(100, sum(check["score"] for check in checks))
    total_issues = sum(check["total"] for check in checks)
    return {
        "file": str(filepath),
        "language": language,
        "total_score": total_score,
        "quality_score": 100 - total_score,
        "total_issues": total_issues,
        "cjk_chars": len(_CJK_RE.findall(prose)),  # 多文件按中文字数加权（zh）
        "words": words,  # 多文件按英文词数加权（en）
        "checks": check_issues(checks),
        "grade": _grade_of(total_score),
    }


def check_issues(checks: list[dict]) -> list[dict]:
    """只保留有命中的检查项，压缩 JSON 体积。"""
    return [
        {
            "name": check["name"],
            "score": check["score"],
            "total": check["total"],
            "found": check["found"][:5],
        }
        for check in checks
        if check["total"] > 0
    ]


def print_report(result: dict, threshold: float) -> None:
    """打印人类可读报告（纯 ASCII 状态标记 + 中文正文，UTF-8 输出）。"""
    print(f"\n{'=' * 60}")
    print(f"AI味检测报告：{Path(result['file']).name}")
    print(f"{'=' * 60}")
    print(f"AI味指数：{result['total_score']}/100 — {result['grade']}")
    print(f"质量分：{result['quality_score']}/100（达标线 {threshold:g}）")
    print(f"问题总数：{result['total_issues']}")
    print()
    for check in result["checks"]:
        print(f"  {check['name']}（扣{check['score']}分）：")
        for item in check["found"]:
            print(f"    - \"{item['phrase']}\" × {item['count']}")
        if check["total"] > len(check["found"]):
            print(f"    ... 还有 {check['total'] - len(check['found'])} 个")
    if not result["checks"]:
        print("  未发现 AI 写作痕迹")
    print()


def _collect_targets(args: argparse.Namespace) -> tuple[list[Path], str | None]:
    """收集待检测 .tex 文件；返回 (文件列表, 错误说明)。"""
    if args.dir and args.files:
        return [], "不能同时指定 --dir 与文件列表（二选一）"
    if args.dir:
        directory = Path(args.dir)
        if not directory.is_dir():
            return [], f"目录不存在: {directory}"
        files = sorted(path for path in directory.rglob("*.tex") if path.is_file())
        if not files:
            return [], f"目录下没有 .tex 文件: {directory}"
        return files, None
    if args.files:
        return [Path(item) for item in args.files], None
    return [], "必须提供 .tex 文件或 --dir 目录"


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="去AI味检测工具（中文/英文论文；输出 AI 味指数与质量分）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "阈值: --threshold 为达标所需的最低质量分（质量分=100-AI味指数），\n"
            "默认读 values/thresholds.json 的 aiTaste.minAvgScore（缺省 80）。\n"
            "规则: auto 按正文主导语言（中文 ≥200 字且按 1 字≈3 词折算仍占优 → 中文词表；\n"
            "否则英文 ≥200 词 → 英文规则）；--language zh/en 可强制指定，但仍受最短正文约束。\n"
            "退出码: 0 通过 / 1 不通过 / 2 输入或环境错误 /\n"
            "3 跳过：正文过短（中文 <200 字且英文 <200 词），无足够文本评估——跳过不是通过。"
        ),
    )
    parser.add_argument("files", nargs="*", help="一个或多个 .tex 文件（多文件按正文长度加权）")
    parser.add_argument("--dir", help="目录下所有 .tex 文件（递归）")
    parser.add_argument(
        "--language",
        choices=("auto", "zh", "en"),
        default="auto",
        help="规则集：auto 按正文主导语言（默认）；zh/en 强制指定，但仍要求正文达到对应语种下限",
    )
    parser.add_argument("--threshold", type=float, default=None, help="达标质量分（默认读 thresholds.json）")
    parser.add_argument("--thresholds", default=None, help="thresholds.json 路径(默认按约定查找)")
    parser.add_argument("--json", action="store_true", help="输出机器可读 JSON")
    return parser


def main() -> None:
    """CLI 入口。"""
    args = _build_parser().parse_args()
    files, error = _collect_targets(args)
    if error:
        payload = {"status": "error", "reason": error}
        if args.json:
            print_json(payload)
        else:
            print(f"[FAIL] {error}")
        sys.exit(EXIT_INPUT)

    # 文件不存在 / 空文件都属输入错误（旧版静默 exit 0）
    problems: list[str] = []
    texts: dict[Path, str] = {}
    for path in files:
        if not path.is_file():
            problems.append(f"文件不存在: {path}")
            continue
        content = read_text(path)
        if not content.strip():
            problems.append(f"空文件: {path}")
        texts[path] = content
    if problems:
        payload = {"status": "error", "reason": "; ".join(problems)}
        if args.json:
            print_json(payload)
        else:
            for problem in problems:
                print(f"[FAIL] {problem}")
        sys.exit(EXIT_INPUT)

    # 适用性：中文占主导走中文词表；否则英文 ≥200 词走英文规则；都不足才 SKIP。
    # --language 只覆盖"选哪种规则"，不豁免最短正文底线。
    stats = language_stats(list(texts.values()))
    forced = None if args.language == "auto" else args.language
    language, not_applicable = detect_language(stats, forced)
    if language is None:
        payload = {
            "status": "skip",
            "reason": not_applicable,
            "files": len(files),
            "language": {"code": None, **stats},
            **stats,
            "passed": False,
        }
        if args.json:
            print_json(payload)
        else:
            print(f"[SKIP] {not_applicable}")
            print("       跳过不等于通过：verify_all 记为 unverified，需人工复核（可用 --soft ai_taste 显式降级）")
        sys.exit(EXIT_SKIP)

    threshold = args.threshold
    if threshold is None:
        threshold = float(get_threshold(load_thresholds(args.thresholds), "aiTaste", "minAvgScore", 80))

    results = [analyze_file(path, language) for path in texts]
    # 多文件按正文长度加权（中文按字、英文按词）：很短的章节不再与长章节等权
    if language == "en":
        weights = [max(1, int(item["words"])) for item in results]
    else:
        weights = [max(1, int(item["cjk_chars"])) for item in results]
    avg_index = round(sum(item["total_score"] * weight for item, weight in zip(results, weights)) / sum(weights), 1)
    avg_quality = round(100 - avg_index, 1)
    passed = avg_quality >= threshold

    if args.json:
        print_json(
            {
                "status": "ok",
                "files": [
                    {
                        "file": item["file"],
                        "index": item["total_score"],
                        "quality": item["quality_score"],
                        "cjk_chars": item["cjk_chars"],
                        "words": item["words"],
                        "grade": item["grade"],
                        "issues": item["checks"],
                    }
                    for item in results
                ],
                "avg_index": avg_index,
                "avg_quality": avg_quality,
                "threshold": threshold,
                "language": {"code": language, **stats},
                "cjk_chars": stats["cjk_chars"],  # 兼容旧键（0.7.4 及以前直接读顶层）
                "latin_words": stats["latin_words"],
                "passed": passed,
            }
        )
    else:
        for result in results:
            print_report(result, threshold)
        print(f"平均 AI 味指数：{avg_index}/100；平均质量分：{avg_quality}/100（达标线 {threshold:g}）")
        print("[PASS] 通过" if passed else "[FAIL] 不通过：AI 味偏重")
    sys.exit(EXIT_OK if passed else EXIT_FAIL)


if __name__ == "__main__":
    main()
