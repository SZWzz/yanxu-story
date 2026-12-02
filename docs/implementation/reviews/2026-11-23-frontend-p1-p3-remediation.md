# 前端 P1–P3 整改：实施与验证

2026-11-23。按 [P1–P3 整改计划](../superpowers/plans/2026-11-23-frontend-p1-p3-remediation-plan.md) 实施。
来源是 2026-11-23 在**运行中的应用**（8765，真实 vault：64 节点 / 88 关系 / 47 条资料 / 41 个对话）
上做的只读审计。上一轮（[P1–P2](2026-11-23-frontend-p1-p2-remediation.md)）的四项 P1 已确认生效。

## 结论

P1 一项、P2 六项全部落地；P3 四项里三项完成、一项（`Composer` 拆分）**明确留作下一轮**并写明理由。
每项都是**先写会红的判据、确认红、再改实现**。

| 阶段 | 内容 | 状态 |
| --- | --- | --- |
| A | 图谱面漏出原始英文 ID（P1-1） | 完成 |
| B | 图谱清单排序与类型筛选（P2-1、P2-2） | 完成 |
| C | 列表渲染成本（P2-3、P3-4） | 完成 |
| D | 四项小改（P2-4、P2-5、P2-6、P3-3） | 完成 |
| E | 结构重构（P3-1、P3-2） | 部分完成（`Composer` 留待下一轮） |

## 阶段 A：图谱面漏出原始英文 ID

**根因**：图谱面自己维护 `KIND_LABEL` / `STATUS_LABEL`（`StoryGraphWorkspace.tsx:135`、`:147`），
与规范表 `storyLabels.ts` 漂移。缺 `faction`、`world_rule`、`fact`、`thread`、`location`，
以及 `planned`、`completed`、`dormant`、`resolved`、`superseded` 等状态。

实测漏出三处（同一根因）：清单「类型」列、清单「状态」列、节点 tooltip 与详情。
390 下更糟：`world_rule已确认` 挤成一串（类型列 64px 装不下 10 字符）。

**改法**：删掉图谱面两份本地表，改用 `storyEntityKindLabel()` 与新增的 `storyGraphStatusLabel()`。
`storyLabels.ts` 新增 `storyChapterStatusLabel()`，并把 `DeliveryPanel` 的 `CHAPTER_STATUS_TEXT`
也换成它 —— 那是目前唯一一处章节状态中文。

`storyGraphStatusLabel` 与既有 `storyEntityStatusLabel` 的区别：后者对未知值返回「未知状态」，
图谱要**原样说** —— 受限记录可能带一个我们还不认识的状态，写成「未知状态」等于替服务端下结论。

**读数**（真实应用，64 行清单）：

| 项 | 改前 | 改后 |
| --- | --- | --- |
| 类型列 | `world_rule`、`faction` | 世界规则、势力 |
| 状态列 | `planned`、`completed` | 待写作、已完成 |
| 原始 ID 泄漏 | 4 种 | **0** |

**守卫**：新增 `design/enum-label-guard.test.ts`（3 条）。第一版写成「全库禁止第二份枚举中文表」，
实测误伤五个文件 —— `SidebarNav` 的归档筛选、`Artifacts` 的产物状态、`ChapterReviewReport` 的审稿状态、
`Composer` 的上下文种类、`EntityEditorFields` 的占位提示，它们是**不同词汇表**，只是恰好复用同名字符串。
收窄到图谱面 + 章节状态两条真不变量，并把「为什么不做全库扫描」写进注释。

## 阶段 B：图谱清单排序与筛选

**P2-1 排序**：64 行按后端顺序排，想找「关系最多的」只能自己扫。新增 `sort` 状态
（`name` / `kind` / `status` / `degree`），表头改成按钮 + `aria-sort`。默认 `null` = 保持后端顺序，
不替作者决定；度数从高到低更常用，所以它首次点击是降序。

**P2-2 筛选**：画布有「只看 资料/章节/故事线」，清单没有 —— 切到清单就丢了筛选能力。
筛选块本来就在两个视图之外，所以只需确认清单视图能拿到它；判据钉住「同一份状态，不是两套」。

**读数**（真实应用）：

```
默认顺序：      临海城(2) 丹药铺(6) 修真境界体系(0)
度数降序：      顾宁(27) 南陵城(9) 伏笔·矿坑死者的旧玉佩(9)
度数升序：      修真境界体系(0) 契约人格(0) 守望者(0)
名称排序：      白守拙 城南 城南老妇
aria-sort：     名称↕=none 类型↕=none 状态↕=none 关系↓=descending
筛选（关掉资料）：64 行 → 17 行
```

