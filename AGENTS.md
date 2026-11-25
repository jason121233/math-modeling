# dsh-ultramath 插件开发约定

> 本文件是 dsh-ultramath 插件包自身的开发约定。领域资产（模型库 / 角色指令 / 论文模板 / 阈值）由作者的 UltraMath 私密工作区维护，本仓库是对外发布镜像。插件包本身完全自包含，用户安装使用无需访问任何外部仓库。

## 单一权威源（Single Source of Truth）

- 领域资产的唯一权威源是作者的 UltraMath 私密工作区（不对外公开）。本仓库内的 `skills/模型库/`、`presets/*/{preset.yml,agent.cordis.yml}`、`templates/论文/`、`values/thresholds.json` 都是发布镜像。
- 修改领域资产：先改内部工作区权威源，再同步进本仓库。禁止在本仓库直接改模型库正文、角色指令或阈值（会破坏单一权威源）。
- 对外发布时，包内所有领域资产必须字节级一致、自包含可运行：模型库（篇数以 `skills/模型库/` 为准）、5 个预设、论文模板、审稿脚本与阈值全部随包分发。
- 论文模板（`templates/论文/` 的 `.tex/.cls` 与 `merge_tex.py`，不含 fonts）与确定性审稿脚本（`scripts/check_*.py`、`scripts/review_loop/*`）随包分发。fonts 与 `figure_style.py` 不进包，由内部工作区维护；运行时字体走降级链。

### 运行期装载路径（关键）

本机运行中的 DSH 经 `~/.dsh/profiles/<profile>/node_modules/dsh-ultramath` 的 Junction 装载**内部工作区**，而不是这个公开仓库。因此运行期问题（预设看不到、技能不可见、声明行 schema 不合法）必须在**两处**同时修：

1. 内部工作区（Junction 目标，DSH 实际加载）；
2. 本公开仓库（发布镜像）。

**运行期只同步一个磁盘目标**：`~/.dsh/skills/ultramath/`。它由插件 `apply()` 在每次启动时写入，带暂存目录、校验、原子替换与锁；**不要手改**，下次启动会被覆盖。`~/.dsh/.agent-presets/` 自 0.7.0 起不再被读取，残留目录可直接删除。

只改本仓库不改内部工作区，重启后运行期仍是旧文件，修复会被冲掉（v0.6.3 的 `sampleOverCapGlobResults` 必填字段修复踩过此坑）。定位 Junction 目标可用 `dev_plugin_status`，或读 `<profile>/node_modules/dsh-ultramath` 的链接目标。

## 形态与合规

- 运行时装载：`package.json` 的 `main` + `dsh.bundle.patch` → `cordis.patch.yml` 的 `- insert:` 行。其中 `id: ultramath` 是插件本体（技能同步 + 可选提示注入），5 行 `id: preset-ultramath*` 以 `name: '@deepseek-ai/dsh-agent-preset'` 声明预设。
- `dsh.plugin.json` 只作 registry / hub 目录元数据（`contributes.skills=["ultramath"]`、描述、engines），**不参与运行时显示**。Plugin Manager 的标题/描述来自 `locale/en.json`、`locale/zh.json`，图标来自 `package.json` 的 `"icon": "./icon.svg"`。
- 预设不再复制到 `~/.dsh/.agent-presets/`。DSH 直接读取 `cordis.patch.yml` 的声明行并注册为会话预设；声明行任一子行 schema 非法会导致整组预设注册失败（会话里完全看不到），因此发版前必须跑宿主契约校验。
- 技能只同步到 `~/.dsh/skills/ultramath/`：`SKILL.md` + `模型库/` + `templates/` + `values/` + `scripts/check_*.py` + `scripts/review_loop/`。`~/.dsh/skills` 是 DSH skill-filesystem 的用户根；不要依赖 npm 包内 `skills/` 被自动扫描。
- 不改 DSH 核心源码。

## 构建与校验

改 `presets/` 后必须重新生成声明行，并把生成结果一起入库：

```powershell
node scripts/build-cordis-patch.mjs          # 生成/更新 cordis.patch.yml
node scripts/build-cordis-patch.mjs --check  # 入库一致性，CI 必跑
```

`cordis.patch.yml` 是生成物，**不要手改**；文件头会注明。手工改会在下一次 build 时被覆盖，`--check` 也会报 drift。

常用校验：

```powershell
node scripts/validate-package.mjs             # 包结构 / presets / 技能 / 脚本引用
node scripts/validate-package.mjs --pack      # npm pack 内容与数量门槛
node scripts/test-lib.mjs                     # JS 单测；不要用 node --test（沙箱 spawn EPERM）
node scripts/check-host-contract.mjs --host <宿主 node_modules>
python -m unittest discover -s scripts/tests -v   # Python 单测 + 基准自检（CI 必跑）
python scripts/bench_apmcm.py --self-test
node scripts/sync-standalone.mjs --check      # 公开仓 vs 内部副本字节一致
```

