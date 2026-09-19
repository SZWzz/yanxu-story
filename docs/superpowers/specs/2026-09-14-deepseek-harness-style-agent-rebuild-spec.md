# StoryIDE DeepSeek Harness 风格 Agent 六阶段实施 Spec

日期：2026-09-14  
状态：首轮六阶段实施完成；真实 provider canary 与旧兼容路径清理由发布前单独安排  
实现计划：`docs/superpowers/plans/2026-09-14-deepseek-harness-style-agent-rebuild-plan.md`  
参考交互：`/Volumes/etx/coding/deepseek-harness @ c291e79`  
执行底座：`/Volumes/etx/coding/pydantic-ai` 与 `backend/agent_harness.py`

## 0.3 本轮实施记录

- Stage 1 已完成：失败基线、协议合同、fake/provider-independent fixtures 和回归断言已落库。
- Stage 2 已完成：`backend/agent_tool_registry.py` 统一工具定义、Pydantic 参数校验、服务端上下文和模型可见性；canonical message 入口不再接收 `intent`/`arguments`。
- Stage 3 已完成：timeline/reducer/transport 以及 user、assistant、activity、tool、approval、question、queue、draft 的稳定 DOM 语义已接入现有 Alpine 外壳。
- Stage 4 已完成：乐观 user bubble、request 对账、SSE cursor、snapshot 合并、断线 polling、公开 assistant delta/final message 已接通。
- Stage 5 已完成核心闭环：approval 与 `ask_user_question` 均为 durable deferred interaction，可跨刷新恢复并通过新的 PydanticAI attempt 继续；现有 `agent_runs`/attempts 是服务端 durable FIFO 执行队列。提交项的 edit/remove/steer UI 仍作为后续队列增强，不影响本轮作者确认与恢复闭环。
- Stage 6 自动化验收已完成：Python、frontend、browser、build、Compose 和 diff gates 全部通过。真实 provider canary 未伪造为通过，需在配置 provider 后显式执行。

## 0. 目标和不可变约束

### 0.1 目标

把 StoryIDE Agent 从“运行时状态卡片”改成 Harness 风格的正常会话：

```text
作者消息
  → Agent assistant turn
      → 流式正文
      → 可折叠工作进度
      → 通用工具行
      → 审批/提问接管
  → 可恢复的最终消息
```

StoryIDE 仍然是文档中心的写作工具。Agent 是右侧 pane/drawer/full-screen surface，不替代编辑器，也不引入第二个 IDE。

### 0.2 不可变约束

1. 单一后端入口仍为 `backend.main:app`。
2. 前端继续使用现有静态 HTML + Alpine 外壳，不引入 React、Tailwind 或第二套前端运行时。
3. PydanticAI 只负责模型循环、工具调用、流式事件和 deferred result 恢复。
4. 故事能力只能通过 Tool Registry 注册，不允许前端传入工具名和工具参数直接路由到函数。
5. 项目 ID、session ID、actor、approval ID、idempotency key 和 revision 等权威字段由服务端生成或校验，不进入模型工具 schema。
6. 所有写入正文、正典、规则文档、候选和 Story Commit 的动作都保持 staged、可审阅、作者确认后才执行。
7. SSE 只传输经过 allowlist、脱敏和大小限制的持久事件。断线不能取消 worker。
8. provider unavailable、timeout、invalid output、canceled、outcome_unknown 都是明确状态，不能伪造成功。
9. 当前工作树存在用户未提交改动，不使用 `git reset --hard`、`git checkout --` 或覆盖式回退。
10. 每个行为变化先写 focused failing test，再实现最小修改，再运行对应回归。

## 1. 公共数据合同

### 1.1 Agent turn

前端 timeline 只消费归并后的 turn，不直接把数据库 run 当成 UI 卡片：

```ts
type AgentTurn = {
  id: string
  userMessage: AgentMessage
  assistantMessage?: AgentMessage
  assistantDraft?: string
  status: 'submitting' | 'queued' | 'running' | 'waiting_user'
    | 'succeeded' | 'failed' | 'canceled' | 'outcome_unknown'
  activities: AgentActivity[]
  pendingInteraction?: PendingInteraction
  cursor: number
}
```

