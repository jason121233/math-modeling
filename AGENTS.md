# 数学建模 · 开发约定

本仓库是「数学建模」DSH 插件的源码（包名 `dsh-ultramath`，技能 id `ultramath`）。模型库、角色预设、LaTeX 模板、门禁脚本与阈值都在本仓库维护，安装后自包含运行，不依赖任何外部仓库。

## 目录

- `SKILL.md`：会话入口，负责路由、目录契约与门禁说明。
- `模型库/`：43 篇方法笔记（M01–M43），按 `SKILL.md` 的索引按需读取。
- `presets/`：5 个角色预设；改完必须重新生成 `cordis.patch.yml`。
- `templates/论文/`：CUMCM 多文件模板、英文模板与合并脚本。
- `scripts/`：门禁、审稿与基准脚本；`scripts/tests/` 是 Python 回归。
- `values/thresholds.json`：阈值与来源分级。
- `lib/index.js`：DSH 插件运行时，只负责把技能树同步到 `~/.dsh/skills/ultramath/`。

## 构建

改 `presets/` 后重新生成声明行，并把生成物一起提交：

```bash
node scripts/build-cordis-patch.mjs          # 生成/更新 cordis.patch.yml
node scripts/build-cordis-patch.mjs --check  # 校验入库文件与 presets 一致
```

`cordis.patch.yml` 是生成物，不要手改；文件头会注明。

## 校验

```bash
node scripts/validate-package.mjs             # 包结构 / presets / 技能 / 脚本引用
node scripts/validate-package.mjs --pack      # npm pack 内容与数量门槛
node scripts/test-lib.mjs                     # JS 单测
python -m unittest discover -s scripts/tests -v   # Python 单测 + 基准自检
python scripts/bench_apmcm.py --self-test     # 只用 fixtures，不需要真实赛题
```

发布前还应跑宿主契约校验：

```bash
node scripts/check-host-contract.mjs --host <DSH profile 的 node_modules>
```

它会用宿主真实插件树校验 `cordis.patch.yml` 的每一行；任一行 schema 非法都会导致整组预设注册失败。

## 版本

以下位置的版本号必须一致：

- `package.json`
- `dsh.plugin.json`
- `package-lock.json` 根版本
- `values/thresholds.json`
- 5 个 `presets/*/preset.yml`
- `scripts/bench_apmcm.py` 的 `VERSION`

`validate-package.mjs` 会检查这些载体；改版本时一起改，并在 `CHANGELOG.md` 写明行为变化。

## 预设与技能装载

- `package.json` 的 `main` + `dsh.bundle.patch` 指向 `cordis.patch.yml`。
- 插件本体是 `id: ultramath`，5 个预设是 `id: preset-ultramath*`，均以 `@deepseek-ai/dsh-agent-preset` 声明。
- 预设不复制到 `~/.dsh/.agent-presets/`；DSH 直接读声明行注册。
- 技能只同步到 `~/.dsh/skills/ultramath/`：`SKILL.md`、`模型库/`、`templates/`、`values/`、`scripts/check_*.py`、`scripts/review_loop/`。同步走 staging → 校验 → 加锁 → 原子替换，失败时保持原目录不变。

## 显示元数据

- `locale/en.json` 必须存在且可解析；中文放 `locale/zh.json`，不要用 `zh-CN.json`。
- 每个 locale 文件结构：`{"meta":{"title":"…","description":"…","detail":"docs/DETAIL*.md"}}`。
- `meta.detail` 指向的文档只放一行图片 `![alt](preview.svg)`；功能、用法与限制写进 `meta.description`。
- `icon.svg` 矢量、自包含、≤256 KiB，不引用外部字体。

## 跨平台

- 文件拷贝/删除用逐文件实现，不要用 `cpSync(recursive)` / `rmSync(recursive)` 处理含中文路径的目录。
- shell 脚本按平台拆分：Windows 用 pwsh，Linux/macOS 用 bash。
- 中文文件名与注释保持 UTF-8。

## 许可

PolyForm Noncommercial License 1.0.0：仅限非商业使用，商用需作者书面授权。详见 `LICENSE`。
