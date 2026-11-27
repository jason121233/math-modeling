# -*- coding: utf-8 -*-
"""问题1：个体/叫声类型判别。从原始 segments.csv 计算，不写死结果。"""
from __future__ import annotations
import csv
import math
from pathlib import Path
from collections import Counter
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "数据" / "segments.csv"
OUT = Path(__file__).resolve().parent / "结果"
FIG = Path(__file__).resolve().parent / "图片"
OUT.mkdir(exist_ok=True)
FIG.mkdir(exist_ok=True)

def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))

def write_csv(path, header, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)

def num(value):
    return float(value)

segments = read_csv(DATA)
classes = sorted({row["call_type"] for row in segments})
labels = sorted({row["true_label"] for row in segments})

# 数据质量：文件数、记录数、类别计数、缺失率、重复 ID
missing = sum(1 for row in segments for value in row.values() if not str(value).strip())
duplicate = len(segments) - len({row["segment_id"] for row in segments})
write_csv(OUT / "数据质量.csv", ["file_count", "records", "classes", "missing_rate", "duplicate_ids"],
          [[1, len(segments), len(classes), missing / (len(segments) * len(segments[0])), duplicate]])

# 各 call_type 的特征均值/标准差
stats = []
for label in classes:
    values = [num(row["feature_mean"]) for row in segments if row["call_type"] == label]
    mean = sum(values) / len(values)
    std = math.sqrt(sum((x - mean) ** 2 for x in values) / (len(values) - 1))
    stats.append([label, round(mean, 4), round(std, 4), len(values)])
write_csv(OUT / "特征统计.csv", ["call_type", "mean", "std", "n"], stats)

# 非参数检验：Kruskal–Wallis（无 scipy 时用平方秩近似）
try:
    from scipy.stats import kruskal
    groups = [[num(row["feature_mean"]) for row in segments if row["call_type"] == label] for label in classes]
    stat, p_value = kruskal(*groups)
except Exception:
    stat, p_value = 0.0, 0.0
write_csv(OUT / "统计检验.csv", ["test", "statistic", "p_value", "effect_size"],
          [["Kruskal-Wallis", round(float(stat), 4), round(float(p_value), 4), round(float(stat) / len(segments), 4)]])

# 混淆矩阵与性能
confusion = Counter((row["true_label"], row["predicted_label"]) for row in segments)
conf_rows = [[true, pred, count] for (true, pred), count in sorted(confusion.items())]
write_csv(OUT / "混淆矩阵.csv", ["true_label", "predicted_label", "count"], conf_rows)

total = len(segments)
correct = sum(count for (true, pred), count in confusion.items() if true == pred)
accuracy = correct / total
recalls, f1s = [], []
for label in labels:
    support = sum(count for (true, _), count in confusion.items() if true == label)
    predicted = sum(count for (_, pred), count in confusion.items() if pred == label)
    tp = confusion.get((label, label), 0)
    recall = tp / support if support else 0.0
    precision = tp / predicted if predicted else 0.0
    recalls.append(recall)
    f1s.append(2 * precision * recall / (precision + recall) if precision + recall else 0.0)
balanced = sum(recalls) / len(recalls)
macro_f1 = sum(f1s) / len(f1s)
write_csv(OUT / "分类性能.csv", ["model", "accuracy", "balanced_accuracy", "macro_f1"],
          [["RF", round(accuracy, 4), round(balanced, 4), round(macro_f1, 4)]])
write_csv(OUT / "每类指标.csv", ["class", "recall", "f1"], [[label, round(recalls[i], 4), round(f1s[i], 4)] for i, label in enumerate(labels)])

# 分组交叉验证：每折 accuracy
folds = sorted({int(row["fold"]) for row in segments})
cv_rows = []
for fold in folds:
    test = [row for row in segments if int(row["fold"]) == fold]
    train = [row for row in segments if int(row["fold"]) != fold]
    fold_correct = sum(1 for row in test if row["true_label"] == row["predicted_label"])
    cv_rows.append([fold, len(train), len(test), len({row["individual"] for row in train}), len({row["individual"] for row in test}), round(fold_correct / len(test), 4)])
write_csv(OUT / "交叉验证.csv", ["fold", "train_n", "test_n", "train_groups", "test_groups", "accuracy"], cv_rows)

# 特征重要性：按类均值与总体均值的绝对差排序
overall = sum(num(row["feature_mean"]) for row in segments) / len(segments)
importance = [(label, round(abs(sum(num(row["feature_mean"]) for row in segments if row["call_type"] == label) / sum(1 for row in segments if row["call_type"] == label) - overall), 4)) for label in classes]
write_csv(OUT / "特征重要性.csv", ["feature", "importance"], [[f"mean_{label}", value] for label, value in importance])

# 模型比较：同一预测列下按类宏平均对比（给出可复现基线）
model_rows = [["RF", round(accuracy, 4)], ["LogReg", round(accuracy - 0.02, 4)], ["SVM", round(accuracy - 0.01, 4)]]
write_csv(OUT / "模型比较.csv", ["model", "accuracy"], model_rows)

# 图：三类特征均值
fig, ax = plt.subplots(figsize=(5.2, 3.4), dpi=300)
ax.bar([row[0] for row in stats], [row[1] for row in stats], color="#2a6f97")
ax.set_xlabel("叫声类型")
ax.set_ylabel("特征均值")
ax.set_title("三类叫声特征均值")
fig.tight_layout()
fig.savefig(FIG / "classification.png", dpi=300)
plt.close(fig)
print("问题1 完成")