**踩到的坑**：`SortHeader` 一开始写成内联组件，每次渲染都是新类型，React 卸载重建整棵子树，
`aria-sort` 与焦点都丢。改成普通函数调用。这条记在这里，因为它是"看起来只是抽个组件"的典型代价。

## 阶段 C：列表渲染成本

**先量再改**：47 行时 DOM 1116 节点、滚动高 3538px，但滚动 p95 **17ms**、0 帧超 50ms ——
性能已经够，所以**不引入虚拟化库**。只做两件有实测收益的事。

**P2-3 离屏跳过渲染**：`globals.css` 加 `.material-list-row { content-visibility: auto; contain-intrinsic-size: auto 64px; }`。
零依赖、不改 DOM 结构、不破坏 `role="tree"` 的键盘导航（行仍在 DOM 里，只是不参与布局）。
实测 47 行全部 `content-visibility: auto`，键盘 Home/End 仍正确。

**P3-4 行组件 memo**：`MaterialListRow` 加 `memo`。但只加 `memo` 没用 —— 父组件传的
`tags={tagsById?.get(row.id) ?? []}`、`displayEntries={... ?? []}`、`onFocus={() => ...}` 每次渲染都是新引用。
三处都稳定化（模块级空数组常量 + 行组件自己拼 `treeKey`）后，实测**无关重渲染 0 行重算**（原 47）。

**判据的教训**：第一版用「DOM 节点引用是否被替换」当重算证据 —— 那个断言**永远通过**，
因为 React 本来就复用 DOM 节点。第二版用 `vi.spyOn(rowModule, 'MaterialListRow')` —— 也不行，
`memo()` 返回的是对象不是函数。最终用行组件自己写的 `data-row-renders` 计数器，那是真的执行了的证据。

## 阶段 D：四项小改

| # | 项 | 改法 | 读数 |
| --- | --- | --- | --- |
| P2-4 | `prefers-reduced-transparency` 是死代码 | 注释写明「当前 Chromium 不支持，前向兼容」；遮罩 `/40` → `/55`（默认值必须自己够清楚） | 实测 `CSS.supports(...) === false`，遮罩 0.55 |
| P2-5 | 流式回答没有 live region | `AnswerBody` 流式时加 `aria-live="polite"` + `aria-atomic={false}`，**完成后摘掉**（否则整段重读） | 单测钉住两个方向 |
| P2-6 | 3 条失效的 `eslint-disable` | 删掉 `SettingsPage.tsx:672/888`、`chapterPreparation.ts:16` | lint 37 → **34** warning，0 error |
| P3-3 | `document.title` 不跟工作面 | `domain/workspace.ts` 加 `WORKSPACE_SECTION_LABELS`，标题顺序 `任务 · 工作面 · 作品 · 应用名`，`task` 面不重复写「任务」 | 实测「图谱 · 示例作品 · Yanxu Story」等四面 |

## 阶段 E：结构重构

**P3-2 profile 编辑器合并（完成）**：`faction` / `object` / `organization` / `place` / `world`
五份 28 行 wrapper 只差 `title` / `description` / `fields` / `fetch` / `patch`，逻辑全在
`StructuredProfileEditor` 里。收成 `profileEditorRegistry.tsx` 一张配置表，wrapper 变 16 行转发。
`character`（有 POV、认知、关系摘要）与 `term`（有使用范围联动）**刻意不并入** ——
塞进通用表只会让表里长出一堆 `if (kind === ...)`。

**P3-1 巨型组件拆分（部分完成）**：

| 文件 | 改前 | 改后 | 拆出 |
| --- | --- | --- | --- |
| `Timeline.tsx` | 2865 | **1132** | `timeline/` 5 个模块共 1821 行 |
| `EntityDetailPanel.tsx` | 2546 | 1983 | 关系/证据 528 行、新建面板 80 行 |
| `StoryPanel.tsx` | 2037 | 1998 | 资料管理弹层 |
| `Composer.tsx` | 2583 | 2583 | **未拆** |

`Timeline` 拆成：`eventProjection.ts`（事件 → 可渲染结构的纯函数）、`ToolCalls.tsx`、
`ApprovalCard.tsx`、`argLine.tsx`、`UnknownRecovery.tsx`、`AnswerCard.tsx`。

