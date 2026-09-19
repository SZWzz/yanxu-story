# StoryIDE DeepSeek Harness 风格 Agent 重做计划

日期：2026-09-14  
状态：待实施  
参考实现：`/Volumes/etx/coding/deepseek-harness`，`master @ c291e79`  
执行底座：`/Volumes/etx/coding/pydantic-ai` 与当前 StoryIDE PydanticAI harness

## 1. 方案结论

StoryIDE 不再继续修补当前的 `Agent Runtime` 卡片。Agent 交互按 DeepSeek Harness 的会话模型重做，StoryIDE 的故事工具继续保留作者审批和 staged proposal 边界。

采用三层分工：

1. **PydanticAI harness**：只负责模型会话、工具调用、流式事件和 deferred tool result 恢复。
2. **StoryIDE tool registry**：只负责注册、校验、授权和执行故事能力。所有故事能力都是模型可见工具或作者控制操作，不再由前端 `intent/arguments` 直接路由到函数。
3. **StoryIDE conversation UI**：只负责会话消息、工具行、进度折叠、审批/提问接管、队列和 SSE 恢复，不把运行时内部对象直接当成产品卡片。

保留当前的单体入口：

- 后端仍由 `backend.main:app` 提供；
- 前端仍是现有静态 HTML + Alpine 状态模型；
- 编辑器继续是主工作区，Agent 仍是右侧 pane/drawer/full-screen surface；
- 不把 DeepSeek Harness 的 React/Cordis 客户端整体搬进 StoryIDE；
- 不恢复 `storyos/`、`web/` 或第二个前端运行时。

这条边界同时满足 DeepSeek Harness 的交互习惯和 StoryIDE 的产品约束：作者写作界面不被第二个 IDE 替代，Agent 的能力通过工具扩展，模型状态通过事件投影。

## 2. 参考交互与 StoryIDE 的目标形态

### 2.1 初始会话

- 打开 Agent 时只显示空会话，不插入“你好”“从这里开始”或任何模型伪消息。
- 当前项目等价于 Harness 的 workspace，显示在 header/context disclosure 中，不需要再做一套工作区壳。
- 新会话只创建会话身份，不自动调用 `get_current_context`，不自动发欢迎 prompt。
- 输入框可以直接输入；没有模型凭证时保留输入并显示明确的“配置模型”状态。
- 当前章节、项目、选区、revision 作为上下文 chips 或 disclosure 展示，不作为一条假的 assistant 消息。

### 2.2 正常聊天轮次

目标 DOM 语义：

```text
agent-panel
├── agent-header
├── agent-context-disclosure
├── agent-timeline
│   ├── user-turn
│   ├── assistant-turn
│   │   ├── assistant-answer（流式正文）
│   │   ├── activity-summary（默认折叠）
│   │   └── tool-rows（可展开）
│   └── failed/unknown continuation
└── agent-composer-dock
    ├── pending-queue
    ├── approval/question takeover
    └── composer
```

具体规则：

- 用户发送后立即出现右侧 user bubble，状态为“正在发送”，不等待 POST 返回。
- 服务端确认后只对账 ID 和状态，不再新增第二个 user bubble。
- Agent 回答显示为左侧 assistant bubble；没有正文时只显示低干扰的工作状态行。
- 工具调用显示为 assistant turn 内的紧凑 tool row，包含名称、状态、短摘要和可展开详情。
- 阶段/工具信息默认折叠；作者需要查看时展开，不用让每轮都变成大卡片。
- 正文流式结束后，最终 assistant message 替换 draft；失败、取消、未知结果保留 partial text，并标明“未完成输出”。
- 运行中主按钮变为 Stop generating；停止只取消当前 attempt，不丢失已排队消息。

### 2.3 审批、提问和队列

