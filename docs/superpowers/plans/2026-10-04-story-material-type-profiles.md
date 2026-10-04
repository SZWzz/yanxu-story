# 剩余故事资料类型专属档案实施计划

> **For agentic workers:** 使用 executing-plans 技能按任务逐项实施。每个领域先写失败测试、验证 RED，再实现最小改动并运行该领域回归。每项以 checkbox 跟踪；领域任务顺序执行，避免多个任务同时改写 story schema、HTTP router 与详情组合器。

**Goal:** 跳过已有的人物与世界规则档案，为其余作者资料建立类型专属内容和清晰的新建/兼容入口。

**Architecture:** 保留通用实体名称/简介与详情壳层；六类真实资料分别拥有自己的字段规则、项目隔离 repository、Markdown mapper/sync 和前端编辑器。持久 kind 集合继续兼容旧数据，但新建类型目录将规范实体、别名与专用记录分开，详情页只组合专属模块和适用的共用区块。

**Tech Stack:** Python 3.12、SQLite、FastAPI、React、TypeScript、Vite、Vitest；不增加 runtime 依赖。

## 全局约束

- 实施前检查当前分支、工作区差异和最新开发档案；保留所有既有更改，不 reset、checkout、clean、暂存、提交或推送。
- 所有新 profile 写入按服务端 project_id 隔离，以实体 kind 和 expected revision 校验；未知结果先核对，不自动重试。
- 每个领域先添加失败测试；story schema 只注册幂等 DDL，领域 repository 不进入 Store facade，HTTP 只做 transport，详情面板只接线。
- 可以共享无领域字段的 profile 草稿控件、HTTP transport 和状态机；每个资料模块仍独立拥有 fields、service、profile API 适配和 feature wrapper，共用层不得按 kind 分支或定义资料字段。
- 名称/summary 继续沿用通用字段；profile 不复用 metadata，也不把多个资料类型的条件逻辑集中到万能 repository 或巨型表单。
- Markdown 只更新本类型受管字段，保留 summary、未知键、手写段落和 revision/source CAS；不猜测或静默迁移旧数据。
- `world` profile 使用专属 `world_profiles` 文档模块及 `世界资料.md`；不复用把条目解释为 `world_rule` 的现有 `世界.md` 同步流程。
- 不改 character 与 world_rule 的领域模块；新增显示策略须为其现状增加防回归用例。
- 不运行真实 Provider；测试使用临时项目/vault，不向运行中的真实 vault 写入夹具资料。

---

## 类型目录与兼容入口

### Task 1: 建立 kind 目录并区分通用新建与专用记录

**Files:**

- Create: backend/story_entity_kind_catalog.py
- Modify: backend/http/routers/story_records.py 的 GET entity-types 和 POST entity 创建 handler
- Modify: frontend/src/services/story.ts 的资料类型 DTO
- Modify: frontend/src/features/story/EntityDetailPanel.tsx 的 EntityCreatePanel
- Modify: frontend/src/features/story/StoryPanel.tsx 的新建入口
- Test: tests/test_story_entity_kind_catalog.py
- Test: tests/test_story_entity_kind_catalog_api.py
- Test: frontend/src/features/story/StoryPanel.test.tsx
- Test: frontend/src/services/story.test.ts

**Interfaces:**

- 目录至少暴露 kind ID、中文 label、creation_mode、canonical_kind。creation_mode 取 entity、specialized、legacy_alias、legacy 四值。
- 13 个原存储 kind 仍参与读取；通用新建只接受规范实体类型。location → place 与 item → object 是只影响新入口和 profile owner 的 alias，不改已有行。
- event、thread、fact 标为 specialized；其新建走已有 StoryEventsPanel、事实和故事线记录，不走 POST entities。
- GET entity-types 仍返回所有旧 kind 以兼容读客户端，并以新增字段说明新建方式；POST entities 对非 entity 类型返回稳定 409。已有 GET entity 和 list 查询语义不变。

