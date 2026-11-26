# -*- coding: utf-8 -*-
"""1.3.1 新增统计一键函数测试：多项/Dirichlet/GLMM/AFT。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

sys.path.insert(0, str(support.REPO_ROOT / "skills" / "模型库" / "代码实现层"))
import standard_toolkit as toolkit  # noqa: E402


class MultinomialTests(unittest.TestCase):
    def test_multinomial_logit_returns_param_and_prediction_tables(self) -> None:
        rng = np.random.default_rng(11)
        data = pd.DataFrame(
            {
                "x": rng.normal(size=80),
                "y": rng.choice(["a", "b", "c"], size=80, p=[0.5, 0.3, 0.2]),
            }
        )
        result = toolkit.multinomial_logit(data, "y", ["x"])
        self.assertIn("params", result)
        self.assertEqual(result["params"].shape, (2, 2))
        self.assertEqual(result["predicted"].shape, (80, 3))
        self.assertEqual(result["predicted"].columns.tolist(), ["a", "b", "c"])
        self.assertTrue(np.isfinite(result["aic"]))

    def test_single_class_response_fails(self) -> None:
        data = pd.DataFrame({"x": [1, 2, 3], "y": ["a", "a", "a"]})
        with self.assertRaises(ValueError):
            toolkit.multinomial_logit(data, "y", ["x"])


class DirichletTests(unittest.TestCase):
    def test_dirichlet_multinomial_fits_overdispersion(self) -> None:
        counts = pd.DataFrame({"head": [8, 3, 10], "call": [2, 5, 4], "approach": [1, 2, 3]})
        result = toolkit.dirichlet_multinomial(counts)
        self.assertEqual(len(result["alpha"]), 3)
        self.assertGreater(result["alpha0"], 0)
        self.assertTrue(0 < result["overdispersion"] < 1)
        self.assertTrue(np.isfinite(result["aic"]))

    def test_empty_counts_fail(self) -> None:
        with self.assertRaises(ValueError):
            toolkit.dirichlet_multinomial(pd.DataFrame({"a": [0, 0], "b": [0, 0]}))


class GLMMTests(unittest.TestCase):
    def test_glmm_binomial_fits_random_intercept(self) -> None:
        rng = np.random.default_rng(12)
        groups = np.repeat(np.arange(6), 12)
        x = rng.normal(size=len(groups))
        linear = 0.2 * x + 0.4 * np.sin(groups)
        y = rng.binomial(1, 1 / (1 + np.exp(-linear)))
        data = pd.DataFrame({"y": y, "x": x, "g": groups})
        result = toolkit.glmm_binomial(data, "y", ["x"], ["g"])
        self.assertEqual(result["model"], "glmm_binomial")
        self.assertIn("estimate", result["params"])
        self.assertGreater(len(result["params"]), 2)

    def test_non_binary_response_fails(self) -> None:
        data = pd.DataFrame({"y": [0, 1, 2], "x": [1, 2, 3], "g": [1, 1, 2]})
        with self.assertRaises(ValueError):
            toolkit.glmm_binomial(data, "y", ["x"], ["g"])


class AFTTests(unittest.TestCase):
    def test_weibull_aft_recovers_positive_covariate(self) -> None:
        rng = np.random.default_rng(13)
        n = 120
        x = rng.normal(size=n)
        duration = np.exp(1.0 + 0.4 * x + rng.normal(0, 0.5, n))
        event = rng.binomial(1, 0.8, n)
        data = pd.DataFrame({"T": duration, "E": event, "x": x})
        result = toolkit.aft_survival(data, "T", "E", ["x"])
        self.assertEqual(result["model"], "weibull_aft")
        self.assertTrue(result["params"].loc["x", "time_ratio"] > 1.0)
        self.assertTrue(0 <= result["concordance_index"] <= 1)
        self.assertTrue(np.isfinite(result["aic"]))

    def test_nonpositive_duration_fails(self) -> None:
        data = pd.DataFrame({"T": [0, 1, 2], "E": [1, 0, 1], "x": [1, 2, 3]})
        with self.assertRaises(ValueError):
            toolkit.aft_survival(data, "T", "E", ["x"])


if __name__ == "__main__":
    unittest.main()
