# React 重写 · 计划 2 切片设计：工作区与文件树

日期：2026-09-19
状态：**设计已确认，待写实施计划**
上游设计：[`2026-09-19-react-rewrite-design.md`](./2026-09-19-react-rewrite-design.md)（本文只补充切片级决策，不重复其内容）
上游记录：[`react-rewrite-plan-1.md`](../../implementation/react-rewrite-plan-1.md)（计划 1 收口，§3 门禁、§5 纪律门禁适用范围、§6 oracle 工具边界）
上游台账：`.superpowers/sdd/progress.md`（最终评审交给计划 2 的三项硬要求）

---

## 0. 这份文件解决什么

设计文档 §10 把计划 2 定为「工作区与文件树 —— 第一个功能垂直切片」，但三件事在写计划前必须钉死，否则计划会带着未决项开工：

1. **切片的物理边界**——哪些 `index.html` 区间属于它，哪些 `BI-` 行因此被它覆盖（设计 §10 要求每份计划显式声明）；
2. **oracle 汇合机制**——设计 §9.2 要求第一个切片二选一，计划 1 §7 列为「必须在第一个功能切片前有答案」的第一条未决项，至今 0 实现；
3. **基线不可复现的机制**——最终评审的第 3 项硬要求（`expect.timeout` 已提到 15 秒并实测无效，需要机制而非原则）。

本文还把计划 1 实施中发现的、与工作区切片相关的**未记录缺陷**做了处置裁定（§4.3）。

---

## 1. 范围

### 1.1 纳入（`index.html` 区间，实测行号）

| 表面 | 区间 | `BI-` 条数 |
| --- | --- | --- |
| 移动端遮罩 + 侧栏 + icon rail | 6899–7205 | 47 |
| 侧栏面板 + FILES PANEL（文件树本体） | 7207–7430 | 62 |
| 侧栏宽度拖拽把手 | 8723–8731 | 4 |
| 首页网格（无项目态 / 欢迎英雄 / 网格 / 空态） | 8953–9168 | 50 |
| 新建下拉 | 10228–10318 | 23 |
| 模板选择模态 | 10319–10404 | 21 |
| 新建命名 + 重命名文件夹 + 确认框 | 10406–10541 | 44 |
| Quick Switcher | 10542–10608 | 22 |
| 移动端底部标签栏（**部分覆盖**，见 1.4） | 10794–10889 | 24 |
| 项目创建器表单 `#legacy-story-project-setup` | 5418–5444 | 18 |
| 项目门禁 `select#story-project-gate` | 6530–6558 | 20 |
| `story-context-rail` 项目块 | 6616–6632 | 12 |
| **合计（互斥集合，无重复计数）** | | **347** |

外加**不来自 `index.html` 的行为**（无 `BI-` 行，必须另立来源）：

- 文件树行级交互：`app.js:8490` `renderFolderRecursive`、`app.js:8596` `renderNoteItem`、`app.js:8657` `renderRootItems` —— 这三个 HTML 字符串渲染器承载了文件夹/笔记行的全部点击、hover 按钮与拖拽属性（`ondragstart`/`ondragover`/`ondrop`），`app.js:8434-8482` 的 9 个 `handle*` 是 `data-path`/`data-name`/`data-type` → 方法名的转发层。
- 全局键盘快捷键中属于本切片的部分：`app.js:1145` Cmd/Ctrl+S 保存、`1163` Cmd/Ctrl+Alt+N 新建笔记、`1169` Cmd/Ctrl+Alt+F 新建文件夹、`1156` Cmd/Ctrl+Alt+P Quick Switcher。
- 文档会话：`frontend/editor-document.js` 的 9 个 reducer + `app.js:10590` `loadNote` / `11878` `saveNote` 的读写路径。

> **这是本切片最关键的结构事实**：文件树面板的 Alpine 计数只有 10 处 `@click`，严重低估真实交互量——树行的 UI 全在 `app.js` 侧。若只按 Alpine 区间切，切出来的是一个几乎空的交互面。

### 1.2 优先级仲裁规则（必需）

项目切换的三段**物理上嵌套在别处**：`#legacy-story-project-setup`(5418–5444) 落在 `#story-workspace`(5379–6021) 内，`#story-project-gate`(6530–6558) 与 `story-context-rail` 项目块(6616–6632) 落在上下文抽屉(6484–6840)内。

