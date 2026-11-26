/**
 * dsh-ultramath — UltraMath 数学建模竞赛多 Agent 求解插件（bundle）。
 *
 * 纯 node 半侧。v0.7.0 起职责收窄为**只做技能同步**：
 *
 *   1. 预设（UltraMath 主控 + 4 个角色）由 cordis.patch.yml 里
 *      `@deepseek-ai/dsh-agent-preset` 的声明行提供（Loader 行，见该文件），
 *      **不再**在运行时往 ~/.dsh/.agent-presets/ 复制目录——DSH 已不读那个目录。
 *   2. 技能（根 SKILL.md + 模型库/ + templates/ + scripts/ + values/）在 apply()
 *      时构建到暂存目录、校验通过后整体 rename 落位（原子替换），
 *      目标是 DSH 技能发现根 ~/.dsh/skills/ultramath/。
 *   3. 可选公告（默认关闭）注入一段 ≤120 token 的 systemPrompt 区块。
 *
 * 无浏览器半侧、无路由、无 agent 工具——工具由预设自身提供。
 */
import {
  existsSync,
  mkdirSync,
  mkdtempSync,
  readFileSync,
  readdirSync,
  renameSync,
  rmdirSync,
  statSync,
  unlinkSync,
  utimesSync,
  writeFileSync,
} from "node:fs";
import { basename, dirname, extname, isAbsolute, join, relative } from "node:path";
import { fileURLToPath } from "node:url";
import { homedir, tmpdir } from "node:os";
import z from "schemastery";

// ── DSH home 解析（DSH_HOME 环境变量优先，平台 home 兜底）───────────────────

// 同步时跳过的目录：Python 字节码缓存等构建副产物不属于随包资产，
// 混进技能目录只会让目标树在每次运行后变脏（treeIsCurrent 恒 false）。
const IGNORED_ENTRIES = new Set(["__pycache__", ".pytest_cache", ".DS_Store"]);

/** 展开路径开头的 ~ 或 ~/（平台风格）。 */
export function expandHome(path, home = homedir()) {
  if (path === "~") return home;
  if (path.startsWith("~/") || path.startsWith("~\\")) return join(home, path.slice(2));
  return path;
}

/** 解析 DSH 主目录。@param env 读 DSH_HOME 的环境；@param home 平台 home 兜底。 */
export function resolveDshHome(env = process.env, home = homedir()) {
  const raw = env.DSH_HOME;
  if (raw !== undefined && raw.trim() !== "") {
    const expanded = expandHome(raw.trim(), home);
    return isAbsolute(expanded) ? expanded : join(process.cwd(), expanded);
  }
  return join(home, ".dsh");
}

/** 从实时环境解析 DSH 主目录。 */
export function dshHome() {
  return resolveDshHome();
}

// ── SKILL.md 结构校验（DSH skill-filesystem 需要 frontmatter + 目录契约）─────

/**
 * 校验插件主入口 SKILL.md 的结构契约。返回问题列表，空数组=合法。
 *
 * 只校验**机制必需**的部分（frontmatter name/description、SKILL_ROOT 契约、
 * 模型库引用），不再依赖「## 0.」「5 角色分工」这类文案字面量——文案会改，
 * 校验不该跟着误报。
 */
export function validateSkillMarkdown(text) {
  const errors = [];
  const normalized = text.replace(/\r\n/g, "\n");
  if (!/^---\n/.test(normalized)) {
    errors.push("SKILL.md missing YAML frontmatter (must start with '---')");
  } else {
    const end = normalized.indexOf("\n---", 3);
    const frontmatter = end === -1 ? normalized : normalized.slice(0, end);
    if (!/\bname:\s*ultramath\b/.test(frontmatter)) {
      errors.push('SKILL.md frontmatter missing "name: ultramath"');
    }
    if (!/\bdescription:\s*\S/.test(frontmatter)) {
      errors.push("SKILL.md frontmatter missing description");
    }
  }
  if (!normalized.includes("SKILL_ROOT")) {
    errors.push("SKILL.md missing SKILL_ROOT contract");
  }
  if (!normalized.includes("模型库")) {
    errors.push("SKILL.md missing 模型库 index reference");
  }
  return errors;
}

// ── 幂等同步原语（字节相同跳过；不做 cpSync/rmSync 递归，见下）──────────────

const MTIME_TOLERANCE_MS = 1000;

