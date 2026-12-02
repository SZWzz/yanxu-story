# H50 复核缺陷修复记录（R-H50-01…04 + 调用方检查）

日期：2026-10-31（Asia/Shanghai）。输入：[独立复核](2026-10-31-h50-independent-review.md)、
[离线反例](2026-10-31-h50-independent-probes.py)。本轮只改实现与测试，不提交、不改依赖、
不跑真实 Provider/MCP、不动作者 vault 与 `frontend/src`。

结论：**R-H50-01…04 四项缺陷已关闭，反例 5/5 转绿**；复核要求的"调用方必须检查授权结果"
（`CoreHarness` 在 `reserve → None` 后仍派发）一并修好。R-H50-05（生产调用者 / 作者界面 /
扩展装配 / 完整故障链）**仍未实施**，M2 仍不具备整体验收条件。

## 一、逐条修复

### R-H50-01 Provider ERROR/ABORTED 被持久化为 completed

- 位置：`backend/agent_runtime/step_execution.py#execute_step`
- 变更：改用结构化入口 `run_agent_loop_result`（`LoopResult`），终态按枚举一一映射
  （`completed/failed/cancelled/usage_limited/rejected/suspended`），不再写死 `completed`；
  `stop_reason` 取自 `LoopResult.stop_reason`，另记 `loop_stop`/`error_code`/`detail`。
  暂停（deferred/等待外部决定）落 `suspended` 并写 `unresolved_operations` +
  `pending_interaction`；验收侧据此拒绝放行。新增 `cancellation_token` 参数，
  取消在派发前就成 `cancelled`，不调 Provider。
- 反例转绿：`test_provider_failure_does_not_persist_a_completed_step[error|aborted]`
- 配套回归：`tests/test_h50_review_regressions.py`
  - `test_provider_failure_does_not_persist_a_completed_step`（含持久状态与返回值一致）
  - `test_a_failed_run_does_not_unlock_the_next_step`（Task 被（错误地）标 completed 时，
    验收仍以 `PlanRefused(run_not_completed)` 拒绝，`outline` 不进入 ready）
  - `test_a_deferred_provider_leaves_the_step_suspended_with_its_operation`
  - `test_a_run_cancelled_before_dispatch_is_not_recorded_as_completed`

### R-H50-02 计量器重建后把旧 reservation 当作可派发凭证

- 位置：`backend/agent_runtime/dispatch_metering.py#TypedDispatchMeter.reserve`、
  `backend/agent_runtime/dispatch_phases.py#DispatchPhaseLog.claim`、
  `backend/agent_runtime/runner.py`（调用方）
- 变更：两层判据
  1. **持久状态**：读回的预留只有仍是 `RESERVED` 才可能被派发；
     `SETTLED`/`UNKNOWN`/`RELEASED` 的幂等读回一律 `None`（且**不释放**——那属于已取得派发权的执行者）；
  2. **持久派发权 CAS**：`dispatch_phase_facts(reservation_id, 'dispatch_authorized')` 的
     `INSERT OR IGNORE` rowcount 是原子的；两个计量器/两个进程同时读回同一条 `RESERVED` 时
     只有一次成功，另一个阻塞。内存 `_seen` 降级为同实例快速路径。
  3. 调用方：`CoreHarness` 收到 `None` 后发 `request_budget/dispatch_refused`
     （`code=dispatch_replayed`）并返回拒绝流，**不再调用 Provider**。
- 反例转绿：`test_new_meter_does_not_authorize_an_already_settled_dispatch`
- 配套回归：`test_a_reserved_identity_authorizes_only_one_meter`（两把计量器抢同一身份，
  只 1 个拿到权、`reserved==1`）、
  `test_the_core_harness_does_not_call_the_provider_on_a_replayed_dispatch`（Provider 零调用 +
  `status=failed`/`code=dispatch_replayed` + 事件 `dispatch_attempted=False`）

### R-H50-03 已进入执行后超时会释放整笔预算

- 位置：`backend/agent_runtime/step_budget.py#run_with_reservation`
- 变更：失败分支按证据分流——`entered()` 为真（或 `DispatchPhaseLog` 已有 entered 阶段）
  → 结果不明，结算为 `unknown` 继续占额；只有明确 `entered() is False` 才 `release`；
  **没有证据时默认不退款**。取消同样不退款。
- 反例转绿：`test_timeout_after_dispatch_does_not_release_its_budget`
- 配套回归：`test_a_failure_without_dispatch_evidence_stays_charged`、
  `test_proved_non_dispatch_releases_the_reservation`
- 旧错误合同已改正：`tests/test_h50_step_budget.py` 的
  `test_a_failing_step_releases_its_reservation` → 拆成
  `test_a_failing_step_without_dispatch_evidence_keeps_the_charge` 与
  `test_a_failing_step_proved_undispatched_releases_its_reservation`。

