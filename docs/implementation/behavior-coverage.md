# StoryIDE 行为覆盖台账（人工维护）

> 本文件回答一个机械问题：**每一条行为，由哪份计划的哪个测试覆盖**。
> 生成物 `behavior-inventory.md` 只给「有哪些行为」与「归属哪个切片」，
> 语义契约在 `behavior-contracts.md`。**只增不减**：状态从未开始 → 实现中 → 已验收。
>
> 到计划 7（切换收口）时，「是否全部覆盖」= 遍历本文件所有切片行 + 脚本的未归属检查
> （`node frontend/scripts/extract-alpine-inventory.mjs --check`：合计 2187 条 /
> 2255 次出现、每切片条数等于 `slice-map.mjs` 的 `expected`、未归属仍为 12 条）。
> 这两个检查一起把「覆盖情况」变成一个可机械回答的问题。

---

## plan-2-workspace（工作区与文件树）

| 列 | 内容 |
| --- | --- |
| 切片 | `plan-2-workspace` |
| 覆盖的 `BI-` 区间与条数 | **347 条 —— 这是「归属本切片」的条数，不是「已实现」的条数**：区间内仍有刻意的延迟项（未覆盖条目 1/2/3/4/6/8 就落在这些区间里，见下表）。区间：5418–5444(18)、6530–6558(20)、6616–6632(12)、6899–7205(47)、7207–7430(62)、8723–8731(4)、8953–9168(50)、10228–10318(23)、10319–10404(21)、10406–10541(44)、10542–10608(22)、10794–10889(24)。12 个区间，见 `frontend/scripts/slice-map.mjs` 的前 12 项；`--check` 逐项断言 |
| 覆盖的 `BC-` ID | BC-0011、BC-0012、BC-0065、BC-0076、BC-0098、BC-0113、BC-0114、BC-0115、BC-0117；本切片新立的 BC-0119、BC-0120、BC-0121、BC-0122 |
| oracle spec | `frontend/browser-tests/oracle-workspace.spec.mjs`（**13 条用例**，只在 `next` project 下跑；每条用例两侧 `trace.length > 0`）：项目切换、打开一条笔记（两篇不同）、编辑并保存（两侧各恰好 2 次 POST）、新建笔记、删除笔记、新建文件夹、重命名文件夹、删除文件夹（嵌套目录、整段转义）、拖拽移动笔记、首页网格删除笔记、创建项目、删除项目、D1 例外（拖拽已展开的目录——旧版静默失败，新版真的移动） |
| 其它覆盖来源 | vitest 单测**共 41 个文件 / 391 条**，其中：domain 搬运（`folder-tree`/`sort`/`note-lookup`/`path-utils`/`system-notes`/`quick-switcher`/`filename-validator`/`editor-document`）、services（`api-client`/`project-service`/`document-service`）、state（`ui-store`/`document-session`）、workspace 组件（`FilePanel`/`FileTree`/`FavoritesSection`/`HomeGrid`/`QuickSwitcher`/`NameModal`/`ConfirmModal`/`TemplateModal`/`NewItemDropdown`/`ProjectCreator`/`ProjectGate`/`DocumentSurface`/`mutations`/`hooks`/`graph`/`homepage`/`project-state`/`errors`/`useFolderTree`）、shell（`AppShell`/`IconRail`/`SidebarResizer`/`use-global-shortcuts`）；浏览器侧另有 `next-shell.spec.mjs`（8 条，含 4 条侧栏几何哨兵与 1 条统计条下拉的真实几何）、`next-design.spec.mjs`（2 条，含字体分片上限）、`next-document-session.spec.mjs`（3 条）、`helpers/request-trace.test.mjs`（16 条，对照工具自测） |
| 不来自 `index.html` 的行为 | 快捷键 `Ctrl/Cmd+S`、`Ctrl/Cmd+Alt+P`（Quick Switcher）、`Ctrl/Cmd+Alt+N`、`Ctrl/Cmd+Alt+F`；拖拽 MIME `text/storyide-path` / `text/storyide-kind`；`editor-document.js` 搬运出的 6 个 reducer（+3 个工厂）；`data-react-app` / `data-cjk-sample` / `data-token-probe` 锚点；`app.js:10590` `loadNote` / `11878` `saveNote` 的读写路径与 1 秒防抖自动保存；`app.js:8490/8596/8657` 三个 HTML 字符串渲染器承载的行级交互（点击、hover 按钮、`ondragstart`/`ondragover`/`ondrop`）；`window.$root.*` 转发层（新版无对应物，直接消失） |
| 状态 | **已验收**（本计划收口时，2026-09-20） |