/** 递归收集 root 下所有文件绝对路径。 */
function filesUnder(root) {
  const out = [];
  const walk = (dir) => {
    for (const entry of readdirSync(dir)) {
      if (IGNORED_ENTRIES.has(entry)) continue;
      const path = join(dir, entry);
      if (statSync(path).isDirectory()) walk(path);
      else out.push(path);
    }
  };
  walk(root);
  return out;
}

/** 规范化文本行尾（CRLF/CR → LF），保证 YAML/MD 等在 DSH 端解析稳定。 */
function normalizeEol(text) {
  return text.replace(/\r\n/g, "\n").replace(/\r/g, "\n");
}

/** 只对这些明确的文本资产规范化行尾；其余文件必须按原始字节复制。 */
const TEXT_EXTENSIONS = new Set([
  ".bib",
  ".cfg",
  ".cjs",
  ".cls",
  ".css",
  ".csv",
  ".html",
  ".ini",
  ".js",
  ".json",
  ".markdown",
  ".md",
  ".mjs",
  ".py",
  ".sty",
  ".svg",
  ".tex",
  ".toml",
  ".ts",
  ".txt",
  ".xml",
  ".yaml",
  ".yml",
]);

/** 读取资产字节：文本统一为 LF，PNG/字体等二进制保持逐字节不变。 */
function assetBytes(file) {
  const raw = readFileSync(file);
  if (!TEXT_EXTENSIONS.has(extname(file).toLowerCase())) return raw;
  return Buffer.from(normalizeEol(raw.toString("utf8")), "utf8");
}

/** mtime 做快速负向检查；文本按 LF 规范化比较，二进制按原始字节比较。 */
function sameFile(a, b) {
  const sourceStat = statSync(a);
  const targetStat = statSync(b);
  if (Math.abs(sourceStat.mtimeMs - targetStat.mtimeMs) > MTIME_TOLERANCE_MS) return false;
  return assetBytes(a).equals(assetBytes(b));
}

// ── Windows 安全文件操作 ──────────────────────────────────────────────
// 兼容性修复（GitHub Issue #1）：部分 Windows 环境（Node/安全软件组合）下，
// cpSync 递归复制「源目录名含中文」会硬崩溃整个进程（0xC0000409），
// rmSync 对非 ASCII 路径静默失效。这里用逐文件拷贝/删除替代 cpSync(recursive)
// 与 rmSync(recursive)，语义一致（含 preserveTimestamps），对任意路径安全。

/** 删除单个文件（force 语义：不存在视为成功）。 */
function unlinkFile(path) {
  try {
    unlinkSync(path);
  } catch (error) {
    if (error?.code !== "ENOENT") throw error;
  }
}

/** 递归删除目录树（force 语义：不存在视为成功）。 */
export function removeTree(path) {
  let stat;
  try {
    stat = statSync(path);
  } catch {
    return;
  }
  if (stat.isDirectory()) {
    for (const entry of readdirSync(path)) {
      removeTree(join(path, entry));
    }
    rmdirSync(path);
  } else {
    unlinkSync(path);
  }
}

/** 复制单个文件并保留 mtime：已知文本统一 LF，二进制保持原始字节。 */
export function copyFilePreserving(src, dest) {
  writeFileSync(dest, assetBytes(src));
  const stat = statSync(src);
  utimesSync(dest, stat.atime, stat.mtime);
}

/** 递归复制目录树（逐文件拷贝 + 保留 mtime，替代 cpSync(recursive)）。 */
export function copyTree(sourceDir, targetDir) {
  mkdirSync(targetDir, { recursive: true });
  for (const entry of readdirSync(sourceDir)) {
    if (IGNORED_ENTRIES.has(entry)) continue;
    const src = join(sourceDir, entry);
    const dest = join(targetDir, entry);
    if (statSync(src).isDirectory()) {
      copyTree(src, dest);
    } else {
      copyFilePreserving(src, dest);
    }
  }
}

/** 两次同步内容是否完全一致（源集合 == 目标集合，且每个文件字节相同）。 */
export function treeIsCurrent(sourceDir, targetDir) {
  if (!existsSync(targetDir) || !statSync(targetDir).isDirectory()) return false;
  const sourceFiles = filesUnder(sourceDir);
  const targetFiles = filesUnder(targetDir);
  if (sourceFiles.length !== targetFiles.length) return false;
  const sourceSet = new Set(sourceFiles.map((file) => relative(sourceDir, file)));
  for (const file of targetFiles) {
    if (!sourceSet.has(relative(targetDir, file))) return false;
  }
  for (const file of sourceFiles) {
    const dest = join(targetDir, relative(sourceDir, file));
    if (!existsSync(dest) || !sameFile(file, dest)) return false;
  }
  return true;
}

