# 作者故事资料模型与体验实施计划

> **For agentic workers:** 按 `executing-plans` 技能在当前已授权会话中逐阶段实施；每项先写针对性失败测试，再做最小实现。步骤使用 checkbox 跟踪。模块契约见 [设计说明](../specs/2026-10-03-author-story-materials-design.md)。

**Goal:** 在现有统一故事资料卡上补齐结构化人物档案、世界规则归属、项目自定义关系类型和按故事时点查看状态/依据的能力。

**Architecture:** 沿用唯一 `StoryStateStore` 初始化及 facade，把关系类型目录、人物档案、规则归属、时点投影分别放进专责规则/仓储模块；HTTP 和 React 页面只作 adapter/组合。Markdown 编解码各由映射 adapter 负责，状态写入继续使用项目隔离、revision/CAS 与当前同步回执。

**Tech Stack:** Python 3.12、SQLite、FastAPI、React、TypeScript、Vite、Vitest；无新 runtime 依赖。

## Global Constraints

- 保留全部现有工作树更改；不 reset、checkout、clean、重置 vault 或暂存/提交/推送。
- 所有新持久化记录都含 `project_id` 并使用服务端项目上下文；不得跨项目查找、写入或复用关系类型/资料 ID。
- 先在专责模块写红测，再实现；每阶段运行聚焦测试，最后跑前端 typecheck/build 与必要后端门。
- Markdown 是作者可读来源，Story SQLite 是结构化状态；不同领域不得互相借用 metadata、表单或 CRUD 入口。
- AI 提案保持待审/作者确认；未知写结果必须先对账；不运行真实 Provider canary。
- `StoryPanel`、`EntityDetailPanel` 只增加子组件接线，不追加领域规则、持久化逻辑或字段 schema。
- 所有控件有可见标签、加载/错误反馈和键盘焦点；宽屏使用现有容器，不造成窄屏横向溢出。

---

### Phase 1: 项目自定义关系类型目录

**Files:**

- Create `backend/story_relation_type_rules.py`：纯类型验证、ID 保留规则、端点组合检查。
- Create `backend/story_relation_type_repository.py`：项目目录 CRUD、revision/CAS、在用删除保护。
- Modify `backend/story_schema.py`：注册 `project_relation_types` 扩展表；此处只含 DDL 与幂等升级。
- Modify `backend/story_state.py`：加 facade 委托并让关系写验证/筛选解析器按当前 Store 解析自定义 ID。
- Modify `backend/story_relationship_repository.py`：通过 Store 解析器过滤关系类型，不自行加载目录。
- Modify `backend/http/routers/story_records.py`：让 GET 按当前项目合并 built-in/custom；增加 POST/PATCH/DELETE transport route。
- Modify `backend/story_rule_documents.py`：按当前项目目录解析关系 label/alias；不把目录 CRUD 塞进解析器。
- Modify `backend/story_record_markdown.py`：按当前项目目录把自定义关系 ID 格式化为作者显示名。
- Modify `frontend/src/services/story.ts`：增加明确 DTO 与 list/create/update/delete API，全部带 `project_id`。
- Create `frontend/src/features/story/relation-types/RelationTypeManager.tsx`：独立表单与目录管理、冲突及引用保护错误展示。
- Create `frontend/src/features/story/relation-types/relationTypeAvailability.ts`：纯端点类型过滤规则。
- Modify `frontend/src/features/story/EntityDetailPanel.tsx`：将 manager 和过滤器作为局部组件接入关系登记区。
- Create `tests/test_story_relation_type_catalog.py` 与前端关系类型管理/过滤定向测试；按需更新 `frontend/src/services/story.test.ts`。

**Interfaces:**

- `StoryStateStore.list_relation_types() -> list[dict]` 返回内置和当前项目自定义项。
- `StoryStateStore.create_relation_type(label, aliases, direction, source_kinds, target_kinds) -> dict`；`update_relation_type(type_id, expected_revision_id, changes) -> dict`；`delete_relation_type(type_id, expected_revision_id) -> None`。
- DTO：`id`, `label`, `aliases`, `direction`, `source_kinds`, `target_kinds`, `custom`, `revision_id`。内置类型原有字段保持兼容。
- `POST/PATCH/DELETE /story/relation-types[/{type_id}]` 必须解析 query `project_id` 并通过 `get_story_store(project_id)` 获取 Store。
- 删类型时只要同项目 `relationships` 中存在引用就返回稳定 409；端点限制不符合时后端拒绝写入。

