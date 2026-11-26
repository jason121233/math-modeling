# -*- coding: utf-8 -*-
"""夹具在线核对测试：离线注入 fetcher，不依赖真实网络。"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

sys.path.insert(0, str(support.SCRIPTS_DIR))
import fixture_online  # noqa: E402


def _fixture(tmp: str, payload: dict) -> Path:
    root = Path(tmp) / "minimal-ok" / "2026C"
    root.mkdir(parents=True)
    (root / "online_checks.json").write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8"
    )
    return root


def _item(title: str, year: int | None = None) -> dict:
    item: dict = {"title": [title], "DOI": "10.1234/test"}
    if year is not None:
        item["published"] = {"date-parts": [[year]]}
    return item


class FixtureOnlineTests(unittest.TestCase):
    def test_matching_crossref_result_passes(self) -> None:
        payload = {
            "schemaVersion": "1.3.2",
            "checks": [
                {
                    "id": "penguin",
                    "provider": "crossref",
                    "query": "African penguin acoustic",
                    "expectTitleAll": ["penguin", "acoustic"],
                    "minYear": 2000,
                }
            ],
        }
        with support.temp_dir() as tmp:
            root = _fixture(tmp, payload)

            def fetcher(check: dict, timeout: float) -> list[dict]:
                return [_item("Acoustic communication in the African penguin", 2021)]

            result = fixture_online.check_fixture(root, fetcher=fetcher)
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["checks"][0]["status"], "CURRENT")
        self.assertEqual(result["checks"][0]["latest"]["year"], 2021)

    def test_latest_matched_item_is_displayed(self) -> None:
        payload = {
            "schemaVersion": "1.3.2",
            "checks": [{"id": "x", "provider": "crossref", "query": "x", "expectTitleAny": ["penguin"]}],
        }
        with support.temp_dir() as tmp:
            root = _fixture(tmp, payload)

            def fetcher(check: dict, timeout: float) -> list[dict]:
                return [_item("African penguin 1999", 1999), _item("African penguin 2024", 2024)]

            result = fixture_online.check_fixture(root, fetcher=fetcher)
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["checks"][0]["latest"]["year"], 2024)

    def test_wrong_topic_fails(self) -> None:
        payload = {
            "schemaVersion": "1.3.2",
            "checks": [{"id": "penguin", "provider": "crossref", "query": "x", "expectTitleAny": ["penguin"]}],
        }
        with support.temp_dir() as tmp:
            root = _fixture(tmp, payload)
            result = fixture_online.check_fixture(root, fetcher=lambda check, timeout: [_item("Electric vehicle charging")])
        self.assertEqual(result["status"], "FAIL")
        self.assertEqual(result["checks"][0]["status"], "MISMATCH")

    def test_network_error_is_skip_not_pass(self) -> None:
        payload = {
            "schemaVersion": "1.3.2",
            "checks": [{"id": "penguin", "provider": "crossref", "query": "x", "expectTitleAny": ["penguin"]}],
        }
        with support.temp_dir() as tmp:
            root = _fixture(tmp, payload)

            def fetcher(check: dict, timeout: float) -> list[dict]:
                raise fixture_online.OnlineError("HTTP 429 Too Many Requests")

            result = fixture_online.check_fixture(root, fetcher=fetcher)
        self.assertEqual(result["status"], "SKIP")
        self.assertEqual(result["checks"][0]["status"], "SKIP")

    def test_missing_checks_is_skip(self) -> None:
        with support.temp_dir() as tmp:
            root = Path(tmp) / "minimal-ok" / "2026C"
            root.mkdir(parents=True)
            result = fixture_online.check_fixture(root)
        self.assertEqual(result["status"], "SKIP")
        self.assertIn("无 online_checks.json", result["detail"])

    def test_empty_checks_is_fail(self) -> None:
        with support.temp_dir() as tmp:
            root = _fixture(tmp, {"schemaVersion": "1.3.2", "checks": []})
            result = fixture_online.check_fixture(root)
        self.assertEqual(result["status"], "FAIL")

    def test_empty_match_terms_is_fail(self) -> None:
        payload = {
            "schemaVersion": "1.3.2",
            "checks": [{"id": "x", "provider": "crossref", "query": "x"}],
        }
        with support.temp_dir() as tmp:
            root = _fixture(tmp, payload)
            result = fixture_online.check_fixture(root)
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("expectTitleAll", result["checks"][0]["detail"])

    def test_missing_year_does_not_reject(self) -> None:
        """Crossref 不总返回 published；缺年份不能拿来当反证。"""
        payload = {
            "schemaVersion": "1.3.2",
            "checks": [{"id": "x", "provider": "crossref", "query": "x", "expectTitleAny": ["penguin"], "minYear": 2010}],
        }
        with support.temp_dir() as tmp:
            root = _fixture(tmp, payload)
            result = fixture_online.check_fixture(root, fetcher=lambda check, timeout: [_item("African penguin")])
        self.assertEqual(result["status"], "PASS")


if __name__ == "__main__":
    unittest.main()
