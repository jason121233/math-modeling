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
    [["base", 0.63, 85, 12], ["threshold_0.6", 0.55, 70, 9], ["noise_down", 0.71, 110, 16]],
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
