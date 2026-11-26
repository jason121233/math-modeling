---
name: ultramath
description: "数学建模竞赛全流程求解——用户贴出赛题、要建模/推导/编码/写论文/评审，或只问「这题该用什么方法」时触发：按 Phase 0–4 路由，按需加载 43 篇模型库。"
---

# UltraMath 主入口

5 角色预设（主控/数学家/工程师/作家/审稿人）+ 43 篇领域模型库（编号 M01–M43），覆盖 读题 → 框架 → 推导 → 编码 → 验算 → 论文 → 审稿 全流程。本文件是每会话注入的入口，只讲**怎么路由、怎么取知识、门禁是什么**；方法细节一律从模型库按需读取。引用模型库时写编号 + 篇名，如「模型库 M18《机理分析类》」。

## 0. 入口识别与目录契约

**目录契约**（两个根必须不同，混用会污染技能包）：

- `SKILL_ROOT` = `~/.dsh/skills/ultramath`（Windows: `%USERPROFILE%\.dsh\skills\ultramath`）——**只读**，含 `SKILL.md`、`模型库/`、`templates/`、`values/`、`scripts/`，禁止写入或覆盖。
- `PROJECT_ROOT` = 当前工作目录（用户题目目录）——**可写**，产物写在 `PROJECT_ROOT/求解/`、`PROJECT_ROOT/论文/`、`PROJECT_ROOT/审稿/`；必须 ≠ `SKILL_ROOT`。
- 输入附件只读；要改模板先复制到 `PROJECT_ROOT`。
- 门禁脚本两种布局都认：产物直接在 `PROJECT_ROOT` 下，或下沉一层放在 `PROJECT_ROOT/<题号>/`（多题并行时推荐后者）。定位以"目录里有没有 `求解/` 或 `论文/`"为准：`PROJECT_ROOT/2026A/` 里只放了赛题 PDF、产物写在 `PROJECT_ROOT/求解/` 时，`verify_all.py 2026A --root .` 查的仍然是 `PROJECT_ROOT`。

**入口识别**（先判断用户处在哪一步，不要强制重跑全流程）：

| 用户当前状态 | 从哪里开始 |
|---|---|
| 贴出新题 / "开始求解" / 全流程 | Phase 0 框架设计 |
| 已有框架设计，要推导 | Phase 1 |
| 已有推导，要编码求解 | Phase 2 |
| 已有代码与结果，要验算 | Phase 2.5 |
| 已有全部求解产物，要论文 | Phase 3 |
| 已成稿，只要评审收敛 | Phase 4 |
| 只问选型 / 单个模型怎么实现 | 只查 §3 索引加载 1–3 篇，直接回答，不启动流程 |

判断依据：看 `PROJECT_ROOT` 下已有产物（`求解/模型推导/`、`求解/问题X/`、`论文/*.tex`）与用户原话，二者取更靠后者。

## 1. 角色分工

| 角色 | 做什么 | 什么时候派给它 |
|---|---|---|
| 主控 Lead | 读题、分派、守门禁、协调回退、交付 | 始终（会话主预设） |
| 数学家 M（`ultramath-mathematician`） | 数据质量预检、假设、建模、推导、写推导文件 | Phase 0–1，或结果异常需重新推导 |
| 工程师 E（`ultramath-engineer`） | 写代码、**必须实际运行**、产出 CSV/PNG、自查 | Phase 2 与任何需要跑数的修复 |
| 作家 W（`ultramath-writer`） | 读推导与结果写 LaTeX、编译、语言润色 | Phase 3，或 Phase 4 退回的文字项 |
| 审稿人 R（`ultramath-reviewer`） | 逐项检查、盲评打分、阻断项一票否决 | Phase 4，与 Phase 2.5 的仲裁 |

## 2. 五阶段门禁

```
Phase 0 框架 → Phase 1 推导 → Phase 2 逐题编码 → Phase 2.5 独立验算 → Phase 3 论文 → Phase 4 审稿（可回退）
```

