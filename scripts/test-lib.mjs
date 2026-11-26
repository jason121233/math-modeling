/**
 * dsh-ultramath 单测（零依赖，node --test）。
 *
 * 覆盖 v0.7.0 的技能同步契约：路径解析、SKILL.md 校验、逐文件拷贝、
 * 暂存→校验→原子换名、跨进程锁、退役清理，以及 Windows 中文路径回归
 * （GitHub Issue #1：cpSync(recursive)/rmSync(recursive) 曾导致 0xC0000409）。
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  existsSync,
  mkdirSync,
  mkdtempSync,
  readFileSync,
  readdirSync,
  renameSync,
  rmSync,
  statSync,
  unlinkSync,
  utimesSync,
  writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import {
  Config,
  apply,
  acquireLock,
  auditSkillTree,
  bundledSkillSourceRoot,
  copyFilePreserving,
  copyTree,
  dshHome,
  expandHome,
  inject,
  name,
  removeTree,
  resolveDshHome,
  stageSkillTree,
  syncSkillTrees,
  treeIsCurrent,
  ultramathGuidance,
  validateSkillMarkdown,
} from "../lib/index.js";

const SKILL_MD = `---
name: ultramath
description: UltraMath 数学建模竞赛工作流。
---

# UltraMath

<SKILL_ROOT>/SKILL.md 只读；PROJECT_ROOT 可写，二者必须不同。
模型库索引见 §3。
`;

const FAKE_HOME = join(tmpdir(), "um-fake-home");

/** makeSource 用的 review_loop 夹具：与 lib 的 REQUIRED_SKILL_FILES 保持同一份清单。 */
const REVIEW_LOOP_FIXTURE = [
  "__init__.py",
  "common.py",
  "consistency.py",
  "citations.py",
  "number_trace.py",
  "schema.py",
  "verify_all.py",
  "knowledge_source.py",
  "source_verify.py",
  "check_2026c.py",
  "chain.py",
  "gates.py",
  "blind_review.py",
  "evidence.py",
  "adjudicate.py",
  "state.py",
  "engine.py",
  "freeze_stamp.py",
].map((name) => [`scripts/review_loop/${name}`, `# ${name}\n`]);

/** 建一个最小的插件包根（含技能同步所需的全部部件）。 */
function makeSource(root, overrides = {}) {
  const files = {
    "SKILL.md": SKILL_MD,
    "skills/模型库/凸优化与非线性规划.md": "# 凸优化\n",
    "skills/模型库/触发词索引.md": "# 触发词索引\n",
    "templates/论文/论文.tex": "\\documentclass{article}\n",
    "templates/论文/论文.cls": "% cls\n",
    "scripts/check_latex_log.py": "print('ok')\n",
    "scripts/check_figures.py": "print('ok')\n",
    "scripts/check_ai_taste.py": "print('ok')\n",
    "scripts/check_citations.py": "print('ok')\n",
    "scripts/check_numbers.py": "print('ok')\n",
    "scripts/check_chain.py": "print('ok')\n",
    "scripts/check_knowledge_source.py": "print('ok')\n",
    "scripts/verify_sources.py": "print('verify')\n",
    // 不在 SCRIPT_ENTRY_RE 内的脚本不应随技能同步。
    "scripts/calibrate.py": "print('calibrate')\n",
    "scripts/review_loop/findings_schema.json": '{"type":"array"}\n',
    "values/thresholds.json": '{"version":"0.7.4"}\n',
    ...Object.fromEntries(REVIEW_LOOP_FIXTURE),
    ...overrides,
  };
  for (const [rel, body] of Object.entries(files)) {
    const path = join(root, ...rel.split("/"));
    mkdirSync(join(path, ".."), { recursive: true });
    writeFileSync(path, body);
  }
  return root;
}

/** 每个测试一个独立临时目录，避免互相污染。 */
function workspace(prefix = "um-test-") {
  return mkdtempSync(join(tmpdir(), prefix));
}

// ── 路径解析 ────────────────────────────────────────────────────────────────

test("expandHome: ~ 与 ~/ 前缀展开为 home", () => {
  assert.equal(expandHome("~", "/home/u"), "/home/u");
  assert.equal(expandHome("~/skills", "/home/u"), join("/home/u", "skills"));
  assert.equal(expandHome("~\\skills", "C:\\Users\\u"), join("C:\\Users\\u", "skills"));
});

