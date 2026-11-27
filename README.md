# UltraMath

面向数学建模竞赛的 DSH 工作流插件：把「读题 → 建模 → 编码 → 独立验算 → 论文 → 审稿」拆成 **5 个协作角色预设**，用**模型库**（篇数以 `skills/模型库/` 为准）、**LaTeX 论文模板**和 **3 道确定性门禁**把过程约束住。

它不是一个"全自动写论文"的按钮。它是一套**带门禁的协作工作流**：角色各管一段，产物落盘可检查，关键数字必须能追溯到代码输出，审稿用脚本而不是感觉。

## 适用与不适用

**适用**

- APMCM / CUMCM / MCM 等 3–4 天的数学建模团队赛，需要分工、交接与统一质量底线。
- 单人参赛，想用固定流程减少"写到哪算哪"的漂移。
- 教学、训练、复盘：想看一套完整产物的标准形态。

**不适用**

- 期待"一键出获奖论文"：插件不生成赛题数据，不替你判断题目是否选对，也不保证获奖。
- 非数学建模任务（普通数据分析、纯代码项目）：Skills 与门禁会显得过重。
- 无 LaTeX 环境又必须交 PDF：可以产出 `.tex` 源文件，但编译门禁不会通过（见"已知限制"）。
- 需要"边聊边换角色"的单会话：预设在中途不能切换，换角色请新建会话或用主控派 subagent。

## 安装

本地路径安装（已在 DSH 0.2.2-rc.5 实测，把路径换成你的仓库目录）：

```powershell
dsh plugin --profile web add C:\Users\you\Documents\dsh-ultramath
```

私有 Gitee 仓库安装（本机须先配置好该仓库的 SSH 访问权限）：

```powershell
dsh plugin --profile web add git+ssh://git@gitee.com/james-w/dsh-ultramath.git
```

安装后确认注入行（Windows 用 `Select-String`）：

```powershell
dsh --profile web --dump-config | Select-String ultramath
```

应能看到 6 行：1 行 `id: ultramath`（插件本体），5 行 `id: preset-ultramath*`（预设声明）。`--dump-config` 只展开配置，不执行插件 `apply`；技能是否同步必须以真实启动后的文件与日志为准。

首次安装后请重启 DSH，并**新建会话**让预设加载。重启后确认技能已落盘：

```powershell
Test-Path "$env:USERPROFILE\.dsh\skills\ultramath\SKILL.md"
```

## 5 个预设怎么用

预设定义在会话创建时加载，所以在**新建会话的预设选择器**里选：

| 预设 | 一句话 |
| --- | --- |
| **UltraMath** | 主控。一个会话跑完 Phase 0–4，按阶段切换数学家 / 工程师 / 作家 / 审稿人身份。 |
| **UltraMath 数学家** | 只做读题、框架与数学推导，写 `求解/模型推导/`，不写代码不写论文。 |
| **UltraMath 工程师** | 把模型变成能跑的代码，产出 CSV、图片与 `冻结数字.json`，必须实际运行验证。 |
| **UltraMath 作家** | 基于推导与结果写多文件 LaTeX 论文，`xelatex` 连跑 2 遍过编译门禁。 |
| **UltraMath 审稿人** | 按 9 条阻断项审查，跑证据脚本，只写 `审稿/`。 |

团队协作时，每人新建一个会话选自己的角色，用 `求解/进度.md` 交接；独立验算用主控派 subagent，避免"自己验自己"。

会话中途不支持切换预设。需要换角色时新建会话，或让主控在会话内用 subagent 以另一角色执行。

插件配置项（`lib/index.js` 的 `Config`）：

| 键 | 默认 | 说明 |
| --- | --- | --- |
| `enabled` | `true` | 关闭后不注入提示、不同步技能。 |
| `announceToAgent` | `false` | 是否向 agent 注入一段技能提示（≤120 token）。 |
| `skillRoot` | `""` | 自定义技能根目录；空表示 `~/.dsh/skills`。 |

## 生态声学专题（APMCM 2026 C）

1.0.0 新增 M35–M40 六篇专题模型库，按四问链路路由：Q1 叫声分型读 M35，Q2 通信距离读 M38，Q3 响应风险读 M36 + M37，Q4 管控策略读 M38 + M05/M14，全链接口与论文规范读 M39，图表与指标读 M40。论文增补片段在 `templates/论文/生态声学_写作模板.tex`。链式题的第一条硬约束是主键与单位一致：Q1 的 `call_type`、Q2 的 `r_max`、Q3 的 `penguin_id` 必须能一一对上；上游缺失或越界时下游直接报错，不做静默删除。

