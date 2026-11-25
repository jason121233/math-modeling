"""打印 frozen-source 溯源戳，供表格/引文标注"本段由哪个产物生成"。

用法（随包脚本位于 ``scripts/review_loop/``，与 ``verify_all.py``/``consistency.py`` 同级）::

    python "$SKILL_ROOT/scripts/review_loop/freeze_stamp.py" 求解/问题2/结果/表5_十年预测.csv
    # % frozen-source: 求解/问题2/结果/表5_十年预测.csv sha256:<64hex>

把这一行粘到 ``\\begin{table}`` 或 ``\\begin{quote}`` 上方；源文件一变、
本段没重新生成，``verify_all`` 的 ``consistency`` 检查就会报 FAIL。

- 戳里的路径按"相对赛题工作区"书写（``consistency`` 依次按 论文/ 与 工作区根 解析），
  用 ``--path`` 可改写显示路径，例如 ``--path 求解/问题6/结果/letter.md``；
- 大文件分块计算 sha256，不会把几十 MB 的数据集一次读进内存。

退出码: 0 成功 / 2 源文件不存在或不可读。
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parent.parent
for _candidate in (_SCRIPTS_DIR.parent, _SCRIPTS_DIR):
    if str(_candidate) not in sys.path:
        sys.path.insert(0, str(_candidate))

from review_loop.common import EXIT_INPUT, EXIT_OK, setup_stdio  # noqa: E402

setup_stdio()

_HASH_CHUNK = 1 << 20


def sha256_file(path: Path) -> str:
    """分块计算文件 sha256。"""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(_HASH_CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def stamp(path: Path, display: str | None = None) -> str:
    """返回一行可粘贴的溯源戳；``display`` 是写进注释的相对路径。"""
    shown = (display or path.as_posix()).strip().replace("\\", "/")
    return f"% frozen-source: {shown} sha256:{sha256_file(path)}"


def main() -> int:
    parser = argparse.ArgumentParser(description="生成 frozen-source 溯源戳")
    parser.add_argument("source", help="生成表格/引文的源文件路径")
    parser.add_argument("--path", help="写进注释里的相对路径（默认用传入路径）")
    args = parser.parse_args()
    source = Path(args.source).expanduser()
    if not source.is_file():
        print(f"源文件不存在: {source}", file=sys.stderr)
        return EXIT_INPUT
    try:
        print(stamp(source, args.path))
    except OSError as error:
        print(f"源文件无法读取: {source}（{error}）", file=sys.stderr)
        return EXIT_INPUT
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
