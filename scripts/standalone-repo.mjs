// dsh-ultramath 独立成仓脚本（Windows 安全，零外部依赖）
//
// 用法：
//   node scripts/standalone-repo.mjs [--target <目录>] [--owner <github 用户名>] [--force]
//   兼容旧用法：node scripts/standalone-repo.mjs <目标目录> [owner]
//
// 功能：
//   1. 用 process.execPath 跑 scripts/validate-package.mjs（不依赖 PATH 里的 node）
//   2. 新建目标目录，按 package.json.files 的清单逐文件复制（不用 cpSync(recursive)）
//   3. 规范化目标 package.json / README：写入当前 version、repository、安装示例
//   4. git init + 首次提交（提交信息与 tag 使用 package.json.version，不再硬编码）
//   5. 打印推 GitHub / npm publish 命令
import { spawnSync } from "node:child_process";
import {
  existsSync,
  mkdirSync,
  copyFileSync,
  readdirSync,
  readFileSync,
  writeFileSync,
} from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const PKG = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const pkg = JSON.parse(readFileSync(join(PKG, "package.json"), "utf8"));
const VERSION = pkg.version;
if (!VERSION) {
  console.error("package.json 缺 version，拒绝生成");
  process.exit(1);
}

const repoUrl = String(pkg.repository?.url || "")
  .replace(/^git\+/, "")
  .replace(/\.git$/, "");
