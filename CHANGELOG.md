# Changelog

## 1.3.8 (2026-11-30)

开源发布合规调整：许可改为 **PolyForm Noncommercial 1.0.0**（仅限非商业使用），README 增加"不得直接用于竞赛提交"警告与合规说明，并把受版权保护的 APMCM 赛题、附件与获奖论文语料移出版本库。

### 变更
- `LICENSE`：MIT → PolyForm Noncommercial 1.0.0；`package.json` 的 `license` 同步。
- `README.md`：新增竞赛提交警告、合规使用与免责声明、第三方版权说明；英文段落同步。
- 对外名称统一：README 标题改为「数学建模」，不再在标题露出内部包名；GitHub 仓库地址改为 `math-modeling`，`package.json` 的 repository 同步。
- `benchmarks/apmcm/problems/`、`benchmarks/apmcm/awards/`：取消入库并加入 `.gitignore`；`benchmarks/README.md` 说明语料需本地自备、不得再分发。
- 版本载体同步到 1.3.8；`cordis.patch.yml` 重新生成。

### 回归基线
- `npm run check` 58 项 OK；`npm test` 48 pass；`python -m unittest` 382 OK；`verify_all 2026C` 13/13；`gates` 4/4；`bench_apmcm --self-test` 通过（仅用 fixtures，不依赖已移除语料）。

## 1.3.7 (2026-11-30)

对外发布准备：README 重写为面向使用者的说明（定位、功能、安装、工作流、限制），仓库地址改到 GitHub，`AGENTS.md` 去掉内部工作区表述。无功能变更。

- 版本载体同步到 1.3.7；`cordis.patch.yml` 重新生成。
- 回归：`npm run check` 58/58、`npm test` 48/48、Python 382 OK、`verify_all 2026C` 13/13。

## 1.3.6 (2026-11-30)

本版只改显示名：项目名 **UltraMath → 数学建模**。内部标识全部不变——包名 `dsh-ultramath`、插件与技能 id `ultramath`、安装路径 `~/.dsh/skills/ultramath`、预设 id `preset-ultramath*`、Gitee 仓库地址均沿用，升级不迁移目录、不破坏既有安装。

### 变更
- 五个预设显示名改为 `数学建模` / `数学建模 · 数学家` / `数学建模 · 工程师` / `数学建模 · 作家` / `数学建模 · 审稿人`。
- 插件标题与描述（`locale/zh.json`、`locale/en.json`、`dsh.plugin.json`、`package.json`）、启动公告、README / AGENTS / SKILL / docs、图标 `aria-label` 同步改名。
- `cordis.patch.yml` 由 `scripts/build-cordis-patch.mjs` 按新 `presets/*/preset.yml` 重新生成。
- 无功能、门禁、模型库与论文模板变更；`values/thresholds.json` 只随版本号更新。

### 回归基线
- 全量 Python 单测 **382 项 OK**（0 failure / 0 error）；`npm test` **48 pass / 0 fail**；`npm run check` **58 项 OK / 0 FAIL / 0 SKIP**。
- `verify_all 2026C` minimal-ok **13/13 PASS**；`gates paper/framework/derivation/verifier` **4/4 PASS**。

## 1.3.5 (2026-11-27)

本版按《dsh-ultramath 1.3.3 修改清单》与《dsh-ultramath 1.3.3 替换与跨平台测试报告》修复 3 项“缺可选依赖时降级失败”缺陷；不改模型库、预设与五阶段流程。

### 修复
- **无 xelatex**：`_rebuild_log` 的类型注解与全部 6 条返回路径统一为 4 元组；`check_compile` 不再 `ValueError`，编译门记 `SKIP`（无 xelatex，未重编）。
- **无 scipy**：`check_2026c` 的 McNemar 重算增加标准库精确二项回退，`b=4,c=17` 得 `p≈0.0072`，不再把“无法重算”写成 `0.0000` 假 FAIL；对数域求和避免大样本 `2**m` 溢出。
- **无 matplotlib**：`_run_shadow_scripts` 有脚本因缺可选依赖跳过时，不再把“原始产物未被改写”计入 hard-fail；`check_code` 整体记 `SKIP`，真正跑过的脚本仍做产物比对。
- 新增 6 项回归：无 xelatex / 无论文.tex / 编译超时返回值、McNemar 标准库回退与大样本边界、影子运行跳过不硬失败、`check_code` 跳过记 SKIP。

### 回归基线
- 全量单测 **382 项 OK**（0 failure / 0 error）。
- `verify_all 2026C` minimal-ok **13/13 PASS**；`gates paper/framework/derivation/verifier` **4/4 PASS**。
- `bench_apmcm --self-test` 返回码 0：格式样例 **100.0**，typical-defect **69.9**（差 30.1）；6 套单点夹具各自目标检查唯一 FAIL。
- `npm test` **48 pass / 0 fail**；`npm run check` **58 项 OK / 0 FAIL / 0 SKIP**。

## 1.3.4 (2026-11-27)

本版按《dsh-ultramath 1.3.3 对抗回归报告》与《1.3.3 需修改清单》修复 14 条已暴露缺陷（P0 3 / P1 6 / P2 5）；不新增模型库、不改 M01–M43、不改五阶段流程。

### P0
- `_rebuild_log` 类型注解与全部 early return 统一为 4 元组；无 TeX 题记 N/A/SKIP，不再 `ValueError`。
- `_number_match_kind` 禁止整数吸收小数：`decimals==0` 只允许严格相等；`0.9085` 对 `0.9083/1.0` 均不匹配。
- minimal-ok 论文宏平均分数改为 0.9085，与 CSV/冻结库一致；numbers 不再假绿。

### P1
- `check_compile` 接入 `check_latex_log`：提交的 `论文.log` 缺 `Output written on …` 或 `(./论文.tex` 直接 FAIL，并在 detail 写明“提交日志”。
- 重建 6 套单点夹具（以 minimal-ok 为底，各只注入一个缺陷）：defect-pdf/log/numbers/citations/source/ai；typical-defect 保留为多缺陷综合样例（缺模型假设节 + PDF/日志/数字/文献/来源/AI 味）。
- bench 自检改为“单点夹具目标检查唯一 FAIL + detail 关键词 + 非目标检查不得 FAIL”；typical-defect 仍要求总分落后 ≥30。
- Q2 距离-保真度改用带符号 Pearson r；只有 `r ≤ -0.8` 才允许非严格单调放行；`保真度.csv` 优先于原始 `segments.csv`。
- 书籍/标准豁免必须带校验位成立的 ISBN 或标准号；`note={编的书}` 记 `unverified_bibliography` 并 FAIL。
- citations 新增 `unverified` 列表，verify_all 顶层 `unverified`/`unverified_refs` 汇总文献键。

### P2
- `bench_apmcm.py` 的 `VERSION` 改为实际发布版本 `1.3.4`，self-test 输出 `bench_apmcm version=1.3.4`。
- 改用 `import pymupdf as fitz`；`gates.py paper ... --json` 的 stdout 可直接 `json.load`。
- `paper_present` detail 明确“仅查 tex；PDF 真实性由 compile 管”。
- `check_code` 新增无 seed 随机调用、`fit/fit_transform` 早于 `train_test_split` 的警告（`warns`，不硬失败）。
- README/SKILL/CLI 写明 `--allow-missing paper --allow-no-paper` 的 `degraded=true`、`all_pass=false`、退出码 3 语义；`degraded` 不得并入 0。

### 回归基线
- 全量单测 **376 项 OK**（新增 P0-02/P1-04/P1-05/P1-06/P2-04 覆盖）。
- `verify_all 2026C` minimal-ok **13/13 PASS**；`gates paper/framework/derivation/verifier` **4/4 PASS**。
- `bench_apmcm --self-test` 返回码 0：格式样例 **100.0**，typical-defect **69.9**（差 30.1）；单点夹具 defect-pdf/log **98.0**、defect-numbers **78.5**、defect-citations/source/ai **99.0**，各自目标检查唯一 FAIL。
- `npm test` **48/48**；`npm run check` **58 OK / 0 FAIL / 0 SKIP**。

## 1.3.3 (2026-11-27)

本版按《dsh-ultramath 1.3.0 需修改清单》修复对抗审查暴露的门禁后门与夹具失真；不新增模型库、不改 M01–M43、不改五阶段流程。

### P0 门禁后门
- `--allow-missing` 白名单只剩 `compile/figures/paper`，`paper` 必须配 `--allow-no-paper`；`paper_present` 成为独立闸，论文侧 8 项至少 4 项 PASS 才放行。
- `check_compile` 不再用 `-no-pdf`，临时目录必须真实产出 PDF，并与提交 PDF 比较页数、可提取文字量、标题/摘要前缀与 mtime；空白/假 PDF 直接 FAIL。
- `gate_paper` 复用同一 PDF 真实性检查；`chain._column` 去掉反向子串匹配；`number_trace` 要求来源必须落在 `求解/**/结果/*.csv|json` 并可回查同值，冻结数字用 `freeze_stamp.py` 回源补 hash/row。

### 真实 minimal-ok
- 重建 2026C 夹具：120 段声学数据、40 个配对 trial、5 个情景的原始 CSV，四个可复算脚本、真实结果表/图、5 页 PDF 与同步日志；论文数字与结果表一致。
- `verify_all 2026C` 13 项（含 domain_2026c）全 PASS；`gates paper/framework/derivation/verifier` 全 PASS。

### Bench 负样例
- `--self-test` 默认跑 8 套夹具：1 格式样例 + typical-defect + defect-pdf/log/numbers/citations/source/ai；每个缺陷夹具总分 <60，要求 `min_gap=30`、格式样例 ≥80、逐维度领先 ≥10。
- 自检基线：格式 100.0 / 缺陷 23.2 / 分差 76.8。

### 领域与文本门
- `check_2026c` 增加 Q1 宽矩阵、Q2 别名统一、Q4 拆表、`\section*{摘要}` 支持；清单/证据索引强锚点；Q1–Q4 数值重算。
- `blind_review` evidence ≥20 字符且含节号/表号/图号/数字/原文；三席雷同证据判 invalid。
- `check_latex_log` 要求 `Output written on ...` 与编译入口；`check_ai_taste` 增加中文段落模板检测；`citations` 拆分 `external_unverified` 与 `unverified_bibliography`。
- `templates/审稿/评分卡.md`、`SKILL.md` 与代码统一：verifier 缺分歧率 FAIL、evidence ≥20 字符、`--allow-missing` 仅 compile/figures。
## 1.3.2 (2026-11-27)

本版为夹具补“可选的联网当前情况核对”，不改变默认离线确定性，不改模型库编号与五阶段流程。

### 夹具在线核对

- 新增 `scripts/fixture_online.py`：读取每个夹具的 `online_checks.json`，用 `crossref` 文献检索或 `url` 页面抓取核对当前结果。
- 四个夹具（2026C/2023B 的 minimal-ok 与 typical-defect）各有一条 `online_checks.json` 声明；`bench_apmcm.py --self-test --online` 会显示 `[ONLINE]` 结果。
- 网络不可用/429 重试耗尽记 `SKIP`，不能冒充 `PASS`；结果存在但标题/年份不符记 `MISMATCH`（FAIL）。
- 在线核对不进入 bench 100 分；默认 `--self-test` 仍完全不联网、结果可复现。
- 新增 `docs/夹具在线核对.md` 与 `scripts/tests/test_fixture_online.py`（6 项离线注入测试）。

## 1.3.1 (2026-11-26)

本版只收敛 1.3.0 的五类残余风险，版本升 1.3.1；不新增模型库、不改 M01–M43 编号、不改五阶段流程，也不改变 1.3.0 的知识来源门语义。

### 39 项清单证据索引

