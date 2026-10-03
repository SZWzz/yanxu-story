# 手写规则条目的稳定身份（设计）

**一句话**：`人物.md` 这类规则文档里的**手写条目**目前用"序号位置"当身份，任何插入/删除/搬移都会让
后面所有条目的身份整体错位——立绘、人物认知、pov 许可这些按记录 id 挂的东西会跟到别人身上，还会留下
删不掉的同名幽灵。本设计给它们补上**显式稳定身份**（marker），并用"两趟认领"让身份在补上之前也不出错位。

- 状态：设计已确认，**未落码**（等 `backend/` 的在途拆分重构入库后再实施）
- 相关既有口径：[0.3.3 故事知识层 spec](2026-09-09-0.3.3-story-knowledge-layer-spec.md) 的反向同步边界

---

## 1. 问题

作者在编辑器里手改 `人物.md`，故事资料不更新——那是写路径漏挂同步（已单独修）。修好之后暴露出来的
是**同步引擎自身的性质**：手写条目没有 marker，`backend/story_rule_documents.py#_rule_entry_identity`
给的兼容身份是 `position:{module}:{path}:{index}`，而
`backend/story_record_markdown.py#_find_entity_for_rule` 只认这个键（注释写明 "never by display name"），
反向同步又从不给手写条目补发 marker。于是顺序一动，键就换了主。

### 1.1 实测证据（临时用例，跑后删除）

| 场景 | 观察 |
|---|---|
| 给「甲」挂一张立绘，然后在文件**最上面**插入「丁」 | `created.entities=1 updated.entities=3`；记录 id 全部错位一格；**立绘持有者变成「丁」** |
| 把「甲」那一段**剪到末尾**（中间态先落一次盘） | 剪掉的中间态出现**两个「丙」**；粘完后立绘落在**「乙」**身上 |
| **删掉最前一段** | `deleted=0`（作者删的那条其实没被删）；留下**两个同名「丙」**；手写的「甲 → 丙」显示成**「乙」→ 丙** |
| 在重名状态下再写一条关系 | `skipped.relationships=2`，`errors: ambiguous entity reference: 丙`，包括原本正常的那条关系也不再更新 |
| 同一套动作走一直有同步的 `/api/notes` 老路径 | **逐项同形**（立绘同样落到「乙」） |

最后一行是关键定性：**这不是哪条写路径引入的，是同步引擎的既有性质**；单次显式提交（Ctrl+S）同样会
产生上面第三行那个幽灵。

## 2. 目标 / 非目标

**目标**

1. 插入、删除、整段搬移、原地改名之后，条目的**记录身份不变**，挂在它上面的东西（立绘、人物认知、
   pov 许可、历史）跟着**人**走，不跟着位置走。
2. 手写条目在首次同步后被补上显式身份，此后连"名字歧义"都不再影响身份。
3. 判不出来的时候**不猜**：报给作者，不静默改正典。
4. 编辑器里不出现"工具改写正文导致光标跳走/草稿回环"。

**非目标**

1. **修不回已经错位的存量挂件**：立绘此刻就挂在旋转后的记录上，数据里没有任何东西记录它本来属于谁。
2. 候选配对的**点选裁决面板**（本轮只报状态，不做面板）。
3. 完全在编辑器外改盘上的规则文档（没有文件监听，导入仍需在 StoryIDE 里保存一次）。

## 3. 已确认的四条约束（决策记录）

| 决定 | 选择 |
|---|---|
| 落地时机 | 先出设计与 spec，**等 `backend/` 的未入库拆分 WIP 入库后再落码**（避免两个会话同时写同一批未跟踪文件） |
| 能否改写作者的文档 | **可以**：允许往手写条目补 marker，并接受改前端 |
| 同步时机 | **保留"保存就同步"**（自动保存也同步），接受打字过程中 buffer 被重挂 |
| 范围 | **四类条目一起**：world / entities / relations / threads（落在世界.md、人物.md、关系.md、故事线.md；共用同一个身份函数与同一套 marker 机制） |

## 4. 设计

### 4.1 两趟认领（核心算法）

对每个模块（world/entities、relations、facts、threads），把"逐条查表"改成**一趟分配**：