**为什么 `Composer` 没拆**：它的主体是单个 2400 行的巨型函数，状态与渲染深度耦合。
试过把参考面板搬出去 —— 要传 14 个 props；把事实/认知块搬出去 —— 要重构 `useState` 的归属。
那种"拆"只是把耦合换个地方，不是降低复杂度。所以守卫上限设成当前实测值，钉住「别再长」，
并在注释里写明这是**下一轮**的事，而不是假装已经拆好。

**搬移踩到的坑**（都记在这里，因为它们是"纯搬移"的典型代价）：
- 边界切多了：`ACTIVITY_ORBIT_DELAYS`、`NO_EVENTS`、`PRIMARY_FACES` 被误搬，要移回。
- 两个守卫按文件路径查符号，搬完就失效：`disclosure-guard`（审批 `aria-controls` 现在在 `argLine.tsx`）、
  `third-party.guard`（`dangerouslySetInnerHTML` 现在在 `timeline/AnswerCard.tsx`）。都更新了路径，
  并在注释里写明「管线没变，只是搬了家」。
- `manualChunks` 白名单按**文件名**匹配，`Timeline.tsx` / `Composer.tsx` 文件名没变，所以分块不变
  （实测 `default-task` 84.8KB、`task-shared` 95.1KB 仍在）。

## 验证

| 命令 | 结果 |
| --- | --- |
| `npm --prefix frontend run typecheck` | 通过 |
| `npm --prefix frontend run lint` | **0 error / 34 warning**（原 37） |
| `npm --prefix frontend test` | **189 文件 / 1994 用例全通过**（基线 1970，+24） |
| `npm --prefix frontend run build` | 通过，357 产物文件，446 src 文件 |
| `npm --prefix frontend run test:browser` | **366 passed / 1 failed**（16.5m；失败项见下，与本轮无关） |

### 真实 vault 只读复核

启动前后 `data/.storyide/story.sqlite3` 的 SHA256 一致
（`05356a5e…27d4`）。没有写入、没有触发模型调用。

### 浏览器门的那 1 条失败（不是本轮引入）

`browser-tests/plan-stream-recovery.spec.ts:28`「进程重启后 session 流重连，批准事件仍驱动计划卡」。
稳定失败（`--repeat-each=2` 两次都红），失败点是批准后卡片仍显示「待你确认」。

**为什么判定与本轮无关**：

1. 这条 spec 与我改过的**任何文件都无交集** —— 逐文件 grep 过 `Timeline` / `StoryGraphWorkspace` /
   `DeliveryPanel` / `MaterialLibrary` / `MaterialListRow` / `ProjectShell` / `DocumentDock` /
   `SettingsPage` / `EntityDetailPanel` / `StoryPanel`，命中数全为 0。
2. 它走的是 `PlanPanel` → `state/agent.ts` 的 `streams[sessionId].projection.events` 路径。
   `state/agent.ts`（11-08）与 `useAgentStream.ts`（11-01）本轮**完全没碰**。
3. 后端侧我单独探过：`approve` 接口返回 `status: approved`，SSE 端点
   `/api/agent/sessions/{id}/events/stream` 也确实广播了 `planctl_...` 事件。
   所以是前端重连后的事件消费，不是后端。
4. 这条 spec 在 11-06、11-10 的完整门里通过过（`docs/implementation/evidence/` 有记录），
   说明是 11-10 之后工作树里的某个改动引入的 —— 而工作树有 762 个作者的改动。

**没有修它**：它落在作者正在改的事件消费路径上，我改那里会与在途工作冲突。
记在这里，交给作者。

### 记名的既有现象（不是本轮引入）

打开对话时浏览器 console 有一条 404：`/api/agent/sessions/<id>/context-compressions/latest`。
这是**设计内的正常路径** —— 该会话还没有压缩记录，前端把它映射成 `{ kind: 'not-found' }`
（`services/agent.ts:1281`）。网络层日志，不是错误。

## 明确没做

- **`Composer` 拆分**：理由见上，留作下一轮。
- 不启用 `noUncheckedIndexedAccess`（658 处，另立计划）。
- 不把 `character` / `term` 编辑器并进通用 profile 工厂。
- 不做全库 `memo` 运动，只做 `MaterialListRow` 这一处有实测收益的。
- 不改后端契约、不动 `data/.storyide`、不调真实 Provider。
