# Yanxu Agent Core 行为合同

状态：CR00 项目自有规范，2026-10-14。本文定义 Yanxu 当前 Agent 的行为权威，不要求与 pi 或其他上游保持符号、实现或结构兼容。

## 1. 唯一循环与一次运行

- **R1.1** 每个 Agent invocation 只有一个权威模型循环。Core 管消息、流、工具批次、队列和取消；Yanxu runtime/service 管 Provider 配置、项目资料、授权、持久账本、恢复和对外事件。
- **R1.2** `max_turns=None` 表示无轮数上限；有限上限必须是正整数，`bool`、零、负数及其他类型在事件和副作用前拒绝。
- **R1.3** `N` 是 invocation 内实际开始的助手模型轮次数上限。首次请求、工具后的请求、steering、follow-up 和长度续写共享 N；准备下一轮不得重置预算。经批准恢复是新的 invocation，继续使用当前 attempt/run 身份合同。
- **R1.4** 第 N 次模型答复可正常结束。第 N 次仍返回工具调用时，当前已授权工具批次照常结算；随后不再请求模型，不得把未完成任务标记为成功。超时、取消、Provider 失败、挂起和 unknown 保留各自状态。
- **R1.5** `turn_start` 只对应真实开始的模型轮次。到达上限后不发空事件、不启动新工具副作用，也不消费没有执行机会的 steering/follow-up。长度溢出的一次受控重发有独立 retry 预算；它不重放工具或 Story Commit。
- **R1.6** 成功答复、原始 transcript、模型投影、usage 和终态必须彼此一致。失败、取消、未知结果和不完整输出不得伪装为完成。

## 2. 工具批次与作者授权

- **R2.1** 当前运行目录是工具发现身份的唯一权威来源。模型可见参数严格校验；schema、Literal 与运行目录一致，未知 ID 拒绝。
- **R2.2** 决策/发现只声明或推荐工具，不授予批准。每个工具的真实 handler 和授权网关决定效果；组级摘要可以保守，但不能改变逐工具权限。
- **R2.3** 副作用按 handler 的真实写入声明，经过现有 preview、作者授权、operation ledger、lease、幂等和 Story Commit 路径。拒绝候选不等于采用或正典写入；字段定义属于高风险操作，更新已有字段值按现有资料写合同处理。
- **R2.4** 一次模型响应的工具调用按既有并行/顺序策略执行并完整结算。暂停、重试、取消和恢复使用原 tool-call/operation 标识，不重复执行已知成功副作用。

## 3. 决策路由与目录容量

- **R3.1** 当前完整工作流目录按稳定 ID 排序进入单次决策请求；不按旧 phase/domain 过滤、不截断目录、不拆成多次 Jev 请求。
- **R3.2** 一个新作者回合最多调用一次 Jev；关闭或纯规则模式为零次，发现及审批恢复不追加调用。Jev 不宣称授权、批准或写入成功。
- **R3.3** 本地问题数上限为 64，发送和解析共用定义；完整请求与响应各不超过 64 KiB，最多选中 8 个意图。超过任一界限须零 dispatch、记录明确原因并按现有规则降级，主 Agent 仍可统一发现。
- **R3.4** 缺失、未知、重复题目、非法概率/置信度和不确定答案按各自明确状态处理。request_sent、调用数和失败原因可诊断；不记录凭据或私有模型正文。

## 4. 隔离、恢复和宿主边界

- **R4.1** 会话、任务、事件、工具、文件和账本按服务端解析的 `project_id` 隔离；浏览器不能提供 Provider 权威字段、工具参数或授权事实。
- **R4.2** 状态转换以持久事务、CAS、唯一约束和 lease 为准；内存锁不是持久正确性的唯一依据。`outcome_unknown` 不因普通 retry、迟到结果或无新证据的 reconcile 升级为成功。
- **R4.3** 审批绑定调用、完整参数、预览/目标版本、策略和时限。恢复保留检查点、原始历史和操作身份；模型投影或摘要不获得写权限、不生成 Story Commit。
- **R4.4** 变更内部 helper 时保持事件顺序、history、usage、manifest、operation/commit 次数和恢复语义；事务、FIFO、lease、checkpoint 发布与 fanout 的所有权仍由当前 store/service 持有。

