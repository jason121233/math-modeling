# 故障排查

按"现象 → 先查什么 → 修复 → 验证"组织。命令默认在 Windows PowerShell（`pwsh`）下执行；Linux/macOS 把 `Select-String` 换成 `grep`、路径换成 `~/.dsh/...`。

## 1. 预设选择器里看不到数学建模

**现象**：安装成功，新建会话只看到标准预设。

**先查**

```powershell
dsh --profile web --dump-config | Select-String ultramath
```

- 一行都没有：插件没装进当前 profile，或装完没重启。
- 只有 `id: ultramath`、没有 5 行 `id: preset-ultramath*`：`cordis.patch.yml` 不是最新生成物。在仓库跑 `node scripts/build-cordis-patch.mjs` 后重装。
- 6 行都在但会话里仍没有：大概率是声明行 schema 非法，整组预设注册失败（全有或全无）。

**用宿主契约校验定位**

```powershell
node scripts/check-host-contract.mjs --host C:\path\to\dsh\node_modules
```

它会报出哪一行的哪个字段不被宿主 `Config` 接受。常见历史错误：`persona` 用 `text:` 而非 `prefix:`、`tool-subagent` 用 `backgroundMode:`、`tool-fs-search` 缺 `sampleOverCapGlobResults`。

**修复**：改 `presets/` → `node scripts/build-cordis-patch.mjs` → 重新安装/重启 → **新建会话**（旧会话不会重新加载预设）。

## 2. 技能不可见 / `SKILL.md` 不存在

**现象**：预设能选，但 `~/.dsh/skills/ultramath/` 不存在或内容不全。

**先查 DSH 日志**，找这一行：

```
dsh-ultramath: skill synced into <skills>: ultramath
```

没有这行、或出现 warn，说明同步失败。

```powershell
Test-Path "$env:USERPROFILE\.dsh\skills\ultramath\SKILL.md"
Get-ChildItem "$env:USERPROFILE\.dsh\skills\ultramath"
```

**常见原因**

- 目标目录不可写（沙箱只读 / ACL）：见第 5 条。
- 包内缺审计必需文件：`auditSkillTree` 按 `lib/index.js` 的 `REQUIRED_SKILL_FILES` 清单逐项检查——`SKILL.md`、非空的 `模型库/`、`templates/论文/论文.tex`、`values/thresholds.json`、三个 `scripts/check_*.py`、`scripts/review_loop/` 的 12 个模块与 `findings_schema.json`。缺任一，拒绝落位，目标保持原状；DSH 日志里的 `staged skill tree rejected: … is missing from the staged skill tree` 会点名缺的是哪个文件（多为 npm 包 `files` 漏项或发包不完整，见第 14 条）。
- 上次异常退出留下锁/备份：0.7.1 启动时会先取锁并恢复 `.ultramath-previous`，再校验新包；不要急着删除备份。只有确认所有 DSH 进程都已退出、且 `.ultramath.lock` 已陈旧时才手工清理锁；暂存目录可删。

**注意**：这个目录是运行时写的，不要手改；要改内容请改包内源文件再重启。

## 3. `xelatex` 找不到，论文无法编译

**现象**：Phase 3 一直停在编译，日志报 `xelatex: command not found` / `不是内部或外部命令`。

```powershell
xelatex --version
where.exe xelatex
```

**修复**：安装 TeX Live 或 MiKTeX，确保 `xelatex` 在 PATH；重开终端与 DSH（PATH 变更不会传染给已运行进程）。

**降级行为**：插件不会伪造 PDF，也不会把编译门禁标记为通过；流程会停下并报告。没有 TeX 时只能交付 `.tex` 源文件与结果，不能交付 PDF。

## 4. 中文乱码 / cp936 报错

**现象**：Python 脚本抛 `UnicodeDecodeError: 'gbk' codec...`，或 CSV 在 Excel 里乱码。

**原因**：Windows 默认 ANSI 代码页是 cp936，Python 的 `open()` 默认编码可能不是 UTF-8。

**修复**

```powershell
$env:PYTHONUTF8=1
chcp 65001
```

- CSV 统一 `utf-8-sig` 写出（带 BOM，Excel 直接打开不乱码）。
- `.tex` 用 UTF-8 **无 BOM**；`cumcmthesis` 已按 UTF-8 配置。
- 文件路径尽量不含特殊符号；中文路径的拷贝由插件逐文件实现，但外部工具未必兼容。

