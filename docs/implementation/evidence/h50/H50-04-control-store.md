# H50-04 控制库与原子准入（同一 `agent.sqlite3`）

决定见 [ADR](../../architecture/adr-h50-host-control-store.md)。实现：
`backend/agent_control_store.py`；用例：`tests/test_h50_control_store.py`（18 passed）。
全部在临时 vault 上跑，未读真实库。

## 做法

- 打开发行物公开的 `yanxu_harness.tasks.SqliteControlStore`，路径取
  `StoryStateStore.agent_db_path`（项目唯一数据目录），**不是**第二个 `control.db`。
- 关闭态（默认）：**不打开任何 store**，连只读探针都不开，避免顺手建表/迁移；
  `require_orchestration()` / `require_typed_budgets()` 抛 `ControlStoreDisabled`
  （`code="control_store_disabled"`）。
- 打开态：`enable_orchestration` / `enable_typed_budgets` 显式开启；
  `control_schema_version` 只读报告，未知版本（实测 `9999`）→ `open_failed:VersionRefused`，
  拒绝路径一个字节都不改写。
- `inspect(path)`：`mode=ro` 预检，**不建库、不建表、不改字节**。

## 观测到的合同（都写成了断言）

| 事实 | node | 观测 |
| --- | --- | --- |
| 一次准入 = Task + INITIAL + binding + claim/fence + `step_admitted` outbox 同事务 | `test_a_successful_admission_is_one_atomic_set_of_control_facts` | 四张表各 +1；`tasks.status='running'`；outbox 最新一条是 `step_admitted` |
| 每个写点失败都整体回滚（用触发器注入，不改包内实现） | `test_each_admission_write_point_rolls_back_the_whole_admission`（参数化 4 张表） | 失败后四表计数与准入前完全一致，步骤仍可领 |
| 同一步第二次 claim 被拒且零新增行 | `test_a_second_claim_of_the_same_step_is_refused_without_extra_rows` | `PlanRefused: step binding was claimed by a different request` |
| **真实子进程**领不到已领走的步 | `test_another_process_cannot_claim_a_step_that_is_already_claimed` | 子进程输出 `claimed=false, refusal=PlanRefused`；`tasks` 仍为 1 |
| 过期租约只能由**原 request** 用当前 control_version 续领，fence 递增 | `test_an_expired_lease_is_reclaimed_only_by_the_same_request_with_a_higher_fence` | fence 1 → 2，task_id 不变；换 request_id 被拒 |
| request 幂等：同键同内容可重放，同键异内容被拒且不改已存定义 | `test_the_same_request_id_with_a_different_payload_is_refused` | 同内容第二次 control_version 不变；异内容抛错，标题未变 |
| ready 分页不饿死后面的计划 | `test_ready_pagination_does_not_starve_later_plans` | `limit=1` 游标翻页看到全部 3 个 plan |
| 普通领取入口拿不到 Plan-bound Task | `test_the_ordinary_host_claim_path_cannot_take_a_plan_task` | `AgentStore.claim_attempt(plan_task_id)` 返回 `None`，控制行 `running` 不变 |
| 只读不建表 | `test_a_read_only_open_never_creates_the_control_schema` | 两种缺失形状（无 harness schema / 只有 harness schema）分别拒绝；表集合不变 |
| 预检不建库、不改字节 | `test_the_preflight_is_read_only_and_creates_no_database` | sha256 前后一致；不存在的路径不会被创建 |
| 重复打开幂等 | `test_reopening_the_control_store_is_idempotent_and_keeps_one_schema_row` | 连开 3 次后 `control_meta` 只有一行 `('1')` |
| 未知控制 schema 版本拒绝且不改写 | `test_a_control_schema_from_a_newer_build_is_refused_not_migrated` | reason `open_failed:VersionRefused`，版本仍 `9999` |
| 项目备份/恢复带着控制事实 | `test_the_project_backup_carries_the_control_tables` | 恢复后 `tasks/plan_records/plan_bindings/inputs` 均为 1，`plan_outbox ≥ 4` |

## 顺带发现并修掉的既有缺陷（暴露点在恢复路径）

打开控制库会把 `agent.sqlite3` 的 `journal_mode` 从 `delete` 切成 **WAL**。此后
`restore_story_backup` 把备份镜像（只有主文件，无 `-wal`/`-shm`）恢复成新副本时，
`agent_database.ensure_agent_database` 的**只读**连接会报
`sqlite3.OperationalError: unable to open database file` ——
WAL 库缺少旁文件时只读打开必然失败（本机独立复现：把 WAL 库复制到空目录后
`mode=ro` 打开即报同一错误）。

修法：`backend/story_backup.py#_make_restored_agent_database_self_contained`
在恢复副本落盘后把它收敛成自包含的 `journal_mode=DELETE`（恢复的是一份新副本，
应用下次打开时按需要再切回 WAL）。回归：

```sh
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard \
  tests/test_backup_restore_gates.py tests/test_project_backup_service.py tests/test_review_backup.py
# 48 passed
```

## 仍未做（H50-04 剩余 / 后续任务）

- `retry_step` 显式重建 binding（H50-11 的 rejected retry）没有端到端用例；
- outbox 投递/失败重投（`deliver_plan_outbox`/`fail_plan_outbox`）留给 H50-12；
- 每个写点注入失败只覆盖了 admission 的 4 张表，`task_outbox`/`children` 未逐个注入；
- 控制库**尚未**接进执行路径：`CoreHarness` 还不读 Plan binding、不 reserve typed 预算、
  不做 execution-binding guard（H50-06–08）。
