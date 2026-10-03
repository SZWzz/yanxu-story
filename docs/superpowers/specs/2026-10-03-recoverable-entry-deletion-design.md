# 规则条目可恢复删除（tombstone）设计

> **依据**：作者 2026-10-03 裁定 —— **保留跨保存"剪下再粘回"的恢复能力**（记录见 `docs/DEVELOPMENT.md#DEV-20261003-022`）。
> **上游**：[稳定身份设计](2026-10-03-handwritten-rule-entry-identity-design.md) §2 目标 2、§4.2 已选语义。
> **执行口径**：[修订 Plan A](../plans/2026-10-03-handwritten-rule-entry-identity-plan-a.md) §0.1 第二行、§3 Task 4 Step 1/2/4。
> **状态**：设计已出；实现与验收未完成前**不得物理清场**（Plan A §3 Task 4 Step 1）。

## 0. 一句话

清场不再物理删除：命中清场候选的记录**先整体快照进 tombstone，再从活表移走**（外键级联照旧发生）；
粘回时**按原 ID 把快照原样写回**（父先子后）。于是"剪下 → 保存 → 粘回 → 保存"之后拿回的是
**同一条记录**：原 ID，以及立绘、关系/事实、认知、披露、档案、世界归属与故事线成员。

## 1. 为什么不是"保留行 + 读时过滤"（实测依据）

| 事实 | 证据 |
| --- | --- |
| 每个连接都开 `PRAGMA foreign_keys = ON` | `backend/story_state.py#_open_connection`（第 375 行） |
| 删 `entities` 一行会**级联**清掉 6 张子表 | 临时库实测 `PRAGMA foreign_key_list`，见 §3 矩阵第 1 行 |
| 删引用行还有**非外键**的显式清理（附件/披露/认知/可见性授权） | `backend/story_entity_reference_repository.py#_REFERENCE_TABLES`（4 张表） |
| 同上，清理函数本体 | `backend/story_entity_reference_repository.py#delete_record_references` |
| 删除世界规则会顺手删世界归属 | `backend/story_world_rule_ownership.py#entity_deleted` |
| `status` 不是"活记录"过滤器：`list_entities(status=None)` 是全仓通用写法 | 共 11 处调用点，含 `backend/context_builder.py` 第 200 行与第 565 行（送进模型输入的两处）、`backend/knowledge_graph.py` 第 200 行、`backend/story_search_repository.py` 第 75 行、`backend/story_semantics.py` 第 105 行、`backend/story_review.py` 第 85 行、`backend/story_record_markdown.py` 第 768 行等 |

⇒ 把"已删"记录留在活表里再用 `status` 过滤，要么改 11 处读路径（其中两处是模型上下文与检索），
要么让已删记录继续进模型输入与检索。两条都不接受。**移走 + 快照**是唯一不扩散改动的形态。

## 2. 表

新增 `story_entry_tombstones`（`backend/story_schema.py` 加一个 `ENTRY_TOMBSTONE_SCHEMA` 常量，
并在 `#initialize_extension_schema` 末尾 `executescript`；与 `WORLD_RULE_PROFILE_SCHEMA` 同一登记方式）：

```sql
CREATE TABLE IF NOT EXISTS story_entry_tombstones (
    id TEXT PRIMARY KEY,               -- tombstone 自己的 id（稳定，可引用）
    project_id TEXT NOT NULL,
    record_type TEXT NOT NULL,         -- entity | relationship | fact | thread
    module TEXT NOT NULL,              -- world | entities | relations | threads（复活时回哪个模块）
    record_id TEXT NOT NULL,           -- 原 ID：粘回时按它写回
    marker_key TEXT NOT NULL DEFAULT '',  -- 原文 marker 键（'entity:<id>' 一类）
    source_key TEXT NOT NULL DEFAULT '',  -- 原 story_rule_source（手写条目是 position:…）
    natural_key TEXT NOT NULL DEFAULT '', -- kind + 名称（无 marker 的粘回按它认）
    payload_json TEXT NOT NULL,        -- 快照（§3 矩阵），**不含章节正文**
    operation_id TEXT NOT NULL DEFAULT '',
    reason TEXT NOT NULL DEFAULT 'rule-document-removal',
    tombstoned_at TEXT NOT NULL,
    UNIQUE (project_id, record_type, record_id)
);
CREATE INDEX IF NOT EXISTS idx_story_entry_tombstones_project
    ON story_entry_tombstones(project_id, record_type);
CREATE INDEX IF NOT EXISTS idx_story_entry_tombstones_natural
    ON story_entry_tombstones(project_id, module, natural_key);
```

