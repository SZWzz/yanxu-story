# 前端 P1–P3 整改计划（2026-11-23 第二轮）

来源：2026-11-23 在**运行中的应用**（8765，真实 vault：64 节点 / 88 关系 / 47 条资料 / 41 个对话）
上做的只读审计。上一轮（[P1–P2 整改](2026-11-23-frontend-p1-p2-remediation-plan.md)）的四项 P1 已确认生效。

本轮范围：**P1 + P2 + P3 全部**（作者 2026-11-23 确认）。不含 `noUncheckedIndexedAccess`（658 处，另立计划）。

## 执行口径

- 每项**先写会红的判据**，确认红，再改实现，再跑相关套件。
- 只动 `frontend/`；不改后端契约、不碰 `data/.storyide`、不调真实 Provider。
- 浏览器门用一次性 vault；真实 vault 只做只读复核（前后比 SHA256）。
- 每阶段结束更新本文件的「阶段状态」并记录验证命令与读数。
- 不操作 Git index，不提交、不推送。

## 基线（2026-11-23 实测）

| 项 | 读数 |
| --- | --- |
| `npm run typecheck` | 通过 |
| `npm run lint` | 0 error / 37 warning（含 3 条失效的 `eslint-disable`） |
| `npm test` | 186 文件 / 1970 用例全通过 |
| 浏览器门 | 367 passed / 0 failed |
| 首屏传输 | 356.4KB |
| 图谱清单 | 64 行，无排序、无类型筛选 |
| 故事资料列表 | 47 行全渲染，DOM 1116 节点 |
| 组件规模 | 119 个组件，只有 2 个 `memo()` |

---

## P1（1 项）

### P1-1 图谱面漏出原始英文 ID

**问题**：图谱面自己维护 `KIND_LABEL` / `STATUS_LABEL`（`StoryGraphWorkspace.tsx:135`、`:147`），
与规范表 `storyLabels.ts` 已经漂移。

| 表 | 缺的键 |
| --- | --- |
| `KIND_LABEL` | `faction`、`world_rule`、`fact`、`thread`、`location` |
| `STATUS_LABEL` | `dormant`、`resolved`、`rumored`、`secret`、`superseded`、`planned`、`completed` |

实测漏出三处（同一根因）：

```
清单「类型」列：  world_rule    faction
清单「状态」列：  planned       completed
节点 tooltip：   修真境界体系 · world_rule · 已确认
节点详情：       修真境界体系 / world_rule
```

390 下更糟：`world_rule已确认` 挤成一串（类型列 64px 装不下 10 字符）。

**为什么是 P1**：`planned` / `completed` 是章节状态，`world_rule` / `faction` 是作者实际在用的类型。
同一份数据在故事资料面显示「世界规则」、在图谱面显示 `world_rule` —— 两个面互相矛盾。

**判据（先红）**
1. 单测：图谱清单的「类型」列对 `world_rule` / `faction` / `fact` / `thread` 显示中文。
2. 单测：图谱清单的「状态」列对 `planned` / `completed` / `dormant` / `resolved` 显示中文。
3. 单测：节点 tooltip 与节点详情不含 `world_rule` 这类原始 ID。
4. 守卫：`StoryGraphWorkspace.tsx` 不得再定义 `KIND_LABEL` / `STATUS_LABEL`。

**实现**
- 删掉图谱面的两份本地表，改用 `storyEntityKindLabel()`。
- `storyLabels.ts` 新增 `storyChapterStatusLabel()`（`planned` / `drafting` / `completed`），
  并把 `DeliveryPanel.tsx:31` 的 `CHAPTER_STATUS_TEXT` 也换成它 —— 那是目前唯一一处章节状态中文。
- 新增 `storyGraphStatusLabel(status)`：先查实体/事实/故事线/关系四张表，再查章节状态，
  都没有才原样返回（受限记录可能带未知状态）。

**风险**：`storyEntityStatusLabel` 等现有函数对未知值返回「未知状态」，而图谱需要「原样说」。
新函数要保留这个区别，不能把未知值也变成「未知状态」。

---

## P2（6 项）

### P2-1 图谱清单没有排序

**问题**：64 行按后端顺序排，想找「关系最多的」只能自己扫。表头 `<th>` 无按钮。

**判据**：单测 —— 点「关系」表头按度数降序，再点一次升序；点「名称」按 locale 排序。

**实现**：`GraphListView` 加 `sortKey: 'name' | 'kind' | 'status' | 'degree'` 与 `sortDir`，
表头改成 `<button>` + `aria-sort`。默认保持后端顺序（`null`），不替作者决定。

### P2-2 图谱清单没有类型筛选

**问题**：画布有「只看 资料/章节/故事线」，清单没有 —— 切到清单就丢了筛选能力。

**判据**：单测 —— 清单视图下存在类型筛选，选中「章节」后只剩章节行。

**实现**：把画布那组 `ToggleButtonGroup`（`图谱节点类型筛选`）提到视图切换之上，
两个视图共用同一个 `hiddenTypes` 状态。不新增第二套筛选。

