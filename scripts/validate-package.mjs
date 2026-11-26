#!/usr/bin/env node
/**
 * dsh-ultramath 发布前校验。
 *
 * 用法：
 *   node scripts/validate-package.mjs            完整校验
 *   node scripts/validate-package.mjs --quiet    只打印失败与汇总（prepack 用）
 *   node scripts/validate-package.mjs --pack     额外跑 npm pack --dry-run --json 校验打包清单
 *
 * 设计约定：
 * - 全部检查在本进程内完成或用 process.execPath 起 node 子进程，不依赖 PATH 里的 node。
 * - 语法检查遇到子进程不可用（如沙箱 piped stdio 的 EPERM）报 SKIP，不冒充「语法错误」。
 * - 硬失败统一输出 `FAIL <检查项>: <原因>`，末尾 `N 项 OK / M 项 FAIL / K 项 SKIP`，退出码 0/1。
 * - 阈值漂移等「可能是自然语言」的问题只报 WARN，不阻断发布。
 * - 不引入第三方依赖：cordis.patch.yml / agent.cordis.yml 用一个约 100 行的缩进解析器校验。
 */

import { spawnSync } from "node:child_process";
import { closeSync, existsSync, openSync, readdirSync, readFileSync, statSync, unlinkSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, relative, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const PRESETS_DIR = join(ROOT, "presets");
const PRESET_PLUGIN = "@deepseek-ai/dsh-agent-preset";
const PERSONA_PLUGIN = "@deepseek-ai/dsh-persona";
const ICON_LIMIT_BYTES = 256 * 1024;
const DETAIL_IMAGE_LIMIT_BYTES = 5 * 1024 * 1024; // pluginManager.detailImageMaxBytes 默认值

const argv = new Set(process.argv.slice(2));
const QUIET = argv.has("--quiet");
const WITH_PACK = argv.has("--pack");

let okCount = 0;
let failCount = 0;
let skipCount = 0;
const failures = [];
const warnings = [];

const ok = (item, detail = "") => {
  okCount += 1;
  if (!QUIET) console.log(`OK   ${item}${detail ? " — " + detail : ""}`);
};
const skip = (item, reason) => {
  skipCount += 1;
  if (!QUIET) console.log(`SKIP ${item}: ${reason}`);
};
const fail = (item, reason) => {
  failCount += 1;
  failures.push(`FAIL ${item}: ${reason}`);
};
const warn = (text) => warnings.push(text);

// ---------------------------------------------------------------- 通用工具

function readJson(file) {
  try {
    return { value: JSON.parse(readFileSync(file, "utf8")), error: null };
  } catch (error) {
    return { value: null, error };
  }
}

function rel(file) {
  return relative(ROOT, file).split(sep).join("/");
}

function firstLines(text, count = 2) {
  return String(text || "")
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean)
    .slice(0, count)
    .join(" | ");
}

// 遍历仓库内文件（跳过 git/node_modules/dist 与 npm 打包产物），返回相对 ROOT 的 posix 路径。
const WALK_SKIP_DIRS = new Set(["node_modules", ".git", "dist"]);
function walkFiles(dir, out = []) {
  if (!existsSync(dir)) return out;
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const full = join(dir, entry.name);
    if (entry.isDirectory()) {
      if (WALK_SKIP_DIRS.has(entry.name)) continue;
      walkFiles(full, out);
    } else if (entry.isFile()) {
      if (entry.name.endsWith(".tgz")) continue;
      out.push(rel(full));
    }
  }
  return out;
}

function globToRegExp(pattern) {
  let re = "";
  for (let i = 0; i < pattern.length; i += 1) {
    const ch = pattern[i];
    if (ch === "*") {
      if (pattern[i + 1] === "*") {
        i += 1;
        if (pattern[i + 1] === "/") {
          i += 1;
          re += "(?:.*/)?";
        } else {
          re += ".*";
        }
      } else {
        re += "[^/]*";
      }
    } else if (ch === "?") {
      re += "[^/]";
    } else {
      re += ch.replace(/[.+^${}()|[\]\\]/g, "\\$&");
    }
  }
  return new RegExp(`^${re}$`);
}

const isGlob = (entry) => /[*?]/.test(entry);

// files 条目是否覆盖某个相对路径（字面条目按目录/文件前缀算，glob 按正则算）。
function entryCovers(entry, file) {
  const clean = entry.replace(/\\/g, "/").replace(/^\.\//, "").replace(/\/+$/, "");
  if (!clean) return false;
  if (clean === "**") return true;
  if (isGlob(clean)) return globToRegExp(clean).test(file);
  return file === clean || file.startsWith(clean + "/");
}

function coveredBy(entries, file) {
  return entries.some((entry) => entryCovers(entry, file));
}

function entryMatches(entry, allFiles) {
  if (isGlob(entry)) {
    const re = globToRegExp(entry);
    return allFiles.some((file) => re.test(file));
  }
  return existsSync(join(ROOT, entry));
}

// 返回条目的「目录前缀」：`lib`、`lib/**` 都算 lib；其他 glob 返回 null。
function dirPrefix(entry) {
  if (!isGlob(entry)) return entry;
  if (entry.endsWith("/**")) return entry.slice(0, -3);
  return null;
}

function redundantEntries(a, b) {
  if (a === b) return true;
  if (a === "**" || b === "**") return true;
  const pa = dirPrefix(a);
  const pb = dirPrefix(b);
  if (pa && (b === pa || b.startsWith(pa + "/"))) return true;
  if (pb && (a === pb || a.startsWith(pb + "/"))) return true;
  return false;
}

// ------------------------------------------------------ 手写 YAML 缩进解析器
// 只覆盖本仓库用到的子集：块状 mapping/sequence、flow map、单/双引号、!!js 标量、
// 块标量（| / >）、行内注释。返回节点树 + problems（缩进/格式问题）。

function stripInline(value) {
  let quote = null;
  for (let i = 0; i < value.length; i += 1) {
    const ch = value[i];
    if (quote) {
      if (ch === quote) quote = null;
      continue;
    }
    if (ch === "'" || ch === '"') {
      quote = ch;
      continue;
    }
    if (ch === "#" && (i === 0 || /\s/.test(value[i - 1]))) return value.slice(0, i).trimEnd();
  }
  return value.trim();
}

function unquote(value) {
  const v = value.trim();
  if (v.length >= 2 && v[0] === "'" && v.endsWith("'")) return v.slice(1, -1).replace(/''/g, "'");
  if (v.length >= 2 && v[0] === '"' && v.endsWith('"')) return v.slice(1, -1);
  return v;
}

function splitKey(text) {
  const m = /^([A-Za-z_][\w.-]*)\s*:\s*(.*)$/.exec(text);
  if (!m) return null;
  return { key: m[1], value: stripInline(m[2]) };
}

function findTopLevelColon(text) {
  let depth = 0;
  let quote = null;
  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i];
    if (quote) {
      if (ch === quote) quote = null;
      continue;
    }
    if (ch === "'" || ch === '"') {
      quote = ch;
      continue;
    }
    if (ch === "{" || ch === "[") depth += 1;
    else if (ch === "}" || ch === "]") depth -= 1;
    else if (ch === ":" && depth === 0) return i;
  }
  return -1;
}

function splitTopLevel(text) {
  const parts = [];
  let depth = 0;
  let quote = null;
  let current = "";
  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i];
    if (quote) {
      current += ch;
      if (ch === quote) quote = null;
      continue;
    }
    if (ch === "'" || ch === '"') {
      quote = ch;
      current += ch;
      continue;
    }
    if (ch === "{" || ch === "[") depth += 1;
    else if (ch === "}" || ch === "]") depth -= 1;
    if (ch === "," && depth === 0) {
      parts.push(current);
      current = "";
      continue;
    }
    current += ch;
  }
  parts.push(current);
  return parts;
}

function parseFlowMap(text) {
  let inner = text.trim();
  if (inner.startsWith("{")) inner = inner.slice(1);
  if (inner.endsWith("}")) inner = inner.slice(0, -1);
  const out = {};
  for (const part of splitTopLevel(inner)) {
    if (!part.trim()) continue;
    const idx = findTopLevelColon(part);
    if (idx < 0) continue;
    const key = part.slice(0, idx).trim();
    const raw = part.slice(idx + 1).trim();
    out[key] = raw.startsWith("{") ? parseFlowMap(raw) : unquote(stripInline(raw));
  }
  return out;
}

