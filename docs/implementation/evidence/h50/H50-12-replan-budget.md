# H50-12（AC47/48 的一半）：重规划不刷新额度

实现无需新增代码：这条是**合同事实**，用真实控制库固定下来。
用例：`tests/test_h50_replan_budget.py` **1 passed**。

链路：`put_budget_policy(plan, limit=5)` → `reserve_typed_budget_dispatch` + `settle(actual=1)`
→ `read_typed_budget_usage(plan, model_requests).used == 1` → `request_replan(...)` → 用量仍是 **1**。

| 断言 | 观测 |
| --- | --- |
| 重规划前后用量一致 | `used_before == used_after == 1` |
| 重规划用当前 control_version | 复用 `service.read(plan_id)` 读到的版本（claim/批准后的版本都会推进） |

## 尚未做

- `retry_step` 的同类断言（需要先有失败/已结算的绑定与 `retries_binding_id`）；
- 重规划期间 `settle_plan_binding`（`QuiescenceProof`）与用量的一致性；
- 重试上限与退避策略。