`check-host-contract.mjs` 用宿主真实插件树校验每一行：包可解析、`Config` schema 合法、预设字段齐全（id/name/description/order/plugins）。它能提前抓出 "persona 用了 text: 而非 prefix:" 这类会导致整组预设消失的错误。

技能树审计清单（`lib/index.js` 的 `REQUIRED_SKILL_FILES`）是启动时的硬门：包里缺任何一项，`auditSkillTree` 拒绝落位。因此：

- 新增 `scripts/review_loop/` 模块并让任何 CLI import 它时，必须同步登记到 `REQUIRED_SKILL_FILES`；`validate-package.mjs` 与 `--pack` 直接读这份清单校验仓库与打包内容。
- `python -m unittest scripts.tests.test_skill_tree_contract` 核对三件事：清单与真实 import 图一致、清单无孤儿项、`SKILL.md`/presets/模板/模型库里每个 `$SKILL_ROOT/<path>` 引用在同步后的技能树里真实存在（`benchmarks/`、`docs/`、`scripts/bench_apmcm.py` 等不进技能树，指南里不能以 `$SKILL_ROOT/` 引用它们）。
- `retire` 只接受纯目录名（拒绝 `../`、绝对路径与 `.` 开头的内部目录名）；陈旧锁用 rename 认领回收，不要改回直接 `unlink` 锁文件（两个进程同时回收会双双持锁）。

## 发布检查清单

1. `node scripts/build-cordis-patch.mjs` 后 `--check` 通过，`cordis.patch.yml` 无 drift。
2. `node scripts/validate-package.mjs` 通过。
3. `node scripts/test-lib.mjs` 全绿（数量以实际输出为准，不要写死到文档）。
4. `node scripts/check-host-contract.mjs --host …` 0 FAIL。
5. `node scripts/validate-package.mjs --pack` 通过（files / skills / presets 数量门槛）。
6. `node scripts/sync-standalone.mjs --check` 通过。
7. `dsh --profile web --dump-config | Select-String ultramath` 能看到 1 + 5 行。
8. 重启 DSH、新建会话，确认预设选择器出现 5 个预设、技能目录已同步。
9. `README.md` 含安装示例，`CHANGELOG.md` 有对应版本，`locale/*.json` 与 `docs/DETAIL*.md` 路径真实存在。
10. 版本号统一：`package.json`、`dsh.plugin.json`、`package-lock.json` 根版本、`values/thresholds.json` 与 5 个 `presets/*/preset.yml` 的 `version` 必须一致（由发布负责人统一改；`validate-package.mjs` 的「版本一致性 / 随包版本载体」会拦漂移）。
11. `CHANGELOG.md` 如实写明行为变化（尤其是会让旧命令失效的收紧，如证据命令白名单）。

## 显示元数据

- `locale/en.json` 必须存在且可解析；app-boot 只有解析到它才会扫描同目录其它语言文件。
- 文件名就是语言 id（`^[A-Za-z]{2,8}(-[A-Za-z0-9]{1,8})*$`）。DSH 内置中文的语言 id 是 `zh`，所以中文必须放 `locale/zh.json`；`zh-CN.json` 会被当成另一个语言键，内置中文界面不会读它。
- 每个文件结构固定为 `{"meta":{"title":"…","description":"…","detail":"docs/DETAIL*.md"}}`。app-boot 只读 `title`/`description`；`meta.detail` 由详情页模块读取，相对包根、`/` 分隔、必须是包内 `.md`。
- `meta.detail` 指向的文档**必须恰好一行图片**（`![alt](preview.svg)`）：图片 640×300、矢量自包含、无 `text`/`foreignObject`/脚本/样式表/外链，明暗主题都可读；功能、用法与限制写进 `meta.description`（200–600 字符），不要往详情文档里写标题或正文。
- `icon.svg`：矢量、自包含、≤256 KiB、不引用外部字体；`package.json` 的 `"icon"` 指向它。Plugin Manager 自己画底板，图标不要再画整块背景。

## 目录约定

- 中文文件名与注释保持（与内部工作区一致）。
- `lib/index.js` 为纯 ESM，运行期依赖仅 schemastery（Config schema）。Config 键：`enabled`（默认 true）、`announceToAgent`（默认 false）、`skillRoot`（默认空，走 `~/.dsh/skills`）。
- 技能同步必须走 staging → 校验 → 加锁 → 原子替换；校验失败时目标目录保持原状，不落半成品。
- Windows 兼容：文件拷贝/删除一律用逐文件实现（`copyTree`/`removeTree`/`unlinkFile`），禁止用 `cpSync(recursive)`/`rmSync(recursive)` 处理含中文路径的目录（GitHub Issue #1：部分 Windows 环境会硬崩溃进程）。shell 脚本按平台拆分，Windows 用 pwsh，不写 bash 语法。
- 新增技能文档仍以内部工作区模型库为回写目标；新增后要更新 `触发词索引.md`，否则 `validate-package.mjs` 的覆盖率检查会失败。
