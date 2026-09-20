# React 重写 · 计划 2 阶段记录：工作区与文件树（第一个功能垂直切片）

日期：2026-09-20
设计：[`../superpowers/specs/2026-09-19-react-rewrite-design.md`](../superpowers/specs/2026-09-19-react-rewrite-design.md)
切片设计：[`../superpowers/specs/2026-09-19-react-rewrite-plan-2-workspace-design.md`](../superpowers/specs/2026-09-19-react-rewrite-plan-2-workspace-design.md)
（实施期间它以「已删除未暂存」的状态挂了整天，收口第二轮才恢复——见 §8）
计划：[`../superpowers/plans/2026-09-19-react-rewrite-plan-2-workspace.md`](../superpowers/plans/2026-09-19-react-rewrite-plan-2-workspace.md)
分支：`rewrite/react-frontend`　起始提交：`1ad9486`
状态：**完成**

本文件是计划 2 的收口记录。后续计划开工前请至少读 **§3（门禁结果）**、
**§4.4（收口第二轮才暴露的两条）**、**§5（oracle 覆盖与未迁移清单）**、
**§6（基线要跑到第几个 attempt 才干净）**、**§7（有意偏离清单）**、**§9（交给计划 3 的事项）**——
这几节记录的边界，只看一眼绿色的门禁输出是看不出来的。

---

## 1. 产出

- **工作区与文件树切片**（`frontend/src/`）：外壳（`shell/AppShell.tsx`、`IconRail.tsx`、
  `SidebarResizer.tsx`、`MobileTabs.tsx`、`use-global-shortcuts.ts`）、工作区
  （`features/workspace/`：FilePanel / FileTree / TreeRow / FavoritesSection / HomeGrid /
  Breadcrumb / StatsBar / ProjectGate / ProjectCreator / NewItemDropdown / TemplateModal /
  NameModal / ConfirmModal / QuickSwitcher / WorkspaceMain / hooks / mutations / errors /
  overlay / graph / project-state / homepage / useFolderTree、`document/DocumentSurface.tsx`）、
  domain 搬运（`folder-tree`/`sort`/`note-lookup`/`path-utils`/`system-notes`/
  `filename-validator`/`quick-switcher`/`editor-document`）、services（`api-client` 逐字搬运、
  `project-service`、`document-service`）、state（`ui-store`、`document-session`）。共 41 个测试文件 / 391 条单测。
- **行为清单的覆盖机制**：`frontend/scripts/slice-map.mjs`（有序切片表：数组顺序 = 优先级仲裁顺序）、
  `extract-alpine-inventory.mjs` 的「切片」列 + 「切片归属」一节 + `--check` 自检模式
  （npm script `check:slice-map`，**接在 `gate:app:fonts-free` 里**——它不写文件、不需要构建，
  适合进 CI；此前它只靠人记得手敲）、
  人工台账 [`behavior-coverage.md`](behavior-coverage.md)（逐切片登记 + 未覆盖条目逐条带原因与归属）。
- **oracle 对照**：`frontend/browser-tests/oracle-workspace.spec.mjs`（**13 条用例**，
  同一 spec 内开第二个 `browser.newContext`，两侧 trace 在单条断言里汇合）。
- **legacy 基线机制**：`frontend/scripts/verify-legacy-baseline.mjs`（3 次运行 + 失败分类 + 判定），
  `npm --prefix frontend run verify:legacy-baseline`。
- **契约**：`behavior-contracts.md` 由 118 条增至 **122 条**（新增 BC-0119–BC-0122，§7 与 §4 的对应条目）。

---

## 2. 实测数据

全部由控制器在 2026-09-20 的 **`HEAD` = `944bafc`** 上**顺序**实跑（脚本
`.superpowers/sdd/verify-head-2026-09-20.sh`、原始输出同目录 `.log`；该目录不进版本库）。
顺序而非并行：浏览器套件争 `dist-app/` 与 4173/5174 端口，并行会让数字失去意义。

| 项 | 值 | 测法 |
| --- | --- | --- |
| 行为清单条数 | **2187 条 / 2255 次出现**（`index.html` 的 Alpine 指令） | `node frontend/scripts/extract-alpine-inventory.mjs` 输出 |
| 切片归属 | `plan-2-workspace` **347**、`plan-3-story` 863、`plan-5-agent` 171、`plan-4-settings` 496、`plan-6-editor` 298、**未归属 12** | 同上（`--check` 逐项断言） |
| 行为契约条数 | `BC-*` **122 条**（另有 §6 的 306 个 `app.js` 方法） | `behavior-contracts.md`，人工维护 |
| **新版首屏 bundle**（生产构建） | `app.html` **2.09 kB**（gzip **1.08**）／`app-BG1_HoC0.css` **121.26 kB**（gzip **15.17**）／`app-CztbK6FL.js` **362.33 kB**（gzip **107.90**）→ 合计 **485.68 kB / gzip 124.15 kB** | `npm --prefix frontend run build:app`（`gate:app` 的最后一步） |
| **bundle 增量** | 计划 1 的空壳基线 **75.17 kB gzip** → 本切片 **124.15 kB gzip**，净增 **≈ +49.0 kB gzip** | 两次 `build:app` 的三个 gzip 数字之和相减 |
| 新版构建模块数 | **1805 modules transformed**（计划 1 空壳为 31） | 同上 |
| 思源黑体分片数 / 载荷体积 | **342 片 / 33,061,284 B = 31.53 MiB**（**本切片未变**，逐字节相同） | `public/fonts/*.woff2` 逐片 `statSync` 求和 |
| 冷启动字体分片请求数 | **57 片**（无项目空库）→ **76 片**（库里有项目、首页渲染出网格/欢迎态） | Task 8 实测（两次 57 一致），判据注释留在 `next-design.spec.mjs:58-62`，上限按最坏值 76 取 **128** |
| 新版单测 | **391 passed / 0 failed**（41 个文件） | `npm run test:unit:app`（`gate:app` 内）；另在四档 locale 下各跑一次，全部 391（§4.4 第 16 条） |
| 旧版单测 | **44 passed / 0 failed**，构成 6 + 16 + 22 | `npm --prefix frontend test`（构成逐条单跑复核，见 §3） |
| next 浏览器 | **42 passed / 0 failed**（1.7 分钟） | `npm --prefix frontend run test:browser:app -- --project=next` |
| legacy 浏览器 | **判定通过**（第 4 个 attempt 三次全干净 74/0）；前 3 个 attempt 各撞到一次抖动、判定均为失败，逐条分诊见 §6 | `npm --prefix frontend run verify:legacy-baseline`（§6） |
| 后端回归 | **354 passed**（后端零改动，跑一次确认） | `PYDANTIC_AI_NO_BANNER=1 .venv/bin/python -m pytest -q` |

说明：

- **bundle 增量是设计 §12.3 挂钩的那一项**：计划 1 只测了空壳的 75.17 kB gzip，本切片第一次
  给出「真实功能切片」的代价 ≈ +48.9 kB gzip（含 `@tanstack/react-query`、`zustand`、
  全部组件与领域层）。**这不含字体分片**——字体是按需加载的，不进 bundle。