### R-H50-04 manifest 提交后静默截断 required 材料

- 位置：`backend/agent_runtime/step_execution.py#render_manifest_prompt`
  （`prompt_from_manifest` 成为它的文本视图）
- 变更：删除"拼完字符串再按 8000 字节裁剪"的做法。
  - 预算默认取 `StepContextLimits.max_total_bytes`（上游默认 32768），参数名从 `max_chars`
    改为 `max_bytes`（旧名实际一直控制字节）；
  - **required 整条保留**，不裁字节；required 合计超预算 → `StepContextRefused
    (required_material_render_total_exceeded)`，在 publish/派发前拒绝；
  - required 只拿到引用（无内联正文）→ `required_material_not_inlined` 拒绝，
    不再"看不见就算发过了"；
  - optional 放不下整条丢弃并记 `render_byte_limit`，引用型记 `artifact_not_inlined`；
  - run 快照新增 `rendered_prompt_digest`（实送文本逐字节 sha256）、`rendered_prompt_bytes`、
    `rendered_prompt_budget_bytes`、`material_decisions`（每条含独立 `source_digest`），
    复核方可从源内容重算，不再用同一个有损 helper 自证；
  - `run_step_with_manifest` 顺序改为 组装 → 渲染 → publish → 执行：放不下就零 Provider 调用，
    也不留下"已提交但从未派发"的 manifest。
- 反例转绿：`test_required_material_is_not_silently_truncated_for_dispatch`
- 配套回归：`test_required_material_is_refused_when_even_it_cannot_fit`、
  `test_optional_material_over_budget_is_dropped_with_a_reason`、
  `test_a_required_artifact_material_is_refused_before_dispatch`、
  `test_an_optional_artifact_material_is_dropped_with_a_reason`、
  `test_the_run_state_binds_the_rendered_prompt_the_provider_received`
  （run 里的 digest 由实送文本独立重算比对，且 required 正文完整出现在提示词里）

### 顺带修好的既有守卫失败（非复核条目）

`tests/test_agent_core_boundaries.py::test_only_the_persistence_layer_opens_a_database_connection`
在本轮之前就是红的：H50 新增的 `backend/agent_runtime/dispatch_phases.py` 与
`backend/agent_runtime/step_manifest_log.py` 自己 `import sqlite3` + `sqlite3.connect`。
本轮没有放宽白名单，而是把"开写连接"收进持久层：

- `backend/sqlite_support.py#open_writable`（新）：持久层唯一的可写连接入口；
- 两个 runtime 模块改为调用它，`sqlite3` 不再出现在 `backend/agent_runtime/` 下。

## 二、当次验证

```sh
# 复核反例（应转绿）
PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard \
  docs/implementation/reviews/2026-10-31-h50-independent-probes.py            # 5 passed

# 新回归
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard \
  tests/test_h50_review_regressions.py                                      # 18 passed

# 复核用过的两组
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard $(rg --files tests -g 'test*h50*.py' | sort)
                                                                            # 128 passed
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard \
  tests/agent_core tests/test_harness_artifact_lock.py \
  tests/agent_runtime/test_harness_runtime_guard.py \
  tests/agent_runtime/test_host_harness_ports.py \
  tests/agent_runtime/test_dual_execution_contract.py \
  tests/test_backend_bootstrap.py                                          # 267 passed

# 运行时/边界大组（含本轮改到 runner/dispatch_phases）
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard \
  tests/agent_runtime tests/agent_core tests/test_harness_artifact_lock.py \
  tests/test_backend_bootstrap.py tests/test_agent_core_boundaries.py       # 1546 passed, 1 skipped

# 全量（deselect 已记录的既有挂起）
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard --tb=no -rf \
  --deselect tests/test_agent_skills.py::test_message_submission_re_resolves_skill_fingerprint_and_visibility
                                                            # 5208 passed / 39 failed / 19 skipped
```

`-p vaultguard` 全程 clean（未触碰 `data/.storyide`）。

全量的 39 条失败**全部在未改动的既有红区**，不涉及本轮任何文件：

* 工作树里未提交的 0.6.0 品牌/交付/路由改名与 `test_032_branding`、`test_delivery`、
  `test_http_story_*_router`、`test_tool_scope_inventory` 等一致；
* 已提交的 cleaned fixture 仍带旧机器路径（`test_commit_fixture_integrity`、
  `test_reference_integrity`）；
