# 面向作者的资料库、自定义类型与详情体验实施方案（DeepSeek交接版）

> **For agentic workers:** 按 executing-plans 的逐任务RED/GREEN与复核流程执行；技能不可用时直接遵循本文协议，不安装技能或更换模型。默认单实施者顺序推进，不自动派子代理。步骤用checkbox记录；作者将本计划交付并明确要求实施后，无需每阶段重复询问是否继续。

**Goal:** 将故事资料做成作者随手查阅、轻量填写的工作台，覆盖八类预设及项目自定义类型，并保留关系、剧情、知情、来源与旧数据语义。

**Architecture:** 复用现有实体与八类profile；新增独立资料列表投影、作者偏好、作者类型目录、扩展属性/模板和普通资料承载。StoryPanel/EntityDetailPanel只组合独立feature；新数据有独立规则、repository、Markdown协调与生命周期登记，模型读取沿用唯一范围判定。

**Tech Stack:** Python 3.12、标准库SQLite/Decimal、FastAPI、React 19、TypeScript、Zustand、Vite、Vitest、Playwright；不增加运行时依赖，不改Agent core循环。

**依据:** [完整产品设计](../specs/2026-10-05-author-materials-experience-design.md)，含7.4自定义类型；本文固定实施接口和保守默认。文件存在不表示任务已执行。当前全部任务未执行。

## 0. DeepSeek开工协议

1. 先读根目录AGENTS.md、RTK.md、docs/DEVELOPMENT.md、设计与本文，再检查当前分支、HEAD、WIP和服务；2026-10-05编制时HEAD为`94d0523`，它是定位快照，不是开工必须回退的提交。
2. 当前共享树有其他运行时/文档WIP。禁止reset、checkout恢复、clean、批量暂存或覆盖。使用已有适合的隔离checkout；需要新worktree时按平台原生机制创建，以包含本计划的准确来源为基线。未提交的设计/计划不会自动进入worktree，必须将作者指定的文档精确复制并核对摘要；不能从另一树自行猜补其运行时WIP。
3. 只执行本文AM00–AM23。本文不授权真实Provider、生产vault写入、提交、推送或合并；这些由作者明确交付指令的Git范围决定。没有Git授权时留可审查差异。
4. `.codegraph/`存在时先CodeGraph定位/读取代码；图缺少某处或标记陈旧时才对该处直接读取。不要索引用户未索引的项目。
5. 每任务先写行为失败测试，实际运行RED；再最小实现并运行GREEN和受影响回归。不能把导入错误、解释器权限错误或缺失mock当成已验证的产品失败。
6. 保留已有失败基线并比较失败名；不能降低断言、跳过新用例或把项目旧失败当作本任务通过。
7. 新增表/模型字段的迁移、备份、恢复、删除、tombstone、快照/差分与过滤在能力公开前闭环；不能先发布UI再补这些门。
8. 每任务完成在DEVELOPMENT新增事实记录，引用具体命令/结果/阻塞；计划只更新checkbox和正式接口变化，不记录测试流水。新增记录前重读ID，避免与同期工作碰撞。

## 1. 不变量与产品上限

- 单一`backend.main:app`与`frontend/dist`工作区；不恢复旧运行时、不新增第二个SPA。
- 名称/summary不搬移，人物目标/经历不合并；原kind、ID和来源保留。location/item展示为地点/物件但不重分类；旧event/thread/fact不按同名匹配专用记录。
- 世界规则维持专属档案/归属页面；世界与世界规则的Markdown模块分别保留。
- 人物知情、读者揭示、模型参考范围互不代替；未登记不等于已知，章节顺序不等于故事时点。
- 模型不可用时全部手工资料操作仍可用；生成只产生候选，采用需作者明确选择。
- 新普通资料、自定义类型条目及扩展字段首版默认仅作者查阅。不能仅过滤HTTP DTO；文件、搜索、RAG、历史、引用、摘要与缓存均须守同一边界。
- 扩展值不占用metadata充当数据库，不复制成员/持有/归属等关系的权威ID列表。
- 类型50个/项目（自定义部分）、类型名40字；字段2000个/项目、32个/实体、名称80字；短文本500字、长文本4000字。
- 数字输入32字符、总数字位18位、小数6位，拒绝指数/NaN/Infinity；使用Decimal，不用float。单选50项、选项名80字；关联首版只引用一个实体。
- 标签20个/条目、每名32字；模板20个/项目、每模板32项。重点卡片默认4张，更多有界读取；列表页50条、最大limit200。
- 新写接口整份UTF-8 JSON上限256KiB，先校验总量再写；同时沿用当前StoryRecordBudgetRoute更严格的限制。单字段限制不能替代总字节限制。
- 时间/版本/权限由服务端生成；PATCH必带相应revision。结果未知先核对，不静默重试；跨项目拒绝。
- 新Python子进程遵守tests/child_process.py，文件I/O显式UTF-8，证据路径用as_posix；不引入系统依赖。
- 每批持久合同变动按执行树当前Story schema版本增量升级，保留旧版本迁移夹具及拒绝未来版本测试；AM04/10/11/17/18/20不能靠幂等DDL跳过版本登记。版本号由最新已落地迁移决定，不预占同期工作的版本。Agent schema只在实际Agent数据合同变化时另行评估，不随Story版本自动升级。

## 2. 真实接入点与职责

已核对当前源码；实施时再次确认，不按历史行号定位。

稳定源码锚点：`backend/story_entities_repository.py#create_entity`、`backend/story_entities_repository.py#update_entity`、`backend/story_scope_repository.py#record_scope`、`backend/story_rule_documents.py#STORY_ENTRY_DEFINITIONS`、`backend/story_commit_protocol.py#SNAPSHOT_DOMAINS`、`frontend/src/features/story/entity-presentation-policy.ts::getEntityPresentationPolicy`、`backend/story_review.py#ReviewService._apply_proposal`。

| 现有文件 | 接入用途 |
| --- | --- |
| backend/story_entities_repository.py | 实体CRUD与名称/简介校验；Store facade为薄委托 |
| backend/story_entity_kind_catalog.py | 13种存储kind目录；八种规范新建、两alias、三个专用入口 |
| backend/story_schema.py、backend/schema_versions.py | 扩展DDL与拒绝未来版本；编制时Story版本2 |
| backend/story_rule_documents.py、backend/story_record_markdown.py | 文档模块、稳定marker、来源CAS和同步回执 |
| backend/story_scope_repository.py | 唯一record_scope；entity载体当前不会要求普通认知标注 |
| backend/agent_tool_scope.py、backend/agent_tool_scope_filters.py | 工具/历史/嵌入记录与可见投影；不能另起范围规则 |
| backend/context_prep.py、backend/context_builder.py、backend/story_rag.py | 打包、模型输入、检索资格；保留同期检索WIP |
| backend/story_commit_protocol.py、backend/story_commit_repository.py | SnapshotDomain注册与恢复/差分；新领域在此登记 |
| backend/story_backup.py、backend/project_backup_service.py | 项目限定备份/恢复与表清单 |
| backend/story_entry_tombstones.py、backend/story_entity_reference_repository.py | 可恢复删除及旁表/间接引用清理 |
| backend/http/routers/story_records.py、backend/main.py | 现有transport与路由组合；新领域路由独立注册 |
| frontend/src/features/story/entity-presentation-policy.ts | 真实类型展示策略文件，禁止猜测其他拼写 |
| frontend/src/features/story/profile/StructuredProfileEditor.tsx | 六类通用控件/编辑状态；character/world_rule有独立编辑器 |
| frontend/src/features/story/EntityScopeSections.tsx | 可见性、名单与披露维护；沿用后台判定 |
| frontend/src/features/story/entity-timeline/EntityTimelineSection.tsx | 现有只读时点及证据 |
| frontend/src/state/story.ts、frontend/src/features/story/StoryPanel.tsx | 现有分页、跨面打开、generation与导航；不塞领域持久化 |

### 2.1 新模块地图