1.1.0 新增高分冲刺层：M41 统计审计（分组切分、链式 MC、FDR/效应量、前提检验、否决清单）、M42 A 级方法（Urick/经验对照、frailty/AFT、音节级 DTW、可解释性）、M43 初版 B 级呈现（1.1.1 已重写为 Q4 通讯有效性）。S 级未闭环不交稿；A 级必须按数据条件启用，做不到就降级。高分增补 LaTeX 段在 `templates/论文/生态声学_高分增补.tex`。

1.1.1 按审查修正主模型：Q1 改为“已知三类标签的监督分类 + 分组 CV”（M35），Q2 改为“三种相关系数加权保真度 → 距离退化 → 三档阈值 → 反解 `d_q` + bootstrap”（M38），Q3 补配对 McNemar/多项/负二项/潜伏期（M36），Q4 改为“通讯有效性指数 → 通讯半径 → 期望响应个体数 → 阈值/噪声情景 → 样本量”（M43）。新增英文模板 `templates/论文/APMCM_English.tex`、2026 C 39 项清单与 `domain_2026c` 领域门；英文格式门、编译日志、验算分歧率、逐图下限、`--soft`、数字指标绑定、DOI/URL 核验同步收紧。
1.1.2 针对 1.1.1 的对抗性测试修复 P0/P1/P2：2026 C 领域门改为“表头 + 数据行 + 关键列值 + 39 个固定清单 ID”；删除 `verified=true` 自证，DOI/URL 只认带抓取时间与响应哈希的本地缓存；`--allow-missing` 禁止豁免 `code`；B1/B9 改标题节点精确匹配；LaTeX 日志补未定义 references/citations 汇总行；数字指标窗口扩到 80 字符并禁止小数结构编号跳过；领域门按内容证据触发；图表源码逐图映射、近空白阈值收到 99%；占位门去零宽字符；0 字节产物不再算非空；仅有 PDF 矢量图不再误杀；README 补 `npm install` 前置。

1.2.0 新增独立的「代码实现层：Python 标准化计算工具包」，放在原模型方法论之后、不改 M01–M43 编号：`标准实现` 提供 `data_preprocess` / `entropy_weight` / `topsis` / `gm11` / `ols_regression` / `arima_forecast` / `linear_program` / Cronbach α / KMO+Bartlett / 五类学术图与结果保存；全部强制真实运行、禁止猜值。工具包在 `skills/模型库/代码实现层/`，含 README、`standard_toolkit.py`、`example_usage.py` 与合成数据自检。1.2.2 增补 `data_quality_table` / `kruskal_dunn_holm` / `effect_size_cliff` / `grouped_cv_indices` / `classification_metrics_table` / `bootstrap_ci` / `mcnemar_test` / `fit_decay_curve` / `effectiveness_index` / `sample_size_proportion` 等 2026C 专用函数。

1.3.0 新增「知识来源权威化」层：`results/sources.json` 登记模型/公式/参数/统计量/数据口径；A/B/黑名单分级在 `values/source_grades.json`；`scripts/verify_sources.py` 联网回访 DOI/URL，记录 HTTP 状态、页面标题、发布者、响应体哈希并用本机密钥签名；`verify_all.py` 新增第 11 项 `knowledge_source`（2026C 共 12 项），防“公式漂亮、出处凭记忆”。无外部来源的通用方法必须显式写 `generic-self-derived` + 真实推导锚点；手写缓存、伪造哈希、`verified=true` 自证均不能通过。

1.3.1 收敛五类残余风险：2026C 39 项清单新增 `审稿/2026C_证据索引.csv`，逐项回查真实 CSV 列/JSON 键/正文语句；工具包补 `multinomial_logit` / `dirichlet_multinomial` / `glmm_binomial` / `aft_survival` 四个一键函数，AFT 不再依赖 `lifelines`；影子运行不再注入 `MPLBACKEND=Agg` 等可识别变量；`0.934→0.93` 这类显示精度降级改判 `SUSPECT`；编译门增加内容哈希缓存，源变必重编，重复评审直接复用。

