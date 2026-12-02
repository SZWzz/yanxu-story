# H50-14（AC52 删除半边）：项目删除连带清理控制面事实

## 发现（先 RED）

`backend/agent_database.py::delete_agent_project_rows` 只删**名字以 `agent_`/`agent_v2_` 开头且带
`project_id` 列**的表；而 Harness 控制面（`plan_records`/`tasks`/`plan_bindings`/`plan_outbox`/
`plan_acceptances`/`reservations`/`runs`/`events`）与宿主自己的 `step_context_manifests` 用的是
`namespace`。结果：

```
删项目前 plan_records(namespace='alpha') = 1
删项目后 plan_records(namespace='alpha') = 1   ← 残留，也是跨项目隔离漏洞
```

## 修复

前缀循环之后再扫一遍"没有 agent 前缀但带 `namespace` 列"的表，按 `namespace = <project_id>` 删除，
计数以 `table(namespace)` 形式并入返回的 `deleted_rows`（保留旧键不变，旧断言不受影响）。
外键检查与 `quick_check` 仍在提交前执行。

## 用例

`tests/test_h50_control_delete.py`（1 passed）：

- 建计划 + 写一条 `step_context_manifests`；
- `delete_agent_project_rows(db, "alpha")` 之后 `plan_records` 与 `step_context_manifests` 都归零。

回归：`test_h50_control_delete.py` + 备份/恢复门 = **38 passed**（vaultguard 报告未触碰真实 vault）。

## 孤儿行（第二片）

控制面里有 9 张表**没有** `namespace` 列（`runs`/`events`/`task_claims`/`claim_counters`/`budgets`/
`typed_budget_coverage`/`leases`/`inbox_counters`/`sqlite_sequence`）。删除时先在 `tasks` 上取出该
namespace 的 `task_id`/`run_id`，再按 id 清 `runs`、`events`、`task_claims`、`claim_counters`
（计数键为 `table(orphan)`）。

用例 `test_deleting_a_project_also_clears_runs_claims_and_counters`（真实 claim + run）：
删除前 `tasks/runs/task_claims/claim_counters` 各 ≥1，删除后 `tasks/runs/task_claims/claim_counters/plan_records` 全 0。

文件内合计 **2 passed**。

## 无 namespace 列的其余控制表（第三片）

| 表 | 键 | 清理方式 |
| --- | --- | --- |
| `budgets` | `task_id` / `root_task_id` | 按本次删掉的 task id |
| `inbox_counters` | `task_id` | 同上 |
| `typed_budget_coverage` | `owner_namespace` | 按 `= project_id` |
| `leases` | `resource`（`run:<id>`/`task:<id>`） | 按 id 子串 `LIKE` |
| `runs` / `events` | `run_id` | 按本次删掉的 run id |
| `task_claims` / `claim_counters` | `task_id` | 按本次删掉的 task id |

用例断言（真实 claim + run 场景）：删除后 `tasks`/`runs`/`task_claims`/`claim_counters`/`plan_records`
全 0，且 `inbox_counters` 为空、`typed_budget_coverage(owner_namespace='alpha')` 为空、
`budgets(task_id=…)` 为空、`leases(resource LIKE %task_id%)` 为空。

## 宿主表（第四片）

`dispatch_phase_facts` 没有 `namespace` 列、键是 `reservation_id`，因此不在命名空间扫描内：
按"账上还有没有这笔预留"判孤儿（`DELETE … WHERE reservation_id NOT IN (SELECT reservation_id FROM budgets)`）。
`step_context_manifests` 有 `namespace`，已由命名空间扫描覆盖。

用例断言：真实 claim+run 场景额外写入一条阶段事实，删除后 `dispatch_phase_facts` 计数为 0。

## 尚未做

- `sqlite_sequence` 的高水位不可回收（SQLite 语义，非残留行）；
- 删除日志（journal）各阶段的控制面计数投影（现在只在 `deleted_rows` 里带 `(namespace)` 键）。