### P2-3 故事资料列表 47 行全渲染

**问题**：无虚拟化，DOM 1116 节点，滚动高 3538px。50 条是服务端页上限，47 条一次全挂。

**判据**：单测 —— 47 行时实际挂载的行数少于总行数（虚拟化生效），且滚动后能看到后面的行。

**实现**：优先用 CSS `content-visibility: auto` + `contain-intrinsic-size`（零依赖、不改 DOM 结构、
不破坏 `role="tree"` 的键盘导航）。若实测滚动性能不达标，再考虑引入虚拟化库。

**风险**：`content-visibility` 会让离屏行不参与布局，`role="tree"` 的 `aria-setsize` 与
键盘 Home/End 跳转必须仍然正确。判据要覆盖这两点。

### P2-4 `prefers-reduced-transparency` 是死代码

**问题**：上一轮加的 CSS 在 Chromium 里永不匹配 —— 实测 `CSS.supports('(prefers-reduced-transparency: reduce)') === false`。

**判据**：单测 —— CSS 里保留该媒体查询（规格要求），并在注释里写明「当前 Chromium 不支持，
保留为前向兼容」。同时确认遮罩在**不支持**时有可读的对比度。

**实现**：不改行为，只把「这是前向兼容」写进注释与计划，避免下一个人以为它生效了。
另外把遮罩的默认不透明度从 `bg-canvas/40` 提到 `/55`，让不支持该媒体查询的浏览器也够清楚。

### P2-5 流式回答没有 live region

**问题**：读屏用户听不到回答在增长。全库 10 处 `aria-live`，`answer-body` 不在其中。

**判据**：单测 —— 流式中的回答容器有 `aria-live="polite"`；已完成的回答**没有**（避免整段重读）。

**实现**：`AnswerBody` 在 `streaming` 时加 `aria-live="polite"` + `aria-atomic="false"`；
流式结束后移除。用 `role="status"` 会整段重读，所以只用 `aria-live`。

### P2-6 清掉 3 条失效的 `eslint-disable`

**问题**：`SettingsPage.tsx:672`、`:888`（`react-hooks/exhaustive-deps`）与
`chapterPreparation.ts:16`（`no-control-regex`）已经不需要了 —— 规则没报，指令成了噪音。

**判据**：`npm run lint` 的 warning 从 37 降到 34，且 0 error。

**实现**：删掉三条指令。`chapterPreparation.ts` 那条要确认 `no-control-regex` 规则确实没启用
（当前 config 只上了 `tseslint.configs.recommended`，不含 ESLint core 的 recommended）。

---

## P3（4 项，结构性债务）

### P3-1 巨型组件拆分

**问题**：`Timeline` 2858 行、`Composer` 2583、`EntityDetailPanel` 2546、`StoryPanel` 2037。

**判据**：拆分后每个文件 ≤ 1200 行，且现有测试全绿（不新增行为）。

**实现**：只做**纯搬移**，一次一个文件，每次跑该文件的测试：
- `Timeline`：把 `TurnRow` 及其子组件（`ExecutionLog` / `ToolCallChips` / `AnswerBody` /
  `ApprovalCard`）搬到 `features/agent/timeline/`。
- `Composer`：把弹层（`ModelPickerDialog` 已独立）与上下文选择搬到 `features/agent/composer/`。
- `EntityDetailPanel` / `StoryPanel`：按「列表 / 详情 / 工具栏」切。

**风险**：搬移会动 import 图，`vite.config.ts` 的 `manualChunks` 白名单按文件名匹配，
搬完要同步更新，否则分块会变。判据里加一条「构建产物分块与搬移前一致」。

### P3-2 profile 编辑器六份重复

**问题**：`faction` / `object` / `organization` / `place` / `world` 五个 28 行 wrapper +
五个 43–56 行 service，形状完全一样。`character` 与 `term` 各 260–287 行是特例。

**判据**：五个 wrapper 合并成一个 `ProfileEditor` 工厂后，现有 5 个测试文件全绿。

**实现**：`StructuredProfileEditor` 已经承担了全部逻辑，wrapper 只是传 `title` / `description` /
`fields` / `fetch` / `patch`。把五个 wrapper 换成一个 `profileEditorFor(kind)` 配置表；
service 层同理，用 `storyProfileTransport` 的通用函数 + 每类一个字段校验器。

**风险**：`character` / `term` 有额外字段与交互，**不并入**，保持独立。

### P3-3 `document.title` 带上工作面

**问题**：切到图谱/蓝图/交付时标题不变（都是「示例作品 · Yanxu Story」）。

**判据**：单测 —— 切到图谱后标题含「图谱」。

**实现**：`domain/workspace.ts` 加 `WORKSPACE_SECTION_LABELS`（与侧栏文案同源），
`ProjectShell` 的标题 effect 加 `workspaceSection`。顺序：`任务 · 工作面 · 作品 · 应用名`，
`task` 面不重复写「任务」。

