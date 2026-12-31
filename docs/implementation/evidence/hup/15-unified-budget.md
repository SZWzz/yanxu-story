# HUP-15 / AC31–AC32：统一预算权威（路线 A 收紧版）

日期：2026-11-02。依据：[`2026-11-01-hup-budget-lease-approval-decision.md`](../../reviews/2026-11-01-hup-budget-lease-approval-decision.md)
的路线 A 收紧版——typed 预算是**宿主基础能力**，Plan 产品开关独立；同一 `agent.sqlite3`
上增量开通，不新增预算数据库、不要求包外新端口。

本文件记录 AC31/32 的收口证据。此前的迁移尝试（`typed_root_budget.py` + 异步 `_prepare_claimed_run`）
曾因 1M CJK 重启节点的 lease 失效整体回退；本轮先修租约生命周期，再按类接回，全部节点保持可运行。

## 1. Schema 与能力分离（AC31）

`tests/test_hup_budget_schema.py`（3 passed）：

| 节点 | 断言 |
| --- | --- |
| `test_typed_budgets_work_without_enabling_plan_control` | typed-only 打开成功；`plan_*` 表不存在 |
| `test_typed_only_schema_is_not_a_plan_capability` | `describe_plan_capability` 仍报 `schema_missing` / `project_not_enabled` |
| `test_read_only_inspect_creates_nothing` | `AgentControlStore.inspect` 零写入 |

实现要点：

- `backend/agent_control_store.py#_open`：`enable_orchestration` 与 `enable_typed_budgets`
  分别开关，任一为真即打开库；只有 `require_orchestration` 才拒绝。能力原因新增
  `typed_budgets_only`。
- `backend/agent_runtime/shared_budget.py#required_budget_scopes`：只有 orchestration
  开启时才读 Plan 绑定，Plan 关闭的项目不会因预算读控制事实。
- 只读 `inspect` 只读 `sqlite_master`，不建表、不迁移。

## 2. 租约生命周期（迁移前提）

`tests/test_hup_lease_lifecycle.py`（1 passed）+ 原 1M 节点：

```bash
.venv/bin/python -m pytest -q tests/test_hup_lease_lifecycle.py \
  tests/agent_runtime/test_core_service_flow.py::test_one_million_cjk_context_crosses_archive_approval_restart_and_real_payload_builder
# 2 passed
```

- `backend/agent_service_lifecycle.py#_run_turn`：heartbeat 在 claim 之后、`_prepare_claimed_run`
  之前启动；准备阶段可 await；准备失败停 heartbeat；早期 heartbeat 复用进
  `_StreamPhaseState`；heartbeat 失效时 `token.cancel()`。
- 心跳租约窗口 `lease_seconds=max(30.0, interval * 4)`：长同步工作（1M 上下文）期间
  仍覆盖整个已领取生命周期。
- 回归起点：迁移期该节点报 `AgentConflict: agent turn lease is no longer active`
  （`tool_exposure_persist_failed`），不是测试放宽，而是生命周期真实缺口。

## 3. typed 根账是唯一权威（AC31/32）

`backend/agent_runtime/typed_budget.py`：

- `TypedBudgetLedger`：`ensure_root` / `reserve`（`model_requests` 与 `dispatches`
  两个 unit）/ `settle`（settled / released / unknown）/ `find_reserved` / `balance`；
- 句柄由 `AgentService._budget_ledgers` 按项目持有（`AgentControlStore(enable_orchestration=False,
  enable_typed_budgets=True)` + `require_typed_budgets()`），整个进程生命周期内不逐派发 open/close；
- `ToolDispatchMeter`：工具网关的 `dispatches` 适配器，身份由网关的稳定
  `dispatch_identity` 决定，重放不新增派发权。

接入点与对账节点：

| 入口 | 计量 | 证据 |
| --- | --- | --- |
| 普通模型请求 / 摘要 / transport retry | `_RootRequestBudgetGuard`（async，typed） | `tests/test_hup_unified_budget.py::test_a_real_turn_is_charged_on_the_typed_root_ledger`、`…::test_the_typed_limit_refuses_before_the_second_provider_call` |
| 普通工具派发 | `context.dispatch_meter = ToolDispatchMeter` | `…::test_an_ordinary_tool_dispatch_is_metered_on_the_same_ledger`（used 1，模型 2） |
| 语义路由 / ModelDecision | `DecisionModelSemanticRouter.bind_budget_guard` | `tests/test_hup_decision_budget.py`（2 passed）：一次决策真实请求 = 根账 1；额度用尽时零 HTTP 请求、`decision_budget_exhausted` |
| 子任务划拨 | `grant_reserver` / `grant_settler`（typed reservation） | `tests/agent_runtime/test_child_root_budget.py`（13 passed，余额改读 typed） |
| Plan 步骤 | 既有 typed `TypedDispatchMeter`（前一轮） | `tests/test_hup_plan_execution.py`、`test_hup_tool_metering.py` |
| 后补收尾（取消 / 范围不可证 / 父取消传播 / 终态补结算） | `_settle_typed_grant` + `_settle_terminal_child_run` 的终态规则 | `tests/test_hup_unified_budget.py::test_a_service_side_cancel_releases_the_typed_child_grant`；`test_child_product_chain.py::test_cancelling_one_child_of_a_batch_leaves_the_other` |

