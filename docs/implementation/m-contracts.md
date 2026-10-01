# M 数据与交互合同台账

更新：2026-10-01。状态：M01 合同冻结，M01–M07 产品实现已完成；M07 已落实 OPEN-038/039，最终验收限制见 [M 验收](m-acceptance.md)。此文记录当前实现事实、阶段实现约束和技术建议；作者已明确的产品边界见 M 计划与 docs/FUTURE_WORK.md，不能把工程建议写成新的作者决定。

## 1. 共同架构边界

| 合同 | 冻结要求 | 当前 owner / 证据 |
| --- | --- | --- |
| 唯一运行时 | 单一 React 工作区、唯一 Python Agent core 和 backend.main:app；不加 Electron、第二模型循环或 Monaco。 | `frontend/src/shell/ProjectShell.tsx#ProjectShell`、`backend/main.py#app`、N10→M 交接 |
| 项目隔离 | 每次读取、写入、搜索、操作核对和恢复均由服务端项目 runtime 解析并限定 project_id；客户端 ID 只用于选择项目，不作为越权证明。 | `backend/project_context.py`、`backend/http/routers/story_records.py#get_story_store`、`tests/test_story_api.py` |
| 稳定身份 | UI 选择和关联使用服务端 stable ID；place/location、object/item、world/world_rule 等历史 kind 保留原 ID，不按中文标签静默合并。 | `backend/story_state.py#ENTITY_KINDS`、`frontend/src/services/story.ts#StoryEntityRow` |
| Markdown 与结构化记录 | 章节正文以项目 Markdown 文件为载体，DocumentService 记录 fingerprint/revision；实体、关系、事实和故事线等映射类别使用 project-scoped typed row，并由既有 owner 同步 marker-bound Markdown。未映射的事件、认知、披露等仍由各自结构化 owner 管理。UI 不按标题推导路径，不把自由文本藏入 metadata 当第二权威源。 | `backend/document_service.py#DocumentService`、`backend/story_knowledge.py#story_record_document_path` 与 `backend/story_knowledge.py#sync_story_record` |
| 作者控制 | 模型生成的审稿、方向、草稿、修订和正典变化先保持 staged/reviewable；只有作者明确确认后，才按已有提交/应用 gate 落盘。 | `backend/story_review.py#ReviewService`、`backend/agent_store.py#AgentStore`、`tests/test_agent_artifacts_apply.py` |
| 未知结果 | provider unavailable、timeout、取消、无效输出和写入 outcome_unknown 是可见的不同结果；未知写入先核对，不自动伪装成功或重试覆盖。 | `backend/story_jobs.py#DurableJobService`、`backend/document_service.py#DocumentService`、`backend/agent_store.py#AgentStore` |

当前数据库 schema 为 Story v2、Agent v9。M01 未新增 schema、路由或客户端字段。任何新 schema/接口/字段需先登记 owner、项目过滤、版本/CAS、备份/删除、升级/回退和聚焦测试，再开始实现。

## 2. 八类资料及关联数据映射

统一资料卡复用同一外层动作，不合并下方领域 owner。实体、关系、事实和故事线条目沿用现有 marker-bound Markdown 同步合同；事件、认知、披露等未映射到 story_record_document_path 的 owner 继续由其结构化记录合同负责，不为卡片另建 Markdown 权威副本。M02/C 若需增加来源投影，先登记来源 owner、版本写入、备份/删除与恢复合同。

