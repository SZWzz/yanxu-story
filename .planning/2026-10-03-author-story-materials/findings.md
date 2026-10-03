# 作者故事资料完善：发现与证据

## 当前目标

按用户要求先在仓库写计划，再开始实施；模块职责须清楚，禁止把资料模型、归属关系、关系类型目录和界面编排混写到一个大型组件/模块中。

## 初步源码证据（待本轮复核接口）

- `docs/FUTURE_WORK.md` 的 TODO-004 已明确统一卡片与作者流程；TODO-005 将人物字段候选标为待验证，不允许把事实、事件时点、人物认知或披露塞入 entity metadata。
- `backend/story_state_base.py` 集中定义固定 `RELATION_TYPES` 和 `canonical_relation_type`；`backend/http/routers/story_records.py` 的 `/story/relation-types` 只枚举该常量。自定义类型应归入项目关系类型目录服务，不应扩大基础语义模块职责。
- `backend/story_rule_documents.py` 从 Markdown 提取 `world`/`world_rule` 记录；当前 rule DTO 未见 owning world ID。规则所属世界应有单一专责归属模型/服务与专用 UI 选择，不复用通用关系登记表单。
- `frontend/src/features/story/EntityEditorFields.tsx` 目前按类型显示简介输入；人物常用设定未拆成可维护字段。`EntityDetailPanel.tsx` 读取 metadata 行但不提供编辑，且承担详情编辑及多类关联区块；实施时应拆出类型字段编辑器和独立资料区块。
- 既有实体仓储支持项目隔离、revision/CAS、metadata 与 Markdown source stamp；实施须沿用现有保存/同步入口，避免引入第二份权威或绕过并发语义。
- 工作树包含大量既有用户 WIP；分支 `codex/figma-frontend-proposal`。只允许对本目标必需的专责文件做窄范围改动，不重置、不批量格式化、不碰相邻 WIP。

## 本轮已复核的实现边界

- 当前未提交重构已把实体、关系、位置、事实、事件、认知等存储委托到各自 `backend/story_*_repository.py` 模块；`backend/story_state.py` 是兼容 facade；扩展表统一由 `backend/story_schema.initialize_extension_schema` 初始化。新增领域操作应遵循“独立规则/仓储模块 + facade 委托 + router HTTP 映射”，不可加进基础词表文件/大 StoryState 类实现细节。
- 关系 endpoint `GET /story/relation-types` 位于 `backend/http/routers/story_records.py`，当前返回固定 built-in 常量。关系写验证在 Store `_validate_relationship_values`，写仓储位于 `story_relationship_repository.py`。关系类型支持需要项目级目录仓储、纯规则解析，以及兼容 API schema；类型不能只加到前端下拉。
- 扩展 schema 不采用集中 schema version bump；`backend/story_schema.py#initialize_extension_schema` 负责幂等创建/升级扩展表。关系目录新表可以由专用 schema 常量/迁移函数导入并在此注册。
- 现有关系/事实/事件已携带 evidence；章节时点由 `StoryPositionRow`、关系 episode、认知和事件承担。详情已有 evidence 与位置相关区块；待计划限定在投影/呈现，不创造第二个 timeline 或 evidence 数据库。
- `backend/story_rule_documents.py` 中世界规则的 Markdown 解析为无稳定字段的 bullet，目前 `_world_rule_entity` 转换也未返回 owning world。规则归属若实施，应提供专用字段/API/组件，并由 Markdown mapping adapter 单独读取/输出，不混用通用关系登记。
- Markdown 写侧实际属于拆出的 `backend/story_record_markdown.py`；它定义 `_story_entity_document_block` / `_story_relationship_document_block`，规则文档读侧属于 `backend/story_rule_documents.py`。新档案/归属字段必须经纯映射 adapter 接入这两端，不能把解析、文件 I/O 或关系 label 规则塞到 facade `story_knowledge.py`。
- `StoryStateStore._validate_relationship_values` 仍包含内置方向和端点类型校验；自定义类型实现需将此规则解析委托到纯 `story_relation_type_rules.py`，保留 facade 方法签名与 built-in 边界。
- SQLite 连接开启外键；关系/事实对子实体使用实体删除级联。新 profile 表应随人物实体删除；世界归属删除世界前须阻止有绑定的删除，避免静默清空作者裁定。
- 时点底层已有 `story_positions`（可选 chapter_id/ordinal）、`relationship_episodes`（故事时点阶段）和 `story_events.position_id`；ordinal 空值合法且故事顺序不等于章节顺序。投影只组合这些现有记录，不派生缺失的顺序。
- 当前 `EntityEditorFields.tsx` 管基本名称/简介，详情 metadata 显示区只读；人物扩展表单应单独定义 field schema/component，变更继续走 `update_story_entity_record` 的 revision/CAS 和文档同步流程。
- 初始复核时 `docs/DEVELOPMENT.md` 最新记录为 DEV-20261003-009；本轮实施与审查修正后新增 DEV-20261003-010–014，TODO-016 状态同步为已实施完成。旧 TODO-004/005 与其历史退出结论未改写。
- 仓库与用户指令要求先写失败测试再实现；`backend/story_schema.py`/router TestClient 相关改动还要考虑仓库要求的 real-vault guard 与当前 8765 活服务并发条件。当前环境是 Windows；仓库声明 `.venv/bin/python`，具体可用性待实测并如实记录。

