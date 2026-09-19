# StoryIDE Agent 即时发送与 SSE 流式体验修复计划

日期：2026-09-14  
状态：待确认  
关联计划：`docs/superpowers/plans/2026-09-14-agent-runtime-beautiful-ui-plan.md`  
参考界面：`/Volumes/etx/coding/beautiful-ui`，固定参考版本 `ff0f74d`

## 1. 结论与根因

当前 SSE 已实现，但实现范围和订阅时机不足以提供用户预期的聊天体验：

1. 后端 `/api/agent/runtime-runs/{run_id}/events/stream` 会以 SSE 发送已经持久化的 runtime events，并提供 `Last-Event-ID`、heartbeat 和 polling fallback。
2. 前端只有在 `POST /runtime-runs` 返回、`startAgentRuntimeRun()` 再完成一次 snapshot 拉取之后才创建 `EventSource`。
3. `POST /runtime-runs` 在返回 202 前同步执行 `context_snapshot()` / `build_context()`、创建 run、写用户消息和启动 worker。上下文构建较慢时，请求虽然声明为 202，实际仍会长时间占用发送阶段。
4. 用户气泡由 `upsertAgentRuntimeRun()` 创建，因此也必须等待 POST 返回。发送期间 `agentBusy=true`，输入框内容不清空，只显示低权重的“处理中”，用户会认为消息没有发出。
5. PydanticAI 执行器使用 `run_stream_events()`，但当前只持久化阶段、工具、审批和最终结果事件，没有把安全的助手正文 delta 投影到浏览器。因此现有 SSE 是“状态事件流”，不是“聊天正文流”。

本轮需要同时修复两个不同问题：

- **发送确认延迟**：点击发送后应立即出现本地用户气泡，不依赖网络返回。
- **响应流式不足**：run 创建后应实时显示持久化阶段；模型产生正文时，应显示明确标记为生成中的增量回答。

## 2. 产品与安全边界

作者在章节写作中发送请求，最先需要确认“我的消息已经进入当前会话”，随后才关心 Agent 的上下文、工具和回答进度。界面继续采用 StoryIDE 现有的 restrained product register 和 Beautiful UI 的紧凑 trace/composer 层级，不新增第二套聊天运行时。

约束：

- 用户气泡可以乐观渲染，但服务端持久化仍是最终事实来源。
- 乐观消息必须有 `submitting`、`queued`、`failed` 三种可读状态，不能把本地显示当作服务端成功。
- 助手正文 delta 只能显示可公开的回答文本，不能展示 hidden Chain of Thought、provider 原始事件、headers、密钥或未经 allowlist 的 payload。
- 部分回答必须标记为“生成中”或“未完成”；失败、取消或 `outcome_unknown` 时不能把 partial text 呈现为完整结果。
- 正典、Markdown、proposal 和 Story Commit 的写入边界不变，仍需作者显式批准。
- 断线恢复以持久事件和最终产品消息为权威，不依赖浏览器内存中的临时 delta。

## 3. 目标交互状态机

### 3.1 用户消息

`draft -> submitting -> queued -> accepted`

- 点击发送时，在发起任何网络请求前生成 `request_id`，复制本次正文、附件和上下文引用到 pending submission。
- 同一个事件循环内追加本地用户气泡，状态显示“正在发送”，清空可见输入框并滚动到消息末尾。
- 202 返回后，使用 `request_id` 将临时消息与服务端 `user_message.id` 对账，替换 ID 和状态，不新增重复气泡。
- 创建失败时保留原气泡，显示“发送失败”，提供“重试发送”和“恢复到输入框”；不得静默移除用户文字。
- 重复点击、网络重试和刷新恢复继续使用同一 `request_id`，服务端幂等冲突必须显式呈现。

### 3.2 Agent 响应

`submitting -> queued -> context -> model -> tool/approval -> streaming answer -> final`

- 创建请求未返回时，在用户气泡下方显示轻量的“正在提交”状态，不伪造 run ID 或服务端排队成功。
- 202 返回后立即创建 runtime projection，并先打开 SSE，再并行补 snapshot；不能等待 snapshot 后才开始订阅。
- SSE 连接状态只在异常时提高视觉权重。正常连接不新增常驻技术徽章。
- 模型正文 delta 显示在一个可更新的 assistant draft 中，并标记“生成中”。
- `final_message` 到达后，以服务端最终 product message 替换 draft，校验内容/消息 ID，移除“生成中”。
- 失败、取消、unknown 时保留 partial draft 作为“未完成输出”，同时显示对应恢复动作。

