# StoryIDE Agent 评审问题修复方案（Luna 交接版）

日期：2026-09-15  
状态：由 [`2026-09-15-agent-release-hardening-plan.md`](./2026-09-15-agent-release-hardening-plan.md) 接管实施；原方案保留为背景清单  
执行者：Luna  
范围：当前 `backend.main:app`、`backend/agent_harness.py`、`backend/agent_service.py`、`backend/agent_store.py`、`backend/agent_tools.py`、当前 `/` Agent 面板及相关测试。

## 1. 目标

把当前 Agent v2 从“现有 happy-path 测试可通过”修复为可发布的单运行时实现，重点补齐：

1. 服务端权威的 provider 配置和真实/测试模型隔离；
2. 可跨重启恢复的 run/attempt/deferred interaction；
3. 原子终态、lease/CAS 和迟到结果保护；
4. 与实际能力一致的 workspace 工具安全边界；
5. 不泄露内部模型 history 的公开 DTO；
6. 真正按总量计算的输入、输出、事件和历史上限；
7. 多 deferred call、SSE、前端生命周期和真实 provider canary。

本方案只完善当前 Agent v2。不得恢复已删除的旧 Agent 模块作为第二套 runtime；允许从 Git 历史中参考旧实现的事务、lease、CAS、approval 和 operation-journal 模式，并将必要机制迁入当前 v2。

## 2. 当前基线与发布判断

评审时基线：

- `.venv/bin/python -m pytest -q tests/test_agent_rebuild.py tests/test_story_state.py tests/test_story_api.py`：51 passed。
- `.venv/bin/python -m pytest -q`：148 passed。
- frontend typecheck、Node tests（3 passed）、build：通过。
- Playwright：38 passed。
- backend `py_compile`、Compose config、`git diff --check`：通过。

这些结果只证明现有覆盖内的行为。以下阻断问题已通过代码审查或最小复现实验确认：

- HTTP 可以选择 `fake/test` 并进入 succeeded；
- 请求 provider 与全局 base URL 可以错配；
- `run_bash` 可以读取 workspace 外路径，高风险正则可绕过；
- timeline 会返回 turn 的内部 `message_history`；
- 声称 20,000 字符的工具总量上限可膨胀到约 4 MB；
- approval resume 事实只存在于进程内，终态也不是原子提交。

在 Stage 1–3 完成前，不得把 Agent 标记为 production-ready。

## 3. 强制不变量

- 遵守根目录 `AGENTS.md`、`RTK.md` 和 `PRODUCT.md`。
- 每个行为修改先提交聚焦 RED 测试，再实现 GREEN。
- 保持 `backend.main:app` 单入口、PydanticAI 单模型循环和当前 `/` 单前端。
- 浏览器不能选择 provider、base URL、model secret 或工具；这些均由服务端派生。
- 所有项目读写继续按 URL/服务端解析的 `project_id` 隔离。
- 所有写入和命令保持作者控制；未知副作用不能自动重放。
- 不在日志、SQLite、事件、备份、Bash 环境或 HTTP DTO 中保存 provider secret。
- 不通过删除旧数据库、清空 vault 或重建项目规避迁移。

## 4. Stage 0：建立修复基线和 RED 测试

目标：先把评审缺口变成稳定失败测试。本阶段除测试夹具和必要的测试注入点外，不改生产行为。

### 4.1 后端合同测试

在 `tests/test_agent_rebuild.py` 或拆分后的 `tests/test_agent_contracts.py`、`tests/test_agent_durability.py` 中增加：

- [ ] `test_agent_http_rejects_provider_model_and_reasoning_authority_fields`
- [ ] `test_default_agent_factory_never_accepts_fake_provider_from_http`
- [ ] `test_agent_provider_snapshot_uses_matching_provider_base_url_model_and_secret`
- [ ] `test_agent_provider_timeout_reaches_the_http_client`
- [ ] `test_public_timeline_excludes_message_history_and_internal_protocol_fields`
- [ ] `test_tool_args_reject_unknown_fields`
- [ ] `test_tool_result_limit_applies_to_total_serialized_payload`
- [ ] `test_event_payload_and_assistant_output_limits_are_total_limits`
- [ ] `test_timeline_is_paginated_and_does_not_replay_unbounded_events`

### 4.2 Durable 状态测试

- [ ] `test_queued_attempt_is_claimed_after_service_restart`
- [ ] `test_approval_decision_and_deferred_results_survive_restart`
- [ ] `test_duplicate_approval_decision_is_idempotent`
- [ ] `test_conflicting_approval_decision_returns_conflict`
- [ ] `test_expired_approval_cannot_resume`
- [ ] `test_terminal_message_history_status_and_event_commit_atomically`
- [ ] `test_late_attempt_cannot_overwrite_outcome_unknown`
- [ ] `test_retry_creates_one_new_attempt_under_concurrency`
- [ ] `test_unknown_mutating_operation_is_not_automatically_retried`
- [ ] `test_cancel_waiting_interaction_closes_pending_calls`

### 4.3 工具与交互测试

