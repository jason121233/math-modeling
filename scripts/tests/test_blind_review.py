# -*- coding: utf-8 -*-
"""blind_review 测试：三席齐全/缺席位/低于 floor/达 award/席位分歧/退出码。"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

sys.path.insert(0, str(support.SCRIPTS_DIR))
from review_loop import blind_review  # noqa: E402

SCRIPT = support.SCRIPTS_DIR / "review_loop" / "blind_review.py"


def _seat(seat: str, scores: dict[str, float], weights: dict[str, float] | None = None) -> dict:
    """构造一份评分卡；默认 4 维等权。"""
    weights = weights or {dim: 1.0 / len(scores) for dim in scores}
    return {
        "seat": seat,
        "problem": "2023B",
        "dimensions": [
            {"id": dim, "score": score, "weight": weights[dim], "evidence": f"{dim} 见论文 §1"}
            for dim, score in scores.items()
        ],
        "blockers": [],
    }


def _write_seats(workspace: Path, seats: dict[str, dict]) -> None:
    review = workspace / "审稿"
    review.mkdir(parents=True, exist_ok=True)
    for seat, payload in seats.items():
        (review / f"seat-{seat.lower()}.json").write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8"
        )


class ReviewTests(unittest.TestCase):
    def test_three_seats_pass(self) -> None:
        with support.temp_dir() as tmp:
            workspace = Path(tmp)
            _write_seats(
                workspace,
                {
                    "A": _seat("A", {"summary": 80, "model": 78, "writing": 82, "repro": 76}),
                    "B": _seat("B", {"summary": 79, "model": 77, "writing": 81, "repro": 75}),
                    "C": _seat("C", {"summary": 78, "model": 76, "writing": 80, "repro": 74}),
                },
            )
            report = blind_review.review(workspace)
        self.assertTrue(report["passed"], report["issues"])
        self.assertEqual(report["verdict"], "pass")
        self.assertEqual(report["missing_seats"], [])

    def test_award_when_one_seat_reaches_award_score(self) -> None:
        with support.temp_dir() as tmp:
            workspace = Path(tmp)
            _write_seats(
                workspace,
                {
                    "A": _seat("A", {"summary": 90, "model": 88, "writing": 89, "repro": 86}),
                    "B": _seat("B", {"summary": 80, "model": 78, "writing": 82, "repro": 76}),
                    "C": _seat("C", {"summary": 82, "model": 80, "writing": 84, "repro": 78}),
                },
            )
            report = blind_review.review(workspace)
        self.assertEqual(report["verdict"], "award")
        self.assertIn("A", report["at_award"])

    def test_missing_seat_is_incomplete(self) -> None:
        with support.temp_dir() as tmp:
            workspace = Path(tmp)
            _write_seats(
                workspace,
                {
                    "A": _seat("A", {"summary": 80, "model": 80}),
                    "B": _seat("B", {"summary": 80, "model": 80}),
                },
            )
            report = blind_review.review(workspace)
        self.assertEqual(report["verdict"], "incomplete")
        self.assertEqual(report["missing_seats"], ["C"])
        self.assertFalse(report["passed"])

    def test_floor_violation_fails(self) -> None:
        with support.temp_dir() as tmp:
            workspace = Path(tmp)
            _write_seats(
                workspace,
                {
                    "A": _seat("A", {"summary": 80, "model": 80}),
                    "B": _seat("B", {"summary": 60, "model": 50}),
                    "C": _seat("C", {"summary": 82, "model": 82}),
                },
            )
            report = blind_review.review(workspace)
        self.assertEqual(report["verdict"], "fail")
        self.assertEqual(report["below_floor"], ["B"])

    def test_weight_sum_and_evidence_are_enforced(self) -> None:
        with support.temp_dir() as tmp:
            workspace = Path(tmp)
            bad = _seat("A", {"summary": 80, "model": 80}, {"summary": 0.8, "model": 0.5})
            bad["dimensions"][0]["evidence"] = ""
            _write_seats(
                workspace,
                {"A": bad, "B": _seat("B", {"summary": 80, "model": 80}), "C": _seat("C", {"summary": 80, "model": 80})},
            )
            report = blind_review.review(workspace)
        self.assertEqual(report["verdict"], "invalid")
        joined = " | ".join(report["issues"])
        self.assertIn("权重和", joined)
        self.assertIn("evidence", joined)

    def test_spread_flags_dimension_without_averaging(self) -> None:
        with support.temp_dir() as tmp:
            workspace = Path(tmp)
            _write_seats(
                workspace,
                {
                    "A": _seat("A", {"summary": 95, "model": 80}),
                    "B": _seat("B", {"summary": 60, "model": 80}),
                    "C": _seat("C", {"summary": 80, "model": 80}),
                },
            )
            report = blind_review.review(workspace)
        self.assertIn("summary", report["recheck_dimensions"])
        self.assertNotIn("model", report["recheck_dimensions"])
        self.assertEqual(report["dimension_scores"]["summary"], {"A": 95.0, "B": 60.0, "C": 80.0})

    def test_require_award_turns_pass_into_fail(self) -> None:
        with support.temp_dir() as tmp:
            workspace = Path(tmp)
            _write_seats(
                workspace,
                {
                    "A": _seat("A", {"summary": 80, "model": 80}),
                    "B": _seat("B", {"summary": 80, "model": 80}),
                    "C": _seat("C", {"summary": 80, "model": 80}),
                },
            )
            report = blind_review.review(workspace, require_award=True)
        self.assertEqual(report["verdict"], "fail")


class CliTests(unittest.TestCase):
    def test_pass_exit_0(self) -> None:
        with support.temp_dir() as tmp:
            workspace = Path(tmp)
            _write_seats(
                workspace,
                {
                    "A": _seat("A", {"summary": 80, "model": 80}),
                    "B": _seat("B", {"summary": 80, "model": 80}),
                    "C": _seat("C", {"summary": 80, "model": 80}),
                },
            )
            done = support.run_script(SCRIPT, str(workspace))
            payload = json.loads(support.decode(done.stdout))
        self.assertEqual(done.returncode, 0, support.decode(done.stderr))
        self.assertTrue(payload["passed"])

    def test_incomplete_exit_3(self) -> None:
        with support.temp_dir() as tmp:
            workspace = Path(tmp)
            _write_seats(workspace, {"A": _seat("A", {"summary": 80, "model": 80})})
            done = support.run_script(SCRIPT, str(workspace))
        self.assertEqual(done.returncode, 3)

    def test_missing_workspace_exit_2(self) -> None:
        done = support.run_script(SCRIPT, str(Path(support.REPO_ROOT) / "no-such-workspace"))
        self.assertEqual(done.returncode, 2)


if __name__ == "__main__":
    unittest.main()