- [x] RED：在 `tests/test_story_relation_type_catalog.py` 写 project A/B 隔离、端点限制、CAS 和“在用不可删”用例；增加 API CRUD 投影用例。
- [x] RED：前端 service 用例断言 URL 带 project_id、DTO 校验失败被显示；纯函数用例断言可用端点过滤。
- [x] 运行这些新用例，确认因当前没有目录/路由/过滤功能而失败。
- [x] 在 extension schema 添加项目目录表；在规则模块验证别名/名称、方向、资料种类并保留 built-in 命名空间。
- [x] 在独立 repository 完成项目范围 CRUD/CAS/引用保护；Store facade 和 relationship repository 只添加委托调用。
- [x] 加 API transport 和自定义 label 的 Markdown 往返解析；确保无自定义关系时 built-in 输出字节/ID不变。
- [x] 实现前端项目关系类型管理器及可用类型过滤；EntityDetailPanel 只挂入组件和传入端点类型。
- [x] 重跑后端关系目录聚焦测试与 `tests/test_story_state.py`、前端关系管理/Service 聚焦测试及 typecheck。完整 `tests/test_story_api.py` 因 Windows asyncio `socketpair()` 阻塞未运行。

### Phase 2: 世界规则所属世界

**Files:**

- Create `backend/story_world_rule_ownership.py`：读取/绑定/解除的规则与项目/类型校验。
- Create `backend/story_world_rule_markdown.py`：只处理 `所属世界` 字段的解析和格式化。
- Modify `backend/story_schema.py`：注册 `story_world_rule_owners`，每条规则至多一个主世界。
- Modify `backend/story_state.py`：增加 Store facade；不把绑定逻辑塞进 `story_relationship_repository.py`。
- Modify `backend/http/routers/story_records.py`：增加专用 GET/PATCH 归属接口；错误翻译复用既有 helper。
- Modify `backend/story_rule_documents.py`：解析 world-rule block 的可选所属世界字段，不改变通用关系类型。
- Modify `backend/story_record_markdown.py`：在生成 world-rule block 时输出所属世界显示名。
- Create `frontend/src/features/story/world-rule/WorldRuleBindingSection.tsx`：加载项目世界、绑定/清除、冲突/错误反馈。
- Modify `EntityDetailPanel.tsx`：只在 `world_rule` 卡片挂载归属 section。
- Create `tests/test_story_world_rule_ownership.py` 和对应 React/API 测试。

**Interfaces:**

- `GET /story/entities/{rule_id}/world-owner?project_id=` 返回 `{owner_world_id: string | null, owner_world: StoryEntityOption | null}`。
- `PATCH` 同一路径接收 `{owner_world_id: string | null, expected_revision_id: string}`；空值解除绑定。只接受同项目 `world_rule` 与 `world`，并令规则 revision 前进后同步 Markdown。
- 删除仍被规则绑定的世界返回 409，要求作者先解除；旧的未归属世界规则不自动修改。

- [x] RED：测试错误实体类型、跨项目 owner、错误 revision、解绑和被绑定世界删除保护。
- [x] RED：测试旧 world Markdown 无 owner 保持可解析、新 owner 字段同步后可往返。
- [x] 实现独立归属仓储/规则及 schema；通过 Store facade 和专用 router 暴露，不调用通用 relationship CRUD。
- [x] 实现 Markdown 映射 adapter 与规则详情选择器；只作 EntityDetailPanel 子组件接线。
- [x] 重跑归属后端与 Markdown 同步测试、前端组件测试及 typecheck/build。

### Phase 3: 结构化人物档案

**Files:**

- Create `backend/story_character_profile_rules.py`：六字段 schema、长度/类型校验、规范化。
- Create `backend/story_entity_profile_repository.py`：人物档案表读写；档案保存和 entity revision CAS 在同一事务。
- Modify `backend/story_schema.py`：注册 `story_entity_profiles`，没有档案的旧实体不回填。
- Modify `backend/story_state.py`：增加 profile facade，其他 entity repository 继续只处理通用实体字段。
- Modify `backend/http/routers/story_records.py`：增加专用人物档案 GET/PATCH；同步失败沿用 `outcome_unknown` 语义。
- Create `backend/story_character_profile_sync.py`：协调档案保存与 Markdown 同步；不把文件 I/O 塞进档案仓储或 HTTP 路由。
- Create `backend/story_profile_markdown.py`：人物字段键与 Markdown named block 之间的纯映射。
- Modify `backend/story_rule_documents.py`：用纯映射 adapter 解析人物 block 字段；旧摘要/手写文本不自动拆分。
- Modify `backend/story_record_markdown.py`：把六项人物档案字段写入对应人物 block。
- Create `frontend/src/features/story/character-profile/CharacterProfileEditor.tsx` 与 `characterProfileFields.ts`。
- Modify `EntityDetailPanel.tsx`：只将编辑状态和保存回调接入人物档案子组件。
- Create `tests/test_story_character_profile.py`、对应 API/component tests、更新 story client 类型测试。

**Interfaces:**

- 档案对象 `CharacterProfile = { gender?: string; appearance?: string; personality?: string; preferences?: string; goals?: string; background?: string }`；空白字段被规范化为空缺字段。
- `PATCH /story/entities/{entity_id}/profile?project_id=` 接收 `{profile, expected_revision_id}`；只接受 `kind=character`。
- Markdown 使用人物 block 字段名“性别、外貌、性格、偏好、目标、经历”；`summary` 继续作为人物总体简介。
- 事实、故事时点状态、人物认知和披露不能成为 profile 字段。

