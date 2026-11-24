# -*- coding: utf-8 -*-
"""state 测试：record_round 幂等 upsert、轮次单调递增、原子写 LF。"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

sys.path.insert(0, str(support.SCRIPTS_DIR))
from review_loop import state as state_mod  # noqa: E402


class RecordRoundTests(unittest.TestCase):
    def test_same_round_overwrites(self) -> None:
        review_state = state_mod.new_state("2026A")
        state_mod.record_round(review_state, 1, {"new_count": 3, "note": "first"})
        state_mod.record_round(review_state, 1, {"new_count": 0, "note": "rerun"})
        self.assertEqual([item["round"] for item in review_state.rounds], [1])
        self.assertEqual(review_state.rounds[0]["new_count"], 0)
        self.assertEqual(review_state.rounds[0]["note"], "rerun")

    def test_rounds_strictly_increasing(self) -> None:
        review_state = state_mod.new_state("2026A")
        state_mod.record_round(review_state, 2, {"new_count": 1})
        with self.assertRaises(ValueError):
            state_mod.record_round(review_state, 1, {"new_count": 1})
        state_mod.record_round(review_state, 3, {"new_count": 0})
        self.assertEqual([item["round"] for item in review_state.rounds], [2, 3])

    def test_invalid_round_rejected(self) -> None:
        review_state = state_mod.new_state("2026A")
        for bad in (0, -1, "1", 1.5, True):
            with self.assertRaises(ValueError):
                state_mod.record_round(review_state, bad, {})  # type: ignore[arg-type]

    def test_round_field_not_duplicated(self) -> None:
        review_state = state_mod.new_state("2026A")
        state_mod.record_round(review_state, 1, {"round": 99, "new_count": 1})
        self.assertEqual(review_state.rounds[0]["round"], 1)


class PersistenceTests(unittest.TestCase):
    def test_save_and_load_roundtrip(self) -> None:
        with support.temp_dir() as tmp:
            path = Path(tmp) / "审稿结果" / "review-loop-state.json"
            review_state = state_mod.new_state("2026A")
            state_mod.record_round(review_state, 1, {"new_count": 2, "converged": False})
            state_mod.save_state(review_state, path)
            raw = path.read_bytes()
            loaded = state_mod.load_state(path)
        self.assertNotIn(b"\r\n", raw)  # 统一 LF
        self.assertEqual(loaded.problem_id, "2026A")
        self.assertEqual(loaded.rounds[0]["new_count"], 2)

    def test_state_path_convention(self) -> None:
        path = state_mod.state_path_for(Path("D:/work/2026A"))
        self.assertEqual(path.name, "review-loop-state.json")
        self.assertEqual(path.parent.name, "审稿结果")


if __name__ == "__main__":
    unittest.main()