| 阶段 | 必做产物 | 门禁 |
|---|---|---|
| Phase 0 | `求解/模型推导/框架设计.md`：①一句话核心思想 ②核心量(≤3) ③N 问递进表（N = 题目实际小问数） ④命题树(≤2 层) | 四条齐才能进 Phase 1 |
| Phase 1 | `求解/模型推导/问题X_数学推导.md`：量纲、假设[强]/[弱]、方法理由与备选 | 每题一份，缺则回补 |
| Phase 2 | `求解/问题X/问题X_求解.py` + `结果/*.csv` + `图片/*.png` | `py_compile` 通过 → **实际运行** → 产物非空；禁止"待运行" |
| Phase 2.5 | `求解/verifier-report.md`：独立复算记录 + 一行 `分歧率：x%`（取 10–30% 档时还须写仲裁结论：采信谁、依据是什么） | 报告 ≥100 字符；分歧 **<10% PASS**；**10–30% SUSPECT**，没有仲裁结论不过（带证据定位谁错）；**>30% FAIL 回退 Phase 2** |
| Phase 3 | `论文/论文.tex` → `论文/论文.pdf` | `xelatex` 连跑 **2 遍** + `python "$SKILL_ROOT/scripts/check_latex_log.py" 论文.log --expect 0`（`--expect 0` = 允许的 `^!` 错误行数**上限**为 0，不是"日志里找 expect 字样"） |
| Phase 4 | `审稿/seat-{a,b,c}.json` 三席盲评 + `审稿/修复记录.md` | **任一席加权总分 ≥85 且该席无单维 <70 视为国一档**；**任一席 <70，或任一席 `blockers` 非空，即不通过**（阻断项一票否决，加权分不能抵消）；**席间同维差 >20 分**视为证据冲突，带证据重评，不取平均；机器判定用 `blind_review.py`（见下） |

### 2.1 写作阶段硬规则（R1–R7，Phase 3 必读）

1. **数字只有一个源**：正文、摘要、表格、图注、附录里的每个数字都来自 `results/numbers.json` 或 `求解/**/冻结数字.json`，用 `{{key}}` 占位；正文禁止手打数字（年份、页码、法条号、税率档位除外，且不得冒充结果）。
2. **顺序不能换**：`spec.yaml → 代码 → numbers.json → 表/图 → 正文 → 摘要`。表必须在正文之前生成；摘要在正文之后写，只能引用正文已出现的 key，摘要出现正文没有的数字 = 失败。
3. **引用是工作流，不是装饰**：每个事实性 claim 写成 `{cite:key}`；文献表只从被引集合生成；禁止 `[ ]`、`[ , ]`；访问日期不得晚于提交日期；机构名/统计数字所在句必须有 cite。
4. **方法声明绑实现**：方法段由 `spec.yaml` 渲染——模型类型、估计量、标准误、参数范围、单位、样本量必须与代码一致；写 `estimated` 就必须有 fit 产物；写 `nested logit` 就必须有 nest 参数与 nest 划分；单位必须跟数值一起写（元/万元/亿元/USD bn）。
5. **结论形容词过阈值**：`robust` 仅当 (区间上界−下界)/点估计 ≤20%；`halves / more than halves` 仅当降幅 ≥50%；`dominates` 仅当两维都不劣且至少一维严格优；`beats` 必须同口径 + MAE/RMSE，不能只给被低基数放大的相对指标；`traceable` 仅当注册表覆盖率 100% 且 G1 通过。
6. **全局账本唯一**：同一参数只定义一次、一个值、一个单位、一个 baseline；每问开头列出用到的全局 key 与本问新增假设；符号表 100% 覆盖、一符一义；同一 key 不允许在第二处重新定义。
7. **承诺必须交付**：正文每个“见 §X / 表 N / 图 N / 附录 X”都要解析到真实对象；附录给“脚本 → 产物 → 图表号”映射；承诺过的情景/附表/完整信必须真的存在。

### 2.2 Phase 4 定稿前自检 12 问

