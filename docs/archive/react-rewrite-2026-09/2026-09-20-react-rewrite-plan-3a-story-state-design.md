# 计划 3A 切片设计：故事状态与审阅底座

日期：2026-09-20　分支：`rewrite/react-frontend`　基线提交：`c5d4364`
上游设计：[`2026-09-19-react-rewrite-design.md`](2026-09-19-react-rewrite-design.md) §8（状态架构）、§9（验收三件套）、§10（推进顺序，2026-09-20 已把原「计划 3」拆成 3A/3B）
前一切片：[`…plan-2-workspace-design.md`](2026-09-19-react-rewrite-plan-2-workspace-design.md) 与收口记录 [`react-rewrite-plan-2.md`](../../implementation/react-rewrite-plan-2.md)
状态：**待评审**

本文中的 `§x.y` 指**本文件**；指向总设计时写「总设计 §x.y」，指向计划 2 切片设计时写「计划 2 §x.y」。

---

## 0. 这份文件解决什么

和计划 2 那份同构：把 **260 条 `BI-` 行为的物理边界**、**本切片对状态架构的验证点**、
**三项硬要求（覆盖台账 / oracle 逐位对照 / 基线可复现）在本切片的落点**、
以及**必须逐条登记的有意偏离**在开工前钉死。实施期间的更正追加到文末「执行期更正」一节，不另起文件。

计划 2 的收口记录 §9 有 7 件事直接交给本切片（不是 6 件——第 7 条是收口第二轮补的），
逐条落点在 §9「本切片对计划 2 移交项的处置」。

---

## 1. 范围

### 1.1 纳入（`index.html:5379–5845`，实测 260 条）

| 段 | 行区间 | 条数 | 内容（实测 id） |
| --- | --- | --- | --- |
| 工作区 header | 5379–5417 | 14 | `#story-workspace-header`，含 `#story-workspace-tools`(5405) 入口 |
| ~~项目设置块~~ | 5418–5444 | —（18 条归 `plan-2-workspace`） | `#legacy-story-project-setup`，计划 2 已交付 |
| overview 导航 + hero + 两个入口 | 5446–5497 | 43 | `#story-overview-nav`(5449)、`#story-continue-writing`(5457)、`#story-map-agent-entry`(5486)、`#story-map-settings-entry`(5493) |
| 章节段 **+ 实体编辑表单** | 5498–5644 | 99 | `#story-chapters`；**但 5606–5644 那段是实体的编辑表单**（`@submit.prevent="saveStoryEntity()"` 在 `index.html:5614`，字段是 `storyEntityEditorDraft.*`）——物理上嵌在章节块里。所有权见 §6.2 |
| 实体列表 | 5645–5679 | 21 | **`#story-settings-section`**（见 §2.8 的命名陷阱），含 `insertStoryLink(entity)`(`:5671`) |
| 关系段（**只有删除**） | 5680–5708 | 12 | `#story-relationships-section`：`deleteStoryRelationship` 与 `focusStoryRelationshipCreator`。**创建/编辑表单不在这里**——`createStoryRelationship()` 的 `<form>` 在 `index.html:6704`，属 3B 的上下文抽屉 |
| 正典边界 | 5709–5722 | 7 | `#story-canon-boundary` |
| 确定性检查 | 5723–5740 | 8 | `#story-deterministic-checks` |
| 故事控制 | 5741–5752 | 6 | `#story-story-control` |
| 历史（commits） | 5753–5779 | 15 | `<details id="story-history-disclosure">` |
| 交付 | 5780–5845 | 35 | `#story-delivery` |

**合计 260 = 14+43+99+21+12+7+8+6+15+35**，与 `slice-map.mjs` 的 `plan-3a-story-state.expected` 同源，
由 `node frontend/scripts/extract-alpine-inventory.mjs --check` 逐区间断言（2026-09-20 重切后实测）。

### 1.2 优先级仲裁

`#legacy-story-project-setup`(5418–5444) 与计划 2 的三个嵌套块一样，排在宿主区间之前。
本切片**没有新增嵌套**：`#story-workspace` 的其余内容全部完整落在 5379–5845 之内。

### 1.3 不纳入

| 归属 | 条数 | 内容 |
| --- | --- | --- |
| `plan-4-settings` | 154 | 故事工具区 5846–6021（RAG 48 / jobs 37 / 统一图谱入口 18 / 备份 12 / 数据 16） |
| `plan-3b-story-panels` | 449 | 上下文抽屉 173、侧栏六面板 171、主内容容器+任务坞+图谱 105 |
| `plan-5-agent` | 171 | Agent 抽屉 6023–6483 |
| `plan-2-workspace` | 已交付 | 项目设置块 18 |

### 1.4 部分覆盖（显式登记，不静默丢弃）

三处**入口在本切片物理区间内、目标面板不在**，必须按「渲染但不可达」逐条进台账：

1. `#story-workspace-tools`(5405) → `openStoryTools('jobs'|'rag'|…)`：面板归计划 4。
2. `#story-map-agent-entry`(5486–5492) → Agent 抽屉，归计划 5。
3. `#story-map-settings-entry`(5493) → `openSidebarPanel('settings')`，设置面板归计划 4
   （侧栏骨架本身计划 2 已交付，所以这条是「面板存在但内容为空」而不是「入口无效」）。
4. **实体列表里的 `insertStoryLink(entity)`(`:5671`，`app.js:6468`)** → 它依赖 `#note-editor` 选区、
   `noteContent`、`autoSave`、`refreshStorySemantics`，四样全在切片之外 → 本切片**不渲染**，
   连同 `:5645–5679` 段里依赖它的 `BI-0025`/`BI-0027` 一起登记，归属计划 6。
   （这一条是 Tasks 6–7 分片指出、控制器复核后补的——本文原先只登记了三条。）

**处置口径（2026-09-20 更正，先前写反了）**：这三处一律**不渲染**，逐条登记为未覆盖条目 + 归属，
沿用计划 2 已裁定的纪律——「只渲染本切片已迁移的入口，**不渲染禁用态占位**，
**死按钮比缺席更糟**」（计划 2 切片设计 §1.4 与 §7 第 7 条，收口记录 §7 第 7 行）。
本文早先版本写的是「渲染入口 + 点击后有明确反馈」，与那条裁定**方向相反**，
由 Task 2–4 分片指出、控制器复核后作废。

配套的三条推论（都是实测）：

1. **入口与内容同时交付**。header 的 `openStoryDelivery()`(`index.html:5401`) 指向的交付内容视图
   在 §1.1 的 5780–5845 段，而那段归 **Task 9** → 这颗按钮**由 Task 9 一并交付**，
   不在 Task 3 渲染（Task 3 只交付它那一层壳与非按钮部分）。
2. **实参照抄**：header 里的工具入口写的是 `openStoryTools('jobs')`(`:5405`)，不是抽象的
   `'jobs'|'rag'|…`；后者是 §1.4 早先的记号，不能当参数抄进代码。
3. **不渲染 ≠ 已覆盖**。这三处所在的 `BI-` 行**仍然算在 260 条之内**（它们物理上在本切片区间里），
   台账必须逐条写「归属本切片 + 刻意不渲染 + 目标表面归计划 4/5」，
   **不得**因为"没渲染"就把它们从 260 里挪走，也不得在计划 7 机械遍历时被读成"已被验收切片覆盖"
   ——这正是计划 2 Fix pass 1 为 wordmark 那 6 行纠正过的错误类别。

**反方向的一条更关键（决定本切片的 260 条是否可达）**：打开 `#story-workspace` 的
`openStoryWorkspace()` 一共 **9 个触发点**，**没有一个落在本切片区间内**：

| 行号 | 所在切片 | 表面 |
| --- | --- | --- |
| 7044 | `plan-2-workspace` | **icon rail 的 `story-overview` 按钮** |
| 10851 | `plan-2-workspace` | 移动端底部标签栏 |
| 6512 / 8821 / 8829 | `plan-3b-story-panels` | 上下文抽屉、任务坞 |
| 8083 | `plan-4-settings` | 设置面板里的「打开故事工作台」 |
| 9623 / 9709 / 9777 | `plan-6-editor` | 编辑器区三个入口 |

