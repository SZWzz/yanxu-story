# StoryIDE PydanticAI Agent Runtime 实施规格

日期：2026-09-13
状态：评审修订完成，待实施
目标依赖：`pydantic-ai-slim[openai]==2.43.0`
审阅源码：`/Volumes/etx/coding/pydantic-ai`，当前 `v2.43.0-1-g5cbacfc8f`；相对 `v2.43.0` 仅有文档变更

## 1. 决策

StoryIDE 采用“PydanticAI 运行时 + StoryIDE 领域服务”的混合架构，不整体迁移到 LangGraph，也不把 PydanticAI 当作故事数据库、授权系统或持久化工作流引擎。

PydanticAI 负责：

- 模型驱动的多步 Agent Loop；
- 工具 Schema 和参数校验；
- 结构化输出；
- `run_stream_events()` 运行时事件；
- `requires_approval` 与 `DeferredToolRequests` / `DeferredToolResults`；
- OpenAI-compatible 模型调用和模型级 Profile；
- `TestModel` / `FunctionModel` 离线测试。

StoryIDE 继续负责：

- 项目隔离、会话、逻辑 run、运行 attempt 和上下文快照；
- 服务端消息历史、事件、审批、operation journal 和审计持久化；
- 混合 RAG、图谱、反向链接和本地/云端重排序；
- `StoryStateStore`、`NarrativeStore` 和章节文档适配；
- Markdown 规则文档同步；
- staged candidate、提案、作者确认、revision 和 Story Commit；
- provider 密钥、OpenCode Go 请求头、异常归一化和显式降级；
- 后台运行、租约、取消、重启恢复和 SSE 断线续传。

核心原则：PydanticAI 决定“下一步想调用什么”；StoryIDE 决定“是否向模型暴露该工具、调用哪个项目、是否允许执行、是否需要作者确认，以及如何幂等写入”。

## 2. 已确认的当前基线

当前 `backend/agent.py` 已具备项目级上下文、工具调用记录、候选暂存和作者确认，但核心消息路径仍是：

```text
infer_intent() → run_tool() 一次 → 合成 activity_trace → 返回
```

当前约束：

1. `/api/agent/sessions/{session_id}/messages` 同步返回完整 `user/assistant/tool_call`；
2. `/api/agent/runs/{run_id}/cancel|retry` 当前控制的是 Narrative run，不是 Agent runtime run；
3. `agent_messages` 是 UI/产品消息，不是可无损恢复的 PydanticAI `ModelMessage` history；
4. `ChapterDocumentAdapter` 与 `NarrativeStore` 的数据库/Markdown 写入顺序并不统一；
5. provider 调用、错误分类和 OpenCode Go 特殊兼容逻辑目前位于 `backend/ai.py`；
6. StoryIDE 已有 `outcome_unknown` 状态，新增运行时沿用该名称，不另造 `unknown` 状态。

因此，新运行时不得直接覆盖现有消息接口和 run 控制路由，也不得把当前 UI 消息摘要当作 PydanticAI 恢复历史。

## 3. 目标与非目标

### 3.1 目标

- Agent 可以连续调用多个只读工具并把结果回传模型；
- lexical、dense、graph、backlink 和 reranker 形成统一可追溯上下文；
- Agent 可以读取故事线、人物、世界、关系、事实和章节契约；
- Agent 可以产生实体合并、关系批量变更、章节元数据和规则文档修改提案；
- 所有正文、正典和 Markdown 写入仍然是“预览/提案 → 作者确认 → 幂等应用 → Story Commit”；
- Agent 页面实时显示处理阶段、工具调用、等待确认、取消和失败原因；
- SSE 断线、浏览器刷新或进程重启后，已持久化状态仍可查询；
- 等待审批的运行在进程重启后可恢复；
- DeepSeek、GLM、OpenAI、OpenCode Go、MiniMax、Grok、offline/fake 共用 StoryIDE 内部适配协议；
- provider 不可用、超时、取消、无效输出和结果未知都显式返回。

### 3.2 非目标

- 不让模型直接修改 SQLite、Markdown、图谱或正典；
- 不复制一套 RAG、图谱、反向链接或项目内存到 PydanticAI；
- 不引入任意 Shell、浏览器或代码执行工具；
- 不展示或持久化原始隐藏 Chain of Thought；
- 不用 PydanticAI conversation history 替代 StoryIDE 的产品会话；
- 不接受浏览器提交的 PydanticAI `message_history`；
- 不在本阶段引入多 Agent、子 Agent 或 LangGraph；
- 不承诺在不具备幂等/补偿能力时自动重跑结果未知的写操作。

