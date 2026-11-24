"""证据执行器 — 真跑 finding.evidence 验证 claim。

约定: 证据命令退出码 0 = claim 为真(问题确实存在);非 0 = claim 未被证实。
BLOCK/MAJOR 必须有证据;NOTE/MINOR 不需要。此约定是"可验证性优先"的基石。

安全模型（v0.7.0）:
- 命令来自 LLM 产出的 findings JSON，因此**禁止 shell=True**；
- 字符串命令用 shlex/JSON 数组拆成 argv，绝不经由 shell 解释；
- 白名单: 只允许 ``python <本包 scripts/ 内的 .py>`` 与 ``git`` 只读子命令，
  其余一律返回 ``{"status": "rejected", ...}``；
- 超时按进程树终止（Windows ``CREATE_NEW_PROCESS_GROUP`` + ``taskkill /T /F``，
  POSIX ``start_new_session=True`` + ``os.killpg``），并验证进程确已退出。

退出码（CLI）: 0 命令通过/校验通过 / 1 命令失败或被拒绝 / 2 参数错误。
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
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
    decode_output,
    print_json,
    setup_stdio,
)

setup_stdio()

# git 只读子命令白名单（写操作一律拒绝）
READONLY_GIT_SUBCOMMANDS = frozenset(
    {
        "status",
        "diff",
        "log",
        "show",
        "grep",
        "ls-files",
        "rev-parse",
        "cat-file",
        "blame",
        "describe",
        "show-ref",
        "for-each-ref",
        "shortlog",
        "ls-tree",
    }
)

# 解释器别名 → 统一映射到当前解释器，避免 PATH 里 python 指向别的环境
_PYTHON_NAMES = frozenset({"python", "python.exe", "python3", "python3.exe", "py", "py.exe"})

# 命令中的 shell 元字符（即使 shell=False 也拒绝，防止把管道误当命令）
_REJECTED_TOKENS = frozenset({"|", "||", "&&", ";", ">", ">>", "<", "&"})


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

    - 已是 list 时原样返回（JSON 数组写法）；
    - 以 ``[`` 开头的字符串先按 JSON 数组解析（findings 里可能有嵌套引号）；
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


def validate_command(
    command: str | list[str],
    scripts_dir: Path | str | None = None,
) -> tuple[list[str] | None, str | None]:
    """白名单校验命令，返回 ``(规范化 argv, None)`` 或 ``(None, 拒绝原因)``。"""
    argv = split_command(command)
    if not argv:
        return None, "空命令"
    rejected = [token for token in argv if token in _REJECTED_TOKENS]
    if rejected:
        return None, f"命令含 shell 运算符，禁止执行: {' '.join(rejected)}"

    executable, *rest = argv
    root = Path(scripts_dir) if scripts_dir else _SCRIPTS_DIR

    if _is_python(executable):
        if not rest:
            return None, "python 后必须跟本包 scripts/ 内的 .py 脚本"
        script = _resolve_python_script(rest[0], root)
        if script is None:
            return None, f"脚本不在本包 scripts/ 内或不存在: {rest[0]}"
        return [sys.executable, str(script), *rest[1:]], None

    if Path(executable).name.lower() in {"git", "git.exe"}:
        if not rest:
            return None, "git 需要只读子命令"
        if rest == ["--version"]:
            return ["git", "--version"], None
        subcommand = rest[0]
        if subcommand not in READONLY_GIT_SUBCOMMANDS:
            allowed = "、".join(sorted(READONLY_GIT_SUBCOMMANDS))
            return None, f"git 子命令不在只读白名单: {subcommand}（允许: {allowed}）"
        return ["git", *rest], None

    return None, (
        "命令不在白名单内（仅允许 python <本包 scripts/*.py> 与 git 只读子命令）: "
        f"{executable}"
    )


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


def run_evidence(
    workspace: Path,
    command: str | list[str],
    timeout: int = 120,
    scripts_dir: Path | str | None = None,
) -> dict[str, Any]:
    """在 workspace 内执行证据命令,返回 PASS/FAIL/UNAVAILABLE/rejected 判定。"""
    argv, reason = validate_command(command, scripts_dir)
    if argv is None:
        return {
            "status": "rejected",
            "exit_code": None,
            "detail": f"命令被白名单拒绝: {reason}",
        }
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
    return {
        "status": "PASS" if proc.returncode == 0 else "FAIL",
        "exit_code": proc.returncode,
        "detail": tail,
        "argv": argv,
    }


def _tail_lines(text: str, limit: int) -> str:
    """截取输出末尾 N 行,防止长输出撑爆上下文。"""
    lines = [line for line in text.strip().splitlines() if line.strip()]
    return "\n".join(lines[-limit:])


def _unavailable(reason: str) -> dict[str, Any]:
    """构造不可用判定(无命令/超时/执行失败)。"""
    return {"status": "UNAVAILABLE", "exit_code": None, "detail": reason}


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="证据命令执行器（白名单 argv，绝不经过 shell）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "白名单: python <本包 scripts/*.py> 与 git 只读子命令；其余返回 status=rejected。\n"
            "退出码: 0 命令通过 / 1 命令失败或被拒绝 / 2 参数错误。"
        ),
    )
    parser.add_argument("command", nargs="?", help="证据命令，如 \"python scripts/check_latex_log.py 论文.log\"")
    parser.add_argument("--workspace", default=".", help="命令工作目录(默认当前目录)")
    parser.add_argument("--scripts-dir", default=None, help="本包 scripts/ 目录(默认自动定位)")
    parser.add_argument("--timeout", type=int, default=120, help="超时秒数(默认 120)")
    parser.add_argument("--check", action="store_true", help="只做白名单校验，不执行")
    parser.add_argument("--json", action="store_true", help="输出 JSON(默认行为)")
    parser.epilog = ((parser.epilog or "") + "\n" +
                     "统一退出码: 0 通过 / 1 不通过 / 2 输入或环境错误 / 3 跳过（缺依赖，仅部分脚本使用）").strip()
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
    )
    print_json(result)
    sys.exit(EXIT_OK if result["status"] == "PASS" else EXIT_FAIL)


if __name__ == "__main__":
    main()
