# StoryIDE 行为契约（人工维护）

> 本文件由人工维护，**只增不减**：新增条目追加在末尾，直到对应行为被新实现覆盖并验收为止。
> 机械提取的指令清单在 `docs/implementation/behavior-inventory.md`——那份由
> `frontend/scripts/extract-alpine-inventory.mjs` **整份覆盖生成**，不要手工编辑。
>
> 两份文件共同构成「严格对齐」的验收定义，分工如下：

| 文件 | 归属 | 生命周期 | 内容 |
| --- | --- | --- | --- |
| `behavior-inventory.md` | 提取脚本 | 每次重跑整份覆盖 | 机械可再生的 HTML 指令清单（当前 `BI-0001`–`BI-2187`，随生成物扩展而增长） |
| 本文件 | 人 | 只增不减 | 从断言与实现里翻译出的语义契约，按 `BI-` ID 引用生成物 |

---

## 一、来源与提取方式

### 来源 A：`tests/test_story_ui.py` 的 301 条断言

该文件在重写后测试价值归零（它断言的是 `index.html` 里存在 `@click=` / `x-model=` 之类的字面量），
但断言本身是一份**人工写下的行为清单**。本文件先把这份清单翻译成行为条目，该文件才可删除。

提取脚本：`frontend/scripts/extract-ui-test-inventory.mjs`

```bash
node frontend/scripts/extract-ui-test-inventory.mjs > /tmp/ui-test-inventory.txt
```

提取到 **99 条行为线索**，按信号类型分布：

| 类别 | 条数 | 明细 |
| --- | --- | --- |
| Alpine 事件 | 18 | `@click` 11、`@change` 3、`@submit.prevent` 4 |
| Alpine 指令 | 17 | `x-model` 11、`x-show` 3、`x-for` 2、`x-text` 1 |
| Alpine 属性绑定 | 6 | `:aria-label` 5、`:aria-expanded` 1 |
| DOM id 契约 | 57 | — |
| 查询选择器 | 1 | — |
| **合计** | **99** | — |

> **2026-09-19 补注（Fix pass 4）**：旧版提取器用五个手挑的正则，只认 `@[a-z]+="`、
> `x-model="`、`x-for="`，产出 85 条。手挑清单的失效方式与 `extract-alpine-inventory.mjs`
> 在 Task 6 修复前完全相同——`@submit.prevent="..."`（修饰符链）匹配不到，
> `x-show=` / `x-text=` / `x-if=` / `:prop=` 没有任何信号。现改为「发现」：扫描断言里
> 出现的**全部** `@事件`、`x-*` 指令与 `:prop` 属性绑定（冒号参数链、点修饰符链、前缀锚定
> 与生成物同一套规则），线索取属性值，与旧口径一致。99 条是 85 条的**严格超集**
> （旧 85 条一条不少，新增 14 条：4 条 `@submit.prevent`、`x-show` 3、`:aria-*` 6、
> `x-text` 1，其中 `storyRagDraft.max_results` 同时来自 `x-model` 与 `x-model.number`
> 两处断言，故逐类相加为 100、按值去重为 99）。

### 来源 B：`frontend/index.html` 引用的 `app.js` 视图层方法

```bash
grep -oE '"[a-zA-Z][a-zA-Z0-9]*\(' frontend/index.html | tr -d '("' | sort -u
```

共 **306** 个唯一方法名。逐条核对后，**276 个**能对应到生成物的 `BI-` 行（方法名出现在被收录指令的值里），
**30 个**落在生成物覆盖范围之外，已在 §6 补成契约条目。

> **2026-09-19 补注**：276/30 的划分按**当时**只收录 11 类指令的生成物统计，作为历史口径保留不动。
> `3bf9691`（`docs: 从 Alpine 指令机械提取行为清单骨架`）起，生成物已覆盖 `index.html` 里全部
> `@` 事件与 `x-*` 指令，这 30 个方法所在的 `@input` / `@drop` / `@scroll` / `@paste` /
> `@compositionstart` / `@compositionend` / `@pointer*` / `@dblclick` / `@blur` / `@mousedown` /
> `@dragover` / `@dragenter` / `@dragleave` / `x-html` 等指令现在都有 `BI-` 行。
> §6 的 BC-0086–BC-0115 仍是有效契约，但已不再是「生成物查不到」的例证。
>
> **2026-09-19 复测（Fix pass 4）**：生成物的「片段」列改为围绕命中指令开窗后（此前是 160 字前缀，
> 会把长行上的方法名截掉），按同一判据（方法名能否在 `behavior-inventory.md` 里检索到）实测：
> **287 个可检索到、19 个查不到**（改动前为 249/57）。这 19 个分两类：**7 个只出现在 `:prop`
> 属性绑定里**，而绑定按设计只做汇总、不逐条成行，属**范围**而非漏提取；**另 12 个落在已逐条
> 收录的 `@click` / `@scroll` / `x-text` 值里**，只是名字落在该行「片段」列的窗口之外——按同行的
> 「行号」列即可定位到对应 `BI-` 行，**没有行为丢失**。276/30 作为历史口径保留不动；
> 见 §7 的同名复测条目。

---

## 二、交叉引用规则

本文件不是 `behavior-inventory.md` 的副本，判断「引用既有 `BI-` 行」还是「新增条目」按以下规则：

1. **线索字面量本身就是生成物收录的 Alpine 指令值**（写作本文件时生成物只收录十类：
   `@click` / `@keydown` / `@submit` / `@change` / `x-model` / `x-if` / `x-for` / `x-show` /
   `x-text` / `:class`；`3bf9691` 起已扩展到 `index.html` 的全部 `@` 事件与 `x-*` 指令，
   §2 末尾有更新说明）→ 记为**引用**，在「对应 BI」列写出全部命中的 `BI-` ID。
2. **线索字面量不是生成物收录的指令值**（DOM id、`querySelector` 选择器，以及提取器只做汇总、
   不逐条成行的 `:prop` 属性绑定）→ 一律**新增条目**，「对应 BI」列记 `—`。生成物的提取范围
   仅限 `index.html` 的 Alpine 指令，它从不提取 `id=` 属性，因此「生成物里找不到」是**范围问题**，
   不是「行为不存在」。
3. **同一元素上的关联**：若某条线索所在的 `index.html` 行上另有 `BI-` 行（即同一元素被生成物收录过
   别的指令），在「关联 BI」列注明。这仍然是新增条目，不是引用——两者记录的是同一元素的两个不同事实。
4. **否定型断言也是契约**：`assert ... not in ...` 是「新实现中不得存在该结构」的硬要求，
   记为**否定契约**，与正向条目同等强度。

按此规则，99 条线索的归属：

| 归属 | 条数 | 说明 |
| --- | --- | --- |
| 引用既有 `BI-` 行 | 35 | Alpine 事件与指令类线索：`@click` 11、`x-model` 11、`@submit.prevent` 4、`x-show` 3、`@change` 3、`x-for` 2、`x-text` 1 |
| 新增契约条目 | 64 | 57 条 DOM id + 1 条查询选择器 + 6 条 `:prop` 属性绑定（提取器只做汇总，不逐条成行） |

其中 2 条 Alpine 线索出自否定断言（`@click="openStoryTools('review')"`、`x-show="false"`，两者都写作
`assert ... not in index`）：它们的值在 `index.html` 里**不存在**，因此没有对应的 `BI-` 行，
按规则 4 记为否定契约（BC-0014、BC-0084）。