function parseYaml(text) {
  const problems = [];
  const root = { type: "root", indent: -1, children: [] };
  const stack = [root];
  let blockIndent = -1;
  const lines = text.split(/\r?\n/);

  for (let index = 0; index < lines.length; index += 1) {
    const raw = lines[index];
    const lineNo = index + 1;

    // 块标量正文：缩进比键更深（含空行）一律跳过，直到回到键缩进。
    if (blockIndent >= 0) {
      if (raw.trim() === "") continue;
      if (/^[ ]*/.exec(raw)[0].length > blockIndent) continue;
      blockIndent = -1;
    }
    if (raw.trim() === "" || /^\s*#/.test(raw)) continue;

    const lead = /^[ \t]*/.exec(raw)[0];
    if (lead.includes("\t")) {
      problems.push(`第 ${lineNo} 行缩进含制表符`);
      continue;
    }
    const indent = lead.length;
    if (indent % 2 !== 0) problems.push(`第 ${lineNo} 行缩进 ${indent} 空格（应为 2 的倍数）`);

    const body = raw.slice(indent);
    const isItem = body === "-" || body.startsWith("- ");
    const content = isItem ? (body === "-" ? "" : body.slice(2).trim()) : body;

    while (stack.length > 1 && stack[stack.length - 1].indent >= indent) stack.pop();
    const parent = stack[stack.length - 1];

    if (isItem) {
      const item = { type: "item", indent, line: lineNo, fields: {}, children: [] };
      parent.children.push(item);
      if (content.startsWith("{")) {
        try {
          item.fields = parseFlowMap(content);
        } catch {
          problems.push(`第 ${lineNo} 行 flow 映射无法解析`);
        }
      } else if (content) {
        const kv = splitKey(content);
        if (!kv) {
          problems.push(`第 ${lineNo} 行列表项无法解析: ${content.slice(0, 40)}`);
        } else {
          const node = { type: "key", key: kv.key, value: kv.value, indent: indent + 2, line: lineNo, children: [] };
          item.children.push(node);
          stack.push(item);
          if (kv.value === "" || /^[|>][-+]?$/.test(kv.value)) {
            if (/^[|>]/.test(kv.value)) blockIndent = node.indent;
            stack.push(node);
          }
          continue;
        }
      }
      stack.push(item);
      continue;
    }

    const kv = splitKey(body);
    if (!kv) {
      problems.push(`第 ${lineNo} 行无法解析: ${body.slice(0, 40)}`);
      continue;
    }
    const node = { type: "key", key: kv.key, value: kv.value, indent, line: lineNo, children: [] };
    parent.children.push(node);
    if (kv.value === "" || /^[|>][-+]?$/.test(kv.value)) {
      if (/^[|>]/.test(kv.value)) blockIndent = indent;
      stack.push(node);
    }
  }

  return { root, problems };
}

const keyChild = (node, key) =>
  node && Array.isArray(node.children) ? node.children.find((c) => c.type === "key" && c.key === key) : undefined;

function itemField(item, key) {
  if (item.fields && Object.prototype.hasOwnProperty.call(item.fields, key)) return item.fields[key];
  const node = keyChild(item, key);
  return node ? unquote(node.value) : undefined;
}

// 一个 item 的 config 节点：block 形式返回 key 节点，flow 形式返回普通对象。
function configOf(item) {
  if (item.fields && item.fields.config && typeof item.fields.config === "object") return item.fields.config;
  return keyChild(item, "config");
}

function valueOf(config, key) {
  if (!config) return undefined;
  if (config.type === "key") {
    const node = keyChild(config, key);
    return node ? unquote(node.value) : undefined;
  }
  return Object.prototype.hasOwnProperty.call(config, key) ? config[key] : undefined;
}

// 只把「插件行」收进来：顶层行、group 的 config 下、config.plugins 下；
// criteria 等普通数据数组不算（其父键不是 config/plugins）。
function collectRows(node, underKey = null, out = []) {
  for (const child of node.children) {
    if (child.type === "item") {
      if (node.type === "root" || underKey === "config" || underKey === "plugins") out.push(child);
      collectRows(child, null, out);
    } else if (child.type === "key") {
      collectRows(child, child.key, out);
    }
  }
  return out;
}

// ---------------------------------------------------------- 1. 清单元数据

const pkgRes = readJson(join(ROOT, "package.json"));
const pkg = pkgRes.value || {};
if (pkgRes.error) fail("package.json", `无法解析: ${pkgRes.error.message}`);

if (pkgRes.value) {
  const metadataProblems = [];
  if (pkg.name !== "dsh-ultramath") metadataProblems.push(`name 应为 dsh-ultramath（实际 ${pkg.name}）`);
  if (pkg.main !== "lib/index.js") metadataProblems.push(`main 应为 lib/index.js（实际 ${pkg.main}）`);
  if (pkg.types !== "lib/index.d.ts") metadataProblems.push(`types 应为 lib/index.d.ts（实际 ${pkg.types}）`);
  if (pkg.dsh?.bundle?.patch !== "./cordis.patch.yml") {
    metadataProblems.push(`dsh.bundle.patch 应为 ./cordis.patch.yml（实际 ${pkg.dsh?.bundle?.patch}）`);
  }
  if (pkg.publishConfig?.access !== "public") metadataProblems.push("publishConfig.access 应为 public");
  if (!pkg.repository?.url) metadataProblems.push("repository.url 缺失");
  if (pkg.icon !== "./icon.svg") metadataProblems.push(`icon 应为 ./icon.svg（实际 ${pkg.icon}）`);
  if (metadataProblems.length) fail("package.json 元数据", metadataProblems.join("；"));
  else ok("package.json 元数据", `v${pkg.version} / main / bundle patch / icon / publish 配置`);

  // npm scripts 必须指向真实存在的入口文件（prepack/check 会跑它们）。
  const scriptExpectations = [
    ["test", "scripts/test-lib.mjs"],
    ["build:patch", "scripts/build-cordis-patch.mjs"],
    ["check:host", "scripts/check-host-contract.mjs"],
  ];
  const scriptProblems = [];
  for (const [name, file] of scriptExpectations) {
    const command = pkg.scripts?.[name];
    if (typeof command !== "string" || !command.trim()) scriptProblems.push(`缺 scripts.${name}`);
    else if (!command.includes(file)) scriptProblems.push(`scripts.${name} 未引用 ${file}`);
    if (!existsSync(join(ROOT, file))) scriptProblems.push(`入口文件 ${file} 不存在`);
  }
  if (scriptProblems.length) fail("npm scripts", scriptProblems.join("；"));
  else ok("npm scripts", "test / build:patch / check:host 均指向真实入口");
}

const pluginRes = readJson(join(ROOT, "dsh.plugin.json"));
const plugin = pluginRes.value || {};
if (pluginRes.error) fail("dsh.plugin.json", `无法解析: ${pluginRes.error.message}`);

if (pluginRes.value) {
  const missing = ["id", "version", "kind", "engines", "contributes"].filter((key) => {
    const value = plugin[key];
    return value === undefined || value === null || (typeof value === "string" && !value.trim());
  });
  if (missing.length) fail("dsh.plugin.json 必填字段", `缺 ${missing.join(", ")}`);
  else ok("dsh.plugin.json 必填字段", "id/version/kind/engines/contributes 齐全");

  if (plugin.id && pkg.name && plugin.id !== pkg.name) {
    fail("plugin id 一致性", `dsh.plugin.json.id=${plugin.id} 与 package.json.name=${pkg.name} 不一致`);
  } else if (plugin.id) {
    ok("plugin id 一致性", plugin.id);
  }

  const engine = plugin.engines?.dsh;
  if (typeof engine !== "string" || !engine.trim()) {
    fail("engines.dsh 版本约束", "engines.dsh 缺失或不是字符串");
  } else {
    const m = /^(?:>=|\^|~)?\s*(\d+)\.(\d+)(?:\.(\d+))?/.exec(engine.trim());
    if (!m) fail("engines.dsh 版本约束", `无法解析 "${engine}"`);
    else if (Number(m[1]) === 0 && Number(m[2]) < 2) {
      fail("engines.dsh 版本约束", `"${engine}" 过低，必须 >=0.2.0（宿主 DSH 0.2.2-rc.3）`);
    } else ok("engines.dsh 版本约束", engine);
  }

  if (plugin.contributes && typeof plugin.contributes === "object") {
    const skills = plugin.contributes.skills;
    if (!Array.isArray(skills) || !skills.includes("ultramath")) {
      fail("contributes.skills", "必须包含 ultramath");
    } else ok("contributes.skills", skills.join(", "));
  }
}

if (pkg.version && plugin.version) {
  if (pkg.version !== plugin.version) {
    fail("版本一致性", `package.json=${pkg.version} 与 dsh.plugin.json=${plugin.version} 不一致`);
  } else ok("版本一致性", `package.json = dsh.plugin.json = ${pkg.version}`);
}

// 技能树审计清单的唯一事实来源在 lib/index.js：这里与 --pack 都直接读它，
// 避免"清单在两处各写一份、改了一处忘另一处"。
const libIndexText = existsSync(join(ROOT, "lib", "index.js")) ? readFileSync(join(ROOT, "lib", "index.js"), "utf8") : "";
const requiredListMatch = /export const REQUIRED_SKILL_FILES = \[([\s\S]*?)\];/.exec(libIndexText);
const requiredSkillFiles = requiredListMatch
  ? [...requiredListMatch[1].matchAll(/"([^"]+)"/g)].map((match) => match[1])
  : null;

// ------------------------------------------- 1b. package-lock 一致性（P0）
// npm ci / 发布直接用 lock 里的解析结果：根版本、peer 范围、实际安装的 cordis 版本，
// 任一与 package.json 漂移都会让 CI 与本地不一致，必须在发布前拦住。

function parseVersion(text) {
  const match = /^v?(\d+)\.(\d+)\.(\d+)/.exec(String(text || "").trim());
  return match ? [Number(match[1]), Number(match[2]), Number(match[3])] : null;
}

function compareVersion(a, b) {
  for (let i = 0; i < 3; i += 1) {
    if (a[i] !== b[i]) return a[i] < b[i] ? -1 : 1;
  }
  return 0;
}

// 只覆盖本仓库用到的范围语法：= / > / >= / < / <= / ~ / ^ 与 `||`。
function satisfiesRange(versionText, rangeText) {
  const version = parseVersion(versionText);
  if (!version) return false;
  return String(rangeText || "")
    .split("||")
    .some((clause) => {
      const text = clause.trim().replace(/\s+/g, " ");
      if (!text) return true;
      const match = /^(>=|<=|>|<|=|\^|~)?\s*(.+)$/.exec(text);
      if (!match) return false;
      const op = match[1] || "=";
      const target = parseVersion(match[2]);
      if (!target) return false;
      const cmp = compareVersion(version, target);
      if (op === "=") return cmp === 0;
      if (op === ">") return cmp > 0;
      if (op === ">=") return cmp >= 0;
      if (op === "<") return cmp < 0;
      if (op === "<=") return cmp <= 0;
      if (op === "~") return cmp >= 0 && version[0] === target[0] && version[1] === target[1];
      if (op === "^") {
        if (cmp < 0) return false;
        if (target[0] > 0) return version[0] === target[0];
        if (target[1] > 0) return version[0] === 0 && version[1] === target[1];
        return version[0] === 0 && version[1] === 0 && version[2] === target[2];
      }
      return false;
    });
}

const lockRes = readJson(join(ROOT, "package-lock.json"));
if (lockRes.error) {
  fail("package-lock.json", `无法解析: ${lockRes.error.message}`);
} else {
  const lock = lockRes.value || {};
  const lockRoot = lock.packages?.[""] || {};

  if (lockRoot.version !== pkg.version) {
    fail(
      "lock 根版本",
      `package-lock.json=${lockRoot.version || "缺失"} 与 package.json=${pkg.version || "缺失"} 不一致`,
    );
  } else ok("lock 根版本", pkg.version);

  const peerPairs = (obj) =>
    Object.keys(obj || {})
      .sort()
      .map((key) => `${key}@${obj[key]}`);
  const pkgPeers = peerPairs(pkg.peerDependencies);
  const lockPeers = peerPairs(lockRoot.peerDependencies);
  if (pkgPeers.join("|") !== lockPeers.join("|")) {
    fail(
      "lock peerDependencies",
      `根 peerDependencies 不一致：package.json=[${pkgPeers.join(", ") || "无"}]，package-lock=[${lockPeers.join(", ") || "无"}]`,
    );
  } else ok("lock peerDependencies", pkgPeers.join(", ") || "（无）");

  const cordisRange = pkg.peerDependencies?.["@deepseek-ai/cordis"];
  const cordisEntry = lock.packages?.["node_modules/@deepseek-ai/cordis"];
  if (!cordisRange) {
    fail("lock @deepseek-ai/cordis", "package.json.peerDependencies 缺 @deepseek-ai/cordis");
  } else if (!cordisEntry || !cordisEntry.version) {
    fail("lock @deepseek-ai/cordis", "package-lock.json 缺 node_modules/@deepseek-ai/cordis 的 version");
  } else if (!satisfiesRange(cordisEntry.version, cordisRange)) {
    fail(
      "lock @deepseek-ai/cordis",
      `lock 内 ${cordisEntry.version} 不满足 package.json 范围 ${cordisRange}`,
    );
  } else ok("lock @deepseek-ai/cordis", `${cordisEntry.version} 满足 ${cordisRange}`);
}

// ------------------------------------------------------------ 2. 语法检查

/**
 * spawnSync 的安全包装：部分受限沙箱里 piped stdio 会 EPERM（禁止子进程建管道）。
 * 这时改用临时文件承接 stdout/stderr 重试——不是管道，可以在同一沙箱内跑完；
 * 只有文件方案也失败时才把 error 返回给调用方，由调用方报 SKIP（环境不可用）。
 */
function runCaptured(command, args, options = {}) {
  const opts = { encoding: "utf8", timeout: 60000, windowsHide: true, ...options };
  let result = spawnSync(command, args, opts);
  if (!result.error || result.error.code !== "EPERM") return result;

  const stamp = `${process.pid}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
  const stdoutFile = join(tmpdir(), `dsh-um-validate-${stamp}.out`);
  const stderrFile = join(tmpdir(), `dsh-um-validate-${stamp}.err`);
  let outFd;
  let errFd;
  try {
    outFd = openSync(stdoutFile, "w");
    errFd = openSync(stderrFile, "w");
    const retried = spawnSync(command, args, { ...opts, stdio: ["ignore", outFd, errFd] });
    retried.stdout = readTextIfExists(stdoutFile);
    retried.stderr = readTextIfExists(stderrFile);
    result = retried;
  } finally {
    if (outFd !== undefined) closeSync(outFd);
    if (errFd !== undefined) closeSync(errFd);
    try {
      unlinkSync(stdoutFile);
    } catch {
      /* 临时文件可能未创建 */
    }
    try {
      unlinkSync(stderrFile);
    } catch {
      /* 临时文件可能未创建 */
    }
  }
  return result;
}

function readTextIfExists(file) {
  try {
    return readFileSync(file, "utf8");
  } catch {
    return "";
  }
}

function checkSyntax(file) {
  const label = rel(file);
  const result = runCaptured(process.execPath, ["--check", file], { timeout: 30000 });
  if (result.error) {
    const code = result.error.code || result.error.message;
    skip(`语法 ${label}`, `无法启动 node --check（${code}），按环境不可用处理，未当作语法错误`);
    return;
  }
  const stderr = firstLines(result.stderr, 3);
  if (result.status !== 0) {
    fail(`语法 ${label}`, `node --check 退出码 ${result.status}${stderr ? `；stderr: ${stderr}` : ""}`);
    return;
  }
  ok(`语法 ${label}`);
}

const syntaxTargets = [join(ROOT, "lib", "index.js")];
if (existsSync(join(ROOT, "scripts"))) {
  for (const entry of readdirSync(join(ROOT, "scripts"))) {
    if (entry.endsWith(".mjs")) syntaxTargets.push(join(ROOT, "scripts", entry));
  }
}
for (const file of syntaxTargets) {
  if (!existsSync(file)) fail("语法检查", `文件不存在: ${rel(file)}`);
  else checkSyntax(file);
}

// ------------------------------------- 3. cordis.patch.yml 生成物与源一致

const buildScript = join(ROOT, "scripts", "build-cordis-patch.mjs");
if (!existsSync(buildScript)) {
  skip("cordis.patch.yml 生成物一致性", "scripts/build-cordis-patch.mjs 尚未落地，无法校验生成物与源一致");
} else {
  const result = runCaptured(process.execPath, [buildScript, "--check"], { cwd: ROOT, timeout: 60000 });
  if (result.error) {
    skip("cordis.patch.yml 生成物一致性", `无法运行生成器（${result.error.code || result.error.message}）`);
  } else if (result.status !== 0) {
    const detail = firstLines(result.stderr, 3) || firstLines(result.stdout, 3) || `退出码 ${result.status}`;
    fail("cordis.patch.yml 生成物一致性", `build-cordis-patch.mjs --check 失败：${detail}`);
  } else {
    ok("cordis.patch.yml 生成物一致性", "与 presets 源一致");
  }
}

// -------------------------------------------- 4. cordis.patch.yml 结构检查

function presetDirs() {
  if (!existsSync(PRESETS_DIR)) return [];
  return readdirSync(PRESETS_DIR, { withFileTypes: true })
    .filter((entry) => entry.isDirectory() && entry.name !== "_common")
    .map((entry) => entry.name)
    .sort();
}

const presetIds = presetDirs();

const patchPath = join(ROOT, "cordis.patch.yml");
if (!existsSync(patchPath)) {
  fail("cordis.patch.yml 结构", "文件不存在");
} else {
  const patchText = readFileSync(patchPath, "utf8");
  const firstEffective = patchText
    .split(/\r?\n/)
    .find((line) => line.trim() !== "" && !line.trim().startsWith("#"));
  if (firstEffective !== "- insert:") {
    fail("cordis.patch.yml 结构", `首个有效行必须是 "- insert:"（实际 "${firstEffective ?? ""}"）`);
  } else ok("cordis.patch.yml 结构", "首行为 - insert:");

  const doc = parseYaml(patchText);
  if (doc.problems.length) {
    fail("cordis.patch.yml 结构", `YAML 格式问题：${doc.problems.slice(0, 3).join("；")}`);
  }
  const topItems = doc.root.children.filter((c) => c.type === "item");
  if (topItems.length !== 1) {
    fail("cordis.patch.yml 结构", `顶层应恰好 1 个 insert 行，实际 ${topItems.length} 个`);
  } else {
    const insertKey = keyChild(topItems[0], "insert");
    if (!insertKey) {
      fail("cordis.patch.yml 结构", "insert 行下没有 insert: 键");
    } else {
      const rows = insertKey.children.filter((c) => c.type === "item");
      const ultraRows = rows.filter((row) => itemField(row, "id") === "ultramath");
      const presetRows = rows.filter((row) => itemField(row, "name") === PRESET_PLUGIN);

      if (ultraRows.length !== 1) {
        fail("cordis.patch.yml ultramath 行", `应恰好 1 个 id=ultramath 行，实际 ${ultraRows.length} 个`);
      } else if (itemField(ultraRows[0], "name") !== "dsh-ultramath") {
        fail("cordis.patch.yml ultramath 行", `name 应为 dsh-ultramath（实际 ${itemField(ultraRows[0], "name")}）`);
      } else ok("cordis.patch.yml ultramath 行", "id=ultramath / name=dsh-ultramath");

      if (presetRows.length !== 5) {
        fail("cordis.patch.yml preset 行数", `应恰好 5 个 ${PRESET_PLUGIN} 行，实际 ${presetRows.length} 个`);
      } else ok("cordis.patch.yml preset 行数", "5 个");

      const rowProblems = [];
      const coveredIds = [];
      for (const row of presetRows) {
        const rowId = itemField(row, "id");
        const m = /^preset-(.+)$/.exec(String(rowId || ""));
        if (!m) {
          rowProblems.push(`id "${rowId}" 不是 preset-<pid>`);
          continue;
        }
        const pid = m[1];
        coveredIds.push(pid);
        const config = configOf(row);
        const configId = valueOf(config, "id");
        if (configId !== pid) rowProblems.push(`${rowId} 的 config.id="${configId}" 与 id 不一致`);
        const plugins = config && config.type === "key" ? keyChild(config, "plugins") : undefined;
        if (!plugins || plugins.children.filter((c) => c.type === "item").length === 0) {
          rowProblems.push(`${rowId} 的 config.plugins 为空`);
        }
      }
      if (rowProblems.length) fail("cordis.patch.yml preset 行内容", rowProblems.slice(0, 5).join("；"));
      else if (presetRows.length) ok("cordis.patch.yml preset 行内容", "config.id 与 id 一致、plugins 非空");

      if (rows.length !== 1 + 5) {
        fail("cordis.patch.yml 行集合", `insert 下应只有 1 个 ultramath + 5 个 preset 行，实际 ${rows.length} 行`);
      }

      const expected = new Set(presetIds);
      const actual = new Set(coveredIds);
      const missing = [...expected].filter((pid) => !actual.has(pid));
      const extra = [...actual].filter((pid) => !expected.has(pid));
      if (missing.length || extra.length) {
        fail(
          "cordis.patch.yml 预设集合",
          `${missing.length ? `缺少 [${missing.join(", ")}]` : ""}${missing.length && extra.length ? "；" : ""}${
            extra.length ? `多了 [${extra.join(", ")}]` : ""
          }（presets/ 目录: ${presetIds.join(", ") || "无"}）`,
        );
      } else ok("cordis.patch.yml 预设集合", `与 presets/ 一致: ${presetIds.join(", ")}`);
    }
  }
}

if (presetIds.length !== 5) {
  fail("presets 目录", `应恰好 5 个预设目录（不含 _common），实际 ${presetIds.length} 个：${presetIds.join(", ")}`);
} else ok("presets 目录", presetIds.join(", "));

// ------------------------------------- 5. presets 结构与 persona prefix 检查

function checkAgentFile(file, label, { requirePersona }) {
  if (!existsSync(file)) {
    fail(`预设结构 ${label}`, "文件不存在");
    return;
  }
  const doc = parseYaml(readFileSync(file, "utf8"));
  if (doc.problems.length) {
    fail(`预设结构 ${label}`, `YAML 格式问题：${doc.problems.slice(0, 3).join("；")}`);
  }
  const rows = collectRows(doc.root);
  if (rows.length === 0) {
    fail(`预设结构 ${label}`, "没有任何插件行");
    return;
  }

  const ids = new Map();
  const problems = [];
  for (const row of rows) {
    const id = itemField(row, "id");
    const name = itemField(row, "name");
    if (!id) problems.push(`第 ${row.line} 行缺 id`);
    if (!name) problems.push(`第 ${row.line} 行缺 name`);
    else if (!/^(@deepseek-ai\/|cordis:)/.test(name)) {
      problems.push(`第 ${row.line} 行 name="${name}" 不是 @deepseek-ai/ 或 cordis: 前缀`);
    }
    if (id) {
      if (ids.has(id)) problems.push(`id "${id}" 重复（第 ${ids.get(id)} 行与第 ${row.line} 行）`);
      else ids.set(id, row.line);
    }
  }
  if (problems.length) fail(`预设结构 ${label}`, problems.slice(0, 4).join("；"));
  else ok(`预设结构 ${label}`, `${rows.length} 行，id/name 合法且不重复`);

  if (!requirePersona) return;
  const personas = rows.filter((row) => itemField(row, "name") === PERSONA_PLUGIN);
  if (personas.length !== 1) {
    fail(`persona 配置 ${label}`, `应有且仅 1 个 ${PERSONA_PLUGIN} 行，实际 ${personas.length} 个`);
    return;
  }
  const config = configOf(personas[0]);
  const prefix = valueOf(config, "prefix");
  const text = valueOf(config, "text");
  if (prefix === undefined) {
    fail(`persona 配置 ${label}`, "缺少 prefix 字段（dsh-persona 只接受 prefix/suffix，不能用 text）");
  } else if (text !== undefined) {
    fail(`persona 配置 ${label}`, "出现 text 字段（历史 bug 回归：dsh-persona 的 Config 没有 text）");
  } else {
    ok(`persona 配置 ${label}`, "使用 prefix 且无 text");
  }
}

for (const pid of presetIds) {
  const presetFile = join(PRESETS_DIR, pid, "preset.yml");
  const label = `presets/${pid}/preset.yml`;
  if (!existsSync(presetFile)) {
    fail("preset.yml", `${label} 不存在`);
  } else {
    const doc = parseYaml(readFileSync(presetFile, "utf8"));
    const read = (key) => {
      const node = keyChild(doc.root, key);
      return node ? node.value : undefined;
    };
    const problems = [];
    if (read("id") !== pid) problems.push(`id 应为 ${pid}（实际 ${read("id")}）`);
    if (!read("name")) problems.push("缺 name");
    if (!read("description")) problems.push("缺 description");
    if (!/^\d+$/.test(String(read("order") ?? ""))) problems.push(`order 必须是数字（实际 ${read("order")}）`);
    if (doc.problems.length) problems.push(...doc.problems.slice(0, 2));
    if (problems.length) fail("preset.yml", `${label}：${problems.join("；")}`);
    else ok("preset.yml", label);
  }
  checkAgentFile(join(PRESETS_DIR, pid, "agent.cordis.yml"), `presets/${pid}/agent.cordis.yml`, {
    requirePersona: true,
  });
}
checkAgentFile(join(PRESETS_DIR, "_common", "agent.cordis.yml"), "presets/_common/agent.cordis.yml", {
  requirePersona: false,
});

// 随包版本载体：values/thresholds.json 与 5 个 preset.yml 的 version 必须与包版本一致。
// 它们曾连续几个版本停在旧号（无人校验），模型看到"thresholds 0.7.0"会以为在跑旧规则。
{
  const carriers = [];
  const thresholdsVersion = (readJson(join(ROOT, "values", "thresholds.json")).value || {}).version;
  carriers.push(["values/thresholds.json", thresholdsVersion]);
  for (const pid of presetIds) {
    const file = join(PRESETS_DIR, pid, "preset.yml");
    const match = existsSync(file) ? /^version:\s*(\S+)\s*$/m.exec(readFileSync(file, "utf8")) : null;
    carriers.push([`presets/${pid}/preset.yml`, match ? match[1] : undefined]);
  }
  const drifted = carriers.filter(([, version]) => version !== pkg.version);
  if (drifted.length) {
    fail("随包版本载体", `与 package.json=${pkg.version} 不一致：${drifted.map(([file, version]) => `${file}=${version ?? "缺失"}`).join(", ")}`);
  } else {
    ok("随包版本载体", `thresholds.json 与 ${presetIds.length} 个 preset.yml 均为 ${pkg.version}`);
  }
}

// ------------------------------------------------------- 6. 模型库与索引

// skills/模型库 当前为 M01–M43 连续编号；增删技能时同步这个下限与 CHANGELOG。
const MODEL_LIBRARY_MIN = 43;

const skillsRoot = join(ROOT, "skills");
const libraryDir = join(skillsRoot, "模型库");
const libraryFiles = existsSync(libraryDir)
  ? readdirSync(libraryDir).filter((name) => name.endsWith(".md")).sort()
  : [];
const skillDocs = libraryFiles.filter((name) => name !== "触发词索引.md");
// 下划线开头的是模板/草稿（如 _模板.md），不计入技能数与索引覆盖率。
const indexableDocs = skillDocs.filter((name) => !name.startsWith("_"));

if (!existsSync(libraryDir)) {
  fail("模型库", "skills/模型库/ 不存在");
} else if (indexableDocs.length < MODEL_LIBRARY_MIN) {
  fail("模型库", `模型库文档不足 ${MODEL_LIBRARY_MIN} 篇（实际 ${indexableDocs.length} 篇）`);
} else ok("模型库", `${indexableDocs.length} 篇技能 + 触发词索引`);

const frontmatterProblems = [];
const codeOwners = new Map();
for (const name of skillDocs) {
  const text = readFileSync(join(libraryDir, name), "utf8").replace(/\r\n/g, "\n");
  if (!text.startsWith("---\n")) {
    frontmatterProblems.push(`${name} 缺 frontmatter`);
    continue;
  }
  const end = text.indexOf("\n---", 4);
  const frontmatter = end === -1 ? "" : text.slice(4, end);
  if (!/^name:\s*\S/m.test(frontmatter)) frontmatterProblems.push(`${name} frontmatter 缺 name`);
  if (!/^description:\s*\S/m.test(frontmatter)) frontmatterProblems.push(`${name} frontmatter 缺 description`);
  // 稳定编号 M01…：论文与 persona 靠编号引用模型库，缺号或重号都会让引用失去指向。
  // 下划线开头的是维护模板（_模板.md），不参与编号。
  if (name.startsWith("_")) continue;
  const codeMatch = /^code:\s*(M\d{2})\s*$/m.exec(frontmatter);
  if (!codeMatch) {
    frontmatterProblems.push(`${name} frontmatter 缺 code（M01 起的稳定编号）`);
  } else if (codeOwners.has(codeMatch[1])) {
    frontmatterProblems.push(`编号 ${codeMatch[1]} 重复：${codeOwners.get(codeMatch[1])} 与 ${name}`);
  } else {
    codeOwners.set(codeMatch[1], name);
  }
}
// 编号必须从 M01 连续排到 M{N}：缺号说明技能被删而引用没清，跳号说明新增时编号断档。
const codeNumbers = [...codeOwners.keys()]
  .map((code) => Number(code.slice(1)))
  .sort((a, b) => a - b);
const codeGap = codeNumbers.find((number, index) => number !== index + 1);
if (codeNumbers.length && codeGap !== undefined) {
  frontmatterProblems.push(`编号不连续：M${String(codeGap).padStart(2, "0")} 之前缺号（共 ${codeNumbers.length} 个编号）`);
}
if (frontmatterProblems.length) fail("模型库 frontmatter", frontmatterProblems.slice(0, 5).join("；"));
else if (skillDocs.length) {
  ok("模型库 frontmatter", `每篇均有 name/description/code，编号 ${codeOwners.size} 个不重复且 M01 起连续`);
}

const indexFile = join(libraryDir, "触发词索引.md");
if (!existsSync(indexFile)) {
  fail("触发词索引", "skills/模型库/触发词索引.md 不存在");
} else {
  const text = readFileSync(indexFile, "utf8");
  if (/\.claude\/skills\//.test(text)) {
    fail("触发词索引", "仍引用旧路径 .claude/skills/（应写 模型库/xxx.md 或裸文件名）");
  } else {
    const tokens = [...text.matchAll(/[^\s|`()（）\[\]"'<>]+\.md/g)].map((m) => m[0]);
    const dead = [];
    const seen = new Set();
    for (const token of tokens) {
      const base = token.replace(/\\/g, "/").split("/").pop();
      if (!base || base === "触发词索引.md") continue;
      // `模型库/xxx.md` 是索引开头“路径写法”的示例占位符，不是真实引用。
      if (base === "xxx.md") continue;
      seen.add(base);
      if (!existsSync(join(libraryDir, base))) dead.push(token);
    }
    // 覆盖率：模型库里每篇技能都必须在索引中出现，否则新技能不可被发现。
    const uncovered = indexableDocs.filter((name) => !seen.has(name));
    if (dead.length) {
      fail("触发词索引", `引用不存在的技能文件：${[...new Set(dead)].slice(0, 5).join(", ")}`);
    } else if (uncovered.length) {
      fail("触发词索引", `以下技能未被索引覆盖：${uncovered.slice(0, 5).join(", ")}`);
    } else {
      ok("触发词索引", `引用 ${seen.size} 个技能文件，全部存在且覆盖 ${indexableDocs.length} 篇`);
    }
  }
}

