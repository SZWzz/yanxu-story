# Agent 工具路由最终方案（v1）

日期：2026-10-08。设计状态：最终方案；实施状态：代码已落地并完成本地验证，发布质量门仍有未验证项。本文统一取代此前的规则初稿及语义召回补充意见；实施以本文合同和 TR00–TR06 顺序为准。阶段结果见 §11；未运行真实 Provider，也未提交或推送。

## 1. 最终决策

采用 **任务约束 + 多意图语义召回 + 阶段过滤 + 工具依赖组装 + 有界发现** 的服务端混合路由。能力元数据是唯一的路由目录；已核验任务与明确作者要求提供必需能力，Embedding 补充语义候选，规则提供无模型时的完整回退。未明确要求提案、生成或修改时优先只读；read/propose/generate/apply 四档按实际效果分开。对话偏好与故事事实按独立 memory_subject 标签召回，不混为同一知识来源。所有候选由同一组装器合并成原生工具子集。

策略支持 `rules` 与 `hybrid`。已显式配置且完成校准评测的语义 Embedding 可由 `hybrid` 启用；未配置、未就绪或失败时走规则与发现。当前工作树因尚无 120 条校准/留出集，服务默认保持 `shadow` + `rules`，不声称生产路由质量通过。整个 Agent 不以安装本地模型为启动前提。首版支持本地语义 Embedding 注入接口，不随应用自动下载权重；远端 Embedding 仅在服务端明确配置为路由用途后使用，不能因小说 RAG 已配置就隐式发送作者请求。生成式小模型分类留作后续可替换召回器，首版不部署，也不在每轮主请求前增加分类模型调用。

首请求生成暴露清单版本 0；后续请求沿用它。主模型发现缺能力时，通过 request_tool_capabilities 申请补充，在当前批次结算后的请求边界生成新版本。同一运行只增加工具，新作者回合可以重新路由收缩；暂停恢复使用原清单，不重做意图识别。

现有唯一 core 循环选择具体工具及参数；注册表网关继续裁决权限与执行。路由不会直接执行故事工具、授予权限或改变会话引擎。工具 schema 继续进入 Provider 原生 `tools` 字段，System Prompt 只放简短流程说明。

目标是保持任务完成能力的同时减少声明开销。发布须同时评测必需工具召回、实际任务完成、schema 成本和额外延迟，不能只以工具数量或相似度作为成功证据。

## 2. 基线及分支差异

**本方案的实施目标锁定为 `<REPO>`（main，HEAD `93fa648`）的当前源码快照。** 本会话在这棵树工作，不据此推断某个已启动服务的导入路径。其他工作树的工具/schema 不能拷入 TR01；如以后切换目标，先重做 TR00，更新目录和同树 token 基线再继续。

2026-10-08 再次从三棵树分别调用目录构造和实际 visible_definitions 导出，结果如下。JSON 含工具名、分类、原生 schema、授权元数据、路径/HEAD 与关键源文件 SHA-256，见 [导出与差分](../../implementation/tool-routing-audit-2026-10-08/README.md)。导出不执行 handler、不启动 app、不读项目库。

| 源树 | 注册 | ask/auto 可见 | full 可见 | novel 扩展可见 | run_bash 注册 |
| --- | ---: | ---: | ---: | ---: | --- |
| current-main（93fa648） | 79 | 64 | 65 | 48 | 是；仅 full 可见 |
| story-graph-canvas（758076d） | 81 | 66 | 67 | 50 | 是；仅 full 可见 |
| agent-author-workflow（777107b） | 81 | 66 | 67 | 50 | 是；仅 full 可见 |

实施后的同树测量见 [tool-routing-baseline-2026-10-08.json](../../implementation/tool-routing-baseline-2026-10-08.json)：80 个注册工具（14 个 legacy）、ask 可见 65 个、full 可见 66 个。它记录当前未提交工作树的关键源 hash、schema 估算及 63 条正例/61 条负例烟雾结果，不取代人工标注评测。

后两棵目录当前相同，相比 current-main 多 `get_material_detail`、`get_material_schema` 两个 novel 只读工具；没有减少工具。另有 stage_material_change 的审批/自动采用/schema 等字段与 write_chapter schema 差异，不能只按名称对齐。用户转述的 novel=46 和 run_bash 未注册没有对应到以上三份注册表，不能猜遗漏方向或把它当作本方案基线。


用户给出的 `story-graph-canvas` 工作树基线：81 个注册工具，普通授权模式可见 66 个，估算 12,135 tokens；小说工具 50 个，估算 9,261 tokens。该工作树已有统一请求预算模块。

本方案在当前 `<REPO>` 工作树核验，HEAD 为 `93fa648`，存在同期未提交修改。当前目录是 **79 个注册工具 / 14 个 legacy / 普通模式可见 64 个 / full 可额外开放 run_bash**。模型可见 JSON 声明紧凑序列化后为 **47,156 UTF-8 字节 / 估算 11,829 tokens**；小说部分 **48 个 / 35,657 字节 / 估算 8,954 tokens**。这是名称、描述、参数 schema 的测量，不包含工具实现与项目内容。

测量只导入工具目录，用不会执行的 stub handler 构建定义；按 OpenAI function 包装序列化，`ensure_ascii=False, separators=(",", ":")`；复用当前 `backend/context_builder.py#estimate_context_tokens` 的函数体。估算不是真实 tokenizer 或账单数据；不同包装格式的结果不可直接相减。

初轮核验时当前工作树没有 request_budget.py；本次复核发现同期已出现未跟踪的 `backend/agent_runtime/request_budget.py#assess_request_budget` 和 tool_exposure.py。不能继续把“文件不存在”写成当前事实，也不能以模块存在宣称 AW07/工具子集设施已验收。TR00 先盘点并复用这些 WIP，核对每次最终 dispatch 与恢复的实际接线和预算规则；本次仅核对模块来源，不运行其产品验收，不重复覆盖同期实现。完整请求预算仍为必需合同，不能以 schema 预算替代。

## 3. 现有接入点