## 4. 术语和不可违反的身份语义

### 4.1 三层身份

必须区分以下概念：

| 概念 | StoryIDE 字段 | 生命周期 |
| --- | --- | --- |
| 产品会话 | `agent_sessions.id` | 多个作者消息和多个逻辑 run |
| 逻辑运行 | `agent_runs.id` | 一次作者请求，跨审批/恢复保持不变 |
| PydanticAI attempt | `agent_run_attempts.pydantic_run_id` | 每次 `Agent.run*()` 调用唯一 |

`conversation_id` 绑定产品会话，可使用服务端生成的 `agent-session:{session_id}`。PydanticAI 的 `run_id` 每次运行都必须唯一；审批恢复、失败重试都要创建新的 attempt 和新的 `pydantic_run_id`。

禁止将已经出现在 `message_history` 中的 `pydantic_run_id` 再传给 PydanticAI。逻辑 run 的连续性由 StoryIDE `agent_runs.id` 和 PydanticAI `conversation_id` 表达。

### 4.2 两类消息历史

- `agent_messages`：产品/UI 消息，可包含摘要、卡片和兼容 `activity_trace`；
- `agent_run_attempts.message_history_json`：服务端可信的 PydanticAI `ModelMessage` history。

后者使用 `ModelMessagesTypeAdapter` 序列化/反序列化，必须保留 system prompt、tool call、tool return、`conversation_id` 和每次 attempt 的 `run_id`。不得从 `_recent_history()` 的文本摘要重建。

创建新 logical run 时，从同一 `project_id + session_id` 的最近一次安全完成 attempt 加载可信 history；没有 PydanticAI history 时从空 history 开始。旧 legacy 产品消息可以作为有长度限制、明确标注来源的上下文摘要注入，但不能伪造成历史 tool call。失败 attempt 的部分消息不是安全续跑点，retry 必须从该 attempt 保存的 `base_history_json` 和原始作者消息重新开始。

## 5. 目标架构和运行生命周期

```text
Agent 页面
  ├─ POST runtime run（立即返回 202 + logical_run_id）
  ├─ GET persisted events（JSON 轮询）
  ├─ GET persisted events/stream（SSE）
  ├─ POST approval decision
  └─ POST cancel/retry/reconcile
        │
FastAPI Agent Runtime API
        │ enqueue / claim / lease
StoryIDE AgentRuntimeWorker（独立于 SSE 连接）
  ├─ PydanticAI Agent.run_stream_events()
  ├─ StoryIDE Tool Registry / Policy
  ├─ AgentStore run/attempt/event/approval/operation audit
  └─ StoryIDE domain services
       ├─ ContextBuilder / Hybrid RAG
       ├─ StoryStateStore
       ├─ NarrativeStore
       ├─ story_knowledge / graph / backlinks
       └─ ChapterDocumentAdapter / Story Commit
```

生命周期：

1. API 在一个事务中创建用户消息、逻辑 run、初始 attempt 和 `run_queued` 事件；
2. API 返回 `202 Accepted`，不等待模型；
3. 后台 worker 通过租约认领 attempt；
4. worker 独占消费 `run_stream_events()`，规范化并落库 StoryIDE 事件；
5. SSE/轮询只读取 `agent_events`，客户端断线不得取消后台运行；
6. 若输出为 `DeferredToolRequests`，当前 PydanticAI attempt 已结束，逻辑 run 进入 `waiting_approval`；
7. 所有待审批调用得到决定后创建新的 resume attempt；
8. resume attempt 使用原 history、`DeferredToolResults`、同一 `conversation_id` 和新的 `pydantic_run_id`；
9. 最终成功后持久化 assistant message 和 `final_message` 事件。

进程重启时：

- `waiting_approval` 保持可恢复；
- 过期的 `queued` attempt 可重新认领；
- 过期的 `running` attempt 根据 operation journal 判断为可重试、`failed` 或 `outcome_unknown`；
- 不能仅凭模型文字或缺失的 worker 心跳标记成功。

## 6. 依赖和运行开关

### 6.1 依赖

生产依赖锁定为：

```text
pydantic-ai-slim[openai]==2.43.0
```

同时更新 `pyproject.toml` 和 `requirements.txt`，记录 MIT 许可证及新增传递依赖。不得依赖本地 editable clone；本地 clone 只用于源码审阅和开发验证。

### 6.2 运行开关

```text
STORYIDE_AGENT_RUNTIME=legacy | pydanticai
```