1. 全文数字能否 100% 回溯到 `numbers.json`？（G1 / `traceability`）
2. 摘要里有没有正文没有的数字或结论？（G2，暂人工）
3. 有没有空引用、未被引文献、晚于提交日的访问日期？（G3 / `citations`）
4. 每个 `estimated / nested / HAC / exact` 是否与 spec/代码一致？（G4，暂人工）
5. 每个 `robust / halves / dominates` 是否过阈值？（G5，暂人工）
6. 同一参数是否在不同问里取了不同值/不同基线？（G6）
7. 同一符号是否有多义？（G6）
8. 每个“见 X”是否存在？（G7）
9. 表 15 式的敏感性区间是否真的来自对应参数扫描，而不是复用 MC 区间？
10. 承诺的情景/附表/完整信是否真的交付？
11. 单位是否跟数值一起写（元/万元/亿元/USD bn）？
12. 公式上标是否在编译后的 PDF 里还在（γ²、R²、P_max）？

**阈值以 `$SKILL_ROOT/values/thresholds.json` 为准**（本表数值与之一致；两者冲突时以该文件为唯一来源）。门禁未过不得进下一阶段；回退只修问题，不重做全新推导。进度维护在 `求解/进度.md`。

**一键跑确定性门禁**（在 `PROJECT_ROOT` 内执行；覆盖编译日志、代码、格式与交叉引用、占位残留、图表、AI 味、注册值覆盖、数字回溯、引用、跨位置一致性十项；2026C 另加领域门，共 11 项）：

```
# 产物直接在 PROJECT_ROOT 下（求解/、论文/）——题号只用于报告标注
python "$SKILL_ROOT/scripts/review_loop/verify_all.py" . --root .
# 产物在 PROJECT_ROOT/2026A/ 下（多题并行）
python "$SKILL_ROOT/scripts/review_loop/verify_all.py" 2026A --root .
```

G1 / G3 也可单独跑（只读，退出码 0 通过 / 1 不通过 / 2 输入错误 / 3 未能验证）：

```
python "$SKILL_ROOT/scripts/check_numbers.py" 2026A --root .        # G1：全文数字回溯 numbers.json
python "$SKILL_ROOT/scripts/check_citations.py" 2026A --root . --submission-date 2025-09-30  # G3
```

`<题号>` 只负责定位：`--root` 下有同名目录且含 `求解/` 或 `论文/` 就用它；否则只要 `--root` 本身是工作区就用它；两处都不是才报"工作区不存在"。`--json` 出机器可读报告；`--soft figures` 把 `figures` 的失败降级为 WARN、其 SKIP/N/A 也不再阻断；`--allow-missing compile` 显式豁免某一项（默认只豁免 `compile`，因为没有 TeX 时编译不出 PDF 是环境事实，论文侧由 `论文.pdf` 是否存在单独兜底）；`code` 是建模产物，不允许用 `--allow-missing` 豁免。

> ⚠️ `ai_taste` **中英文都判定**：中文正文占主导（≥200 字，且按 1 字≈3 词折算后仍多于英文词数）走中文词表（套话/模板连接词/问题罗列/句式重复/段落均匀）；否则英文正文 ≥200 词走英文规则（AI 套话、句首连接词堆叠、句式重复、段落长度过于均匀）。两者都不足才 SKIP——"正文过短，无足够文本评估"（退出码 3，不算通过）。英文竞赛论文（如 APMCM）正常参与判定，**不需要**默认 `--soft`；混合文档（英文论文夹中文图注/附录）按主导语言选规则，判不准时用 `--language zh|en` 强制（强制仍受最短正文约束）。只有正文确实太短无法评估时才显式 `--soft ai_taste` 并在交付摘要注明。正文没写够就补正文，不要用降级掩盖。

> ⚠️ `placeholder` 是专门防"模板示例没改就交"的：模板自带的示例正文里有 12.3%、82.1% 这类**编造数字**，`format` 的"摘要含数值"会被它们骗过，`placeholder` 不会。命中时逐条报出文件与原因，按提示把示例段整段替换为真实结果。

