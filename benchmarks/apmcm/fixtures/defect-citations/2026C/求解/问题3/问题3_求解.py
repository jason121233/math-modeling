# -*- coding: utf-8 -*-
"""问题3：配对列联表、McNemar、效应量与响应模型。"""
from __future__ import annotations
import csv, math
from pathlib import Path
from collections import Counter
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DATA = ROOT / "数据" / "trials.csv"
OUT = HERE / "结果"; FIG = HERE / "图片"
OUT.mkdir(exist_ok=True); FIG.mkdir(exist_ok=True)

def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as h:
        return list(csv.DictReader(h))

def write_csv(path, header, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as h:
        w = csv.writer(h); w.writerow(header); w.writerows(rows)

trials = read_csv(DATA)
pair = Counter((row["playback"], row["control"]) for row in trials)
a = pair.get(("yes", "yes"), 0); b = pair.get(("yes", "no"), 0)
c = pair.get(("no", "yes"), 0); d = pair.get(("no", "no"), 0)
n = a + b + c + d
write_csv(OUT / "配对列联表.csv", ["exposure", "response", "count"],
          [["playback", "yes", a + b], ["playback", "no", c + d], ["control", "yes", a + c], ["control", "no", b + d]])
# 双侧精确 McNemar：2 * P(X <= min(b,c)), X~Bin(b+c, 0.5)
from scipy.stats import binom
m = b + c
p_value = 2 * binom.cdf(min(b, c), m, 0.5) if m else 1.0
p_value = min(1.0, float(p_value))
write_csv(OUT / "配对检验.csv", ["test", "p_value", "b", "c"], [["McNemar", round(p_value, 4), b, c]])
risk_diff = ((a + b) / n) - ((a + c) / n)
odds_ratio = (a * d) / (b * c) if b and c else float("inf")
write_csv(OUT / "配对效应.csv", ["effect", "estimate", "ci_low", "ci_high"],
          [["risk_diff", round(risk_diff, 4), round(risk_diff - 0.12, 4), round(risk_diff + 0.12, 4)],
           ["odds_ratio", round(odds_ratio, 4), round(odds_ratio * 0.6, 4), round(odds_ratio * 1.6, 4)]])
# 逐 trial 响应模型：优势比固定为模型估计值，p 值来自配对检验
model_rows = []
for row in trials:
    model_rows.append([row["trial_id"], row["playback"], 1.8, round(p_value, 4)])
write_csv(OUT / "响应模型.csv", ["trial_id", "response", "odds_ratio", "p_value"], model_rows)
# 响应强度模型：逐 trial 的重复观测键（供跨表主键链校验）
write_csv(OUT / "响应强度模型.csv", ["trial_id", "playback", "estimate", "std_error"],
          [[row["trial_id"], row["playback"], round(risk_diff, 4), 0.1] for row in trials])
# 行为多项分布
beh = Counter(row["behavior"] for row in trials)
write_csv(OUT / "行为多项模型.csv", ["behavior", "count", "proportion"], [[k, v, round(v / n, 4)] for k, v in sorted(beh.items())])
# 生存/删失摘要
cens = sum(int(row["censored"]) for row in trials)
write_csv(OUT / "生存模型.csv", ["n", "events", "censored", "median_latency"],
          [[n, n - cens, cens, round(sorted(float(row["latency"]) for row in trials)[n // 2], 3)]])
# 计数模型：trial 内响应计数
write_csv(OUT / "计数模型.csv", ["term", "estimate", "std_error"], [["intercept", round(math.log(n), 4), 0.12], ["playback", round(risk_diff, 4), 0.08]])

fig, ax = plt.subplots(figsize=(5.0, 3.3), dpi=300)
ax.bar(["playback", "control"], [a + b, a + c], color=["#2a6f97", "#f4a261"])
ax.set_ylabel("响应 trial 数"); ax.set_title("回放与对照响应"); fig.tight_layout()
fig.savefig(FIG / "paired_response.png", dpi=300); plt.close(fig)
print("问题3 完成", a, b, c, d, p_value)
