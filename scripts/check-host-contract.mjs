#!/usr/bin/env node
/**
 * 用**宿主自己的插件树**校验 cordis.patch.yml 里的每一行。
 *
 * 这是一张"装载前检查网"：预设声明行出错时 dsh-agent-preset 的挂载是
 * 全有或全无（任一子行非法 → 整个预设注册失败、会话里根本看不到），
 * 所以这些错误必须在发版前暴露，而不是等用户报告"预设不见了"。
 *
 * 校验三件事：
 *   1. 包可解析：`name` 在宿主 node_modules 里能 resolve（含子路径 exports 是否允许）。
 *   2. 配置合法：把 row.config 交给宿主插件导出的 schemastery `Config` 校验，
 *      并检出"schema 不认识的多余键"（历史 bug：persona 用 text: 而非 prefix:，
 *      tool-subagent 用 backgroundMode:）。
 *   3. 预设完整：每条 preset 声明行必须有 id/name/description/order/plugins。
 *
 * 用法：
 *   node scripts/check-host-contract.mjs --host <宿主 node_modules 的父目录>
 *   node scripts/check-host-contract.mjs --host C:\...\work\dsh-asar\dsh\node_modules
 *   node scripts/check-host-contract.mjs --json
 *
 * 退出码：0 全部通过；1 有失败；2 找不到宿主插件树（无法校验，视为 SKIP）。
 */