**规则：切片归属是互斥集合，按固定优先级顺序匹配，先命中者胜；项目切换三段优先级最高。** 效果是这 50 条 `BI-` 行归计划 2，而其宿主区间剩余部分归后续计划。这条规则必须写进切片表本身（`frontend/scripts/slice-map.mjs` 的数组顺序即优先级），不能只写在文档里。

### 1.3 不纳入（归属其它计划，共 1,828 条）

| 表面 | 区间 | 条数 | 归属 |
| --- | --- | --- | --- |
| 故事工作区 `#story-workspace` | 5379–6021 扣 5418–5444 | 432 − 18 = **414** | 计划 3 |
| Agent 抽屉 | 6023–6483 | 171 | 计划 5 |
| 上下文抽屉主体 | 6484–6840 扣 6530–6558 与 6616–6632 | 205 − 32 = **173** | 计划 3/5 |
| Zen 退出 + Toast | 6841–6898 | 15 | 计划 4/6 |
| 故事侧栏面板群 S4 | 7432–7699 | 171 | 计划 3 |
| 搜索 / 标签 / 大纲 / 反链 / 共享 S5–S9 | 7700–8035 | 97 | 计划 4/6 |
| 设置面板 | 8036–8719 | 328 | 计划 4 |
| 主内容区容器 + 图谱 overlay | 8733–8952 | 105 | 计划 3 |
| 编辑器区 / 媒体 / 统计条 S13 | 9170–10227 | 298 | 计划 6 |
| Share Modal | 10609–10793 | 56 | 计划 4 |

### 1.4 部分覆盖（显式登记，不静默丢弃）

- **移动端底部标签栏**（24 条）：只迁 Files 入口与抽屉开关。Search / Tags / 共享等 tab 及其结果徽标**随各自面板在后续切片加入**，对应的 `BI-` 行在 coverage 文件里逐条登记为「延迟」。
- **icon rail**：只渲染本切片已迁移的入口（`files`、logo/回首页）。故事面板入口、设置齿轮、Agent 入口随各自切片加入。**不渲染禁用态占位**——死按钮比缺席更糟。

### 1.5 无对应物（12 条）

`<body x-data="noteApp" x-init="init()">` 与 Main Container 头部（**5347–5375**）的 12 条 `BI-` 行不对应任何 React 组件：它们是 Alpine 根容器与全局指令。在 coverage 文件中显式登记为「由 React 根与事件系统替代，无对应物」，**不假装被覆盖**。

---

## 2. 切片内架构

设计文档 §8 已钉死三层分层与三条硬纪律，本文只落目录与命名。

```text
frontend/src/
├─ main.tsx                      # ＋ QueryClientProvider（StrictMode 保持）
├─ shell/
│   ├─ AppShell.tsx              # 真实外壳：icon rail + sidebar + main content
│   ├─ IconRail.tsx
│   └─ SidebarResizer.tsx
├─ features/workspace/
│   ├─ FilePanel.tsx  FileTree.tsx  TreeRow.tsx  FavoritesSection.tsx
│   ├─ HomeGrid.tsx  Breadcrumb.tsx  StatsBar.tsx
│   ├─ ProjectGate.tsx  ProjectCreator.tsx
│   ├─ NewItemDropdown.tsx  TemplateModal.tsx  NameModal.tsx  ConfirmModal.tsx
│   ├─ QuickSwitcher.tsx  MobileTabs.tsx
│   └─ document/DocumentSurface.tsx   # 占位编辑面（textarea），CM6 留给计划 6
├─ domain/
│   ├─ folder-tree.ts            # 搬运 buildFolderTree → 纯函数
│   ├─ note-lookup.ts            # buildNoteLookupMaps / resolveWikiLink / wikiLinkExists
│   ├─ path-utils.ts             # _folderFromPath / _filenameFromPath / _inferTypeFromPath / escapeHtmlAttr
│   ├─ sort.ts                   # getSortComparator + getFolderSortComparator 合并为一处
│   ├─ system-notes.ts           # SYSTEM_NOTE_PATHS 系统笔记分区 + normalizeEntryPath
│   └─ editor-document.ts        # 搬运 9 个 reducer
├─ services/
│   ├─ api-client.ts             # 146 行整文件搬运（设计 §8.4 明文授权）
│   ├─ project-service.ts        # 项目列表/创建/切换/删除
│   └─ document-service.ts       # 笔记读取/保存/新建/重命名/删除 + 文件夹 CRUD
└─ state/
    ├─ ui-store.ts               # Zustand：面板、布局、排序、收藏、展开态、拖拽、模态开关
    └─ document-session.ts       # 极薄 store（不搬 react/ 的同名文件，见 §4.1）
```