> 85 → 99 是 Fix pass 4 扩了提取器口径的结果，`BC-` 编号不受影响：既有 115 条一条未改，
> 新增条目从 `BC-0116` 起续编号。

### 生成物未收录的指令类型（缺口）

> **2026-09-19 更新：本节所列缺口已关闭。** 本节原先记录的是「手挑的 11 类指令之外，
> 生成物一概不收录」这一覆盖面缺口。生成脚本在 `3bf9691`（`docs: 从 Alpine 指令机械提取
> 行为清单骨架`）中改为提取「`index.html` 中出现的**全部** `@` 事件与 `x-*` 指令」，
> `db9cafd`（`fix(docs): 提取器补上冒号参数链，x-transition 的 69 处不再丢失`）
> 又补上了**冒号参数**形态（`x-transition:enter` 等 6 种、共 69 处，
> 此前被静默丢弃，统计表误报为 `x-transition | 1 | 1`）。生成物现为
> `BI-0001`–`BI-2187`（2187 条 / 2255 次出现）。
>
> 因此下表第 1、3 行「事件指令」「运行时渲染」的指令**现在都有 `BI-` 行**，
> 不再需要用本文件补记；第 2 行「属性绑定」是提取器**有意**只做汇总的类别（不是漏项）——
> 汇总见生成物的「`: 属性绑定汇总`」一节（45 种 / 691 处），源头状态已在事件与 `x-*` 指令里逐条记录。

`behavior-inventory.md` 的统计表显示 `x-bind` 为 0 条：这是**真实值**而非漏提取——
`index.html` 未使用 `x-bind` 长写法，属性绑定一律写成 `:prop` 简写（见上表第 2 行）。
命名空间的 `x-bind:*` / `x-on:*` / `@custom:event` 已在提取范围内，当前计数为 0 同样是真实值。

原先的缺口清单保留如下，供追溯「哪些指令曾经不能靠生成物查到」：

| 类别 | 曾经的未收录指令 | 现状 |
| --- | --- | --- |
| 事件指令 | `@input`、`@drop`、`@dragover`、`@dragenter`、`@dragleave`、`@paste`、`@scroll`、`@scroll.passive`、`@blur`、`@mousedown`、`@pointerdown`、`@pointermove`、`@pointerup`、`@pointercancel`、`@dblclick`、`@compositionstart`、`@compositionend` | **已收录**（`3bf9691`）；提取范围还覆盖 `@mouseenter`、`@mouseleave`、`@mouseout`、`@mouseover`、`@story-entity-picker-change`、`@toggle` 等其余事件 |
| 属性绑定 | `:aria-label`、`:aria-busy`、`:aria-expanded`、`:aria-controls`、`:disabled`、`:style`、`:kind`、`:data-*`、`:src` | **有意只汇总、不逐条展开**（生成物「`: 属性绑定汇总`」：45 种 / 691 处） |
| 运行时渲染 | `x-html` | **已收录**（`3bf9691`）；同批纳入的还有 `x-cloak`、`x-data`、`x-effect`、`x-init`、`x-ref` |

---

## 三、Alpine 事件绑定类契约（引用既有 `BI-` 行）

| 契约 ID | 来源线索 | 对应 BI | 语义契约与验收要点 |
| --- | --- | --- | --- |
| BC-0001 | ``changeAgentAuthorizationMode($event.target.value)`` | BI-0353 | Agent 面板的授权模式选择器（`#agent-authorization-mode`）在 `change` 时把选中值写回当前 agent 会话的 `authorization_mode`（实现读 `this.agentSession?.authorization_mode` 做回显）。这是「授权模式」取代第二审核队列的落点。验收：切换任一项后重新打开面板，选择器回显该值；页面不存在 `data-agent-review-queue`，也不出现 `agent_review_title`。 |
| BC-0002 | ``createChapterNote()`` | BI-0253 | `#story-new-story-actions` 中的「新建章节笔记」按钮：调用 `openStoryChapterCreator` 走章节创建流程（`storyRequest('chapters')`），成功后刷新 `storyChapters` 并同步当前章节（`syncCurrentStoryChapter`）。 |
| BC-0003 | ``createNewDrawing()`` | BI-0255 | `#story-new-story-actions` 中的「新建画布」按钮：创建绘图类媒体并进入编辑器。验收：点击后产出 `currentMediaType === 'drawing'` 的文档，而不是普通笔记。 |
| BC-0004 | ``deleteStoryEntity(entity)`` | BI-0026、BI-0088、BI-0125、BI-0129 | 删除故事实体。删除进行中该行按钮由 `storyDeleteBusyId === entity.id` 禁用，请求用 `method: 'DELETE'`，完成后刷新实体列表、关系列表与图谱。验收：删除期间按钮禁用、删除后该实体不再出现在 `filteredStoryEntities()` 的结果与关系图中。 |
| BC-0005 | ``deleteStoryRelationship(relationship)`` | BI-0028、BI-0091、BI-0133 | 删除故事关系。语义与 BC-0004 同构：`storyDeleteBusyId` 期间禁用、`method: 'DELETE'`、完成后刷新关系列表。 |
| BC-0006 | ``diffStoryCommit(commit)`` | BI-0032 | 查看某次 Story Commit 的差异，按钮文案取自 `t('story.compare_checkpoint')`，实现为 `diffStoryCommit`。验收：任务面板的提交历史每行可展开差异视图，无需跳转到已废弃的审查页。 |
| BC-0007 | ``handleStoryModelProviderChange()`` | BI-0356 | 全局模型设置里切换 provider 后的副效应链：重新拉取该 provider 的模型列表（用 `storyModelModelsRequestSeq` 防竞态）、`draft.model = defaults.model`、`draft.api_key = ''`、凭据状态由 `storyModelProviderCredentialState` 计算、占位符由 `storyModelApiKeyPlaceholder()` 给出。验收：切换 provider 后模型下拉立即刷新为该 provider 的模型，API key 输入框清空并显示占位提示。 |
| BC-0008 | ``handleStoryModelSelectionChange()`` | BI-0357、BI-0358 | 选中模型后的副效应：自动带出该模型的 `storyModelSettings?.context_window` 并展示生效上下文预算（`storyModelEffectiveContextBudget`、`storyModelContextSourceLabel`、`context_window_override`、`models_registry_loaded`）。验收：选择模型后上下文窗口字段不再为空，且用户手动覆盖时标签区分「来自注册表」与「手动覆盖」两种来源。 |
| BC-0009 | ``openAgentPanel()`` | BI-0013、BI-0029、BI-0054 | 打开 Agent 会话抽屉（`#agent-panel`）。实现内先 `await this.loadStoryModelSettings()` 再展示，保证会话里的模型标签（`agentModelLabel`）不为空。验收：冷启动直接点 Agent 入口，面板打开时模型信息已就绪；`agentOpen`、`agentTimeline`、`agentStreamAbort` 三个状态都要存在。 |
| BC-0010 | ``openStoryEntity(entity)`` | BI-0025、BI-0078、BI-0087、BI-0225 | 打开实体详情：从任何实体引用处（任务面板实体卡片、图谱节点、编辑器内联引用）进入同一个实体编辑器。验收：三个入口打开的是同一份实体状态；每个入口的无障碍名由 `storyLabel('open_setting_for', { name: entity.name })` 生成，而不是硬编码「打开」。 |
| BC-0011 | ``openStoryProjectCreator()`` | BI-0076、BI-0114、BI-0123、BI-0126、BI-0130、BI-0134、BI-0137、BI-0139、BI-0161、BI-0189、BI-0254 | 打开故事项目创建器。作为「无项目」时的唯一出路，工作区闸门（`#story-project-gate`）、空状态、设置页、任务面板都必须能到达同一入口。验收：未选择项目时点击该入口出现创建表单，提交后 `storyProjectId` 与项目根标签同步更新。 |
| BC-0012 | ``openStoryWorkspace()`` | BI-0074、BI-0104、BI-0159、BI-0178、BI-0180、BI-0222、BI-0228、BI-0242 | 打开故事工作区。受 `storyProjectReady()` 门控：模板里以 `x-show="storyProjectReady()" @click="openStoryWorkspace()"` 成对出现，项目未就绪时入口不显示。验收：未就绪时入口不可见，就绪后点击进入工作区且 `storyWorkspaceView` 不为 `project-setup`。 |
| BC-0013 | ``toggleStoryEditorContext()`` | BI-0057、BI-0071、BI-0220 | 切换编辑器的**内联**故事上下文抽屉（`#editor-story-context-drawer`）。三层语义：有章节时内联展示（`storyEditorHasChapter()`）；无章节时回退为全局上下文（`storyContextOpen && !storyEditorHasChapter()`）；触发器 `aria-expanded` 绑定 `storyEditorContextOpen.toString()`，`aria-controls` 指向抽屉 id。验收：见 BC-0038、BC-0039。 |
| BC-0014 | ``openStoryTools('review')``（否定契约） | — | 旧审查页已移除，`@click="openStoryTools('review')"`、`t('story.tool_review')`、`id="story-tool-review"` 都**不得**出现在 `index.html`。但旧深链与持久化调用要安全降级：`normalizeStoryToolView` 里 `if (legacyView === 'review') return 'jobs';`，且 `storyToolView === 'review'` 不得作为状态值出现；`loadStoryAudits` 仅作为 API 兼容保留，不得挂到活动 UI 上。验收：以 `review` 打开工具区时落到 jobs 视图而非空白或报错。 |