1.3.2 给夹具补可选的联网当前情况核对：每个夹具根目录的 `online_checks.json` 声明检索主题，`scripts/fixture_online.py` 在 `--online` 时用 Crossref/URL 抓取当前结果，网络不可用记 `SKIP`、结果不符记 `FAIL`；默认 `bench_apmcm.py --self-test` 仍离线、确定性，不把联网价格/文献波动带进 100 分基线。 用法与字段见 [docs/夹具在线核对.md](docs/夹具在线核对.md)。

## 工作流一图流

```mermaid
flowchart TD
  P0["Phase 0 读题<br/>选题与拆问"] --> P01["Phase 0.5 框架<br/>求解/模型推导/框架设计.md"]
  P01 -->|"门禁 1：核心思想/核心量/五问映射/命题树 四项齐全"| P1["Phase 1 数学推导<br/>问题X_数学推导.md"]
  P1 --> P2["Phase 2 编码与运行<br/>问题X_求解.py → 结果/*.csv + 图片/*.png"]
  P2 -->|"门禁 2：结果与图片非空、代码实际运行"| P25{"Phase 2.5 独立验算<br/>不同方法复算关键数值"}
  P25 -->|"分歧率低于 10% → PASS"| P3["Phase 3 论文<br/>xelatex ×2"]
  P25 -->|"10%–30% → SUSPECT"| ARB["证据仲裁"]
  P25 -->|"高于 30% → FAIL"| P2
  ARB --> P3
  P3 -->|"门禁 3：! 错误行 = 0、图表与 AI 味达标、数字一致"| P4["Phase 4 审稿<br/>B1–B9 阻断项"]
  P4 -->|"blocker"| P1
  P4 -->|"通过"| DONE["交付：PDF + 结果 + 审稿单"]
```

纯文本版：

```
Phase 0 读题 → Phase 0.5 框架 →[门禁1]→ Phase 1 推导 → Phase 2 编码
→[门禁2]→ Phase 2.5 独立验算 →[<10%]→ Phase 3 论文 →[门禁3]→ Phase 4 审稿
                  ↑ 10–30% 证据仲裁        ↑ >30% 回退 Phase 2
                  └──────────── blocker ── 回退 Phase 1 ──────────┘
```

三个门禁都不通过就不进入下一阶段。回退只修复问题，不重新做一遍推导。

## 目录结构与产物

插件安装后的技能目录（只读，由插件运行时同步，勿手改）：

```
~/.dsh/skills/ultramath/
├─ SKILL.md
├─ 模型库/            # 模型、方法选择、图表规范、LaTeX 排版、论文架构……（篇数以目录为准）
├─ templates/论文/    # cumcmthesis 多文件模板 + merge_tex.py
├─ templates/审稿/    # 评分卡.md（三席评分卡 JSON 的字段模板）
├─ scripts/           # check_*.py / verify_sources.py
│  └─ review_loop/    # 确定性审稿引擎：verify_all / knowledge_source / source_verify / gates / blind_review / engine / evidence / adjudicate / state / freeze_stamp
└─ values/
   ├─ thresholds.json
   └─ source_grades.json
```

项目工作区（`PROJECT_ROOT` 是会话工作目录，必须与技能目录不同）：

```
PROJECT_ROOT/
├─ 求解/
│  ├─ 进度.md                    # phase/status/current + 6 行阶段表
│  ├─ 求解计划.md
│  ├─ verifier-report.md         # Phase 2.5 验算报告，含一行 `分歧率：x%`
│  ├─ 运行说明.md / requirements.txt   # 可复现材料：环境、执行顺序、种子、依赖清单
│  ├─ 模型推导/
│  │  ├─ 框架设计.md
│  │  └─ 问题1_数学推导.md
│  ├─ 问题1/
│  │  ├─ 问题1_求解.py
│  │  ├─ 结果/*.csv              # utf-8-sig
│  │  ├─ 图片/*.png              # DPI ≥ 300
│  │  └─ 冻结数字.json            # 值 + 单位 + 来源
│  └─ 冻结数字.json               # 也可全项目统一一份
├─ 论文/
│  ├─ 论文.tex / 0.摘要.tex / … / 附录.tex
│  └─ 论文.pdf
└─ 审稿/
   ├─ seat-a.json / seat-b.json / seat-c.json   # 三席盲评评分卡（blind_review.py 可判）
   ├─ 审查清单.md                # 逐项 ✅/❌ + 修复建议 + 盲评 verdict
   └─ 审稿结果/round-<N>/         # 每轮机器可读的评审发现（engine.py 记账用）
```

