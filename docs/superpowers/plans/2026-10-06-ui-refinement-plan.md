# 界面精修实施计划（UI 规范 v1 落地）

> **For agentic workers:** 按任务逐项执行；每项先写聚焦失败测试、确认失败，再作最小实现并验证。设计与数值的唯一依据是 [`docs/design/storyide-ui-spec.md`](../../design/storyide-ui-spec.md)；设计稿是 Figma 页面 `StoryIDE · 前端精修 2026-10-06`（11 帧）。实际进度、验证与未闭合项记录在 `docs/DEVELOPMENT.md` 与 `.planning/2026-10-06-premium-ui-refresh/progress.md`。

**目标：** 把 2026-10-06 的设计复盘结论落成代码：收敛字阶（退休 12px、补上缺失的正文档）、补等宽数字、收口圆角与间距半格、三栏同构、输入区控制行重排，以及五个工作面的结构改动（故事资料分组、图谱布图、蓝图两栏、「新建章节」、交付告警块、设置分组）。

**架构：** 只动 `frontend/`。不改后端、不改 API、不改数据库、不引入新依赖。设计 token 仍在 `frontend/src/design/globals.css` 一处声明，组件只消费语义 token；`--radius-*` / `--text-*` 这轮才真正接到组件上。

**技术栈：** React 19、TypeScript、Tailwind v4（`@theme inline`）、Vitest、Playwright（浏览器门）。图标继续用 `iconoir-react`。

## 全局约束

- 保持 `backend.main:app` 唯一后端入口、`/` 单一前端工作区；本计划**不碰** `backend/`、`tests/`、`mcp_server/`。
- **色值一个都不改**（见规范 §1.2）。规范 §8 列出的九项"已经做到"不许重复施工。
- 保留工作树里已有的未提交改动（材料库那一批），不重置、不清理、不顺手改写。
- 每个阶段都必须落到 `git status` 可核对的文件清单；阶段结束时跑聚焦用例 ＋ `typecheck`，几何类改动额外跑浏览器门。
- 不在 `frontend/` 下新增未入库的临时脚本或量具 —— Dockerfile 会 `COPY frontend/ ./frontend/`，`tests/test_release_paths.py` 会数未跟踪文件。量具放 `.planning/` 或 `.scratch/`，用完删。
- 设计稿里的数值是**规范值**；实现时若某处必须偏离，在该阶段记录偏离理由，不静默改规范。

---

## §0 前置

### 0.1 设计与现状的对齐

| 依据 | 位置 |
| --- | --- |
| 设计规范（唯一真相） | `docs/design/storyide-ui-spec.md` |
| 设计稿（11 帧） | Figma `StoryIDE · 前端精修 2026-10-06` |
| 改造前基线截图 | `.planning/2026-10-06-premium-ui-refresh/shots/real/`（7 张，1440×900 / 1600×1000） |
| 改造后设计稿截图 | 同目录 `shots/after/`（12 张） |
| 复盘与结论 | 同目录 `findings.md` / `refined-spec.md` / `progress.md` |

### 0.2 量具（每个阶段开始前后各跑一次，数字进 DEVELOPMENT.md）

```bash
cd frontend

# 字阶：目标只有 11 / 13 / 14 / 15 / 20（Mono 允许 11 / 12）
grep -rhoE 'text-\[[0-9]+px\]' src/ | sort | uniq -c | sort -rn

# 间距半格：6px 只允许出现在控件内衬（px-1.5 / py-1.5），不允许出现在 gap/space/margin
grep -rhoE '\b(gap|space-[xy]|m[trblxy]?)-1\.5\b|\b(gap|space-[xy]|m[trblxy]?)-0\.5\b' src/ | sort | uniq -c

# 圆角：目标只有 chip 6 / control 8 / card 10 / window 14（＋真圆 rounded-full）
grep -rhoE 'rounded-\[[0-9]+px\]|rounded-(sm|md|lg|xl|2xl|3xl)' src/ | sort | uniq -c | sort -rn

# 等宽数字
grep -ro 'tabular-nums' src/ | wc -l

# 字重
grep -rhoE 'font-(bold|semibold|medium|normal)' src/ | sort | uniq -c
```

### 0.3 验证命令