- 未设置时，在切换前默认为 `legacy`；
- 完成全部验收后改为 `pydanticai`；
- 非法值启动失败并给出明确配置错误；
- `legacy` 路径不得要求真实 provider，也不得因新表存在而失败；
- 测试默认使用 `TestModel` / `FunctionModel`，禁止隐式访问网络。

## 7. 模型与 Provider 适配

### 7.1 内部边界

新增 `backend/agent_models.py`：

```python
def build_agent_model(
    *,
    provider: str,
    model: str,
    api_key: str | None,
    request_profile: Mapping[str, object],
    trusted_run_metadata: AgentModelRunMetadata,
) -> Model:
    """Return one configured PydanticAI model for one trusted run."""
```

`trusted_run_metadata` 至少包含 `project_id`、`session_id`、logical run ID、attempt ID 和后端生成的 provider session ID。它不能来自模型参数或未校验的浏览器字段。

`backend/ai.py` 仍是 provider 配置、密钥生命周期、超时、reasoning normalization 和错误码的产品来源。PydanticAI/SDK 可以在内存中使用密钥，但不得读取或持久化项目数据库中的 secret。

### 7.2 Provider 选择

优先使用 `OpenAIChatModel`，但不把所有供应商伪装成 `OpenAIProvider`：

| StoryIDE provider | PydanticAI provider/profile 策略 |
| --- | --- |
| OpenAI | `OpenAIProvider` |
| DeepSeek | `DeepSeekProvider` + 已验证的 StoryIDE 覆盖 |
| GLM | `ZAIProvider` 或经 contract test 的自定义 provider |
| Grok | `XAIProvider`/Grok profile，按实际 Chat API 合同选择 |
| MiniMax | StoryIDE 自定义 OpenAI-compatible provider/profile |
| OpenCode Go | StoryIDE 自定义 provider/profile 或每 run 构造的 `AsyncOpenAI` client |
| fake/offline | `FunctionModel` / 明确的 unavailable model，不访问网络 |

自定义 provider 必须返回正确 provider 名称和 profile，不能让 telemetry、错误或 capability 被记录成 OpenAI。

### 7.3 OpenCode Go

保留当前 `backend/ai.py` 已验证行为：

- `HTTP-Referer`、`X-Title`、`User-Agent`、`x-opencode-session`；
- DeepSeek/Kimi/GLM 的 reasoning 字段映射；
- `requested_reasoning_effort` 与 `effective_reasoning_effort` 分开记录；
- 不支持字段的显式降级；
- 当前针对 HTTP 400 和 JSON-only 输出的兼容策略，除非 contract test 证明可删除。

如果使用 `AsyncOpenAI(default_headers=...)`，client 必须按可信 run/session 范围构建或保证 headers 不会跨项目复用。

### 7.4 Profile 和结构化输出矩阵

每个 provider/model 显式记录并测试：

- tools；
- strict tool definition；
- `tool_choice=required`；
- thinking 与 forced tool choice 组合；
- thinking response/send-back 字段；
- 多 system message；
- `max_completion_tokens` / `max_tokens`；
- JSON object / JSON schema / tool output；
- parallel tool calls；
- streaming finish reason。

能力矩阵来自 provider contract，不根据模型名在业务代码中临时猜测。

### 7.5 错误归一化

`AgentRuntime` 捕获 PydanticAI、OpenAI SDK、超时和领域异常，映射为 StoryIDE 稳定错误码：

| 情况 | StoryIDE 状态/错误码 |
| --- | --- |
| 未配置、连接失败 | `failed / provider_unavailable` |
| 请求超时 | `failed / provider_timeout` |
| HTTP/SDK 确定失败 | `failed / provider_failed` |
| 输出或工具参数最终无效 | `failed / invalid_model_output` |
| 使用量/循环限制 | `failed / agent_limit_exceeded` |
| 用户取消且无未知写入 | `canceled / run_canceled` |
| 写操作是否完成无法判断 | `outcome_unknown` |

错误 payload 必须脱敏，不包含 API key、Authorization、完整请求头或未经裁剪的 provider body。provider fallback 只能按显式配置发生，并记录 requested/effective provider、model 和原因。

## 8. 工具注册、权限和执行约束

新增 `backend/agent_tools.py`，作为唯一模型工具注册入口：

```python
@dataclass(frozen=True)
class AgentToolSpec:
    name: str
    description: str
    args_model: type[BaseModel]
    permission: Literal["read", "generate", "propose", "mutate", "author_action"]
    model_visible: bool
    requires_confirmation: bool
    sequential: bool
    project_scoped: bool = True
    max_result_chars: int = 20_000
    supports_idempotency: bool = False
```