test("expandHome: 非 ~ 路径原样返回", () => {
  assert.equal(expandHome("/abs/path", "/home/u"), "/abs/path");
  assert.equal(expandHome("relative/dir", "/home/u"), "relative/dir");
  assert.equal(expandHome("~notahome/x", "/home/u"), "~notahome/x");
});

test("resolveDshHome: DSH_HOME 优先并展开 ~", () => {
  assert.equal(resolveDshHome({ DSH_HOME: "~/custom" }, "/home/u"), join("/home/u", "custom"));
  assert.equal(resolveDshHome({ DSH_HOME: "/opt/dsh" }, "/home/u"), "/opt/dsh");
});

test("resolveDshHome: DSH_HOME 为空或未设时退回 <home>/.dsh", () => {
  assert.equal(resolveDshHome({}, "/home/u"), join("/home/u", ".dsh"));
  assert.equal(resolveDshHome({ DSH_HOME: "   " }, "/home/u"), join("/home/u", ".dsh"));
});

test("dshHome: 返回绝对路径", () => {
  const home = dshHome();
  assert.ok(home.length > 0);
  assert.ok(home.endsWith(".dsh") || home.endsWith(".dsh\\") || home.includes(".dsh"));
});

// ── SKILL.md 校验（不再依赖中文文案字面量）─────────────────────────────────

test("validateSkillMarkdown: 合法 SKILL.md 无问题", () => {
  assert.deepEqual(validateSkillMarkdown(SKILL_MD), []);
});

test("validateSkillMarkdown: 缺 frontmatter 报错，且仍检查正文契约", () => {
  const problems = validateSkillMarkdown("# UltraMath\n\n没有 frontmatter\n");
  assert.ok(problems.some((p) => p.includes("frontmatter")));
  assert.ok(problems.some((p) => p.includes("SKILL_ROOT")));
});

test("validateSkillMarkdown: 缺 name/description 分别报错", () => {
  const noName = validateSkillMarkdown("---\ndescription: x\n---\nSKILL_ROOT 模型库\n");
  assert.ok(noName.some((p) => p.includes("name: ultramath")));
  const noDesc = validateSkillMarkdown("---\nname: ultramath\n---\nSKILL_ROOT 模型库\n");
  assert.ok(noDesc.some((p) => p.includes("description")));
});

test("validateSkillMarkdown: 正文缺 SKILL_ROOT / 模型库 分别报错", () => {
  const md = "---\nname: ultramath\ndescription: x\n---\n只有正文\n";
  const problems = validateSkillMarkdown(md);
  assert.equal(problems.length, 2);
});

test("validateSkillMarkdown: 文案改写（删掉 ## 0. / 5 角色分工）不误报", () => {
  const md = "---\nname: ultramath\ndescription: 新文案\n---\n# 标题\nSKILL_ROOT 与 模型库 都在。\n";
  assert.deepEqual(validateSkillMarkdown(md), []);
});

test("validateSkillMarkdown: CRLF 行尾的 frontmatter 仍合法", () => {
  const crlf = SKILL_MD.replace(/\n/g, "\r\n");
  assert.deepEqual(validateSkillMarkdown(crlf), []);
});

// ── 拷贝原语 ────────────────────────────────────────────────────────────────

test("copyTree: 复制嵌套目录（含中文路径）并保留 mtime", () => {
  const root = workspace();
  const source = makeSource(join(root, "src"));
  const target = join(root, "dst");
  copyTree(join(source, "skills", "模型库"), join(target, "模型库"));
  const copied = join(target, "模型库", "凸优化与非线性规划.md");
  assert.ok(existsSync(copied));
  const delta = Math.abs(statSync(copied).mtimeMs - statSync(join(source, "skills", "模型库", "凸优化与非线性规划.md")).mtimeMs);
  assert.ok(delta < 1000, "mtime 应保留在 1s 容差内");
});

test("copyFilePreserving: CRLF 源写入目标后规范化为 LF", () => {
  const root = workspace();
  const src = join(root, "a.md");
  const dst = join(root, "b.md");
  writeFileSync(src, "line1\r\nline2\r\n");
  copyFilePreserving(src, dst);
  assert.equal(readFileSync(dst, "utf8"), "line1\nline2\n");
});

