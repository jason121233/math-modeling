---
name: 复杂网络与Agent-Based建模
code: M24
description: "网络结构与个体交互仿真——题目涉及传播/扩散、节点重要性、群体涌现行为时读本篇：中心性、社区发现、SIR/SEIR、ABM。"
tags: [复杂网络, 中心性, SIR模型, 社区发现, ABM]
updated: 2026-11
---

# 复杂网络与 Agent-Based 建模

## 1. 适用场景

| 问题特征 | 方法 | 关键输出 |
|---|---|---|
| 有明确"关系表"（谁连谁、权重） | 网络统计 + 中心性 | 度分布、平均路径、关键节点排序 |
| 要分子群体 | 社区发现（Louvain/Leiden） | 模块度 Q、社区划分 |
| 传染病/信息/舆情扩散 | SIR / SEIR | `R0`、峰值、峰值时间、最终规模 |
| 个体异质、局部规则驱动全局 | ABM / 元胞自动机 | 多次仿真的均值±标准差 |
| 交通/供应链级联失效 | 渗流/鲁棒性（去点实验） | 巨连通分量随移除比例变化 |

不适用：个体之间无交互（普通回归/优化即可）；只画网络图不建模过程（那只是可视化）。

## 2. 数学形式

- 网络统计：平均度 `<k> = 2E/N`；聚类系数 `C_i = 2E_i/(k_i(k_i-1))`；度分布 `P(k)`（幂律 → 无标度）。
- 中心性：度中心性 `k_i/(N-1)`；介数 `Σ_{s≠t} σ_st(i)/σ_st`；PageRank 解 `π = αPᵀπ + (1-α)/N`。
- 模块度：`Q = (1/2m) Σ_{ij} [A_ij - k_i k_j/(2m)] δ(c_i,c_j)`，`Q>0.3` 通常认为结构明显。
- SIR：`dS/dt = -βSI/N`，`dI/dt = βSI/N - γI`，`dR/dt = γI`；`R0 = β/γ`，`R0>1` 才爆发；最终规模 `R(∞)` 满足 `1 - R(∞)/N = exp(-R0 R(∞)/N)`。
- SEIR：`dE/dt = βSI/N - σE`，`dI/dt = σE - γI`，`R0 = β/γ`（与 σ 无关，但 σ 影响峰值时间）。
- 网络传播阈值：`β_c = <k>/<k²>`（异质网络阈值趋近 0，Hub 主导）。

## 3. 求解与实现

```python
import networkx as nx, numpy as np, community as cl     # community = python-louvain
G = nx.Graph(); G.add_weighted_edges_from([(0,1,2),(0,2,5),(1,2,1),(1,3,3),(2,4,4),(3,4,2)])
print(G.number_of_nodes(), G.number_of_edges(),
      nx.average_clustering(G), nx.average_shortest_path_length(G))
cent = {"degree": nx.degree_centrality(G), "between": nx.betweenness_centrality(G),
        "close": nx.closeness_centrality(G), "pagerank": nx.pagerank(G)}
part = cl.best_partition(G, random_state=42)
print(len(set(part.values())), "社区, Q =", round(cl.modularity(part, G), 4))
pos = nx.spring_layout(G, seed=42)                      # 大图改用 kamada_kawai
```

```python
from scipy.integrate import solve_ivp
def sir(t, y, beta, gamma):
    S, I, R = y; N = S + I + R
    return [-beta*S*I/N, beta*S*I/N - gamma*I, gamma*I]
beta, gamma, N, I0 = 0.3, 0.1, 10_000, 10
sol = solve_ivp(sir, [0, 200], [N-I0, I0, 0], args=(beta, gamma), dense_output=True, max_step=0.1)
t = np.linspace(0, 200, 1000); S, I, R = sol.sol(t)
print(f"R0={beta/gamma:.2f} 峰值={I.max():.0f} 第{t[I.argmax()]:.0f}天 最终={R[-1]/N:.1%}")
```

```python
from mesa import Agent            # ABM：Mesa 现代写法（mesa>=2.2 用 AgentSet 而非 schedule）
class Person(Agent):
    def __init__(self, uid, model): super().__init__(uid, model); self.state = "S"
    def step(self):
        for nb in self.model.grid.get_neighbors(self.pos, include_center=False):
            if self.state == "S" and nb.state == "I" and self.random.random() < self.model.beta:
                self.state = "I"
```

ABM 必须跑 ≥30 次不同 seed，报"均值 ± 标准差"与分布直方图；单次轨迹不能作为结论。

## 4. 参数与调优

| 项 | 建议 |
|---|---|
| 网络构造 | 有实测关系用实测边；否则 Erdős–Rényi / Barabási–Albert（`m=2`）/ Watts–Strogatz（`k=6, p=0.1`），并说明理由 |
| 布局 | `spring_layout(seed=42)`；>10⁴ 节点用 `kamada_kawai` 或直接不画 |
| 社区算法 | Louvain（快）/ Leiden（更稳）；报 Q 与社区规模分布 |
| SIR 参数 | `β` 由接触率×传染概率估计；`γ = 1/感染期`；必须报 `R0` |
| 干预建模 | 隔离=降 β、疫苗=移出 S、社交距离=降有效接触数 |
| ABM 规模 | 网格 ≤200×200、agent ≤10⁴，否则单次仿真过慢 |
| 随机种子 | 42；ABM 用 seed 列表（如 0–29）而非单一 seed |

## 5. 常见陷阱

- 只画网络图不给统计量（`<k>`、`C`、`L`、度分布）；中心性全算却不说"哪个指标对应哪种重要"。
- `R0<1` 仍宣称会爆发；把 `β` 直接当 `R0`；小群体（`N<1000`）仍用确定性 ODE。
- ABM 只跑一次或固定单 seed，结论不可复现。
- 社区发现把模块度当"正确性"证明（Q 高只说明划分清晰，不代表有现实意义）。
- 忽略网络有向/加权，用无向无权算法；干预效果只报"下降"不给对照基线。
- 仿真结果外推到未建模场景（封城、变异株）。

## 6. 小结与延伸

论文必备：网络统计表 + 结构图（节点大小=度/PR）+ 中心性 Top10 + 传播曲线（含 `R0` 与阈值讨论）+ 干预情景对比 + 多次仿真统计。延伸：`图论类.md`（最短路/连通性）、`系统动力学.md`（宏观存量流量对照）、`差分方程模型.md`（离散传播递推）。