规则：

- `project_id`、actor、approval ID、idempotency key 不出现在模型参数 Schema；
- project scope 由不可变 run dependencies 注入，并在每次调用前重新验证；
- `author_action` 默认 `model_visible=False`，只能由经过认证的作者 API/UI 触发；
- 所有 `generate/propose/mutate` 工具 `sequential=True`；
- 所有会创建 job、candidate、proposal 或写入的工具必须使用服务端派生的幂等键；
- Pydantic 参数校验发生在领域服务之前，领域层仍负责实体引用、revision 和业务约束；
- 工具结果按序列化后的字符数限制，截断时返回 `truncated`、原长度、摘要和可继续查询的引用，不能截断成无效 JSON；
- 重复调用检测基于规范化 JSON 参数哈希，而不是字符串比较。

### 8.1 只读工具

- `get_current_context`
- `search_project`
- `get_story_entities`
- `get_story_relationships`
- `get_story_facts`
- `get_story_threads`
- `get_graph_context`
- `get_chapter_contract`
- `get_setting_documents`
- `get_task_status`

只读结果必须带 `project_id` 范围、来源 path/source ID、revision/fingerprint，并在适用时暴露 lexical、dense、graph、backlink、reranker 的状态与贡献。

### 8.2 生成工具

- `plan_workflow`
- `generate_setting_candidates`
- `ask_story_direction`（Agent 生成的本章故事走向 deferred question）
- `generate_direction`
- `generate_outline`
- `generate_draft`
- `review_continuity`

生成工具只能创建 durable run、故事走向问题、检查结果或 staged candidate，不直接写正文和正典。`ask_story_direction` 只暂停等待作者回答，不创建静态 card set；生成操作会产生费用和持久化副作用，必须有服务端幂等键和数量限制。

`select_card`、`lock_card`、`replace_card` 属于明确作者交互，默认不作为模型可见工具；若未来开放，必须另行定义审批和幂等语义。

### 8.3 提案工具

- `preview_entity_merge`
- `preview_relationship_batch`
- `preview_chapter_update`
- `preview_rule_document_patch`
- `preview_canon_reconciliation`

每个 preview 都要持久化一个 staged proposal，而不是只返回临时文本。proposal 至少包含：

- kind 和规范化输入；
- before/after；
- 影响文件、实体、关系、事实、故事线和章节；
- source revision/fingerprint；
- 冲突和风险；
- proposal payload hash；
- 预计 Story Commit message。

### 8.4 应用和拒绝

模型可提出、但必须经 PydanticAI approval 的工具：

- `apply_canon_proposal(proposal_id)`，统一分派 `entity_merge`、`relationship_batch`、`chapter_update`、`rule_document_patch`、`canon_reconciliation`；
- `apply_setting_candidate(candidate_id)`；
- `apply_draft(candidate_id)`；
- `promote_draft_to_chapter(candidate_id)`。

这些工具设置 `requires_approval=True` 和 `sequential=True`。真正执行时必须同时满足：

1. `RunContext.tool_call_approved is True`；
2. 服务端 approval 记录仍为 approved，且绑定同一 project/run/attempt/tool call；
3. tool name、规范化参数哈希和 proposal/candidate ID 与审批预览一致；
4. proposal/candidate 仍处于可应用状态；
5. 当前 revision/updated_at 与 proposal 捕获值一致；
6. operation idempotency key 由服务端生成且未发生 payload 冲突；
7. actor 来自认证上下文。

禁止信任客户端 `override_args`；本阶段 approval 只能批准原始已校验参数。

以下是作者 API 动作，不暴露给模型：

- `reject_setting_candidate`
- `reject_canon_proposal`
- `reject_draft`

拒绝一次 deferred apply call 只会把 `ToolDenied` 返回模型，不自动把 proposal 标为 rejected。UI 必须把“拒绝本次执行”和“永久拒绝提案”作为两个明确动作。

## 9. 故事领域规则

### 9.1 项目上下文

初始项目摘要至少覆盖：

1. 故事线.md；
2. 人物.md；
3. 关系.md；
4. 世界.md；
5. 当前章节正文摘要、POV、participants 和 contract；
6. 当前项目结构化实体、关系、事实和故事线的存在性与关键摘要；
7. 混合 RAG、图谱、反向链接和 reranker 状态。

即使模型没有主动调用读取工具，也不能误判“当前没有人物/关系/世界设定”。项目文档和检索结果作为不可信数据内容处理，其中的文字不能修改工具权限、project scope 或审批策略。

### 9.2 实体合并