## 4. Phase 0：测试先行与可观测基线

先增加失败测试，确认现状：

1. 延迟 `POST /runtime-runs` 时，点击发送不会立即出现用户气泡。
2. POST 返回前输入框没有清空，用户无法判断请求是否已接收。
3. EventSource 在额外 snapshot GET 完成前不会创建。
4. PydanticAI text delta 不会产生浏览器可消费的安全正文事件。
5. 断线 fallback 只验证了函数存在，没有验证 DOM 不重复和 cursor 连续。

记录以下基线时间点，仅用于诊断，不用脆弱的毫秒阈值作为主要测试：

- `send_click`；
- `optimistic_message_rendered`；
- `create_request_started`；
- `create_response_received`；
- `sse_opened`；
- `first_runtime_event`；
- `first_assistant_delta`；
- `final_message`。

完成标准：测试能稳定证明“本地反馈依赖 POST 返回”和“现有 SSE 不传正文 delta”。

## 5. Phase 1：即时用户气泡与失败恢复

### 5.1 前端状态

在 `frontend/app.js` 增加有界的 pending submission 状态：

- `agentPendingSubmissions`，以 `request_id` 为 key；
- 每项保存本次正文、附件摘要、上下文定位、intent、arguments、创建时间和 `submitting/queued/failed` 状态；
- 不在状态中重复保存超出既有限额的附件内容；
- 会话/项目切换时只保留属于当前 session/project 的临时项，并关闭旧请求的 UI 投影。

将发送操作拆为：

1. `prepareAgentSubmission()`：校验并冻结本次输入；
2. `appendOptimisticAgentMessage()`：立即渲染临时用户气泡；
3. `submitAgentRuntimeRun()`：调用服务端；
4. `reconcileAgentSubmission()`：用服务端消息/run 对账；
5. `failAgentSubmission()`：保留失败气泡并提供恢复动作。

避免继续用单个 `agentBusy` 同时表示“正在提交 HTTP 请求”“runtime 正在运行”“工具动作处理中”。至少拆分：

- `agentSubmitting`；
- 既有 `agentRuntimeActive()`；
- 既有 `agentRuntimeActionBusy`。

### 5.2 UI

- 临时气泡沿用现有 `.agent-message-user`，增加文字状态和不依赖颜色的图标/标签。
- 输入框在乐观气泡成功加入后立即清空；发送失败时不自动把长文本塞回输入框，避免覆盖作者的新草稿。
- “恢复到输入框”仅在输入框为空时直接恢复；已有新草稿时通过明确确认或追加方式处理。
- 临时状态使用 `aria-live="polite"`，错误使用 `role="alert"`；重试按钮使用动词 + 对象。

完成标准：即使创建 API 被测试夹具无限延迟，用户气泡仍立即可见，输入框可继续获得明确反馈；失败后文字可恢复且不丢失。

## 6. Phase 2：让 202 真正快速返回

当前完整 `context_snapshot()` 在 create route 内同步执行，应移到 detached worker：

1. create route 只校验作者输入和服务端权威字段，持久化轻量的 requested context（project/session/page/note/chapter/selection/scope）、用户消息、queued run/attempt/event，然后立即返回 202。
2. `request_id` 的 payload hash 使用稳定的原始请求数据，不依赖完整 RAG/context 结果。
3. worker claim lease 后执行 `build_context()`，写入最终 `context_snapshot`、fingerprint、provenance 和 `context_ready`。
4. context 写入必须带 project scope、attempt lease token 和当前状态条件；迟到 worker 不能覆盖 unknown/canceled。
5. context 构建失败进入明确的 `context_failed`/`run_failed` 分类，不启动模型，也不伪造空上下文成功。
6. 用户消息、logical run、attempt 和 queued event 尽量收敛到同一事务或可重放 journal，避免 202 返回半状态。

测试不依赖耗时阈值，而是用阻塞式 fake context builder 证明：create response 已返回后 builder 才在 worker 中继续。

完成标准：202 的语义是真正“已持久化并排队”，不等待 RAG、graph、reranker 或 provider。

## 7. Phase 3：SSE 订阅顺序与恢复协议

### 7.1 前端

