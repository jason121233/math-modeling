#!/usr/bin/env node
/**
 * 从 presets/ 生成 bundle patch（cordis.patch.yml）。
 *
 * 数据流（v0.7.0）：
 *   presets/_common/agent.cordis.yml   ← 5 个预设共用的主机插件行
 *   presets/<id>/agent.cordis.yml      ← 该预设的角色行（persona + 角色特有行）
 *   presets/<id>/preset.yml            ← 显示名/描述/排序
 *                ↓ 合并（同 id 以预设为准，公共行在后）
 *   cordis.patch.yml                   ← 唯一装载入口：
 *       - insert:
 *           - id: ultramath                       （node 半侧：技能同步）
 *           - id: preset-<id>  (5 行)             （@deepseek-ai/dsh-agent-preset 声明行）
 *
 * 用法：
 *   node scripts/build-cordis-patch.mjs            # 写入 cordis.patch.yml
 *   node scripts/build-cordis-patch.mjs --check    # 只校验生成物是否与源一致（CI 用）
 *   node scripts/build-cordis-patch.mjs --stdout   # 打到标准输出
 *
 * 零依赖：手写解析只需要「顶层 row 分块 + 缩进」这两个信息，不需要完整 YAML AST。
 */
import { existsSync, readFileSync, readdirSync, statSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const PRESETS_DIR = join(ROOT, "presets");
const COMMON_FILE = join(PRESETS_DIR, "_common", "agent.cordis.yml");
const OUTPUT = join(ROOT, "cordis.patch.yml");

/** 插件 node 半侧的 Loader 行 id 与包名。 */
const PLUGIN_ID = "ultramath";
const PLUGIN_NAME = "dsh-ultramath";
/** 预设声明行的包名与 Loader 行 id 前缀。 */
const PRESET_PLUGIN = "@deepseek-ai/dsh-agent-preset";
const PRESET_ROW_PREFIX = "preset-";
/** `plugins:` 下每个条目的缩进（相对 config 一层）。 */
const PLUGIN_INDENT = "          "; // 10 空格
const CONFIG_INDENT = "        "; // 8 空格

/** 报错并退出（构建失败必须是硬失败）。 */
function fail(message) {
  process.stderr.write("build-cordis-patch: " + message + "\n");
  process.exit(1);
}

/** 规范化行尾，避免 Windows 检出把 CRLF 带进生成物。 */
function normalizeEol(text) {
  return text.replace(/\r\n/g, "\n").replace(/\r/g, "\n");
}

/** 单引号 YAML 标量（内部的 ' 双写）。 */
function quote(value) {
  return "'" + String(value).replace(/'/g, "''") + "'";
}

/** 解析 `key: value` 形式的扁平标量（含 | 与 > 块标量）。 */
function parseScalarFile(text, file) {
  const out = {};
  const lines = normalizeEol(text).split("\n");
  for (let index = 0; index < lines.length; index += 1) {
    const line = lines[index];
    if (line.trim() === "" || line.trim().startsWith("#")) continue;
    const match = /^([A-Za-z][A-Za-z0-9_-]*):\s*(.*)$/.exec(line);
    if (match === null) fail(file + ":" + (index + 1) + ": 只支持顶层 `key: value` 标量");
    const key = match[1];
    let value = match[2].trim();
    if (value === "|" || value === "|-" || value === ">" || value === ">-") {
      const block = [];
      let cursor = index + 1;
      for (; cursor < lines.length; cursor += 1) {
        const next = lines[cursor];
        if (next.trim() === "") {
          block.push("");
          continue;
        }
        if (!/^\s+/.test(next)) break;
        block.push(next.replace(/^\s+/, ""));
      }
      index = cursor - 1;
      value = (value.startsWith("|") ? block.join("\n") : block.join(" ")).trim();
    } else if (value.length >= 2 && (value[0] === "'" || value[0] === '"') && value.endsWith(value[0])) {
      value = value.slice(1, -1);
    }
    out[key] = value;
  }
  return out;
}

/** 把 YAML 文档切成顶层 row 块（`- ` 开头的行起头，到下一个顶层 row 前）。 */
function splitRows(text) {
  const rows = [];
  let current = null;
  for (const raw of normalizeEol(text).split("\n")) {
    const line = raw.replace(/\s+$/, "");
    if (line.trim() === "") {
      if (current !== null) current.push("");
      continue;
    }
    if (line.startsWith("#")) {
      // 抬头注释丢弃；行内注释保留在 row 内（后续原样输出，不解释）。
      if (current === null) continue;
      current.push(line);
      continue;
    }
    if (line.startsWith("- ")) {
      current = [line];
      rows.push(current);
      continue;
    }
    if (current === null) fail("顶格内容出现在任何 row 之前：" + JSON.stringify(line));
    current.push(line);
  }
  return rows.map((lines) => {
    // 去掉尾部空行（块内空行保留在中间）。
    while (lines.length > 0 && lines[lines.length - 1] === "") lines.pop();
    return lines;
  });
}

/** 从 row 块里取 row id（`- id: xxx`）。 */
function rowId(lines) {
  const match = /^-\s+id:\s*(.*)$/.exec(lines[0]);
  if (match === null) fail("row 必须以 `- id: <id>` 开头：" + JSON.stringify(lines[0]));
  const raw = match[1].trim();
  if (raw === "") fail("row id 为空：" + JSON.stringify(lines[0]));
  return raw.replace(/^['"]|['"]$/g, "");
}

/** 校验一个 agent.cordis.yml 的 row 块（id 唯一 + 有 name）。 */
function loadRows(file, label) {
  if (!existsSync(file)) fail("缺少 " + file);
  const rows = splitRows(readFileSync(file, "utf8"));
  if (rows.length === 0) fail(label + " 没有任何 row：" + file);
  const ids = [];
  for (const lines of rows) {
    const id = rowId(lines);
    if (ids.includes(id)) fail(label + " 内 row id 重复：" + id);
    if (!lines.some((line) => /^\s+name:\s*\S/.test(line))) fail(label + " row " + id + " 缺少 name");
    ids.push(id);
  }
  return rows;
}

/** 读取 presets/ 下所有预设（排除 _common），按 preset.yml 的 order 排序。 */
function loadPresets() {
  if (!existsSync(PRESETS_DIR)) fail("缺少 presets/ 目录");
  const entries = readdirSync(PRESETS_DIR)
    .filter((entry) => entry !== "_common" && statSync(join(PRESETS_DIR, entry)).isDirectory())
    .sort();
  if (entries.length === 0) fail("presets/ 下没有任何预设目录");
  const presets = entries.map((id) => {
    const dir = join(PRESETS_DIR, id);
    const metaFile = join(dir, "preset.yml");
    const agentFile = join(dir, "agent.cordis.yml");
    if (!existsSync(metaFile)) fail("预设 " + id + " 缺少 preset.yml");
    const meta = parseScalarFile(readFileSync(metaFile, "utf8"), metaFile);
    for (const key of ["name", "description"]) {
      if (!meta[key] || String(meta[key]).trim() === "") fail("预设 " + id + " 的 preset.yml 缺少 " + key);
    }
    if (meta.id !== undefined && meta.id !== id) fail("预设 " + id + " 的 preset.yml id=" + meta.id + " 与目录名不一致");
    const order = Number(meta.order);
    if (!Number.isFinite(order)) fail("预设 " + id + " 的 preset.yml 缺少数字 order");
    return { id, order, name: meta.name, description: meta.description, rows: loadRows(agentFile, "预设 " + id) };
  });
  const seen = new Set();
  for (const preset of presets) {
    if (seen.has(preset.id)) fail("预设 id 重复：" + preset.id);
    seen.add(preset.id);
  }
  return presets.sort((a, b) => a.order - b.order || a.id.localeCompare(b.id));
}

/** 生成 cordis.patch.yml 文本。 */
export function buildPatch() {
  const presets = loadPresets();
  const commonRows = loadRows(COMMON_FILE, "_common");
  const out = [];
  out.push("# dsh-ultramath bundle patch —— 由 scripts/build-cordis-patch.mjs 生成，请勿手改。");
  out.push("# 源：presets/_common/agent.cordis.yml + presets/<id>/{preset.yml,agent.cordis.yml}");
  out.push("# 重新生成：node scripts/build-cordis-patch.mjs（CI 用 --check 防漂移）");
  out.push("# 安装：dsh plugin --profile web add github:Andiii208/dsh-ultramath");
  out.push("#");
  out.push("# 作用：");
  out.push("#   id=ultramath —— 插件 node 半侧（把技能树同步到 <DSH_HOME>/skills/ultramath/）。");
  out.push("#   id=preset-*  —— @deepseek-ai/dsh-agent-preset 的预设声明行，由 agent-presets");
  out.push("#                    registry 在装载时注册为该会话可选的预设（无需磁盘目录）。");
  out.push("- insert:");
  out.push("    - id: " + PLUGIN_ID);
  out.push("      name: " + PLUGIN_NAME);
  for (const preset of presets) {
    out.push("    - id: " + PRESET_ROW_PREFIX + preset.id);
    out.push("      name: " + quote(PRESET_PLUGIN));
    out.push("      config:");
    out.push(CONFIG_INDENT + "id: " + preset.id);
    out.push(CONFIG_INDENT + "name: " + quote(preset.name));
    out.push(CONFIG_INDENT + "description: " + quote(preset.description));
    out.push(CONFIG_INDENT + "order: " + preset.order);
    const presetIds = new Set(preset.rows.map(rowId));
    const plugins = [...preset.rows, ...commonRows.filter((lines) => !presetIds.has(rowId(lines)))];
    out.push(CONFIG_INDENT + "plugins:");
    for (const lines of plugins) {
      for (const line of lines) out.push(line === "" ? "" : PLUGIN_INDENT + line);
    }
  }
  out.push("");
  return out.join("\n");
}

const args = new Set(process.argv.slice(2));
const text = buildPatch();

if (args.has("--stdout")) {
  process.stdout.write(text);
} else if (args.has("--check")) {
  const current = existsSync(OUTPUT) ? normalizeEol(readFileSync(OUTPUT, "utf8")) : null;
  if (current === text) {
    process.stdout.write("build-cordis-patch: OK（cordis.patch.yml 与 presets/ 一致）\n");
  } else {
    const currentLines = (current ?? "").split("\n");
    const nextLines = text.split("\n");
    let detail = current === null ? "文件不存在" : "内容不一致";
    if (current !== null) {
      for (let index = 0; index < Math.max(currentLines.length, nextLines.length); index += 1) {
        if (currentLines[index] !== nextLines[index]) {
          detail = "首个差异在第 " + (index + 1) + " 行：期望 " + JSON.stringify(nextLines[index]) + "，实际 " + JSON.stringify(currentLines[index]);
          break;
        }
      }
    }
    process.stderr.write("build-cordis-patch: FAIL（" + detail + "）\n请运行 node scripts/build-cordis-patch.mjs 重新生成\n");
    process.exit(1);
  }
} else {
  writeFileSync(OUTPUT, text, "utf8");
  process.stdout.write("build-cordis-patch: 已写入 " + OUTPUT + "\n");
}
