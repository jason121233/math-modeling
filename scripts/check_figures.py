#!/usr/bin/env python3
"""UltraMath — 图表质量审查（10 分制打分，百分制门禁）。

审查维度（每图 10 分，四维上限 3/3/2/2，全部取满才是 10 分）:
  1. 标注完整性 (3分) — 基于源码正则：是否用 savefig 类调用规范保存、是否有轴标签、
     热力图是否带数值标注（找不到对应源码时按中性 2.0/3 计，不因"没有 .py"扣分）；
  2. 配色科学性 (3分) — 红绿同用扣 1 分；非推荐 colormap 每种扣 0.5 分；
  3. 排版审美   (2分) — DPI(0/1/2) + 像素尺寸(0/1) + 背景是否纯白(0/0.5/1)，折算到 2 分；
  4. 技术规范   (2分) — 文件大小/格式。

用法::

    python scripts/check_figures.py 求解/
    python scripts/check_figures.py --dir 求解/ --json
    python scripts/check_figures.py 求解/ --report 审稿结果/图表质量报告.md

v0.7.0 修复:
- 缺少 Pillow/numpy 时统一输出 ``{"status":"skipped","reason":...}`` 并 exit 3，
  不再"一处扣分一处跳过"，skipped 绝不算通过；
- PNG 按扩展名递归收集（可 ``--dir`` / ``--glob`` 指定），空结果 exit 2，
  不再要求目录名含"图片"而静默返回空；
- 默认**不写**任何报告文件，仅 ``--report <path>`` 时落盘；
- 新增 ``--json``；达标线读 values/thresholds.json 的 figures.minAvgScore（百分制）。

v0.7.4 修复:
- 排版审美折算错误：旧版 ``(DPI+尺寸+背景)/3`` 上限只有 1.33/2，任何图都白丢 0.67 分，
  改为 ``/4*2``（四项取满 = 2 分）；
- 非推荐 colormap 的扣分从"标注完整性"挪到"配色科学性"（总分不变，只纠正归属）；
- 源码按 UTF-8(兼容 BOM) → GB18030 → GBK 读取，中文 Windows 另存的 GBK 脚本不再让
  检查器直接崩溃。

退出码: 0 通过 / 1 不通过 / 2 输入或环境错误 / 3 跳过（缺 Pillow/numpy）。
"""

from __future__ import annotations

import argparse
import ast
import os
import re
import sys
import warnings
from datetime import datetime
from pathlib import Path

warnings.filterwarnings("ignore")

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

# ── 依赖探测（Pillow/numpy 仅画质检查需要；缺失即 skipped，不算通过） ──
try:
    from PIL import Image
    import numpy as np

    PIL_AVAILABLE = True
    PIL_IMPORT_ERROR = ""
except Exception as error:  # ImportError 或依赖损坏
    Image = None  # type: ignore[assignment]
    np = None  # type: ignore[assignment]
    PIL_AVAILABLE = False
    PIL_IMPORT_ERROR = f"{type(error).__name__}: {error}"

# ── 配置 ────────────────────────────────────────────────────

# 色盲不安全的配色对 (禁止同时出现的色相组合)
COLORBLIND_UNSAFE_PAIRS = [
    ("red", "green"),
    ("#EE6677", "#228833"),  # Paul Tol Bright red + green
    ("#CC3311", "#117733"),
    ("#B85042", "#7E9B7E"),  # 暖色调 陶土红 + 鼠尾草绿
]

# 推荐 colormap 列表
RECOMMENDED_CMAPS = {
    "cividis", "viridis", "plasma", "inferno", "magma",
    "RdBu_r", "RdBu", "coolwarm", "PiYG", "PRGn",
}

# 最小文件大小 (低于此值认为图表异常)
MIN_FILE_SIZE_KB = 5

# 合理尺寸范围 (像素)
MIN_WIDTH = 600
MIN_HEIGHT = 400

# DPI 部分给满分的最低门槛（低于此值按比例扣分；总门槛由 thresholds minDpi 决定）
DPI_PARTIAL_CREDIT = 150


# ── 检查函数 ────────────────────────────────────────────────

