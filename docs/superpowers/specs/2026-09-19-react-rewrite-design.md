# StoryIDE 前端重写设计：Alpine → 纯 React

日期：2026-09-19
执行分支：`0.5.0-react`（重写应在独立分支上进行）
状态：**已评审，待实施**
前序文档：

- [`2026-09-19-react-full-frontend-migration-plan.md`](../plans/2026-09-19-react-full-frontend-migration-plan.md)（增量迁移计划，本设计取代其执行路径）
- [`react-migration-stage-0.md`](../../implementation/react-migration-stage-0.md)（所有权矩阵与状态合同，大部分结论仍有效）

---

## 1. 背景

StoryIDE 当前是 React + Alpine 的过渡架构。一次只读评审（2026-09-19）确认了 20 条缺陷，
其中多条是静默数据丢失级别的（章节保存后重新拉取覆盖缓冲区；切换项目残留旧项目文档状态；
宿主打开的命名弹窗无法关闭）。

这些缺陷的共同根源**不是「用了 React」或「用了 Alpine」，而是两套运行时同时活着**：React 接管
渲染，Alpine 仍持有页面根状态，两者靠 160ms 全量快照轮询、每次宿主调用重播快照、
以及十个组件里各自实现的 MutationObserver「删除旧 DOM」来同步。

本次评审还发现：为迁移准备的抽象层（`react/state/workspace-store.ts`、`document-session.ts`）
已被实现并有单测，但**没有任何运行期组件使用**——生产路径完全绕过它们。
这构成了一个额外的失败模式：测试通过营造出竞态已处理的假象。

## 2. 决策摘要

| 决策点 | 结论 |
| --- | --- |
| 迁移方式 | **推倒重来**：冻结功能，新建干净 React 应用，完成后一次性切换 |
| 起点 | **UI 层白纸重来**；现有 `frontend/react/`（约 6,800 行）归档删除 |
| 领域逻辑 | **搬运**而非重写（见第 6 节） |
| 功能范围 | **严格对齐现有功能**（行为对齐，非像素对齐） |
| 风格 | **重做**。旧 CSS 不搬运，视觉不对齐 |
| 冻结强度 | **完全冻结**：旧版只修致命 bug，不加功能 |
| 旧版去向 | **整体冻结可运行**（含 `agent-react.js`），重写期作 oracle，切换时删除 |
| 交互原语 | beautiful-ui（registry 方式引入） |
| 点缀动画 | react-bits，**含 Backgrounds**（限非编辑器场景） |
| 图标 | 换免费图标集（`iconoir-react`），不用付费的 `@central-icons-react` |
| 中文字体 | **思源黑体**（Source Han Sans / Noto Sans SC，SIL OFL 1.1），自托管 + `unicode-range` 分包 |
| 编辑器 | **CodeMirror 6**（取代 textarea + 蒙层） |
| 状态层 | TanStack Query（服务端状态）+ 搬运的纯 reducer（文档会话）+ Zustand（UI 状态与 Agent 会话） |
| 后端 | **零改动**（166 条 `/api/*` 路由已完整） |

## 3. 目标与非目标

### 目标

- React 成为所有可见 UI 与交互的唯一渲染运行时；
- 行为与现有实现严格对齐（编辑器除外，见 6.4）；
- 每个可见表面只有一个渲染 owner，迁移即删旧，全程无双渲染；
- 项目隔离、revision/CAS、作者确认、SSE cursor、draft 不丢失等不变量继续成立；
- 后端、API、SSE、SQLite、Markdown、项目隔离与作者确认边界**完全不变**。

### 非目标

- 不改后端领域模型、Agent 工具、授权模式、SSE 事件与持久化 schema；
- 不重做产品信息架构；
- 不引入第二个 SPA、第二个编辑器或平行数据源；
- 不引入 React Router（沿用单页 + URL 编码章节路径）；
- 不在本次迁移中重做编辑器以外的交互设计。

## 4. 策略：搬运式重写 + 旧版作 oracle

评审确认的规模基线：

| 文件 | 行数 | 构成 |
| --- | --- | --- |
| `frontend/app.js` | 15,376 | 约 45–48% 纯领域逻辑、约 38% 「fetch+状态+DOM」三合体、约 10–12% 纯 DOM 胶水 |
| `frontend/index.html` | 10,914 | 5,238 行 `<style>` + 5,567 行 Alpine 模板 |
| 独立脚本（编辑器与语义） | ~1,100 | `story-language-service.js`(478)、`editor-document.js`(272)、`story-entity-picker.js`(190)、`editor-markdown-continue.js`(135)、`story-language-runtime.js`(26) |
| `frontend/react/` | ~6,800 | 现有迁移层，本次删除 |
| 后端 | — | 166 条 `/api/*` 路由，零改动 |

`index.html` 引用了 `app.js` 中 **306 个方法**（`behavior-contracts.md` 实测口径）——早期草稿
记的 349 是错的；按方法体估算合计约 6,627 行（43%），其余约 300 个方法、7,996 行为内部逻辑。
行数拆分为估算值，方法数为实测值，两者精度不同，引用时注意区分。

**策略的核心判断**：真正需要「重写」的只有 UI 层。那约 7,000 行领域逻辑与 UI 框架无关，
应当搬运而非照着重写一遍。评审已经给出过反例：`DocumentEditor` 干净重写了输入框，
却丢掉了 `handleEditorEnterKey` / `EditorMarkdownContinue` 的 Markdown 列表续行——
因为真正的行为在 `app.js:6982`，而重写者不知道它存在。这不是疏忽，是默认结果。

