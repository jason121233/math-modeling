# 架构

本文描述 dsh-ultramath 0.7.0 的运行时结构：**声明式装载**（预设）与**运行时落盘**（技能）两条链路，以及 Phase 0–4 的产物数据流。

## 总览

```
┌──────────────────────── 发布形态 ────────────────────────┐
│ package.json                                             │
│   main        → lib/index.js                             │
│   icon        → icon.svg                                 │
│   dsh.bundle.patch → cordis.patch.yml                    │
│ locale/en.json  locale/zh.json  docs/DETAIL*.md          │
└───────────────┬──────────────────────────┬───────────────┘
                │                          │
     ┌──────────▼───────────┐   ┌──────────▼──────────────┐
     │ cordis.patch.yml     │   │ lib/index.js (node 半侧) │
     │  - insert:           │   │  apply()                │
     │    id: ultramath     │   │   ├─ stageSkillTree      │
     │    id: preset-*  ×5  │   │   ├─ auditSkillTree      │
     └──────────┬───────────┘   │   ├─ 加锁 / 原子替换      │
                │               │   └─ 可选提示注入          │
   ┌────────────▼───────────┐   └──────────┬──────────────┘
   │ @deepseek-ai/          │              │
   │ dsh-agent-preset ×5    │              ▼
   │  → agentPresets        │   ~/.dsh/skills/ultramath/
   │    registry            │   （SKILL.md + 模型库 + templates
   └────────────┬───────────┘     + values + scripts）
                │
                ▼
        新建会话的预设选择器
        （UltraMath / 数学家 / 工程师 / 作家 / 审稿人）
```

两条链路互不依赖：即使技能同步失败，预设仍会出现；技能同步失败会记 warn，且不注入提示。

## 能力与适用边界

五个预设各管一段，主控负责按 Phase 推进并在角色间交接：

| 预设 | 职责 |
| --- | --- |
| `ultramath` | 主控：读题 → 框架 → 推导 → 编码 → 验算 → 论文 → 审稿，按门禁决定能否进入下一阶段 |
| `ultramath-mathematician` | 读题、模型选型、写 `求解/模型推导/*.md`，不写代码不写论文 |
| `ultramath-engineer` | 把模型变成可运行代码，产出 `结果/*.csv` 与 `图片/*.png`，含 Phase 2.5 独立验算 |
| `ultramath-writer` | 多文件写作 → `xelatex` 连跑 2 遍 → 编译门禁与排版修复 |
| `ultramath-reviewer` | 九项阻断检查 + 确定性证据脚本，输出 `审稿/审查清单.md` |

随包交付：预设声明行（`cordis.patch.yml`）、领域模型库与 `触发词索引.md`（篇数以 `skills/模型库/` 为准）、`templates/论文/`（`cumcmthesis` 模板与 `merge_tex.py`）、门禁脚本（`check_figures.py`、`check_ai_taste.py`、`check_latex_log.py`、`review_loop/`）、阈值单一来源 `values/thresholds.json`。

环境要求：Node 22+、支持 bundle patch 与 `@deepseek-ai/dsh-agent-preset` 的 DSH、Python 3.10+（门禁脚本）、`xelatex`（仅论文 PDF 与编译门禁需要）、Windows 用 `pwsh`。

诚实边界：不替你选题，不判断模型是否"正确"，不替代同行评审，不保证获奖；无网、无 TeX、无 matplotlib 时按各预设的降级路径继续，但论文门禁会明确失败而不是伪造通过。预设只在**新建会话**时选择，创建后不能中途切换。

## 1. 装载链路（声明式，无磁盘预设目录）

`package.json` 的 `dsh.bundle.patch` 指向 `cordis.patch.yml`。DSH 启动时把其中 `- insert:` 下的行挂进插件树：

| row id | name | 作用 |
| --- | --- | --- |
| `ultramath` | `dsh-ultramath` | 插件本体：`apply()` 同步技能树，按配置注入提示。 |
| `preset-ultramath` | `@deepseek-ai/dsh-agent-preset` | 主控预设。 |
| `preset-ultramath-mathematician` | 同上 | 数学家。 |
| `preset-ultramath-engineer` | 同上 | 工程师。 |
| `preset-ultramath-writer` | 同上 | 作家。 |
| `preset-ultramath-reviewer` | 同上 | 审稿人。 |

`@deepseek-ai/dsh-agent-preset` 的 `Config` 为：

```ts
{ id: string, name?: string, description?: string,
  order?: number, plugins: any[] /* required */ }
```

它在 `Service.init` 里调用 `ctx.agentPresets.register(config)`（`inject = ['agentPresets']`）。新建会话时，前端从 registry 读取可选预设。

关键点：

- **没有** `~/.dsh/.agent-presets/` 复制步骤。0.6.x 的该目录在 0.7.0 不再被读取。
- 注册是**全有或全无**：任一 `preset-*` 行的 config 不满足 schema（缺 `plugins`、拼错字段、插件内层 schema 不认），整组预设注册失败，会话里一个都看不到。`scripts/check-host-contract.mjs` 用宿主真实插件树提前验证这一点。
- `cordis.patch.yml` 是**生成物**，来源是 `presets/_common/agent.cordis.yml` + `presets/<id>/{preset.yml,agent.cordis.yml}`，由 `scripts/build-cordis-patch.mjs` 生成；`--check` 在 CI 防漂移。

## 2. 技能同步链路（运行时落盘）

`lib/index.js` 的 `apply()` 调用 `syncSkillTrees(源=包根, 目标=<skillRoot>/ultramath)`：