| 卡片类型 | 结构化 owner 与稳定引用 | 可编辑的主要内容 | Markdown / 来源、时间与认知规则 |
| --- | --- | --- | --- |
| 人物 | entities，kind character；关联用 entity ID | name、summary、aliases、status 及小型人物字段 | 对应实体规则文档；人物认知另存 story_cognitions，不覆盖角色事实。 |
| 地点 | entities，保留 place 与 location 各自 kind/ID | 地点说明、用途和类型字段 | 映射到地点规则文档；只显示相关人物的认知摘要。 |
| 组织 | entities，kind organization/faction | 宗旨、成员/势力引用与摘要 | 不合并组织和势力；认知仍按 knower 人物单独登记。 |
| 世界设定/规则 | entities，kind world/world_rule | 适用范围、限制、例外与摘要 | marker-bound 规则文档；规则文本不能代替权限或可见性检查。 |
| 物件 | entities，kind object/item | 特性、归属/当前位置引用 | 作为实体保存；相关人物知道/相信什么由 cognition owner 表达。 |
| 术语 | entities，kind term | 含义、别名、适用范围 | 保留稳定 kind；可以关联原始 Markdown 来源。 |
| 关系 | relationships，两端 stable entity ID；阶段另存 relationship_episodes | 关系类型、方向、状态、有效时段、可见性、来源/置信度、notes、evidence | 同步到 relations 文档块；时间段引用 story_positions，不以文件顺序推故事时点。 |
| 事件 | story_events，单独 event ID；故事线节点按 ID 引用 | title、summary、occurrence、position、evidence | 计划/已发生是事件状态，不塞入 entity metadata；故事线连接沿用 story_thread_nodes。 |

卡片可以展示但不合并的相关 owner：

- facts 是有来源/置信度/有效状态的事实行，不是实体 metadata。
- story_cognitions 记录“哪个人物对哪条记录在何时相信/误解/怀疑/不知情”；story_disclosures 与 story_visibility_grants 表示读者披露/可见范围，三者不能互相推断。
- threads 和 story_thread_nodes 表示故事线与章节推进，属于 M06 的进入/证据路径；不是第九种实体 kind。
- story_positions.ordinal 是故事发生轴；`StoryStateStore`.chapter_sequence 是稿件文件顺序；读者披露另有轴。`OPEN-018` 未裁前不得把任一轴叫作“前文”或默认为另一轴。
- AI proposal、review artifact 和失败恢复候选保留各自 candidate 状态，不能在普通资料卡保存时顺带自动应用。

## 3. 写入、版本及恢复合同

| 动作 | 预期版本与 owner | 成功/失败/未知语义 |
| --- | --- | --- |
| 查看/搜索/分页 | query 包含当前 project scope、kind/status/search 与分页；响应保留 stable ID、来源和 has_more。 | 加载失败显示独立状态，不作为空结果；换项目后的迟到响应丢弃。 |
| 卡片编辑草稿 | 本地 draft 与服务端记录分开；取消只清本地 draft，不发写请求。切换记录/项目时要求保存、继续或丢弃。 | 不在 blur 时隐式写入；表单校验失败保留文字。 |
| entity / relation / event 等结构化写 | 使用每行 expected_revision_id，可用时同时核对 expected_updated_at；唯一 owner 负责 Markdown 同步和 project scope。 | 409/stale 保留草稿并要求重读/比较；不得强制覆盖或静默重试。 |
| Markdown 正文保存 | expected_fingerprint 与每次操作唯一 operation_id 必填；沿用章节 revision 链。 | GET /api/documents/operations/{operation_id} 核对 applied/failed/unknown；未知时先核对，不复用已消费 operation ID。 |
| Story Commit 流程 | 事件、故事线等现有 author-confirmation 路径继续要求确认、当前 CAS 与 commit message；事务中一起生成可恢复 snapshot。 | commit 创建失败则整个结构变更回滚；不能返回一个看似已保存的局部结果。 |
| AI 提案/修订/应用 | artifact/proposal 绑定项目、来源版本和 fingerprint；审稿确认与应用是不同动作。 | 无效/过期/重复应用按服务端状态拒绝；模型取消、失败、unknown 均不显示成功。 |

**M02 当前状态：** entity PATCH 与 relationship PATCH 均在各自 owner 内做 revision/更新时间 CAS、marker-bound Markdown 同步和 receipt；无来源文档的记录明确返回 `document_sync: null`，冲突/未知结果保留恢复路径（DEV-20261001-101、102）。story records 列表已采用项目范围、默认 50 / 最大 200、offset 与 `has_more`；事件仍沿用 author-confirmed、同事务 Story Commit 的恢复合同（DEV-20261001-102）。新增字段/表须先注册并加到备份、恢复、删除、schema upgrade 和 test contracts；不能静默把 entity metadata 扩成正文仓库。

