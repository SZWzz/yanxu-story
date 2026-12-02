# 2026-11-03 复验 R-HUP-R1/R2 修复记录

对应复验：[2026-11-03 DeepSeek 修复独立复验](2026-11-03-hup-fix-recheck.md)。
对象仍是 HEAD `d36fc833accc59bcdcd7f234e6f7118b4e862c7e` 上的 dirty 工作树；本轮只修
R1（恢复失败的生命周期收敛）与 R2（已 applied 回执读取），并补齐跨进程审批夹具与文档状态。
未操作真实 vault/作者服务，未提交/推送。

## 一、RED → GREEN

```sh
PYTHONPATH=tests:. .venv/bin/python -m pytest -q --tb=short -p vaultguard \
  docs/implementation/reviews/2026-11-03-hup-recheck-probes.py
# 修前：4 failed / 1 passed（R1 三个触发 + R2；暂停后不派发通过）
# 修后：5 passed
```

新增 `tests/test_hup_recheck_2026_11_03.py` **10 passed**：三个 R1 触发 + 暂停不派发 +
R2 的五种形态（可读回执、unknown、缺回执、参数变更、并发）。

## 二、R-HUP-R1 / P1：恢复报错后产品 attempt 仍 running

- **原因**：`resume_suspended` 只用一个局部 `except BaseException` 关闭 Harness Task；
  产品 turn/attempt（共享执行槽的真实持有者）没有收敛。成功准入后的装配、checkpoint 校验、
  上下文/manifest、harness、run 提交与取消都在不同层，原实现只覆盖了其中一段。
- **修复**：`backend/agent_runtime/plan_execution.py` 新增
  `backend/agent_runtime/plan_execution.py#ApprovedPlanExecutor._converge_admitted_failure`，
  并从**成功准入之后**统一覆盖两条路径：
  - `_run_step`：claim → attach → guard/meter/runner → assembler → manifest → run 提交 →
    `_finish_step` 全段一个 try；失败收敛产品回合、Run 与 Task 后原异常上抛；
  - `resume_suspended`：`admit_planstep_resume` 成功后同样全段覆盖；未拿到槽位仍走
    `PlanStepExecutionUnavailable` 的显式 deferred，不触碰状态。
- **收敛语义**（不伪成功、不退款、不自动重发）：
  - `close_planstep_turn` 落 `failed`/`cancelled`（取消用 `cancelled`），清掉 attempt 租约，
    共享执行池立即释放；
  - Run：已提交 `completed` 的不改写（交给 `recover()` 收产物/Task/验收）；其余终态保留；
    `suspended`/缺 run 时写入显式 `failed`（或 `cancelled`）快照，保留
    `planstep_turn_id` 等既有事实供作者/恢复读取；
  - Task：`_close_task(failed/cancelled)`；已终态是 no-op；
  - 原异常继续上抛，调用方看到的是真实失败；没有 `except` 伪成功，也没有把 unknown 退款。
- **验证**：
  - 复验探针三个参数节点（注入 `AgentConflict`、checkpoint `schema_version=999`、批准后暂停）
    全部转绿：零新 Provider、零写入；
  - 新增回归额外断言：产品 turn/attempt 为 failed、Run 为 failed 且保留
    `planstep_turn_id`、新普通 attempt 立即可 `claim`、再次 `run_plan` 不重发；
  - 暂停后不派发（复验探针 `test_a_paused_plan_does_not_resume_an_already_approved_tool`）
    保持通过。

## 三、R-HUP-R2 / P2：预算门挡住已 applied 的 receipt 读取

- **原因**：`HarnessToolPath.invoke` 在调用 `ToolGateway` 之前一律先 `meter.reserve`；
  预算耗尽时直接 `ToolRejected`，网关没有机会用 `RecoverableLedger.admit` 命中已结算回执。
- **修复**（`backend/agent_runtime/harness_gateway.py#HarnessToolPath.invoke`）：
  1. 有计量器时**先只读核对宿主账本**：
     `backend/agent_runtime/harness_gateway.py#_applied_receipt_for` 只接受
     `status=applied`（或 `reconciled` 且 `reconciled_as=applied`），并逐项核对
     `tool_name`、完整参数指纹、`turn_id`、`project_id`，以及存在时的
     `session_id`/`attempt_id`；任何不确定都返回 False；
  2. 命中时进入 `replay_only`：**不创建 reservation、不消耗额度**，但仍走同一个真实
     `ToolGateway`（`admit` 命中 EXISTING_RECEIPT 后短路，handler 零调用）；
  3. `host_call` 加只读重放守卫：若回执在预检与调用之间消失、网关试图执行，直接拒绝，
     绝不在没有派发权的情况下跑 handler；
  4. 只读重放只接受 `REPLAYED`；其它状态按 `OutcomeUnknown`/`ToolRejected` 显式失败；
  5. 不命中（unknown、缺回执、参数/身份不符）仍走原来的新派发预留，拿不到就
     `budget_refused`。