## 质量门禁

阈值以 `values/thresholds.json` 为单一权威源（插件同步到技能目录）。

| 门禁 | 指标 | 通过标准 |
| --- | --- | --- |
| Phase 0.5 框架 | 四项结构 | 一句话核心思想、核心量 ≤3、N 问递进映射（N = 题目小问数）、命题树 ≤2 层，齐全 |
| Phase 2 编码 | 产物 | 代码实际运行；每题 `结果/*.csv` 与 `图片/*.png` 非空；依赖清单与运行说明到位 |
| Phase 2.5 验算 | 分歧率 | `< 0.10` PASS；`0.10–0.30` SUSPECT（必须证据仲裁）；`> 0.30` FAIL；报告写入 `求解/verifier-report.md` |
| Phase 3 编译 | 日志 | `xelatex` 连跑 2 遍；`check_latex_log.py` 退出码 0（`!` 错误行 0） |
| Phase 3 图表 | 规范分 | 平均分 ≥ 80；图片 DPI ≥ 300 |
| Phase 3 文风 | AI 味 | 平均分 ≥ 80；**中英文均判定**（中文词表 / 英文规则按正文主导语言自动切换，`--language` 可强制），正文不足下限才 SKIP |
| 数字单一来源（G1） | 未溯源数 / 同 key 冲突 | 全文数字 token 必须回溯到 `results/numbers.json` 或 `求解/**/冻结数字.json`，未溯源 = 0、同 key 不同值 = 0；`0` 不得靠四舍五入匹配 `0.064` |
| 引用（G3） | 空括号 / 未引 / 越界 / 密度 | 空括号 = 0、未引文献 = 0、`[n]` 越界 = 0；密度 ≥1.5/千字；访问日期不得晚于提交日期（未给提交日期记 SKIP，不冒充通过） |
| 知识来源（1.3.0） | 关键条目 / 黑名单 / 签名缓存 | 模型/公式/参数/统计量/数据口径必须有来源或显式 `generic-self-derived` + 真实 `derivationRef`；A/B 黑名单命中 FAIL；B 级缺 A 级交叉印证 FAIL；外部来源必须有 `verify_sources.py` 签名缓存（HTTP 200/标题/发布者/响应哈希），无缓存 SKIP，字段不全或签名无效 FAIL |
| Phase 4 审稿 | 评分 | 3 席评审；任一席 ≥ 85 且该席无单维 < 70 为国一档；任一席 < 70 或任一席有阻断项即不通过；同维席间分差 > 20 触发复核 |

门禁是命令行的、可复现的；不是"审稿人觉得还行"。

确定性门禁一条命令跑完，判分交给脚本而不是感觉：

```bash
# 十一项门禁（编译日志 / 代码 / 格式与交叉引用 / 占位残留 / 图表 / AI 味 / 注册值覆盖 / 数字回溯 / 知识来源 / 引用 / 跨位置一致性；2026C 另加领域门共 12 项）
python "$SKILL_ROOT/scripts/review_loop/verify_all.py" 2026A --root . --json
# 有访问日期时显式给提交日期（否则 citations 记 SKIP）
python "$SKILL_ROOT/scripts/review_loop/verify_all.py" 2026A --root . --submission-date 2025-09-30

# 三席盲评（读 审稿/seat-{a,b,c}.json，校验权重与证据，算加权分）
python "$SKILL_ROOT/scripts/review_loop/blind_review.py" . --require-award
```

`verify_all.py` 退出码：`0` 全过 / `1` 有阻断项（含交付清单必备产物缺失 `missing`）/ `2` 参数或工作区错误 / `3` 有检查项未能验证（缺依赖，或正文过短无法评估的 AI 味）——**`3` 必须人工复核，不得当通过**；确认无风险后用 `--soft <检查项>` 显式降级再重跑。

`--allow-missing paper --allow-no-paper` 只允许**无纸化交付**：输出 `degraded=true`、`all_pass=false`、退出码 `3`。`degraded` 不得并入 `0`，也不得写成“通过”；无纸化交付仍要在摘要与交付说明里显式标注。

## 基准测试

