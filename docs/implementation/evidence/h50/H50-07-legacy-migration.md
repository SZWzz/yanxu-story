# H50-07（AC27）：旧根额度迁移幂等

用例：`tests/test_h50_legacy_budget_migration.py` **1 passed**（真实控制库）。

## 观测

| 步 | 结果 |
| --- | --- |
| 用旧账 API `reserve_budget(...)` 写一条 `budgets` 预留（`BudgetUnit.MODEL_REQUESTS`） | 成功 |
| 第一次 `migrate_legacy_budget_reservations(root_task_id)` | `entries` 1 条，含 `source_reservation_id_digest` 与 `typed_reservation_id` |
| 第二次调用 | **仍报告同一条**（`typed_reservation_id` 与源摘要都相同）——这是"可重放"，不是"再扣一次" |
| 账本核对 | `read_typed_budget_reservations_for_owner(task_root)` 里该 `typed_reservation_id` 只有 **1** 条 |

结论：旧账迁移是**确定性映射 + 幂等重放**；判断"有没有双扣"要看账本条数，不能看 `entries` 长度。

## 尚未做

- child grant 的迁移（`agent_v2_child_*` 路径）；
- "活跃旧执行不热切换"：迁移期间还有在飞旧派发时的拒绝/延迟策略；
- 迁移条目在 UI/审计里的呈现（`typed_reservation_id` 与源摘要的对应关系）。