**旧版作 oracle**：重写期旧版保持可运行（冻结、不发布、只修致命 bug），用于行为差分对照。

## 5. 骨架

### 5.1 目录

```text
frontend/
├── index.html          # 旧版宿主 —— 冻结，作 oracle
├── app.js              # 旧版控制器 —— 冻结（15,376 行）
├── editor-document.js  # ┐
├── story-language-*.js # ├ 冻结
├── story-entity-picker.js
├── agent-react.js      # 旧版 React bundle —— 冻结
├── react/              # 现有迁移层 —— 归档删除
│
├── src/                # ★ 新 React 应用
│   ├── main.tsx        #   唯一入口
│   ├── shell/          #   AppShell、视图路由、布局、响应式
│   ├── features/       #   workspace / editor / story / settings / agent / task-dock
│   ├── domain/         #   ★ 搬运来的领域逻辑，配单测
│   ├── services/       #   typed API 客户端
│   ├── state/          #   store、query client、selector
│   └── design/         #   token、主题、全局样式
├── app.html            # 新宿主（Vite 入口）
└── vite.config.mjs
```

### 5.2 旧版如何作 oracle

两版跑在同一个后端上，互不干扰：

- legacy：走现有 FastAPI `/static` 挂载，浏览器开 `http://localhost:8000/`
- 新版：走 Vite dev server `http://localhost:5173/`，用 proxy 把 `/api` 转发到同一后端

**后端零改动。** 对照方式是两个标签页并排：同一个项目、同一份数据，逐屏比对。
写操作时两版各用一个测试项目，避免互相污染。

### 5.3 切换动作

切换是一次提交：

1. 新版构建产物成为 `frontend/index.html`；
2. 删除 `app.js`、旧 `index.html`、`agent-react.js`、`react/`，以及已被 `domain/` 吸收的独立脚本；
3. 移除 Alpine 依赖、`build.mjs` 的 lib 模式、迁移期 fallback CSS。

**回滚**：保留上一版静态 bundle（git tag）。后端与数据零改动，回滚不涉及数据库。

## 6. 搬运与重写的分界线

### 6.1 搬运 → `src/domain/`

**已独立成文件、边界干净的三块**：

| 文件 | 行数 | 说明 |
| --- | --- | --- |
| `story-language-service.js` | 478 | 零全局引用，含 CJK 边界、mention、歧义诊断。已有 5 个 node 测试（含 CJK 用例）。整个迁移中最干净的可移植单元 |
| `editor-document.js` | 272 | 9 个纯 reducer（文档会话状态机）。`createTextEditorAdapter`(185–271) 是 textarea 专用，随 CodeMirror 6 废弃 |
| `editor-markdown-continue.js` | 135 | 从 `global.EditorMarkdownContinue` 改为 ES module 导出 |

**`app.js` 内约 7,000 行纯逻辑**，含：

- 解析：`parseTagsFromContent`、`parseMetadata` / `parseYamlValue`、`updateTagsInContent`
- 树与统计：`buildFolderTree`(127)、`calculateStats`(111)、`extractOutline`
- 路径与链接：`resolveWikiLink`、`resolveMediaWikilink`、`resolveMarkdownMediaPathForNote`、`buildNoteLookupMaps`
- 扫描：`_scanTaskLines`、`_scanSourceLandmarks`(162，CodeMirror 6 后大部分不再需要)
- 算法：绘制 flood fill、RGB/HEX 转换
- slug：`_slugify`、`_toSlugAlphabet`、`_bodyWithoutFrontmatter`、`_suggestShareSlug`、`SLUG_TRANSLITERATIONS`(50 条音译表)
- 格式化与 i18n：`formatSize`、`formatDate`、`getSortComparator`、`escapeHtml`、`t`
- 约 60 个 `*Label` 映射（`storyKindLabel`、`agentEventLabel` 等）
- **Agent 协议状态机**：`consumeAgentStream`(162)、`applyAgentEvent`、`agentMergeTimeline`、`ensureAgentSession`、`resolveAgentInteraction`，合计约 1,434 行。去掉 DOM 部分后搬运——SSE 帧解析、`sequence` 缺口检测与 `deferredEvents`、`AbortController` + generation 令牌、重连退避、`waiting_user` 停流边界、timeline 分页 cursor。**这些边界条件没有测试覆盖，重推一遍等于把已调通的行为再赌一次。**

### 6.2 重写 → React 组件与服务

- 5,567 行 Alpine 模板 → React 组件
- 约 38% 的「fetch + 状态 + DOM」三合体 → 拆成 service + store + 组件
- 约 10–12% 纯 DOM 胶水 → 直接消失（`window.$root` 17 处回调、`renderFolderRecursive`/`renderNoteItem` 的手写 HTML 字符串、`classList`/`dataset` 操作）

### 6.3 九项后端没有对应接口的能力

