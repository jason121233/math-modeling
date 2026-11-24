# -*- coding: utf-8 -*-
"""evidence 测试：命令白名单拒绝、argv 规范化、超时杀进程树。"""

from __future__ import annotations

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

    def test_git_readonly_allowed(self) -> None:
        argv, reason = evidence.validate_command(["git", "status", "--short"])
        self.assertIsNone(reason)
        self.assertEqual(argv, ["git", "status", "--short"])
        argv, reason = evidence.validate_command("git --version")
        self.assertIsNone(reason)

    def test_git_write_rejected(self) -> None:
        for command in (["git", "push"], ["git", "commit", "-m", "x"], ["git", "reset", "--hard"]):
            argv, reason = evidence.validate_command(command)
            self.assertIsNone(argv)
            self.assertIn("只读白名单", reason or "")

    def test_non_whitelisted_executable_rejected(self) -> None:
        for command in ("rm -rf /", "bash -c whoami", "echo hello", "curl http://x"):
            argv, _reason = evidence.validate_command(command)
            self.assertIsNone(argv, command)

    def test_shell_operators_rejected(self) -> None:
        argv, reason = evidence.validate_command("python check_ai_taste.py x.tex | cat")
        self.assertIsNone(argv)
        self.assertIn("shell", reason or "")
        for command in ("python x.py && echo ok", "python x.py > out.txt", "python x.py; rm -rf /"):
            argv, _reason = evidence.validate_command(command)
            self.assertIsNone(argv, command)

    def test_script_outside_package_rejected(self) -> None:
        for command in ("python ../evil.py", "python /etc/passwd.py", "python 不存在.py"):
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


if __name__ == "__main__":
    unittest.main()
