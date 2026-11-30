# APMCM 基准（dsh-ultramath）

这套基准回答一个问题：**装了 dsh-ultramath 之后，建模论文的质量到底有没有变好？**
它由四部分组成：真实赛题语料、获奖论文参照、可执行的评分基准、以及一个不联网也能跑的评测器。

> 全部素材来自公开渠道，每个文件都能追到 `source_url` 与 sha256。**没有任何一道题、一篇论文、一个分数是编造的**；拿不到的写在 [`apmcm/MISSING.md`](apmcm/MISSING.md)。

> [!IMPORTANT]
> **本仓库不随源码分发真实赛题、附件与获奖论文。** APMCM 赛题与附件版权归组委会，获奖论文版权归参赛队与组委会；为避免二次分发，`benchmarks/apmcm/problems/`、`benchmarks/apmcm/awards/` 已从版本库移除并加入 `.gitignore`。需要本地评测时，请自行从官方或已获授权的渠道获取，放到对应路径，仅限个人研究使用，不得再分发或商用。仓库自带、可直接运行的是 `fixtures/` 下的合成样例。

```
benchmarks/apmcm/
├── problems/<year>/<A|B|C>.md    17 道题（本地自备，不入库；含 frontmatter + 附件清单）
│   └── data/                     题目附件（本地自备，不入库）
├── awards/                       11 篇优秀论文（本地自备，不入库）
├── rubric.json                   三席盲评的权重、四档锚点、判定规则
├── rubric-prompts/seat-{a,b,c}.md  三席评审用的纯文本 prompt
├── calibration.json              获奖论文的“参考分”（给 scripts/calibrate.py 用）
├── human-scores.json             1 篇论文的人工精读打分（机器盲评的对照基线）
├── fixtures/                     --self-test 用的最小合规样例 / 典型缺陷样例
├── manifest.json                 59 条素材的 url/路径/sha256/状态
└── MISSING.md                    缺口清单（附件缺失、论文只有节选、奖项不可考）
```

## 快速开始

```powershell
# 1) 评测一份提交（求解目录，或包含 论文/ 与 求解/ 的工作区）
python scripts/bench_apmcm.py --submission 求解/2023B --problem benchmarks/apmcm/problems/2023/B.md --report bench-report.md --json bench-report.json

# 2) 自检：合规样例 vs 缺陷样例，断言分差 ≥20
python scripts/bench_apmcm.py --self-test

# 3) 素材体检：manifest 全部条目状态（ok/failed）+ 是否与磁盘 sha256 一致
python scripts/fetch_apmcm_corpus.py --check

# 4) 需要题面原始 PDF 时（默认不入库，只记 URL）
python scripts/fetch_apmcm_corpus.py --include-remote --only problem_source_pdf
```

三个脚本只用 Python 标准库；`requirements-bench.txt` 里的 pymupdf/Pillow/numpy 是“想重建语料或让图表门禁真正打分”时才要的可选项。`fetch_apmcm_corpus.py` 只应在你**有权获取**这些材料时使用，下载物仅限本地研究。**缺了不让评测器崩**：门禁返回 SKIP 时 bench 记 0 分（不记通过），报告里注明原因。

## 语料