- [ ] `test_bash_cannot_read_or_write_outside_workspace`
- [ ] `test_bash_policy_cannot_be_bypassed_by_option_order_or_child_interpreter`
- [ ] `test_approved_file_write_rejects_a_changed_target`
- [ ] `test_approval_executes_the_exact_previewed_args_hash`
- [ ] `test_multiple_deferred_questions_are_resolved_by_tool_call_id`
- [ ] `test_history_trimming_keeps_complete_tool_call_groups`

### 4.4 前端浏览器测试

- [ ] 请求 body 不再包含 provider/model/reasoning authority 字段。
- [ ] 项目切换发生在 session 初始化中途时，不会在新项目创建旧请求的孤儿 session。
- [ ] 多 pending item 分别显示并绑定决定/回答。
- [ ] timeline 分页与 event hard cap 不产生重复回答。
- [ ] DOMPurify 不可用时 assistant 内容按纯文本显示。

### Stage 0 验收

- 新增测试必须因上述真实缺口失败，而不是因夹具错误失败。
- 在 `docs/implementation/rebuild-progress.md` 记录 RED 命令和失败摘要。
- 不删除或放宽已有通过测试。

## 5. Stage 1：Provider 权威边界和公开 DTO

目标：先消除伪成功、配置错配和内部 history 暴露。

### 5.1 HTTP 请求模型

- [ ] 为 Agent endpoints 建立 Pydantic request/response model，建议放在 `backend/agent_contracts.py`。
- [ ] `POST /messages` 只接受 `request_id`、`content`、`chapter_id` 和有界 `context`。
- [ ] 对 `provider`、`model`、`reasoning_effort`、`base_url`、`tool`、`intent`、`arguments`、`confirm` 等字段返回 400，不静默忽略。
- [ ] 对 request ID、chapter ID、title 和所有字符串字段增加明确长度上限。

### 5.2 Provider 配置快照

- [ ] 在服务端一次读取并验证 provider、base URL、model、reasoning、timeout 和 secret source。
- [ ] 确保 base URL、model 和密钥属于同一个 normalized provider；不再把请求 provider 与另一份 settings URL 混用。
- [ ] 将配置的 `timeout_seconds` 传入 PydanticAI 使用的 HTTP client。先检查当前锁定版本 `pydantic-ai-slim==2.43.0` 的本地 API，再实现，不猜测参数名。
- [ ] `fake/test` 仅由测试构造 `AgentService(model_factory=...)` 注入。生产 `_default_model_factory` 遇到它们必须返回明确配置错误。
- [ ] provider 错误日志只写稳定 code、provider 和 correlation ID；不要 `logger.exception` 持久输出可能包含 provider body/headers 的异常对象。

### 5.3 公开 DTO

- [ ] 为 session、turn、event、pending interaction 建立 allowlist DTO。
- [ ] `message_history`、deferred results、lease token、内部错误、provider raw payload 永不进入 timeline HTTP 响应。
- [ ] pending approval 只公开经过裁剪和脱敏的 args、server preview、operation ID、risk、expiry 和 version。
- [ ] `AgentStore` 的内部 row mapper 与 HTTP public mapper 分开，避免再次直接返回数据库字典。

### Stage 1 验收

```bash
PYDANTIC_AI_NO_BANNER=1 .venv/bin/python -m pytest -q \
  tests/test_agent_rebuild.py -k 'provider or public or contract or history'
```

- fake provider 无法由 HTTP 激活。
- provider/base URL/model/secret/timeout 来自同一配置快照。
- timeline JSON 中不存在 `message_history`。
- 前端发送合同同步更新并通过浏览器测试。

## 6. Stage 2：Durable run、attempt、approval 和原子终态

目标：把当前进程内 task 控制改为 SQLite 为事实来源，同时保持当前单 runtime。

### 6.1 增量 schema

在 `AgentStore._initialize()` 中添加幂等迁移，建议至少包含：

- `agent_v2_attempts`
  - `id/project_id/session_id/turn_id/run_id/attempt_no/trigger/status`
  - `base_history_json/result_history_json/deferred_results_json`
  - `worker_id/lease_token/lease_expires_at`
  - `error_code/error_message/created_at/started_at/completed_at`
  - `UNIQUE(turn_id, attempt_no)`，并保证同一 turn 同时最多一个 queued/running attempt。
- `agent_v2_interactions`
  - `id/batch_id/project_id/session_id/turn_id/attempt_id/tool_call_id/tool_name`
  - `args_json/args_hash/preview_json/kind/status/version/expires_at`
  - `decision_json/resume_attempt_id/created_at/resolved_at`
  - `UNIQUE(project_id, turn_id, tool_call_id)`。
- `agent_v2_operations`
  - `operation_id/project_id/turn_id/attempt_id/tool_call_id/tool_name/args_hash`
  - `status` 至少包含 `planned/running/applied/failed/outcome_unknown/reconciled`
  - `result_json/error_json/created_at/updated_at`。

现有 session/turn/event 数据必须保留。迁移测试要覆盖旧库只有当前表和缺少新列两种情况。

### 6.2 数据库状态机

实现显式允许转换：

- `queued -> running | canceled`
- `running -> waiting_user | succeeded | failed | canceled | outcome_unknown`
- `waiting_user -> queued | canceled | expired`
- terminal turn 只能通过显式 retry 创建新 attempt；不能直接覆写为 running。

所有转换使用事务条件更新或 version CAS。非法转换返回稳定 409，不只写日志后继续。

