# H50-12（AC45/48）：崩溃窗口的判定表

实现：`backend/agent_runtime/step_recovery.py::inspect_step`（**只读**，不改状态、不派发）。
用例：`tests/test_h50_step_recovery.py` **1 passed**（真实控制库 + 真实 claim/run/Task/验收）。

| run | Task | 验收 | 动作 |
| --- | --- | --- | --- |
| 无 | 任意 | 任意 | `dispatch` |
| 有，非 `completed` | 任意 | 任意 | `wait`（在飞/未知，**不能重发**） |
| 有，`completed` | 非终态 | 任意 | `settle_task` |
| 有，`completed` | `completed` | 无 | `accept` |
| 有，`completed` | `completed` | 有 | `done` |

用例沿同一条绑定走完 `dispatch → wait → settle_task → accept → done`，其中 `wait` 一步把
`run.status="running"` 写进去再判——这正是"实际 Provider 已调用、结果未提交"的窗口。

## 两个真实子进程窗口（第二片）

| 窗口 | 子进程做的事 | 父进程判定 |
| --- | --- | --- |
| handler 中间被杀 | 记录 `handler_entered` 后 `os._exit(9)` | 阶段事实可读 → `settle_entered_as_unknown`（`used` 仍 1）（`tests/test_h50_entered_crash.py`） |
| run 已提交、Task 未结算 | 写 `runs(state.status=completed)` 后 `os._exit(9)` | `inspect_step` → `settle_task`（**不重发**）（`tests/test_h50_run_commit_crash.py`） |

两者都断言子进程退出码为 9，确保"崩溃"是真的发生，而不是子进程正常退出后我们假装它崩了。

## 尚未做

- 把判定表接进调度（现在是纯函数 + 用例）；
- 真实进程退出（子进程杀在写 run 与写 Task 之间）的端到端；
- `unknown` 结果（provider 超时）与判定表的组合：目前 `unknown` 会被判成 `wait`，需要显式的
  "unknown 占额并等待人工/超时"策略。
