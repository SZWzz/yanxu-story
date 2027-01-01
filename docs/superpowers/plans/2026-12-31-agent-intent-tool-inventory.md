# Agent 工具和路由盘点附录

2026-12-31 · 0.6.4a4 · 基线 `68c9132` · [返回改造方案](2026-12-31-agent-intent-tool-ownership-plan.md)

本页为改造前快照。第 1 节最后两栏给出改造建议，其余表格记录基线定义。查一项操作时，先看第 1 节的能力组，再看第 2 节的授权分支，最后从第 3 节反查首批推荐。使用页面内搜索可定位精确工具名。

**P0–P7 实施差异**　内置定义增至 144 项。新增的 `suggest_creation_step` 是 `story.context` 中的可选只读操作，供符合条件的新回合按需发现。既有组的必要成员保持不变。非读项仍有 57 项，TA01 统计为 47 项覆盖、10 项按领域合同豁免，未知绑定降至 0。详见[实施记录](../../implementation/rebuild-progress.md#2026-12-31-agent-意图与执行分工)。

| 口径 | 实测 | 如何解读 |
| --- | ---: | --- |
| 内置定义 | 143 | 86 read，24 propose，30 mutate，2 write，1 author_action |
| 默认可见 | 128 | 不含 14 个兼容工具和默认隐藏的 run_bash，尚未按角色、部署、章节阶段和窗口收窄 |
| 能力目录 | 52 组，129 个非兼容操作 | 默认可见项未映射数为 0。一个模型请求往往只含其中一部分 |
| 推荐目录 | 43 项 | 21 read、6 propose、7 generate、9 apply。分类阶段不代表工具执行效果 |
| 非 read | 57 | 含 10 个兼容项。47 个现役项逐个列在第 2 节 |
| 网关静态审计 | 47 covered，10 exempt，0 uncovered | 统计含兼容项，与上一行的 47 个现役工具口径不同。17 个 binding 标成 unknown，仍需领域行为验证 |

**边界**　只取内置目录。项目 MCP 绑定、插件、授权定制、分批增减、供应商实际收到的压缩声明不计入静态数。运行时应另按项目和部署指纹核对差集。不要把目录总数当作每轮上下文开销。

## 1. 能力组、成员及建议分工

成员按源目录排列。依赖栏仅列直接依赖，实际闭包、可见子集和预算由宿主重新计算。表中“主模型”均指在当前部署和作者范围内提出请求。

| 能力组 | 实际成员 | 直接依赖 | 主模型 | 宿主 |
| --- | --- | --- | --- | --- |
| 数值计算<br>`math.calculate` | `calculate` | — | 选择计算与精度 | 限制表达式、时间和结果规模 |
| 网页资料<br>`web.search` | `web_search`、`web_fetch` | — | 选查询、判断来源 | 联网策略、目标地址、隐私和不可信网页 |
| 当前故事上下文<br>`story.context` | `get_current_context`、`search_story_context`、`open_story_knowledge` | — | 决定查哪些创作证据 | 只返回当前可见材料及出处 |
| 预览故事上下文<br>`story.context.preview` | `preview_story_context` | — | 请求比较视角 | 验证角色、时点、可见范围与槽位 |
| 章节阅读<br>`chapter.read` | `list_story_chapters`、`read_chapter` | — | 选章、比较段落 | 校验项目、章节、版本、视角 |
| 章节分段草稿<br>`chapter.draft` | `stage_chapter_draft_segment`、`finalize_chapter_draft` | `chapter.read`、`story.context` | 拟分段及修改 | 会话草稿、顺序、哈希、冻结，不能提交 |
| 章节编辑<br>`chapter.edit` | `write_chapter`、`manage_chapter` | `chapter.read`、`story.context` | 拟正文或生命周期操作 | 完整正文、版本、模式、待审图和提交 |
| 故事走向<br>`story.direction` | `ask_story_direction` | — | 判断是否需要走向选择 | 真实章节、读取证据与持久问答 |
| 故事资料基础阅读<br>`materials.read` | `search_story`、`get_story_project`、`get_story_rules`、`get_material_schema`、`get_material_detail`、`get_material_extension_properties`、`list_pending_proposals` | — | 判断事实缺口、查提案 | 限定作用域、私有字段与候选状态 |
| 人物与实体阅读<br>`materials.read.entities` | `list_story_entities`、`get_story_entity`、`get_story_graph` | `materials.read` | 选择人物与对象 | 实体归属、视角与字段 |
| 人物关系阅读<br>`materials.read.relationships` | `list_story_relationships`、`list_story_relation_types`、`get_story_relationship` | `materials.read.entities` | 选关系问题 | 可见端点和项目类型目录 |
| 故事时间线阅读<br>`materials.read.timeline` | `get_story_time_model`、`get_material_state_at_position`、`query_story_state` | `materials.read` | 判断时序疑点 | 合法时点和历史投影 |
| 故事线与伏笔阅读<br>`materials.read.plot` | `list_story_facts`、`get_story_fact`、`list_story_threads`、`get_story_thread`、`trace_story_evidence`、`analyze_story_change` | `materials.read` | 发现线索或矛盾 | 可见性、证据和版本追溯 |
| 角色资源与道具账本阅读<br>`materials.read.resources` | `get_entity_resources` | `materials.read` | 提出资源核对 | 账本作用域和时点 |
| 资料提案<br>`materials.propose` | `stage_entity_change`、`stage_relationship_change`、`stage_fact_change`、`stage_material_change`、`stage_thread_change`、`stage_story_changeset`、`validate_story_changeset` | `materials.read`、`materials.read.entities` | 拟具体候选 | 区分校验和暂存，候选不自动采用 |
| 驳回故事资料提案<br>`materials.proposal.reject` | `reject_story_proposals` | `materials.read` | 解释影响、定位提案 | 核验驳回意图和版本，候选限定下拒绝 |
| 故事资料与类型写入<br>`materials.write` | `write_entity_change`、`write_relationship_change`、`create_story_relation_type`、`create_material_extension_field`、`write_fact_change`、`write_material_change`、`write_thread_change`、`write_story_time_model`、`create_story_position`、`add_story_position_precedence` | `materials.read.relationships` | 识别作者要求的变更 | 对象、去重、版本、删除与扩展字段单列 |
| 采用故事资料提案<br>`materials.apply` | `apply_story_proposals` | `materials.read` | 建议采纳范围 | 作者证据、唯一批次、精确版本 |
| 语义与引用<br>`story.semantics` | `analyze_chapter_semantics`、`find_story_semantic_references` | `story.context` | 选择语义影响分析 | 项目、引用目标及范围 |
| 语义引用修改<br>`story.semantics.apply` | `refactor_story_semantics` | `story.context`、`chapter.read` | 拟重构方案 | 版本、预览、正文与资料约束 |
| 审阅与审计<br>`story.review` | `list_story_audits`、`list_story_findings`、`create_story_audit`、`run_chapter_seam_review`、`run_blind_reader_review` | `story.context` | 选审读方式、解释意见 | 可见范围、审计持久化、来源，不能当成改稿 |
| 提交历史<br>`story.history` | `list_story_commits`、`diff_story_commit` | — | 查历史差异 | 核验提交归属与材料可见性 |
| 连续性诊断<br>`story.diagnostics` | `list_story_diagnostics` | `story.context` | 解读诊断 | 服务端计算、范围与证据 |
| 正文流程目录<br>`narrative.catalog` | `list_story_narrative_runs`、`get_story_narrative_run` | — | 查可复用结果 | 候选来源与运行状态 |
| 正文生成流程<br>`narrative.run` | `create_story_narrative_run`、`run_story_narrative` | `chapter.read`、`story.context` | 选择候选工作 | 合法来源、成本、授权和待审图阻断 |
| 设定候选目录<br>`setting.catalog` | `list_story_setting_candidates` | — | 查设定候选 | 项目与审阅状态 |
| 设定生成流程<br>`setting.run` | `create_story_setting_run` | `materials.read` | 拟定设定探索 | 预算、来源、仅候选 |
| 交付<br>`story.delivery` | `list_story_deliveries`、`get_story_delivery`、`preview_story_delivery`、`create_story_delivery` | `chapter.read`、`story.review` | 解释预检结果、建议导出 | 已完成正文、目的地与具体交付授权 |
| 剧情图阅读<br>`story.plot` | `read_plot_graph`、`read_plot_node`、`get_plot_changes`、`validate_plot_graph` | `story.context` | 读图、解读冲突 | 章节、图版本、节点、只读校验 |
| 剧情编排<br>`story.plot.propose` | `stage_plot_graph`、`propose_plot_patch`、`request_plot_confirmation` | `story.plot`、`story.blueprint`、`chapter.read` | 编排场景、提出局部调整 | 分批幂等、版本、锁定节点、作者确认走向 |
| 蓝图阅读<br>`story.blueprint` | `read_blueprint`、`read_chapter_settlement` | `story.context` | 决定查全书或本章 | 目标与已采用指针、结算证据 |
| 蓝图提案<br>`story.blueprint.propose` | `stage_blueprint_proposal`、`run_chapter_settlement`、`propose_canon_from_settlement` | `story.blueprint`、`chapter.read` | 拟蓝图或结算候选 | 限制字段、校验版本、区分观察与采用 |
| 文风编译与检测<br>`story.style` | `compile_scene_style`、`check_prose_style`、`analyze_style_sample` | `story.context` | 分析作者给出的样本 | 来源范围、禁止越权读取 |
| 文风配置提案<br>`story.style.propose` | `stage_style_profile` | `story.style` | 建议风格配置 | 只暂存，版本及明确范围 |
| 工作区阅读<br>`workspace.read` | `list_directory`、`read_file`、`read_document`、`search_files` | — | 定位文稿证据 | 目录、路径、隐藏项、范围、大小 |
| 工作区修改<br>`workspace.write` | `write_file`、`apply_patch` | `workspace.read` | 提出业务允许的修改 | 路径、哈希、预览、阻断已登记章节旁路 |
| Git 状态<br>`workspace.git` | `git_status`、`git_diff` | — | 选只读变更核对 | 只读参数、路径与输出限制 |
| 运行环境<br>`workspace.runtime` | `get_agent_runtime` | — | 请求诊断 | 最小输出、敏感值隔离 |
| 读回被截断的工具结果<br>`context.artifact` | `artifact.read` | — | 按需回读 | 原作用域、会话、分页与过期 |
| 本地命令<br>`workspace.command` | `run_bash` | `workspace.runtime`、`workspace.git` | 说明诊断需求 | Full 可见、命令白名单、参数和环境 |
| 项目记忆读取<br>`memory.read` | `search_agent_memory`、`get_agent_memory`、`search_agent_history`、`open_agent_history` | — | 选择历史线索 | 作用域、可见性、来源、不得作授权 |
| 项目记忆提案<br>`memory.write` | `propose_agent_memory` | `memory.read` | 建议可复用偏好 | 自定义智能体记忆模式和归属 |
| 移除项目记忆<br>`memory.forget` | `forget_agent_memory` | `memory.read` | 澄清撤销对象 | 范围、版本和作者要求 |
| 技能阅读<br>`skills.read` | `list_skills`、`view_skill`、`inspect_attached_skill_archive` | — | 选择阅读哪项技能 | 可用性、指纹、体积和附件身份 |
| 技能商店<br>`skills.store` | `skill_store_search`、`skill_store_inspect` | — | 比较候选技能包 | 来源、联网策略、只检查不安装 |
| 技能维护<br>`skills.write` | `manage_skill`、`install_attached_skill_archive` | `skills.read` | 拟技能改动 | 来源、预览、批准和安装边界 |
| 会话目标读取<br>`goal.read` | `get_goal` | — | 参考当前目标 | 会话目标身份和状态 |
| 会话目标控制<br>`goal.control` | `create_goal`、`update_goal` | `goal.read` | 提议创建或调整目标 | 作者选择、状态机、预算和终止权 |
| 对话控制<br>`conversation` | `ask_user_question` | — | 问一个必要问题 | 按调用绑定、持久化、恢复，答案无审批效力 |
| 工具能力发现<br>`routing.discovery` | `request_tool_capabilities`、`tool_search` | — | 按需搜索并请求能力 | 可部署集合、依赖、容量、下一批声明 |
| 只读子任务<br>`agent.delegation` | `delegate_readonly_analysis`、`continue_child_run`、`define_subagent`、`send_subagent_message`、`manage_subagents` | — | 建议分工、请求允许的协调 | 身份、派发、消息、停止、授权与子预算 |
| 协作子任务<br>`agent.delegation.staged` | `delegate_staged_task` | — | 委派候选整理 | 父子范围交集、候选约束与收敛 |

## 2. 每个现役非读工具的基础授权

取 `backend/agent_authorization.py#decide_tool_authorization` 对每项定义的三次返回，另按网关纠正命令隐藏，行内顺序为 Ask / Auto / Full。

- **审** 表示基础策略需要具体审批。**会** 表示该模式有会话授权，仍须满足作者请求范围、当前阶段、版本、生命周期及执行条件。
- **证** 表示必须核验具体作者确认。资料采用可用服务端已记录的唯一批次确认，否则走审批。蓝图采用没有模型工具。
- **域** 表示定义未要求通用审批，该项仍会产生候选、报告或协作结果。**隐** 表示模式下不可调用。**串** 表示核心工具声明强制串行，空位不保证一定并行。
- TA01 列给出静态覆盖与绑定分类。`unknown` 指审计表未归类，和运行中操作的 `outcome_unknown` 是两件事。`exempt` 项逐一验证领域去重、结果可见范围和重放，不能按普通读取处理。
- 这里只展示定义级默认行为。实时模式、上限、操作参数、删除等动作、作者禁写、受限视角、审批过期、候选约束、自定义记忆策略或业务拒绝都可能改变最终结果。特别注意 `reject_story_proposals` 的分类是 propose，实际动作会结束提案。它不能靠“只给候选”放行。

| 宿主操作 | 访问 / 风险 | Ask / Auto / Full | 调度 | 登记的效果 | TA01 分类 |
| --- | --- | --- | --- | --- | --- |
| `add_story_position_precedence` | mutate / medium | 审 / 会 / 会 | 串 | `canon_write` | covered / resource_version |
| `apply_patch` | mutate / medium | 审 / 会 / 会 | 串 | `workspace_write` | covered / gateway_hash |
| `apply_story_proposals` | author_action / medium | 证 / 证 / 证 | 串 | `canon_write` | covered / recorded_versions |
| `create_goal` | write / low | 审 / 审 / 会 | 串 | `agent_goal_write` | covered / unknown |
| `create_material_extension_field` | mutate / high | 审 / 审 / 会 | 串 | `schema_write` | covered / unknown |
| `create_story_audit` | mutate / medium | 审 / 会 / 会 | 串 | `audit_write` | covered / additive |
| `create_story_delivery` | mutate / high | 审 / 审 / 会 | 串 | `delivery_write` | covered / additive |
| `create_story_narrative_run` | mutate / medium | 审 / 会 / 会 | 串 | `workflow_run` | covered / additive |
| `create_story_position` | mutate / medium | 审 / 会 / 会 | 串 | `canon_write` | covered / resource_version |
| `create_story_relation_type` | mutate / medium | 审 / 会 / 会 | 串 | `schema_write` | covered / unknown |
| `create_story_setting_run` | mutate / medium | 审 / 会 / 会 | 串 | `workflow_run` | covered / additive |
| `delegate_staged_task` | propose / low | 域 / 域 / 域 | 串 | `candidate_write` | exempt / unknown |
| `finalize_chapter_draft` | propose / low | 域 / 域 / 域 | 串 | `candidate_write` | exempt / unknown |
| `forget_agent_memory` | mutate / medium | 审 / 会 / 会 | 串 | `project_memory_write` | covered / resource_version |
| `install_attached_skill_archive` | mutate / high | 审 / 审 / 会 | 串 | `project_skill_write` | covered / unknown |
| `manage_chapter` | mutate / medium | 审 / 审 / 会 | 串 | `document_write`、`canon_write` | covered / additive |
| `manage_skill` | mutate / high | 审 / 审 / 会 | 串 | `project_skill_write` | covered / gateway_hash |
| `propose_agent_memory` | mutate / medium | 审 / 会 / 会 | 串 | `candidate_write` | covered / additive |
| `propose_canon_from_settlement` | propose / low | 域 / 域 / 域 | 串 | `candidate_write` | exempt / unknown |
| `propose_plot_patch` | propose / low | 审 / 会 / 会 | 串 | `candidate_write` | covered / unknown |
| `refactor_story_semantics` | mutate / medium | 审 / 审 / 会 | 串 | `document_write`、`canon_write` | covered / additive |
| `reject_story_proposals` | propose / medium | 审 / 会 / 会 | 串 | `candidate_write` | covered / unknown |
| `request_plot_confirmation` | propose / low | 审 / 会 / 会 | 串 | `candidate_write` | covered / unknown |
| `run_bash` | mutate / high | 隐 / 隐 / 会 | 串 | `external_process`、`workspace_mutation` | covered / command_allowlist |
| `run_blind_reader_review` | propose / low | 域 / 域 / 域 | 串 | `audit_write` | exempt / unknown |
| `run_chapter_seam_review` | propose / low | 域 / 域 / 域 | 串 | `audit_write` | exempt / unknown |
| `run_chapter_settlement` | propose / low | 域 / 域 / 域 | 串 | `candidate_write` | exempt / unknown |
| `run_story_narrative` | mutate / high | 审 / 审 / 会 | 串 | `workflow_run`、`candidate_write` | covered / additive |
| `stage_blueprint_proposal` | propose / low | 审 / 会 / 会 | 串 | `candidate_write` | covered / additive |
| `stage_chapter_draft_segment` | propose / low | 域 / 域 / 域 | 串 | `candidate_write` | exempt / unknown |
| `stage_entity_change` | propose / medium | 审 / 会 / 会 | 串 | `candidate_write` | covered / resource_version |
| `stage_fact_change` | propose / medium | 审 / 会 / 会 | 串 | `candidate_write` | covered / resource_version |
| `stage_material_change` | propose / low | 域 / 域 / 域 | 串 | `candidate_write` | exempt / resource_version |
| `stage_plot_graph` | propose / low | 域 / 域 / 域 | 串 | `candidate_write` | exempt / unknown |
| `stage_relationship_change` | propose / medium | 审 / 会 / 会 | 串 | `candidate_write` | covered / resource_version |
| `stage_story_changeset` | propose / low | 域 / 域 / 域 | 串 | `candidate_write` | exempt / unknown |
| `stage_style_profile` | propose / low | 审 / 会 / 会 | 串 | `candidate_write` | covered / resource_version |
| `stage_thread_change` | propose / medium | 审 / 会 / 会 | 串 | `candidate_write` | covered / resource_version |
| `update_goal` | write / low | 审 / 审 / 会 | 串 | `agent_goal_write` | covered / unknown |
| `write_chapter` | mutate / medium | 审 / 审 / 会 | 串 | `document_write`、`canon_write` | covered / resource_version |
| `write_entity_change` | mutate / medium | 审 / 会 / 会 | 串 | `canon_write` | covered / resource_version |
| `write_fact_change` | mutate / medium | 审 / 会 / 会 | 串 | `canon_write` | covered / resource_version |
| `write_file` | mutate / medium | 审 / 会 / 会 | 串 | `workspace_write` | covered / gateway_hash |
| `write_material_change` | mutate / medium | 审 / 会 / 会 | 串 | `canon_write` | covered / resource_version |
| `write_relationship_change` | mutate / medium | 审 / 会 / 会 | 串 | `canon_write` | covered / resource_version |
| `write_story_time_model` | mutate / medium | 审 / 会 / 会 | 串 | `canon_write` | covered / resource_version |
| `write_thread_change` | mutate / medium | 审 / 会 / 会 | 串 | `canon_write` | covered / resource_version |

### 静态审计还需补充的证据

- 17 项未分类绑定中，9 项为豁免路径。按工具验证实际领域键、同键异参、取消、重放与过期处理。
- 其余未分类绑定为 `create_goal`、`update_goal`、`install_attached_skill_archive`、`create_story_relation_type`、`create_material_extension_field`、`reject_story_proposals`、`propose_plot_patch`、`request_plot_confirmation`。逐项检查对象身份、版本或新增时的去重凭据，先加行为测试后更新审计映射。
- 访问级别是 read 的 `define_subagent`、`send_subagent_message`、`continue_child_run`、`manage_subagents`、`delegate_readonly_analysis` 仍可能变更协作状态或消耗预算。`web_search`、`web_fetch`、`skill_store_inspect` 涉及外部访问。建议额外标注会话控制、网络、成本和目标范围，避免把它们并入无条件本地查阅。

## 3. 每个推荐项的依赖与记忆主题

以下为配置中声明的必需能力和主题。可选能力、部署过滤、发现、动态扩组、实际注入的偏好另算。尤其是 `chapter_generate` 不等于作者同意写入章节。

| 任务 | 推荐项 | 阶段 | 必需能力 | 记忆主题 |
| --- | --- | --- | --- | --- |
| 了解项目 | `project_orientation` | read | `story.context` | `project`、`current_chapter` |
| 阅读章节 | `chapter_read` | read | `chapter.read` | `chapter` |
| 生成正文候选 | `chapter_generate` | generate | `chapter.read`、`story.context`、`narrative.run`、`chapter.draft` | `chapter`、`voice`、`character`、`author_preference` |
| 应用正文修改 | `chapter_apply` | apply | `chapter.edit`、`chapter.draft` | `chapter`、`author_preference` |
| 讨论故事走向 | `story_direction` | generate | `story.direction`、`story.context` | `current_chapter`、`character`、`plot` |
| 查询故事资料 | `materials_read` | read | `materials.read` | `character`、`relationship`、`world` |
| 核对人物关系 | `materials_read_relationships` | read | `chapter.read`、`materials.read.relationships` | `chapter`、`character`、`relationship` |
| 核对事件顺序 | `materials_read_timeline` | read | `chapter.read`、`materials.read.timeline` | `chapter`、`timeline` |
| 查阅伏笔与故事线 | `materials_read_foreshadowing` | read | `chapter.read`、`materials.read.plot` | `chapter`、`plot`、`foreshadowing` |
| 查阅角色资源与道具账本 | `materials_read_resources` | read | `materials.read.resources` | `character`、`inventory` |
| 提出资料变更 | `materials_propose` | propose | `materials.propose` | `character`、`relationship`、`world`、`plot` |
| 驳回故事资料提案 | `materials_reject` | propose | `materials.proposal.reject` | `plot` |
| 直接修改故事资料 | `materials_write` | apply | `materials.write` | `character`、`relationship`、`world`、`plot` |
| 采用故事资料提案 | `materials_apply` | apply | `materials.apply` | `character`、`relationship`、`world`、`plot` |
| 语义与引用检查 | `semantics` | read | `story.semantics` | `chapter`、`character`、`references` |
| 重构语义引用 | `semantics_apply` | apply | `story.semantics.apply` | `chapter`、`character`、`references` |
| 审阅与审计 | `review` | generate | `story.review` | `chapter`、`continuity`、`author_preference` |
| 查看创作历史 | `history` | read | `story.history` | `history` |
| 读取连续性诊断 | `diagnostics` | read | `story.diagnostics` | `continuity` |
| 查看正文流程 | `narrative_catalog` | read | `narrative.catalog` | `chapter` |
| 运行正文创作流程 | `narrative_run` | generate | `narrative.run` | `chapter`、`voice`、`character`、`author_preference` |
| 查看设定候选 | `setting_catalog` | read | `setting.catalog` | `world`、`place`、`faction` |
| 运行设定创作流程 | `setting_run` | generate | `setting.run` | `world`、`place`、`faction` |
| 准备交付 | `delivery` | generate | `story.delivery` | `delivery` |
| 读取剧情图 | `plot_read` | read | `story.plot` | `chapter`、`plot` |
| 编排剧情图 | `plot_propose` | propose | `story.plot.propose` | `chapter`、`plot` |
| 读取章节蓝图 | `blueprint` | read | `story.blueprint` | `chapter`、`plot` |
| 提出蓝图提案 | `blueprint_propose` | propose | `story.blueprint.propose` | `chapter`、`plot` |
| 文风编译与检测 | `style_analysis` | read | `story.style` | `voice`、`author_preference` |
| 暂存文风配置提案 | `style_propose` | propose | `story.style.propose` | `voice`、`author_preference` |
| 检索项目文件 | `workspace_research` | read | `workspace.read` | `workspace` |
| 修改项目文件 | `workspace_change` | apply | `workspace.write` | `workspace` |
| 检查运行环境 | `workspace_runtime` | read | `workspace.runtime` | `workspace` |
| 执行本地命令 | `workspace_command` | apply | `workspace.command` | `workspace` |
| 回忆项目记忆 | `memory_recall` | read | `memory.read` | `author_preference`、`project_working_notes` |
| 提出记忆变更 | `memory_propose` | propose | `memory.write` | `author_preference`、`project_working_notes` |
| 移除项目记忆 | `memory_forget` | apply | `memory.forget` | `author_preference`、`project_working_notes` |
| 发现和使用技能 | `skill_use` | read | `skills.read` | `skill_catalog` |
| 维护项目技能 | `skill_maintenance` | apply | `skills.write` | `skill_catalog` |
| 查看会话目标 | `goal_read` | read | `goal.read` | `session_goal` |
| 控制会话目标 | `goal_control` | apply | `goal.control` | `session_goal` |
| 向作者澄清 | `author_clarification` | generate | `conversation` | `clarification` |
| 比较故事上下文 | `context_compare` | read | `story.context`、`story.context.preview` | `current_chapter` |

## 4. 兼容项、动态项与核对办法

当前兼容且隐藏的 14 项为 `list_story_card_sets`、`get_story_card_set`、`list_story_draft_candidates`、`stage_chapter_change`、`stage_semantic_refactor`、`create_story_card_set`、`update_story_card`、`replace_story_card`、`select_story_card`、`discard_story_card_set`、`stage_story_draft_candidate`、`stage_story_setting_candidates`、`stage_story_change`、`draw_cards`。保留历史回放的协议意义，禁止为提高发现率而重新公开。

| 动态来源 | 需要核对的条件 | 否决结果 |
| --- | --- | --- |
| MCP | 项目 grant、服务器身份、工具签名、当前声明、派发前漂移检查，外部写三种模式均须具体批准 | 撤权或变化不发出，结果不明时只对账 |
| 插件 | 启用、信任、权限、熔断、只读 RPC、参数与返回上限 | 不能越过部署政策或注册同名覆盖 |
| 子任务、自定义智能体、群聊 | 父权限交集、材料边界、成员和预算、记忆策略、结构化结果接收器 | 不能以子任务结果、成员文本或模型自述作为批准 |
| 供应商工具族 | `yx_*` 的 op 仅限当前批次，历史重编码与新调用分开，按逻辑操作统计 | 缺失或未声明 op 在进入宿主操作前拒绝 |

复核入口为 `backend/agent_tool_registry.py#build_story_tool_catalog`、`backend/agent_tools.py#build_story_tool_registry`、`backend/agent_tool_routing.py#validate_routing_catalog`、`backend/agent_runtime/compact_tools.py#project_tools` 及 `scripts/ta01_write_gateway_audit.py#collect`。在相同提交的项目虚拟环境里，使用以下只读核对命令。TA01 在未初始化插件的独立进程中会提示插件宿主未配置，覆盖范围仅计内置定义。

```powershell
.venv/Scripts/python.exe -c "from backend.agent_tools import AgentToolRegistry, build_story_tool_catalog, _story_tool_handlers; from backend.agent_tool_routing import ROUTING_CAPABILITIES, ROUTING_PROFILES, validate_routing_catalog; r=AgentToolRegistry(build_story_tool_catalog(_story_tool_handlers())); print(len(r.definitions()),len(r.visible_definitions()),len(r.legacy_definitions()),len(ROUTING_CAPABILITIES),len(ROUTING_PROFILES),validate_routing_catalog(definitions=r.definitions()))"
.venv/Scripts/python.exe scripts/ta01_write_gateway_audit.py --markdown
```

首行预期 `143 128 14 52 43 ()`。复核逐项授权时，按定义分别传入 `ask`、`auto`、`full`，同时核对 `backend/agent_tools.py#visible_definitions` 与 `backend/agent_tools.py#_invoke_definition` 中的特例。实现阶段以运行中的目录和实际行为测试为准。