// ---------------------------------------------------------- 7. 根 SKILL.md

function checkSkillMarkdown(text) {
  const problems = [];
  const normalized = String(text || "").replace(/\r\n/g, "\n");
  if (!normalized.startsWith("---\n")) {
    problems.push("缺少 YAML frontmatter（需以 --- 开头）");
  } else {
    const end = normalized.indexOf("\n---", 4);
    const frontmatter = end === -1 ? "" : normalized.slice(4, end);
    if (!/^name:\s*ultramath\s*$/m.test(frontmatter)) problems.push('frontmatter 需含 "name: ultramath"');
    if (!/^description:\s*\S/m.test(frontmatter)) problems.push("frontmatter 缺 description");
  }
  if (!normalized.includes("SKILL_ROOT")) problems.push("缺 SKILL_ROOT 目录契约");
  if (!normalized.includes("模型库")) problems.push("缺 模型库 引用");
  return problems;
}

const rootSkill = join(ROOT, "SKILL.md");
if (!existsSync(rootSkill)) {
  fail("SKILL.md", "文件不存在");
} else {
  const problems = checkSkillMarkdown(readFileSync(rootSkill, "utf8"));
  if (problems.length) fail("SKILL.md", problems.join("；"));
  else ok("SKILL.md", "frontmatter + SKILL_ROOT + 模型库 契约");
}