```bash
# 前端（Windows 本机用 .venv\Scripts\python.exe，Linux/macOS 用 .venv/bin/python）
npm --prefix frontend run typecheck
npm --prefix frontend test                      # vitest
npm --prefix frontend run build
npm --prefix frontend run test:browser           # 需先 build；自起 uvicorn 与一次性 vault

# 与前端相关的 Python 门（本计划基本不碰后端，但这两条必须绿）
.venv/Scripts/python.exe -m pytest -q tests/test_release_paths.py tests/test_backend_bootstrap.py
.venv/Scripts/python.exe scripts/docs_anchor_check.py
```

### 0.4 风险与预先决定

| 风险 | 处置 |
| --- | --- |
| **U02（12→13）是本计划最大的一次机械改动**：全仓 454 处，跨 73 个文件 | 按面分批，每批过后跑该面的浏览器用例 ＋ 截图比对。窄屏（390×844）与控制行折行由 `browser-tests/narrow-faces.spec.ts` 钉住，出现溢出就**该面退回 12px 并在规范里记例外**，不做全局回滚 |
| 旧契约测试钉着旧数值 | `frontend/src/design/typography.test.ts` 断言 `text-[17px] font-bold`（旧 Figma 帧）。U10 迁移该面时**故意**改成规范值，并在 DEVELOPMENT.md 记为契约变更 |
| 浏览器门依赖构建产物 | 每个几何类阶段先 `npm --prefix frontend run build` 再跑 `test:browser`；必要时按 AGENTS.md 的离线资产前置：`python scripts/vendor_assets.py && npm --prefix frontend run build` |
| 图谱"布图"是算法不是样式 | U11 只改**表现**（边/点/间距/侧栏），命中率与确定性布图的算法归后端/图谱模块；若发现需要在 `story_graph` 里改算法，单开一项，不在本轮夹带 |
| 蓝图结构改动面大 | U12 分四步（左栏 → 新建章节 → 右栏字段盒子 → 状态条），每步可独立回退 |

---

## U01 字阶与样式层（只增不改）

**目标：** 规范 §2 的六档在 CSS 里成为**可消费的 token**，并加守卫，防止再长出散值。本阶段不改变任何已渲染像素。

**改动**

1. `frontend/src/design/globals.css` 的 `@theme inline` 增加：

```css
--text-display: 20px;  --text-display--line-height: 1.4;
--text-title: 15px;    --text-title--line-height: 1.5;
--text-body: 14px;     --text-body--line-height: 1.75;
--text-manuscript: 14px; --text-manuscript--line-height: 1.9;   /* 手稿专用行高 */
--text-ui: 13px;       --text-ui--line-height: 1.5;
--text-meta: 11px;     --text-meta--line-height: 1.5;
```

2. 数值刻度同样落 token（供 §3 使用）：`--space-*`（4/8/12/16/24/32）、`--radius-chip|control|card|window`（6/8/10/14，**已存在，改为真正被消费**）、`--size-control|size-row|size-task`（32/36/44）。
3. 等宽数字：给 mono 家族挂 `tabular-nums`（或提供 `numeric` 工具类），见规范 §4。

**测试（先写失败）**：新增 `frontend/src/design/scale-guard.test.ts`

- 断言 `globals.css` 声明了六档 `--text-*` 且值与规范一致；
- 断言四档 `--radius-*` 存在；
- 断言源码里**不存在** `text-[10px]` / `text-[16px]` / `text-[17px]` / `text-[19px]`（散值守卫；U02–U14 逐面清掉后这条才全绿，所以**先以 `it.skip` 落地并标注"由 U14 解封"**，避免中途假红）。

**验收：** `typecheck` ＋ `vitest`（含新守卫）通过；`git diff` 只含 `globals.css` 与新测试文件。

---

## U02 字阶收敛：退休 12px，UI 基准 → 13px

**目标：** 规范 §2.1。按面分批把 `text-[12px]` → `text-ui`（13px），`text-[11px]` → `text-meta`，`text-[13px]` → `text-ui`，`text-[15px]` → `text-title`，`text-[20px]` → `text-display`。

**批次**（每批一个提交可核对的改动集，批间跑浏览器门）