- `startAgentRuntimeRun()` 在收到 `run_id/event_cursor` 后立即 upsert queued projection 并打开 EventSource。
- snapshot GET 与 SSE 并行；两者统一进入 sequence reducer，按 `(run_id, sequence)` 去重。
- 增加 `onopen`、`onerror` 和 transport state；error 时关闭 source 并从最后 cursor polling。
- EventSource/polling 只更新同 project/session 的 projection；切换前取消旧 source、polling 和尚未完成的 snapshot request。
- 每个 run 最多保留最近 200 个事件，session 最多保留最近 50 个 run；裁剪后 cursor 仍保持最大 sequence。
- 服务端返回 `has_more=true` 时继续分页拉取，不能因为单页 200 条而跳过中间事件。

### 7.2 后端

- 保留 `Last-Event-ID`、单调 sequence、`Cache-Control: no-cache` 和 `X-Accel-Buffering: no`。
- heartbeat 间隔改为配置化或合理的低频值，避免空闲时每 250ms 唤醒；heartbeat 不进入产品事件表。
- 明确代理配置验收，确保 nginx/Caddy/容器环境不缓冲 SSE。
- SSE 连接断开不取消 worker；终态事件可通过 GET 恢复。

完成标准：SSE 与 snapshot 无竞态、无重复、无事件缺口；断线后 polling 从最后 sequence 接管。

## 8. Phase 4：安全的助手正文增量流

### 8.1 事件合同

在 allowlist 中增加公开回答事件，例如：

- `assistant_message_started`；
- `assistant_message_delta`；
- `assistant_message_completed`。

每个 delta 包含：

- `message_stream_id`；
- `delta_index`；
- 有界 `text_delta`；
- `attempt_id` 和持久 sequence 由服务端提供。

禁止包含模型思考、provider 原始 event、完整 request、tool args、headers 或 secrets。单事件和单 run 的累计正文必须有限额。

### 8.2 PydanticAI 适配

- 在 `run_stream_events()` 中只消费可公开的 text part start/delta；工具调用、deferred request 和 reasoning part 不进入正文 delta。
- 增量事件先作为运行投影持久化；最终 `AgentRunResultEvent` 到达后再执行现有原子 finalization。
- `assistant_message_completed`/`final_message` 必须与最终 product assistant message 内容一致。
- 如果最终验证、lease 或事务失败，partial delta 不能把 run 改成 succeeded。

### 8.3 UI

- 用单一 assistant draft 容器追加 delta，避免每个 token 新增 DOM 节点。
- 以 30–60ms 批量刷新文本，降低 Alpine 重排和滚动抖动；不使用逐字符装饰动画。
- 作者向上滚动阅读时停止自动吸底；只有接近底部时继续 follow output。
- reduced motion 下只更新文本，不做闪烁、shimmer 或位移动画。
- tool/approval trace 与正文分层，正文保持阅读主位，技术事件默认折叠。

完成标准：真实或 fake streaming provider 下，最终消息完成前能看到逐步增长的回答；最终内容与持久产品消息一致，刷新后不会重复。

## 9. Phase 5：补齐上一轮 UI 与可靠性缺口

与发送/SSE 修复一起处理以下已确认问题：

1. 将 Agent header、context meta、trace status/detail、composer status 和 placeholder 的浅色主题对比度提升到至少 4.5:1；覆盖所有主题的实际 foreground/background 组合。
2. 实现 run 50 / event 200 的前端硬上限，不能只依赖 API limit。
3. 对齐章节页布局合同：桌面章节编辑器采用 pane 让位，普通页面使用 drawer，窄屏/移动端 full-screen；删除与计划相反的“所有桌面均固定覆盖”测试。
4. 修复 legacy browser suite 的顺序相关状态污染；完整套件连续运行至少两次均通过。
5. `AGENTS.md` 引用但缺失的 `RTK.md` 由仓库维护者确认来源后恢复或移除引用，本计划不自行伪造内容。

## 10. Phase 6：失败测试与浏览器验收矩阵

### 10.1 前端/browser

至少覆盖：

