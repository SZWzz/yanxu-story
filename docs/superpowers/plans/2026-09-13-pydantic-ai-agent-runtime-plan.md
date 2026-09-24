# StoryIDE PydanticAI Agent Runtime 实施计划

> 2026-09-22 入口校准：本文为历史基线/能力参考，不是当前独立待办。实施以 [活动计划索引](README.md) 为准。下文“当前/待实施/实施中”均指原文日期；不得据此重启旧前端迁移或 PydanticAI 建设路线。

日期：2026-09-13
状态：评审修订完成，待实施
对应规格：`docs/superpowers/specs/2026-09-13-pydantic-ai-agent-runtime-spec.md`
目标依赖：`pydantic-ai-slim[openai]==2.43.0`

## 1. 实施目标

把 StoryIDE 当前的关键词单工具 Agent 升级为：

- 可连续调用项目级工具；
- 可持久化展示运行事件；
- 可在作者审批处结束当前 PydanticAI attempt；
- 可在刷新或进程重启后，以新 attempt 恢复同一 StoryIDE logical run；
- 所有正文、正典和 Markdown 写入都经过预览、作者确认、revision 校验、幂等应用和 Story Commit；
- provider、取消、限制和未知结果都有明确状态。

## 2. 实施前不可改变的约束

1. PydanticAI `run_id` 每次 `Agent.run*()` 调用唯一；审批恢复不能复用旧 PydanticAI run ID。
2. StoryIDE `agent_runs.id` 是跨 attempt 的逻辑 run ID；`conversation_id` 绑定 Agent session。
3. PydanticAI history 只从服务端数据库读取，使用 `ModelMessagesTypeAdapter` 无损恢复。
4. SSE 只订阅持久化事件；浏览器断线不能取消后台 worker。
5. 新 Runtime API 使用 `/api/agent/runtime-runs/*`，不覆盖现有 Narrative run facade。
6. `approval_id`、`confirm`、actor、project ID 和 idempotency key 都不是模型参数。
7. 任何会修改正文、正典、规则 Markdown 或章节契约的工具，必须同时通过 PydanticAI approval 和 StoryIDE policy。
8. `outcome_unknown` 不得自动重试或伪装成成功。
9. 每个行为变化先写聚焦失败测试，确认失败后实现最小改动。
10. 每个 Phase 完成后更新 `docs/implementation/rebuild-progress.md` 和 `docs/audits/0.4.20-agent-tool-audit.md`，记录命令、结果和环境阻塞。

## 3. Phase 0：依赖、语义验证和兼容基线

### 3.1 先写失败测试

新增 `tests/test_agent_runtime.py`，至少锁定：

- `pydantic_ai` 可导入，且 `importlib.metadata.version("pydantic-ai-slim") == "2.43.0"`；
- `FunctionModel` 可以产生一次工具调用和最终结果；
- deferred approval 的第二次运行必须使用新 PydanticAI run ID；
- 相同 `conversation_id` 可以跨 attempt；
- `ModelMessagesTypeAdapter` JSON round-trip 保留 tool call/history；
- 测试期间未配置真实 provider 时不访问网络。

先运行测试并记录预期失败。

### 3.2 最小实现

1. 在 `pyproject.toml` 和 `requirements.txt` 增加 `pydantic-ai-slim[openai]==2.43.0`。
2. 记录 PydanticAI MIT 许可证和传递依赖清单。
3. 增加 `STORYIDE_AGENT_RUNTIME=legacy|pydanticai` 解析；初始默认 `legacy`，非法值明确失败。
4. 写一个不连接 StoryIDE 领域层的本地 `FunctionModel` spike，验证：
   - `run_stream_events()`；
   - `DeferredToolRequests` 输出；
   - 新 attempt + 原 history + `DeferredToolResults` 恢复；
   - 尾部 `AgentRunResultEvent` 才是完整结果。
5. 保存当前 `/messages` 和 `/agent/runs/{narrative_run_id}/cancel|retry` 的回归测试。

### 3.3 完成标准

- 新旧 runtime 都可启动；
- spike 证明 pause/resume 的真实语义；
- 默认测试零网络访问；
- 旧 API 基线测试通过。

## 4. Phase 1：持久化模型和稳定事件 DTO

### 4.1 先写失败测试

新增 `tests/test_agent_runtime_store.py`：