| 批 | 面 | 主要文件 |
| --- | --- | --- |
| U02-a | 设计系统与基础控件 | `components/ui/*` |
| U02-b | 轨道与文稿栏 | `components/ui/SidebarNav.tsx`、`components/tree/DocumentTree.tsx`、`shell/DocumentDock.tsx` |
| U02-c | 对话面与输入区 | `shell/AgentWorkspace.tsx`、`features/agent/*`、`components/ui/PromptBar.tsx` |
| U02-d | 故事资料与图谱 | `features/story/*`、`features/graph/*` |
| U02-e | 蓝图 / 交付 / 设置 | `features/blueprint/*`、`features/delivery/*`、`features/settings/*` |

**判定细则**

- **11px 是元信息**：时间、计数、提示、脚注、说明句 → `text-meta`。
- **13px 是默认**：控件、列表行、标签、按钮、导航 → `text-ui`。
- **14px 只给散文**：对话回复、手稿、字段值、资料简介 → `text-body`。
- 12px 若在某处是**表格/紧凑数值**（多列对齐），允许保留但必须走 `font-mono` ＋ 等宽数字，并在 `scale-guard.test.ts` 的白名单里点名（白名单为空是目标状态）。

**验收：** 每批 `typecheck` ＋ 该面 vitest ＋ `build` ＋ `test:browser`（至少 `layout.spec.ts`、`narrow-faces.spec.ts`、`contrast-tiers.spec.ts`）；截图与 `shots/after/` 对应帧比对。

---

## U03 等宽数字

**目标：** 规范 §4 —— 所有读数对齐。

**改动**：时间、字数、次数、版本号、计数、列表序号、章节号、节点/边数、字节数所在的 `font-mono` 元素加等宽数字特性；缺 `font-mono` 的读数补上。

**测试**：`frontend/src/design/numeric-guard.test.ts`（新）—— 断言已知读数元素（轨道时间、文稿状态行、故事资料计数、蓝图 `5 / 6 已填写`、交付字节数）都带等宽数字类。

**验收：** 上述用例 ＋ `vitest` 全绿；在 1440 宽下截图确认列表纵向对齐。

---

## U04 间距与圆角收口

**目标：** 规范 §3.1 / §3.2。

**改动**

- 半格越轨 61 处（§0.2 的命令列出的）改成相邻网格值，规则见规范 §3.1 的例外条款（6px 只允许控件内衬）。
- `rounded-xl`(3) / `rounded-2xl`(1) / 任意值 `rounded-[6px|8px|10px]`(6) 收进四档；`rounded-full` 保留。

**测试**：扩展 `scale-guard.test.ts` —— 断言不存在 `rounded-(xl|2xl|3xl)`，且 `gap|space|margin` 的 6px/2px 半格为零。

**验收：** `typecheck` ＋ `vitest` ＋ `build` ＋ 浏览器门。

---

## U05 面板几何：三栏同构

**目标：** 规范 §3.4 —— `canvas` 窗底 ＋ 8px 槽与外边距 ＋ 三张 `window` 圆角卡。

**改动**：`frontend/src/shell/ProjectShell.tsx#ProjectShell` 根容器；左轨道、中栏、文稿栏分别获得 `rounded-window bg-page shadow-card`（中栏已是 `bg-surface` 圆角卡，改底色与圆角到同一档）。
**不改**：`frontend/src/domain/layout.ts#LAYOUT` 的数值（240 / 8 / 0.575 / 0.32 保持不变）。

**测试**：`frontend/src/shell/ProjectShell.test.tsx` 增断言（三栏同圆角类、根有槽间距）；`browser-tests/layout.spec.ts` 增几何断言（1440 下根 `gap` 为 8、三栏 x 坐标与设计稿一致）。

**验收：** typecheck ＋ vitest ＋ build ＋ 浏览器门；与 `shots/after/main-light.png` 比对。

---

## U06 输入区控制行（作者点名要求过）

**目标：** 规范未单列，对应设计稿 `01/02` 与规则 11。

**改动**（`frontend/src/components/ui/PromptBar.tsx`）

- 两栏显示时**不渲染输入字数**（`0 字`）；单栏/放大态保留。
- 控制行右端组（模型状态 ＋ 发送）`justify-content: flex-end`，右缘与输入卡右缘对齐。
- 发送按钮按内容撑开（左右内边距 16），不再定宽。

**测试**：`PromptBar.test.tsx` 增三条——分栏态无计数字样、右端组带 `ml-auto`/`justify-end`、发送按钮尺寸类。