---

## 四、Alpine 双向绑定与循环类契约（引用既有 `BI-` 行）

| 契约 ID | 来源线索 | 对应 BI | 语义契约与验收要点 |
| --- | --- | --- | --- |
| BC-0015 | ``chapter in storyChapters`` | BI-0596、BI-0610 | `#story-chapters` 按 `storyChapters` 数组渲染章节卡片。数据源是 `storyRequest('chapters')`，卡片点击走 `openStoryChapter`，当前章节由 `syncCurrentStoryChapter` 保持同步。验收：章节数、顺序与后端一致；打开某章后该卡片处于选中态且编辑器加载同一章。 |
| BC-0016 | ``entity in filteredStoryEntities()`` | BI-0602 | 实体列表按 `filteredStoryEntities()` 的结果渲染，过滤输入是 `x-model="storyEntityQuery"`（BC-0030）。验收：输入查询串后列表项数收敛且不残留上一轮的 DOM 节点；清空查询恢复全量。 |
| BC-0017 | ``storyEntityQuery`` | BI-0383 | 实体搜索框的双向绑定，驱动 BC-0016 的过滤。验收：输入即过滤，无需回车；与实体面板的「显示隐藏实体」（`storyShowHiddenEntities`）开关叠加生效。 |
| BC-0018 | ``graphView`` | BI-0468 | 知识图谱视图切换的双向绑定，与 `openStoryGraph(`、`loadStoryKnowledgeGraph` 配套：切换视图后图谱数据不重新全量拉取。验收：视图切换后节点布局变化但选中节点/过滤条件保留。 |
| BC-0019 | ``storyContextDraft.scene`` | BI-0388 | 上下文构建器的场景字段，驱动 `previewStoryContext`（后端 `storyRequest('context/preview'`）。验收：填写场景后预览结果随之变化，且预览不会写入任何笔记。 |
| BC-0020 | ``noteTagDraft`` | BI-0476 | 笔记标签草稿输入框，提交走 `updateCurrentNoteTags`（`/api/notes/${encodedPath}/tags`）。验收：输入标签回车后标签写入当前笔记，输入框清空，切换笔记时草稿不串到另一篇（`noteMetadata?.modified`）。 |
| BC-0021 | ``storyModelDraft.provider`` | BI-0428 | 全局模型设置的 provider 选择，`change` 时触发 BC-0007。验收：该控件只在全局设置页出现（见 BC-0060、BC-0061）。 |
| BC-0022 | ``storyModelDraft.reasoning_effort`` | BI-0433 | 全局模型设置的推理强度选择，选项由 `storyModelReasoningOptions()` 生成，缺失时回退文案由 `storyModelReasoningFallbackLabel` 给出。验收：切换后保存的 `reasoning_effort` 与选中项一致；无选项的模型不显示空下拉。 |
| BC-0023 | ``storyRagDraft.max_results`` | BI-0448 | RAG 检索条数，允许 `x-model.number` 形式。验收：保存值为数字而非字符串；范围校验失败时不提交（见 `@submit.prevent="saveStoryRagSettings()"`）。 |
| BC-0024 | ``storyRagDraft.retrieval_mode`` | BI-0450 | RAG 检索模式选择。验收：模式切换影响 `searchStoryRag` 的请求参数。 |
| BC-0025 | ``storyRelationshipDraft.evidence_source`` | BI-0422 | 关系证据三元组之一：证据来源。提交前用 `evidence_source.trim()` 判空，空值不得提交。 |
| BC-0026 | ``storyRelationshipDraft.evidence_locator`` | BI-0423 | 关系证据三元组之二：定位符（页码/行号/时间码）。展示文案由 `storyEvidenceLabel` 生成。 |
| BC-0027 | ``storyRelationshipDraft.evidence_revision_id`` | BI-0424 | 关系证据三元组之三：证据所锚定的修订 id，保证关系可回溯到具体版本。验收：三字段中任意一个为空时该关系的「已取证」状态不成立。 |

---

## 五、DOM id 契约类（生成物不覆盖 `id=`，全部为新增条目）

生成物只提取 Alpine 指令，从不提取 `id=` 属性，因此这 57 条全部是新增条目。
「关联 BI」列列出同一 `index.html` 行上已存在的 `BI-` 行（同一元素被收录过的其他指令），
仅作交叉参考，不改变「本条目为新增」的性质。

### 5.1 Agent 表面

