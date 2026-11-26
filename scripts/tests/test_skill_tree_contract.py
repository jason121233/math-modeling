# -*- coding: utf-8 -*-
"""技能树契约：lib/index.js 审计清单 ↔ 真实 import 图 ↔ SKILL_ROOT 引用。

三件事必须同时成立，否则插件启动时会把一份"缺件"的技能树落位到
``~/.dsh/skills/ultramath``，模型一路跑到 Phase 3/4 才发现脚本不存在：

1. ``lib/index.js`` 的 ``REQUIRED_SKILL_FILES`` 里每一项在仓库里都真实存在；
2. 每个 CLI（``scripts/review_loop`` 里带 ``__main__`` 的模块与 ``scripts/check_*.py``）
   的 import 闭包 + 子进程调用的随包脚本，全部落在审计清单内；
3. 审稿清单里没有"孤儿"（没有任何入口可达的 review_loop 模块），避免清单越积越多；
4. SKILL.md / presets / 模板 / 模型库里出现的每个 ``$SKILL_ROOT/<path>`` 引用，
   在**同步后的技能树布局**里都解析得到——技能树只带 ``SKILL.md``、``模型库/``、
   ``templates/``、``values/``、``scripts/check_*.py``、``scripts/verify_sources.py``、
   ``scripts/review_loop/``。
"""

from __future__ import annotations

import ast
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

REPO_ROOT = support.REPO_ROOT
LIB_INDEX = REPO_ROOT / "lib" / "index.js"
REVIEW_LOOP = REPO_ROOT / "scripts" / "review_loop"
CHECKER_RE = re.compile(r"^check_[A-Za-z0-9_-]+\.py$")

# 与 lib/index.js 的 stageSkillTree 保持一致：仓库路径 → 技能树相对路径。
SKILL_PARTS = {"skills/模型库": "模型库", "templates": "templates", "values": "values"}


def required_skill_files() -> list[str]:
    """从 lib/index.js 解析 REQUIRED_SKILL_FILES（单一事实来源，不在测试里复制一份）。"""
    text = LIB_INDEX.read_text(encoding="utf-8")
    match = re.search(r"export const REQUIRED_SKILL_FILES = \[(.*?)\];", text, re.S)
    if match is None:
        raise AssertionError("lib/index.js 里找不到 REQUIRED_SKILL_FILES 数组")
    return re.findall(r'"([^"]+)"', match.group(1))


def local_imports(path: Path) -> set[str]:
    """提取模块对 review_loop 内部模块的依赖（from review_loop.X / import review_loop.X / from review_loop import X）。"""
    names = {p.stem for p in REVIEW_LOOP.glob("*.py")}
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8-sig"))):
        if isinstance(node, ast.Import):
            for alias in node.names:
                parts = alias.name.split(".")
                if parts[0] == "review_loop" and len(parts) > 1 and parts[1] in names:
                    found.add(parts[1])
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                parts = node.module.split(".")
                if node.level and parts[0] in names:
                    found.add(parts[0])
                elif parts[0] == "review_loop" and len(parts) > 1 and parts[1] in names:
                    found.add(parts[1])
            else:
                found.update(alias.name for alias in node.names if alias.name in names)
    return found


def subprocess_scripts(path: Path) -> set[str]:
    """提取以子进程方式调用的随包脚本名，如 _run_checker(scripts_dir, "check_figures.py", ...)。"""
    return set(re.findall(r'_run_checker\([^,]+,\s*"([^"]+\.py)"', path.read_text(encoding="utf-8-sig")))


def cli_modules() -> dict[str, Path]:
    """可当命令行跑的随包 Python 脚本：review_loop 里带 __main__ 的模块 + 顶层 check_*.py。"""
    modules = {p.stem: p for p in REVIEW_LOOP.glob("*.py") if '__name__ == "__main__"' in p.read_text(encoding="utf-8-sig")}
    for checker in sorted((REPO_ROOT / "scripts").glob("check_*.py")):
        modules[f"scripts/{checker.name}"] = checker
    return modules


