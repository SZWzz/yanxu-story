# StoryIDE 行为清单（机械提取部分）

**本文件由 `frontend/scripts/extract-alpine-inventory.mjs` 生成，重跑会整份覆盖。**
不要手工编辑。人工维护的语义契约写在 `docs/implementation/behavior-contracts.md`，
按本文件的 `BI-` ID 引用；两份文件共同构成「严格对齐」的验收定义。

本期提取来源：**仅** `frontend/index.html` 的 Alpine 指令。

下列两个来源不在本文件的提取范围（本文件只收 `index.html` 的 Alpine 指令），
已由 Task 7 翻译成语义契约、补进 `behavior-contracts.md`，并按 `BI-` ID 回指本文件：

- `tests/test_story_ui.py` 的 301 条断言 —— 已收入 `behavior-contracts.md`
- `frontend/app.js` 中被模板引用的 306 个方法 —— 已收入 `behavior-contracts.md`（§6）

在本文件里找不到某个行为，不等于它不存在——不要据此认为验收定义已完整。

每条格式：`ID | 类型 | 指令 | 行号 | 出现次数 | 切片 | 片段`（7 列；切片由 slice-map.mjs 决定，契约不在此文件）

## 提取统计

「条目」是可逐条执行的清单行数；「出现次数」是设计文档 §9.1 使用的口径。
两者不同是因为同一行 HTML 上可能出现多次同一指令。

| 指令 | 条目数 | 出现次数 |
| --- | --- | --- |
| `@click` | 291 | 291 |
| `@keydown` | 35 | 36 |
| `@submit` | 24 | 24 |
| `@change` | 19 | 19 |
| `x-model` | 115 | 123 |
| `x-if` | 111 | 111 |
| `x-for` | 78 | 80 |
| `x-show` | 224 | 224 |
| `x-text` | 988 | 1045 |
| `x-bind` | 0 | 0 |
| `:class` | 72 | 72 |
| `@blur` | 3 | 3 |
| `@compositionend` | 1 | 1 |
| `@compositionstart` | 1 | 1 |
| `@dblclick` | 1 | 1 |
| `@dragenter` | 2 | 2 |
| `@dragleave` | 2 | 2 |
| `@dragover` | 2 | 2 |
| `@drop` | 2 | 2 |
| `@input` | 6 | 6 |
| `@mousedown` | 2 | 2 |
| `@mouseenter` | 10 | 10 |
| `@mouseleave` | 9 | 9 |
| `@mouseout` | 2 | 2 |
| `@mouseover` | 2 | 2 |
| `@paste` | 1 | 1 |
| `@pointercancel` | 1 | 1 |
| `@pointerdown` | 1 | 1 |
| `@pointermove` | 1 | 1 |
| `@pointerup` | 1 | 1 |
| `@scroll` | 4 | 4 |
| `@story-entity-picker-change` | 2 | 2 |
| `@toggle` | 1 | 1 |
| `x-cloak` | 89 | 89 |
| `x-data` | 1 | 1 |
| `x-effect` | 1 | 1 |
| `x-html` | 8 | 8 |
| `x-init` | 2 | 2 |
| `x-ref` | 2 | 2 |
| `x-transition` | 1 | 1 |
| `x-transition:enter` | 18 | 18 |
| `x-transition:enter-end` | 18 | 18 |
| `x-transition:enter-start` | 18 | 18 |
| `x-transition:leave` | 5 | 5 |
| `x-transition:leave-end` | 5 | 5 |
| `x-transition:leave-start` | 5 | 5 |

合计：**2187** 条 / **2255** 次出现

## 切片归属

切片表在 `frontend/scripts/slice-map.mjs`，**数组顺序 = 优先级仲裁顺序，先命中者胜**：
项目切换的三段物理上嵌套在别的区间里（项目创建器落在 `#story-workspace` 内，
项目门禁与 `story-context-rail` 项目块落在上下文抽屉内），因此它们排在宿主区间**之前**。
下表按该顺序输出，同一 `slice` 的多段合并后计数。

| 切片 | 条数 |
| --- | --- |
| `plan-2-workspace` | 347 |
| `plan-3a-story-state` | 260 |
| `plan-4-settings` | 650 |
| `plan-5-agent` | 171 |
| `plan-3b-story-panels` | 449 |
| `plan-6-editor` | 298 |
| **未归属** | **12**（BI-0674、BI-0898、BI-1886、BI-1887、BI-2104、BI-2114、BI-2119、BI-2137、BI-2155、BI-2173、BI-2178、BI-2183） |

未归属 = 不属于任何切片区间：`<body x-data>`、Main Container 头部与库加载遮罩的指令。
它们在 `behavior-coverage.md` 里登记为「由 React 根与事件系统替代，无对应物」。

自检：`npm --prefix frontend run check:slice-map`（= `node scripts/extract-alpine-inventory.mjs --check`）
——不写文件，只断言上表与 `slice-map.mjs` 的 `expected` 逐项相等、合计仍为 2187 条 / 2255 次出现、
未归属仍为 12 条且 `BI-` 列表逐字相同。它接在 `gate:app:fonts-free` 里，所以本表随 CI 一起被核对。

## `:` 属性绑定汇总（不逐条展开）

属性绑定只做汇总、不逐条成行。表内多数（`:class`、`:style`、`:title`、`:aria-*` 等）
是从同一状态派生的展示投影，源头状态已在上面的事件与 x-* 指令里记录。
但 `:disabled` 与 `:readonly` **不是**展示投影——它们门控交互，决定某个操作此刻能否触发；
汇总对它们同样完整（种类与计数俱在），只是不能用「展示投影」一个理由概括整张表。
此处列出是为了让缺口可见——本表为空才说明真的没有绑定。

| 绑定 | 出现次数 |
| --- | --- |
| `:aria-label` | 154 |
| `:title` | 92 |
| `:key` | 81 |
| `:class` | 72 |
| `:disabled` | 60 |
| `:placeholder` | 59 |
| `:style` | 59 |
| `:aria-current` | 19 |
| `:value` | 18 |
| `:aria-expanded` | 9 |
| `:aria-selected` | 6 |
| `:aria-checked` | 6 |
| `:aria-pressed` | 5 |
| `:src` | 5 |
| `:readonly` | 4 |
| `:id` | 3 |
| `:data-state` | 2 |
| `:aria-controls` | 2 |
| `:data-agent-role` | 2 |
| `:aria-describedby` | 2 |
| `:data-disabled` | 2 |
| `:project-id` | 2 |
| `:kind` | 2 |
| `:label` | 2 |
| `:data-story-entity-id` | 2 |
| `:selected` | 2 |
| `:data-entity-name` | 1 |
| `:open` | 1 |
| `:href` | 1 |
| `:aria-busy` | 1 |
| `:data-status` | 1 |
| `:data-turn-id` | 1 |
| `:data-agent-status` | 1 |
| `:aria-hidden` | 1 |
| `:data-event-type` | 1 |
| `:data-risk` | 1 |
| `:role` | 1 |
| `:d` | 1 |
| `:data-story-relationship-id` | 1 |
| `:aria-valuemin` | 1 |
| `:aria-valuemax` | 1 |
| `:aria-valuenow` | 1 |
| `:data-agent-workspace-state` | 1 |
| `:alt` | 1 |
| `:aria-labelledby` | 1 |

绑定合计：**45** 种 / **691** 处

## 清单

| ID | 类型 | 指令 | 行号 | 出现次数 | 切片 | 片段 |
| --- | --- | --- | --- | --- | --- | --- |
| BI-0001 | 动作 | `@click` | 5401 | 1 | `plan-3a-story-state` | `@click="openStoryDelivery()"` |
| BI-0002 | 动作 | `@click` | 5411 | 1 | `plan-3a-story-state` | `@click="openStoryTools('jobs')"` |
| BI-0003 | 动作 | `@click` | 5414 | 1 | `plan-3a-story-state` | `<button type="button" class="btn btn-secondary story-workspace-action" @click="closeStoryWorkspace()" x-text="t('story.back_to_document')"></button>` |
| BI-0004 | 动作 | `@click` | 5440 | 1 | `plan-2-workspace` | `<button type="button" class="rounded px-3 py-2 text-sm" style="color: var(--text-secondary); border: 1px solid var(--border-primary);" @click="closeStoryWorkspa` |
| BI-0005 | 动作 | `@click` | 5450 | 1 | `plan-3a-story-state` | `…ing' ? 'true' : null" aria-controls="story-continue-writing" @click="scrollStoryWorkspaceTo('story-continue-writing')" x-text="…` |
| BI-0006 | 动作 | `@click` | 5451 | 1 | `plan-3a-story-state` | `…ry-chapters' ? 'true' : null" aria-controls="story-chapters" @click="scrollStoryWorkspaceTo('story-chapters')" x-text="t('story…` |
| BI-0007 | 动作 | `@click` | 5452 | 1 | `plan-3a-story-state` | `…ion' ? 'true' : null" aria-controls="story-settings-section" @click="scrollStoryWorkspaceTo('story-settings-section')" x-text="…` |
| BI-0008 | 动作 | `@click` | 5453 | 1 | `plan-3a-story-state` | `…? 'true' : null" aria-controls="story-relationships-section" @click="scrollStoryWorkspaceTo('story-relationships-section')" x-t…` |
| BI-0009 | 动作 | `@click` | 5454 | 1 | `plan-3a-story-state` | `…ndary' ? 'true' : null" aria-controls="story-canon-boundary" @click="scrollStoryWorkspaceTo('story-canon-boundary')" x-text="t(…` |
| BI-0010 | 动作 | `@click` | 5455 | 1 | `plan-3a-story-state` | `… ? 'true' : null" aria-controls="story-deterministic-checks" @click="scrollStoryWorkspaceTo('story-deterministic-checks')" x-te…` |
| BI-0011 | 动作 | `@click` | 5469 | 1 | `plan-3a-story-state` | `@click="storyCurrentChapter() ? openStoryChapter(storyCurrentChapter()) : focusStoryChapterCreator()"` |
| BI-0012 | 动作 | `@click` | 5483 | 1 | `plan-3a-story-state` | `<button type="button" class="btn btn-secondary story-overview-context-toggle" @click="toggleStoryContext()" x-text="t('story.toggle_context')"></button>` |
| BI-0013 | 动作 | `@click` | 5492 | 1 | `plan-3a-story-state` | `<button type="button" class="rounded px-3 py-2 text-sm font-medium text-white" style="background: var(--accent-primary);" @click="openAgentPanel()" x-text="t('s` |
| BI-0014 | 动作 | `@click` | 5493 | 1 | `plan-3a-story-state` | `…--text-secondary); border: 1px solid var(--border-primary);" @click="openSidebarPanel('settings')" x-text="t('story.open_global…` |
| BI-0015 | 动作 | `@click` | 5506 | 1 | `plan-3a-story-state` | `<button type="button" class="rounded px-2 py-1 text-xs" style="color: var(--accent-primary); border: 1px solid var(--border-primary);" @click="refreshStorySeman` |
| BI-0016 | 动作 | `@click` | 5532 | 1 | `plan-3a-story-state` | `<button type="button" class="rounded px-2 py-1 text-xs" style="color: var(--accent-primary); border: 1px solid var(--border-primary);" @click="openStoryChapter(` |
| BI-0017 | 动作 | `@click` | 5553 | 1 | `plan-3a-story-state` | `…var(--bg-primary); border: 1px solid var(--border-primary);" @click="navigateStorySemantic(diagnostic)">` |
| BI-0018 | 动作 | `@click` | 5567 | 1 | `plan-3a-story-state` | `…r(--border-primary);" :title="storySemanticHover(reference)" @click="openStorySemanticDefinition(reference)" x-text="t('story.s…` |
| BI-0019 | 动作 | `@click` | 5568 | 1 | `plan-3a-story-state` | `<button type="button" class="rounded px-1.5 py-0.5" style="color: var(--text-secondary); border: 1px solid var(--border-primary);" @click="findStoryReferences(r` |
| BI-0020 | 动作 | `@click` | 5577 | 1 | `plan-3a-story-state` | `<button type="button" class="w-full text-left rounded px-2 py-1 text-[11px]" style="color: var(--text-secondary); background: var(--bg-primary);" @click="openSt` |
| BI-0021 | 动作 | `@click` | 5594 | 1 | `plan-3a-story-state` | `…rPreview?.changes?.length > 0" :disabled="storyRefactorBusy" @click="applyStoryRefactor()" x-text="t('story.semantic_apply')"><…` |
| BI-0022 | 动作 | `@click` | 5612 | 1 | `plan-3a-story-state` | `<button type="button" class="rounded px-3 py-1.5 text-xs" style="color: var(--text-secondary); border: 1px solid var(--border-primary);" @click="closeStoryEntit` |
| BI-0023 | 动作 | `@click` | 5654 | 1 | `plan-3a-story-state` | `<button type="button" @click="storyShowHiddenEntities = !storyShowHiddenEntities" x-text="storyShowHiddenEntities ? t('story.settings_show_clean') : t('story.se` |
| BI-0024 | 动作 | `@click` | 5671 | 1 | `plan-3a-story-state` | `<button type="button" class="shrink-0 rounded px-2 py-1 text-xs" style="color: var(--accent-primary); border: 1px solid var(--border-primary);" @click="insertSt` |
| BI-0025 | 动作 | `@click` | 5672 | 1 | `plan-3a-story-state` | `<button type="button" class="shrink-0 rounded px-2 py-1 text-xs" style="color: var(--accent-primary); border: 1px solid var(--border-primary);" @click="openStor` |
| BI-0026 | 动作 | `@click` | 5673 | 1 | `plan-3a-story-state` | `…d var(--error);" :disabled="storyDeleteBusyId === entity.id" @click="deleteStoryEntity(entity)" :aria-label="storyLabel('delete…` |
| BI-0027 | 动作 | `@click` | 5692 | 1 | `plan-3a-story-state` | `@click="focusStoryRelationshipCreator()"` |
| BI-0028 | 动作 | `@click` | 5702 | 1 | `plan-3a-story-state` | `…--error);" :disabled="storyDeleteBusyId === relationship.id" @click="deleteStoryRelationship(relationship)" x-text="storyDelete…` |
| BI-0029 | 动作 | `@click` | 5717 | 1 | `plan-3a-story-state` | `<button type="button" class="rounded px-3 py-2 text-sm" style="color: var(--accent-primary); border: 1px solid var(--border-primary);" @click="openAgentPanel()"` |
| BI-0030 | 动作 | `@click` | 5718 | 1 | `plan-3a-story-state` | `<button type="button" class="rounded px-3 py-2 text-sm" style="color: var(--text-secondary); border: 1px solid var(--border-primary);" @click="storyHistoryOpen ` |
| BI-0031 | 动作 | `@click` | 5726 | 1 | `plan-3a-story-state` | `<button type="button" class="rounded px-3 py-1.5 text-xs" style="background: var(--accent-light); color: var(--accent-primary);" @click="refreshStoryDiagnostics` |
| BI-0032 | 动作 | `@click` | 5769 | 1 | `plan-3a-story-state` | `<button type="button" class="rounded px-2 py-1 text-xs" style="color: var(--text-secondary); border: 1px solid var(--border-primary);" @click="diffStoryCommit(c` |
| BI-0033 | 动作 | `@click` | 5770 | 1 | `plan-3a-story-state` | `<button type="button" class="rounded px-2 py-1 text-xs" style="color: var(--accent-primary); border: 1px solid var(--border-primary);" @click="restoreStoryCommi` |
| BI-0034 | 动作 | `@click` | 5788 | 1 | `plan-3a-story-state` | `<button type="button" class="rounded px-3 py-2 text-sm" style="color: var(--text-secondary); border: 1px solid var(--border-primary);" @click="storyWorkspaceVie` |
| BI-0035 | 动作 | `@click` | 5805 | 1 | `plan-3a-story-state` | `<button type="button" class="min-h-[44px] rounded px-4 py-2 text-sm" style="color: var(--accent-primary); border: 1px solid var(--accent-primary);" @click="prev` |
| BI-0036 | 动作 | `@click` | 5806 | 1 | `plan-3a-story-state` | `<button type="button" class="min-h-[44px] rounded px-4 py-2 text-sm font-medium text-white" style="background: var(--accent-primary);" @click="createStoryDelive` |
| BI-0037 | 动作 | `@click` | 5854 | 1 | `plan-4-settings` | `…--text-secondary); border: 1px solid var(--border-primary);" @click="openSidebarPanel('settings')" x-text="t('story.open_global…` |
| BI-0038 | 动作 | `@click` | 5855 | 1 | `plan-4-settings` | `<button type="button" class="rounded px-3 py-2 text-sm" style="color: var(--text-secondary); border: 1px solid var(--border-primary);" @click="storyWorkspaceVie` |
| BI-0039 | 动作 | `@click` | 5859 | 1 | `plan-4-settings` | `…-border-primary);'" :aria-selected="storyToolView === 'rag'" @click="storyToolView = 'rag'; loadStoryToolView('rag')" x-text="t…` |
| BI-0040 | 动作 | `@click` | 5860 | 1 | `plan-4-settings` | `…border-primary);'" :aria-selected="storyToolView === 'jobs'" @click="storyToolView = 'jobs'; loadStoryToolView('jobs')" x-text=…` |
| BI-0041 | 动作 | `@click` | 5861 | 1 | `plan-4-settings` | `…rder-primary);'" :aria-selected="storyToolView === 'backup'" @click="storyToolView = 'backup'; loadStoryToolView('backup')" x-t…` |
| BI-0042 | 动作 | `@click` | 5862 | 1 | `plan-4-settings` | `…border-primary);'" :aria-selected="storyToolView === 'data'" @click="storyToolView = 'data'; loadStoryToolView('data')" x-text=…` |
| BI-0043 | 动作 | `@click` | 5891 | 1 | `plan-4-settings` | `<button type="button" class="rounded px-2 py-1 text-xs" style="color: var(--accent-primary); border: 1px solid var(--border-primary);" @click="openGraphNode({ t` |
| BI-0044 | 动作 | `@click` | 5892 | 1 | `plan-4-settings` | `<button type="button" class="rounded px-2 py-1 text-xs" style="color: var(--text-secondary); border: 1px solid var(--border-primary);" @click="graphQuery = stor` |
| BI-0045 | 动作 | `@click` | 5932 | 1 | `plan-4-settings` | `<button type="button" class="rounded-full px-2 py-1 text-[11px]" style="background: var(--accent-light); color: var(--accent-primary);" @click="openGraphNode({ ` |
| BI-0046 | 动作 | `@click` | 5954 | 1 | `plan-4-settings` | `…--accent-primary); border: 1px solid var(--border-primary);" @click="loadStoryJobs()" x-text="t('story.refresh_jobs')"></button…` |
| BI-0047 | 动作 | `@click` | 5958 | 1 | `plan-4-settings` | `…var(--bg-primary); border: 1px solid var(--border-primary);" @click="selectStoryJob(job)" @keydown.enter="selectStoryJob(job)" …` |
| BI-0048 | 动作 | `@click` | 5961 | 1 | `plan-4-settings` | `<div class="mt-2 flex flex-wrap gap-2" @click.stop>` |
| BI-0049 | 动作 | `@click` | 5962 | 1 | `plan-4-settings` | `…lid var(--border-primary);" x-show="job.status === 'queued'" @click="runStoryJob(job)" x-text="t('story.job_run')"></button>` |
| BI-0050 | 动作 | `@click` | 5963 | 1 | `plan-4-settings` | `…x-show="job.status === 'queued' \|\| job.status === 'running'" @click="cancelStoryJob(job)" x-text="t('story.job_cancel')"></butt…` |
| BI-0051 | 动作 | `@click` | 5964 | 1 | `plan-4-settings` | `…led' \|\| job.status === 'canceled' \|\| job.status === 'stale'" @click="retryStoryJob(job)" x-text="t('story.job_retry')"></button…` |
| BI-0052 | 动作 | `@click` | 5997 | 1 | `plan-4-settings` | `<button type="button" class="shrink-0 rounded px-3 py-1.5 text-xs font-medium" style="background: var(--accent-light); color: var(--accent-primary);" @click="op` |
| BI-0053 | 动作 | `@click` | 6010 | 1 | `plan-4-settings` | `<button type="button" class="rounded p-2 text-left" style="background: var(--bg-primary); border: 1px solid var(--border-primary);" @click="openGraphNode(node)"` |
| BI-0054 | 动作 | `@click` | 6030 | 1 | `plan-5-agent` | `@click="openAgentPanel()"` |
| BI-0055 | 动作 | `@click` | 6073 | 1 | `plan-5-agent` | `@click="newAgentSession()"` |
| BI-0056 | 动作 | `@click` | 6085 | 1 | `plan-5-agent` | `@click="closeAgentPanel()"` |
| BI-0057 | 动作 | `@click` | 6105 | 1 | `plan-5-agent` | `@click="toggleStoryEditorContext()"` |
| BI-0058 | 动作 | `@click` | 6145 | 1 | `plan-5-agent` | `@click="agentJumpToLatest()"` |
| BI-0059 | 动作 | `@click` | 6153 | 1 | `plan-5-agent` | `@click="agentCollapseCompletedTurns()"` |
| BI-0060 | 动作 | `@click` | 6177 | 1 | `plan-5-agent` | `@click="agentToggleTurn(turn)"` |
| BI-0061 | 动作 | `@click` | 6222 | 1 | `plan-5-agent` | `@click="restoreAgentDraft(turn)"` |
| BI-0062 | 动作 | `@click` | 6234 | 1 | `plan-5-agent` | `<button type="button" class="agent-activity-toggle" @click="agentToggleActivity(turn.id)" :aria-expanded="agentActivityExpanded(turn.id)" :aria-controls="'agent` |
| BI-0063 | 动作 | `@click` | 6284 | 1 | `plan-5-agent` | `… 'expired', 'stale'].includes(agentInteractionStatus(item))" @click="submitAgentQuestionOption(turn, item, option)" x-text="opt…` |
| BI-0064 | 动作 | `@click` | 6336 | 1 | `plan-5-agent` | `<button type="button" class="btn btn-sm btn-primary" :disabled="agentBusy \|\| ['resolved', 'expired', 'stale'].includes(agentInteractionStatus(item))" @click="re` |
| BI-0065 | 动作 | `@click` | 6337 | 1 | `plan-5-agent` | `<button type="button" class="btn btn-sm btn-secondary" :disabled="agentBusy \|\| ['resolved', 'expired', 'stale'].includes(agentInteractionStatus(item))" @click="` |
| BI-0066 | 动作 | `@click` | 6341 | 1 | `plan-5-agent` | `<button type="button" class="btn btn-sm btn-primary" :disabled="agentBusy \|\| !agentPendingAnswerFor(item).trim()" @click="resolveAgentInteraction(turn, null, it` |
| BI-0067 | 动作 | `@click` | 6359 | 1 | `plan-5-agent` | `<button type="button" class="btn btn-sm btn-secondary" :disabled="agentBusy" @click="reconcileAgentOperation(turn, operation, 'applied')" x-text="storyLabel('ag` |
| BI-0068 | 动作 | `@click` | 6360 | 1 | `plan-5-agent` | `<button type="button" class="btn btn-sm btn-secondary" :disabled="agentBusy" @click="reconcileAgentOperation(turn, operation, 'not_applied')" x-text="storyLabel` |
| BI-0069 | 动作 | `@click` | 6366 | 1 | `plan-5-agent` | `<button type="button" class="btn btn-sm btn-secondary" :disabled="agentBusy" @click="retryAgentTurn(turn)" x-text="storyLabel('agent_retry')"></button>` |
| BI-0070 | 动作 | `@click` | 6367 | 1 | `plan-5-agent` | `<button type="button" class="btn btn-sm btn-secondary" :disabled="agentBusy" @click="restoreAgentDraft(turn)" x-text="storyLabel('agent_restore_input')"></butto` |
| BI-0071 | 动作 | `@click` | 6384 | 1 | `plan-5-agent` | `@click="toggleStoryEditorContext()"` |
| BI-0072 | 动作 | `@click` | 6466 | 1 | `plan-5-agent` | `@click="cancelAgentTurn()"` |
| BI-0073 | 动作 | `@click` | 6490 | 1 | `plan-3b-story-panels` | `@click="closeStoryContext()"` |
| BI-0074 | 动作 | `@click` | 6512 | 1 | `plan-3b-story-panels` | `<button type="button" class="px-2 py-1 rounded text-xs" style="color: var(--accent-primary);" x-cloak x-show="storyProjectReady()" @click="openStoryWorkspace()"` |
| BI-0075 | 动作 | `@click` | 6517 | 1 | `plan-3b-story-panels` | `@click="closeStoryContext()"` |
| BI-0076 | 动作 | `@click` | 6535 | 1 | `plan-2-workspace` | `<button type="button" class="mt-4 w-full rounded px-3 py-2 text-sm font-medium text-white" style="background: var(--accent-primary);" @click="openStoryProjectCr` |
| BI-0077 | 动作 | `@click` | 6550 | 1 | `plan-2-workspace` | `…--accent-primary); border: 1px solid var(--border-primary);" @click="openStoryProjectClaimCreator(project.id)">` |
| BI-0078 | 动作 | `@click` | 6592 | 1 | `plan-3b-story-panels` | `<button type="button" class="min-w-0 flex-1 rounded px-3 py-2 text-left" style="background: var(--bg-primary); border: 1px solid var(--border-primary);" @click=` |
| BI-0079 | 动作 | `@click` | 6596 | 1 | `plan-3b-story-panels` | `…y.entity_go_to_text')" :title="t('story.entity_go_to_text')" @click="focusStoryEntityMention(entity)" x-text="t('story.entity_g…` |
| BI-0080 | 动作 | `@click` | 6597 | 1 | `plan-3b-story-panels` | `…entity_focus_agent')" :title="t('story.entity_focus_agent')" @click="focusStoryEntityForAgent(entity)" x-text="t('story.entity_…` |
| BI-0081 | 动作 | `@click` | 6630 | 1 | `plan-2-workspace` | `…efaultProjectId ? t('story.default_project_protected') : ''" @click="deleteStoryProject()" x-text="storyProjectDeleteBusy ? t('…` |
| BI-0082 | 动作 | `@click` | 6640 | 1 | `plan-3b-story-panels` | `<button type="button" class="w-full rounded px-2 py-2 text-xs" style="color: var(--accent-primary); border: 1px solid var(--border-primary);" @click="openStoryT` |
| BI-0083 | 动作 | `@click` | 6642 | 1 | `plan-3b-story-panels` | `…--text-secondary); border: 1px solid var(--border-primary);" @click="openStoryTools('rag')" x-text="t('story.tool_rag')"></butt…` |
| BI-0084 | 动作 | `@click` | 6643 | 1 | `plan-3b-story-panels` | `…--text-secondary); border: 1px solid var(--border-primary);" @click="openStoryTools('jobs')" x-text="t('story.tool_jobs')"></bu…` |
| BI-0085 | 动作 | `@click` | 6644 | 1 | `plan-3b-story-panels` | `…--text-secondary); border: 1px solid var(--border-primary);" @click="openStoryTools('backup')" x-text="t('story.tool_backup')">…` |
| BI-0086 | 动作 | `@click` | 6677 | 1 | `plan-3b-story-panels` | `<button type="button" @click="storyShowHiddenEntities = !storyShowHiddenEntities" x-text="storyShowHiddenEntities ? t('story.settings_show_clean') : t('story.se` |
| BI-0087 | 动作 | `@click` | 6689 | 1 | `plan-3b-story-panels` | `<button type="button" class="rounded px-2 py-1 text-[11px]" style="color: var(--accent-primary); border: 1px solid var(--border-primary);" @click="openStoryEnti` |
| BI-0088 | 动作 | `@click` | 6690 | 1 | `plan-3b-story-panels` | `…d var(--error);" :disabled="storyDeleteBusyId === entity.id" @click="deleteStoryEntity(entity)" :aria-label="storyLabel('delete…` |
| BI-0089 | 动作 | `@click` | 6707 | 1 | `plan-3b-story-panels` | `<button type="button" class="rounded px-2 py-1" style="color: var(--text-secondary); border: 1px solid var(--border-primary);" @click="cancelEditingStoryRelatio` |
| BI-0090 | 动作 | `@click` | 6780 | 1 | `plan-3b-story-panels` | `<button type="button" class="shrink-0 rounded px-2 py-1" style="color: var(--accent-primary); border: 1px solid var(--border-primary);" @click="startEditingStor` |
| BI-0091 | 动作 | `@click` | 6781 | 1 | `plan-3b-story-panels` | `…--error);" :disabled="storyDeleteBusyId === relationship.id" @click="deleteStoryRelationship(relationship)" x-text="storyDelete…` |
| BI-0092 | 动作 | `@click` | 6797 | 1 | `plan-3b-story-panels` | `<button type="button" class="w-full rounded px-3 py-2 text-sm" style="background: var(--accent-light); color: var(--accent-primary);" @click="refreshStoryDiagno` |
| BI-0093 | 动作 | `@click` | 6827 | 1 | `plan-3b-story-panels` | `…us !== 'accepted' \|\| agentProposalIsCanonMutation(proposal)" @click="updateStoryProposal(proposal, 'accepted')" x-text="agentPr…` |
| BI-0094 | 动作 | `@click` | 6829 | 1 | `plan-3b-story-panels` | `<button type="button" class="rounded px-2 py-1 text-xs" style="color: var(--text-secondary); border: 1px solid var(--border-primary);" @click="updateStoryPropos` |
| BI-0095 | 动作 | `@click` | 6847 | 1 | `plan-4-settings` | `@click="toggleZenMode()"` |
| BI-0096 | 动作 | `@click` | 6890 | 1 | `plan-4-settings` | `@click="dismissToast(item.id)"` |
| BI-0097 | 动作 | `@click` | 6901 | 1 | `plan-2-workspace` | `@click="mobileSidebarOpen = false"` |
| BI-0098 | 动作 | `@click` | 6922 | 1 | `plan-2-workspace` | `@click="goHome()"` |
| BI-0099 | 动作 | `@click` | 6933 | 1 | `plan-2-workspace` | `@click="openSidebarPanel('files')"` |
| BI-0100 | 动作 | `@click` | 6947 | 1 | `plan-2-workspace` | `@click="openSidebarPanel('search')"` |
| BI-0101 | 动作 | `@click` | 6969 | 1 | `plan-2-workspace` | `@click="openSidebarPanel('tags')"` |
| BI-0102 | 动作 | `@click` | 6991 | 1 | `plan-2-workspace` | `@click="openSidebarPanel('outline')"` |
| BI-0103 | 动作 | `@click` | 7016 | 1 | `plan-2-workspace` | `@click="openSidebarPanel('shared')"` |
| BI-0104 | 动作 | `@click` | 7044 | 1 | `plan-2-workspace` | `@click="openStoryWorkspace()"` |
| BI-0105 | 动作 | `@click` | 7061 | 1 | `plan-2-workspace` | `@click="openStorySidebarPanel('world')"` |
| BI-0106 | 动作 | `@click` | 7076 | 1 | `plan-2-workspace` | `@click="openStorySidebarPanel('entities')"` |
| BI-0107 | 动作 | `@click` | 7092 | 1 | `plan-2-workspace` | `@click="openStorySidebarPanel('relations')"` |
| BI-0108 | 动作 | `@click` | 7109 | 1 | `plan-2-workspace` | `@click="openStorySidebarPanel('threads')"` |
| BI-0109 | 动作 | `@click` | 7131 | 1 | `plan-2-workspace` | `@click="openStorySidebarPanel('rag')"` |
| BI-0110 | 动作 | `@click` | 7146 | 1 | `plan-2-workspace` | `@click="openStoryGraph('unified')"` |
| BI-0111 | 动作 | `@click` | 7175 | 1 | `plan-2-workspace` | `@click="toggleSidebarPanel()"` |
| BI-0112 | 动作 | `@click` | 7196 | 1 | `plan-2-workspace` | `@click="openSidebarPanel('settings')"` |
| BI-0113 | 动作 | `@click` | 7223 | 1 | `plan-2-workspace` | `@click="dropdownTargetFolder = null; toggleNewDropdown($event)"` |
| BI-0114 | 动作 | `@click` | 7239 | 1 | `plan-2-workspace` | `<button type="button" class="mt-3 w-full rounded px-2 py-1.5 text-xs font-medium" style="background-color: var(--accent-primary); color: white;" @click="openSto` |
| BI-0115 | 动作 | `@click` | 7246 | 1 | `plan-2-workspace` | `<button type="button" class="flex min-w-0 flex-1 items-center gap-1.5 text-left text-sm font-semibold" @click="toggleProjectRoot()" :aria-expanded="projectRootE` |
| BI-0116 | 动作 | `@click` | 7251 | 1 | `plan-2-workspace` | `<button type="button" class="btn btn-ghost btn-icon btn-sm" @click.stop="openCreateNameModal('note', '')" :title="t('sidebar.new_note')" :aria-label="t('sidebar` |
| BI-0117 | 动作 | `@click` | 7258 | 1 | `plan-2-workspace` | `@click="favoritesExpanded = !favoritesExpanded"` |
| BI-0118 | 动作 | `@click` | 7278 | 1 | `plan-2-workspace` | `@click="loadNote(fav.path)"` |
| BI-0119 | 动作 | `@click` | 7291 | 1 | `plan-2-workspace` | `@click.stop="toggleFavorite(fav.path)"` |
| BI-0120 | 动作 | `@click` | 7311 | 1 | `plan-2-workspace` | `@click="cycleSortMode()"` |
| BI-0121 | 动作 | `@click` | 7320 | 1 | `plan-2-workspace` | `@click="expandAllFolders()"` |
| BI-0122 | 动作 | `@click` | 7329 | 1 | `plan-2-workspace` | `@click="collapseAllFolders()"` |
| BI-0123 | 动作 | `@click` | 7443 | 1 | `plan-3b-story-panels` | `<button type="button" class="mt-3 w-full rounded px-2 py-1.5 text-xs font-medium text-white" style="background: var(--accent-primary);" @click="openStoryProject` |
| BI-0124 | 动作 | `@click` | 7460 | 1 | `plan-3b-story-panels` | `…--accent-primary); border: 1px solid var(--border-primary);" @click="openStoryEntryDocument('world')" :disabled="storySidebarBu…` |
| BI-0125 | 动作 | `@click` | 7480 | 1 | `plan-3b-story-panels` | `…d var(--error);" :disabled="storyDeleteBusyId === entity.id" @click="deleteStoryEntity(entity)" x-text="storyDeleteBusyId === e…` |
| BI-0126 | 动作 | `@click` | 7502 | 1 | `plan-3b-story-panels` | `<button type="button" class="mt-3 w-full rounded px-2 py-1.5 text-xs font-medium text-white" style="background: var(--accent-primary);" @click="openStoryProject` |
| BI-0127 | 动作 | `@click` | 7513 | 1 | `plan-3b-story-panels` | `…--accent-primary); border: 1px solid var(--border-primary);" @click="openStoryEntryDocument('entities')" :disabled="storySideba…` |
| BI-0128 | 动作 | `@click` | 7514 | 1 | `plan-3b-story-panels` | `<button type="button" class="mt-2 w-full rounded px-2 py-1.5 text-xs" style="color: var(--text-secondary); border: 1px solid var(--border-primary);" @click="ope` |
| BI-0129 | 动作 | `@click` | 7534 | 1 | `plan-3b-story-panels` | `…d var(--error);" :disabled="storyDeleteBusyId === entity.id" @click="deleteStoryEntity(entity)" x-text="storyDeleteBusyId === e…` |
| BI-0130 | 动作 | `@click` | 7556 | 1 | `plan-3b-story-panels` | `<button type="button" class="mt-3 w-full rounded px-2 py-1.5 text-xs font-medium text-white" style="background: var(--accent-primary);" @click="openStoryProject` |
| BI-0131 | 动作 | `@click` | 7567 | 1 | `plan-3b-story-panels` | `…--accent-primary); border: 1px solid var(--border-primary);" @click="openStoryEntryDocument('relations')" :disabled="storySideb…` |
| BI-0132 | 动作 | `@click` | 7568 | 1 | `plan-3b-story-panels` | `<button type="button" class="mt-2 w-full rounded px-2 py-1.5 text-xs" style="color: var(--text-secondary); border: 1px solid var(--border-primary);" @click="ope` |
| BI-0133 | 动作 | `@click` | 7585 | 1 | `plan-3b-story-panels` | `…--error);" :disabled="storyDeleteBusyId === relationship.id" @click="deleteStoryRelationship(relationship)" x-text="storyDelete…` |
| BI-0134 | 动作 | `@click` | 7607 | 1 | `plan-3b-story-panels` | `<button type="button" class="mt-3 w-full rounded px-2 py-1.5 text-xs font-medium text-white" style="background: var(--accent-primary);" @click="openStoryProject` |
| BI-0135 | 动作 | `@click` | 7618 | 1 | `plan-3b-story-panels` | `…--accent-primary); border: 1px solid var(--border-primary);" @click="openStoryEntryDocument('threads')" :disabled="storySidebar…` |
| BI-0136 | 动作 | `@click` | 7619 | 1 | `plan-3b-story-panels` | `<button type="button" class="mt-2 w-full rounded px-2 py-1.5 text-xs" style="color: var(--text-secondary); border: 1px solid var(--border-primary);" @click="ope` |
| BI-0137 | 动作 | `@click` | 7649 | 1 | `plan-3b-story-panels` | `<button type="button" class="mt-3 w-full rounded px-2 py-1.5 text-xs font-medium text-white" style="background: var(--accent-primary);" @click="openStoryProject` |
| BI-0138 | 动作 | `@click` | 7661 | 1 | `plan-3b-story-panels` | `<button type="button" class="w-full rounded px-2 py-1.5 text-xs" style="color: var(--text-secondary); border: 1px solid var(--border-primary);" @click="openStor` |
| BI-0139 | 动作 | `@click` | 7679 | 1 | `plan-3b-story-panels` | `<button type="button" class="mt-3 w-full rounded px-2 py-1.5 text-xs font-medium text-white" style="background: var(--accent-primary);" @click="openStoryProject` |
| BI-0140 | 动作 | `@click` | 7690 | 1 | `plan-3b-story-panels` | `…--accent-primary); border: 1px solid var(--border-primary);" @click="openStoryGraph('unified')" x-text="t('story.sidebar_open_g…` |
| BI-0141 | 动作 | `@click` | 7691 | 1 | `plan-3b-story-panels` | `<button type="button" class="mt-2 w-full rounded px-2 py-1.5 text-xs" style="color: var(--text-secondary); border: 1px solid var(--border-primary);" @click="loa` |
| BI-0142 | 动作 | `@click` | 7723 | 1 | `plan-4-settings` | `@click="searchQuery = ''; searchResults = []; currentSearchHighlight = ''; clearSearchHighlights();"` |
| BI-0143 | 动作 | `@click` | 7742 | 1 | `plan-4-settings` | `<button @click="previousMatch()" class="px-2 py-1 rounded hover:bg-opacity-80" style="background-color: var(--bg-primary); color: var(--text-primary);" :title="` |
| BI-0144 | 动作 | `@click` | 7745 | 1 | `plan-4-settings` | `<button @click="nextMatch()" class="px-2 py-1 rounded hover:bg-opacity-80" style="background-color: var(--bg-primary); color: var(--text-primary);" :title="t('s` |
| BI-0145 | 动作 | `@click` | 7761 | 1 | `plan-4-settings` | `@click="openItem(note.path, note.type, searchQuery)"` |
| BI-0146 | 动作 | `@click` | 7809 | 1 | `plan-4-settings` | `@click="clearTagFilters()"` |
| BI-0147 | 动作 | `@click` | 7829 | 1 | `plan-4-settings` | `@click="toggleTag(tag)"` |
| BI-0148 | 动作 | `@click` | 7862 | 1 | `plan-4-settings` | `@click="openItem(note.path, note.type)"` |
| BI-0149 | 动作 | `@click` | 7896 | 1 | `plan-4-settings` | `@click="scrollToHeading(heading)"` |
| BI-0150 | 动作 | `@click` | 7940 | 1 | `plan-4-settings` | `@click="navigateToBacklink(bl.path)"` |
| BI-0151 | 动作 | `@click` | 8005 | 1 | `plan-4-settings` | `@click="openItem(item.path, 'note')"` |
| BI-0152 | 动作 | `@click` | 8055 | 1 | `plan-4-settings` | `…rd' ? 'true' : null" aria-controls="settings-workspace-card" @click="scrollSettingsTo('settings-workspace-card')" x-text="t('se…` |
| BI-0153 | 动作 | `@click` | 8056 | 1 | `plan-4-settings` | `…ngs-ai-api' ? 'true' : null" aria-controls="settings-ai-api" @click="scrollSettingsTo('settings-ai-api')" x-text="t('settings.n…` |
| BI-0154 | 动作 | `@click` | 8057 | 1 | `plan-4-settings` | `…c-rag' ? 'true' : null" aria-controls="settings-agentic-rag" @click="scrollSettingsTo('settings-agentic-rag')" x-text="t('setti…` |
| BI-0155 | 动作 | `@click` | 8058 | 1 | `plan-4-settings` | `…'settings-rag' ? 'true' : null" aria-controls="settings-rag" @click="scrollSettingsTo('settings-rag')" x-text="t('settings.nav_…` |
| BI-0156 | 动作 | `@click` | 8059 | 1 | `plan-4-settings` | `…? 'true' : null" aria-controls="settings-device-preferences" @click="scrollSettingsTo('settings-device-preferences')" x-text="t…` |
| BI-0157 | 动作 | `@click` | 8060 | 1 | `plan-4-settings` | `…'true' : null" aria-controls="settings-creation-preferences" @click="scrollSettingsTo('settings-creation-preferences')" x-text=…` |
| BI-0158 | 动作 | `@click` | 8061 | 1 | `plan-4-settings` | `…us' ? 'true' : null" aria-controls="settings-backend-status" @click="scrollSettingsTo('settings-backend-status')" x-text="t('se…` |
| BI-0159 | 动作 | `@click` | 8083 | 1 | `plan-4-settings` | `<button type="button" class="rounded px-2 py-1 text-xs font-medium" style="background-color: var(--accent-primary); color: white;" @click="openStoryWorkspace()"` |
| BI-0160 | 动作 | `@click` | 8084 | 1 | `plan-4-settings` | `<button type="button" class="rounded px-2 py-1 text-xs" style="color: var(--text-secondary); border: 1px solid var(--border-primary);" @click="openStoryTools('j` |
| BI-0161 | 动作 | `@click` | 8092 | 1 | `plan-4-settings` | `<button type="button" class="mt-2 w-full rounded px-2 py-1.5 text-xs font-medium" style="background-color: var(--accent-primary); color: white;" @click="openSto` |
| BI-0162 | 动作 | `@click` | 8130 | 1 | `plan-4-settings` | `<button type="button" class="mt-2 rounded px-2 py-1 text-xs" style="color: var(--text-primary); border: 1px solid var(--border-primary);" @click="loadSettingsPa` |
| BI-0163 | 动作 | `@click` | 8167 | 1 | `plan-4-settings` | `<button type="button" class="rounded px-2 py-1 text-xs" style="color: var(--accent-primary); border: 1px solid var(--border-primary);" @click="refreshStoryModel` |
| BI-0164 | 动作 | `@click` | 8239 | 1 | `plan-4-settings` | `<button type="button" class="mt-2 rounded px-2 py-1 text-xs" style="color: var(--text-primary); border: 1px solid var(--border-primary);" @click="loadSettingsPa` |
| BI-0165 | 动作 | `@click` | 8283 | 1 | `plan-4-settings` | `…--accent-primary); border: 1px solid var(--border-primary);" @click="refreshStoryAgenticRagModels()" :disabled="storyAgenticRag…` |
| BI-0166 | 动作 | `@click` | 8327 | 1 | `plan-4-settings` | `<button type="button" class="mt-2 rounded px-2 py-1 text-xs" style="color: var(--text-primary); border: 1px solid var(--border-primary);" @click="loadSettingsPa` |
| BI-0167 | 动作 | `@click` | 8386 | 1 | `plan-4-settings` | `<button type="button" class="mt-2 rounded px-2 py-1 text-xs" style="color: var(--text-primary); border: 1px solid var(--border-primary);" @click="loadSettingsPa` |
| BI-0168 | 动作 | `@click` | 8494 | 1 | `plan-4-settings` | `@click="toggleSyntaxHighlight()"` |
| BI-0169 | 动作 | `@click` | 8518 | 1 | `plan-4-settings` | `@click="toggleReadableLineLength()"` |
| BI-0170 | 动作 | `@click` | 8542 | 1 | `plan-4-settings` | `@click="toggleHideUnderscoreFolders()"` |
| BI-0171 | 动作 | `@click` | 8566 | 1 | `plan-4-settings` | `@click="toggleTabInsertsTab()"` |
| BI-0172 | 动作 | `@click` | 8616 | 1 | `plan-4-settings` | `@click="toggleAutoFillNoteTitle()"` |
| BI-0173 | 动作 | `@click` | 8639 | 1 | `plan-4-settings` | `@click="toggleSmartScrollSync()"` |
| BI-0174 | 动作 | `@click` | 8674 | 1 | `plan-4-settings` | `<button type="button" class="mt-2 rounded px-2 py-1 text-xs" style="color: var(--text-primary); border: 1px solid var(--border-primary);" @click="retrySettingsB` |
| BI-0175 | 动作 | `@click` | 8765 | 1 | `plan-3b-story-panels` | `<button type="button" class="story-task-dock-control story-task-dock-control-compact story-task-dock-control-merged" @click="toggleStoryBottomStatus()" :aria-ex` |
| BI-0176 | 动作 | `@click` | 8786 | 1 | `plan-3b-story-panels` | `@click="storyBottomDetailMode = 'tasks'"` |
| BI-0177 | 动作 | `@click` | 8799 | 1 | `plan-3b-story-panels` | `@click="storyBottomDetailMode = 'stats'"` |
| BI-0178 | 动作 | `@click` | 8821 | 1 | `plan-3b-story-panels` | `<button type="button" class="btn btn-secondary story-task-dock-toggle" @click="openStoryWorkspace()">` |
| BI-0179 | 动作 | `@click` | 8825 | 1 | `plan-3b-story-panels` | `<button type="button" class="btn btn-secondary story-task-dock-toggle" @click="refreshStoryDiagnostics()">` |
| BI-0180 | 动作 | `@click` | 8829 | 1 | `plan-3b-story-panels` | `<button type="button" class="btn btn-secondary story-task-dock-toggle" @click="openStoryWorkspace()">` |
| BI-0181 | 动作 | `@click` | 8833 | 1 | `plan-3b-story-panels` | `<button type="button" class="btn btn-secondary story-task-dock-toggle" @click="openStoryTools('jobs')">` |
| BI-0182 | 动作 | `@click` | 8866 | 1 | `plan-3b-story-panels` | `<button type="button" data-graph-mode="network" class="graph-mode-button" :aria-pressed="graphFocusMode === 'network'" @click="graphFocusMode = 'network'; graph` |
| BI-0183 | 动作 | `@click` | 8867 | 1 | `plan-3b-story-panels` | `<button type="button" data-graph-mode="references" class="graph-mode-button" :aria-pressed="graphFocusMode === 'references'" @click="openReferenceGraph()" x-tex` |
| BI-0184 | 动作 | `@click` | 8876 | 1 | `plan-3b-story-panels` | `<button type="button" class="graph-toolbar-close" @click="showGraph = false" :aria-label="t('story.back')" :title="t('story.back')">` |
| BI-0185 | 动作 | `@click` | 8883 | 1 | `plan-3b-story-panels` | `<button type="button" class="graph-toolbar-reload" @click="initGraph()" x-text="t('graph.reload')"></button>` |
| BI-0186 | 动作 | `@click` | 8910 | 1 | `plan-3b-story-panels` | `<button type="button" class="graph-source-item" @click="openGraphNode(node)">` |
| BI-0187 | 动作 | `@click` | 8935 | 1 | `plan-3b-story-panels` | `…var(--bg-primary); border: 1px solid var(--border-primary);" @click="openGraphReference(item)">` |
| BI-0188 | 动作 | `@click` | 8958 | 1 | `plan-2-workspace` | `@click="mobileSidebarOpen = !mobileSidebarOpen"` |
| BI-0189 | 动作 | `@click` | 8978 | 1 | `plan-2-workspace` | `<button type="button" class="btn btn-primary btn-lg" @click="openStoryProjectCreator()" x-text="t('story.create_open_project')"></button>` |
| BI-0190 | 动作 | `@click` | 8991 | 1 | `plan-2-workspace` | `@click="dropdownTargetFolder = selectedHomepageFolder; toggleNewDropdown($event)"` |
| BI-0191 | 动作 | `@click` | 9030 | 1 | `plan-2-workspace` | `@click="goToHomepageFolder(crumb.path)"` |
| BI-0192 | 动作 | `@click` | 9053 | 1 | `plan-2-workspace` | `@click="dropdownTargetFolder = selectedHomepageFolder; toggleNewDropdown($event)"` |
| BI-0193 | 动作 | `@click` | 9071 | 1 | `plan-2-workspace` | `@click="dropdownTargetFolder = selectedHomepageFolder; toggleNewDropdown($event)"` |
| BI-0194 | 动作 | `@click` | 9085 | 1 | `plan-2-workspace` | `@click="goToHomepageFolder(folder.path)"` |
| BI-0195 | 动作 | `@click` | 9093 | 1 | `plan-2-workspace` | `@click.stop="deleteFolder(folder.path, folder.name)"` |
| BI-0196 | 动作 | `@click` | 9126 | 1 | `plan-2-workspace` | `@click="openItem(note.path, note.type)"` |
| BI-0197 | 动作 | `@click` | 9134 | 1 | `plan-2-workspace` | `@click.stop="note.type !== 'note' ? deleteMedia(note.path) : deleteNote(note.path, note.name)"` |
| BI-0198 | 动作 | `@click` | 9178 | 1 | `plan-6-editor` | `@click="mobileSidebarOpen = !mobileSidebarOpen"` |
| BI-0199 | 动作 | `@click` | 9204 | 1 | `plan-6-editor` | `@click="currentMediaType === 'drawing' ? drawingUndo() : undo()"` |
| BI-0200 | 动作 | `@click` | 9220 | 1 | `plan-6-editor` | `@click="currentMediaType === 'drawing' ? drawingRedo() : redo()"` |
| BI-0201 | 动作 | `@click` | 9237 | 1 | `plan-6-editor` | `@click="currentMedia ? deleteMedia(currentMedia) : deleteCurrentNote()"` |
| BI-0202 | 动作 | `@click` | 9266 | 1 | `plan-6-editor` | `@click="viewMode = 'edit'"` |
| BI-0203 | 动作 | `@click` | 9274 | 1 | `plan-6-editor` | `@click="viewMode = 'split'"` |
| BI-0204 | 动作 | `@click` | 9282 | 1 | `plan-6-editor` | `@click="viewMode = 'preview'"` |
| BI-0205 | 动作 | `@click` | 9297 | 1 | `plan-6-editor` | `@click="toggleFavorite()"` |
| BI-0206 | 动作 | `@click` | 9316 | 1 | `plan-6-editor` | `@click="exportToHTML()"` |
| BI-0207 | 动作 | `@click` | 9329 | 1 | `plan-6-editor` | `@click="printPreview()"` |
| BI-0208 | 动作 | `@click` | 9343 | 1 | `plan-6-editor` | `@click="copyNoteLink()"` |
| BI-0209 | 动作 | `@click` | 9363 | 1 | `plan-6-editor` | `@click="openShareModal()"` |
| BI-0210 | 动作 | `@click` | 9378 | 1 | `plan-6-editor` | `@click="toggleZenMode()"` |
| BI-0211 | 动作 | `@click` | 9406 | 1 | `plan-6-editor` | `@click="drawingTool = 'freehand'"` |
| BI-0212 | 动作 | `@click` | 9417 | 1 | `plan-6-editor` | `@click="drawingTool = 'line'"` |
| BI-0213 | 动作 | `@click` | 9428 | 1 | `plan-6-editor` | `@click="drawingTool = 'rect'"` |
| BI-0214 | 动作 | `@click` | 9439 | 1 | `plan-6-editor` | `@click="drawingTool = 'ellipse'"` |
| BI-0215 | 动作 | `@click` | 9450 | 1 | `plan-6-editor` | `@click="drawingTool = 'eraser'"` |
| BI-0216 | 动作 | `@click` | 9461 | 1 | `plan-6-editor` | `@click="drawingTool = 'eyedropper'"` |
| BI-0217 | 动作 | `@click` | 9472 | 1 | `plan-6-editor` | `@click="drawingTool = 'fill'"` |
| BI-0218 | 动作 | `@click` | 9485 | 1 | `plan-6-editor` | `@click="drawingTool = 'text'"` |
| BI-0219 | 动作 | `@click` | 9500 | 1 | `plan-6-editor` | `@click="drawingClear()"` |
| BI-0220 | 动作 | `@click` | 9572 | 1 | `plan-6-editor` | `@click="toggleStoryEditorContext()"` |
| BI-0221 | 动作 | `@click` | 9600 | 1 | `plan-6-editor` | `@click="promoteCurrentDraftToChapter()"` |
| BI-0222 | 动作 | `@click` | 9623 | 1 | `plan-6-editor` | `<button type="button" class="min-h-[40px] rounded px-3 py-1.5 text-xs" style="color: var(--text-secondary); border: 1px solid var(--border-primary);" @click="op` |
| BI-0223 | 动作 | `@click` | 9624 | 1 | `plan-6-editor` | `<button type="button" class="min-h-[40px] rounded px-3 py-1.5 text-xs" style="color: var(--text-secondary); border: 1px solid var(--border-primary);" @click="cl` |
| BI-0224 | 动作 | `@click` | 9662 | 1 | `plan-6-editor` | `…ft text-xs" style="border: 1px solid var(--border-primary);" @click="navigateStorySemantic(diagnostic)">` |
| BI-0225 | 动作 | `@click` | 9681 | 1 | `plan-6-editor` | `<button type="button" class="min-w-0 flex-1 rounded px-2 py-1.5 text-left" style="border: 1px solid var(--border-primary);" @click="openStoryEntity(entity)">` |
| BI-0226 | 动作 | `@click` | 9685 | 1 | `plan-6-editor` | `…y.entity_go_to_text')" :title="t('story.entity_go_to_text')" @click="focusStoryEntityMention(entity)" x-text="t('story.entity_g…` |
| BI-0227 | 动作 | `@click` | 9686 | 1 | `plan-6-editor` | `…entity_focus_agent')" :title="t('story.entity_focus_agent')" @click="focusStoryEntityForAgent(entity)" x-text="t('story.entity_…` |
| BI-0228 | 动作 | `@click` | 9709 | 1 | `plan-6-editor` | `<button type="button" class="shrink-0 rounded px-2 py-1" style="color: var(--accent-primary); border: 1px solid var(--border-primary);" @click="openStoryWorkspa` |
| BI-0229 | 动作 | `@click` | 9715 | 1 | `plan-6-editor` | `<button @click="formatText('bold')" class="format-btn" :title="t('format.bold') + ' (Ctrl+B)'">` |
| BI-0230 | 动作 | `@click` | 9718 | 1 | `plan-6-editor` | `<button @click="formatText('italic')" class="format-btn" :title="t('format.italic') + ' (Ctrl+I)'">` |
| BI-0231 | 动作 | `@click` | 9721 | 1 | `plan-6-editor` | `<button @click="formatText('strikethrough')" class="format-btn" :title="t('format.strikethrough')">` |
| BI-0232 | 动作 | `@click` | 9725 | 1 | `plan-6-editor` | `<button @click="formatText('heading')" class="format-btn" :title="t('format.heading')">` |
| BI-0233 | 动作 | `@click` | 9728 | 1 | `plan-6-editor` | `<button @click="formatText('link')" class="format-btn" :title="t('format.link') + ' (Ctrl+K)'">` |
| BI-0234 | 动作 | `@click` | 9731 | 1 | `plan-6-editor` | `<button @click="formatText('image')" class="format-btn" :title="t('format.image')">` |
| BI-0235 | 动作 | `@click` | 9735 | 1 | `plan-6-editor` | `<button @click="formatText('code')" class="format-btn" :title="t('format.code')">` |
| BI-0236 | 动作 | `@click` | 9738 | 1 | `plan-6-editor` | `<button @click="formatText('codeblock')" class="format-btn" :title="t('format.codeblock')">` |
| BI-0237 | 动作 | `@click` | 9741 | 1 | `plan-6-editor` | `<button @click="formatText('quote')" class="format-btn" :title="t('format.quote')">` |
| BI-0238 | 动作 | `@click` | 9745 | 1 | `plan-6-editor` | `<button @click="formatText('bullet')" class="format-btn" :title="t('format.bullet_list')">` |
| BI-0239 | 动作 | `@click` | 9748 | 1 | `plan-6-editor` | `<button @click="formatText('numbered')" class="format-btn" :title="t('format.numbered_list')">` |
| BI-0240 | 动作 | `@click` | 9751 | 1 | `plan-6-editor` | `<button @click="formatText('checkbox')" class="format-btn" :title="t('format.checkbox')">` |
| BI-0241 | 动作 | `@click` | 9754 | 1 | `plan-6-editor` | `<button @click="formatText('table')" class="format-btn" :title="t('format.table') + ' (Ctrl+Alt+T)'">` |
| BI-0242 | 动作 | `@click` | 9777 | 1 | `plan-6-editor` | `<button type="button" class="editor-semantic-gutter-link" @click="openStoryWorkspace()" x-text="t('story.open_workspace')"></button>` |
| BI-0243 | 动作 | `@click` | 9841 | 1 | `plan-6-editor` | `@click="metadataExpanded = true"` |
| BI-0244 | 动作 | `@click` | 9853 | 1 | `plan-6-editor` | `@click.stop="toggleTag(tag.toLowerCase())"` |
| BI-0245 | 动作 | `@click` | 9870 | 1 | `plan-6-editor` | `<span style="color: var(--text-primary);" x-html="field.valueHtml" @click="field.isUrl && $event.stopPropagation()"></span>` |
| BI-0246 | 动作 | `@click` | 9886 | 1 | `plan-6-editor` | `@click="metadataExpanded = false"` |
| BI-0247 | 动作 | `@click` | 9905 | 1 | `plan-6-editor` | `<button type="button" class="cursor-pointer" @click="toggleTag(tag.toLowerCase())" x-text="'#' + tag" :aria-label="t('tags.filter_by', { tag: tag, count: '' })"` |
| BI-0248 | 动作 | `@click` | 9906 | 1 | `plan-6-editor` | `<button type="button" class="opacity-70 hover:opacity-100" @click="removeCurrentNoteTag(tag)" :aria-label="t('tags.remove', { tag: tag })" :title="t('tags.remov` |
| BI-0249 | 动作 | `@click` | 9948 | 1 | `plan-6-editor` | `@click="handlePreviewClick($event)"` |
| BI-0250 | 动作 | `@click` | 10086 | 1 | `plan-6-editor` | `@click="statsExpanded = true"` |
| BI-0251 | 动作 | `@click` | 10120 | 1 | `plan-6-editor` | `@click="statsExpanded = false"` |
| BI-0252 | 动作 | `@click` | 10231 | 1 | `plan-2-workspace` | `@click.outside="closeDropdown()"` |
| BI-0253 | 动作 | `@click` | 10248 | 1 | `plan-2-workspace` | `@click="createChapterNote()"` |
| BI-0254 | 动作 | `@click` | 10260 | 1 | `plan-2-workspace` | `@click="openStoryProjectCreator()"` |
| BI-0255 | 动作 | `@click` | 10272 | 1 | `plan-2-workspace` | `@click="createNewDrawing()"` |
| BI-0256 | 动作 | `@click` | 10285 | 1 | `plan-2-workspace` | `@click="createNote()"` |
| BI-0257 | 动作 | `@click` | 10296 | 1 | `plan-2-workspace` | `@click="createFolder()"` |
| BI-0258 | 动作 | `@click` | 10307 | 1 | `plan-2-workspace` | `@click.stop="openTemplateModal()"` |
| BI-0259 | 动作 | `@click` | 10321 | 1 | `plan-2-workspace` | `@click.self="showTemplateModal = false; selectedTemplate = ''; newTemplateNoteName = ''"` |
| BI-0260 | 动作 | `@click` | 10328 | 1 | `plan-2-workspace` | `@click.stop>` |
| BI-0261 | 动作 | `@click` | 10383 | 1 | `plan-2-workspace` | `@click="createNoteFromTemplate()"` |
| BI-0262 | 动作 | `@click` | 10394 | 1 | `plan-2-workspace` | `@click="showTemplateModal = false; selectedTemplate = ''; newTemplateNoteName = ''"` |
| BI-0263 | 动作 | `@click` | 10408 | 1 | `plan-2-workspace` | `@click.self="cancelCreateNameModal()"` |
| BI-0264 | 动作 | `@click` | 10415 | 1 | `plan-2-workspace` | `@click.stop>` |
| BI-0265 | 动作 | `@click` | 10434 | 1 | `plan-2-workspace` | `@click="submitCreateNameModal()"` |
| BI-0266 | 动作 | `@click` | 10443 | 1 | `plan-2-workspace` | `@click="cancelCreateNameModal()"` |
| BI-0267 | 动作 | `@click` | 10456 | 1 | `plan-2-workspace` | `@click.self="cancelRenameFolderModal()"` |
| BI-0268 | 动作 | `@click` | 10463 | 1 | `plan-2-workspace` | `@click.stop>` |
| BI-0269 | 动作 | `@click` | 10482 | 1 | `plan-2-workspace` | `@click="submitRenameFolderModal()"` |
| BI-0270 | 动作 | `@click` | 10491 | 1 | `plan-2-workspace` | `@click="cancelRenameFolderModal()"` |
| BI-0271 | 动作 | `@click` | 10504 | 1 | `plan-2-workspace` | `@click.self="confirmModalCancel()"` |
| BI-0272 | 动作 | `@click` | 10512 | 1 | `plan-2-workspace` | `@click.stop` |
| BI-0273 | 动作 | `@click` | 10522 | 1 | `plan-2-workspace` | `@click="confirmModalCancel()"` |
| BI-0274 | 动作 | `@click` | 10531 | 1 | `plan-2-workspace` | `@click="confirmModalConfirm()"` |
| BI-0275 | 动作 | `@click` | 10544 | 1 | `plan-2-workspace` | `@click.self="closeQuickSwitcher()"` |
| BI-0276 | 动作 | `@click` | 10552 | 1 | `plan-2-workspace` | `@click.stop>` |
| BI-0277 | 动作 | `@click` | 10574 | 1 | `plan-2-workspace` | `<div @click="selectQuickSwitcherNote(note)"` |
| BI-0278 | 动作 | `@click` | 10611 | 1 | `plan-4-settings` | `@click.self="closeShareModal()"` |
| BI-0279 | 动作 | `@click` | 10618 | 1 | `plan-4-settings` | `@click.stop>` |
| BI-0280 | 动作 | `@click` | 10665 | 1 | `plan-4-settings` | `@click="createShareLink()"` |
| BI-0281 | 动作 | `@click` | 10695 | 1 | `plan-4-settings` | `@click="copyShareLink()"` |
| BI-0282 | 动作 | `@click` | 10724 | 1 | `plan-4-settings` | `@click="updateShareLinkSlug()"` |
| BI-0283 | 动作 | `@click` | 10738 | 1 | `plan-4-settings` | `@click="showShareQR = !showShareQR"` |
| BI-0284 | 动作 | `@click` | 10769 | 1 | `plan-4-settings` | `@click="revokeShareLink()"` |
| BI-0285 | 动作 | `@click` | 10782 | 1 | `plan-4-settings` | `@click="closeShareModal()"` |
| BI-0286 | 动作 | `@click` | 10799 | 1 | `plan-2-workspace` | `@click="mobileFilesTabClick()"` |
| BI-0287 | 动作 | `@click` | 10811 | 1 | `plan-2-workspace` | `@click="activePanel = 'search'; mobileSidebarOpen = true;"` |
| BI-0288 | 动作 | `@click` | 10831 | 1 | `plan-2-workspace` | `@click="activePanel = 'tags'; mobileSidebarOpen = true;"` |
| BI-0289 | 动作 | `@click` | 10851 | 1 | `plan-2-workspace` | `@click="openStoryWorkspace(); mobileSidebarOpen = false;"` |
| BI-0290 | 动作 | `@click` | 10863 | 1 | `plan-2-workspace` | `@click="openStoryGraph('documents'); mobileSidebarOpen = false;"` |
| BI-0291 | 动作 | `@click` | 10875 | 1 | `plan-2-workspace` | `@click="activePanel = 'settings'; mobileSidebarOpen = true;"` |
| BI-0292 | 键盘 | `@keydown` | 5958 | 2 | `plan-4-settings` | `…x solid var(--border-primary);" @click="selectStoryJob(job)" @keydown.enter="selectStoryJob(job)" @keydown.space.prevent="selectStoryJo…` |
| BI-0293 | 键盘 | `@keydown` | 6049 | 1 | `plan-5-agent` | `@keydown.escape="closeAgentPanel()"` |
| BI-0294 | 键盘 | `@keydown` | 6340 | 1 | `plan-5-agent` | `…ion' ? 'agent-question-' + agentInteractionKey(item) : null" @keydown.enter.prevent="resolveAgentInteraction(turn, null, item)">` |
| BI-0295 | 键盘 | `@keydown` | 6451 | 1 | `plan-5-agent` | `@keydown="agentSendOnKeydown($event)"` |
| BI-0296 | 键盘 | `@keydown` | 8495 | 1 | `plan-4-settings` | `@keydown.enter.prevent="toggleSyntaxHighlight()"` |
| BI-0297 | 键盘 | `@keydown` | 8496 | 1 | `plan-4-settings` | `@keydown.space.prevent="toggleSyntaxHighlight()"` |
| BI-0298 | 键盘 | `@keydown` | 8519 | 1 | `plan-4-settings` | `@keydown.enter.prevent="toggleReadableLineLength()"` |
| BI-0299 | 键盘 | `@keydown` | 8520 | 1 | `plan-4-settings` | `@keydown.space.prevent="toggleReadableLineLength()"` |
| BI-0300 | 键盘 | `@keydown` | 8543 | 1 | `plan-4-settings` | `@keydown.enter.prevent="toggleHideUnderscoreFolders()"` |
| BI-0301 | 键盘 | `@keydown` | 8544 | 1 | `plan-4-settings` | `@keydown.space.prevent="toggleHideUnderscoreFolders()"` |
| BI-0302 | 键盘 | `@keydown` | 8567 | 1 | `plan-4-settings` | `@keydown.enter.prevent="toggleTabInsertsTab()"` |
| BI-0303 | 键盘 | `@keydown` | 8568 | 1 | `plan-4-settings` | `@keydown.space.prevent="toggleTabInsertsTab()"` |
| BI-0304 | 键盘 | `@keydown` | 8617 | 1 | `plan-4-settings` | `@keydown.enter.prevent="toggleAutoFillNoteTitle()"` |
| BI-0305 | 键盘 | `@keydown` | 8618 | 1 | `plan-4-settings` | `@keydown.space.prevent="toggleAutoFillNoteTitle()"` |
| BI-0306 | 键盘 | `@keydown` | 8640 | 1 | `plan-4-settings` | `@keydown.enter.prevent="toggleSmartScrollSync()"` |
| BI-0307 | 键盘 | `@keydown` | 8641 | 1 | `plan-4-settings` | `@keydown.space.prevent="toggleSmartScrollSync()"` |
| BI-0308 | 键盘 | `@keydown` | 8881 | 1 | `plan-3b-story-panels` | `<input x-model="graphQuery" @keydown.enter.prevent="initGraph()" :placeholder="t('graph.query_placeholder')" :aria-label="t('graph.query_placeholder')">` |
| BI-0309 | 键盘 | `@keydown` | 8882 | 1 | `plan-3b-story-panels` | `<input x-model="graphTagFilter" @keydown.enter.prevent="initGraph()" :placeholder="t('graph.tag_placeholder')" :aria-label="t('graph.tag_placeholder')">` |
| BI-0310 | 键盘 | `@keydown` | 9800 | 1 | `plan-6-editor` | `@keydown.enter="handleEditorEnterKey($event)"` |
| BI-0311 | 键盘 | `@keydown` | 9801 | 1 | `plan-6-editor` | `@keydown.tab="handleTabKey($event)"` |
| BI-0312 | 键盘 | `@keydown` | 10044 | 1 | `plan-6-editor` | `@keydown.enter.prevent="drawingTextCommit()"` |
| BI-0313 | 键盘 | `@keydown` | 10045 | 1 | `plan-6-editor` | `@keydown.escape.prevent="drawingTextCancel()"` |
| BI-0314 | 键盘 | `@keydown` | 10322 | 1 | `plan-2-workspace` | `@keydown.escape.window="showTemplateModal && (showTemplateModal = false, selectedTemplate = '', newTemplateNoteName = '')"` |
| BI-0315 | 键盘 | `@keydown` | 10359 | 1 | `plan-2-workspace` | `@keydown.enter="createNoteFromTemplate()"` |
| BI-0316 | 键盘 | `@keydown` | 10409 | 1 | `plan-2-workspace` | `@keydown.escape.window="showCreateNameModal && cancelCreateNameModal()"` |
| BI-0317 | 键盘 | `@keydown` | 10427 | 1 | `plan-2-workspace` | `@keydown.enter="submitCreateNameModal()"` |
| BI-0318 | 键盘 | `@keydown` | 10457 | 1 | `plan-2-workspace` | `@keydown.escape.window="showRenameFolderModal && cancelRenameFolderModal()"` |
| BI-0319 | 键盘 | `@keydown` | 10475 | 1 | `plan-2-workspace` | `@keydown.enter="submitRenameFolderModal()"` |
| BI-0320 | 键盘 | `@keydown` | 10505 | 1 | `plan-2-workspace` | `@keydown.escape.window="showConfirmModal && confirmModalCancel()"` |
| BI-0321 | 键盘 | `@keydown` | 10506 | 1 | `plan-2-workspace` | `@keydown.enter.window="if (showConfirmModal) { $event.preventDefault(); confirmModalConfirm(); }"` |
| BI-0322 | 键盘 | `@keydown` | 10545 | 1 | `plan-2-workspace` | `@keydown.escape.window="showQuickSwitcher && closeQuickSwitcher()"` |
| BI-0323 | 键盘 | `@keydown` | 10559 | 1 | `plan-2-workspace` | `@keydown="handleQuickSwitcherKeydown($event)"` |
| BI-0324 | 键盘 | `@keydown` | 10612 | 1 | `plan-4-settings` | `@keydown.escape.window="showShareModal && closeShareModal()"` |
| BI-0325 | 键盘 | `@keydown` | 10647 | 1 | `plan-4-settings` | `@keydown.enter.prevent="canSubmitShareLink() && createShareLink()"` |
| BI-0326 | 键盘 | `@keydown` | 10687 | 1 | `plan-4-settings` | `@keydown.enter.prevent="updateShareLinkSlug()"` |
| BI-0327 | 动作 | `@submit` | 5424 | 1 | `plan-2-workspace` | `<form class="rounded border p-5 space-y-4" style="background: var(--bg-secondary); border-color: var(--border-primary);" @submit.prevent="createStoryProject()">` |
| BI-0328 | 动作 | `@submit` | 5509 | 1 | `plan-3a-story-state` | `<form data-legacy-chapter-list="true" class="p-4 grid gap-2 sm:grid-cols-[1.2fr_1fr_9rem_auto]" @submit.prevent="createStoryChapter()">` |
| BI-0329 | 动作 | `@submit` | 5581 | 1 | `plan-3a-story-state` | `<form class="mt-4 grid gap-2 sm:grid-cols-[1fr_1fr_auto]" @submit.prevent="previewStoryRefactor()" x-show="storySemanticAnalysis && storySemanticReferences().le` |
| BI-0330 | 动作 | `@submit` | 5614 | 1 | `plan-3a-story-state` | `<form class="p-4 space-y-3" @submit.prevent="saveStoryEntity()">` |
| BI-0331 | 动作 | `@submit` | 5749 | 1 | `plan-3a-story-state` | `<form class="p-4 flex flex-col sm:flex-row gap-2" @submit.prevent="createStoryCommit()">` |
| BI-0332 | 动作 | `@submit` | 5874 | 1 | `plan-4-settings` | `<form class="p-4 flex flex-col gap-2 sm:flex-row" @submit.prevent="searchStoryRag()">` |
| BI-0333 | 动作 | `@submit` | 5902 | 1 | `plan-4-settings` | `<form class="p-3 space-y-2" @submit.prevent="previewStoryContext()">` |
| BI-0334 | 动作 | `@submit` | 5943 | 1 | `plan-4-settings` | `<form class="p-4 space-y-3" @submit.prevent="createStoryJob()">` |
| BI-0335 | 动作 | `@submit` | 5981 | 1 | `plan-4-settings` | `….backup_description')"></p></div><form class="p-4 space-y-3" @submit.prevent="createStoryBackup()"><label class="block text-sm font-medi…` |
| BI-0336 | 动作 | `@submit` | 5982 | 1 | `plan-4-settings` | `…restore_description')"></p></div><form class="p-4 space-y-3" @submit.prevent="restoreStoryBackup()"><input x-model="storyRestoreDraft.pa…` |
| BI-0337 | 动作 | `@submit` | 5986 | 1 | `plan-4-settings` | `…'story.data_description')"></p><form class="mt-3 flex gap-2" @submit.prevent="searchStoryData()"><input x-model="storySearchQuery" class…` |
| BI-0338 | 动作 | `@submit` | 5988 | 1 | `plan-4-settings` | `…xt="t('story.facts')"></h3></div><form class="p-4 space-y-2" @submit.prevent="createStoryFact()"><select x-model="storyDataDraft.subject…` |
| BI-0339 | 动作 | `@submit` | 5989 | 1 | `plan-4-settings` | `…="t('story.threads')"></h3></div><form class="p-4 space-y-2" @submit.prevent="createStoryThread()"><input x-model="storyThreadDraft.titl…` |
| BI-0340 | 动作 | `@submit` | 6377 | 1 | `plan-5-agent` | `<form class="agent-composer" @submit.prevent="sendAgentMessage()">` |
| BI-0341 | 动作 | `@submit` | 6621 | 1 | `plan-2-workspace` | `<form class="px-3 pb-3 space-y-2" @submit.prevent="saveStoryProject()">` |
| BI-0342 | 动作 | `@submit` | 6654 | 1 | `plan-3b-story-panels` | `<form class="px-3 pb-3 space-y-2" @submit.prevent="createStoryEntity()">` |
| BI-0343 | 动作 | `@submit` | 6704 | 1 | `plan-3b-story-panels` | `<form class="px-3 pb-3 space-y-2" @submit.prevent="createStoryRelationship()">` |
| BI-0344 | 动作 | `@submit` | 7655 | 1 | `plan-3b-story-panels` | `<form @submit.prevent="searchStoryRag()" class="space-y-2">` |
| BI-0345 | 动作 | `@submit` | 8134 | 1 | `plan-4-settings` | `<form class="space-y-3" @submit.prevent="saveStoryModelSettings()">` |
| BI-0346 | 动作 | `@submit` | 8243 | 1 | `plan-4-settings` | `<form class="space-y-3" @submit.prevent="saveStoryAgenticRagSettings()">` |
| BI-0347 | 动作 | `@submit` | 8331 | 1 | `plan-4-settings` | `<form class="space-y-3" @submit.prevent="saveStoryRagSettings()">` |
| BI-0348 | 动作 | `@submit` | 8390 | 1 | `plan-4-settings` | `<form class="space-y-3" @submit.prevent="saveStoryEmbeddingSettings()">` |
| BI-0349 | 动作 | `@submit` | 8433 | 1 | `plan-4-settings` | `<form class="space-y-3" @submit.prevent="saveStoryRerankerSettings()">` |
| BI-0350 | 动作 | `@submit` | 9911 | 1 | `plan-6-editor` | `<form class="mt-2 flex gap-1.5" @submit.prevent="addCurrentNoteTag()">` |
| BI-0351 | 表单 | `@change` | 5796 | 1 | `plan-3a-story-state` | `…r(--border-primary);" x-model="storyWorkflow.deliveryFormat" @change="previewStoryDelivery()">` |
| BI-0352 | 表单 | `@change` | 6401 | 1 | `plan-5-agent` | `@change="switchAgentSession(agentSessionChoice)"` |
| BI-0353 | 表单 | `@change` | 6417 | 1 | `plan-5-agent` | `@change="changeAgentAuthorizationMode($event.target.value)"` |
| BI-0354 | 表单 | `@change` | 6539 | 1 | `plan-2-workspace` | `<select id="story-project-gate-select" x-model="storyProjectId" @change="openStoryProject($event.target.value)" class="w-full rounded px-2 py-2 text-sm" style="` |
| BI-0355 | 表单 | `@change` | 6622 | 1 | `plan-2-workspace` | `<select x-model="storyProjectId" @change="openStoryProject($event.target.value)" class="w-full rounded px-2 py-2 text-sm" style="background: var(--bg-primary); ` |
| BI-0356 | 表单 | `@change` | 8137 | 1 | `plan-4-settings` | `<select id="settings-ai-provider" x-model="storyModelDraft.provider" @change="handleStoryModelProviderChange()" class="w-full rounded px-2 py-1.5 text-sm" style` |
| BI-0357 | 表单 | `@change` | 8157 | 1 | `plan-4-settings` | `<select id="settings-ai-model" x-model="storyModelDraft.model" @change="handleStoryModelSelectionChange()" class="w-full rounded px-2 py-1.5 text-sm" style="bac` |
| BI-0358 | 表单 | `@change` | 8164 | 1 | `plan-4-settings` | `<input id="settings-ai-model" x-model="storyModelDraft.model" @change="handleStoryModelSelectionChange()" class="w-full rounded px-2 py-1.5 text-sm" style="back` |
| BI-0359 | 表单 | `@change` | 8253 | 1 | `plan-4-settings` | `<select id="settings-agentic-rag-provider" x-model="storyAgenticRagDraft.provider" @change="handleStoryAgenticRagProviderChange()" class="w-full rounded px-2 py` |
| BI-0360 | 表单 | `@change` | 8273 | 1 | `plan-4-settings` | `<select id="settings-agentic-rag-model" x-model="storyAgenticRagDraft.model" @change="handleStoryAgenticRagModelChange()" class="w-full rounded px-2 py-1.5 text` |
| BI-0361 | 表单 | `@change` | 8280 | 1 | `plan-4-settings` | `<input id="settings-agentic-rag-model" x-model="storyAgenticRagDraft.model" @change="handleStoryAgenticRagModelChange()" class="w-full rounded px-2 py-1.5 text-` |
| BI-0362 | 表单 | `@change` | 8393 | 1 | `plan-4-settings` | `<select id="settings-embedding-provider" x-model="storyEmbeddingDraft.provider" @change="normalizeStoryEmbeddingDraft()" class="w-full rounded px-2 py-1.5 text-` |
| BI-0363 | 表单 | `@change` | 8464 | 1 | `plan-4-settings` | `@change="setTheme(currentTheme)"` |
| BI-0364 | 表单 | `@change` | 8479 | 1 | `plan-4-settings` | `@change="changeLocale(currentLocale)"` |
| BI-0365 | 表单 | `@change` | 8597 | 1 | `plan-4-settings` | `@change="setNewButtonAction(newButtonAction)"` |
| BI-0366 | 表单 | `@change` | 8870 | 1 | `plan-3b-story-panels` | `<select id="graph-view-select" x-model="graphView" @change="initGraph()" class="graph-toolbar-view-select" :aria-label="t('graph.view')">` |
| BI-0367 | 表单 | `@change` | 9766 | 1 | `plan-6-editor` | `<input id="story-entity-highlight-toggle" type="checkbox" x-model="storyEntityHighlightEnabled" @change="persistStoryEntityHighlight()" class="rounded" :aria-la` |
| BI-0368 | 表单 | `@change` | 9769 | 1 | `plan-6-editor` | `<select id="story-entity-highlight-kind" x-show="storyEntityHighlightEnabled" x-model="storyEntityHighlightKind" @change="setStoryEntityHighlightKind(storyEntit` |
| BI-0369 | 表单 | `@change` | 10638 | 1 | `plan-4-settings` | `<input type="checkbox" x-model="shareUseRandomLink" @change="onShareRandomLinkToggle()" />` |
| BI-0370 | 表单 | `x-model` | 5427 | 1 | `plan-2-workspace` | `<input id="story-project-setup-id" x-model="storyNewProjectDraft.project_id" required pattern="[A-Za-z0-9][A-Za-z0-9._-]{0,63}" :readonly="Boolean(storyProjectC` |
| BI-0371 | 表单 | `x-model` | 5432 | 1 | `plan-2-workspace` | `<input id="story-project-setup-name" x-model="storyNewProjectDraft.name" required class="w-full rounded px-3 py-2 text-sm" style="background: var(--bg-primary);` |
| BI-0372 | 表单 | `x-model` | 5436 | 1 | `plan-2-workspace` | `<textarea id="story-project-setup-description" x-model="storyNewProjectDraft.description" rows="3" class="w-full rounded px-3 py-2 text-sm resize-y" style="back` |
| BI-0373 | 表单 | `x-model` | 5510 | 1 | `plan-3a-story-state` | `<input x-model="storyChapterDraft.note_path" class="rounded px-3 py-2 text-sm" style="background: var(--bg-primary); color: var(--text-primary); border: 1px sol` |
| BI-0374 | 表单 | `x-model` | 5511 | 1 | `plan-3a-story-state` | `<input id="legacy-story-chapter-title" x-model="storyChapterDraft.title" class="rounded px-3 py-2 text-sm" style="background: var(--bg-primary); color: var(--te` |
| BI-0375 | 表单 | `x-model` | 5512 | 1 | `plan-3a-story-state` | `<select x-model="storyChapterDraft.status" class="rounded px-3 py-2 text-sm" style="background: var(--bg-primary); color: var(--text-primary); border: 1px solid` |
| BI-0376 | 表单 | `x-model` | 5582 | 1 | `plan-3a-story-state` | `<select x-model="storyRefactorDraft.entity_id" class="rounded px-2 py-1.5 text-xs" style="background: var(--bg-primary); color: var(--text-primary); border: 1px` |
| BI-0377 | 表单 | `x-model` | 5588 | 1 | `plan-3a-story-state` | `<input x-model="storyRefactorDraft.replacement" class="rounded px-2 py-1.5 text-xs" style="background: var(--bg-primary); color: var(--text-primary); border: 1p` |
| BI-0378 | 表单 | `x-model` | 5616 | 1 | `plan-3a-story-state` | `<select x-model="storyEntityEditorDraft.kind" class="w-full rounded px-3 py-2 text-sm" style="background: var(--bg-primary); color: var(--text-primary); border:` |
| BI-0379 | 表单 | `x-model` | 5629 | 1 | `plan-3a-story-state` | `<input x-model="storyEntityEditorDraft.name" class="w-full rounded px-3 py-2 text-sm" style="background: var(--bg-primary); color: var(--text-primary); border: ` |
| BI-0380 | 表单 | `x-model` | 5631 | 1 | `plan-3a-story-state` | `<input x-model="storyEntityEditorDraft.aliases" class="w-full rounded px-3 py-2 text-sm" style="background: var(--bg-primary); color: var(--text-primary); borde` |
| BI-0381 | 表单 | `x-model` | 5632 | 1 | `plan-3a-story-state` | `<textarea x-model="storyEntityEditorDraft.summary" rows="5" class="w-full rounded px-3 py-2 text-sm resize-y" style="background: var(--bg-primary); color: var(-` |
| BI-0382 | 表单 | `x-model` | 5634 | 1 | `plan-3a-story-state` | `<select x-model="storyEntityEditorDraft.status" class="rounded px-3 py-2 text-sm" style="background: var(--bg-primary); color: var(--text-primary); border: 1px ` |
| BI-0383 | 表单 | `x-model` | 5648 | 1 | `plan-3a-story-state` | `<input x-model="storyEntityQuery" class="w-44 max-w-[45%] rounded px-2 py-1.5 text-xs" style="background: var(--bg-primary); color: var(--text-primary); border:` |
| BI-0384 | 表单 | `x-model` | 5750 | 1 | `plan-3a-story-state` | `<input x-model="storyCommitMessage" class="flex-1 rounded px-3 py-2 text-sm" style="background: var(--bg-primary); color: var(--text-primary); border: 1px solid` |
| BI-0385 | 表单 | `x-model` | 5796 | 1 | `plan-3a-story-state` | `…r(--text-primary); border: 1px solid var(--border-primary);" x-model="storyWorkflow.deliveryFormat" @change="previewStoryDeliver…` |
| BI-0386 | 表单 | `x-model` | 5803 | 1 | `plan-3a-story-state` | `…r(--text-primary); border: 1px solid var(--border-primary);" x-model="storyWorkflow.deliveryTitle">` |
| BI-0387 | 表单 | `x-model` | 5875 | 1 | `plan-4-settings` | `<input x-model="storyRagQuery" class="flex-1 rounded px-3 py-2 text-sm" style="background: var(--bg-primary); color: var(--text-primary); border: 1px solid var(` |
| BI-0388 | 表单 | `x-model` | 5904 | 1 | `plan-4-settings` | `<select x-model="storyContextDraft.scene" class="rounded px-2 py-1.5 text-xs" style="background: var(--bg-secondary); color: var(--text-primary); border: 1px so` |
| BI-0389 | 表单 | `x-model` | 5910 | 1 | `plan-4-settings` | `<select x-model="storyContextDraft.chapter_id" class="rounded px-2 py-1.5 text-xs" style="background: var(--bg-secondary); color: var(--text-primary); border: 1` |
| BI-0390 | 表单 | `x-model` | 5915 | 1 | `plan-4-settings` | `<input x-model="storyContextDraft.query" class="w-full rounded px-2 py-1.5 text-xs" style="background: var(--bg-secondary); color: var(--text-primary); border: ` |
| BI-0391 | 表单 | `x-model` | 5917 | 1 | `plan-4-settings` | `<input x-model="storyContextDraft.tag_filters" class="rounded px-2 py-1.5 text-xs" style="background: var(--bg-secondary); color: var(--text-primary); border: 1` |
| BI-0392 | 表单 | `x-model` | 5918 | 1 | `plan-4-settings` | `<input x-model="storyContextDraft.source_ids" class="rounded px-2 py-1.5 text-xs" style="background: var(--bg-secondary); color: var(--text-primary); border: 1p` |
| BI-0393 | 表单 | `x-model` | 5921 | 1 | `plan-4-settings` | `…</span><input type="number" min="128" max="50000" step="128" x-model.number="storyContextDraft.max_chars" class="w-full rounded px-2 py…` |
| BI-0394 | 表单 | `x-model` | 5945 | 1 | `plan-4-settings` | `<div><label class="block text-sm font-medium mb-1" for="story-job-task" x-text="t('story.job_task')"></label><select id="story-job-task" x-model="storyJobDraft.` |
| BI-0395 | 表单 | `x-model` | 5946 | 1 | `plan-4-settings` | `…ob_output_mode')"></label><select id="story-job-output-mode" x-model="storyJobDraft.output_mode" class="w-full rounded px-3 py-2…` |
| BI-0396 | 表单 | `x-model` | 5948 | 1 | `plan-4-settings` | `<textarea x-model="storyJobDraft.prompt" rows="7" class="w-full rounded px-3 py-2 text-sm resize-y" style="background: var(--bg-primary); color: var(--text-prim` |
| BI-0397 | 表单 | `x-model` | 5949 | 1 | `plan-4-settings` | `<input x-model="storyJobDraft.idempotency_key" class="w-full rounded px-3 py-2 text-sm" style="background: var(--bg-primary); color: var(--text-primary); border` |
| BI-0398 | 表单 | `x-model` | 5981 | 1 | `plan-4-settings` | `…('story.backup_path')"></label><input id="story-backup-path" x-model="storyBackupDraft.path" class="w-full rounded px-3 py-2 tex…` |
| BI-0399 | 表单 | `x-model` | 5982 | 2 | `plan-4-settings` | `…p-4 space-y-3" @submit.prevent="restoreStoryBackup()"><input x-model="storyRestoreDraft.path" class="w-full rounded px-3 py-2 te…` |
| BI-0400 | 表单 | `x-model` | 5986 | 1 | `plan-4-settings` | `…"mt-3 flex gap-2" @submit.prevent="searchStoryData()"><input x-model="storySearchQuery" class="flex-1 rounded px-3 py-2 text-sm"…` |
| BI-0401 | 表单 | `x-model` | 5988 | 5 | `plan-4-settings` | `…="p-4 space-y-2" @submit.prevent="createStoryFact()"><select x-model="storyDataDraft.subject_entity_id" class="w-full rounded px…` |
| BI-0402 | 表单 | `x-model` | 5989 | 3 | `plan-4-settings` | `…"p-4 space-y-2" @submit.prevent="createStoryThread()"><input x-model="storyThreadDraft.title" class="w-full rounded px-3 py-2 te…` |
| BI-0403 | 表单 | `x-model` | 6340 | 1 | `plan-5-agent` | `<input x-model="agentPendingAnswers[agentInteractionKey(item)]" class="min-w-0 flex-1 rounded px-2 py-1.5 text-sm" style="background: var(--bg-primary); color: ` |
| BI-0404 | 表单 | `x-model` | 6399 | 1 | `plan-5-agent` | `x-model="agentSessionChoice"` |
| BI-0405 | 表单 | `x-model` | 6415 | 1 | `plan-5-agent` | `x-model="agentAuthorizationMode"` |
| BI-0406 | 表单 | `x-model` | 6450 | 1 | `plan-5-agent` | `x-model="agentDraft"` |
| BI-0407 | 表单 | `x-model` | 6539 | 1 | `plan-2-workspace` | `<select id="story-project-gate-select" x-model="storyProjectId" @change="openStoryProject($event.target.value)" class="w-full rounded px-2 py-2 text-sm" style="` |
| BI-0408 | 表单 | `x-model` | 6622 | 1 | `plan-2-workspace` | `<select x-model="storyProjectId" @change="openStoryProject($event.target.value)" class="w-full rounded px-2 py-2 text-sm" style="background: var(--bg-primary); ` |
| BI-0409 | 表单 | `x-model` | 6627 | 1 | `plan-2-workspace` | `<input x-model="storyProjectDraft.name" class="w-full rounded px-2 py-2 text-sm" style="background: var(--bg-primary); color: var(--text-primary); border: 1px s` |
| BI-0410 | 表单 | `x-model` | 6628 | 1 | `plan-2-workspace` | `<textarea x-model="storyProjectDraft.description" rows="2" class="w-full rounded px-2 py-2 text-sm resize-y" style="background: var(--bg-primary); color: var(--` |
| BI-0411 | 表单 | `x-model` | 6656 | 1 | `plan-3b-story-panels` | `<select x-model="storyEntityDraft.kind" class="w-full rounded px-2 py-2 text-sm" style="background: var(--bg-primary); color: var(--text-primary); border: 1px s` |
| BI-0412 | 表单 | `x-model` | 6668 | 1 | `plan-3b-story-panels` | `<input x-model="storyEntityDraft.name" class="w-full rounded px-2 py-2 text-sm" style="background: var(--bg-primary); color: var(--text-primary); border: 1px so` |
| BI-0413 | 表单 | `x-model` | 6670 | 1 | `plan-3b-story-panels` | `<textarea x-model="storyEntityDraft.summary" rows="2" class="w-full rounded px-2 py-2 text-sm resize-y" style="background: var(--bg-primary); color: var(--text-` |
| BI-0414 | 表单 | `x-model` | 6717 | 1 | `plan-3b-story-panels` | `<select x-model="storyRelationshipDraft.relation_type" class="w-full rounded px-2 py-2 text-sm" style="background: var(--bg-primary); color: var(--text-primary)` |
| BI-0415 | 表单 | `x-model` | 6732 | 1 | `plan-3b-story-panels` | `<select x-model="storyRelationshipDraft.status" class="w-full rounded px-2 py-2 text-sm" style="background: var(--bg-primary); color: var(--text-primary); borde` |
| BI-0416 | 表单 | `x-model` | 6740 | 1 | `plan-3b-story-panels` | `<select x-model="storyRelationshipDraft.visibility" class="w-full rounded px-2 py-2 text-sm" style="background: var(--bg-primary); color: var(--text-primary); b` |
| BI-0417 | 表单 | `x-model` | 6747 | 1 | `plan-3b-story-panels` | `<select x-model="storyRelationshipDraft.source" class="w-full rounded px-2 py-2 text-sm" style="background: var(--bg-primary); color: var(--text-primary); borde` |
| BI-0418 | 表单 | `x-model` | 6753 | 1 | `plan-3b-story-panels` | `<select x-model="storyRelationshipDraft.confidence" class="w-full rounded px-2 py-2 text-sm" style="background: var(--bg-primary); color: var(--text-primary); b` |
| BI-0419 | 表单 | `x-model` | 6760 | 1 | `plan-3b-story-panels` | `<input type="text" x-model="storyRelationshipDraft.valid_from" class="w-full rounded px-2 py-2 text-sm" style="background: var(--bg-primary); color: var(--text-` |
| BI-0420 | 表单 | `x-model` | 6761 | 1 | `plan-3b-story-panels` | `<input type="text" x-model="storyRelationshipDraft.valid_to" class="w-full rounded px-2 py-2 text-sm" style="background: var(--bg-primary); color: var(--text-pr` |
| BI-0421 | 表单 | `x-model` | 6763 | 1 | `plan-3b-story-panels` | `<input type="text" x-model="storyRelationshipDraft.revision_id" class="w-full rounded px-2 py-2 text-sm" style="background: var(--bg-primary); color: var(--text` |
| BI-0422 | 表单 | `x-model` | 6765 | 1 | `plan-3b-story-panels` | `<input type="text" x-model="storyRelationshipDraft.evidence_source" class="w-full rounded px-2 py-2 text-sm" style="background: var(--bg-primary); color: var(--` |
| BI-0423 | 表单 | `x-model` | 6766 | 1 | `plan-3b-story-panels` | `<input type="text" x-model="storyRelationshipDraft.evidence_locator" class="w-full rounded px-2 py-2 text-sm" style="background: var(--bg-primary); color: var(-` |
| BI-0424 | 表单 | `x-model` | 6768 | 1 | `plan-3b-story-panels` | `<input type="text" x-model="storyRelationshipDraft.evidence_revision_id" class="w-full rounded px-2 py-2 text-sm" style="background: var(--bg-primary); color: v` |
| BI-0425 | 表单 | `x-model` | 6769 | 1 | `plan-3b-story-panels` | `<textarea x-model="storyRelationshipDraft.evidence_text" rows="2" class="w-full rounded px-2 py-2 text-sm resize-y" style="background: var(--bg-primary); color:` |
| BI-0426 | 表单 | `x-model` | 7657 | 1 | `plan-3b-story-panels` | `<textarea id="story-sidebar-rag-query" x-model="storyRagQuery" rows="3" class="w-full rounded px-2 py-2 text-xs resize-y" style="background: var(--bg-primary); ` |
| BI-0427 | 表单 | `x-model` | 7712 | 1 | `plan-4-settings` | `x-model="searchQuery"` |
| BI-0428 | 表单 | `x-model` | 8137 | 1 | `plan-4-settings` | `<select id="settings-ai-provider" x-model="storyModelDraft.provider" @change="handleStoryModelProviderChange()" class="w-full rounded px-2 py-1.5 text-sm" style` |
| BI-0429 | 表单 | `x-model` | 8152 | 1 | `plan-4-settings` | `<input id="settings-ai-base-url" x-model="storyModelDraft.base_url" class="w-full rounded px-2 py-1.5 text-sm" style="background: var(--bg-primary); color: var(` |
| BI-0430 | 表单 | `x-model` | 8157 | 1 | `plan-4-settings` | `<select id="settings-ai-model" x-model="storyModelDraft.model" @change="handleStoryModelSelectionChange()" class="w-full rounded px-2 py-1.5 text-sm" style="bac` |
| BI-0431 | 表单 | `x-model` | 8164 | 1 | `plan-4-settings` | `<input id="settings-ai-model" x-model="storyModelDraft.model" @change="handleStoryModelSelectionChange()" class="w-full rounded px-2 py-1.5 text-sm" style="back` |
| BI-0432 | 表单 | `x-model` | 8173 | 1 | `plan-4-settings` | `<input id="settings-ai-context-override" type="number" min="1024" max="16777216" step="1" x-model="storyModelDraft.context_window_override" class="w-full rounde` |
| BI-0433 | 表单 | `x-model` | 8178 | 1 | `plan-4-settings` | `<select id="settings-ai-reasoning-effort" x-model="storyModelDraft.reasoning_effort" class="w-full rounded px-2 py-1.5 text-xs" style="background: var(--bg-prim` |
| BI-0434 | 表单 | `x-model` | 8190 | 1 | `plan-4-settings` | `<input id="settings-ai-timeout" type="number" min="1" max="600" x-model.number="storyModelDraft.timeout_seconds" class="w-full rounded px-2 py-1.5 text-sm" styl` |
| BI-0435 | 表单 | `x-model` | 8194 | 1 | `plan-4-settings` | `<input id="settings-ai-key" type="password" autocomplete="new-password" x-model="storyModelDraft.api_key" class="w-full rounded px-2 py-1.5 text-sm" style="back` |
| BI-0436 | 表单 | `x-model` | 8195 | 1 | `plan-4-settings` | `<label class="mt-2 flex items-center gap-2 text-xs" style="color: var(--text-secondary);"><input type="checkbox" x-model="storyModelDraft.clear_api_key"> <span ` |
| BI-0437 | 表单 | `x-model` | 8249 | 1 | `plan-4-settings` | `<input type="checkbox" class="mt-0.5 flex-shrink-0" x-model="storyAgenticRagDraft.enabled" :aria-label="t('settings.agentic_rag_enabled')">` |
| BI-0438 | 表单 | `x-model` | 8253 | 1 | `plan-4-settings` | `<select id="settings-agentic-rag-provider" x-model="storyAgenticRagDraft.provider" @change="handleStoryAgenticRagProviderChange()" class="w-full rounded px-2 py` |
| BI-0439 | 表单 | `x-model` | 8268 | 1 | `plan-4-settings` | `<input id="settings-agentic-rag-base-url" x-model="storyAgenticRagDraft.base_url" class="w-full rounded px-2 py-1.5 text-sm" style="background: var(--bg-primary` |
| BI-0440 | 表单 | `x-model` | 8273 | 1 | `plan-4-settings` | `<select id="settings-agentic-rag-model" x-model="storyAgenticRagDraft.model" @change="handleStoryAgenticRagModelChange()" class="w-full rounded px-2 py-1.5 text` |
| BI-0441 | 表单 | `x-model` | 8280 | 1 | `plan-4-settings` | `<input id="settings-agentic-rag-model" x-model="storyAgenticRagDraft.model" @change="handleStoryAgenticRagModelChange()" class="w-full rounded px-2 py-1.5 text-` |
| BI-0442 | 表单 | `x-model` | 8290 | 1 | `plan-4-settings` | `<input id="settings-agentic-rag-context-override" type="number" min="1024" max="16777216" step="1" x-model="storyAgenticRagDraft.context_window_override" class=` |
| BI-0443 | 表单 | `x-model` | 8296 | 1 | `plan-4-settings` | `<input id="settings-agentic-rag-timeout" type="number" min="1" max="120" x-model.number="storyAgenticRagDraft.timeout_seconds" class="w-full rounded px-2 py-1.5` |
| BI-0444 | 表单 | `x-model` | 8300 | 1 | `plan-4-settings` | `<input id="settings-agentic-rag-output" type="number" min="256" max="65536" step="1" x-model="storyAgenticRagDraft.max_output_tokens" class="w-full rounded px-2` |
| BI-0445 | 表单 | `x-model` | 8305 | 1 | `plan-4-settings` | `<input id="settings-agentic-rag-key" type="password" autocomplete="new-password" x-model="storyAgenticRagDraft.api_key" class="w-full rounded px-2 py-1.5 text-s` |
| BI-0446 | 表单 | `x-model` | 8306 | 1 | `plan-4-settings` | `<label class="mt-2 flex items-center gap-2 text-xs" style="color: var(--text-secondary);"><input type="checkbox" x-model="storyAgenticRagDraft.clear_api_key"> <` |
| BI-0447 | 表单 | `x-model` | 8337 | 1 | `plan-4-settings` | `<input type="checkbox" class="mt-0.5 flex-shrink-0" x-model="storyRagDraft.enabled" :aria-label="t('settings.rag_enabled')">` |
| BI-0448 | 表单 | `x-model` | 8341 | 1 | `plan-4-settings` | `<input id="settings-rag-max-results" type="number" min="1" max="100" step="1" x-model.number="storyRagDraft.max_results" class="w-full rounded px-2 py-1.5 text-` |
| BI-0449 | 表单 | `x-model` | 8344 | 1 | `plan-4-settings` | `<input type="checkbox" class="mt-0.5 flex-shrink-0" x-model="storyRagDraft.include_story_data">` |
| BI-0450 | 表单 | `x-model` | 8352 | 1 | `plan-4-settings` | `<select id="settings-rag-mode" x-model="storyRagDraft.retrieval_mode" class="w-full rounded px-2 py-1.5 text-sm" style="background: var(--bg-primary); color: va` |
| BI-0451 | 表单 | `x-model` | 8358 | 1 | `plan-4-settings` | `…l')"></span><input type="number" min="0" max="1" step="0.05" x-model.number="storyRagDraft.lexical_weight" class="w-full rounded px-2 p…` |
| BI-0452 | 表单 | `x-model` | 8359 | 1 | `plan-4-settings` | `…e')"></span><input type="number" min="0" max="1" step="0.05" x-model.number="storyRagDraft.dense_weight" class="w-full rounded px-2 py-…` |
| BI-0453 | 表单 | `x-model` | 8360 | 1 | `plan-4-settings` | `…h')"></span><input type="number" min="0" max="1" step="0.05" x-model.number="storyRagDraft.graph_weight" class="w-full rounded px-2 py-…` |
| BI-0454 | 表单 | `x-model` | 8393 | 1 | `plan-4-settings` | `<select id="settings-embedding-provider" x-model="storyEmbeddingDraft.provider" @change="normalizeStoryEmbeddingDraft()" class="w-full rounded px-2 py-1.5 text-` |
| BI-0455 | 表单 | `x-model` | 8401 | 1 | `plan-4-settings` | `<input id="settings-embedding-base-url" x-model="storyEmbeddingDraft.base_url" :disabled="storyEmbeddingDraft.provider === 'builtin-local'" class="w-full rounde` |
| BI-0456 | 表单 | `x-model` | 8405 | 1 | `plan-4-settings` | `<input id="settings-embedding-model" x-model="storyEmbeddingDraft.model" :readonly="storyEmbeddingDraft.provider === 'builtin-local'" class="w-full rounded px-2` |
| BI-0457 | 表单 | `x-model` | 8411 | 1 | `plan-4-settings` | `<input id="settings-embedding-timeout" type="number" min="1" max="120" x-model.number="storyEmbeddingDraft.timeout_seconds" :disabled="storyEmbeddingDraft.provi` |
| BI-0458 | 表单 | `x-model` | 8415 | 1 | `plan-4-settings` | `<input id="settings-embedding-key" type="password" autocomplete="new-password" x-model="storyEmbeddingDraft.api_key" :disabled="storyEmbeddingDraft.provider ===` |
| BI-0459 | 表单 | `x-model` | 8416 | 1 | `plan-4-settings` | `<label class="mt-2 flex items-center gap-2 text-xs" style="color: var(--text-secondary);"><input type="checkbox" x-model="storyEmbeddingDraft.clear_api_key" :di` |
| BI-0460 | 表单 | `x-model` | 8436 | 1 | `plan-4-settings` | `<select id="settings-reranker-provider" x-model="storyRerankerDraft.provider" class="w-full rounded px-2 py-1.5 text-sm" style="background: var(--bg-primary); c` |
| BI-0461 | 表单 | `x-model` | 8442 | 1 | `plan-4-settings` | `…r_base_url')"></label><input id="settings-reranker-base-url" x-model="storyRerankerDraft.base_url" :disabled="storyRerankerDraft…` |
| BI-0462 | 表单 | `x-model` | 8443 | 1 | `plan-4-settings` | `…eranker_model')"></label><input id="settings-reranker-model" x-model="storyRerankerDraft.model" :readonly="storyRerankerDraft.pr…` |
| BI-0463 | 表单 | `x-model` | 8446 | 1 | `plan-4-settings` | `…="settings-reranker-timeout" type="number" min="1" max="120" x-model.number="storyRerankerDraft.timeout_seconds" :disabled="storyRerank…` |
| BI-0464 | 表单 | `x-model` | 8447 | 2 | `plan-4-settings` | `…gs-reranker-key" type="password" autocomplete="new-password" x-model="storyRerankerDraft.api_key" :disabled="storyRerankerDraft.…` |
| BI-0465 | 表单 | `x-model` | 8463 | 1 | `plan-4-settings` | `x-model="currentTheme"` |
| BI-0466 | 表单 | `x-model` | 8478 | 1 | `plan-4-settings` | `x-model="currentLocale"` |
| BI-0467 | 表单 | `x-model` | 8596 | 1 | `plan-4-settings` | `x-model="newButtonAction"` |
| BI-0468 | 表单 | `x-model` | 8870 | 1 | `plan-3b-story-panels` | `<select id="graph-view-select" x-model="graphView" @change="initGraph()" class="graph-toolbar-view-select" :aria-label="t('graph.view')">` |
| BI-0469 | 表单 | `x-model` | 8881 | 1 | `plan-3b-story-panels` | `<input x-model="graphQuery" @keydown.enter.prevent="initGraph()" :placeholder="t('graph.query_placeholder')" :aria-label="t('graph.query_placeholder')">` |
| BI-0470 | 表单 | `x-model` | 8882 | 1 | `plan-3b-story-panels` | `<input x-model="graphTagFilter" @keydown.enter.prevent="initGraph()" :placeholder="t('graph.tag_placeholder')" :aria-label="t('graph.tag_placeholder')">` |
| BI-0471 | 表单 | `x-model` | 9515 | 1 | `plan-6-editor` | `x-model="drawingColor"` |
| BI-0472 | 表单 | `x-model` | 9531 | 1 | `plan-6-editor` | `x-model.number="drawingLineWidth"` |
| BI-0473 | 表单 | `x-model` | 9766 | 1 | `plan-6-editor` | `<input id="story-entity-highlight-toggle" type="checkbox" x-model="storyEntityHighlightEnabled" @change="persistStoryEntityHighlight()" class="rounded" :aria-la` |
| BI-0474 | 表单 | `x-model` | 9769 | 1 | `plan-6-editor` | `<select id="story-entity-highlight-kind" x-show="storyEntityHighlightEnabled" x-model="storyEntityHighlightKind" @change="setStoryEntityHighlightKind(storyEntit` |
| BI-0475 | 表单 | `x-model` | 9794 | 1 | `plan-6-editor` | `x-model="noteContent"` |
| BI-0476 | 表单 | `x-model` | 9912 | 1 | `plan-6-editor` | `<input x-model="noteTagDraft" class="min-w-0 flex-1 rounded px-2 py-1 text-xs" style="background: var(--bg-primary); color: var(--text-primary); border: 1px sol` |
| BI-0477 | 表单 | `x-model` | 10337 | 1 | `plan-2-workspace` | `x-model="selectedTemplate"` |
| BI-0478 | 表单 | `x-model` | 10354 | 1 | `plan-2-workspace` | `x-model="newTemplateNoteName"` |
| BI-0479 | 表单 | `x-model` | 10423 | 1 | `plan-2-workspace` | `x-model="createNameModalInput"` |
| BI-0480 | 表单 | `x-model` | 10471 | 1 | `plan-2-workspace` | `x-model="renameFolderInput"` |
| BI-0481 | 表单 | `x-model` | 10558 | 1 | `plan-2-workspace` | `x-model="quickSwitcherQuery"` |
| BI-0482 | 表单 | `x-model` | 10638 | 1 | `plan-4-settings` | `<input type="checkbox" x-model="shareUseRandomLink" @change="onShareRandomLinkToggle()" />` |
| BI-0483 | 表单 | `x-model` | 10645 | 1 | `plan-4-settings` | `x-model="shareSlug"` |
| BI-0484 | 表单 | `x-model` | 10685 | 1 | `plan-4-settings` | `x-model="shareSlug"` |
| BI-0485 | 分支 | `x-if` | 5521 | 1 | `plan-3a-story-state` | `<template x-if="storyChapters.length === 0">` |
| BI-0486 | 分支 | `x-if` | 5542 | 1 | `plan-3a-story-state` | `<template x-if="storySemanticLoading">` |
| BI-0487 | 分支 | `x-if` | 5545 | 1 | `plan-3a-story-state` | `<template x-if="storySemanticError">` |
| BI-0488 | 分支 | `x-if` | 5548 | 1 | `plan-3a-story-state` | `<template x-if="storySemanticAnalysis && storySemanticDiagnostics().length === 0">` |
| BI-0489 | 分支 | `x-if` | 5651 | 1 | `plan-3a-story-state` | `<template x-if="storyEntityDisplayStats().hiddenCount > 0 \|\| storyEntityDisplayStats().duplicateCount > 0">` |
| BI-0490 | 分支 | `x-if` | 5657 | 1 | `plan-3a-story-state` | `<template x-if="storyEntities.length === 0">` |
| BI-0491 | 分支 | `x-if` | 5660 | 1 | `plan-3a-story-state` | `<template x-if="storyEntities.length > 0 && filteredStoryEntities().length === 0">` |
| BI-0492 | 分支 | `x-if` | 5683 | 1 | `plan-3a-story-state` | `<template x-if="storyRelationships.length === 0">` |
| BI-0493 | 分支 | `x-if` | 5729 | 1 | `plan-3a-story-state` | `<template x-if="storyDiagnostics.length === 0">` |
| BI-0494 | 分支 | `x-if` | 5759 | 1 | `plan-3a-story-state` | `<template x-if="storyCommits.length === 0">` |
| BI-0495 | 分支 | `x-if` | 5832 | 1 | `plan-3a-story-state` | `<template x-if="!storyWorkflow.deliveries.length">` |
| BI-0496 | 分支 | `x-if` | 5883 | 1 | `plan-4-settings` | `<template x-if="storyRagQuery && !storyRagBusy && storyRagResults.length === 0">` |
| BI-0497 | 分支 | `x-if` | 5956 | 1 | `plan-4-settings` | `<template x-if="storyJobs.length === 0"><p class="text-sm" style="color: var(--text-tertiary);" x-text="t('story.job_queue_empty')"></p></template>` |
| BI-0498 | 分支 | `x-if` | 6254 | 1 | `plan-5-agent` | `<template x-if="turn.pending_interaction">` |
| BI-0499 | 分支 | `x-if` | 6272 | 1 | `plan-5-agent` | `<template x-if="agentInteractionKind(turn, item) === 'approval' && !agentInteractionIsStoryDirection(turn, item)">` |
| BI-0500 | 分支 | `x-if` | 6277 | 1 | `plan-5-agent` | `<template x-if="agentInteractionKind(turn, item) === 'question'">` |
| BI-0501 | 分支 | `x-if` | 6356 | 1 | `plan-5-agent` | `<template x-if="operation.status === 'outcome_unknown' && ['write_file', 'write_chapter', 'apply_patch'].includes(operation.tool_name)">` |
| BI-0502 | 分支 | `x-if` | 6530 | 1 | `plan-2-workspace` | `<template x-if="!storyProjectReady()">` |
| BI-0503 | 分支 | `x-if` | 6536 | 1 | `plan-2-workspace` | `<template x-if="storyProjects.length">` |
| BI-0504 | 分支 | `x-if` | 6545 | 1 | `plan-2-workspace` | `<template x-if="storyUnclaimedProjects.length">` |
| BI-0505 | 分支 | `x-if` | 6587 | 1 | `plan-3b-story-panels` | `<template x-if="storyContextEntities().length === 0">` |
| BI-0506 | 分支 | `x-if` | 6608 | 1 | `plan-3b-story-panels` | `<template x-if="storyContextRelationships().length === 0">` |
| BI-0507 | 分支 | `x-if` | 6674 | 1 | `plan-3b-story-panels` | `<template x-if="storyEntityDisplayStats().hiddenCount > 0 \|\| storyEntityDisplayStats().duplicateCount > 0">` |
| BI-0508 | 分支 | `x-if` | 6680 | 1 | `plan-3b-story-panels` | `<template x-if="storyEntities.length === 0 && !storyLoading">` |
| BI-0509 | 分支 | `x-if` | 6773 | 1 | `plan-3b-story-panels` | `<template x-if="storyRelationships.length === 0">` |
| BI-0510 | 分支 | `x-if` | 6798 | 1 | `plan-3b-story-panels` | `<template x-if="storyDiagnostics.length === 0">` |
| BI-0511 | 分支 | `x-if` | 6819 | 1 | `plan-3b-story-panels` | `<template x-if="storyProposals.length === 0">` |
| BI-0512 | 分支 | `x-if` | 7235 | 1 | `plan-2-workspace` | `<template x-if="!storyProjectReady()">` |
| BI-0513 | 分支 | `x-if` | 7381 | 1 | `plan-2-workspace` | `<template x-if="notesLoading && notes.length === 0 && allFolders.length === 0">` |
| BI-0514 | 分支 | `x-if` | 7419 | 1 | `plan-2-workspace` | `<template x-if="!notesLoading && notes.length === 0 && allFolders.length === 0">` |
| BI-0515 | 分支 | `x-if` | 7439 | 1 | `plan-3b-story-panels` | `<template x-if="!storyProjectReady()">` |
| BI-0516 | 分支 | `x-if` | 7446 | 1 | `plan-3b-story-panels` | `<template x-if="storyProjectReady()">` |
| BI-0517 | 分支 | `x-if` | 7498 | 1 | `plan-3b-story-panels` | `<template x-if="!storyProjectReady()">` |
| BI-0518 | 分支 | `x-if` | 7505 | 1 | `plan-3b-story-panels` | `<template x-if="storyProjectReady()">` |
| BI-0519 | 分支 | `x-if` | 7552 | 1 | `plan-3b-story-panels` | `<template x-if="!storyProjectReady()">` |
| BI-0520 | 分支 | `x-if` | 7559 | 1 | `plan-3b-story-panels` | `<template x-if="storyProjectReady()">` |
| BI-0521 | 分支 | `x-if` | 7603 | 1 | `plan-3b-story-panels` | `<template x-if="!storyProjectReady()">` |
| BI-0522 | 分支 | `x-if` | 7610 | 1 | `plan-3b-story-panels` | `<template x-if="storyProjectReady()">` |
| BI-0523 | 分支 | `x-if` | 7645 | 1 | `plan-3b-story-panels` | `<template x-if="!storyProjectReady()">` |
| BI-0524 | 分支 | `x-if` | 7652 | 1 | `plan-3b-story-panels` | `<template x-if="storyProjectReady()">` |
| BI-0525 | 分支 | `x-if` | 7675 | 1 | `plan-3b-story-panels` | `<template x-if="!storyProjectReady()">` |
| BI-0526 | 分支 | `x-if` | 7682 | 1 | `plan-3b-story-panels` | `<template x-if="storyProjectReady()">` |
| BI-0527 | 分支 | `x-if` | 7754 | 1 | `plan-4-settings` | `<template x-if="isSearchable() && searchResults.length > 0">` |
| BI-0528 | 分支 | `x-if` | 7773 | 1 | `plan-4-settings` | `<template x-if="isSearchable() && isSearching">` |
| BI-0529 | 分支 | `x-if` | 7778 | 1 | `plan-4-settings` | `<template x-if="isSearchable() && !isSearching && searchResults.length === 0">` |
| BI-0530 | 分支 | `x-if` | 7786 | 1 | `plan-4-settings` | `<template x-if="!isSearchable()">` |
| BI-0531 | 分支 | `x-if` | 7825 | 1 | `plan-4-settings` | `<template x-if="Object.keys(allTags).length > 0">` |
| BI-0532 | 分支 | `x-if` | 7842 | 1 | `plan-4-settings` | `<template x-if="Object.keys(allTags).length === 0">` |
| BI-0533 | 分支 | `x-if` | 7854 | 1 | `plan-4-settings` | `<template x-if="selectedTags.length > 0">` |
| BI-0534 | 分支 | `x-if` | 7892 | 1 | `plan-4-settings` | `<template x-if="outline.length > 0">` |
| BI-0535 | 分支 | `x-if` | 7910 | 1 | `plan-4-settings` | `<template x-if="outline.length === 0">` |
| BI-0536 | 分支 | `x-if` | 7936 | 1 | `plan-4-settings` | `<template x-if="currentNote && backlinks.length > 0">` |
| BI-0537 | 分支 | `x-if` | 7959 | 1 | `plan-4-settings` | `<template x-if="bl.references.length > 2">` |
| BI-0538 | 分支 | `x-if` | 7969 | 1 | `plan-4-settings` | `<template x-if="currentNote && backlinks.length === 0">` |
| BI-0539 | 分支 | `x-if` | 7980 | 1 | `plan-4-settings` | `<template x-if="!currentNote">` |
| BI-0540 | 分支 | `x-if` | 8001 | 1 | `plan-4-settings` | `<template x-if="_sharedNotePathsList.length > 0">` |
| BI-0541 | 分支 | `x-if` | 8023 | 1 | `plan-4-settings` | `<template x-if="_sharedNotePathsList.length === 0">` |
| BI-0542 | 分支 | `x-if` | 8038 | 1 | `plan-4-settings` | `<template x-if="activePanel === 'settings' && window.__storyideReactSettingsReady !== true">` |
| BI-0543 | 分支 | `x-if` | 8075 | 1 | `plan-4-settings` | `<template x-if="storyProjectReady()">` |
| BI-0544 | 分支 | `x-if` | 8088 | 1 | `plan-4-settings` | `<template x-if="!storyProjectReady()">` |
| BI-0545 | 分支 | `x-if` | 8124 | 1 | `plan-4-settings` | `<template x-if="settingsGlobalConfigLoading">` |
| BI-0546 | 分支 | `x-if` | 8127 | 1 | `plan-4-settings` | `<template x-if="!settingsGlobalConfigLoading && settingsGlobalConfigError">` |
| BI-0547 | 分支 | `x-if` | 8133 | 1 | `plan-4-settings` | `<template x-if="!settingsGlobalConfigLoading && !settingsGlobalConfigError">` |
| BI-0548 | 分支 | `x-if` | 8156 | 1 | `plan-4-settings` | `<template x-if="storyModelUsesModelSelect()">` |
| BI-0549 | 分支 | `x-if` | 8163 | 1 | `plan-4-settings` | `<template x-if="!storyModelUsesModelSelect()">` |
| BI-0550 | 分支 | `x-if` | 8233 | 1 | `plan-4-settings` | `<template x-if="settingsGlobalConfigLoading">` |
| BI-0551 | 分支 | `x-if` | 8236 | 1 | `plan-4-settings` | `<template x-if="!settingsGlobalConfigLoading && settingsGlobalConfigError">` |
| BI-0552 | 分支 | `x-if` | 8242 | 1 | `plan-4-settings` | `<template x-if="!settingsGlobalConfigLoading && !settingsGlobalConfigError">` |
| BI-0553 | 分支 | `x-if` | 8272 | 1 | `plan-4-settings` | `<template x-if="storyAgenticRagUsesModelSelect()">` |
| BI-0554 | 分支 | `x-if` | 8279 | 1 | `plan-4-settings` | `<template x-if="!storyAgenticRagUsesModelSelect()">` |
| BI-0555 | 分支 | `x-if` | 8321 | 1 | `plan-4-settings` | `<template x-if="settingsGlobalConfigLoading">` |
| BI-0556 | 分支 | `x-if` | 8324 | 1 | `plan-4-settings` | `<template x-if="!settingsGlobalConfigLoading && settingsGlobalConfigError">` |
| BI-0557 | 分支 | `x-if` | 8330 | 1 | `plan-4-settings` | `<template x-if="!settingsGlobalConfigLoading && !settingsGlobalConfigError">` |
| BI-0558 | 分支 | `x-if` | 8380 | 1 | `plan-4-settings` | `<template x-if="settingsGlobalConfigLoading">` |
| BI-0559 | 分支 | `x-if` | 8383 | 1 | `plan-4-settings` | `<template x-if="!settingsGlobalConfigLoading && settingsGlobalConfigError">` |
| BI-0560 | 分支 | `x-if` | 8389 | 1 | `plan-4-settings` | `<template x-if="!settingsGlobalConfigLoading && !settingsGlobalConfigError">` |
| BI-0561 | 分支 | `x-if` | 8668 | 1 | `plan-4-settings` | `<template x-if="settingsBackendState === 'loading'">` |
| BI-0562 | 分支 | `x-if` | 8671 | 1 | `plan-4-settings` | `<template x-if="settingsBackendState === 'error'">` |
| BI-0563 | 分支 | `x-if` | 8677 | 1 | `plan-4-settings` | `<template x-if="settingsBackendState === 'ready'">` |
| BI-0564 | 分支 | `x-if` | 8931 | 1 | `plan-3b-story-panels` | `<template x-if="!graphNodeReferencesLoading && !graphNodeReferencesError && graphReferenceItems().length">` |
| BI-0565 | 分支 | `x-if` | 8952 | 1 | `plan-3b-story-panels` | `<template x-if="!currentNote && !currentMedia">` |
| BI-0566 | 分支 | `x-if` | 8973 | 1 | `plan-2-workspace` | `<template x-if="!storyProjectReady()">` |
| BI-0567 | 分支 | `x-if` | 8983 | 1 | `plan-2-workspace` | `<template x-if="storyProjectReady() && !notesLoading && isAppEmpty">` |
| BI-0568 | 分支 | `x-if` | 9000 | 1 | `plan-2-workspace` | `<template x-if="storyProjectReady() && !isAppEmpty">` |
| BI-0569 | 分支 | `x-if` | 9021 | 1 | `plan-2-workspace` | `<template x-if="Array.isArray(homepageBreadcrumb())">` |
| BI-0570 | 分支 | `x-if` | 9041 | 1 | `plan-2-workspace` | `<template x-if="homepageNotes().length > 0 \|\| homepageFolders().length > 0">` |
| BI-0571 | 分支 | `x-if` | 9063 | 1 | `plan-2-workspace` | `<template x-if="storyProjectReady() && homepageNotes().length === 0 && homepageFolders().length === 0">` |
| BI-0572 | 分支 | `x-if` | 9080 | 1 | `plan-2-workspace` | `<template x-if="homepageNotes().length > 0 \|\| homepageFolders().length > 0">` |
| BI-0573 | 分支 | `x-if` | 9170 | 1 | `plan-6-editor` | `<template x-if="currentNote \|\| currentMedia">` |
| BI-0574 | 分支 | `x-if` | 9655 | 1 | `plan-6-editor` | `<template x-if="storySemanticLoading">` |
| BI-0575 | 分支 | `x-if` | 9658 | 1 | `plan-6-editor` | `<template x-if="!storySemanticLoading && storySemanticDiagnostics().length === 0">` |
| BI-0576 | 分支 | `x-if` | 9676 | 1 | `plan-6-editor` | `<template x-if="storyContextEntities().length === 0">` |
| BI-0577 | 分支 | `x-if` | 9698 | 1 | `plan-6-editor` | `<template x-if="storyContextRelationships().length === 0">` |
| BI-0578 | 分支 | `x-if` | 9861 | 1 | `plan-6-editor` | `<template x-if="getMetadataTags().length > 5">` |
| BI-0579 | 分支 | `x-if` | 9923 | 1 | `plan-6-editor` | `<template x-if="field.isArray">` |
| BI-0580 | 分支 | `x-if` | 9935 | 1 | `plan-6-editor` | `<template x-if="!field.isArray">` |
| BI-0581 | 分支 | `x-if` | 9953 | 1 | `plan-6-editor` | `<template x-if="currentMedia">` |
| BI-0582 | 分支 | `x-if` | 9960 | 1 | `plan-6-editor` | `<template x-if="currentMediaType === 'image'">` |
| BI-0583 | 分支 | `x-if` | 9969 | 1 | `plan-6-editor` | `<template x-if="currentMediaType === 'audio'">` |
| BI-0584 | 分支 | `x-if` | 9984 | 1 | `plan-6-editor` | `<template x-if="currentMediaType === 'video'">` |
| BI-0585 | 分支 | `x-if` | 9995 | 1 | `plan-6-editor` | `<template x-if="currentMediaType === 'document'">` |
| BI-0586 | 分支 | `x-if` | 10004 | 1 | `plan-6-editor` | `<template x-if="currentMediaType === 'drawing'">` |
| BI-0587 | 分支 | `x-if` | 10097 | 1 | `plan-6-editor` | `<template x-if="noteStats && noteStats.links > 0">` |
| BI-0588 | 分支 | `x-if` | 10102 | 1 | `plan-6-editor` | `<template x-if="noteStats && noteStats.tasks.total > 0">` |
| BI-0589 | 分支 | `x-if` | 10165 | 1 | `plan-6-editor` | `<template x-if="noteStats && noteStats.links > 0">` |
| BI-0590 | 分支 | `x-if` | 10178 | 1 | `plan-6-editor` | `<template x-if="noteStats && noteStats.headings.total > 0">` |
| BI-0591 | 分支 | `x-if` | 10191 | 1 | `plan-6-editor` | `<template x-if="noteStats && noteStats.code_blocks > 0">` |
| BI-0592 | 分支 | `x-if` | 10199 | 1 | `plan-6-editor` | `<template x-if="noteStats && noteStats.tasks.total > 0">` |
| BI-0593 | 分支 | `x-if` | 10212 | 1 | `plan-6-editor` | `<template x-if="noteStats && noteStats.images > 0">` |
| BI-0594 | 分支 | `x-if` | 10568 | 1 | `plan-2-workspace` | `<template x-if="quickSwitcherResults.length === 0">` |
| BI-0595 | 分支 | `x-if` | 10752 | 1 | `plan-4-settings` | `<template x-if="showShareQR && shareInfo?.url">` |
| BI-0596 | 列表 | `x-for` | 5524 | 1 | `plan-3a-story-state` | `<template x-for="chapter in storyChapters" :key="chapter.id">` |
| BI-0597 | 列表 | `x-for` | 5552 | 1 | `plan-3a-story-state` | `<template x-for="diagnostic in storySemanticDiagnostics()" :key="diagnostic.id">` |
| BI-0598 | 列表 | `x-for` | 5562 | 1 | `plan-3a-story-state` | `<template x-for="reference in storySemanticReferences()" :key="reference.id">` |
| BI-0599 | 列表 | `x-for` | 5576 | 1 | `plan-3a-story-state` | `<template x-for="found in storySemanticFoundReferences" :key="found.id">` |
| BI-0600 | 列表 | `x-for` | 5584 | 1 | `plan-3a-story-state` | `<template x-for="entity in storyEntities" :key="'refactor-' + entity.id">` |
| BI-0601 | 列表 | `x-for` | 5596 | 1 | `plan-3a-story-state` | `<template x-for="change in (storyRefactorPreview?.changes \|\| [])" :key="change.reference_id">` |
| BI-0602 | 列表 | `x-for` | 5663 | 1 | `plan-3a-story-state` | `<template x-for="entity in filteredStoryEntities()" :key="'workspace-' + entity.id">` |
| BI-0603 | 列表 | `x-for` | 5697 | 1 | `plan-3a-story-state` | `<template x-for="relationship in storyRelationships" :key="'workspace-rel-' + relationship.id">` |
| BI-0604 | 列表 | `x-for` | 5732 | 1 | `plan-3a-story-state` | `<template x-for="diagnostic in storyDiagnostics" :key="'workspace-diagnostic-' + diagnostic.code + '-' + (diagnostic.relationship_id \|\| '')">` |
| BI-0605 | 列表 | `x-for` | 5762 | 1 | `plan-3a-story-state` | `<template x-for="commit in storyCommits" :key="'workspace-commit-' + commit.id">` |
| BI-0606 | 列表 | `x-for` | 5814 | 1 | `plan-3a-story-state` | `<template x-for="issue in (storyWorkflow.deliveryPreview?.issues \|\| [])" :key="issue.code + '-' + (issue.chapter_id \|\| '')">` |
| BI-0607 | 列表 | `x-for` | 5822 | 1 | `plan-3a-story-state` | `<template x-for="chapter in (storyWorkflow.deliveryPreview?.chapters \|\| [])" :key="'delivery-' + chapter.id">` |
| BI-0608 | 列表 | `x-for` | 5836 | 1 | `plan-3a-story-state` | `<template x-for="artifact in storyWorkflow.deliveries" :key="artifact.id">` |
| BI-0609 | 列表 | `x-for` | 5886 | 1 | `plan-4-settings` | `<template x-for="(result, index) in storyRagResults" :key="result.id \|\| result.path \|\| index">` |
| BI-0610 | 列表 | `x-for` | 5912 | 1 | `plan-4-settings` | `<template x-for="chapter in storyChapters" :key="'context-' + chapter.id"><option :value="chapter.id" x-text="chapter.title"></option></template>` |
| BI-0611 | 列表 | `x-for` | 5931 | 1 | `plan-4-settings` | `<template x-for="source in (storyContextBundle?.manifest \|\| []).slice(0, 8)" :key="'context-source-' + source.source_id">` |
| BI-0612 | 列表 | `x-for` | 5957 | 1 | `plan-4-settings` | `<template x-for="job in storyJobs" :key="job.id">` |
| BI-0613 | 列表 | `x-for` | 5975 | 1 | `plan-4-settings` | `<div class="space-y-2"><template x-for="event in storyJobEvents" :key="event.seq"><div class="rounded p-2 text-xs" style="background: var(--bg-primary); border:` |
| BI-0614 | 列表 | `x-for` | 5986 | 1 | `plan-4-settings` | `…rch')"></button></form><div class="mt-3 space-y-1"><template x-for="(result, index) in storySearchResults" :key="result.id \|\| …` |
| BI-0615 | 列表 | `x-for` | 5988 | 3 | `plan-4-settings` | `…value="" x-text="t('story.fact_subject')"></option><template x-for="entity in storyEntities" :key="'fact-subject-' + entity.id…` |
| BI-0616 | 列表 | `x-for` | 5989 | 1 | `plan-4-settings` | `…"></button></form><div class="px-4 pb-4 space-y-2"><template x-for="thread in storyThreads" :key="thread.id"><div class="round…` |
| BI-0617 | 列表 | `x-for` | 6009 | 1 | `plan-4-settings` | `<template x-for="node in (storyUnifiedGraph.nodes \|\| []).slice(0, 6)" :key="'story-graph-node-' + node.id">` |
| BI-0618 | 列表 | `x-for` | 6163 | 1 | `plan-5-agent` | `<template x-for="turn in agentTurnsForRender()" :key="turn.id">` |
| BI-0619 | 列表 | `x-for` | 6242 | 1 | `plan-5-agent` | `<template x-for="event in agentTurnActivities(turn)" :key="turn.id + '-' + event.sequence">` |
| BI-0620 | 列表 | `x-for` | 6269 | 1 | `plan-5-agent` | `<template x-for="item in (turn.pending_interaction.items \|\| [])" :key="turn.id + '-pending-' + item.tool_call_id">` |
| BI-0621 | 列表 | `x-for` | 6283 | 1 | `plan-5-agent` | `<template x-for="option in agentQuestionOptions(item)" :key="agentInteractionKey(item) + '-' + option.key">` |
| BI-0622 | 列表 | `x-for` | 6355 | 1 | `plan-5-agent` | `<template x-for="operation in agentTurnOperations(turn)" :key="turn.id + '-operation-' + operation.operation_id">` |
| BI-0623 | 列表 | `x-for` | 6404 | 1 | `plan-5-agent` | `<template x-for="item in agentSessionOptions()" :key="item.id">` |
| BI-0624 | 列表 | `x-for` | 6541 | 1 | `plan-2-workspace` | `<template x-for="project in storyProjects" :key="'gate-' + project.id"><option :value="project.id" x-text="project.name + ' · ' + project.id"></option></templat` |
| BI-0625 | 列表 | `x-for` | 6549 | 1 | `plan-2-workspace` | `<template x-for="project in storyUnclaimedProjects" :key="'unclaimed-' + project.id">` |
| BI-0626 | 列表 | `x-for` | 6590 | 1 | `plan-3b-story-panels` | `<template x-for="entity in storyContextEntities()" :key="'chapter-context-entity-' + entity.id">` |
| BI-0627 | 列表 | `x-for` | 6611 | 1 | `plan-3b-story-panels` | `<template x-for="relationship in storyContextRelationships()" :key="'chapter-context-relationship-' + relationship.id">` |
| BI-0628 | 列表 | `x-for` | 6623 | 1 | `plan-2-workspace` | `<template x-for="project in storyProjects" :key="project.id">` |
| BI-0629 | 列表 | `x-for` | 6683 | 1 | `plan-3b-story-panels` | `<template x-for="entity in storyDisplayEntities()" :key="entity.id">` |
| BI-0630 | 列表 | `x-for` | 6719 | 1 | `plan-3b-story-panels` | `<template x-for="relationType in storyRelationTypes" :key="relationType.id">` |
| BI-0631 | 列表 | `x-for` | 6776 | 1 | `plan-3b-story-panels` | `<template x-for="relationship in storyRelationships" :key="relationship.id">` |
| BI-0632 | 列表 | `x-for` | 6801 | 1 | `plan-3b-story-panels` | `<template x-for="diagnostic in storyDiagnostics" :key="diagnostic.code + '-' + (diagnostic.relationship_id \|\| '')">` |
| BI-0633 | 列表 | `x-for` | 6822 | 1 | `plan-3b-story-panels` | `<template x-for="proposal in storyProposals" :key="proposal.id">` |
| BI-0634 | 列表 | `x-for` | 6866 | 1 | `plan-4-settings` | `<template x-for="item in toasts" :key="item.id">` |
| BI-0635 | 列表 | `x-for` | 7276 | 1 | `plan-2-workspace` | `<template x-for="fav in favoriteNotes" :key="fav.path">` |
| BI-0636 | 列表 | `x-for` | 7366 | 1 | `plan-2-workspace` | `<template x-for="[folderKey, folder] in Object.entries(folderTree).filter(([k, v]) => k !== '__root__' && (!hideUnderscoreFolders \|\| !v.name.startsWith('_'))).s` |
| BI-0637 | 列表 | `x-for` | 7466 | 1 | `plan-3b-story-panels` | `<template x-for="rule in storyRuleEntries('world').slice(0, 5)" :key="rule.id \|\| rule.text">` |
| BI-0638 | 列表 | `x-for` | 7474 | 1 | `plan-3b-story-panels` | `<template x-for="entity in storyWorldEntities()" :key="'world-entity-' + entity.id">` |
| BI-0639 | 列表 | `x-for` | 7522 | 1 | `plan-3b-story-panels` | `<template x-for="entry in storyRuleEntries('entities').slice(0, 5)" :key="entry.id">` |
| BI-0640 | 列表 | `x-for` | 7528 | 1 | `plan-3b-story-panels` | `<template x-for="entity in storyCharacterEntities()" :key="'sidebar-character-' + entity.id">` |
| BI-0641 | 列表 | `x-for` | 7576 | 1 | `plan-3b-story-panels` | `<template x-for="entry in storyRuleEntries('relations').slice(0, 5)" :key="entry.id">` |
| BI-0642 | 列表 | `x-for` | 7582 | 1 | `plan-3b-story-panels` | `<template x-for="relationship in storyRelationships" :key="'sidebar-relationship-' + relationship.id">` |
| BI-0643 | 列表 | `x-for` | 7627 | 1 | `plan-3b-story-panels` | `<template x-for="entry in storyRuleEntries('threads').slice(0, 5)" :key="entry.id">` |
| BI-0644 | 列表 | `x-for` | 7759 | 1 | `plan-4-settings` | `<template x-for="note in searchResults" :key="note.path">` |
| BI-0645 | 列表 | `x-for` | 7827 | 1 | `plan-4-settings` | `<template x-for="[tag, count] in sortedTags" :key="tag">` |
| BI-0646 | 列表 | `x-for` | 7860 | 1 | `plan-4-settings` | `<template x-for="note in searchResults" :key="note.path">` |
| BI-0647 | 列表 | `x-for` | 7894 | 1 | `plan-4-settings` | `<template x-for="(heading, index) in outline" :key="index">` |
| BI-0648 | 列表 | `x-for` | 7938 | 1 | `plan-4-settings` | `<template x-for="(bl, index) in backlinks" :key="index">` |
| BI-0649 | 列表 | `x-for` | 7953 | 1 | `plan-4-settings` | `<template x-for="(ref, refIdx) in bl.references.slice(0, 2)" :key="refIdx">` |
| BI-0650 | 列表 | `x-for` | 8003 | 1 | `plan-4-settings` | `<template x-for="item in getSharedPanelItems()" :key="item.path">` |
| BI-0651 | 列表 | `x-for` | 8158 | 1 | `plan-4-settings` | `<template x-for="option in storyModelOptions()" :key="option.value">` |
| BI-0652 | 列表 | `x-for` | 8179 | 1 | `plan-4-settings` | `<template x-for="option in storyModelReasoningOptions()" :key="option.value">` |
| BI-0653 | 列表 | `x-for` | 8274 | 1 | `plan-4-settings` | `<template x-for="option in storyAgenticRagModelOptions()" :key="option.value">` |
| BI-0654 | 列表 | `x-for` | 8468 | 1 | `plan-4-settings` | `<template x-for="theme in availableThemes" :key="theme.id">` |
| BI-0655 | 列表 | `x-for` | 8483 | 1 | `plan-4-settings` | `<template x-for="loc in availableLocales" :key="loc.code">` |
| BI-0656 | 列表 | `x-for` | 8811 | 1 | `plan-3b-story-panels` | `<template x-for="item in storyTaskDockStatsItems()" :key="'story-task-dock-stat-' + item.key">` |
| BI-0657 | 列表 | `x-for` | 8909 | 1 | `plan-3b-story-panels` | `<template x-for="node in (graphData?.nodes \|\| []).slice(0, 10)" :key="'graph-source-' + node.id">` |
| BI-0658 | 列表 | `x-for` | 8934 | 1 | `plan-3b-story-panels` | `<template x-for="item in graphReferenceItems()" :key="item.path \|\| item.nodeId \|\| item.name">` |
| BI-0659 | 列表 | `x-for` | 8940 | 1 | `plan-3b-story-panels` | `<template x-for="reference in (item.references \|\| []).slice(0, 2)" :key="reference.line_number + ':' + reference.context">` |
| BI-0660 | 列表 | `x-for` | 9022 | 1 | `plan-2-workspace` | `<template x-for="(crumb, index) in homepageBreadcrumb()" :key="index">` |
| BI-0661 | 列表 | `x-for` | 9083 | 1 | `plan-2-workspace` | `<template x-for="folder in homepageFolders()" :key="folder.path">` |
| BI-0662 | 列表 | `x-for` | 9124 | 1 | `plan-2-workspace` | `<template x-for="note in homepageNotes().slice(0, HOMEPAGE_MAX_NOTES)" :key="note.path">` |
| BI-0663 | 列表 | `x-for` | 9661 | 1 | `plan-6-editor` | `<template x-for="diagnostic in storySemanticDiagnostics()" :key="'editor-context-diagnostic-' + diagnostic.id">` |
| BI-0664 | 列表 | `x-for` | 9679 | 1 | `plan-6-editor` | `<template x-for="entity in storyContextEntities()" :key="'editor-context-entity-' + entity.id">` |
| BI-0665 | 列表 | `x-for` | 9701 | 1 | `plan-6-editor` | `<template x-for="relationship in storyContextRelationships()" :key="'editor-context-relationship-' + relationship.id">` |
| BI-0666 | 列表 | `x-for` | 9771 | 1 | `plan-6-editor` | `<template x-for="kind in storySemanticHighlightKinds()" :key="'entity-highlight-kind-' + kind">` |
| BI-0667 | 列表 | `x-for` | 9851 | 1 | `plan-6-editor` | `<template x-for="tag in getMetadataTags().slice(0, 5)" :key="tag">` |
| BI-0668 | 列表 | `x-for` | 9866 | 1 | `plan-6-editor` | `<template x-for="field in getPriorityMetadataFields()" :key="field.key">` |
| BI-0669 | 列表 | `x-for` | 9903 | 1 | `plan-6-editor` | `<template x-for="tag in getMetadataTags()" :key="tag">` |
| BI-0670 | 列表 | `x-for` | 9919 | 1 | `plan-6-editor` | `<template x-for="field in getAllMetadataFields()" :key="field.key">` |
| BI-0671 | 列表 | `x-for` | 9925 | 1 | `plan-6-editor` | `<template x-for="item in field.value" :key="item">` |
| BI-0672 | 列表 | `x-for` | 10342 | 1 | `plan-2-workspace` | `<template x-for="template in availableTemplates" :key="template.name">` |
| BI-0673 | 列表 | `x-for` | 10573 | 1 | `plan-2-workspace` | `<template x-for="(note, index) in quickSwitcherResults" :key="note.path">` |
| BI-0674 | 显隐 | `x-show` | 5355 | 1 | — | `<div x-show="notesLoadingShowOverlay"` |
| BI-0675 | 显隐 | `x-show` | 5380 | 1 | `plan-3a-story-state` | `x-show="storyWorkspaceOpen"` |
| BI-0676 | 显隐 | `x-show` | 5399 | 1 | `plan-3a-story-state` | `x-show="storyProjectReady() && storyWorkspaceView !== 'project-setup'"` |
| BI-0677 | 显隐 | `x-show` | 5409 | 1 | `plan-3a-story-state` | `x-show="storyProjectReady() && storyWorkspaceView !== 'project-setup'"` |
| BI-0678 | 显隐 | `x-show` | 5418 | 1 | `plan-2-workspace` | `<div id="legacy-story-project-setup" x-show="storyWorkspaceView === 'project-setup'" x-cloak class="story-workspace-scroll flex-1 overflow-y-auto custom-scrollb` |
| BI-0679 | 显隐 | `x-show` | 5438 | 1 | `plan-2-workspace` | `<div x-show="storyError" x-cloak class="text-sm" style="color: var(--error, #b91c1c);" role="alert" x-text="storyError"></div>` |
| BI-0680 | 显隐 | `x-show` | 5446 | 1 | `plan-3a-story-state` | `<div id="story-overview-scroll" class="story-workspace-scroll flex-1 overflow-y-auto custom-scrollbar" x-show="storyWorkspaceView !== 'project-setup'" x-cloak @` |
| BI-0681 | 显隐 | `x-show` | 5448 | 1 | `plan-3a-story-state` | `<div id="story-overview-content" class="story-workspace-content story-overview-content" x-show="storyWorkspaceView === 'overview'" x-cloak>` |
| BI-0682 | 显隐 | `x-show` | 5462 | 1 | `plan-3a-story-state` | `<div x-show="storyCurrentChapter()" x-cloak class="mt-1 text-xs" style="color: var(--text-tertiary);" x-text="storyTaskDockHeadline()"></div>` |
| BI-0683 | 显隐 | `x-show` | 5537 | 1 | `plan-3a-story-state` | `<div x-show="storyCurrentChapter()" x-cloak class="px-4 pb-4">` |
| BI-0684 | 显隐 | `x-show` | 5551 | 1 | `plan-3a-story-state` | `<div class="space-y-1" x-show="storySemanticAnalysis && storySemanticDiagnostics().length > 0">` |
| BI-0685 | 显隐 | `x-show` | 5559 | 1 | `plan-3a-story-state` | `<div class="mt-4" x-show="storySemanticAnalysis && storySemanticReferences().length > 0">` |
| BI-0686 | 显隐 | `x-show` | 5573 | 1 | `plan-3a-story-state` | `<div x-show="storySemanticReferenceLoading" class="mt-2 text-xs" style="color: var(--text-tertiary);" x-text="t('common.loading')"></div>` |
| BI-0687 | 显隐 | `x-show` | 5574 | 1 | `plan-3a-story-state` | `<div x-show="!storySemanticReferenceLoading && storySemanticFoundReferences.length > 0" class="mt-2 space-y-1">` |
| BI-0688 | 显隐 | `x-show` | 5581 | 1 | `plan-3a-story-state` | `<form class="mt-4 grid gap-2 sm:grid-cols-[1fr_1fr_auto]" @submit.prevent="previewStoryRefactor()" x-show="storySemanticAnalysis && storySemanticReferences().le` |
| BI-0689 | 显隐 | `x-show` | 5591 | 1 | `plan-3a-story-state` | `<div x-show="storyRefactorPreview" x-cloak class="mt-3 rounded p-3 text-xs" style="background: var(--bg-primary); border: 1px solid var(--border-primary);">` |
| BI-0690 | 显隐 | `x-show` | 5594 | 1 | `plan-3a-story-state` | `<button type="button" class="rounded px-2 py-1" style="background: var(--accent-primary); color: white;" x-show="storyRefactorPreview?.changes?.length > 0" :dis` |
| BI-0691 | 显隐 | `x-show` | 5606 | 1 | `plan-3a-story-state` | `<section x-show="storySelectedEntityId" x-cloak class="rounded border" style="background: var(--bg-secondary); border-color: var(--border-primary);">` |
| BI-0692 | 显隐 | `x-show` | 5671 | 1 | `plan-3a-story-state` | `…lid var(--border-primary);" @click="insertStoryLink(entity)" x-show="currentNote" :aria-label="storyLabel('insert_story_link_fo…` |
| BI-0693 | 显隐 | `x-show` | 5773 | 1 | `plan-3a-story-state` | `<div x-show="storyCommitDiff && storyCommitDiff.base_commit_id === commit.id" x-cloak class="pb-2 text-xs" style="color: var(--text-secondary);" x-text="storyCo` |
| BI-0694 | 显隐 | `x-show` | 5780 | 1 | `plan-3a-story-state` | `<div id="story-delivery" class="story-workspace-content story-delivery-content" x-show="storyWorkspaceView === 'delivery'" x-cloak>` |
| BI-0695 | 显隐 | `x-show` | 5791 | 1 | `plan-3a-story-state` | `<div x-show="storyWorkflow.error" x-cloak class="rounded border px-4 py-3 text-sm" style="background: var(--bg-secondary); border-color: var(--error, #b91c1c); ` |
| BI-0696 | 显隐 | `x-show` | 5813 | 1 | `plan-3a-story-state` | `<div x-show="storyWorkflow.deliveryPreview?.issues?.length" x-cloak class="mt-4 space-y-2" role="alert">` |
| BI-0697 | 显隐 | `x-show` | 5846 | 1 | `plan-4-settings` | `<div id="story-tools" class="story-workspace-content story-tools-content" x-show="storyWorkspaceView === 'tools'" x-cloak>` |
| BI-0698 | 显隐 | `x-show` | 5866 | 1 | `plan-4-settings` | `<div x-show="storyError" x-cloak class="rounded px-4 py-3 text-sm" style="background: var(--bg-secondary); color: var(--error, #b91c1c); border: 1px solid var(-` |
| BI-0699 | 显隐 | `x-show` | 5868 | 1 | `plan-4-settings` | `<section id="story-tool-rag" role="tabpanel" x-show="storyToolView === 'rag'" x-cloak class="rounded border" style="background: var(--bg-secondary); border-colo` |
| BI-0700 | 显隐 | `x-show` | 5879 | 1 | `plan-4-settings` | `<span x-show="storyRagStatus" x-text="t('story.rag_provider_status') + ': ' + storyRagStatusLabel(storyRagStatus)"></span>` |
| BI-0701 | 显隐 | `x-show` | 5880 | 1 | `plan-4-settings` | `<span x-show="storyRagResults.length" x-text="t('story.rag_result_count', { count: storyRagResults.length })"></span>` |
| BI-0702 | 显隐 | `x-show` | 5888 | 1 | `plan-4-settings` | `…path \|\| result.source \|\| t('story.rag_source')"></span><span x-show="result.score !== undefined" x-text="result.score"></span><…` |
| BI-0703 | 显隐 | `x-show` | 5891 | 1 | `plan-4-settings` | `… result.id \|\| ('note:' + result.path), path: result.path })" x-show="result.path \|\| (result.id && result.id.startsWith('note:')…` |
| BI-0704 | 显隐 | `x-show` | 5925 | 1 | `plan-4-settings` | `<div x-show="storyContextBundle" x-cloak class="px-3 pb-3" aria-live="polite">` |
| BI-0705 | 显隐 | `x-show` | 5939 | 1 | `plan-4-settings` | `<section id="story-tool-jobs" role="tabpanel" x-show="storyToolView === 'jobs'" x-cloak class="space-y-5">` |
| BI-0706 | 显隐 | `x-show` | 5962 | 1 | `plan-4-settings` | `<button type="button" class="rounded px-2 py-1 text-xs" style="color: var(--accent-primary); border: 1px solid var(--border-primary);" x-show="job.status === 'q` |
| BI-0707 | 显隐 | `x-show` | 5963 | 1 | `plan-4-settings` | `<button type="button" class="rounded px-2 py-1 text-xs" style="color: var(--text-secondary); border: 1px solid var(--border-primary);" x-show="job.status === 'q` |
| BI-0708 | 显隐 | `x-show` | 5964 | 1 | `plan-4-settings` | `<button type="button" class="rounded px-2 py-1 text-xs" style="color: var(--accent-primary); border: 1px solid var(--border-primary);" x-show="job.status === 'f` |
| BI-0709 | 显隐 | `x-show` | 5971 | 1 | `plan-4-settings` | `<section x-show="storySelectedJob" x-cloak class="rounded border" style="background: var(--bg-secondary); border-color: var(--border-primary);">` |
| BI-0710 | 显隐 | `x-show` | 5980 | 1 | `plan-4-settings` | `<section id="story-tool-backup" role="tabpanel" x-show="storyToolView === 'backup'" x-cloak class="grid gap-5 lg:grid-cols-2">` |
| BI-0711 | 显隐 | `x-show` | 5981 | 1 | `plan-4-settings` | `…('common.loading') : t('story.create_backup')"></button><pre x-show="storyBackupResult" x-cloak class="rounded p-3 text-xs whit…` |
| BI-0712 | 显隐 | `x-show` | 5982 | 1 | `plan-4-settings` | `…BackupBusy" x-text="t('story.restore_backup')"></button><pre x-show="storyRestoreResult" x-cloak class="rounded p-3 text-xs whi…` |
| BI-0713 | 显隐 | `x-show` | 5985 | 1 | `plan-4-settings` | `<section id="story-tool-data" role="tabpanel" x-show="storyToolView === 'data'" x-cloak class="space-y-5">` |
| BI-0714 | 显隐 | `x-show` | 5986 | 1 | `plan-4-settings` | `…ndary);" x-text="JSON.stringify(result)"></div></template><p x-show="storySearchQuery && !storySearchResults.length" x-cloak cl…` |
| BI-0715 | 显隐 | `x-show` | 6004 | 1 | `plan-4-settings` | `<span x-show="storyUnifiedGraphLoading" role="status" x-text="t('common.loading')"></span>` |
| BI-0716 | 显隐 | `x-show` | 6006 | 1 | `plan-4-settings` | `<p x-show="storyUnifiedGraphError" x-cloak class="mt-2 text-xs" style="color: var(--error);" role="alert" x-text="storyUnifiedGraphError"></p>` |
| BI-0717 | 显隐 | `x-show` | 6007 | 1 | `plan-4-settings` | `<div x-show="!storyUnifiedGraphLoading && !storyUnifiedGraphError && !(storyUnifiedGraph.nodes \|\| []).length" class="mt-3 rounded p-3 text-sm" style="background` |
| BI-0718 | 显隐 | `x-show` | 6008 | 1 | `plan-4-settings` | `<div x-show="(storyUnifiedGraph.nodes \|\| []).length" class="mt-3 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">` |
| BI-0719 | 显隐 | `x-show` | 6024 | 1 | `plan-5-agent` | `<div class="agent-toggle-wrap zen-hide" x-show="!agentOpen" x-cloak>` |
| BI-0720 | 显隐 | `x-show` | 6045 | 1 | `plan-5-agent` | `x-show="agentOpen"` |
| BI-0721 | 显隐 | `x-show` | 6097 | 1 | `plan-5-agent` | `<span class="agent-panel-status-detail" x-show="agentHasActiveTurn()" x-text="agentTurnStatusLabel(agentActiveTurn())"></span>` |
| BI-0722 | 显隐 | `x-show` | 6120 | 1 | `plan-5-agent` | `x-show="agentStreamStatus !== 'idle'"` |
| BI-0723 | 显隐 | `x-show` | 6128 | 1 | `plan-5-agent` | `<span x-show="agentStreamStatus === 'reconnecting' && agentStreamRetryCount" class="ml-auto" x-text="'· ' + agentStreamRetryCount"></span>` |
| BI-0724 | 显隐 | `x-show` | 6133 | 1 | `plan-5-agent` | `x-show="agentTurnsForRender().length"` |
| BI-0725 | 显隐 | `x-show` | 6158 | 1 | `plan-5-agent` | `<div data-agent-empty class="agent-empty-state" x-show="!agentTurnsForRender().length">` |
| BI-0726 | 显隐 | `x-show` | 6173 | 1 | `plan-5-agent` | `x-show="agentTurnCanCollapse(turn)"` |
| BI-0727 | 显隐 | `x-show` | 6187 | 1 | `plan-5-agent` | `x-show="!agentTurnIsCollapsed(turn)"` |
| BI-0728 | 显隐 | `x-show` | 6192 | 1 | `plan-5-agent` | `x-show="turn.assistant_text"` |
| BI-0729 | 显隐 | `x-show` | 6211 | 1 | `plan-5-agent` | `x-show="agentTurnNeedsAnswerNotice(turn)"` |
| BI-0730 | 显隐 | `x-show` | 6228 | 1 | `plan-5-agent` | `x-show="agentTurnActivities(turn).length"` |
| BI-0731 | 显隐 | `x-show` | 6241 | 1 | `plan-5-agent` | `<div x-show="agentActivityExpanded(turn.id)" x-cloak class="agent-activity-list" :id="'agent-activity-' + turn.id">` |
| BI-0732 | 显隐 | `x-show` | 6247 | 1 | `plan-5-agent` | `<span x-show="agentEventDetail(event)" class="agent-activity-summary" x-text="agentEventDetail(event)"></span>` |
| BI-0733 | 显隐 | `x-show` | 6275 | 1 | `plan-5-agent` | `<span x-show="agentInteractionKind(turn, item) === 'approval'" class="agent-risk-badge" :data-risk="agentApprovalPreview(item).risk" x-text="agentRiskLabel(agen` |
| BI-0734 | 显隐 | `x-show` | 6281 | 1 | `plan-5-agent` | `<div class="agent-question-options" x-show="agentQuestionOptions(item).length">` |
| BI-0735 | 显隐 | `x-show` | 6290 | 1 | `plan-5-agent` | `x-show="agentApprovalPreview(item).canonical"` |
| BI-0736 | 显隐 | `x-show` | 6298 | 1 | `plan-5-agent` | `<div class="agent-interaction-preview" x-show="agentApprovalPreview(item).summary" x-text="agentApprovalPreview(item).summary"></div>` |
| BI-0737 | 显隐 | `x-show` | 6299 | 1 | `plan-5-agent` | `<div class="agent-interaction-meta" x-show="agentApprovalPreview(item).target">` |
| BI-0738 | 显隐 | `x-show` | 6303 | 1 | `plan-5-agent` | `<div class="agent-interaction-meta" x-show="agentApprovalPreview(item).cwd">` |
| BI-0739 | 显隐 | `x-show` | 6310 | 1 | `plan-5-agent` | `x-show="agentApprovalPreviewHasChanges(item)"` |
| BI-0740 | 显隐 | `x-show` | 6315 | 1 | `plan-5-agent` | `<code data-agent-approval-fields x-show="agentApprovalChangedFields(item)" x-text="agentApprovalChangedFields(item)"></code>` |
| BI-0741 | 显隐 | `x-show` | 6328 | 1 | `plan-5-agent` | `<pre class="agent-interaction-detail" x-show="agentApprovalPreview(item).diff" x-text="agentApprovalPreview(item).diff"></pre>` |
| BI-0742 | 显隐 | `x-show` | 6329 | 1 | `plan-5-agent` | `<details class="agent-interaction-args" x-show="!agentInteractionIsStoryDirection(turn, item)">` |
| BI-0743 | 显隐 | `x-show` | 6333 | 1 | `plan-5-agent` | `<div class="agent-interaction-preview agent-interaction-preview-error" x-show="agentApprovalPreview(item).error" x-text="agentApprovalPreview(item).error"></div` |
| BI-0744 | 显隐 | `x-show` | 6334 | 1 | `plan-5-agent` | `<div class="agent-interaction-meta" x-show="agentInteractionStatus(item)" x-text="agentInteractionStatus(item)"></div>` |
| BI-0745 | 显隐 | `x-show` | 6335 | 1 | `plan-5-agent` | `<div x-show="agentInteractionKind(turn, item) === 'approval'" class="agent-interaction-actions">` |
| BI-0746 | 显隐 | `x-show` | 6339 | 1 | `plan-5-agent` | `<div x-show="agentInteractionKind(turn, item) !== 'approval'" class="agent-question-answer">` |
| BI-0747 | 显隐 | `x-show` | 6349 | 1 | `plan-5-agent` | `<div x-show="turn.error_message" x-cloak data-agent-turn-error role="alert" class="agent-turn-error">` |
| BI-0748 | 显隐 | `x-show` | 6352 | 1 | `plan-5-agent` | `<div x-show="turn.error_code" x-cloak data-agent-turn-error-code class="agent-turn-error-code" x-text="storyLabel('agent_error_code') + ': ' + turn.error_code">` |
| BI-0749 | 显隐 | `x-show` | 6354 | 1 | `plan-5-agent` | `<div x-show="turn.status === 'outcome_unknown' && agentTurnOperations(turn).length" class="agent-turn-error-actions">` |
| BI-0750 | 显隐 | `x-show` | 6365 | 1 | `plan-5-agent` | `<div class="agent-turn-error-actions" x-show="['failed', 'canceled', 'expired', 'outcome_unknown'].includes(turn.status)">` |
| BI-0751 | 显隐 | `x-show` | 6374 | 1 | `plan-5-agent` | `<div x-show="agentError" x-cloak data-agent-error role="alert" class="rounded px-3 py-2 text-xs" style="border: 1px solid var(--error, #b91c1c); color: var(--er` |
| BI-0752 | 显隐 | `x-show` | 6457 | 1 | `plan-5-agent` | `<span class="agent-composer-state" x-show="agentHasActiveTurn()" x-text="agentPanelStatusLabel()"></span>` |
| BI-0753 | 显隐 | `x-show` | 6458 | 1 | `plan-5-agent` | `<span x-show="!agentHasActiveTurn()" aria-hidden="true"></span>` |
| BI-0754 | 显隐 | `x-show` | 6464 | 1 | `plan-5-agent` | `x-show="agentActiveTurn() && ['submitting', 'queued', 'running', 'waiting_user'].includes(agentActiveTurn()?.status)"` |
| BI-0755 | 显隐 | `x-show` | 6489 | 1 | `plan-3b-story-panels` | `x-show="storyContextOpen && !storyEditorHasChapter() && !mobileSidebarOpen"` |
| BI-0756 | 显隐 | `x-show` | 6503 | 1 | `plan-3b-story-panels` | `x-show="storyContextOpen && !storyEditorHasChapter()"` |
| BI-0757 | 显隐 | `x-show` | 6512 | 1 | `plan-3b-story-panels` | `<button type="button" class="px-2 py-1 rounded text-xs" style="color: var(--accent-primary);" x-cloak x-show="storyProjectReady()" @click="openStoryWorkspace()"` |
| BI-0758 | 显隐 | `x-show` | 6527 | 1 | `plan-3b-story-panels` | `<div x-show="storyLoading" class="px-3 py-3 text-sm" style="color: var(--text-secondary);" role="status" x-text="t('story.loading_context')"></div>` |
| BI-0759 | 显隐 | `x-show` | 6528 | 1 | `plan-3b-story-panels` | `<div x-show="storyError" x-cloak class="mx-3 mt-3 px-3 py-2 rounded text-sm" style="background: var(--bg-primary); color: var(--error); border: 1px solid var(--` |
| BI-0760 | 显隐 | `x-show` | 6560 | 1 | `plan-3b-story-panels` | `<div x-show="storyProjectReady()" x-cloak>` |
| BI-0761 | 显隐 | `x-show` | 6561 | 1 | `plan-3b-story-panels` | `<section id="story-current-chapter-context" class="story-context-section px-3 py-3" x-show="storyCurrentChapter()" x-cloak>` |
| BI-0762 | 显隐 | `x-show` | 6581 | 1 | `plan-3b-story-panels` | `<details id="story-context-linked-entities" class="story-context-section" open x-show="storyCurrentChapter()" x-cloak>` |
| BI-0763 | 显隐 | `x-show` | 6602 | 1 | `plan-3b-story-panels` | `<details id="story-context-linked-relationships" class="story-context-section" x-show="storyCurrentChapter()" x-cloak>` |
| BI-0764 | 显隐 | `x-show` | 6693 | 1 | `plan-3b-story-panels` | `<p x-show="entity.summary" class="mt-1 text-xs" style="color: var(--text-secondary);" x-text="entity.summary"></p>` |
| BI-0765 | 显隐 | `x-show` | 6705 | 1 | `plan-3b-story-panels` | `<div x-show="storyRelationshipEditingId" x-cloak class="flex items-center justify-between gap-2 text-xs" style="color: var(--text-secondary);">` |
| BI-0766 | 显隐 | `x-show` | 6785 | 1 | `plan-3b-story-panels` | `<div x-show="relationship.evidence?.length" class="mt-1" style="color: var(--text-secondary);" x-text="relationship.evidence.map(item => storyEvidenceLabel(item` |
| BI-0767 | 显隐 | `x-show` | 6807 | 1 | `plan-3b-story-panels` | `<p x-show="diagnostic.message \|\| storyDiagnosticMessage(diagnostic)" class="mt-1" style="color: var(--text-secondary);" x-text="storyDiagnosticMessage(diagnosti` |
| BI-0768 | 显隐 | `x-show` | 6827 | 1 | `plan-3b-story-panels` | `<button type="button" class="flex-1 rounded px-2 py-1 text-xs" style="background: var(--accent-light); color: var(--accent-primary);" x-show="proposal.status !=` |
| BI-0769 | 显隐 | `x-show` | 6828 | 1 | `plan-3b-story-panels` | `<span class="flex-1 rounded px-2 py-1 text-xs text-center" style="color: var(--text-tertiary); border: 1px solid var(--border-primary);" x-show="proposal.status` |
| BI-0770 | 显隐 | `x-show` | 6843 | 1 | `plan-4-settings` | `x-show="zenMode"` |
| BI-0771 | 显隐 | `x-show` | 6903 | 1 | `plan-2-workspace` | `x-show="mobileSidebarOpen"` |
| BI-0772 | 显隐 | `x-show` | 6956 | 1 | `plan-2-workspace` | `x-show="searchQuery.trim() && searchResults.length > 0"` |
| BI-0773 | 显隐 | `x-show` | 6978 | 1 | `plan-2-workspace` | `x-show="selectedTags.length > 0"` |
| BI-0774 | 显隐 | `x-show` | 7003 | 1 | `plan-2-workspace` | `x-show="outline.length > 0"` |
| BI-0775 | 显隐 | `x-show` | 7025 | 1 | `plan-2-workspace` | `x-show="_sharedNotePathsList.length > 0"` |
| BI-0776 | 显隐 | `x-show` | 7158 | 1 | `plan-2-workspace` | `x-show="backlinks.length > 0"` |
| BI-0777 | 显隐 | `x-show` | 7216 | 1 | `plan-2-workspace` | `<div id="sidebar-file-panel" x-show="activePanel === 'files'" x-transition:enter="transition ease-out duration-150" x-transition:enter-start="opacity-0" x-trans` |
| BI-0778 | 显隐 | `x-show` | 7243 | 1 | `plan-2-workspace` | `<div x-show="storyProjectReady()">` |
| BI-0779 | 显隐 | `x-show` | 7244 | 1 | `plan-2-workspace` | `<div id="sidebar-project-root" x-show="projectRoot" class="sidebar-project-root mb-2 rounded-lg">` |
| BI-0780 | 显隐 | `x-show` | 7253 | 1 | `plan-2-workspace` | `<div x-show="projectRootExpanded" x-transition class="border-t px-1.5 pb-1.5" style="border-color: var(--border-primary);">` |
| BI-0781 | 显隐 | `x-show` | 7256 | 1 | `plan-2-workspace` | `<div x-show="favoriteNotes.length > 0" class="mb-3">` |
| BI-0782 | 显隐 | `x-show` | 7275 | 1 | `plan-2-workspace` | `<div x-show="favoritesExpanded" x-transition:enter="transition ease-out duration-150" x-transition:enter-start="opacity-0 -translate-y-1" x-transition:enter-end` |
| BI-0783 | 显隐 | `x-show` | 7360 | 1 | `plan-2-workspace` | `<span x-show="!draggedItem" x-text="t('sidebar.drag_hint')"></span>` |
| BI-0784 | 显隐 | `x-show` | 7361 | 1 | `plan-2-workspace` | `<span x-show="draggedItem" x-text="t('sidebar.root_folder')"></span>` |
| BI-0785 | 显隐 | `x-show` | 7434 | 1 | `plan-3b-story-panels` | `<div id="story-world-panel" x-show="activePanel === 'story-world'" x-transition:enter="transition ease-out duration-150" x-transition:enter-start="opacity-0" x-` |
| BI-0786 | 显隐 | `x-show` | 7464 | 1 | `plan-3b-story-panels` | `<div x-show="storyRuleCount('world') === 0" class="mt-2 text-xs leading-5" style="color: var(--text-tertiary);" x-text="t('story.rule_no_items')"></div>` |
| BI-0787 | 显隐 | `x-show` | 7465 | 1 | `plan-3b-story-panels` | `<div x-show="storyRuleCount('world')" class="mt-2 space-y-1">` |
| BI-0788 | 显隐 | `x-show` | 7471 | 1 | `plan-3b-story-panels` | `<div x-show="storyWorldEntities().length" class="rounded-lg p-3" style="background: var(--bg-secondary); border: 1px solid var(--border-primary);">` |
| BI-0789 | 显隐 | `x-show` | 7487 | 1 | `plan-3b-story-panels` | `<div x-show="storySidebarError" x-cloak class="text-xs leading-5" style="color: var(--error, #b91c1c);" role="alert" x-text="storySidebarError"></div>` |
| BI-0790 | 显隐 | `x-show` | 7493 | 1 | `plan-3b-story-panels` | `<div id="story-entities-panel" x-show="activePanel === 'story-entities'" x-transition:enter="transition ease-out duration-150" x-transition:enter-start="opacity` |
| BI-0791 | 显隐 | `x-show` | 7520 | 1 | `plan-3b-story-panels` | `<div x-show="storyRuleCount('entities') === 0" class="mt-2 text-xs leading-5" style="color: var(--text-tertiary);" x-text="t('story.rule_no_items')"></div>` |
| BI-0792 | 显隐 | `x-show` | 7521 | 1 | `plan-3b-story-panels` | `<div x-show="storyRuleCount('entities')" class="mt-2 space-y-1">` |
| BI-0793 | 显隐 | `x-show` | 7526 | 1 | `plan-3b-story-panels` | `<div x-show="storyCharacterEntities().length" class="mt-3 space-y-2">` |
| BI-0794 | 显隐 | `x-show` | 7541 | 1 | `plan-3b-story-panels` | `<div x-show="storySidebarError" x-cloak class="text-xs leading-5" style="color: var(--error, #b91c1c);" role="alert" x-text="storySidebarError"></div>` |
| BI-0795 | 显隐 | `x-show` | 7547 | 1 | `plan-3b-story-panels` | `<div id="story-relations-panel" x-show="activePanel === 'story-relations'" x-transition:enter="transition ease-out duration-150" x-transition:enter-start="opaci` |
| BI-0796 | 显隐 | `x-show` | 7574 | 1 | `plan-3b-story-panels` | `<div x-show="storyRuleCount('relations') === 0" class="mt-2 text-xs leading-5" style="color: var(--text-tertiary);" x-text="t('story.rule_no_items')"></div>` |
| BI-0797 | 显隐 | `x-show` | 7575 | 1 | `plan-3b-story-panels` | `<div x-show="storyRuleCount('relations')" class="mt-2 space-y-1">` |
| BI-0798 | 显隐 | `x-show` | 7580 | 1 | `plan-3b-story-panels` | `<div x-show="storyRelationships.length" class="mt-3 space-y-2">` |
| BI-0799 | 显隐 | `x-show` | 7592 | 1 | `plan-3b-story-panels` | `<div x-show="storySidebarError" x-cloak class="text-xs leading-5" style="color: var(--error, #b91c1c);" role="alert" x-text="storySidebarError"></div>` |
| BI-0800 | 显隐 | `x-show` | 7598 | 1 | `plan-3b-story-panels` | `<div id="story-threads-panel" x-show="activePanel === 'story-threads'" x-transition:enter="transition ease-out duration-150" x-transition:enter-start="opacity-0` |
| BI-0801 | 显隐 | `x-show` | 7625 | 1 | `plan-3b-story-panels` | `<div x-show="storyRuleCount('threads') === 0" class="mt-2 text-xs leading-5" style="color: var(--text-tertiary);" x-text="t('story.rule_no_items')"></div>` |
| BI-0802 | 显隐 | `x-show` | 7626 | 1 | `plan-3b-story-panels` | `<div x-show="storyRuleCount('threads')" class="mt-2 space-y-1">` |
| BI-0803 | 显隐 | `x-show` | 7634 | 1 | `plan-3b-story-panels` | `<div x-show="storySidebarError" x-cloak class="text-xs leading-5" style="color: var(--error, #b91c1c);" role="alert" x-text="storySidebarError"></div>` |
| BI-0804 | 显隐 | `x-show` | 7640 | 1 | `plan-3b-story-panels` | `<div id="story-rag-panel" x-show="activePanel === 'story-rag'" x-transition:enter="transition ease-out duration-150" x-transition:enter-start="opacity-0" x-tran` |
| BI-0805 | 显隐 | `x-show` | 7660 | 1 | `plan-3b-story-panels` | `<div x-show="storyRagStatus \|\| storyRagResults.length" class="text-xs" style="color: var(--text-tertiary);" x-text="storyRagResults.length + ' · ' + (storyRagSt` |
| BI-0806 | 显隐 | `x-show` | 7664 | 1 | `plan-3b-story-panels` | `<div x-show="storyError" x-cloak class="text-xs leading-5" style="color: var(--error, #b91c1c);" role="alert" x-text="storyError"></div>` |
| BI-0807 | 显隐 | `x-show` | 7670 | 1 | `plan-3b-story-panels` | `<div id="story-graph-panel" x-show="activePanel === 'story-graph'" x-transition:enter="transition ease-out duration-150" x-transition:enter-start="opacity-0" x-` |
| BI-0808 | 显隐 | `x-show` | 7695 | 1 | `plan-3b-story-panels` | `<div x-show="storyUnifiedGraphError" x-cloak class="text-xs leading-5" style="color: var(--error, #b91c1c);" role="alert" x-text="storyUnifiedGraphError"></div>` |
| BI-0809 | 显隐 | `x-show` | 7701 | 1 | `plan-4-settings` | `<div x-show="activePanel === 'search'" x-transition:enter="transition ease-out duration-150" x-transition:enter-start="opacity-0" x-transition:enter-end="opacit` |
| BI-0810 | 显隐 | `x-show` | 7722 | 1 | `plan-4-settings` | `x-show="searchQuery.length > 0"` |
| BI-0811 | 显隐 | `x-show` | 7736 | 1 | `plan-4-settings` | `x-show="totalMatches > 0"` |
| BI-0812 | 显隐 | `x-show` | 7799 | 1 | `plan-4-settings` | `<div x-show="activePanel === 'tags'" x-transition:enter="transition ease-out duration-150" x-transition:enter-start="opacity-0" x-transition:enter-end="opacity-` |
| BI-0813 | 显隐 | `x-show` | 7807 | 1 | `plan-4-settings` | `<div x-show="selectedTags.length > 0" class="flex-shrink-0 px-2 py-2 border-b" style="border-color: var(--border-primary);">` |
| BI-0814 | 显隐 | `x-show` | 7871 | 1 | `plan-4-settings` | `<div x-show="searchResults.length === 0" class="px-3 py-4 text-center text-xs" style="color: var(--text-tertiary);" x-text="t('tags.no_matches')">` |
| BI-0815 | 显隐 | `x-show` | 7881 | 1 | `plan-4-settings` | `<div x-show="activePanel === 'outline'" x-transition:enter="transition ease-out duration-150" x-transition:enter-start="opacity-0" x-transition:enter-end="opaci` |
| BI-0816 | 显隐 | `x-show` | 7925 | 1 | `plan-4-settings` | `<div id="backlinks-panel" x-show="activePanel === 'backlinks'" x-transition:enter="transition ease-out duration-150" x-transition:enter-start="opacity-0" x-tran` |
| BI-0817 | 显隐 | `x-show` | 7994 | 1 | `plan-4-settings` | `<div x-show="activePanel === 'shared'" x-transition:enter="transition ease-out duration-150" x-transition:enter-start="opacity-0" x-transition:enter-end="opacit` |
| BI-0818 | 显隐 | `x-show` | 8690 | 1 | `plan-4-settings` | `<div x-show="authEnabled" class="mb-4">` |
| BI-0819 | 显隐 | `x-show` | 8730 | 1 | `plan-2-workspace` | `x-show="!sidebarPanelCollapsed"` |
| BI-0820 | 显隐 | `x-show` | 8743 | 1 | `plan-3b-story-panels` | `x-show="storyProjectReady()"` |
| BI-0821 | 显隐 | `x-show` | 8749 | 1 | `plan-3b-story-panels` | `<span x-show="!(storyTaskDockOpen \|\| statsExpanded) && statsPluginEnabled && currentNote && noteStats" class="story-task-dock-stats">` |
| BI-0822 | 显隐 | `x-show` | 8757 | 1 | `plan-3b-story-panels` | `<span x-show="!(storyTaskDockOpen \|\| statsExpanded) && statsPluginEnabled && currentNote && noteStats" class="story-task-dock-separator" aria-hidden="true">·</s` |
| BI-0823 | 显隐 | `x-show` | 8758 | 1 | `plan-3b-story-panels` | `<span x-show="!(storyTaskDockOpen \|\| statsExpanded)" class="story-task-dock-label story-task-dock-label-compact" x-text="t('story.task_dock')"></span>` |
| BI-0824 | 显隐 | `x-show` | 8759 | 1 | `plan-3b-story-panels` | `<span x-show="!(storyTaskDockOpen \|\| statsExpanded)" class="story-task-dock-separator" aria-hidden="true">·</span>` |
| BI-0825 | 显隐 | `x-show` | 8776 | 1 | `plan-3b-story-panels` | `<div id="story-task-dock-content" x-show="storyTaskDockOpen" x-cloak class="story-task-dock-content story-task-dock-content-unified">` |
| BI-0826 | 显隐 | `x-show` | 8806 | 1 | `plan-3b-story-panels` | `x-show="storyBottomDetailMode === 'stats' && statsPluginEnabled && currentNote && noteStats"` |
| BI-0827 | 显隐 | `x-show` | 8819 | 1 | `plan-3b-story-panels` | `<div id="story-task-dock-summary-content" x-show="storyBottomDetailMode === 'tasks' && storyTaskDockMode === 'summary'" x-cloak class="story-task-dock-summary-c` |
| BI-0828 | 显隐 | `x-show` | 8843 | 1 | `plan-3b-story-panels` | `<div x-show="storyProposals.length \|\| storyDiagnostics.length" class="text-xs" style="color: var(--text-tertiary);">` |
| BI-0829 | 显隐 | `x-show` | 8853 | 1 | `plan-3b-story-panels` | `x-show="showGraph"` |
| BI-0830 | 显隐 | `x-show` | 8890 | 1 | `plan-3b-story-panels` | `<p x-show="graphError" x-cloak class="mt-1 px-1 text-xs" style="color: var(--error);" role="alert" x-text="graphError"></p>` |
| BI-0831 | 显隐 | `x-show` | 8894 | 1 | `plan-3b-story-panels` | `<div x-show="!graphLoaded" class="flex items-center justify-center h-full">` |
| BI-0832 | 显隐 | `x-show` | 8903 | 1 | `plan-3b-story-panels` | `<div id="graph-source-list" x-show="graphLoaded && graphData && graphData.nodes && graphData.nodes.length" x-cloak class="graph-source-list">` |
| BI-0833 | 显隐 | `x-show` | 8917 | 1 | `plan-3b-story-panels` | `<aside id="graph-reference-inspector" x-show="graphFocusMode === 'references'" x-cloak class="graph-reference-inspector">` |
| BI-0834 | 显隐 | `x-show` | 8929 | 1 | `plan-3b-story-panels` | `<div x-show="graphNodeReferencesLoading" class="py-8 text-center text-sm" style="color: var(--text-secondary);" role="status" x-text="t('common.loading')"></div` |
| BI-0835 | 显隐 | `x-show` | 8930 | 1 | `plan-3b-story-panels` | `<div x-show="graphNodeReferencesError" x-cloak class="rounded p-3 text-xs" style="color: var(--error); border: 1px solid var(--error);" role="alert" x-text="gra` |
| BI-0836 | 显隐 | `x-show` | 8947 | 1 | `plan-3b-story-panels` | `<div x-show="!graphNodeReferencesLoading && !graphNodeReferencesError && !graphReferenceItems().length" class="rounded p-4 text-sm leading-6" style="background:` |
| BI-0837 | 显隐 | `x-show` | 9004 | 1 | `plan-2-workspace` | `<div class="mb-2" x-show="appName === 'StoryIDE'" aria-hidden="true">` |
| BI-0838 | 显隐 | `x-show` | 9011 | 1 | `plan-2-workspace` | `<div x-show="demoMode" class="mt-4 flex items-center px-4 py-2.5 text-sm rounded-lg" style="background: linear-gradient(135deg, #ff6b6b 0%, #ff8e53 100%); color` |
| BI-0839 | 显隐 | `x-show` | 9025 | 1 | `plan-2-workspace` | `x-show="index > 0"` |
| BI-0840 | 显隐 | `x-show` | 9048 | 1 | `plan-2-workspace` | `<span x-show="homepageFolders().length > 0">` |
| BI-0841 | 显隐 | `x-show` | 9160 | 1 | `plan-2-workspace` | `<div x-show="homepageNotes().length > HOMEPAGE_MAX_NOTES" class="mt-6 text-center">` |
| BI-0842 | 显隐 | `x-show` | 9248 | 1 | `plan-6-editor` | `<span x-show="isSaving" class="editor-toolbar-status" x-text="t('common.saving')"></span>` |
| BI-0843 | 显隐 | `x-show` | 9249 | 1 | `plan-6-editor` | `<span x-show="!isSaving && storyRuleSyncPending && currentNote" class="editor-toolbar-status" style="color: var(--warning, #a16207);" x-text="t('editor.story_sy` |
| BI-0844 | 显隐 | `x-show` | 9250 | 1 | `plan-6-editor` | `<span x-show="!isSaving && !storyRuleSyncPending && lastSaved" class="editor-toolbar-status" style="color: var(--success);" x-text="t('common.saved')"></span>` |
| BI-0845 | 显隐 | `x-show` | 9251 | 1 | `plan-6-editor` | `<span x-show="!isSaving && !lastSaved && lastEditedText" class="editor-toolbar-status hidden md:inline" x-text="t('editor.edited', {time: lastEditedText})"></sp` |
| BI-0846 | 显隐 | `x-show` | 9255 | 1 | `plan-6-editor` | `<div x-show="demoMode" class="flex items-center px-3 py-1.5 text-xs rounded-lg" style="background: linear-gradient(135deg, #ff6b6b 0%, #ff8e53 100%); color: whi` |
| BI-0847 | 显隐 | `x-show` | 9262 | 1 | `plan-6-editor` | `<div class="editor-toolbar-secondary" x-show="currentNote">` |
| BI-0848 | 显隐 | `x-show` | 9293 | 1 | `plan-6-editor` | `x-show="currentNote"` |
| BI-0849 | 显隐 | `x-show` | 9306 | 1 | `plan-6-editor` | `<svg x-show="isFavorite(currentNote)" class="w-4 h-4" fill="currentColor" viewBox="0 0 24 24">` |
| BI-0850 | 显隐 | `x-show` | 9310 | 1 | `plan-6-editor` | `<svg x-show="!isFavorite(currentNote)" x-cloak class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">` |
| BI-0851 | 显隐 | `x-show` | 9352 | 1 | `plan-6-editor` | `<svg x-show="!linkCopied" class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">` |
| BI-0852 | 显隐 | `x-show` | 9356 | 1 | `plan-6-editor` | `<svg x-show="linkCopied" x-cloak class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">` |
| BI-0853 | 显隐 | `x-show` | 9397 | 1 | `plan-6-editor` | `x-show="currentMedia && currentMediaType === 'drawing'"` |
| BI-0854 | 显隐 | `x-show` | 9547 | 1 | `plan-6-editor` | `x-show="!currentMedia && (viewMode === 'edit' \|\| viewMode === 'split')"` |
| BI-0855 | 显隐 | `x-show` | 9555 | 1 | `plan-6-editor` | `x-show="currentNote && storyCurrentChapter()"` |
| BI-0856 | 显隐 | `x-show` | 9586 | 1 | `plan-6-editor` | `x-show="currentNote && storyProjectReady() && !storyCurrentChapter()"` |
| BI-0857 | 显隐 | `x-show` | 9607 | 1 | `plan-6-editor` | `x-show="storyEditorContextOpen && storyEditorHasChapter()"` |
| BI-0858 | 显隐 | `x-show` | 9619 | 1 | `plan-6-editor` | `<span x-show="storyCurrentChapter()?.current_revision_id" x-text="storyCurrentChapter()?.current_revision_id"></span>` |
| BI-0859 | 显隐 | `x-show` | 9648 | 1 | `plan-6-editor` | `<div x-show="storySemanticError" x-cloak class="rounded px-3 py-2 text-xs" style="color: var(--error); background: var(--bg-primary); border: 1px solid var(--er` |
| BI-0860 | 显隐 | `x-show` | 9758 | 1 | `plan-6-editor` | `<div id="editor-semantic-gutter" x-show="storyCurrentChapter()" x-cloak class="editor-semantic-gutter flex flex-wrap items-center gap-2 px-3 py-1.5 text-[11px]"` |
| BI-0861 | 显隐 | `x-show` | 9761 | 1 | `plan-6-editor` | `<span class="editor-semantic-gutter-status" x-show="storySemanticLoading" x-text="t('common.loading')"></span>` |
| BI-0862 | 显隐 | `x-show` | 9762 | 1 | `plan-6-editor` | `<span class="editor-semantic-gutter-status" x-show="!storySemanticLoading && storySemanticAnalysis" x-text="t('story.semantic_references') + ': ' + storySemanti` |
| BI-0863 | 显隐 | `x-show` | 9769 | 1 | `plan-6-editor` | `<select id="story-entity-highlight-kind" x-show="storyEntityHighlightEnabled" x-model="storyEntityHighlightKind" @change="setStoryEntityHighlightKind(storyEntit` |
| BI-0864 | 显隐 | `x-show` | 9776 | 1 | `plan-6-editor` | `<span class="editor-semantic-gutter-stats" x-show="!storySemanticLoading && storySemanticAnalysis" x-text="storySemanticMentionSummary()"></span>` |
| BI-0865 | 显隐 | `x-show` | 9787 | 1 | `plan-6-editor` | `x-show="syntaxHighlightEnabled \|\| storySemanticHighlightActive()"` |
| BI-0866 | 显隐 | `x-show` | 9818 | 1 | `plan-6-editor` | `x-show="!currentMedia && viewMode === 'split'"` |
| BI-0867 | 显隐 | `x-show` | 9828 | 1 | `plan-6-editor` | `x-show="(viewMode === 'preview' \|\| viewMode === 'split') && !currentMedia"` |
| BI-0868 | 显隐 | `x-show` | 9835 | 1 | `plan-6-editor` | `x-show="(getHasMetadata() \|\| currentNote) && currentNote"` |
| BI-0869 | 显隐 | `x-show` | 9840 | 1 | `plan-6-editor` | `x-show="!metadataExpanded"` |
| BI-0870 | 显隐 | `x-show` | 9880 | 1 | `plan-6-editor` | `x-show="metadataExpanded"` |
| BI-0871 | 显隐 | `x-show` | 9909 | 1 | `plan-6-editor` | `<span x-show="!getMetadataTags().length" class="text-xs" style="color: var(--text-tertiary);" x-text="t('tags.no_note_tags')"></span>` |
| BI-0872 | 显隐 | `x-show` | 10041 | 1 | `plan-6-editor` | `x-show="drawingTextActive"` |
| BI-0873 | 显隐 | `x-show` | 10078 | 1 | `plan-6-editor` | `x-show="!storyProjectReady() && statsPluginEnabled && currentNote && noteStats"` |
| BI-0874 | 显隐 | `x-show` | 10085 | 1 | `plan-6-editor` | `x-show="!statsExpanded && !storyProjectReady()"` |
| BI-0875 | 显隐 | `x-show` | 10113 | 1 | `plan-6-editor` | `x-show="statsExpanded && !storyProjectReady()"` |
| BI-0876 | 显隐 | `x-show` | 10230 | 1 | `plan-2-workspace` | `x-show="showNewDropdown"` |
| BI-0877 | 显隐 | `x-show` | 10320 | 1 | `plan-2-workspace` | `<div x-show="showTemplateModal"` |
| BI-0878 | 显隐 | `x-show` | 10377 | 1 | `plan-2-workspace` | `<div x-show="availableTemplates.length === 0" class="mb-4 text-sm p-3 rounded" style="background-color: var(--bg-tertiary); color: var(--text-secondary);" x-tex` |
| BI-0879 | 显隐 | `x-show` | 10407 | 1 | `plan-2-workspace` | `<div id="legacy-create-name-modal" x-show="showCreateNameModal"` |
| BI-0880 | 显隐 | `x-show` | 10417 | 1 | `plan-2-workspace` | `<p x-show="createNameModalHelpText().trim()" class="text-sm mb-4 whitespace-pre-line" style="color: var(--text-secondary);" x-text="createNameModalHelpText()"><` |
| BI-0881 | 显隐 | `x-show` | 10455 | 1 | `plan-2-workspace` | `<div x-show="showRenameFolderModal"` |
| BI-0882 | 显隐 | `x-show` | 10503 | 1 | `plan-2-workspace` | `<div id="legacy-confirm-modal" x-show="showConfirmModal"` |
| BI-0883 | 显隐 | `x-show` | 10543 | 1 | `plan-2-workspace` | `<div id="legacy-quick-switcher" x-show="showQuickSwitcher"` |
| BI-0884 | 显隐 | `x-show` | 10587 | 1 | `plan-2-workspace` | `<div class="text-xs truncate" style="color: var(--text-secondary);" x-show="note.folder" x-text="note.folder"></div>` |
| BI-0885 | 显隐 | `x-show` | 10593 | 1 | `plan-2-workspace` | `<div x-show="!quickSwitcherQuery.trim() && quickSwitcherResults.length > 0"` |
| BI-0886 | 显隐 | `x-show` | 10610 | 1 | `plan-4-settings` | `<div x-show="showShareModal"` |
| BI-0887 | 显隐 | `x-show` | 10628 | 1 | `plan-4-settings` | `<div x-show="shareLoading" class="text-center py-4">` |
| BI-0888 | 显隐 | `x-show` | 10633 | 1 | `plan-4-settings` | `<div x-show="!shareLoading && !shareInfo?.shared">` |
| BI-0889 | 显隐 | `x-show` | 10642 | 1 | `plan-4-settings` | `<div x-show="!shareUseRandomLink" class="mb-3">` |
| BI-0890 | 显隐 | `x-show` | 10678 | 1 | `plan-4-settings` | `<div x-show="!shareLoading && shareInfo?.shared">` |
| BI-0891 | 显隐 | `x-show` | 10701 | 1 | `plan-4-settings` | `<svg x-show="!shareLinkCopied" class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">` |
| BI-0892 | 显隐 | `x-show` | 10704 | 1 | `plan-4-settings` | `<svg x-show="shareLinkCopied" x-cloak class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">` |
| BI-0893 | 显隐 | `x-show` | 10715 | 1 | `plan-4-settings` | `<span x-show="shareSlugChanged()" x-text="' - ' + t('share.link_not_saved')"></span>` |
| BI-0894 | 显隐 | `x-show` | 10723 | 1 | `plan-4-settings` | `x-show="shareSlugChanged()"` |
| BI-0895 | 显隐 | `x-show` | 10753 | 1 | `plan-4-settings` | `<div x-show="showShareQR"` |
| BI-0896 | 显隐 | `x-show` | 10821 | 1 | `plan-2-workspace` | `x-show="searchQuery.trim() && searchResults.length > 0"` |
| BI-0897 | 显隐 | `x-show` | 10841 | 1 | `plan-2-workspace` | `x-show="selectedTags.length > 0"` |
| BI-0898 | 展示 | `x-text` | 5370 | 1 | — | `<span class="text-sm" x-text="t('sidebar.loading_notes')"></span>` |
| BI-0899 | 展示 | `x-text` | 5390 | 1 | `plan-3a-story-state` | `<div class="story-workspace-header-eyebrow" x-text="storyWorkspaceView === 'project-setup' ? (storyProjectClaimId ? t('story.claim_project') : t('story.new_proj` |
| BI-0900 | 展示 | `x-text` | 5391 | 1 | `plan-3a-story-state` | `<h1 class="story-workspace-title" x-text="storyWorkspaceView === 'project-setup' ? (storyProjectClaimId ? t('story.claim_project') : t('story.project_entry_titl` |
| BI-0901 | 展示 | `x-text` | 5402 | 1 | `plan-3a-story-state` | `x-text="t('story.delivery')"` |
| BI-0902 | 展示 | `x-text` | 5412 | 1 | `plan-3a-story-state` | `x-text="t('story.open_tools')"` |
| BI-0903 | 展示 | `x-text` | 5414 | 1 | `plan-3a-story-state` | `<button type="button" class="btn btn-secondary story-workspace-action" @click="closeStoryWorkspace()" x-text="t('story.back_to_document')"></button>` |
| BI-0904 | 展示 | `x-text` | 5421 | 1 | `plan-2-workspace` | `<div class="text-sm font-semibold" style="color: var(--text-primary);" x-text="t('story.project_entry_heading')"></div>` |
| BI-0905 | 展示 | `x-text` | 5422 | 1 | `plan-2-workspace` | `<p class="mt-2 text-sm leading-6" style="color: var(--text-secondary);" x-text="storyProjectClaimId ? t('story.claim_project_description') : t('story.project_en` |
| BI-0906 | 展示 | `x-text` | 5426 | 1 | `plan-2-workspace` | `<label class="block text-sm font-medium mb-1" style="color: var(--text-primary);" for="story-project-setup-id" x-text="t('story.project_id')"></label>` |
| BI-0907 | 展示 | `x-text` | 5428 | 1 | `plan-2-workspace` | `<p class="mt-1 text-xs" style="color: var(--text-tertiary);" x-text="t('story.project_id_help')"></p>` |
| BI-0908 | 展示 | `x-text` | 5431 | 1 | `plan-2-workspace` | `<label class="block text-sm font-medium mb-1" style="color: var(--text-primary);" for="story-project-setup-name" x-text="t('story.new_project_name')"></label>` |
| BI-0909 | 展示 | `x-text` | 5435 | 1 | `plan-2-workspace` | `<label class="block text-sm font-medium mb-1" style="color: var(--text-primary);" for="story-project-setup-description" x-text="t('story.description_optional')"` |
| BI-0910 | 展示 | `x-text` | 5438 | 1 | `plan-2-workspace` | `<div x-show="storyError" x-cloak class="text-sm" style="color: var(--error, #b91c1c);" role="alert" x-text="storyError"></div>` |
| BI-0911 | 展示 | `x-text` | 5440 | 1 | `plan-2-workspace` | `…solid var(--border-primary);" @click="closeStoryWorkspace()" x-text="t('common.cancel')"></button>` |
| BI-0912 | 展示 | `x-text` | 5441 | 1 | `plan-2-workspace` | `<button type="submit" class="rounded px-4 py-2 text-sm font-medium text-white" style="background: var(--accent-primary);" x-text="storyProjectClaimId ? t('story` |
| BI-0913 | 展示 | `x-text` | 5450 | 1 | `plan-3a-story-state` | `…g" @click="scrollStoryWorkspaceTo('story-continue-writing')" x-text="t('story.continue_writing')"></button>` |
| BI-0914 | 展示 | `x-text` | 5451 | 1 | `plan-3a-story-state` | `…-chapters" @click="scrollStoryWorkspaceTo('story-chapters')" x-text="t('story.chapters')"></button>` |
| BI-0915 | 展示 | `x-text` | 5452 | 1 | `plan-3a-story-state` | `…n" @click="scrollStoryWorkspaceTo('story-settings-section')" x-text="t('story.settings')"></button>` |
| BI-0916 | 展示 | `x-text` | 5453 | 1 | `plan-3a-story-state` | `…lick="scrollStoryWorkspaceTo('story-relationships-section')" x-text="t('story.relationships')"></button>` |
| BI-0917 | 展示 | `x-text` | 5454 | 1 | `plan-3a-story-state` | `…ary" @click="scrollStoryWorkspaceTo('story-canon-boundary')" x-text="t('story.canon_changes')"></button>` |
| BI-0918 | 展示 | `x-text` | 5455 | 1 | `plan-3a-story-state` | `…click="scrollStoryWorkspaceTo('story-deterministic-checks')" x-text="t('story.deterministic_checks')"></button>` |
| BI-0919 | 展示 | `x-text` | 5460 | 1 | `plan-3a-story-state` | `<div class="text-sm font-semibold" style="color: var(--text-primary);" x-text="t('story.continue_writing')"></div>` |
| BI-0920 | 展示 | `x-text` | 5461 | 1 | `plan-3a-story-state` | `<div class="mt-1 text-sm truncate" style="color: var(--text-secondary);" x-text="storyCurrentChapter()?.title \|\| t('story.choose_chapter_to_continue')"></div>` |
| BI-0921 | 展示 | `x-text` | 5462 | 1 | `plan-3a-story-state` | `<div x-show="storyCurrentChapter()" x-cloak class="mt-1 text-xs" style="color: var(--text-tertiary);" x-text="storyTaskDockHeadline()"></div>` |
| BI-0922 | 展示 | `x-text` | 5470 | 1 | `plan-3a-story-state` | `x-text="storyCurrentChapter() ? t('story.open_chapter') : t('story.new_chapter')"` |
| BI-0923 | 展示 | `x-text` | 5477 | 1 | `plan-3a-story-state` | `<span class="story-overview-stat" x-text="t('story.settings_count', { count: storyDisplayEntities().length })"></span>` |
| BI-0924 | 展示 | `x-text` | 5478 | 1 | `plan-3a-story-state` | `<span class="story-overview-stat" x-text="t('story.chapters_count', { count: storyChapters.length })"></span>` |
| BI-0925 | 展示 | `x-text` | 5479 | 1 | `plan-3a-story-state` | `<span class="story-overview-stat" x-text="t('story.relationships_count', { count: storyRelationships.length })"></span>` |
| BI-0926 | 展示 | `x-text` | 5480 | 1 | `plan-3a-story-state` | `<span class="story-overview-stat" x-text="t('story.findings_count', { count: (storyDiagnostics \|\| []).length })"></span>` |
| BI-0927 | 展示 | `x-text` | 5481 | 1 | `plan-3a-story-state` | `<span class="story-overview-stat" x-text="t('story.canon_change_count', { count: storyProposals.length })"></span>` |
| BI-0928 | 展示 | `x-text` | 5483 | 1 | `plan-3a-story-state` | `<button type="button" class="btn btn-secondary story-overview-context-toggle" @click="toggleStoryContext()" x-text="t('story.toggle_context')"></button>` |
| BI-0929 | 展示 | `x-text` | 5488 | 1 | `plan-3a-story-state` | `<div id="story-map-agent-entry-title" class="text-sm font-semibold" style="color: var(--text-primary);" x-text="t('story.story_map_agent_title')"></div>` |
| BI-0930 | 展示 | `x-text` | 5489 | 1 | `plan-3a-story-state` | `<p class="mt-1 text-xs leading-5" style="color: var(--text-secondary);" x-text="t('story.story_map_agent_description')"></p>` |
| BI-0931 | 展示 | `x-text` | 5492 | 1 | `plan-3a-story-state` | `<button type="button" class="rounded px-3 py-2 text-sm font-medium text-white" style="background: var(--accent-primary);" @click="openAgentPanel()" x-text="t('s` |
| BI-0932 | 展示 | `x-text` | 5493 | 1 | `plan-3a-story-state` | `…ar(--border-primary);" @click="openSidebarPanel('settings')" x-text="t('story.open_global_settings')"></button>` |
| BI-0933 | 展示 | `x-text` | 5501 | 1 | `plan-3a-story-state` | `<div class="font-semibold" x-text="t('story.chapters')"></div>` |
| BI-0934 | 展示 | `x-text` | 5502 | 1 | `plan-3a-story-state` | `<div class="text-xs mt-1" style="color: var(--text-tertiary);" x-text="t('story.chapter_base_hint')"></div>` |
| BI-0935 | 展示 | `x-text` | 5505 | 1 | `plan-3a-story-state` | `<span class="text-xs" style="color: var(--text-tertiary);" x-text="storyChapters.length"></span>` |
| BI-0936 | 展示 | `x-text` | 5506 | 1 | `plan-3a-story-state` | `…"refreshStorySemantics()" :disabled="!storyCurrentChapter()" x-text="t('story.semantic_check')"></button>` |
| BI-0937 | 展示 | `x-text` | 5513 | 1 | `plan-3a-story-state` | `<option value="planned" x-text="t('story.chapter_status_planned')"></option>` |
| BI-0938 | 展示 | `x-text` | 5514 | 1 | `plan-3a-story-state` | `<option value="drafting" x-text="t('story.chapter_status_drafting')"></option>` |
| BI-0939 | 展示 | `x-text` | 5515 | 1 | `plan-3a-story-state` | `<option value="review" x-text="t('story.chapter_status_review')"></option>` |
| BI-0940 | 展示 | `x-text` | 5516 | 1 | `plan-3a-story-state` | `<option value="completed" x-text="t('story.chapter_status_completed')"></option>` |
| BI-0941 | 展示 | `x-text` | 5518 | 1 | `plan-3a-story-state` | `<button type="submit" class="rounded px-3 py-2 text-sm font-medium text-white" style="background: var(--accent-primary);" x-text="t('story.bind_chapter')"></but` |
| BI-0942 | 展示 | `x-text` | 5522 | 1 | `plan-3a-story-state` | `<p class="story-empty-state" role="status" x-text="t('story.no_chapters')"></p>` |
| BI-0943 | 展示 | `x-text` | 5527 | 1 | `plan-3a-story-state` | `<div class="font-medium truncate" style="color: var(--text-primary);" x-text="chapter.title"></div>` |
| BI-0944 | 展示 | `x-text` | 5528 | 1 | `plan-3a-story-state` | `<div class="text-xs mt-1 truncate" style="color: var(--text-tertiary);" x-text="chapter.note_path + ' · ' + chapter.current_revision_id"></div>` |
| BI-0945 | 展示 | `x-text` | 5531 | 1 | `plan-3a-story-state` | `<span class="text-xs" style="color: var(--text-secondary);" x-text="t('story.chapter_status_' + chapter.status)"></span>` |
| BI-0946 | 展示 | `x-text` | 5532 | 1 | `plan-3a-story-state` | `…d var(--border-primary);" @click="openStoryChapter(chapter)" x-text="t('story.open_chapter')"></button>` |
| BI-0947 | 展示 | `x-text` | 5539 | 1 | `plan-3a-story-state` | `<div class="text-xs font-semibold uppercase tracking-wide" style="color: var(--text-tertiary);" x-text="t('story.semantic_diagnostics')"></div>` |
| BI-0948 | 展示 | `x-text` | 5540 | 1 | `plan-3a-story-state` | `<span class="text-xs" style="color: var(--text-tertiary);" x-text="storySemanticAnalysis ? t('story.semantic_references') + ': ' + storySemanticAnalysis.referen` |
| BI-0949 | 展示 | `x-text` | 5543 | 1 | `plan-3a-story-state` | `<p class="text-sm" style="color: var(--text-tertiary);" x-text="t('common.loading')"></p>` |
| BI-0950 | 展示 | `x-text` | 5546 | 1 | `plan-3a-story-state` | `<p class="text-sm" style="color: var(--accent-danger, #dc2626);" x-text="storySemanticError"></p>` |
| BI-0951 | 展示 | `x-text` | 5549 | 1 | `plan-3a-story-state` | `<p class="text-sm" style="color: var(--text-tertiary);" x-text="t('story.semantic_no_diagnostics')"></p>` |
| BI-0952 | 展示 | `x-text` | 5554 | 1 | `plan-3a-story-state` | `<span class="min-w-0 truncate" style="color: var(--text-primary);" x-text="diagnostic.message"></span>` |
| BI-0953 | 展示 | `x-text` | 5555 | 1 | `plan-3a-story-state` | `<span class="shrink-0" :class="diagnostic.severity === 'error' ? 'text-red-600' : 'text-amber-600'" x-text="diagnostic.severity === 'error' ? t('story.semantic_` |
| BI-0954 | 展示 | `x-text` | 5560 | 1 | `plan-3a-story-state` | `<div class="text-xs font-semibold uppercase tracking-wide mb-2" style="color: var(--text-tertiary);" x-text="t('story.semantic_reference_list')"></div>` |
| BI-0955 | 展示 | `x-text` | 5564 | 1 | `plan-3a-story-state` | `<span class="min-w-0 truncate" style="color: var(--text-primary);" x-text="reference.label \|\| reference.target"></span>` |
| BI-0956 | 展示 | `x-text` | 5566 | 1 | `plan-3a-story-state` | `<span class="shrink-0" :class="semanticReferenceStateClass(reference.state)" x-text="storySemanticStateLabel(reference.state)"></span>` |
| BI-0957 | 展示 | `x-text` | 5567 | 1 | `plan-3a-story-state` | `…(reference)" @click="openStorySemanticDefinition(reference)" x-text="t('story.semantic_go_to')"></button>` |
| BI-0958 | 展示 | `x-text` | 5568 | 1 | `plan-3a-story-state` | `…(--border-primary);" @click="findStoryReferences(reference)" x-text="t('story.semantic_find_references')"></button>` |
| BI-0959 | 展示 | `x-text` | 5573 | 1 | `plan-3a-story-state` | `<div x-show="storySemanticReferenceLoading" class="mt-2 text-xs" style="color: var(--text-tertiary);" x-text="t('common.loading')"></div>` |
| BI-0960 | 展示 | `x-text` | 5575 | 1 | `plan-3a-story-state` | `<div class="text-[11px]" style="color: var(--text-tertiary);" x-text="t('story.semantic_found_references', { count: storySemanticFoundReferences.length })"></di` |
| BI-0961 | 展示 | `x-text` | 5577 | 1 | `plan-3a-story-state` | `… var(--bg-primary);" @click="openStoryFoundReference(found)" x-text="found.chapter_title + ' · ' + found.note_path"></button>` |
| BI-0962 | 展示 | `x-text` | 5583 | 1 | `plan-3a-story-state` | `<option value="" x-text="t('story.semantic_refactor_entity')"></option>` |
| BI-0963 | 展示 | `x-text` | 5585 | 1 | `plan-3a-story-state` | `<option :value="entity.id" x-text="entity.name"></option>` |
| BI-0964 | 展示 | `x-text` | 5589 | 1 | `plan-3a-story-state` | `<button type="submit" class="rounded px-2 py-1.5 text-xs" style="background: var(--accent-light); color: var(--accent-primary);" x-text="t('story.semantic_previ` |
| BI-0965 | 展示 | `x-text` | 5593 | 1 | `plan-3a-story-state` | `<span style="color: var(--text-secondary);" x-text="storyRefactorPreview?.changes?.length ? t('story.semantic_change_count', { count: storyRefactorPreview.chang` |
| BI-0966 | 展示 | `x-text` | 5594 | 1 | `plan-3a-story-state` | `… :disabled="storyRefactorBusy" @click="applyStoryRefactor()" x-text="t('story.semantic_apply')"></button>` |
| BI-0967 | 展示 | `x-text` | 5598 | 1 | `plan-3a-story-state` | `<code class="break-all" style="color: var(--text-tertiary);" x-text="change.original"></code>` |
| BI-0968 | 展示 | `x-text` | 5599 | 1 | `plan-3a-story-state` | `<code class="break-all" style="color: var(--accent-primary);" x-text="change.replacement"></code>` |
| BI-0969 | 展示 | `x-text` | 5609 | 1 | `plan-3a-story-state` | `<div class="text-xs font-semibold uppercase tracking-wide" style="color: var(--text-tertiary);" x-text="t('story.setting')"></div>` |
| BI-0970 | 展示 | `x-text` | 5610 | 1 | `plan-3a-story-state` | `<div class="font-semibold" style="color: var(--text-primary);" x-text="storyEntityEditorDraft.name"></div>` |
| BI-0971 | 展示 | `x-text` | 5612 | 1 | `plan-3a-story-state` | `…id var(--border-primary);" @click="closeStoryEntityEditor()" x-text="t('story.back_to_settings')"></button>` |
| BI-0972 | 展示 | `x-text` | 5617 | 1 | `plan-3a-story-state` | `<option value="character" x-text="storyKindLabel('character')"></option>` |
| BI-0973 | 展示 | `x-text` | 5618 | 1 | `plan-3a-story-state` | `<option value="organization" x-text="storyKindLabel('organization')"></option>` |
| BI-0974 | 展示 | `x-text` | 5619 | 1 | `plan-3a-story-state` | `<option value="faction" x-text="storyKindLabel('faction')"></option>` |
| BI-0975 | 展示 | `x-text` | 5620 | 1 | `plan-3a-story-state` | `<option value="place" x-text="storyKindLabel('place')"></option>` |
| BI-0976 | 展示 | `x-text` | 5621 | 1 | `plan-3a-story-state` | `<option value="world" x-text="storyKindLabel('world')"></option>` |
| BI-0977 | 展示 | `x-text` | 5622 | 1 | `plan-3a-story-state` | `<option value="term" x-text="storyKindLabel('term')"></option>` |
| BI-0978 | 展示 | `x-text` | 5623 | 1 | `plan-3a-story-state` | `<option value="world_rule" x-text="storyKindLabel('world_rule')"></option>` |
| BI-0979 | 展示 | `x-text` | 5624 | 1 | `plan-3a-story-state` | `<option value="object" x-text="storyKindLabel('object')"></option>` |
| BI-0980 | 展示 | `x-text` | 5625 | 1 | `plan-3a-story-state` | `<option value="event" x-text="storyKindLabel('event')"></option>` |
| BI-0981 | 展示 | `x-text` | 5626 | 1 | `plan-3a-story-state` | `<option value="thread" x-text="storyKindLabel('thread')"></option>` |
| BI-0982 | 展示 | `x-text` | 5627 | 1 | `plan-3a-story-state` | `<option value="fact" x-text="storyKindLabel('fact')"></option>` |
| BI-0983 | 展示 | `x-text` | 5635 | 1 | `plan-3a-story-state` | `<option value="active" x-text="storyStatusLabel('active')"></option>` |
| BI-0984 | 展示 | `x-text` | 5636 | 1 | `plan-3a-story-state` | `<option value="archived" x-text="storyStatusLabel('archived')"></option>` |
| BI-0985 | 展示 | `x-text` | 5637 | 1 | `plan-3a-story-state` | `<option value="stale" x-text="storyStatusLabel('stale')"></option>` |
| BI-0986 | 展示 | `x-text` | 5639 | 1 | `plan-3a-story-state` | `<button type="submit" class="rounded px-3 py-2 text-sm" style="background: var(--accent-primary); color: white;" x-text="t('story.save_setting')"></button>` |
| BI-0987 | 展示 | `x-text` | 5647 | 1 | `plan-3a-story-state` | `<div class="font-semibold flex-1" x-text="t('story.settings')"></div>` |
| BI-0988 | 展示 | `x-text` | 5653 | 1 | `plan-3a-story-state` | `<span x-text="storyEntityDisplayNotice()"></span>` |
| BI-0989 | 展示 | `x-text` | 5654 | 1 | `plan-3a-story-state` | `<button type="button" @click="storyShowHiddenEntities = !storyShowHiddenEntities" x-text="storyShowHiddenEntities ? t('story.settings_show_clean') : t('story.se` |
| BI-0990 | 展示 | `x-text` | 5658 | 1 | `plan-3a-story-state` | `<p class="story-empty-state" data-empty-state="story-settings" role="status" x-text="t('story.settings_empty_cta')"></p>` |
| BI-0991 | 展示 | `x-text` | 5661 | 1 | `plan-3a-story-state` | `<p class="story-empty-state" role="status" x-text="t('story.no_filter_results')"></p>` |
| BI-0992 | 展示 | `x-text` | 5666 | 1 | `plan-3a-story-state` | `<div class="font-medium" style="color: var(--text-primary);" x-text="entity.name"></div>` |
| BI-0993 | 展示 | `x-text` | 5667 | 1 | `plan-3a-story-state` | `<div class="text-xs" style="color: var(--text-tertiary);" x-text="storyKindLabel(entity.kind) + ' · ' + storyStatusLabel(entity.status)"></div>` |
| BI-0994 | 展示 | `x-text` | 5670 | 1 | `plan-3a-story-state` | `<div class="text-xs text-right max-w-[16rem]" style="color: var(--text-secondary);" x-text="entity.summary"></div>` |
| BI-0995 | 展示 | `x-text` | 5671 | 1 | `plan-3a-story-state` | `…"storyLabel('insert_story_link_for', { name: entity.name })" x-text="t('story.insert_story_link')"></button>` |
| BI-0996 | 展示 | `x-text` | 5672 | 1 | `plan-3a-story-state` | `…abel="storyLabel('open_setting_for', { name: entity.name })" x-text="t('story.open')"></button>` |
| BI-0997 | 展示 | `x-text` | 5673 | 1 | `plan-3a-story-state` | `…el="storyLabel('delete_setting_for', { name: entity.name })" x-text="storyDeleteBusyId === entity.id ? t('common.loading') : t(…` |
| BI-0998 | 展示 | `x-text` | 5681 | 1 | `plan-3a-story-state` | `<div class="px-4 py-3 font-semibold" style="color: var(--text-primary); border-bottom: 1px solid var(--border-primary);" x-text="t('story.relationships')"></div` |
| BI-0999 | 展示 | `x-text` | 5685 | 1 | `plan-3a-story-state` | `<p x-text="t('story.relationships_hint')"></p>` |
| BI-1000 | 展示 | `x-text` | 5686 | 1 | `plan-3a-story-state` | `<p class="mt-2" x-text="t('story.relationships_empty_cta')"></p>` |
| BI-1001 | 展示 | `x-text` | 5693 | 1 | `plan-3a-story-state` | `x-text="storyLabel('create_relationship')"` |
| BI-1002 | 展示 | `x-text` | 5699 | 1 | `plan-3a-story-state` | `<div class="font-medium text-sm" style="color: var(--text-primary);" x-text="storyRelationshipLabel(relationship)"></div>` |
| BI-1003 | 展示 | `x-text` | 5700 | 1 | `plan-3a-story-state` | `<div class="text-xs mt-1" style="color: var(--text-tertiary);" x-text="storyRelationshipMeta(relationship)"></div>` |
| BI-1004 | 展示 | `x-text` | 5701 | 1 | `plan-3a-story-state` | `<div class="text-xs mt-1" style="color: var(--text-secondary);" x-text="relationship.evidence?.length ? relationship.evidence.map(item => storyEvidenceLabel(ite` |
| BI-1005 | 展示 | `x-text` | 5702 | 1 | `plan-3a-story-state` | `…ationship.id" @click="deleteStoryRelationship(relationship)" x-text="storyDeleteBusyId === relationship.id ? t('common.loading'…` |
| BI-1006 | 展示 | `x-text` | 5711 | 1 | `plan-3a-story-state` | `<div class="font-semibold" style="color: var(--text-primary);" x-text="t('story.canon_changes')"></div>` |
| BI-1007 | 展示 | `x-text` | 5712 | 1 | `plan-3a-story-state` | `<span class="text-xs" style="color: var(--text-tertiary);" x-text="t('story.canon_change_count', { count: storyProposals.length })"></span>` |
| BI-1008 | 展示 | `x-text` | 5715 | 1 | `plan-3a-story-state` | `<p class="max-w-2xl text-sm leading-6" style="color: var(--text-secondary);" x-text="t('story.author_control_desc')"></p>` |
| BI-1009 | 展示 | `x-text` | 5717 | 1 | `plan-3a-story-state` | `… 1px solid var(--border-primary);" @click="openAgentPanel()" x-text="t('story.open_agent')"></button>` |
| BI-1010 | 展示 | `x-text` | 5718 | 1 | `plan-3a-story-state` | `…yOpen = true; scrollStoryWorkspaceTo('story-story-control')" x-text="t('story.view_story_history')"></button>` |
| BI-1011 | 展示 | `x-text` | 5725 | 1 | `plan-3a-story-state` | `<div class="font-semibold" style="color: var(--text-primary);" x-text="t('story.deterministic_checks')"></div>` |
| BI-1012 | 展示 | `x-text` | 5726 | 1 | `plan-3a-story-state` | `…: var(--accent-primary);" @click="refreshStoryDiagnostics()" x-text="t('story.run_checks')"></button>` |
| BI-1013 | 展示 | `x-text` | 5730 | 1 | `plan-3a-story-state` | `<p class="story-empty-state" role="status" x-text="t('story.no_findings')"></p>` |
| BI-1014 | 展示 | `x-text` | 5734 | 1 | `plan-3a-story-state` | `<span style="color: var(--text-primary);" x-text="storyDiagnosticLabel(diagnostic.code)"></span>` |
| BI-1015 | 展示 | `x-text` | 5735 | 1 | `plan-3a-story-state` | `<span class="text-xs" style="color: var(--text-tertiary);" x-text="storyDiagnosticSeverityLabel(diagnostic.severity)"></span>` |
| BI-1016 | 展示 | `x-text` | 5744 | 1 | `plan-3a-story-state` | `<div class="font-semibold" style="color: var(--text-primary);" x-text="t('story.story_control')"></div>` |
| BI-1017 | 展示 | `x-text` | 5745 | 1 | `plan-3a-story-state` | `<div class="text-xs mt-1" style="color: var(--text-tertiary);" x-text="t('story.checkpoint_desc')"></div>` |
| BI-1018 | 展示 | `x-text` | 5747 | 1 | `plan-3a-story-state` | `<span class="text-xs" style="color: var(--text-tertiary);" x-text="t('story.checkpoint_count', { count: storyCommits.length })"></span>` |
| BI-1019 | 展示 | `x-text` | 5751 | 1 | `plan-3a-story-state` | `<button type="submit" class="rounded px-3 py-2 text-sm" style="background: var(--accent-primary); color: white;" x-text="t('story.create_checkpoint')"></button>` |
| BI-1020 | 展示 | `x-text` | 5755 | 1 | `plan-3a-story-state` | `<span x-text="t('story.view_story_history')"></span>` |
| BI-1021 | 展示 | `x-text` | 5756 | 1 | `plan-3a-story-state` | `<span class="text-xs font-normal" style="color: var(--text-tertiary);" x-text="t('story.checkpoint_count', { count: storyCommits.length })"></span>` |
| BI-1022 | 展示 | `x-text` | 5760 | 1 | `plan-3a-story-state` | `<p class="story-empty-state" role="status" x-text="t('story.no_checkpoints')"></p>` |
| BI-1023 | 展示 | `x-text` | 5765 | 1 | `plan-3a-story-state` | `<div class="text-sm font-medium truncate" style="color: var(--text-primary);" x-text="commit.message"></div>` |
| BI-1024 | 展示 | `x-text` | 5766 | 1 | `plan-3a-story-state` | `<div class="text-xs mt-1" style="color: var(--text-tertiary);" x-text="[commit.author, commit.created_at].filter(Boolean).join(' · ')"></div>` |
| BI-1025 | 展示 | `x-text` | 5769 | 1 | `plan-3a-story-state` | `…yCommit(commit)" :aria-label="t('story.compare_checkpoint')" x-text="t('story.compare_checkpoint')"></button>` |
| BI-1026 | 展示 | `x-text` | 5770 | 1 | `plan-3a-story-state` | `…yCommit(commit)" :aria-label="t('story.restore_checkpoint')" x-text="t('story.restore_checkpoint')"></button>` |
| BI-1027 | 展示 | `x-text` | 5773 | 1 | `plan-3a-story-state` | `<div x-show="storyCommitDiff && storyCommitDiff.base_commit_id === commit.id" x-cloak class="pb-2 text-xs" style="color: var(--text-secondary);" x-text="storyCo` |
| BI-1028 | 展示 | `x-text` | 5784 | 1 | `plan-3a-story-state` | `<div class="text-xs font-semibold uppercase tracking-wide" style="color: var(--text-tertiary);" x-text="t('story.delivery')"></div>` |
| BI-1029 | 展示 | `x-text` | 5785 | 1 | `plan-3a-story-state` | `<h2 class="mt-1 text-lg font-semibold" style="color: var(--text-primary);" x-text="t('story.delivery_description')"></h2>` |
| BI-1030 | 展示 | `x-text` | 5786 | 1 | `plan-3a-story-state` | `<p class="mt-2 text-sm" style="color: var(--text-secondary);" x-text="t('story.delivery_boundary')"></p>` |
| BI-1031 | 展示 | `x-text` | 5788 | 1 | `plan-3a-story-state` | `…--border-primary);" @click="storyWorkspaceView = 'overview'" x-text="t('story.back_to_story')"></button>` |
| BI-1032 | 展示 | `x-text` | 5791 | 1 | `plan-3a-story-state` | `…error, #b91c1c); color: var(--error, #b91c1c);" role="alert" x-text="storyWorkflow.error"></div>` |
| BI-1033 | 展示 | `x-text` | 5795 | 1 | `plan-3a-story-state` | `<label class="block text-sm font-medium mb-1" style="color: var(--text-primary);" for="story-delivery-format" x-text="t('story.delivery_format')"></label>` |
| BI-1034 | 展示 | `x-text` | 5802 | 1 | `plan-3a-story-state` | `<label class="block text-sm font-medium mb-1" style="color: var(--text-primary);" for="story-delivery-title" x-text="t('story.delivery_title')"></label>` |
| BI-1035 | 展示 | `x-text` | 5805 | 1 | `plan-3a-story-state` | `…olid var(--accent-primary);" @click="previewStoryDelivery()" x-text="t('story.delivery_refresh')"></button>` |
| BI-1036 | 展示 | `x-text` | 5806 | 1 | `plan-3a-story-state` | `…w.busy \|\| storyWorkflow.deliveryPreview?.status !== 'ready'" x-text="storyWorkflow.busy ? t('common.loading') : t('story.create…` |
| BI-1037 | 展示 | `x-text` | 5809 | 1 | `plan-3a-story-state` | `<span style="color: var(--text-primary);" x-text="t('story.delivery_status')"></span>` |
| BI-1038 | 展示 | `x-text` | 5810 | 1 | `plan-3a-story-state` | `…kground: var(--bg-tertiary); color: var(--error, #b91c1c);'" x-text="storyWorkflow.deliveryPreview?.status \|\| t('common.loading…` |
| BI-1039 | 展示 | `x-text` | 5811 | 1 | `plan-3a-story-state` | `<span class="text-xs" style="color: var(--text-tertiary);" x-text="storyWorkflow.deliveryPreview ? t('story.delivery_chapter_count', { count: storyWorkflow.deli` |
| BI-1040 | 展示 | `x-text` | 5815 | 1 | `plan-3a-story-state` | `<div class="rounded border px-3 py-2 text-sm" style="border-color: var(--error, #b91c1c); color: var(--error, #b91c1c);" x-text="issue.code + (issue.note_path ?` |
| BI-1041 | 展示 | `x-text` | 5820 | 1 | `plan-3a-story-state` | `<h3 class="font-semibold" style="color: var(--text-primary);" x-text="t('story.delivery_order')"></h3>` |
| BI-1042 | 展示 | `x-text` | 5824 | 1 | `plan-3a-story-state` | `<span class="min-w-0 truncate text-sm" style="color: var(--text-primary);" x-text="chapter.title"></span>` |
| BI-1043 | 展示 | `x-text` | 5825 | 1 | `plan-3a-story-state` | `<span class="shrink-0 text-xs" style="color: var(--text-tertiary);" x-text="chapter.note_path"></span>` |
| BI-1044 | 展示 | `x-text` | 5831 | 1 | `plan-3a-story-state` | `<h3 class="font-semibold" style="color: var(--text-primary);" x-text="t('story.delivery_history')"></h3>` |
| BI-1045 | 展示 | `x-text` | 5833 | 1 | `plan-3a-story-state` | `<p class="mt-3 text-sm" style="color: var(--text-tertiary);" x-text="t('story.delivery_empty')"></p>` |
| BI-1046 | 展示 | `x-text` | 5837 | 1 | `plan-3a-story-state` | `…URIComponent(storyProjectId)" target="_blank" rel="noopener" x-text="artifact.manifest?.title + ' · ' + artifact.format"></a>` |
| BI-1047 | 展示 | `x-text` | 5850 | 1 | `plan-4-settings` | `<div class="text-xs font-semibold uppercase tracking-wide" style="color: var(--text-tertiary);" x-text="t('story.tools')"></div>` |
| BI-1048 | 展示 | `x-text` | 5851 | 1 | `plan-4-settings` | `<h2 class="mt-1 text-lg font-semibold" style="color: var(--text-primary);" x-text="t('story.tools_description')"></h2>` |
| BI-1049 | 展示 | `x-text` | 5854 | 1 | `plan-4-settings` | `…ar(--border-primary);" @click="openSidebarPanel('settings')" x-text="t('story.open_global_settings')"></button>` |
| BI-1050 | 展示 | `x-text` | 5855 | 1 | `plan-4-settings` | `…--border-primary);" @click="storyWorkspaceView = 'overview'" x-text="t('story.back_to_story')"></button>` |
| BI-1051 | 展示 | `x-text` | 5859 | 1 | `plan-4-settings` | `…g'" @click="storyToolView = 'rag'; loadStoryToolView('rag')" x-text="t('story.tool_rag')"></button>` |
| BI-1052 | 展示 | `x-text` | 5860 | 1 | `plan-4-settings` | `…" @click="storyToolView = 'jobs'; loadStoryToolView('jobs')" x-text="t('story.tool_jobs')"></button>` |
| BI-1053 | 展示 | `x-text` | 5861 | 1 | `plan-4-settings` | `…lick="storyToolView = 'backup'; loadStoryToolView('backup')" x-text="t('story.tool_backup')"></button>` |
| BI-1054 | 展示 | `x-text` | 5862 | 1 | `plan-4-settings` | `…" @click="storyToolView = 'data'; loadStoryToolView('data')" x-text="t('story.tool_data')"></button>` |
| BI-1055 | 展示 | `x-text` | 5866 | 1 | `plan-4-settings` | `…c1c); border: 1px solid var(--error, #b91c1c);" role="alert" x-text="storyError"></div>` |
| BI-1056 | 展示 | `x-text` | 5870 | 1 | `plan-4-settings` | `<h3 class="font-semibold" style="color: var(--text-primary);" x-text="t('story.rag_title')"></h3>` |
| BI-1057 | 展示 | `x-text` | 5871 | 1 | `plan-4-settings` | `<p class="mt-1 text-xs" style="color: var(--text-tertiary);" x-text="t('story.rag_description')"></p>` |
| BI-1058 | 展示 | `x-text` | 5872 | 1 | `plan-4-settings` | `<p class="mt-2 text-[11px]" style="color: var(--text-secondary);" x-text="t('settings.global_config_scope')"></p>` |
| BI-1059 | 展示 | `x-text` | 5876 | 1 | `plan-4-settings` | `<button type="submit" class="rounded px-3 py-2 text-sm font-medium text-white" style="background: var(--accent-primary);" :disabled="storyRagBusy" x-text="story` |
| BI-1060 | 展示 | `x-text` | 5879 | 1 | `plan-4-settings` | `<span x-show="storyRagStatus" x-text="t('story.rag_provider_status') + ': ' + storyRagStatusLabel(storyRagStatus)"></span>` |
| BI-1061 | 展示 | `x-text` | 5880 | 1 | `plan-4-settings` | `<span x-show="storyRagResults.length" x-text="t('story.rag_result_count', { count: storyRagResults.length })"></span>` |
| BI-1062 | 展示 | `x-text` | 5884 | 1 | `plan-4-settings` | `<p class="text-sm" style="color: var(--text-tertiary);" x-text="t('story.rag_no_results')"></p>` |
| BI-1063 | 展示 | `x-text` | 5888 | 2 | `plan-4-settings` | `<div class="flex items-center justify-between gap-3 text-xs" style="color: var(--text-tertiary);"><span x-text="result.path \|\| result.source \|\| t('story.rag_sou` |
| BI-1064 | 展示 | `x-text` | 5889 | 1 | `plan-4-settings` | `<p class="mt-2 text-sm whitespace-pre-wrap" style="color: var(--text-secondary);" x-text="result.snippet \|\| result.excerpt \|\| result.text \|\| result.content \|\| '` |
| BI-1065 | 展示 | `x-text` | 5891 | 1 | `plan-4-settings` | `…result.path \|\| (result.id && result.id.startsWith('note:'))" x-text="t('graph.open_source')"></button>` |
| BI-1066 | 展示 | `x-text` | 5892 | 1 | `plan-4-settings` | `…" @click="graphQuery = storyRagQuery; openStoryGraph('rag')" x-text="t('graph.view_in_graph')"></button>` |
| BI-1067 | 展示 | `x-text` | 5899 | 1 | `plan-4-settings` | `<h3 class="font-semibold text-sm" style="color: var(--text-primary);" x-text="t('story.context_builder_title')"></h3>` |
| BI-1068 | 展示 | `x-text` | 5900 | 1 | `plan-4-settings` | `<p class="mt-1 text-xs leading-5" style="color: var(--text-tertiary);" x-text="t('story.context_builder_description')"></p>` |
| BI-1069 | 展示 | `x-text` | 5905 | 1 | `plan-4-settings` | `<option value="chapter_generation" x-text="t('story.scene_chapter_generation')"></option>` |
| BI-1070 | 展示 | `x-text` | 5906 | 1 | `plan-4-settings` | `<option value="relationship_analysis" x-text="t('story.scene_relationship_analysis')"></option>` |
| BI-1071 | 展示 | `x-text` | 5907 | 1 | `plan-4-settings` | `<option value="continuity_review" x-text="t('story.scene_continuity_review')"></option>` |
| BI-1072 | 展示 | `x-text` | 5908 | 1 | `plan-4-settings` | `<option value="outline_direction" x-text="t('story.scene_outline_direction')"></option>` |
| BI-1073 | 展示 | `x-text` | 5911 | 1 | `plan-4-settings` | `<option value="" x-text="t('story.context_any_chapter')"></option>` |
| BI-1074 | 展示 | `x-text` | 5912 | 1 | `plan-4-settings` | `<template x-for="chapter in storyChapters" :key="'context-' + chapter.id"><option :value="chapter.id" x-text="chapter.title"></option></template>` |
| BI-1075 | 展示 | `x-text` | 5921 | 1 | `plan-4-settings` | `<label class="flex-1 text-xs" style="color: var(--text-secondary);"><span class="sr-only" x-text="t('story.context_budget')"></span><input type="number" min="12` |
| BI-1076 | 展示 | `x-text` | 5922 | 1 | `plan-4-settings` | `<button type="submit" class="rounded px-3 py-1.5 text-xs font-medium text-white" style="background: var(--accent-primary);" :disabled="storyContextBusy" x-text=` |
| BI-1077 | 展示 | `x-text` | 5927 | 1 | `plan-4-settings` | `<span x-text="t('story.context_ready', { count: (storyContextBundle?.visible_sources \|\| []).length })"></span>` |
| BI-1078 | 展示 | `x-text` | 5928 | 1 | `plan-4-settings` | `<span class="ml-2" x-text="t('story.context_fingerprint') + ': ' + (storyContextBundle?.fingerprint \|\| '').slice(0, 12)"></span>` |
| BI-1079 | 展示 | `x-text` | 5932 | 1 | `plan-4-settings` | `…_id.startsWith('note:') ? source.source_id.slice(5) : '' })" x-text="source.title \|\| source.source_id"></button>` |
| BI-1080 | 展示 | `x-text` | 5942 | 2 | `plan-4-settings` | `<div class="px-4 py-3" style="border-bottom: 1px solid var(--border-primary);"><h3 class="font-semibold" style="color: var(--text-primary);" x-text="t('story.jo` |
| BI-1081 | 展示 | `x-text` | 5945 | 5 | `plan-4-settings` | `<div><label class="block text-sm font-medium mb-1" for="story-job-task" x-text="t('story.job_task')"></label><select id="story-job-task" x-model="storyJobDraft.` |
| BI-1082 | 展示 | `x-text` | 5946 | 3 | `plan-4-settings` | `<div><label class="block text-sm font-medium mb-1" for="story-job-output-mode" x-text="t('story.job_output_mode')"></label><select id="story-job-output-mode" x-` |
| BI-1083 | 展示 | `x-text` | 5950 | 1 | `plan-4-settings` | `…var(--accent-primary);" :disabled="storyJobBusyId === 'new'" x-text="storyJobBusyId === 'new' ? t('common.loading') : t('story.…` |
| BI-1084 | 展示 | `x-text` | 5954 | 2 | `plan-4-settings` | `…h3 class="font-semibold" style="color: var(--text-primary);" x-text="t('story.jobs_title')"></h3><button type="button" class="r…` |
| BI-1085 | 展示 | `x-text` | 5956 | 1 | `plan-4-settings` | `<template x-if="storyJobs.length === 0"><p class="text-sm" style="color: var(--text-tertiary);" x-text="t('story.job_queue_empty')"></p></template>` |
| BI-1086 | 展示 | `x-text` | 5959 | 2 | `plan-4-settings` | `<div class="flex items-center justify-between gap-3"><span class="text-sm font-medium truncate" style="color: var(--text-primary);" x-text="job.task"></span><sp` |
| BI-1087 | 展示 | `x-text` | 5960 | 1 | `plan-4-settings` | `<div class="mt-1 text-xs truncate" style="color: var(--text-secondary);" x-text="job.id"></div>` |
| BI-1088 | 展示 | `x-text` | 5962 | 1 | `plan-4-settings` | `…" x-show="job.status === 'queued'" @click="runStoryJob(job)" x-text="t('story.job_run')"></button>` |
| BI-1089 | 展示 | `x-text` | 5963 | 1 | `plan-4-settings` | `…d' \|\| job.status === 'running'" @click="cancelStoryJob(job)" x-text="t('story.job_cancel')"></button>` |
| BI-1090 | 展示 | `x-text` | 5964 | 1 | `plan-4-settings` | `…eled' \|\| job.status === 'stale'" @click="retryStoryJob(job)" x-text="t('story.job_retry')"></button>` |
| BI-1091 | 展示 | `x-text` | 5972 | 1 | `plan-4-settings` | `<div class="px-4 py-3" style="border-bottom: 1px solid var(--border-primary);"><h3 class="font-semibold" style="color: var(--text-primary);" x-text="t('story.jo` |
| BI-1092 | 展示 | `x-text` | 5974 | 2 | `plan-4-settings` | `<div><div class="text-xs mb-2" style="color: var(--text-tertiary);" x-text="storySelectedJob?.id"></div><pre class="rounded p-3 text-xs whitespace-pre-wrap over` |
| BI-1093 | 展示 | `x-text` | 5975 | 3 | `plan-4-settings` | `…ify-between gap-2"><span style="color: var(--text-primary);" x-text="event.event_type"></span><span style="color: var(--text-te…` |
| BI-1094 | 展示 | `x-text` | 5981 | 5 | `plan-4-settings` | `…h3 class="font-semibold" style="color: var(--text-primary);" x-text="t('story.backup_title')"></h3><p class="mt-1 text-xs" styl…` |
| BI-1095 | 展示 | `x-text` | 5982 | 4 | `plan-4-settings` | `…h3 class="font-semibold" style="color: var(--text-primary);" x-text="t('story.restore_title')"></h3><p class="mt-1 text-xs" sty…` |
| BI-1096 | 展示 | `x-text` | 5986 | 5 | `plan-4-settings` | `…h3 class="font-semibold" style="color: var(--text-primary);" x-text="t('story.data_title')"></h3><p class="mt-1 text-xs" style=…` |
| BI-1097 | 展示 | `x-text` | 5988 | 7 | `plan-4-settings` | `…h3 class="font-semibold" style="color: var(--text-primary);" x-text="t('story.facts')"></h3></div><form class="p-4 space-y-2" @…` |
| BI-1098 | 展示 | `x-text` | 5989 | 6 | `plan-4-settings` | `…h3 class="font-semibold" style="color: var(--text-primary);" x-text="t('story.threads')"></h3></div><form class="p-4 space-y-2"…` |
| BI-1099 | 展示 | `x-text` | 5994 | 1 | `plan-4-settings` | `<h3 class="font-semibold" style="color: var(--text-primary);" x-text="t('story.unified_graph')"></h3>` |
| BI-1100 | 展示 | `x-text` | 5995 | 1 | `plan-4-settings` | `<p class="mt-1 text-xs" style="color: var(--text-tertiary);" x-text="t('story.unified_graph_description')"></p>` |
| BI-1101 | 展示 | `x-text` | 5997 | 1 | `plan-4-settings` | `…: var(--accent-primary);" @click="openStoryGraph('unified')" x-text="t('story.open_unified_graph')"></button>` |
| BI-1102 | 展示 | `x-text` | 6001 | 1 | `plan-4-settings` | `<span x-text="t('graph.nodes_count', { count: (storyUnifiedGraph.nodes \|\| []).length })"></span>` |
| BI-1103 | 展示 | `x-text` | 6003 | 1 | `plan-4-settings` | `<span x-text="t('graph.edges_count', { count: (storyUnifiedGraph.edges \|\| []).length })"></span>` |
| BI-1104 | 展示 | `x-text` | 6004 | 1 | `plan-4-settings` | `<span x-show="storyUnifiedGraphLoading" role="status" x-text="t('common.loading')"></span>` |
| BI-1105 | 展示 | `x-text` | 6006 | 1 | `plan-4-settings` | `<p x-show="storyUnifiedGraphError" x-cloak class="mt-2 text-xs" style="color: var(--error);" role="alert" x-text="storyUnifiedGraphError"></p>` |
| BI-1106 | 展示 | `x-text` | 6007 | 1 | `plan-4-settings` | `…background: var(--bg-primary); color: var(--text-tertiary);" x-text="t('graph.no_nodes')"></div>` |
| BI-1107 | 展示 | `x-text` | 6011 | 1 | `plan-4-settings` | `<span class="block text-[11px] uppercase tracking-wide" style="color: var(--text-tertiary);" x-text="graphNodeTypeLabel(node.type)"></span>` |
| BI-1108 | 展示 | `x-text` | 6012 | 1 | `plan-4-settings` | `<span class="mt-1 block truncate text-sm" style="color: var(--text-primary);" x-text="node.label \|\| node.id"></span>` |
| BI-1109 | 展示 | `x-text` | 6063 | 1 | `plan-5-agent` | `<div class="agent-panel-title" x-text="t('story.agent')"></div>` |
| BI-1110 | 展示 | `x-text` | 6064 | 1 | `plan-5-agent` | `<div class="agent-panel-subtitle" x-text="storyCurrentChapter()?.title \|\| currentNoteName \|\| t('story.agent_no_chapter')"></div>` |
| BI-1111 | 展示 | `x-text` | 6096 | 1 | `plan-5-agent` | `<span x-text="agentPanelStatusLabel()"></span>` |
| BI-1112 | 展示 | `x-text` | 6097 | 1 | `plan-5-agent` | `<span class="agent-panel-status-detail" x-show="agentHasActiveTurn()" x-text="agentTurnStatusLabel(agentActiveTurn())"></span>` |
| BI-1113 | 展示 | `x-text` | 6112 | 1 | `plan-5-agent` | `<span class="agent-panel-context-label" x-text="currentNoteName \|\| storyLabel('agent_no_chapter')"></span>` |
| BI-1114 | 展示 | `x-text` | 6116 | 1 | `plan-5-agent` | `<span class="agent-model-chip ml-auto shrink-0" data-agent-legacy-model :title="agentModelLabel()" x-text="agentModelLabel()"></span>` |
| BI-1115 | 展示 | `x-text` | 6118 | 1 | `plan-5-agent` | `<div class="agent-memory-status" data-agent-memory aria-live="polite" x-text="agentMemoryStatusLabel()"></div>` |
| BI-1116 | 展示 | `x-text` | 6127 | 1 | `plan-5-agent` | `<span x-text="agentStreamStatusLabel()"></span>` |
| BI-1117 | 展示 | `x-text` | 6128 | 1 | `plan-5-agent` | `<span x-show="agentStreamStatus === 'reconnecting' && agentStreamRetryCount" class="ml-auto" x-text="'· ' + agentStreamRetryCount"></span>` |
| BI-1118 | 展示 | `x-text` | 6138 | 1 | `plan-5-agent` | `<span x-text="storyLabel('agent_history_count', { count: agentTurnsForRender().length })"></span>` |
| BI-1119 | 展示 | `x-text` | 6146 | 1 | `plan-5-agent` | `x-text="storyLabel('agent_jump_latest')"` |
| BI-1120 | 展示 | `x-text` | 6154 | 1 | `plan-5-agent` | `x-text="storyLabel('agent_collapse_completed')"` |
| BI-1121 | 展示 | `x-text` | 6159 | 1 | `plan-5-agent` | `<div class="agent-empty-state-title" x-text="storyLabel('agent_empty')"></div>` |
| BI-1122 | 展示 | `x-text` | 6160 | 1 | `plan-5-agent` | `<div class="agent-empty-state-hint" x-text="storyLabel('agent_empty_hint')"></div>` |
| BI-1123 | 展示 | `x-text` | 6166 | 1 | `plan-5-agent` | `<div class="agent-user-bubble" x-text="turn.prompt"></div>` |
| BI-1124 | 展示 | `x-text` | 6168 | 1 | `plan-5-agent` | `<div class="agent-turn-status" x-text="agentTurnStatusLabel(turn)"></div>` |
| BI-1125 | 展示 | `x-text` | 6178 | 1 | `plan-5-agent` | `x-text="agentTurnIsCollapsed(turn) ? storyLabel('agent_expand_turn') : storyLabel('agent_collapse_turn')"` |
| BI-1126 | 展示 | `x-text` | 6201 | 1 | `plan-5-agent` | `<span class="agent-assistant-eyebrow" data-agent-assistant-eyebrow x-text="t('story.agent')"></span>` |
| BI-1127 | 展示 | `x-text` | 6217 | 1 | `plan-5-agent` | `<span class="agent-turn-no-answer-copy" x-text="storyLabel('agent_no_answer')"></span>` |
| BI-1128 | 展示 | `x-text` | 6223 | 1 | `plan-5-agent` | `x-text="storyLabel('agent_restore_input')"` |
| BI-1129 | 展示 | `x-text` | 6236 | 1 | `plan-5-agent` | `<span x-text="storyLabel('agent_work')"></span>` |
| BI-1130 | 展示 | `x-text` | 6237 | 1 | `plan-5-agent` | `<span class="ml-1" x-text="'· ' + agentTurnActivities(turn).length"></span>` |
| BI-1131 | 展示 | `x-text` | 6246 | 1 | `plan-5-agent` | `<strong x-text="agentEventLabel(event)"></strong>` |
| BI-1132 | 展示 | `x-text` | 6247 | 1 | `plan-5-agent` | `<span x-show="agentEventDetail(event)" class="agent-activity-summary" x-text="agentEventDetail(event)"></span>` |
| BI-1133 | 展示 | `x-text` | 6264 | 1 | `plan-5-agent` | `<div class="agent-interaction-title" x-text="agentInteractionLabel(turn)"></div>` |
| BI-1134 | 展示 | `x-text` | 6265 | 1 | `plan-5-agent` | `<div class="agent-interaction-copy" x-text="agentInteractionCopy(turn)"></div>` |
| BI-1135 | 展示 | `x-text` | 6273 | 1 | `plan-5-agent` | `<div class="agent-tool-chip" x-text="item.tool_name"></div>` |
| BI-1136 | 展示 | `x-text` | 6275 | 1 | `plan-5-agent` | `<span x-show="agentInteractionKind(turn, item) === 'approval'" class="agent-risk-badge" :data-risk="agentApprovalPreview(item).risk" x-text="agentRiskLabel(agen` |
| BI-1137 | 展示 | `x-text` | 6279 | 1 | `plan-5-agent` | `<div class="agent-question-label" x-text="storyLabel('agent_question_prompt')"></div>` |
| BI-1138 | 展示 | `x-text` | 6280 | 1 | `plan-5-agent` | `<div class="agent-question-prompt" data-agent-question :id="'agent-question-' + agentInteractionKey(item)" x-text="agentQuestionFor(item)"></div>` |
| BI-1139 | 展示 | `x-text` | 6282 | 1 | `plan-5-agent` | `<div class="agent-question-options-label" x-text="storyLabel('agent_question_options')"></div>` |
| BI-1140 | 展示 | `x-text` | 6284 | 1 | `plan-5-agent` | `…em))" @click="submitAgentQuestionOption(turn, item, option)" x-text="option.label"></button>` |
| BI-1141 | 展示 | `x-text` | 6295 | 1 | `plan-5-agent` | `<strong x-text="storyLabel('agent_canon_write_title')"></strong>` |
| BI-1142 | 展示 | `x-text` | 6296 | 1 | `plan-5-agent` | `<span x-text="storyLabel('agent_canon_write_prompt')"></span>` |
| BI-1143 | 展示 | `x-text` | 6298 | 1 | `plan-5-agent` | `<div class="agent-interaction-preview" x-show="agentApprovalPreview(item).summary" x-text="agentApprovalPreview(item).summary"></div>` |
| BI-1144 | 展示 | `x-text` | 6300 | 1 | `plan-5-agent` | `<span x-text="storyLabel('agent_approval_target')"></span>` |
| BI-1145 | 展示 | `x-text` | 6301 | 1 | `plan-5-agent` | `<code x-text="agentApprovalPreview(item).target"></code>` |
| BI-1146 | 展示 | `x-text` | 6304 | 1 | `plan-5-agent` | `<span x-text="storyLabel('agent_approval_cwd')"></span>` |
| BI-1147 | 展示 | `x-text` | 6305 | 1 | `plan-5-agent` | `<code x-text="agentApprovalPreview(item).cwd"></code>` |
| BI-1148 | 展示 | `x-text` | 6314 | 1 | `plan-5-agent` | `<span x-text="storyLabel('agent_approval_changes')"></span>` |
| BI-1149 | 展示 | `x-text` | 6315 | 1 | `plan-5-agent` | `<code data-agent-approval-fields x-show="agentApprovalChangedFields(item)" x-text="agentApprovalChangedFields(item)"></code>` |
| BI-1150 | 展示 | `x-text` | 6319 | 1 | `plan-5-agent` | `<span class="agent-interaction-change-label" x-text="storyLabel('agent_approval_before')"></span>` |
| BI-1151 | 展示 | `x-text` | 6320 | 1 | `plan-5-agent` | `<pre class="agent-interaction-detail" x-text="agentFormatValue(agentApprovalPreview(item).before)"></pre>` |
| BI-1152 | 展示 | `x-text` | 6323 | 1 | `plan-5-agent` | `<span class="agent-interaction-change-label" x-text="storyLabel('agent_approval_after')"></span>` |
| BI-1153 | 展示 | `x-text` | 6324 | 1 | `plan-5-agent` | `<pre class="agent-interaction-detail" x-text="agentFormatValue(agentApprovalPreview(item).after)"></pre>` |
| BI-1154 | 展示 | `x-text` | 6328 | 1 | `plan-5-agent` | `<pre class="agent-interaction-detail" x-show="agentApprovalPreview(item).diff" x-text="agentApprovalPreview(item).diff"></pre>` |
| BI-1155 | 展示 | `x-text` | 6330 | 1 | `plan-5-agent` | `<summary x-text="agentInteractionKind(turn, item) === 'question' ? storyLabel('agent_question_args') : storyLabel('agent_approval_args')"></summary>` |
| BI-1156 | 展示 | `x-text` | 6331 | 1 | `plan-5-agent` | `<pre class="agent-interaction-detail" x-text="agentFormatValue(item.args)"></pre>` |
| BI-1157 | 展示 | `x-text` | 6333 | 1 | `plan-5-agent` | `<div class="agent-interaction-preview agent-interaction-preview-error" x-show="agentApprovalPreview(item).error" x-text="agentApprovalPreview(item).error"></div` |
| BI-1158 | 展示 | `x-text` | 6334 | 1 | `plan-5-agent` | `<div class="agent-interaction-meta" x-show="agentInteractionStatus(item)" x-text="agentInteractionStatus(item)"></div>` |
| BI-1159 | 展示 | `x-text` | 6336 | 1 | `plan-5-agent` | `…s(item))" @click="resolveAgentInteraction(turn, true, item)" x-text="storyLabel('agent_approval_approve')"></button>` |
| BI-1160 | 展示 | `x-text` | 6337 | 1 | `plan-5-agent` | `…(item))" @click="resolveAgentInteraction(turn, false, item)" x-text="storyLabel('agent_approval_reject')"></button>` |
| BI-1161 | 展示 | `x-text` | 6341 | 1 | `plan-5-agent` | `…).trim()" @click="resolveAgentInteraction(turn, null, item)" x-text="storyLabel('agent_question_submit')"></button>` |
| BI-1162 | 展示 | `x-text` | 6351 | 1 | `plan-5-agent` | `<div x-text="turn.error_message"></div>` |
| BI-1163 | 展示 | `x-text` | 6352 | 1 | `plan-5-agent` | `<div x-show="turn.error_code" x-cloak data-agent-turn-error-code class="agent-turn-error-code" x-text="storyLabel('agent_error_code') + ': ' + turn.error_code">` |
| BI-1164 | 展示 | `x-text` | 6358 | 1 | `plan-5-agent` | `<span class="text-xs" x-text="operation.preview?.target \|\| operation.tool_name"></span>` |
| BI-1165 | 展示 | `x-text` | 6359 | 1 | `plan-5-agent` | `<button type="button" class="btn btn-sm btn-secondary" :disabled="agentBusy" @click="reconcileAgentOperation(turn, operation, 'applied')" x-text="storyLabel('ag` |
| BI-1166 | 展示 | `x-text` | 6360 | 1 | `plan-5-agent` | `<button type="button" class="btn btn-sm btn-secondary" :disabled="agentBusy" @click="reconcileAgentOperation(turn, operation, 'not_applied')" x-text="storyLabel` |
| BI-1167 | 展示 | `x-text` | 6366 | 1 | `plan-5-agent` | `<button type="button" class="btn btn-sm btn-secondary" :disabled="agentBusy" @click="retryAgentTurn(turn)" x-text="storyLabel('agent_retry')"></button>` |
| BI-1168 | 展示 | `x-text` | 6367 | 1 | `plan-5-agent` | `<button type="button" class="btn btn-sm btn-secondary" :disabled="agentBusy" @click="restoreAgentDraft(turn)" x-text="storyLabel('agent_restore_input')"></butto` |
| BI-1169 | 展示 | `x-text` | 6374 | 1 | `plan-5-agent` | `… solid var(--error, #b91c1c); color: var(--error, #b91c1c);" x-text="agentError"></div>` |
| BI-1170 | 展示 | `x-text` | 6391 | 1 | `plan-5-agent` | `<span class="sr-only" x-text="currentNoteName \|\| storyLabel('agent_no_chapter')"></span>` |
| BI-1171 | 展示 | `x-text` | 6395 | 1 | `plan-5-agent` | `<label for="agent-session-select" class="sr-only" x-text="storyLabel('agent_session_label')"></label>` |
| BI-1172 | 展示 | `x-text` | 6405 | 1 | `plan-5-agent` | `<option :value="item.id" x-text="agentSessionLabel(item)"></option>` |
| BI-1173 | 展示 | `x-text` | 6411 | 1 | `plan-5-agent` | `<label for="agent-authorization-mode" class="sr-only" x-text="storyLabel('agent_authorization_label')"></label>` |
| BI-1174 | 展示 | `x-text` | 6420 | 1 | `plan-5-agent` | `<option value="ask" x-text="storyLabel('agent_authorization_ask')"></option>` |
| BI-1175 | 展示 | `x-text` | 6421 | 1 | `plan-5-agent` | `<option value="auto" x-text="storyLabel('agent_authorization_auto')"></option>` |
| BI-1176 | 展示 | `x-text` | 6422 | 1 | `plan-5-agent` | `<option value="full" x-text="storyLabel('agent_authorization_full')"></option>` |
| BI-1177 | 展示 | `x-text` | 6426 | 1 | `plan-5-agent` | `<span class="agent-composer-hint" x-text="agentPendingTurn() ? storyLabel('agent_waiting_hint') : storyLabel('agent_composer_hint')"></span>` |
| BI-1178 | 展示 | `x-text` | 6430 | 1 | `plan-5-agent` | `<span x-text="storyLabel('agent_authorization_label')"></span>` |
| BI-1179 | 展示 | `x-text` | 6431 | 1 | `plan-5-agent` | `<span class="agent-authorization-scope" x-text="storyLabel('agent_authorization_scope')"></span>` |
| BI-1180 | 展示 | `x-text` | 6436 | 1 | `plan-5-agent` | `<div class="agent-authorization-hint" aria-live="polite" x-text="agentAuthorizationModeHint()"></div>` |
| BI-1181 | 展示 | `x-text` | 6439 | 1 | `plan-5-agent` | `<span x-text="storyLabel('agent_authorization_effective_hint')"></span>` |
| BI-1182 | 展示 | `x-text` | 6443 | 1 | `plan-5-agent` | `<span x-text="storyLabel('agent_authorization_boundary_hint')"></span>` |
| BI-1183 | 展示 | `x-text` | 6457 | 1 | `plan-5-agent` | `<span class="agent-composer-state" x-show="agentHasActiveTurn()" x-text="agentPanelStatusLabel()"></span>` |
| BI-1184 | 展示 | `x-text` | 6467 | 1 | `plan-5-agent` | `x-text="storyLabel('agent_stop')"` |
| BI-1185 | 展示 | `x-text` | 6508 | 1 | `plan-3b-story-panels` | `<div class="text-xs font-semibold uppercase tracking-wide" style="color: var(--text-tertiary);" x-text="t('story.context')"></div>` |
| BI-1186 | 展示 | `x-text` | 6509 | 1 | `plan-3b-story-panels` | `<div class="text-sm font-semibold truncate" style="color: var(--text-primary);" x-text="storyCurrentChapter()?.title \|\| (storyProjectReady() ? storyProject.name` |
| BI-1187 | 展示 | `x-text` | 6512 | 1 | `plan-3b-story-panels` | `…k x-show="storyProjectReady()" @click="openStoryWorkspace()" x-text="t('story.open_workspace')"></button>` |
| BI-1188 | 展示 | `x-text` | 6527 | 1 | `plan-3b-story-panels` | `<div x-show="storyLoading" class="px-3 py-3 text-sm" style="color: var(--text-secondary);" role="status" x-text="t('story.loading_context')"></div>` |
| BI-1189 | 展示 | `x-text` | 6528 | 1 | `plan-3b-story-panels` | `… var(--error); border: 1px solid var(--error);" role="alert" x-text="storyError"></div>` |
| BI-1190 | 展示 | `x-text` | 6532 | 1 | `plan-2-workspace` | `<div class="text-xs font-semibold uppercase tracking-wide" style="color: var(--text-tertiary);" x-text="t('story.new_project')"></div>` |
| BI-1191 | 展示 | `x-text` | 6533 | 1 | `plan-2-workspace` | `<h2 class="mt-2 text-base font-semibold" style="color: var(--text-primary);" x-text="t('story.project_entry_heading')"></h2>` |
| BI-1192 | 展示 | `x-text` | 6534 | 1 | `plan-2-workspace` | `<p class="mt-2 text-sm leading-6" style="color: var(--text-secondary);" x-text="t('story.project_entry_description')"></p>` |
| BI-1193 | 展示 | `x-text` | 6535 | 1 | `plan-2-workspace` | `…: var(--accent-primary);" @click="openStoryProjectCreator()" x-text="t('story.create_open_project')"></button>` |
| BI-1194 | 展示 | `x-text` | 6538 | 1 | `plan-2-workspace` | `<label class="block text-xs font-semibold mb-2" style="color: var(--text-tertiary);" for="story-project-gate-select" x-text="t('story.open_project')"></label>` |
| BI-1195 | 展示 | `x-text` | 6540 | 1 | `plan-2-workspace` | `<option value="" x-text="t('story.choose_project')"></option>` |
| BI-1196 | 展示 | `x-text` | 6541 | 1 | `plan-2-workspace` | `<template x-for="project in storyProjects" :key="'gate-' + project.id"><option :value="project.id" x-text="project.name + ' · ' + project.id"></option></templat` |
| BI-1197 | 展示 | `x-text` | 6547 | 1 | `plan-2-workspace` | `<div class="text-sm font-semibold" style="color: var(--text-primary);" x-text="t('story.unclaimed_project_title')"></div>` |
| BI-1198 | 展示 | `x-text` | 6548 | 1 | `plan-2-workspace` | `<p class="mt-1 text-xs leading-5" style="color: var(--text-tertiary);" x-text="t('story.unclaimed_project_desc')"></p>` |
| BI-1199 | 展示 | `x-text` | 6551 | 1 | `plan-2-workspace` | `<span x-text="project.id"></span>` |
| BI-1200 | 展示 | `x-text` | 6552 | 1 | `plan-2-workspace` | `<span class="block mt-1" style="color: var(--text-secondary);" x-text="t('story.unclaimed_project_action')"></span>` |
| BI-1201 | 展示 | `x-text` | 6564 | 1 | `plan-3b-story-panels` | `<div class="text-sm font-semibold" style="color: var(--text-primary);" x-text="t('story.chapter_context')"></div>` |
| BI-1202 | 展示 | `x-text` | 6565 | 1 | `plan-3b-story-panels` | `<div class="mt-1 text-xs" style="color: var(--text-secondary);" x-text="storyCurrentChapter()?.status ? t('story.chapter_status_' + storyCurrentChapter().status` |
| BI-1203 | 展示 | `x-text` | 6566 | 1 | `plan-3b-story-panels` | `<div class="mt-1 text-xs truncate" style="color: var(--text-tertiary);" x-text="storyCurrentChapter()?.current_revision_id ? t('story.chapter_revision', { revis` |
| BI-1204 | 展示 | `x-text` | 6571 | 1 | `plan-3b-story-panels` | `<span class="block" style="color: var(--text-tertiary);" x-text="t('story.story_direction')"></span>` |
| BI-1205 | 展示 | `x-text` | 6572 | 1 | `plan-3b-story-panels` | `<span class="block mt-1" style="color: var(--text-primary);" x-text="storyEditorWorkspaceHint()"></span>` |
| BI-1206 | 展示 | `x-text` | 6575 | 1 | `plan-3b-story-panels` | `<span class="block" style="color: var(--text-tertiary);" x-text="t('story.agent_write_boundary_title')"></span>` |
| BI-1207 | 展示 | `x-text` | 6576 | 1 | `plan-3b-story-panels` | `<span class="block mt-1" style="color: var(--text-primary);" x-text="t('story.agent_write_boundary')"></span>` |
| BI-1208 | 展示 | `x-text` | 6579 | 1 | `plan-3b-story-panels` | `<p class="mt-3 text-xs leading-5" style="color: var(--text-tertiary);" x-text="storyLabel('chapter_context_hint')"></p>` |
| BI-1209 | 展示 | `x-text` | 6583 | 1 | `plan-3b-story-panels` | `<span x-text="t('story.chapter_entities')"></span>` |
| BI-1210 | 展示 | `x-text` | 6584 | 1 | `plan-3b-story-panels` | `<span class="text-xs" style="color: var(--text-tertiary);" x-text="storyContextEntities().length"></span>` |
| BI-1211 | 展示 | `x-text` | 6588 | 1 | `plan-3b-story-panels` | `<p class="text-xs leading-5" style="color: var(--text-tertiary);" x-text="t('story.chapter_no_links')"></p>` |
| BI-1212 | 展示 | `x-text` | 6593 | 1 | `plan-3b-story-panels` | `<span class="block text-sm font-medium truncate" style="color: var(--text-primary);" x-text="entity.name"></span>` |
| BI-1213 | 展示 | `x-text` | 6594 | 1 | `plan-3b-story-panels` | `<span class="block mt-1 text-xs" style="color: var(--text-tertiary);" x-text="storyKindLabel(entity.kind)"></span>` |
| BI-1214 | 展示 | `x-text` | 6596 | 1 | `plan-3b-story-panels` | `…ntity_go_to_text')" @click="focusStoryEntityMention(entity)" x-text="t('story.entity_go_to_text')"></button>` |
| BI-1215 | 展示 | `x-text` | 6597 | 1 | `plan-3b-story-panels` | `…ity_focus_agent')" @click="focusStoryEntityForAgent(entity)" x-text="t('story.entity_focus_agent')"></button>` |
| BI-1216 | 展示 | `x-text` | 6604 | 1 | `plan-3b-story-panels` | `<span x-text="t('story.chapter_relationships')"></span>` |
| BI-1217 | 展示 | `x-text` | 6605 | 1 | `plan-3b-story-panels` | `<span class="text-xs" style="color: var(--text-tertiary);" x-text="storyContextRelationships().length"></span>` |
| BI-1218 | 展示 | `x-text` | 6609 | 1 | `plan-3b-story-panels` | `<p class="text-xs leading-5" style="color: var(--text-tertiary);" x-text="t('story.chapter_no_relationships')"></p>` |
| BI-1219 | 展示 | `x-text` | 6612 | 1 | `plan-3b-story-panels` | `<div class="rounded px-3 py-2 text-xs" style="background: var(--bg-primary); border: 1px solid var(--border-primary); color: var(--text-secondary);" x-text="sto` |
| BI-1220 | 展示 | `x-text` | 6618 | 1 | `plan-2-workspace` | `<span x-text="t('story.project')"></span>` |
| BI-1221 | 展示 | `x-text` | 6619 | 1 | `plan-2-workspace` | `<span class="text-xs" style="color: var(--text-tertiary);" x-text="storyProject.id"></span>` |
| BI-1222 | 展示 | `x-text` | 6624 | 1 | `plan-2-workspace` | `<option :value="project.id" x-text="project.name + ' · ' + project.id"></option>` |
| BI-1223 | 展示 | `x-text` | 6629 | 1 | `plan-2-workspace` | `<button type="submit" class="w-full rounded px-3 py-2 text-sm font-medium" style="background: var(--accent-light); color: var(--accent-primary);" x-text="t('sto` |
| BI-1224 | 展示 | `x-text` | 6630 | 1 | `plan-2-workspace` | `…ault_project_protected') : ''" @click="deleteStoryProject()" x-text="storyProjectDeleteBusy ? t('common.loading') : t('story.de…` |
| BI-1225 | 展示 | `x-text` | 6636 | 1 | `plan-3b-story-panels` | `<span x-text="t('story.tools')"></span>` |
| BI-1226 | 展示 | `x-text` | 6637 | 1 | `plan-3b-story-panels` | `<span class="text-xs" style="color: var(--text-tertiary);" x-text="t('story.tools_short_description')"></span>` |
| BI-1227 | 展示 | `x-text` | 6640 | 1 | `plan-3b-story-panels` | `…olid var(--border-primary);" @click="openStoryTools('jobs')" x-text="t('story.open_tools')"></button>` |
| BI-1228 | 展示 | `x-text` | 6642 | 1 | `plan-3b-story-panels` | `…solid var(--border-primary);" @click="openStoryTools('rag')" x-text="t('story.tool_rag')"></button>` |
| BI-1229 | 展示 | `x-text` | 6643 | 1 | `plan-3b-story-panels` | `…olid var(--border-primary);" @click="openStoryTools('jobs')" x-text="t('story.tool_jobs')"></button>` |
| BI-1230 | 展示 | `x-text` | 6644 | 1 | `plan-3b-story-panels` | `…id var(--border-primary);" @click="openStoryTools('backup')" x-text="t('story.tool_backup')"></button>` |
| BI-1231 | 展示 | `x-text` | 6651 | 1 | `plan-3b-story-panels` | `<span x-text="t('story.global_settings')"></span>` |
| BI-1232 | 展示 | `x-text` | 6652 | 1 | `plan-3b-story-panels` | `<span class="text-xs" style="color: var(--text-tertiary);" x-text="storyDisplayEntities().length"></span>` |
| BI-1233 | 展示 | `x-text` | 6657 | 1 | `plan-3b-story-panels` | `<option value="character" x-text="storyKindLabel('character')"></option>` |
| BI-1234 | 展示 | `x-text` | 6658 | 1 | `plan-3b-story-panels` | `<option value="organization" x-text="storyKindLabel('organization')"></option>` |
| BI-1235 | 展示 | `x-text` | 6659 | 1 | `plan-3b-story-panels` | `<option value="place" x-text="storyKindLabel('place')"></option>` |
| BI-1236 | 展示 | `x-text` | 6660 | 1 | `plan-3b-story-panels` | `<option value="world" x-text="storyKindLabel('world')"></option>` |
| BI-1237 | 展示 | `x-text` | 6661 | 1 | `plan-3b-story-panels` | `<option value="term" x-text="storyKindLabel('term')"></option>` |
| BI-1238 | 展示 | `x-text` | 6662 | 1 | `plan-3b-story-panels` | `<option value="world_rule" x-text="storyKindLabel('world_rule')"></option>` |
| BI-1239 | 展示 | `x-text` | 6663 | 1 | `plan-3b-story-panels` | `<option value="object" x-text="storyKindLabel('object')"></option>` |
| BI-1240 | 展示 | `x-text` | 6664 | 1 | `plan-3b-story-panels` | `<option value="event" x-text="storyKindLabel('event')"></option>` |
| BI-1241 | 展示 | `x-text` | 6665 | 1 | `plan-3b-story-panels` | `<option value="thread" x-text="storyKindLabel('thread')"></option>` |
| BI-1242 | 展示 | `x-text` | 6666 | 1 | `plan-3b-story-panels` | `<option value="fact" x-text="storyKindLabel('fact')"></option>` |
| BI-1243 | 展示 | `x-text` | 6671 | 1 | `plan-3b-story-panels` | `<button type="submit" class="w-full rounded px-3 py-2 text-sm font-medium text-white" style="background: var(--accent-primary);" x-text="t('story.add_setting')"` |
| BI-1244 | 展示 | `x-text` | 6676 | 1 | `plan-3b-story-panels` | `<span x-text="storyEntityDisplayNotice()"></span>` |
| BI-1245 | 展示 | `x-text` | 6677 | 1 | `plan-3b-story-panels` | `<button type="button" @click="storyShowHiddenEntities = !storyShowHiddenEntities" x-text="storyShowHiddenEntities ? t('story.settings_show_clean') : t('story.se` |
| BI-1246 | 展示 | `x-text` | 6681 | 1 | `plan-3b-story-panels` | `<p class="story-empty-state" data-empty-state="story-context-settings" role="status" x-text="t('story.settings_empty_cta')"></p>` |
| BI-1247 | 展示 | `x-text` | 6686 | 1 | `plan-3b-story-panels` | `<span class="text-sm font-medium truncate" style="color: var(--text-primary);" x-text="entity.name"></span>` |
| BI-1248 | 展示 | `x-text` | 6688 | 1 | `plan-3b-story-panels` | `<span class="text-[10px] uppercase" style="color: var(--text-tertiary);" x-text="storyKindLabel(entity.kind)"></span>` |
| BI-1249 | 展示 | `x-text` | 6689 | 1 | `plan-3b-story-panels` | `…abel="storyLabel('open_setting_for', { name: entity.name })" x-text="t('story.open')"></button>` |
| BI-1250 | 展示 | `x-text` | 6690 | 1 | `plan-3b-story-panels` | `…el="storyLabel('delete_setting_for', { name: entity.name })" x-text="storyDeleteBusyId === entity.id ? t('common.loading') : t(…` |
| BI-1251 | 展示 | `x-text` | 6693 | 1 | `plan-3b-story-panels` | `<p x-show="entity.summary" class="mt-1 text-xs" style="color: var(--text-secondary);" x-text="entity.summary"></p>` |
| BI-1252 | 展示 | `x-text` | 6701 | 1 | `plan-3b-story-panels` | `<span x-text="t('story.relationships')"></span>` |
| BI-1253 | 展示 | `x-text` | 6702 | 1 | `plan-3b-story-panels` | `<span class="text-xs" style="color: var(--text-tertiary);" x-text="storyRelationships.length"></span>` |
| BI-1254 | 展示 | `x-text` | 6706 | 1 | `plan-3b-story-panels` | `<span x-text="t('story.editing_relationship')"></span>` |
| BI-1255 | 展示 | `x-text` | 6707 | 1 | `plan-3b-story-panels` | `…-border-primary);" @click="cancelEditingStoryRelationship()" x-text="t('story.cancel_edit')"></button>` |
| BI-1256 | 展示 | `x-text` | 6718 | 1 | `plan-3b-story-panels` | `<option value="" x-text="t('story.relationship_type') + '…'"></option>` |
| BI-1257 | 展示 | `x-text` | 6720 | 1 | `plan-3b-story-panels` | `<option :value="relationType.id" x-text="storyRelationTypeLabel(relationType.id)"></option>` |
| BI-1258 | 展示 | `x-text` | 6733 | 1 | `plan-3b-story-panels` | `<option value="active" x-text="storyRelationStatusLabel('active')"></option>` |
| BI-1259 | 展示 | `x-text` | 6734 | 1 | `plan-3b-story-panels` | `<option value="ended" x-text="storyRelationStatusLabel('ended')"></option>` |
| BI-1260 | 展示 | `x-text` | 6735 | 1 | `plan-3b-story-panels` | `<option value="rumored" x-text="storyRelationStatusLabel('rumored')"></option>` |
| BI-1261 | 展示 | `x-text` | 6736 | 1 | `plan-3b-story-panels` | `<option value="secret" x-text="storyRelationStatusLabel('secret')"></option>` |
| BI-1262 | 展示 | `x-text` | 6737 | 1 | `plan-3b-story-panels` | `<option value="disputed" x-text="storyRelationStatusLabel('disputed')"></option>` |
| BI-1263 | 展示 | `x-text` | 6738 | 1 | `plan-3b-story-panels` | `<option value="unknown" x-text="storyRelationStatusLabel('unknown')"></option>` |
| BI-1264 | 展示 | `x-text` | 6741 | 1 | `plan-3b-story-panels` | `<option value="public" x-text="storyVisibilityLabel('public')"></option>` |
| BI-1265 | 展示 | `x-text` | 6742 | 1 | `plan-3b-story-panels` | `<option value="private" x-text="storyVisibilityLabel('private')"></option>` |
| BI-1266 | 展示 | `x-text` | 6743 | 1 | `plan-3b-story-panels` | `<option value="pov-limited" x-text="storyVisibilityLabel('pov-limited')"></option>` |
| BI-1267 | 展示 | `x-text` | 6748 | 1 | `plan-3b-story-panels` | `<option value="author" x-text="storySourceLabel('author')"></option>` |
| BI-1268 | 展示 | `x-text` | 6749 | 1 | `plan-3b-story-panels` | `<option value="text-explicit" x-text="storySourceLabel('text-explicit')"></option>` |
| BI-1269 | 展示 | `x-text` | 6750 | 1 | `plan-3b-story-panels` | `<option value="text-inferred" x-text="storySourceLabel('text-inferred')"></option>` |
| BI-1270 | 展示 | `x-text` | 6751 | 1 | `plan-3b-story-panels` | `<option value="ai-proposal" x-text="storySourceLabel('ai-proposal')"></option>` |
| BI-1271 | 展示 | `x-text` | 6754 | 1 | `plan-3b-story-panels` | `<option value="confirmed" x-text="storyConfidenceLabel('confirmed')"></option>` |
| BI-1272 | 展示 | `x-text` | 6755 | 1 | `plan-3b-story-panels` | `<option value="probable" x-text="storyConfidenceLabel('probable')"></option>` |
| BI-1273 | 展示 | `x-text` | 6756 | 1 | `plan-3b-story-panels` | `<option value="uncertain" x-text="storyConfidenceLabel('uncertain')"></option>` |
| BI-1274 | 展示 | `x-text` | 6770 | 1 | `plan-3b-story-panels` | `…accent-primary);" :aria-label="t('story.save_relationship')" x-text="t('story.save_relationship')"></button>` |
| BI-1275 | 展示 | `x-text` | 6774 | 1 | `plan-3b-story-panels` | `<p class="text-sm" style="color: var(--text-tertiary);" x-text="t('story.relationships_after_settings')"></p>` |
| BI-1276 | 展示 | `x-text` | 6779 | 1 | `plan-3b-story-panels` | `<div x-text="storyRelationshipLabel(relationship)"></div>` |
| BI-1277 | 展示 | `x-text` | 6780 | 1 | `plan-3b-story-panels` | `…mary);" @click="startEditingStoryRelationship(relationship)" x-text="t('story.edit')"></button>` |
| BI-1278 | 展示 | `x-text` | 6781 | 1 | `plan-3b-story-panels` | `…ationship.id" @click="deleteStoryRelationship(relationship)" x-text="storyDeleteBusyId === relationship.id ? t('common.loading'…` |
| BI-1279 | 展示 | `x-text` | 6783 | 1 | `plan-3b-story-panels` | `<div class="mt-1" style="color: var(--text-tertiary);" x-text="storyRelationshipTimeline(relationship)"></div>` |
| BI-1280 | 展示 | `x-text` | 6784 | 1 | `plan-3b-story-panels` | `<div class="mt-1" style="color: var(--text-tertiary);" x-text="storyRelationshipSourceMeta(relationship)"></div>` |
| BI-1281 | 展示 | `x-text` | 6785 | 1 | `plan-3b-story-panels` | `<div x-show="relationship.evidence?.length" class="mt-1" style="color: var(--text-secondary);" x-text="relationship.evidence.map(item => storyEvidenceLabel(item` |
| BI-1282 | 展示 | `x-text` | 6793 | 1 | `plan-3b-story-panels` | `<span x-text="t('story.deterministic_checks')"></span>` |
| BI-1283 | 展示 | `x-text` | 6794 | 1 | `plan-3b-story-panels` | `<span class="text-xs" style="color: var(--text-tertiary);" x-text="(storyDiagnostics \|\| []).length"></span>` |
| BI-1284 | 展示 | `x-text` | 6797 | 1 | `plan-3b-story-panels` | `…: var(--accent-primary);" @click="refreshStoryDiagnostics()" x-text="t('story.run_story_checks')"></button>` |
| BI-1285 | 展示 | `x-text` | 6799 | 1 | `plan-3b-story-panels` | `<p class="text-sm" style="color: var(--text-tertiary);" x-text="t('story.no_findings')"></p>` |
| BI-1286 | 展示 | `x-text` | 6804 | 1 | `plan-3b-story-panels` | `<span class="font-medium" style="color: var(--text-primary);" x-text="storyDiagnosticLabel(diagnostic.code)"></span>` |
| BI-1287 | 展示 | `x-text` | 6805 | 1 | `plan-3b-story-panels` | `<span style="color: var(--text-tertiary);" x-text="storyDiagnosticSeverityLabel(diagnostic.severity)"></span>` |
| BI-1288 | 展示 | `x-text` | 6807 | 1 | `plan-3b-story-panels` | `<p x-show="diagnostic.message \|\| storyDiagnosticMessage(diagnostic)" class="mt-1" style="color: var(--text-secondary);" x-text="storyDiagnosticMessage(diagnosti` |
| BI-1289 | 展示 | `x-text` | 6815 | 1 | `plan-3b-story-panels` | `<span x-text="t('story.canon_changes')"></span>` |
| BI-1290 | 展示 | `x-text` | 6816 | 1 | `plan-3b-story-panels` | `<span class="text-xs" style="color: var(--text-tertiary);" x-text="storyProposals.length"></span>` |
| BI-1291 | 展示 | `x-text` | 6820 | 1 | `plan-3b-story-panels` | `<p class="text-sm" style="color: var(--text-tertiary);" x-text="t('story.no_canon_changes')"></p>` |
| BI-1292 | 展示 | `x-text` | 6824 | 2 | `plan-3b-story-panels` | `<div class="text-xs font-medium" style="color: var(--text-primary);"><span x-text="proposal.kind"></span><span class="ml-2" style="color: var(--text-tertiary);"` |
| BI-1293 | 展示 | `x-text` | 6825 | 1 | `plan-3b-story-panels` | `<pre class="mt-1 whitespace-pre-wrap text-[11px]" style="color: var(--text-secondary);" x-text="JSON.stringify(proposal.payload, null, 2)"></pre>` |
| BI-1294 | 展示 | `x-text` | 6827 | 1 | `plan-3b-story-panels` | `…roposal)" @click="updateStoryProposal(proposal, 'accepted')" x-text="agentProposalActionLabel(proposal)"></button>` |
| BI-1295 | 展示 | `x-text` | 6828 | 1 | `plan-3b-story-panels` | `…s === 'accepted' && !agentProposalIsCanonMutation(proposal)" x-text="storyLabel('agent_review_ready')"></span>` |
| BI-1296 | 展示 | `x-text` | 6829 | 1 | `plan-3b-story-panels` | `…rimary);" @click="updateStoryProposal(proposal, 'rejected')" x-text="t('story.dismiss')"></button>` |
| BI-1297 | 展示 | `x-text` | 6836 | 1 | `plan-3b-story-panels` | `<div class="px-3 py-3 text-xs" style="color: var(--text-tertiary);" x-text="t('story.canon_changes_note')"></div>` |
| BI-1298 | 展示 | `x-text` | 6854 | 1 | `plan-4-settings` | `<span x-text="t('zen_mode.exit')"></span>` |
| BI-1299 | 展示 | `x-text` | 6885 | 1 | `plan-4-settings` | `<span class="flex-1 min-w-0 break-words leading-snug" x-text="item.message"></span>` |
| BI-1300 | 展示 | `x-text` | 6960 | 1 | `plan-2-workspace` | `x-text="searchResults.length > 9 ? '9+' : searchResults.length"` |
| BI-1301 | 展示 | `x-text` | 6982 | 1 | `plan-2-workspace` | `x-text="searchResults.length > 9 ? '9+' : searchResults.length"` |
| BI-1302 | 展示 | `x-text` | 7007 | 1 | `plan-2-workspace` | `x-text="outline.length > 9 ? '9+' : outline.length"` |
| BI-1303 | 展示 | `x-text` | 7029 | 1 | `plan-2-workspace` | `x-text="_sharedNotePathsList.length > 9 ? '9+' : _sharedNotePathsList.length"` |
| BI-1304 | 展示 | `x-text` | 7162 | 1 | `plan-2-workspace` | `x-text="backlinks.length > 9 ? '9+' : backlinks.length"` |
| BI-1305 | 展示 | `x-text` | 7219 | 1 | `plan-2-workspace` | `<span x-text="t('sidebar.files')"></span>` |
| BI-1306 | 展示 | `x-text` | 7229 | 1 | `plan-2-workspace` | `<span x-text="t('sidebar.new_button')"></span>` |
| BI-1307 | 展示 | `x-text` | 7237 | 1 | `plan-2-workspace` | `<div class="text-sm font-medium" style="color: var(--text-primary);" x-text="t('story.project_required')"></div>` |
| BI-1308 | 展示 | `x-text` | 7238 | 1 | `plan-2-workspace` | `<p class="mt-1 text-xs leading-5" style="color: var(--text-tertiary);" x-text="t('story.project_entry_description')"></p>` |
| BI-1309 | 展示 | `x-text` | 7239 | 1 | `plan-2-workspace` | `…-primary); color: white;" @click="openStoryProjectCreator()" x-text="t('story.create_open_project')"></button>` |
| BI-1310 | 展示 | `x-text` | 7249 | 1 | `plan-2-workspace` | `<span id="project-root-label" class="truncate" x-text="storyProject?.name \|\| projectRoot?.id \|\| storyProjectId"></span>` |
| BI-1311 | 展示 | `x-text` | 7265 | 1 | `plan-2-workspace` | `<span class="text-xs font-semibold uppercase tracking-wide" x-text="t('sidebar.favorites_title')"></span>` |
| BI-1312 | 展示 | `x-text` | 7288 | 1 | `plan-2-workspace` | `<span class="text-xs truncate" x-text="fav.name"></span>` |
| BI-1313 | 展示 | `x-text` | 7308 | 1 | `plan-2-workspace` | `<span x-text="t('sidebar.folders_and_notes')"></span>` |
| BI-1314 | 展示 | `x-text` | 7318 | 1 | `plan-2-workspace` | `><span x-text="getSortIcon()"></span></button>` |
| BI-1315 | 展示 | `x-text` | 7360 | 1 | `plan-2-workspace` | `<span x-show="!draggedItem" x-text="t('sidebar.drag_hint')"></span>` |
| BI-1316 | 展示 | `x-text` | 7361 | 1 | `plan-2-workspace` | `<span x-show="draggedItem" x-text="t('sidebar.root_folder')"></span>` |
| BI-1317 | 展示 | `x-text` | 7421 | 1 | `plan-2-workspace` | `<span x-text="t('sidebar.no_notes_yet')"></span><br>` |
| BI-1318 | 展示 | `x-text` | 7422 | 1 | `plan-2-workspace` | `<span x-text="t('sidebar.create_first')"></span>` |
| BI-1319 | 展示 | `x-text` | 7436 | 1 | `plan-3b-story-panels` | `<span class="text-xs font-semibold uppercase tracking-wide" style="color: var(--text-tertiary);" x-text="t('story.sidebar_world')"></span>` |
| BI-1320 | 展示 | `x-text` | 7441 | 1 | `plan-3b-story-panels` | `<div class="text-sm font-semibold" style="color: var(--text-primary);" x-text="t('story.sidebar_project_required')"></div>` |
| BI-1321 | 展示 | `x-text` | 7442 | 1 | `plan-3b-story-panels` | `<p class="mt-1 text-xs leading-5" style="color: var(--text-tertiary);" x-text="t('story.sidebar_panel_hint')"></p>` |
| BI-1322 | 展示 | `x-text` | 7443 | 1 | `plan-3b-story-panels` | `…: var(--accent-primary);" @click="openStoryProjectCreator()" x-text="t('story.sidebar_open_project')"></button>` |
| BI-1323 | 展示 | `x-text` | 7449 | 1 | `plan-3b-story-panels` | `<div class="text-sm font-semibold" style="color: var(--text-primary);" x-text="storyProject.name"></div>` |
| BI-1324 | 展示 | `x-text` | 7450 | 1 | `plan-3b-story-panels` | `<p class="mt-1 text-xs leading-5" style="color: var(--text-tertiary);" x-text="t('story.sidebar_world_hint')"></p>` |
| BI-1325 | 展示 | `x-text` | 7456 | 1 | `plan-3b-story-panels` | `<div class="text-xs mt-1" style="color: var(--text-tertiary);" x-text="t('story.sidebar_entry_file')"></div>` |
| BI-1326 | 展示 | `x-text` | 7458 | 1 | `plan-3b-story-panels` | `<span class="text-xs" :style="storyRuleStatusStyle('world')" x-text="storyRuleStatusLabel('world')"></span>` |
| BI-1327 | 展示 | `x-text` | 7460 | 1 | `plan-3b-story-panels` | `…penStoryEntryDocument('world')" :disabled="storySidebarBusy" x-text="storySidebarBusy ? t('common.loading') : t('story.sidebar_…` |
| BI-1328 | 展示 | `x-text` | 7462 | 1 | `plan-3b-story-panels` | `<span x-text="t('story.rule_items_count', { count: storyRuleCount('world') })"></span>` |
| BI-1329 | 展示 | `x-text` | 7464 | 1 | `plan-3b-story-panels` | `<div x-show="storyRuleCount('world') === 0" class="mt-2 text-xs leading-5" style="color: var(--text-tertiary);" x-text="t('story.rule_no_items')"></div>` |
| BI-1330 | 展示 | `x-text` | 7467 | 1 | `plan-3b-story-panels` | `<div class="rounded px-2 py-1 text-xs" style="background: var(--bg-primary); color: var(--text-secondary);" x-text="rule.text \|\| (rule.name + '：' + rule.value)"` |
| BI-1331 | 展示 | `x-text` | 7472 | 1 | `plan-3b-story-panels` | `<div class="text-sm font-medium" style="color: var(--text-primary);" x-text="t('story.world_records')"></div>` |
| BI-1332 | 展示 | `x-text` | 7477 | 1 | `plan-3b-story-panels` | `<div class="truncate text-xs font-medium" style="color: var(--text-primary);" x-text="entity.name"></div>` |
| BI-1333 | 展示 | `x-text` | 7478 | 1 | `plan-3b-story-panels` | `<div class="text-[10px]" style="color: var(--text-tertiary);" x-text="storyKindLabel(entity.kind)"></div>` |
| BI-1334 | 展示 | `x-text` | 7480 | 1 | `plan-3b-story-panels` | `…leteBusyId === entity.id" @click="deleteStoryEntity(entity)" x-text="storyDeleteBusyId === entity.id ? t('common.loading') : t(…` |
| BI-1335 | 展示 | `x-text` | 7487 | 1 | `plan-3b-story-panels` | `<div x-show="storySidebarError" x-cloak class="text-xs leading-5" style="color: var(--error, #b91c1c);" role="alert" x-text="storySidebarError"></div>` |
| BI-1336 | 展示 | `x-text` | 7495 | 1 | `plan-3b-story-panels` | `<span class="text-xs font-semibold uppercase tracking-wide" style="color: var(--text-tertiary);" x-text="t('story.sidebar_entities')"></span>` |
| BI-1337 | 展示 | `x-text` | 7500 | 1 | `plan-3b-story-panels` | `<div class="text-sm font-semibold" style="color: var(--text-primary);" x-text="t('story.sidebar_project_required')"></div>` |
| BI-1338 | 展示 | `x-text` | 7501 | 1 | `plan-3b-story-panels` | `<p class="mt-1 text-xs leading-5" style="color: var(--text-tertiary);" x-text="t('story.sidebar_panel_hint')"></p>` |
| BI-1339 | 展示 | `x-text` | 7502 | 1 | `plan-3b-story-panels` | `…: var(--accent-primary);" @click="openStoryProjectCreator()" x-text="t('story.sidebar_open_project')"></button>` |
| BI-1340 | 展示 | `x-text` | 7507 | 1 | `plan-3b-story-panels` | `<p class="text-xs leading-5" style="color: var(--text-tertiary);" x-text="t('story.sidebar_entities_hint')"></p>` |
| BI-1341 | 展示 | `x-text` | 7511 | 1 | `plan-3b-story-panels` | `<span class="text-xs" style="color: var(--text-secondary);" x-text="storyCharacterEntities().length + ' ' + t('story.settings')"></span>` |
| BI-1342 | 展示 | `x-text` | 7513 | 1 | `plan-3b-story-panels` | `…StoryEntryDocument('entities')" :disabled="storySidebarBusy" x-text="storySidebarBusy ? t('common.loading') : t('story.sidebar_…` |
| BI-1343 | 展示 | `x-text` | 7514 | 1 | `plan-3b-story-panels` | `…olid var(--border-primary);" @click="openStoryTools('data')" x-text="t('story.sidebar_open_structured')"></button>` |
| BI-1344 | 展示 | `x-text` | 7516 | 1 | `plan-3b-story-panels` | `<span :style="storyRuleStatusStyle('entities')" x-text="storyRuleStatusLabel('entities')"></span>` |
| BI-1345 | 展示 | `x-text` | 7518 | 1 | `plan-3b-story-panels` | `<span x-text="t('story.rule_items_count', { count: storyRuleCount('entities') })"></span>` |
| BI-1346 | 展示 | `x-text` | 7520 | 1 | `plan-3b-story-panels` | `<div x-show="storyRuleCount('entities') === 0" class="mt-2 text-xs leading-5" style="color: var(--text-tertiary);" x-text="t('story.rule_no_items')"></div>` |
| BI-1347 | 展示 | `x-text` | 7523 | 1 | `plan-3b-story-panels` | `<div class="rounded px-2 py-1 text-xs" style="background: var(--bg-primary); color: var(--text-secondary);" x-text="entry.name + (entry.summary ? ' · ' + entry.` |
| BI-1348 | 展示 | `x-text` | 7527 | 1 | `plan-3b-story-panels` | `<div class="text-xs font-medium" style="color: var(--text-secondary);" x-text="t('story.character_records')"></div>` |
| BI-1349 | 展示 | `x-text` | 7531 | 1 | `plan-3b-story-panels` | `<div class="truncate text-xs font-medium" style="color: var(--text-primary);" x-text="entity.name"></div>` |
| BI-1350 | 展示 | `x-text` | 7532 | 1 | `plan-3b-story-panels` | `<div class="text-[10px]" style="color: var(--text-tertiary);" x-text="storyKindLabel(entity.kind)"></div>` |
| BI-1351 | 展示 | `x-text` | 7534 | 1 | `plan-3b-story-panels` | `…leteBusyId === entity.id" @click="deleteStoryEntity(entity)" x-text="storyDeleteBusyId === entity.id ? t('common.loading') : t(…` |
| BI-1352 | 展示 | `x-text` | 7541 | 1 | `plan-3b-story-panels` | `<div x-show="storySidebarError" x-cloak class="text-xs leading-5" style="color: var(--error, #b91c1c);" role="alert" x-text="storySidebarError"></div>` |
| BI-1353 | 展示 | `x-text` | 7549 | 1 | `plan-3b-story-panels` | `<span class="text-xs font-semibold uppercase tracking-wide" style="color: var(--text-tertiary);" x-text="t('story.sidebar_relations')"></span>` |
| BI-1354 | 展示 | `x-text` | 7554 | 1 | `plan-3b-story-panels` | `<div class="text-sm font-semibold" style="color: var(--text-primary);" x-text="t('story.sidebar_project_required')"></div>` |
| BI-1355 | 展示 | `x-text` | 7555 | 1 | `plan-3b-story-panels` | `<p class="mt-1 text-xs leading-5" style="color: var(--text-tertiary);" x-text="t('story.sidebar_panel_hint')"></p>` |
| BI-1356 | 展示 | `x-text` | 7556 | 1 | `plan-3b-story-panels` | `…: var(--accent-primary);" @click="openStoryProjectCreator()" x-text="t('story.sidebar_open_project')"></button>` |
| BI-1357 | 展示 | `x-text` | 7561 | 1 | `plan-3b-story-panels` | `<p class="text-xs leading-5" style="color: var(--text-tertiary);" x-text="t('story.sidebar_relations_hint')"></p>` |
| BI-1358 | 展示 | `x-text` | 7565 | 1 | `plan-3b-story-panels` | `<span class="text-xs" style="color: var(--text-secondary);" x-text="storyRelationships.length + ' ' + t('story.relationships')"></span>` |
| BI-1359 | 展示 | `x-text` | 7567 | 1 | `plan-3b-story-panels` | `…toryEntryDocument('relations')" :disabled="storySidebarBusy" x-text="storySidebarBusy ? t('common.loading') : t('story.sidebar_…` |
| BI-1360 | 展示 | `x-text` | 7568 | 1 | `plan-3b-story-panels` | `…olid var(--border-primary);" @click="openStoryTools('data')" x-text="t('story.sidebar_open_structured')"></button>` |
| BI-1361 | 展示 | `x-text` | 7570 | 1 | `plan-3b-story-panels` | `<span :style="storyRuleStatusStyle('relations')" x-text="storyRuleStatusLabel('relations')"></span>` |
| BI-1362 | 展示 | `x-text` | 7572 | 1 | `plan-3b-story-panels` | `<span x-text="t('story.rule_items_count', { count: storyRuleCount('relations') })"></span>` |
| BI-1363 | 展示 | `x-text` | 7574 | 1 | `plan-3b-story-panels` | `<div x-show="storyRuleCount('relations') === 0" class="mt-2 text-xs leading-5" style="color: var(--text-tertiary);" x-text="t('story.rule_no_items')"></div>` |
| BI-1364 | 展示 | `x-text` | 7577 | 1 | `plan-3b-story-panels` | `<div class="rounded px-2 py-1 text-xs" style="background: var(--bg-primary); color: var(--text-secondary);" x-text="entry.source_name ? entry.source_name + ' → ` |
| BI-1365 | 展示 | `x-text` | 7581 | 1 | `plan-3b-story-panels` | `<div class="text-xs font-medium" style="color: var(--text-secondary);" x-text="t('story.relationship_records')"></div>` |
| BI-1366 | 展示 | `x-text` | 7584 | 1 | `plan-3b-story-panels` | `<div class="min-w-0 text-xs" style="color: var(--text-secondary);" x-text="storyRelationshipLabel(relationship)"></div>` |
| BI-1367 | 展示 | `x-text` | 7585 | 1 | `plan-3b-story-panels` | `…ationship.id" @click="deleteStoryRelationship(relationship)" x-text="storyDeleteBusyId === relationship.id ? t('common.loading'…` |
| BI-1368 | 展示 | `x-text` | 7592 | 1 | `plan-3b-story-panels` | `<div x-show="storySidebarError" x-cloak class="text-xs leading-5" style="color: var(--error, #b91c1c);" role="alert" x-text="storySidebarError"></div>` |
| BI-1369 | 展示 | `x-text` | 7600 | 1 | `plan-3b-story-panels` | `<span class="text-xs font-semibold uppercase tracking-wide" style="color: var(--text-tertiary);" x-text="t('story.sidebar_threads')"></span>` |
| BI-1370 | 展示 | `x-text` | 7605 | 1 | `plan-3b-story-panels` | `<div class="text-sm font-semibold" style="color: var(--text-primary);" x-text="t('story.sidebar_project_required')"></div>` |
| BI-1371 | 展示 | `x-text` | 7606 | 1 | `plan-3b-story-panels` | `<p class="mt-1 text-xs leading-5" style="color: var(--text-tertiary);" x-text="t('story.sidebar_panel_hint')"></p>` |
| BI-1372 | 展示 | `x-text` | 7607 | 1 | `plan-3b-story-panels` | `…: var(--accent-primary);" @click="openStoryProjectCreator()" x-text="t('story.sidebar_open_project')"></button>` |
| BI-1373 | 展示 | `x-text` | 7612 | 1 | `plan-3b-story-panels` | `<p class="text-xs leading-5" style="color: var(--text-tertiary);" x-text="t('story.sidebar_threads_hint')"></p>` |
| BI-1374 | 展示 | `x-text` | 7616 | 1 | `plan-3b-story-panels` | `<span class="text-xs" style="color: var(--text-secondary);" x-text="storyThreads.length + ' ' + t('story.threads')"></span>` |
| BI-1375 | 展示 | `x-text` | 7618 | 1 | `plan-3b-story-panels` | `…nStoryEntryDocument('threads')" :disabled="storySidebarBusy" x-text="storySidebarBusy ? t('common.loading') : t('story.sidebar_…` |
| BI-1376 | 展示 | `x-text` | 7619 | 1 | `plan-3b-story-panels` | `…olid var(--border-primary);" @click="openStoryTools('data')" x-text="t('story.sidebar_open_structured')"></button>` |
| BI-1377 | 展示 | `x-text` | 7621 | 1 | `plan-3b-story-panels` | `<span :style="storyRuleStatusStyle('threads')" x-text="storyRuleStatusLabel('threads')"></span>` |
| BI-1378 | 展示 | `x-text` | 7623 | 1 | `plan-3b-story-panels` | `<span x-text="t('story.rule_items_count', { count: storyRuleCount('threads') })"></span>` |
| BI-1379 | 展示 | `x-text` | 7625 | 1 | `plan-3b-story-panels` | `<div x-show="storyRuleCount('threads') === 0" class="mt-2 text-xs leading-5" style="color: var(--text-tertiary);" x-text="t('story.rule_no_items')"></div>` |
| BI-1380 | 展示 | `x-text` | 7628 | 1 | `plan-3b-story-panels` | `<div class="rounded px-2 py-1 text-xs" style="background: var(--bg-primary); color: var(--text-secondary);" x-text="entry.title + (entry.summary ? ' · ' + entry` |
| BI-1381 | 展示 | `x-text` | 7634 | 1 | `plan-3b-story-panels` | `<div x-show="storySidebarError" x-cloak class="text-xs leading-5" style="color: var(--error, #b91c1c);" role="alert" x-text="storySidebarError"></div>` |
| BI-1382 | 展示 | `x-text` | 7642 | 1 | `plan-3b-story-panels` | `<span class="text-xs font-semibold uppercase tracking-wide" style="color: var(--text-tertiary);" x-text="t('story.sidebar_rag')"></span>` |
| BI-1383 | 展示 | `x-text` | 7647 | 1 | `plan-3b-story-panels` | `<div class="text-sm font-semibold" style="color: var(--text-primary);" x-text="t('story.sidebar_project_required')"></div>` |
| BI-1384 | 展示 | `x-text` | 7648 | 1 | `plan-3b-story-panels` | `<p class="mt-1 text-xs leading-5" style="color: var(--text-tertiary);" x-text="t('story.sidebar_panel_hint')"></p>` |
| BI-1385 | 展示 | `x-text` | 7649 | 1 | `plan-3b-story-panels` | `…: var(--accent-primary);" @click="openStoryProjectCreator()" x-text="t('story.sidebar_open_project')"></button>` |
| BI-1386 | 展示 | `x-text` | 7654 | 1 | `plan-3b-story-panels` | `<p class="text-xs leading-5" style="color: var(--text-tertiary);" x-text="t('story.sidebar_rag_hint')"></p>` |
| BI-1387 | 展示 | `x-text` | 7656 | 1 | `plan-3b-story-panels` | `<label class="sr-only" for="story-sidebar-rag-query" x-text="t('story.story_search')"></label>` |
| BI-1388 | 展示 | `x-text` | 7658 | 1 | `plan-3b-story-panels` | `…background: var(--accent-primary);" :disabled="storyRagBusy" x-text="storyRagBusy ? t('common.loading') : t('story.sidebar_sear…` |
| BI-1389 | 展示 | `x-text` | 7660 | 1 | `plan-3b-story-panels` | `<div x-show="storyRagStatus \|\| storyRagResults.length" class="text-xs" style="color: var(--text-tertiary);" x-text="storyRagResults.length + ' · ' + (storyRagSt` |
| BI-1390 | 展示 | `x-text` | 7661 | 1 | `plan-3b-story-panels` | `…solid var(--border-primary);" @click="openStoryTools('rag')" x-text="t('story.sidebar_open_rag')"></button>` |
| BI-1391 | 展示 | `x-text` | 7664 | 1 | `plan-3b-story-panels` | `<div x-show="storyError" x-cloak class="text-xs leading-5" style="color: var(--error, #b91c1c);" role="alert" x-text="storyError"></div>` |
| BI-1392 | 展示 | `x-text` | 7672 | 1 | `plan-3b-story-panels` | `<span class="text-xs font-semibold uppercase tracking-wide" style="color: var(--text-tertiary);" x-text="t('story.sidebar_graph')"></span>` |
| BI-1393 | 展示 | `x-text` | 7677 | 1 | `plan-3b-story-panels` | `<div class="text-sm font-semibold" style="color: var(--text-primary);" x-text="t('story.sidebar_project_required')"></div>` |
| BI-1394 | 展示 | `x-text` | 7678 | 1 | `plan-3b-story-panels` | `<p class="mt-1 text-xs leading-5" style="color: var(--text-tertiary);" x-text="t('story.sidebar_panel_hint')"></p>` |
| BI-1395 | 展示 | `x-text` | 7679 | 1 | `plan-3b-story-panels` | `…: var(--accent-primary);" @click="openStoryProjectCreator()" x-text="t('story.sidebar_open_project')"></button>` |
| BI-1396 | 展示 | `x-text` | 7684 | 1 | `plan-3b-story-panels` | `<p class="text-xs leading-5" style="color: var(--text-tertiary);" x-text="t('story.sidebar_graph_hint')"></p>` |
| BI-1397 | 展示 | `x-text` | 7687 | 1 | `plan-3b-story-panels` | `<span class="text-sm font-medium" style="color: var(--text-primary);" x-text="t('story.unified_graph')"></span>` |
| BI-1398 | 展示 | `x-text` | 7688 | 1 | `plan-3b-story-panels` | `<span class="text-xs" style="color: var(--text-secondary);" x-text="storyUnifiedGraph.nodes.length + ' / ' + storyUnifiedGraph.edges.length"></span>` |
| BI-1399 | 展示 | `x-text` | 7690 | 1 | `plan-3b-story-panels` | `…d var(--border-primary);" @click="openStoryGraph('unified')" x-text="t('story.sidebar_open_graph')"></button>` |
| BI-1400 | 展示 | `x-text` | 7691 | 1 | `plan-3b-story-panels` | `…wledgeGraph('unified')" :disabled="storyUnifiedGraphLoading" x-text="storyUnifiedGraphLoading ? t('common.loading') : t('graph.…` |
| BI-1401 | 展示 | `x-text` | 7695 | 1 | `plan-3b-story-panels` | `<div x-show="storyUnifiedGraphError" x-cloak class="text-xs leading-5" style="color: var(--error, #b91c1c);" role="alert" x-text="storyUnifiedGraphError"></div>` |
| BI-1402 | 展示 | `x-text` | 7704 | 1 | `plan-4-settings` | `<span class="text-xs font-semibold uppercase tracking-wide" style="color: var(--text-tertiary);" x-text="t('sidebar.search_title')"></span>` |
| BI-1403 | 展示 | `x-text` | 7740 | 1 | `plan-4-settings` | `<span x-text="t('search.match_of', { current: currentMatchIndex + 1, total: totalMatches })"></span>` |
| BI-1404 | 展示 | `x-text` | 7757 | 1 | `plan-4-settings` | `<span x-text="searchResults.length + ' ' + t(searchResults.length === 1 ? 'search.result_singular' : 'search.result_plural')"></span>` |
| BI-1405 | 展示 | `x-text` | 7767 | 1 | `plan-4-settings` | `<div class="font-medium truncate" x-text="note.name"></div>` |
| BI-1406 | 展示 | `x-text` | 7775 | 1 | `plan-4-settings` | `<p class="text-sm" style="color: var(--text-tertiary);" x-text="t('search.searching', {query: searchQuery})"></p>` |
| BI-1407 | 展示 | `x-text` | 7783 | 1 | `plan-4-settings` | `<p class="text-sm" style="color: var(--text-tertiary);" x-text="t('search.no_results', {query: searchQuery})"></p>` |
| BI-1408 | 展示 | `x-text` | 7791 | 1 | `plan-4-settings` | `<p class="text-sm" style="color: var(--text-tertiary);" x-text="t('sidebar.search_hint')"></p>` |
| BI-1409 | 展示 | `x-text` | 7802 | 1 | `plan-4-settings` | `<span class="text-xs font-semibold uppercase tracking-wide" style="color: var(--text-tertiary);" x-text="t('tags.title')"></span>` |
| BI-1410 | 展示 | `x-text` | 7803 | 1 | `plan-4-settings` | `<span class="text-xs px-1.5 py-0.5 rounded" style="background-color: var(--bg-tertiary); color: var(--text-tertiary);" x-text="Object.keys(allTags).length"></sp` |
| BI-1411 | 展示 | `x-text` | 7817 | 2 | `plan-4-settings` | `<span x-text="t('tags.clear_all')"></span> (<span x-text="selectedTags.length"></span>)` |
| BI-1412 | 展示 | `x-text` | 7836 | 1 | `plan-4-settings` | `<span x-text="tag"></span>` |
| BI-1413 | 展示 | `x-text` | 7837 | 1 | `plan-4-settings` | `<span class="opacity-75" x-text="` (${count})`"></span>` |
| BI-1414 | 展示 | `x-text` | 7847 | 1 | `plan-4-settings` | `<p class="text-sm mb-2" style="color: var(--text-tertiary);" x-text="t('tags.no_tags')"></p>` |
| BI-1415 | 展示 | `x-text` | 7848 | 1 | `plan-4-settings` | `<p class="text-xs" style="color: var(--text-tertiary);" x-text="t('tags.hint')"></p>` |
| BI-1416 | 展示 | `x-text` | 7857 | 2 | `plan-4-settings` | `<span x-text="t('sidebar.filtered_notes')"></span> (<span x-text="searchResults.length"></span>)` |
| BI-1417 | 展示 | `x-text` | 7868 | 1 | `plan-4-settings` | `<span class="truncate block" x-text="note.name"></span>` |
| BI-1418 | 展示 | `x-text` | 7871 | 1 | `plan-4-settings` | `<div x-show="searchResults.length === 0" class="px-3 py-4 text-center text-xs" style="color: var(--text-tertiary);" x-text="t('tags.no_matches')">` |
| BI-1419 | 展示 | `x-text` | 7884 | 1 | `plan-4-settings` | `<span class="text-xs font-semibold uppercase tracking-wide" style="color: var(--text-tertiary);" x-text="t('outline.title')"></span>` |
| BI-1420 | 展示 | `x-text` | 7885 | 1 | `plan-4-settings` | `<span class="text-xs px-1.5 py-0.5 rounded" style="background-color: var(--bg-tertiary); color: var(--text-tertiary);" x-text="outline.length"></span>` |
| BI-1421 | 展示 | `x-text` | 7903 | 1 | `plan-4-settings` | `x-text="heading.text"` |
| BI-1422 | 展示 | `x-text` | 7915 | 1 | `plan-4-settings` | `<p class="text-sm mb-2" style="color: var(--text-tertiary);" x-text="t('outline.no_headings')"></p>` |
| BI-1423 | 展示 | `x-text` | 7916 | 1 | `plan-4-settings` | `<p class="text-xs" style="color: var(--text-tertiary);" x-text="t('outline.hint')"></p>` |
| BI-1424 | 展示 | `x-text` | 7928 | 1 | `plan-4-settings` | `<span class="text-xs font-semibold uppercase tracking-wide" style="color: var(--text-tertiary);" x-text="t('backlinks.title')"></span>` |
| BI-1425 | 展示 | `x-text` | 7929 | 1 | `plan-4-settings` | `<span class="text-xs px-1.5 py-0.5 rounded" style="background-color: var(--bg-tertiary); color: var(--text-tertiary);" x-text="backlinks.length"></span>` |
| BI-1426 | 展示 | `x-text` | 7950 | 1 | `plan-4-settings` | `<span class="font-medium truncate" x-text="bl.name"></span>` |
| BI-1427 | 展示 | `x-text` | 7955 | 1 | `plan-4-settings` | `<span class="opacity-60" x-text="'L' + ref.line_number + ':'"></span>` |
| BI-1428 | 展示 | `x-text` | 7956 | 1 | `plan-4-settings` | `<span x-text="ref.context"></span>` |
| BI-1429 | 展示 | `x-text` | 7961 | 1 | `plan-4-settings` | `<span x-text="'+' + (bl.references.length - 2) + ' ' + t('backlinks.more_refs')"></span>` |
| BI-1430 | 展示 | `x-text` | 7975 | 1 | `plan-4-settings` | `<p class="text-sm mb-2" style="color: var(--text-tertiary);" x-text="t('backlinks.no_backlinks')"></p>` |
| BI-1431 | 展示 | `x-text` | 7976 | 1 | `plan-4-settings` | `<p class="text-xs" style="color: var(--text-tertiary);" x-text="t('backlinks.hint')"></p>` |
| BI-1432 | 展示 | `x-text` | 7985 | 1 | `plan-4-settings` | `<p class="text-sm" style="color: var(--text-tertiary);" x-text="t('backlinks.select_note')"></p>` |
| BI-1433 | 展示 | `x-text` | 7996 | 1 | `plan-4-settings` | `<span class="text-xs font-semibold uppercase tracking-wide" style="color: var(--text-tertiary);" x-text="t('share.panel_title')"></span>` |
| BI-1434 | 展示 | `x-text` | 7997 | 1 | `plan-4-settings` | `<span class="text-xs px-1.5 py-0.5 rounded" style="background-color: var(--bg-tertiary); color: var(--text-tertiary);" x-text="_sharedNotePathsList.length"></sp` |
| BI-1435 | 展示 | `x-text` | 8015 | 1 | `plan-4-settings` | `<div class="font-medium truncate" x-text="item.name"></div>` |
| BI-1436 | 展示 | `x-text` | 8016 | 1 | `plan-4-settings` | `<div class="text-xs truncate" style="color: var(--text-tertiary);" x-text="item.folder"></div>` |
| BI-1437 | 展示 | `x-text` | 8028 | 1 | `plan-4-settings` | `<p class="text-sm" style="color: var(--text-tertiary);" x-text="t('share.no_shared')"></p>` |
| BI-1438 | 展示 | `x-text` | 8042 | 1 | `plan-4-settings` | `<div class="text-xs font-semibold uppercase tracking-[0.16em]" style="color: var(--accent-primary);" x-text="t('sidebar.settings_title')"></div>` |
| BI-1439 | 展示 | `x-text` | 8043 | 1 | `plan-4-settings` | `<h1 class="mt-1 text-2xl font-semibold tracking-tight" style="color: var(--text-primary);" x-text="t('settings.page_title')"></h1>` |
| BI-1440 | 展示 | `x-text` | 8044 | 1 | `plan-4-settings` | `<p class="mt-1 max-w-2xl text-sm leading-5" style="color: var(--text-tertiary);" x-text="t('settings.page_description')"></p>` |
| BI-1441 | 展示 | `x-text` | 8048 | 1 | `plan-4-settings` | `<span x-text="settingsHasUnsavedChanges() ? t('settings.unsaved_changes') : t('settings.settings_synced')"></span>` |
| BI-1442 | 展示 | `x-text` | 8055 | 1 | `plan-4-settings` | `…e-card" @click="scrollSettingsTo('settings-workspace-card')" x-text="t('settings.nav_workspace')"></button>` |
| BI-1443 | 展示 | `x-text` | 8056 | 1 | `plan-4-settings` | `…ettings-ai-api" @click="scrollSettingsTo('settings-ai-api')" x-text="t('settings.nav_model_connections')"></button>` |
| BI-1444 | 展示 | `x-text` | 8057 | 1 | `plan-4-settings` | `…entic-rag" @click="scrollSettingsTo('settings-agentic-rag')" x-text="t('settings.nav_agentic_rag')"></button>` |
| BI-1445 | 展示 | `x-text` | 8058 | 1 | `plan-4-settings` | `…ols="settings-rag" @click="scrollSettingsTo('settings-rag')" x-text="t('settings.nav_retrieval')"></button>` |
| BI-1446 | 展示 | `x-text` | 8059 | 1 | `plan-4-settings` | `…es" @click="scrollSettingsTo('settings-device-preferences')" x-text="t('settings.nav_editor')"></button>` |
| BI-1447 | 展示 | `x-text` | 8060 | 1 | `plan-4-settings` | `…" @click="scrollSettingsTo('settings-creation-preferences')" x-text="t('settings.nav_creation')"></button>` |
| BI-1448 | 展示 | `x-text` | 8061 | 1 | `plan-4-settings` | `…status" @click="scrollSettingsTo('settings-backend-status')" x-text="t('settings.nav_system')"></button>` |
| BI-1449 | 展示 | `x-text` | 8064 | 1 | `plan-4-settings` | `<span class="settings-global-notice-badge" x-text="t('settings.scope_global')"></span>` |
| BI-1450 | 展示 | `x-text` | 8065 | 1 | `plan-4-settings` | `<span x-text="t('settings.global_config_scope')"></span>` |
| BI-1451 | 展示 | `x-text` | 8071 | 1 | `plan-4-settings` | `<h2 class="text-sm font-semibold" style="color: var(--text-primary);" x-text="t('settings.workspace_title')"></h2>` |
| BI-1452 | 展示 | `x-text` | 8072 | 1 | `plan-4-settings` | `<p class="mt-1 text-xs leading-5" style="color: var(--text-tertiary);" x-text="t('settings.workspace_description')"></p>` |
| BI-1453 | 展示 | `x-text` | 8078 | 1 | `plan-4-settings` | `<span class="text-sm font-medium truncate" style="color: var(--text-primary);" x-text="storyProject.name"></span>` |
| BI-1454 | 展示 | `x-text` | 8079 | 1 | `plan-4-settings` | `…t.id" :aria-label="t('project_id') + ': ' + storyProject.id" x-text="storyProject.id"></span>` |
| BI-1455 | 展示 | `x-text` | 8081 | 1 | `plan-4-settings` | `<p class="mt-1 text-xs" style="color: var(--text-tertiary);" x-text="t('settings.workspace_document_count', { count: notes.length })"></p>` |
| BI-1456 | 展示 | `x-text` | 8083 | 1 | `plan-4-settings` | `…ccent-primary); color: white;" @click="openStoryWorkspace()" x-text="t('settings.open_story_workspace')"></button>` |
| BI-1457 | 展示 | `x-text` | 8084 | 1 | `plan-4-settings` | `…olid var(--border-primary);" @click="openStoryTools('jobs')" x-text="t('settings.open_story_tools')"></button>` |
| BI-1458 | 展示 | `x-text` | 8090 | 1 | `plan-4-settings` | `<p class="text-sm font-medium" style="color: var(--text-primary);" x-text="t('settings.no_workspace_project')"></p>` |
| BI-1459 | 展示 | `x-text` | 8091 | 1 | `plan-4-settings` | `<p class="mt-1 text-xs leading-5" style="color: var(--text-tertiary);" x-text="t('settings.no_workspace_project_desc')"></p>` |
| BI-1460 | 展示 | `x-text` | 8092 | 1 | `plan-4-settings` | `…-primary); color: white;" @click="openStoryProjectCreator()" x-text="t('settings.create_workspace_project')"></button>` |
| BI-1461 | 展示 | `x-text` | 8099 | 1 | `plan-4-settings` | `<h2 class="text-sm font-semibold" style="color: var(--text-primary);" x-text="t('settings.ai_api_title')"></h2>` |
| BI-1462 | 展示 | `x-text` | 8100 | 1 | `plan-4-settings` | `<p class="mt-1 text-xs leading-5" style="color: var(--text-tertiary);" x-text="t('settings.ai_api_description')"></p>` |
| BI-1463 | 展示 | `x-text` | 8104 | 1 | `plan-4-settings` | `<dt style="color: var(--text-tertiary);" x-text="t('story.model_status')"></dt>` |
| BI-1464 | 展示 | `x-text` | 8105 | 1 | `plan-4-settings` | `<dd class="mt-0.5 font-medium" style="color: var(--text-primary);" x-text="storyModelStatusLabel(storyModelSettings.status)"></dd>` |
| BI-1465 | 展示 | `x-text` | 8108 | 1 | `plan-4-settings` | `<dt style="color: var(--text-tertiary);" x-text="t('story.model_provider')"></dt>` |
| BI-1466 | 展示 | `x-text` | 8109 | 1 | `plan-4-settings` | `<dd class="mt-0.5 font-medium" style="color: var(--text-primary);" x-text="storyModelProviderLabel(storyModelSettings.provider)"></dd>` |
| BI-1467 | 展示 | `x-text` | 8112 | 1 | `plan-4-settings` | `<dt style="color: var(--text-tertiary);" x-text="t('story.model_name')"></dt>` |
| BI-1468 | 展示 | `x-text` | 8113 | 1 | `plan-4-settings` | `<dd class="mt-0.5 font-medium" style="color: var(--text-primary);" x-text="storyModelSettings.model \|\| t('settings.status_unknown')"></dd>` |
| BI-1469 | 展示 | `x-text` | 8116 | 1 | `plan-4-settings` | `<dt style="color: var(--text-tertiary);" x-text="t('story.model_context_window_label')"></dt>` |
| BI-1470 | 展示 | `x-text` | 8117 | 1 | `plan-4-settings` | `<dd id="settings-ai-context-window" class="mt-0.5 font-medium" style="color: var(--text-primary);" x-text="storyModelContextValueLabel()"></dd>` |
| BI-1471 | 展示 | `x-text` | 8120 | 1 | `plan-4-settings` | `<dt style="color: var(--text-tertiary);" x-text="t('story.model_effective_context_label')"></dt>` |
| BI-1472 | 展示 | `x-text` | 8121 | 1 | `plan-4-settings` | `<dd id="settings-ai-effective-context" class="mt-0.5 font-medium" style="color: var(--text-primary);" x-text="storyModelEffectiveContextLabel()"></dd>` |
| BI-1473 | 展示 | `x-text` | 8125 | 1 | `plan-4-settings` | `<p class="text-xs" style="color: var(--text-secondary);" role="status" x-text="t('settings.global_config_loading')"></p>` |
| BI-1474 | 展示 | `x-text` | 8129 | 1 | `plan-4-settings` | `<p class="text-xs leading-5" style="color: var(--error);" x-text="settingsGlobalConfigError"></p>` |
| BI-1475 | 展示 | `x-text` | 8130 | 1 | `plan-4-settings` | `…--border-primary);" @click="loadSettingsPageConfiguration()" x-text="t('settings.retry_global_config')"></button>` |
| BI-1476 | 展示 | `x-text` | 8136 | 1 | `plan-4-settings` | `<label class="block text-xs font-medium mb-1" for="settings-ai-provider" style="color: var(--text-secondary);" x-text="t('story.model_provider')"></label>` |
| BI-1477 | 展示 | `x-text` | 8138 | 1 | `plan-4-settings` | `<option value="offline" x-text="t('story.provider_offline')"></option>` |
| BI-1478 | 展示 | `x-text` | 8139 | 1 | `plan-4-settings` | `<option value="fake" x-text="t('story.provider_fake')"></option>` |
| BI-1479 | 展示 | `x-text` | 8140 | 1 | `plan-4-settings` | `<option value="openai-compatible" x-text="t('story.provider_openai_compatible')"></option>` |
| BI-1480 | 展示 | `x-text` | 8141 | 1 | `plan-4-settings` | `<option value="openai" x-text="t('story.provider_openai')"></option>` |
| BI-1481 | 展示 | `x-text` | 8142 | 1 | `plan-4-settings` | `<option value="deepseek" x-text="t('story.provider_deepseek')"></option>` |
| BI-1482 | 展示 | `x-text` | 8143 | 1 | `plan-4-settings` | `<option value="glm" x-text="t('story.provider_glm')"></option>` |
| BI-1483 | 展示 | `x-text` | 8144 | 1 | `plan-4-settings` | `<option value="opencode-go" x-text="t('story.provider_opencode_go')"></option>` |
| BI-1484 | 展示 | `x-text` | 8145 | 1 | `plan-4-settings` | `<option value="command-code" x-text="t('story.provider_command_code')"></option>` |
| BI-1485 | 展示 | `x-text` | 8146 | 1 | `plan-4-settings` | `<option value="minimax" x-text="t('story.provider_minimax')"></option>` |
| BI-1486 | 展示 | `x-text` | 8147 | 1 | `plan-4-settings` | `<option value="grok" x-text="t('story.provider_grok')"></option>` |
| BI-1487 | 展示 | `x-text` | 8151 | 1 | `plan-4-settings` | `<label class="block text-xs font-medium mb-1" for="settings-ai-base-url" style="color: var(--text-secondary);" x-text="t('story.model_base_url')"></label>` |
| BI-1488 | 展示 | `x-text` | 8155 | 1 | `plan-4-settings` | `<label class="block text-xs font-medium mb-1" for="settings-ai-model" style="color: var(--text-secondary);" x-text="t('story.model_name')"></label>` |
| BI-1489 | 展示 | `x-text` | 8159 | 1 | `plan-4-settings` | `<option :value="option.value" x-text="option.label"></option>` |
| BI-1490 | 展示 | `x-text` | 8167 | 1 | `plan-4-settings` | `…lick="refreshStoryModels()" :disabled="storyModelModelsBusy" x-text="storyModelModelsBusy ? t('story.models_refreshing') : t('s…` |
| BI-1491 | 展示 | `x-text` | 8168 | 1 | `plan-4-settings` | `<span class="text-[11px]" style="color: var(--text-tertiary);" x-text="storyModelModelsStatus \|\| t('story.models_hint')"></span>` |
| BI-1492 | 展示 | `x-text` | 8170 | 1 | `plan-4-settings` | `<p class="mt-1 text-[11px]" style="color: var(--text-tertiary);" x-text="storyModelContextLabel()"></p>` |
| BI-1493 | 展示 | `x-text` | 8172 | 1 | `plan-4-settings` | `<label class="block text-[11px] font-medium mb-1" for="settings-ai-context-override" style="color: var(--text-secondary);" x-text="t('story.model_context_overri` |
| BI-1494 | 展示 | `x-text` | 8174 | 1 | `plan-4-settings` | `<p class="mt-1 text-[11px] leading-4" style="color: var(--text-tertiary);" x-text="t('story.model_context_override_hint')"></p>` |
| BI-1495 | 展示 | `x-text` | 8177 | 1 | `plan-4-settings` | `<label class="block text-[11px] font-medium mb-1" for="settings-ai-reasoning-effort" style="color: var(--text-secondary);" x-text="t('story.model_reasoning_effo` |
| BI-1496 | 展示 | `x-text` | 8180 | 1 | `plan-4-settings` | `<option :value="option.value" x-text="option.label"></option>` |
| BI-1497 | 展示 | `x-text` | 8183 | 1 | `plan-4-settings` | `<p class="mt-1 text-[11px] leading-4" style="color: var(--text-tertiary);" x-text="storyModelReasoningFallbackLabel()"></p>` |
| BI-1498 | 展示 | `x-text` | 8186 | 1 | `plan-4-settings` | `<p class="text-[11px] leading-4" style="color: var(--text-tertiary);" x-text="storyModelProviderNote()"></p>` |
| BI-1499 | 展示 | `x-text` | 8189 | 1 | `plan-4-settings` | `<label class="block text-xs font-medium mb-1" for="settings-ai-timeout" style="color: var(--text-secondary);" x-text="t('story.model_timeout')"></label>` |
| BI-1500 | 展示 | `x-text` | 8193 | 1 | `plan-4-settings` | `<label class="block text-xs font-medium mb-1" for="settings-ai-key" style="color: var(--text-secondary);" x-text="t('story.api_key')"></label>` |
| BI-1501 | 展示 | `x-text` | 8195 | 1 | `plan-4-settings` | `…pe="checkbox" x-model="storyModelDraft.clear_api_key"> <span x-text="t('story.clear_api_key')"></span></label>` |
| BI-1502 | 展示 | `x-text` | 8199 | 1 | `plan-4-settings` | `<button type="submit" class="rounded px-2.5 py-1.5 text-xs font-medium text-white" style="background: var(--accent-primary);" :disabled="storyModelBusy" x-text=` |
| BI-1503 | 展示 | `x-text` | 8201 | 1 | `plan-4-settings` | `<p class="text-[11px] leading-4" style="color: var(--text-tertiary);" x-text="t('settings.ai_key_storage')"></p>` |
| BI-1504 | 展示 | `x-text` | 8208 | 1 | `plan-4-settings` | `<h2 class="text-sm font-semibold" style="color: var(--text-primary);" x-text="t('settings.agentic_rag_title')"></h2>` |
| BI-1505 | 展示 | `x-text` | 8209 | 1 | `plan-4-settings` | `<p class="mt-1 text-xs leading-5" style="color: var(--text-tertiary);" x-text="t('settings.agentic_rag_description')"></p>` |
| BI-1506 | 展示 | `x-text` | 8213 | 1 | `plan-4-settings` | `<dt style="color: var(--text-tertiary);" x-text="t('settings.agentic_rag_status')"></dt>` |
| BI-1507 | 展示 | `x-text` | 8214 | 1 | `plan-4-settings` | `<dd class="mt-0.5 font-medium" style="color: var(--text-primary);" x-text="storyModelStatusLabel(storyAgenticRagSettings.status)"></dd>` |
| BI-1508 | 展示 | `x-text` | 8217 | 1 | `plan-4-settings` | `<dt style="color: var(--text-tertiary);" x-text="t('settings.agentic_rag_provider')"></dt>` |
| BI-1509 | 展示 | `x-text` | 8218 | 1 | `plan-4-settings` | `<dd class="mt-0.5 font-medium" style="color: var(--text-primary);" x-text="storyModelProviderLabel(storyAgenticRagSettings.provider)"></dd>` |
| BI-1510 | 展示 | `x-text` | 8221 | 1 | `plan-4-settings` | `<dt style="color: var(--text-tertiary);" x-text="t('story.model_name')"></dt>` |
| BI-1511 | 展示 | `x-text` | 8222 | 1 | `plan-4-settings` | `<dd class="mt-0.5 font-medium" style="color: var(--text-primary);" x-text="storyAgenticRagSettings.model \|\| t('settings.status_unknown')"></dd>` |
| BI-1512 | 展示 | `x-text` | 8225 | 1 | `plan-4-settings` | `<dt style="color: var(--text-tertiary);" x-text="t('settings.agentic_rag_context_window')"></dt>` |
| BI-1513 | 展示 | `x-text` | 8226 | 1 | `plan-4-settings` | `<dd id="settings-agentic-rag-context-window" class="mt-0.5 font-medium" style="color: var(--text-primary);" x-text="storyAgenticRagContextLabel()"></dd>` |
| BI-1514 | 展示 | `x-text` | 8229 | 1 | `plan-4-settings` | `<dt style="color: var(--text-tertiary);" x-text="t('settings.agentic_rag_rounds')"></dt>` |
| BI-1515 | 展示 | `x-text` | 8230 | 1 | `plan-4-settings` | `<dd class="mt-0.5 font-medium" style="color: var(--text-primary);" x-text="storyAgenticRagSettings.max_rounds \|\| 2"></dd>` |
| BI-1516 | 展示 | `x-text` | 8234 | 1 | `plan-4-settings` | `<p class="text-xs" style="color: var(--text-secondary);" role="status" x-text="t('settings.global_config_loading')"></p>` |
| BI-1517 | 展示 | `x-text` | 8238 | 1 | `plan-4-settings` | `<p class="text-xs leading-5" style="color: var(--error);" x-text="settingsGlobalConfigError"></p>` |
| BI-1518 | 展示 | `x-text` | 8239 | 1 | `plan-4-settings` | `…--border-primary);" @click="loadSettingsPageConfiguration()" x-text="t('settings.retry_global_config')"></button>` |
| BI-1519 | 展示 | `x-text` | 8246 | 1 | `plan-4-settings` | `<span class="block text-xs font-medium" style="color: var(--text-secondary);" x-text="t('settings.agentic_rag_enabled')"></span>` |
| BI-1520 | 展示 | `x-text` | 8247 | 1 | `plan-4-settings` | `<span class="mt-1 block text-[11px] leading-4" style="color: var(--text-tertiary);" x-text="t('settings.agentic_rag_enabled_desc')"></span>` |
| BI-1521 | 展示 | `x-text` | 8252 | 1 | `plan-4-settings` | `<label class="block text-xs font-medium mb-1" for="settings-agentic-rag-provider" style="color: var(--text-secondary);" x-text="t('settings.agentic_rag_provider` |
| BI-1522 | 展示 | `x-text` | 8254 | 1 | `plan-4-settings` | `<option value="offline" x-text="t('story.provider_offline')"></option>` |
| BI-1523 | 展示 | `x-text` | 8255 | 1 | `plan-4-settings` | `<option value="fake" x-text="t('story.provider_fake')"></option>` |
| BI-1524 | 展示 | `x-text` | 8256 | 1 | `plan-4-settings` | `<option value="openai-compatible" x-text="t('story.provider_openai_compatible')"></option>` |
| BI-1525 | 展示 | `x-text` | 8257 | 1 | `plan-4-settings` | `<option value="openai" x-text="t('story.provider_openai')"></option>` |
| BI-1526 | 展示 | `x-text` | 8258 | 1 | `plan-4-settings` | `<option value="deepseek" x-text="t('story.provider_deepseek')"></option>` |
| BI-1527 | 展示 | `x-text` | 8259 | 1 | `plan-4-settings` | `<option value="glm" x-text="t('story.provider_glm')"></option>` |
| BI-1528 | 展示 | `x-text` | 8260 | 1 | `plan-4-settings` | `<option value="opencode-go" x-text="t('story.provider_opencode_go')"></option>` |
| BI-1529 | 展示 | `x-text` | 8261 | 1 | `plan-4-settings` | `<option value="command-code" x-text="t('story.provider_command_code')"></option>` |
| BI-1530 | 展示 | `x-text` | 8262 | 1 | `plan-4-settings` | `<option value="minimax" x-text="t('story.provider_minimax')"></option>` |
| BI-1531 | 展示 | `x-text` | 8263 | 1 | `plan-4-settings` | `<option value="grok" x-text="t('story.provider_grok')"></option>` |
| BI-1532 | 展示 | `x-text` | 8267 | 1 | `plan-4-settings` | `<label class="block text-xs font-medium mb-1" for="settings-agentic-rag-base-url" style="color: var(--text-secondary);" x-text="t('settings.agentic_rag_base_url` |
| BI-1533 | 展示 | `x-text` | 8271 | 1 | `plan-4-settings` | `<label class="block text-xs font-medium mb-1" for="settings-agentic-rag-model" style="color: var(--text-secondary);" x-text="t('settings.agentic_rag_model')"></` |
| BI-1534 | 展示 | `x-text` | 8275 | 1 | `plan-4-settings` | `<option :value="option.value" x-text="option.label"></option>` |
| BI-1535 | 展示 | `x-text` | 8283 | 1 | `plan-4-settings` | `…Busy" :aria-label="t('settings.agentic_rag_refresh_models')" x-text="storyAgenticRagModelsBusy ? t('story.agentic_rag_models_re…` |
| BI-1536 | 展示 | `x-text` | 8284 | 1 | `plan-4-settings` | `<span class="text-[11px]" style="color: var(--text-tertiary);" x-text="storyAgenticRagModelsStatus \|\| t('settings.agentic_rag_models_hint')"></span>` |
| BI-1537 | 展示 | `x-text` | 8286 | 1 | `plan-4-settings` | `<p class="mt-1 text-[11px]" style="color: var(--text-tertiary);" x-text="storyAgenticRagContextLabel()"></p>` |
| BI-1538 | 展示 | `x-text` | 8289 | 1 | `plan-4-settings` | `<label class="block text-[11px] font-medium mb-1" for="settings-agentic-rag-context-override" style="color: var(--text-secondary);" x-text="t('settings.agentic_` |
| BI-1539 | 展示 | `x-text` | 8291 | 1 | `plan-4-settings` | `<p class="mt-1 text-[11px] leading-4" style="color: var(--text-tertiary);" x-text="t('settings.agentic_rag_context_override_hint')"></p>` |
| BI-1540 | 展示 | `x-text` | 8295 | 1 | `plan-4-settings` | `<label class="block text-xs font-medium mb-1" for="settings-agentic-rag-timeout" style="color: var(--text-secondary);" x-text="t('settings.agentic_rag_timeout')` |
| BI-1541 | 展示 | `x-text` | 8299 | 1 | `plan-4-settings` | `<label class="block text-xs font-medium mb-1" for="settings-agentic-rag-output" style="color: var(--text-secondary);" x-text="t('settings.agentic_rag_max_output` |
| BI-1542 | 展示 | `x-text` | 8304 | 1 | `plan-4-settings` | `<label class="block text-xs font-medium mb-1" for="settings-agentic-rag-key" style="color: var(--text-secondary);" x-text="t('settings.agentic_rag_api_key')"></` |
| BI-1543 | 展示 | `x-text` | 8306 | 1 | `plan-4-settings` | `…heckbox" x-model="storyAgenticRagDraft.clear_api_key"> <span x-text="t('settings.agentic_rag_clear_api_key')"></span></label>` |
| BI-1544 | 展示 | `x-text` | 8309 | 1 | `plan-4-settings` | `…AgenticRagBusy" :aria-label="t('settings.agentic_rag_save')" x-text="storyAgenticRagBusy ? t('common.saving') : t('settings.age…` |
| BI-1545 | 展示 | `x-text` | 8311 | 1 | `plan-4-settings` | `<p class="text-[11px] leading-4" style="color: var(--text-tertiary);" x-text="t('settings.agentic_rag_key_storage')"></p>` |
| BI-1546 | 展示 | `x-text` | 8318 | 1 | `plan-4-settings` | `<h2 class="text-sm font-semibold" style="color: var(--text-primary);" x-text="t('settings.rag_title')"></h2>` |
| BI-1547 | 展示 | `x-text` | 8319 | 1 | `plan-4-settings` | `<p class="mt-1 text-xs leading-5" style="color: var(--text-tertiary);" x-text="t('settings.rag_description')"></p>` |
| BI-1548 | 展示 | `x-text` | 8322 | 1 | `plan-4-settings` | `<p class="text-xs" style="color: var(--text-secondary);" role="status" x-text="t('settings.global_config_loading')"></p>` |
| BI-1549 | 展示 | `x-text` | 8326 | 1 | `plan-4-settings` | `<p class="text-xs leading-5" style="color: var(--error);" x-text="settingsGlobalConfigError"></p>` |
| BI-1550 | 展示 | `x-text` | 8327 | 1 | `plan-4-settings` | `…--border-primary);" @click="loadSettingsPageConfiguration()" x-text="t('settings.retry_global_config')"></button>` |
| BI-1551 | 展示 | `x-text` | 8334 | 1 | `plan-4-settings` | `<span class="block text-xs font-medium" style="color: var(--text-secondary);" x-text="t('settings.rag_enabled')"></span>` |
| BI-1552 | 展示 | `x-text` | 8335 | 1 | `plan-4-settings` | `<span class="mt-1 block text-[11px] leading-4" style="color: var(--text-tertiary);" x-text="t('settings.rag_enabled_desc')"></span>` |
| BI-1553 | 展示 | `x-text` | 8340 | 1 | `plan-4-settings` | `<label class="block text-xs font-medium mb-1" for="settings-rag-max-results" style="color: var(--text-secondary);" x-text="t('settings.rag_max_results')"></labe` |
| BI-1554 | 展示 | `x-text` | 8346 | 1 | `plan-4-settings` | `<span class="block text-xs font-medium" style="color: var(--text-secondary);" x-text="t('settings.rag_include_story_data')"></span>` |
| BI-1555 | 展示 | `x-text` | 8347 | 1 | `plan-4-settings` | `<span class="mt-1 block text-[11px] leading-4" style="color: var(--text-tertiary);" x-text="t('settings.rag_include_story_data_desc')"></span>` |
| BI-1556 | 展示 | `x-text` | 8351 | 1 | `plan-4-settings` | `<label class="block text-xs font-medium mb-1" for="settings-rag-mode" style="color: var(--text-secondary);" x-text="t('settings.rag_retrieval_mode')"></label>` |
| BI-1557 | 展示 | `x-text` | 8353 | 1 | `plan-4-settings` | `<option value="hybrid" x-text="t('settings.rag_mode_hybrid')"></option>` |
| BI-1558 | 展示 | `x-text` | 8354 | 1 | `plan-4-settings` | `<option value="lexical" x-text="t('settings.rag_mode_lexical')"></option>` |
| BI-1559 | 展示 | `x-text` | 8358 | 1 | `plan-4-settings` | `<label class="block text-xs" style="color: var(--text-secondary);"><span class="block font-medium mb-1" x-text="t('settings.rag_weight_lexical')"></span><input ` |
| BI-1560 | 展示 | `x-text` | 8359 | 1 | `plan-4-settings` | `<label class="block text-xs" style="color: var(--text-secondary);"><span class="block font-medium mb-1" x-text="t('settings.rag_weight_dense')"></span><input ty` |
| BI-1561 | 展示 | `x-text` | 8360 | 1 | `plan-4-settings` | `<label class="block text-xs" style="color: var(--text-secondary);"><span class="block font-medium mb-1" x-text="t('settings.rag_weight_graph')"></span><input ty` |
| BI-1562 | 展示 | `x-text` | 8363 | 2 | `plan-4-settings` | `<div class="flex items-center justify-between gap-3"><dt style="color: var(--text-tertiary);" x-text="t('settings.rag_retrieval_mode')"></dt><dd style="color: v` |
| BI-1563 | 展示 | `x-text` | 8364 | 2 | `plan-4-settings` | `<div class="flex items-center justify-between gap-3"><dt style="color: var(--text-tertiary);" x-text="t('settings.rag_index_scope')"></dt><dd style="color: var(` |
| BI-1564 | 展示 | `x-text` | 8365 | 2 | `plan-4-settings` | `<div class="flex items-center justify-between gap-3"><dt style="color: var(--text-tertiary);" x-text="t('settings.rag_cjk_support')"></dt><dd style="color: var(` |
| BI-1565 | 展示 | `x-text` | 8366 | 2 | `plan-4-settings` | `<div class="flex items-center justify-between gap-3"><dt style="color: var(--text-tertiary);" x-text="t('settings.rag_graph_dimension')"></dt><dd style="color: ` |
| BI-1566 | 展示 | `x-text` | 8369 | 1 | `plan-4-settings` | `<button type="submit" class="rounded px-2.5 py-1.5 text-xs font-medium text-white" style="background: var(--accent-primary);" :disabled="storyRagBusy" x-text="s` |
| BI-1567 | 展示 | `x-text` | 8377 | 1 | `plan-4-settings` | `<h2 class="text-sm font-semibold" style="color: var(--text-primary);" x-text="t('settings.embedding_title')"></h2>` |
| BI-1568 | 展示 | `x-text` | 8378 | 1 | `plan-4-settings` | `<p class="mt-1 text-xs leading-5" style="color: var(--text-tertiary);" x-text="t('settings.embedding_description')"></p>` |
| BI-1569 | 展示 | `x-text` | 8381 | 1 | `plan-4-settings` | `<p class="text-xs" style="color: var(--text-secondary);" role="status" x-text="t('settings.global_config_loading')"></p>` |
| BI-1570 | 展示 | `x-text` | 8385 | 1 | `plan-4-settings` | `<p class="text-xs leading-5" style="color: var(--error);" x-text="settingsGlobalConfigError"></p>` |
| BI-1571 | 展示 | `x-text` | 8386 | 1 | `plan-4-settings` | `…--border-primary);" @click="loadSettingsPageConfiguration()" x-text="t('settings.retry_global_config')"></button>` |
| BI-1572 | 展示 | `x-text` | 8392 | 1 | `plan-4-settings` | `<label class="block text-xs font-medium mb-1" for="settings-embedding-provider" style="color: var(--text-secondary);" x-text="t('settings.embedding_provider')">` |
| BI-1573 | 展示 | `x-text` | 8394 | 1 | `plan-4-settings` | `<option value="builtin-local" x-text="t('settings.embedding_provider_builtin')"></option>` |
| BI-1574 | 展示 | `x-text` | 8395 | 1 | `plan-4-settings` | `<option value="openai-compatible" x-text="t('settings.embedding_provider_openai_compatible')"></option>` |
| BI-1575 | 展示 | `x-text` | 8400 | 1 | `plan-4-settings` | `<label class="block text-xs font-medium mb-1" for="settings-embedding-base-url" style="color: var(--text-secondary);" x-text="t('settings.embedding_base_url')">` |
| BI-1576 | 展示 | `x-text` | 8404 | 1 | `plan-4-settings` | `<label class="block text-xs font-medium mb-1" for="settings-embedding-model" style="color: var(--text-secondary);" x-text="t('settings.embedding_model')"></labe` |
| BI-1577 | 展示 | `x-text` | 8410 | 1 | `plan-4-settings` | `<label class="block text-xs font-medium mb-1" for="settings-embedding-timeout" style="color: var(--text-secondary);" x-text="t('settings.embedding_timeout')"></` |
| BI-1578 | 展示 | `x-text` | 8414 | 1 | `plan-4-settings` | `<label class="block text-xs font-medium mb-1" for="settings-embedding-key" style="color: var(--text-secondary);" x-text="t('settings.embedding_api_key')"></labe` |
| BI-1579 | 展示 | `x-text` | 8416 | 1 | `plan-4-settings` | `…ed="storyEmbeddingDraft.provider === 'builtin-local'"> <span x-text="t('settings.embedding_clear_api_key')"></span></label>` |
| BI-1580 | 展示 | `x-text` | 8420 | 2 | `plan-4-settings` | `<span><span x-text="t('settings.embedding_status')"></span> · <strong style="color: var(--text-primary);" x-text="storyEmbeddingSettings.status === 'ready' ? t(` |
| BI-1581 | 展示 | `x-text` | 8421 | 1 | `plan-4-settings` | `<button type="submit" class="btn btn-primary btn-sm" :disabled="storyEmbeddingBusy" x-text="storyEmbeddingBusy ? t('common.saving') : t('settings.save_embedding` |
| BI-1582 | 展示 | `x-text` | 8423 | 1 | `plan-4-settings` | `<p class="text-[11px] leading-4" style="color: var(--text-tertiary);" x-text="t('settings.embedding_key_storage')"></p>` |
| BI-1583 | 展示 | `x-text` | 8430 | 1 | `plan-4-settings` | `<h2 class="text-sm font-semibold" style="color: var(--text-primary);" x-text="t('settings.reranker_title')"></h2>` |
| BI-1584 | 展示 | `x-text` | 8431 | 1 | `plan-4-settings` | `<p class="mt-1 text-xs leading-5" style="color: var(--text-tertiary);" x-text="t('settings.reranker_description')"></p>` |
| BI-1585 | 展示 | `x-text` | 8435 | 1 | `plan-4-settings` | `<label class="block text-xs font-medium mb-1" for="settings-reranker-provider" style="color: var(--text-secondary);" x-text="t('settings.reranker_provider')"></` |
| BI-1586 | 展示 | `x-text` | 8437 | 1 | `plan-4-settings` | `<option value="builtin-local" x-text="t('settings.reranker_provider_builtin')"></option>` |
| BI-1587 | 展示 | `x-text` | 8438 | 1 | `plan-4-settings` | `<option value="openai-compatible" x-text="t('settings.reranker_provider_openai_compatible')"></option>` |
| BI-1588 | 展示 | `x-text` | 8442 | 1 | `plan-4-settings` | `<div><label class="block text-xs font-medium mb-1" for="settings-reranker-base-url" style="color: var(--text-secondary);" x-text="t('settings.reranker_base_url'` |
| BI-1589 | 展示 | `x-text` | 8443 | 1 | `plan-4-settings` | `<div><label class="block text-xs font-medium mb-1" for="settings-reranker-model" style="color: var(--text-secondary);" x-text="t('settings.reranker_model')"></l` |
| BI-1590 | 展示 | `x-text` | 8446 | 1 | `plan-4-settings` | `<div><label class="block text-xs font-medium mb-1" for="settings-reranker-timeout" style="color: var(--text-secondary);" x-text="t('settings.reranker_timeout')"` |
| BI-1591 | 展示 | `x-text` | 8447 | 2 | `plan-4-settings` | `<div><label class="block text-xs font-medium mb-1" for="settings-reranker-key" style="color: var(--text-secondary);" x-text="t('settings.reranker_api_key')"></l` |
| BI-1592 | 展示 | `x-text` | 8449 | 3 | `plan-4-settings` | `<div class="flex items-center justify-between gap-2 text-[11px]" style="color: var(--text-tertiary);"><span><span x-text="t('settings.reranker_status')"></span>` |
| BI-1593 | 展示 | `x-text` | 8450 | 1 | `plan-4-settings` | `<p class="text-[11px] leading-4" style="color: var(--text-tertiary);" x-text="t('settings.reranker_key_storage')"></p>` |
| BI-1594 | 展示 | `x-text` | 8456 | 1 | `plan-4-settings` | `<h2 class="text-sm font-semibold" style="color: var(--text-primary);" x-text="t('settings.device_title')"></h2>` |
| BI-1595 | 展示 | `x-text` | 8457 | 1 | `plan-4-settings` | `<p class="mt-1 text-xs leading-5" style="color: var(--text-tertiary);" x-text="t('settings.device_description')"></p>` |
| BI-1596 | 展示 | `x-text` | 8461 | 1 | `plan-4-settings` | `<label class="block text-xs font-medium mb-2" style="color: var(--text-secondary);" x-text="t('theme.title')">Theme</label>` |
| BI-1597 | 展示 | `x-text` | 8469 | 1 | `plan-4-settings` | `<option :value="theme.id" :selected="theme.id === currentTheme" x-text="theme.name"></option>` |
| BI-1598 | 展示 | `x-text` | 8476 | 1 | `plan-4-settings` | `<label class="block text-xs font-medium mb-2" style="color: var(--text-secondary);" x-text="t('language.title')">Language</label>` |
| BI-1599 | 展示 | `x-text` | 8484 | 1 | `plan-4-settings` | `<option :value="loc.code" :selected="loc.code === currentLocale" x-text="loc.flag + ' ' + loc.name + (loc.storyide_ready ? '' : ' · ' + t('language.fallback_lab` |
| BI-1600 | 展示 | `x-text` | 8492 | 1 | `plan-4-settings` | `<span class="text-xs font-medium flex-1 min-w-0" style="color: var(--text-secondary);" x-text="t('syntax_highlight.title')"></span>` |
| BI-1601 | 展示 | `x-text` | 8510 | 1 | `plan-4-settings` | `<p class="text-xs mt-1" style="color: var(--text-tertiary);" x-text="t('syntax_highlight.description')"></p>` |
| BI-1602 | 展示 | `x-text` | 8516 | 1 | `plan-4-settings` | `<span class="text-xs font-medium flex-1 min-w-0" style="color: var(--text-secondary);" x-text="t('settings.readable_line_length')"></span>` |
| BI-1603 | 展示 | `x-text` | 8534 | 1 | `plan-4-settings` | `<p class="text-xs mt-1" style="color: var(--text-tertiary);" x-text="t('settings.readable_line_length_desc')"></p>` |
| BI-1604 | 展示 | `x-text` | 8540 | 1 | `plan-4-settings` | `<span class="text-xs font-medium flex-1 min-w-0" style="color: var(--text-secondary);" x-text="t('settings.hide_underscore_folders')"></span>` |
| BI-1605 | 展示 | `x-text` | 8558 | 1 | `plan-4-settings` | `<p class="text-xs mt-1" style="color: var(--text-tertiary);" x-text="t('settings.hide_underscore_folders_desc')"></p>` |
| BI-1606 | 展示 | `x-text` | 8564 | 1 | `plan-4-settings` | `<span class="text-xs font-medium flex-1 min-w-0" style="color: var(--text-secondary);" x-text="t('settings.tab_inserts_tab')"></span>` |
| BI-1607 | 展示 | `x-text` | 8582 | 1 | `plan-4-settings` | `<p class="text-xs mt-1" style="color: var(--text-tertiary);" x-text="t('settings.tab_inserts_tab_desc')"></p>` |
| BI-1608 | 展示 | `x-text` | 8589 | 1 | `plan-4-settings` | `<h2 class="text-sm font-semibold" style="color: var(--text-primary);" x-text="t('settings.creation_title')"></h2>` |
| BI-1609 | 展示 | `x-text` | 8590 | 1 | `plan-4-settings` | `<p class="mt-1 text-xs leading-5" style="color: var(--text-tertiary);" x-text="t('settings.creation_description')"></p>` |
| BI-1610 | 展示 | `x-text` | 8594 | 1 | `plan-4-settings` | `<label class="block text-xs font-medium mb-2" style="color: var(--text-secondary);" x-text="t('settings.new_button_action')"></label>` |
| BI-1611 | 展示 | `x-text` | 8601 | 1 | `plan-4-settings` | `<option value="chooser"  x-text="t('settings.new_button_option_chooser')"></option>` |
| BI-1612 | 展示 | `x-text` | 8602 | 1 | `plan-4-settings` | `<option value="chapter"  x-text="t('settings.new_button_option_chapter')"></option>` |
| BI-1613 | 展示 | `x-text` | 8603 | 1 | `plan-4-settings` | `<option value="project"  x-text="t('settings.new_button_option_project')"></option>` |
| BI-1614 | 展示 | `x-text` | 8604 | 1 | `plan-4-settings` | `<option value="note"     x-text="t('settings.new_button_option_note')"></option>` |
| BI-1615 | 展示 | `x-text` | 8605 | 1 | `plan-4-settings` | `<option value="folder"   x-text="t('settings.new_button_option_folder')"></option>` |
| BI-1616 | 展示 | `x-text` | 8606 | 1 | `plan-4-settings` | `<option value="template" x-text="t('settings.new_button_option_template')"></option>` |
| BI-1617 | 展示 | `x-text` | 8607 | 1 | `plan-4-settings` | `<option value="drawing"  x-text="t('settings.new_button_option_drawing')"></option>` |
| BI-1618 | 展示 | `x-text` | 8609 | 1 | `plan-4-settings` | `<p class="text-xs mt-1" style="color: var(--text-tertiary);" x-text="t('settings.new_button_action_desc')"></p>` |
| BI-1619 | 展示 | `x-text` | 8614 | 1 | `plan-4-settings` | `<span class="text-xs font-medium flex-1 min-w-0" style="color: var(--text-secondary);" x-text="t('settings.auto_fill_note_title')"></span>` |
| BI-1620 | 展示 | `x-text` | 8632 | 1 | `plan-4-settings` | `<p class="text-xs mt-1" style="color: var(--text-tertiary);" x-text="t('settings.auto_fill_note_title_desc')"></p>` |
| BI-1621 | 展示 | `x-text` | 8637 | 1 | `plan-4-settings` | `<span class="text-xs font-medium flex-1 min-w-0" style="color: var(--text-secondary);" x-text="t('settings.smart_scroll_sync')"></span>` |
| BI-1622 | 展示 | `x-text` | 8655 | 1 | `plan-4-settings` | `<p class="text-xs mt-1" style="color: var(--text-tertiary);" x-text="t('settings.smart_scroll_sync_desc')"></p>` |
| BI-1623 | 展示 | `x-text` | 8663 | 1 | `plan-4-settings` | `<h2 class="text-sm font-semibold" style="color: var(--text-primary);" x-text="t('settings.backend_title')"></h2>` |
| BI-1624 | 展示 | `x-text` | 8664 | 1 | `plan-4-settings` | `<p class="mt-1 text-xs leading-5" style="color: var(--text-tertiary);" x-text="t('settings.backend_description')"></p>` |
| BI-1625 | 展示 | `x-text` | 8666 | 1 | `plan-4-settings` | `<span class="text-[10px] uppercase tracking-wide" style="color: var(--text-tertiary);" x-text="settingsBackendState === 'ready' ? t('settings.backend_ready') : ` |
| BI-1626 | 展示 | `x-text` | 8669 | 1 | `plan-4-settings` | `<p class="text-xs" style="color: var(--text-secondary);" role="status" x-text="t('settings.backend_loading_desc')"></p>` |
| BI-1627 | 展示 | `x-text` | 8673 | 1 | `plan-4-settings` | `<p class="text-xs leading-5" style="color: var(--error);" x-text="settingsBackendError \|\| t('settings.backend_unavailable')"></p>` |
| BI-1628 | 展示 | `x-text` | 8674 | 1 | `plan-4-settings` | `…olid var(--border-primary);" @click="retrySettingsBackend()" x-text="t('settings.retry_backend')"></button>` |
| BI-1629 | 展示 | `x-text` | 8679 | 2 | `plan-4-settings` | `<div class="flex items-center justify-between gap-3"><dt style="color: var(--text-tertiary);" x-text="t('settings.backend_version')"></dt><dd class="font-mono" ` |
| BI-1630 | 展示 | `x-text` | 8680 | 2 | `plan-4-settings` | `<div class="flex items-center justify-between gap-3"><dt style="color: var(--text-tertiary);" x-text="t('settings.backend_search')"></dt><dd style="color: var(-` |
| BI-1631 | 展示 | `x-text` | 8681 | 2 | `plan-4-settings` | `<div class="flex items-center justify-between gap-3"><dt style="color: var(--text-tertiary);" x-text="t('settings.backend_autosave')"></dt><dd style="color: var` |
| BI-1632 | 展示 | `x-text` | 8682 | 2 | `plan-4-settings` | `<div class="flex items-center justify-between gap-3"><dt style="color: var(--text-tertiary);" x-text="t('settings.backend_upload')"></dt><dd style="color: var(-` |
| BI-1633 | 展示 | `x-text` | 8683 | 2 | `plan-4-settings` | `<div class="flex items-center justify-between gap-3"><dt style="color: var(--text-tertiary);" x-text="t('settings.backend_auth')"></dt><dd style="color: var(--t` |
| BI-1634 | 展示 | `x-text` | 8684 | 2 | `plan-4-settings` | `<div class="flex items-center justify-between gap-3"><dt style="color: var(--text-tertiary);" x-text="t('settings.backend_plugins')"></dt><dd style="color: var(` |
| BI-1635 | 展示 | `x-text` | 8691 | 1 | `plan-4-settings` | `<label class="block text-xs font-medium mb-2" style="color: var(--text-secondary);" x-text="t('settings.account')"></label>` |
| BI-1636 | 展示 | `x-text` | 8699 | 1 | `plan-4-settings` | `x-text="'🔒 ' + t('settings.logout')"` |
| BI-1637 | 展示 | `x-text` | 8709 | 2 | `plan-4-settings` | `<span x-text="notes.length"></span> <span x-text="notes.length === 1 ? t('homepage.note_singular') : t('homepage.note_plural')"></span>` |
| BI-1638 | 展示 | `x-text` | 8711 | 1 | `plan-4-settings` | `<span x-text="'v' + appVersion"></span>` |
| BI-1639 | 展示 | `x-text` | 8753 | 1 | `plan-3b-story-panels` | `<span x-text="noteStats ? noteStats.words.toLocaleString() + ' ' + t('stats.words') : ''"></span>` |
| BI-1640 | 展示 | `x-text` | 8755 | 1 | `plan-3b-story-panels` | `<span x-text="noteStats ? t('stats.reading_time', { minutes: noteStats.reading_time_minutes }) : ''"></span>` |
| BI-1641 | 展示 | `x-text` | 8758 | 1 | `plan-3b-story-panels` | `<span x-show="!(storyTaskDockOpen \|\| statsExpanded)" class="story-task-dock-label story-task-dock-label-compact" x-text="t('story.task_dock')"></span>` |
| BI-1642 | 展示 | `x-text` | 8761 | 1 | `plan-3b-story-panels` | `<span class="story-task-dock-state" x-text="storyTaskDockHeadline()"></span>` |
| BI-1643 | 展示 | `x-text` | 8772 | 1 | `plan-3b-story-panels` | `<span class="sr-only" x-text="(storyTaskDockOpen \|\| statsExpanded) ? t('story.hide_details') : t('story.show_details')"></span>` |
| BI-1644 | 展示 | `x-text` | 8788 | 1 | `plan-3b-story-panels` | `<span x-text="t('story.task_dock')"></span>` |
| BI-1645 | 展示 | `x-text` | 8801 | 1 | `plan-3b-story-panels` | `<span x-text="t('stats.title')"></span>` |
| BI-1646 | 展示 | `x-text` | 8813 | 1 | `plan-3b-story-panels` | `<div class="story-task-dock-stat-label" x-text="item.label"></div>` |
| BI-1647 | 展示 | `x-text` | 8814 | 1 | `plan-3b-story-panels` | `<div class="story-task-dock-stat-value" x-text="item.value"></div>` |
| BI-1648 | 展示 | `x-text` | 8822 | 1 | `plan-3b-story-panels` | `<span class="block font-semibold" style="color: var(--text-primary);" x-text="t('story.canon_changes')"></span>` |
| BI-1649 | 展示 | `x-text` | 8823 | 1 | `plan-3b-story-panels` | `<span style="color: var(--text-secondary);" x-text="storyProposals.length ? t('story.pending_canon_changes', { count: storyProposals.length }) : t('story.no_pen` |
| BI-1650 | 展示 | `x-text` | 8826 | 1 | `plan-3b-story-panels` | `<span class="block font-semibold" style="color: var(--text-primary);" x-text="t('story.deterministic_checks')"></span>` |
| BI-1651 | 展示 | `x-text` | 8827 | 1 | `plan-3b-story-panels` | `<span style="color: var(--text-secondary);" x-text="storyDiagnostics.length ? t('story.findings_count_short', { count: storyDiagnostics.length }) : t('story.run` |
| BI-1652 | 展示 | `x-text` | 8830 | 1 | `plan-3b-story-panels` | `<span class="block font-semibold" style="color: var(--text-primary);" x-text="t('story.story_control')"></span>` |
| BI-1653 | 展示 | `x-text` | 8831 | 1 | `plan-3b-story-panels` | `<span style="color: var(--text-secondary);" x-text="storyCommits.length ? t('story.checkpoint_count', { count: storyCommits.length }) : t('story.create_checkpoi` |
| BI-1654 | 展示 | `x-text` | 8834 | 1 | `plan-3b-story-panels` | `<span class="block font-semibold" style="color: var(--text-primary);" x-text="t('story.tool_jobs')"></span>` |
| BI-1655 | 展示 | `x-text` | 8835 | 1 | `plan-3b-story-panels` | `<span style="color: var(--text-secondary);" x-text="storyJobs.length ? t('story.jobs_count_short', { count: storyJobs.length }) : t('story.open_tools')"></span>` |
| BI-1656 | 展示 | `x-text` | 8839 | 1 | `plan-3b-story-panels` | `<span x-text="t('story.canon_change_count', { count: storyProposals.length })"></span>` |
| BI-1657 | 展示 | `x-text` | 8840 | 1 | `plan-3b-story-panels` | `<span x-text="t('story.checks_stat', { count: storyDiagnostics.length })"></span>` |
| BI-1658 | 展示 | `x-text` | 8841 | 1 | `plan-3b-story-panels` | `<span x-text="t('story.checkpoints_stat', { count: storyCommits.length })"></span>` |
| BI-1659 | 展示 | `x-text` | 8844 | 1 | `plan-3b-story-panels` | `<span x-text="t('story.canon_changes_note')"></span>` |
| BI-1660 | 展示 | `x-text` | 8862 | 1 | `plan-3b-story-panels` | `<div class="graph-toolbar-eyebrow" x-text="t('graph.title')"></div>` |
| BI-1661 | 展示 | `x-text` | 8863 | 1 | `plan-3b-story-panels` | `<div class="graph-toolbar-title" x-text="graphFocusMode === 'references' ? t('graph.mode_references') : t('graph.mode_network')"></div>` |
| BI-1662 | 展示 | `x-text` | 8866 | 1 | `plan-3b-story-panels` | `…ck="graphFocusMode = 'network'; graphRoot = ''; initGraph()" x-text="t('graph.mode_network')"></button>` |
| BI-1663 | 展示 | `x-text` | 8867 | 1 | `plan-3b-story-panels` | `…aphFocusMode === 'references'" @click="openReferenceGraph()" x-text="t('graph.mode_references')"></button>` |
| BI-1664 | 展示 | `x-text` | 8869 | 1 | `plan-3b-story-panels` | `<label class="sr-only" for="graph-view-select" x-text="t('graph.view')"></label>` |
| BI-1665 | 展示 | `x-text` | 8871 | 1 | `plan-3b-story-panels` | `<option value="documents" x-text="t('graph.view_documents')"></option>` |
| BI-1666 | 展示 | `x-text` | 8872 | 1 | `plan-3b-story-panels` | `<option value="story" x-text="t('graph.view_story')"></option>` |
| BI-1667 | 展示 | `x-text` | 8873 | 1 | `plan-3b-story-panels` | `<option value="unified" x-text="t('graph.view_unified')"></option>` |
| BI-1668 | 展示 | `x-text` | 8874 | 1 | `plan-3b-story-panels` | `<option value="rag" x-text="t('graph.view_rag')"></option>` |
| BI-1669 | 展示 | `x-text` | 8883 | 1 | `plan-3b-story-panels` | `<button type="button" class="graph-toolbar-reload" @click="initGraph()" x-text="t('graph.reload')"></button>` |
| BI-1670 | 展示 | `x-text` | 8886 | 1 | `plan-3b-story-panels` | `<span class="graph-legend-item"><span class="graph-legend-dot" style="background: var(--accent-primary);"></span><span x-text="t('graph.legend_document')"></spa` |
| BI-1671 | 展示 | `x-text` | 8887 | 1 | `plan-3b-story-panels` | `<span class="graph-legend-item"><span class="graph-legend-dot" style="background: var(--accent-secondary);"></span><span x-text="t('graph.legend_story')"></span` |
| BI-1672 | 展示 | `x-text` | 8888 | 1 | `plan-3b-story-panels` | `<span class="graph-toolbar-hint" x-text="t('graph.click_hint')"></span>` |
| BI-1673 | 展示 | `x-text` | 8890 | 1 | `plan-3b-story-panels` | `<p x-show="graphError" x-cloak class="mt-1 px-1 text-xs" style="color: var(--error);" role="alert" x-text="graphError"></p>` |
| BI-1674 | 展示 | `x-text` | 8900 | 1 | `plan-3b-story-panels` | `<p x-text="t('story.loading_graph')"></p>` |
| BI-1675 | 展示 | `x-text` | 8905 | 1 | `plan-3b-story-panels` | `<span x-text="t('graph.source_list')"></span>` |
| BI-1676 | 展示 | `x-text` | 8906 | 1 | `plan-3b-story-panels` | `<span x-text="(graphData?.nodes \|\| []).length"></span>` |
| BI-1677 | 展示 | `x-text` | 8911 | 1 | `plan-3b-story-panels` | `<span class="graph-source-item-type" x-text="graphNodeTypeLabel(node.type)"></span>` |
| BI-1678 | 展示 | `x-text` | 8912 | 1 | `plan-3b-story-panels` | `<span class="graph-source-item-label" x-text="node.label \|\| node.id"></span>` |
| BI-1679 | 展示 | `x-text` | 8921 | 1 | `plan-3b-story-panels` | `<div class="text-xs font-semibold uppercase tracking-wide" style="color: var(--text-tertiary);" x-text="t('graph.mode_references')"></div>` |
| BI-1680 | 展示 | `x-text` | 8922 | 1 | `plan-3b-story-panels` | `<div class="mt-1 truncate text-sm font-semibold" style="color: var(--text-primary);" x-text="graphSelectedNode()?.label \|\| t('backlinks.select_note')"></div>` |
| BI-1681 | 展示 | `x-text` | 8924 | 1 | `plan-3b-story-panels` | `<span class="shrink-0 rounded-full px-2 py-1 text-xs" style="background: var(--accent-light); color: var(--accent-primary);" x-text="t('backlinks.incoming_count` |
| BI-1682 | 展示 | `x-text` | 8926 | 1 | `plan-3b-story-panels` | `<p class="mt-2 text-xs leading-5" style="color: var(--text-secondary);" x-text="t('backlinks.graph_description')"></p>` |
| BI-1683 | 展示 | `x-text` | 8929 | 1 | `plan-3b-story-panels` | `<div x-show="graphNodeReferencesLoading" class="py-8 text-center text-sm" style="color: var(--text-secondary);" role="status" x-text="t('common.loading')"></div` |
| BI-1684 | 展示 | `x-text` | 8930 | 1 | `plan-3b-story-panels` | `<div x-show="graphNodeReferencesError" x-cloak class="rounded p-3 text-xs" style="color: var(--error); border: 1px solid var(--error);" role="alert" x-text="gra` |
| BI-1685 | 展示 | `x-text` | 8933 | 1 | `plan-3b-story-panels` | `<div class="px-1 text-xs font-semibold" style="color: var(--text-tertiary);" x-text="t('backlinks.incoming')"></div>` |
| BI-1686 | 展示 | `x-text` | 8937 | 1 | `plan-3b-story-panels` | `<span class="truncate text-sm font-medium" style="color: var(--text-primary);" x-text="item.name"></span>` |
| BI-1687 | 展示 | `x-text` | 8938 | 1 | `plan-3b-story-panels` | `<span class="shrink-0 text-[11px]" style="color: var(--text-tertiary);" x-text="item.referenceType"></span>` |
| BI-1688 | 展示 | `x-text` | 8941 | 1 | `plan-3b-story-panels` | `<div class="mt-1 truncate text-xs" style="color: var(--text-secondary);" x-text="'L' + reference.line_number + ' · ' + reference.context"></div>` |
| BI-1689 | 展示 | `x-text` | 8947 | 1 | `plan-3b-story-panels` | `…-text-secondary); border: 1px dashed var(--border-primary);" x-text="t('backlinks.no_backlinks')"></div>` |
| BI-1690 | 展示 | `x-text` | 8976 | 1 | `plan-2-workspace` | `<h1 class="text-2xl font-bold mb-2" style="color: var(--text-primary);" x-text="t('story.project_required')"></h1>` |
| BI-1691 | 展示 | `x-text` | 8977 | 1 | `plan-2-workspace` | `<p class="max-w-md mb-6" style="color: var(--text-secondary);" x-text="t('story.project_entry_description')"></p>` |
| BI-1692 | 展示 | `x-text` | 8978 | 1 | `plan-2-workspace` | `<button type="button" class="btn btn-primary btn-lg" @click="openStoryProjectCreator()" x-text="t('story.create_open_project')"></button>` |
| BI-1693 | 展示 | `x-text` | 8988 | 1 | `plan-2-workspace` | `<h2 class="text-2xl font-bold mb-2" style="color: var(--text-primary);" x-text="t('homepage.no_notes_title')"></h2>` |
| BI-1694 | 展示 | `x-text` | 8989 | 1 | `plan-2-workspace` | `<p class="mb-6" style="color: var(--text-secondary);" x-text="t('homepage.no_notes_desc')"></p>` |
| BI-1695 | 展示 | `x-text` | 8994 | 1 | `plan-2-workspace` | `<span x-text="t('sidebar.new_button')"></span>` |
| BI-1696 | 展示 | `x-text` | 9008 | 1 | `plan-2-workspace` | `…appName === 'StoryIDE'}" style="color: var(--text-primary);" x-text="appName"></h1>` |
| BI-1697 | 展示 | `x-text` | 9009 | 1 | `plan-2-workspace` | `<p class="text-lg" style="color: var(--text-secondary);" x-text="t('app.tagline')"></p>` |
| BI-1698 | 展示 | `x-text` | 9015 | 2 | `plan-2-workspace` | `<span><strong x-text="t('demo.title') + ':'"></strong> <span x-text="t('demo.warning')"></span></span>` |
| BI-1699 | 展示 | `x-text` | 9033 | 1 | `plan-2-workspace` | `x-text="crumb.name"` |
| BI-1700 | 展示 | `x-text` | 9045 | 1 | `plan-2-workspace` | `<span x-text="homepageNotes().length"></span>` |
| BI-1701 | 展示 | `x-text` | 9046 | 1 | `plan-2-workspace` | `<span x-text="homepageNotes().length === 1 ? t('homepage.note_singular') : t('homepage.note_plural')"></span>` |
| BI-1702 | 展示 | `x-text` | 9049 | 1 | `plan-2-workspace` | `<span x-text="homepageFolders().length"></span>` |
| BI-1703 | 展示 | `x-text` | 9050 | 1 | `plan-2-workspace` | `<span x-text="homepageFolders().length === 1 ? t('homepage.folder_singular') : t('homepage.folder_plural')"></span>` |
| BI-1704 | 展示 | `x-text` | 9056 | 1 | `plan-2-workspace` | `<span x-text="t('sidebar.new_button')"></span>` |
| BI-1705 | 展示 | `x-text` | 9068 | 1 | `plan-2-workspace` | `<h2 class="text-2xl font-bold mb-2" style="color: var(--text-primary);" x-text="selectedHomepageFolder ? t('homepage.folder_empty') : t('homepage.no_notes_title` |
| BI-1706 | 展示 | `x-text` | 9069 | 1 | `plan-2-workspace` | `<p class="mb-6" style="color: var(--text-secondary);" x-text="selectedHomepageFolder ? t('homepage.get_started') : t('homepage.no_notes_desc')"></p>` |
| BI-1707 | 展示 | `x-text` | 9074 | 1 | `plan-2-workspace` | `<span x-text="t('sidebar.new_button')"></span>` |
| BI-1708 | 展示 | `x-text` | 9110 | 1 | `plan-2-workspace` | `<h3 class="font-semibold text-sm sm:text-base" style="color: var(--text-primary); overflow: hidden; text-overflow: ellipsis; white-space: nowrap;" x-text="folde` |
| BI-1709 | 展示 | `x-text` | 9115 | 1 | `plan-2-workspace` | `<span x-text="folder.noteCount + ' ' + (folder.noteCount === 1 ? t('homepage.note_singular') : t('homepage.note_plural'))"></span>` |
| BI-1710 | 展示 | `x-text` | 9147 | 1 | `plan-2-workspace` | `…flow: hidden; text-overflow: ellipsis; white-space: nowrap;" x-text="note.name"></h3>` |
| BI-1711 | 展示 | `x-text` | 9151 | 1 | `plan-2-workspace` | `<span x-text="formatDate(note.modified)"></span>` |
| BI-1712 | 展示 | `x-text` | 9152 | 1 | `plan-2-workspace` | `<span class="hidden sm:inline" x-text="formatSize(note.size)"></span>` |
| BI-1713 | 展示 | `x-text` | 9162 | 1 | `plan-2-workspace` | `<span x-text="t('homepage.showing_notes', { shown: Math.min(HOMEPAGE_MAX_NOTES, homepageNotes().length), total: homepageNotes().length })"></span>` |
| BI-1714 | 展示 | `x-text` | 9248 | 1 | `plan-6-editor` | `<span x-show="isSaving" class="editor-toolbar-status" x-text="t('common.saving')"></span>` |
| BI-1715 | 展示 | `x-text` | 9249 | 1 | `plan-6-editor` | `<span x-show="!isSaving && storyRuleSyncPending && currentNote" class="editor-toolbar-status" style="color: var(--warning, #a16207);" x-text="t('editor.story_sy` |
| BI-1716 | 展示 | `x-text` | 9250 | 1 | `plan-6-editor` | `<span x-show="!isSaving && !storyRuleSyncPending && lastSaved" class="editor-toolbar-status" style="color: var(--success);" x-text="t('common.saved')"></span>` |
| BI-1717 | 展示 | `x-text` | 9251 | 1 | `plan-6-editor` | `<span x-show="!isSaving && !lastSaved && lastEditedText" class="editor-toolbar-status hidden md:inline" x-text="t('editor.edited', {time: lastEditedText})"></sp` |
| BI-1718 | 展示 | `x-text` | 9259 | 2 | `plan-6-editor` | `<span><strong x-text="t('demo.title') + ':'"></strong> <span x-text="t('demo.warning')"></span></span>` |
| BI-1719 | 展示 | `x-text` | 9270 | 1 | `plan-6-editor` | `x-text="t('editor.mode_edit')"` |
| BI-1720 | 展示 | `x-text` | 9278 | 1 | `plan-6-editor` | `x-text="t('editor.mode_split')"` |
| BI-1721 | 展示 | `x-text` | 9286 | 1 | `plan-6-editor` | `x-text="t('editor.mode_preview')"` |
| BI-1722 | 展示 | `x-text` | 9512 | 1 | `plan-6-editor` | `<span class="text-xs select-none" style="color: var(--text-secondary);" x-text="t('drawing.color')"></span>` |
| BI-1723 | 展示 | `x-text` | 9526 | 1 | `plan-6-editor` | `<span class="text-xs whitespace-nowrap select-none shrink-0" style="color: var(--text-secondary);" x-text="t('drawing.width')"></span>` |
| BI-1724 | 展示 | `x-text` | 9539 | 1 | `plan-6-editor` | `<span class="text-xs tabular-nums shrink-0 w-5 text-right" style="color: var(--text-secondary);" x-text="drawingLineWidth"></span>` |
| BI-1725 | 展示 | `x-text` | 9562 | 1 | `plan-6-editor` | `<span class="shrink-0" x-text="t('story.editor_chapter')"></span>` |
| BI-1726 | 展示 | `x-text` | 9563 | 1 | `plan-6-editor` | `<span class="font-semibold truncate" style="color: var(--text-primary);" x-text="storyCurrentChapter()?.title"></span>` |
| BI-1727 | 展示 | `x-text` | 9564 | 1 | `plan-6-editor` | `<span class="shrink-0 rounded-full px-2 py-0.5" style="background: var(--bg-tertiary);" x-text="storyEditorWorkspaceStatus()"></span>` |
| BI-1728 | 展示 | `x-text` | 9565 | 1 | `plan-6-editor` | `<span class="hidden md:inline shrink-0" style="color: var(--text-tertiary);" x-text="storyEditorWorkspaceHint() \|\| t('story.story_direction_empty')"></span>` |
| BI-1729 | 展示 | `x-text` | 9580 | 1 | `plan-6-editor` | `<span x-text="storyEditorContextOpen ? t('story.close_context') : t('story.open_context')"></span>` |
| BI-1730 | 展示 | `x-text` | 9592 | 1 | `plan-6-editor` | `<span class="font-medium" style="color: var(--text-primary);" x-text="t('story.draft_document')"></span>` |
| BI-1731 | 展示 | `x-text` | 9593 | 1 | `plan-6-editor` | `<span class="ml-2" x-text="t('story.draft_document_hint')"></span>` |
| BI-1732 | 展示 | `x-text` | 9601 | 1 | `plan-6-editor` | `x-text="t('story.promote_draft')"` |
| BI-1733 | 展示 | `x-text` | 9614 | 1 | `plan-6-editor` | `<div id="editor-story-context-title" class="text-sm font-semibold" style="color: var(--text-primary);" x-text="t('story.editor_context')"></div>` |
| BI-1734 | 展示 | `x-text` | 9615 | 1 | `plan-6-editor` | `<div class="mt-1 text-xs leading-5" style="color: var(--text-secondary);" x-text="t('story.editor_context_hint')"></div>` |
| BI-1735 | 展示 | `x-text` | 9617 | 1 | `plan-6-editor` | `<span class="font-medium" style="color: var(--text-primary);" x-text="storyCurrentChapter()?.title"></span>` |
| BI-1736 | 展示 | `x-text` | 9618 | 1 | `plan-6-editor` | `<span x-text="storyCurrentChapter()?.status ? t('story.chapter_status_' + storyCurrentChapter().status) : ''"></span>` |
| BI-1737 | 展示 | `x-text` | 9619 | 1 | `plan-6-editor` | `<span x-show="storyCurrentChapter()?.current_revision_id" x-text="storyCurrentChapter()?.current_revision_id"></span>` |
| BI-1738 | 展示 | `x-text` | 9623 | 1 | `plan-6-editor` | `… solid var(--border-primary);" @click="openStoryWorkspace()" x-text="t('story.open_story_map')"></button>` |
| BI-1739 | 展示 | `x-text` | 9624 | 1 | `plan-6-editor` | `…d var(--border-primary);" @click="closeStoryEditorContext()" x-text="t('story.close_context')"></button>` |
| BI-1740 | 展示 | `x-text` | 9628 | 1 | `plan-6-editor` | `<p class="text-xs leading-5" style="color: var(--text-tertiary);" x-text="t('story.story_direction_hint')"></p>` |
| BI-1741 | 展示 | `x-text` | 9631 | 1 | `plan-6-editor` | `<span class="block text-[11px]" style="color: var(--text-tertiary);" x-text="t('story.story_direction')"></span>` |
| BI-1742 | 展示 | `x-text` | 9632 | 1 | `plan-6-editor` | `<span class="block mt-1 text-sm font-medium" style="color: var(--text-primary);" x-text="storyEditorWorkspaceHint()"></span>` |
| BI-1743 | 展示 | `x-text` | 9635 | 1 | `plan-6-editor` | `<span class="block text-[11px]" style="color: var(--text-tertiary);" x-text="t('story.agent_write_boundary_title')"></span>` |
| BI-1744 | 展示 | `x-text` | 9636 | 1 | `plan-6-editor` | `<span class="block mt-1 text-sm font-medium" style="color: var(--text-primary);" x-text="t('story.agent_write_boundary')"></span>` |
| BI-1745 | 展示 | `x-text` | 9639 | 1 | `plan-6-editor` | `<span class="block text-[11px]" style="color: var(--text-tertiary);" x-text="t('story.semantic_references')"></span>` |
| BI-1746 | 展示 | `x-text` | 9640 | 1 | `plan-6-editor` | `<span class="block mt-1 text-sm font-medium" style="color: var(--text-primary);" x-text="storySemanticReferences().length"></span>` |
| BI-1747 | 展示 | `x-text` | 9643 | 1 | `plan-6-editor` | `<span class="block text-[11px]" style="color: var(--text-tertiary);" x-text="t('story.semantic_diagnostics')"></span>` |
| BI-1748 | 展示 | `x-text` | 9644 | 1 | `plan-6-editor` | `<span class="block mt-1 text-sm font-medium" style="color: var(--text-primary);" x-text="storySemanticDiagnostics().length"></span>` |
| BI-1749 | 展示 | `x-text` | 9648 | 1 | `plan-6-editor` | `…--bg-primary); border: 1px solid var(--error);" role="alert" x-text="storySemanticError"></div>` |
| BI-1750 | 展示 | `x-text` | 9651 | 1 | `plan-6-editor` | `<span x-text="t('story.semantic_diagnostics')"></span>` |
| BI-1751 | 展示 | `x-text` | 9652 | 1 | `plan-6-editor` | `<span style="color: var(--text-tertiary);" x-text="storySemanticDiagnostics().length"></span>` |
| BI-1752 | 展示 | `x-text` | 9656 | 1 | `plan-6-editor` | `<p class="text-xs" style="color: var(--text-tertiary);" role="status" x-text="t('common.loading')"></p>` |
| BI-1753 | 展示 | `x-text` | 9659 | 1 | `plan-6-editor` | `<p class="text-xs" style="color: var(--text-tertiary);" x-text="t('story.semantic_no_diagnostics')"></p>` |
| BI-1754 | 展示 | `x-text` | 9663 | 1 | `plan-6-editor` | `<span class="min-w-0 truncate" style="color: var(--text-primary);" x-text="diagnostic.message"></span>` |
| BI-1755 | 展示 | `x-text` | 9664 | 1 | `plan-6-editor` | `<span class="shrink-0" style="color: var(--text-tertiary);" x-text="diagnostic.severity === 'error' ? t('story.semantic_error') : t('story.semantic_warning')"><` |
| BI-1756 | 展示 | `x-text` | 9672 | 1 | `plan-6-editor` | `<span x-text="t('story.chapter_entities')"></span>` |
| BI-1757 | 展示 | `x-text` | 9673 | 1 | `plan-6-editor` | `<span style="color: var(--text-tertiary);" x-text="storyContextEntities().length"></span>` |
| BI-1758 | 展示 | `x-text` | 9677 | 1 | `plan-6-editor` | `<p class="text-xs" style="color: var(--text-tertiary);" x-text="t('story.chapter_no_links')"></p>` |
| BI-1759 | 展示 | `x-text` | 9682 | 1 | `plan-6-editor` | `<span class="block truncate text-xs font-medium" style="color: var(--text-primary);" x-text="entity.name"></span>` |
| BI-1760 | 展示 | `x-text` | 9683 | 1 | `plan-6-editor` | `<span class="block mt-0.5 text-[11px]" style="color: var(--text-tertiary);" x-text="storyKindLabel(entity.kind)"></span>` |
| BI-1761 | 展示 | `x-text` | 9685 | 1 | `plan-6-editor` | `…ntity_go_to_text')" @click="focusStoryEntityMention(entity)" x-text="t('story.entity_go_to_text')"></button>` |
| BI-1762 | 展示 | `x-text` | 9686 | 1 | `plan-6-editor` | `…ity_focus_agent')" @click="focusStoryEntityForAgent(entity)" x-text="t('story.entity_focus_agent')"></button>` |
| BI-1763 | 展示 | `x-text` | 9694 | 1 | `plan-6-editor` | `<span x-text="t('story.chapter_relationships')"></span>` |
| BI-1764 | 展示 | `x-text` | 9695 | 1 | `plan-6-editor` | `<span style="color: var(--text-tertiary);" x-text="storyContextRelationships().length"></span>` |
| BI-1765 | 展示 | `x-text` | 9699 | 1 | `plan-6-editor` | `<p class="text-xs" style="color: var(--text-tertiary);" x-text="t('story.chapter_no_relationships')"></p>` |
| BI-1766 | 展示 | `x-text` | 9702 | 1 | `plan-6-editor` | `<div class="rounded px-2 py-1.5 text-xs" style="border: 1px solid var(--border-primary); color: var(--text-secondary);" x-text="storyRelationshipLabel(relations` |
| BI-1767 | 展示 | `x-text` | 9708 | 1 | `plan-6-editor` | `<span x-text="t('story.editor_context_global_hint')"></span>` |
| BI-1768 | 展示 | `x-text` | 9709 | 1 | `plan-6-editor` | `… solid var(--border-primary);" @click="openStoryWorkspace()" x-text="t('story.open_story_map')"></button>` |
| BI-1769 | 展示 | `x-text` | 9760 | 1 | `plan-6-editor` | `<span x-text="t('story.semantic_gutter')"></span>` |
| BI-1770 | 展示 | `x-text` | 9761 | 1 | `plan-6-editor` | `<span class="editor-semantic-gutter-status" x-show="storySemanticLoading" x-text="t('common.loading')"></span>` |
| BI-1771 | 展示 | `x-text` | 9762 | 1 | `plan-6-editor` | `<span class="editor-semantic-gutter-status" x-show="!storySemanticLoading && storySemanticAnalysis" x-text="t('story.semantic_references') + ': ' + storySemanti` |
| BI-1772 | 展示 | `x-text` | 9767 | 1 | `plan-6-editor` | `<span x-text="t('story.entity_highlight')"></span>` |
| BI-1773 | 展示 | `x-text` | 9770 | 1 | `plan-6-editor` | `<option value="all" x-text="t('story.entity_highlight_all')"></option>` |
| BI-1774 | 展示 | `x-text` | 9772 | 1 | `plan-6-editor` | `<option :value="kind" x-text="storyKindLabel(kind)"></option>` |
| BI-1775 | 展示 | `x-text` | 9776 | 1 | `plan-6-editor` | `<span class="editor-semantic-gutter-stats" x-show="!storySemanticLoading && storySemanticAnalysis" x-text="storySemanticMentionSummary()"></span>` |
| BI-1776 | 展示 | `x-text` | 9777 | 1 | `plan-6-editor` | `<button type="button" class="editor-semantic-gutter-link" @click="openStoryWorkspace()" x-text="t('story.open_workspace')"></button>` |
| BI-1777 | 展示 | `x-text` | 9858 | 1 | `plan-6-editor` | `x-text="'#' + tag"` |
| BI-1778 | 展示 | `x-text` | 9862 | 2 | `plan-6-editor` | `<span class="text-xs" style="color: var(--text-tertiary);">+<span x-text="getMetadataTags().length - 5"></span> <span x-text="t('common.more')"></span></span>` |
| BI-1779 | 展示 | `x-text` | 9869 | 1 | `plan-6-editor` | `<span class="capitalize" x-text="field.key + ':'"></span>` |
| BI-1780 | 展示 | `x-text` | 9891 | 1 | `plan-6-editor` | `⚙️ <span x-text="t('sidebar.settings')"></span>` |
| BI-1781 | 展示 | `x-text` | 9893 | 1 | `plan-6-editor` | `<span class="text-xs opacity-40">▲ <span x-text="t('common.collapse')"></span></span>` |
| BI-1782 | 展示 | `x-text` | 9900 | 1 | `plan-6-editor` | `<span class="text-xs w-16 shrink-0 pt-0.5" style="color: var(--text-tertiary);" x-text="t('tags.title')"></span>` |
| BI-1783 | 展示 | `x-text` | 9905 | 1 | `plan-6-editor` | `<button type="button" class="cursor-pointer" @click="toggleTag(tag.toLowerCase())" x-text="'#' + tag" :aria-label="t('tags.filter_by', { tag: tag, count: '' })"` |
| BI-1784 | 展示 | `x-text` | 9909 | 1 | `plan-6-editor` | `<span x-show="!getMetadataTags().length" class="text-xs" style="color: var(--text-tertiary);" x-text="t('tags.no_note_tags')"></span>` |
| BI-1785 | 展示 | `x-text` | 9913 | 1 | `plan-6-editor` | `…t-primary);" :disabled="noteTagBusy \|\| !noteTagDraft.trim()" x-text="noteTagBusy ? t('common.saving') : t('tags.add')"></button…` |
| BI-1786 | 展示 | `x-text` | 9921 | 1 | `plan-6-editor` | `<span class="w-16 shrink-0 pt-0.5" style="color: var(--text-tertiary);" x-text="field.key"></span>` |
| BI-1787 | 展示 | `x-text` | 9929 | 1 | `plan-6-editor` | `x-text="item"` |
| BI-1788 | 展示 | `x-text` | 9972 | 1 | `plan-6-editor` | `<div class="text-lg font-medium" style="color: var(--text-primary);" x-text="currentMedia.split('/').pop()"></div>` |
| BI-1789 | 展示 | `x-text` | 10094 | 1 | `plan-6-editor` | `<span x-text="noteStats ? noteStats.words.toLocaleString() + ' ' + t('stats.words') : ''"></span>` |
| BI-1790 | 展示 | `x-text` | 10096 | 1 | `plan-6-editor` | `<span x-text="noteStats ? t('stats.reading_time', { minutes: noteStats.reading_time_minutes }) : ''"></span>` |
| BI-1791 | 展示 | `x-text` | 10099 | 1 | `plan-6-editor` | `· <span x-text="t('stats.links', { count: noteStats.links })"></span>` |
| BI-1792 | 展示 | `x-text` | 10104 | 1 | `plan-6-editor` | `· <span x-text="noteStats.tasks.completed + '/' + noteStats.tasks.total + ' ' + t('stats.tasks')"></span>` |
| BI-1793 | 展示 | `x-text` | 10108 | 1 | `plan-6-editor` | `<span class="editor-stats-action" x-text="t('stats.click_details')"></span>` |
| BI-1794 | 展示 | `x-text` | 10117 | 1 | `plan-6-editor` | `<h3 class="font-semibold text-sm" style="color: var(--text-primary);">📊 <span x-text="t('stats.title')"></span></h3>` |
| BI-1795 | 展示 | `x-text` | 10123 | 1 | `plan-6-editor` | `▲ <span x-text="t('common.collapse')"></span>` |
| BI-1796 | 展示 | `x-text` | 10130 | 1 | `plan-6-editor` | `<div class="text-xs" style="color: var(--text-tertiary);" x-text="t('stats.words')"></div>` |
| BI-1797 | 展示 | `x-text` | 10131 | 1 | `plan-6-editor` | `<div class="font-semibold" style="color: var(--text-primary);" x-text="noteStats ? noteStats.words.toLocaleString() : '0'"></div>` |
| BI-1798 | 展示 | `x-text` | 10134 | 1 | `plan-6-editor` | `<div class="text-xs" style="color: var(--text-tertiary);" x-text="t('stats.characters')"></div>` |
| BI-1799 | 展示 | `x-text` | 10135 | 1 | `plan-6-editor` | `<div class="font-semibold" style="color: var(--text-primary);" x-text="noteStats ? noteStats.characters.toLocaleString() : '0'"></div>` |
| BI-1800 | 展示 | `x-text` | 10138 | 1 | `plan-6-editor` | `<div class="text-xs" style="color: var(--text-tertiary);" x-text="t('stats.reading_time_label')"></div>` |
| BI-1801 | 展示 | `x-text` | 10139 | 1 | `plan-6-editor` | `<div class="font-semibold" style="color: var(--text-primary);" x-text="noteStats ? t('stats.reading_time', { minutes: noteStats.reading_time_minutes }) : t('sta` |
| BI-1802 | 展示 | `x-text` | 10142 | 1 | `plan-6-editor` | `<div class="text-xs" style="color: var(--text-tertiary);" x-text="t('stats.lines')"></div>` |
| BI-1803 | 展示 | `x-text` | 10143 | 1 | `plan-6-editor` | `<div class="font-semibold" style="color: var(--text-primary);" x-text="noteStats ? noteStats.lines.toLocaleString() : '0'"></div>` |
| BI-1804 | 展示 | `x-text` | 10148 | 1 | `plan-6-editor` | `<div class="text-xs" style="color: var(--text-tertiary);" x-text="t('stats.sentences')"></div>` |
| BI-1805 | 展示 | `x-text` | 10149 | 1 | `plan-6-editor` | `<div class="font-semibold" style="color: var(--text-primary);" x-text="noteStats ? noteStats.sentences.toLocaleString() : '0'"></div>` |
| BI-1806 | 展示 | `x-text` | 10154 | 1 | `plan-6-editor` | `<div class="text-xs" style="color: var(--text-tertiary);" x-text="t('stats.lists')"></div>` |
| BI-1807 | 展示 | `x-text` | 10155 | 1 | `plan-6-editor` | `<div class="font-semibold" style="color: var(--text-primary);" x-text="noteStats ? noteStats.list_items.toLocaleString() : '0'"></div>` |
| BI-1808 | 展示 | `x-text` | 10160 | 1 | `plan-6-editor` | `<div class="text-xs" style="color: var(--text-tertiary);" x-text="t('stats.tables')"></div>` |
| BI-1809 | 展示 | `x-text` | 10161 | 1 | `plan-6-editor` | `<div class="font-semibold" style="color: var(--text-primary);" x-text="noteStats ? noteStats.tables.toLocaleString() : '0'"></div>` |
| BI-1810 | 展示 | `x-text` | 10167 | 1 | `plan-6-editor` | `<div class="text-xs" style="color: var(--text-tertiary);" x-text="t('stats.links', { count: '' }).trim()"></div>` |
| BI-1811 | 展示 | `x-text` | 10169 | 1 | `plan-6-editor` | `<span x-text="noteStats.links"></span>` |
| BI-1812 | 展示 | `x-text` | 10171 | 2 | `plan-6-editor` | `(<span x-text="noteStats.internal_links"></span> <span x-text="t('stats.internal')"></span>)` |
| BI-1813 | 展示 | `x-text` | 10180 | 1 | `plan-6-editor` | `<div class="text-xs" style="color: var(--text-tertiary);" x-text="t('stats.headings')"></div>` |
| BI-1814 | 展示 | `x-text` | 10182 | 1 | `plan-6-editor` | `<span x-text="noteStats.headings.total"></span>` |
| BI-1815 | 展示 | `x-text` | 10184 | 1 | `plan-6-editor` | `<span x-text="t('stats.heading_levels', { h1: noteStats.headings.h1, h2: noteStats.headings.h2 })"></span>` |
| BI-1816 | 展示 | `x-text` | 10193 | 1 | `plan-6-editor` | `<div class="text-xs" style="color: var(--text-tertiary);" x-text="t('stats.code_blocks')"></div>` |
| BI-1817 | 展示 | `x-text` | 10194 | 1 | `plan-6-editor` | `<div class="font-semibold" style="color: var(--text-primary);" x-text="noteStats.code_blocks"></div>` |
| BI-1818 | 展示 | `x-text` | 10201 | 1 | `plan-6-editor` | `<div class="text-xs" style="color: var(--text-tertiary);" x-text="t('stats.tasks')"></div>` |
| BI-1819 | 展示 | `x-text` | 10203 | 1 | `plan-6-editor` | `<span x-text="noteStats.tasks.completed + '/' + noteStats.tasks.total"></span>` |
| BI-1820 | 展示 | `x-text` | 10205 | 1 | `plan-6-editor` | `<span x-text="t('stats.task_progress', { completed: noteStats.tasks.completed, total: noteStats.tasks.total, rate: noteStats.tasks.completion_rate })"></span>` |
| BI-1821 | 展示 | `x-text` | 10214 | 1 | `plan-6-editor` | `<div class="text-xs" style="color: var(--text-tertiary);" x-text="t('stats.images')"></div>` |
| BI-1822 | 展示 | `x-text` | 10215 | 1 | `plan-6-editor` | `<div class="font-semibold" style="color: var(--text-primary);" x-text="noteStats.images"></div>` |
| BI-1823 | 展示 | `x-text` | 10244 | 1 | `plan-2-workspace` | `<div class="px-2 pt-1 pb-2 text-[10px] font-semibold uppercase tracking-wide" style="color: var(--text-tertiary);" x-text="t('story.new_story_items')"></div>` |
| BI-1824 | 展示 | `x-text` | 10255 | 1 | `plan-2-workspace` | `<span x-text="t('story.new_chapter')"></span>` |
| BI-1825 | 展示 | `x-text` | 10267 | 1 | `plan-2-workspace` | `<span x-text="t('story.new_project')"></span>` |
| BI-1826 | 展示 | `x-text` | 10279 | 1 | `plan-2-workspace` | `<span x-text="t('sidebar.new_drawing')"></span>` |
| BI-1827 | 展示 | `x-text` | 10282 | 1 | `plan-2-workspace` | `<div class="px-2 pt-1 pb-1 text-[10px] font-semibold uppercase tracking-wide" style="color: var(--text-tertiary);" x-text="t('story.new_document_items')"></div>` |
| BI-1828 | 展示 | `x-text` | 10292 | 1 | `plan-2-workspace` | `<span x-text="t('sidebar.new_note')"></span>` |
| BI-1829 | 展示 | `x-text` | 10303 | 1 | `plan-2-workspace` | `<span x-text="t('sidebar.new_folder')"></span>` |
| BI-1830 | 展示 | `x-text` | 10314 | 1 | `plan-2-workspace` | `<span x-text="t('sidebar.new_from_template')"></span>` |
| BI-1831 | 展示 | `x-text` | 10330 | 1 | `plan-2-workspace` | `<h2 class="text-xl font-bold mb-4" style="color: var(--text-primary);" x-text="t('templates.create_from_template')"></h2>` |
| BI-1832 | 展示 | `x-text` | 10334 | 1 | `plan-2-workspace` | `<label class="block text-sm font-medium mb-2" style="color: var(--text-secondary);" x-text="t('templates.select_template')">` |
| BI-1833 | 展示 | `x-text` | 10341 | 1 | `plan-2-workspace` | `<option value="" x-text="'-- ' + t('templates.choose_template') + ' --'"></option>` |
| BI-1834 | 展示 | `x-text` | 10343 | 1 | `plan-2-workspace` | `<option :value="template.name" x-text="template.name"></option>` |
| BI-1835 | 展示 | `x-text` | 10350 | 1 | `plan-2-workspace` | `<label class="block text-sm font-medium mb-2" style="color: var(--text-secondary);" x-text="t('notes.prompt_name')">` |
| BI-1836 | 展示 | `x-text` | 10365 | 1 | `plan-2-workspace` | `<strong x-text="t('templates.available_placeholders') + ':'"></strong><br>` |
| BI-1837 | 展示 | `x-text` | 10377 | 1 | `plan-2-workspace` | `…nd-color: var(--bg-tertiary); color: var(--text-secondary);" x-text="t('templates.no_templates')">` |
| BI-1838 | 展示 | `x-text` | 10390 | 1 | `plan-2-workspace` | `x-text="t('templates.create_note')"` |
| BI-1839 | 展示 | `x-text` | 10399 | 1 | `plan-2-workspace` | `x-text="t('common.cancel')"` |
| BI-1840 | 展示 | `x-text` | 10416 | 1 | `plan-2-workspace` | `<h2 class="text-xl font-bold" style="color: var(--text-primary);" :class="createNameModalHelpText().trim() ? 'mb-2' : 'mb-4'" x-text="createNameModalTitle()"></` |
| BI-1841 | 展示 | `x-text` | 10417 | 1 | `plan-2-workspace` | `<p x-show="createNameModalHelpText().trim()" class="text-sm mb-4 whitespace-pre-line" style="color: var(--text-secondary);" x-text="createNameModalHelpText()"><` |
| BI-1842 | 展示 | `x-text` | 10419 | 1 | `plan-2-workspace` | `<label for="legacy-create-name-modal-input" class="block text-sm font-medium mb-2" style="color: var(--text-secondary);" x-text="createNameModalLabel()"></label` |
| BI-1843 | 展示 | `x-text` | 10439 | 1 | `plan-2-workspace` | `x-text="t('common.create')"` |
| BI-1844 | 展示 | `x-text` | 10448 | 1 | `plan-2-workspace` | `x-text="t('common.cancel')"` |
| BI-1845 | 展示 | `x-text` | 10464 | 1 | `plan-2-workspace` | `<h2 class="text-xl font-bold mb-2" style="color: var(--text-primary);" x-text="t('folders.rename_modal_title')"></h2>` |
| BI-1846 | 展示 | `x-text` | 10465 | 1 | `plan-2-workspace` | `<p class="text-sm mb-4" style="color: var(--text-secondary);" x-text="t('folders.rename_modal_description', { name: renameFolderOldName })"></p>` |
| BI-1847 | 展示 | `x-text` | 10467 | 1 | `plan-2-workspace` | `<label for="rename-folder-modal-input" class="block text-sm font-medium mb-2" style="color: var(--text-secondary);" x-text="t('folders.rename_modal_label')"></l` |
| BI-1848 | 展示 | `x-text` | 10487 | 1 | `plan-2-workspace` | `x-text="t('common.rename')"` |
| BI-1849 | 展示 | `x-text` | 10496 | 1 | `plan-2-workspace` | `x-text="t('common.cancel')"` |
| BI-1850 | 展示 | `x-text` | 10517 | 1 | `plan-2-workspace` | `<h2 id="confirm-modal-title" class="text-xl font-bold mb-3" style="color: var(--text-primary);" x-text="confirmModalTitle"></h2>` |
| BI-1851 | 展示 | `x-text` | 10518 | 1 | `plan-2-workspace` | `<p id="confirm-modal-desc" class="text-sm mb-6 whitespace-pre-line leading-relaxed" style="color: var(--text-secondary);" x-text="confirmModalMessage"></p>` |
| BI-1852 | 展示 | `x-text` | 10527 | 1 | `plan-2-workspace` | `x-text="confirmModalCancelLabel"` |
| BI-1853 | 展示 | `x-text` | 10536 | 1 | `plan-2-workspace` | `x-text="confirmModalConfirmLabel"` |
| BI-1854 | 展示 | `x-text` | 10570 | 1 | `plan-2-workspace` | `<span x-text="t('quick_switcher.no_results')"></span>` |
| BI-1855 | 展示 | `x-text` | 10586 | 1 | `plan-2-workspace` | `<div class="font-medium truncate" style="color: var(--text-primary);" x-text="note.name"></div>` |
| BI-1856 | 展示 | `x-text` | 10587 | 1 | `plan-2-workspace` | `<div class="text-xs truncate" style="color: var(--text-secondary);" x-show="note.folder" x-text="note.folder"></div>` |
| BI-1857 | 展示 | `x-text` | 10596 | 1 | `plan-2-workspace` | `<span x-text="t('quick_switcher.recent_hint')"></span>` |
| BI-1858 | 展示 | `x-text` | 10602 | 1 | `plan-2-workspace` | `<span>↑↓ <span x-text="t('quick_switcher.navigate')"></span></span>` |
| BI-1859 | 展示 | `x-text` | 10603 | 1 | `plan-2-workspace` | `<span>↵ <span x-text="t('quick_switcher.open')"></span></span>` |
| BI-1860 | 展示 | `x-text` | 10604 | 1 | `plan-2-workspace` | `<span>esc <span x-text="t('quick_switcher.close')"></span></span>` |
| BI-1861 | 展示 | `x-text` | 10624 | 1 | `plan-4-settings` | `<span x-text="t('share.modal_title')"></span>` |
| BI-1862 | 展示 | `x-text` | 10629 | 1 | `plan-4-settings` | `<span x-text="t('common.loading')"></span>` |
| BI-1863 | 展示 | `x-text` | 10634 | 1 | `plan-4-settings` | `<p class="mb-3 text-sm" style="color: var(--text-secondary);" x-text="t('share.not_shared_description')"></p>` |
| BI-1864 | 展示 | `x-text` | 10639 | 1 | `plan-4-settings` | `<span x-text="t('share.use_random_link')"></span>` |
| BI-1865 | 展示 | `x-text` | 10657 | 1 | `plan-4-settings` | `<p class="mt-1 text-xs break-all" style="color: var(--text-tertiary);" x-text="shareSlugPreviewUrl() \|\| '\u00A0'"></p>` |
| BI-1866 | 展示 | `x-text` | 10660 | 1 | `plan-4-settings` | `x-text="shareSlugMessage() \|\| '\u00A0'"></p>` |
| BI-1867 | 展示 | `x-text` | 10661 | 1 | `plan-4-settings` | `<p class="mt-2 text-xs" style="color: var(--text-tertiary);" x-text="t('share.custom_link_warning')"></p>` |
| BI-1868 | 展示 | `x-text` | 10672 | 1 | `plan-4-settings` | `x-text="t('share.create_link')"` |
| BI-1869 | 展示 | `x-text` | 10679 | 1 | `plan-4-settings` | `<p class="mb-2 text-sm" style="color: var(--text-secondary);" x-text="t('share.shared_description')"></p>` |
| BI-1870 | 展示 | `x-text` | 10707 | 1 | `plan-4-settings` | `<span x-text="shareLinkCopied ? t('common.copied') : t('share.copy')"></span>` |
| BI-1871 | 展示 | `x-text` | 10714 | 1 | `plan-4-settings` | `<span x-text="shareSlugPreviewUrl() \|\| '\u00A0'"></span>` |
| BI-1872 | 展示 | `x-text` | 10715 | 1 | `plan-4-settings` | `<span x-show="shareSlugChanged()" x-text="' - ' + t('share.link_not_saved')"></span>` |
| BI-1873 | 展示 | `x-text` | 10719 | 1 | `plan-4-settings` | `x-text="shareSlugMessage() \|\| '\u00A0'"></p>` |
| BI-1874 | 展示 | `x-text` | 10731 | 1 | `plan-4-settings` | `x-text="t('share.update_link')"` |
| BI-1875 | 展示 | `x-text` | 10747 | 1 | `plan-4-settings` | `<span x-text="showShareQR ? t('share.hide_qr') : t('share.show_qr')"></span>` |
| BI-1876 | 展示 | `x-text` | 10774 | 1 | `plan-4-settings` | `x-text="t('share.stop_sharing')"` |
| BI-1877 | 展示 | `x-text` | 10787 | 1 | `plan-4-settings` | `x-text="t('common.close')"` |
| BI-1878 | 展示 | `x-text` | 10806 | 1 | `plan-2-workspace` | `<span x-text="t('sidebar.files')"></span>` |
| BI-1879 | 展示 | `x-text` | 10818 | 1 | `plan-2-workspace` | `<span x-text="t('sidebar.search')"></span>` |
| BI-1880 | 展示 | `x-text` | 10825 | 1 | `plan-2-workspace` | `x-text="searchResults.length > 9 ? '9+' : searchResults.length"` |
| BI-1881 | 展示 | `x-text` | 10838 | 1 | `plan-2-workspace` | `<span x-text="t('tags.title')"></span>` |
| BI-1882 | 展示 | `x-text` | 10845 | 1 | `plan-2-workspace` | `x-text="searchResults.length > 9 ? '9+' : searchResults.length"` |
| BI-1883 | 展示 | `x-text` | 10858 | 1 | `plan-2-workspace` | `<span x-text="t('story.story_map')"></span>` |
| BI-1884 | 展示 | `x-text` | 10870 | 1 | `plan-2-workspace` | `<span x-text="t('graph.title')"></span>` |
| BI-1885 | 展示 | `x-text` | 10883 | 1 | `plan-2-workspace` | `<span x-text="t('sidebar.settings')"></span>` |
| BI-1886 | 展示 | `:class` | 5347 | 1 | — | `<body x-data="noteApp" x-init="init()" style="background-color: var(--bg-primary);" :class="{'zen-mode-active': zenMode}">` |
| BI-1887 | 展示 | `:class` | 5375 | 1 | — | `<main id="app-main" class="relative flex h-screen overflow-hidden" :class="{'settings-focus-layout': activePanel === 'settings', 'story-workspace-layout': story` |
| BI-1888 | 展示 | `:class` | 5450 | 1 | `plan-3a-story-state` | `<button type="button" class="story-overview-nav-item" :class="{'is-active': storyWorkspaceActiveSection === 'story-continue-writing'}" :aria-current="storyWorks` |
| BI-1889 | 展示 | `:class` | 5451 | 1 | `plan-3a-story-state` | `<button type="button" class="story-overview-nav-item" :class="{'is-active': storyWorkspaceActiveSection === 'story-chapters'}" :aria-current="storyWorkspaceActi` |
| BI-1890 | 展示 | `:class` | 5452 | 1 | `plan-3a-story-state` | `<button type="button" class="story-overview-nav-item" :class="{'is-active': storyWorkspaceActiveSection === 'story-settings-section'}" :aria-current="storyWorks` |
| BI-1891 | 展示 | `:class` | 5453 | 1 | `plan-3a-story-state` | `<button type="button" class="story-overview-nav-item" :class="{'is-active': storyWorkspaceActiveSection === 'story-relationships-section'}" :aria-current="story` |
| BI-1892 | 展示 | `:class` | 5454 | 1 | `plan-3a-story-state` | `<button type="button" class="story-overview-nav-item" :class="{'is-active': storyWorkspaceActiveSection === 'story-canon-boundary'}" :aria-current="storyWorkspa` |
| BI-1893 | 展示 | `:class` | 5455 | 1 | `plan-3a-story-state` | `<button type="button" class="story-overview-nav-item" :class="{'is-active': storyWorkspaceActiveSection === 'story-deterministic-checks'}" :aria-current="storyW` |
| BI-1894 | 展示 | `:class` | 5555 | 1 | `plan-3a-story-state` | `<span class="shrink-0" :class="diagnostic.severity === 'error' ? 'text-red-600' : 'text-amber-600'" x-text="diagnostic.severity === 'error' ? t('story.semantic_` |
| BI-1895 | 展示 | `:class` | 5566 | 1 | `plan-3a-story-state` | `<span class="shrink-0" :class="semanticReferenceStateClass(reference.state)" x-text="storySemanticStateLabel(reference.state)"></span>` |
| BI-1896 | 展示 | `:class` | 5859 | 1 | `plan-4-settings` | `<button type="button" role="tab" class="rounded px-3 py-2 text-sm" :class="storyToolView === 'rag' ? 'font-semibold' : ''" :style="storyToolView === 'rag' ? 'ba` |
| BI-1897 | 展示 | `:class` | 5860 | 1 | `plan-4-settings` | `<button type="button" role="tab" class="rounded px-3 py-2 text-sm" :class="storyToolView === 'jobs' ? 'font-semibold' : ''" :style="storyToolView === 'jobs' ? '` |
| BI-1898 | 展示 | `:class` | 5861 | 1 | `plan-4-settings` | `<button type="button" role="tab" class="rounded px-3 py-2 text-sm" :class="storyToolView === 'backup' ? 'font-semibold' : ''" :style="storyToolView === 'backup'` |
| BI-1899 | 展示 | `:class` | 5862 | 1 | `plan-4-settings` | `<button type="button" role="tab" class="rounded px-3 py-2 text-sm" :class="storyToolView === 'data' ? 'font-semibold' : ''" :style="storyToolView === 'data' ? '` |
| BI-1900 | 展示 | `:class` | 5958 | 1 | `plan-4-settings` | `<div role="button" tabindex="0" class="w-full rounded p-3 text-left" :class="storySelectedJobId === job.id ? 'ring-1 ring-[var(--accent-primary)]' : ''" style="` |
| BI-1901 | 展示 | `:class` | 6164 | 1 | `plan-5-agent` | `<article class="agent-turn" data-agent-turn :data-turn-id="turn.id" :class="{ 'agent-turn-collapsed': agentTurnIsCollapsed(turn) }" x-init="turn.status === 'out` |
| BI-1902 | 展示 | `:class` | 6499 | 1 | `plan-3b-story-panels` | `:class="{` |
| BI-1903 | 展示 | `:class` | 6902 | 1 | `plan-2-workspace` | `:class="{'mobile-overlay': true, 'mobile-overlay-visible': mobileSidebarOpen}"` |
| BI-1904 | 展示 | `:class` | 6909 | 1 | `plan-2-workspace` | `:class="{'mobile-sidebar-open': mobileSidebarOpen}"` |
| BI-1905 | 展示 | `:class` | 6932 | 1 | `plan-2-workspace` | `:class="{'active': activePanel === 'files'}"` |
| BI-1906 | 展示 | `:class` | 6946 | 1 | `plan-2-workspace` | `:class="{'active': activePanel === 'search'}"` |
| BI-1907 | 展示 | `:class` | 6968 | 1 | `plan-2-workspace` | `:class="{'active': activePanel === 'tags'}"` |
| BI-1908 | 展示 | `:class` | 6990 | 1 | `plan-2-workspace` | `:class="{'active': activePanel === 'outline'}"` |
| BI-1909 | 展示 | `:class` | 7015 | 1 | `plan-2-workspace` | `:class="{'active': activePanel === 'shared'}"` |
| BI-1910 | 展示 | `:class` | 7043 | 1 | `plan-2-workspace` | `:class="{'active': storyWorkspaceOpen}"` |
| BI-1911 | 展示 | `:class` | 7060 | 1 | `plan-2-workspace` | `:class="{'active': activePanel === 'story-world'}"` |
| BI-1912 | 展示 | `:class` | 7075 | 1 | `plan-2-workspace` | `:class="{'active': activePanel === 'story-entities'}"` |
| BI-1913 | 展示 | `:class` | 7091 | 1 | `plan-2-workspace` | `:class="{'active': activePanel === 'story-relations'}"` |
| BI-1914 | 展示 | `:class` | 7108 | 1 | `plan-2-workspace` | `:class="{'active': activePanel === 'story-threads'}"` |
| BI-1915 | 展示 | `:class` | 7130 | 1 | `plan-2-workspace` | `:class="{'active': activePanel === 'story-rag'}"` |
| BI-1916 | 展示 | `:class` | 7145 | 1 | `plan-2-workspace` | `:class="{'active': activePanel === 'story-graph' \|\| showGraph}"` |
| BI-1917 | 展示 | `:class` | 7195 | 1 | `plan-2-workspace` | `:class="{'active': activePanel === 'settings'}"` |
| BI-1918 | 展示 | `:class` | 7210 | 1 | `plan-2-workspace` | `:class="{'sidebar-panel-collapsed': sidebarPanelCollapsed}"` |
| BI-1919 | 展示 | `:class` | 7247 | 1 | `plan-2-workspace` | `<svg class="h-3.5 w-3.5 shrink-0 transition-transform" :class="{'rotate-90': projectRootExpanded}" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hi` |
| BI-1920 | 展示 | `:class` | 7269 | 1 | `plan-2-workspace` | `:class="{'rotate-90': favoritesExpanded}"` |
| BI-1921 | 展示 | `:class` | 7280 | 1 | `plan-2-workspace` | `:class="{'active': currentNote === fav.path}"` |
| BI-1922 | 展示 | `:class` | 7343 | 1 | `plan-2-workspace` | `:class="{` |
| BI-1923 | 展示 | `:class` | 7763 | 1 | `plan-4-settings` | `:class="{'active': currentNote === note.path}"` |
| BI-1924 | 展示 | `:class` | 7864 | 1 | `plan-4-settings` | `:class="{'active': currentNote === note.path}"` |
| BI-1925 | 展示 | `:class` | 8046 | 1 | `plan-4-settings` | `<div id="settings-unsaved-indicator" class="settings-save-state" :class="settingsHasUnsavedChanges() ? 'is-dirty' : 'is-synced'" role="status">` |
| BI-1926 | 展示 | `:class` | 8055 | 1 | `plan-4-settings` | `<button type="button" class="settings-section-nav-item" :class="{'is-active': settingsActiveSection === 'settings-workspace-card'}" :aria-current="settingsActiv` |
| BI-1927 | 展示 | `:class` | 8056 | 1 | `plan-4-settings` | `<button type="button" class="settings-section-nav-item" :class="{'is-active': settingsActiveSection === 'settings-ai-api'}" :aria-current="settingsActiveSection` |
| BI-1928 | 展示 | `:class` | 8057 | 1 | `plan-4-settings` | `<button type="button" class="settings-section-nav-item" :class="{'is-active': settingsActiveSection === 'settings-agentic-rag'}" :aria-current="settingsActiveSe` |
| BI-1929 | 展示 | `:class` | 8058 | 1 | `plan-4-settings` | `<button type="button" class="settings-section-nav-item" :class="{'is-active': settingsActiveSection === 'settings-rag'}" :aria-current="settingsActiveSection ==` |
| BI-1930 | 展示 | `:class` | 8059 | 1 | `plan-4-settings` | `<button type="button" class="settings-section-nav-item" :class="{'is-active': settingsActiveSection === 'settings-device-preferences'}" :aria-current="settingsA` |
| BI-1931 | 展示 | `:class` | 8060 | 1 | `plan-4-settings` | `<button type="button" class="settings-section-nav-item" :class="{'is-active': settingsActiveSection === 'settings-creation-preferences'}" :aria-current="setting` |
| BI-1932 | 展示 | `:class` | 8061 | 1 | `plan-4-settings` | `<button type="button" class="settings-section-nav-item" :class="{'is-active': settingsActiveSection === 'settings-backend-status'}" :aria-current="settingsActiv` |
| BI-1933 | 展示 | `:class` | 8769 | 1 | `plan-3b-story-panels` | `<svg class="task-dock-chevron" :class="{'rotate-180': storyTaskDockOpen \|\| statsExpanded}" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="tr` |
| BI-1934 | 展示 | `:class` | 8783 | 1 | `plan-3b-story-panels` | `:class="{'story-bottom-detail-tab-active': storyBottomDetailMode === 'tasks'}"` |
| BI-1935 | 展示 | `:class` | 8795 | 1 | `plan-3b-story-panels` | `:class="{'story-bottom-detail-tab-active': storyBottomDetailMode === 'stats'}"` |
| BI-1936 | 展示 | `:class` | 8856 | 1 | `plan-3b-story-panels` | `:class="{'graph-reference-mode': graphFocusMode === 'references'}"` |
| BI-1937 | 展示 | `:class` | 9008 | 1 | `plan-2-workspace` | `<h1 class="text-3xl font-bold mb-2 storyide-wordmark-text" :class="{'storyide-visually-hidden': appName === 'StoryIDE'}" style="color: var(--text-primary);" x-t` |
| BI-1938 | 展示 | `:class` | 9172 | 1 | `plan-6-editor` | `<div class="flex-1 flex flex-col overflow-hidden" :class="{'zen-editor-container': zenMode}" style="background-color: var(--bg-primary);">` |
| BI-1939 | 展示 | `:class` | 9268 | 1 | `plan-6-editor` | `:class="{ 'editor-view-option-active': viewMode === 'edit' }"` |
| BI-1940 | 展示 | `:class` | 9276 | 1 | `plan-6-editor` | `:class="{ 'editor-view-option-active': viewMode === 'split' }"` |
| BI-1941 | 展示 | `:class` | 9284 | 1 | `plan-6-editor` | `:class="{ 'editor-view-option-active': viewMode === 'preview' }"` |
| BI-1942 | 展示 | `:class` | 9495 | 1 | `plan-6-editor` | `:class="!drawingClearEnabled() ? 'opacity-40 cursor-not-allowed' : ''"` |
| BI-1943 | 展示 | `:class` | 9781 | 1 | `plan-6-editor` | `:class="{'syntax-highlight': syntaxHighlightEnabled, 'entity-highlight': storySemanticHighlightActive(), 'editor-decorations-active': syntaxHighlightEnabled \|\| ` |
| BI-1944 | 展示 | `:class` | 9808 | 1 | `plan-6-editor` | `:class="'flex-1 w-full resize-none focus:outline-none editor-textarea' + ((draggedItem \|\| externalDragActive) && dropTarget === 'editor' ? ' link-drop-target' :` |
| BI-1945 | 展示 | `:class` | 9946 | 1 | `plan-6-editor` | `:class="{ 'pt-2': getHasMetadata() && currentNote, 'readable-width': readableLineLength }"` |
| BI-1946 | 展示 | `:class` | 9956 | 1 | `plan-6-editor` | `:class="currentMediaType === 'drawing' ? 'items-stretch justify-stretch' : 'items-center justify-center'"` |
| BI-1947 | 展示 | `:class` | 10416 | 1 | `plan-2-workspace` | `<h2 class="text-xl font-bold" style="color: var(--text-primary);" :class="createNameModalHelpText().trim() ? 'mb-2' : 'mb-4'" x-text="createNameModalTitle()"></` |
| BI-1948 | 展示 | `:class` | 10576 | 1 | `plan-2-workspace` | `:class="index === quickSwitcherIndex ? 'quick-switcher-selected' : ''"` |
| BI-1949 | 展示 | `:class` | 10667 | 1 | `plan-4-settings` | `:class="canSubmitShareLink() ? '' : 'opacity-50 cursor-not-allowed'"` |
| BI-1950 | 展示 | `:class` | 10726 | 1 | `plan-4-settings` | `:class="canSubmitShareLink() ? '' : 'opacity-50 cursor-not-allowed'"` |
| BI-1951 | 展示 | `:class` | 10748 | 1 | `plan-4-settings` | `<svg class="w-3 h-3 transition-transform" :class="showShareQR ? 'rotate-180' : ''" fill="none" stroke="currentColor" viewBox="0 0 24 24">` |
| BI-1952 | 展示 | `:class` | 10798 | 1 | `plan-2-workspace` | `:class="{'active': mobileSidebarOpen ? activePanel === 'files' : (!currentNote && !currentMedia && !showGraph)}"` |
| BI-1953 | 展示 | `:class` | 10810 | 1 | `plan-2-workspace` | `:class="{'active': activePanel === 'search' && mobileSidebarOpen}"` |
| BI-1954 | 展示 | `:class` | 10830 | 1 | `plan-2-workspace` | `:class="{'active': activePanel === 'tags' && mobileSidebarOpen}"` |
| BI-1955 | 展示 | `:class` | 10850 | 1 | `plan-2-workspace` | `:class="{'active': storyWorkspaceOpen && storyWorkspaceView === 'overview'}"` |
| BI-1956 | 展示 | `:class` | 10862 | 1 | `plan-2-workspace` | `:class="{'active': showGraph && !mobileSidebarOpen}"` |
| BI-1957 | 展示 | `:class` | 10874 | 1 | `plan-2-workspace` | `:class="{'active': activePanel === 'settings' && mobileSidebarOpen}"` |
| BI-1958 | 动作 | `@blur` | 9195 | 1 | `plan-6-editor` | `@blur="if (currentNote) renameNote()"` |
| BI-1959 | 动作 | `@blur` | 9796 | 1 | `plan-6-editor` | `@blur="flushStoryRuleSync()"` |
| BI-1960 | 动作 | `@blur` | 10046 | 1 | `plan-6-editor` | `@blur="drawingTextCommit()"` |
| BI-1961 | 动作 | `@compositionend` | 9798 | 1 | `plan-6-editor` | `@compositionend="editorCompositionEnd()"` |
| BI-1962 | 动作 | `@compositionstart` | 9797 | 1 | `plan-6-editor` | `@compositionstart="editorCompositionStart()"` |
| BI-1963 | 动作 | `@dblclick` | 9802 | 1 | `plan-6-editor` | `@dblclick="trimSelectionTrailingSpace($event)"` |
| BI-1964 | 动作 | `@dragenter` | 7355 | 1 | `plan-2-workspace` | `@dragenter.prevent="if(draggedItem) dragOverFolder = '';"` |
| BI-1965 | 动作 | `@dragenter` | 9805 | 1 | `plan-6-editor` | `@dragenter="onEditorDragEnter($event)"` |
| BI-1966 | 动作 | `@dragleave` | 7356 | 1 | `plan-2-workspace` | `@dragleave="if(draggedItem) dragOverFolder = null;"` |
| BI-1967 | 动作 | `@dragleave` | 9806 | 1 | `plan-6-editor` | `@dragleave="onEditorDragLeave($event)"` |
| BI-1968 | 动作 | `@dragover` | 7354 | 1 | `plan-2-workspace` | `@dragover.prevent="if(draggedItem) dragOverFolder = '';"` |
| BI-1969 | 动作 | `@dragover` | 9804 | 1 | `plan-6-editor` | `@dragover.prevent="onEditorDragOver($event)"` |
| BI-1970 | 动作 | `@drop` | 7357 | 1 | `plan-2-workspace` | `@drop="if(draggedItem) onFolderDrop('')"` |
| BI-1971 | 动作 | `@drop` | 9803 | 1 | `plan-6-editor` | `@drop="onEditorDrop($event)"` |
| BI-1972 | 动作 | `@input` | 7713 | 1 | `plan-4-settings` | `@input="debouncedSearchNotes()"` |
| BI-1973 | 动作 | `@input` | 9194 | 1 | `plan-6-editor` | `@input="if (currentNote) currentNoteName = $event.target.value"` |
| BI-1974 | 动作 | `@input` | 9795 | 1 | `plan-6-editor` | `@input="autoSave(); updateSyntaxHighlight(); refreshStorySemanticsDebounced()"` |
| BI-1975 | 动作 | `@input` | 10047 | 1 | `plan-6-editor` | `@input="drawingTextOnInput($event)"` |
| BI-1976 | 动作 | `@input` | 10646 | 1 | `plan-4-settings` | `@input="onShareSlugInput($event)"` |
| BI-1977 | 动作 | `@input` | 10686 | 1 | `plan-4-settings` | `@input="onShareSlugInput($event)"` |
| BI-1978 | 动作 | `@mousedown` | 8725 | 1 | `plan-2-workspace` | `@mousedown="startResize($event)"` |
| BI-1979 | 动作 | `@mousedown` | 9819 | 1 | `plan-6-editor` | `@mousedown="startSplitResize($event)"` |
| BI-1980 | 动作 | `@mouseenter` | 7261 | 1 | `plan-2-workspace` | `@mouseenter="$el.style.backgroundColor = 'var(--bg-hover)'"` |
| BI-1981 | 动作 | `@mouseenter` | 7294 | 1 | `plan-2-workspace` | `@mouseenter="$el.style.backgroundColor = 'var(--bg-secondary)'"` |
| BI-1982 | 动作 | `@mouseenter` | 9302 | 1 | `plan-6-editor` | `@mouseenter="$el.style.backgroundColor = 'var(--bg-secondary)'"` |
| BI-1983 | 动作 | `@mouseenter` | 9321 | 1 | `plan-6-editor` | `@mouseenter="$el.style.backgroundColor = 'var(--bg-secondary)'"` |
| BI-1984 | 动作 | `@mouseenter` | 9334 | 1 | `plan-6-editor` | `@mouseenter="$el.style.backgroundColor = 'var(--bg-secondary)'"` |
| BI-1985 | 动作 | `@mouseenter` | 9348 | 1 | `plan-6-editor` | `@mouseenter="$el.style.backgroundColor = 'var(--bg-secondary)'"` |
| BI-1986 | 动作 | `@mouseenter` | 9368 | 1 | `plan-6-editor` | `@mouseenter="$el.style.backgroundColor = 'var(--bg-secondary)'"` |
| BI-1987 | 动作 | `@mouseenter` | 9383 | 1 | `plan-6-editor` | `@mouseenter="$el.style.backgroundColor = 'var(--bg-secondary)'"` |
| BI-1988 | 动作 | `@mouseenter` | 10534 | 1 | `plan-2-workspace` | `@mouseenter="$el.style.backgroundColor = confirmModalDanger ? '#dc2626' : 'var(--accent-hover)'"` |
| BI-1989 | 动作 | `@mouseenter` | 10580 | 1 | `plan-2-workspace` | `@mouseenter="quickSwitcherIndex = index">` |
| BI-1990 | 动作 | `@mouseleave` | 7262 | 1 | `plan-2-workspace` | `@mouseleave="$el.style.backgroundColor = 'transparent'"` |
| BI-1991 | 动作 | `@mouseleave` | 7295 | 1 | `plan-2-workspace` | `@mouseleave="$el.style.backgroundColor = 'transparent'"` |
| BI-1992 | 动作 | `@mouseleave` | 9303 | 1 | `plan-6-editor` | `@mouseleave="$el.style.backgroundColor = 'transparent'"` |
| BI-1993 | 动作 | `@mouseleave` | 9322 | 1 | `plan-6-editor` | `@mouseleave="$el.style.backgroundColor = 'transparent'"` |
| BI-1994 | 动作 | `@mouseleave` | 9335 | 1 | `plan-6-editor` | `@mouseleave="$el.style.backgroundColor = 'transparent'"` |
| BI-1995 | 动作 | `@mouseleave` | 9349 | 1 | `plan-6-editor` | `@mouseleave="$el.style.backgroundColor = 'transparent'"` |
| BI-1996 | 动作 | `@mouseleave` | 9369 | 1 | `plan-6-editor` | `@mouseleave="$el.style.backgroundColor = 'transparent'"` |
| BI-1997 | 动作 | `@mouseleave` | 9384 | 1 | `plan-6-editor` | `@mouseleave="$el.style.backgroundColor = 'transparent'"` |
| BI-1998 | 动作 | `@mouseleave` | 10535 | 1 | `plan-2-workspace` | `@mouseleave="$el.style.backgroundColor = confirmModalDanger ? 'var(--error)' : 'var(--accent-primary)'"` |
| BI-1999 | 动作 | `@mouseout` | 8729 | 1 | `plan-2-workspace` | `@mouseout="if(!isResizing) $el.style.backgroundColor='transparent'"` |
| BI-2000 | 动作 | `@mouseout` | 9823 | 1 | `plan-6-editor` | `@mouseout="if(!isResizingSplit) { $el.style.opacity='0.5'; $el.style.background='linear-gradient(90deg, transparent 0%, var(--border-secondary) 50%, transparent` |
| BI-2001 | 动作 | `@mouseover` | 8728 | 1 | `plan-2-workspace` | `@mouseover="$el.style.backgroundColor='var(--accent-primary)'"` |
| BI-2002 | 动作 | `@mouseover` | 9822 | 1 | `plan-6-editor` | `@mouseover="$el.style.opacity='1'; $el.style.background='var(--accent-primary)'"` |
| BI-2003 | 动作 | `@paste` | 9807 | 1 | `plan-6-editor` | `@paste="handlePaste($event)"` |
| BI-2004 | 动作 | `@pointercancel` | 10027 | 1 | `plan-6-editor` | `@pointercancel.prevent="drawingPointerUp($event)"` |
| BI-2005 | 动作 | `@pointerdown` | 10024 | 1 | `plan-6-editor` | `@pointerdown.prevent="drawingPointerDown($event)"` |
| BI-2006 | 动作 | `@pointermove` | 10025 | 1 | `plan-6-editor` | `@pointermove.prevent="drawingPointerMove($event)"` |
| BI-2007 | 动作 | `@pointerup` | 10026 | 1 | `plan-6-editor` | `@pointerup.prevent="drawingPointerUp($event)"` |
| BI-2008 | 动作 | `@scroll` | 5446 | 1 | `plan-3a-story-state` | `…bar" x-show="storyWorkspaceView !== 'project-setup'" x-cloak @scroll.passive="updateStoryWorkspaceActiveSection($event.currentTarget)">` |
| BI-2009 | 动作 | `@scroll` | 6131 | 1 | `plan-5-agent` | `<div id="agent-messages" class="agent-messages custom-scrollbar" aria-live="polite" aria-relevant="additions text" @scroll.passive="agentUpdateMessageScrollPosi` |
| BI-2010 | 动作 | `@scroll` | 8052 | 1 | `plan-4-settings` | `<div class="settings-page-scroll flex-1 overflow-y-auto custom-scrollbar" @scroll.passive="updateSettingsActiveSection($event.currentTarget)">` |
| BI-2011 | 动作 | `@scroll` | 9799 | 1 | `plan-6-editor` | `@scroll="syncOverlayScroll()"` |
| BI-2012 | 动作 | `@story-entity-picker-change` | 6715 | 1 | `plan-3b-story-panels` | `@story-entity-picker-change="storyRelationshipDraft.source_entity_id = $event.detail.id"` |
| BI-2013 | 动作 | `@story-entity-picker-change` | 6729 | 1 | `plan-3b-story-panels` | `@story-entity-picker-change="storyRelationshipDraft.target_entity_id = $event.detail.id"` |
| BI-2014 | 动作 | `@toggle` | 5753 | 1 | `plan-3a-story-state` | `<details id="story-history-disclosure" class="story-history-disclosure" :open="storyHistoryOpen" @toggle="storyHistoryOpen = $el.open">` |
| BI-2015 | 指令 | `x-cloak` | 5384 | 1 | `plan-3a-story-state` | `x-cloak` |
| BI-2016 | 指令 | `x-cloak` | 5400 | 1 | `plan-3a-story-state` | `x-cloak` |
| BI-2017 | 指令 | `x-cloak` | 5410 | 1 | `plan-3a-story-state` | `x-cloak` |
| BI-2018 | 指令 | `x-cloak` | 5418 | 1 | `plan-2-workspace` | `<div id="legacy-story-project-setup" x-show="storyWorkspaceView === 'project-setup'" x-cloak class="story-workspace-scroll flex-1 overflow-y-auto custom-scrollb` |
| BI-2019 | 指令 | `x-cloak` | 5438 | 1 | `plan-2-workspace` | `<div x-show="storyError" x-cloak class="text-sm" style="color: var(--error, #b91c1c);" role="alert" x-text="storyError"></div>` |
| BI-2020 | 指令 | `x-cloak` | 5446 | 1 | `plan-3a-story-state` | `<div id="story-overview-scroll" class="story-workspace-scroll flex-1 overflow-y-auto custom-scrollbar" x-show="storyWorkspaceView !== 'project-setup'" x-cloak @` |
| BI-2021 | 指令 | `x-cloak` | 5448 | 1 | `plan-3a-story-state` | `<div id="story-overview-content" class="story-workspace-content story-overview-content" x-show="storyWorkspaceView === 'overview'" x-cloak>` |
| BI-2022 | 指令 | `x-cloak` | 5462 | 1 | `plan-3a-story-state` | `<div x-show="storyCurrentChapter()" x-cloak class="mt-1 text-xs" style="color: var(--text-tertiary);" x-text="storyTaskDockHeadline()"></div>` |
| BI-2023 | 指令 | `x-cloak` | 5537 | 1 | `plan-3a-story-state` | `<div x-show="storyCurrentChapter()" x-cloak class="px-4 pb-4">` |
| BI-2024 | 指令 | `x-cloak` | 5591 | 1 | `plan-3a-story-state` | `<div x-show="storyRefactorPreview" x-cloak class="mt-3 rounded p-3 text-xs" style="background: var(--bg-primary); border: 1px solid var(--border-primary);">` |
| BI-2025 | 指令 | `x-cloak` | 5606 | 1 | `plan-3a-story-state` | `<section x-show="storySelectedEntityId" x-cloak class="rounded border" style="background: var(--bg-secondary); border-color: var(--border-primary);">` |
| BI-2026 | 指令 | `x-cloak` | 5773 | 1 | `plan-3a-story-state` | `<div x-show="storyCommitDiff && storyCommitDiff.base_commit_id === commit.id" x-cloak class="pb-2 text-xs" style="color: var(--text-secondary);" x-text="storyCo` |
| BI-2027 | 指令 | `x-cloak` | 5780 | 1 | `plan-3a-story-state` | `<div id="story-delivery" class="story-workspace-content story-delivery-content" x-show="storyWorkspaceView === 'delivery'" x-cloak>` |
| BI-2028 | 指令 | `x-cloak` | 5791 | 1 | `plan-3a-story-state` | `<div x-show="storyWorkflow.error" x-cloak class="rounded border px-4 py-3 text-sm" style="background: var(--bg-secondary); border-color: var(--error, #b91c1c); ` |
| BI-2029 | 指令 | `x-cloak` | 5813 | 1 | `plan-3a-story-state` | `<div x-show="storyWorkflow.deliveryPreview?.issues?.length" x-cloak class="mt-4 space-y-2" role="alert">` |
| BI-2030 | 指令 | `x-cloak` | 5846 | 1 | `plan-4-settings` | `<div id="story-tools" class="story-workspace-content story-tools-content" x-show="storyWorkspaceView === 'tools'" x-cloak>` |
| BI-2031 | 指令 | `x-cloak` | 5866 | 1 | `plan-4-settings` | `<div x-show="storyError" x-cloak class="rounded px-4 py-3 text-sm" style="background: var(--bg-secondary); color: var(--error, #b91c1c); border: 1px solid var(-` |
| BI-2032 | 指令 | `x-cloak` | 5868 | 1 | `plan-4-settings` | `<section id="story-tool-rag" role="tabpanel" x-show="storyToolView === 'rag'" x-cloak class="rounded border" style="background: var(--bg-secondary); border-colo` |
| BI-2033 | 指令 | `x-cloak` | 5925 | 1 | `plan-4-settings` | `<div x-show="storyContextBundle" x-cloak class="px-3 pb-3" aria-live="polite">` |
| BI-2034 | 指令 | `x-cloak` | 5939 | 1 | `plan-4-settings` | `<section id="story-tool-jobs" role="tabpanel" x-show="storyToolView === 'jobs'" x-cloak class="space-y-5">` |
| BI-2035 | 指令 | `x-cloak` | 5971 | 1 | `plan-4-settings` | `<section x-show="storySelectedJob" x-cloak class="rounded border" style="background: var(--bg-secondary); border-color: var(--border-primary);">` |
| BI-2036 | 指令 | `x-cloak` | 5980 | 1 | `plan-4-settings` | `<section id="story-tool-backup" role="tabpanel" x-show="storyToolView === 'backup'" x-cloak class="grid gap-5 lg:grid-cols-2">` |
| BI-2037 | 指令 | `x-cloak` | 5981 | 1 | `plan-4-settings` | `…ry.create_backup')"></button><pre x-show="storyBackupResult" x-cloak class="rounded p-3 text-xs whitespace-pre-wrap" style="back…` |
| BI-2038 | 指令 | `x-cloak` | 5982 | 1 | `plan-4-settings` | `….restore_backup')"></button><pre x-show="storyRestoreResult" x-cloak class="rounded p-3 text-xs whitespace-pre-wrap" style="back…` |
| BI-2039 | 指令 | `x-cloak` | 5985 | 1 | `plan-4-settings` | `<section id="story-tool-data" role="tabpanel" x-show="storyToolView === 'data'" x-cloak class="space-y-5">` |
| BI-2040 | 指令 | `x-cloak` | 5986 | 1 | `plan-4-settings` | `…e><p x-show="storySearchQuery && !storySearchResults.length" x-cloak class="mt-2 text-sm" style="color: var(--text-tertiary);" x…` |
| BI-2041 | 指令 | `x-cloak` | 6006 | 1 | `plan-4-settings` | `<p x-show="storyUnifiedGraphError" x-cloak class="mt-2 text-xs" style="color: var(--error);" role="alert" x-text="storyUnifiedGraphError"></p>` |
| BI-2042 | 指令 | `x-cloak` | 6024 | 1 | `plan-5-agent` | `<div class="agent-toggle-wrap zen-hide" x-show="!agentOpen" x-cloak>` |
| BI-2043 | 指令 | `x-cloak` | 6046 | 1 | `plan-5-agent` | `x-cloak` |
| BI-2044 | 指令 | `x-cloak` | 6121 | 1 | `plan-5-agent` | `x-cloak` |
| BI-2045 | 指令 | `x-cloak` | 6134 | 1 | `plan-5-agent` | `x-cloak` |
| BI-2046 | 指令 | `x-cloak` | 6174 | 1 | `plan-5-agent` | `x-cloak` |
| BI-2047 | 指令 | `x-cloak` | 6188 | 1 | `plan-5-agent` | `x-cloak` |
| BI-2048 | 指令 | `x-cloak` | 6193 | 1 | `plan-5-agent` | `x-cloak` |
| BI-2049 | 指令 | `x-cloak` | 6212 | 1 | `plan-5-agent` | `x-cloak` |
| BI-2050 | 指令 | `x-cloak` | 6229 | 1 | `plan-5-agent` | `x-cloak` |
| BI-2051 | 指令 | `x-cloak` | 6241 | 1 | `plan-5-agent` | `<div x-show="agentActivityExpanded(turn.id)" x-cloak class="agent-activity-list" :id="'agent-activity-' + turn.id">` |
| BI-2052 | 指令 | `x-cloak` | 6291 | 1 | `plan-5-agent` | `x-cloak` |
| BI-2053 | 指令 | `x-cloak` | 6311 | 1 | `plan-5-agent` | `x-cloak` |
| BI-2054 | 指令 | `x-cloak` | 6349 | 1 | `plan-5-agent` | `<div x-show="turn.error_message" x-cloak data-agent-turn-error role="alert" class="agent-turn-error">` |
| BI-2055 | 指令 | `x-cloak` | 6352 | 1 | `plan-5-agent` | `<div x-show="turn.error_code" x-cloak data-agent-turn-error-code class="agent-turn-error-code" x-text="storyLabel('agent_error_code') + ': ' + turn.error_code">` |
| BI-2056 | 指令 | `x-cloak` | 6374 | 1 | `plan-5-agent` | `<div x-show="agentError" x-cloak data-agent-error role="alert" class="rounded px-3 py-2 text-xs" style="border: 1px solid var(--error, #b91c1c); color: var(--er` |
| BI-2057 | 指令 | `x-cloak` | 6465 | 1 | `plan-5-agent` | `x-cloak` |
| BI-2058 | 指令 | `x-cloak` | 6492 | 1 | `plan-3b-story-panels` | `x-cloak` |
| BI-2059 | 指令 | `x-cloak` | 6512 | 1 | `plan-3b-story-panels` | `<button type="button" class="px-2 py-1 rounded text-xs" style="color: var(--accent-primary);" x-cloak x-show="storyProjectReady()" @click="openStoryWorkspace()"` |
| BI-2060 | 指令 | `x-cloak` | 6528 | 1 | `plan-3b-story-panels` | `<div x-show="storyError" x-cloak class="mx-3 mt-3 px-3 py-2 rounded text-sm" style="background: var(--bg-primary); color: var(--error); border: 1px solid var(--` |
| BI-2061 | 指令 | `x-cloak` | 6560 | 1 | `plan-3b-story-panels` | `<div x-show="storyProjectReady()" x-cloak>` |
| BI-2062 | 指令 | `x-cloak` | 6561 | 1 | `plan-3b-story-panels` | `<section id="story-current-chapter-context" class="story-context-section px-3 py-3" x-show="storyCurrentChapter()" x-cloak>` |
| BI-2063 | 指令 | `x-cloak` | 6581 | 1 | `plan-3b-story-panels` | `<details id="story-context-linked-entities" class="story-context-section" open x-show="storyCurrentChapter()" x-cloak>` |
| BI-2064 | 指令 | `x-cloak` | 6602 | 1 | `plan-3b-story-panels` | `<details id="story-context-linked-relationships" class="story-context-section" x-show="storyCurrentChapter()" x-cloak>` |
| BI-2065 | 指令 | `x-cloak` | 6705 | 1 | `plan-3b-story-panels` | `<div x-show="storyRelationshipEditingId" x-cloak class="flex items-center justify-between gap-2 text-xs" style="color: var(--text-secondary);">` |
| BI-2066 | 指令 | `x-cloak` | 6957 | 1 | `plan-2-workspace` | `x-cloak` |
| BI-2067 | 指令 | `x-cloak` | 6979 | 1 | `plan-2-workspace` | `x-cloak` |
| BI-2068 | 指令 | `x-cloak` | 7004 | 1 | `plan-2-workspace` | `x-cloak` |
| BI-2069 | 指令 | `x-cloak` | 7026 | 1 | `plan-2-workspace` | `x-cloak` |
| BI-2070 | 指令 | `x-cloak` | 7159 | 1 | `plan-2-workspace` | `x-cloak` |
| BI-2071 | 指令 | `x-cloak` | 7487 | 1 | `plan-3b-story-panels` | `<div x-show="storySidebarError" x-cloak class="text-xs leading-5" style="color: var(--error, #b91c1c);" role="alert" x-text="storySidebarError"></div>` |
| BI-2072 | 指令 | `x-cloak` | 7541 | 1 | `plan-3b-story-panels` | `<div x-show="storySidebarError" x-cloak class="text-xs leading-5" style="color: var(--error, #b91c1c);" role="alert" x-text="storySidebarError"></div>` |
| BI-2073 | 指令 | `x-cloak` | 7592 | 1 | `plan-3b-story-panels` | `<div x-show="storySidebarError" x-cloak class="text-xs leading-5" style="color: var(--error, #b91c1c);" role="alert" x-text="storySidebarError"></div>` |
| BI-2074 | 指令 | `x-cloak` | 7634 | 1 | `plan-3b-story-panels` | `<div x-show="storySidebarError" x-cloak class="text-xs leading-5" style="color: var(--error, #b91c1c);" role="alert" x-text="storySidebarError"></div>` |
| BI-2075 | 指令 | `x-cloak` | 7664 | 1 | `plan-3b-story-panels` | `<div x-show="storyError" x-cloak class="text-xs leading-5" style="color: var(--error, #b91c1c);" role="alert" x-text="storyError"></div>` |
| BI-2076 | 指令 | `x-cloak` | 7695 | 1 | `plan-3b-story-panels` | `<div x-show="storyUnifiedGraphError" x-cloak class="text-xs leading-5" style="color: var(--error, #b91c1c);" role="alert" x-text="storyUnifiedGraphError"></div>` |
| BI-2077 | 指令 | `x-cloak` | 8744 | 1 | `plan-3b-story-panels` | `x-cloak` |
| BI-2078 | 指令 | `x-cloak` | 8776 | 1 | `plan-3b-story-panels` | `<div id="story-task-dock-content" x-show="storyTaskDockOpen" x-cloak class="story-task-dock-content story-task-dock-content-unified">` |
| BI-2079 | 指令 | `x-cloak` | 8807 | 1 | `plan-3b-story-panels` | `x-cloak` |
| BI-2080 | 指令 | `x-cloak` | 8819 | 1 | `plan-3b-story-panels` | `<div id="story-task-dock-summary-content" x-show="storyBottomDetailMode === 'tasks' && storyTaskDockMode === 'summary'" x-cloak class="story-task-dock-summary-c` |
| BI-2081 | 指令 | `x-cloak` | 8890 | 1 | `plan-3b-story-panels` | `<p x-show="graphError" x-cloak class="mt-1 px-1 text-xs" style="color: var(--error);" role="alert" x-text="graphError"></p>` |
| BI-2082 | 指令 | `x-cloak` | 8903 | 1 | `plan-3b-story-panels` | `<div id="graph-source-list" x-show="graphLoaded && graphData && graphData.nodes && graphData.nodes.length" x-cloak class="graph-source-list">` |
| BI-2083 | 指令 | `x-cloak` | 8917 | 1 | `plan-3b-story-panels` | `<aside id="graph-reference-inspector" x-show="graphFocusMode === 'references'" x-cloak class="graph-reference-inspector">` |
| BI-2084 | 指令 | `x-cloak` | 8930 | 1 | `plan-3b-story-panels` | `<div x-show="graphNodeReferencesError" x-cloak class="rounded p-3 text-xs" style="color: var(--error); border: 1px solid var(--error);" role="alert" x-text="gra` |
| BI-2085 | 指令 | `x-cloak` | 9310 | 1 | `plan-6-editor` | `<svg x-show="!isFavorite(currentNote)" x-cloak class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">` |
| BI-2086 | 指令 | `x-cloak` | 9356 | 1 | `plan-6-editor` | `<svg x-show="linkCopied" x-cloak class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">` |
| BI-2087 | 指令 | `x-cloak` | 9400 | 1 | `plan-6-editor` | `x-cloak` |
| BI-2088 | 指令 | `x-cloak` | 9556 | 1 | `plan-6-editor` | `x-cloak` |
| BI-2089 | 指令 | `x-cloak` | 9587 | 1 | `plan-6-editor` | `x-cloak` |
| BI-2090 | 指令 | `x-cloak` | 9608 | 1 | `plan-6-editor` | `x-cloak` |
| BI-2091 | 指令 | `x-cloak` | 9648 | 1 | `plan-6-editor` | `<div x-show="storySemanticError" x-cloak class="rounded px-3 py-2 text-xs" style="color: var(--error); background: var(--bg-primary); border: 1px solid var(--er` |
| BI-2092 | 指令 | `x-cloak` | 9758 | 1 | `plan-6-editor` | `<div id="editor-semantic-gutter" x-show="storyCurrentChapter()" x-cloak class="editor-semantic-gutter flex flex-wrap items-center gap-2 px-3 py-1.5 text-[11px]"` |
| BI-2093 | 指令 | `x-cloak` | 10067 | 1 | `plan-6-editor` | `x-cloak` |
| BI-2094 | 指令 | `x-cloak` | 10240 | 1 | `plan-2-workspace` | `x-cloak` |
| BI-2095 | 指令 | `x-cloak` | 10325 | 1 | `plan-2-workspace` | `x-cloak>` |
| BI-2096 | 指令 | `x-cloak` | 10412 | 1 | `plan-2-workspace` | `x-cloak>` |
| BI-2097 | 指令 | `x-cloak` | 10460 | 1 | `plan-2-workspace` | `x-cloak>` |
| BI-2098 | 指令 | `x-cloak` | 10509 | 1 | `plan-2-workspace` | `x-cloak>` |
| BI-2099 | 指令 | `x-cloak` | 10549 | 1 | `plan-2-workspace` | `x-cloak>` |
| BI-2100 | 指令 | `x-cloak` | 10615 | 1 | `plan-4-settings` | `x-cloak>` |
| BI-2101 | 指令 | `x-cloak` | 10704 | 1 | `plan-4-settings` | `<svg x-show="shareLinkCopied" x-cloak class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">` |
| BI-2102 | 指令 | `x-cloak` | 10822 | 1 | `plan-2-workspace` | `x-cloak` |
| BI-2103 | 指令 | `x-cloak` | 10842 | 1 | `plan-2-workspace` | `x-cloak` |
| BI-2104 | 指令 | `x-data` | 5347 | 1 | — | `<body x-data="noteApp" x-init="init()" style="background-color: var(--bg-primary);" :class="{'zen-mode-active': zenMode}">` |
| BI-2105 | 指令 | `x-effect` | 10546 | 1 | `plan-2-workspace` | `x-effect="if (showQuickSwitcher) { quickSwitcherResults = filterQuickSwitcher(quickSwitcherQuery); quickSwitcherIndex = 0; }"` |
| BI-2106 | 指令 | `x-html` | 6205 | 1 | `plan-5-agent` | `x-html="agentMessageHtml(turn.assistant_text)"` |
| BI-2107 | 指令 | `x-html` | 7367 | 1 | `plan-2-workspace` | `<div x-html="renderFolderRecursive(folder, 0, true)"></div>` |
| BI-2108 | 指令 | `x-html` | 7371 | 1 | `plan-2-workspace` | `<div x-html="renderRootItems()"></div>` |
| BI-2109 | 指令 | `x-html` | 7768 | 1 | `plan-4-settings` | `<div class="text-xs truncate" style="color: var(--text-tertiary);" x-html="(note.matches && note.matches.length > 0) ? note.matches[0].context : (note.folder \|\|` |
| BI-2110 | 指令 | `x-html` | 9788 | 1 | `plan-6-editor` | `x-html="(syntaxHighlightEnabled \|\| storySemanticHighlightActive()) ? highlightMarkdown(noteContent, storySemanticAnalysis) : ''"` |
| BI-2111 | 指令 | `x-html` | 9870 | 1 | `plan-6-editor` | `<span style="color: var(--text-primary);" x-html="field.valueHtml" @click="field.isUrl && $event.stopPropagation()"></span>` |
| BI-2112 | 指令 | `x-html` | 9936 | 1 | `plan-6-editor` | `<span style="color: var(--text-primary);" x-html="field.valueHtml"></span>` |
| BI-2113 | 指令 | `x-html` | 9947 | 1 | `plan-6-editor` | `x-html="renderedMarkdown"` |
| BI-2114 | 指令 | `x-init` | 5347 | 1 | — | `<body x-data="noteApp" x-init="init()" style="background-color: var(--bg-primary);" :class="{'zen-mode-active': zenMode}">` |
| BI-2115 | 指令 | `x-init` | 6164 | 1 | `plan-5-agent` | `<article class="agent-turn" data-agent-turn :data-turn-id="turn.id" :class="{ 'agent-turn-collapsed': agentTurnIsCollapsed(turn) }" x-init="turn.status === 'out` |
| BI-2116 | 指令 | `x-ref` | 10010 | 1 | `plan-6-editor` | `x-ref="drawingCanvasWrap"` |
| BI-2117 | 指令 | `x-ref` | 10015 | 1 | `plan-6-editor` | `x-ref="drawingCanvas"` |
| BI-2118 | 指令 | `x-transition` | 7253 | 1 | `plan-2-workspace` | `<div x-show="projectRootExpanded" x-transition class="border-t px-1.5 pb-1.5" style="border-color: var(--border-primary);">` |
| BI-2119 | 指令 | `x-transition:enter` | 5356 | 1 | — | `x-transition:enter="transition ease-out duration-200"` |
| BI-2120 | 指令 | `x-transition:enter` | 6844 | 1 | `plan-4-settings` | `x-transition:enter="transition ease-out duration-300"` |
| BI-2121 | 指令 | `x-transition:enter` | 6868 | 1 | `plan-4-settings` | `x-transition:enter="transition ease-out duration-200"` |
| BI-2122 | 指令 | `x-transition:enter` | 7216 | 1 | `plan-2-workspace` | `<div id="sidebar-file-panel" x-show="activePanel === 'files'" x-transition:enter="transition ease-out duration-150" x-transition:enter-start="opacity-0" x-trans` |
| BI-2123 | 指令 | `x-transition:enter` | 7275 | 1 | `plan-2-workspace` | `<div x-show="favoritesExpanded" x-transition:enter="transition ease-out duration-150" x-transition:enter-start="opacity-0 -translate-y-1" x-transition:enter-end` |
| BI-2124 | 指令 | `x-transition:enter` | 7434 | 1 | `plan-3b-story-panels` | `<div id="story-world-panel" x-show="activePanel === 'story-world'" x-transition:enter="transition ease-out duration-150" x-transition:enter-start="opacity-0" x-` |
| BI-2125 | 指令 | `x-transition:enter` | 7493 | 1 | `plan-3b-story-panels` | `<div id="story-entities-panel" x-show="activePanel === 'story-entities'" x-transition:enter="transition ease-out duration-150" x-transition:enter-start="opacity` |
| BI-2126 | 指令 | `x-transition:enter` | 7547 | 1 | `plan-3b-story-panels` | `<div id="story-relations-panel" x-show="activePanel === 'story-relations'" x-transition:enter="transition ease-out duration-150" x-transition:enter-start="opaci` |
| BI-2127 | 指令 | `x-transition:enter` | 7598 | 1 | `plan-3b-story-panels` | `<div id="story-threads-panel" x-show="activePanel === 'story-threads'" x-transition:enter="transition ease-out duration-150" x-transition:enter-start="opacity-0` |
| BI-2128 | 指令 | `x-transition:enter` | 7640 | 1 | `plan-3b-story-panels` | `<div id="story-rag-panel" x-show="activePanel === 'story-rag'" x-transition:enter="transition ease-out duration-150" x-transition:enter-start="opacity-0" x-tran` |
| BI-2129 | 指令 | `x-transition:enter` | 7670 | 1 | `plan-3b-story-panels` | `<div id="story-graph-panel" x-show="activePanel === 'story-graph'" x-transition:enter="transition ease-out duration-150" x-transition:enter-start="opacity-0" x-` |
| BI-2130 | 指令 | `x-transition:enter` | 7701 | 1 | `plan-4-settings` | `<div x-show="activePanel === 'search'" x-transition:enter="transition ease-out duration-150" x-transition:enter-start="opacity-0" x-transition:enter-end="opacit` |
| BI-2131 | 指令 | `x-transition:enter` | 7799 | 1 | `plan-4-settings` | `<div x-show="activePanel === 'tags'" x-transition:enter="transition ease-out duration-150" x-transition:enter-start="opacity-0" x-transition:enter-end="opacity-` |
| BI-2132 | 指令 | `x-transition:enter` | 7881 | 1 | `plan-4-settings` | `<div x-show="activePanel === 'outline'" x-transition:enter="transition ease-out duration-150" x-transition:enter-start="opacity-0" x-transition:enter-end="opaci` |
| BI-2133 | 指令 | `x-transition:enter` | 7925 | 1 | `plan-4-settings` | `<div id="backlinks-panel" x-show="activePanel === 'backlinks'" x-transition:enter="transition ease-out duration-150" x-transition:enter-start="opacity-0" x-tran` |
| BI-2134 | 指令 | `x-transition:enter` | 7994 | 1 | `plan-4-settings` | `<div x-show="activePanel === 'shared'" x-transition:enter="transition ease-out duration-150" x-transition:enter-start="opacity-0" x-transition:enter-end="opacit` |
| BI-2135 | 指令 | `x-transition:enter` | 10232 | 1 | `plan-2-workspace` | `x-transition:enter="transition ease-out duration-100"` |
| BI-2136 | 指令 | `x-transition:enter` | 10754 | 1 | `plan-4-settings` | `x-transition:enter="transition ease-out duration-200"` |
| BI-2137 | 指令 | `x-transition:enter-end` | 5358 | 1 | — | `x-transition:enter-end="opacity-100"` |
| BI-2138 | 指令 | `x-transition:enter-end` | 6846 | 1 | `plan-4-settings` | `x-transition:enter-end="opacity-60 translate-y-0"` |
| BI-2139 | 指令 | `x-transition:enter-end` | 6870 | 1 | `plan-4-settings` | `x-transition:enter-end="opacity-100 translate-y-0"` |
| BI-2140 | 指令 | `x-transition:enter-end` | 7216 | 1 | `plan-2-workspace` | `… ease-out duration-150" x-transition:enter-start="opacity-0" x-transition:enter-end="opacity-100" class="sidebar-file-panel flex flex-col h-ful…` |
| BI-2141 | 指令 | `x-transition:enter-end` | 7275 | 1 | `plan-2-workspace` | `<div x-show="favoritesExpanded" x-transition:enter="transition ease-out duration-150" x-transition:enter-start="opacity-0 -translate-y-1" x-transition:enter-end` |
| BI-2142 | 指令 | `x-transition:enter-end` | 7434 | 1 | `plan-3b-story-panels` | `… ease-out duration-150" x-transition:enter-start="opacity-0" x-transition:enter-end="opacity-100" class="flex flex-col h-full">` |
| BI-2143 | 指令 | `x-transition:enter-end` | 7493 | 1 | `plan-3b-story-panels` | `… ease-out duration-150" x-transition:enter-start="opacity-0" x-transition:enter-end="opacity-100" class="flex flex-col h-full">` |
| BI-2144 | 指令 | `x-transition:enter-end` | 7547 | 1 | `plan-3b-story-panels` | `… ease-out duration-150" x-transition:enter-start="opacity-0" x-transition:enter-end="opacity-100" class="flex flex-col h-full">` |
| BI-2145 | 指令 | `x-transition:enter-end` | 7598 | 1 | `plan-3b-story-panels` | `… ease-out duration-150" x-transition:enter-start="opacity-0" x-transition:enter-end="opacity-100" class="flex flex-col h-full">` |
| BI-2146 | 指令 | `x-transition:enter-end` | 7640 | 1 | `plan-3b-story-panels` | `… ease-out duration-150" x-transition:enter-start="opacity-0" x-transition:enter-end="opacity-100" class="flex flex-col h-full">` |
| BI-2147 | 指令 | `x-transition:enter-end` | 7670 | 1 | `plan-3b-story-panels` | `… ease-out duration-150" x-transition:enter-start="opacity-0" x-transition:enter-end="opacity-100" class="flex flex-col h-full">` |
| BI-2148 | 指令 | `x-transition:enter-end` | 7701 | 1 | `plan-4-settings` | `<div x-show="activePanel === 'search'" x-transition:enter="transition ease-out duration-150" x-transition:enter-start="opacity-0" x-transition:enter-end="opacit` |
| BI-2149 | 指令 | `x-transition:enter-end` | 7799 | 1 | `plan-4-settings` | `<div x-show="activePanel === 'tags'" x-transition:enter="transition ease-out duration-150" x-transition:enter-start="opacity-0" x-transition:enter-end="opacity-` |
| BI-2150 | 指令 | `x-transition:enter-end` | 7881 | 1 | `plan-4-settings` | `<div x-show="activePanel === 'outline'" x-transition:enter="transition ease-out duration-150" x-transition:enter-start="opacity-0" x-transition:enter-end="opaci` |
| BI-2151 | 指令 | `x-transition:enter-end` | 7925 | 1 | `plan-4-settings` | `… ease-out duration-150" x-transition:enter-start="opacity-0" x-transition:enter-end="opacity-100" class="flex flex-col h-full">` |
| BI-2152 | 指令 | `x-transition:enter-end` | 7994 | 1 | `plan-4-settings` | `<div x-show="activePanel === 'shared'" x-transition:enter="transition ease-out duration-150" x-transition:enter-start="opacity-0" x-transition:enter-end="opacit` |
| BI-2153 | 指令 | `x-transition:enter-end` | 10234 | 1 | `plan-2-workspace` | `x-transition:enter-end="transform opacity-100 scale-100"` |
| BI-2154 | 指令 | `x-transition:enter-end` | 10756 | 1 | `plan-4-settings` | `x-transition:enter-end="opacity-100 transform scale-100"` |
| BI-2155 | 指令 | `x-transition:enter-start` | 5357 | 1 | — | `x-transition:enter-start="opacity-0"` |
| BI-2156 | 指令 | `x-transition:enter-start` | 6845 | 1 | `plan-4-settings` | `x-transition:enter-start="opacity-0 translate-y-4"` |
| BI-2157 | 指令 | `x-transition:enter-start` | 6869 | 1 | `plan-4-settings` | `x-transition:enter-start="opacity-0 -translate-y-2"` |
| BI-2158 | 指令 | `x-transition:enter-start` | 7216 | 1 | `plan-2-workspace` | `<div id="sidebar-file-panel" x-show="activePanel === 'files'" x-transition:enter="transition ease-out duration-150" x-transition:enter-start="opacity-0" x-trans` |
| BI-2159 | 指令 | `x-transition:enter-start` | 7275 | 1 | `plan-2-workspace` | `<div x-show="favoritesExpanded" x-transition:enter="transition ease-out duration-150" x-transition:enter-start="opacity-0 -translate-y-1" x-transition:enter-end` |
| BI-2160 | 指令 | `x-transition:enter-start` | 7434 | 1 | `plan-3b-story-panels` | `<div id="story-world-panel" x-show="activePanel === 'story-world'" x-transition:enter="transition ease-out duration-150" x-transition:enter-start="opacity-0" x-` |
| BI-2161 | 指令 | `x-transition:enter-start` | 7493 | 1 | `plan-3b-story-panels` | `<div id="story-entities-panel" x-show="activePanel === 'story-entities'" x-transition:enter="transition ease-out duration-150" x-transition:enter-start="opacity` |
| BI-2162 | 指令 | `x-transition:enter-start` | 7547 | 1 | `plan-3b-story-panels` | `<div id="story-relations-panel" x-show="activePanel === 'story-relations'" x-transition:enter="transition ease-out duration-150" x-transition:enter-start="opaci` |
| BI-2163 | 指令 | `x-transition:enter-start` | 7598 | 1 | `plan-3b-story-panels` | `<div id="story-threads-panel" x-show="activePanel === 'story-threads'" x-transition:enter="transition ease-out duration-150" x-transition:enter-start="opacity-0` |
| BI-2164 | 指令 | `x-transition:enter-start` | 7640 | 1 | `plan-3b-story-panels` | `<div id="story-rag-panel" x-show="activePanel === 'story-rag'" x-transition:enter="transition ease-out duration-150" x-transition:enter-start="opacity-0" x-tran` |
| BI-2165 | 指令 | `x-transition:enter-start` | 7670 | 1 | `plan-3b-story-panels` | `<div id="story-graph-panel" x-show="activePanel === 'story-graph'" x-transition:enter="transition ease-out duration-150" x-transition:enter-start="opacity-0" x-` |
| BI-2166 | 指令 | `x-transition:enter-start` | 7701 | 1 | `plan-4-settings` | `<div x-show="activePanel === 'search'" x-transition:enter="transition ease-out duration-150" x-transition:enter-start="opacity-0" x-transition:enter-end="opacit` |
| BI-2167 | 指令 | `x-transition:enter-start` | 7799 | 1 | `plan-4-settings` | `<div x-show="activePanel === 'tags'" x-transition:enter="transition ease-out duration-150" x-transition:enter-start="opacity-0" x-transition:enter-end="opacity-` |
| BI-2168 | 指令 | `x-transition:enter-start` | 7881 | 1 | `plan-4-settings` | `<div x-show="activePanel === 'outline'" x-transition:enter="transition ease-out duration-150" x-transition:enter-start="opacity-0" x-transition:enter-end="opaci` |
| BI-2169 | 指令 | `x-transition:enter-start` | 7925 | 1 | `plan-4-settings` | `<div id="backlinks-panel" x-show="activePanel === 'backlinks'" x-transition:enter="transition ease-out duration-150" x-transition:enter-start="opacity-0" x-tran` |
| BI-2170 | 指令 | `x-transition:enter-start` | 7994 | 1 | `plan-4-settings` | `<div x-show="activePanel === 'shared'" x-transition:enter="transition ease-out duration-150" x-transition:enter-start="opacity-0" x-transition:enter-end="opacit` |
| BI-2171 | 指令 | `x-transition:enter-start` | 10233 | 1 | `plan-2-workspace` | `x-transition:enter-start="transform opacity-0 scale-95"` |
| BI-2172 | 指令 | `x-transition:enter-start` | 10755 | 1 | `plan-4-settings` | `x-transition:enter-start="opacity-0 transform scale-95"` |
| BI-2173 | 指令 | `x-transition:leave` | 5359 | 1 | — | `x-transition:leave="transition ease-in duration-150"` |
| BI-2174 | 指令 | `x-transition:leave` | 6871 | 1 | `plan-4-settings` | `x-transition:leave="transition ease-in duration-150"` |
| BI-2175 | 指令 | `x-transition:leave` | 7275 | 1 | `plan-2-workspace` | `…late-y-1" x-transition:enter-end="opacity-100 translate-y-0" x-transition:leave="transition ease-in duration-100" x-transition:leave-start=…` |
| BI-2176 | 指令 | `x-transition:leave` | 10235 | 1 | `plan-2-workspace` | `x-transition:leave="transition ease-in duration-75"` |
| BI-2177 | 指令 | `x-transition:leave` | 10757 | 1 | `plan-4-settings` | `x-transition:leave="transition ease-in duration-150"` |
| BI-2178 | 指令 | `x-transition:leave-end` | 5361 | 1 | — | `x-transition:leave-end="opacity-0"` |
| BI-2179 | 指令 | `x-transition:leave-end` | 6873 | 1 | `plan-4-settings` | `x-transition:leave-end="opacity-0 -translate-y-1"` |
| BI-2180 | 指令 | `x-transition:leave-end` | 7275 | 1 | `plan-2-workspace` | `…ease-in duration-100" x-transition:leave-start="opacity-100" x-transition:leave-end="opacity-0" class="mt-1">` |
| BI-2181 | 指令 | `x-transition:leave-end` | 10237 | 1 | `plan-2-workspace` | `x-transition:leave-end="transform opacity-0 scale-95"` |
| BI-2182 | 指令 | `x-transition:leave-end` | 10759 | 1 | `plan-4-settings` | `x-transition:leave-end="opacity-0 transform scale-95"` |
| BI-2183 | 指令 | `x-transition:leave-start` | 5360 | 1 | — | `x-transition:leave-start="opacity-100"` |
| BI-2184 | 指令 | `x-transition:leave-start` | 6872 | 1 | `plan-4-settings` | `x-transition:leave-start="opacity-100"` |
| BI-2185 | 指令 | `x-transition:leave-start` | 7275 | 1 | `plan-2-workspace` | `…te-y-0" x-transition:leave="transition ease-in duration-100" x-transition:leave-start="opacity-100" x-transition:leave-end="opacity-0" class="mt-…` |
| BI-2186 | 指令 | `x-transition:leave-start` | 10236 | 1 | `plan-2-workspace` | `x-transition:leave-start="transform opacity-100 scale-100"` |
| BI-2187 | 指令 | `x-transition:leave-start` | 10758 | 1 | `plan-4-settings` | `x-transition:leave-start="opacity-100 transform scale-100"` |
