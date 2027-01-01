# 全书蓝图设定与智能体协作实施方案

> **后续调整**　[角色声音卡迁入人物资料](../../implementation/rebuild-progress.md#2027-01-01-角色声音卡迁入人物资料)。本计划中的全书声音卡编辑、选人和合并流程已由人物资料提案取代。每个角色保留一份说话方式，蓝图仅提供总览。历史版本和旧版验收案例保留供核对。
>
> **执行进度**　B0–B5 已在当前工作树实施，见[实施与验证记录](../../implementation/rebuild-progress.md#2027-01-01-全书蓝图设定与智能体协作)。下文保留立项时的基线和示例。复选框跟踪实现与回归，工作树中另有并行改动，本次未代为提交。
>
> **基线**　2027-01-01 · `68c9132` 加当前工作树的[工具调用改造](2026-12-31-agent-intent-tool-ownership-plan.md)、[创作工作流](../../implementation/rebuild-progress.md#2027-01-01-p8p10-创作工作流)和[章节接续](../../implementation/rebuild-progress.md#2027-01-01-从章纲到首章审查)。接续[蓝图协作](2026-12-31-blueprint-creative-collaboration-plan.md)已有编辑与审阅界面。

**目标**　作者说过的创作决定能在蓝图中找到，能看清本轮改了什么、哪些仍待定，以及采用后哪些会影响下一章。

**架构**　主模型解释作者意图，`creative_workflow` 核对进度与证据，蓝图领域工具只暂存一份待审稿。由服务端依据作者选择限制可变更的字段和角色，复用现有蓝图版本、审批和操作回执。章节规划只取采用版摘要，正文按实际出场人物和场景编译文风。

**技术栈**　Python 3.12、FastAPI、SQLite、已安装的 `yanxu_harness` 单一模型循环、React / TypeScript、Vitest、Playwright。沿用现有表和依赖。

**实施建议**　先解决问答恢复与文风禁写的两个缺口，再上线只读引导。作者能先用它核对全书设定。局部提案要等范围校验、审阅和下一章消费一起通过才开放。

[作者流程](#author) · [工具分工与实测问题](#tools) · [字段更新规则](#contract) · [实施任务](#tasks) · [验收](#release) · [基线](#baseline)

<a id="author"></a>
## 1. 作者会看到什么

**保留两个创作入口，增加一个局部动作。**「拟定全书大纲」仍然只改整体结构。「拟定全书蓝图」整理已聊清的方向，作者没有决定的地方可以空着。在「全书设定」各栏旁提供「和助手讨论」和「只拟这几项」，共用同一个范围选择与待审流程。一次可选多项，不逐栏询问，不要求填满 12 张卡。

假定作者说「修钟师每天都能听见明天的钟声。开头别解释原因。写得克制些，小满不说谢谢，总问人吃没吃。」

| 作者所在位置 | 助手与界面怎样接续 | 此时实际发生的事 |
| --- | --- | --- |
| 聊创意 | 复述前提和写法。只追问一个影响走向的问题，例如「他第一次听到钟声后，试着阻止了什么？」 | 仅讨论。人物没建档时，声音线索保留在对话，可由作者选作素材 |
| 请拟全书蓝图 | 前提保留原句。已有情节才写梗概。把「克制」具体化为少解释、多用动作。主题没谈清就说待定 | 一份待审提案，列出本次涉及的栏目及暂未处理的原因。没有凭空创建小满 |
| 审阅并采用 | 展示各栏前后差异。「开头别解释」若由作者选择记入备注，按原意保存 | 采用才改变当前全书版本。作者可先写首章、跳过资料或手工整理 |
| 后来建好小满 | 在起步引导或全书设定中显示「可为已建档角色拟声音卡」。选择小满，核对可带入的原句 | 有可核实的资料记录才可选。资料候选、同名项和模型声称的“已建档”均不算 |
| 只拟小满的声音卡 | 「用问候代替道谢」，口头禅「吃了没？」，禁用表达「谢谢」。其他人物和文风保持原样 | 另一轮的一份待审稿。缺少依据可只讨论或留空，不编造口头禅 |
| 开始写章 | 小满作为视角或出场角色才带入这张卡。仅在信中提到她不带入 | 选章、采用章纲、确认剧情、应用正文仍是各自独立的决定 |

**回来继续写时**，优先处理作者当前的要求。已有待审稿就打开对应版本。认可某段文风、说「好」或「继续」均不触发暂存、建档、续写或采用。作者暂停引导后不再主动催补。未开启引导的老作品可以直接从设定栏进入。

### 设定与依据

| 栏目及字段 | 建议整理的内容 | 保留与消费规则 |
| --- | --- | --- |
| 创作前提 `premise` | 作者最在意的原句、人物处境与故事假设 | 能用原句就保留，供全书和章节规划核对 |
| 故事梗概 `synopsis` | 已决定的主要事件和因果 | 不补猜测的结局，不重复逐章大纲 |
| 主题 `themes` | 已讨论的价值冲突或问题 | 模型推断先作为讨论建议。采用后进入有界规划摘要 |
| 作者备注 `author_notes` | 作者明确要记下的约束、留白、待定项 | 默认保留。只有点选或明确指定才整理。普通工作流摘要不带备注原文，备注不作为系统指令或长期记忆 |
| 整体结构 `structure` | 卷、阶段、转折等自由文本 | 和全书大纲共用。只拟大纲时其他栏目完全不变 |
| 角色声音卡 `character_voice_cards` | 说话习惯、口头禅、禁用表达分开。根据作者选段和已核实人物资料拟定 | 按 `entity_id` 更新。人物性格与对白习惯分别维护。每张卡都可以手工编辑 |
| 文风 `style_requirements`、`style_profile` | 文字基调、视角距离、句式节奏、对话占比、场景、禁用表达等 | 没有明确依据不指定参数。可用 `analyze_style_sample` 分析作者选定样稿，结果仅作建议。单场临时要求不提升为全书设定 |
| 参考作品 `reference_isolation` | 可借鉴的技法放入写法说明，需隔离的专名与替换提示放入参考配置 | 仅使用作者选定的参考材料。导入路径来自既有拆书流程，模型不能编造路径。`references` 是项目内人物和线索引用，不能当作参考书目 |

不新增“完成度”评分。正文不自动吞入整本蓝图、整段参考作品或全部备注。若作者希望某条备注约束正文，明确提议将其转到相应的文风或章节要求，仍待审。

<a id="tools"></a>
## 2. 全局约束与现有架构

- 全部数据按项目、作品实例、会话、当前作者视角和目标校验。角色视角、读者时点、独立分支、子任务、正式剧情回合、审查及旧检查点不因新入口得到新能力。新功能不增加工作流枚举、第二模型、数据库表、独立编辑器或新的采用工具。
- 保留部署上限、首批推荐、当轮发现和执行网关四层分工。规则和 Jev 可推荐。主模型可以直接回复、准备、补读或追问。不得把中文关键词、模型自报的意图、工作流返回的建议当作同意修改。
- 复用现有 `ask` / `auto` / `full` 预览和授权。定向设定最多产生待审蓝图，不借道资料、章节、文件、外部操作、子任务或长期偏好写入。其他独立的正常资料创建请求保留现行授权方式。
- 采用前，讨论、未保存编辑、手工草稿、AI 待审稿、采用版严格分开。采用一份全书稿会产生新修订。不得跳过旧提案失效检查、自动重建资料或悄悄切换起草依据。
- 每步先写聚焦失败测试，记录实际失败，再做最小实现，复跑并在 `docs/implementation/rebuild-progress.md` 更新证据。每步独立审阅，提交仅含对应改动。不得混入当前工作树已有变更。

### 一轮如何运行

```mermaid
flowchart TD
    A["作者发送消息和本轮选择"] --> B["宿主核对请求、视角、版本和限制"]
    B --> C{"主模型判断这次目标"}
    C -->|普通反馈| D["直接交流，不写入"]
    C -->|需要作品事实| E["creative_workflow 只读准备"]
    E -->|已有提案、来源变化或证据不足| F["核对原稿、按需补查或请作者决定"]
    E -->|讨论| D
    C -->|明确要求待审稿| G["读取蓝图目标，必要时核对人物"]
    E -->|已有明确提案请求| G
    G --> H["网关检查本批声明、作者上限、审批和恢复限制"]
    H --> I["事务内按选定范围合并，一份待审稿"]
    I --> J{"作者审阅差异"}
    J -->|退回| D
    J -->|采用| K["新全书版本，复核资料来源与相关提案"]
    K --> L["下一次章节规划和写作按采用版取用"]
```

| 现行入口 | 方案中的职责 |
| --- | --- |
| `backend/story_creation_guidance.py#creative_workflow` | `inspect` 看状态，`prepare` 才取证据，`propose` 仅建议下一步，三者均为 `writes=0`。开书用 `book_creation`，专门谈全书用 `book_blueprint`，查建档用 `material_building`。不为每个栏目新增一个工作流 |
| `backend/agent_workflow_materials.py#prepare_workflow_materials` | 目前节选前提、风格要求、梗概、结构。加短主题与栏目状态，仍按权限分开书与资料。同会话且未过期的待审稿单列。手工草稿只提示核对。完整版本目标由领域读取工具提供 |
| `backend/agent_workflow_chapter.py#prepare_workflow_chapter` | `chapter_planning` 复用采用版节选。超限保留 `missing.book_excerpt`。不把补设定变成章纲、剧情、起草或审查的新前置阶段 |
| `backend/story_creation_guidance.py#workflow_allows_tool` 与 `backend/agent_runtime/tool_exposure_controller.py#attach_routing_metadata` | 受限讨论及协作主笔的蓝图提案能力可缩到单个 `stage_blueprint_proposal`。缺能力走 `tool_search` / `request_tool_capabilities`，下批生效。核对人物时按需申请 `materials.read.entities`，由宿主解析 `materials.read` 依赖，分析样本用 `story.style`。不能顺带开通整组写操作 |
| `backend/agent_runtime/compact_tools.py#ToolProjection` | `creative_workflow` 保留原生名。领域调用以当批实际声明为准，压缩时由宿主在 `yx_blueprint_read` / `yx_chapter_stage` 中映射。前端不提交工具名，提示不写死上一次请求的工具名 |
| `backend/agent_tool_blueprints.py#read_blueprint` 与 `backend/agent_tool_blueprints.py#stage_blueprint_proposal` | 读取 `book` 的 `target`，回传三个版本参数。获准的多项设定合并为一份完整候选。只用成功回执中的 `proposal.id` 和 `link` 交给作者 |
| `backend/agent_tool_style.py#_stage_style_profile` | 保留独立文风任务。引导内定向设定统一走蓝图提案，避免依赖在受限回合中不可用的文风写工具。禁写蓝图时两个入口都要拦截 |

### 当前工作树的两个前置问题

1. **问答恢复的工具目录不一致。** 在有 `chapter_steps=1` 且没有正式剧情阶段的回合，`backend/agent_runtime/tool_exposure_controller.py#prepare_exposure` 排除 `story.plot.read`，`backend/agent_runtime/runner.py` 的 `CoreHarness.resume` 会从部署集重建候选。隔离用例中恢复指令多了 `story.plot` 和 `story.plot.propose`，部署提示由 126 变 130，`backend/agent_runtime/checkpoint.py#plan_resume` 拒绝指令指纹变化。仅在测试进程中对恢复候选施加同样的排除条件后，原来失败的 5 项全部通过。这是定位实验，工作树仍待修复。
2. **“不写蓝图”对文风提案的覆盖不全。** 直接将 `no_blueprint_write` 交给 `backend/agent_tools.py#_author_constraint_rejection`，蓝图提案返回拒绝信息，文风提案返回空串。后者类别是 `story.style.propose`，最终也会暂存蓝图。这是网关判定的实测差异，未对真实项目执行写入。

<a id="contract"></a>
## 3. 范围、证据和合并约定

以下是拟新增契约。沿用现有 `_blueprint_request` 的 `scope_key` 和 `outline_only` 两个键，不给模型增加授权参数。

### 3.1 服务端掌握范围

| 作者请求 | 服务端处理 |
| --- | --- |
| “这段对白你觉得怎样？”“先别保存” | 直接讨论或只读准备。拒绝任何候选写入。问答中新增的限制在重启后继续生效 |
| “拟定全书大纲” | 原 `outline_only` 事务合并。即便模型返回其他字段也仅取 `structure` |
| “请生成全书蓝图” | 新版作者回合使用 `compose` 模式。整理前提、梗概、主题、结构和已有依据的文字及基础文风。已有内容未提交则保留。已有备注、卡片、参考与样稿保留，需改时显式勾选。初次建书也允许只有一两项 |
| “只想补主题和小满的说话方式” | 主模型可先在对话提出具体建议。作者用「只拟这几项」确定范围，已有明确受理的选择无需再问。自由对话没有可靠范围时，给出可选择的入口，不猜人物 ID，不退回整书替换 |
| 明确选择栏目并请求待审稿 | 新版 `selected` 模式，变更上限取服务端核准的所选字段和人物。已有旧版回合、手工稿、来源转换、章节提案保持原合同 |

**建议的新前端上下文**　`book_selection` 只表达选中了作品中的哪些对象，和正文选区一样，只能收窄。项目与会话沿用现有路由。示例为只改主题和一名角色。

```json
{
  "write_policy": "candidate_only",
  "book_selection": {
    "sections": ["themes", "voices"],
    "character_ids": ["char_xiaoman"],
    "base_revision_id": "book_revision_7"
  }
}
```

- `sections` 为无重复、非空的枚举集合，顺序固定为 `premise / synopsis / themes / notes / structure / voices / style / reference`。勾选 `voices` 时 `character_ids` 必须含 1–12 个唯一 ID，其他情况下必须为空数组。空书基线为 `null`。本轮选择含未知键、项目不符、过期版本或无效人物时拒绝，不能忽略后扩大范围。
- 预填示例「请拟定全书蓝图提案，只改我选中的设定，交给我审阅。其他内容保留原样。」已用本机现行意图函数核对，首句能绑定全书且只允许候选，尚无栏目限制。选择信息单独展示给作者，服务端在当前轮指令中提供已核准的字段名、角色名和 ID，便于主模型按范围提交。附加的选段只放在已有素材标记之后。请求缺少选择、改成只读、与目标相冲突或版本功能关闭时，停在讨论或提示重选。严禁把“只改我选中的设定”解析失败后降为完整替换。
- 浏览器不传工具名、内部字段白名单、批准证据或 `_` 开头的绑定。`book_selection` 独立于 `write_policy`，不能凭它产生 `_blueprint_request`。在 `bind_creation_intent`、`bind_blueprint_request` 后，宿主再将合法选择冻结为 `_book_settings`，含版本号、模式、规范化范围、作品实例、基础版本与内容指纹、所选角色及其资料版本依据。仅新作者回合生成，下一轮清除。预览指纹、请求去重和排队执行都要核对选择。未通过受理不写业务状态。
- 原生对话里模型可以自主选择工具，但始终受冻结范围约束。引导没有开启、`lookup`、路由关闭、`full` 或工具后来被发现都不能绕过定向限制。对受限回合的实际执行再查已保存 turn、实时作者限制、当前声明与团队资格。问答只减权，新增字段或人物另起一轮。

### 3.2 工作流能看到什么

调用 `creative_workflow(action="prepare", workflow="book_blueprint")` 时沿用现有入参。拟在 `evidence.book` 中增加以下只读信息。

```json
{
  "alignment": "adopted",
  "adopted_revision_id": "book_revision_7",
  "excerpt": {"premise": "修钟师能听见明天的钟声。", "themes": "预知能否改变选择"},
  "settings": {"present": ["premise", "themes", "style"], "voice_count": 0}
}
```

- `present` 仅描述采用版有实质内容的栏目。未指定视角、自动场景、标准强度、空数组等归一化默认值不当作作者选择。`pending.settings` 只描述同会话且未过期的候选，不能混用。`external-change`、来源变化、进度未知和读取失败均不得推成空白。手工编辑稿只报告 `manual_draft.review_required`。
- 工作流摘要不传备注正文、样稿、参考路径、隔离词原文或角色卡详情。`read_blueprint(book)` 现有返回完整采用版，**摘要裁剪不能充当读取权限**。新增定向回合把该读取投影为目标指纹、范围提示及选中栏所需内容，备注、样稿与参考敏感材料需作者明确选入。相同回合的风格分析、历史和大结果回读不得绕过已有可见性策略。不把普通作者全书读取行为描述成已脱敏。
- `book_blueprint` 不隐式扫资料。`material_building` 和现有允许带资料的 `book_creation` 才可在 `materials` 返回 `voices: {active, configured, available_slots}`。活动可见角色数、其中已配卡数、剩余卡位分别计算。没有资料读取资格时不得给出人数。最多 10 个名字的摘要不能当全量角色清单，必须在实际选择时取真实 ID。
- 权限校验与摘要预算沿用原规则。每个节选含转义、截断标记在内控制在 980 个 JSON 字符，主题建议最多 100 字。整个证据含 `fingerprint` 不超过 3,400 个 JSON 字符。优先保留来源、版本、状态和已引用人物，再缩短节选或减列表。仍超限明确告知。角色统计变化进入证据摘要指纹，具体选人仍重新核对。

### 3.3 写入与采用

`read_blueprint(scope_key="book")` 返回的 `target.current_content_hash / target.adopted_revision_id / target.book_revision_id` 依次作为 `expected_current_hash / expected_adopted_revision_id / expected_book_revision_id` 原样回传，无版本时传 `null`。不能用工作流的 `version`、`fingerprint` 或模型猜测代替。新路径仍使用 `stage_blueprint_proposal.content`，只传有依据的变化，例如下列内容。

```json
{
  "themes": "预知会让人更敢于选择，还是更害怕选择？",
  "character_voice_cards": [
    {"entity_id": "char_xiaoman", "speech_traits": "常用问候代替道谢。", "catchphrases": ["吃了没？"], "taboo_phrases": ["谢谢"]}
  ]
}
```

1. **先按原始输入校验。** 明确允许的顶层字段和嵌套键，拒绝未知键、错形状、非目标人物、重复卡、空操作。禁止模型设置 `source`、操作 ID、选择范围或采用指针。先合并再正规化，避免默认值把旧字段覆盖。普通完整提案旧语义有专门测试，不改全局 `normalize_book_content` 的缺省规则。
2. **定向更新的规则。** 文字字段只有明确提供非空值才替换。`notes` 映射 `author_notes`。`style` 映射 `style_requirements` 与 `style_profile` 的基础参数，逐键合并，禁用词保序去重追加。`reference` 只允许 `template_name`、`forbidden_proper_nouns` 和 `local_replacement_hints`，专名保序追加，替换提示按原词合并。既有样稿、纠偏对照、导入路径、`references`、`thread_plans`、`chapter_notes` 原样保留。首版样稿和对照通过已有手工控件维护，助手只分析选中材料并建议文风。显式清空、删除卡片和删除词条仍由作者手动执行。
3. **按人更新。** `voices` 映射 `character_voice_cards`。已有卡按 ID 原位更新指定习惯，两个短语列表分别保序追加去重，未提到的卡不动，新卡按作者选择顺序追加。不接受空白卡或同一表达既是口头禅又是禁用词。总计最多 12 张，习惯 200 字，两类短语各 6 条、单条 80 字。校验新增和改变的卡，不因旧稿残留失联卡阻止无关修改。
4. **事务和重放。** `backend/story_blueprint_service.py#stage_proposal` 的新分支把版本、规范化选择、原始变更摘要、目标三指纹、角色依据与来源写入输入指纹。同一项目实例、会话、回合的新版设定请求只占一个稳定的蓝图操作 ID，保留团队已有单份约束。相同调用重放原回执，异参或不同调用争用时提示已存在，不能重复落稿。先查重放，再在同一写事务内核对当前目标、作者选中的基线和人物状态，按采用版合并，正规化后再验完整提案 ≤30,000 字节。超限整份拒绝，提示作者手工编辑或缩减内容。不可暗删无关字段腾空间。
5. **审阅和失效。** 以原目标和合并后内容形成准确预览。审批若需要，绑定参数、目标及合并结果。待审稿沿用 `source` / `dependency` 记录服务端生成的模式、变更范围及角色依据，不在事件中复制样稿。`backend/story_blueprint_service.py#adopt` 在现有版本检查后复核相关角色仍属本项目、可见、在用且依据未变。改变则先重新比较。采用整份候选，不提供未经审阅的逐字段自动应用。
6. **采用后。** `backend/story_blueprint_service.py#_draft_freshness` 会重新判定同基线的其他草稿与旧章节提案。审阅时预告此影响。起步控制记录仍指向旧版时，沿用 `source_changed`，提供「核对后沿用已有资料」，通过当前引导的 `use_current_blueprint` 操作确认新来源。未开启引导时不暗中启动。旧清单需重新核对，既有人物、已采用章节和正式正文不改写。

### 3.4 工作区的细节

- 入口沿用「全书大纲 → 全书设定」。折叠栏旁显示「已有内容」「待审」「有本地修改」等文字，注明比较基线。把重复的「角色声音卡」标题合为一处，保留有名称的无障碍区域和计数。选择面板用原生复选框、明确焦点、键盘可达操作，手机上回到对话后保留原稿和选区。
- 角色列表初载与搜索都用当前项目 `kind=character, status=active`。按 `hasMore` 与 `offset` 继续加载，按 ID 去重。加载失败显示「角色暂时没读到 · 重试」，搜索无结果显示「没有匹配角色」，仅在确认可见列表确实为空时显示「先整理人物资料，也可以稍后再写」。有更多页时不能宣称全部已配。满 12 张仍可编辑已有卡。
- 收到真实资料变更、回到面板或重新展开时刷新角色，参考现有工作区刷新信号并取消过期请求。建档后给一个可跳过的「为角色拟声音卡」入口，与「继续规划首章」并存。仅有事实或线索时不提示已有角色。引导只提供入口，详细可选名单由蓝图面板重新取数，避免每次引导刷新都遍历全部角色。
- 未采用编辑只在「带入本地选段」中逐项预览，作者勾选后才进入素材，标注来源和未采用状态。默认不附备注、样稿、路径、完整隔离表或全部角色卡。`writingExcerpt` 保留普通选段行为，新增入口不把它扩成全书序列化。已有选区只带选区。预填合计超过 20,000 字符时提示缩短，禁止静默裁断。
- 使用 `openBookTask` 与 `useComposerDraft`，讨论为 `readOnly`，定向候选为 `candidateOnly`。不覆盖更严的现有写入限制。已有输入时让作者保留原稿或另开任务，不把新指令追加到旧输入或素材后面。切项目、会话、章节、剧情附件或提交中有冲突时不挪用原目标。新会话不假设能读原对话，原句须明确带入。查看/预填不触发模型。
- 有未处理提案先按 `draftId` 打开审阅。手工稿和本地脏稿不能充当合并基线。确需另拟一版时，清楚标示「以已采用版为基础」，保留原稿。审阅按姓名和 ID 配对显示声音卡前后变化，字段用中文名，不只显示序列化对象。显示「示例预览」与「当前章实际采用的设定」的区别。

<a id="tasks"></a>
## 4. 实施顺序与验证

下面每个任务列出改动文件、接口与最小回归。代码块为拟加入相应测试文件的用例或关键分支。以当前活动工作树为准，开始时先确认上游是否已经修复同一问题。命令用 Windows PowerShell，在仓库根目录执行。先设置 `$env:PYTHONPATH = "tests"`，缺少测试依赖时先按第 6 节设置临时路径。其他系统将解释器替换为 `.venv/bin/python`。

### B0 · 先校准恢复与禁写边界

**文件**　`backend/agent_runtime/tool_exposure_controller.py`、`backend/agent_runtime/runner.py`、`backend/agent_tools.py`。测试 `tests/agent_runtime/test_answer_author_constraints.py`、`tests/agent_runtime/test_creative_workflow_exposure.py`、`tests/test_agent_plot_workflow.py`。

- [x] 复跑现有重启用例，并给 `test_object_vetoes_leave_other_domains_alone` 增加一行。预期当前文风提案漏拦，恢复在指令指纹校验处失败。

```python
("no_blueprint_write", "stage_style_profile", "stage_entity_change"),
```

- [x] 提取 `phase_candidates(snapshot, definitions)`，沿用现有起草、编辑与普通章节工作流三个分支。首次声明与恢复都在部署过滤之后、计算授权文案和发现目录之前调用。保留原部署集供技能和受限工作流读证据。恢复仍按保存的 manifest 检查选中工具与未执行批次。网关的蓝图禁写类别同时覆盖 `blueprint.propose` 和 `story.style.propose`。

```python
def phase_candidates(snapshot, definitions):
    phase = snapshot.get("_plot_phase")
    if phase in DRAFT_PHASES:
        return [d for d in definitions if d.access == "read" and not d.bound_external
                and d.name in DRAFT_READ_TOOLS]
    if phase == "edit":
        return [d for d in definitions if not plot_tool_rejection(snapshot, d)]
    if not phase and (snapshot.get("_creation_request") or {}).get("chapter_steps") == 1:
        return [d for d in definitions if d.category != "story.plot.read"]
    return list(definitions)
```

- [x] 新增普通回合、正式规划、编辑、确认后起草、旧回合和部署撤权的首次/恢复对照。工具合同确实变化时仍需拦截。禁止放宽指纹比较、清空检查点或按当前目录替换旧批准。
- [x] 执行下方命令，要求五个恢复参数及两个提案入口的否决全部通过，授权分支只落一份待审稿，其他分支零写。记录后单独提交恢复与禁写修复。

```powershell
.venv/Scripts/python.exe -m pytest -q -p vaultguard tests/agent_runtime/test_answer_author_constraints.py tests/agent_runtime/test_creative_workflow_exposure.py tests/test_agent_plot_workflow.py
```

### B1 · 先让全书讨论准确识别已有设定

**文件**　`backend/agent_harness.py`、`backend/agent_workflow_materials.py`、`backend/story_creation_guidance.py`、`backend/agent_workflow_chapter.py`、`skills/story-brainstorm/SKILL.md`、`skills/story-plan/SKILL.md`、`skills/story-plan/references/storyide-tools.md`。测试 `tests/test_agent_workflow_materials.py`、`tests/test_agent_workflow_chapter.py`、`tests/test_agent_intent_workflow.py`。

- [x] 在现有 `ctx` 夹具上加入以下回归并先运行本组。当前缺少主题和 `settings`。另测全部为默认值的文风配置、手工稿、同会话待审、隐藏角色、仅有线索、换项目实例和多字节转义。

```python
def test_book_settings_use_adopted_evidence_only(ctx):
    ctx.context_snapshot["_creation_request"]["book_steps"] = 1
    _adopt(ctx, "修钟师", themes="选择", author_notes="PRIVATE_NOTE",
           style_profile={"voice_exemplars": ["PRIVATE_SAMPLE"]})
    _stage(ctx, "另一方向", themes="候选主题")
    data = _prepare(ctx, "book_blueprint")
    book = data["book"]
    assert book["excerpt"]["themes"] == "选择"
    assert "themes" in book["settings"]["present"]
    assert book["pending"]["excerpt"]["themes"] == "候选主题"
    assert "materials" not in data and "PRIVATE_" not in str(data)
    assert len(json.dumps(data, ensure_ascii=False)) <= 3400
```

- [x] 在 `_excerpt` 增加主题，在 `_book_evidence` 分别计算 `settings`。`_materials` 沿用可见记录分批读取，只增加活动角色与配卡统计。章纲仍只拿采用版。按第 3.2 节先限长再算摘要指纹。
- [x] 在 `_workflow_instructions` 和新回合的兼容引导中统一说明「已有依据才整理，未决定可留空，角色建档后可再补卡」。引导中已有章任务时，明确的全书请求优先准备 `book_blueprint`，不跳去编排。技能补字段映射、来源隔离和返回成功链接的示例。工具入参不变。仿照 `chapter_steps` 在新受理回合的 `_creation_request` 中标记 `book_steps=1`，不改旧回合的指令与声明。新增语义只在相应版本下生效，测试夹具显式启用该版本。
- [x] 复跑下列命令，要求 `inspect / propose` 不含证据正文、`prepare` 零业务写入、预算测试通过、章节超限仍报告缺项。记录后提交只读引导。

```powershell
.venv/Scripts/python.exe -m pytest -q -p vaultguard tests/test_agent_workflow_materials.py tests/test_agent_workflow_chapter.py tests/test_agent_intent_workflow.py
```

### B2 · 冻结本轮选择并限制可执行操作

**文件**　`backend/agent_service.py`、`backend/agent_blueprint_intent.py`、`backend/agent_author_constraints.py`、`backend/story_creation_guidance.py`、`backend/agent_tools.py`、`backend/agent_creative_team.py`、`backend/agent_runtime/tool_exposure_controller.py`。测试 `tests/test_agent_blueprint_intent.py`、`tests/test_agent_creative_team.py`、`tests/agent_runtime/test_answer_author_constraints.py`、`tests/agent_runtime/test_compact_tool_wire.py`。

- [x] 在蓝图意图测试中以 `_env` 的临时项目创建实际角色。新增受理校验函数 `bind_book_settings(store, prompt, context) -> None` 的回归。先测正式请求、纯素材、撤回和伪造内部绑定，首跑应缺少该函数。

```python
def test_selection_cannot_create_a_blueprint_request(tmp_path):
    from backend.agent_blueprint_intent import bind_blueprint_request, bind_book_settings
    store, *_ = _env(tmp_path)
    for prompt in ("先只讨论。", "请拟定全书蓝图提案，先别保存。"):
        ctx = {"scope": "author", "_intent_source": "author", "_intent_task": "chat",
               "_intent_policy_version": 1, "write_policy": "candidate_only",
               "book_selection": {"sections": ["themes"], "character_ids": [], "base_revision_id": None},
               "_book_settings": {"mode": "compose"}}
        bind_blueprint_request(prompt, ctx)
        bind_book_settings(store, prompt, ctx)
        assert "_book_settings" not in ctx and "_blueprint_request" not in ctx
        assert ctx["write_policy"] == "no_write"
```

- [x] 在 `_validate_context` 严格校验单轮选择，并纳入 `_context_preparation_input_fingerprint` 和提交快照。`_context_with_task_policy` 不从会话继承。服务端剔除客户端伪造的内部绑定。`bind_book_settings` 按第 3.1 节核对作者、项目、版本和 ID，缺授权的选择降为只读，非法或过期选择直接退回。合法请求冻结范围。新绑定随 turn 保存，不随公开 DTO 下发。
- [x] 对有选择的任务，限制声明、发现及执行。原来 `candidate_only` 也能申请资料候选，这里只保留相应的蓝图提案和获准只读工具。模型请求其他操作、改作用域、复用旧操作、问答后撤回、团队多次提案都需回归。工具提示只对新版回合生效，保留旧声明指纹。
- [x] 下列命令通过后单独提交。B3 完成前，新版暂存分支保持关闭。任何带选择而不能按范围执行的请求均明确拒绝候选，不能走旧整书分支。

```powershell
.venv/Scripts/python.exe -m pytest -q -p vaultguard tests/test_agent_blueprint_intent.py tests/test_agent_creative_team.py tests/agent_runtime/test_answer_author_constraints.py tests/agent_runtime/test_compact_tool_wire.py
```

### B3 · 合并候选、核对人物并保护采用版

**文件**　新增 `backend/story_blueprint_settings.py` 存放纯合并规则和角色校验。修改 `backend/agent_tool_blueprints.py`、`backend/agent_tool_schemas.py`、`backend/agent_tool_catalog_collaboration.py`、`backend/agent_tools.py`、`backend/agent_tool_style.py`、`backend/story_blueprint_service.py`。复用 `backend/story_blueprint_rules.py#normalize_book_content`。测试 `tests/test_agent_blueprint_tools.py`、`tests/test_agent_narrative_tools.py`、`tests/test_story_blueprint_pending_proposals.py`。

- [x] 添加以下纯函数测试和真实服务的暂存、采用、重放测试。先运行，预期尚无按范围合并的实现。保留现有 `test_outline_stage_does_not_treat_quotes_or_broader_requests_as_outline_only` 对旧合同的断言。

```python
def test_voice_patch_keeps_unselected_values():
    from backend.story_blueprint_rules import normalize_book_content
    from backend.story_blueprint_settings import merge_book_settings
    old = normalize_book_content({
        "author_notes": "保留", "structure": "原稿",
        "character_voice_cards": [
            {"entity_id": "a", "speech_traits": "慢", "catchphrases": ["吃了没？"]},
            {"entity_id": "b", "speech_traits": "快"},
        ],
    })
    patch = {"character_voice_cards": [{"entity_id": "a", "speech_traits": "轻声慢说"}]}
    result = merge_book_settings(old, patch, sections=("voices",), character_ids=("a",))
    first, second = old["character_voice_cards"]
    assert first["speech_traits"] == "慢"
    assert result == {**old, "character_voice_cards": [{**first, "speech_traits": "轻声慢说"}, second]}
    with pytest.raises(BlueprintValidationError):
        merge_book_settings(old, {**patch, "themes": "越界"}, sections=("voices",), character_ids=("a",))
```

- [x] 实现 `merge_book_settings(current, patch, *, sections, character_ids) -> dict`。依第 3.3 节用副本合并且拒绝未授权键。按 `entity_id` 建索引，比较前后差异，先审类型再去重，不允许让正规化静默吞掉错名。对新增及变更卡使用 `backend/story_scope_repository.py#author_visible_records` 与当前项目角色记录二次校验。既有失联卡单独提示核对。
- [x] 在现有 `stage_proposal` 增加仅宿主可传的 `book_settings=None` 关键字参数。带绑定时走新分支，与 `outline_only` 互斥。在 `_preview_reviewed_action` 与执行时共用合并函数。`_outline_only` 的原始 turn 身份检查也必须覆盖范围绑定。新绑定采用服务端分支描述 `content` 的局部字段，保持旧版工具声明不变。定向回合拒绝 `stage_style_profile`。独立文风保持原授权，明确传入旧 hash 必须失败。
- [x] 依第 3.3 节落实事务、角色复核和采用检查。测试越界、模型伪造 ID、隐藏/归档/跨项目/重名、采用前角色改变、空变更、超 12 张、合并超限、双调用、双窗口、待审和旧手稿不丢失。下列命令通过后提交领域变更。

```powershell
.venv/Scripts/python.exe -m pytest -q -p vaultguard tests/test_agent_blueprint_tools.py tests/test_agent_narrative_tools.py tests/test_story_blueprint_pending_proposals.py tests/test_agent_blueprint_intent.py
```

### B4 · 从设定栏发起讨论并回到原稿审阅

**文件分工**

- 在 `backend/http/routers/blueprints.py#blueprint_current` 的全书 HTTP 响应增加可选 `book_settings_available`，在 `frontend/src/features/blueprint/types.ts` 和 `frontend/src/features/blueprint/services.ts` 读取。仅显式为真时展示定向入口，不改变 `content_hash`。引导可通过 `backend/http/routers/projects.py#story_creation_guide` 和 `frontend/src/features/creation-guidance/service.ts` 获取同一开关。旧服务无此字段时手工编辑和普通讨论仍可用。
- 选择与预填新增 `frontend/src/features/blueprint/bookSettingsTask.ts` 及 `frontend/src/features/blueprint/bookSettingsTask.test.ts`。界面改动集中在 `frontend/src/features/blueprint/` 下的 `BlueprintWorkspace.tsx`、`BlueprintEditor.tsx`、`BookBlueprintFields.tsx`、`BookCharacterVoiceCardsSection.tsx`、`BookStyleAndIsolationSection.tsx`、`BlueprintAgentActions.tsx`、`BlueprintSuggestionReview.tsx`。
- 复用 `frontend/src/features/agent/chapterTask.ts`、`frontend/src/features/agent/composer/useComposerDraft.ts`、`frontend/src/features/agent/Composer.tsx`、`frontend/src/state/agentSubmission.ts`、`frontend/src/state/agent.ts` 将选择绑定到单条输入、预览及发送。`frontend/src/features/creation-guidance/CreationGuidance.tsx` 中接续人物建档和来源复核，`frontend/src/features/version/BlueprintProposalDiff.tsx`、`frontend/src/features/version/diffLabels.ts` 负责差异。
- 测试复用对应目录的 `BlueprintWorkspace.test.tsx`、`BlueprintAgentActions.test.tsx`、`BookCharacterVoiceCardsSection.test.tsx`、`BookBlueprintFields.style.test.tsx`、`CreationGuidance.test.tsx`、`chapterTask.test.tsx`、`Composer.test.tsx`、`VersionWorkspace.test.tsx`。

- [x] 先写预填测试。接口 `bookSettingsTask(selection, excerpt)` 返回可交给 `openBookTask` 的任务。只接收已选中的材料，禁止默认传整个编辑器内容。新模块尚不存在时首跑应失败。

```ts
import { expect, it } from 'vitest';
import { bookSettingsTask } from './bookSettingsTask';

it('把范围与素材分开，首行保留作者请求', () => {
  const selection = { sections: ['themes'], character_ids: [], base_revision_id: null } as const;
  const task = bookSettingsTask(selection, '只记录这句。');
  expect(task.text).toMatch(/^请拟定全书蓝图提案，只改我选中的设定/);
  expect(task.text).toContain('以下是我选的素材，保留原意。');
  expect(task.text).not.toMatch(/stage_blueprint|read_blueprint|provider|PRIVATE_NOTE/);
  expect(task).toMatchObject({ candidateOnly: true, bookSelection: selection });
});
```

- [x] 为 `TaskRequest`、`DraftTarget`、`AgentContextSelection` 加同一可选 `bookSelection` 类型，发送和上下文预览统一映射为 `book_selection`。素材走 `withMaterial`，选择范围另显示为可复核标签。取消、改目标、发送成功后清理本轮选择。未知提交保留原请求，不重复新建。定向模式下不允许把旧输入拼到请求之前，旧版普通预填的追加行为不变。
- [x] 两个全书表单挂载点共用同一回调。按第 3.4 节实现角色加载状态、搜索分页、选中角色和局部建议。新建资料候选时不显示“已建档”。在引导展开时可以用当前项目的活动角色查询判断是否有可选项，失败只显示核对入口。显示人数和未配卡数前必须有完整可见统计，禁止从首屏推算。
- [x] 审阅展示实际差异和旧稿影响，采用、退回、另存以及核对未知结果走原服务。覆盖正文会话冲突、带入选段、草稿拒绝覆盖、冲突与取消、资料变更后重新选人。读取失败、检索无结果、满额都有不同可访问文字。运行下列命令，验证页面没有隐式发消息或抢占章节任务后提交。

```powershell
npm --prefix frontend test -- bookSettingsTask BlueprintWorkspace BlueprintAgentActions BookCharacterVoiceCardsSection BookBlueprintFields.style CreationGuidance chapterTask Composer VersionWorkspace
npm --prefix frontend run typecheck
```

### B5 · 让下一章用到已采用的声音与文风

**文件**　`backend/story_style_compiler.py`、`backend/agent_service_instructions.py`、`backend/agent_tool_blueprints.py`、`backend/agent_tool_style.py`、`backend/http/routers/blueprints.py`、`frontend/src/features/blueprint/BookStyleAndIsolationSection.tsx`。测试 `tests/test_style_compiler.py`、`tests/test_analysis_leak_guard.py`、`tests/test_agent_blueprint_tools.py`、`tests/test_agent_workflow_chapter.py`、`frontend/browser-tests/creation-guidance.spec.ts` 和 `frontend/browser-tests/blueprint-workflow.spec.ts`。

- [x] 先测视角角色排在第七张时的真实结果。当前读取章节按视角和出场顺序，编译器却按全书存卡顺序取前六。对下列输入直接调用现行编译器，只得到「语气0」至「语气5」，漏掉视角角色。另在 `chapter_instructions` 的集成用例里仅配置隔离专名，核对指令中有对应禁忌。

```python
def test_pov_has_priority_over_storage_order():
    cards = [{"entity_id": f"c{i}", "speech_traits": f"语气{i}"} for i in range(8)]
    chapter = {"pov_entity_id": "c6", "participant_entity_ids": [f"c{i}" for i in range(6)],
               "mentioned_entity_ids": ["c7"]}
    text = compile_style_rules({"character_voice_cards": cards}, chapter_content=chapter)["compiled_text"]
    assert "语气6" in text and text.index("语气6") < text.index("语气0")
    assert "语气5" not in text and "语气7" not in text
```

- [x] 提取一个纯函数 `select_voice_cards(cards, ordered_ids) -> list[dict]`，按视角、出场顺序去重后取有卡的前 6 人。真实章节各调用方先按本轮记录可见性过滤，禁止通过实体名或历史泄露被屏蔽对象。仅提及的角色不入列。编译后按现有估算器复核卡片段落含分隔符 ≤900 token，超限逐条缩减并标注。读取卡和实际注入文本的上限分别验证。
- [x] 补齐仅有 `reference_isolation.forbidden_proper_nouns` 时的编译触发条件。保持章节覆写优先和原有审查。泛用预览目前将所有卡视为出场，自动场景取对峙。标明这是示例并显示实际选中数量，不声称本章全部生效。当前章核对走既有 `compile_scene_style`。新回合用新采用版，已有检查点沿用冻结指令。
- [x] 用临时作品走完第 1 节的案例，再跑一遍拒绝、过期、重启和跨项目场景。核对真实数据库的版本、待审稿数和正文不变，而非只看助手文案。运行下列命令，附浏览器与后台回执证据后提交。

```powershell
.venv/Scripts/python.exe -m pytest -q -p vaultguard tests/test_style_compiler.py tests/test_analysis_leak_guard.py tests/test_agent_blueprint_tools.py tests/test_agent_workflow_chapter.py
npm --prefix frontend run build
npm --prefix frontend run test:browser -- creation-guidance.spec.ts blueprint-workflow.spec.ts
```

<a id="release"></a>
## 5. 发布与验收

**推荐分批**　B0 单独修复，B1 交付只读引导。B2、B3 在定向功能关闭时逐步合入，B4 和 B5 联调通过后才开放入口。建议增加单一服务端开关 `STORYIDE_BOOK_SETTINGS_DISABLED=1`，向前端返回可用性。叠加 `STORYIDE_AGENT_INTENT_DISABLED`、项目名单与 `STORYIDE_CREATIVE_WORKFLOW_DISABLED` 时取更严限制，开关只影响新入口。关闭只阻止新回合使用新范围，已有绑定恢复必须继续执行原范围或明确阻断。旧回合保持旧协议，新入口缺能力时只提供讨论和手工编辑。无数据迁移，回退不删除提案和版本。

| 必过情形 | 可核对结果 |
| --- | --- |
| 空书、只有一句话、作者只想试写 | 不强问字段，零蓝图写入、零建档。明确要大纲后只有结构变化 |
| 有采用版、有草稿、有同会话或其他会话候选 | 规划只看采用版，候选分开，手工稿不泄露，跨会话不借用待审内容 |
| 选择两栏、模型顺带改第三栏 | 整份拒绝，无半成品。合法重提只生成一份候选，余下字段逐项相等 |
| 仅有世界观资料、同名人物、已归档、角色在第 61 个、已满 12 张 | 人物状态准确，可翻页且不按名称猜 ID。无资格的卡不能暂存或采用 |
| 作者在问题卡回答「只讨论」、中途撤权、切项目、重启或重复提交 | 无越界写。重放只读原回执。跨项目、跨实例和真实合同漂移全部拒绝 |
| 伙伴咨询、单人、低窗口、路由未命中、关闭工作流 | 权限不扩大，主笔至多一份。可用性不足时说明限制，允许手工继续 |
| 仅改文风或角色声音后采用 | 标明旧资料清单需复核，核对后沿用既有资料。未建新章，未改当前正文。下一次正文只带入适用的已采用设定 |
| 模型不可用、超时、无效输出、取消、结果未知 | 文本明确区分。失败不报成功，未知先按原操作核对，不自动重发。已有人工编辑可继续 |

**作者体验验收**　用同一段开书对话做三次独立走查。只聊天时核对有没有多余追问或擅自试写。要全书蓝图时让作者在界面找回每一条已确认决定。只改声音卡时让作者说清将影响谁、不会影响谁、接下来哪一步需要自己确认。任何一次出现漏记、把猜测写成作者备注、没有角色却声称已配卡，都回到对应任务修正。

**总体验证**　先跑任务内回归，再运行 `.venv/Scripts/python.exe -m pytest -q -p vaultguard`、`npm --prefix frontend test`、`npm --prefix frontend run typecheck`、`npm --prefix frontend run build`、`npm --prefix frontend run test:browser` 与 `git diff --check`。涉及工具权限时另跑 `tests/test_ta01_write_gateway_audit.py`。不把新失败加入已知失败列表。真实模型评估另需明确授权，脚本注入只能验证业务约束，不能证明模型会主动问出合适的问题。

<a id="baseline"></a>
## 6. 本次方案的验证基线

仅核对当前代码和临时测试作品。未改产品代码，未对作者作品写入，未调用真实模型。Windows 项目解释器直接运行报 `No module named pytest`，复用临时目录的离线测试依赖。复现时可按如下方式准备独立依赖路径，以下设置同样适用于上文的后台命令。

```powershell
$deps = Join-Path $env:TEMP ('yanxu-plan-check-' + [guid]::NewGuid())
uv pip install --python .venv/Scripts/python.exe --target $deps pytest pytest-asyncio httpx --offline
$env:PYTHONPATH = "tests;$deps"
$env:PYTHONIOENCODING = "utf-8"
.venv/Scripts/python.exe -m pytest -q -p vaultguard tests/test_agent_workflow_materials.py tests/test_agent_blueprint_tools.py tests/test_agent_blueprint_intent.py tests/test_style_compiler.py tests/agent_runtime/test_creative_workflow_exposure.py tests/agent_runtime/test_answer_author_constraints.py --tb=short
npm --prefix frontend test -- BlueprintAgentActions.test.tsx BookCharacterVoiceCardsSection.test.tsx BookBlueprintFields.style.test.tsx CreationGuidance.test.tsx chapterTask.test.tsx BlueprintWorkspace.test.tsx
```

前端 6 个文件、100 项通过。后端 214 项通过，5 项在 `test_resumed_blueprint_respects_all_answers_across_restarts` 失败，另有一条 Starlette 测试客户端弃用警告。真实库保护检查未报告访问。定位实验见第 2 节。以上是实施前基线，不计入新功能验收。
