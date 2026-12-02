# MCP 客户端宿主接入：交给 DeepSeek 的实施指令

状态：**已按本文件实施**（YMC00–YMC08 全部落地；验收结论与既有失败分类见[YMC-AC01–32](mcp-client-host-acceptance.md) 与[进度与发现](mcp-client-host-progress.md)）。
唯一方案：[YMC00–YMC08](../superpowers/plans/2026-10-20-mcp-client-host-adoption-deepseek-plan.md)。
配套：[进度与发现](mcp-client-host-progress.md)、[验收清单](mcp-client-host-acceptance.md)。

以下内容可直接交给 DeepSeek：

> 请按上述 YMC00–YMC08 方案，在当前 Yanxu 实际工作树实施 MCP 客户端宿主接入。先读 AGENTS.md/RTK.md、方案、进度和 AC，核对当前代码与已有未提交修改；有 .codegraph 时先用 CodeGraph，不 reset、不恢复整树、不覆盖其他修复。
>
> 方向必须明确：已有 `mcp_server/` 是外部 AI 操作 Yanxu 的 Server；`StoryIDEClient` 是 REST 客户端。目标是 Yanxu Agent 经唯一工具网关调用外部 MCP Server。保留旧入口，不让本地 Agent 绕到自身 MCP/REST，也不把改 Server 协议当作完成客户端。
>
> 复用已固定发行的 `yanxu-harness==0.3.0a1` 之 `yanxu_harness.integrations.mcp`，支持 Tools、stdio/Streamable HTTP、两种已支持协议。项目 .venv 当前没有 MCP SDK；增加可重现的可选 extra 和安装证据。不要重写 SDK/连接器、编辑 site-packages 或 packages/agent-harness 冻结副本；若确需包级公共能力，按正常新版本发行与 pin，不同版本不混装。
>
> 按基线/ADR → 配置凭据和项目 grant → 同 loop 连接目录 → schema/路由/只读 → 效果归一和具体审批 → 重启/目录漂移/证据核对 → 设置页闭环 → 隔离打包 → 最终验收的顺序逐阶段实施，每阶段先 RED 再最小实现 GREEN，并更新 progress、AC 和 rebuild-progress。只读通过只是中间检查点，写入、unknown 与恢复必须做完。
>
> 三个最容易出现的假完成必须用生产链测试挡住：动态 JSON Schema 被简化或 Pydantic 改参；显式 ToolExecutionResult.failed/unknown 被宿主普通返回路径判成 applied/succeeded；MCP dispatch_guard/冻结定义在宿主 ToolDefinition/ToolSpec 桥接时丢失。复用唯一宿主 operation/interaction 账本，在唯一 settle 处归一，不能再开 SqliteExecutionBackend 或内存审批来绕过去。
>
> 外部有副作用调用默认三模式均需当前具体预览批准，本地工具政策不改；发现/hints/路由不能扩权。项目隔离的 grant、config/credential/policy revision、原名/alias/definition fingerprint 必须贯穿声明、预览、operation 和 checkpoint。未批准/未声明/参数错/撤权零远端；一次准入最多一次 tools/call。派发后超时/断流/取消不代表未执行，保留 outcome_unknown 并暂停；重连和刷新不能重放旧写入。
>
> 对账采用绑定原操作的只读业务证据；当前本地文件 reconcile 允许清单不是通用外部核对。证据不足保持未知，不能用一键“继续”当成功。成功旧回执直接复用，不再次派发；已观察到目录变化或刷新失败让旧审批失效，远端和下一模型请求均为零，原等待不丢失。真实子进程退出覆盖 remote-write/local-settle 崩溃窗口及 A已结算/B未知/C未发的部分批次。
>
> 设置在现有设置页增加“外部工具（MCP）”，做服务配置、显式发现、项目启用/工具绑定和状态；具体审批与核对复用现有 Timeline。秘密复用用户级加密设施，配置/日志/模型/浏览器/回执/备份不泄漏；stdio 只用作者配置的 argv/env，不继承 Provider 密钥，不宣称项目沙箱。不为 MCP 扩大现有子任务范围或额度。
>
> 使用临时 vault、哨兵秘密、真 stdio/loopback HTTP 服务及注入的 scripted provider 做宿主端到端。当前 18 项旧 Server/制品/运行时基线通过只供比较，不是新 MCP 验收。按 YMC-AC01–32 逐项填当次节点和命令，补 base/extra 树外安装、备份恢复删除、frontend/browser 和既有 Agent 回归。旧失败逐 node 比对；skip、依赖/平台阻塞、未运行真实 Provider 都如实写，不复用旧通过数字冒充。
>
> 不运行真实 Provider 或作者现有 MCP，不读取真实秘密/故事正文，不重启正在运行的作者服务，不自动重放历史任务，不提交/推送或删除旧 MCP 能力。实施完成再报告实际差异、证据与剩余边界；本文件是交接方案，不能先改成“已完成”。