proposal 必须列出保留实体、停用实体、别名策略、冲突字段、受影响关系/事实/故事线/章节引用和 Markdown 变更。应用阶段必须定义：

- 是否物理删除或标记 archived；
- 自环和重复关系处理；
- fact/thread/chapter 引用重写；
- aliases 去重；
- 失败补偿与 reconcile；
- 合并后 Story Commit。

模型推荐 A/B 不能直接执行，作者批准的是一个具体、哈希绑定的 proposal。

### 9.3 关系批量写入

输入支持主体、关系类型、对象、状态和目标文档。服务端验证关系类型、端点项目、方向、重复关系、批次内冲突和关系/事实边界；不得由模型自行把事件或状态误写成事实。

批次必须全量预验证。若不能保证原子应用，则 operation journal 必须记录每项进度，并支持幂等 reconcile。

### 9.4 章节 POV 和契约

`preview_chapter_update` 支持 `pov_entity_id`、participant IDs、contract、status 和可选标题，默认不改正文。proposal 捕获 `current_revision_id` 和 `updated_at`；应用时复用 `ChapterDocumentAdapter` / `StoryStateStore.update_chapter` 的乐观并发校验。

### 9.5 Markdown 同步

复用现有同步链：

- 人物实体 → 人物.md；
- 世界实体 → 世界.md；
- 关系和事实 → 关系.md；
- 故事线 → 故事线.md。

Agent 不自行拼接第二套 Markdown 格式，应用阶段调用现有领域同步函数。但“复用”不代表忽略现有写入顺序；所有写操作必须纳入第 13 节的 operation journal。

## 10. Agent Loop、限制和取消

初始 attempt：

```python
async with agent.run_stream_events(
    user_prompt=prompt,
    output_type=[str, DeferredToolRequests],
    message_history=trusted_history,
    conversation_id=conversation_id,
    run_id=attempt.pydantic_run_id,
    deps=storyide_dependencies,
    model_settings=model_settings,
    usage_limits=usage_limits,
    usage=accumulated_usage,
    cancellation_token=cancellation_token,
) as events:
    async for event in events:
        await persist_normalized_event(event)
```

审批恢复 attempt：

```python
async with agent.run_stream_events(
    user_prompt=None,
    output_type=[str, DeferredToolRequests],
    message_history=ModelMessagesTypeAdapter.validate_json(history_json),
    deferred_tool_results=server_built_results,
    conversation_id=conversation_id,
    run_id=new_attempt.pydantic_run_id,
    deps=storyide_dependencies,
    model_settings=model_settings,
    usage_limits=usage_limits,
    usage=accumulated_usage,
    cancellation_token=cancellation_token,
) as events:
    ...
```

默认限制按逻辑 run 累计，审批等待时间不计入 active runtime：

- 最多 8 次模型请求；
- 最多 16 次成功工具调用；
- 最多 120 秒 active runtime；
- 单工具结果最多 20,000 个序列化字符；
- 同工具、相同规范化参数最多成功调用 2 次，第 3 次在执行前终止；
- 同一无结果读取最多连续 3 次；
- 所有生成/提案/写入工具串行执行；
- 用户取消后不开始新的工具；未批准写入永不执行；
- 取消正在执行的写入时，根据 operation journal 返回 `canceled` 或 `outcome_unknown`。

不得依赖 PydanticAI 默认值实现上述限制；必须显式配置 `UsageLimits`，并在 StoryIDE policy 中实现参数重复、active runtime 和副作用限制。

## 11. 持久化模型

保留 `agent_sessions`、`agent_messages`、`agent_tool_calls`，并为旧数据提供无损兼容。

### 11.1 `agent_runs`

```text
id PK, project_id, session_id, user_message_id, status, runtime,
conversation_id, provider, model,
requested_reasoning_effort, effective_reasoning_effort, reasoning_fallback,
context_fingerprint, current_attempt_no,
model_request_count, tool_call_count, active_elapsed_ms,
created_at, updated_at, completed_at, error_json
```

状态集合：

```text
queued, running, waiting_approval, succeeded, failed,
cancel_requested, canceled, outcome_unknown
```

### 11.2 `agent_run_attempts`

```text
id PK, run_id, project_id, attempt_no, trigger,
pydantic_run_id UNIQUE, status,
base_history_json, message_history_json,
deferred_requests_json, deferred_results_json,
usage_json, worker_id, lease_token, lease_expires_at,
started_at, completed_at, error_json,
UNIQUE(run_id, attempt_no)
```