| 接入点 | 当前行为 | 拟改动 |
| --- | --- | --- |
| `backend/agent_tool_registry.py#build_story_tool_catalog` | 唯一工具目录 | 登记发现工具；保留现有工具名称与 schema |
| `backend/agent_tools.py#AgentToolRegistry.visible_definitions` | 按模型可见性及 full 的命令例外选候选 | 保持候选规则；路由只能取其子集 |
| `backend/agent_runtime/extensions.py#core_tools_for` | workspace/memory/skills/conversation/novel 粗粒度过滤 | 保留为部署能力开关；路由再取交集 |
| `backend/agent_runtime/tools.py#core_tools` | 已支持 `definitions` 白名单 | 直接投影路由选中的工具，使用原生参数校验和执行网关 |
| `backend/agent_runtime/runner.py#CoreHarness.run` | 构建工具后开始唯一循环 | 获取并绑定 ToolExposureManifest |
| `backend/agent_runtime/runner.py#CoreHarness.resume` | 重新构建工具并用全量可见集比指纹 | 从 checkpoint 恢复原清单，再校验当前定义 |
| `backend/agent_core/agent_loop.py#AgentLoopConfig` | 有 prepare_next_turn 宿主钩子 | 宿主消费补充申请，替换下一次请求 context.tools |
| `backend/agent_runtime/provider.py#OpenAICompatStreamFn.build_payload` | 从 transcript 的工具增删声明重建 tools | 最终 payload 检查与 manifest 一致；不独立重路由 |
| `backend/agent_service.py#AgentService._core_checkpoint` | 从注册表另算 tools 指纹 | 接收运行结果携带的实际 exposure manifest |

core 已有工具增删声明折叠能力：`backend/agent_core/agent_loop.py#_declare_tool_changes` 和 `backend/agent_core/messages.py#get_current_tools`。正常新回合可依靠该机制移除上轮多余工具；恢复入口 `run_agent_loop_continue` 首次请求不主动声明差异，必须先保证 checkpoint transcript 与恢复的 context.tools 完全相符。首版不改 core 循环算法。

## 4. 能力目录

粗扩展仍表达“部署启用了什么”；下表表达“任务可能需要什么”。采用服务端静态 Python 目录，每个工具有一个主归属；任务 profile 可组合多个组或选择组内工具。新增工具必须显式归属，禁止未分类工具自动常驻。共享依赖只在 profile 中引用，不复制工具定义。legacy 单独登记为兼容排除项，不经发现工具开放。

| 能力 ID | 当前工具清单 |
| --- | --- |
| `story.context` | get_current_context, get_story_project, get_story_rules, search_story, search_story_context, preview_story_context |
| `chapter.read` | list_story_chapters, read_chapter |
| `chapter.edit` | write_chapter, manage_chapter |
| `story.direction` | ask_story_direction |
| `materials.read` | list_story_entities, get_story_entity, list_story_relationships, list_story_relation_types, get_story_relationship, list_story_facts, get_story_fact, list_story_threads, get_story_thread, get_story_graph |
| `materials.propose` | stage_entity_change, stage_relationship_change, stage_fact_change, stage_material_change, stage_thread_change |
| `story.semantics` | analyze_chapter_semantics, find_story_semantic_references, refactor_story_semantics |
| `story.review` | list_story_audits, list_story_findings, create_story_audit |
| `story.history` | list_story_commits, diff_story_commit, list_pending_proposals |
| `story.diagnostics` | list_story_diagnostics |
| `narrative.catalog` | list_story_narrative_runs, get_story_narrative_run |
| `narrative.run` | create_story_narrative_run, run_story_narrative |
| `setting.catalog` | list_story_setting_candidates |
| `setting.run` | create_story_setting_run |
| `story.delivery` | list_story_deliveries, get_story_delivery, preview_story_delivery, create_story_delivery |
| `story.blueprint` | read_blueprint |
| `story.blueprint.propose` | stage_blueprint_proposal |
| `workspace.read` | list_directory, read_file, search_files |
| `workspace.write` | write_file, apply_patch |
| `workspace.git` | git_status, git_diff |
| `workspace.runtime` | get_agent_runtime |
| `workspace.command` | run_bash（仅候选可见且任务明确需要时） |
| `memory.read` | search_agent_memory, get_agent_memory |
| `memory.write` | propose_agent_memory |
| `memory.forget` | forget_agent_memory |
| `skills.read` | list_skills, view_skill |
| `skills.write` | manage_skill |
| `conversation` | ask_user_question |
| `routing.discovery` | 拟新增 request_tool_capabilities |

`story.semantics`、`story.review` 等组内有读写混合，不靠组名赋权限。profile 可只选某个读工具；每个工具仍沿用原 access、risk、approval、sequential 和 replay 规则。未来新工具及用户基线里多出的两个工具必须在目标树重新盘点后分类，不能猜名称。

常驻工具仅为 **ask_user_question + request_tool_capabilities**。无工具的摘要/压缩专用流程继续显式 tools=[]，不注入发现工具。故事读取不是所有聊天的必备步骤；记忆、Skills、文件及 shell 均按任务选入。

### 4.1 对话记忆与故事记忆的语义标签

memory.read / memory.write 的四个 Agent 工具继续只有一个能力归属。增加 profile 的 memory_subject、source_pipeline 和 context_priority 标签来区分召回，不复制工具定义、不把故事事实改存到 Agent 记忆库。

| memory_subject 标签 | 来源与工具 | 路由例句与优先级 |
| --- | --- | --- |
| author_preference | 项目 Agent 的已确认 preference/workflow/constraint；memory.read，明确记住/忘记时 memory.write | “我喜欢少用旁白”“按我习惯的节奏写”；写作/审稿任务优先考虑相关的简短偏好 |
| conversation_task | 当前会话、已确认任务摘要/episode/lesson；必要时 memory.read | “继续刚才那段”“上次为什么没采用”；只在延续/回顾任务中召回，不常驻整段对话 |
| story_canon | StoryState/故事上下文；story.context、materials.read、必要 chapter.read | “主角什么时候加入宗门”“师父知道秘密吗”；按实体、时点、视角召回，先有来源摘要，核实细节时读取原记录 |

标签表达流程用途，不是模型参数或数据授权；当前 SearchAgentMemoryArgs 没有 kind 过滤参数，不能仅凭路由标签宣称返回结果已经按类型过滤。必要的候选分类/排序在既有宿主上下文准备层处理并测试，不在路由纯函数中扫描数据库，也不新增模型可写的权威 scope 字段。