**硬规则（沿用设计 §8，逐条落到本切片）**

| 规则 | 落地 |
| --- | --- |
| query key 含 `project_id` | `['notes', projectId]`、`['folders', projectId]`、`['note', projectId, path]`、`['projects']`（跨项目，不带作用域）。项目隔离成为结构性不可能违反 |
| 当前文档绝不进 query cache | `['note', …]` 只用于**打开时读一次**；draft 由 `document-session` 持有，`save()` 只写不发 query 失效 |
| 派生数据用 memoized selector | 树由 `buildFolderTree(notes, folders, {sortMode, hideUnderscoreFolders})` 纯函数算出，按 `(notes, folders, options)` 引用缓存 |
| services 层纪律 | typed、无 DOM、无 React、**不裸调 `fetch`**（`check-discipline.mjs` 的 SERVICE_RULE 会自动扫到新建的 `src/services/`），只返回数据 |
| 乐观更新不整棵重拉 | 旧版 15 处「失败即 `loadNotes({silent:true})`」整树回滚全部取消，改为 query mutation 的精确失效 |
| localStorage 键逐字保留 | `sidebarWidth`、`sortMode`、`favorites`、`favoritesExpanded`、`hideUnderscoreFolders`、`storyProjectId` |

**必须保留的既有探针与锚点**（计划 1 留下的、以及 spec 依赖的）：

- `data-react-app="true"` —— `next-shell.spec.mjs` 两条用例的唯一定位符，AppShell 重写**必须保留**。
- `TokenProbe` 挂载点 —— `main.tsx:14-16` 有明确注释：它刻意挂在根而非 AppShell 内。若本切片要挪动它，**必须先改 `next-design.spec.mjs`**。
- `data-cjk-sample` —— 目前是唯一无自动化断言的探针（悬空）。本切片的处置：**保留在 AppShell 根**（与 `data-react-app` 同级），因为中文正文观感验证需要它；若将来删除，走 coverage 登记。
- 拖拽 MIME：`text/storyide-path`、`text/storyide-kind` —— 来自 `react/app/WorkspaceFilePanel.tsx:351-353`，属隐性契约，新版沿用（避免旧版与新版互拖失败）。

---

## 3. `BI-` 覆盖声明（本切片）

| 项 | 值 |
| --- | --- |
| 本切片覆盖 | **347 条**（互斥，见 §1.2 优先级仲裁） |
| 归属其它计划 | **1,828 条** |
| 无对应物 | **12 条**（5347–5375，见 §1.5） |
| 合计校验 | 347 + 1828 + 12 = **2,187** ✓ |

**由 oracle spec 覆盖的部分**（其余由 domain 单测、组件测试与浏览器断言覆盖，逐条登记在 coverage 文件）：

项目切换（创建 → 门禁 → 切换 → 删除）、文件树加载与展开、打开一条笔记、编辑并保存、新建笔记、重命名笔记（走 `/api/notes/move`）、删除笔记、新建/重命名/删除文件夹、拖拽移动、首页网格打开与删除。

**覆盖机制**见 §5.1 —— 这三行数字不是写完就固定，而是由脚本每次重跑重新产出。

---

## 4. 领域搬运与缺陷处置

### 4.1 搬运清单（`app.js` → `src/domain/`，只搬运不重构）

| 源 | 行号 | 目标 | 备注 |
| --- | --- | --- | --- |
| `buildFolderTree` | `app.js:8196` | `domain/folder-tree.ts` | **签名改造**：现在是「写 `this.folderTree`」的副作用函数，搬成纯函数返回树。这是被授权的改造（副作用剥离），不是重构 |
| `getSortComparator` / `getFolderSortComparator` | `7028` / `7047` | `domain/sort.ts` | 旧版同一个 comparator 在模板（`index.html:7366`）与 JS（`app.js:8572-8574`）各调一次，顶层与嵌套排序代码位置分裂——**合并到一处** |
| `buildNoteLookupMaps` | `7466` | `domain/note-lookup.ts` | 同：搬成纯函数，5 张 Map 由调用方持有，不再复制一份 `notes` |
| `resolveWikiLink` / `wikiLinkExists` / `resolveMediaWikilink` | `7524` / `7542` / `7548` | `domain/note-lookup.ts` | 8 级优先级查找，完全纯函数 |
| `_folderFromPath` / `_filenameFromPath` / `_inferTypeFromPath` / `escapeHtmlAttr` | `8327` / `8332` / `8336` / `8423` | `domain/path-utils.ts` | |
| `inferredNewItemTargetFolder` | `11058` | `domain/path-utils.ts` | |
| `SYSTEM_NOTE_PATHS` 分区 + `normalizeEntryPath` | — | `domain/system-notes.ts` | 源为 `react/app/WorkspaceFilePanel.tsx:26` 与 `:38-42`（行为参考，非代码来源）+ `isStorySystemNote`(`app.js:8650`) |
| `editor-document.js` 9 个 reducer | `frontend/editor-document.js` | `domain/editor-document.ts` | **剔除** `createTextEditorAdapter`(185–271)，它随 CodeMirror 6 废弃。附带其 1 个既有测试 |
| `calculateStats` / `_scanTaskLines` / `extractOutline` | `13728` / `12972` / `7838` | **不在本切片** | 它们服务编辑器与统计条（计划 6） |