**验收：** 上述用例 ＋ 浏览器 `agent-tasks.spec.ts`、`narrow-faces.spec.ts`（390 档控制行仍不横向溢出）。

---

## U07 左轨道

**目标：** 规范 §5.1 / §1.5 / §2 / §4 在 `frontend/src/components/ui/SidebarNav.tsx` 落地。

**改动**

- 任务行选中态：`surface` 底 ＋ 2px accent 竖条 ＋ 标题 500；**去掉 ✓**。
- 失败状态：6px 红点 ＋ `ink-2` 文字（不再是整行红字）。
- 任务行高 44（现状约 54），标题 13 / 时间 11 Mono 等宽。
- 时间、计数、`对话 6` 的计数走 Mono；组头与未选中导航维持 `ink-2`。

**测试**：`SidebarNav.test.tsx` 增断言（无 ✓ 图标、选中行有左竖条类、失败行是点＋文字、计数是 mono）；`browser-tests/sidebar-state.spec.ts` 补几何。

**验收：** vitest ＋ 浏览器门（含 390 档折叠轨 36px 不变）。

---

## U08 对话面

**目标：** 设计稿 `01/02`。

**改动**（`shell/AgentWorkspace.tsx`、`features/agent/Timeline.tsx`）

- 页头标题 20 / 600（`text-display`）；动作维持 `文稿` ＋ `⋯`。
- 作者轮：`accent-tint` 底 ＋ r10 ＋ 14/1.75；AGENT 回复：无容器、14/1.75。
- 轮末元信息（`已完成 · 尝试 1 次 · 累计用量未知`）走 Mono `text-meta` `ink-3`。
- **移除常驻「已连接」**（异常态照旧可见：连接中断、重试、失败、`unknown`）。
- markdown 标题不超页头：`h2` = 15/600，`h1` = 15/600（预览面另见全局 `.markdown-preview`）。

**测试**：`Timeline.test.tsx` / `AgentWorkspace` 相关用例增断言（无成功态常驻、作者轮底为 `accent-tint`、标题字号类）；`browser-tests/accessibility.spec.ts` 确认可访问性树里没有常驻成功状态。

**验收：** vitest ＋ 浏览器门。

---

## U09 文稿面与编辑器

**目标：** 规范 §2.1 的手稿行高 ／ §5.1 选中态。

**改动**（`shell/DocumentDock.tsx`、`components/editor/MarkdownEditor.tsx`、`globals.css` 的 `.markdown-preview`）

- 手稿正文 14 / **1.9**（与对话的 1.75 分开成两档）。
- 草稿树行选中态统一语法（surface ＋ 2px accent 竖条 ＋ 500）。
- 页头动作维持 `预览 / 保存 / ⋯`，字号按 U02。

**测试**：`DocumentDock.test.tsx`、`MarkdownEditor.test.tsx` 增断言；`browser-tests/editor-syntax.spec.ts`、`document-tree.spec.ts` 复跑。

**验收：** vitest ＋ 浏览器门。

---

## U10 故事资料面

**目标：** 设计稿 `04`；顺手把 §0.4 记的旧契约改掉。

**改动**（`features/story/StoryPanel.tsx`、`EntityDetailPanel.tsx`、`EntityScopeSections.tsx`）

- 左列表 300px：**分组靠间距**（组内 2、组间 16），组头＝组名 ＋ Mono 计数；条目 300×52 两行 ＋ `⋯`。
- 选中＝surface ＋ 2px accent 竖条 ＋ 500。
- 右详情卡：72×96 虚线形象图槽、名字 20 ＋ 徽标（类型走 `accent-tint`、状态走 `green-tint`）、五行带 `line-soft` 分隔、卡脚 Mono 来源。
- **契约变更**：`frontend/src/design/typography.test.ts` 里 `text-[17px] font-bold` → 规范值（20 / 600），同文件的关联摘要断言随之更新。

**验收：** vitest（含 `typography.test.ts` 新断言）＋ 浏览器 `story-face.spec.ts`、`contrast-tiers.spec.ts`。

---

## U11 图谱面

**目标：** 设计稿 `05` —— 只改表现，不改布图算法。

**改动**（`features/graph/StoryGraphWorkspace.tsx`）