| 趟 | 规则 | 解决什么 |
|---|---|---|
| 1a | marker 指向的记录（`entity:<id>` / `relationship:<id>` / `fact:<id>` / `thread:<id>`） | GUI 生成的条目，身份永不变 |
| 1b | 在**剩下的**条目与记录里按 `(kind, name)` **唯一**配对 | 重排保身份：条目搬到哪，记录跟到哪 |
| 2 | 仍未配上的条目按 `entry_key`（含 `:copy:N`）配未被认领的记录，**且仅当该模块内"未认领条目"与"名字已从文档消失的未认领记录"恰好各一个、位置键又对得上** | 原地改名判为"同一条记录改名"，不分叉 |
| 3 | 仍剩下的条目 → 新建记录 | 真的是新条目 |
| 4 | 仍剩下的记录 → 交清场判据 | 作者删掉的那条真的被删 |

配对完成后，**每条被认领的记录把 `entry_key` / `source_stamp` 重绑到本轮配上的条目的键**（走
`_sync_write`，它本来就只 own `story_rule_source` 那一格）。这是"位置自愈"：键永远反映当前顺序，
下一轮不会因为旧键残留而误配。

**推演一：原地改名**（位置不变、名字变了）。条目 `丁@0 乙@1 丙@2`，记录 `R0(甲) R1(乙) R2(丙)`：
1b 认领 乙→R1、丙→R2；2 用 `pos:0` 命中 R0 → R0 改名成丁。**R0 还是 R0**，立绘留在它身上。

**推演二：同一次保存里"改名 + 在最上面插一条"**。条目 `戊@0 丁@1 乙@2 丙@3`，记录
`R0(甲) R1(乙) R2(丙)`：1b 认领 乙→R1、丙→R2；2 会拿 `pos:0` 把 R0 判给「戊」，而「丁」新建 ——
**这会把甲的身份（连同立绘）送给戊**。字节层面它与"甲被删、戊丁都是新加的"完全不可区分，所以这一形态
必须落到 4.6 的安全阀。

**结论**：单条改名、纯插入、纯删除、整段搬移都能自动判对；只有"同一次提交里既改名又增删"这一形态需要
裁决，而作者一旦有 marker，这一形态也不再歧义。

### 4.2 清场判据

第 4 趟从**"位置键是否还在文档里"**改成**"本轮是否被认领"**。今天幽灵删不掉的直接原因就在这：删掉
「甲」之后「乙」占了 `position:0`，"`position:0` 仍在文档里"这句话成立，甲那条记录于是被豁免。改成按
认领判，它会被正常删除，并按现有 `remove_stale_record` 级联删掉它的关系/事实、把它从故事线里摘掉。

现有的"文档为空 / 文档不合法就不做破坏性同步"护栏不动。

### 4.3 补 marker（promotion）

**同步本身绝不写文件**（它还在 agent 读路径上被调用）。分工是"同步出计划、调用方落盘"：

1. `sync_story_rule_documents` 在结果里多返回一份 **promotion plan**：按文档分组，列出"哪个手写条目
   该在哪一行插什么 marker"（条目 → 本轮认领到的记录 id → marker 文本 → 行号，1 基）。只算，不写。
2. 调用方（`backend/http/routers/documents.py#sync_saved_story_rule_document` 与 `/api/notes` 共用的
   同一处）拿到计划后**每份文档一次 CAS 写入**：读当前字节 → 指纹必须等于刚才那次保存产出的指纹 →
   插 marker → 走 `backend/story_rule_documents.py#_write_story_document`（它的 operation journal 与
   `author="story-sync"` 就是为这条路径准备的）。
3. marker 形态与 GUI 生成的块**逐字一致**：`<!-- storyide:entity:<id> -->` **紧贴**在 `### 标题` 上一行
   （中间不空行）；世界条目是 `- 名字：说明` 前面那一行。类型→marker 的映射复用
   `backend/story_rule_documents.py#_remove_story_rule_block` 里已有的那四支，不另抄一份。
4. **幂等与自愈**：已是 marker 身份的不进计划 → 第二次保存计划为空 → 只有作者那一次写。作者手删
   marker → 下一轮重新补。

### 4.4 回执契约

```jsonc
"story_sync": {
  "promotion": {
    "documents": {
      "人物.md": {
        "content_fingerprint": "<补完 marker 之后的指纹>",
        "insertions": [{ "line": 12, "text": "<!-- storyide:entity:ent_x -->\n" }]
      }
    },
    "skipped": [{ "path": "关系.md", "reason": "cas_conflict" }]
  }
}
```

