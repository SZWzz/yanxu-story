# StoryIDE Agent 完善实施方案

日期：2026-09-15  
范围：当前 `backend.main:app`、当前 `/` 工作区、Agent v2 harness/service/store/tools 及其测试  
目标：把 Agent 从“能跑的 v2 骨架”收口为可连续对话、可恢复、可审阅、可验证的写作工作区内置 Agent。

## 1. 现状与问题边界

当前版本已经具备 PydanticAI harness、持久化 session/turn/event、项目范围隔离、工具注册、审批暂停与恢复、取消/重试/未知结果、SSE replay，以及基础文件/Bash/Git/StoryIDE 工具。问题集中在状态闭环，而不是继续增加工具数量：

- 同一 session 的新 turn 没有加载上一轮对话历史，连续对话语义不成立。
- 切换项目或新建会话时，旧 session 的内存状态和 SSE 订阅可能残留。
- 前端按 turn 管理流，多个排队 turn 会互相中断；SSE 断线没有心跳和自动 cursor 重连。
- 审批卡只展示原始 JSON 参数，没有作者能判断的命令、文件变化和风险摘要。
- 会话缺少人类可读标题；历史、context 和事件的上限契约不够明确。
- 真实 provider 成功链路尚未形成可重复的 canary 验证。

## 2. 设计不变项

1. Agent 仍是当前编辑器右侧的一个可折叠辅助面板，不创建第二个工作台或第二套路由。
2. 所有写入、正典变更、命令执行和文件变更继续经过工具层，并默认保持作者审批边界。
3. 所有数据和文件操作继续按 `project_id` 隔离；provider secret 不落入项目数据库、事件 payload 或备份。
4. SSE 事件使用递增 session sequence、可重放 cursor 和显式终态；客户端永远不凭 UI 状态猜测模型成功。
5. 标准库优先，复用现有 PydanticAI harness，不引入第二套 Agent runtime。

## 3. 六阶段实施

### 阶段一：建立状态与协议回归基线

目的：先把当前缺口变成可失败、可定位的测试，不在多个状态问题上同时盲改。

工作项：

- 增加 session 连续对话测试：第一轮回答中的事实必须能被第二轮引用；审批暂停/恢复不得重复消息。
- 增加项目隔离测试：跨项目 session、turn、event、文件和工具调用均返回明确错误。
- 增加排队测试：同一 session 连续提交多个 turn，顺序、事件和最终回答稳定。
- 增加 SSE replay、断线、heartbeat、重复事件和终态测试。
- 增加前端状态测试：切换项目、新会话、等待审批、断线重连时旧事件不能落入新 session。

验收：测试先以预期失败的 RED 形式出现，随后每阶段只修对应契约；保留全部失败状态和验证命令到进度记录。

### 阶段二：实现真正的 session conversation history

目的：让一个 Agent session 成为真正连续的对话，而不是多个互不相干的 turn 集合。

设计：

- 在 `agent_v2_sessions` 增加持久化的 conversation history 版本/JSON 字段，旧数据库通过幂等迁移补齐。
- turn 执行开始时，在 FIFO 顺序确认之后读取最新 session history；不能在提交请求时复制旧历史。
- 正常成功后把本轮 `result.all_messages()` 合并回 session history；审批等待期间只保存 turn-local history，审批完成后再提交。
- 对 history 做消息数、序列化字节数和输入 token 三层裁剪，优先保留最近完整消息对；裁剪结果记录为可诊断元数据。
- session context 与 turn context 分开：session 保存稳定上下文，turn 保存当前章节/选区快照，禁止任意超大 JSON 直接进入模型。

验收：连续引用、排队 turn、审批恢复、失败重试、重启恢复和旧数据库迁移全部通过；history 永不跨项目读取。

### 阶段三：统一 session 生命周期与 SSE 状态机

目的：消除旧流串入新会话、排队 turn 丢流和网络抖动后需要手动刷新的问题。

后端：

- `events_stream` 改为 session 级订阅，不在第一条 turn 终态后主动结束；持续输出后续 turn 事件。
- 空闲时输出非持久化 heartbeat；断开后使用 `after` cursor 重放，事件仍以 sequence 去重。
- 明确 `queued/running/waiting_user/succeeded/failed/canceled/outcome_unknown` 转移，非法转移写入诊断日志并拒绝。
- 为 stream 事件保留 session、turn、run、attempt 标识，便于恢复和审计。

前端：

- 一个打开的 Agent 面板只维护一个 session stream；发送消息不再互相 abort 流。
- 断线使用指数退避自动重连，重连前先拉取 timeline，重连后从最新 cursor 继续。
- 每个 stream 带 project/session generation；应用事件前校验 generation、project_id、session_id。
- 切换项目、切换 session、关闭面板和新建 session 都先取消旧订阅并等待旧 promise 失效。
- 明确显示“正在重连”“已恢复”“需要刷新”，不把 transport failure 渲染成模型失败。

