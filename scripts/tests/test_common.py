# -*- coding: utf-8 -*-
"""共享基础设施测试：字节解码顺序、阈值查找顺序/深合并。"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

sys.path.insert(0, str(support.SCRIPTS_DIR))
from review_loop import common  # noqa: E402


class DecodeBytesTests(unittest.TestCase):
    """子进程/文件字节必须能按 UTF-8 与 GBK 正确解码。"""

    def test_utf8_decoded(self) -> None:
        self.assertEqual(common.decode_bytes("中文通过".encode("utf-8")), "中文通过")

    def test_gbk_decoded(self) -> None:
        # Windows 上子脚本若按 cp936 输出，旧版硬编码 utf-8 会解析失败
        self.assertEqual(common.decode_bytes("中文通过".encode("gbk")), "中文通过")

    def test_gbk_decoded_when_locale_is_single_byte_codepage(self) -> None:
        # 英文 Windows 的 locale.getpreferredencoding() 是 cp1252：单字节代码页能把
        # 任意字节"成功"解码成乱码且不抛异常，故 GB 系编码必须排在 locale 之前。
        with mock.patch.object(common.locale, "getpreferredencoding", return_value="cp1252"):
            self.assertEqual(common.decode_bytes("中文通过".encode("gbk")), "中文通过")
            self.assertEqual(common.decode_bytes("中文通过".encode("utf-8")), "中文通过")

    def test_empty_bytes(self) -> None:
        self.assertEqual(common.decode_bytes(b""), "")

    def test_undecodable_never_raises(self) -> None:
        self.assertIsInstance(common.decode_bytes(b"\xff\xfe\x00\x81"), str)

    def test_explicit_encoding_first(self) -> None:
        self.assertEqual(common.decode_bytes("中文".encode("gbk"), encodings=["gbk"]), "中文")


class ThresholdTests(unittest.TestCase):
    """阈值查找顺序：$ULTRAMATH_THRESHOLDS → 仓库根 values/ → 内置默认。"""

    def test_repo_thresholds_loaded(self) -> None:
        thresholds = common.load_thresholds()
        self.assertEqual(thresholds["verify"]["passBelow"], 0.1)
        self.assertEqual(thresholds["figures"]["minAvgScore"], 80)
        self.assertIn("values", common.threshold_source().replace("\\", "/"))

    def test_env_override_wins(self) -> None:
        with support.temp_dir() as tmp:
            override = Path(tmp) / "thresholds.json"
            override.write_text(
                json.dumps({"aiTaste": {"minAvgScore": 42}}), encoding="utf-8", newline="\n"
            )
            old = os.environ.get("ULTRAMATH_THRESHOLDS")
            os.environ["ULTRAMATH_THRESHOLDS"] = str(override)
            try:
                thresholds = common.load_thresholds()
                self.assertEqual(common.get_threshold(thresholds, "aiTaste", "minAvgScore"), 42)
                # 深合并：缺的键回退内置默认
                self.assertEqual(thresholds["verify"]["passBelow"], 0.1)
                self.assertEqual(common.threshold_source(), str(override))
            finally:
                if old is None:
                    os.environ.pop("ULTRAMATH_THRESHOLDS", None)
                else:
                    os.environ["ULTRAMATH_THRESHOLDS"] = old

    def test_missing_file_falls_back_to_builtin(self) -> None:
        thresholds = common.load_thresholds(Path("不存在的-thresholds.json"))
        self.assertEqual(thresholds["compile"]["maxErrorLines"], 0)


if __name__ == "__main__":
    unittest.main()