- [x] 写测试：断言 13 个持久 kind 均有中文标签；place/location 和 object/item 只有 place/object 允许通用新建；character/world_rule 保持可新建；event/thread/fact 归专用入口。
- [x] 写 API 测试：旧 kind 列表与详情仍可读；对 location、item、event、thread、fact 的新建被拒绝；规范 kind 创建成功；错误响应不吞掉现有字段。
- [x] 写前端测试：新建选择器隐藏 alias/legacy/specialized 类型；StoryPanel 仍能从既有专用区域创建事件、事实和故事线；标签显示中文。
- [x] 运行新增 Python/API 与 Vitest 用例，确认拒绝行为先失败且兼容读测试通过。
- [x] 实现 kind 目录、API 元数据、受限新建判断和前端选择器投影；保留 story_state_base.py 的持久 ENTITY_KINDS。
- [x] 重跑新增测试、StoryPanel 聚焦测试及 frontend typecheck。

## 类型专属 profile

### Task 2: 世界档案

**Files:**

- Create: backend/story_world_profile_rules.py
- Create: backend/story_world_profile_repository.py
- Create: backend/story_world_profile_markdown.py
- Create: backend/story_world_profile_sync.py
- Modify: backend/story_schema.py（仅 world profile 的幂等 DDL）
- Modify: backend/story_state.py（仅薄 facade 委托）
- Modify: backend/http/routers/story_records.py（仅请求/响应与错误映射）
- Modify: backend/story_rule_documents.py（注册独立 `world_profiles` 文档模块和 kind 路由）
- Modify: backend/story_record_markdown.py（只做通用同步入口到 world profile mapper/sync 的委托）
- Modify: backend/story_entry_tombstones.py（快照并恢复 world profile 行）
- Modify: tests/test_story_tombstone_lifecycle.py（旧 Markdown 缺少 profile 字段时仍恢复档案）
- Create: frontend/src/services/storyProfileTransport.ts（不含领域字段的共用读写协议）
- Create: frontend/src/services/storyWorldProfile.ts
- Create: frontend/src/features/story/profile/profileDraft.ts
- Create: frontend/src/features/story/profile/StructuredProfileEditor.tsx（纯通用控件与编辑状态）
- Create: frontend/src/features/story/world-profile/worldProfileFields.ts
- Create: frontend/src/features/story/world-profile/WorldProfileEditor.tsx
- Create: frontend/src/features/story/world-profile/WorldProfileEditor.test.tsx
- Test: tests/test_story_world_profile.py
- Test: tests/test_story_world_profile_api.py
- Test: tests/test_story_world_profile_markdown.py
- Test: tests/test_story_rule_identity_sync.py（新文档模块导入/清场边界）

**Interface:** GET/PATCH /story/entities/{entity_id}/world-profile；字段为 era_context、geography、society。PATCH 携带 expected_revision_id；响应含 entity_id、revision_id 和字段。只接受 kind=world。各字段可空且最多 2,000 字符。

- [x] 测试规则字段白名单、非字符串、2,001 字符拒绝、空值清理及错误 kind 拒绝。
- [x] 测试两个 project_id 的隔离、revision 冲突、重复 schema 初始化和 profile 清空后无空行。
- [x] 测试 Markdown 字段往返；summary、未知字段和手写内容保留。
- [x] 测试 world profile 只进 `世界资料.md`；现有 world_rule 仍只由 `世界.md` 导入和维护。
- [x] 测试实体 tombstone 复活会恢复 profile 表行；即使旧 Markdown 没有 profile 字段也不丢档案。
- [x] 测试 profile editor 的加载、保存、实体版本刷新与未知结果核对。
- [x] 新测试先 RED，再实现独立 rules/repository/mapper/sync/client/editor；通用层只提供无领域字段的 transport、草稿工具和控件。
- [x] 将 editor 接到世界详情；EntityDetailPanel 只按 kind 接线，没有世界字段逻辑。
- [x] 重跑本任务聚焦测试与 typecheck。

### Task 3: 组织档案

**Files:**