test("copyFilePreserving: PNG 等二进制资产逐字节一致", () => {
  const root = workspace();
  const src = join(root, "像素.png");
  const dst = join(root, "副本.png");
  const bytes = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0x00, 0xff, 0x80, 0xc3, 0x28]);
  writeFileSync(src, bytes);
  copyFilePreserving(src, dst);
  assert.deepEqual(readFileSync(dst), bytes, "二进制不能被 UTF-8 解码/再编码破坏");
});

test("treeIsCurrent: 二进制内容变化时判 false", () => {
  const root = workspace();
  const a = join(root, "a");
  const b = join(root, "b");
  mkdirSync(a, { recursive: true });
  mkdirSync(b, { recursive: true });
  const source = join(a, "图.png");
  const target = join(b, "图.png");
  writeFileSync(source, Buffer.from([0x89, 0x50, 0x4e, 0x47, 0xff]));
  copyFilePreserving(source, target);
  assert.equal(treeIsCurrent(a, b), true);
  writeFileSync(target, Buffer.from([0x89, 0x50, 0x4e, 0x47, 0xfe]));
  assert.equal(treeIsCurrent(a, b), false);
});

test("treeIsCurrent: 同内容不同行尾视为一致", () => {
  const root = workspace();
  const a = join(root, "a");
  const b = join(root, "b");
  mkdirSync(a, { recursive: true });
  mkdirSync(b, { recursive: true });
  writeFileSync(join(a, "x.md"), "hello\r\nworld\r\n");
  writeFileSync(join(b, "x.md"), "hello\nworld\n");
  const mtime = statSync(join(a, "x.md")).mtime;
  utimesSync(join(b, "x.md"), mtime, mtime);
  assert.equal(treeIsCurrent(a, b), true);
});

test("treeIsCurrent: 多文件、缺文件、内容不同都判 false", () => {
  const root = workspace();
  const a = join(root, "a");
  const b = join(root, "b");
  mkdirSync(a, { recursive: true });
  mkdirSync(b, { recursive: true });
  writeFileSync(join(a, "x.md"), "same\n");
  writeFileSync(join(b, "x.md"), "same\n");
  const mtime = statSync(join(a, "x.md")).mtime;
  utimesSync(join(b, "x.md"), mtime, mtime);
  assert.equal(treeIsCurrent(a, b), true);

  writeFileSync(join(a, "extra.md"), "extra\n");
  assert.equal(treeIsCurrent(a, b), false, "目标少文件应判 false");

  removeTree(join(a, "extra.md"));
  writeFileSync(join(b, "x.md"), "different\n");
  utimesSync(join(b, "x.md"), mtime, mtime);
  assert.equal(treeIsCurrent(a, b), false, "内容不同应判 false");
});

test("treeIsCurrent: 目标不存在判 false", () => {
  const root = workspace();
  const a = makeSource(join(root, "src"));
  assert.equal(treeIsCurrent(a, join(root, "nope")), false);
});

test("removeTree: 递归删除中文目录且对不存在路径不抛错", () => {
  const root = workspace();
  const target = makeSource(join(root, "src"));
  removeTree(target);
  assert.equal(existsSync(target), false);
  assert.doesNotThrow(() => removeTree(join(root, "missing")));
});

// ── 暂存与校验 ──────────────────────────────────────────────────────────────

test("stageSkillTree: 组装 SKILL.md、模型库、templates、values、check_*.py、review_loop", () => {
  const root = workspace();
  const source = makeSource(join(root, "src"));
  const staging = join(root, "staging");
  const staged = stageSkillTree(source, staging);
  assert.equal(staged, join(staging, "ultramath"));
  for (const rel of [
    "SKILL.md",
    "模型库/凸优化与非线性规划.md",
    "templates/论文/论文.tex",
    "values/thresholds.json",
    "scripts/check_latex_log.py",
    "scripts/check_ai_taste.py",
    "scripts/review_loop/engine.py",
  ]) {
    assert.ok(existsSync(join(staged, ...rel.split("/"))), "缺少 " + rel);
  }
});

test("stageSkillTree: 非 check_ 前缀的脚本不随技能同步", () => {
  const root = workspace();
  const source = makeSource(join(root, "src"));
  const staged = stageSkillTree(source, join(root, "staging"));
  assert.equal(existsSync(join(staged, "scripts", "calibrate.py")), false);
});

