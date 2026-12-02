# 子 Agent 读回 / 收尾 / 完整历史修复：验收台账（RB-AC01–28）

计划 §5 的 28 条验收，逐条落证据。规则：

* **一行只写当次证据**；没有当次证据的一律 `未通过`，不引用旧 SA06/HA05 的通过记录替代；
* 证据是**命令 + 结果 + 观察到的业务事实**，不是"测试名看起来对"；
* `已通过` 需要能独立复跑的入口；`RED 已取` 表示本轮已固定失败证据、实现尚在进行；
* 真实 Provider 单独列状态，不把"准备好验证"记成"真实链路交付通过"。

状态取值：`未开始` / `RED 已取` / `已通过` / `未通过` / `不适用（附理由）`。

## RB00 冻结基线

| AC | 要求 | 状态 | 证据 |
| --- | --- | --- | --- |
| — | 三个原缺陷的聚焦失败证据 | 已通过（RB00 取证） | `evidence/rb00/red-test_child_artifact_scope.log`（4 failed/1 passed）、`red-test_child_budget_finalization.log`（6 failed）、`red-test_child_transcript_archive.log`（3 failed/1 passed） |
| — | 基线/合同/owner/迁移/验证矩阵落文档 | 已通过 | `subagent-readback-repair-progress.md#RB00` + `evidence/rb00/baseline-facts.txt` |

## RB01 完整独立子归档

| AC | 要求 | 状态 | 证据 |
| --- | --- | --- | --- |
| 16 | >48K/100K 历史逐条可重建，尾部不丢 | 已通过 | `test_child_transcript_archive.py`（120K 收尾正文逐字重建、多批 toolCall 逐项对上、父流隔离）+ `test_child_archive_backup_gates.py`（恢复后分块尾部仍在） | `test_child_transcript_archive.py::test_a_hundred_kilo_message_survives_the_child_archive_verbatim`（120K 收尾正文尾部断言）、`::test_every_tool_call_batch_survives_in_order` |
| 17 | 消息级增量持久化，进程中断后的 head 与实际一致 | 已通过 | `test_child_archive_crash_windows.py::test_window_archive_complete_before_the_terminal_commit`（`os._exit(9)` 后新进程读到 head 与实际一致、完整性已置位）+ `::test_window_reference_and_grant_are_durable_before_the_response`（未完成时 `complete=False`） | 计划入口：独立进程退出证明（RB01 退出条件 / RB05） |
| 18 | 缺块/坏 hash/head 冲突显式失败 | 已通过 | `test_child_archive_windows.py::test_a_corrupted_archive_fails_explicitly_instead_of_reading_as_complete`（坏 hash / head 冲突 → `StoryStateError`，不返回看起来完整的历史） | — |
| 19 | 旧 worker/attempt 迟到写不能污染新归档或终态 | 已通过 | `test_child_archive_crash_windows.py::test_window_an_old_attempt_cannot_append_to_the_archive`（接替后旧 lease append 被 fencing 拒）+ 既有 `test_child_fault_windows.py` 取消/迟到写反例 | 既有 `test_child_fault_windows.py` 要加归档面 |
| 20 | 子归档不进入父 prompt/摘要/历史检索默认流 | 已通过 | `test_child_transcript_archive.py::test_the_child_archive_does_not_enter_the_parent_session_transcript`（父 session 的 transcript 里没有子指令与子正文） | `test_child_transcript_archive.py::test_the_child_archive_does_not_enter_the_parent_session_transcript`（已通过，作为不回退的门） |
| 21 | 旧截断历史如实标不完整，不复活、不补造 | 已通过 | `test_child_archive_windows.py::test_a_legacy_truncated_attempt_is_marked_incomplete_not_rewritten`（真实迁移入口：`legacy_incomplete`、旧预览逐字节未改、旧预览不冒充归档） | RB05 迁移门 |

## RB02 最小读回闭包与精确引用授权