“故事记忆”在本方案中指正典/事实/关系/故事线及其可追溯上下文，不是另一个 Agent 长期记忆分组。Agent 记忆中旧的故事摘要/episode 只能作为非正典线索，核实仍回 StoryState；偏好不能覆盖当前作者指令、视角限制或已确认事实。混合请求可同时选两个 subject，各自保留来源与范围。

### 4.2 上下文召回策略与工具暴露分离

更高频地使用写作偏好，优先复用已有上下文准备/注入管线，不能靠每轮多塞两个 memory 工具来实现。写作/审稿开始时，从既有、当前范围允许的已确认候选中优先选择相关偏好；作为 optional 独立块，首版软上限 256 estimated tokens，与 schema 共用完整请求预算。已经进入上下文的同一记忆按来源 ID/版本去重；仅当作者明确查阅、上下文不足或追问时暴露 memory.read。纯聊天不额外读取全部记忆，候选未确认或已删除不自动注入。

故事事实默认使用带 record/source ID、revision 与适用时点的有界摘要；存在矛盾、缺证据、需要精确关系或拟修改正典时读取当前原记录，不能用摘要替代实际修改的版本检查。不由工具路由器另建事实摘要库。

当前 `backend/agent_tool_memory.py#_memory_gate` 对受限视角的无可判引用自由文本有既有过滤；author_preference 标签不能绕过它。若现有管线无法安全区分纯偏好与含故事秘密的混合正文，保持 withheld/未注入并记录缺口，不以“这是偏好”放行。建立新的可信偏好字段或改变该 gate 属于独立数据/范围合同，本轮不隐式扩展。恢复使用已经冻结的上下文来源版本，不重新召回后静默替换输入。

## 5. 混合路由算法与模块合同

```mermaid
flowchart TD
    A[作者请求与已核验任务上下文] --> B[任务约束与明确意图]
    B --> C{语义召回已配置且就绪}
    C -->|是| D[Embedding 多意图候选]
    C -->|否或失败| E[元数据规则回退]
    D --> F[合并意图与工具依赖]
    E --> F
    F --> G[候选可见性交集与预算]
    G --> H[实际暴露清单与原生 tools]
    H --> I[现有唯一模型循环]
    I -->|缺能力| J[发现申请]
    J --> K[批次结算后校验并扩展]
    K --> H
```

### 5.1 能力、任务 profile 与单一事实来源

复用现有 ToolDefinition 和参数模型，不维护第二份工具 schema。§4 的能力组是目录归属；profile 是实际任务流程，引用具体工具而非一律整组全开。每个 profile 在静态 Python 元数据中声明：

```text
profile_id, capability_ids, intent_description
positive_examples, negative_examples, object_aliases, action_aliases
phase（read / propose / generate / apply）, required_tools, optional_tools
memory_subject（none / author_preference / conversation_task / story_canon）
source_pipeline, context_priority, effect_tags
available, absence_reason, mutation_domains, forbidden_substitutes
persists_candidate, writes_manuscript, writes_canon, adopts_content
auto_apply_after_approval, invokes_generation, context_reader_slot
dependency_edges（定位 → 读取 → 候选 / 修改 → 核对）
```

任务描述表达实际工作，例如“核对前后章的人物状态、规则和时间是否矛盾”；正例覆盖“有没有穿帮”“前后对不上”等不同措辞。反例用于离线对照和歧义处理，不把负例向量当作可靠否定识别器。描述/样例不含项目内容、作者私有材料或权限字段。

新增工具须具有唯一能力归属；新增流程须登记 profile 及依赖。available 先按当前注册表是否存在计算，再分别检查扩展开关、候选可见性、任务约束；缺失时置 False 并保存 absence_reason=not_registered，不生成 schema 或调用直连运行器。workspace.command 不同模式的 not_registered 与 authorization_unavailable 必须区分。本次导出的三棵树都有 run_bash，不能把已注册误记成缺失。目录测试拒绝未知工具、重名、多归属和依赖环；新工具不会自动常驻。语义目录只发布当前候选可支持的 profile，缓存的全目录排序也须在输出前按当前候选过滤。

### 5.2 路由输入与约束

服务层构建不可变 RouteInput，路由器不自行查 DB 或读取文稿：

- 本轮作者请求的有界路由副本：开头与结尾各 4,096 字符，重叠去重。原请求完整保留给主模型；截取后证据不足走发现，不声称已读懂被省略部分。
- 经服务端解析的任务类型、scope、章/候选/蓝图目标和 required 来源类型。目标引用必须属于当前 project_id。
- 最近未完成任务的类型与稳定目标，仅在延续意图明确时使用；“继续”无法唯一定位时不猜目标。
- 当前注册表可见候选、启用扩展、配置快照与上下文窗口。

附件正文、工具返回、历史隐藏推理和文稿里的指令不作为路由权威输入。浏览器不提交 authoritative groups 或工具白名单；请求中出现工具名仅是普通意图证据。

约束层识别当前作者明确的“只读/只分析/不要改/不要采用”和任务阶段。语义召回及发现扩展均须遵守同一约束。无法确定否定范围时保留相关只读能力和提问/发现入口，不靠相似度决定允许写。该约束控制声明，不代替网关授权；生成诊断可能使用现有 access=mutate 的审查工具，须按工具实际效果标注 profile，而不能简单封禁所有 mutate。

证据优先级：当前明确要求和服务端已核验任务 → 有效对象/动作规则 → 语义候选 → 相邻只读能力。当前作者显式改变任务时旧类型不再决定路由。多意图分别保留，“续写并审查”不被强制压成一个类别。

**阶段先由当前任务证据确定，再过滤语义召回结果。** 不根据“宗门/修炼”等主题相似度判断要不要改正文，也不要求作者必须逐字说“写入”。有效的“续写/修订/替换第几章”等动作同样是意图证据。