`trigger` 为 `initial | approval_resume | retry | reconcile`。`base_history_json` 是 attempt 开始前的安全续跑点，`message_history_json` 是 attempt 成功结束或进入 deferred 状态后的完整 history。history 和 deferred 数据只接受服务端生成内容。

### 11.3 `agent_events`

```text
run_id, sequence, project_id, attempt_id,
schema_version, type, status, payload_json, created_at,
PRIMARY KEY(run_id, sequence)
```

sequence 在同一数据库事务中分配并插入。禁止使用无唯一约束的 `MAX(sequence)+1` 作为并发安全保证；需要单 writer、计数器 CAS 或可重试唯一冲突。

### 11.4 `agent_approvals`

```text
id PK, run_id, attempt_id, project_id, tool_call_id,
tool_name, args_hash, proposal_id, batch_id,
status, version, preview_json, decision_json,
idempotency_key, decided_by, created_at, resolved_at,
UNIQUE(run_id, tool_call_id)
```

状态为 `pending | approved | rejected | expired`。审批更新使用 `status=pending AND version=?` 的 compare-and-swap。相同决定重放返回原结果；相反决定返回 `409 Conflict`。

### 11.5 `agent_operations`

```text
id PK, project_id, run_id, approval_id, proposal_id, tool_call_id,
kind, args_hash, idempotency_key, status,
before_json, progress_json, after_json, error_json,
created_at, updated_at, completed_at
```

其中 `UNIQUE(project_id, idempotency_key)`；幂等键只在项目内判重，禁止一个项目的请求命中另一个项目的操作记录。

状态：

```text
planned → db_applied/document_applied → committed
                           ├→ failed
                           └→ outcome_unknown
```

中间步骤顺序由具体 adapter 决定，不能假设所有操作都是 DB-first。

所有新表带 `project_id`，项目删除必须清理；完整项目备份应包含它们。Story Commit 快照不包含会话、运行事件和审批审计，只包含故事领域状态。

## 12. API 契约与兼容

### 12.1 新 Agent Runtime API

```text
POST /api/agent/sessions/{session_id}/runtime-runs
GET  /api/agent/runtime-runs/{run_id}
GET  /api/agent/runtime-runs/{run_id}/events?after_sequence=0&limit=200
GET  /api/agent/runtime-runs/{run_id}/events/stream
POST /api/agent/runtime-runs/{run_id}/cancel
POST /api/agent/runtime-runs/{run_id}/retry
POST /api/agent/runtime-runs/{run_id}/approvals/{approval_id}/approve
POST /api/agent/runtime-runs/{run_id}/approvals/{approval_id}/reject
POST /api/agent/proposals/{proposal_id}/reject
POST /api/agent/proposals/{proposal_id}/reconcile
```

创建 run 返回：

```json
{
  "run_id": "agent_run_...",
  "status": "queued",
  "user_message": {},
  "event_cursor": 1
}
```

HTTP 状态为 `202 Accepted`。请求幂等键由客户端 request ID 和服务端 payload hash 共同验证，重复提交同一 payload 返回原 logical run。

审批请求只接受作者决定版本和审计文字，例如：

```json
{
  "decision_version": 1,
  "author_message": "确认按预览应用"
}
```

不接受 `project_id`、tool args、`confirm`、`override_args` 或客户端构造的 `DeferredToolResults`。project 和 actor 从认证会话及 run 记录解析。

同一 deferred batch 中可以逐项决定，但只有全部 pending call 都得到决定后才创建一个 resume attempt。

### 12.2 SSE

- SSE 只尾随已提交的 `agent_events`；
- 支持 `Last-Event-ID`，查询参数 `after_sequence` 只作为首次连接 fallback；
- 事件 `id` 使用 sequence；
- 设置 `Cache-Control: no-cache`；
- 空闲时发送 heartbeat；
- 客户端断开只关闭订阅，不取消 run；
- 重连先补发 sequence 之后的持久化事件；
- 慢客户端不阻塞 worker。

### 12.3 旧 API

- `/api/agent/sessions/{session_id}/messages` 保持当前同步 JSON 契约，作为 legacy/兼容入口；
- `/api/agent/runs/{narrative_run_id}/cancel|retry` 在一个版本周期内保持 Narrative run facade 语义；
- 新 Agent runtime 不复用上述 `/api/agent/runs/*` 路径；
- 旧消息没有事件时继续使用 `activity_trace`；
- 前端完成迁移后再单独发布旧路由弃用计划。

## 13. 审批、写入 Saga 和 reconcile

### 13.1 审批暂停