| 契约 ID | 来源线索 | 关联 BI | 语义契约与验收要点 |
| --- | --- | --- | --- |
| BC-0028 | `id="agent-toggle"` | — | Agent 抽屉的唯一入口锚点。验收：全站只有一个 `#agent-toggle`，点击调用 `openAgentPanel()`（BC-0009）；不得再出现第二个 Agent 入口（见 BC-0082）。 |
| BC-0029 | `id="agent-panel"` | — | Agent 会话抽屉根容器，开闭由 `agentOpen` 驱动，入口语义标记 `data-agent-entry="conversation"`。验收：关闭后焦点回到 `#agent-toggle`；抽屉内角色容器以 `data-agent-role` 标注（`assistant`、`activity` 存在，`approval` **不得**作为静态值出现，角色在获知 pending 类型后才绑定）。 |
| BC-0030 | `id="agent-messages"` | — | Agent 消息流滚动容器。验收：`@scroll.passive` 记录用户是否贴底（`agentUpdateMessageScrollPosition`）；贴底时新消息自动跟随，用户上翻后不再强制滚动，直到点 `agentJumpToLatest`。 |
| BC-0031 | `id="agent-input"` | — | Agent 输入框。验收：Enter 发送、Shift+Enter 换行由 `agentSendOnKeydown` 决定；`agentBusy` 或待回答交互未解决时发送被拒绝。 |
| BC-0032 | `id="agent-authorization-mode"` | — | 授权模式选择器，`change` 绑 BC-0001。验收：该控件是 Agent 面板里唯一的授权/审批入口。 |

### 5.2 编辑器表面

| 契约 ID | 来源线索 | 关联 BI | 语义契约与验收要点 |
| --- | --- | --- | --- |
| BC-0033 | `id="editor-story-actions"` | — | 编辑器上的故事操作条。第 37 项契约把它定为「章节卡片与 Agent 入口的锚点」：`#editor-story-context` 必须出现在它之后。验收：操作条内可直达故事上下文与 Agent，且不复制章节卡片列表。 |
| BC-0034 | `id="editor-story-context"` | — | 内联故事上下文触发器 id，`@click` 绑 BC-0013。验收：存在且与 BC-0035 成对。 |
| BC-0035 | `id="editor-story-context-drawer"` | — | 内联故事上下文抽屉容器，被 `aria-controls="editor-story-context-drawer"` 引用。验收：`storyEditorHasChapter()` 为真时抽屉内联展开在编辑器内；为假时改由全局上下文承担（`storyContextOpen && !storyEditorHasChapter()`），不允许两处同时展开。 |
| BC-0036 | `id="editor-draft-actions"` | — | 草稿操作区容器（草稿 → 章节提升）。验收：仅在存在可提升草稿时可见。 |
| BC-0037 | `id="editor-promote-draft"` | — | 「提升为章节」按钮，调用 `promoteCurrentDraftToChapter()`，后端 `storyRequest('drafts/promote'`。验收：提升成功后草稿清空、新章节出现在 `#story-chapters` 且成为当前章节；失败时不丢草稿正文。 |
| BC-0038 | `id="editor-view-switcher"` | — | 编辑/分屏/预览三态切换容器，`role="group"`，无障碍名 `t('editor.view_modes')`。验收：三个选项的选中态由 `editor-view-option-active` 类标注，且 `viewMode` 与 `#note-editor`、预览区一致。 |
| BC-0039 | `id="note-editor"` | — | 笔记正文编辑器（textarea）。验收：它是 `#syntax-overlay` 的滚动同步基准；`readable-width`、`pt-2` 等类由 `getHasMetadata() && currentNote` 与 `readableLineLength` 决定。 |
| BC-0040 | `id="syntax-overlay"` | — | 语法高亮覆盖层，必须 `aria-hidden="true"`（在 `#syntax-overlay` 到 `#note-editor` 之间的片段内断言），并与 `#note-editor` 滚动同步（`syncOverlayScroll`，见 BC-0107）。验收：覆盖层不进入无障碍树，滚动时与正文不脱字。 |
| BC-0041 | `id="main-content-area"` | — | 主内容区容器。验收：设置页在其上使用 `settings-focus-layout` 布局，切页时不重复渲染两份主内容区。 |

### 5.3 设置页

以下 id 必须全部位于 `<!-- ==================== SETTINGS PANEL ==================== -->` 与
`<!-- END SETTINGS PANEL -->` 之间；断言是在该切片内做的，位置错了等于不存在。

| 契约 ID | 来源线索 | 关联 BI | 语义契约与验收要点 |
| --- | --- | --- | --- |
| BC-0042 | `id="settings-page-header"` | — | 设置页页头（标题、保存状态）。验收：位于设置面板切片内。 |
| BC-0043 | `id="settings-section-nav"` | — | 设置分区导航。验收：滚动设置内容区时当前分区高亮（`updateSettingsActiveSection`，见 BC-0091）；点击导航项滚动到对应分区。 |
| BC-0044 | `id="settings-global-notice"` | — | 全局设置说明/提示条。验收：全局配置与项目配置的适用范围必须在此说清（`global_config_scope`），不得出现 `project_config_requires_project` 这类「项目配置需要项目」的旧提示。 |
| BC-0045 | `id="settings-unsaved-indicator"` | — | 未保存指示器，`x-text` 由 BI-1925 驱动。验收：任意设置项变更后指示器出现，保存成功后消失。 |
| BC-0046 | `id="settings-workspace-card"` | — | 工作区卡片（当前项目、项目入口）。验收：卡内的项目入口能到达 `openStoryWorkspace()`（允许 `story.open_workspace` 文案或直接调用）。 |
| BC-0047 | `id="settings-device-preferences"` | — | 设备/界面偏好分区。验收：不直接用 `localStorage.setItem(` 写偏好——设置面板切片内不得出现该调用，持久化须经统一设置层。 |
| BC-0048 | `id="settings-creation-preferences"` | — | 创作偏好分区。验收：同 BC-0047 的持久化约束。 |
| BC-0049 | `id="settings-backend-status"` | — | 后端状态卡片，含 `retrySettingsBackend` 重试入口。验收：后端不可用时展示错误态且重试按钮可点，重试期间有 loading 态；对应 `settingsGlobalConfigLoading`、`settingsGlobalConfigError` 两个状态。 |
| BC-0050 | `id="settings-model-grid"` | — | 全局模型设置的栅格容器，`.settings-page-content > #settings-ai-api` 等两列布局规则挂在它下面。 |
| BC-0051 | `id="settings-ai-api"` | — | 全局 AI 供应商/模型卡片。验收：内含 `x-model="storyModelDraft.provider"`（BC-0021）与 `@submit.prevent="saveStoryModelSettings()"`；此处配置对全部项目生效。 |
| BC-0052 | `id="settings-agentic-rag"` | — | Agentic RAG 卡片，绑定 `storyAgenticRagDraft.provider`，`@submit.prevent="saveStoryAgenticRagSettings()"`；请求路径含 `agentic-rag-settings`、`rag-settings`，凭据读 `storyAgenticRagSettings?.provider_credentials`。 |
| BC-0053 | `id="settings-rag"` | — | RAG 检索卡片，含 `x-model="storyRagDraft.max_results"`（BC-0023）与 `x-model="storyRagDraft.retrieval_mode"`（BC-0024），`@submit.prevent="saveStoryRagSettings()"`；路径含 `embedding-settings`、`rag/search`。 |
| BC-0054 | `id="settings-reranker"` | — | 重排模型卡片，`@submit.prevent="saveStoryRerankerSettings()"`。验收：与 `#settings-ai-api` 同宽——CSS 中 `.settings-page-content > #settings-reranker` 必须有 `grid-column: span 6`（且该规则位于 900px 断点之前）。 |
| BC-0055 | `id="settings-ai-context-window"` | BI-1470 | 模型上下文窗口字段，展示值来自 `storyModelContextLabel()` 与 `storyModelSettings?.context_window`。 |
| BC-0056 | `id="settings-ai-effective-context"` | BI-1472 | 生效上下文预算展示，由 `storyModelEffectiveContextBudget` 计算。 |
| BC-0057 | `id="settings-ai-context-override"` | BI-0432 | 上下文窗口手动覆盖开关，对应后端字段 `context_window_override`。验收：开启覆盖后才允许手填窗口值，关闭时回落到注册表值且标签来源同步变化（BC-0008）。 |
| BC-0058 | `id="settings-ai-reasoning-effort"` | BI-0433 | 推理强度控件容器，内含 `x-model="storyModelDraft.reasoning_effort"`（BC-0022）与 `storyModelReasoningOptions()`。 |