// ------------------------------------------- 7b. $SKILL_ROOT 引用必须落在技能树里
// 技能树只带 SKILL.md + 模型库/ + templates/ + values/ + scripts/check_*.py + scripts/verify_sources.py + scripts/review_loop/。
// 指南里的 $SKILL_ROOT/<path> 若指向布局之外（benchmarks/、docs/、scripts/bench_apmcm.py…），
// 模型运行期必然报"文件不存在"。scripts/tests/test_skill_tree_contract.py 有同口径的更严格版本
// （含目录引用与占位前缀），这里覆盖发布前（无 Python 环境）也能跑的那一部分。

function resolvesInSkillTree(ref) {
  const clean = ref.replace(/\\/g, "/").replace(/\/+$/, "");
  const head = clean.split("/")[0];
  const toRepo = (repoPath) => join(ROOT, ...repoPath.split("/"));
  let target = null;
  if (head === "SKILL.md") target = toRepo(clean);
  else if (head === "模型库") target = toRepo(`skills/${clean}`);
  else if (head === "templates" || head === "values") target = toRepo(clean);
  else if (head === "scripts") {
    const parts = clean.split("/");
    if (parts.length === 2 && /^check_[A-Za-z0-9_-]+\.py$/.test(parts[1])) target = toRepo(clean);
    else if (clean === "scripts/verify_sources.py") target = toRepo(clean);
    else if (parts.length > 2 && parts[1] === "review_loop") target = toRepo(clean);
  }
  return target !== null && existsSync(target);
}