### 1.2 Activity

```ts
type AgentActivity = {
  sequence: number
  attemptId?: string
  kind: 'phase' | 'tool' | 'approval' | 'question' | 'error'
  name: string
  status: 'queued' | 'requested' | 'running' | 'waiting'
    | 'succeeded' | 'failed' | 'canceled'
  summary?: string
  detail?: Record<string, unknown>
  callId?: string
}
```

### 1.3 Public events

事件保留当前持久化 envelope，并补齐 turn/message 关联字段：

```json
{
  "schema_version": 1,
  "sequence": 12,
  "run_id": "agent_run_...",
  "attempt_id": "agent_attempt_...",
  "turn_id": "agent_turn_...",
  "type": "assistant_message_delta",
  "status": "running",
  "payload": {
    "message_stream_id": "assistant_...",
    "delta_index": 3,
    "text_delta": "安全的公开正文"
  }
}
```

允许的事件：

```text
run_queued
run_started
context_ready
model_started
model_progress
tool_requested
tool_started
tool_finished
assistant_message_started
assistant_message_delta
assistant_message_completed
approval_required
approval_resolved
user_question_required
user_question_answered
context_failed
run_failed
run_canceled
run_outcome_unknown
final_message
```

禁止出现在 public payload：provider raw event、headers、request body、API key、token、hidden reasoning、完整未裁剪 args/result。

### 1.4 Tool definition

后端的最终工具注册形态：

```python
@dataclass(frozen=True)
class ToolDefinition:
    name: str
    description: str
    args_model: type[BaseModel]
    category: str
    access: Literal['read', 'generate', 'propose', 'mutate', 'author_action']
    requires_approval: bool
    supports_idempotency: bool
    max_result_chars: int
    handler: ToolHandler
    public_summary: SummaryHandler
```

handler 只接收服务端 `ToolContext` 和已验证参数：

```python
@dataclass(frozen=True)
class ToolContext:
    project_id: str
    session_id: str
    run_id: str
    attempt_id: str
    story_context: Mapping[str, Any]
    policy: AgentPolicy
    runtime_store: AgentRuntimeStore
    service: Any
    notes_root: Path | None
    tool_call_id: str | None
    approved: bool
```

## 2. 六阶段实施规格

## Stage 1：合同、失败基线和测试夹具

### 目标

先把“正常 Agent”的可观察行为固定下来，证明当前实现的差距，不在没有失败测试的情况下重写前端。

### 新增/修改文件

- `tests/test_agent_harness_style_contract.py`
- `tests/test_agent_tool_registry_contract.py`
- `frontend/browser-tests/agent-harness-interaction.spec.mjs`
- `frontend/browser-tests/agent-harness-failure.spec.mjs`
- `frontend/browser-tests/agent-harness-queue.spec.mjs`
- `frontend/playwright.agent-runtime.config.mjs`
- `docs/implementation/rebuild-progress.md`

### 测试合同

必须先写出失败断言：

1. 新会话没有 canned assistant/template message。
2. 延迟 message/run POST 时，user bubble 在 POST 返回前出现。
3. 服务端返回同一 `request_id` 的 202 后，user bubble 不重复。
4. UI 不发送 `intent`、`arguments`、`confirm` 作为模型工具直达参数。
5. 普通回复使用 assistant bubble，不能只显示 `Agent Runtime` card。
6. tool lifecycle 显示为 activity/tool row，默认折叠。
7. assistant delta 在 final message 之前可见，final 后只保留一份正文。
8. provider failure、canceled、unknown 不显示“已完成”。
9. SSE 重连和 snapshot 合并不重复 sequence。
10. session/project 切换后旧 stream 不能修改当前 timeline。

### 夹具

使用 fake provider，不访问网络，提供以下确定性场景：

- `empty`：空会话；
- `answer`：queued → context → model → text delta → final；
- `tool`：tool requested → started → finished → answer；
- `approval`：tool request → approval required → approved → new attempt → answer；
- `failure`：partial delta → provider failed；
- `unknown`：operation unknown；
- `disconnect`：发送中断开 SSE，polling 接管；
- `queue`：第一轮挂起，后续两条消息排队并可编辑/删除。

### 完成标准

