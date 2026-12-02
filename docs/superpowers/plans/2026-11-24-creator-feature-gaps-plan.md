# 创作者缺失功能实施计划（2026-11-24）

来源：2026-11-24 对「本项目完成度」的评估。工程上 ~90%（TODO-001~016 全部完成、
322 端点、369 Python 测试 + 68 前端测试），但**创作者视角**有五处缺口。

本计划只做**纯增量**功能，不碰已交付的契约。

## 执行口径

- 每项**先写会红的判据**，确认红，再改实现，再跑相关套件。
- 不改既有 API 契约（只加不改）；不碰 `data/.storyide`；不调真实 Provider。
- 每项独立可交付，按顺序做，每完成一项跑一次门禁。
- 不操作 Git index，不提交、不推送。

## 基线（2026-11-24 实测）

| 项 | 现状 |
| --- | --- |
| 交付格式 | `DELIVERY_FORMATS = {"markdown", "html"}`（`story_narrative.py:85`），唯一闸门 |
| 交付渲染 | `_render_delivery`（`story_narrative.py:2607`）是唯一渲染点 |
| 字数 | 前端 `domain/markdown.ts#textStats` 算**单文档**，无全书/目标 |
| 全文替换 | 只有 Agent 工具 `agent_tool_files.py:483` 的 `replace_all`，无作者界面 |
| 时间线 | `story_positions` 8 条（带 `ordinal` + `calendar_label`）、`story_events` 6 条（带 `position_id` + `occurrence`），**无视图** |
| 角色出场 | `entities` 表**无 chapter 列**；只能经 `relationship_episodes`（46 条，带 `start_position_id`）→ `story_positions.chapter_id` 推断 |

---

## 1. 导出 EPUB / DOCX

### 现状与缺口

交付面板 `FORMATS = ['markdown', 'html']`。投稿、给编辑、自己排版都要 EPUB/DOCX。

### 判据（先红）

1. `DELIVERY_FORMATS` 含 `epub` 与 `docx`。
2. `_render_delivery` 对 `epub` 返回 `application/epub+zip` 的**合法 ZIP**（含 `mimetype`、
   `META-INF/container.xml`、`OEBPS/content.opf`、每章一个 XHTML）。
3. 对 `docx` 返回 `application/vnd.openxmlformats-officedocument.wordprocessingml.document`
   的**合法 ZIP**（含 `[Content_Types].xml`、`word/document.xml`）。
4. 两种格式都能被标准库读回（`zipfile` + `xml.etree`），不引入新依赖。
5. 章节标题与正文都在产物里（不丢内容）。

### 实现

- **EPUB 3**：`zipfile` 手写。`mimetype` 必须是**第一个**条目且 `ZIP_STORED`（不压缩），
  否则阅读器拒收。每章一个 `OEBPS/chapter-N.xhtml`，`content.opf` 列 manifest + spine。
- **DOCX**：`zipfile` 手写最小 OOXML。`[Content_Types].xml` + `_rels/.rels` +
  `word/document.xml` + `word/_rels/document.xml.rels`。正文按段落拆 `<w:p>`。
- 两者都复用 `_render_delivery` 的章节循环，只换序列化。
- **不引入 `python-docx` / `ebooklib`**：AGENTS.md 要求「优先标准库」，且这两个库会带
  一串传递依赖。手写最小 OOXML/EPUB 约 120 行，可控。

### 风险

- EPUB 的 `mimetype` 顺序是硬要求，写错则所有阅读器拒收 —— 判据 2 要显式断言它是第一个条目。
- DOCX 的 XML 命名空间写错会让 Word 报「文件损坏」—— 判据 3 要断言能被 `xml.etree` 解析。

---

## 2. 字数统计与目标

### 现状与缺口

`textStats` 只算当前打开的**单篇**文档。长篇作者需要「本章 / 全书 / 今日」三个数，
以及「离目标还差多少」。

### 判据（先红）

1. 后端新增 `GET /api/story/word-count?project_id=`，返回
   `{chapters: [{chapter_id, title, words, characters}], total: {words, characters}, target: {words, characters} | null}`。