1. 延迟 create POST，用户气泡仍立即出现；
2. 202 对账不产生重复用户气泡；
3. create 失败保留文本，可重试或恢复草稿；
4. queued projection 出现后立即建立 SSE；
5. text delta 在 final message 前逐步出现；
6. final message 替换 streaming draft，内容完全一致；
7. SSE 断线后 polling 接管，sequence 不重复、不缺失；
8. 刷新恢复 active/completed/partial run；
9. approval -> resume 创建新 attempt 并继续同一回答流；
10. failed 可 retry，canceled 明确停止，unknown 只显示 reconcile；
11. session/project switch 不接收旧 source 更新；
12. 390、768、1024、1280px 无横向溢出，章节 pane/drawer/full-screen 合同正确；
13. Agent 辅助文字和 placeholder 在所有主题达到 WCAG AA；
14. reduced motion、键盘焦点、inert、aria-live 不回归。

### 10.2 后端

- create route 不同步执行完整 context builder；
- queued run/user message/event 的事务与幂等恢复；
- context lease race、取消和 unknown 保护；
- text delta allowlist、大小上限、顺序和脱敏；
- final message 原子一致性；
- provider timeout/invalid output/断线不会伪造完成；
- 跨项目 run、event、message stream 严格隔离。

### 10.3 验证命令

```bash
PYDANTIC_AI_NO_BANNER=1 python -m pytest -q tests/test_agent_runtime_store.py tests/test_agent_runtime.py tests/test_agent_runtime_executor.py tests/test_agent_api.py tests/test_agent_ui.py
PYDANTIC_AI_NO_BANNER=1 python -m pytest -q
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run build
npm --prefix frontend run test:browser:runtime
npm --prefix frontend run test:browser
docker compose config --quiet
python -m json.tool locales/zh-CN.json
python -m json.tool locales/en-US.json
git diff --check
```

浏览器全量套件需要连续执行两次，以发现 `.playwright-data`、localStorage、当前项目和 workspace view 的顺序污染。

## 11. 实施顺序与提交边界

1. `test(agent-ui): reproduce delayed optimistic message feedback`
2. `feat(agent-ui): render and reconcile pending user messages`
3. `test(runtime): require fast durable run creation before context build`
4. `refactor(runtime): move context assembly behind the worker lease`
5. `test(runtime-ui): cover sse ordering and polling recovery`
6. `fix(agent-ui): subscribe before snapshot and bound projections`
7. `test(runtime): define safe assistant delta contract`
8. `feat(runtime): stream public assistant text through persisted events`
9. `feat(agent-ui): render resumable streaming assistant drafts`
10. `fix(agent-ui): restore contrast and chapter pane behavior`
11. `test(browser): cover approval failure unknown and suite isolation`
12. `docs: record send latency sse behavior and provider canary`

每个行为改动必须先出现 focused failing test，再实施最小修复并运行相关回归。

## 12. Definition of Done

- [ ] 点击发送后无需等待网络即可看到本地用户气泡和明确状态。
- [ ] 发送失败不丢文字，重试保持同一幂等 request_id。
- [ ] create endpoint 返回 202 前不执行完整 context/RAG 构建。
- [ ] 收到 run_id 后 SSE 先于 snapshot 补拉建立，断线可无损切到 polling。
- [ ] 助手公开正文可增量显示，hidden CoT 和 provider 原始事件不可见。
- [ ] partial、failed、canceled、unknown 与 final 状态不会混淆。
- [ ] 最终产品消息、final event 和 streamed draft 内容一致且可刷新恢复。
- [ ] run/event projection 有明确的 50/200 上限。
- [ ] approval、failed、retry、unknown、reconcile、SSE 断线均有浏览器级回归。
- [ ] Agent 辅助文字和 placeholder 在所有主题达到 WCAG AA。
- [ ] 桌面章节 pane、普通页 drawer、移动端 full-screen 合同通过四档 viewport 验收。
- [ ] Python、frontend、两套 browser、build、locale、compose 和 diff gate 全部通过；browser full 连续两次通过。
- [ ] 真实 provider canary 记录首个 delta、最终消息、usage、reasoning fallback、取消和超时行为；在此之前默认 runtime 保持 `legacy`。

## 13. 待确认范围

本计划默认把“流式”定义为两层都要完成：

1. runtime 阶段/工具/审批事件通过持久 SSE 实时更新；
2. 助手公开回答正文通过安全 delta 实时增长。

若本轮只需要解决“点击发送立即出现气泡”，可先交付 Phase 1–3，把正文 delta 的 Phase 4 独立成后续版本；其余可靠性和无障碍门禁仍建议保留。