def check_dpi(filepath: str, min_dpi: float = 300) -> dict:
    """检查 DPI（min_dpi 来自 thresholds.figures.minDpi）。

    图片容器存的是有理数，PIL 写 300 dpi 读回常是 299.9994，因此比较时留
    0.5 的容差，避免出现 ``DPI=300 < 300`` 这种自相矛盾的结论。
    """
    try:
        image = Image.open(filepath)
        dpi = image.info.get("dpi") or (72, 72)
        dpi_x = float(dpi[0]) if dpi else 72.0
        width, height = image.size
        meets_min = dpi_x + 0.5 >= min_dpi
        meets_partial = dpi_x + 0.5 >= DPI_PARTIAL_CREDIT
        score = 2.0 if meets_min else (1.0 if meets_partial else 0)
        issues = [] if meets_min else [f"DPI={dpi_x:.0f} < {min_dpi:g}"]
        # DPI 只是元数据，可被改；尺寸过小说明物理尺寸不可能支撑 300 DPI。
        if width < MIN_WIDTH or height < MIN_HEIGHT:
            meets_min = False
            score = 0
            issues.append(f"像素尺寸 {width}×{height} 过小, 与 {dpi_x:.0f} DPI 不匹配")
        return {
            "dpi_x": round(dpi_x, 1),
            "dpi_y": round(float(dpi[1]), 1) if len(dpi) > 1 else round(dpi_x, 1),
            "width": width,
            "height": height,
            "score": score,
            "issues": issues,
        }
    except Exception as error:
        return {"dpi_x": 0, "dpi_y": 0, "width": 0, "height": 0, "score": 0, "issues": [f"无法读取: {error}"]}


def check_file_size(filepath: str) -> dict:
    """检查文件大小（读不到大小时记 0 分并说明，不让检查器崩溃）。"""
    try:
        size_kb = os.path.getsize(filepath) / 1024
    except OSError as error:
        return {"size_kb": 0, "score": 0, "issues": [f"无法读取文件大小: {error}"]}
    issues = []
    score = 2.0
    if size_kb < MIN_FILE_SIZE_KB:
        issues.append(f"文件过小 ({size_kb:.1f}KB < {MIN_FILE_SIZE_KB}KB), 可能空白或损坏")
        score = 0
    elif size_kb < 10:
        issues.append(f"文件偏小 ({size_kb:.1f}KB), 信息量可能不足")
        score = 1.0
    return {"size_kb": round(size_kb, 1), "score": score, "issues": issues}


def check_dimensions(filepath: str) -> dict:
    """检查图片像素尺寸。"""
    try:
        image = Image.open(filepath)
        width, height = image.size
        issues = []
        score = 1.0
        if width < MIN_WIDTH or height < MIN_HEIGHT:
            issues.append(f"尺寸过小 ({width}×{height})")
            score = 0
        return {"width": width, "height": height, "score": score, "issues": issues}
    except Exception as error:
        return {"width": 0, "height": 0, "score": 0, "issues": [f"无法读取尺寸: {error}"]}


def _call_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        parent = _call_name(node.value)
        return f"{parent}.{node.attr}" if parent else node.attr
    return ""


def _string_constants(node: ast.AST, constants: dict[str, str] | None = None) -> list[str]:
    """展开字符串常量、模块级变量、Path(...) 与 / 拼接，拒绝只认裸字符串。"""
    constants = constants or {}
    values: list[str] = []
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        values.append(node.value)
    elif isinstance(node, ast.Name):
        if node.id in constants:
            values.append(constants[node.id])
    elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        for side in (node.left, node.right):
            values.extend(_string_constants(side, constants))
    elif isinstance(node, ast.Call):
        name = _call_name(node.func)
        if name.split(".")[-1] in {"Path", "joinpath", "join"}:
            for arg in node.args:
                values.extend(_string_constants(arg, constants))
        for keyword in node.keywords:
            values.extend(_string_constants(keyword.value, constants))
    elif isinstance(node, ast.JoinedStr):
        for value in node.values:
            values.extend(_string_constants(value, constants))
    elif isinstance(node, ast.FormattedValue):
        values.extend(_string_constants(node.value, constants))
    return values


def _collect_string_constants(tree: ast.AST) -> dict[str, str]:
    constants: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    strings = _string_constants(node.value)
                    if strings:
                        constants[target.id] = strings[-1]
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            strings = _string_constants(node.value) if node.value is not None else []
            if strings:
                constants[node.target.id] = strings[-1]
    return constants