2. 字数口径与前端 `textStats` **一致**（同一份 Markdown 在两边算出同一个数）。
3. 目标可写：`PUT /api/story/word-count/target`，存进 `story_model_settings` 同族的设置表。
4. 前端在交付面板或文稿面板显示「全书 X 字 / 目标 Y 字（Z%）」。

### 实现

- 后端遍历 `_ordered_delivery_chapters()`，对每章 `_chapter_content()` 调一个
  **与前端同口径**的字数函数。口径定义：中文字符按字计，英文按词计（与
  `frontend/src/domain/markdown.ts#textStats` 对齐）。
- 目标存 `story_word_count_target`（新表，`project_id` 主键 + `words` + `characters`）。
- 前端加一个只读展示，不新增页面。

### 风险

- **口径不一致是最容易出的错**：前端 `textStats` 与后端实现必须用同一份规则。
  判据 2 要用同一段中英混排文本在两边各算一次并断言相等。

---

## 3. 全文搜索替换

### 现状与缺口

有搜索（`/api/story/search`、`/api/search`），但**没有跨全书替换**。改人名、改设定名是高频操作。

### 判据（先红）

1. 后端新增 `POST /api/documents/replace`，入参 `{find, replace, paths?, dry_run}`。
2. `dry_run=true` 返回**每处命中的上下文**（文件、行号、前后各 40 字），不写盘。
3. `dry_run=false` 走既有写入路径（`document_service`），每篇一个 `operation_id`，
   失败与「未知结果」不得合成为成功。
4. 替换后每篇的 `revision_id` 前进，可经既有回收区撤销。
5. 空 `find` 拒绝；`find` 与 `replace` 相同拒绝。

### 实现

- 复用 `document_service` 的批量写路径（`export_batch` 的同族）。
- `dry_run` 只读：遍历目标文档，用 `str.find` 收集命中位置。
- 真写：逐篇 `write`，每篇独立 `operation_id`，任一篇失败则**停止并报告已写/未写**。
- 前端：搜索面板加「替换」输入与「预览 / 全部替换」两个按钮。

### 风险

- **批量写的中断语义**：写到第 3 篇失败时，前 2 篇已落盘。必须如实报告「已替换 N 篇，
  第 N+1 篇失败」，不能报「全部成功」也不能报「全部失败」。
- 判据 3 要覆盖这个中断场景。

---

## 4. 时间线视图

### 现状与缺口

`story_positions`（8 条，带 `ordinal` + `calendar_label`）与 `story_events`
（6 条，带 `position_id` + `occurrence`）数据齐全，但**没有视图**。多线叙事靠它查矛盾。

### 判据（先红）

1. 后端新增 `GET /api/story/timeline?project_id=`，返回按 `ordinal` 排序的位置列表，
   每个位置带它的事件（按 `occurrence` 分「计划中 / 已发生」）。
2. 前端图谱面加「时间线」读法（与现有「画布 / 清单」并列），横向排列位置，
   事件挂在对应位置下。
3. 空数据给可行动的空态（不是空白）。
4. 点一个事件能跳到它的详情（复用既有事件卡）。

### 实现

- 后端：`story_positions` + `story_events` 一次查（不做 N+1），按 `ordinal` 排序。
- 前端：`StoryGraphWorkspace` 的 `viewMode` 加 `'timeline'`，与 `'canvas'` / `'list'` 并列。
  横向滚动条 + 每个位置一列，事件卡纵向堆叠。
- **不做**拖拽改序（那是写操作，要单独设计 CAS）。

### 风险

- 时间线是**只读视图**，不能顺手做成可编辑 —— 拖拽改 `ordinal` 会与既有 CAS 冲突。

---

## 5. 角色出场统计

### 现状与缺口

`entities` 表**无 chapter 列**。角色出场只能经 `relationship_episodes`
（46 条，带 `start_position_id`）→ `story_positions.chapter_id` 推断。

### 判据（先红）