- **字体载荷总量本切片未变**（342 片 / 31.53 MiB），变的是**冷启动时实际请求的分片数**：
  31 → 57（外壳）→ 76（首页网格渲染后）。三档字重 × 114 片的载荷规模不变，
  所以 `fetch-cjk-font.py` 的 36 MB / 单字重 12 MiB 阈值都不受影响。
  设计 §12 第 4 条的**冷启动预算（外壳 + 典型章节 ≤ ~3.5 MB）仍未自动化**——
  本记录只提供实测值（57/76 片），**不声称它是自动关闭的**。
- 「行为清单条数」的口径是**可逐条执行的清单行数**；「出现次数」是设计 §9.1 的口径。
  生成物只覆盖 `index.html` 的 Alpine 指令，`tests/test_story_ui.py` 的 301 条断言与
  `app.js` 的 306 个方法在 `behavior-contracts.md` 里。**在生成物里找不到某个行为，不等于它不存在。**
- bundle 数字在本计划里被测过三次，只差在 0.6 kB 原始体积内，但**不全是抖动**，逐段写清：
  `e3e3dd9` JS 361.72 kB / gzip 107.72 → 收口树 JS 361.90 / gzip 107.78（这两次之间**无代码差异**，
  +0.18 kB 属产物哈希与压缩抖动）→ 本表 `944bafc` JS 362.33 / gzip 107.90（**+0.43 kB 原始 / +0.12 kB gzip**
  是 Bundle B 的生产行：`ui-store` 的锚点 + `FilePanel`/`WorkspaceMain` 两处读写，见 §4.2 第 3 条）。
  收口记录以本表（HEAD 上的实测）为准。

---

## 3. 门禁结果

全部由控制器在 2026-09-20 的 **`HEAD` = `944bafc`** 上实测（`--self-test` 与 §6 的基线 attempt 3–4
跑在同一棵树的内容上；attempt 1–2 在 §4.4 第 17 那条修复之前，逐次注明）。命令与输出如下。

| Gate | 命令 | 结果 |
| --- | --- | --- |
| 新版聚合 | `npm --prefix frontend run gate:app` | **退出码 0** |
| ├ 类型检查 | `npm run typecheck:app` | 退出码 0（无输出） |
| ├ 新版单元 | `npm run test:unit:app` | `Test Files 41 passed (41)` / `Tests 391 passed (391)`；另在四档 locale 下各跑一次全部 391（§4.4 第 16 条的表） |
| ├ 脚本单元 | `npm run test:scripts` | `# pass 22` / `# fail 0` |
| ├ 纪律门禁 | `npm run check:discipline` | `三条硬纪律检查通过（已扫描 96 个文件）` |
| ├ 切片表自检 | `npm run check:slice-map` | **退出码 0**（Fix pass 1 新接入，见 §4.3 第 10 条） |
| └ 新版构建 | `npm run build:app` | `✓ 1805 modules transformed` / `✓ built in 1.72s`（bundle 见 §2） |
| 无字体子集 | `npm --prefix frontend run gate:app:fonts-free` | **退出码 0**（同上五项，不含 build） |
| 旧版单元 | `npm --prefix frontend test` | **44 passed / 0 failed**（`# tests 44 / # pass 44 / # fail 0`），构成 **6 + 16 + 22** |
| 旧版类型检查 | `npm --prefix frontend run typecheck` | 退出码 0（`tsconfig.react.json` 不受影响，输出为空） |
| next 浏览器 | `npm --prefix frontend run test:browser:app -- --project=next` | **42 passed**（1.7 分钟；16 helper + 13 oracle + 8 shell + 3 document-session + 2 design，逐文件条数已核） |
| legacy 浏览器 | `npm --prefix frontend run verify:legacy-baseline` | **通过**（attempt 4：干净 3/3 次，环境性 0，可疑 0）；attempt 1–3 各判定失败，六列明细与逐条人工分诊在 §6 |
| 切片表自检 | `npm --prefix frontend run check:slice-map`（= `node frontend/scripts/extract-alpine-inventory.mjs --check`） | **退出码 0**：`2187 条 / 2255 次出现；SLICE_MAP 的 22 个区间项与 5 个切片合计全部等于 expected；未归属 12 条且 BI- 列表逐字相同`（同一件事也在 `gate:app:fonts-free` 里跑一遍） |
| 会话自检 | `node frontend/scripts/verify-legacy-baseline.mjs --self-test` | **退出码 0**：18 条夹具全 `ok`（分类器 / 判定 / 收集计数 / 重试检测 / 交叉检查 / 「跑满整套」三向，§4.4 第 17 条） |
| 冻结核对 | 见 §8 | **空输出** |
| Python 回归 | `PYDANTIC_AI_NO_BANNER=1 .venv/bin/python -m pytest -q` | **354 passed**（后端零改动） |

**44 的构成（冻结数字，逐条单跑复核过）**：

| glob（`package.json` 的白名单） | 条数 |
| --- | --- |
| `*.test.js`（`editor-document.test.js` 1 + `story-language-service.test.js` 5） | **6** |
| `react/**/*.test.mjs`（7 个文件） | **16** |
| `scripts/**/*.test.mjs`（`check-discipline.test.mjs`） | **22** |
| 合计 | **44** |

**`--check` 的可证伪性（不是写完就绿）**：本收口新加的三条断言各自做过反向验证——
① 把 `Quick Switcher` 一级的 `expected` 从 22 改成 21 → 退出码 1 并打印
`切片 plan-2-workspace 应为 346 条，实测 347 条`；
② 把两段的 `expected` 一加一减（**切片合计仍然相等**）→ 退出码 1，**逐区间**断言各自报出
`区间「Quick Switcher」… 应为 21 条，实测 22 条` 与 `区间「移动端底部标签栏（部分覆盖）」… 应为 25 条，实测 24 条`
（这条正说明「同一 slice 多段合并后比较」会互相抵消，所以实现里**两种比对都做**）；
③ 把未归属列表的一个 id 从 `BI-2183` 改成 `BI-2184` → 退出码 1 并逐字打印实际/期望两份列表。
另核对 `--check` 前后 `behavior-inventory.md` 的 sha256 完全相同（**不写文件**）。

**生成物的 diff 形状**（`git diff` 机器核对，不是肉眼）：2187 → 2187 行 `BI-` 行、
除新增「切片」列外**逐字段 0 处差异**、每一行的单元格数从 6 变 7；
非 `BI-` 行只有三处变化：`:165` 的列数文案、新增的 `## 切片归属` 一节、
清单表头多一列。`BI-` 编号与既有 97 条 `BC-` 回指**零位移**。

---

## 4. 与设计的偏差

### 4.1 计划内已声明、开工前评审确认的 14 条（逐条抄录，一条不少）