## 5. 权限 / 沙箱只读，同步或写产物失败

**现象**：日志出现 `EACCES`/`EPERM`；`~/.dsh/skills` 写入失败；`求解/` 写不进去。

**排查**

```powershell
Test-Path "$env:USERPROFILE\.dsh\skills"
"probe" | Set-Content "$env:USERPROFILE\.dsh\skills\.write-test"
Remove-Item "$env:USERPROFILE\.dsh\skills\.write-test"
```

**修复**：把 DSH 会话工作区设为可写；不要用管理员权限硬跑。若 `~/.dsh` 本身只读，用 `skillRoot` 指到可写目录（Config 键 `skillRoot`），重启后确认新目录出现 `ultramath/SKILL.md`。

同步失败是"安全失败"：暂存目录会被清理，旧目标不被破坏。

## 6. 多 profile 并发 / 锁超时

**现象**：两个 profile 同时启动，其中一个日志报锁等待超时；或留下 `.ultramath.lock`。

**机制**：`~/.dsh/skills/.ultramath.lock` 串行化同步；持锁进程崩溃后锁会变陈旧（mtime 超过 60 秒），下次启动自动回收。回收用 **rename 认领**——把锁文件原子改名成唯一名字再删，只有一个进程能成功，其余回到创建循环重新竞争；不会出现"两个进程同时判定陈旧、互相删掉对方的新锁"。活跃进程持锁时等待方超时失败且不改目标。

**修复**：

- 给每个 profile 配独立 `skillRoot`，彻底避免共享目录竞争。
- 确认没有另一个 DSH 正在长时间同步；必要时结束残留进程后重启。
- 不要手工删除活跃锁；只删确认无进程持有的 `.ultramath.lock`。

## 7. 版本漂移：旧 `.agent-presets/` 与 0.7.0 不匹配

**现象**：升级到 0.7.0 后，`~/.dsh/.agent-presets/` 还有旧目录；预设表现像旧版。

**原因**：0.6.x 会把预设复制到 `~/.dsh/.agent-presets/`；0.7.0 起插件不再写该目录，改为由 `cordis.patch.yml` 声明行注册，新版 DSH 也不再读取该目录。

**修复**：删除 `~/.dsh/.agent-presets/` 下 `ultramath*` 残留（可选，纯清理），重启 DSH。确认实际版本：

```powershell
dsh --profile web --dump-config | Select-String "dsh-ultramath|preset-ultramath"
```

若仍加载旧版，检查 profile 的 `node_modules/dsh-ultramath` 是否指向旧安装目录的 Junction（Windows）或软链接，必要时卸载后重装。

## 8. 装完不生效，必须重启吗

**是。** 插件与预设声明在 DSH 启动时装载；热装只影响之后创建的 agent，已在运行的会话仍用旧配置。安装/升级后：重启 DSH → 新建会话 → 选预设。只新建会话不重启，可能仍看不到新预设。

## 9. `cordis.patch.yml` 与 `presets/` 不一致（CI 报 drift）

**现象**：`node scripts/build-cordis-patch.mjs --check` 退出码 1，打印第一处差异。

**原因**：改了 `presets/` 忘了重新生成，或手改了生成物。

**修复**

```powershell
node scripts/build-cordis-patch.mjs
node scripts/validate-package.mjs
node scripts/check-host-contract.mjs --host C:\path\to\dsh\node_modules
```

`cordis.patch.yml` 是生成物，不要手改；提交时把生成结果一起入库。

## 10. Plugin Manager 里没有图标/描述，或详情页空白

**现象**：插件列表显示裸包名、默认图标，或详情页报错。

**原因与修复**

- 标题/描述来自 `locale/en.json`（必需）与同目录语言文件；缺 `locale/en.json` 时不会扫描其它语言。确认 `locale/zh.json` 与 `en.json` 同目录且 JSON 合法。
- 中文界面只读语言 id `zh`；`zh-CN.json` 不会被内置中文读取（会被当作另一个语言键）。中文放 `zh.json`。
- 图标来自 `package.json` 的 `"icon": "./icon.svg"`（不是 `dsh.plugin.json`）；文件必须留在包内、≤256 KiB、SVG/PNG/JPEG/WebP。
- 详情页来自 `meta.detail`（如 `docs/DETAIL.zh.md`），路径相对包根、`/` 分隔、必须是包内 `.md`；文件缺失会让详情区显示失败，而不是回退 README。
- `meta.detail` 文档只允许**一行图片**（`![alt](preview.svg)`）；写成多行正文或标题会被宿主判为格式不符，详情区空白。功能与用法放 `meta.description`。
- 详情图片要求：640×300、矢量、无 `text`/`foreignObject`/脚本/样式表/外链、明暗主题可读；`preview.svg` 改名或移动后两个语言文件都要同步。
- npm 安装时若 `files` 未包含 `locale/**`、`docs/**`、`icon.svg`，运行时会找不到；用 `node scripts/validate-package.mjs --pack` 检查打包内容。