### 5.4 故事工作区

| 契约 ID | 来源线索 | 关联 BI | 语义契约与验收要点 |
| --- | --- | --- | --- |
| BC-0059 | `id="story-workspace"` | — | 故事工作区根容器。契约用途：它是「故事地图只有一个 AI 入口」断言的定位基准——`#story-workspace` 到 Agent v2 入口注释之间的片段不得出现第二个 AI 工作台。验收：该片段内不含 BC-0081、BC-0082 禁止的结构。 |
| BC-0060 | `id="story-workspace-header"` | — | 工作区头部（返回文档、标题、项目状态）。 |
| BC-0061 | `id="story-workspace-tools"` | — | 工作区工具区容器，内含工具页签（`storyToolView`：rag / jobs / backup / data）与 `story-workspace-layout` 布局类。验收：工具页签的默认视图为 `jobs`（`storyToolView: 'jobs'`），且 `review` 不是合法取值（BC-0014）。 |
| BC-0062 | `id="story-overview-nav"` | — | 概览分区导航，导航项以 `storyWorkspaceActiveSection` 标记当前项（`is-active`、`aria-current`），点击调用 `scrollStoryWorkspaceTo`。验收：滚动到任一分区时对应导航项高亮，点击导航项滚动到对应分区。 |
| BC-0063 | `id="story-overview-summary"` | — | 概览摘要区（进度、字数、待办计数等聚合信息）。 |
| BC-0064 | `id="story-overview-content"` | BI-0681 | 概览内容区，各分区（继续写作、章节、设置、关系、正典边界、确定性检查）挂在其下。验收：分区锚点 id 与 `storyWorkspaceActiveSection` 的取值一一对应。 |
| BC-0065 | `id="story-project-gate"` | — | 未就绪时的项目闸门。验收：无项目时只显示闸门与创建入口（BC-0011），不渲染工作区内部结构；`storyProjectReady() && storyWorkspaceView !== 'project-setup'` 同时成立时才显示工作区本体。 |
| BC-0066 | `id="story-new-story-actions"` | — | 新建入口容器，含「新建章节笔记」（`createChapterNote()`，BC-0002）与「新建画布」（`createNewDrawing()`，BC-0003），以及 `openStoryProjectCreator()` 入口。 |
| BC-0067 | `id="story-chapters"` | — | 章节卡片列表容器，`x-for="chapter in storyChapters"`（BC-0015）。 |
| BC-0068 | `id="story-continue-writing"` | — | 「继续写作」入口分区，也是概览导航的一项（`storyWorkspaceActiveSection === 'story-continue-writing'`）。 |
| BC-0069 | `id="story-story-control"` | — | 「故事控制」锚点分区。打开工具后滚动到它：`scrollStoryWorkspaceTo('story-story-control')`。它是旧的审查门被移除后的落点（BC-0014）。 |
| BC-0070 | `id="story-current-chapter-context"` | BI-0761 | 当前章节上下文区块，`x-text` 由 BI-0761 渲染章节上下文。验收：无当前章节时该区块不显示残留内容。 |
| BC-0071 | `id="story-context-builder"` | — | 上下文构建器容器（`storyContextDraft.scene`，BC-0019；预览走 `previewStoryContext`）。 |
| BC-0072 | `id="story-unified-graph"` | — | 统一知识图谱容器（`x-model="graphView"`，BC-0018；数据由 `loadStoryKnowledgeGraph` 加载，加载中文案 `story.loading_graph`）。 |
| BC-0073 | `id="story-map-agent-entry"` | — | 故事地图内的 Agent 入口（在 `#story-workspace` 片段内）。验收：地图内的 AI 能力只经由这一个入口进入 Agent 会话，不得在地图内再嵌一个对话界面。 |
| BC-0074 | `id="story-map-settings-entry"` | BI-0014、BI-0932 | 故事地图内的设置入口（同一按钮上另有 `@click` 与 `x-text` 两条 BI 行）。验收：从地图直达全局设置页，且地图内不出现模型/供应商配置表单。 |
| BC-0075 | `id="story-task-dock"` | — | 可折叠状态面板（底部任务坞）的根容器，`x-show="storyTaskDockOpen"`，折叠开关 `toggleStoryBottomStatus()` / `toggleStoryTaskDock`。验收：折叠状态可持久；面板上展示提案（`storyProposals.length`）、诊断（`storyDiagnostics.length`）、提交（`storyCommits.length`）三类计数。 |
| BC-0076 | `id="project-root-label"` | BI-1310 | 项目根标签，显示值由 `x-text="storyProject?.name \|\| projectRoot?.id \|\| storyProjectId"` 三级回退决定，不得显示空串。验收：未加载到项目名时至少显示项目根 id；切换项目后标签同步更新。 |

### 5.5 面板 id 模板与否定契约

| 契约 ID | 来源线索 | 关联 BI | 语义契约与验收要点 |
| --- | --- | --- | --- |
| BC-0077 | `` `{panel_id}` `` | — | 断言里的 f-string 模板，指代左侧栏六个面板 id：`story-world-panel`、`story-entities-panel`、`story-relations-panel`、`story-threads-panel`、`story-rag-panel`、`story-graph-panel`。六个面板都必须存在，且各自对应的 `activePanel === '<面板名>'` 判断也必须存在（`story-world` / `story-entities` / `story-relations` / `story-threads` / `story-rag` / `story-graph`），统一由 `openStorySidebarPanel` 打开（`storySidebarPanel` 记录状态）。验收：六个能力全部从同一个左侧栏面板进入，不出现第二个入口；面板与项目文件一一对应（`项目总览`、`世界.md`、`人物.md`、`关系.md`、`故事线.md`，映射函数 `storyRuleModuleForPath`）。 |
| BC-0078 | `id="story-tool-review"`（否定契约） | — | 已移除的审查页不得回归：`id="story-tool-review"`、`t('story.tool_review')`、`openStoryTools('review')` 都不得出现在 `index.html`。见 BC-0014。 |
| BC-0079 | `id="story-tool-ai"`（否定契约） | — | `#story-workspace` 到 Agent v2 入口之间的片段内不得出现 `id="story-tool-ai"`、`t('story.tool_ai')`、`openStoryTools('ai')`。AI 生成动作属于全局设置页或 Agent 会话，不属于故事地图。 |
| BC-0080 | `id="story-setting-generation"`（否定契约） | — | 同一片段内不得出现 `id="story-setting-generation"` 与 `runStorySettingCandidates()`：设定候选生成已并入 Agent 会话。 |
| BC-0081 | `id="story-director-chapter"`（否定契约） | — | 「导演/章节」旧结构（`id="story-director-chapter"`）不得存在，连同 `storyDirector` 状态与 `drawStoryCards`、`loadStoryDirector`、`updateStoryDirectorCard`、`replaceStoryDirectorCard`、`selectStoryDirectorCard`、`runStoryNarrativeStep`、`storyDirectorResultText`、`applyStoryDirectorDraft`、`rejectStoryDirectorDraft` 等方法一并删除；能力由 `storyWorkflow` 承担，故事走向问题走 `ask_story_direction`（`agentInteractionIsStoryDirection`、`story_direction`）。 |
| BC-0082 | `id="story-task-dock-director"`（否定契约） | — | 任务坞里的导演卡片结构不得存在（它在 `index.html` 中以带与不带 `id=` 两种写法各断言一次，说明是重点清理对象）。 |
| BC-0083 | `id="story-workspace-agent"`（否定契约） | — | 工作区内嵌的 Agent 表面不得存在：Agent 只以 `#agent-toggle` / `#agent-panel` 抽屉形式出现（BC-0028）。 |
| BC-0084 | `id="editor-agent"`（否定契约） | — | 编辑器上独立的 Agent 按钮 id 不得存在；编辑器指向 Agent 的方式是 `#editor-story-actions` 内的入口（BC-0033）与 `#agent-toggle`。另外 `class="story-context-toggle-wrap zen-hide" x-show="false"` 这种「藏一个隐藏触发器」的旧写法也不得存在。 |

