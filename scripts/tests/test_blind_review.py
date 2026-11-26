# -*- coding: utf-8 -*-
"""blind_review 测试：三席齐全/缺席位/低于 floor/达 award/阻断项/非法数据/席位分歧/退出码。"""

from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

sys.path.insert(0, str(support.SCRIPTS_DIR))
from review_loop import blind_review  # noqa: E402

SCRIPT = support.SCRIPTS_DIR / "review_loop" / "blind_review.py"
RUBRIC = support.REPO_ROOT / "benchmarks" / "apmcm" / "rubric.json"
# 席位权重表在两份预设里各写了一份，须与 rubric.json 一致
PRESETS = (
    support.REPO_ROOT / "presets" / "ultramath" / "agent.cordis.yml",
    support.REPO_ROOT / "presets" / "ultramath-reviewer" / "agent.cordis.yml",
)
# 形如 "  - A 旗舰通审（默认）：summary 0.25 / modeling 0.25 / …（和 = 1.00）"
_WEIGHT_LINE = re.compile(r"^\s*-\s+([ABC])\b[^：:]*[：:](.+)$")
_PAIR = re.compile(r"([a-z]+)\s+([01]\.\d+)")


def _seat(seat: str, scores: dict[str, float] | None = None, base: float = 80.0) -> dict:
    """构造一份符合该席位 rubric 权重的评分卡；未指定的维度记 base 分。"""
    scores = scores or {}
    base += {"A": 2.0, "B": -1.0, "C": -4.0}[seat]
    evidence = {
        "A": "逐段核对论文第3节表2，原文引号“误差 3.2%”与独立复算一致，读数 0.87",
        "B": "对照第5节图3与附录表1，抽样重算得到 0.86，与正文描述相符",
        "C": "复核第4节公式(2)与表4，差值为 0.01，结论在容差内成立",
    }[seat]
    return {
        "seat": seat,
        "problem": "2023B",
        "dimensions": [
            {"id": dim, "score": scores.get(dim, base), "weight": weight, "evidence": evidence}
            for dim, weight in blind_review.SEAT_WEIGHTS[seat].items()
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


def _three_seats(**overrides: dict) -> dict[str, dict]:
    return {seat: _seat(seat, scores=overrides.get(seat, {})) for seat in ("A", "B", "C")}


class DriftTests(unittest.TestCase):
    """内置席位权重/维度必须与 rubric.json 逐字一致。"""

    def test_seat_weights_match_rubric(self) -> None:
        rubric = json.loads(RUBRIC.read_text(encoding="utf-8"))
        for seat in rubric["seats"]:
            self.assertEqual(blind_review.SEAT_WEIGHTS[seat["id"]], seat["weights"], seat["id"])
        self.assertEqual(
            set(blind_review.RUBRIC_DIMENSIONS), set(rubric["dimensions"]), "九维漂移"
        )

    def test_every_seat_weight_sums_to_one(self) -> None:
        for seat, weights in blind_review.SEAT_WEIGHTS.items():
            self.assertAlmostEqual(sum(weights.values()), 1.0, places=6, msg=seat)

    def test_seat_weights_match_presets(self) -> None:
        """两份预设里的权重表也必须与 rubric.json 逐项相等。

        rubric.json 的 $comment 与 benchmarks/README.md 都声称"三方一致、改权重先改预设"；
        这条测试是那句话的守护——否则预设被改而 rubric / 机器口径没跟上，评审口径就分叉了。
        """
        expected = {seat["id"]: seat["weights"] for seat in json.loads(RUBRIC.read_text(encoding="utf-8"))["seats"]}
        for preset in PRESETS:
            found: dict[str, dict[str, float]] = {}
            for line in preset.read_text(encoding="utf-8").splitlines():
                match = _WEIGHT_LINE.match(line)
                if not match:
                    continue
                pairs = _PAIR.findall(match.group(2))
                if len(pairs) < 3:  # 不是权重表行
                    continue
                found[match.group(1)] = {dim: float(weight) for dim, weight in pairs}
            self.assertEqual(set(found), set(expected), f"{preset.name} 的席位权重行不齐全")
            for seat, weights in expected.items():
                self.assertEqual(found[seat], weights, f"{preset.name} 席 {seat} 的权重与 rubric.json 不一致")


class ReviewTests(unittest.TestCase):
    def test_three_seats_pass(self) -> None:
        with support.temp_dir() as tmp:
            workspace = Path(tmp)
            _write_seats(workspace, _three_seats())
            report = blind_review.review(workspace)
        self.assertTrue(report["passed"], report["issues"])
        self.assertEqual(report["verdict"], "pass")
        self.assertEqual(report["missing_seats"], [])
        self.assertFalse(report["degraded"])

    def test_award_when_one_seat_reaches_award_score(self) -> None:
        with support.temp_dir() as tmp:
            workspace = Path(tmp)
            _write_seats(workspace, _three_seats(A={"summary": 92, "modeling": 90, "results": 88}))
            report = blind_review.review(workspace)
        self.assertEqual(report["verdict"], "award")
        self.assertIn("A", report["at_award"])

    def test_award_requires_no_dimension_below_floor(self) -> None:
        """加权分够 85 但有一维 < floor：不得进国一档。"""
        with support.temp_dir() as tmp:
            workspace = Path(tmp)
            _write_seats(
                workspace,
                _three_seats(A={"summary": 95, "modeling": 95, "results": 95, "writing": 60, "completeness": 95}),
            )
            report = blind_review.review(workspace)
        self.assertGreaterEqual(report["totals"]["A"], 85)
        self.assertEqual(report["min_dimension"]["A"], 60.0)
        self.assertEqual(report["verdict"], "pass")
        self.assertEqual(report["at_award"], [])

    def test_missing_seat_is_incomplete(self) -> None:
        with support.temp_dir() as tmp:
            workspace = Path(tmp)
            _write_seats(workspace, {"A": _seat("A"), "B": _seat("B")})
            report = blind_review.review(workspace)
        self.assertEqual(report["verdict"], "incomplete")
        self.assertEqual(report["missing_seats"], ["C"])
        self.assertFalse(report["passed"])
        self.assertTrue(report["degraded"])

    def test_floor_violation_fails(self) -> None:
        with support.temp_dir() as tmp:
            workspace = Path(tmp)
            _write_seats(workspace, _three_seats(B={"summary": 40, "innovation": 30, "modeling": 50}))
            report = blind_review.review(workspace)
        self.assertEqual(report["verdict"], "fail")
        self.assertEqual(report["below_floor"], ["B"])

    def test_blockers_veto_even_with_high_scores(self) -> None:
        """阻断项一票否决：分数再高也不通过。"""
        with support.temp_dir() as tmp:
            workspace = Path(tmp)
            seats = _three_seats(A={"summary": 95, "modeling": 95, "results": 95, "writing": 95, "completeness": 95})
            seats["A"]["blockers"] = [{"id": "B3", "claim": "假设与符号矛盾", "evidence": "§3.2 与 §4 表1"}]
            _write_seats(workspace, seats)
            report = blind_review.review(workspace)
        self.assertEqual(report["verdict"], "fail")
        self.assertEqual(report["seats_with_blockers"], ["A"])
        self.assertFalse(report["passed"])
        self.assertTrue(any("一票否决" in item for item in report["issues"]))

    def test_string_blocker_counts(self) -> None:
        with support.temp_dir() as tmp:
            workspace = Path(tmp)
            seats = _three_seats()
            seats["C"]["blockers"] = ["关键结果无法复现"]
            _write_seats(workspace, seats)
            report = blind_review.review(workspace)
        self.assertEqual(report["verdict"], "fail")

    def test_weight_sum_and_evidence_are_enforced(self) -> None:
        with support.temp_dir() as tmp:
            workspace = Path(tmp)
            bad = _seat("A", {"summary": 80, "modeling": 80})
            bad["dimensions"][0]["weight"] = 0.8
            bad["dimensions"][1]["weight"] = 0.5
            bad["dimensions"][0]["evidence"] = ""
            _write_seats(workspace, {"A": bad, "B": _seat("B"), "C": _seat("C")})
            report = blind_review.review(workspace)
        self.assertEqual(report["verdict"], "invalid")
        joined = " | ".join(report["issues"])
        self.assertIn("权重和", joined)
        self.assertIn("evidence", joined)
        self.assertIn("与席位基准", joined)

    def test_non_numeric_and_nan_values_are_invalid_not_crash(self) -> None:
        """score/weight 不是数字或为 NaN：必须判 invalid，不能 traceback，也不能 pass + NaN。"""
        with support.temp_dir() as tmp:
            workspace = Path(tmp)
            bad = _seat("A")
            bad["dimensions"][0]["score"] = "很高"
            bad["dimensions"][1]["weight"] = float("nan")
            _write_seats(workspace, {"A": bad, "B": _seat("B"), "C": _seat("C")})
            report = blind_review.review(workspace)
        self.assertEqual(report["verdict"], "invalid")
        joined = " | ".join(report["issues"])
        self.assertIn("不是数字", joined)
        self.assertIn("不是有限数字", joined)
        self.assertNotIn("A", report["dimension_scores"].get("summary", {}))

    def test_nan_weight_alone_cannot_bypass_weight_sum(self) -> None:
        with support.temp_dir() as tmp:
            workspace = Path(tmp)
            bad = _seat("A", {"summary": 95, "modeling": 95, "results": 95, "writing": 95, "completeness": 95})
            bad["dimensions"][2]["weight"] = float("nan")  # 旧实现：权重和检查被 NaN 绕过
            _write_seats(workspace, {"A": bad, "B": _seat("B"), "C": _seat("C")})
            report = blind_review.review(workspace)
        self.assertEqual(report["verdict"], "invalid")
        self.assertNotIn("A", report["at_award"])

    def test_unknown_duplicate_and_foreign_dimensions_are_invalid(self) -> None:
        with support.temp_dir() as tmp:
            workspace = Path(tmp)
            bad = _seat("A")
            bad["dimensions"][1]["id"] = "summary"  # 重复
            bad["dimensions"][2]["id"] = "model"  # 不在九维之内
            _write_seats(workspace, {"A": bad, "B": _seat("B"), "C": _seat("C")})
            report = blind_review.review(workspace)
        self.assertEqual(report["verdict"], "invalid")
        joined = " | ".join(report["issues"])
        self.assertIn("不在九维之内", joined)
        self.assertIn("重复", joined)
        self.assertIn("缺少席位维度", joined)

    def test_seat_must_use_its_own_dimension_set(self) -> None:
        """B 席不能评 A 席的维度集（否则最重的 innovation 可被换成任意维度）。"""
        with support.temp_dir() as tmp:
            workspace = Path(tmp)
            wrong = _seat("A")
            wrong["seat"] = "B"
            _write_seats(workspace, {"A": _seat("A"), "B": wrong, "C": _seat("C")})
            report = blind_review.review(workspace)
        self.assertEqual(report["verdict"], "invalid")
        joined = " | ".join(report["issues"])
        self.assertIn("innovation", joined)  # B 席缺 innovation
        self.assertIn("不属于该席的维度", joined)

    def test_declared_total_must_match_computation(self) -> None:
        with support.temp_dir() as tmp:
            workspace = Path(tmp)
            inflated = _seat("A")
            inflated["weighted_total"] = 99.0
            _write_seats(workspace, {"A": inflated, "B": _seat("B"), "C": _seat("C")})
            report = blind_review.review(workspace)
            honest = _seat("A")
            honest["weighted_total"] = 82.0
            _write_seats(workspace, {"A": honest, "B": _seat("B"), "C": _seat("C")})
            ok_report = blind_review.review(workspace)
        self.assertEqual(report["verdict"], "invalid")
        self.assertIn("与机器计算", " | ".join(report["issues"]))
        self.assertEqual(ok_report["verdict"], "pass")

    def test_criteria_name_aliases_accepted(self) -> None:
        """rubric output_schema 的 criteria/name 写法也能被读。"""
        with support.temp_dir() as tmp:
            workspace = Path(tmp)
            seats = {}
            for seat in ("A", "B", "C"):
                card = _seat(seat)
                card["criteria"] = [
                    {"name": item["id"], "score": item["score"], "weight": item["weight"], "evidence": item["evidence"]}
                    for item in card["dimensions"]
                ]
                del card["dimensions"]
                seats[seat] = card
            _write_seats(workspace, seats)
            report = blind_review.review(workspace)
        self.assertEqual(report["verdict"], "pass", report["issues"])

    def test_spread_flags_dimension_without_averaging(self) -> None:
        with support.temp_dir() as tmp:
            workspace = Path(tmp)
            _write_seats(
                workspace,
                _three_seats(A={"summary": 95}, B={"summary": 60}),
            )
            report = blind_review.review(workspace)
        self.assertIn("summary", report["recheck_dimensions"])
        self.assertNotIn("modeling", report["recheck_dimensions"])
        self.assertEqual(report["dimension_scores"]["summary"], {"A": 95.0, "B": 60.0, "C": 76.0})
        self.assertEqual(report["totals"]["B"], 76.15)  # 不取平均

    def test_near_identical_is_invalid(self) -> None:
        with support.temp_dir() as tmp:
            workspace = Path(tmp)
            _write_seats(workspace, _three_seats(A={"summary": 81, "modeling": 81, "results": 81}, B={"summary": 80, "modeling": 80, "results": 80}, C={"summary": 80, "modeling": 80, "results": 80}))
            report = blind_review.review(workspace)
        self.assertIn("summary", report["near_identical"])
        self.assertEqual(report["verdict"], "invalid")

    def test_require_award_turns_pass_into_fail(self) -> None:
        with support.temp_dir() as tmp:
            workspace = Path(tmp)
            _write_seats(workspace, _three_seats())
            report = blind_review.review(workspace, require_award=True)
        self.assertEqual(report["verdict"], "fail")

    def test_fewer_seats_is_degraded(self) -> None:
        with support.temp_dir() as tmp:
            workspace = Path(tmp)
            _write_seats(workspace, {"A": _seat("A")})
            report = blind_review.review(workspace, required_seats=1)
        self.assertTrue(report["passed"])
        self.assertTrue(report["degraded"])
        self.assertEqual(blind_review.exit_code_for(report), 3)


class CliTests(unittest.TestCase):
    def test_pass_exit_0(self) -> None:
        with support.temp_dir() as tmp:
            workspace = Path(tmp)
            _write_seats(workspace, _three_seats())
            done = support.run_script(SCRIPT, str(workspace))
            payload = json.loads(support.decode(done.stdout))
        self.assertEqual(done.returncode, 0, support.decode(done.stderr))
        self.assertTrue(payload["passed"])
        # 路径分隔符按 POSIX 归一化后再比：Windows 上是 values\thresholds.json
        self.assertIn("values/thresholds.json", payload["thresholds"].replace("\\", "/"))

    def test_incomplete_exit_3(self) -> None:
        with support.temp_dir() as tmp:
            workspace = Path(tmp)
            _write_seats(workspace, {"A": _seat("A")})
            done = support.run_script(SCRIPT, str(workspace))
        self.assertEqual(done.returncode, 3)

    def test_degraded_single_seat_exit_3(self) -> None:
        with support.temp_dir() as tmp:
            workspace = Path(tmp)
            _write_seats(workspace, {"A": _seat("A")})
            done = support.run_script(SCRIPT, str(workspace), "--seats", "1")
            payload = json.loads(support.decode(done.stdout))
        self.assertTrue(payload["passed"])
        self.assertTrue(payload["degraded"])
        self.assertEqual(done.returncode, 3)

    def test_seats_out_of_range_exit_2(self) -> None:
        with support.temp_dir() as tmp:
            workspace = Path(tmp)
            _write_seats(workspace, _three_seats())
            done = support.run_script(SCRIPT, str(workspace), "--seats", "0")
        self.assertEqual(done.returncode, 2)

    def test_explicit_thresholds_path_is_reported(self) -> None:
        with support.temp_dir() as tmp:
            workspace = Path(tmp)
            _write_seats(workspace, _three_seats())
            custom = Path(tmp) / "custom-thresholds.json"
            custom.write_text('{"blindReview": {"floor": 75}}', encoding="utf-8")
            done = support.run_script(SCRIPT, str(workspace), "--thresholds", str(custom))
            payload = json.loads(support.decode(done.stdout))
        self.assertEqual(payload["floor"], 75.0)
        self.assertEqual(payload["thresholds"], str(custom))

    def test_missing_workspace_exit_2(self) -> None:
        done = support.run_script(SCRIPT, str(Path(support.REPO_ROOT) / "no-such-workspace"))
        self.assertEqual(done.returncode, 2)


if __name__ == "__main__":
    unittest.main()
