# 2026-11-02 HUP 独立复核修复记录（R-HUP-01…05 + 布局合同）

对应审查：[2026-11-02 HUP 实施独立复核](2026-11-02-hup-independent-review.md)。
基线是 HEAD `e048c9ea23ffa625a6d0272f69359bbc62190e14` 上的 dirty 工作树；本轮只改与
复核发现相关的生产路径、反例、浏览器判据与文档，未操作真实 vault/作者服务，未提交/推送。

## 一、修复前的 RED

```sh
PYTHONPATH=tests:. .venv/bin/python -m pytest -q --tb=short -p vaultguard \
  docs/implementation/reviews/2026-11-02-hup-independent-probes.py
# 6 failed / 1 passed（与复核报告一致）
```

修复后同一命令 **7 passed**。新增回归（`tests/test_hup_review_2026_11_02.py`，14 node）
在未修版本上未运行（反例已由复核提供并保持 RED），修后全绿；覆盖复核要求的二次批准/拒绝/
重启恢复、占槽零派发、释放后原步骤推进、取消、两 Plan 竞争、降限/移除 token bound/已占额时降限、
settled/unknown/released 重放与双计量器 CAS、unknown 余额。

## 二、逐条修复

### R-HUP-01 / P1：没有共享执行槽时计划仍执行

- **原因**：产品回合 claim 失败被当成可忽略的投影失败；`_run_step` 在拿到 `None` 后继续建
  runner 并派发 Provider。
- **修复**：把准入提前到 claim 步骤之前，并与产品回合合成一件事。
  `backend/agent_service.py#AgentService.begin_planstep_turn` 先建 `planstep` 回合、再
  `claim_attempt`；拿不到槽位时抛 `PlanStepExecutionUnavailable`（`PlanRefused` 子类，
  `reason_code=execution_slot_unavailable`），并 `drop_queued_turn`。`_run_step` 捕获它并返回
  `run_status="deferred"`、`acceptance="inconclusive"` 的显式结果：**零 Provider、零工具、不建
  binding、不建 run**，计划保持已批准的 ready 状态，同时发一条 `step_deferred` 控制事件。
  槽位释放后同一 revision/step 重新推进，binding 仍由那次成功 claim 创建。
- **验证**：`tests/test_hup_review_2026_11_02.py::test_a_plan_step_waits_for_the_shared_slot_then_advances_the_same_step`；
  `::test_a_second_approved_plan_defers_while_the_first_holds_the_slot`；
  `::test_a_deferred_plan_cannot_dispatch_after_the_author_cancels_it`。
- **边界**：没有新增第二个模型循环/事件流；deferred 只是本驱动的显式等待状态，重新唤醒仍走
  `run_plan`（HTTP `/execute` 或作者动作）。

### R-HUP-02 / P1：同一 Step 恢复后再次审批，卡片可见但批准失败

- **原因**：`_PlanStepRunner.resume` 直接返回 `harness.resume` 的结果，没有像首次执行那样调用
  `persist_planstep_suspension`；批准生成的**新 attempt** 也从未占过执行槽，第二次挂起仍拿首次
  已释放的 lease 写库（实际根本写不进去），所以卡片只是 run 投影，产品交互表里没有。
- **修复**：
  1. `backend/agent_runtime/plan_service_runtime.py#_PlanStepRunner.resume` 在再次挂起时走同一条
     `persist_planstep_suspension`，耐久写入本次 attempt 的 pending（含预览/args）与 checkpoint；
  2. `backend/agent_service.py#AgentService.admit_planstep_resume` 在恢复派发前重新
     `claim_attempt`，把新的 attempt/lease 写回 `_planstep_turns`；拿不到槽位显式 deferred；
  3. 计划驱动 holder 改为**命名空间内的稳定身份**（`plan-driver:<namespace>`），重启后的批准可以
     沿原 Step/Run 恢复；执行互斥仍由产品回合 attempt 的 CAS 与 run 版本 CAS 承担。
- **验证**：复核探针 `test_a_second_tool_approval_after_resume_has_a_fresh_product_interaction`；
  新增 `::test_a_second_rejection_after_resume_finishes_without_replaying_the_first_write`、
  `::test_a_second_approval_after_a_rebuilt_service_resumes_from_the_saved_checkpoint`
  （第一笔写入只执行一次，重建服务后第二张卡可批准并落盘 `write 1`；真实 OS 子进程批准见
  `tests/test_hup_recheck_2026_11_03.py::test_a_second_approval_from_a_real_child_process_resumes_the_same_step`）。
- **边界**：`close_planstep_turn` 仍由 `_finish_step` 在步骤结算后调用；挂起期间不提前关闭。

### R-HUP-03 / P1：token 单调规则吞掉根请求额度降限

- **原因**：`ensure_policy` 在发现 token 上限需要保留时直接 `return`，把同一次 ensure 里的
  `model_requests`/`dispatches` 降限一起丢掉。
