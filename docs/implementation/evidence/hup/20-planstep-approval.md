# AC20：Plan 步骤里的具体工具审批（planstep 产品回合）

日期：2026-11-02。依据 [预算/租约/审批路线决定](../../reviews/2026-11-01-hup-budget-lease-approval-decision.md) §5：
计划批准与**具体操作**批准分离；允许为 Step 建真实、持久的 `planstep` 产品回合，复用
工具审批 / checkpoint / resume；它是原 Step 的产品投影，不是新的作者请求或第二条模型循环。

## 实现

1. **步骤开始**：`AgentService.begin_planstep_turn` 为这一步创建真实 turn/attempt
   （`context.kind = "planstep"`，带 plan/revision/step/binding/task/run 身份），
   `claim_attempt` 拿执行租约；Step 的 `AgentToolContext.turn_id` 从此固定为这条回合。
   拿不到执行槽时返回 `None`，步骤按旧方式执行（不伪造产品回合）。
2. **挂起**：`CoreHarness` 返回 `pending` 时，`persist_planstep_suspension` 把 pending（含服务端
   preview）与 `_core_checkpoint` 写进该回合（同一事务），run 快照补 `planstep_turn_id` /
   `pending_interaction`；计划暂停。
3. **审批 UI**：沿用现有 Timeline 的具体审批卡（planstep 回合出现在会话里，带工具/目标/预览）；
   不新增第二套审批组件。`PlanPanel` 只显示步骤状态 `suspended`。
4. **恢复**：普通审批路由 `resolve_interaction` 识别 `planstep` 回合后**不**排普通回合，而是
   `start_plan_execution`；计划驱动 `ApprovedPlanExecutor.resume_suspended` 用同一 checkpoint
   `harness.resume`（带 `approved_interactions`），写入走同一网关/operation journal，随后
   `_finish_step` 产物/验收/finalize，并关闭 planstep 回合。
5. **调度隔离**：`list_queued_attempts` 排除 `planstep` 回合，普通的 Agent 排程/admission
   永远不会领它；执行权只在计划驱动一侧。
6. **拒绝**：决定写回 interaction（`declined_interactions`），恢复时工具拿到拒绝结果，
   同一笔不会重问；不落盘、无 operation。

## 实现中修掉的真实缺口

| 缺口 | 现象 | 修复 |
| --- | --- | --- |
| 工具派发无预算政策 | 批准后的 `write_file` 在网关被 `budget_refused`（plan 策略只有 `model_requests`） | `_owner_policies` 增加 `dispatches` limit |
| 释放过的派发身份被幂等读回 | 恢复时同一 `tool:{operation_id}` 读到 `released`，拒绝执行 | dispatch identity 带 attempt：同一 attempt 重放不授权，新 attempt 才是新派发 |
| 恢复缺批准绑定 | 工具把批准判成 `approval_revalidation_required` 再次挂起 | `harness.resume` 前注入 `approved_interactions`/`declined_interactions` |
| 恢复 run 版本冲突 | 已存在的 run 用 `expected_version=None` 再存 → `StorageConflict` | `execute_step` 增加 `expected_run_version`，恢复用当前版本 |
| planstep 回合无法关闭 | `pending_json` NOT NULL / attempts 无 `updated_at` | `close_planstep_turn` 按真实列写；attempt 清租约并写 `completed_at` |
| 审批决定丢基线 | 直接写 `{approved:true}` 缺 preview/args 基线 | 用 `resolve_pending_decision` 生成正式决定 |

## 证据

服务层（真实 ControlStore/AgentStore/Harness，scripted Provider）：

```sh
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_hup_planstep_approval.py
# 3 passed
```

- `test_an_approved_step_tool_runs_once_then_the_step_settles`：ask 模式挂起 → 批准前磁盘无文件 →
  批准 → 同一 checkpoint 恢复 → 写入内容正确（一次）→ 步骤 accepted、产物可读、计划 completed、
  planstep 回合 succeeded。
- `test_a_rejected_step_tool_never_writes_and_is_not_reasked`：拒绝 → 无文件、零 operation、
  interaction 保持 `resolved/false`、同一笔不再问。
- `test_auto_mode_executes_without_a_step_approval_card`：auto 会话直接执行、无 pending 卡、
  计划 completed（Auto 与 ask 的差别来自会话授权，不是计划批准）。

浏览器（隔离后端 + tool-plan stub Provider，真实网关/审批/恢复）：

```sh
STORYIDE_PYTHON=$PWD/.venv/bin/python npm --prefix frontend run test:browser -- plan-step-approval.spec.ts
# 1 passed (16.8s)
```

`frontend/browser-tests/plan-step-approval.spec.ts`：计划步骤挂起 → Timeline 卡显示 `write_file`
目标/预览 → 批准前 vault 无文件 → 点「批准」→ 计划 completed、文件内容正确、步骤 accepted 有产物、
审批卡消失。截图：`visual/plan-step-approval-1600.png`。

聚焦回归：

```sh
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard \
  tests/test_hup_plan_execution.py tests/test_hup_planstep_approval.py tests/test_hup_plan_retry.py \
  tests/test_hup_plan_contracts.py tests/test_hup_plan_recovery.py tests/test_hup_plan_events.py \
  tests/test_hup_plan_draft.py tests/test_hup_plan_mcp.py tests/test_hup_tool_metering.py \
  tests/test_h50_plan_http.py tests/test_h50_plan_service.py tests/test_h50_plan_dispatch.py \
  tests/test_h50_plan_executor.py
# 60 passed

# 广域（agent_runtime + 宿主套件）
# 1501 passed / 4 已知基线失败 / 1 skipped
```

## 边界

- planstep 回合是**产品投影**：它不接普通作者消息、不被普通 Agent 排程领取；计划驱动仍是唯一执行者。
- 工具仍按会话授权模式（ask/auto/full）走原有网关；计划批准不会升级或替代具体批准。
- `planstep` 回合会出现在会话里作为具体审批卡的载体；`PlanPanel` 不重复渲染同一张卡。
- 真实 Provider 质量与平台安装不在本项内；证据全部来自本机 stub/scripted Provider。