* 112 个未跟踪的 H50 文件让 `test_release_paths.py::test_dockerfile_only_copies_files_a_clean_checkout_has` 红；
* `test_docs_anchor_check.py` 报的是 `backend/agent_core/cancellation.py` 类旧锚点（core 已迁去包）；
* `test_run_turn_phases.py` 需要真实 provider 套接字（`ConnectionRefusedError`）；
* `test_agent_planning.py::test_harness_emits_plan_before_model_events` 与
  `test_agent_release_hardening.py` 是 0.6.0 事件序/报错措辞漂移，且两者都不注入 `dispatch_meter`
  （本轮对 `runner.py` 的唯一改动在那个开关之内，属死代码路径）。

同一批既有失败在 `docs/implementation/mcp-client-host-progress.md`（品牌改名、fixture 旧路径、
Dockerfile 未跟踪文件、唯一挂起）与 `docs/implementation/electron-desktop-progress.md`
（`test_agent_skills.py` 那条挂起，还原本轮改动后仍复现）里已有逐条归因。
唯一挂起已`--deselect`（不改测试本身）。

## 三、仍未做（不得据此宣称 M2 完成）

1. **R-H50-05 生产接线**：`execute_ready_steps`/`run_step_with_manifest`/`TypedDispatchMeter`
   仍无生产调用者；`AgentService` 的 `CoreHarness` 只接旧根预算守卫，没有注入 typed meter；
   Plan 的 claim→执行→验收→恢复链没有 driver。
2. **作者界面**：前端没有消费 `/agent/plans` 的服务/组件，对话内候选审阅/批准/控制/证据不可用。
3. **Step 上下文统一预算**：材料渲染仍由宿主 `render_manifest_prompt` 承担，
   尚未经 `StepContextRuntime`/`ContextController` 的请求投影与最终 Provider payload gate；
   AC36 的"实际 Provider body 对照"因此只在脚本化 provider 上成立。
4. **扩展装配/child grant/辅助计量/完整故障链**：H50-05 剩余、H50-07 child grant、
   H50-08 摘要/决策/工具/retry 入口、H50-12 进程故障调度驱动。
5. **AC36 的 `W-R-S`（已更正）**：它就是 `Window − Reserve − Safety`，本树有实现锚点：
   `backend/agent_context_policy.py#ContextPolicy.trigger_threshold`
   （`context_window - reserve_tokens - safety_tokens`），同模块 `decide()` 按**严格大于**该阈值触发压缩，
   `backend/agent_runtime/request_budget.py` 与 `backend/agent_runtime/provider.py` 已引用同一策略。
   本轮把渲染层接上它（见下方 RR-H50-04）：`render_manifest_prompt(max_tokens=policy.trigger_threshold)`
   用同一个 `estimate_context_tokens` 计费。仍缺的是**生产装配**（把策略从远端 attempt 传进 Step 渲染、
   并让完整 payload —— 工具声明/协议信封/输出预留 —— 走 `inspect_request_budget`），那属 R05。
6. `tests/test_release_paths.py::test_dockerfile_only_copies_files_a_clean_checkout_has` 仍红：
   H50 的 112 个新文件尚未纳入 Git，Dockerfile 复制集合与"干净 checkout"对不上。
   这是提交状态问题，不是代码缺陷；提交后自然消失。
7. `H50-final-report.md` 里"浏览器 38 条主因是可访问名重复"的归因已过期，
   同目录后续记录（`H50-13-ac51-sidebar-queries.md`）已用 11 个 spec 的机械替换证伪；
   已在该报告里合并更正，AC51 仍为待验收。
8. "事件一致"只在 run 快照层面成立：`execute_step` 的事件仍进内部 sink，Step 级事件投影
   要等生产接线（同上）。


## 四、第二次复验（`2026-10-31-h50-recheck.md`）修复

### RR-H50-03 [P1] 提供阶段日志时仍会把未知消耗退款

- 位置：`backend/agent_runtime/step_budget.py#dispatch_evidence`（取代 `entered_after_failure`）、
  `backend/agent_runtime/dispatch_phases.py#release_unless_entered`
- 原来的两个漏口：（1）给了 `phases` 但账上没有 entered 就返回 False 并退款——空日志只是"没有证据"；
  （2）`entered()` 回调优先，一个过期的 False 能把库里已有的 `provider_entered` 覆盖成退款。
- 现在改成**三态**（`DispatchEvidence`）：
  - `DISPATCH_STARTED`：持久阶段里的 `dispatch_attempted`/`handler_entered`/`provider_entered` 任一即成立，
    **持久正面证据不可被 False 回调推翻**；`entered()` 返回 True 也算这一档；
  - `NOT_DISPATCHED`：只有显式记下的 `not_dispatched` 阶段（或调用方自己的显式证明）才算，
    这是唯一允许 release 的档；
  - `UNKNOWN`：空日志、False 回调、探针抛错、以及**证据互相矛盾**（started 与 not_dispatched 同时存在）
    全部落这一档，保持 unknown 占额。
