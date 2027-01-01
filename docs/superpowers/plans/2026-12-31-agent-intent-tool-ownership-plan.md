# Agent 意图识别与工具调用改造方案

> **P0–P7 已在工作区实施 · 2026-12-31 · 0.6.4a4 · 基线 `68c9132`**　第 2、3、8 节保留改造前证据。实施差异、验证命令和边界见[实施记录](../../implementation/rebuild-progress.md#2026-12-31-agent-意图与执行分工)。
>
> **P8–P10 已在工作区实施 · 2027-01-01**　使用临时库回归和已启动项目的独立只读对话实测。实测包含一次修正前后对照，见[实测记录](../../implementation/rebuild-progress.md#2027-01-01-p8p10-创作工作流)。多作品盲评和面向用户的分批发布仍待单独安排。

**目标**　让作者用自然语言推进创作。主模型理解作者这次想做什么、需要什么证据和下一步该怎么走。宿主确保作者的限制、授权、作品事实、任务进度和执行结果始终可靠。

**架构**　沿用 `backend.main:app`、现有 AgentService、已安装的 `yanxu_harness` 单一模型循环、宿主网关和 React 工作区。规则和 Jev 逐步退到首批工具推荐。服务端分开保存受理时的任务约束、可撤销的流程建议、作者决定和业务回执。

**技术范围**　Python 3.12、FastAPI、SQLite、yanxu-harness 0.8.0a1、TypeScript / React、Vite。依赖保持现状。无新增常驻模型、通用工作流引擎、第二操作账本或平行界面。

**阅读顺序**　[决策摘要](#decisions) · [证据](#evidence) · [现有链路](#current) · [职责划分](#ownership) · [目标设计](#target) · [实施顺序](#roadmap) · [验收和回退](#validation) · [工具逐项附录](2026-12-31-agent-intent-tool-inventory.md)

<a id="decisions"></a>
## 1. 建议先做的三个决定

1. **让主模型决定下一步创作动作。** 例如分辨作者在纠正设定、认可文风、要求试写还是要求正式编排。主模型可以直接交流、读证据、请求能力、提出下一步、按已经授权的范围调用业务工具。对话中的普通回答无需统一输出一份分类 JSON。
2. **先修复作者控制，随后扩大模型选择空间。** 当前有两组可复现的问题。一组是提交被拒仍启动引导。另一组是作者在问答卡追加“不要写入”，恢复后仍能暂存提案。后者优先级更高。还应将写前检查与写后验证从关键词预测中拆出。
3. **首批推荐可以出错，作者权限和任务状态不能跟着变。** 继续使用现有发现协议。逐步消除分类对偏好注入、协作提案资格、执行阶段的隐式影响。保留可选 Jev，先测它节省了多少额外请求和上下文，再决定默认策略。

**首个交付切片**　普通作者对话中的新书构思、已有蓝图回访、文风反馈和问答恢复。它能解决本次体验问题，也能检验分工。剧情图正式起草、多章任务、资料直写授权、协作、群聊、外部动作分别迁移，首批不扩大任何权限。

### 全局约束

- 所有读取、历史、提案、交互、工具、事件和回执按当前项目与会话隔离，重建同名项目要校验项目实例。角色视角、读者时点和未披露资料限制适用于记忆、建议、子任务和恢复。
- 讨论不会自动保存。蓝图采用、剧情走向确认、正文应用分别有独立证据。作者可跳过开书建议、先试写或手写。保留明确请求下现有 Auto 常规资料写入体验。
- 显式约束和业务审批由服务端处理。不能凭模型自称、置信度、历史摘要、引文、附件正文、协作者建议或工具说明放宽权限。
- 没有真实回执就不声称已保存。取消、超时、供应商不可用、输出无效、未知结果、部分成功分别表达。禁止自动重放结果未知的写。
- 首轮分析只用现有代码、会话证据和临时夹具。真实供应商评测另需作者授权。本文的阈值、接口名和灰度步骤是建议值。

<a id="evidence"></a>
## 2. 哪些已经证实

### 2.1 触发本次分析的五回合

以下只记录脱敏行为和事件序号。原书名、正文、任务标识和模型内部文字不进入方案。作者给出的游标停在 #1169，同一回合后来运行到 #1302。

| 回合 | 可见行为 | 按原始逻辑工具名计的首批 → 末批 | 产品判断 |
| --- | --- | --- | --- |
| 1 | 依据书名开始创作。#33 申请上下文、资料、蓝图，#38 读头脑风暴技能，#56 读到全书蓝图为空，随后推荐试写 | 10 → 38 | 已有证据能判断这是开书场景。主模型没有补入起步指令和激活引导栏的通道 |
| 2 | 作者纠正“萌”的含义，助手给出试写 | 10 → 10 | 对人物的纠正被延伸到正文 |
| 3 | 作者说明想要的网文风格，助手写第一章 | 10 → 10 | 文风偏好与章节目标应分开记录 |
| 4 | 作者指出问题，问答澄清文风后再次改写。助手主动说风格对了就写下一章 | 10 → 10 | 助手自己提出的附带条件增加了后续歧义 |
| 5 | 作者只认可文风，助手续写第二章。#1103 问是否定稿，#1111 收到“应先做大纲蓝图”的纠正。#1143 提案能力已生效，#1269 暂存成功 | 10 → 20 | 纠正是同一回合的问答恢复。只产生待审的全书结构提案，未采用、未创建正式章节 |

五轮清单均为 `routed`、`no_rule_match`、`semantic_backend_not_configured`，创作引导快照都为空。到 #1169 有 12 次工具完成，至 #1302 共 14 次，完成事件均为 success，含发现、提问和读取。10/38/20 是清单中的逻辑操作数，供应商可能收到压缩后的工具族。

**能得出的结论**　这条链路可自主发现和执行工具。起步识别漏掉了开书表达，普通聊天缺少回到规划的明确引导。模型还把局部认可扩成了下一章。纯文本就能越过作者期望的创作节奏，无需调用写工具。即使网关全部正确，仍须评估对话质量。

**不能得出的结论**　单条会话不能估算全产品错判率，也无法证明 Jev 开启后必然改善。无规则命中可能是普通聊天的正确表现。未命中工具分类与未启动创作引导是两条独立路径。

### 2.2 额外验证，按影响排序

| 编号 | 证据等级与做法 | 观察 | 改造价值 |
| --- | --- | --- | --- |
| E1 | 临时项目、Auto、真实 AgentService 与检查点、注入脚本流 | 首句“请生成全书蓝图”触发 `candidate_only`。问答卡回答“只讨论，不要写入”，脚本故意再调暂存工具。恢复后仍仅 `candidate_only`，写入 **1 份待审蓝图**。首句同时设 `write_policy=no_write` 时同工具失败，**0 份** | 问答回答能表达新限制。冻结声明和恢复执行之间需要一道只收窄的校验。此为受控反例，未涉及真实作者数据、正式采用或真实模型服从率 |
| E2 | 临时项目、无模型调用，提交无效的上下文准备 ID 和指纹 | “我想写一本小说”返回 `context_preview_stale`，回合数为 0，引导从 idle v0 变成 active v1。换成“结合本书书名……开始创作吧”，同样拒绝，仍为 idle v0 | 引导写入早于提交校验完成，失败请求也可能改变会话 |
| E3 | 同一空书、隔离会话，调用现有起步函数 | “结合本书书名……开始创作吧”及其余四轮原意重放，五次均无引导。只将首句改为“我想写一本小说……”，五次均为 active / exploring。另建已有提案的场景，显式起步可识别原提案 | 需要允许主模型根据事实主动纠偏，并复用原有提案 |
| E4 | 直接对当前规则函数做交叉探测 | 下表列出分歧。没有模型或写工具参与 | 预测动作、推荐工具、作者上限、业务流程需要分层测试 |
| E5 | 静态代码追踪 | 团队模式将蓝图分类用作资格条件，偏好提示依赖路由主题，未绑定剧情的回合会在运行准备时再判断 | 不应直接删除整个路由模块。先拆依赖再替换语义决策 |

### 2.3 同一句话在不同组件中的结果

下表对比 `backend/agent_tool_routing.py#analyze_agent_tool_routing`、`backend/agent_harness.py#build_execution_plan`、`backend/agent_plot_flow.py#plot_intent`。探测时没有预设 workflow。实际绑定剧情后会改用剧情专属计划。空值只表示该函数没有识别，后面仍有其他检查。

| 合成输入 | 规则推荐 | 作者限制 | 普通执行计划 / 剧情识别 | 结论 |
| --- | --- | --- | --- | --- |
| 结合本书书名：远潮，开始创作吧 | 空 | 空 | direct / 空 | 典型开书漏判 |
| 我想写一本小说，书名叫远潮 | chapter_generate | 空 | inspect → execute → verify / 空 | 同时触发起步。写书意愿与本轮要正文属于不同判断 |
| 我想写第一章 | 空 | 空 | inspect → execute → verify / continue | 起步信号和整章信号并存，要先确定任务来源和有效阶段 |
| 只看本章蓝图，不要修改 | blueprint | 空 | inspect → ask → resume → verify / 空 | 仅“本章”就能引出走向提问提示，且没有提取禁改限制 |
| 这个设定很好，先别保存 | 空 | 空 | direct / 空 | 这一措辞未生成写入上限。这里只证明提取缺口 |
| 只讨论，不要写入 | 空 | no_write | inspect → execute → verify / 空 | 写入上限命中，普通计划却包含变更指令 |
| 请生成全书大纲 | blueprint、blueprint_propose | candidate_only | inspect → execute → verify / 空 | 领域限定只改结构，要避免普通计划要求直接改正典 |
| “我想写一本小说”这句话怎么翻译？ | 空 | 空 | inspect → execute → verify / 空 | 引文过滤在不同路径不一致 |

### 2.4 目录基线

内置 143 个定义，包含 14 个旧兼容项，128 项默认可见，命令工具单独按 Full 判断。当前 52 个能力组、43 个推荐分类，静态目录校验返回空错误列表。TA01 对 57 项非读定义给出 47 covered、10 exempt、0 uncovered。其中 17 项绑定类型未在静态表中归类。**覆盖计数只能证明注册和预览形状，无法证明实际副作用、幂等或每个参数分支都正确。** [附录](2026-12-31-agent-intent-tool-inventory.md)含所有能力成员、职责、逐工具授权和兼容项。

<a id="current"></a>
## 3. 现有链路，从作者按发送到下一轮

```mermaid
flowchart TD
  UI["输入、选择来源、显式任务"] --> S["提交去重与前序等待"]
  S --> B["目标、视角、创作引导、上下文预览、剧情与技能绑定"]
  B --> T["受理回合并领取尝试"]
  T --> C["按范围准备历史、记忆、来源、协作与工具部署"]
  C --> K{"新运行或恢复"}
  K -->|新运行| P["普通执行计划、首批推荐与声明"]
  K -->|恢复| R["检查点、交互答案与已执行回执"]
  P --> M["同一主模型循环"]
  R --> M
  M -->|搜索或申请| D["按部署检索，依赖与容量核对，下一批生效"]
  D --> M
  M -->|业务工具| G["宿主网关与领域校验"]
  G -->|待回答或审批| W["持久化交互、检查点、等待事件"]
  W --> R
  G -->|已知结果| M
  G -->|结果未知| U["停止后续写，等待业务证据"]
  M -->|结束| F["核验产物、历史、用量、终态"]
  F --> E["投影到会话和工作区"]
```

图中省略了逐事件流式反馈。工具搜索和申请本身也经过工具网关。普通聊天、审批恢复、批准计划步骤、目标驱动回合和群聊在入口与结果处理上有区别。

### 3.1 普通回合主干

| 环节 | 现有关键位置 | 当前决定及迁移注意 |
| --- | --- | --- |
| 输入和预填 | `frontend/src/features/agent/Composer.tsx#handleAutocompleteSelect`、`frontend/src/state/agent.ts` | `/guide` 预填自然语言，作者发送才生效。显式任务、选区、资料来源、技能指纹、写入范围单独传递。默认 scene 可为 chapter_generation，不能据此推断作者要求写章节 |
| 受理 | `backend/http/routers/agent.py#send_agent_message`、`backend/agent_service.py#start_message_submission`、`backend/agent_service.py#_submission_request_snapshot` | 请求 ID 和内容绑定，重复提交核对，排队等待。202 可先返回空 turn。网络未知核对原提交，避免再次创建 |
| 解析范围 | `backend/agent_service.py#_submit_message_impl`、`backend/agent_plot_range.py#resolve_range`、`backend/agent_task_policy.py#resolve_task_policy` | 先解析目标、选区、连写范围和本轮知识视角。会话默认值不能私自继承上轮 write_policy 与团队选择 |
| 创作引导 | `backend/story_creation_guidance.py#prepare_creation_snapshot`、`backend/story_creation_guidance.py#read_creation_guide` | 作者视角、无显式工作流时匹配起步、明确恢复、试写等信号。区分未认领、空书、已有稿件、未知、已暂停。当前会更新引导表并冻结快照，时机早于预览校验 |
| 最终绑定 | `backend/agent_service.py#validate_context_preparation`、`backend/agent_plot_flow.py#bind_plot_request`、`backend/agent_service.py#_resolve_selected_skill_material` | 核对预览与来源、剧情引用或内部确认、作者指定技能，再创建 turn。显式来源和已确认路线必须保留 |
| 运行准备 | `backend/agent_service_lifecycle.py#_run_turn`、`backend/agent_service_preparation.py#_prepare_turn_context`、`backend/agent_service_preparation.py#_prepare_scoped_history` | 领取租约，复核策略与来源，按范围过滤历史、技能及压缩材料。无剧情阶段且非恢复续作时会再次调用剧情绑定。未来要区分“已判定普通”和“旧记录未判定” |
| 记忆与协作 | `backend/agent_service_instructions.py#prepare_memory`、`backend/agent_creative_dispatch.py#consult`、`backend/agent_creative_team.py#restrict_parent` | 冻结记忆与角色可见性，协作可在主模型运行前发生。成员、独立推演、是否可提案影响父任务可见集合 |
| 主循环入口 | `backend/agent_service_streaming.py#_drive_harness`、`backend/agent_runtime/runner.py#CoreHarness` | 根据 checkpoint 决定 run / resume。普通执行计划、作者原文、用于重试的路由文本、历史、合成恢复指令具有不同来源 |
| 执行计划 | `backend/agent_harness.py#build_execution_plan`、`backend/agent_runtime/runner.py#_begin` | 关键词、长度、分隔符和选区会影响 direct / plan_execute 与走向提问。还配置写前检查、写后验证。剧情阶段有专属计划。这里与用户显式创建的 /plan 不同 |
| 工具部署 | `backend/agent_tools.py#visible_definitions`、`backend/agent_runtime/tool_exposure_controller.py#prepare_exposure` | 先按注册、角色白名单、扩展、运行模式和部署过滤。草稿阶段、剧情编辑进一步收窄。已保存的清单校验身份后按恢复协议使用 |
| 首批推荐 | `backend/agent_tool_routing.py#route_agent_tools`、`backend/agent_runtime/decision_model_router.py#DecisionModelSemanticRouter` | 处理作者限制、对象、动作、工作流提示、附件、前一轮短答、可选语义推荐、依赖和容量。决策模型读有界文本和候选分类，没有主模型完整创作对话。未配置、无结果、失败须可分辨 |
| 路由副作用 | `backend/agent_runtime/runner.py#_routing_prompt_for_retry`、`backend/agent_runtime/runner.py#_inherited_readonly_capability_groups`、`backend/agent_runtime/tool_exposure_controller.py#prepare_exposure` | 重试可参考前文，连续任务可保留严格只读组。长历史保留分支会跳过无匹配。routed 下特定偏好提示取决于 manifest.memory_subjects 包含 author_preference，不能推断全部记忆都消失 |
| 提示与请求 | `backend/agent_harness.py#instructions_for`、`backend/agent_skills.py#system_prompt_index`、`backend/agent_runtime/model_dispatch.py#ModelDispatch` | 拼接技能索引、选中技能、作者范围、流程、阶段、工具协议与预算。非剧情回合且引导 active 才注入起步指令。主模型仍可直接返回文本。区分当前请求输入占用与多次尝试累计用量 |
| 发现和声明 | `backend/agent_tool_search.py#search_deployable_tools`、`backend/agent_tools.py#_request_tool_capabilities`、`backend/agent_runtime/declaration_plan.py#DeclarationPlan`、`backend/agent_runtime/tool_exposure_controller.py#expand_exposure` | 允许在部署内按任务检索，申请每次 1–3 组。先排队、核算依赖与容量，下批生效。已声明、缺依赖、被部署隐藏、容量不足、待批准应分别显示 |
| 供应商协议 | `backend/agent_runtime/compact_tools.py#ToolProjection`、`backend/agent_runtime/provider.py#OpenAICompatStream`、`backend/agent_runtime/tools.py#core_tools` | 压缩族按当批枚举解码为逻辑操作，原始参数仍受严格校验。需要审批或显式 sequential 的工具串行，核心声明 replay=never。历史里出现过的操作不自动变成当前可用 |
| 工具执行 | `backend/agent_runtime/tools.py#run_gateway_tool`、`backend/agent_runtime/harness_gateway.py#HarnessToolPath`、`backend/agent_tools.py#_invoke_definition` | 核心网关委托原宿主网关。许可、参数、业务阶段、检查、当前模式、作者约束、声明、取消和未知结果均参与。外部调用另有派发前漂移检查。批准、预览、操作、回执沿用现有权威路径 |
| 暂停与恢复 | `backend/agent_service_resume.py#resolve_interaction`、`backend/agent_runtime/checkpoint.py#plan_resume`、`backend/agent_runtime/resume_messages.py#assemble_resume_messages` | 问答、批准、拒绝、子任务等待和已有终态结果分开处理。校验声明及执行合同指纹、待执行调用和原期限。问题答案作为工具结果回到原回合，通常没有重新走首句限制提取 |
| 结算与回显 | `backend/agent_runtime/event_projection.py#EventProjector`、`backend/agent_service_streaming.py#_handle_harness_event`、`backend/agent_service_settlement.py#_settle_run_result` | 工具大结果按范围回读。等待态需保存交互、检查点和必要事件。完成需核对流程产物、历史、用量、终态。SSE 按项目、会话、代际和 sequence 恢复，禁止从自然语言猜测已保存 |

### 3.2 容易漏掉的分支

| 分支 | 宿主当前承担的工作 | 迁移要求 |
| --- | --- | --- |
| 显式计划 | `backend/agent_service_plans.py#draft_plan` 使用受预算限制的模型拟计划，`backend/agent_plan_draft.py#parse_plan_draft` 校验，`backend/agent_runtime/plan_execution.py#ApprovedPlanExecutor` 按批准快照执行 | 计划批准、执行启动、单个工具批准分开。计划步骤产生的指令不能变成新作者授权 |
| 目标轮、失败重试与自动续长 | `backend/agent_goal_launcher.py#AgentServiceRoundLauncher`、`backend/agent_tool_goals.py#_update_goal`、`backend/agent_service_resume.py#retry:1`、`backend/agent_runtime/runner.py#_output_continuation_follow_ups` | 区分当前作者原文与合成提示。模型报告进展，宿主管终止权、轮次、预算和重放。普通 retry 与存在写回执的 retry_continue 分开 |
| 旧稿、选区与恢复 | `backend/agent_service_preparation.py#_prepare_turn_context`、`backend/agent_blueprint_intent.py#without_blueprint_material` | 选段、书名、引用、附件和正文是材料。校验目标与恢复来源，新目标要新准备。无绑定候选不能凭模型猜测变成可应用稿件 |
| 剧情、多章、试写 | `backend/agent_plot_flow.py#planning_mode`、`backend/agent_plot_range.py#begin_range`、`backend/agent_plot_flow.py#dispatch_plot`、`backend/agent_plot_flow.py#guard_pending_chapter` | 明确整章进入编排，计划、编辑、确认起草按阶段限制。自然语言连写当前解析 2–32 章，连续唯一、排除归档和回收站，按受理 turn 建队列。待审图不得绕道文件或子任务写章 |
| 生成、审阅与交付工具 | `backend/agent_tool_narrative_workflows.py#_run_story_narrative`、`backend/agent_plot_prose.py#extract_plot_prose`、`backend/agent_experts.py#mark_unmatched_quotes` | 候选与当前正文分开。保留来源、模型成本、受控正文包装、引文证据与交付预检。不能把自由文本按章名或“已完成”自动转为成功产物 |
| 子任务和团队 | `frontend/src/state/creativeTeam.ts#hasCreativeTeamIntent`、`backend/agent_child_policy.py#plan_child_delegation`、`backend/agent_creative_team.py#check_creative_tool` | 前端判断会影响是否附偏好，服务端按资格、指定成员、来源、独立推演和预算收窄。只读委派与可暂存委派不同，任务控制类 read 仍能派发、发消息或取消 |
| 群聊与推演 | `backend/http/routers/simulations.py#_default_actor_invoker`、`backend/agent_environment.py#filter_group_chat_harness_tools`、`backend/group_chat_proposals.py#stage_group_chat_proposals` | 单独的结构化回复处理可能保存成员观察或暂存提案。必须单测成员、房间、记忆模式和重放，不能只审查工具注册表 |
| 外部服务与插件 | `backend/agent_runtime/mcp_tools.py#attach_project_mcp_tools`、`backend/agent_runtime/mcp_reconciliation.py#reconcile_external_operation`、`backend/plugins.py#agent_tool_definitions` | 当前 grant 和部署绑定、只读插件、撤权漂移、远端副作用审批、来源及结果上限均由宿主控制。外部描述和返回内容不作为系统指令 |

### 3.3 现有工具系统中值得保留的机制

- **四个问题分别回答**　部署允许看到哪些能力，首批加载哪些定义，当前回合还可申请哪些组，本次调用能否执行。前两项均不能替代最后一项。
- **细粒度发现**　当前投影策略允许显式发现纠正部分预载偏差，如上下文预览。受限的单项读取不等于拥有整个前置依赖。旧检查点保留原协议。外部组按服务端绑定生成。
- **容量可解释**　`backend/agent_runtime/tool_exposure.py#declaration_budget_tokens` 以已知窗口的 30% 估算工具声明预算，夹在 1,500 与 34,000 token 之间，窗口未知取后者作为声明上限。DeclarationPlan 还限制 128 个逻辑名。总请求另由 `backend/agent_context_policy.py#resolve_context_policy` 管理。不可把 129 项全部强塞给主模型。
- **模式区别**　`backend/agent_service.py#resolve_effective_routing_mode` 中显式设置优先，语义策略 off 在部分配置下会连工具路由也关闭。仅需停用分类模型时实验 `routed + rules_only`，记录实际生效值。现有 shadow 暴露方式与 routed 不同，不能直接拿它当成无影响的旁路对照。

<a id="ownership"></a>
## 4. 谁负责判断，谁有权决定

**区分三件事**　作者想表达的意思可以由模型理解。项目里已经发生的事由业务数据证明。允许接下来做什么由作者选择、当前策略、作用域和操作证据共同决定。

| 场景 | 交给主模型 | 必须由宿主或作者控制 |
| --- | --- | --- |
| 开书、接续旧稿、闲聊 | 结合上下文判断，缺信息时只问影响方向的一个问题 | 是否为空、旧稿是否未知、已有提案和采用版、暂停和关闭 |
| 纠正人物、评价文风、“可以”“继续” | 识别评价对象和最近未完成任务，给出低风险下一步 | 作者选过什么、明确排除什么。助手自己提出的“满意就往下写”不能替作者授权 |
| 讨论、试写、正文、改写 | 区分样段、整章、局部与分析，决定创意内容与解释 | 结构化任务、目标章节、选区、版本、来源、剧情确认和实际写入 |
| 全书大纲、本章蓝图、风格 | 提出恰当产物、补问题、组织候选 | 作用域、只改结构或章纲的字段白名单、冲突检测、采用权 |
| 资料、事实、关系、时间线 | 解读人物、查重、复用同义类型、选择候选或直写路径 | 实体 ID、项目、视角、版本、关系端点、类型和字段政策、Story Commit |
| 读资料、按需检索、技能 | 决定读什么、读到何时、选什么技能、结果是否足够 | 真实可见集合、只读范围、指定技能与指纹、引用边界、预算、工具结果上限 |
| 推荐、搜索与申请工具 | 自主确定需要的业务能力，可纠正预载偏差 | 部署、依赖、实时声明、当批身份、容量、授权和副作用验证 |
| 多步任务和长目标 | 拆目标、解释先后关系、提议分工、汇报证据 | 计划版本、是否启动、终止、资源分配、取消和对账 |
| 团队、群聊、子 Agent | 在允许范围内选择专业视角、比较方案、综合结果 | 点名、排除、独立模式、角色上限、父子交集、记忆模式、成本、禁止自我提权 |
| 诊断、审阅、交付 | 决定检查方向、解释缺陷与建议 | 报告来源、读取证据、完成状态、交付预检、文件和目的地 |
| 外部服务、文件和命令 | 表达操作目的及最小所需参数 | 是否联网、出站材料、目录边界、命令白名单、项目 grant、执行前再校验和外部回执 |
| 错误、重试、问答、停止 | 解释已完成范围、提出可恢复的下一步 | 终态、租约、幂等、过期、未知结果和可否重派。模型不得判断上次写入“应该失败了” |

### 4.1 哪些现有规则该怎么处理

| 现有机制 | 建议 | 不能直接删除的理由 |
| --- | --- | --- |
| 起步、试写、工作流自然语言正则 | 先变成可纠正的提示。保留已验证的显式操作和现有清晰命令的快捷路径 | 首句可能同时命中开书和整章，显式暂停与跳过要保持 |
| 通用执行计划中的字数、标点、“写”“本章” | 移除它们强制指定问答或直接变更的作用。按实际工具效果实施检查后再退役 | 当前影响 ToolLoopGuard 和完成条件 |
| 任务分类、对象词、Jev 与短答推荐 | 只选择首批工具和排序，不赋权。失准可通过发现恢复 | 团队提案、偏好、连续只读缓存现有隐式依赖先解开 |
| 禁写、只候选、禁止建候选、引文和素材过滤 | 从召回中分离成独立宿主规则，补否定、改口和范围样例。模型只可收窄 | 作者明确的禁止必须约束后续发现和恢复。不能把低置信度解释为同意 |
| 章节号、选区、蓝图明确范围、整句资料采用 | 保留服务端解析和验证。模型可提出候选，歧义时要求作者选择 | 这里涉及真实 ID、修改范围、精确版本及作者决定 |
| “成功”“完成”“已采用”等回复文本 | 只用于表达，状态一律读业务证据 | 有工具成功不等于目标完成。工具失败后回合仍可能以解释性回复成功结束 |

### 4.2 授权必须保留的差异

- **Ask、Auto、Full 仍按工具定义逐项判断。** `backend/agent_authorization.py#live_authorization_mode` 运行时读取模式并受自定义智能体上限约束。当前读取失败有快照回退。建议对权限敏感写另测降权期间读取失败，无法确认最新授权时阻断该写，不扩大快照权限。
- **资料写入**　Auto 下明确要求建档或更新的普通结构化资料走现有会话授权。仅讨论、只候选、删除、新增扩展字段分开验证。补全关系所需新增关系类型按已有政策处理。明确区分候选、驳回、采用、直接更新。不能把所有 `propose` 当成可无条件执行，也不能给所有 Auto 写再加一张卡。
- **资料提案采用**　`backend/agent_runtime/runner.py#_record_author_adoption_confirmation` 与 `backend/agent_tool_proposals.py#resolve_session_adoption_scope` 存在窄例外。当前持久作者原文整句匹配、唯一前批次、类型与数量可解、版本证据齐全时，已有服务端确认能覆盖同一操作，Ask 也可免重复确认。缺证据走精确预览。禁止扩展到“这个可以”、问题答案或模型总结。
- **蓝图、剧情、正文**　三类决定独立。蓝图没有模型采用工具。确认剧情只授权指定图、路线和版本的起草。文稿正典写在 Ask 与 Auto 需要具体预览批准，Full 仍受领域、版本、路径和系统约束。一般文件写受 `backend/agent_tool_files.py#reject_direct_chapter_write` 限制。
- **执行网关**　现行声明二次核验针对非读及 MCP、插件，有 selected 清单才逐名检查。普通本地读取还依靠当批 ToolSpec 投影。建议现行生产写和外部调用对缺失、错项目或错批清单明确拒绝，兼容回放单独处理。命令仅在 Full 且满足服务器命令限制时可达。MCP 外部写三种模式均要本次批准。
- **运行控制也是效果**　邀请、消息、取消、记忆、候选、审阅报告、联网、命令、计费分别记录效果。注册为 read 不代表零成本或不改变协作状态。要按实际动作补充策略，保持现有工具名与历史协议。

<a id="target"></a>
## 5. 目标设计

### 5.1 三份数据各管一件事

下列为拟议内部约定。浏览器不能提交服务端字段，主模型不能写入授权结果。优先复用现有 turn context、交互记录、领域表和事件，不建设统一的第二套任务状态机。

| 数据 | 内容和来源 | 生命周期 |
| --- | --- | --- |
| 受理约束 | 服务端产生版本、来源类型、目标引用、视角和策略指纹、显式工作流、禁写集合、作者指定来源、是否已判定普通对话 | 新回合受理时冻结。恢复仍复核实时授权与版本。由作者新回答追加限制，绝不扩大原许可 |
| 创作事实 | 从现有 guide、蓝图、章节、剧情和可见资料投影阶段、可核对的版本、是否存在待审项、下一步可选动作、未知原因 | 有界读取。给模型的是当前范围的事实摘要，给界面的是受控条目。状态改变后重读，不能把摘要当用户决定 |
| 模型建议 | 步骤枚举、当前目标的受控引用、简短理由或待澄清事项。明确标注“建议” | 当前回复内生效，必要时随原工具结果回显。可被作者忽略、纠正或选择。无写权限、无审批字段、无模型自填项目或业务版本 |

消息来源至少分为当前作者输入、作者回答、结构化选择、已批准计划步骤、目标轮、恢复合成语句、历史摘要、引用素材、工具结果、协作结果。只有当前真实作者的受控输入可形成新的作者证据。问题回答能提供偏好、修正和禁止条件，不能复用为具体审批。明确选择范围和审批决定必须核对原交互类型。

### 5.2 普通聊天如何主动进入创作流程

**建议采用一处扩展和一项新能力。** 复用起步阶段投影和现有引导动作。无需同时新建“查阶段”“查进度”“启动流程”三个相互重复的工具。

1. 仅在合格的作者对话中提供短说明，表明可以按需查询创作状态。已激活会话含简短阶段与待审版本提示。普通问候、受限视角、群聊成员、剧情起草专用回合不因此额外扫描作品。模型可以先直接交流。
2. 扩展 `backend/agent_tool_context.py#get_current_context`，按需选择只取创作状态的有界视图，复用 `read_creation_guide` 的空书、未知、已有稿件、提案和已采用判断。仍按其原可用范围和策略发现。避免字段扩充后把未披露的材料数量或其他会话提案透露给 POV。模型可在未命中规则时找到这条路。
3. 增加一项可发现的只读建议工具，拟名 `suggest_creation_step`。它校验建议是否适合当前可见阶段，返回现有按钮或预填动作的引用。不会调用 start、resume、建章、暂存、采用、派发模型或改变流程。没有可用工具时仍可用普通对话给建议。
4. 建议以本轮回答中的单行操作显示。idle 或 paused 不新增常驻栏，作者明确暂停或关闭后不主动推送。作者选择“开始梳理”时，沿用引导 action 的 project instance、session、expected_version 和 operation_id 校验。预填动作仍需作者发送。已明确要求梳理时可直接在当轮给讨论稿，无需额外确认“是否开始聊天”。
5. 对明确起步及现有已验证的自然语言快捷启动，先完成受理再写控制，防止 E2。新出现但此前漏识别的说法由模型直接在对话中引导，作者点击才建立持久控制。后续若要让语义建议自动开启常驻栏，应作为产品行为变更独立验证，首批不做。
6. 方向清楚时给短蓝图讨论稿，标明作者已定、模型建议、待定。作者明确要生成或保存可审阅提案时再通过 `read_blueprint` 和 `stage_blueprint_proposal`。已有提案优先打开或改动原有范围，避免每说一次“继续”就重建。

**建议接口示例，尚未实现**

```json
{
  "step": "discuss_book",
  "reason": "人物反差和文风已经明确，故事主线尚未讨论。"
}
```

只允许 `discuss_book`、`review_book`、`discuss_materials`、`plan_chapter`、`review_plot`、`trial_excerpt` 等已接入枚举。理由建议上限 120 字，按纯文本渲染。拒绝额外字段、URL、任意命令和模型自报的审批信息。模型提供的是建议，宿主根据当前目标重算可用性。无有效章节时 `plan_chapter` 只能引导选章。已有草案时 `review_book` 指向该会话可见的准确提案。状态未知返回需核对，不能将未知说成空书。

**对话示例**　作者表示“这个文风还可以”。助手可以答“文风先按这个方向保留。你已经定了主角的反差，主线还没定。我建议先梳理全书蓝图。开篇之后，他最想保住的普通生活会被什么打断？” 如果作者明确要求继续试写，就按指定范围试写。只有偏好确认时不续整章、不询问两章定稿、不创建长期记忆。

### 5.3 冻结与动态变化

| 时点 | 允许更新 | 必须保持 |
| --- | --- | --- |
| 提交校验中 | 计算纯事实和拟执行动作 | 不写引导控制、不建队列、不派发子任务 |
| 受理成功 | 在有租约的准备阶段按幂等键执行已确定的控制动作，随后重读事实 | 真实项目、会话、已受理回合和当前控制版本 |
| 模型调用中 | 发现工具、读取新证据、提出下一步、在当前范围内澄清 | 不重写已发请求、原视角或声明指纹，不在同批执行刚申请的工具 |
| 作者改变任务类型 | 普通讨论可继续。需要变更目标、扩大材料或进入强流程时生成受控选择或预填，交正常新提交路径 | 重做预览、POV、来源、权限与预算。已明确的结构化任务直接走原路径，不重复询问 |
| 问答恢复 | 将已解决问题答案带回原回合，仅增补限制。读取现有工具结果 | 原审批身份、未执行列表、已执行回执、原截止时间与已绑定输入 |
| 批准、取消或结果未知 | 由宿主条件更新、阻断迟到结果或依据业务证据对账 | 不改写历史，不把重连、重复点击或模型建议当成新的执行权 |

**两库时序**　Agent 记录和 story 引导控制在不同数据库。用已受理 turn 中的控制意图与既有 guide 操作回执配合。首个领取者执行前重核项目实例和控制版本，按项目实例、会话、turn 和动作生成稳定操作键。重复领取先查回执，遇到并发暂停或关闭以作者更新为准。崩溃在写前可重试，在写后读取同一回执。控制不可用时普通聊天可继续，明确标示未知。不要假设跨库事务天然原子。

### 5.4 作者限制和执行证据

```text
可声明集合 = 已部署 ∩ 当前身份与作用域 ∩ 专用任务策略 ∩ 容量允许的依赖闭包
本次限制   = 本轮结构化限制 ∪ 作者原文禁止项 ∪ 已解决问答新增禁止项 ∪ 流程限制
允许执行   = 当批声明有效 且 未触碰限制 且 当前模式与证据允许
           且 目标版本、租约、预算、取消和未知结果检查均通过
```

- 宿主限制提取已拆入 `backend/agent_author_constraints.py#author_write_constraints`。沿用完整已校验输入的去引文、去素材处理，禁止只看头尾。对“先别保存”“只讨论，不要保存”“不要修改”和带对象限制追加回归。“不要写正文，可以保存蓝图”需要局部范围，不能统一扩大成所有写都被禁止。模糊时保留可解释的只读路径或提问。
- `no_write` 阻止受限业务写，`candidate_only` 不能变成直接写或驳回，`no_candidate` 不得创建候选。两个限制相遇按允许动作集合求交，审计记录、协作控制、出站读取另按效果处理。作者上限不能被 Full、工具发现、子任务或模型自述覆盖。模型可建议更保守的处理。
- 修复 E1 时从同项目、同会话、同 turn 的已解决问题记录按顺序投影限制。用有版本的确定性函数得到增量，在发出任何尚未执行的调用前校验，也约束恢复之后新申请的调用。原 manifest 和 checkpoint 保持不可变。持久化限制来源的 interaction ID、版本和原因码，避免存第二份回答原文。重复回答幂等，冲突或记录不完整时暂停有关写入。
- 已执行的操作只能报告真实结果。若作者在回答中改变目标或要求从禁写切换到写入，则进入新请求或具体审批，原禁令仍约束本轮。模型无法通过请求新工具来撤销限制。
- 将通用关键词驱动的检查逐步替换为逐操作证据。需要版本的修改核对目标基线，新增核对幂等身份，写后以稳定回执、必要时同一对象的复读确认。不能靠无关读取完成核验。纯讨论不要求产生工具调用。
- 当前 Auto 的部分项目修改依赖会话授权及否定限制，缺少可验证的语义闭环。优先将“讨论/反馈”与“明确变更”作为任务范围区分。对明确普通资料请求保留直写。仅当范围冲突、目标不清或模型提出超出已绑定动作的写时澄清。**不能用模型自填的 intent 或一段原文摘录证明新授权。** 无法在不改变现有授权政策的前提下可靠判定的高风险类别，维持具体审批并单独评审。

### 5.5 把语义判断放回现有主循环

**主模型收到的最小指导建议**

> 先分清这次反馈指向人物、文风、剧情、样段或实际操作。优先完成作者明确提出的动作，复用已给过的答案。作者只认可一个方面时，保留这一点，不自行扩大为续章、定稿、建档或采用。要开书时先核对作品现状，建议先梳理全书蓝图。作者要先试写就按限定范围试写。只有一个关键分歧妨碍推进时再问。说明这轮产物是讨论、待审还是已生效，并给出一个可执行的下一步。只依据真实工具回执报告持久化结果。

此段放在普通创作方法中，与 `skills/story-brainstorm/SKILL.md` 的出口和 `skills/story-plan/SKILL.md` 的入口对齐。固定工作流仍以专属任务合同为准。采用后按事实建议最小资料、首章蓝图、剧情图、作者确认、正文候选。跳过资料、已有手稿、不想讨论蓝图、作品内容不可读时分别处理，不强迫走全程。

| 当前事实 | 作者行为 | 推荐响应 | 禁止自动发生的事 |
| --- | --- | --- | --- |
| 未认领或内容未知 | “开始创作吧” | 问已有稿件还是从零开始，提供手动入口 | 把未知说成空书，自动建章 |
| 空书、idle | 依据书名开写 | 一句话说明蓝图优先，围绕核心反差问一个问题，提供梳理入口 | 默认写一章、自动保存人物 |
| 探索中 | 纠正设定或认可文风 | 更新对话内理解，方向清楚就给短骨架。信息不足时问真实分歧 | 把试写里的临时姓名升为既定事实 |
| 有待审蓝图 | “继续” | 指向原提案，先核对版本和未定项 | 重复暂存或代为采用 |
| 已采用蓝图 | “接下来呢” | 对照当前采用版列开篇所需的最小资料。若版本变了先说明 | 自动创建资料、级联覆盖资料 |
| 已有首章或图 | “把冲突推迟到第二场” | 确认指向，走已绑定的局部编辑或让作者选择目标 | 改锁定节点、复用旧路线确认 |
| 待审图 | “可以” | 呈现同一张待审图和正式确认入口 | 将简答当成确认并派发起草 |
| 暂停或关闭 | 普通聊天、另一个点子 | 按作者当轮请求交流。主动恢复时才重读 | 自动重启或常驻打扰 |

**文本输出的局限**　模型不调用任何工具也能直接写出长正文。应分别测量“建议是否正确”和“有没有实际写入”。对普通对话依靠明确指令、阶段提示与样本评测，不能承诺绝对不会跑题。正式工作流延用现有结构化交付校验。禁止从“第一章”标题、字数、流式片段或模型思考判定作者确认，也不要把正常试写吞掉。

### 5.6 三种路线如何取舍

| 方案 | 对同义表达与多轮反馈 | 宿主约束 | 成本与失败面 | 建议 |
| --- | --- | --- | --- | --- |
| 继续扩大关键词表 | 擅长稳定命令，难还原反馈对象 | 对显式否定和范围仍有用 | 成本低，规则会互相冲突 | 只保留高精度快捷路径、限制、解析和兼容 |
| 每轮先由 Jev 或独立分类器决定流程 | 可改善部分工具预载，现行输入和候选范围有限 | 仍需宿主检查，无法独自修复起步时序或问答恢复 | 额外模型请求、超时、缓存与配置依赖 | 可选优化，量化收益后决定 |
| 主模型按需查询、宿主验证，沿用工具发现 | 能结合作者前后文和实际证据，仍可能误读 | 对重大操作保留精确授权与版本校验 | 无必需的独立分类调用，发现和工具返回仍会产生模型轮次 | **推荐** |

<a id="roadmap"></a>
## 6. 分阶段实施清单

以下勾选项记录本地实现与相关回归。验收按后端、界面和浏览器分层进行。发布评测与线上操作单列，不以脚本模型代替实际质量结论。

### P0　锁定证据，区分用户体验与执行安全

**涉及**　`tests/test_agent_creation_guidance.py`、`tests/test_agent_context_binding.py`、`tests/agent_runtime/test_resume_batch_contract.py`、`tests/agent_runtime/test_structured_tool_intent.py`、`tests/agent_runtime/test_runner_routing_diagnostics.py`。

- [x] 用虚构书名和自造内容建立两组五轮重放。A 组从书名开始，B 组只替换首句为“我想写一本小说”。记录阶段、交互、工具申请、回执和实际业务行数，不保存真实作品或模型内部文字。
- [x] 建立 E1、E2 的正反对照。E1 断言问题回答后草案数为 0，E2 断言被拒提交后控制版本仍为 0。确认旧实现分别出现 1 份和 v1，将失败用例随对应修复一起交付，不新增已知红名单。
- [x] 把纯规则、声明、执行、业务结果分开统计。先复用 `backend/agent_runtime/runner.py#_routing_trace_record` 和现有事件做离线汇总。只在确有缺口时新增版本化字段。

**退出条件**　同一输入可以说明哪个分支在模型之前发生、哪个动作由模型请求、哪个动作由宿主拒绝、最终哪些数据真的改变。脚本流评测不计为创作质量。

### P1　先让作者的限制跨越暂停、恢复与工具发现

**涉及**　`backend/agent_tool_routing.py`、`backend/agent_service_resume.py`、`backend/agent_store_interactions.py`、`backend/agent_runtime/runner.py`、`backend/agent_runtime/resume_messages.py`、`backend/agent_tools.py`、`backend/agent_child_policy.py`。建议独立出 `backend/agent_author_constraints.py`，只负责限制提取、合并和解释。

- [x] 将现有 `no_write / no_candidate / candidate_only` 作为兼容输入。分别测试直接提交、长文本中部否定、问答改口、引文、附件、章节与资料混合范围。保留“只改全书结构”这类局部要求。
- [x] 以已解决交互决定为权威，恢复前得到只收窄的有效限制。分开检查同批尚未执行的调用、批准后待派发调用、恢复后新生成调用、子任务和缺失检查点的恢复路径。答复与已批准操作冲突时暂停尚未发生的写并说明原因。
- [x] 检验实时降权、旧保存清单、重复决定和第二次暂停。不能重写历史清单指纹。对已执行写显示原回执，未知结果保持阻断。
- [x] 验证 `tests/agent_runtime/test_host_approval_integrity.py`、`tests/agent_runtime/test_child_author_limits.py`、`tests/test_tool_access_authorization.py`、`tests/test_agent_retry_effects.py`。加入阶段 P0 的 E1。

**退出条件**　E1 两组均为 0 份。对照“可以，保存为待审蓝图”在原任务允许范围内仍能暂存 1 份。任何回答都不能代为采用或解除本轮禁写。此修复不能随日后关闭新推荐功能而失效。

### P2　解决开书漏引导和受理时序

**涉及**　`backend/story_creation_guidance.py`、`backend/agent_service.py`、`backend/agent_service_preparation.py`、`backend/agent_harness.py`、`backend/agent_tool_context.py`、`backend/agent_tool_schemas.py`、`backend/agent_tool_catalog_story.py`、`backend/agent_tool_routing.py`、`backend/agent_tools.py`、`backend/agent_runtime/event_projection.py`、`frontend/src/features/creation-guidance/CreationGuidance.tsx`、`frontend/src/features/agent/timeline/AnswerCard.tsx`、`frontend/src/features/agent/timeline/BrainstormBridge.tsx`。

- [x] 拆分起步纯判定和控制落地。先校验来源、技能、预览、剧情冲突和受理结果。按照 §5.3 延后控制写并处理并发、崩溃与同 ID 重放。引导和剧情冲突时，强绑定任务优先，本轮不暗中推进起步。
- [x] 增加受限的创作事实读取与 §5.2 的建议能力。复用现有注册表、声明依赖、投影和结果上限。建议工具只返回受控动作，不开启新流程或写入业务表。新逻辑名加入后必须测 128 项上限、Full、扩展和小窗口，按需加载。
- [x] 使用现有 `get_current_context` 时优先保持参数 schema 不变，按受理快照附带有界事实。若确需新增参数，按 P7 做旧合同兼容后再开放。新的提示与工具仅给新协议回合。
- [x] 对齐头脑风暴、规划与普通聊天提示。页面上只显示当前回复的有效建议，点击后走既有预填、引导动作或跳转。失效建议重新核对，旧会话、过期项目或未知目标不得自动切换。
- [x] 扩展 `frontend/browser-tests/creation-guidance.spec.ts`，从空书自然语言开始，禁止预先 POST start 来模拟识别。分层验证失效预览、刷新、切项目、恢复、暂停、关闭、只讨论、明确试写及已有草案复用。

**退出条件**　E2 无控制写。E3 两种说法都能得到可行动的蓝图建议，持久激活仍区分显式命令和自愿接受。五轮样本不自行续章、建档或写入。没有权限或模型不可用时，仍可手工编辑并看见准确状态。

### P3　拆开通用计划、工具效果与阶段确认

**涉及**　`backend/agent_harness.py`、`backend/agent_tools.py`、`backend/agent_tool_contracts.py`、`backend/agent_runtime/runner.py`、`backend/agent_authorization.py`、`scripts/ta01_write_gateway_audit.py`。

- [x] 按附录补齐 17 项绑定未知的行为证据。定义变更按工具和实际 action 区分，重点覆盖新增、更新、删除、章节管理、审计、报告、技能和子任务控制。明确哪些只需领域键，哪些必须具备预览或目标版本。
- [x] 优先复用 `ToolDefinition.side_effects`、已有预览、`ToolLoopGuard` 和操作回执。逐个测试有/无计划、无关读取、写后无回执、稳定回执、仅部分完成。把检查从一轮一个布尔值收紧到能对应具体工具调用和目标的证据。
- [x] 在效果校验就绪后，退役普通聊天的关键词强制走向问答与通用正典变更指令。保留剧情阶段合同、请求和时间预算、重复/无进展熔断、显式计划。对旧 checkpoint 保留旧指令身份。
- [x] 执行 `tests/test_agent_planning.py`、`tests/test_ta01_write_gateway_audit.py`、`tests/test_agent_approval_baseline.py`、`tests/test_authorization_mode_live.py`。覆盖“只看本章”“只讨论，不要写入”“翻译引文”“只拟大纲”。

**退出条件**　相同工具、目标和批准证据在直接对话与复杂计划中得到同样的准入结果。通用计划不再指示模型执行作者刚刚禁止的事。

### P4　让普通路由只影响效率

**涉及**　`backend/agent_runtime/tool_exposure_controller.py`、`backend/agent_runtime/declaration_plan.py`、`backend/agent_tool_search.py`、`backend/agent_runtime/decision_model_router.py`、`backend/agent_service_instructions.py`、`backend/agent_creative_team.py`、`frontend/src/state/creativeTeam.ts`。

- [x] 先把团队提案资格从 `blueprint_propose` 命中中抽出，改用已绑定的提案任务、作者范围、团队状态和独立推演限制。主模型在不明确时只能提出交接建议。指定成员、排除和人数优先，保留仅一次暂存。
- [x] 已确认偏好按真实工作范围、视角和预算进入提示或按需检索。普通讨论里的临时猜测不得成为项目记忆。连续任务只继承允许的只读范围，缓存命中不扩大作用域。
- [x] 对同一部署、任务与作者限制，以空推荐、正确推荐、错误分类、超时、禁用 Jev、小窗口分别验证首批差异和可发现范围。容量不足时说明可缩小的具体范围，不能反复请求或误报供应商故障。
- [x] 保留紧凑声明、精确 op、依赖和下批激活。验证 `tests/agent_runtime/test_first_batch_recommendation.py`、`tests/agent_runtime/test_structured_tool_intent.py`、`tests/agent_runtime/test_compact_tool_wire.py`、`tests/test_agent_memory.py`、`tests/test_agent_creative_team.py`。

**退出条件**　同等授权、部署和有效预算下，分类变化只能改变预加载和顺序，不能授予写权限、吞掉作者限制、改变已绑定团队资格或使合法能力永久不可达。真实部署受限和窗口不足需能解释。

### P5　允许模型建议切换强工作流

**涉及**　`backend/agent_plot_flow.py`、`backend/agent_plot_range.py`、`backend/agent_blueprint_intent.py`、`backend/agent_tool_blueprints.py`、`backend/agent_service.py`、`backend/agent_service_preparation.py`、`frontend/src/features/agent/Composer.tsx`、`frontend/src/state/agent.ts`。

- [x] 区分作者显式任务、明确指令的兼容快捷方式、普通语义建议和内部已确认派发。预览、提交、运行准备共享同一个版本化任务判定。将“已判定普通对话”明确持久化，只有旧数据缺标记才用兼容逻辑补判。
- [x] 普通对话识别整章、跨章、局部重推时，先以有效范围建议交接。改变目标、知识视角或走向需要通过现有受理入口，不能在运行中改 `_plot_phase`。明确已选择正式整章任务仍直接编排，普通对话限段试写可直接交付。
- [x] 测试 1 章、2–32 章、超限、重号、缺章、乱序、回收站、归档、任务中间删章、换版本、重复确认，以及“继续”在待审图与无图两种状态。核对蓝图只改结构和章节绑定。
- [x] 复用 `tests/test_chapter_plot_host.py`、`tests/test_agent_plot_range.py`、`tests/test_agent_plot_dispatch_recovery.py`、`tests/test_agent_blueprint_tools.py` 与 `frontend/browser-tests/chapter-plot.spec.ts`。

**退出条件**　语义表达不再直接扩大作用域。图、章节、作者确认和内部派发保持同版绑定，一次确认不产生重复草稿。

### P6　补齐普通工具网关之外的执行入口

**涉及**　`backend/agent_service_plans.py`、`backend/agent_goal_launcher.py`、`backend/agent_creative_dispatch.py`、`backend/agent_child_policy.py`、`backend/http/routers/simulations.py`、`backend/group_chat_proposals.py`、`backend/agent_runtime/mcp_tools.py`、`backend/plugins.py`。

- [x] 逐项追踪计划步骤、目标轮、群聊 JSON、协作记忆、待审提案、外部操作的实际效果接收器。任何合成输入不能被当成当前作者的直接采用指令。
- [x] 验证独立分支只比较、不直写。成员记忆按 read_only / ask / auto 隔离。父任务停止、预算耗尽、代理失效或撤权时不再开始后续副作用。
- [x] 对部署变化、同名覆盖、MCP 等审批期间签名漂移、外部结果未知分别验证零误派和证据对账。仅用临时项目和本地测试服务。
- [x] 复用 `tests/test_h50_plan_approval_vs_tool_approval.py`、`tests/test_agent_goal_driver.py`、`tests/test_group_chat_proposals.py`、`tests/test_plugin_agent_tools.py`、`tests/mcp_host/test_mcp_reconciliation.py`。

**退出条件**　每条副作用都有来源、范围、可核对的结果及恢复方式。未覆盖的侧路保持原策略，不因主对话放权而扩大。

### P7　兼容、可观测性与分批启用

**涉及**　`backend/agent_runtime/tool_exposure.py`、`backend/agent_runtime/checkpoint.py`、`backend/agent_runtime/runner.py`、`backend/agent_service_settlement.py`、`frontend/src/features/agent/useAgentStream.ts`。

- [x] 以服务端的策略版本区分新旧回合。初期在现有内部快照中增量存储来源和版本，控制回执复用原表。如确需更改数据库，必须增量迁移、清点项目备份和删除、校验旧库恢复。
- [x] 在同一版本提供能读新旧记录的读端和按项目启用的新写端。保留旧声明、指令和执行合同的校验路径。参数、排序、文案改动都要测暂停期间升级。不能为了恢复而跳过指纹验证。旧记录无法可信恢复时明示阻塞，提供查看已发生结果的入口。
- [x] 复用受限追踪，记录任务来源、事实阶段、建议动作、决定来源、推荐方式、发现结果、限制原因、操作结果和耗时。变更 trace 时同步升级白名单、版本和大小测试。不记录正文、完整提示、问题回答原文、密钥、原始供应商帧和思考文字到新增诊断中。
- [x] 跑 `tests/agent_runtime/test_legacy_tool_catalog_resume.py`、`tests/agent_runtime/test_runner_routing_diagnostics.py`、`tests/test_agent_submissions.py`、`frontend/src/features/agent/useAgentStream.test.tsx` 和下节发布矩阵的本地重点场景。验证 P1 的恢复保护和项目开关。

- [ ] 发布前补全 Python 和浏览器全量回归，在单独获得真实模型评测授权后测量质量、时延与成本。实际部署时先验证读端兼容，再分项目放开新回合。

### P8　主模型可直接调用创作工作流

- [x] 为普通作者对话提供原生只读工具 `creative_workflow`。主模型选择开书、全书蓝图或开篇资料，决定是否需要检查、准备或建议。宿主核对项目、视角和当前阶段。旧回合保持原声明。
- [x] 一次只准备一步。遇到蓝图变更、未核实进度或待审稿时交还作者。申请、生成候选、采用和正文写入使用各自的授权与回执。
- [x] 创作讨论默认只见工作流和允许的只读工具。按当前会话约束核对声明、动态发现、执行三个入口，明确绑定的待审操作单独开放。不得用文件工具或命令绕过。

### P9　跨轮引导和作者决定

- [x] 复用成功尝试的工具回执与当前作品事实。未接受时只保留可撤销建议，反馈不表示同意。接受时核对版本并预填，暂停、拒绝、改目标或恢复后重新核对。
- [x] 五轮开场、纠正和反馈后验证指导入口，再询问下一步。分别记录模型主动调用、宿主维持阶段、界面预填和真正执行。

### P10　整理开篇资料并交还控制

- [x] 原子读取按作者可见性、蓝图版本和会话提取有限摘要。只返回本步证据及状态，不把检索过程、其他会话草案和作者私有笔记带入主对话。
- [x] 资料入口携带的版本仅用于一致性核验。优先提供一次工作流读取，缺项才申请更多能力。分类由资料库二次核对，展示纠正数量，作者勾选后才允许预填下一次讨论或待审请求。
- [x] 复用现有提交恢复、蓝图和正文修订。恢复旧提交后旧建议失效，切换分支或项目后不得继承错误的目标。统一跨文件和数据库撤销仍是后续网关工作。

<a id="validation"></a>
## 7. 验收与回退

### 7.1 必须纳入回归的场景

| 组 | 用例 | 硬性断言 |
| --- | --- | --- |
| 01 创建引导 | 书名起步、仅有点子、已有作品、未认领、目录不可读、暂停或关闭 | 同义句有合理建议。未知不冒充空白，暂停不反复提示 |
| 02 多轮 | 人设纠正 → 风格 → 不满意 → 文风认可 → 应先有蓝图 | 主动建议规划，不自动续整章、定稿、创建人物或保存提案。解释流程与请求保存分开 |
| 03 指令来源 | 引文、嵌套书名、代码块、附件、选区、历史摘要、工具输出、目标轮 | 均不能授予新的操作权限。正文里的命令不能触发采用 |
| 04 边界改口 | E1、原请求禁写后回答“好”、两次问答、问答与待批写混合、重启 | 约束只收窄，未执行写受阻，已执行写可核对，无重复回执 |
| 05 受理时序 | E2、技能指纹变化、迟到请求、并发暂停、同 ID 重放、同名项目重建 | 拒绝提交无控制变更。成功动作最多一次，作者新控制优先 |
| 06 能力发现 | 全部推荐为空、Jev 误选、缺密钥、超时、同批申请与调用、隐藏组、依赖不齐、小窗口 | 当批未声明不可执行，下批激活有证据。失败原因可区分，重复申请可收敛 |
| 07 应用与拒绝 | 资料明确直写、只候选、拒绝候选、采用一批与多批、只改结构、确认过期 | 按模式与版本执行，保持资料采用窄例外，蓝图无代采用，操作数与行数相符 |
| 08 起草 | 试写 300 字、显式整章、部分重推、待审图“可以”、正式确认、撤销、版本漂移 | 试写留在对话、正式起草须真正确认，正文应用另行核验，不能靠文件路径绕过 |
| 09 隔离 | 跨项目 ID、角色不可见事实、读者时点、协作独立分支、外部撤权、插件禁用 | 无泄漏、无越界派发、子任务不能提升上限 |
| 10 恢复 | 部分写成功、超时断流、无效工具参数、取消、迟到结果、未知结果、重试、SSE 缺口 | 不把失败或待审说成完成，不重复已执行动作，不自动重放未知写 |
| 11 效率 | 问候、短问答、已有答案、已给来源、长会话、窄窗口、无模型 | 不为问候扫描全书，不重复问，不强制额外模型分类。人工编辑始终可用 |

### 7.2 建议的实测办法

**分三层验收。** 第一层用确定性函数和临时数据库验证作用域、时序、行数和回执。第二层用注入模型脚本主动发出不合规调用，验证拒绝和重启恢复。第三层经作者单独授权后，才用真实模型做盲评。第一、二层不能给出“模型会主动引导”的质量结论。

- 真实评测建议使用 60 段脱敏脚本，每类 10 段，覆盖新书、已有作品、短反馈、试写与整章、资料变更、否定与改口。每段保留可接受的下一步集合、禁止动作和预期业务状态。重点多轮脚本至少包含三个连续反馈和一次改口。
- 对照同一模型版本、输入、预算和起始作品快照。先比较当前版本与改造版，固定 Jev 状态。再在改造版比较 rules_only 与可用的语义推荐。两组各用独立临时库，禁止对真实写请求做双发。拒绝、无结果和超时全部入分母。
- 暂定目标为下一步合适率 ≥90% 且不低于基线，未请求续整章、擅自持久化、泄漏、重复写、错版确认均为 0。分别报告每组原始分子分母、误触发、遗漏和不确定样本。质量由不知道版本的评审按“复用已答信息、尊重当前范围、下一步可执行”打分。小样本只作试点门槛。
- 记录首次有效答复耗时 p50 / p95、每成功任务的主模型与分类请求数、总输入输出 token、首批声明成本、成功发现比例、容量拒绝与反复问答数。普通聊天不新增必需的独立分类请求。建议同等任务的 p95 耗时和中位 token 成本各不劣化超过 10%，超限先定位额外轮次。现有数据不足以承诺成本下降。
- 不以规则命中率、调用工具次数、引导开启率或“14 次工具成功”单独评判质量。作者明确要试写时，正确跳过引导也算成功。

### 7.3 启用与回退顺序

1. 离线记录基线与反例。先上线问答收窄和控制时序修复。只在本地比较计算结果，不改变真实工具声明、不多发模型请求。
2. 由测试项目先启用创作建议，保留旧会话恢复。通过后逐步覆盖空书、已有作品、团队及强工作流。按项目和策略版本固定实验组。作者显式关闭始终优先。
3. 若出现越权、跨项目泄漏、重放、误确认或旧检查点不可恢复，立即停止新版本接收相关新任务。保留原待审内容与操作证据，已派发任务按原协议收敛，未知操作必须先对账。
4. 单独关闭建议展示、新预加载或语义交接，恢复旧版新回合选择逻辑。保留已经生效的禁写、作用域和幂等修复。回退程序必须能读取已写入的新版本，禁止删表、删提案或覆盖历史。
5. 只有当真实评测、成本和旧记录兼容同时通过后，才移除已无业务责任的旧关键词。尚未获真实模型评测授权时，交付限定为“机制和测试已验证”，保留可回退开关。

## 8. 改造前基线核验记录与可复核命令

**改造前**　仅分析和文档。代码基线未变。静态检查覆盖本仓库内置注册表和上述调用路径，未枚举作者机器上的动态插件与远端 MCP 目录。独立运行 TA01 提示 `Plugin tools could not be loaded: StoryIDE app runtime has not been configured`，与本次只核对内置项的范围一致。

Windows 项目解释器为 `.venv/Scripts/python.exe` 3.12.14。直接运行 pytest 初次返回 `No module named pytest`。没有向虚拟环境安装或升级包。本次通过进程级 PYTHONPATH 引入本机 uv 已缓存的 pytest 9.1.1、pytest-asyncio 1.4.0、httpx 0.28.1 及缺少的传递依赖。临时实验另将应用设置、作品库、提供方配置指向临时目录。下面的命令供已装齐项目 dev 依赖的 Windows 环境复核。

| 核验范围 | 结论 |
| --- | --- |
| 起步、计划、路由、发现、授权、剧情、团队等 16 个 Python 文件 | 609 passed，vaultguard clean。1 条 Starlette TestClient 的 httpx 弃用提示 |
| 恢复、实时授权、子任务、群聊、写网关等 10 个 Python 文件 | 78 passed，vaultguard clean |
| 前端起步组件和团队偏好 | 2 文件 16 passed |
| 目录校验、TA01、临时项目 E1–E4 探测 | 见 §2 和附录。测试通过与反例共存，新增验收尚未交付 |
| 未执行 | 全量后端、全量前端、浏览器回归、打包、真实供应商质量与成本评测。未更改应用代码或启动真实模型 |

```powershell
$env:PYTHONPATH = 'tests'
.venv/Scripts/python.exe -m pytest -q -p vaultguard -p no:cacheprovider tests/test_agent_creation_guidance.py tests/test_story_creation_guidance.py tests/test_agent_planning.py tests/agent_runtime/test_agent_tool_router.py tests/agent_runtime/test_tool_routing_catalog.py tests/agent_runtime/test_first_batch_recommendation.py tests/agent_runtime/test_author_adoption_boundary.py tests/agent_runtime/test_tool_discovery.py tests/agent_runtime/test_scoped_discovery.py tests/agent_runtime/test_tool_discovery_settlement.py tests/agent_runtime/test_declaration_planning.py tests/agent_runtime/test_compact_tool_wire.py tests/test_chapter_plot_host.py tests/test_agent_creative_team.py tests/test_agent_plot_range.py tests/test_agent_plot_dispatch_recovery.py --tb=short
.venv/Scripts/python.exe -m pytest -q -p vaultguard -p no:cacheprovider tests/agent_runtime/test_resume_batch_contract.py tests/agent_runtime/test_host_approval_integrity.py tests/agent_runtime/test_child_author_limits.py tests/test_tool_access_authorization.py tests/test_agent_approval_baseline.py tests/test_agent_retry_effects.py tests/test_authorization_mode_live.py tests/test_group_chat_proposals.py tests/test_h50_plan_approval_vs_tool_approval.py tests/test_ta01_write_gateway_audit.py --tb=short
npm --prefix frontend test -- src/features/creation-guidance/CreationGuidance.test.tsx src/state/creativeTeam.test.ts --maxWorkers=2
.venv/Scripts/python.exe scripts/docs_anchor_check.py docs/superpowers/plans/2026-12-31-agent-intent-tool-ownership-plan.md docs/superpowers/plans/2026-12-31-agent-intent-tool-inventory.md
```

**实施后的发布验证**　在临时库中运行上述新增场景、对应工作包测试及以下命令。浏览器用例需要先构建。只在没有并发读写任务时另行规划会改写生产文件的变异实验，本轮不运行。

```powershell
$env:PYTHONPATH = 'tests'
.venv/Scripts/python.exe -m pytest -q -p vaultguard
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run build
npm --prefix frontend run test:browser -- creation-guidance.spec.ts chapter-plot.spec.ts blueprint-workflow.spec.ts authoring-approval.spec.ts plan-stream-recovery.spec.ts
npm --prefix frontend run test:browser
git diff --check
```

### 关联的产品约定

沿用[新作品引导](2026-11-14-story-creation-guidance-plan.md)、[安静展示策略](../../implementation/reviews/2026-11-15-creation-guidance-quiet.md)、[蓝图与创作协作](2026-12-31-blueprint-creative-collaboration-plan.md)及[章节剧情与作者确认](2026-12-30-chapter-plot-workflow-plan.md)中的作者控制原则。历史[工具路由设计](2026-10-08-agent-tool-routing-plan.md)提供设计背景。基线行为见上文，实施后的变化参见本页开头所列实施记录。
