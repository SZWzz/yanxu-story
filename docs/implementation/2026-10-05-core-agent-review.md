# 核心 Agent 写入能力与实现评审

日期：2026-10-05。评审对象：当前工作树，HEAD `034173f83beb92c7518d2d7148afc4965a444ebb`。

## 1. 结论

**基础写入链路可运行，但目前不能把 Agent 视为可靠的资料和文稿写入入口。**

生产工具注册表、唯一 core 模型循环、宿主持久化和作者审批均有实际接线。在临时项目中，创建基础人物资料并保存草稿、等待作者批准后修改已登记章节，这两条完整生产链路都成功了。问题集中在资料来源协调、审批期间的并发编辑、写入后的失败重试，以及异常完成和恢复语义。

本次新增 11 个诊断用例：2 个正常路径通过，9 个正确性断言失败，对应下面 8 项已复现缺陷。失败不是新增产品实现的验收结果，也不应通过放宽断言变绿；它们是当前实现不满足预期行为的证据。

当前可使用的基础能力与作者资料界面的完整能力有差距。`stage_entity_change` 能操作名称、简介、别名等通用实体字段，但尚未提供完整的类型档案、自定义属性和类型管理工具契约。将这些信息塞进 `metadata`，不能等同于写入详情页正在使用的独立档案存储。

## 2. 评审范围与证据边界

- 阅读实际 `backend/` 的生产路径，先使用 CodeGraph；索引不能返回的符号再定向读取。没有把 `.scratch` 中的历史副本当成生产实现。
- 覆盖模型循环、Provider 适配、工具 schema/注册/授权/操作日志、资料候选提交、文件与章节写入、草稿候选应用、会话恢复和相关前端状态接线。
- 所有新增写入测试仅使用 pytest 临时 vault 和临时 Markdown 目录，运行 `vaultguard`。没有读取或修改真实故事库，没有调用真实 Provider，没有重启运行中的服务。
- 未修改产品运行时、产品回归测试、DeepSeek 的计划或共享开发记录；仅生成独立报告和评审临时证据。
- DeepSeek 同期实施资料功能。本报告不代表其专项的最终验收。复现窗口中，后端文件摘要由 217 个增长至 220 个：既有文件仅 `backend/main.py` 变化，新增 `story_materials` 路由和两个资料列表模块；本报告所引用的 Agent、Review、文稿与来源协调代码摘要未变。较早的回归矩阵没有全程冻结整个工作树，不能宣称为不可变构建的全量验收。

## 3. 能力与生产接线

生产路径为：前端提交 → `AgentService` 持久化 turn/attempt/context → `CoreHarness` → `backend/agent_core/agent_loop.py` → 工具注册表授权与操作日志 → 领域写入 → 持久化事件/结果 → 前端展示。

| 作者需求 | 当前实现 | 本次证据与限制 |
| --- | --- | --- |
| 创建人物、地点等基础资料 | 类型实体通过 `stage_entity_change` 进入 typed proposal，授权后调用 Review 提交 | 人物创建、SQLite 记录和 Story Commit 已通过生产循环验证；地点等复用通用实体路径，未逐种类型做完整新增验证 |
| 修改简介、别名等基础字段 | `stage_entity_change` update/delete | 有实际写入；来源同步和旧审批存在 F01/F03 |
| 写入人物/地点的完整专属档案 | 当前工具 schema 只包含基础字段和 `metadata` | 缺少明确的档案读写契约，见 C01 |
| 保存新的 Markdown 草稿 | `write_file` / `apply_patch` → `DocumentService` | 真实草稿文件写入通过；普通聊天回复本身不等于已保存草稿 |
| 修改已登记章节正文 | `write_chapter` → `ChapterDocumentAdapter` → 文稿提交和 Story Commit | ask 模式先保持原文，批准后正文和章节 revision 更新通过；并发文件编辑存在 F03 |
| 续写、选区改写等工作流 | 宿主生成持久化 artifact，作者再预览/应用 | 应用路径有版本/指纹检查；候选内容在应用前保持 staged，但截断结果错误地可应用，见 F05 |
| 创建/调整/归档章节 | 可见工具 `manage_chapter`；旧 `stage_chapter_change` 并非主要可见入口 | 工具确实存在，归档和省略正文的新建存在 F07/F08 |
| 关系、事实、线索变更 | 各自 typed proposal/Review 路径 | 本次回归覆盖，未对每个领域新增完整生产循环用例 |
| 自定义类型、自定义属性 | 当前正在进行作者资料专项；核心工具尚无完整配套契约 | 不能根据前端新增能力直接声称 Agent 已支持 |