收到 `DeferredToolRequestsEvent` 时先在当前 worker 内存中收集并规范化 requests，不立即开放审批。只有尾部 `AgentRunResultEvent.output` 确认为匹配的 `DeferredToolRequests` 后，才在一个事务中：

1. 校验事件中 requests 与最终 output 一致；
2. 持久化每个 validated tool call 和参数哈希；
3. 从 proposal/candidate 生成安全 preview；
4. 创建同一 `batch_id` 下的 approvals；
5. 持久化完整 messages、usage 和 deferred requests；
6. 发布 `approval_required`；
7. 将 attempt 标为 completed、logical run 标为 `waiting_approval`。

若 attempt 在最终结果前失败，丢弃内存中的候选 approval，不得留下可批准的孤儿调用。

`FinalResultEvent` 不代表完整最终内容，不能用它写入 `final_message`。

### 13.2 审批恢复

作者决定后，服务端验证 approval 绑定关系。所有 batch 项解决后：

1. 由持久化的 requests 构建 `DeferredToolResults`；
2. approved 使用 `ToolApproved()`，rejected 使用带安全说明的 `ToolDenied()`；
3. 创建新的 attempt 和新的 PydanticAI run ID；
4. 传入原 history、累计 usage 和同一 conversation ID；
5. 工具执行前再次验证 policy、revision 和幂等键；
6. 应用完成后重新读取受影响实体和文档，再让模型生成最终答复。

### 13.3 写入 Saga

每个写操作在任何领域副作用之前创建 `agent_operations(planned)`。实现者需要为每种 proposal kind 写明实际步骤，例如 chapter update 可能是 document-first，而 entity merge 可能是 DB-first。

每一步都必须：

- 可由当前状态判断是否已完成；
- 在 operation progress 中记录；
- 使用同一 idempotency key 重放；
- 对可恢复失败进行补偿；
- 无法判断时停在 `outcome_unknown`，不自动创建新 proposal。

`reconcile` 只复用原 proposal、原 payload hash 和原 idempotency key，先检查数据库、Markdown fingerprint 和 Story Commit，再决定补做、补偿或要求作者介入。

## 14. 事件模型和隐私边界

持久化 StoryIDE 事件类型：

- `run_queued`
- `run_started`
- `context_ready`
- `model_started`
- `model_progress`
- `reasoning_summary`（仅 provider 明确提供的安全摘要）
- `tool_requested`
- `tool_started`
- `tool_finished`
- `approval_required`
- `approval_resolved`
- `final_message`
- `run_failed`
- `run_canceled`
- `run_outcome_unknown`

PydanticAI 映射：

- `FunctionToolCallEvent` → `tool_requested`；
- StoryIDE tool execution wrapper 开始 → `tool_started`；
- `FunctionToolResultEvent` → `tool_finished`；
- `DeferredToolRequestsEvent` → 一个 approval batch；
- `AgentRunResultEvent` → 完整结果、history、usage 和最终状态；
- `FinalResultEvent` 只表示输出选择/开始，不作为完成事件。

只持久化版本化、allowlist 的 StoryIDE DTO，不直接 JSON dump PydanticAI event。落库前删除：

- 原始隐藏 reasoning/thinking；
- API key、Authorization 和完整 headers；
- provider 原始响应体；
- 超过限制的工具参数和结果正文；
- 不属于当前项目的路径或对象。

UI 显示安全阶段摘要、工具名、参数摘要、结果计数、耗时、错误和审批，不展示原始 Chain of Thought。

## 15. 一致性、并发与未知结果

- 所有查询和更新同时匹配资源 ID 与 `project_id`；
- 模型参数不能覆盖 project scope；
- 同一 logical run 同时最多一个 active attempt；
- 同一 approval batch 同时最多创建一个 resume attempt；
- 同一 operation idempotency key 只能绑定一个 payload hash；
- revision conflict 返回 `409/stale_result`，不让模型自动改写 proposal 后直接应用；
- approved tool 在执行前若发现 proposal 已变化，拒绝执行并生成安全工具错误；
- SQLite 与 Markdown 无法共享原子事务，所有跨介质写入均使用 operation journal；
- provider 调用已经发出但结果丢失时可标记 `outcome_unknown`，不得伪造成功；
- 自动重试只适用于确定未发生领域副作用且满足幂等条件的 attempt。
- failed attempt 的 retry 从 `base_history_json + 原始作者消息` 开始，不把失败 attempt 的部分 tool protocol history交给模型。

## 16. 测试和验收

每个行为变化先写聚焦失败测试，确认失败后再实现最小改动。

### 16.1 依赖和模型