计划 2 交付 icon rail 时按「只渲染已迁移入口」的纪律（计划 2 §7 第 7 条）**没有渲染故事分组**，
并把它们登记成未覆盖条目 2、归属「计划 3/4/5」。所以**本切片就是那条归属方**：
Task 3 必须交付 icon rail 的故事入口，否则 260 条在新版里**无路可达**，
Task 9 的 oracle 也**没有可点的对照路径**（两侧点不到同一个东西，只能各自看一条空 trace——
那正是 oracle 最坏的失败模式被构造出来的样子）。

复用 `index.html:7037–7046` 的 DOM 契约，逐字：分组
`.icon-rail-group[data-nav-group="story"][data-surface="story-navigation"][role="group"]`
（`aria-label` 取 `t('sidebar.nav_story_group')`）；按钮
`data-nav-icon="story-overview"` + `data-icon-role="project-dashboard"` + `class="icon-rail-btn"`、
`title`/`aria-label` 取 `t('story.project_overview')`、active 态由 `storyWorkspaceOpen` 驱动。
理由不只是整齐：冻结的 `ui-repair.spec.mjs` 有 **约 10 处**用
`button[data-nav-icon="story-overview"]` 作为**唯一定位符**（:33、:94、:234、:250、:288、:451、:467、:504 …），
并在 :203/:214 断言该组的存在与 `data-surface`；计划 7 把这套 spec 指向新版时，
复用同一批锚点能少改一批断言（计划 2 §4.1 第 6 条的原则）。

**但本切片只补 `story-overview` 这一个按钮**：同组内的 `story-rag`、`story-graph` 等六个
是侧栏面板入口，属 3B（`ui-repair.spec.mjs:201–202` 断言它们可见，那是 legacy 侧的门禁，
不影响本切片，但要进 §10 交给 3B，避免计划 7 时才发现新版缺一整组）。



### 1.5 无对应物

本切片**不新增**未归属条目。全局 12 条（`UNASSIGNED_EXPECTED`）保持逐字不变，`--check` 断言这一点。

---

## 2. 切片内架构

本切片是整套重写里**第一次出现「一个动作触发 N 条并发请求」**，因此它验证的是总设计 §8 认定的
上次失败根源的另一面：不是轮询，而是**取数形状与写后失效的口径**。

### 2.1 十条 query，不聚合

旧版 `loadStoryState()`（`app.js:2557–2600`）用 `Promise.all` 一次拉 10 条（实测逐条为
`project`/`chapters`/`entities`/`relation-types`/`relationships`/`proposals?status=pending`/
`proposals?status=accepted`/`diagnostics`/`commits`/`rules`）。

新版建 **10 个独立 query**，key 一律含 `projectId`：`['story', projectId, <resource>]`，
其中 proposals 两条按 status 分 key。**不得聚合成一个 `storyState` query**，理由不是优雅与否：

- oracle 比的是**请求序列**（总设计 §9.2）。聚合后新版只发 1 条、旧版发 10 条 → 逐位比对必红；
- 聚合等于在 `src/` 里重新引入「一个对象装所有故事事实」，正是总设计 §8 判定的双事实源形态。

`GET` 的并发去重由 react-query 的 key 语义天然承担；旧版另有一个手写 in-flight map
（`app.js:2430–2436`，键为 `${projectId}|${resource}?${query}`），**搬运其语义、不搬运其实现**。

**查询串的顺序是契约的一部分**（Task 1 最容易做错、又最快暴露不了的一条）：
旧版把 `project_id` **拼在最后**——`app.js:2408–2410` 是
`${query ? '&' : '?'}project_id=…`，所以 proposals 实际发出的是
`/api/story/proposals?status=pending&project_id=X`。
gap 清单逐字就是这么写的（`oracle-workspace.spec.mjs:205–207` 的 `withProject` 与 `:233–244` 的 10 条），
而 oracle 的比对**包含查询串**。→ 服务层若用 `new URLSearchParams({ project_id, … })` 拼装，
会发出 `?project_id=X&status=pending`，**单测全绿、到 Task 9 的 oracle 才红**，且失败信息只会指向
「新版多发/少发」。规定：URL 拼装必须照 `storyRequest` 的拼接顺序，并有一条**逐字比较完整 URL**
的单测钉住它（不是只断言「含 project_id」）。

### 2.2 写后重取：与旧版同形，不做精确失效

`loadStoryState()` 的调用点实测 **9 处**：`app.js:1019`、`:2734`、`:5628`、`:5825`、`:6263`、`:6345`、
`:6548`、`:6759`、`:11929`。每个点重取的都是**那一组 10 条**。

本切片规定：每个写动作的失效集合 = 它对应旧版调用点实际重取的集合，逐点在任务报告里写 file:line，
**不得凭直觉改成「只失效受影响的那一条」**。理由与偏离登记见 §8 第 1 条。

### 2.3 CAS 是承重的，且冲突信号是字符串

| 资源 | 字段 | 来源 | file:line |
| --- |---|---|---|
| 章节 | `expected_revision_id` | `chapter.current_revision_id` | `app.js:5860`、`:6191` |
| 实体 | `expected_updated_at` | 编辑稿或 `entity.updated_at` | `app.js:6463`、`:6506`、`:6516` |
| 关系 / facts / threads | `expected_revision_id` | 后端接收 | `backend/main.py:2540`、`:2643` |

冲突判定实测是**错误文案子串匹配**：`(error.message || '').includes('revision conflict')`（`app.js:5867`）
→ `toast(t('story.chapter_revision_conflict'), {type:'warning'})`（`:5868`）。之所以能匹配上，是因为
`storyRequest` 把后端 `detail` 原样变成 `Error.message`（`:2422–2425`），而故事域的 `StoryStateError`
**一律 400 + detail 原文**（`backend/main.py:1088–1090`）。

因此本切片的契约是：service 层抛 `Error(detail)`；UI 层判定 `revision conflict` 后给出
**与旧版同形的处置** —— `app.js:5862–5876` 的实测全文是：成功路径 `.then` 里
`storyChapters = storyChapters.map(item => item.id === updated.id ? updated : item)`（**就地替换那一条，不重取**），
冲突路径 `.catch` 里只 `storyError = error.message || storyLabel('error_sync_chapter')` +
条件 toast，然后 **`throw error` 原样上抛**，`finally` 清 `_storyChapterSyncPromise`。
**旧版不重载故事状态。**
→ 本文早先写的「冲突后必须重载并给作者可恢复提示」是我加的、旧版没有的行为，**作废**：
真按它实现会多发 10 条 GET，oracle 立刻报「新版发出了旧版没有的请求」，
而那正是要防的方向。要加「冲突后拉一次最新状态」得作为**显式偏离**进 §8 并配 oracle 例外用例。

### 2.4 错误语义（后端实测）

- 故事域「未找到 / 不支持 / 冲突 / 需要 confirm」→ **恒 400**；404 只在 handler 手写处，
  而且**挂在哪一手上必须逐条实测，不能类推**（本文早先把 relationship 写成「GET=404」，
  实测 `main.py:2487–2571` 根本没有 GET-by-id 路由，它的 404 挂在 **DELETE**(`:2570`) 上）。
  实测清单：chapter GET `:2224` 404 / entity GET `:2409` 404 而 **PATCH 400** /
  relationship **DELETE** `:2570` 404 / fact GET `:2637` 404 / thread GET `:2700` 404 / commit GET `:2776` 404。
  → 同一资源不同方法码不一样，是本契约的事实；新 UI 的错误呈现必须按资源+方法分别测，不能只测一条。
- 未知 `project_id` → `main.py:932` 抛 `StoryStateError("project not found: X")` → `story_http_error` → **400**
  （`backend/main.py:1088–1090`）。这与计划 2 记录的 `/api/notes` 未知项目「500 + 泛化文案」**不是同一条路**。
  更麻烦的是**同一个条件在不同路由上码不一样**：semantic 那一族有**四处**把 `project not found` 特判掉
  （`main.py:2297`、`:2322`、`:2346`、`:2369`），其中三处抛 **404**（`:2298`、`:2323`、`:2370`），
  `:2346` 那处还把 `chapter not found` 并进来。就绪/错误分支必须按路由分别测，不许写一条通用判定。
- 缺 `project_id` 且前端没有活动项目 → 旧版在**发请求之前**本地抛 `storyLabel('project_required')`
  （`app.js:2405–2407`）。新版必须保持「不发请求」这个性质——它是就绪守卫的可测形式。

