# StoryIDE Agent v2：PydanticAI Harness + DeepSeek Harness 交互实施 Spec

状态：实施中（2026-09-14）

## 目标

重新建立 StoryIDE Agent 的边界：以本地 `pydantic-ai` 作为模型循环、工具调用、流式事件和 deferred interaction 的底层；参考 MIT 许可的 DeepSeek Harness 的会话式交互，把交互抽象为“消息、可折叠工作过程、作者确认/回答、可恢复的 SSE 时间线”。StoryIDE 自己只负责项目上下文、工具适配、作者审批和本地持久化。

本次重建不恢复旧的 runtime card、意图路由或前端直接调用工具的路径。所有模型能力必须通过服务端注册的工具进入 PydanticAI，浏览器只发送自然语言消息和作者对待处理交互的明确决定。

## 不变量

1. 会话、turn、event 均以 `project_id` 隔离；SSE 只能读取 URL 所绑定的项目。
2. 空会话没有默认问候语、模板消息或隐式模型调用。
3. 用户消息先乐观呈现，再由 `request_id` 去重并与服务端 turn 对齐。
4. 工具写入只能产生可审阅 proposal；调用写入工具前必须进入 deferred approval。
5. provider 不可用、超时、取消、模型输出无效和未知失败都必须是显式状态，不能伪造成功。
6. SSE 断线后可以使用 sequence 从持久化事件日志恢复，事件应用按 sequence 幂等。
7. Agent 是编辑器中的次级抽屉，不建立第二套 SPA；正文仍是主工作区。

## 六阶段实施

### 阶段 1：边界清理与红测试

范围：移除旧 Agent runtime、工具直连、旧卡片 UI 和旧协议测试；保留单一入口，建立新的后端 HTTP、SSE、前端 DOM 合同测试。

交付：

- `tests/test_agent_rebuild.py` 的空会话、消息合同、工具注册、审批恢复、项目隔离和 SSE 投影测试。
- `frontend/browser-tests/agent-harness-rebuild.spec.mjs` 的空会话、乐观消息、SSE 增量合并测试。
- 旧 `intent`、`arguments`、`tool` 等浏览器请求字段在 HTTP 层明确拒绝。

验收：红测试先证明旧实现缺少新模块/新 DOM，再由后续阶段逐项变绿。

### 阶段 2：PydanticAI Harness 核心

范围：创建独立 `backend/agent_harness.py`，只处理 PydanticAI Agent 的构造、`run_stream_events`、文本增量、工具调用、工具结果、deferred request 和取消；不让 harness 直接接触 HTTP、SQLite 或模板。

交付：

- `HarnessEvent`、`HarnessResult` 和显式 model factory。
- `TestModel`/fake provider 用于确定性测试；真实 provider 配置继续复用现有一次性 secret 解析，绝不持久化密钥。
- `assistant_message_delta`、`assistant_message_completed`、`tool_requested`、`tool_finished`、`approval_required`、`user_question_required` 等安全事件投影。

验收：同一 harness 可在不启动 FastAPI 的情况下完成纯文本、工具调用、审批暂停、审批恢复和取消测试。

### 阶段 3：StoryIDE 工具注册与适配

范围：创建 `backend/agent_tools.py`，用 PydanticAI `Tool.from_schema` 将 StoryIDE 能力注册给模型；模型只能看到工具 schema，不能看到任意函数或数据库连接。

首批工具：

- `get_current_context`：读取当前章节/项目上下文。
- `search_story`：项目内故事数据检索。
- `read_chapter`：读取当前项目章节内容。
- `stage_story_change`：创建可审阅 proposal，带 approval。
- `ask_user_question`：将问题 deferred 给作者，不伪造答案。

验收：工具 handler 只接收服务端构造的 `AgentToolContext`；同名工具拒绝注册；结果长度受限；任何写入仍停留在 proposal。

#### 阶段 3b：StoryIDE 能力目录接入（2026-09-14）

阶段 3 的首批占位工具已扩展为可审计的项目能力目录。模型仍只能看到注册表生成的
PydanticAI schema，不能把 HTTP 路由名、任意函数名或数据库句柄传给 Agent。

当前只读能力包括：

- 项目元数据与四份作者规则文档；
- 当前上下文、章节列表与章节正文；
- 实体、关系、事实、故事线、全文检索、故事图谱与确定性诊断；
- 待作者审阅的 proposal；
- 叙事卡组、叙事运行、草稿候选和交付物的状态读取。

基础工作区能力也通过同一个注册表接入：