def resolve_in_skill_tree(rel: str, *, as_dir: bool = False) -> bool:
    """判断技能树相对路径在同步后的布局里是否存在（文件，或 as_dir 时的目录）。"""
    rel = rel.strip().strip("`\"'")
    if not rel or rel.startswith("/"):
        return False
    head, _, _ = rel.partition("/")
    target: Path | None
    if head == "SKILL.md":
        target = REPO_ROOT / "SKILL.md"
    elif head in SKILL_PARTS.values():
        source = next(key for key, value in SKILL_PARTS.items() if value == head)
        target = REPO_ROOT.joinpath(*source.split("/"), *rel.split("/")[1:])
    elif head == "scripts":
        parts = rel.split("/")
        if len(parts) == 1:
            target = REPO_ROOT / "scripts"  # 技能树里的 scripts/ 目录本身（只装下面两类）
        elif len(parts) == 2 and CHECKER_RE.match(parts[1]):
            target = REPO_ROOT.joinpath(*parts)
        elif rel == "scripts/verify_sources.py":
            target = REPO_ROOT.joinpath(*parts)
        elif len(parts) > 2 and parts[1] == "review_loop":
            target = REPO_ROOT.joinpath(*parts)
        else:
            return False  # scripts/ 下其余脚本（bench、tests、*.mjs…）不进技能树
    else:
        return False  # benchmarks/ docs/ presets/ 等不进技能树
    return target.is_dir() if as_dir else target.is_file()


def guidance_sources() -> list[Path]:
    """会写进技能树、或约束模型运行期行为的文件。"""
    sources = [REPO_ROOT / "SKILL.md", REPO_ROOT / "README.md", REPO_ROOT / "AGENTS.md"]
    for pattern in ("presets/**/*.yml", "templates/**/*.md", "templates/**/*.tex", "templates/**/*.py",
                    "skills/**/*.md", "docs/*.md", "benchmarks/**/*.md", "benchmarks/**/*.json"):
        sources.extend(p for p in REPO_ROOT.glob(pattern) if "__pycache__" not in p.parts)
    return sorted(p for p in sources if p.is_file())


class RequiredListTests(unittest.TestCase):
    def test_every_required_file_exists_in_repo(self) -> None:
        missing = [rel for rel in required_skill_files() if not (REPO_ROOT.joinpath(*rel.split("/"))).is_file()]
        self.assertEqual(missing, [], "审计清单引用了仓库里不存在的文件")

    def test_required_list_covers_every_cli_closure(self) -> None:
        required = set(required_skill_files())
        for name, path in cli_modules().items():
            with self.subTest(cli=name):
                needed = {f"scripts/review_loop/{dep}.py" for dep in local_imports(path)}
                needed |= {f"scripts/{script}" for script in subprocess_scripts(path)}
                # check_*.py 自身也依赖 review_loop.common（见各文件顶部的 from review_loop.common import …）。
                self.assertLessEqual(needed - required, set(), f"{name} 依赖了审计清单之外的文件")

    def test_review_loop_entry_points_are_all_required(self) -> None:
        required = set(required_skill_files())
        for stem, path in cli_modules().items():
            if path.parent == REVIEW_LOOP:
                self.assertIn(f"scripts/review_loop/{stem}.py", required, f"CLI {stem}.py 不在审计清单里")

    def test_no_orphan_module_in_required_list(self) -> None:
        """清单里的 review_loop 模块必须要么是 CLI、要么被某个 CLI 的 import 闭包引用。"""
        reachable: set[str] = {"__init__"}  # 包标记，由 Python 隐式加载
        for _, path in cli_modules().items():
            if path.parent == REVIEW_LOOP:
                reachable.add(path.stem)  # check_*.py 在 scripts/ 顶层，不属于 review_loop 模块集合
            stack = list(local_imports(path))
            while stack:
                stem = stack.pop()
                if stem in reachable:
                    continue
                reachable.add(stem)
                stack.extend(local_imports(REVIEW_LOOP / f"{stem}.py"))
        listed = {Path(rel).stem for rel in required_skill_files() if rel.startswith("scripts/review_loop/") and rel.endswith(".py")}
        self.assertEqual(sorted(listed - reachable), [], "审计清单里存在没有任何入口可达的模块")
        self.assertEqual(sorted(reachable - listed), [], "有入口可达的 review_loop 模块没进审计清单")

    def test_schema_data_file_is_shipped_and_loaded(self) -> None:
        # schema.py 在运行期读取随包的 findings_schema.json（与模块同目录），缺了它 adjudicate/engine 无法校验。
        self.assertIn("scripts/review_loop/findings_schema.json", required_skill_files())
        self.assertIn("findings_schema.json", (REVIEW_LOOP / "schema.py").read_text(encoding="utf-8"))