- [x] RED：覆盖字段规范化/长度上限/非人物拒绝/项目隔离/CAS/空字段清理/Markdown 往返；新增用例在规则、仓储和 Markdown mapper 缺失时失败。
- [x] 实现纯 schema 与独立档案 repository；将 entity revision 更新与 profile upsert 放入同一事务。
- [x] 暴露类型化 HTTP DTO 和 Markdown adapter；通用 `metadataRows` 不显示 profile 内部 ID/JSON。
- [x] 新建专责人物档案编辑器，字段保持可空、渐进填写；编辑失败保留草稿。
- [x] 跑 profile 聚焦后端/前端测试、`tests/test_story_state.py`、前端 typecheck/build；HTTP handler 用直接路由用例覆盖。完整 `tests/test_story_api.py` 因 Windows asyncio `socketpair()` 阻塞未运行。

### Phase 4: 故事时点状态与资料依据

**Files:**

- Create `backend/story_timeline_projection.py`：只读组合某资料、某 `StoryPosition` 的关系 episode 与事件投影；不新建持久化表。
- Modify `backend/http/routers/story_records.py`：增加只读时点 projection route，校验资料和时点都属于当前项目。
- Modify `frontend/src/services/story.ts`：定义 `StoryEntityTimeline` DTO 与 fetch function。
- Create `frontend/src/features/story/entity-timeline/EntityTimelineSection.tsx`：时点选择、已发生/计划、关系阶段、章节映射及证据显示。
- Create `frontend/src/features/story/entity-timeline/evidencePresentation.ts`：只处理来源/定位/引文展示结构，不生成证据。
- Modify `EntityDetailPanel.tsx`：传入 entity/project/open-source 回调并挂载只读子组件。
- Create `tests/test_story_timeline_projection.py` 与前端 timeline/evidence 测试。

**Interfaces:**

- `GET /story/entities/{entity_id}/timeline?project_id=&position_id=` 返回该故事时点有效的关系 episode、绑定此位置的事件、各自原有 evidence 和 coverage counts。
- 时点对应章节时并列显示 chapter title/position label；不得按 manuscript ordinal 猜 story chronology。
- 无位置关系/事实留在明确标记的“未标时点”区；无证据标记未登记；`planned` 与 `occurred` 使用不同状态标签。
- 此 view 是 author-side，保留现有 service 的项目隔离；不代替 POV 与 reader disclosure projection。

- [x] RED：覆盖项目隔离、位置范围、计划/已发生区分、无时点和空证据语义；新 projection 与 route 用例在相应模块/路由不存在时失败。
- [x] 实现组合投影模块与纯路由 adapter，复用现有 repositories 的只读查询。
- [x] 实现独立时点/依据 UI，来源点击只调用已有 source-open 契约并显示 locator/quote。
- [x] 验证键盘选择、empty/loading/error 状态、560px 和宽屏布局；不横向溢出。孤立 Playwright 用例覆盖键盘选择与 560/1600px 内容宽度。
- [x] 跑投影聚焦测试、前端 typecheck/build 与浏览器核对；本机 Playwright 只使用临时 vault。

### Phase 5: 文档、状态与最终验收

**Files:**

- Modify `docs/FUTURE_WORK.md`：为该新用户目标增加 TODO-016 并准确记录状态。
- Modify `docs/DEVELOPMENT.md`：每个完成阶段只增一条 `DEV-YYYYMMDD-NNN`，记录命令、结果、阻塞和未验证内容。
- Modify `docs/superpowers/plans/README.md`：链接本设计和活动计划，所有旧计划事实保持原状。
- Modify `.planning/2026-10-03-author-story-materials/{task_plan,findings,progress}.md`：持续记录阶段、发现和确切验证结果。

- [x] 对照设计说明逐条检查所有字段和职责边界；路由、Store facade、详情页仅接线，领域实现留在专责模块。
- [x] 跑 Windows `.venv\\Scripts\\python.exe` 的 StoryState 与新增聚焦后端测试、前端 61 项聚焦测试、typecheck/build；完整 `tests/test_story_api.py` 未运行，直接路由测试覆盖新增 transport。
- [x] real-vault guard 未运行：本次未改 `backend.main`/`main.config`，新增 API 测试不创建 TestClient；测试数据均使用 `tmp_path` 或 Playwright 临时 vault。
- [x] 检查 `git diff --check`、`docs_anchor_check.py`；将环境未运行项如实列于开发档案。
- [x] 8765 重启后 OpenAPI 确认新 timeline API 已加载；人物档案先前已在 live 页面读取核对；时点组件由临时 vault Playwright 端到端核对。关系类型/世界归属未额外做 live 手工复核。
- [x] 完成 DEV-010–014 记录及 TODO/README 状态同步；工作树保留未暂存，不提交、不推送。
