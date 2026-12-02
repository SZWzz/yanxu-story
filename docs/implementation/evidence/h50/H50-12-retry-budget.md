# H50-12（AC48）：拒绝后 retry 不刷新额度

用例：`tests/test_h50_retry_budget.py` **1 passed**（真实控制库 + 真实 claim/run/Task）。

## 链路与两个实测事实

`claim → 记账（reserve+settle 1 次）→ run → Task completed → 验收 REJECTED → 计划转 paused
→ 作者 resume → retry_step → 用量仍为 1`

| 实测 | 内容 |
| --- | --- |
| 拒绝会把计划置为 `paused` | 直接 `retry_step` 被拒：`PlanRefused: Plan is paused`；必须先 `resume`（作者动作），重试才被允许 |
| retry 不刷新额度 | `read_typed_budget_usage(plan, model_requests).used` 在 retry 前后都是 1 |

第二条正是 AC48 的"重试不是重新发一份预算"。

## 尚未做

- 重试上限与退避（包侧是否已有计数、宿主是否要拒绝第 N 次）；
- 重试产生的新绑定与旧绑定（`retries_binding_id`）的关系在投影里的呈现；
- 多进程/重启场景下的同类断言。