仓库自带 APMCM（亚太赛）历史赛题与官方选登优秀论文语料，以及一个把门禁脚本串起来打分的评测器，用来回答"这套技能是否真的能产出可交付、可复现、可判分的论文"。

```bash
# 语料：17 道赛题（2020–2024 A/B/C + 2024 中文赛）+ 11 篇官方选登优秀论文节选
python scripts/fetch_apmcm_corpus.py --check      # 校验已入库语料的 sha256
python scripts/bench_apmcm.py --self-test         # 格式样例 vs 缺陷样例的判别力自检
python scripts/bench_apmcm.py --submission <目录> --problem 2023B --report 评测.md
```

评测维度（合计 100）：交付完整性 25 / 结构合规 20 / 数值一致性 20 / 可复现性 15 / 门禁脚本串联 20。1.3.4 起默认 `--self-test` 跑 **APMCM 2026C（非洲企鹅/生态声学）** 的 1 个格式样例 + 1 个多缺陷综合样例（typical-defect）+ 6 个单点缺陷夹具（defect-pdf/log/numbers/citations/source/ai）；2023B 夹具保留为向后兼容，不再进入默认自检。断言分两类：`typical-defect` 仍要求总分比格式样例低 ≥30；单点夹具改为要求**目标检查唯一 FAIL、detail 命中目标关键词、其余检查不得 FAIL**（不再要求每套总分落后 30，避免“为凑分差把非目标维度也弄坏”）。当前基线：格式样例 **100.0**，typical-defect **69.9**；单点夹具仅在各自目标检查失败（defect-pdf/log 98.0、defect-numbers 78.5、defect-citations/source/ai 99.0）。缺 Pillow/numpy 时未验证项以 `[SKIP]` 列出，自检按本机可验证上限断言。1.3.1 起编译门按内容哈希缓存，本机首次冷跑 8 套夹具约 11 分钟，缓存命中后大幅缩短。1.3.2 起可加 `--online` 对夹具 `online_checks.json` 做显式联网核对；默认仍离线，联网 `SKIP` 以退出码 3 区分，不混入 100 分基线。

语料缺口不掩饰，逐条记在 `benchmarks/apmcm/MISSING.md`（部分附件在微云、获奖论文只有节选、奖项等级不可考）。评测器测的是结构、数字、可复现性与门禁噪声，**不判断模型对不对**。

1.3.5 起，缺 `xelatex` / `scipy` / `matplotlib` 时分别把编译门、Q3 重算、影子运行代码门降级为 `SKIP`：不崩溃、不假 FAIL，但 `SKIP` 不等于 `PASS`，最终交付仍应装齐依赖复跑。

## 已知限制

- **无 TeX**：不生成 PDF。Phase 3 编译门禁不通过，流程会停在报告，而不是伪造"已编译"。请安装 TeX Live / MiKTeX 并确保 `xelatex` 在 PATH。
- **无 matplotlib 或中文字体**：图表可能缺字或降级；`check_figures.py` 会报问题。插件运行时走字体降级链，不随包分发 fonts。
- **无网络**：插件自身不联网，模型库与模板都在本地；但 agent 调用模型 API 仍需网络。
- **Windows**：脚本以 PowerShell 为主，不支持 bash 语法；请用 `pwsh`。含中文路径的拷贝由插件逐文件实现，但仍建议路径不含特殊符号。
- **DSH 版本**：要求 DSH ≥ 0.2.2（`dsh.plugin.json` 的 `engines.dsh`），需支持 bundle patch 与 `@deepseek-ai/dsh-agent-preset` 声明行；0.7.1 已在真实 DSH 0.2.2-rc.5 / Node 24 上完成本地安装、宿主 schema 校验、Web 启动与技能同步验证。
- **单会话单角色**：预设创建时加载，中途不能切换。
- **不判断选题对错**：Phase 0 只做拆解与检查，不替你保证题目可做。

## 故障排查

完整的 22 条"现象 → 先查什么 → 修复 → 验证"见 [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md)（1–12 安装/同步/宿主，13–20 评审闭环运行期，21–22 一致性误报与基准自检的环境差异）。下面是高频几条。

**预设看不到**

1. `dsh --profile web --dump-config | Select-String ultramath` 看不到 6 行 → 插件未装好或被旧配置覆盖，重装并重启。
2. 有行但会话里不出现 → 预设声明行有 schema 错误时注册是"全有或全无"。在仓库跑 `node scripts/check-host-contract.mjs --host <宿主 node_modules>` 定位非法字段。
3. 仍不出现 → 新建会话（旧会话不会重新加载预设）。