- **修复**：`backend/agent_runtime/typed_budget.py#TypedBudgetLedger.ensure_policy` 按单位合并
  ——请求/工具额度跟随最新配置（升/降都生效），`input_tokens`/`output_tokens` 只升不降；合并结果
  再对完整 policy 做一次 CAS。版本号由**合并后的限额 + 变更序号**派生（包的 policy version
  不可复用；`1 → 4 → 1` 回到旧额度也是真实变更，不能撞历史版本），避免写出与内容不符的版本；
  因单调规则保留旧 token 上限时，变更记录的 `reason` 显式列出被保留的单位。移除 token bound 时
  保留旧上限并同样记账；合并后没有任何可生效变化时不写空变更。
- **验证**：探针 `test_token_bounds_cannot_suppress_a_root_request_limit_reduction`；新增
  `::test_lowering_the_root_request_limit_survives_token_bounds`、
  `::test_removing_a_token_bound_keeps_it_but_still_applies_the_request_reduction`、
  `::test_a_reduction_below_already_reserved_usage_is_not_reported_as_available`、
  `::test_a_smaller_token_window_alone_does_not_churn_the_policy`、
  `::test_the_root_request_limit_can_be_raised_and_lowered_back`。
  既有 `tests/test_hup_budget_policy_cas.py`、`test_hup_token_budget.py`（含 1M 重启节点）回归通过。
- **边界**：未放宽 token 上限的单调规则，也未扩大 1M lease 门。

### R-HUP-04 / P1：普通工具重放拿到已结算 reservation，重复执行只计一次

- **原因**：`ToolDispatchMeter.reserve` 把存储的幂等读回当成新派发授权；`SETTLED`/`UNKNOWN`/
  `RELEASED` 的旧 reservation 也能再次调用真实 handler。
- **修复**：`ToolDispatchMeter.reserve` 采用与模型派发同一判据（`backend/agent_runtime/dispatch_phases.py`
  的 `reservation_state` / `claim_log_for`）：只有仍 `reserved` 的读回才可能授权，且必须在持久账
  `dispatch_phase_facts` 上抢到 `dispatch_authorized`（`INSERT OR IGNORE` CAS）。重放/已结算/
  已被别人抢到一律返回 `None`，由网关抛 `ToolRejected("budget_refused: …")`，外部 handler 零调用。
- **验证**：探针 `test_reconstructed_tool_meter_does_not_reauthorize_a_settled_dispatch`、
  `test_one_tool_budget_cannot_execute_the_same_read_handler_twice`（handler 调用 1 次）；新增
  `::test_a_reconstructed_tool_meter_refuses_a_settled_or_unknown_replay`（unknown/released 参数化）
  与 `::test_two_tool_meters_cannot_both_authorize_one_reserved_dispatch`。
- **边界**：批准后的写入恢复走**新 attempt**（新 dispatch identity）与网关 receipt，不重做第一笔；
  同一 attempt 内需要再次执行的 safe read 必须取得新的受限派发权（新身份），与本修复一致。

### R-HUP-05 / P2：unknown 占额被根余额报告为可用

- **原因**：`balance()` 只减 `used`/`reserved`，漏了 `unknown`。
- **修复**：`available = max(0, ceiling - used - reserved - unknown)`；缺账/未知上限时的回退语义不变。
- **验证**：探针 `test_unknown_root_usage_is_not_reported_as_available`；新增
  `::test_unknown_root_usage_is_not_reported_as_available`。**只修余额展示，不改变存储仍然拒绝下一笔
  的事实，也不引入退款。**

## 三、布局合同决定与浏览器判据（R-UI-01/02）

复核给出的两个失败都在 `frontend/browser-tests/reading-column.spec.ts`；本轮**不删除断言、不靠固定等待**。

### 决定：首页是 hero 构图，会话是贴底工作态

现行 `backend`/`frontend` 源码（`frontend/src/shell/AgentWorkspace.tsx`）在 `sessionId === null`
时使用 `grid-rows-[minmax(0,1fr)_auto_auto_auto_auto_minmax(0,1fr)]`：logo/提示/输入区/起步卡/热力图
是一整块居中的首页构图，输入区**不贴底**；进入会话后才切成 `flex` 列，输入区 `shrink-0` 贴底。
这是设计选择的现行事实，不是回归。旧判据「空态与工作态都距底 16–24px 且跳变 ≤4px」属于 F02 之前
“所有状态贴底”的合同，与现行首页冲突，因此**记录决定并改判据**，而不是为了旧测试改首页：

- 首页：输入区在起步卡之上、距底 >100px（hero 构图，不贴底）；
- 会话：输入区距底 16–24px（F02 原安全边距判据保留）。

审查提出的“不能无记录放宽测试”由此满足：决定写在本节，测试注释指向本文件。

### R-UI-01：窄屏动画取样

`窄屏抽屉：选中一格之后抽屉自己收起…` 在抽屉收起动画（~480ms 过渡）期间单帧取矩形，实测正文
126px。新判据先等几何连续 3 次采样一致（`settled()`，8s 上限），再断言：`data-rail-mode=inline`、
轨道右沿 ≤ 正文左沿、正文宽度 >300。断言一条没删。

### 结果