- `release_unless_entered` 同步对齐：started → 结算 unknown（`kept_entered`）、显式 not_dispatched → `released`、
  无证据 → `settled_unknown`。不再有"没有 entered 就退款"的路径。
- 新反例转绿：`test_uncertain_dispatch_is_not_refunded_when_a_phase_log_is_supplied[empty-phase-log]`、
  `[...-durable-entered-overrides-callback]`
- 配套回归：`tests/test_h50_review_regressions.py`
  - `test_an_empty_phase_log_does_not_refund_an_uncertain_dispatch`
  - `test_a_durable_entered_fact_outranks_a_false_entered_callback`
  - `test_an_explicit_not_dispatched_fact_releases_the_reservation`
  - `test_release_unless_entered_keeps_an_unresolved_reservation_charged`
- 旧合同已改正：`tests/test_h50_step_budget.py` 与 `tests/test_h50_dispatch_phases.py` 里
  "entered 探针说 False / 没有 entered = 退款"的断言，改成"显式 not_dispatched 才退款、无证据按 unknown 占额"。

关于"阶段日志与实际执行入口的强制关系"：`execute()` 里可能就有拒绝用的闸门，所以本模块**不**在
调用 `execute()` 时自动记 entered（那会把"走进函数"冒充成"发出请求"）。强制关系落在退款一侧：
没有持久 `not_dispatched`（或调用方显式证明）就拿不到退款，忘记录 entered 只会让这一笔保持 unknown 占额。

### RR-H50-04 [P2] 渲染预算漏计材料分隔符

- 位置：`backend/agent_runtime/step_execution.py#render_manifest_prompt`
- 原来按"每条材料的字节之和"计费，最后用 `\n\n` 拼接——2 字节/处的分隔符没进预算，
  于是能返回 `byte_length(12) > budget_bytes(10)`。
- 现在**对最终确切文本计费**：
  - required 成本 = 自身字节 + 它们之间的分隔符；optional 取舍时把分隔符算进自己的成本，
    并预留后面还没到的 required 所需字节；
  - 返回前复核 `byte_length <= budget_bytes`，不满足就抛 `rendered_prompt_exceeds_budget`（防御性，正常不可达）。
- 请求预算 vs 硬上限分开，避免"要么截断要么静默超支"的二选一：
  - `max_bytes`（缺省取 manifest 的 `limits.max_total_bytes`）= **请求预算**，optional 按它取舍；
  - **硬上限** = manifest 声明的 `limits.max_total_bytes`，否则 `DEFAULT_PROMPT_BYTES`(32 KiB)；
    required+分隔符超过它就抛 `required_material_render_total_exceeded`；
  - required 合法地比请求预算大时，有效预算抬到 required 实际成本，并记
    `budget_lifted_for_required=True`（抬了多少可见，不是偷偷超支）。
- 顺带把 `ContextPolicy` 的 token 预算接进同一处：`render_manifest_prompt(max_tokens=…)` 用宿主的
  `estimate_context_tokens` 计费（同一估计器），optional 同时受字节与 token 约束，
  required 超 token 预算抛 `required_material_render_token_budget_exceeded`。
- 反例转绿：`test_render_budget_counts_separators_between_required_materials`
- 配套回归：`test_render_budget_counts_separator_bytes`、`test_required_overflow_is_refused_at_the_hard_ceiling`、
  `test_required_material_larger_than_the_requested_budget_is_kept_not_truncated`、
  `test_the_render_token_budget_reuses_the_host_context_policy`、
  `test_a_required_material_over_the_token_budget_is_refused`

### 当次验证

```sh
# 两次复验的反例一起跑（各 3 + 5 条）
PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard \
  docs/implementation/reviews/2026-10-31-h50-recheck-probes.py \
  docs/implementation/reviews/2026-10-31-h50-independent-probes.py        # 8 passed

PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard \
  tests/test_h50_review_regressions.py                                    # 27 passed

PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard $(rg --files tests -g 'test*h50*.py' | sort)
                                                                          # 137 passed

PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard \
  tests/agent_runtime tests/agent_core tests/test_harness_artifact_lock.py \
  tests/test_backend_bootstrap.py tests/test_agent_core_boundaries.py     # 1546 passed, 1 skipped

# 全量（deselect 已记录的既有挂起）；失败集合与上一轮逐条相同
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard --tb=no -rf \
  --deselect tests/test_agent_skills.py::test_message_submission_re_resolves_skill_fingerprint_and_visibility
                                                          # 5217 passed / 39 failed / 19 skipped
```

`-p vaultguard` 全程 clean。可接受的结论仍是**有限**的：第一次的 5 个反例与第二次的 3 个边界反例同时转绿，
但这不等于 R-H50-05（生产接线/统一 payload 预算/作者界面）完成，M2 仍不具备整体验收条件。