| 能力 | 旧位置 | 行数 | 新归属 |
| --- | --- | --- | --- |
| Markdown 预览渲染管线 | `app.js:12304–12839` | 536 | `services/markdown/` |
| 编辑器↔预览滚动同步 | `12972–13692` | ~764 | CodeMirror 6 原生（剩约 100 行胶水） |
| 语法高亮蒙层 | `7056–7197` | ~180 | CodeMirror 6 / Lezer（**消失**） |
| 编辑器 undo / 选区格式化 | `11555–11878` | ~330 | CodeMirror 6 `history()` + 自定义命令 |
| 白板绘图 | `9286–10224` | ~939 | `features/drawing/` |
| 关系图 | `15071–15359` | 289 | `features/story/graph/` |
| Mermaid / MathJax | `12157–12278` | ~120 | `services/render/` |
| 预览内搜索高亮 | `10806–10985` | ~195 | `features/editor/search/` |
| 任务勾选写回 | `10235–10329` | ~90 | 搬运逻辑；写回仍走 `/api/notes/{path}` |

> **2026-09-20 实测更正（计划 3 开工前）**：① 「关系图」的规模写的是 ~530 行，实际 `initGraph`
> 是 `app.js:15071–15359` 共 **289 行**（花括号配平测得）。② 更重要：这条「后端没有对应接口」
> **只对渲染/布局成立，对取数不成立** —— `GET /api/story/graph`（`backend/main.py:2706`，忽略 `view`）与
> `GET /api/graph?view=&limit=`（`backend/main.py:4504`）两条取数接口都在，而旧版图谱面板今天走的是
> **后者**（`app.js:5162-5172`，`view=unified&limit=500`）。所以 3B 的 oracle 对齐对象是 `/api/graph`，
> 不是 `/api/story/graph`。③ 布局引擎是已 vendor 的 **vis-network**（`scripts/vendor_lock.json:64` 有 sha256），
> 不是自研算法——所有者裁定 3B 继续复用它（不算新增 npm 依赖，但它是新应用的第三个运行时依赖）。

**必须保留的隐性契约**：

- Markdown 管线要保留 `data-task-index` 与 `data-source-line`（任务勾选与滚动同步靠它们定位）
- 白板 PNG 导出要求「同 ops 同尺寸 → 同字节」（离屏 canvas 逐字节确定性）

### 6.4 编辑器：CodeMirror 6

**决定取代 textarea + 蒙层方案。** 直接收益是约 1,400 行最难的 DOM 测量代码消失：
滚动同步（~764）由 `coordsAtPos` / `lineBlockAtHeight` 承担；语法高亮蒙层（~180 + CSS）
由 Lezer Markdown 语法树承担，**零宽字符等长 hack 彻底消失**；
`_scanSourceLandmarks`(162) 大部分不再需要；undo/redo 与选区格式化（~330）
由 `history()` + `Transaction` 承担。

**必须重新实现的 StoryIDE 特有行为**（逐条写为 CodeMirror 命令）：

- `EditorMarkdownContinue.tryEnter` 的列表 / 引用 / 任务项续行与空项退出
- Tab 缩进 / 反缩进、`trimSelectionTrailingSpace`
- wikilink 与 media wikilink 插入
- **实体 mention 装饰**：从 HTML 字符串注入改为 `Decoration` + `ViewPlugin`，
  数据源仍是搬运过来的 `story-language-service.js`
- 任务勾选回写

**代价：编辑器上「严格对齐」不再成立。** CodeMirror 6 自行渲染 DOM，视觉呈现、
IME 合成期行为、光标与选区语义、快捷键处理都会与现状不同。

因此编辑器部分的可交付物包含一份 **编辑器行为差异清单**：把所有有意与旧版不同的行为
逐条列出（预计涵盖视觉装饰呈现方式、IME 合成期行为、快捷键冲突处理、大文档滚动行为、
选区拖拽语义），由项目所有者逐条确认。**没有这份清单，编辑器部分无法验收。**

**前置 spike**：在进入编辑器阶段前，先做一次短技术验证，确认 CodeMirror 6 能承载
实体 mention 装饰、Markdown 语法高亮与大文档性能。目的是把阻塞性发现提前，而不是留到最后。

新增依赖：`@codemirror/*`（state、view、commands、language、lang-markdown、search）+ `@lezer/*`。

### 6.5 挂起为独立决策

`calculateStats`(111) 与后端 `/api/plugins/note_stats/calculate` 存在两套正则实现，
后端 docstring 明说「web UI 自己算，不调这个接口」，两者口径未必一致。
**本次迁移保持搬运前端实现**，是否切换到后端接口作为独立的产品决策另做。

## 7. 设计系统与组件层

### 7.1 分工

- **beautiful-ui**：交互原语层。定位正好覆盖 StoryIDE 最厚的部分（Agent、审批、工具调用、数据表）。
- **react-bits**：点缀层。**含 Backgrounds**，但限定在启动页、欢迎页、Agent 空闲态等
  **非编辑器场景**；编辑器与正文区不使用背景动画。

### 7.2 基础层

beautiful-ui 的 `app/globals.css`（1,551 行）必须**一次性全量引入**。仅取 `:root` 变量不够——
真正起作用的是 `@theme inline` 块，它把变量映射成 `bg-ink` / `shadow-overlay` / `rounded-window`
这类 utility，缺失时组件直接不工作。

这意味着**采用 Tailwind CSS v4**（`@tailwindcss/vite`），也就意味着旧 CSS 是重写而非搬运。
「风格重做」的实际工作量主要在这里。

**已验证的可移植性**：`components/atoms` 与 `components/primitives` 中**零 `next/*` 依赖**；
26 个文件带 `"use client"` 指令，在 Vite 下是无害字符串，移除即可。

### 7.3 组件映射