import { existsSync, readFileSync, readdirSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const REPO_ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const args = process.argv.slice(2);
const flagValue = (flag) => {
  const index = args.indexOf(flag);
  return index === -1 ? undefined : args[index + 1];
};
const asJson = args.includes("--json");
const patchFile = resolve(flagValue("--file") ?? join(REPO_ROOT, "cordis.patch.yml"));
const presetEntry = "@deepseek-ai/dsh-agent-preset";
const SELF_NAME = "dsh-ultramath";

/** 本插件自己的装载契约（宿主树里没有它，不能靠 resolve 校验）。 */
function checkSelfPackage() {
  const problems = [];
  const file = join(REPO_ROOT, "package.json");
  if (!existsSync(file)) return ["本包缺少 package.json"];
  let pkg;
  try {
    pkg = JSON.parse(readFileSync(file, "utf8"));
  } catch (error) {
    return ["package.json 不是合法 JSON：" + (error instanceof Error ? error.message : String(error))];
  }
  if (pkg.name !== SELF_NAME) problems.push("package.json name 应为 " + SELF_NAME + "，实际 " + pkg.name);
  if (typeof pkg.main !== "string" || !existsSync(join(REPO_ROOT, pkg.main))) problems.push("package.json main 指向的文件不存在");
  const patch = pkg.dsh?.bundle?.patch;
  if (typeof patch !== "string") problems.push("package.json 缺少 dsh.bundle.patch");
  else if (!existsSync(join(REPO_ROOT, patch))) problems.push("dsh.bundle.patch 指向的文件不存在：" + patch);
  return problems;
}

/** 定位宿主插件树（含 @deepseek-ai/ 的 node_modules 目录）。 */
function locateHostModules() {
  const candidates = [];
  const explicit = flagValue("--host") ?? process.env.DSH_HOST_MODULES;
  if (explicit) candidates.push(resolve(explicit));
  const profiles = resolve(process.env.DSH_HOME ?? join(process.env.USERPROFILE ?? process.env.HOME ?? ".", ".dsh"), "profiles");
  if (existsSync(profiles)) {
    for (const entry of readdirSafe(profiles)) candidates.push(join(profiles, entry, "node_modules"));
  }
  for (const candidate of candidates) {
    for (const path of [
      candidate,
      join(candidate, "node_modules"),
      join(candidate, "dsh", "node_modules"),
      join(candidate, "@deepseek-ai", "dsh", "node_modules"),
    ]) {
      // 只看到 @deepseek-ai/dsh 外壳还不够；全局 npm 安装把其余插件嵌套在
      // @deepseek-ai/dsh/node_modules。必须确认核心契约包也在同一棵树里。
      if (existsSync(join(path, "@deepseek-ai", "dsh-agent-preset"))) return path;
    }
  }
  return null;
}

function readdirSafe(dir) {
  try {
    return readdirSync(dir);
  } catch {
    return [];
  }
}

/** 在宿主树里 require 一个包（用于 js-yaml / schemastery）。 */
function hostRequire(modsRoot, spec) {
  const local = createRequire(join(modsRoot, "noop.cjs"));
  return local(spec);
}

/** 读 YAML：优先宿主 js-yaml，退 yaml，再退"只抓 name 行"的降级解析。 */
function loadYaml(modsRoot) {
  for (const spec of ["js-yaml", "yaml"]) {
    try {
      const mod = hostRequire(modsRoot, spec);
      if (spec === "js-yaml") {
        // cordis patch 里 `!!js <expr>` 由 loader 自行求值（Loader 注册了同名 tag），
        // 这里按标量原样接收，只做结构校验。
        const jsTag = new mod.Type("tag:yaml.org,2002:js", { kind: "scalar", construct: (data) => data });
        const schema = mod.CORE_SCHEMA.extend([jsTag]);
        return (text) => mod.load(text, { schema });
      }
      return (text) => mod.parse(text);
    } catch {
      /* 换下一个 */
    }
  }
  return null;
}

/** 降级解析：只抓 `name:` 标量，够做"包是否存在"检查。 */
function fallbackRows(text) {
  const rows = [];
  for (const line of text.replace(/\r\n/g, "\n").split("\n")) {
    const match = /^\s*-?\s*name:\s*['"]?([^'"\s]+)['"]?\s*$/.exec(line);
    if (match !== null) rows.push({ name: match[1] });
  }
  return rows;
}

const failures = [];
const passes = [];
const skips = [];

function pass(message) {
  passes.push(message);
}
function fail(message) {
  failures.push(message);
}
function skip(message) {
  skips.push(message);
}

const modsRoot = locateHostModules();
if (modsRoot === null) {
  skip("找不到宿主插件树（用 --host 指定包含 @deepseek-ai/ 的 node_modules 目录）");
} else if (!existsSync(patchFile)) {
  fail("找不到 " + patchFile);
} else {
  const hostResolver = createRequire(join(modsRoot, "noop.cjs"));
  const yaml = loadYaml(modsRoot);
  const text = readFileSync(patchFile, "utf8");

  let rows;
  if (yaml === null) {
    skip("宿主树里没有 js-yaml/yaml，只能做包名存在性检查");
    rows = fallbackRows(text);
  } else {
    let parsed;
    try {
      parsed = yaml(text);
    } catch (error) {
      fail("cordis.patch.yml 不是合法 YAML：" + (error instanceof Error ? error.message : String(error)));
      parsed = null;
    }
    rows = [];
    if (Array.isArray(parsed)) {
      for (const op of parsed) {
        const list = op?.insert;
        if (Array.isArray(list)) rows.push(...list);
      }
    }
  }

  /** 逐行校验（会递归进入 preset 的 config.plugins）。 */
  const seen = new Set();
  const checkRow = async (row, path) => {
    const name = typeof row?.name === "string" ? row.name : "";
    const id = typeof row?.id === "string" ? row.id : "(无 id)";
    const label = path + " " + id;
    if (name === "") {
      fail(label + ": 缺少 name");
      return;
    }
    if (name.startsWith("cordis:")) {
      pass(label + ": " + name + "（内建）");
    } else if (name === SELF_NAME) {
      // 本插件自己：宿主树里当然没有，改为校验本包的装载契约与真实 Config schema。
      const problems = checkSelfPackage();
      if (problems.length === 0) pass(label + ": " + name + "（本包，main/bundle.patch 齐备）");
      else for (const problem of problems) fail(label + ": " + problem);
      try {
        const mod = await import(pathToFileURL(join(REPO_ROOT, "lib", "index.js")).href);
        if (typeof mod.Config !== "function") fail(label + ": 本包未导出 Config schema");
        else {
          mod.Config(row.config ?? {});
          pass(label + ": 本包 config 通过 Config schema 校验");
        }
      } catch (error) {
        fail(label + ": 本包入口/config 校验失败：" + (error instanceof Error ? error.message : String(error)));
      }
    } else if (name.startsWith("./") || name.startsWith("../")) {
      const target = resolve(patchFile, "..", name);
      if (existsSync(target)) pass(label + ": " + name + "（相对路径存在）");
      else fail(label + ": 相对路径不存在 " + name);
    } else {
      try {
        hostResolver.resolve(name);
        pass(label + ": " + name + " 可解析");
      } catch (error) {
        const code = error?.code ?? "";
        if (code === "ERR_PACKAGE_PATH_NOT_EXPORTED") fail(label + ": " + name + " 子路径不在 exports 里（" + code + "）");
        else if (code === "MODULE_NOT_FOUND") fail(label + ": " + name + " 未安装或不存在的包（" + code + "）");
        else fail(label + ": " + name + " 解析失败（" + code + "）：" + (error instanceof Error ? error.message : String(error)));
        return;
      }
      if (row.config !== undefined && row.config !== null) {
        await checkConfig(id, name, row.config, label);
      }
    }
    // 预设声明行：额外的完整性检查。
    if (name === presetEntry) {
      const config = row?.config ?? {};
      for (const key of ["id", "name", "description", "order", "plugins"]) {
        if (config[key] === undefined) fail(label + ": preset config 缺少 " + key);
      }
      if (typeof config.id === "string" && id !== "preset-" + config.id) {
        fail(label + ': Loader 行 id 应为 "preset-' + config.id + '"，实际 "' + id + '"');
      }
    }
    // 任何带子行的行都要递归校验：预设声明行的子行在 config.plugins，
    // cordis:group 的子行直接就是 config 数组（config: - id: ...）。组内子行
    // 出错同样是"整棵树装不上"，不能只查第一层。
    const children = Array.isArray(row?.config) ? row.config : row?.config?.plugins;
    if (Array.isArray(children)) {
      if (children.length === 0) fail(label + ": config.plugins 为空");
      for (let index = 0; index < children.length; index += 1) {
        await checkRow(children[index], label + " > plugins[" + index + "]");
      }
      const childIds = children.map((child) => child?.id).filter((value) => typeof value === "string");
      const duplicate = childIds.filter((value, index) => childIds.indexOf(value) !== index);
      if (duplicate.length > 0) fail(label + ": plugins 内 id 重复 " + [...new Set(duplicate)].join(", "));
    }
  };

  /** 用宿主 schemastery Config 校验一行配置。 */
  const checkConfig = async (id, name, config, label) => {
    const key = name;
    let entry;
    try {
      entry = hostResolver.resolve(key);
    } catch {
      return; // 已在上面的解析里报过
    }
    let mod;
    try {
      mod = await import(pathToFileURL(entry).href);
    } catch (error) {
      fail(label + ": 导入 " + key + " 失败（" + (error?.code ?? "ERR") + "）：" + (error instanceof Error ? error.message : String(error)));
      return;
    }
    const schema = mod?.Config ?? mod?.default?.Config;
    if (typeof schema !== "function") {
      pass(label + ": " + key + " 无 Config schema（跳过配置校验）");
      return;
    }
    const objectConfig = config !== null && typeof config === "object" && !Array.isArray(config) ? config : {};
    try {
      schema(objectConfig);
    } catch (error) {
      fail(label + ": config 不满足 " + key + " 的 schema：" + (error instanceof Error ? error.message : String(error)));
      return;
    }
    let allowed = null;
    try {
      const defaults = schema({});
      if (defaults !== null && typeof defaults === "object") allowed = new Set(Object.keys(defaults));
    } catch {
      allowed = null;
    }
    if (allowed !== null) {
      const unknown = Object.keys(objectConfig).filter((k) => !allowed.has(k));
      if (unknown.length > 0) fail(label + ": config 含 schema 不认识的键 " + unknown.join(", ") + "（" + key + "）");
      else pass(label + ": config 合法（" + key + "）");
    } else {
      pass(label + ": config 通过校验（" + key + "，无法判定多余键）");
    }
  };

  for (const row of rows) await checkRow(row, "insert");

  if (Array.isArray(rows) && rows.length === 0) fail("cordis.patch.yml 里没有 insert 行");
  const presetRows = rows.filter((row) => row?.name === presetEntry);
  if (rows.length > 0 && presetRows.length === 0) fail("没有任何 " + presetEntry + " 声明行（预设不会被注册）");
}

const summary = { passes: passes.length, failures: failures.length, skips: skips.length };
if (asJson) {
  process.stdout.write(
    JSON.stringify({ modsRoot, patchFile, ...summary, failures, skips, passes }, null, 2) + "\n",
  );
} else {
  for (const message of passes) process.stdout.write("PASS " + message + "\n");
  for (const message of skips) process.stdout.write("SKIP " + message + "\n");
  for (const message of failures) process.stdout.write("FAIL " + message + "\n");
  process.stdout.write(
    "\ncheck-host-contract: " + summary.passes + " PASS / " + summary.failures + " FAIL / " + summary.skips + " SKIP\n",
  );
}

if (failures.length > 0) process.exit(1);
if (skips.length > 0 && passes.length === 0) process.exit(2);