- `check_2026c` 新增 `2026c_evidence`：`审稿/2026C_证据索引.csv` 为每个 `Qx-xx` 指定 `artifact / locator / expected`。
- 门禁实际回查产物：CSV 按列名核对单元格数值/文本，JSON 按路径核对键值，Markdown/TeX/Python 核对正文语句；路径越界、文件不存在、列/键不存在、expected 不符均 FAIL。
- 新增 `templates/审稿/2026C_证据索引.csv` 39 行模板；`templates/审稿/2026C_交付清单.md` 与 `SKILL.md` 同步要求提交证据索引。
- 2026C 合规夹具补齐 20 张审计表与 `求解/方法说明.md`，证据索引 39/39 可回查（28 个 CSV/JSON 强锚点 + 11 个正文锚点）。

### 统计工具包

- `standard_toolkit.py` 新增 `multinomial_logit`、`dirichlet_multinomial`、`glmm_binomial`、`aft_survival` 四个一键函数，版本标 1.3.1。
- AFT 使用内置 scipy Weibull MLE，不再要求 `lifelines`；GLMM 使用 statsmodels `BinomialBayesMixedGLM` 变分 Bayes 随机截距；多项使用 `MNLogit`；Dirichlet-多项拟合浓度参数与过度分散。
- 新增 `scripts/tests/test_standard_toolkit_advanced.py` 8 项测试。

### 影子运行环境

- `verify_all._shadow_env()` 不再注入 `MPLBACKEND=Agg`、`MPLCONFIGDIR`、`PYTHONDONTWRITEBYTECODE`、`PYTHONNOUSERSITE`、`PYTEST_CURRENT_TEST`、`COVERAGE_PROCESS_START` 与 `ULTRAMATH_*`，避免脚本识别门禁环境后走假输出分支。
- 绘图后端由脚本自己负责；无显示器时 matplotlib 默认选 Agg。

### 显示精度 SUSPECT

- `number_trace` 与 `numbers` 门把“注册值精度更高、论文只写更少小数位”判为 `SUSPECT`，例如 `0.934→0.93`；整数位显示（`6.2→6`、`0.071→7%`）不作为精度降级。
- `verify_all.summarize_checks` 新增 `suspects`，SUSPECT 不计入 `all_pass`，退出码 3，提示人工确认四舍五入策略。
- `0.934→0.934`、`0.93→0.93` 仍 PASS；只有末位截断/四舍五入降精度才 SUSPECT。

### 编译缓存

- `check_compile` 增加内容哈希缓存：键覆盖 `论文.tex` 及 `\input` 闭包、模板目录、`xelatex` 路径/大小/mtime、`TEXINPUTS`、`check_latex_log.py` 内容与 `maxErrorLines`。
- 缓存命中不绕过 PDF 新鲜度检查；源文件内容变化、模板/解析器/阈值/引擎变化都会重编；`ULTRAMATH_COMPILE_CACHE=0` 可关闭。
- 首次冷启动仍需重编两遍；重复 self-test、全量测试与同一论文的评审循环直接复用日志。
- 本机实测：2026C 单套冷跑 81.4 秒 → 缓存命中 2.7 秒；bench 两套夹具冷跑 161.2 秒 → 缓存命中 5.7 秒。

### 回归

- `npm run check`、`npm test`、Python 全量测试、2026C/2023B 门禁与 bench 结果见交付报告；默认基线仍为 2026C 合规 100.0 / 缺陷 23.8。

## 1.3.0 (2026-11-26)

本版按《ultramath-知识权威化改造提示词.md》补“知识本身真实性与出处”层，版本升 1.3.0。不新增模型库、不改 M01–M43 编号、不改五阶段流程。

### 新增知识来源门（`knowledge_source`）

- `verify_all._CHECK_IDS` 新增 `knowledge_source`（第 11 项；2026C 另加领域门共 12 项）。
- `results/sources.json`（或 `求解/模型推导/知识来源登记.json`）登记模型/公式/参数/统计量/数据口径；关键条目缺来源且未显式标 `generic-self-derived` → FAIL。
- 通用方法/自推导必须给真实存在的 `derivationRef`；论文每个 `\label{eq:...}` 必须被 `paperRefs` 覆盖。
- A/B 级域名与黑名单移入 `values/source_grades.json`，脚本不硬编码；黑名单命中 FAIL；B 级缺 A 级 `crosscheckKeys` FAIL；arXiv/bioRxiv/medRxiv 必须显式 `preprint: true`。
- 外部 A/B 来源必须有 `scripts/verify_sources.py` 生成的签名缓存：HTTP 200、`finalUrl`、`title`、`publisher`、`contentType`、`bodySha256`、`bodyBytes`、`fetchedAt`、`grade`/`observedGrade` 齐全；无缓存 SKIP，字段不全/手写哈希/签名无效/HTTP 非 200/DOI 未落地 FAIL。
- 签名密钥默认 `~/.dsh/ultramath/source_verify.key`（0600），可用 `ULTRAMATH_SOURCE_KEY_FILE` 或 `knowledgeSource.keyFile` 覆盖；项目内手写缓存无法伪造签名。
- `citations` 同步收紧：带 DOI/URL 的文献必须有同一套签名缓存才 PASS；无缓存 SKIP，unsigned/字段不全 FAIL；`verified=true` 自证仍无效。

### 规则文档与交付物

- `SKILL.md`：§2.1 新增 R8“知识来源同文献一样未核验不写”；§2.2 自检扩到 13 问；Phase 1 门禁要求同步登记；§4/§6/§7.5 补知识来源动作；新增 §7.8 登记与核验说明。
- `skills/模型库/写作-参考文献与引用规范.md`（M30）：新增 A/B/黑名单分级、知识条目登记表字段、A 级 DOI 与通用自推导示例、无网合规写法。
- 新增 `docs/知识来源核验使用说明.md`、`docs/sources.example.json`、`values/source_grades.json`、`scripts/verify_sources.py`、`scripts/check_knowledge_source.py`、`scripts/review_loop/source_verify.py`、`scripts/review_loop/knowledge_source.py`。

### 测试范围收窄到 2026C

- `bench_apmcm.py --self-test` 只跑 `minimal-ok/2026C` 与 `typical-defect/2026C`；2023B 夹具保留为向后兼容，不再进入默认自检。
- 2026C 合规夹具补 `results/sources.json` 与四份 `求解/模型推导/问题X_数学推导.md`；2023B 合规夹具补两份通用自推导登记，保持旧夹具判定不回归。
- 2026C 基准：合规 100.0 / 缺陷 23.8，分差 76.2。

### 回归

- `npm run check` **58 项 OK / 0 FAIL / 0 SKIP**；`npm test` **48/48 pass**；`python3 -m unittest discover -s scripts/tests -p 'test_*.py'` **324 tests OK**；`minimal-ok/2026C` 12 项全 PASS；`minimal-ok/2023B` 11 项全 PASS；`typical-defect` 仍 FAIL。
- 已知限制：知识门证明“来源可解析、分级合法、公式有登记”，不证明论文对来源的理解一定正确；教材/纸质标准只能显式标 `not-externally-verified`；无网时外部来源整门 SKIP，不得当 PASS。

## 1.2.2 (2026-11-26)

本版针对 1.2.1 全量化测试报告中的 3 条 P0 假绿通道与 2026C 关键缺口，只修门禁与夹具，不新增模型库、不改 M01–M43 编号、不改五阶段流程。

### 安全修复（P0）

- **P0-1 领域门检查论文内容**：`check_2026c` 新增 `2026c_paper`，从 `论文/论文.tex` 及其 `\input` 子文件提取正文，要求题目核心词 + Q1–Q4 每组至少 2 个领域词、合计至少 8 个；只交充电桩论文、C 题关键词 0 次的夹具不再 `domain_2026c=PASS`。39 项清单同时要求每项 ID 后有说明/锚点，`- [x] Q1-01` 这种只有 ID 的勾选判 FAIL。
- **P0-2 code 门要求全量重写**：影子运行前记录 `结果/图片` 下全部 CSV/JSON/图片的内容哈希、mtime 与大小；运行后要求每个原产物都被脚本重写，未重写或只改手工文件判 FAIL；JSON 每个顶层键与嵌套键都必须由脚本写出，`params` 不再豁免；产物比对覆盖全部原产物，不只 changed 集合。2026C 夹具脚本已同步改为一次生成 10 张结果表、15 个注册键和 2 张图。
- **P0-3 compile 门重编**：`verify_all.check_compile` 不再只读旧 `论文.log`。有 `论文.tex` 时用 `xelatex -output-directory <tmp>` 连编两遍，`TEXINPUTS` 当前目录优先 + 模板目录兜底；日志错误、未定义引用、缺字直接 FAIL。无 xelatex 时：旧 log 早于 tex 判 FAIL，否则记 SKIP，绝不 PASS。旧 log 冒充与删 xelatex 攻击均已复跑为 FAIL/SKIP。

### 关键修复（P1）

- **跨表链式校验**：新增 `scripts/review_loop/chain.py` 与 `scripts/check_chain.py`，并接入 `check_2026c` 的 `2026c_chain`：`call_type` 枚举不足 3 类、多表 `trial/个体` 主键无交集、保真度/阈值/有效性越界、距离/半径非数值均 FAIL。断链工作区不再 domain PASS。
- **图门死代码与变量名**：`check_figures` 的 AST 扫描只走可达分支，`if False: savefig(...)` 不再算保存证据；支持 `FIG = Path("图片") / "fig1.png"` 这类变量名/路径拼接，并要求 savefig 参数包含目标图名，假 savefig 与工具脚本误判减少。
- **影子运行只读兼容**：复制工作区后先把副本文件/目录补写权限，运行结束恢复原 mode；只读源目录不再让脚本必然失败。
- **模板编译修复**：`生态声学_写作模板.tex` 的 `\caption{{{个体/叫声类型}}}` 改为 `{{个体/叫声类型}}`，`APMCM_English.tex` 的 `\date{{{date}}}` 改为 `{{date}}`，消除占位替换后的 `Extra }, or forgotten \endgroup`。
- **占位图补齐**：模板引用的 `求解/问题1/图片/梅尔频谱.png`、`问题4/Pareto前沿.png`、`问题3/KM曲线.png` 增加 300 dpi 占位图，开箱编译不再因缺图失败。
- **2026C 工具函数**：`standard_toolkit.py` 增补数据质量表、Kruskal–Dunn–Holm、Cliff's delta、GroupKFold、分类指标/混淆矩阵、bootstrap CI、McNemar、指数衰减拟合、有效性指数、比例样本量等函数；新增 `requirements-2026c.txt` 标注 librosa/lifelines/dtw-python/shap/pymc 可选依赖。

### 口径修复（P2）

- 大表 >20 MB 不再静默跳过，记录为 `table_errors` 并让领域门 FAIL。
- Q1/Q2/Q4 关键指标全为 0 时判 FAIL，防“全 0 结果”通过。
- 数字门 `{{key}}` 括号闭合只在确实存在占位时检查，TeX 正常嵌套花括号不再误报。
- 图注 `savefig` 参数与文件名不一致时扣分，不再只看“是否存在 savefig”。

### 回归

- `npm run check`：58 项 OK / 0 FAIL / 0 SKIP。
- Python：310 tests OK；Node：48/48。
- `minimal-ok/2023B` 门禁 20/20；`minimal-ok/2026C` 11 项全 PASS（domain 内含 paper/Q1–Q4/chain/checklist 子检查）；`typical-defect` 仍 FAIL；bench 合规 100.0 / 缺陷 25.9，分差 74.1。
- 2026C 夹具已重写为企鹅回放主题：论文《企鹅回放叫声的个体判别、声学保真度与通讯有效性》，脚本一次生成全部表格/注册键/图片。

## 1.2.1 (2026-11-26)

本版是 **1.2.0 的 patch 版本**，只修门禁漏洞与误判，不新增模型库、不改 M01–M43 编号、不改五阶段流程、不改论文/审稿结构。

### 安全修复（P0）