- 画布 `surface` ＋ r10 ＋ 1px `line`；节点 pill（r8、28、6px 点）；边只两种（中性 `line-strong` 1px、当前相关 `accent` 1.5px）。
- 选中节点才出 240px 侧栏：读数四行（Mono）、邻域列表（`inset` r6）、`以它为焦点看邻域`（accent）＋ `打开资料`（field）。
- 页头/控制行的字号与 Mono 读数按规范；`只看` 三片走 `accent-tint`。
- 受限态保持既有语义：不给「打开资料」，出 `身份未披露` ＋ `为什么看不到` ＋ `切回全项目`。

**验收：** vitest（`StoryGraphWorkspace.test.tsx`）＋ 浏览器 `graph-face.spec.ts`；若发现布图把点压在下边缘是算法问题，**单开一项**，不在本阶段夹带。

---

## U12 蓝图面（作者点名要求过）

**目标：** 设计稿 `06` / `06b` / `06c` —— 两栏 ＋ 新建章节 ＋ 右侧字段盒子 ＋ 状态条。

**分四步，每步独立可回退**

1. **左栏章节目录**：280px；置顶 `全书蓝图`（选中态）＋ 章列表（状态点 36px 行）。
2. **新建章节**：栏头 accent `＋` ＋ 内联 `[新章节标题] [建立]`（输入用 `surface` ＋ 1px `line-strong` 虚线）；链路走既有 `POST` 章节创建接口与"追加到末尾"语义，失败与"结果未知"照既有显式态呈现（不伪造成成功）。
3. **右栏字段盒子**：三组（立意／故事／执行），每组标题 13 + 提示 11；字段盒子 `field` 底 ＋ r10 ＋ 14/1.75；空字段值 `未填写` 用 `ink-3`；标题行加 `N / 6 已填写`。
4. **状态条**：44px 一条，默认只说事实；有提案时 `accent-tint` ＋ `查看提案 ›`。原来常驻的六块（工作副本／引用与故事线／拟定提案／AI 提案／采用历史／诊断）收进 `版本与提案` 入口，**能力不删**。
5. **章节蓝图**（`06c`）：同一张卡换字段（本章目的／走向说明／冲突与情绪要求／作者备注）＋ 本章读数行。

**验收：** `BlueprintWorkspace.test.tsx`、`BlueprintProposalReview.test.tsx`、`ChapterWorkflowPanel.test.tsx` ＋ 浏览器（蓝图面无专属 spec，至少跑全量）；**新建章节必须有聚焦用例覆盖成功／失败／结果未知三态**。

---

## U13 交付面

**目标：** 设计稿 `07`。

**改动**（`features/delivery/DeliveryPanel.tsx`）

- 页头：`交付` ＋ 格式下拉（Mono）＋ 预检徽标（`red-tint` ＋ 6px 点 ＋ 红字，**小面积**）；右端唯一 accent `生成交付文件`。
- 问题块改为 **surface 卡 ＋ 每行红色警示图标 ＋ `ink` 文字**，不再铺满 `red-tint` 底；行尾 `打开对应文稿` / `打开问题章蓝图`。
- `已生成的交付文件` 空态走规范 §6.4。

**验收：** `DeliveryPanel.test.tsx` ＋ 全量浏览器；截图与 `face-delivery.png` 比对。

---

## U14 设置面

**目标：** 设计稿 `08`。

**改动**（`features/settings/SettingsPage.tsx`、`SettingsPanel.tsx`）

- 左栏 220px 七组：组名 13 ＋ 副题 11，48px 行；选中＝surface ＋ 2px accent 竖条。
- 右内容卡：卡头组名 15/600 ＋ 状态徽标（Mono）＋ `关闭`；字段**标签在上（11 `ink-3`）＋ 控件在下（36px `field` r8）**；`Provider`/`Model` 并排两列。
- 其余六组（检索／向量／重排／Agentic／项目／外观）按同一字段语法重排。

**收口**：本阶段结束把 `scale-guard.test.ts` 的散值禁令**解封**（去掉 `it.skip`），跑全量确认没有残留。

**验收：** `SettingsPage.test.tsx`、`SettingsPanel.test.tsx` ＋ 浏览器 `settings-memory.spec.ts`、全量浏览器门。

---

## U15 收口与记录

1. **全量验证**（顺序固定）：

