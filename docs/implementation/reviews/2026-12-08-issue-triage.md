# 问题分级清单（2026-12-08）

- 依据：[长篇写作工作流评审](2026-12-08-longform-workflow-review.md)、[项目整体评估](2026-12-04-project-assessment.md)
- 方法：每条都在代码或真实 vault 上核实过；**上一轮说错的一条已更正**（见 §5）
- 分级口径：P0 = 数据会错/功能不可用；P1 = 长篇写到一半会撞墙；P2 = 每天都会碰到但不致命；P3 = 打磨

---

## P0：数据会错，或功能不可用

### P0-1 删除记录不清理正文标记，留下"孤儿正文"

**状态**：读路径已容忍（本轮修），**根因未修**。

**事实**：

- 记录被写进笔记正文时留下 `<!-- storyide:fact:<id> -->` 标记（`story_record_markdown.py:2597` 等）。
- 删除记录时只清库里的行与引用（`delete_fact` / `delete_relationship` / `delete_event` / `delete_thread`），**正文里的标记留着**。
- 真实 vault 实测：`data/关系.md:295` 有一处悬空标记，指向已删除的 `fact_38594f1f…`，后面紧跟「### 顾宁修为境界炼气三层」。
- 这段正文现在**不会进 context**（被裁掉），但作者看不到任何提示。

**为什么是 P0**：作者以为这段设定还在生效，实际已经失效。这是"静默丢数据"的一种——数据还在磁盘上，但不再参与写作。

**修法选项**（需要作者裁定）：

- (a) 删除记录时同步清理正文标记（会改正文，需要授权）；
- (b) 提供 `yanxu-story repair --markers` 命令，列出孤儿标记让作者决定；
- (c) 至少在诊断里报出来（`list_diagnostics` 加一条 `dangling_marker`）。

**建议**：(c) 先做（只读、零风险），(b) 随后。

### P0-2 章节摘要缺失，长篇越写越"失忆"

**状态**：未修。**这是长篇真正的天花板。**

**事实**：

- 代码里位置已经留好：`BUCKET_BY_TYPE` 有 `"chapter_summary": "recent_summary"`，任务预算给这个桶留了 10%（continue）/ 5%（rewrite）/ 10%（check）/ 20%（plan）。
- 但**没有任何生产者**——`chapter_summary` 这个类型名全仓只出现一次，就是那张映射表。
- 真实 vault 实测：写第十章时，9 章前文里**只有 1 章进包**（本轮修的紧邻上一章），**8 章被截**。

**为什么是 P0**：写到 30 万字（约 125 章）时，模型只能看到最近一章 + 当前契约。伏笔、人物状态、已发生的事全靠实体表——而实体表是静态的，不记录"什么时候发生了什么"。

**修法**：章节完成时生成有界摘要（谁做了什么、留下什么、哪些伏笔推进了），存进 `chapter_summary` 类型，让 `recent_summary` 桶真正有东西。

---

## P1：长篇写到一半会撞墙

### P1-1 导出只能整本，不能选卷/选章

**事实**：`create_delivery` 走 `_ordered_delivery_chapters()`，返回全部章节，没有 `chapter_ids` 参数。

**影响**：想先导第一卷给人看、或单独导一章给编辑，做不到。

### P1-2 EPUB 缺 `nav.xhtml`

**事实**：`_render_epub` 只写 `mimetype` / `container.xml` / `content.opf` / `chapter-N.xhtml`，**没有 `nav.xhtml`**（`grep -c "nav.xhtml"` = 0）。

**影响**：EPUB 3 规范要求有导航文档；部分阅读器不给目录，或直接报错。

### P1-3 DOCX 没有分页和标题样式

**事实**：`_render_docx` 只写 `w:p` / `w:r` / `w:t` / `w:b` / `w:sz`，**没有 `pageBreakBefore`**（`grep -c` = 0），没有 `styles.xml`。

**影响**：十章连成一片，打开就是一大段连续文字，不像一本书。

### P1-4 导出没有封面和元数据

**事实**：EPUB 的 `content.opf` 只有 `dc:identifier` / `dc:title` / `dc:language`，没有作者、日期、简介、封面。

**影响**：封面技能能出方案和提示词，但放不进导出的书。

---

## P2：每天都会碰到，但不致命

### P2-1 章节契约不在写作界面

**事实**：契约确实进了模型上下文（`context_builder.py:735`），但只出现在 Agent 面板的章节任务卡（`ChapterTaskPanel.tsx:316`）和蓝图面的"作者备注"里。`DocumentDock.tsx` 里搜不到 `contract`。

**影响**：写到第三章想确认"系统提示能不能加表情"，得切到蓝图面翻。契约是给写作用的，却不在写作界面。