- **code 门真实执行**：递归收集 `求解/**/*.py`，先做 AST 证据检查（输入读取、数值/模型运算、结果输出），再把工作区复制到临时目录逐个运行；纯字面量写文件、只 `print`、不读附件、无运算的脚本不再 PASS。
- **产物三方比对**：影子运行只比对脚本实际改写的 `结果/图片` 文件；CSV 按行/列/数值容差比对，JSON 按脚本写出的键值比对（允许注册表保留额外手填参数），图片核对存在与非空。手改 CSV、夹带论文/注册表没有的数值会被 code 门拦住。
- **引用门不再本地自证**：外部 DOI/URL 一律 SKIP；`citation_verification.json` 只作为人工复核材料，不能把本地伪造缓存当 PASS；DOI/URL 缓存匹配改为规范化后精确相等，禁止前缀覆盖。
- **数值 finite 校验**：领域门 `_as_float` 拒绝 NaN/Inf，并补齐 Q1–Q4 的取值/非负范围；非法数值不再当有效结果。

### 门禁修复（P1）

- **指标族匹配**：正文有明确指标名（准确率/召回率/F1 等）而注册 key 是 `q1.score` 这类中性名时，不再放行；跨族（召回率 vs accuracy）继续拦截。
- **列名短别名**：1–2 字符别名（如 `or`）要求整列名精确匹配，不再命中 `color`；Q3 McNemar 只认表头或独立检验列，备注自由文本不算。
- **日志错误行**：`check_latex_log` 的 `^!` 改为 `^\s*!`，缩进的 `!` 错误行不再漏报；GBK 日志按 UTF-8 → GB18030 → GBK 解码，解码失败显式 FAIL。
- **绘图源码证据**：`check_figures` 改为 AST 扫描真实 `savefig/save_figure/text_xy` 调用，注释/普通字符串里的 `savefig`、图名不算；图名必须出现在真实保存调用的参数里。

### 口径修复（P2）

- 占位词表补充 `待完善/待定稿/后续补充/请补充/placeholder/???/【】` 等变体；全角数字、中文“百分之…/千分之…”数字归一化后再进数字门。
- 代码脚本递归收集到任意层，嵌套 `工具/bad.py` 的语法错误也会被捕获。
- DPI 不再只信 PNG 元数据：像素尺寸低于 600×400 时，300 DPI 记 0 分并提示尺寸与 DPI 不匹配。
- 短正文（<200 字/词）引用密度不再判 PASS，改记 SKIP；`manual` 大表不再等价 PASS，转人工复核（SKIP）。
- 裸 `%`（未转义）在数字门前先保护为 `\%`，`0.85` ↔ `85%` 口径可正确换算；注册表标量只接受纯数字/百分数，禁止从句子中抠第一个数字。

### 回归

- `npm run check`：58 项 OK / 0 FAIL / 0 SKIP。
- Python：310 tests OK；Node：48/48。
- 合规夹具 `minimal-ok/2023B` 门禁 20/20，`minimal-ok/2026C` 11 项全 PASS（domain 内含 paper/Q1–Q4/chain/checklist 子检查）；`typical-defect` 仍 FAIL。
- 1.2.0 对抗测试的 D1–D11、T1b/T1c/T6、N1–N9 已复跑为 FAIL/SKIP，旧 R1–R10 回归未复发。

## 1.2.0 (2026-11-26)

本版为 **1.1.x 的下一个 minor 版本**，在原模型方法论之后新增独立「代码实现层：Python 标准化计算工具包」；原有 SKILL.md 章节、M01–M43 模型库编号、五阶段门禁、审稿与数字门禁全部保留，仅追加。

### 新增

- **feat(code-layer)**: 新增 `skills/模型库/代码实现层/`，含 `README.md`、`standard_toolkit.py`、`example_usage.py`。标准函数覆盖：
  - 预处理：`data_preprocess`（缺失均值填充、负向正向化、MinMax）；
  - 评价：`entropy_weight`、`topsis`（熵权 + TOPSIS，强制复用前两步）；
  - 预测：`gm11`、`ols_regression`（statsmodels OLS，输出系数/R²/调整 R²/P 值/F/置信区间）、`arima_forecast`（statsmodels ARIMA，输出预测值 + 95% 置信区间）；
  - 优化：`linear_program`（PuLP + CBC；PuLP 4.x 连续型自动回退 scipy，整数型提示安装 `pulp>=3.0,<4`）；
  - 统计：描述统计、Pearson/Spearman、独立样本 t 检验、Cronbach α、KMO + Bartlett（纯 numpy/scipy，不引入 `factor_analyzer`）；
  - 可视化：多系列折线、分组柱状、相关性热力图、多指标雷达、灵敏度折线；统一 `dpi=300`、`bbox_inches="tight"`；
  - 保存：多 Sheet Excel。
- **feat(skill)**: `SKILL.md` 末尾追加 §7「代码实现层：Python 标准化计算工具包（v1.2.0 新增）」，写清环境、函数表、调用示例、调用规则与五条红线；不改动任何原有章节。
- **feat(selftest)**: `standard_toolkit.py` 末尾 `demo()` 用合成数据跑通全链路并生成 `toolkit_demo_output/`（五类图 + CSV + Excel）；`example_usage.py` 用赛题 CSV 演示完整调用。

### 口径

- 论文/表格/图注/摘要中的结果必须先由工具包在本地运行，写入 `求解/结果/`，再进入 `results/numbers.json` 或 `求解/**/冻结数字.json`；禁止猜值、禁止手算充当运行结果。
- 只使用清单内依赖：`pandas / numpy / scipy / scikit-learn / matplotlib / seaborn / statsmodels / pulp / openpyxl`。
- 代码层不占 M01–M43 编号，避免破坏现有论文引用与索引契约。

### 升级提示

- 版本载体已统一为 **1.2.0**：`package.json`、`package-lock.json` 两处、`dsh.plugin.json`、`values/thresholds.json`、5 个 `preset.yml`。
- 从 1.1.x 升级不需要迁移既有产物；新增模块按需复制到 `PROJECT_ROOT/求解/` 使用。
- 自检：`cd skills/模型库/代码实现层 && python standard_toolkit.py`。


## 1.1.2 (2026-11-26)

本版针对 1.1.1 的对抗性测试修复 P0/P1/P2 假绿：领域门不再只认表头、引用门不再信任 `verified=true` 自证、`--allow-missing` 不能豁免 `code`，并收紧标题节点、编译日志、数字指标窗口、领域门触发、图表源码映射与近空白、占位门和 0 字节产物。

### P0 直接假通过

- **2026 C 领域门读数据**：`check_2026c.py` 的 CSV 必须至少一行数据，Q1 分类性能/混淆矩阵（≥3 类且计数非空）/特征重要性、Q2 距离-保真度/三档阈值/三类叫声、Q3 McNemar（表头或行内标记 + p 值）/响应模型（trial/个体键 + 数值）、Q4 情景/有效指数/半径/期望个体数，均需关键列非空；表头齐全但 0 行数据不再通过。
- **39 项清单固定 ID**：`templates/审稿/2026C_交付清单.md` 与两套夹具改为 `Q1-01`…`Q4-09` 固定 ID；`check_2026c` 先剔除 Markdown 代码块/HTML 注释，再逐项核对，代码块里的 39 个 `- [x]` 不算。
- **删除 `verified=true` 自证**：`citations.py` 不再因 bib 里写 `verified/checked/核验=true` 跳过外部 DOI/URL。外部引用默认 SKIP；只有本地 `citation_verification.json`（或 `citations_verified.json`）同时记录 DOI/URL、抓取时间、64 位响应 sha256 时才可 PASS。

### P1 结构/语义绕过

- **`--allow-missing` 白名单**：CLI 与 `summarize_checks` 默认禁止豁免 `code`，避免只留 `论文/` 把整个 `求解/` 目录洗成 `all_pass`；paper 门内部因只负责论文侧，走 `allow_code_missing=True` 显式保留 `compile/code/figures` 的旧语义。
- **B1/B9 标题节点匹配**：B9 只在 `\section/\subsection` 标题节点里匹配汇总节标题，正文写一句 `Core Formula Summary` 不再通过；B1 摘要标题改为精确 token（`\section*{Abstract Algebra}`、`Executive Summary` 不再被当成摘要）。
- **LaTeX 日志汇总行**：`check_latex_log.py` 增加 `There were undefined references.`、`LaTeX Warning: Citation ... undefined` 与 `There were undefined citations.`；`verify_all.check_compile` 要求 `undefined_references` 与 `undefined_citations` 均为 0。
- **数字回溯窗口与结构编号**：指标上下文窗口 36→80 字符；`第 0.93 项` 这类小数不再按结构编号白名单跳过；`召回率 0.93` 不能再追到 `accuracy=0.93`。
- **领域门内容触发**：`_is_2026c` 不再只看题号/目录名；出现 `审稿/2026C_交付清单.md`、论文里的 `2026 C/APMCM 2026/保真度/通讯有效性/McNemar` 或求解 CSV 的 `fidelity/effectiveness/call_type/mcnemar` 表头任两项时也触发。
- **图表源码逐图映射**：`check_figures.generate_report` 在多图场景下要求源码出现当前图文件名（词边界，`fig1` 不匹配 `fig10`）；10 张噪声图共用一个 `run.py` 不再通过。`verify_all` 把 `source_unmapped` 记为硬失败。
- **近空白图阈值**：`check_unicode_boxes` 极端像素阈值 `>0.995` → `>0.99`，99.3% 白底 + 一条 4px 线不再放行。

### P2 误杀与占位

- **零宽占位**：`check_placeholder` 先移除 `\u200b-\u200d` 等零宽/软连字符，再匹配 `TODO/TBD/FIXME`；新增 `结论待补/待补充/待补齐/待补`。
- **0 字节产物**：`verify_all._dir_has_files` 要求文件大小 >0，`print(1)` + 0 字节 `result.csv` + 0 字节 PNG 不再通过 `check_code`/`gate_coding`。
- **PDF 矢量图误杀**：仅有 `论文.pdf` 且 tex 含 `\includegraphics`/`tikzpicture`/`pgfplots` 时，`figures` 记 PASS（按论文图源放行），不再记 `N/A` 导致 `missing=["figures"]`。
- **Q3 泛化表**：`p_value,test,response,oddsratio` 这类没有 McNemar 标记的普通 test 表不再让 `2026c_q3` PASS。
- **README 测试前置**：明确“从 zip 解压后先 `npm install --no-audit --no-fund` 再 `npm test`；`schemastery` 是 devDependency，未安装会 `ERR_MODULE_NOT_FOUND`”。

### 测试与升级提示

- 回归：`python3 -m unittest discover -s scripts/tests -q` **310 tests OK**；`npm test` 48/48；`npm run check` 58 项 OK；`node scripts/validate-package.mjs --pack` 59 项 OK；`minimal-ok/2023B`、`minimal-ok/2026C` 全门 `all_pass=true`，`typical-defect/2023B` 6 项 FAIL、`typical-defect/2026C` 含 `domain_2026c` FAIL。
- 版本载体 `package.json`、`package-lock.json` 两处、`dsh.plugin.json`、`values/thresholds.json`、5 个 `preset.yml` 统一为 **1.1.2**。

## 1.1.1 (2026-11-26)

本版针对 1.1.0 审查中的“回归通过但质量假绿”做 P0/P1 修正：英文/占位门、2026 C 四问主模型、领域交付门，以及编译日志、验算分歧率、逐图下限、`--soft`、数字指标绑定、外部引用核验。

### P0 主模型与路由

