# H50-11/12：run 记录 → 任务终态 → 验收 / 结算 → 计划终结

实现：`backend/agent_runtime/step_run.py`（`record_run` / `complete_task` / `settle_after_run`）。
用例：`tests/test_h50_step_run.py` **2 passed**（真实控制库 + 真实 claim）。

## 正常路径（AC41/42/43 的控制事实部分）

`claim → record_run → complete_task → AcceptanceCoordinator.accept_step → 下一步成为 ready`

| 合同 | 观测 |
| --- | --- |
| run 快照必须自报身份 | `state` 需含 `run_id` / `namespace` / `session_id` / `status="completed"`，否则 `PlanRefused: run_not_completed` |
| Task 必须 completed 且 run_id 与绑定一致 | 实测 `claim` 已把 `task.run_id == binding.run_id`（`plan-run-783e…`） |
| 运行→完成的原因码 | 只接受 `work_completed`（写 `run_completed` 会被 `ContractError` 拒） |
| 证据必须带引用 | `evidence_refs=()` → `INCONCLUSIVE/evidence_missing`；给 `artifact:outline` 才会进 verifier |
| verifier 调用约定 | `verifier(criterion, evidence)`（两个位置参数）；抛错即 `INCONCLUSIVE/verifier_error` |
| 验收后计划前进 | `read_plan_acceptances` 1 条 accepted，`read_ready_steps` 出现 `outline` |

## 取消路径（H50-12，AC46 的一部分）

`request_plan_cancel → claim_plan_cancellation → Task 终态 → settle_plan_binding → finalize_plan_cancellation → cancelled`

| 合同 | 观测 |
| --- | --- |
| 结算**只在** replan/cancel 期间有效 | 正常路径调 `settle_plan_binding` 被拒：`binding settlement is only valid during replan/cancel` |
| `QuiescenceProof` 需要 run 事实 | `run_id`/`run_status`/`run_version`/`source_snapshot_digest`，缺一不可 |
| 每个控制动作都推进 control_version | 取消后是 6，结算/终结前必须重读，否则 `Plan is at control_version 6, not 5` |

## 尚未做

- 真正的执行：把 Step 的 prompt/manifest 交给 runner（模型/工具派发）、把 harness 结果写成 run 快照
  （现在 run 是测试里手写的"已完成"快照，不冒充模型成功）；
- 作者产物落地（accepted output 的存储与引用）与 UI 呈现；
- 重规划路径的结算与"不刷新额度"（AC47/48）。
