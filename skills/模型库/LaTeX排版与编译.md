---
name: LaTeX排版与编译
code: M32
description: "排版与编译——要写论文.tex、xelatex 报错、三线表/交叉引用/页数控制出问题、或 Phase 3 编译门禁不过时读本篇：模板结构、错误排查表与日志检查。"
tags: [xelatex, cumcmthesis, booktabs, cref, 编译错误]
updated: 2026-11
---

# LaTeX 排版与编译

## 1. 适用场景

- Phase 2.5–4 生成与编译 `论文.tex`（CUMCM `cumcmthesis.cls`，MCM/ICM `mcmthesis`）；
- `xelatex` 报错、引用显示 `??`、中文乱码、Overfull 排版告警；
- 页数与摘要页控制、三线表、`\cref` 交叉引用。

不适用：图本身好不好看（读 `出版级图表规范.md`）；写什么内容（读 `论文架构设计.md`）。

## 2. 数学形式（模板与规则）

多文件架构：`论文.tex` 是外壳（preamble + `\input{}` 链），阶段只填子文件，**不改外壳**。

```
模板/论文/
├── 论文.tex        外壳（不改）
├── 0.摘要.tex      摘要 + \keywords{}
├── 1.问题重述.tex … 9.评价改进.tex
├── 附录.tex
└── cumcmthesis.cls
```

硬规则：①必须 XeLaTeX（中文字体 SimSun/SimKai）；②交叉引用统一 `\cref{}`，禁手写"图 3"；③表格用 booktabs 三线表（`\toprule/\midrule/\bottomrule`），禁竖线；④显示公式末尾按语法加逗号/句号；⑤禁止 `\tableofcontents` 与 `\newpage`；⑥正文 ≤30 页，摘要 = 1 页；⑦**两遍编译**：第一遍写 `.aux`，第二遍才解析引用。

## 3. 求解与实现

Phase 3 门禁命令（两条都必须过）：

```
xelatex -interaction=nonstopmode 论文.tex   # 跑 2 遍
python "$SKILL_ROOT/scripts/check_latex_log.py" 论文.log --expect 0
```

第二句的 `--expect 0` 表示允许 0 处错误；不许再用 `grep -c 'Error'` 之类手写判断。

```latex
\begin{table}[!htbp]
  \centering
  \caption{参数取值}
  \label{tab:par}
  \begin{tabular}{ccl}
    \toprule[1.5pt]
    参数 & 取值 & 说明 \\
    \midrule[1pt]
    $\alpha$ & 0.6 & 目标权重 \\
    \bottomrule[1.5pt]
  \end{tabular}
\end{table}
% 正文引用：如 \cref{tab:par} 所示
```

编译辅助（本地无检查脚本时的降级判断）：

```python
import re, pathlib
log = pathlib.Path("论文.log").read_text("utf-8", errors="ignore")
errs = re.findall(r"^!.*$", log, re.M)
print(len(errs), errs[:3])          # 期望 0
print(len(re.findall(r"Overfull.*$", log, re.M)))   # 仅告警，可修不阻断
```

## 4. 参数与调优

| 项 | 建议 |
|---|---|
| 编译器 | xelatex；pdflatex 需额外中文字体配置，不建议 |
| 编译遍数 | ≥2（有 `\cref`/参考文献时第 3 遍更稳） |
| 图片宽度 | ≤`0.85\linewidth`，避免单图占整页 |
| 表格 | booktabs；列宽用 `p{3cm}`，长表才 `longtable` |
| 公式 | `equation` 编号 / `align` 对齐 / `cases` 分段 / `\bm{}` 粗体 |
| 页数 | 正文 ≤30 页；摘要 1 页（约 800–900 字） |
| 浮位 | `[!htbp]`，并检查是否漂到章末 |
| 字体 | 正文宋体、公式 Times 风格，全文统一 |

## 5. 常见陷阱

| 现象 | 原因 | 修复 |
|---|---|---|
| `Undefined control sequence` | 命令拼错/缺宏包 | 查命令名，补 `\usepackage` |
| `Missing $ inserted` | 数学符号进了文本模式 | 加 `$...$` |
| `Extra alignment tab` | `&` 数与列数不符 | 数列数补齐 |
| `File not found` | 缺 cls/字体/图片 | 补文件或改相对路径 |
| 引用显示 `??` | 只编译一遍 | 再编一遍 |
| 中文显示方块 | 未用 xelatex 或缺字体 | xelatex + SimSun |
| `Overfull hbox` | 行超边距 | 换行/缩公式/`\resizebox` |
| 摘要溢出到第 2 页 | 字数超 1 页 | 删背景句、压方法描述 |
| 图片路径错 | 相对 `求解/问题X/图片/` 写错 | 统一相对 `论文.tex` 的路径 |

## 6. 小结与延伸

交付前固定动作：两遍 xelatex → `check_latex_log.py --expect 0` → 打开 PDF 逐页看引用编号、图表位置、页数、摘要是否 1 页。失败降级：无 TeX 环境时只生成 `.tex` 并在交付说明里标注"未编译"，禁止伪造 PDF。延伸：`出版级图表规范.md`（配图）、`写作-参考文献与引用规范.md`（`thebibliography`）、`竞赛类型适配.md`（赛制页数要求）。