**本切片对计划 Step 3 模板的一处更正（不静默照抄）**：模板把 BC-0093、BC-0096 也列进「覆盖的 `BC-` ID」，
但这两条是**编辑器上的拖放目标**（`onEditorDragOver` 加 `link-drop-target` 类、`onEditorDrop` 插入引用），
而编辑器区（`9170–10227`）是 `plan-6-editor`。全仓 `grep -rn 'link-drop-target' frontend/src/` 无命中 →
本切片**不覆盖**它们，已移入下面的「未覆盖条目」表并指定归属计划 6。本切片覆盖的拖拽侧只有：
树行的 drag start（MIME 两个）、`#sidebar-drag-zone` 与目录行的 drop target。

**两条统计条不是同一条（归属容易记错）**：

| 统计条 | 位置 | 生成物标的切片 | 本切片是否实现 |
| --- | --- | --- | --- |
| 首页网格的统计条 | `index.html:9040-9072` | `plan-2-workspace`（落在 8953–9168 内） | **是**，`features/workspace/StatsBar.tsx` |
| 编辑器的 `#editor-stats-bar` | `index.html:10077+` | `plan-6-editor`（落在 9170–10227 内） | 否，它依赖 `calculateStats`（设计 §10 的挂起项） |

不写清这一条，计划 6 会被记上一批本切片已经交付的行为（首页统计条），
或者反过来把首页统计条的缺口算到计划 6 头上——**已关闭的原第 7 条**（下拉定位）就是
首页统计条的缺口，所以它归本切片。

### 未覆盖条目与原因（逐条）

每条都有**原因**与**归属**。归属写「无对应物」的，是确认为架构性消失、不需要任何计划补做。
**编号是引用锚点，不是行号**：本文件与 `react-rewrite-plan-2.md` 多处按编号回指，所以关闭一条就把它
移出本表、编号保留不复用（当前空洞只有 **7**，它的去向见下面「已关闭」一节），余下编号不重排。