**用行号而不是字符偏移**是刻意的：偏移在 Python 是码点、在 JS 是 UTF-16 码元，遇到非 BMP 字
（如 𠮷）会错位一格，且只在特定人名上炸。行号让前端在自己的字符串上自己算偏移，绕开整个问题。

两条精度约定：

- `line` 是**作者这次发出去的正文**里的 1 基行号（不是补完 marker 之后的那份文本），前端直接拿
  `sent.content` 换算出偏移即可；多条插入按**从后往前**应用（或累加位移），否则先插的那条会把后面
  的行号顶偏。
- 贴文本这份契约只对**编辑器写路径**（`PUT /api/documents/{id}/content`）成立，因为那条路由逐字写入
  作者发来的正文。`/api/notes` 会先过 `on_note_save` 插件改写，正文可能与客户端发来的不同，那里
  `promotion` 只作为信息（指纹 + 计数）返回，不做缓冲贴入。

### 4.5 前端最小 diff

- `frontend/src/services/documents.ts#saveDocument`：把 `story_sync.promotion` 解析进 `SaveResult`。
  **指纹要取补完 marker 的那一版**：回执顶层的 `content_fingerprint` 是作者那次写入（补 marker
  **之前**）的版本，而文件此刻是补完之后的 —— 下一次保存必须拿补完之后的当基准，否则会撞 409。
  所以 `SaveResult.fingerprint` 在存在 promotion 时取 `promotion.content_fingerprint`，`SaveResult.promotion`
  把它连同插入清单一起带给调用方。
- `frontend/src/state/documents.ts`：新增动作（暂名 `applyServerEdits(documentId, edits)`）。**只有当前
  草稿等于这次发出去的正文时**才把 marker 行贴进去（与 autosave 机器里 `draft.draft === sent.content`
  同源的守卫）；草稿已往前走就只更新基准指纹、不贴文本。
- `frontend/src/components/editor/MarkdownEditor.tsx#MarkdownEditor`：仿现成的 `selectionRequest` 加一个
  `editRequest`，按**最小 `changes`**（`{from: 行首偏移, to: 同行首, insert: marker 行}`）逐条应用，让
  CodeMirror 自己映射光标。**不能整篇替换**（现在的外部写入路径是整篇替换，会把光标映射到文末）。

三个必须处理到位的陷阱：

1. **不能进 undo 历史**（`addToHistory: false`）：否则 Ctrl+Z 抹掉 marker、下次保存又补回来。
2. **不能被当成作者的编辑**：编辑器 update listener 现在是 `if (update.docChanged) sink.onChange(...)`，
   marker 插入会触发它、把刚保存干净的草稿重新标脏、立刻再发一次保存，形成回环。要挂自定义
   annotation，listener 见到它就不上报（文本所有权在 store，store 已在同一动作里更新）。
3. **落盘失败不能连累作者那次保存**：CAS 撞车记 `cas_conflict` 跳过、下一轮再补；promotion 抛异常同样
   在 `story_sync` 里报错、HTTP 仍 200，与现有"同步失败不失败保存"的口径一致。

### 4.6 安全阀（needs_decision）

判据收成可判定的一条，避免每次改名都弹：

- 第 2 趟**只在 1:1 时生效**：该模块内恰好一个未认领条目 + 恰好一个"名字从文档里消失"的未认领记录，
  且位置键对得上 → 判为原地改名。
- 其它形态：只要**同时**出现"有记录的名字从文档里消失"和"有多出来、必须新建的条目"，就**不猜**：
  那对候选不重命名、不删除、不新建，原样留在索引里，连证据一起报出来。

```jsonc
"needs_decision": [{
  "module": "entities",
  "record": { "id": "ent_x", "name": "甲", "summary": "老大",
              "entry_key": "position:entities:<规则文档>:0" },
  "candidates": [{ "line": 5, "name": "戊", "fields": {} },
                 { "line": 9, "name": "丁", "fields": { "简介": "老大" } }],
  "reason": "one record lost its name while an extra entry appeared"
}]
```

**代价**：误报集合是"同一次保存里既改名又增删"。纯追加、纯插入、纯删除、整段搬移、纯改名都不受影响；
marker 补上之后误报集合基本消失。漏报的代价是"立绘静静挂到别人身上"——两边不对称，所以偏向误报。

v1 只**报**（故事资料面显示成一条待处理状态；前端目前一个 `story_sync` 字段都没读，一并接上）。候选的
点选裁决面板不进本轮；作者当下可"分开两次保存"或补一个 marker 绕过。

