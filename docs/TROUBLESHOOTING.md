# 故障排查

按"现象 → 先查什么 → 修复 → 验证"组织。命令默认在 Windows PowerShell（`pwsh`）下执行；Linux/macOS 把 `Select-String` 换成 `grep`、路径换成 `~/.dsh/...`。

## 1. 预设选择器里看不到 UltraMath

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
- 包内缺审计必需文件：`SKILL.md`、`模型库/`、`templates/论文/论文.tex`、`scripts/check_latex_log.py`、`values/thresholds.json`。缺任一，`auditSkillTree` 拒绝落位，目标保持原状。
- 手工改过 `~/.dsh/skills/ultramath` 并制造了锁/备份残留：删掉 `.ultramath-staging-*`、`.ultramath-previous`、`.ultramath.lock` 后重启（插件也会回收陈旧锁）。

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

**机制**：`~/.dsh/skills/.ultramath.lock` 串行化同步；持锁进程崩溃后锁会变陈旧，下次启动自动回收；活跃进程持锁时等待方超时失败且不改目标。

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

若仍加载旧版，检查 profile 的 `node_modules/dsh-ultramath` 是否是指向旧内部工作区的 Junction，必要时重装。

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

**现象**：选择 UltraMath 后创建会话失败，或回退到标准模式。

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