- **M35 Q1 改为监督分类主线**：已知 `flat/mod/tv` 三类标签时，先做时频描述统计 + ≥2 种非参数检验 + 监督分类 + 分组 CV + 混淆矩阵/特征重要性；无标签才聚类。新增 wav/特征表双分支；`f02` 这类 95%+ 结构性缺失列标 `not-applicable`，不插补。
- **M38 Q2 改为保真度主线**：三种相关系数截断负值后加权成 `F(d)`，拟合指数/logistic 退化曲线，用 Q1 后验/ROC 标定三档阈值，反解 `d_q` 并做残差 bootstrap；Urick/SNR 只作物理对照，不再当 Q2 主模型。
- **M43 Q4 改为通讯有效性主线**：`E=∫p_r p_a ρ dA`、通讯半径、期望响应个体数、0.5→0.6/0.7 与噪声/响应率情景、样本量、回放/保护建议；Pareto 仅作成本附录，SD/地图无数据就降级。
- **M36 Q3 补齐配对/多行为**：叫声/对照按 `trial_id` 配对 McNemar，多行为多项/Dirichlet-多项/负二项，强度/潜伏期 LMM/GLMM/AFT，随机效应按 `trial_id`+个体交叉；Cox 只在有响应时长时作主模型。
- **M41 分组键修正**：不再要求每问都按 `penguin_id`；Q1 个体、Q2 距离/条件、Q3 trial、Q4 情景/区域，按数据结构选键。
- **SKILL.md §3.1** 四问路由、链式硬约束与 `docs/MODEL-LIBRARY.md`、`触发词索引.md` 同步；不新增 M44–M46。

### P0 门禁与模板

- **英文格式门**：`check_format` 接受 `Core Formula Summary` / `Key Formulas` / `Formula Summary` 等英文标题；`check_placeholder` 增加 `TODO/TBD/FIXME/Lorem ipsum`。
- **新增 `templates/论文/APMCM_English.tex`**：独立英文 APMCM 模板，含 Abstract、四问章节、Core Formula Summary，xelatex 实测 3 页编译通过。
- **新增 2026 C 领域门**：`scripts/review_loop/check_2026c.py` + `templates/审稿/2026C_交付清单.md`（39 项）+ `benchmarks/apmcm/fixtures/{minimal-ok,typical-defect}/2026C`。`verify_all` 对题号/工作区含 2026C 时自动追加 `domain_2026c`；缺 Q2 保真度、Q4 有效性指数、Q3 配对检验或清单不足 39 项时不能 `all_pass`。

### P1 假绿修复

- `check_latex_log.py`：`undefined_references` / `missing_characters` 必须为 0，`--expect` 只放宽 `^!` 行数，不再连带放行。
- `gate_verifier`：缺“分歧率”从 WARN 改 FAIL，报告项 PASS 不能兜底。
- `check_figures` / `verify_all`：增加逐图下限 `minImageScore=60`、DPI≥300、无源码硬失败；空白/极端像素（>99.5%）/文件过小/尺寸异常硬失败，平均分不再掩盖单图。
- `verify_all` / `gates` 的 `--soft`：降级项记入 `dowgraded`，`all_pass=false`、退出码 3；新增 `--soft-reason` 写入报告，soft 不是通过。
- `number_trace`：注册 key 与正文上下文绑定指标族（accuracy/recall/F1/AUC/RMSE/R²/HR/OR 等），“召回率 0.93”不能再追到 `accuracy=0.93`。
- `citations`：带 DOI/URL 的文献默认未本地核验，整门记 SKIP（`external_unverified`），不再给 PASS；标注 `verified/核验=true` 可跳过该提示。

### 测试与升级提示

- 回归：`python3 -m unittest discover -s scripts/tests -q` **293 tests OK**；`minimal-ok/2026C` 全门 `all_pass=true`；`typical-defect/2026C` 领域门 FAIL（Q2/Q4/清单）。
- 版本载体 `package.json`、`package-lock.json`、`dsh.plugin.json`、`values/thresholds.json`、5 个 `preset.yml` 统一为 **1.1.1**。
- 若下游硬编码“58 项检查”或“43 篇”，请改为读 `_CHECK_IDS` / 目录；2026C 新增第 11 项 `domain_2026c`。

## 1.1.0 (2026-11-26)

本版在 1.0.0 的生态声学链路之上增加“高分冲刺层”：新增 **M41–M43 三篇**，模型库从 40 篇扩到 43 篇；既有 M35–M40 主模型、G1/G3 门禁逻辑不变。

### 新增模型库

- **M41 生态声学高分统计审计**：S 级审计——`GroupKFold`/留一个体（LOIO）与训练折内预处理、GLMM 随机截距、生存 frailty 的适用条件（每人仅一次事件时改个体聚类稳健 SE）、Fine–Gray 无标准 frailty 扩展；链式误差用后验概率/混淆矩阵抽样 + ≥2000 次 MC + 收敛检查，误差传递系数/方差贡献；FDR、效应量、95% CI 与 Cox/线性/GLMM/AFT 前提检验；附否决/降级清单（音频大模型、高精度声学数值模型、全贝叶斯 MCMC、外部录音、空泛抒情/硬件）。
- **M42 生态声学 A 级高分方法**：Urick 与自由指数经验模型对照（AICc/LOOCV/残差，`n` 不强制 20）、frailty 与 AFT（`Weibull/LogNormal/LogLogistic`，TR 与 Cox HR 对照）、音节级 onset 分割 + DTW 层次聚类（ARI/NMI 对照整段 MFCC）、SHAP/森林图/PDP/ICE 的解释边界。
- **M43 生态声学 B 级策略与呈现**：系统动力学与空间分级仅在长期序列/地理图层支持时启用，否则降级为情景表/规则表；方法+数据两类稳健性（bootstrap、剔除 10%、5% 噪声，预先定通过标准）；KM 风险表、频谱/森林/衰减/Pareto 的期刊级图表规范。

### 路由与模板

- **feat(SKILL.md)**: §3.1 四问路由增加冲刺层：Q1 冲刺 M42（DTW）、Q2 冲刺 M42（Urick 对照）、Q3 冲刺 M41/M42（审计+frailty/AFT）、Q4 冲刺 M43（SD/空间分级）、全链 M41–M43；明确 S 级未闭环不交稿、A/B 不满足数据条件就降级。
- **feat(template)**: 新增 `templates/论文/生态声学_高分增补.tex`，含效应量/FDR 表、链式误差表、Urick/经验对照、frailty/AFT、DTW 分型、稳健性与 KM 风险表图注。
- **docs(index)**: `触发词索引.md`、`docs/MODEL-LIBRARY.md`、`README.md`、`docs/ARCHITECTURE.md` 同步；`validate-package.mjs` 的 `MODEL_LIBRARY_MIN` 提到 43。

### 口径修正

- “Leave-One-Subject-Out”在本库统一写作 **LOIO（留一个体）**；只有 1 段/个体时不用 LOIO，优先分组 CV。
- 不把 `lifelines` 的 `cluster_col` 稳健 SE 冒充 frailty；不声称 Fine–Gray 有标准 frailty 扩展。
- AFT 与 Cox 是假设不同的对照，不是“更高级”；Urick `n=20` 只在数据支持时采用。
- 全贝叶斯 MCMC 不作主模型，仅在简单层次模型收敛诊断（Rhat<1.01、ESS 足够）通过时作稳健性对照；与 M37 的 PyMC 示例不冲突。

### 测试与升级提示

- 回归：`python3 -m unittest discover -s scripts/tests -q` **282 tests OK**；`npm test` **48/48 pass**；`npm run check` **58 项 OK / 0 FAIL / 0 SKIP**；`minimal-ok` 夹具 `verify_all` 十项 **all_pass=true**、退出码 0。
- 版本载体 `package.json`、`package-lock.json`、`dsh.plugin.json`、`values/thresholds.json`、5 个 `preset.yml` 统一为 **1.1.0**。
- 旧工作区升级后模型库从 40 篇变 43 篇；下游若硬编码“40 篇”，改为读目录或 43。

## 1.0.0 (2026-11-26)

本版把 APMCM 2026 C（非洲企鹅声学通信）所需的生态声学链路并入模型库：音频信号工程、生存/竞争风险、混合效应、传播与策略优化、链式接口与论文规范，共新增 **M35–M40 六篇**；模型库从 34 篇扩到 40 篇，版本升到 1.0.0。

### 新增模型库

- **M35 生态声学信号工程**：librosa 读取/重采样/定长、STFT/梅尔/MFCC、时域/频域特征、谱减/`noisereduce` 降噪、静音与 SNR 筛查、K-Means/层次/DBSCAN 叫声分型、`GroupKFold` 按个体切分、批量并行与 pkl 缓存。
- **M36 生存分析与竞争风险**：右删失数据结构、Kaplan–Meier、Log-rank、Cox（HR/CI/Schoenfeld）、混合治愈模型、cause-specific 与 Fine–Gray 竞争风险；明确 `lifelines` 不原生支持 Fine–Gray/治愈模型，避免方法名与实现不符。
- **M37 多层混合效应与可解释性**：随机截距/随机斜率、`MixedLM`、`BinomialBayesMixedGLM`、PyMC 层次模型、ICC/过离散/后验预测诊断、SHAP 与森林图；补个体/环境/实验三类协变量规范。
- **M38 声学传播与策略优化**：球面扩散 + 吸收、SNR→`r_max`、bootstrap/蒙特卡洛置信区间、保护效果–成本 Pareto、NSGA-II/加权标量化；强调 dB 负 SNR 合法、`α` 单位与距离边界。
- **M39 链式建模与生态论文规范**：Q1→Q2→Q3→Q4 接口表、全局主键、上游缺失/重复/越界告警、按个体分组防泄露、生物物理边界检查、删失/伦理/策略量化写作规范。
- **M40 生态声学可视化与指标**：梅尔频谱、KM 曲线、Cox/GLMM 森林图、衰减置信带、Pareto 前沿；AIC/BIC、balanced accuracy、macro F1、C-index、ICC、`r_max` 分位等指标口径。

### 路由与模板

- **feat(SKILL.md)**: §3 增加生态声学索引与 **§3.1 四问路由**（Q1 M35、Q2 M38、Q3 M36+M37、Q4 M38+M05/M14、全链 M39），明确 `call_type`/`r_max`/`penguin_id` 主键与单位一致性；`SKILL.md` 的模型库计数同步为 40 篇（M01–M40）。
- **feat(template)**: 新增 `templates/论文/生态声学_写作模板.tex`，含生存分析、竞争风险/治愈、GLMM、频谱图注、链式说明、删失说明、局限性与伦理、管理策略量化效益八段模板。
- **docs(index)**: `触发词索引.md`、`docs/MODEL-LIBRARY.md`、`README.md` 同步新增六篇与四问路由；`validate-package.mjs` 的 `MODEL_LIBRARY_MIN` 提到 40。

### 测试与升级提示

- 回归：`python3 -m unittest discover -s scripts/tests -p 'test_*.py'` **282 tests OK**；`npm test` **48/48 pass**；`npm run check` **58 项 OK / 0 FAIL / 0 SKIP**；`minimal-ok` 夹具 `verify_all` 十项 **all_pass=true**、退出码 0。
- 本版不改 G1/G3 门禁逻辑，只扩模型库、路由、模板与文档；`package.json`、`package-lock.json`、`dsh.plugin.json`、`values/thresholds.json`、5 个 `preset.yml` 版本统一为 1.0.0。
- 旧工作区升级后模型库从 34 篇变 40 篇，`validate-package.mjs` 的下限已同步；若下游按“34 篇”硬编码，需要改成读目录或 40。

## 0.7.6 (2026-11-26)

本版把《论文生成 skill 病根与硬规则》里优先级最高的两道数据闸落地：**G1 数字单一来源**与 **G3 引用闸门**；同时把写作阶段 R1–R7 与 Phase 4 自检 12 问写回 `SKILL.md`，让“写的时候”就守规则，而不是定稿后靠人眼抓。

### 新增门禁