| # | 设计原文 / 状态 | 本计划的处置 | 理由 |
| --- | --- | --- | --- |
| 1 | §6 Task 1：`project-service.ts` / `document-service.ts` **骨架** | 一次落地**本切片要用的完整服务面**（含 `signal` 参数） | services 是纯函数、可用注入的 `fetchImpl` 全部离线测；半成品只会把工作推给更难测的任务，而请求形状是 oracle 对齐的前提 |
| 2 | §4.1：`editor-document.js` **9 个 reducer** | 实测是 **9 个导出**（6 个纯 reducer + 3 个工厂）；剔除 `createTextEditorAdapter`，其余 8 个连同 3 个私有辅助一起搬 | 照「9 个 reducer」的字面理解会漏搬或误删；`createEditorDocumentStore` 无运行期使用者但仍在保留范围内（剔除清单由设计显式给出，只有 `createTextEditorAdapter`） |
| 3 | §4.1 的搬运清单**未含** `FilenameValidator` | 补搬为 `domain/filename-validator.ts`（Task 6） | 创建/重命名路径的全部校验语义都在它里面（禁用字符、Windows 保留名、结尾点/空格），是用户可见行为 |
| 4 | §3：oracle 覆盖「重命名笔记（**走 `/api/notes/move`**）」 | 按旧版实现：`POST /api/notes/{新}` + `DELETE /api/notes/{旧}`（`app.js:12017`/`:12023`） | 设计这句与旧版不符。若按设计走 `move`，oracle 会报出**真实差异**（两侧请求序列不同）——那属于行为回归，不是测试问题 |
| 5 | §5.2：归一化规则「必须是唯一一条」（`{PROJECT}` 替换） | 另有两条：StrictMode 相邻重复折叠（设计自己授权的）、以及**旧版侧「未迁移清单」删除**（附录 C） | 逐位比对不做对齐：不删旧版那些**本切片尚未迁移**的旁路请求（打开项目时并发的那 10 条 `/api/story/*`、`/api/tags`、`/api/shared-notes`、语义分析），比对会整体错位。清单有四条护栏（只见旧版、逐字具名、必须命中、必须写明归属计划与关闭判据），且**只允许缩短**。**2026-09-20 更正**：本节原先把这条旁路请求写成 `/api/story/state`，**该路由不存在**（`grep backend/*.py` 0 命中）；旧版是 `loadStoryState()` 用 `Promise.all` 并发 10 条拼出来的（`app.js:2557–2600`），也就是 §5.2 表格里那 10 行。计划 3A 的 §9 已按实测口径接手 |
| 6 | §2：只列了 4 项必须保留的锚点 + 拖拽 MIME | 增补一份 DOM 契约对齐清单（附录 B） | 复用**表面自身**的 id/class/role/可访问名，切换阶段（计划 7）能少改一批断言；不复用 `#legacy-*` 与 `react/` 层的 `data-react-*` |
| 7 | §4.1：`escapeHtmlAttr` 在搬运清单里 | 搬进 `domain/path-utils.ts`，**无运行期使用者**（只有单测） | 它是本仓唯一的 HTML 转义口径；React 不需要它，但计划 6 的 Markdown/preview 需要一处权威实现。若评审认为属死代码，请连同设计一起改，不要在实现里静默删 |
| 8 | §7：`npm test` 必须保持 **44**（构成 6+16+22 不变） | 因此**不新增 `scripts/*.test.mjs`**：新脚本的自检走 `--self-test`（基线分类器）与 `--check`（切片表） | 新增 `scripts/` 测试会改变 44 这个被设计钉住的数字；而这两个机制都需要回归保护，所以用脚本自带模式提供。若评审更希望「计数可以增长、构成如实记录」，应显式修订设计 §7 |
| 9 | §5.1：覆盖台账「逐切片登记」 | 由 Task 11 统一填写；Task 3–9 各自在 `task-N-report.md` 里记录本任务的覆盖来源 | 让每个任务的报告先于台账成为事实来源，避免台账在实施中途被反复改写 |
| 10 | 设计 §8.5 / 迁移计划 Stage 5：toast 属设置与全局交互 | 本切片用 `ui-store.panelError` + 内联 `role="alert"`，**不引入 toast 体系** | 停止条件要求「不允许无文本说明的 error 状态」，所以失败必须可见；但完整 toast 体系属计划 4，提前引入会与它冲突 |
| 11 | §2 文件结构里没有样式文件 | 不新增 CSS 文件，工作区样式全部 Tailwind utility | 设计 §7.2：采用 Tailwind v4 意味着旧 CSS 是重写而非搬运；`globals.css` 属 beautiful-ui 基础层，只保留不改 |
| 12 | §6 Task 9：Quick Switcher「最近笔记」 | 保留旧版语义：空查询返回 `notes` **前 10 条**（不是按修改时间）；同时记录旧版 `allNotes` 是**不存在的字段**（初始结果那行代码恒为空） | 搬运纪律；「最近」是文案与实现的既有不一致，改成真「最近」属新行为（已成契约 BC-0122） |
| 13 | §1.4 已登记移动端与 icon rail 的部分覆盖 | 另增两项登记：**媒体卡打开**（媒体查看器属计划 6）、**共享笔记图标**（共享面板属计划 4） | 这两项都在本切片可见的物理区间里，但不实现；必须逐条登记，不能静默缺席 |
| 14 | §5.2 只规定了汇合机制与两条红线，未讨论旧版一侧该跑哪套运行时 | **oracle 的旧版一侧排除冻结的 `react/` 迁移层**（legacy context 上 abort `agent-react.js`），跑「纯 Alpine 产品」；并新增附录 C 第 4 条规则 | `react/` 是设计 §5.1 判定「归档删除」的上一轮迁移层，由 160ms 全量快照轮询驱动取数，会在任何录制窗口随机注入请求；不排除则 oracle 的清单断言必然间歇失败（Task 3 实测触发，所有者 2026-09-20 裁定） |

### 4.2 实施中新发现、计划里没有的偏差

1. **CI 事实被写反过（on the dangerous side）**：计划与切片设计都写着「oracle spec 在 CI 中不跑」。
   实测 `.github/workflows/quality.yml` 缓存字体载荷后跑 `gate:app` + **不加 project 过滤**的
   `test:browser` → **oracle 在 CI 里会跑，「CI 绿」包含它**。Task 10 评审实测更正，
   计划的 Global Constraints 与 Task 10 Step 4 两处已改。教训：**跨计划的事实必须实测后引用**。
2. **两条工作区前置项在计划期间一直未处置**（切片设计文档的「已删除未暂存」与 `frontend/.bin` 悬空链接）：
   计划把它们记为「由所有者处置，不在任何 Task 内」，而它们直接决定 §8 的 `git status --short` 判据能否为空——
   整个实施期间那条判据都是不成立的。**收口第二轮由所有者逐条裁定并处置完毕**（恢复 / 入库 / 验证后删除），
   三条脏项与判据见 §8。教训：**「不在任何 Task 内」的东西不会自己消失**，它会把一条判据悄悄变成假的。