## 需在计划前复核

1. 实际运行的故事状态 facade、DB migration/仓储入口以及模块现有拆分职责。
2. world_rule Markdown block 的稳定标识和可兼容迁移空间。
3. 关系类型读/写 API 的现有项目上下文注入方式、前端加载缓存边界。
4. 章节时点/事实/证据的现成服务与投影，区分可复用的只读呈现和需要新建的作者写入功能。
5. 当前计划索引对 active/closed plans 的约定及最新 DEVELOPMENT 状态。

## 决策基线

- 自定义关系类型是项目级配置，固定内置类型继续兼容，项目边界由当前服务端 `project_id` 决定。
- 世界规则一条记录拥有一个可空的主归属世界；不自动猜测/迁移现有规则归属。用户尚未回答能否多世界绑定，故先采用一个主归属世界以维持明确语义，并将其作为计划内需核对的产品假设而非静默数据迁移。
- 人物字段采用可选结构化字段，保留已有 summary；未知/未填写与否定状态分开。
- 章节时点状态和原文依据继续由既有事件/事实/知识/证据模块管理；实体档案仅组合展示入口，不复制第二份事实存储。

## 阶段 A/B 实施证据补充

- 项目关系类型目录已落在 `story_relation_type_rules.py`、`story_relation_type_repository.py`、扩展 DDL、专用 API、前端 `relation-types/` 子模块；通过 Store facade 接线。后端聚焦 7 项、前端聚焦 49 项，typecheck 通过。
- 世界规则所属世界已落在 `story_world_rule_ownership.py`、`story_world_rule_markdown.py`、专用 owner 表与 world-rule 子组件；删除保护在实体删除仓储通过领域模块委托。后端聚焦 12 项、前端聚焦 52 项，typecheck 通过。
- Windows 沙盒中标准库 asyncio 的 Windows event loop 创建 socket pair 会阻塞，因此完整 TestClient 启动目前不可用；API 聚焦测试使用直调无 await 的路由协程，没有把该环境阻塞算作产品测试通过。
- 当前人物档案实施继续使用分模块布局：纯规则、专用 profile repository、独立 schema、纯 Markdown 字段映射、独立同步协调器、专用 API transport、前端 character-profile 子目录；页面与 facade 只委托/挂载。

## 阶段 C/D 实施证据补充

- 人物档案由六字段纯规则、独立 profile repository/schema、Markdown mapping、独立 sync coordinator、专用 API 和 `character-profile/` 表单组成；简介保留在通用 entity summary。后端聚焦 7 项通过；8765 live 页面读取已选项目的示例人物空档案，表单未保存、不改动作者资料。
- 时点投影位于 `story_timeline_projection.py`，只调用既有 Store 查询；专属前端子模块负责选择、加载状态和证据呈现。entity detail 只挂载两个子模块；路由仅 transport/adaptation，Store facade 仅委派。
- 最终合并后端聚焦回归 **43 passed**（包括 `tests/test_story_state.py`）；前端聚焦 **61 passed / 7 files**，typecheck、production build 通过，隔离 Playwright timeline 用例 **1 passed**。生产 bundle 的 >500 kB chunk 为既有提示。
- 完整 `tests/test_story_api.py` 未运行：Windows asyncio TestClient 建立 socketpair 时挂起；新 API 用直接 route handler 测试覆盖。浏览器 E2E 使用临时 vault，关系目录/世界归属未额外做 live 手工复核。
- 模块硬约束复核：领域规则、专责仓储、Markdown adapter/sync、HTTP transport、前端 feature 各守职责；主详情组件只组合和回调接线；没有创建第二份时点/证据存储。

## 独立审查修正

- 审查发现 `StoryStateStore._validate_relationship_values` 仍实现关系领域规则，现已搬至 `story_relationship_validation.py`，facade 保留签名与调用兼容但只委托。
- 审查发现世界归属 linked-Markdown 写入在 `story_record_markdown.py`，现已移到 `story_world_rule_sync.py`；HTTP route 调用专责 coordinator，通用 Markdown 的实体处理仅委托 owner 解析/应用，owner 字段展示继续使用纯 `story_world_rule_markdown.py` mapper。
- 审查发现 relation type aliases/source/target kinds 为标量时会冒泡 `TypeError`；纯规则现在将非 iterable、字符串/字节和映射输入转为 `StoryStateError`，HTTP 映射为 400。
- 三类问题均先有聚焦红测。最终领域/拆分合同 **171 passed**，前端 **61 passed**，build/typecheck 与隔离浏览器 **1 passed**。`.venv\Scripts\python.exe scripts\docs_anchor_check.py` exit 0（2848 anchors：715 OK、404 无从判断、1729 上游不可核对）；`git diff --check` exit 0，仅有 LF/CRLF 提示。8765 已重启，OpenAPI 200 并确认 profile/timeline 路由已加载；关系目录/世界绑定未额外 live 手工复核。