- 创建 logical run 时同时创建 attempt 1 和 sequence 1；
- `(run_id, attempt_no)`、`pydantic_run_id`、`(run_id, sequence)` 唯一；
- 同一 run 只能有一个 active attempt；
- 所有读取同时验证 `project_id`；
- 两项目使用相同伪造资源 ID 时不能越界读取；
- message history/deferred requests/usage 可无损 round-trip；
- 新 logical run 能读取同 session 最近一次安全 history；
- failed attempt retry 只能读取 `base_history_json`，不能读取部分/dangling history；
- approval compare-and-swap、同决定重放和冲突决定；
- project delete/backup/restore 覆盖新表；
- Story Commit 快照不包含 Agent runtime 审计表。

### 4.2 实现

1. 新增 `backend/agent_runtime_store.py`，创建并封装：
   - `agent_runs`；
   - `agent_run_attempts`；
   - `agent_events`；
   - `agent_approvals`；
   - `agent_operations`；
   - runtime 请求幂等记录。
2. migration 使用 `CREATE TABLE IF NOT EXISTS` 和显式列检查，支持已有数据库重复启动。
3. sequence 分配与事件插入放在同一事务，并以主键约束兜底。
4. 新增 `backend/agent_events.py`：
   - 定义带 `schema_version` 的 StoryIDE event DTO；
   - 为每类事件定义 allowlist payload；
   - 实现长度限制和 secret/reasoning 脱敏；
   - 禁止直接持久化 PydanticAI event 对象。
5. 扩展 project backup 统计、restore 验证和 delete 回归；不要把 Agent 表加入 Story Commit snapshot。

### 4.3 完成标准

- 数据模型支持 logical run、多个 attempt、审批 batch 和 operation journal；
- 唯一约束和项目隔离测试通过；
- history 可用于下一 Phase 的真实恢复；
- 旧数据库升级测试通过。

## 5. Phase 2：Model/Provider Adapter

### 5.1 先写失败测试

扩展 `tests/test_ai_providers.py` 并新增 `tests/test_agent_models.py`：

- OpenAI 使用 `OpenAIProvider`；
- DeepSeek 使用 `DeepSeekProvider` 并保留 thinking/tool-choice profile；
- GLM/Grok 使用相应官方 provider/profile 或已验证自定义实现；
- MiniMax/OpenCode Go 使用正确 provider 名称的自定义 profile；
- OpenCode Go 固定 headers 和每 session 的 `x-opencode-session`；
- 两项目并发构建 client 时 headers 不串线；
- requested/effective reasoning 和 fallback 原因；
- strict、forced tool choice、thinking、system message、token 字段和结构化输出矩阵；
- 当前 OpenCode Go HTTP 400/JSON-only 兼容行为不回归；
- PydanticAI/OpenAI SDK 异常映射到 StoryIDE 稳定错误码；
- 错误、事件和 repr 不包含密钥或 Authorization。

所有 provider contract 测试使用 fake HTTP transport，不访问公网。

### 5.2 实现

1. 新增 `backend/agent_models.py` 和强类型 `AgentModelRunMetadata`。
2. 从 `backend/ai.py` 读取 provider 设置和 secret，构造每 run 所需 model/client。
3. 能使用官方 provider 的不统一伪装为 `OpenAIProvider`。
4. 为 MiniMax/OpenCode Go 实现最小自定义 provider/profile；只覆盖 contract test 证明必要的行为。
5. 把现有 reasoning normalization 转换为 PydanticAI model settings/profile。
6. 保留 OpenCode Go 已验证的兼容重试，或用测试证明新 SDK 已等价处理后再删除旧分支。
7. 新增统一异常转换函数，覆盖 provider unavailable、timeout、HTTP failure、invalid output、limit 和 cancellation。
8. offline 明确返回 unavailable；fake 使用 `FunctionModel`，不能伪造真实 provider 成功。

### 5.3 完成标准

- provider/profile/header/error contract 全部离线通过；
- 任意 provider 实例都不会跨项目持有错误的动态 header；
- `backend/ai.py` 仍是配置、密钥、reasoning 和产品错误码的唯一来源。

## 6. Phase 3：只读工具、多步 Loop 和后台 Runner

### 6.1 先写失败测试

新增 `tests/test_agent_tools.py` 和扩展 `tests/test_agent_runtime.py`：