// ── 跨进程锁 + 原子替换 ────────────────────────────────────────────────────
// 多个 profile（web/desktop/cli）会各自在启动时 apply 一次；没有锁时两个进程
// 可能同时对同一目标做 rename，导致 `EPERM/ENOTEMPTY` 或半成品。用 `wx` 排他
// 创建的锁文件串行化，锁内完成「暂存 → 校验 → 换名」；锁超时（崩溃残留）自动回收。

const LOCK_STALE_MS = 60_000;
const LOCK_WAIT_MS = 5_000;
/** 锁被回收/刚释放后的"免等待重试"上限，防止极端情况下空转。 */
const MAX_FREE_LOCK_RETRIES = 3;

/**
 * 回收陈旧锁：把锁文件 **原子 rename** 成唯一名字后再删。
 *
 * 不能直接 unlink：两个进程同时判定"锁已陈旧"时，后者的 unlink 会把
 * 前者刚创建的新锁删掉，两边都以为自己持锁、同时进入临界区。rename
 * 只有一个进程能成功，其余拿到 ENOENT 后回到创建循环重新竞争。
 */
function reclaimStaleLock(lockPath) {
  const trash = `${lockPath}.stale-${process.pid}-${Math.random().toString(36).slice(2)}`;
  try {
    renameSync(lockPath, trash);
  } catch {
    return false; // 已被别的进程认领并回收，或刚被持有者正常释放
  }
  unlinkFile(trash);
  return true;
}

/**
 * 在 lockPath 上取排他锁；拿到返回释放函数。拿不到（超时）返回 null。
 *
 * 锁内容写入 pid 便于排查；mtime 超过 LOCK_STALE_MS 视为持有进程已崩。
 * 陈旧锁被回收、或锁刚好被释放时立即重试一次（不计入等待），否则
 * `waitMs: 0` 的"试一次"语义会在回收成功后反而拿不到锁。
 */
export function acquireLock(lockPath, { waitMs = LOCK_WAIT_MS } = {}) {
  const deadline = Date.now() + waitMs;
  let freeRetries = MAX_FREE_LOCK_RETRIES;
  for (;;) {
    try {
      writeFileSync(lockPath, String(process.pid), { flag: "wx" });
      return () => unlinkFile(lockPath);
    } catch (error) {
      if (error?.code !== "EEXIST") throw error;
      let retryNow = false;
      // 陈旧锁（进程已崩）回收，避免永久卡住。
      try {
        const age = Date.now() - statSync(lockPath).mtimeMs;
        if (age > LOCK_STALE_MS) retryNow = reclaimStaleLock(lockPath);
      } catch {
        retryNow = true; // 锁刚被别的进程释放或回收：可以立刻重新竞争。
      }
      if (retryNow && freeRetries > 0) {
        freeRetries -= 1;
        continue;
      }
      if (Date.now() >= deadline) return null;
      // 同步等待：apply() 运行在装载期同步上下文，不能用 await。
      const cell = new Int32Array(new SharedArrayBuffer(4));
      Atomics.wait(cell, 0, 0, 50);
    }
  }
}

/**
 * 用 stagedDir 原子替换 targetDir（同一文件系统内两次 rename）：
 * target → backup，staged → target，再删 backup；中途失败回滚 backup。
 * 返回 true=已替换。
 */
function swapIn(stagedDir, targetDir, backupDir) {
  const hadTarget = existsSync(targetDir);
  if (hadTarget) renameSync(targetDir, backupDir);
  try {
    renameSync(stagedDir, targetDir);
  } catch (error) {
    if (hadTarget && !existsSync(targetDir)) renameSync(backupDir, targetDir);
    throw error;
  }
  if (hadTarget) removeTree(backupDir);
  return true;
}

// ── 技能树同步（根 SKILL.md + 模型库/ + templates/ + scripts/ + values/）─────

/** 随技能树同步的子目录（相对插件包根）。 */
const SKILL_PARTS = ["skills/模型库", "templates", "values"];
/** scripts/ 下随技能树同步的条目：审稿脚本、联网来源核验器与 review_loop/。 */
const SCRIPT_ENTRY_RE = /^check_[A-Za-z0-9_-]+\.py$/;
const SCRIPT_EXTRA_FILES = new Set(["verify_sources.py"]);

