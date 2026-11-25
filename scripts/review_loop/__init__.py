"""UltraMath V13 — 评审闭环(Review Loop)确定性内核（随包，位于 scripts/review_loop/）。

多轮"评审→修复→收敛"循环中与运行时无关的部分：公共工具、状态账本、证据执行、
裁决、验证门、三席盲评、循环控制。LLM 侧编排由 presets/ultramath 与
presets/ultramath-reviewer 的预设提示词完成，通过本包各脚本的 CLI 交互
（本包不依赖任何 .claude/ 目录下的工作流文件）。

设计原则:
- 可验证性优先: BLOCK/MAJOR finding 必须有可复现的 evidence_command，裁决层真跑命令。
  证据口径（evidence.py 执行、adjudicate.py 落账）:
  * 默认语义: 命令退出码 0 = PASS（claim 成立），1 = FAIL（误报，降为 NOTE）；
  * 门禁类脚本（"有问题才非 0"的 check_*.py / verify_all.py 等）必须在 finding 里写
    evidence_expect_exit: 1，届时 1 = PASS、0 = FAIL；
  * 其余退出码（2 参数错误、3 不可验证/跳过、超时、被安全策略拒绝）= UNAVAILABLE:
    不降档，保持原严重程度并进入 pending_blocking 等人工处理，既不算"已证实"也不算"已排除"；
  * 没有 evidence 的 BLOCK/MAJOR 直接被 findings_schema.json 判为非法，不存在"自动降级"。
- 评审隔离: 每个评审视角独立上下文，看不到他人结论（三席盲评由 blind_review.py 校验计分）。
- 去重跟踪: 同一 finding 只计一次，后续轮只复验是否修好。
"""

__version__ = "13.0.0"
__all__ = [
    "adjudicate",
    "blind_review",
    "common",
    "consistency",
    "engine",
    "evidence",
    "freeze_stamp",
    "gates",
    "schema",
    "state",
    "verify_all",
]
