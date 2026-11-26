# -*- coding: utf-8 -*-
"""亚太赛 C 题 Python 标准化计算工具包（v1.3.2；2026C 专用函数为 1.2.2 增补）。

设计原则
--------
1. 数值一律由本工具包在本机真实运行得到；调用方不得把函数签名当结果。
2. 只依赖 pandas / numpy / scipy / scikit-learn / matplotlib / seaborn /
   statsmodels / pulp / openpyxl，不引入清单外第三方库。
3. 每个函数都写清输入形状、输出含义；失败时抛 ValueError，不返回沉默的假值。
4. 论文、表格、图注只能引用运行后保存的 CSV / Excel / PNG / JSON，不手抄数值。

1.3.1 增补
----------
- ``multinomial_logit``：多项 logit 一键拟合；
- ``dirichlet_multinomial``：Dirichlet-多项的浓度参数/过度分散拟合；
- ``glmm_binomial``：二项 GLMM（statsmodels 变分 Bayes 随机截距）；
- ``aft_survival``：Weibull AFT 生存模型（内置 scipy MLE，不依赖 lifelines）。

用法
----
把本文件复制到工作区（或 ``sys.path.insert`` 指向本目录），例如::

    from standard_toolkit import data_preprocess, entropy_weight, topsis

本文件末尾的 ``demo()`` 使用**合成的演示数据**验证全链路；它打印的是演示输出，
不是任何赛题结果。正式求解必须把 ``df`` 换成赛题数据后重新运行。
"""

from __future__ import annotations

import os
import warnings
from typing import Iterable, Mapping, Sequence

import numpy as np
import pandas as pd
import matplotlib

matplotlib.use("Agg")  # 无显示器环境也能保存 300 dpi 图
import matplotlib.pyplot as plt
import seaborn as sns
from sklearn.preprocessing import MinMaxScaler, StandardScaler  # noqa: F401  (对外统一导出)

plt.rcParams["font.sans-serif"] = [
    "SimHei",
    "Microsoft YaHei",
    "Noto Sans CJK SC",
    "WenQuanYi Zen Hei",
    "DejaVu Sans",
]
plt.rcParams["axes.unicode_minus"] = False

__all__ = [
    "data_preprocess",
    "entropy_weight",
    "topsis",
    "gm11",
    "ols_regression",
    "arima_forecast",
    "linear_program",
    "descriptive_statistics",
    "correlation_matrix",
    "ttest_independent",
    "cronbach_alpha",
    "kmo_bartlett",
    "plot_multi_series",
    "plot_grouped_bar",
    "plot_correlation_heatmap",
    "plot_radar",
    "plot_sensitivity",
    "save_excel",
    "data_quality_table",
    "kruskal_dunn_holm",
    "effect_size_cliff",
    "grouped_cv_indices",
    "classification_metrics_table",
    "bootstrap_ci",
    "mcnemar_test",
    "fit_decay_curve",
    "effectiveness_index",
    "sample_size_proportion",
    "multinomial_logit",
    "dirichlet_multinomial",
    "glmm_binomial",
    "aft_survival",
    "demo",
]


# ── 0. 内部工具 ───────────────────────────────────────────────────────────────


def _numeric_frame(df: pd.DataFrame) -> pd.DataFrame:
    """只保留数值列；缺失值用列均值填补，整列为空时补 0。"""
    if not isinstance(df, pd.DataFrame):
        raise TypeError("df 必须是 pandas.DataFrame")
    numeric = df.select_dtypes(include=np.number).copy()
    if numeric.empty:
        raise ValueError("df 中没有数值列，无法预处理")
    numeric = numeric.replace([np.inf, -np.inf], np.nan)
    means = numeric.mean(numeric_only=True)
    numeric = numeric.fillna(means).fillna(0.0)
    return numeric


def _check_matrix(matrix: np.ndarray, name: str = "matrix") -> np.ndarray:
    arr = np.asarray(matrix, dtype=float)
    if arr.ndim != 2:
        raise ValueError(f"{name} 必须是二维矩阵，当前维度为 {arr.ndim}")
    if arr.shape[0] < 2:
        raise ValueError(f"{name} 至少需要 2 个样本")
    if arr.shape[1] < 1:
        raise ValueError(f"{name} 至少需要 1 个指标")
    if not np.all(np.isfinite(arr)):
        raise ValueError(f"{name} 含 NaN/Inf，请先做缺失值处理")
    return arr


def _save_figure(fig: plt.Figure, path: str | os.PathLike, dpi: int = 300) -> str:
    """统一按 300 dpi、tight bbox 保存，返回绝对路径。"""
    path = os.fspath(path)
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    fig.savefig(path, dpi=dpi, bbox_inches="tight")
    plt.close(fig)
    return os.path.abspath(path)


# ── 1. 数据预处理 ────────────────────────────────────────────────────────────


def data_preprocess(
    df: pd.DataFrame, neg_cols: Sequence[str] | None = None
) -> tuple[np.ndarray, list[str]]:
    """缺失值均值填充 → 负向指标正向化 → 0–1 归一化。

    输入
    ----
    df : DataFrame，含样本行与数值指标列；非数值列自动忽略。
    neg_cols : 负向指标列名列表（越小越好），可为 None。

    输出
    ----
    scaled : shape=(n_samples, n_indicators) 的 0–1 矩阵。
    columns : 参与计算的数值列名，顺序与 scaled 的列一一对应。

    说明
    ----
    负向指标用 ``max(x) - x`` 正向化；若该列最大值等于最小值，置 0。
    该变换要求负向指标非负；若原始值可能为负，请先平移再做本函数。
    """
    numeric = _numeric_frame(df)
    neg_cols = list(neg_cols or [])

    missing = [c for c in neg_cols if c not in numeric.columns]
    if missing:
        raise ValueError(f"neg_cols 中的列不存在或不是数值列：{missing}")

    for col in neg_cols:
        col_max = numeric[col].max()
        numeric[col] = col_max - numeric[col]
        if numeric[col].max() == numeric[col].min():
            numeric[col] = 0.0

    # 常量列 MinMaxScaler 会全置 0，这里显式处理，语义更清楚。
    for col in numeric.columns:
        if numeric[col].max() == numeric[col].min():
            numeric[col] = 0.0

    scaler = MinMaxScaler()
    scaled = scaler.fit_transform(numeric)
    return scaled, numeric.columns.tolist()


# ── 2. 评价类模型 ────────────────────────────────────────────────────────────