/**
 * 在 stagingRoot/ultramath 里组装技能树（不改动目标目录）。
 * @param sourceRoot 插件包根（含 SKILL.md）。
 * @param stagingRoot 暂存父目录。
 * @returns 组装出的技能目录绝对路径。
 */
export function stageSkillTree(sourceRoot, stagingRoot) {
  const staged = join(stagingRoot, "ultramath");
  mkdirSync(staged, { recursive: true });
  copyFilePreserving(join(sourceRoot, "SKILL.md"), join(staged, "SKILL.md"));
  for (const part of SKILL_PARTS) {
    const source = join(sourceRoot, ...part.split("/"));
    if (existsSync(source) && statSync(source).isDirectory()) {
      copyTree(source, join(staged, basename(part)));
    }
  }
  // SKILL_PARTS 的每一项都按目录名落位：skills/模型库 → 模型库/，values → values/。
  // scripts/ 只带 check_*.py、verify_sources.py 与 review_loop/，其余脚本不进技能树。
  const sourceScripts = join(sourceRoot, "scripts");
  if (existsSync(sourceScripts) && statSync(sourceScripts).isDirectory()) {
    const stagedScripts = join(staged, "scripts");
    mkdirSync(stagedScripts, { recursive: true });
    for (const entry of readdirSync(sourceScripts)) {
      const path = join(sourceScripts, entry);
      if (!statSync(path).isFile()) continue;
      if (SCRIPT_ENTRY_RE.test(entry) || SCRIPT_EXTRA_FILES.has(entry)) copyFilePreserving(path, join(stagedScripts, entry));
    }
    const reviewLoop = join(sourceScripts, "review_loop");
    if (existsSync(reviewLoop) && statSync(reviewLoop).isDirectory()) {
      copyTree(reviewLoop, join(stagedScripts, "review_loop"));
    }
  }
  return staged;
}

/**
 * 暂存树必须包含的文件（相对技能根），只列**运行时硬依赖**：
 * SKILL.md、论文模板外壳、阈值，以及门禁/评审闭环脚本的完整 import 闭包
 * （scripts/review_loop/*.py 与 scripts/check_*.py 互相引用，缺任何一个
 * CLI 都会在 Phase 3/4 才报 ModuleNotFoundError）。
 *
 * 本清单与仓库真实 import 图的一致性由 scripts/tests/test_skill_tree_contract.py
 * 守护；新增 review_loop 模块时同步补到这里。
 */
export const REQUIRED_SKILL_FILES = [
  "SKILL.md",
  "templates/论文/论文.tex",
  "values/thresholds.json",
  "scripts/check_latex_log.py",
  "scripts/check_figures.py",
  "scripts/check_ai_taste.py",
  "scripts/check_citations.py",
  "scripts/check_numbers.py",
  "scripts/check_chain.py",
  "scripts/check_knowledge_source.py",
  "scripts/verify_sources.py",
  "scripts/review_loop/__init__.py",
  "scripts/review_loop/common.py",
  "scripts/review_loop/consistency.py",
  "scripts/review_loop/citations.py",
  "scripts/review_loop/number_trace.py",
  "scripts/review_loop/schema.py",
  "scripts/review_loop/findings_schema.json",
  "scripts/review_loop/verify_all.py",
  "scripts/review_loop/knowledge_source.py",
  "scripts/review_loop/source_verify.py",
  "scripts/review_loop/check_2026c.py",
  "scripts/review_loop/chain.py",
  "scripts/review_loop/gates.py",
  "scripts/review_loop/blind_review.py",
  "scripts/review_loop/evidence.py",
  "scripts/review_loop/adjudicate.py",
  "scripts/review_loop/state.py",
  "scripts/review_loop/engine.py",
  "scripts/review_loop/freeze_stamp.py",
];

/**
 * 校验 staged 技能树是否满足运行时契约（缺件一律视为失败，绝不落位半成品）。
 * @returns 问题列表（空数组=可落位）。
 */