- 参数错误在领域服务调用前被拒绝；
- `FunctionModel` 连续读取故事线、人物、关系、世界和图谱；
- tool args 中没有 `project_id`、approval 或 idempotency 字段；
- 两个项目并发运行使用各自 deps/context；
- 相同工具参数第 3 次调用被 policy 阻止；
- 相同空结果第 3 次终止；
- `UsageLimits(request_limit=8, tool_calls_limit=16)` 生效；
- logical run 的 120 秒 active runtime 跨 attempt 累计；
- tool result 被结构化截断且仍是有效 JSON；
- `FunctionToolCallEvent`、tool wrapper 和 `FunctionToolResultEvent` 映射正确；
- `FinalResultEvent` 不提前完成 run；
- worker 租约、取消和进程重启恢复；
- SSE/轮询消费者断开不会取消 worker。

### 6.2 实现工具和 Policy

1. 新增 `backend/agent_policy.py`：
   - project/session/run/attempt 校验；
   - 规范化参数哈希；
   - request/tool/time/repeat limits；
   - cancellation check；
   - server-derived idempotency；
   - model-visible 工具过滤。
2. 新增 `backend/agent_tools.py`，第一批只注册：
   - `get_current_context`；
   - `search_project`；
   - `get_story_entities`；
   - `get_story_relationships`；
   - `get_story_facts`；
   - `get_story_threads`；
   - `get_graph_context`；
   - `get_chapter_contract`；
   - `get_setting_documents`；
   - `get_task_status`。
3. 用 Pydantic args model 替代工具入口处的松散字典校验，领域服务保留业务校验。
4. 对工具结果执行结构化裁剪，记录原始长度、摘要和结果引用。

### 6.3 实现 Runtime 和 Worker

1. 新增 `backend/agent_runtime.py`：
   - 构建 `Agent(..., output_type=[str, DeferredToolRequests])`；
   - 加载可信 history；
   - 显式传入 usage limits、累计 usage 和 cancellation token；
   - 完整消费到 `AgentRunResultEvent`；
   - 持久化 new/all messages、usage 和稳定事件；
   - 捕获并归一化异常。
2. 新增 `backend/agent_runtime_worker.py`：
   - claim/lease/heartbeat；
   - 同一 logical run 单 active attempt；
   - 进程内 cancellation token registry；
   - 启动时恢复过期 lease；
   - 与 SSE 生命周期彻底解耦。
3. 在 app lifespan 启动/停止 worker；关闭时不得把未完成 run 标记成功。
4. `backend/agent.py` 保留 legacy `infer_intent/run_tool/reply`，新 runtime 通过单独服务入口调用。

### 6.4 实现只读 API

新增：

```text
POST /api/agent/sessions/{session_id}/runtime-runs
GET  /api/agent/runtime-runs/{run_id}
GET  /api/agent/runtime-runs/{run_id}/events
GET  /api/agent/runtime-runs/{run_id}/events/stream
POST /api/agent/runtime-runs/{run_id}/cancel
POST /api/agent/runtime-runs/{run_id}/retry
```

创建接口立即返回 `202`。JSON polling 支持 `after_sequence/limit`；SSE 支持 `Last-Event-ID`、heartbeat、no-cache 和断线补发。

不得修改现有：

```text
POST /api/agent/sessions/{session_id}/messages
POST /api/agent/runs/{narrative_run_id}/cancel
POST /api/agent/runs/{narrative_run_id}/retry
```

### 6.5 完成标准

- 一个 logical run 可以真实连续调用多个只读工具；
- 前端连接不是 run 的所有者；
- 刷新、断线和服务重启后状态可查询；
- limits、取消、事件顺序和项目隔离均有自动化测试。

## 7. Phase 4：Deferred Approval 持久化和恢复

### 7.1 先写失败测试

新增审批测试：

- `requires_approval=True` 工具在批准前零副作用；
- `DeferredToolRequestsEvent` 创建完整 approval batch；
- approval 只在尾部结果确认 deferred output 后原子创建；
- attempt 在尾部结果前失败时没有可批准的孤儿 approval；
- attempt 完成后 logical run 为 `waiting_approval`；
- history、deferred requests 和 usage 落库后可跨进程恢复；
- 批次有多个调用时，部分决定不启动 resume；
- 最后一项决定只创建一个 resume attempt；
- resume attempt 使用新 PydanticAI run ID、同一 conversation ID；
- 同决定重复提交幂等，相反决定返回 409；
- 客户端伪造 project、tool args、history、`confirm` 或 `override_args` 无效；
- rejected call 通过 `ToolDenied` 回传模型；
- 等待审批时 cancel 不会执行工具；
- 等待审批超过有效期后不能批准。