- Create: backend/story_organization_profile_rules.py
- Create: backend/story_organization_profile_repository.py
- Create: backend/story_organization_profile_markdown.py
- Create: backend/story_organization_profile_sync.py
- Modify: backend/story_schema.py（只注册 organization profile 表）
- Modify: backend/story_state.py（只委托组织 repository）
- Modify: backend/http/routers/story_records.py（只接组织 profile transport）
- Create: frontend/src/services/storyOrganizationProfile.ts
- Create: frontend/src/features/story/organization-profile/organizationProfileFields.ts
- Create: frontend/src/features/story/organization-profile/OrganizationProfileEditor.tsx
- Create: frontend/src/features/story/organization-profile/OrganizationProfileEditor.test.tsx
- Test: tests/test_story_organization_profile.py
- Test: tests/test_story_organization_profile_api.py
- Test: tests/test_story_organization_profile_markdown.py

**Interface:** GET/PATCH /story/entities/{entity_id}/organization-profile；字段为 purpose、structure、operations。只接受 organization；文本可空、每字段最多 2,000 字符。

- [x] 测试字段校验、project_id 隔离、revision CAS、Markdown 往返和作者原文保留。
- [x] 测试不能把成员、总部、隶属资料 ID 写进 profile；这些仍通过关系记录管理。
- [x] 先运行新测试确认 RED，再实现组织自己的 rules/repository/mapper/sync/editor。
- [x] 只在详情组合器挂载 OrganizationProfileEditor；运行本任务测试与 typecheck。

### Task 4: 势力档案

**Files:**

- Create: backend/story_faction_profile_rules.py
- Create: backend/story_faction_profile_repository.py
- Create: backend/story_faction_profile_markdown.py
- Create: backend/story_faction_profile_sync.py
- Modify: backend/story_schema.py（只注册 faction profile 表）
- Modify: backend/story_state.py（只委托 faction repository）
- Modify: backend/http/routers/story_records.py（只接 faction profile transport）
- Create: frontend/src/services/storyFactionProfile.ts
- Create: frontend/src/features/story/faction-profile/factionProfileFields.ts
- Create: frontend/src/features/story/faction-profile/FactionProfileEditor.tsx
- Create: frontend/src/features/story/faction-profile/FactionProfileEditor.test.tsx
- Test: tests/test_story_faction_profile.py
- Test: tests/test_story_faction_profile_api.py
- Test: tests/test_story_faction_profile_markdown.py

**Interface:** GET/PATCH /story/entities/{entity_id}/faction-profile；字段为 stance、goals、influence、methods。只接受 faction；文本可空、每字段最多 2,000 字符。

- [x] 测试各字段可独立保存/清空、不同项目不可读取、陈旧 revision 被拒绝及 Markdown 原文往返。
- [x] 测试 faction 不要求 organization 的 structure 字段，也不将成员/盟友关系复制入 profile。
- [x] 先运行新测试确认 RED，再实现势力专属模块和 editor。
- [x] 只接入 FactionProfileEditor；运行本任务测试与 typecheck。

### Task 5: 地点档案与 location 兼容

**Files:**

- Create: backend/story_place_profile_rules.py
- Create: backend/story_place_profile_repository.py
- Create: backend/story_place_profile_markdown.py
- Create: backend/story_place_profile_sync.py
- Modify: backend/story_schema.py（只注册 place profile 表，兼容 kind=place/location）
- Modify: backend/story_state.py（只委托 place repository）
- Modify: backend/http/routers/story_records.py（只接 place profile transport）
- Create: frontend/src/services/storyPlaceProfile.ts
- Create: frontend/src/features/story/place-profile/placeProfileFields.ts
- Create: frontend/src/features/story/place-profile/PlaceProfileEditor.tsx
- Create: frontend/src/features/story/place-profile/PlaceProfileEditor.test.tsx
- Test: tests/test_story_place_profile.py
- Test: tests/test_story_place_profile_api.py
- Test: tests/test_story_place_profile_markdown.py

**Interface:** GET/PATCH /story/entities/{entity_id}/place-profile；字段为 place_type、environment、notable_features、access_limits。只接受 place/location；每字段可空且最多 2,000 字符。

- [x] 测试 kind=place 与 kind=location 的旧 ID 都读写各自 profile；不更改 kind、实体 ID、既有关联或来源文档。
- [x] 测试错误 kind、跨项目 ID、revision 冲突和 Markdown 未知段落保护。
- [x] 先运行新测试确认 RED，再实现地点专属模块；不增加 owner_world_id 或地点树表。
- [x] 页面按规范 kind=place 复用同一个 editor；运行本任务测试与 typecheck。