> ⚠️ `consistency` 防的是"数字都对、但两处不是同一个数"：① `full/fully/100%/全部/完全` 与 0–95% 的百分数同句（把 50.07% 说成 full electrification）；② `from A to B (C, P%)` 的端点、差值、降幅不闭合（改了 A 忘了 C）；③ 表格/引文上方 `% frozen-source: <path> sha256:<64hex>` 与源文件哈希不一致（表还是旧副本）；④ `quote` 块含 ≥3 个数字却没声明溯源（手抄引文与生成文件分叉）；⑤ `letter_claims.csv` / `表18_信函数字核对.csv` 的"信中数字"与冻结键取值不符；⑥ 含 ≥12 个数字的表格必须声明来源——可溯源写 `frozen-source: <path> sha256:<hex>`，手填写 `frozen-source: manual`，两者都没有即 FAIL（重算后最容易忘的就是表）。溯源码用 `python "$SKILL_ROOT/scripts/review_loop/freeze_stamp.py" 求解/问题2/结果/表5_十年预测.csv` 生成，粘在 `\begin{table}` / `\begin{quote}` 上一行；能整段嵌入生成文件的，优先 `\lstinputlisting` 而不是手抄。

> ⚠️ `traceability` 是 G1 的硬闸：正文、摘要、表、图注、附录里每个数字 token 都必须能回溯到 `results/numbers.json` 或 `求解/**/冻结数字.json`；同一个 key 在不同注册表里取不同值即 FAIL。白名单只放年份、章节/图表/公式号、`第N步`、页码等结构性数字，**结果、参数、百分比、区间端点都不放**。`0` 不能靠四舍五入匹配 `0.064`——整数 token 不匹配小数注册值。

> ⚠️ `citations` 是 G3 的硬闸：空括号 `[ ]` / `[ , ]` = 0；未被正文引用的文献 = 0；`[n]` 越界 = 0；每千字（中文按字、英文按词）引用密度 ≥ `citations.minDensityPer1000`（默认 1.5）；文献访问日期不得晚于提交日期。提交日期用 `--submission-date`、`ULTRAMATH_SUBMISSION_DATE` 或 `values/thresholds.json` 的 `citations.submissionDate` 指定；有访问日期但没给提交日期记 SKIP，**不是通过**。正文过短（<200 字/词）时密度不判定，但空括号/未引文献/越界仍然照查。

**退出码**：`0` 全过 / `3` 无失败、无缺失，但有检查项**未能验证**（`unverified`：缺依赖如 Pillow，或正文过短无法评估的 `ai_taste`）/ `1` 其余不通过（有 FAIL/ERROR，或 `missing`：交付清单里的必备产物缺失）/ `2` 参数或工作区错误。**`3` 不是通过**——必须人工复核、补齐依赖或确认"不适用"后用 `--soft <检查项>` 显式降级再重跑，CI 里不得把 3 并进成功。`gates.py paper` 同样接受 `--soft <检查项>`，与 `verify_all` 同口径。

**三席盲评机器判定**（Phase 4，评分卡格式见 `$SKILL_ROOT/templates/审稿/评分卡.md`）：

```
python "$SKILL_ROOT/scripts/review_loop/blind_review.py" .            # 常规
python "$SKILL_ROOT/scripts/review_loop/blind_review.py" . --require-award   # 争国一时
```

校验并计分，给出 `verdict ∈ {incomplete, invalid, fail, pass, award}`：