**审批语义需要按生产网关理解。** typed proposal 的直接 handler 会创建候选，但生产注册表具有 `auto_commit_on_approval` 行为；作者批准工具调用后，网关会提交该候选。不能把 handler 单测中的“仍 pending”解释成生产环境还必然需要第二次提交审批。ask 模式等待明确批准；auto 模式使用作者预先授予的会话授权，本次正常路径测试分别覆盖了二者。

主要入口：`backend/agent_service.py#AgentService`、`backend/agent_runtime/runner.py#CoreHarness`、`backend/agent_tools.py#AgentToolRegistry`、`backend/agent_tools.py#build_story_tool_registry`、`backend/agent_store.py#finalize_success`。

## 4. 已复现问题

### F01 · P1 · Agent 资料提交没有同步作者规则文档，后续同步会回滚资料

**触发条件：** 原有角色同时存在 SQLite 记录与 `人物.md` 作者条目。Agent 获得授权，把简介从“旧简介”改为“作者批准的新简介”。

**实际结果：** SQLite 和 Story Commit 先成功，但 `人物.md` 保留旧值。随后运行正常的规则文档同步，SQLite 简介重新变成“旧简介”。作者已经批准的修改被旧来源覆盖。

**原因：** Review 的实体执行直接调用 `store.create_entity/update_entity/delete_entity`。HTTP 资料入口已有 Markdown/来源协调路径，Agent 的 typed proposal 没有复用它。规则同步仍把带有稳定实体标记的旧条目投影回数据库。

证据：`backend/story_review.py#_apply_proposal`、`backend/story_record_markdown.py#sync_story_record`、`backend/story_record_markdown.py#sync_story_rule_documents`。对照入口位于 `backend/http/routers/story_records.py`。

复现：`test_agent_entity_update_survives_rules_resync`。数据库提交后的新值已先行断言成功，最终失败发生在再次同步后。

**修复与验收：** 让 Agent 与作者页面使用相同的资料协调协议，覆盖数据库、规则文档、稳定来源标记、专属档案和提交记录。验收至少包含“授权更新 → 来源文档一致 → 重复同步仍为新值”，并覆盖失败恢复。不能通过关闭规则同步来掩盖两套数据分歧。本次未证明所有删除场景都会重新创建实体，不作此扩张结论。

### F02 · P1 · Agent 写规则文档后，结构化资料仍保留旧值

**触发条件：** 作者授权 `write_file` 修改已存在的 `人物.md`，将简介改为新值。

**实际结果：** 文件正确保存，但 SQLite 的人物简介仍为旧值。资料页面和结构化工具随后读到旧资料，文件和资料库已经分歧。

**原因：** Agent 文件工具只走 `DocumentService.save_path`。HTTP 保存文档入口还会调用 `sync_saved_story_rule_document`，Agent 未接这一步；`DocumentService` 自身也不会自动完成规则条目的解析和来源协调。

证据：`backend/agent_tool_files.py#write_file`、`backend/agent_tool_files.py#apply_patch`、`backend/http/routers/documents.py#sync_saved_story_rule_document`。本次动态复现为 `write_file`；`apply_patch` 的缺口由同类生产保存路径确认，未另做动态用例。

复现：`test_agent_rule_file_write_updates_structured_state`，先确认文件为新值，再检查数据库，后者失败。

**修复与验收：** 明确规则文档写入与普通草稿写入的领域差异；规则文件必须进入来源协调并有可核对的完成状态。无法同步或遇到歧义时应报告明确状态，保持已有身份和作者内容，不能只返回“文件写入成功”就宣称资料已更新。

### F03 · P1 · 旧审批可以覆盖作者后来修改的资料或章节

存在两种已复现路径：

1. **资料：** 基于简介 A 生成修改 B 的审批预览；作者通过正常存储更新为 C；批准旧预览。模型未传可选 `expected_revision_id` 时，执行阶段重读 C 作为新的 proposal `before`，随后将 C 覆盖成 B。
2. **章节：** 基于正文 A 和章节 revision 生成修改 B 的审批预览；外部编辑器把文件改成 C，数据库 revision 尚未推进；批准旧预览。章节 revision 检查通过，正文 C 被覆盖成 B。