### Task 6: 术语档案

**Files:**

- Create: backend/story_term_profile_rules.py
- Create: backend/story_term_profile_repository.py
- Create: backend/story_term_profile_markdown.py
- Create: backend/story_term_profile_sync.py
- Modify: backend/story_schema.py（只注册 term profile 表）
- Modify: backend/story_state.py（只委托 term repository）
- Modify: backend/http/routers/story_records.py（只接 term profile transport）
- Create: frontend/src/services/storyTermProfile.ts
- Create: frontend/src/features/story/term-profile/termProfileFields.ts
- Create: frontend/src/features/story/term-profile/TermProfileEditor.tsx
- Create: frontend/src/features/story/term-profile/TermProfileEditor.test.tsx
- Test: tests/test_story_term_profile.py
- Test: tests/test_story_term_profile_api.py
- Test: tests/test_story_term_profile_markdown.py
- Modify/Test: tests/test_story_tombstone_lifecycle.py（旧 Markdown 缺少 profile 字段时恢复术语档案）

**Interface:** GET/PATCH /story/entities/{entity_id}/term-profile；字段为 aliases、domain、usage_note。aliases 最多 50 条、每条最多 160 字符，保存时去空白和按大小写折叠去重；Markdown 用“术语别名”区别实体通用“别名”；domain/usage_note 每项可空且最多 2,000 字符。summary 继续表示术语释义。

- [x] 测试别名去空白与去重、空条目忽略、非法类型拒绝；定义文字只保留在 summary。
- [x] 测试 term 类型校验、project_id 隔离、CAS、Markdown 多别名往返和作者手写内容保留。
- [x] 未保存草稿遇到实体 revision 变化时保留草稿；结果未知或 CAS 冲突后先核对最新版，并要求作者显式确认新基线，不能自动重试。
- [x] 先运行新测试确认 RED，再实现术语专属模块和编辑器。
- [x] 运行本任务测试与 typecheck。

### Task 7: 物件档案与 item 兼容

**Files:**

- Create: backend/story_object_profile_rules.py
- Create: backend/story_object_profile_repository.py
- Create: backend/story_object_profile_markdown.py
- Create: backend/story_object_profile_sync.py
- Modify: backend/story_schema.py（只注册 object profile 表，兼容 kind=object/item）
- Modify: backend/story_state.py（只委托 object repository）
- Modify: backend/http/routers/story_records.py（只接 object profile transport）
- Create: frontend/src/services/storyObjectProfile.ts
- Create: frontend/src/features/story/object-profile/objectProfileFields.ts
- Create: frontend/src/features/story/object-profile/ObjectProfileEditor.tsx
- Create: frontend/src/features/story/object-profile/ObjectProfileEditor.test.tsx
- Test: tests/test_story_object_profile.py
- Test: tests/test_story_object_profile_api.py
- Test: tests/test_story_object_profile_markdown.py

**Interface:** GET/PATCH /story/entities/{entity_id}/object-profile；字段为 category、appearance_material、function、limits_cost。只接受 object/item；文本可空且每字段最多 2,000 字符。

- [x] 测试 object/item 旧 kind 都保留自己的 ID 并使用 object profile；不自动迁移或合并同名资料。
- [x] 测试 project_id 隔离、错误 kind、CAS、空档案清理和 Markdown 受管字段往返。
- [x] 先运行新测试确认 RED，再实现物件专属模块和 editor。
- [x] 运行本任务测试与 typecheck。

## 专用记录与详情区块

### Task 8: 专用记录提示与类型区块展示策略

**Files:**

- Create: frontend/src/features/story/entity-presentation-policy.ts
- Modify: backend/story_world_rule_ownership.py、backend/story_state.py、backend/http/routers/story_records.py（只为 world 资料增加按世界读取已绑定规则的查询，不扩充世界规则写入语义）
- Create: frontend/src/services/storyWorldRules.ts
- Create: frontend/src/features/story/world-rule/WorldRuleOwnershipSummary.tsx
- Modify: frontend/src/features/story/EntityDetailPanel.tsx（只读取展示策略并接专属 editor）
- Create: frontend/src/features/story/world-rule/WorldRuleOwnershipSummary.test.tsx
- Test: tests/test_story_world_rule_ownership.py、tests/test_story_world_rule_api.py、frontend/src/services/storyWorldRules.test.ts
- Modify/Test: frontend/src/features/story/StoryPanel.test.tsx（经 StoryPanel 核验详情组合器和兼容提示）