class SkillRootReferenceTests(unittest.TestCase):
    # 路径-token 的终止符：空白、引号、反引号、竖线与中英文右括号/句读。
    TOKEN = r"[^\s`\"'|，。；、）)】》«»（(]+"

    def test_skill_root_file_references_resolve(self) -> None:
        pattern = re.compile(r"SKILL_ROOT\}?/(" + self.TOKEN + r")")
        dangling: dict[str, set[str]] = {}
        for source in guidance_sources():
            for number, line in enumerate(source.read_text(encoding="utf-8-sig").splitlines(), start=1):
                for match in pattern.finditer(line):
                    ref = match.group(1)
                    if ref.endswith("/"):
                        continue  # 目录引用由下一条用例覆盖
                    if "<" in ref or "{" in ref or "…" in ref or "*" in ref:
                        continue  # 含占位符，由下下一条用例覆盖
                    if not resolve_in_skill_tree(ref):
                        dangling.setdefault(ref, set()).add(f"{source.relative_to(REPO_ROOT)}:{number}")
        self.assertEqual(
            {ref: sorted(where) for ref, where in dangling.items()}, {},
            "以下 $SKILL_ROOT 引用在同步后的技能树里不存在（要么补进技能树，要么改掉引用）",
        )

    def test_skill_root_directory_references_resolve(self) -> None:
        pattern = re.compile(r"SKILL_ROOT\}?/(" + self.TOKEN + r"/)(?=[\s`\"'|，。；、）)】》«»]|$)")
        dangling: dict[str, set[str]] = {}
        for source in guidance_sources():
            for number, line in enumerate(source.read_text(encoding="utf-8-sig").splitlines(), start=1):
                for match in pattern.finditer(line):
                    ref = match.group(1)[:-1]
                    if not resolve_in_skill_tree(ref, as_dir=True):
                        dangling.setdefault(ref, set()).add(f"{source.relative_to(REPO_ROOT)}:{number}")
        self.assertEqual({ref: sorted(where) for ref, where in dangling.items()}, {}, "$SKILL_ROOT 目录引用不存在")

    def test_placeholder_references_keep_a_real_static_prefix(self) -> None:
        """`$SKILL_ROOT/templates/论文/<文件>.tex` 这类写法：去掉占位部分后的静态前缀目录必须存在。"""
        pattern = re.compile(r"SKILL_ROOT\}?/(" + self.TOKEN + r")")
        dangling: dict[str, set[str]] = {}
        for source in guidance_sources():
            for number, line in enumerate(source.read_text(encoding="utf-8-sig").splitlines(), start=1):
                for match in pattern.finditer(line):
                    ref = match.group(1)
                    if not any(mark in ref for mark in ("<", "{", "…", "*")):
                        continue
                    static = re.split(r"[<{…*]", ref)[0]
                    if static.endswith("/"):
                        static = static[:-1]
                    if not static:
                        # 占位符就是整条路径（文档里描述约定时写的 "$SKILL_ROOT/<path>"）：
                        # 技能根目录必存在，没有静态前缀可校验。
                        continue
                    # 占位符就是文件名本身 → 检查所在目录；占位符在目录段 → 检查静态前缀目录。
                    if not resolve_in_skill_tree(static, as_dir=True):
                        dangling.setdefault(ref, set()).add(f"{source.relative_to(REPO_ROOT)}:{number}")
        self.assertEqual({ref: sorted(where) for ref, where in dangling.items()}, {}, "占位引用的静态前缀目录不存在")

    def test_runtime_guidance_does_not_mention_unsynced_scripts(self) -> None:
        """SKILL.md 与预设里出现的 scripts/*.py 必须是随技能树同步的那两类（check_*.py / review_loop/）。"""
        pattern = re.compile(r"(?<![\w/.-])scripts/((?:review_loop/)?[A-Za-z0-9_./-]+\.py)")
        offenders: set[str] = set()
        for source in [REPO_ROOT / "SKILL.md", *sorted((REPO_ROOT / "presets").rglob("*.yml"))]:
            for match in pattern.finditer(source.read_text(encoding="utf-8-sig")):
                rel = "scripts/" + re.sub(r"/+", "/", match.group(1))
                if "<" in rel or "{" in rel or "*" in rel:
                    continue
                if not resolve_in_skill_tree(rel):
                    offenders.add(f"{source.relative_to(REPO_ROOT)} -> {rel}")
        self.assertEqual(sorted(offenders), [], "运行期指南引用了不会进技能树的脚本")


if __name__ == "__main__":
    unittest.main()