1. 后端新增 `GET /api/story/entities/{id}/appearances?project_id=`，返回
   `{chapters: [{chapter_id, title, via: 'relationship' | 'cognition' | 'thread'}], total}`。
2. 只统计**有证据**的出场（关系阶段 / 认知行 / 故事线节点），不猜。
3. 无出场时返回空列表 + 一句「还没有登记出场」，不返回错误。
4. 前端资料详情加「出场章节」一节，点章节能打开文稿。

### 实现

- 三条来源各查一次（不做 N+1）：
  - `relationship_episodes` → `story_positions.chapter_id`（该实体参与的关系统）
  - `story_cognitions` → `record_type='chapter'`（该实体知道哪一章）
  - `story_threads.chapter_ids`（该实体所属故事线覆盖的章）
- 合并去重，按章节顺序排。
- **明确标注来源**（`via`），因为「关系推断的出场」与「认知登记的出场」证据强度不同。

### 风险

- **不能把「关系存在」当成「出场」**：一条关系可能只在设定里存在，正文没写。
  所以 `via` 必须如实标注，且界面文案要说「按已登记的关系推断」，不是「确定出场」。

---

## 阶段顺序

1. **导出 EPUB/DOCX**（独立、无前端依赖、可先验证）
2. **字数统计**（后端 + 轻前端）
3. **全文替换**（后端 + 前端，风险最高，放中间）
4. **时间线视图**（纯前端 + 一个只读端点）
5. **角色出场**（后端推断 + 前端展示）

## 验证命令

```bash
.venv/bin/python -m ruff check backend
.venv/bin/python -m pytest -q tests/test_delivery_export_formats.py
.venv/bin/python -m pytest -q tests/test_word_count.py
.venv/bin/python -m pytest -q tests/test_document_replace.py
.venv/bin/python -m pytest -q tests/test_story_timeline.py
.venv/bin/python -m pytest -q tests/test_entity_appearances.py
.venv/bin/python -m pytest -q tests/test_backend_bootstrap.py
npm --prefix frontend run typecheck
npm --prefix frontend run lint
npm --prefix frontend test
npm --prefix frontend run build
```

## 阶段状态

| 项 | 状态 | 读数 |
| --- | --- | --- |
| 1 导出 EPUB/DOCX | **已完成** | `DELIVERY_FORMATS` 加 epub/docx；EPUB 的 `mimetype` 是第一个条目且 `ZIP_STORED`；DOCX 四个部件都能被 `xml.etree` 解析；下载路由按格式给 media_type；9 条新测试全绿 |
| 2 字数统计 | **已完成** | `backend/word_count.py` 手写扫描（不依赖 `regex` 库）；口径与前端 `textStats` 逐字对应；`GET /api/story/word-count` + `PUT .../target`；交付面板显示「全书 X 字 / 目标 Y 字（Z%）」；10 条后端 + 3 条前端测试 |
| 3 全文替换 | **已完成** | `DocumentService.replace_all`（dry_run 报上下文、真写逐篇 CAS、中断报 `status: partial`）；`POST /api/documents/replace`；文稿树工具栏「替换」→ `ReplaceDialog`；8 条后端 + 3 条前端测试 |
| 4 时间线视图 | **已完成** | `backend/story_timeline.py`（按 `ordinal` 排序、计划中/已发生分开、悬空事件单列）；`GET /api/story/timeline`；图谱面加「时间线」读法；7 条后端 + 3 条前端测试 |
| 5 角色出场 | **已完成** | `backend/story_appearances.py` 三条来源推断（关系阶段/认知/故事线），每条带 `via`；`GET /api/story/entities/{id}/appearances`；资料详情加「出场章节」；7 条后端 + 2 条前端测试 |

## 明确不做

- 不做 PDF 导出（要引入渲染引擎，与「优先标准库」冲突）。
- 不做拖拽改时间线顺序（写操作，要单独设计 CAS）。
- 不把「关系存在」当成「确定出场」（见第 5 项风险）。
- 不改既有 API 契约（只加不改）。