3. **收尾打磨轮的 Bundle B：`StatsBar` 的「新建」把下拉开在默认位置而不是按钮下方** —— 计划阶段它
   「没有执行」，登记为未覆盖条目 7；**现已在 `62dc16f` 落地并把该条关闭**（台账里编号 7 保留不复用）。
   形态：锚点从 `FilePanel` 的局部 state 提升进 `ui-store`（`newItemAnchor` 存按钮的**矩形快照**而非 DOM
   元素，避免跨渲染失效；`FilePanel.tsx:106`/`:595` 读，`WorkspaceMain.tsx:247-249` 让首页统计条与空态
   两条路径都写），`NewItemDropdown` 的定位签名与上翻逻辑（`DROP_DOWN_ESTIMATED_HEIGHT = 330`）一字未动。
   覆盖：`FilePanel.test.tsx:199`/`:243` 2 条 + `next-shell.spec.mjs` 1 条真实几何（单测必须按元素桩
   **两个不同**的矩形——jsdom 的 `getBoundingClientRect()` 恒为全 0，不桩则断言恒真）。
   证伪：去掉首页那一侧写锚点 → `expected '0px' to be '340px'`；接回 → 28 passed。
4. **计划 Step 3 模板误把 BC-0093 / BC-0096 列为本切片覆盖**：这两条是**编辑器**上的拖放目标
   （`link-drop-target` / `onEditorDrop`），属计划 6。全仓 `grep -rn 'link-drop-target' frontend/src/` 无命中。
   覆盖台账已把它们移入「未覆盖条目」并指定归属，**没有照抄模板**。
5. **`--check` 的断言被加强**：计划只说「同一 slice 多段合并后比较」，实现在那之上**另加逐区间项比对**——
   合并比较会被一加一减抵消（见 §3 的反向验证 ②），而 `index.html` 是冻结的，任何一处不等都值得报出来。
6. **`--check` 的总条数是硬编码常量**（2187 / 2255）而不是从 `expected` 求和推出：
   后者在「区间表与提取口径被一起改坏」时仍会自洽。这两个数字是设计 §5.1 的基线。
7. **`behavior-inventory.md` 的「每条格式」行一并补了 `切片` 列**（计划只要求改括号里的「6 列」文案）：
   只改括号会让同一行自相矛盾（列了 6 个字段却说 7 列），而这份仓库对「文档与实现漂移」零容忍。
8. **生成物的切片表按 `SLICE_MAP` 的首次出现顺序输出**，而不是按条数排序：那张表本身是有序的
   （数组顺序 = 仲裁顺序），生成物的顺序必须与它同源，否则读者无法从生成物反推仲裁优先级。
9. **Task 3 的 `/api/notes` 计数断言诊断指向**：`startsWith("/api/notes")` 会误吞文档读取
   `/api/notes/<path>`（正确性由逐位比对保证，但失败信息会指向错误的方向）→ 登记为覆盖台账第 30 条。

### 4.3 Fix pass 1（评审判定 Needs fixes）的补充决定

10. **`--check` 接进门禁**（评审 Minor 2）：计划里它只是脚本自带模式，**没有任何东西调用它**——
   没有 npm script、CI 也不跑，守卫的是「切片表与未归属算术」却只靠人记得手敲。
    新增 `check:slice-map` 并接在 **`gate:app:fonts-free` 末尾**（不写文件、不需要构建，适合进 CI）。
    反向验证：把 `expected` 改错后门禁确实红在它这一步；把这一步摘掉、同样的错误 `expected` 则门禁绿
    ——证明这条接线是**承重的**，不是装饰（见 Fix pass 1 报告）。
11. **逐区间项比对改为调用 `sliceOfLine`**（评审 Minor 3）：原来那个比较自己重写了一遍
    「先命中者胜」的仲裁规则（直接读 `ranges`）→ 将来改 tie-break 规则时，生成逻辑会变而守卫
    仍然自洽地通过。现在归属由 `sliceOfLine` 说了算，区间只用来把行落到**具体的区间项**上；
    另加一条「有切片但没有落进任何区间项」的计数，修掉归零时的静默空洞。
12. **覆盖台账第 6 条的理由与归属被更正**（评审 Important）：原文写「wordmark / `appName` / 演示横幅 …
    **不在本切片区间** | 计划 4」，而那 6 行（`index.html:9004-9015`）落在**首页网格区间 8953–9168**、
    生成物给它们标的切片就是 `plan-2-workspace`——也就是说它们**已经算在 347 条里**，
    而计划 4 的区间（8036–8719）**不包含**它们。这正是本机制要防的洞：到计划 7 机械遍历时，
    这 6 行会被读成「已被一个已验收的切片覆盖」。真实理由是实现里写着的
    `/static/wordmark.svg` 在新版 dev server 下不存在（`HomeGrid.tsx:65-67`）。
    已改为写明「本切片刻意不渲染 + 已在 347 之内 + 渲染前提」。
13. **两条统计条的归属写清**（评审 Minor 4）：本切片新建的 `StatsBar.tsx` 对应的是**首页网格的**统计条
    （`index.html:9040-9072`，归 `plan-2-workspace`）；旧版另有 `#editor-stats-bar`（`index.html:10077+`，
    归 `plan-6-editor`，依赖 `calculateStats`，本切片未建）。不写清会让计划 6 被记上一批本切片已交付的行为。
    （评审判定里把两条统计条说成一条，此处按实测更正。）
14. **设计文档 §10 的链接是死路径**（评审 Minor 1）：`specs/` 下的 `../../plans/…` 解析到
    `docs/plans/`（不存在），已改为与同文件第 8 行一致的 `../plans/…`；该文档的 4 条相对链接现在全部可解析。
15. **「347 条」加了限定词**（评审 Minor 5）：它容易被读成「347 条全部实现」，
    而同一节的未覆盖条目 1–4/6/8 正好落在这些区间里 → 改为明写
    「这是**归属**本切片的条数，不是**已实现**的条数」。

---

### 4.4 收口第二轮复核新发现并修掉的两条（都带反向验证）

收口记录写完之后，控制器在 HEAD 上**自己顺序重跑了一遍全部判据**（前一节的数字部分取自更早的树、
部分来自并行任务的混合工作树）。两条只有在这一次才暴露：