**搬运纪律**：搬进来的代码先配单测再改行为；`buildFolderTree` 等三个函数从「写 `this.X`」改成「返回值」是**唯一被授权**的改造，因为它就是双事实源的来源。

**两条必须预防的陷阱**（都会静默破坏已有基线）：

1. **`api-client.test.mjs` 是「复制」不是「移动」。** 旧版单元套件的 `44 passed` 实测构成为 **6（`editor-document.test.js` 1 + `story-language-service.test.js` 5）+ 16（`react/` 下 7 个测试文件）+ 22（`scripts/check-discipline.test.mjs`）**，全部由 `npm test` 的白名单 glob（`package.json:9`）收集。搬运时把新测试写进 `src/**/*.test.ts`（走 vitest），**冻结树里 `react/services/api-client.test.mjs` 的原件必须保留**——删掉它 `npm test` 会从 44 掉到 42，而冻结纪律本来就禁止改动 `react/`。
2. **同名不同物：`react/state/document-session.ts` 不搬。** 本切片在 `src/state/document-session.ts` 新建的文件与它**没有代码继承关系**：后者是 `react/` 迁移层的实现（今天没有任何运行期使用者），已被裁定不采用。它的 2 个测试**只作参考**，不作规格。若两份内容被混淆，会同时踩中「搬了不该搬的旧架构假设」与「新建文件语义不明」两个问题。

### 4.2 消除（架构层面的失效模式，不搬）

- 双事实源：`favorites`(数组) + `favoritesSet`(Set) 的 7 处手工双写、`_sharedNotePaths`(Set) + `_sharedNotePathsList`(数组)、`folderTree` 全量副本 → 单一来源 + 派生。
- 160ms 全量快照轮询（`react/app/workspace-bridge.ts:187`）与 `documentTreeRevision` 的全量 `JSON.stringify` → 不搬（新版走 query 失效）。
- `_homepageCache` 三份缓存共享单键 `folderPath` → 不搬。
- 15 处「先改本地、失败整树重拉」的乐观更新 → 改为精确失效。
- 两套互不相干的 generation 计数器（`_projectWorkspaceRequestSeq` / `_storyProjectsLoadSeq`）→ 由 query key + 会话令牌统一。

### 4.3 缺陷处置（含三条此前未记录的）

