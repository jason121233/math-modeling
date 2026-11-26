"""生成 minimal-ok 2026C 夹具的全部结果表、冻结数字和两张 300 DPI 图。"""
from pathlib import Path
import csv
import json

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

SEED = 42
np.random.seed(SEED)
QUESTION_DIR = Path(__file__).resolve().parent
RESULTS_DIR = QUESTION_DIR / "结果"
FIGURES_DIR = QUESTION_DIR / "图片"
RESULTS_DIR.mkdir(exist_ok=True)
FIGURES_DIR.mkdir(exist_ok=True)


def write_csv(name, header, rows):
    with (RESULTS_DIR / name).open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)


write_csv("分类性能.csv", ["model", "accuracy", "balanced_accuracy", "macro_f1"], [["RF", 0.91, 0.89, 0.90]])
write_csv(
    "混淆矩阵.csv",
    ["true_label", "predicted_label", "count"],
    [["flat", "flat", 30], ["flat", "mod", 2], ["mod", "mod", 20], ["tv", "tv", 25]],
)
write_csv(
    "特征重要性.csv",
    ["feature", "importance"],
    [["f0", 0.31], ["duration", 0.22], ["centroid", 0.15]],
)
write_csv(
    "保真度.csv",
    ["distance", "fidelity", "call_type"],
    [[10, 0.92, "flat"], [50, 0.71, "flat"], [100, 0.55, "mod"]],
)
write_csv(
    "识别阈值.csv",
    ["tier", "threshold", "fidelity"],
    [["possible", 0.50, 0.50], ["identify", 0.70, 0.70], ["reliable", 0.85, 0.85]],
)
write_csv(
    "三类对比.csv",
    ["call_type", "distance", "fidelity"],
    [["flat", 100, 0.55], ["mod", 100, 0.48], ["tv", 100, 0.61]],
)
write_csv("配对检验.csv", ["test", "p_value", "b", "c"], [["McNemar", 0.012, 4, 17]])
write_csv(
    "响应模型.csv",
    ["trial_id", "response", "odds_ratio", "p_value"],
    [["t01", "head_up", 1.8, 0.03], ["t02", "call", 1.2, 0.21]],
)
write_csv(
    "通讯有效性.csv",
    ["scenario", "effectiveness_index", "communication_radius", "expected_responders"],
    [
        ["base", 0.63, 85, 12],
        ["threshold_0.6", 0.55, 70, 9],
        ["threshold_0.7", 0.48, 62, 7],
        ["noise_down", 0.71, 110, 16],
        ["noise_up", 0.52, 68, 8],
    ],
)
write_csv(
    "数据质量.csv",
    ["metric", "value", "detail"],
    [["records", 120, "总记录数"], ["classes", 3, "类别数"], ["missing_rate", 0.02, "缺失比例"], ["duplicate_id", 0, "重复主键数"]],
)
write_csv(
    "特征统计.csv",
    ["call_type", "feature", "mean", "sd", "median"],
    [["flat", "mfcc_mean", 0.31, 0.05, 0.30], ["mod", "mfcc_mean", 0.27, 0.04, 0.26], ["tv", "mfcc_mean", 0.35, 0.06, 0.34]],
)
write_csv(
    "统计检验.csv",
    ["test", "feature", "group_a", "group_b", "statistic", "p_value", "p_holm", "effect_size", "n"],
    [
        ["Kruskal-Wallis", "mfcc_mean", "flat", "mod", 11.2, 0.003, 0.003, 0.42, 40],
        ["Dunn-Holm", "mfcc_mean", "flat", "mod", 2.4, 0.016, 0.012, 0.42, 40],
        ["Dunn-Holm", "mfcc_mean", "flat", "tv", 1.9, 0.058, 0.058, 0.21, 40],
    ],
)
write_csv(
    "交叉验证.csv",
    ["fold", "train_n", "test_n", "train_groups", "test_groups"],
    [[fold, 96, 24, 4, 1] for fold in range(1, 6)],
)
write_csv(
    "每类指标.csv",
    ["label", "precision", "recall", "f1"],
    [["flat", 0.92, 0.94, 0.93], ["mod", 0.88, 0.86, 0.87], ["tv", 0.90, 0.92, 0.91]],
)
write_csv(
    "衰减拟合.csv",
    ["parameter", "estimate", "std_error"],
    [["a", 0.98, 0.02], ["b", 0.006, 0.001], ["c", 0.02, 0.01], ["residual_rmse", 0.012, 0.002]],
)
write_csv(
    "模型比较.csv",
    ["model", "aicc", "loocv"],
    [["exponential", -12.4, 0.018], ["logistic", -8.1, 0.026]],
)
write_csv(
    "有效距离.csv",
    ["metric", "estimate", "ci_low", "ci_high"],
    [["d_q", 85, 78, 92]],
)
write_csv(
    "Bootstrap诊断.csv",
    ["n_boot", "fail_rate", "converged"],
    [[1000, 0.02, True]],
)
write_csv(
    "敏感性.csv",
    ["scenario", "weight", "curve", "noise", "effectiveness_index"],
    [["base", 0.60, "exponential", "base", 0.63], ["weight_down", 0.50, "exponential", "base", 0.61], ["noise_up", 0.60, "logistic", "high", 0.52]],
)
write_csv(
    "配对列联表.csv",
    ["exposure", "response", "count"],
    [["playback", "yes", 18], ["playback", "no", 4], ["control", "yes", 6], ["control", "no", 16]],
)
write_csv(
    "配对效应.csv",
    ["effect", "estimate", "ci_low", "ci_high"],
    [["risk_diff", 0.18, 0.06, 0.30], ["odds_ratio", 1.8, 1.2, 2.7]],
)
write_csv(
    "行为多项模型.csv",
    ["behavior", "count", "probability", "alpha"],
    [["head_up", 18, 0.42, 0.8], ["call", 9, 0.21, 0.5], ["approach", 16, 0.37, 0.7]],
)
write_csv(
    "计数模型.csv",
    ["model", "dispersion", "alpha", "aic"],
    [["negative_binomial", 1.8, 0.12, 142.3]],
)
write_csv(
    "响应强度模型.csv",
    ["term", "estimate", "std_error", "ci_low", "ci_high"],
    [["intercept", -0.31, 0.12, -0.55, -0.07], ["playback", 0.42, 0.15, 0.12, 0.72]],
)
write_csv(
    "生存模型.csv",
    ["term", "hazard_ratio", "ci_low", "ci_high", "distribution"],
    [["playback", 0.72, 0.55, 0.94, "weibull_aft"]],
)
write_csv(
    "随机效应.csv",
    ["group", "effect", "sd"],
    [["trial_id", "random_intercept", 0.31], ["penguin_id", "random_intercept", 0.18]],
)
write_csv(
    "样本量.csv",
    ["method", "n", "assumption"],
    [["proportion", 246, "p=0.5, margin=0.05"], ["mcnemar", 90, "b+c discordant pairs"]],
)
write_csv(
    "建议量化.csv",
    ["recommendation", "metric", "value"],
    [["playback_radius", "R", 12], ["habitat_protection", "N_eff", 4]],
)
write_csv(
    "规则表.csv",
    ["rule", "value", "note"],
    [["no_sd_map", 1, "无空间数据时降级为规则表"]],
)
write_csv(
    "result.csv",
    ["trial_id", "segment_id", "feature", "value"],
    [["t01", "s01", "mfcc_mean", 0.31], ["t02", "s02", "duration", 0.22], ["t03", "s03", "centroid", 0.15]],
)