16. **`gate:app` 只在中文 locale 的机器上绿**（HEAD `62dc16f` 实测**退出码 1**，4 条失败）：
    `homepage.test.ts` 的三处与 `hooks.test.tsx` 的一处把**中文名当排序键**，而实现是不带 `locale`
    参数的 `localeCompare`（逐字对齐 `app.js:845-847`/`:2726`）。本机 `LANG` 未设时 Node 按 en-US
    根排序规则走，CJK 顺序与中文拼音序**整体相反** → 三条目录/笔记顺序断言全反，第四条同理
    （`默认`/`小说` 的项目名排序）。这不是「本机环境问题」：`.github/workflows/quality.yml:63` 跑的
    就是 `gate:app`，runner 是 ubuntu-latest（默认 locale `C.UTF-8`），workflow 全文没有设任何 locale——
    而 `C.UTF-8` 那一档是**实测**的，不是推断 → **CI 会红**。
    修法沿用 Task 4 评审对同一类缺陷的既定裁定：**只改测试数据为 locale 中性的 ASCII**，
    不给 `localeCompare` 传 `locale`（那是一处未授权的行为改变；生产行为仍如台账第 20 条所记）。
    副带修好一条**本来就弱**的断言：创建项目那条的期望值与 append 顺序相同，任何实现都能通过；
    换名之后期望值变成 append 顺序的反序，才真的咬住「按名称排序」。
    验证是**四档 locale × 修前修后**各跑一次全量单测（`git restore --source` 换测试文件，其余同树）：

    | 运行环境（`LANG`/`LC_ALL`） | 修前 `4 failed / 387` 还是 `391` | 修后 |
    | --- | --- | --- |
    | 不设（本机默认，Node 解析成 en-US） | **exit 1，4 failed** | exit 0，391 |
    | `C.UTF-8`（GitHub ubuntu-latest 的默认值） | **exit 1，4 failed** | exit 0，391 |
    | `C` | **exit 1，4 failed** | exit 0，391 |
    | `zh_CN.UTF-8` | exit 0，391 | exit 0，391 |

    「CI 会红」这一条不是推断：`C.UTF-8` 那一档就是按 runner 的默认 locale 实测的，
    且 `.github/workflows/quality.yml` 全文没有任何 locale 设置（`grep` 无 `LANG`/`LC_ALL`），
    它第 63 行跑的正是 `gate:app`。修后四档全绿 = 这套断言从此与运行环境无关。
    同一类缺陷在**浏览器侧不存在**，两条都查过：`playwright.config.mjs:73` 把 `locale` 钉成 `zh-CN`
    （runner 与本机同形），且 `browser-tests/*.mjs` 里 `toEqual([` 中不含 CJK 字面（`grep` 无命中）。
    四档 locale 跑的是**全量** 391 条，所以「还有没有别的 locale 依赖断言」这个问题由这次扫描一并回答：没有。
17. **`verify-legacy-baseline` 的「本次运行没有跑满整套」在真失败时假阳性**（`62dc16f` 新加的那条判据）：
    `stats.expected` 只数「按预期通过」的用例，所以**任何一条真失败**都会让它变成 73，
    于是那次失败除了自己的分类之外，还会被**追加**合成一条「这一轮没跑满整套」的可疑项——
    把人工分诊指向一个并不存在的问题（6 次全量运行里有 2 次各撞到一条负载抖动，两次都被这样追加报告）。
    修法：判据改数**执行总数** `expected + unexpected + flaky + skipped === 74` 且 `skipped === 0`。
    夹具（`--self-test` 由 14 条增至 **18 条**，退出码 0）：真失败（73/1/0 跳过）→ **不得**追加该条；
    静默丢弃（73/0/0）→ **仍然**报；跳过（73/0/1）→ 仍然报（原有夹具）。
    证伪：把判据退回 `expected !== 74` → 只有新增的那条 FAIL、退出码 1；改回 → 18 条全 ok。
    **注意这条修的是报告的准确性，不是判定口径**：出现任何「可疑」即失败的规则一字未动。

---

## 5. oracle 覆盖与未迁移清单

### 5.1 覆盖

`frontend/browser-tests/oracle-workspace.spec.mjs` 共 **13 条用例**，只在 `next` project 下跑
（`playwright.config.mjs` 的 legacy `testIgnore` 里有 `**/oracle-*.spec.mjs`）。
汇合机制是**同一个 spec 内开第二个 `browser.newContext`**（设计 §5.2 选定方案）：
单条断言同时看到两条 trace，「两条空 trace + 空 diff 读作对齐通过」这种最坏失败模式在构造上不可能发生。

| # | 用例 | 覆盖的关键路径 |
| --- | --- | --- |
| 1 | 切换项目：门禁选择另一项目后按新 project_id 重新取数 | 项目隔离（query key 含 `project_id`） |
| 2 | 打开一条笔记：点树里的行会读那一篇（两篇**不同**的笔记） | 文档读取（正文不进 query cache）、`GET /api/notes/{path}` |
| 3 | 编辑并保存：`Ctrl/Cmd+S` 一次 + 约 1 秒后的防抖一次，两侧都恰好 2 次 POST | 自动保存（1 秒防抖）、`POST /api/notes/{path}` |
| 4 | 新建笔记：命名模态输入 → POST 新路径 → 读回那一篇 | 创建 → 打开 |
| 5 | 删除笔记：行尾删除 → 确认 → DELETE 那一篇 | 作者确认边界 |
| 6 | 新建文件夹：命名模态 → `POST /api/folders` | |
| 7 | 重命名文件夹：行内重命名 → `POST /api/folders/rename` | |
| 8 | 删除文件夹：行内删除 → 确认 → `DELETE /api/folders/{整段转义}` | 路径转义口径（整段，不是逐段） |
| 9 | 拖拽移动笔记：拖到项目根拖拽区 → `POST /api/notes/move` | 拖拽 MIME + drop target |
| 10 | 首页网格删除笔记：卡片删除 → 确认 → DELETE 那一篇 | 首页网格 |
| 11 | 创建项目：创建器三字段 → `POST /api/story/projects` → 按新项目取数 | 项目切换三段之一 |
| 12 | 删除项目：项目块删除 → 确认 → DELETE 后重取项目目录 | 项目切换三段之一 |
| 13 | D1 例外：拖拽已展开的目录——旧版静默失败（不发 move），新版真的移动 | **有意偏离**的显式例外（§7 第 1 条） |

每条用例都断言：两侧 `trace.length > 0`、两侧各自的 `/api/notes*` 条数等于设计推出的数值
（这条同时钉住了旧版一侧的 react 迁移层确实被排除）、未迁移清单每一行**至少命中一次**。

### 5.2 未迁移清单（28 条，只允许缩短）

清单是 `notYetMigrated = PROJECT_TOKENS × legacyProjectBatch(token)`，
两个 token 是 `{PROJECT}` 与切换目标项目 id 两种形态 → **2 × 14 = 28 条**：

| 条目 | 归属计划 | 关闭判据 |
| --- | --- | --- |
| `GET /api/story/project`、`/chapters`、`/entities`、`/relation-types`、`/relationships`、`/proposals?status=pending`、`/proposals?status=accepted`、`/diagnostics`、`/commits`、`/rules`（10 条） | 计划 3 | 故事域落地后删除 |
| `GET /api/story/entities?project_id=…&status=active&limit=50`（来自冻结的 `story-entity-picker.js`，查询串顺序不同故单列） | 计划 3 | 同上 |
| `GET /api/templates` | 计划 2 Task 6 / 计划 3 | 新版**随项目**取模板后删除（旧版模板随项目加载，所以「打开模板模态」这个动作在旧版零请求，做不成用例） |
| `GET /api/tags` | 计划 4 | 标签面板落地后删除（注意这是 `loadNotes` 结尾那条**直接**请求，不是 2 秒防抖那条） |
| `GET /api/shared-notes` | 计划 4 | 共享面板落地后删除（旧版移动成功后也会补一条，`app.js:10535`/`:10580`） |

