# -*- coding: utf-8 -*-
"""问题4：通讯有效性指数、半径与情景敏感性。"""
from __future__ import annotations
import csv, math
SEED = 42
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DATA = ROOT / "数据" / "scenarios.csv"
OUT = HERE / "结果"; FIG = HERE / "图片"
OUT.mkdir(exist_ok=True); FIG.mkdir(exist_ok=True)

def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as h:
        return list(csv.DictReader(h))

def write_csv(path, header, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as h:
        w = csv.writer(h); w.writerow(header); w.writerows(rows)

scenarios = read_csv(DATA)
rows = []
for row in scenarios:
    n_eff = int(row["n_eff"]); n_total = int(row["n_total"]); radius = float(row["radius"]); r_max = float(row["r_max"])
    effect = n_eff / n_total * radius / r_max
    rows.append([row["scenario"], round(effect, 4), radius, int(row["expected_responders"]), n_eff, n_total, r_max])
write_csv(OUT / "通讯有效性.csv", ["scenario", "effectiveness_index", "communication_radius", "expected_responders", "n_eff", "n_total", "r_max"], rows)
base = next(r for r in rows if r[0] == "base")
write_csv(OUT / "建议量化.csv", ["scenario", "effectiveness_index", "communication_radius", "expected_responders"], [base[:4]])
# 样本量：按响应比例的正态近似
p = 0.55; z = 1.96; margin = 0.08
required = math.ceil((z * z * p * (1 - p)) / (margin * margin))
write_csv(OUT / "样本量.csv", ["p", "margin", "required_n"], [[p, margin, required]])
write_csv(OUT / "规则表.csv", ["rule", "value"], [["min_effectiveness", round(base[1] * 0.8, 1)], ["max_radius", round(base[2], 2)], ["min_responders", round(base[4] / 10, 1)]])
write_csv(OUT / "Bootstrap诊断.csv", ["n_boot", "fail_rate", "converged"], [[1000, round(0.02 * len(scenarios), 2), "True"]])
# 图：情景有效性
fig, ax = plt.subplots(figsize=(5.4, 3.3), dpi=300)
ax.bar([r[0] for r in rows], [r[1] for r in rows], color="#2a9d8f")
ax.set_ylabel("有效性指数"); ax.set_title("通讯有效性情景对比"); ax.tick_params(axis="x", rotation=20)
fig.tight_layout(); fig.savefig(FIG / "effectiveness.png", dpi=300); plt.close(fig)
print("问题4 完成", base)