- 审批是 composer takeover：消息流保留上下文，底部输入区变为待处理决定；详情包括动作、影响范围、风险、source revision 和作者按钮。
- `ask_user_question` 作为真正的 Agent 工具加入；问题等待期间 composer takeover，回答作为 deferred tool result 恢复新的 PydanticAI attempt。
- 运行中发送的后续消息进入 durable queue；单条队列直接显示，超过一条时显示可折叠计数。
- 队列行支持编辑、删除、Steer；HTTP 尚未被服务端接收时显示“发送中”，动作禁用，不能假装已经进入队列。
- 运行失败时队列保留；取消当前运行不清理队列；未知结果只能人工核对，不能自动重试。

## 3. 当前实现需要保留和重做的部分

### 3.1 保留

当前已经具备的能力继续作为底座，不重新设计数据库：

- `backend/agent_harness.py` 的 `Agent.run_stream_events()` 生命周期；
- PydanticAI message history、`DeferredToolRequests` 和新 attempt 恢复；
- `backend/agent_runtime_store.py` 的 project-scoped run/attempt/event/approval 持久化；
- `backend/agent_events.py` 的安全 allowlist、脱敏和正文 delta 限额；
- SSE 的 `Last-Event-ID`、heartbeat、polling fallback 和终态恢复；
- 当前 author approval、retry、cancel、outcome_unknown 语义；
- StoryIDE proposal、revision、Story Commit 和 staged artifact 边界。

### 3.2 重做

当前问题不是“少一个状态文案”，而是两个边界混在一起：

1. `frontend/index.html` 把一次 run 投影为 `agent-runtime-result`/`Agent Runtime` 卡片；
2. `frontend/app.js` 把消息、运行、SSE、审批和临时发送状态放进同一个 Alpine 对象；
3. `backend/main.py` 仍接受 `intent` 和 `arguments`，通过 `_normalize_runtime_action()` 把 UI 动作映射到具体工具；
4. `AgentToolRegistry.execute()` 仍有按工具名分支的集中路由；
5. 当前没有 Harness 风格的通用 assistant turn、tool row、question takeover 和 durable queue projection。

本计划明确不再扩大这些旧抽象，而是新增清晰的会话投影和工具注册边界，再删除旧入口。

## 4. 目标后端架构

### 4.1 Tool Definition / Registry

将 `backend/agent_tools.py` 的工具目录改成真正的定义注册表。每个定义包含：

```python
ToolDefinition(
    name="get_story_entities",
    description="...",
    args_model=GetStoryEntitiesArgs,
    category="story.read",
    access="read",
    requires_approval=False,
    supports_idempotency=False,
    max_result_chars=20_000,
    handler=story_knowledge.get_story_entities,
    public_summary=story_knowledge.summarize_entities,
)
```

注册表提供：

- `register(definition)`：启动时注册，重复名称直接失败；
- `model_tools()`：只返回模型可见工具；
- `validate(name, args)`：只校验模型参数，不接受 `project_id`、`actor`、`approval_id`、`confirm` 等服务端权威字段；
- `execute(name, ToolContext, args)`：统一政策检查、审批检查、幂等检查、handler 调用、结果裁剪和公开摘要；
- `describe(name)`：为 UI 和审计提供同一份工具元数据；
- `events(name, call_id, ...)`：统一生成 `tool_requested/started/finished` 事件。

`ToolContext` 由服务端构造，不进入模型 schema：

- `project_id`、`session_id`、`run_id`、`attempt_id`；
- immutable context snapshot；
- `AgentPolicy`；
- `AgentRuntimeStore`；
- `project_store`、`notes_root`；
- approved call id 和 idempotency scope。

### 4.2 工具适配分组

按能力域拆分 adapter，不在 `main.py` 或一个大 `if/elif` 中路由：

