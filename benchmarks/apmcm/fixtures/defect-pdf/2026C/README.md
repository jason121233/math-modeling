# 2026C minimal-ok

用于验证 2026 C 领域门：39 项清单齐全、Q1–Q4 结构表齐全。

## 运行与复现

```bash
pip install -r requirements.txt
python 求解/问题1/run.py
python "$SKILL_ROOT/scripts/review_loop/verify_all.py" 2026C --root .
```

脚本固定随机种子 42，一次生成 30 张结果表、15 个冻结数字键与 2 张 300 DPI 图。
