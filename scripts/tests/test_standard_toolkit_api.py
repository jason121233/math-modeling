# -*- coding: utf-8 -*-
"""P3-06：SKILL §7.3 列出的函数必须真实存在，demo 的 Cronbach α 必须为正且可用。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

TOOLKIT_DIR = support.REPO_ROOT / "skills" / "模型库" / "代码实现层"
sys.path.insert(0, str(TOOLKIT_DIR))
import standard_toolkit  # noqa: E402


API_NAMES = (
    "data_preprocess", "entropy_weight", "topsis", "gm11", "ols_regression", "arima_forecast",
    "linear_program", "descriptive_statistics", "correlation_matrix", "ttest_independent",
    "cronbach_alpha", "kmo_bartlett", "plot_multi_series", "plot_grouped_bar",
    "plot_correlation_heatmap", "plot_radar", "plot_sensitivity", "data_quality_table",
    "kruskal_dunn_holm", "effect_size_cliff", "grouped_cv_indices", "classification_metrics_table",
    "bootstrap_ci", "mcnemar_test", "fit_decay_curve", "effectiveness_index",
    "sample_size_proportion", "multinomial_logit", "dirichlet_multinomial", "glmm_binomial",
    "aft_survival", "save_excel",
)


class ToolkitApiTests(unittest.TestCase):
    def test_skill_functions_exist(self) -> None:
        missing = [name for name in API_NAMES if not hasattr(standard_toolkit, name)]
        self.assertEqual(missing, [])

    def test_demo_alpha_positive(self) -> None:
        import numpy as np
        import pandas as pd

        rng = np.random.default_rng(42)
        latent = rng.normal(size=(20, 1))
        survey = pd.DataFrame(latent + rng.normal(0, 0.35, size=(20, 5)))
        self.assertGreaterEqual(standard_toolkit.cronbach_alpha(survey), 0.6)


if __name__ == "__main__":
    unittest.main()
