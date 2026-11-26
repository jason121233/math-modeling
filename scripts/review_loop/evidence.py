"""证据执行器 — 真跑 finding.evidence 验证 claim。

约定: 证据命令退出码 == ``evidence_expect_exit``（默认 0）= claim 为真(问题确实存在)。
"证伪"退出码 = claim 被驳回（默认语义下是 1；门禁语义 ``evidence_expect_exit=1`` 下是 0——
门禁脚本退出码 0 表示"检查通过"，等于说 reviewer 报的问题并不存在）。
其余退出码（2 输入错误 / 3 跳过 / 崩溃信号）与超时 = 证据不可用，**既不证实也不证伪**。
BLOCK/MAJOR 必须有证据;NOTE/MINOR 不需要。此约定是"可验证性优先"的基石。

安全模型（v0.7.4）:
- 命令来自 LLM 产出的 findings JSON，因此**禁止 shell=True**；
- 字符串命令用 shlex/JSON 数组拆成 argv，绝不经由 shell 解释；
- 白名单: 只允许 ``python <本包 scripts/ 内的只读 .py>`` 与 ``git`` 只读子命令，
  其余一律返回 ``{"status": "rejected", ...}``。进白名单的唯一标准是
  **"只读，且退出码能编码断言成立/不成立"**——成功就退出 0 的工具（state/freeze_stamp/
  adjudicate、没有 ``__main__`` 的库模块、恒为 0 的 ``git status/log``）拿来做证据，
  等于什么都没查也能把断言"证实"，所以一律不放行：
  - 默认随包 scripts/ 下只放行 ``check_latex_log/check_figures/check_ai_taste`` 与
    review_loop 的 ``verify_all/blind_review/gates``（显式名单，新增脚本默认拒绝，
    由 test_evidence 保证名单与包内 ``check_*.py`` 一致）；
    显式传入 ``--scripts-dir`` 时视为可信覆盖，放行该目录内任意 .py；
  - git 只放行带判定选项的只读形式（``diff --exit-code/--quiet``、``grep``、
    ``ls-files --error-unmatch``、``cat-file -e``、``rev-parse --verify``、
    ``show-ref --verify``、``describe --exact-match``），退出码 1 = 条件不成立；
  - 脚本参数拒绝写文件类开关（``--report``/``--output``/``--out``…），证据命令只读；
  - git 子命令后的参数拒绝 ``--output``/``--ext-diff``/``--textconv``/``--filters``/
    ``--no-index``/``-O`` 等"可写文件或触发外部程序"的选项，``--submodule=`` 只允许
    ``short``（``diff/log`` 会在子模块内再跑 git，子模块自己的配置不受下面这项检查）；
    git 可执行文件用 ``shutil.which`` 解析成绝对路径（Windows 的 CreateProcess 会先搜
    当前目录，工作区自带的 git.exe 不能被执行）；
  - 工作区 ``.git/config`` 含 ``filter.*``/``credential.*``/``pager.*``/``diff.external``/
    ``diff.*.command|textconv``/``core.sshcommand|hookspath|editor|askpass``/
    ``core.alternaterefscommand``/``diff.submodule`` 等可执行配置时拒绝执行——被审仓库
    不能借 git 的过滤器/钩子在评审机上跑命令（``core.fsmonitor``、``core.pager`` 运行时
    已覆盖，不在此列）；子进程环境先丢弃全部 ``GIT_*`` 变量再写入安全值，
    ``GIT_EXTERNAL_DIFF``/``GIT_CONFIG_KEY_*``/``GIT_TRACE*`` 等环境注入一律失效；
  - 运行时追加 ``GIT_OPTIONAL_LOCKS=0``（status 不回写 index）、``GIT_PAGER=cat``、
    ``GIT_TERMINAL_PROMPT=0``，并对 git 命令前置 ``-c core.fsmonitor=false --no-pager``；
- 超时按进程树终止（Windows ``CREATE_NEW_PROCESS_GROUP`` + ``taskkill /T /F``，
  POSIX ``start_new_session=True`` + ``os.killpg``），并验证进程确已退出。

退出码（CLI）: 0 命令证实 / 1 命令被证伪或被拒绝 / 2 参数错误 / 3 证据不可用。
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
from pathlib import Path
from typing import Any

_SCRIPTS_DIR = Path(__file__).resolve().parent.parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from review_loop.common import (  # noqa: E402
    EXIT_FAIL,
    EXIT_INPUT,
    EXIT_OK,
    EXIT_SKIP,
    decode_output,
    print_json,
    setup_stdio,
)

setup_stdio()

# git 只读子命令白名单（写操作一律拒绝）。
# 只收录"退出码能表达条件成立/不成立"的子命令：status/log/show/blame/ls-tree 等恒为 0，
# 拿来做证据等于什么都没查也能证实断言，故不放行（取证可以用它们，但别写进 evidence_command）。
READONLY_GIT_SUBCOMMANDS = frozenset({"diff", "grep", "ls-files", "rev-parse", "cat-file", "show-ref", "describe"})

# 各子命令必须带的判定选项：带了退出码才有含义（1 = 条件不成立），否则恒为 0。
# grep 不在此表：它天然以 0=找到 / 1=没找到 退出。
_GIT_VERDICT_OPTIONS: dict[str, tuple[str, ...]] = {
    "diff": ("--exit-code", "--quiet"),
    "ls-files": ("--error-unmatch",),
    "cat-file": ("-e", "--exists"),
    "rev-parse": ("--verify",),
    "show-ref": ("--verify",),
    "describe": ("--exact-match",),
}

# git 子命令后不允许出现的选项前缀/精确项：写文件、调外部 diff/textconv/过滤器、
# 绕开仓库边界、在子模块内再跑 git、拉起 pager
_REJECTED_GIT_PREFIXES = (
    "--output",
    "--ext-diff",
    "--textconv",
    "--filters",
    "--no-index",
    "--open-files-in-pager",
    "--recurse-submodules",
)
_REJECTED_GIT_EXACT = frozenset(
    {"-O", "--exec-path", "--config-env", "--git-dir", "--work-tree", "--namespace", "--super-prefix", "--paginate", "-c"}
)

# 工作区 .git/config 里一旦出现就会在只读 git 命令中执行外部程序（或在子模块内再跑 git）的配置键
# （精确名；前缀另判）。core.fsmonitor / core.pager 不在此列：运行时已用
# ``-c core.fsmonitor=false --no-pager`` 覆盖。
_GIT_CONFIG_RISK_EXACT = frozenset(
    {
        "core.sshcommand",
        "core.hookspath",
        "core.editor",
        "core.askpass",
        "core.alternaterefscommand",
        "sequence.editor",
        "diff.external",
        "diff.submodule",
    }
)

# 解释器别名 → 统一映射到当前解释器，避免 PATH 里 python 指向别的环境
_PYTHON_NAMES = frozenset({"python", "python.exe", "python3", "python3.exe", "py", "py.exe"})

# 默认随包 scripts/ 下允许作为证据执行的成员——**显式白名单，默认拒绝**。
# 进表前提只有一条：只读，且退出码能编码"断言成立/不成立"（0 通过 / 1 不通过 / 2 输入错误 / 3 不可验证）。
# v0.7.4 收紧，以下一律不再放行：
# - common / consistency / schema：纯库模块，没有 __main__，被当脚本执行时什么都不做就退出 0；
# - state / freeze_stamp / adjudicate：成功一律退出 0，拿来做证据等于"什么都没查也能证实断言"，
#   adjudicate 还会嵌套执行其它证据命令（内层被拒不影响它退出 0）；
# - evidence：嵌套代理——内层命令被安全策略拒绝也退出 1，外层按 expect_exit=1 就成了"证实"；
# - engine / calibrate / bench / fetch / tests：会写文件或联网。
_READONLY_PACKAGE_SCRIPTS = frozenset({"verify_all.py", "blind_review.py", "gates.py"})
_READONLY_CHECK_SCRIPTS = frozenset({
    "check_latex_log.py", "check_figures.py", "check_ai_taste.py",
    "check_citations.py", "check_numbers.py", "check_chain.py",
    "check_knowledge_source.py",
})

# 脚本参数里不允许出现的前缀：这些开关会把结果写到任意路径，证据命令必须只读
_REJECTED_SCRIPT_PREFIXES = ("--report", "--output", "--out", "--write", "--save", "--export", "--json-path")

# 命令中的 shell 元字符（即使 shell=False 也拒绝，防止把管道误当命令）
_REJECTED_TOKENS = frozenset({"|", "||", "&&", ";", ">", ">>", "<", "&"})

_REFUTED_EXIT = 1  # 默认语义下"claim 被证伪"的退出码


def _is_python(executable: str) -> bool:
    """判断 argv[0] 是否为 Python 解释器（含绝对路径形式）。"""
    name = Path(executable).name.lower()
    if name in _PYTHON_NAMES:
        return True
    try:
        return Path(executable).resolve() == Path(sys.executable).resolve()
    except OSError:
        return False


def split_command(command: str | list[str]) -> list[str]:
    """把字符串命令拆成 argv。

    - 已是 list 时原样返回（程序内调用方传 argv 列表）；
    - 以 ``[`` 开头的字符串先按 JSON 数组解析（标准双引号 JSON，findings 里可这样写）；
    - 其余用 shlex：Windows 用 posix=False 保留反斜杠路径，再手工去引号。
    """
    if isinstance(command, list):
        return [str(item) for item in command]
    text = str(command).strip()
    if not text:
        return []
    if text.startswith("["):
        try:
            parsed = json.loads(text)
        except ValueError:
            parsed = None
        if isinstance(parsed, list) and all(isinstance(item, (str, int, float)) for item in parsed):
            return [str(item) for item in parsed]
    posix = os.name != "nt"
    try:
        tokens = shlex.split(text, posix=posix)
    except ValueError:
        # 引号不闭合时退回空白切分，后续白名单仍会兜底
        tokens = text.split()
    expanded = [token[1:-1] if len(token) >= 2 and token[0] == token[-1] and token[0] in "\"'" else token for token in tokens]
    return [token for token in expanded if token]


def _resolve_python_script(script_arg: str, scripts_dir: Path) -> Path | None:
    """把脚本参数解析为 scripts/ 内的真实 .py 文件；越界/不存在返回 None。"""
    root = scripts_dir.resolve()
    raw = Path(script_arg)
    candidates: list[Path] = []
    if raw.is_absolute():
        candidates.append(raw)
    else:
        parts = raw.parts
        if parts and parts[0].lower() == "scripts":
            raw = Path(*parts[1:])
        candidates.append(root / raw)
        candidates.append(root / raw.name)
    for candidate in candidates:
        try:
            resolved = candidate.resolve()
        except OSError:
            continue
        if resolved.suffix.lower() != ".py" or not resolved.is_file():
            continue
        try:
            resolved.relative_to(root)
        except ValueError:
            continue
        return resolved
    return None


def _script_is_readonly(script: Path, trusted_override: bool) -> bool:
    """默认随包 scripts/ 只放行显式白名单里的只读检查器；显式 --scripts-dir 视为可信覆盖。"""
    if trusted_override:
        return True
    name = script.name.lower()
    if script.parent == _SCRIPTS_DIR:
        return name in _READONLY_CHECK_SCRIPTS
    return script.parent == _SCRIPTS_DIR / "review_loop" and name in _READONLY_PACKAGE_SCRIPTS


def _rejected_script_option(argv: list[str]) -> str | None:
    """脚本参数里出现写文件类开关即拒绝。"""
    for token in argv:
        lowered = token.lower()
        if lowered.startswith(_REJECTED_SCRIPT_PREFIXES):
            return token
    return None


def validate_command(
    command: str | list[str],
    scripts_dir: Path | str | None = None,
) -> tuple[list[str] | None, str | None]:
    """白名单校验命令，返回 ``(规范化 argv, None)`` 或 ``(None, 拒绝原因)``。"""
    argv = split_command(command)
    if not argv:
        return None, "空命令"
    rejected = [token for token in argv if token in _REJECTED_TOKENS or any(op in token for op in (";", "|", "&", "`", "$("))]
    if rejected:
        return None, f"命令含 shell 运算符，禁止执行: {' '.join(rejected)}"

    executable, *rest = argv
    trusted_override = scripts_dir is not None
    root = Path(scripts_dir).resolve() if scripts_dir else _SCRIPTS_DIR

    if _is_python(executable):
        if not rest:
            return None, "python 后必须跟本包 scripts/ 内的 .py 脚本"
        script = _resolve_python_script(rest[0], root)
        if script is None:
            return None, f"脚本不在本包 scripts/ 内或不存在: {rest[0]}"
        if not _script_is_readonly(script, trusted_override):
            return None, (
                f"脚本 {script.name} 不在证据白名单内（它要么会写文件/联网，要么成功时恒为退出码 0、"
                "证明不了任何断言）。只放行只读检查器："
                f"{'/'.join(sorted(_READONLY_CHECK_SCRIPTS))} 与 review_loop 的 "
                f"{'/'.join(sorted(_READONLY_PACKAGE_SCRIPTS))}"
            )
        bad_option = _rejected_script_option(rest[1:])
        if bad_option is not None:
            return None, f"证据命令必须只读，拒绝写文件类参数: {bad_option}"
        return [sys.executable, str(script), *rest[1:]], None

    if Path(executable).name.lower() in {"git", "git.exe"}:
        if not rest:
            return None, "git 需要只读子命令"
        subcommand = rest[0]
        if subcommand not in READONLY_GIT_SUBCOMMANDS:
            allowed = "、".join(sorted(READONLY_GIT_SUBCOMMANDS))
            return None, f"git 子命令不在只读白名单: {subcommand}（允许: {allowed}）"
        options = rest[1:]
        for token in options:
            # ``--exec-path=/tmp`` 与 ``--exec-path /tmp`` 等价，按 ``=`` 前的选项名判定
            head = token.split("=", 1)[0]
            if head in _REJECTED_GIT_EXACT or head.startswith(_REJECTED_GIT_PREFIXES):
                return None, f"git 参数不在只读范围（可写文件或触发外部程序）: {token}"
            if token.startswith("--submodule=") and token != "--submodule=short":
                return None, (
                    f"git 参数不在只读范围（--submodule=diff/log 会在子模块内再跑 git，"
                    f"子模块自己的 diff.external/textconv 配置不受检查）: {token}"
                )
        required = _GIT_VERDICT_OPTIONS.get(subcommand)
        if required and not any(token in required for token in options):
            return None, (
                f"git {subcommand} 不带 {'/'.join(required)} 时退出码恒为 0，证明不了任何断言；"
                f"请写成 git {subcommand} {required[0]} …（退出码 1 = 条件不成立）"
            )
        return ["git", *rest], None

    return None, (
        "命令不在白名单内（仅允许 python <本包 scripts/ 内的只读检查器> 与带判定选项的 git 只读子命令）: "
        f"{executable}"
    )


def _resolve_git(workspace: Path) -> tuple[Path | None, str | None]:
    """解析 git 可执行文件为绝对路径；找不到或落在工作区内时返回拒绝原因。"""
    found = shutil.which("git")
    if not found:
        return None, "git 不在 PATH 中，无法执行 git 证据命令"
    try:
        resolved = Path(found).resolve()
        resolved.relative_to(Path(workspace).resolve())
    except OSError:
        return None, f"git 路径无法解析: {found}"
    except ValueError:
        return resolved, None  # 不在工作区内：正常
    return None, f"git 解析到工作区内部（{resolved}），拒绝执行以防可执行文件被调包"


def _git_local_config_risk(workspace: Path, git: Path) -> str | None:
    """工作区仓库的本地配置若含会在只读命令中执行外部程序的键，返回首个风险键名。"""
    try:
        proc = subprocess.run(
            [str(git), "-C", str(workspace), "config", "--local", "--name-only", "--list"],
            capture_output=True,
            timeout=15,
            check=False,
            env=_git_env(),
        )
    except (OSError, subprocess.SubprocessError):
        return None  # 不是仓库或 git 异常：交给后续命令自己失败
    if proc.returncode != 0:
        return None
    for raw_line in decode_output(proc.stdout, b"")[0].splitlines():
        key = raw_line.strip().lower()
        if not key:
            continue
        if key in _GIT_CONFIG_RISK_EXACT:
            return key
        if key.startswith("filter.") or key.startswith("credential.") or key.startswith("pager."):
            return key
        if key.startswith("diff.") and key.endswith((".command", ".textconv")):
            return key
    return None


def _git_env() -> dict[str, str]:
    """git 子进程环境：不回写 index、不拉 pager、不交互。

    先丢弃继承来的全部 ``GIT_*``：``GIT_EXTERNAL_DIFF``（等价于 diff.external）、
    ``GIT_CONFIG_COUNT``/``GIT_CONFIG_KEY_*``（环境注入配置，优先级高于 ``-c``）、
    ``GIT_TRACE*``（往任意路径写 trace 文件）、``GIT_DIR``/``GIT_INDEX_FILE`` 等都会让
    上面的配置检查落空。
    """
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("GIT_")}
    env["GIT_OPTIONAL_LOCKS"] = "0"
    env["GIT_PAGER"] = "cat"
    env["PAGER"] = "cat"
    env["GIT_TERMINAL_PROMPT"] = "0"
    return env


def kill_process_tree(proc: subprocess.Popen[bytes], wait_seconds: float = 5.0) -> bool:
    """终止进程及其子进程树，返回是否确认已退出。"""
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                capture_output=True,
                timeout=10,
                check=False,
            )
        else:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except ProcessLookupError:
                pass
    except (OSError, subprocess.SubprocessError):
        try:
            proc.kill()
        except OSError:
            pass
    try:
        proc.wait(timeout=wait_seconds)
        return True
    except subprocess.TimeoutExpired:
        return False


def _classify(returncode: int | None, expect_exit: int) -> str:
    """按退出码判定：等于 expect_exit → PASS；等于"证伪码" → FAIL；其余 → UNAVAILABLE。"""
    if returncode is None:
        return "UNAVAILABLE"
    if returncode == expect_exit:
        return "PASS"
    refuted = 0 if expect_exit != 0 else _REFUTED_EXIT
    if returncode == refuted:
        return "FAIL"
    return "UNAVAILABLE"  # 2 输入错误 / 3 跳过 / 128+ 被信号杀死：没完成判定，不等于证伪


def run_evidence(
    workspace: Path,
    command: str | list[str],
    timeout: int = 120,
    scripts_dir: Path | str | None = None,
    expect_exit: int = 0,
) -> dict[str, Any]:
    """在 workspace 内执行证据命令,返回 PASS/FAIL/UNAVAILABLE/rejected 判定。

    ``expect_exit``：退出码等于它表示 claim 成立（默认 0；门禁类脚本写 1）。
    """
    argv, reason = validate_command(command, scripts_dir)
    if argv is None:
        return {
            "status": "rejected",
            "exit_code": None,
            "detail": f"命令被白名单拒绝: {reason}",
        }
    expect = 1 if expect_exit else 0
    workspace = Path(workspace)
    env = os.environ.copy()
    if argv[0] == "git":
        git_path, git_reason = _resolve_git(workspace)
        if git_path is None:
            return _unavailable(git_reason or "git 不可用")
        risk = _git_local_config_risk(workspace, git_path)
        if risk:
            return _unavailable(
                f"工作区 .git/config 含可执行配置 {risk}（filter/diff.external/pager/credential 等），拒绝执行 git 证据命令"
            )
        argv = [str(git_path), "-c", "core.fsmonitor=false", "--no-pager", *argv[1:]]
        env = _git_env()
    kwargs: dict[str, Any] = {}
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    try:
        proc = subprocess.Popen(
            argv,
            cwd=str(workspace),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            **kwargs,
        )
    except OSError as error:
        return _unavailable(f"无法执行: {error}")

    try:
        stdout, stderr = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        killed = kill_process_tree(proc)
        try:
            stdout, stderr = proc.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            stdout, stderr = b"", b""
        alive = proc.poll() is None
        state = "进程树已终止" if killed and not alive else f"进程可能仍在运行(pid={proc.pid})"
        return _unavailable(f"命令超时({timeout}s),{state}")

    text, error_text = decode_output(stdout, stderr)
    tail = _tail_lines(text + error_text, limit=5)
    status = _classify(proc.returncode, expect)
    return {
        "status": status,
        "exit_code": proc.returncode,
        "detail": tail,
        "argv": argv,
        "expect_exit": expect,
    }


def _tail_lines(text: str, limit: int) -> str:
    """截取输出末尾 N 行,防止长输出撑爆上下文。"""
    lines = [line for line in text.strip().splitlines() if line.strip()]
    return "\n".join(lines[-limit:])


def _unavailable(reason: str) -> dict[str, Any]:
    """构造不可用判定(无命令/超时/执行失败/安全拒绝)。"""
    return {"status": "UNAVAILABLE", "exit_code": None, "detail": reason}


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="证据命令执行器（白名单 argv，绝不经过 shell）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "白名单: python <本包 scripts/ 内的只读检查器>（check_latex_log/check_figures/check_ai_taste、\n"
            "verify_all/blind_review/gates）与带判定选项的 git 只读子命令；其余返回 status=rejected。\n"
            "退出码: 0 命令证实 / 1 命令被证伪或被拒绝 / 2 参数错误 / 3 证据不可用。"
        ),
    )
    parser.add_argument("command", nargs="?", help="证据命令，如 \"python scripts/check_latex_log.py 论文.log\"")
    parser.add_argument("--workspace", default=".", help="命令工作目录(默认当前目录)")
    parser.add_argument("--scripts-dir", default=None, help="本包 scripts/ 目录(默认自动定位；显式指定视为可信覆盖)")
    parser.add_argument("--timeout", type=int, default=120, help="超时秒数(默认 120)")
    parser.add_argument("--expect-exit", type=int, default=0, choices=(0, 1), help="退出码等于该值表示 claim 成立(默认 0；门禁类脚本用 1)")
    parser.add_argument("--check", action="store_true", help="只做白名单校验，不执行")
    parser.add_argument("--json", action="store_true", help="输出 JSON(默认行为)")
    return parser


def main() -> None:
    """CLI 入口：校验/执行一条证据命令，输出 JSON。"""
    args = _build_parser().parse_args()
    if not args.command:
        _build_parser().print_help()
        sys.exit(EXIT_INPUT)
    if args.check:
        argv, reason = validate_command(args.command, args.scripts_dir)
        payload = {
            "status": "accepted" if argv is not None else "rejected",
            "argv": argv,
            "detail": reason or "白名单校验通过",
        }
        print_json(payload)
        sys.exit(EXIT_OK if argv is not None else EXIT_FAIL)
    result = run_evidence(
        Path(args.workspace).resolve(),
        args.command,
        timeout=args.timeout,
        scripts_dir=args.scripts_dir,
        expect_exit=args.expect_exit,
    )
    print_json(result)
    if result["status"] == "PASS":
        sys.exit(EXIT_OK)
    if result["status"] == "UNAVAILABLE":
        sys.exit(EXIT_SKIP)
    sys.exit(EXIT_FAIL)  # FAIL（证伪）与 rejected（被拒绝）都是 1


if __name__ == "__main__":
    main()