- 基线测试在当前代码上至少有预期失败项；
- fake provider、项目隔离和浏览器 fixture 不依赖真实模型；
- 记录当前验证命令和环境阻塞；
- 不删除任何现有回归测试。

## Stage 2：Tool Registry 和 PydanticAI 适配

### 目标

让所有模型能力都从单一 Tool Registry 生成，消除 `main.py` 的 intent 路由和 `AgentToolRegistry.execute()` 的工具名分支。

### 后端改动

新增：

- `backend/agent_tool_registry.py`
- `backend/agent_tool_adapters/__init__.py`
- `backend/agent_tool_adapters/context.py`
- `backend/agent_tool_adapters/story_knowledge.py`
- `backend/agent_tool_adapters/generation.py`
- `backend/agent_tool_adapters/proposals.py`
- `backend/agent_tool_adapters/delivery.py`
- `backend/agent_tool_adapters/author.py`

调整：

- `backend/agent_tools.py` 保留参数模型和兼容导出，但不再承担集中分支路由；
- `backend/agent_harness.py` 从 registry 动态注册 model-visible tools；
- `backend/agent_runtime.py` 只使用 registry 的统一 validate/execute/event API；
- `backend/main.py` 删除正常运行路径的 `_normalize_runtime_action()`、`intent`、`arguments` 处理；
- `backend/agent_canon.py` 改用 registry 的 proposal tool definition 注册审批绑定。

### Registry 行为

1. 启动时重复工具名直接抛出配置错误。
2. `model_tools()` 排除 author-only 和隐藏工具。
3. `validate()` 先做 Pydantic schema 校验，再调用 policy。
4. `execute()` 统一处理审批、幂等、结果裁剪和 public summary。
5. handler 失败统一转换为带 code/retryable 的明确异常。
6. 每次执行发布 `tool_requested`、`tool_started`、`tool_finished`。
7. `project_id` 始终来自 `ToolContext`，不能从模型参数覆盖。

### 初始迁移工具

第一批只迁移：

- `get_current_context`；
- `search_project`；
- `get_story_entities`。

其余工具先通过兼容 adapter 接入，逐个迁移，不在同一个提交里重写全部领域服务。

### API 变更

新消息入口：

```text
POST /api/agent/sessions/{session_id}/messages
```

请求只允许：

```json
{
  "request_id": "client-generated-id",
  "content": "作者消息",
  "context": {"page": "editor", "chapter_id": "...", "selection": "..."},
  "attachments": [],
  "provider": "fake",
  "model": "story-test",
  "reasoning_effort": "none"
}
```

不允许：`intent`、`arguments`、`project_id` 覆盖、`approval_id`、`confirm`、`override_args`。

旧 `runtime-runs` endpoint 可暂时作为内部兼容层，但新前端和新测试只使用 message contract。

### 完成标准

- 通过 registry 能枚举模型实际可用工具；
- 一个工具定义只有一个 schema、一个 handler、一个 public summary；
- 前端无法指定具体故事函数；
- 现有 PydanticAI tool-call、approval、project isolation 测试通过；
- Stage 1 的工具 row 事件可从 registry 产生。

## Stage 3：Conversation Timeline UI

### 目标

把 `Agent Runtime` 卡片改成 Harness 风格正常聊天，但保持 StoryIDE 编辑器主工作区。

### 前端模块

新增：

- `frontend/agent/protocol.js`
- `frontend/agent/reducer.js`
- `frontend/agent/transport.js`
- `frontend/agent/tool-presentations.js`
- `frontend/agent/focus.js`
- `frontend/agent/store.js`

`frontend/app.js` 只保留 Alpine 挂载、项目/章节 context 和兼容页面生命周期。

### 稳定 DOM 合同

保留：

- `#agent-panel`
- `#agent-messages`
- `#agent-input`
- `#agent-session-select`

新增：

- `[data-agent-turn]`
- `[data-agent-role="user"]`
- `[data-agent-role="assistant"]`
- `[data-agent-role="tool"]`
- `[data-agent-role="activity"]`
- `[data-agent-role="approval"]`
- `[data-agent-role="question"]`
- `[data-agent-queue]`
- `[data-agent-draft]`

删除产品语义：