## 5. 自主维护与来源证据

- **R5.1** 当前行为由作者授权、PRODUCT.md、RTK.md、本规范和项目回归测试定义。来源注释、版权、许可证、固定 commit 和历史矩阵保留为溯源证据，不是当前行为兼容门。
- **R5.2** 生产 Core 不导入 pi checkout、pi npm 包或 Node sidecar。冻结参考完整性必须能离线验证；历史移植矩阵独立保留，不能削弱项目自己的协议、安全和恢复测试。
- **R5.3** 外部 pi 源码仅允许在历史采集/溯源工具中以显式只读方式读取；干净临时环境应能安装、导入、运行代表性循环并执行当前项目验证，不依赖 pi checkout 或上游网络。

## 6. 源码位置（2026-10-15 迁移；2026-10-17 权威来源切换到发行物）

本节记录实现搬家，不改上面任何一条行为要求。

- **R6.1** 唯一循环的权威实现在**已安装发行物** `yanxu_harness`：`yanxu_harness/core/`（`agent_loop.py` / `messages.py` / `types.py` / `events.py` / `stream.py` / `queues.py` / `cancellation.py` / `tool_execution.py` / `agent.py`）。可执行的 wheel 随仓库提供在 `vendor/harness/`，版本与 sha256 钉在 `scripts/harness_artifact_pins.py`；项目内的 `packages/agent-harness/` 只是迁移期的冻结历史与对照，不再被生产 imports、Docker、CI 或构建脚本选中（守卫：`tests/test_harness_artifact_lock.py`）。
- **R6.2** `backend/agent_core/` **不再是第二份实现**：它只有 `__init__.py`，把同名模块对象注册回旧路径（`sys.modules` 别名），因此 `backend.agent_core.messages is yanxu_harness.core.messages`，`monkeypatch.setattr`、`isinstance`、`except` 和 pickle 都不会分裂。守卫：`tests/test_agent_core_boundaries.py::test_the_old_core_path_is_an_alias_not_a_second_implementation`。
- **R6.3** 宿主持久身份**没有**跟着搬：`backend/agent_runtime/envelope.py` 里的 `ENGINE_ID`（`storyide-agent-core`）、宿主终态名和 `SecretReference(source, version)` 是序列化格式的一部分，继续留在宿主 codec；harness 侧只提供中立生命周期类型（`RunStatus`/`RunOutcome`/`RunState`）。旧库 checkpoint 不批量重写。
- **R6.4** `backend/agent_runtime/` 其余部分（Provider 适配器、工具网关、事件投影、历史 codec、checkpoint、引擎判据）仍在宿主，按方案在 HS04–HS09 逐步把通用端口搬进包、把业务留在适配层。

## 7. 合同到项目测试的映射

每条规则一个稳定 ID（`R<节>.<序号>`，写在正文里），每条规则至少指向一个**当前存在**的守卫。
「宿主守卫」指产品路径的回归，「包侧守卫」指独立包自己的合同测试或发行验证；两者都不许是空指针 ——
`tests/test_agent_core_contract_map.py` 会逐行核对：规则 ID 无重复、表里没有正文不存在的 ID、
正文里也没有表里不存在的规则、每个节点文件与函数都真的在，且下表的条数与正文一致。

