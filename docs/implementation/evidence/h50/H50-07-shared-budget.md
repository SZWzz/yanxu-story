# H50-07 typed 共享预算（第一、二片）

实现：`backend/agent_runtime/shared_budget.py`；用例：`tests/test_h50_shared_budget.py`（6 passed）。
真实控制库 + 真实 Plan 准入（先 H50-04 的 approved plan → claim step），无真实 Provider。

## 实测结论

| 事实 | node | 观测 |
| --- | --- | --- |
| 一份 reservation 同时覆盖 `plan` 与 `task_root` | `test_one_reservation_covers_both_the_plan_and_the_task_root` | `coverage` 的 owner kind = `["plan","task_root"]`，一次请求只扣一份 |
| 额度耗尽整笔拒绝且不改 usage | `test_exhausting_the_limit_refuses_the_whole_reservation_without_writing_usage` | 第三次预留抛 `BudgetRefused`；`usage.reserved` 仍为 2、`actual=0` |
| 结算记账并释放占用 | `test_settlement_records_the_actual_and_releases_the_reservation` | `state=settled`、`actual=1`、`reserved=0` |
| unknown 保持未知、继续占额 | `test_an_unknown_outcome_stays_unknown_instead_of_becoming_zero` | `state=unknown`、`usage.unknown=1`、`actual=0` |
| **裸 reserve 不会因缺 policy 而拒绝** | `test_a_missing_policy_is_not_silently_unlimited` | 只给 root 策略时裸 `reserve_typed_budget_dispatch` 成功 → 实测确认"包只约束有策略的 owner" |
| 宿主入口补齐这条：缺策略整笔拒绝、零占用 | 同上（`reserve_checked`） | 抛 `BudgetPolicyMissing`，错误里点名 `plan/alpha/plan-h50`；`usage.reserved == 0` |
| typed 预算关闭时显式拒绝 | `test_typed_budgets_stay_off_until_the_capability_is_enabled` | `ControlStoreDisabled` |

## 尚未做（H50-07/08 剩余）

- child grant 的 scope 与"child 不创造额外根额度"（需真实父子派发）；
- 旧 `agent_v2_root_budgets` / `charge_child_request` → 新权威的精确幂等映射（需要读取旧表形状并证明不双扣）；
- 策略 CAS：读取 policy 到预留之间改策略/降限必须被拒（`update_budget_policy` 的 `expected_policy_version` 还没接）；
- 主模型/摘要/决策/Provider retry/工具入口的真实计量与对账（H50-08）。