**不存正文**：快照只装记录行与关联行（结构化字段），不装章节正文、不装 Markdown 全文。
序列化后有预算（默认 256 KiB）；**超预算就拒绝 tombstone、把记录留在活表里并报可见错误**
——任何情况下不为了让清场跑通而丢作者数据。

**只读"这个库里真的有的表"**（实施时量出来的必要修正）：矩阵里有几张是后加的表
（`story_world_rule_profiles` 就是），老库或别人还在途的 worktree 里可能还没建；表不存在就跳过
（没有什么可快照的），不让整条可恢复删除因为一张未入库的表而失败。矩阵的**覆盖**仍由 §9-4/§10
那条"按活库量出的分母"守着：分母里有的表必须进矩阵，矩阵里多出来的名字要么活库有、要么登记为
"尚未入库的表"。

新模块 `backend/story_entry_tombstones.py`（只有它写这张表）：

| 函数 | 职责 |
| --- | --- |
| `tombstone_record(store, record_type, record, *, module, operation_id, reason) -> dict` | 一个事务：读全 §3 矩阵 → 写 tombstone → 走**今天那条删除路径**（外键级联照旧，非外键清理照旧）。**不写任何文件。** |
| `revive_tombstoned_entries(store, view) -> list[dict]` | **只在写路径**调用：扫本轮四份文档的条目，按 §4 的次序复活；返回复活回执。 |
| `revive_tombstone(store, tombstone, *, module) -> dict` | 一个事务：父先子后按原 ID 写回快照；同 ID 已在活表则报冲突、不覆盖。 |
| `purge_expired_tombstones(store, *, now=None, limit=…) -> dict` | 保留期限（§6）。只删 tombstone 行（活表里早就没有它了），不写文件。 |
| `list_tombstones(store, *, record_type=None, module=None) -> list[dict]` | 项目作用域只读投影（测试与后续面板用）。 |

**两个必须新开的写路径**（勘察实测，不能指望现成接口）：

1. **`create_*` 一律自铸新 id**（`backend/story_entities_repository.py#create_entity` 等），没有任何创建接口接受调用方给的 id
   ⇒ 复活必须是**一次显式的"按原 id INSERT"**。仓库里已有的同形先例是
   `backend/story_commit_repository.py#restore_commit`（用原 id 与原 `metadata_json` 重插 entities/facts/relationships/threads）
   —— 复活照它的写法走，不另发明。
2. **从属行必须在记录之后重建**：写 `story_assets`/`story_cognitions`/`story_disclosures`/`story_visibility_grants`
   的接口会校验目标记录存在（`backend/story_state.py#_resolve_scope_reference`，缺记录抛
   `scope reference points at a missing record`）⇒ 复活次序只能是"记录 → 从属行 → 故事线成员"。

**`revision_id` 与 id 复用的口径**（必须显式改写，不能默认）：记录复活后 `revision_id`/`updated_at` **重新签发**，
`source_stamp` 保留；原 id 会被**主动复用**，这与 `backend/story_state.py` 第 771–775 行（DEC-007 的注释）
把"id 是一次性、永不重用"当作悬空引用无害的理由相冲突 —— 本节即那条假设的显式修订，
实施时按它复核依赖该假设的代码。

**报数口径**：进 tombstone **不算 `deleted`**（RED 判据要求 `deleted.entities == 0`）。新增独立桶
`result["tombstoned"]` 与 `result["documents"][module]["tombstoned"]`；`skipped`/`errors` 的语义与
`backend/story_record_markdown.py#_module_has_application_error`、`#can_reconcile` 读的字段**一律不动**
（否则清场的三门会被自己的新计数打红）。

## 3. 快照矩阵（§0.1 要求的十一项逐项落点）

**这张矩阵不是手抄的**：`tests/test_story_tombstone_matrix.py` 造一份"每个项目作用域表都有一行"的
夹具，删掉一条实体，**量出实际少了行的表集合**，断言它 ⊆ 本矩阵；新增一张会跟着删的表却没登记，就红（§10）。
下面第 3 列是今天**谁**删它（实测，不是推断）：

