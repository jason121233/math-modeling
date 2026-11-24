# -*- coding: utf-8 -*-
"""adjudicate 测试：fixer 枚举、非法 finding 跳过、未修项不清空指纹。"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

sys.path.insert(0, str(support.SCRIPTS_DIR))
from review_loop import adjudicate  # noqa: E402
from review_loop import schema  # noqa: E402


def base_finding(**overrides):
    finding = {
        "category": "数学正确性",
        "severity": "NOTE",
        "claim": "公式 (3) 的符号与假设 H2 矛盾",
        "evidence": "",
        "file": "求解/问题1/main.py",
        "line": 12,
        "fixer": "agent_w",
    }
    finding.update(overrides)
    return finding


class SchemaValidationTests(unittest.TestCase):
    """required 字段与 enum 必须真正被加载校验。"""

    def test_schema_required_fields_complete(self) -> None:
        loaded = schema.load_schema()
        required = set(loaded["required"])
        self.assertEqual(
            required,
            {"category", "severity", "claim", "evidence", "file", "line", "fixer"},
        )

    def test_missing_required_reported(self) -> None:
        # 原始实例（未归一化）必须逐条报出全部缺失的必填字段
        raw_errors = schema.validate_instance({"category": "数学正确性"})
        joined_raw = "；".join(raw_errors)
        for field in ("severity", "claim", "evidence", "file", "line", "fixer"):
            self.assertIn(field, joined_raw)
        # 归一化后 coerce 会补齐 file/line/evidence/fixer，故只剩 claim/severity/空 file
        errors = schema.validate_finding({"category": "数学正确性"})
        self.assertTrue(errors)
        joined = "；".join(errors)
        self.assertIn("claim", joined)
        self.assertIn("severity", joined)

    def test_invalid_fixer_enum(self) -> None:
        errors = schema.validate_finding(base_finding(fixer="中文fixer"))
        self.assertTrue(errors)
        self.assertIn("fixer", "；".join(errors))

    def test_invalid_severity_enum(self) -> None:
        errors = schema.validate_finding(base_finding(severity="严重"))
        self.assertTrue(errors)

    def test_block_requires_evidence(self) -> None:
        errors = schema.validate_finding(base_finding(severity="BLOCK", evidence=""))
        self.assertTrue(errors)
        self.assertIn("evidence", "；".join(errors))

    def test_valid_finding_passes(self) -> None:
        self.assertEqual(schema.validate_finding(base_finding()), [])


class AdjudicateTests(unittest.TestCase):
    def test_invalid_fixer_finding_rejected_and_skipped(self) -> None:
        with support.temp_dir() as tmp:
            result = adjudicate.adjudicate(
                [base_finding(fixer="中文fixer"), base_finding(claim="另一个问题", fixer="agent_m")],
                set(),
                Path(tmp),
            )
        self.assertEqual(result["rejected_count"], 1)
        self.assertEqual(result["rejected"][0]["index"], 1)
        self.assertTrue(result["rejected"][0]["errors"])
        self.assertEqual(len(result["findings"]), 1)
        self.assertEqual(result["findings"][0]["fixer"], "agent_m")

    def test_duplicate_fingerprints_counted_once(self) -> None:
        fingerprints: set[str] = set()
        with support.temp_dir() as tmp:
            result = adjudicate.adjudicate(
                [base_finding(), base_finding()], fingerprints, Path(tmp)
            )
        self.assertEqual(len(result["findings"]), 1)
        self.assertEqual(result["duplicate_count"], 1)


class ReverifyTests(unittest.TestCase):
    """证据仍成立（命令退出 0）的未修项不得被清空指纹（假收敛 bug）。"""

    def _scripts(self, tmp: Path) -> Path:
        scripts = tmp / "scripts"
        scripts.mkdir()
        (scripts / "still_broken.py").write_text("print('problem still present')\n", encoding="utf-8", newline="\n")
        (scripts / "fixed.py").write_text("import sys; sys.exit(1)\n", encoding="utf-8", newline="\n")
        return scripts

    def _state(self, command: str) -> list[dict]:
        finding = adjudicate.normalize_finding(base_finding(severity="MAJOR", evidence="x"), "review", 1, 1)
        finding["evidence_command"] = command
        return [{"round": 1, "findings": [finding]}]

    def test_unfixed_finding_keeps_fingerprint(self) -> None:
        with support.temp_dir() as tmp:
            scripts = self._scripts(Path(tmp))
            state = self._state("python still_broken.py")
            fingerprints = {adjudicate.fingerprint_of(state[0]["findings"][0])}
            resolved = adjudicate.reverify_open(state, Path(tmp), fingerprints, scripts_dir=scripts)
            self.assertEqual(resolved, [])
            self.assertEqual(state[0]["findings"][0]["fix_status"], "OPEN")
            self.assertEqual(len(fingerprints), 1)

    def test_fixed_finding_removes_fingerprint(self) -> None:
        with support.temp_dir() as tmp:
            scripts = self._scripts(Path(tmp))
            state = self._state("python fixed.py")
            fingerprints = {adjudicate.fingerprint_of(state[0]["findings"][0])}
            resolved = adjudicate.reverify_open(state, Path(tmp), fingerprints, scripts_dir=scripts)
        self.assertEqual(len(resolved), 1)
        self.assertEqual(resolved[0]["fix_status"], "FIXED")
        self.assertEqual(fingerprints, set())


if __name__ == "__main__":
    unittest.main()