def _reachable_nodes(tree: ast.AST) -> list[ast.AST]:
    """排除 if False:/while False: 等编译期死代码；常量条件只走真分支。"""
    reachable: list[ast.AST] = []

    def visit(node: ast.AST) -> None:
        reachable.append(node)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Module)):
            for child in node.body:
                visit(child)
        elif isinstance(node, ast.If):
            truth = None
            if isinstance(node.test, ast.Constant) and isinstance(node.test.value, bool):
                truth = node.test.value
            branch = node.body if truth is not False else node.orelse
            for child in (node.body if truth is True else node.orelse if truth is False else node.body + node.orelse):
                visit(child)
        elif isinstance(node, (ast.For, ast.AsyncFor, ast.While)):
            for child in node.body + node.orelse:
                visit(child)
        elif isinstance(node, ast.Try):
            for child in node.body + node.orelse + node.finalbody:
                visit(child)
            for handler in node.handlers:
                for child in handler.body:
                    visit(child)
        elif isinstance(node, (ast.With, ast.AsyncWith)):
            for child in node.body:
                visit(child)
        elif isinstance(node, ast.IfExp):
            truth = None
            if isinstance(node.test, ast.Constant) and isinstance(node.test.value, bool):
                truth = node.test.value
            for child in ([node.body] if truth is True else [node.orelse] if truth is False else [node.body, node.orelse]):
                visit(child)
        elif isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            for child in node.generators:
                visit(child.iter)
                for condition in child.ifs:
                    visit(condition)
            if isinstance(node, ast.DictComp):
                visit(node.key); visit(node.value)
            else:
                visit(node.elt)
        else:
            for child in ast.iter_child_nodes(node):
                visit(child)

    visit(tree)
    return reachable


def _py_ast_info(paths: list[str]) -> dict:
    """只认真实调用：注释/普通字符串里的 savefig、图名不算证据。"""
    info = {
        "save_names": set(),
        "has_axis_labels": False,
        "has_heatmap": False,
        "has_value_labels": False,
    }
    save_calls = {"savefig", "save_figure", "save_fig", "to_png", "write_png", "imsave"}
    label_calls = {"set_xlabel", "set_ylabel", "xlabel", "ylabel", "set_title", "title", "text_xy", "draw_text", "suptitle"}
    heatmap_calls = {"imshow", "heatmap", "sns.heatmap"}
    annotate_calls = {"text", "annotate", "heatmap_with_values"}
    for path in paths:
        try:
            tree = ast.parse(read_text(path), filename=path)
        except (OSError, SyntaxError, ValueError):
            continue
        constants = _collect_string_constants(tree)
        for node in _reachable_nodes(tree):
            if not isinstance(node, ast.Call):
                continue
            name = _call_name(node.func)
            tail = name.split(".")[-1]
            if tail in save_calls:
                for arg in node.args:
                    info["save_names"].update(_string_constants(arg, constants))
            if tail in label_calls:
                info["has_axis_labels"] = True
            if tail in heatmap_calls or "heatmap" in name.lower():
                info["has_heatmap"] = True
            if tail in annotate_calls:
                info["has_value_labels"] = True
    return info