### 2.5 有一个 GET 会写库

`GET /api/story/project` 在**省略 `project_id`** 时 `create_if_missing=True`
（`main.py:1256`），实测走到 `story_state.py` 的 `get_project()` 里执行
`INSERT INTO projects … ON CONFLICT(id) DO NOTHING`，**并且随后还会 `_ensure_agent_profile(...)`
为该隐式项目建一个子 Agent 行**——一条「读」接口造成两笔写。

所以本切片规定：所有故事 query 必须 `enabled: Boolean(projectId)`。否则本切片会把
「读一个项目」变成「创建项目 + 建 Agent 档案」。这条写进 §7 验收，并要有判别性测试
（摘掉守卫必须红）。

### 2.6 generation 令牌与项目切换

切项目 = 10 条 query 的 key 整体换 `projectId`，旧 key 的结果不得再落地（总设计 §8.5 硬纪律 3）。
沿用计划 2 的 `ProjectGate` / `storyProjectId`（`localStorage` 键名逐字保留）与 `resetStoryProjectState`
（`app.js:1568`）的对应物：**重置集合要逐字段抄**，因为它同时清 agent 会话与文档状态。

### 2.7 滚动定位（本切片最难的一条）

`updateStoryWorkspaceActiveSection(container)`（`app.js:1536–1552`）按容器滚动位置决定
`#story-overview-nav` 哪个 item 高亮，被测段是**固定的 7 个 id**，且有一条刻意规则：
**`story-story-control` 命中时记为 `story-canon-boundary`**（源码注释写明：Story Commit 通过正典边界动作
到达，不加第 7 个导航项）。它依赖 `workspaceSectionAtScroll` 的 DOM 测量。

本切片要求：① 7 个 id 与顺序逐字搬运（DOM 契约，计划 7 的断言与冻结的
`ui-repair.spec.mjs:481` 都在读它）；② 归并规则单独一条测试，**且必须是有判别力的**——
把 `story-canon-boundary` 换成 `story-story-control` 时要红；③ 用 `IntersectionObserver` 替代
scroll 事件不属本切片（那是行为改变）。计划 2 收口 §9 记过这条用例在全量运行里会抖
（单独 6 次挂 1 次），本切片交付后必须复测它是否仍是那 1/6，并把结论写进收口记录。

**归并规则其实有两份**（Task 2 分片实测发现，控制器复核确认，`app.js:1493–1495`）：
除了上面这个由 **滚动事件**驱动的 `updateStoryWorkspaceActiveSection`，
**点击导航项**走的 `scrollStoryWorkspaceTo`(`:1487–1497`) 里也各自写了一份
同样的 `sectionId === 'story-story-control' ? 'story-canon-boundary' : sectionId`，
并且带自己的注释（"keep the parent navigation item active while the disclosure is opened"）。
两个方向是两条独立代码路径：**只搬一份，BC-0125 就只覆盖一半**
（滚动时高亮对、点导航时高亮错，而且没有任何断言会红）。
所以 `story-scroll-spy.ts` 必须同时搬这两个函数，测试必须**双向各一条**。
本条同时是 §4.1 搬运清单的一处遗漏，已就地补上。

### 2.8 命名陷阱

`#story-settings-section`（5645）里装的是**实体列表**，与「设置」无关。它是被冻结断言锁住的 DOM 契约，
必须照抄 id；组件文件名却要用真实语义（`StoryEntitiesSection.tsx`）。这一处混淆正好是
总设计 §5.1 判定 `react/` 归档删除时所担心的那种。

### 2.9 挂载与布局（Task 3 的前提，实测）

`#story-workspace`(5379) 的 DOM 位置是 `<main id="app-main">`(5375) 的**直接子元素**，
class 为 `story-workspace-shell absolute inset-0 z-40 …`，开关是 `storyWorkspaceOpen`
（`app.js:547` 定义、`:3151` 打开、`:4655` 关闭）。但它**不只是一个盖在内容上的浮层**：
打开时 `#app-main` 会同时挂上 `story-workspace-layout`，而 `index.html:1917–1943` 有 **5 条规则**
改变整个壳层：

| 规则 | 效果 |
| --- | --- |
| `> .mobile-sidebar` | `flex/width/min/max` 全部钉到 `var(--layout-icon-rail, 44px)`，`order: 1` |
| `> .mobile-sidebar > .sidebar-panel` | 宽度归 0、`opacity: 0`、`pointer-events: none`、去右边框 |
| `> .resize-handle` | `display: none` |
| `> #main-content-area` | **`display: none`**（文档区/首页网格被让位，不是被盖住） |
| `> #story-workspace` | 工作区自身的定位规则 |

对本切片的三个结论：

1. **新版今天完全没有这套行为**（`grep -rn "story-workspace-layout" src/` 与
   `browser-tests/*.mjs` 均 0 命中——它**不是**被冻结断言锁住的契约）。
   所以 Task 3 不能只渲染一个 `absolute` 浮层就交差：壳层必须**真的**把侧栏收到 rail 宽、
   把文档区让位，否则「打开故事工作台」在新版是盖半张屏幕、在旧版是换一种布局，人眼与截图都会分叉。
2. **实现方式受计划 2 §4.1 第 11 条约束**（不新增 CSS 文件、样式走 Tailwind utility）→
   用 `storyWorkspaceOpen` 驱动的**条件类名/条件结构**实现这五条规则的效果，
   **不要**把 `story-workspace-layout` 这个类名照抄进新版却不写任何对应规则——
   一个没有规则的类是假契约，比不带它更容易误导计划 7。
3. **`display: none` 是「保留 DOM 的隐藏」，不是卸载**：被让位的首页网格/文档区的组件仍然挂载着，
   因此它们的滚动位置、query 订阅、文档会话草稿都还在。新版若改成卸载重挂，就会与
   台账第 25 条同一族（该条已经为「未就绪分支卸载 vs 旧版 `x-show`」记过一次偏离）。
   本切片规定：**保持挂载 + 隐藏**；确有理由要改成卸载的，必须在 §8 偏离清单里具名登记，
   并说明「草稿、滚动位置、query 订阅」三件事各自怎么补。

相关状态字段与旧版逐字对齐：`storyWorkspaceOpen`(:547)、`storyWorkspaceView`
（`project-setup` / overview / `delivery` / `tools` 四态，见 §1.1 的 `x-show` 条件）、
`storyWorkspaceActiveSection`(§2.7)、`storyHistoryOpen`(:5753 的 `<details :open>`)。



### 2.10 `react/` 岛的所有权冲突（不解决，登记）

冻结的 `frontend/react/ownership-contract.mjs` 的 `VISIBLE_SURFACES` 里，**与本切片重叠的四个表面
全部声明为 `owner: "react"`**：`story-workspace-chrome`(:64)、`story-project-setup`(:72)、
`story-chapters`(:88)、`story-content`(:124)（`task-dock`:56 也是 react，但它归 3B；
`story-context-rail`:132 与 `workspace-shell`:96 反而是 `legacy`）。
`react/services/story-service.ts`（308 行）覆盖大部分故事端点，但**全文件 `grep proposals` 0 命中**——
审阅面它没做。

本切片**不进岛、不改岛**（总设计 §5.1 判它归档删除，计划 7 执行），沿用计划 2 §4.1 第 14 条的裁定：
oracle 的旧版一侧 abort `agent-react.js` 跑纯 Alpine。但必须写清一件事：
**岛与本切片同时渲染同一片故事表面**，因此计划 7 之前任何「新旧并存」的人工检查都必须说明看的是哪个运行时；
这条进 §8 偏离清单第 5 条。

---

## 3. `BI-` 覆盖声明（本切片）

| 覆盖层 | 内容 |
| --- | --- |
| `BI-` | `plan-3a-story-state` 260 条 = §1.1 的 10 段（`slice-map.mjs` 第 13 项，区间 `[5379,5845]`） |
| oracle | 新增 `frontend/browser-tests/oracle-story.spec.mjs`（`next` project only），用例集合见 §5.2；每条两侧 `trace.length > 0` |
| 未迁移清单 | 缩短：`STORY_DOMAIN` 10 条 × 2 token = **20 条**由本切片关闭（§5.2） |
| 契约 | `behavior-contracts.md` 只增：从 `BC-0123` 起，至少五条 —— CAS 冲突、`GET /story/project` 的写副作用、scroll-spy 归并规则（**两个方向**）、`#story-settings-section` 的真实语义、实体证据字段不影响噪音判定（§4.3 的死逻辑） |
| 台账 | `behavior-coverage.md` 追加 `plan-3a-story-state` 一行（状态在收口时置「已验收」） |