def entropy_weight(scaled_matrix: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """熵权法：由标准化决策矩阵计算指标权重与信息熵。

    输入
    ----
    scaled_matrix : shape=(n_samples, n_indicators)，建议先过 data_preprocess，
                    元素非负；若出现负值，函数会先整体平移到非负。

    输出
    ----
    w : shape=(n_indicators,) 的权重，和为 1（全零差异时退化为等权）。
    e : shape=(n_indicators,) 的信息熵，取值 [0, 1]。
    """
    x = _check_matrix(scaled_matrix, "scaled_matrix")
    if np.any(x < 0):
        x = x - x.min(axis=0, keepdims=True)

    col_sum = x.sum(axis=0, keepdims=True)
    zero_col = np.isclose(col_sum, 0.0).ravel()
    p = np.zeros_like(x, dtype=float)
    nz = ~zero_col
    if np.any(nz):
        p[:, nz] = x[:, nz] / col_sum[:, nz]
        # 零概率按极小值处理后再归一化，避免 log(0) 且不破坏列和为 1。
        p[:, nz] = np.clip(p[:, nz], 1e-12, None)
        p[:, nz] = p[:, nz] / p[:, nz].sum(axis=0, keepdims=True)

    k = 1.0 / np.log(x.shape[0])
    e = np.ones(x.shape[1], dtype=float)
    if np.any(nz):
        e[nz] = -k * np.sum(p[:, nz] * np.log(p[:, nz]), axis=0)
    e = np.clip(e, 0.0, 1.0)

    d = 1.0 - e
    if np.isclose(d.sum(), 0.0):
        warnings.warn("所有指标的信息熵都为 1，差异度为 0，退化为等权。", RuntimeWarning)
        w = np.full(x.shape[1], 1.0 / x.shape[1])
    else:
        w = d / d.sum()
    return w, e


def topsis(df: pd.DataFrame, neg_cols: Sequence[str] | None = None) -> pd.DataFrame:
    """熵权-TOPSIS 综合评价。

    输入
    ----
    df : 原始 DataFrame，索引作为样本标识。
    neg_cols : 负向指标列名。

    输出
    ----
    DataFrame，列：样本 / 综合得分 / 排名，按排名升序。
    得分越大越优；排名 1 为最优。
    """
    scaled, _ = data_preprocess(df, neg_cols)
    w, _ = entropy_weight(scaled)
    weighted = scaled * w

    ideal_best = weighted.max(axis=0)
    ideal_worst = weighted.min(axis=0)
    d_best = np.sqrt(np.sum((weighted - ideal_best) ** 2, axis=1))
    d_worst = np.sqrt(np.sum((weighted - ideal_worst) ** 2, axis=1))
    denominator = d_best + d_worst
    score = np.divide(
        d_worst,
        denominator,
        out=np.full_like(d_worst, 0.5, dtype=float),
        where=~np.isclose(denominator, 0.0),
    )

    result = pd.DataFrame(
        {
            "样本": df.index,
            "综合得分": score,
            "排名": pd.Series(score).rank(ascending=False, method="min").astype(int),
        }
    )
    return result.sort_values(["排名", "样本"], kind="stable").reset_index(drop=True)


# ── 3. 预测类模型 ────────────────────────────────────────────────────────────


def gm11(x0: Sequence[float], predict_step: int = 3) -> np.ndarray:
    """灰色预测 GM(1,1)：小样本、非负、近似指数序列。

    输入
    ----
    x0 : 一维历史时序，长度 n≥4，元素 > 0。
    predict_step : 向未来预测的步数（≥0）。

    输出
    ----
    ndarray，长度 n + predict_step；前 n 个是历史拟合值，后 predict_step 个是预测值。

    说明
    ----
    预测式为 ``x0_hat(k) = (x0[0] - b/a) * (1 - exp(a)) * exp(-a*k)``（k≥1），
    ``x0_hat(0) = x0[0]``。若发展系数 |a| 接近 0，模型退化为常数，抛 ValueError。
    """
    x0 = np.asarray(x0, dtype=float).ravel()
    if x0.size < 4:
        raise ValueError("GM(1,1) 至少需要 4 个历史点")
    if not np.all(np.isfinite(x0)):
        raise ValueError("x0 含 NaN/Inf")
    if np.any(x0 <= 0):
        raise ValueError("GM(1,1) 要求历史序列严格为正；若含 0/负值请先平移或改用其他模型")
    if int(predict_step) < 0:
        raise ValueError("predict_step 不能为负")

    n = x0.size
    x1 = np.cumsum(x0)
    z1 = 0.5 * (x1[1:] + x1[:-1])
    B = np.vstack([-z1, np.ones(n - 1)]).T
    Y = x0[1:]
    a, b = np.linalg.lstsq(B, Y, rcond=None)[0]
    if abs(a) < 1e-12:
        raise ValueError("发展系数 a≈0，GM(1,1) 退化，请改用其他预测模型")

    horizon = n + int(predict_step)
    k = np.arange(horizon, dtype=float)
    fitted = (x0[0] - b / a) * (1.0 - np.exp(a)) * np.exp(-a * k)
    fitted[0] = x0[0]
    return fitted


def ols_regression(
    df: pd.DataFrame,
    y_col: str,
    x_cols: Sequence[str] | None = None,
    *,
    add_constant: bool = True,
    cov_type: str = "nonrobust",
) -> dict:
    """多元线性回归，强制使用 statsmodels.api.OLS。

    输入
    ----
    df : DataFrame。
    y_col : 因变量列名。
    x_cols : 自变量列名；None 表示除 y_col 外所有数值列。
    add_constant : 是否自动加截距（默认 True）。
    cov_type : statsmodels 协方差类型，如 ``nonrobust`` / ``HC3`` / ``HAC``。

    输出
    ----
    dict，键：
      ``params`` (Series)、``pvalues`` (Series)、``conf_int`` (DataFrame)、
      ``rsquared``、``rsquared_adj``、``fvalue``、``f_pvalue``、
      ``nobs``、``summary``（文本）。
    """
    import statsmodels.api as sm

    if y_col not in df.columns:
        raise ValueError(f"y_col 不存在：{y_col}")
    if x_cols is None:
        x_cols = [c for c in df.select_dtypes(include=np.number).columns if c != y_col]
    x_cols = list(x_cols)
    if not x_cols:
        raise ValueError("至少需要 1 个自变量")

    data = df[[y_col, *x_cols]].apply(pd.to_numeric, errors="coerce").dropna()
    if len(data) <= len(x_cols) + int(add_constant):
        raise ValueError(f"有效样本 {len(data)} 不足以估计 {len(x_cols)} 个自变量")

    X = data[x_cols]
    if add_constant:
        X = sm.add_constant(X, has_constant="add")
    model = sm.OLS(data[y_col], X)
    fit = model.fit(cov_type=cov_type)
    conf = fit.conf_int()
    conf.columns = ["下限", "上限"]
    return {
        "params": fit.params,
        "pvalues": fit.pvalues,
        "conf_int": conf,
        "rsquared": float(fit.rsquared),
        "rsquared_adj": float(fit.rsquared_adj),
        "fvalue": float(fit.fvalue) if np.isfinite(fit.fvalue) else float("nan"),
        "f_pvalue": float(fit.f_pvalue) if np.isfinite(fit.f_pvalue) else float("nan"),
        "nobs": int(fit.nobs),
        "summary": str(fit.summary()),
    }


def arima_forecast(
    series: Sequence[float] | pd.Series,
    order: tuple[int, int, int] = (1, 1, 1),
    steps: int = 5,
    *,
    alpha: float = 0.05,
) -> pd.DataFrame:
    """ARIMA 时序预测，强制使用 statsmodels.tsa.arima.model.ARIMA。

    输入
    ----
    series : 一维历史序列；带 DatetimeIndex 时输出保留时间索引。
    order : (p, d, q)。
    steps : 预测步数（≥1）。
    alpha : 显著性水平，默认 0.05 → 95% 置信区间。

    输出
    ----
    DataFrame，列：``预测值`` / ``下限`` / ``上限``；索引为未来步。
    """
    from statsmodels.tsa.arima.model import ARIMA

    if isinstance(series, pd.Series):
        y = series.astype(float).copy()
        index = y.index
    else:
        y = pd.Series(np.asarray(series, dtype=float).ravel())
        index = y.index
    if y.isna().any():
        raise ValueError("series 含缺失值，请先插值或删除")
    if len(y) < max(8, sum(order) + 2):
        raise ValueError(f"序列长度 {len(y)} 过短，至少需要 max(8, p+d+q+2) 个点")
    if int(steps) < 1:
        raise ValueError("steps 必须 ≥1")

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        trend = "c" if order[1] == 0 else "t"
        fit = ARIMA(y, order=order, trend=trend).fit()
        forecast = fit.get_forecast(steps=int(steps))
        mean = np.asarray(forecast.predicted_mean, dtype=float)
        conf = np.asarray(forecast.conf_int(alpha=alpha), dtype=float)

    if isinstance(index, pd.DatetimeIndex):
        freq = index.freq or pd.infer_freq(index)
        if freq is not None:
            future_index = pd.date_range(start=index[-1], periods=int(steps) + 1, freq=freq)[1:]
        else:
            future_index = pd.date_range(start=index[-1], periods=int(steps) + 1, freq="D")[1:]
    else:
        future_index = pd.RangeIndex(start=len(index), stop=len(index) + int(steps))

    out = pd.DataFrame(
        {"预测值": mean, "下限": conf[:, 0], "上限": conf[:, 1]},
        index=future_index,
    )
    out.index.name = "时间"
    return out


# ── 4. 优化类模型 ────────────────────────────────────────────────────────────


def linear_program(
    c: Sequence[float],
    A_ub: Sequence[Sequence[float]],
    b_ub: Sequence[float],
    A_eq: Sequence[Sequence[float]] | None = None,
    b_eq: Sequence[float] | None = None,
    var_type: str | Sequence[str] = "Continuous",
) -> tuple[list[float] | None, float | None]:
    """线性/整数规划（优先 PuLP，连续型问题在 PuLP 4.x 下自动回退 scipy）。

    输入
    ----
    c : 目标函数系数，长度 n。
    A_ub, b_ub : 不等式约束 ``A_ub x <= b_ub``；无不等式时传 ``[]`` / ``[]``。
    A_eq, b_eq : 等式约束 ``A_eq x == b_eq``，可选。
    var_type : ``Continuous`` / ``Integer`` / ``Binary``，或长度 n 的列表。

    输出
    ----
    (solution, objective_value)；不可行/无界时返回 ``(None, None)``。
    变量默认下界 0；Binary 额外上界 1。

    兼容性
    ------
    PuLP 3.x 使用 CBC；PuLP 4.x 改为 Rust 内核且不随包提供 CBC，连续型问题
    自动改用 ``scipy.optimize.linprog``（同一 LP，结果一致）；整数/0-1 规划
    在 PuLP 4.x 下无法求解，需 ``pip install "pulp>=3.0,<4"``。
    """
    c = np.asarray(c, dtype=float).ravel()
    if c.size == 0:
        raise ValueError("c 不能为空")
    n = c.size

    A_ub_arr = np.asarray(A_ub, dtype=float)
    b_ub_arr = np.asarray(b_ub, dtype=float).ravel()
    if A_ub_arr.size:
        if A_ub_arr.ndim != 2 or A_ub_arr.shape[1] != n:
            raise ValueError(f"A_ub 形状应为 (m, {n})，当前 {A_ub_arr.shape}")
        if A_ub_arr.shape[0] != b_ub_arr.size:
            raise ValueError("A_ub 行数与 b_ub 长度不一致")
    elif b_ub_arr.size:
        raise ValueError("A_ub 为空但 b_ub 非空")
    else:
        A_ub_arr = np.empty((0, n), dtype=float)

    if A_eq is not None or b_eq is not None:
        if A_eq is None or b_eq is None:
            raise ValueError("A_eq 与 b_eq 必须同时提供")
        A_eq_arr = np.asarray(A_eq, dtype=float)
        b_eq_arr = np.asarray(b_eq, dtype=float).ravel()
        if A_eq_arr.ndim != 2 or A_eq_arr.shape[1] != n:
            raise ValueError(f"A_eq 形状应为 (m, {n})，当前 {A_eq_arr.shape}")
        if A_eq_arr.shape[0] != b_eq_arr.size:
            raise ValueError("A_eq 行数与 b_eq 长度不一致")
    else:
        A_eq_arr = None
        b_eq_arr = None

    if isinstance(var_type, str):
        var_types = [var_type] * n
    else:
        var_types = list(var_type)
        if len(var_types) != n:
            raise ValueError("var_type 列表长度必须等于变量数")
    allowed = {"Continuous", "Integer", "Binary"}
    if not set(var_types).issubset(allowed):
        raise ValueError(f"var_type 只能是 {sorted(allowed)}")

    import pulp

    # PuLP 4.x 没有 CBC 且 API 已变；连续型问题直接用 scipy 求同一个 LP。
    if not hasattr(pulp, "PULP_CBC_CMD"):
        if any(kind != "Continuous" for kind in var_types):
            raise RuntimeError(
                "当前 PuLP 4.x 不提供 CBC，整数/0-1 规划请执行 "
                "pip install \"pulp>=3.0,<4\" 后重试"
            )
        from scipy.optimize import linprog

        bounds = [(0, None)] * n
        result = linprog(
            c=-c,
            A_ub=A_ub_arr if A_ub_arr.size else None,
            b_ub=b_ub_arr if A_ub_arr.size else None,
            A_eq=A_eq_arr,
            b_eq=b_eq_arr,
            bounds=bounds,
            method="highs",
        )
        if not result.success:
            return None, None
        return [float(v) for v in result.x], float(-result.fun)

    prob = pulp.LpProblem("LP", pulp.LpMaximize)
    x = []
    for i, kind in enumerate(var_types):
        kwargs = {"lowBound": 0, "cat": kind}
        if kind == "Binary":
            kwargs["upBound"] = 1
        x.append(pulp.LpVariable(f"x{i}", **kwargs))

    prob += pulp.lpSum(float(c[i]) * x[i] for i in range(n))
    for row, rhs in zip(A_ub_arr, b_ub_arr):
        prob += pulp.lpSum(float(row[j]) * x[j] for j in range(n)) <= float(rhs)
    if A_eq_arr is not None:
        for row, rhs in zip(A_eq_arr, b_eq_arr):
            prob += pulp.lpSum(float(row[j]) * x[j] for j in range(n)) == float(rhs)

    status = prob.solve(pulp.PULP_CBC_CMD(msg=False))
    if pulp.LpStatus[status] != "Optimal":
        return None, None
    solution = [float(v.value()) if v.value() is not None else None for v in x]
    objective = pulp.value(prob.objective)
    return solution, float(objective) if objective is not None else None


# ── 5. 统计检验 ──────────────────────────────────────────────────────────────


def descriptive_statistics(df: pd.DataFrame) -> pd.DataFrame:
    """描述性统计：``df.describe().T``，含 count/mean/std/min/四分位/max。"""
    numeric = _numeric_frame(df)
    return numeric.describe().T


def correlation_matrix(df: pd.DataFrame, method: str = "pearson") -> pd.DataFrame:
    """Pearson / Spearman 相关系数矩阵。

    method : ``pearson``（默认）或 ``spearman``；大小写不敏感。
    """
    method = method.lower()
    if method not in {"pearson", "spearman"}:
        raise ValueError("method 只能是 pearson 或 spearman")
    numeric = _numeric_frame(df)
    if numeric.shape[1] < 2:
        raise ValueError("至少需要 2 个数值列")
    return numeric.corr(method=method)


def ttest_independent(
    group_a: Sequence[float],
    group_b: Sequence[float],
    *,
    equal_var: bool = False,
) -> dict:
    """独立样本 t 检验（scipy.stats.ttest_ind）。

    输出 dict：``t_stat``、``p_value``、``df``（Welch 近似自由度）、
    ``mean_a``、``mean_b``、``n_a``、``n_b``。
    """
    from scipy import stats

    a = np.asarray(group_a, dtype=float).ravel()
    b = np.asarray(group_b, dtype=float).ravel()
    a = a[np.isfinite(a)]
    b = b[np.isfinite(b)]
    if a.size < 2 or b.size < 2:
        raise ValueError("每组至少需要 2 个有效观测")
    result = stats.ttest_ind(a, b, equal_var=equal_var, nan_policy="omit")
    if equal_var:
        df_value = a.size + b.size - 2
    else:
        va, vb = np.var(a, ddof=1), np.var(b, ddof=1)
        numerator = (va / a.size + vb / b.size) ** 2
        denominator = (va / a.size) ** 2 / (a.size - 1) + (vb / b.size) ** 2 / (b.size - 1)
        df_value = numerator / denominator if denominator else float("nan")
    return {
        "t_stat": float(result.statistic),
        "p_value": float(result.pvalue),
        "df": float(df_value),
        "mean_a": float(a.mean()),
        "mean_b": float(b.mean()),
        "n_a": int(a.size),
        "n_b": int(b.size),
    }


def cronbach_alpha(df: pd.DataFrame) -> float:
    """Cronbach α 信度系数。

    输入为受访者 × 题项（≥2 个数值列、≥2 行）；输出 α ∈ (-∞,1]。
    """
    items = _numeric_frame(df)
    if items.shape[0] < 2 or items.shape[1] < 2:
        raise ValueError("Cronbach α 至少需要 2 行 × 2 列")
    item_variance = items.var(axis=0, ddof=1).sum()
    total_variance = items.sum(axis=1).var(ddof=1)
    if np.isclose(total_variance, 0.0):
        raise ValueError("总得分方差为 0，无法计算 α")
    k = items.shape[1]
    return float(k / (k - 1) * (1 - item_variance / total_variance))


def kmo_bartlett(df: pd.DataFrame) -> dict:
    """KMO 检验 + Bartlett 球形检验（纯 numpy/scipy 实现）。

    输入
    ----
    df : 样本 × 指标，数值列；至少 2 列，且样本数 > 指标数。

    输出
    ----
    dict：``kmo``、``bartlett_chi_square``、``bartlett_df``、``bartlett_p_value``。
    相关系数矩阵奇异、样本不足或列共线时抛 ValueError。
    """
    from scipy import stats

    items = _numeric_frame(df)
    if items.shape[1] < 2:
        raise ValueError("KMO 至少需要 2 个指标")
    n, p = items.shape
    if n <= p:
        raise ValueError(f"样本数 {n} 必须大于指标数 {p}")

    R = np.corrcoef(items.to_numpy(dtype=float), rowvar=False)
    if not np.all(np.isfinite(R)):
        raise ValueError("相关系数矩阵含 NaN，可能有常量列")
    try:
        R_inv = np.linalg.inv(R)
    except np.linalg.LinAlgError as exc:
        raise ValueError("相关系数矩阵奇异（指标高度共线），KMO 不可计算") from exc

    d = np.sqrt(np.diag(R_inv))
    partial = -R_inv / np.outer(d, d)
    np.fill_diagonal(partial, 0.0)
    R_off = R.copy()
    np.fill_diagonal(R_off, 0.0)

    r2 = np.sum(R_off ** 2)
    p2 = np.sum(partial ** 2)
    kmo = float(r2 / (r2 + p2)) if (r2 + p2) > 0 else float("nan")

    sign, logdet = np.linalg.slogdet(R)
    if sign <= 0:
        raise ValueError("相关系数矩阵行列式 ≤0，Bartlett 检验不可计算")
    chi_square = float(-(n - 1 - (2 * p + 5) / 6) * logdet)
    df_value = int(p * (p - 1) / 2)
    p_value = float(stats.chi2.sf(chi_square, df_value))
    return {
        "kmo": kmo,
        "bartlett_chi_square": chi_square,
        "bartlett_df": df_value,
        "bartlett_p_value": p_value,
    }


# ── 6. 学术可视化 ────────────────────────────────────────────────────────────


def plot_multi_series(
    df: pd.DataFrame,
    x: str,
    y_cols: Sequence[str],
    path: str | os.PathLike,
    *,
    xlabel: str | None = None,
    ylabel: str | None = None,
    title: str | None = None,
) -> str:
    """多系列折线图（预测/模型对比）；保存 dpi=300、bbox_inches='tight'。"""
    if x not in df.columns:
        raise ValueError(f"x 列不存在：{x}")
    missing = [c for c in y_cols if c not in df.columns]
    if missing:
        raise ValueError(f"y_cols 不存在：{missing}")
    fig, ax = plt.subplots(figsize=(7.2, 4.4))
    for col in y_cols:
        ax.plot(df[x], df[col], marker="o", linewidth=1.4, label=str(col))
    ax.set_xlabel(xlabel or x)
    ax.set_ylabel(ylabel or "数值")
    if title:
        ax.set_title(title)
    ax.grid(alpha=0.25, linestyle="--")
    ax.legend(frameon=False)
    fig.tight_layout()
    return _save_figure(fig, path)


def plot_grouped_bar(
    df: pd.DataFrame,
    category_col: str,
    value_cols: Sequence[str],
    path: str | os.PathLike,
    *,
    ylabel: str | None = None,
    title: str | None = None,
) -> str:
    """分组柱状图（得分/排名对比）；每行一组，每组并列多个指标。"""
    if category_col not in df.columns:
        raise ValueError(f"category_col 不存在：{category_col}")
    missing = [c for c in value_cols if c not in df.columns]
    if missing:
        raise ValueError(f"value_cols 不存在：{missing}")
    plot_df = df[[category_col, *value_cols]].copy()
    plot_df = plot_df.set_index(category_col)
    ax = plot_df.plot(kind="bar", figsize=(7.2, 4.4), width=0.78)
    ax.set_xlabel(category_col)
    ax.set_ylabel(ylabel or "数值")
    if title:
        ax.set_title(title)
    ax.grid(axis="y", alpha=0.25, linestyle="--")
    ax.legend(frameon=False)
    ax.tick_params(axis="x", rotation=0)
    fig = ax.get_figure()
    fig.tight_layout()
    return _save_figure(fig, path)


def plot_correlation_heatmap(
    df: pd.DataFrame,
    path: str | os.PathLike,
    *,
    method: str = "pearson",
    annot: bool = True,
) -> str:
    """相关性热力图（Pearson / Spearman），带数值标注。"""
    corr = correlation_matrix(df, method=method)
    fig, ax = plt.subplots(figsize=(6.8, 5.2))
    sns.heatmap(
        corr,
        annot=annot,
        fmt=".2f",
        cmap="vlag",
        center=0,
        square=True,
        linewidths=0.5,
        cbar_kws={"shrink": 0.8, "label": "相关系数"},
        ax=ax,
    )
    fig.tight_layout()
    return _save_figure(fig, path)


def plot_radar(
    df: pd.DataFrame,
    category_col: str,
    value_cols: Sequence[str],
    path: str | os.PathLike,
    *,
    normalize: bool = True,
) -> str:
    """多指标雷达图；按列 min–max 归一化到 0–1。"""
    if category_col not in df.columns:
        raise ValueError(f"category_col 不存在：{category_col}")
    missing = [c for c in value_cols if c not in df.columns]
    if missing:
        raise ValueError(f"value_cols 不存在：{missing}")
    if len(value_cols) < 3:
        raise ValueError("雷达图至少需要 3 个指标")

    data = df[[category_col, *value_cols]].copy().set_index(category_col)
    values = data.to_numpy(dtype=float)
    if normalize:
        col_min = values.min(axis=0)
        col_max = values.max(axis=0)
        span = np.where(np.isclose(col_max - col_min, 0.0), 1.0, col_max - col_min)
        values = (values - col_min) / span

    angles = np.linspace(0, 2 * np.pi, len(value_cols), endpoint=False)
    angles = np.concatenate([angles, angles[:1]])
    fig, ax = plt.subplots(figsize=(6.2, 6.2), subplot_kw={"polar": True})
    for row, name in zip(values, data.index):
        closed = np.concatenate([row, row[:1]])
        ax.plot(angles, closed, linewidth=1.5, label=str(name))
        ax.fill(angles, closed, alpha=0.08)
    ax.set_xticks(angles[:-1])
    ax.set_xticklabels([str(c) for c in value_cols])
    ax.set_ylim(0, 1.05 if normalize else None)
    ax.set_yticks(np.linspace(0, 1, 6) if normalize else ax.get_yticks())
    ax.grid(alpha=0.3)
    ax.legend(loc="upper right", bbox_to_anchor=(1.25, 1.15), frameon=False)
    fig.tight_layout()
    return _save_figure(fig, path)


def plot_sensitivity(
    x_values: Sequence[float],
    series: Mapping[str, Sequence[float]] | pd.DataFrame,
    path: str | os.PathLike,
    *,
    xlabel: str = "参数扰动",
    ylabel: str = "结果指标",
    title: str | None = None,
) -> str:
    """灵敏度分析折线图；每个 key/列是一条情景曲线。"""
    x_values = np.asarray(x_values, dtype=float).ravel()
    if series is None:
        raise ValueError("series 不能为空")
    if isinstance(series, pd.DataFrame):
        curves = {str(c): np.asarray(series[c], dtype=float).ravel() for c in series.columns}
    else:
        curves = {str(k): np.asarray(v, dtype=float).ravel() for k, v in series.items()}
    if not curves:
        raise ValueError("至少需要一条灵敏度曲线")
    if any(len(v) != len(x_values) for v in curves.values()):
        raise ValueError("每条曲线长度必须与 x_values 一致")

    fig, ax = plt.subplots(figsize=(7.2, 4.4))
    for label, y in curves.items():
        ax.plot(x_values, y, marker="o", linewidth=1.4, label=label)
    ax.set_xlabel(xlabel)
    ax.set_ylabel(ylabel)
    if title:
        ax.set_title(title)
    ax.grid(alpha=0.25, linestyle="--")
    ax.legend(frameon=False)
    fig.tight_layout()
    return _save_figure(fig, path)


def save_excel(results: Mapping[str, pd.DataFrame], path: str | os.PathLike) -> str:
    """把多个结果表写入一个多 Sheet Excel，便于论文/附录取数。"""
    path = os.fspath(path)
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        for sheet, frame in results.items():
            frame.to_excel(writer, sheet_name=str(sheet)[:31], index=True)
    return os.path.abspath(path)


# ── 7. 端到端演示（合成数据，仅验证函数可运行） ──────────────────────────────


# ── 8. 2026C 生态声学/行为统计专用函数 ─────────────────────────────────────


def data_quality_table(df: pd.DataFrame, id_col: str | None = None) -> pd.DataFrame:
    """数据质量表：记录数、列缺失率、重复主键数。

    输出列：metric / value / detail。适合直接写 ``数据质量.csv``。
    """
    if not isinstance(df, pd.DataFrame):
        raise TypeError("df 必须是 pandas.DataFrame")
    rows = [{"metric": "records", "value": int(len(df)), "detail": "总记录数"}]
    rows.append({"metric": "columns", "value": int(df.shape[1]), "detail": "总列数"})
    for col in df.columns:
        missing = float(df[col].isna().mean())
        rows.append({"metric": f"missing_rate[{col}]", "value": round(missing, 6), "detail": "缺失比例"})
    if id_col and id_col in df.columns:
        duplicated = int(df[id_col].duplicated().sum())
        rows.append({"metric": f"duplicate_id[{id_col}]", "value": duplicated, "detail": "重复主键数"})
    return pd.DataFrame(rows)


def kruskal_dunn_holm(df: pd.DataFrame, value_col: str, group_col: str) -> dict:
    """Kruskal–Wallis + Dunn 事后 + Holm 多重校正。

    返回 ``{"kruskal_p": float, "pairs": DataFrame}``；成对表列：
    group_a / group_b / z / p_raw / p_holm。
    """
    from scipy.stats import kruskal, norm, rankdata

    if value_col not in df.columns or group_col not in df.columns:
        raise ValueError("value_col/group_col 不在 DataFrame 中")
    clean = df[[value_col, group_col]].dropna()
    groups = [g[value_col].to_numpy(dtype=float) for _, g in clean.groupby(group_col, sort=True)]
    if len(groups) < 2:
        raise ValueError("至少需要 2 组")
    kruskal_result = kruskal(*groups)
    all_values = clean[value_col].to_numpy(dtype=float)
    ranks = rankdata(all_values)
    clean = clean.assign(_rank=ranks)
    n_total = len(clean)
    labels = list(clean.groupby(group_col, sort=True).groups)
    stats = {label: (clean.loc[clean[group_col] == label, "_rank"].mean(), len(clean[clean[group_col] == label])) for label in labels}
    records = []
    for i, a in enumerate(labels):
        for b in labels[i + 1:]:
            mean_a, n_a = stats[a]
            mean_b, n_b = stats[b]
            denominator = np.sqrt((n_total * (n_total + 1) / 12.0) * (1.0 / n_a + 1.0 / n_b))
            z = float((mean_a - mean_b) / denominator) if denominator else 0.0
            p_raw = float(2 * norm.sf(abs(z)))
            records.append({"group_a": a, "group_b": b, "z": z, "p_raw": p_raw})
    pairs = pd.DataFrame(records)
    if not pairs.empty:
        order = np.argsort(pairs["p_raw"].to_numpy())
        adjusted = np.empty(len(pairs), dtype=float)
        running = 0.0
        m = len(pairs)
        for rank, index in enumerate(order):
            value = min(1.0, (m - rank) * pairs["p_raw"].iloc[index])
            running = max(running, value)
            adjusted[index] = running
        pairs["p_holm"] = adjusted
    return {"kruskal_p": float(kruskal_result.pvalue), "pairs": pairs}


def effect_size_cliff(df: pd.DataFrame, value_col: str, group_col: str) -> pd.DataFrame:
    """Cliff's delta 成对效应量（非参数，适配三组小样本）。"""
    clean = df[[value_col, group_col]].dropna()
    labels = sorted(clean[group_col].unique())
    records = []
    for i, a in enumerate(labels):
        for b in labels[i + 1:]:
            left = clean.loc[clean[group_col] == a, value_col].to_numpy(dtype=float)
            right = clean.loc[clean[group_col] == b, value_col].to_numpy(dtype=float)
            greater = sum((x > y) for x in left for y in right)
            less = sum((x < y) for x in left for y in right)
            delta = (greater - less) / (len(left) * len(right)) if len(left) and len(right) else 0.0
            records.append({"group_a": a, "group_b": b, "cliffs_delta": float(delta)})
    return pd.DataFrame(records)


def grouped_cv_indices(groups: Sequence, n_splits: int = 5) -> list[tuple[np.ndarray, np.ndarray]]:
    """按个体/结构分组做 GroupKFold，返回 [(train_idx, test_idx), ...]。"""
    from sklearn.model_selection import GroupKFold

    group_array = np.asarray(groups)
    if group_array.ndim != 1:
        raise ValueError("groups 必须是一维数组")
    splitter = GroupKFold(n_splits=n_splits)
    return list(splitter.split(np.zeros(len(group_array)), groups=group_array))


def classification_metrics_table(
    y_true: Sequence, y_pred: Sequence, labels: Sequence[str] | None = None
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """分类指标表 + 混淆矩阵；每类 recall 与 macro/balanced 指标齐全。"""
    from sklearn.metrics import accuracy_score, balanced_accuracy_score, confusion_matrix, f1_score, precision_score, recall_score

    true = np.asarray(y_true)
    pred = np.asarray(y_pred)
    label_list = list(labels) if labels is not None else sorted(set(true) | set(pred))
    per_class = []
    for label in label_list:
        per_class.append(
            {
                "label": label,
                "precision": float(precision_score(true == label, pred == label, zero_division=0)),
                "recall": float(recall_score(true == label, pred == label, zero_division=0)),
                "f1": float(f1_score(true == label, pred == label, zero_division=0)),
            }
        )
    summary = pd.DataFrame(
        [
            {"metric": "accuracy", "value": float(accuracy_score(true, pred))},
            {"metric": "balanced_accuracy", "value": float(balanced_accuracy_score(true, pred))},
            {"metric": "macro_f1", "value": float(f1_score(true, pred, average="macro", zero_division=0))},
            {"metric": "weighted_f1", "value": float(f1_score(true, pred, average="weighted", zero_division=0))},
        ]
    )
    matrix = pd.DataFrame(confusion_matrix(true, pred, labels=label_list), index=label_list, columns=label_list)
    return summary, pd.concat([matrix.reset_index(names="true_label").melt(id_vars="true_label", var_name="predicted_label", value_name="count"), pd.DataFrame(per_class)], ignore_index=True)


def bootstrap_ci(
    values: Sequence[float],
    statistic=None,
    n_boot: int = 1000,
    confidence: float = 0.95,
    seed: int = 42,
) -> dict:
    """Bootstrap 置信区间；返回 estimate / ci_low / ci_high / n_boot。"""
    rng = np.random.default_rng(seed)
    data = np.asarray(values, dtype=float)
    if data.size == 0:
        raise ValueError("values 为空")
    stat = statistic or np.mean
    estimate = float(stat(data))
    samples = [float(stat(rng.choice(data, size=data.size, replace=True))) for _ in range(n_boot)]
    alpha = (1 - confidence) / 2
    return {
        "estimate": estimate,
        "ci_low": float(np.quantile(samples, alpha)),
        "ci_high": float(np.quantile(samples, 1 - alpha)),
        "n_boot": n_boot,
        "confidence": confidence,
    }


def mcnemar_test(b: int, c: int) -> dict:
    """McNemar 配对检验：b/c 为两种条件不一致的 trial 数。"""
    from scipy.stats import binomtest, chi2

    if b < 0 or c < 0:
        raise ValueError("b/c 必须非负")
    n = b + c
    if n == 0:
        return {"p_value": 1.0, "statistic": 0.0, "method": "none", "odds_ratio": None}
    if n < 25:
        result = binomtest(min(b, c), n=n, p=0.5, alternative="two-sided")
        return {"p_value": float(result.pvalue), "statistic": None, "method": "exact", "odds_ratio": (b / c) if c else float("inf")}
    statistic = (abs(b - c) - 1) ** 2 / n
    p_value = float(chi2.sf(statistic, df=1))
    return {"p_value": p_value, "statistic": float(statistic), "method": "chi2-corrected", "odds_ratio": (b / c) if c else float("inf")}


def fit_decay_curve(distance: Sequence[float], fidelity: Sequence[float]) -> dict:
    """指数衰减 F(d)=a*exp(-b*d)+c 拟合；返回参数、残差与 AICc。"""
    from scipy.optimize import curve_fit

    x = np.asarray(distance, dtype=float)
    y = np.asarray(fidelity, dtype=float)
    if x.size < 3 or x.size != y.size:
        raise ValueError("distance/fidelity 至少 3 组且长度一致")

    def model(d, a, b, c):
        return a * np.exp(-b * d) + c

    params, covariance = curve_fit(model, x, y, p0=[max(float(y.max() - y.min()), 1e-6), 0.01, float(y.min())], maxfev=20000)
    fitted = model(x, *params)
    residuals = y - fitted
    rss = float(np.sum(residuals ** 2))
    n = x.size
    k = 3
    aic = n * np.log(rss / n + 1e-12) + 2 * k if rss > 0 else -np.inf
    aicc = aic + (2 * k * (k + 1)) / (n - k - 1) if n > k + 1 else float("inf")
    return {
        "params": {"a": float(params[0]), "b": float(params[1]), "c": float(params[2])},
        "residuals": residuals.tolist(),
        "rss": rss,
        "aicc": float(aicc),
        "covariance": covariance.tolist(),
    }


def effectiveness_index(p_response: Sequence[float], p_attend: Sequence[float], density: Sequence[float], radius: Sequence[float]) -> float:
    """通讯有效性指数 E=∫ p_r p_a ρ dA 的离散求和版本。"""
    arrays = [np.asarray(value, dtype=float) for value in (p_response, p_attend, density, radius)]
    if len({arr.size for arr in arrays}) != 1:
        raise ValueError("四组输入长度必须一致")
    return float(np.sum(arrays[0] * arrays[1] * arrays[2] * arrays[3]))


def sample_size_proportion(p: float, margin: float = 0.05, confidence: float = 0.95) -> int:
    """比例估计样本量（正态近似，含有限总体校正前的上限）。"""
    from scipy.stats import norm

    if not 0 < p < 1 or margin <= 0:
        raise ValueError("p 必须在 (0,1)，margin 必须为正")
    z = norm.ppf(1 - (1 - confidence) / 2)
    return int(np.ceil(z ** 2 * p * (1 - p) / margin ** 2))


def multinomial_logit(
    data: pd.DataFrame,
    response_col: str,
    predictor_cols: Sequence[str],
    *,
    add_constant: bool = True,
    maxiter: int = 200,
) -> dict:
    """多项 logit（MNLogit）一键拟合。

    参数
    ----
    data : DataFrame，含响应列与预测列。
    response_col : 响应列名，可为字符串/整数标签；至少 2 类。
    predictor_cols : 预测列名列表（数值列；类别列请先自行 one-hot）。
    add_constant : 是否自动加截距（默认 True）。
    maxiter : 优化迭代上限。

    返回
    ----
    dict: labels / params / pvalues / aic / llf / predicted / summary / result。
    预测表列名为原始响应标签，行索引与 data 对齐。
    """
    from statsmodels.discrete.discrete_model import MNLogit

    if not isinstance(data, pd.DataFrame):
        raise TypeError("data 必须是 pandas.DataFrame")
    if response_col not in data.columns:
        raise ValueError(f"响应列不存在: {response_col}")
    missing = [col for col in predictor_cols if col not in data.columns]
    if missing:
        raise ValueError("预测列不存在: " + ", ".join(missing))
    clean = data[[response_col, *predictor_cols]].dropna().copy()
    if clean.empty:
        raise ValueError("去掉缺失后没有样本")
    y, labels = pd.factorize(clean[response_col], sort=True)
    if len(labels) < 2:
        raise ValueError("响应至少需要 2 类")
    X = clean[list(predictor_cols)].astype(float)
    if add_constant and "const" not in X.columns:
        import statsmodels.api as sm

        X = sm.add_constant(X, has_constant="add")
    if not np.all(np.isfinite(X.to_numpy(dtype=float))):
        raise ValueError("预测列含 NaN/Inf，请先清洗")
    model = MNLogit(y, X.to_numpy(dtype=float))
    result = model.fit(disp=False, maxiter=maxiter, method="newton")
    param_names = list(model.exog_names or X.columns)
    params = result.params
    if np.ndim(params) == 2:
        params_frame = pd.DataFrame(params, index=param_names, columns=list(labels)[1:])
        pvalues_frame = pd.DataFrame(result.pvalues, index=param_names, columns=list(labels)[1:])
    else:
        params_frame = pd.DataFrame({"estimate": np.asarray(params)}, index=param_names)
        pvalues_frame = pd.DataFrame({"p_value": np.asarray(result.pvalues)}, index=param_names)
    predicted = result.predict(X.to_numpy(dtype=float))
    predicted_frame = pd.DataFrame(predicted, index=clean.index, columns=list(labels))
    return {
        "model": "multinomial_logit",
        "labels": [str(label) for label in labels],
        "params": params_frame,
        "pvalues": pvalues_frame,
        "aic": float(result.aic),
        "llf": float(result.llf),
        "predicted": predicted_frame,
        "summary": result.summary().as_text(),
        "result": result,
    }


def dirichlet_multinomial(
    counts: pd.DataFrame | Sequence[Sequence[float]],
    *,
    maxiter: int = 500,
    tol: float = 1e-8,
) -> dict:
    """Dirichlet-多项拟合（无协变量的浓度参数 alpha）。

    适用：多行为计数（抬头/鸣叫/靠近）存在个体过度分散，普通多项 logit
    会低估方差。输入 counts 的每一行是一个 trial/个体的 K 类计数。

    返回 alpha（K 维）、alpha0、overdispersion=1/(1+alpha0)、loglik、aic、
    predicted_probabilities 与 observed_proportions。需要协变量时先用
    ``multinomial_logit`` 拟合比例，再用本函数估计残余过度分散。
    """
    from scipy.optimize import minimize
    from scipy.special import gammaln

    frame = counts if isinstance(counts, pd.DataFrame) else pd.DataFrame(counts)
    array = frame.to_numpy(dtype=float)
    if array.ndim != 2 or array.shape[0] < 2 or array.shape[1] < 2:
        raise ValueError("counts 必须是至少 2 行 × 2 类的二维计数表")
    if not np.all(np.isfinite(array)) or np.any(array < 0):
        raise ValueError("counts 必须是非负有限数")
    totals = array.sum(axis=1)
    if np.any(totals <= 0):
        raise ValueError("每行计数之和必须大于 0")
    proportions = array / totals[:, None]
    mean_prop = proportions.mean(axis=0)
    alpha0_start = max(1.0, float(totals.mean()) * 0.5)
    alpha_start = np.maximum(mean_prop * alpha0_start, 1e-6)

    def negative_loglik(theta: np.ndarray) -> float:
        alpha = np.exp(np.clip(theta, -12.0, 12.0))
        alpha_total = float(alpha.sum())
        value = float(gammaln(alpha_total) - gammaln(alpha_total + totals).sum())
        value += float((gammaln(alpha[None, :] + array) - gammaln(alpha)[None, :]).sum())
        return -value

    result = minimize(
        negative_loglik,
        np.log(alpha_start),
        method="L-BFGS-B",
        options={"maxiter": maxiter, "ftol": tol},
    )
    if not result.success and not np.isfinite(result.fun):
        raise RuntimeError(f"Dirichlet-多项拟合失败: {result.message}")
    alpha = np.exp(np.clip(result.x, -12.0, 12.0))
    alpha_total = float(alpha.sum())
    loglik = float(-result.fun)
    k = alpha.size
    aic = float(-2.0 * loglik + 2.0 * k)
    predicted = np.tile(alpha / alpha_total, (array.shape[0], 1))
    return {
        "model": "dirichlet_multinomial",
        "alpha": alpha.tolist(),
        "alpha0": alpha_total,
        "overdispersion": float(1.0 / (1.0 + alpha_total)),
        "loglik": loglik,
        "aic": aic,
        "predicted_probabilities": pd.DataFrame(predicted, index=frame.index),
        "observed_proportions": pd.DataFrame(proportions, index=frame.index),
        "converged": bool(result.success),
        "message": str(result.message),
    }


def glmm_binomial(
    data: pd.DataFrame,
    response_col: str,
    fixed_effects: Sequence[str],
    random_effects: Sequence[str],
    *,
    maxiter: int = 200,
) -> dict:
    """二项 GLMM（随机截距）一键拟合。

    采用 statsmodels ``BinomialBayesMixedGLM`` 的变分 Bayes 近似：
    ``response ~ fixed``，每个 random 列一个 ``0 + C(group)`` 随机截距。
    响应必须是 0/1；固定效应为数值列，类别列请先 one-hot。
    """
    from statsmodels.genmod.bayes_mixed_glm import BinomialBayesMixedGLM

    if not isinstance(data, pd.DataFrame):
        raise TypeError("data 必须是 pandas.DataFrame")
    if response_col not in data.columns:
        raise ValueError(f"响应列不存在: {response_col}")
    fixed = list(fixed_effects)
    random = list(random_effects)
    missing = [col for col in [*fixed, *random] if col not in data.columns]
    if missing:
        raise ValueError("效应列不存在: " + ", ".join(missing))
    if not fixed and not random:
        raise ValueError("至少需要一个固定或随机效应")
    clean = data[[response_col, *fixed, *random]].dropna().copy()
    response = pd.to_numeric(clean[response_col], errors="coerce")
    if response.isna().any() or not set(response.unique()).issubset({0, 1, 0.0, 1.0}):
        raise ValueError("response_col 必须是 0/1")
    clean[response_col] = response.astype(int)
    fixed_formula = " + ".join(fixed) if fixed else "1"
    formula = f"{response_col} ~ {fixed_formula}"
    vc_formula = {group: f"0 + C({group})" for group in random}
    model = BinomialBayesMixedGLM.from_formula(formula, vc_formula, clean)
    result = model.fit_vb(fit_method="BFGS", minim_opts={"maxiter": maxiter})
    names = list(getattr(model, "exog_names", []) or [])
    vc_names = list(getattr(model, "vc_names", []) or [])
    expected = len(result.params)
    if len(names) + len(vc_names) + 1 == expected:
        names = names + vc_names + [f"sd({random[-1]})" if random else "sd"]
    elif len(names) < expected:
        names = names + [f"param{i}" for i in range(len(names), expected)]
    # BinomialBayesMixedGLM 的 cov_params 返回每个参数的后验方差（Series），
    # 不是协方差矩阵；开方后作为 posterior_sd，避免把一维方差当二维矩阵。
    variance = np.asarray(result.cov_params(), dtype=float).reshape(-1)
    standard_errors = np.sqrt(np.clip(variance, 0.0, None))
    params = pd.DataFrame(
        {
            "estimate": np.asarray(result.params, dtype=float),
            "posterior_sd": standard_errors[: expected],
        },
        index=names[:expected],
    )
    return {
        "model": "glmm_binomial",
        "params": params,
        "summary": result.summary().as_text(),
        "loglik": getattr(result, "llf", None),
        "converged": True,
        "result": result,
    }


def _aft_concordance(time_values: np.ndarray, event_values: np.ndarray, risk: np.ndarray) -> float:
    """简化 concordance：事件 i 早于 j 时 risk_i > risk_j 记一致。"""
    concordant = 0
    comparable = 0
    n = len(time_values)
    for i in range(n):
        if not event_values[i]:
            continue
        for j in range(n):
            if i == j or time_values[i] >= time_values[j]:
                continue
            comparable += 1
            if risk[i] > risk[j]:
                concordant += 1
            elif risk[i] == risk[j]:
                concordant += 0.5
    return float(concordant / comparable) if comparable else float("nan")


def aft_survival(
    data: pd.DataFrame,
    duration_col: str,
    event_col: str,
    covariates: Sequence[str] | None = None,
    *,
    distribution: str = "weibull",
    maxiter: int = 500,
) -> dict:
    """Weibull AFT 生存模型（内置 scipy MLE，不依赖 lifelines）。

    ``log T = mu + X beta + sigma W``，W 为极值分布；event=0 为右删失。
    返回 params（含 time_ratio=exp(beta)、hazard_ratio=exp(-beta/sigma)）、
    sigma/shape/scale、loglik、aic、concordance_index 与 converged。
    """
    from scipy.optimize import minimize
    from scipy.special import gammaln

    if distribution.lower() not in {"weibull", "weibull_aft"}:
        raise ValueError("当前内置 AFT 只支持 distribution='weibull'")
    if not isinstance(data, pd.DataFrame):
        raise TypeError("data 必须是 pandas.DataFrame")
    if duration_col not in data.columns or event_col not in data.columns:
        raise ValueError("duration_col/event_col 不在 data 中")
    covariate_cols = list(covariates) if covariates is not None else [
        col for col in data.columns if col not in {duration_col, event_col} and pd.api.types.is_numeric_dtype(data[col])
    ]
    missing = [col for col in covariate_cols if col not in data.columns]
    if missing:
        raise ValueError("协变量不存在: " + ", ".join(missing))
    clean = data[[duration_col, event_col, *covariate_cols]].dropna().copy()
    duration = pd.to_numeric(clean[duration_col], errors="coerce").to_numpy(dtype=float)
    event = pd.to_numeric(clean[event_col], errors="coerce").to_numpy(dtype=float)
    if np.any(~np.isfinite(duration)) or np.any(duration <= 0):
        raise ValueError("duration 必须为正有限数")
    if not set(np.unique(event)).issubset({0.0, 1.0}):
        raise ValueError("event 必须是 0/1（0=删失，1=事件）")
    X = clean[covariate_cols].astype(float).to_numpy() if covariate_cols else np.empty((len(clean), 0))
    X = np.column_stack([np.ones(len(clean)), X])
    y = np.log(duration)

    def unpack(theta: np.ndarray) -> tuple[np.ndarray, float]:
        return theta[:-1], float(np.exp(np.clip(theta[-1], -6.0, 3.0)))

    def negative_loglik(theta: np.ndarray) -> float:
        beta, sigma = unpack(theta)
        eta = np.clip(X @ beta, -30.0, 30.0)
        log_scale = eta
        shape = 1.0 / sigma
        log_t = y
        z = np.exp(np.clip(shape * (log_t - log_scale), -50.0, 50.0))
        loglik = np.where(
            event > 0,
            np.log(shape) - log_scale + (shape - 1.0) * (log_t - log_scale) - z,
            -z,
        )
        return float(-np.sum(loglik))

    start = np.zeros(X.shape[1] + 1)
    start[-1] = np.log(1.0)
    result = minimize(
        negative_loglik,
        start,
        method="L-BFGS-B",
        options={"maxiter": maxiter},
    )
    if not np.isfinite(result.fun):
        raise RuntimeError(f"AFT 拟合失败: {result.message}")
    beta, sigma = unpack(result.x)
    eta = np.clip(X @ beta, -30.0, 30.0)
    scale = np.exp(eta)
    shape = 1.0 / sigma
    loglik = float(-result.fun)
    k = X.shape[1] + 1
    aic = float(-2.0 * loglik + 2.0 * k)
    term_names = ["Intercept", *covariate_cols]
    params = pd.DataFrame(
        {
            "estimate": beta,
            "time_ratio": np.exp(beta),
            "hazard_ratio": np.exp(-beta / sigma),
        },
        index=term_names,
    )
    # 数值 Hessian 的逆对角线给近似标准误；失败时置 NaN，不伪造精度。
    try:
        from scipy.optimize._numdiff import approx_derivative

        hessian = approx_derivative(lambda theta: approx_derivative(negative_loglik, theta), result.x)
        covariance = np.linalg.pinv(hessian)
        params["std_error"] = np.sqrt(np.clip(np.diag(covariance)[: len(beta)], 0.0, None))
    except Exception:
        params["std_error"] = np.nan
    risk = -eta
    return {
        "model": "weibull_aft",
        "params": params,
        "sigma": float(sigma),
        "shape": float(shape),
        "scale": scale.tolist(),
        "loglik": loglik,
        "aic": aic,
        "concordance_index": _aft_concordance(duration, event, risk),
        "converged": bool(result.success),
        "message": str(result.message),
    }


def demo(output_dir: str = "toolkit_demo_output") -> dict:
    """用合成数据跑通全部模块，返回各结果的形状/摘要（非赛题结果）。"""
    os.makedirs(output_dir, exist_ok=True)
    rng = np.random.default_rng(42)

    # 评价：8 个样本 × 4 个指标（其中“成本”为负向）
    df_eval = pd.DataFrame(
        rng.normal(50, 12, size=(8, 4)),
        columns=["质量", "效率", "稳定性", "成本"],
        index=[f"S{i:02d}" for i in range(1, 9)],
    )
    scaled, cols = data_preprocess(df_eval, neg_cols=["成本"])
    w, e = entropy_weight(scaled)
    rank = topsis(df_eval, neg_cols=["成本"])
    rank.to_csv(os.path.join(output_dir, "topsis_ranking.csv"), index=False, encoding="utf-8-sig")

    # 预测：GM(1,1) + ARIMA
    x0 = np.array([12.0, 14.2, 16.1, 18.5, 20.4, 23.0])
    gm = gm11(x0, predict_step=3)
    arima_series = np.array([12.0, 13.1, 14.2, 15.0, 16.1, 17.2, 18.5, 19.6, 20.4, 21.7, 23.0])
    arima_df = arima_forecast(pd.Series(arima_series), order=(1, 1, 0), steps=3)
    arima_df.to_csv(os.path.join(output_dir, "arima_forecast.csv"), encoding="utf-8-sig")

    # 回归：3 个自变量
    n = 30
    X = rng.normal(size=(n, 3))
    y = 2.0 + 1.5 * X[:, 0] - 0.8 * X[:, 1] + 0.3 * X[:, 2] + rng.normal(0, 0.4, n)
    df_reg = pd.DataFrame(X, columns=["x1", "x2", "x3"])
    df_reg["y"] = y
    ols = ols_regression(df_reg, "y", ["x1", "x2", "x3"])

    # 优化：max 3x1 + 2x2, x1+x2<=4, x1<=2, x2<=3
    sol, obj = linear_program(
        c=[3, 2],
        A_ub=[[1, 1], [1, 0], [0, 1]],
        b_ub=[4, 2, 3],
    )

    # 统计：相关、t 检验、α、KMO/Bartlett
    corr = correlation_matrix(df_reg, method="pearson")
    ttest = ttest_independent(df_reg["x1"], df_reg["x2"])
    latent = rng.normal(size=(20, 1))
    survey = pd.DataFrame(
        latent + rng.normal(0, 0.35, size=(20, 5)),
        columns=[f"q{i}" for i in range(1, 6)],
    )
    alpha = cronbach_alpha(survey)
    kmo = kmo_bartlett(survey)

    # 图：五类图各一张
    df_plot = pd.DataFrame(
        {
            "年份": [2020, 2021, 2022, 2023, 2024],
            "实际值": [10, 12, 15, 18, 21],
            "预测值": [10.2, 12.1, 14.8, 18.3, 20.7],
        }
    )
    plot_multi_series(df_plot, "年份", ["实际值", "预测值"], os.path.join(output_dir, "01_multi_line.png"))
    plot_grouped_bar(
        pd.DataFrame({"方案": ["A", "B", "C"], "得分": [80, 88, 93], "成本": [70, 75, 82]}),
        "方案",
        ["得分", "成本"],
        os.path.join(output_dir, "02_grouped_bar.png"),
    )
    plot_correlation_heatmap(df_reg, os.path.join(output_dir, "03_corr_heatmap.png"))
    plot_radar(
        pd.DataFrame({"方案": ["A", "B", "C"], "质量": [80, 88, 93], "效率": [70, 78, 85], "稳定性": [90, 84, 88]}),
        "方案",
        ["质量", "效率", "稳定性"],
        os.path.join(output_dir, "04_radar.png"),
    )
    plot_sensitivity(
        [0.8, 0.9, 1.0, 1.1, 1.2],
        {"情景1": [0.72, 0.81, 0.90, 0.98, 1.07], "情景2": [0.68, 0.77, 0.86, 0.95, 1.04]},
        os.path.join(output_dir, "05_sensitivity.png"),
    )

    save_excel(
        {"TOPSIS": rank, "ARIMA": arima_df, "相关矩阵": corr},
        os.path.join(output_dir, "results.xlsx"),
    )

    summary = {
        "columns": cols,
        "weights": np.round(w, 4).tolist(),
        "entropy": np.round(e, 4).tolist(),
        "gm11_length": int(len(gm)),
        "arima_steps": int(len(arima_df)),
        "ols_r2": round(ols["rsquared"], 4),
        "lp_solution": sol,
        "lp_objective": obj,
        "ttest_p": round(ttest["p_value"], 4),
        "cronbach_alpha": round(alpha, 4),
        "kmo": round(kmo["kmo"], 4),
        "bartlett_p": round(kmo["bartlett_p_value"], 4),
        "output_dir": os.path.abspath(output_dir),
    }
    print("demo summary:", summary)
    return summary


if __name__ == "__main__":
    demo()