def check_py_source(figure_name: str, solve_dir: str, rel_path: str | None = None) -> dict:
    """检查对应 .py 源码中的图表质量信号（正则启发式，加分制）。

    返回 ``score`` = 标注完整性（0–3），``color_score`` = 配色科学性（0–3）；
    两项分开扣分，colormap/红绿问题不再算到标注头上。
    """
    issues: list[str] = []
    label_score = 1.0
    details: dict = {}

    # 按相对路径/图名推断问题号
    qnum = None
    if rel_path:
        match = re.search(r"问题(\d+)", rel_path.replace("\\", "/"))
        if match:
            qnum = match.group(1)
    if qnum is None:
        match = re.match(r"(?:fig|q|图|问题)(\d+)", figure_name)
        if match:
            qnum = match.group(1)
    if qnum is None and solve_dir:
        match = re.search(r"问题(\d+)", str(solve_dir).replace("\\", "/"))
        if match:
            qnum = match.group(1)

    stem = os.path.splitext(os.path.basename(str(figure_name)))[0].lower()

    def mentions_figure(path: str) -> bool:
        try:
            return stem in read_text(path).lower()
        except OSError:
            return False

    matched_sources: list[str] = []
    if qnum:
        qdir = os.path.join(solve_dir, f"问题{qnum}")
        exact = os.path.join(qdir, f"问题{qnum}_求解.py")
        if os.path.exists(exact):
            matched_sources.append(exact)
        elif os.path.isdir(qdir):
            candidates = [
                os.path.join(qdir, name) for name in sorted(os.listdir(qdir)) if name.endswith(".py")
            ]
            matched_sources.extend(path for path in candidates if mentions_figure(path))
        for sub in ("公共模块", "核心理论"):
            subdir = os.path.join(solve_dir, sub)
            if os.path.isdir(subdir):
                candidates = [
                    os.path.join(subdir, name) for name in sorted(os.listdir(subdir)) if name.endswith(".py")
                ]
                matched_sources.extend(path for path in candidates if mentions_figure(path))

    all_code = ""
    if matched_sources:
        for path in matched_sources:
            try:
                all_code += read_text(path) + "\n"
            except OSError:
                continue
    else:
        for root, _, files in os.walk(solve_dir):
            for name in files:
                if name.endswith(".py") and "求解" in name:
                    try:
                        all_code += read_text(os.path.join(root, name)) + "\n"
                    except OSError:
                        continue
        if not all_code:
            # 没有源码不等于图画得差（可能是 Pillow/外部渲染/历史图）。
            # 该维度按中性 2.0/3 计，并在报告里注明"未找到源码"，避免系统性误杀。
            return {
                "score": 2.0,
                "color_score": 3.0,
                "source_missing": True,
                "issues": ["未找到对应 Python 源码，标注完整性按中性 2.0/3 计"],
                "details": {"source_missing": True},
            }

    details["matched_py"] = matched_sources[0] if matched_sources else None
    details["matched_sources"] = matched_sources
    # figure_style 模块不进随包（AGENTS.md 约定），仅作信息记录，不参与计分
    details["uses_figure_style"] = "figure_style" in all_code

    ast_info = _py_ast_info(matched_sources)
    save_names = sorted(ast_info["save_names"])
    target = os.path.basename(str(figure_name))
    matching_saves = [name for name in save_names if os.path.basename(name) == target or target in name]
    if matching_saves:
        details["uses_save_figure"] = True
        details["save_names"] = save_names
        label_score += 0.5
    elif save_names:
        details["uses_save_figure"] = False
        details["save_names"] = save_names
        issues.append("savefig 参数与该图文件名不一致")
    else:
        details["uses_save_figure"] = False
        issues.append("未使用 save_figure() 规范保存图表")

    if ast_info["has_axis_labels"]:
        details["has_axis_labels"] = True
        label_score += 0.5
    else:
        details["has_axis_labels"] = False
        issues.append("图可能缺少轴标签")

    if ast_info["has_heatmap"]:
        if ast_info["has_value_labels"]:
            label_score += 0.5
        else:
            issues.append("热力图缺少数值标注")
            label_score -= 0.5

    # 配色科学性：红绿同用、非推荐 colormap 都只在这一维扣分
    color_score = 3.0
    cmaps_found = re.findall(r"cmap\s*=\s*['\"]([^'\"]+)['\"]", all_code)
    details["cmaps_used"] = list(set(cmaps_found))
    bad_cmaps = [cmap for cmap in dict.fromkeys(cmaps_found) if cmap not in RECOMMENDED_CMAPS and cmap not in {"gray", "Greys"}]
    if bad_cmaps:
        issues.append(f"非推荐 colormap: {bad_cmaps}")
        color_score -= 0.5 * len(bad_cmaps)

    red_patterns = r"#B85042|#EE6677|#CC3311|TERRACOTTA|terracotta|WARM\[0\]"
    green_patterns = r"#7E9B7E|#228833|#117733|SAGE|sage|WARM\[1\]"
    has_red = bool(re.search(red_patterns, all_code))
    has_green = bool(re.search(green_patterns, all_code))
    details["colorblind_safe"] = not (has_red and has_green)
    if has_red and has_green:
        issues.append("代码中同时使用红绿色, 可能色盲不友好")
        color_score -= 1.0

    label_score = max(0, min(3.0, label_score))
    color_score = max(0, min(3.0, color_score))
    return {
        "score": round(label_score, 1),
        "color_score": round(color_score, 1),
        "issues": issues,
        "details": details,
    }