先用无领域副作用的测试工具验证完整协议，再接真实应用工具。

### 7.2 实现

1. 在 runtime event mapper 中处理 `DeferredToolRequestsEvent`，先在 worker 内存中收集并规范化 validated calls。
2. 完整消费尾部 `AgentRunResultEvent`；确认最终 deferred output 与事件一致后，在一个事务中创建 approval batch、持久化 history/usage/requests，并进入 `waiting_approval`。
3. 新增审批 API：

```text
POST /api/agent/runtime-runs/{run_id}/approvals/{approval_id}/approve
POST /api/agent/runtime-runs/{run_id}/approvals/{approval_id}/reject
```

4. API 只接受 `decision_version` 和 `author_message`；actor/project 从可信请求上下文解析。
5. 所有 batch 项完成后，由服务端构造 `DeferredToolResults` 并 enqueue 一个 resume attempt。
6. resume 使用 `user_prompt=None`、原 history、累计 usage、同 conversation ID、新 PydanticAI run ID。
7. tool wrapper 同时验证 `ctx.tool_call_approved` 和服务端 approval 绑定。
8. 不接受 PydanticAI `ToolApproved.override_args` 的客户端覆盖。

### 7.3 完成标准

- approval 可暂停、持久化、跨重启恢复；
- 一批调用只恢复一次；
- 不存在客户端绕过审批或跨项目批准的路径；
- 本 Phase 仍不接入真实正典写入。

## 8. Phase 5：领域 Proposal、应用 Saga 和 Story Commit

此 Phase 工作量最大，按 proposal kind 逐项完成；不得一次实现全部后再补测试。

### 8.1 通用 Proposal/Operation 基础

先写失败测试，再实现：

1. 扩展现有 proposals 领域模型，使 payload 可表达：
   - kind；
   - normalized input；
   - before/after；
   - affected resources/files；
   - source revision/fingerprint；
   - conflicts/risks；
   - payload hash；
   - commit message。
2. 新增 `apply_canon_proposal(proposal_id)` 分派器。
3. 在任何领域副作用前创建 `agent_operations(planned)`。
4. 每个步骤落库 progress；完成全部步骤后才能创建 Story Commit。
5. `reconcile` 只能复用原 proposal/hash/idempotency key。
6. `reject_canon_proposal` 是作者 API，不是模型工具。

### 8.2 Chapter update

1. 先写 revision、updated_at、POV、participants、contract、title/status 测试。
2. 实现 `preview_chapter_update`。
3. 接入 `apply_canon_proposal(kind=chapter_update)`。
4. 注入 Markdown 成功/DB 失败和 DB 成功/commit 失败故障，验证补偿或 `outcome_unknown`。

### 8.3 Relationship batch

1. 先写端点项目、方向、重复关系、批次内冲突和全量预验证测试。
2. 实现 `preview_relationship_batch`。
3. 接入 batch operation progress 和幂等 reconcile。
4. 验证任何无效项都不会造成未经记录的半批写入。

### 8.4 Entity merge

1. 先写 aliases、关系、事实、threads、章节 POV/participants 和 Markdown 引用测试。
2. 明确 archived/保留实体策略、自环和重复关系策略。
3. 实现 `preview_entity_merge` 和 apply 分支。
4. 为每类引用迁移记录 progress 和 after state。
5. 故障注入验证补偿、重放和 `outcome_unknown`。

### 8.5 Rule document patch 和 canon reconciliation

1. 先写 path 安全、fingerprint 冲突、patch preview 和 Markdown 写入失败测试。
2. 实现 `preview_rule_document_patch`。
3. 实现 `preview_canon_reconciliation`，只能基于现有冲突和原 revision 生成 proposal。
4. 接入统一 apply/reconcile/Story Commit。

### 8.6 现有 candidate 应用

1. 将以下工具接入同一 approval/policy/operation 语义：
   - `apply_setting_candidate`；
   - `apply_draft`；
   - `promote_draft_to_chapter`。
2. 保留旧 direct UI workflow 的兼容行为，但不得把旧 `confirm:true` 当作新 runtime 的授权凭证。
3. `reject_setting_candidate`、`reject_draft` 保持作者 API 动作。

### 8.7 完成标准

- 五类 proposal 都有 preview → approval → apply → commit 闭环；
- 所有写入都绑定 project、actor、args hash、revision 和 idempotency key；
- 每种跨 SQLite/Markdown 失败都能被判定为 compensated、failed 或 `outcome_unknown`；
- 模型不能绕过确认或自动改写 stale proposal 后继续应用。