| StoryIDE 表面 | beautiful-ui 原语 |
| --- | --- |
| Agent 对话流 | `AgentScreen`、`StreamingText`、`ThinkingState`、`ToolChips` |
| Agent 审批 / 提问 | `ApprovalCard`、`SelectionActions` |
| Agent 输入框 | `PromptBar`、`ChatComposer` |
| RAG / 上下文检索 | `ContextCards` |
| Story Commit、版本 diff | `DiffTable`、`RecordsTable` |
| 任务坞 | `TaskRows`、`StatusPill` |
| 工作区导航 / 菜单 | `SidebarNav`、`GlideMenu` |
| 搜索 / 快速切换 | `SearchList` |
| 实体与设定标签 | `EntityChip`、`Chip` |
| 设置页 | `Switch`、`SegmentedControl`、`ValuePill`、`TextRow` |
| 加载态 | `LoadingState`、`Shimmer`、`ProgressRing` |

### 7.4 图标与字体

- **图标**：替换 `@central-icons-react`（付费，`npm install` 时跑 license 校验）
  为 `iconoir-react`（已是 beautiful-ui 依赖、免费）。需改动约 12 个图标导入点。
  替换时把图标抽象一层，后续若买 license 可直接替换而不动组件。
- **中文字体**：**确定使用思源黑体**（Source Han Sans / Noto Sans SC，SIL OFL 1.1，可自由
  分发），自托管，遵循既有「不加载远程字体」约束。Inter 与 JetBrains Mono 均无中文字形；
  beautiful-ui 通过 `next/font/google` 远程加载，须一并改为自托管。

  **一个必须正视的困难：中文写作应用的字体子集化与常规做法不同。** UI 文案的子集很小
  （几百个汉字，几十 KB），但编辑器与预览要渲染**不可预知的任意正文汉字**——常用汉字
  全集约 8,000 字，含生僻字可达两万以上。因此两层策略不同：

  - **界面层**（导航、按钮、标签、提示文案）→ 严格子集，体积可忽略；
  - **正文与编辑器层** → 必须覆盖常用汉字全集。思源黑体简中单字重 woff2 约 10 MB 量级，
    多字重线性倍增。

  处置：正文层使用 **`unicode-range` 分包**——按 Unicode 区间切成约 100 个小文件，
  浏览器按需下载。这是 CJK webfont 的标准做法。**字重限定在 3 档以内**（如 400 / 500 / 700），
  否则体积不可控。

  正文观感（行高、字距、标点挤压）需在**骨架阶段**用真实中文样本验证，不能留到编辑器阶段。

### 7.5 依赖影响

`frontend/package.json` 当前**只有 `react` 与 `react-dom` 两个运行时依赖**。
本次引入：Tailwind v4、`motion`、`class-variance-authority`、`clsx`、`tailwind-merge`、
`shadow-plugin`、`glimm`、`iconoir-react`、`liveline`、`@tanstack/react-query`、`zustand`、
`@codemirror/*`、`@lezer/*`，以及被复制进来的 beautiful-ui 组件与选定的 react-bits 组件。

现有 `agent-react.js` bundle 为 249.50 kB / gzip 73.60 kB。**需要在新版建立 bundle 基线**，
并把 react-bits 的使用限制在明确清单内，避免 three.js / gsap 等重型依赖进入主 chunk。

### 7.6 react-bits 组件清单与治理规则

#### 治理规则

**beautiful-ui 是交互原语权威，react-bits 只补它没有的——动效与点缀。凡功能重叠，一律以
beautiful-ui 为准。**

存在真实命名冲突：**`PromptBar` 在两套库中各有一个**（beautiful-ui 的是 agent 输入栏，
react-bits Micro 里是另一件东西）。本设计裁定采用 **beautiful-ui 的 `PromptBar`**。

react-bits 组件**只能从下方清单导入**，并以静态检查强制。理由：202 个组件、两套重叠的
词汇表，没有约束则无法长期维持一致性。

#### 依赖实测

| 分类 | 无重依赖 / 总数 |
| --- | --- |
| Micro | 29 / 30 |
| TextAnimations | 18 / 32 |
| Components | 24 / 45 |
| Animations | 15 / 38 |
| **Backgrounds** | **7 / 57** |

`ogl` 见于 50 个组件、`gsap` 36 个、`three` 24 个、`@react-three/fiber` 8 个。
Backgrounds 是重依赖最集中的分类。

#### 选用清单

**文字与数字**：`CountUp`（统计数字——笔记数、字数、章节数、关系数，StoryIDE 多处需要）、
`BlurText`（章节与故事标题、空状态文案入场）、`ShinyText` 或 `GradientText`
（Agent「思考中」、品牌文字，极克制）、`RotatingText`（Agent 空闲态提示语轮换）。

**结构与列表**：`AnimatedList`（章节 / 实体 / 交付列表入场，通用性最高）、
`Folder`（**文件树**，与文件面板直接对口）、`Stepper`（**交付与 Story Commit 流程**）、
`SpotlightCard` / `BorderGlow`（故事卡片、设定卡片悬停）。

**Micro（只补 beautiful-ui 没有的）**：`SlideCommit` 或 `HoldButton`——**滑动 / 长按确认，
对应 Story Commit 的作者确认边界，天然防误触**；`SwipeToast`、`WarmTooltip`、`StatusMark`。

**Backgrounds（从 7 个干净组件中选 1–2 个）**：`DotField` 或 `ShapeGrid`（结构化、克制，
与写作工具的秩序感一致）；启动页可用 `Waves` / `ShapeWaves`。