## 11. 预设能选，但创建会话时报插件 schema 错误

**现象**：选择数学建模后创建会话失败，或回退到标准模式。

**原因**：宿主升级后某个子插件的 `Config` 新增必填字段（历史案例：`@deepseek-ai/dsh-tool-fs-search` 的 `sampleOverCapGlobResults` 由可选变必填），5 个预设共用该行，全部失败。

**修复**：跑 `check-host-contract.mjs` 找到不合法字段；在 `presets/_common/agent.cordis.yml` 或对应预设补齐；重新生成 patch；重装并重启。不要只改 `cordis.patch.yml`。

## 12. 单测/校验在受限沙箱里报 `spawn EPERM`

**现象**：`node --test scripts/test-lib.mjs` 报 `Error: spawn EPERM`。

**原因**：`node --test` 会为每个测试文件 spawn 子进程，受限沙箱禁止管道/进程创建。

**修复**：直接跑测试文件（同进程）：

```powershell
node scripts/test-lib.mjs
```

CI 也用同一命令直跑，保证本地与 CI 行为一致。

## 13. `verify_all.py` / `gates.py paper` 退出码 3（有检查项未能验证）

**现象**：退出码既不是 0 也不是 1，JSON 里 `unverified` 非空，对应检查项 `status` 是 `SKIP`。

**原因**（产物在，但没能真正验证）：

- `figures` SKIP：缺 Pillow / numpy。
- `ai_taste` SKIP：正文过短——中文 <200 字且英文 <200 词，没有足够文本做统计（不是"非中文论文"，0.7.5 起英文论文正常参与判定）。
- 无 `xelatex` 时 `compile` 记 `N/A` 且属于默认允许缺失，**不会**触发 3——它是"合法降级"，不是"未能验证"。

**修复**

- 缺依赖：装上 `Pillow` / `numpy` 后重跑（仓库根 `requirements.txt` 列的就是这两个，外加 `calibrate.py` 用的 `PyMuPDF`）：

```powershell
python -m pip install Pillow numpy
```

- 英文竞赛论文（如 APMCM）：**先确认正文是否 ≥200 词**——0.7.5 起英文正文正常参与判定，分数不够就改文风，不要直接降级；只有正文确实过短时才 `--soft ai_taste` 并在交付摘要注明"AI 味规则无法评估"。
- 英文论文夹了较多中文（图注/附录），自动判成了中文规则、英文套话一条没查？用 `--language en` 强制英文规则重跑（中文论文夹英文变量名同理用 `--language zh`）；0.7.5 起自动模式按主导语言判定（中文需 ≥200 字且按 1 字≈3 词折算仍占优）。
- 中文正文过短：补正文，**不要**用 `--soft` 掩盖。

**验证**：退出码 0，且 `checks[*]` 里没有阻断项是 `SKIP`。`--soft <检查项>` 会把该项的 FAIL 与 SKIP 都降为不阻断——这是显式降级，只能用在确实不适用的规则上，不能拿来"凑绿"。

## 14. 技能落位被拒：`staged skill tree rejected: … is missing from the staged skill tree`

**现象**：DSH 日志出现 `dsh-ultramath: skill ultramath sync failed: staged skill tree rejected: <文件> is missing from the staged skill tree`；`~/.dsh/skills/ultramath/` 保持旧版本（或首次安装时不存在）。

**原因**：安装进来的 npm 包缺文件。启动时 `auditSkillTree` 按 `lib/index.js` 的 `REQUIRED_SKILL_FILES` 逐项检查——`SKILL.md`、非空的 `模型库/`、`templates/论文/论文.tex`、`values/thresholds.json`、三个 `scripts/check_*.py`、`scripts/review_loop/` 的 12 个模块与 `findings_schema.json`；缺任何一项都拒绝落位（宁可保持旧版，也不装半成品，否则模型会到 Phase 3/4 才撞上 `ModuleNotFoundError`）。