## 9. Phase 6：生成工具和完整混合 RAG

### 9.1 先写失败测试

- `get_current_context/search_project` 暴露 lexical/dense/graph/backlink/reranker 状态；
- `get_setting_documents` 返回四份规则 Markdown 的来源和 fingerprint；
- 初始摘要不会让模型误判项目无人物/关系/世界设定；
- RAG/reranker 失败保留 fallback/status/reason；
- prompt 中的项目文档不能扩大工具权限；
- generation 重放不会重复创建 job/candidate/card set；
- generation 不直接写正文或正典；
- generation 的 provider 调用、费用和失败可审计；
- nested provider call 不会绕过 logical run 的 timeout/cancel/usage 规则。

### 9.2 实现 RAG

1. 复用 `ContextBuilder`、`retrieve_story_context` 和 unified graph。
2. 统一工具返回的 provenance、revision/fingerprint 和各检索 channel 状态。
3. 初始摘要只放存在性、关键摘要和当前章节高优先内容，详细数据由工具按需读取。
4. 对模型系统提示明确区分“StoryIDE policy instructions”和“项目数据内容”。

### 9.3 实现生成工具

逐项包装：

- `plan_workflow`
- `generate_setting_candidates`
- `draw_cards`
- `generate_direction`
- `generate_outline`
- `generate_draft`
- `review_continuity`

规则：

- 默认 enqueue 现有 durable Narrative job 并返回 task reference，不在 Agent tool 内阻塞等待另一次模型调用；
- 如果某工具必须同步调用 provider，必须纳入 logical run 的累计 timeout、usage、cancel 和错误审计；
- 服务端幂等键由 logical run、tool call ID 和规范化参数哈希派生；
- 生成结果只进入 staged candidate/card/review，不进入正文和正典；
- 生成/提案工具 `sequential=True`。

`select_card`、`lock_card`、`replace_card` 暂不暴露给模型，继续由作者 UI 触发。

### 9.4 完成标准

- Agent 能说明看到了哪些来源以及各检索通道的贡献；
- RAG 降级透明；
- generation 无重复副作用、无隐形 provider 调用、无自动正典写入。

## 10. Phase 7：前端 Agent Runtime 页面

### 10.1 先写失败测试

扩展 `tests/test_story_ui.py`、新增 `tests/test_agent_ui.py` 和浏览器测试：

- 发送消息走新 runtime endpoint 并处理 202；
- 收到 run ID 后立即订阅事件；
- SSE 失败时从最后 sequence 继续轮询；
- 重复 sequence 不重复渲染；
- 刷新后恢复 running/waiting/succeeded 状态；
- 工具参数/结果默认折叠且经过安全裁剪；
- approval batch 可逐项批准/拒绝；
- “拒绝本次执行”和“永久拒绝 proposal”文案及动作不同；
- requested/effective reasoning 和 fallback reason 可见；
- cancel/retry/reconcile 对应正确 runtime API；
- 旧消息继续渲染 `activity_trace`；
- 侧栏折叠、窄窗口和移动尺寸不溢出。

### 10.2 实现

1. `frontend/app.js` 增加 logical run 状态、event cursor、SSE/poll fallback 和去重 reducer。
2. 新消息提交使用 `/sessions/{id}/runtime-runs`，不再等待完整 assistant reply。
3. 只以持久化 event DTO 更新 UI，不解析 PydanticAI 原始事件。
4. approval 卡片展示服务器保存的 preview、影响范围、revision 和风险。
5. 审批请求只提交 decision version 和 author message。
6. `final_message` 到达后写入/刷新产品会话消息。
7. 对旧会话和 legacy runtime 保留现有渲染路径。

### 10.3 完成标准

- 用户能看到真实处理过程、等待确认、批准/拒绝、失败、取消和恢复；
- 浏览器断线不影响后台 run；
- 刷新后不丢审批卡片或最终消息；
- 不显示原始 thinking、密钥或完整请求头。

## 11. Phase 8：恢复演练、全量验证和默认切换

### 11.1 故障演练

在自动化测试或受控本地环境验证：

- 模型请求中断；
- SSE 中断；
- worker 在只读工具中退出；
- worker 在 waiting approval 后重启；
- worker 在 DB/Markdown/Story Commit 各步骤退出；
- 重复提交消息；
- 重复/冲突审批；
- 两项目并发；
- provider timeout、invalid output、HTTP error；
- reranker 降级；
- legacy 回滚。