### P2-2 没有上一章/下一章导航

**事实**：全前端搜不到 `上一章` / `下一章` / `prevChapter` / `nextChapter`。

**影响**：写完第三章想接着写第四章，得回文件树点。

### P2-3 写作进度只在空态显示

**事实**：`ChapterActivityHeatmap` 只在 `sessionId === null` 时渲染（`AgentWorkspace.tsx:611`）。

**影响**：真正在写的时候看不到这周写了多少、离目标还差多少。

### P2-4 没有命令面板

**事实**：全前端搜不到 `Cmd+K` / `command palette`（只有 Composer 内部的 slash 菜单）。

**影响**：跳到某章/某资料/某设置只能一层层点。

---

## P3：打磨

### P3-1 章节状态没有顺序约束

**事实**：`CHAPTER_STATUSES = {planned, drafting, review, completed, archived}` 是标签，可以从 `planned` 直接跳 `completed`。只在交付预检那一刻被检查。

**判断**：这可能是**有意为之**（创作流程不该被工具规定）。不建议改，但值得在文档里写明。

### P3-2 没有"必须先采用蓝图才能写正文"

**事实**：`write_chapter` 不检查蓝图是否采用。

**判断**：同上，可能是有意为之。

### P3-3 备份目录里 4 个手工备份占 1.0GB

**事实**：`prune_story_backups` 只碰 `auto-*.zip`，刻意不碰手工备份（`pre-audit-fixes-*.zip` 等）。这是对的，但作者可能不知道它们还在。

**建议**：在设置里显示备份目录占用，让作者自己决定。

---

## 5. 上一轮说错的一条（更正）

**上一轮我说"全文搜索替换：后端有，界面没有"——这是错的。**

实际是：`ReplaceDialog.tsx` 存在，挂在文稿树底部的「替换」按钮上（`DocumentTree.tsx:344-351`），走 `replaceInDocuments`（`documents.ts:452`），支持 `dry_run` 预览。

**这条从清单里撤掉。**

---

## 6. 优先级建议

| 顺序 | 项 | 理由 |
| --- | --- | --- |
| 1 | P0-2 章节摘要 | 长篇能不能写下去的决定性一环，且代码已留好位置 |
| 2 | P0-1(c) 诊断报孤儿标记 | 只读、零风险，先让问题可见 |
| 3 | P2-1 契约进写作界面 | 把已有的东西放到该在的地方，改动最小 |
| 4 | P1-2 / P1-3 导出补规范 | "能不能给人看"的区别 |
| 5 | P1-1 导出选章 | 投稿/给编辑的实际需求 |
| 6 | P2-2 / P2-3 写作连续性 | 每天都会碰到 |

---

## 7. 2026-12-10 已修（清单 1–6 项）

| 项 | 状态 | 判据 |
| --- | --- | --- |
| P0-2 章节摘要 | ✅ 已修 | `test_context_prep_service.py#test_earlier_chapters_reach_the_model_as_summaries` |
| P0-1(c) 诊断报孤儿标记 | ✅ 已修 | `test_story_state.py#test_diagnostics_report_a_marker_whose_record_was_deleted` |
| P2-1 契约进写作界面 | ✅ 已修 | `DocumentDock.test.tsx`「章节契约」2 条 |
| P1-2/P1-3 导出补规范 | ✅ 已修 | `test_delivery_export_formats.py` 3 条（nav / 分页 / styles） |
| P1-1 导出选章 | ✅ 已修 | `test_delivery_export_formats.py` 3 条（选章 / 未知 id / 不传即整本） |
| P2-2/P2-3 写作连续性 | ✅ 已修 | `DocumentDock.test.tsx`「章节导航」2 条 +「写作进度」2 条 |

**仍未修**：P0-1 的根因（删除记录时不清理正文标记）、P3 三项。

## 8. 本轮已修（不算在清单里）

| 项 | 状态 |
| --- | --- |
| 悬空标记让整章写不了 | 已修（读路径容忍，`story_scope_repository.py#filter_records_for_scope`） |
| 写第 11 章看不到第 10 章 | 已修（紧邻上一章标 required，`context_prep.py#_immediate_previous_chapter_id`） |
| 浏览器门继承仓库 identity 配置导致 283 项红 | 已修（4 处显式 `STORYIDE_IDENTITY_URL: ''`） |
| 浏览器门改写已提交证据 | 已修（`evidence.ts#evidenceDir`） |
| 登录页三句"本地优先"承诺 | 已修（换成一句 slogan + 书名页排版） |

验证：Python 全量 **5,723 passed / 0 failed**；文档锚点 exit 0；ruff 通过。
