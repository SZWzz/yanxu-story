# H50-11（第一片）：批准的计划步骤 → 原子 claim

实现：`backend/agent_runtime/plan_dispatch.py`（`find_ready_candidate` / `claim_ready_step`）。
用例：`tests/test_h50_plan_dispatch.py` **2 passed**（真实控制库 + 真实冻结部署）。

## 两个实测前提

1. **批准不建绑定**：H50-10 批准后 `read_plan_bindings` 仍是 0 条
   （`test_approval_alone_creates_no_binding`）。所以"批准 → 可执行"之间必须有一次
   `claim_plan_step_with_execution_binding`（绑定 + Task + INITIAL + claim + fence 同事务）。
2. **引用必须是运行中部署的版本**：envelope 里写死旧 `workspace_ref` 会被 resolver 以
   `reference_drift: ... workspace_ref` 拒绝。resolver 实际只比
   `profile_ref.version` vs 宿主 `profile_version`（默认 `"1"`）和
   `workspace_ref.version` vs 实时 `workspace_version`——**比版本，不比指纹**；所以宿主在候选成形时
   用实时事实盖章，而不是 claim 时按现状回填（后者会抹掉漂移检测）。

## 合同

| 合同 | 观测 |
| --- | --- |
| ready 候选分页查找 | `find_ready_candidate`（`page.candidates` / `next_cursor`，有页数上限） |
| 一次 claim 生成 Task + 绑定 + fence | `claim.task`/`claim.claim` 非空、`claim.binding.plan_id == plan_id`、`read_plan_bindings` 变 1 条 |
| 同一租约期内第二个 holder 拿不到 | 第二次 claim 抛 `PlanRefused`（`test_a_ready_step_claims_atomically_with_a_binding_and_a_fence`） |
| 未 ready 的步骤直接拒 | `PlanRefused("step_not_ready")` |

## 尚未做

- 执行：把 claim 交给 runner（Step context manifest 在**请求前**提交、预算 reservation、派发）；
- 验收：`EvidenceSnapshot`/`AcceptanceCoordinator`/`VerifierRegistry` 与 accepted 产物；
- outbox/重投、跨进程窗口、replan/retry 不刷新额度（H50-12）；
- 取消/暂停计划时对在飞 Task 的传播。

## 依赖链实测（为什么下一步必须是"执行一步"，不能直接验收）

探针 `/tmp/h50/probe_accept.py`：claim 之后直接调
`AcceptanceCoordinator.accept_step(namespace, plan_id, step_id, request_id=..., principal=...)`：

```
PlanRefused: bound Task is missing, mismatched, or not completed
```

即：

1. `claim_plan_step_with_execution_binding` 产出的是 **Task + 绑定 + fence**（`claim.task` / `claim.claim`，
   `claim.claim` 有 `task_id`/`attempt_id`/`holder`/`fencing_token`），Task 还没跑；
2. 验收要求绑定的 Task **completed** 且能读到对应 run（`EvidenceSnapshot` 需要 run_id/run_version）；
3. 所以顺序只能是：claim → 执行（Step context manifest 已发布 + 预算 reservation + 模型/工具派发 + run 记录）
   → 验收 → 产物。

这条链说明 H50-11 的剩余部分是一个**执行单元**（不是可以再切的小片）：需要把
`StepManifestLog`、`TypedDispatchMeter`、`CoreHarness` 与 Task/run 记录接在同一次调度里，
再让 `AcceptanceCoordinator` 消费该 run 的证据。

## 第二条依赖实测：绑定结算也需要 run 事实

探针（已删除的实验代码，结论保留）：取消流程
`request_plan_cancel → claim_plan_cancellation → save_task(CANCELLED) → finalize_plan_cancellation`
在最后一步被拒：

```
PlanRefused: Plan still has active Step bindings before cancelled
```

要消掉"active binding"，必须 `settle_plan_binding(QuiescenceProof(...))`，而
`QuiescenceProof(namespace, plan_id, revision, step_id, binding_id, task_id, run_id, run_status,
run_version, source_snapshot_digest, ...)` 要求 **run 事实**（`run_id`/`run_status`/`run_version`）。

所以验收（`AcceptanceCoordinator` 要求 Task completed + run）与结算（`QuiescenceProof` 要 run）都指向
同一个缺口：**步骤必须真的跑过一次并留下 run 记录**。这条执行单元是 H50-11/12 剩余部分的唯一入口。

顺带实测的两条任务状态机约束：

- `running → cancelled` 的 reason 只接受 `cancellation_settled`（写 `plan_cancelled` 会被 `ContractError` 拒）；
- `claim` 会推进计划的 `control_version`，取消/结算必须重新读当前版本，不能用批准时的版本。