def check_background_color(filepath: str) -> dict:
    """检查 PNG 背景色是否为纯白（采样四角 + 四边中点）。"""
    try:
        image = Image.open(filepath).convert("RGB")
        array = np.array(image)
        height, width = array.shape[:2]
        corners = [
            array[0, 0], array[0, width - 1], array[height - 1, 0], array[height - 1, width - 1],
            array[0, width // 2], array[height - 1, width // 2], array[height // 2, 0], array[height // 2, width - 1],
        ]
        average_corner = np.mean(corners, axis=0)
        red, green, blue = average_corner
        issues: list[str] = []
        if red >= 250 and green >= 250 and blue >= 250:
            if red == 255 and green == 255 and blue == 255:
                return {"is_pure_white": True, "dominant_bg": "#FFFFFF", "score": 1.0, "issues": []}
            hex_color = f"#{int(red):02X}{int(green):02X}{int(blue):02X}"
            issues.append(f"背景色为 {hex_color}（非纯白 #FFFFFF）, 可能为暖白底色")
            return {"is_pure_white": False, "dominant_bg": hex_color, "score": 0.5, "issues": issues}
        hex_color = f"#{int(red):02X}{int(green):02X}{int(blue):02X}"
        return {"is_pure_white": False, "dominant_bg": hex_color, "score": 0.5, "issues": [f"背景色 {hex_color} 偏离白色较远"]}
    except Exception as error:
        return {"is_pure_white": False, "dominant_bg": "unknown", "score": 0, "issues": [f"背景色检查失败: {error}"]}


def check_unicode_boxes(filepath: str) -> dict:
    """信息性检查：极端像素（几乎纯黑/纯白）占比过高，疑似空白或字体方块。

    这不是判别式检查（无法替代 OCR 识别 Unicode 方块），因此只在极端占比时
    给出提示，不再把正常白底图误报为"疑似方块"。
    """
    try:
        image = Image.open(filepath).convert("RGB")
        array = np.array(image)
        gray = np.mean(array, axis=2)
        dark_ratio = float((gray < 10).sum()) / gray.size
        white_ratio = float((gray > 245).sum()) / gray.size
        extreme = dark_ratio + white_ratio
        # 折线图/散点图本来就有大量白底（95% 很常见），不能一过 85% 就判空白。
        # 99.3% 白底 + 一条细线仍可能被当成“正常图”；阈值收到 99.0%。
        if extreme > 0.99:
            return {
                "has_boxes": True,
                "ratio": round(extreme * 100, 1),
                "score": 0,
                "issues": [f"极端像素占比 {extreme * 100:.1f}%（疑似空白/损坏）"],
            }
        return {"has_boxes": False, "ratio": round(extreme * 100, 1), "score": 1.0, "issues": []}
    except Exception as error:
        return {"has_boxes": False, "ratio": 0, "score": 0, "issues": [f"像素检查失败: {error}"]}


def _source_mentions_figure(sources: list[str], figure_name: str) -> bool:
    """图名必须出现在真实 savefig/to_png 调用参数里；普通字符串/注释不算。"""
    stem = os.path.splitext(figure_name)[0]
    pattern = re.compile(r"(?<![A-Za-z0-9])" + re.escape(stem) + r"(?![A-Za-z0-9])")
    for path in sources:
        try:
            tree = ast.parse(read_text(path), filename=path)
        except (OSError, SyntaxError, ValueError):
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            tail = _call_name(node.func).split(".")[-1]
            if tail not in {"savefig", "save_figure", "save_fig", "to_png", "write_png", "imsave"}:
                continue
            for arg in node.args:
                if any(pattern.search(value) or value.endswith(figure_name) for value in _string_constants(arg)):
                    return True
    return False


def generate_report(png_files: list[str], solve_dir: str, thresholds: dict | None = None) -> dict:

    """生成完整审查报告。"""
    min_dpi = float(get_threshold(thresholds, "figures", "minDpi", 300))
    results = []
    total_score = 0.0

    for png_path in png_files:
        name = os.path.basename(png_path)
        rel_path = os.path.relpath(png_path, solve_dir)

        dpi_info = check_dpi(png_path, min_dpi)
        size_info = check_file_size(png_path)
        dim_info = check_dimensions(png_path)
        bg_info = check_background_color(png_path)
        py_info = check_py_source(name, solve_dir, rel_path)
        if (
            len(png_files) > 1
            and py_info.get("details", {}).get("matched_sources")
            and not _source_mentions_figure(py_info["details"]["matched_sources"], name)
        ):
            py_info["score"] = 0
            py_info.setdefault("issues", []).append(f"绘图源码未保存/映射到 {name}")
            py_info.setdefault("details", {})["source_unmapped"] = True
        unicode_info = check_unicode_boxes(png_path)

        # 排版审美（上限 2 分）：DPI(0–2) + 尺寸(0–1) + 背景(0–1) 三项合计上限 4，折算到 2 分。
        # 旧版 /3 的上限只有 1.33，任何图都会白丢 0.67 分。
        layout_score = round((dpi_info["score"] + dim_info["score"] + bg_info["score"]) / 4 * 2, 1)
        dim_scores = {
            "标注完整性": round(py_info["score"], 1),
            "配色科学性": round(py_info.get("color_score", 3.0), 1),
            "排版审美": layout_score,
            "技术规范": round(size_info["score"], 1),
        }
        dim_scores["标注完整性"] = max(0, min(3, dim_scores["标注完整性"]))
        dim_scores["配色科学性"] = max(0, min(3, dim_scores["配色科学性"]))
        dim_scores["排版审美"] = max(0, min(2, dim_scores["排版审美"]))
        dim_scores["技术规范"] = max(0, min(2, dim_scores["技术规范"]))

        overall = round(sum(dim_scores.values()), 1)
        total_score += overall

        all_issues = (
            dpi_info.get("issues", [])
            + size_info.get("issues", [])
            + dim_info.get("issues", [])
            + bg_info.get("issues", [])
            + py_info.get("issues", [])
            + unicode_info.get("issues", [])
        )
        grade = "A" if overall >= 8 else ("B" if overall >= 6 else ("C" if overall >= 4 else "D"))
        results.append(
            {
                "file": rel_path,
                "name": name,
                "overall": overall,
                "grade": grade,
                "dimensions": dim_scores,
                "dpi": dpi_info.get("dpi_x", 0),
                "size_kb": size_info.get("size_kb", 0),
                "issues": all_issues,
                "details": py_info.get("details", {}),
            }
        )

    avg_score = round(total_score / len(results), 1) if results else 0
    return {
        "results": results,
        "avg_score": avg_score,
        "total_figures": len(results),
        "min_dpi": min_dpi,
        "grade_distribution": {
            "A": sum(1 for item in results if item["grade"] == "A"),
            "B": sum(1 for item in results if item["grade"] == "B"),
            "C": sum(1 for item in results if item["grade"] == "C"),
            "D": sum(1 for item in results if item["grade"] == "D"),
        },
    }


def render_markdown(report: dict, solve_dir: str, min_score: float, hard_failures: list[str] | None = None) -> str:
    """生成 Markdown 报告（仅在 --report 时落盘）。"""
    failures = hard_failures or []
    average_100 = round(report["avg_score"] * 10, 1)
    lines = [
        "# [CHART] 图表质量审查报告",
        "",
        f"**审查时间**: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"**审查目录**: `{solve_dir}`",
        f"**图表总数**: {report['total_figures']}",
        f"**平均分**: {report['avg_score']}/10（{average_100:.0f}/100，达标线 {min_score:g}）",
        "",
        "## 等级分布",
        "| 等级 | 数量 |",
        "|------|------|",
    ]
    distribution = report["grade_distribution"]
    for grade in ["A", "B", "C", "D"]:
        lines.append(f"| {grade} | {distribution[grade]} |")
    lines.append("")
    gate_tier = "[脚本验证]"
    gate_explain = (
        "DPI/尺寸/文件大小: 确定性检查 | "
        "源码分析(colormap/标注/配色): 基于正则模式匹配的启发式检查 | "
        "极端像素: 像素分布分析"
    )
    if average_100 >= min_score and not failures:
        lines.append(f"[PASS] **通过** {gate_tier} — 图表质量达标, 可以进入论文写作阶段")
    elif average_100 >= max(0, min_score - 20):
        lines.append(f"[WARN] **需改进** {gate_tier} — 图表质量一般, 建议修复后再进入 Phase 3")
    else:
        lines.append(f"[FAIL] **不通过** {gate_tier} — 图表质量不足, 必须修复后重新审查")
    if failures:
        lines.append("")
        lines.append("**硬失败项**（平均分不能掩盖）:")
        for failure in failures:
            lines.append(f"- {failure}")
    lines.extend(["", f"> [INFO] {gate_explain}", "", "## 逐图详情", ""])

    for item in report["results"]:
        marker = {"A": "[A]", "B": "[B]", "C": "[C]", "D": "[D]"}.get(item["grade"], "[?]")
        lines.append(f"### {marker} {item['name']} — {item['overall']}/10 ({item['grade']})")
        lines.append("")
        lines.append(f"- **文件**: `{item['file']}`")
        lines.append(f"- **DPI**: {item['dpi']:.0f} | **大小**: {item['size_kb']}KB")
        lines.extend(["", "| 维度 | 得分 |", "|------|------|"])
        for dim, score in item["dimensions"].items():
            lines.append(f"| {dim} | {score} |")
        lines.append("")
        if item["issues"]:
            lines.append("**问题清单**:")
            for issue in item["issues"]:
                lines.append(f"- {issue}")
            lines.append("")

    all_issues: list[str] = []
    for item in report["results"]:
        all_issues.extend(item["issues"])
    if all_issues:
        unique_issues = list(dict.fromkeys(all_issues))
        lines.append(f"## [FIX] 待修复问题汇总 ({len(unique_issues)} 项)")
        for index, issue in enumerate(unique_issues, 1):
            lines.append(f"{index}. {issue}")
    lines.extend(["", "---", "*报告由 check_figures.py 自动生成*"])
    return "\n".join(lines)


def _collect_pngs(root: Path, pattern: str) -> list[Path]:
    """按扩展名/自定义 glob 递归收集图片（不依赖目录名）。"""
    if pattern.replace("*", "").replace("/", "").lower() in {"", ".png"}:
        return sorted(
            path for path in root.rglob("*") if path.is_file() and path.suffix.lower() == ".png"
        )
    return sorted(path for path in root.rglob(pattern) if path.is_file())


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="图表质量自动审查（10 分制维度分，百分制门禁）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "默认递归收集目录下所有 *.png，不写任何文件；需要报告时用 --report。\n"
            "达标线默认读 values/thresholds.json 的 figures.minAvgScore（百分制）。\n"
            "退出码: 0 通过 / 1 不通过 / 2 输入或环境错误 / 3 跳过（缺 Pillow/numpy）。"
        ),
    )
    parser.add_argument("dir", nargs="?", help="待审查目录（如 求解/）")
    parser.add_argument("--dir", dest="dir_option", help="待审查目录（与位置参数等价）")
    parser.add_argument("--glob", default="*.png", help="相对目录的匹配模式（默认递归 *.png）")
    parser.add_argument("--report", default=None, help="将 Markdown 报告写到该路径（默认不写）")
    parser.add_argument("--min-score", type=float, default=None, help="百分制达标线（默认读 thresholds.json）")
    parser.add_argument("--thresholds", default=None, help="thresholds.json 路径(默认按约定查找)")
    parser.add_argument("--json", action="store_true", help="输出机器可读 JSON")
    return parser