### 4.7 存量数据

- **报告**：把"位置键已无对应条目"的记录（幽灵/重复）报成 `warnings`，让它们看得见，而不是继续静默。
- **重名**：改为"按位置第 n 个对第 n 个"的确定性配对 + 警告，不再生成第三条记录。
- 关系/事实的重名歧义今天已报在 `errors`（实测 `ambiguous entity reference: 丙`），保持。
- **不做**任何回溯性挂件修复，也不假装能。

## 5. 失败与边界处理矩阵

| 情况 | 行为 |
|---|---|
| promotion 的 CAS 撞车（作者在两次写之间又存了一版） | 跳过该文档，`promotion.skipped[].reason="cas_conflict"`，HTTP 200，下一轮再补 |
| promotion 抛任何异常 | 记入 `story_sync.errors`，HTTP 200，作者那次保存不受影响 |
| 前端收到 promotion 时草稿已往前走了 | 只更新基准指纹，不贴文本；文件里的 marker 等作者停手那一轮被吸收 |
| 文档缺失 / 为空 / 无法解析 | 现状：不做破坏性同步。不变 |
| 安全阀触发 | 该模块的候选不重命名、不删除、不新建；`needs_decision` 列出证据；其余条目照常应用 |
| 作者手删 marker | 身份暂时退回序号（靠第 4.1 节两趟认领兜住），下一轮 promotion 补回 |

## 6. 测试计划

**后端（先写失败测试再实现）**

1. 在最上面插入一条：其余条目的**记录 id 不变**，挂在该记录上的立绘仍在原主身上。
2. 把一段剪到末尾（含"剪下还没粘上"的中间态）：同上。
3. 删掉最前一段：`deleted.entities == 1`，不留同名幽灵。
4. 重名：确定性配对 + 警告，不产生第三条记录。
5. 原地改名：同一条记录改名，不分叉。
6. promotion：计划正确；文件真的多出 marker（位置与 GUI 生成的块逐字一致）；第二次保存计划为空；作者
   手删 marker 后自愈。
7. 安全阀形态（同一次保存改名 + 插入）：索引不被改动，`needs_decision` 给出候选与证据。
8. promotion 的 CAS 撞车与异常：都不失败作者的保存。
9. 四个模块（world / entities / relations / threads，落在世界.md、人物.md、关系.md、故事线.md）各一条
   身份用例。

**前端**

- store 单测：草稿没变才贴文本；基准指纹永远跟回执走。
- 编辑器单测：marker 变更不进 undo、不被上报为作者编辑、不把草稿标脏。
- **浏览器测试**：插入 marker 后光标位置守在原处（jsdom 里 CodeMirror 的 selection 映射不可信）。

**要刻意更新的既有锁**

- `tests/test_story_rule_sync_projection.py#GOLDEN`：用 `SYNC_LOCK_CAPTURE=1` 重新采集并逐行 review。
  若那份"顺序不变"的夹具投影**完全不变**，等于证明拆分重构的行为锁在新算法下依然成立（这是我们希望
  看到的首选结果）。
- `tests/test_story_knowledge_split_contract.py`：新增符号要同步登记。
- `tests/test_project_entry.py` 的两条身份用例（marked 块改名不分叉、复制块拿副本身份）必须继续绿。

## 7. 落地顺序与协调约束

**前置**：`backend/` 的拆分重构（49 个未跟踪模块 + `story_knowledge.py` facade）入库。在它入库前落码会
与另一个会话直接抢同一批文件。

1. 两趟认领 + 按"本轮被认领"清场（§4.1、§4.2）+ 测试；
2. promotion 计划 + 落盘 + 回执（§4.3、§4.4，后端）；
3. 前端最小 diff 贴入（§4.5）；
4. 安全阀（§4.6）；
5. 重新采集 `GOLDEN`，把投影差异留成证据。

## 8. 本轮（未落码）已完成的验证

- 定位与实测：`tests/test_document_workspace.py` 的两条新用例证明写路径同步已接回；§1.1 那张表来自临时
  用例（已删除），覆盖插入/剪贴/删除/重名/老路径对照五组。
- 归因对照：同一套动作在 `/api/notes` 老路径上结果逐项同形 → 错位是同步引擎性质，非写路径引入。
- 反向验证：把已落码的那次修复反向打补丁后，全量套件里 19 条失败**逐条重现**，确认与本设计所涉改动
  无关（Windows symlink 家族 + 在途 WIP）。
