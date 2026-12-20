# 工具路由实施期间的设计变更清单

日期：2026-10-08。状态：**七项合同已在当前 main 工作树补齐并完成定向验证**。本记录下方保留最初采样事实，并追加本轮实施结果；本轮没有向其他聊天发送消息。

## 初始采样状态（历史记录）

共享源码树为 `<REPO>`，main HEAD `2d7d9c7`，有进行中的未提交修改。backend/agent_tool_routing.py 已有能力/profile/规则；agent_runtime/tool_exposure.py 已有清单/双指纹；registry 正在登记 request_tool_capabilities；runner、Provider、checkpoint、envelope 及相应测试已修改。

当前观察到的路由元数据仍用 read/generate/apply 组合；materials.propose 和 blueprint 的候选能力以 generate 等阶段表示。story.context 能力声明同时含 get_current_context 和 preview_story_context；ToolCapability 字段当前没有新增的 available/absence_reason/forbidden_substitutes 结构。以上是采样时的代码事实，不是正在编写代码的最终评审结论。

可见聊天列表未定位到明确的 luna 工具路由实施聊天，本会话没有向其他聊天发送消息，也不声称知道它启动实施时读取的确切方案版本。

## 需要逐项对齐的合同变更

| 变更 | 最新设计要求 | 对齐边界 |
| --- | --- | --- |
| 四档阶段 | read / propose / generate / apply；propose 可存建议，但不改本体或在批准后自动采用 | 更新元数据、组装、发现、恢复中的阶段解释和行为测试；不能只改枚举名字 |
| 作用域否定 | 不动正文/设定本体保留纯 propose；不存候选/禁止任何写入则也禁止对应候选写 | 读取/建议/新生成/实际采用各自有对象证据，主题相似度不升级阶段 |
| 实际效果核验 | 用显式副作用字段检查 handler 与批准后路径，不按 stage_ 名称 | current-main 的 stage_material_change 仍有 auto_commit_on_approval=True；纯 propose 前先闭合该合同，不借用其他工作树定义 |
| 无绕过组合 | 缺结构化工具不回退 run_bash/直连运行器/通用文件写入 | 目录的 mutation_domains/forbidden_substitutes、组装和发现共用约束；执行仍核对服务端目标 |
| 目录可用性 | 工具未注册与授权不可见分开，缺失组 available=False | 三树历史导出均注册 run_bash；不能将 ask 下隐藏误记成未注册；以当前实际注册表为准 |
| 上下文读取 | 同目的 current/preview 二选一，不把整组当成必需工具 | 依赖闭包与发现也不得把二者重复补入；明确比较任务才有例外 profile |
| 来源冻结 | 目标树、工具/schema hash 与 profile 同源，其他树仅比较参考 | 进行中的新增发现工具会改变基线；原 79/64/48 为较早采集快照，不能当作完成实现后的最终计数 |

## 逐项对齐结果

| 变更 | 当前实现 | 验证 |
| --- | --- | --- |
| 四档阶段 | 目录、profile、路由和发现均区分 read / propose / generate / apply。资料候选工具的审批只创建 pending 提案，作者仍须单独采纳；生成与正典写入按不同副作用标记。 | `test_agent_tool_router.py`、`test_tool_discovery.py`、`test_extensions_and_flows.py`、`test_agent_material_proposals.py` |
| 作用域否定 | 加入候选禁止、正典禁止和禁止全部写入的独立规则。路由结果记录对象域与来源证据；语义补充必须命中对象域，不能自行提升阶段。 | 规则正反例、未限定语义不路由、候选/正典否定专项测试；65 个正例自检零遗漏、63 个反例零误匹配 |
| 实际效果核验 | `ToolDefinition.side_effects` 明示实际副作用并进入执行合同指纹。实体、关系、事实、故事线四类 stage 提案关闭审批后自动采用；审批预览不再要求尚未发生的正典 after hash。 | catalog 合同验证；真实工具网关回归确认 proposal 保持 pending、正典未写、Story Commit 未创建 |
| 无绕过组合 | 章节/资料/蓝图/记忆/工作区能力声明 mutation domains 和禁止替代组；路由与发现使用同一约束。缺失章节写入工具时不回退文件写、命令执行或补丁。原 handler 仍按项目 Store、章节 ID、工作区根目录及操作 journal 核验目标。 | 缺失结构化章节工具与发现替代组测试；当前 scope 与网关回归 |
| 目录可用性 | 路由状态把 `not_registered`、`authorization_hidden`、`not_visible` 分开。ask 模式隐藏 `run_bash` 会在调用模型前以授权不可见状态失败，不伪装成未注册。 | runner 失败前置测试；当前快照为 80 registered / 14 legacy / 65 ask-visible / 66 full-visible |
| 上下文读取 | current 与 preview 由不同能力组拥有；普通任务互斥，发现服从 reader slot，只有 `context_compare` profile 同时需要两者。 | 当前/preview 互斥、比较任务双读以及 discovery 依赖测试 |
| 来源冻结 | 最终测量来自当前 `<REPO>` 同一工作树，记录 HEAD、8 个实现源文件与测量脚本的 SHA-256、目录/profile 摘要和声明/执行合同指纹。 | [最终快照](tool-routing-final-snapshot-2026-10-08.json)；本树当前 schema 为 ask 46,346 bytes / 11,587 tokens、full 47,256 bytes / 11,814 tokens |

## 验证与限制

失败测试先行，初次定向结果为 **12 failed / 32 passed**，覆盖变更前缺口。随后工具路由、发现、目录、清单、runner、注册表及资料提案定向集合 **99 passed**；第一轮完整集暴露一条旧用例仍断言“审批即正典提交”，按新合同更新测试及预览后，最终 `tests/agent_runtime` 和相邻合同集 **406 passed**。manifest schema 提升为 v2，旧 v1 快照会以明确错误拒绝恢复，不按新副作用合同重解释旧审批。

测量是声明 schema 与本地路由微基准，不调用真实 Provider、handler 或项目数据库；正反例 smoke 不是人工质量评估，也不证明生产级路由质量、实际账单或端到端延迟。最终快照取当前工作树源码 hash；Git HEAD 仍为 `2d7d9c7ea773078b0b30fb42ae572886f1181e48`，源码改动尚未提交。早期 `79/64/48` 是先前采样值；当前快照 `80 registered / 14 legacy / 65 ask-visible / 66 full-visible` 取代其现状用途，旧审计保留为历史参考。