- **验证**：
  - 真实 applied 写入在 `dispatches` 上限 1 用尽后仍可读回同一 payload；handler 仍只 1 次，
    `actual` 仍 1；
  - `outcome_unknown` 行、无 operation 行的 read 工具、参数变更、三路并发读回
    均拒绝重复执行；并发读回 handler 仍只 1 次；
  - 原 R04 两个防重复反例、HUP 工具计量与 H50 replay 套件继续通过。

## 四、跨进程第二张审批

复验指出上轮的“进程重启”实际是同进程新建 `AgentService`。本轮：

- 把该用例据实改名为
  `test_a_second_approval_after_a_rebuilt_service_resumes_from_the_saved_checkpoint`；
- 新增 `tests/hup_planstep_child_approval_script.py` 与
  `tests/test_hup_recheck_2026_11_03.py::test_a_second_approval_from_a_real_child_process_resumes_the_same_step`：
  父进程跑完第一笔批准写入与第二次挂起后，用 `tests/child_process.py` 起**真实子进程**重新
  打开同一 vault；子进程内存映射为空，从 Run 快照找回 planstep turn、批准第二张卡并
  `run_plan` 恢复。断言：新 worker、文件 `write 1`、计划 completed、Provider 1 次、
  两张卡均 resolved、账本只有两笔 applied write（第一笔未重做）。

## 五、验证汇总（2026-11-03，本机临时库）

| 验证 | 结果 |
| --- | --- |
| 复验探针 `docs/…/2026-11-03-hup-recheck-probes.py` | **5 passed**（修前 4 failed / 1 passed） |
| 新增回归 `tests/test_hup_recheck_2026_11_03.py` | **10 passed**（含真实子进程） |
| 上轮回归 `tests/test_hup_review_2026_11_02.py` | **14 passed** |
| 全部 H50/HUP + 四份历史/本轮反例 + 复验探针 + 共享准入 + 1M 节点 | **264 passed**，64.21s，vaultguard clean |
| 全量 Python（fresh `PYTHONPYCACHEPREFIX`） | **5301 passed / 40 failed / 19 skipped**（566.44s）；40 条失败集合与上轮逐条相同 |
| 前端 typecheck / build | 通过（本轮未改前端源码，dist 沿用正式 build） |
| 7 spec 浏览器门 | **30 passed / 0 failed**（复验时 30/0；本轮另有一次整套运行 `frontend/browser-tests/plan-authoring.spec.ts:87` 单条失败，单独复跑 6/6、整套复跑 30/30 通过；定位为固定端口 4713 的 stub teardown 未等进程退出，已只改 teardown 为等待 stub exit，不改断言、不加 retry/skip，之后整套复跑 30/30） |

命令：

```sh
PYTHONPYCACHEPREFIX=<临时目录>/pycache PYTHONPATH=tests:. \
  .venv/bin/python -m pytest -q --tb=short -p vaultguard \
  $(rg --files tests -g 'test*h50*.py' -g 'test*hup*.py' | sort) \
  docs/implementation/reviews/2026-11-02-hup-independent-probes.py \
  docs/implementation/reviews/2026-10-31-h50-independent-probes.py \
  docs/implementation/reviews/2026-10-31-h50-recheck-probes.py \
  docs/implementation/reviews/2026-10-31-h50-budget-cap-probes.py \
  docs/implementation/reviews/2026-11-03-hup-recheck-probes.py \
  tests/test_agent_admission.py \
  tests/agent_runtime/test_core_service_flow.py::test_one_million_cjk_context_crosses_archive_approval_restart_and_real_payload_builder
```

## 六、文档状态同步

- `docs/implementation/harness-ui-production-completion-progress.md` 顶部加入本轮修复结论，
  保留复验方 11-03 记录与 11-02 历史；
- `docs/implementation/harness-ui-production-completion-acceptance.md` 的
  AC09/AC20/AC32 从“部分通过（R1/R2 未修）”改为“实施方复验通过（待独立复核）”，
  写明命令、node 与边界；
- 上轮修复记录里“进程重启”的措辞改指真实子进程夹具。

## 七、未做/边界

- 未重跑全量 frontend/全浏览器、desktop、性能、安装器或真实 Provider canary；
- 未调用作者 Provider/MCP、未迁移真实 vault、未提交/推送/发布；
- R1 的“未来 schema/注入异常”是故障注入证据，不代表所有未知写入都可安全重发；失败 run 与
  失败 Task 阻止普通 retry 自动重发，作者显式 retry 仍按原有拒绝/重试合同处理；
- 跨进程夹具证明的是“真实 OS 子进程重新打开同一 vault 后继续第二张审批”，不是 Provider
  真实网络或安装器环境。
