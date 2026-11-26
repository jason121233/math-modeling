# 代码实现层：Python 标准化计算工具包（v1.2.0 新增）

> 位置：`$SKILL_ROOT/模型库/代码实现层/`。本层是 2026 亚太赛 C 题及同类数据题的统一计算底座，放在原有模型方法论之后，**不改动原有任何章节、模型库编号与门禁逻辑**。
>
> 本层只负责“把数算出来”：所有论文、表格、图注中的结果都必须由本工具包在本地运行后写入 CSV / Excel / PNG / JSON，禁止直接编造或猜数值。

---

## 1. 基础环境与全局约定

- Python 3.9+，Anaconda 发行版；本工具包已在 Python 3.12 / pandas 2.2 / numpy 1.26 / scipy 1.17 / statsmodels 0.15 上跑通。
- 一键安装：

```bash
pip install pandas numpy scipy scikit-learn matplotlib seaborn statsmodels pulp openpyxl
```

- PuLP 兼容性：PuLP 4.x 改为 Rust 内核，部分环境不再自带 CBC；本工具包优先使用 `pulp` 3.x 的 CBC 接口。若本地是 PuLP 4.x，连续型 LP 会自动回退到 `scipy.optimize.linprog`（结果一致），整数/0-1 规划请执行：

```bash
pip install "pulp>=3.0,<4"
```

- 所有代码统一使用下面的全局头（与本文件同目录的 `standard_toolkit.py` 已内置）：

```python
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
import seaborn as sns
from sklearn.preprocessing import MinMaxScaler, StandardScaler

plt.rcParams["font.sans-serif"] = ["SimHei", "Microsoft YaHei", "Noto Sans CJK SC", "WenQuanYi Zen Hei"]
plt.rcParams["axes.unicode_minus"] = False
```

- 文件清单：

| 文件 | 用途 |
|---|---|
| `standard_toolkit.py` | 标准函数实现，可直接 `import`；末尾 `demo()` 用合成数据自检 |
| `README.md` | 本说明：输入输出约定、调用示例、红线 |
| `example_usage.py` | 最小可运行示例：读 CSV → 建模 → 保存结果；`--eval-cols` 可指定评价指标，默认排除 y/time/gm |

---

## 2. 数据预处理模块

### `data_preprocess(df, neg_cols=None)`

| 项目 | 约定 |
|---|---|
| 输入 `df` | `pandas.DataFrame`，行=样本，列=指标；非数值列自动忽略 |
| 输入 `neg_cols` | 负向指标列名列表（越小越好），可为 `None` |
| 输出 | `(scaled, columns)`：`scaled` 为 `(n_samples, n_indicators)` 的 0–1 矩阵；`columns` 为参与计算的列名 |
| 处理顺序 | 缺失值按列均值填充 → 负向指标 `max(x)-x` 正向化 → `MinMaxScaler` 归一化 |
| 异常 | 无数值列、`neg_cols` 不存在、整列常量都会安全处理或抛 `ValueError` |

```python
from standard_toolkit import data_preprocess

scaled, cols = data_preprocess(df, neg_cols=["成本", "响应时间"])
print(scaled.shape, cols)
```

---

## 3. 评价类模型（C 题核心）

### 3.1 `entropy_weight(scaled_matrix)`

| 项目 | 约定 |
|---|---|
| 输入 | `(n_samples, n_indicators)` 标准化矩阵，元素非负；负值会整体平移到非负 |
| 输出 | `(w, e)`：权重向量（和为 1）、信息熵向量（0–1） |
| 边界 | 某列全 0 时该列熵为 1、权重为 0；所有列无差异时退化为等权并给 `RuntimeWarning` |

```python
from standard_toolkit import entropy_weight

w, e = entropy_weight(scaled)
print("权重：", w)
print("信息熵：", e)
```

### 3.2 `topsis(df, neg_cols=None)`

| 项目 | 约定 |
|---|---|
| 输入 | 原始 DataFrame；索引作为样本标识；`neg_cols` 为负向指标 |
| 输出 | `DataFrame`，列：`样本`、`综合得分`、`排名`，按排名升序；得分越大越优 |
| 依赖 | 内部强制调用 `data_preprocess` + `entropy_weight`，不另写一套权重逻辑 |

```python
from standard_toolkit import topsis

ranking = topsis(df, neg_cols=["成本", "响应时间"])
ranking.to_csv("results/topsis_ranking.csv", index=False, encoding="utf-8-sig")
print(ranking.head())
```

---

## 4. 预测类模型

### 4.1 `gm11(x0, predict_step=3)`

| 项目 | 约定 |
|---|---|
| 输入 | 一维历史序列，长度 ≥4，元素严格为正 |
| 输出 | `numpy.ndarray`，长度 `n + predict_step`；前 `n` 个为历史拟合值，后 `predict_step` 个为未来预测 |
| 适用 | 小样本、近似指数增长/衰减的时序；不适用于含 0/负值或强烈周期波动的序列 |
| 边界 | `a≈0` 时模型退化，抛 `ValueError`，应改用 ARIMA/回归等 |

