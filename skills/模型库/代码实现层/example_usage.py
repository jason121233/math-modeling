# -*- coding: utf-8 -*-
"""standard_toolkit.py 的最小完整调用示例。

运行方式（把路径换成你的赛题数据）::

    python example_usage.py --csv 数据/清洗后数据.csv --out 求解/结果

约定：
- CSV 第一列若是样本 ID，用 --index-col 指定；否则使用默认行号。
- --neg-cols 用逗号分隔负向指标列名，例如 ``成本,响应时间``；--eval-cols 指定参与评价的指标，默认排除 y/time/gm。
- --y-col 是回归/预测的目标列；其余数值列默认作为自变量。
- 所有结果写入 --out 目录，并在终端打印摘要。
"""

from __future__ import annotations

import argparse
import json
import os

import numpy as np
import pandas as pd

from standard_toolkit import (
    arima_forecast,
    correlation_matrix,
    data_preprocess,
    descriptive_statistics,
    entropy_weight,
    gm11,
    kmo_bartlett,
    ols_regression,
    plot_correlation_heatmap,
    plot_grouped_bar,
    plot_multi_series,
    plot_radar,
    plot_sensitivity,
    save_excel,
    topsis,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="亚太赛 C 题标准工具包调用示例")
    parser.add_argument("--csv", required=True, help="输入 CSV 路径")
    parser.add_argument("--out", default="求解/结果", help="输出目录")
    parser.add_argument("--index-col", default=None, help="样本 ID 列名（可选）")
    parser.add_argument("--neg-cols", default="", help="负向指标列名，逗号分隔")
    parser.add_argument("--eval-cols", default="", help="评价指标列名，逗号分隔；默认排除 y/time/gm 列")
    parser.add_argument("--y-col", default=None, help="回归目标列名（可选）")
    parser.add_argument("--time-col", default=None, help="时间列名（ARIMA 用，可选）")
    parser.add_argument("--gm-col", default=None, help="GM(1,1) 历史序列列名（可选）")
    parser.add_argument("--arima-order", default="1,1,1", help="ARIMA(p,d,q)，默认 1,1,1")
    parser.add_argument("--steps", type=int, default=5, help="预测步数")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    os.makedirs(args.out, exist_ok=True)

    df = pd.read_csv(args.csv)
    if args.index_col:
        if args.index_col not in df.columns:
            raise SystemExit(f"index-col 不存在：{args.index_col}")
        df = df.set_index(args.index_col)

    neg_cols = [c.strip() for c in args.neg_cols.split(",") if c.strip()]
    numeric = df.select_dtypes(include=np.number)
    if numeric.empty:
        raise SystemExit("CSV 中没有数值列")

    if args.eval_cols:
        eval_cols = [c.strip() for c in args.eval_cols.split(",") if c.strip()]
        missing = [c for c in eval_cols if c not in df.columns]
        if missing:
            raise SystemExit(f"eval-cols 不存在：{missing}")
        eval_df = df[eval_cols]
    else:
        excluded = {c for c in (args.y_col, args.time_col, args.gm_col) if c}
        eval_df = df.drop(columns=[c for c in excluded if c in df.columns])

    summary: dict[str, object] = {}

    # 1) 预处理 + 熵权 + TOPSIS
    scaled, cols = data_preprocess(eval_df, neg_cols=neg_cols)
    w, e = entropy_weight(scaled)
    ranking = topsis(eval_df, neg_cols=neg_cols)
    ranking.to_csv(os.path.join(args.out, "topsis_ranking.csv"), index=False, encoding="utf-8-sig")
    weights = pd.DataFrame({"指标": cols, "权重": w, "信息熵": e})
    weights.to_csv(os.path.join(args.out, "entropy_weights.csv"), index=False, encoding="utf-8-sig")
    summary["indicators"] = cols
    summary["weights"] = np.round(w, 4).tolist()

    # 2) 描述统计、相关、信度/效度
    desc = descriptive_statistics(df)
    corr = correlation_matrix(df, method="pearson")
    desc.to_csv(os.path.join(args.out, "descriptive.csv"), encoding="utf-8-sig")
    corr.to_csv(os.path.join(args.out, "correlation_pearson.csv"), encoding="utf-8-sig")

    survey_cols = [c for c in numeric.columns if c != args.y_col]
    if len(survey_cols) >= 2 and len(df) > len(survey_cols):
        try:
            kmo = kmo_bartlett(df[survey_cols])
            summary["kmo"] = kmo
        except ValueError as exc:
            summary["kmo_error"] = str(exc)

    # 3) 回归（可选）
    if args.y_col:
        if args.y_col not in df.columns:
            raise SystemExit(f"y-col 不存在：{args.y_col}")
        fit = ols_regression(df, args.y_col, cov_type="HC3")
        with open(os.path.join(args.out, "ols_summary.txt"), "w", encoding="utf-8") as handle:
            handle.write(fit["summary"])
        fit["params"].to_csv(os.path.join(args.out, "ols_params.csv"), encoding="utf-8-sig")
        summary["ols_r2"] = round(fit["rsquared"], 4)
        summary["ols_r2_adj"] = round(fit["rsquared_adj"], 4)

    # 4) GM(1,1) / ARIMA（可选）
    if args.gm_col:
        if args.gm_col not in df.columns:
            raise SystemExit(f"gm-col 不存在：{args.gm_col}")
        x0 = pd.to_numeric(df[args.gm_col], errors="coerce").dropna().to_numpy()
        gm_full = gm11(x0, predict_step=args.steps)
        pd.DataFrame({"拟合与预测": gm_full}).to_csv(
            os.path.join(args.out, "gm11_full.csv"), index=False, encoding="utf-8-sig"
        )
        summary["gm11_length"] = int(len(gm_full))

    if args.time_col:
        if args.time_col not in df.columns:
            raise SystemExit(f"time-col 不存在：{args.time_col}")
        order = tuple(int(x) for x in args.arima_order.split(","))
        if len(order) != 3:
            raise SystemExit("arima-order 必须是 p,d,q 三个整数")
        series = pd.Series(
            pd.to_numeric(df[args.gm_col or args.y_col], errors="coerce").to_numpy(),
            index=pd.to_datetime(df[args.time_col], errors="coerce"),
        ).dropna()
        fc = arima_forecast(series, order=order, steps=args.steps)
        fc.to_csv(os.path.join(args.out, "arima_forecast.csv"), encoding="utf-8-sig")
        summary["arima_steps"] = int(len(fc))

    # 5) 固定五类图（用现有结果，不编造数据）
    if args.time_col and args.gm_col:
        plot_df = df[[args.time_col, args.gm_col]].dropna().copy()
        plot_multi_series(plot_df, args.time_col, [args.gm_col], os.path.join(args.out, "figures", "01_多系列折线.png"))
    plot_grouped_bar(
        ranking.head(20),
        "样本",
        ["综合得分"],
        os.path.join(args.out, "figures", "02_得分排名.png"),
    )
    plot_correlation_heatmap(df, os.path.join(args.out, "figures", "03_相关性热力图.png"), method="pearson")
    if len(cols) >= 3:
        plot_radar(
            pd.DataFrame({"样本": ranking["样本"], **{c: df.loc[ranking["样本"], c].to_numpy() for c in cols[:4] if c in df.columns}}),
            "样本",
            [c for c in cols[:4] if c in df.columns],
            os.path.join(args.out, "figures", "04_雷达图.png"),
        )
    # 真实的权重扰动灵敏度：对熵权整体乘以扰动因子，重算 TOPSIS 贴近度。
    def _score_with_factor(factor: float) -> np.ndarray:
        weighted = scaled * (w * factor)
        best, worst = weighted.max(axis=0), weighted.min(axis=0)
        d_best = np.sqrt(((weighted - best) ** 2).sum(axis=1))
        d_worst = np.sqrt(((weighted - worst) ** 2).sum(axis=1))
        denom = d_best + d_worst
        return np.divide(d_worst, denom, out=np.full_like(d_worst, 0.5), where=~np.isclose(denom, 0))

    factors = [0.90, 0.95, 1.00, 1.05, 1.10]
    scores = {f"权重×{f:.2f}": _score_with_factor(f) for f in factors}
    plot_sensitivity(
        factors,
        {"平均综合得分": [float(np.mean(v)) for v in scores.values()]},
        os.path.join(args.out, "figures", "05_权重灵敏度.png"),
        xlabel="权重扰动因子",
        ylabel="平均 TOPSIS 得分",
    )

    save_excel(
        {"TOPSIS": ranking, "描述统计": desc, "相关系数": corr, "权重": weights},
        os.path.join(args.out, "results.xlsx"),
    )
    with open(os.path.join(args.out, "summary.json"), "w", encoding="utf-8") as handle:
        json.dump(summary, handle, ensure_ascii=False, indent=2)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
