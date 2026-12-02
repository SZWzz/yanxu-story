# Yanxu MCP 客户端宿主接入实施计划（DeepSeek）

日期：2026-10-20（Asia/Shanghai）。状态：**已实施**（YMC00–YMC08）；验收结论、偏离与既有失败分类见 [YMC-AC01–32](../../implementation/mcp-client-host-acceptance.md)。

交接：[可复制实施指令](../../implementation/mcp-client-host-deepseek-handoff.md)。
事实、基线与后续证据：[进度与发现](../../implementation/mcp-client-host-progress.md)。
退出标准：[YMC-AC01–32](../../implementation/mcp-client-host-acceptance.md)。

## 1. 判断：两种方向混淆，新增客户端尚未落到产品

当前不是“已接好的 MCP Client 把请求发反了”，而是两种不同能力：

```text
已有：外部 AI 的 MCP Client → Yanxu mcp_server（stdio）
                               → StoryIDEClient（普通 HTTP 客户端）→ backend /api/*

目标：作者 → Yanxu Agent → 唯一工具授权/operation 网关
                         → yanxu_harness MCP Client → 外部 MCP Server
                         ← 结果、失败或未知状态 ←
```

`mcp_server/client.py` 的 client 指“Yanxu REST API 的客户端”，不是 MCP Client。
旧方向对“让别的 AI 操作 Yanxu”成立；若把它当成“让 Yanxu Agent 使用外部工具”，产品方向确实相反。
本轮补第二条链，不通过修改旧 Server 协议、让 Agent 绕回自己的 REST API 来实现。
MCP 的 Host/Client/Server 角色也符合[官方架构说明](https://modelcontextprotocol.io/docs/2026-07-28/learn/architecture)。

### 已核实的本地事实

| 事实 | 依据 |
| --- | --- |
| 已固定并安装 Harness `0.3.0a1` | `scripts/harness_artifact_pins.py`；`vendor/harness/source.json`；分发元数据 |
| 升级只采用基础 wheel，未接 MCP 产品服务配置 | [本次升级记录](../../implementation/harness-0.3.0a1-adoption.md) |
| wheel 提供可选 `integrations/mcp/`，extra 锁 `mcp==2.3.0`、`jsonschema>=4.20.0` | wheel METADATA、已安装模块公开 API；SDK 当前未安装 |
| 旧入口为 Server，工具调用转 REST | `mcp_server/server.py#MCPServer`、`mcp_server/client.py#StoryIDEClient`；[历史审计](../../audits/0.3.3-mcp-capability-audit.md) |
| 宿主工具合同以 Pydantic 模型投影/校验参数 | `backend/agent_tool_contracts.py#ToolDefinition`、`backend/agent_runtime/tools.py#argument_validator_for` |
| 宿主桥接目前不保留 MCP 定义的 guard，也不归一中性结果 | `backend/agent_runtime/harness_gateway.py#harness_definition_for`、`backend/agent_runtime/tools.py#core_tools`、`backend/agent_runtime/harness_ports.py#HostToolGatewayBackend.execute` |
| 自动核对目前限于指定的本地故事/文件工具 | `backend/agent_service.py#AgentService.reconcile_operation` |

这意味着**换 wheel 不等于客户端接入**；直接把 `McpToolAdapter` 返回值塞进普通 handler 也不成立：
宿主可能把显式失败/unknown 包装成普通成功，动态 schema 和旧审批漂移保护也可能丢失。
这些是接入前需补齐的合同，不声称现有本地工具已经触发 MCP 故障。

## 2. 交付范围与不变量

本轮完成 MCP **Tools** 的宿主产品链：stdio + Streamable HTTP、发现/绑定/路由、只读调用、
写入具体预览与审批、结果归一、重启恢复、目录变化、配置管理和作者可见状态。
首轮接通只读链是中间检查点，**写入和 unknown 恢复未验收不能宣布本计划完成**。

采用 Harness 已支持的显式协议 `2025-11-25` / `2026-07-28`；不手写协议栈，不跟随网页最新协议临时改包。
SDK 高层 `Client.call_tool` 有自动重发风险；使用发行物提供的适配器，其低层 one-shot 行为已经过包级验收。
本轮仍需宿主实测，不能只引用 `vendor/harness/mcp-gate-report.json`。

暂不承诺 Harness 尚未提供的 Resources/Prompts、自动 OAuth/刷新、sampling/elicitation、MCP Tasks、
图像/音频/blob、市场与自动安装服务端。连接已配置的 stdio 命令可启动进程，不等于自动下载安装。
不把旧 Server 的 `2024-11-05` 常量改成新日期来冒充协议兼容。

必须保持：

1. 唯一已安装 Harness、唯一模型循环；不改 `packages/agent-harness` 冻结参考树或 site-packages。
2. 唯一宿主 operation/interaction 账本；不另建 Harness `SqliteExecutionBackend` 或内存审批真相。
3. 服务定义可全局复用，项目启用、绑定、授权和运行结果按服务端 `project_id` 隔离，默认不授权所有项目。
4. 发现不等于部署资格，部署不等于本批声明，声明不等于批准；执行复核实际本批声明与当前授权。
5. 本地故事正典仍由既有故事工具维护。外部结果作为有来源的数据，不能自动采用为正典。
6. 远端 hints、描述、instructions、工具名不决定权限；写工具的效果和审批由宿主绑定确定。
7. 一次准入至多一次远端 `tools/call`。重连、目录刷新、模型续跑和浏览器重试不授予重放权。
8. 已发可能有副作用但无终态证据 → `outcome_unknown` 并阻断后续派发；停止/断线不等于远端撤销。
9. 未启用 MCP、SDK 缺失或外部服务失败时，普通写作和已有本地工具继续可用；不伪造成功。
10. MCP 配置仅通过作者设置或宿主部署管理；不允许模型通过文件、shell、工具参数添加服务或读取凭据。

## 3. 配置、作用域与公开接口合同

### 3.1 存储 owner

- 非秘密服务配置：新增 `backend/mcp_settings.py`，采用用户级配置文件，与已有全局配置目录相邻，
  支持测试环境独立路径覆盖。保存稳定 `server_id`、显示名、transport/protocol、revision、
  command/argv/cwd 或 URL、非秘密 env、secret 引用、limits、启停。不放入项目故事表。
- 秘密：新增 MCP 命名空间，复用 `backend/provider_credentials.py` 既有加密、原子写和跨进程锁机制，
  不伪造 Provider 品牌。必要时抽出通用 secret primitive，保持现有 provider 文件兼容。
  HTTP header 与秘密 env 的值加密；禁止 URL/argv 塞秘密。secret rotation 有独立 revision。
- 项目 grant：新建可增量迁移的项目配置表（建议位于该项目 `agent.sqlite3`），保存 server 引用、
  工具绑定、显式效果、policy revision、启用状态。它不是 operation 账本。
  会话/子任务只能再收窄，不可扩大项目 grant。
- 跨文件更新先完整校验，再原子写入新 revision；凭据或配置写入不完整时禁止新 revision 生效。
  删除服务先撤权/失效再关连接；不删除历史 receipt 或原等待依据。
- 秘密存储路径和 key 文件纳入备份排除注册，覆盖“配置路径被误设进 vault”的情况。
  项目备份只带非秘密 grant/冻结绑定和回执，恢复后缺服务或 revision 不符显式禁用/阻塞，不自动连接执行。

### 3.2 权限与身份

本地 scope 至少区分 app runtime、project、server、authorization revision、credential/config revision、protocol、transport。
派生给 `McpServerConfig.authorization_scope/config_revision`；不同项目不得因引用同一个服务而共享有状态进程。
session 级受限凭据/授权不同也须隔离；完全相同且宿主证明可共享的 scope 才可复用连接。
不把远端 `serverInfo.name` 当身份，不让模型选择连接、command、URL、header 或本地 project 身份。
远端业务参数里若合法存在同名 `project_id`，它只是远端字段，不能改变 Yanxu 的本地 scope；
不得把本地权威身份批量注入外部 schema。具有宿主身份歧义的绑定须明确映射或拒绝。

只绑定作者批准的原始远端工具名。未知效果默认不部署；`readOnlyHint` 可提示作者，不能自动归为只读。
首版外部有副作用工具采用具体操作确认（ask/auto/full 均须有效的该次预览批准），
这是**本方案对外部操作的保守默认政策**，不改变已有本地工具三模式。
通过显式 `external_action` 效果/政策标记实现，不靠工具名前缀、提示词或把所有工具伪装成本地故事写。
若使用 `author_action`，必须确保本地故事确认/auto-adoption 旁路不能套用外部操作。

stdio 使用 argv、不走 shell；启动前作者确认可执行程序、参数和目录，明确这是宿主进程权限，
不称为项目沙箱。环境用显式允许清单，不能继承 Provider 密钥或整个 `os.environ`。
HTTP 复用适配器的 https/loopback opt-in、凭据不进 URL、跨源跳转拒绝；
设置只能使用作者批准的服务目标，不提供模型可控任意 URL 代理。

### 3.3 API 与 UI 合同

建议新增独立 router `backend/http/routers/mcp.py`，沿既有认证和 runtime 获取方式注册。
命名可在 YMC00 微调并记录，语义不可删减：

| 建议接口 | 语义 |
| --- | --- |
| `GET /api/mcp/servers` | 配置摘要、revision、secret presence；零网络/零进程 |
| `POST /api/mcp/servers`、`PUT/DELETE /api/mcp/servers/{id}` | 作者管理；expected revision CAS；秘密只写，不回读 |
| `POST /api/mcp/servers/{id}/discover` | 显式、有期限的连接与目录发现；只能 list，不跑业务工具 |
| `GET /api/mcp/servers/{id}/status` | 内存/持久安全摘要；零主动探测 |
| `GET/PUT /api/projects/{project_id}/mcp-bindings` | 已验证项目的 grant/效果绑定；expected revision CAS |
| 既有 interaction/continuation API | 具体操作的预览、批准、拒绝、取消与恢复；不新开审批系统 |

这里的设置 API 允许作者输入外部服务参数；Agent 消息 API 仍只收自然语言与有界上下文，
不接受新增 MCP 权威字段。配置管理与 Agent 自动执行是不同入口。
公开 DTO 只返回有界白名单；编辑设置可读取非秘密 command/argv/URL，运行事件/模型/history
不带完整配置。secret 字段只返回 saved/missing 等状态，禁止“掩码字符串当新密钥”覆盖。

## 4. 执行链与适配落点

建议新增 `backend/agent_runtime/mcp_runtime.py`（连接/目录）、`mcp_tools.py`（定义桥接）、
`mcp_reconciliation.py`（证据核对）；业务配置留在 `backend/mcp_settings.py`。
文件名允许按单一职责微调，owner 与下列合同必须稳定。

```text
项目 grant + 配置/凭据快照
  → McpClientManager → discover_catalog（显式 McpToolBinding）→ McpToolAdapter
  → 单一 AgentToolRegistry 的受限远端定义
  → tool_exposure/回合内发现/容量预算 → core ToolSpec
  → HarnessToolPath → HostToolGatewayBackend → 宿主授权/intent/CAS
  → adapter definition 的 handler → ToolExecutionResult
  → 宿主归一并 settle 同一 operation → 中立状态 → 模型与 Timeline
```

### 4.1 schema 和声明

保留 Harness `local_alias` 和原始名称映射；Provider 名称编码仍走现有
`tests/agent_runtime/test_provider_tool_names.py` 所约束的转换。远端同名、大小写和截断不能覆盖本地工具。

给宿主 `ToolDefinition` 增加**可选的原始 schema/校验扩展**（或等价的统一协议），
维持旧 `args_model` 路径默认不变。MCP 分支直接用 Harness 的 JSON Schema 验证与原始 mapping，
不把任意 JSON Schema 翻译成简化 Pydantic 字段，不补默认值、不强制类型、不删未知字段。
通过统一 helper 供 preview、argument validator、gateway、exposure 和 schema 缓存调用；
避免每个入口各写一套判断。缓存键包含冻结定义版本，不可无限缓存每次发现产生的临时模型类。
远程 ref、未知 dialect、分页/工具数/schema/总字节超限沿适配器显式拒绝，不能截断成“完整目录”。

路由只影响首批声明；远端工具在 deployment snapshot 中具有稳定、项目隔离的来源/分类元数据。
**实施时采用的机制（替代原「走 `request_tool_capabilities` 同任务发现、下一批生效」）**：项目 grant 里
显式绑定的工具在回合开始时随注册表附上，并作为首批声明的一部分进入 `routed` 路由（补声明只针对
`category == "mcp.external"` 且带冻结 `binding_metadata` 的定义）。理由：能附上的工具在回合开始时就
已经全部附上，中途没有第二批可加；而未被 grant 绑定的远端工具根本不会注册，因此「整份远端目录塞进
提示词」不会发生。执行层仍对 MCP 读写都校验「本回合已声明」，未绑定/未声明一律零派发。
目录未就绪/连接失败显式返回 unavailable/pending，不让普通 Agent 受理等待所有外部服务。
同项目多个会话的声明清单不能被全局可变 registry 刷新污染。

### 4.2 唯一账本与中性结果

宿主在 handler 前、且授权/校验之后记录 intent，并用已有 lease/CAS 获得执行权。
对 MCP 明确归一 Harness `ToolExecutionResult`，保持普通 handler 返回值合同：

| 观察 | 宿主事实与后续动作 |
| --- | --- |
| terminal success（含空成功/structured-only） | applied/成功 receipt；有界文本进模型，完整合法结果按现有隔离存储/读回合同保存 |
| `isError=true`、完整远端失败 | failed，保留脱敏业务错误；不声称回滚，不自动重放 |
| 未批准、非法参数、已撤权/未声明 | 零远端调用；不留下假 running intent |
| 能证明未派发（`not_sent`） | 明确 failed/not_sent；与可能已派发区分 |
| 可能已派发后的超时、断流、无合法终态或取消 | outcome_unknown，暂停并阻断剩余工具/模型继续执行 |
| 不支持内容/多轮交互 | 使用适配器明确结果；可能有副作用时 unknown，不能包装空成功 |

`HostToolGatewayBackend.execute` 当前把普通返回值判为 succeeded；宿主 `_invoke_definition`
当前主要凭异常/command timeout 分类。本轮必须在**唯一宿主 settle 处**接入中性结果，
然后让桥接按同一事实投影，不能只在最外层改 UI 状态。
错误归一不可依赖“outcome unknown”字符串匹配；失败/unknown 不能先被 `_bounded` 或 `str()` 吞掉。
至少对所有已部署 MCP 调用（含 read）保留稳定 operation 与结果状态，保证 receipt 复用；
本地只读工具不必为此强制新增账本写入。

handler 的 `RunContext` 使用宿主同一个 operation/session/run/attempt/project 和取消/期限，
不能自建身份。连接/调用期限取服务限制与本次运行剩余期限的更小值。
不创建第二个 gateway/内存审批去执行实际 MCP 调用；示例中的 SQLite backend 不复制到宿主。
相同准入并发、重启、收到回执后进程退出等窗口必须证明远端调用至多一次；
这不宣称远端业务具有分布式 exactly-once 保证。

### 4.3 冻结绑定与恢复

tool version、server_id、原名/alias、输入/输出 schema 摘要、效果/政策、配置/secret/scope revision、
协议/transport 绑定进 checkpoint、预览和 operation 的服务端 metadata；不存 header/env 原值。
复用 Harness `dispatch_guard/check_binding`，从 MCP 定义传到宿主声明桥接和实际调用前检查，
不能在 `harness_definition_for`/`core_tools` 中丢失。旧数据没有 MCP metadata 的本地调用按原合同恢复。

审批恢复前、重连后和显式刷新时重新确认目录；常规运行使用有界缓存，
首次声明/失效后做发现，不每次工具调用无条件全量 list。已观察到漂移、刷新失败、撤权或 secret rotation
必须让旧快照失效。阻断发生在远端调用和后续模型请求之前，原等待保持可解释，不吞审批继续跑模型。
重建连接的代次变化与定义语义变化分开记录；具体冻结规则服从发行物的 guard，
不得为恢复方便绕过其拒绝，也不声称发现和远端执行之间无竞态。

已有 applied 回执读取不需要再次访问远端；旧 unknown 不允许通过“服务重新上线”或“目录未变”收敛。
现有 `AgentService.reconcile_operation` 的本地文件允许清单不能直接套用外部业务。
新增**宿主配置的证据 resolver**：只调用批准的只读核对工具，绑定原 server/scope、operation、
参数指纹和业务对象/远端记录，验证目标版本/内容或远端操作回执后 CAS 收敛。
可证明 applied / 可证明 not_applied / 不足以判断三分；没有证据能力的服务保持 unknown，UI 明确说明。
不提供“点继续即当作成功”的核对。证明未应用后若要重新执行，必须新 attempt/新具体批准，旧行保留。

**实施时的具体形状（与上面一致）**：核对配方由作者写进项目 grant 的工具绑定
`verification = {remote_name, arguments: {"<name>": "$<原调用参数>"|字面量}, applied_when: {field, at_least|equals}}`，
随冻结绑定进入 operation 的 `mcp_binding`。`AgentService.reconcile_operation` 遇到带 `mcp_binding` 的
operation 时构造 `verification_reader`（同 server/scope、只调用仍被授权的只读工具），CAS 收敛；
读不到/答非所问/工具已撤权 → `insufficient_evidence` 且保持 unknown。HTTP 的 `decision` 对这类操作
可以是 `null`（作者点的是“去核对”，不是“判定”），Timeline 只在有配方时给“核对服务端证据”按钮。

### 4.4 生命周期、数据与子任务

McpClientManager 在其实际使用的同一 event loop 创建/连接/关闭，由 app runtime/AgentService owner 管理；
不能在同步 `_prepare_claimed_run` 或每个 handler 内 `asyncio.run()`，也不跨 TestClient/app 复用。
设置发现请求与 Agent 使用须通过同一 owner 或各自独立受限 scope，不跨 loop 交接活连接。
shutdown 先停止新派发，再有界等待/取消并持久分类，最后关闭 manager 和 stdio 子进程组。
关一个项目/服务/调用不能误杀其他连接；关闭后缓存清空，多次启动可正常重新构建。

远端输出是外部数据，保留来源，不提升成系统指令；模型文本与公开 DTO 分开投影。
已知凭据在适配器边界清洗，配置/异常/嵌套结果/回执/事件/浏览器/备份均做哨兵验证。
大结果遵循现有 artifact/offload 与精确引用授权；不得让当前会话读其他项目/孩子的完整结果。

当前子任务采用既有工具子集政策；MCP 不得因注册成功而自动进入所有孩子。
本轮保证不扩权、不另获额度、取消传播与零隐式连接。若既有子任务策略明确允许某绑定的只读工具，
使用同一个子运行身份和精确子集；不为本轮扩大子任务写入/多层委派范围。

## 5. 实施阶段（逐阶段 RED → GREEN）

每阶段更新 progress/AC/`docs/implementation/rebuild-progress.md`，记录真实命令、节点与结果。
以下“失败测试”是未来实施要求，本轮规划没有编造 RED。

| 阶段 | 先写并运行的失败测试 | 实施落点与退出条件 |
| --- | --- | --- |
| YMC00 基线/ADR | 收集并锁定当前宿主缺口；SDK 缺失状态和启用依赖的合同测试 | 冻结当前工作树、已有失败 node、公开 API、owner、依赖闭包；确认唯一 wheel；建立基座/extra 双环境。不得先下载服务端 |
| YMC01 配置与授权 | A/B 项目 grant 隔离；秘密不回读/备份；revision 冲突与写失败不生效 | mcp_settings、secret 扩展、项目增量迁移、管理 API；未配置默认不启动；删除撤权与恢复禁用 |
| YMC02 连接与目录 | 真 stdio/loopback HTTP 发现；隔离、超限、断线、shutdown 进程检查 | mcp_runtime；惰性可选加载、同 loop 管理、有界目录与缓存失效；测试连接不执行业务工具 |
| YMC03 定义/路由/只读 | 真远端 JSON Schema oneOf/ref 正反例；声明/校验参数一致；生产自然语言链能读 | 可选 schema/validation 合同、mcp_tools、exposure/发现/Provider alias；非 MCP schema 与授权快照不变 |
| YMC04 远端效果/审批/账本 | 中性 failed/unknown 返回值先不能被判成功；未批零次、批准一次 | 统一 settle、具体审批、dispatch_guard、完整结果与 Timeline；ask/auto/full 组合及同 operation 并发通过 |
| YMC05 重启/漂移/核对 | 真实进程在远端已写/本地未 settle 处退出；审批后目录变化；A/B/C 部分批次 | checkpoint 冻结、失效/拒绝续跑、证据 resolver；旧回执复用、unknown 屏障、迟到结果与 lease CAS；无证据保持未知 |
| YMC06 设置与作者闭环 | 管理/发现/项目启用/审批/断线未知的组件与 browser 测试 | 既有设置页增加“外部工具（MCP）”；服务与项目启用分开；同 Timeline 预览/失败/核对；SDK 缺失给安装指引，浏览器不执行 pip |
| YMC07 隔离/打包/恢复 | 未启用无 SDK 的冷启动；树外 extra 离线安装；备份恢复与项目删除 | dependency/lock/wheelhouse、Docker/安装文档、迁移/备份/删除、子任务收窄与 secret 哨兵；旧 mcp_server 回归 |
| YMC08 验收/交接 | 全部 AC 汇总，故障窗口和宿主端到端单独核对 | 定向→全回归、浏览器/安装证据、已知基线逐 node 比较；32 项有结论再收口，真实平台阻塞如实保留 |

YMC03 不作为最终交付；YMC04/05 是该计划核心。YMC06 应调用同一后端合同，不另起独立 MCP 工作台。
配置展示区分 disabled/SDK missing/connecting/ready/failed/stale；调用显示 waiting approval/running/failed/canceled/unknown，
不要以连接 ready 代替业务成功。保存配置不自动跑测试工具；发现是作者显式操作。

## 6. 依赖与验证

在保留 `yanxu-harness==0.3.0a1` 基础依赖和固定 wheel 的前提下，新增 Yanxu 的 MCP 可选 extra，
引用同一固定版本的 `[mcp]` 能力。requirements/constraints 的解析不得从索引换装另一份 Harness。
对 extra 的传递依赖建立可复现闭包；树外 base/extra 双安装。MCP 关闭时普通启动不需要 SDK；
配置启用而 SDK 缺失报告 `dependency_missing`，本地工具继续工作，不 silent skip。
若宿主合同所需公共能力确实不够，记录最小包级缺口并按新版本正常发 wheel/pin；
禁止同版本替包、编辑冻结副本或把所需 AC 删掉。

新建 `tests/mcp_host/`：真实 stdio 子进程和 loopback HTTP 服务，使用临时 vault 和哨兵凭据。
模型层可用测试注入的 scripted provider，但远端 RPC/进程/业务写入必须是真的；报告分清两者。
核心宿主链至少：自然语言提交 → 真实 AgentService → 声明 → 模型工具请求 → 网关 → 真 MCP →
持久回执/审批恢复 → 下一轮模型输入 → public Timeline。不得只直调 adapter 或 HTTP 业务 handler。

基线已运行：

```bash
.venv/bin/python -m pytest -q tests/test_mcp_story_tools.py \
  tests/test_harness_artifact_lock.py tests/agent_runtime/test_harness_runtime_guard.py
# 2026-10-20：18 passed in 0.68s；不代表客户端接入验收。
```

未来实施门禁（新增文件名按最终落地同步）：

```bash
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/mcp_host
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard \
  tests/agent_runtime tests/test_agent_core_boundaries.py tests/test_harness_artifact_lock.py \
  tests/test_harness_adoption_migration_rehearsal.py tests/test_backend_bootstrap.py \
  tests/test_http_agent_router.py tests/test_agent_transcript_archive.py tests/test_mcp_story_tools.py
.venv/bin/python -m pytest -q
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run build
npm --prefix frontend run test:browser
.venv/bin/python scripts/build_harness_wheel.py --verify
.venv/bin/python scripts/ha00_harness_contract_probe.py
.venv/bin/python scripts/ha01_harness_install_proof.py
docker compose config --quiet
git diff --check
```

安装门还必须新增 extra 树外证明，不能把现有 base 安装 11 项通过当作 extra 安装通过。
受支持的两个协议 × 两个传输在宿主至少都过 discover/read 基本合同；审批/unknown 的故障用例覆盖两个传输。
不运行原地改写源码的 mutation battery；没有独占树时不能启动它。
不跑真实 Provider、作者已有 MCP、真实 vault 或秘密；这些另需作者实际授权。
无解释器/平台/网络依赖资源就记录 exact error，不把未运行或 skip 写成通过。

## 7. 最终交付口径

必须提交可审查差异、阶段 RED/GREEN、32 项 AC 当次证据、远端请求次数和业务计数、
跨进程恢复窗口、schema/声明/审批指纹、秘密扫描、项目/子任务隔离、base/extra 树外安装和 UI 闭环。
旧 Server 是独立出口，继续保留名称/测试/CLI；文档统一明确“外部调用 Yanxu”与“Yanxu 使用外部工具”。
只读链通过、包级 92 项通过或连接测试成功，均不能作为整个宿主 MCP 完成的替代结论。