const repoSlug = repoUrl.replace(/^https?:\/\/github\.com\//, "");
if (!repoSlug) {
  console.error("package.json 缺 repository.url，无法生成安装示例");
  process.exit(1);
}
const defaultOwner = repoSlug.split("/")[0];

// ---------------------------------------------------------------- 参数解析
const args = process.argv.slice(2);
let target = "";
let owner = "";
let force = false;
const positional = [];
for (let i = 0; i < args.length; i += 1) {
  const arg = args[i];
  if (arg === "--force") force = true;
  else if (arg === "--target") {
    target = args[i + 1] || "";
    i += 1;
  } else if (arg.startsWith("--target=")) target = arg.slice("--target=".length);
  else if (arg === "--owner") {
    owner = args[i + 1] || "";
    i += 1;
  } else if (arg.startsWith("--owner=")) owner = arg.slice("--owner=".length);
  else if (arg.startsWith("-")) {
    console.error(`未知参数: ${arg}`);
    process.exit(2);
  } else positional.push(arg);
}
if (!target && positional.length) target = positional[0];
if (!owner && positional.length > 1) owner = positional[1];
owner = owner || defaultOwner;
const targetDir = resolve(target || join(dirname(PKG), "dsh-ultramath-repo"));
if (targetDir === PKG || PKG.startsWith(targetDir + "\\") || PKG.startsWith(targetDir + "/")) {
  console.error("目标目录不能是插件包本身或它的祖先: " + targetDir);
  process.exit(2);
}

function runNode(script, extraArgs, stdio = "inherit") {
  return spawnSync(process.execPath, [script, ...extraArgs], {
    cwd: PKG,
    stdio,
    encoding: "utf8",
    windowsHide: true,
  });
}

// 1. 校验（process.execPath：node 可能不在 PATH）
console.log("[1/5] 运行包校验...");
const validation = runNode(join(PKG, "scripts", "validate-package.mjs"), []);
if (validation.error || validation.status !== 0) {
  console.error(
    "包校验未通过，停止生成：" +
      (validation.error ? validation.error.code || validation.error.message : `退出码 ${validation.status}`),
  );
  process.exit(1);
}

// 2. 目标目录
console.log("[2/5] 准备目标目录 " + targetDir);
if (existsSync(targetDir) && readdirSync(targetDir).length > 0) {
  if (!force) {
    console.error("目标目录已存在且非空，请换路径或加 --force: " + targetDir);
    process.exit(1);
  }
  console.log("  --force：将覆盖清单内文件并删除多余文件（.git 保留）");
} else {
  mkdirSync(targetDir, { recursive: true });
}

// 3. 按 package.json.files 逐文件复制（复用 sync-standalone 的清单展开与逐文件复制）
//    sync-standalone 已改为逐文件 copyFileSync，不用 cpSync(recursive)。
console.log("[3/5] 同步发布清单文件...");
const sync = runNode(join(PKG, "scripts", "sync-standalone.mjs"), ["--write", "--target", targetDir]);
if (sync.error || sync.status !== 0) {
  console.error("同步失败：" + (sync.error ? sync.error.code || sync.error.message : `退出码 ${sync.status}`));
  process.exit(1);
}

// 4. 规范化目标 package.json / README（version、repository、安装示例）
console.log("[4/5] 写入独立仓元数据...");
const targetPkgFile = join(targetDir, "package.json");
if (!existsSync(targetPkgFile)) {
  console.error("目标 package.json 不存在，同步清单异常");
  process.exit(1);
}
const targetPkg = JSON.parse(readFileSync(targetPkgFile, "utf8"));
targetPkg.name = pkg.name;
targetPkg.version = VERSION;
targetPkg.repository = { type: "git", url: `${repoUrl}.git` };
if (targetPkg.dsh && typeof targetPkg.dsh === "object") {
  // 独立仓里不要再指向作者本机的同步目标。
  delete targetPkg.dsh.standaloneTarget;
}
writeFileSync(targetPkgFile, JSON.stringify(targetPkg, null, 2) + "\n");

const installGithub = `dsh plugin --profile web add github:${owner}/${pkg.name}`;
const installNpm = `dsh plugin --profile web add ${pkg.name}@${VERSION}`;
const readmeFile = join(targetDir, "README.md");
const markerBegin = "<!-- standalone: begin（由 scripts/standalone-repo.mjs 生成，勿手改） -->";
const markerEnd = "<!-- standalone: end -->";
const block = [
  markerBegin,
  `> **版本** \`${VERSION}\` · **仓库** ${repoUrl}`,
  ">",
  `> 安装：\`${installGithub}\``,
  `> 或 npm：\`${installNpm}\``,
  markerEnd,
].join("\n");
let readme = existsSync(readmeFile) ? readFileSync(readmeFile, "utf8").replace(/\r\n/g, "\n") : `# ${pkg.name}\n`;
if (readme.includes(markerBegin)) {
  readme = readme.replace(/<!-- standalone: begin[\s\S]*?<!-- standalone: end -->/, block);
} else {
  const firstNewline = readme.indexOf("\n");
  readme =
    firstNewline >= 0
      ? readme.slice(0, firstNewline + 1) + "\n" + block + "\n" + readme.slice(firstNewline + 1)
      : readme + "\n" + block + "\n";
}
writeFileSync(readmeFile, readme);

// 5. git init + 首次提交（消息与 tag 使用真实版本号）
console.log("[5/5] git init + 首次提交...");
const git = (gitArgs) =>
  spawnSync("git", gitArgs, { cwd: targetDir, stdio: "inherit", windowsHide: true });
const init = git(["init", "-b", "main"]);
if (init.error) {
  console.error("git 不可用，仓库已生成但未初始化：" + (init.error.code || init.error.message));
} else {
  git(["add", "-A"]);
  const commit = git([
    "commit",
    "-m",
    `feat: ${pkg.name} v${VERSION} 数学建模竞赛多 Agent 求解插件（独立仓发布）`,
  ]);
  if (commit.status !== 0) console.error("git commit 失败（可能是缺少 user.name/user.email），请手动提交");
  git(["tag", `v${VERSION}`]);
}

console.log("完成 ✅ 下一步（推 GitHub）：");
console.log("  cd " + targetDir);
console.log(`  git remote add origin https://github.com/${owner}/${pkg.name}.git`);
console.log(`  git push -u origin main && git push origin v${VERSION}`);
console.log(`然后：npm login && npm publish --access public（当前版本 ${VERSION}）`);