| # | 缺陷 | 处置 | 理由 |
| --- | --- | --- | --- |
| D1 | **`app.js:10519` 调用不存在的 `saveExpandedFolders()`**（全仓库无定义）→ 拖拽**已展开**的文件夹时抛 `TypeError`，`POST /api/folders/move` 根本不发出，UI 上静默失败、刷新后回滚 | **不搬该行为**，记入「有意偏离」清单 | `expandedFolders` 本就不持久化（`app.js:434`/`1641` 每次切项目清空），这是从 `saveFavorites` 那族复制来的残留死调用。搬一个必然抛异常的调用没有意义；修旧版违反冻结纪律 |
| D2 | `loadNote`(`10603`) **完全没有迟到响应守卫**（同族 `loadNotes:7445`/`loadTags`/`loadTemplates`/`loadSharedNotePaths` 都有 `projectSessionIsActive` 检查）；另有 11 个写/读点在 `await` 之后无 projectId 校验 | **架构性消除**：query key 含 `project_id` + 会话令牌；oracle 增加一条「切换项目时迟到的 `GET /api/notes/{path}` 不得写入会话」的断言 | 设计 §8.5 第 3 条。这是「打开笔记」主路径，也是评审确认的丢字族的同源形态 |
| D3 | `openStoryProject`(`2650-2691`) 的手工清理只覆盖 `resetStoryProjectState`(`48` 个字段) 的 29 个，**10 个 UI/会话字段跨项目残留**；而 `deleteStoryProject`(`6339`) 走完整 reset——同一语义两条不同完整度的清理路径 | **架构性消除**：这 10 个字段在新版分属 UI store 与会话 store，项目切换即整体重置（单一路径） | 设计 §8 表点名「漏掉项目清理」的可复现形态 |
| D4 | 笔记正文保存**没有 CAS**（`POST /api/notes/{path}` 是 last-write-wins，永不返回 409），而 `react/app/DocumentEditor.tsx:174` 按 `409` 写冲突分支 | **不写这条死代码**：新版按 last-write-wins 与后端一致；冲突分支只对章节（`PATCH /api/story/chapters`，冲突是 **400** 不是 409）有意义，属计划 3 | 后端零改动，前端不能凭空造出 CAS |
| D5 | `index.html:10542` 注释写「Quick Switcher Modal (Ctrl+K)」，实际绑定是 `Cmd/Ctrl+Alt+P`(`app.js:1156`)；`Cmd/Ctrl+K` 是编辑器内 `insertLink()`(`app.js:1277`) | **以代码为准**，`Ctrl+K`=插入链接写入偏离清单 | 照抄注释会做错绑定 |
| D6 | 笔记 tags 的 `expected_fingerprint` CAS 与 tag 批处理 `preview_id` CAS 是现成服务端能力，旧版仅部分使用 | **不在本切片**（标签面板归后续计划） | 范围纪律 |
| D7 | 未知 `project_id` 在 `/api/notes`、`/api/tags`、`/api/search` 上返回 **500 + 泛化文案**（其它项目路由返回 400） | **原样保留**该可观察行为，并在 oracle 中显式登记为「双方一致的不优雅行为」 | 后端零改动 |

---

## 5. 三项硬要求的机制

### 5.1 行为清单的覆盖机制（硬要求 ①）

现状：`behavior-inventory.md` 2,187 行**全部恰好 6 列，没有状态列**（实测 0 例外），生成脚本 `extract-alpine-inventory.mjs` 只读 `index.html`、无参数、整份覆盖写出，且**没有任何 CI/测试调用它**。`behavior-contracts.md` 的 118 条 `BC-` 共引用 **97 个不同的 `BI-` ID**（占 2,187 行的 4.4%）。

三层机制：

1. **切片表从生成逻辑里独立出来**：新建 `frontend/scripts/slice-map.mjs`，导出一个**有序**数组（数组顺序 = §1.2 的优先级），每项 `{ slice, ranges: [[from,to], …], note }`。生成脚本 `import` 它，为每条 `BI-` 行计算切片归属并**新增一列「切片」**。
   - 编号不变：`BI-` 的分配只由「指令分组顺序 × 行号升序」决定，加列不影响 `BI-0001..BI-2187`，因此既有的 97 条 `BC-` 回指不会失效。
   - 生成物仍整份覆盖，永不手改。
2. **缺口可见**：脚本新增统计「未归属任何切片的行数 + `BI-` ID 列表」。当前基线值是 **12 条**（5347–5375）。计划 2 完成后这个数字必须仍为 12，且这 12 条已在 coverage 文件里登记为「无对应物」。
3. **新建人工文件 `docs/implementation/behavior-coverage.md`**（只增不减，与 `behavior-contracts.md` 同性质），逐切片登记：

   | 列 | 内容 |
   | --- | --- |
   | 切片 | `plan-2-workspace` 等 |
   | 覆盖的 `BI-` 区间与条数 | 347（含 12 条例外登记） |
   | 覆盖的 `BC-` ID | 逐条列出（如 BC-0011/0012/0065/0076/0113/0114/0117） |
   | oracle spec | `oracle-workspace.spec.mjs`，并列出它覆盖的关键路径 |
   | 其它覆盖来源 | domain 单测 / 组件测试 / `next-*.spec.mjs` 断言 |
   | **不来自 `index.html` 的行为** | app.js 侧快捷键、拖拽 MIME、文档会话 reducer、`data-*` 锚点 |
   | 状态 | 未开始 / 实现中 / 已验收 |
   | 未覆盖条目与原因 | 逐条，如 §1.4 的移动端延迟项 |

**计划 2 的完成标准新增一条**：`node scripts/extract-alpine-inventory.mjs` 输出的未归属行数仍为 12；coverage 文件中 `plan-2-workspace` 行的状态为「已验收」，且其「未覆盖条目」全部有原因。**到计划 7（切换收口）时，「是否全部覆盖」= 遍历 coverage 所有切片行 + 脚本的未归属检查**，可被机械回答。