test("stageSkillTree: __pycache__ 与 .pyc 不随技能同步，二次同步仍是 current", () => {
  const root = workspace();
  const source = makeSource(join(root, "src"));
  // 模拟跑过模板校验脚本后留下的字节码缓存。
  mkdirSync(join(source, "templates", "论文", "__pycache__"), { recursive: true });
  writeFileSync(join(source, "templates", "论文", "__pycache__", "verify_template.cpython-312.pyc"), "x");
  mkdirSync(join(source, "scripts", "review_loop", "__pycache__"), { recursive: true });
  writeFileSync(join(source, "scripts", "review_loop", "__pycache__", "engine.pyc"), "x");
  const target = join(root, "skills");
  const first = syncSkillTrees(source, target);
  assert.deepEqual(first.synced, ["ultramath"]);
  assert.equal(existsSync(join(target, "ultramath", "templates", "论文", "__pycache__")), false);
  assert.equal(existsSync(join(target, "ultramath", "scripts", "review_loop", "__pycache__")), false);
  const second = syncSkillTrees(source, target);
  assert.deepEqual(second.current, ["ultramath"], "缓存目录不该让目标树每次都被判为脏");
});

test("auditSkillTree: 完整暂存树通过校验", () => {
  const root = workspace();
  const source = makeSource(join(root, "src"));
  const staged = stageSkillTree(source, join(root, "staging"));
  assert.deepEqual(auditSkillTree(staged), []);
});

test("auditSkillTree: 缺 check_latex_log.py / 模型库 / 论文.tex 分别报错", () => {
  const root = workspace();
  const source = makeSource(join(root, "src"));
  const staged = stageSkillTree(source, join(root, "staging"));
  rmSync(join(staged, "scripts", "check_latex_log.py"));
  rmSync(join(staged, "模型库"), { recursive: true });
  rmSync(join(staged, "templates"), { recursive: true });
  const problems = auditSkillTree(staged).join("\n");
  assert.ok(problems.includes("check_latex_log.py"));
  assert.ok(problems.includes("模型库"));
  assert.ok(problems.includes("论文.tex"));
});

test("auditSkillTree: SKILL.md 非法则拒绝落位", () => {
  const root = workspace();
  const source = makeSource(join(root, "src"));
  const staged = stageSkillTree(source, join(root, "staging"));
  writeFileSync(join(staged, "SKILL.md"), "# 没有 frontmatter\n");
  assert.ok(auditSkillTree(staged).length > 0);
});

// ── 同步（原子换名）─────────────────────────────────────────────────────────

test("syncSkillTrees: 首次同步落位，第二次为 current", () => {
  const root = workspace();
  const source = makeSource(join(root, "src"));
  const skills = join(root, "skills");

  const first = syncSkillTrees(source, skills);
  assert.deepEqual(first.failed, []);
  assert.deepEqual(first.synced, ["ultramath"]);
  assert.ok(existsSync(join(skills, "ultramath", "SKILL.md")));

  const second = syncSkillTrees(source, skills);
  assert.deepEqual(second.synced, []);
  assert.deepEqual(second.current, ["ultramath"]);
});

test("syncSkillTrees: 源内容变化后重新落位", () => {
  const root = workspace();
  const source = makeSource(join(root, "src"));
  const skills = join(root, "skills");
  syncSkillTrees(source, skills);

  writeFileSync(join(source, "skills", "模型库", "新增.md"), "# 新增\n");
  const again = syncSkillTrees(source, skills);
  assert.deepEqual(again.synced, ["ultramath"]);
  assert.ok(existsSync(join(skills, "ultramath", "模型库", "新增.md")));
});

test("syncSkillTrees: 暂存校验失败时目标目录保持原状（不落半成品）", () => {
  const root = workspace();
  const source = makeSource(join(root, "src"));
  const skills = join(root, "skills");
  syncSkillTrees(source, skills);
  const before = readdirSync(join(skills, "ultramath", "scripts")).sort();

  // 破坏源：删掉编译门禁脚本，再改一个文件确保不是 current 短路。
  rmSync(join(source, "scripts", "check_latex_log.py"));
  writeFileSync(join(source, "values", "thresholds.json"), '{"version":"9.9.9"}\n');
  const result = syncSkillTrees(source, skills);

  assert.equal(result.synced.length, 0);
  assert.equal(result.failed.length, 1);
  assert.match(result.failed[0].error, /check_latex_log\.py/);
  assert.deepEqual(readdirSync(join(skills, "ultramath", "scripts")).sort(), before, "目标脚本集合不应变化");
  assert.equal(readFileSync(join(skills, "ultramath", "values", "thresholds.json"), "utf8"), '{"version":"0.7.4"}\n');
});

