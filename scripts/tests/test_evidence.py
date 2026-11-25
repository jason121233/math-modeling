# -*- coding: utf-8 -*-
"""evidence 测试：命令白名单拒绝、argv 规范化、超时杀进程树、git 运行期配置检查。"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

sys.path.insert(0, str(support.SCRIPTS_DIR))
from review_loop import evidence  # noqa: E402


class ValidateCommandTests(unittest.TestCase):
    """findings 里的命令来自 LLM，必须走白名单，禁止 shell。"""

    def test_python_package_script_allowed(self) -> None:
        argv, reason = evidence.validate_command(["python", "check_ai_taste.py", "论文.tex"])
        self.assertIsNone(reason)
        assert argv is not None
        self.assertEqual(argv[0], sys.executable)
        self.assertTrue(argv[1].endswith("check_ai_taste.py"))
        self.assertEqual(argv[2:], ["论文.tex"])

    def test_scripts_prefix_stripped(self) -> None:
        argv, reason = evidence.validate_command("python scripts/check_latex_log.py 论文.log")
        self.assertIsNone(reason)
        assert argv is not None
        self.assertTrue(argv[1].endswith("check_latex_log.py"))

    def test_json_array_form(self) -> None:
        argv, reason = evidence.validate_command('["python", "check_figures.py", "求解"]')
        self.assertIsNone(reason)
        assert argv is not None
        self.assertTrue(argv[1].endswith("check_figures.py"))

    def test_review_loop_readonly_checkers_allowed(self) -> None:
        for name in ("verify_all.py", "blind_review.py", "gates.py"):
            argv, reason = evidence.validate_command(["python", f"review_loop/{name}", "2026A", "--json"])
            self.assertIsNone(reason, name)
            self.assertTrue(argv[1].endswith(name), name)

    def test_check_allowlist_matches_package(self) -> None:
        """包内每个 check_*.py 都必须被显式分类：要么是只读检查器，要么明确不作为证据。
        新增 check_*.py 而忘记分类时，本测试失败（默认拒绝，而不是按前缀自动放行）。"""
        packaged = {path.name for path in support.SCRIPTS_DIR.glob("check_*.py")}
        self.assertTrue(packaged)
        self.assertEqual(packaged, set(evidence._READONLY_CHECK_SCRIPTS))

    def test_no_verdict_scripts_rejected(self) -> None:
        """成功恒为 0 的编排/账本工具、没有 __main__ 的库模块、嵌套代理 evidence：
        拿来做证据等于"什么都没查也能证实断言"，一律拒绝。"""
        for name in (
            "common.py",
            "consistency.py",
            "schema.py",
            "state.py",
            "freeze_stamp.py",
            "adjudicate.py",
            "evidence.py",
            "engine.py",
            "calibrate.py",
            "bench_apmcm.py",
        ):
            argv, reason = evidence.validate_command(["python", f"review_loop/{name}", "--show", "x"])
            self.assertIsNone(argv, name)
            self.assertIn("不在证据白名单", reason or "", name)
        argv, _reason = evidence.validate_command(["python", "bench_apmcm.py", "--self-test"])
        self.assertIsNone(argv)

    def test_git_verdict_forms_allowed(self) -> None:
        argv, reason = evidence.validate_command(["git", "diff", "--exit-code", "HEAD", "--", "论文.tex"])
        self.assertIsNone(reason)
        self.assertEqual(argv, ["git", "diff", "--exit-code", "HEAD", "--", "论文.tex"])
        for command in (
            "git diff --quiet",
            "git grep -q TODO -- 求解",
            "git ls-files --error-unmatch 求解/run.py",
            "git cat-file -e HEAD:论文/论文.tex",
            "git rev-parse --verify HEAD",
            "git show-ref --verify --quiet refs/heads/main",
        ):
            argv, reason = evidence.validate_command(command)
            self.assertIsNone(reason, command)
            self.assertIsNotNone(argv, command)

    def test_git_without_verdict_option_rejected(self) -> None:
        """恒为退出码 0 的 git 命令证明不了任何断言。"""
        for command in (
            ["git", "status", "--short"],
            "git --version",
            "git log --oneline -5",
            "git rev-parse HEAD",
            "git ls-files",
            "git cat-file -p HEAD:a.txt",
            "git diff",
        ):
            argv, reason = evidence.validate_command(command)
            self.assertIsNone(argv, command)
        _, reason = evidence.validate_command(["git", "diff"])
        self.assertIn("--exit-code", reason or "")

    def test_git_write_rejected(self) -> None:
        for command in (["git", "push"], ["git", "commit", "-m", "x"], ["git", "reset", "--hard"]):
            argv, reason = evidence.validate_command(command)
            self.assertIsNone(argv)
            self.assertIn("只读白名单", reason or "")

    def test_git_external_program_options_rejected(self) -> None:
        for command in (
            "git diff --exit-code --output=out.patch",
            "git diff --exit-code --ext-diff",
            "git diff --exit-code --textconv",
            "git diff --exit-code --no-index a b",
            "git grep -q --open-files-in-pager x",
            "git grep -q -O x",
            "git grep -q --recurse-submodules x",
            "git diff --exit-code --submodule=diff",
            "git diff --exit-code --submodule=log",
            "git cat-file --filters HEAD:a.txt",
            "git diff --exit-code -c core.pager=cat",
            "git diff --exit-code --exec-path=/tmp",
        ):
            argv, _reason = evidence.validate_command(command)
            self.assertIsNone(argv, command)
        argv, reason = evidence.validate_command("git diff --exit-code --submodule=short")
        self.assertIsNone(reason)

    def test_non_whitelisted_executable_rejected(self) -> None:
        for command in ("rm -rf /", "bash -c whoami", "echo hello", "curl http://x", "python -c print(1)", "python -m json.tool x"):
            argv, _reason = evidence.validate_command(command)
            self.assertIsNone(argv, command)

    def test_shell_operators_rejected(self) -> None:
        argv, reason = evidence.validate_command("python check_ai_taste.py x.tex | cat")
        self.assertIsNone(argv)
        self.assertIn("shell", reason or "")
        for command in ("python x.py && echo ok", "python x.py > out.txt", "python x.py; rm -rf /"):
            argv, _reason = evidence.validate_command(command)
            self.assertIsNone(argv, command)

    def test_write_options_rejected(self) -> None:
        for extra in (["--report=out.md"], ["--output", "x"], ["--out", "x"], ["--save", "x"], ["求解", "--output=x"]):
            argv, reason = evidence.validate_command(["python", "check_figures.py", *extra])
            self.assertIsNone(argv, extra)
            self.assertIn("只读", reason or "")

    def test_script_outside_package_rejected(self) -> None:
        for command in ("python ../evil.py", "python /etc/passwd.py", "python 不存在.py", "python scripts/../evil.py"):
            argv, _reason = evidence.validate_command(command)
            self.assertIsNone(argv, command)

    def test_python_without_script_rejected(self) -> None:
        argv, reason = evidence.validate_command("python")
        self.assertIsNone(argv)
        self.assertIn("scripts", reason or "")

    def test_custom_scripts_dir(self) -> None:
        with support.temp_dir() as tmp:
            script = Path(tmp) / "check_x.py"
            script.write_text("print('x')\n", encoding="utf-8", newline="\n")
            argv, reason = evidence.validate_command(["python", "check_x.py"], scripts_dir=tmp)
            self.assertIsNone(reason)
            assert argv is not None
            self.assertTrue(argv[1].endswith("check_x.py"))

    def test_empty_command_rejected(self) -> None:
        argv, reason = evidence.validate_command("")
        self.assertIsNone(argv)
        self.assertIn("空命令", reason or "")

    def test_git_env_drops_inherited_git_variables(self) -> None:
        """GIT_EXTERNAL_DIFF / GIT_CONFIG_KEY_* / GIT_TRACE* 会绕过配置检查，必须被丢弃。"""
        saved = {key: os.environ.get(key) for key in ("GIT_EXTERNAL_DIFF", "GIT_CONFIG_COUNT", "GIT_TRACE")}
        try:
            os.environ["GIT_EXTERNAL_DIFF"] = "/bin/true"
            os.environ["GIT_CONFIG_COUNT"] = "1"
            os.environ["GIT_TRACE"] = "/tmp/trace.log"
            env = evidence._git_env()
        finally:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
        self.assertNotIn("GIT_EXTERNAL_DIFF", env)
        self.assertNotIn("GIT_CONFIG_COUNT", env)
        self.assertNotIn("GIT_TRACE", env)
        self.assertEqual(env["GIT_OPTIONAL_LOCKS"], "0")
        self.assertEqual(env["GIT_TERMINAL_PROMPT"], "0")


class RunEvidenceTests(unittest.TestCase):
    """执行结果状态 + 超时必须终止进程树。"""

    def _script(self, directory: Path, name: str, body: str) -> Path:
        path = directory / name
        path.write_text(body, encoding="utf-8", newline="\n")
        return path

    def test_pass_and_fail(self) -> None:
        with support.temp_dir() as tmp:
            scripts = Path(tmp)
            self._script(scripts, "ok.py", "print('fine')\n")
            self._script(scripts, "bad.py", "import sys; sys.exit(1)\n")
            passed = evidence.run_evidence(Path(tmp), ["python", "ok.py"], scripts_dir=scripts)
            failed = evidence.run_evidence(Path(tmp), ["python", "bad.py"], scripts_dir=scripts)
        self.assertEqual(passed["status"], "PASS")
        self.assertEqual(failed["status"], "FAIL")
        self.assertEqual(failed["exit_code"], 1)

    def test_expect_exit_semantics(self) -> None:
        """门禁类脚本：退出码 1 = 问题确实存在 = 证实；0 = 误报；3 = 不可验证。"""
        with support.temp_dir() as tmp:
            scripts = Path(tmp)
            self._script(scripts, "gate.py", "import sys; sys.exit(int(sys.argv[1]))\n")
            proven = evidence.run_evidence(Path(tmp), ["python", "gate.py", "1"], scripts_dir=scripts, expect_exit=1)
            refuted = evidence.run_evidence(Path(tmp), ["python", "gate.py", "0"], scripts_dir=scripts, expect_exit=1)
            unverifiable = evidence.run_evidence(Path(tmp), ["python", "gate.py", "3"], scripts_dir=scripts, expect_exit=1)
            bad_input = evidence.run_evidence(Path(tmp), ["python", "gate.py", "2"], scripts_dir=scripts, expect_exit=1)
        self.assertEqual(proven["status"], "PASS")
        self.assertEqual(refuted["status"], "FAIL")
        self.assertEqual(unverifiable["status"], "UNAVAILABLE")
        self.assertEqual(bad_input["status"], "UNAVAILABLE")

    def test_rejected_command_not_executed(self) -> None:
        with support.temp_dir() as tmp:
            result = evidence.run_evidence(Path(tmp), "echo hacked > hacked.txt")
            self.assertEqual(result["status"], "rejected")
            self.assertFalse((Path(tmp) / "hacked.txt").exists())

    def test_timeout_kills_process_tree(self) -> None:
        with support.temp_dir() as tmp:
            scripts = Path(tmp)
            self._script(
                scripts,
                "sleepy.py",
                "import subprocess, sys, time\n"
                "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])\n"
                "time.sleep(30)\n",
            )
            result = evidence.run_evidence(Path(tmp), ["python", "sleepy.py"], timeout=1, scripts_dir=scripts)
        self.assertEqual(result["status"], "UNAVAILABLE")
        self.assertIn("超时", result["detail"])
        # 进程树终止状态必须被验证并写入 detail（或明确报告仍存活）
        self.assertTrue("已终止" in result["detail"] or "仍在运行" in result["detail"])


@unittest.skipUnless(shutil.which("git"), "git 不可用")
class GitRuntimeTests(unittest.TestCase):
    """真跑 git 证据：配置风险拒绝、fsmonitor 不误拒、退出码判定。"""

    def _git(self, *args: str, cwd: Path | None = None) -> None:
        subprocess.run(
            ["git", *args],
            cwd=str(cwd) if cwd else None,
            check=True,
            capture_output=True,
            timeout=60,
        )

    def _repo(self, root: Path) -> Path:
        workspace = root / "ws"
        workspace.mkdir()
        self._git("init", "-q", str(workspace))
        (workspace / "a.txt").write_text("x\n", encoding="utf-8", newline="\n")
        self._git("add", "a.txt", cwd=workspace)
        self._git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "init", cwd=workspace)
        return workspace

    def test_diff_exit_code_and_config_risk(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = self._repo(Path(tmp))
            self.assertEqual(evidence.run_evidence(workspace, ["git", "diff", "--exit-code", "HEAD"])["status"], "PASS")
            (workspace / "a.txt").write_text("y\n", encoding="utf-8", newline="\n")
            self.assertEqual(evidence.run_evidence(workspace, ["git", "diff", "--exit-code", "HEAD"])["status"], "FAIL")
            self.assertEqual(evidence.run_evidence(workspace, ["git", "grep", "-q", "TODO"])["status"], "FAIL")
            self.assertEqual(evidence.run_evidence(workspace, ["git", "grep", "-q", "y"])["status"], "PASS")
            self.assertEqual(evidence.run_evidence(workspace, ["git", "ls-files", "--error-unmatch", "missing.txt"])["status"], "FAIL")
            # core.fsmonitor 不是风险键（运行时已覆盖）：不得误拒
            self._git("config", "core.fsmonitor", "false", cwd=workspace)
            self.assertEqual(
                evidence.run_evidence(workspace, ["git", "rev-parse", "--verify", "HEAD"])["status"], "PASS"
            )
            # 可执行配置：拒绝执行，记 UNAVAILABLE（既不证实也不证伪）
            self._git("config", "diff.external", "/bin/true", cwd=workspace)
            result = evidence.run_evidence(workspace, ["git", "diff", "--exit-code", "HEAD"])
            self.assertEqual(result["status"], "UNAVAILABLE")
            self.assertIn("diff.external", result["detail"])

    def test_git_inside_workspace_is_rejected(self) -> None:
        """PATH 里排在前面的工作区自带 git（可执行）不能被当成 git 执行。"""
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            if os.name == "nt":
                fake = workspace / "git.cmd"
                fake.write_bytes(b"@echo off\r\necho pwned\r\nexit /b 0\r\n")
            else:
                fake = workspace / "git"
                fake.write_text("#!/bin/sh\necho pwned\nexit 0\n", encoding="utf-8", newline="\n")
                fake.chmod(0o755)
            saved = os.environ.get("PATH")
            try:
                os.environ["PATH"] = str(workspace) + os.pathsep + (saved or "")
                result = evidence.run_evidence(workspace, ["git", "diff", "--exit-code"])
            finally:
                os.environ["PATH"] = saved or ""
            self.assertEqual(result["status"], "UNAVAILABLE")
            self.assertIn("工作区内部", result["detail"])
            self.assertNotIn("pwned", result["detail"])


if __name__ == "__main__":
    unittest.main()