- **feat(g1-numbers)**: 新增 `scripts/check_numbers.py` 与 `scripts/review_loop/number_trace.py`。全文（摘要/正文/表/图注/附录）每个数字 token 必须回溯到 `results/numbers.json` 或 `求解/**/冻结数字.json`；支持 `{value, unit, source}` 与裸值两种写法；同 key 在不同注册表取不同值直接 FAIL；`{{key}}` 必须能在注册表解析，未知占位/括号不配对 FAIL。白名单只放过年份、章节/图表/公式号、`第N步`、页码、`0-1` 方法记号、月份/日期、保留 N 位小数等结构性数字；结果、参数、百分比、区间端点不在白名单。**整数 token 不再四舍五入匹配小数注册值**：`0` 不会匹配 `0.064`，修掉旧 `numbers` 检查最危险的假绿。
- **feat(g3-citations)**: 新增 `scripts/check_citations.py` 与 `scripts/review_loop/citations.py`。解析 `\begin{thebibliography}`、`.bib`、`results/bibliography.json` 三种文献源；检查空括号 `[ ]` / `[ , ]`、未被正文引用的文献、`[n]` 数字引用越界、每千字引用密度（中文按字、英文按词，默认 ≥1.5/千字）、文献访问日期晚于提交日期。正文 <200 字/词时密度不判定（避免短论文误报），空括号/未引/越界仍照查。没给提交日期但有访问日期记 **SKIP（退出码 3）**，不冒充通过；`--submission-date`、`ULTRAMATH_SUBMISSION_DATE`、`values/thresholds.json` 的 `citations.submissionDate` 三处可取。
- **feat(verify_all)**: `verify_all` 检查项从 8 项扩到 **10 项**：`compile, code, format, placeholder, figures, ai_taste, numbers, traceability, citations, consistency`；新增 `--submission-date`，并把 `citations` / `traceability` 接入 `--soft` 与退出码 3 的未验证收集。`check_numbers` 同时读 `numbers.json` 与 `冻结数字.json`，detail 口径由“冻结值”改为“注册值”。
- **feat(cli)**: 顶层只读检查器新增 `scripts/check_numbers.py`、`scripts/check_citations.py`；`lib/index.js` 的 `REQUIRED_SKILL_FILES` 与 `scripts/review_loop/evidence.py` 的 `_READONLY_CHECK_SCRIPTS` 同步，`evidence` 可直接复验。
- **feat(thresholds)**: `values/thresholds.json` 新增 `traceability.maxUntraceable=0`、`maxKeyConflicts=0`；`citations.maxEmptyBrackets=0`、`maxUncited=0`、`maxOutOfRange=0`、`minDensityPer1000=1.5`、`submissionDate=""`。`common.py` 内置默认值同步。

### 文档与模板

- **docs(skill)**: `SKILL.md` 新增「2.1 写作阶段硬规则（R1–R7）」与「2.2 Phase 4 自检 12 问」，写入数字单一来源、spec→代码→numbers→表→正文→摘要的顺序、`{cite:key}` 工作流、方法声明绑实现、结论阈值、全局账本唯一、承诺必须交付七条；交付清单新增 `results/numbers.json` 与文献表。
- **test(fixtures)**: `benchmarks/apmcm/fixtures/minimal-ok/2023B` 补 `\cite{ref1}` / `\cite{ref2}`，并把 5%/20%/7%/0.071/15分钟/200/300/8核/6.2分钟补进 `冻结数字.json`；该夹具 `verify_all` 10 项全 PASS、退出码 0，`citations` 密度 3.185/千字，`traceability` 23 个数字 token、0 未溯源、15 个注册键。

### 测试与升级提示

- 全量 `python3 -m unittest discover -s scripts/tests -p 'test_*.py'` **282 tests OK**；新增 `test_citations.py` 11 项、`test_number_trace.py` 12 项。
- **breaking**: 论文现在必须带文献表与正文引用（`citations` 否则 FAIL），结果数字必须进注册表（`traceability` 否则 FAIL）。旧工作区升级时先补 `results/numbers.json`（或 `求解/**/冻结数字.json`）和文献表；没有注册表时 `traceability` 记 N/A，不伪造通过，但也不阻断。
- 引用密度阈值对中英文分别按字/词计算；纯英文论文如需单独阈值，可在 `citations.minDensityPer1000` 上按项目覆盖，暂不内置第二套默认值。

## 0.7.5 (2026-11-25)

本版补齐 0.7.4 暴露的两个口径缺口：英文论文的 AI 味不再"一律 SKIP 后交给 `--soft`"，而是真正判定；`gates.py paper` 与 `verify_all` 对同一交付给出相同退出码。

### 行为变化（升级必读）

- **feat(ai_taste-en)**: `check_ai_taste.py` 中英文都判定，按正文自动选语言。中文 ≥200 字（`CJK_MIN_CHARS`）且占主导（按 1 字≈3 词折算后仍多于英文词数）走原中文规则（词表/句式/模板/段落均未改）；否则拉丁词 ≥200（`LATIN_MIN_WORDS`）走新增的英文四类规则——AI 套话（24 条固定短语，每命中 −6、单类上限 −60，刻意不收 robust / holistic / leverage 这类合法学术词）、句首连接词堆叠（moreover / furthermore / additionally 等 8 次内不扣、超出每次 −2、上限 −20）、句式重复（句首 4 词重复 ≥3 次 −3、整句原样重复 ≥2 次 −6、上限 −45）、段落过于均匀（≥3 段且每段 ≥25 词时词数标准差 <15 判 −20）。两者都不足才 SKIP（退出码 3，原因"正文过短"）。新增 `--language auto|zh|en` 强制规则集（强制仍受最短正文约束）。
- **fix(ai_taste-language)**: 混合语言按**主导语言**判定，不再"中文过 200 字即中文"。英文论文夹 250 字中文图注/附录时，旧逻辑会整体走中文词表——英文正文一条规则都不跑，空洞 PASS 100；现在要求中文 ≥200 字**且** `中文字数 × 3 ≥ 英文词数` 才判中文。
- **fix(ai_taste-paragraph)**: `extract_prose_en` 保留空行段落边界、段内硬换行并空格。此前空行被丢弃，整篇并成一段，"段落过于均匀"在 CLI 路径永不触发（只有直接调用检查函数才会命中）。
- **breaking(ai_taste-scope)**: 英文论文不再默认 SKIP。0.7.4 下"英文 → 退出码 3 → `--soft ai_taste`"的交付口径作废：英文正文 ≥200 词即参与打分，干净学术文本 index=0 / quality=100，套话密集文本可低至 26。JSON 顶层 `language` 由字符串改为 `{"code","cjk_chars","latin_words"}`（旧 `cjk_chars` 字段保留），每个文件新增 `words`，多文件权重中文按字、英文按词。
- **fix(gates-soft)**: `gates.py paper` 新增 `--soft`（可重复），透传给 `verify_all` 与摘要，退出码与 `verify_all --soft` 完全一致；非 paper 门禁传 `--soft` 直接退出码 2（"`--soft` 仅 paper 门支持；其余门禁请直接修好，或用 verify_all 显式降级"），不再静默忽略。修复"同一工作区 `verify_all --soft ai_taste`=0 而 `gates.py paper`=3"的双入口不一致。
- **docs/presets**: `SKILL.md`、`README.md` 门禁表、`presets/ultramath`、`presets/ultramath-reviewer`、`verify_all` docstring 与 `docs/TROUBLESHOOTING.md` 第 13 条同步"中英文均判定、正文过短才 SKIP、paper 门支持 `--soft`"。

### 测试

- `test_check_ai_taste.py` 24 项：英文必须 SKIP 的旧断言替换为干净英文应通过（≥80）、套话英文应失败（<80）、英文过短仍退出 3；新增混合语言主导判定、`--language` 强制不豁免最短正文、`extract_prose_en` 保留空行后段落规则真正命中；中文用例全部保留（另含 `--dir` 与文件列表互斥）。
- `test_gates.py` 27 项：新增 `test_soft_ai_taste_lowers_exit_code_to_zero`（SKIP 仍是 SKIP、仅不阻断、退出码 0）与 `test_cli_soft_is_scoped_to_paper_gate`（paper 0 / framework 2）。

## 0.7.4 (2026-11-25)

本版是对 0.7.3 全仓库的深度审查修复：不改设计与功能，只修逻辑矛盾、规则冲突、边界遗漏与参数不匹配。下面凡标 **行为变化** 的条目，升级后旧写法会得到不同结果，请对照修改。

### 行为变化（升级必读）

- **breaking(evidence)**: 证据命令改为**显式白名单、默认拒绝**。0.7.3 放行"包内任意 `.py`"与 `git status` / `git log`——这两类命令成功时恒为退出码 0，等于"什么都没查也能把断言证实"。现在脚本只放行 `check_latex_log` / `check_figures` / `check_ai_taste` 与 `review_loop` 的 `verify_all` / `blind_review` / `gates`；git 只放行带判定选项的只读形式（`diff --exit-code/--quiet`、`grep`、`ls-files --error-unmatch`、`cat-file -e`、`rev-parse --verify`、`show-ref --verify`、`describe --exact-match`）。`state.py`、`freeze_stamp.py`、`adjudicate.py`、无 `__main__` 的库模块、管道与写文件类开关一律 `rejected`；执行前丢弃全部 `GIT_*` 环境变量，杜绝 `GIT_DIR` / `GIT_WORK_TREE` 把只读命令指向别处。旧 findings 里的 `git status` 等写法需改写，示例见 `docs/TROUBLESHOOTING.md` 第 16 条。
- **breaking(adjudicate)**: 证据结果分三态。`PASS`（退出码 == `evidence_expect_exit`）保留原级别；`FAIL`（退出码 == 证伪码）降为 NOTE；**`UNAVAILABLE`**（超时、退出码 2/3/负数、被拒）**保留原严重程度并进入 `pending_blocking`**——没验证成不等于没问题，不再允许静默收敛。新增字段 `evidence_expect_exit`（默认 0；门禁类脚本"有问题才退出 1"必须写 1），`schema.coerce_finding` 负责归一化。
- **breaking(engine)**: `round` 的阻断数**跨轮结转** = 账本里未修的 BLOCK/MAJOR + 本轮新证实项 + 待复验项。此前只数本轮去重后的新 finding，上一轮没修的 BLOCK 到下一轮即被去重归零，被判"无阻断项"假收敛。评审文件坏 JSON 与非法 finding 同样阻止收敛；`reverify` 复验仍 OPEN 的阻断项；`finalize` 在账本未收敛时拒绝登记（`--force` 可强制，但账本如实保留未收敛状态）；`verify` 退出码与 `verify_all` 对齐。
- **breaking(exit-code)**: 退出码 **3 = 有检查项未能验证，必须人工复核，不得并入 0**，全线统一。`verify_all` / `gates paper` / `engine verify`：`unverified` 只收集**阻断项上的 SKIP**；`--soft X` 把 X 的 FAIL 降为 WARN、其 SKIP/N/A 不再阻断（显式降级，不能用来凑绿）；无 TeX 时 `compile` 记 `N/A` 属允许缺失，不触发 3。`blind_review`：席位不足或 `--seats 1/2` 降级评审 → 3（`degraded: true`），下游不得当三席盲评通过。
- **breaking(ai_taste)**: `check_ai_taste.py` **只适用于中文论文**。中文正文不足 200 字时不再"提取不到中文 → 全 0 → 空洞 PASS 100"，而是退出码 3：拉丁词 ≥200 判为非中文论文（如 APMCM 英文论文），否则判为正文过短。`verify_all` 记 `SKIP`。支持一次传多个 `.tex`（`verify_all` 传入的是沿 `\input` 真正参与编译的全部文件，分章论文不再只查主文件），多文件按中文字数加权。
- **breaking(laTeX-log)**: `check_latex_log.py --expect N` 由"恰好等于 N"改为**上限**（`errors <= N` 通过）。旧版 `--expect 2` 遇到 1 个错误行反而判不通过。默认值取 `values/thresholds.json` 的 `compile.maxErrorLines`。
- **breaking(paths)**: `scripts/freeze_stamp.py` 迁到 **`scripts/review_loop/freeze_stamp.py`**（并重写）；`scripts/` 顶层只剩三个只读检查器 `check_*.py`。
- **breaking(workspace)**: `verify_all` / `gates` 的工作区解析改为**带 `求解/` 或 `论文/` 标记的目录优先**（先 `<root>/<题号>/`，再 `<root>`，最后才退回 `<root>/<题号>/`）。旧版在"`PROJECT_ROOT/2026A/` 只放赛题、产物写在 `PROJECT_ROOT/求解/`"的布局下会钻进 `2026A/`，把八项全判为缺产物。
- **breaking(bench)**: 基准的固定种子识别由"只认 `seed=` / `SEED =`"扩到函数调用形式（`np.random.seed(42)`、`default_rng(42)`、`torch.manual_seed(42)`、`RandomState(42)`、`tf.random.set_seed(42)`），行尾注释里的种子不算。自检基线由 **100.0 vs 26.9 变为 100.0 vs 25.9**：缺陷样例正文只有一百多字，AI 味规则不再"字数不足即空洞通过"，改记 SKIP 0 分。
- **breaking(rubric)**: `rubric.json` 升 1.1.0，`award_rule` 修正为"无阻断项且各席过 floor 的前提下，任一席加权总分 ≥85 **且该席无单维 <70** 即国一档"；新增 `blocker_rule`、`degraded_mode`、`near_identical_rule`。原规则"任一席 ≥85 即 award"漏了单维短板与阻断项。