### 11.2 验证命令

按顺序运行并把结果写入 progress/audit：

```bash
python -m pytest -q tests/test_agent_runtime_store.py tests/test_agent_runtime.py tests/test_agent_tools.py tests/test_agent_models.py tests/test_agent_api.py tests/test_ai_providers.py
python -m pytest -q tests/test_agent.py tests/test_ai_api.py
python -m pytest -q tests/test_story_api.py tests/test_ai_jobs_rag.py tests/test_story_knowledge.py tests/test_review_backup.py tests/test_story_snapshot_extensions.py
python -m pytest -q
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run build
npm --prefix frontend run test:browser
docker compose config --quiet
git diff --check
```

### 11.3 真实 Provider canary

自动测试继续禁网。由作者显式提供临时环境配置后，至少对计划默认使用的一个真实 provider 执行：

1. 一次只读多工具 run；
2. 一次结构化输出；
3. 一次 approval pause/resume，但使用无破坏性的测试 proposal；
4. 一次 reasoning fallback；
5. 一次主动 cancel。

不得把凭证、原始响应或隐藏 reasoning 写入仓库、测试快照或事件表。

### 11.4 默认切换条件

只有以下全部满足，才把未设置时的默认 runtime 从 `legacy` 改为 `pydanticai`：

- Python 全量测试通过；
- 前端 typecheck/test/build/browser gate 通过；
- Docker 配置通过；
- pause/resume 重启测试通过；
- SQLite/Markdown 故障注入通过；
- 项目隔离、审批伪造和事件脱敏测试通过；
- 至少一个真实 provider canary 通过；
- progress 和 Agent audit 已更新；
- 没有未解释的 `outcome_unknown`。

切换后保留 legacy 一个完整发布周期。回滚只改运行开关，不删除表、不回滚用户故事数据。

## 12. 预计变更文件

```text
pyproject.toml
requirements.txt
backend/agent.py
backend/agent_models.py
backend/agent_tools.py
backend/agent_policy.py
backend/agent_events.py
backend/agent_runtime.py
backend/agent_runtime_store.py
backend/agent_runtime_worker.py
backend/ai.py
backend/main.py
backend/story_state.py
backend/story_narrative.py
backend/story_documents.py
backend/story_backup.py
backend/context_builder.py
backend/story_rag.py
frontend/app.js
frontend/index.html
tests/test_agent_runtime_store.py
tests/test_agent_runtime.py
tests/test_agent_models.py
tests/test_agent_tools.py
tests/test_agent_api.py
tests/test_agent_ui.py
tests/test_agent.py
tests/test_ai_api.py
tests/test_ai_providers.py
tests/test_review_backup.py
tests/test_story_snapshot_extensions.py
frontend/browser-tests/storyide-rebuild.spec.mjs
docs/implementation/rebuild-progress.md
docs/audits/0.4.20-agent-tool-audit.md
```

这是一份预计清单，不授权无关重构。若实现不需要修改某文件，不为匹配清单而改动。

## 13. 推荐提交边界

每个提交都应可独立验证，建议顺序：

1. 依赖、开关和 PydanticAI 语义测试；
2. runtime tables、migration 和 DTO；
3. provider adapter；
4. 只读 tools/policy；
5. detached worker、run API 和事件流；
6. deferred approval/resume；
7. proposal/operation 基础；
8. chapter update；
9. relationship batch；
10. entity merge；
11. rule patch/canon reconciliation；
12. 现有 candidate apply 接入；
13. RAG/generation 接入；
14. 前端；
15. 故障演练、文档和默认切换。

不要在同一提交里同时引入 schema、provider、写入领域逻辑和前端，以免出现无法定位的回归。

## 14. 最终 Definition of Done

- logical run 与 PydanticAI attempt 身份清晰且测试锁定；
- Agent 可真实完成多工具循环；
- history、events、approval、usage 和 operation 均可持久化恢复；
- SSE 与 worker 解耦；
- 所有写入都有 proposal、作者批准、revision、idempotency、operation journal 和 Story Commit；
- 任一未知结果都显式停在 `outcome_unknown`；
- provider capability 和错误不被伪造；
- 项目数据、headers 和 secret 不跨项目泄漏；
- legacy 可一键回滚且旧 API 不回归；
- 全量验证、真实 canary、progress 和 audit 均完成。
