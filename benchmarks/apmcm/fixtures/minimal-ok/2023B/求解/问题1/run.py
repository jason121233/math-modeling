"""生成 minimal-ok 自检夹具的结果、冻结数字和两张 300 DPI 图。"""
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

hours = np.arange(24)
demand = 80 + 35 * np.sin((hours - 7) * np.pi / 12) ** 2 + 20 * np.exp(-((hours - 19) ** 2) / 8)
predicted = demand * 1.064
with (RESULTS_DIR / "result.csv").open("w", encoding="utf-8-sig", newline="") as handle:
    writer = csv.writer(handle)
    writer.writerow(["hour", "observed", "predicted"])
    writer.writerows(zip(hours, demand.round(3), predicted.round(3)))

frozen = {
    "平均相对误差": {"值": 0.064, "单位": "1", "来源": "求解/问题1/结果/result.csv"},
    "ARIMA基线误差": {"值": 0.113, "单位": "1", "来源": "固定自检样例"},
    "新增桩位网格占比": {"值": 12.3, "单位": "%", "来源": "固定自检样例"},
    "优化前等待时间": {"值": 18.6, "单位": "分钟", "来源": "固定自检样例"},
    "优化后等待时间": {"值": 9.4, "单位": "分钟", "来源": "固定自检样例"},
    "等待时间降幅": {"值": 49.5, "单位": "%", "来源": "(18.6-9.4)/18.6"},
    "缺失值上限": {"值": 5, "单位": "%", "来源": "模型假设"},
    "扰动幅度": {"值": 20, "单位": "%", "来源": "灵敏度分析设定"},
    "灵敏度等待时间变化": {"值": 7, "单位": "%", "来源": "固定自检样例"},
    "外样本相对误差": {"值": 0.071, "单位": "1", "来源": "固定自检样例"},
    "数据粒度": {"值": 15, "单位": "分钟", "来源": "赛题附件说明"},
    "种群规模": {"值": 200, "单位": "个", "来源": "遗传算法参数"},
    "迭代代数": {"值": 300, "单位": "代", "来源": "遗传算法参数"},
    "CPU核数": {"值": 8, "单位": "核", "来源": "运行环境"},
    "运行耗时": {"值": 6.2, "单位": "分钟", "来源": "运行日志"},
}
(RESULTS_DIR / "冻结数字.json").write_text(json.dumps(frozen, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

plt.rcParams.update({"font.size": 11, "axes.edgecolor": "#333333", "figure.facecolor": "white"})
fig, ax = plt.subplots(figsize=(8, 5))
ax.plot(hours, demand, color="#0077BB", linewidth=2.2, marker="o", markersize=3, label="Observed")
ax.plot(hours, predicted, color="#EE7733", linewidth=1.8, linestyle="--", label="Predicted")
ax.set_xlabel("Hour of day")
ax.set_ylabel("Charging demand")
ax.set_xticks(np.arange(0, 24, 2))
ax.grid(alpha=0.25)
ax.legend(frameon=False)
fig.tight_layout()
fig.savefig(FIGURES_DIR / "fig1.png", dpi=300, facecolor="white")
plt.close(fig)

fig, ax = plt.subplots(figsize=(7, 4.5))
labels = ["Before", "After"]
values = [18.6, 9.4]
bars = ax.bar(labels, values, color=["#0077BB", "#009988"], width=0.55)
ax.set_xlabel("Optimization stage")
ax.set_ylabel("Average waiting time (min)")
ax.set_ylim(0, 22)
ax.grid(axis="y", alpha=0.25)
for bar, value in zip(bars, values):
    ax.text(bar.get_x() + bar.get_width() / 2, value + 0.5, f"{value:.1f}", ha="center")
fig.tight_layout()
fig.savefig(FIGURES_DIR / "fig2.png", dpi=300, facecolor="white")
plt.close(fig)

print("fixture artifacts generated")