| # | §0.1 要求 | 涉及的表 / 列 | 今天谁删 | tombstone 快照 | 粘回 |
| --- | --- | --- | --- | --- | --- |
| 1 | tombstone、原 ID | `entities`（整行） | 显式 `DELETE`（`#delete_entity`） | 整行 | 按原 ID 插回，`revision_id`/`updated_at` 发新的 |
| 2 | 关系 | `relationships.source_entity_id/target_entity_id` | 外键级联 | 整行 | 原 ID 插回 |
| 3 | 关系阶段 | `relationship_episodes.relationship_id` | 外键级联（二级） | 整行 | 原 ID 插回 |
| 4 | 事实 | `facts.subject_entity_id/object_entity_id` | 外键级联 | 整行 | 原 ID 插回 |
| 5 | 认知 | `story_cognitions.knower_entity_id`（级联）与 `record_type/record_id`（显式） | 两者都有 | 整行 | 原 ID 插回 |
| 6 | 披露 | `story_disclosures.record_type/record_id`、`audience`（实体时） | `#delete_record_references` | 整行 | 原 ID 插回 |
| 7 | 附件（立绘/媒体引用） | `story_assets.record_type/record_id` | `#delete_record_references`（**无外键**） | 整行；**媒体文件本身不动** | 原 ID 插回，媒体路径不变 |
| 8 | 可见性授权 | `story_visibility_grants.entity_id`（级联）与 `record_type/record_id`（显式） | 两者都有 | 整行 | 原 ID 插回 |
| 9 | 档案 | `story_entity_profiles.entity_id` | 外键级联 | 整行（`project_id + entity_id` 复合主键） | 原样插回 |
| 10 | 世界归属 | `story_world_rule_owners.rule_id`、`owner_world_id`；`story_world_rule_profiles.entity_id` | `#entity_deleted` 删绑定；profile 走级联 | 整行 | 原样插回 |
| 11 | 故事线成员 | `threads.entity_ids_json`（成员是 JSON 列，不是子表） | `#_detach_entity_from_threads` 逐条改 | 每一条受影响线程的**改前完整成员表** | 按改前顺序写回（CAS 同 `#_detach_entity_from_threads`） |
| 12 | 故事线节点 | `story_thread_nodes.thread_id` | 外键级联 | 整行（删故事线条目时） | 原 ID 插回 |
| — | 导航目录成员 | `story_catalog_members.record_type/record_id` | **今天不删**（会留悬空行） | 不处理（保持今天的语义） | 无需恢复（从未被删） |
| — | 章节 POV / 参与者 | `chapters.pov_entity_id`、`chapters.participant_entity_ids_json` | **今天不删**（既无 FK 也不在 `_REFERENCE_TABLES` 里，**已经是悬空状态**，且 `backend/story_commit_repository.py` 第 433 行把悬空 POV 当损坏） | 不处理（这是**既有缺陷**，与"可恢复删除"是两件事） | 不适用；若作者要修，另开一条 |

关系/事实/故事线条目各自的删除只涉及上表的子集：`relationship` → 第 2/3/5/6/7/8 行，
`fact` → 第 4/5/6/7/8 行，`thread` → 第 12 行。

**保留既有保护**：世界仍绑定规则时 `#assert_entity_delete_allowed` 抛 `world_has_rules` ——
tombstone 走同一条预检，**不因为改成可恢复就绕开它**（Plan A §3 Task 4 Step 2 末句）。

## 4. 粘回：触发、次序与置信度

**只在写路径**（`backend/story_record_markdown.py#sync_story_rule_documents` 拿到解析结果之后、
任何模块分配之前）调用 `revive_tombstoned_entries`。**读入口一个字节都不写**（Plan A Task 4 Step 3 的
边界；`read_story_rule_documents` 保持只读）。

认领次序（高置信在前，越低越保守）：

1. **marker 键**：条目带 `<!-- storyide:entity:<id> -->`，且活表里没有 `<id>`，而 tombstone 里有
   （`project_id + record_type + record_id` 命中）⇒ 复活。**这是"连着 marker 一起剪下再粘回"那条路。**
2. **唯一自然键**：条目无 marker（手写），且该项目该模块下**恰好一条** tombstone 的自然键与之相同
   ⇒ 复活。多于一条 ⇒ 不复活（落成新建），并 warning。