test("auditSkillTree: 缺 review_loop 关键件（verify_all.py / findings_schema.json / check_figures.py）报错", () => {
  const root = workspace();
  const source = makeSource(join(root, "src"));
  const staged = stageSkillTree(source, join(root, "staging"));
  rmSync(join(staged, "scripts", "review_loop", "verify_all.py"));
  rmSync(join(staged, "scripts", "review_loop", "findings_schema.json"));
  rmSync(join(staged, "scripts", "check_figures.py"));
  const problems = auditSkillTree(staged);
  assert.equal(problems.length, 3);
  assert.ok(problems.some((p) => p.includes("review_loop/verify_all.py")));
  assert.ok(problems.some((p) => p.includes("findings_schema.json")));
  assert.ok(problems.some((p) => p.includes("check_figures.py")));
});

test("auditSkillTree: 模型库目录为空视为缺件", () => {
  const root = workspace();
  const source = makeSource(join(root, "src"));
  const staged = stageSkillTree(source, join(root, "staging"));
  for (const entry of readdirSync(join(staged, "模型库"))) rmSync(join(staged, "模型库", entry));
  const problems = auditSkillTree(staged).join("\n");
  assert.match(problems, /模型库.*empty/);
});

test("auditSkillTree: 真实随包技能树通过审计（清单与仓库一致）", () => {
  const root = workspace();
  const staged = stageSkillTree(bundledSkillSourceRoot(), join(root, "staging"));
  assert.deepEqual(auditSkillTree(staged), []);
  // 真实包里被审计的关键件必须都真的进了暂存树，而不是清单漏项导致的"假通过"。
  for (const rel of ["scripts/review_loop/verify_all.py", "scripts/review_loop/findings_schema.json", "scripts/check_ai_taste.py"]) {
    assert.ok(existsSync(join(staged, ...rel.split("/"))), "真实随包树缺少 " + rel);
  }
});

test("syncSkillTrees: 崩溃留下的 previous 在新包损坏时也会先恢复", () => {
  const root = workspace();
  const source = join(root, "source");
  const targetRoot = join(root, "target");
  makeSource(source);
  assert.equal(syncSkillTrees(source, targetRoot).synced.length, 1);
  const target = join(targetRoot, "ultramath");
  const backup = join(targetRoot, ".ultramath-previous");
  renameSync(target, backup); // 模拟 target → backup 后进程崩溃。
  unlinkSync(join(source, "scripts", "check_latex_log.py"));
  const result = syncSkillTrees(source, targetRoot);
  assert.equal(result.failed.length, 1, "损坏的新包仍应被暂存审计拒绝");
  assert.equal(existsSync(join(target, "SKILL.md")), true, "旧版本必须恢复，不能消失");
  assert.equal(existsSync(backup), false);
});

test("syncSkillTrees: 退役技能目录被清理，当前技能目录不动", () => {
  const root = workspace();
  const source = makeSource(join(root, "src"));
  const skills = join(root, "skills");
  mkdirSync(join(skills, "old-skill"), { recursive: true });
  writeFileSync(join(skills, "old-skill", "SKILL.md"), "old\n");

  const result = syncSkillTrees(source, skills, { retire: ["old-skill", "ultramath"] });
  assert.deepEqual(result.retired, ["old-skill"]);
  assert.equal(existsSync(join(skills, "old-skill")), false);
  assert.ok(existsSync(join(skills, "ultramath", "SKILL.md")));
});

