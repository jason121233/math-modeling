# -*- coding: utf-8 -*-
"""测试公共工具（不依赖 xelatex / PyMuPDF / matplotlib）。"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = SCRIPTS_DIR.parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))


class _TempDir:
    """%TEMP% 下的一次性目录，退出时尽力清理。

    两个坑（都在 DSH 沙箱下实测）：
    1. ``tempfile.mkdtemp`` 以 mode=0o700 建目录，沙箱会给这种目录挂上受限 ACL，
       同进程随后往里写文件/建子目录都会 PermissionError；改用默认 mode 的 mkdir。
    2. ``TemporaryDirectory.cleanup()`` 在 ``_resetperms`` chmod 被拒绝时，
       即使传了 ``ignore_cleanup_errors=True`` 仍会向外抛（CPython 3.12 的 onexc
       只吞 unlink 的权限错误，不吞 chmod 的），故用 ``shutil.rmtree(ignore_errors=True)``。
    """

    def __init__(self) -> None:
        base = Path(tempfile.gettempdir())
        self.name = str(base / f"ultramath-test-{os.getpid()}-{uuid.uuid4().hex[:10]}")
        Path(self.name).mkdir(parents=True)

    def __enter__(self) -> str:
        return self.name

    def __exit__(self, *exc_info: object) -> None:
        shutil.rmtree(self.name, ignore_errors=True)


def temp_dir() -> _TempDir:
    """创建临时目录（可用 ``with support.temp_dir() as tmp``）。"""
    return _TempDir()


def run_script(
    script: str | Path,
    *args: str,
    env: dict[str, str] | None = None,
    timeout: int = 180,
    cwd: str | Path | None = None,
) -> subprocess.CompletedProcess[bytes]:
    """以子进程运行脚本，返回原始 bytes 结果（便于检查编码问题）。"""
    merged_env = os.environ.copy()
    if env:
        merged_env.update(env)
    return subprocess.run(
        [sys.executable, str(script), *args],
        capture_output=True,
        timeout=timeout,
        env=merged_env,
        cwd=str(cwd) if cwd else None,
    )


def decode(data: bytes) -> str:
    """测试侧统一按 UTF-8 解码子进程输出（脚本自身保证 UTF-8）。"""
    return data.decode("utf-8", errors="replace")


def write_text(path: str | Path, text: str, encoding: str = "utf-8") -> Path:
    """写测试夹具文件，统一 LF。"""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding=encoding, newline="\n")
    return target