### 5.6 查询选择器

| 契约 ID | 来源线索 | 关联 BI | 语义契约与验收要点 |
| --- | --- | --- | --- |
| BC-0085 | `` querySelectorAll('story-entity-picker') `` | — | 该字面量出现在 `app.js`（不在 `index.html`）：`document.querySelectorAll('story-entity-picker')` 找出页面里全部实体选择器实例并调用其 `refreshOptions()`。选择器本体由 `frontend/story-entity-picker.js` 定义，刷新时若 `projectId` 缺失则直接返回（`if (!projectId)`），否则请求带上 `params.set('project_id', projectId)`。验收：切换项目后所有已挂载的实体选择器都刷新为新项目的实体；无项目时不发请求。 |

### 5.7 可访问名（`aria-label`）契约（Fix pass 4 补）

`tests/test_story_ui.py` 直接断言了三条 `:aria-label` 字面量，而生成物对 `:prop` 绑定只做汇总、
不逐条成行，此前三条都没有接手的条目。可访问名正是重写最容易静默丢失的细节，故逐条补为契约。
编号续在既有条目之后（`BC-0116`–`BC-0118`），不改动任何既有编号与既有条目。

| 契约 ID | 来源线索 | 关联 | 语义契约与验收要点 |
| --- | --- | --- | --- |
| BC-0116 | `:aria-label="t('story.workspace_aria')"`（`tests/test_story_ui.py:19`） | BC-0059（`#story-workspace`） | 故事工作区根容器 `#story-workspace` 的可访问名取自 `t('story.workspace_aria')`，不得省略、也不得在模板里硬编码成中英文字面量。验收：`#story-workspace` 上的无障碍名等于 `story.workspace_aria` 的当前语言值；切换语言后该名同步变化。 |
| BC-0117 | `:aria-label="t('story.open_project')"`（`tests/test_story_ui.py:21`） | BC-0011（`openStoryProjectCreator()`）、BC-0065（`#story-project-gate`） | 项目选择下拉（`x-model="storyProjectId"`、`@change="openStoryProject($event.target.value)"`）的可访问名取自 `t('story.open_project')`；同一开关里指向该控件的可见 `<label for="story-project-gate-select">` 用同一个 key。验收：下拉必须有非空可访问名（可见标签或 `aria-label` 至少其一，且两者一致）；选择后打开的项目与选项一致。 |
| BC-0118 | `:aria-label="storyLabel('delete_setting_for', { name: entity.name })"`（`tests/test_story_ui.py:664`） | BI-0026、BC-0004（`deleteStoryEntity(entity)`）、BC-0010 | 实体删除按钮的可访问名由 `storyLabel('delete_setting_for', { name: entity.name })` 生成，与 BC-0010 的 `open_setting_for` 成对：实体卡片上「打开」与「删除」两个按钮的无障碍名都要带上实体名，不能只靠可见图标区分。验收：同一实体卡片上两个按钮的 `aria-label` 都包含该实体名且互不相同。 |

---

## 六、`frontend/app.js` 视图层方法补全（Task 7 Step 4）

`index.html` 引用了 306 个 `app.js` 方法。抽样 20 个核对（`grep` 输出的每第 15 个）：

| 抽样方法 | 归属 |
| --- | --- |
| `Boolean` | 生成物（BI-0370；实为全局函数，非本应用方法） |
| `agentInteractionKind` | 生成物（BI-0499 等 7 条） |
| `agentSendOnKeydown` | 生成物（BI-0295） |
| `canSubmitShareLink` | 生成物（BI-0325、BI-1949、BI-1950） |
| `closeStoryEntityEditor` | 生成物（同行 BI-0022、BI-0971） |
| `createShareLink` | 生成物（BI-0280、BI-0325） |
| `deleteStoryProject` | 生成物（同行 BI-0081、BI-1224） |
| `findStoryReferences` | 生成物（BI-0019、BI-0958） |
| `handleEditorEnterKey` | 生成物（BI-0310） |
| `isFavorite` | 生成物（BI-0849、BI-0850） |
| `onEditorDrop` | **未覆盖** → BC-0102 |
| `openStoryFoundReference` | 生成物（同行 BI-0020、BI-0961） |
| `printPreview` | 生成物（BI-0207） |
| `retrySettingsBackend` | 生成物（同行 BI-0174、BI-1628） |
| `searchStoryRag` | 生成物（BI-0332、BI-0344） |
| `shareSlugPreviewUrl` | 生成物（BI-1865、BI-1871） |
| `storyDiagnosticSeverityLabel` | 生成物（BI-1015、BI-1287） |
| `storyModelReasoningFallbackLabel` | 生成物（BI-1497） |
| `storyRuleStatusStyle` | 生成物（BI-1326 等 4 条） |
| `syncOverlayScroll` | **未覆盖** → BC-0107 |

抽样中 18/20 有生成物覆盖；2 个未覆盖的都落在生成物不收录的指令上（`@drop`、`@scroll`）。

全量核对后 **30 个方法**（含 1 个提取噪声）没有对应 `BI-` 行。核对是在生成物只收录 11 类指令时做的，
当时它们所在的指令（`@input`、`@drop`、`@scroll` 等，见 §2 缺口表）不在收录范围内，因此按规则 2
在这里新增条目。`3bf9691` 已把这些指令全部纳入提取（见 §1 来源 B 的补注），这些契约依然有效，
只是不再是「生成物查不到」的例证：