test("syncSkillTrees: retire 拒绝路径穿越、绝对路径与内部目录名，技能根外不受影响", () => {
  const root = workspace();
  const source = makeSource(join(root, "src"));
  const skills = join(root, "skills");
  const outside = join(root, "outside");
  mkdirSync(outside, { recursive: true });
  writeFileSync(join(outside, "keep.txt"), "keep\n");
  mkdirSync(join(skills, ".hidden-skill"), { recursive: true });
  writeFileSync(join(skills, ".hidden-skill", "SKILL.md"), "hidden\n");

  // 以 . 开头的目录名（含本插件的备份/锁/暂存名）一律拒绝：它们要么是用户隐藏目录，要么是内部状态。
  const evil = ["../outside", join(root, "outside"), ".", "..", ".ultramath-previous", ".hidden-skill", "", 42];
  const result = syncSkillTrees(source, skills, { retire: evil });

  assert.deepEqual(result.retired, []);
  assert.equal(result.failed.length, evil.length, "每个非法 id 都应单独报失败");
  assert.ok(result.failed.every(({ error }) => /retire refused/.test(error)));
  assert.equal(readFileSync(join(outside, "keep.txt"), "utf8"), "keep\n", "技能根之外的目录不得被删");
  assert.equal(readFileSync(join(skills, ".hidden-skill", "SKILL.md"), "utf8"), "hidden\n", "点开头的目录不得经 retire 清理");
  assert.ok(existsSync(join(skills, "ultramath", "SKILL.md")), "主流程不受非法 retire 项影响");
});

test("acquireLock: 新鲜锁超时返回 null；陈旧锁被回收；释放后可重新获取", () => {
  const root = workspace();
  const lock = join(root, ".ultramath.lock");
  const busy = acquireLock(lock, { waitMs: 0 });
  assert.equal(typeof busy, "function");
  assert.equal(acquireLock(lock, { waitMs: 120 }), null, "锁被占用时应超时");
  busy();
  assert.equal(existsSync(lock), false, "释放后锁文件应消失");

  writeFileSync(lock, "999999"); // 模拟已崩溃进程留下的锁
  const old = new Date(Date.now() - 5 * 60_000);
  utimesSync(lock, old, old);
  const release = acquireLock(lock, { waitMs: 0 });
  assert.equal(typeof release, "function", "陈旧锁应被回收并重新获取");
  release();
  assert.deepEqual(
    readdirSync(root).filter((entry) => entry.startsWith(".ultramath.lock")),
    [],
    "回收陈旧锁不得留下 .stale-* 残片",
  );
});

test("syncSkillTrees: 陈旧锁（进程已崩）会被回收", () => {
  const root = workspace();
  const source = makeSource(join(root, "src"));
  const skills = join(root, "skills");
  mkdirSync(skills, { recursive: true });
  const lock = join(skills, ".ultramath.lock");
  writeFileSync(lock, "999999");
  const old = new Date(Date.now() - 5 * 60_000);
  utimesSync(lock, old, old);

  const result = syncSkillTrees(source, skills, { lockWaitMs: 500 });
  assert.deepEqual(result.synced, ["ultramath"]);
  assert.equal(existsSync(lock), false, "锁应在完成后释放");
});

test("syncSkillTrees: 锁被活跃进程占用时超时失败且不改目标", () => {
  const root = workspace();
  const source = makeSource(join(root, "src"));
  const skills = join(root, "skills");
  mkdirSync(skills, { recursive: true });
  writeFileSync(join(skills, ".ultramath.lock"), String(process.pid));

  const result = syncSkillTrees(source, skills, { lockWaitMs: 120 });
  assert.equal(result.synced.length, 0);
  assert.equal(result.failed.length, 1);
  assert.match(result.failed[0].error, /lock/);
  assert.equal(existsSync(join(skills, "ultramath")), false);
});

test("syncSkillTrees: 不留下暂存目录或备份目录", () => {
  const root = workspace();
  const source = makeSource(join(root, "src"));
  const skills = join(root, "skills");
  syncSkillTrees(source, skills);
  syncSkillTrees(source, skills);
  const leftovers = readdirSync(skills).filter((entry) => entry !== "ultramath");
  assert.deepEqual(leftovers, []);
});

test("syncSkillTrees: 并发同步（同一进程两次）结果一致且无残留", () => {
  const root = workspace();
  const source = makeSource(join(root, "src"));
  const skills = join(root, "skills");
  const results = [syncSkillTrees(source, skills), syncSkillTrees(source, skills)];
  assert.equal(results.filter((r) => r.failed.length > 0).length, 0);
  assert.equal(results.reduce((sum, r) => sum + r.synced.length + r.current.length, 0), 2);
  assert.ok(existsSync(join(skills, "ultramath", "values", "thresholds.json")));
});