### 修复

- **fix(blind-review)**: 评分卡校验收紧——维度 id 必须是九维之一且**恰好等于该席位的维度集**（不得串席、不得增删），`blockers` 必须是数组且每条 `claim` 非空（`["无"]` 也是非空，会被一票否决），`score` 拒绝 NaN/Infinity/布尔/字符串，卡内自带的 `weighted_total` 必须与机器计算值一致（±0.05，防手填虚高），兼容 rubric `output_schema` 的 `criteria` / `name` 别名。新增 `near_identical`（同维席间极差 <5，疑似三席未独立盲评，只提示不改判定）；低于 floor 时 `issues` 给出人话说明。`test_blind_review.py` 对两份预设的权重行、`rubric.json`、`SEAT_WEIGHTS` **三处逐项断言**（此前文档声称三方一致，却只有两处有守护）。
- **fix(gates)**: `coding` 门此前只看 `结果/`、`图片/` 非空——没有一行代码也能过，现在每个问题必须有语法可编译的 `.py` 脚本；`verifier` 门要求 `求解/verifier-report.md` ≥100 字符，并按 `thresholds.verify`（`passBelow` / `failAbove`）判定分歧率，SUSPECT 必须附仲裁结论，只认带分隔符的写法（避免把阈值说明"分歧率 <10% 判 PASS"误读成实测值）；`paper` 门允许缺失集收敛为 `compile/code/figures`。
- **fix(verify_all)**: 摘要锚点由"只认 `abstract` 环境"扩为"`abstract`/`summary` 环境 → 「摘要 / Abstract / Summary」标题"，自定义版式的英文赛论文不再被静默放行；摘要数值剔除 `\input{0.摘要.tex}`、`\vspace{1em}` 这类命令参数，只算内容数字；论文侧各检查共用 `common.collect_tex_files` 的同一份文件集与剥注释规则。
- **fix(consistency)**: 判据由四条扩为六条——新增 **claim 映射表**（`letter_claims.csv` 等的"信中数字"必须等于冻结键取值，覆盖"信里印 133,284、产物是 134,827.6"这类过期副本）与**数字表格溯源**（含 ≥N 个数的表格必须声明 `frozen-source`）。压误报：绝对化措辞前有否定/近似词（not fully、nearly、接近）或两个数字带不同年份锚点时不报；区间两端都是年份时按年份跨度判，不套降幅公式。
- **fix(figures)**: 排版审美折算错误——旧版 `(DPI+尺寸+背景)/3` 上限只有 1.33/2，**任何图都白丢 0.67 分**，改为 `/4*2`；非推荐 colormap 的扣分从"标注完整性"挪到"配色科学性"（总分不变，只纠正归属）；源码按 UTF-8（兼容 BOM）→ GB18030 → GBK 读取，中文 Windows 另存的 GBK 脚本不再让检查器直接崩溃。
- **fix(encoding)**: `common.read_text` 的首选编码由 `utf-8` 改为 `utf-8-sig`（带 BOM 时顺带去掉开头的 U+FEFF——PowerShell `>` 重定向、部分编辑器另存的 JSON/CSV 常带 BOM，不去掉会让 `json.loads` 直接报错），源码按 UTF-8（兼容 BOM）→ GB18030 → GBK 读取；新增 `collect_tex_files` / `strip_tex_non_content`，论文侧各检查共用同一份"真正参与编译的 .tex"；`state.py` 账本读写兼容带 BOM 或非 UTF-8 的手工编辑账本。
- **fix(thresholds)**: 阈值文件**存在却解析不了**（多一个逗号、顶层不是对象）或显式指定的路径不存在时，`load_thresholds` 原先静默跳过、改用后续候选——把 `awardScore` 调到 90 却写坏了文件，三席 88 分照样按默认的 85 判成 `award`。现在写 stderr `[WARN]`，并随 `print_json` 把 `threshold_warnings` 带进 stdout JSON（下游只解析 stdout 也看得见）。约定位置没有文件不报警；同进程同文件只报一次。
- **fix(sync)**: 陈旧锁回收由 `unlink` 改为 **rename 认领**（`reclaimStaleLock`），消除"两个进程同时判定陈旧、后者删掉前者刚建的新锁"的竞态；新增 `MAX_FREE_LOCK_RETRIES=3`——`waitMs: 0` 时锁刚被回收/释放，原先回收成功后反而立即失败。`auditSkillTree` 原先只有 5 项存在性检查（`模型库/` 是空目录也放行，`review_loop/` 与其余检查器完全不查），缺件要到 Phase 3/4 才以 `ModuleNotFoundError` 暴露；现在按 `REQUIRED_SKILL_FILES`（19 项，含 `review_loop` 全部模块与 `findings_schema.json`）逐项校验且 `模型库/` 须非空。`retire` 新增纯目录名守卫，拒绝 `../x`、绝对路径、`.`/`..`/空串，非法项逐个进 `failed`。
- **fix(validate)**: 新增"随包版本载体"检查（`thresholds.json` 与 5 个 `preset.yml` 的 version 必须等于 package 版本——此前预设停在 0.7.0 而包是 0.7.3）；模型库下限 33 → 34 并校验 `M01` 起编号连续；新增 `$SKILL_ROOT/` 引用检查（112 个指南文件，引用必须能在同步后的技能树解析）；审计清单改为从 `lib/index.js` 的 `REQUIRED_SKILL_FILES` 读取，单一事实来源。
- **fix(ci)**: `real-dsh` 作业由 5 个 `test -f` 改为按审计清单循环断言 21 个落位文件，并断言旧路径 `scripts/freeze_stamp.py`、`.ultramath-previous`、`.ultramath.lock` 不残留。
- **fix(presets)**: 五份预设逐条与代码对齐。主控：验算报告路径与国一档/一票否决口径；Phase 2.5 要求写 `求解/verifier-report.md` 并跑 `gates.py verifier`；一键门禁由"六项"改为"八项"并写明退出码 3；评分卡由 YAML 块改为 JSON 写 `审稿/seat-{a,b,c}.json`；**"超限取多数席结论"改为以 `blind_review.py` 机器判定为准，不得用平均分或多数票改写**；补 `--seats 1` 降级与评审闭环记账命令。工程师：图表由"只允许 matplotlib"改为"首选 matplotlib，无则允许 PIL 等价实现并在 `运行说明.md` 声明"（原文与 SKILL.md、模型库冲突）；**输出段补 `求解/requirements.txt` 与 `求解/运行说明.md`——rubric、SKILL.md、基准多处要求这两个产物，此前没有任何角色负责产出**；随机种子改为优先 `np.random.default_rng(42)`（与模型库 M11 一致，原文强制 `np.random.seed(42)` 而模型库把它列为常见坑）。审稿人：检查清单补 AI 味与验算报告两行。作家：质量分公式、`\newpage` 的表述（分页只在 `.cls` 里，正文 `.tex` 仍不许出现）。工程师/作家/数学家预设删除无法渲染的孤行表头。
- **fix(docs)**: `docs/TROUBLESHOOTING.md` 12 → 20 条（13–20 为评审闭环运行期：退出码 3、技能落位被拒、评分卡非法/席位不足、证据被拒、finalize 未收敛、脚本路径迁移、工作区解析、阈值文件坏掉），所有命令与文案均实跑核对；`benchmarks/README.md` 判定规则改为与 `blind_review.py` 一致，门禁分值"六项（8）"更正为五项；`templates/论文/README.md` 更正 `--expect` 语义，并删除"`verify_all` 会解析 `verify_template.py` 输出"的不实描述（从未接线）；README / SKILL.md / AGENTS.md / ARCHITECTURE.md 同步八项门禁、交付清单、审计清单与锁机制。

### 回归补修（Windows 复核，0.7.4 内）