def audit_figure_references(root: Path) -> list[str]:
    """P3-05：PNG 是否被正文 \\includegraphics 引用；孤立图给出警告（不直接改分数）。"""
    paper_dirs = [root / "论文", root.parent / "论文", root.parent.parent / "论文"]
    tex_files: list[Path] = []
    for directory in paper_dirs:
        if directory.is_dir():
            tex_files.extend(sorted(directory.glob("*.tex")))
    if not tex_files:
        return []
    text = "\n".join(read_text(path) for path in tex_files if path.is_file())
    warnings: list[str] = []
    for png in _collect_pngs(root, "*.png"):
        stem = png.stem
        if not re.search(r"includegraphics(?:\[[^\]]*\])?\{[^}]*" + re.escape(stem) + r"[^}]*\}", text):
            warnings.append(f"{png.name} 未在论文 \\includegraphics 中引用（孤立图）")
    return warnings


def main() -> None:
    """CLI 入口。"""
    parser = _build_parser()
    args = parser.parse_args()
    target = args.dir or args.dir_option
    if not target:
        parser.print_help()
        sys.exit(EXIT_INPUT)
    root = Path(target)
    if not root.is_dir():
        payload = {"status": "error", "reason": f"目录不存在: {root}"}
        if args.json:
            print_json(payload)
        else:
            print(f"[FAIL] 目录不存在: {root}")
        sys.exit(EXIT_INPUT)

    png_files = _collect_pngs(root, args.glob)
    if not png_files:
        payload = {"status": "error", "reason": f"未找到匹配 {args.glob} 的图表: {root}"}
        if args.json:
            print_json(payload)
        else:
            print(f"[FAIL] 未找到匹配 {args.glob} 的图表: {root}")
        sys.exit(EXIT_INPUT)

    if not PIL_AVAILABLE:
        payload = {
            "status": "skipped",
            "reason": f"缺少 Pillow/numpy，无法做图表质量检查: {PIL_IMPORT_ERROR}",
            "total_figures": len(png_files),
        }
        if args.json:
            print_json(payload)
        else:
            print(f"[SKIP] {payload['reason']}")
            print("       安装: pip install Pillow numpy（离线见 requirements.txt 注释）")
        sys.exit(EXIT_SKIP)

    thresholds = load_thresholds(args.thresholds)
    report = generate_report([str(path) for path in png_files], str(root), thresholds)
    min_score = args.min_score
    if min_score is None:
        min_score = float(get_threshold(thresholds, "figures", "minAvgScore", 80))
    average_100 = round(report["avg_score"] * 10, 1)
    min_image = float(get_threshold(thresholds, "figures", "minImageScore", 60))
    min_dpi = float(get_threshold(thresholds, "figures", "minDpi", 300))
    require_source = bool(get_threshold(thresholds, "figures", "requireSource", True))
    hard_failures: list[str] = []
    for item in report["results"]:
        if item["overall"] * 10 < min_image:
            hard_failures.append(f"{item['file']} 仅 {item['overall']:g}/10（逐图下限 {min_image:g}/100）")
        if float(item.get("dpi") or 0) + 0.5 < min_dpi:
            hard_failures.append(f"{item['file']} DPI={item.get('dpi') or 0:g} < {min_dpi:g}")
        issues = " ".join(item.get("issues", []))
        if any(marker in issues for marker in ("极端像素", "疑似空白", "文件过小", "尺寸过小", "无法读取")):
            hard_failures.append(f"{item['file']} 空白/损坏/尺寸异常")
        if require_source and item.get("details", {}).get("source_missing"):
            hard_failures.append(f"{item['file']} 未找到绘图源码")
    passed = average_100 >= min_score and not hard_failures
    reference_warnings = audit_figure_references(root)

    report_path = None
    if args.report:
        report_path = Path(args.report)
        if report_path.is_dir():
            report_path = report_path / "图表质量报告.md"
        report_path.parent.mkdir(parents=True, exist_ok=True)
        markdown = render_markdown(report, str(root), min_score, hard_failures)
        with open(report_path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(markdown)

    if args.json:
        payload = {
            "status": "ok",
            **report,
            "avg_score_100": average_100,
            "min_score": min_score,
            "min_image_score": min_image,
            "hard_failures": hard_failures,
            "reference_warnings": reference_warnings,
            "passed": passed,
            "report": str(report_path) if report_path else None,
        }
        print_json(payload)
    else:
        print(f"[SCAN] 扫描到 {len(png_files)} 张图")
        distribution = report["grade_distribution"]
        print(
            "[CHART] 平均分: "
            f"{report['avg_score']}/10（{average_100:.0f}/100，达标线 {min_score:g}） | "
            f"A:{distribution['A']} B:{distribution['B']} C:{distribution['C']} D:{distribution['D']}"
        )
        if report_path:
            print(f"[REPORT] 报告已保存: {report_path}")
        if hard_failures:
            for failure in hard_failures[:5]:
                print(f"[FAIL] {failure}")
        print("[PASS] 图表质量达标" if passed else "[FAIL] 图表质量未达标")
    sys.exit(EXIT_OK if passed else EXIT_FAIL)


if __name__ == "__main__":
    main()