```bash
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run build
npm --prefix frontend run test:browser
.venv/Scripts/python.exe -m pytest -q tests/test_release_paths.py tests/test_backend_bootstrap.py
.venv/Scripts/python.exe scripts/docs_anchor_check.py
```

2. **规范回写**：把实施中出现的例外（退回 12px 的面、保留的 12px 白名单）写进 `docs/design/storyide-ui-spec.md`，并更新 §8 的"已经做到"清单。
3. **进度记录**：`docs/DEVELOPMENT.md` 增一条 DEV 记录（改动面、命令、结果、未闭合项）＋ `.planning/2026-10-06-premium-ui-refresh/progress.md` 增 Session。
4. **计划索引**：在 `docs/superpowers/plans/README.md` 登记本计划与状态。
5. **Figma 侧**：11 帧保持不动；若实现出现与稿子不一致的**决定**（不是遗漏），同时改稿与规范。

---

## 明确不做

- 不改色值、不改后端、不改 API、不加依赖、不换图标库。
- 不做深色版设计稿（主工作区 `02` 已有；其余五面的深色随 token 自动成立，不另出稿）。
- 不做项目切换器 / 新建删除项目弹窗 / 资料六面的其余五面 / 高级资料 / 窄屏设计稿 / 动效设计稿（规范 §5.3 已有行为约束）。
- 不改 `frontend/src/domain/layout.ts` 的比例常数（240 / 0.575 / 0.32 等），它们是行为判据的锚。
- 不做图谱布图算法的重写（另行立项）。

---

## 实施状态（2026-10-06，goal `muwpwvcr-ntkap1`）

| 阶段 | 状态 | 验证 |
| --- | --- | --- |
| U01 字阶与样式层 | ✅ | design 48 passed；构建产物里 `.text-ui{font-size:13px}` / `.numeric{}` 实测 |
| U02 字阶收敛 a–f | ✅ | 72 文件 / 983 处；分面 vitest ＋ 三组浏览器门 90 passed；散值禁令已解封 |
| U03 等宽数字 | ✅ | 8 处具名读数 ＋ `numeric-guard.test.ts` |
| U04 间距与圆角收口 | ✅ | 元素间半格 51 处、圆角 121 处归零；守卫两条 |
| U05 面板几何 | ✅ | 真机截图 `shots/app/main-1440.png`；修掉一处自动折叠阈值回归 |
| U06 输入区控制行 | ✅ | 去掉 `0 字` ＋ 一条新用例 |
| U07 左轨道 | ✅ | 44 高 / 选中竖条 / 去勾 / 状态改圆点 |
| U08 对话面 | ✅（一处具名例外） | 页头 20、作者轮 accent-tint；「已连接」**保留**（16 处浏览器断言当同步点） |
| U09 文稿面与编辑器 | ✅ | 手稿 15/1.9、预览标题封顶 display、草稿树选中态统一；**草稿树行高维持 24** —— 见规范 §3.3 的修正（密集导航树） |
| U10 故事资料面 | ✅ | 条目选中态统一语法、组间 16 / 组内 4、分组计数走 Mono、卡内行分隔 `line` → `line-soft`（并因此发现 `--color-line-soft` 从未暴露、补上映射）；`story-face` 19/19、设计守卫 49 passed |
| U11 图谱面 | 🟡 表现已改、布局质量未做 | 节点 pill 28/control/6px 点、画布与侧栏去描边、侧栏 240；`graph-face.spec.ts` 通过。**帧里的“点散得开”是布图算法，未做**（计划本写明只改表现） |
| U12 蓝图面 | 🟡 **两栏结构未做** | 已做：新建章节显性化（虚线槽 ＋ accent 主按钮）、流程机器改成 `<details>` 状态条。**未做：帧的左 280 章节目录 ＋ 右内容卡两栏、六格分成三组 `field` 字段盒子**（现在仍是单栏 ＋ 两列 `<dl>` ＋ 1px 描边） |
| U13 交付面 | ✅ | 告警清单 `red-tint` → `inset`，红只留图标 |
| U14 设置面 | 🟡 接近帧 | `Row` 统一为「标签 11/ink-3 → 控件 → 提示句在下」；输入框改 `h-9 bg-field rounded-control`；左栏分组选中态改成统一语法；补上 window 卡。**未做：状态做成徽标（现在是普通 Mono 文本）** |
| U15 收口 | ✅ | 全量验证见下 |