---

## 4. 领域搬运与缺陷处置

### 4.1 搬运清单（`app.js` → `src/domain/`，只搬运不重构）

| 符号 | file:line | 去向 |
| --- | --- | --- |
| `storyKindLabel` | `app.js:1701` | `domain/story-labels.ts` |
| `storyDiagnosticLabel` | `:2356` | 同上 |
| `storyRelationshipMeta` | `:2374` | 同上 |
| `mergeStoryProposals` | `:2545–2555` | `domain/story-proposals.ts` |
| `storyCommitDiffSummary` | `:6271` | `domain/story-commits.ts` |
| `storyEntityIsImportNoise` / `…DisplayScore` / `…DisplayStats` | `:6394` / `:6408` / `:6417` | `domain/story-entities.ts` |
| `workspaceSectionAtScroll` | `:1499–1521` | `domain/story-scroll-spy.ts` |
| `updateStoryWorkspaceActiveSection` | `:1536–1551`（原写 1552，实测末行是 `},`、1552 为空行） | 同上 |
| `scrollStoryWorkspaceTo` | `:1487–1497` | 同上。**本表原先漏了它**：它带第二份归并规则，见 §2.7 |
| `storyRelationStatusLabel` / `storyVisibilityLabel` / `storyConfidenceLabel` | `:2318–2321` / `:2323–2326` / `:2333–2336` | `story-labels.ts`。`storyRelationshipMeta` 的**依赖闭包**，不一起搬就取不到标签。注意 `storyVisibilityLabel` 用 `replace('-','_')`（只换第一个）而近邻的 `storySourceLabel`(`:2328–2331`) 用 `replaceAll` —— **照抄，不许顺手统一** |
| `storyDiagnosticSeverityLabel` | `:2361–2365` | `story-labels.ts`。**本表原先漏了它，且它不在任何依赖闭包里**：它被 `index.html:5735`（Task 8 的 diagnostics 区间内）直接 `x-text` 调用 → 闭包推不出来，只有拿区间去 grep 才看得见（更正第 27 条）。同口径实测确认 `storyDiagnosticMessage`(`:2367–2372`) 与 `storySourceLabel` 在本切片区间内 **0 次引用** → 不搬 |
| `storyEntityHasEvidence` / `storyEntityDisplayKey` | `:6386–6392` / `:6404–6406` | `story-entities.ts`（同样是依赖闭包；前者见 §4.3 的缺陷条） |
| `storyLabel` | `:1555–1557` | **不搬**：就是 `t('story.'+key)`，由调用方注入翻译 |
| `storyProjectReady` | `:1559–1566` | 归 store 选择器，不是 domain |

**domain 层的一条既有约定，本切片必须保持**（实测：`grep -rn 'from "@app/i18n"' src/domain/` 零命中，
`src/domain/*.ts` 的非测试文件只 import domain 内部）：**domain 不 import i18n、不 import store、
不 import service**。因此 `story-labels.ts` 的形态是**注入**
`translate(key, params?)`，由组件侧传真实的 `t`。这不是洁癖——它同时让「缺 key 的回退形态」
在单测里可控（§4.3 第 2 条），否则 domain 单测会被迫加载词表。

`*Label` 那批（总设计 §6.1 说约 60 个）本切片**只搬故事域实际用到的**，其余留给各自切片；
「实际用到」的**机械判据**按更正第 27 条定死，不靠读调用图：
`awk 'NR>=5379 && NR<=5845 && index($0,"<符号>"){c++} END{print c+0}' frontend/index.html` 非零 ⇒ 必搬；
再加上「被搬进符号的调用闭包」这一档（两档取并集）。搬运时连 `t('story.' + key)` 的回退口径一起搬
（`src/i18n/index.ts` 的 `t()` 实测是**三档**：当前 locale → `en-US` fallback → 才露 key）。

### 4.2 消除（架构层面失效，不搬）

- `_storyGetInFlight` 手写去重 map（→ query key 语义）；
- `storyWorkflow` 这个装交付态的大对象（→ 各自 query + mutation 局部态）；
- `resetStoryProjectState` 的逐字段手工重置（→ 按 key 前缀失效 + store `reset`，但**字段集合要照抄**）。
- **`loadStoryRules` 这条「绕过总取数的单点重取」不搬**（`app.js:2601–2622`，Task 1 评审 lane 点名）：
  它是 `/api/story/rules` 的**第二个**入口（第一个在 `loadStoryState` 的 `Promise.all` 里），
  调用点实测 **3 处**且全在本切片外——`:2631`（`refreshStoryAuthorDocuments`，与 `loadNotes({silent:true})`
  一起 `Promise.allSettled`）、`:2956`（`ensureStoryEntry` 之后）、`:11935`（笔记写入且 `syncStoryRules`）。
  **`index.html` 对 `loadStoryRules` 零引用** → 本切片的规则面板**没有任何用户可触发的重新加载**，
  它只在上述三条流程里更新。新版因此不引入「rules 局部 loading」，改为这三条流程落地时
  对 rules query 做按 key 失效；`storyRuleLoading` 还反向门禁了 `:2908`/`:2919` 两处笔记保存路径（归计划 6）。
  这条不是本切片的实现项，是**跨计划失效契约**：Task 1 已经把 rules 的 query key 交出去了，
  后续计划必须从那个 key 失效，而不是再造一条第二条取数通道。

### 4.3 缺陷处置

实施中发现的旧版缺陷**一律不悄悄修**：要么与旧版同形并登记，要么显式偏离 + oracle 例外用例
（计划 2 的 D1 是模板）。发现的每一条进「执行期更正」。

**开工前已实测到的一条（会直接咬到本切片的验收）**：词条在 12 个 locale 之间**并不齐平**。
按 `zh-CN.json` 的键集为基准逐文件对比：

| 事实 | 数字 |
| --- | --- |
| `zh-CN` 有、**`en-US` 没有**的键 | **6 个**，且**全部是故事域的**：`story.chapters_count`、`story.chapter_path_required`、`story.chapter_bound`、`story.error_bind_chapter`、`story.error_sync_chapter`、**`story.chapter_revision_conflict`** |
| `en-US` 有、`zh-CN` 没有的键 | 0 |
| 其余 10 个 locale（de/en-GB/es/fr/hu/it/ja/pl/ru/sl）相对 `zh-CN` | 各缺 **960** 个键（基本是未翻译的骨架） |

最后一条 `story.chapter_revision_conflict` 正是 §2.3 的 CAS 冲突 toast 用的键
（`app.js:5868`）。也就是说**英文界面下这条冲突提示今天就渲染成缺 key 的回退形态**。
本切片的规定：

1. **不得为了「英文看起来正常」而新增 locale key**——那是一处行为改变，且要动 12 个文件；
   旧版怎么回退，新版就怎么回退（与计划 2 台账第 32 条「两个 key 在两个 locale 都不存在」同一口径）。
2. 冲突提示的测试必须**钉住回退形态本身**（缺 key 时呈现什么就断言什么），
   不能断言一句手抄的英文句子——计划 2 §5.1 记过这个坑（单测读不到仓根 `locales/`，
   词条是手抄同步的，挡得住占位符名被改，挡不住文案被默默改写）。
   **回退是三档，不是一档**（实测 `src/i18n/index.ts:27–33`）：
   当前 locale 查不到 → 回落 **en-US** → 还查不到才返回 **key 本身**。
   所以「回退形态」要按 key 落在哪一档分别断言：上面那 6 个故事键在 en-US 也缺，
   对任何 locale 都会露出字面 key；而 de/ja 等 960 个键只是**露英文**，
   断言成字面 key 就是错的。写测试前先确定这个 key 到底缺在哪一层。
3. 这 6 个键逐条进覆盖台账的「未覆盖条目」，归属写清「旧版同样缺 key，非本切片回归」。

**另：实测到一处旧版死逻辑（Task 2 分片发现，控制器复核），按 §4.3 的纪律「与旧版同形并登记」**