{
  const guidance = walkFiles(ROOT).filter(
    (file) =>
      /^(SKILL\.md|README\.md|AGENTS\.md)$/.test(file) ||
      /^presets\/.*\.yml$/.test(file) ||
      /^templates\/.*\.(md|tex|py)$/.test(file) ||
      /^skills\/.*\.md$/.test(file) ||
      /^docs\/[^/]+\.md$/.test(file) ||
      /^benchmarks\/.*\.(md|json)$/.test(file),
  );
  const token = /SKILL_ROOT\}?\/([^\s`"'|，。；、）)】》«»（(]+)/g;
  const dangling = [];
  for (const file of guidance) {
    readFileSync(join(ROOT, file), "utf8")
      .split(/\r?\n/)
      .forEach((line, index) => {
        for (const match of line.matchAll(token)) {
          const ref = match[1];
          // 目录引用与带占位符（<x>、{x}、…、*）的写法交给 Python 侧契约测试；这里只判确定的文件引用。
          if (ref.endsWith("/") || /[<{…*]/.test(ref)) continue;
          if (!resolvesInSkillTree(ref)) dangling.push(`${file}:${index + 1} → ${ref}`);
        }
      });
  }
  if (dangling.length) {
    fail("$SKILL_ROOT 引用", `以下引用在同步后的技能树里不存在：${dangling.slice(0, 5).join("；")}${dangling.length > 5 ? ` 等 ${dangling.length} 处` : ""}`);
  } else {
    ok("$SKILL_ROOT 引用", `${guidance.length} 个指南文件中的文件引用均可解析`);
  }
}

// ----------------------------------------------------------- 8. 根文件存在

if (!requiredSkillFiles) fail("必需文件", "无法从 lib/index.js 解析 REQUIRED_SKILL_FILES（审计清单）");
const requiredRootFiles = [
  ...new Set([
    "package.json",
    "dsh.plugin.json",
    "cordis.patch.yml",
    "SKILL.md",
    "README.md",
    "CHANGELOG.md",
    "LICENSE",
    "lib/index.js",
    "lib/index.d.ts",
    "templates/论文/论文.tex",
    // 技能树审计清单整体纳入：仓库里缺任何一项，npm 包启动时就会被 auditSkillTree 拒绝落位。
    ...(requiredSkillFiles ?? ["scripts/review_loop/engine.py"]),
  ]),
];
const missingRootFiles = requiredRootFiles.filter((file) => !existsSync(join(ROOT, file)));
if (missingRootFiles.length) fail("必需文件", `缺少 ${missingRootFiles.join(", ")}`);
else ok("必需文件", `${requiredRootFiles.length} 个入口/审计清单文件齐全`);

// ------------------------------------------------------ 9. locale 与 icon

// 每个 locale 的 meta.detail 文档与图片：既做单行图片校验，也要进 files / --pack 清单。
const detailDocs = [];
const detailImages = [];

// 相对包根的 posix 路径归一化；越出包根返回 null。
function normalizeRel(file) {
  const parts = [];
  for (const part of String(file).replace(/\\/g, "/").split("/")) {
    if (!part || part === ".") continue;
    if (part === "..") {
      if (!parts.length) return null;
      parts.pop();
    } else parts.push(part);
  }
  return parts.length ? parts.join("/") : null;
}

// DSH 内置中文的语言 id 是 zh（不是 zh-CN），所以要求 en.json + zh.json。
for (const lang of ["en", "zh"]) {
  const file = join(ROOT, "locale", `${lang}.json`);
  if (!existsSync(file)) {
    fail(`locale ${lang}`, `文件不存在: locale/${lang}.json`);
    continue;
  }
  const result = readJson(file);
  if (result.error) {
    fail(`locale ${lang}`, `JSON 解析失败: ${result.error.message}`);
    continue;
  }
  const meta = result.value && result.value.meta;
  const missing = ["title", "description"].filter(
    (key) => !meta || typeof meta[key] !== "string" || !meta[key].trim(),
  );
  if (missing.length) fail(`locale ${lang}`, `缺 meta.${missing.join(" / meta.")}`);
  else ok(`locale ${lang}`, "meta.title / meta.description 就位");

  // meta.detail 由详情页读取：必须是包内真实存在的 .md（相对包根、/ 分隔），且按
  // dsh-doc 约定文档只能包含「恰好一行图片」——功能/用法应写在 meta.description。
  if (meta && meta.detail !== undefined) {
    const detailRel = typeof meta.detail === "string" ? normalizeRel(meta.detail) : null;
    if (!detailRel || !/\.(md|markdown)$/i.test(detailRel)) {
      fail(`locale ${lang}`, `meta.detail 必须是包内 .md 路径（实际 ${JSON.stringify(meta.detail)}）`);
    } else if (!existsSync(join(ROOT, detailRel))) {
      fail(`locale ${lang}`, `meta.detail 指向的文件不存在: ${meta.detail}`);
    } else {
      detailDocs.push(detailRel);
      const lines = readFileSync(join(ROOT, detailRel), "utf8")
        .split(/\r?\n/)
        .map((line) => line.trim())
        .filter(Boolean);
      const imageLine = lines.length === 1 ? /^!\[[^\]]*\]\(([^)\s]+)(?:\s+"[^"]*")?\)$/.exec(lines[0]) : null;
      if (lines.length === 0) {
        fail(`locale ${lang}`, `meta.detail 文档 ${detailRel} 为空，应恰好一行图片`);
      } else if (lines.length > 1) {
        fail(
          `locale ${lang}`,
          `meta.detail 文档 ${detailRel} 有 ${lines.length} 行非空内容，应恰好一行图片（功能/用法写进 meta.description）`,
        );
      } else if (!imageLine) {
        fail(`locale ${lang}`, `meta.detail 文档 ${detailRel} 不是图片行（应形如 ![说明](preview.svg)）`);
      } else if (/^(?:[a-z]+:)?\/\//i.test(imageLine[1]) || imageLine[1].startsWith("data:")) {
        fail(`locale ${lang}`, `meta.detail 图片必须随包分发，不能是远程/内联地址: ${imageLine[1]}`);
      } else {
        const slash = detailRel.lastIndexOf("/");
        const imageRel = normalizeRel(`${slash >= 0 ? detailRel.slice(0, slash + 1) : ""}${imageLine[1]}`);
        const imageAbs = imageRel ? join(ROOT, imageRel) : null;
        if (!imageRel || !imageAbs.startsWith(ROOT + sep) || !existsSync(imageAbs)) {
          fail(`locale ${lang}`, `meta.detail 引用的图片不存在: ${imageLine[1]}`);
        } else if (statSync(imageAbs).size >= DETAIL_IMAGE_LIMIT_BYTES) {
          fail(
            `locale ${lang}`,
            `meta.detail 图片 ${imageRel} 大小 ${statSync(imageAbs).size} 字节，超过 5MiB 上限`,
          );
        } else {
          detailImages.push(imageRel);
          ok(`locale ${lang} detail`, `${detailRel} 恰好一行图片（${imageRel}）`);
        }
      }
    }
  }
}
if (existsSync(join(ROOT, "locale", "zh-CN.json"))) {
  warn("locale/zh-CN.json 存在：DSH 内置中文语言 id 是 zh，zh-CN 不会覆盖内置中文，建议改名 zh.json");
}

const iconFile = join(ROOT, "icon.svg");
if (!existsSync(iconFile)) {
  fail("icon.svg", "文件不存在");
} else {
  const size = statSync(iconFile).size;
  if (size >= ICON_LIMIT_BYTES) fail("icon.svg", `大小 ${size} 字节，超过 256KiB 上限`);
  else ok("icon.svg", `${size} 字节`);
}

// ------------------------------------------------------ 10. package.json files

const rawEntries = Array.isArray(pkg.files) ? pkg.files : null;
if (!rawEntries || rawEntries.length === 0) {
  fail("files 字段", "package.json.files 必须是非空数组");
} else {
  const entries = rawEntries
    .filter((entry) => typeof entry === "string" && entry.trim())
    .map((entry) => entry.replace(/\\/g, "/").replace(/^\.\//, "").replace(/\/+$/, ""));
  const allFiles = walkFiles(ROOT);

  const missingEntries = entries.filter((entry) => !entryMatches(entry, allFiles));
  if (missingEntries.length) {
    fail("files 路径存在性", `以下条目不存在或匹配不到任何文件：${missingEntries.join(", ")}`);
  } else ok("files 路径存在性", `${entries.length} 条均指向真实路径`);

  const redundant = [];
  for (let i = 0; i < entries.length; i += 1) {
    for (let j = i + 1; j < entries.length; j += 1) {
      if (redundantEntries(entries[i], entries[j])) redundant.push(`${entries[i]} ⊃ ${entries[j]}`);
    }
  }
  if (redundant.length) {
    fail("files 冗余条目", `存在互相包含的条目（只留一组）：${redundant.slice(0, 6).join("；")}`);
  } else ok("files 冗余条目", "无互相包含");

  const uncovered = [];
  for (const area of ["lib", "values", "locale", "templates", "skills", "scripts/review_loop"]) {
    const dir = join(ROOT, area);
    if (!existsSync(dir)) {
      uncovered.push(`${area}/（目录不存在）`);
      continue;
    }
    for (const file of walkFiles(dir)) {
      if (!coveredBy(entries, file)) uncovered.push(file);
    }
  }
  const scriptsDir = join(ROOT, "scripts");
  if (existsSync(scriptsDir)) {
    for (const name of readdirSync(scriptsDir)) {
      if (/^check_.*\.py$/.test(name) && !coveredBy(entries, `scripts/${name}`)) uncovered.push(`scripts/${name}`);
    }
  }
  if (uncovered.length) {
    const unique = [...new Set(uncovered)];
    fail(
      "files 覆盖必需资产",
      `未覆盖 lib/values/locale/templates/skills/review_loop/check_*.py 中的：${unique.slice(0, 8).join(", ")}${
        unique.length > 8 ? ` 等 ${unique.length} 项` : ""
      }`,
    );
  } else ok("files 覆盖必需资产", "lib/values/locale/templates/skills/review_loop/check_*.py 全覆盖");

  if (detailDocs.length || detailImages.length) {
    const docsEntry = entries.some((entry) => entry === "docs" || entry === "docs/**");
    const uncoveredDetails = [...detailDocs, ...detailImages].filter((file) => !coveredBy(entries, file));
    if (!docsEntry) {
      fail("files 覆盖 docs", "locale 声明了 meta.detail，package.json.files 必须包含 docs");
    } else if (uncoveredDetails.length) {
      fail("files 覆盖 docs", `detail 文档/图片未被 files 覆盖：${uncoveredDetails.join(", ")}`);
    } else {
      ok("files 覆盖 docs", `docs 覆盖 ${detailDocs.length} 个 detail 文档与 ${detailImages.length} 张图片`);
    }
  }

  const forbidden = [];
  for (const file of allFiles) {
    if (file === "benchmarks/manifest.json") continue;
    // 注：scripts/test-lib.mjs 由发布负责人显式列入 files（随包提供 JS 单测），不在此拦截。
    const isTest =
      /^benchmarks\//.test(file) || /^scripts\/tests\//.test(file) || /\.test\.mjs$/.test(file);
    if (isTest && coveredBy(entries, file)) forbidden.push(file);
  }
  if (forbidden.length) {
    fail("files 排除测试与基准", `以下测试/基准文件被 files 打进包：${forbidden.slice(0, 8).join(", ")}`);
  } else ok("files 排除测试与基准", "未包含测试与 benchmarks");
}

// ------------------------------------------------ 11. 阈值一致性（仅 WARN）

const thresholdsRes = readJson(join(ROOT, "values", "thresholds.json"));
if (thresholdsRes.error) {
  fail("values/thresholds.json", `无法解析: ${thresholdsRes.error.message}`);
} else {
  const thresholds = thresholdsRes.value || {};
  const getPath = (obj, path) =>
    path.reduce((acc, key) => (acc && typeof acc === "object" ? acc[key] : undefined), obj);

  const singleChecks = [
    { n: 85, path: ["blindReview", "awardScore"], label: "盲评国一档" },
    { n: 70, path: ["blindReview", "floor"], label: "盲评单席下限" },
    { n: 20, path: ["blindReview", "spreadRecheck"], label: "同维席间差重评" },
    { n: 300, path: ["figures", "minDpi"], label: "图表 DPI" },
    { n: 2, path: ["compile", "runs"], label: "编译遍数" },
    { n: 0.1, path: ["verify", "passBelow"], label: "验算 PASS 线" },
    { n: 0.3, path: ["verify", "failAbove"], label: "验算 FAIL 线" },
  ];
  // 小数阈值里的 "." 必须转义，否则 0.1 会匹配到 "011""0-1" 这类文本。
  const literal = (n) => String(n).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

  const scanTargets = [];
  if (existsSync(PRESETS_DIR)) {
    for (const file of walkFiles(PRESETS_DIR)) {
      if (file.endsWith(".yml")) scanTargets.push(file);
    }
  }
  scanTargets.push("SKILL.md");

  const MAX_WARN = 30;
  for (const file of scanTargets) {
    const full = join(ROOT, file);
    if (!existsSync(full)) continue;
    const lines = readFileSync(full, "utf8").split(/\r?\n/);
    lines.forEach((line, index) => {
      const hits = [];
      for (const check of singleChecks) {
        if (!new RegExp(`(?<![\\d.])${literal(check.n)}(?![\\d.])`).test(line)) continue;
        const actual = getPath(thresholds, check.path);
        if (actual !== check.n) hits.push(`${check.n}（${check.label}，thresholds.json=${actual}）`);
      }
      if (/(?<![\d.])80(?![\d.])/.test(line)) {
        const figure = getPath(thresholds, ["figures", "minAvgScore"]);
        const taste = getPath(thresholds, ["aiTaste", "minAvgScore"]);
        if (figure !== 80 || taste !== 80) {
          hits.push(`80（图表/AI 味，thresholds.json figures=${figure} / aiTaste=${taste}）`);
        }
      }
      if (hits.length && warnings.length < MAX_WARN) {
        warn(`${file}:${index + 1} 出现 ${hits.join("、")} — ${line.trim().slice(0, 60)}`);
      }
    });
  }

  if (warnings.length === 0) ok("阈值一致性", "presets/ 与 SKILL.md 中阈值数字与 values/thresholds.json 一致");
}

// --------------------------------------------------------------- 12. --pack

function runNpmPack() {
  const packArgs = ["pack", "--dry-run", "--json", "--ignore-scripts", "--no-audit", "--no-fund"];
  const attempts = [];
  const npmExecPath = process.env.npm_execpath;
  const npmOnPath = (() => {
    const probe = runCaptured(process.platform === "win32" ? "where.exe" : "which", ["npm"], { timeout: 15000 });
    return !probe.error && probe.status === 0;
  })();
  const offline = (reason) => ({ ok: true, offline: true, how: `离线清单（npm 不可用：${reason}）` });

  if ((!npmExecPath || !existsSync(npmExecPath)) && !npmOnPath) {
    // 本机可能根本没装 npm（只有独立 node）。这不是打包失败——按 files 自算清单，
    // 但仍标注「离线清单」，避免让人误以为跑过真实 npm pack。
    return offline("npm_execpath 未设置且 PATH 中无 npm");
  }
  attempts.push(npmExecPath && existsSync(npmExecPath) ? "npm_execpath" : "PATH 中的 npm");
  if (npmExecPath && existsSync(npmExecPath)) {
    const result = runCaptured(process.execPath, [npmExecPath, ...packArgs], {
      cwd: ROOT,
      timeout: 120000,
      shell: false,
    });
    if (!result.error && result.status === 0) return { ok: true, stdout: result.stdout, how: "node npm_execpath" };
    attempts.push(
      `node npm_execpath → ${result.error ? `spawn error ${result.error.code || result.error.message}` : `exit ${result.status}`}`,
    );
  }

  // Windows 上 npm 实际是 npm.cmd，Node 直接 spawn .cmd 会 EINVAL；必须交给
  // shell:true，由 ComSpec（process.env.ComSpec）解释。仅作兜底。
  const fallback = runCaptured("npm", packArgs, {
    cwd: ROOT,
    timeout: 120000,
    shell: true,
  });
  if (fallback.error || fallback.status !== 0) {
    const detail = fallback.error
      ? `spawn error ${fallback.error.code || fallback.error.message}`
      : `exit ${fallback.status}${fallback.stderr ? `；stderr: ${firstLines(fallback.stderr, 2)}` : ""}`;
    attempts.push(`shell:true（ComSpec=${process.env.ComSpec || "未设置"}）→ ${detail}`);
    // npm 命令本身不存在/被沙箱拦掉时退回离线清单；只有 npm 真跑了却失败才报 FAIL。
    if (fallback.error && (fallback.error.code === "ENOENT" || fallback.error.code === "EPERM")) {
      return offline(`npm 子进程不可用（${fallback.error.code}）`);
    }
    if (!fallback.error && /not recognized|not found|no such file|ENOENT/i.test(String(fallback.stderr || ""))) {
      return offline("PATH 中的 npm 不可执行");
    }
    return { ok: false, detail: attempts.join("；") };
  }
  return { ok: true, stdout: fallback.stdout, how: "shell:true（ComSpec）" };
}

const GENERATED_CACHE_RE = /(^|\/)(__pycache__|\.pytest_cache)(\/|$)|\.py[cod]$/;

// 按 package.json.files 自算打包清单（npm 不可用时的离线兜底）。glob 语义与 files 校验一致：
// 目录条目、`dir/**`、`*.ext`、`**/*.ext`；node_modules/.git/dist 与 *.tgz 由 walkFiles 跳过。
function computePackManifest() {
  const entries = (Array.isArray(pkg.files) ? pkg.files : [])
    .filter((entry) => typeof entry === "string" && entry.trim())
    .map((entry) => entry.replace(/\\/g, "/").replace(/^\.\//, "").replace(/\/+$/, ""));
  const files = walkFiles(ROOT).filter((file) => (file === "package.json" || coveredBy(entries, file)) && !GENERATED_CACHE_RE.test(file));
  return files.sort();
}

// 真实 npm pack 与离线清单共用同一套门槛。
function checkPackedFiles(packedFiles) {
  const problems = [];
  const required = [
    "package.json",
    "cordis.patch.yml",
    "dsh.plugin.json",
    "lib/index.js",
    "SKILL.md",
    "README.md",
    "CHANGELOG.md",
    "icon.svg",
    "locale/en.json",
    "locale/zh.json",
    // 审计清单整体进包：包里缺任何一项，安装后启动时会被 auditSkillTree 拒绝落位，
    // 技能目录保持旧版（或为空），模型却以为装好了。
    ...(requiredSkillFiles ?? ["values/thresholds.json", "scripts/check_latex_log.py", "scripts/review_loop/engine.py"]),
  ].concat(detailDocs, detailImages);
  const absent = [...new Set(required)].filter((file) => !packedFiles.includes(file));
  if (absent.length) problems.push(`打包缺少 ${absent.join(", ")}`);

  if (packedFiles.length < 60) {
    problems.push(`打包仅 ${packedFiles.length} 个文件（应 >=60；v0.7.0 新增 values/locale/docs 后重定）`);
  }

  const libraryCount = packedFiles.filter((file) => file.startsWith("skills/模型库/") && file.endsWith(".md")).length;
  if (libraryCount < MODEL_LIBRARY_MIN) problems.push(`打包内模型库仅 ${libraryCount} 篇（应 >=${MODEL_LIBRARY_MIN}）`);

  const presetCount = packedFiles.filter((file) => /^presets\/(?!_common\/).+$/.test(file)).length;
  if (presetCount < 10) {
    problems.push(`打包内预设文件 ${presetCount} 个（应 >=10：5 个 preset.yml + 5 个 agent.cordis.yml）`);
  }

  const leaked = packedFiles.filter(
    (file) =>
      GENERATED_CACHE_RE.test(file) ||
      /^scripts\/tests\//.test(file) ||
      /\.test\.mjs$/.test(file) ||
      (/^benchmarks\//.test(file) && file !== "benchmarks/manifest.json"),
  );
  if (leaked.length) problems.push(`打包泄露测试/基准/Python缓存：${leaked.slice(0, 5).join(", ")}`);
  return { problems, libraryCount, presetCount };
}

if (WITH_PACK) {
  const pack = runNpmPack();
  let packedFiles = null;
  if (pack.offline) {
    packedFiles = computePackManifest();
  } else if (!pack.ok) {
    fail("--pack", `npm pack --dry-run 失败：${pack.detail}`);
  } else {
    let packed = null;
    try {
      const start = pack.stdout.indexOf("[");
      if (start >= 0) packed = JSON.parse(pack.stdout.slice(start));
    } catch {
      packed = null;
    }
    const entry = Array.isArray(packed) ? packed[0] : null;
    if (!entry || !Array.isArray(entry.files)) {
      fail("--pack", "无法解析 npm pack --json 输出（未找到 files 数组）");
    } else {
      packedFiles = entry.files.map((item) => String(item.path || "").replace(/\\/g, "/"));
    }
  }

  if (packedFiles) {
    const { problems, libraryCount, presetCount } = checkPackedFiles(packedFiles);
    if (problems.length) fail("--pack", problems.join("；"));
    else {
      const how = pack.offline ? pack.how : `npm pack --dry-run（${pack.how}）`;
      ok(
        "--pack",
        `${packedFiles.length} 个文件 / 模型库 ${libraryCount} 篇 / 预设文件 ${presetCount} 个（${how}）`,
      );
    }
  }
}

// ------------------------------------------------------------------- 汇总

if (!QUIET) {
  for (const text of warnings) console.log(`WARN ${text}`);
}
for (const line of failures) console.log(line);
console.log(`${okCount} 项 OK / ${failCount} 项 FAIL / ${skipCount} 项 SKIP`);
process.exit(failCount > 0 ? 1 : 0);