**原因：** 授权预览冻结了调用参数，但没有把所有目标的审批基线强制传入执行。资料 schema 的 revision 可省略。网关把审批 `before_hash` 注入 `write_file/apply_patch/manage_skill`，没有对 `write_chapter` 做相同绑定；章节 adapter 执行时使用刚读取的文件内容构造指纹，只能检查执行期间的竞争，无法保护审批之后、执行之前的作者修改。

证据：`backend/agent_tool_schemas.py#StageEntityChangeArgs`、`backend/agent_tool_proposals.py#_stage_entity_change`、`backend/story_review.py#_preflight_entity_proposal`、`backend/agent_tools.py#_preview_write_chapter`、`backend/agent_tools.py#_write_chapter`、`backend/story_documents.py#ChapterDocumentAdapter`。

复现：`test_stale_entity_approval_does_not_overwrite_manual_edit`、`test_stale_chapter_approval_does_not_overwrite_external_editor`。二者均通过真实生产网关执行已匹配参数 hash 的旧预览，实际结果都是 B。

**修复与验收：** 审批必须绑定当时的实体 revision/updated_at、目标身份和文件内容指纹。执行时做 CAS，不依赖模型记得提供 revision；检测冲突后保留 C，重新生成 diff 并请求新的授权。不能在执行时自动刷新基线继续使用旧批准。

### F04 · P1 · 已成功写入后模型失败，重试会重复创建资料

**触发条件：** 首次 turn 的 `stage_entity_change(create)` 已成功落库，下一次模型调用返回 ERROR。作者点击重试，模型再次生成相同创建意图，但 tool call id 不同。

**实际结果：** 首次运行失败但已有一个实体；重试成功后出现两个同名实体。作者一次任务的重试产生了第二次实际副作用。

**原因：** retry 阻止 `reconciled applied` 和未知结果的变更，但没有覆盖正常记录为 `applied` 的操作。operation identity 包含 tool call id，新调用得到新身份；失败终结路径没有像成功路径一样保存可供继续执行的完整已完成工具历史，重试可能从原请求再次开始。

证据：`backend/agent_service_resume.py#retry`、`backend/agent_store_attempts.py#create_retry_attempt`、`backend/agent_store.py#finalize_terminal`、`backend/agent_tools.py#AgentToolRegistry`。

复现：`test_retry_does_not_repeat_an_already_applied_entity_create`。使用真实 AgentService/core/注册表，注入“创建后模型失败”的确定性流；最终 `len(entities) == 2`。

**修复与验收：** 保留失败前已确认的操作回执与 transcript，让继续执行从已完成写入之后恢复；不能把新 tool call id 视为同一意图安全重试的依据。对于无法安全恢复的已应用操作，要求明确的新请求而不是盲目重放。验收包括 write→Provider error→retry、write→cancel→retry、已应用/未知/已协调结果的区分。

### F05 · P1 · 长度截断被标成成功，半篇正文成为可应用候选

**触发条件：** 续写工作流的 Provider 返回一段正文，停止原因明确是 `StopReason.LENGTH`。

**实际结果：** turn 为 `succeeded`；产物是 `chapter_continuation`，`status=staged`、`incomplete=False`、`applicable=True`。尚未写完的正文被当成完整候选。

**原因：** Provider 能识别 LENGTH，但 runtime 的终止分类只将 ERROR/ABORTED 作为异常；`CoreHarness._finish` 仍返回 completed。宿主结算在缺少正常最终正文时回退到累积的流文本，并完成 success 与候选创建，丢失截断语义。

证据：`backend/agent_runtime/runner.py#_terminal`、`backend/agent_runtime/runner.py#_finish`、`backend/agent_service_settlement.py#_settle_run_result`。

复现：`test_provider_length_output_is_not_a_complete_success`，通过真实宿主工作流与产物 API 读取上述四个字段。

**修复与验收：** 将明确停止原因传递到宿主状态和 artifact。截断文本可以保留供作者查阅/续写，但不能默认标为完整、可应用的成功候选。覆盖 LENGTH、正常 STOP、ERROR、ABORTED 以及有部分文本的各状态；不应把所有非空文本视为成功。