| 契约 ID | 来源方法 | 所在指令 | 语义契约与验收要点 |
| --- | --- | --- | --- |
| BC-0086 | `autoSave` | `@input`（`#note-editor`） | 输入即自动保存，并串联 `updateSyntaxHighlight()` 与 `refreshStorySemanticsDebounced()`。验收：连续输入后无需手动保存即可重开笔记看到内容；语法高亮与语义刷新被防抖，不随每次按键重算全文。 |
| BC-0087 | `debouncedSearchNotes` | `@input`（搜索框） | 搜索输入防抖后再发请求。验收：快速连打不产生等量请求；结果与最终输入一致。 |
| BC-0088 | `updateSettingsActiveSection` | `@scroll.passive`（设置页滚动区） | 滚动设置内容区时更新当前分区，驱动 `#settings-section-nav` 的高亮（BC-0043）。 |
| BC-0089 | `flushStoryRuleSync` | `@blur`（编辑器） | 失焦时冲刷待同步的故事规则改动。验收：编辑后直接点走（不按保存）也不丢规则同步。 |
| BC-0090 | `editorCompositionStart` | `@compositionstart` | 输入法合成开始：合成期间挂起语法高亮/自动保存等重计算。 |
| BC-0091 | `editorCompositionEnd` | `@compositionend` | 合成结束：恢复并补做一次（BC-0090 / BC-0086 的配对），中文输入不得出现半成品高亮或重复保存。 |
| BC-0092 | `trimSelectionTrailingSpace` | `@dblclick` | 双击选词时裁掉选区尾部空白，避免复制出多余空格。 |
| BC-0093 | `onEditorDragOver` | `@dragover.prevent` | 拖拽悬停在编辑器上：`(draggedItem \|\| externalDragActive) && dropTarget === 'editor'` 时给编辑器加 `link-drop-target` 类。 |
| BC-0094 | `onEditorDragEnter` | `@dragenter` | 拖入编辑器：置 `dropTarget = 'editor'`，高亮落点。 |
| BC-0095 | `onEditorDragLeave` | `@dragleave` | 拖出编辑器：清除落点高亮，不触发落点逻辑。 |
| BC-0096 | `onEditorDrop` | `@drop` | 落在编辑器：外部拖入（`externalDragActive`）创建 `link-drop-target` 对应的链接/实体引用；内部拖拽（`draggedItem`）插入引用。验收：拖入后光标位置得到正确的 Markdown 引用，且不产生浏览器默认跳转（`prevent`）。 |
| BC-0097 | `handlePaste` | `@paste` | 粘贴处理：区分文本与图片/文件，图片走媒体导入而不是塞进正文。 |
| BC-0098 | `startResize` | `@mousedown` | 侧栏宽度拖拽起点。验收：拖拽中不选中页面文字，松手后宽度记忆。 |
| BC-0099 | `startSplitResize` | `@mousedown` | 编辑/分屏分隔条拖拽起点，与 BC-0038 的分屏视图配套。 |
| BC-0100 | `drawingPointerDown` | `@pointerdown.prevent` | 画布绘制起点：`.prevent` 阻止拖拽选中与原生手势。 |
| BC-0101 | `drawingPointerMove` | `@pointermove.prevent` | 画布绘制进行中：追加笔迹。 |
| BC-0102 | `drawingPointerUp` | `@pointerup.prevent`、`@pointercancel.prevent` | 画布绘制结束：落笔定稿；`pointercancel` 与 `pointerup` 必须走同一收尾逻辑，避免中断后卡在绘制态。 |
| BC-0103 | `drawingTextOnInput` | `@input`（画布文本） | 画布内文本输入的双向更新。 |
| BC-0104 | `onShareSlugInput` | `@input`（分享链接 slug） | slug 输入校验，结果由 `shareSlugOk()` 反映。 |
| BC-0105 | `generateQRCode` | `:src`（分享二维码 `<img>`） | 由 `shareInfo?.url` 生成二维码图片地址，供 `:src` 绑定。 |
| BC-0106 | `shareSlugOk` | `:style`（分享链接输入） | slug 合法时用成功色（`var(--success, #22c55e)`），非法时用 `var(--error)`。 |
| BC-0107 | `syncOverlayScroll` | `@scroll` | 让 `#syntax-overlay`（BC-0040）跟随 `#note-editor`（BC-0039）滚动。验收：全文滚动任意位置，高亮层与正文不脱位。 |
| BC-0108 | `agentUpdateMessageScrollPosition` | `@scroll.passive`（`#agent-messages`） | 记录消息流滚动位置与是否贴底，供 BC-0030 的自动跟随判断。 |
| BC-0109 | `agentWorkspaceState` | `:aria-busy`、`:data-state` | Agent 工作区状态对象（`status === 'running'` 时 `aria-busy="true"`），状态栏 `data-state` 同步，并用 `aria-live="polite"` 播报。 |
| BC-0110 | `agentMessageHtml` | `x-html` | 助手消息正文的 HTML 渲染（`turn.assistant_text`）。验收：渲染结果经过既有的转义/净化路径，不直接注入后端的原始文本。 |
| BC-0111 | `agentInteractionRole` | `:data-agent-role` | 交互项角色的动态绑定。与 BC-0029 配套：`data-agent-role="approval"` 不得作为静态值出现，角色必须在知道 pending 类型后才绑定。 |
| BC-0112 | `storyRelationshipAllowedKinds` | `:kind` | 关系证据选择器的允许类型：`storyRelationshipAllowedKinds('source')` / `('target')` 分别约束源实体与目标实体的选择范围。验收：选项不越出后端声明的合法类型。 |
| BC-0113 | `renderFolderRecursive` | `x-html` | 文件树递归渲染（`renderFolderRecursive(folder, 0, true)`），生成项的无障碍名走 `sidebar.new_note_in_folder`、`sidebar.rename_folder_for`、`sidebar.delete_folder_for`、`sidebar.delete_file_for`，纯装饰元素 `aria-hidden="true"`。 |
| BC-0114 | `renderRootItems` | `x-html` | 文件树根层渲染（`renderRootItems()`），与 BC-0113 同源同规则。 |
| BC-0115 | （提取噪声）`if` | `@dragover.prevent` | `if(` 被方法正则误捕（出自 `@dragover.prevent="if(draggedItem) dragOverFolder = '';"`），不是 `app.js` 方法。**不建契约**，仅在此登记，避免后续核对时被当成漏项。对应行为随 BC-0093 的拖拽悬停逻辑一并验收。 |

---

## 七、覆盖率自检

- §3–§5 覆盖 §1 来源 A 的全部 **99** 条线索：35 条引用既有 `BI-` 行，64 条为本文件新增。
  核对方式：重跑提取脚本，逐条线索的字面量都应能在本文件中检索到（脚本输出保留 Python 源码里的
  `\'` 转义，本文件按未转义的原文书写，检索时先做一次 `\'` → `'` 归一）。
- §6 覆盖 §1 来源 B 的 **306** 个引用方法：276 个由生成物覆盖，30 个新增（含 1 条噪声登记，见 BC-0115）。
  该 276/30 划分按写作时只收录 11 类指令的生成物口径统计，作为历史口径保留；`3bf9691` 扩展提取范围后，
  这 30 条仍是本文件新增的契约条目（见 §1 来源 B 与 §2 缺口的补注）。
