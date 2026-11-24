#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""论文模板静态一致性检查（纯标准库，离线可用，不调用任何 TeX 程序）。

用法：
    python verify_template.py [--tex 论文.tex] [--cls cumcmthesis.cls] [--json]

退出码：0 通过；1 发现问题；2 输入错误（文件不存在 / 无法按 UTF-8 解码）。

检查项：
1. 交叉引用：所有 \\ref/\\eqref/\\cref（含 \\cref{a,b} 多参数与 \\crefrange）目标
   都必须存在对应 \\label；
2. \\label 全局唯一；
3. \\begin{X}/\\end{X} 配对且嵌套正确（verbatim/lstlisting/minted 内容不参与扫描）；
4. 参考文献：thebibliography 内 \\bibitem 覆盖正文全部 \\cite 唯一键；
5. 禁用命令：\\tableofcontents / \\newpage / \\pagebreak（含注释，与
   scripts/review_loop/verify_all.py 的裸字符串匹配保持一致）；
6. 章节层级：首个标题必须是 \\section，且层级只能逐级下降（禁止跳级）；
7. 类文件：fonts/ 依赖必须包在 \\IfFileExists/\\IfFontExistsTF 降级分支内；
   \\crefname 覆盖 equation/figure/table/section/appendix/theorem；
   \\documentclass 与 \\ProvidesClass 名称一致，且不混用 ctexart 与 ctex 包。