export function auditSkillTree(stagedDir) {
  const problems = [];
  const libraryDir = join(stagedDir, "模型库");
  if (!existsSync(libraryDir) || !statSync(libraryDir).isDirectory()) {
    problems.push("模型库/ is missing from the staged skill tree");
  } else if (readdirSync(libraryDir).length === 0) {
    problems.push("模型库/ is empty in the staged skill tree");
  }
  for (const rel of REQUIRED_SKILL_FILES) {
    const path = join(stagedDir, ...rel.split("/"));
    if (!existsSync(path) || !statSync(path).isFile()) {
      problems.push(rel + " is missing from the staged skill tree");
    }
  }
  const skillMd = join(stagedDir, "SKILL.md");
  if (existsSync(skillMd)) {
    for (const problem of validateSkillMarkdown(readFileSync(skillMd, "utf8"))) problems.push(problem);
  }
  return problems;
}

/**
 * 把插件技能树幂等同步到 targetRoot/ultramath。
 *
 * 流程：已在位 → current；否则取锁 → 暂存组装 → 校验 → 原子换名。
 * 校验失败时目标目录保持原状，条目进 failed（不再"先写盘后校验"）。
 *
 * @param sourceRoot 插件包根目录。
 * @param targetRoot DSH 技能发现根（默认 ~/.dsh/skills）。
 * @param options `retire`（要清理的旧技能目录名）、`lockWaitMs`（测试用）。
 */
export function syncSkillTrees(sourceRoot, targetRoot, options = {}) {
  const { retire = [], lockWaitMs = LOCK_WAIT_MS } = options;
  const skillId = "ultramath";
  const result = { synced: [], current: [], failed: [], retired: [] };
  mkdirSync(targetRoot, { recursive: true });
  const targetDir = join(targetRoot, skillId);
  const backupDir = join(targetRoot, ".ultramath-previous");

  // 上次进程若死于 target → backup 与 staged → target 之间，先把已校验的
  // 旧版本恢复回来。即使本次包损坏、暂存审计失败，也不能让技能目录消失。
  if (existsSync(backupDir)) {
    const lockPath = join(targetRoot, ".ultramath.lock");
    const release = acquireLock(lockPath, { waitMs: lockWaitMs });
    if (release === null) {
      result.failed.push({ id: skillId, error: "timed out waiting for recovery lock: " + lockPath });
      return result;
    }
    try {
      if (!existsSync(targetDir)) renameSync(backupDir, targetDir);
      else removeTree(backupDir); // staged 已完整落位，仅差删除旧备份。
    } catch (error) {
      result.failed.push({ id: skillId, error: "interrupted swap recovery failed: " + (error instanceof Error ? error.message : String(error)) });
      return result;
    } finally {
      release();
    }
  }

  const stagingParent = mkdtempSync(join(targetRoot, ".ultramath-staging-"));
  try {
    const staged = stageSkillTree(sourceRoot, stagingParent);
    // 先校验暂存树：不合格就什么也不改（目标目录保持原状），绝不落位半成品。
    const problems = auditSkillTree(staged);
    if (problems.length > 0) {
      result.failed.push({ id: skillId, error: "staged skill tree rejected: " + problems.join("; ") });
    } else if (treeIsCurrent(staged, targetDir)) {
      result.current.push(skillId);
    } else {
      const lockPath = join(targetRoot, ".ultramath.lock");
      const release = acquireLock(lockPath, { waitMs: lockWaitMs });
      if (release === null) {
        result.failed.push({ id: skillId, error: "timed out waiting for sync lock: " + lockPath });
      } else {
        try {
          // 拿到锁后重判一次：别的进程可能已经换好了。
          if (treeIsCurrent(staged, targetDir)) {
            result.current.push(skillId);
          } else {
            swapIn(staged, targetDir, backupDir);
            result.synced.push(skillId);
          }
        } finally {
          release();
        }
      }
    }
  } catch (error) {
    result.failed.push({ id: skillId, error: error instanceof Error ? error.message : String(error) });
  } finally {
    removeTree(stagingParent);
  }

  for (const id of retire) {
    // 只接受"纯目录名"：retire 来自配置常量，但一旦混入 ../ 或绝对路径，
    // removeTree 就会删到技能根之外；以 . 开头的是本插件的锁/备份/暂存目录，也不许清。
    const plainName =
      typeof id === "string" && id !== "" && id !== "." && id !== ".." && !id.startsWith(".") && basename(id) === id;
    if (!plainName) {
      result.failed.push({ id: String(id), error: "retire refused: expected a plain directory name" });
      continue;
    }
    if (id === skillId) continue;
    try {
      const stale = join(targetRoot, id);
      if (existsSync(stale) && statSync(stale).isDirectory()) {
        removeTree(stale);
        result.retired.push(id);
      }
    } catch (error) {
      result.failed.push({ id, error: "retire failed: " + (error instanceof Error ? error.message : String(error)) });
    }
  }
  return result;
}

