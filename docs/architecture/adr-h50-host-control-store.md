# ADR：宿主控制存储（H50-03）

- 状态：**已接受（实施中）**。日期：2026-10-30。范围：H50-03–14。
- 方案：[Harness 0.5.0a1 接入方案](../superpowers/plans/2026-10-30-harness-0.5.0a1-adoption-deepseek-plan.md) §3。
- 可运行证据：`scripts/h50_port_capability_probe.py`（16 条断言，全 PASS）、
  `tests/test_h50_control_capability.py`。

## 1. 问题

0.5.0a1 的 Plan/执行绑定/typed 预算是**可选 port**：`OrchestrationStore`（27 方法）、
`ExecutionBindingStore`（2）、`TypedBudgetStore`（15）、`CoordinationStore`（17）。
宿主现在自己拥有 `agent.sqlite3`（`agent_v2_*` 表）、turn/attempt、operation 账本与子任务调度，
没有 `DefaultHarness`/`LocalWorker` 那套装配。方案要求 Plan admission 的
binding/Task/INITIAL/claim/fence/outbox 在**同一 connection/transaction** 提交，
不允许再开一个 `control.db` 镜像任务，也不允许并排启动第二套执行器抢同一执行。

## 2. 决定

**用发行物公开的 `yanxu_harness.tasks.SqliteControlStore`，指向项目自己的 `agent.sqlite3`，
执行仍走现有 `CoreHarness`。**

```text
agent.sqlite3（单文件，两个连接）
├── agent_v2_* / agent_profiles        宿主产品权威（现有 AgentStore，未改语义）
└── runs/leases/events                 包的运行与围栏表（CoreHarness 之外不另起 worker）
    tasks/inputs/children               execution Task / INITIAL 输入 / 子任务控制
    plan_*                              Plan 定义/revision/批准/绑定/验收/outbox/事件
    budget_*                            typed 预算 policy/reservation/usage
```

理由：

1. **原子性来自包的实现本身**：`SqliteControlStore` 继承 `SqlitePersistence`，
   orchestration / typed-budget 都是它的 mixin，Plan admission 与 Task/INITIAL/claim/outbox
   写在同一个 `BEGIN IMMEDIATE` 里 —— 这正是方案 §3.1 要求的"同一 connection/transaction"。
   自己重写 27 个方法只会得到一个更弱的副本。
2. **不复制私有实现**：`SqliteControlStore`、`SqlitePersistence`、`BudgetPolicySnapshot`、
   `PlanDefinition`、`AcceptanceCoordinator`、`ExecutionBindingGuard` 等都是 `__init__`/`__all__`
   里公开的名字（探针逐条核对可调用），宿主只是**实例化并使用**它们。
3. **单一权威**：宿主不再建第二套 Task 表；`tasks` 就是 execution Task，产品批次仍是
   `agent_v2_task_batches`（作者组织语义），两者用 `run_id`/`task_id` 关联，不互写可写状态。
4. **同一文件不等于同一事务**：宿主 `agent_v2_*` 行与包控制行是**两个连接**上的两次提交，
   方案 §3.5 允许把它标成 bracketed 非原子关系；控制面内部仍然是一个事务。

被否决的选项：

| 选项 | 否决理由 |
| --- | --- |
| 新建 `control.db` 作第二权威 | 方案 §3.1 明令禁止；恢复/备份会分裂成两套真相 |
| 重新实现 `OrchestrationStore` 27 个方法 | 只能复制私有语义，且无法证明与上游一致 |
| 并排启动 `LocalWorker`/`DefaultHarness` | 与宿主执行槽抢同一任务，出现双执行 |
| 只在 UI 层做"计划卡片" | 不构成控制事实，AC41–44 无法通过 |

## 3. owner 与身份映射

| 对象 | 身份 | 唯一 owner | 备注 |
| --- | --- | --- | --- |
| namespace | 服务端 `project_id` 的一一映射（`PlanDefinition.namespace`） | 宿主 | 不取模型参数/远端 MCP 标签 |
| 产品任务/批次 | `agent_v2_task_batches` / `agent_v2_tasks`（作者组织与汇总） | 宿主 `AgentStore` | **不是** execution Task，不参与批准/调度裁量 |
| execution Task | 包的 `tasks.task_id`（普通根回合、一个 child_run、或一个 Plan step binding） | `SqliteControlStore` | 恢复沿用同一 task_id；业务 retry 建新 task |
| Run / attempt | 宿主 `agent_v2_turns`/`agent_v2_attempts` + 包 `runs`/`leases` 围栏 | 宿主（产品）/ 包（控制） | Task 不另启同一 Run；child 恢复不刷新预算 |
| Plan / revision / Step binding | `plan_records` + `plan_revisions` + `plan_bindings` | `SqliteControlStore` | 引用 Task/Run，不复制其可写状态 |
| operation / interaction | 宿主 `agent_v2_operations` / `agent_v2_interactions` | 宿主账本 | Plan 批准与工具具体审批是两种事实 |
| request / reservation / manifest | `budget_reservations`、`plan_outbox`、`StepContextManifest` | `SqliteControlStore` + Step assembler | receipt 重放不构造新 dispatch |