输出既可读报告（默认），也可 `--json` 输出
{"status": "pass|fail", "issues": [...], ...}，供 review_loop 当 check 调用。
"""

from __future__ import annotations

import argparse
import bisect
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

# ---------------------------------------------------------------- 常量

#: 模板中禁止出现的命令（verify_all.py 对 论文.tex 做裸字符串匹配，注释里也不行）
FORBIDDEN_COMMANDS = ("\\tableofcontents", "\\newpage", "\\pagebreak")

#: 内容不参与交叉引用/环境扫描的 verbatim 类环境
VERBATIM_ENVS = {"verbatim", "verbatim*", "lstlisting", "minted", "comment"}

#: 需要 \crefname 的类型（cref 统一入口）
CREF_TYPES = ("equation", "figure", "table", "section", "appendix", "theorem")

#: 只接收一个参数的引用命令
_ONE_ARG_REFS = (
    "ref",
    "eqref",
    "pageref",
    "autoref",
    "nameref",
    "vref",
    "cref",
    "Cref",
    "labelcref",
    "namecref",
    "nameCref",
    "cpageref",
    "Cpageref",
)

#: 接收两个参数的区间引用命令
_TWO_ARG_REFS = (
    "crefrange",
    "Crefrange",
    "cpagerefrange",
    "Cpagerefrange",
    "vrefrange",
)

_REF_RE = re.compile(
    r"\\(%s)(?![A-Za-z@])\*?\s*"
    % "|".join(sorted(_ONE_ARG_REFS + _TWO_ARG_REFS, key=len, reverse=True))
)

_LABEL_RE = re.compile(r"\\label\s*\{([^{}]*)\}")
_ENV_RE = re.compile(r"\\(begin|end)\s*\{([^{}]*)\}")
_BEGIN_RE = re.compile(r"\\begin\s*\{([^{}]*)\}")
_INPUT_RE = re.compile(r"\\(?:input|include)\s*\{([^{}]+)\}")
_BIB_RE = re.compile(
    r"\\begin\s*\{thebibliography\}.*?\\end\s*\{thebibliography\}", re.S
)
_BIBITEM_RE = re.compile(r"\\bibitem\s*(?:\[[^\]]*\]\s*)?\{([^{}]*)\}")
_CITE_RE = re.compile(
    r"\\(?:cite|citep|citet|citealp|citealt|citeauthor|citeyear|citeyearpar|"
    r"nocite|upcite|supercite)\*?\s*(?:\[[^\]]*\]\s*)*\{([^{}]*)\}"
)
_HEADING_RE = re.compile(
    r"\\(section|subsection|subsubsection|paragraph|subparagraph)(\*?)\s*"
    r"(?:\[[^\]]*\]\s*)?\{"
)
_HEADING_LEVEL = {
    "section": 1,
    "subsection": 2,
    "subsubsection": 3,
    "paragraph": 4,
    "subparagraph": 5,
}
_HEADING_LABEL = {
    1: "section",
    2: "subsection",
    3: "subsubsection",
    4: "paragraph",
    5: "subparagraph",
}


class InputError(RuntimeError):
    """输入文件缺失或无法解码（退出码 2）。"""


@dataclass
class Issue:
    """一条检查发现。"""

    check: str
    message: str
    file: str = ""
    line: int = 0

    def render(self) -> str:
        """渲染为一行可读文本。"""
        location = f"{self.file}:{self.line}: " if self.file else ""
        return f"[{self.check}] {location}{self.message}"

    def as_dict(self) -> dict[str, object]:
        """渲染为 JSON 对象（供 verify_all 等消费方结构化读取）。"""
        return {
            "check": self.check,
            "message": self.message,
            "file": self.file,
            "line": self.line,
        }


@dataclass
class SourceLine:
    r"""展开 \input 后仍保留来源文件与行号的一行文本。"""

    path: Path
    number: int
    text: str


# ---------------------------------------------------------------- 文本工具


def strip_comment(line: str) -> str:
    """去掉 LaTeX 行内注释；`\\%` 视为转义百分号，不截断。"""
    index = 0
    while True:
        index = line.find("%", index)
        if index < 0:
            return line
        backslashes = 0
        cursor = index - 1
        while cursor >= 0 and line[cursor] == "\\":
            backslashes += 1
            cursor -= 1
        if backslashes % 2 == 0:
            return line[:index]
        index += 1


def read_group(text: str, start: int) -> tuple[str | None, int]:
    """从 start 起跳过空白读取一个平衡花括号组，返回 (内容, 结束后位置)。"""
    cursor = start
    while cursor < len(text) and text[cursor] in " \t\r\n":
        cursor += 1
    if cursor >= len(text) or text[cursor] != "{":
        return None, start
    depth = 0
    begin = cursor + 1
    while cursor < len(text):
        char = text[cursor]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[begin:cursor], cursor + 1
        cursor += 1
    return None, start


def split_keys(raw: str) -> list[str]:
    """拆分 `a,b` 形式的引用键列表。"""
    return [item.strip() for item in raw.split(",") if item.strip()]


class Document:
    """递归展开 \\input 后的整篇文档：带来源行号的文本 + 掩码文本。"""

    def __init__(self, root: Path) -> None:
        if not root.is_file():
            raise InputError(f"主文件不存在：{root}")
        self.root = root
        self.lines: list[SourceLine] = []
        self.expanded_files: list[Path] = []
        self.issues: list[Issue] = []
        self._expand(root, ())
        if not self.lines:
            raise InputError(f"主文件为空：{root}")
        self._mask()

    # -- 展开 ----------------------------------------------------
    def _read(self, path: Path) -> str:
        try:
            return path.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError as error:
            raise InputError(f"无法按 UTF-8 解码：{path}（{error}）") from error
        except OSError as error:
            raise InputError(f"无法读取：{path}（{error}）") from error

    def _resolve_input(self, raw_name: str, base: Path) -> Path | None:
        """按 LaTeX 习惯解析 \\input 文件名（可省略 .tex）。"""
        name = raw_name.strip()
        candidates = [name] if name.endswith(".tex") else [name, name + ".tex"]
        for candidate in candidates:
            path = (base / candidate).resolve()
            if path.is_file():
                return path
        return None

    def _expand(self, path: Path, stack: tuple[Path, ...]) -> None:
        if path in stack:
            self.issues.append(
                Issue("input", f"循环 \\input：{path.name}", str(path), 0)
            )
            return
        if len(stack) > 32:
            self.issues.append(
                Issue("input", f"\\input 嵌套过深（>32）：{path.name}", str(path), 0)
            )
            return
        content = self._read(path)
        if path not in self.expanded_files:
            self.expanded_files.append(path)
        for number, text in enumerate(content.splitlines(), start=1):
            self.lines.append(SourceLine(path, number, text))
            code = strip_comment(text)
            match = _INPUT_RE.search(code)
            if match is None:
                continue
            target = self._resolve_input(match.group(1), path.parent)
            if target is None:
                self.issues.append(
                    Issue(
                        "input",
                        f"\\input 文件不存在：{match.group(1)}",
                        str(path),
                        number,
                    )
                )
                continue
            self._expand(target, stack + (path,))

    # -- 掩码 ----------------------------------------------------
    def _mask(self) -> None:
        """去注释 + 清空 verbatim 类环境内容；保留 \\begin/\\end 行以便配对。"""
        masked: list[str] = []
        in_verbatim: str | None = None
        for line in self.lines:
            code = strip_comment(line.text)
            if in_verbatim is not None:
                if re.search(r"\\end\s*\{" + re.escape(in_verbatim) + r"\}", code):
                    in_verbatim = None
                    masked.append(code)
                else:
                    masked.append("")
                continue
            match = _BEGIN_RE.search(code)
            if match is not None and match.group(1).strip() in VERBATIM_ENVS:
                in_verbatim = match.group(1).strip()
                masked.append(code)
                continue
            masked.append(code)
        self.text = "\n".join(masked)
        self._starts: list[int] = []
        position = 0
        for line in masked:
            self._starts.append(position)
            position += len(line) + 1

    # -- 定位 ----------------------------------------------------
    def where(self, position: int) -> tuple[str, int]:
        """把文本偏移映射回 (文件名, 行号)。"""
        index = bisect.bisect_right(self._starts, position) - 1
        index = max(0, min(index, len(self.lines) - 1))
        line = self.lines[index]
        return line.path.name, line.number

    def add(self, check: str, message: str, position: int | None = None) -> None:
        """按文本偏移追加一条 issue。"""
        if position is None:
            self.issues.append(Issue(check, message))
            return
        file, line = self.where(position)
        self.issues.append(Issue(check, message, file, line))


# ---------------------------------------------------------------- 各检查项


def check_labels(doc: Document) -> dict[str, list[tuple[str, int]]]:
    """收集 \\label，返回 键 -> [(文件, 行号)]。"""
    labels: dict[str, list[tuple[str, int]]] = {}
    for match in _LABEL_RE.finditer(doc.text):
        key = match.group(1).strip()
        labels.setdefault(key, []).append(doc.where(match.start()))
    for key, places in labels.items():
        if len(places) > 1:
            first = f"{places[0][0]}:{places[0][1]}"
            doc.issues.append(
                Issue(
                    "labels",
                    f"\\label{{{key}}} 重复定义（先在 {first}）",
                    places[1][0],
                    places[1][1],
                )
            )
    return labels


def collect_refs(doc: Document) -> list[dict[str, object]]:
    """解析全部引用命令，返回 [{command, target, file, line}]。"""
    refs: list[dict[str, object]] = []
    for match in _REF_RE.finditer(doc.text):
        command = match.group(1)
        arguments: list[str] = []
        cursor = match.end()
        count = 2 if command in _TWO_ARG_REFS else 1
        failed = False
        for _ in range(count):
            value, cursor = read_group(doc.text, cursor)
            if value is None:
                failed = True
                break
            arguments.append(value)
        if failed:
            doc.add("refs", f"\\{command} 参数无法解析", match.start())
            continue
        keys: list[str] = []
        for argument in arguments:
            # \cref/\crefrange 支持逗号分隔多键；\ref 等按整体处理
            keys.extend(split_keys(argument))
        file, line = doc.where(match.start())
        for key in keys:
            if key == "*":
                continue
            refs.append(
                {"command": command, "target": key, "file": file, "line": line}
            )
    return refs


def check_refs(doc: Document, refs: list[dict[str, object]], labels: dict) -> None:
    """引用目标必须存在对应 \\label。"""
    for ref in refs:
        if ref["target"] not in labels:
            doc.issues.append(
                Issue(
                    "refs",
                    f"\\{ref['command']}{{{ref['target']}}} 无对应 \\label（悬空引用）",
                    str(ref["file"]),
                    int(ref["line"]),
                )
            )


def check_environments(doc: Document) -> None:
    """\\begin/\\end 配对与嵌套。"""
    stack: list[tuple[str, int]] = []
    for match in _ENV_RE.finditer(doc.text):
        kind, name = match.group(1), match.group(2).strip()
        if kind == "begin":
            stack.append((name, match.start()))
            continue
        if not stack:
            doc.add("envs", f"多余的 \\end{{{name}}}（没有对应 \\begin）", match.start())
            continue
        expected, begin_position = stack.pop()
        if expected != name:
            begin_file, begin_line = doc.where(begin_position)
            doc.add(
                "envs",
                f"环境嵌套错误：{begin_file}:{begin_line} 的 \\begin{{{expected}}} "
                f"被 \\end{{{name}}} 关闭",
                match.start(),
            )
    for name, position in stack:
        doc.add("envs", f"环境未闭合：\\begin{{{name}}} 缺少 \\end", position)


def check_bibliography(doc: Document) -> tuple[int, list[str]]:
    """参考文献：bibitem 覆盖全部 cite 键。返回 (bibitem 数, 唯一 cite 键)。"""
    regions = _BIB_RE.findall(doc.text)
    if not regions:
        doc.issues.append(Issue("bib", "缺少 thebibliography 环境"))
        bibitems: list[str] = []
    else:
        bibitems = []
        for region in regions:
            bibitems.extend(
                key.strip() for key in _BIBITEM_RE.findall(region) if key.strip()
            )
    cite_keys: list[str] = []
    for match in _CITE_RE.finditer(doc.text):
        for key in split_keys(match.group(1)):
            if key == "*":
                continue
            cite_keys.append(key)
            if key not in bibitems:
                doc.add(
                    "bib",
                    f"\\cite{{{key}}} 在 thebibliography 中没有对应 \\bibitem",
                    match.start(),
                )
    unique_cite = sorted(set(cite_keys))
    if len(bibitems) < len(unique_cite):
        doc.issues.append(
            Issue(
                "bib",
                f"\\bibitem 数量 {len(bibitems)} 少于正文唯一 \\cite 键数 "
                f"{len(unique_cite)}",
            )
        )
    if not bibitems and not unique_cite:
        doc.issues.append(
            Issue(
                "bib",
                "thebibliography 为空且正文无 \\cite：至少补 3 条示例 \\bibitem "
                "并在正文引用，或按 GB/T 7714 填写",
            )
        )
    return len(bibitems), unique_cite


def check_forbidden(doc: Document) -> None:
    """禁用命令（裸文本匹配，注释中出现也算——verify_all.py 就是这么判的）。"""
    for line in doc.lines:
        for command in FORBIDDEN_COMMANDS:
            if command in line.text:
                doc.issues.append(
                    Issue(
                        "forbidden",
                        f"出现禁用命令 {command}（含注释；verify_all.py 对 "
                        f"论文.tex 做裸字符串匹配）",
                        line.path.name,
                        line.number,
                    )
                )


def check_sections(doc: Document) -> list[dict[str, object]]:
    """章节层级：首个标题为 section，且层级只能逐级下降。"""
    tree: list[dict[str, object]] = []
    counters = [0, 0, 0, 0, 0]
    previous_level = 0
    for match in _HEADING_RE.finditer(doc.text):
        command = match.group(1)
        starred = match.group(2) == "*"
        level = _HEADING_LEVEL[command]
        title, _ = read_group(doc.text, match.end() - 1)
        if title is None:
            doc.add("sections", f"\\{command} 标题无法解析", match.start())
            continue
        if previous_level and level > previous_level + 1:
            doc.add(
                "sections",
                f"层级跳跃：\\{command} 直接出现在 "
                f"\\{_HEADING_LABEL[previous_level]} 之后（跳级）",
                match.start(),
            )
        elif not previous_level and level > 1:
            doc.add(
                "sections",
                f"首个标题是 \\{command}，缺少上级 \\section",
                match.start(),
            )
        if not starred:
            counters[level - 1] += 1
            for deeper in range(level, 5):
                counters[deeper] = 0
        number = ""
        if not starred:
            number = ".".join(str(value) for value in counters[:level] if value)
        file, line = doc.where(match.start())
        tree.append(
            {
                "level": level,
                "number": number,
                "title": title.strip(),
                "starred": starred,
                "file": file,
                "line": line,
            }
        )
        previous_level = level
    if not tree:
        doc.issues.append(Issue("sections", "未发现任何 \\section"))
    return tree


def check_cls(cls_path: Path, doc: Document, cls_text: str) -> dict[str, object]:
    """类文件检查：字体降级、crefname、documentclass 一致性、公式图片支持。"""
    lines = cls_text.splitlines()
    issues: list[Issue] = []

    def name() -> str:
        return cls_path.name

    # 1) fonts/ 硬依赖：只允许出现在 \IfFileExists/\IfFontExistsTF 分支里
    for number, line in enumerate(lines, start=1):
        code = strip_comment(line)
        if "fonts/" not in code:
            continue
        window = lines[max(0, number - 4) : number]
        guarded = any(
            ("\\IfFileExists" in item or "\\IfFontExistsTF" in item)
            for item in window
        )
        if not guarded:
            issues.append(
                Issue(
                    "cls",
                    "fonts/ 依赖未包在 \\IfFileExists/\\IfFontExistsTF 降级分支内"
                    "（插件包不携带 fonts/ 目录）",
                    name(),
                    number,
                )
            )

    # 2) \crefname 覆盖所有类型
    for cref_type in CREF_TYPES:
        if not re.search(
            r"\\crefname\s*\{\s*" + re.escape(cref_type) + r"\s*\}", cls_text
        ):
            issues.append(
                Issue(
                    "cls",
                    f"缺少 \\crefname{{{cref_type}}}（\\cref 名称会退化为英文）",
                    name(),
                    0,
                )
            )

    # 3) 图形与图片搜索路径
    if not re.search(r"\\RequirePackage(?:\[[^\]]*\])?\{graphicx\}", cls_text):
        issues.append(Issue("cls", "未加载 graphicx", name(), 0))
    if not re.search(r"\\graphicspath\s*\{\s*\{\s*figures/\s*\}\s*\}", cls_text):
        issues.append(
            Issue("cls", "缺少 \\graphicspath{{figures/}}（图片默认目录）", name(), 0)
        )

    # 4) \documentclass 与 \ProvidesClass 一致；不混用 ctexart + ctex 包
    docclass = None
    match = re.search(
        r"\\documentclass\s*(?:\[[^\]]*\])?\s*\{([^{}]+)\}", doc.text
    )
    if match is not None:
        docclass = match.group(1).strip()
    provided = None
    match = re.search(r"\\ProvidesClass\s*\{([^{}]+)\}", cls_text)
    if match is not None:
        provided = match.group(1).strip()
    stem = cls_path.stem
    if docclass and provided and docclass != provided:
        issues.append(
            Issue(
                "cls",
                f"\\documentclass{{{docclass}}} 与 \\ProvidesClass{{{provided}}} 不一致",
                name(),
                0,
            )
        )
    if docclass and docclass != stem and not docclass.startswith("ctex"):
        issues.append(
            Issue(
                "cls",
                f"\\documentclass{{{docclass}}} 实际加载的不是 {name()}",
                name(),
                0,
            )
        )
    load_class = re.search(
        r"\\LoadClass\s*(?:\[[^\]]*\])?\s*\{([^{}]+)\}", cls_text
    )
    if (
        load_class is not None
        and load_class.group(1).strip().startswith("ctex")
        and re.search(r"\\RequirePackage(?:\[[^\]]*\])?\{ctex\}", cls_text)
    ):
        issues.append(
            Issue(
                "cls",
                "同时 \\LoadClass{ctex*} 与 \\RequirePackage{ctex}（ctex 重复配置）",
                name(),
                0,
            )
        )

    doc.issues.extend(issues)
    return {
        "documentclass": docclass or "",
        "provides": provided or "",
        "issues": [issue.as_dict() for issue in issues],
    }


# ---------------------------------------------------------------- 汇总


def run(tex_path: Path, cls_path: Path) -> dict[str, object]:
    """执行全部检查，返回可 JSON 序列化的报告。"""
    doc = Document(tex_path)
    cls_text = ""
    if not cls_path.is_file():
        raise InputError(f"类文件不存在：{cls_path}")
    try:
        cls_text = cls_path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as error:
        raise InputError(f"无法按 UTF-8 解码：{cls_path}（{error}）") from error

    labels = check_labels(doc)
    refs = collect_refs(doc)
    check_refs(doc, refs, labels)
    check_environments(doc)
    bibitem_count, cite_keys = check_bibliography(doc)
    check_forbidden(doc)
    tree = check_sections(doc)
    cls_info = check_cls(cls_path, doc, cls_text)

    doc.issues.sort(key=lambda item: (item.check, item.file, item.line, item.message))
    status = "fail" if doc.issues else "pass"
    return {
        "status": status,
        "issues": [issue.render() for issue in doc.issues],
        "issue_details": [issue.as_dict() for issue in doc.issues],
        "stats": {
            "files": len(doc.expanded_files),
            "lines": len(doc.lines),
            "labels": len(labels),
            "refs": len(refs),
            "cites": len(cite_keys),
            "bibitems": bibitem_count,
            "sections": sum(1 for node in tree if node["level"] == 1),
        },
        "refs": refs,
        "labels": [
            {"key": key, "file": places[0][0], "line": places[0][1]}
            for key, places in sorted(labels.items())
        ],
        "section_tree": tree,
        "cls": cls_info,
        "tex": str(tex_path),
        "cls_path": str(cls_path),
    }


def display_width(text: str) -> int:
    """粗略计算终端显示宽度（CJK 字符按 2 列）。"""
    return sum(2 if "\u4e00" <= char <= "\u9fff" else 1 for char in text)


def pad(text: str, width: int) -> str:
    """按显示宽度右侧补空格。"""
    return text + " " * max(0, width - display_width(text))


def print_human(report: dict[str, object], tex_path: Path, cls_path: Path) -> None:
    """打印可读报告：引用对照表 + 标签表 + 章节树 + 结论。"""
    stats = report["stats"]
    print("=" * 74)
    print("论文模板静态一致性检查")
    print("=" * 74)
    print(f"主文件：{tex_path}")
    print(f"类文件：{cls_path}")
    print(
        "规模：展开 {files} 个文件 / {lines} 行；label {labels}；引用 {refs}；"
        "cite {cites}；bibitem {bibitems}；section {sections}".format(**stats)
    )

    print("\n-- 交叉引用对照（引用目标 -> \\label 是否存在）" + "-" * 22)
    rows = report["refs"]
    if rows:
        width = max(display_width(str(row["target"])) for row in rows)
        width = max(width, display_width("目标"))
        print(pad("目标", width) + "  状态  引用位置（文件:行）")
        for row in rows:
            exists = any(
                label["key"] == row["target"] for label in report["labels"]
            )
            print(
                pad(str(row["target"]), width)
                + ("  OK    " if exists else "  缺失  ")
                + f"{row['file']}:{row['line']} (\\{row['command']})"
            )
    else:
        print("（无引用命令）")

    print("\n-- \\label 定义表 " + "-" * 44)
    if report["labels"]:
        width = max(display_width(label["key"]) for label in report["labels"])
        width = max(width, display_width("label"))
        print(pad("label", width) + "  位置")
        for label in report["labels"]:
            print(pad(label["key"], width) + f"  {label['file']}:{label['line']}")
    else:
        print("（无 label）")

    print("\n-- 章节树（编号由 section 计数器推导，cls 渲染为中文序号）" + "-" * 10)
    for node in report["section_tree"]:
        indent = "  " * (node["level"] - 1)
        number = node["number"] or "*"
        print(f"{indent}{number} {node['title']}  <{node['file']}:{node['line']}>")
    if not report["section_tree"]:
        print("（无章节）")

    print("\n-- 结论 " + "-" * 52)
    if report["status"] == "pass":
        print(f"PASS：{len(report['issues'])} 个问题")
    else:
        print(f"FAIL：{len(report['issues'])} 个问题")
        for issue in report["issues"]:
            print(f"  - {issue}")
    print("=" * 74)


def main(argv: list[str] | None = None) -> int:
    """CLI 入口。"""
    parser = argparse.ArgumentParser(
        description="论文模板静态一致性检查（不编译 LaTeX）"
    )
    parser.add_argument("--tex", default=None, help="主 .tex 文件（默认 论文.tex）")
    parser.add_argument(
        "--cls", default=None, help="类文件（默认 cumcmthesis.cls）"
    )
    parser.add_argument("--json", action="store_true", help="输出机器可读 JSON")
    args = parser.parse_args(argv)

    try:
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    except (AttributeError, OSError):
        pass

    base = Path(__file__).resolve().parent
    tex_path = Path(args.tex).resolve() if args.tex else base / "论文.tex"
    cls_path = Path(args.cls).resolve() if args.cls else base / "cumcmthesis.cls"

    try:
        report = run(tex_path, cls_path)
    except InputError as error:
        print(f"[输入错误] {error}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print_human(report, tex_path, cls_path)
    return 0 if report["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