复活次序：世界/人物 → 关系 → 事实 → 故事线（父先子后）。同一轮里若某条 tombstone 的父记录也在这轮复活，
先复活父记录。

## 5. 恢复冲突（逐条，全部要有判据）

| # | 情形 | 处置 |
| --- | --- | --- |
| C1 | 同一轮两块条目抢同一条 tombstone（两个同名手写块） | **不复活**，进 `needs_decision`；不猜 |
| C2 | marker 的 kind/模块与 tombstone 不符，或跨项目 | **不复活**，按今天的"未知 marker"口径处理 |
| C3 | 关系/事实复活时端点实体仍缺（父没被粘回） | 不复活该子记录，报 `blocked_dependency`（§0.2 已有的一幕） |
| C4 | 保留期已过、作者显式删除过，或 tombstone 在并发里被清掉 | 无 tombstone 时：**带 marker** 的粘回一定**报出来**（`warnings` 说"原关联无法自动恢复"，并把未知 marker 交作者裁决，不猜成新建）；**无 marker** 的按新建处理 —— 此时已经没有任何东西指向旧身份了，不假装恢复 |
| C5 | 复活时活表里已存在同 ID 的行（并发写了同一 ID） | 报冲突、**不覆盖**；记录留在活表 |
| C6 | 作者在详情页显式删除（`#delete_story_record`，DEV-015 的行为） | 显式删除**优先于**恢复：同时删掉该记录遗留的 tombstone |

## 6. 保留期限

- 默认 **30 天**；`STORYIDE_TOMBSTONE_RETENTION_DAYS` 可覆盖（限 1–3650，越界取默认并 warning）。
- 清理只在**写路径**顺带做（同一次清场那一刻），每趟**有界**（默认 50 条）；读路径不做任何清理。
- 清理只删 tombstone 行（活表里没有它了），**不写文件**。
- 期限过后粘回：按 C4 处理（新建 + 可见提示），**不假装恢复**。

## 7. 备份、项目删除与"恢复备份之后"

- `story_entry_tombstones` 登记进 `backend/story_backup.py#_OPTIONAL_COUNTED_TABLES`
  （`tests/test_story_navigation.py#test_every_project_scoped_table_is_backed_up_or_registers_a_reason`
  与 `tests/test_story_navigation.py#test_a_lazily_created_project_table_cannot_stay_off_the_backup_inventory` 会守着这条）。
- **诚实标注**：只读复算显示这两条守卫**在本轮改动之前就已经有未登记的表**（`project_relation_types`、
  `story_entity_profiles`、`story_world_rule_owners`、`story_world_rule_profiles`）⇒ 本设计只保证
  **自己的新表已登记**，不把这两条守卫的绿当成"新表已登记"的证据，也不顺手替别人改（那些表属于并行会话的在途工作）。
- 备份归档本身是**动态发现**的（`backend/story_backup.py#_scope_snapshot` 用 `sqlite_master` + `project_id` 探测），
  所以 tombstone 表只要带 `project_id` 就自动进归档；要登记的只是 manifest 的行数对账。
- 项目删除同样是动态发现（`backend/story_state.py#_project_scoped_tables`），新表会被自动删掉；
  tombstone 不跨项目、不跨库。
- **从备份恢复之后 tombstone 仍在**（它是表里的行），粘回照样可恢复；期限按**绝对时间**判
  —— 恢复一份很旧的备份之后，过期 tombstone 会在下一次写路径清场时被清掉，这是有意行为。

## 8. 与作者文档（Markdown）的关系

1. **tombstone 不写任何文件**，因此也**不再摘掉"关联生成块"**（今天的
   `backend/story_record_markdown.py#remove_stale_record` 会替被删实体删掉它那几支生成的关系/事实块）。
   作者没剪的内容，不再被连带改掉 —— 这正是"剪下再粘回"能成立的前提。
   顺带消掉一个既有隐患：今天的清场是"**先写 关系.md（DocumentService 自己提交）→ 再删库行**"，
   跨两个提交点且失败不回滚文件；tombstone 路径**零文件写入**，快照与移走在**同一个事务**里完成，
   没有"文件改了、库没删"的中间态。