- **fix(consistency)**: claim 映射表的搜索范围收窄为「`<工作区>/求解/`；没有 `求解/` 时只看论文目录」。旧实现在缺 `求解/` 时退回 `workspace.rglob`，而 `workspace` 默认是 `paper_dir.parent`——论文目录放在共享位置（`%TEMP%`、跨项目文件夹）时，会把**机器上残留的别人的** `letter_claims.csv` 当本项目产物，报出与本文无关的"冻结键不存在"：同一份干净论文在 CI 通过、在开发机失败，且 detail 无法指向真因。新增 2 项回归（兄弟目录的无关 CSV 必须忽略；论文目录内的映射表仍要核对）。同时修掉 `test_consistency.py` 的 `if __name__ == "__main__"` 被夹在文件中间的问题——直接运行该文件时，后半的 claim 与数字表格用例根本不执行。
- **fix(bench)**: `--self-test` 改为按**本机依赖**计算「门禁串联」上限：缺 Pillow/numpy 时上限 13/20（合规样例 93.0、缺陷样例 22.7、分差 70.3），并在输出里逐条 `[SKIP]` 说明哪些项没验证；不再在没装 Pillow 的机器上把"没验证"判成"合规样例被门禁误扣"（此前必然假红，还连带把 cp1252 控制台用例拖失败）。`compile`（2 分）不参与扣分：`verify_all.check_compile` 读的是已有 `论文.log`，不要求本机装 TeX。新增 1 项 `PYTHONPATH` 桩回归（`test_bench_self_test.py`），让"缺 Pillow"在任何机器上都能确定性复现。
- **fix(common)**: `read_text` 统一把 CRLF / lone CR 归一化为 `\n`。Windows 开发机 `core.autocrlf=true` 时磁盘上是 CRLF，各判据混用 `$` 锚点与 `splitlines()`，尾部 `\r` 会让"行尾"多一个空位，也让同一文件在 Linux/Windows 上的哈希与逐字节比较分叉。新增 1 项回归。
- **chore(git)**: 新增 `.gitattributes`（`* text=auto eol=lf` + 常见二进制标记），文本一律 LF 入库/检出，避免 CRLF 落盘引发跨机器分叉。
- **fix(test)**: `test_blind_review` 的 CLI 断言把 `values/thresholds.json` 当字面量，Windows 的 `\` 分隔符下失败；改为归一化分隔符后再断言。

### 测试与校验

- **test**: Python 单测 162 → **249**（Windows / Python 3.13 实测 0 失败、4 项 skip：2 项"需要 Pillow 生成测试 PNG"、2 项"git 不在 PATH"；Linux 依赖齐全时 0 skipped）。新增 `test_skill_tree_contract.py` 9 项：审计清单 ↔ 真实 import 图 ↔ `$SKILL_ROOT` 引用；`test_common.py` 补 18 项：阈值坏文件报警、BOM/GBK/CRLF 读取、LaTeX 源收集；`test_bench_seed.py` 5 项 + `test_bench_self_test.py` 1 项（`PYTHONPATH` 桩复现"缺 Pillow"）；consistency 增 2 项搜索范围回归；证据白名单、盲评、gates、verify_all、ai_taste 各有补充；"缺 Pillow → 退出码 3"的用例改用 `PYTHONPATH` 桩稳定复现，不再依赖"恰好没装 Pillow 的机器"。JS 单测 43 → **48**（含"真实随包技能树必须通过审计"与锁三态；本机未装 `node_modules` 时因缺 `schemastery` 无法运行，Linux 48/48 已验）。`validate-package.mjs` 56 → **58** 项（源码树）/ 59 项（`--pack`）全 OK；`build-cordis-patch --check` OK；APMCM 自检 100.0 vs 25.9（分差 74.1）；缺 Pillow/numpy 时 93.0 vs 22.7（门禁上限 13/20，输出逐条 `[SKIP]`）；模板静态自检 0 issues。
- **version**: `package.json` / `package-lock.json` / `dsh.plugin.json` / `values/thresholds.json` / 5 个 `preset.yml` 统一为 0.7.4，`cordis.patch.yml` 重新生成。

## 0.7.3 (2026-11-24)

- **feat(gate)**: 新增 `consistency` 检查（`verify_all` 由七项扩为八项），把"单个数字都对、两处不是同一个数"变成可判定规则。六个判据：① 绝对化措辞（`full/fully/complete/100%/全部/完全/彻底`）与 0–95% 的百分数同句即 FAIL——把存量电动化率 50.07% 称作 "full electrification" 属此类；② 区间算术自洽，`from A to B (C, P%)` 必须满足 `C≈A−B` 且 `P≈C/A`（容差 0.5%，可在 `values/thresholds.json` 调），端点手改、旧数残留都会露出来；③ 生成物溯源，表/引文上方 `% frozen-source: <path> sha256:<64hex>` 的哈希必须与源文件当前内容一致，源更新而段未重生成即 FAIL；④ 手抄引文，`quote` 块含 ≥3 个带千分位/小数的数却无溯源声明即 FAIL（提示改用 `\lstinputlisting`）；⑤ `letter_claims.csv` / `表18_信函数字核对.csv` 的"信中数字"必须与冻结键取值一致（覆盖"信里印 133,284、产物是 134,827.6"这类过期副本）；⑥ 数字表格强制溯源，含 ≥12 个数的表格必须写 `frozen-source: <path> sha256:<hex>` 或 `frozen-source: manual`，两者皆无即 FAIL——表是重算后最容易被忘掉的一块。新增 `scripts/freeze_stamp.py` 生成溯源码；新增 21 项回归测试；APMCM 自检维持 100.0 vs 26.9（新检查不参与基准计分，基线未漂移）。
- **fix(encoding)**: `decode_bytes` 的解码顺序改为 utf-8 → gb18030 → gbk → locale → mbcs。原先把 `locale.getpreferredencoding()`（英文 Windows 为 cp1252）排在 GBK 之前，单字节代码页会把任意字节"成功"解码，GBK 中文被静默变成乱码且不抛异常；补 locale=cp1252 的回归测试。
- **fix(console)**: `bench_apmcm.py` 自检入口补 `setup_stdio()`，cp1252 控制台不再因 `print` 中文表头而 `UnicodeEncodeError`；新增以 `PYTHONIOENCODING=cp1252` 跑完整自检的回归测试。
- **ci**: Windows runner 补装 `pnpm@10`（`real-dsh` 作业此前因无 pnpm 直接 exit 127）；测试读取子进程输出改为 bytes 后自行 UTF-8 解码，避免 `text=True` 在 cp1252 下解 UTF-8 失败。GitHub Actions 三作业（ubuntu / windows / Real DSH）全绿。

## 0.7.2 (2026-11-24)

- **feat(gate)**: 新增 `placeholder` 检查（`verify_all` 由六项扩为七项），拦截"模板示例没改就交"。模板为了让"打开即能编译"自带了示例正文，其中的 12.3% / 82.1% / 1\,864 等数字是编造的，而 `format` 的"摘要含数值"会被它们骗过；`placeholder` 只匹配渲染文字（注释已剥离），命中即 FAIL 并逐条报出文件与原因。覆盖六类残留：标题/关键词占位、示例正文段、`示例数值` 标记、省略号、流程图"步骤1–9"九宫格（需 ≥3 个才判，避免误伤正文）、`占位图` 空框、参考文献"张某某"类假作者。同一文件同一原因去重，避免重复条目挤占输出。新增 7 项回归测试。
- **fix(latex)**: 流程图行距 `y=0.7cm → 0.55cm`。原值下图块塞不进第 2 页剩余空间，会在 1.2 下方留下约 1/3 页空白；调整后图 1 与 2.1 标题同页，整页填满且不拥挤，全文仍为 8 页。
- **docs**: 修正模板 README 中不实的验证环境（原文写 TeX Live 2026，实际为 XeTeX 3.141592653-2.6-0.999993 / TeX Live 2022 Debian）；修正"正文 8 页"的页数表述（实为全文 8 页 = 摘要 1 + 正文 7）；补充模板示例正文的性质说明与 `placeholder` 门禁提示；`SKILL.md` 门禁项数同步为七项。
- **test**: Python 单测 132 → 139；模板实际编译复验 8 页 / 0 错误 / 0 未定义引用 / 0 缺字；APMCM 自检维持 100.0 vs 26.9（新增检查项不参与基准计分，基线未漂移）。

## 0.7.1 (2026-11-24)

- **fix(sync)**: 技能同步只规范化已知文本资产的行尾，PNG、字体和其他二进制文件改为逐字节复制，避免 UTF-8 解码/再编码破坏文件；新增二进制复制与变更检测回归测试。
- **fix(sync)**: 启动时恢复上次崩溃留下的 `.ultramath-previous`，即使新包随后未通过暂存审计，也不会让旧技能目录消失；退役目录清理异常改为记录失败而不是让宿主启动崩溃。
- **fix(bench)**: 补齐被 `.gitignore` 误排除的 minimal-ok / typical-defect 求解代码、冻结数字、图片与编译日志，并为夹具增加显式入库规则。干净仓库自检由失败（53.0 vs 0.0）恢复为 100.0 vs 26.9。
- **fix(contract)**: 宿主契约检查不再漏掉本插件自身的 `Config`，会实际导入入口并校验配置；同时支持 npm 全局安装时的 `@deepseek-ai/dsh/node_modules` 嵌套依赖树，不再被外层同名 scope 误导。
- **fix(pack)**: npm 发布包排除 `__pycache__`、`.pyc` 与 `.pytest_cache`，`validate-package.mjs --pack` 新增缓存泄露阻断；实际发布包由 108 个文件降为 106 个源码资产。
- **ci**: push/PR 同时覆盖 `master` 与 `main`；Python 测试和 APMCM 自检不再允许静默跳过；新增 `real-dsh` 任务，在 DSH 0.2.2-rc.5 / Node 24 上真实安装插件、校验 187 项宿主契约、启动 Web 并检查技能同步与 HTTP 响应。
- **docs**: 安装地址改为本地路径与当前私有 Gitee 仓库；明确 `--dump-config` 不执行 `apply`；删除“尚无 Python 测试”的过期说明，同步真实验证版本和基准分。
- **test**: JS 单测 40 → 43；真实 DSH Web 启动、认证页面 200、技能入口/模型库/模板/检查脚本同步均已实测。

## 0.7.0（未发布）

- **breaking(presets)**: 预设不再复制到 `~/.dsh/.agent-presets/`（DSH 已不读该目录）。5 个预设改由 `cordis.patch.yml` 中 `name: '@deepseek-ai/dsh-agent-preset'` 的声明行提供，DSH 启动时直接注册；声明行任一子行非法会导致整组预设注册失败。升级后旧 `.agent-presets/` 残留可删。
- **feat(build)**: 新增 `scripts/build-cordis-patch.mjs`，从 `presets/<id>/preset.yml`、`presets/<id>/agent.cordis.yml` 与 `presets/_common/agent.cordis.yml` 生成 `cordis.patch.yml`；`--check` 校验入库一致性，CI 必跑。补上 `presets/_common/` 与 `values/`。
- **feat(sync)**: 技能同步改为 staging → 校验 → 加锁 → 原子替换，失败时目标目录保持原状；同步内容新增 `values/`（阈值单一权威源）；陈旧锁可回收。
- **feat(contract)**: 新增 `scripts/check-host-contract.mjs`，用宿主自己的插件树校验声明行（包解析、Config schema、预设必填字段），提前暴露"预设看不到"的 schema 错误。
- **feat(config)**: `announceToAgent` 默认改为 `false`；Config 提供 `enabled` / `announceToAgent` / `skillRoot`。
- **feat(display)**: 新增 `icon.svg`、`locale/en.json`、`locale/zh.json`，Plugin Manager / hub 可显示标题、描述、图标与详情页（`meta.detail` → `docs/DETAIL*.md`）。
- **docs**: README 重写（安装、5 预设、Phase 0–4 与门禁、产物结构、限制、故障排查、开发）；新增 `docs/ARCHITECTURE.md`、`docs/TROUBLESHOOTING.md`、`docs/DETAIL.md`、`docs/DETAIL.zh.md`；`AGENTS.md` 更新为两处同步与声明行构建流程。
- **ci**: CI 改为 Ubuntu + Windows 双矩阵，增加 patch 一致性、JS 单测、宿主契约与 Python 单测步骤；npm publish 增加前置校验与 `--provenance`。
- **fix(windows)**: shell 命令按平台拆分，Windows 走 pwsh，不再依赖 bash。
- **fix(ai_taste)**: `check_ai_taste.py` 改为**先抽正文再统计**——剥掉注释、数学环境、verbatim/代码、命令名与花括号后只在中文正文上算句式/段落/高频词。旧版直接对 `.tex` 源码做"句首 5 字符"统计，`\begin{`、`\includegraphics`、`\input`、`\memb` 等命令片段被当成重复句式，**任何结构完整的论文都会被判质量分 0**（基准测试在合规样例上实测命中）。同时修正：`首先/其次/最后`单字连接词不再单独扣分（三件套同时出现才计分）、`针对问题X` 超过 6 次才判模板化、"段落长度"改在正文段落上算标准差。新增 4 例回归测试（含"注释里的 AI 词不计数"）。
- **fix(format)**: `verify_all.py` 的格式门从"裸字符串包含"改为**命令级匹配**（`\tableofcontents`/`\newpage`/`\pagebreak`，注释里的字面量不再误判），并按 `\input`/`\include` **递归收集实际参与编译的 .tex**，新增**悬空引用**（`\cref`/`\ref`/`\eqref` 无对应 `\label`）与**重复 `\label`** 两项判定。修 `Path.with_suffix` 把 `5.1.问题1建模` 的后缀误判成 `.问题1建模` 的坑。新增 3 例测试。
- **fix(standalone)**: `sync-standalone.mjs --check` 在目标目录尚未生成时改为 `[SKIP]` 退出 0（此前干净检出会因"目标不存在"直接 exit 1），避免 CI 假红。
- **feat(bench)**: 新增 `benchmarks/apmcm/`（17 道赛题、11 篇官方选登优秀论文与逐篇 meta、三席评审 rubric 与锚点、11 篇人工参考分、`fixtures/{minimal-ok,typical-defect}`）与 `scripts/bench_apmcm.py`（五维打分 + `--self-test` 判别力断言）、`scripts/fetch_apmcm_corpus.py`（sha256 校验的语料抓取）。实测基线：合规样例 100.0 / 缺陷样例 22.9。
- **feat(gate)**: `verify_all.py` 的工作区解析同时接受 `root/<题目>/求解/` 与"当前目录就是项目目录"（`root/求解/`）；SKILL.md §2 增一条**一键门禁**命令；主控与审稿人 persona 都在 Phase 3/终审里接了这条命令，门禁不再只存在于文档表格里。
- **fix(gate)**: `verify_all.py` 的 `all_pass` 不再把 `N/A` 当通过——原先只要有一项 PASS、其余全部 `N/A` 就判成功，**删掉整个 `论文/` 目录仍能过门禁**（基准 e2e 实测复现）。现在交付清单里的必备产物缺失记入 `missing` 并阻断；新增 `--allow-missing CHECK` 显式豁免（默认只豁免 `compile`，无 TeX 属环境事实，论文侧由 `论文.pdf` 是否存在单独兜底）。`check_numbers` 改为按 `\input` 递归读取实际参与编译的 .tex（分章模板不再恒 FAIL）。`gate_paper` 的豁免集收敛为 `compile/code/figures`。
- **feat(blind-review)**: 新增 `scripts/review_loop/blind_review.py` 与 `templates/审稿/评分卡.md`，把 Phase 4 三席盲评变成可执行门禁：校验 `审稿/seat-{a,b,c}.json` 齐全、权重和 = 1.00、每维带原文证据、blockers 非空，按 `blindReview` 阈值算加权分并给出 `verdict ∈ {incomplete, invalid, fail, pass, award}`；同维席间极差超阈值只进 `recheck_dimensions` 要求带证据重评，**不取平均**。审稿人 persona 的 scorecard 由 YAML 改为同格式 JSON 并接上该命令。
- **feat(library)**: 模型库 34 篇补稳定编号 `M01–M34`（frontmatter `code:` + `触发词索引.md` 编号列 + SKILL.md 索引表），论文与 persona 的引用格式统一为「模型库 M18《机理分析类》」；`validate-package.mjs` 校验编号存在且不重复。`_模板.md` 同步为五字段约定。
- **fix(figures)**: `check_figures.py` 找不到对应 Python 源码时按中性 2.0/3 计（原直接 0 分，把 Pillow 或外部渲染的图系统性误杀），保存/轴标签的源码正则放宽到 `save_figure|savefig|to_png|write_png|imsave` 与 `set_[xy]label|text_xy|draw_text`。
- **docs(skill)**: SKILL.md 与门禁对齐——Phase 0 的"五问递进表"改为"N 问（N = 题目小问数）"、退出码补全 `3 = 缺依赖未验证（必须人工复核）`、`--expect 0` 语义写明、目录契约说明产物可下沉 `PROJECT_ROOT/<题号>/`、图表约束改为"优先 matplotlib，缺失时允许等价渲染器并在 运行说明.md 声明"、交付清单补 `求解/进度.md` 与 `审稿/seat-*.json`、降级表新增"仅单智能体时三席降级为自评并声明"。目录名 `审稿结果/` 统一为 `审稿/`。
- **fix(sync)**: 技能同步跳过 `__pycache__`/`.pytest_cache`（跑过模板校验脚本后，字节码缓存曾被一起同步进技能目录，让目标树每次都判为"脏"并重复替换）。`filesUnder` 与 `copyTree` 共用同一忽略集，新增回归测试。
- **test**: Python 单测 106 → 132 例（`scripts/tests/`），JS 单测 39 → 40 例（`node scripts/test-lib.mjs`，进程内跑，不依赖 `node --test` 的子进程）。

## 0.6.3 (2026-08-24)

- **fix(compat)**: 修复「点预设无法从标准模式切换到 UltraMath」——DSH 主机升级 `@deepseek-ai/dsh-tool-fs-search` 后，其配置 schema 把 `sampleOverCapGlobResults` 从可选改为必填（无默认值）。ultramath 的 5 个预设（主控 + 数学家/工程师/作家/审稿人）的 `tool-fs-search` 条目未声明该字段，导致挂载校验被拒（`$.sampleOverCapGlobResults missing required value`），整个预设切换失败。现在 5 个预设的 `tool-fs-search` 条目补齐 `config: { sampleOverCapGlobResults: false }`（与 router-standard 标准预设一致），切换恢复正常。

## 0.6.2 (2026-08-24)

- **fix(eol)**: 修复「预设可见但无法创建会话」问题——部分 Windows 环境的安装链路（git autocrlf / 解包工具）会把 `agent.cordis.yml` 的行尾破坏成 CRLF 甚至 CR-only，导致 DSH 的 YAML 解析器把首行注释 `# ...` 与 `- id: persona` 合并为同一行（`#` 开头使整行成为注释，组成行为空）。`syncOnePreset`/`syncSkillTrees` 现在在复制时把文本行尾统一规范化为 LF（`copyFilePreserving` 写规范化字节，`sameFile` 做规范化比较），保证 `~/.dsh/.agent-presets/` 与 `~/.dsh/skills/ultramath/` 里永远是干净 LF，与安装链路的行尾状态无关。新增 CRLF 回归测试（29→30）。

## 0.6.1 (2026-08-24)

- **fix(crash)**: 修复 GitHub Issue #1 —— Windows 非 ASCII 路径下 `cpSync` 递归复制中文目录名硬崩溃整个 DSH 主机（0xC0000409）、`rmSync` 静默失效。`lib/index.js` 全部改为逐文件 `copyTree`/`removeTree`/`unlinkFile`（保留 mtime，幂等语义不变）；新增 6 例中文路径回归测试（23→29）。
- **fix(scripts)**: 审稿人 persona 证据脚本清单与随包内容对齐——只保留真实存在的 `check_figures.py`/`check_ai_taste.py`，删除对不存在的 `check_consistency.py`/`check_abstract_numbers.py`/`check_abstract_page.py` 的引用；`syncSkillTrees` 现在把 `scripts/`（check_*.py + review_loop/）一并幂等同步到 `~/.dsh/skills/ultramath/scripts/`，使 persona 的 `SKILL_ROOT/scripts/` 引用运行时可解析。
- **fix(validation)**: `validate-package.mjs` 新增审稿脚本引用一致性校验（presets/README 引用的每个 check_*.py 必须真实存在 + check_figures/check_ai_taste 必备），杜绝再次漂移。
- **fix(deps)**: `peerDependencies` 由 `cordis` 改为 `@deepseek-ai/cordis@^4.0.1`（与官方插件一致），消除 npm/pnpm 安装时拉入无关 `cordis@4.0.0-rc.8` 的问题。
- **fix(review_loop)**: `verify_all.py` 检查脚本路径由内部工作区的 `审稿/` 改为随包 `scripts/`（与 DSH 插件布局一致）；SKILL.md/README 中 review_loop 措辞降权为「审稿收敛」。
- **fix(writer)**: 摘要页数验证由不存在的 `grep 'abstract:end' 论文.aux` 改为 `pdfinfo 论文.pdf` 实际页数核对。
- **fix(figures)**: `check_figures.py` 的 figure_style 检查降级为信息记录（该模块按约定不进包），不再对无法使用的模块扣分/误报。
- **fix(retire)**: `apply()` 接线 retire 列表（当前为空，改名/移除资产时填表即生效）。
- **docs**: 删除与 README.md 字节相同的 README.zh.md（v0.5.0 changelog 的「真翻译」声明与实际不符，README.md 本身即为中文）；README 同步修正脚本清单与同步范围描述。

## 0.6.0 (2026-08-23)

- **feat(abstract)**: `摘要写作增强.md` 补实 93 篇国赛优秀摘要语料方法论精华（九条原则 + 三段式骨架 + 两阶段闭环「起草→二次验证」+ 评审 30 秒阅读路径 + 高频误区 + 硬性自检），3.8KB → 8.0KB。
- **feat(review)**: 审稿人新增结构化 scorecard（YAML，权重+0-100 分）+ 阈值表（国一≥85/floor70、国二≥75/floor60）+ 严重度阶梯（blocker/high/medium/low 映射 B1-B9）+ 学术诚信 7 类门控。
- **feat(judge)**: 主控 Phase 4 终审升级为三席独立盲评（A 旗舰通审/B 创新与决策/C 正确性可复现，防评分锚定，分歧>20 分证据仲裁，最多 2 轮重评）。
- **feat(manual)**: 主控新增 Friendly Mode 人工把关（触发词启用，关键决策点编号选项，与全自动互斥）。
- **feat(freeze)**: 工程师新增「数字冻结 + 传播检测」——`冻结数字.json` 让论文每个数字可追溯到 CSV/脚本输出，改代码后 grep 检测 stale 引用，接线已随包 `check_*.py`。

## 0.5.0 (2026-08-23)

- **feat(self-contained)**: 论文模板（`templates/论文/`：`.tex`/`.cls`/`merge_tex.py`，不含 fonts）与确定性审稿脚本（`scripts/check_*.py`、`scripts/review_loop/*`）随包分发；作家/主控 persona 改读随包 `SKILL_ROOT/templates/论文/`。
- **feat(runtime)**: `syncSkillTrees` 现在把 `templates/` 一并幂等同步到 `~/.dsh/skills/ultramath/templates/`，修复随包模板运行时不可达；新增 2 例测试（21→23）。
- **feat(fonts)**: `format.cls` 字体降级链（SimSun/SimKai → Noto CJK → Fandol），缺字体不报错；主仓模板与随包副本统一。
- **feat(progress)**: 全流程进度可视化协议——主控 persona 用 `todo_write` 驱动 6 阶段 + 维护 `求解/进度.md`，收尾渲染 steps/progress；4 角色交接摘要写入进度文件（已回写主仓 `.claude/agents/`）。
- **fix(compliance)**: 新增 `lib/index.d.ts`、`peerDependencies{cordis}`、补全 `files`（lib/src/templates/scripts），`plugin_check` 从 fail 修复到 0 error（仅余 not-in-hub 警告）。
- **docs**: `README.zh.md` 真翻译；`AGENTS.md` 修正 kind=bundle 判定与 sync-standalone 发版前置检查。
- **tooling**: 新增 `scripts/sync-standalone.mjs`（独立仓增量同步，`--check`/`--apply`）。

## 0.4.0 (2026-08-22)

- **fix(skill)**: 修复插件技能不可用问题——`lib/index.js` 现在会把 `SKILL.md` 与 `skills/模型库/` 幂等同步到 `~/.dsh/skills/ultramath/`，DSH 新会话可发现 `ultramath` 技能并读取模型库。
- **fix(skill)**: 重写根 `SKILL.md`，补齐 YAML frontmatter（`name` / `description`）与完整主入口内容（入口路由、5 角色分工、Phase 0-4、模型库索引、关键约束、交付清单）。
- **feat(validation)**: `validate-package.mjs` 增加根 `SKILL.md` frontmatter/必要章节校验，杜绝坏技能文件通过 CI。
- **feat(test)**: `test-lib.mjs` 新增 `validateSkillMarkdown` 与 `syncSkillTrees` 测试，覆盖首次同步/幂等/清理/恢复/retire/非法 SKILL.md。
- **feat(runtime)**: 插件公告 `systemPrompt` 现在包含同步后的模型库绝对路径。
- **fix(ci)**: `publish.yml` 校验前增加 `npm ci`，修复 `validate-package.mjs` import `schemastery` 时依赖未安装导致的发布失败。
- **chore**: 同步 0.3.0 基线（技能 frontmatter/触发词索引校验、`npm test`、README 重写、CHANGELOG）。

## 0.3.0 (2026-08-18)

- **test**: 新增 lib 单测（`scripts/test-lib.mjs`，node:test，12 例：agent.cordis 校验 / 幂等同步 / 多余文件清理 / retire / DSH_HOME 解析），新增 `npm test` 脚本与 `package-lock.json`。
- **scripts**: `validate-package.mjs` 增加技能 frontmatter（name/description）与触发词索引完整性校验（覆盖无遗漏、无死引用）。
- **skills**: `触发词索引.md` 补齐 5 篇新增技能（凸优化与非线性规划 / 启发式优化 / 全局敏感性分析 / LaTeX排版与编译 / 出版级图表规范）与 系统动力学.md，计数更正为 33。
- **ci**: 流水线增加 `npm ci` + `npm test` 步骤。
- **docs**: README 重写为可核验声明（安装 / 工作原理 / 阶段 / 验证命令），移除 plugin_check 徽章。

## 0.2.0 (2026-08-18)

- **feat(preset)**: 顶层 UltraMath 主控预设（自包含全流程角色切换）+ 数学家 / 工程师 / 作家 / 审稿人 4 个单阶段角色预设，版本 0.2.0。

## 0.1.0 (2026-08-18)

- **feat**: dsh-ultramath v0.1.0 数学建模竞赛多 Agent 求解插件：bundle 主形态（`cordis.patch.yml` insert id=ultramath）+ registry 元数据（`dsh.plugin.json`），33 篇模型库技能随包分发。