| # | 条目 | 原因 | 归属 |
| --- | --- | --- | --- |
| 1 | 移动端底部标签栏除 Files 外的 5 个 tab 及其结果徽标 | 目标面板尚未迁移（设计 §1.4） | 计划 3/4/5 |
| 2 | icon rail 的故事/设置/Agent 入口 | 同上；**不渲染禁用态占位**（死按钮比缺席更糟） | 计划 3/4/5 |
| 3 | 共享笔记图标（`isNoteShared`） | 共享面板属后续 `GET /api/shared-notes` 的使用方 | 计划 4 |
| 4 | 媒体查看器（点击图片/音频/视频/PDF 卡片） | 媒体渲染属编辑器计划（设计 §1.4、偏差表第 13 行） | 计划 6 |
| 5 | 媒体卡的日期/大小等元信息 | 同 4：新版不渲染媒体卡，元信息无处附着 | 计划 6 |
| 6 | `wordmark` 品牌图 / `appName` 标题 / demo 演示横幅（`BI-0837`、`BI-0838`、`BI-1696`、`BI-1697`、`BI-1698`、`BI-1937`，`index.html:9004-9015`） | **本切片刻意不渲染**（实现在 `HomeGrid.tsx:65-67`）：它们要一份应用配置（`app.js:1362` 的 `config.name`）与新版的静态资源，本切片都没有；而 `/static/wordmark.svg` 在新版 dev server 下不存在，挂上去就是一条 **404 请求**。**注意这 6 行已经在上面声明的 347 条之内**——`index.html:9004-9015` 落在首页网格区间 **8953–9168**，生成物给它们标的切片就是 `plan-2-workspace`（**不是**区间外条目，也不在计划 4 的 8036–8719 里） | 计划 2 收尾打磨轮 / 计划 4（渲染前提：先解决 `/static/wordmark.svg` 与 `-reversed.svg` 的 404，并接上 `config.name`、`demoMode` 两个配置源） |
| 8 | `currentMedia`（媒体当前项状态） | 同 4 | 计划 6 |
| 9 | 「重复的三行导航」（`IconRail` 与 `MobileTabs` 两个导航地标共用同一 `aria-label`：`t('sidebar.workspace_navigation')`） | **旧版同样如此**（`index.html:10795` 的 `<nav role="navigation" :aria-label=…>`）；测试里必须用 `within(...)` 限定。不是缺陷，但**未登记为 DOM 契约** | 计划 7（切换收口时统一处理 a11y 面） |
| 10 | 语法高亮、语义高亮、markdown 预览 | 不在本切片 | 计划 6 |
| 11 | `calculateStats` 与统计条口径 | 不在本切片 | 计划 6 |
| 12 | 12 条未归属 `BI-` 行 | `<body x-data>` / Main Container 头部 / 库加载遮罩，由 React 根与事件系统替代。**库加载遮罩的用户可见功能（延迟加载指示）由文件树的加载骨架承担**，不是丢弃 | **无对应物**（`UNASSIGNED_EXPECTED`，本文件与脚本共同登记） |
| 13 | **重命名笔记的 oracle 用例** | 本切片**没有重命名笔记的控件**（`DocumentSurface` 是占位 textarea、`useRenameNote` 无 UI 调用方）→ 重命名写入路径（`POST /api/notes/{新}` + `DELETE /api/notes/{旧}`）**零 oracle 覆盖**，只有服务层单测 | 计划 6（关闭判据：接上重命名控件后补 oracle 用例） |
| 14 | `document.title` | 新版**从不设置**标题；旧版在「回到首页 / 后退 / 打开笔记」三条路径都写它。不影响 oracle（请求序列无差异） | 计划 7（或作为显式授权偏离登记） |
| 15 | `.MD` 大小写不对称 | 深链接一律把扩展名归一小写（`app.js:10748-10753` 的 `toLowerCase().endsWith('.md')` 再拼回 `.md`），而文件树与后端路径**大小写敏感** → 名为 `开篇.MD` 的文件无法用深链接打开。**忠实旧版**，登记不修 | 无对应物（若要修属显式授权偏离） |
| 16 | toast 表面 | 失败文案目前在**模态与面板各显示一次**；统一属设置与全局交互面（偏差表第 10 行） | 计划 4 |
| 17 | 就绪守卫的**前半段**：pending-project-action | 旧版把被守卫拦下的 action 传进 `openStoryProjectCreator` → 建完项目**自动续跑**；新版无该机制（全仓 grep 为空）→ 建完项目后要再按一次。**不是 POST 泄漏** | 计划 4（命令面板/全局交互） |
| 18 | I3 / A2 的**时序**偏离 | 旧版在 `DELETE` **之前**乐观清 `currentNote`，本实现放在 `onSuccess` → 删除失败时陈旧定时器仍会发一次 `POST`（打到仍存在、且是作者自己草稿的文件） | 无对应物（有意偏离，记入 `react-rewrite-plan-2.md` §7） |
| 19 | 单测**读不到仓根 `locales/`** | 单测跑在 `frontend/` 内且 Vite 的解析被限制在项目根（`import.meta.glob` 返回 0 项）→ 覆盖字典里的「真词条」是**手抄同步**：挡得住「占位符名被改」，**挡不住「词条文案被默默改写」** | 计划 7（堵口需给 vitest 开 `server.fs.allow` 指向 `../locales`） |
| 20 | 生产代码里**中文字符串的排序**依赖运行环境默认 locale（`localeCompare` 不带参数） | **忠实旧版**；测试已与 locale 解耦（Task 4 的 `LC_ALL=C` 缺陷），但应用行为没有解耦 | 无对应物（要改只能作为一次显式授权的偏离） |
| 21 | `WorkspaceMain` 的**项目切换关闭 / 深链接 / popstate** 三段副作用 | 只有浏览器实测 + 两个纯函数单测，**没有组件级测试**钉住 | 计划 7（切换收口时统一补） |
| 22 | `close()` 保留草稿条目 | A 项目里打的草稿切到 B 再切回**仍在**（旧版会清空并显示服务端内容）。两侧 GET 相同 → trace 一致，oracle 抓不到 | 无对应物（有意差异，登记） |
| 23 | 旧版三份 `_homepageCache` 共享单键 `folderPath` 的失效逻辑 | 设计 §4.2 明文「不搬」，改由 query 失效替代（Task 4 把「首页缓存失效」的责任转给覆盖台账） | 无对应物（由 react-query 失效机制替代） |
| 24 | `role="tree"` 下**没有 `treeitem`**；文件夹的可访问名不随展开态切换（旧版切到「收起文件夹 …」） | 行是 `role="button"`；冻结的上一轮迁移层是 `ul[role=tree] > li[role=treeitem]` | 计划 6/7（a11y 面对齐） |
| 25 | 未就绪 / 创建器分支是**卸载**渲染，而旧版是 `x-show`（DOM 保留、`display:none`） | 同文件别处（BI-0780）恰好主张相反的纪律 → 将来若出现 DOM 级对照，这里是第一个会 diff 的地方 | 无对应物（有意偏离，登记） |
| 26 | 笔记删除按钮在悬停隐藏时加 `pointer-events-none` | 旧版**不可见但可点**（会误删）→ 新版封住。修复旧版缺陷 | 无对应物（有意偏离） |
| 27 | `escapeHtmlAttr` 无运行期使用者（只有单测） | 它在 React 里不需要；保留是给计划 6 的 Markdown/preview 留一处权威实现 | 计划 6（移除需连同设计一起改） |
| 28 | `mediaIconFor`、`design/icons.ts` 的其余 10 个导出 | 本切片只用 5 个图标 | 计划 3/4/5/6（真正使用它们的切片） |
| 29 | `MobileTabs` 行几何中心在窄侧栏下落在 hover 按钮上 | 几何微瑕疵，无断言依赖 | 计划 6/7 |
| 30 | oracle 的 `/api/notes` 计数断言用 `startsWith("/api/notes")` | 会**误吞**文档读取 `/api/notes/<path>` → 未来切换期间的文档取数会误报成「迁移层没排掉」，诊断指向错误（逐位比对另行保证正确性） | 计划 3（清单变化时先修这条的诊断指向） |
| 31 | 删除项目**没有镜像旧版的就地移除** | 旧版 `app.js:6336-6337` 立刻把项目（含 unclaimed 条目）从内存列表移除；新版依赖 invalidate 重取 → 响应回来前被删项目仍在下拉里、仍可被解析成 activeId | 计划 3/4 |
| 32 | 认领模式的文案 key | `ProjectCreator` 认领态用 `story.required_project_id_name`，旧版用 `required_project_name`，而**两个 key 在两个 locale 文件里都不存在**（旧版渲染的就是缺 key 回退）→ 新版不是回归，但文案在「id 只读」的认领模式下误导 | 计划 3/4（或记为对逐字对齐的有意偏离） |
| 33 | `patchProjectsCache` 的 no-op / 旧载荷覆盖窗口 | 目录未到达时 insert 会退化成 no-op；更糟的形态是慢的初始 GET 在 POST **之后**返回，用不含新项目的旧载荷覆盖缓存 → 作者落到不是他刚建的项目上 | 计划 3/4 |
| 34 | 全局快捷键的**新建落点**与旧版差一层 | 旧版在 `closeDropdown()` **之前**算落点（`app.js:11110-11112`），因此「文件夹的 `+` 下拉还开着时按 `Ctrl+Alt+N`」在旧版落点是**那个文件夹**，新版是 `currentNote`/首页。要复刻得把下拉目标目录搬进 store（现为 `FilePanel` 本地 state），代价大于收益 | 无对应物（有意偏离；`use-global-shortcuts.ts:105-110` 的注释已如实写明） |