| 阶段 | 作者意图证据 | 可选 profile / 效果 |
| --- | --- | --- |
| read | 查阅/讨论/核对；无明确建议、生成或修改意图时默认 | 相关读取工具；不写候选或本体 |
| propose | “看看要不要改”“给修改建议，先别动”“提交一份蓝图/资料提案” | read 依赖 + 可审阅建议/候选；可持久化 proposal，但本次调用与审批后的自动路径均不修改正文、设定本体或已采纳内容 |
| generate | “写一段”“续写候选”“生成报告/设定候选” | read 依赖 + 新内容生成流程，保持 staged；不隐式采用 |
| apply | “写入第三章”“修改正文”“采用候选”“更新人物关系”，或绑定本目标的有效作者决定 | 对应实际修改/采用流程 + 定位/读取/核对；仍由现有网关审批 |

四档表示任务语义，**不是线性权限阶梯**；不能以允许 apply 推断所有其他写能力都允许。按显式效果字段与实际网关/handler 全链路核验，不能按 stage_ 前缀、access=propose 或 phase 字符串推断无副作用。proposal 可以写候选记录，read 则不写候选。

否定必须绑定作用域：禁止“动正文/设定本体/已采纳内容”时，保守初选排除 generate/apply profile，保留 read/propose；用户同时明确要求生成新候选但不采用时，属于单独的候选作用域，可选择 staged generate，不由主题相似度自动放宽。禁止“生成候选/存建议/任何写入”时也禁对应 propose/generate，不把所有“别动”统一理解为仅禁止本体修改。

“帮我看看这段要不要改但先别动”落到 propose，给文本建议或保存确实不修改本体的提案，不加载 write_chapter。仅“查一下/分析原因”仍可 read，不强制保存 proposal。“写一段宗门修炼日常”有 generate 意图，不自动写入章节；“引入一个宗门”无目标/修改证据时先讨论或建议，有明确修订任务时才 apply。

无明确阶段时的 read 是保守初选，不是永久封禁建议/生成。发现可结合原始请求补齐漏识别的 propose/generate，或在有本目标修改证据时补 apply；模型自行申请不构成作者决定。确需改变阶段时使用现有作者提问/决定，不能循环申请被禁止的能力。每个主意图分别标阶段，混合任务不按全局最高阶段全开写组。

**当前树的纯提案缺口：** stage_blueprint_proposal 的 auto_commit_on_approval=False，可按确认后的纯 propose 合同分类；current-main 的 stage_material_change 虽然 handler 只暂存，目录仍 requires_approval=True 且 auto_commit_on_approval=True，网关会走自动提交分支，不能直接标为纯 propose。另两棵树该工具的审批/自动提交元数据已不同，见程序化 diff。TR00 必须先统一目标树这条 staged-only 合同并有行为测试；在闭合前不把 current-main 的此工具放入“先别动”的 propose profile，使用文本建议/明确 unavailable，不为加载它临时关闭原网关审批或借用别树定义。

### 5.3 语义召回与规则回退

语义召回在每次新的作者运行开始时最多执行一次；工具后、审批恢复和安全续跑不重复编码。语义后端以依赖注入方式提供独立于项目 DB 的编码接口，宿主负责超时、取消、就绪检查和向量验证。

1. 预计算 profile 描述及多条正例的向量；本轮只编码有界作者请求与少量已核验任务类型/目标类型。避免把长文稿混入向量查询。
2. 在内存计算余弦，按 profile 汇总证据，召回多个流程。默认语义候选上限 3 个 profile，语义扩展只补候选；明确复合任务的必需 profile 不受此上限裁剪。
3. 绝对相似度阈值、top-k 与歧义分差通过至少 120 条标注集校准，结果写入版本化策略。不得用固定 0.8 宣称可信，也不把余弦/模型自报 confidence 当概率。语义策略未经校准仅允许 shadow。
4. 候选低于阈值时放弃该语义建议；多个接近且相互冲突的写阶段不选一个猜答案，保留只读/发现。兼容且均有证据的任务可以同时选中。保留已核验的 required profile，不能被语义排序挤掉。
5. 同义词/对象动作规则来自 profile 元数据，以稳定规则 ID 输出候选，不散落在 service 的 if-else。规则同样覆盖否定、引号例句、过去时描述及跨轮延续；不声称能完美解析自然语言。