`app.js:6394–6402` 的 `storyEntityIsImportNoise` 里，`if (this.storyEntityHasEvidence(entity)) return false;`
(`:6400`) 与它的 fallthrough `return false;`(`:6401`) **返回值相同**；而 `storyEntityHasEvidence`
(`:6386–6392`) 全仓**只有这一个调用点**。所以它对结果**没有任何影响**：
一篇名叫 `ab` 的实体哪怕带着完整 summary、别名、规则来源，仍然被判成导入噪音
（`isLowerAsciiToken` 的 `return true` 在 `:6399` 就先发生了）。

处置：**照搬，不悄悄修**。要有判别性测试钉住这个形态 ——
`isImportNoise({name:'ab', summary:'有证据'}) === true`，
把它「修好」（改成 `return !hasEvidence` 之类）时这条必须红。
列为新契约候选（`BC-0123` 起的编号段里给一条否定契约：不得让证据字段影响噪音判定，
除非所有者显式授权改变这个行为）。**§4.1 与计划 2 都没有预见到这一条。**

---

## 5. 三项硬要求在本切片的落点

### 5.1 覆盖机制

机制已由计划 2 建成（`slice-map.mjs` + 生成器「切片」列 + `--check`，且 `check:slice-map`
接在 `gate:app:fonts-free` 里自我强制）。本切片只做两件事：把 `plan-3a-story-state` 的台账行写全；
**不得**为了让 `--check` 绿而调整 `expected`——区间是 2026-09-20 重切时定稿的，动了就是改基线。

### 5.2 oracle 汇合机制

新增 `oracle-story.spec.mjs`，沿用计划 2 的同一 spec 内双 `browser.newContext` 汇合、
`diffTracesOrdered` 逐位比对、比对含查询串。**归一化规则不得新增**（第 3 条即停止条件）。

**文件命名是承重的**（实测 `playwright.config.mjs`）：legacy project 的 `testIgnore` 是
`["**/runtime/**", "**/next-*.spec.mjs", "**/oracle-*.spec.mjs", "**/helpers/**"]`(:52)，
next project 的 `testMatch` 是 `["**/next-*.spec.mjs", "**/oracle-*.spec.mjs", "**/helpers/*.test.mjs"]`(:68)。
两边都是 **glob**，所以新 oracle spec 会被 next 自动收集、被 legacy 自动排除，
**Task 9 不需要改 `playwright.config.mjs`**。
（顺带更正一处会误导人的说法：计划 2 的冻结条款原文是
「…、`frontend/playwright.config.mjs` **之外**的旧版构建入口」，那个 config **不在**冻结集合里，
本重写期间它自己就有两次提交（`ade20c7`、`67b681a`，正是加这两个 project 规则的那两次）。
改它是允许的，只是本切片用不着。）
但前提是实现者按 `oracle-*.spec.mjs` 命名：写成 `story-oracle.spec.mjs` 就会被 legacy 收进去，
两条腿同时打 4173、产出两条相同 trace 与一个空 diff——那正是计划 2 在 :61-62 的注释里
专门警告过的「空对空假通过」。收口记录的 §3 要把这条作为一个显式核对项列出。

用例集合（每条都要具名，且必须真的两侧汇合）：

1. 打开一个已有故事项目 → 10 条并发取数的**序列**两侧一致；
2. 新建章节 → `POST chapters` 后旧版重取的那一组，新版失效集合相同；
3. ~~改章节状态/标题（带 `expected_revision_id`）→ 两侧 body 的 CAS 字段都在~~ —— **本条按事实做不到，已作废**，
   原因见下面「oracle 看得见什么」。**能做的替代用例**：删除实体（`confirm:true` 在 URL 之外的 body 里，
   两侧同样看不到 body，但**请求条数与顺序**可比）与实体保存的
   「一次编辑 → 一条 PATCH + 一组重取」序列。

**oracle 看得见什么（实测，决定了 CAS 的可验证边界）**：
`browser-tests/helpers/request-trace.mjs:48` 只 `trace.push({method, path})`——
**不记 body**。所以「两侧都带了 `expected_revision_id`」这类断言**在 oracle 层不可表达**；
而要让它能表达，就得改 trace 的条目形状，那会波及现存 13 条 oracle 用例与
`request-trace.test.mjs` 的 16 条自测（那是计划 2 钉住的对照工具）。
→ 裁定：**不改 trace 形状**。CAS 的正确性由**服务层单测 + mutation 单测**钉
（Task 1 的 `story-service.test.ts` 已经在断言完整 URL 与方法），
oracle 只保证「请求序列一致」。这条与 §5.3 的**具名缺口**并列登记：
**CAS 字段与 `confirm:true` 在 oracle 层零覆盖**，关闭判据 = 计划 7 之后若引入 body 比对的
独立机制（不能借缩短清单之便）。
4. 实体改名（带 `expected_updated_at`）；
5. 删除实体 → `confirm:true`；
6. 新建关系 / 删除关系；
7. 接受一条 proposal（`PATCH proposals/{id}`，只有 `direct_*` kind 才落 canon，`main.py:2828–2840`）；
8. 驳回一条 proposal（不落 canon）；
9. 生成 commit（`POST commits`）；
10. 查看 diff（`GET commits/{id}/diff`）；
11. 恢复 commit（`POST commits/{id}/restore`——**后端不要求 confirm**，是既有事实，登记不改）；
12. 刷新诊断（`GET diagnostics`，现算无持久化）；
13. 预览交付（`GET deliveries/preview?format=`）与创建交付（`POST deliveries`）；
14. **冲突用例**：制造 revision conflict（两个上下文对同一章节先后写）→ 两侧都必须是 400 + 同一 detail，
    且新版不得把它读成 409 或静默重试。

**gap 清单缩短 20 条**：`STORY_DOMAIN` 的 10 个模式 × `{PROJECT}` 与切换目标 id 两个 token
（`oracle-workspace.spec.mjs:221–282`）。缩短是「只允许缩短」的正常路径，但**逐条**要有关闭判据已被满足的证据；
`GET /api/templates`、`/api/tags`、`/api/shared-notes`、entityPicker 那 8 条**不属于本切片**，留原样。

### 5.3 基线可复现机制

沿用 `verify:legacy-baseline`。三条本切片专属纪律：

1. 判定口径不得放宽（计划 2 §9 第 7 条已把「不要去拓宽已知签名表」交下来，`ui-repair.spec.mjs:481`
   单独跑 6 次挂 1 次那条竞态就是它的对象；本切片若让 §2.7 的表面发生变化，必须复测该用例并如实报数）；
2. 基线必须在**四档 locale**（不设 / `C.UTF-8` / `C` / `zh_CN.UTF-8`）下各跑一次全量单测——
   这是计划 2 收口第二轮学到的教训（`gate:app` 曾只在中文 locale 下绿）；
3. 任何新增断言不得使用中文排序键（台账第 20 条 + 计划 2 §4.4 第 16 条）。

---

## 6. 任务切分（9 个 Task）

| # | 任务 | 主要产出 | 依赖 |
| --- | --- | --- | --- |
| 1 | 故事域的取数形状与 store 骨架 | `services/story-service.ts`（10 条 + `storyRequest` 语义搬运）、`query keys`、`story-store`、就绪守卫与「不发请求」测试 | — |
| 2 | domain 搬运 | §4.1 全部符号 + 单测（含 scroll-spy 归并规则的判别测试） | 1 |
| 3 | 工作区外壳与 header | `#story-workspace` 容器、header、三个入口的「渲染但不可达」处置 | 1 |
| 4 | overview 导航 + hero + summary | `StoryOverviewNav`、滚动定位接线、i18n | 2,3 |
| 5 | 章节段（99 条，本切片最大单体） | 列表/创建/编辑/CAS 冲突呈现/写后失效集合 | 1,2 |
| 6 | 实体段（21 条） | 列表、编辑稿、`expected_updated_at`、删除 confirm | 1,2 |
| 7 | 关系段（12 条） | 列表、创建、删除 | 1,2 |
| 8 | 正典边界 / 确定性检查 / 故事控制 / 历史（36 条） | diagnostics、canon-boundary、commits 的 diff 与 restore | 1,2 |
| 9 | 交付段（35 条）+ oracle spec + 台账与收口 | `oracle-story.spec.mjs`、gap 缩短 20 条、覆盖台账行 | 1–8 |

