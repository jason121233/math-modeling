# 论文模板（CUMCM 多文件版）

本目录是 UltraMath 的数学建模竞赛论文模板：`论文.tex` 主文件 + 按节拆分的 `.tex` 子文件 +
`cumcmthesis.cls` 类文件 + 静态自检脚本 `verify_template.py`。

设计目标：**打开即能编译、章节与引用自洽**。所有 `\ref`/`\cref` 都有对应 `\label`，
参考文献与正文 `\cite` 一一对应，无目录页、无章节间强制分页。

> ✅ 本模板已在 **XeLaTeX（XeTeX 3.141592653-2.6-0.999993 / TeX Live 2022，Debian）** 上真实编译验证：连跑两遍，
> **0 个 `!` 错误行、0 个未定义引用、0 个缺字**，输出 8 页；`verify_template.py` 0 issues。
> 详见文末「验证状态」。字体走降级链，缺 Times New Roman / SimSun 时自动落到
> TeX Gyre Termes / Fandol，编译仍可通过（会有 fontspec 提示，不是错误）。

## 1. 文件清单

| 文件 | 作用 |
| --- | --- |
| `论文.tex` | 主文件：元数据、摘要、`\input` 各节、参考文献、附录 |
| `0.摘要.tex` | 摘要正文（≤900 字，单独一页） |
| `1.问题重述.tex` … `9.评价改进.tex` | 正文各节，一个 `\section` 一个文件 |
| `5.1.问题1建模.tex` | 第 5 节下的逐问建模（可复制成 `5.2.问题2建模.tex` 等） |
| `附录.tex` | 源码清单表 + 完整程序（`\lstinputlisting` 或内联 `lstlisting`） |
| `cumcmthesis.cls` | 文档类：版式、字体降级链、`\cref` 名称、封面/摘要结构 |
| `verify_template.py` | 离线静态自检（纯标准库，无需 TeX） |
| `merge_tex.py` | 把多文件合成单文件（**生成物，不要手改**） |
| `format.cls` | 历史副本（旧版类文件），**不要使用**；仅保留给旧工程，见 §7 |

## 2. 编译方式

必须用 **XeLaTeX**（`cumcmthesis.cls` 里有 `\RequireXeTeX`，pdflatex 会直接报错）。

Windows（PowerShell）：

```powershell
cd templates\论文
xelatex -interaction=nonstopmode 论文.tex
xelatex -interaction=nonstopmode 论文.tex    # 第二遍：补齐交叉引用与参考文献
```

Linux / macOS：

```bash
cd templates/论文
xelatex -interaction=nonstopmode 论文.tex
xelatex -interaction=nonstopmode 论文.tex
```

注意事项：

- **跑两遍**：第一遍写 `.aux`（label/cite 映射），第二遍才把 `\cref`、`\cite` 解析成正确编号；
  只跑一遍必然出现 `??` 与 `Reference ... undefined`。
- **不用 bibtex/biber**：模板用 `thebibliography` 手写条目（竞赛论文条目少，手写更可控）。
- **不用 `-shell-escape`**：代码附录用 `listings`，不是 `minted`；若改用 `minted` 必须加
  `-shell-escape` 并装 Python `pygments`，模板默认不这样配。
- 没有 TeX 环境时：**只交付 `.tex`/`.cls` 源码 + 一份说明**，并在说明里写"本机无 TeX，未编译验证"。
  不要用占位 PDF 冒充编译产物。

## 3. 目录约定

```
论文/
├── 论文.tex
├── 0.摘要.tex … 9.评价改进.tex
├── 5.1.问题1建模.tex
├── 附录.tex
├── figures/          # 所有插图（cls 的 \graphicspath 唯一默认目录）
└── code/             # 所有源程序（附录用 \lstinputlisting 引入）
```

- `figures/`：`cumcmthesis.cls` 里 `\graphicspath{{figures/}}`，图片**必须**放这里；
  文件名用英文/数字（避免中文与空格，某些 TeX 发行版对中文文件名不稳）。
- `code/`：`\lstinputlisting[language=Python, caption={问题1求解程序}]{code/问题1_求解.py}`。
  `code/` 不在 `\graphicspath` 里，是 `listings` 按相对路径读取，不受影响。
- 主文件不用绝对路径，全部相对当前目录，保证整个文件夹可搬到任意机器。

### 图表质量要求

- **DPI ≥ 300**（印刷下限）。按 16 cm 版心宽算：像素宽 ≥ 16/2.54×300 ≈ **1890 px**，
  推荐 2000–3000 px。
- 线条图/示意图优先 **PDF（矢量）** 或 PNG；照片用 JPG（质量 ≥ 95）。
- 表格用 `booktabs` 三线表（`\toprule/\midrule/\bottomrule`），**不要竖线**。
- 每张图必须有 `\caption` 和 `\label{fig:...}`，正文用 `\cref{fig:...}` 引用（禁止"如下图"）。

## 4. 字体降级链

插件包**不含 `fonts/` 目录**（见 AGENTS.md），所以类文件不假设任何字体文件存在，逐级降级：