| AC | 要求 | 状态 | 证据 |
| --- | --- | --- | --- |
| 01 | 六工具委派自动形成最小读回闭包，来源理由可查 | 已通过 | `test_child_artifact_scope.py`（8 项全绿；当次 `pytest -q -p vaultguard` 输出） |
| 02 | 部署不具备依赖时明确失败，无不可读引用承诺 | 已通过 | 同文件 `::test_a_deployment_without_the_readback_tool_does_not_promise_a_reference` |
| 03 | 88K 资料中部内容通过 offset 读回，版本/hash 一致 | 已通过 | 同文件 `::test_the_child_reads_the_middle_of_an_eighty_kilo_material_through_the_reference` |
| 04 | 相同项目/session 的未授权父/兄弟引用仍拒绝 | 已通过 | 同文件 `::test_a_sibling_reference_in_the_same_session_cannot_be_read` |
| 05 | 跨项目/会话、POV 收窄和来源范围均不能被 hash 绕过 | 已通过 | `::test_a_cross_project_reference_is_not_readable_by_hash`、`::test_a_scope_change_invalidates_previously_granted_references` |
| 06 | 引用签发及授权可跨进程恢复，无撞名/重复发放 | 已通过 | `::test_the_grant_survives_a_restart_and_is_not_issued_twice`（同字节只发一次；新 store 实例仍能读） |

## RB03 预算内收尾与部分结果

| AC | 要求 | 状态 | 证据 |
| --- | --- | --- | --- |
| 07 | 请求/获批/已用区分；策略 cap 如实显示 | 已通过 | `test_child_budget_finalization.py`（12 项全绿：`PYTHONPATH=tests:. pytest -q -p vaultguard tests/agent_runtime docs/.../2026-10-18-story-subagent-budget-process-probes.py` → 1275 passed / 1 skipped） |
| 08 | 0 次不派发；1 次可解释缺证据，无免费调用 | 已通过 | `::test_a_zero_request_grant_is_refused_before_any_dispatch`（RED 事实：`budget=0` 被 `or 4.0` 补成 4 并真的跑了一次）+ `::test_one_request_is_the_finalization_slot_and_explains_the_gap` |
| 09 | 2/3/4/测试配置 8 次都在获批内收尾 | 已通过 | `::test_the_last_granted_request_is_a_finalization_turn_with_tightened_tools` + `::test_an_explicit_eight_request_policy_is_honored_and_the_last_slot_finalizes`（显式 N=8 策略） |
| 10 | 最后请求不继续执行探索工具；声明/网关一致 | 已通过 | 同上一行（断言最后一次请求的声明集 = 收尾集） |
| 11 | 3 次可完成场景给带来源完整结论 | 已通过 | 同文件 `::test_a_three_request_scenario_that_fits_delivers_a_complete_result` |
| 12 | 3 次不足场景交付 partial/缺项，非 succeeded | 已通过 | 同文件 `::test_the_last_granted_request_is_a_finalization_turn_with_tightened_tools`（`failed + partial/none`） |
| 13 | partial/none/Provider 失败/取消/未知准确区分 | 已通过 | `::test_a_provider_failure_is_not_reported_as_a_budget_stop`、`::test_the_parent_receives_the_partial_result_with_its_gaps`（父任务面）+ `test_child_terminal_state.py` 既有枚举反例 |
| 14 | 格式错误、context overflow、重试均不能超额 | 已通过 | `::test_a_context_overflow_retry_passes_the_same_budget_gate`（闸门允许才重发；拒绝时 stub 只被调用一次）+ `::test_the_readback_dependency_does_not_invent_an_extra_request` |
| 15 | 孤儿恢复不重新获赠取证/总结次数 | 已通过 | `::test_a_lost_attempt_does_not_re_grant_the_finalization_slot`（失联前已占 2 格 → 只剩的 1 格就是收尾请求）+ 既有失联三例 |

## RB04 父任务与作者界面