Task 5–8 各自带「写后失效集合逐点照抄」的证据要求（§2.2）。每个 Task 一步提交，
最后一步是提交；`.superpowers/sdd/` 永不入库。

### 6.1 任务 × `BI-` 区间分配表（可机械核对）

Task 1、2 是基础设施（服务层 / domain 搬运），**不认领 `BI-` 行**；其余七个 Task 各认领一段物理区间：

| Task | 区间 | 条数 |
| --- | --- | --- |
| 3 | 5379–5417 | 14 |
| —（计划 2 已交付） | 5418–5444 | 那 18 条归 `plan-2-workspace`，不记在本切片名下 |
| 4 | 5446–5497 | 43 |
| 5 | 5498–5644 | 99 |
| 6 | 5645–5679 | 21 |
| 7 | 5680–5708 | 12 |
| 8 | 5709–5779 | 36 |
| 9 | 5780–5845 | 35 |

**14+43+99+21+12+36+35 = 260**，与 `--check` 的 `plan-3a-story-state` 全等。
三件事是**按生成物的行号列机器跑出来的**，不是心算：
① 没有任何一条 `plan-3a-story-state` 的 `BI-` 行落在上表所有区间之外（孤儿 0）；
② 5445 行上没有 `BI-` 条目，所以 5444/5446 之间的缺口是标签行、不是漏了一段；
③ 5418–5444 上属于本切片的行数为 **0**（那 18 条确实归计划 2）。

用途：每个 Task 的「逐条对照」分母由这张表给定。
**实现者不得认领自己区间之外的行，也不得把自己区间内的行默默算成已覆盖**——
后者正是计划 2 Fix pass 1 为 wordmark 那 6 行纠正过的错误类别（把「归属」当成「已覆盖」）。

---

## 7. 验收

1. `gate:app` 与 `gate:app:fonts-free` 退出码 0，且**四档 locale 各一次**同为 0；
2. `npm --prefix frontend test` 仍 **44 / 0**，构成 6+16+22 不变（本切片不得新增 `scripts/*.test.mjs`）；
3. `check:slice-map`：`plan-3a-story-state` 恰好 260、总条数仍 2187 / 2255、未归属仍 12 且逐字相同；
4. `oracle-story.spec.mjs` 全绿，每条两侧 `trace.length > 0`，14 条用例覆盖 §5.2；
5. gap 清单**恰好缩短 20 条**且没有一条是被改宽判定缩掉的；
6. `verify:legacy-baseline` 判定通过，收口记录抄**全部 attempt**（含失败的），不只抄绿的那次；
7. `GET /story/project` 的写副作用有判别性测试（去掉 `enabled` 守卫时必须红）；
8. CAS 冲突在两侧都是 400 + 同一 detail，新版的恢复路径有测试，且**没有** 409 分支；
9. 冻结核对：`git log c5d4364..HEAD -- frontend/app.js frontend/index.html frontend/react/ frontend/editor-document.js frontend/story-language-service.js` 空输出；
   `git status --short` 空输出；
10. `PYDANTIC_AI_NO_BANNER=1 .venv/bin/python -m pytest -q` 与计划 2 基线一致（**354 passed**；
    若不等，必须先解释是哪条后端测试受影响，而后端本切片零改动）。

---

## 8. 有意偏离清单（候选，实施中只增不减）

| # | 偏离 | 理由 |
| --- | --- | --- |
| 1 | 写后**整组重取**而非精确失效 | 计划 2 偏离 4 的方向相反。这里 oracle 逐位比对的是请求序列，精确失效会让新版少发 N−1 条 → 必红。计划 7 切换、oracle 退役后再优化 |
| 2 | 不聚合 10 条 query | 同 1 的理由 + 不重新制造单一事实对象 |
| 3 | 保留 `#story-settings-section` 这个误导性 id | DOM 契约已被冻结断言锁住；改名的代价在计划 7 |
| 4 | 不实现 confirm 之外的写保护（restore commit 无 confirm） | 后端事实，前端不凭空加确认门（计划 2 的「不造 CAS」同族） |
| 5 | 与 `react/` 岛同时存在两套故事表面 | 岛按计划 7 才删；本切片不碰它，但每次人工检查必须注明看的哪个运行时（§2.10） |
| 6 | 中文文案排序不参与本切片任何断言 | 计划 2 §4.4 第 16 条 |

---

## 9. 本切片对计划 2 移交项的处置

| 计划 2 §9/§10 | 处置 |
| --- | --- |
| §9.1 未迁移清单 26 条 | 本切片关闭其中 20 条（§5.2）；`templates` 2 条已属计划 2，`tags`/`shared-notes` 4 条归计划 4 |
| §9.3 `document.title` | 仍不处理，归计划 7（本切片新增导航路径不多，不扩大缺口） |
| §9.4 台账第 30 条（`startsWith("/api/notes")` 诊断指向） | **先修这条再动清单**——计划 2 明写「建议先改再动清单」，本切片正是「动清单」的那一次 |
| §9.5 台账 31/33（删除项目就地移除、`patchProjectsCache` 窗口） | 本切片打开故事项目会读 `storyProjects`，与项目列表共用面 → 一并处理 |
| §9.6 / §10 累计 Minor | 最终全分支评审的输入，见 `.superpowers/sdd/plan-2-minor-rollup.md` |
| §9.7 legacy 抖动清单 | 处置见 §5.3 第 1 条；不得拓宽签名表 |
| 计划 2 §4.1 第 5 条把一条旁路请求写成 `/api/story/state` | **该路由不存在**（`grep backend/*.py` 0 命中；旧版是 10 条拼出来的，`app.js:2557–2600`）。已随本设计一并更正那一行，并注明更正日期 |

---

## 10. 风险

1. **Task 5 体量**（章节段 99 条，本切片最大单体，且带 CAS）：实现者最容易在这里把「失效集合」写成随手 invalidate。
   约束：该 Task 的 brief 必须内嵌 §2.2 的调用点清单，报告必须逐点给 file:line。
2. **滚动定位与一条已知会抖的冻结用例同源**（§2.7）。若本切片让它从 1/6 变 2/6，就是回归，不能用「环境性」吸收。
3. **`react/` 岛**仍在旧版页面里跑，任何"人眼看新版"的检查都可能看错运行时（§2.10）。
4. **交付段（35 条）的后端路由有 6 条、旧版只用 3 条**（`main.py:2106/2114/2122/2134/2142/**2150**` vs
   `app.js:4621`、`:4630`、`:4642`；本文与主计划原先都写「5 条」，`grep` 复核后是 6 条——
   多出来的是 `GET /story/deliveries/{artifact_id}/download`，Tasks 8–9 分片指认它是 `index.html:5837`
   那个 `<a>` 的目标，**Task 9 开工前自己核一次 href** 再决定要不要搬）。
   oracle 会把「新版多发」判成偏离 → 只搬运旧版真正用到的三条。
   顺带：Task 1 落在 `story-service.ts` 里的注释把「后端另有几条未被旧版使用」写成 2，按 6 条口径应是 3。
5. **`project not found` 是 400 不是 404**：就绪/错误分支若按 404 写就会漏判。
6. 10 条并发 × 9 个重取点，若照抄不仔细最容易造成**请求放大**（每次写 10 条），
   这也是计划 7 之后要还的债——本切片如实记账，不提前还。
7. **可达性与入口归属**（开工前实测，见 §1.4）：打开故事工作区的 9 个触发点**全在本切片之外**，
   本切片只能借计划 2 已交付的 icon rail 补 `story-overview` 那一个按钮。
   两件事要如实记账：**①** 台账未覆盖条目 2（「icon rail 的故事/设置/Agent 入口」）里
   **只有 `story-overview` 由本切片关闭**，同组的六个侧栏面板入口仍归 3B、设置/Agent 入口仍归 4/5 →
   Task 9 更新台账时必须**逐条拆开写**，不能把整条 2 划成已关闭（那正是计划 2 Fix pass 1
   为 wordmark 那 6 行纠正过的同类错误：把「归属」当成「已覆盖」）；
   **②** `ui-repair.spec.mjs:201–202` 断言 `story-rag`/`story-graph` 可见，那是 legacy 侧门禁，
   本切片不影响，但计划 7 把它们指向新版时会红在 3B 的缺口上 → 现在就把话传给 3B。