> 注：`Aurora` 虽是最常见的背景选择，但它不在依赖干净的 7 个之内——选用前必须核实其依赖
> 并纳入懒加载预算。

#### 明确排除

- **全部 Cursor 系列**（`BlobCursor`、`SplashCursor`、`GhostCursor`、`TargetCursor`、
  `CursorGrid`、`ImageTrail`、`PixelTrail` 等）——写作应用加自定义光标是干扰。
- **Art / 3D 类**（`MetallicPaint`、`Balatro`、`Ballpit`、`Galaxy`、`Hyperspeed`、
  `Ferrofluid`、`MoltenMetal`、`LiquidChrome`、`ModelViewer`、`Lanyard`、`DomeGallery`）——
  重依赖且与专注写作的目标冲突。
- **与 beautiful-ui 重叠的 Micro**：`SquishSwitch`、`RubberSegment`、`JellyRadio`、
  `LatticeLoader`、`ThoughtLine`、`PromptBar`。
- **花式文字**：`GlitchText`、`DecryptedText`、`FuzzyText`、`ParticleText`、
  `VariableProximity`——中文适配风险最高、收益最低。
- `LetterGlitch`、`AeroShards`——背景类中最吵闹的两个。

#### 中文适配警告

react-bits 的文字动效**绝大多数按拉丁字符或单词切分设计**（`SplitText`、`ScrollFloat`、
`TextPressure`、`VariableProximity`、`FallingText`）。中文没有空格分词，逐字动画的视觉
节奏完全不同；CJK 字宽固定、字重可选范围窄，许多效果会失效或观感不佳。
**文字类动效必须在中文样本上验证后再采用，不得照搬 demo。**

#### Bundle 纪律

主 chunk 只放 Micro 与少量 TextAnimations（几乎全部零依赖）。**Backgrounds 一律
`React.lazy` 动态导入**，只挂在启动 / 加载 / 空状态视图。
**`three` / `gsap` / `ogl` 一个都不进主 chunk。**

## 8. 状态与服务架构

设计依据：评审确认的缺陷可以统一解释为**三类性质不同的状态被当成一类处理**。

| 状态类别 | 特征 | 评审中的对应缺陷 |
| --- | --- | --- |
| 服务端状态的镜像 | 有权威来源，需缓存/失效/去重/取消，按 `project_id` 隔离 | `activateWorkspaceProject` 漏掉项目清理；迟到响应串台 |
| 本地会话状态 | 不进缓存，绝不能被重新拉取覆盖，有显式状态机 | `DocumentEditor` 保存后重新拉取覆盖缓冲区，静默丢字 |
| 纯 UI 状态 | 低频、局部、丢了无所谓 | 160ms 全量快照使整棵树按显示刷新率重渲染 |

### 8.1 分层

**服务端状态 → TanStack Query。**
query key 包含 `project_id`，使项目隔离从「必须小心遵守」变为**结构性不可能违反**——
切换项目时旧 key 自然失效，串数据的 bug 无法构造出来。缓存、失效、去重、
`AbortSignal` 取消、重试均为现成能力。

**本地会话状态 → 搬运的纯 reducer + 极薄 store。**
文档会话使用 `editor-document.js` 的 9 个纯 reducer（已有测试）。Agent 使用专用 store 接 SSE，
按 `sequence` 驱动，不轮询。

**纯 UI 状态 → Zustand。**
UI 状态一个 slice（当前面板、布局、dialog、toast、主题、焦点），Agent 会话一个独立 store
（见上）。两者同为 Zustand，但**必须分开存放**——Agent 流式输出是高频更新，
与 UI 状态共用一个 store 会让 token 流触发整棵 UI 树重渲染，这正是评审确认过的失效模式。

### 8.2 必须写死的规则：文档 draft 绝不进 query cache

TanStack Query 的行为是数据变化即更新缓存、必要时重新拉取。若把当前文档放进 query，
会**精确重现评审确认的丢字 bug**（保存 → revision 变化 → 重新拉取 → 覆盖缓冲区）。

因此分工是硬性的：

- **query 只负责列表与元数据**：笔记树、章节列表、实体、关系、图谱、设置、交付；
- **当前文档由 session store 持有**，只在 `open()` 时读一次、只在 `save()` 时写。

### 8.3 派生数据

文件夹树、实体过滤、统计等派生数据用 **memoized selector，按源数据引用缓存**，
不按渲染计算。这是评审中「整棵树每秒重渲染 6.25 次」问题的另一半成因。

### 8.4 services 层纪律

`services/` 是 typed、无 DOM、无 React，直接对着现有 166 条 `/api/*`。
`api-client.ts`（现有 146 行，已验证）搬运，其上是 project / document / story / settings /
agent-transport。

**service 只返回数据，不发事件、不碰 store、不碰 DOM。** 副作用（导航、toast、焦点）
由调用方决定。

### 8.5 三条硬纪律

每一条都直接对着评审确认的失效模式：

1. **每个可见表面只有一个渲染 owner，迁移即删旧。**
   不允许双渲染，不允许用 MutationObserver 删除旧节点，不允许桥接层把 DOM 当业务事实源。
2. **状态变更必须显式通知，不做全量快照轮询。**
   没有 160ms 定时器，没有「每次宿主调用后重播快照」。store 只在 reducer 真的改变值时
   通知订阅者（引用比较）；agent 状态由 SSE 按 `sequence` 驱动。
3. **异步请求一律带 generation 令牌，迟到响应丢弃。**
   项目切换、文档加载、章节保存都必须有。这是 `editor-document.js` 已实现的模式，
   推广到全部 service。