### 6.3 Durable supervisor

- [ ] HTTP submit 在一个事务中创建 turn、initial attempt 和 queued event，然后返回 202。
- [ ] supervisor 从数据库 claim queued attempt，使用 `BEGIN IMMEDIATE`、worker ID、随机 lease token 和 expiry。
- [ ] 定期 heartbeat lease；进程重启后 queued 仍可 claim，过期 running 进入 `outcome_unknown`。
- [ ] 不再把 `_tasks`、`_tokens` 或 `asyncio.Condition` 当作顺序和恢复的事实来源；它们只能做本进程优化。
- [ ] 同 session FIFO 由数据库查询和 claim 条件保证，多 worker 下不能永久等待进程内 condition。

### 6.4 Durable deferred interaction

- [ ] harness 返回 deferred 后，在同一事务中写 attempt history、interaction rows、turn waiting 状态和 `approval_required/question_required` 事件。
- [ ] 作者决定按 interaction ID/tool call ID + version 提交；相同决定幂等，冲突决定返回 409，过期返回明确状态。
- [ ] 所有 items 解决后，只创建一个 `approval_resume` attempt；其 `deferred_results_json` 必须持久化。
- [ ] 重启后 supervisor 从 attempt row 恢复 history 和 deferred results，不重新发送原 prompt。

### 6.5 原子 finalize 与 unknown

- [ ] success finalize 在同一事务内写 assistant text、turn/attempt succeeded、session history、usage 和 final event。
- [ ] failure/cancel finalize 同样受 lease 和当前状态约束。
- [ ] late worker lease 失效后不能追加 completion event或覆盖 unknown。
- [ ] `assistant_message_completed` 不得先于可恢复的成功事实提交。
- [ ] mutating operation 在无法证明结果时进入 operation/turn `outcome_unknown`；普通 retry 必须拒绝，直到 reconcile 或作者明确开始新请求。

### Stage 2 验收

- approval 后任意一个持久化步骤处模拟崩溃，重启后都不会丢决定或重复执行。
- 两个服务实例争抢同一 attempt 时只有一个获得 lease。
- late success/failure 均不能覆盖已恢复的 unknown。
- 旧 Agent 文件不被恢复为并行 runtime。

## 7. Stage 3：工具边界和审批绑定

目标：使“作者看到并批准的内容”与“系统实际执行的内容”完全一致。

### 7.1 Bash 决策

推荐方案：

- [ ] 从默认 model-visible registry 移除 `run_bash`。
- [ ] 用明确的只读/有界能力替代常用命令，例如 Git status/diff、文件搜索和 runtime preflight。
- [ ] 如产品仍要求通用 Bash，必须置于显式实验开关后，并在独立隔离环境执行：只读或读写挂载当前 workspace、无宿主根目录、无 provider secret、默认禁网、固定可执行文件集合、进程组取消和资源上限。

不得把 `HOME=workspace`、`cwd=workspace` 或字符串黑名单称为 filesystem sandbox。

### 7.2 严格 schema 与结果边界

- [ ] 创建所有工具参数的共同基类，设置 `ConfigDict(extra="forbid")`。
- [ ] 对任意嵌套 payload 设置深度、item 数、key 长度和序列化总量限制。
- [ ] `_bounded` 和 `_public_value` 改为全局预算 walker，或者先安全序列化再按总预算生成明确 truncated envelope。
- [ ] 超限时返回显式 `payload_too_large`，不要无提示地产生不完整写入参数。

### 7.3 Preview/execute 绑定

- [ ] preview 生成 canonical args JSON、args hash、目标 fingerprint 和预期 after hash。
- [ ] interaction row 保存该事实；resume 时从数据库读取，不接受浏览器重传工具参数。
- [ ] `write_file`/`apply_patch` 执行前强制比较当前 before hash，即使模型原始调用没有提供 `expected_hash`。
- [ ] hash 变化时 interaction 进入 stale，生成新 preview 并要求重新审批。
- [ ] `stage_story_change` 保持只创建 pending proposal；不得在工具内直接接受/应用正典。

### 7.4 Operation journal

- [ ] 文件写入先写 `planned/running`，执行后用 after hash证明 `applied`。
- [ ] 重启 reconcile 只在可证明目标状态时补记 applied；无法证明则保持 unknown。
- [ ] 通用 Bash 无法普遍 reconcile，因此 unknown Bash operation 不得提供“一键重试”。

### Stage 3 验收

- workspace 外读写、符号链接逃逸和子解释器绕过均失败。
- 作者批准后修改目标文件，旧批准不能执行。
- event、tool result 和数据库 history 均满足总量上限。
- provider secret 不出现在子进程环境、命令输出投影或日志。

## 8. Stage 4：Conversation history、deferred question 和 SSE 容量

目标：保证长会话和复杂工具轮次仍然可恢复、可解释且资源有界。

### 8.1 History

- [ ] 按完整 PydanticAI request/response/tool-call group 裁剪，不再固定 `del raw[:2]`。
- [ ] 同时实施消息数、序列化字节数和 provider input token 三层预算。
- [ ] 只在 success finalize 后提交 session history；waiting interaction 保存 attempt-local history。
- [ ] 将裁剪前后消息数、字节数、token 估算和原因保存为安全诊断元数据，不进入模型正文。