// ── 插件入口 ────────────────────────────────────────────────────────────────

/** 稳定 cordis 插件名。 */
export const name = "ultramath";

/** 公告区块依赖 systemPrompt 装配。 */
export const inject = ["systemPrompt"];

/** 插件配置，由同名 schemastery schema 校验。 */
export const Config = z.object({
  enabled: z.boolean().default(true),
  announceToAgent: z.boolean().default(false),
  /** 技能同步目标根（默认 <DSH_HOME>/skills）；便于测试与自定义技能根。 */
  skillRoot: z.string().default(""),
});

const DEFAULT_ENABLED = true;
const DEFAULT_ANNOUNCE = false;

/** 公告区块在 systemPrompt 内的顺序（落在 persona 前缀之后、计划策略之前）。 */
const SECTION_ORDER = 150;

// 已退役技能目录（改名/移除后在此登记，apply 时清理目标侧残留）。
const RETIRED_SKILLS = [];

/** 面向模型的公告：只讲"有什么、在哪、何时用"，约 100 token。 */
export function ultramathGuidance(skillRoot = join(dshHome(), "skills", "ultramath")) {
  return (
    "UltraMath（dsh-ultramath）已安装：数学建模竞赛工作流插件。" +
    "根技能 " +
    skillRoot +
    "（SKILL.md + 模型库 + 论文模板 + 审稿脚本）。" +
    "预设可选 UltraMath 主控，或 数学家/工程师/作家/审稿人 单阶段角色。" +
    "用户提到数学建模、CUMCM、MCM/ICM、APMCM、开始求解时，先读 SKILL.md，" +
    "按其中 Phase 0–4 与门禁执行；模型库按 SKILL.md 的索引按需加载，不要一次全读。"
  );
}

/** 本包根目录（含 SKILL.md 与 skills/ 技能资源）。 */
export function bundledSkillSourceRoot() {
  return fileURLToPath(new URL("../", import.meta.url));
}

/**
 * 挂载插件：同步技能树（唯一副作用），可选注入一段公告。
 * @param ctx 携带 systemPrompt 的宿主插件上下文。
 * @param config 解析后的插件配置（schema 默认值已由 loader 应用）。
 */
export function apply(ctx, config) {
  const resolveConfig = () => ({
    enabled: config?.enabled ?? DEFAULT_ENABLED,
    announceToAgent: config?.announceToAgent ?? DEFAULT_ANNOUNCE,
    skillRoot: config?.skillRoot?.trim?.() || "",
  });

  let disposeSection;
  const clearSection = () => {
    disposeSection?.();
    disposeSection = undefined;
  };

  /** 同步技能树；返回是否成功落位（synced 或已 current）。 */
  const syncSkills = (skillTarget) => {
    try {
      const result = syncSkillTrees(bundledSkillSourceRoot(), skillTarget, { retire: RETIRED_SKILLS });
      for (const { id, error } of result.failed) {
        ctx.logger?.warn?.("dsh-ultramath: skill " + id + " sync failed: " + error);
      }
      if (result.synced.length > 0) {
        ctx.logger?.info?.("dsh-ultramath: skill synced into " + skillTarget + ": " + result.synced.join(", "));
      }
      if (result.retired.length > 0) {
        ctx.logger?.info?.("dsh-ultramath: retired stale skills: " + result.retired.join(", "));
      }
      return result.failed.length === 0;
    } catch (error) {
      ctx.logger?.warn?.(
        "dsh-ultramath: skill sync failed: " + (error instanceof Error ? error.message : String(error)),
      );
      return false;
    }
  };

  const refresh = () => {
    clearSection();
    const current = resolveConfig();
    if (!current.enabled) return;
    const skillTarget = current.skillRoot !== "" ? expandHome(current.skillRoot) : join(dshHome(), "skills");
    const ok = syncSkills(skillTarget);
    // 同步失败时不注入公告：宁可少一条提示，也不要让模型引用不存在的技能根。
    if (current.announceToAgent && ok) {
      disposeSection = ctx.systemPrompt.section({
        name: "plugin:dsh-ultramath",
        order: SECTION_ORDER,
        text: ultramathGuidance(join(skillTarget, "ultramath")),
      });
    }
  };

  refresh();
  ctx.effect(() => () => clearSection(), "dsh-ultramath: announcement");
}