| 用途 | 首选 | 次选 | 兜底 |
| --- | --- | --- | --- |
| 正文西文 | Times New Roman | TeX Gyre Termes | Latin Modern Roman（类默认） |
| 无衬线 | Arial | TeX Gyre Heros | Latin Modern Sans（类默认） |
| 中文楷体 | FandolKai（TeX Live 自带） | `simkai.ttf` / SimKai | ctex `\kaishu` |
| 中文宋体 | FandolSong（TeX Live 自带） | `simsun.ttc` / SimSun | ctex `\songti` |

- 中文主字体由 ctex 的 `fontset=auto` 决定：Windows 用 SimSun，Linux/macOS 用 Fandol；
  类文件里**没有**写死 `fontset=windows`，所以两平台都能编译。
- 判断某字体是否可用：`kpsewhich FandolSong-Regular.otf`（有输出即可用）。
- 缺字体时的编译错误形如 `! Package fontspec Error: The font "Times New Roman" cannot be found`，
  属于 TEX-ERROR；要么装字体，要么把类文件对应 `\setmainfont` 那级删掉（会自动落到下一级）。

## 5. 章节骨架与评分维度

| 节 | 文件 | 必写内容 | 对应评分维度 |
| --- | --- | --- | --- |
| 1 问题重述 | `1.问题重述.tex` | 背景 + 三问复述（用自己的话，不抄题） | 题意理解 |
| 2 问题分析 | `2.问题分析.tex` | 总体思路流程图 `fig:flowchart` + 逐问分析 | 建模思路 |
| 3 模型假设 | `3.模型假设.tex` | 4–6 条，每条说明合理性 | 假设合理性 |
| 4 符号说明 | `4.符号说明.tex` | 符号三线表（`sec:symbols`） | 规范性 |
| 5 模型的建立与求解 | `5.模型建立求解.tex` + `5.1.问题1建模.tex` | 逐问：模型建立（`eq:obj`/`eq:constr`）→ 求解（`eq:lr`）→ 结果 | **建模与求解（核心）** |
| 6 核心公式汇总与建模思路回顾 | `6.核心公式汇总.tex` | 公式清单 + 建模思路串讲 | 建模能力 / 写作规范 |
| 7 算法与建模可行性分析 | `7.可行性分析.tex` | 计算可行性、收敛性与数值稳定性、适定性 | 严谨性 |
| 8 模型检验 | `8.模型检验.tex` | 误差分析 + 敏感性分析（`fig:sensitivity`） | **检验与灵敏度（核心）** |
| 9 模型评价与改进 | `9.评价改进.tex` | 优点 / 缺点 / 改进与推广 | 评价 |
| 参考文献 | `论文.tex` 内 `thebibliography` | 3–15 条 GB/T 7714-2015，与正文 `\cite` 一一对应 | 引用规范 |
| 附录 | `附录.tex` | 文件清单表（`tab:appendix-list`）+ 完整可运行源码 | 附录完整性 |

硬性约定：

- 交叉引用**统一用 `\cref`**，不用裸 `\ref`；label 前缀：`eq:` / `fig:` / `tab:` / `sec:` / `app:` / `thm:`。
- **不放目录页**、**章节之间不强制分页**（`scripts/review_loop/verify_all.py` 的 `check_format`
  会对 `论文.tex` 做裸字符串门禁，出现相应命令即 FAIL）。
- 第 6 节的标题必须逐字为「核心公式汇总与建模思路回顾」（同一门禁要求）。
- 摘要 `abstract` 环境内必须出现阿拉伯数字（如"12.3%"），门禁要求"摘要含数值"。

## 6. 常见编译错误 → 错误码

用随包脚本解析 `.log`：

```powershell
python scripts/check_latex_log.py 论文/论文.log --json
```

退出码 `0` 通过 / `1` 不通过 / `2` 输入错误。`--expect N` 是硬错误条数的**上限**：`errors <= N` 即通过（`0.7.4` 起；旧版要求恰好等于 N，`--expect 2` 遇到 1 个错误反而判不通过）。不给 `--expect` 时取 `values/thresholds.json` 的 `compile.maxErrorLines`（默认 0）。**不要**为了让门禁变绿而调高它——有 `!` 行就该修。

| 日志现象 | 错误码 | 处理 |
| --- | --- | --- |
| 行首 `!`（如 `! LaTeX Error:`、`! Undefined control sequence`） | `TEX-ERROR` | 按报的行号修语法；宏包没加载就先 `\usepackage` |
| `! Package fontspec Error: The font "X" cannot be found` | `TEX-ERROR` | 缺字体：换降级字体，或删掉该级 `\setmainfont` |
| `Missing character: There is no 字 in font ...` | `TEX-FONT-MISSING` | 字体缺字形（常见于中文落进西文字体），改字体或 `\setCJKmainfont` |
| `LaTeX Warning: Reference 'eq:x' on page 1 undefined` | `TEX-REF-UNDEFINED` | 先再编译一遍；仍报则为 label 拼写错误或 label 不在展开范围内 |
| `Overfull \hbox (12.3pt too wide)` | `TEX-OVERFULL` | 信息性警告：缩 `minipage` 宽度、拆公式、或加 `\linebreak` |
| 其它 `LaTeX Warning:` | `TEX-WARN-OTHER` | 信息性，按需处理 |

