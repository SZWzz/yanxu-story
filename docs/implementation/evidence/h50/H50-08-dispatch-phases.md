# H50-08/12（AC32）：派发阶段事实（entered）与中断收尾

实现：`backend/agent_runtime/dispatch_phases.py`（表在项目自己的 `agent.sqlite3`，与预算账同库不同表）。

| 函数 | 语义 |
| --- | --- |
| `DispatchPhaseLog.record(reservation_id, phase)` | 幂等追加阶段事实（`(reservation_id, phase)` 主键） |
| `enter` 集合 | `handler_entered` / `provider_entered` |
| `release_unless_entered` | 有 entered → `kept_entered`（不释放）；没有 → `released` |
| `settle_entered_as_unknown` | 进程中断后：entered 过 → 按 `unknown` 结算（占额不退款）；没 entered → `not_entered` |

用例 `tests/test_h50_dispatch_phases.py` **2 passed**：

| 断言 | 观测 |
| --- | --- |
| entered 后不能释放 | `release_unless_entered` 返回 `kept_entered`，额度未退回 |
| 未 entered 可释放 | 返回 `released` |
| entered 事实幂等 | 同一 `(reservation, phase)` 只有一条 |
| 中断收尾 | `settle_entered_as_unknown` → `settled_unknown`，`used == 1`（未知占额）；对没 entered 的预留返回 `not_entered`、不写账 |

## 跨进程崩溃窗口（第二片）

`tests/test_h50_entered_crash.py` **1 passed**（真实子进程 + 真实控制库）：

1. 父进程 `reserve` 一笔并拿到 `reservation_id`；
2. 子进程 `DispatchPhaseLog.record(id, "handler_entered")` 后 **`os._exit(9)`**（不结算、不释放）；
3. 父进程断言子进程退出码 **9**、阶段事实可读；
4. 父进程 `settle_entered_as_unknown` → `settled_unknown`，`used == 1`（占额、不退款）。

这就是"进程被杀死在 handler 中间"的实测窗口：结算没发生，但 entered 事实已经落盘，
恢复侧因此不能把这笔当"没跑过"退回去。

## 尚未做

- 同样的窗口接进调度恢复（`step_recovery.inspect_step` + 阶段事实合并判定）；
- entered 事实与 `step_recovery.inspect_step` 判定表的合并（调度恢复时一起读）；
- 阶段事实在 UI/审计里的呈现。