## 4. 审稿、上下文与段落候选

| 流程 | 固定数据链 | 必须显式显示的过期/缺失状态 |
| --- | --- | --- |
| 章节目标审稿（M04） | 作者明确列出的目标及稳定 ID + chapter revision/hash → audit/report → completed/unmet/unknown 与逐条证据 → 作者编辑/选择 → 确认快照 → 新修稿 artifact。 | 目标缺失表示未配置，模型不能补造；报告不能替作者确认；正文/目标 revision 变化使 report/snapshot stale。 |
| 上下文准备（M03） | author docs、已定稿章节、future plan、未确认 candidate、derived summary/index 分别保留 identity、revision、story time、范围与入选/排除原因；实际模型输入与 manifest 同源。 | 未定位/因预算未纳入显式记缺口；必需输入超预算就失败/缩小范围，不绕过 cap；`OPEN-018` 两条顺序轴保持分离。 |
| 段落修稿（M05） | original chapter revision + review artifact → 对齐并可编辑的候选 → 局部接受/保留 → 对原 revision 的 CAS apply。 | 拆段/合段、移动/重复段落不能丢编辑；基稿改变时整份旧候选 stale；局部接受不定稿。 |
| 失败正文恢复（M05） | failed/canceled/timeout attempt 的已持久正文 → 独立恢复候选，绑 task/attempt/source revision/hash → 作者查看、取用、继续或丢弃。 | 恢复候选不等于正式草稿；来源改变禁止直接续写；副作用 unknown 先核对。 |

**M03-A 当前实现（DEV-20261001-104）：** 稿件顺序更早章节作为可选 `chapter_text` 证据；上下文来源由章节 stable ID 对应到当前 `note_path`，候选同时保留当前 revision ID 与正文 content fingerprint。预算窗口按整体证据块原子收纳，候选/计划/摘要索引不提升为定稿事实；实际 provider 输入和安全投影 manifest 同源，入队与 worker 发送前均复核来源变化。`tests/test_chapter_sequence.py::test_prior_chapter_body_is_optional_evidence_with_explicit_manuscript_order_and_status` 证明批次前文使用实际保存正文、对应版本和状态；现有候选隔离测试证明 staged 草稿不进入章节正典上下文。无 schema 变更。OPEN-018 仍未裁定稿件顺序与故事发生顺序的命名关系。

**M03-B 当前实现（DEV-20261001-105、106）：** 每次 narrative run 将作者 `author_instruction` 与由服务端 task kind 决定的版本化 `output_protocol` 分开；worker 在 provider 前拒绝 kind/版本/输出模式/协议不一致。结构任务按允许字段和字段类型严格校验，未知字段、空必需文本及空草稿均作为 `invalid_model_output`；设定候选、风险、审稿发现的嵌套形状也关闭校验。required context 与 M03-A 的 source fingerprint 在入队及 provider 前复核；空必需来源会形成 `required_empty` gap。provider settings snapshot 留有 provider/model/端点/时限/上下文能力来源/设置与凭据版本标签，不含 secret 值；只有持久 context limit 参与能力漂移判断，瞬时 catalog cache 消失不拒绝任务；目录元数据刷新不推进作者配置 epoch。最终独立复核发现的 Windows `msvcrt` 锁超时已加重试判据（DEV-20261001-106）。无 schema 或备份格式变化，Agent credential rotation 语义保持原合同；Windows 分支由模拟测试覆盖，尚无实际 Windows 多进程验证。

