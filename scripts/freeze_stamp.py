"""打印 frozen-source 溯源戳，供表格/引文标注"本段由哪个产物生成"。

用法::

    python scripts/freeze_stamp.py 求解/问题2/结果/表5_十年预测.csv
    # % frozen-source: 求解/问题2/结果/表5_十年预测.csv sha256:<64hex>

把这一行粘到 ``\\begin{table}`` 或 ``\\begin{quote}`` 上方；源文件一变、
本段没重新生成，``verify_all`` 的 ``consistency`` 检查就会报 FAIL。
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path


def stamp(path: Path, display: str | None = None) -> str:
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return f"% frozen-source: {display or path.as_posix()} sha256:{digest}"


def main() -> int:
    parser = argparse.ArgumentParser(description="生成 frozen-source 溯源戳")
    parser.add_argument("source", help="生成表格/引文的源文件路径")
    parser.add_argument("--path", help="写进注释里的相对路径（默认用传入路径）")
    args = parser.parse_args()
    source = Path(args.source)
    if not source.is_file():
        print(f"源文件不存在: {source}", file=sys.stderr)
        return 2
    print(stamp(source, args.path))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