### 8.2 多 deferred calls

- [ ] approval/question 都按 item/tool call ID 处理。
- [ ] UI 为每个 question 保存独立答案，不使用一个全局 `agentPendingAnswer` 代表多个问题。
- [ ] 如果产品决定一次只允许一个 blocking question，则在 harness/registry 明确拒绝多个并新增稳定错误，不得静默只回答第一项。
- [ ] batch 未全部解决时不创建 resume attempt。

### 8.3 Event 和 SSE

- [ ] `list_events` 增加 `after` + `limit`，返回 `has_more/next_cursor`。
- [ ] timeline 的 turns/events 都有服务端 hard cap；前端只保留最近有界窗口。
- [ ] assistant delta 做有界合并，避免每个 token 一次 SQLite transaction。
- [ ] stream 订阅前只验证 session identity，不预加载并丢弃整份 timeline。
- [ ] heartbeat 保持非持久化；响应补齐 `Cache-Control: no-cache, no-transform`。
- [ ] 断线恢复先分页补齐缺失事件，再继续 stream，不跳过 cursor gap。

### Stage 4 验收

- 10,000 个历史事件不会产生无界 timeline 响应或浏览器内存增长。
- history 裁剪后的下一轮模型调用仍具有合法工具协议。
- 多问题、多审批、部分决定、刷新和重启都能恢复原 tool call 绑定。

## 9. Stage 5：前端生命周期、安全渲染和作者体验

目标：前端只投影服务端事实，不制造权限或状态。

- [ ] 从 `sendAgentMessage()` 删除 provider/model/reasoning 字段。
- [ ] session 初始化 promise 绑定 project generation；项目切换后旧 promise 不得创建、选择或合并任何 session。
- [ ] pending interaction 使用 interaction ID/version 提交，并分别展示 stale/expired/conflict/resolved。
- [ ] `agentMergeTimeline()` 对 turns/events 设置硬上限，并正确处理分页窗口。
- [ ] transport reconnect 与 model failure 分开显示。
- [ ] sanitizer 不可用时使用 `escapeHtml()` 纯文本回退，绝不返回 marked 生成的未清理 HTML。
- [ ] 补齐焦点进入/返回、Escape、ARIA expanded/controls、waiting composer 和移动端键盘行为。

### Stage 5 验收

Playwright 至少覆盖：

- 普通流式成功；
- provider 明确失败；
- 审批 preview、stale 和恢复；
- 多 question 或明确的 single-question 限制；
- 项目/session 切换期间迟到 HTTP/SSE；
- cursor gap 分页恢复；
- sanitizer fallback；
- 390px 宽度无横向溢出。

## 10. Stage 6：文档、真实 canary 和最终门禁

### 10.1 文档纠偏

- [ ] 更新 `docs/implementation/rebuild-progress.md`，明确本方案各阶段实际完成状态和命令结果。
- [ ] 对旧的“完成”记录追加 superseding correction，不让历史结论继续代表当前实现。
- [ ] 更新 Agent API、事件、状态转换、interaction version 和分页合同。
- [ ] 记录 Bash 的最终产品决策：移除、实验开关或真实沙箱。
- [ ] 检查 backup/project deletion 对新增 v2 表的覆盖。

### 10.2 全量验证

```bash
PYDANTIC_AI_NO_BANNER=1 .venv/bin/python -m pytest -q tests/test_agent_rebuild.py
.venv/bin/python -m pytest -q tests/test_story_state.py tests/test_story_api.py
.venv/bin/python -m pytest -q
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run build
npm --prefix frontend run test:browser
.venv/bin/python -m py_compile backend/*.py
docker compose config --quiet
git diff --check
```

若 `frontend/src-tauri` 后续存在，再从该目录执行 `cargo fmt --check`；不存在时记录为无目标，不伪造通过。

### 10.3 真实 provider canary

在作者已提供有效配置且明确允许产生一次外部请求时执行：

1. 普通连续两轮对话；
2. 一次只读工具调用；
3. 一次可变更工具审批后拒绝；
4. 一次审批后安全执行并验证 operation journal；
5. SSE 中断与 cursor 恢复；
6. provider 401/429/timeout 或可控失败投影。

不得使用 `fake/test` 结果替代真实 canary。凭据、网络或余额不可用时记录精确阻塞和已完成的 deterministic 证据。

## 11. 推荐提交顺序

为降低审查风险，建议按以下独立提交交付：

1. `test(agent): capture reviewed provider dto durability and sandbox gaps`
2. `fix(agent): make provider selection server authoritative`
3. `fix(agent): publish allowlisted session turn and event dto`
4. `feat(agent): add durable attempts interactions leases and cas`
5. `fix(agent): finalize turn history and events atomically`
6. `fix(agent): bind approvals to previewed operations`
7. `security(agent): remove or isolate model-visible bash`
8. `fix(agent): enforce aggregate payload and timeline limits`
9. `fix(agent-ui): harden session lifecycle pagination and interactions`
10. `docs(agent): supersede stale completion claims and record canary`

不要把多个阶段压成一个大提交，也不要通过恢复旧 runtime 文件减少工作量。

## 12. 最终完成条件

只有同时满足以下条件，才能将本方案状态改为“已完成”：