验收：真实模拟断线、延迟、重复帧、多个排队 turn、等待审批期间切换会话，均无串流、丢流或重复回答。

### 阶段四：把审批变成作者可判断的预览

目的：作者在批准前能理解 Agent 将要做什么，而不是阅读原始参数。

工作项：

- 为工具定义增加结构化 preview/risk 元数据，统一输出 `summary`、`operation`、`target`、`risk`、`cwd`、`diff`、`reversible`。
- `write_file`/`apply_patch` 展示目标文件、旧内容摘要、变更 diff、冲突/版本校验结果。
- `run_bash` 展示完整命令、工作目录、超时、环境策略和高风险命令提示；命令仍由后端策略判定，前端不自行判断安全。
- Story proposal 展示将要生成的提案范围与“不会直接修改正典”的说明。
- 审批事件与 pending interaction 保存稳定 operation id，恢复/重试不会生成歧义操作。

验收：审批 UI 不依赖 provider 文本；每类可变更工具都有可读预览、风险等级、批准/拒绝状态和失败原因。

### 阶段五：上下文、工作区和运行时边界

目的：让 Agent 的上下文和基础工具既有用又可控。

工作项：

- 对输入 prompt、context、tool args、assistant output、event payload 和数据库 history 设置统一上限；超限返回显式错误而不是静默截断。
- 明确当前项目文档根是默认可见工作区；如需代码/虚拟环境，增加独立 project-scoped workspace provider，不把宿主机 HOME、provider secret 和任意路径暴露给 Bash。
- 为 Agent runtime 提供只读 preflight：provider、model、工作区、可用工具、限制和虚拟环境状态；不把 preflight 当成模型成功。
- 强化隐藏路径、符号链接、命令超时、进程组取消和高风险命令策略的回归测试。
- 为 session、turn、run、attempt、tool call 和 provider error 增加 correlation id 与最小审计信息，敏感参数脱敏。

验收：边界值、超时、取消、未知结果、路径逃逸、跨项目访问、无 provider 配置和虚拟环境缺失都有明确产品状态。

### 阶段六：可读会话 UI、真实链路 canary 与收口

目的：把内部状态以正常 Agent 交互呈现，并用真实服务验证最终闭环。

工作项：

- session 使用首句/章节生成可读标题，支持重命名、归档或明确的删除策略；不再只显示 UUID 尾缀。
- 把活动折叠为“模型回答、工具调用、审批、错误、用量”几类稳定层级，默认突出回答和待处理动作。
- 完善空态、加载态、重连态、取消态、未知结果和 provider 不可用态；所有状态有文本、键盘和 aria 语义。
- 用固定 provider 配置执行一次真实成功、一次工具审批、一次断线恢复、一次 provider 失败 canary；凭证/额度不可用时记录为环境阻塞，不伪造通过。
- 更新计划、进度、API/事件契约和浏览器回归；执行 Python、前端、浏览器、compose、diff 全部 gate。

## 4. 交付顺序与停止条件

实施顺序固定为：阶段一 → 阶段二 → 阶段三 → 阶段四 → 阶段五 → 阶段六。阶段二和阶段三未通过前，不继续扩充 Agent 工具或调整视觉装饰。

本轮完成条件：

- 六阶段对应测试全部通过，或明确记录不可由本地环境解决的 provider canary 阻塞。
- 既有 StoryIDE 全量测试不回归；项目数据、现有编辑器和故事工具保持兼容。
- 浏览器中可完成：新建 session、连续追问、多个 turn 排队、审批预览/恢复、切换项目、断线重连、失败重试。
- 文档中记录最终验证命令、未解决风险和下一步，不以“服务能启动”代替 Agent 完成。

## 5. 风险与取舍

- 历史迁移必须幂等，旧项目不能因新增 history 字段丢失已有 turn。
- session history 会增加模型输入成本，因此裁剪策略必须可观测，并优先保留最近完整对话。
- session 级长连接会增加连接数量，必须有 heartbeat、退避、关闭和服务端队列上限。
- Bash 工具的能力越强，审批和工作区边界越重要；不为了“像通用 harness”而放宽项目隔离。
- 真实 provider 受配置、额度和网络影响，只能作为 canary 证据，不能替代 deterministic TestModel 回归。

## 6. 当前实施状态（2026-09-15）

六个阶段已完成并收口：会话历史、项目隔离、session 级 SSE heartbeat/重连/排队 turn、结构化审批预览、上下文与运行时边界，以及正常 Agent 会话 UI 均已落地。当前 deterministic provider 和浏览器回归全部通过；真实 provider canary 仍受本机 provider 凭据/额度约束，不以 fake provider 结果替代真实服务结论。

最终验证记录写入 `docs/implementation/rebuild-progress.md`，服务入口仍为 `backend.main:app`，前端只保留一个右侧 Agent 会话入口，模型能力只能通过服务端 `AgentToolRegistry` 暴露。