---

## 11. 挂起（不在本切片决策）

- 图谱与 vis-network 复用 → 计划 3B（所有者 2026-09-20 裁定：进 3B，复用 vendored，`vendor_lock.json:64`）。
- jobs / RAG / 备份 / 数据 / 统一图谱入口 → 计划 4（`BI-` 154 条已随重切过户）。
- Agent 抽屉与 proposals 上的 agent 动作标签（`agentProposalIsCanonMutation` 等，`app.js:3454/3463`）→ 计划 5。
- 语义分析（`refreshStorySemantics` 依赖 `noteContent` 与 `#note-editor`，`app.js:6100/6144`）→ 计划 6。
- `/api/story/graph` 与 `/api/graph` 两条取数口径的分歧（旧版走后者，`app.js:5162–5172`）→ 计划 3B 决。

---

## 执行期更正

（实施与评审期间发现的、与本文不一致的事实按时间追加到这里，写明 file:line 与更正是谁做的。）

### 2026-09-20 · Task 1 lane + 三条分片 lane 的发现（控制器逐条复核后采纳）

| # | 更正 | 发现者 / 控制器复核方式 |
| --- | --- | --- |
| 1 | §4.1 区间末行 `1552` → **`1551`**；并漏了 **`scrollStoryWorkspaceTo`(`app.js:1487–1497`)**，里面有第二份归并规则 → 已补 §4.1/§2.7，BC-0125 改双向 | Tasks 2–4 分片；`sed` |
| 2 | §4.1 漏了依赖闭包：`storyRelationStatusLabel:2318`、`storyVisibilityLabel:2323`、`storyConfidenceLabel:2333`、`storyEntityHasEvidence:6386`、`storyEntityDisplayKey:6404`、**`storyDiagnosticSeverityLabel:2361–2365`**（Task 8 的 `index.html:5735` 要它；它自带 `value === key ? severity : value` 的回退口径，正是 G9 的样板） | Tasks 2–4 / 8–9 分片；`grep` |
| 3 | §4.3 记下一处旧版**死逻辑**（`:6400`/`:6401` 双 `return false`）→ 新立 `BC-0127` | Tasks 2–4 分片；读函数体 |
| 4 | §1.4 处置口径**写反了**（我写「渲染+反馈」，计划 2 §1.4/§7-7 裁定是「不渲染禁用态占位，死按钮比缺席更糟」）→ 作废并改写，附三条推论 | Tasks 2–4 分片；比对原文 |
| 5 | §1.1 三段标注错位：**实体编辑表单**在 `index.html:5614`（物理落在章节段内）；**关系创建表单**在 `:6704`（属 3B），3A 关系段只有 DELETE + 聚焦创建器；`insertStoryLink`(`:5671`) 指向编辑器 → 计划 6 | Tasks 6–7 分片；`sed` + `@click` 分布 |
| 6 | §2.4 把 relationship 的 404 记成 GET → 实测无 GET-by-id，404 在 DELETE(`main.py:2570`)；已列全逐路由位置 | Tasks 6–7 分片；`grep` |
| 7 | §5.2 的「两侧 body 的 CAS 字段都在」**不可表达**：`request-trace.mjs:48` 只记 `{method, path}`。裁定：**不改 trace 形状**（会波及 13 条 oracle 用例 + 16 条自测），CAS 由服务层/mutation 单测钉，oracle 侧登记**具名缺口** | Tasks 8–9 分片；读收集器 |
| 8 | §2.3 章节 CAS：旧版**从不 PATCH 标题/状态**，唯一 PATCH 是 `syncCurrentStoryChapter`(`:5853–5861`，body 仅 `content`+`expected_revision_id`，且要求 `currentNote`) → 章节冲突用例前置是编辑器（计划 6），冲突用例改走**实体** | Task 1 lane F8；读函数体 |
| 9 | 主计划文件两个路径是错的：`src/services/query-client.ts` 不存在（真实 `src/app/query-client.ts`），key 工厂在 `src/state/query-keys.ts`（Task 1 实际提交含它，原 `git add` 清单漏 → 照抄会不自洽） | Task 1 lane F1/F5；`ls` |
| 10 | `storyProjectId` 不是 ui-store 字段，而是 `src/features/workspace/hooks.ts:19` 的 `STORED_PROJECT_KEY` 常量 → §2.6 措辞收紧（键名逐字保留不变） | Task 1 lane F3；`grep` |
| 11 | G4 的判别观测**不能只数 fetch 次数**（还有第二道就绪守卫）→ 必须数**服务层方法调用次数**（实测红：`expected 10 to be +0`） | Task 1 lane F7 |
| 12 | §4.2「消除」与 Task 1 Step 1 第 6 条（搬手写 in-flight map）**自相矛盾** → 以 §4.2 为准，不搬 map，去重在 query 层证（两个订阅者 = 1 条请求） | Task 1 lane F4 |
| 13 | **`story-service.ts` 横跨 Task 5/6/7/8/9** → 「lane 按文件互斥」对实施阶段不成立：Tasks 5–8 **串行派发**，并行只留给互不重叠的表面 | Task 1 lane F10 |
| 14 | 基线提交号在 constraints.md(`27044e9`) 与本文件抬头(`c5d4364`) 不一致 → 派发时一律现取 `git rev-parse --short HEAD`，两份文件的抬头由控制器在合并时刷新 | Tasks 8–9 分片 |

**给 Task 2–9 实现者的共同要求**：以上每一条都改了判据或可达性。brief 必须带上对应条目；
若你的任务里还引用了被划掉的说法（例如「两侧 body 的 CAS 字段」），**先按本节改再开工**，不要将错就错。

### 覆盖认领的规则（因第 5 条而补）

**所有权 ≠ 物理区间**。§6.1 的区间表只是**分母与上界**：实体编辑表单的行落在章节段里、
关系创建表单落在 3B 里。所以每个 Task 的认领以 **`BI-` id 清单**为准 —— brief 点名它拥有哪些 id，
收口时脚本校验三条：**① 七个 Task 的并集 = 本切片 260 条；② 两两不相交；
③ 每条要么已实现、要么在台账里有一条带归属的未覆盖登记**。Task 9 必须真跑一次并把结果抄进收口记录。

这条规则已经落成脚本，不再靠人记得：`frontend/scripts/check-coverage-claims.mjs`
（`--self-test` 11 条夹具；实跑
`node frontend/scripts/check-coverage-claims.mjs --slice plan-3a-story-state --uncovered <登记文件>`，
登记文件每行 `BI-xxxx | 原因 | 归属`）。
**刻意不接进 `gate:app`**：它读的是收口时点的台账快照，接进 CI 会把「实施中途」变成必须绿的门槛
（与计划 2 §4.2 第 6 条同一口径的判定）。它也不新增 `scripts/*.test.mjs`，所以 `npm test` 仍是 44。
实测输出（`bf3ddc0` 之后的树）：行集 260、被认领 260、按 Task 14/43/72/48/12/36/35。
未覆盖登记为空时它会**明印一行警告**说百分比不可信——「还没登记」不等于「全都实现了」。

按这条规则把 §6.1 的两行改细（脚本重算，仍等于 260）：

| Task | 认领 | 条数 |
| --- | --- | --- |
| 5 | `#story-chapters` 本体 `index.html:5498–5605` | **72** |
| 6 | 实体列表 5645–5679（21）**+ 实体编辑稿 5606–5644（27，物理在章节段内）** | **48** |

其余不变：14 + 43 + 72 + 48 + 12 + 36 + 35 = **260** ✓。

### 2026-09-20（第二批）· Task 5 分片的四条发现