// ── 插件入口 ────────────────────────────────────────────────────────────────

test("入口常量：name/inject 稳定", () => {
  assert.equal(name, "ultramath");
  assert.deepEqual(inject, ["systemPrompt"]);
});

test("Config 默认值：enabled=true、announceToAgent=false、skillRoot=''", () => {
  const resolved = Config({});
  assert.equal(resolved.enabled, true);
  assert.equal(resolved.announceToAgent, false);
  assert.equal(resolved.skillRoot, "");
});

test("Config: 非法类型被拒", () => {
  assert.throws(() => Config({ enabled: "yes" }));
  assert.throws(() => Config({ skillRoot: 42 }));
});

test("ultramathGuidance: 文案含技能根、模型库与 Phase 0–4", () => {
  const text = ultramathGuidance(join(FAKE_HOME, "skills", "ultramath"));
  assert.ok(text.includes("ultramath"));
  assert.ok(text.includes("模型库"));
  assert.ok(text.includes("Phase 0"));
  assert.ok(text.length < 600, "公告应保持精简（≤约 120 token）");
});

test("bundledSkillSourceRoot: 指向包含 SKILL.md 的包根", () => {
  const root = bundledSkillSourceRoot();
  assert.ok(existsSync(join(root, "SKILL.md")));
  assert.ok(existsSync(join(root, "skills", "模型库")));
});

// ── apply()：真实 ctx 形状的端到端契约 ─────────────────────────────────────

/** 构造最小 ctx：只有 logger 与 systemPrompt.section。 */
function fakeCtx() {
  const sections = [];
  return {
    sections,
    logger: { info() {}, warn() {} },
    systemPrompt: {
      section(spec) {
        sections.push(spec);
        return () => {
          const index = sections.indexOf(spec);
          if (index !== -1) sections.splice(index, 1);
        };
      },
    },
    effect(factory) {
      this.disposers = this.disposers ?? [];
      this.disposers.push(factory());
    },
  };
}

/** 用临时 DSH_HOME 跑一次 apply，返回 ctx 与技能落位目录。 */
async function applyWith(home, config) {
  const previous = process.env.DSH_HOME;
  process.env.DSH_HOME = home;
  try {
    const ctx = fakeCtx();
    apply(ctx, config);
    return { ctx, skillDir: join(home, "skills", "ultramath") };
  } finally {
    if (previous === undefined) delete process.env.DSH_HOME;
    else process.env.DSH_HOME = previous;
  }
}

test("apply: 默认把技能同步到 <DSH_HOME>/skills/ultramath 且不注入公告", async () => {
  const home = workspace("um-apply-");
  const { ctx, skillDir } = await applyWith(home, {});
  assert.ok(existsSync(join(skillDir, "SKILL.md")));
  assert.ok(existsSync(join(skillDir, "模型库", "凸优化与非线性规划.md")));
  assert.ok(existsSync(join(skillDir, "scripts", "check_latex_log.py")));
  assert.equal(ctx.sections.length, 0, "announceToAgent 默认 false 时不应有 systemPrompt 区块");
  assert.equal(ctx.disposers.length, 1, "应注册一个清理 effect");
});

test("apply: announceToAgent=true 时注入一次公告，dispose 后清空", async () => {
  const home = workspace("um-apply-");
  const { ctx, skillDir } = await applyWith(home, { announceToAgent: true });
  assert.equal(ctx.sections.length, 1);
  assert.equal(ctx.sections[0].name, "plugin:dsh-ultramath");
  assert.ok(ctx.sections[0].text.includes(skillDir));
  ctx.disposers[0]();
  assert.equal(ctx.sections.length, 0);
});

test("apply: enabled=false 时不同步也不注入", async () => {
  const home = workspace("um-apply-");
  const { ctx, skillDir } = await applyWith(home, { enabled: false, announceToAgent: true });
  assert.equal(existsSync(skillDir), false);
  assert.equal(ctx.sections.length, 0);
});

test("apply: 自定义 skillRoot（含 ~ 展开）生效", async () => {
  const home = workspace("um-apply-");
  const custom = join(home, "custom-skills");
  const { ctx } = await applyWith(home, { skillRoot: custom, announceToAgent: true });
  assert.ok(existsSync(join(custom, "ultramath", "SKILL.md")));
  assert.equal(ctx.sections.length, 1);
});