**修复**：这是**发版侧**问题，用户侧重装最新版即可。维护者在仓库跑：

```powershell
node scripts/validate-package.mjs --pack     # 按同一份清单核对 npm 打包内容
python -m unittest scripts.tests.test_skill_tree_contract   # 清单 ↔ 真实 import 图 ↔ $SKILL_ROOT 引用
```

## 15. `blind_review.py` 退出码 1/2，评分卡被判非法

**现象**：`verdict: "invalid"`（或 `fail`），`issues` 逐条列出问题；退出码 1。退出码 2 多半是文件读不出来（不是 JSON、路径不对）。

**常见 `issues` → 修法**

| issues 原文（节选） | 原因 | 修法 |
| --- | --- | --- |
| `席 a: 权重和 0.95 ≠ 1.00` | 权重没抄全 | 照 `$SKILL_ROOT/templates/审稿/评分卡.md` 逐项抄，权重和 = 1.00 |
| `席 b: 缺少席位维度 …` / `含不属于该席的维度 …` | 每席恰好 5 维且维度集各不相同（A/B/C 不同） | 按模板里该席的 5 个 `id` 写，不增不删、不串席 |
| `席 c: … 缺 evidence（盲评必须引原文）` | 某维 `evidence` 少于 20 字符，或没有节号/表号/图号/数字 | 每维都引论文原文片段 |
| `维度 X 重复` / `不在九维之内` | 键名拼错或混用 `criteria`/`dimensions` | 用 `dimensions` + `id`（`criteria`/`name` 是兼容别名，不要两种混用） |
| `存在阻断项（一票否决，不能用加权分抵消）` | `blockers` 非空 | `blockers: ["无"]` **也是非空**——没有阻断项就写 `[]`；改进建议写进 `evidence`/评语，不要塞进 `blockers` |
| `weighted_total` 与机器计算值不一致 | 手算的加权总分与权重、分数对不上 | 直接省略 `weighted_total`，由机器计算 |
| `文件声明的是 seat=b，与文件名不符` | `seat` 字段与文件名 `seat-*.json` 矛盾 | 改 `seat` 或改文件名 |

**席位不足**：`verdict: "incomplete"`、退出码 3——`审稿/` 下没有凑齐 3 份评分卡。只有单智能体时显式 `--seats 1` 做降级评审（`degraded: true`，仍退出码 3），并在交付摘要声明"三席降级为自评、未执行盲评"；不得伪造三份分数。

## 16. 评审发现的证据命令被拒（`rejected` / `UNAVAILABLE`）

**现象**：`engine.py round` 或 `adjudicate.py` 的输出里，finding 的证据结果是 `UNAVAILABLE`，原因形如：

- `脚本 state.py 不在证据白名单内（它要么会写文件/联网，要么成功时恒为退出码 0、证明不了任何断言）`
- `git 子命令不在只读白名单: status（允许: cat-file、describe、diff、grep、ls-files、rev-parse、show-ref）`
- `git diff 不带 --exit-code/--quiet 时退出码恒为 0，证明不了任何断言`
- `证据命令必须只读，拒绝写文件类参数: --report` / `命令含 shell 运算符，禁止执行: |`

**原因**：证据执行器是**显式白名单、默认拒绝**——只跑随包的只读检查器（`check_latex_log` / `check_figures` / `check_ai_taste`、`verify_all` / `blind_review` / `gates`）与带判定选项的 git 只读子命令。`git status`、`git log`、`python -c …`、自定义脚本、管道、写文件类开关一律不行：它们的退出码不随断言真假变化，"跑通了"证明不了问题存在。

**修复**：把 `evidence` 改写成白名单形式，并写对 `evidence_expect_exit`（退出码等于它 = 证实；下表每行写的是"要证实什么"）：

| 要证实的断言 | `evidence` | `evidence_expect_exit` |
| --- | --- | --- |
| 论文仍有编译错误 / 占位残留等（`verify_all` 有问题时退出 1） | `python scripts/review_loop/verify_all.py 2026A --root .` | `1` |
| 日志里有 `!` 错误行 | `python scripts/check_latex_log.py 论文/论文.log --json` | `1` |
| 某文件相对暂存区有未提交改动 | `git diff --exit-code -- 求解/问题1/问题1_求解.py` | `1`（无差异时退出 0） |
| 某文件在版本库里 | `git ls-files --error-unmatch 论文/附录.tex` | 省略（默认 0；不存在时退出 1） |
| 某段文字仍在仓库里 | `git grep -n "full electrification" -- 论文` | 省略（找到=0，没找到=1） |