| # | 更正 | 复核 |
| --- | --- | --- |
| 15 | **我加了一条旧版没有的行为并要求实现**：§2.3 与 `BC-0123` 原写「冲突后必须重载 + 提示」。实测 `app.js:5862–5876`：成功路径 `.then` 里**就地替换那一条章节、不重取**；冲突路径 `.catch` 只 `storyError` + 条件 toast 然后 **原样 `throw`**；`finally` 清 `_storyChapterSyncPromise`。**旧版从不因冲突重载故事状态** → 照我原写法会多发 10 条 GET，oracle 立刻报「新版发出旧版没有的请求」。§2.3 已就地改写，`BC-0123` 的判据随之改（见主计划文件） | 读 catch/then 全文 |
| 16 | §1.1 的「章节 99 条」实际是 **72 章节 + 27 实体编辑稿**两个兄弟 `<section>`，那 27 条原本**无主** → 按上面的表改给 Task 6 | 脚本按行号重算 |
| 17 | §2.4 归因错：PATCH 未知 id 走 400 的**真因**是 `story_state.py:1129` 抛 `StoryStateError`，而 `main.py:2270` 那句手写 404 在 PATCH 路径上是**不可达死代码**。「同一资源 GET=404 / PATCH=400」这个现象成立，解释要换 | 分片给位置、控制器读两处 |
| 18 | **语义面板的 40 条**（在 Task 5 的 72 条之内）主来源是冻结的客户端对象 `window.StoryIDESemantics`（`index.html:10894` 装载、`app.js:6110` 判空回落），文件地图与 §4.1 都没有它。三种做法（搬运行时 / 调后端 / 空面板）**分别撞 G6、撞 oracle 或多发请求** → 裁定：本切片**不渲染语义面板内容**，`storyRefactorPreview` 那一族按 §11 已挂给计划 6 的「语义分析」处理，这 40 条**逐条登记为未覆盖 + 归属计划 6**（照 §1.4 更正后的口径：不渲染、但行仍算在 260 内）。`BC-0123` 之外不为本切片新增语义契约 | 比对 §11 挂起清单与 `app.js:6100–6130` |

| 19 | `closeStoryWorkspace` 的字段集**分片写错、我原先也没查**：分片写「改 5 个字段」并把 `storyEditorContextOpen`/`storyTaskDockOpen` 记进来——那两个其实在 `resetStoryProjectState` 的 `:1576`/`:1579`，是**另一条路径**。实测 `:4655–4665` 改 **6 个字段**，其中 `storyContextOpen` 被置为 **`true`**（源码注释：展开的上下文抽屉属于文档工作区，故事总览从干净状态开始）。合并进主计划时按 6 个字段改写，`storyContextOpen=true` 那一支明确成归属 3B 的延迟项 | 由 `verify-citations.mjs` 当场逮到，控制器读原文确认 |
| 20 | §10 第 4 条「交付路由 5 条」→ 实测 **6 条**，多出 `GET /story/deliveries/{artifact_id}/download`(`main.py:2150`)；Task 1 的服务层注释把「后端另有几条未被旧版使用」写成 2，按 6 条口径应是 3 | `grep '/story/deliveries'` |
| 21 | `app.js:6638–6639`：**创建实体后 `storyEntities` 按 `a.name.localeCompare(b.name)` 重排** → G8「测试数据不得用中文当排序键」在这里是硬约束，否则 Task 6/9 的单测与 oracle 互相打脸（Node 与浏览器 ICU 不同形）。调用照搬，数据用 ASCII | Tasks 6–7 分片；读 `:6636–6640` |
| 22 | `request-trace.mjs` 既**不记 body 也不记状态码**（第 7 条只写了 body）→ oracle 连 400/404 都看不见，**状态码断言一律留在服务层单测**；服务端生成的 `_new_id` 不可由客户端指定（`story_state.py:1859–1860`），所以 §5.2 的用例要走「夹具 + 两侧各自 `toEqual`」，**这不是新增归一化规则的许可证**。环境事实：本机字体载荷 342 个 `.woff2` → `hasFontPayload` 为真；分片两次 `lsof` 确认 oracle 跑完 4173/5174 已释放 | Tasks 8–9 分片；控制器读收集器 |

### 2026-09-20（第三批）· Task 1 独立评审的四条（全是测试侧）

| # | 更正 | 复核 |
| --- | --- | --- |
| 23 | **G3「映射层不得按状态码分支」立了规则却没立证据**：Task 1 的 30 条测试里**没有任何一条投喂过非 400 的错误码**，评审 lane 实测「往 `storyFailure` 里插 `if (error.status === 409) {…}` → 30 条全绿」。判据写的是「G3 有测试」，实际咬住的只有「400 的 detail 原样进 message」。补法：409 带 `revision conflict` detail 时行为与 400 **逐字同形**（同一个 `Error`、同一个 message），并附「插入 409 分支必须红」的变异证据 | 评审 lane 变异；控制器读 `story-service.test.ts:209–220` 确认唯一用例是 400 |
| 24 | **`signal` 转发零覆盖，根因是夹具盲区而不是漏写断言**：`recording()`/`gated()` 记录的 `Call` 形状只有 `{method,url,pathname,search,body}`（`frontend/src/services/story-service.test.ts:21`），**结构上就看不见 `init.signal`** → 摘掉 `frontend/src/services/story-service.ts:185` 的 `signal: options.signal` 或 `:374` 的 `({ signal })` 全绿。AGENTS.md 把「取消」列为显式状态，这条必须有测试。补法：扩 `Call` 形状，断言①传给 `fetchImpl` 的是 react-query 传入的**同一个 `AbortSignal` 对象**（身份，不是「非空」）、②fetch 抛 `AbortError` 时上抛 `RequestCanceledError` 而非被 detail 文案吞掉。⚠️ **写引用时的坑**：`frontend/react/`（**冻结层**，§7 第 9 条冻结核对与 oracle 的 beforeAll 排除都覆盖它）里也有 `services/story-service.ts` 与 `api-client.ts`，它的 `:185` 恰好**也是一个 `signal`** → 只写 basename 会把人引到那个同名文件上去，本文之后凡引新层一律带 `frontend/src/` 全路径 | 评审 lane 变异；控制器读夹具与 `src/services/api-client.ts:99–107` |
| 25 | `story-service.test.ts:111–113` 的 `beforeEach` 注释**说过头了**：写的是「本文件所有文案断言因此都走 `t(...)` 同一来源」，实测全文件走 `t()` 的断言只有 **`story.project_required` 一个键的 3 处**（`:169`/`:170`/`:172`），其余文案断言钉的是后端 detail 字面量与 `Story request failed (NNN)` 常量。注释改准，不改行为 | 控制器 `grep -n 't("story' src/services/story-service.test.ts` |
| 26 | 评审点名的三条**弱断言**登记备查（本切片不修，避免与 Task 5–8 的改写撞车）。控制器在 `b8987a1` 上逐条复核过，三条都成立：`test:277`（「⑥ 同一 query key 的两个订阅者只发一条」）钉的是 react-query 自带的同 key 去重，**删掉本层任何代码它都不会红**；`test:383`（`retry` 那条的第二行 `expect(createQueryClient().getDefaultOptions()…retry).toBe(false)`）钉的是计划 2 的 `src/app/query-client.ts`；`test:218` 断言的 `status` 在 `Error` 上从不存在（真判据由 23 的新用例补上） | 评审 lane 点名；控制器自己读三处原文 |

| 27 | **§4.1 的「依赖闭包」漏了一类：不是被别的标签函数调用、而是被 3A 区间直接引用的标签**。`storyDiagnosticSeverityLabel`（`app.js:2361–2365`）既不在原表 10 个符号里、也不在闭包 7 个里，但它被 `index.html:5735`（Task 8 的 diagnostics 区间内）直接 `x-text` 调用 → 不搬它那一行就没有落点。Task 2 的 lane 按「区间内实际引用」补齐了它，是对的。同时按这条口径实测并**确认不搬**两个近邻：`storyDiagnosticMessage` 与 `storySourceLabel` 在 `5379–5845` 内**各 0 次引用**（前者只出现在 3B 的 `:6804–6807`）。教训：这类缺口只有拿区间去 grep 才看得见，读调用图看不见 | Task 2 lane 上报；控制器按区间逐符号点数 |

**给后续 lane 的一句话**：这三批 27 条里，**控制器自己写错的是 4、6、8、15、17、19、20、23 这 8 条**，
另有主计划文件的两处路径写错（同属我的锅），其余是分片与评审 lane 实测出来的；
不是我漏读旧版就是凭印象立的规矩。凡本文与 `app.js`/`main.py` 实测冲突，**以实测为准并在这一节回填**，
不要默默按代码改而不留痕。第三批的 23/24 两条特别说明一件事：**规则立了 ≠ 规则有证据**，
「判据里写着 G3 有测试」这种话必须由**变异**来兑现，否则评审 lane 一插分支就现出原形。
