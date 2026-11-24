# Changelog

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