**已关闭、不再列入的条目（留痕，避免后来者重新登记）**：

- **原第 7 条：首页统计条与首页空态的「新建」下拉定位** —— 收尾打磨轮 Bundle B 已在 `5634801` 落地，
  本条自设的两项判据都已满足：① `ui-store.ts:99` 有 `newItemAnchor`（存的是按钮的**矩形快照**，不是 DOM
  元素——跨渲染会失效）、`:411` 有 `setNewItemAnchor`、`resetForTests` 一并清；② 从首页统计条打开的下拉
  贴在按钮下方——`FilePanel.tsx:106`/`:595` 读同一个锚点定位，`WorkspaceMain.tsx:247-249` 让首页统计条与空态
  两条路径都写它（原先只 `setNewDropdownOpen`）。覆盖：`FilePanel.test.tsx:199`/`:243` 2 条（jsdom 里按元素桩**两个不同**
  矩形，否则 `getBoundingClientRect()` 恒为全 0、断言会恒真）+ `next-shell.spec.mjs` 1 条真实几何
  （下拉 `y` = 锚点底部 + 4px、`x > 0`、与锚点水平重叠）。上翻逻辑（`DROP_DOWN_ESTIMATED_HEIGHT = 330`）原样保留。
  **编号 7 保留、不复用**（本文件与 `react-rewrite-plan-2.md` 有多处按编号回指，删行后序号出现空洞即此因）。