| AC | 要求 | 状态 | 证据 |
| --- | --- | --- | --- |
| 23 | Timeline 可展开 partial 与缺项，刷新无重跑 | 已通过 | `ChildRuns.test.tsx`（partial/缺项/额度四元组 5 项）+ `browser-tests/child-runs.spec.ts` 第三例（真实 HTTP + 桩 Provider，刷新后子请求计数不变） |
| 24 | 私有头/签名/原始模型帧/越界原文不进入 DTO | 已通过 | `tests/agent_runtime/test_child_public_projection.py`（5 项：哨兵值、字段白名单、缺项有界不含正文） |
| 25 | 固定年龄案例识别口径差异，无自动写入 | 已通过 | `story-age-scope` 夹具 + `age-scope-review` 验收器（9/9 通过；断言两种时长口径都识别、未核来源被点名、零 Story Commit、父汇总不许承诺"只改一处"） |

## RB05 迁移、故障与交付

| AC | 要求 | 状态 | 证据 |
| --- | --- | --- | --- |
| 22 | 归档、引用授权、结果元数据备份恢复与项目删除齐全 | 已通过 | `test_child_archive_backup_gates.py`（2 项：manifest `counted_tables` 含三张新表且计数>0、恢复后归档/授权/结果元数据齐全；产品删除路径逐表 `deleted_rows` 有它们且删后不可见） | — |
| 26 | Provider 别名、取消、POV、同批孩子与预算旧门保持通过 | 已通过 | 回归：`test_provider_tool_names.py` 9 passed（三协议别名）、`test_child_fault_windows.py` 8 + `test_child_p1_defects.py` 进程探针 2（预算/失联/取消）、`test_child_material_scope.py` 16（POV）、`test_child_product_chain.py`（同批多孩子）；全量逐 node 差集见 progress §RB05 | — |
| 27 | 安装/发行物/升级无同版替包，无平行循环 | 已通过（安装门例外单列） | `scripts/harness_artifact_pins.py --verify` exit 0；`tests/test_harness_artifact_lock.py` 6 passed；wheel sha256 `e61c3019…ab61a` 与基线逐字节相同（无新版本、无同版替包）；`docker compose config --quiet` exit 0。例外：`scripts/p10_install_start_proof.py` 因未提交工作树而不成立（两条 claim：Git 索引覆盖 + 干净工作树），属任务前提冲突 | `harness_artifact_lock` + `p10_install_start_proof` + `harness_artifact_pins` |
| 28 | 全部证据可独立复跑，基线失败逐 node 比对，真实验证单列 | 已通过（真实 Provider 单列未运行） | 本文件 + progress §RB05：全量（不导出 PYTHONPATH）38 failed / 4828 passed / 19 skipped，与 HEAD 基线（33 failed / 4582 passed / 23 skipped）逐 node 差集 6 项全部归因为既有工作树状态，`agent_runtime/` 0 失败；每条证据都有可复跑命令；真实 Provider 未运行单列 | 本文件 + 交付报告 |

## 真实 Provider 状态

| 项 | 状态 |
| --- | --- |
| 真实 Provider 端到端（含 88K 读回、收尾、归档） | **未运行**（本计划无新增授权；两次命名对照授权已用完） |

## 交付报告（计划 §7 的四个必答问题）

### 1. 88K 结果在哪里完整保存、孩子凭什么能读哪一段？

* 超限工具结果由宿主**执行那一刻**换成有界视图，原文落 `agent_v2_tool_outputs`（内容寻址，同会话同字节只存一份）；
  同一事务里落一条签发 `agent_v2_child_artifact_grants`：`owner_kind='child'` + child run / attempt / call /
  tool / scope_fingerprint / source_version。
* 孩子的工具闭包由**服务端**装配读回依赖（`artifact.read`，理由 `bounded-tool-result-readback`）——六工具固定场景下
  第一次请求的声明里就带着它（`test_child_artifact_scope.py`）。部署里没有它就在派发前拒（`child-readback-dependency-unavailable`）。