先用 `--check` 预检，不执行、只看白名单是否放行：

```powershell
python scripts/review_loop/evidence.py --check "git diff --exit-code -- 求解/问题1/问题1_求解.py"
```

退出码等于 `evidence_expect_exit` = **证实**；等于相反值 = **证伪**（降为 NOTE）；被拒 / 超时 / 退出码 2 或 3 = **不可用**——不降档、保留原级别并计入阻断数，转人工处理。

**`0.7.4` 的行为变化**：`0.7.3` 放行"包内任意 `.py`"与 `git status` / `git log`，这两类命令成功时恒为退出码 0，等于"什么都没查也能证实断言"。`0.7.4` 起改为显式白名单——`state.py`、`freeze_stamp.py`、`adjudicate.py` 等恒退出 0 的脚本，以及不带判定选项的 git 子命令一律被拒；旧 findings 里的这类写法需要改写。

## 17. `engine.py finalize` 报"账本尚未收敛，拒绝登记终审报告"

**现象**：`{"error": "账本尚未收敛，拒绝登记终审报告", "open_blocking": N}`，退出码 1。

**原因**：满足任一条即未收敛——本轮有新 finding；有非法 finding 或坏 JSON（`errors`）；**阻断数不为 0**：本轮证实的 BLOCK/MAJOR + 历史未修（账本 `fix_status=OPEN`）的 BLOCK/MAJOR + 证据不可用（`UNAVAILABLE`）的待复验项。阻断数跨轮结转，不会因为"下一轮没人再提"而归零。

**修复**

```powershell
python scripts/review_loop/state.py --show 2026A\审稿结果\review-loop-state.json   # 看哪些还 OPEN
python scripts/review_loop/engine.py reverify 2026A                               # 修复后复验仍 OPEN 的阻断项
python scripts/review_loop/engine.py finalize 2026A --report 审稿结果/终审报告.md
```

`--force` 只在人工确认后使用：它会登记终审报告，但账本如实保留"未收敛"，不是把问题抹掉。

## 18. `python scripts/freeze_stamp.py` 找不到文件（脚本路径已迁移）

**现象**：`can't open file 'scripts/freeze_stamp.py'`；或指南/旧笔记里的 `scripts/verify_all.py`、`scripts/adjudicate.py`、`scripts/engine.py`、`scripts/gates.py` 同样找不到。

**原因**：评审闭环脚本统一放在 `scripts/review_loop/`，`freeze_stamp.py` 自 `0.7.4` 起也迁到这里；`scripts/` 顶层只剩三个只读检查器 `check_*.py`。

**修复**：

```powershell
python scripts/review_loop/freeze_stamp.py 求解/问题2/结果/表18_信函数字核对.csv
python scripts/review_loop/verify_all.py 2026A --root .
```

技能树里同理：`$SKILL_ROOT/scripts/review_loop/freeze_stamp.py`。

## 19. 产物明明在，`verify_all.py` 却多项全报"缺产物"

**现象**：`verify_all.py 2026A --root .`（或任一 `gates.py` 子命令）里 `format` / `placeholder` / `ai_taste` / `numbers` / `consistency` 全是 `N/A`、`missing` 非空，退出码 1；但 `求解/` 与 `论文/` 明明存在。

**原因**：工作区解析规则是"带 `求解/` 或 `论文/` 标记的目录优先"——先看 `<root>/<题号>/`，再看 `<root>` 本身，两处都没有标记时才退回 `<root>/<题号>/`。`PROJECT_ROOT/2026A/` 里只放了赛题 PDF、产物写在 `PROJECT_ROOT/求解/` 的布局，`0.7.3` 及以前会钻进 `2026A/` 把全部检查项判缺失；`0.7.4` 已修正。若仍出现，说明产物既不在 `<root>/<题号>/求解/` 也不在 `<root>/求解/`。

**修复**：把 `--root` 指到真正的项目根（`--root .` 时当前目录就是 `PROJECT_ROOT`），或把产物移到 `<root>/<题号>/求解/`、`<root>/<题号>/论文/`。工作区确实不存在时会直接报 `工作区不存在: …`（退出码 2），而不是一串 `missing`。

## 20. 明明调了阈值，判定却像没生效（输出带 `threshold_warnings`）