**M04-A 当前实现（DEV-20261001-107）：** 章节目标只从作者 `chapter.contract.goals` 读取，每项使用稳定 ID 和文本；缺失/空清单被服务端明示为 unconfigured。快照绑定 chapter/revision/body hash/goals fingerprint，最多 32 项、总快照最多 512 KiB UTF-8 JSON。review 输出协议升为 v3，逐目标报告 `completed` / `unmet` / `unknown`、理由和精确正文 quote/offset/revision；服务端验证覆盖、身份、状态与证据边界，再生成 `pending_author_review` 报告，证据存在不等于语义结论正确。入队、provider 前和生成后均复核来源，变化使结果 stale；原始 UTF-8 响应与规范化完整报告分别不超过 512 KiB。无 schema、路由或备份格式变化；M04-B 继续交付作者查看、证据定位与选择交互。

**M04-B 当前实现（DEV-20261001-108）：** 新增项目与章节限定的 `GET /api/story/narrative-runs/latest-review?chapter_id=…`，只投影最新 run 状态、章节、发现、目标报告和必要 source path；不回传 durable job、Provider 原文或 context manifest，并将 UTF-8 JSON 限制在 512 KiB。读取时重新计算 freshness，只有报告 fresh 才提供 source path。任务时间线现有位置承载报告卡；freshness 只在打开时读一次的问题已由打开文档的 base/remote fingerprint 监听及作者勾选/证据跳转前再次请求修复。run、freshness 或 evidence revision 不吻合、网络核验失败、章节有未保存修改时，作者选择和定位均锁定；stale 结果清空此前纳入项。证据定位复用 DocumentDock、核对当前引文并保留本地未保存正文。旧版本仅在请求起点标签仍干净、当前 `baseFingerprint` 仍匹配请求快照时才可刷新；迟到响应不得覆盖已经更新的 clean tab。作者选择、改写意见和补充要求只在当前页面暂存；不新增 schema/备份字段，不创建确认快照或修稿候选，这些属于 M04-C。

**M04-C 当前实现（DEV-20261001-109）：** 采用 [M04-C 设计](../superpowers/specs/2026-10-01-m04-c-review-revision-design.md) 与 M 计划 §7 的作者批准方案。项目限定的 `POST /api/story/narrative-runs/{review_run_id}/revise`、`GET /api/story/narrative-runs/{review_run_id}/revision` 和 latest-review 的规范 report fingerprint 已接入；确认端只收 report identity、作者选择/备注、整体要求及 idempotency key，由服务器从成功且 fresh 的持久报告重建选项/证据。`narrative_runs.input_json.chapter_review_snapshot` 固定 report ID/fingerprint、chapter ID/revision/body hash/goals fingerprint、精确正文、选中项/证据/作者文本和确认时间；总 UTF-8 JSON ≤512 KiB。相同幂等键与请求回同一 run，异参冲突。run 与 durable job 原子关联；worker 在 Provider 前/生成后检查章节来源和持久报告 fingerprint；只有成功 run 的生成输出可经 `draft_candidates` 暂存，同 run 幂等，失败/取消/未知/stale 不建候选。报告卡显式启动并恢复 durable job，candidate 可查看但 M04-C 不应用。确认响应仅含 `{id,status,created_at,updated_at,error_code}` 五个字段，避免把 run 输入、context manifest 与 job prompt 合并返回后突破 512 KiB。复用既有 Story backup/restore/delete owner，无 schema、备份字段或 migration 变化。最多 32 项、单项备注与整体要求各 ≤20,000 字符仍为 DEC-002 工程建议，不构成新写作规则。

**M05-A 当前实现（DEV-20261001-110）：** 两份正文按 Markdown 空行段落比较，保留每段原始字节对应的空白/换行和 fenced code 内容；拆分/合并 hunk 原子选择，唯一移动段落联动，重复文本不自动配对。比较矩阵超过 4,000,000 个格或完整比较 JSON 超过 512 KiB 时显示完整两份正文并进入明确的手工编辑降级，不静默裁掉差异。桌面并列显示，窄屏切换原稿/修稿；默认保留源正文，作者可逐项接受、手工编辑、撤销。