**明确不属于「未迁移」**：`/api/notes`、`/api/folders`、`/api/notes/move`、`/api/folders/*`、
`/api/story/projects*`、`/api/locales/*`、`/api/notes/{path}`（读/写/删）。它们全在本切片范围内，
**新版多发任何请求一律失败**（`onlyInNext`）。

### 5.3 具名缺口：重命名笔记的 oracle 用例

**本切片没有重命名笔记的控件**（`DocumentSurface` 是占位 textarea、`useRenameNote` 无 UI 调用方），
因此**重命名写入路径（`POST /api/notes/{新}` + `DELETE /api/notes/{旧}`）零 oracle 覆盖**——
只有服务层单测（`document-service.test.ts`）与 mutation 单测。
这是**如实登记的缺口**，不是伪造或把在范围内路径塞进未迁移清单。

关闭判据：**计划 6 接上重命名控件后补 oracle 用例**。
已登记在覆盖台账第 13 条与本节。

### 5.4 两种「旧版形态」不可互相搬运（重要）

- `verify-legacy-baseline` 跑的 `--project=legacy`：**完整旧版**，装载冻结的 `frontend/react/` 迁移层
  （`index.html` 引入 `agent-react.js`）。它同时是 `#note-editor` 重复 id 的来源。
- oracle 的旧版一侧：`route("**/agent-react.js*", abort)`，跑「**纯 Alpine 产品**」。

因此**「基线 74/0」不能推断「oracle 的旧版一侧是那样」，反之亦然**。
两条结论各自只在它自己的运行时形态下成立。

---

## 6. legacy 基线机制实测表（4 个 attempt × 3 次运行）

`npm --prefix frontend run verify:legacy-baseline`（每次运行前 `rm -rf .playwright-data`，
每轮都重新探测 4173/5174 是否被孤儿占用）在 2026-09-20 的 HEAD 上实测。
**跑了 4 个 attempt（12 次运行）才拿到绿色判定，全部如实登记**——只抄最后那次会把这套机制的价值抄没了。
attempt 1–2 跑在 §4.4 第 17 条修好**之前**（所以每次真失败都伴随一条冒报的「没跑满整套」），
attempt 3–4 跑在修好**之后**（同样的一次真失败只报一条）：

| attempt | 次 | passed | failed | 失败分类 |
| --- | --- | --- | --- | --- |
| 1 | 1 | 73 | 2 | environmental、suspicious |
| 1 | 2 | 74 | 0 | — |
| 1 | 3 | 74 | 0 | — |
| 2 | 1 | 74 | 0 | — |
| 2 | 2 | 74 | 0 | — |
| 2 | 3 | 73 | 2 | suspicious、suspicious |
| 3 | 1 | 74 | 0 | — |
| 3 | 2 | 74 | 0 | — |
| 3 | 3 | 73 | 1 | suspicious |
| 4 | 1–3 | 74 | 0 | —（三次全干净） |

**判定：通过**（attempt 4：干净 3/3 次，环境性 0，可疑 0；退出码 0）。
前三个 attempt 的判定都是**失败**，机制按规则要求人工分诊；分诊结果逐条：

- **attempt 1 / run 1**：`Agent 面板…上下文入口` 的 `expect.poll` 用满超时，落在
  `agent-harness-rebuild.spec.mjs` → **命中第二条已知签名，记环境性**。同一次那条 `suspicious`
  是「本次运行没有跑满整套」——那是 §4.4 第 17 条那个假阳性，当时会被读成「有个用例没执行」，
  而它只是上一条真失败的副作用。
- **attempt 2 / run 3**：`agent-harness-rebuild.spec.mjs:1043` `unknown canonical chapter write`
  → 未命中签名，按规则可疑。人工分诊：单独重跑该用例 **3 次全通过**。合成项同样来自第 17 条。
- **attempt 3 / run 3**：`ui-repair.spec.mjs:481` `设置与故事地图导航标记当前位置` → 可疑（此时判据
  已修好，只报一条，不再冒「没跑满」）。人工分诊：单独重跑 **6 次，5 通过 / 1 失败**
  （失败的是 `#story-overview-nav` 第 5 项没拿到 `is-active` 的滚动定位竞态）——
  所以这条**不是纯负载抖动，它单独跑也会抖**。该文件在本计划期间零改动
  （`git log --oneline 1ad9486..HEAD -- frontend/browser-tests/ui-repair.spec.mjs` 空输出），
  处置与「不要靠拓宽签名表变绿」的理由见 §9 第 7 条。

三个坏 attempt 撞到的是**三个互不相同**的用例，且都不在本计划改动的路径上。

机制要点（设计 §5.3）：

- 判定口径是「**≥2 次干净（74/0）且无「可疑」→ 通过**」；出现任意「可疑」即失败，必须人工分诊。
  加跑（`--runs N`）时会**同时**要求「环境性失败 ≤ 1」——否则 4 次环境性 + 2 次干净也会被读成通过。
- 两类**已知签名**：`strict mode violation` 且涉及 `#note-editor` → 环境性（两套运行时同 id 并存）；
  `expect.poll` 用满超时且落在 `agent-harness-rebuild.spec.mjs` → 环境性（负载竞态）。
  其余一律「可疑」。
- **不设 `retries`**（`playwright.config.mjs` 已写明理由：重试会把真实 oracle 差异一起吞掉）。
- 自检：`node frontend/scripts/verify-legacy-baseline.mjs --self-test` → 18 条夹具全 `ok`、退出码 0。
  夹具覆盖分类器、判定（通过与失败两个方向）、收集计数、重试检测、**失败条数与 `stats.unexpected` 的交叉检查**，
  以及「跑满整套」这条判据的**三个方向**（真失败不得冒报 / 静默丢弃必须报 / 跳过必须报，§4.4 第 17 条）。

---

## 7. 有意偏离清单（「严格对齐」的例外台账）

缺一条就变成静默的行为丢失。前 10 条来自切片设计的 §8，第 11 条是本计划实施中的 D1 修复，
第 12 条是 Quick Switcher 的「最近」口径。