```
包内                               目标
skills/模型库/  ─┐
templates/      ─┼─ stage ─► <skills>/.ultramath-staging-xxxx/ultramath
values/         ─┤              │
SKILL.md        ─┘              ├─ audit（失败→删暂存，目标不动）
scripts/check_*.py ────────────┤
scripts/review_loop/ ──────────┘
                                 ▼
                        .ultramath.lock 串行化
                                 ▼
                  原子替换（旧目录 → .ultramath-previous）
                                 ▼
                       清理备份 / 退役旧技能目录
```

- 源目录：`skills/模型库`、`templates`、`values` 按 basename 落位；`scripts/` 只取顶层 `check_*.py` 与 `review_loop/`。
- 落位前校验（`auditSkillTree`）：`SKILL.md` frontmatter 与必要章节、`模型库/`、`templates/论文/论文.tex`、`scripts/check_latex_log.py`、`values/thresholds.json`。校验失败时**目标保持原状**，不会留下半成品。
- 幂等：内容一致则跳过（`treeIsCurrent`），不重复写盘。
- 文件类型：只对扩展名明确的文本资产统一 LF 行尾；PNG、字体等二进制按原始字节复制和比较，不能经过 UTF-8 解码。
- 崩溃恢复：启动先检查 `.ultramath-previous`。目标目录缺失时先恢复旧版本，目标已完整落位时清理旧备份；该步骤发生在新包暂存审计之前，因此新包损坏也不会让旧技能消失。
- 并发：`<skills>/.ultramath.lock` 加锁；进程崩溃留下的陈旧锁会被回收；多 profile 共用 `~/.dsh/skills` 时串行执行。
- 目标目录 `~/.dsh/skills/ultramath` 由 DSH 的 skill-filesystem 从 `~/.dsh/skills` 用户根发现。**不要手改**，下次启动会被覆盖。
- 配置：`enabled`（默认 true）、`skillRoot`（默认空 → `~/.dsh/skills`）、`announceToAgent`（默认 false；开启后注入 ≤120 token 提示，仅在同步成功后注入）。

## 3. 数据流（Phase 0–4）

```
题目/数据
   │
   ▼
Phase 0 读题 ──► Phase 0.5 框架 ──[门禁1]──► Phase 1 推导
                    │                          │
     求解/模型推导/框架设计.md        求解/模型推导/问题X_数学推导.md
                                               │
                                               ▼
                          Phase 2 编码 ──[门禁2]──► Phase 2.5 验算
                          │                         │
        求解/问题X/问题X_求解.py           分歧率 <10% / 10–30% / >30%
        求解/问题X/结果/*.csv                     │
        求解/问题X/图片/*.png                     ▼
        求解/问题X/冻结数字.json            Phase 3 论文 ──[门禁3]──► Phase 4 审稿
                                            │                       │
                                   论文/*.tex → 论文.pdf      审稿/审查清单.md
                                                                   │
                                                              blocker → 回退 Phase 1/2/3
```

- 每个阶段的状态与交接写在 `求解/进度.md`（frontmatter `phase/status/current` + 6 行阶段表）。
- Phase 2.5 由主控派 subagent 执行，验算员**禁止读取**推导文件，只拿结果与冻结数字，避免同源错误。
- Phase 3 编译门禁用 `check_latex_log.py` 判定 `!` 错误行；图表与文风分别用 `check_figures.py`、`check_ai_taste.py`。
- Phase 4 用 `scripts/review_loop/` 的确定性引擎与 9 条阻断项；评分与阈值来自 `values/thresholds.json`（3 席、awardScore 85、floor 70、席间分差 20 触发复核）。

## 4. 阈值与脚本的单一来源

```
values/thresholds.json
   ├─► 同步进 ~/.dsh/skills/ultramath/values/
   ├─► presets 的 Phase 判定文案
   └─► scripts/review_loop/*（gates/adjudicate）
```

论文/图表/数字门禁的实际判定由 `scripts/` 下的 Python 脚本执行，不依赖模型"自我感觉"。`validate-package.mjs` 会检查 presets 与 README 引用的每个 `check_*.py` 真实存在，防止文档漂移。

## 5. 边界

- 不改 DSH 核心源码；只通过 bundle patch 行与 skill 用户根接入。
- 插件 node 半侧无浏览器 UI、不联网；LLM 调用由 DSH 宿主负责。
- 图标/描述/详情是**包元数据**：`locale/*.json` 由 app-boot 读取，`meta.detail` 由详情页模块读取；`dsh.plugin.json` 仅供 hub 目录收录，不参与运行时显示。

## 6. 关键文件

| 文件 | 职责 |
| --- | --- |
| `lib/index.js` | 插件入口；Config；技能同步（staging/audit/lock/swap）；可选提示。 |
| `lib/index.d.ts` | 类型声明。 |
| `presets/<id>/preset.yml` | 预设 id / 展示名 / 描述 / 排序。 |
| `presets/<id>/agent.cordis.yml` | 角色指令与插件组合。 |
| `presets/_common/agent.cordis.yml` | 5 个预设共享的插件行。 |
| `scripts/build-cordis-patch.mjs` | 生成 `cordis.patch.yml`。 |
| `scripts/check-host-contract.mjs` | 用宿主插件树校验声明行。 |
| `scripts/validate-package.mjs` | 包结构、技能覆盖、脚本引用、pack 门槛。 |
| `scripts/test-lib.mjs` | JS 单测（node:test，可直跑）。 |
| `values/thresholds.json` | 所有门禁阈值。 |
| `locale/en.json`、`locale/zh.json` | Plugin Manager 标题/描述/详情路径。 |
| `icon.svg` | Plugin Manager 图标。 |