**不引入**：Redux、React Router、任何第二个数据源。

## 9. 验收

### 9.1 行为清单（最高杠杆产出，必须在写代码前完成）

「严格对齐」需要一个可验收的定义，而 26,800 行行为没有文档、没有测试、只有实现。
清单必须机械推导，不能靠回忆枚举：

- **`index.html` 的 Alpine 指令即入口清单**：291 处 `@click` = 291 个必须存在的行为；
  111 处 `x-if` = 111 个必须保留的分支；123 处 `x-model` = 表单契约；80 处 `x-for` = 列表契约；
  1,045 处 `x-text` = 展示契约。
- **`tests/test_story_ui.py` 的 301 条断言是一份人工写下的行为清单**。测试价值归零
  （它断言的是 `index.html` 中存在 `@click=` / `x-model=` 字面量），但把断言翻译成行为条目
  比从零枚举可靠得多。**先榨出这份清单，再删文件。**
- `app.js` 中被模板引用的 306 个方法 = 视图层行为清单。
- 后端 166 条路由 = 数据行为清单（不变）。

每条记为：入口 / 状态 / API / 持久化 / 键盘与移动端行为。

**清单分两份文件，因为里面是两种性质的内容**（计划 1 实施中发现）：

| 文件 | 内容 | 谁维护 |
| --- | --- | --- |
| `docs/implementation/behavior-inventory.md` | Alpine 指令的机械提取结果 | **脚本生成，重跑整份覆盖，勿手改** |
| `docs/implementation/behavior-contracts.md` | 从 `test_story_ui.py` 断言与 `app.js` 方法翻译来的语义契约 | 人工维护，按生成物的 `BI-` ID 引用 |

把人工内容写进生成物会被静默抹掉——同一类坑在 beautiful-ui 原语台账上也出现过一次。

### 9.2 oracle 对照：比请求序列，不比像素

行为清单的每一条，在旧版与新版各执行一次，用 Playwright 的 `page.route` /
`waitForResponse` **记录请求序列与落库状态并 diff**。

这是最客观的手段，且完全不受「风格重做」影响——视觉差异是预期内的，请求序列与最终数据不是。

**两条硬要求**（计划 1 实施中确认；第一个功能切片的计划必须把它们钉死，否则 oracle 会退化成两次各自独立的自证）：

1. **比对必须包含查询串。** 本项目几乎每个列表接口都把作用域放在 query 里
   （`?project_id=…`）。只比 pathname 会让「请求了错误项目」与「请求了正确项目」
   产生**完全相同**的 trace——`diffTraces` 报零差异，而**项目隔离是本设计的首要不变量**。
2. **每个 oracle spec 必须断言 `trace.length > 0`。** 过滤器收紧后，baseURL 或代理
   配置不一致会产出**两条空 trace 与一个空 diff**，读起来就是「对齐通过」。
   对一个已成为唯一客观验收手段的工具而言，空对空的假通过是最坏的失败模式。

**汇合机制需要显式决定。** `recordRequestTrace` 是页面作用域的，而 Playwright 的
project 机制会让同一个 `oracle-*.spec.mjs` 在两个独立进程里各跑一次——**没有任何东西
把两条 trace 合到一起**。第一个切片必须二选一：在同一 spec 内开第二个
`browser.newContext({ baseURL })` 取另一版，或把两条 trace 落盘后再比。

**比较用 `diffTracesOrdered`（序列语义），不是 `diffTraces`（集合语义）。** 新版跑在
Vite dev server 上，即开发模式 React——StrictMode 会双调用 effect，**重复请求是预期
内最可能出现的真实差异**，而集合语义对此返回空 diff。

### 9.3 测试重建

现状（评审实测）：

- Playwright 74 个用例 / 2,908 行 / 635 条 expect 中，519 条（82%）是 DOM 断言；
  604 个 `locator()` 中 355 个指向只存在于 `index.html` 的 id。**约 60–70% 的 DOM 断言重写后失效。**
- `tests/test_story_ui.py` 301 条断言 **100% 失效**。
- `ownership-contract.test.mjs` 4 个 test **全部失效**（硬编码 `app.js`）。
- **综合保护力约 20–30%**：行为/API 断言、纯模块单测、以及 60 个
  `data-react-*` / `data-agent-*` 契约属性。

需要特别指出口径问题：常规统计里的「18 个纯模块单测」中，有 12 个属于
`react/state/*.test.mjs` 与 `react/services/*.test.mjs`——它们随 `react/` 一起删除，
**不在保留之列**。实际可保留的只有 `story-language-service.test.js`(5) 与
`editor-document.test.js`(1)，共 6 个。**真实保护力低于表面统计。**

处置：

- **保留**：`story-language-service.test.js`、`editor-document.test.js` 等纯模块单测
- **新建**：domain / store / service 三层单测。搬运领域逻辑时**伴随测试一起搬**
- **重写**：Playwright 用例不追求 1:1 移植，而是围绕行为清单的关键路径重写，
  断言改为请求序列、落库结果与可访问名称
- **删除**：`tests/test_story_ui.py`（先榨出清单）、`ownership-contract.test.mjs`（随 `react/` 删除）

## 10. 推进顺序

**采用垂直切片，而非分层推进**（2026-09-19 修订；原顺序为 domain → services → 工作区）。