- `list_directory`、`read_file`、`search_files`：只读当前项目工作区中的可见文件；
- `git_status`、`git_diff`：只读当前工作区 Git 状态和差异；
- `write_file`、`run_bash`：受限于当前工作区，均需要 deferred approval，并限制输出、超时和高风险命令。

基础工作区工具使用服务端传入的 `notes_root` 作为根目录，不接受模型提供的任意绝对路径，
也不会把 provider secrets 传入 Bash 环境。隐藏路径、符号链接越界和 workspace 外路径会被拒绝。

写入边界保持不变：`stage_story_change` 是唯一的 Agent 写入口，它必须经过
PydanticAI deferred approval，并且只创建 pending proposal，不直接修改章节、正典或作者文档。
所有列表工具在适配器层做项目过滤和结果上限，叙事工具复用现有 `NarrativeStore`，不复制一套
业务数据库逻辑。

阶段 3b 验收：工具目录合同和真实 `StoryStateStore`/`NarrativeStore` 读取回归测试先失败后通过；
测试同时覆盖 `project_id` 返回、章节文件读取、关系/事实检索、proposal 只读、空叙事资源、
文件读写、文件搜索、Bash 输出和工作区越界保护。

运行环境：StoryIDE 使用项目级 `.venv`，由 Python 3.12 创建并安装 `.[dev]`；Agent 与 Web
服务共享这个环境中的 `pydantic-ai==2.43.0`，不再依赖调用者的全局 Python 环境。

### 阶段 4：会话持久化、队列与 SSE

范围：创建 `backend/agent_store.py` 和 `backend/agent_service.py`，将 session/turn/event/pending interaction 持久化，并在 FastAPI 提供单一自然语言消息入口。

HTTP 合同：

- `POST /api/agent/sessions`
- `GET /api/agent/sessions/{session_id}`
- `POST /api/agent/sessions/{session_id}/messages`
- `GET /api/agent/sessions/{session_id}/events/stream?after=N`
- `POST /api/agent/sessions/{session_id}/turns/{turn_id}/interaction`
- `POST /api/agent/sessions/{session_id}/turns/{turn_id}/cancel`

行为：同一 session 的 turn FIFO 排队；消息用 `request_id` 幂等；SSE 帧携带 `id=sequence`、`event=type`、JSON data；客户端重连按 `after` 回放；审批/追问恢复同一个 turn 的 message history。

验收：服务重启或客户端断线后 timeline 可恢复；前序等待用户的 turn 不完成时，后续 turn 不越过它执行；未知 provider 进入失败状态并可重试。

### 阶段 5：DeepSeek Harness 风格会话 UI

范围：在现有编辑器页面内重建 Agent 抽屉，不引入第二 SPA。

交互规则：

- 初始只显示空状态与当前文档上下文，不自动发送“你好”或任何模板。
- 用户发送立即显示右侧消息气泡；服务端确认后绑定真实 turn。
- Agent 回复只有一个正文气泡，文本通过 SSE 增量更新。
- 工具请求/结果/模型阶段收纳在可折叠 `工作过程` 中，默认折叠。
- approval/question 以 composer takeover 显示，作者明确确认或回答后才继续。
- 失败提供明确错误和停止/重试边界，不把失败包装成 runtime 成功卡片。

交付：`frontend/app.js` Agent 状态机、`frontend/index.html` 抽屉/消息/输入区、双语 locale、浏览器合同测试。

验收：浏览器只向 `/messages` 发送 `content/request_id/context` 等自然语言合同，不发送工具名或函数参数；同一回答不会重复渲染；移动端抽屉可用。

### 阶段 6：真实 provider canary 与收尾

范围：重启本地服务，执行 Python、前端、浏览器、配置和静态检查；用 fake provider 验证全链路，再在用户已配置 provider 时做一次真实模型 canary。

验收命令：

```bash
PYDANTIC_AI_NO_BANNER=1 python -m pytest -q
npm --prefix frontend run typecheck
npm --prefix frontend run build
npm --prefix frontend test
STORYIDE_BROWSER_URL=http://127.0.0.1:8765 npm --prefix frontend run test:browser
docker compose config --quiet
python -m py_compile backend/*.py
git diff --check
```

真实 provider 未配置时，验收结果必须是可理解的 `provider_unavailable`，不能把它当作代码成功或生成一个假回答。

## MIT 复用边界

允许复用 `/Volumes/etx/coding/pydantic-ai/` 与 DeepSeek Harness 的 MIT 代码和交互思想，但 StoryIDE 保留独立的服务边界、工具 schema、项目隔离和 author-control 语义。复制代码时保留原项目的许可/归属文件或在代码注释与文档中记录来源；不把 DeepSeek Harness 的前端运行时、项目路由或凭据处理直接带入 StoryIDE。