16 道题取自公开归档仓库 [wyj5114/apmcm-playbook](https://github.com/wyj5114/apmcm-playbook)；2021 C 题在归档里没有独立 PDF，改从官方《APMCM 参赛手册》（2024 版，377 页，上外教务处托管）PDF 第 30–31 页取得。共 17 道，全部有文本层、可直接 grep。

> 覆盖范围说明：**2020 年赛事只设 A、B 两题**（组委会 2020 报名通知原文“竞赛题目共2道（A、B题）”，见 [北京图象图形学学会公告](http://www.bsig.org.cn/detail/2434)），不是本基准缺件；2021 年起为 A/B/C 三题。

| 年份 | 题号 | 标题 | 题型 | 语言 | 附件 | 来源 |
|---|---|---|---|---|---|---|
| 2020 | A | Laser Marking Hatch Contour Generation | 机理 | en | 2 csv | [playbook](https://github.com/wyj5114/apmcm-playbook) |
| 2020 | B | Analysis of the Economic Impact of the Candidates | 综合 | en | — | 同上 |
| 2021 | A | Image Edge Analysis and Application | 机理 | en | 5 xls + 7 bmp | 同上 |
| 2021 | B | Optimal Design of Thermal Emitter in TPV | 优化 | en | — | 同上 |
| 2021 | C | Construction of Ecological Conservation and Assessment of Its Impact on Environment | 评价 | en | — （题面要求自行收集数据） | [组委会手册 2024 版 p.30–31](http://www.newoaa.shisu.edu.cn/_upload/article/files/36/c4/7e46748e4857afe7f28b38b53757/fdc80a98-af27-4bd0-9f04-209196231db4.pdf) |
| 2022 | A | Feature Extraction of Sequence Images … | 机理 | en | 1 xlsx | 同上（Attachment 1 缺，见 MISSING） |
| 2022 | B | Optimal Design of High-speed Train | 优化 | en | — | 同上 |
| 2022 | C | Global Warming OR Not? | 预测 | en | 1 csv（12.5MB） | 同上 |
| 2023 | A | Image Recognition for Fruit-Picking Robot | 机理 | en | 缺（微云） | 同上 |
| 2023 | B | Microclimate Regulation in Glass Greenhouse | 优化 | en | — | 同上 |
| 2023 | C | The Development Trend of New Energy Electric Vehicles | 预测 | en | — | 同上 |
| 2024 | A | Research on Underwater Image Enhancement | 机理 | en | 1 xls | 同上 |
| 2024 | B | Optimization of the Shape of Air Conditioner | 优化 | en | — | 同上 |
| 2024 | C | Development Analyses and Strategies for Pet Industry | 预测 | en | — | 同上 |
| 2024 | A（中文赛） | 飞行器外形的优化问题 | 优化 | zh | 缺（见 MISSING） | 同上 |
| 2024 | B（中文赛） | 洪水灾害的数据分析与预测 | 预测 | zh | 缺（见 MISSING） | 同上 |
| 2024 | C（中文赛） | 基于量子计算的物流配送问题 | 优化 | zh | 6 pdf（23MB） | 同上 |

每道题的 frontmatter 字段：`year / problem / title / title_zh（编者译名，仅英文题）/ language / contest / source_url / source_pdf / retrieved / data_files / task_type / required_deliverables / extraction`。
正文是**题目原文**（PDF 文本层直出，只删孤立页码行、保留原始换行），不改写题意。两类抽取瑕疵原样保留并在下面“已知限制”里披露。

`required_deliverables` 默认 10 项：摘要、问题重述、模型假设、符号说明、模型建立、求解、灵敏度/稳健性、结论、参考文献、附录代码。评测器 C1 维度就是逐项对这份清单。

## 获奖论文

11 篇，覆盖 2023/2024/2025 的 A/B/C/D 与不同题型，全部来自官方《亚太地区大学生数学建模竞赛参赛手册》（上海外国语大学教务处公开托管，439 页，sha256 `82b9a6bbdcac881c00d7a70c2b6ea130370a98f16cbcf9e9cff3722ba88a1219`）。

每篇 `.meta.json` 记录：`year/problem/award/team/source_url/primary_source_url/license_note/sha256/bytes/pages/excerpt/abstract_zh/strengths(3)/weaknesses(2)/verification`。**strengths 与 weaknesses 都是读完全文后写的具体判断**（带原文细节），不是模板话术。

两点必须知道：
1. **只有节选**：手册选登的是论文前半部分（如 2024B 是 `Page 28 of 72`），附录与完整参数表可能不在其中，`excerpt` 字段逐篇写明节选页数与页脚。这会**系统性压低可复现性维度**的参考分。
2. **奖项等级不可考**：手册全文检索 `一等奖`/`特等奖`/`获奖` 命中 0，所以 `award` 一律写“优秀论文（APMCM 组委会《参赛手册》选登）”，不臆断等级。

## 评分基准

`rubric.json` 的三席权重**与 `presets/ultramath/agent.cordis.yml`、`presets/ultramath-reviewer/agent.cordis.yml` 逐字一致**（基准要能代表插件实际在用的评审口径）——由 `scripts/tests/test_blind_review.py` 对预设权重行、`rubric.json`、`blind_review.py` 的 `SEAT_WEIGHTS` 三处逐项断言，改一处不改另一处会直接测试失败：

| 席位 | 用途 | 权重 |
|---|---|---|
| A 旗舰通审 | 全面质量 | 摘要 .25 / 建模 .25 / 结果 .20 / 写作 .15 / 完整 .15 |
| B 创新与决策 | 有没有真东西 | 摘要 .15 / 建模 .20 / 结果 .15 / 创新 .30 / 证据 .20 |
| C 正确性可复现 | 能不能验 | 正确性 .35 / 可复现 .25 / 摘要 .10 / 建模 .15 / 结果 .15 |

判定规则由 `scripts/review_loop/blind_review.py` 机器判定（阈值取 `values/thresholds.json`，`rubric.json` 的 `decision_rules` 同口径；评审只交评分卡，不得用平均分或多数票改写结论），依次是：

1. 席位不齐 → `incomplete`（退出码 3，降级评审）；评分卡结构非法 → `invalid`（退出码 1）。
2. **任一席 `blockers` 非空 → 不通过**（一票否决，加权分不能抵消）。
3. **任一席加权总分 < 70（`floor`）→ 不通过**，不取平均。
4. `award`（国一档）= 任一席加权总分 ≥ 85 **且该席没有任何单维 < 70**；其余为 `pass`。

同一维度席间极差 > 20（`spreadRecheck`）记入 `recheck_dimensions`、须带证据重评；极差 < 5 记入 `near_identical`（疑似三席未独立盲评）。两者都只提示，**不改变判定**。每个维度都有 60/70/85/95 四档锚点句，评审必须引原文证据。

`rubric-prompts/seat-{a,b,c}.md` 是给 LLM 评审的三份纯文本模板：材料清单、禁止事项（不许参考外部题解、不许脑补缺失数据）、权重表、四档锚点、必做核查（A 逐问对照 + 抽 3 个数字；B 改造点/对照公平/收益可测/代价；C 量纲 + 数字对账 + 代码四件 + 图表一致），以及只输出一个 JSON 代码块的输出契约。

### 校准怎么用

`scripts/calibrate.py` **只读它自己文件里的 `REFERENCE_SCORES` 字典**，没有 `--calibration` 之外的数据入口（脚本属他人文件域，本基准不改它）。因此 `calibration.json` 写成它能吃的形状：

- `scores`: `{论文名: 0–100 参考分}`，键名与评审结果文件名可互相包含即可；
- `papers[]`: 逐篇五维子分 + 加权总分 + 每维打分依据。

喂给 calibrate.py 的姿势：

```powershell
python scripts/calibrate.py --collect benchmarks/apmcm/awards --prompt-dir benchmarks/apmcm/rubric-prompts
python scripts/calibrate.py --compare <评审结果目录> --calibration benchmarks/apmcm/calibration.json
```

指标口径：误差 ≤5 分的占比 ≥80%（重测信度）、Agent 分数跨度 ≥15（区分度）。**参考分不是官方分**——手册里没有分数，这些是基于实读内容的编辑判断，`calibration.json` 的 `caveat` 写明了。

### 人工对照基线

`human-scores.json` 是对 `2024B_apmcm24200636` 的人工精读打分（三席逐维 + 原文引文 + 5 条理由）。将来把同一篇论文喂给三席 Agent 盲评，就能算“机器 vs 人工”的 MAE 与松紧偏差。怎么比写在文件末尾的 `how_to_compare`。

## 评测器：`scripts/bench_apmcm.py`

```
python scripts/bench_apmcm.py --submission <求解目录|工作区> [--problem <题面 md>] [--json out.json] [--report out.md]
```

五个确定性维度，共 100 分，每项扣分都带 `文件:行`：

| 维度 | 分值 | 检查内容 |
|---|---|---|
| C1 交付完整性 | 25 | 对照题面 `required_deliverables` 逐项找章节，缺一项扣 `25/项数` |
| C2 结构合规 | 20 | `templates/论文/` 九节（10）、无 `\tableofcontents`（2）、无 `\newpage`（2）、`\cref` 与 `\label` 对账（3）、摘要含数字（3） |
| C3 数值一致性 | 20 | **复用** `verify_all` 的 `check_numbers`：正文数字 vs `冻结数字.json`，按缺失比例扣分 |
| C4 可复现性 | 15 | 代码存在（4）、固定种子（4：`seed=42` 关键字参数或 `seed(42)` / `default_rng(42)` / `manual_seed(42)` 等调用形式均可，写在行尾注释里的不算）、依赖清单（3）、运行说明（2）、结果与图片目录非空（2） |
| C5 门禁串联 | 20 | `verify_all.py` 五项共 8 分（`compile`/`code`/`format` 各 2，`figures`/`ai_taste` 各 1）+ `check_latex_log.py`（6）+ `check_figures.py`（6）；**缺依赖/无产物记 skipped 0 分，不记通过** |

`--submission` 可以是 `求解/` 本身，也可以是同时含 `论文/`、`求解/` 的工作区（会自动探测布局并在报告的 `layout_notes` 里说明）。报告同时输出 JSON 与 Markdown（维度表、逐条扣分理由、门禁原始输出、复现命令）。输出无时间戳 → **同一输入两次运行结果逐字节相同**。

### 自检

`--self-test` 在 `fixtures/` 里造了两个对照（1.3.0 起默认只跑 2026C）：

- `fixtures/minimal-ok/2026C/`：最小合规样例（九节齐全、摘要含数字、`\cref` 有 label、`冻结数字.json` 与正文一致、`seed=42`、300dpi 图、无 `!` 的 log，并带知识来源登记与四份自推导）。
- `fixtures/typical-defect/2026C/`：典型缺陷样例（`\tableofcontents` + `\newpage`、只写 4 节、摘要无数字、`\cref` 无 label、log 有 `^!`、无 seed、正文数字与冻结数字不一致、72dpi 灰底小图、无依赖清单/README）。
- `fixtures/*/2023B/`：旧题兼容夹具，保留用于回归，不进入默认自检。

断言四件事：合规样例四个结构维度拿满分（25 / 20 / 20 / 15）；合规样例门禁维度拿到**本机可验证的上限**（依赖齐全 = 20；缺 Pillow/numpy = 13，输出里逐条 `[SKIP]` 说明未验证项）；缺陷样例门禁维度**不得达到该上限**（证明门禁真的在区分好坏）；合规样例 ≥60 且比缺陷样例高 ≥ `--min-gap`（默认 20）分。当前 2026C 基线 **100.0 vs 23.8（分差 76.2）**；“跳过”会如实显示，不冒充通过。通过时退出码 0，不通过 1，输入错误 2。

## 已知限制（实话）

**这套基准能测出什么**
- 论文**交付结构**的硬伤：缺章节、写了目录、`\cref` 悬挂、摘要没数字——这些是确定性的、与人和模型都无关。
- **数字自洽**：正文里的大小数字能否在 `冻结数字.json` 里找到对应，缺一个都算数（阈值 `maxMismatch=0`）。
- **可复现门槛**：有没有代码、有没有固定种子、有没有依赖清单、结果/图片目录是否为空。
- **LaTeX 能不能干净编译**（有 `.log` 时）与**图的 dpi/尺寸/标注**是否达标（有 Pillow/numpy 时）。
- 插件前后对比：同一题、同一提交规范下，分差与各维扣分项的变化，是“有没有变好”的**可比信号**。

**测不出什么（别把它当金牌）**
- **建模思想的好坏**：C1–C5 全是结构与一致性检查，一篇结构完整、数字自洽但模型选错/假设荒谬的论文仍能拿高分。真正的“模型对不对”只能靠三席盲评 + 人工。
- **结果的正确性**：没有标准答案与评分细则（APMCM 不公开），`冻结数字.json` 只保证“正文与自证一致”，不保证“与事实一致”。
- **创新性**：任何确定性脚本都测不了；`innovation` 维只在 rubric/人工/LLM 评审里。
- **完整可复现**：只看“有没有证据”，不看“跑了能不能得到同样结果”；而且获奖论文本身只有节选（附录缺失），参照分天然偏低。
- **跨题难度**：不同年份题面长度/数据量差异很大（2023C 只有 2.8KB 文本，2024A 11.4KB + 附件），分差不能直接跨题比较，**只在同题内比较**。
- 2022A/2023A/2024 中文赛 B 的附件缺失（见 MISSING.md），这几题只能测“读题 + 结构 + 写作”，不能测“数据处理”。

## 素材体检与重建

```powershell
python scripts/fetch_apmcm_corpus.py --check          # 只读：列 manifest 全部条目状态与 sha256 是否一致
python scripts/fetch_apmcm_corpus.py --force          # 重下所有 store=true 的条目
python scripts/fetch_apmcm_corpus.py --proxy http://127.0.0.1:12334
```

抓取器行为：幂等（已存在且 sha256 一致则跳过，`--force` 重下）、UA 伪装、3 次重试、`.part` + `os.replace` 原子替换、拒绝 `text/html`（网盘壳页）、PDF 校验 `%PDF-`、成功后写回 `manifest.json` 的 `status/fetched_at`；**单条失败只记 `status=failed` + 原因，整体退出码仍是 0**（缺件是常态，不能一件失败就全崩）。

重建语料时用了 `pymupdf` 把题面 PDF 抽成 md、并读论文写 meta。本机沙箱下 `pip install` 会因临时目录 `PermissionError` 失败，可行绕法是直接下载 wheel 再解包到工作区外目录后 `sys.path.insert`；这只影响“重建”，不影响任何人跑评测器。

## 来源与许可

- 赛题 / 附件：APMCM 组委会版权，经公开仓库 [wyj5114/apmcm-playbook](https://github.com/wyj5114/apmcm-playbook) 获取；该仓库 README 声明“仅学习备赛、勿商用/二次分发”。本仓库收录题面**文本**用于评测研究，原始 PDF 只记录 URL 不下发。
- 获奖论文：官方《参赛手册》公开 PDF（上外教务处），逐篇 `source_url` + `license_note` 见 `.meta.json`。
- 题面文本的抽取瑕疵（`×`→`!`、`°`→`"`、公式碎片化）原样保留，见 [`apmcm/MISSING.md`](apmcm/MISSING.md) 第 7 节。