- **结构硬约束**（任一不满足 → `invalid`）：维度 id 必须是九维之一，且恰好是该席位的维度集（A/B/C 各 5 维，不得增删）；单维权重 = 席位基准（±0.005）、权重和 = 1.00（±0.01）；`score` 是 0–100 的有限数字；每维 `evidence` ≥ 4 字符；卡内自带 `weighted_total` 须与机器计算值一致（±0.05）。`criteria`/`name` 是 `dimensions`/`id` 的兼容别名。
- **判定**：任一席 `blockers` 非空 → `fail`（一票否决）；任一席加权总分 <70 → `fail`；任一席总分 ≥85 且该席无单维 <70 → `award`；否则 `pass`。同维席间极差 >20 进 `recheck_dimensions`（带证据重评，不取平均）；极差 <5 进 `near_identical`（疑似三席未独立盲评，仅提示、不改判定）。
- **退出码**：`0` 通过（含 award）/ `1` 不通过或评分卡非法 / `2` 输入错误 / `3` 席位不足，或 `--seats 1`、`--seats 2` 的降级评审（`degraded: true`）。

仅单智能体、无法真正隔离三席时：用 `--seats 1` 做降级评审，并在交付摘要声明"三席降级为自评、未执行盲评"（退出码 3，不得当作三席盲评通过），不得伪造三份分数。

**阶段门禁**（逐阶段判定；`<题号>`/`--root` 的布局规则与 verify_all 相同）：

```
python "$SKILL_ROOT/scripts/review_loop/gates.py" framework 2026A --root .     # derivation / coding / verifier / paper 同理
```

| 门 | 查什么 |
|---|---|
| `framework` | `求解/模型推导/框架设计.md` 存在且含 核心思想 / 核心量 / 递进 / 命题树 |
| `derivation` | 每份 `问题X_数学推导.md` ≥200 字符且含量纲/单位分析 |
| `coding` | 每个 `求解/问题X/` 至少一个语法通过的 `.py`，且 `结果/`、`图片/` 非空 |
| `verifier` | `求解/verifier-report.md` ≥100 字符；`分歧率：x%` <10% PASS、10–30% SUSPECT（必须出现仲裁结论）、>30% FAIL；报告里找不到分歧率只记 WARN |
| `paper` | `论文.pdf` 存在 + verify_all 的论文侧全过（`compile`/`code`/`figures` 允许 N/A，由各自阶段门负责） |

退出码与 verify_all 同口径：`0` 通过 / `3` 无失败无缺失但有未能验证项 / `1` 不通过 / `2` 输入错误。

**多轮评审闭环**（Phase 4 的账本与收敛判定；账本写在 `<工作区>/审稿结果/review-loop-state.json`）：

```
python "$SKILL_ROOT/scripts/review_loop/engine.py" init 2026A --rounds 3 --max-no-new 2
python "$SKILL_ROOT/scripts/review_loop/engine.py" round 2026A --in-dir 审稿结果/round-1 --round 1   # 裁决该目录全部 findings 并记一轮
python "$SKILL_ROOT/scripts/review_loop/engine.py" verify 2026A        # 跑 verify_all，退出码同口径
python "$SKILL_ROOT/scripts/review_loop/engine.py" reverify 2026A      # 复验仍 OPEN 的阻断项
python "$SKILL_ROOT/scripts/review_loop/engine.py" finalize 2026A --report 审稿结果/终审报告.md
```

收敛条件：本轮无新 finding、无非法 finding / 坏 JSON（`errors`），且**阻断数为 0**。阻断数 = 本轮证实的 BLOCK/MAJOR + 历史未修（账本 `fix_status=OPEN`）的 BLOCK/MAJOR + 证据不可用（UNAVAILABLE）的待复验项，跨轮结转，不会因为"下一轮没人再提"而归零。未收敛时 `finalize` 拒绝（退出 1；`--force` 可强制登记，账本如实保留"未收敛"）。

**证据口径**（`round` 内部用 `adjudicate.py` 真跑每条 `evidence`）：

