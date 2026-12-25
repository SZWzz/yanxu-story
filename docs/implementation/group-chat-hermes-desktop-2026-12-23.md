# 作者群聊（Group Chat）：Hermes Desktop 参照与实施记录

日期：2026-12-23（Asia/Shanghai）。分支：`实验性多-agent`。
范围：作者群聊从「只能发起多智能体推演」扩展为「由作者消息驱动的多角色讨论」，**复用现有 Agent 对话页面，不是另一个工作面**；不替换也不削弱原推演剧场。最终交互以用户纠正及本条为准。

## 参照对象（2026-12-22 检查）

- [Hermes Desktop 文档](https://hermesagent.com/docs/user-guide/desktop)（由 `hermes-agent.nousresearch.com/docs/user-guide/desktop` 跳转）：原生桌面应用与同一个核心共享配置、会话、技能和记忆；重设计后的工作在会话旁组织 Agents 与 Group chats。
- [Hermes Agent v1.0.8](https://github.com/NousResearch/hermes-agent/releases/tag/v1.0.8)（发布于 2026-12-20）的 `main` 源码：
  - [`apps/desktop/docs/canonical-groups.md`](https://github.com/NousResearch/hermes-agent/blob/main/apps/desktop/docs/canonical-groups.md)：gateway 拥有群聊日志与回合；Desktop 轮询状态与日志、改名/解散、Stop/Retry 与成员运行状态；标准群聊是 2–6 个成员。
  - [`bot-mode.md`](https://github.com/NousResearch/hermes-agent/blob/main/apps/docs/content/zh-Hans/user-guide/bot-mode.md#群组与群聊)：一条可见的对话；你的消息触发最多三轮串行发言；被 `@` 者回应，没有提及时所有人可回应；每个成员可简短回复或跳过，全员沉默则安静；硬上限每次发送 10 条消息、3 轮；成员上下文持久；改名保留历史；只有作者消息驱动房间。
  - [`canonical-group-workspace.tsx`](https://github.com/NousResearch/hermes-agent/blob/main/apps/desktop/src/plugins/hermes-bots/canonical-group-workspace.tsx)：房间标题/成员 roster、消息与工具/审批区分、群设置、声明式 `@` 提及输入、不猜测失败状态。
- 以它作为交互与合同参照，不引入其 Hermes gateway/多个远程计算机中继等本项目没有的运行前提，也不复用 Hermes 的桌面数据库或 UI 框架。


## 关键纠正：群聊并入现有 Agent 对话页面

首版曾新增 `group_chat` 工作面、主导航项和独立全页 `GroupChatWorkspace`。用户明确指出这不符合参照：Hermes 的群聊就是现有对话页中的一间房，与普通会话一起出现在标签栏，共用页面框架与输入框；不应有另一套导航或视觉系统。**首版这一交互决定已废弃，不能当作最终实现。** 下列后端合同、持久记录与失败状态保留，纠正集中在前端组合方式。

## 当前交互与实现

1. **一个对话工作面，没有单独群聊入口**：`WorkspaceSection`、`workspaceLocation` 白名单、`AppNavRail` 与 `SidebarNav` 均移除 `group_chat`。旧位置提示中的这个未知 section 走已有 `task` 回退，不自动猜测会话或启动模型。主栏仍只有「对话」「智能体」「推演剧场」等。`ConversationPanel` 第二栏有独立「群聊」分区，行显示头像、房名、成员数、相对时间，右边 `+` 开新建群聊。旧 `simulation` 场次不再混进普通群聊列表，继续由推演剧场进入。
2. **混合标签，不伪造 Agent 会话**：`ProjectShell` 标签列表可以同时包含普通 Agent `sessionId` 和带独立前缀的 `group_chat:<roomId>`，持久化在同一 `storyide.openTabs.<projectId>`。`activeTabId` 是打开标签；普通会话工作态由 App 的 `selectedTaskId` 保持，群聊工作态由 Shell 的 `selectedGroupTabId` 保持。选中群聊会清掉当前普通会话选择但没有删除标签；通过标签或侧栏切回普通会话清掉群聊工作态。`groupChatRoomIdFromTab` 解析房号；Agent stream、Composer、Timeline、artifacts/goal 只接触非空普通 `sessionId`，房间伪 ID 不进入 Agent store 或 `/api/agent/sessions/...`。同一对话会话切到群聊时，SSE 清理不取消已经发出的群聊 HTTP POST；普通 Agent 对话的草稿、标签和消息仍在它自己的会话中。
3. **同一对话页框架与输入框**：`AgentWorkspace` 的 group 分支都在原 `section aria-label="当前任务对话"` 内，仍在 `WorkspaceTabBar`（同一「主页」/会话/群聊标签条、关闭、`+新建对话`）之后。普通会话继续渲染原 `Timeline`、GoalBar、`Composer`；当前是群聊时同一阅读列渲染 `GroupChatView`，其正文/头像/时间/轮次、标题与成员数、设置以及失败提示共用现有设计 token，输入区直接复用 **`PromptBar`**（`Composer` 自身的底层 pill composer），不是新 textarea。`PromptBar` 的 `@` 补全只来自当前房间 custom-agent 阵容，姓名/actor id 最长 token 解析成 `mention_actor_ids`；普通 `/` 命令不存在于作者群聊。pending 作者消息仅本地呈现；POST 返回后由可持久 `events` 刷新替代，失败回填草稿，不伪造回复。
4. **显式状态与恢复**：群聊正文只展示公共可持久文本、失败与取消通知，控制/空输出事件不伪装成发言。`readState` 首次 loading、读取 failed 可重试；已有内容刷新失败明确提示显示的是上次内容。`role=status` 的 `发言中断…`、`已请求停止…`、`本轮已停止…`、`静默`、`重试中/仍未完成` 与禁用/停止按钮都由真实后端状态驱动。失败只可重试未完成成员；Stop 保留真实作者记录。改名更新由服务端返回，更新当前房标题及同前缀 tab；解散二次确认后从列表和标签移除。轮询只在房间可见时，由 Shell 按选中房号加载，不因定时器或打开房间调用模型；切换项目清掉房缓存与选择，所有读写带 `project_id`。
5. **保留的共享运行时**：作者 `send_message` 才推进主调度。沿用 `yanxu-harness 0.8.0a1` 的 `SqliteBlackboardStore`、`ActorViewProjector`、`SqliteGroupStore`、`SqliteControlStore`、`actor_budget_owner`；默认非导演成员，显式 @ 只限定首轮，后续回全体，成员里的 @ 成为下一轮候选；每成员同轮至多一次，空/`skip` 记 `member_skipped`，全 skip 安静；一次发送最多 3 轮/10 次调用。`group_chat` / `collaboration` 的旧 `step`/`run` 拒绝（422 `group_chat_requires_message`），旧 `simulation` 推演不变。`send_message` 写 `author_message`（`run_id`/`message_id`/`client_message_id`/`mention_actor_ids`）及 `actor_message`、`run_failed`、`run_cancelled` 等；`retry_message` 按 durable `already_done`/`calls_made` 只补失败剩余项，重复失败 key 不覆盖旧错误，清进程 cache 后仍可从持久事件恢复。`stop_chat` 取消 provider wait，已完成记录和作者行保留、迟到输出不落库。改名/目标不改历史。发言不写正典/正文/提案；私有/导演事件在默认公开 transcript 不可见。未调用真实 provider，质量/成本未验证；不支持 Hermes 跨机中继、附件、头像上传等外围能力。

## 代码落点（纠正后）

- 后端（沿用首版，不在纠正中重写）：`backend/story_simulation_rules.py`、`backend/agent_simulations.py`、`backend/agent_simulation_runner.py`、`backend/http/routers/simulations.py`；回归 `tests/test_group_chat.py`、`tests/test_simulation_api.py` 及已有 sim runner/rules/storage/crud/convergence 套件。详见上文「参照对象」的后端参照。
- 前端域：`frontend/src/domain/groupChat.ts`（标签前缀/房号解析、最长 @ 句柄、可展示事件），`domain/groupChat.test.ts`。导航/位置：`domain/workspace.ts`、`state/workspaceLocation.ts` 不加新工作面。
- 已有对话外框：`frontend/src/shell/ProjectShell.tsx`（混合 tab 状态、房间读/轮询/项目隔离/生命周期、标签落盘），`frontend/src/shell/AgentWorkspace.tsx`（原对话页内替换阅读列 body，保留同一 tabs 和普通会话 Timeline/Composer）；`App.tsx` 只让普通会话选择接受可空值。
- 房间 body 与弹层：`frontend/src/features/simulation/GroupChatView.tsx`、`GroupChatDialogs.tsx`，沿用 `components/ui/PromptBar.tsx`、`WorkspaceTabBar.tsx`。**删除**首版错误独立全页 `GroupChatWorkspace.tsx` 及其独立工作面测试；行为改由现有页内组件测试和浏览器门禁覆盖。
- 侧栏/主导航：`components/ui/ConversationPanel.tsx` 只将 `group_chat`/`collaboration` 房放普通「群聊」分区；`onOpenGroupChat(roomId)` 打开当前对话页的房 tab，`onOpenGroupChat(undefined, true)` 打开新建弹窗。`AppNavRail.tsx` / `SidebarNav.tsx` 去掉首版新增的群聊主导航项及图标。
- 测试：`features/simulation/GroupChatView.test.tsx`（同一 `PromptBar` 的 @补全、发送、POST 作者消息、真实通知、失败重试/Stop、读失败、改名/解散），`components/ui/ConversationPanel.groupChat.test.tsx`、`AppNavRail.test.tsx`、`ProjectShell.test.tsx`（现有外框不回归）；`browser-tests/group-chat.spec.ts` 用真实临建 vault + 真实 FastAPI 并关闭任何外部 provider，不调真实模型。

## 验证证据（纠正后）

| 命令 | 结果 |
| --- | --- |
| `npm --prefix frontend run typecheck` | 通过（exit 0） |
| `npm --prefix frontend run build` | 最终统一对话 UI 构建 ✓；postbuild map 检查通过；产出 `GroupChatView` / `GroupChatDialogs` chunk，不再产出独立 `GroupChatWorkspace` chunk；`dist/.src-digest.json` 已写（见服务终检的新摘要）。 |
| `npm --prefix frontend test -- --run`（全量） | **232 files / 2291 tests passed**（39.48s，10:24 CST 复跑，含新增域及混合会话/群聊标签集成测试）；旧独立群聊测试删除。 |
| 聚焦：`src/shell/ProjectShell.test.tsx`、`src/features/simulation/GroupChatView.test.tsx`、`src/domain/groupChat.test.ts`、`src/components/ui/ConversationPanel.groupChat.test.tsx`、`src/components/ui/AppNavRail.test.tsx`、`src/components/ui/ConversationPanel.test.tsx` | 全部通过。最终聚焦运行：ProjectShell 63 tests（既有 62 + 新增 1 个混合会话/群聊标签集成测试：同一标签条往返、房间伪 ID 不进 Agent stream/timeline 请求）；GroupChatView 5 tests；域 3 tests；ConversationPanel 原有 1 + 群聊 2 tests；AppNavRail 1 test；SimulationStageWorkspace 回归照常通过（在合并聚焦跑中 70 tests passed）。 |
| `.venv/bin/python -m pytest -q tests/test_group_chat.py tests/test_simulation_api.py` | 11 passed, 1 warning（11 passed / 1 Starlette-anyio warning，2026-12-23 最终复跑）；后端合同沿用先前 runner/rules/storage/crud/convergence 31 passed，无需推倒。 |
| `cd frontend && node node_modules/@playwright/test/cli.js test browser-tests/group-chat.spec.ts --reporter=line` | **1 passed (6.0s)**，紧接最终 `build` 后运行，聚焦最终修复时一条 tab 回归后复跑通过。真实 UI：先打开普通 `普通章节对话` tab，同页面侧栏建立两成员群聊；验证主导航无独立「群聊」项、同一「当前任务对话」section 内同时有普通会话和群聊标签、标签条直接切换到普通 Composer 再切回群聊；复用 `PromptBar` 的 `@节`→`@节奏编辑 ` 补全、发消息、持久 `author_message` 含 mention；两个自定义智能体的 provider route 故意缺配，真实后端跑出 `run_failed` 提示，重试仍未完成，没有 `actor_message` 伪造成功；改名同时更新房头/侧栏/标签、历史保留；解散后 tab 消失且服务 GET 404。普通会话仍可打开它的 Timeline/Composer，未发任何 request 到外部主机（测试收集的非 loopback 请求为空）。 |
| `GET /health`（重启后） | `status=healthy`、`alive=true`、`ready=true`、`ui.built=true`、`code.stale=false`；当前进程 digest 等于磁盘 `dist/.src-digest.json`；首页和 final chunks 200、后端 log 无 ERROR。最终 PID **97515**；实际摘要 `8e8af9e3b2303b34a838174fa00aefd9ffa1d985fceb02d42f771465964f5c63` 与磁盘一致，首页、`GroupChatView-BpbYEe3x.js` 与 `GroupChatDialogs-CtIIQO2A.js` 均 HTTP 200，新进程启动后的日志 ERROR 数为 0，旧独立 `GroupChatWorkspace` chunk 已消失。 |

开发中发现并修过的整合回归（留在记录里，不隐藏）：① 标签插入 effect 只监听旧 `selectedTaskId` 造成群聊已渲染但无 tab；改由 `activeTabId` 驱动并同会话存储。② 房间伪 ID 曾被传入 Agent Workspace 的 `sessionId`，会 misroute Agent goal/stream；现在分离 `sessionId=null` 与 `activeTabId=group_chat:...`，浏览器后端日志不再对房间做 `/api/agent/sessions/...` 请求。③ 标签点击原来直连 App setter，从群聊切普通时不会清空 group 选择；改为经过 Shell `selectTask`，浏览器门禁验证 `tab` 直接往返。④ 页面刷新前先加入标签和点击普通会话之后的回调都通过现有 shell 流，不新建另一套。房间缓存切项目清零，群聊点击不再改推演剧场的已选房号。

## 环境事实、未验证与后续

- 真实 provider 未调用：所有后端状态机是真实 harness 存储 + 确定性 stub，浏览器用真实后端但故意缺配 provider，不触真实模型、不外网、不构造假成功。真实 LLM 的 @ 响应、skip 率、多轮质量和 token 成本需后续明确许可后真集成验证。
- 未为群聊改/重启桌面打包或发布；仅本机 Web 工作区与共用前端。 重启前旧 PID 52408 的 `/health` 为 `degraded`/`code.stale=true`（旧后端在进程启动后又有改动）；这个旧状态不是新 build 验收。第一次 SIGTERM 后 uvicorn 优雅退出卡在浏览器已有的 keep-alive 连接，期间新进程曾报 `VaultInUseError` 未占据端口；旧进程彻底退出后以 SIGTERM 强制退出已完成，重新启动的 PID 97515 健康验证见上表。未改变数据，未用绕过 vault 锁或 reset/revert。
- 未新跑整个全仓库 browser 队列（77 spec）或全量 Python 套件；本轮已跑聚焦后端 11、前端全量单测、typecheck/build 和针对性真实浏览器门禁，未增加 xfail/known red 条目。全量 Python 之前已有环境/分支基线失败不归本次群聊合同。