### 5.2 oracle 汇合机制（硬要求 ②）

**选定：同一 spec 内开第二个 `browser.newContext`。**

理由：汇合在构造上是结构性的——单条断言同时看到两条 trace，「两条空 trace + 空 diff 读作对齐通过」这种最坏失败模式不可能发生。落盘方案需要额外的路径约定、产物清理与「落盘缺失 vs 空数组」的两级防护，且比较步骤与录制步骤分离，读起来更容易自证。

**具体设计**：

- 文件 `frontend/browser-tests/oracle-workspace.spec.mjs`，**只在 next project 下运行**。
- 因此必须改 `frontend/playwright.config.mjs:46`，把 `"**/oracle-*.spec.mjs"` 加进 legacy 的 `testIgnore`；并改 `:53-54` 的注释（现在写的是「oracle 对照 spec…同时纳入两个 project」，与本文冲突）。**加完 legacy 基线仍是 74**，数字不变。
- 两个 context：`browser.newContext({ baseURL: 'http://127.0.0.1:4173' })`（legacy）与 `{ baseURL: 'http://127.0.0.1:5174' }`（next），**同一个后端、同一份测试数据**（`webServer` 已是顶层数组，两条入口本就同时起）。
- **两侧各建一个测试项目**（避免写操作互相污染，设计 §5.2），因此两侧的 `project_id` 字面量必然不同。归一化规则如下，且**必须是唯一一条**：

  1. 每侧声明自己的主 `project_id`；比对前把该侧 trace 里出现的这个字面量替换为占位符 `{PROJECT}`；
  2. 附加断言：**同一侧出现的其它 `project_id` 不被归一**（它必然产生 diff）——这比不归一更强，能直接抓住「请求了别的项目」；
  3. 归一化必须在 spec 顶部注释里写明理由与作用范围。**禁止静默归一**——那会退化成假通过。

- **每条用例断言两侧 `trace.length > 0`**（`expect(legacyTrace.length).toBeGreaterThan(0)` 与 next 侧各一条）。这是硬要求，不是可选。
- **比较用 `diffTracesOrdered`**（序列语义）：新版跑在 Vite dev server 上即开发模式 React，StrictMode 双调用 effect 会让重复请求成为**预期内最可能出现的真实差异**，而集合语义 `diffTraces` 对此返回空 diff。StrictMode 的相邻重复对用**一次显式归一**消掉，**不退回集合版**。
- **action 结束前显式等网络落定**（`request-trace.mjs:26-35` 的契约要求），否则 debounce 与 effect 请求会被静默漏掉。
- **认证**：`.env` 默认 `AUTHENTICATION_ENABLED=false`（`backend/main.py:187`），本地无需 cookie；spec 仍写成「若 `authEnabled` 则把 legacy context 的 cookies 复制给 next context」，避免 CI 变体下静默 401。
- 已知陷阱：计划 1 文档 `:1552` 的示例假设 `diffTracesOrdered` 返回数组（`expect(...).length`）——**shipped 实现返回对象 `{onlyInLegacy, onlyInNext}`**。权威版本是 `helpers/request-trace.test.mjs:70-73`，计划 2 内嵌代码块必须与之逐字对齐。

### 5.3 基线不可复现的机制（硬要求 ③）

**新建 `frontend/scripts/verify-legacy-baseline.mjs`**：

- 跑 `--project=legacy` 默认 3 次，每次用 JSON reporter 收集结果（`--reporter=json` 输出到临时文件，跑完清理）。
- 对每次失败按**已知签名**分类：
  - `strict mode violation` 且涉及 `#note-editor` → 「双运行时痕迹（环境性）」：React 的 `DocumentEditor` 与旧版 Alpine textarea 同 id 并存，是评审确认根因在冻结基准里的残留；
  - `expect.poll` 用满超时且落在 `agent-harness-rebuild.spec.mjs` → 「环境性（负载竞态）」；
  - 其它 → **「可疑：必须人工确认是否为真实 oracle 差异」**。
- 判定口径：**≥2 次干净（74/0）且无「可疑」→ 通过**；出现任意「可疑」→ 失败，必须人工分诊。
- **不设 retries**（`playwright.config.mjs:38-39` 已写明理由：重试会把真实 oracle 差异一起吞掉）。
- 测量前必须 `rm -rf .playwright-data`（design §12 第 9 条的既有要求）。
- 脚本输出一张表进计划 2 的收口记录：每次的 passed/failed 数 + 失败分类 + 判定。