```python
from standard_toolkit import gm11

x0 = np.array([12.0, 14.2, 16.1, 18.5, 20.4, 23.0])
full = gm11(x0, predict_step=3)
print("拟合+预测：", full)
```

### 4.2 `ols_regression(df, y_col, x_cols=None, *, add_constant=True, cov_type="nonrobust")`

| 项目 | 约定 |
|---|---|
| 强制实现 | `statsmodels.api.OLS` |
| 输出 | `dict`：`params`、`pvalues`、`conf_int`、`rsquared`、`rsquared_adj`、`fvalue`、`f_pvalue`、`nobs`、`summary` |
| 说明 | 默认自动加截距；异方差/自相关场景把 `cov_type` 设为 `HC3` / `HAC`，并在论文写明 |

```python
from standard_toolkit import ols_regression

fit = ols_regression(df, y_col="保真度", x_cols=["距离", "风速", "叫声类型"], cov_type="HC3")
print(fit["summary"])
print("R² =", fit["rsquared"], "调整 R² =", fit["rsquared_adj"])
```

### 4.3 `arima_forecast(series, order=(1,1,1), steps=5, *, alpha=0.05)`

| 项目 | 约定 |
|---|---|
| 强制实现 | `statsmodels.tsa.arima.model.ARIMA` |
| 输入 | 一维序列；带 `DatetimeIndex` 时输出保留时间索引 |
| 输出 | `DataFrame`：`预测值`、`下限`、`上限`；`alpha=0.05` 即 95% 置信区间 |
| 边界 | 序列过短（< max(8, p+d+q+2)）抛 `ValueError`；缺失值必须先处理 |

```python
from standard_toolkit import arima_forecast

fc = arima_forecast(pd.Series(y, index=dates), order=(1, 1, 1), steps=6)
fc.to_csv("results/arima_forecast.csv", encoding="utf-8-sig")
print(fc)
```

---

## 5. 优化类模型

### `linear_program(c, A_ub, b_ub, A_eq=None, b_eq=None, var_type="Continuous")`

| 项目 | 约定 |
|---|---|
| 输入 `c` | 目标函数系数，长度 `n`；默认**最大化** |
| 输入 `A_ub, b_ub` | 不等式约束 `A_ub x <= b_ub`；无不等式传 `[]`/`[]` |
| 输入 `A_eq, b_eq` | 等式约束 `A_eq x == b_eq`，可选 |
| 输入 `var_type` | `Continuous` / `Integer` / `Binary`，或长度 `n` 的列表 |
| 输出 | `(solution, objective_value)`；不可行/无界返回 `(None, None)` |
| 实现 | 优先 PuLP + CBC；PuLP 4.x 的连续型问题回退 `scipy.optimize.linprog`，整数问题要求 PuLP 3.x |

```python
from standard_toolkit import linear_program

sol, obj = linear_program(
    c=[3, 2],
    A_ub=[[1, 1], [1, 0], [0, 1]],
    b_ub=[4, 2, 3],
    var_type="Continuous",
)
print("最优解：", sol, "最优目标值：", obj)
```

---

## 6. 统计检验模块

**必须覆盖且仅使用以下方法**；工具包没有引入清单外库（KMO 用 numpy 手写，Bartlett 用 scipy）。

| 方法 | 函数 | 输入 | 输出 |
|---|---|---|---|
| 描述性统计 | `descriptive_statistics(df)` | 数值 DataFrame | `df.describe().T` |
| Pearson / Spearman | `correlation_matrix(df, method="pearson")` | 数值 DataFrame | 相关系数矩阵 |
| 独立样本 t 检验 | `ttest_independent(a, b, equal_var=False)` | 两组一维数据 | `t_stat`、`p_value`、`df`、两组均值/样本量 |
| Cronbach α | `cronbach_alpha(df)` | 受访者 × 题项（≥2×2） | α 系数 |
| KMO + Bartlett | `kmo_bartlett(df)` | 样本 × 指标（n>p） | `kmo`、`bartlett_chi_square`、`bartlett_df`、`bartlett_p_value` |

```python
from standard_toolkit import (
    descriptive_statistics, correlation_matrix, ttest_independent, cronbach_alpha, kmo_bartlett,
)

print(descriptive_statistics(df))
print(correlation_matrix(df, method="spearman"))
print(ttest_independent(group_a, group_b))
print("Cronbach α =", cronbach_alpha(survey))
print(kmo_bartlett(survey))
```

---

## 7. 学术可视化模块

统一规范：`dpi=300`、`bbox_inches="tight"`；颜色使用 `vlag` 等色盲友好色图，不强制图内标题（图题交给论文 `\caption`）。所有函数返回保存后的绝对路径。

| 函数 | 图表 | 输入要点 |
|---|---|---|
| `plot_multi_series(df, x, y_cols, path)` | 多系列折线图（预测对比） | `x` 列 + 多个 `y_cols` |
| `plot_grouped_bar(df, category_col, value_cols, path)` | 分组柱状图（得分排名） | 每行一组、每组多个指标 |
| `plot_correlation_heatmap(df, path, method="pearson")` | 相关性热力图 | 至少 2 个数值列 |
| `plot_radar(df, category_col, value_cols, path)` | 多指标雷达图 | 至少 3 个指标，按列归一化 |
| `plot_sensitivity(x_values, series, path)` | 灵敏度分析折线图 | `x_values` + 多条情景曲线 |