* 读回时按**读主体**核验：孩子只能读签给**它自己**、且范围指纹与它当前持久范围一致的那些引用；父/会话只能读
  `session` 签发的；跨项目/跨会话在 store 上根本不存在。**内容 hash 不是授权凭据**（同 session 的父/兄弟引用被拒，已测）。
* 88K 资料的中段（head 16,000 与 tail 1,500 之外）只能用 offset 读到：`test_child_artifact_scope.py` 先在视图里断言
  "中段句不出现"，再用视图给出的 `head_chars` 起读，读到它 —— 判别力来自这一步。

### 2. 每次请求如何计额、最后一次如何收尾？

* 单位是**模型请求次数**；`requested / granted / charged / remaining` 是四个分开的事实，申请 8、批准 4 时
  `limited_by_cap=true` 且两个数都公开。显式 `budget=0` 在准入被拒、不派发。
* **每次派发前**在同一个事务里占用一格（`charge_child_request`），context overflow 的**重发也过同一道闸门**
  （`test_a_context_overflow_retry_passes_the_same_budget_gate`：闸门拒绝时 stub 只被调用一次）。
* `charged + 1 >= granted` 的那一次就是**收尾请求**：上下文给出真实剩余次数、已读来源与缺项要求；服务端把该次请求的
  声明集收成**空集**并同步重算 manifest 与声明/执行合同指纹（声明 / manifest / 网关 / wire 一致）。`granted=1`
  与"失联恢复后只剩一格"两种情形下，第一次请求就是收尾请求。
* 收尾轮里模型仍要探索 → 声明里已经没有它，宿主按"工具不存在"拒绝并记进 `budget_violations`；**不**多发一次请求。
* 完成度与终态分开：`succeeded` 只在 `complete`；额度停止但有结论 = `failed + partial`（父任务仍能引用并与缺项一起看）。

### 3. 每条消息在哪里归档、崩溃后如何判断完整性？

* owner 是 `(project_id, child_run_id, attempt_id)` 的 `agent_v2_child_transcript_entries` / `_chunks`：消息级、
  幂等（entry id = 下标 + 内容 hash）、≥64KiB 分块、head 链式指纹。父 session 的 transcript 里**没有**子消息（已测）。
* 写入时机是**每一轮结算之后、下一次请求之前**（宿主 `prepare_next_turn` 钩子），收尾正文落盘后才把
  `archive_complete` 置位，随后才提交终态 —— 所以"终态说完整"一定意味着消息已落盘。
* 崩溃后判断：attempt 行上的 `archive_head_sha256` / `archive_entry_count` / `archive_committed_sequence` /
  `archive_complete` / `archive_incomplete_reason`。四个独立进程窗口各证一格（引用已落未回、工具批已执行
  未归档、归档完整未终态、接替后旧 writer 迟到写）。
* `history_json` 的 48K 从"权威历史"降为**有界预览**，并写 `history_preview_truncated`；旧 attempt（有 history、
  无归档）迁移时标 `legacy_incomplete`，不补造、不改写、不冒充完整。

### 4. 父任务和作者如何看到部分结论与缺项？

* 父任务那一笔的结果（`_settle_child_wait` 的 decision）、续跑消息（`resume_messages._child_wait_result`）、
  作者侧事件与 DTO（`agent_contracts.public_child_run`）都带上 `completion` / `stop_reason` / `checked` /
  `unverified` / `scope_withheld` / `budget`；失败结果里带一个 `partial` 块，**不**改变"这一笔没有完整成功"。
* 界面（`ChildRuns.tsx`）分开显示：完成度（含"完成度未知"）、停止原因（"请求次数用完"而不是"服务商冷却"）、
  缺项列表、已读证据、"已用 X / 获批 Y 次请求（申请 8，按上限批准）"；浏览器用例覆盖 partial + 缺项 + 刷新不重跑。
* 固定年龄案例（`story-age-scope`）证明核查能力：两种时长口径都要识别、未核来源要**点名**、完成度因此降级、
  零 Story Commit、父汇总里不许出现"只改一处"这类需要作者决定的承诺。