- **2026-09-19 复测（Fix pass 4）**：生成物的片段改为围绕命中指令开窗后，方法名不再被 160 字前缀截掉，
  可检索到的引用方法由 249 增至 **287**，生成物查不到的降到 **19**（改写前为 57）。这 19 个分两类：

  - **7 个只在 `:prop` 属性绑定里**——`agentInteractionRole`、`agentWorkspaceState`、
    `generateQRCode`、`shareSlugOk`、`storyRelationshipAllowedKinds`、
    `storyModelApiKeyPlaceholder`、`storyAgenticRagApiKeyPlaceholder`。绑定按设计只做汇总、
    不逐条成行，属**范围**而非漏提取。
  - **另 12 个并非漏提取，只是不在片段窗口内**——它们出现在生成物**已逐条收录**的指令值里：
    `restoreStoryCommit` / `createStoryDelivery` / `loadStoryKnowledgeGraph`（`@click`）、
    `agentUpdateMessageScrollPosition`（`@scroll`）、`storyCommitDiffSummary` /
    `storyJobStatusLabel` / `agentProposalStatusLabel` / `storyRagModeLabel` /
    `storyRagScopeLabel` / `settingsBackendValue` / `settingsBackendBoolean` /
    `settingsPluginSummary`（`x-text`）。这些方法名被 160 字片段窗口截掉，但其所在行为
    **有 `BI-` 行、有精确行号**，按「行号」列可定位。不要据此认为它们缺失。

  判据：方法名（`grep -oE '"[a-zA-Z][a-zA-Z0-9]*\(' frontend/index.html | tr -d '("' | sort -u`，
  共 306 个）是否能在 `behavior-inventory.md` 中检索到。
- 本文件的条目只增不减。若生成物重跑后 `BI-` ID 发生位移，说明 `index.html` 或提取器的 `PATTERNS`
  被改动过，应当先确认那次改动是有意为之，再决定是否修正本文件的引用。

---

## 八、断言原文补记（Fix pass 4 补）

`tests/test_story_ui.py` 断言的是**整段字面量**（`指令="值"`）。上面各节引用时多数只写了值，
而生成物的「片段」列对 `:prop` 绑定只做汇总、或在极长的行上只截取一部分——该文件一旦删除，
这些断言原文就没有第二个可检索处。因此把「无法从两份文件里原样检索到」的字面量逐条补记在此
（完整扫描 43 条断言字面量，其余 34 条已能在生成物或本文件中原样检索到）：

| 断言原文 | 出处 | 已在何处按值引用 |
| --- | --- | --- |
| `:aria-expanded="storyEditorContextOpen.toString()"` | `tests/test_story_ui.py:504` | BC-0013 |
| `:aria-label="t('editor.view_modes')"` | `tests/test_story_ui.py:661` | BC-0038 |
| `:aria-label="t('story.workspace_aria')"` | `tests/test_story_ui.py:19` | BC-0116 |
| `:aria-label="t('story.open_project')"` | `tests/test_story_ui.py:21` | BC-0117 |
| `:aria-label="storyLabel('open_setting_for', { name: entity.name })"` | `tests/test_story_ui.py:663` | BC-0010 |
| `:aria-label="storyLabel('delete_setting_for', { name: entity.name })"` | `tests/test_story_ui.py:664` | BC-0118 |
| `:kind="storyRelationshipAllowedKinds('source')"` | `tests/test_story_ui.py:51` | BC-0112 |
| `@click="diffStoryCommit(commit)"` | `tests/test_story_ui.py:23` | BC-0006 |
| `x-text="storyProject?.name \|\| projectRoot?.id \|\| storyProjectId"` | `tests/test_story_ui.py:427` | BC-0076 |

最后一条在生成物里写作片段时，`|` 会转义为 `\|`，所以检索原文前需要先还原转义。

---

## 九、计划 2 新立的语义契约（Task 11 补）

编号续在既有条目之后（`BC-0119`–`BC-0122`），**不改动任何既有编号与既有条目**。
这四条都是本切片实施中从**冻结源码**里读出来、而此前没有任何条目覆盖的语义。
每条的行号都在写进本文件时重新核对过一次（`frontend/app.js` 与 `frontend/index.html` 全程冻结）。

| 契约 ID | 来源线索 | 关联 | 语义契约与验收要点 |
| --- | --- | --- | --- |
| BC-0119 | `app.js:10519` | BI-1970（`@drop="if(draggedItem) onFolderDrop('')"`，拖拽区）、BI-1968/BI-1964/BI-1966、BC-0113 | **否定契约**：新实现中**不得存在**对未定义方法 `saveExpandedFolders()` 的调用，拖拽一个**已展开**的文件夹必须真的移动。旧版在 `wasExpanded` 分支里先改 `expandedFolders` 再调这个全仓无定义的方法 → 抛 `TypeError`，`POST /api/folders/move` **根本不发出**，UI 静默失败、刷新后回滚。验收：拖拽已展开的目录后必须发出 `POST /api/folders/move`（对应 oracle 的 D1 例外用例，两侧行为**有意不对称**：旧版不发、新版发）；`frontend/src/` 里 `saveExpandedFolders` 只允许出现在**说明性注释**里（`mutations.ts:522`/`:550`、`mutations.test.tsx:503`/`:507`），**不得有可执行的调用**——新增调用会让 `mutations.test.tsx` 那条「真的移动了」的用例变红。 |
| BC-0120 | `index.html:10542` 的注释 vs `app.js:1155-1160`、`app.js:1276-1280` | BI-0883（浮层 `x-show="showQuickSwitcher"`）、BI-0322/BI-0323（浮层与输入框的 `@keydown`）。全局绑定本身在 `app.js` 里，不在生成物的提取范围内 | Quick Switcher 的键盘绑定是 **`Cmd/Ctrl + Alt + P`**（旧版注释写 `(Ctrl+K)`，**错**）。`Cmd/Ctrl + K` 是**编辑器内**的插入链接（`insertLink()`）。两者都以**代码**为准，不以注释为准。验收：`Ctrl/Cmd+Alt+P` 打开 Quick Switcher 且 `preventDefault`；`Ctrl/Cmd+K` 不得打开 Quick Switcher（编辑器未迁移期间它无从生效，计划 6 接上）。 |
| BC-0121 | `app.js:8646-8653` | BC-0113、BC-0114（`renderRootItems`）、`src/domain/system-notes.ts` | 「故事资料」四篇的判定是**三条件**：`note.type === 'note'`、路径**不含 `/`**、名称在 `Set(['人物.md','世界.md','关系.md','故事线.md'])` 内。上一轮迁移层 `react/app/WorkspaceFilePanel.tsx:26`/`:574`/`:577` 只按 `SYSTEM_NOTE_PATHS.has(path)` 过滤（**单条件**，漏掉「无层级」这一条）→ 子目录里的同名文件会被误分到「故事资料」组。**那是偏离，不是规格。** 验收：`第一卷/人物.md` 必须落在**用户文件**组；system 组必须**排除**用户笔记（`ui-repair.spec.mjs` 的 `[data-story-files-group]` 断言）。 |
| BC-0122 | `app.js:14453-14467` | BI-2105（`x-effect` → `filterQuickSwitcher(quickSwitcherQuery)`）、BI-0481、BI-0673、`locales/*.json` 的 `quick_switcher.recent_hint` | Quick Switcher 的**空查询**返回 `notes` 的**前 10 条**（`(this.notes || []).filter(n => n.type === 'note').slice(0, 10)`），**不是**按修改时间排序的「最近」。文案键 `quick_switcher.recent_hint`（两个 locale 都写「显示最近文档」）与实现不一致，属**已知偏离**：改成真「最近」是新行为，不在搬运范围内。另记：`app.js:14438` 初始结果那行用的是 `this.allNotes`，而该字段全仓无定义（`app.js:14438` 是唯一出现处）→ 初始结果**恒为空**。验收：空查询时结果条数为 `min(notes.length, 10)` 且顺序等于 `notes` 的顺序。 |