```sh
npm --prefix frontend run typecheck   # 通过
npm --prefix frontend run build       # 通过（dist 由正式 build 重建）
npm --prefix frontend run test:browser -- \
  material-navigation-guard.spec.ts plan-authoring.spec.ts plan-step-approval.spec.ts \
  plan-rejected-retry.spec.ts plan-stream-recovery.spec.ts ui-review-regressions.spec.ts \
  reading-column.spec.ts
# 30 passed（复核时 28 passed / 2 failed），1.6m
```

## 四、验证汇总（2026-11-03，本机临时库）

| 验证 | 结果 |
| --- | --- |
| 复核反例 `docs/…/2026-11-02-hup-independent-probes.py` | **7 passed**（修前 6 failed / 1 passed） |
| 新增回归 `tests/test_hup_review_2026_11_02.py` | **14 passed** |
| 全部 H50/HUP Python + 三份历史反例 + 本轮反例 | **228 passed**，32.84s，vaultguard clean |
| lease/1M 重启节点 | **2 passed**，22.97s |
| Agent/Story Job 共享准入 | **20 passed**（`tests/test_agent_admission.py`） |
| 前端 typecheck / build | 通过；dist 由正式 build 重建 |
| 7 spec 浏览器门 | **30 passed / 0 failed**，1.6m（独立端口、临时 vault；无真实 Provider） |

命令：

```sh
PYTHONPATH=tests:. .venv/bin/python -m pytest -q --tb=short -p vaultguard \
  $(rg --files tests -g 'test*h50*.py' -g 'test*hup*.py' | sort) \
  docs/implementation/reviews/2026-11-02-hup-independent-probes.py \
  docs/implementation/reviews/2026-10-31-h50-independent-probes.py \
  docs/implementation/reviews/2026-10-31-h50-recheck-probes.py \
  docs/implementation/reviews/2026-10-31-h50-budget-cap-probes.py

PYTHONPATH=tests:. .venv/bin/python -m pytest -q --tb=short -p vaultguard \
  tests/test_hup_lease_lifecycle.py \
  tests/agent_runtime/test_core_service_flow.py::test_one_million_cjk_context_crosses_archive_approval_restart_and_real_payload_builder
```

## 五、全量 Python 基线与归因口径

本轮跑了全量 Python（`PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard`）。
第一次沿用树里的 `__pycache__` 是 **5286 passed / 41 failed / 19 skipped**；随后用全新
`PYTHONPYCACHEPREFIX` 复跑，最终（14 个新 node 全在）是 **5291 passed / 40 failed / 19 skipped**
（561.77s）。40 与历史基线 40 条逐条相同，增量 14 全部是本轮新增回归。这些失败**不是本轮引入**：

- 失败 node 覆盖品牌版本（0.6.0 vs 0.6.0a1）、fixture 绝对路径、上游参考样本缺失、路由清单、
  docs anchor、事件序列新增 `context_dispatched` 等历史 drift；
- 抽样 12 个失败 node 在 HEAD `e048c9e` 的干净 worktree 上同样失败（`git worktree add /tmp/head-check HEAD`，
  使用同一 venv 与全新 `PYTHONPYCACHEPREFIX`）；H50/HUP 相关 228 项在本轮改动后全绿；
- 另外发现 `tests/**/__pycache__` 里有指向旧 checkout `<REPO>` 的 **stale pyc**
  （源文件 mtime/size 与旧树相同会被误用）。改用全新 `PYTHONPYCACHEPREFIX` 复跑后，失败从
  41 落到 **40**（差值正是 `test_commit_fixture_integrity::test_the_provenance_fallback…` 的子进程
  缓存）；两次 fresh 运行的失败 id 集合逐条相同，与历史 40 条基线重合。因此不能拿第 1 次的
  41 条当源码归因，也不把这 40 条说成本轮引入。

按复核要求，全量/平台/真实性能/真实 Provider 本轮未重证；40 条按历史既有失败保留，不整表标绿。

## 六、文档口径统一

`docs/implementation/rebuild-progress.md` 旧条目同时引用 `browser-full-final6.log` 却写
220/33/2，而该日志尾与 `evidence/hup/51-browser-disposition.md` 为 232/21/2。保留历史条目原文，
不再改写；**当前口径**以本文件为准：

- 日期：2026-11-03；HEAD：`e048c9ea23ffa625a6d0272f69359bbc62190e14` + 本工作树；
- 浏览器：7 spec **30 passed / 0 failed**（本轮日志为本机临时目录，不提交凭据/lease token）；
- Python：复核反例 7、本轮回归 14、H50/HUP+历史反例 228、lease/1M 2、共享准入 20；
- 全量 Python 40 条失败（fresh pycache）：HEAD 可复现的既有基线，逐 node 归因仍按原
  2026-11-01 检查点口径。

## 七、未做/边界

- 未运行真实 Provider canary、作者 MCP、签名/公证、安装器实机、desktop 与性能门；
- 未迁移真实 vault、未提交/推送/发布；
- 未删除或弱化复核反例；`PlanStepExecutionUnavailable` 是显式拒绝，不是捕获 `KeyError` 或忽略
  claim 失败；unknown 仍未退款；
- 首页/会话布局合同只做“记录决定 + 判据对齐”，没有改首页设计。