修稿审阅复用项目限定的 `GET /api/story/draft-candidates/{candidate_id}`，`PATCH` 工作副本以当前候选 content hash 与章节 revision 做事务内 CAS；`POST .../apply` 另要求同一 candidate hash / chapter revision，服务端写入前及候选终结时再次核对，并沿用既有章节 adapter/Story Commit 路径。PATCH 与 apply 的 UTF-8 请求体上限为 512 KiB，超限返回 `413 request_too_large`；小型保存回执不回传正文。确认保存状态 `has_working_copy` 从现有 staged 行的 `updated_at != created_at` 推导，使正文 hash 恰与模型原稿相同时，作者已保存的全选选择仍可刷新恢复；不新增 schema、备份字段或写入路径。保存预览绑定 candidate hash 与 chapter revision；写入前浏览器重读章节，后端同时执行 CAS。详见[阶段证据](evidence/m05-a/DEV-110.md)。

M07（DEV-116）已将候选详情 GET 接入共享响应字节检查；超限返回明确尺寸错误且不裁剪持久候选。见下方 §5 的全局预算。

## 5. 查询、传输、文本与 DOM 预算

数值区分为“既有实现”与“为 M 新交互冻结的建议”；后者按 `DEC-002` 是工程建议而非作者产品裁定。这里冻结的 cap 不能在失败后放宽。所有 cap 限制请求/视图，不截断或改写作者已有原始 Markdown。

| 范围 | 冻结值 | 当前状态与依据 |
| --- | --- | --- |
| 资料列表页 | 默认 50 行；一页最多 200 行，offset/has_more；每个结果视图同时最多挂载 50 张结果卡。 | M02-C 的项目范围与分页 API 保持；M07 以共享分页器限制 entity、relationship、fact、thread、event、nested event/node 与 entity detail DOM；仍可翻页，不会因分页丢记录。 |
| 关系/事件/事实/认知/证据查询 | 默认 50 行，最多 200 行/页；详情相关记录按需呈现。 | M02-C 的项目范围和分页保持；M07 已在故事记录 owner 统一核算 UTF-8 JSON。详细 evidence/candidate/report 超预算时给可操作错误，不截断持久值。 |
| 搜索字段 | query 最多 500 字符。 | 复用现有 Agent story search schema 的 500 字符上限；超限明确拒绝。 |
| 卡片名/短说明 | 新建/编辑的 name ≤160 字符；summary/detail 单字段 ≤20,000 字符。 | 与当前 Agent 标题 160、任务正文 20,000 字符 schema 对齐；仅约束卡片字段。已有超限值不截断，改走既有文档工作区或允许不改该字段地保存。 |
| 单次结构写/证据页响应 | JSON 响应 ≤512 KiB；故事结构写请求 ≤480 KiB UTF-8 JSON，为服务器回执留 32 KiB。 | M07 `backend/http/story_json_budget.py` 在 owner 副作用前预检结构写请求，并对故事响应统一计字节。超大 GET/响应以 `413 response_too_large` 明示；已提交但回执超过上限时返回 `503 outcome_unknown` 和可恢复资源 ID（可解析时），不把可能已提交误报成失败。 |
| 证据 | 默认卡片不展开全量证据；按 50 条/页，累计传输仍受 512 KiB 约束。 | 完整 evidence 原样保存在 owner，不能截断持久值；作者可逐页展开并跳转原来源。 |
| 章节目标清单 | 最多 32 项；请求总 UTF-8 JSON ≤512 KiB。 | 数量复用 N02/N03 batch 的 `MAX_AGENT_TASK_ITEMS`=32 作为 UI 可操作上限；超过时阻止确认并要求作者拆分/精简，不跳过目标。 |
| M04-C 单次修稿确认 | 最多选择 32 个目标/发现；单项备注与整体要求各 ≤20,000 字符；确认快照、Provider prompt 和确认回执分别满足 ≤512 KiB UTF-8 JSON。 | 32 与 20,000 字符复用现有任务/资料编辑上限；上限外明确拒绝，不截断；零选择不排队，防止意外全篇改写。回执仅投影五个状态字段，避免组合泄露重复 prompt/manifest。 |
| 修稿对比候选 | 单次对比 UTF-8 JSON ≤512 KiB；PATCH/apply 请求各 ≤512 KiB；共用故事响应 ≤512 KiB。 | M05-A 保留完整原稿/候选并在比较超限时转手工编辑；PATCH/apply 请求单独拒绝超限；M07 为候选详情与其他故事 JSON owner 补上共享响应 cap。任何超限均不静默截断。 |
| 上下文与事件恢复 | context prep 200,000 chars 上限、context builder 50,000 chars/200,000 tokens；N07 recovery 1,000 turns/10 MiB UTF-8。 | 保持当前 owner 的既有预算，M03/M05 不旁路、不重解释为每字段 cap。 |
| 图/执行批次 | Story graph 100 nodes / 200 edges；Agent batch 32 items。 | 复用 K09/N02/N03 既有上限；不因统一卡片提升图规模或 Agent 并发。 |