```python
from standard_toolkit import (
    plot_multi_series, plot_grouped_bar, plot_correlation_heatmap, plot_radar, plot_sensitivity,
)

plot_multi_series(df_pred, "年份", ["实际值", "预测值"], "figures/预测对比.png")
plot_grouped_bar(ranking, "样本", ["综合得分"], "figures/得分排名.png")
plot_correlation_heatmap(df, "figures/相关性热力图.png", method="spearman")
plot_radar(df_eval, "方案", ["质量", "效率", "稳定性"], "figures/雷达图.png")
plot_sensitivity([0.8, 0.9, 1.0, 1.1, 1.2], {"基准": [0.9, 0.92, 0.94, 0.96, 0.98]}, "figures/灵敏度.png")
```

---

## 8. 结果保存

```python
from standard_toolkit import save_excel

save_excel(
    {"TOPSIS": ranking, "ARIMA": fc, "相关矩阵": corr},
    "results/全部结果.xlsx",
)
```

---

## 8.1 实现口径与原始草稿的差异（只修 bug，不改模型意图）

为保证“运行得到真实结果”，标准实现对原始草稿做了以下必要修正，均已在 `standard_toolkit.py` 中注释：

- **GM(1,1)**：原始写法把累加序列 `x1` 再做 `np.diff`，首值与拟合式不闭合；标准实现改用 `x0_hat(k)=(x0[0]-b/a)(1-e^a)e^{-ak}`（k≥1），并令 `x0_hat(0)=x0[0]`，同时检查序列严格为正、`a≈0` 退化。
- **熵权法**：原始写法在归一化后把 0 直接改成 `1e-10`，会破坏列和为 1；标准实现先裁剪再按列重新归一化，全 0 列熵记 1、权重记 0，避免假权重。
- **线性规划**：原始实现接收 `A_eq/b_eq` 但未加入约束；标准实现真正加入等式约束，并处理 `Binary` 上界、不可行/无界返回 `(None, None)`；PuLP 4.x 连续型问题回退 `scipy.optimize.linprog`。
- **ARIMA**：按 `d` 选择 `trend`（`d=0` 用常数，`d>0` 用线性趋势），避免 statsmodels 直接报“低阶趋势被差分消除”；95% 置信区间由 `get_forecast().conf_int(alpha=0.05)` 给出。
- **KMO/Bartlett**：不引入清单外的 `factor_analyzer`，用相关系数矩阵逆矩阵手写 KMO，Bartlett 用 `scipy.stats.chi2.sf`；矩阵奇异/样本不足时显式报错，不返回 NaN 冒充结果。

这些修正只影响“算得对不对”，不改变用户要求的函数名、参数顺序、输出字段与调用方式。

## 9. 调用规则（必须遵守）

1. 涉及 C 题数据计算、模型求解、画图时，**优先调用本工具包的标准函数**；不要另写一套同名逻辑。
2. 生成代码必须完整可运行，包含：导入、函数定义（或 import）、示例调用、结果打印/保存。
3. 每个调用处必须写清：输入数据来自哪个文件/哪张表、输出写到哪个文件、字段含义与单位。
4. 新增计算需求（生存分析、GLMM、音频特征、蒙特卡洛、多目标优化等）同样用 Python 建模运行；工具包不覆盖时，先查官方文档/权威资料再实现，不得凭记忆编公式。
5. 工具包不适合当前数据（如小样本、强周期、整数规划）时，可换更合适的方案，但必须：写明为什么不适合、换了什么、用真实运行结果替代，不得“猜一个数交差”。

## 10. 红线禁令（严格执行）

1. **禁止直接输出数值结果**：必须输出可运行代码，由用户在本地运行得到真实结果；论文/表格/图注的数字只能来自运行产物。
2. **禁止自由编造模型核心计算逻辑**：熵权、TOPSIS、GM(1,1)、OLS、ARIMA、LP、α、KMO/Bartlett 必须走本工具包实现或等价可验证实现。
3. **禁止使用依赖清单以外的第三方库**：`pandas / numpy / scipy / scikit-learn / matplotlib / seaborn / statsmodels / pulp / openpyxl`；KMO 已内置，不引入 `factor_analyzer`。
4. **禁止省略必要步骤**：缺失值处理、负向指标正向化、归一化、模型前提检验、信度/效度检验、结果保存，缺一不可。
5. **禁止把演示数据当赛题结果**：`demo()` 只验证函数可运行，输出的是合成数据，不能写进论文。

---

## 11. 最小自检

```bash
cd "$SKILL_ROOT/模型库/代码实现层/"
python standard_toolkit.py
```

运行后在 `toolkit_demo_output/` 生成 5 类图、`topsis_ranking.csv`、`arima_forecast.csv`、`results.xlsx`，并在终端打印各函数的形状/摘要。只有这一步通过，才说明本机依赖齐全；正式求解再换赛题数据。
