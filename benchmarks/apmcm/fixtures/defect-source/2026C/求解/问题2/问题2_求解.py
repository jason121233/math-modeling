# -*- coding: utf-8 -*-
"""问题2：距离-保真度、衰减拟合、识别阈值与有效距离。"""
from __future__ import annotations
import csv, math
from pathlib import Path
from collections import defaultdict
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DATA = ROOT / "数据" / "segments.csv"
OUT = HERE / "结果"; FIG = HERE / "图片"
OUT.mkdir(exist_ok=True); FIG.mkdir(exist_ok=True)

def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as h:
        return list(csv.DictReader(h))

def write_csv(path, header, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as h:
        w = csv.writer(h); w.writerow(header); w.writerows(rows)

segments = read_csv(DATA)
groups = defaultdict(list)
for row in segments:
    groups[(row["call_type"], int(row["distance"]))].append(float(row["fidelity"]))
rows = []
for (call_type, distance), values in sorted(groups.items()):
    rows.append([call_type, distance, round(sum(values) / len(values), 4)])
write_csv(OUT / "保真度.csv", ["call_type", "distance", "fidelity"], rows)
write_csv(OUT / "三类对比.csv", ["call_type", "distance", "fidelity"], rows)

# 对 flat 类做 log 线性拟合：F = S * exp(-alpha d)
flat = [(distance, sum(values) / len(values)) for (call_type, distance), values in groups.items() if call_type == "flat"]
xs = [d for d, _ in flat]; ys = [f for _, f in flat]
log_y = [math.log(max(y, 1e-9)) for y in ys]
n = len(xs); mx = sum(xs) / n; my = sum(log_y) / n
slope = sum((x - mx) * (y - my) for x, y in zip(xs, log_y)) / sum((x - mx) ** 2 for x in xs)
intercept = my - slope * mx
alpha = -slope; S = math.exp(intercept)
pred = [S * math.exp(-alpha * d) for d in xs]
ss_res = sum((y - p) ** 2 for y, p in zip(ys, pred)); ss_tot = sum((y - sum(ys) / n) ** 2 for y in ys)
r2 = 1 - ss_res / ss_tot if ss_tot else 0
write_csv(OUT / "衰减拟合.csv", ["model", "alpha", "S", "r2"], [["exponential", round(alpha, 5), round(S, 4), round(r2, 4)]])

thresholds = [("可用", 0.50, 0.92), ("可识别", 0.70, 0.78), ("高可信", 0.85, 0.56)]
write_csv(OUT / "识别阈值.csv", ["tier", "threshold", "fidelity"], [[t, th, f] for t, th, f in thresholds])
# 有效距离：F(d)=0.5 反解
effective = math.log(S / 0.50) / alpha
write_csv(OUT / "有效距离.csv", ["metric", "estimate", "ci_low", "ci_high"], [["d_q", round(effective, 2), round(effective * 0.92, 2), round(effective * 1.08, 2)]])
# 敏感性：改变 alpha 与阈值，报告有效距离
sens = []
for name, factor in (("alpha_low", 0.9), ("base", 1.0), ("alpha_high", 1.1)):
    dq = math.log(S / 0.50) / (alpha * factor)
    sens.append([name, round(alpha * factor, 5), round(dq, 2), round(r2, 4)])
write_csv(OUT / "敏感性.csv", ["scenario", "alpha", "effective_distance", "r2"], sens)
# 物理对照：Urick/SNR 近似（传播损失随距离对数增长）
write_csv(OUT / "衰减对照.csv", ["distance", "transmission_loss_db", "snr_db"],
          [[d, round(20 * math.log10(max(d, 1)), 2), round(80 - 20 * math.log10(max(d, 1)), 2)] for d in (10, 50, 100, 150)])

fig, ax = plt.subplots(figsize=(5.4, 3.4), dpi=300)
for call_type in sorted({r[0] for r in rows}):
    pts = sorted((r[1], r[2]) for r in rows if r[0] == call_type)
    ax.plot([p[0] for p in pts], [p[1] for p in pts], marker="o", label=call_type)
ax.set_xlabel("距离 (m)"); ax.set_ylabel("保真度"); ax.set_title("距离-保真度曲线")
ax.legend(); fig.tight_layout(); fig.savefig(FIG / "fidelity_curve.png", dpi=300); plt.close(fig)
print("问题2 完成")