---

## 6. 任务切分（11 个 Task）

沿用计划 1 的 Task 骨架（一句话目标 → `Files:` → `Interfaces:` → 编号 Step，末步必为提交），沿用 SDD 派发链路（`task-brief` → 实现 → `task-N-report.md` → `review-package` → 评审 → `progress.md` 台账）。三个继承约束：`.superpowers/sdd/` 被 gitignore（永不提交）、brief 是派发时快照（计划修订后重派必须重跑 `task-brief`）、fix 轮追加到同一份报告不新开文件。

| # | Task | 关键产出 |
| --- | --- | --- |
| 1 | 基石 | `@tanstack/react-query` + `zustand` 依赖；`api-client.ts` 146 行搬运（测试改 vitest）；`project-service.ts` / `document-service.ts` 骨架；`ui-store.ts`；门禁跑绿 |
| 2 | 外壳 | AppShell 真实布局、IconRail、SidebarResizer、侧栏折叠/宽度、768 断点响应式、localStorage 键保持；**保留 `data-react-app` 与 TokenProbe 挂载点**（如需挪动先改 `next-design.spec.mjs`） |
| 3 | 项目作用域 | query key 约定、项目列表/创建/切换/删除、`ProjectGate`、`ProjectCreator`、context rail 项目块；**并落第一个 oracle spec（项目切换路径）**——汇合机制必须在第一个功能切片落地，不留到收尾 |
| 4 | 文件树 domain | `folder-tree.ts`（纯函数化）、`sort.ts`（两处合一处）、`note-lookup.ts`、`path-utils.ts`、`system-notes.ts` + 伴随单测 |
| 5 | 文件树 UI | `FilePanel` / `FileTree` / `TreeRow` / `FavoritesSection`：文件夹与笔记行、展开折叠、排序切换、全展开/全折叠、收藏区、项目根、空态；aria 契约（可访问名走 `t()` 而非硬编码） |
| 6 | 笔记与文件夹 CRUD | `NewItemDropdown`、`TemplateModal`、`NameModal`、`ConfirmModal`；新建/重命名/删除笔记与文件夹；拖拽移动（含 MIME 契约与 D1 的处置）；乐观更新改精确失效 |
| 7 | 文档会话 | `editor-document.ts` 9 reducer 搬运 + `state/document-session.ts` + `DocumentSurface`（占位编辑面）+ open/save + 迟到保存拒绝 + draft 不进 query cache |
| 8 | 首页网格 | `HomeGrid` / `Breadcrumb` / `StatsBar`：网格、面包屑、统计条、空态、无项目态、欢迎英雄；删除与打开 |
| 9 | Quick Switcher | Cmd/Ctrl+Alt+P、最近笔记、键盘导航、打开笔记（**不是 Ctrl+K**） |
| 10 | oracle 补齐 + 基线机制 | `oracle-workspace.spec.mjs` 覆盖 §3 列出的全部关键路径；`verify-legacy-baseline.mjs`；`playwright.config.mjs` 的两处改动 |
| 11 | 收口 | `slice-map.mjs` + 生成脚本加切片列 + 未归属统计；`behavior-coverage.md`；冻结核对；记录 `docs/implementation/react-rewrite-plan-2.md`；设计文档 §10 加链接；bundle 与字体增量的实测记录 |

---

## 7. 验收

**必跑命令与口径**

| 命令 | 口径 |
| --- | --- |
| `npm --prefix frontend run gate:app` | 退出码 0（含 `build:app`） |
| `npm --prefix frontend run gate:app:fonts-free` | 退出码 0（无字体载荷环境） |
| `npm --prefix frontend test` | 旧版单元 **44 passed / 0 failed**（数字与构成都不得变：6 + 16 + 22，见 §4.1 陷阱 1） |
| `npm --prefix frontend run test:browser:app -- --project=legacy` | 按 §5.3 机制判定（74 用例，允许至多 1 例环境性失败且必须被脚本分类） |
| `npm --prefix frontend run test:browser:app -- --project=next` | 全绿；新增用例数记录为新基线（计划 1 时为 15） |
| `oracle-workspace.spec.mjs` | 全绿，且每条用例两侧 `trace.length > 0` |
| `node scripts/extract-alpine-inventory.mjs` | 未归属行数 = 12 |
| 冻结核对 | `git log --oneline <计划起点>..HEAD -- frontend/app.js frontend/index.html frontend/react/` 输出为空；`git status --short` 为空 |
| bundle 与字体增量 | 记录本切片的 gzip 增量（计划 1 基线：新版入口 75.17 kB） |