- 只执行白名单内的只读命令：随包 `check_latex_log` / `check_figures` / `check_ai_taste`、`verify_all` / `blind_review` / `gates`，以及**带判定选项**的 git 只读形式（`git diff --exit-code`、`git grep`、`git ls-files --error-unmatch`、`git rev-parse --verify`、`git cat-file -e`、`git show-ref --verify`、`git describe --exact-match`）。任意 shell 命令、`git status/log` 这类恒为退出码 0 的命令、手工检查命令一律被拒。
- 退出码等于 `evidence_expect_exit` = **证实**（默认 0；门禁类脚本是"有问题才退出 1"，必须写 `evidence_expect_exit: 1`）；退出码等于相反值 = **证伪**，降为 NOTE；被拒 / 超时 / 退出码 2 或 3 = **不可用**——不降档，保留原级别并计入阻断数，转人工处理。
- 没有 `evidence` 的 BLOCK/MAJOR 直接被 schema 校验判为非法，不存在"无证据自动降级"。

## 3. 模型库索引

位置：`$SKILL_ROOT/模型库/`（43 篇，编号 M01–M43 稳定不复用）。**按需读取 1–3 篇，禁止一次加载全部**；反向查找读 `模型库/触发词索引.md`（带编号列）；选型拿不准读 `模型库/方法选择决策树.md`。写论文时引用格式统一为「模型库 M18《机理分析类》」。

| 问题类型 | 篇目（`模型库/` 下，编号 + 篇名） |
|---|---|
| 优化与决策 | M01 优化类、M02 凸优化与非线性规划、M03 现代求解器、M04 启发式优化、M05 多目标优化、M06 动态优化、M07 博弈论与排队论 |
| 预测与统计 | M08 预测类、M09 统计回归模型、M10 统计分析类、M11 概率与随机模型、M12 灰色系统类、M13 数据预处理与特征工程 |
| 评价与聚类 | M14 评价类、M15 聚类分析类、M16 敏感性分析、M17 全局敏感性分析 |
| 动力学 | M18 机理分析类、M19 稳定性分析、M20 差分方程模型、M21 马氏链模型、M22 系统动力学 |
| 网络与图 | M23 图论类、M24 复杂网络与Agent-Based建模 |
| 量纲与前沿 | M25 量纲分析与相似理论、M26 方法-2024前沿模型 |
| 写作与评审 | M27 方法选择决策树、M28 论文架构设计、M29 摘要写作增强、M30 写作-参考文献与引用规范、M31 出版级图表规范、M32 LaTeX排版与编译、M33 竞赛类型适配、M34 国奖论文评审对照表 |
| 生态声学与生存 | M35 生态声学信号工程、M36 生存分析与竞争风险、M37 多层混合效应与可解释性、M38 声学传播与策略优化、M39 链式建模与生态论文规范、M40 生态声学可视化与指标；冲刺层 M41 统计审计、M42 A 级方法、M43 Q4 通讯有效性 |

### 3.1 生态声学 C 题四问路由（APMCM 2026 C 等）

题面同时出现 wav/叫声/回放/响应/通信距离时，不要逐问另起炉灶。按下面链路加载：

| 层级/小问 | 主读 | 辅读 | 最小交付 |
|---|---|---|---|
| Q1 叫声判别 | M35 | M15、M40；M42 | 三类 `flat/mod/tv` 描述统计、≥2 种非参数检验、监督分类、分组 CV、混淆矩阵/特征重要性；无标签才聚类；wav/特征表分支 |
| Q2 保真度与距离 | M38 | M16、M11；M42 | 三种相关系数加权 `F(d)`、退化曲线、三档阈值、反解 `d_q`+bootstrap、三类叫声稳健性；Urick/SNR 仅物理对照 |
| Q3 行为响应 | M36 | M37、M10；M42、M41 | 叫声/对照配对 McNemar、多项/Dirichlet-多项/负二项、强度/潜伏期、随机效应按 trial+个体；Cox 只在有响应时长时作主模型 |
| Q4 通讯有效性 | M43 | M38、M40；M41 | `E=∫p_r p_a ρ dA`、通讯半径、期望响应个体数、阈值 0.5→0.6/0.7 与噪声情景、样本量、回放/保护建议；Pareto 仅作成本附录 |
| 全链 | M39 | M30、M31、M32；冲刺 M41/M42 | 接口表、主键校验、按数据结构选分组键、论文模板 |
| S 级审计 | M41 | M39、M37、M36 | 分组切分日志、链式 MC 收敛、效应量+FDR、前提检验 |
| A 级增补 | M42 | M35、M36、M38 | Urick 对照、frailty/AFT、音节级 DTW、SHAP/森林图/PDP |
| 呈现与稳健性 | M40 | M22、M31；M41 | 期刊级图表、双类稳健性、情景表；M43 已转为 Q4 主模型，不再单列 B 级 |