2. 实体被剪下、而它的关系条目还留在 `关系.md` 时：关系模块解析不到该实体 ⇒ 报
   **"等待被剪下的实体（可粘回）"**（`blocked_dependency` 一族），**不当硬错误、不执行清场**。
   可见、可解释、零破坏。
3. 作者显式删除（详情页）仍然是"连着文档块一起删"的完整删除 —— 那条路的语义不变（见 §8.1）。

## 8.1 只改哪一条删除路径（边界，必须显式）

勘察列全了四类记录的所有物理删除调用点，本设计**只把反向同步的清场那一支改成可恢复删除**：

| 删除路径 | 入口 | 本设计 |
| --- | --- | --- |
| **反向同步清场** | `backend/story_record_markdown.py#remove_stale_record`（由 `#_reconcile_stale_candidates_incumbent` 与关系/事实/故事线清场调用） | **改成 tombstone**（本文全部内容） |
| 作者显式删除 | `backend/story_record_markdown.py#_delete_story_record_impl` → `DELETE /story/entities/{id}`、`DELETE /story/relationships/{id}` | **不变**：确认后连文档块一起删；同时清掉该记录遗留的 tombstone（C6） |
| AI 提案落地 | `backend/story_review.py#_apply_proposal` | **不变**（是审查过的显式落地，不是"作者从文档里剪掉"） |
| 从历史提交恢复 | `backend/story_commit_repository.py#restore_commit` | **不变**（它本来就是"用原 id 重插"的恢复器，是本文复活写法的先例） |
| 项目删除 | `backend/story_project_repository.py#delete_project` | **不变**（项目作用域表动态发现，tombstone 表自动被清） |

## 9. 验收判据

后端（先红后绿；`tests/test_story_entry_recovery.py` + `tests/test_story_tombstone_matrix.py`）：

1. 手写条目剪下保存：`deleted.entities == 0`，且该记录**离开活表**（不再是幽灵）。
2. 带 marker 的块剪下保存：同样是可恢复删除，**不是** `deleted.entities == 1`。
3. 粘回保存：原 ID、立绘（`story_assets`）、关系（`relationships` + `relationship_episodes`）、
   认知、披露、档案、世界归属、故事线成员**逐项**回到原值（按 ID 断言，不按名字反查）。
4. §3 矩阵的量法：删一条实体前后对比每张项目作用域表的行数，少掉的表集合 ⊆ 矩阵。
5. 超预算快照：拒绝 tombstone，记录留在活表，报可见错误。
6. 世界仍被规则绑定时：`world_has_rules` 仍然拒绝（保护不因可恢复而放宽）。
7. 保留期：伪造 `tombstoned_at` 超过期限 ⇒ 写路径清掉该行；此后粘回按 C4 建新记录并提示。
8. C1/C2/C3/C5/C6 各一条判据；C6 断言显式删除会连带清掉 tombstone。
9. 读入口（`#read_story_rule_documents` 与 Agent 读路径）用 writer spy 证明**零写入**，
   且不复活、不清场。
10. GOLDEN（`tests/test_story_rule_sync_projection.py`）逐字不变；身份两套（sync/dependencies）全绿。

## 10. 反腐烂

- 快照矩阵由**量出来的分母**守（§3、§9-4）：新加一张会跟着记录一起消失的表，不登记就红。
- tombstone 表进备份清单（§7），否则 `test_story_navigation` 红。
- 清场候选的判据从"位置键是否还在文档里"改成"**本轮是否被认领**"（设计 §4.2）：
  这次替换之所以允许，是因为落地动作已经是可恢复删除；判据替换与动作替换**同一次提交**完成，
  不允许出现"换成按认领判 + 仍然物理删"的中间态。
  **实施时的一处偏离（如实记）**：判据替换只落在**实体/世界**（位置键幽灵就长在那里）；
  关系/事实/故事线沿用既有的**签名判据**（它们本来就是按"端点+类型+谓词"这种语义签名判的，
  不是位置键判据），只把动作换成 tombstone。

## 11. 不做的事

1. 不做回收站面板（面板是后续作者面工作；本轮只保证数据与判据）。
2. 不改作者显式删除的语义（DEV-015 已交付"确认后删除"，保持）。
3. 不修已经错位的存量挂件（设计 §2 非目标 1 不变）。
4. 不把 tombstone 用来做别的事（不当审计账、不当撤销历史）。