`agent_v2_root_budgets` 不再由生产路径写入：`_ensure_root_budget` 已无调用者，旧的
`reserve_child_grant` / `settle_child_grant` 只作为兼容 API 保留（没有旧预留行时是零操作）。
读取路径与旧库仍可回读，但不再是可写第二权威。

## 4. 子任务在父挂起前被取消：真实唤醒缺口

`tests/agent_runtime/test_child_product_chain.py::test_cancelling_one_child_of_a_batch_leaves_the_other`
在迁移后 2/5 概率卡在 `waiting_user`：作者在孩子刚登记、父任务尚未持久化 pending 时取消，
取消找不到可结算的等待行，只改了孩子状态；兄弟孩子跑完只结算了批里一条，父任务永远不醒。

修复（`backend/agent_service.py#_settle_terminal_children_in_pending`）：父任务挂起、持久化
`child_wait` 之后，立即按**回合的孩子行**补结算所有已终态孩子（挂起前发出的取消也算），
再提醒驱动。连续 6 次整文件运行 11 passed（此前 2/5 失败）。

这是产品缺口而非测试适配：取消/崩溃的任意顺序都不该让父任务停在假等待。同一轮还发现
「终态补结算」把从未派发的取消记成 `settled`：`_settle_terminal_child_run` 与子 runner 的
「领取前已终态」分支现在统一按终态取账——`outcome_unknown` 未知保留、`cancelled` 且
`charged<=0` 释放、其余按实际结清；typed 与旧行同时收。

## 5. 回归

```bash
# 聚焦
.venv/bin/python -m pytest -q tests/test_hup_unified_budget.py tests/test_hup_lease_lifecycle.py \
  tests/test_hup_budget_schema.py tests/test_hup_decision_budget.py
# 4 + 1 + 3 + 2 passed

# 广域（agent_runtime + 相关宿主套件）
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/agent_runtime \
  tests/test_agent_rebuild.py tests/test_agent_workflows.py tests/test_http_agent_router.py \
  tests/test_agent_admission.py tests/test_agent_durability.py tests/test_agent_retry_effects.py \
  tests/test_agent_author_workflow_integration.py tests/test_agent_planning.py \
  tests/test_hup_unified_budget.py tests/test_hup_lease_lifecycle.py \
  tests/test_hup_budget_schema.py tests/test_hup_decision_budget.py
# 1499 passed / 4 failed / 1 skipped（3 分钟）
```

4 个失败与本迁移无关，均为已知基线：

- `tests/test_agent_rebuild.py::test_write_tool_is_deferred_until_author_approval`
- `tests/test_agent_rebuild.py::test_agent_http_contract_accepts_messages_and_rejects_direct_tool_routing`
- `tests/test_agent_workflows.py::test_the_messages_route_carries_the_workflow_onto_the_turn`
- `tests/test_agent_planning.py::test_harness_emits_plan_before_model_events`

它们在迁移前的 `/tmp/hup-typed4-broad.log` 之前首次广域运行即存在，未因本轮改动新增。

## 6. 后续补口：policy CAS 与 token hard limit（H50-AC26/31）

- **policy CAS**：`TypedBudgetLedger.ensure_policy` 以 `expected_policy_digest` 调用生产
  `update_budget_policy`（actor/authorization_ref/reason 固定），版本随上限变化；
  `tests/test_hup_budget_policy_cas.py` 2 passed：更新留下 change 记录、陈旧 CAS 被拒、
  同策略幂等。token 上限单调不降（同一根任务从小窗口模型切回大窗口时不会把已用 1M 的
  上限降到 240k）。
- **token hard limit（AC31）**：只有 Provider 配置同时给出 `context_window`/`max_output_tokens`
  才建 `input_tokens`/`output_tokens` 两个明确单位（`tokens` 在包里是歧义单位），带
  `hard_bound_ref`；每次派发按单次上界预留、按上界保守结算；总量上限 =
  单次上界 × 根请求额度。缺失配置就不建 token 上限（不伪造零），成本上限需要
  `price_version`，本构建没有价格源，因此不建 cost 上限。
  `tests/test_hup_token_budget.py` 4 passed（上界、超额零派发、真实回合对账、缺失配置不上限）。

## 7. 边界

- 真实 Provider 质量不在本项内：全部证据用临时 scripted Provider / 假 HTTP 连接，
  未调用付费 Provider、作者 MCP 或真实 vault。
- `agent_v2_root_budgets` 仍作为兼容/只读投影保留；没有做旧库到 typed 的批量迁移，
  因为租约回归修复后无需热切，旧行在回读时不被当作第二权威。
- AC20（Plan 步骤内的具体工具审批）是下一项，见决定文件 §5；本文件不声称它已完成。