## 4. 事务边界

| 写点 | 事务 | 说明 |
| --- | --- | --- |
| Plan 草案/待审/批准/撤销/暂停/重规划 | 控制库单事务 | `decide_plan_approval` 绑定当前 revision + `definition_digest` + `execution_envelope_digest` |
| Step admission（binding + Task + INITIAL + claim + fence + 计数 + outbox） | 控制库**同一**事务 | `claim_plan_step_with_execution_binding`；任一写点失败全部 rollback |
| typed 预算预留/结算 | 控制库同一事务 | 一个 reservation 多 owner coverage |
| 宿主 turn/attempt/operation/transcript | 宿主 `AgentStore` 自己的事务 | 与控制库**跨连接**，标 bracketed 非原子 |
| 网络/模型/resolver/verifier I/O | 事务外 | 任何慢操作都不进写事务 |

## 5. 能力开关与拒绝语义

新能力**默认关闭**（每个项目显式开启）。探针实测出的两条拒绝语义：

| 检查 | 关闭态行为 |
| --- | --- |
| `require_orchestration(store)` | `PlanRefused(reason_code="store_unsupported")` |
| `require_execution_bindings(store)` | **只**看方法在不在 → 关闭态也返回 store（不拒绝） |
| `read_ready_steps` / `read_plan_execution_binding_for_task` | `PlanRefused` |
| `put_budget_policy` 等 typed 预算方法 | `ContractError`（schema 未启用） |

因此宿主闸门**不能**只调 `require_execution_bindings`：必须同时检查
`store.orchestration_enabled is True`（并实际调用一次只读控制方法）才宣称可用。
这就是方案 §3.3 说的"不能靠 protocol isinstance 或空方法返回宣称可用"。

## 6. Core hook 与耐久提交的对应

| 包内 hook / 装配职责 | 宿主落点 | 已有事实 |
| --- | --- | --- |
| RequestPrepared / manifest 提交 | 宿主 `ContextController` + Step 投影（H50-09） | 现有 `agent_v2_context_preparations`；manifest 需新增 |
| Task claim 检查 | 执行槽领取前的 `claim_task`/fence 校验 | 现有 lease/attempt + 包 `leases` |
| 主/辅助请求预算 | `reserve_dispatch`/`settle_dispatch` → typed budget adapter（H50-08） | 现有 `agent_v2_root_budgets`/`charge_child_request` 迁移（H50-07） |
| 执行绑定 guard | `before_model_dispatch`/`before_tool_dispatch`（H50-06） | 现有 `dispatch_guard` + MCP grant 检查 |
| 状态/事件落库 | `state_sink` → 宿主 event projection | 现有 `agent_v2_events`/`EventProjector` |

## 7. 版本与迁移

- 包内 schema 版本各自独立：Plan definition schema 1、Plan control schema 3、
  typed budget schema 2、Core execution snapshot schema 5。
- 宿主 `agent_v2_schema_meta` 继续用**自己的**增量版本；`SqliteControlStore` 的
  `control_schema_version`/harness schema 由包自己登记，两者不互相改写。
- 只读打开不建表：`SqliteControlStore(read_only=True)` 在缺控制 schema 时抛
  `ContractError`（H50-04 用例会钉住"只读不建库"）。
- 备份/恢复/删除（H50-14）必须把 `plan_*`/`tasks`/`budget_*`/`plan_outbox` 一起纳入。

## 8. 实施状态（写于 H50-03 结束时）