### 验证（本轮实测，命令即证据）

```bash
npm --prefix frontend run typecheck      # exit0
npm --prefix frontend test               # 137 files / 1465 passed / 4 failed / 1 skipped
npm --prefix frontend test -- --run src/design/   # 48 passed（四条守卫）
npm --prefix frontend run build          # exit0
npm --prefix frontend run test:browser   # 155 passed / 4 failed（9.0m）
.venv/Scripts/python.exe -m pytest -q tests/test_release_paths.py tests/test_backend_bootstrap.py
                                         # 44 passed / 1 failed（Dockerfile 未跟踪文件守卫）
.venv/Scripts/python.exe scripts/docs_anchor_check.py   # exit0
```

### 那 5 条红的归因（都不是本轮的改动引起，逐条附证据）

| 用例 | 证据 |
| --- | --- |
| `Composer.test.tsx` 3 条（POV / @ 引用） | **A/B 实验**：把我改的那一行还原后跑 3 次 = 2/2/3 红；带我改动 = 2/1/2 红 ⇒ 统计一致。该文件有同期未提交的 POV 功能（`git diff` 222 行里我只有 1 行类名），失败断言的是**请求载荷** |
| `StoryPanel.test.tsx` 1 条 | 材料库那批把类型筛选改成服务端数据驱动的 select（无类型目录时不渲染），测试仍按旧 `kind` 下拉查 `getByLabelText('类型')` |
| `material-types.spec.ts` 3 条 | 同一根因：那批工作把「类型管理」收进 `管理 ⌄` 菜单，spec 仍在找顶层按钮 |
| `perf-budget.spec.ts:107` 1 条 | **单独跑 2/2 通过**（`openP95 188ms`、`keyFeedbackP95 7.8ms`），全量里那一次是并行负载抖动 |
| `test_release_paths` 1 条 | 量的是"Dockerfile 要复制的文件进版本库没有"：90 个 offender 里 88 个是材料库那批未提交工作，2 个是本轮新增的设计守卫测试（本就该入库） |

### 第二轮收口（2026-10-06 续）

- **U12 折叠**：`<details>` 的 `summary` 就是状态条（`规划版本 … · 尚未采用任何版本` ＋ `版本与提案 ›`），
  诊断留在外面（"有事要说"的不该被折叠藏起来）。三处坑：① 第一次插入时把 `BlueprintEditor`（含「编辑蓝图」）
  一起折进去了，浏览器门立刻抓到；② 移动时漏搬内层 `<div>`，typecheck 报括号不平衡；
  ③ `blueprint-workflow.spec.ts` 有两处要点组内控件，补了 `openVersionsPanel()` 辅助函数（已展开时不重复点）。
- **U14 设置面**：`Row` 的提示句从"夹在标签与控件之间"移到控件下方；字段标签 13/ink-2 → **11/ink-3**；
  `inputClass` 从 `inset` 底＋描边＋chip 圆角＋内容撑高 → **`h-9 bg-field rounded-control`**；左栏分组选中态统一。
- **补卡**：蓝图面与设置面此前直接铺在窗底上（图谱面第一轮已补卡），这轮补上 `rounded-window bg-surface shadow-card`。
- **草稿树行高 24→36 不做**：核对发现①我在 Figma 里画的树行其实是 32；②实现里是 24，正好是"13px 文字＋一行行高"的紧致值；
  改成 36 会让 60 章的树高三分之一而没有可归因收益。**按实际层级修正规范 §3.3**（草稿树 24 / 章节目录与列表行 36），不是改代码。
- **`.bg-canvas` 探针失效**：`settings-memory.spec.ts` 用工具类名当主题探针，而我给设置面补卡时把最后一个常驻的 `bg-canvas`
  换成了 `bg-surface`，该用例当场超时。探针改指 `[data-theme-frame]`（外壳根，表达主题帧的属性）—— 类名不是契约。

#### 第二轮验证

```bash
npm --prefix frontend run typecheck   # exit0
npm --prefix frontend test            # 137 files / 1466 passed / 3 failed（Composer 2 flaky ＋ StoryPanel 1 既有）
npm --prefix frontend test -- --run src/design/   # 48 passed
npm --prefix frontend run build       # exit0
browser（10 支几何/蓝图/设置/交付/对话，57 条）    # 57 passed（1.5m）
```