### F06 · P1 · 快速重启时尚未过期的运行租约，后来过期也不会再恢复

**触发条件：** 旧服务崩溃，turn/attempt 处于 running，租约仍有效。新 AgentService 第一次访问该项目，启动恢复跳过这笔尚未过期的任务；租约随后过期。

**实际结果：** 再读取 timeline，turn 仍为 running。retry 只接受终态，这笔任务不能普通重试；同一会话的排队任务也可能受其影响。

**原因：** `_store` 只对每个项目执行一次 `recover_incomplete_turns`，并记入 `_recovered_projects`。该函数只回收已经过期的租约，之后没有相应的定期回收或再次检查路径。

证据：`backend/agent_service.py#_store`、`backend/agent_store.py#recover_incomplete_turns`、`backend/agent_service_resume.py#retry`。

复现：`test_restart_rechecks_a_lease_that_expires_after_startup`。在临时库中先模拟有效租约和新服务启动，再将该临时租约置为过去，检查后续 timeline。这里直接控制测试时钟条件，未修改真实任务或租约。

**修复与验收：** 提供受 lease/CAS 保护的周期回收或访问时再检查，分别覆盖“启动时已过期”和“启动后才过期”。先协调已落地操作再决定未知/失败状态，不应简单把活跃 worker 的任务强制结束。

### F07 · P2 · `manage_chapter` 声明支持 archive，审批后却被拒绝

schema 支持 `action='archive'`，handler 生成 `status='archived'` 的 chapter_update proposal，同时保留 action archive。但 Review preflight 只接受 create/update，因此批准后报 `unsupported chapter action: archive`。

证据：`backend/agent_tool_schemas.py#StageChapterChangeArgs`、`backend/agent_tool_proposals.py#_stage_chapter_change`、`backend/story_review.py#_preflight_chapter_proposal`。

复现：`test_manage_chapter_archive_matches_exposed_schema`。修复应统一 schema、预览、proposal action 与执行契约；验收必须经过生产网关和授权，而不能只测 handler 的候选生成。

### F08 · P2 · `manage_chapter` 新建允许省略 content，但新文件无法创建

对不存在的新章路径，仅传 action/create、note_path 和 title，参数校验、预览及候选创建均接受。执行进入章节 adapter 后，`content=None` 被拒绝为 `content must be a string`。

证据：`backend/agent_tool_schemas.py#StageChapterChangeArgs`、`backend/agent_tool_proposals.py#_stage_chapter_change`、`backend/story_documents.py#ChapterDocumentAdapter`。

复现：`test_manage_chapter_create_accepts_omitted_optional_content`。应明确“创建空章节”“登记已有文件”“提供新正文”三种契约：允许空章时传入空字符串；需要正文时应在 schema/预览阶段给出明确要求。不能在批准后才发现 schema 接受的最小参数无法执行。

## 5. 实现评审与能力缺口

### 已有架构值得保留的部分

- 单一 core 模型循环，Provider 和工具执行通过中立接口适配，宿主承接项目、授权与持久化；无需为资料专项另建模型运行时。
- turn/attempt、checkpoint、interaction、lease 和 operation journal 具有持久化结构。成功终结把结果、历史、用量、候选和事件放入协调路径，已有恢复和失败窗口专项测试。
- 结构化 schema、工具暴露过滤和 scope 控制确实参与生产流程；ask 模式的实际暂停/恢复已验证。当前回归未给出新的跨项目或 POV 泄露证据，但一个旧 scope 测试在夹具前置断言处失败，不能把该用例算作通过。
- 草稿候选保持 staged，应用路径有预览、目标版本/指纹与操作记录。它与直接授予写入权限的文件工具是两种不同作者动作，界面应准确表达二者。

### C01 · 基础实体工具尚不足以操作完整作者资料

`backend/agent_tool_schemas.py#StageEntityChangeArgs` 只有 kind/name/summary/aliases/status/metadata 与并发字段。`backend/agent_tool_story_reads.py#_get_story_entity` 返回基础 entity；独立类型档案由另外的 profile repository 存储。当前 typed proposal 执行没有完整 profile/custom attribute/type-definition 契约。

因此，人物的性格外貌、地点的环境与出入条件、组织的目标结构，以及正在实施的自定义字段，不能仅凭“实体创建成功”认定 Agent 已写入作者界面。`metadata` 可以保存通用扩展值，但它不是这些专属档案接口的替代品。