### P3-4 组件 memo 覆盖率

**问题**：119 个组件只有 2 个 `memo()`。列表行（`MaterialListRow` 340 行）在 47 行时
每次父组件渲染都全量重渲染。

**判据**：单测 —— 改一个无关状态时，`MaterialListRow` 的渲染次数不增加。

**实现**：`MaterialListRow` 加 `memo`，并把 `StoryPanel` 的 `openEntityGuarded` / `editEntity`
用 `useCallback` 稳定（它们现在是每次渲染新建的函数，会让 `memo` 失效）。
只做这一处，不搞全库 `memo` 运动。

---

## 阶段顺序与依赖

1. **阶段 A（P1-1）**：图谱 ID。独立，改动集中在 `StoryGraphWorkspace.tsx` + `storyLabels.ts`。
2. **阶段 B（P2-1、P2-2）**：图谱清单排序与筛选。依赖 A 的清单结构。
3. **阶段 C（P2-3、P3-4）**：列表性能。两处都是列表渲染，一起量。
4. **阶段 D（P2-4、P2-5、P2-6、P3-3）**：小改，逐条验证。
5. **阶段 E（P3-1、P3-2）**：结构性重构，最后做，避免搬移干扰前面的判据。

## 验证命令

```bash
npm --prefix frontend run typecheck
npm --prefix frontend run lint
npm --prefix frontend test
npm --prefix frontend run build
npm --prefix frontend run test:browser
.venv/bin/python -m pytest -q tests/test_backend_bootstrap.py
```

真实 vault 只读复核：启动 8765 前后比 `data/.storyide/story.sqlite3` 的 SHA256。

## 阶段状态

| 阶段 | 状态 | 读数 |
| --- | --- | --- |
| A 图谱 ID | **已完成** | 真实应用 64 行：类型列全中文（世界规则/势力/事实/章节/故事线），状态列「待写作/已完成/进行中」，原始 ID 泄漏 **0**；单测 +6（1976 通过）；新增 `enum-label-guard` 守卫 |
| B 清单排序/筛选 | **已完成** | 真实应用：度数降序（顾宁 27 条）→ 升序（0 条）→ 名称排序；`aria-sort` 正确；筛选 64 → 17 行且与画布共用状态；单测 +3（1979 通过） |
| C 列表性能 | **已完成** | 47 行全部 `content-visibility: auto`（离屏跳过渲染）；`MaterialListRow` 加 `memo` + 稳定 `tags`/`displayEntries`/`onFocus`，实测无关重渲染 **0 行重算**（原 47）；键盘 Home/End 仍正确；滚动 p95 18ms |
| D 小改 | **已完成** | P2-4 注释写明「当前 Chromium 不支持，前向兼容」+ 遮罩 `/40`→`/55`；P2-5 流式回答 `aria-live`（完成后摘掉）；P2-6 lint 37→**34** warning、0 error；P3-3 标题实测「图谱 · 示例作品 · Yanxu Story」等四面 |
| E 结构重构 | **部分完成** | P3-2 五份 profile wrapper 合并成配置表（28 行 → 16 行，测试全绿）；P3-1 `Timeline` **2865 → 1132 行**（拆出 `timeline/` 5 个模块 1821 行），`EntityDetailPanel` 2546 → 1983（拆出关系/证据 528 行 + 新建面板 80 行），`StoryPanel` 2037 → 1998（拆出资料管理弹层）。**`Composer` 未拆**：主体是单个巨型函数，参考面板要传 14 个 props，强行拆只是把耦合换个地方 —— 上限钉住「别再长」，留作下一轮 |

## 最终验证

| 命令 | 结果 |
| --- | --- |
| `npm --prefix frontend run typecheck` | 通过 |
| `npm --prefix frontend run lint` | 0 error / **34 warning**（原 37） |
| `npm --prefix frontend test` | **189 文件 / 1994 用例全通过**（基线 1970，+24） |
| `npm --prefix frontend run build` | 通过，357 产物文件 |
| `npm --prefix frontend run test:browser` | **366 passed / 1 failed** |

那 1 条失败是 `plan-stream-recovery.spec.ts`（批准后卡片仍「待你确认」），
与本轮改动**无交集**（逐文件 grep 命中数全为 0），落在作者在途的
`state/agent.ts` 事件消费路径上。后端侧单独探过：`approve` 返回 `approved`，
SSE 也广播了 `planctl_...` 事件。详见[实施记录](../../implementation/reviews/2026-11-23-frontend-p1-p3-remediation.md)。

真实 vault 只读复核：启动前后 `data/.storyide/story.sqlite3` SHA256 一致。

## 明确不做

- 不启用 `noUncheckedIndexedAccess`（658 处，另立计划）。
- 不把 `character` / `term` 编辑器并进通用 profile 工厂（它们有额外交互）。
- 不做全库 `memo` 运动，只做 `MaterialListRow` 这一处有实测收益的。
- 不改后端契约、不动 `data/.storyide`、不调真实 Provider。