| # | 计划 | 产出 |
| --- | --- | --- |
| 1 | 骨架、设计系统与行为清单 | **已完成**（2026-09-19） |
| 2 | [工作区与文件树](../plans/2026-09-19-react-rewrite-plan-2-workspace.md) | 第一个功能垂直切片 —— **已完成**（2026-09-20，见 [`react-rewrite-plan-2.md`](../../implementation/react-rewrite-plan-2.md)） |
| 3A | [故事状态与审阅底座](../plans/2026-09-20-react-rewrite-plan-3a-story-state.md) | 章节、实体、关系、proposals / diagnostics / commits / rules、交付 —— 260 条 `BI-`（切片设计见 [`…plan-3a-story-state-design.md`](2026-09-20-react-rewrite-plan-3a-story-state-design.md)） |
| 3B | 故事呈现面 | 上下文抽屉、侧栏六面板、图谱 overlay、任务坞的故事那一半 —— 449 条 `BI-` |
| 4 | 设置与全局交互 | 设置表单、弹窗、命令、toast，**加**故事工具区（RAG / jobs / 备份 / 数据 / 统一图谱）—— 650 条 `BI-` |
| 5 | Agent | 协议状态机 + beautiful-ui 原语 |
| 6 | 编辑器 | CodeMirror 6 spike → 编辑器 + 行为差异清单 |
| 7 | 切换与收口 | 单运行时切换、删旧、发布验收 |

> **2026-09-20 修订（计划 3 开工前，所有者裁定）**：原第 3 行「故事域」在 `slice-map.mjs` 里是
> **863 条**，是刚收口的计划 2（347 条）的 2.5 倍，一份计划吃不下可评审的体量。
> 拆成 3A / 3B 两份，并把故事工作区里那段 tools 区（154 条）**整块判给计划 4**。
> 总基线 **2187 / 2255 一字未动**（`index.html` 是冻结的，只是切片之间重新分配），
> 由 `node frontend/scripts/extract-alpine-inventory.mjs --check` 与逐字段 diff 共同证明
> （2187 行里恰好 863 行只改了「切片」列）。台账见
> [`behavior-coverage.md`](../../implementation/behavior-coverage.md) 的「后续切片」一节。

**为什么改成切片。** 原顺序把 domain 搬运与 services 层各做成一份独立计划，理由是「无 UI、风险最低」。
但本设计 §8 认定的**上次失败根源是状态架构**（双事实源、全量快照轮询、迟到响应覆盖），
而分层推进要到第四份计划才第一次验证它。改成切片后，**每一份计划都在验证架构**，
且每份都产出可见、可验收的功能。

**domain 与 services 的搬运随之散入各切片**，每份计划只搬运它自己需要的那部分，
并只做搬运、不做重构（见 §11 风险表）。这条纪律不因切片而放松。

**每份计划都必须显式声明它覆盖哪些 `BI-` 行、以及哪些行由 oracle spec 覆盖**
（最终评审对计划 2 的要求之一：行为清单目前 2187 行没有状态维度，
到收口时「是否全部覆盖」将无法回答）。

**编辑器仍然放最后**，因为它是风险最高、且已确定会偏离旧行为的一块——
等架构被前五份计划证实之后再动。CM6 spike 在编辑器计划内部提前执行，
避免把阻塞性发现留到最后。

**旧版 Alpine 的移除**见 §5.3：不在过程中逐块移除，而是在最后一份计划里**一次提交**完成。
原因是 oracle 需要旧版**完整可运行**——差分对照的有效性依赖它是一整块能跑的东西。

## 11. 风险与回滚

| 风险 | 处理 |
| --- | --- |
| 重写丢行为（无安全网） | 行为清单驱动 + 旧版 oracle 差分对照；领域逻辑搬运而非重写 |
| 重蹈双运行时覆辙 | 三条硬纪律（8.5）；迁移即删旧，禁止桥接与 MutationObserver |
| 文档 draft 丢失 | 8.2 的硬性规则：当前文档不进 query cache；`editor-document.js` reducer 带测试搬运 |
| 编辑器行为偏离无法验收 | 6.4 的「编辑器行为差异清单」作为交付物，逐条确认 |
| bundle 体积膨胀 | 建立新版 bundle 基线；react-bits 限定在明确清单内；按功能边界做静态切分 |
| 付费图标 / 字体许可 | 图标换免费集；字体自托管子集 |
| 中文排版质量问题 | 自托管中文子集，不依赖系统回落 |
| 领域逻辑搬运时「顺手重构」 | 搬运阶段禁止重构；改进留到搬运完成且有测试保护之后 |

**停止条件**——出现以下任一情况立即停止并请求决策：

- draft、revision、项目隔离或作者确认边界出现不可解释回归；
- 新版与旧版无法确定单一状态权威；
- 需要改变后端数据合同才能继续；
- 出现无法访问、无法恢复或无文本说明的 loading / error / approval 状态；
- CodeMirror 6 spike 未能通过（大文档性能或 mention 装饰）。

## 12. 已知缺口

以下事项在本设计中**未解决**，需在实施前或实施中单独决策：

1. **`calculateStats` 口径**（6.5）：保持前端实现还是切到后端接口，挂起为独立决策。
2. **编辑器行为差异清单**（6.4）：需在编辑器阶段产出。
3. **新版 bundle 体积基线**（7.5）：**已实测并关闭**（计划 1，2026-09-19）。
   新版入口 gzip **75.17 kB**（旧版 `agent-react.js` 为 gzip 108.23 kB）。
   注意这是空壳应用的数字，后续功能切片会推高它——**每个切片都应记录自己的增量**，
   而不是等到切换阶段才发现体积失控。