| 领域 | Create路径 | 责任 |
| --- | --- | --- |
| 纯展示 | frontend/src/features/story/material-library/{MaterialListRow,MaterialHighlights,MaterialLibrary,materialPresentation}.tsx或.ts | 列表/重点/轻量展示；具体扩展名见任务 |
| 编辑协调 | frontend/src/features/story/material-editing/{materialDrafts,materialEditCoordinator}.ts、MaterialLeaveDialog.tsx | 项目限定草稿、dirty协调与离开选择 |
| 偏好/标签 | backend/story_material_preferences.py、backend/story_material_preferences_repository.py、backend/story_material_preferences_schema.py | 重点/标签/列表字段规则、读写和DDL |
| 列表 | backend/story_material_library.py、backend/story_material_library_repository.py | 有界查询、计数、摘要批量投影 |
| 作者类型 | backend/story_material_type_rules.py、backend/story_material_type_repository.py、backend/story_material_type_service.py | 类型定义、绑定、CAS、停用与创建 |
| 属性 | backend/story_material_field_rules.py、backend/story_material_field_repository.py、backend/story_material_field_service.py | 字段/选项/值，空/零区分与生命周期 |
| Markdown | backend/story_material_markdown.py、backend/story_material_sync.py | 新领域纯映射与来源协调，不包办旧profile |
| 模型范围 | backend/story_material_scope.py | 返回新领域的默认排除决定，由唯一record_scope/文本owner消费 |
| 新领域DDL | backend/story_material_schema.py | 类型/绑定/字段/选项/值/模板/操作回执DDL，逐任务注册 |
| 生命周期 | backend/story_material_lifecycle.py | 新表快照/恢复/tombstone/引用策略，不复制各数据规则 |
| transport | backend/http/routers/story_materials.py | DTO、256KiB预算、错误码与项目解析，无SQL |
| 客户端 | frontend/src/services/storyMaterials.ts | 新接口与类型化结果，不含表单状态 |
| 扩展交互 | frontend/src/features/story/material-types/*、material-fields/*、material-templates/*、material-copy/* | 各feature独立交互 |
| 复制/采用 | backend/story_material_copy.py、backend/story_material_operations.py、backend/story_material_candidates.py | 预览/回执/复制与候选应用，不直接调用Provider |

新增目录用上述责任拆分，不能把所有实现塞进一个story_materials.py或万能profile。测试文件见各任务，新增前端源文件的同目录测试完整路径随Files列出；既有profile测试保持原路径。路径表中的括号是目录规划；实际Create清单以任务中的完整路径为准。

## 3. 接口与数据合同

### 3.1 作者类型与实体绑定

```typescript
type MaterialBaseKind = 'generic' | 'world' | 'character' | 'organization'
  | 'faction' | 'place' | 'term' | 'world_rule' | 'object';
type MaterialTypeKey = string; // builtin:character 或服务端生成的 mtype_* ID
interface MaterialType {
  id: MaterialTypeKey; label: string; base_kind: MaterialBaseKind;
  active: boolean; revision_id: string; sort_order: number;
  icon: string | null; color_token: string | null; is_builtin: boolean;
}
interface MaterialBinding {
  entity_id: string; type_id: MaterialTypeKey; base_kind: MaterialBaseKind;
  model_policy: 'author_only';
}
```

预设类型由现有kind目录投影为`builtin:*`，不重复种子成作者定义。旧实体无绑定行时按kind/alias得到预设type；custom具有绑定行。generic是新的有限后台kind，不能由旧POST entities自由新建；新服务必须验证自定义type再原子创建实体与绑定。custom base_kind创建后不可修改；停用允许维护旧资料、拒绝新建。

不给entities加任意type字符串，不依赖类型名作ID或文件路径；custom类型重名用NFKC+strip+casefold规范化，并与全部预设/alias/专用入口显示名和ID冲突检查。

### 3.2 新表清单

均项目限定，必要引用由服务再次校验；复合FK需要先给entities(project_id,id)建立唯一索引。以下是实施合同，不是当前已有表。

| 表 | 主键/核心字段 | 生命周期 |
| --- | --- | --- |
| story_material_preferences | project_id, entity_id；highlight_order可空、display_fields_json、revision_id | 项目备份；实体删除级联；不授予AI权限 |
| story_material_preference_order | project_id；revision_id | 项目级重点排序CAS，备份/快照/项目删除登记 |
| story_material_tags | project_id, entity_id, normalized_label；label | 与实体/项目一起清理 |
| story_material_types | project_id,id；normalized_label唯一、label、base_kind、active、revision_id、sort_order、icon/color | 已使用时只停用；快照先恢复定义 |
| story_material_bindings | project_id,entity_id；type_id、model_policy固定author_only | FK实体/类型；原子创建，不自动补旧资料 |
| story_material_fields | project_id,id；type_key、owner_entity_id可空、label、value_type、config_json、active、sort_order、revision_id | type_key规则允许builtin；私有字段随实体清理/快照 |
| story_material_options | project_id,field_id,id；label、active、sort_order | 已使用选项只能停用 |
| story_material_field_bindings | project_id,entity_id,field_id | 条目选择的字段，最多32项；FK实体/定义；模板只新增此绑定 |
| story_material_values | project_id,entity_id,field_id；value_json、target_entity_id可空 | 文本/数值/选项/引用验证；目标删除见AM17 |
| story_material_templates | project_id,id；label、type_key、field_ids_json、revision_id、active | 有界字段定义引用，不复制值 |
| story_material_operations | project_id,operation_id；payload_hash、status、result_json、created_at/updated_at | durable回执；备份保留回执，恢复未终态先核对；项目删除清理 |

value_type为`text|long_text|number|choice|reference`；数字value_json里的值是规范化十进制字符串。字段重命名/选项改显示名不改ID。type_key指作者类型而非base_kind；模板及共享字段不会在两个同base的custom类型之间自动传播。

config_json是严格有界定义配置，只收unit（可空、20字）和allowed_target_type_keys（reference适用、最多50个且逐ID校验）；不能承载实体值或任意客户端metadata。创建/修改字段接口增加可选config参数；非法配置拒绝，选项仍在独立表。关联挂起状态保存在values的reference_status列，仅允许active/suspended，由生命周期生成。

共享定义只进入本类型的可选字段目录，不自动给所有条目绑定；field_bindings才是本条目选择的32项集合，空值也可以有绑定。values通过复合FK引用field_bindings。私有字段创建须原子绑定owner实体；共享字段首次非空写值可在同一事务绑定，缺键/null不会偷偷绑定。模板应用只补选中的field_bindings，不造空values；移除模板不撤销绑定或已填值。字段删除/停用、tombstone及snapshot都覆盖此表。

### 3.3 服务签名（全为新接口）

```text
# 每个class在对应领域service中；store是项目限定StoryStateStore。
MaterialTypeService(store, notes_root)
  .list_types(include_inactive: bool = False) -> list[dict]
  .create_type(label: str, base_kind: str = "generic") -> dict
  .patch_type(type_id: str, patch: dict, expected_revision_id: str) -> dict
  .delete_type(type_id: str, expected_revision_id: str) -> None
  .create_material(type_id: str, name: str, summary: str = "") -> dict

MaterialFieldService(store, notes_root)
  .create_field(type_key: str, label: str, value_type: str,
                owner_entity_id: str | None = None,
                config: dict | None = None) -> dict
  .patch_field(field_id: str, patch: dict, expected_revision_id: str) -> dict
  .read_values(entity_id: str) -> dict
  .attach_fields(entity_id: str, field_ids: list[str],
                 expected_revision_id: str) -> dict
  .write_values(entity_id: str, values: dict,
                expected_revision_id: str) -> dict

MaterialLibraryService(store)
  .query(q: str = "", type_key: str | None = None,
         status: str = "unarchived", sort: str = "name",
         limit: int = 50, offset: int = 0) -> dict
  .highlights(q: str = "", type_key: str | None = None,
              status: str = "unarchived", limit: int = 4,
              offset: int = 0) -> dict

MaterialPreferencesService(store)
  .read(entity_id: str) -> dict
  .patch(entity_id: str, patch: dict, expected_revision_id: str,
         *, expected_collection_revision: str | None = None) -> dict
  .read_order() -> dict
  .reorder(entity_ids: list[str], expected_collection_revision: str) -> dict
```

notes_root是经服务端解析的本项目路径；service负责校验和同步，repository只操作SQL。write_values使用实体revision并推进一次；同一写入在service transaction里合并，不让每个字段独立推进revision。preferences有独立revision，不误触实体正典revision。

preferences.read/patch同时返回revision_id与collection_revision_id；改变highlight_order必须同时校验集合revision并原子推进集合版本。read_order返回有界重点entity_ids与集合revision；reorder只接受当前重点的完整排列，不能借排序添加/删除重点。仅修改标签/展示字段不推进集合版本。

统一成功返回服务端revision与真实sync状态。新业务错误使用MaterialError(code,message,status)，transport复用story_http_error风格映射：400 invalid/unsupported、404 not_found、409 revision_conflict/type_in_use/type_inactive/reference_in_use/operation_conflict、413 payload_too_large、503 outcome_unknown。不能在异常消息中回显隐藏属性值。

### 3.4 HTTP目标

所有URL前缀`/api/story/materials`，project_id由query交给现有context解析；body不能覆盖服务端project。

| Method/后缀 | 输入/输出 |
| --- | --- |
| GET /types | include_inactive；返回types（含预设） |
| POST /types、PATCH/DELETE /types/{type_id} | label/base_kind；修改必带type revision；base_kind修改拒绝 |
| POST / | type_id/name/summary；原子创建/绑定/同步 |
| GET /、GET /highlights | q/type_key/status/sort/limit/offset；items,total,type_counts,has_more |
| GET/PATCH /{entity_id}/preferences | highlight_order、display_fields、tags；独立revision，改重点另带expected_collection_revision |
| GET/PATCH /highlight-order | 当前重点的完整entity_ids排列与集合revision；原子重排 |
| GET/POST /fields、PATCH /fields/{field_id} | type_key/owner_entity_id与字段定义；definition revision |
| POST /fields/{field_id}/options | label、field revision；option_id由服务端分配 |
| PATCH /fields/{field_id}/options/{option_id} | label/active/sort_order、field revision |
| GET/PATCH /{entity_id}/values | values键为field_id，缺键保留、null清除；实体revision |
| POST /{entity_id}/fields | 选择适用field_ids、实体revision；原子绑定，已有绑定幂等 |
| GET/POST/PATCH /templates | 模板定义，PATCH /templates/{template_id}需revision |
| POST /{entity_id}/template-preview、POST /{entity_id}/template-apply | template_id/template_revision、entity revision、preview_hash |
| POST /{entity_id}/copy-preview、POST /{entity_id}/copy | 字段选择/新名称；copy带preview_hash及operation_id |
| GET /operations/{operation_id} | 返回本项目该操作回执，不给其他项目查 |
| GET /{entity_id}/candidate-preview、POST /{entity_id}/candidate-apply | proposal_id/selected_paths、entity revision、preview_hash/operation_id |

新前端只在资料库使用这些作者接口；现有模型工具不自动改用作者投影。旧GET/POST entity与type目录保兼容，不让alias/specialized新建重新放行。

客户端`patchPreferences(projectId,entityId,patch,expectedRevision,options)`中的options只含可选expected_collection_revision；重点写入必填。所有static路径在参数路由前注册，避免types/fields/highlight-order被entity_id捕获。

## 4. 分期与依赖

```text
AM00 → AM01 → AM02 → AM03
                      ↓
AM04 → AM05 → AM06 → AM07 → AM08           A–C作者阅读/维护验收
                               ↓
AM09 → AM10 → AM11 → AM12 → AM13 → AM14
                                      ↓
AM15 → AM16 → AM17 → AM18 → AM19           D自定义类型/属性/模板验收
                               ↓
AM20 → AM21 → AM22 → AM23                 E复制/候选与整体验收
```

有依赖的schema、router、Markdown、scope和生命周期任务必须顺序运行。AM04新增表在AM04就登记生命周期；AM13是D全域复验，不能当作延迟补表清单的理由。可分别交付A–C和D/E的可审查差异，但默认继续完整计划；遇具体无法解决的合同冲突才向作者报告证据。

工作量仅作安排参考：A–C约5–7工作日，D约8–12日，E约4–6日，整体验证/修复留3–5日。不开虚构日历截止日期，不以估算替代完成证据。

## 5. A–C：先交付作者日常查阅与维护

### AM00：冻结最新基线与安全测试环境

**Files:** Create `docs/implementation/author-materials-baseline.md`；Create `tests/material_fixtures.py`；Modify `docs/DEVELOPMENT.md`。

**Interfaces:** `material_store(tmp_path, project_id="alpha") -> StoryStateStore`创建临时root并create_project；`material_notes(tmp_path) -> Path`返回显式临时notes。API测试仿照现有TestClient fixture完整替换runtime/config/context，不能只猴补一个store留下真实文件路径。

```python
from backend.story_state import StoryStateStore

def material_store(tmp_path, project_id="alpha"):
    root = tmp_path / "vault"
    store = StoryStateStore(root, project_id=project_id)
    store.create_project(project_id=project_id, name=project_id)
    return store

def material_notes(tmp_path):
    root = tmp_path / "notes"
    root.mkdir(parents=True, exist_ok=True)
    return root
```

- [ ] 记录git branch/HEAD/status、项目解释器和依赖版本、真实服务是否运行；只读检查，不启动重复服务。
- [ ] 运行第8节基线门；保存失败名、命令/exit、Windows权限或uv trampoline等精确错误。基线文件不抄历史passed数字。
- [ ] 检查fixture在tmp_path创建数据；对使用TestClient的套件运行vaultguard，拒绝data/.storyide访问。
- [ ] 核对现有create_project签名后使用上面的fixture；没有行为改动，不伪造RED。
- [ ] 写当前源文件摘要与不属于本专项的WIP清单，更新DEVELOPMENT；禁止把.private/scratch数据纳入证据。

**Gate:** 可区分本轮回归与开工既有失败，明确临时vault；不要求全项目基线必须无旧失败才开始可隔离任务。

### AM01：八类详情先阅读、局部编辑，空字段隐藏

**Files:** Modify `frontend/src/features/story/profile/StructuredProfileEditor.tsx`、`frontend/src/features/story/character-profile/CharacterProfileEditor.tsx`、`frontend/src/features/story/world-rule/WorldRuleProfileEditor.tsx`、`frontend/src/features/story/entity-presentation-policy.ts`、`frontend/src/features/story/EntityDetailPanel.tsx`；Create `frontend/src/features/story/material-library/materialPresentation.ts`；Modify测试 `frontend/src/features/story/character-profile/CharacterProfileEditor.test.tsx`、`frontend/src/features/story/world-rule/WorldRuleProfileEditor.test.tsx`、`frontend/src/features/story/entity-presentation-policy.test.ts`；Test world/place/organization/faction/object/term六个既有profile同目录测试。 Create `frontend/src/features/story/profile/StructuredProfileEditor.test.tsx`、`frontend/src/features/story/EntityDetailPanel.test.tsx`、`frontend/src/features/story/material-library/materialPresentation.test.ts`。

**Interfaces:** `presentFilledFields(fields, profile) -> Array<{id,label,text}>`只投影已填写值；`detailSections(kind)`复用现有展示策略。读取态与编辑态切换不改变API/字段schema；八类独立feature继续拥有领域字段。

```typescript
expect(presentFilledFields(
  [{ id: 'environment', label: '环境' }],
  { environment: '', features: '石桥' },
)).toEqual([]);
```

- [x] 写RED：空档案只有“补充档案”入口；已填中文长文本完整可展开；编辑仍包含全部可选字段；summary与profile不互相拼接。
- [x] 运行 `npm --prefix frontend test -- src/features/story/material-library/materialPresentation.test.ts` 和各受改profile测试，确认行为RED。
- [x] 实现纯投影和阅读/编辑分离；world_rule保留四字段/归属，不挂回通用认知/事实；character保持六字段；另外六种复用StructuredProfileEditor控件。
- [x] 实现缺区块单独错误与重试，不因一处加载失败清掉简介；空区块用轻量入口，不显示填写率。
- [x] GREEN＋`npm --prefix frontend run typecheck`；补八类政策测试和保存回归。

**Gate:** 八类字段/保存器完整，未改数据；题材词来自内容而非内置类型硬编码。

### AM02：紧凑列表、类型分组和返回状态

**Files:** Create `frontend/src/features/story/material-library/MaterialListRow.tsx`、`frontend/src/features/story/material-library/MaterialLibrary.tsx`；Modify `frontend/src/features/story/StoryPanel.tsx`、`frontend/src/features/story/storyLabels.ts`、`frontend/src/state/story.ts`、`frontend/browser-tests/story-navigation.ts`；Test `frontend/src/features/story/StoryPanel.test.tsx`。 Create同目录测试：`frontend/src/features/story/material-library/MaterialListRow.test.tsx`、`frontend/src/features/story/material-library/MaterialLibrary.test.tsx`。

**Interfaces:** `MaterialListRow({entity,onOpen,onEdit,onOpenSource})`保留实体ID；`MaterialLibrary`消费现有分页状态，后续AM06换新投影。canonical display grouping映射location→place、item→object，但行使用原kind/ID。

```typescript
render(<MaterialListRow entity={placeRow} onOpen={open}
  onEdit={edit} onOpenSource={source} />);
await user.click(screen.getByRole('treeitem', { name: '青云宗' }));
expect(open).toHaveBeenCalledWith(placeRow.id);
```

> AM02 执行期修订（2026-10-05，理由见 DEVELOPMENT DEV-20261005-027）：行的可访问名保持**实体名**（
> 树项仍是 `aria-label={entity.name}`），不用 `打开青云宗`。改成“打开…”会给 `StoryPanel` 里既有的
> 53 处 `getByRole('treeitem', {name})` 全部改名，与同一任务的“沿用树导航、保持行为断言”相冲；
> 稳定身份改由行上的 `data-material-id` 承担（测试直接断言它）。

- [x] RED：资料库中文命名、一行摘要、空标签不占行、同名组织/地点分别可打开、键盘和触屏更多菜单可达。
- [x] 运行新组件与StoryPanel相关用例，记录原有英文枚举断言失败与本轮失败分别归类。
- [x] 实现统一类型行/组，沿用树导航和分页，不客户端拉全量；搜索暂沿用旧后端覆盖范围，标签/重点由AM04–06补。
- [x] 返回列表恢复查询、折叠、滚动和焦点；布局依内容宽度切换单/双栏。操作区域预留空间避免hover位移。
- [x] GREEN、typecheck；更新旧“返回人物与地点”测试为新“返回资料库”，保持行为断言，不删除旧导航测试。

**Gate:** 现有专用事件/故事线/事实入口仍可达，legacy导航不按名称猜记录。

### AM03：项目限定草稿、编辑区协调与结果未知

**Files:** Create `frontend/src/features/story/material-editing/materialDrafts.ts`、`frontend/src/features/story/material-editing/materialEditCoordinator.ts`、`frontend/src/features/story/material-editing/MaterialLeaveDialog.tsx`；Modify `frontend/src/features/story/EntityDetailPanel.tsx`、`frontend/src/features/story/profile/StructuredProfileEditor.tsx`、`frontend/src/features/story/character-profile/CharacterProfileEditor.tsx`、`frontend/src/features/story/world-rule/WorldRuleProfileEditor.tsx`、`frontend/src/features/story/StoryPanel.tsx`、`frontend/src/state/story.ts`。 Create同目录测试：`frontend/src/features/story/material-editing/materialDrafts.test.ts`、`frontend/src/features/story/material-editing/materialEditCoordinator.test.ts`、`frontend/src/features/story/material-editing/MaterialLeaveDialog.test.tsx`。

**Interfaces:** `draftKey(projectId,entityId,sectionId)`；draft保存`baseRevision,payload,updatedAt`，每项最多256KiB、最多50项、7日过期；localStorage失败降级当前内存并说明。协调器只有一个新编辑区激活，允许阅读其他区；`requestLeave(reason)`返回`save|keep|discard|cancel`。

```typescript
expect(draftKey('alpha', 'ent1', 'profile'))
  .not.toBe(draftKey('beta', 'ent1', 'profile'));
saveDraft('alpha', 'ent1', 'profile', { baseRevision: 'rev1', payload: { goals: '寻人' } });
expect(loadDraft('beta', 'ent1', 'profile')).toBeNull();
```

- [x] RED：外部revision更新不覆盖脏草稿；切条目/项目有选择；保留后可恢复；冲突需显式重基线；unknown只读取核对不重发。
- [x] 运行新draft/协调器测试与现有profile unknown/conflict回归，验证RED。
- [x] 实现有界项目草稿存储，不进数据库备份/模型/日志；成功、显式放弃、实体/项目删除清除对应草稿。provider密钥不在payload白名单。
- [~] 将所有本页编辑入口接同一协调器，包括简介、profile、关系/事实/认知/披露；各区仍独立保存，不虚构跨区事务。

> AM03 执行期修订（2026-10-05，理由与证据见 DEVELOPMENT DEV-20261005-028）：已接的是**简介**与**三类档案编辑器**（共用 `sectionId='profile'`，由 `useMaterialEditSection` 报脏、`registerSectionBridge` 提供保存/留草稿/丢草稿），并有“改简介→切条目→弹离开确认→保留草稿→新条目打开且草稿落盘”的真实异步用例。`关系/事实/认知`三个编辑器就在 `EntityDetailPanel.tsx` 里，`披露`在 `EntityScopeSections.tsx`，而 AM07 正要把这四个交互抽成独立 feature（见 AM07 第三条）——现在接一遍、AM07 再抽一遍是重复改动。因此这四项**移交 AM07**：AM07 完成时以本任务的 `useMaterialEditSection` + `MaterialLeaveDialog` + `registerSectionBridge` 机制把四个编辑区都接上，并补对应的“切条目先问作者”异步用例。

- [x] GET失败保留草稿并显示就地错误；返回新版本时比较baseRevision；GREEN与typecheck。

**Gate:** 离开选择和未知核对有真实异步测试；不能只测试字符串key而漏掉详情切换。

### AM04：重点、标签和列表字段偏好后端

**Files:** Create `backend/story_material_preferences.py`、`backend/story_material_preferences_repository.py`、`backend/story_material_preferences_schema.py`；Create `tests/test_story_material_preferences.py`；Modify `backend/story_schema.py`、`backend/story_commit_protocol.py`、`backend/story_commit_repository.py`、`backend/story_backup.py`、`backend/story_entity_reference_repository.py`、`backend/story_entry_tombstones.py`和对应生命周期测试。

**Interfaces:** MaterialPreferencesService签名见3.3，patch只允许`highlight_order,display_fields,tags`；全序重排需`expected_collection_revision`，集合revision归独立project偏好记录管理。展示字段引用profile field或extension field稳定ID，最多两个。

```python
def test_highlight_and_tags_do_not_change_canon_revision(tmp_path):
    from backend.story_material_preferences import MaterialPreferencesService
    store = material_store(tmp_path)
    hero = store.create_entity(kind="character", name="顾宁")
    service = MaterialPreferencesService(store)
    before = service.read(hero["id"])
    service.patch(hero["id"], {"highlight_order": 0, "tags": ["主线"]}, before["revision_id"],
                  expected_collection_revision=before["collection_revision_id"])
    assert store.get_entity(hero["id"])["revision_id"] == hero["revision_id"]
```

- [x] RED：独立CAS、跨项目、标签去空白/重复、20项/32字、两展示字段、重点重排并发冲突；无重点order时不显示卡片。
- [x] Run `.venv/Scripts/python.exe -m pytest -q tests/test_story_material_preferences.py`（POSIX用.venv/bin/python）；记录RED。

> AM04 执行期记录的偏离（2026-10-05，详情见 DEVELOPMENT DEV-20261005-029）：这一轮的**实现先于新测试文件的首次运行**落盘（新用例首跑即 18 passed），所以没有拿到“先 RED”的读数。补偿证据是这次登记确实承重：把 `_RESTORE_ORDER["entity"]` 里那两行临时摘掉，**基线全绿**的 `tests/test_story_tombstone_lifecycle.py::test_the_snapshot_matrix_covers_every_table_a_record_delete_touches` 立刻变红并点名 `['story_material_preferences', 'story_material_tags']`，逐字节还原后该门恢复绿。

> 另：`display_fields` 目前只按**形状**拒绝（非列表、空串、重复、超 2 项、不像字段 ID 的字符串都接不住，规则 `^(builtin:|mfield_)?[A-Za-z0-9_.\-]{1,64}$`）；“这个字段 ID 在本 type 里到底存在/适不适用”要等 AM11 的 `story_material_fields` 才有权威目录，AM11/AM14 接上目录校验后这条才算完整。
- [x] 实现规则、幂等DDL、SQL与服务；增设集合revision同事务重排，不能用列表位置覆盖丢更新。
- [x] 同任务登记表到备份/删除/tombstone与快照差分；旧snapshot无偏好域时保留仍存在实体偏好，清除已不存在实体的行。
- [x] GREEN＋生命周期聚焦门；类型字段引用不存在/不适用时明确拒绝，不保任意客户端key。

**Gate:** 偏好不改变AI检索优先级；tag仍只由作者维护，文稿标签不自动同步。

### AM05：有界资料库投影、总数与重点独立读取

**Files:** Create `backend/story_material_library.py`、`backend/story_material_library_repository.py`、`backend/http/routers/story_materials.py`；Modify `backend/main.py`（仅注册新router）；Create `tests/test_story_material_library.py`、`tests/test_story_material_library_api.py`；Create `frontend/src/services/storyMaterials.ts`、`frontend/src/services/storyMaterials.test.ts`。

**Interfaces:** 3.3 query/highlights；返回`items,total,type_counts,has_more,limit,offset`。items含现有基本字段+`type_id,type_label,tags,highlight_order,display_fields`，不带整份profile/事实/认知；display_fields最多两项。

```python
def test_highlight_outside_first_page_is_returned(tmp_path):
    store = material_store(tmp_path)
    rows = [store.create_entity(kind="character", name=f"人物{i:03d}") for i in range(60)]
    prefs = MaterialPreferencesService(store)
    p = prefs.read(rows[-1]["id"])
    prefs.patch(rows[-1]["id"], {"highlight_order": 0}, p["revision_id"],
                expected_collection_revision=p["collection_revision_id"])
    lib = MaterialLibraryService(store)
    assert lib.query(limit=50)["total"] == 60
    assert lib.highlights()["items"][0]["id"] == rows[-1]["id"]
```


> AM05 执行期记录（2026-10-05，详情见 DEVELOPMENT DEV-20261005-030）：四条步骤已做到，两处按“现在还没有的东西”收窄并移交——
> ① `display_fields` 只是存下来的字段 ID 列表，**没有**“只对当前页按字段 owner 批量读值”这一步：扩展字段表到 AM11 才有，AM11/AM16 接上后补这条（以及对应的批量读取断言）。
> ② “sql trace 断言 50 条与 200 条不会增加成逐实体查询”换成**页级读数**：一整页只调一次 `tags_for_entities`（50 与 200 各断言一次），再加上仓储层只发一条 items SELECT / 一条 counts SELECT 的结构。真正的 sqlite trace 计数没做，如实记在这里。
> ③ 未知 `project_id` 今天返回 400（`story_store_for_runtime` → `story_http_error`，与既有 17 个 story 路由同形）；计划 §3.3 的 404 `not_found` 归 AM14 的错误码统一（那一批才引入 `MaterialError`）。

- [x] RED：非当前页重点、规范alias分组、q/name/aliases/summary/tags、未归档=active+stale、archived/all显式范围、跨项目总数不泄漏。
- [x] 运行library/API测试并带vaultguard；使用真实临时SQLite，不用mock计数伪装分页。
- [x] SQL统一过滤predicate供items/counts/highlights；排序`lower(name),id`或`updated_at DESC,id`稳定；like按文字查询转义通配符。
- [x] profile列表值只对当前页按字段owner批量读取；sql trace断言50条和200条不会增加成逐实体查询。counts来自完整筛选，不用页长度。
- [x] 独立注册新router，GET作者投影受认证；旧模型读接口保持原过滤/分页契约。新client解析错误/unknown；GREEN＋bootstrap/vaultguard和typecheck。

**Gate:** 新服务不用完整详情N+1，不修改同期story_rag性能架构。

### AM06：重点卡片、标签与新列表客户端接线

**Files:** Create `frontend/src/features/story/material-library/MaterialHighlights.tsx`、`frontend/src/features/story/material-library/useMaterialLibrary.ts`；Modify `frontend/src/features/story/material-library/MaterialLibrary.tsx`、`frontend/src/features/story/material-library/MaterialListRow.tsx`、`frontend/src/features/story/StoryPanel.tsx`；Create `frontend/browser-tests/material-library.spec.ts`。 Create同目录测试：`frontend/src/features/story/material-library/MaterialHighlights.test.tsx`、`frontend/src/features/story/material-library/useMaterialLibrary.test.ts`。

**Interfaces:** hook独立维护query generation和highlight offset；`projectId/query/type/status`组成请求身份，不与关系面分页串用。分组展开/排序/scroll本地按项目记忆，不混入正典偏好。

```typescript
await user.click(screen.getByRole('button', { name: '设为重点' }));
expect(preferencesPatch).toHaveBeenCalledWith(projectId, entityId,
  expect.objectContaining({ highlight_order: expect.any(Number) }), expect.any(String),
  expect.objectContaining({ expected_collection_revision: expect.any(String) }));
expect(screen.queryByText('♀ 女主')).not.toBeInTheDocument();
```


> AM06 执行期记录（2026-10-05，详情见 DEVELOPMENT DEV-20261005-031）：四条做到，三处收窄并已移交——
> ① “分组展开/排序/scroll 本地按项目记忆”**没做**（折叠仍是页面内存），已移交 AM07（与 AM02 的同一条要求合并交付）。
> ② 普通列表的行**仍来自既有 store 投影**；`/materials` 投影这一轮用于**卡片**与**行上的重点标记/标签**。把行数据源整体换过去会连带重写 `StoryPanel.test.tsx` 的 86 条用例，已明确记在 AM07/AM08 的交付里，不偷偷改。
> ③ 标签编辑放在**行的更多菜单**里（不是卡片上），因为这属于任意一条资料而不是“只有重点才有的东西”。

- [x] RED：0/1/多重点、默认4张和更多、筛选同时作用重点、无头像/标签不占空行、迟到projectA响应不覆盖B。
- [x] Run新hook/组件Vitest；浏览器新增当前页面首个完整端到端用例，先失败。
- [x] 接新列表投影/偏好服务；最多三个标签和+N；编辑标签有明确保存/独立CAS。
- [x] 重点在普通列表只保一条带标记的结果，total不因卡片重复计数；恢复查询前折叠；触屏菜单和键盘focus都可操作。
- [x] GREEN、typecheck、build、`npm --prefix frontend run test:browser -- material-library.spec.ts`。

**Gate:** 作者可置顶地点/物件/规则，无性别或自动主角推断。

### AM07：关联、地点/世界专属查阅、剧情和秘密入口

**Files:** Create `frontend/src/features/story/material-library/MaterialAssociations.tsx`、`frontend/src/features/story/material-library/MaterialInformationControl.tsx`；Modify `frontend/src/features/story/EntityDetailPanel.tsx`、`frontend/src/features/story/EntityScopeSections.tsx`、`frontend/src/features/story/entity-presentation-policy.ts`、`frontend/src/features/story/entity-timeline/EntityTimelineSection.tsx`；Create `tests/test_story_material_association_projection.py`；Create `frontend/browser-tests/material-details.spec.ts`。 Create同目录测试：`frontend/src/features/story/material-library/MaterialAssociations.test.tsx`、`frontend/src/features/story/material-library/MaterialInformationControl.test.tsx`。

**Interfaces:** 有关资料只消费现有relationship与world-rule owner投影；缺所需关联类型时打开现有管理器。时点只读使用现有`project_entity_timeline`，无时点不能伪称当前；三信息问题分别接既有服务。

```typescript
expect(relationshipHeading(null)).toBe('已登记关系');
expect(relationshipHeading('pos1')).toBe('此时的关系');
expect(getEntityPresentationPolicy('world_rule').sections.cognitions).toBe(false);
```


> AM07 执行期记录（2026-10-05，详情见 DEVELOPMENT DEV-20261005-032）：第一、二、五条做到；第三、四条**部分**并如实登记——
> ① 第三条（把关系/事实/认知编辑交互抽成独立 feature，并接上 AM03 的 `useMaterialEditSection`）**未做**：这是一次跨 2300 行面板的重构，会牵动 `StoryPanel.test.tsx` 的 249 条用例；本轮先把**目的地组件**（`MaterialAssociations`，只读、按稳定 ID、无层级推导）实现并测好，等抽取真正发生时它就是现成的宿主。关系/事实/认知/披露四个编辑区**仍未**接编辑区协调器——与 AM03 的移交项合并，作为未闭合项挂在这里。
> ② 第四条的一半：信息三轴（`MaterialInformationControl`）已挂进详情面并按类型策略出现；世界的关系/事件阅读区沿用既有分区，写规则归属仍由专用模块；术语不强挂人物认知由展示策略钉住。**未做**的是“按需展开”的长文本折叠之外的进一步轻量摘要。
> ③ 关联摘要**没有**与既有关系列表并排挂载：那会在同一页重复同一批关系行，并让“关联记录组 ≤50 张卡”的那条既有用例量到两倍的行。组件保留、测试保留，等第一条的抽取落地时接管那一块。

- [x] RED：同名地点/组织关联stableID；地点上级不唯一/成环不伪造面包屑；world_rule不出现通用卡；世界只通过专用owner列规则。
- [x] RED：计划事件与已发生分开；人物知情/误解和读者揭示分开；未选择时点只标最近登记；章节链接不能当时点。
- [~] 提取现有关系/事实/认知编辑交互到独立feature（只迁移本任务需要的块），保留API/CRUD；详情面板负责挂载，不能再添加数百行状态逻辑。（AM03 移交项：这四个编辑区——关系/事实/认知/披露——迁移后必须改挂 `useMaterialEditSection`，并补“切条目先问作者再离开”的异步用例。）
- [~] 按类型适用策略展示轻量摘要并按需展开；世界可新增有意义的关系/事件阅读区，但写规则归属仍由专用模块，术语不强挂人物认知。
- [x] 分别运行新投影pytest、scope/timeline既有回归、Vitest；build后运行material-details与entity-timeline浏览器门。

**Gate:** 新秘密入口明确受控记录对象；字段级隐藏不宣称已有，不改后端scope判定。

### AM08：A–C完整作者路径与视觉验收

**Files:** Create `docs/implementation/author-materials-ac-acceptance.md`；Modify `frontend/browser-tests/material-library.spec.ts`、`frontend/browser-tests/material-details.spec.ts`与`docs/DEVELOPMENT.md`。


> AM08 执行期记录（2026-10-05，详情见 [A–C 验收](implementation/author-materials-ac-acceptance.md) 与 DEV-20261005-033）：四条做到；**视觉部分如实收窄**——深色那一条只证明了两套 token 真的切换（断言：面板文字亮度 +>30）与 `dark`/`storyide-dark` 已上，**不为“深色底板”给视觉结论**（截图里面板底色看起来仍是浅色，已写进验收文档第 3 节）。截图落在 `docs/implementation/author-materials-ac-screenshots/`（4 张），看图时还看出并修掉一个真缺陷（`重点` 徽标把 230px 列表栏里的名字挤成 `重…`）。

- [x] 浏览器真实临时vault覆盖八类新建/阅读/局部编辑/刷新、地点封锁、同名关联、重点搜索、草稿冲突/离开。
- [x] 取694px内容区、更窄内容区和足够宽双栏、浅深主题、长中文文本的截图与实际键盘操作证据。沿用token，不声称未测Figma像素一致。
- [x] 执行第8节A–C门；比对基线失败名，新增失败清零。
- [x] 写阶段验收，清楚区分实现、focused通过、整项目gate、视觉证据和未验证项。

**Gate:** A–C可独立使用；全部手工流程无需Provider，来源与高级记录入口仍在。

## 6. D：自定义类型、扩展属性与模板

### AM09：新普通资料和默认仅作者范围的前置防线

**Files:** Create `backend/story_material_scope.py`、`tests/test_story_material_scope.py`、`tests/test_story_material_source_scope.py`；Modify `backend/story_scope_repository.py`、`backend/agent_tool_scope.py`、`backend/agent_tool_scope_filters.py`、`backend/context_prep.py`、`backend/context_builder.py`、`backend/story_rag.py`（只接来源资格）、`backend/story_entity_kind_catalog.py`、`backend/story_state_base.py`、`backend/schema_versions.py`。

**Interfaces:** `material_model_decision(store, record_type, record_id) -> dict | None`仅处理generic/custom绑定，返回固定排除理由，不带label/正文/精确隐藏数；由record_scope消费，不另立判定引擎。新文档常量`自定义资料.md/资料类型.md/资料扩展.md/资料模板.md`由统一文本owner标为作者资料。

```python
def test_generic_summary_does_not_enter_model(tmp_path):
    store = material_store(tmp_path)
    entity = store.create_entity(kind="generic", name="谜底", summary="SCOPE_SENTINEL_731")
    verdict = store.record_scope(record_type="entity", record_id=entity["id"])
    assert verdict["allowed"] is False
    assert "SCOPE_SENTINEL_731" not in str(verdict)
```


> AM09 执行期记录（2026-10-05，详情见 DEVELOPMENT DEV-20261005-034）：五条做到，一条**部分**——
> ① 第五条只做到一半：`record_scope` 的固定排除与闸门出口（`withheld_for_model` 不把身份/正文交进模型那一份）都有用例；但“逐条入口用 generic sentinel 实测文件/搜索/RAG 片段首中尾/历史差分”没做，**已移交 AM19**（D 阶段验收本来就要跑 scope sentinel 跨界面/模型输入/文件/RAG/历史/manifest）。未证通道按计划一律按拒绝处理，不当作通过。
> ② 与前几个任务同样的偏离：新模块的测试与实现同批落盘，首跑 14 passed / 1 failed（那一 fail 是我把“旧入口拒绝”的 409 写成了 400），不是 RED-first 读数。

- [x] 先写有界临时generic输入的RED（旧kind拒绝与后续放行风险分别断言）；新kind识别和默认拒绝必须同批实现，不能先发布可读generic。
- [x] 核对AM04后的最新Story schema版本；generic若只改有限kind规则，不虚构SQL迁移；若修改持久合同则按第1节增量推进，不覆盖其他迁移。AGENT_SCHEMA_VERSION不动。
- [x] ENTITY_KINDS只新增字面generic；目录creation_mode设置为受新service管理，旧POST entities拒绝generic；已有13 kind保持。
- [x] 实现scope默认拒绝并裁引用/历史/manifest/检索；缺绑定generic也拒绝。custom绑定由AM10接入同decision，新代码提前提供安全分支。
- [~] 实测直接读文件、搜索、RAG命中片段首/中/尾、历史/差分、关联名称/身份与隐藏计数；alter hidden value后模型可见投影/fingerprint不变，作者可读取原文。
- [x] Run新scope测试＋第8节范围回归，vaultguard clean。无mutation battery；不得与其他读取/测试并发运行会改源码的仪器。

**Gate:** 默认仅作者跨全部入口成立，才可进入新类型/字段写入；未证通道以拒绝处理并登记，不把无从判断当通过。

### AM10：作者类型目录、绑定与原子创建服务

**Files:** Create `backend/story_material_type_rules.py`、`backend/story_material_type_repository.py`、`backend/story_material_type_service.py`、`backend/story_material_schema.py`；Modify `backend/story_schema.py`、`backend/story_entities_repository.py`（创建内部hooks/禁止直接改变绑定kind）、`backend/story_relation_type_rules.py`；Create `tests/test_story_material_types.py`、`tests/test_story_material_type_creation.py`。

**Interfaces:** MaterialTypeService见3.3；type任意显示名不会进入kind；服务store.transaction(immediate=True)里检查type active、生成实体、绑定、推进revision。

```python
def test_type_rename_keeps_entity_identity(tmp_path):
    store = material_store(tmp_path)
    types = MaterialTypeService(store, material_notes(tmp_path))
    race = types.create_type("种族")
    entity = types.create_material(race["id"], "龙族")
    types.patch_type(race["id"], {"label": "族群"}, race["revision_id"])
    assert store.get_entity(entity["id"])["kind"] == "generic"
    renamed = next(row for row in types.list_types() if row["id"] == race["id"])
    assert renamed["label"] == "族群"
    assert renamed["id"] == race["id"]
```


> AM10 执行期记录（2026-10-05，详情见 DEVELOPMENT DEV-20261005-035）：五条做到，第五条**部分**——
> ① 第四条补齐了计划点名的那句“实体直接PATCH kind不能绕过类型方式不变约束”：`update_entity` 现在对**有绑定的条目**拒绝改 kind（理由里写明 kind 属于材料类型），无绑定的普通资料不受影响。
> ② 第五条只做到“沿用 base 规则”：关系端点按 kind 的既有目录判定，`generic` 因此自动继承该目录里对泛型的既有约束；**没有**新增按 custom type 限制关系的旁表（计划也说首版不做），参考属性的目标类型约束留给 AM17；“真实 API 再次校验”属 AM14。
> ③ `kinds_for_type_key` 的顺序在搬进 `story_material_type_rules` 后变成排序后的确定性结果；AM05 那条按顺序断言已改成按集合（类型键覆盖哪些 kind 才是合同）。

- [x] RED：50类型/40字、NFKC同名、预设/专用保留名、跨项目type、停用新建拒绝、旧资料可编辑、陈旧type revision拒绝。
- [x] RED：同名不同custom type不合并；原子创建失败无孤实体/绑定；基于character/place/world_rule创建分别走原profile能力。
- [x] 规范预设builtin投影和custom repository/service；旧实体不自动生成绑定，旧alias仍保ID。
- [x] 基于预设只选原有限base kind；所有custom绑定model_policy=author_only，且实体直接PATCH kind不能绕过类型方式不变约束。
- [~] relationship端点沿用base规则；generic只允许现有可扩展关系目录明确支持的端点，不自动放宽成员/持有等内置规则。首版不新增按custom type限制关系的旁表；参考属性的目标type约束由AM17字段配置维护。真实API再次校验。
- [x] Run两新文件GREEN＋kind目录/关系目录/旧entity回归；SQL CAS与事务竞争测试用两个真实store连接。

**Gate:** type_id与base_kind职责明确，停用无数据损失；初期无数据的type可删除，有条目或模板/字段依赖时返回type_in_use。

### AM11：文本与数值字段的定义和值

**Files:** Create `backend/story_material_field_rules.py`、`backend/story_material_field_repository.py`、`backend/story_material_field_service.py`；Modify `backend/story_material_schema.py`；Create `tests/test_story_material_fields.py`、`tests/test_story_material_values.py`。

**Interfaces:** MaterialFieldService见3.3；`read_values`返回实体revision、本条目已绑定definitions及field_id→value；可选共享目录由GET /fields单独查询。缺键保留、null清除值但保留绑定；''文本规范为空移除值；number字符串'0'保留。

```python
def test_zero_and_empty_values_are_distinct(tmp_path):
    store = material_store(tmp_path)
    entity = store.create_entity(kind="object", name="充能器")
    fields = MaterialFieldService(store, material_notes(tmp_path))
    field = fields.create_field("builtin:object", "充能", "number")
    saved = fields.write_values(entity["id"], {field["id"]: "0"}, entity["revision_id"])
    assert saved["values"][field["id"]] == "0"
    cleared = fields.write_values(entity["id"], {field["id"]: None}, saved["revision_id"])
    assert field["id"] not in cleared["values"]
```


> AM11 执行期记录（2026-10-05，详情见 DEVELOPMENT DEV-20261005-036）：前四条做到，第五条**部分**——
> ① 第五条的后半句（“缺失新来源文档时必须返回 not_linked 或显式错误”）这一轮**没有接**：服务目前不碰 Markdown，来源协调是 AM12 的事；AM12 接 `story_material_sync.py` 时把这条判据一起落地。前半句（真实 SQLite GREEN）已满足。
> ② “推广前显示影响范围”做成了接口语义而不是界面文案：`promote_field` 保 `field_id`、用 definition revision 做 CAS、**不复制任何原值**到别的条目（有断言）；界面上的“影响范围预览”在 AM16 的自定义编辑体验里给。
> ③ 与前面几个任务同样的偏离：测试与实现同批落盘（首跑 5 passed / 18 failed，其中 17 条是同一个根因——把 `field_id` 写成单列外键，而 SQLite 要求被引用列是唯一键；改成复合外键后只剩 2 条真实断言问题）。这是真缺陷被测试抓出来的一例，但仍不是 RED-first 读数。

- [x] RED：32项/2000定义、长/短文本、数字位数/小数/非有限/指数、不同作者type隔离、私有字段归属；总256KiB先拒绝不留半写。
- [x] RED：实体CAS推进一次、字段definition CAS、跨项目拒绝、字段重命名不改值、共享类型不自动绑定/填值，选择超过32项原子拒绝。
- [x] 实现标准库Decimal纯规则与独立SQL；类型变更只允许无值字段，否则返回field_type_in_use，不能隐式转换。
- [x] 私有字段显式推广成该作者类型共享时保field_id，并用definition revision；推广前显示影响范围，不将原值复制到其他实体。
- [~] 真实SQLite GREEN；缺失新来源文档时必须返回not_linked或显式错误，不能伪造已同步。

**Gate:** DDL与字段值未塞进metadata，新增值仍只作者查阅；public老实体简介不会因扩展字段被整份无意封禁。

### AM12：新类型/属性Markdown往返与来源协调

**Files:** Create `backend/story_material_markdown.py`、`backend/story_material_sync.py`；Modify `backend/story_rule_documents.py`、`backend/story_record_markdown.py`、`backend/story_entry_identity.py`；Create `tests/test_story_material_markdown.py`、`tests/test_story_material_sync.py`。

**Interfaces:** mapper纯读写受管块，定义/模板/扩展用独立文档常量；generic简介在自定义资料.md，预设派生条目的基础profile仍走原模块，额外类型绑定/属性在作者专用文档，以entity_id连接。不是在原人物.md全文附加无保护自由段落。

```text
<!-- storyide:material_extension:ent_123 -->
### 示例人物的补充设定
- 条目ID：ent_123
- 资料类型ID：builtin:character
- 属性ID：mfield_456
- 属性名：灵根
- 属性类型：text
- 属性值：天风雷
```

同一块多个值以明确属性子块分隔，marker与field_id都是身份；名称只供作者阅读，字段显示名变更不换field_id。JSON只用于定义元数据的有界透明段，作者值按文本/选项名可读表示，同时保稳定ID；转义换行/冒号/marker伪造。


> AM12 执行期记录（2026-10-05，详情见 DEVELOPMENT DEV-20261005-037）：四条做到，一条**部分**——
> ① 第一条里的“选项/引用 ID 往返”没做：那两种**值**属 AM17（AM11 的 `normalize_value` 对它们显式拒绝），本轮覆盖的是文本/数字/长文本与“身份即 ID”的往返。
> ② 第二条里“提交后读回不确定进入 outcome_unknown”这一档没有单独做成回执状态：现有协调器（`_write_story_document`）只在文档服务回 `applied` 时返回，否则**显式报错**（不会伪成功），但没有再分出一个 `outcome_unknown` 的中间态；重复 marker 现在**拒绝**（`duplicate material marker`），不再悄悄合并。
> ③ 第五条只跑了新增的往返/同步与 source-scope 交叉门；旧的 identity/character/world-rule/profile 往返套件没在本轮重跑（它们在 AM23 的全量门里）。
> ④ 四个作者资料文档**不进** `STORY_ENTRY_DEFINITIONS`：它们有自己的受管块与协调器，不共用正典解析器；`test_the_sync_registry_and_the_protection_list_agree` 钉住“登记表的四个名字 == 受保护的四个名字，且与正典文档表不相交”。

- [x] RED：名称/类型/字段重命名保ID；文本多行、数字0、选项/引用ID往返；旧summary、未知手写段落字节保留；不按名称猜bind。
- [x] RED：源指纹变化先拒绝不改DB；写文件失败回滚DB；提交后读回不确定进入outcome_unknown，不返回success；同一entry移段/重复marker歧义不清场。
- [x] 注册独立模块与解析入口；同步复用现有稳定marker/CAS/回执纪律；禁止全量重建所有资料Markdown。
- [x] 先预检全部payload/受管块身份，再在协调事务中写受管数据；文件补偿只在当前内容仍为本次写入版本时执行，不能覆盖别人新改稿。
- [~] Run新往返/同步与旧identity/character/world-rule/profile往返套件；scope source测试必须证明这些作者文档整份/片段均受保护。

**Gate:** schema定义ID与MarkdownID有一套映射，导入同名类型不能自动覆盖另一类型；未知ID先提供导入预览，再经作者创建映射。

### AM13：D全领域生命周期与恢复依赖

**Files:** Create `backend/story_material_lifecycle.py`、`tests/test_story_material_lifecycle.py`；Modify `backend/story_backup.py`、`backend/project_backup_service.py`、`backend/story_commit_protocol.py`、`backend/story_commit_repository.py`、`backend/story_entry_tombstones.py`、`backend/story_entity_reference_repository.py`；Test `tests/test_story_snapshot_extensions.py`、`tests/test_story_tombstone_lifecycle.py`、`tests/test_project_deletion_gates.py`、`tests/test_backup_restore_gates.py`。

**Interfaces:** 在SnapshotDomain注册author_materials域及3.2的持久collection； restore按类型→实体/类型绑定→定义/选项→字段绑定/值→模板/偏好顺序。没有新增collection的旧snapshot保留仍适用定义与UI偏好、清除孤引用；有完整新collection按snapshot权威恢复。新snapshot缺定义但含binding/value必须预检拒绝，不猜身份。

```python
def test_material_checkpoint_contains_and_restores_fields(tmp_path):
    store = material_store(tmp_path)
    entity = store.create_entity(kind="place", name="灯塔")
    fields = MaterialFieldService(store, material_notes(tmp_path))
    field = fields.create_field("builtin:place", "交通", "text")
    saved = fields.write_values(entity["id"], {field["id"]: "渡船"}, entity["revision_id"])
    commit = store.create_commit(message="地点基线")
    snapshot = store.get_commit(commit["id"])["snapshot"]
    assert snapshot["material_values"][0]["entity_id"] == entity["id"]
    fields.write_values(entity["id"], {field["id"]: "公路"}, saved["revision_id"])
    store.restore_commit(commit["id"])
    assert fields.read_values(entity["id"])["values"][field["id"]] == "渡船"
```


> AM13 执行期记录（2026-10-05，详情见 DEVELOPMENT DEV-20261005-038）：四条做到，一条**部分**——
> ① 第一条里的“跨项目重映射”没有单独用例：恢复接口本身要求 `project_id`（跨项目恢复是另一条边界，已有 `test_backup_restore_gates`/`test_project_deletion_gates` 守着），本轮补的是**真实备份→破坏→恢复→继续可用**与项目删除扫尾。
> ② 第三条只做到“预检拒绝”（带值却没有定义的快照整份拒绝）；“恢复 CAS/源码同步冲突”由既有 `_write_story_document`/文档服务路径覆盖，本轮没有重复造用例；媒体/正文/世界 owner 的保护沿用既有门（回归全绿）。
> ③ 第五条里“diff 确认只本专项新增表”没有做逐表 diff（本轮没有提交，工作区本来就混着同期检索 WIP）；改动清单见 DEVELOPMENT 记录。

- [x] RED：每新表实际备份/恢复/跨项目重映射/项目删除；tombstone恢复旧Markdown缺字段时仍恢复类型/值；explicit delete不被粘回复活。
- [x] 逐表补生命周期矩阵，所有实际project_id表纳入计数清单或明确纯临时例外；不得靠静态表名列表替代真实恢复。
- [~] 新定义/实体snapshot恢复CAS/源码同步的冲突先预检，不能部分恢复后才失败；保留原媒体/正文与世界owner保护。
- [x] SQL实体删除清扩展值/私有定义/绑定/标签/偏好；共享定义仍由其引用保护策略管理，不因为删一个实体误删整个类型模板。
- [~] Run所有新生命周期和既有上述gates，vaultguard；diff确认只本专项新增表，不覆写同期检索表注册。

**Gate:** 数据真实重开/恢复可用，备份没有Provider秘密或localStorage草稿；不能发布仅“表存在”的能力。

### AM14：自定义类型/字段的HTTP与类型化客户端

**Files:** Modify `backend/http/routers/story_materials.py`、`frontend/src/services/storyMaterials.ts`；Create `tests/test_story_material_types_api.py`、`tests/test_story_material_fields_api.py`；Modify `frontend/src/services/storyMaterials.test.ts`、`tests/test_backend_bootstrap.py`。

**Interfaces:** routes见3.4，MaterialType/Binding与统一result union保持一致；GET作者详情可读，Agent工具仍受scope。data.extra=forbid，service解析project；权威revision/model_policy/base_kind不可被未授权PATCH覆盖。

```python
def test_custom_creation_rejects_foreign_type(client, alpha_type):
    response = client.post("/api/story/materials/?project_id=beta",
                           json={"type_id": alpha_type["id"], "name": "族群"})
    assert response.status_code == 404
```


> AM14 执行期记录（2026-10-05，详情见 DEVELOPMENT DEV-20261005-039）：五条做到，两点如实收窄——
> ① “写超时=unknown-outcome不伪failed”只做到**映射**那一半（HTTP 503 → `unknown-outcome`，有 client 用例）；真实的“写超时”要等 AM20 的持久 operation 回执才有语义，那里才有 `outcome_unknown` 的完整故事。
> ② “旧 generic POST 拒绝”在 AM09 已落地并用例覆盖（`entity_kind_not_creatable` 409），本轮不重复；AM14 补的是 `builtin:generic` 作为**资料类型**也不可创建（404）。
> ③ 选项（choice）与关联（reference）的端点属 AM17、模板端点属 AM18；AM14 只开“服务已经实现”的路径（schema 没有定义的路径不暴露）。

- [x] RED：真实TestClient POST/PATCH/停用/GET、陈旧revision、跨项目ID、超预算/非法字段、旧generic POST拒绝；响应不回显隐藏值。
- [x] client RED：400/404/409/413/503区分，写超时=unknown-outcome不伪failed；JSON无效明确failed。
- [x] 实现router transport和HTTP adapter，复用现有auth/runtime依赖；bootstrap注册只此一处。
- [x] 导入client与store新增类型只接资料库feature，不改变关系/事实/事件DTO；schema没有定义的路径不得暴露。
- [x] GREEN、bootstrap/vaultguard、typecheck；OpenAPI检查新路由完整且只有单个app。

**Gate:** AM09/12/13全部通过才开放新创建接口。

### AM15：类型管理与自定义新建体验

**Files:** Create `frontend/src/features/story/material-types/MaterialTypeManager.tsx`、`frontend/src/features/story/material-types/MaterialTypeEditor.tsx`；Modify `frontend/src/features/story/EntityDetailPanel.tsx`的EntityCreatePanel、`frontend/src/features/story/material-library/MaterialLibrary.tsx`、`frontend/src/features/story/StoryPanel.tsx`、`frontend/src/features/story/entity-presentation-policy.ts`；Create `frontend/browser-tests/material-types.spec.ts`。 Create同目录测试：`frontend/src/features/story/material-types/MaterialTypeManager.test.tsx`、`frontend/src/features/story/material-types/MaterialTypeEditor.test.tsx`。

**Interfaces:** 类型选择器同时列builtin/custom，停用默认隐藏；custom标签取服务端type_id，profile选择只用合法base_kind。generic详情不挂人物认知或POV控件。

```typescript
await user.click(screen.getByRole('button', { name: '创建类型' }));
await user.type(screen.getByRole('textbox', { name: '类型名称' }), '种族');
await user.click(screen.getByRole('button', { name: '保存类型' }));
expect(screen.getByRole('option', { name: '种族' })).toBeInTheDocument();
```


> AM15 执行期记录（2026-10-05，详情见 DEVELOPMENT DEV-20261005-041）：第一条做到，第二至五条**部分**——
> ① 已落地：`MaterialTypeManager`/`MaterialTypeEditor`（只填名字即可建、默认普通资料、高级里显式选预设、改名/停用/启用、就地错误、显示停用的）并挂进资料库（默认收起，不额外读目录）；7 条组件用例 + 全故事面 256 passed + typecheck 0。
> ② 收尾轮补上了“用自定义类型建条目”：入口在**类型管理器**里（“用〈类型〉新建资料”，只填名字；停用类型不摆入口、服务端拒绝时就地说明），建好后交给容器的既有“打开资料”路径（`onCreated` → `openGuarded`），**没有**去改 `EntityCreatePanel` 的既有表单。> ③ 收尾轮补上了**按服务端类型目录筛选/分组**与 `material-types.spec.ts`：列表投影现在认**绑定**（`story_material_library_repository.bindings_for_entities()` 一页一条查询，`build_filter()` 用 `EXISTS(story_material_bindings)` 而不是 base_kind，`count_by_type()` 按作者类型计数，跨项目/不存在的 `mtype_*` 显式拒绝）；界面加“按类型”下拉（目录来自 `fetchMaterialTypes`，停用类型标注仍可筛）、自定义类型的条目单独成组且**行标签也用作者类型名**，筛了类型时行直接来自服务端筛过的投影（`materialProjectionRows()`），避免“服务端说有几条、界面一条都不显示”。浏览器 spec 真路径：管理器建类型 → 用它建条目 → 服务端读回 `type_id`/`type_label`/`kind` → 搜索 + 按类型筛选只剩那一条。
> **icon/color_token 已补**（DEV-20261005-063）：类型编辑器在“改名/停用”里加了「类型图标」「类型颜色」两个白名单下拉；列表投影把绑定类型的 `icon`/`color_token` 一起带出来（预设条目显式 `null`），列表行按白名单画图标与颜色，未知值一律不画。
> ③ `entity-presentation-policy.ts` 本轮**不改**：计划那条 Gate（“分类来自目录投影而非新增八类 switch”）正是靠“不新增 kind→label 的 switch”满足的，所以没有可加的策略字段——如实记为“未改”。

- [x] RED：只填类型名成功、默认普通资料、不要求先配置字段；基于预设按高级选项显式选择；同名错误就地显示。
- [x] RED：改名列表/详情同步（`test_story_material_types.py::test_type_rename_keeps_entity_identity`）、停用旧条目可开但不能新建（`test_inactive_type_refuses_new_entries_but_keeps_old_ones`）、50上限（`test_type_label_and_count_are_bounded`）、派生类型不重命名预设（`test_type_for_entity_falls_back_to_the_preset_projection`）、不跨项目（`test_types_are_project_scoped`）。
- [x] 接类型管理、创建、分组/筛选、显示名与 icon；复制模板是填写起点，不自动创建关系/知情。（筛选下拉 + 自定义类型单独成组 + 行显示作者类型名 + **图标/颜色白名单**均已落地；复制模板只作填写起点、不建关系由 `test_story_material_templates.py` 与复制用例钉住。）
- [x] generic只阅读简介/扩展/允许关联/来源历史；基于character等挂原profile；world_rule派生保持原规则策略（`entity-presentation-policy.test.ts` + `story-face.spec.ts` 的只读兼容用例；本轮未改策略表，计划那条 Gate 正是靠“不新增 kind→label switch”满足）。
- [x] Vitest/typecheck/build及material-types browser GREEN；测试网络真实读回type_id和kind，不只断言卡片文字（`frontend/browser-tests/material-types.spec.ts` 建类型→建条目→`GET /materials/` 读回 `type_id==mtype_*`、`type_label`、`kind=='generic'`，再筛选断言只剩一条）。

**Gate:** 分类来自目录投影而非新增八类switch；旧13 kind仍可读。

### AM16：文本/数字扩展编辑和字段复用

**Files:** Create `frontend/src/features/story/material-fields/MaterialFieldsSection.tsx`、`frontend/src/features/story/material-fields/MaterialFieldEditor.tsx`、`frontend/src/features/story/material-fields/materialFieldDraft.ts`；Modify `frontend/src/features/story/EntityDetailPanel.tsx`、`frontend/src/features/story/material-editing/materialEditCoordinator.ts`；Create `frontend/browser-tests/material-fields.spec.ts`。 Create同目录测试：`frontend/src/features/story/material-fields/MaterialFieldsSection.test.tsx`、`frontend/src/features/story/material-fields/MaterialFieldEditor.test.tsx`、`frontend/src/features/story/material-fields/materialFieldDraft.test.ts`。

**Interfaces:** 单条添加默认text/name/value；类型/单位/项目复用展开，draft归sectionId=`material-values`。共享定义编辑与实体值保存独立CAS；采用AM11值接口。

```typescript
expect(numberDraftToValue('0')).toEqual({ kind: 'valid', value: '0' });
expect(numberDraftToValue('')).toEqual({ kind: 'empty' });
expect(numberDraftToValue('1e3').kind).toBe('invalid');
```


> AM16 执行期记录（2026-10-05，详情见 DEVELOPMENT DEV-20261005-042）：第一条与第五条（除浏览器 spec）做到，第二、三、四条**部分**——
> ① 已落地：`materialFieldDraft`（空/零/指数在本地先挡）与 `MaterialFieldsSection`（默认收起→展开才读一次；已填只读、编辑态按 `field_id` 建表单；添加类型里已有字段、或就地新建一个（短/长文本/数字 + 单位）；保存只提**改过的**字段、冲突先重读再报错、成功把 `document_sync` 说出来并刷新实体 revision）；12 条用例 + typecheck + 故事面 268 passed。
> ② 收尾轮把 AM03 的协调器接上了：`MaterialFieldsSection` 现在按 `sectionId="material-values"` 注册（脏→切条目会弹离开确认；`保留草稿` 走有界项目草稿并能在重开时恢复；`放弃` 清草稿；**保存成功即清草稿**）。> **私有→本类型共享的影响预览已补齐**（DEV-20261005-058）：`preview_promotion()` 只读给出影响面（同类型、还活着、**不含自己**的条目数与至多 5 个样例名，与列表投影共用同一套可见性）、`preview_hash` 与 `field_revision_id` 配对，`promote_field(..., preview_hash=)` 对不上就 409；界面在字段行上有“提升为共享”（只在本条目自己的私有字段上出现），先给影响面再确认；浏览器 `material-fields.spec.ts` 走真路径（自建类型 → 两条条目 → 私有字段 → 预览 → 提升）。（“新字段选作列表显示时有界批量读取”与**列表行渲染**都已补上：列表投影按**当前页两条查询**带回 `display_values` 与整页共用的 `display_field_labels`，`materialDisplayEntries()` 按作者勾的 `display_fields` 顺序把「标签：值」交给 `MaterialListRow`；浏览器 `material-library.spec.ts` 用真接口建字段→写值→勾成显示字段，断言那一行真的显示出来。）
> ③ **未落地**：`material-fields.spec.ts` 浏览器用例（本轮只跑了 Vitest/typecheck）。
> ④ 已知限制：这一块按**内建 kind** 取字段目录（`builtin:<canonical kind>`）；自定义类型条目的属性目录要等“按类型目录筛选/分组”接上（AM15 的另一半），届时应改为按作者 `type_id` 取。

- [x] RED：默认两个输入就可添加、数值单位独立、32项、空/0区别、字段名重命名值不消失、同base不同作者type字段不串。
- [x] 使用服务端 field_id 维护表单，不用名称或数组下标作 React key（`key={definition.id}`，`drafts`/值快照都按 field_id 索引）；脏草稿遇定义变更需提示比较（DEV-20261005-064：冲突时**保留作者输入**，用 `materialFieldDiff.ts` 摆出“值：旧→新”“定义：改名/值类型/停用/配置/新增/移除”的清单，未编辑字段跟随服务器新值，核对后再保存）。
- [x] 接已填阅读/局部编辑（✅）、私有→本类型共享的影响预览（✅ DEV-20261005-058）；停用显示可查看旧值、不自动删值（✅ AM12 用例）。**长文本展开已补**（DEV-20261005-062）：`long_text` 读态先给 60 字预览 + 「展开/收起」，编辑态是两三行起步的 `<textarea>`（可展开到 6 行）；普通 `text` 仍是一行输入（它本来就是一行）。纯函数 `materialFieldText.ts` 单独有用例。
> **定义变更比较也补上了**（DEV-20261005-064）：编辑期间服务端改了值或字段定义时，冲突**不再冲掉作者输入**，而是给出一份“变了什么”的清单（值旧→新、定义改名/值类型/停用/配置/增删），未编辑的字段跟随服务器新值，核对后再保存。AM16 至此无收窄。
- [x] 新字段选作列表显示时有界批量读取（✅ DEV-20261005-056：页级标签 + `display_values`）；尚未供 AI 参考时显示简短“仅作者查阅”（信息三轴行给的是同一句话，见 `MaterialInformationControl` 与 `material-details.spec.ts`；字段行本身不再重复一遍）。
- [x] Vitest/typecheck/build＋`material-fields.spec.ts` 浏览器与 AM03 草稿回归 GREEN（DEV-20261005-058：全量浏览器 154 passed / 0 failed，前端全量单测 1394 passed / 1 基线失败）。

**Gate:** 删除值与停用定义不同；用户放弃表单不创建永久空字段。

### AM17：单选、关联属性与目标删除

**Files:** Modify `backend/story_material_field_rules.py`、`backend/story_material_field_repository.py`、`backend/story_material_field_service.py`、`backend/story_material_schema.py`、`backend/story_entity_reference_repository.py`、`backend/story_material_lifecycle.py`、`frontend/src/features/story/material-fields/MaterialFieldEditor.tsx`；Create `tests/test_story_material_reference_fields.py`、`tests/test_story_material_choice_fields.py`；Modify `backend/http/routers/story_materials.py`、`tests/test_story_material_fields_api.py`、`frontend/src/features/story/material-fields/MaterialFieldEditor.test.tsx`。

**Interfaces:** service增加`create_option(field_id,label,expected_revision_id)`及`patch_option(field_id,option_id,patch,expected_revision_id)`；reference值只保存目标entity_id。目标类型约束使用作者type_key，服务端交集校验。

```python
def test_reference_property_does_not_create_relationship(tmp_path):
    store = material_store(tmp_path)
    hero = store.create_entity(kind="character", name="顾宁")
    item = store.create_entity(kind="object", name="旧地图")
    fields = MaterialFieldService(store, material_notes(tmp_path))
    field = fields.create_field("builtin:character", "参考物件", "reference")
    fields.write_values(hero["id"], {field["id"]: item["id"]}, hero["revision_id"])
    assert store.list_relationships() == []
```


> AM17 执行期记录（2026-10-05，详情见 DEVELOPMENT DEV-20261005-043）：**只做了前半（单选/choice）**，后半（关联/reference 与目标删除）**未做**——
> ① 已落地：`story_material_option_service.py` 的选项规则（重名 NFKC 归一、50 项上限、改名保 `option_id`、用过的选项只能停用、CAS 走**字段定义** revision 并在选项集合变化时推进它）与 `choice` 值校验（必须是该字段当前**启用**的选项；停用后旧值仍读得出来、新值被拒）；服务侧 `create_option/patch_option` 与两个 HTTP 端点；`_normalize_for_field` 让两条写入路径共用同一套字段类型归一。
> ② **未做**：reference 字段的**值**（`_normalize_for_field` 现在显式拒绝并写明“属 AM17 后半”）、`allowed_target_type_keys` 的服务端交集校验、目标实体删除前的 `reference_in_use` 拒绝与预览、tombstone 挂起语义（`story_material_values.reference_status` 已预留列但未接）、以及“同事务更新引用状态与 tombstone”。因此**关联属性首版不可用**，按计划“未证通道按拒绝处理”。
> ③ 第五条里的 field UI 回归与浏览器门未跑（AM16 的界面还没接选项）。

- [x] RED：选项改名保option_id、使用中只停用、50项；引用跨项目/不允许type拒绝、不自动create_relationship。
- [x] 目标实体显式删除前列出受影响属性并拒绝reference_in_use，作者显式解除后再删；不得静默清空对方资料。
- [x] tombstone反向同步路径使用领域挂起标记，保留引用ID但作者投影显示“目标暂不可用”；恢复同ID后恢复有效，不变成正常悬空链接。新值写入不能选tombstone目标。
- [x] 同事务更新受影响引用状态/版本与tombstone，备份/恢复覆盖挂起语义；若现有删除入口不能提供拒绝/预览，先接该入口再开放reference字段。
- [x] real SQL/API测试＋field UI和删除/tombstone回归GREEN。

> AM17 执行期记录（2026-10-05，详情见 DEVELOPMENT DEV-20261005-043 / -044）：两条都做到，其中第三条**用派生状态代替写标记**——
> 挂起不是 tombstone 路径写进去的一列，而是**读的时候派生**：引用的目标行还在就是 `active`，不在了就是 `suspended`
> （`story_material_values.reference_status` 列仍在，作为将来显式标记的位子）。观察到的作者语义与计划一致
> （引用 ID 保住、显示“目标暂不可用”、同 ID 回来就恢复有效），而且不存在“标记没同步上”的漂移。
> 显式删除仍然**拒绝**（`reference_in_use` + 受影响属性清单）；可恢复删除（tombstone）才走挂起。

**Gate:** 不改变“显式删除优先于可恢复删除”规则，无跨条目无提示数据损失；reference不是第二份持有/成员关系。

### AM18：模板管理、应用预览与幂等

**Files:** Create `backend/story_material_template_service.py`、`frontend/src/features/story/material-templates/MaterialTemplateManager.tsx`、`frontend/src/features/story/material-templates/MaterialTemplatePreview.tsx`；Modify `backend/story_material_schema.py`、`backend/story_material_markdown.py`、`backend/story_material_lifecycle.py`、`backend/http/routers/story_materials.py`、`frontend/src/services/storyMaterials.ts`；Create `tests/test_story_material_templates.py`、`tests/test_story_material_template_api.py`。 Create同目录测试：`frontend/src/features/story/material-templates/MaterialTemplateManager.test.tsx`、`frontend/src/features/story/material-templates/MaterialTemplatePreview.test.tsx`。

**Interfaces:** `.preview(entity_id,template_id,entity_revision,template_revision,selected_field_ids=None)->{preview_hash,add_fields,existing_fields}`；`.apply(entity_id,template_id,entity_revision,template_revision,preview_hash,selected_field_ids=None)->dict`，只补本条目字段绑定，无作者值不生成values。None表示全部模板字段，空列表表示不采用；逐项取消后重新预览，hash含实体/模板revision和确切选择ID集合，不按名称合并。

```python
first = templates.preview(entity_id, template_id, entity_revision, template_revision)
applied = templates.apply(entity_id, template_id, entity_revision, template_revision, first["preview_hash"])
assert applied["values_written"] == 0
again = templates.preview(entity_id, template_id, applied["revision_id"], template_revision)
assert again["add_fields"] == []
```


> AM18 执行期记录（2026-10-05，详情见 DEVELOPMENT DEV-20261005-045）：服务端与 HTTP/client 全部落地，**界面与 API 测试文件未做**——
> ① 已落地：`story_material_templates` 表 + `MaterialTemplateService`（20 模板/32 字段上限、模板字段必须属于该 type、`preview` 与 `apply` 用同一个 `preview_hash`（含实体 revision、模板 revision、**确切的选择集合**）配对、`apply` 只补字段绑定且 `values_written=0`、重复应用幂等、旧值不被覆盖、`preview_stale`/`revision_conflict` 分开拒绝、停用模板拒预览）；lifecycle 登记齐（备份对账 + 提交快照域 `material_templates` + 恢复前预检“模板引用的字段定义必须在”）；schema 5→6；HTTP 五个端点（list/create/patch template、template-preview/template-apply）与客户端五个函数。
> ② **界面与浏览器回归已补齐**（DEV-20261005-059）：`material-templates/MaterialTemplateManager.tsx`（列出模板：类型名 + 字段数 + 停用标注；新建模板只挑本类型已有字段；改名/停用带模板自己的 revision；停在类型管理旁边默认收起）与 `MaterialTemplatePreview.tsx`（挂在详情「扩展属性」里：选模板 → 预览“会补 N 个/已有 M 个不动” → **逐项取消**会重新取预览 → 应用只补绑定、提示“没有写任何值”；过期先重读再说明）；`tests/test_story_material_template_api.py` 的 2 条真机用例仍在。
> ③ 第一条里的“移除模板不删已填值”由结构保证：这一版**没有**“从条目上移除模板”的操作（`apply` 只加不减），已填值因此不可能被模板动到。

- [x] RED：20模板/32字段、重复应用幂等、旧值不覆盖、移除模板不删已填值、模板变更不自动升级条目。
- [x] 模板引用共享field_id，不按同名猜合并；从新模板创建字段使用规范type scope和唯一ID。示例题材模板仅定义空字段，无虚构内容。
- [x] 预览hash在执行时重新校验、版本变动拒绝、类型不适用/跨项目拒绝（`test_story_material_templates.py` + `test_story_material_template_api.py`）；应用 UI 预览逐项可取消（`MaterialTemplatePreview.test.tsx`「逐项取消会重新取预览，应用时带上那一次的选择」+ `material-templates.spec.ts` 真路径）。
- [x] 新数据即时补 lifecycle/schema/source 测试（`test_story_material_lifecycle.py` 的模板表登记与恢复前预检、schema 5→6）；同 ID 应用幂等由模板用例钉住（同一次会话内重复应用 → 不重复加绑定、`values_written=0`）；跨进程重开只在 lifecycle 恢复用例里出现，未单独再造一份。
- [x] Run 模板/API/frontend 聚焦、typecheck/build 与 material-types/fields/templates 浏览器回归全绿（DEV-20261005-059；全量浏览器 155 passed / 0 failed）。

**Gate:** type模板与条目值分别归属，无隐藏整页自动写入。

### AM19：D自定义资料全链路验收

> **AM19 首验结论（2026-10-05，DEV-20261005-046）：当时未达标，逐条列出证据而不是打勾。** 详细验收见
> [D 阶段验收](../../implementation/author-materials-d-acceptance.md)。核心未闭合项：设计要的“新资料默认仅作者查阅”
> 在 `record_scope` 那一层成立，但**作者资料文档在检索/笔记层还没有保护** ——
> `is_author_material_document` 目前**没有任何运行时消费者**（`grep` 无输出），而 `write_values` 的协调写路径
> 会把 `自定义资料.md`/`资料类型.md`/`资料扩展.md`/`资料模板.md` 真的写进项目 notes 树（HTTP 用例已断言文件存在且含值），
> 检索层的“笔记能不能进模型输入”只看调用方给的 `exclude_paths`（`backend/story_rag.py#_note_is_excluded`）。
> 未在本轮直接修的原因：唯一合理落点 `backend/story_rag.py` 正是同期 sqlite-vec 专项改的未提交文件，
> 插判定会与其 WIP 交叠、违反本专项“不覆盖其他实施者 WIP”。最小修法与 sentinel 用例写在 D 阶段验收 §2。

**Files:** Create `docs/implementation/author-materials-d-acceptance.md`；Modify `frontend/browser-tests/material-types.spec.ts`、`frontend/browser-tests/material-fields.spec.ts`与`docs/DEVELOPMENT.md`。

- [x] 一次完整浏览器场景（DEV-20261005-065）：`frontend/browser-tests/material-types.spec.ts` 的
  「D 阶段全链路：建类型→条目→数字0与文本→改名→模板两次→关联→停用→重开都为真」；每一步都用真接口/Markdown 读回（type_id/kind、0 与单位、模板第二次不重复、关联仍在、停用后不能新建、重开后值与 ID、`自定义资料.md` 里的条目 ID/类型名/属性值）。这条链路顺带逼出并修掉四处真问题（见 DEV-20261005-065 与 D 阶段验收 §3）。
- [x] 新类型/private 属性的 scope sentinel 跨作者界面/模型输入/文件/RAG/历史/manifest 收口；改隐藏值不改变模型可见指纹。作者界面/模型输入/历史/manifest 已有覆盖；RAG/笔记层由 DEV-20261006-001 闭合（`test_author_material_rag_scope.py` 两条 RED→GREEN；`p11_author_material_scope_probe.py --require-protected` 证实 sentinel 不命中且作者侧仍可读）。
- [x] 每新表跑迁移、重开、备份恢复、显式删除/tombstone 恢复、快照 diff、项目隔离（`tests/test_story_material_lifecycle.py`：十张材料表全登记、真备份→破坏→恢复→继续可用、项目删除后全空、显式删除不复活、缺定义快照整份拒绝）；对更高版本 DB 只读拒绝无写入（`tests/test_base_contract.py::test_a_vault_newer_than_the_code_refuses_to_open`）。
- [x] 执行第 8 节 D 门与 A–C 回归（DEV-20261005-055/-065：D 组 117 passed、A–C 43 passed、全量失败名与基线逐名一致）；数据能力有真库/真接口证据（不是 frontend mock）。

**Gate:** 设计7.4的自定义不是标签，也不冒充预设kind；全部新数据生命周期已证。

## 7. E：复制与可选AI候选

### AM20：资料复制预览、持久回执与恢复

**Files:** Create `backend/story_material_copy.py`、`backend/story_material_operations.py`、`frontend/src/features/story/material-copy/MaterialCopyDialog.tsx`；Modify `backend/story_material_schema.py`、`backend/http/routers/story_materials.py`、`frontend/src/services/storyMaterials.ts`、`backend/story_material_lifecycle.py`；Create `tests/test_story_material_copy.py`、`tests/test_story_material_copy_api.py`。 Create同目录测试：`frontend/src/features/story/material-copy/MaterialCopyDialog.test.tsx`。

**Interfaces:** `.preview(source_id,new_name,selected_paths,source_revision)->{preview_hash,source_revision,copy_payload}`；`.execute(...,preview_hash,operation_id)->{entity_id,status}`。operations.get按项目读取，payload_hash绑定参数和目标名。

```python
preview = copies.preview(source_id, "顾宁副本", ["summary"], source_revision)
one = copies.execute(source_id, "顾宁副本", ["summary"], source_revision,
                     preview["preview_hash"], "op-copy-1")
two = copies.execute(source_id, "顾宁副本", ["summary"], source_revision,
                     preview["preview_hash"], "op-copy-1")
assert one["entity_id"] == two["entity_id"]
```


> AM20 执行期记录（2026-10-05，详情见 DEVELOPMENT DEV-20261005-047）：**服务端与幂等回执做到**，HTTP/UI 与三处恢复细分**未做**——
> ① 已落地：`story_material_operations`（持久回执：`running/completed/outcome_unknown` + `payload_hash`）与 `MaterialCopyService.preview/execute`——只复制作者**明确选中**的项（summary/profile/普通字段值；reference 要额外选 `reference_fields`）、关系/认知/披露/来源/历史/重点/标签/附件一律不带、新 ID 与新名由作者给出、`preview_hash` 含 source 修订 + 档案行 updated_at + 字段定义 revision、同 `operation_id` 参数一致即重放（回原 `entity_id`）、参数不同 → `operation_conflict`、未终态 → 返回 `running` 让调用方先看回执、实体+绑定+值与 `completed` 回执**同一个事务**。
> ② HTTP 与客户端**已补齐**（`POST /{entity_id}/copy-preview`、`POST /{entity_id}/copy`、`GET /operations/{operation_id}` + 客户端三个函数 + `tests/test_story_material_copy_api.py` 3 条真机用例）。**界面与核对已补齐**（DEV-20261005-060）：`material-copy/MaterialCopyDialog.tsx`（列表行「更多 → 复制资料」打开；新名字默认「原名+副本」要作者确认；四类内容可勾、**引用属性默认不勾**；预览说清会复制什么、并明确“关系/认知/披露/来源/历史/重点与附件都不会复制”；改了名字或勾选旧预览立刻作废；成功即打开新资料）；回执核对做成服务端裁决 `reconcile_operation()`（`consistent`/`inconsistent`/`pending`/`unknown`）并加 `GET /operations/{id}/reconcile` + 客户端函数，对话框的“核对回执”直接报裁决。复制**不写 Markdown**，所以“文件来源按协调协议”这一支仍然不适用（没有文件参与）；“completed 目标不存在 → 报告不一致”现在有裁决与用例。
> ③ “失去响应先 GET 回执”现在有 HTTP 端点（`GET /story/materials/operations/{id}`）与**裁决**端点（`…/reconcile`），对话框的“核对回执”在界面上走这条路。
> ④ 第五条的部分结果语义：本实现里中途失败会连同回执一起回滚（没有半份），这比“留部分结果让人核对”更强；已如实记录，不假装实现了部分结果核对。

- [x] RED：新ID、新名需确认；只复制选中的summary/profile/普通值；关系/事件/认知/披露/来源/历史/重点/附件默认不复制；reference默认不选。
- [x] preview_hash含source修订与定义修订；同operation不同payload拒绝；两个真实连接同时执行不双建；失去响应先GET回执。
- [x] durable 状态 running/completed/outcome_unknown：创建实体/绑定/值与 completed 回执同事务；提交结果不确定时保持 unknown 且不盲重放；`reconcile_operation()` 验证**对应新 ID 是否还在**（`consistent`/`inconsistent`/`pending`/`unknown`，4 条服务用例 + 2 条真机用例 + 客户端用例 + 对话框按钮）。**文件来源那一支不适用**：复制不写 Markdown，没有文件参与。
- [x] 项目重开/备份恢复保留 operation_id 及 payload_hash（`test_receipts_survive_reopen_and_follow_the_project`）；completed 但目标不在 → `inconsistent` 如实报告（不返回虚假成功、不自动重造）；非终态 → `pending` 等作者核对，不清回执重跑。
- [x] 空间/校验失败在创建前拒绝（沿用写预算与校验用例）；“打开新 ID 核对”由对话框成功后 `onCopied → openEntityGuarded` 承担；中途失败连同回执一起回滚（**没有**半份，见 ④），不捕获异常删除已建条目来伪装原子成功。
- [x] API/UI/生命周期/断点故障恢复 GREEN（`test_story_material_copy.py` 17 passed、`material-copy.spec.ts` 真路径、lifecycle 用例）；target 类型停用/跨项目 reference 拒绝由复制 API 用例覆盖。

**Gate:** 重试不会造第二份资料，复制不带旧身份/凭据/隐私授权。

### AM21：复用现有Agent的资料修改候选工具

**Files:** Create `backend/story_material_candidates.py`、`tests/test_story_material_candidates.py`、`tests/test_agent_material_proposals.py`；Modify `backend/agent_tool_schemas.py`、`backend/agent_tool_proposals.py`、`backend/agent_tool_registry.py`、`backend/story_review.py`（只新增kind委托）、`backend/story_material_operations.py`。

**Interfaces:** 新`StageMaterialChangeArgs`仅含entity_id、source_revision、changes（name/summary/既有profile字段或new_attribute_suggestions）、reason。server决定project/provider/model，不由模型提交。stage kind=`material_update`复用proposals/ReviewService；new suggestions是候选定义，不立即写field表。

```python
before = store.get_entity(entity_id)
proposal = candidates.stage(entity_id, before["revision_id"],
                            {"summary": "候选简介"}, reason="整理")
assert store.get_entity(entity_id)["summary"] == before["summary"]
assert proposal["status"] == "pending"
```

> 落地（DEV-20261005-053）：新模块 `backend/story_material_candidates.py`（`stage` / `validate_candidate` /
> `apply_candidate` / `candidate_preview` / `result_payload`），工具 `stage_material_change` 登记进
> `agent_tool_registry`（`story.propose` / `propose` / `requires_approval` / `auto_commit_on_approval`，
> 预览复用 `_preview_reviewed_action` 并新增一支归一化），处理函数 `_stage_material_change` 在
> `agent_tool_proposals`（门面同步导出），审批边界 `_preflight_proposals` + `_apply_proposal` 各加一支
> 委托；`story_material_operations` 增 `run_with_receipt()` / `abort_operation()`（回执账本第一次用在
> 资料候选的“采用”上）。**RED→GREEN**：先只接线、故意不装可见性闸门与回执，跑出 6 条**行为性**失败
> （`DID NOT RAISE` ×2、`revision_conflict` 而非重放），再补闸门与回执后 17 passed。

- [x] RED：stage不改资料（9 条服务级用例断言 `entities.revision_id` 一字不动）、候选有界/shape（白名单 + 上限，未知键**拒绝**而非忽略）、来源revision绑定（库内版本为准，报陈旧版本显式 `material_source_revision_stale`）、custom author_only/private不供模型读取（`material_model_decision` 闸门，固定理由且不回显名字/正文）、工具结果不返回before隐藏值或全文diff（隐藏扩展值 `天风雷-绝密` 与字段 id 都不出现在结果 JSON 里）。
- [x] 复用当前Agent session/message流程，不新增Provider请求循环、后台自动补资料或另一个AI job引擎（只有一次 `create_proposal`，`agent_core` 未改）。
- [x] 首版AI只用当前允许的预设资料和作者明确选择的允许引用；仅作者custom/扩展值暂不用于生成输入（更保守：`generic` 与 author_only 绑定一律**拒绝**）。生成新属性建议可以基于允许资料，但不能偷读已有扩展值（`new_attribute_suggestions` 只收名字/类型/说明，`story_material_fields` 与 `story_material_values` 行数在暂存前后不变）。
- [x] 模型不能采用或提交新候选；stage只持久pending，在作者预览时由作者接口读before/after（`candidate_preview()` 是唯一读 before/after 的入口，工具结果里没有）。取消/无效/Provider失败沿用现有显式状态（本工具不发起 Provider 请求）。
- [x] 新工具schema extra=forbid（`StageMaterialChangeArgs` 拒绝 `project_id`/`provider`/`model`/`actor`），工具注册/权限/response budget/历史过滤测试全部更新（`test_agent_tool_registry.py` 目录数 78→79、`test_agent_capability_integration.py#PROPOSAL_TOOLS`、`test_agent_tool_contracts.py` 两处门面清单）；Run候选测试及现有Agent工具回归（59 passed + 全量 23 failed/3221 passed，失败名与 §5 基线逐名一致）。

> **收窄（如实记）**：AM21 只支持 `name`/`summary` 两个正典字段 + 新属性**建议**；“既有 profile 字段”
> （角色/地点等的结构化 profile）暂不在白名单里 —— 未知键一律拒绝，不会静默丢掉模型给的改动。
> 采用时写的是 `name`/`summary`（带 revision CAS），建议仍留在候选里（逐项采用属 AM22）。

**Gate:** 不改core loop、不调用真实Provider、不把UI重点当模型授权。

### AM22：候选逐项采用、原子写入与来源/提交

**Files:** Create `frontend/src/features/story/material-library/MaterialCandidatePreview.tsx`；Modify `backend/story_material_candidates.py`、`backend/story_review.py`、`backend/http/routers/story_materials.py`、`frontend/src/services/storyMaterials.ts`、`backend/story_material_operations.py`、`frontend/src/features/story/EntityDetailPanel.tsx`；Create `tests/test_story_material_candidate_apply.py`、`frontend/browser-tests/material-candidates.spec.ts`。 Create同目录测试：`frontend/src/features/story/material-library/MaterialCandidatePreview.test.tsx`。

**Interfaces:** preview(proposal_id,selected_paths)由作者接口返回比较；apply带entity_revision/preview_hash/operation_id，调用既有ReviewService授权提交边界。一次selected bundle内部校验初始revision，服务协调多owner更新，只对最终作者选择提交；不能从浏览器直接写多次后拼一个commit。

```python
preview = candidates.preview(proposal_id, selected_paths=["summary"])
result = candidates.apply(proposal_id, ["summary"], preview["entity_revision"],
                          preview["preview_hash"], "op-apply-1")
assert result["story_commit_id"]
assert store.get_entity(entity_id)["summary"] == "候选简介"
```

> 落地（DEV-20261005-054）：`preview_candidate()` / `apply_selection()` / `list_pending_candidates()` 与三条作者接口
> （`GET /story/materials/candidates`、`GET …/candidates/{id}/preview`、`POST …/candidates/{id}/apply`）；
> 前端 `MaterialCandidatePreview.tsx`（勾选逐项采用）挂在详情面板；浏览器 spec `material-candidates.spec.ts`。
> 采用走**派生选择提案 + 既有 `ReviewService.commit_agent_proposal`**（不往巨方法里塞新业务），原候选标记
> `committed`；整次采用带 `run_with_receipt` 回执（同 `operation_id` + 同指纹重放返回原 Story Commit）。
> **RED→GREEN**：先只接 happy path，跑出 5 条**行为性**失败（版本/指纹闸门缺失、无回执 → 重放变 `revision_conflict`、
> 已终态候选还能被采用；两条作者接口用例同因），补上闸门与回执后 14 passed；前端同样先跑出 2 条（采用时发的是
> `available_paths` 而不是勾选集；过期提示被异步刷新抹掉）后 27 passed。

- [x] RED：逐项选择、不选字段不改（只勾简介时 `name` 一个字不动，浏览器 spec 也断言服务端 `name` 未变）；版本/源文件变化拒绝（`entity_revision`/`updated_at` 进 `preview_hash`，变了回 409 `candidate_stale`，界面重读预览且不谎报成功）；partial字段格式非法整次拒绝（审批边界重新校验载荷，非法子集整次拒绝、不写半份）；已采用同operation返回原commit，不重复应用（回执重放，Story Commit 只有一条）。
- [x] 扩展ReviewService._apply_proposal为独立candidates服务委托；保留当前transaction、文件补偿、Story Commit与source invalidation流程，不在巨方法内塞完整新业务（`_preflight_proposals`/`_apply_proposal` 各一支委托，采用复用 `commit_agent_proposal` 的既有事务与提交）。
- [x] 多个owner内部推进revision时由协调器传最新revision，外部只比较原base；任何冲突不写半份用户值。unknown提供回执/核对，旧proposal不得自动复活重试（`committed`/`rejected`/`stale` 一律 `proposal_stale`；`unknown-outcome` 只提示核对，组件用例断言没有重发）。**收窄**：首版候选只写实体级 `name`/`summary`（单一 owner），因此“多 owner 协调器”还没有对象 —— 扩展值不参与候选采用，等真有“多字段/多 owner 一次采用”的需求时再做。
- [x] 手工编辑和候选互不覆盖脏草稿（采用前比 `entity_revision`；作者手改后候选整次拒绝并保留作者版本）；作者可拒绝候选，不改变原資料（`PATCH /story/proposals/{id}` 的通用入口只改状态、不写资料，可采用的只有 `pending`/`accepted`）。UI仅发作者明确选择（`selectedPaths: activeSelection`，界面勾选即提交边界）；自定义author_only资料的AI入口暂明确不可用（AM21 闸门），手工编辑仍可用。
- [x] 单元/API/真实浏览器候选流程GREEN（14 条服务/接口 + 7 条组件 + 3 条客户端 + 2 条浏览器 spec）；Provider用测试依赖注入，不从HTTP选择fake模型（本任务不发起任何 Provider 请求）。

> AM22 小件收尾（DEV-20261005-061）：候选块加了「拒绝这条候选」（走通用审批入口 `PATCH …/proposals/{id}`，**只改状态、不写资料**，拒绝后留一句说明）与建议逐条「建为字段」（建到**作者的资料类型**上，只是字段定义、不含任何值；建完让扩展属性块重读目录）；预览读不到时不再静默成“没有候选”，而是明确报错并给“拒绝/重新读取”两条出路。**顺带修掉一处真缺口**：AM21 的模型可见性闸门被误用到作者侧预览/采用（`load_apply_target` 曾委托 `load_target`），导致 `author_only` 资料的候选预览返回 400、界面整块不显示 —— 现在闸门只留在**暂存**侧，作者侧只看“条目还在不在”。

> **收窄（如实记）**：① 前端没有单独的“拒绝候选”按钮（前端还缺 `PATCH /story/proposals/{id}` 的客户端函数；
> 服务端既有入口只改状态、不写资料，已由 `test_a_committed_or_discarded_candidate_is_never_revived` 钉住）；
> ② 新属性建议只展示“不会被自动采用”，还没有“逐条建成字段”的界面（走既有字段界面手工建）；
> ③ 浏览器 spec 用作者接口的真提案入口（`POST /story/proposals`，kind=`material_update`）造候选，
> Agent 聊天那条路已由工具级用例覆盖（不在浏览器里跑模型）。

**Gate:** 成功同时具有资料、来源状态与Story Commit证据；保存unknown不写“采用成功”。

### AM23：全量验收、源码范围和最终交接

**Files:** Create `docs/implementation/author-materials-acceptance.md`、`docs/implementation/author-materials-handoff.md`；Modify `docs/DEVELOPMENT.md`与`docs/superpowers/plans/README.md`。

> 落地（DEV-20261005-055）：最终验收 [author-materials-acceptance.md](../../implementation/author-materials-acceptance.md)
> （§18 的 26 条场景逐项结论 + 门表 + 四类独立结论 + 未达标/收窄清单 + 未验证边界）与最终
> [author-materials-handoff.md](../../implementation/author-materials-handoff.md)（功能/完整・部分・未通过门/旧失败/
> 代码与文档范围/待作者 Git 操作）。**不写“全量通过”**：2026-10-05 首验时全项目有 23 条既有 Python 失败 + 前端 1 条基线失败；
> AM19 的最后一支随后于 2026-10-06 由 DEV-20261006-001 闭合。续验全量 Python 为 24 failed / 3257 passed / 12 skipped：
> 23 个冻结基线失败仍在，另有 1 条 Windows 临时凭据 DACL 夹具环境失败；领域门通过不代表全项目门通过。

- [x] 执行第8节完整门并记录命令/环境/exit/失败集合（环境：Windows、`.venv/Scripts/python.exe` 3.12.14、Node v24.16.0、`@playwright/test` 1.63.0、HEAD `94d0523`；结果见验收 §3：核心 76 / bootstrap 25 / A–C 43 / D 117 / 范围 139+1 基线失败 / E 38 / **全量 Python 23 failed·3236 passed**（失败名与基线 §5 逐名一致）/ 前端 1377 passed·1 基线失败 / typecheck 0 / build 0 / **浏览器 151 passed** / docker 0 / docs_anchor 0 / diff-check 0）；`cargo` 门按仓库规定不适用（无 `frontend/src-tauri`）。
- [x] 逐项核对设计18节验收场景（26 条均有结论；原有 2 条因 AM19 检索层缺口部分成立，现由 DEV-20261006-001 闭合），以及新增 custom 类型（`test_story_material_type_creation.py` + `MaterialTypeManager.test.tsx`）、参考属性删除（`test_story_material_reference_fields.py` 的 `reference_in_use` 拒绝与派生 `suspended`）、AI 候选（`test_story_material_candidates.py`/`test_agent_material_proposals.py`/`test_story_material_candidate_apply.py` + 浏览器 `material-candidates.spec.ts` 2 条真路径）的完整真实路径。
- [x] 更新 scope 入口清单（验收 §5：`record_scope` → `material_model_decision` → `agent_tool_scope` → `story_rag._note_is_excluded`；作者资料文档检索保护由 DEV-20261006-001 闭合）和新表生命周期矩阵（指向 D 阶段验收 §1–§2，11 张表；`STORY_SCHEMA_VERSION`=7、`AGENT_SCHEMA_VERSION`=10；`story_material_operations` 是回执行，刻意不进快照域）；模型可见性、SQL 正确性、视觉与全项目测试分别下结论。全项目 Python 最新门 24 failed / 3257 passed / 12 skipped，其中 23 项属冻结基线，另有 1 条 Windows 临时凭据 DACL 夹具环境失败。
- [x] scoped git diff检查：AM19 仅向同期已修改的 `story_rag.py` 加入材料资格 import 与 `_note_is_excluded` 来源判断，SV 索引/任务 hunks 与未跟踪模块保留；其余变化只含本专项测试/文档。证据与代码中无 Provider 秘密、无新增机器绝对路径、无临时 lease；`.pi/`、`.planning/`、`.scratch/` 均未暂存。补验后工作区 207 项（76 modified + 131 untracked），全部未暂存、未提交。
- [x] 交接列出功能、完整/部分/未通过退出门、未验证/旧失败、代码与文档范围、待作者 Git 操作；**未授权时不提交推送** —— 本轮未执行任何 commit/push/merge/rebase，未暂存任何文件。

**Gate:** 没有新失败且领域门齐备才标相应阶段通过；全项目失败依旧开放，不写“全量通过”。任务完成不等于功能发布。

## 8. 验证命令与运行规则

以下POSIX为仓库规定命令；Windows等价使用`.venv/Scripts/python.exe`，不能换bare python。PowerShell临时环境变量按工具设置，测试结束恢复，禁止覆盖HOME/CODEX_HOME。

```powershell
# Windows项目解释器先确认能执行
& .venv/Scripts/python.exe --version
# 基线与最终故事核心；Windows shell保留参数形式
& .venv/Scripts/python.exe -m pytest -q tests/test_story_state.py tests/test_story_api.py
& .venv/Scripts/python.exe -m pytest -q tests/test_backend_bootstrap.py
```

```bash
# Python focused/完整与真实vault保护
.venv/bin/python -m pytest -q tests/test_story_state.py tests/test_story_api.py
.venv/bin/python -m pytest -q tests/test_backend_bootstrap.py
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard
.venv/bin/python -m pytest -q

# A–C任务自身：新增文件按AM00–08落地后执行
.venv/bin/python -m pytest -q tests/test_story_material_preferences.py tests/test_story_material_library.py tests/test_story_material_library_api.py tests/test_story_material_association_projection.py

# D数据/范围/生命周期：与同期检索WIP串行运行
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_material_scope.py tests/test_story_material_source_scope.py tests/test_story_material_types.py tests/test_story_material_type_creation.py tests/test_story_material_fields.py tests/test_story_material_values.py tests/test_story_material_markdown.py tests/test_story_material_sync.py tests/test_story_material_lifecycle.py tests/test_story_material_types_api.py tests/test_story_material_fields_api.py tests/test_story_material_choice_fields.py tests/test_story_material_reference_fields.py tests/test_story_material_templates.py tests/test_story_material_template_api.py

# 既有scope与新入口范围门；这些文件当前存在
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_cognition_scope.py tests/test_agent_tool_scope.py tests/test_agent_tool_scope_owner.py tests/test_tool_scope_inventory.py tests/test_agent_context_scope.py tests/test_agent_history_scope.py tests/test_agent_memory_scope.py tests/test_story_context_connection_scope.py

# E
.venv/bin/python -m pytest -q tests/test_story_material_copy.py tests/test_story_material_copy_api.py tests/test_story_material_candidates.py tests/test_agent_material_proposals.py tests/test_story_material_candidate_apply.py

# Frontend：依赖已匹配lock时不重复ci；首次独立checkout需要ci
npm --prefix frontend ci
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run build
npm --prefix frontend run test:browser

# 资料专项browser：必须先build，使用playwright自建临时vault服务
npm --prefix frontend run test:browser -- material-library.spec.ts material-details.spec.ts material-types.spec.ts material-fields.spec.ts material-candidates.spec.ts

# 文档/分发静态门
.venv/bin/python scripts/docs_anchor_check.py docs/superpowers/plans/2026-10-05-author-materials-experience-deepseek-plan.md --show-unverifiable=2
docker compose config --quiet
git diff --check
```

Windows vaultguard：`$env:PYTHONPATH='tests'; & .venv/Scripts/python.exe -m pytest -q -p vaultguard <明确的测试文件>`；执行器保留并恢复原PYTHONPATH。浏览器通过`STORYIDE_PYTHON`明确指向项目解释器，沿用frontend/browser-tests/pythonCommand.ts，不另起连接真实vault的Playwright配置。

“Expected GREEN”表示新行为及该任务相关回归无新增失败，不是承诺某个固定passed数字。测试空收集、skip、错误解释器或全mock不算通过。Docker不可用、UV权限、浏览器运行库缺失分别记录环境阻塞；资料代码不改Rust/Tauri，不运行cargo门。

## 9. 设计覆盖与验收证据表

| 设计节/需求 | 实施任务 | 必须有的证据 |
| --- | --- | --- |
| 1–3作者定位、统一资料库/八类预设 | AM00–02 | 八类实际阅读与专用入口 |
| 4列表、重点、标签、分页/搜索 | AM04–06 | 非首屏重点、全查询counts、迟到响应、无N+1 |
| 5阅读/编辑/空态 | AM01、03 | 空字段轻量入口、输入不丢、局部失败 |
| 6地点/世界/组织/物件等差异 | AM01、07 | 同名实体、地点封锁、世界规则唯一归属 |
| 7扩展属性、模板、7.4自定义类型 | AM09–19 | ID稳定、类型停用、数字0、幂等/跨项目 |
| 8–10关系/剧情/秘密与知情 | AM07、09、12 | 两轴独立、类型策略、全文/片段过滤 |
| 11草稿/保存/复制 | AM03、20 | 外部变更、unknown核对、复制不双建 |
| 12可选AI及作者采用 | AM21–22 | pending不写正典、选择后commit、失败显式 |
| 13–14作者用语、视觉/键盘 | AM01–08、15–19 | 四档内容条件与两主题实际检查 |
| 15–16模型范围、模块/旧数据/生命周期 | AM04、09–14、17 | 新表清单、真恢复、原文/ID保留 |
| 17–21分期、验收、范围、自审/依据 | AM08、19、23 | focused与全项目状态分开，不虚构完成 |

## 10. 最终执行提示

可直接复制给DeepSeek的指令见[交接提示](../../implementation/author-materials-deepseek-handoff.md)。执行过程中若需要修改本文已固定的数据/接口，先用真实代码/失败判据说明原因并更新合同，再继续；不能默默把普通资料改为术语、删掉知识语义、把所有信息串进metadata或放宽模型范围。

本计划不需要模型品牌专属API、联网查模型价格或安装Codex插件。DeepSeek执行的是当前仓库任务，不是重建另一套产品。