超出预算的降级顺序：先分页/按需加载；再提供 source/operation/details 跳转；仍超限时保留原始值并阻止本次操作，说明缩小范围或使用 Markdown 主编辑器；未知结果先 reconciliation。禁止静默截断、丢弃 evidence 或把“未载入”展示成“不存在”。

## 6. 备份、删除、升级与测试 owner

- Story rows、Agent operation/artifact/event 行与文稿文件继续由现有 project backup/restore/delete owner 管理；新增记录或字段必须同时补 story_backup、project-scoped delete 和 restore/upgrade 判据，不能只验证新建。
- 数据库 schema 常量当前为 Story v2、Agent v9；M01 不增版本。任何不可避免的 migration 要测旧版升级、备份恢复、项目删除和错误/中断回滚。
- 后端故事数据：`tests/test_story_state.py`、`tests/test_story_api.py`、`tests/test_http_story_workflows_router.py`、`tests/test_http_documents_router.py`。
- review/context：`tests/test_review_api.py`、`tests/test_review_backup.py`、`tests/test_context_prep_service.py`、`tests/test_context_prep_fixture.py`。
- apply/recovery/project boundary：`tests/test_agent_artifacts_apply.py`、`tests/test_agent_event_recovery.py`、`tests/test_backup_restore_gates.py`、`tests/test_project_backup_service.py`。
- 前端：`frontend/src/features/story/StoryPanel.test.tsx`、`frontend/src/shell/ProjectShell.test.tsx`、`frontend/src/components/ui/SidebarNav.test.tsx`、`frontend/src/features/delivery/DeliveryPanel.test.tsx` 及对应 services/state tests。
- 每项实现先添加一个聚焦失败判据，确认红后再写最小实现；阶段结束按计划运行聚焦 suite。M01 仅新增临时夹具生成脚本和执行合同，无产品行为变化，不宣称运行这些产品测试。

## 7. M01 技术建议与作者决定的区分

**已明确的作者边界：** 仅迁移故事资料/交付两个入口；“打开文稿”和既有文稿侧栏入口原样保留；八类资料同一外层操作；AI 产物作者明确后才应用；单一 React/Python 主线；不退役 RET、不读写真实 vault。

**本台账工程建议：** 资料 API 统一 50 行默认页/200 硬上限、页面最多渲染 50 行、每次交互 JSON 512 KiB、字段 160/20,000 字符、证据 50 条分页、审稿目标最多 32 项。理由和现有参考列在 §5。它们不是额外品牌或写作规则，不需作者重复确认；M02/M04/M05 若代码无法满足须先用量测证据修改合同，再实施，不能失败后临时放宽。

**保留的作者裁定：** `OPEN-018` 仍未决定稿件顺序与故事发生顺序对“前文”的命名。使用该词汇的 M03/M06 slice 在启动前需消除歧义；不影响本阶段和 M02 的实体身份或导航入口。