- `backend/agent_tool_adapters/context.py`：当前上下文、章节契约、设置文档、项目搜索；
- `backend/agent_tool_adapters/story_knowledge.py`：人物、关系、事实、故事线、图谱；
- `backend/agent_tool_adapters/generation.py`：方向、抽卡、大纲、草稿、连续性检查；
- `backend/agent_tool_adapters/proposals.py`：proposal 预览、应用、拒绝和 reconcile；
- `backend/agent_tool_adapters/delivery.py`：交付检查和任务状态；
- `backend/agent_tool_adapters/author.py`：必须由作者触发的选卡、锁卡和候选处理。

各 adapter 只向 registry 注册定义。UI 不调用 adapter，HTTP route 也不直接调用 adapter。

### 4.3 PydanticAI harness

`AgentHarness` 只做以下工作：

1. 根据 registry 动态注册 PydanticAI tools；
2. 将 `ToolContext` 作为 deps 注入；
3. 消费 `run_stream_events()`；
4. 只把安全的文本 delta、tool lifecycle、deferred request 和 terminal result 转成内部 `HarnessEvent`；
5. 不认识 SQLite、SSE、前端消息、HTTP intent 或 StoryIDE 页面按钮。

禁止在 harness 中：

- 根据字符串 intent 选择 StoryIDE 函数；
- 直接读写 SQLite；
- 直接创建 assistant product message；
- 暴露 provider 原始事件、hidden reasoning、headers 或完整 tool args。

### 4.4 API 控制平面

保留 session/run/approval/cancel/retry 的控制接口，但运行能力只能通过 Agent tool 完成。

新增或收敛为以下接口：

```text
POST /api/agent/sessions/{session_id}/messages
GET  /api/agent/sessions/{session_id}/timeline
GET  /api/agent/sessions/{session_id}/events
GET  /api/agent/sessions/{session_id}/events/stream
POST /api/agent/runs/{run_id}/cancel
POST /api/agent/runs/{run_id}/retry
POST /api/agent/runs/{run_id}/approvals/{approval_id}/approve
POST /api/agent/runs/{run_id}/approvals/{approval_id}/reject
PATCH /api/agent/sessions/{session_id}/queue/{item_id}
DELETE /api/agent/sessions/{session_id}/queue/{item_id}
POST /api/agent/sessions/{session_id}/queue/{item_id}/steer
```

`POST .../messages` 只接受：

- `request_id`；
- `content`；
- context reference；
- attachments；
- provider/model/reasoning selection。

第一版可以由现有 `runtime-runs` 路由兼容实现，但前端和新测试不得再发送 `intent`、`arguments`、`confirm` 或工具名。迁移完成后删除 `_normalize_runtime_action()` 和旧的 `sendAgentIntent()` 直达路径；保留 `approve/reject/cancel/retry` 作为作者控制面，不把它们伪装成模型工具。

### 4.5 事件协议

事件继续持久化后再 SSE，新增会话投影需要的关联字段：

- `turn_id`：一次用户提交；
- `message_id`：用户或 assistant product message；
- `tool_call_id`；
- `attempt_id`；
- `sequence`；
- `payload`：严格 allowlist。

公开事件集合：

```text
run_queued
run_started
context_ready
model_started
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
run_failed
run_canceled
run_outcome_unknown
final_message
```

`model_progress` 可以继续用于低噪声状态，但产品 UI 不把它当作模型思考内容。所有 provider unavailable、timeout、invalid output、cancellation 和 unknown outcome 都必须有明确事件和可恢复动作。

## 5. 目标前端架构

### 5.1 拆出 Agent 子模块

不再继续向 `frontend/app.js` 追加 Agent 分支。保持 Alpine 作为外壳，但将 Agent 逻辑拆成无框架模块：

- `frontend/agent/protocol.js`：事件、状态和 transport 类型常量；
- `frontend/agent/reducer.js`：纯函数式 timeline/turn/tool/queue reducer；
- `frontend/agent/transport.js`：POST、SSE、cursor、polling、AbortController；
- `frontend/agent/tool-presentations.js`：工具名称到安全标题、摘要、图标和详情字段的映射；
- `frontend/agent/focus.js`：drawer/full-screen/inert/focus restore；
- `frontend/agent/store.js`：当前 session 的 draft、timeline、pending submissions、queue 和 pending interaction。