- 所有 Stage 0 RED 测试已转 GREEN，且未删除或弱化断言。
- HTTP 无法激活 fake provider，也无法错配 provider/base URL/key。
- timeline/API 不包含内部 message history 或 provider 原始数据。
- approval/question/queued attempt 可跨重启恢复，重复决定和迟到 worker 有 CAS/lease 保护。
- success/failure/cancel/unknown 终态事务一致，unknown 副作用不会自动重放。
- Bash 已移除、默认关闭或处于真实 workspace sandbox；字符串黑名单不作为主要防线。
- 工具、事件、assistant output、history 和 timeline 都有可验证的总量上限。
- 项目隔离、备份、恢复和删除覆盖新增 Agent 表。
- Python、前端、浏览器、Compose 和静态门禁全部通过。
- 真实 provider canary 通过，或以环境阻塞形式准确记录；不得以 fake 成功替代。

## 13. Luna 开始实施时的第一步

1. 完整阅读 `AGENTS.md`、`RTK.md`、`PRODUCT.md` 和本方案。
2. 运行并记录第 2 节基线，确认没有把现有用户修改当成待清理内容。
3. 从 Stage 0 的 provider、public DTO、approval restart 三组 RED 测试开始。
4. Stage 1 完成前不扩充工具；Stage 2 完成前不做视觉装饰；Stage 3 未完成前不启用通用 Bash。
5. 每阶段结束更新 progress，并列出尚未满足的完成条件。


---

# 2026-09-15 全面评审校准：发布级修复执行计划

> 本附录是本轮全面评审后的执行版本。它保留上面的耐久化重建方案，但覆盖其中已经过时的基线、优先级和部分决策。后续实施以本附录的 P1/P2 顺序为准；原方案中尚未被本附录提及的约束继续有效。

## A. 本轮评审结论

当前实现不是“没有能力”，而是已经具备较完整的 Agent 骨架：65 个工具已注册，Provider 凭据按 provider 外置保存，Agent session/turn/attempt/event/interaction 已落 SQLite，工具参数有 Pydantic 校验，前端有 SSE 重连和 DOMPurify 投影，Skill 已能发现和读取。

但当前不能标记为发布级，原因是以下缺陷会直接影响正确性或安全边界：

| 优先级 | 缺陷 | 影响 | 发布判断 |
| --- | --- | --- | --- |
| P1 | 跨 worker 的等待取消没有携带 lease | 一个进程可能取消另一个 worker 正在执行的 attempt | 必须修复 |
| P1 | cancel_requested 与成功 finalize 存在竞态 | 用户已停止的请求仍可能显示成功并写入回答 | 必须修复 |
| P1 | run_bash 可通过隐藏路径读取 .env、.git/config 等 | Provider 密钥和仓库凭据可能进入模型、事件和持久化历史 | 必须修复 |
| P2 | Enter 可绕过按钮禁用并重复排队 | 产生多个 turn，停止操作可能命中错误的 turn | 必须修复 |
| P2 | run_bash 在 ask/auto 下不能进入审批流 | 授权模式和工具可见性不一致，不符合用户理解的 Codex 语义 | 必须决策并统一 |
| P2 | Skill 只有发现/读取兼容，allowed-tools 未执行，缺少用户级目录 | 不能宣称兼容通用 Agent Skill | 必须明确支持矩阵并补齐核心兼容 |
| P2 | 授权模式是 attempt 快照，但 UI 没有明确告知 | 用户切换到完全访问后，等待中的请求仍继续要求批准 | 必须明确语义或安全升级 pending interaction |
| P2 | canonical mutation 与 narrative candidate 的提交策略不一致 | 用户无法预测哪些写入需要审阅，容易误以为“完全访问”失效 | 必须建立策略矩阵 |
| P3 | 模型构造异常时可能不执行 client close | 长时间运行后存在资源泄漏风险 | 发布前修复 |
| P3 | event/history 没有保留和压缩策略 | 长会话可能持续放大 SQLite 与前端内存 | 发布前补门禁 |

本轮全量基线已经复核通过：Python 233 passed, 1 warning；前端 typecheck、unit、build、browser 39 passed；py_compile、Compose config、git diff --check 均通过。这个结果只说明现有覆盖内没有回归，不能抵消上表中的缺失测试和已复现竞态。当前没有发起真实 Provider 请求，因此真实额度、认证、网络和 OpenCode Go canary 仍是发布前环境门禁。

## B. 发布级不变量

实施期间必须保持以下不变量，任何实现若破坏其中一条都不得合入：

1. 一个 attempt 只有持有匹配 worker_id、lease_token、lease_expiry 的 worker 才能改变运行中事实；等待中的本地协程不能凭空 finalize 别人的 attempt。
2. 对用户可见的 Stop 语义采用“取消请求获胜”：取消一旦以 CAS 写入，后续 success finalize 必须失败；已经发出的外部副作用无法证明时进入 outcome_unknown，不能伪造成功或自动重放。
3. run_bash 的“完全访问”只代表绕过交互式批准，不代表绕过 workspace、敏感路径、资源和输出边界。
4. Provider secret 不得出现在命令环境、tool result、event payload、SQLite history、日志或公开 HTTP DTO 中。
5. 授权模式只能收紧工具能力，不能由模型、Skill、浏览器请求参数或 prompt 自行提升。
6. Skill 内容是上下文和工作流，不是权限授予；allowed-tools 只能进一步收窄工具集合，不能绕过会话授权。
7. 正典变更、候选草稿、审阅/批准的关系必须由产品策略矩阵明确；不能用一个笼统的“成功”状态代替。