| 规则 | 内容 | 宿主守卫 | 包侧守卫 |
| --- | --- | --- | --- |
| **R1.1** | 唯一循环与职责边界 | `tests/test_agent_core_boundaries.py::test_the_old_core_path_is_an_alias_not_a_second_implementation` | `packages/agent-harness/tests/core/test_core_agent_loop.py::test_tool_round_adds_a_second_turn_and_returns_results_in_order` |
| **R1.2** | 轮数预算的取值与拒绝时机 | `tests/agent_core/test_agent_loop.py::test_invalid_max_turns_fails_before_events_or_provider_dispatch` | `packages/agent-harness/tests/test_runtime_contract.py::test_an_invalid_turn_budget_is_refused` |
| **R1.3** | N 由首请求/工具后/steering/follow-up/续写共享 | `tests/agent_core/test_agent_loop.py::test_queued_steering_and_follow_up_use_only_the_remaining_turn_budget` | `packages/agent-harness/tests/core/test_core_agent_loop.py::test_none_max_turns_keeps_a_multi_request_invocation_unbounded` |
| **R1.4** | 第 N 轮可正常结束；已授权批次照常结算 | `tests/agent_core/test_agent_loop.py::test_max_turns_counts_tool_requests_and_executes_the_last_authorized_batch` | `tests/agent_runtime/test_core_runner.py::test_max_turns_one_reports_an_incomplete_tool_turn_as_limited` |
| **R1.5** | turn_start 只对应真实轮次；不消费没有机会的消息 | `tests/agent_core/test_agent_loop.py::test_max_turns_does_not_drain_messages_after_the_last_request` | `tests/agent_runtime/test_core_runner.py::test_output_continuation_uses_the_same_turn_budget` |
| **R1.6** | 答复/原始 transcript/投影/usage/终态一致，不伪装完成 | `tests/agent_runtime/test_core_runner.py::test_a_plain_answer_projects_the_legacy_event_vocabulary` | `packages/agent-harness/tests/test_runtime_contract.py::test_a_usage_limited_outcome_must_explain_itself` |
| **R2.1** | 运行目录是发现身份的唯一权威；schema 与目录一致 | `tests/agent_runtime/test_tool_routing_catalog.py::test_every_visible_registered_tool_has_exactly_one_routing_capability` | `packages/agent-harness/tests/test_tools_registry_discovery.py::test_an_unknown_capability_id_is_rejected_with_a_reason` |
| **R2.2** | 决策/发现只声明或推荐，不授予批准 | `tests/agent_runtime/test_unified_discovery.py::test_discovery_stages_nothing_until_the_next_batch` | `packages/agent-harness/tests/test_decisions_model.py::test_a_decision_outcome_cannot_grant_authority` |
| **R2.3** | 副作用按真实写入声明，经 preview/授权/ledger/幂等 | `tests/test_tool_access_acceptance.py::test_story_time_direct_writes_commit_once_and_replay_idempotently` | `packages/agent-harness/tests/test_tools_gateway.py::test_an_approved_call_executes_exactly_once` |
| **R2.4** | 批次完整结算；恢复复用原标识、不重复成功副作用 | `tests/agent_runtime/test_tool_gateway.py::test_agent_file_write_retry_returns_the_journaled_create_without_rewriting` | `packages/agent-harness/tests/test_tools_gateway.py::test_a_receipt_state_is_reported_as_its_own_status[succeeded-executed]` |
| **R3.1** | 完整目录按稳定 ID 单次进入决策请求 | `tests/agent_runtime/test_decision_model_router.py::test_route_sends_one_complete_33_profile_request_and_can_select_the_last_profile` | `packages/agent-harness/tests/test_decisions_model.py::test_the_host_call_receives_only_bounded_candidate_metadata` |
| **R3.2** | 一个作者回合最多一次 Jev；不宣称授权 | `tests/agent_runtime/test_decision_model_router.py::test_decision_request_passes_the_client_identity_gateway` | `packages/agent-harness/tests/test_decisions_model.py::test_the_call_budget_is_enforced_and_degrades_instead_of_raising` |
| **R3.3** | 64 问 / 64 KiB / 8 项上限与零 dispatch 降级 | `tests/agent_runtime/test_decision_model_router.py::test_route_rejects_65_profiles_without_dispatching` | `packages/agent-harness/tests/test_decisions_model.py::test_an_oversized_payload_is_never_dispatched` |
| **R3.4** | 缺失/未知/重复/非法概率按明确状态处理，可诊断 | `tests/agent_runtime/test_decision_model_router.py::test_batch_parser_keeps_confident_intent_when_another_question_is_uncertain` | `packages/agent-harness/tests/test_decisions.py::test_invented_ids_are_rejected_and_lower_the_status` |
| **R4.1** | 按 project_id 隔离；浏览器不提供权威字段 | `tests/test_tool_access_continuation.py::test_a_confirmation_cannot_cross_projects` | `packages/agent-harness/tests/test_tools_gateway.py::test_a_namespace_mismatch_is_a_bug_not_a_denial` |
| **R4.2** | 事务/CAS/lease 为准；unknown 不被升级 | `tests/agent_core/test_host_envelope.py::test_unknown_can_never_be_promoted_to_success` | `packages/agent-harness/tests/test_storage_sqlite.py::test_a_process_that_dies_after_the_effect_reports_an_unprovable_outcome` |
| **R4.3** | 审批绑定完整参数/版本/策略/时限；投影与摘要无写权限 | `tests/test_tool_access_authorization.py::test_replaced_proposal_content_is_rejected_against_the_confirmed_version` | `packages/agent-harness/tests/test_tools_policy.py::test_drift_invalidates_an_approval[overrides0-arguments changed]` |
| **R4.4** | 改 helper 保持事件顺序/usage/manifest/operation 次数与恢复语义 | `tests/agent_runtime/test_dual_execution_contract.py::test_both_paths_write_exactly_once_when_the_author_approved` | `packages/agent-harness/tests/test_runtime_checkpoint.py::test_the_plan_never_replays_an_executed_call` |
| **R5.1** | 当前行为由本规范与项目回归定义（来源是证据不是门） | `tests/test_agent_core_contract_map.py::test_the_contract_and_the_map_agree_on_the_rules` | `tests/test_reference_integrity.py::test_the_pin_lives_outside_the_tree_it_verifies` |
| **R5.2** | 生产 Core 不依赖 pi/Node；冻结完整性可离线验证 | `tests/test_reference_integrity.py::test_no_production_source_reads_the_upstream_checkout` | `packages/agent-harness/tests/test_import_fence.py::test_no_module_imports_the_application_layer` |
| **R5.3** | 上游源码仅只读溯源；干净环境可安装运行 | `tests/test_reference_integrity.py::test_the_default_verify_never_runs_git_or_touches_the_network` | `packages/agent-harness/tests/test_import_fence.py::test_every_submodule_imports_in_a_cold_process_without_the_application` |
| **R6.1** | 唯一循环的权威源码在独立包 | `tests/test_agent_core_boundaries.py::test_core_imports_no_application_storage_or_engine_symbols` | `packages/agent-harness/tests/core/test_core_agent_loop.py::test_prompt_run_emits_the_upstream_event_skeleton` |
| **R6.2** | 旧路径是模块别名，不是第二份实现 | `tests/test_agent_core_boundaries.py::test_the_old_core_path_is_an_alias_not_a_second_implementation` | `tests/test_agent_core_boundaries.py::test_the_old_module_aliases_are_not_second_implementations` |
| **R6.3** | 宿主持久身份不随搬家；旧库不批量重写 | `tests/agent_core/test_host_envelope.py::test_checkpoint_refuses_foreign_engine_and_missing_version` | `packages/agent-harness/tests/test_runtime_checkpoint.py::test_a_checkpoint_cannot_carry_a_host_engine_identity_by_accident` |
| **R6.4** | 宿主适配层逐步改薄，业务留在适配层 | `tests/agent_runtime/test_dual_execution_contract.py::test_neither_path_creates_a_second_ledger_entry` | `packages/agent-harness/tests/test_tools_gateway.py::test_a_deferred_receipt_is_not_a_failure_and_not_a_success` |

覆盖统计：正文共 **25** 条规则，本表 **25** 条全部有守卫，其中 **0** 条标为未覆盖。
（数字由 `tests/test_agent_core_contract_map.py` 核对；改正文就要改这张表，改表就要改这里的计数。）

维护约定：新增一条行为要求时，同时给它 `R<节>.<序号>`、在正文里写清、在这张表里挂一个已有的守卫；
**不要**为了让表好看而挂一个还没写的测试名 —— 表里挂着不存在的节点时那条门会红，那正是它存在的意义。