`frontend/app.js` 只保留 StoryIDE 页面生命周期、项目/章节上下文和 Agent store 的挂载，删除散落的 `agentRuntime*` 状态判断。

### 5.2 Timeline 数据模型

前端不再直接循环后端 message + runtime card，而是先把服务端消息和事件归并成 turn：

```js
{
  id,
  userMessage,
  assistantMessage,
  assistantDraft,
  status,
  activities: [{ kind: 'tool'|'phase'|'approval', ... }],
  pendingInteraction,
  queueRefs,
  cursor,
}
```

reducer 必须满足：

- 同一 sequence 幂等；
- SSE、snapshot、polling 进入同一个合并入口；
- 旧 session/project 的事件不能写入当前 timeline；
- refresh 后由 timeline API + cursor 重建；
- 最多保留最近 50 个 turn、每个 turn 200 个 activity/event；
- assistant delta 只更新同一个文本节点，不逐 token 创建 DOM。

### 5.3 Composer

Composer 分为稳定的三个区域：

1. input：多行文本、附件、上下文入口；
2. controls：模型/reasoning/access 状态，缺配置时可进入设置；
3. primary action：发送或停止。

发送流程：

1. 生成 `request_id`；
2. 冻结正文、context reference、attachments；
3. 立即 dispatch optimistic user turn；
4. 清空当前 draft；
5. POST message；
6. 收到 202 后对账 message/run/cursor；
7. 失败则保留 user bubble，显示重试和恢复草稿；
8. 新草稿存在时恢复动作不得覆盖作者内容。

新会话、章节切换、项目切换时：

- 关闭旧 SSE；
- abort 旧 snapshot/polling；
- 保留属于其他 session 的 pending submission，但不在当前 timeline 显示；
- 不让旧 stream 更新新章节。

### 5.4 Tool row、审批和提问

统一组件语义：

- `tool-row[data-status=requested|running|succeeded|failed|waiting]`；
- 默认只显示 `工具名 · 状态 · bounded summary`；
- 展开后显示参数摘要、结果摘要、reference 和裁剪提示；
- 不能显示 raw provider payload、hidden CoT 或 secret。

审批和提问挂载到 `composer-dock`，而不是把每个 deferred call 变成独立运行卡片。审批控件必须有：

- `aria-labelledby`、`aria-describedby`；
- loading/disabled/error 状态；
- 键盘完成路径；
- approve/reject 后的明确成功或失败反馈；
- revision conflict、expired、unknown outcome 的恢复入口。

### 5.5 响应式和 StoryIDE shell

- 桌面：Agent pane 让编辑器主区收缩，不能覆盖正文；
- 普通页面：Agent drawer；
- 窄屏：Agent full-screen，提供返回编辑器的明确按钮；
- 当前 `#agent-panel`、`#agent-messages`、`#agent-input` 作为稳定测试和辅助技术定位点保留；
- 所有新增状态同时使用文本、marker、aria，不只依赖颜色；
- 遵守 `prefers-reduced-motion`；
- 不引入深色第二主题、渐变文字、玻璃卡、超大圆角或重复嵌套卡片。

## 6. 分阶段实施顺序

每个行为变化都先增加 focused failing test，确认失败后再实现最小改动。每个 phase 结束更新 `docs/implementation/rebuild-progress.md` 和 `docs/audits/0.4.20-agent-tool-audit.md`。

### Phase 0：冻结行为基线

新增/整理：

- `tests/test_agent_tool_registry_contract.py`；
- `frontend/browser-tests/agent-harness-interaction.spec.mjs`；
- `frontend/browser-tests/agent-harness-failure.spec.mjs`；
- `frontend/browser-tests/agent-harness-queue.spec.mjs`。

先验证当前失败点：