| # | 有意偏离 | 说明与证据 |
| --- | --- | --- |
| 1 | **`saveExpandedFolders()` 死调用不搬** | 旧版拖拽**已展开**的文件夹会在 `app.js:10519` 抛 `TypeError`（全仓无定义）→ `POST /api/folders/move` 根本不发出、界面已乐观改过 → **静默失败、刷新后回滚**。新版真的移动。oracle 里是显式例外（第 13 条用例，两侧行为有意不对称）。契约：**BC-0119**。 |
| 2 | 160ms 全量快照轮询、`documentTreeRevision` 整串比较不搬 | `react/app/workspace-bridge.ts:187`；新版走 query 失效（硬纪律 2：状态变更必须显式通知）。 |
| 3 | 双事实源合并（`favorites`/`favoritesSet`、`_sharedNotePaths`/`_List`、`folderTree` 副本） | 单一来源 + 派生。 |
| 4 | 乐观更新失败不再整树重拉，改精确失效 | 旧版 15 处「先改本地、失败整树重拉」。 |
| 5 | 笔记保存按 **last-write-wins**，不实现 409 冲突分支 | 旧版 `POST /api/notes/{path}` 永不返回 409；后端零改动 → 前端不能凭空造 CAS。 |
| 6 | Quick Switcher 绑定以**代码**为准（`Cmd/Ctrl+Alt+P`） | `Ctrl+K` 在编辑器内是插入链接（`app.js:1276-1280`）；`index.html:10542` 的注释是错的。契约：**BC-0120**。 |
| 7 | icon rail 只渲染本切片已迁移的入口，**不渲染禁用态占位** | 死按钮比缺席更糟。 |
| 8 | 移动端底部标签栏**部分覆盖**，非 Files tab 延迟到对应切片 | 覆盖台账第 1 条逐条登记。 |
| 9 | 顶层与嵌套排序规则合并到一处 | 旧版分裂在 `index.html:7366` 与 `app.js:8572-8574`。 |
| 10 | `_scanSourceLandmarks` / 语法高亮蒙层相关的 DOM 测量不在本切片 | 随 CM6 消失（计划 6）。 |
| 11 | **D1 的修复本身**（拖拽已展开的文件夹真的移动） | 见第 1 条；这是**修复**一个旧版缺陷，属有意偏离而非「对齐」。 |
| 12 | Quick Switcher 空查询返回 `notes` **前 10 条**，不是「最近」 | 保持旧版语义；文案键 `quick_switcher.recent_hint`（两个 locale 都写「显示最近文档」）与实现不一致，属已知偏离。另：`app.js:14438` 的初始结果用的是不存在的 `this.allNotes` → 恒为空。契约：**BC-0122**。 |

另有若干**登记在案、无对应物**的偏离（不修、不假装被覆盖）：
未就绪/创建器分支是**卸载**渲染而旧版是 `x-show`（DOM 保留）；
笔记删除按钮悬停隐藏时加 `pointer-events-none`（旧版不可见但可点 → 会误删，新版封住）；
`close()` 保留草稿条目（A 项目草稿切走再切回仍在）；
全局快捷键的**新建落点**与旧版差一层（旧版在 `closeDropdown()` **之前**算落点）；
`document.title` 新版从不设置；`.MD` 大小写不对称。
**逐条带原因与归属的版本在 [`behavior-coverage.md`](behavior-coverage.md) 的「未覆盖条目」表里。**

---

## 8. 冻结基线核对

计划 2 的硬约束是「不改旧版」。收口时在 HEAD 上实测：

```bash
$ git log --oneline 1ad9486..HEAD -- frontend/app.js frontend/index.html frontend/react/ frontend/editor-document.js frontend/story-language-service.js

（空输出 —— 冻结路径在本计划期间零提交）
```

`git status --short` 在开工时有**三条与本计划无关的前置脏项**，收口时**三条全部处置完毕**
（计划把处置权写给所有者、不放进任何 Task；所有者 2026-09-20 收口第二轮逐条裁定）：

| 脏项 | 开工时的状态 | 处置 | 判据 |
| --- | --- | --- | --- |
| `docs/superpowers/specs/2026-09-19-react-rewrite-plan-2-workspace-design.md` | **已删除未暂存**（该文件在 `1ad9486` 里存在，计划全篇按 `§x.y` 引用它） | **恢复**（`git restore`），删除不入库 | 恢复后 345 行、与 `1ad9486` 的同文件一致；计划第 11 行的「上游设计」链接与 `§x.y` 指代重新有对象 |
| `docs/superpowers/plans/2026-09-19-react-rewrite-plan-2-workspace.md` | 未跟踪（5733 行） | **提交进版本库** | 与计划 1 的同款文件（`…plan-1-foundation.md`，已跟踪）一致 |
| `frontend/.bin` | 指向 `/tmp/zustest/node_modules/.bin` 的**悬空符号链接**（未跟踪） | **先验证再删**：`test -e` 判空（`/tmp/zustest/node_modules` 在、`.bin` 不在）＋全仓 `grep` 无任何配置/脚本/CI 引用 → 确认是 9-19 那次 zustand 实验的残留，`rm` 掉这一条链接（不是目录、不在 git 里） | 删除后 `git status --short` 不再出现它 |

处置后的收口提交上 `git status --short` 为**空输出**，因此设计文档里那条
「`git status --short` 空输出」判据**在收口时成立**（此前它一直不成立，§4.2 第 2 条记的就是这件事）。
未进版本库的构建产物（`frontend/agent-react.js`、`frontend/dist/`、`frontend/dist-app/`、
`frontend/public/fonts/`、`.playwright-data/`）在跑门禁时会被重新生成，属预期行为，不构成对冻结基线的修改。

---

## 9. 未决事项（交给计划 3）

1. **未迁移清单里有 26 条集中在故事域与标签/共享两个方向**。
   算术：清单一共 **28 条 = 14 个模式 × 2 个 token**（`STORY_DOMAIN` 10 + entityPicker 1 +
   `templates` 1 + `tags` 1 + `shared-notes` 1；每个模式各写 `{PROJECT}` 与切换目标 id 两种形态）；
   其中 **26 条 = 13 个模式 × 2**——即**除掉** `GET /api/templates` 那 2 条（它归本切片 Task 6）。
   计划 3 交付故事域后要**批量删除**对应条目；删除是「清单只允许缩短」的正常路径，
   但必须逐条核对关闭判据，不能为了让用例变绿而**加长**清单（加长即触发停止条件）。
2. **列表虚拟化 / 排序口径**：本切片的树与首页网格都直接渲染全量 `notes`（与旧版一致）。
   故事域进来后列表规模会变大——要不要虚拟化是**产品决策**，本切片不做，也不为它预留结构。
3. **`document.title`**：旧版在「回到首页 / 后退 / 打开笔记」三条路径都写它，新版从不设置。
   计划 3 起会新增更多导航路径，建议在计划 7 之前统一处理（或登记为显式授权偏离）。
4. **覆盖台账第 30 条**（oracle 的 `/api/notes` 计数断言用 `startsWith`）：计划 3 让清单变化时，
   这条断言的**诊断指向**会先误导排查者，建议先改再动清单。
5. **删除项目没有镜像旧版的就地移除**（台账第 31 条）与 **`patchProjectsCache` 的刷新窗口**
   （台账第 33 条）：两条都在项目列表这个共用面上，越晚处理越贵。
6. **待最终评审分诊的累计 Minor**：见 §10。它记录在本文件里而不是只留在 SDD 台账里，
   因为 `.superpowers/sdd/` 不进版本库。