frozen = {
    "个体分类准确率": {"值": 0.91, "单位": "1", "来源": "求解/问题1/结果/分类性能.csv"},
    "宏平均分数": {"值": 0.90, "单位": "1", "来源": "求解/问题1/结果/分类性能.csv"},
    "平衡准确率": {"值": 0.89, "单位": "1", "来源": "求解/问题1/结果/分类性能.csv"},
    "百米保真度": {"值": 0.55, "单位": "1", "来源": "求解/问题1/结果/保真度.csv"},
    "可用阈值": {"值": 0.50, "单位": "1", "来源": "求解/问题1/结果/识别阈值.csv"},
    "可识别阈值": {"值": 0.70, "单位": "1", "来源": "求解/问题1/结果/识别阈值.csv"},
    "高可信阈值": {"值": 0.85, "单位": "1", "来源": "求解/问题1/结果/识别阈值.csv"},
    "配对检验p值": {"值": 0.012, "单位": "1", "来源": "求解/问题1/结果/配对检验.csv"},
    "响应优势比": {"值": 1.8, "单位": "1", "来源": "求解/问题1/结果/响应模型.csv"},
    "通讯有效性指数": {"值": 0.63, "单位": "1", "来源": "求解/问题1/结果/通讯有效性.csv"},
    "有效通讯半径": {"值": 85, "单位": "米", "来源": "求解/问题1/结果/通讯有效性.csv"},
    "期望响应个体数": {"值": 12, "单位": "只", "来源": "求解/问题1/结果/通讯有效性.csv"},
    "Bootstrap次数": {"值": 1000, "单位": "次", "来源": "固定自检样例"},
    "运行耗时": {"值": 6.2, "单位": "分钟", "来源": "运行日志"},
    "样本总数": {"值": 120, "单位": "段", "来源": "固定自检样例"},
}
(RESULTS_DIR / "冻结数字.json").write_text(json.dumps(frozen, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

plt.rcParams.update({"font.size": 11, "axes.edgecolor": "#333333", "figure.facecolor": "white"})
matrix = np.array([[30, 2, 0], [1, 20, 0], [0, 0, 25]])
fig, ax = plt.subplots(figsize=(6.5, 5))
im = ax.imshow(matrix, cmap="viridis")
ax.set_xticks(range(3), labels=["flat", "mod", "tv"])
ax.set_yticks(range(3), labels=["flat", "mod", "tv"])
ax.set_xlabel("Predicted individual")
ax.set_ylabel("True individual")
for i in range(3):
    for j in range(3):
        ax.text(j, i, str(matrix[i, j]), ha="center", va="center", color="#222222")
fig.colorbar(im, ax=ax, shrink=0.8)
fig.tight_layout()
fig.savefig(FIGURES_DIR / "fig1.png", dpi=300, facecolor="white")
plt.close(fig)

distances = np.array([10, 50, 100])
fidelities = np.array([0.92, 0.71, 0.55])
fig, ax = plt.subplots(figsize=(7, 4.5))
ax.plot(distances, fidelities, color="#0077BB", linewidth=2.2, marker="o", markersize=6, label="Observed fidelity")
ax.axhline(0.50, color="#EE7733", linestyle="--", linewidth=1.4, label="usable 0.50")
ax.axhline(0.70, color="#009988", linestyle=":", linewidth=1.4, label="identifiable 0.70")
ax.set_xlabel("Playback distance (m)")
ax.set_ylabel("Acoustic fidelity")
ax.set_ylim(0.35, 1.0)
ax.grid(alpha=0.25)
ax.legend(frameon=False)
fig.tight_layout()
fig.savefig(FIGURES_DIR / "fig2.png", dpi=300, facecolor="white")
plt.close(fig)

print("fixture artifacts generated")