**链式硬约束**：Q1 的 `call_type` 必须与 Q2/Q3 使用的是同一套编码；Q2 的 `F(d)`、三档阈值和 `d_q` 进入 Q3/Q4 前必须过范围校验；Q3 的配对 `trial_id` 与 `penguin_id` 必须与 Q1 原始编号一致。分组键按数据结构选：Q1 分类按个体（每只 1 段则分层 CV），Q2 按距离/回放条件，Q3 按 trial 配对，Q4 按情景/区域；不能每问都套 `penguin_id`。附件只有特征表时走 CSV 分支，不强行 `librosa.load`；`f02` 这类 95%+ 结构性缺失列标 `not-applicable`，不插补。上游缺失/主键重复/单位不一致时，下游脚本直接报错，不做静默 `dropna`。论文模板复制 `$SKILL_ROOT/templates/论文/生态声学_写作模板.tex`，英文稿用 `$SKILL_ROOT/templates/论文/APMCM_English.tex`；交稿前复制 `$SKILL_ROOT/templates/审稿/2026C_交付清单.md` 并逐项勾选 39 项；高分增补段复制 `生态声学_高分增补.tex`。冲刺层：M41 的 S 级审计未闭环不交稿；M42 的 A 级只在数据条件满足时启用，做不到就降级，禁止在论文里写没跑过的方法。

加载纪律：只读命中的篇目全文；跨领域时先定主线再取细节；引用数值前先确认出处（`求解/冻结数字.json`）。

## 4. 关键约束

- **可复现**：随机种子固定 `seed=42`——优先局部生成器 `rng = np.random.default_rng(42)` 并把 `rng` 传给下游（模型库 M11：不污染全局状态）；依赖全局随机状态的库再补 `np.random.seed(42)` / `torch.manual_seed(42)`。脚本 + 数据 + 参数齐全，他人可重跑。
- **图表**：优先 matplotlib（禁 seaborn/jet/rainbow）；环境缺 matplotlib 时允许 PIL/其它渲染器等价实现，但必须满足同一条 DPI **≥300**（`figures.minDpi`）与配色约束，并在 `运行说明.md` 声明渲染器。图内禁 `set_title()`（图题交给 `\caption`，避免双重标题）；`annotate`/`text` 标注关键数值允许，标题性文字禁止。
- **排版**：禁 `\tableofcontents`、`\newpage`、`\pagebreak`；交叉引用统一 `\cref{}`；表格用 booktabs 三线表。
- **数字一致**：摘要/正文/结论/表格中的关键数字必须与 `results/numbers.json` 或 `求解/**/冻结数字.json` **完全一致**；同 key 不允许出现第二个值（`traceability.maxUntraceable=0`、`traceability.maxKeyConflicts=0`），旧的“注册值覆盖率”`numbers.maxMismatch` 仍然保留。
- **学术诚信**：不得编造文献、数据、实验结果；未读过的不引用，未跑出的不写；每个事实性 claim 必须有 `{cite:key}`，文献表只从被引集合生成，空括号/未引文献/越界 `[n]` 均为 0（`citations`）；LLM 产出必须经本地验证才可采用。
- 产出目录：输入只读，`求解/`、`论文/`、`审稿/` 可写；不写 `SKILL_ROOT`。

## 5. 交付清单