7. **`--project=legacy` 那 74 个用例在全量运行下会抖，且抖动点每次不同**（收口实测 4 个 attempt
   ×3 运行 = 12 次，其中 3 次各撞到**一个不同的**用例，明细与逐条分诊在 §6）。前两条单独重跑都通过
   （3/3）；第三条 `ui-repair.spec.mjs:481` **单独跑 6 次也会失败 1 次**，所以它不是负载抖动，
   是一条真实的滚动定位竞态（该文件本计划期间零改动）。**不要**为了拿到绿色判定去拓宽「已知签名」表——
   那正是这套机制要防的放水方向。要做的是把抖动根源查掉（串行化？把那几条的等待换成显式等待？），
   或者接受「判定=失败 + 逐条人工分诊」这个成本，并把口径写进计划 3 的门禁说明。

---

## 10. 累计待最终评审分诊的 Minor（台账不随仓库走，故在此留档）

本计划的每个 Task 都有一批评审判为 Minor、**不阻塞**但不该消失的条目。
它们的逐条细节（file:line、复现方式、修复建议）在 `.superpowers/sdd/progress.md` 与
`plan-2-task-N-report.md` 里，而那些文件**被 gitignore、不进版本库**。
下面是标题级清单（按 Task 归属），供最终全分支评审分诊；已在实施中被后续轮次关闭的不在此列。

**Task 1（外壳与 i18n）**：`ui-store` hydrate 的 sortMode 未过 `SORT_MODES` 校验（初始化过了）；
`clampSidebarWidth`/sortMode 三元在 init 与 hydrate 逐字重复；settings 桌面点击即便已是 `false` 也写一次
`localStorage`；两次 locale 请求失败都静默吞掉、无诊断；`i18n.test.ts` 未钉住 `locale !== "en-US"`；
`api-client.test.ts` 用例名声称断言了 `accept: text/plain` 而实际没有；`ui-store.test.ts` 的位置与
`activePanel` 断言信息量不足；收藏写盘绕过 `write()` 助手；`query-client.ts` 的 `retry:false` /
`refetchOnWindowFocus:false` 无测试钉住；`main.tsx` 的 `initI18n().then(mount)` 无 rejection 处理；
语言载荷缺失时旧版 3 次请求 / 新版 2 次。

**Task 2（布局与侧栏几何）**：icon rail 折叠开关的可访问名用 `sidebar.toggle_sidebar`（旧版随状态变）；
两个导航地标共用同一 `aria-label`；`window.innerWidth <= 768` 与 `max-md:hidden` 的边界口径；
`SidebarResizer` 的夹取是「钉到 200/600」而旧版是「忽略越界、保留最后一次合法值」；
拖拽中卸载不复位 `body.userSelect` 与 `isResizing`（且未装 pointer capture）；
移动端哨兵的两态宽度不可判别（`-translate-x-full` 不改宽度）。

**Task 3（项目切换与 oracle 脚手架）**：`hooks.ts` 过时注释；claim 请求内联未入服务层；
`ProjectPanel` 的 `title=""`；oracle spec 的 `force:true` 该只加在 legacy 腿；spec 顶部硬编码 baseURL；
`ProjectCreator` 错误文案复用 hint key；清单命中次数未钉住；`/api/notes` 计数断言的诊断指向（§4.2 第 9 条）；
删除路径未镜像旧版就地移除；`patchProjectsCache` 的 no-op / 旧载荷覆盖窗口；认领模式文案 key 不存在。

**Task 4（domain 搬运）**：`note-lookup.ts` 的 `?? null` vs 旧版 `|| null`；`folder-tree.ts:23` 注释行号错；
`getFolderNode` 丢了 `children || {}` 兜底；`SYSTEM_NOTE_PATHS` 应为 `ReadonlySet`；
`ui-store` 自己又声明了一份 `SortMode`/`SORT_MODES`，与 `domain/sort` 形成第二个事实源。

**Task 5（文件树与收藏）**：`role="tree"` 下没有 `treeitem`；文件夹可访问名不随展开态切换；
`resetFolderTreeCacheForTests()` 导出但无人调用；`getByRole("button", {name})` 不给 `exact: true`
会同时命中行与删除按钮（已写进计划的硬要求）。

**Task 6（创建/重命名/删除与浮层）**：窄侧栏时行几何中心落在 hover 按钮上；
四个浮层 portal 到 `document.body` 后 `focus` 管理仍有细化空间。

**Task 7（文档会话）**：`unknown` 状态显示「错误」（与两级语义自相矛盾，且无 pill 文案断言）；
`DocumentSurface.test` 里 `getByRole("status")` 自身不可能失败；两条源码结构断言的形式脆弱；
`stripComments` 失败开口的两个残留边界（正则字面量含 `//`、JSX 文本里的撇号 → 可能误报，属响亮失败）；
`completeSave` 是 `failSave` 的镜像问题（非活动文档的结果被丢弃 → 拥有者永久 `saving: true`）；
`WorkspaceMain` 的过时注释。

**Task 8（首页网格与面包屑）**：`homepageNotes` 的守卫位置（已修，留痕）；token 断言在「样式里没有
`var()`」时会空转（已加 `checked > 0`）；`MobileTabs` 那条「这一支不动抽屉」的说明与旧版相反；
首页外层少了旧版的 `p-6 md:p-8`（已补）。

**Task 9（Quick Switcher 与全局快捷键）**：`getMutationCache` 计数断言不可能失败（已删/已注明）；
`checked > 0` 被上一条断言蕴含；窄化查询断言轻微降低判别力（评审要求的权衡）；
`#global-new-button` 在未就绪时仍渲染且其鼠标路径无就绪守卫（已加守卫）。

**Task 10（oracle 与基线机制）**：删除文件夹用例应删**嵌套**目录（已改）；4173 探测要放进每轮循环
（已改）；`--runs N>3` 的判定削弱（已补「环境性 ≤ 1」）；创建/删除项目用例的顺序依赖（已标 `serial`）；
`AUTOSAVE_QUIET` 依赖 `/api/config` 的 `autosaveDelayMs`（已改为自检）。

**收口自身（Task 11）**：`--check` 的总条数 2187 / 2255 是硬编码常量（刻意的，见 §4.2 第 6 条）；
生成物的「切片」列让整份清单每行都变（读取 diff 时须按 §3 的机器核对方式读）。

**收口第二轮（§4.4）留给最终全分支评审的两件事**：
① 「中文名当排序键 + 不带 locale 的 `localeCompare`」这一类缺陷**已经出现过两次**——Task 4 评审抓到
`domain/sort.test.ts` 一次并改了那一处，本收口又在 `homepage.test.ts` / `hooks.test.tsx` 里撞到第二次。
后续计划的每个切片都会写新断言，所以这一类要**全仓机械扫**（找 `toEqual` 数组里出现 CJK 字面、
且被测代码走 `localeCompare`）而不是等下一次门禁红；
② §9 第 7 条的 legacy 抖动清单，请在计划 3 之前给出一个处置（修根源 / 接受人工分诊成本），
不要靠拓宽已知签名表让它看起来不存在。
