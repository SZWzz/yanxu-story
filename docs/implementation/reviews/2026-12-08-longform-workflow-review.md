# 长篇写作工作流评审（2026-12-08）

- 评估对象：`main` @ `03062373` + 本轮改动
- 方法：读代码 + **在真实 vault 上实跑** `build_context` / `prepare_task_context`；未改真实 vault 内容、未调用真实 Provider
- 一句话：**约束是有的，而且分得清"会拦住你"和"只是标签"；但长篇真正的天花板不在约束，在上下文——写到第 11 章时模型看不到第 10 章。**

## 1. 约束清单（实测）

### 1.1 真正会拦住的

| 约束 | 位置 | 行为 |
| --- | --- | --- |
| 交付预检 | `story_narrative.py#create_delivery` | 章节未 `completed` / 正文缺失 / 候选过期 → 直接抛错，导不出去 |
| 审稿目标覆盖 | `story_review.py:393` | 漏掉任何一条目标 → `goal report is missing targets` |
| 审稿证据定位 | `story_review.py:376` | `completed`/`unmet` 必须给原文证据，且 `body[start:end] == quote` |
| 不许编目标 | `story_review.py:302` | 章节没定目标时，模型返回目标 → 拒收 |
| 章节版本锁 | `agent_tool_schemas.py#StageChapterChangeArgs` | `expected_revision_id` 不匹配 → 冲突，不覆盖 |
| 草稿过期 | `agent_tools.py:2131` | 正文变了，草稿标 stale，不能提交 |
| 蓝图提案 | `agent_tool_registry.py:1767` | 指纹变了 → 提案被拒，必须重读 |
| 审批失效 | `agent_service.py:9145` | 批准后目标变了 → `approval_stale`，重新批 |
| 蓝图预算 | `story_blueprint_rules.py:42` | 内容 256KB / 提案 30KB，超了拒绝不截断 |

### 1.2 只是标签、不拦人的

- **章节状态没有顺序约束**：`planned / drafting / review / completed / archived` 是标签，可以从 `planned` 直接跳 `completed`，只在交付预检那一刻被检查。
- **没有"必须先采用蓝图才能写正文"**：蓝图是可选前置。
- **章节长度无约束**。
- **目标数量上限 32 条**（防滥用预算，不是创作约束）。

## 2. 本轮修掉的两个真问题

### 2.1 悬空标记让整章写不了（已修）

**症状**：真实 vault 上 `build_context(scope="author")` 直接抛
`scope reference points at a missing record: fact:fact_3859…`。

**为什么严重**：agent 的默认 scope 就是 `author`（`agent_service.py:1753`），所以这个 vault 的写作路径是断的。

**成因链**：

1. 记录被写进笔记正文时留下 `<!-- storyide:fact:<id> -->` 标记；
2. 记录被删除时只清了库里的行与引用（`delete_fact` 等），正文里的标记留着；
3. 打包层把标记当"嵌着的记录"送去统一范围判定（`context_prep.py#_clip_embedded_records`）；
4. 判定对不存在的记录抛错，整个 context 构建失败。

**修法**：`story_scope_repository.py#filter_records_for_scope` 把"所指不存在"按**判不动**处理——排除、记 `coverage_gap`，不让整趟失败。写入时拒绝悬空引用（`record_cognition` / `record_disclosure`）不变；这里管的是**读路径遇到历史数据**。

**判据**：`tests/test_story_cognition_scope.py#test_a_dangling_embedded_marker_does_not_block_the_whole_context`。

### 2.2 写第 11 章时看不到第 10 章（已修）

**症状**：真实 vault 上 `build_context(scope="author", max_chars=50000)` 里，9 章前文**全部 `omitted: budget`**，模型只看到当前章契约与 47 个实体。

**成因**：

- `chapter_text` 进 `evidence` 桶（`BUCKET_BY_TYPE`），而 `required` 只发给 `constraints` 桶与 `priority < 0` 的来源；
- 47 实体 + 46 关系 + 12 事实 + 7 故事线 + 6 事件把预算吃光；
- 前章正文排在最后，预算一紧就先被截。

**修法**：`context_prep.py#_immediate_previous_chapter_id` 找出稿件顺序里紧邻的上一章，把它标 `required=True`（**保留 evidence 桶**，不改桶额度）。`required` 的语义是"放不下时先报缺口、再借全局空位"，正是这里需要的。

**实测效果**：真实 vault 写第十章时，第九章正文现在进包且标 required。

