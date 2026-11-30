# 数学建模 · dsh-ultramath

**面向数学建模竞赛（APMCM / CUMCM / MCM）的 DSH 插件。** 五个角色预设分工协作，43 篇模型库按需加载，LaTeX 模板直接可用，三个阶段门禁用命令行判定——把「读题 → 建模 → 编码 → 验算 → 论文 → 审稿」变成一条可检查、可复现的流水线。

[快速开始](#快速开始) · [工作流](#工作流) · [English](#english)

> 这不是"一键生成获奖论文"的按钮。它不生成赛题数据、不替你选题，也不保证名次；它负责让分工、产物和数字都有据可查。

## 它解决什么问题

- **角色漂移**：一个人从建模写到论文，前后口径容易变。这里把工作拆成主控 / 数学家 / 工程师 / 作家 / 审稿人五个预设，各管一段。
- **数字对不上**：论文里的数字必须能回溯到代码输出，对不上就阻断。
- **"感觉还行"的审稿**：三席盲评 + 脚本判分，而不是让同一个模型自夸。
- **排版返工**：提供 CUMCM 多文件 LaTeX 模板与编译门禁。

## 功能

| 模块 | 内容 |
| --- | --- |
| 5 个预设 | 主控、数学家、工程师、作家、审稿人；可各自开会话，也可由主控在会话内切换角色 |
| 43 篇模型库 | M01–M43：判型、模型选择、推导、编码、图表、写作、统计审计 |
| 论文模板 | cumcmthesis 多文件结构 + 英文模板 + 合并脚本 |
| 确定性门禁 | 11 项（2026C 为 12 项）：编译日志、代码运行、格式与交叉引用、占位残留、图表、AI 味、数字回溯、知识来源、引用、跨位置一致性等 |
| 评审闭环 | 三席盲评评分卡、分歧仲裁、评审记账；支持 `--soft` 显式降级 |
| 基准语料 | 17 道历史赛题 + 11 篇优秀论文节选，附评测器（用于验证流程，不判断模型对错） |

## 快速开始

**环境**：DSH ≥ 0.2.2（需支持 bundle patch 与 agent preset）、Node.js 22+；Python 3.10+；LaTeX（`xelatex`，用于 PDF）。Windows 请用 PowerShell / `pwsh`。

**安装**

```bash
git clone https://github.com/jason121233/dsh-ultramath.git
dsh plugin --profile web add ./dsh-ultramath
```

也可以让 DSH 直接从仓库安装：

```bash
dsh plugin --profile web add git+https://github.com/jason121233/dsh-ultramath.git
```

安装后重启 DSH，**新建会话**，在预设选择器里选「数学建模」或某个单角色。技能会自动同步到 `~/.dsh/skills/ultramath/`（只读，不要手改）。

**第一次使用**：新建会话 → 贴赛题（PDF / 文本均可）→ 主控先做 Phase 0 判型与拆问。

## 五个预设

| 预设 | 职责 | 主要产物 |
| --- | --- | --- |
| 数学建模 | 主控，跑完整 Phase 0–4 | 全流程调度与交接 |
| 数学建模 · 数学家 | 读题、框架、数学推导 | `求解/模型推导/` |
| 数学建模 · 工程师 | 建模代码、运行、图表 | `求解/问题X/结果/*.csv`、`图片/*.png`、`冻结数字.json` |
| 数学建模 · 作家 | 多文件 LaTeX 论文 + 编译 | `论文/论文.tex`、`论文.pdf` |
| 数学建模 · 审稿人 | 9 条阻断项 + 证据脚本 + 三席评分 | `审稿/` |

团队协作时每人开一个会话选自己的角色，用 `求解/进度.md` 交接；独立验算由主控派 subagent，避免"自己验自己"。

## 工作流

```
Phase 0 读题 → Phase 0.5 框架 →[门禁1]→ Phase 1 推导 → Phase 2 编码
→[门禁2]→ Phase 2.5 独立验算 →[<10%]→ Phase 3 论文 →[门禁3]→ Phase 4 审稿
                  ↑ 10–30% 证据仲裁        ↑ >30% 回退 Phase 2
                  └──────────── blocker ── 回退 Phase 1 ──────────┘
```

- **门禁 1（框架）**：核心思想、核心量（≤3）、逐问映射、命题树齐全。
- **门禁 2（编码）**：代码真实运行，CSV / 图片非空，依赖与运行说明到位。
- **门禁 3（论文）**：`xelatex` 连跑两遍、`!` 错误行为 0、图表 ≥80 分、AI 味 ≥80 分、数字可回溯。
- **Phase 2.5**：用不同方法复算关键数值，分歧率 <10% 通过；10–30% 需证据仲裁；>30% 回退重算。

## 目录结构

```
dsh-ultramath/
├─ SKILL.md              # 会话入口：路由、目录契约、门禁说明
├─ 模型库/               # 43 篇，按 SKILL.md 索引按需读取
├─ templates/            # 论文（中/英）、审稿评分卡
├─ scripts/              # 门禁与评审脚本（Python，标准库为主）
├─ presets/              # 5 个角色预设
├─ values/               # 阈值与来源分级
└─ lib/                  # DSH 插件运行时（技能同步）
```

项目工作区（与技能目录分开）：

```
PROJECT_ROOT/
├─ 求解/   # 进度、框架、推导、问题X/（代码、结果、图片、冻结数字）
├─ 论文/   # 论文.tex + 分章 + 论文.pdf
└─ 审稿/   # seat-a/b/c.json、审查清单、每轮评审记录
```

## 不依赖 DSH 也能用的部分

- `模型库/` 是纯 Markdown，可直接当建模手册读。
- `templates/论文/` 可单独复制到任何 LaTeX 项目。
- `scripts/` 里的门禁脚本接受 `--root`，可对任意论文目录运行（需要 Python 3.10+）。

## 已知限制

- 没有 LaTeX 就出不了 PDF；门禁会如实报错，不会伪造"已编译"。
- 不判断题目是否选对，也不保证获奖。
- 预设在中途不能切换；换角色请新建会话或让主控派 subagent。
- 图表中文字体需本机自备；脚本不随包分发字体。
- 模型库整理自公开教材、论文与优秀作品，来源尽量标注；发现遗漏欢迎提 issue。

## 参与贡献

Issue / PR 都欢迎：新增模型库条目、补充示例、修脚本、改文档。提交前请跑：

```bash
npm install --no-audit --no-fund
npm test
python -m unittest discover -s scripts/tests -v
```

## 许可

MIT License。见 [LICENSE](LICENSE)。

## English

**dsh-ultramath** is a plugin for DeepSeek Harness (DSH) that turns a mathematical-modeling contest (APMCM / CUMCM / MCM) into a gated pipeline. Five role presets (lead, mathematician, engineer, writer, reviewer), 43 method notes, LaTeX paper templates and deterministic checks cover problem analysis, derivation, coding, independent verification, paper writing and blind review. Install with `dsh plugin --profile web add <repo>`, restart DSH and pick a preset in a new session. Python 3.10+ and `xelatex` are required for the gate scripts and PDF output. MIT licensed.