**技能不可见 / SKILL.md 不存在**

1. 看 DSH 日志有没有 `dsh-ultramath: skill synced into …: ultramath`。
2. 检查 `~/.dsh/skills/ultramath/SKILL.md` 是否存在；不要手工改这个目录，下次启动会被覆盖。
3. 沙箱只读会让同步失败：把 `skillRoot` 指到可写目录，或给工作区写权限。
4. 同步失败不会留下半成品；修好权限后重启即可。

**`xelatex` 找不到**

```powershell
xelatex --version
```

没有输出就安装 TeX Live 或 MiKTeX，并把 `xelatex` 加入 PATH。临时可用 `where.exe xelatex` 确认实际路径。

**中文乱码 / cp936 报错**

Python 默认编码可能不是 UTF-8：

```powershell
$env:PYTHONUTF8=1
chcp 65001
```

CSV 统一用 `utf-8-sig` 写出；`.tex` 用 UTF-8 无 BOM。

**编译失败**

先看 `论文.log` 中 `!` 开头的行，或直接跑：

```powershell
python "$env:USERPROFILE\.dsh\skills\ultramath\scripts\check_latex_log.py" 论文\论文.log
```

退出码非 0 表示还有错误行；缺宏包时按日志提示安装，不要靠删内容绕过。

**权限 / 沙箱只读**

症状：技能同步失败、写 `求解/` 被拒。把会话工作区设为可写，或把项目放到可写目录；不要用管理员权限硬跑。

**多 profile 并发**

不同 profile 共用一个 `~/.dsh/skills` 时，插件用 `~/.dsh/skills/.ultramath.lock` 串行化，并有陈旧锁回收；仍建议每个 profile 配独立 `skillRoot`。

**版本漂移**

`0.6.x` 的旧机制会把预设复制到 `~/.dsh/.agent-presets/`；`0.7.0` 起插件不再写它，预设改由 `cordis.patch.yml` 声明行提供，新版 DSH 也不再读取该目录。升级后残留目录可删，不影响运行。确认实际版本：

```powershell
dsh --profile web --dump-config | Select-String "dsh-ultramath|preset-ultramath"
```

**装完不生效**

重启 DSH 并新建会话。热装只影响之后创建的 agent；正在运行的会话仍用旧预设。

## 开发

运行时结构（声明行 → 预设 registry、技能同步、Phase 数据流）见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)。

```powershell
# 改完 presets/ 必须重新生成声明行，并保证入库版本一致
node scripts/build-cordis-patch.mjs
node scripts/build-cordis-patch.mjs --check

# 包结构与元数据校验
node scripts/validate-package.mjs
node scripts/validate-package.mjs --pack

# JS 单测（不要用 node --test：它会 spawn 子进程，受限沙箱里报 EPERM）
node scripts/test-lib.mjs

# 用宿主自己的插件树校验 cordis.patch.yml 每一行
node scripts/check-host-contract.mjs --host C:\path\to\dsh\node_modules
```

Python 单测与基准自检（两者都是 CI 必跑项，目录或夹具缺失会直接失败）：

```powershell
python -m unittest discover -s scripts/tests -v
python scripts/bench_apmcm.py --self-test
```

从 zip 解压后跑 `npm test` 前必须先安装依赖；`schemastery` 是 devDependency，未安装会报
`ERR_MODULE_NOT_FOUND: schemastery`，不是测试失败：

```powershell
npm install --no-audit --no-fund
npm test
```

CI 的 `real-dsh` 任务还会安装 DSH 0.2.2-rc.5，校验真实宿主插件树，并执行一次 `dsh web` 启动烟雾测试，检查技能落盘与 Web 200 响应。

发布前另需：

```powershell
node scripts/sync-standalone.mjs --check
```

它校验公开仓与内部权威副本是否字节一致。

## 致谢与许可

- 感谢 DeepSeek Harness 提供的插件、预设与技能机制。
- 论文模板基于 `cumcmthesis.cls`；感谢宏包作者与所有公开建模资料的作者。
- 模型库部分内容整理自公开教材、论文与竞赛优秀论文，已在各文档内尽量标注来源；如有遗漏请提 issue。

MIT License © 2026 Andiii208。见 [LICENSE](LICENSE)。