1. 页面不再出现 canned assistant/template；
2. 延迟 message POST 时 user bubble 立即出现；
3. 当前 UI 仍依赖 `intent/arguments`；
4. tool activity 仍被渲染为 runtime card；
5. approval 处理后没有统一 turn/attempt 恢复断言；
6. session switch、SSE reconnect 和 duplicate sequence 没有完整 DOM 验收。

保存现有页面 before evidence，但不以截图替代语义测试。

### Phase 1：工具 registry 重构

先改后端，不改视觉：

1. 增加 `ToolDefinition`、`ToolContext` 和 registry registration API；
2. 将现有工具按 adapter 分组迁移；
3. 让 PydanticAI tools 从 registry 生成；
4. 移除 `AgentToolRegistry.execute()` 的工具名分支；
5. 移除 API 的 `intent/arguments` 正常路径；
6. 运行所有 tool schema、policy、project isolation、approval tests。

完成标准：模型只能调用 registry 注册的工具；前端不能指定工具名直达执行；每个 tool call 有统一生命周期事件。

### Phase 2：Conversation timeline 和正常聊天 UI

1. 新增前端 protocol/reducer/store/transport 模块；
2. 将 `runtime_run` message projection 改为 user turn + assistant turn；
3. 重写 Agent markup，删除 `Agent Runtime` 主标题和大运行卡片；
4. 保留右 rail/drawer/full-screen 的 StoryIDE shell；
5. 实现空会话、普通 user/assistant bubble、assistant streaming draft 和 collapsed activity summary；
6. 保留 current context chips，但移除任何自动欢迎消息和自动工具调用。

完成标准：没有工具调用时就是正常聊天；工具调用时仍是正常聊天，只在 assistant turn 下增加可折叠 activity。

### Phase 3：即时发送、SSE 和正文流

1. message POST 只做轻量持久化和排队，完整 context 构建继续在 worker；
2. optimistic user turn 在请求前渲染；
3. SSE、snapshot、polling 进入统一 reducer；
4. 先订阅再补 snapshot；
5. assistant delta 以公共事件流式追加；
6. final message 原子替换 draft；
7. 断线、刷新、未知结果不重复、不丢事件。

完成标准：用户能观察到“发送 → 排队 → 工具/进度 → 回答”的连续过程，且没有假成功。

### Phase 4：审批、提问和队列

1. 把 approval preview 做成 composer takeover；
2. 接入 `ask_user_question` deferred tool；
3. 新增 durable queue projection；
4. 实现 edit/remove/steer/stop 保留队列；
5. 对 approval resume 使用新 PydanticAI attempt 和旧 history；
6. 覆盖 expired、rejected、canceled、unknown 和 retry。

完成标准：所有需要作者决定的地方都停在可解释的交互点，Agent 不绕过作者继续写入。

### Phase 5：视觉、无障碍和响应式收敛

1. 删除旧 runtime card 的 CSS 和死状态类；
2. 统一 Agent tokens、状态 marker、tool row、disclosure 和 composer dock；
3. 完成 focus restore、background inert、aria-live、aria-busy、键盘审批；
4. 验证 390、768、1024、1280px；
5. 验证所有主题的对比度和 reduced motion；
6. 递增 `frontend/index.html` 和 `frontend/sw.js` 的 UI cache-buster。

### Phase 6：切换和清理

1. pydanticai + fake provider 浏览器 canary；
2. unavailable provider、invalid output、timeout、cancel、unknown canary；
3. 真实 provider 仅在凭证可控时测试，不把凭证写入项目数据；
4. 删除旧 `intent` 路径和旧 runtime card projection；
5. 保留历史 event/message 数据的读取兼容，不做破坏性迁移；
6. 评估是否移除 `legacy` runtime flag，未完成 canary 前不默认切换。

## 7. 测试矩阵

### 后端