> 错误码定义以 `scripts/check_latex_log.py` 的实现为准（本文档按当前实现整理）。

## 7. `verify_template.py`：离线静态自检

无需 TeX，纯标准库：

```powershell
python templates/论文/verify_template.py                 # 人类可读报告 + ref/label 对照表 + 章节树
python templates/论文/verify_template.py --json          # 机器可读（供脚本/智能体读取）
python templates/论文/verify_template.py --tex 论文.tex --cls cumcmthesis.cls
```

检查项：

- 所有 `\ref{}`/`\cref{}`（含 `\cref{a,b}` 多参）目标都在 `\label{}` 集合内；
- 所有 `\label` 唯一；
- `\begin{X}`/`\end{X}` 配对（含嵌套，`verbatim`/`lstlisting`/`minted` 内容先掩码）；
- `thebibliography` 内 `\bibitem` 覆盖正文所有 `\cite` 唯一键；
- 不含目录页 / 强制分页命令；
- `\section`/`\subsection`/`\subsubsection` 层级不跳跃（1→2→3，可回退）；
- `cumcmthesis.cls` 不对 `fonts/` 目录硬依赖，且 `\crefname` 覆盖 equation/figure/table/section/appendix/theorem；
- `\documentclass` 与 `ctex` 用法一致（`ctexart` 与 `ctex` 包不混用）。

退出码：`0` 通过 / `1` 有问题 / `2` 输入错误。`--json` 输出
`{"status": "pass|fail", "issues": [...], "issue_details": [...], "stats": {...}}`。
`scripts/review_loop/verify_all.py` **不会自动调用**本脚本，它是一层需要手动补跑的静态自检；
它的 `format` 门只覆盖本脚本最容易出错的三类判定：禁用命令
（`\tableofcontents`/`\newpage`/`\pagebreak`，命令级匹配、注释里的字面量不算）、
按 `\input`/`\include` 递归收集实际参与编译的文件、悬空引用与重复 `\label`。
本脚本多查的是环境闭合、章节层级跳跃、`\bibitem` 覆盖、`\crefname` 覆盖等，两者互补，不必二选一。

## 8. 相关说明

- `format.cls`（约 29 KB）是旧版类文件的**历史副本**，同样 `\ProvidesClass{cumcmthesis}`。
  `scripts/test-lib.mjs` 会检查它存在，所以不能删；但**不要**在 `\documentclass` 里写 `format`，
  统一用 `cumcmthesis`。
- `merge_tex.py` 把多文件合并为单文件（部分学校要求单文件提交或查重），直接运行生成
  `论文_合并.tex` 之类的产物即可；**不要手改生成物**，改源文件后重跑。
- 论文正文里的指导注释（`%` 开头的写作要求）是模板的一部分，正式提交前可以整行删除，
  但删注释不要删 `\label`，否则交叉引用会变成 `??`。

## 9. 验证状态

| 项目 | 状态 | 说明 |
| --- | --- | --- |
| 静态一致性（`verify_template.py`） | ✅ PASS（0 issues） | 引用/label/环境配对/文献/章节层级/字体依赖 |
| `verify_all.check_format` 门禁 | ✅ PASS | 无目录页命令、无强制分页、含核心公式汇总节、摘要含数值 |
| 真实编译（`xelatex`，XeTeX 3.141592653-2.6-0.999993 / TeX Live 2022，Linux） | ✅ **PASS** | 连跑两遍：**8 页**、`!` 错误行 **0**、未定义引用 **0**、`Missing character` **0**；字体走 Fandol 降级链，仅有 fontspec 字重提示（非错误） |
| 真实编译（`tectonic` 单文件二进制） | ⛔ 未采用 | 该机缓存目录写 `AppData` 被拒、bundle 索引下载被重置（`os error 10054`），属 tectonic 网络栈问题；改用 xelatex 已验证，无需 tectonic |

编译产物形态（已实测）：全文 8 页 = 摘要 1 页（含数值）+ 正文 7 页；图 1 与 2.1 标题同页
（第 2 页填满，无大片空白）、附录 A 清单表 + 附录 B 代码清单（`代码 1` 标题已中文化）。

> ⚠️ **模板自带的正文是排版示例，不是真实结果。** 示例里的 12.3% / 82.1% / 1\,864 等
> 数字都是编的，只为展示"数值加粗、逐问一段"的形态。交付前必须整段替换，否则
> `verify_all.py` 的 `placeholder` 检查会判 FAIL 并逐条指出残留位置
> （注意：`format` 检查只要求摘要含数字，占位数字照样能过，不能替代 `placeholder`）。

因此在**字体齐全**的机器上可按 §2 直接编译；缺字体时按 §4 的降级链与 §6 的错误码表处理。
本模板保证的是"结构自洽 + 已在 xelatex 上跑通"，不是"任意发行版零警告"。
