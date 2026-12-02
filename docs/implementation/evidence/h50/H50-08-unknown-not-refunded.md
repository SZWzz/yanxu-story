# H50-08/12（AC32 的一半）：unknown 之后不退款

用例：`tests/test_h50_unknown_not_refunded.py` **1 passed**（真实控制库）。

链路：`reserve → settle(unknown="provider_timeout") → 再 settle(release=True)`。

| 断言 | 说明 |
| --- | --- |
| 未知之后用量保持占用 | `read_typed_budget_usage(...).used` 在"迟到的 release"前后相同 |
| 拒绝也是合法结果 | 释放尝试可能被拒（`PlanRefused`/`ContractError`/`StorageConflict`）—— 两种结果都不允许把额度退回去 |

这条直接对应"缺证据不退款"：**未知不是零**。

## 尚未做

- "handler 阶段事实"的持久化（entered 计数）：需要在工具 handler 入口写一条阶段事实，再据此决定能否 release；
- 进程中断后据此恢复（H50-12/AC45）的端到端。