- [ ] `求解/模型推导/框架设计.md` + 每问 `问题X_数学推导.md`
- [ ] `求解/问题X/问题X_求解.py`（可运行）、`结果/*.csv`、`图片/*.png`（DPI≥300）
- [ ] `求解/运行说明.md`（环境、依赖安装、执行顺序、随机种子、渲染器声明）与依赖清单 `求解/requirements.txt`（或工作区根的 `environment.yml` / `pyproject.toml`）——工程师产出；bench 的可复现性门禁查这两样
- [ ] `results/numbers.json`（或 `求解/**/冻结数字.json`，论文引用数字的唯一来源；G1）
- [ ] 文献表（`.bib` / `results/bibliography.json` / `\begin{thebibliography}` 任一种；G3）
- [ ] `求解/verifier-report.md`（独立验算报告，含一行 `分歧率：x%`；SUSPECT 档附仲裁结论——`verifier` 门的必查产物）
- [ ] `求解/进度.md`（各阶段完成情况与回退记录；门禁不查，缺了就说不清做到哪一步）
- [ ] `论文/论文.tex`、`论文/论文.pdf`、`论文/论文.log`（0 处 `!` 错误）——**无 TeX 时降级为** `.tex` + 编译命令 + 在 `运行说明.md` 声明"未编译"
- [ ] `审稿/seat-{a,b,c}.json`（三席评分卡，`blind_review.py` 可判）与 `审稿/修复记录.md`
- [ ] 交付摘要：各问结果/图片数量、编译状态、审稿结论（无 BLOCK/MAJOR 或已修复复验）

## 6. 失败处理（工具缺失时的降级）

| 缺失 | 降级路径 | 禁止 |
|---|---|---|
| 无 TeX（xelatex） | 只生成 `.tex` + 说明"未编译"，附编译命令 | 伪造 PDF、谎报编译通过 |
| 无 matplotlib | 用 PIL 或其它渲染器画等价图，满足同一 DPI/配色/无图内标题约束，并在 `运行说明.md` 声明渲染器 | 用假图占位、把示意图当实测图 |
| 缺 Pillow/numpy（`check_figures.py` 退出码 3，`figures` 记 SKIP） | `pip install Pillow numpy` 后重跑；确实装不上 → `--soft figures` 并在交付摘要声明"图表门禁未做机器验证"。基准 `--self-test` 同机会显示 93.0 vs 22.7（门禁上限 13/20，带 `[SKIP]` 说明），装齐后回到 100.0 vs 25.9 | 把 SKIP 当通过，或顺手 `--soft` 其它检查项 |
| 门禁 JSON 带 `threshold_warnings`，或 stderr 出现 `[WARN] 阈值文件用不上` | 阈值文件坏了/路径不对，**实际生效的不是你给的阈值**（改用了随包默认或内置默认）：修好文件后重跑，以重跑结果为准 | 直接采用这次的 verdict（例：国一档线调到 90 却没生效，88 分被判 award） |
| 无网络 | 只引赛题附件、手边教材（真实页码）、标准；方法无出处则写"通用方法"并给推导 | 编造文献、DOI、链接 |
| 无某求解库（如 ortools） | 换 HiGHS/`scipy.optimize`/自写启发式，并在论文注明实现 | 声称用过未安装的库 |
| 无 GPU / 时间不足 | 前沿方法只写适用性分析，主模型用经典方法 | 把跑不通的模型当主结果 |
| 分支/子代理不可用 | 主控在本会话直接完成该阶段，门禁标准不变 | 跳过门禁 |
| 仅单智能体（无法隔离三席） | `blind_review.py . --seats 1` 做降级评审（`degraded: true`、退出码 3），交付摘要声明"三席降级为自评、未执行盲评"，仍按 §2 阈值给单席加权分并附证据 | 伪造三份席间独立的分数、把降级评审写成"三席盲评通过" |
| 英文竞赛论文（如 APMCM） | 正常参与英文 AI 味判定（套话/句首连接词/句式/段落），质量分 ≥80 才过；正文不足 200 词才 SKIP，此时 `--soft ai_taste` 并在摘要注明 | 把 SKIP 当通过，或为了变绿去删别的检查项 |

环境阻断时先报"缺什么 + 已采用的降级方案 + 影响"，其余情况自行判断继续。