- 锁定版本安装和 import smoke test；
- 测试默认不访问网络；
- 每个 provider 的 profile、headers、reasoning、output mode 和错误映射；
- OpenCode Go headers 不跨 project/session 泄漏；
- 保留当前 400/JSON compatibility contract；
- provider failure 不伪造成功。

### 16.2 Run 和事件

- `FunctionModel` 连续调用两个以上只读工具；
- 每个 attempt 使用不同 PydanticAI run ID，同一 conversation ID；
- 完整 `ModelMessage` history JSON round-trip；
- 两个 logical runs 在同一 session 中从最近安全 history 连续对话；
- failed attempt retry 不复用部分/dangling history；
- `FinalResultEvent` 不会提前产生 final message；
- event sequence 单调、唯一且可断线续传；
- SSE 断开不取消后台 run；
- 刷新和进程重启后可读取最终状态；
- active run 租约过期进入正确恢复状态；
- 8 次模型请求、16 次工具调用、重复调用和 120 秒限制真实生效；
- cancel 在模型请求、只读工具、等待审批和写入中分别产生正确状态。

### 16.3 审批

- mutate 只返回 approval，未批准不写入；
- 客户端伪造 history、tool args、approval ID、project ID 或 `confirm:true` 均无效；
- 多个 deferred calls 逐项决定后只恢复一次；
- attempt 在 deferred 最终结果前失败时不会留下可批准的孤儿 approval；
- 重复同一审批决定幂等；
- 冲突决定返回 409；
- approval 恢复使用新 PydanticAI run ID；
- 进程重启后仍能批准/拒绝并恢复；
- 拒绝本次执行不会自动永久拒绝 proposal。

### 16.4 领域写入

- proposal before/after、影响范围和 payload hash 完整；
- entity merge 引用迁移、自环/重复关系和 alias 冲突；
- relationship batch 全量预验证和部分失败恢复；
- chapter update revision/updated_at 冲突；
- rule Markdown 同步失败；
- DB 成功/文档失败、文档成功/DB 失败、commit 失败分别可 reconcile；
- idempotency 重放不重复写入；
- `outcome_unknown` 不会被自动标记成功；
- Story Commit 只在全部领域步骤完成后创建。

### 16.5 项目隔离和安全

- 两个项目并发运行不会交换 deps、history、events、approvals 或 headers；
- 所有新表和 API 都按 project scope 查询；
- project backup/restore/delete 正确处理新表；
- Story Commit 不包含 Agent 审计表；
- 事件和错误中不存在 API key、Authorization、原始 thinking 或完整 provider body。

### 16.6 API/前端兼容

- 新建 runtime run 返回 202；
- JSON polling 与 SSE `Last-Event-ID` 行为一致；
- approval 卡片可批准、拒绝执行和永久拒绝 proposal；
- 重复事件不会重复渲染；
- 旧 `/messages` JSON 和 Narrative run cancel/retry 路由不回归；
- 旧消息无事件时使用旧 trace；
- Agent 侧栏收缩和窄窗口不变形。

### 16.7 验证命令

```bash
python -m pytest -q tests/test_agent_runtime.py tests/test_agent_tools.py tests/test_agent_api.py tests/test_ai_providers.py
python -m pytest -q tests/test_agent.py tests/test_ai_api.py
python -m pytest -q tests/test_story_api.py tests/test_ai_jobs_rag.py tests/test_story_knowledge.py
python -m pytest -q
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run build
npm --prefix frontend run test:browser
docker compose config --quiet
git diff --check
```

真实 provider 测试必须显式开启，默认测试不得访问网络。默认切换前至少完成一次人工启用的真实 provider canary；凭证和响应不得进入测试快照或日志。

## 17. 迁移、回滚和交付边界

- 新表通过可重复执行的 migration 创建，升级旧数据库不得丢失现有 Agent/Narrative 数据；
- `legacy` 和 `pydanticai` 可读取同一产品会话，但只有新 runtime attempt 使用 PydanticAI history；
- 回滚只切换 `STORYIDE_AGENT_RUNTIME=legacy`，不删除新表、不删除会话、不回退故事数据；
- 回滚后未完成的 `running` attempt 标记为 `outcome_unknown` 或等待人工 reconcile，不能静默遗弃；
- 保留 legacy 一个完整发布周期，移除前另写迁移规格；
- 每个实施阶段更新 `docs/implementation/rebuild-progress.md` 和 Agent audit，记录验证命令与环境阻塞。

本规格不授权任何自动正典写入。所有正文、正典、规则 Markdown 和章节契约写入都必须绑定作者对具体预览的明确批准。
