# StoryIDE Agent 授权运行时与二次审阅移除计划

日期：2026-09-15  
状态：已完成（确定性门禁通过；真实 provider canary 需单独授权）

## 决策

Agent 的“待审阅队列”不再作为第二个授权入口。作者在 Agent 会话上选择授权模式，服务端按工具定义、风险等级和项目边界决定工具是直接执行还是在对话中请求一次批准：

- `请求批准`（`ask`）：只读操作自动执行；写入和高风险操作在执行前请求批准。
- `帮我批准`（`auto`）：项目内低/中风险常规变更由当前会话预授权；命令、Skill 写入和其他高风险边界仍请求批准。
- `完全访问`（`full`）：已注册 Agent 工具可在当前会话内执行，但不能越过服务端项目路径、命令 allowlist、项目隔离和系统安全边界。

授权模式是会话级、持久化、项目隔离的；每个 turn 固定一份授权快照，运行中的 turn 不因 UI 切换而改变权限。Agent 工具仍写入 operation journal，便于审计、恢复和处理 unknown outcome。

## 实施范围

1. 后端增加 server-owned authorization policy、session 字段迁移、创建/切换授权模式 API 和 turn snapshot。
2. Tool Registry 在同一权限策略下处理 ask/auto/full：ask 使用 durable approval interaction，auto/full 使用会话授权并保留 operation journal；canonical typed story changes 在授权边界后直接写 Story Commit，不再需要第二次 Story Control 确认。
3. 前端 Agent 面板移除独立“待审阅”队列，新增授权模式选择器和边界说明；批准卡片直接表示“授权后执行”。
4. 保留非正典候选资源的候选/暂存语义。它们不是 Agent 二次审阅队列，不能被误标为已经写入正典。
5. 补充项目文档、双语文案、API/运行时/浏览器回归和发布门禁记录。

## 安全不变量

- 浏览器不能提交 provider、模型、工具参数或服务端权限字段；授权模式只通过受限枚举 API 更新。
- `full` 只放宽已注册工具的交互等待，并按明确的 full-only 规则展示受限命令工具；它不放宽 workspace path、隐藏路径、命令 allowlist、网络/系统边界或 project_id 校验。
- Skill 内容不能授予权限；Skill 写入仍属于高风险操作。
- provider secret 不进入 session、turn、event、operation preview、history、项目数据库或 Bash 环境。
- operation、Story Commit、失败、取消和 unknown outcome 都保持可审计，不以隐藏 proposal 或伪成功替代终态。

## 验收

- 默认新会话为 `ask`；切换后刷新/重新打开仍保持当前模式，跨项目不泄漏。
- Agent 页面可直接选择三种模式，不显示独立 Agent 待审阅队列。
- auto/full 不为已获会话授权的常规变更创建 waiting approval interaction；ask 仍能在对话内批准/拒绝。
- typed canonical story change 授权后产生 Story Commit；候选内容继续明确标记为候选。
- Python、前端 type/unit/build/browser、Compose、py_compile 和 diff gates 全部通过；真实 provider canary 仍按凭据和外部请求授权单独记录。

## 实施结果

- 新增 server-owned `backend/agent_authorization.py`、session 授权字段增量迁移、创建/切换授权 API 和 turn 级授权快照。
- Agent 面板删除独立待审阅队列，加入会话授权选择器；旧 Agent review 样式与误导性文案清理，Story Control 候选仍保持明确的候选/暂存语义。
- typed entity/relationship/fact/thread canonical tool 在 ask 的一次批准或 auto/full 的会话授权后直接记录 Story Commit；`run_bash` 仅在 `full` 会话进入模型工具目录，且仍受 direct-argv/allowlist/workspace 安全边界控制。
- 验证：Python **228 passed**；前端 typecheck、unit **3 passed**、build；browser **39 passed**；py_compile、Compose、diff check 全部通过。