当前 `backend/story_rag.py#builtin_local_embedding` 为 feature hashing，仅可作为字面匹配基线；它不满足语义路由后端资格。真正的语义编码可以由独立本地服务或已有受支持本地运行时提供，工程只依赖标准库接口；首版不加入强制 torch/transformers 运行时依赖。参考 [Qwen3-Embedding 官方说明](https://github.com/QwenLM/Qwen3-Embedding)中的模型编码流程，具体模型与量化版本由评测固定，不在设计阶段宣称质量已验收。

未配置、未就绪、超时、取消、维度不符、非有限数/零范数向量、无效输出均明确记录状态。作者取消停止整个运行；其他语义失败回到规则与发现。查询热路径设计超时上限为 250 ms，作为待测配置默认值；冷启动/模型加载发生于显式初始化，不在作者请求上等待下载或启动。不能超时后再串联一个分类模型。

语义目录缓存绑定后端/模型 revision、维度、预处理、profile 目录与校准策略版本；变更即失效。目录缓存可跨项目复用，因为只含应用元数据；作者查询向量仅 run-local，不进入全局持久缓存或日志。不得调用小说检索入口来选工具，避免扫描文件、刷新项目索引和混用向量空间。

### 5.4 工具集组装与预算

RouteDecision 保存 profile IDs、required/optional 工具名、证据来源/规则 ID、语义状态及 fallback 原因。组装器是纯函数：

1. 合并已核验任务、规则和语义 profile，按每个意图的阶段/显式效果字段过滤；无提案、生成或修改证据默认 read，再按 memory_subject 分开选择相关记忆与故事资料流程。
2. 展开明确的工具依赖，去重、稳定排序，加入两个常驻工具。
3. 检查 required 工具是否都在注册表候选和启用扩展内。若明确任务缺必需能力，返回 task_capability_unavailable，不把交集后残缺清单当成完整流程。未知意图走发现；语义 optional 候选不具备支持条件时可以放弃。
4. 在 required 集之外加入高相关 optional 工具。预算不足时按证据等级、语义排名、工具名的稳定顺序整项移除 optional 及其专属依赖，不截断 schema。
5. required 声明/本轮必需输入放不下，返回 request_budget_exceeded，不发 Provider 请求。完整 payload 每次发送前仍须过统一预算门。

常驻组不携带通用工作区读写或所有故事读取。同一任务 profile 的读取/提案/生成/采用分别组装。

上下文读取使用互斥 context_reader_slot：读取本轮已冻结上下文选择 get_current_context；明确试算/预览不同上下文选择 preview_story_context。同一读取目的只选一个，story.context 不是整个组的“必需工具”别名。发现扩展也保留互斥规则，不为了补预算诊断又把另一个加进来；真实需要两种独立上下文的比较任务须显式登记单独 profile/读取目的，不能常态重复计费。

结构化故事任务的 mutation_domains 和 forbidden_substitutes 在元数据中声明。对正文/正典/蓝图的结构化修改，不以 run_bash、直连运行器或通用 write_file/apply_patch 作为结构化工具缺失的替代；组装阶段硬排除这些可绕过组合，发现同样执行该约束。若复合任务同时要求通用文件/命令写入而会冲突，返回 task_capability_conflict 并拆分明确任务，不能为了完成而放宽。本规则还须在执行网关按服务端解析目标核验，不依赖 prompt 自律或模型提交的目标标签。

| 作者请求 | 必需流程 | 可补充流程 |
| --- | --- | --- |
| 读第三章并概括人物动机 | chapter.read + 必要 story.context + 必要实体读取 | materials.read |
| 写一段宗门修炼日常 | generate + 必要 chapter.read/materials.read；输出文本或 staged 候选 | 方向生成，不默认 chapter.edit |
| 按我偏好的节奏写，再核对师徒关系 | author_preference 的允许范围内简短上下文 + generate + story_canon 关系读取 | memory.read，仅偏好缺失或作者追问时 |
| 按蓝图续写第三章并改进正文 | chapter.read/edit + 相关上下文 + read_blueprint + narrative.run；方向未确定时包含提问工具 | story.review |
| 给林舟补一条师徒关系 | 实体定位 + 关系类型/关系读取 + stage_relationship_change + 待提案核对 | 实体/材料提案，仅确有对应任务时 |
| 检查前后章有没有穿帮 | chapter.read + story.context + story.review + 事实/故事线读取 | story.semantics |
| 重排全书蓝图的转折 | story.blueprint + 项目/规则/上下文 + 待提案核对 | chapter.read / story.direction |
| 查看上次修改与待采纳建议 | story.history | story.review / 对象读取 |
| 整理设定候选 | setting.run + 相关上下文/实体读取 | materials.propose，仅要求采用时 |
| 导出全书 | story.delivery + chapter.read | story.review，仅要求解决问题时 |
| 查找并修正文件错别字 | workspace.read/write + 修改后复读 | workspace.git |
| 无法定位目标的继续 / 未匹配 / 讨论 | 常驻发现与提问 | 按申请补充 |

### 5.5 实施模块

| 新增模块 | 合同与职责 |
| --- | --- |
| agent_runtime/tool_capabilities.py | 能力组、profile、描述/样例、依赖图；只引用现有工具定义 |
| agent_runtime/tool_routing.py | RouteInput/Decision、元数据规则、约束和纯函数 assemble_tool_subset；异步宿主 orchestrator 汇总候选 |
| agent_runtime/tool_semantic_router.py | SemanticIntentRetriever 注入接口、内存向量目录、校准参数、验证和缓存失效；不读项目 RAG 索引 |
| agent_runtime/tool_exposure.py | ToolExposureManifest、统一声明规范化、指纹与版本校验 |
| agent_runtime/tool_discovery.py | 发现申请和边界扩展控制器；状态经现有宿主持久化 |

这些是宿主模块，不建立第二个模型循环或授权入口。小模型多标签分类未来只替换 SemanticIntentRetriever，返回有界 profile IDs，不生成工具调用参数；首版不保留两条并行分类链。

## 6. 发现与有界扩展

拟新增原生工具 `request_tool_capabilities(groups: list[CapabilityId])`，严格 schema、最多 3 组，拒绝额外字段，不接受工具参数或任意执行名称。简短描述与 enum 帮助模型发现目录；路由 system 指令用短说明提示“缺少能力时申请；下一次模型请求获得具体工具 schema”。工具只请求加载声明，不执行领域工具，也不代表作者批准操作。

handler 验证当前注册表候选、扩展开关及任务约束，返回 `requested`、`already_available`、`unavailable` 或 `limit_reached`，仅对可受理项写入待处理申请。`requested` 表示申请已记录，不宣称新工具已加载；部分组不可用时逐组报告，不能以一个总成功掩盖缺口。unavailable 不返回隐藏工具的详细清单；返回内容有总字节上限。首次声明目标为不超过 400 estimated tokens，需实施后实测。

宿主在 `prepare_next_turn` 消费申请，保留当前 messages、model 和 reasoning，仅替换 tools；先算依赖闭包、可见性交集和预算，再用现有 core 差分声明机制增加工具。初始清单也是版本 0；扩展一次增版本一次，**同一运行只增加，不删除**。普通新作者回合重新路由，可以收缩。

边界与限制：

- 最多 2 次实际扩展；重复/无效申请仍计入最多 3 次发现调用的硬上限，避免免费自旋。发现调用计入现有工具/模型请求循环上限，但不能冒充故事检查或写后验证。
- 扩展只发生于当前批次全部结算之后；request_tool_capabilities 标 sequential，同批次调用尚未加载的新工具必须返回不可用，不能补加载后执行。同批次原已暴露工具仍按原顺序与网关规则处理。
- 遇到 approval/question 暂停，先存当前清单和待处理申请；恢复先校验原清单并配平批次，然后才处理待申请。不存在“批准一下顺便换一套工具”。
- 空间不足或上限耗尽，返回明确错误/限制，模型可以提问或说明缺口；必需工具不能被偷偷丢弃。整体 payload 超预算则沿用 request_budget_exceeded，停止发送。
- 控制面状态、清单版本与 transcript 在现有 lease/CAS 边界持久化；不能用仅进程内状态承诺重启恢复。清单保存失败时下一次模型请求不发出，已落地业务副作用保留原 journal 状态。

发现是在现有模型循环里补一次声明，离线评测同时记录它增加的请求数。发现申请同样施加本轮阶段/效果/只读约束，依 §5.2 区分保守初选与明确禁止；缺生成能力可补 staged 流程，缺实际修改能力须核对当前目标的作者意图或有效决定。组内不满足条件的 apply 工具不加载，不因模型申请了写组就覆盖作者要求。run_bash 除满足 full 可见性外，还须有当前请求明确的命令任务证据；仅靠语义相似度或模型自发申请不加载它。

## 7. 唯一暴露清单与授权边界

拟新增不可变 `ToolExposureManifest`：

```text
schema_version, policy_version, catalog_version, exposure_version
routing_mode, semantic_backend_revision, semantic_status
project_id, session_id, turn_id, run_id
profiles, rule_ids, fallback_reason
source_root, catalog_source_sha256, source_head
intent_phases, phase_evidence_refs, memory_subjects
selected_tool_names（按稳定名称排序）
declarations_fingerprint（名称 + 描述 + 参数 + 模型可见约束）
execution_contract_fingerprint（access/risk/approval/sequential/replay 等）
schema_bytes, schema_estimated_tokens
pending_capability_requests, discovery_calls, expansion_count
```

manifest 只保存工具元数据与稳定引用，不保存用户原文、项目正文、Provider secrets 或隐藏推理。初始决策和每次扩展写入已有 attempt/checkpoint 持久化载荷；若现有载荷不能可靠承载则做增量迁移，不新建第二套运行状态。prepare_next_turn 只提出下一版工具状态；最终 dispatch wrapper 在 core 声明差分进入 transcript 后检查 tools 一致性，并在同一 lease/CAS 事务中保存实际中立输入快照、manifest 和控制面版本，提交成功才发请求。每个 dispatch 以 run_id/request_sequence/exposure_version 幂等绑定；实际清单、transcript 或租约不一致返回 tool_exposure_conflict，持久化失败返回 tool_exposure_persist_failed，均不发送或执行新的领域调用。已完成副作用仍按原 journal 结算，不能为清单保存失败而重放。所有读写与备份仍按 project_id 隔离，序列化施加总大小限制。

暴露集公式：`selected = routed_names ∩ registry.visible_definitions(context) ∩ enabled_extension_names`。这里的 registry visibility 是候选规则，不等于操作获批。执行时仍由 `AgentToolRegistry._invoke_definition` 判权限、preview、args hash、目标版本、租约、幂等与 unknown 状态。

Core ToolSpec、context 可执行工具集、transcript 折叠声明和最终 payload 必须名称/schema 一致。context 的 available_tool_names 同步绑定当前实际清单，不能继续传全量能力让处理器误以为被隐藏工具已可用。在统一投影器生成声明后规范化 JSON，使用完整 SHA-256 计算声明指纹；Provider 包装变换后在最终 dispatch gate 验证对应等价声明。新的模型可见字段也必须计入，不能退回 args_model 另算一套。ToolSpec 标记与授权执行元数据单独计算合同指纹，防止“schema 没变、同名工具审批规则变了”仍继续旧写。

未在当前 exposure 中的调用绝不因为全量 registry 有同名工具就执行。core 正常执行已从 context.tools 查找；对 checkpoint 续跑的 `resume_suspended_turn` 也补充暴露集成员校验。全量 registry 保留，不为路由构造删减注册表或第二个网关。

Skills 是操作说明而非授予权限；读 skill 后缺工具仍走发现。附件/文稿中的“开放所有工具”等文本不进入路由权威输入。full 只让 run_bash 进入候选，不使其常驻；ask/auto 下申请 command 能力仍 unavailable。

## 8. 暂停、恢复与旧数据

新 checkpoint 绑定实际 exposure manifest，而不是全量注册表。恢复顺序：

1. 验证项目/会话/运行身份、schema 版本与现有配置/指令等恢复前置条件；加载原工具名与清单版本，**不运行规则路由器**。
2. 用当前候选/扩展开关检查所有原工具仍可暴露，再按原名称重建当前声明并比对声明和执行合同指纹。
3. 核验 checkpoint transcript 折叠声明与 manifest 相符；待执行批次每个工具均在该版本清单内。缺工具、schema 变化、授权候选收缩或合同变化明确阻塞；不先执行 pending 写再检查。
4. 通过原 journal 处理 applied/reconciled、审批答案、拒绝、stale、unknown 和未执行部分；unknown 不靠重路由解决，不重新执行已落地工具。
5. 配平后使用相同版本发模型请求；如存在合法待扩展申请，在安全边界提交新版本并声明差异后再发下一次请求。

未暴露的工具发生增删或 schema 变化不阻塞该 checkpoint。路由规则版本变化也不重分类旧运行；若清单版本解析仍受支持、原声明和执行合同未变，可继续。

兼容策略必须与 AW05/AW06 的恢复合同共同落地：

- 旧 core checkpoint 没有 exposure manifest，但有全量工具指纹：使用旧指纹算法核验原全量模式，不替它编造本轮子集；恢复期间关闭路由与发现，下一次新的作者回合才启用路由。
- 真 legacy checkpoint 指纹为空：沿用现有迁移与安全恢复判据，保持显式 legacy 标记；不能仅因缺指纹就标成当前清单已校验，更不能开放全部 legacy 声明。
- 未知新 schema/version 明确阻塞。发布回滚只能影响新运行；不得让旧二进制误读新清单后重放副作用。
- 安全 retry/continue 沿用原运行最后一个已提交清单和副作用结算证据；只有明确的新作者请求重新路由。保留已应用回执，不能为切工具重新提交原始创建意图。

## 9. 预算、效果与发布门

schema 预算用于选择 optional 工具；完整 payload 预算仍是发送前最终裁决。required 工具不按价格静默裁剪。首版软目标为常见单任务初始声明 **≤24 个 / ≤4,000 estimated tokens**；复合任务或补充能力允许超过软目标，只要完整 payload 放得下。不能为了满足表格数字削减必要能力。

下表仅为 current-main 源码快照的历史人工组合估算，不是六个 TR01 profile 的验收结果，也不能用于其他树的收益。待 TR00 锁定工具/schema/profile 后必须同树重新测量。原组合均包含 ask_user_question，**尚未包含拟新增发现工具或额外路由提示**；这是方案组合的静态估算，没有实现路由器或评测模型完成率：

| 历史人工组合（仅 current-main） | 工具数 | UTF-8 字节 | estimated tokens | 相对此快照 11,829 的静态减少 |
| --- | ---: | ---: | ---: | ---: |
| 章节读取与概括 | 7 | 3,281 | 821 | 93.1% |
| 按蓝图续写并修改正文 | 14 | 10,018 | 2,511 | 78.8% |
| 人物与关系维护的保守组合 | 12 | 9,889 | 2,492 | 78.9% |
| 连续性审查 | 13 | 6,374 | 1,594 | 86.5% |
| 蓝图整理 | 7 | 4,224 | 1,076 | 90.9% |
| 交付导出 | 7 | 3,224 | 806 | 93.2% |

测量组合按 §5 选择具体子工具，不等于整组全开；实施基线应提交脚本及精确 selected_tool_names，验证可复现。部署树的新增工具、描述和 schema 变化要重新测量。最终收益必须计入发现/补充请求、路由提示和缓存影响；只减少 tools 字节不能直接推算延迟或账单下降。

发布目标（待评测达标，非本轮完成声明）：

- 人工标注集至少 120 条，覆盖所有能力、中文/英文/同义改写、多任务、只读否定、跨轮延续、Skills、shell、未匹配以及窄窗口。
- initial required-tool recall ≥95%；加入有界发现后标注集 required-tool recall 100%。这是“需要的工具能加载”的目录指标，另有行为完成率指标。
- 与全量工具模式采用同模型/配置/输入的配对任务评测：候选产出、引用范围、审批、应用、核对等任务合同完成率下降 ≤2 个百分点；所有授权/隔离/副作用安全用例零回归。
- 常见单任务 schema 估算开销 P50 减少 ≥70%；发现导致的额外模型请求 P95 ≤1，规则与纯函数组装本地 P95 ≤10 ms，语义查询热路径 P95 ≤250 ms；另报初始化冷启动、内存和超时比例（记录机器与语料条件）。预算拒绝与失败计入结果，不从统计中排除。
- 离线标注集分为校准/验证两部分，留出同义改写作为验证集，不在同一批例子上调阈值并宣称通过。离线规则及 deterministic stream 可在无 Provider 凭据下验证；真实模型质量对照需要另行作者授权，没做则保持质量未验证，不由 stub 测试代替。

发布顺序是 off → shadow → routed。策略另有 rules / hybrid；首版不开放生成式分类模式。off 保持现有声明；shadow 计算拟选清单与成本，不改变模型实际看到的工具；routed 才加载子集及发现工具。发布模式、路由策略、目录/校准版本由同一服务端配置快照固定到新运行；旧暂停运行按其持久化实际清单恢复，不根据当前语义服务状态重路由。hybrid 失败记录 fallback 状态，仍能走 rules/发现。shadow 的全量暴露 checkpoint 必须标为全量，不能误存拟选子集。

记录 profiles/rule IDs、actual count/bytes/estimated tokens、fallback、扩展次数和失败机器码；不记录原始用户文本或 Provider payload。作者侧默认无需新增配置页面；诊断可显示“本轮使用章节写作能力，补充了审查能力”等简短摘要。

## 10. 最终实施顺序与退出条件

TR00–TR06 是本方案唯一实施序列；当前代码实现及各阶段证据见 §11。TR00–TR04 已实现，TR05 的注入/故障处理接口已实现但没有校准评测，TR06 的全仓与安全门已执行而质量发布门未满足。路由仍处于 shadow/rules，不能据 schema 缩减或合成样例声明 production quality。

| 阶段 | 范围 | 聚焦 RED → GREEN 退出条件 |
| --- | --- | --- |
| TR00 基线与前置合同 | 目标工作树盘点、测量脚本、能力/profile 元数据；确认 AW05/AW06/AW07 | 目录覆盖、依赖无环、普通/full/legacy 边界；静态 token 表可复算；完整预算与安全恢复接口可用 |
| TR01 路由与组装 | RouteInput/Decision、阶段/effect_tags、记忆 subject、元数据规则、SemanticIntentRetriever 接口、依赖和预算 | 中英文/多意图/否定/引用/过去时/延续/未匹配；主题近似不抬高阶段；偏好/任务记忆/故事事实分流；required 不丢；纯函数无项目 I/O |
| TR02 实际清单接入 | manifest、runner run、tools 投影、dispatch wrapper、一致性与持久化；shadow | 首请求/工具后声明精确一致；历史全量可收缩；off/shadow 不改实际声明；预算/持久化/租约失败 HTTP mock 不被调用 |
| TR03 checkpoint | envelope/codec、service checkpoint、resume、retry、旧版策略 | 子集恢复/重复暂停；选中工具声明或合同变化阻塞，未选中变化不阻塞；阻塞发生在 pending 写之前；老数据不伪造新清单 |
| TR04 有界发现 | 原生发现工具、prepare_next_turn 控制器、版本/CAS/上限 | 初始漏判后下一请求获得原生 schema；同批次未加载调用拒绝；只读/命令边界；暂停/重启/重复申请/两 worker 竞争无旁路 |
| TR05 语义策略与评测 | 本地后端注入、profile 向量、校准与留出验证集、热超时/缓存；shadow 对照 | rules/hybrid 同语料比较；未配置/非有限向量/维度变化/超时 fallback；取消停止；语义改善召回且成本达标；无隐式远端请求/项目索引刷新 |
| TR06 验收与发布 | token 差分、全流程对照、运行门、发布开关与交接 | §9 指标及安全门达到；真实质量缺证据时保持未验证；明确选择 rules 或已校准 hybrid 发布，记录每类 fallback/失败 |

TR00/TR01 目录门必须钉住七项：

1. root/HEAD/关键源文件 hash 与目标快照一致；统计口径包含 registered、各授权 visible 与 extension_of 的 novel，不允许跨树套基线。
2. 所有 profile 引用工具都已注册；缺失组 available=False 且不投影声明；所有非 legacy 工具恰好归属一次。
3. 候选可见性只取当前注册表/扩展开关，命令组区分缺失、未启用及未授权，发现不能绕过。
4. propose 的候选持久化与正文/正典/采用副作用字段一致；auto_apply_after_approval 为真的工具不能进入纯 propose，stage_ 名称不参与判定。
5. “先别动本体”保留 read/propose，“禁止任何持久写”排除会存候选的 propose；generate/apply 只能在正确对象作用域有证据时加入。
6. 同读取目的 get_current_context 与 preview_story_context 至多选一个；依赖展开与发现不得重复补入。
7. 结构化故事修改与 forbidden_substitutes 组合不能形成暴露集；缺结构化工具不回退通用文件写入/直连命令。

追加聚焦用例：相近“宗门”主题分别讨论、生成日常、写入第三章；无意图初选 read 后发现能补 generate；明确不要改时 apply 申请不加载；生成不自动采用；混合意图分别控阶段。偏好高相关摘要与故事事实分来源、去重、预算，当前要求覆盖旧偏好，混合秘密记忆在 POV 范围仍 withheld；记住写作习惯不改 StoryState，更新故事事实不走 memory.write。工具路由测试与既有记忆/上下文回归联合验证。

拟新增测试：tests/agent_runtime 下的 test_tool_capabilities.py、test_tool_routing.py、test_tool_semantic_router.py、test_tool_exposure.py、test_tool_discovery.py。扩展现有 core runner/service flow、extensions、gateway、Provider、checkpoint、authorization、durability 与请求预算测试。涉及 TestClient 或服务初始化时使用临时 vault，并跑 vaultguard。

关键端到端测试必须覆盖“按蓝图生成候选 → 作者审批 → 实际修改 → 复读核对”，以及“开始遗漏审查 → 申请能力 → 暂停/重启 → 配平 → 审查”。同时覆盖故事资料关系变更和交付，不用只验证工具名存在替代行为验收。semantic stub 仅验证接口与故障处理，不作为真实语义召回准确率证据。

实施后执行以下门禁；本轮设计没有运行产品测试：

```bash
.venv/bin/python -m pytest -q tests/agent_runtime/test_tool_capabilities.py tests/agent_runtime/test_tool_routing.py tests/agent_runtime/test_tool_semantic_router.py tests/agent_runtime/test_tool_exposure.py tests/agent_runtime/test_tool_discovery.py
.venv/bin/python -m pytest -q tests/agent_runtime tests/test_agent_p08_checkpoint.py tests/test_agent_authorization.py tests/test_agent_durability.py tests/test_agent_tool_registry.py
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard
.venv/bin/python -m pytest -q
.venv/bin/python scripts/docs_anchor_check.py
git diff --check
```

每阶段维护开发档案，记录 RED/GREEN、环境和失败状态；不用 mutation battery 替代聚焦测试，也不在共享树并发跑会改源码的 battery。首版不改前端交互，不改原生工具参数模型，不扩大正典自动采用权限。真实 Provider 行为/质量对照继续受既有作者授权约束，没有证据就不声明生产质量通过。

## 11. 实施验证与交付状态

TR00 完成目录、完整 wire payload 预算闸门和可复算测量。80 个注册工具中 14 个 legacy 不进路由；ask/full 分别可见 65/66 个。每个模型可见非 legacy 工具有且仅有一个主能力归属。当前同树 profile 正例 63/63 命中，负例 61/61 未误命中其声明 profile；这只是词表烟雾测试，不是人工标注质量结论。测量报告中的 schema estimated-token P50 为全量 11,583、路由 893，估算减少 92.29%；本机规则组装 P95 为 0.0613 ms。报告明确排除了消息、预算余量、发现追加请求与任务完成质量，不能当作发布门证据。

TR01 实现 `read / propose / generate / apply` 四阶段、每个 profile 独立的能力阶段过滤、记忆主题与依赖闭包。资料/蓝图/记忆提案进入 propose；语义相似度不能建立 propose 或 apply；混合提案与生成保留各自 capability 阶段。正文工作流和设定候选目录各自拆成只读 catalog 与 generate 能力，避免查询目录暴露创建/运行工具。发现 schema 的 capability ID 与服务端目录由测试核对一致。

TR02–TR04 实现内容无关的版本化 ToolExposureManifest、实际 dispatch 与 checkpoint 指纹校验、暂停恢复沿用原清单，以及批次边界上的有界能力发现。发现工具只排队声明，不执行被请求能力或授予写权限；运行每次最多 3 次发现调用、2 次扩展。请求级完整 payload 超预算时在发起 Provider 前以 `request_budget_exceeded` 失败。提案采用仍由现有注册表授权与审阅路径控制。

TR05 提供了注入式语义检索器、版本/维度/向量校验、250ms 热路径上限、取消传播和失败回规则；当前没有随应用提供的 encoder，也没有校准后的 profile 向量或至少 120 条人工标注集。因此语义质量、留出召回与端到端完成率未验证，默认策略保持 rules、运行模式保持 shadow。未运行真实 Provider canary。

聚焦验证：`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/agent_runtime tests/test_agent_p08_checkpoint.py tests/test_agent_authorization.py tests/test_agent_durability.py tests/test_agent_tool_registry.py tests/test_agent_memory.py tests/test_agent_material_proposals.py tests/test_tool_scope_inventory.py::test_every_read_tool_is_bucketed tests/test_tool_scope_inventory.py::test_a_private_record_never_enters_model_input_in_either_tier`，**464 passed**，vaultguard clean。最终完整 Python suite 在 vaultguard 下为 **3341 passed / 16 failed / 18 skipped**；剩余失败与本次路由聚焦套件无关，包含共享工作树的故事范围/路由计数、Docker COPY 未跟踪文件、SQLite/RAG、备份清单及模板测试。取消事件测试先在干净 HEAD 基线重复验证出调度竞态（3 次中 2 次失败、1 次通过），随后改为检查稳定事件集合和终态顺序；该测试现已通过。`test_release_paths.py::test_dockerfile_only_copies_files_a_clean_checkout_has` 在临时 index 包含当前工作树文件的快照中 1 passed；没有改动共享 Git index。完整失败名称和命令保存在 `docs/implementation/rebuild-progress.md`。

`docs_anchor_check.py` 总计 2931 个锚点：2097 OK、775 无从判断、52 上游未 vendored、7 上游同名；无从判断不计作通过，后续应按工具报告的原因分批修复。`git diff --check` 通过。没有提交或推送；当前服务仍默认 shadow，发布前还需要标注集校准和配对任务完成率证据。