**Interfaces:**

- presentation policy 为纯数据表，以规范 kind 返回可见 detail sections；不读取 API、不写业务状态。
- world 显示 world_rule 归属摘要；organization/faction 显示关系、事件、证据；place 显示关系、事件、证据，并保留人物对地点的认知摘要（它描述人物知道地点什么，不把地点当作人物 POV）；term 显示释义、别名和来源/引用；object 显示关系、事件、证据。
- event/thread/fact 的旧实体以兼容标记只读显示，并解释应在现有专用区域创建/维护；显式删除能力按既有删除功能保留。
- character 与 world_rule 的当前字段、区块、入口保持不变。

- [x] 测试六种 profile kind 各挂载自己唯一 editor，互不渲染其他 kind 的字段。
- [x] 测试 section policy 的新类型区块组合，并断言 character/world_rule 页面现状不退回通用模板；place 的认知区块作为具体作者用途保留，其他关联资料不默认显示。
- [x] world 详情通过 world-rule 专属读取查询显示绑定规则，不通过通用关系表模拟世界归属。
- [x] 测试旧 event/thread/fact 可从列表读取详情、保留删除入口、通用编辑入口不可用；POST entities 拒绝新建。
- [x] 先运行新增前端测试确认 RED，再实现 policy 和最小接线。
- [x] 运行 StoryPanel 聚焦测试与 typecheck；build 列入 Task 9。

### Task 9: 最终合同、文档与回归

**Files:**

- Modify: docs/superpowers/plans/README.md
- Modify: docs/DEVELOPMENT.md（只记录已实测阶段和阻塞）
- Modify: docs/FUTURE_WORK.md（仅当计划实现范围需要新增/关闭 TODO 时）
- Create: .planning/2026-10-04-story-material-type-profiles/task_plan.md
- Create: .planning/2026-10-04-story-material-type-profiles/findings.md
- Create: .planning/2026-10-04-story-material-type-profiles/progress.md

- [x] 对照设计逐项确认 13 kind、6 profile、alias 和 specialized 记录边界；相关展示策略与前后端用例覆盖了单一 canonical 数据和旧 ID/kind 兼容。
- [x] 运行新增 kind/profile/API/Markdown/StoryPanel focused pytest 与 `tests/test_story_state.py`；最终定向集合 **104 passed**。本次未运行完整 `tests/test_story_api.py`。
- [x] 运行各 profile editor、StoryPanel、service/state Vitest（**20 files / 187 passed**）、frontend typecheck 与 production build；临时 vault StoryFace 浏览器子集 **19 passed**。
- [x] 浏览器回归覆盖窄屏/宽屏布局、保存冲突和旧 kind 读取；这些相关场景通过。全项目浏览器门也已完整执行，但整体 **99 passed / 19 failed**，失败场景不属于资料档案面板的专属用例，不能记为全局通过。
- [x] 更新计划索引、开发档案与专项 progress，分清实现范围验证与全局门状态；复查文档与差异边界。计划验收状态见 Task 9 结论及 DEV-20261004-035。

#### Task 9 验收结论

资料类型专属模型、旧别名兼容、详情展示策略及相关编辑/保存/冲突路径的定向回归通过。完整浏览器门仍有 Agent/审批、对比度、小说工作流、阅读布局、重试和主题场景失败；这些失败保留为项目级回归问题，不纳入本资料类型计划的代码修复范围。因此“资料范围已验证”与“全项目浏览器门通过”是两个不同结论。

## 执行顺序与停点

Task 1 完成后依次执行 Task 2–7。每个领域 profile 都应能独立测试和回滚评审；一个领域失败时暂停该领域，不把另一个领域的字段或持久化迁入共享模块。Task 8 只在所有新编辑器可单独工作后接入详情。Task 9 用实际输出记录验收结果。过程中不提交或推送。
