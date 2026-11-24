// dsh-ultramath 独立仓同步脚本（Windows 安全，零外部依赖）
//
// 用法：
//   node scripts/sync-standalone.mjs [--check] [--target <目录>]   # 只比对，打印漂移与修复命令
//   node scripts/sync-standalone.mjs --write [--target <目录>]     # 复制漂移/缺失文件，并删除目标里多余的文件
//   node scripts/sync-standalone.mjs --apply                       # --write 的旧别名
//
// 目标目录优先级（从高到低）：
//   1. --target <目录>
//   2. 环境变量 ULTRAMATH_STANDALONE_TARGET
//   3. package.json 的 dsh.standaloneTarget
//   4. 仓库内 dist/standalone
//
// 同步清单 = package.json.files 展开后的真实文件 + package.json。
// 删除只发生在 --write，且只删除目标目录内部、不在清单里的普通文件；.git / node_modules
// 等仓库元数据不参与比对也不删除。全程逐文件 copyFileSync/unlinkSync/rmdirSync，
// 不使用 cpSync(recursive)/rmSync(recursive)（AGENTS.md：部分 Windows 环境会硬崩溃 0xC0000409）。
import { copyFileSync, existsSync, mkdirSync, readFileSync, readdirSync, rmdirSync, statSync, unlinkSync } from "node:fs";
import { dirname, join, relative, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";

const PKG = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const pkg = JSON.parse(readFileSync(join(PKG, "package.json"), "utf8"));

const SKIP_DIRS = new Set(["node_modules", ".git", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache"]);
// 目标仓里的这些条目不参与“多余文件”判定：删掉会破坏 git 仓库或本地安装。
const PRESERVE = new Set([".git", ".gitignore", ".gitattributes", "node_modules"]);
// 与 .gitignore/npm 打包行为一致：缓存与系统垃圾文件不进独立仓。
const SKIP_FILES = new Set([".DS_Store", "Thumbs.db"]);

// ---------------------------------------------------------------- 参数解析
const args = process.argv.slice(2);
let WRITE = false;
let CHECK = false;
let targetArg = "";
for (let i = 0; i < args.length; i += 1) {
  const arg = args[i];
  if (arg === "--write" || arg === "--apply") WRITE = true;
  else if (arg === "--check") CHECK = true;
  else if (arg === "--target") {
    targetArg = args[i + 1] || "";
    i += 1;
  } else if (arg.startsWith("--target=")) targetArg = arg.slice("--target=".length);
  else if (arg.startsWith("-")) {
    console.error(`未知参数: ${arg}`);
    process.exit(2);
  } else {
    // 兼容旧用法：位置参数即目标目录
    targetArg = arg;
  }
}
if (WRITE && CHECK) {
  console.error("--write 与 --check 不能同时使用");
  process.exit(2);
}

// ------------------------------------------------------------ 目标目录解析
function resolveTarget() {
  if (targetArg) return { path: resolve(targetArg), source: "--target" };
  if (process.env.ULTRAMATH_STANDALONE_TARGET) {
    return { path: resolve(process.env.ULTRAMATH_STANDALONE_TARGET), source: "环境变量 ULTRAMATH_STANDALONE_TARGET" };
  }
  const configured = pkg.dsh && pkg.dsh.standaloneTarget;
  if (typeof configured === "string" && configured.trim()) {
    return { path: resolve(PKG, configured), source: "package.json 的 dsh.standaloneTarget" };
  }
  return { path: join(PKG, "dist", "standalone"), source: "默认 dist/standalone" };
}

const targetInfo = resolveTarget();
const target = targetInfo.path;
const targetResolved = resolve(target);

// 安全边界：目标不能是本包本身、不能是本包的祖先、不能是盘符根目录。
function guardTarget() {
  if (targetResolved === PKG) {
    console.error("目标目录不能是插件包根目录本身: " + targetResolved);
    process.exit(2);
  }
  if (PKG.startsWith(targetResolved + sep) || targetResolved === dirname(targetResolved)) {
    console.error("目标目录过于宽泛（包根或盘符根），拒绝同步: " + targetResolved);
    process.exit(2);
  }
}

// ---------------------------------------------------------------- 工具函数
function toPosix(path) {
  return path.replace(/\\/g, "/");
}

function walkFiles(dir, base = dir, out = []) {
  if (!existsSync(dir)) return out;
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const full = join(dir, entry.name);
    if (entry.isDirectory()) {
      if (SKIP_DIRS.has(entry.name)) continue;
      walkFiles(full, base, out);
    } else if (entry.isFile()) {
      if (entry.name.endsWith(".tgz") || entry.name.endsWith(".pyc") || SKIP_FILES.has(entry.name)) continue;
      out.push({ rel: toPosix(relative(base, full)), full });
    }
  }
  return out;
}

function globToRegExp(pattern) {
  const segments = pattern.split("/").map((segment) => {
    if (segment === "**") return ".*";
    return segment
      .replace(/[.+^${}()|[\]\\]/g, "\\$&")
      .replace(/\*/g, "[^/]*")
      .replace(/\?/g, "[^/]");
  });
  return new RegExp(`^${segments.join("/")}$`);
}

function matchesPattern(file, rawPattern) {
  const pattern = toPosix(rawPattern).replace(/^\.\//, "").replace(/\/+$/, "");
  if (!pattern) return false;
  if (!pattern.includes("*") && !pattern.includes("?")) {
    return file === pattern || file.startsWith(pattern + "/");
  }
  return globToRegExp(pattern).test(file);
}

function sameBytes(a, b) {
  const left = readFileSync(a);
  const right = readFileSync(b);
  return left.length === right.length && left.equals(right);
}

// ---------------------------------------------------------------- 同步清单
function buildManifest() {
  const patterns = Array.isArray(pkg.files) ? pkg.files : [];
  if (patterns.length === 0) {
    console.error("package.json.files 为空，无法确定同步清单");
    process.exit(2);
  }
  const candidates = walkFiles(PKG);
  const files = new Map();
  for (const item of candidates) {
    if (patterns.some((pattern) => matchesPattern(item.rel, pattern))) files.set(item.rel, item.full);
  }
  // npm 永远随包发布 package.json（即使没有写进 files）。
  if (!files.has("package.json")) files.set("package.json", join(PKG, "package.json"));
  return new Map([...files.entries()].sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0)));
}

// ------------------------------------------------------- 目标目录多余文件
function findExtras(expected) {
  const extras = [];
  if (!existsSync(targetResolved)) return extras;
  const walk = (dir) => {
    for (const entry of readdirSync(dir, { withFileTypes: true })) {
      if (dir === targetResolved && PRESERVE.has(entry.name)) continue;
      const full = join(dir, entry.name);
      if (entry.isDirectory()) walk(full);
      else if (entry.isFile()) {
        const rel = toPosix(relative(targetResolved, full));
        if (!expected.has(rel)) extras.push({ rel, full });
      }
    }
  };
  walk(targetResolved);
  return extras.sort((a, b) => (a.rel < b.rel ? -1 : a.rel > b.rel ? 1 : 0));
}

function fixCommand() {
  return `node scripts/sync-standalone.mjs --write --target "${targetResolved}"`;
}

// -------------------------------------------------------------------- main
function main() {
  guardTarget();
  const manifest = buildManifest();

  if (!existsSync(targetResolved)) {
    if (!WRITE) {
      // 目标还没生成时不是"漂移"，而是"无从对比"：CI 里没有独立仓时应当通过，
      // 否则每次干净检出都会红。需要校验就显式 --target 指向已生成的目录。
      console.log(`[SKIP] 目标目录不存在（尚未生成独立仓），跳过一致性检查: ${targetResolved}`);
      console.log(`（来源：${targetInfo.source}）`);
      console.log("生成命令：node scripts/standalone-repo.mjs --target \"" + targetResolved + "\"");
      process.exit(0);
    }
    mkdirSync(targetResolved, { recursive: true });
  } else if (!statSync(targetResolved).isDirectory()) {
    console.error("目标路径已存在但不是目录: " + targetResolved);
    process.exit(2);
  }

  const missing = [];
  const changed = [];
  for (const [rel, source] of manifest) {
    const dest = join(targetResolved, ...rel.split("/"));
    if (!existsSync(dest)) missing.push({ rel, source });
    else if (!sameBytes(source, dest)) changed.push({ rel, source });
  }
  const extras = findExtras(new Set(manifest.keys()));
  const driftCount = missing.length + changed.length + extras.length;

  if (driftCount === 0) {
    console.log(`OK 独立仓与权威源一致（${manifest.size} 个文件，目标 ${targetResolved}）`);
    process.exit(0);
  }

  console.log(`漂移 ${driftCount} 项（对比 ${manifest.size} 个文件，目标 ${targetResolved}，来源：${targetInfo.source}）:`);
  for (const item of missing) console.log(`  MISS   ${item.rel}`);
  for (const item of changed) console.log(`  DIFF   ${item.rel}`);
  for (const item of extras) console.log(`  EXTRA  ${item.rel}`);

  if (!WRITE) {
    console.log("");
    console.log("修复命令（复制缺失/变更并删除目标多余文件）：");
    console.log("  " + fixCommand());
    process.exit(1);
  }

  // --write：只写目标目录内部；删除前再次确认路径前缀。
  let copied = 0;
  for (const item of [...missing, ...changed]) {
    const dest = join(targetResolved, ...item.rel.split("/"));
    if (!resolve(dest).startsWith(targetResolved + sep)) {
      console.error(`拒绝写入目标目录之外的路径: ${dest}`);
      process.exit(2);
    }
    mkdirSync(dirname(dest), { recursive: true });
    copyFileSync(item.source, dest);
    copied += 1;
    console.log(`  ${item.rel}`);
  }

  let deleted = 0;
  for (const item of extras) {
    if (!resolve(item.full).startsWith(targetResolved + sep)) {
      console.error(`拒绝删除目标目录之外的路径: ${item.full}`);
      process.exit(2);
    }
    unlinkSync(item.full);
    deleted += 1;
  }
  // 清理删除后留下的空目录（rmdirSync 只删空目录，不会递归误删）。
  const pruneEmptyDirs = (dir) => {
    for (const entry of readdirSync(dir, { withFileTypes: true })) {
      if (!entry.isDirectory()) continue;
      if (dir === targetResolved && PRESERVE.has(entry.name)) continue;
      const full = join(dir, entry.name);
      pruneEmptyDirs(full);
      try {
        rmdirSync(full);
      } catch {
        /* 非空目录保留 */
      }
    }
  };
  pruneEmptyDirs(targetResolved);

  console.log(`已同步 ${copied} 个文件，删除 ${deleted} 个多余文件 → ${targetResolved}`);
}

try {
  main();
} catch (error) {
  console.error("sync-standalone 失败: " + (error && error.message ? error.message : String(error)));
  process.exit(1);
}