**停止条件**（继承设计 §11，另加本切片特有的两条）

- 既有：draft / revision / 项目隔离 / 作者确认边界出现不可解释回归；两版无法确定单一状态权威；需要改后端数据合同；出现无文本说明的 loading/error 状态。
- **新增：若 oracle 需要放宽或新增归一化规则才能通过，必须停止并请求决策**——需要放宽说明差异是真实的，这属于行为回归而非测试问题。
- **新增：若为让 legacy 基线变绿而不得不开 `retries`，必须停止**——那会同时掩盖 oracle 差异。

---

## 8. 有意偏离清单（必须逐条写进计划与收口记录）

本条清单是「严格对齐现有功能」的例外台账，缺一条就变成静默的行为丢失。

1. `saveExpandedFolders()` 死调用不搬 → **拖拽已展开文件夹在旧版是静默失败的，新版会真的移动**（见 D1）。这是**修复**一个旧版缺陷，属于有意偏离。
2. 160ms 全量快照轮询、`documentTreeRevision` 整串比较不搬。
3. 双事实源合并（`favorites`/`favoritesSet`、`_sharedNotePaths`/`_List`、`folderTree` 副本）。
4. 乐观更新失败不再整树重拉，改精确失效。
5. 笔记保存按 last-write-wins，**不实现 409 冲突分支**（D4）。
6. Quick Switcher 绑定以代码为准（Cmd/Ctrl+Alt+P），`Ctrl+K` 在编辑器内是插入链接（D5）。
7. icon rail 只渲染本切片已迁移入口，不渲染禁用态占位（§1.4）。
8. 移动端底部标签栏部分覆盖，非 Files tab 延迟到对应切片（§1.4）。
9. 顶层与嵌套排序规则合并到一处（旧版分裂在 `index.html:7366` 与 `app.js:8572-8574`）。
10. `_scanSourceLandmarks` / 语法高亮蒙层相关的 DOM 测量代码不在本切片（随 CM6 消失）。

---

## 9. 风险

| 风险 | 处理 |
| --- | --- |
| oracle 的 `project_id` 归一被滥用成「掩盖差异」 | 归一规则唯一且必须具名、必须附「同侧 id 恒定」断言；需要新增规则即触发停止条件（§7） |
| oracle spec 需要两个 dev server 同时活；CI 无字体载荷时 next 起不来 | 继承既有缺口（`hasFontPayload` 守卫）；oracle 在 CI 中同样不跑，**必须在计划里显式记录这一点**，不得让「CI 绿」被读成「oracle 通过」 |
| 新版与旧版同 id 元素并存导致 legacy 基线抖动 | 本切片不动 `react/`（冻结），抖动照旧；按 §5.3 机制分类，不靠重试掩盖 |
| 文件树与首页网格数据不同源 | 强制共用 `['notes', projectId]` / `['folders', projectId]`，两处渲染同一 query |
| 搬运时「顺手重构」 | 只有副作用剥离（`buildFolderTree` 等三处）被授权，其余原样搬；改进留到有测试保护之后 |
| 计划文本与 shipped 实现漂移（计划 1 的教训 ⑥） | 计划内嵌代码块必须与仓库现状逐字节对齐；引用 `request-trace` 时以 `helpers/request-trace.test.mjs` 为权威，不照抄计划 1 的过期示例 |
| 新增测试目录不被跑到（教训 ①） | 新版测试走 vitest（`src/**/*.test.{ts,tsx}`，已覆盖新目录）；`npm test` 的白名单 glob 不受影响 |

---

## 10. 挂起（不在本切片决策）

1. `calculateStats` 口径（前端正则 vs `/api/plugins/note_stats/calculate`）——设计 §6.5 挂起；`_scanTaskLines`/`calculateStats`/`extractOutline` 随统计条与编辑器在计划 6 处理。
2. 冷启动字体预算（外壳 + 典型章节 ≤ ~3.5 MB）仍未自动化，需要浏览器侧实测（设计 §12 第 4 条）。
3. Service Worker 与 `__APP_VERSION__` 的缓存契约、PWA manifest 归属——设计 §12 第 7/10 条，切换阶段关闭。
4. beautiful-ui 原语的具体引入方式（设计 §12 第 6 条）——本切片只用既有 `StatusPill`/`cn.ts`，不引入新原语。