- `Agent Runtime` 作为 assistant 主标题；
- 每个 run 一个大 card；
- 自动欢迎消息；
- 用 reasoning/思考暗示 hidden CoT；
- 把 context read 当成用户看不见的隐式 UI 模板。

### Timeline reducer

实现纯函数：

```js
reduceAgentSnapshot(state, snapshot)
reduceAgentEvent(state, event)
reduceAgentSubmission(state, submission)
deriveAgentTurns(state)
```

合并规则：

- `(run_id, sequence)` 去重；
- SSE、snapshot、polling 使用同一入口；
- delta 按 `delta_index` 去重并排序；
- final message 替换 draft，不追加重复 assistant bubble；
- activity 默认 collapsed；
- 最近 50 turns、每 turn 200 events；
- session/project token 不匹配时丢弃事件。

### UI 状态

- 空会话：只显示空状态和输入框；
- submitting：user bubble 右下角显示“正在发送”；
- queued：显示“已排队”；
- running：assistant turn 显示轻量工作状态，主按钮变 Stop；
- streaming：assistant bubble 增量更新，显示“生成中”；
- waiting approval/question：composer takeover；
- failed/canceled/unknown：保留 partial，并显示恢复动作；
- succeeded：显示最终正文，活动区可回看。

### 完成标准

- 不调用模型时，页面外观就是正常聊天；
- 有工具时，工具是 assistant turn 内的折叠活动，不是 Runtime 卡片；
- 章节编辑器不被 Agent 覆盖；
- 390/768/1024/1280px 没有横向溢出；
- 空状态、loading、error、disabled、focus、reduced-motion 都有可见和可访问语义。

## Stage 4：即时发送、SSE 和 assistant 正文流

### 目标

建立“点击发送后立即确认，服务端事件随后补齐，正文安全流式增长”的完整链路。

### 发送协议

1. `prepareSubmission()` 生成 request ID 和本地 message ID。
2. reducer 立即插入 user turn，状态 `submitting`。
3. 清空 draft，但保留本地 pending submission。
4. 发起 message POST。
5. 202 返回后以 server message/run ID 对账，状态改为 `queued`。
6. 创建失败保留原文，状态 `failed`，提供“重试发送”和“恢复到输入框”。
7. 同一 request ID 重试不能重复创建 user message。

### 流协议

收到 run/cursor 后立即创建 EventSource，再并行拉 snapshot。每个 transport：

- 保存最后 sequence；
- `onopen` 标记 connected；
- `onerror` 关闭 source，进入 polling；
- 终态后关闭 source；
- session/project 切换时 AbortController + close；
- polling 从最后 cursor 开始；
- snapshot 晚到不能覆盖已收到的新事件。

### 文本流

`AgentHarness` 只发送：

- `text_delta` 内部事件；
- runtime store 公开为 `assistant_message_started`、`assistant_message_delta`、`assistant_message_completed`；
- 每个 delta 限制 4,000 字符；
- 单个 stream 限制 120,000 字符；
- 公开文本统一脱敏。

前端每 30–60ms 批量刷新同一 assistant draft；作者滚动离开底部时停止自动吸底，回到底部后恢复跟随。

### 完成标准

- 延迟 POST 场景下 user bubble 在响应前可见；
- 首个 SSE event 不会被 snapshot race 丢失；
- assistant 正文在 final 前逐步增长；
- final product message、final event 和 draft 内容一致；
- SSE 断线、刷新、polling 接管不重复、不缺 sequence；
- provider 原始 payload 和 hidden reasoning 不进入 DOM。

## Stage 5：审批、提问和 durable queue

### 目标

完成 Harness 最关键的“Agent 停下来等作者决定，决定后继续”交互。

### Approval takeover

审批面板从 runtime card 内移到 composer dock：

- 标题：需要作者批准的动作；
- 预览：tool name、bounded args summary、affected、risks、source revision；
- 操作：批准、拒绝、查看 proposal；
- 操作期间 disabled + loading；
- 决策版本冲突、过期和未知结果明确提示；
- 决策完成后发布 `approval_resolved`，所有 batch item 完成才创建 resume attempt。

### `ask_user_question`

新增 model-visible deferred tool：