4. **思源黑体正文层的实测体积**（7.4）：**已实测并关闭**（Task 4，2026-09-19）。
   实测 **342 个分片**（3 字重 × 114 片），合计 **33,061,284 B ≈ 31.5 MiB**，
   单字重 **10.36 / 10.46 / 10.71 MiB**。

   **体积在实施中从 20.43 MiB 涨到 31.5 MiB（+54%），原因是修复了 `locl` 特性被丢弃的问题**
   （见下方第 9 条）。涨的不是可剪的无关特性——实测 fontTools 的 68 个默认特性标签里
   **只有 9 个存在于思源黑体中**，其余对本字体无匹配；增量来自 `locl` 本身，即地区字形变体。
   当前距 `fetch-cjk-font.py` 内 36 MB 硬上限的余量约 **8%**，故维持 400/500/700 三档，
   但**再增字重或扩区间会触顶**。该脚本现已除总量外**逐字重**校验 **≤ 12 MB**（同一阈值，
   3 × 12 = 36 MB，但检出的是字重级回归）。**冷启动预算（外壳 + 典型章节 ≤ ~3.5 MB）
   仍未自动化，是一条明确未关闭的缺口**：它需要浏览器侧实测，不在该脚本的职责内。
   （更正：本文件此前写「Task 10 已把该预算列为待办」，实际从未建过这样的待办清单——
   计划 1 的收口记录里没有它。此处如实记为未完成，而不是宣称已被跟踪。）该总量是仓库外载荷的总体积，不等于运行时下载量：
   `unicode-range` 生效时浏览器只取用到的分片。分包产物不进版本库，
   新环境需先跑 `npm --prefix frontend run fonts:setup`，缺失时
   `vite.app.config.mjs` 的守卫会让 dev 与 build 直接失败。
5. **react-bits 清单的静态检查**（7.6）：**已实现**（计划 1 Task 9，
   `frontend/scripts/check-discipline.mjs` 规则 4）。已知边界：它校验
   `components/react-bits/` 目录内的落位与命名，**不校验来源**——组件是复制进来的，
   没有任何 specifier 能证明出处；且把组件文件改名成清单内的名字可以绕过。
   这两条已写在该规则的注释里。
6. **beautiful-ui 组件的具体引入方式**（7.2）：registry 方式逐组件复制，尚未确定
   哪些原语进入第一批，以及复制后的目录归属（`src/components/` 还是 `src/design/`）。
7. **Service Worker 与 `__APP_VERSION__` 的缓存契约**（计划 1 实施中发现）：
   旧宿主 `index.html` 用 `__APP_VERSION__` 查询串做版本失效，且 `sw.js` 中存在
   一份必须与之逐字一致的副本（见 `backend/main.py:615-617`）；两者不一致时
   Service Worker 会预缓存一个页面从不请求的地址。新版宿主 `app.html` 不含该占位符——
   新版 bundle 文件名自带内容哈希，按版本串失效可能已无必要。但该契约必须在
   **切换阶段显式重建或显式废弃**，不能默认它消失了。
   **关闭判据**：切换后的构建产物中，版本串要么存在且与 `sw.js` 中的副本逐字一致，
   要么有一条明确记录说明预缓存不再依赖版本串。仅口头声明不算关闭。
9. **旧版浏览器基线会抖动**（计划 1 Task 10 实施中发现）：同一条命令连续三次得到
   **73/1、73/1、74/0**，每次失败的是 `agent-harness-rebuild.spec.mjs` 里**不同的**
   测试，均为「5 秒内元素未出现」且均为 mock；当时机器负载 6.07/10（IDE 占约 190% CPU）。
   基线记录为 **74 passed / 0 failed**，但**它不是严格可复现的**。
   这对本设计的 oracle 策略有直接影响：**对照的两侧都可能因无关原因抖动**，
   因此 oracle spec 除断言 `trace.length > 0` 外，还必须能区分「行为差异」与
   「测试自身不稳」。切换阶段的验收不得以单次全绿为准。

   **已实测：提高超时修不好它。** 把 `expect.timeout` 从默认 5s 提到 15s 后连跑
   7 次仍是 72/2、74/0、74/0、73/1、74/0、73/1、74/0。其中一次 `expect.poll`
   用满 15000ms；另一次根本不是超时，而是 strict-mode 违规——`#note-editor`
   解析出**两个元素**：React 的 `DocumentEditor` 与旧版 Alpine textarea 同时存在。
   **那正是「两套运行时」这个根因在冻结基准里留下的痕迹。**

   **已采纳的读法（所有者确认）**：基线读作「**74 个用例，允许至多 1 个需人工确认的
   环境性失败**」，而不是「必须 74/0」。**不加 retries**——它会一并掩盖真实的 oracle
   差异，而 oracle 是本项目唯一的客观验收手段。

10. **PWA manifest 的归属**（计划 1 实施中发现）：`/manifest.json` 是后端渲染路由
   （`backend/main.py:658`），不是前端静态资源。新版构建已确保不把它卷进资源图
   （否则会产出一份含未替换 `__APP_NAME__` 的哈希副本），但切换阶段静态目录与
   后端路由的优先级仍需显式确认。
   **关闭判据**：在切换后的构建上请求 `/manifest.json`，返回的是替换后的应用名，
   而不是字面量 `__APP_NAME__`。仅口头声明不算关闭。
