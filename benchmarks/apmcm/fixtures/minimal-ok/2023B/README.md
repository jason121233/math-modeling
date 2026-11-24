# 2023B 最小合规样例（bench_apmcm.py --self-test 用）

这是基准自检的“高分组”夹具：论文结构、数字一致性、可复现性与门禁输入均按
`templates/论文/` 与 `scripts/review_loop/` 的要求构造，**不是真实参赛作品**。

## 运行方式

```powershell
python 求解/问题1/run.py
```

脚本固定 `SEED = 42`，输出写入 `求解/问题1/结果/`（`result.csv`、
`冻结数字.json`）与 `求解/问题1/图片/`（`fig1.png`、`fig2.png`，300 dpi）。