建议在作者资料数据模型稳定后，提供统一的资料详情读取和变更工具：以稳定 type/field/record ID 表达类型与字段；变更包含基础字段、档案和自定义值的预览及 revision。复用作者页面的领域协调服务。UI 标签重命名不应改变底层身份，模型也不应靠猜字段名写资料。

### 主要结构问题

目前最需要收敛的是**同一写入规则在 HTTP、Agent、Review、Document adapter 中分别实现**。F01/F02 是同步协议分叉，F03 是审批基线分叉，F07/F08 是 schema 与执行动作分叉。扩大工具数量或修改提示词不会解决这些问题。

AgentService/AgentStore 承担大量宿主职责，局部结果到最终状态的转换也有重复逻辑。建议先修复可复现行为，再按资料协调、文稿提交、操作恢复、候选结算等边界提取服务；不建议在 DeepSeek 资料专项进行中整体改写这两个大文件。

## 6. 修复次序与验收要求

1. **保护作者数据：** F03 的审批基线 CAS；F01/F02 的双向来源协调。先补上述失败场景的正式回归，再接统一领域入口。
2. **保证副作用可恢复：** F04 保留已应用工具结果并安全恢复；F06 覆盖启动后租约过期。
3. **保证完成状态诚实：** F05 的 finish reason/partial artifact 契约；F07/F08 的章节 schema 与执行契约一致。
4. **再扩展资料能力：** C01 完整类型档案、自定义类型/属性读写，与作者资料专项按稳定接口衔接。

每个修复按仓库要求先写 focused failing test，再做最小变更。资料类至少覆盖来源往返、稳定身份、作者编辑竞争、操作幂等、项目隔离和失败恢复；文稿类覆盖审批后的外部文件修改、登记章节/普通草稿差异和 incomplete 产物。各 focused 门通过后再跑完整 Python、前端 typecheck/build/test 和临时 vault 浏览器门。涉及启动或 TestClient 时加 `vaultguard`。

真实 Provider canary 仍需作者明确授权；确定性测试不能替代真实模型的工具选择质量、格式兼容性和长文输出验证。

## 7. 本次执行结果与复现入口

| 验证 | 当前结果 | 解释 |
| --- | --- | --- |
| core/runtime、授权、能力集成、artifact apply、workflow、durability、history/scope 相关 Python 矩阵 | 427 passed / 1 failed | 单个失败为旧夹具的规则文档数断言 `5 == 4`，既有基线也已记录，不是本次发现的新泄露 |
| `tests/agent_runtime/test_provider_openai_compat.py` | 60 passed | 本地确定性 Provider 协议测试，无真实服务调用 |
| Timeline、agent service/state 前端测试 | 122 passed / 3 files | 未运行 build 或浏览器，避免覆盖同期前端产物 |
| 新增生产路径临时诊断 | 2 passed / 9 failed | 2 个正常能力证明 + 9 个缺陷复现，预期行为断言真实失败 |
| vaultguard | clean | Python 测试未触碰 `data/.storyide` |

旧失败的独立来源：`docs/implementation/author-materials-baseline.md` 的 E4 前置断言漂移记录。该测试在检查 POV 断言之前就失败，所以既不能据此报告已发现泄露，也不能声称这一整项 scope 验收已通过。

本地证据目录：`.planning/2026-10-05-core-agent-review/`。该目录属于本机临时评审证据，不是已提交的产品测试。关键文件为 `test_review_proofs.py`、`review-proofs.log`、`focused-python.log`、`provider-compat.log`、`focused-frontend.log` 与 `sources-before.json/sources-final.json`。日志中临时项目路径和随机 ID 不应直接作为可提交 fixture。

Windows 复现命令（在仓库根目录；写入只发生于 pytest 临时目录）：

```powershell
$env:PYTHONPATH = 'tests'
$env:PYTHONIOENCODING = 'utf-8'
& .venv/Scripts/python.exe -m pytest -q -p no:cacheprovider -p vaultguard .planning/2026-10-05-core-agent-review/test_review_proofs.py
```

诊断脚本将正确行为写成断言，修复前应看到上述 9 项失败。它不构成产品已修复或通过验收的证明。本次没有执行全量 Python、完整前端门、真实 Provider 或真实作者项目验收，也没有提交/推送任何变更。