## C. 分阶段修复计划

### Phase 0：冻结事实，先补 RED 测试

本阶段只新增或调整测试夹具，不改生产行为。每组测试先单独运行并确认失败原因是当前缺陷，而不是 fixture 错误。

后端新增/补充：

- test_cancelled_waiter_cannot_finalize_remote_claim：服务 A 的 _run_turn 在等待顺序时被取消，服务 B 已持有同一 attempt lease，A 不得将 B 的 attempt 改为 canceled。
- test_cancel_requested_attempt_cannot_finalize_success：running attempt 先记录 cancel_requested，旧 lease 后续 finalize success 必须失败，turn 不得显示 succeeded。
- test_cancel_running_attempt_has_explicit_terminal_or_unknown_semantics：区分本地计算取消和已发生外部副作用，禁止模糊 success。
- test_run_bash_rejects_hidden_and_sensitive_paths：至少覆盖 .env、.env.local、.git/config、SSH/cloud credential、workspace 外路径、符号链接和子解释器路径。
- test_run_bash_sensitive_output_is_not_persisted_or_exposed：工具结果、公开 event、timeline 和模型下一轮输入均不得包含测试 secret。
- test_run_bash_approval_uses_exact_previewed_command：批准后执行的 canonical argv/hash 与 preview 一致，浏览器不能替换参数。
- test_authorization_mode_full_skips_approval_but_keeps_policy_checks：完全访问不再卡在 pending，但仍拒绝敏感路径和越界路径。
- test_waiting_interaction_uses_attempt_authorization_snapshot：模式切换不会静默改变已运行 attempt，并返回明确的当前授权快照。
- test_skill_allowed_tools_only_narrows_registry：Skill 不能通过 allowed-tools 获得会话未授予的工具。
- test_agent_model_construction_failure_closes_client：Agent/client 构造或 schema 注册异常也执行 close。

前端/browser 新增：

- agentSendOnKeydown_does_not_queue_while_busy：运行中 Enter 不创建第二个 turn。
- agentStop_targets_current_running_turn：有 queued/running 状态时 Stop 只作用于真正运行的 attempt。
- full_access_executes_without_confirmation：完全访问下不会显示“需要你的确认”。
- pending_authorization_mode_is_explained：切换模式后，等待中的 interaction 显示“按本次请求快照执行”，避免误以为设置没有生效。

验收：上述测试在当前代码中对已确认缺陷失败；失败摘要记录到 docs/implementation/rebuild-progress.md，不删除或放宽已有测试。

### Phase 1：修复 lease、取消和终态 CAS（P1）

涉及 backend/agent_service.py、backend/agent_store.py 以及 durable tests。

1. 修复 _run_turn 在 _wait_for_turn_order() 返回 false 时的分支：
   - 若当前协程拥有 attempt lease，调用带 lease 条件的终态转换；
   - 若不拥有 lease，只调用 durable cancel_attempt()，不能直接 finalize_terminal()；
   - 已被其他 worker claim 的 queued/running attempt 不得被本地 waiter 改写。
2. 将 cancel_requested 加入成功/失败 finalize 的 CAS 条件；取消获胜后 finalize 返回稳定的 canceled/outcome_unknown 结果，而不是继续提交 assistant success。
3. 把状态转换集中为显式状态机：queued -> running/canceled、running -> waiting_user/succeeded/failed/canceled/outcome_unknown、waiting_user -> queued/canceled/expired；非法转换返回稳定冲突，不靠调用方猜测。
4. 为 cancel、finalize、lease expiry 和 retry 写事件顺序测试，确保 terminal event 只有一个，迟到 worker 不覆盖终态。
5. 对已开始的 mutating operation 保留 outcome_unknown，不因为用户点击 Stop 就声称文件/正典绝对没有改变；提供 reconcile 或作者明确新请求的入口。

Phase 1 通过标准：双 service/双 worker 竞争、取消与 finalize 交错、lease 过期和重启恢复均不会产生“取消后成功”或“远程 attempt 被本地取消”。

### Phase 2：修复 run_bash 的隐私边界和批准绑定（P1/P2）

涉及 backend/agent_tools.py、backend/agent_harness.py、backend/agent_contracts.py、授权测试。