| 任务 | 状态 |
| --- | --- |
| H50-03 ADR、身份映射、port 映射、可运行探针 | **完成**（本文件 + `scripts/h50_port_capability_probe.py` + `tests/test_h50_control_capability.py`） |
| H50-04 控制库装配/原子准入/迁移/并发 claim | 进行中：`backend/agent_control_store.py` 打开同一文件、能力闸门、只读 preflight |
| H50-05 扩展装配与部署生命周期 | 未实施 |
| H50-06 执行绑定与撤权派发门 | 未实施 |
| H50-07/08 唯一 typed 预算 + 真实派发计量 | 未实施 |
| H50-09 Step source/context/manifest | 未实施 |
| H50-10/11 Plan 候选/批准/验收/产物 | 未实施 |
| H50-12/13 跨进程故障与界面 | 未实施 |
| H50-14 生命周期与最终验收 | 未实施 |

未实施项不是"已通过"：M1（H50-00–02）已完成，M2 仍未闭环。

## 9. HUP-03 生产装配挂载表（2026-11-01）

§8 的“未实施”是 2026-10-30 的历史状态，不代表今天。以下是**本文件更新时**的真实构造者与调用者
（`scripts/docs_anchor_check.py` 可核对符号存在；调用关系由 `tests/test_h50_*.py` 与本轮新增合同钉住）。

| 对象 | 唯一 owner | 生产构造者 | 生产调用者 | 现状 |
| --- | --- | --- | --- | --- |
| 普通回合（ordinary turn） | `AgentService` + `AgentStore` | `backend/agent_service.py#AgentService`（`_task_host = AgentTaskHost()`） | `backend/http/routers/agent.py` | 已运行 |
| 产品任务批次 | `agent_v2_task_batches` | `AgentStore` | `AgentService` / 左栏会话目录 | 已运行，**不是** execution Task |
| 控制库句柄 | 项目自己的 `agent.sqlite3` | `AgentControlStore(story, enable_orchestration=…)` | `backend/http/routers/agent_plans.py#_control` | 每请求开关一次 |
| Plan / revision / 批准 | `agent_plan_service.py#AgentPlanService` | `_service(control, project_id)` | `plan_routes`（10 条控制端点 + 能力读） | 控制面已通；候选生成/执行未接 |
| execution Task / Run / claim / fence | `SqliteControlStore` | 同上 | `backend/agent_runtime/plan_dispatch.py`（**目前无生产调用者**） | 缺口 |
| Step 渲染 / 执行 | `step_execution.py#execute_step` | 无 | 无 | 缺口（HUP-04–07） |
| typed 预算 / guard | `dispatch_metering.py#TypedDispatchMeter`、`execution_binding.py#HostExecutionBindingGuard` | 仅测试 | 无 | 缺口（HUP-04/15） |
| 能力事实 | `agent_plan_capability.py#describe_plan_capability` | 路由 `_capability()` | `GET /api/projects/{id}/agent/plans/capability` | 本轮接入 |

**driver 调用点**（HUP-04 起必须逐条落到这里，不允许第二执行链）：

| 时机 | 唯一入口 | 当前状态 |
| --- | --- | --- |
| 作者批准后唤醒执行 | `AgentPlanService.decide_approval` 返回后由路由/服务调度 | 未接（批准只改控制事实） |
| 正常退出/回合结束 | `AgentTaskHost` 完成后回写 Task | 未接 Plan |
| 服务启动恢复 | `main` lifespan → 恢复 driver | 未接 |
| 暂停/撤销 | `pause_plan`/`revoke_plan_approval` 先落持久事实 | 控制面已通，执行侧未读 |
| 关闭服务 | `AgentTaskHost` 停止 + `AgentControlStore.close` | 进程内 tasks 只管理生命周期，不授予跨进程执行权 |

## 10. 能力状态机（HUP-03）

`backend/agent_plan_capability.py` 是唯一判定：

```text
config.storage.agent_plans_enabled = false            -> reason=disabled            (200 能力事实 / 409 控制面)
项目没有 agent.sqlite3                                 -> reason=database_missing
有库但 control_meta 没有版本                           -> reason=schema_missing
版本不在包 SUPPORTED_CONTROL_SCHEMA_VERSIONS 内         -> reason=schema_unsupported
以上都通过                                             -> available=true
```

- 能力读端点 `GET …/plans/capability` **只读**：不打开写连接、不建表、不迁移；关闭态下项目的
  `agent.sqlite3` 不会出现 `plan_*` / `budget_*` 表（`tests/test_hup_plan_contracts.py` 钉住）。
- 控制端点仍以 409 `plan_capability_disabled` 拒绝，并带 `reason` 机器码；普通会话/时间线在关闭态
  照常工作（同一测试内验证）。
- 项目级显式开启的入口与 UI 在 HUP-08 接入；在那之前，能力开关是部署级
  `config.storage.agent_plans_enabled`，默认关闭，不因读一次能力而迁移数据。