- 收藏行的「降级为普通 div」——`FavoritesSection.test.tsx:50-52` 现在有会咬人的断言（加回 `role="button"` 即红）。
- `rekeyPaths` 撞名守卫、被改键条目的重武装读取、`FilePanel.test.tsx` 的 `resetForTests`、两条不可能失败的断言 —— 收尾打磨轮的 6 项已在 `01be23f`/`a9dfc54` 等提交落地。
- 折叠态与旧版 `.sidebar-panel-collapsed` 的差异 —— Task 2 第三轮修复轮改为「始终挂载面板」（旧版折叠同样保留 DOM），已不是差异。


---

## 后续切片

（每份计划收口时在此追加一行；到计划 7 时「是否全部覆盖」= 遍历本文件所有切片行 + 脚本的未归属检查。）

| 切片 | 计划文件 | 覆盖的 `BI-` 条数 | 状态 |
| --- | --- | --- | --- |
| `plan-3a-story-state` | [`plans/2026-09-20-react-rewrite-plan-3a-story-state.md`](../superpowers/plans/2026-09-20-react-rewrite-plan-3a-story-state.md) | 260（工作区 header + overview 五段 225，delivery 35） | 实施中 |
| `plan-3b-story-panels` | （待派发） | 449（上下文抽屉 173 + 侧栏六面板 171 + 主内容容器/任务坞/图谱 105） | 未开始 |
| `plan-4-settings` | （待派发） | 650（15 + 97 + 328 + 56 + **故事工具区 154**） | 未开始 |
| `plan-5-agent` | （待派发） | 171 | 未开始 |
| `plan-6-editor` | （待派发） | 298 | 未开始 |
| **未归属** | — | 12 | **无对应物**（已在上表第 12 条登记） |

校验：347 + 260 + 449 + 650 + 171 + 298 + 12 = **2187** ✓
（与 `slice-map.mjs` 的 `expected` 同源，由 `--check` 每次重跑重新产出。）

> **2026-09-20 的重切**：原 `plan-3-story` 一条 863 条（计划 2 的 2.5 倍），由所有者裁定拆成
> **3A 故事状态与审阅底座** / **3B 故事呈现面** 两份计划，并把故事工作区的 tools 区整块
> （RAG 48 / jobs 37 / 统一图谱入口 18 / 备份 12 / 数据 16 = 154）**判给计划 4**。
> 总量 2187 / 2255 未动（`index.html` 冻结），逐条核对：2187 行里恰好 863 行只改了「切片」列，
> 其余字段 0 处差异、`BI-` 编号零位移。两处遗留张力写在这里交给后续计划的作者：
> ① `#story-task-dock`（8741–8853，105 条里的 46 条）是**两块功能的合并体**：故事状态
> （`storyProposals`、`refreshStoryDiagnostics`、`openStoryTools`、`toggleStoryBottomStatus`）与
> **编辑器统计**（`noteStats`、`statsPluginEnabled`、`statsExpanded`，逻辑在 `app.js:3064` 的
> `storyTaskDockStatsItems`）。归 3B 的只有故事那一半，统计那一半随计划 6 落地，
> 3B 必须把它登记成未覆盖条目而不是静默缺席。
> ② tools 区的入口按钮（`openStoryTools(...)`，如 `index.html:5411` → `BI-0002`）落在 **3A 的物理区间内**，
> 而面板本体判给了计划 4 → 3A 会渲染一个指向尚未存在表面的入口，同样必须按「渲染但不可达」逐条登记。