1. 抽出全局 SensitivePathPolicy，同时服务普通文件工具和 run_bash 参数；不要让 Bash 的命令参数绕过 _workspace_path() 的隐藏路径规则。
2. 默认拒绝敏感路径和敏感文件名模式，包括 .env*、.git/*、私钥/凭据目录、云配置和已知 secret 文件；对符号链接按真实路径检查。
3. 对 cat、rg、sed、head、tail、python -c、node -e 等读取绕过路径建立 argv 级测试。继续保持 direct argv/allowlist，禁止通过 shell 拼接、选项重排或子解释器重新获得任意 shell。
4. 在 tool result、event mapper、assistant history 之前加入统一脱敏/拒绝层。检测到敏感输出时优先阻止读取；无法阻止的错误文本也不得原样持久化。
5. Preview 保存 canonical argv、args hash、目标 fingerprint、风险级别和 expiry；批准时只执行服务端保存的 preview，不接受前端重传的 command。
6. 统一授权矩阵：
   - ask：低风险只读可执行，高风险/写入产生 interaction；
   - auto：按已定义风险阈值自动执行，超过阈值仍进入 interaction；
   - full：不产生交互式批准，但仍执行所有 workspace、敏感路径、资源和审计约束。
7. 推荐让 run_bash 在 ask/auto 中作为受限高风险工具可见并能进入审批；若最终坚持 full-only，必须在 UI、API 和 Skill 能力矩阵中明确写成“命令工具不可申请批准”，不能再显示成通用 Codex 授权。

Phase 2 通过标准：用假 secret 验证它既不会被命令读出，也不会出现在 event/history/模型上下文；完全访问能真正执行允许的命令，仍不能越界或读取敏感文件。

### Phase 3：前端 turn 生命周期和 Stop 语义（P2）

涉及 frontend/app.js、browser tests 和 Agent 面板状态文案。

1. sendAgentMessage() 与 agentSendOnKeydown() 共用同一个 canSubmit 守卫，agentBusy 或 waiting interaction 时禁止再次创建 turn；按钮 disabled 不能作为唯一防线。
2. 明确当前运行 turn 的选择器，不能使用“按数组倒序取最新 active turn”替代服务端 current attempt。queued turn 存在时 Stop 必须命中 running turn。
3. 将 submit、stop、retry、resume 的状态改为服务端事实投影；重复点击使用 request ID 幂等处理，并在 UI 中区分 queued/running/waiting_user/canceled/unknown。
4. 用 browser gate 覆盖 Enter 重入、快速点击、刷新、SSE 断线、项目切换和 queued/running 并存。

Phase 3 通过标准：一次用户发送最多产生一个活动 turn；Stop 后 UI 不会继续等待错误 turn，也不会把后续迟到事件投影到新会话。

### Phase 4：授权、Skill Runtime 和 mutation policy 统一（P2）

涉及 backend/agent_authorization.py、backend/agent_skills.py、工具注册和设置 UI。

1. 固化授权矩阵和 attempt snapshot 语义：运行中的请求继续使用创建时快照；设置页切换只影响下一次请求，并在 pending 卡片显示该事实。若要升级 pending interaction，必须走显式、可审计、带 CAS 的“批准当前请求”动作，不能隐式改权限。
2. Skill Runtime 增加通用兼容层：
   - 支持 workspace 与用户级标准 Skill 根目录，并记录来源、优先级和冲突规则；
   - 兼容标准 SKILL.md front matter、描述、资源引用和 allowed-tools；
   - allowed-tools 只做交集收窄，不能授予 full、写入或 Bash 权限；
   - 默认只发现、读取和注入技能说明；脚本不自动执行；若将来支持脚本，必须作为单独能力进入同一授权/沙箱/审计链；
   - 对不兼容字段给出稳定 diagnostics，而不是静默声称“通用兼容”。
3. 建立 mutation policy matrix：
   - 只读查询：直接返回；
   - 生成方向、提纲、草稿、审计和 narrative candidate：保留候选/作者提交，不因 full 自动伪装成正典；
   - 明确的 canonical entity/fact/relationship 变更：按授权模式自动提交或要求批准，但写入 Story Commit；
   - 所有策略都要对应 event、operation journal 和 UI 文案。
4. 补齐设置页与 Agent 面板的一致性：当前 provider/model/key source、授权模式、Skill 来源、Bash 可用性都从同一服务端快照读取；切换 provider 时不能复用旧 key 已配置状态或旧模型名称。

Phase 4 通过标准：设置页、Agent、Skill descriptor、tool registry 对 provider、model、key、授权和工具可见性给出同一份事实；通用 Skill 文档可被发现和读取，但不会偷偷扩大权限。

### Phase 5：资源释放、事件保留和发布验证（P3/Release）

1. 调整 AgentHarness 的 try/finally 边界，确保模型实例、HTTP client 和流式响应在构造失败、工具 schema 失败、取消、timeout、provider error 下都释放。
2. 为 event/history 增加保留、分页和压缩策略：公开 timeline 只返回有界 DTO；旧 event 可归档，但 operation、approval 和 outcome_unknown 事实不能删除。
3. 对 provider 做一次明确允许的真实 canary：OpenCode Go 需验证实际请求头（HTTP-Referer、X-Title、User-Agent、x-opencode-session）、配置 key 归属、401/429/timeout 映射和一次只读工具调用。没有有效额度或网络时，记录精确阻塞，不用 fake 结果替代。
4. 更新 docs/implementation/rebuild-progress.md、Agent API/事件文档、Skill 支持矩阵和 docs/audits/，把旧的“完成”结论改成实际状态。

## D. 验证门禁

每个 Phase 都执行 RED -> 最小实现 -> GREEN -> 全量回归。最终命令为：

    .venv/bin/python -m pytest -q
    npm --prefix frontend run typecheck
    npm --prefix frontend test
    npm --prefix frontend run build
    STORYIDE_BROWSER_URL=http://127.0.0.1:8765 npm --prefix frontend run test:browser -- --reporter=line
    .venv/bin/python -m py_compile backend/*.py
    docker compose config --quiet
    git diff --check

发布前必须额外证明：

- 双 worker 取消/lease/finalize 竞态测试通过；
- .env、.git/config、凭据、符号链接和越界路径测试通过，且假 secret 未进入 event/history；
- 完全访问不再产生无意义批准卡片，ask/auto 的高风险工具有可恢复 interaction；
- Enter 重入和 Stop 错 turn 测试通过；
- Skill 兼容矩阵、allowed-tools 收窄和脚本不自动执行测试通过；
- 真实 Provider canary 已通过，或将确切环境阻塞写入 progress；
- git status 中的已有用户修改未被覆盖，未恢复旧 Agent 为并行 runtime。

## E. 推荐提交顺序与回滚

建议拆成以下小提交，便于逐阶段审查和回滚：

1. test(agent): capture lease cancellation and bash privacy races
2. fix(agent): make cancellation and finalization lease-safe
3. security(agent): enforce sensitive path and output boundaries
4. fix(agent): make authorization modes and bash approval consistent
5. fix(agent-ui): prevent duplicate turns and target stop correctly
6. fix(agent): align skill runtime and mutation policy
7. fix(agent): close model resources and bound event retention
8. docs(agent): record release gates and provider canary

每个提交都必须保留可运行的测试；若某阶段失败，回滚该阶段提交即可，不得通过删除数据库、清空 provider vault、重置工作树或恢复旧 runtime 来“修复”测试。

## G. 2026-09-15 上下文窗口与 Harness 收敛控制补充

本补充承接用户对 LoopGain/Plan-and-Execute 的建议，优先实施两项低风险、可验证的 Harness 能力，并修复 Provider context window 未进入 Agent 运行时的问题。

### 已实施

1. Provider context metadata：模型目录解析 `context_length/context_window/max_output_tokens`，写入全局 settings 的非敏感字段；queued attempt 固定 `context_window` 与 `max_output_tokens` snapshot，模型工厂和 usage limits 都使用该 snapshot，历史裁剪和当前选区 context budget 随窗口变化，未知窗口继续使用有界 fallback。
2. 重复调用熔断：规范化 tool name + args 生成签名；连续第二次相同签名停止当前 run；连续第三次空 retrieval-like result 停止当前 run；熔断是 harness terminal signal，不转换成可恢复的 ModelRetry。
3. 计划—执行边界：复杂/变更型 prompt 在模型调用前生成轻量、确定性的 `execution_plan` envelope，并按 inspect → execute/synthesize → verify 注入 instructions、发布事件和 UI 工作过程。简单单步问题保留 direct mode。当前不额外启动隐藏 planner 模型，避免额外请求与审批恢复复杂度；未来可把便宜 planner 的结构化结果填入同一 envelope。
4. 优雅降级：usage limit 或 loop circuit 打开时保留已经产生的 assistant partial text，并以显式 `degraded/partial_text` 事件字段交给 UI；不在达到上限后伪造“已完成”，也不为总结再偷偷发起一次不可控模型请求。

### 本阶段验收

- RED → GREEN：`tests/test_agent_context_budget.py`、`tests/test_agent_loop_guard.py`、`tests/test_agent_planning.py`（**14 passed**）。
- Python full：`247 passed`；frontend typecheck/unit/build：通过；browser：`39 passed`；py_compile、Compose config、diff check：通过。
- 仍保留 request/tool hard backstop，当前默认 48 requests/96 tool calls；上下文窗口只负责请求 envelope，不被误当成循环次数或正确性证明。

## F. 当前剩余实施边界

本轮已经完成 G 所列的 Provider context budget、循环熔断、轻量计划 envelope，以及后续的计划阶段硬约束；下一轮仍应从 Phase 0 的 P1 RED 测试开始，不能把剩余风险当作已发布能力：

1. test_cancelled_waiter_cannot_finalize_remote_claim；
2. test_cancel_requested_attempt_cannot_finalize_success；
3. test_run_bash_rejects_hidden_and_sensitive_paths。

这三组测试确认后，再按 Phase 1 -> Phase 2 -> Phase 3 的顺序实施，不先做 UI 装饰或新增 Agent 能力。

## H. 2026-09-15 计划阶段硬约束补充：已实施

浏览器现场证明此前的 `plan_execute` 只有提示词效果：模型可以在没有先读取上下文时连续调用不同参数的 `stage_entity_change`，所以重复调用熔断不会触发，最后仍然落到模型请求上限。本补充把执行计划变成服务端可强制执行的 Harness policy：

1. 复杂/变更型任务先通过只读检查；写入、提案和命令工具在检查前被 `agent_plan_phase_violation` 阻断。
2. 每个计划批次最多 8 个变更工具调用；服务端从 operation journal 带入已完成计数，覆盖审批恢复和重试，`full` 只跳过逐次授权，不扩大该预算。
3. 变更后必须有一次只读验证才能完成最终回答；预算耗尽或阶段违规均保留部分结果并以显式 degraded failure 结束，不伪装成成功。

对应测试：`tests/test_agent_planning.py` 新增“宽泛中文请求分类、写入前检查、变更预算、写入后验证”合同；全量 Python 回归为 **251 passed，1 warning**。