**判据**：`tests/test_context_prep_service.py#test_the_previous_chapter_reaches_the_model_even_when_the_budget_is_tight`。

**语义变更记录**：`tests/test_chapter_sequence.py:85` 原断言 `required is False`（标题"prior chapter body is optional evidence"）。"optional"的原意是"不是作者点名的必需项"，那仍然成立；但它同时意味着"预算一紧就先被截"。已改为 `required is True` 并写明理由。

## 3. 还没修的长篇天花板

### 3.1 更早的章节没有摘要（最该做）

修完 2.2 之后，真实 vault 的 9 章里**只有 1 章进包，8 章仍被截**。这是长篇的真实形状：越写越多，前文越丢。

代码里其实**已经留好了位置**：

- `BUCKET_BY_TYPE` 有 `"chapter_summary": "recent_summary"`；
- `TASK_BUDGETS` 给 `recent_summary` 留了 10%（continue）/ 5%（rewrite）/ 10%（check）/ 20%（plan）；
- 但**没有任何生产者**——`chapter_summary` 这个类型在全仓只出现一次，就是那张映射表。

也就是说：桶建好了、额度留好了、类型名起好了，摘要没做。

**建议**：章节完成时生成一份有界摘要（谁做了什么、留下什么、哪些伏笔推进了），存进 `chapter_summary` 类型，让 `recent_summary` 桶真正有东西。这是长篇能不能写到 30 万字的决定性一环。

### 3.2 导出只能整本

`create_delivery` 走 `_ordered_delivery_chapters()`，返回**全部章节**，没有 `chapter_ids` 参数。想先导第一卷给人看、或单独导一章给编辑，做不到。

### 3.3 EPUB / DOCX 不像成品

| 缺什么 | 后果 |
| --- | --- |
| EPUB 无 `nav.xhtml` | EPUB 3 规范要求有导航文档；部分阅读器不给目录或直接报错 |
| 无封面 | 封面技能能出方案，但放不进导出的书 |
| 无元数据 | 作者名、日期、简介都是空的 |
| DOCX 无分页 | 十章连在一起，中间不断页 |
| DOCX 无标题样式 | 打开就是一大片连续文字 |

### 3.4 全文搜索替换：后端有，界面没有

`documents.py:504` 有完整实现（`dry_run` 先报命中位置与上下文，确认后逐篇走 CAS 保存，中断如实报告）。**前端一个入口都没有。**

对长篇是刚需：写到第八章想把某个称呼统一，现在只能一章一章手动找。

### 3.5 章节契约不在写作界面

契约确实进了模型上下文（`context_builder.py:735`），但**只出现在 Agent 面板的章节任务卡和蓝图面的"作者备注"里**。

可你真正需要它的时刻是**正在写这一章的时候**。写到第三章想确认"系统提示能不能加表情"，得切到蓝图面去翻。

### 3.6 写作时的连续性

- **没有上一章/下一章导航**：写完第三章想接着写第四章，得回文件树点。
- **进度只在空态显示**：写作热力图（`ChapterActivityHeatmap`）只在"还没开始对话"时出现（`AgentWorkspace.tsx:611`）。真正在写的时候看不到这周写了多少。
- **没有命令面板**：跳到某章/某资料/某设置只能一层层点。

## 4. 建议的优先级

按"每天都会碰到"排序：

1. **章节摘要**（3.1）——长篇能不能写下去的决定性一环，且代码已经留好位置。
2. **章节契约进写作界面**（3.5）——把已有的东西放到该在的地方，改动最小。
3. **全文搜索替换的界面**（3.4）——后端已完整，只差入口。
4. **导出加目录和分页**（3.3）——"能不能给人看"的区别。
5. **导出支持选章**（3.2）。
6. **上一章/下一章导航 + 写作进度**（3.6）。

## 5. 本轮验证

| 门 | 结果 |
| --- | --- |
| Python 全量 | **5,723 passed / 0 failed** / 20 skipped / 1 xfailed，657.44s |
| 相关聚焦 | `test_chapter_sequence` + `test_context_prep_service` **29 passed**；scope 族 **168 passed** |
| 真实 vault 实测 | `build_context(scope="author")` 从抛错变为成功；第九章正文进包且标 required |

## 6. 边界

- 没有改真实 vault 的正文、正典或配置。
- 没有调用真实 Provider。
- 没有重打安装包。
- 悬空标记的**根因**（删除记录时不清理正文标记）没有修——本轮只让读路径容忍。清理工具是另一件事，需要作者决定"删记录时要不要动正文"。