**现象**：stderr 出现 `[WARN] 阈值文件用不上，改用后续候选或内置默认: <路径>（读取或解析失败: …）`，JSON 输出多出 `threshold_warnings` 字段，`thresholds` 指向别的文件或 `内置默认`。

**例**：把 `blindReview.awardScore` 改成 90，文件里多了一个逗号——三席 88 分的论文仍按随包默认的 85 判成 `award`。

**原因**：阈值按 `--thresholds` 指定的文件 → `$ULTRAMATH_THRESHOLDS` → 随包 `values/thresholds.json` → 内置默认 的顺序取**第一个能解析的**。文件存在但读不出来、JSON 语法错、顶层不是对象，或显式指定的路径不存在时，它被跳过，改用后面的候选。约定位置没有文件属正常；显式指定的坏了则是配置错误。

**修复**

```powershell
python -c "import json,sys; json.load(open(sys.argv[1], encoding='utf-8-sig')); print('OK')" values\thresholds.json
```

- 修好 JSON（常见：多一个逗号、单引号、注释）后**重跑**，以重跑结果为准；
- `--thresholds` / `$ULTRAMATH_THRESHOLDS` 的路径写错 → 改对；
- 仍不确定生效的是哪份：看 JSON 里的 `thresholds` 字段（实际生效的文件路径）。

**验证**：`threshold_warnings` 不再出现，`thresholds` 指向你期望的文件。**不要**因为"反正判过了"就忽略这个警告——`verdict` 是按别的阈值算出来的。

## 21. 同一份干净论文换台机器就 FAIL：`letter_claims.csv 冻结键不存在: <陌生键>`

**现象**：`consistency` 报 `跨位置一致性 1 处冲突: letter_claims.csv 冻结键不存在: co2_saved_t`，但论文里根本没有这个键，`求解/` 下也没有 `letter_claims.csv`；换一台机器/换个目录又 PASS。

**例**：论文放在 `%TEMP%\ultramath-test-xxxx\`（或某个放了多个项目的共享文件夹），而 `%TEMP%\` 里还留着上一次测试的 `apmcm_claim_test\求解\问题1\结果\letter_claims.csv`。

**原因**：0.7.3 的 `consistency` 在找不到 `<工作区>/求解/` 时，会把搜索范围退回 `paper_dir.parent` 并**递归整棵树**。论文目录一旦放在共享位置，"父目录"就可能是整个 `%TEMP%`，别人的映射表被当成本项目产物。0.7.4 已改为只认 `<工作区>/求解/`；没有 `求解/` 时只看论文目录本身（`scripts/review_loop/consistency.py` 的 `_check_claims`）。

**修复**

- 升级到 0.7.4+，`git grep -n "def _check_claims" scripts/review_loop/consistency.py` 应看到两个参数 `(workspace, paper_dir)`；
- 论文按约定放在 `<工作区>/论文/`、产物放 `<工作区>/求解/`，判据只在该范围内找映射表；
- 仍要核对"目录外的映射表"：把它移进 `求解/`，不要靠放宽搜索范围。

**验证**：同一份论文在任意目录都得到一致的 `PASS/FAIL`，detail 不再出现与本文无关的键。

## 22. `--self-test` 合规样例只有 93.0、门禁 13/20（不是 100.0）

**现象**：`python scripts/bench_apmcm.py --self-test` 通过（退出码 0），但合规样例总分 93.0、缺陷样例 22.7，"门禁脚本串联"只有 13.0/20，旁边有 `[SKIP] 缺 Pillow/numpy → 图表项（1+6 分）未验证`。

**原因**：门禁维度里有 7 分要真的渲染图片（`check_figures` 6 分 + `verify_all` 的 figures 1 分）。机器上没装 Pillow/numpy 时这两项只能记 SKIP=0，上限就是 13/20；自检按"本机上限"断言，并把未验证项列出来。**这不是**门禁误扣合规样例。注意 `compile`（2 分）不在此列：它读的是仓库里已有的 `论文.log`，不需要本机装 TeX。

**修复**

```powershell
python -c "import PIL, numpy; print(PIL.__version__, numpy.__version__)"
pip install pillow numpy
python scripts\bench_apmcm.py --self-test
```

**验证**：装齐依赖后应回到 `100.0 vs 25.9（分差 74.1）`，`[SKIP]` 行消失。**不要**为了"让自检变绿"去改 `DIMENSION_MAX` 或删断言——跳过不等于通过，13/20 会在输出里如实显示。