- registry 重复注册、隐藏工具、schema authority fields、handler 失败；
- project/session/run/attempt 隔离；
- tool requested/started/finished 顺序；
- PydanticAI tool call、text delta、deferred request、resume history；
- approval batch、决策版本、过期、重复批准；
- final message 与 assistant stream 内容一致；
- provider unavailable、timeout、invalid output、cancel、unknown 不伪造成功；
- queue FIFO、edit/remove/steer、stop 保留队列；
- request_id 幂等和 payload conflict。

### 浏览器

1. 空会话不显示模板；
2. 延迟 POST 立即出现 user bubble；
3. 202 对账不重复；
4. 失败可重试/恢复，不丢正文；
5. assistant delta 在 final 前增长；
6. tool row 默认折叠，展开显示安全摘要；
7. approval/question takeover 可完成并恢复 assistant turn；
8. queue 编辑、删除、steer、stop；
9. SSE 断线后 polling 接管，sequence 不重复；
10. refresh/session switch/project switch 无旧事件泄漏；
11. failed/canceled/outcome_unknown 展示正确恢复动作；
12. 390/768/1024/1280px 无横向溢出；
13. 键盘 focus/inert/aria-live/reduced-motion；
14. 主题对比度和中文/英文 locale。

### 验证命令

```bash
PYDANTIC_AI_NO_BANNER=1 python -m pytest -q tests/test_agent_tool_registry_contract.py tests/test_agent_harness.py tests/test_agent_runtime_store.py tests/test_agent_runtime.py tests/test_agent_api.py
PYDANTIC_AI_NO_BANNER=1 python -m pytest -q
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run build
npm --prefix frontend run test:browser:runtime
npm --prefix frontend run test:browser
docker compose config --quiet
git diff --check
```

Browser full suite 至少连续执行两次；如果旧 workspace/story 测试仍有顺序污染，先隔离测试数据，再判断 Agent 重构是否回归。

## 8. 提交边界

1. `test(agent): freeze harness-style tool registry contract`
2. `refactor(agent): register StoryIDE capabilities as tool adapters`
3. `test(agent-ui): define conversation timeline reducer`
4. `refactor(agent-ui): replace runtime card with assistant turns`
5. `feat(agent-ui): add optimistic messages and resumable stream`
6. `feat(agent): add queue and composer takeover interactions`
7. `test(agent): cover approval question queue and unknown recovery`
8. `fix(agent-ui): finish accessibility responsive and cache gates`
9. `docs(agent): record harness-style architecture and rollout`

## 9. Definition of Done

- [ ] Agent 打开后是空会话，没有默认模板或自动工具调用。
- [ ] 发送后立即出现 user bubble，服务端失败不丢文字。
- [ ] 前端不再发送 `intent/arguments` 直达工具。
- [ ] 所有故事能力都来自 registry tool definition 和 adapter。
- [ ] 普通回复是正常 assistant bubble，工具/阶段信息是其下的折叠 activity。
- [ ] assistant 正文通过安全 SSE delta 增长，final message 与持久消息一致。
- [ ] approval、question、retry、cancel、unknown 都是显式状态。
- [ ] 队列支持 FIFO、编辑、删除、Steer，停止后不丢队列。
- [ ] refresh、SSE 断线、session/project switch 不重复、不串数据。
- [ ] 写作区仍是主工作面，Agent 不形成第二个 IDE。
- [ ] Python、frontend、browser、build、compose、locale、diff gates 通过。
- [ ] 真实 provider canary 有记录后，才评估移除 legacy fallback。

## 10. 第一批实施范围

第一批只做三个可验证结果，不同时改所有故事能力：

1. `get_current_context`、`search_project`、`get_story_entities` 三个只读工具完成 registry adapter 迁移；
2. 一轮正常聊天完成 user bubble、assistant streaming、tool row、collapsed activity；
3. fake provider 浏览器 fixture 覆盖 queued → tool → assistant → succeeded/failed 两条路径。

第一批通过后再迁移 generation、proposal、approval、question 和 queue。这样可以先验证 Harness 交互骨架，再逐项接入有副作用的故事能力。
