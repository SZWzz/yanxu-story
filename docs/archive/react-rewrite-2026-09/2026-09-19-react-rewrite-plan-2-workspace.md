# React 重写 · 计划 2：工作区与文件树（第一个功能垂直切片）

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把工作区外壳、项目作用域与文件树（含新建/重命名/删除/拖拽、首页网格、Quick Switcher）迁移为 `frontend/src/` 下的 React + typed service 实现，并把「行为清单覆盖机制」「oracle 汇合机制」「基线不可复现的机制」三项硬要求在本切片内落地为可运行的工具。

**Architecture:** 服务端状态走 TanStack Query（query key 含 `project_id`），本地会话状态走搬运来的纯 reducer + 极薄 store，纯 UI 状态走 Zustand；`app.js` 中的领域逻辑按「只搬运不重构」搬进 `src/domain/`，`x-html` 字符串渲染与 `window.$root.*` 转发层直接消失、由 React 组件重写；旧版保持冻结、整体可运行，继续充当 oracle。

**Tech Stack:** Vite 6、React 19、TypeScript 5、Tailwind CSS v4、Vitest、Testing Library、Playwright、`@tanstack/react-query`、`zustand`、iconoir-react

**上游设计：** [`2026-09-19-react-rewrite-plan-2-workspace-design.md`](../specs/2026-09-19-react-rewrite-plan-2-workspace-design.md)（本计划的切片边界、`BI-` 覆盖声明、三项硬要求的机制均出自该文件）

> **文中 `§x.y` 的指代：** 未加书名号或路径限定的 `§x.y` 一律指**上面那份切片设计文档**的章节（例如「§5.2」= 切片设计的 oracle 汇合机制一节，「§7」= 切片设计的验收与停止条件一节）。指向总设计文档时会写全「总设计 §x.y」。
>
> **计划起点提交：** `4b1ed3a`（分支 `rewrite/react-frontend` 在本计划开始时的头部）。收口的冻结核对以它为起点。
**上游设计（总）：** [`2026-09-19-react-rewrite-design.md`](../specs/2026-09-19-react-rewrite-design.md)
**计划 1 收口（开工前必读 §3、§5、§6）：** [`../../implementation/react-rewrite-plan-1.md`](../../implementation/react-rewrite-plan-1.md)

## Global Constraints

沿用计划 1 的全部约束，另加本切片特有的部分。

**继承自计划 1**

- **后端零改动。** 不得修改 `backend/` 下任何文件，不得新增或修改 API 路由。本计划消费的现有路由见 [`附录 A`](#附录-a本切片消费的服务端契约实测)。
- **旧版整体冻结。** 不得修改 `frontend/app.js`、`frontend/index.html`、`frontend/react/`、`frontend/editor-*.js`（**含 `frontend/editor-document.js`**）、`frontend/story-*.js`、`frontend/story-language-service.js`、`frontend/playwright.config.mjs` 之外的旧版构建入口（`vite.config.mjs`、`build.mjs`）。它们是 oracle 与对照基准。
- **`frontend/agent-react.js` 是构建产物、不在 git 中**，对照旧版前必须先 `npm --prefix frontend run build` 重建。
- **硬纪律 1：每个可见表面只有一个渲染 owner。** 禁止双渲染，禁止用 `MutationObserver` 删除旧 DOM，禁止把 DOM 当业务事实源。
- **硬纪律 2：状态变更必须显式通知。** 禁止定时器驱动的状态广播。
- **硬纪律 3：异步请求一律带 generation 令牌，迟到响应丢弃。**
- **文档 draft 绝不进 query cache。** query 只负责列表与元数据；当前文档只在 `open()` 时读一次、只在 `save()` 时写。
- **service 层只返回数据**：typed、无 DOM、无 React、不发事件、不碰 store。
- **不引入**：Redux、React Router、任何第二个数据源。本切片只新增 `@tanstack/react-query` 与 `zustand` 两个运行时依赖，加上二者的传递依赖。
- **不加载远程字体、图片、图标或 CDN 运行时。**
- **所有浮层（下拉菜单、模态、确认框）必须 portal 到 `document.body`。** 侧栏容器带 `translate` 与 `overflow-hidden`（Tailwind v4 的 `md:translate-x-0` 会生成 `translate` 属性），**带 transform/translate 的祖先会成为 `position: fixed` 后代的包含块**；侧栏折叠时它又带 `md:invisible`，`visibility` 会被浮层**继承**。两者叠加的后果实测是：桌面端 `fixed inset-0` 量到的框是侧栏那一列（256×900），浮层被裁在侧栏里；折叠侧栏后对话框**看不见也点不动**——而项目删除按钮在主内容区，于是「删除项目」再次变成静默失效。**jsdom 不做布局，单测永远看不见这一类错误。**
- **浮层的键盘处理必须挂在 `document` 上（打开期间）**，不能只挂浮层自身：焦点通常停在触发按钮（浮层的**兄弟**节点）上，事件不会冒泡经过浮层 → Escape/Enter 静默失效。旧版把这类绑定挂在 `window`（`index.html:10491-10541`、`app.js:11345-11358`）。
- **主题 token 词表（写错就是静默无样式，记住名字）**：危险色 = `--red` / `--red-tint`（**没有 `--error`**）；强调色 = `--accent` / `--accent-tint` / `--accent-ink`（**没有 `--accent-primary` / `--accent-light`**）；次要/三级文本 = `--ink-2` / `--ink-3`（**没有 `--text-secondary`**）；表面/描边 = `--surface` / `--inset` / `--line` / `--line-strong`。**旧版样式表里的名字（`--accent-primary`、`--accent-light`、`--error`、`--text-secondary`）在新主题里一个都不存在**——从冻结 CSS 抄名字是这类失效的主要来源。
- **Tailwind 类名里出现的主题 token 必须真实存在于 `globals.css` 的 `@theme inline` 块。** 写错名字**不会报错也不会回退**——那条 utility 根本不生成规则，元素静默无样式（实测：`bg-accent-light` 在构建产物里命中 0 次，正确名是 `bg-accent-tint`；`--accent-primary` 也不是新主题的 token）。jsdom 不加载 CSS，浏览器也不报错，所以必须由**结构性检查**兜住：把「每个内联 `var(--x)` 都必须在 globals.css 里定义」这条既有断言**扩展成也覆盖类名**（只检查形如 `(bg|text|border|shadow|rounded)-(accent|ink|line|surface|page|canvas|inset|hover|field|green|orange|red)(-…)?` 的自有词表 token，不要试图校验任意 Tailwind 尺度）。
- **图标一律用 `iconoir-react`**（已是依赖，无需安装；设计 §7.4 的免费图标策略）。**不得**用 emoji 或文本字形充当图标；`↑↓` / `↵` / `esc` 这类键盘提示是**文字**不是图标，保持文字形态。图标名以包内实际导出为准——Task 2 Step 1 给了核对命令，选定的名字写进任务报告。
- **所有界面文案与注释使用中文。**

**本切片新增**

- **`npm --prefix frontend test` 必须保持 44 passed / 0 failed，且构成不变（6 + 16 + 22）。** 该数字由 `package.json` 的白名单 glob 收集：`"*.test.js"`（`editor-document.test.js` 1 + `story-language-service.test.js` 5）、`"react/**/*.test.mjs"`（16）、`"scripts/**/*.test.mjs"`（22）。**因此本切片不得新增 `scripts/*.test.mjs`**——新脚本的自检走脚本自带的 `--self-test` / `--check` 模式（见 Task 10、Task 11），不进入 `npm test` 的计数。
- **`frontend/editor-document.js` 与其测试、以及 `package.json:8` 的 `node --check editor-document.js`、`build.mjs` 的拷贝清单全部原样保留**（冻结）。本切片对它的处理是**复制**到 `src/domain/editor-document.ts`，不是移动。
- **`react/` 与本切片无代码继承关系。** 特别注意两处**同名不同物**，混淆会同时踩中「搬了不该搬的旧架构假设」与「新建文件语义不明」：
  - `src/state/document-session.ts`（本切片新建）**不是** `react/state/document-session.ts` 的搬运。后者是 `react/` 迁移层的实现（今天没有任何运行期使用者），已裁定不采用；它的 2 个测试**只作参考，不作规格**。
  - `src/services/api-client.ts`（本切片创建）是 `react/services/api-client.ts` 的**逐字搬运**；但 `react/services/api-client.test.mjs` **保留不动**（删掉它 `npm test` 会从 44 掉到 42）。
- **query key 约定（结构性项目隔离）：** `['projects']`（跨项目）、`['notes', projectId]`、`['folders', projectId]`、`['note', projectId, path]`、`['templates', projectId]`。任何项目作用域的 key 都必须含 `projectId`。
- **localStorage 键逐字保留**，且**只在对应行为发生时写**：`sidebarWidth`（200–600，默认 256）、`sidebarPanelCollapsed`、`sortMode`、`hideUnderscoreFolders`、`favoritesExpanded`、`noteFavorites`、`storyProjectId`、`locale`、`lastUsedTemplate`、`newButtonAction`。
- **首屏不得为 localStorage 引入闪烁：** `sortMode` 与 `hideUnderscoreFolders` 必须在 store 初始化时**同步**读取（旧版 `app.js:420`/`:426` 的字段初始化就是为此），随后的 settings 加载只是覆盖同一批值。
- **services 层不得裸调 `fetch`。** `check-discipline.mjs` 的 `SERVICE_RULE` 扫描 `src/services/**`（相对 `src/`），命中即门禁红。
- **`src/` 内不得出现被禁 API 的字面形式，注释里也不行**（`check-discipline.mjs` 是文本级匹配）：`setInterval(`、`new MutationObserver`。
- **必须保留的既有探针与锚点：** `data-react-app="true"`（`next-shell.spec.mjs` 两条用例的唯一定位符）、`TokenProbe` 的挂载位置（在 `main.tsx` 根，**不在 AppShell 内**；要挪必须先改 `next-design.spec.mjs`）、`data-cjk-sample`（保留在 AppShell 根，与 `data-react-app` 同级）、拖拽 MIME `text/storyide-path` 与 `text/storyide-kind`。
- **工作区表面的 DOM 命名原则（本计划的补充决定，设计文档未规定）：** 复用**表面自身**的 id/class/role/可访问名（`#sidebar-file-panel`、`#sidebar-project-tree`、`#sidebar-tree-toolbar`、`#sidebar-drag-zone`、`#project-root-label`、`.folder-item`、`.note-item`、`.mobile-bottom-tab`、`role="tree"`、可访问名 `展开文件夹 <name>`、`aria-current="page"` 等——它们已被冻结的 `react-workspace-migration.spec.mjs` / `ui-repair.spec.mjs` 锁成契约，切换阶段（计划 7）能少改一批断言）；**不复用**旧实现的 `#legacy-*` id 与 `react/` 层的 `data-react-*` 标记。完整清单见 [`附录 B`](#附录-bdom-契约对齐清单)。
- **oracle 的四条硬要求（违反即停止）：** ① 每条用例断言两侧 `trace.length > 0`；② 比较用 `diffTracesOrdered`（`helpers/request-trace.test.mjs` 是权威版本，它返回**对象** `{ onlyInLegacy, onlyInNext }`，不是数组）；③ 比对必须包含查询串；④ **归一化规则唯一且必须具名**（本切片只允许两条：`{PROJECT}` 占位符替换、StrictMode 相邻重复折叠）。需要新增归一化规则 = 停止条件。
- **不加 `retries`。** 为让 legacy 基线变绿而开重试 = 停止条件。
- **CI 覆盖范围（实测更正）：** `.github/workflows/quality.yml` 会缓存/生成字体载荷，然后跑 `gate:app`（含 `build:app`）并**不加过滤**地跑 `test:browser` → **legacy 与 next 两个 project 都在 CI 里跑，oracle 对照也在内**（workflow 注释就是这么写的）。**「CI 绿」包含 oracle 的通过**，CI 里 oracle 变红是真实信号。**本地**若没有字体载荷，`hasFontPayload` 守卫会跳过 next 的 dev server，那种情况的绿**不**包含 oracle，必须显式说明。

**执行约定（沿用计划 1）**

- SDD 派发链路：`task-brief` → 实现 → `task-N-report.md` → review-package → 评审 → `.superpowers/sdd/progress.md` 台账。
- `.superpowers/sdd/` 被 gitignore，**永不提交**。
- brief 是**派发时的快照**：计划修订后重新派发必须重跑 `task-brief`。
- fix 轮追加到**同一份** `task-N-report.md`，不新开文件。
- 每个 Task 的最后一步是提交；提交信息用中文，与仓库现状一致。

**开工前的两条工作区前置项（由所有者处置，不在任何 Task 内）**

1. `docs/superpowers/specs/2026-09-19-react-rewrite-plan-2-workspace-design.md` 在当前工作区处于**已删除未暂存**状态（该文件已在 `4b1ed3a` 提交）。本计划引用它，且收口的 `git status --short` 判据要求工作区干净。
2. `frontend/.bin` 是一个指向 `/tmp/zustest/node_modules/.bin` 的悬空符号链接（未跟踪）。它会让 `git status --short` 非空。

---

## 文件结构

### 新建

| 路径 | 职责 |
| --- | --- |
| `frontend/src/services/api-client.ts` | `react/services/api-client.ts` 的逐字搬运（146 行），typed 请求/错误/取消 |
| `frontend/src/services/api-client.test.ts` | 该客户端的 vitest 测试（搬运旧用例 + 补齐旧测试未覆盖的分支） |
| `frontend/src/services/project-service.ts` | 项目、笔记列表、文件夹 CRUD、移动、模板 |
| `frontend/src/services/document-service.ts` | 单篇笔记的读/写/建/删 |
| `frontend/src/services/*.test.ts` | 上面两个服务的请求契约测试（注入 `fetchImpl`，不起服务器） |
| `frontend/src/i18n/index.ts` | 极薄 i18n：`initI18n()` + 同步 `t()`，请求序列与旧版一致 |
| `frontend/src/app/query-client.ts` | TanStack Query 客户端与默认值（`staleTime`、`retry`、错误类型收敛） |
| `frontend/src/state/ui-store.ts` | Zustand：面板、侧栏宽度/折叠、排序、收藏、展开态、拖拽、模态、首页目录 |
| `frontend/src/state/document-session.ts` | 极薄会话 store：当前文档 draft / revision / dirty / 保存状态（**不是** `react/state/document-session.ts`） |
| `frontend/src/domain/folder-tree.ts` | `buildFolderTree` 纯函数化 + `getFolderNode` |
| `frontend/src/domain/sort.ts` | `getSortComparator` / `getFolderSortComparator` 合并为一处 + `SORT_MODES` / `SORT_ICONS` |
| `frontend/src/domain/note-lookup.ts` | `buildNoteLookupMaps` / `resolveWikiLink` / `wikiLinkExists` / `resolveMediaWikilink` |
| `frontend/src/domain/path-utils.ts` | `folderFromPath` / `filenameFromPath` / `inferTypeFromPath` / `escapeHtmlAttr` / `inferredNewItemTargetFolder` |
| `frontend/src/domain/system-notes.ts` | `SYSTEM_NOTE_PATHS` + `isStorySystemNote`（三条件版） |
| `frontend/src/domain/editor-document.ts` | `editor-document.js` 的搬运（剔除 `createTextEditorAdapter`） |
| `frontend/src/domain/*.test.ts` | 每个 domain 模块的伴随单测（搬运纪律：先配测试再改行为） |
| `frontend/src/shell/AppShell.tsx` | 真实外壳：icon rail + sidebar + main content，保留 `data-react-app` / `data-cjk-sample` |
| `frontend/src/shell/IconRail.tsx` | icon rail，只渲染本切片已迁移入口（files、logo/回首页） |
| `frontend/src/shell/SidebarResizer.tsx` | 侧栏宽度拖拽把手（4px，200–600 夹取，拖拽中禁选中） |
| `frontend/src/shell/MobileTabs.tsx` | 移动端底部标签栏（**部分覆盖**：只渲染 Files 入口与抽屉开关） |
| `frontend/src/features/workspace/FilePanel.tsx` | 文件面板外壳 + 工具栏 + 拖拽根区 + loading/empty 状态 |
| `frontend/src/features/workspace/FileTree.tsx` | 递归树（`role="tree"`） |
| `frontend/src/features/workspace/TreeRow.tsx` | 文件夹行 / 笔记行（含 hover 按钮、拖拽属性） |
| `frontend/src/features/workspace/FavoritesSection.tsx` | 收藏区 |
| `frontend/src/features/workspace/ProjectGate.tsx` | 未就绪闸门（`#story-project-gate` 对应物） |
| `frontend/src/features/workspace/ProjectCreator.tsx` | 项目创建器表单（`#legacy-story-project-setup` 对应物） |
| `frontend/src/features/workspace/ProjectPanel.tsx` | 项目块：切换下拉、名称/描述保存、删除（`story-context-rail` 项目块 + gate 下拉） |
| `frontend/src/features/workspace/NewItemDropdown.tsx` | 全局新建下拉（两段菜单） |
| `frontend/src/features/workspace/TemplateModal.tsx` | 模板选择模态 |
| `frontend/src/features/workspace/NameModal.tsx` | 新建/重命名命名模态 |
| `frontend/src/features/workspace/ConfirmModal.tsx` | 确认框（`role="alertdialog"`） |
| `frontend/src/features/workspace/QuickSwitcher.tsx` | Quick Switcher 模态 |
| `frontend/src/features/workspace/HomeGrid.tsx` | 首页四态 + 卡片网格 |
| `frontend/src/features/workspace/Breadcrumb.tsx` | 首页面包屑 |
| `frontend/src/features/workspace/StatsBar.tsx` | 首页统计条 |
| `frontend/src/features/workspace/document/DocumentSurface.tsx` | 占位编辑面（textarea），CM6 留给计划 6 |
| `frontend/browser-tests/oracle-workspace.spec.mjs` | oracle 对照 spec（**只在 next project 运行**） |
| `frontend/scripts/verify-legacy-baseline.mjs` | legacy 基线稳定性验证与失败分类 |
| `frontend/scripts/slice-map.mjs` | 有序切片表（数组顺序 = 优先级仲裁顺序） |
| `docs/implementation/behavior-coverage.md` | 人工维护的逐切片覆盖台账（只增不减） |
| `docs/implementation/react-rewrite-plan-2.md` | 本计划收口记录 |
| `frontend/src/features/workspace/*.test.tsx` 等 | 组件测试（与组件同目录，`*.test.tsx`） |

上表按职责分组；**每个 Task 的 `Files:` 块是权威清单**——其中另有若干小模块未在上表单独列出：`state/query-keys.ts`、`i18n/test-helpers.ts`、`shell/sidebar-width.ts`、`shell/mobile-tabs.ts`、`shell/use-global-shortcuts.ts`、`features/workspace/{hooks,project-state,homepage,useFolderTree,mutations,errors,graph}.ts`、`domain/{filename-validator,quick-switcher}.ts`。

### 修改

| 路径 | 改动 |
| --- | --- |
| `frontend/package.json` | 加 `@tanstack/react-query`、`zustand`（运行时依赖） |
| `frontend/src/main.tsx` | `initI18n()` → `QueryClientProvider` → 渲染；`TokenProbe` 位置不动 |
| `frontend/src/shell/AppShell.tsx` | 从 11 行占位换成真实外壳（整体重写，只有一个调用方） |
| `frontend/playwright.config.mjs` | legacy `testIgnore` 增加 `"**/oracle-*.spec.mjs"`；改掉 `:53-54` 与实现冲突的注释 |
| `frontend/scripts/extract-alpine-inventory.mjs` | `import` 切片表、新增「切片」列、新增未归属统计与 `--check` 模式；同步 `:165` 的「6 列」文案 |
| `docs/implementation/behavior-inventory.md` | 由脚本重跑生成（**勿手改**） |
| `docs/implementation/behavior-contracts.md` | 只增：补本切片新发现的语义契约（见 Task 11） |
| `docs/superpowers/specs/2026-09-19-react-rewrite-design.md` | §10 推进顺序表加计划 2 的链接 |

---
### Task 1: 基石（依赖、api-client、services、i18n、query client、ui store）

建立本切片所有后续任务都依赖的四块地基，并在本任务内把它们的测试写出来。本任务结束时 `gate:app` 应仍然全绿。

**Files:**

- Modify: `frontend/package.json`
- Create: `frontend/src/services/api-client.ts`
- Create: `frontend/src/services/api-client.test.ts`
- Create: `frontend/src/services/project-service.ts`
- Create: `frontend/src/services/document-service.ts`
- Create: `frontend/src/services/project-service.test.ts`
- Create: `frontend/src/services/document-service.test.ts`
- Create: `frontend/src/i18n/index.ts`
- Create: `frontend/src/i18n/test-helpers.ts`
- Create: `frontend/src/i18n/i18n.test.ts`
- Create: `frontend/src/app/query-client.ts`
- Create: `frontend/src/state/ui-store.ts`
- Create: `frontend/src/state/ui-store.test.ts`
- Modify: `frontend/src/main.tsx`

**Interfaces:**

- Consumes: 无（第一个任务）
- Produces：
  - `createApiClient(options?: ApiClientOptions): ApiClient`；`ApiClient.forProject(projectId): ApiClient`、`.json<T>(path, init?)`、`.text(path, init?)`、`.projectId`；`ApiError(status, message, code, details)`、`RequestCanceledError`
  - `createProjectService(api: ApiClient)` → `{ listProjects, createProject, deleteProject, listNotes, listTemplates, createNoteFromTemplate, createFolder, renameFolder, moveFolder, deleteFolder, moveNote, moveMedia }`（类型别名 `ProjectService`）
  - `createDocumentService(api: ApiClient)` → `{ read, save, create, remove }`（类型别名 `DocumentService`）
  - `initI18n(): Promise<void>`、`t(key: string, params?: Record<string, string | number>): string`、`applyTranslations({ locale, fallback })`
  - `createQueryClient(): QueryClient`
  - `useUiStore`（Zustand store）与其动作/选择器契约，见 Step 7

> **与设计的一处细化（需评审确认）：** 设计 §6 Task 1 写的是「`project-service.ts` / `document-service.ts` **骨架**」。本计划把**本切片要用的完整服务面**一次落地。理由：services 是纯函数、可用注入的 `fetchImpl` 完全离线测试，半成品只会把工作推给后续那些更难测的任务；而且请求形状是否正确是 oracle 能否对齐的前提，越早锁死越好。

- [ ] **Step 1: 装依赖**

```bash
npm --prefix frontend install --save @tanstack/react-query@^5 zustand@^5
```

验证：`npm --prefix frontend ls @tanstack/react-query zustand` 两个包都在 `dependencies` 中。**不要**顺手升级或新增其它依赖（尤其不要引入 React Router、Redux、任何重型状态库）。

- [ ] **Step 2: 搬运 api-client（逐字复制）**

`frontend/react/services/api-client.ts`（146 行）**逐字复制**到 `frontend/src/services/api-client.ts`。该文件没有任何 `import`，因此复制后不需要改任何一行；也不要顺手加 `@app` 别名导入。

Run: `diff <(git show HEAD:frontend/react/services/api-client.ts) frontend/src/services/api-client.ts`
Expected: **空输出**（逐字节相同）

- [ ] **Step 3: 写 api-client 的失败测试**

旧测试（`react/services/api-client.test.mjs`）只覆盖了两条：`forProject` 的查询串/`credentials`/body 透传，以及 `ApiError`/`RequestCanceledError`。它在 `node:test` 下跑且**必须保留原样**（冻结）。下面是 vitest 版本，除搬运这两条外，**补齐旧测试没有覆盖的分支**：`text()`、空 projectId 拒绝、以及「`forProject` 不修改原实例」。

创建 `frontend/src/services/api-client.test.ts`：

```ts
import { describe, expect, it } from "vitest";
import { ApiError, RequestCanceledError, createApiClient, type FetchLike } from "@app/services/api-client";

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
}

function recordingFetch(response: Response) {
  const calls: Array<{ input: string; init: RequestInit | undefined }> = [];
  const fetchImpl: FetchLike = async (input, init) => {
    calls.push({ input: String(input), init });
    return response;
  };
  return { calls, fetchImpl };
}

describe("api-client", () => {
  it("项目作用域的客户端只加一个 project_id，并保持其余请求选项不变", async () => {
    const { calls, fetchImpl } = recordingFetch(jsonResponse({ ok: true }));
    const client = createApiClient({ fetchImpl }).forProject("project-a");

    const payload = await client.json("/api/notes?limit=10", {
      method: "POST",
      body: JSON.stringify({ content: "draft" }),
      headers: { "content-type": "application/json" },
    });

    expect(payload).toEqual({ ok: true });
    expect(calls).toHaveLength(1);
    const url = new URL(calls[0].input);
    expect(url.searchParams.get("project_id")).toBe("project-a");
    expect(url.searchParams.get("limit")).toBe("10");
    expect(calls[0].init?.method).toBe("POST");
    expect(calls[0].init?.credentials).toBe("same-origin");
    expect(calls[0].init?.body).toBe(JSON.stringify({ content: "draft" }));
  });

  it("暴露结构化的有界错误，并保持取消语义", async () => {
    const conflict = createApiClient({
      fetchImpl: async () => jsonResponse({ code: "revision_conflict", message: "stale" }, 409),
    });
    await expect(conflict.json("/api/notes/chapter.md")).rejects.toMatchObject({
      name: "ApiError",
      status: 409,
      code: "revision_conflict",
      message: "stale",
    });

    const aborted = createApiClient({
      fetchImpl: async () => {
        const error = new Error("aborted");
        error.name = "AbortError";
        throw error;
      },
    });
    await expect(aborted.json("/api/slow")).rejects.toBeInstanceOf(RequestCanceledError);
  });

  it("非 JSON 响应体被截断后放进 ApiError.details，不抛解析异常", async () => {
    const huge = "x".repeat(5_000);
    const client = createApiClient({
      fetchImpl: async () => new Response(huge, { status: 500, headers: { "content-type": "text/plain" } }),
    });

    const error = await client.json("/api/notes").catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).status).toBe(500);
    // 4_000 是 MAX_ERROR_DETAIL_LENGTH，末尾带一个省略号
    expect(String((error as ApiError).details).length).toBeLessThanOrEqual(4_001);
  });

  it("text() 走 accept: text/plain，失败时抛出有界的 ApiError", async () => {
    const ok = createApiClient({ fetchImpl: async () => new Response("正文", { status: 200 }) });
    expect(await ok.text("/api/notes/a.md")).toBe("正文");

    const failed = createApiClient({ fetchImpl: async () => new Response("", { status: 404 }) });
    await expect(failed.text("/api/notes/a.md")).rejects.toMatchObject({ name: "ApiError", status: 404 });
  });

  it("空 projectId 被拒绝，且 forProject 不改动原实例", () => {
    const client = createApiClient({ fetchImpl: async () => jsonResponse({}) });
    expect(() => client.forProject("   ")).toThrow(/project_id is required/);
    expect(client.projectId).toBeNull();
    expect(client.forProject("p1").projectId).toBe("p1");
    expect(client.projectId).toBeNull();
  });
});
```

- [ ] **Step 4: 运行测试确认通过（搬运即已实现）**

Run: `npm --prefix frontend run test:unit:app -- api-client`
Expected: **5 passed**（搬运的代码本就应当通过；若有失败，说明复制过程被改动过）

- [ ] **Step 5: 写服务的失败测试**

服务测试全部注入 `fetchImpl`，**不启动服务器**。这里的关键是被断言的 URL 形状——它是 oracle 能否对齐的前提。

创建 `frontend/src/services/project-service.test.ts`：

```ts
import { describe, expect, it } from "vitest";
import { createApiClient, type FetchLike } from "@app/services/api-client";
import { createProjectService } from "@app/services/project-service";

function recording(body: unknown = { ok: true }) {
  const calls: Array<{ method: string; url: string; body: unknown }> = [];
  const fetchImpl: FetchLike = async (input, init) => {
    calls.push({
      method: init?.method ?? "GET",
      url: String(input),
      body: typeof init?.body === "string" ? JSON.parse(init.body) : undefined,
    });
    return new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } });
  };
  return { calls, service: createProjectService(createApiClient({ fetchImpl, baseUrl: "http://127.0.0.1:5174" })) };
}

describe("project-service", () => {
  it("项目目录是全局请求：不带 project_id", async () => {
    const { calls, service } = recording({ projects: [], unclaimed_projects: [] });
    await service.listProjects();
    expect(calls[0].method).toBe("GET");
    expect(calls[0].url).toBe("http://127.0.0.1:5174/api/story/projects");
  });

  it("创建项目提交 project_id/name/description", async () => {
    const { calls, service } = recording({ id: "novel", name: "小说" });
    await service.createProject({ project_id: "novel", name: "小说" });
    expect(calls[0].method).toBe("POST");
    expect(calls[0].url).toBe("http://127.0.0.1:5174/api/story/projects");
    expect(calls[0].body).toEqual({ project_id: "novel", name: "小说", description: "" });
  });

  it("删除项目必须带 { confirm: true }（后端要求作者确认）", async () => {
    const { calls, service } = recording();
    await service.deleteProject("novel");
    expect(calls[0].method).toBe("DELETE");
    expect(calls[0].url).toBe("http://127.0.0.1:5174/api/story/projects/novel");
    expect(calls[0].body).toEqual({ confirm: true });
  });

  it("项目作用域的列表请求把 project_id 放进查询串", async () => {
    const { calls, service } = recording({ notes: [], folders: [] });
    await service.listNotes("novel");
    await service.listTemplates("novel");
    expect(calls[0].url).toBe("http://127.0.0.1:5174/api/notes?project_id=novel");
    expect(calls[1].url).toBe("http://127.0.0.1:5174/api/templates?project_id=novel");
  });

  it("文件夹与笔记的移动走 body（oldPath/newPath），路径不出现在 URL 里", async () => {
    const { calls, service } = recording();
    await service.moveFolder("novel", "第一卷", "第二卷");
    await service.moveNote("novel", "第一卷/开篇.md", "第二卷/开篇.md");
    await service.moveMedia("novel", "图/a.png", "图/b.png");
    expect(calls.map((c) => c.url)).toEqual([
      "http://127.0.0.1:5174/api/folders/move?project_id=novel",
      "http://127.0.0.1:5174/api/notes/move?project_id=novel",
      "http://127.0.0.1:5174/api/media/move?project_id=novel",
    ]);
    expect(calls[0].body).toEqual({ oldPath: "第一卷", newPath: "第二卷" });
    expect(calls[1].body).toEqual({ oldPath: "第一卷/开篇.md", newPath: "第二卷/开篇.md" });
  });

  it("删除文件夹整段转义（%2F），与旧版 encodeURIComponent 口径一致", async () => {
    const { calls, service } = recording();
    await service.deleteFolder("novel", "第一卷/第一幕");
    // 旧版 app.js:11467 对整个路径做 encodeURIComponent，斜杠也被转义；后端 {folder_path:path}
    // 会把它解回 "第一卷/第一幕"。逐段编码会得到不同的 URL 串，oracle 会报出这条差异。
    expect(calls[0].url).toBe(
      "http://127.0.0.1:5174/api/folders/%E7%AC%AC%E4%B8%80%E5%8D%B7%2F%E7%AC%AC%E4%B8%80%E5%B9%95?project_id=novel",
    );
    expect(calls[0].method).toBe("DELETE");
  });

  it("从模板建笔记提交 templateName/notePath", async () => {
    const { calls, service } = recording({ path: "第一卷/开篇.md" });
    await service.createNoteFromTemplate("novel", { templateName: "章节", notePath: "第一卷/开篇.md" });
    expect(calls[0].url).toBe("http://127.0.0.1:5174/api/templates/create-note?project_id=novel");
    expect(calls[0].body).toEqual({ templateName: "章节", notePath: "第一卷/开篇.md" });
  });
});
```

创建 `frontend/src/services/document-service.test.ts`：

```ts
import { describe, expect, it } from "vitest";
import { createApiClient, type FetchLike } from "@app/services/api-client";
import { createDocumentService } from "@app/services/document-service";

function recording() {
  const calls: Array<{ method: string; url: string; body: unknown }> = [];
  const fetchImpl: FetchLike = async (input, init) => {
    calls.push({
      method: init?.method ?? "GET",
      url: String(input),
      body: typeof init?.body === "string" ? JSON.parse(init.body) : undefined,
    });
    return new Response(JSON.stringify({ path: "x", content: "" }), {
      status: 200,
      headers: { "content-type": "application/json" },
    });
  };
  return { calls, service: createDocumentService(createApiClient({ fetchImpl, baseUrl: "http://127.0.0.1:5174" })) };
}

describe("document-service", () => {
  it("读取单篇：路径原样进入 URL（不逐段编码），project_id 进查询串", async () => {
    const { calls, service } = recording();
    await service.read("novel", "第一卷/开篇.md");
    expect(calls[0].method).toBe("GET");
    // 旧版 app.js:10603 用原始路径插值；浏览器会做百分号编码，但斜杠保持字面量。
    expect(new URL(calls[0].url).pathname).toBe("/api/notes/第一卷/开篇.md");
    expect(new URL(calls[0].url).search).toBe("?project_id=novel");
  });

  it("保存是 last-write-wins，body 只有 content（不伪造 CAS）", async () => {
    const { calls, service } = recording();
    await service.save("novel", "开篇.md", "# 开篇");
    expect(calls[0].method).toBe("POST");
    expect(calls[0].body).toEqual({ content: "# 开篇" });
  });

  it("新建等价于保存空内容；删除走 DELETE 同一路径", async () => {
    const { calls, service } = recording();
    await service.create("novel", "新章.md");
    await service.remove("novel", "新章.md");
    expect(calls[0].body).toEqual({ content: "" });
    expect(calls[1].method).toBe("DELETE");
    expect(new URL(calls[1].url).pathname).toBe("/api/notes/新章.md");
  });
});
```

- [ ] **Step 6: 运行测试确认失败，然后实现服务**

Run: `npm --prefix frontend run test:unit:app -- project-service document-service`
Expected: FAIL —— `Failed to resolve import "@app/services/project-service"`

创建 `frontend/src/services/project-service.ts`：

```ts
import type { ApiClient } from "@app/services/api-client";

export type ProjectSummary = { id: string; name: string; description?: string };
export type UnclaimedProject = { id: string; has_story_data: boolean };
export type NoteSummary = {
  path: string;
  name: string;
  type: string;
  folder?: string;
  size?: number;
  modified?: string;
  tags?: string[];
};
export type NotesResponse = {
  project_id: string;
  project_root: { id: string; path: string };
  notes: NoteSummary[];
  folders: string[];
  pagination?: unknown;
};
export type TemplateSummary = { name: string; [key: string]: unknown };
export type ProjectCreateInput = { project_id: string; name: string; description?: string };

const JSON_HEADERS = { "content-type": "application/json" };

/**
 * 项目与文件树的服务边界。
 *
 * 两条 URL 口径是**故意**与旧版逐字对齐的（oracle 比对包含查询串与百分号编码）：
 * 1. 项目目录、创建、删除是**全局**请求，不带 `project_id`（后端把它们当作跨项目目录）；
 * 2. 删除文件夹用**整段** `encodeURIComponent`（斜杠转义成 %2F），与旧版 `app.js:11467` 一致；
 *    逐段编码会产出不同的 URL 串，oracle 会报出这条差异。
 */
export function createProjectService(api: ApiClient) {
  return {
    listProjects: () =>
      api.json<{ projects: ProjectSummary[]; unclaimed_projects: UnclaimedProject[] }>("/api/story/projects"),

    createProject: (input: ProjectCreateInput) =>
      api.json<ProjectSummary>("/api/story/projects", {
        method: "POST",
        headers: JSON_HEADERS,
        body: JSON.stringify({
          project_id: input.project_id,
          name: input.name,
          description: input.description ?? "",
        }),
      }),

    /** 后端要求显式作者确认，缺 `confirm` 会被拒。 */
    deleteProject: (projectId: string) =>
      api.json<unknown>(`/api/story/projects/${encodeURIComponent(projectId)}`, {
        method: "DELETE",
        headers: JSON_HEADERS,
        body: JSON.stringify({ confirm: true }),
      }),

    listNotes: (projectId: string) => api.forProject(projectId).json<NotesResponse>("/api/notes"),

    listTemplates: (projectId: string) =>
      api.forProject(projectId).json<{ templates: TemplateSummary[] }>("/api/templates"),

    createNoteFromTemplate: (projectId: string, input: { templateName: string; notePath: string }) =>
      api.forProject(projectId).json<{ path: string }>("/api/templates/create-note", {
        method: "POST",
        headers: JSON_HEADERS,
        body: JSON.stringify(input),
      }),

    createFolder: (projectId: string, path: string) =>
      api.forProject(projectId).json<unknown>("/api/folders", {
        method: "POST",
        headers: JSON_HEADERS,
        body: JSON.stringify({ path }),
      }),

    renameFolder: (projectId: string, oldPath: string, newPath: string) =>
      api.forProject(projectId).json<unknown>("/api/folders/rename", {
        method: "POST",
        headers: JSON_HEADERS,
        body: JSON.stringify({ oldPath, newPath }),
      }),

    moveFolder: (projectId: string, oldPath: string, newPath: string) =>
      api.forProject(projectId).json<unknown>("/api/folders/move", {
        method: "POST",
        headers: JSON_HEADERS,
        body: JSON.stringify({ oldPath, newPath }),
      }),

    deleteFolder: (projectId: string, path: string) =>
      api.forProject(projectId).json<unknown>(`/api/folders/${encodeURIComponent(path)}`, {
        method: "DELETE",
      }),

    moveNote: (projectId: string, oldPath: string, newPath: string) =>
      api.forProject(projectId).json<unknown>("/api/notes/move", {
        method: "POST",
        headers: JSON_HEADERS,
        body: JSON.stringify({ oldPath, newPath }),
      }),

    moveMedia: (projectId: string, oldPath: string, newPath: string) =>
      api.forProject(projectId).json<unknown>("/api/media/move", {
        method: "POST",
        headers: JSON_HEADERS,
        body: JSON.stringify({ oldPath, newPath }),
      }),
  };
}

export type ProjectService = ReturnType<typeof createProjectService>;
```

创建 `frontend/src/services/document-service.ts`：

```ts
import type { ApiClient } from "@app/services/api-client";

export type NoteDocument = {
  path: string;
  content: string;
  metadata?: Record<string, unknown>;
  backlinks?: unknown[];
};

const JSON_HEADERS = { "content-type": "application/json" };

/**
 * 单篇笔记的读写边界。
 *
 * **路径原样进 URL，不逐段编码**——旧版 `loadNote`/`saveNote`/`deleteNote` 都是原始插值
 * （`app.js:10603`、`:11885`、`:12070`），浏览器负责百分号编码；预先逐段编码会得到
 * `%2F` 形态的路径段，与旧版 trace 不一致。
 *
 * 笔记正文保存是 **last-write-wins**：后端 `POST /api/notes/{path}` 永不返回 409，
 * 因此这里**不实现冲突分支**（旧版 `react/app/DocumentEditor.tsx` 按 409 写的那段是死代码，
 * 冲突语义只对章节的 `PATCH /api/story/chapters` 存在，属计划 3）。
 */
export function createDocumentService(api: ApiClient) {
  return {
    read: (projectId: string, path: string) =>
      api.forProject(projectId).json<NoteDocument>(`/api/notes/${path}`),

    save: (projectId: string, path: string, content: string) =>
      api.forProject(projectId).json<unknown>(`/api/notes/${path}`, {
        method: "POST",
        headers: JSON_HEADERS,
        body: JSON.stringify({ content }),
      }),

    create: (projectId: string, path: string) =>
      api.forProject(projectId).json<unknown>(`/api/notes/${path}`, {
        method: "POST",
        headers: JSON_HEADERS,
        body: JSON.stringify({ content: "" }),
      }),

    remove: (projectId: string, path: string) =>
      api.forProject(projectId).json<unknown>(`/api/notes/${path}`, { method: "DELETE" }),
  };
}

export type DocumentService = ReturnType<typeof createDocumentService>;
```

Run: `npm --prefix frontend run test:unit:app -- project-service document-service`
Expected: **10 passed**（7 + 3）

- [ ] **Step 7: 写 ui store 的失败测试**

创建 `frontend/src/state/ui-store.test.ts`：

```ts
import { beforeEach, describe, expect, it } from "vitest";
import { useUiStore } from "@app/state/ui-store";

function reset() {
  localStorage.clear();
  useUiStore.getState().resetForTests();
}

describe("ui-store", () => {
  beforeEach(reset);

  it("同步读 localStorage：首屏不得为排序/下划线偏好闪一次默认值", () => {
    localStorage.setItem("sortMode", "newest");
    localStorage.setItem("hideUnderscoreFolders", "true");
    localStorage.setItem("sidebarWidth", "320");
    localStorage.setItem("sidebarPanelCollapsed", "true");
    useUiStore.getState().hydrateFromLocalStorage();
    const state = useUiStore.getState();
    expect(state.sortMode).toBe("newest");
    expect(state.hideUnderscoreFolders).toBe(true);
    expect(state.sidebarWidth).toBe(320);
    expect(state.sidebarPanelCollapsed).toBe(true);
  });

  it("sidebarWidth 夹取在 200–600", () => {
    useUiStore.getState().setSidebarWidth(120);
    expect(useUiStore.getState().sidebarWidth).toBe(200);
    useUiStore.getState().setSidebarWidth(9_999);
    expect(useUiStore.getState().sidebarWidth).toBe(600);
  });

  it("openSidebarPanel 的四条分支（含 settings 不折叠、移动端不动折叠态）", () => {
    const store = useUiStore.getState;

    // 初始态由 resetForTests 决定：活动面板是 files、侧栏展开（与旧版 app.js:429 的 activePanel: 'files' 一致）。
    expect(store().activePanel).toBe("files");
    expect(store().sidebarPanelCollapsed).toBe(false);

    // 展开态、点同面板 → 折叠
    store().openSidebarPanel("files", { isMobile: false });
    expect(store().sidebarPanelCollapsed).toBe(true);

    // 折叠态、点非 settings 面板 → 展开并切换（**这一条必须有**：settings 分支在这条之前返回，
    // 少了它，「折叠态 → 展开」这条分支在整个测试文件里就是死代码，删掉也能全绿）
    store().openSidebarPanel("files", { isMobile: false });
    expect(store().sidebarPanelCollapsed).toBe(false);
    expect(store().activePanel).toBe("files");

    // 展开态、点 settings → 切换且强制展开
    store().openSidebarPanel("settings", { isMobile: false });
    expect(store().sidebarPanelCollapsed).toBe(false);
    expect(store().activePanel).toBe("settings");

    // settings 展开态再点自己 → 不折叠（旧版 app.js:6898 的短路）
    store().openSidebarPanel("settings", { isMobile: false });
    expect(store().sidebarPanelCollapsed).toBe(false);

    // 展开态、点另一个面板 → 只切换
    store().openSidebarPanel("files", { isMobile: false });
    expect(store().activePanel).toBe("files");
    expect(store().sidebarPanelCollapsed).toBe(false);

    // 移动端不改折叠态
    store().openSidebarPanel("files", { isMobile: true });
    expect(store().sidebarPanelCollapsed).toBe(false);
    expect(store().mobileSidebarOpen).toBe(false);
  });

  it("settings 面板下折叠开关是 no-op（旧版 app.js:6898-6899 的守卫）", () => {
    const store = useUiStore.getState;
    store().openSidebarPanel("settings", { isMobile: false });
    store().toggleSidebarCollapsed();
    expect(store().sidebarPanelCollapsed).toBe(false);
    expect(localStorage.getItem("sidebarPanelCollapsed")).toBeNull();
    // 切回 files 后开关恢复生效
    store().openSidebarPanel("files", { isMobile: false });
    store().toggleSidebarCollapsed();
    expect(store().sidebarPanelCollapsed).toBe(true);
  });

  it("折叠态与宽度写回 localStorage，键名逐字不变", () => {
    useUiStore.getState().toggleSidebarCollapsed();
    expect(localStorage.getItem("sidebarPanelCollapsed")).toBe("true");
    useUiStore.getState().commitSidebarWidth(280);
    expect(localStorage.getItem("sidebarWidth")).toBe("280");
  });

  it("收藏只有一个事实源：数组即真相，Set 是派生选择器", () => {
    const store = useUiStore.getState;
    store().setFavorites(["a.md", "b.md"]);
    expect(store().favorites).toEqual(["a.md", "b.md"]);
    store().toggleFavorite("a.md");
    expect(store().favorites).toEqual(["b.md"]);
    expect(localStorage.getItem("noteFavorites")).toBe(JSON.stringify(["b.md"]));
    // 不存在第二个需要手工双写的 Set 字段
    expect("favoritesSet" in store()).toBe(false);
  });

  it("展开态用新 Set 引用通知订阅者（不再依赖框架的变更探测）", () => {
    const before = useUiStore.getState().expandedFolders;
    useUiStore.getState().toggleFolderExpanded("第一卷");
    const after = useUiStore.getState().expandedFolders;
    expect(after).not.toBe(before);
    expect(after.has("第一卷")).toBe(true);
    useUiStore.getState().expandAllFolders(["第一卷", "第一卷/第一幕"]);
    expect([...useUiStore.getState().expandedFolders].sort()).toEqual(["第一卷", "第一卷/第一幕"]);
    useUiStore.getState().collapseAllFolders();
    expect(useUiStore.getState().expandedFolders.size).toBe(0);
  });

  it("面板错误可设置也可清除（失败状态必须有文本，不允许静默）", () => {
    useUiStore.getState().setPanelError("移动失败：目标目录不存在");
    expect(useUiStore.getState().panelError).toBe("移动失败：目标目录不存在");
    useUiStore.getState().setPanelError("");
    expect(useUiStore.getState().panelError).toBe("");
  });
});
```

- [ ] **Step 8: 运行测试确认失败，然后实现 store**

Run: `npm --prefix frontend run test:unit:app -- ui-store`
Expected: FAIL —— 找不到 `@app/state/ui-store`

创建 `frontend/src/state/ui-store.ts`：

```ts
import { create } from "zustand";
import { clampSidebarWidth } from "@app/shell/sidebar-width";

export type PanelName = "files" | "settings";
export type SortMode = "a-z" | "z-a" | "newest" | "oldest" | "largest" | "smallest";
export type DraggedItem = { path: string; kind: "note" | "folder" } | null;
export type NameModalKind = "note" | "folder" | "chapter";

const SORT_MODES: SortMode[] = ["a-z", "z-a", "newest", "oldest", "largest", "smallest"];

/** 读布尔偏好。**必须能表达「缺省为真」**：`favoritesExpanded` 的旧版默认值就是 `true`
 *  （`LOCAL_SETTINGS.favoritesExpanded.default = true`，app.js:62；字段初始化 app.js:365 同）。
 *  早先的实现只写 `localStorage.getItem(key) === "true"`，于是全新 profile 的收藏区是**收起**的
 *  ——与旧版相反。这类「默认值方向」的错误不会让任何测试变红，只会让用户在第一次打开时看到不同的界面。 */
function readBool(key: string, fallback = false): boolean {
  return localStorage.getItem(key) === "true";
}

function readString(key: string, fallback: string): string {
  return localStorage.getItem(key) ?? fallback;
}

function write(key: string, value: string | number | boolean) {
  localStorage.setItem(key, typeof value === "string" ? value : String(value));
}

function readFavorites(): string[] {
  try {
    const raw = localStorage.getItem("noteFavorites");
    const parsed = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed) ? parsed.filter((item): item is string => typeof item === "string") : [];
  } catch {
    return [];
  }
}

type UiState = {
  activePanel: PanelName;
  sidebarPanelCollapsed: boolean;
  sidebarWidth: number;
  isResizing: boolean;
  mobileSidebarOpen: boolean;
  sortMode: SortMode;
  hideUnderscoreFolders: boolean;
  favorites: string[];
  favoritesExpanded: boolean;
  expandedFolders: Set<string>;
  draggedItem: DraggedItem;
  dragOverFolder: string | null;
  selectedHomepageFolder: string;
  newDropdownOpen: boolean;
  newDropdownAction: string;
  templateModalOpen: boolean;
  nameModal: { kind: NameModalKind; targetFolder: string; value: string } | null;
  confirmModal: { message: string; confirmLabel: string; cancelLabel: string; danger: boolean } | null;
  quickSwitcherOpen: boolean;
  projectGateError: string;
  /** 面板上的可读错误（每个失败都必须有文本，见 Task 6 的 errors.ts）。 */
  panelError: string;

  hydrateFromLocalStorage: () => void;
  resetForTests: () => void;
  openSidebarPanel: (panel: PanelName, options: { isMobile: boolean }) => void;
  toggleSidebarCollapsed: () => void;
  setSidebarWidth: (width: number) => void;
  commitSidebarWidth: (width: number) => void;
  setResizing: (resizing: boolean) => void;
  setMobileSidebarOpen: (open: boolean) => void;
  cycleSortMode: () => void;
  setSortMode: (mode: SortMode) => void;
  toggleHideUnderscoreFolders: () => void;
  setFavorites: (paths: string[]) => void;
  toggleFavorite: (path: string) => void;
  setFavoritesExpanded: (expanded: boolean) => void;
  toggleFolderExpanded: (path: string) => void;
  expandFolderForNote: (notePath: string) => void;
  expandAllFolders: (folders: string[]) => void;
  collapseAllFolders: () => void;
  setDraggedItem: (item: DraggedItem) => void;
  setDragOverFolder: (path: string | null) => void;
  goToHomepageFolder: (path: string) => void;
  openNameModal: (kind: NameModalKind, targetFolder: string, initialValue: string) => void;
  updateNameModalValue: (value: string) => void;
  closeNameModal: () => void;
  askConfirm: (options: { message: string; confirmLabel: string; cancelLabel: string; danger?: boolean }) => void;
  closeConfirm: () => void;
  setQuickSwitcherOpen: (open: boolean) => void;
  setNewDropdownOpen: (open: boolean, action?: string) => void;
  setTemplateModalOpen: (open: boolean) => void;
  setProjectGateError: (message: string) => void;
  setPanelError: (message: string) => void;
};

/**
 * 纯 UI 状态。**这里是唯一权威**：不得再出现需要手工双写的第二份副本
 * （旧版的 `favoritesSet`、`_sharedNotePathsList`、`folderTree` 副本就是这么来的）。
 * 业务事实与当前文档都不在这里——前者在 query cache，后者在 document-session。
 */
export const useUiStore = create<UiState>((set, get) => ({
  // 首屏同步读：旧版在字段初始化里直接读 localStorage 就是为了避免闪一次默认值（app.js:419-426）。
  activePanel: "files",
  sidebarPanelCollapsed: readBool("sidebarPanelCollapsed"),
  sidebarWidth: clampSidebarWidth(Number(readString("sidebarWidth", "256")) || 256),
  isResizing: false,
  mobileSidebarOpen: false,
  sortMode: (SORT_MODES.includes(readString("sortMode", "a-z") as SortMode)
    ? readString("sortMode", "a-z")
    : "a-z") as SortMode,
  hideUnderscoreFolders: readBool("hideUnderscoreFolders"),
  favorites: readFavorites(),
  favoritesExpanded: readBool("favoritesExpanded", true),
  expandedFolders: new Set<string>(),
  draggedItem: null,
  dragOverFolder: null,
  selectedHomepageFolder: "",
  newDropdownOpen: false,
  newDropdownAction: readString("newButtonAction", "chooser"),
  templateModalOpen: false,
  nameModal: null,
  confirmModal: null,
  quickSwitcherOpen: false,
  projectGateError: "",
  panelError: "",

  hydrateFromLocalStorage: () =>
    set({
      sortMode: readString("sortMode", "a-z") as SortMode,
      hideUnderscoreFolders: readBool("hideUnderscoreFolders"),
      sidebarWidth: clampSidebarWidth(Number(readString("sidebarWidth", "256")) || 256),
      sidebarPanelCollapsed: readBool("sidebarPanelCollapsed"),
      favoritesExpanded: readBool("favoritesExpanded", true),
      favorites: readFavorites(),
    }),

  resetForTests: () =>
    set({
      activePanel: "files",
      sidebarPanelCollapsed: false,
      sidebarWidth: 256,
      isResizing: false,
      mobileSidebarOpen: false,
      sortMode: "a-z",
      hideUnderscoreFolders: false,
      favorites: [],
      favoritesExpanded: true,
      expandedFolders: new Set<string>(),
      draggedItem: null,
      dragOverFolder: null,
      selectedHomepageFolder: "",
      newDropdownOpen: false,
      templateModalOpen: false,
      nameModal: null,
      confirmModal: null,
      quickSwitcherOpen: false,
      projectGateError: "",
      panelError: "",
    }),

  // 旧版语义（app.js:6918-6936）逐条对齐：settings 永不折叠；移动端不改折叠态。
  openSidebarPanel: (panel, { isMobile }) => {
    const { activePanel, sidebarPanelCollapsed } = get();
    if (isMobile) {
      set({ activePanel: panel });
      return;
    }
    if (panel === "settings") {
      // 只在**真的改变**时才写：设置页那次点击若不改变折叠态，就不该创建/改写这个键
      // （约束「只在对应行为发生时写」；旧版 app.js:6927-6935 同样只在翻转时写入）。
      if (sidebarPanelCollapsed) write("sidebarPanelCollapsed", false);
      set({ activePanel: panel, sidebarPanelCollapsed: false });
      return;
    }
    if (sidebarPanelCollapsed) {
      set({ activePanel: panel, sidebarPanelCollapsed: false });
      write("sidebarPanelCollapsed", false);
      return;
    }
    if (activePanel === panel) {
      set({ sidebarPanelCollapsed: true });
      write("sidebarPanelCollapsed", true);
      return;
    }
    set({ activePanel: panel });
  },

  // 旧版 `toggleSidebarPanel()`（app.js:6898-6902）在 settings 面板下是 **no-op**：
  // 设置页有自己的整屏布局，折叠开关在那里不生效。少了这道守卫就是一个用户可见的偏离，
  // 而折叠态不进请求序列，oracle 抓不到它。
  toggleSidebarCollapsed: () => {
    if (get().activePanel === "settings") return;
    const next = !get().sidebarPanelCollapsed;
    write("sidebarPanelCollapsed", next);
    set({ sidebarPanelCollapsed: next });
  },

  setSidebarWidth: (width) => set({ sidebarWidth: clampSidebarWidth(width) }),
  commitSidebarWidth: (width) => {
    const clamped = clampSidebarWidth(width);
    write("sidebarWidth", clamped);
    set({ sidebarWidth: clamped });
  },
  setResizing: (isResizing) => set({ isResizing }),
  setMobileSidebarOpen: (mobileSidebarOpen) => set({ mobileSidebarOpen }),

  cycleSortMode: () => {
    const next = SORT_MODES[(SORT_MODES.indexOf(get().sortMode) + 1) % SORT_MODES.length];
    write("sortMode", next);
    set({ sortMode: next });
  },
  setSortMode: (sortMode) => {
    write("sortMode", sortMode);
    set({ sortMode });
  },
  toggleHideUnderscoreFolders: () => {
    const next = !get().hideUnderscoreFolders;
    write("hideUnderscoreFolders", next);
    set({ hideUnderscoreFolders: next });
  },

  setFavorites: (favorites) => {
    localStorage.setItem("noteFavorites", JSON.stringify(favorites));
    set({ favorites });
  },
  toggleFavorite: (path) => {
    const current = get().favorites;
    const next = current.includes(path) ? current.filter((item) => item !== path) : [...current, path];
    localStorage.setItem("noteFavorites", JSON.stringify(next));
    set({ favorites: next });
  },
  setFavoritesExpanded: (favoritesExpanded) => {
    write("favoritesExpanded", favoritesExpanded);
    set({ favoritesExpanded });
  },

  // Set 必须换新引用：订阅者按引用比较（硬纪律 2 的落地方式）。
  toggleFolderExpanded: (path) => {
    const next = new Set(get().expandedFolders);
    if (next.has(path)) next.delete(path);
    else next.add(path);
    set({ expandedFolders: next });
  },
  expandFolderForNote: (notePath) => {
    const parts = notePath.split("/");
    if (parts.length <= 1) return;
    parts.pop();
    const next = new Set(get().expandedFolders);
    let current = "";
    parts.forEach((part, index) => {
      current = index === 0 ? part : `${current}/${part}`;
      next.add(current);
    });
    set({ expandedFolders: next });
  },
  expandAllFolders: (folders) => set({ expandedFolders: new Set(folders) }),
  collapseAllFolders: () => set({ expandedFolders: new Set<string>() }),

  setDraggedItem: (draggedItem) => set({ draggedItem }),
  setDragOverFolder: (dragOverFolder) => set({ dragOverFolder }),
  goToHomepageFolder: (path) => set({ selectedHomepageFolder: path || "" }),

  openNameModal: (kind, targetFolder, initialValue) =>
    set({ nameModal: { kind, targetFolder, value: initialValue } }),
  updateNameModalValue: (value) => {
    const modal = get().nameModal;
    if (modal) set({ nameModal: { ...modal, value } });
  },
  closeNameModal: () => set({ nameModal: null }),

  askConfirm: ({ message, confirmLabel, cancelLabel, danger = false }) =>
    set({ confirmModal: { message, confirmLabel, cancelLabel, danger } }),
  closeConfirm: () => set({ confirmModal: null }),

  setQuickSwitcherOpen: (quickSwitcherOpen) => set({ quickSwitcherOpen }),
  setNewDropdownOpen: (newDropdownOpen, action) =>
    set(action ? { newDropdownOpen, newDropdownAction: action } : { newDropdownOpen }),
  setTemplateModalOpen: (templateModalOpen) => set({ templateModalOpen }),
  setProjectGateError: (projectGateError) => set({ projectGateError }),
  setPanelError: (panelError) => set({ panelError }),
}));
```

同时创建 `frontend/src/shell/sidebar-width.ts`（Task 2 也要用，先放这里）：

```ts
export const SIDEBAR_MIN_WIDTH = 200;
export const SIDEBAR_MAX_WIDTH = 600;
export const SIDEBAR_DEFAULT_WIDTH = 256;

/** 旧版夹取区间是 200–600（app.js:14107 的 mousemove 判定 + LOCAL_SETTINGS.sidebarWidth 的 min/max）。 */
export function clampSidebarWidth(width: number): number {
  if (!Number.isFinite(width)) return SIDEBAR_DEFAULT_WIDTH;
  return Math.min(SIDEBAR_MAX_WIDTH, Math.max(SIDEBAR_MIN_WIDTH, Math.round(width)));
}
```

Run: `npm --prefix frontend run test:unit:app -- ui-store`
Expected: **8 passed**（7 条 + settings 守卫 1 条；在既有用例内部补断言不增加用例数）

- [ ] **Step 9: 写 i18n 的失败测试**

创建 `frontend/src/i18n/test-helpers.ts`：

```ts
import { applyTranslations } from "@app/i18n";

/**
 * 把组件用到的 key 装成哨兵值 `«key»`。
 *
 * 用途：断言「可访问名来自 t()，不是硬编码中文」。写死中文字面量的组件拿不到哨兵，
 * 因此这条断言对硬编码是**结构性**失败的，不是靠碰巧对上的字符串。
 */
export function installSentinelDictionary(keys: string[]): void {
  const dict: Record<string, unknown> = {};
  for (const key of keys) {
    const parts = key.split(".");
    let node = dict;
    parts.forEach((part, index) => {
      if (index === parts.length - 1) {
        node[part] = sentinel(key);
        return;
      }
      node[part] ??= {};
      node = node[part] as Record<string, unknown>;
    });
  }
  applyTranslations({ locale: dict, fallback: {} });
}

export function sentinel(key: string): string {
  return `«${key}»`;
}
```

创建 `frontend/src/i18n/i18n.test.ts`：

```ts
import { beforeEach, describe, expect, it, vi } from "vitest";

// 用假的 fetch 装出 /api/locales 的响应，断言的是**请求序列**与 key 解析语义。
const localeRequests: string[] = [];

vi.stubGlobal("fetch", async (input: RequestInfo | URL) => {
  const url = String(input);
  localeRequests.push(url);
  if (url.includes("/api/locales/zh-CN")) {
    return new Response(JSON.stringify({ sidebar: { files: "文件" } }), {
      status: 200,
      headers: { "content-type": "application/json" },
    });
  }
  if (url.includes("/api/locales/en-US")) {
    return new Response(JSON.stringify({ sidebar: { files: "Files", user_files: "Notes" } }), {
      status: 200,
      headers: { "content-type": "application/json" },
    });
  }
  return new Response("{}", { status: 404, headers: { "content-type": "application/json" } });
});

const { initI18n, t, applyTranslations } = await import("@app/i18n");

describe("i18n", () => {
  beforeEach(() => {
    localStorage.clear();
    localeRequests.length = 0;
    applyTranslations({ locale: {}, fallback: {} });
  });

  it("按 locale 预载，且非 en-US 时再取一次 en-US 作为回退", async () => {
    localStorage.setItem("locale", "zh-CN");
    await initI18n();
    expect(localeRequests.map((url) => new URL(url).pathname)).toEqual([
      "/api/locales/zh-CN",
      "/api/locales/en-US",
    ]);
  });

  it("点号路径解析、当前语言优先、缺失时回落英文、都缺时返回 key", async () => {
    localStorage.setItem("locale", "zh-CN");
    await initI18n();
    expect(t("sidebar.files")).toBe("文件");
    expect(t("sidebar.user_files")).toBe("Notes"); // 中文缺这条 → 回落英文
    expect(t("sidebar.not_translated_anywhere")).toBe("sidebar.not_translated_anywhere");
  });

  it("按 {{param}} 展开参数，缺参数时保留占位符字面量", async () => {
    applyTranslations({
      locale: { sidebar: { delete_file_for: "删除 {{name}}" } },
      fallback: {},
    });
    expect(t("sidebar.delete_file_for", { name: "开篇.md" })).toBe("删除 开篇.md");
    expect(t("sidebar.delete_file_for")).toBe("删除 {{name}}");
  });

  it("把 html lang 设成 locale 的主语言子标签", async () => {
    localStorage.setItem("locale", "zh-CN");
    await initI18n();
    expect(document.documentElement.lang).toBe("zh");
  });
});
```

- [ ] **Step 10: 运行测试确认失败，然后实现 i18n**

Run: `npm --prefix frontend run test:unit:app -- i18n`
Expected: FAIL —— 找不到 `@app/i18n`

创建 `frontend/src/i18n/index.ts`：

```ts
import { createApiClient } from "@app/services/api-client";

let translations: Record<string, unknown> = {};
let fallbackTranslations: Record<string, unknown> = {};

export function applyTranslations(next: {
  locale: Record<string, unknown>;
  fallback: Record<string, unknown>;
}): void {
  translations = next.locale;
  fallbackTranslations = next.fallback;
}

function lookup(source: Record<string, unknown>, key: string): unknown {
  return key.split(".").reduce<unknown>((value, part) => {
    if (value && typeof value === "object") return (value as Record<string, unknown>)[part];
    return undefined;
  }, source);
}

/**
 * 同步取词。
 *
 * 旧版用**同步 XHR** 在首屏渲染前把词表拉齐（index.html:33-77），因此 `t()` 永远同步。
 * 新版用 `await initI18n()` 达到同样的「首屏不闪 key」，但仍然保持 `t()` 同步。
 */
export function t(key: string, params: Record<string, string | number> = {}): string {
  let value = lookup(translations, key);
  // 新界面并非每个语言都已翻译：先回落英文，再暴露 key 本身。
  if (typeof value !== "string") value = lookup(fallbackTranslations, key);
  if (typeof value !== "string") return key;
  return value.replace(/\{\{(\w+)\}\}/g, (_, name: string) => String(params[name] ?? `{{${name}}}`));
}

function preferredLocale(): string {
  const stored = localStorage.getItem("locale");
  if (stored) return stored;
  return (navigator.language || "").toLowerCase().startsWith("zh") ? "zh-CN" : "en-US";
}

/**
 * 首屏前取词。
 *
 * **请求序列必须与旧版一致**：`/api/locales/{locale}`，当 locale 不是 en-US 时再取一次
 * `/api/locales/en-US`。顺序或条数不同，任何把 `page.goto` 纳入录制窗口的 oracle 用例
 * 都会在 locale 请求上对不上——那是**配置差异**，不是行为差异。
 */
export async function initI18n(): Promise<void> {
  const locale = preferredLocale();
  document.documentElement.lang = locale.split("-")[0];
  const api = createApiClient();
  let primary: Record<string, unknown> = {};
  try {
    primary = await api.json<Record<string, unknown>>(`/api/locales/${locale}`);
  } catch {
    primary = {};
  }
  let fallback: Record<string, unknown> = {};
  if (locale !== "en-US") {
    try {
      fallback = await api.json<Record<string, unknown>>("/api/locales/en-US");
    } catch {
      fallback = {};
    }
  }
  applyTranslations({ locale: primary, fallback });
}
```

Run: `npm --prefix frontend run test:unit:app -- i18n`
Expected: **4 passed**

- [ ] **Step 11: 建 query client 并接进 main.tsx**

创建 `frontend/src/app/query-client.ts`：

```ts
import { QueryClient } from "@tanstack/react-query";

/**
 * 默认值刻意与旧版的可观察行为对齐，三点都要保留注释，因为三点各自防一类假通过：
 * - `retry: false`：旧版不重试。开重试会在 oracle 里给**失败路径**多出请求，
 *   而那正是最需要看清楚的路径（旧版不重试 → 新版也不能重试，否则两侧 trace 必然不同）。
 * - `refetchOnWindowFocus: false`：旧版没有聚焦重取。开了会在录制窗口外多打请求。
 * - `staleTime` 给一个有限的窗口：列表数据在同一次操作序列内不被无谓重取，
 *   但项目切换靠 query key 自然隔离，不依赖过期时间。
 */
export function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        retry: false,
        refetchOnWindowFocus: false,
        staleTime: 30_000,
      },
    },
  });
}
```

修改 `frontend/src/main.tsx` 为：

```tsx
import "@app/design/globals.css";
// 必须在 globals.css 之后：fonts.css 要覆盖 globals.css 里指向 --font-inter 的 --font-sans。
import "@app/design/fonts.css";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { QueryClientProvider } from "@tanstack/react-query";
import TokenProbe from "@app/design/probe/TokenProbe";
import AppShell from "@app/shell/AppShell";
import { createQueryClient } from "@app/app/query-client";
import { initI18n } from "@app/i18n";

const container = document.getElementById("root");
if (!(container instanceof HTMLElement)) {
  throw new Error("找不到 #root 挂载点");
}

// 先取词再挂载，与旧版的同步预载等价（首屏不出现裸 key）。请求序列见 i18n/index.ts 的注释。
await initI18n();

// TokenProbe 挂在根上，而不是 AppShell 里：AppShell 是计划 2 会整体重写的占位外壳，
// 探测点挂在里面就会随外壳一起被删掉，而 next-design.spec.mjs 的断言对象也就无声消失。
// 根挂载点是本应用唯一不会随外壳重写而移动的位置——挪走它之前请先改那条 spec。
createRoot(container).render(
  <StrictMode>
    <QueryClientProvider client={createQueryClient()}>
      <TokenProbe />
      <AppShell />
    </QueryClientProvider>
  </StrictMode>,
);
```

- [ ] **Step 12: 跑受影响的门禁**

Run: `npm --prefix frontend run gate:app`
Expected: 退出码 0（`next-shell.spec.mjs` 不在这一条里；浏览器测试见 Step 13）

- [ ] **Step 13: 确认浏览器基线与旧版单元未被打扰**

Run: `npm --prefix frontend test`
Expected: **44 passed / 0 failed**（构成 6 + 16 + 22 不变；本任务没有新增 `scripts/*.test.mjs`）

Run: `npm --prefix frontend run test:browser:app -- --project=next`
Expected: **15 passed**（计划 1 的基线；本任务只改 `main.tsx` 的包裹层）

- [ ] **Step 14: 提交**

```bash
git add frontend/package.json frontend/package-lock.json frontend/src/services frontend/src/state frontend/src/i18n frontend/src/app frontend/src/shell/sidebar-width.ts frontend/src/main.tsx
git commit -m "feat(app): 计划 2 基石——api-client 搬运、项目/文档服务、i18n、query client 与 UI store"
```

---

### Task 2: 外壳（AppShell、IconRail、SidebarResizer、MobileTabs）

把 11 行的占位外壳换成真实布局。本任务结束时新版应用在 5174 上呈现「icon rail + 侧栏 + 主内容区」的完整骨架，且 `next-shell.spec.mjs` 与 `next-design.spec.mjs` 全绿。

**Files:**

- Modify: `frontend/src/shell/AppShell.tsx`
- Create: `frontend/src/shell/IconRail.tsx`
- Create: `frontend/src/shell/SidebarResizer.tsx`
- Create: `frontend/src/shell/MobileTabs.tsx`
- Create: `frontend/src/shell/mobile-tabs.ts`
- Create: `frontend/src/shell/AppShell.test.tsx`
- Create: `frontend/src/shell/IconRail.test.tsx`
- Create: `frontend/src/shell/SidebarResizer.test.tsx`
- Create: `frontend/src/design/icons.ts`（图标语义名出口，见 Step 3）
- Create: `frontend/src/test-setup.ts`（`afterEach(cleanup)`，见 Step 1 的前置修复）
- Modify: `frontend/vitest.config.mjs`（`setupFiles`，见 Step 1 的前置修复）
- Create: `frontend/src/features/workspace/FilePanel.tsx`（**本任务只建最小骨架**：面板外壳 + 头部 + 树容器 + 加载/空态；真正的树、收藏区、工具条、拖拽区在 Task 5 填入）
- Create: `frontend/src/features/workspace/WorkspaceMain.tsx`（**最小版**：未就绪渲染闸门、已就绪渲染 `#main-content-area` 占位）

**Interfaces:**

- Consumes: `useUiStore`（Task 1）、`t()`（Task 1）、`clampSidebarWidth`（Task 1）
- Produces：`AppShell`（默认导出，无 props，**保留** `data-react-app="true"` 与一个同级 `data-cjk-sample="true"` 元素）、`IconRail`、`SidebarResizer`、`MobileTabs`、`resolveMobileFilesTabAction(state)`（纯函数）、`FilePanel`（最小骨架，无 props）、`WorkspaceMain`（最小版）

**样式决定（写完不要再引新文件）：** 本切片**不新增 CSS 文件**，工作区样式全部用 Tailwind utility 表达。这是设计 §7.2「采用 Tailwind CSS v4 意味着旧 CSS 是重写而非搬运」的落地；`globals.css` 属于 beautiful-ui 基础层，只保留不改。响应式断点用 `md:` / `max-md:` 变体（768px），不写 `@media` 块。

- [ ] **Step 1: 前置修复 —— 让 Testing Library 在每个用例后自动清理**

`vitest.config.mjs` 里没有开 `globals`，而 `@testing-library/react` 的自动 `cleanup` 依赖全局的 `afterEach`——因此**同一文件里第二次 `render()` 会让 `screen` 查询命中上一次挂载**（报 `Found multiple elements`）。

处置（一次性，后续所有任务都受益）：新增 `frontend/src/test-setup.ts`：

```ts
import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

// 没开 vitest globals 时，Testing Library 的自动 cleanup 不会注册。
// 不清理的后果不是"多留一个 DOM"，而是**同一个文件里的第二次 render() 会与上一次并存**，
// screen 查询随即报 "Found multiple elements"——一个与业务无关、却会误导排查方向的失败。
afterEach(cleanup);
```

并在 `frontend/vitest.config.mjs` 的 `test` 段加一行：

```js
      setupFiles: ["src/test-setup.ts"],
```

**加了它之后，测试文件里不要再逐文件写 `afterEach(cleanup)`**（重复清理无害但属于噪音）。

- [ ] **Step 2: 写 IconRail 的失败测试**

创建 `frontend/src/shell/IconRail.test.tsx`：

```tsx
import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";
import IconRail from "./IconRail";
import { installSentinelDictionary, sentinel } from "@app/i18n/test-helpers";
import { useUiStore } from "@app/state/ui-store";

describe("IconRail", () => {
  beforeEach(() => {
    useUiStore.getState().resetForTests();
    installSentinelDictionary([
      "sidebar.workspace_navigation",
      "sidebar.files",
      "sidebar.new_button",
    ]);
  });

  it("rail 是可访问名正确的 navigation 地标", () => {
    render(<IconRail />);
    const rail = screen.getByRole("navigation", { name: sentinel("sidebar.workspace_navigation") });
    expect(rail.getAttribute("data-surface")).toBe("workspace-navigation");
  });

  it("只渲染本切片已迁移的入口：files；不渲染禁用态占位", () => {
    const { container } = render(<IconRail />);
    // 故事面板、设置齿轮、Agent 入口随各自切片加入——不渲染「灰掉的」占位（死按钮比缺席更糟）。
    expect(container.querySelectorAll("[data-nav-icon]")).toHaveLength(2); // files + panel-toggle
    expect(container.querySelector('[data-nav-icon="files"]')).toBeTruthy();
    expect(container.querySelector('[data-nav-icon="settings"]')).toBeNull();
    expect(container.querySelector('[data-nav-icon="story-world"]')).toBeNull();
  });

  it("图标按钮带 data-icon-role，且可访问名来自 t()", () => {
    const { container } = render(<IconRail />);
    const button = container.querySelector('[data-nav-icon="files"]');
    expect(button?.getAttribute("data-icon-role")).toBe("file-folder");
    expect(button?.getAttribute("aria-label")).toBe(sentinel("sidebar.files"));
  });

  it("面板切换后 active 状态与 aria-current 更新", () => {
    const { container, rerender } = render(<IconRail />);
    expect(container.querySelector('[data-nav-icon="files"]')?.getAttribute("aria-current")).toBe("page");
    useUiStore.setState({ activePanel: "settings", sidebarPanelCollapsed: false });
    rerender(<IconRail />);
    expect(container.querySelector('[data-nav-icon="files"]')?.getAttribute("aria-current")).toBeNull();
  });
});
```

- [ ] **Step 3: 运行测试确认失败**

Run: `npm --prefix frontend run test:unit:app -- IconRail`
Expected: FAIL —— 找不到 `./IconRail`

- [ ] **Step 4: 实现 IconRail**

先建 `frontend/src/design/icons.ts`：从 `iconoir-react` 里挑本切片要用的图标，导出**语义名**（后续若换图标集，只改这一个文件）。选定前先核对导出名：

```bash
node -e "import('iconoir-react').then(m => console.log(Object.keys(m).filter(k => /folder|nav|home|plus|trash|edit|page|media|image|expand|collapse/i.test(k)).sort().join(' ')))"
```

候选（**对不上就换近义名，并把最终清单写进报告**）：`Folder`、`NavArrowLeft`、`NavArrowRight`、`HomeSimple`、`Page`、`PagePlus`、`EditPencil`、`Trash`、`Expand`、`Collapse`。`icons.ts` 同时导出 `mediaIconFor(type: "note" | "image" | "audio" | "video" | "document")`（对应旧版 `getMediaIcon`，`app.js:9172-9181`）。

创建 `frontend/src/shell/IconRail.tsx`：

```tsx
import { useUiStore } from "@app/state/ui-store";
import { t } from "@app/i18n";
import { Folder, HomeSimple, NavArrowLeft, NavArrowRight } from "@app/design/icons";

/**
 * 左侧图标导航条。
 *
 * 只渲染本切片已迁移的入口（files、logo/回首页、折叠开关）。故事面板入口、设置齿轮、
 * Agent 入口随各自切片加入——**不渲染禁用态占位**：死按钮比缺席更糟。
 *
 * 保留 `data-nav-icon` + `data-icon-role` 相邻属性对与 `data-surface`：它们是
 * icon rail 的既有契约（`ui-repair.spec.mjs` 断言了属性对与三个分组的 surface 名），
 * 也是切换阶段（计划 7）少改一批断言的前提。
 */
export default function IconRail() {
  const activePanel = useUiStore((state) => state.activePanel);
  const collapsed = useUiStore((state) => state.sidebarPanelCollapsed);
  const openSidebarPanel = useUiStore((state) => state.openSidebarPanel);
  const toggleSidebarCollapsed = useUiStore((state) => state.toggleSidebarCollapsed);

  const isMobile = () => window.innerWidth <= 768;

  return (
    <nav
      // `max-md:hidden`：旧版在 ≤768px 隐藏整个 icon rail（`.icon-rail { display: none }`，
      // index.html:4770-4772），移动端只留底部标签栏。不隐藏就会出现两个 Files 入口。
      className="icon-rail flex shrink-0 flex-col items-center gap-1 py-2 max-md:hidden"
      data-surface="workspace-navigation"
      role="navigation"
      aria-label={t("sidebar.workspace_navigation")}
    >
      <button
        type="button"
        className="icon-rail-logo"
        aria-label={t("sidebar.go_to_homepage")}
        onClick={() => window.history.pushState({ homepageFolder: "" }, "", "/")}
      >
        <HomeSimple aria-hidden="true" />
      </button>

      <div
        className="icon-rail-group flex flex-col items-center gap-1"
        data-nav-group="files"
        data-surface="resource-navigation"
        role="group"
        aria-label={t("sidebar.nav_files_group")}
      >
        <button
          type="button"
          data-nav-icon="files"
          data-icon-role="file-folder"
          aria-label={t("sidebar.files")}
          aria-current={activePanel === "files" ? "page" : undefined}
          aria-expanded={activePanel === "files" && !collapsed}
          className="icon-rail-btn"
          onClick={() => openSidebarPanel("files", { isMobile: isMobile() })}
        >
          <Folder aria-hidden="true" />
        </button>
      </div>

      <div className="icon-rail-spacer flex-1" />

      <button
        type="button"
        data-nav-icon="panel-toggle"
        data-icon-role="workspace-toggle"
        aria-label={t("sidebar.toggle_sidebar")}
        aria-expanded={!collapsed}
        className="icon-rail-btn hidden md:flex"
        onClick={toggleSidebarCollapsed}
      >
        {collapsed ? <NavArrowRight aria-hidden="true" /> : <NavArrowLeft aria-hidden="true" />}
      </button>
    </nav>
  );
}
```

> 图标来自 `@app/design/icons`（见 Step 1 的清单）。**装饰性图标一律 `aria-hidden="true"`**，可访问名由按钮自己的 `aria-label` 承担——这两件事都不能省，否则屏幕阅读器会把图标名念出来。替换图标时**不要改动** `data-nav-icon` / `data-icon-role` / `aria-label` 这三个契约属性。上面用到的 5 个 key（`sidebar.workspace_navigation`、`sidebar.files`、`sidebar.go_to_homepage`、`sidebar.nav_files_group`、`sidebar.toggle_sidebar`）已确认在 `locales/zh-CN.json` 与 `locales/en-US.json` 中**都存在**；`t()` 缺 key 时返回 key 本身，哨兵断言会把这类错误直接暴露出来。**不要**使用本计划未列出的 key（例如 `notes.empty` 并不存在）。

- [ ] **Step 5: 运行测试确认通过**

Run: `npm --prefix frontend run test:unit:app -- IconRail`
Expected: **4 passed**

- [ ] **Step 6: 写 SidebarResizer 的失败测试**

创建 `frontend/src/shell/SidebarResizer.test.tsx`：

```tsx
import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";
import SidebarResizer from "./SidebarResizer";
import { clampSidebarWidth } from "./sidebar-width";
import { useUiStore } from "@app/state/ui-store";

describe("clampSidebarWidth", () => {
  it("夹取在 200–600，非法值回落默认宽度", () => {
    expect(clampSidebarWidth(150)).toBe(200);
    expect(clampSidebarWidth(700)).toBe(600);
    expect(clampSidebarWidth(321.4)).toBe(321);
    expect(clampSidebarWidth(Number.NaN)).toBe(256);
  });
});

describe("SidebarResizer", () => {
  beforeEach(() => {
    localStorage.clear();
    useUiStore.getState().resetForTests();
  });

  it("拖拽改变宽度、松手才落盘（拖拽中不刷 localStorage）", () => {
    render(<SidebarResizer />);
    const handle = screen.getByTestId("sidebar-resizer");

    fireEvent.mouseDown(handle, { clientX: 256 });
    fireEvent.mouseMove(document, { clientX: 400 });
    expect(useUiStore.getState().sidebarWidth).toBe(400);
    expect(localStorage.getItem("sidebarWidth")).toBeNull();

    fireEvent.mouseMove(document, { clientX: 9_000 });
    expect(useUiStore.getState().sidebarWidth).toBe(600); // 夹取

    fireEvent.mouseUp(document, { clientX: 600 });
    expect(localStorage.getItem("sidebarWidth")).toBe("600");
    expect(useUiStore.getState().isResizing).toBe(false);
  });

  it("拖拽中禁止选中页面文字（松手后恢复）", () => {
    render(<SidebarResizer />);
    fireEvent.mouseDown(screen.getByTestId("sidebar-resizer"), { clientX: 256 });
    expect(document.body.style.userSelect).toBe("none");
    fireEvent.mouseUp(document, { clientX: 256 });
    expect(document.body.style.userSelect).toBe("");
  });

  it("侧栏折叠时不渲染把手", () => {
    useUiStore.setState({ sidebarPanelCollapsed: true });
    render(<SidebarResizer />);
    expect(screen.queryByTestId("sidebar-resizer")).toBeNull();
  });
});
```

- [ ] **Step 7: 运行测试确认失败，然后实现 SidebarResizer**

Run: `npm --prefix frontend run test:unit:app -- SidebarResizer`
Expected: FAIL —— 找不到 `./SidebarResizer`

创建 `frontend/src/shell/SidebarResizer.tsx`：

```tsx
import { useEffect, useState } from "react";
import { useUiStore } from "@app/state/ui-store";

/**
 * 侧栏宽度拖拽把手（旧版 index.html:8723-8731 + app.js:14107）。
 *
 * 保持旧版语义：mousemove 只在 200–600 之间生效、松手才写 localStorage、
 * 拖拽期间禁止选中页面文字（BC-0098 的验收点）。移动端由父级 `max-md:hidden` 隐藏。
 */
export default function SidebarResizer() {
  const collapsed = useUiStore((state) => state.sidebarPanelCollapsed);
  const setSidebarWidth = useUiStore((state) => state.setSidebarWidth);
  const commitSidebarWidth = useUiStore((state) => state.commitSidebarWidth);
  const setResizing = useUiStore((state) => state.setResizing);
  const [dragging, setDragging] = useState(false);

  useEffect(() => {
    if (!dragging) return;
    const onMove = (event: MouseEvent) => setSidebarWidth(event.clientX);
    const onUp = (event: MouseEvent) => {
      commitSidebarWidth(event.clientX);
      setResizing(false);
      setDragging(false);
      document.body.style.userSelect = "";
    };
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
    return () => {
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
    };
  }, [dragging, commitSidebarWidth, setSidebarWidth, setResizing]);

  if (collapsed) return null;

  return (
    <div
      data-testid="sidebar-resizer"
      className="resize-handle w-1 shrink-0 cursor-col-resize max-md:hidden"
      onMouseDown={(event) => {
        event.preventDefault();
        setResizing(true);
        setDragging(true);
        document.body.style.userSelect = "none";
      }}
    />
  );
}
```

Run: `npm --prefix frontend run test:unit:app -- SidebarResizer`
Expected: **4 passed**

- [ ] **Step 8: 写 AppShell 与移动端标签栏的失败测试**

创建 `frontend/src/shell/mobile-tabs.ts`：

```ts
/**
 * 移动端底部 Files 标签的语义（旧版 app.js:15049 `mobileFilesTabClick`）。
 *
 * 抽成纯函数是为了能测：它是移动端唯一的「退出正文」入口，落点必须是当前内容的父目录，
 * 而不是项目根——那是评审确认过的「用户丢失位置」形态。
 */
export function resolveMobileFilesTabAction(state: {
  currentNote: string;
  currentMedia: string;
  selectedHomepageFolder: string;
  mobileSidebarOpen: boolean;
}): { kind: "openHomepageFolder"; folder: string } | { kind: "toggleDrawer" } {
  const openPath = state.currentNote || state.currentMedia;
  if (openPath) {
    const parts = openPath.split("/");
    parts.pop();
    return { kind: "openHomepageFolder", folder: parts.join("/") };
  }
  return { kind: "toggleDrawer" };
}
```

创建 `frontend/src/shell/AppShell.test.tsx`：

```tsx
import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";
import AppShell from "./AppShell";
import { resolveMobileFilesTabAction } from "./mobile-tabs";
import { installSentinelDictionary, sentinel } from "@app/i18n/test-helpers";
import { useUiStore } from "@app/state/ui-store";

describe("AppShell", () => {
  beforeEach(() => {
    useUiStore.getState().resetForTests();
    installSentinelDictionary(["sidebar.files", "sidebar.workspace_navigation"]);
  });

  it("保留 data-react-app 与同级的中英混排探针", () => {
    const { container } = render(<AppShell />);
    expect(container.querySelector("[data-react-app='true']")).toBeTruthy();
    // 中英混排样本：刻意不带内联 font-family，验证的是从 :root 继承的 --font-sans。
    expect(container.querySelector("[data-cjk-sample='true']")?.textContent).toContain("汉字渲染检验");
  });

  it("未选项目时主内容区显示项目闸门，而不是空页面", () => {
    render(<AppShell />);
    expect(screen.getByRole("status")).toBeTruthy();
  });

  it("侧栏折叠时不给把手与面板留位置", () => {
    useUiStore.setState({ sidebarPanelCollapsed: true });
    const { container } = render(<AppShell />);
    expect(container.querySelector("[data-testid='sidebar-resizer']")).toBeNull();
  });
});

describe("resolveMobileFilesTabAction", () => {
  it("正文打开时回到内容所在目录（不是项目根）", () => {
    expect(
      resolveMobileFilesTabAction({
        currentNote: "第一卷/第一幕/开篇.md",
        currentMedia: "",
        selectedHomepageFolder: "",
        mobileSidebarOpen: false,
      }),
    ).toEqual({ kind: "openHomepageFolder", folder: "第一卷/第一幕" });
  });

  it("根目录笔记回到根；没有正文时切换抽屉", () => {
    expect(
      resolveMobileFilesTabAction({
        currentNote: "开篇.md",
        currentMedia: "",
        selectedHomepageFolder: "第一卷",
        mobileSidebarOpen: false,
      }),
    ).toEqual({ kind: "openHomepageFolder", folder: "" });
    expect(
      resolveMobileFilesTabAction({
        currentNote: "",
        currentMedia: "",
        selectedHomepageFolder: "第一卷",
        mobileSidebarOpen: false,
      }),
    ).toEqual({ kind: "toggleDrawer" });
  });
});
```

- [ ] **Step 9: 实现 AppShell 与 MobileTabs**

修改 `frontend/src/shell/AppShell.tsx`（整体重写）：

```tsx
import type { CSSProperties } from "react";
import IconRail from "@app/shell/IconRail";
import SidebarResizer from "@app/shell/SidebarResizer";
import MobileTabs from "@app/shell/MobileTabs";
import FilePanel from "@app/features/workspace/FilePanel";
import WorkspaceMain from "@app/features/workspace/WorkspaceMain";
import { useUiStore } from "@app/state/ui-store";
import { cn } from "@app/utils/cn";

/**
 * 应用外壳：icon rail + 侧栏 + 主内容区 + 移动端标签栏。
 *
 * 两个必须保留的探针（删掉会静默破坏 next-shell / next-design）：
 * - `data-react-app="true"`：next-shell.spec.mjs 两条用例的唯一定位符；
 * - `data-cjk-sample="true"`：中英混排观感验证点，刻意不带内联 font-family。
 *   `TokenProbe` **不**在这里——它挂在 main.tsx 的根上，见那里的注释。
 *
 * 侧栏宽度的传递方式（**不要改回内联 `width`**）：像素宽度经 CSS 变量 `--sidebar-w`
 * **只在 `md:` 断点消费**。原因是一个会静默失效的 CSS 事实：内联 style 压过一切非
 * `!important` 的类，把 `width` 写成内联会让 `w-4/5 max-w-[300px]`（移动端抽屉）与
 * `md:w-(--sidebar-w)` 一起变成死代码——于是一个在桌面上拖到 600px 的宽度会被套到 375px 的手机视口上，
 * 抽屉溢出且不可滚动（根容器是 `overflow-hidden`）。
 *
 * **折叠态的几何（踩过一次的坑）**：桌面端折叠必须真的收干净。`md:min-w-[200px]` 会把一个
 * 空内容盒撑成 200px 的空白柱（`width:auto` + `min-width:200px` = 200px），而那时把手已经
 * 不渲染，用户没有任何办法把它拖回来。所以折叠时把变量置 `0px`，并在桌面端
 * `md:invisible md:border-0`（连 1px 右边框一起收掉）；下限用 `md:min-w-0`——200–600 的夹取
 * 是 store `clampSidebarWidth` 的职责，不要在 CSS 里再设一次。
 *
 * 折叠态**保留 DOM**（面板内容始终挂载），与旧版一致：旧版折叠是 `opacity:0 + pointer-events:none`，
 * 节点仍在。本实现用「宽度变量置 0 + `md:invisible` + `overflow-hidden`」达到同样的视觉效果。
 * 曾经在这里卸载面板，代价是**移动端空抽屉**：折叠态断点无关，而移动端打开路径刻意不清它。
 */
export default function AppShell() {
  const collapsed = useUiStore((state) => state.sidebarPanelCollapsed);
  const width = useUiStore((state) => state.sidebarWidth);
  const mobileSidebarOpen = useUiStore((state) => state.mobileSidebarOpen);
  const setMobileSidebarOpen = useUiStore((state) => state.setMobileSidebarOpen);

  return (
    <div className="relative flex h-screen overflow-hidden bg-page text-ink">
      <div data-react-app="true" className="flex min-w-0 flex-1">
        <IconRail />

        <div
          data-testid="workspace-sidebar"
          className={cn(
            "mobile-sidebar flex overflow-hidden border-r border-line bg-surface",
            mobileSidebarOpen
              ? "mobile-sidebar-open absolute inset-y-0 left-0 z-40 w-4/5 max-w-[300px]"
              : "absolute inset-y-0 left-0 z-40 w-4/5 max-w-[300px] -translate-x-full",
            "md:static md:z-auto md:translate-x-0 md:w-(--sidebar-w) md:min-w-0 md:max-w-[600px]",
            // 折叠在桌面端要真的收干净：`md:min-w-[200px]` 会让一个空内容盒被下限撑成
            // 200px 的空白柱（宽 auto + min-width 200 = 200），而且**没有把手能拖回来**。
            // 因此桌面端折叠 = 宽度变量置 0 + 隐藏（连 1px 右边框一起收掉）。
            // 注意 `md:invisible` 只在 ≥768px 生效，而**折叠标志本身是断点无关的**
            // （它从 localStorage 恢复，移动端打开路径刻意不清它）——所以不能靠卸载面板
            // 来实现折叠，那会给出一个移动端空抽屉（见下方 JSX 注释）。
            collapsed && "md:invisible md:border-0",
          )}
          style={{ "--sidebar-w": collapsed ? "0px" : `${width}px` } as CSSProperties}
        >
          {/* 面板内容**始终挂载**。不要改成 `{!collapsed && <FilePanel />}`：
              折叠态是**断点无关**的 store 状态（从 localStorage 恢复，且移动端打开路径刻意不清它），
              于是「曾在桌面折叠过」的设备跨到 <768px 后点移动端 Files 标签会打开一个**空抽屉**，
              而那个视口里没有任何控件能恢复（折叠开关是 `hidden md:flex`、把手是 `max-md:hidden`）。
              桌面端的收干净由 `--sidebar-w: 0px` + `overflow-hidden` + `md:invisible` 完成，
              不需要卸载 DOM；旧版折叠时也保留 DOM（opacity + pointer-events），始终挂载更贴近它。 */}
          <FilePanel />
        </div>

        <SidebarResizer />

        <main id="app-main" className="relative flex min-w-0 flex-1 flex-col overflow-hidden">
          <WorkspaceMain />
        </main>
      </div>

      {mobileSidebarOpen && (
        <div
          className="mobile-overlay fixed inset-0 z-30 bg-black/40 md:hidden"
          aria-hidden="true"
          onClick={() => setMobileSidebarOpen(false)}
        />
      )}
      <MobileTabs />

      {/* 中英混排样本：刻意不带内联 font-family，验证的是从 :root 继承的 --font-sans。 */}
      <p data-cjk-sample="true" className="sr-only">
        汉字渲染检验：他抬起头，看见天边最后一抹余晖正在退去——「要不要走？」她问。
      </p>
    </div>
  );
}
```

创建 `frontend/src/shell/MobileTabs.tsx`：

```tsx
import { useUiStore } from "@app/state/ui-store";
import { resolveMobileFilesTabAction } from "@app/shell/mobile-tabs";
import { t } from "@app/i18n";
import { Folder } from "@app/design/icons";

/**
 * 移动端底部标签栏。本切片**部分覆盖**：只渲染 Files 入口与抽屉开关，
 * Search / Tags / 故事地图 / 图谱 / 设置 tab 与各自的结果徽标随各自切片加入，
 * 对应的 `BI-` 行在 `behavior-coverage.md` 里逐条登记为「延迟」，不静默丢弃。
 *
 * `aria-label` 取本地化文案、`aria-current` 必须是字面量 `"page"`——两者都是既有断言
 * （`.mobile-bottom-tab[aria-label="设置"]` 那类选择器）依赖的形态。
 */
export default function MobileTabs() {
  const activePanel = useUiStore((state) => state.activePanel);
  const mobileSidebarOpen = useUiStore((state) => state.mobileSidebarOpen);
  const selectedHomepageFolder = useUiStore((state) => state.selectedHomepageFolder);
  const openSidebarPanel = useUiStore((state) => state.openSidebarPanel);
  const setMobileSidebarOpen = useUiStore((state) => state.setMobileSidebarOpen);
  const goToHomepageFolder = useUiStore((state) => state.goToHomepageFolder);

  // currentNote / currentMedia 来自 Task 7 的会话 store；本任务先接一个恒空的占位来源，
  // Task 7 替换为真实选择器（那时本节的行为测试会补上正文场景）。
  const currentNote = "";
  const currentMedia = "";

  const active = mobileSidebarOpen
    ? activePanel === "files"
    : !currentNote && !currentMedia;

  return (
    <nav
      className="mobile-bottom-tabs fixed inset-x-0 bottom-0 z-40 flex md:hidden"
      role="navigation"
      aria-label={t("sidebar.workspace_navigation")}
    >
      <button
        type="button"
        className="mobile-bottom-tab flex-1"
        aria-label={t("sidebar.files")}
        aria-current={active ? "page" : undefined}
        onClick={() => {
          const action = resolveMobileFilesTabAction({
            currentNote,
            currentMedia,
            selectedHomepageFolder,
            mobileSidebarOpen,
          });
          if (action.kind === "openHomepageFolder") {
            goToHomepageFolder(action.folder);
            setMobileSidebarOpen(false);
            return;
          }
          openSidebarPanel("files", { isMobile: true });
          setMobileSidebarOpen(!mobileSidebarOpen);
        }}
      >
        <Folder aria-hidden="true" />
      </button>
    </nav>
  );
}
```

- [ ] **Step 10: 运行测试确认通过**

本任务的两个最小骨架（Task 3/5/7/8 会替换掉它们的内容）：

```tsx
// frontend/src/features/workspace/FilePanel.tsx（Task 2 的最小版：外壳 + 头部 + 树容器）
import { t } from "@app/i18n";

/**
 * 文件面板外壳。Task 2 只建外壳；树、收藏区、工具条、拖拽区在 Task 5 填入。
 * 三个 id/class 从第一天起就是契约（`ui-repair.spec.mjs:415-440`），不要改名。
 */
export default function FilePanel() {
  return (
    <div id="sidebar-file-panel" className="sidebar-file-panel flex h-full flex-col">
      <div id="sidebar-files-header" className="sidebar-files-header flex items-center justify-between px-3 py-2">
        <span>{t("sidebar.files")}</span>
      </div>
      <div id="sidebar-project-tree" className="sidebar-project-tree flex-1 overflow-y-auto p-2">
        <p className="text-xs text-ink-3">{t("sidebar.loading_notes")}</p>
      </div>
    </div>
  );
}
```

```tsx
// frontend/src/features/workspace/WorkspaceMain.tsx（Task 2 的最小版：主内容区派发点）
import { t } from "@app/i18n";

/**
 * 主内容区的派发点。Task 2 只到「闸门占位」；项目闸门本体在 Task 3、
 * 文档编辑面在 Task 7、首页网格在 Task 8 接进来。
 */
export default function WorkspaceMain() {
  return (
    <div id="main-content-area" role="status" className="rounded-card border border-line p-6">
      <p className="text-sm text-ink-2">{t("story.project_required")}</p>
    </div>
  );
}
```


Run: `npm --prefix frontend run test:unit:app -- AppShell IconRail SidebarResizer`
Expected: **13 passed**（AppShell 3 + IconRail 4 + clamp 1 + SidebarResizer 3 + `resolveMobileFilesTabAction` 2）。本任务的 `FilePanel`/`WorkspaceMain` 是最小骨架：未选项目时渲染闸门（`ProjectGate` 的 `role="status"` 空卡），选中项目时渲染 `#main-content-area` 占位。

- [ ] **Step 11: 确认浏览器基线，并新增两条宽度机制断言**

Run: `npm --prefix frontend run test:browser:app -- --project=next`
Expected: **15 passed**（`data-react-app` 仍在、控制台无错误、TokenProbe 仍在、字体断言不变）

宽度机制必须被浏览器断言钉住——jsdom 不实现媒体查询，单元测试**永远**验不了它，而失效方式是静默的（内联 style 压过类）。在 `frontend/browser-tests/next-shell.spec.mjs` 末尾加两条用例：

```javascript
test("移动端抽屉宽度受 300px 上限约束，不受持久化的桌面宽度影响", async ({ page }) => {
  // 用户可能把桌面侧栏拖到 600px；该值不该被套到手机视口上（那会溢出且不可滚动）。
  await page.addInitScript(() => localStorage.setItem("sidebarWidth", "600"));
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/app.html");
  await expect(page.locator("[data-react-app='true']")).toBeVisible();
  // 旧版在 ≤768px 隐藏整个 icon rail，移动端只留底部标签栏（否则会出现两个 Files 入口）。
  await expect(page.locator(".icon-rail")).toBeHidden();
  // 打开抽屉再量——量的是用户真正会看到的那个状态（关闭态是 -translate-x-full 的离屏变体）。
  await page.getByRole("button", { name: /文件|Files/ }).last().click();
  const sidebar = page.locator("[data-testid='workspace-sidebar']");
  const box = await sidebar.boundingBox();
  // `boundingBox()` 在元素不存在或 display:none 时返回 null；少了这条，`?? 0` 会让整条断言恒真。
  expect(box).not.toBeNull();
  expect(box.width).toBeLessThanOrEqual(300);
});

test("桌面端侧栏宽度等于持久化值（宽度确实在 md: 断点被消费）", async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("sidebarWidth", "412"));
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto("/app.html");
  await expect(page.locator("[data-react-app='true']")).toBeVisible();
  await expect(page.locator(".icon-rail")).toBeVisible();
  const box = await page.locator("[data-testid='workspace-sidebar']").boundingBox();
  expect(box).not.toBeNull();
  expect(Math.round(box.width)).toBe(412);
});

test("桌面端折叠后侧栏真正收干净（不留空白柱，且把手已消失）", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto("/app.html");
  await expect(page.locator("[data-react-app='true']")).toBeVisible();
  const sidebar = page.locator("[data-testid='workspace-sidebar']");
  // 未持久化时默认 256px
  await expect.poll(async () => Math.round((await sidebar.boundingBox())?.width ?? -1)).toBe(256);
  await page.locator('[data-nav-icon="panel-toggle"]').click();
  await expect
    .poll(async () => Math.round((await sidebar.boundingBox())?.width ?? -1), {
      message: "折叠后侧栏仍占着宽度——空内容盒被 min-width 撑成了拖不回来的空白柱",
    })
    .toBe(0);
  await expect(page.locator("[data-testid='sidebar-resizer']")).toBeHidden();
});

test("在桌面折叠过的设备跨到移动端，抽屉不能是空的", async ({ page }) => {
  // 折叠态是断点无关的 store 状态（从 localStorage 恢复），而移动端打开路径刻意不清它。
  // 若折叠态把面板内容卸载掉，这里就会打开一个空抽屉——而该视口没有任何控件能恢复。
  await page.addInitScript(() => localStorage.setItem("sidebarPanelCollapsed", "true"));
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/app.html");
  await expect(page.locator("[data-react-app='true']")).toBeVisible();
  await page.locator(".mobile-bottom-tab").first().click();
  const sidebar = page.locator("[data-testid='workspace-sidebar']");
  const box = await sidebar.boundingBox();
  expect(box).not.toBeNull();
  expect(box.width).toBeGreaterThan(0);
  // 抽屉里必须有真内容，而不是一个空的装饰壳
  await expect(page.locator("#sidebar-file-panel")).toBeVisible();
});
```

这两条一起构成「宽度机制的哨兵」：只测移动端会漏掉「桌面端宽度根本没生效」，只测桌面端会漏掉 I2 那个静默失效。实现时若 `md:w-(--sidebar-w)` 这个 Tailwind v4 任意值写法不生效，改用 `md:w-[var(--sidebar-w)]` 并**把浏览器实测结果写进报告**（这条断言就是判定依据，不要凭印象选写法）。

- [ ] **Step 12: 提交**

```bash
git add frontend/src/shell frontend/src/features/workspace frontend/src/design/icons.ts frontend/src/test-setup.ts frontend/vitest.config.mjs frontend/browser-tests/next-shell.spec.mjs
git commit -m "feat(app): 工作区外壳、图标导航、侧栏拖拽与移动端标签栏"
```

---
### Task 3: 项目作用域 + 第一个 oracle spec

项目列表/创建/切换/删除、闸门、创建器、项目块，以及**本切片最关键的交付**：oracle 汇合机制在此落地（不留到收尾）。

**Files:**

- Create: `frontend/src/state/query-keys.ts`
- Create: `frontend/src/features/workspace/project-state.ts`
- Create: `frontend/src/features/workspace/project-state.test.ts`
- Create: `frontend/src/features/workspace/hooks.ts`
- Create: `frontend/src/features/workspace/ProjectGate.tsx`
- Create: `frontend/src/features/workspace/ProjectCreator.tsx`
- Create: `frontend/src/features/workspace/ProjectPanel.tsx`
- Create: `frontend/src/features/workspace/ProjectGate.test.tsx`
- Create: `frontend/src/features/workspace/ProjectCreator.test.tsx`
- Create: `frontend/src/features/workspace/WorkspaceMain.tsx`
- Modify: `frontend/src/services/project-service.ts` / `document-service.ts`（列表型方法加可选 `signal`）
- Modify: `frontend/src/services/project-service.test.ts`（断言 signal 真的传到 fetch）
- Modify: `frontend/src/app/query-client.ts`（`refetchOnMount: false` + 单测，见上方说明）
- Modify: `frontend/browser-tests/helpers/request-trace.mjs`
- Modify: `frontend/browser-tests/helpers/request-trace.test.mjs`
- Create: `frontend/browser-tests/oracle-workspace.spec.mjs`
- Modify: `frontend/playwright.config.mjs`

**Interfaces:**

- Consumes: Task 1 的 `createProjectService` / `createDocumentService` / `t()` / `useUiStore`
- Produces：
  - `projectKeys`：`{ list(): ["projects"], notes(projectId): ["notes", projectId], folders(projectId): ["folders", projectId], templates(projectId): ["templates", projectId] }`
  > `note(projectId, path)` 这个键**留到 Task 7 才定义**：它正是「把当前文档放进 query cache」的那把钥匙，而本切片明令禁止那样做（设计 §8.2 的丢字根因）。**不要**在本任务里预先定义它——一个没人调用但语义危险的键，就是下一个任务顺手采用的默认写法。
  - `useProjects()`, `useNotesQuery(projectId)`, `useActiveProjectId()`, `useProjectReady()`, `useSwitchProject()`, `useCreateProject()`, `useDeleteProject()`
  - `resolveActiveProjectId(state: { projects, unclaimed, storedId, defaultId }): string | null`、`projectOptionLabel(project): string`、`isProjectReady(state): boolean`、`validateProjectDraft(draft): { valid: boolean; errors: {...} }`
  - `helpers/request-trace.mjs` 新增：`normalizeProjectId(trace, projectId)`、`collapseStrictModeDuplicates(trace)`、`dropUnmigratedLegacyRequests(trace, patterns)`

**⚠️ 本任务引入一条新的 oracle 规则，必须评审确认（见 [附录 C](#附录-coracle-对照的三条规则与「未迁移清单」)）。** 旧版在任何一次项目切换/打开笔记里都会打出一批**本切片尚未迁移**的旁路请求（故事状态、标签、共享笔记、语义分析）。它们与新版无关，却会让 `diffTracesOrdered` 的**逐位比对**整体错位。处置是：把「旧版已存在、新版尚未迁移」的请求在**比对之前**从**旧版一侧**删掉，并且每条都必须具名、必须至少命中一次、必须写明归属计划与关闭判据。新版多发任何请求仍然失败。

**本任务还要补一条 query 默认值（Task 2 修复轮暴露出来的 oracle 风险）：** 挂载即取数在 React Query 是默认行为，而旧版只在明确的动作上取数。任何组件的**重新挂载**（面板切换、条件渲染、后续计划里的抽屉）只要发生在 `staleTime` 过期之后，就会多打一次 `GET /api/notes`——那是一条会被 oracle 报出来的假差异，而且极难查。处置：在 `frontend/src/app/query-client.ts` 的 `defaultOptions.queries` 加 `refetchOnMount: false`，并补一条单测断言它（`createQueryClient().getDefaultOptions().queries?.refetchOnMount === false`）。显式 `invalidateQueries` 仍会重取，失败恢复路径不受影响。（Task 2 的折叠态最终改为**保留 DOM**，所以这条现在是预防性的，而非在补一个已存在的漏洞——但它拦的是整类问题，成本一行。）

- [ ] **Step 1: 写 query key 与项目状态的失败测试**

创建 `frontend/src/features/workspace/project-state.test.ts`：

```ts
import { describe, expect, it } from "vitest";
import {
  isProjectReady,
  projectOptionLabel,
  resolveActiveProjectId,
  validateProjectDraft,
} from "./project-state";

const projects = [
  { id: "default", name: "默认" },
  { id: "novel", name: "小说" },
];

describe("resolveActiveProjectId", () => {
  it("优先已存 id，其次 default，再次第一个项目，都没有则 null", () => {
    expect(resolveActiveProjectId({ projects, storedId: "novel", defaultId: "default" })).toBe("novel");
    expect(resolveActiveProjectId({ projects, storedId: "gone", defaultId: "default" })).toBe("default");
    expect(resolveActiveProjectId({ projects, storedId: "", defaultId: "nope" })).toBe("default");
    expect(resolveActiveProjectId({ projects: [{ id: "a", name: "A" }], storedId: "", defaultId: "default" })).toBe("a");
    expect(resolveActiveProjectId({ projects: [], storedId: "", defaultId: "default" })).toBeNull();
    // 「default」是 API 兼容值，不是可见的首个项目：它不在列表里就不能被选中。
    expect(resolveActiveProjectId({ projects: [{ id: "a", name: "A" }], storedId: "default", defaultId: "default" })).toBe("a");
  });

  it("就绪判定要求 id 与列表中的项目一致（四项与旧版 storyProjectReady 等价）", () => {
    expect(isProjectReady({ activeId: "novel", projects })).toBe(true);
    expect(isProjectReady({ activeId: "", projects })).toBe(false);
    expect(isProjectReady({ activeId: "gone", projects })).toBe(false);
  });

  it("下拉选项文案是「名称 · id」（中间点，两侧带空格）", () => {
    expect(projectOptionLabel({ id: "novel", name: "小说" })).toBe("小说 · novel");
  });
});

describe("validateProjectDraft", () => {
  it("id 必须是 [A-Za-z0-9][A-Za-z0-9._-]{0,63}，名称非空", () => {
    expect(validateProjectDraft({ project_id: "novel-1", name: "小说" }).valid).toBe(true);
    expect(validateProjectDraft({ project_id: "-bad", name: "小说" }).errors.project_id).toBeTruthy();
    expect(validateProjectDraft({ project_id: "a".repeat(65), name: "小说" }).errors.project_id).toBeTruthy();
    expect(validateProjectDraft({ project_id: "novel", name: "  " }).errors.name).toBeTruthy();
    expect(validateProjectDraft({ project_id: "小说", name: "小说" }).errors.project_id).toBeTruthy();
  });
});
```

- [ ] **Step 2: 运行确认失败，然后实现 project-state 与 query keys**

Run: `npm --prefix frontend run test:unit:app -- project-state`
Expected: FAIL —— 找不到 `./project-state`

创建 `frontend/src/features/workspace/project-state.ts`：

```ts
import type { ProjectSummary, UnclaimedProject } from "@app/services/project-service";

export const DEFAULT_PROJECT_ID = "default";
/** 与旧版 `#story-project-setup-id` 的 pattern 属性逐字一致。 */
export const PROJECT_ID_PATTERN = /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/;

/**
 * 活动项目的选择规则（旧版 `loadStoryProjects` app.js:2512-2543 逐条对齐）：
 * 已存 id → 默认 id → 列表第一个 → null。
 * 注意 `default` 只是 API 兼容 id，不是可见的首个项目：它不在列表里就不能被选中。
 */
export function resolveActiveProjectId(input: {
  projects: ProjectSummary[];
  storedId: string;
  defaultId?: string;
}): string | null {
  const defaultId = input.defaultId ?? DEFAULT_PROJECT_ID;
  const ids = input.projects.map((project) => project.id);
  if (input.storedId && ids.includes(input.storedId)) return input.storedId;
  if (ids.includes(defaultId)) return defaultId;
  return ids[0] ?? null;
}

/** 旧版 `storyProjectReady()` 的等价判定：id 非空且确实在项目列表中。 */
export function isProjectReady(input: { activeId: string; projects: ProjectSummary[] }): boolean {
  if (!input.activeId) return false;
  return input.projects.some((project) => project.id === input.activeId);
}

export function projectOptionLabel(project: ProjectSummary): string {
  return `${project.name} · ${project.id}`;
}

export function validateProjectDraft(draft: { project_id: string; name: string; description?: string }):
  | { valid: true; errors: Record<string, never> }
  | { valid: false; errors: { project_id?: string; name?: string } } {
  const errors: { project_id?: string; name?: string } = {};
  if (!PROJECT_ID_PATTERN.test(draft.project_id.trim())) errors.project_id = "invalid_project_id";
  if (!draft.name.trim()) errors.name = "required_project_name";
  if (Object.keys(errors).length > 0) return { valid: false, errors };
  return { valid: true, errors: {} };
}

export type { ProjectSummary, UnclaimedProject };
```

创建 `frontend/src/state/query-keys.ts`：

```ts
/**
 * query key 约定：**项目作用域的 key 必须含 projectId**。
 *
 * 这是设计 §8.1 的核心机制——项目隔离从「必须小心遵守」变成结构性不可能违反：
 * 切换项目时旧 key 自然失效，串数据的 bug 无法构造出来。
 * 集中定义还有一个好处：`oracle` 断言「请求带对了 project_id」时，键与请求是同一处来源。
 */
export const projectKeys = {
  list: () => ["projects"] as const,
  notes: (projectId: string) => ["notes", projectId] as const,
  folders: (projectId: string) => ["folders", projectId] as const,
  templates: (projectId: string) => ["templates", projectId] as const,
  note: (projectId: string, path: string) => ["note", projectId, path] as const,
};
```

- [ ] **Step 3: 给列表型服务方法加可选 signal（硬纪律 3 的落地）**

修改 `frontend/src/services/project-service.ts`：`listProjects`、`listNotes`、`listTemplates` 与 `document-service.ts` 的 `read` 接受 `options: { signal?: AbortSignal } = {}`，并把它透传给 `api.json(path, { signal: options.signal })`。取消时的语义由 api-client 负责（`AbortError` → `RequestCanceledError`）。

在 `frontend/src/services/project-service.test.ts` 追加：

```ts
  it("列表请求把 AbortSignal 透传到 fetch（迟到响应靠取消丢弃）", async () => {
    const seen: Array<AbortSignal | null | undefined> = [];
    const fetchImpl: FetchLike = async (_input, init) => {
      seen.push(init?.signal);
      return new Response(JSON.stringify({ notes: [], folders: [] }), {
        status: 200,
        headers: { "content-type": "application/json" },
      });
    };
    const service = createProjectService(createApiClient({ fetchImpl }));
    const controller = new AbortController();
    await service.listNotes("novel", { signal: controller.signal });
    expect(seen[0]).toBe(controller.signal);
  });
```

Run: `npm --prefix frontend run test:unit:app -- project-service`
Expected: **8 passed**

- [ ] **Step 4: 写 oracle 工具新增函数的失败测试**

在 `frontend/browser-tests/helpers/request-trace.test.mjs` **末尾追加**（不要改动既有用例）：

```js
test("normalizeProjectId 只替换本侧的项目 id 字面量", () => {
  const trace = [
    { method: "GET", path: "/api/notes?project_id=alpha" },
    { method: "GET", path: "/api/notes?project_id=beta" },
  ];
  expect(normalizeProjectId(trace, "alpha")).toEqual([
    { method: "GET", path: "/api/notes?project_id={PROJECT}" },
    // 同侧的**其它**项目 id 不被归一——它必然产生 diff，这正是我们要抓住的
    // 「请求了别的项目」。
    { method: "GET", path: "/api/notes?project_id=beta" },
  ]);
});

test("collapseStrictModeDuplicates 只折叠相邻且完全相同的 GET", () => {
  const trace = [
    { method: "GET", path: "/api/notes?project_id=p" },
    { method: "GET", path: "/api/notes?project_id=p" },
    { method: "POST", path: "/api/notes/a.md?project_id=p" },
    { method: "POST", path: "/api/notes/a.md?project_id=p" },
    { method: "GET", path: "/api/folders?project_id=p" },
  ];
  expect(collapseStrictModeDuplicates(trace)).toEqual([
    { method: "GET", path: "/api/notes?project_id=p" },
    // POST 是写：即使相邻相同也不折叠，重复的写请求是真差异
    { method: "POST", path: "/api/notes/a.md?project_id=p" },
    { method: "POST", path: "/api/notes/a.md?project_id=p" },
    { method: "GET", path: "/api/folders?project_id=p" },
  ]);
});

test("dropUnmigratedLegacyRequests 只删声明的模式，并报出每条命中次数", () => {
  const trace = [
    { method: "GET", path: "/api/story/state?project_id={PROJECT}" },
    { method: "GET", path: "/api/notes?project_id={PROJECT}" },
    { method: "GET", path: "/api/tags?project_id={PROJECT}" },
  ];
  const patterns = ["GET /api/story/state?project_id={PROJECT}", "GET /api/tags?project_id={PROJECT}"];
  const { trace: kept, matched } = dropUnmigratedLegacyRequests(trace, patterns);
  expect(kept).toEqual([{ method: "GET", path: "/api/notes?project_id={PROJECT}" }]);
  expect(matched).toEqual({ "GET /api/story/state?project_id={PROJECT}": 1, "GET /api/tags?project_id={PROJECT}": 1 });
  // 未命中的模式在 matched 里是 0——调用方据此把「清单过期」变成失败，而不是静默放过。
  const stale = dropUnmigratedLegacyRequests(trace, ["GET /api/never?project_id={PROJECT}"]);
  expect(stale.matched["GET /api/never?project_id={PROJECT}"]).toBe(0);
});
```

Run: `npm --prefix frontend run test:browser:app -- request-trace --project=next --reporter=line`
Expected: FAIL —— 三个函数未定义

- [ ] **Step 5: 实现这三个函数**

在 `frontend/browser-tests/helpers/request-trace.mjs` **末尾追加**：

```js
/**
 * 把某一侧 trace 里**本侧自己的**项目 id 字面量替换成 `{PROJECT}`。
 *
 * 为什么需要：两侧各建一个测试项目（写操作不互相污染，设计 §5.2），因此 project_id
 * 字面量必然不同。归一**只**作用于本侧声明的那个 id：同侧出现的其它项目 id 保持原样，
 * 于是「新版取了别的项目的数据」会直接产生 diff，而不是被归一悄悄抹平。
 * **禁止**把这条规则扩展成「任何 project_id 都归一」——那会退化成假通过。
 */
export function normalizeProjectId(trace, projectId) {
  if (!projectId) throw new Error("normalizeProjectId 需要一个具名的 projectId");
  return trace.map((entry) => ({
    ...entry,
    path: entry.path.replaceAll(`project_id=${projectId}`, "project_id={PROJECT}"),
  }));
}

/**
 * 折叠**相邻且完全相同**的 GET。
 *
 * 只用于 next 一侧：新版跑在 Vite dev server 上即开发模式 React，StrictMode 会双调用
 * effect，mount 时的重复读是**预期内**的开发期产物。
 * 三条自我约束，防止它变成掩盖差异的口子：
 * - 只对 GET 生效——重复的**写**请求是真差异，必须暴露；
 * - 只折叠**相邻**的重复——间隔出现的重复是真实的重复调用；
 * - 只折叠**完全相同**的方法+路径。
 */
export function collapseStrictModeDuplicates(trace) {
  const out = [];
  for (const entry of trace) {
    const previous = out[out.length - 1];
    if (
      previous
      && previous.method === "GET"
      && entry.method === "GET"
      && previous.path === entry.path
    ) {
      continue;
    }
    out.push(entry);
  }
  return out;
}

/**
 * 从**旧版一侧**删掉「旧版已存在、新版尚未迁移」的请求，并报出每条模式的命中次数。
 *
 * 为什么不是在断言里容忍差异：`diffTracesOrdered` 是**逐位**比对、不做对齐，一次插入或
 * 删除会让整个尾部错位（见本文件 diffTracesOrdered 的说明）。因此在比对**之前**删除，
 * 才能保持位置可比。
 *
 * 三条防滥用约束（调用方必须落实）：
 * 1. 只允许删**旧版侧**的请求。新版多发任何请求仍然失败；
 * 2. `matched` 必须被断言：命中 0 次的模式说明清单过期（那条行为已经迁移完了），
 *    调用方应让它失败，而不是留着一张越来越长的清单；
 * 3. 每条模式都必须写明归属计划与关闭判据（写在 spec 的注释里）。
 */
export function dropUnmigratedLegacyRequests(trace, patterns) {
  const matched = {};
  for (const pattern of patterns) matched[pattern] = 0;
  const allowed = new Set(patterns);
  const kept = [];
  for (const entry of trace) {
    const key = `${entry.method} ${entry.path}`;
    if (allowed.has(key)) {
      matched[key] += 1;
      continue;
    }
    kept.push(entry);
  }
  return { trace: kept, matched };
}
```

Run: `npm --prefix frontend run test:browser:app -- request-trace --project=next --reporter=line`
Expected: **13 passed**（原 10 + 新 3）

- [ ] **Step 6: 让 oracle spec 只在 next project 下运行**

修改 `frontend/playwright.config.mjs`：

1. legacy project 的 `testIgnore` 增加一项：

```javascript
      testIgnore: ["**/runtime/**", "**/next-*.spec.mjs", "**/oracle-*.spec.mjs", "**/helpers/**"],
```

2. 把 `:53-54` 那段与实现冲突的注释（原文写 oracle「同时纳入两个 project」，而实际 legacy 没有 `testMatch`、会把它一并收集，于是两个 context 都指向 4173——正是设计 §9.2 点名的「空对空假通过」）改成：

```javascript
      // 新版：只跑新版专属 spec 与对照工具。oracle 对照 spec 用 `oracle-*` 前缀，
      // **只在 next 下运行**：spec 内部自己开第二个 context 取 legacy 一侧，
      // 因此 legacy project 必须用 testIgnore 排除它，否则两个 context 都会落在
      // 4173 上，产出两条相同的 trace 与一个空 diff——那是「空对空假通过」。
```

验证：`npm --prefix frontend run test:browser:app -- --project=legacy --list | grep -c oracle` 应为 **0**；`--project=next --list | grep -c oracle` 应为 **1**。

- [ ] **Step 7: 写项目 UI（闸门、创建器、项目块）的失败测试**

创建 `frontend/src/features/workspace/ProjectGate.test.tsx`：

```tsx
import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";
import ProjectGate from "./ProjectGate";
import { installSentinelDictionary, sentinel } from "@app/i18n/test-helpers";

// `ReactNode` 必须显式 import：`jsx: react-jsx` 不会自动引入 React 命名空间，
// 写 `React.ReactNode` 会因找不到 `React` 而类型检查失败。
function wrapper(children: ReactNode) {
  return render(<QueryClientProvider client={new QueryClient()}>{children}</QueryClientProvider>);
}

describe("ProjectGate", () => {
  beforeEach(() => {
    installSentinelDictionary([
      "story.project_required",
      "story.project_entry_heading",
      "story.project_entry_description",
      "story.create_open_project",
      "story.open_project",
      "story.choose_project",
      "story.unclaimed_project_action",
    ]);
  });

  it("是 aria-live 区域，且只有一个创建入口（不出现第二个入口）", () => {
    const { container } = wrapper(<ProjectGate projects={[]} unclaimed={[]} onSelect={vi.fn()} onCreate={vi.fn()} onClaim={vi.fn()} />);
    const gate = container.querySelector("#story-project-gate");
    expect(gate?.getAttribute("aria-live")).toBe("polite");
    expect(screen.getAllByRole("button", { name: sentinel("story.create_open_project") })).toHaveLength(1);
  });

  it("有项目时渲染下拉，选项文案是「名称 · id」，未见项目给出认领按钮", () => {
    const { container } = wrapper(
      <ProjectGate
        projects={[{ id: "novel", name: "小说" }]}
        unclaimed={[{ id: "legacy", has_story_data: true }]}
        onSelect={vi.fn()}
        onCreate={vi.fn()}
        onClaim={vi.fn()}
      />,
    );
    const select = container.querySelector("#story-project-gate-select") as HTMLSelectElement;
    expect(select).toBeTruthy();
    // 可访问名来自 t()，且与可见 label 用的是同一个 key（BC-0117）
    expect(select.getAttribute("aria-label") ?? container.querySelector('label[for="story-project-gate-select"]')?.textContent).toBeTruthy();
    expect(container.textContent).toContain("小说 · novel");
    expect(screen.getByRole("button", { name: /legacy/ })).toBeTruthy();
  });
});
```

创建 `frontend/src/features/workspace/ProjectCreator.test.tsx`：

```tsx
import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ProjectCreator from "./ProjectCreator";
import { installSentinelDictionary, sentinel } from "@app/i18n/test-helpers";

const KEYS = [
  "story.project_entry_heading", "story.project_entry_description", "story.project_id",
  "story.project_id_hint", "story.project_id_help", "story.new_project_name",
  "story.project_name_hint", "story.description_optional", "story.project_description_hint",
  "story.create_open_project", "story.claim_open_project", "common.cancel",
];

describe("ProjectCreator", () => {
  beforeEach(() => installSentinelDictionary(KEYS));

  it("三个字段都带 label 与 aria-label，id 字段受 pattern 约束", () => {
    const { container } = render(<ProjectCreator mode="create" onSubmit={vi.fn()} onCancel={vi.fn()} />);
    const id = container.querySelector("#story-project-setup-id") as HTMLInputElement;
    expect(id.getAttribute("pattern")).toBe("[A-Za-z0-9][A-Za-z0-9._-]{0,63}");
    expect(id.required).toBe(true);
    expect(container.querySelector("#story-project-setup-name")).toBeTruthy();
    expect(container.querySelector("#story-project-setup-description")).toBeTruthy();
    expect(container.querySelector("label[for='story-project-setup-id']")).toBeTruthy();
  });

  it("认领模式下 id 只读、提交按钮文案取 claim 的 key", () => {
    const { container } = render(
      <ProjectCreator mode="claim" projectId="legacy" onSubmit={vi.fn()} onCancel={vi.fn()} />,
    );
    const id = container.querySelector("#story-project-setup-id") as HTMLInputElement;
    expect(id.readOnly).toBe(true);
    expect(id.value).toBe("legacy");
    expect(screen.getByRole("button", { name: sentinel("story.claim_open_project") })).toBeTruthy();
  });

  it("空名称不提交，并在 role=alert 的错误槽里给出文案", () => {
    const onSubmit = vi.fn();
    const { container } = render(<ProjectCreator mode="create" onSubmit={onSubmit} onCancel={vi.fn()} />);
    fireEvent.change(container.querySelector("#story-project-setup-id")!, { target: { value: "novel" } });
    fireEvent.submit(container.querySelector("form")!);
    expect(onSubmit).not.toHaveBeenCalled();
    expect(container.querySelector("[role='alert']")?.textContent).toBeTruthy();
  });

  it("合法输入提交 { project_id, name, description }（都 trim）", () => {
    const onSubmit = vi.fn();
    const { container } = render(<ProjectCreator mode="create" onSubmit={onSubmit} onCancel={vi.fn()} />);
    fireEvent.change(container.querySelector("#story-project-setup-id")!, { target: { value: " novel " } });
    fireEvent.change(container.querySelector("#story-project-setup-name")!, { target: { value: " 小说 " } });
    fireEvent.submit(container.querySelector("form")!);
    expect(onSubmit).toHaveBeenCalledWith({ project_id: "novel", name: "小说", description: "" });
  });
});
```

- [ ] **Step 8: 实现四个组件与 hooks**

创建 `frontend/src/features/workspace/hooks.ts`：

```ts
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo } from "react";
import { createApiClient } from "@app/services/api-client";
import { createProjectService, type ProjectSummary } from "@app/services/project-service";
import { createDocumentService } from "@app/services/document-service";
import { projectKeys } from "@app/state/query-keys";
import { isProjectReady, resolveActiveProjectId } from "./project-state";

// 模块级单例：与旧版「一个控制器实例」等价，且让 fetchImpl 可注入（测试用）。
const api = createApiClient();
export const projectService = createProjectService(api);
export const documentService = createDocumentService(api);

export function useProjects() {
  return useQuery({
    queryKey: projectKeys.list(),
    queryFn: ({ signal }) => projectService.listProjects({ signal }),
  });
}

/**
 * 项目作用域的第一个数据查询。本任务只负责「切换项目会按新 key 重新取数」，
 * **树的渲染在 Task 5**，本任务不消费它的数据。
 */
export function useNotesQuery(projectId: string) {
  return useQuery({
    queryKey: projectKeys.notes(projectId),
    queryFn: ({ signal }) => projectService.listNotes(projectId, { signal }),
    enabled: Boolean(projectId),
  });
}

export function useActiveProjectId(): { activeId: string; storedId: string } {
  const { data } = useProjects();
  const storedId = localStorage.getItem("storyProjectId") ?? "";
  const projects: ProjectSummary[] = data?.projects ?? [];
  const activeId = useMemo(
    () => resolveActiveProjectId({ projects, storedId }) ?? "",
    [projects, storedId],
  );
  return { activeId, storedId };
}

export function useProjectReady(): boolean {
  const { activeId } = useActiveProjectId();
  const { data } = useProjects();
  return isProjectReady({ activeId, projects: data?.projects ?? [] });
}

export function useSwitchProject() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (projectId: string) => {
      // 切换即写入权威来源（localStorage），并把**项目作用域**的缓存整体丢弃：
      // 旧 key 的缓存留着只会误导后续读取。跨项目的 `['projects']` 不动。
      localStorage.setItem("storyProjectId", projectId);
      return projectId;
    },
    onSuccess: (projectId) => {
      queryClient.removeQueries({
        predicate: (query) => query.queryKey[0] !== "projects" && query.queryKey[1] !== projectId,
      });
    },
  });
}

export function useCreateProject() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: { project_id: string; name: string; description?: string }) =>
      projectService.createProject(input),
    onSuccess: (project) => {
      localStorage.setItem("storyProjectId", project.id);
      // **本地插入，不 invalidate**：旧版 `createStoryProject` 是 `this.storyProjects = [...].sort(byName)`
      // （app.js:2725-2726），不发任何列表请求。这里若 invalidate，就会多打一条
      // `GET /api/story/projects`——那是**在范围内**的端点，oracle 会把它报成「新版多发请求」，
      // 而那时最省事的错误做法是去放宽 oracle。**只有删除才 refetch**（旧版 app.js:6343 调 loadStoryProjects）。
      queryClient.setQueryData(projectKeys.list(), (data: ProjectsResponse | undefined) => {
        const projects = [...(data?.projects ?? []), project].sort((a, b) => a.name.localeCompare(b.name));
        return { projects, unclaimed_projects: data?.unclaimed_projects ?? [] };
      });
    },
  });
}

export function useClaimProject() {
  const queryClient = useQueryClient();
  return useMutation({
    // 认领也走服务层（与 updateProject 同一层），不要在 hook 里内联请求。
    mutationFn: (input: { project_id: string; name: string; description?: string }) =>
      projectService.claimProject(input),
    onSuccess: (project, input) => {
      localStorage.setItem("storyProjectId", project.id);
      // 同 create：旧版 `claimStoryProject` 是本地 append + 从 unclaimed 里 filter（app.js:2825-2831）。
      queryClient.setQueryData(projectKeys.list(), (data: ProjectsResponse | undefined) => ({
        projects: [...(data?.projects ?? []), project].sort((a, b) => a.name.localeCompare(b.name)),
        unclaimed_projects: (data?.unclaimed_projects ?? []).filter((item) => item.id !== input.project_id),
      }));
    },
  });
}

export function useDeleteProject() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (projectId: string) => projectService.deleteProject(projectId),
    onSuccess: (_result, projectId) => {
      if (localStorage.getItem("storyProjectId") === projectId) localStorage.removeItem("storyProjectId");
      queryClient.removeQueries({ predicate: (query) => query.queryKey[1] === projectId });
      // 删除**要** refetch：旧版 `deleteStoryProject` 结尾调 `loadStoryProjects()`（app.js:6343）。
      void queryClient.invalidateQueries({ queryKey: projectKeys.list() });
    },
  });
}
```

创建 `ProjectGate.tsx` / `ProjectCreator.tsx` / `ProjectPanel.tsx` / `WorkspaceMain.tsx`。要点（**逐条都是既有断言或 `BI-` 行的对应物，不要自由发挥**）：

`ProjectGate.tsx`
- 根 `<section id="story-project-gate" aria-live="polite">`；未就绪时标题/描述/创建按钮各一份（**不出现第二个创建入口**）。
- 有项目时渲染 `<label htmlFor="story-project-gate-select">` + `<select id="story-project-gate-select" aria-label={t("story.open_project")}>`，选项 `name · id`，`onChange` → `onSelect(id)`。
- 未见项目（`unclaimed`）逐条渲染认领按钮，文案含 `project.id` 与 `t("story.unclaimed_project_action")`。
- 创建入口的唯一去处是 `onCreate()`（对应 `openStoryProjectCreator()`）。

`ProjectCreator.tsx`
- 根 `<form onSubmit>`，三个字段 id 必须是 `story-project-setup-id` / `-name` / `-description`；id 字段 `required` + `pattern="[A-Za-z0-9][A-Za-z0-9._-]{0,63}"`；认领模式 `readOnly`。
- 每个字段有 `<label for>`、`aria-label`、`placeholder` 取自 `story.*_hint`。
- 错误槽 `<div role="alert">`，只在校验失败时出现。
- 提交按钮文案：创建 → `story.create_open_project`；认领 → `story.claim_open_project`；取消 → `common.cancel`。
- 校验用 `validateProjectDraft`，但**创建与认领的校验范围不同**：`create` 校验 `project_id` 的 pattern + 名称非空；`claim` **只校验名称**——旧版 `claimStoryProject`（`app.js:2810-2816`）只看 `claimId && draft.name.trim()`，而且认领模式下 id 输入框是 `readonly`、被排除在约束校验之外，`pattern` 从来没生效过。若在认领模式套 pattern，目录名不是 `[A-Za-z0-9][A-Za-z0-9._-]{0,63}` 的隐式项目（例如中文目录名）就会**永远认领不了**，而 id 框只读、用户无法改正。失败走错误槽，不发请求。

`ProjectPanel.tsx`
- 根 `<div id="project-panel">`（**oracle 用它定位**：切换项目靠 `#project-panel select`）；它是「项目块」的对应物（旧版在 `#story-context-rail` 里，新版在侧栏面板区——**落位差异写进收口记录**，切换阶段再由计划 3/4 决定上下文抽屉的最终形态）。
- 切换下拉：`<select aria-label={t("story.open_project")}>`，选项文案 `name · id`，`onChange` → `useSwitchProject()`；**已就绪时也要渲染它**（否则没有可用的切换入口）。
- 名称/描述表单：提交走旧版 `saveStoryProject` 的同一请求——**`PUT /api/story/project`**（不是 `PATCH /api/story/projects/<id>`；旧版 `app.js:6296-6301` 是 `storyRequest('project', { method: 'PUT', body: JSON.stringify({ name, description }) })`，后端见 `backend/main.py:1261`）。实现时把该函数原文贴进报告作为依据。保存成功后**本地更新**（旧版 `app.js:6304` 是 `map`），不 invalidate。
- 删除按钮：`disabled` 当 `activeId === "default"`，`:title` 取 `story.default_project_protected`；点击 → 确认框（`askConfirm` 驱动 `ConfirmModal`）→ `useDeleteProject`；忙碌期文案 `common.loading`（旧版 `storyProjectDeleteBusy`）。
- 删除按钮：`disabled` 当 `activeId === "default"`，`:title` 取 `story.default_project_protected`；点击 → 确认框（Task 6 的 `ConfirmModal`；本任务先用 `askConfirm` 的 store 状态驱动一个最小确认框）→ `useDeleteProject`。
- 忙碌期文案走 `common.loading`（旧版 `storyProjectDeleteBusy`）。

`WorkspaceMain.tsx`
- 未就绪 → `<ProjectGate>`；已就绪且无打开文档 → 首页网格占位（Task 8 实现）；有打开文档 → `DocumentSurface`（Task 7）。
- **必须真正消费 `useNotesQuery(activeId)`**（哪怕只渲染一行「共 N 篇笔记」）：
  > 这不是装饰。项目切换在旧版会打出一串 `GET /api/notes?project_id=…`，正是本任务第一个 oracle 用例要比对的东西；如果 `useNotesQuery` 在本任务里没有任何调用方，新版在切换时**一个笔记请求都不会发**，那条用例就只能把 `GET /api/notes` 塞进未迁移清单——而它本来就在本切片范围内。**定义了查询却没人调用，是本切片最容易被漏掉的集成缺口**；Task 5 的 `useFolderTree` 与 Task 8 的首页会复用同一个 query，不会因此多打请求。
  ```tsx
  const { activeId } = useActiveProjectId();
  const ready = useProjectReady();
  const notes = useNotesQuery(activeId);
  // …未就绪 → <ProjectGate …/>；就绪 → 首页占位 + 一行 `共 {notes.data?.notes.length ?? 0} 篇笔记`
  ```

- [ ] **Step 9: 运行组件测试**

Run: `npm --prefix frontend run test:unit:app -- ProjectGate ProjectCreator project-state`
Expected: **9 passed**

- [ ] **Step 10: 写第一个 oracle spec**

创建 `frontend/browser-tests/oracle-workspace.spec.mjs`：

```js
// oracle 对照：工作区与文件树。
//
// 只在 next project 下运行（playwright.config.mjs 的 legacy testIgnore 排除了 oracle-*）。
//
// 汇合机制：在**同一个 spec** 里开第二个 browser context 取旧版一侧。理由是结构性的——
// 单条断言同时看到两条 trace，「两条空 trace + 空 diff 读成对齐通过」这种最坏失败模式
// 不可能发生。（另一个候选取「两条 trace 落盘再比」，需要额外路径约定与两级缺失防护，
// 且比较与录制分离，读起来更容易自证。）
import { expect, test } from "@playwright/test";
import {
  collapseStrictModeDuplicates,
  diffTracesOrdered,
  dropUnmigratedLegacyRequests,
  normalizeProjectId,
  recordRequestTrace,
} from "./helpers/request-trace.mjs";

const LEGACY_BASE_URL = "http://127.0.0.1:4173";
const NEXT_BASE_URL = "http://127.0.0.1:5174";

// 两侧各建一个测试项目：写操作互不污染（设计 §5.2）。因此两侧的 project_id 字面量必然
// 不同，比对前各侧只归一**自己**那个字面量（见 normalizeProjectId）。
const legacyProjectId = `oracle-workspace-legacy-${Date.now()}`;
const nextProjectId = `oracle-workspace-next-${Date.now()}`;
// 各侧的「另一个项目」：项目切换用例要先切走再切回，否则会命中「已经是它」的幂等短路。
const legacySwitchTargetId = `oracle-switch-legacy-${Date.now()}`;
const nextSwitchTargetId = `oracle-switch-next-${Date.now()}`;

/** 两侧共用的种子数据。路径与名称必须逐字相同，否则两侧 trace 必然不同。 */
const SEED = {
  folders: ["第一卷", "第一卷/第一幕"],
  notes: [
    { path: "第一卷/第一幕/开篇.md", content: "# 开篇\n\n正文。" },
    { path: "草稿.md", content: "草稿正文。" },
  ],
};

async function seed(request, projectId) {
  expect((await request.post("/api/story/projects", {
    data: { project_id: projectId, name: `oracle ${projectId}` },
  })).ok()).toBeTruthy();
  for (const path of SEED.folders) {
    expect((await request.post(`/api/folders?project_id=${encodeURIComponent(projectId)}`, {
      data: { path },
    })).ok()).toBeTruthy();
  }
  for (const note of SEED.notes) {
    expect((await request.post(
      `/api/notes/${encodeURIComponent(note.path)}?project_id=${encodeURIComponent(projectId)}`,
      { data: { content: note.content } },
    )).ok()).toBeTruthy();
  }
}

test.describe("oracle：工作区与文件树", () => {
  /** @type {import('@playwright/test').BrowserContext} */
  let legacyContext;
  let nextContext;
  /** @type {import('@playwright/test').Page} */
  let legacyPage;
  let nextPage;

  test.beforeAll(async ({ browser, request }) => {
    await seed(request, legacyProjectId);
    await seed(request, nextProjectId);
    // 切换目标只要存在即可（空项目，不种笔记）。
    for (const id of [legacySwitchTargetId, nextSwitchTargetId]) {
      expect((await request.post("/api/story/projects", {
        data: { project_id: id, name: `oracle switch ${id}` },
      })).ok()).toBeTruthy();
    }

    // 同一份后端：next 的 dev server 把 /api 代理到 4173，因此两侧数据同源。
    legacyContext = await browser.newContext({ baseURL: LEGACY_BASE_URL, locale: "zh-CN" });
    nextContext = await browser.newContext({ baseURL: NEXT_BASE_URL, locale: "zh-CN" });

    // **旧版一侧排除冻结的 react/ 迁移层**（2026-09-20 所有者裁定，见附录 C 第 4 条）：
    // `frontend/react/` 是设计 §5.1 判定为「归档删除」的上一轮迁移层，它由 160ms 全量快照
    // 轮询驱动自己的取数（`react/app/workspace-bridge.ts:187`），会在**任何**录制窗口里随机注入
    // `/api/notes`、`/api/projects`。abort 掉它，旧版一侧跑的就是「纯 Alpine 产品」——那才是
    // 本迁移要对齐的目标；脚本里点选的都是 Alpine 选择器，不受影响。
    await legacyContext.route("**/agent-react.js*", (route) => route.abort());

    // 两侧给**同一份**配置。三点都必须在两侧一致，否则对照测的是配置差异而不是行为差异：
    // - storyProjectId：指向各侧的种子项目（因此字面量不同，靠 normalizeProjectId 归一）；
    // - storyContextOpen=true：旧版的项目切换下拉在上下文抽屉里，不展开就点不到；
    // - 关掉语义高亮与语法蒙层：它们属计划 6，开着会让旧版多打一批 /api/story/semantics 请求
    //   （那属于「未迁移」清单要处理的东西，不如从配置源头去掉噪声）。
    const initScript = (id) => {
      localStorage.setItem("storyProjectId", id);
      localStorage.setItem("storyContextOpen", "true");
      localStorage.setItem("storyEntityHighlightEnabled", "false");
      localStorage.setItem("syntaxHighlightEnabled", "false");
    };
    await legacyContext.addInitScript(initScript, legacyProjectId);
    await nextContext.addInitScript(initScript, nextProjectId);

    // 认证：.env 默认 AUTHENTICATION_ENABLED=false（backend/main.py:186），本地无需 cookie。
    // 若跑在开着认证的变体上（`/login` 会先出现），把 legacy 侧拿到的 cookie 复制给 next 侧，
    // 避免 next 侧静默 401 而 legacy 侧正常——那会表现成「两侧请求不同」的假差异。
    legacyPage = await legacyContext.newPage();
    nextPage = await nextContext.newPage();
    await legacyPage.goto("/");
    const cookies = await legacyContext.cookies();
    if (cookies.length > 0) await nextContext.addCookies(cookies);
    await nextPage.goto("/app.html");
    await expect(legacyPage.locator("#sidebar-file-panel")).toBeVisible();
    await expect(nextPage.locator("[data-react-app='true']")).toBeVisible();
  });

  test.afterAll(async () => {
    await legacyContext?.close();
    await nextContext?.close();
  });

  /**
   * 两侧同时执行同一动作，返回归一化后的两条 trace 与 diff。
   *
   * @param {(page: import('@playwright/test').Page) => Promise<void>} action
   *   **必须在返回前等网络落定**（recordRequestTrace 的契约）：action resolve 的那一刻
   *   监听器就被摘掉，之后由 debounce/effect 触发的请求会被静默漏掉。
   * @param {string[]} notYetMigrated 旧版已存在、新版尚未迁移的请求（逐条具名）。
   */
  async function bothSides(action, notYetMigrated) {
    const [legacyTrace, nextTrace] = await Promise.all([
      recordRequestTrace(legacyPage, () => action(legacyPage)),
      recordRequestTrace(nextPage, () => action(nextPage)),
    ]);

    // 硬要求 ①：两侧都必须真的录到请求。空对空的假通过是本工具最坏的失败模式。
    expect(legacyTrace.length, "legacy 侧没有录到任何 /api 请求").toBeGreaterThan(0);
    expect(nextTrace.length, "next 侧没有录到任何 /api 请求").toBeGreaterThan(0);

    const legacyNormalized = normalizeProjectId(legacyTrace, legacyProjectId);
    const nextNormalized = normalizeProjectId(nextTrace, nextProjectId);

    const { trace: legacyComparable, matched } = dropUnmigratedLegacyRequests(
      legacyNormalized,
      notYetMigrated,
    );
    // 清单必须仍然命中：命中 0 次说明那条行为已经迁移完，清单该删了。
    for (const [pattern, count] of Object.entries(matched)) {
      expect(count, `未迁移清单里的「${pattern}」一次都没命中——清单已过期，请删除该条`).toBeGreaterThan(0);
    }

    const diff = diffTracesOrdered(legacyComparable, collapseStrictModeDuplicates(nextNormalized));
    expect(diff.onlyInNext, "新版发出了旧版没有的请求").toEqual([]);
    expect(diff.onlyInLegacy, "旧版有、新版没有的请求（不在未迁移清单内）").toEqual([]);
  }

  test("切换项目：门禁选择另一项目后按新 project_id 重新取数", async () => {
    // 未迁移清单（`{PROJECT}` 已在 normalizeProjectId 里替换好）：
    // - /api/story/state      —— 故事域，计划 3 关闭
    // - /api/tags             —— 标签面板，计划 4 关闭
    // - /api/shared-notes     —— 共享面板，计划 4 关闭
    // - /api/templates        —— 模板列表本计划 Task 6 的 TemplateModal 才会消费，Task 6 关闭
    // - POST /api/story/semantics/* —— 语义分析，计划 6 关闭
    // 首次运行的 diff 可能与上面不完全一致：逐条核对，**只**允许把「旧版有、新版按计划尚未
    // 迁移」的条目补进来，并且必须写明归属计划；新版多发的请求与已迁移行为的缺失一律修实现。
    // **`GET /api/notes` 不允许出现在这个清单里**——按新 project_id 重新取笔记正是本用例要
    // 证明的事（Task 3 的 WorkspaceMain 会消费 useNotesQuery，见 Task 3 Step 8）。
    const notYetMigrated = [
      "GET /api/story/state?project_id={PROJECT}",
      "GET /api/tags?project_id={PROJECT}",
      "GET /api/shared-notes?project_id={PROJECT}",
      "GET /api/templates?project_id={PROJECT}",
    ];

    await bothSides(async (page) => {
      const isLegacy = page === legacyPage;
      const ownId = isLegacy ? legacyProjectId : nextProjectId;
      // 先切到**另一个**项目再切回来，这样两侧都真的发生一次项目切换（而不是「已经是它了」
      // 的幂等短路——旧版 `openStoryProject` 对同一 id 有短路，新版也应该有）。
      const otherProject = isLegacy ? legacySwitchTargetId : nextSwitchTargetId;
      const openSelect = isLegacy ? "#story-context-rail select" : "#project-panel select";
      await page.selectOption(openSelect, otherProject);
      await page.waitForLoadState("networkidle");
      await page.selectOption(openSelect, ownId);
      // action 结束前等网络落定：recordRequestTrace 在 action resolve 的那一刻就摘监听器，
      // 之后由 debounce/effect 触发的请求会被静默漏掉（两侧都漏 = 「行为一致」的假阴性）。
      await page.waitForLoadState("networkidle");
    }, notYetMigrated);
  });
});
```

- [ ] **Step 11: 跑第一个 oracle spec**

Run: `rm -rf .playwright-data && npm --prefix frontend run build && npm --prefix frontend run test:browser:app -- oracle-workspace --project=next --reporter=line`
Expected: **1 passed**。若 `onlyInLegacy` 报出别的条目，**逐条按 §7 的停止条件分诊**（下一步）。

- [ ] **Step 12: 分诊并记录实际差异**

把首次运行的实际 diff 与最终清单**逐条**写进 `task-3-report.md`，格式：

| 差异条目 | 判定 | 依据 |
| --- | --- | --- |
| `GET /api/tags?project_id={PROJECT}` | 未迁移（计划 4） | 标签面板属计划 4；`app.js:7597 loadTags` |
| …（其余逐条） | | |

判定只允许两种：**未迁移**（写明归属计划与关闭判据）或**修实现**。**不允许**第三种「先加进清单让它绿」。若发现新版多发请求或已迁移行为缺失 → 按 §7 停止条件停下并请求决策。

- [ ] **Step 13: 全量门禁**

Run: `npm --prefix frontend run gate:app` → 退出码 0
Run: `npm --prefix frontend test` → **44 passed / 0 failed**
Run: `npm --prefix frontend run test:browser:app -- --project=next --reporter=line` → 全绿（15 + 新增）
Run: `npm --prefix frontend run test:browser:app -- --project=legacy --reporter=line` → **74 个用例**，失败数按 Task 10 的机制读取（本任务不改旧版，数字应仍在 74/0 附近）

- [ ] **Step 14: 提交**

```bash
git add frontend/src/features/workspace frontend/src/state/query-keys.ts frontend/src/services frontend/browser-tests frontend/playwright.config.mjs
git commit -m "feat(app): 项目作用域（列表/创建/切换/删除）与第一个 oracle 对照 spec"
```

---
### Task 4: 文件树 domain（搬运 + 纯函数化）

把 `app.js` 里的树、排序、查找、路径工具搬进 `src/domain/`。**只搬运不重构**：唯一被授权的改造是把「写 `this.X`」的副作用函数改成返回值（它就是双事实源的来源），以及把分裂在两处的排序比较器合并到一处。

**Files:**

- Create: `frontend/src/domain/sort.ts`
- Create: `frontend/src/domain/sort.test.ts`
- Create: `frontend/src/domain/folder-tree.ts`
- Create: `frontend/src/domain/folder-tree.test.ts`
- Create: `frontend/src/domain/note-lookup.ts`
- Create: `frontend/src/domain/note-lookup.test.ts`
- Create: `frontend/src/domain/path-utils.ts`
- Create: `frontend/src/domain/path-utils.test.ts`
- Create: `frontend/src/domain/system-notes.ts`
- Create: `frontend/src/domain/system-notes.test.ts`

**Interfaces:**

- Consumes: 无（纯领域层，不 import React / services）
- Produces：
  - `sort.ts`：`type SortMode`、`SORT_MODES: SortMode[]`、`SORT_ICONS: Record<SortMode, string>`、`getSortComparator(mode: SortMode): (a: Sortable, b: Sortable) => number`、`getFolderSortComparator(mode: SortMode): (a: Named, b: Named) => number`
  - `folder-tree.ts`：`type NoteSummary`、`type FolderNode`、`type FolderTree`、`ROOT_KEY`、`buildFolderTree(notes, folders, options): FolderTree`、`getFolderNode(tree, folderPath?): FolderNode | null`
  - `note-lookup.ts`：`type NoteLookupMaps`、`type MediaLookup`、`buildNoteLookupMaps(notes)`、`resolveWikiLink(maps, target)`、`wikiLinkExists(maps, target)`、`resolveMediaWikilink(maps, name)`
  - `path-utils.ts`：`folderFromPath`、`filenameFromPath`、`inferTypeFromPath`、`escapeHtmlAttr`、`inferredNewItemTargetFolder(state)`
  - `system-notes.ts`：`SYSTEM_NOTE_PATHS: Set<string>`、`isStorySystemNote(note): boolean`

**搬运纪律的三条具体含义**

1. **先写测试再改行为。** 每个模块的测试用例直接来自旧实现的语义（下面逐步给出），不是事后补的。
2. **只授权三处改造**：`buildFolderTree` 返回树而不是写 `this.folderTree`；`buildNoteLookupMaps` 返回两张表而不是写 `this._noteLookup`/`this._mediaLookup`；排序比较器从「方法读 `this.sortMode`」改成「参数收 `sortMode`」。其余逐行搬运。
3. **`children` 保留字符串键的对象 map，不改成数组。** `react/app/WorkspaceFilePanel.tsx` 用的是数组（`folders: FolderNode[]`），那是**偏离后的另一套实现**，不是搬运目标；旧版模板的「过滤 + 排序」表达式（`index.html:7366`）正是按 map 的 `Object.entries` 写的，改成数组会让排序/过滤语义悄悄换一套。

- [ ] **Step 1: 写 sort 的测试并实现**

创建 `frontend/src/domain/sort.test.ts`：

```ts
import { describe, expect, it } from "vitest";
import { SORT_ICONS, SORT_MODES, getFolderSortComparator, getSortComparator } from "./sort";

const notes = [
  { name: "b.md", modified: "2026-01-02T00:00:00Z", size: 20 },
  { name: "A.md", modified: "2026-03-01T00:00:00Z", size: 10 },
  { name: "c.md", modified: "2025-12-31T00:00:00Z", size: 30 },
];

describe("sort", () => {
  it("排序模式与图标表逐字来自旧版 app.js:7002-7010", () => {
    expect(SORT_MODES).toEqual(["a-z", "z-a", "newest", "oldest", "largest", "smallest"]);
    expect(SORT_ICONS).toEqual({
      "a-z": "A↓",
      "z-a": "Z↓",
      newest: "🕐↓",
      oldest: "🕐↑",
      largest: "📄↓",
      smallest: "📄↑",
    });
  });

  it("名称排序按小写比较（大小写不敏感）", () => {
    const sorted = [...notes].sort(getSortComparator("a-z"));
    expect(sorted.map((n) => n.name)).toEqual(["A.md", "b.md", "c.md"]);
    expect([...notes].sort(getSortComparator("z-a")).map((n) => n.name)).toEqual(["c.md", "b.md", "A.md"]);
  });

  it("时间与体积排序，且容忍缺失字段（旧版的 || '' 与 || 0 是承重的）", () => {
    expect([...notes].sort(getSortComparator("newest")).map((n) => n.name)).toEqual(["A.md", "b.md", "c.md"]);
    expect([...notes].sort(getSortComparator("oldest")).map((n) => n.name)).toEqual(["c.md", "b.md", "A.md"]);
    expect([...notes].sort(getSortComparator("largest")).map((n) => n.name)).toEqual(["c.md", "b.md", "A.md"]);
    // `|| 0` 必须被**顺序**断言钉住，`not.toThrow()` 钉不住它：去掉守卫得到的是 `NaN` 而非异常。
    // 而 **NaN 被排序当作相等 → 稳定排序保持原顺序**。因此「钉住」有一个硬条件：
    //   **输入顺序必须与期望顺序不同**，否则去掉守卫的结果与保留守卫完全相同 —— 断言恒真。
    const withMissing = [{ name: "x.md" }, { name: "y.md", size: 5 }]; // 输入 [缺, 有]
    expect([...withMissing].sort(getSortComparator("largest")).map((n) => n.name)).toEqual(["y.md", "x.md"]);

    // smallest **必须换一个输入顺序**：用上面那个 fixture 时，有守卫得到 ["x.md","y.md"]，
    // 去掉守卫则 NaN 视为相等、保持原序，也恰好是 ["x.md","y.md"] —— 断言恒真（复审实测出来的）。
    // largest 与 smallest 的期望顺序相反，所以不能共用一个 fixture：反转共用 fixture 只会把
    // 「恒真」从一个方向搬到另一个方向。
    const missingLast = [{ name: "y.md", size: 5 }, { name: "x.md" }]; // 输入 [有, 缺]
    expect([...missingLast].sort(getSortComparator("smallest")).map((n) => n.name)).toEqual(["x.md", "y.md"]);

    // `|| ''` 同样：缺 modified 时按空串参与字符串比较，不抛异常。
    expect(() => [...withMissing].sort(getSortComparator("newest"))).not.toThrow();
  });

  it("文件夹比较器只有 z-a 与默认两档（其余模式一律 A-Z）", () => {
    // **测试数据必须与运行环境的 locale 无关。** `localeCompare` 不带 locale 参数时按环境默认
    // 排序规则比较，中文名的顺序在 zh_CN 与 en-US/C 下**正好相反**（「第一卷」U+7B2C… 与「第二卷」），
    // 于是本机绿、CI（ubuntu-latest → en-US）红。改用拉丁字母，两种 locale 下结果一致。
    // **不要**给 `localeCompare` 传 locale 参数——那是第四处未经授权的行为改变。
    const folders = [{ name: "b" }, { name: "a" }];
    expect([...folders].sort(getFolderSortComparator("newest")).map((f) => f.name)).toEqual(["a", "b"]);
    expect([...folders].sort(getFolderSortComparator("z-a")).map((f) => f.name)).toEqual(["b", "a"]);
  });
});
```

创建 `frontend/src/domain/sort.ts`：

```ts
/** 搬运自 `app.js:7002-7010`（`sortModes` / `sortModeIcons`）与 `:7028-7053`（两个比较器）。 */
export type SortMode = "a-z" | "z-a" | "newest" | "oldest" | "largest" | "smallest";

export const SORT_MODES: SortMode[] = ["a-z", "z-a", "newest", "oldest", "largest", "smallest"];

export const SORT_ICONS: Record<SortMode, string> = {
  "a-z": "A↓",
  "z-a": "Z↓",
  newest: "🕐↓",
  oldest: "🕐↑",
  largest: "📄↓",
  smallest: "📄↑",
};

type Sortable = { name: string; modified?: string; size?: number };
type Named = { name: string };

/**
 * 笔记比较器。`|| ''` 与 `|| 0` 是承重的：`modified`/`size` 只出现在 `/api/notes` 返回的
 * 对象上，任何缺字段的条目（乐观插入的占位、媒体条目）都不能让排序抛异常。
 */
export function getSortComparator(mode: SortMode): (a: Sortable, b: Sortable) => number {
  switch (mode) {
    case "z-a":
      return (a, b) => b.name.toLowerCase().localeCompare(a.name.toLowerCase());
    case "newest":
      return (a, b) => (b.modified || "").localeCompare(a.modified || "");
    case "oldest":
      return (a, b) => (a.modified || "").localeCompare(b.modified || "");
    case "largest":
      return (a, b) => (b.size || 0) - (a.size || 0);
    case "smallest":
      return (a, b) => (a.size || 0) - (b.size || 0);
    case "a-z":
    default:
      return (a, b) => a.name.toLowerCase().localeCompare(b.name.toLowerCase());
  }
}

/**
 * 文件夹比较器：只有 `z-a` 与默认两档。
 *
 * 旧版同一个比较器在模板（`index.html:7366`）与 JS（`app.js:8572-8574`）各调一次，
 * 顶层与嵌套两层排序的代码位置是分裂的；这里合并到一处（见计划 §8 的有意偏离第 9 条）。
 */
export function getFolderSortComparator(mode: SortMode): (a: Named, b: Named) => number {
  if (mode === "z-a") return (a, b) => b.name.toLowerCase().localeCompare(a.name.toLowerCase());
  return (a, b) => a.name.toLowerCase().localeCompare(b.name.toLowerCase());
}
```

Run: `npm --prefix frontend run test:unit:app -- domain/sort`
Expected: **4 passed**

- [ ] **Step 2: 写 folder-tree 的测试并实现**

创建 `frontend/src/domain/folder-tree.test.ts`：

```ts
import { describe, expect, it } from "vitest";
import { ROOT_KEY, buildFolderTree, getFolderNode } from "./folder-tree";

const notes = [
  { path: "草稿.md", name: "草稿", type: "note" },
  { path: "第一卷/开篇.md", name: "开篇", type: "note", folder: "第一卷" },
  { path: "第一卷/第一幕/冲突.md", name: "冲突", type: "note", folder: "第一卷/第一幕" },
  // 隐藏目录**藏在第一卷下面**，这样「计数在剪枝之前」才可被钉住（顶层隐藏目录测不出来）
  { path: "第一卷/_secret/暗线.md", name: "暗线", type: "note", folder: "第一卷/_secret" },
  { path: "_attachments/图.png", name: "图", type: "image", folder: "_attachments" },
];

const folders = ["第一卷", "第一卷/第一幕", "第一卷/_secret", "_attachments", "空目录"];

describe("buildFolderTree", () => {
  it("空文件夹也在树里（后端返回 folders 就是为了让空目录可见）", () => {
    const tree = buildFolderTree(notes, folders, { sortMode: "a-z", hideUnderscoreFolders: false });
    expect(Object.keys(tree).sort()).toEqual(["_attachments", "空目录", "第一卷", "__root__"].sort());
    expect(tree["空目录"].notes).toEqual([]);
    expect(tree["空目录"].noteCount).toBe(0);
  });

  it("根目录笔记放在 __root__ 哨兵下，path 为空串", () => {
    const tree = buildFolderTree(notes, folders, { sortMode: "a-z", hideUnderscoreFolders: false });
    expect(tree[ROOT_KEY].path).toBe("");
    expect(tree[ROOT_KEY].notes.map((n) => n.path)).toEqual(["草稿.md"]);
  });

  it("noteCount 递归累计（含子目录），且**在过滤之前**算出来", () => {
    const tree = buildFolderTree(notes, folders, { sortMode: "a-z", hideUnderscoreFolders: true });
    // 第一卷 = 自己 1 篇（开篇）+ 第一幕 1 篇（冲突）+ **被剪掉的 _secret 里 1 篇** = 3。
    // 这条断言是「计数在剪枝之前」的**唯一**钉法：若改成先剪后算，这里会得到 2。
    expect(tree["第一卷"].noteCount).toBe(3);
    expect(tree["第一卷"].notes.length).toBe(1);
    expect(tree["第一卷"].children["_secret"]).toBeUndefined();
    expect(tree["第一卷"].children["第一幕"].noteCount).toBe(1);
    // 顶层隐藏目录同样被剪掉，但计数口径不变（旧版在渲染期过滤，计数来自未过滤的树）
    expect(tree["_attachments"]).toBeUndefined();
  });

  it("笔记按 sortMode 排进各自目录", () => {
    const inserted = [
      { path: "第一卷/b.md", name: "b", type: "note", folder: "第一卷" },
      { path: "第一卷/a.md", name: "a", type: "note", folder: "第一卷" },
    ];
    const tree = buildFolderTree(inserted, ["第一卷"], { sortMode: "z-a", hideUnderscoreFolders: false });
    expect(tree["第一卷"].notes.map((n) => n.name)).toEqual(["b", "a"]);
  });

  it("children 是字符串键的对象 map，不是数组（旧版模板的 Object.entries 依赖这个形状）", () => {
    const tree = buildFolderTree(notes, folders, { sortMode: "a-z", hideUnderscoreFolders: false });
    expect(Array.isArray(tree["第一卷"].children)).toBe(false);
    // 两侧都用无参 sort() 做**集合比较**（代码单元序，与 locale 无关）——逐位比较键顺序会把
    // `localeCompare` 的排序规则绑进断言，而那正是 CI 与本机不一致的来源。
    expect(Object.keys(tree["第一卷"].children).sort()).toEqual(["第一幕", "_secret"].sort());
  });
});

describe("getFolderNode", () => {
  const tree = buildFolderTree(notes, folders, { sortMode: "a-z", hideUnderscoreFolders: false });

  it("空路径返回根哨兵；不存在的路径返回 null", () => {
    expect(getFolderNode(tree, "")?.path).toBe("");
    expect(getFolderNode(tree, "第一卷/第一幕")?.name).toBe("第一幕");
    expect(getFolderNode(tree, "第一卷/不存在")).toBeNull();
  });
});
```

创建 `frontend/src/domain/folder-tree.ts`：

```ts
import { getSortComparator, type SortMode } from "./sort";

export type NoteSummary = {
  path: string;
  name: string;
  type: string;
  folder?: string;
  size?: number;
  modified?: string;
  tags?: string[];
};

export type FolderNode = {
  name: string;
  path: string;
  children: Record<string, FolderNode>;
  notes: NoteSummary[];
  noteCount: number;
};

export type FolderTree = Record<string, FolderNode>;

/** 根目录笔记的哨兵键：path 为空串（旧版 `app.js:8210`）。 */
export const ROOT_KEY = "__root__";

type BuildOptions = { sortMode: SortMode; hideUnderscoreFolders: boolean };

/**
 * 搬运自 `app.js:8196-8313`（原 `buildFolderTree`，写 `this.folderTree`）。
 *
 * **唯一被授权的改造**：返回值而不是写 `this.*`——「写 this 的副作用函数」正是双事实源的
 * 来源。其余语义逐条保留：
 * - 后端给的**空目录**也要进树（`folders` 参数存在的全部意义）；
 * - 根目录笔记进 `ROOT_KEY` 哨兵；
 * - `children` 保持字符串键的对象 map；
 * - `noteCount` 递归累计，且**在过滤之前**计算——旧版在渲染期过滤下划线目录，计数来自
 *   未过滤的树，隐藏目录里的笔记仍然计入父目录。这个口径要保住，否则首页的目录卡片会
 *   与旧版显示不同的数字；
 * - `hideUnderscoreFolders` 只剪枝，不改计数。
 */
export function buildFolderTree(
  notes: NoteSummary[],
  folders: string[],
  options: BuildOptions,
): FolderTree {
  const tree: FolderTree = {};

  for (const folderPath of folders) {
    const parts = folderPath.split("/");
    let current = tree;
    parts.forEach((part, index) => {
      const fullPath = parts.slice(0, index + 1).join("/");
      current[part] ??= { name: part, path: fullPath, children: {}, notes: [], noteCount: 0 };
      current = current[part].children;
    });
  }

  for (const note of notes) {
    if (!note.folder) {
      tree[ROOT_KEY] ??= { name: "", path: "", children: {}, notes: [], noteCount: 0 };
      tree[ROOT_KEY].notes.push(note);
      continue;
    }
    const parts = note.folder.split("/");
    let current = tree;
    for (let i = 0; i < parts.length; i += 1) {
      current[parts[i]] ??= {
        name: parts[i],
        path: parts.slice(0, i + 1).join("/"),
        children: {},
        notes: [],
        noteCount: 0,
      };
      if (i === parts.length - 1) current[parts[i]].notes.push(note);
      else current = current[parts[i]].children;
    }
  }

  const comparator = getSortComparator(options.sortMode);
  const sortNotes = (node: FolderNode) => {
    if (node.notes.length > 0) node.notes = [...node.notes].sort(comparator);
    Object.values(node.children).forEach(sortNotes);
  };
  if (tree[ROOT_KEY]) tree[ROOT_KEY].notes = [...tree[ROOT_KEY].notes].sort(comparator);
  Object.values(tree).forEach((node) => {
    if (node !== tree[ROOT_KEY]) sortNotes(node);
  });

  const calculateNoteCounts = (node: FolderNode): number => {
    const direct = node.notes.length;
    const children = Object.values(node.children);
    if (children.length === 0) {
      node.noteCount = direct;
      return direct;
    }
    const nested = children.reduce((total, child) => total + calculateNoteCounts(child), 0);
    node.noteCount = direct + nested;
    return node.noteCount;
  };
  Object.values(tree).forEach(calculateNoteCounts);

  return options.hideUnderscoreFolders ? pruneHiddenFolders(tree) : tree;
}

/** 剪掉名字以 `_` 开头的目录（`_attachments`、`_templates`），保留已算好的 noteCount。 */
function pruneHiddenFolders(tree: FolderTree): FolderTree {
  const prune = (nodes: Record<string, FolderNode>): Record<string, FolderNode> => {
    const out: Record<string, FolderNode> = {};
    for (const [key, node] of Object.entries(nodes)) {
      if (key !== ROOT_KEY && node.name.startsWith("_")) continue;
      out[key] = { ...node, children: prune(node.children) };
    }
    return out;
  };
  return prune(tree);
}

/** 搬运自 `app.js:902-924`（`getFolderNode`）。 */
export function getFolderNode(tree: FolderTree, folderPath = ""): FolderNode | null {
  if (!folderPath) {
    return tree[ROOT_KEY] ?? { name: "", path: "", children: {}, notes: [], noteCount: 0 };
  }
  const parts = folderPath.split("/").filter(Boolean);
  let level: Record<string, FolderNode> = tree;
  let node: FolderNode | null = null;
  for (const part of parts) {
    if (!level[part]) return null;
    node = level[part];
    level = node.children;
  }
  return node;
}
```

Run: `npm --prefix frontend run test:unit:app -- domain/folder-tree`
Expected: **6 passed**

- [ ] **Step 3: 写 note-lookup 的测试并实现**

创建 `frontend/src/domain/note-lookup.test.ts`：

```ts
import { describe, expect, it } from "vitest";
import { buildNoteLookupMaps, resolveMediaWikilink, resolveWikiLink, wikiLinkExists } from "./note-lookup";

const notes = [
  { path: "第一卷/开篇.md", name: "开篇", type: "note" },
  { path: "开篇.md", name: "开篇", type: "note" }, // 同名不同目录：先到先得
  { path: "图/封面.png", name: "封面", type: "image" },
];

describe("note-lookup", () => {
  const maps = buildNoteLookupMaps(notes);

  it("按路径、去 .md 的路径、名称、末段路径逐级解析（八级优先级的顺序是承重的）", () => {
    expect(resolveWikiLink(maps, "第一卷/开篇.md")).toBe("第一卷/开篇");
    expect(resolveWikiLink(maps, "第一卷/开篇")).toBe("第一卷/开篇");
    expect(resolveWikiLink(maps, "开篇.md")).toBe("开篇"); // 先到的根路径条目胜出
    expect(resolveWikiLink(maps, "开篇")).toBe("开篇");
    // `/开篇` 解析为 **null**，不是 `开篇`。旧版的 `byEndPath` 两级是**死代码**：
    // 键存的是 `/开篇`，而查询侧算的是 `'/' + targetLower` = `//开篇`，永不相等；
    // 并且任何能命中 byEndPath 的目标（裸名）必然已在 byName / byNameLower 两级被拦下。
    // 搬运纪律要求保留它们（只做被授权的改造），但断言必须写旧版的真实返回值。
    // 依据：按旧版源码逐字复算 + 实现者对 legacy 实跑确认（计划此处原先写成 `开篇`，是错的）。
    expect(resolveWikiLink(maps, "/开篇")).toBeNull();
    expect(resolveWikiLink(maps, "不存在")).toBeNull();
  });

  it("同名冲突先到先得（setFirst 语义）", () => {
    // 必须用**同名不同目录**的两条笔记：若换成现有的 `notes`，`开篇.md` 会在第 1 级
    // 由 byPath 直接命中，先到先得这条语义**从未被执行**——把 setFirst 改成 map.set
    // 该断言照样通过（恒真断言）。
    const colliding = [
      { path: "a/开篇.md", name: "开篇", type: "note" },
      { path: "b/开篇.md", name: "开篇", type: "note" },
    ];
    expect(resolveWikiLink(buildNoteLookupMaps(colliding), "开篇")).toBe("a/开篇");
    // 倒序输入 → 先到者变成 b 那条，断言随之反转，这才证明「先到先得」而非「总是某一条」
    expect(resolveWikiLink(buildNoteLookupMaps([...colliding].reverse()), "开篇")).toBe("b/开篇");
  });

  it("wikiLinkExists 只是非空判断", () => {
    expect(wikiLinkExists(maps, "开篇")).toBe(true);
    expect(wikiLinkExists(maps, "没有")).toBe(false);
  });

  it("媒体按「带扩展名的文件名（小写）」查，笔记条目不进媒体表", () => {
    expect(resolveMediaWikilink(maps, "封面.PNG")).toBe("图/封面.png");
    expect(resolveMediaWikilink(maps, "开篇.md")).toBeNull();
  });
});
```

创建 `frontend/src/domain/note-lookup.ts`：

```ts
import type { NoteSummary } from "./folder-tree";

export type NoteLookupMaps = {
  byPath: Map<string, string>;
  byPathLower: Map<string, string>;
  byName: Map<string, string>;
  byNameLower: Map<string, string>;
  byEndPath: Map<string, string>;
};

export type MediaLookup = Map<string, string>;

export type LookupMaps = { noteLookup: NoteLookupMaps; mediaLookup: MediaLookup };

const setFirst = (map: Map<string, string>, key: string, value: string) => {
  if (!map.has(key)) map.set(key, value);
};

/**
 * 搬运自 `app.js:7466-7520`。**唯一被授权的改造**：返回值而不是写 `this._noteLookup` /
 * `this._mediaLookup`。
 *
 * 口径说明（旧版数据字段的注释是错的，实现为准）：
 * - 值是笔记的 **URL 路径**（去掉 `.md`），不是 `true`；
 * - 键按「原样」与「小写」分别存进**不同的 Map**，不是统一小写的一张表；
 * - 冲突一律**先到先得**（与 `resolveWikiLink`、`handleInternalLink` 同一条规则）；
 * - 媒体键是**带扩展名**的文件名（小写），笔记键是**去掉 `.md`** 的名称。
 */
export function buildNoteLookupMaps(notes: NoteSummary[]): LookupMaps {
  const noteLookup: NoteLookupMaps = {
    byPath: new Map(),
    byPathLower: new Map(),
    byName: new Map(),
    byNameLower: new Map(),
    byEndPath: new Map(),
  };
  const mediaLookup: MediaLookup = new Map();

  for (const note of notes) {
    const path = note.path;
    const pathLower = path.toLowerCase();
    const name = note.name;
    const nameLower = name.toLowerCase();

    if (note.type !== "note") {
      const filenameWithExt = path.split("/").pop()?.toLowerCase() ?? "";
      setFirst(mediaLookup, filenameWithExt, path);
      continue;
    }

    const nameWithoutMd = name.replace(/\.md$/i, "");
    const nameWithoutMdLower = nameWithoutMd.toLowerCase();
    const urlPath = path.replace(/\.md$/i, "");

    setFirst(noteLookup.byPath, path, urlPath);
    setFirst(noteLookup.byPath, urlPath, urlPath);
    setFirst(noteLookup.byPathLower, pathLower, urlPath);
    setFirst(noteLookup.byPathLower, pathLower.replace(/\.md$/i, ""), urlPath);
    setFirst(noteLookup.byName, name, urlPath);
    setFirst(noteLookup.byName, nameWithoutMd, urlPath);
    setFirst(noteLookup.byNameLower, nameLower, urlPath);
    setFirst(noteLookup.byNameLower, nameWithoutMdLower, urlPath);
    setFirst(noteLookup.byEndPath, `/${nameWithoutMdLower}`, urlPath);
    setFirst(noteLookup.byEndPath, `/${nameLower}`, urlPath);
  }

  return { noteLookup, mediaLookup };
}

/** 搬运自 `app.js:7524-7539`。八级优先级的**顺序**是承重的，不要重排。 */
export function resolveWikiLink(maps: LookupMaps, linkTarget: string): string | null {
  const { noteLookup } = maps;
  const targetLower = linkTarget.toLowerCase();
  return (
    noteLookup.byPath.get(linkTarget) ??
    noteLookup.byPath.get(`${linkTarget}.md`) ??
    noteLookup.byPathLower.get(targetLower) ??
    noteLookup.byPathLower.get(`${targetLower}.md`) ??
    noteLookup.byName.get(linkTarget) ??
    noteLookup.byNameLower.get(targetLower) ??
    noteLookup.byEndPath.get(`/${targetLower}`) ??
    noteLookup.byEndPath.get(`/${targetLower}.md`) ??
    null
  );
}

/** 搬运自 `app.js:7542-7544`。 */
export function wikiLinkExists(maps: LookupMaps, linkTarget: string): boolean {
  return resolveWikiLink(maps, linkTarget) !== null;
}

/** 搬运自 `app.js:7548-7551`。 */
export function resolveMediaWikilink(maps: LookupMaps, mediaName: string): string | null {
  return maps.mediaLookup.get(mediaName.toLowerCase()) ?? null;
}
```

Run: `npm --prefix frontend run test:unit:app -- domain/note-lookup`
Expected: **4 passed**

- [ ] **Step 4: 写 path-utils 与 system-notes 的测试并实现**

创建 `frontend/src/domain/system-notes.test.ts`：

```ts
import { describe, expect, it } from "vitest";
import { SYSTEM_NOTE_PATHS, isStorySystemNote } from "./system-notes";

describe("system-notes", () => {
  it("四篇固定资料笔记", () => {
    expect([...SYSTEM_NOTE_PATHS].sort()).toEqual(["世界.md", "人物.md", "关系.md", "故事线.md"].sort());
  });

  it("三条件缺一不可：类型是 note、路径无层级、名称在集合内", () => {
    expect(isStorySystemNote({ path: "人物.md", name: "人物", type: "note" })).toBe(true);
    // 目录里的同名文件不算系统笔记
    expect(isStorySystemNote({ path: "附录/人物.md", name: "人物", type: "note" })).toBe(false);
    // 媒体不算
    expect(isStorySystemNote({ path: "人物.md", name: "人物", type: "image" })).toBe(false);
    expect(isStorySystemNote({ path: "草稿.md", name: "草稿", type: "note" })).toBe(false);
    expect(isStorySystemNote(null)).toBe(false);
  });
});
```

> **这里与 `react/app/WorkspaceFilePanel.tsx:26` 的口径不同（有意）**：React 版只做 `Set.has(path)`，丢了「类型必须是 note」与「路径必须在根」两个条件，是偏离后的实现；`app.js:8650-8653` 才是权威语义。

创建 `frontend/src/domain/system-notes.ts`：

```ts
import type { NoteSummary } from "./folder-tree";

/** 搬运自 `app.js:8646-8648`（`storySystemDocumentNames`）。 */
export const SYSTEM_NOTE_PATHS = new Set(["人物.md", "世界.md", "关系.md", "故事线.md"]);

/**
 * 搬运自 `app.js:8650-8653`。
 *
 * 三条件缺一不可，理由各自独立：类型过滤挡媒体（同名图片）、`includes('/')` 挡子目录里的
 * 同名文件、集合成员判定挡普通笔记。少任何一条都会把不该进「故事资料」分组的条目放进去。
 */
export function isStorySystemNote(note: NoteSummary | null | undefined): boolean {
  if (!note || note.type !== "note") return false;
  const path = String(note.path ?? "");
  return !path.includes("/") && SYSTEM_NOTE_PATHS.has(path);
}
```

创建 `frontend/src/domain/path-utils.test.ts`：

```ts
import { describe, expect, it } from "vitest";
import {
  escapeHtmlAttr,
  filenameFromPath,
  folderFromPath,
  inferTypeFromPath,
  inferredNewItemTargetFolder,
} from "./path-utils";

describe("path-utils", () => {
  it("目录名与文件名切分", () => {
    expect(folderFromPath("a/b/c.md")).toBe("a/b");
    expect(folderFromPath("c.md")).toBe("");
    expect(filenameFromPath("a/b/c.md")).toBe("c.md");
  });

  it("类型推断表与旧版一致，未知扩展名回落 note", () => {
    expect(inferTypeFromPath("a.md")).toBe("note");
    expect(inferTypeFromPath("无扩展名")).toBe("note");
    expect(inferTypeFromPath("图.PNG")).toBe("image");
    expect(inferTypeFromPath("音.mp3")).toBe("audio");
    expect(inferTypeFromPath("影.mp4")).toBe("video");
    expect(inferTypeFromPath("文.pdf")).toBe("document");
    expect(inferTypeFromPath("怪.xyz")).toBe("note");
  });

  it("HTML 属性转义覆盖五个字符，空值给空串", () => {
    expect(escapeHtmlAttr("<a href=\"x\">&'</a>")).toBe("&lt;a href=&quot;x&quot;&gt;&amp;&#39;&lt;/a&gt;");
    expect(escapeHtmlAttr("")).toBe("");
  });

  it("新条目落点：显式目录 > 当前文档所在目录 > 首页当前目录；空串是有意义的哨兵", () => {
    expect(inferredNewItemTargetFolder({ dropdownTargetFolder: "第一卷", currentNote: "a/b.md", selectedHomepageFolder: "x" })).toBe("第一卷");
    expect(inferredNewItemTargetFolder({ dropdownTargetFolder: "", currentNote: "a/b.md", selectedHomepageFolder: "x" })).toBe("");
    expect(inferredNewItemTargetFolder({ dropdownTargetFolder: null, currentNote: "a/b.md", selectedHomepageFolder: "x" })).toBe("a");
    expect(inferredNewItemTargetFolder({ dropdownTargetFolder: null, currentNote: "", selectedHomepageFolder: "x" })).toBe("x");
    expect(inferredNewItemTargetFolder({ dropdownTargetFolder: null, currentNote: "", selectedHomepageFolder: "" })).toBe("");
  });
});
```

创建 `frontend/src/domain/path-utils.ts`：

```ts
/** 搬运自 `app.js:8327-8345`、`:8423-8431`、`:11058-11069`。 */

export function folderFromPath(path: string): string {
  const index = path.lastIndexOf("/");
  return index === -1 ? "" : path.substring(0, index);
}

export function filenameFromPath(path: string): string {
  return path.split("/").pop() ?? path;
}

export type MediaType = "note" | "image" | "audio" | "video" | "document";

/** `drawing` 是合法**条目类型**但不是可从路径推断出来的类型（它是 PNG，推断为 image）。 */
export function inferTypeFromPath(path: string): MediaType {
  const match = /\.([^./]+)$/.exec(path);
  const ext = match ? match[1].toLowerCase() : "";
  if (ext === "md" || ext === "") return "note";
  if (["png", "jpg", "jpeg", "gif", "svg", "webp"].includes(ext)) return "image";
  if (["mp3", "wav", "ogg", "m4a", "flac"].includes(ext)) return "audio";
  if (["mp4", "webm", "mov", "avi"].includes(ext)) return "video";
  if (ext === "pdf") return "document";
  return "note";
}

/**
 * 保留用途：它是本仓**唯一**的 HTML 转义口径。
 *
 * React 里不需要它——本切片的树不再拼 HTML 字符串。保留在 domain 里的理由：`data-*`、
 * `title`、`aria-label` 这些属性的历史转义口径由它定义（BC-0113 的验收涉及这些属性），
 * 而计划 6 的 Markdown/preview 仍需要一处权威转义函数。**它在本切片没有运行期使用者，
 * 只有单测**；若评审认为这属于死代码，请连同本节一起修订，不要在实现里静默删掉。
 */
export function escapeHtmlAttr(value: string | null | undefined): string {
  if (!value) return "";
  return value
    .replace(/&/g, "&amp;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

/**
 * 搬运自 `app.js:11058-11069`。
 *
 * `dropdownTargetFolder` 的三态是**有意义**的：`undefined`=没有显式上下文、`''`=项目根、
 * 其它=目录路径。因此判定必须用 `!== null && !== undefined`，不能写成 falsy 判定——
 * 那会把「在根目录新建」变成「在别处新建」。
 */
export function inferredNewItemTargetFolder(state: {
  dropdownTargetFolder: string | null | undefined;
  currentNote: string;
  selectedHomepageFolder: string;
}): string {
  if (state.dropdownTargetFolder !== null && state.dropdownTargetFolder !== undefined) {
    return state.dropdownTargetFolder;
  }
  // 打开中的文档是最强上下文：全局 + 新建应当继续在当前章节旁边建，即使它是从树或搜索打开的。
  if (state.currentNote) return folderFromPath(state.currentNote);
  return state.selectedHomepageFolder || "";
}
```

Run: `npm --prefix frontend run test:unit:app -- domain`
Expected: **全部通过**（sort 4 + folder-tree 6 + note-lookup 4 + system-notes 2 + path-utils 4）

- [ ] **Step 5: 搬运清单核对（防漏搬）**

逐条核对下表，任何一条没搬或语义被改，必须在报告里写明原因：

| 旧版 | 目标 | 备注 |
| --- | --- | --- |
| `buildFolderTree` `app.js:8196-8313` | `folder-tree.ts` | 副作用剥离 |
| `getFolderNode` `app.js:902-924` | `folder-tree.ts` | 纯函数 |
| `getSortComparator` `:7028-7044` | `sort.ts` | 参数化 sortMode |
| `getFolderSortComparator` `:7047-7053` | `sort.ts` | 与上一处合并 |
| `sortModes`/`sortModeIcons` `:7002-7010` | `sort.ts` | 逐字 |
| `buildNoteLookupMaps` `:7466-7520` | `note-lookup.ts` | 副作用剥离 |
| `resolveWikiLink` `:7524-7539` | `note-lookup.ts` | 八级优先级 |
| `wikiLinkExists` `:7542-7544` | `note-lookup.ts` | |
| `resolveMediaWikilink` `:7548-7551` | `note-lookup.ts` | |
| `_folderFromPath` `:8327-8330` | `path-utils.ts` | |
| `_filenameFromPath` `:8332-8334` | `path-utils.ts` | |
| `_inferTypeFromPath` `:8336-8345` | `path-utils.ts` | |
| `escapeHtmlAttr` `:8423-8431` | `path-utils.ts` | 无运行期使用者，见上 |
| `inferredNewItemTargetFolder` `:11058-11069` | `path-utils.ts` | 三态语义 |
| `storySystemDocumentNames`/`isStorySystemNote` `:8646-8653` | `system-notes.ts` | 三条件版 |
| `renderFolderRecursive`/`renderNoteItem`/`renderRootItems` `:8490-8672` | **不搬** | `x-html` 专用；只搬它们派生的数据（如下表），HTML 由 Task 5 的组件重写 |

`render*` 派生的数据与它们的去向（Task 5 逐一落实）：

| 派生量 | 旧版来源 | 新版去向 |
| --- | --- | --- |
| `isExpanded` | `expandedFolders.has(folder.path)` | `ui-store.expandedFolders` |
| `isCurrent`（笔记/媒体） | `currentNote`/`currentMedia` 比较 | document-session（Task 7） |
| `isShared` | `isNoteShared(path)` | 共享面板属计划 4；本切片不渲染共享图标（登记的延迟项） |
| `noteCount` | `folder.noteCount` | `buildFolderTree` |
| `data-path` / `data-name` / `data-type` | 行与按钮 | Task 5 的 `TreeRow` |
| 空目录的「(空)」标记 | `folder.notes.length === 0 && 无子目录` | Task 5 |
| `data-story-files-group="system"/"user"` | `renderRootItems` | Task 5 |

- [ ] **Step 6: 提交**

```bash
git add frontend/src/domain
git commit -m "feat(app): 搬运文件树领域逻辑（树、排序、查找、路径、系统笔记）并配单测"
```

---

### Task 5: 文件树 UI（FilePanel / FileTree / TreeRow / FavoritesSection）

把 domain 层的树渲染成 React 组件，并复刻文件面板的全部可观察契约（id、class、role、可访问名）。

**Files:**

- Modify: `frontend/src/features/workspace/FilePanel.tsx`（把 Task 2 的最小骨架填成真面板）
- Create: `frontend/src/features/workspace/FileTree.tsx`
- Create: `frontend/src/features/workspace/TreeRow.tsx`
- Create: `frontend/src/features/workspace/FavoritesSection.tsx`
- Create: `frontend/src/features/workspace/useFolderTree.ts`
- Create: `frontend/src/features/workspace/FilePanel.test.tsx`
- Create: `frontend/src/features/workspace/FileTree.test.tsx`
- Create: `frontend/src/features/workspace/useFolderTree.test.ts`
- Modify: `frontend/src/features/workspace/WorkspaceMain.tsx`（接上 `FilePanel` 的数据来源）

**Interfaces:**

- Consumes: Task 4 全部 domain 函数、Task 3 的 `useNotesQuery` / `projectKeys`、Task 1 的 `useUiStore` / `t()`
- Produces：`FilePanel`（无 props，自己取活动项目）、`FileTree({ tree, handlers })`、`TreeRow`、`FavoritesSection`、`useFolderTree(projectId, options)`（返回 `{ query, tree, notes, folders, projectRoot, isLoading, isError }`）；`selectFolderTree` 与 `resetFolderTreeCacheForTests` 供测试与首页共用

- [ ] **Step 1: 写 useFolderTree 的测试**

创建 `frontend/src/features/workspace/useFolderTree.test.ts`：

```ts
import { describe, expect, it } from "vitest";
import { selectFolderTree } from "./useFolderTree";

const notes = [
  { path: "第一卷/开篇.md", name: "开篇", type: "note", folder: "第一卷" },
  { path: "草稿.md", name: "草稿", type: "note" },
];
const folders = ["第一卷", "_attachments"];

describe("selectFolderTree", () => {
  it("同一份输入与选项返回同一引用（派生数据必须按引用缓存，不按渲染计算）", () => {
    const a = selectFolderTree(notes, folders, { sortMode: "a-z", hideUnderscoreFolders: false });
    const b = selectFolderTree(notes, folders, { sortMode: "a-z", hideUnderscoreFolders: false });
    expect(a).toBe(b);
  });

  it("输入或选项变化会重建", () => {
    const a = selectFolderTree(notes, folders, { sortMode: "a-z", hideUnderscoreFolders: false });
    expect(selectFolderTree(notes, folders, { sortMode: "z-a", hideUnderscoreFolders: false })).not.toBe(a);
    expect(selectFolderTree(notes, folders, { sortMode: "a-z", hideUnderscoreFolders: true })).not.toBe(a);
    expect(selectFolderTree([...notes], folders, { sortMode: "a-z", hideUnderscoreFolders: false })).not.toBe(a);
  });
});
```

- [ ] **Step 2: 实现 useFolderTree**

创建 `frontend/src/features/workspace/useFolderTree.ts`：

```ts
import { buildFolderTree, type FolderTree, type NoteSummary } from "@app/domain/folder-tree";
import type { SortMode } from "@app/domain/sort";
import { useMemo } from "react";
import { useNotesQuery } from "./hooks";

type Options = { sortMode: SortMode; hideUnderscoreFolders: boolean };

let cacheKey: { notes: unknown; folders: unknown; sortMode: SortMode; hide: boolean } | null = null;
let cacheValue: FolderTree | null = null;

/**
 * 派生数据缓存：按**源数据引用 + 选项**缓存（设计 §8.3）。
 *
 * 不按渲染计算，也不做「每次调用都重建」——旧版 `_homepageCache` 与每秒重建整棵树
 * 正是「整棵树按显示刷新率重渲染」的成因。这里用引用相等做键：同一份 notes/folders
 * 数组引用 + 同一组选项 → 同一个树对象。
 *
 * 实现是**单条**缓存（不是无界 Map）：同一时刻只有一个活动项目、一棵树，因此单条足够，
 * 且不会随项目切换无限增长。测试之间用 `resetFolderTreeCacheForTests()` 清空，避免串味。
 */
export function resetFolderTreeCacheForTests(): void {
  cacheKey = null;
  cacheValue = null;
}

export function selectFolderTree(notes: NoteSummary[], folders: string[], options: Options): FolderTree {
  if (
    cacheValue
    && cacheKey
    && cacheKey.notes === notes
    && cacheKey.folders === folders
    && cacheKey.sortMode === options.sortMode
    && cacheKey.hide === options.hideUnderscoreFolders
  ) {
    return cacheValue;
  }
  cacheValue = buildFolderTree(notes, folders, {
    sortMode: options.sortMode,
    hideUnderscoreFolders: options.hideUnderscoreFolders,
  });
  cacheKey = {
    notes,
    folders,
    sortMode: options.sortMode,
    hide: options.hideUnderscoreFolders,
  };
  return cacheValue;
}

/**
 * 文件树的数据来源：**文件树与首页网格共用同一个 query**（`['notes', projectId]`），
 * 否则两处会各自取一份数据、在时间上分叉。
 *
 * `保留 800ms 延迟遮罩` 的语义由「有数据前显示骨架」承担：旧版是延迟 800ms 才显示遮罩，
 * 目的只是避免快取数时的闪烁；React 侧用「首次加载中显示骨架」达到同一效果，且不引入定时器。
 */
export function useFolderTree(projectId: string, options: Options) {
  // 复用 Task 3 的查询，**不另开一个 useQuery**：文件树与首页网格必须共用同一个 query，
  // 否则两处各取一份数据、在时间上分叉（设计 §9 的「文件树与首页网格数据不同源」）。
  const query = useNotesQuery(projectId);
  const notes = useMemo(() => query.data?.notes ?? [], [query.data]);
  const folders = useMemo(() => query.data?.folders ?? [], [query.data]);
  const tree = selectFolderTree(notes, folders, options);
  return {
    query,
    notes,
    folders,
    tree,
    projectRoot: query.data?.project_root ?? null,
    isLoading: query.isPending,
    isError: query.isError,
  };
}
```

- [ ] **Step 3: 写 FileTree / FilePanel 的测试**

创建 `frontend/src/features/workspace/FileTree.test.tsx`：

```tsx
import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import FileTree from "./FileTree";
import { buildFolderTree } from "@app/domain/folder-tree";
import { installSentinelDictionary, sentinel } from "@app/i18n/test-helpers";
import { useUiStore } from "@app/state/ui-store";

const KEYS = [
  "sidebar.new_note_in_folder", "sidebar.rename_folder_for", "sidebar.delete_folder_for",
  "sidebar.delete_file_for", "sidebar.new_note", "sidebar.rename_folder", "sidebar.delete_folder",
  "sidebar.folder_name", "sidebar.story_files", "sidebar.user_files", "folders.empty",
  "toolbar.delete_note", "folders.cannot_move_into_self", "move.failed_note",
];

const notes = [
  { path: "第一卷/第一幕/开篇.md", name: "开篇", type: "note", folder: "第一卷/第一幕" },
  { path: "第一卷/第二幕.md", name: "第二幕", type: "note", folder: "第一卷" },
  { path: "人物.md", name: "人物", type: "note" },
  { path: "草稿.md", name: "草稿", type: "note" },
];
const folders = ["第一卷", "第一卷/第一幕"];

function renderTree() {
  const tree = buildFolderTree(notes, folders, { sortMode: "a-z", hideUnderscoreFolders: false });
  const handlers = {
    onOpenNote: vi.fn(),
    onToggleFolder: vi.fn(),
    onRequestNewNote: vi.fn(),
    onRequestRenameFolder: vi.fn(),
    onRequestDeleteFolder: vi.fn(),
    onRequestDeleteNote: vi.fn(),
  };
  render(<FileTree tree={tree} handlers={handlers} />);
  return handlers;
}

describe("FileTree", () => {
  beforeEach(() => {
    useUiStore.getState().resetForTests();
    installSentinelDictionary(KEYS);
  });

  it("树暴露 role=tree，行带 data-path/data-name/data-type", () => {
    const { container } = renderTree();
    const tree = container.querySelector("[role='tree']");
    expect(tree).toBeTruthy();
    const folder = container.querySelector(".folder-item[data-path='第一卷']");
    expect(folder?.getAttribute("data-name")).toBe("第一卷");
    const note = container.querySelector(".note-item[data-path='草稿.md']");
    expect(note?.getAttribute("data-type")).toBe("note");
  });

  it("文件夹按钮的可访问名是「展开文件夹 <名字>」，笔记按钮是笔记名", () => {
    renderTree();
    expect(screen.getByRole("button", { name: "展开文件夹 第一卷" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "草稿" })).toBeTruthy();
  });

  it("折叠时子项不渲染；展开后出现（展开态来自 ui-store）", () => {
    renderTree();
    expect(screen.queryByText("第二幕")).toBeNull();
    useUiStore.setState({ expandedFolders: new Set(["第一卷", "第一卷/第一幕"]) });
    renderTree();
    expect(screen.getAllByText("第二幕").length).toBeGreaterThan(0);
  });

  it("点笔记调用 onOpenNote(path)，点文件夹切换展开", () => {
    const handlers = renderTree();
    fireEvent.click(screen.getByRole("button", { name: "草稿" }));
    expect(handlers.onOpenNote).toHaveBeenCalledWith("草稿.md");
    fireEvent.click(screen.getByRole("button", { name: "展开文件夹 第一卷" }));
    expect(handlers.onToggleFolder).toHaveBeenCalledWith("第一卷");
  });

  it("根目录按故事资料/用户文件分组，分组属性是 data-story-files-group", () => {
    const { container } = renderTree();
    const system = container.querySelector("[data-story-files-group='system']");
    const user = container.querySelector("[data-story-files-group='user']");
    expect(system?.textContent).toContain("人物");
    expect(system?.textContent).not.toContain("草稿");
    expect(user?.querySelector(".note-item[data-path='草稿.md']")).toBeTruthy();
  });

  it("装饰性元素对辅助技术隐藏，hover 按钮的可访问名来自 t()", () => {
    const { container } = renderTree();
    // 文件夹行的展开箭头是装饰：aria-hidden="true"（test_story_ui.py:667 的同一条验收）
    expect(container.querySelector(".folder-item[data-path='第一卷'] span[aria-hidden='true']")).toBeTruthy();
    const deleteButton = container.querySelector(".note-item[data-path='草稿.md'] .note-delete-btn");
    expect(deleteButton?.getAttribute("aria-label")).toBe(sentinel("sidebar.delete_file_for"));
  });

  it("空目录显示「(空)」标记", () => {
    const tree = buildFolderTree([], ["空目录"], { sortMode: "a-z", hideUnderscoreFolders: false });
    render(<FileTree tree={tree} handlers={{} as never} />);
    // 顶层空目录在未折叠时不渲染内部标记，展开后才可见——因此先展开
    useUiStore.setState({ expandedFolders: new Set(["空目录"]) });
    render(<FileTree tree={tree} handlers={{} as never} />);
    expect(screen.getAllByText(new RegExp(sentinel("folders.empty"))).length).toBeGreaterThan(0);
  });
});
```

创建 `frontend/src/features/workspace/FilePanel.test.tsx`：

```tsx
import { fireEvent, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it } from "vitest";
import FilePanel from "./FilePanel";
import { installSentinelDictionary, sentinel } from "@app/i18n/test-helpers";
import { useUiStore } from "@app/state/ui-store";

const KEYS = [
  "sidebar.files", "sidebar.new_button", "sidebar.loading_notes", "sidebar.no_notes_yet",
  "sidebar.create_first", "sidebar.drag_hint", "sidebar.root_folder", "sidebar.expand_all",
  "sidebar.collapse_all", "sidebar.story_files", "sidebar.user_files", "sidebar.folder_name",
  "sidebar.new_note_in_folder", "sidebar.rename_folder_for", "sidebar.delete_folder_for",
  "sidebar.delete_file_for", "toolbar.delete_note", "folders.empty",
];

function renderPanel(ui: React.ReactNode) {
  return render(<QueryClientProvider client={new QueryClient()}>{ui}</QueryClientProvider>);
}

describe("FilePanel", () => {
  beforeEach(() => {
    useUiStore.getState().resetForTests();
    installSentinelDictionary(KEYS);
  });

  it("面板与头部的 class/id 是既有断言依赖的形态", () => {
    const { container } = renderPanel(<FilePanel />);
    expect(container.querySelector("#sidebar-file-panel")?.className).toContain("sidebar-file-panel");
    expect(container.querySelector("#sidebar-files-header")?.className).toContain("sidebar-files-header");
    expect(container.querySelector("#sidebar-project-tree")?.className).toContain("sidebar-project-tree");
    expect(container.querySelector("#sidebar-project-root")?.className).toContain("sidebar-project-root");
    expect(container.querySelector("#sidebar-tree-toolbar")?.className).toContain("sidebar-tree-toolbar");
    // 恰好 1 个 actions 容器、恰好 3 个动作按钮
    expect(container.querySelectorAll("#sidebar-tree-toolbar .sidebar-tree-toolbar-actions")).toHaveLength(1);
    expect(container.querySelectorAll("#sidebar-tree-toolbar .sidebar-tree-toolbar-action")).toHaveLength(3);
    expect(container.querySelector("#sidebar-drag-zone")?.className).toContain("sidebar-drag-zone");
  });

  it("工具条的三个动作分别是排序、全展开、全折叠，可访问名来自 t()", () => {
    renderPanel(<FilePanel />);
    expect(screen.getByRole("button", { name: sentinel("sidebar.expand_all") })).toBeTruthy();
    expect(screen.getByRole("button", { name: sentinel("sidebar.collapse_all") })).toBeTruthy();
    // 排序按钮的 title/aria-label 由 sortMode 决定：t('sidebar.sort_' + sortMode)
    expect(screen.getByRole("button", { name: sentinel("sidebar.sort_a-z") })).toBeTruthy();
  });

  it("点排序按钮循环到下一档并写 localStorage", () => {
    renderPanel(<FilePanel />);
    fireEvent.click(screen.getByRole("button", { name: sentinel("sidebar.sort_a-z") }));
    expect(useUiStore.getState().sortMode).toBe("z-a");
    expect(localStorage.getItem("sortMode")).toBe("z-a");
  });

  it("拖拽根区在拖拽中显示「项目根目录」，否则显示提示文案", () => {
    const { container } = renderPanel(<FilePanel />);
    const zone = container.querySelector("#sidebar-drag-zone")!;
    expect(zone.textContent).toContain(sentinel("sidebar.drag_hint"));
    useUiStore.setState({ draggedItem: { path: "草稿.md", kind: "note" } });
    renderPanel(<FilePanel />);
    expect(container.querySelector("#sidebar-drag-zone")!.textContent).toContain(sentinel("sidebar.root_folder"));
  });
});
```

- [ ] **Step 4: 实现四个组件**

实现要点（**每一条都对应一个 `BI-` 行或既有断言，照做，不要自由发挥**）：

`FilePanel.tsx`
- 根 `<div id="sidebar-file-panel" className="sidebar-file-panel flex h-full flex-col">`。
- 头部 `<div id="sidebar-files-header" className="sidebar-files-header ...">`：`<span>{t("sidebar.files")}</span>` + 新建按钮 `#global-new-button`（class 含 `sidebar-new-button`），按钮 `aria-haspopup="menu"` + `aria-expanded={newDropdownOpen}` + `aria-label={t("sidebar.new_button")}`，点击 → `setNewDropdownOpen(true, newDropdownAction)` 并把 `dropdownTargetFolder` 设为 `null`。
- 树容器 `<div id="sidebar-project-tree" className="sidebar-project-tree flex-1 overflow-y-auto">`。
- **未就绪**（`!ready`）→ **只渲染面板自己的状态卡**：`role="status"` + `t("story.project_required")` + `t("story.project_entry_description")` + 一个创建入口（`t("story.create_open_project")`）。
  - **不要复用 `<ProjectGate/>`**：它的根是 `#story-project-gate`、内部还有 `#story-project-gate-select`，而它同时挂在主内容区 → 会**重复两个 id**、两个 `aria-live="polite"` 区域与第二个创建入口。旧版侧栏那张卡**没有 id**（`index.html:7235-7241` 就是 `role="status"`）。
  - **工具条、拖拽区、项目根块在未就绪时必须不渲染**：旧版把整块挂在 `x-show="storyProjectReady()"` + `x-show="projectRoot"` 之下（`index.html:7243-7244`，BI-0778）。当前实现让它们一直可见，等于给一个不存在的项目提供展开/折叠/排序/拖拽控件，还露出空的 `#project-root-label`。
  - **这会让 brief 里那几条测试变红，且那是对的**：它们当初是照着「工具条始终可见」写的。改后的测试要**断言缺席**（未就绪时 `#sidebar-tree-toolbar`、`#sidebar-drag-zone`、`#sidebar-project-root` 都不存在），这比原来的断言更强，不是放宽。
- 就绪 → 项目根块（`#sidebar-project-root` + `#project-root-label`，标签文案三级回退 `storyProject?.name || projectRoot?.id || storyProjectId`，`aria-expanded={projectRootExpanded}`，右侧「+」按钮 `aria-label={t("sidebar.new_note")}`）。
- 收藏区（`FavoritesSection`）、工具条（`#sidebar-tree-toolbar`，含 `.sidebar-tree-toolbar-actions` 一个容器 + 三个 `.sidebar-tree-toolbar-action` 按钮：排序（图标用 `SORT_ICONS[sortMode]` 的**文字**，那是旧版的可观察内容，别换成图标）、全展开、全折叠（后两个用 `@app/design/icons` 的 `Expand`/`Collapse`，`aria-hidden`）、根拖拽区（`#sidebar-drag-zone`）。
- 加载中且无数据 → `aria-busy="true"` + 骨架行（**不用定时器**，只按 `isLoading && notes.length === 0`）；无数据且非加载中 → 空态文案 `sidebar.no_notes_yet` + `sidebar.create_first`。

`FileTree.tsx`
- 根 `<div role="tree" aria-label={t("sidebar.folders_and_notes")}>`。
  **`sidebar.folder_name` 这个 key 不存在**（只有 `folders.folder_name` = "文件夹名称"）；`t()` 缺 key 时返回 key 本身，于是树的**可访问名会变成字面量 `sidebar.folder_name`**——而 jsdom 不校验名字来源，单测里完全看不见。`sidebar.folders_and_notes`（"项目文档" / "Project documents"）是语义与存在性都合适的那个。**加一条断言钉住名字来自 t()**，别让这类泄漏再回来。
- 顶层目录用 `folderTree` 的 `Object.entries` 过滤 `ROOT_KEY` 后按 `getFolderSortComparator(sortMode)` 排序（**排序已在 domain 完成，渲染只按既有顺序遍历**，不要在这里再排一次）。
- 根层笔记分 `system` / `user` 两组渲染，`<section data-story-files-group="system" aria-label={t("sidebar.story_files")}>`（`user` 用 `sidebar.user_files`），空组不渲染。

`TreeRow.tsx`
- 文件夹行：`.folder-item`（**同时**带 `data-path`/`data-name`）、`draggable`、`onDragStart` 写 MIME、`onDragOver/Enter/Leave/Drop` 驱动 `dragOverFolder` 与 `drag-item-over` 高亮、展开箭头 `aria-hidden="true"`（图标 `NavArrowRight`，展开时 `rotate-90`）、主按钮可访问名 `展开文件夹 ${name}`（`t("sidebar.folder_name")` 拼接，见下）、hover 按钮三个（`PagePlus` / `EditPencil` / `Trash`，均 `aria-hidden`，`aria-label` 分别取 `sidebar.new_note_in_folder`、`sidebar.rename_folder_for`、`sidebar.delete_folder_for`，`:title` 取 `sidebar.new_note`、`sidebar.rename_folder`、`sidebar.delete_folder`）、空目录在展开后显示 `(${t("folders.empty")})`。
- 笔记行：`.note-item`（`data-path`/`data-name`/`data-type`）、`draggable`、`onDragStart`、**显式 `aria-label={note.name}`**、行首图标 `mediaIconFor(note.type)`（`aria-hidden`，对应旧版 `getMediaIcon`）、删除按钮 `.note-delete-btn`（`Trash`，`aria-hidden`，`aria-label` = `sidebar.delete_file_for`，`title` 按类型取 `toolbar.delete_note` / `toolbar.delete_image` / `toolbar.delete_drawing`）。
  **为什么必须显式写 `aria-label`（一条只在真实浏览器里成立的规则）**：行内嵌了带 `aria-label` 的删除按钮，浏览器按内容推导行名时会**把后代控件的 aria-label 也算进去** → 行的可访问名变成 `草稿 删除文件：草稿`，而不是 `草稿`。于是冻结的写法 `getByRole("button", { name: "草稿" })` 会同时命中行与删除按钮（Playwright 的 role 引擎把 `=` 放宽成 `*=`）→ 严格模式违规；旧版的行是普通 `<div>`（`app.js:8596`），只命中一个。
  **单测看不见这个**：jsdom 用的 `dom-accessibility-api` 在递归时会**跳过嵌套控件**（`skipToStep2E = context.recursion && isControl(current)`），所以删掉行上的 `aria-label` 单测照样绿——别把「单测绿」当成「浏览器里对」。事实断言只能靠浏览器用例，或在 spec 里用 `.note-item[data-path=…]` 限定。
- 收藏行**不要**加 `role="button"` 与 `aria-label`：旧版收藏区是普通 `div` + `:title`（`index.html:7277-7283`），凭空加一个按钮角色会让同一篇笔记在树与收藏区各命中一次，把角色定位变得更不可用。
- **可访问名的拼接方式**：`展开文件夹 <name>` 在旧版是 `t('sidebar.folder_name')` 之类的模板，实现时以 `locales/zh-CN.json` 里的实际值 + `{{name}}` 参数为准（若该 key 的文案不含 `{{name}}`，就用 `\`${t("sidebar.folder_name")} ${folder.name}\``）。这是 `react-workspace-migration.spec.mjs` 已锁的形态（`getByRole("button", { name: /展开文件夹 chapters/ })`），**必须保留这个可访问名形态**。

`FavoritesSection.tsx`
- `x-show="favoriteNotes.length > 0"` → 无收藏不渲染；头部按钮切换 `favoritesExpanded`（`aria-expanded`）；每行 `data-path`、`active` 状态类、`.hover-accent`、行尾移除按钮 `aria-label={t("toolbar.remove_favorite")}`。
- 收藏列表由 `favorites`（路径数组）与树里查到的笔记对象 join 得到；**路径在树里找不到时跳过**（旧版 `favoriteNotes` 就是过滤掉已不存在的笔记）。

- [ ] **Step 5: 运行测试**

Run: `npm --prefix frontend run test:unit:app -- FilePanel FileTree useFolderTree`
Expected: **11 passed**

- [ ] **Step 6: 用真实后端做一次浏览器验证（不启动 pytest）**

Run: `rm -rf .playwright-data && npm --prefix frontend run build && npm --prefix frontend run test:browser:app -- --project=next --reporter=line`
Expected: 全绿；`next-shell.spec.mjs` 的「页面无控制台错误」不得因新组件而变红（未选项目时渲染闸门，不留 `undefined` 文案）

- [ ] **Step 7: 提交**

```bash
git add frontend/src/features/workspace frontend/src/state
git commit -m "feat(app): 文件树、收藏区与文件面板（复刻 id/class/role/可访问名契约）"
```

---
### Task 6: 笔记与文件夹 CRUD、模板、拖拽移动

**Files:**

- Create: `frontend/src/domain/filename-validator.ts`
- Create: `frontend/src/domain/filename-validator.test.ts`
- Create: `frontend/src/features/workspace/NewItemDropdown.tsx`
- Create: `frontend/src/features/workspace/TemplateModal.tsx`
- Create: `frontend/src/features/workspace/NameModal.tsx`
- Create: `frontend/src/features/workspace/ConfirmModal.tsx`
- Create: `frontend/src/features/workspace/mutations.ts`
- Create: `frontend/src/features/workspace/mutations.test.tsx`
- Create: `frontend/src/features/workspace/errors.ts`
- Create: `frontend/src/features/workspace/errors.test.ts`
- Create: `frontend/src/features/workspace/graph.ts`（新建/删除后的树内定位与父目录展开）
- Create: `frontend/src/features/workspace/graph.test.ts`
- Create: `frontend/src/features/workspace/NewItemDropdown.test.tsx`
- Create: `frontend/src/features/workspace/NameModal.test.tsx`

**Interfaces:**

- Consumes: Task 5 的树与面板、Task 3 的 `projectService`、Task 1 的 `ui-store`
- Produces：
  - `domain/filename-validator.ts`：`validateFilename(name)` / `validatePath(path)` / `validationErrorMessageKey(validation, kind)`、`FORBIDDEN_CHARS_DISPLAY`
  - `features/workspace/graph.ts`：`parentFolderOf(path)`、`rewritePathPrefix(path, oldPrefix, newPrefix)`、`rewritePathList(list, oldPrefix, newPrefix)`、`dropPathPrefix(list, prefix)`（`folderPrefix = path + '/'` 的三处语义集中到一处）
  - `features/workspace/mutations.ts`：`useCreateNote()`、`useCreateFolder()`、`useRenameNote()`、`useRenameFolder()`、`useDeleteNote()`、`useDeleteFolder()`、`useDeleteMedia()`、`useMoveItem()`、`useCreateNoteFromTemplate()`

**关于 `FilenameValidator`：** 设计 §4.1 的搬运清单**没有列出它**（`app.js:119-202`），但本切片的创建/重命名路径依赖它的全部语义（禁用字符、Windows 保留名、结尾点/空格），且这些语义是用户可见的。因此**在此补搬**为 `domain/filename-validator.ts`——这是一条对设计搬运清单的补充，需要评审确认；不要把它当成「顺手加了点功能」。

- [ ] **Step 1: 写 filename-validator 与 graph 的测试并实现**

创建 `frontend/src/domain/filename-validator.test.ts`：

```ts
import { describe, expect, it } from "vitest";
import { FORBIDDEN_CHARS_DISPLAY, validateFilename, validatePath, validationErrorMessageKey } from "./filename-validator";

describe("validateFilename", () => {
  it("空值/纯空白为 empty", () => {
    expect(validateFilename("")).toEqual({ valid: false, error: "empty" });
    expect(validateFilename("   ")).toEqual({ valid: false, error: "empty" });
  });

  it("禁用字符表与旧版逐字一致", () => {
    expect(FORBIDDEN_CHARS_DISPLAY).toBe('\\ / : * ? " < > |');
    for (const char of ['\\', '/', ':', '*', '?', '"', '<', '>', '|']) {
      expect(validateFilename(`a${char}b`)).toMatchObject({ valid: false, error: "forbidden_chars" });
    }
    expect(validateFilename("a\u0000b")).toMatchObject({ valid: false, error: "forbidden_chars" });
  });

  it("Windows 保留名（大小写不敏感）与结尾点/空格被拒", () => {
    expect(validateFilename("CON")).toMatchObject({ valid: false, error: "reserved_name" });
    expect(validateFilename("com1.txt")).toMatchObject({ valid: false, error: "reserved_name" });
    expect(validateFilename("a.")).toMatchObject({ valid: false, error: "trailing_dot_space" });
    // **`"a "` 是合法的**，不是 `trailing_dot_space`：旧版先 `trim()` 再判断 `endsWith(' ')`，
    // 于是那个分支**永远不可能命中尾随空格**（只能命中尾随点）——又一处死代码。
    // 计划此处原先写成「无效」，是错的；实现者按旧版实现并举证改写，正确。
    expect(validateFilename("a ")).toEqual({ valid: true, sanitized: "a" });
    expect(validateFilename(".")).toMatchObject({ valid: false, error: "invalid_dot" });
  });

  it("合法名返回 trim 后的 sanitized", () => {
    expect(validateFilename("  开篇  ")).toEqual({ valid: true, sanitized: "开篇" });
    expect(validateFilename(".hidden")).toEqual({ valid: true, sanitized: ".hidden" });
  });
});

describe("validatePath", () => {
  it("允许斜杠，逐段校验并丢掉空段", () => {
    expect(validatePath("第一卷//第一幕/")).toEqual({ valid: true, sanitized: "第一卷/第一幕" });
    expect(validatePath("第一卷/:bad")).toMatchObject({ valid: false, error: "forbidden_chars" });
    expect(validatePath("///")).toEqual({ valid: false, error: "empty" });
  });
});

describe("validationErrorMessageKey", () => {
  it("错误码映射到 i18n key，笔记与文件夹的空名文案不同", () => {
    expect(validationErrorMessageKey({ valid: false, error: "empty" }, "note")).toBe("notes.empty_name");
    expect(validationErrorMessageKey({ valid: false, error: "empty" }, "folder")).toBe("folders.invalid_name");
    expect(validationErrorMessageKey({ valid: false, error: "forbidden_chars" }, "note")).toBe("validation.forbidden_chars");
    expect(validationErrorMessageKey({ valid: false, error: "reserved_name" }, "note")).toBe("validation.reserved_name");
    expect(validationErrorMessageKey({ valid: false, error: "invalid_dot" }, "note")).toBe("validation.invalid_dot");
    expect(validationErrorMessageKey({ valid: false, error: "trailing_dot_space" }, "note")).toBe("validation.trailing_dot_space");
    expect(validationErrorMessageKey({ valid: false, error: "unknown" }, "folder")).toBe("folders.invalid_name");
  });
});
```

创建 `frontend/src/domain/filename-validator.ts`（逐字搬运 `app.js:119-202`，改写为 TS + 把错误码到 i18n key 的映射从 `getValidationErrorMessage`（`:7352-7373`）一并搬进来）：

```ts
export type ValidationResult =
  | { valid: true; sanitized: string }
  | { valid: false; error: "empty" | "forbidden_chars" | "reserved_name" | "invalid_dot" | "trailing_dot_space"; forbiddenChars?: string };

/** 跨 Windows/macOS/Linux 的禁用字符集，含控制字符（`app.js:125`）。 */
const FORBIDDEN_CHARS = /[\\/:*?"<>|\x00-\x1f]/;
const RESERVED_NAMES = /^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(\.|$)/i;

export const FORBIDDEN_CHARS_DISPLAY = '\\ / : * ? " < > |';

export function validateFilename(name: string): ValidationResult {
  if (!name || typeof name !== "string") return { valid: false, error: "empty" };
  const trimmed = name.trim();
  if (!trimmed) return { valid: false, error: "empty" };
  if (FORBIDDEN_CHARS.test(trimmed)) {
    return { valid: false, error: "forbidden_chars", forbiddenChars: FORBIDDEN_CHARS_DISPLAY };
  }
  if (RESERVED_NAMES.test(trimmed)) return { valid: false, error: "reserved_name" };
  if (trimmed.startsWith(".") && trimmed.length === 1) return { valid: false, error: "invalid_dot" };
  if (trimmed.endsWith(".") || trimmed.endsWith(" ")) return { valid: false, error: "trailing_dot_space" };
  return { valid: true, sanitized: trimmed };
}

export function validatePath(path: string): ValidationResult {
  if (!path || typeof path !== "string") return { valid: false, error: "empty" };
  const trimmed = path.trim();
  if (!trimmed) return { valid: false, error: "empty" };
  const segments = trimmed.split("/").filter((segment) => segment.length > 0);
  if (segments.length === 0) return { valid: false, error: "empty" };
  for (const segment of segments) {
    const result = validateFilename(segment);
    if (!result.valid) return result;
  }
  return { valid: true, sanitized: segments.join("/") };
}

/** 搬运 `getValidationErrorMessage`（`app.js:7352-7373`）：返回 i18n key，由调用方 t()。 */
export function validationErrorMessageKey(validation: ValidationResult, kind: "note" | "folder"): string {
  if (validation.valid) return "";
  switch (validation.error) {
    case "empty":
      return kind === "note" ? "notes.empty_name" : "folders.invalid_name";
    case "forbidden_chars":
      return "validation.forbidden_chars";
    case "reserved_name":
      return "validation.reserved_name";
    case "invalid_dot":
      return "validation.invalid_dot";
    case "trailing_dot_space":
      return "validation.trailing_dot_space";
    default:
      return kind === "note" ? "notes.invalid_name" : "folders.invalid_name";
  }
}
```

创建 `frontend/src/features/workspace/graph.test.ts`：

```ts
import { describe, expect, it } from "vitest";
import { dropPathPrefix, parentFolderOf, rewriteFolderPath, rewriteNotePath } from "./graph";

describe("graph 路径改写（**必须逐字对齐 app.js:8404-8413**）", () => {
  it("父目录", () => {
    expect(parentFolderOf("a/b/c.md")).toBe("a/b");
    expect(parentFolderOf("c.md")).toBe("");
  });

  it("目录自身：等值命中", () => {
    // 旧版两个分支缺一不可：**先等值**（目录自己），**再以 `路径 + '/'` 为界**（后代）。
    // 只写裸 startsWith 会同时踩两个坑，且都不会报错：
    //   ① 兄弟目录被误改：`稿纸` 在 rename(`稿`→`第一卷`) 后变成 `第一卷纸`；
    //   ② 自我延伸重复改写：`第一卷`→`第一卷修订` 时 `第一卷/第一幕` 先变
    //      `第一卷修订/第一幕`，第二轮再变 `第一卷修订修订/第一幕`。
    // 乐观更新成功后**不重取**，这些幽灵行会留下来并可被点击 → 后续动作会为不存在的路径发请求，
    // 即升级成本切片真正在比的「请求序列差异」。
    expect(rewriteFolderPath("稿", "稿", "第一卷")).toBe("第一卷");
    expect(rewriteFolderPath("稿纸", "稿", "第一卷")).toBe("稿纸");
    expect(rewriteFolderPath("第一卷/第一幕", "第一卷", "第一卷修订")).toBe("第一卷修订/第一幕");
    expect(rewriteFolderPath("别处", "第一卷", "第一卷修订")).toBe("别处");
  });

  it("笔记：按 `路径 + '/'` 为界命中，未命中返回 null", () => {
    expect(rewriteNotePath("第一卷/第一幕/开篇.md", "第一卷", "第一卷修订")).toBe("第一卷修订/第一幕/开篇.md");
    expect(rewriteNotePath("第一卷修订.md", "第一卷", "第一卷修订")).toBeNull(); // 前缀相同但不是后代
    expect(rewriteNotePath("别处/开篇.md", "第一卷", "第一卷修订")).toBeNull();
  });

  it("列表改写用于收藏：只动命中的项（同样必须有边界）", () => {
    expect(dropPathPrefix(["a/1.md", "b/2.md", "a.md"], "a/")).toEqual(["b/2.md", "a.md"]);
  });

  it("自我延伸的回归：改名一遍之后不能再被改第二遍", () => {
    const renamed = rewriteFolderPath("第一卷/第一幕", "第一卷", "第一卷修订");
    expect(renamed).toBe("第一卷修订/第一幕");
    expect(rewriteFolderPath(renamed, "第一卷", "第一卷修订")).toBe("第一卷修订/第一幕");
  });
});
```

`graph.ts` 的导出因此是：`parentFolderOf`、`rewriteFolderPath(folder, oldPath, newPath)`、`rewriteNotePath(path, oldPath, newPath)`（`string | null`）、`dropPathPrefix(list, prefix)`。**不要再导出接受「裸前缀」的通用改写函数**——那正是调用方传 `oldPath` 而漏掉 `/` 边界的来源。

- [ ] **Step 2: 写 CRUD 组件的测试**

创建 `frontend/src/features/workspace/NameModal.test.tsx`：

```tsx
import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import NameModal from "./NameModal";
import { installSentinelDictionary, sentinel } from "@app/i18n/test-helpers";

const KEYS = [
  "sidebar.new_note", "sidebar.new_folder", "common.create", "common.cancel",
  "notes.input_placeholder", "folders.input_placeholder", "story.chapter_title",
  "notes.prompt_name", "folders.prompt_name", "notes.prompt_name_in_folder",
  "folders.prompt_name_with_path", "folders.rename_modal_title", "folders.rename_modal_description",
  "folders.rename_modal_label", "common.rename", "validation.forbidden_chars",
  "notes.empty_name", "folders.invalid_name", "validation.reserved_name",
];

describe("NameModal", () => {
  beforeEach(() => installSentinelDictionary(KEYS));

  it("标题/标签/按钮文案按 kind 取不同 key，输入框有 label 关联", () => {
    const { container } = render(
      <NameModal kind="note" targetFolder="" value="" error="" busy={false} onSubmit={vi.fn()} onChange={vi.fn()} onCancel={vi.fn()} />,
    );
    expect(container.querySelector("label[for='create-name-modal-input']")).toBeTruthy();
    expect(screen.getByRole("button", { name: sentinel("common.create") })).toBeTruthy();
    expect(screen.getByRole("button", { name: sentinel("common.cancel") })).toBeTruthy();
    expect(container.querySelector("#create-name-modal-input")?.getAttribute("aria-label")).toBeTruthy();
  });

  it("重命名文件夹用另一组 key", () => {
    render(
      <NameModal kind="rename-folder" targetFolder="" value="旧名" error="" busy={false} onSubmit={vi.fn()} onChange={vi.fn()} onCancel={vi.fn()} />,
    );
    expect(screen.getByText(sentinel("folders.rename_modal_description"))).toBeTruthy();
    expect(screen.getByRole("button", { name: sentinel("common.rename") })).toBeTruthy();
  });

  it("Enter 提交、Escape 取消、有错误时渲染 role=alert", () => {
    const onSubmit = vi.fn();
    const onCancel = vi.fn();
    const { container } = render(
      <NameModal kind="folder" targetFolder="第一卷" value="a:b" error="validation.forbidden_chars" busy={false} onSubmit={onSubmit} onChange={vi.fn()} onCancel={onCancel} />,
    );
    const input = container.querySelector("#create-name-modal-input")!;
    fireEvent.keyDown(input, { key: "Enter" });
    expect(onSubmit).toHaveBeenCalled();
    fireEvent.keyDown(input, { key: "Escape" });
    expect(onCancel).toHaveBeenCalled();
    expect(container.querySelector("[role='alert']")?.textContent).toBeTruthy();
  });

  it("忙碌时禁止重复提交", () => {
    const onSubmit = vi.fn();
    render(
      <NameModal kind="note" targetFolder="" value="开篇" error="" busy onSubmit={onSubmit} onChange={vi.fn()} onCancel={vi.fn()} />,
    );
    fireEvent.click(screen.getByRole("button", { name: sentinel("common.create") }));
    expect(onSubmit).not.toHaveBeenCalled();
  });
});
```

创建 `frontend/src/features/workspace/NewItemDropdown.test.tsx`：

```tsx
import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import NewItemDropdown from "./NewItemDropdown";
import { installSentinelDictionary, sentinel } from "@app/i18n/test-helpers";

const KEYS = [
  "story.new_story_items", "story.new_document_items", "story.new_chapter", "story.new_project",
  "sidebar.new_drawing", "sidebar.new_note", "sidebar.new_folder", "sidebar.new_from_template",
  "sidebar.new_button",
];

describe("NewItemDropdown", () => {
  beforeEach(() => installSentinelDictionary(KEYS));

  it("两段菜单：故事新建三项 + 文档新建三项，每项都是 menuitem", () => {
    const { container } = render(
      <NewItemDropdown position={{ top: 10, left: 10 }} onAction={vi.fn()} onClose={vi.fn()} />,
    );
    expect(container.querySelector("[role='menu']")).toBeTruthy();
    expect(screen.getAllByRole("menuitem")).toHaveLength(6);
    expect(container.querySelector("#story-new-story-actions")).toBeTruthy();
    expect(screen.getByRole("menuitem", { name: sentinel("story.new_chapter") })).toBeTruthy();
    expect(screen.getByRole("menuitem", { name: sentinel("sidebar.new_from_template") })).toBeTruthy();
  });

  it("点击菜单项转发动作，不自己决定落点", () => {
    const onAction = vi.fn();
    render(<NewItemDropdown position={{ top: 10, left: 10 }} onAction={onAction} onClose={vi.fn()} />);
    fireEvent.click(screen.getByRole("menuitem", { name: sentinel("sidebar.new_folder") }));
    expect(onAction).toHaveBeenCalledWith("folder");
  });

  it("下拉是 fixed 定位，且带 z-index（旧版是 1000，低于模态的 1100/1200/1250）", () => {
    const { container } = render(
      <NewItemDropdown position={{ top: 42, left: 7 }} onAction={vi.fn()} onClose={vi.fn()} />,
    );
    const menu = container.firstElementChild as HTMLElement;
    expect(menu.style.position).toBe("fixed");
    expect(menu.style.top).toBe("42px");
    expect(menu.style.left).toBe("7px");
    expect(Number(menu.style.zIndex)).toBe(1000);
    // 超出视口时上翻所需的常量：旧版是 dropdownHeight = 330（test_story_ui.py:105 断言过）
    expect(container.querySelector("[data-dropdown-estimated-height]")?.getAttribute("data-dropdown-estimated-height")).toBe("330");
  });
});
```

- [ ] **Step 3: 实现四个模态/下拉组件**

> **本任务还要收掉一个 Task 5 实测出来的可复现缺陷：项目创建器有两个实例。**
> 现在「面板那张未就绪卡片的创建入口」与「主内容区闸门的创建入口」各自渲染了一份 `ProjectCreator`，两处都打开时会同时出现 **2 个 `#story-project-setup-id`**（Task 5 修复轮实测：只开一个 → 1 个；都开 → 2 个）。旧版只有**一个**创建面（`openStoryProjectCreator()` 把 `storyWorkspaceView` 置为 `project-setup`，表单出现在故事工作区里；面板卡片与上下文栏的按钮都指向它，`app.js:2784-2797`）。
> 处置：在 `ui-store` 加 `projectCreatorOpen: boolean` + `openProjectCreator()` / `closeProjectCreator()`；**两个入口都只调用它**，`ProjectCreator` 只由 `WorkspaceMain` 渲染一份（`projectCreatorOpen === true` 时）。未就绪卡片的按钮与闸门的按钮因此指向同一个表单实例——这也正是旧版语义。
> 验收：两处入口都点一遍，`document.querySelectorAll("#story-project-setup-id").length === 1`。这条要写成组件测试（不是靠人肉点）。


`NewItemDropdown.tsx` 要点：`role="menu"` + `aria-label={t("sidebar.new_button")}`；`#story-new-story-actions` 段（新建章节 → `createChapterNote`、新建项目 → `openStoryProjectCreator`、新建画布 → `createNewDrawing`）；文档段（新建文档、新建文件夹、从模板新建）；**六项的图标用 `@app/design/icons` 并 `aria-hidden`**（旧版是 emoji，风格重做范围内允许替换；可访问名一律由 `role="menuitem"` 的可见文字承担）；定位 `position: fixed; top/left/z-index:1000`；`data-dropdown-estimated-height="330"` 承载上翻估算常量（真值是 `DROP_DOWN_ESTIMATED_HEIGHT = 330`，与旧版同值，`test_story_ui.py:105` 断言过 330）；`useEffect` 挂 `pointerdown` 监听点击外部 → `onClose()`。

`TemplateModal.tsx` 要点：`#template-note-name-input`；`<select>` 首项 `-- {t("templates.choose_template")} --`；占位符cheat-sheet（`{{date}} {{time}} {{datetime}} {{year}} {{month}} {{day}} {{title}} {{folder}}`）；无模板时 `templates.no_templates`；创建按钮三重禁用（未选模板 / 名称为空 / 无模板）且禁用时 `opacity: 0.5`；提交 → `useCreateNoteFromTemplate` → 成功写 `lastUsedTemplate`（localStorage）→ 打开新笔记；**并且必须实现旧版的「已存在就不发请求」守卫**（`app.js:7783-7787`：先 `this.notes.find(note => note.path === notePath)`，命中就 toast 警告 `notes.already_exists` 并返回）。少了它，新版会对已存在的名字发出 `POST /api/templates/create-note`（可能覆盖既有内容），而旧版什么都不发——**这是一条会被 oracle 抓到的请求序列差异**。名称为空的守护断言要写成 `createButton().disabled === true` 且提交不发请求：`<select>` 的 value 与选项不匹配时读回 `""`，用 value 断言在未做守卫的实现上**照样通过**（恒真）。

`NameModal.tsx` 要点：容器 `fixed inset-0 z-[1100]`；`@click.self` 与 Escape 取消；标题/标签/占位符按 kind（`note` / `folder` / `rename-folder` / `chapter`）取不同 key；`label for="create-name-modal-input"` + 同名 `aria-label`；Enter 提交；错误槽 `role="alert"`；busy 时禁用提交按钮。

`ConfirmModal.tsx` 要点（dash 与 store 状态驱动）：`role="alertdialog"` + `aria-modal="true"` + `aria-labelledby="confirm-modal-title"` + `aria-describedby="confirm-modal-desc"`；`z-index: 1250`（**高于**下拉 1000 与其它模态 1100/1200）；`@click.self` 取消；Escape 取消、Enter 确认；危险动作的确认按钮用 `--error` 底色。

创建 `frontend/src/features/workspace/mutations.ts`（**这是本任务的核心，注释里的理由必须留住**）：

```ts
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useUiStore } from "@app/state/ui-store";
import { projectKeys } from "@app/state/query-keys";
import { t } from "@app/i18n";
import { serverMessage } from "./errors";
import { projectService, documentService } from "./hooks";
import type { NotesResponse } from "@app/services/project-service";
import { useDocumentSessionStore } from "@app/state/document-session";
import { parentFolderOf, dropPathPrefix, rewritePathList } from "./graph";

/**
 * 乐观更新 + **精确失效**。
 *
 * 旧版 15 处「先改本地、失败即 `loadNotes({silent:true})` 整树重拉」在这里全部换成：
 * - 成功路径**不重新拉树**——因为旧版成功路径也不拉（只是就地改条目）；
 * - 失败路径只回滚这一条 query 的缓存并失效 `['notes', projectId]`（那正好对上一次
 *   `GET /api/notes` 的重取，与旧版的重拉同形）。
 *
 * 为什么这件事不能凭手感决定：oracle 比对的是**请求序列**。多发一次
 * `GET /api/notes` 就是一条 `onlyInNext`，直接失败。
 */
function useNoteListCache(projectId: string) {
  const queryClient = useQueryClient();
  const key = projectKeys.notes(projectId);
  const cancelAndSnapshot = async () => {
    await queryClient.cancelQueries({ queryKey: key });
    return queryClient.getQueryData(key);
  };
  return { queryClient, key, cancelAndSnapshot };
}

/**
 * 新建笔记。请求序列必须是 `POST /api/notes/{path}` → `GET /api/notes/{path}`，
 * **不得**在成功后再拉一次 `GET /api/notes`（旧版成功路径不重拉树，多一条就是 oracle 的 onlyInNext）。
 */
export function useCreateNote(projectId: string) {
  const { queryClient, key, cancelAndSnapshot } = useNoteListCache(projectId);
  const setPanelError = useUiStore((state) => state.setPanelError);
  const openDocument = useDocumentSessionStore((state) => state.open);
  return useMutation({
    mutationFn: async (notePath: string) => {
      await documentService.create(projectId, notePath);
      return documentService.read(projectId, notePath);
    },
    onMutate: async (notePath) => {
      const previous = await cancelAndSnapshot();
      queryClient.setQueryData(key, (data: NotesResponse | undefined) =>
        data ? { ...data, notes: [...data.notes, optimisticNote(notePath)] } : data,
      );
      return { previous };
    },
    onSuccess: (document, notePath) => {
      setPanelError("");
      openDocument(projectId, notePath, document.content, document.metadata?.revision_id as string | null);
    },
    onError: (error, _notePath, context) => {
      // 精确失效：只回滚并重取这一条列表 query（正好对应旧版失败路径的那一次 GET /api/notes）。
      if (context?.previous) queryClient.setQueryData(key, context.previous);
      void queryClient.invalidateQueries({ queryKey: key });
      setPanelError(serverMessage(error));
    },
  });
}

/**
 * 拖拽移动。三个端点按条目类型分流；文件夹的「移进自己/自己的子目录」在这里就地拒绝，
 * **不发请求**（旧版 `app.js:10489-10493` 同款守卫，toast 文案 `folders.cannot_move_into_self`）。
 */
export function useMoveItem(projectId: string) {
  const { queryClient, key, cancelAndSnapshot } = useNoteListCache(projectId);
  const setPanelError = useUiStore((state) => state.setPanelError);
  const askConfirm = useUiStore((state) => state.askConfirm);
  return useMutation({
    mutationFn: async (input: { path: string; kind: "note" | "folder" | "media"; targetFolder: string }) => {
      const name = input.path.split("/").pop() ?? input.path;
      const destination = input.targetFolder ? `${input.targetFolder}/${name}` : name;
      if (input.kind === "folder") {
        if (input.targetFolder === input.path || input.targetFolder.startsWith(`${input.path}/`)) {
          throw new Error("folders.cannot_move_into_self");
        }
        await projectService.moveFolder(projectId, input.path, destination);
        return { from: input.path, to: destination };
      }
      if (input.kind === "note") await projectService.moveNote(projectId, input.path, destination);
      else await projectService.moveMedia(projectId, input.path, destination);
      return { from: input.path, to: destination };
    },
    onMutate: async () => ({ previous: await cancelAndSnapshot() }),
    onError: (error, _input, context) => {
      if (context?.previous) queryClient.setQueryData(key, context.previous);
      void queryClient.invalidateQueries({ queryKey: key });
      // 守卫触发的本地拒绝用固定文案；服务端失败用服务端 detail。
      const message = error instanceof Error && error.message === "folders.cannot_move_into_self"
        ? t("folders.cannot_move_into_self")
        : serverMessage(error);
      setPanelError(message);
    },
  });
}
```

（其余七个 —— `useCreateFolder`、`useRenameNote`、`useRenameFolder`、`useDeleteNote`、`useDeleteFolder`、`useDeleteMedia`、`useCreateNoteFromTemplate` —— 与上面两个**同形**：`mutationFn` 按上表的请求序列调服务方法；`onMutate` 用 `cancelAndSnapshot` + `setQueryData` 做乐观改写；`onSuccess` 只做 UI 侧后续动作（展开父目录、切到首页目录、打开文档、清 `panelError`）；`onError` 一律「回滚 + `invalidateQueries({ queryKey: key })` + `setPanelError(serverMessage(error))`」。`mutations.test.tsx` 逐个断言它们的请求序列与失败回滚。）

（`useCreateNote` / `useCreateFolder` / `useRenameNote` / `useRenameFolder` / `useDeleteNote` / `useDeleteFolder` / `useDeleteMedia` / `useMoveItem` / `useCreateNoteFromTemplate` 逐个实现，每个的 `mutationFn` 直接调 Task 3 的服务方法；`onMutate` 做乐观改写；`onError` 回滚 + `invalidateQueries({ queryKey: key })` + 把错误交给 `panelError`（见下）；`onSuccess` 只做 UI 侧后续动作。）

**错误必须可见（否则触发停止条件「无文本说明的 error 状态」）：** 新建 `errors.ts`：

```ts
import { ApiError } from "@app/services/api-client";

/**
 * 取服务端的可读文案。
 *
 * **关键事实**：本仓后端用 FastAPI 的 `HTTPException(detail=...)`，错误体是
 * `{"detail": "…"}`（不是 `{code, message}`）。而 api-client 的 `ApiError` 只从
 * `code`/`message` 两个字段取文案，因此**约定俗成的 `error.message` 在多数失败里是
 * 「StoryIDE API request failed (400)」这种泛化文案，真正的 detail 在 `error.details` 里。**
 * 想要旧版那种「Both oldPath and newPath required」「Folder already exists」的用户可读
 * 文案，必须显式读 `details.detail`。
 */
export function serverMessage(error: unknown): string {
  if (error instanceof ApiError) {
    const detail = (error.details as { detail?: unknown } | null | undefined)?.detail;
    if (typeof detail === "string" && detail) return detail;
    return error.message;
  }
  return error instanceof Error ? error.message : "";
}
```

配套（在 `ui-store` 加 `panelError: string` 与 `setPanelError(message)`）：**所有** mutation 的 `onError` 都必须 `setPanelError(serverMessage(error))`，`FilePanel` 在树上方渲染 `role="alert"` 的一行文案。完整的 toast 体系（`data-react-toast-region`）属计划 4——本切片只保证**每个失败都有文本**，并在 `behavior-coverage.md` 里登记「toast 呈现形式待计划 4」。

`errors.test.ts` 必须有用例断言 `{detail: "Both oldPath and newPath required"}` 被解出来（这条断言防的正是「只读 `error.message` 拿到泛化文案」）。

**逐条与旧版对齐的请求序列（写错任何一条 oracle 都会报出来）**

| 动作 | 旧版序列 | 新版必须一致 |
| --- | --- | --- |
| 新建笔记 | `POST /api/notes/{path}` → `GET /api/notes/{path}` | 同；成功后打开该文档（走 Task 7 的 `open`），**不重拉树** |
| 新建文件夹 | `POST /api/folders` | 同；成功后 `goToHomepageFolder(folderPath)`（**无请求**），并把新目录加入 `expandedFolders` |
| 从模板新建 | `POST /api/templates/create-note` → `GET /api/notes/{path}` | 同 |
| 重命名笔记 | `POST /api/notes/{新路径}` → `DELETE /api/notes/{旧路径}` | 同。**注意不是 `/api/notes/move`**：旧版 `app.js:12017/12023` 就是「写新 + 删旧」 |
| 重命名文件夹 | `POST /api/folders/rename` | 同 |
| 删除笔记 | `DELETE /api/notes/{path}` | 同 |
| 删除媒体 | `DELETE /api/notes/{path}`（同一端点） | 同；路径用 `encodeURIComponent`（旧版只在媒体与目录两处转义） |
| 删除文件夹 | `DELETE /api/folders/{整段转义}` | 同 |
| 拖拽移动(笔记) | `POST /api/notes/move` | 同 |
| 拖拽移动(媒体) | `POST /api/media/move` | 同 |
| 拖拽移动(文件夹) | `POST /api/folders/move` | 同；**且不再有 D1 那次抛异常**（见下） |
| 保存/删除后的标签刷新 | `GET /api/tags`（`loadTagsDebounced`） | **未迁移**（计划 4）：写进 oracle 未迁移清单 |

**D1 的处置（有意偏离，必须写进收口记录）：** 旧版拖拽**已展开**的文件夹会在 `this.saveExpandedFolders()`（`app.js:10519`，全仓库无定义）上抛 `TypeError`，导致 `POST /api/folders/move` **根本不发出**、且本地已乐观改过的状态留在页面上。新版**不搬这个调用**：拖拽已展开的目录会真的移动。这是**修复**一个旧版缺陷，因此它在 oracle 里表现为「新版发了 `POST /api/folders/move`，旧版没发」——**这条必须作为未迁移清单之外的显式例外登记**（在该 spec 的注释里写明这是有意修复，并附 `app.js:10519` 的行号依据）。同一形态还要求：新版在移动/重命名后按 `rewritePathList`/`dropPathPrefix` 收敛 `favorites`，并在移动文件夹时改写 `expandedFolders` 里该目录自身的键（**与旧版一样只改自身，不级联后代**——那是旧版既有缺陷，修它会改变展开态，属计划外的行为变化；如需修，单独出决策）。

- [ ] **Step 4: 运行组件与 mutation 测试**

Run: `npm --prefix frontend run test:unit:app -- NameModal NewItemDropdown mutations graph filename-validator`
Expected: 全绿（`mutations.test.tsx` 用 `QueryClientProvider` + 注入的假 `fetchImpl` 断言**请求序列**：例如「新建笔记」断言两次请求依次是 `POST /api/notes/新章.md` 与 `GET /api/notes/新章.md`，且**没有** `GET /api/notes`）

- [ ] **Step 5: 浏览器验证拖拽与 CRUD**

Run: `npm --prefix frontend run test:browser:app -- --project=next --reporter=line`
Expected: 全绿。手工验证一次（写进报告）：展开「第一卷/第一幕」后把「第二幕.md」拖到根拖拽区 → Network 面板出现 `POST /api/notes/move?project_id=…`，随后**没有**整树重拉。

- [ ] **Step 6: 提交**

```bash
git add frontend/src/domain/filename-validator* frontend/src/features/workspace
git commit -m "feat(app): 新建/重命名/删除/拖拽移动与模板、命名、确认模态"
```

---

### Task 7: 文档会话（reducer 搬运 + 会话 store + 占位编辑面）

**Files:**

- Create: `frontend/src/domain/editor-document.ts`
- Create: `frontend/src/domain/editor-document.test.ts`
- Create: `frontend/src/state/document-session.ts`
- Create: `frontend/src/state/document-session.test.ts`
- Create: `frontend/src/features/workspace/document/DocumentSurface.tsx`
- Create: `frontend/src/features/workspace/document/DocumentSurface.test.tsx`
- Modify: `frontend/src/features/workspace/WorkspaceMain.tsx`

**Interfaces:**

- Consumes: Task 1 的 `createDocumentService`；`useUiStore`（`expandFolderForNote`）
- Produces：
  - `domain/editor-document.ts`：`createEditorDocument`、`updateEditorDocument`、`replaceEditorDocument`、`setEditorDocumentViewState`、`beginEditorDocumentSave`、`completeEditorDocumentSave`、`failEditorDocumentSave`、`createEditorDocumentStore`
  - `state/document-session.ts`：`useDocumentSessionStore`（`open(projectId, path, content, revisionId)`、`edit(content)`、`beginSave()`、`completeSave(request, result)`、`failSave(request, error, status?)`、`close()`、`selectActive()`）
  - `DocumentSurface`（默认导出）

**本任务的四条硬要求（Task 7 评审实测后追加，全部是「旧版有、实现里没有」的差异）**

1. **必须实现旧版的 1 秒防抖自动保存**（2026-09-20 所有者裁定：从计划 6 提前到本切片——它是**会话层**关注点，而且是「草稿不丢」这条核心价值的最后一道保护；没有它，本切片唯一的写入路径就只剩显式保存）。
   - 旧版行为（逐条对齐，`app.js:11479-11517` + `index.html:9795`）：`@input` → `autoSave()` → `setTimeout(saveNote, autosaveDelayMs)`，延时默认 **1000ms** 且从 `/api/config` 读取（`app.js:1367-1369`）。
   - **刻意保留的细节：`Ctrl/Cmd+S` 不取消已经排队的防抖定时器**——旧版就是这样，因此一次「打字 → 立刻 Ctrl+S」在**两侧都**是 2 次 `POST`（先手动、约 1 秒后防抖）。**不要「顺手改进」成取消防抖**：那会让新版只发 1 次，而这条正是 Task 10「编辑并保存」用例要比对的东西。
   - **形状必须是「store 里一个定时器」，不是「组件里一个 ref」（Task 7 复审实测的第二个缺陷）。** 组件级句柄的两难：卸载不清定时器（要保旧版语义）就会在重挂后与**新实例**的定时器并存 → 同一内容**两次 POST**，而旧版只有一次；清了又会吃掉最后 1 秒的改动。旧版本来就是**单个 `saveTimeout` 变量**（`app.js:11481-11483` 的 `clearTimeout` + `setTimeout`），所以照抄它：定时器放 store、按「当前活动文档」触发。
   - **排程不查脏、触发不查脏**（旧版 `@input` → `autoSave()` 无条件武装）；**切换文档/关闭会话都不清定时器**——旧版不清理，那条陈旧定时器随后会保存**当时活动的那篇**（`saveNote` 取 `currentNote`/`noteContent`）。若没有活动文档，触发即 no-op。
   - 只有「重新武装」时才 `clearTimeout`。绝不用 `setInterval(`（纪律门禁扫描 `src/`，注释里也不行）。
   - **读取失败必须可重试**（同轮实测的第三个缺陷）：现在 `requestOpen` 在 `entry.openError` 存在时早退，于是**整个会话内不再重试**——重开同一篇、切走再切回、`popstate` 全部拒绝，用户只能刷新页面；而旧版每次 `loadNote` 都会重新 fetch。改：显式打开一篇「有 `openError`、且没有正在飞的请求」的文档时**重新发起读取**（错误保持可见直到新响应落地）；补一条「失败后再点一次会重新发请求」的测试（现有那条把「不重试」写成了期望，要一并改）。
   - 同理，`startRead` 的在飞去重不能把「请求挂住」变成永远 loading：超时或失败都要落回一个可见状态。
2. **正文读取必须由文档身份驱动，不能由组件挂载驱动**。当前 `DocumentSurface` 用 `projectId={activeId}` + `path={activeDocument.path}`，于是**切换项目时**子组件的 effect 先于父组件的 `close()` 运行（React 的被动效应是子先父后），会发出 `GET /api/notes/<旧 path>?project_id=<新项目>`——正是代码注释声称要避免的那条请求；另外「打开再取消项目创建器」会卸载/重挂载编辑面，同样多发一次 `GET`。
   改法：`projectId` 取自**文档条目自身**（`activeDocument.projectId`），并把读取挂在会话/`requestOpen` 上而不是 `useEffect` 的挂载上。判定标准：**切换项目时不发任何笔记请求；同一篇文档的卸载重挂不发第二次 `GET`**（要有测试）。
3. **`failSave` 必须按请求归属**：现在的 `failSave(error, status)` 把失败记到「当前活动文档」上——「A 的保存在飞 → 切到 B → A 的保存失败」会让 **B** 显示红色告警并清掉 B 的挂起态（草稿没事，但这是设计点名的「跨文档状态渗漏」形态）。改法：像 `completeSave` 一样带上 `request`，`request.documentRefId !== entry.key` 时**什么都不做**；补一条「别的文档失败不影响本文档」的测试。
4. **把「`projectKeys.note` 不得有调用方」变成结构性检查**，而不是一条注释：扫一遍 `src/**/*.{ts,tsx}`，断言除 `query-keys.ts` 外没有任何文件出现 `projectKeys.note(`（用与现有两条源码结构断言相同的 `?raw` 机制）。范围要**收紧到导入/使用**，不要写成 `not.toContain("useQuery")`——那种写法会被一句注释误伤，也漏掉 `queryClient.getQueryData/fetchQuery`。

**搬运清单校正（写进报告）：** `editor-document.js` 共 **9 个导出**，其中**只有 6 个是纯 reducer**，另 3 个是工厂（`createEditorDocument`、`createEditorDocumentStore`、`createTextEditorAdapter`）。设计写的是「9 个 reducer」，实现时按「9 个导出」搬运：**剔除 `createTextEditorAdapter`（`:185-271`，随 CM6 废弃）**，其余 8 个连同 3 个私有辅助（`clone`、`normalizeViewState`、`snapshotsEqual`）一并搬运。`createEditorDocumentStore` 在本切片没有运行期使用者，**仍然搬**——剔除清单由设计显式给出（只有 `createTextEditorAdapter`），若评审认为它属于死代码，应连同设计一起修订，而不是在实现里静默裁掉。

- [ ] **Step 1: 搬运 reducer 并补齐旧测试没覆盖的分支**

创建 `frontend/src/domain/editor-document.ts`：逐字搬运 `frontend/editor-document.js` 的 `:1-182`（去掉 `createTextEditorAdapter`），加类型标注。**不改逻辑**；只把 `clone`/`normalizeViewState`/`snapshotsEqual` 保持为模块私有。

创建 `frontend/src/domain/editor-document.test.ts`，**搬运**既有那唯一一条测试（`frontend/editor-document.test.js`），并补上它没覆盖的分支——旧测试只覆盖 4 个导出，`replaceEditorDocument`、`setEditorDocumentViewState`、`failEditorDocumentSave`、`createEditorDocumentStore` 与 CAS 早退分支都是零覆盖：

```ts
import { describe, expect, it } from "vitest";
import {
  beginEditorDocumentSave,
  completeEditorDocumentSave,
  createEditorDocument,
  createEditorDocumentStore,
  failEditorDocumentSave,
  replaceEditorDocument,
  setEditorDocumentViewState,
  updateEditorDocument,
} from "./editor-document";

describe("editor-document", () => {
  it("作者草稿与已保存版本分离：迟到保存不得覆盖更新的草稿（旧测试原文）", () => {
    const initial = createEditorDocument({
      documentRefId: "note:第一章.md",
      chapterId: "chapter-1",
      snapshot: { body: "初稿" },
      sourceRevision: "rev-1",
    });
    const changed = updateEditorDocument(initial, { body: "修改中" }, { selectionStart: 2 });
    const { state: saving, request } = beginEditorDocumentSave(changed);
    const newer = updateEditorDocument(saving, { body: "更新后的修改" });

    const ignored = completeEditorDocumentSave(newer, request, "rev-2");
    expect(ignored.dirty).toBe(true);
    expect(ignored.snapshot.body).toBe("更新后的修改");

    const completed = completeEditorDocumentSave(saving, request, "rev-2");
    expect(completed.dirty).toBe(false);
    expect(completed.sourceRevision).toBe("rev-2");
    expect(completed.committedSnapshot.body).toBe("修改中");
  });

  it("CAS 早退：documentRefId 不匹配的响应被原样丢弃", () => {
    const state = updateEditorDocument(
      createEditorDocument({ documentRefId: "a", chapterId: "c", snapshot: { body: "x" } }),
      { body: "y" },
    );
    const { request } = beginEditorDocumentSave(state);
    const foreign = { ...request, documentRefId: "b" };
    expect(completeEditorDocumentSave(state, foreign, "rev-9")).toBe(state);
  });

  it("replace 重置版本与脏标记，并保留 viewState（可传入覆盖）", () => {
    const state = updateEditorDocument(
      createEditorDocument({ documentRefId: "a", chapterId: "c", snapshot: { body: "x" } }),
      { body: "y" },
      { scrollTop: 120 },
    );
    const replaced = replaceEditorDocument(state, { body: "服务端版本" }, { sourceRevision: "rev-3" });
    expect(replaced.dirty).toBe(false);
    expect(replaced.editVersion).toBe(0);
    expect(replaced.savedVersion).toBe(0);
    expect(replaced.committedSnapshot.body).toBe("服务端版本");
    expect(replaced.sourceRevision).toBe("rev-3");
    expect(replaced.viewState.scrollTop).toBe(120);
  });

  it("viewState 与 composition 标志各自独立更新", () => {
    const base = createEditorDocument({ documentRefId: "a", chapterId: "c", snapshot: { body: "x" } });
    expect(setEditorDocumentViewState(base, { selectionStart: 3 }).viewState.selectionStart).toBe(3);
    const composing = updateEditorDocument(base, { body: "输入法合成中" }, {}, { compositionActive: true });
    expect(composing.compositionActive).toBe(true);
  });

  it("保存失败保留脏状态与错误，不伪造成功", () => {
    const state = updateEditorDocument(
      createEditorDocument({ documentRefId: "a", chapterId: "c", snapshot: { body: "x" } }),
      { body: "y" },
    );
    const failed = failEditorDocumentSave({ ...beginEditorDocumentSave(state).state }, new Error("断网"));
    expect(failed.saving).toBe(false);
    expect(failed.saveError?.message).toBe("断网");
    expect(failed.dirty).toBe(true);
  });

  it("store 按 documentRefId 复用同一份文档状态", () => {
    const store = createEditorDocumentStore();
    const first = store.open({ documentRefId: "a", chapterId: "c", snapshot: { body: "x" } });
    expect(store.open({ documentRefId: "a", chapterId: "c", snapshot: { body: "别的" } })).toBe(first);
    expect(() => store.update("nope", { body: "y" })).toThrow();
    expect(store.values()).toHaveLength(1);
    expect(store.remove("a")).toBe(true);
    expect(store.get("a")).toBeNull();
  });
});
```

Run: `npm --prefix frontend run test:unit:app -- domain/editor-document`
Expected: **6 passed**

- [ ] **Step 2: 写会话 store 的测试**

创建 `frontend/src/state/document-session.test.ts`：

```ts
import { beforeEach, describe, expect, it } from "vitest";
import { useDocumentSessionStore } from "./document-session";

const store = () => useDocumentSessionStore.getState();

describe("document-session", () => {
  beforeEach(() => store().resetForTests());

  it("打开文档后 draft 就是内容，未编辑时不算脏", () => {
    store().open("p1", "开篇.md", "正文", "rev-1");
    expect(store().getActive()?.draft).toBe("正文");
    expect(store().getActive()?.dirty).toBe(false);
    expect(store().getActive()?.status).toBe("ready");
  });

  it("编辑置脏；保存成功后回到干净并记住新 revision", () => {
    store().open("p1", "开篇.md", "正文");
    store().edit("正文（改）");
    expect(store().getActive()?.dirty).toBe(true);
    const { request } = store().beginSave();
    store().completeSave(request, { revisionId: "rev-2" });
    expect(store().getActive()?.dirty).toBe(false);
    expect(store().getActive()?.status).toBe("saved");
    expect(store().getActive()?.sourceRevision).toBe("rev-2");
    expect(store().getActive()?.savedContent).toBe("正文（改）");
  });

  it("迟到保存不得覆盖更新的草稿（硬纪律 3 的会话级证据）", () => {
    store().open("p1", "开篇.md", "一");
    store().edit("二");
    const first = store().beginSave();
    store().edit("三"); // 作者继续打字
    store().completeSave(first.request, { revisionId: "rev-2" });
    expect(store().getActive()?.draft).toBe("三");
    expect(store().getActive()?.dirty).toBe(true);
    expect(store().getActive()?.status).toBe("unsaved");
  });

  it("切换项目时迟到响应被丢弃——key 不同即拒绝", () => {
    store().open("p1", "开篇.md", "一");
    store().edit("二");
    const request = store().beginSave().request;
    store().close();
    store().open("p2", "开篇.md", "另一个项目的内容");
    store().completeSave(request, { revisionId: "rev-2" });
    expect(store().getActive()?.draft).toBe("另一个项目的内容");
    expect(store().getActive()?.sourceRevision).toBeNull();
  });

  it("保存失败进入 error 并保留草稿；未知结果进入 unknown（不伪造成成功）", () => {
    store().open("p1", "开篇.md", "一");
    store().edit("二");
    const request = store().beginSave().request;
    store().failSave(new Error("断网"));
    expect(store().getActive()?.status).toBe("error");
    expect(store().getActive()?.draft).toBe("二");
    store().beginSave();
    store().failSave(undefined, "unknown");
    expect(store().getActive()?.status).toBe("unknown");
  });

  it("草稿按 (projectId, path) 留存：切走再切回不丢稿", () => {
    store().open("p1", "开篇.md", "一");
    store().edit("未保存的修改");
    store().open("p1", "第二幕.md", "另一篇");
    store().open("p1", "开篇.md", "服务端版本"); // 再次 open 不得覆盖已有 draft
    expect(store().getActive()?.draft).toBe("未保存的修改");
    expect(store().getActive()?.dirty).toBe(true);
  });
});
```

- [ ] **Step 3: 实现会话 store**

创建 `frontend/src/state/document-session.ts`：以 `editor-document.ts` 的 reducer 为唯一状态机，`Map<key, EditorDocumentState>` 持有每篇文档的状态，`activeKey` 指向当前文档。

要点（每条都对应一条不变量）：

- `open(projectId, path, content, revisionId?)`：若该 key 已有状态则**直接返回**（切回来不丢稿），否则 `createEditorDocument({ documentRefId: `${projectId}::${path}`, chapterId: path, snapshot: { body: content } })`。
- `edit(content)` → `updateEditorDocument(active, { body: content })`。
- `beginSave()` 返回 `{ request }`，调用方拿它去 `documentService.save(projectId, path, request.content)`。
- `completeSave(request, result)` → `completeEditorDocumentSave(active, request, result.revisionId ?? null)`——CAS 由搬运来的 reducer 保证：**key 或 editVersion 不匹配就原样返回**。
- `failSave(error, status = "error")` → `failEditorDocumentSave`。
- `close()`：只清 `activeKey`，**不删 Map 里的状态**（这就是「切走再切回不丢稿」）。
- `resetForTests()` 只在测试里用。
- **当前文档绝不进 query cache**：本模块不 import `@tanstack/react-query`。`['note', projectId, path]` 那个 query 只用于「打开时读一次」，由 `DocumentSurface` 的 `open` 副作用触发，读完即把内容交给本 store，之后不再跟随该 query 变化。

- [ ] **Step 4: 写编辑面的测试并实现**

创建 `frontend/src/features/workspace/document/DocumentSurface.test.tsx`：

```tsx
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";
import DocumentSurface from "./DocumentSurface";
import { installSentinelDictionary, sentinel } from "@app/i18n/test-helpers";
import { useDocumentSessionStore } from "@app/state/document-session";

const KEYS = ["notes.input_placeholder", "common.save", "common.saving", "common.saved", "common.error"];

describe("DocumentSurface", () => {
  beforeEach(() => {
    useDocumentSessionStore.getState().resetForTests();
    installSentinelDictionary(KEYS);
  });

  it("编辑写进会话 store（不进 query cache），并显示脏状态", () => {
    useDocumentSessionStore.getState().open("p1", "开篇.md", "正文");
    render(
      <QueryClientProvider client={new QueryClient()}>
        <DocumentSurface projectId="p1" path="开篇.md" />
      </QueryClientProvider>,
    );
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "正文（改）" } });
    expect(useDocumentSessionStore.getState().getActive()?.draft).toBe("正文（改）");
    expect(useDocumentSessionStore.getState().getActive()?.dirty).toBe(true);
  });

  it("Cmd/Ctrl+S 触发保存，且只保存一次（旧版 saveNote 的快捷键是 Ctrl/Cmd+S）", async () => {
    const save = vi.fn().mockResolvedValue({ revisionId: "rev-2" });
    useDocumentSessionStore.getState().open("p1", "开篇.md", "正文");
    useDocumentSessionStore.getState().edit("正文（改）");
    render(
      <QueryClientProvider client={new QueryClient()}>
        <DocumentSurface projectId="p1" path="开篇.md" save={save} />
      </QueryClientProvider>,
    );
    fireEvent.keyDown(screen.getByRole("textbox"), { key: "s", metaKey: true });
    await waitFor(() => expect(save).toHaveBeenCalledTimes(1));
    // 保存内容取自会话 draft，不是 DOM 里当下的值再读一遍（避免读到半截输入法合成）
    expect(save).toHaveBeenCalledWith("正文（改）");
    await waitFor(() => expect(useDocumentSessionStore.getState().getActive()?.status).toBe("saved"));
  });

  it("保存按钮在未编辑时禁用（脏才可保存）", () => {
    useDocumentSessionStore.getState().open("p1", "开篇.md", "正文");
    render(
      <QueryClientProvider client={new QueryClient()}>
        <DocumentSurface projectId="p1" path="开篇.md" />
      </QueryClientProvider>,
    );
    expect((screen.getByRole("button", { name: sentinel("common.save") }) as HTMLButtonElement).disabled).toBe(true);
  });
});
```

`DocumentSurface.tsx` 要点：

- 签名 `DocumentSurface({ projectId, path, save }: { projectId: string; path: string; save?: (content: string) => Promise<{ revisionId?: string | null }> })`。`save` 可选、默认走 `documentService.save(projectId, path, content)`——**注入点是为测试留的**，不要在组件里写死 fetch。
- `<textarea>` 为占位实现（**CM6 留给计划 6**，本切片只保证 draft/保存/状态机成立，文件头注释写明「编辑器行为差异清单是计划 6 的交付物」）。
- 状态 pill 复用 `@app/components/StatusPill`（tone：ready/saved → green、unsaved/saving → accent、error/unknown → red）；保存按钮文案按状态取 `common.save`/`common.saving`/`common.saved`，未脏时禁用；错误渲染成 `role="alert"`（不允许无文本说明的失败状态）。
- `Ctrl/Cmd+S`（`e.metaKey || e.ctrlKey`，**不要求** `!shiftKey`——旧版 `Ctrl+Shift+S` 也会保存）触发保存；保存内容取自会话 draft。
- 打开时 `pushState` 到 `/<逐段编码且去掉 .md 的路径>` 并调用 `expandFolderForNote(path)`；`popstate` 时按 `location.pathname` 重新打开（**这是设计 §10 Stage 2 的「浏览器前进后退与刷新恢复」在本切片的部分实现**：只恢复笔记与首页目录，媒体查看器与面板状态属后续计划，登记在覆盖台账里）。

- [ ] **Step 5: 运行测试与门禁**

Run: `npm --prefix frontend run test:unit:app` → 全绿
Run: `npm --prefix frontend run gate:app` → 退出码 0
Run: `npm --prefix frontend run test:browser:app -- --project=next --reporter=line` → 全绿

- [ ] **Step 6: 提交**

```bash
git add frontend/src/domain/editor-document* frontend/src/state/document-session* frontend/src/features/workspace/document
git commit -m "feat(app): 文档会话（reducer 搬运 + 会话 store + 占位编辑面）"
```

---
### Task 8: 首页网格

**Files:**

- Create: `frontend/src/features/workspace/homepage.ts`
- Create: `frontend/src/features/workspace/homepage.test.ts`
- Create: `frontend/src/features/workspace/HomeGrid.tsx`
- Create: `frontend/src/features/workspace/Breadcrumb.tsx`
- Create: `frontend/src/features/workspace/StatsBar.tsx`
- Create: `frontend/src/features/workspace/HomeGrid.test.tsx`
- Modify: `frontend/src/features/workspace/WorkspaceMain.tsx`

**Interfaces:**

- Consumes: Task 4 的 `getFolderNode` / `getFolderSortComparator`、Task 5 的 `useFolderTree`
- Produces：`homepageNotes(tree, folderPath)`、`homepageFolders(tree, folderPath)`、`homepageBreadcrumb(folderPath, rootLabel)`、`isAppEmpty(notes, folders)`、`HOMEPAGE_MAX_NOTES`、`HomeGrid`、`Breadcrumb`、`StatsBar`

- [ ] **Step 1: 写首页选择器的测试并实现**

创建 `frontend/src/features/workspace/homepage.test.ts`：

```ts
import { describe, expect, it } from "vitest";
import { HOMEPAGE_MAX_NOTES, homepageBreadcrumb, homepageFolders, homepageNotes, isAppEmpty } from "./homepage";
import { buildFolderTree } from "@app/domain/folder-tree";

const notes = [
  { path: "第一卷/开篇.md", name: "开篇", type: "note", folder: "第一卷" },
  { path: "第一卷/第一幕/冲突.md", name: "冲突", type: "note", folder: "第一卷/第一幕" },
  { path: "草稿.md", name: "草稿", type: "note" },
];
const folders = ["第一卷", "第一卷/第一幕", "空目录"];
const tree = buildFolderTree(notes, folders, { sortMode: "a-z", hideUnderscoreFolders: false });

describe("homepage 选择器", () => {
  it("根层只列根笔记与顶层目录，进入目录后列该目录的直接内容", () => {
    expect(homepageNotes(tree, "").map((n) => n.name)).toEqual(["草稿"]);
    expect(homepageNotes(tree, "第一卷").map((n) => n.name)).toEqual(["开篇"]);
    // 顶层目录含空目录，且按名称排序
    expect(homepageFolders(tree, "").map((f) => f.name)).toEqual(["第一卷", "空目录"]);
    expect(homepageFolders(tree, "第一卷").map((f) => f.name)).toEqual(["第一幕"]);
    // 目录卡片带 noteCount（递归计数）
    expect(homepageFolders(tree, "").find((f) => f.name === "第一卷")?.noteCount).toBe(2);
  });

  it("面包屑从根名开始逐级展开，路径逐段累积", () => {
    expect(homepageBreadcrumb("", "首页")).toEqual([{ name: "首页", path: "" }]);
    expect(homepageBreadcrumb("第一卷/第一幕", "首页")).toEqual([
      { name: "首页", path: "" },
      { name: "第一卷", path: "第一卷" },
      { name: "第一幕", path: "第一卷/第一幕" },
    ]);
  });

  it("空态判定：笔记与目录都为空", () => {
    expect(isAppEmpty([], [])).toBe(true);
    expect(isAppEmpty(notes, [])).toBe(false);
    expect(isAppEmpty([], folders)).toBe(false);
  });

  it("网格最多渲染 50 张笔记卡（旧版 HOMEPAGE_MAX_NOTES）", () => {
    expect(HOMEPAGE_MAX_NOTES).toBe(50);
  });
});
```

实现 `homepage.ts`：`homepageNotes`/`homepageFolders` **逐条对齐** `app.js:795-854` 的口径（根层取 `getFolderNode(tree, '')`，目录内取该节点的 `notes`/`children`，目录列表按名称小写排序，卡片数据只带 `{ name, path, noteCount }`）。

- [ ] **Step 2: 写 HomeGrid 的测试**

创建 `frontend/src/features/workspace/HomeGrid.test.tsx`：

```tsx
import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import HomeGrid from "./HomeGrid";
import { buildFolderTree } from "@app/domain/folder-tree";
import { installSentinelDictionary, sentinel } from "@app/i18n/test-helpers";

const KEYS = [
  "story.project_required", "story.project_entry_description", "homepage.no_notes_title",
  "homepage.no_notes_desc", "homepage.folder_empty", "homepage.title", "homepage.note_singular",
  "homepage.note_plural", "homepage.folder_singular", "homepage.folder_plural",
  "homepage.showing_notes", "toolbar.delete_note", "toolbar.delete_image", "common.delete",
  "app.tagline", "sidebar.new_button",
];
const notes = [{ path: "第一卷/开篇.md", name: "开篇", type: "note", folder: "第一卷" }];
const folders = ["第一卷"];
const tree = buildFolderTree(notes, folders, { sortMode: "a-z", hideUnderscoreFolders: false });

function renderGrid(overrides: Partial<Parameters<typeof HomeGrid>[0]> = {}) {
  const handlers = {
    onOpenFolder: vi.fn(),
    onOpenItem: vi.fn(),
    onDeleteNote: vi.fn(),
    onDeleteMedia: vi.fn(),
    onDeleteFolder: vi.fn(),
    onNewItem: vi.fn(),
    ...overrides,
  };
  render(
    <HomeGrid
      projectReady
      tree={tree}
      notes={notes}
      folders={folders}
      selectedFolder=""
      loading={false}
      handlers={handlers}
    />,
  );
  return handlers;
}

describe("HomeGrid", () => {
  beforeEach(() => installSentinelDictionary(KEYS));

  it("未就绪时只显示项目闸门态（不放网格）", () => {
    render(
      <HomeGrid projectReady={false} tree={{}} notes={[]} folders={[]} selectedFolder="" loading={false} handlers={{} as never} />,
    );
    expect(screen.getByText(sentinel("story.project_required"))).toBeTruthy();
    expect(screen.queryByText(sentinel("homepage.no_notes_title"))).toBeNull();
  });

  it("项目为空时显示欢迎态，不显示卡片网格", () => {
    render(
      <HomeGrid projectReady tree={{}} notes={[]} folders={[]} selectedFolder="" loading={false} handlers={{} as never} />,
    );
    expect(screen.getByText(sentinel("homepage.no_notes_desc"))).toBeTruthy();
  });

  it("网格态渲染目录卡与笔记卡；点目录进目录、点笔记打开", () => {
    const handlers = renderGrid();
    fireEvent.click(screen.getByRole("button", { name: /第一卷/ }));
    expect(handlers.onOpenFolder).toHaveBeenCalledWith("第一卷");
    fireEvent.click(screen.getByRole("button", { name: /开篇/ }));
    expect(handlers.onOpenItem).toHaveBeenCalledWith("第一卷/开篇.md", "note");
  });

  it("目录卡在网格态显示删除按钮，笔记卡的删除按类型分流", () => {
    const handlers = renderGrid();
    fireEvent.click(screen.getByLabelText(sentinel("common.delete")));
    expect(handlers.onDeleteFolder).toHaveBeenCalledWith("第一卷", "第一卷");
    // 笔记在目录里，返回根层才能看到笔记卡
    const inFolder = renderGrid({ selectedFolder: "第一卷" });
    fireEvent.click(screen.getAllByLabelText(sentinel("toolbar.delete_note")).at(-1)!);
    expect(inFolder.onDeleteNote).toHaveBeenCalledWith("第一卷/开篇.md", "开篇");
  });

  it("统计条用单复数 key 显示笔记与目录数", () => {
    renderGrid();
    expect(screen.getByText(new RegExp(sentinel("homepage.note_singular")))).toBeTruthy();
  });
});
```

- [ ] **Step 3: 实现 HomeGrid / Breadcrumb / StatsBar**

要点（同样逐条对应 `index.html:8953-9168` 的 `BI-` 行）：

- 四态互斥：`!projectReady` → 闸门态（唯一创建入口）；`projectReady && !loading && isAppEmpty` → 欢迎态；`projectReady && !isAppEmpty` → 网格态；`projectReady && 当前目录为空` → 目录空态。各态的空态图形用 `@app/design/icons`（`aria-hidden`），不要用 emoji 字形（旧版是 🧭 与内联 SVG）。
- 网格：`grid grid-cols-2 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5 gap-2 sm:gap-4`；卡片 class 含 `homepage-card`。
- 目录卡：名称 + `noteCount` + 单复数文案；删除按钮 `aria-label={t("common.delete")}`；点击卡进目录。
- 笔记卡：名称；删除按钮按类型取 `toolbar.delete_note` / `toolbar.delete_drawing` / `toolbar.delete_image`；**媒体卡的「打开」在本切片不实现**（媒体查看器属计划 6）——点击媒体卡**不发请求**，并在 coverage 文件登记为延迟项；删除仍可用。
- 统计条：`homepage.note_singular`/`note_plural`、`folder_singular`/`folder_plural`，右侧「新建」按钮（`sidebar.new_button`）。
- 超过 50 条显示 `homepage.showing_notes`（带 `{ shown, total }`）+ 不渲染余下卡片。
- 面包屑：`homepage.title` 作根名；分隔符 `/`；当前目录 `font-weight: 600` + accent 色。
- 进入目录/回首页都 `pushState({ homepageFolder }, "", "/")`（`app.js:14992-15046` 的两条路径：`goToHomepageFolder` 与 `goHome`，后者还清 undo/redo —— 撤销栈属计划 6，本切片只清文档会话）。

- [ ] **Step 4: 运行测试**

Run: `npm --prefix frontend run test:unit:app -- homepage HomeGrid`
Expected: **9 passed**

- [ ] **Step 5: 提交**

```bash
git add frontend/src/features/workspace
git commit -m "feat(app): 首页网格、面包屑与统计条"
```

---

### Task 9: Quick Switcher

**Files:**

- Create: `frontend/src/domain/quick-switcher.ts`
- Create: `frontend/src/domain/quick-switcher.test.ts`
- Create: `frontend/src/features/workspace/QuickSwitcher.tsx`
- Create: `frontend/src/features/workspace/QuickSwitcher.test.tsx`
- Create: `frontend/src/shell/use-global-shortcuts.ts`
- Create: `frontend/src/shell/use-global-shortcuts.test.ts`
- Modify: `frontend/src/shell/AppShell.tsx`

**Interfaces:**

- Consumes: Task 3 的 `useNotesQuery`、Task 1 的 `ui-store`、Task 8 的首页导航
- Produces：`filterQuickSwitcher(notes, query, limit?)`、`QUICK_SWITCHER_LIMIT`、`QuickSwitcher`、`useGlobalShortcuts()`

- [ ] **Step 1: 写过滤器的测试并实现**

创建 `frontend/src/domain/quick-switcher.test.ts`：

```ts
import { describe, expect, it } from "vitest";
import { QUICK_SWITCHER_LIMIT, filterQuickSwitcher } from "./quick-switcher";

const notes = [
  { path: "第一卷/开篇.md", name: "开篇", type: "note" },
  { path: "第一卷/第二幕.md", name: "第二幕", type: "note" },
  { path: "图/开篇.png", name: "开篇", type: "image" },
  ...Array.from({ length: 12 }, (_, index) => ({ path: `批量/${index}.md`, name: `批量${index}`, type: "note" })),
];

describe("filterQuickSwitcher", () => {
  it("只列笔记，不列图片（同名图片不得混进来）", () => {
    expect(filterQuickSwitcher(notes, "开篇").map((n) => n.path)).toEqual(["第一卷/开篇.md"]);
  });

  it("空查询返回列表前 10 条——**不是**按修改时间排序的「最近」", () => {
    expect(QUICK_SWITCHER_LIMIT).toBe(10);
    const result = filterQuickSwitcher(notes, "");
    expect(result).toHaveLength(10);
    expect(result[0].path).toBe("第一卷/开篇.md");
  });

  it("名称与路径都参与匹配，大小写不敏感，最多 10 条", () => {
    expect(filterQuickSwitcher(notes, "第二幕").map((n) => n.name)).toEqual(["第二幕"]);
    expect(filterQuickSwitcher(notes, "第一卷").map((n) => n.path)).toContain("第一卷/开篇.md");
    expect(filterQuickSwitcher(notes, "批量")).toHaveLength(10);
    expect(filterQuickSwitcher(notes, "不存在")).toEqual([]);
  });
});
```

实现 `quick-switcher.ts`：逐条对齐 `app.js:14453-14467`。

> **实测发现（必须写进报告的偏离清单）：** 旧版 `openQuickSwitcher`（`app.js:14433-14444`）用 `this.allNotes || []` 填初始结果，而 `allNotes` **在全仓库不存在**——所以那个字段恒为空数组，初始结果实际上是靠 `index.html:10542-10608` 的 `x-effect` 调 `filterQuickSwitcher('')` 填的。同时 `quick_switcher.recent_hint` 的文案叫「最近」，而 `filterQuickSwitcher('')` 返回的是 `notes` **数组前 10 条**（不是按修改时间排序）。新版**保留**这个语义（搬运纪律），并在收口记录里登记为已知偏离：「最近」实为列表前 10 条，真正的最近修改排序需要新行为，不在本切片。

- [ ] **Step 2: 写 QuickSwitcher 组件的测试**

创建 `frontend/src/features/workspace/QuickSwitcher.test.tsx`：

```tsx
import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import QuickSwitcher from "./QuickSwitcher";
import { installSentinelDictionary, sentinel } from "@app/i18n/test-helpers";

const KEYS = [
  "quick_switcher.placeholder", "quick_switcher.no_results", "quick_switcher.recent_hint",
  "quick_switcher.navigate", "quick_switcher.open", "quick_switcher.close",
];
const notes = [
  { path: "第一卷/开篇.md", name: "开篇", type: "note", folder: "第一卷" },
  { path: "第二幕.md", name: "第二幕", type: "note" },
];

describe("QuickSwitcher", () => {
  beforeEach(() => installSentinelDictionary(KEYS));

  it("输入框自动聚焦、结果行带 data-quick-switcher-item", () => {
    const { container } = render(<QuickSwitcher notes={notes} onSelect={vi.fn()} onClose={vi.fn()} />);
    expect(document.activeElement).toBe(container.querySelector("#quickSwitcherInput"));
    expect(container.querySelectorAll("[data-quick-switcher-item]")).toHaveLength(2);
    // 选中项有 .quick-switcher-selected 钩子（旧版是测试专用钩子，无 CSS 规则）
    expect(container.querySelector(".quick-switcher-selected")).toBeTruthy();
  });

  it("无查询时显示「最近」提示；有查询无结果时显示空态", () => {
    const { container } = render(<QuickSwitcher notes={notes} onSelect={vi.fn()} onClose={vi.fn()} />);
    expect(container.textContent).toContain(sentinel("quick_switcher.recent_hint"));
    fireEvent.change(container.querySelector("#quickSwitcherInput")!, { target: { value: "不存在" } });
    expect(container.textContent).toContain(sentinel("quick_switcher.no_results"));
  });

  it("ArrowDown/ArrowUp 移动选中项（不越界），Enter 打开选中项，Escape 关闭", () => {
    const onSelect = vi.fn();
    const onClose = vi.fn();
    const { container } = render(<QuickSwitcher notes={notes} onSelect={onSelect} onClose={onClose} />);
    const input = container.querySelector("#quickSwitcherInput")!;
    fireEvent.keyDown(input, { key: "ArrowDown" });
    fireEvent.keyDown(input, { key: "ArrowDown" }); // 已在末条，不再下移
    fireEvent.keyDown(input, { key: "ArrowUp" });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(onSelect).toHaveBeenCalledWith("第一卷/开篇.md");
    expect(onClose).toHaveBeenCalled();
    fireEvent.keyDown(input, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(2);
  });

  it("鼠标悬停切换选中项（旧版 @mouseenter 语义）", () => {
    const { container } = render(<QuickSwitcher notes={notes} onSelect={vi.fn()} onClose={vi.fn()} />);
    const rows = container.querySelectorAll("[data-quick-switcher-item]");
    fireEvent.mouseEnter(rows[1]);
    fireEvent.keyDown(container.querySelector("#quickSwitcherInput")!, { key: "Enter" });
    expect(rows[1].className).toContain("quick-switcher-selected");
  });

  it("点击遮罩关闭（@click.self），点击卡片本身不关闭", () => {
    const onClose = vi.fn();
    const { container } = render(<QuickSwitcher notes={notes} onSelect={vi.fn()} onClose={onClose} />);
    fireEvent.click(container.firstElementChild!);
    expect(onClose).toHaveBeenCalledTimes(1);
    fireEvent.click(container.querySelector("#quickSwitcherInput")!);
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});
```

- [ ] **Step 3: 实现 QuickSwitcher 与全局快捷键**

`QuickSwitcher.tsx` 要点：根 `fixed inset-0 z-[1200] items-start justify-center pt-24`（**顶部对齐**，与居中模态不同）+ `@click.self` 关闭 + Escape 关闭；卡片 `max-w-lg`；输入框 `#quickSwitcherInput`（`aria-label` 用 `quick_switcher.placeholder`）；结果容器 `#quickSwitcherResults`；行 `data-quick-switcher-item` + `:title=path` + 行首 `Page` 图标（`aria-hidden`）+ 名称 + 目录（次级、有目录才渲染）；页脚 `↑↓` / `↵` / `esc` **保持文字**（键盘提示） + 三个 key 文案。

`use-global-shortcuts.ts` 要点：注册**唯一**一处 `keydown` 监听（旧版有两处独立监听，本切片只需要这一处），按 `app.js:1141-1294` 的语义实现本切片相关的四条：

| 组合 | 行为 | 归属 |
| --- | --- | --- |
| `Ctrl/Cmd + S` | 保存当前文档（绘画保存属计划 6） | 本任务 |
| `Ctrl/Cmd + Alt + P` | 打开 Quick Switcher | 本任务 |
| `Ctrl/Cmd + Alt + N` | 新建笔记（走 `openNameModal('note')`，落点由 `inferredNewItemTargetFolder` 决定） | 本任务 |
| `Ctrl/Cmd + Alt + F` | 新建文件夹 | 本任务 |

**`Ctrl/Cmd + K` 不是 Quick Switcher**：旧版 `index.html:10542` 的注释写「Ctrl+K」，但实际绑定是 `Cmd/Ctrl+Alt+P`（`app.js:1156`），而 `Ctrl/Cmd+K` 是编辑器内的插入链接（`app.js:1277`）。**以代码为准**，并写进收口记录的偏离清单（D5）。

**本任务必须收掉 `Ctrl/Cmd + S` 的重复绑定（Task 7 评审实测的风险）。** Task 7 的 `DocumentSurface` 已经把 Ctrl/Cmd+S 绑在**它自己的 textarea** 上；本任务再注册一处全局监听，就会出现「一次按键两次保存」——**两次 POST 是新版独有、旧版没有的请求序列差异**，oracle 会报出来。旧版只有**一处**全局监听（`app.js:1141-1145`），编辑器并不自己绑。
处置（二选一，明确选一个并写进报告）：
- ① **全局监听是唯一绑定**，把 `DocumentSurface` 里那处移除（更贴旧版：全局监听在编辑器未聚焦时也保存）；
- ② 保留编辑面绑定 + 全局监听用 `event.defaultPrevented` 跳过。
推荐 ①，并补一条用例：**焦点在编辑器内按一次 Ctrl/Cmd+S，只发出一次 `POST`**；另补一条「焦点不在编辑器内（例如在树或工具栏上）按 Ctrl/Cmd+S 也能保存」（旧版是全局的，这正是 Task 7 眼下缺的行为）。

- [ ] **Step 4: 运行测试**

Run: `npm --prefix frontend run test:unit:app -- quick-switcher QuickSwitcher use-global-shortcuts`
Expected: 全绿（快捷键的测试用 `renderHook` + 派发 `KeyboardEvent`，断言 `Ctrl+Alt+P` 打开模态、`Ctrl+K` **不**打开）

- [ ] **Step 5: 提交**

```bash
git add frontend/src/domain/quick-switcher* frontend/src/features/workspace/QuickSwitcher* frontend/src/shell
git commit -m "feat(app): Quick Switcher 与全局快捷键（Ctrl+Alt+P，不是 Ctrl+K）"
```

---
### Task 10: oracle 补齐与 legacy 基线机制（硬要求 ②③）

**Files:**

- Modify: `frontend/browser-tests/oracle-workspace.spec.mjs`（含「旧版一侧排除 react/ 迁移层」与事件驱动的网络静默等待）
- Create: `frontend/scripts/verify-legacy-baseline.mjs`
- Modify: `frontend/package.json`（新增 `verify:legacy-baseline` 脚本；**不得**新增 `scripts/*.test.mjs`）

**Interfaces:**

- Consumes: Task 3 的 oracle 脚手架与 `request-trace.mjs`
- Produces：`classifyFailure(failure)`、`summarize(runs)`（两者都是可被 `--self-test` 覆盖的纯函数）、`npm --prefix frontend run verify:legacy-baseline`

- [ ] **Step 1: 补齐 oracle 用例**

在 `oracle-workspace.spec.mjs` 里按下面的清单逐个加用例（共用 `bothSides` 与两侧 context，种子数据已在 `beforeAll` 建好）。**每条用例的 `notYetMigrated` 必须逐条具名**，格式见 Task 3 Step 12 的分诊表。

| 用例 | 动作 | 预期两侧共同的请求 |
| --- | --- | --- |
| 切换项目 | 门禁/项目块里选择另一个项目（Task 3 已落） | `GET /api/notes` 等按新 `project_id` |
| 创建项目 | 项目创建器填三个字段 → 提交 | `POST /api/story/projects` → 随后按新项目取数 |
| 删除项目 | 项目块删除 → 确认 | `DELETE /api/story/projects/{id}` → `GET /api/story/projects` |
| 打开一条笔记 | 点击笔记行 | `GET /api/notes/{path}` |
| 编辑并保存 | 改文本 → `Ctrl/Cmd+S` | **两侧都必须恰好 2 次 `POST /api/notes/{path}`**：手动那次 + 约 1 秒后的防抖那次（旧版 `Ctrl+S` 不取消已排队的 `setTimeout`，新版刻意照抄）。静默窗口必须大于 autosaveDelay，否则会截断第二次 |
| 新建笔记 | 命名模态输入 → 创建 | `POST /api/notes/{path}` → `GET /api/notes/{path}` |
| 重命名笔记 | **本切片做不成 oracle 用例（具名缺口，见下）** | 旧版：`POST /api/notes/{新}` → `DELETE /api/notes/{旧}` |
| 删除笔记 | 行尾删除 → 确认 | `DELETE /api/notes/{path}` |
| 新建文件夹 | 命名模态 → 创建 | `POST /api/folders` |
| 重命名文件夹 | 改名 → 提交 | `POST /api/folders/rename` |
| 删除文件夹 | 删除 → 确认 | `DELETE /api/folders/{整段转义}` |
| 拖拽移动笔记 | 把笔记拖到根拖拽区 | `POST /api/notes/move` |
| 首页网格删除笔记 | 首页笔记卡删除 → 确认 | `DELETE /api/notes/{path}` |

**用例之间的状态恢复：** oracle 用例共享两个 context，因此任何改变「活动项目」的用例（创建、删除、切换）必须在**自己的用例末尾**把活动项目切回种子项目，否则后续用例会在另一个项目上执行、`{PROJECT}` 归一化也会失准。做法：用例结束时用同一个动作（门禁/项目块下拉）选回自己的种子项目，并等网络落定。**这条不做成 fixture**：显式写在用例里，读代码的人才能看到顺序依赖。

**⚠️ 具名缺口：重命名笔记在本切片无法做成 oracle 用例（Task 10 评审实测）。** 新版`DocumentSurface` 还是占位 textarea，**没有任何重命名控件**，`useRenameNote` 也没有 UI 调用方 → 无从在**新版**一侧触发这个动作，而 oracle 的动作必须在两侧都成立。因此本切片对**重命名写入路径**（`POST {新}` + `DELETE {旧}`）**零 oracle 覆盖**，只有服务层的请求序列单测覆盖它。**处置**：在 spec 注释、`behavior-coverage.md` 与收口记录里逐条登记该缺口与关闭判据（**计划 6 接上重命名控件时补上这条用例**）；**不得**把 `POST /api/notes/{新}` 塞进未迁移清单（那是把在范围内的路径伪装成「尚未迁移」）。

**两类动作不进 oracle，必须写明理由（不得假装已覆盖）：**

1. **无请求的动作**（展开/折叠目录、切排序、进目录、全展开/全折叠）——oracle 只比对请求序列，无请求的动作在 oracle 里没有可断言对象，它们的覆盖来源是 `next-*.spec.mjs` 的 DOM 断言与组件测试。
2. **首页网格的「打开」**——同因；由组件测试与 `next-*` 断言覆盖。

**拖拽的实现要求：** 两侧都必须用**真实**拖拽（Playwright 的 `locator.dragTo()`，它会派发 HTML5 drag 事件），不要用 `page.evaluate` 手工合成。拖拽的 MIME 是 `text/storyide-path` / `text/storyide-kind`（隐性契约，旧版与新版必须一致，否则两版互拖会失败）。

**定位符的选择规则（Task 5 + Task 8 两轮评审实测，合并成一条）：** 用例的每个动作都要在**两侧都能命中**，或者显式按侧分支。两条实测约束：
- 新版给首页卡片加了 `role="button"`/`aria-label`/`data-path`，而**旧版的卡片没有任何角色**；新版的面包屑是 `<button>` + `aria-current`，旧版是 `<span>`。→ **共用脚本不要用 `getByRole('button', {name})` 定位卡片/面包屑**，用 `.homepage-card`、`[data-path]` 或文本；确需按角色时按侧分支写。
- **旧版渲染媒体卡会发一条 `/api/media/<path>?project_id=…` 请求**（`index.html:9962` 的 `<img src=…>`），而新版刻意不发（本切片不实现媒体查看器）。**任何渲染到媒体卡的用例都必须把该请求逐字具名登记进该用例的未迁移清单**，否则会红在 `onlyInLegacy`。

**定位符必须**精确**或按路径限定（Task 5 评审实测的浏览器语义）：** 笔记行是 `role="button"`，其可访问名与内嵌删除按钮的名字是**包含**关系（删除按钮的名字是「删除文件：<笔记名>」）。Playwright 的 role 引擎在未给 `exact: true` 时会**把 `=` 放宽成 `*=`**，于是 `getByRole("button", { name: "草稿" })` 会同时命中行与删除按钮 → 严格模式违规，而旧版的行是普通 `<div>`，只命中一个。因此本计划与后续计划的用例一律：`getByRole("button", { name: "草稿", exact: true })`，或直接用 `.note-item[data-path='…']` / `.folder-item[data-path='…']` 限定。**单测看不见这个**：jsdom 的 `dom-accessibility-api` 递归时会跳过嵌套控件。

**D1 的例外必须显式登记：** 「拖拽已展开的文件夹」这条在旧版是**静默失败**（`app.js:10519` 调用不存在的 `saveExpandedFolders()`，抛 `TypeError`，`POST /api/folders/move` 不发出）。新版会真的移动。因此该用例**不允许**把 `POST /api/folders/move` 放进未迁移清单来「对齐」——正确做法是：把这条差异作为**有意修复**写进用例注释与收口记录，并让该动作的断言只检查「新版发了 move、旧版没发」（即把它拆成一条独立断言，不走 `bothSides` 的零差异断言）。**这是本切片唯一允许的「两侧序列不同」情形**，必须在报告的偏离清单里逐条出现。

- [ ] **Step 2: 写基线机制脚本**

创建 `frontend/scripts/verify-legacy-baseline.mjs`：

```js
#!/usr/bin/env node
// legacy 基线稳定性验证：跑 N 次 --project=legacy，把失败按**已知签名**分类，输出一张表。
//
// 为什么需要机制而不是原则：把 expect.timeout 从 5s 提到 15s 之后仍然抖动
// （72/2、74/0、74/0、73/1、74/0、73/1、74/0），而其中一次根本不是超时——是 strict mode
// 违规：React 的 DocumentEditor 与旧版 textarea 同 id 并存满 15 秒。那是「两套运行时」
// 这个根因在冻结基准里留下的痕迹，加时间修不好。
//
// 判定口径（所有者确认）：74 个用例，允许至多 1 个**需人工确认的环境性失败**；
// 出现任意「可疑」即失败，必须人工分诊。**不设 retries**——重试会把真实 oracle 差异
// 一起吞掉，而 oracle 是本项目唯一的客观验收手段。
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const frontendRoot = fileURLToPath(new URL("..", import.meta.url));
const repoRoot = fileURLToPath(new URL("../..", import.meta.url));
const TOTAL_EXPECTED = 74;

/**
 * 按已知签名给一条失败定性。
 *
 * `environmental` 只有两种签名，两种都有实测依据；其余一律 `suspicious`——
 * 「可疑」必须人工确认，不允许自动放行。
 */
export function classifyFailure(failure) {
  const text = `${failure.title}\n${failure.error}`;
  if (/strict mode violation/.test(text) && /#note-editor/.test(text)) {
    return {
      kind: "environmental",
      reason: "双运行时痕迹：React DocumentEditor 与旧版 Alpine textarea 同 id 并存（根因残留）",
    };
  }
  if (
    /Timeout \d+ms exceeded while waiting on the predicate/.test(text)
    && String(failure.file ?? "").includes("agent-harness-rebuild")
  ) {
    return { kind: "environmental", reason: "负载竞态：expect.poll 用满超时" };
  }
  return { kind: "suspicious", reason: "未命中已知签名，必须人工确认为真实差异" };
}

/** 从 Playwright 的 JSON report 里抽出失败用例（递归走 suites）。 */
export function collectFailures(report) {
  const failures = [];
  const walk = (suite) => {
    for (const spec of suite.specs ?? []) {
      if (spec.ok) continue;
      const error = spec.tests
        ?.flatMap((test) => test.results ?? [])
        ?.flatMap((result) => result.errors ?? [])
        ?.map((item) => item.message ?? "")
        ?.join("\n") ?? "";
      failures.push({ file: spec.file ?? "", title: spec.title ?? "", error });
    }
    for (const child of suite.suites ?? []) walk(child);
  };
  for (const suite of report.suites ?? []) walk(suite);
  return failures;
}

/** 汇总判定：≥2 次干净且无「可疑」→ 通过。 */
export function summarize(runs) {
  const cleanRuns = runs.filter((run) => run.failures.length === 0).length;
  const suspicious = runs.flatMap((run, index) =>
    run.failures
      .map((failure) => ({ run: index + 1, ...classifyFailure(failure), failure }))
      .filter((entry) => entry.kind === "suspicious"),
  );
  const environmental = runs.flatMap((run, index) =>
    run.failures
      .map((failure) => ({ run: index + 1, ...classifyFailure(failure), failure }))
      .filter((entry) => entry.kind === "environmental"),
  );
  const pass = cleanRuns >= 2 && suspicious.length === 0;
  return { pass, cleanRuns, environmental, suspicious };
}

const SELF_TEST_CASES = [
  {
    name: "strict mode + #note-editor → environmental",
    failure: { file: "storyide-rebuild.spec.mjs", title: "打开章节", error: "strict mode violation: locator('#note-editor') resolved to 2 elements" },
    expect: "environmental",
  },
  {
    name: "poll 超时 + agent-harness-rebuild → environmental",
    failure: { file: "agent-harness-rebuild.spec.mjs", title: "滚动历史", error: "Timeout 15000ms exceeded while waiting on the predicate" },
    expect: "environmental",
  },
  {
    name: "别的文件里的 polling 超时 → suspicious（不因为文案相似就放行）",
    failure: { file: "storyide-rebuild.spec.mjs", title: "x", error: "Timeout 15000ms exceeded while waiting on the predicate" },
    expect: "suspicious",
  },
  {
    name: "请求序列差异 → suspicious",
    failure: { file: "oracle-workspace.spec.mjs", title: "打开笔记", error: "旧版有、新版没有的请求：/api/notes/开篇.md" },
    expect: "suspicious",
  },
];

function runSelfTest() {
  let failed = 0;
  for (const testCase of SELF_TEST_CASES) {
    const actual = classifyFailure(testCase.failure).kind;
    const ok = actual === testCase.expect;
    console.log(`${ok ? "ok" : "FAIL"}  ${testCase.name}（期望 ${testCase.expect}，实际 ${actual}）`);
    if (!ok) failed += 1;
  }
  const cleanRuns = summarize([
    { failures: [] },
    { failures: [] },
    { failures: [{ ...SELF_TEST_CASES[0].failure }] },
  ]);
  const gateOk = cleanRuns.pass === true && cleanRuns.cleanRuns === 2;
  console.log(`${gateOk ? "ok" : "FAIL"}  summarize 判定：2 次干净 + 1 次环境性 → 通过`);
  if (!gateOk) failed += 1;
  process.exitCode = failed === 0 ? 0 : 1;
}

function runOnce(runIndex) {
  // 测量前必须清干净：残留的半截测试库会造成测试间污染，产生假失败。
  rmSync(join(repoRoot, ".playwright-data"), { recursive: true, force: true });
  const outputDir = mkdtempSync(join(tmpdir(), "storyide-baseline-"));
  const reportPath = join(outputDir, "report.json");
  try {
    execFileSync(
      "npx",
      ["playwright", "test", "--config", "playwright.config.mjs", "--project=legacy", "--reporter=json"],
      {
        cwd: frontendRoot,
        stdio: ["ignore", "ignore", "inherit"],
        env: { ...process.env, PLAYWRIGHT_JSON_OUTPUT_NAME: reportPath },
      },
    );
  } catch {
    // 非零退出是预期内的：失败信息在 JSON 报告里。
  }
  const report = JSON.parse(readFileSync(reportPath, "utf8"));
  rmSync(outputDir, { recursive: true, force: true });
  return { index: runIndex, failures: collectFailures(report), stats: report.stats ?? {} };
}

function main() {
  if (process.argv.includes("--self-test")) {
    runSelfTest();
    return;
  }
  const runsArg = process.argv.indexOf("--runs");
  const runs = runsArg === -1 ? 3 : Number(process.argv[runsArg + 1]);
  // 重建冻结基线：磁盘上遗留的产物可能与源码不一致。
  execFileSync("npm", ["run", "build"], { cwd: frontendRoot, stdio: "inherit" });

  const results = [];
  for (let index = 1; index <= runs; index += 1) results.push(runOnce(index));

  console.log("\n| 次 | passed | failed | 失败分类 |");
  console.log("| --- | --- | --- | --- |");
  results.forEach((run) => {
    const passed = run.stats.expected ?? "?";
    const failed = run.failures.length;
    const kinds = run.failures.map((failure) => classifyFailure(failure).kind).join("、") || "—";
    console.log(`| ${run.index} | ${passed} | ${failed} | ${kinds} |`);
  });

  const verdict = summarize(results);
  for (const entry of [...verdict.environmental, ...verdict.suspicious]) {
    console.log(`- run ${entry.run}：${entry.kind} —— ${entry.reason}（${entry.failure.title}）`);
  }
  console.log(
    `\n判定：${verdict.pass ? "通过" : "失败"}（干净 ${verdict.cleanRuns}/${results.length} 次，`
      + `环境性 ${verdict.environmental.length}，可疑 ${verdict.suspicious.length}；共 ${TOTAL_EXPECTED} 个用例）`,
  );
  if (!verdict.pass) {
    console.log("出现「可疑」时必须人工分诊：先单独重跑该用例，再判断是环境抖动还是真实差异。");
    process.exitCode = 1;
  }
}

if (process.argv[1] && process.argv[1].endsWith("verify-legacy-baseline.mjs")) main();
```

在 `frontend/package.json` 的 `scripts` 中加：

```json
    "verify:legacy-baseline": "node scripts/verify-legacy-baseline.mjs",
```

- [ ] **Step 3: 先跑自检，再跑真实基线**

Run: `node frontend/scripts/verify-legacy-baseline.mjs --self-test`
Expected: 5 行 ok，退出码 0

Run: `npm --prefix frontend run verify:legacy-baseline`
Expected: 输出表格 + 判定。**把这张表逐字抄进收口记录**（它是硬要求 ③ 的交付物）。

**测量前必须确认 4173 没有被孤儿占用（Task 3 实测踩到）。** `playwright.config.mjs` 的 `reuseExistingServer: !process.env.CI` 会让 Playwright **静默复用**任何已经在 4173 上监听的进程——若那是排查期间留下的探针后端，测到的就不是你要测的那份代码（实测表现：legacy 假失败 73/1，杀掉孤儿后回到 74/0）。`verify-legacy-baseline.mjs` 在第一次运行前应探测 4173：有监听就必须**以明确的中文错误退出**（提示先杀掉占用进程），而不是继续测。

- [ ] **Step 4: 记录 CI 覆盖边界**

在 `oracle-workspace.spec.mjs` 顶部注释与收口记录里都写清：

> **CI 覆盖范围（实测更正，务必读全）**：`.github/workflows/quality.yml` 会**缓存或生成字体载荷**（字体缓存键取自 `fetch-cjk-font.py`），随后跑 `gate:app`（含 `build:app`）并**不加 project 过滤**地跑 `test:browser` —— 该 workflow 的注释明确写着「载荷已就绪，故两个 project 全跑：legacy 与 next（新版 shell / 设计守卫 / **oracle 对照**）」。**因此 oracle 在 CI 里会跑，且「CI 绿」包含它的通过**；CI 里 oracle 变红是**真实信号**，不得当成基础设施噪声。
> **本地例外**：本机或任何**没有**字体载荷的环境里，`hasFontPayload` 守卫会跳过 next 的 dev server，此时 next/oracle 根本不会启动 → 那种情况下的「绿」**不**包含 oracle，必须显式说明。本计划早期版本曾沿用「CI 不覆盖 next」的旧结论，那句已随字体缓存上线失效（`dac8b12`）。

- [ ] **Step 5: 提交**

```bash
git add frontend/browser-tests/oracle-workspace.spec.mjs frontend/scripts/verify-legacy-baseline.mjs frontend/package.json
git commit -m "test(app): 补齐 oracle 工作区用例与 legacy 基线稳定性机制"
```

---

### Task 11: 收口（行为清单覆盖机制、冻结核对与阶段记录）

**Files:**

- Create: `frontend/scripts/slice-map.mjs`
- Modify: `frontend/scripts/extract-alpine-inventory.mjs`
- Modify: `docs/implementation/behavior-inventory.md`（脚本重跑生成）
- Create: `docs/implementation/behavior-coverage.md`
- Modify: `docs/implementation/behavior-contracts.md`（只增）
- Create: `docs/implementation/react-rewrite-plan-2.md`
- Modify: `docs/superpowers/specs/2026-09-19-react-rewrite-design.md`（§10 表加链接）

**Interfaces:**

- Consumes: 本计划全部产出（每个 Task 的 `task-N-report.md` 里的覆盖来源是填写台账的输入）
- Produces：`SLICE_MAP` / `UNASSIGNED_EXPECTED` / `sliceOfLine`（`frontend/scripts/slice-map.mjs`）、`extract-alpine-inventory.mjs --check`、`docs/implementation/behavior-coverage.md`、`docs/implementation/react-rewrite-plan-2.md`

- [ ] **Step 1: 建切片表**

创建 `frontend/scripts/slice-map.mjs`。**数组顺序即优先级仲裁顺序**（先命中者胜）：

```js
// 切片表：`BI-` 行的归属。
//
// **数组顺序 = 优先级仲裁顺序，先命中者胜。** 项目切换的三段物理上嵌套在别的区间里
// （`#legacy-story-project-setup`(5418-5444) 落在 `#story-workspace`(5379-6021) 内，
// `#story-project-gate`(6530-6558) 与 `story-context-rail` 项目块(6616-6632) 落在
// 上下文抽屉(6484-6840) 内），因此它们必须排在宿主区间**之前**。
//
// `expected` 是本切片声明的条数（由计划 2 的切片设计给出，并已用生成物独立复算过一次：
// 347 + 1828 + 12 = 2187）。`--check` 会断言实际生成结果与它一致——`index.html` 是冻结的，
// 一旦不等就说明区间表或提取口径被改动了。
export const SLICE_MAP = [
  // ── 计划 2：工作区与文件树（含三段高优先级的项目切换） ──
  { slice: "plan-2-workspace", label: "项目创建器表单", ranges: [[5418, 5444]], expected: 18 },
  { slice: "plan-2-workspace", label: "项目门禁 select", ranges: [[6530, 6558]], expected: 20 },
  { slice: "plan-2-workspace", label: "story-context-rail 项目块", ranges: [[6616, 6632]], expected: 12 },
  { slice: "plan-2-workspace", label: "移动端遮罩+侧栏+icon rail", ranges: [[6899, 7205]], expected: 47 },
  { slice: "plan-2-workspace", label: "侧栏面板 + FILES PANEL", ranges: [[7207, 7430]], expected: 62 },
  { slice: "plan-2-workspace", label: "侧栏宽度拖拽把手", ranges: [[8723, 8731]], expected: 4 },
  { slice: "plan-2-workspace", label: "首页网格", ranges: [[8953, 9168]], expected: 50 },
  { slice: "plan-2-workspace", label: "新建下拉", ranges: [[10228, 10318]], expected: 23 },
  { slice: "plan-2-workspace", label: "模板选择模态", ranges: [[10319, 10404]], expected: 21 },
  { slice: "plan-2-workspace", label: "命名/重命名/确认模态", ranges: [[10406, 10541]], expected: 44 },
  { slice: "plan-2-workspace", label: "Quick Switcher", ranges: [[10542, 10608]], expected: 22 },
  { slice: "plan-2-workspace", label: "移动端底部标签栏（部分覆盖）", ranges: [[10794, 10889]], expected: 24 },
  // ── 后续计划 ──
  // 注意 `expected` 是**仲裁之后**的条数：下面这两段各自被前面三条 plan-2 区间挖掉了
  // 18 条与 32 条，所以是 414 与 173，而不是区间原始条数 432 与 205。
  { slice: "plan-3-story", label: "故事工作区", ranges: [[5379, 6021]], expected: 414 },
  { slice: "plan-5-agent", label: "Agent 抽屉", ranges: [[6023, 6483]], expected: 171 },
  { slice: "plan-3-story", label: "上下文抽屉主体", ranges: [[6484, 6840]], expected: 173 },
  { slice: "plan-4-settings", label: "Zen 退出 + Toast", ranges: [[6841, 6898]], expected: 15 },
  { slice: "plan-3-story", label: "故事侧栏面板群", ranges: [[7432, 7699]], expected: 171 },
  { slice: "plan-4-settings", label: "搜索/标签/大纲/反链/共享", ranges: [[7700, 8035]], expected: 97 },
  { slice: "plan-4-settings", label: "设置面板", ranges: [[8036, 8719]], expected: 328 },
  { slice: "plan-3-story", label: "主内容区容器 + 图谱 overlay", ranges: [[8733, 8952]], expected: 105 },
  { slice: "plan-6-editor", label: "编辑器区 / 媒体 / 统计条", ranges: [[9170, 10227]], expected: 298 },
  { slice: "plan-4-settings", label: "Share Modal", ranges: [[10609, 10793]], expected: 56 },
];

/** 未归属（无对应物）的基线：`<body x-data>` + Main Container 头部 + 库加载遮罩。 */
export const UNASSIGNED_EXPECTED = {
  count: 12,
  ids: [
    "BI-0674", "BI-0898", "BI-1886", "BI-1887", "BI-2104", "BI-2114",
    "BI-2119", "BI-2137", "BI-2155", "BI-2173", "BI-2178", "BI-2183",
  ],
};

/** 归一化：同一 slice 的多段合并后再算总数。 */
export function sliceOfLine(line) {
  for (const entry of SLICE_MAP) {
    if (entry.ranges.some(([from, to]) => line >= from && line <= to)) return entry.slice;
  }
  return null;
}
```

- [ ] **Step 2: 让提取脚本产出切片列与未归属统计**

修改 `frontend/scripts/extract-alpine-inventory.mjs`：

1. 顶部 `import { SLICE_MAP, UNASSIGNED_EXPECTED, sliceOfLine } from "./slice-map.mjs";`
2. 行对象增加字段：`slice: sliceOfLine(index + 1) ?? "—"`（**只加字段，不动 `seq += 1` 那一行与 `ALL_PATTERNS` 的顺序**——`BI-` 编号只由「指令分组顺序 × 行号升序」决定）。
3. 清单表列尾追加一列「切片」；主表头由 6 列变 7 列，**同步改 `:165` 那句硬编码文案**（`（6 列；契约与状态不在此文件）` → `（7 列；切片由 slice-map.mjs 决定，契约不在此文件）`）。
4. 新增一节 `## 切片归属`（放在「提取统计」之后、`:` 绑定汇总之前），内容：

```
| 切片 | 条数 |
| --- | --- |
| `plan-2-workspace` | … |
| … |
| **未归属** | **12**（BI-0674、BI-0898、BI-1886、BI-1887、BI-2104、BI-2114、BI-2119、BI-2137、BI-2155、BI-2173、BI-2178、BI-2183） |

未归属 = 不属于任何切片区间：`<body x-data>`、Main Container 头部与库加载遮罩的指令。
它们在 `behavior-coverage.md` 里登记为「由 React 根与事件系统替代，无对应物」。
```

5. 新增 `--check` 模式：

```bash
node frontend/scripts/extract-alpine-inventory.mjs --check
```

`--check` **不写文件**，只断言三件事并在失败时非零退出：
- 总条数仍是 **2187**、总出现次数仍是 **2255**；
- 每个切片的实际条数等于 `SLICE_MAP` 里的 `expected`（同一 slice 多段合并后比较）；
- 未归属条数等于 12，且 `BI-` 列表与 `UNASSIGNED_EXPECTED.ids` **逐字相同**。

Run: `node frontend/scripts/extract-alpine-inventory.mjs` → 输出新的统计行（含未归属 12）
Run: `node frontend/scripts/extract-alpine-inventory.mjs --check` → 退出码 0
Run: `git diff --stat docs/implementation/behavior-inventory.md` → 只增了一列与一节；`BI-` 行数不变

- [ ] **Step 3: 写覆盖台账**

创建 `docs/implementation/behavior-coverage.md`（**只增不减**，与 `behavior-contracts.md` 同性质）：

```markdown
# StoryIDE 行为覆盖台账（人工维护）

> 本文件回答一个机械问题：**每一条行为，由哪份计划的哪个测试覆盖**。
> 生成物 `behavior-inventory.md` 只给「有哪些行为」与「归属哪个切片」，
> 语义契约在 `behavior-contracts.md`。**只增不减**：状态从未开始 → 实现中 → 已验收。

## plan-2-workspace（工作区与文件树）

| 列 | 内容 |
| --- | --- |
| 切片 | `plan-2-workspace` |
| 覆盖的 `BI-` 区间与条数 | 347 条（12 个区间，见 `slice-map.mjs` 前 12 项） |
| 覆盖的 `BC-` ID | BC-0011、BC-0012、BC-0065、BC-0076、BC-0093、BC-0096、BC-0098、BC-0113、BC-0114、BC-0115、BC-0117 |
| oracle spec | `browser-tests/oracle-workspace.spec.mjs`（覆盖：项目切换、打开笔记、编辑保存、新建/重命名/删除笔记、新建/重命名/删除文件夹、拖拽移动、首页删除） |
| 其它覆盖来源 | domain 单测（树/排序/查找/路径/系统笔记/quick switcher/filename-validator/editor-document）、组件测试（`src/**/*.test.tsx`）、`next-shell.spec.mjs`、`next-design.spec.mjs` |
| 不来自 `index.html` 的行为 | 快捷键 `Ctrl/Cmd+S`、`Ctrl/Cmd+Alt+P/N/F`；拖拽 MIME `text/storyide-path` / `text/storyide-kind`；`editor-document.js` 的 6 个 reducer；`data-react-app` / `data-cjk-sample` / `data-token-probe` 锚点；`window.$root.*` 转发层（新版无对应物，直接消失） |
| 状态 | **已验收**（本计划收口时） |

### 未覆盖条目与原因（逐条）

| 条目 | 原因 | 归属 |
| --- | --- | --- |
| 移动端底部标签栏除 Files 外的 5 个 tab 及其徽标 | 目标面板尚未迁移 | 计划 3/4/5 |
| icon rail 的故事/设置/Agent 入口 | 同一原因；**不渲染禁用态占位** | 计划 3/4/5 |
| 共享笔记图标（`isNoteShared`） | 共享面板属后续 `GET /api/shared-notes` 的使用方 | 计划 4 |
| 媒体查看器（点击图片/音频/视频/PDF 卡片） | 媒体渲染属编辑器计划 | 计划 6 |
| 12 条未归属 `BI-` 行 | `<body x-data>` / Main Container 头部 / 库加载遮罩，由 React 根与事件系统替代。**库加载遮罩的用户可见功能（延迟加载指示）由文件树的加载骨架承担**，不是丢弃 | 无对应物 |
| 语法高亮、语义高亮、markdown 预览 | 不在本切片 | 计划 6 |
| `calculateStats` 与统计条 | 不在本切片 | 计划 6 |

## 后续切片

（每份计划收口时在此追加一行；到计划 7 时「是否全部覆盖」= 遍历本文件所有切片行 + 脚本的未归属检查。）
```

- [ ] **Step 4: 只增地补行为契约**

在 `docs/implementation/behavior-contracts.md` **末尾追加**（编号从 `BC-0119` 起续编，既有 118 条一条不改），至少覆盖本切片新发现的四条语义：

| 新 ID | 来源 | 语义契约 |
| --- | --- | --- |
| `BC-0119` | `app.js:10519` | **否定契约**：新实现中不得存在对未定义方法 `saveExpandedFolders` 的调用；拖拽已展开的文件夹必须真的移动（旧版在此静默失败）。 |
| `BC-0120` | `index.html:10542` 注释 vs `app.js:1156`/`:1277` | Quick Switcher 的绑定是 `Cmd/Ctrl+Alt+P`；`Cmd/Ctrl+K` 是编辑器内的插入链接。以**代码**为准。 |
| `BC-0121` | `app.js:8646-8653` | 「故事资料」四篇的判定是三条件（类型为 note、路径无层级、名称在集合内），`react/app/WorkspaceFilePanel.tsx:26` 的单条件版是偏离。 |
| `BC-0122` | `app.js:14453-14467` | Quick Switcher 空查询返回 `notes` 前 10 条（**不是**按修改时间排序的「最近」），文案键 `quick_switcher.recent_hint` 与实现不一致，属已知偏离。 |

- [ ] **Step 5: 冻结核对与收口记录**

Run:
```bash
git log --oneline 4b1ed3a..HEAD -- frontend/app.js frontend/index.html frontend/react/ frontend/editor-document.js
```
Expected: **空输出**（冻结路径在本计划期间零提交）

Run: `git status --short`
Expected: **空输出**（`docs/superpowers/specs/2026-09-19-react-rewrite-plan-2-workspace-design.md` 的删除与 `frontend/.bin` 悬空链接必须在开工前处置完——见「开工前的两条工作区前置项」）

创建 `docs/implementation/react-rewrite-plan-2.md`，结构与计划 1 的收口记录一致至少包含：§1 产出、§2 实测数据（含 **bundle 与字体增量**：`build:app` 输出的 HTML/CSS/JS 三个数字与 gzip，与计划 1 基线 75.17 kB gzip 对比；字体载荷总量是否变化）、§3 门禁结果（逐条命令与输出）、§4 与设计的偏差（把本计划的全部「与设计的偏差/补充决定」抄进来 + 实施中新发现的）、§5 oracle 覆盖与未迁移清单、§6 legacy 基线机制实测表、§7 有意偏离清单（设计 §8 的 10 条 + D1 修复 + Quick Switcher「最近」口径）、§8 冻结基线核对、§9 未决事项（交给计划 3）。

- [ ] **Step 6: 给设计文档的推进顺序表加链接**

修改 `docs/superpowers/specs/2026-09-19-react-rewrite-design.md` 的 §10 表格，把第 2 行「工作区与文件树」加上：

```markdown
| 2 | [工作区与文件树](../plans/2026-09-19-react-rewrite-plan-2-workspace.md) | 第一个功能垂直切片 —— **已完成**（2026-09-20，见 [`react-rewrite-plan-2.md`](../../implementation/react-rewrite-plan-2.md)） |
```

> **这一行的两处更正是收口时改的**（原文写 `../../plans/…` 与「2026-09-19」）。本节 snippet 住在
> `docs/superpowers/plans/` 里，`../../plans/` 会解析到不存在的 `docs/plans/`；落地目标是**设计文档**
> （`docs/superpowers/specs/`），从那里出发正确的是 `../plans/…`。Task 11 Fix pass 1 已经按实测把
> 设计文档里的那一行改对（`978f34b`），这里同步——否则照抄本节会把那条死链接再种回去。
> 完成日期同理：收口发生在 2026-09-20。

- [ ] **Step 7: 最终全量门禁**

逐条跑并记录输出（收口记录 §3 的表格就是这些命令）：

| Gate | 命令 | 口径 |
| --- | --- | --- |
| 新版聚合 | `npm --prefix frontend run gate:app` | 退出码 0 |
| 无字体子集 | `npm --prefix frontend run gate:app:fonts-free` | 退出码 0 |
| 旧版单元 | `npm --prefix frontend test` | **44 passed / 0 failed**，构成 6 + 16 + 22 不变 |
| 旧版类型检查 | `npm --prefix frontend run typecheck` | 退出码 0（`tsconfig.react.json` 不受影响） |
| next 浏览器 | `npm --prefix frontend run test:browser:app -- --project=next` | 全绿；用例数记录为新基线 |
| legacy 浏览器 | `npm --prefix frontend run verify:legacy-baseline` | 按机制判定（≥2 次干净且无可疑） |
| 切片表自检 | `node frontend/scripts/extract-alpine-inventory.mjs --check` | 退出码 0 |
| 会话自检 | `node frontend/scripts/verify-legacy-baseline.mjs --self-test` | 退出码 0 |
| 冻结核对 | 见 Step 5 | 空输出 |
| Python 回归 | `PYDANTIC_AI_NO_BANNER=1 .venv/bin/python -m pytest -q` | 不变（后端零改动，跑一次确认） |

- [ ] **Step 8: 提交**

```bash
git add frontend/scripts/slice-map.mjs frontend/scripts/extract-alpine-inventory.mjs docs/implementation
git commit -m "docs: 计划 2 收口——切片列与覆盖台账、legacy 基线机制、阶段记录"
```

---

## 与设计的偏差与补充决定（**开工前需评审确认**）

本计划在下面这些点上超出了（或修正了）已确认的切片设计。每条都要在收口记录 §4 里出现，不允许只在计划里写、收口时不认。

| # | 设计原文 / 状态 | 本计划的处置 | 理由 |
| --- | --- | --- | --- |
| 1 | §6 Task 1：`project-service.ts` / `document-service.ts` **骨架** | 一次落地**本切片要用的完整服务面**（含 `signal` 参数） | services 是纯函数、可用注入的 `fetchImpl` 全部离线测；半成品只会把工作推给更难测的任务，而请求形状是 oracle 对齐的前提 |
| 2 | §4.1：`editor-document.js` **9 个 reducer** | 实测是 **9 个导出**（6 个纯 reducer + 3 个工厂）；剔除 `createTextEditorAdapter`，其余 8 个连同 3 个私有辅助一起搬 | 照「9 个 reducer」的字面理解会漏搬或误删；`createEditorDocumentStore` 无运行期使用者但仍在保留范围内（剔除清单由设计显式给出，只有 `createTextEditorAdapter`） |
| 3 | §4.1 的搬运清单**未含** `FilenameValidator` | 补搬为 `domain/filename-validator.ts`（Task 6） | 创建/重命名路径的全部校验语义都在它里面（禁用字符、Windows 保留名、结尾点/空格），是用户可见行为 |
| 4 | §3：oracle 覆盖「重命名笔记（**走 `/api/notes/move`**）」 | 按旧版实现：`POST /api/notes/{新}` + `DELETE /api/notes/{旧}`（`app.js:12017`/`:12023`） | 设计这句与旧版不符。若按设计走 `move`，oracle 会报出**真实差异**（两侧请求序列不同）——那属于行为回归，不是测试问题 |
| 5 | §5.2：归一化规则「必须是唯一一条」（`{PROJECT}` 替换） | 另有两条：StrictMode 相邻重复折叠（设计自己授权的）、以及**旧版侧「未迁移清单」删除**（附录 C） | 逐位比对不做对齐：不删旧版那些**本切片尚未迁移**的旁路请求（`/api/story/state`、`/api/tags`、`/api/shared-notes`、语义分析），比对会整体错位。清单有四条护栏（只见旧版、逐字具名、必须命中、必须写明归属计划与关闭判据），且**只允许缩短** |
| 6 | §2：只列了 4 项必须保留的锚点 + 拖拽 MIME | 增补一份 DOM 契约对齐清单（附录 B） | 复用**表面自身**的 id/class/role/可访问名，切换阶段（计划 7）能少改一批断言；不复用 `#legacy-*` 与 `react/` 层的 `data-react-*` |
| 7 | §4.1：`escapeHtmlAttr` 在搬运清单里 | 搬进 `domain/path-utils.ts`，**无运行期使用者**（只有单测） | 它是本仓唯一的 HTML 转义口径；React 不需要它，但计划 6 的 Markdown/preview 需要一处权威实现。若评审认为属死代码，请连同设计一起改，不要在实现里静默删 |
| 8 | §7：`npm test` 必须保持 **44**（构成 6+16+22 不变） | 因此**不新增 `scripts/*.test.mjs`**：新脚本的自检走 `--self-test`（基线分类器）与 `--check`（切片表） | 新增 `scripts/` 测试会改变 44 这个被设计钉住的数字；而这两个机制都需要回归保护，所以用脚本自带模式提供。若评审更希望「计数可以增长、构成如实记录」，应显式修订设计 §7 |
| 9 | §5.1：覆盖台账「逐切片登记」 | 由 Task 11 统一填写；Task 3–9 各自在 `task-N-report.md` 里记录本任务的覆盖来源（domain 单测 / 组件测试 / oracle 用例名） | 让每个任务的报告先于台账成为事实来源，避免台账在实施中途被反复改写 |
| 10 | 设计 §8.5 / 迁移计划 Stage 5：toast 属设置与全局交互 | 本切片用 `ui-store.panelError` + 内联 `role="alert"`，**不引入 toast 体系** | 停止条件要求「不允许无文本说明的 error 状态」，所以失败必须可见；但完整 toast 体系属计划 4，提前引入会与它冲突 |
| 11 | §2 文件结构里没有样式文件 | 不新增 CSS 文件，工作区样式全部 Tailwind utility | 设计 §7.2：采用 Tailwind v4 意味着旧 CSS 是重写而非搬运；`globals.css` 属 beautiful-ui 基础层，只保留不改 |
| 12 | §6 Task 9：Quick Switcher「最近笔记」 | 保留旧版语义：空查询返回 `notes` **前 10 条**（不是按修改时间）；同时记录旧版 `allNotes` 是**不存在的字段**（初始结果那行代码恒为空） | 搬运纪律；「最近」是文案与实现的既有不一致，改成真「最近」属新行为 |
| 13 | §1.4 已登记移动端与 icon rail 的部分覆盖 | 另增两项登记：**媒体卡打开**（媒体查看器属计划 6）、**共享笔记图标**（共享面板属计划 4） | 这两项都在本切片可见的物理区间里，但不实现；必须逐条登记，不能静默缺席 |
| 16 | 设计未规定「切走再切回是否保留草稿」 | **保留**：`document-session.close()` 只清 `activeKey`，不删条目，因此在 A 项目里打的草稿切到 B 再切回**仍在**（旧版 `clearProjectDocumentState` 会清空、回来看到服务端内容） | 设计的核心价值是「draft 不丢失」；两侧发出的 GET 相同，因此 trace 一致、不影响 oracle。**这是有意差异，必须写进覆盖台账与收口记录**（Task 7 评审实测） |
| 15 | 总设计 §6.4 / 迁移计划 Stage 3 把 **autosave 归给计划 6**（编辑器阶段） | **提前到本切片**（Task 7 会话层），并保留「`Ctrl/Cmd+S` 不取消已排队的防抖」这一旧版细节 | 2026-09-20 所有者裁定。三条理由：① 它是**会话层**关注点，不是编辑器 DOM 关注点；② 它是「草稿不丢」的最后一道保护（打字即落盘）；③ 没有它，Task 10 的「编辑并保存」oracle 用例**不可能通过**（旧版 2 次 POST vs 新版 1 次，而未迁移清单按 `METHOD + path` 匹配会同时删掉两条） |
| 14 | §5.2 只规定了汇合机制与两条红线，未讨论旧版一侧该跑哪套运行时 | **oracle 的旧版一侧排除冻结的 `react/` 迁移层**（legacy context 上 abort `agent-react.js`），跑「纯 Alpine 产品」；并新增附录 C 第 4 条规则 | `react/` 是设计 §5.1 判定「归档删除」的上一轮迁移层，由 160ms 全量快照轮询驱动取数，会在任何录制窗口随机注入请求；不排除则 oracle 的清单断言必然间歇失败（Task 3 实测触发，所有者 2026-09-20 裁定） |

## 完成标准

1. `npm --prefix frontend run gate:app` 与 `gate:app:fonts-free` 退出码均为 0；
2. `npm --prefix frontend test` 为 **44 passed / 0 failed**，且构成仍是 6 + 16 + 22（冻结树一行未改）；
3. `oracle-workspace.spec.mjs` 全绿，每条用例两侧 `trace.length > 0`，且每条用例的未迁移清单每一行都至少命中一次；
4. `node frontend/scripts/verify-legacy-baseline.mjs --self-test` 退出码 0；`npm --prefix frontend run verify:legacy-baseline` 的判定为通过（表格已抄进收口记录）；
5. `node frontend/scripts/extract-alpine-inventory.mjs --check` 退出码 0：总条数 2187、每切片条数与 `expected` 一致、未归属仍为 12 且 `BI-` 列表逐字一致；
6. `docs/implementation/behavior-coverage.md` 的 `plan-2-workspace` 行状态为「已验收」，且「未覆盖条目」每一条都有原因；
7. 心智检查：`frontend/app.js`、`frontend/index.html`、`frontend/react/`、`frontend/editor-document.js` 在本计划期间零改动（`git log` 空输出 + `git status --short` 空输出）；
8. 收口记录里 **bundle 增量**与**冷启动字体预算**两项都有实测数字（字体预算是设计 §12 第 4 条仍未自动关闭的缺口——本计划只记录实测值，不声称已自动化）。

## 不在本计划范围

- 故事域（章节、实体、关系、图谱、交付）：计划 3
- 设置表单、弹窗体系、命令面板、toast：计划 4
- Agent 协议状态机与 beautiful-ui 原语的成批引入：计划 5
- 编辑器（CodeMirror 6、Markdown 预览、语义高亮、统计条、媒体查看器）：计划 6
- 单运行时切换、删旧版、Service Worker 与 `__APP_VERSION__` 契约、PWA manifest 归属：计划 7
- 后端任何改动（包括 `/api/notes` 无 CAS 这件事：本切片按 last-write-wins 实现，**不凭空造出 CAS**）
- `docs/implementation/behavior-inventory.md` 的人工编辑（生成物永不手改）
- 删除 `tests/test_story_ui.py`（计划 7，届时行为清单已完整）

## 附录 A：本切片消费的服务端契约（实测）

以下全部来自 `backend/main.py` 的 `api_router`（前缀 `/api`），**本计划不改动它们**。

| 方法 | 路径 | 关键参数/body | 备注 |
| --- | --- | --- | --- |
| GET | `/api/story/projects` | —（全局，无 `project_id`） | 返回 `{projects, unclaimed_projects}` |
| POST | `/api/story/projects` | `{project_id, name, description}` | 创建后建立文档目录结构 |
| DELETE | `/api/story/projects/{project_id}` | `{confirm: true}` | 作者确认边界 |
| POST | `/api/story/projects/{project_id}/claim` | `{name, description}` | 认领隐式项目 |
| GET | `/api/notes` | `project_id` | 返回 `{project_id, project_root, notes, folders}`；未知项目 → **500 + 泛化文案**（D7，原样保留） |
| GET | `/api/notes/{path:path}` | `project_id`、`include_backlinks` | 返回 `{path, content, metadata, backlinks}`，**无 revision** |
| POST | `/api/notes/{path:path}` | `{content}` | autosave 端点，last-write-wins，限流 300/min |
| DELETE | `/api/notes/{path:path}` | `project_id` | 媒体与笔记共用 |
| POST | `/api/notes/move` | `{oldPath, newPath}` | |
| POST | `/api/media/move` | `{oldPath, newPath}` | |
| POST | `/api/folders` | `{path}` | |
| POST | `/api/folders/rename` | `{oldPath, newPath}` | |
| POST | `/api/folders/move` | `{oldPath, newPath}` | |
| DELETE | `/api/folders/{folder_path:path}` | `project_id` | 级联删除 |
| GET | `/api/templates` | `project_id` | |
| POST | `/api/templates/create-note` | `{templateName, notePath}` | |
| GET | `/api/locales`、`/api/locales/{code}` | — | 首屏取词 |

## 附录 B：DOM 契约对齐清单

**原则**：复用**表面自身**的 id/class/role/可访问名；**不复用**旧实现的 `#legacy-*` id 与 `react/` 层的 `data-react-*` 标记。

| 必须复刻 | 出处（断言/契约） |
| --- | --- |
| `#sidebar-file-panel`（class 含 `sidebar-file-panel`） | `ui-repair.spec.mjs:415-440` |
| `#sidebar-files-header`、`#global-new-button`（class 含 `sidebar-new-button`） | 同上 |
| `#sidebar-project-tree`、`#sidebar-project-root`、`#project-root-label` | 同上 + BC-0076 |
| `#sidebar-tree-toolbar` + `.sidebar-tree-toolbar-actions`（**恰好 1 个**）+ `.sidebar-tree-toolbar-action`（**恰好 3 个**） | 同上（计数是承重的） |
| `#sidebar-drag-zone` | 同上 |
| `.folder-item[data-path]`、`.note-item[data-path]`（同时带 `data-name`/`data-type`） | `ui-repair.spec.mjs:367-413` |
| `[data-story-files-group="system"|"user"]` | 同上（system 组必须**排除**用户笔记） |
| `role="tree"` + 文件夹按钮可访问名 `展开文件夹 <name>` + 笔记按钮名 `<name>` | `react-workspace-migration.spec.mjs` |
| 文件夹行的展开箭头 `aria-hidden="true"` | `tests/test_story_ui.py:667` + BC-0113 |
| `.icon-rail` + `role="navigation"` + `aria-label` + `data-surface="workspace-navigation"` | `ui-repair.spec.mjs:188-204` |
| `.icon-rail-group[data-nav-group]` + `data-surface` ∈ {`resource-navigation`,`story-navigation`,`story-tools`}；**不渲染** `.icon-rail-group-label` | 同上 |
| `data-nav-icon` + `data-icon-role` 相邻属性对 | `tests/test_story_ui.py:451-475` |
| `.mobile-bottom-tab` + `aria-label`（本地化）+ `aria-current="page"` | `ui-repair.spec.mjs:569-595` |
| `#story-project-gate`（`aria-live="polite"`）、`#story-project-gate-select` + `<label for>`（同一 i18n key） | BC-0065、BC-0117 |
| `#story-project-setup-id` / `-name` / `-description`（`pattern` 与 `required` 逐字） | `react-workspace-migration.spec.mjs` |
| `#create-name-modal-input`、`#template-note-name-input`、`#quickSwitcherInput`、`#quickSwitcherResults`、`[data-quick-switcher-item]`、`.quick-switcher-selected` | 同上 + `index.html` |
| `role="alertdialog"` + `aria-modal="true"` + `aria-labelledby/aria-describedby`（确认框） | 同上 |
| 下拉 z-index `1000` < 模态 `1100` < Quick Switcher `1200` < 确认框 `1250` | `index.html`（层级是承重的） |
| `data-react-app="true"`、`data-cjk-sample="true"` | `next-shell.spec.mjs` |
| `data-token-probe="true"`（挂在 `main.tsx` 根，**不进 AppShell**） | `next-design.spec.mjs` |
| localStorage 键：`sidebarWidth`、`sidebarPanelCollapsed`、`sortMode`、`hideUnderscoreFolders`、`favoritesExpanded`、`noteFavorites`、`storyProjectId`、`locale`、`lastUsedTemplate`、`newButtonAction` | 既有 specs 的 `addInitScript` 与 `app.js` |

## 附录 C：oracle 对照的三条规则与「未迁移清单」

本附录是本切片对设计 §9.2 的**补充决定**，需要评审确认（设计只定了汇合机制与两条红线）。

**三条规则（全部已实现为可单测的纯函数）：**

1. `normalizeProjectId(trace, projectId)` —— 只把**本侧**的项目 id 字面量替换为 `{PROJECT}`。同侧出现的其它项目 id 不归一：那样「新版取了别的项目的数据」会直接产生 diff。
2. `collapseStrictModeDuplicates(trace)` —— 只用于 next 一侧，只折叠**相邻且完全相同**的 **GET**；重复的写请求必须暴露。开发模式 React 的 StrictMode 会双调用 effect，那是预期内的开发期产物。
   **必须计数并断言**：函数返回折叠掉的数量，用例声明它期望几次（挂载驱动的双调用是已知数；切换、打开笔记这类动作发生在**已挂载**的查询上，期望值就是 **0**）。理由与清单的「必须至少命中一次」同源——**一个只在特定条件下生效的宽容规则，如果不被计数，就等于把「新版多发了一次请求」这类真差异静默吞掉**；本条规则本来就只该覆盖 mount 双调用，除此之外一次都不该发生。
3. `dropUnmigratedLegacyRequests(trace, patterns)` —— 从**旧版一侧**删掉「旧版已存在、新版尚未迁移」的请求，并返回每条模式的命中次数。为什么必须删而不是在断言里容忍：`diffTracesOrdered` 是逐位比对、不做对齐，一次插入/删除会让整个尾部错位。

**四条护栏（违反任一条即停止并请求决策）：**

1. 只允许删**旧版侧**的请求；新版多发任何请求一律失败。
2. 每条模式必须**逐字具名**（`方法 + 归一化后的 path`），不允许用前缀/正则批量放行。
3. 每条模式必须**至少命中一次**，命中 0 次即失败——清单自动过期，不会越积越长。
4. 每条模式必须在 spec 注释里写明**归属计划与关闭判据**。

**第 4 条规则（2026-09-20 所有者裁定）：旧版一侧排除冻结的 `react/` 迁移层。**

- 做法：在 legacy context 上 `route("**/agent-react.js*", abort)`，让旧版一侧跑「纯 Alpine 产品」。
- 依据（三条，缺一不可）：① 设计 §5.1 与 §5.3 已把 `frontend/react/` 定为**归档删除**层，它不是产品行为，切换时整体消失；② 该层由 **160ms 全量快照轮询**驱动取数（`react/app/workspace-bridge.ts:187` → `react/app/WorkspaceFilePanel.tsx:251-258`），会在**任何**录制窗口里随机注入 `/api/notes`、`/api/projects`——不排除则本规则 3（逐字相等 + 至少命中一次）必然间歇性失败，oracle 本身不稳定；③ 它同时是 legacy 基线抖动的已记录根因（两套运行时并存导致 `#note-editor` 重复 id）。
- 这一条**不是**归一化规则：它不删 trace 里的条目，而是让旧版一侧在**另一个合法的产品形态**下运行。因此不受「归一化规则必须唯一」的限制，但必须：具名、有依据、写进 spec 注释，并且**验证它的效果**——排除后旧版切换序列里应只剩 1 条 `/api/notes`（Alpine 自己的那一条）。
- **不得**用这条规则去解释新版缺失的**在范围内**路径（`/api/notes`、`/api/folders*`、`/api/notes/move`、`/api/story/projects*`、`/api/locales*`）。
- **规则 4 的效果必须被断言，不能只靠一次手工计数。** 在 `bothSides` 里对两侧原始 trace 各过滤一次 `/api/notes`，断言每侧都等于「每条腿 1 次」（本例两条腿 → 2）。两个作用：① 排除失效（脚本改名、路径漂移）时失败点直接指向它，而不是呈现成 20 条差异的 `onlyInLegacy`；② 它同时钉住「新版每条腿也确实只取一次笔记」，这正是本用例要证明的事。

**已登记的未迁移方向（随计划推进逐条删除）：** `/api/story/state`（计划 3）、`/api/tags`（计划 4）、`/api/shared-notes`（计划 4）、`/api/templates`（本计划 Task 6）、`/api/story/semantics/*`（计划 6）、`/api/plugins/note_stats/calculate`（计划 6）。**这份清单只允许缩短**，不允许为了变绿而加长——加长即触发停止条件。

**未迁移清单随 Task 10 的用例推进要改动的三处（Task 6 评审实测）：**

1. **`GET /api/templates` 不能只删条目**：旧版是**随项目一起加载**模板（`app.js:7736`，在 `refreshProjectWorkspace` 的批量里），所以它现在命中在「项目切换」用例里；而「打开模板模态」这个动作在旧版**一个 `/api` 请求都不发**（会卡在 `bothSides` 的 `trace.length > 0` 上，根本不能做成用例）。正确闭包 = **让新版也随项目取模板**，然后在同一次改动里删掉该条目。
2. **`/api/tags` 只在真正触发时才登记**：旧版是 `loadTagsDebounced`（`app.js:7697-7706`，2 秒防抖），可能落在 1.2 秒的静默窗口之外——**按用例实测结果登记，不要预设**。
3. **拖拽移动的用例必须把 `GET /api/shared-notes` 登记进那一例的清单**：旧版移动成功后会调 `loadSharedNotePaths`（文件夹移动 `app.js:10535`；笔记移动 `:10580`，媒体豁免）。共享笔记属计划 4。

**明确不属于「未迁移」的路径：** `/api/notes`、`/api/folders`、`/api/notes/move`、`/api/folders/*`、`/api/story/projects*`、`/api/locales/*`、`/api/notes/{path}`（读/写/删）。它们都在本切片范围内；把它们塞进清单是把「新版没做」伪装成「尚未迁移」。

---