- question id、header、question、options、multi-select；
- 自定义回答 textarea；
- cancel 生成 `ASK_CANCELLED`，不是成功结果；
- answer 进入 deferred tool result；
- 恢复使用新 PydanticAI run ID、原 conversation ID、历史消息；
- UI 切换 session 后仍能恢复等待中的问题。

### Queue

以 SQLite durable queue 为最终事实来源：

```text
queued_submission
  request_id
  session_id
  project_id
  run_id?
  text
  attachments
  status: submitting|queued|admitted|failed|removed
  position
  created_at
```

行为：

- active run 存在时新消息进入 queue；
- worker 按 FIFO admit；
- edit/remove/steer 使用 item ID 和 project scope；
- stop 当前 run 不删除 queue；
- provider failure 保留 queue；
- admission 失败时恢复 draft 并显示具体错误；
- UI 的 pending submission 在服务端确认前动作全部 disabled。

### 完成标准

- approval/question 不会绕过作者继续执行；
- resume attempt 不重复执行 deferred call；
- queue 可编辑、删除、Steer，刷新后仍可见；
- Stop 后 queue 继续按 FIFO；
- canceled/unknown 不被误显示为 completed。

## Stage 6：硬化、验收和发布

### 目标

完成生产级可访问性、响应式、错误恢复、缓存和 provider canary，之后再清理旧实现。

### 前端硬化

- Agent pane 使用 StoryIDE 现有 token，避免第二套视觉系统；
- 重要状态同时使用 marker + 文案 + aria；
- `aria-busy` 只表示当前 session 有 active run；
- `aria-live` 只播报低噪声状态变化，不逐 token 播报；
- drawer/full-screen 打开时背景 inert，关闭后焦点返回 toggle；
- 所有控制具备 default/hover/focus/active/disabled/loading/error；
- reduced motion 下取消 shimmer、位移和闪烁；
- 浅色及所有现有主题检查文本对比度；
- UI cache-buster 和 service worker 版本同步更新。

### 后端硬化

- 所有工具和 event payload 有大小上限；
- 所有 store 查询带 project/session scope；
- attempt lease 失效后迟到 worker 不能 finalize；
- final message、terminal event 和 run status 的一致性可重放；
- 未知副作用必须进入 reconcile，不自动 retry；
- provider canary 不把 API key 写入数据库、日志、SSE 或浏览器 localStorage。

### 验收命令

```bash
PYDANTIC_AI_NO_BANNER=1 python -m pytest -q tests/test_agent_harness_style_contract.py tests/test_agent_tool_registry_contract.py tests/test_agent_harness.py tests/test_agent_runtime_store.py tests/test_agent_runtime.py tests/test_agent_api.py
PYDANTIC_AI_NO_BANNER=1 python -m pytest -q
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run build
npm --prefix frontend run test:browser:runtime
npm --prefix frontend run test:browser
docker compose config --quiet
git diff --check
```

浏览器全量套件连续运行两次。真实 provider 只做显式 canary，记录首个 delta、工具事件、最终消息、usage、timeout、cancel、reasoning fallback 和 unknown outcome。

### 发布顺序

1. fake provider + registry + timeline；
2. fake provider + approval/question/queue；
3. provider unavailable/invalid output/timeout；
4. 真实 provider canary；
5. 删除旧 intent 路径和旧 runtime card projection；
6. 评估把 `pydanticai` 设为默认 runtime，保留可回滚开关直到 canary 完成。

### Definition of Done

- [ ] 六阶段合同和 focused failing tests 已落库。
- [ ] 所有故事能力从 Tool Registry 进入 PydanticAI，不再由前端直达函数。
- [ ] Agent 是正常会话，不再是 Runtime 卡片集合。
- [ ] user bubble 乐观出现，失败不丢消息。
- [ ] assistant 正文通过安全 SSE 增量显示。
- [ ] 工具行、审批、提问和队列可恢复、可审阅、可重放。
- [ ] refresh、断线、session/project switch 不串数据。
- [ ] failed、canceled、unknown 不会伪装成功。
- [ ] 编辑器仍是主工作区，Agent 不覆盖正文。
- [ ] Python、frontend、browser、build、compose 和 diff gates 通过。
- [ ] provider canary 有记录后再清理旧实现。
