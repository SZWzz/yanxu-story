# React 重写 · 计划 3A：故事状态与审阅底座

日期：2026-09-20　分支：`rewrite/react-frontend`　基线提交：`27044e9`
切片设计：[`2026-09-20-react-rewrite-plan-3a-story-state-design.md`](../specs/2026-09-20-react-rewrite-plan-3a-story-state-design.md)
（本文的 `§x.y` 指**设计文档**；总设计的章节写「总设计 §x.y」，计划 2 的写「计划 2 §x.y」）
前一份收口记录：[`react-rewrite-plan-2.md`](../../implementation/react-rewrite-plan-2.md)
状态：**待评审**（Tasks 2–9 的步骤由两条 lane 按 Task 1 的模板展开，见「派发纪律」）

**范围**：`index.html:5379–5845` 的 **260 条 `BI-`**——故事工作区 header、overview 六段
（导航/hero/章节/实体/关系/正典边界/确定性检查/故事控制/历史）、交付段，以及它们背后的
10 条并发取数与写后失效。呈现面（上下文抽屉、侧栏六面板、任务坞、图谱）在**计划 3B**。

---

## 0. 怎么读这份文件

- 每个 Task 的形态固定：**Files → Interfaces consumed → Steps（带真实命令与期望输出）→ 完成判据**。
- 派发时用 `task-brief` 从本文**逐字抽取**，brief 是派发时的快照；本文修订后重新派发必须重跑抽取。
- 一个 Task 一个提交，提交信息中文。**最后一步永远是提交**，且 `git add` 必须逐路径，禁止 `git add -A`。
- 本文的**任何一步如果按计划执行不下去（命令报错、期望值对不上、引用的符号不存在）**：
  停下，把事实与 file:line 写进任务报告，**不要绕过它**（不许 `|| true`、不许改期望值凑绿、不许删断言）。
  这类发现是本程序最有价值的产出，计划 2 靠它们改了四处自己的前提。

---

## Global Constraints

**继承自计划 1 与计划 2，一字不改**（完整原文见 `.superpowers/sdd/constraints.md`，
该文件在计划 3A 开工前会按本节重建）：

- **后端零改动**：不得修改 `backend/` 下任何文件，不得新增或修改路由。
- **旧版整体冻结**：`frontend/app.js`、`frontend/index.html`、`frontend/react/`、
  `frontend/editor-*.js`、`frontend/story-language-service.js`、`frontend/story-*.js`、旧版构建入口。
  它们是 oracle 与对照基准。
- **三条硬纪律**：① 每个可见表面只有一个渲染 owner；② 状态变更必须显式通知（禁定时器广播）；
  ③ 异步请求一律带 generation 令牌、迟到响应丢弃。
- **文档 draft 绝不进 query cache**；**service 层只返回数据**（无 DOM、无 React、不发事件、不碰 store）。
- **不引入新依赖**：Redux / React Router / 任何第二个数据源都不许。本切片**不新增 npm 依赖**
  （vis-network 的复用决策属于**计划 3B**，且已裁定走已 vendored 的 `scripts/vendor_lock.json:64`）。
- **不加载远程字体/图片/图标/CDN**；图标一律 `iconoir-react`，不得用 emoji 或文本字形充当图标。
- **界面文案与注释用中文**。
- **`npm --prefix frontend test` 保持 44 passed / 0 failed，构成 6 + 16 + 22 不变**
  → 本切片**不得新增 `frontend/scripts/*.test.mjs`**；新机制的自检走脚本自带的 `--self-test` / `--check`。
- **`src/services/**` 不得裸调 `fetch`**（`check-discipline.mjs` 的 `SERVICE_RULE` 扫到即红）；
  `src/` 内不得出现 `setInterval(`、`new MutationObserver` 的字面形式，**注释里也不行**（文本级匹配）。
- **必须保留的既有探针与锚点**：`data-react-app`、`TokenProbe` 的挂载位置（在 `main.tsx` 根）、
  `data-cjk-sample`、拖拽 MIME 两个。
- **oracle 四条硬要求**：每条用例两侧 `trace.length > 0`；比较用 `diffTracesOrdered`（返回
  `{onlyInLegacy, onlyInNext}` 对象）；比对**含查询串**；归一化规则唯一且具名。
  **需要新增归一化规则 = 停止条件。**
- **不加 `retries`**（`playwright.config.mjs` 已写明理由）。
- **CI 事实按实测阅读**：`gate:app`、`gate:app:fonts-free`、`test:browser`（**含 oracle spec，不带 project 过滤**）
  都在 `.github/workflows/quality.yml` 里跑；字体载荷走缓存。

**本切片新增（编号便于 brief 引用）**

- **G1 取数形状**：`loadStoryState` 的 10 条（`app.js:2557–2600`）→ **10 个独立 query**，
  key 一律 `['story', projectId, <resource>]`，proposals 按 status 分两条。
  **禁止聚合成单个 `storyState` query**（聚合 = oracle 逐位比对必红 + 重新制造单一事实对象）。
  **补注（2026-09-20 控制器实测，不改变本节已发布的步骤清单，只作为 Task 1 评审的必查项）**：
  查询串顺序是契约——旧版把 `project_id` **拼在最后**（`app.js:2408–2410`），
  proposals 实际发出 `/api/story/proposals?status=pending&project_id=X`，
  而 gap 清单逐字如此（`oracle-workspace.spec.mjs:205–207`、`:233–244`）、oracle 比对含查询串。
  用 `URLSearchParams({project_id, …})` 会把它挪到最前 → **单测全绿、Task 9 才红且报错信息误导**。
  评审必须逐字比对服务层产出的完整 URL，缺一条「完整 URL 相等」的单测就发 fix pass。
- **G2 写后失效集合** = 对应旧版调用点实际重取的那一组。旧版 `loadStoryState()` 共 **9 个调用点**：
  `app.js:1019`、`:2734`、`:5628`、`:5825`、`:6263`、`:6345`、`:6548`、`:6759`、`:11929`。
  每个写动作的 brief 必须点名它照抄的是哪一点，任务报告给 file:line。
  **「顺手只失效受影响那一条」是本切片最容易犯的错，也是 oracle 红的第一来源。**
- **G3 CAS 是承重的**：章节 `expected_revision_id`（来自 `chapter.current_revision_id`，`app.js:5860`、`:6191`）；
  实体 `expected_updated_at`（`:6463`、`:6506`、`:6516`）；关系/facts/threads `expected_revision_id`。
  冲突判定是**错误文案子串** `revision conflict`（`app.js:5867` → toast `:5868`），
  因为故事域**恒 400**（`backend/main.py:1088–1090`）、**没有 409**。
  → 新代码**不得**出现 `status === 409` 分支，也不得把 400 当不可重试信号。
- **G4 有一个 GET 会写库**：`GET /api/story/project` 省略 `project_id` 时 INSERT 隐式项目
  （`main.py:1253` → `story_state.py:577–585`）。所有故事 query 必须 `enabled: Boolean(projectId)`。
  这条要有判别性测试：去掉守卫时必须红。
- **G5 未知项目的错误码按路由不同**：多数 400（`main.py:932` + `:1088`），
  semantic 一族四处特判、其中三处 404（`main.py:2297`、`:2322`、`:2346`、`:2369`）。
  就绪/错误分支**逐路由测**，不写通用判定。
- **G6 未迁移清单只缩短**：本切片关闭 `STORY_DOMAIN` 10 模式 × 2 token = **20 条**
  （`frontend/browser-tests/oracle-workspace.spec.mjs:221–282`）。
  **禁止**为变绿加宽判定、禁止把在范围内的路径塞进清单（计划 2 §5.3 的先例是「如实登记具名缺口」）。
- **G7 不得拓宽 `verify-legacy-baseline` 的已知签名表**（计划 2 §9.7 移交）。若本切片改变了
  `ui-repair.spec.mjs:481` 所测的表面，必须复测该用例的抖动率并把数字如实进收口记录。
- **G8 四档 locale**：任何「门禁绿」的声明都要在 不设 `LANG`/`LC_ALL`、`C.UTF-8`、`C`、`zh_CN.UTF-8`
  下各跑一次全量单测（计划 2 收口实测过 `gate:app` 曾只在中文 locale 下绿）。
  新断言**不得**用中文串当排序键（生产代码是不带 locale 的 `localeCompare`，忠实搬运不改）。
- **G9 词条**：**不得新增 `locales/*.json` 的 key**。实测 `zh-CN` 有而 `en-US` 没有的 6 个键
  **全部是本切片会用的故事域键**（含 `story.chapter_revision_conflict`，即 CAS 冲突提示），
  另外 10 个 locale 相对 `zh-CN` 各缺 960 个键。缺 key 的回退形态**照抄旧版**，
  测试**钉回退形态本身**而不是手抄的英文句子（设计 §4.3）。
- **G10 覆盖机制**：`slice-map.mjs` 的 `plan-3a-story-state.expected = 260` 是 2026-09-20 定稿，
  **不得调整 `expected` 或区间去凑 `--check`**；总条数 2187 / 2255、未归属 12 条必须逐字不变。
- **G11 不进 `react/` 岛**：`react/ownership-contract.mjs` 把 `story-workspace-chrome`(:64)、
  `story-project-setup`(:72)、`story-chapters`(:88)、`story-content`(:124) 声明为 `owner: "react"`，
  本切片照旧**不改岛**（总设计 §5.1 判它计划 7 归档删除）。oracle 的旧版一侧沿用 abort
  `agent-react.js` 的办法跑纯 Alpine。每次人工目视检查必须在报告里写明看的是哪个运行时。
- **G12 契约只增**：`behavior-contracts.md` 现有 **122 条**（控制器 HEAD 实测：122 行、122 个唯一 ID、
  区间 `BC-0001`–`BC-0122`），本切片从 **`BC-0123`** 起续编、共立 **7 条**（`BC-0123`…`BC-0129`），
  既有编号与文案一条不改。**本切片内该文件只有一个写者 = Task 9 的收口步骤**（`2026-09-20` 定）：
  早期 Task 只在报告里点名契约的新实现落点，不往文件尾巴追加——否则多个 Task 追加同一文件会互相顶掉。

---

## 文件地图

```
frontend/src/
  domain/    story-labels.ts story-proposals.ts story-commits.ts story-entities.ts story-scroll-spy.ts (+各 .test.ts)
  services/  story-service.ts            # 10 条读 + 本切片写操作；搬运 storyRequest 语义（含 detail→Error.message）
  state/     story-store.ts              # 视图态：storyWorkspaceView / activeSection / 抽屉与坞的开关（本切片只用前者）
  features/story/
    StoryWorkspace.tsx StoryWorkspaceHeader.tsx StoryOverviewNav.tsx StoryOverviewHero.tsx
    StoryChaptersSection.tsx StoryEntitiesSection.tsx      # 组件名用真实语义，DOM id 保持 #story-settings-section
    StoryRelationshipsSection.tsx StoryCanonBoundary.tsx StoryDeterministicChecks.tsx
    StoryControlSection.tsx StoryHistoryDisclosure.tsx StoryDelivery.tsx
    hooks.ts mutations.ts errors.ts
  i18n/（复用，不新增 key）
frontend/browser-tests/
  oracle-story.spec.mjs                  # 新，只在 next project 跑
  oracle-workspace.spec.mjs              # 只允许**缩短** gap 清单（G6）
```

**修改**（不得新建同义文件）：`shell/AppShell.tsx` 或 `features/workspace/WorkspaceMain.tsx`
挂故事工作区入口（照计划 2 的 `#global-new-button` 就绪守卫形态）；`state/ui-store.ts`
只加视图态，不加数据态；`localStorage` 键 `storyProjectId` 逐字沿用计划 2。

---

## 本切片要立的新契约（编号从 BC-0123 起）

| ID | 语义 | 来源 |
| --- | --- | --- |
| `BC-0123` | 故事域写冲突是 **HTTP 400 + detail 含 `revision conflict`**，实现**不得**依赖 409（故事域没有 409）；冲突处置**与旧版同形**：设 `storyError` + 条件 toast + **原样上抛**，**不重载故事状态**；PATCH 成功路径是**就地替换那一条**而非重取 | `app.js:5862–5876`（实测 catch/then 全文）、`main.py:1088–1090`。**2026-09-20 更正**：本条原写「冲突后必须重载」，那是旧版没有的行为，照做会多发 10 条 GET 并被 oracle 判成偏离 |
| `BC-0124` | `GET /api/story/project` 在缺 `project_id` 时有**写副作用**；前端任何故事 query 在无活动项目时**不得发请求** | `main.py:1253`、`story_state.py:577–585`、`app.js:2405–2407` |
| `BC-0125` | overview 定位的 7 段是固定 id，且 **`story-story-control` 命中时记为 `story-canon-boundary`**（刻意不加第 7 个导航项）；**两个方向都要**：滚动驱动的 `updateStoryWorkspaceActiveSection`(`app.js:1536–1551`) 与点击驱动的 `scrollStoryWorkspaceTo`(`:1487–1497`) 各写了一份这条规则 | 源码注释即理由；只搬一份 = 点导航时高亮错段且无断言会红（设计 §2.7） |
| `BC-0126` | `#story-settings-section` 承载的是**实体列表**，与「设置」无关；id 是被冻结断言锁住的 DOM 契约 | `index.html:5645`、`app.js:1541` |
| `BC-0127` | **否定契约**：实体的证据字段（summary / aliases / `metadata.story_rule_source`）**不得影响**导入噪音判定——旧版这条是死逻辑（`app.js:6400` 与 `:6401` 返回值相同，`storyEntityHasEvidence` 全仓只有一个调用点），照搬并登记，要改须所有者显式授权 | `app.js:6386–6402`（设计 §4.3） |

---

## 任务表

| # | 任务 | 覆盖（设计节） | 依赖 | 完成判据（简） |
| --- | --- | --- | --- | --- |
| 1 | 取数形状与服务层 | §2.1 §2.4 §2.5 | — | 10 个 query 的 key/enabled/错误映射单测；G4 判别测试；`--check` 不变 |
| 2 | domain 搬运 | §4.1 | 1 | 五个新 domain 文件 + 单测；scroll-spy 归并规则有判别性（G8：无中文排序键） |
| 3 | 工作区外壳与 header | §1.4 三条入口 + **icon rail 的 `story-overview` 入口** + §2.9 挂载与布局 | 1 | 14 条 header `BI-` 逐条对照；三个「渲染但不可达」入口有反馈且进台账；**必须交付 `data-nav-icon="story-overview"` 那个按钮，否则本切片 260 条无路可达、oracle 点不到**（设计 §1.4 给了逐字 DOM 契约）；打开时壳层要复现 `index.html:1917–1943` 那五条规则的效果（侧栏收到 44px rail、文档区让位但**保持挂载**），且不得照抄一个没有规则的类名 |
| 4 | overview 导航 + hero + summary | §2.7 | 2,3 | `BC-0125` 成立；43 条对照 |
| 5 | 章节段 `index.html:5498–5605` | §2.2 §2.3 | 1,2 | **72 条**（不是 99；设计 §6.1 已把两行改细）。其中**语义面板那 40 条本切片不渲染**，逐条登记未覆盖 + 归属计划 6（设计更正第 18 条）；冲突处置按改后的 `BC-0123`——**不重载状态** |
| 6 | 实体列表 5645–5679 **+ 实体编辑稿 5606–5644** | §2.3 §2.8 | 1,2 | **48 条**（21 + 27；那 27 条物理在章节段内、语义归本任务）；`expected_updated_at`；删除 `confirm:true` |
| 7 | 关系段 | §2.4 | 1,2 | 12 条；POST/PATCH/DELETE 与错误码 |
| 8 | 正典边界 / 确定性检查 / 故事控制 / 历史 | §2.2 | 1,2 | 36 条；diagnostics 现算、commits diff/restore（restore 无 confirm 是既有事实） |
| 9 | 交付段 + oracle + 台账与收口 | §3 §5.2 | 1–8 | 35 条；`oracle-story.spec.mjs` 14 条用例；gap 缩短**恰好 20**；台账 `plan-3a-story-state` 行 |

> Tasks 2–9 的详细步骤由 lane 展开，**每个 Task 必须包含的清单在上表与设计文档里已经给全**；
> 展开时不得缩小它，也不得引入上表之外的新策略（要引入就先改本文并说明理由）。

---

## 派发纪律

1. **一条 lane ≤5 个 Task**，且按**目录所有权**划分而不是任务标题：
   lane A = Tasks 2,3,4（`domain/`、`features/story/` 的外壳与导航）；
   lane B = Tasks 5,6,7（章节/实体/关系三段，共用 `features/story/` 但文件互不重叠）；
   lane C = Tasks 8,9（审阅四段 + 交付 + oracle + 台账）。
   **三段都写 `features/story/`**，所以 lane A/B/C 之间**串行**，或按文件枚举互斥；
   控制器在派发前用 `git status --porcelain` 复核包不是「假装空闲」。
2. 每个 Task 完成后控制器**在 HEAD 实跑门禁**，不采信报告数字；`gate:app` 与
   `--check`、`npm test` 是每次合并的最低集合，浏览器与基线按 Task 9 与收口集中跑。
3. 评审发现的 Critical/Important 走同一份 `task-N-report.md` 追加 fix pass，不新开文件。
4. `.superpowers/sdd/` 永不入库。
5. **中间提交必须自洽**：不得让测试引用同提交里还不存在的签名（计划 2 的 `fd76b97` 就是这么红过一次）。
6. **实施阶段 Tasks 5–8 串行派发**（Task 1 lane F10 + 设计更正第 13 条）：`src/services/story-service.ts`
   与 `src/features/story/mutations.ts` 会被这四次改动**共同**触碰，「按文件互斥」在这里不成立。
   可并行的只有互不重叠的面（例：Task 2 的 `src/domain/*` 与 Task 3 的壳层/IconRail；
   Task 9 的 `oracle-story.spec.mjs` 与任何组件任务）。
   并行前控制器必须现取 `git status --porcelain` 复核，而不是看任务标题推断。

---

## Task 1：故事域取数形状与服务层

**Files**
- 新建：`src/services/story-service.ts`、`src/services/story-service.test.ts`、
  `src/state/story-store.ts`、`src/state/story-store.test.ts`
- 修改：`src/app/query-client.ts`（若需要，只加 key 工厂，不改默认项）。
  **更正（Task 1 lane F1/F5 + Tasks 8–9 分片，控制器复核）**：本节原先写的是
  `src/services/query-client.ts`，**该文件不存在**；query 默认项在 `src/app/query-client.ts`，
  而 key 工厂在 **`src/state/query-keys.ts`** —— 后者必须一起提交（Task 1 实际的
  `git add` 清单原本漏了它，照抄会做出一个不自洽的提交）。

**Interfaces consumed**：计划 2 的 `createProjectService` 的注入形态（`fetchImpl`）、
`src/state/ui-store.ts` 的 `storyProjectId`、`query-client.ts` 的 `retry: false`。

**前置阅读**：设计 §2.1、§2.4、§2.5；`app.js:2402–2437`（`storyRequest` 全函数）、
`app.js:2557–2600`（10 连发）、`backend/main.py:1088–1090`、`:932`、`:1253`。

**Steps**

1. 先把 `storyRequest` 的六条语义逐条写成失败测试（此时实现为空，必须看到红）：
   路径内嵌查询串的拆分（`'proposals?status=pending'`）、`projects*` **不拼** `project_id`、
   无活动项目时**抛错且不发请求**（断言 `fetchImpl` 调用次数为 0）、
   `project_id` 用 `&`/`?` 的正确拼接与 `encodeURIComponent`、
   **非 2xx 时把 `detail` 原样变成 `Error.message`**（含 detail 为对象时取 `message||code` 的分支），
   GET 的并发去重语义（同 key 并发两次只发一次）。
   ```bash
   npm --prefix frontend run test:unit:app -- src/services/story-service.test.ts
   ```
   期望：**红**，且报的是缺实现而不是缺导出。
2. 实现 `createStoryService(fetchImpl)`：10 个读方法 + 本切片用到的写方法，
   逐条落上面六项语义。**不得在 service 里 import store、不得发事件、不得碰 DOM**（既有纪律）。
3. 立 10 个 query：`['story', projectId, 'project' | 'chapters' | 'entities' | 'relation-types' |
   'relationships' | 'proposals-pending' | 'proposals-accepted' | 'diagnostics' | 'commits' | 'rules']`，
   全部 `enabled: Boolean(projectId)`、`retry: false`（沿用 query-client 默认）。
   测试必须包含 **G4 的判别性断言**：`projectId` 为空时 `list` 方法一次都不被调用
   （把 `enabled` 摘掉 → 该断言必须红，把红的那行输出贴进报告）。
4. 错误映射单测：`400 + detail "revision conflict: …"` → 服务层抛的 `Error.message` 含该子串
   （G3 的可测形式）；`400 "project not found: x"` 不被吞、不被当成 404 分支（G5）。
   **本 Task 不得出现任何 409 字面**。
5. `state/story-store.ts`：只放视图态（`storyWorkspaceView`、`storyWorkspaceActiveSection`、
   `storyHistoryOpen` 等，字段名与 `app.js` 逐字对齐），
   `resetForTests()` 一并清。**数据一律不进这个 store。**
6. 跑门禁并记录真实输出：
   ```bash
   npm --prefix frontend run gate:app
   node frontend/scripts/extract-alpine-inventory.mjs --check
   npm --prefix frontend test
   ```
   期望：三者退出码 0；`--check` 仍报 `2187 条 / 2255 次出现 … plan-3a-story-state … 260`；
   `npm test` 仍 44/0（本 Task 不新增 `scripts/*.test.mjs`）。
7. 冻结核对 + 提交：
   ```bash
   git status --short
   git add frontend/src/services/story-service.ts frontend/src/services/story-service.test.ts \
           frontend/src/state/story-store.ts frontend/src/state/story-store.test.ts
   git commit -m "feat(story): 故事域十条取数形状与服务层（CAS 文案口径与写库副作用守卫）"
   ```

**完成判据**：六条 `storyRequest` 语义各有测试；`enabled` 守卫有判别性（贴红输出）；
10 个 key 逐字符合 G1；无 409 分支；三项门禁 0；一个自洽提交。

---

---

## Task 2：domain 搬运（§4.1）

**Files**
- 新建（5 实现 + 5 测试，全在 `frontend/src/domain/`）：`story-labels.ts`、`story-proposals.ts`、
  `story-commits.ts`、`story-entities.ts`、`story-scroll-spy.ts`，各带同名 `.test.ts`
- 修改：无。**不得**碰 `story-service.ts` / `story-store.ts`（Task 1 所有）

**Interfaces consumed**：`@app/i18n` 的 `t()` 与 `@app/i18n/test-helpers` 的
`installSentinelDictionary()` / `sentinel()`——**只在测试里 import**（见步骤 2）。本 Task 不消费 Task 1 的任何导出。

**前置阅读**：§4.1、§2.7、§2.8、§4.3；G8、G9。

**Steps**

1. 先复核 §4.1 的每个行号，再动手。两条命令与输出我都跑过：
   ```bash
   cd frontend && grep -n "^        storyKindLabel(kind)\|^        storyDiagnosticLabel(code)\|^        storyRelationshipMeta(relationship)\|^        mergeStoryProposals(\|^        storyCommitDiffSummary(diff)\|^        storyEntityIsImportNoise(entity)\|^        storyEntityDisplayScore(entity)\|^        storyEntityDisplayStats()\|^        updateStoryWorkspaceActiveSection(container)\|^        workspaceSectionAtScroll(container" app.js
   cd frontend && grep -n "^        storyEntityHasEvidence(entity)\|^        storyEntityDisplayKey(entity)\|^        storyRelationStatusLabel(status)\|^        storyVisibilityLabel(visibility)\|^        storyConfidenceLabel(confidence)\|^        storyLabel(key\|^        scrollStoryWorkspaceTo(sectionId)" app.js
   ```
   `已实测` 输出：第一条给 `1499 / 1536 / 1701 / 2356 / 2374 / 2545 / 6271 / 6394 / 6408 / 6417`
   （**与 §4.1 的十个首行全部一致**）；第二条给 `1487 / 1555 / 2318 / 2323 / 2333 / 6386 / 6404`
   —— 后七条是 §4.1 **没列出的依赖闭包**，不一起搬就跑不出结果。完整去向表（右列是我复核的**全区间**）：

   | 旧符号 | 复核后区间 | 去向与注意 |
   | --- | --- | --- |
   | `storyKindLabel` | `app.js:1701–1704` | `story-labels.ts` |
   | `storyDiagnosticLabel` | `:2356–2359` | 同上 |
   | `storyRelationshipMeta` | `:2374–2382` | 同上；依赖下面三个 label |
   | `storyRelationStatusLabel` / `storyVisibilityLabel` / `storyConfidenceLabel` | `:2318–2321` / `:2323–2326` / `:2333–2336` | 同上。`storyVisibilityLabel` 用 `replace('-','_')` 只换**第一个**，与 `storySourceLabel`（`:2328–2331`）的 `replaceAll` **不同** → 照抄，不许「顺手统一」 |
   | `storyLabel` | `:1555–1557` | **不搬**：就是 `t('story.'+key)`，新版由调用方注入 `translate`（步骤 2） |
   | `mergeStoryProposals` | `:2545–2555` | `story-proposals.ts` |
   | `storyCommitDiffSummary` | `:6271–6283` | `story-commits.ts` |
   | `storyEntityIsImportNoise` / `…DisplayScore` / `…DisplayStats` | `:6394–6402` / `:6408–6415` / `:6417–6428` | `story-entities.ts` |
   | `storyEntityHasEvidence` / `storyEntityDisplayKey` | `:6386–6392` / `:6404–6406` | 同上（分别是 `…IsImportNoise` 的依赖与 `…DisplayStats` 的分组键） |
   | `workspaceSectionAtScroll` | `:1499–1521` | `story-scroll-spy.ts` |
   | `updateStoryWorkspaceActiveSection` | `:1536–1551` | 同上。**§4.1 写 `1536–1552`，实测末行 `},` 在 1551、1552 是空行** → 报告里更正，不改设计文件 |
   | `scrollStoryWorkspaceTo` | `:1487–1497` | 同上。**§4.1 没列它，但归并规则在它里面还有第二份**（`:1493–1495`）；漏搬 = 点导航项高亮错段（BC-0125 只覆盖一半） |
   | `storyProjectReady` | `:1559–1566` | 不搬（§4.1 已判：归 store 选择器，Task 1） |

2. 定死一件 §4.1 没说的事：`已实测` `grep -rn "from \"@app/i18n\"" frontend/src/domain/` **零命中**，
   且 domain 里所有 import 只指向 domain 内部（`folder-tree.ts:1` 引 `./sort` 等）→
   **domain 层现状是零 i18n、零 store、零 service**。所以 `story-labels.ts` 的形态是
   **注入 `translate: (key: string, params?: Record<string, string | number>) => string`**，
   组件侧（Task 4/5）传真实的 `t`。理由写进文件头注释：不是洁癖，是既有约定 + 让「缺 key 的回退形态」在
   单测里可控（步骤 3）。回退口径照抄：`translate(key)` 返回值**等于字面量 `story.<key>`** 时取原值——旧版
   这条成立的前提是 `t()` 缺 key 时返回 key 本身（`已实测` `src/i18n/index.ts:31`）。

3. `story-labels.test.ts`（命令同 Task 1 步骤 1 的形态：
   `npm --prefix frontend run test:unit:app -- src/domain/story-labels.test.ts`）。
   `未实测，预期`：红在 `Cannot find module './story-labels'`（缺实现，不是缺导出）。实现后四条绿：
   - `storyKindLabel('character')`：装了该 key 的哨兵 → `sentinel("story.kind_character")`；
     **不装**（`applyTranslations({locale:{},fallback:{}})`）→ 返回原值 `"character"`。
     这就是 G9 的「钉回退形态」：断言回退**行为**，不是手抄中文。
   - `storyDiagnosticLabel`：同上，且 `story.diagnostic_orphan_entity` `已实测` **两个 locale 都没有**
     → 回退分支是真实可达的、不是理论分支。断言 `storyDiagnosticLabel("orphan_entity") === "orphan_entity"`
     时**故意不装**这个 key。
   - `storyConfidenceLabel('high')`：`已实测` `story.confidence_high` 两个 locale 都缺 → 走回退。
   - `storyRelationshipMeta({status:'active',visibility:'public',confidence:'high',revision_id:'r1'})`
     === `"Active · Public · high · r1"`：前两段来自 `已实测` 两 locale 俱在的
     `story.relation_status_active` / `story.visibility_public`（测试里用**哨兵**，不写死英文），
     第三段是回退原值。分隔符是 `' · '`（半角空格 + `·` + 半角空格），漏一段或换分隔符必须红。
     `storyRelationshipMeta(null)` → `""`（`:2375` 的守卫）。

4. `story-proposals.ts` ← `mergeStoryProposals`（`:2545–2555`）。**测试数据三条硬约束**：
   - 排序键**不得用中文串**（G8）：`id` 用 `"p-1"/"p-2"/"p-10"`、时间用
     `"2026-01-02T00:00:00Z"`。生产代码是不带 locale 的 `localeCompare`，**忠实搬运、不改**
     （`plan-2` 台账第 20 条 + §4.4 第 16 条刚为这件事红过一次）。
   - 判别式 A：同 `updated_at`、不同 `id` → 第二比较键生效；把整个 `sort` 回调取反必须红。
   - 判别式 B：只有 `created_at` → 走 `left?.updated_at || left?.created_at || ''` 的第二档；
     摘掉 `|| ''` → `undefined.localeCompare` 抛 TypeError，`not.toThrow()` 红。
   - 去重：`byId.set` 后出现者胜；非数组 response（`:2547`）与无 `id` 条目（`:2548`）被丢掉，各一条用例。

5. `story-commits.ts` ← `storyCommitDiffSummary`（`:6271–6283`）。一条容易搬错的**实测事实**：
   三段文本的标签是 `sections` 数组第二项的英文字面量 `'settings'`/`'relationships'`/`'proposals'`
   （`:6272–6274`），**不是** `t(key)`；只有空态那支走 `storyLabel('no_state_changes')`。
   于是测试断言 `"3 settings · 1 relationships"` 这类串（英文标签是被搬运的常量，允许写死），
   空态用步骤 3 的回退法（不装 key → 断言字面 key 回退，而不是抄一句中文）。
   `count` 是 `added + removed + changed` 三段长度之和（`:6279`），缺任一段都要走 `|| []` 守卫。

6. `story-entities.ts` ← 5 个符号。`storyEntityDisplayStats` 读 `this.storyEntities` → 搬成**入参**，
   不引 store。必须钉的一条旧版缺陷（§4.3「与旧版同形并登记」）：`:6400` 与 `:6401` **两支都 `return false`**
   → `storyEntityHasEvidence` 在 `…IsImportNoise` 里**不改变任何结果**，带证据的 `ab` 仍算噪音。
   判别式：`isImportNoise({name:'ab', summary:'有证据'}) === true`；把它「修好」
   （`return !hasEvidence`）时这条必须红。这条进 `BC-0127` 候选，报告里写明「§4.1 未预见到」。
   其余四条：空 `name` → `true`；`/^[a-z]{2,4}$/` 的 `abcd` → `true` 而 `abcde` → `false`；混排
   （`\u3400-\u9fff` + `[a-z]{2,}`）一正一反（这里的中文是**被判定对象**、不是排序键，与 G8 不冲突，报告里
   区分清楚）；`displayScore` 的 4/2/3/1 四档逐个加减验一次。

7. `story-scroll-spy.ts` ← 三个函数。签名：
   `workspaceSectionAtScroll(container, ids, preferredId, getElement?)`（第 4 参默认
   `document.getElementById`，是**测试注入口**——那 7 个 id 在 Task 4 之前不存在于新文档，
   不注入就只能靠 DOM 桩、验不了归并）。7 个 id 与顺序逐字搬成导出常量
   `STORY_WORKSPACE_SECTION_IDS`（`:1538–1544`）：`story-continue-writing`、`story-chapters`、
   `story-settings-section`、`story-relationships-section`、`story-canon-boundary`、
   `story-deterministic-checks`、`story-story-control`。
   jsdom 的 `getBoundingClientRect()` 恒全 0、`clientHeight`/`scrollHeight` 恒 0 → 必须桩
   （`Object.defineProperty(container,"clientHeight",{value:400})` +
   `Object.defineProperty(el,"getBoundingClientRect",{value:()=>({top})})`），且**桩生效要自己钉住**：
   每个 `it` 第一句 `expect(container.clientHeight).toBe(400)`，否则整条归并断言恒真。
   `未实测，预期`：`test:unit:app -- src/domain/story-scroll-spy.test.ts` 先红、实现后五条绿：
   - **归并（BC-0125，本 Task 的判别式主断言）**：命中 `story-story-control` 时写入的 active 值是
     `story-canon-boundary`。**必须真跑的判别性检验**：把实现里对应 `:1550` 的
     `'story-canon-boundary'` 改成 `'story-story-control'` 再跑 → 这条红，红输出贴进报告。
     **为什么它不是自证的**：`ui-repair.spec.mjs:513–515`（`已实测` 行号与内容，冻结在 legacy 侧）
     滚到底断言 `storyButtons.nth(4)`——6 个导航项里的第 5 个就是 `story-canon-boundary`——拿到
     `is-active`。归并规则换一个字，那条旧版基线用例断的就不再是它现在断的东西。这条外部证据要点名。
   - 到底判定（`:1505–1507`）：`scrollTop + clientHeight >= scrollHeight - 4` 时取 `ids` 里
     **最后一个存在的** section（不是 DOM 顺序最后一个）。
   - `preferredId` 窗口（`:1512–1518`）：`anchor = containerTop + Math.min(88, clientHeight*0.16)`
     （`:1511`）。`clientHeight=400` → 64；再补一条 `clientHeight=800` → 88，钉住 `Math.min` 没丢。
   - `ids` 非数组 / `container` 为 `null` → 返回 `""` 且 active **不变**（`:1546` 的 `if (id && …)`）。
   - `scrollStoryWorkspaceTo`：传 `story-story-control` 时 active 也是 `story-canon-boundary`
     （`:1493–1495`）；`getElementById` 返回 `null` 时**不改** active（`:1488–1489` 先取后改）。
   **禁止**改用 `IntersectionObserver` 或加任何定时器（§2.7 判为行为改变；且 `setInterval(` 的字面会撞
   `check-discipline`，注释里也不许出现）。

8. 门禁（Task 1 合并后跑全量；单跑 vitest 现在就行）：
   ```bash
   npm --prefix frontend run test:unit:app
   node frontend/scripts/extract-alpine-inventory.mjs --check
   npm --prefix frontend test
   npm --prefix frontend run check:discipline
   ```
   `已实测` 当前三行输出（本 Task 一个字都不该改动）：
   `--check` → `切片表自检通过：2187 条 / 2255 次出现；SLICE_MAP 的 23 个区间项与 6 个切片合计全部等于
   expected；未归属 12 条且 BI- 列表逐字相同`；`npm test` → `# tests 44 / # pass 44 / # fail 0`；
   `check:discipline` → `三条硬纪律检查通过（已扫描 96 个文件）`。
   **最后那个数字别当判据**：它数的是 `src/` 下全部 `.ts`/`.tsx`，`已实测` 十几分钟后同一命令变成 100
   （别的 lane 落了 4 个文件）。判据是「比开工前那一行 +10」，前后两个数都写进报告。
   另记一条边界：`check-discipline.mjs:119` 对 `.test.` 路径**提前返回**，所以禁用字面形式只在实现文件里
   被机器拦——测试文件里写了不会红，**别把它当许可**。G10：`expected` 与区间一个字都不许动。
   `未实测，预期`（G8 四档 locale 各一次全量单测，四行全 `OK`）：
   ```bash
   for L in C.UTF-8 C zh_CN.UTF-8; do (cd frontend && LANG=$L LC_ALL=$L npm run test:unit:app >/dev/null 2>&1) && echo "OK $L" || echo "FAIL $L"; done
   (cd frontend && env -u LANG -u LC_ALL npm run test:unit:app >/dev/null 2>&1) && echo "OK unset" || echo "FAIL unset"
   ```
   任何一行 `FAIL` → 停下报，不许改断言去凑。

9. 冻结核对 + 提交（一步，逐路径）：
   ```bash
   git log --oneline 27044e9..HEAD -- frontend/app.js frontend/index.html frontend/react/ 'frontend/editor-*.js' 'frontend/story-*.js'
   git status --short
   git add frontend/src/domain/story-labels.ts frontend/src/domain/story-labels.test.ts \
           frontend/src/domain/story-proposals.ts frontend/src/domain/story-proposals.test.ts \
           frontend/src/domain/story-commits.ts frontend/src/domain/story-commits.test.ts \
           frontend/src/domain/story-entities.ts frontend/src/domain/story-entities.test.ts \
           frontend/src/domain/story-scroll-spy.ts frontend/src/domain/story-scroll-spy.test.ts
   git commit -m "feat(story): 搬运故事域五个 domain（含 scroll-spy 的 story-story-control 归并规则）"
   ```
   `已实测`：第一条命令输出为空（冻结成立）。pathspec `frontend/story-*.js` 也一并覆盖
   `story-entity-picker.js` / `story-language-runtime.js` / `story-language-service.js`（`已实测` `ls`）。

**完成判据**：§4.1 十个符号 + 七个依赖符号逐条有去向；归并规则有判别式测试且**贴了改坏后的红输出**；
`storyEntityIsImportNoise` 的死分支与旧版同形并登记；排序测试数据全 ASCII；
零新增 locale key / 零新增 npm 依赖 / 零新增 `scripts/*.test.mjs`；`--check` 的 2187 / 2255 / 12 逐字未变；
`npm test` 44/0；冻结核对空输出；一个自洽提交。

---

## Task 3：工作区外壳与 header（§1.1 首段、§1.4、§2.9）

**Files**
- 新建：`frontend/src/features/story/StoryWorkspace.tsx`（`#story-workspace`）、
  `StoryWorkspaceHeader.tsx`（`#story-workspace-header`）、`story-workspace.test.tsx`、
  `frontend/browser-tests/next-story-workspace.spec.mjs`
- 修改：`src/shell/AppShell.tsx`（挂载 + 侧栏/把手条件类名）、`src/features/workspace/WorkspaceMain.tsx`
  （`#main-content-area` 让位：条件 `hidden`、**保持挂载**；`已实测` 计划文件的「文件地图·修改」写的就是
  「`AppShell.tsx` **或** `WorkspaceMain.tsx`」，本 Task 两处都要动，理由在报告里一句话说清）、
  `src/shell/IconRail.tsx`（步骤 5）、`src/design/icons.ts`（步骤 5 的 `Dashboard`）、
  `src/state/story-store.ts`（**只在缺字段时**补，补了要点名）、
  `docs/implementation/behavior-coverage.md`（14 行对照 + 延迟项）
- **不写** `docs/implementation/behavior-contracts.md`（2026-09-20 更正：本条原先挂在 Task 3 名下且标
  `BC-0127`，两处都不对——`BC-0127` 是「实体证据不影响导入噪音」的**否定契约**，出自 Task 2 的 §4.3 发现、
  落点在 Task 6；而契约文件在本切片**只有一个写者 = Task 9 的收口步骤**，否则 5 个 Task 往同一个文件尾巴
  追加会互相顶掉行与编号。本 Task 只需在报告里点名 `BC-0125`/`BC-0126` 的**新实现落点**在哪个文件哪一行）
- `src/state/ui-store.ts` 预期**不动**（步骤 4 逐个实测过它已有的动作与行号）

**Interfaces consumed**：Task 1 的 `story-store`（`storyWorkspaceOpen`、`storyWorkspaceView`、
`storyProjectClaimId`）与 `useUiStore` 的 `panelError` / `setPanelError` / `activePanel` /
`openSidebarPanel` / `openProjectCreator` / `setMobileSidebarOpen`。`已实测`：`storyWorkspaceView` 旧版只有
4 个取值 `project-setup | overview | tools | delivery`（`grep -o "storyWorkspaceView = '[a-z-]*'" app.js | sort -u`）。

**前置阅读**：§1.1 表首行、§1.4 全文（含 icon rail 可达性那半节）、§2.9、§2.8；G9、G11、G12。

**Steps**

1. 先产出 14 条对照底稿（生成物 + `--check`，**不新写脚本**）。`已实测`：
   ```bash
   node -e '
   const fs=require("fs");
   const rows=fs.readFileSync("docs/implementation/behavior-inventory.md","utf8").split("\n").filter(l=>/^\| BI-/.test(l)).map(l=>l.split("|").map(s=>s.trim()));
   const s=rows.filter(r=>r[6]==="`plan-3a-story-state`" && +r[4]>=5379 && +r[4]<=5417);
   console.log(s.length); console.log(s.map(r=>r[1]).join(" "));
   '
   ```
   输出 `14` 与 `BI-0001 BI-0002 BI-0003 BI-0675 BI-0676 BI-0677 BI-0899 BI-0900 BI-0901 BI-0902 BI-0903 BI-2015 BI-2016 BI-2017`。
   指令分布（`已实测`，同一条命令加一行分布打印）：`@click` 3、`x-show` 3、`x-text` 5、`x-cloak` 3
   —— **分布本身就是核对表**，任何一档少了就说明 14 行没写全。对照表 = `behavior-coverage.md` 新增
   `## plan-3a-story-state` 一节里的「行号 | BI- | 指令 | 新实现落点 | 处置」14 行表
   （为什么它钉不进单测见**文件头共用前提**）。
   `x-cloak` 三条（BI-2015/2016/2017）处置**统一写死**：那是 Alpine 的「初始化前隐藏」，React 侧无对应物
   → 登记「无对应物（机制性指令，非用户行为，成因同 §1.5 的 12 条）」，**不**为凑数加假的 `hidden` 初值。

2. 容器与壳层（§2.9 是本 Task 的前提，不是可选项）。
   **落位（已实测）**：`#app-main` 在 `index.html:5375`，`#story-workspace`(5379) 是它的**第一个直接子元素**
   （不是最后一个）→ 新版挂在 `AppShell.tsx:108` 那个 `<main id="app-main" className="relative flex …">` 里、
   **`<WorkspaceMain />` 之前**。`id` + `class="story-workspace-shell absolute inset-0 z-40 flex flex-col overflow-hidden"`
   照抄，`aria-label={t("story.workspace_aria")}`（`已实测` 两 locale 俱在），
   旧版 `style="background: var(--bg-primary)"` → token 类 `bg-page`（`已实测` `globals.css:130` 的
   `--color-page`；`ProjectGate.tsx:56` 已在用）。
   ① **一条会让人照抄错的实测事实**：`index.html:1942–1946` 用
   `#app-main.story-workspace-layout > #story-workspace { order: 3; position: relative !important;
   inset: auto !important; z-index: var(--z-content) !important; }` 把上面那串 `absolute inset-0 z-40`
   **全部覆盖掉** —— 旧版实际渲染的是 `position: relative` 的 flex 子项，那三个声明在打开态一个字都不生效。
   所以新版必须**用条件类名达成 `relative` 的效果**；只抄那串就是 §2.9 判的「浮层盖半张屏幕」。
   ② **另四条规则（`index.html:1917–1940`，逐条已实测）与新版落点**：
   | 旧规则 | 效果 | 新版落点（条件类名，不新增 CSS 文件 = 计划 2 §4.1 第 11 条） |
   | --- | --- | --- |
   | `> .mobile-sidebar` | `order: 1` + 三个宽度全钉 `var(--layout-icon-rail, 44px)` | `AppShell.tsx:80–95` 那块**已经带 `mobile-sidebar` 类**（`已实测` `:83`）。旧版压到 44px 是因为 rail 在这个盒子**里面**；新版 `IconRail` 是**前一个兄弟**（`已实测` `AppShell.tsx:78`）→ 等价效果是**宽度 0**，不是 44px。**这条等价性要在浏览器测试里量出来**（步骤 6），量不出来就报，别默认我对 |
   | `> .mobile-sidebar > .sidebar-panel` | 宽 0、`opacity:0`、`pointer-events:none`、去右边框 | 新版折叠机制就是这个效果（`已实测` `:93` 的 `collapsed && "md:invisible md:border-0"` + `:94` 的 `--sidebar-w: 0px`）→ 打开工作区时**按折叠态渲染**，但**不得写 `sidebarPanelCollapsed`**：旧版改的是布局类、不动偏好，写了会得到「关掉工作区后侧栏仍是折叠的」。`已实测` `ui-store.ts:285` 那个动作会写 localStorage → 只能绕开它自己算类名，不能调它 |
   | `> .resize-handle` | `display: none` | `SidebarResizer.tsx:39` 带 `resize-handle` 类（`已实测`）→ 在 `AppShell` 里按 `storyWorkspaceOpen` 加 `hidden`；`已实测` `next-shell.spec.mjs:86` 已有 `toBeHidden()` 先例可照抄 |
   | `> #main-content-area` | **`display: none`** | `WorkspaceMain.tsx:266` 那个 div（`已实测` id 在）。**保持挂载 + 隐藏**（§2.9 结论 3 明写不许改成卸载；真改要在 §8 偏离清单具名并说明「草稿 / 滚动位置 / query 订阅」各自怎么补） |
   ③ `order` 在新版**不需要**（rail 已是独立兄弟）；`story-workspace-layout` 这个类名**不进新版**——
   `已实测` 它在 `frontend/src/` 与 `frontend/browser-tests/` 里 0 命中（§2.9 判它不是冻结契约），
   且它引用的 `--layout-icon-rail` 与 `--z-content` 在 `src/design/globals.css` 里**也都不存在**
   （`已实测` 0 命中）→ 抄类名不但无用，还留下两个永远解析不到值的 `var()`。
   这是「按等价效果而非逐字照抄」的偏离，进报告。
   **BI-0675（`x-show="storyWorkspaceOpen"`）= `!open → return null`**：注释写明它与计划 2
   「`x-show` 保留 DOM」的偏离理由——被关闭的是整个工作区（其子树各段由 Task 4–8 各自持有本地态），
   与被让位的首页/文档区不是同一件事，后者才必须保持挂载。`role="region"` **不加**（旧版没有）。

3. `StoryWorkspaceHeader.tsx`：14 条逐条落（行号我复核过）。eyebrow（`:5390`，BI-0899）与
   title（`:5391`，BI-0900）是**同一个四分支三元**，`project-setup` 分支再看 `storyProjectClaimId`；
   类名 `story-workspace-header-eyebrow` / `story-workspace-title` 逐字保留（计划 7 的断言读它们）。
   两个按钮的 `x-show` 是 `storyProjectReady() && storyWorkspaceView !== 'project-setup'`
   （`:5399` BI-0676、`:5409` BI-0677），**两个条件都要搬**，就绪判定用 Task 1 的 store 选择器。
   关闭按钮（`:5414`，**同一行承载 BI-0003 与 BI-0903 两条**）：旧版 `closeStoryWorkspace()`
   （`app.js:4655–4665`）**实际改 6 个字段**（控制器复核原文，本分片原写「5 个」并把
   `storyEditorContextOpen`/`storyTaskDockOpen` 误记进来——那两个在 `resetStoryProjectState`
   的 `:1576`/`:1579`，是**另一条路径**）：
   `storyWorkspaceOpen=false`、`storyWorkspaceView = ready ? 'overview' : 'project-setup'`、
   `storyPendingCreateAction=''`、`pendingProjectAction=''`、`storyProjectClaimId=''`、
   **`storyContextOpen = true`**（注意是**打开**：源码注释写明「展开的上下文抽屉属于文档工作区，
   故事总览从干净状态开始，作者回到写作时再恢复」）。
   其中 `storyContextOpen` 这一支驱动的抽屉属 3B → 本 Task 只搬前 5 个字段 +
   把 `storyContextOpen=true` 作为**延迟项**进台账并点名归属 3B；
   `storyEditorContextOpen`/`storyTaskDockOpen` 与本项目重置路径的对应关系**不在本 Task**，
   由 Task 1/2 的 store 与 3B 处理。

4. 入口反馈：§1.4 的三条 + 一条**本切片内部的任务时序**（第四条成因不同）。四条**全部用既有 key、零新增**
   （G9），每个 key 我都实测过两语存在：
   | 入口 | 行号 | BI- | 旧版动作（实测） | 本 Task 的处置 |
   | --- | --- | --- | --- | --- |
   | `#story-workspace-tools` | `:5405`（面板归计划 4） | BI-0002（+0677/0902/2017） | `openStoryTools('jobs')`（`app.js:4681–4693`）。**实测只传 `'jobs'` 一个字面量**：设计 §1.4 写的 `('jobs'\|'rag'\|…)` 是 `normalizeStoryToolView`（`:4667–4679`）的取值域、不是这个调用点 | 点击 → `setPanelError(t("story.error_load_tools"))`（`无法加载故事工具。` / `Unable to load story tools.`），**正是旧版 `loadStoryToolView` 失败时用的那一条**（`app.js:4705`）。**不改** `storyWorkspaceView`——改了会切到一个没有内容的视图 = 真死屏 |
   | `#story-map-agent-entry` 内按钮 | `:5492`（`section` 起于 `:5486`；抽屉归计划 5） | BI-0013（`x-text` = BI-0931，同一次点击的两半） | `openAgentPanel()`（`:3678`）失败时 `agentError = error.message \|\| storyLabel('agent_load_failed')`（`:3706`） | 点击 → `setPanelError(t("story.agent_load_failed"))`。**不要**用 `story.agent_rebuild_notice`：`已实测` 全仓 `grep -rn agent_rebuild_notice frontend/` **零命中**，它是一把没人用过的钥匙，拿它 = 新造文案 |
   | `#story-map-settings-entry` | `:5493` | BI-0014 + BI-0932 | `openSidebarPanel('settings')` | **真接线**：`openSidebarPanel("settings", { isMobile: window.innerWidth < 768 })`（`已实测` `ui-store.ts:275` 有此动作、`PanelName` 已含 `"settings"`）。这一条其实**可达**（计划 2 已交付侧栏骨架），缺的只是设置面板内容 → 台账写「入口已生效、内容归计划 4」，**不**给它写 `panelError`（旧版不弹错误，写了就是偏离） |
   | `#story-workspace-delivery` | `:5395`（目标视图属 **Task 9**，同切片） | BI-0001（+0676/0901） | `openStoryDelivery()`（`:4604–4617`）`await Promise.all([...])` → `GET …/deliveries?limit=20&project_id=…`（`:4621`）+ `GET …/deliveries/preview?format=…`（`:4630`） | **本 Task 不得发这两条**（进请求序列的时机由 Task 9 的 oracle 定义）。点击只置 `storyWorkspaceView='delivery'`、`storyWorkspaceOpen=true`；该视图未挂载时渲染 `role="status"`（`id="story-delivery-pending"`，**新 id、不是旧契约**），Task 9 摘掉 → 台账登记 |
   **必须写进报告的口径冲突**：设计 §1.4 说「处置口径与计划 2 §1.4 一致」，但我读了计划 2 §1.4 原文，它写的
   是**「不渲染禁用态占位——死按钮比缺席更糟」**（icon rail 的故事分组正是这么处理的）→ 两处方向相反。本 Task
   按 3A §1.4（渲染 + 反馈）执行并把冲突报给控制器，由它决定回填哪一边。
   `role="alert"` 落点：`panelError` 非空时在 `StoryWorkspace` 内渲染一格（形态照 `FilePanel.tsx:475–479`，
   `已实测`）。注释写明为什么允许同屏两个 alert：面板那格被工作区盖住，先例见 `TemplateModal.tsx:104–105`。

5. icon rail 的入口（§1.4 新增那半节，本 Task 最重要的可达性产出）。DOM 逐字取自
   `index.html:7037–7054`（`已实测`）：
   `.icon-rail-group[data-nav-group="story"][data-surface="story-navigation"][role="group"]`
   + `aria-label={t("sidebar.nav_story_group")}`（`已实测` `故事` / `Story`）；按钮
   `data-nav-icon="story-overview"` + `data-icon-role="project-dashboard"` + `class="icon-rail-btn"`
   + `title`/`aria-label` 取 `t("story.project_overview")`（`已实测` 两 locale 俱在），
   active 态由 `storyWorkspaceOpen` 驱动（旧版 `:class="{'active': storyWorkspaceOpen}"`，`:7043`）。
   `已实测` `IconRail.tsx:53` 用 `aria-current="page"` 表达 active、**没有** `active` 类，且
   `ui-repair.spec.mjs` 里 `grep -n "\.active"` 零命中 → **两个都写**（`aria-current` +
   `cn("icon-rail-btn", open && "active")`）：计划 7 的断言可能读其中任一个，注释要写明这是留余量不是新契约。
   图标：旧版是 4 个方块的 inline `svg`（`:7048–7053`）→ 在 `src/design/icons.ts` 词汇表里加
   `Dashboard`（`已实测` `iconoir-react/dist/index.d.ts` 有 `declare const Dashboard`，与
   `data-icon-role="project-dashboard"` 同名；**未实测渲染效果**），使用处带 `aria-hidden="true"`
   （该文件 `:30` 的既有约定，`已实测`）。
   点击 = `openStoryWorkspace()`（`app.js:3151–3169`）的**本切片可搬部分**：未就绪 →
   `openProjectCreator()`（`已实测` `ui-store.ts:416`；这就是计划 2 的 `#global-new-button` 同形守卫）；就绪 →
   `activePanel="files"` + `storyWorkspaceView='overview'` + `storyWorkspaceOpen=true`。**不写**
   `storyEditorContextOpen`/`storyContextOpen`/`storyTaskDockOpen`/`storyTaskDockMode`（3B 表面 → 台账延迟项）。
   **只补 `story-overview` 这一个按钮**，同组其余（`story-world` 起于 `:7057`、`story-rag`、`story-graph` …）留
   3B——`已实测` `ui-repair.spec.mjs:201–202` 断言它们可见是 **legacy 侧**门禁。唯一性：`已实测`
   `ui-repair.spec.mjs:203`/`:211` 用
   `.icon-rail-group[data-nav-group="story"] button[data-nav-icon="story-overview"]` 严格模式定位 →
   新文档里该组合**只能有一个**，单测加一条对应的 count 断言。

6. 测试与门禁。`story-workspace.test.tsx` 至少六组：header 的 `aria-label` 与 eyebrow/title 四分支
   （`installSentinelDictionary`，**不写死中文**）；两个入口未就绪时**不渲染**（BI-0676/0677）；
   四条点击各自的可观察结果；`storyWorkspaceView==='delivery'` 时**一条请求都不发**；
   `panelError` 进工作区的 `role=alert`。
   ```bash
   npm --prefix frontend run test:unit:app -- src/features/story/story-workspace.test.tsx
   npm --prefix frontend run gate:app
   node frontend/scripts/extract-alpine-inventory.mjs --check
   npm --prefix frontend test
   npm --prefix frontend run test:browser:app -- --project=next
   ```
   `未实测，预期`：单测/门禁退出码 0（前提 Task 1 已合并；今天的 `gate:app` 红在 `story-service.test.ts`，
   见文件头）；`--check` 与 Task 2 步骤 8 那行逐字相同；`npm test` 仍 `44 / 0`（**不新增**
   `scripts/*.test.mjs`，新单测全在 vitest 侧）；最后一条只收 `next` project——`已实测`
   `playwright.config.mjs` 的 `testMatch` 是 `**/next-*.spec.mjs` + `**/oracle-*.spec.mjs` +
   `**/helpers/*.test.mjs`，所以新 spec 必须叫 `next-story-workspace.spec.mjs`。
   浏览器用例**必须有几何断言**（§2.9 那五条单测测不出来：jsdom 不做布局，`已实测` 这条教训写在
   `next-shell.spec.mjs:42–44`）：
   - 点 `button[data-nav-icon="story-overview"]` → `#story-workspace` 可见，且
     `getComputedStyle(…).position === "relative"`（步骤 2 的第 ① 点；抄成 `absolute` 就红）；
   - `[data-testid='workspace-sidebar']` 的 `boundingBox().width` 归 0（第 ② 行的等价性，
     我判定是 0 而不是旧版的 44px）、`[data-testid='sidebar-resizer']` `toBeHidden()`；
   - `#main-content-area`：`toHaveCount(1)` + `toBeHidden()` + `evaluate(el => el.childElementCount > 0)`
     **三条一起写**。理由：`toBeHidden()` 对「`display:none`」与「已卸载」的判定我**没实测**
     （Playwright 的可见性定义含「未挂载即不可见」这一支），所以不靠它区分隐藏与卸载。
     这一组就是 §2.9 结论 3 的可证伪形式；
   - 关闭后上面三条逐项反回来，且整个来回里
     `localStorage.getItem("sidebarPanelCollapsed")` **从未被写过**（步骤 2 表第 2 行那条纪律）；
   - 再跑「点 `#story-workspace-tools` → 出现 `role=alert`」。
   跑完必须 `lsof -nP -iTCP:4173 -sTCP:LISTEN` 确认无孤儿（constraints 的进程卫生条）。

7. 冻结核对 + 提交（一步）：
   ```bash
   git log --oneline 27044e9..HEAD -- frontend/app.js frontend/index.html frontend/react/ 'frontend/editor-*.js' 'frontend/story-*.js'
   git status --short
   git add frontend/src/features/story/StoryWorkspace.tsx frontend/src/features/story/StoryWorkspaceHeader.tsx \
           frontend/src/features/story/story-workspace.test.tsx \
           frontend/browser-tests/next-story-workspace.spec.mjs \
           frontend/src/shell/IconRail.tsx frontend/src/shell/AppShell.tsx \
           frontend/src/features/workspace/WorkspaceMain.tsx frontend/src/design/icons.ts \
           docs/implementation/behavior-coverage.md
   git commit -m "feat(story): 故事工作区外壳与 header（入口显式反馈、壳层让位与 icon rail 故事入口）"
   ```
   **若**动了 `state/story-store.ts`，一并 `git add` 并在报告里单独点名。
   `git status --short` 里出现 `src/**` 与 `docs/implementation/` 之外的任何文件 → 立刻停。

**完成判据**：14 条 `BI-` 在台账里逐条有落点与处置（含 3 条 `x-cloak` 的「无对应物」）；四条入口的反馈
各有测试（tools/agent → `panelError` + `role=alert`；settings → 真换面板；delivery → 换 view 但**零请求**）；
`data-nav-icon="story-overview"` 已交付且在新文档里唯一；§2.9 的四条壳层效果由浏览器几何断言钉住
（`relative`、侧栏宽 0、把手隐藏、文档区隐藏但保持挂载），且 `story-workspace-layout` 不出现在新版任何文件里；
报告点名 `BC-0125`/`BC-0126` 的新实现落点（文件 + 行号）；**`behavior-contracts.md` 零改动**
（`git diff --name-only HEAD -- docs/implementation/behavior-contracts.md` 空输出，单一写者是 Task 9）；
零新增 locale key / 依赖 / `scripts/*.test.mjs`；
`--check` 的 2187 / 2255 / 12 逐字未变；`npm test` 44/0；冻结核对空输出；一个自洽提交。

---

## Task 4：overview 导航 + hero + summary（§1.1 第三段、§2.7）

**Files**
- 新建：`frontend/src/features/story/StoryOverviewNav.tsx`、`StoryOverviewHero.tsx`、
  `StoryOverviewSummary.tsx`、`story-overview.test.tsx`（三个组件共用）
- 修改：`frontend/src/features/story/StoryWorkspace.tsx`（`#story-overview-scroll` 与
  `#story-overview-content` 两个容器：BI-0680/2020 与 BI-0681/2021 在 43 条里，但 DOM 归属要从
  Task 3 移交到本 Task——报告里写明这次移交）
- 文档：`docs/implementation/behavior-coverage.md` 追加 43 行对照；`BC-0125` 的「新实现落点」在本 Task 补全

**Interfaces consumed**：Task 2 的 `@app/domain/story-scroll-spy`
（`STORY_WORKSPACE_SECTION_IDS`、`workspaceSectionAtScroll`、`scrollStoryWorkspaceTo` 的等价实现）；
Task 1 的 `story-store`（`storyWorkspaceView`、`storyWorkspaceActiveSection`、
`setStoryWorkspaceActiveSection`，**以及 `storyContextOpen`**——`已实测` 它是 `app.js` 的字段且在
`toggleStoryContext`（`:2751–2757`）里被写，属视图态 → 按 Task 1 的规则进 story-store 而非 ui-store）；
Task 3 的 `StoryWorkspace`；计划 2 的 `useProjectReady`。
`已实测`（旧版）：`storyWorkspaceActiveSection` 的**初值**是 `'story-continue-writing'`（`app.js:1474`）
——Task 1 的 store 若没这个初值，本 Task 补上并点名。

**前置阅读**：§2.7、§2.8、§1.4；G8、G9、G11。

**Steps**

1. 产出 43 条底稿（同 Task 3 步骤 1 的机械路径，只换区间）。`已实测`：把那条 `node -e` 里的
   `5379`/`5417` 换成 `5446`/`5497` → 输出 `43` 与
   `BI-0005 BI-0006 BI-0007 BI-0008 BI-0009 BI-0010 BI-0011 BI-0012 BI-0013 BI-0014 BI-0680 BI-0681 BI-0682 BI-0913 BI-0914 … BI-0932 BI-1888 … BI-1893 BI-2008 BI-2020 BI-2021 BI-2022`
   （展开：BI-0005–0014、0680、0681、0682、0913–0932、1888–1893、2008、2020、2021、2022）。
   `已实测` 指令分布：`@click` 10、`x-text` 20、`:class` 6、`x-show` 3、`x-cloak` 3、`@scroll` 1。
   **`@click` 与 `x-text` 是成对的**（6 个导航项 = BI-0005/0913 … 0010/0918；hero 按钮 = 0011/0922；
   上下文开关 = 0012/0928；两个入口 = 0013/0931、0014/0932）→ 分布对不上就是漏行。
   注意 BI-0013/0014 与 BI-0931/0932 已在 Task 3 步骤 4 的表里出现过：**同一个 DOM 节点、两份台账行**，
   实现落点归属写本 Task（行号 5486–5493 在 overview 区间内），Task 3 的表里用「见 Task 4」指过来，
   不要两边各写一遍。

2. `StoryOverviewNav.tsx` 的 DOM 契约（`index.html:5449–5456`，逐字读过）：
   `<nav id="story-overview-nav" class="story-overview-nav" aria-label={t("story.story_map")}>`
   （`已实测` `story.story_map` 两 locale 俱在：`故事地图` / `Story map`）。
   **6 个** `<button type="button" class="story-overview-nav-item">`，每个三件套：
   `aria-controls="<id>"`、`className` 里的 `is-active`（BI-1888–1893）、
   `aria-current` 旧版是 `cond ? 'true' : null` —— Alpine 的 `null` 是**移除属性**
   → React 写 `aria-current={active === id ? "true" : undefined}`，**不是 `"false"`**。
   六对 id / key（`已实测` 全部两 locale 俱在）：`story-continue-writing`/`story.continue_writing`、
   `story-chapters`/`story.chapters`、`story-settings-section`/`story.settings`
   （**§2.8 命名陷阱：key 叫 settings、内容是实体列表**。本 Task 不搬内容，但注释必须在这里点名，
   否则后来者以为导航缺一节）、`story-relationships-section`/`story.relationships`、
   `story-canon-boundary`/`story.canon_changes`、`story-deterministic-checks`/`story.deterministic_checks`。
   测试要断 `nav` 的 `aria-label` 等于 `sentinel("story.story_map")`（断「来自 `t()`」而不是抄中文），
   并断 **`.story-overview-nav-item` 恰好 6 个** —— `scroll-spy` 测的是 7 个 id，
   「少一个」正是 BC-0125 说的「刻意不加第 7 个导航项」。

3. 点击 = `scrollStoryWorkspaceTo(id)`（Task 2 已搬，`app.js:1487–1497`）：先写归并后的 active 值，
   再 `target.scrollIntoView({behavior:'auto', block:'start'})`。`behavior:'auto'` 与 `block:'start'`
   是旧版字面量，别「顺手」换 `smooth`（`已实测` 旧版只有 `focusStoryChapterCreator` 的
   `scrollIntoView` 用 `smooth`，`app.js:3018`，那是另一条路径）。
   jsdom 不实现 `scrollIntoView` → `beforeEach` 里 `Element.prototype.scrollIntoView = vi.fn()`、
   `afterEach` 还原。这里是**最容易假绿**的地方：只验 `setState` 会放过「删掉滚动」的实现，
   所以要同时验调用次数与目标 id，并补一条 `getElementById` 返回 `null` 的用例
   ——旧版 `:1488–1489` 是**先取不到就 return、不改 active**，反过来的写法在别处全绿。

4. `@scroll.passive`（BI-2008，`index.html:5446`）：容器 `onScroll` 里读 `event.currentTarget`
   → `setStoryWorkspaceActiveSection(归并(computeStoryWorkspaceActiveSection(container, current)))`。
   规则：**空串不写**（`:1546` 的 `if (id && …)`）。`.passive` 在 React 的 `onScroll` 上无等价物、
   也不需要（它只是给 Alpine 的提示）→ 注释里写明，同时**不要**写出被禁的字面形式
   （`setInterval(` / `new MutationObserver` 在实现文件里连注释都拦，`已实测` `check-discipline.mjs:20–35`
   是文本级匹配）。
   **归并的判别式测试在 Task 2 步骤 7，不在这里重复实现**；本 Task 只补「容器滚动一次 → store 被写」
   这一条接线断言。**外部证据**：`已实测` `ui-repair.spec.mjs:505–515` 的六项断言
   （首项 `is-active`+`aria-current="true"` → 点第 2 项后互换 → 滚到底断 `nth(4)`）。
   **同时报一条差异给计划 7**：那条用例滚的是 `#story-workspace .story-workspace-scroll` 的 `nth(1)`，
   而 `nth(1)` 成立的前提是旧文档里 `#legacy-story-project-setup`(`:5418`，带同一个
   `.story-workspace-scroll` 类)排在前面。`已实测` 新文档里没有那个兄弟节点 →
   `#story-overview-scroll` 会是 `nth(0)`。本切片不影响它（该 spec 跑 legacy 侧，G11），
   但现在就要写进台账，否则计划 7 指向新版时它以「新版缺功能」的形式红。

5. hero 与 summary（`index.html:5457–5484`，逐行读过）。
   - hero（BI-0011/0682/0919/0920/0921/0922/2022）：按钮是**同一元素上的两个三元**
     `storyCurrentChapter() ? openStoryChapter(…) : focusStoryChapterCreator()` 与
     `… ? t('story.open_chapter') : t('story.new_chapter')`。章节面在 Task 5 → 本 Task 走
     `focusStoryChapterCreator()` 那支的**可搬部分**（`已实测` `app.js:3012–3022`：
     置 `view='overview'`、`open=true`；`$nextTick` 里的 `scrollIntoView` + `#story-chapter-title.focus()`
     属 Task 5 → 台账延迟项）。`已实测` `story.new_chapter` / `story.open_chapter` /
     `story.choose_chapter_to_continue` 两 locale 俱在。BI-0682 与 BI-2022 是**同一个 div 的两条**
     （`x-show` + `x-cloak`）→ 对照表两行指向同一个分支。
   - summary（BI-0923–0927）：五个 `.story-overview-stat` 的**顺序与 key** 逐字：
     `settings_count`、`chapters_count`、`relationships_count`、`findings_count`、`canon_change_count`，
     参数名一律 `count`（`:5477–5481`）。**G9 的雷就在这五条里**：`已实测`
     `story.chapters_count` 在 `zh-CN` 有（`{{count}} 个章节`）、在 **`en-US` 没有**
     ——正是设计 §4.3 那 6 个键之一。所以英文界面下第二条统计**渲染成字面 key**。
     测试必须钉**回退形态本身**：哨兵字典里**故意不装** `story.chapters_count`，
     断那一格 `textContent === "story.chapters_count"`；**不许**断 `"3 chapters"` 之类手抄英文（§4.3 第 2 条）。
     另四格用 `sentinel(key)`，并**至少一条**用 `overrides` 塞真词条验 `{{count}}` 插值
     （`已实测` `story.settings_count` 的 en 值是 `"{{count}} settings"`，占位符名 `count`）
     ——这样「文案来自词表」与「参数被替换」在同一次断言里同时成立。
     数据来源：`settings_count` 用的是 `storyDisplayEntities().length`（`:5477`）→ 实体段在 Task 6，
     本 Task 先接 `story-entities.ts` 的纯函数 + Task 1 的 `entities` query，
     **不得**为了凑数改成 `storyEntities.length`（那只是 §2.8 那个误导名的另一种写法）。
   - `toggleStoryContext()`（BI-0012/0928）：抽屉归 3B。`已实测` 旧版函数体是**三条**
     （`app.js:2751–2757`）：翻 `storyContextOpen`、`localStorage.setItem('storyContextOpen', …)`
     （**键名逐字保留**，同计划 2 对 `storyProjectId` 的纪律）、以及
     `storyContextOpen && innerWidth <= 768 && mobileSidebarOpen → mobileSidebarOpen = false`
     （新版 `已实测` `ui-store.ts:318` 的 `setMobileSidebarOpen`）。**不**写 `panelError`：
     点击本身就是忠实且可观察的状态变化，抽屉缺席是 3B 的缺口。台账写清这条与 Task 3 那四条的区别。
     `已实测` `story.toggle_context` 两 locale 俱在。

6. 门禁与提交（一步）。
   ```bash
   npm --prefix frontend run test:unit:app -- src/features/story/story-overview.test.tsx
   npm --prefix frontend run gate:app
   node frontend/scripts/extract-alpine-inventory.mjs --check
   npm --prefix frontend test
   git log --oneline 27044e9..HEAD -- frontend/app.js frontend/index.html frontend/react/ 'frontend/editor-*.js' 'frontend/story-*.js'
   git status --short
   git add frontend/src/features/story/StoryOverviewNav.tsx frontend/src/features/story/StoryOverviewHero.tsx \
           frontend/src/features/story/StoryOverviewSummary.tsx frontend/src/features/story/story-overview.test.tsx \
           frontend/src/features/story/StoryWorkspace.tsx docs/implementation/behavior-coverage.md
   git commit -m "feat(story): overview 导航、hero 与统计条（滚动定位接线与缺 key 回退形态钉住）"
   ```
   `未实测，预期`：前四条退出码 0（Task 1 已合并为前提）；`--check` 与 Task 2 步骤 8 那行逐字相同
   （G10：不许为 `--check` 动 `slice-map.mjs`）；`npm test` 仍 44/0；冻结核对空输出。
   `BC-0125` 的成立证据 = Task 2 步骤 7 的红输出 + 本 Task 的「6 个导航项、`nth(4)` 归并」两行对照。

**完成判据**：43 条逐条有落点（`@click`/`x-text` 成对的 7 组俱在，与 Task 3 重叠的两行按「见 Task 4」互指）；
`#story-overview-nav` 恰好 6 个 `.story-overview-nav-item`、`aria-current` 只有 `"true"`/缺省两态；
`aria-label` 断言用 `sentinel("story.story_map")`；`@scroll` 与点击两条路径都写 store 且归并**复用 Task 2 的 domain**
（本 Task 不再实现第二份）；`story.chapters_count` 的缺 key 回退形态被钉住、**零**新增 locale key；
`storyContextOpen` 只翻字段 + 写那把 localStorage 键、不弹错误；`.story-workspace-scroll` 的 `nth()` 差异
已交计划 7；`--check` 三个数字逐字未变、`npm test` 44/0、一个自洽提交。

---

---

## Task 5：章节段（`index.html:5498–5605`，72 条）

### Files

- 新建 `frontend/src/features/story/StoryChaptersSection.tsx` + `.test.tsx`（根节点保留
  `id="story-chapters"`，`index.html:5498`）；`chapter-mutations.ts` + `.test.ts`
- 修改 `src/features/story/` 的 overview 容器（Task 3/4 产物）挂载本段；`errors.ts`/`hooks.ts`
  若 Task 1–4 未建则由本 Task 首建，报告写明新建还是复用
- **可能**改 `src/services/story-service.ts`：Task 1 已交付 `createChapter`/`updateChapter`/`promoteDraft`
  （实测 `:222-241`），**没有** `getChapter` 与 semantic 一族——仅在 0.4 裁定走服务端路由时才加

**不动**：`app.js`、`index.html`（冻结只读）、`locales/*.json`（G9）、`frontend/scripts/*.test.mjs`
（新增会破 44/0）、`react/` 岛（G11）、`slice-map.mjs`（G10）。**依赖**：Task 1、2 必须在 HEAD。

### Interfaces consumed

| 来源 | 取用 | 约束 |
| --- | --- | --- |
| `story-service.ts:163` `createStoryService(api)`；`:363` `storyQueries(projectId, service)` | 注入形态收 `ApiClient`；`request()` 已实现「非 2xx → `Error(detail)`」「`project_id` 拼在查询串**末尾**」「无 projectId 先抛不发」；十条描述符（含 `queryKey`/`enabled`）就是 G2 的失效全集 | §2.1 URL 顺序是契约，测试逐字比完整 URL；G1 禁止聚合 |
| `state/story-store.ts`；Task 2 `domain/story-labels.ts` | `storyCurrentChapterId`、`storyChapterDraft`、`storySemantic*`、`storyRefactor*` 视图态字段名；`storyStatusLabel`/`storyKindLabel`（`app.js:1702/1707`，本段用 11+3 次） | §2.6 逐字对齐、数据不进 store；Task 2 未落地则本 Task 阻塞 |
| `src/i18n/index.ts:31`；`test-helpers.ts:14`；`vitest.config.mjs` | 缺 key 时 `t()` **原样返回 key**（fallback 是 en-US，`:59-61`）；`installSentinelDictionary(keys, overrides)`；jsdom + `@testing-library/react`，alias `@app`→`src` | G9 判据与测试入口；不新增 `scripts/*.test.mjs` |

**99 条的指令分布**（实测）：`x-text` 54、`x-model` 10、`x-show` 9、`@click` 8、`x-for` 6、`x-if` 4、
`x-cloak` 3、`@submit` 3、`:class` 2。

### Steps

### 0. 开工复核

0.1 依赖：`git log --oneline -8` 含 Task 1/2，`ls frontend/src/domain/story-labels.ts frontend/src/features/story/`
不报错。作者实测（2026-09-20）：Task 1 **已落地**（`story-service.ts` 389 行、十条 query 齐、chapter 写方法在
`:222-241`）；Task 2 **未落地**（`src/domain/` 只有计划 2 的 8 个文件）、`src/features/story/` **不存在**。
→ 任一不成立就**停下**，把 `git log --oneline -8` 原样贴进报告首行，不要自己补别人的产物。

0.2 旧版位置逐条复核（作者已实测，实现者重跑一遍，不符按实测改并写进报告）：

| 事实 | file:line |
| --- | --- |
| `createStoryChapter()`；缺路径先本地拦、不发请求 | `app.js:5765`；`:5768-5771` |
| `POST storyRequest('chapters',…)`（前缀 `/api/story/`）；`currentNote!==notePath` 才带 `content:''` | `:5782-5785`；`:5780` |
| 成功后本地 append + `sort(updated_at)\|\|sort(id)`；toast `chapter_bound`→`openStoryChapter()`；失败 `error_bind_chapter` + error toast | `:5786-5787`；`:5791-5792`；`:5794-5795` |
| 提升前 `saveNote({syncStoryRules:false})` / `POST drafts/promote` / **提升后 `await loadStoryState()`** | `:5815`；`:5816-5818`；**`:5825` ← G2 唯一锚点** |
| `storyCurrentChapter()` / `syncStoryChapterToCurrentNote()` / `syncCurrentStoryChapter()` + 单飞锁 | `:5835`；`:5839`；`:5852`、`:5855`、`:675`、`:5872` |
| PATCH `chapters/${encodeURIComponent(id)}`；CAS `expected_revision_id: chapter.current_revision_id` | `:5856`；`:5860` |
| 就地替换不 reload；兜底 `error_sync_chapter`；判定 `includes('revision conflict')`；toast warning | `:5863`；`:5866`；`:5867`；`:5868` |
| 第二处 CAS：`semantic/refactor/apply` body（函数 `:6179`）；PATCH 的真实触发点是**保存文档**而非本段按钮 | `:6191`；`:11943` |

后端只读核对：`main.py:2166` list / `:2202` POST chapters / `:2177` POST drafts/promote / `:2219` GET one /
`:2242` PATCH / `:2276` GET semantic；`story_http_error` 恒 400 = `main.py:1088-1090`。

0.3 **G5 按路由钉（结论与 §2.4 一致，理由不同，必须写进报告）**：
- GET 未知 id → **404**，来自 handler 手写 `main.py:2224`（`get_chapter()` 返回 `None` 不抛错）。
- PATCH 未知 id → **400**，来自 `story_state.py:1129` 抛 `StoryStateError` → `story_http_error`。
  **`main.py:2270` 那句 `if chapter is None: raise 404` 对未知 id 是不可达死代码**（异常先抛）；
  照 §2.4 的措辞去实现会写出一条永远测不到的分支。
- 真冲突：`story_state.py:1132-1134` → `revision conflict: expected X, current Y` → **400 + detail 子串**。
  **故事域全程无 409。** 后端既有覆盖：
  `PYDANTIC_AI_NO_BANNER=1 .venv/bin/python -m pytest -q tests/test_story_api.py -k chapter`
  （**未实测，预期** 0 或 `no tests ran`；作者 grep 该文件未命中任何 `chapters/` 断言）→ 若确无用例，
  报告写「后端未对 chapter 分路由立测，G5 只能由前端补」，**不要改后端**。

0.4 **停止条件：语义/重构面板的归属，设计与计划都未覆盖。**
实测：`#story-chapters`（5498–5604）的 72 条里 **40 条**由 `storySemanticAnalysis`/`storyRefactor*` 驱动，
而旧版主来源**不是请求**——`app.js:6108-6125` 优先取 `window.StoryIDESemantics`（`index.html:10894` 以
module 加载 `story-language-runtime.js`，其 `:20` 挂全局），**只有该全局缺失时**才
`GET chapters/{id}/semantic`（`app.js:6127`）。三种口径摊开，**由控制器裁定，实现者不得自选**：
(a) 在 `src/` 复刻 478 行 `story-language-service.js` → 文件地图与 Task 2 清单都没有它，属
「引入表外新策略」，计划明令禁止；(b) 一律走服务端路由 → 比旧版多发一条 GET，按设计 §2.1 自己的理由
（oracle 逐位比请求序列）Task 9 必红；(c) 只做那 32 条 → 40 条不可达，而 G6 规定未迁移清单**只缩短**，
加行算不算加宽需裁定。执行方式：写进报告「阻塞」节 + 上述 file:line，**继续做不受影响的部分**
（步骤 1–6 与步骤 7 的 CRUD 面），不要因这一条停掉整个 Task。

> **裁定已下（`2026-09-20`，设计「执行期更正」第 18 条）——不要再自选，也不要再当未决阻塞报**：
> 走 **(c) 的正式版本**：本切片**不渲染语义/重构面板的内容**，那 **40 条**在收口台账里
> **逐条登记为未覆盖 + 归属计划 6**（与 §1.4 更正后的口径一致：渲染但不可达 / 不渲染的行仍算在 260 行集内，
> 由 `check-coverage-claims.mjs` 核「不重不漏」，不靠「实现了」这句话）。
> 本 Task 的对照表因此是 **72 行 = 32 行有实现落点 + 40 行登记未覆盖**，
> **不新增** `story-language-service` 的复刻（否掉 (a)），**不新增** `chapters/{id}/semantic` 的调用（否掉 (b)，
> 它会让 oracle 多出旧版没有的一条 GET）。`storyRefactorPreview` 那一族的归属见设计 §11 与计划 6。

### 1. 边界裁定：99 = 72 + 27，先写进报告再动手

实测（作者跑过）：`5498–5644` **跨了两个兄弟 `<section>`** —— `5498–5604` =
`<section id="story-chapters">` → **72 条**（本 Task 实现）；`5606–5642` =
`<section x-show="storySelectedEntityId">`（实体编辑稿表单：`storyEntityEditorDraft.*` 5 条 `x-model`、
`@submit.prevent="saveStoryEntity()"`、`closeStoryEntityEditor()`）→ **27 条，语义归 Task 6**。

复现（期望输出 `99 72 27`）：
```bash
node -e '
const fs=require("fs");const rows=fs.readFileSync("docs/implementation/behavior-inventory.md","utf8")
 .split("\n").filter(l=>/^\| BI-/.test(l)&&l.includes("plan-3a-story-state"))
 .map(l=>l.split("|").map(s=>s.trim())).filter(c=>{const n=+c[4];return n>=5498&&n<=5644;});
console.log(rows.length,rows.filter(c=>+c[4]<=5604).length,rows.filter(c=>+c[4]>=5606).length);'
```
归属规则：对照表**覆盖全部 99 行**，27 行标 `移交 Task 6` 并给落点建议（`StoryEntityEditor.tsx`，与
`#story-chapters` 平级）。不得为凑绿越界实现 `saveStoryEntity`（它的 CAS 是 `expected_updated_at`）。

### 2. 先写失败测试：三个写动作的 wire 形状（实现为空，必须见红）

`chapter-mutations.test.ts`，用 `createStoryService(fakeApi)` 注入。断言五条：
1. `POST chapters` body 逐字 `{note_path,title,status}`；`note_path === currentNote` 时**不含 `content` 键**，
   不等时 `content:''`（`app.js:5780`）。用 `not.toHaveProperty("content")`——断言 `content` 为
   undefined 不等价（序列化后键会消失）。
2. `POST drafts/promote` body 逐字 `{note_path,title,content,status:'drafting'}`，`title` 来自
   `note_path.split('/').pop().replace(/\.md$/i,'')`（`app.js:5813`）；URL 逐字
   `/api/story/drafts/promote?project_id=<enc>`（`project_id` 在末尾）。
3. `PATCH chapters/<enc id>` body **含 `expected_revision_id`，值 = 传入 chapter 的 `current_revision_id`**
   （`app.js:5860`），`content` 为当前正文。
4. 单飞：sync 未落定前再调一次，**service 只被调用一次**（`app.js:5855`）。用 generation 令牌实现，
   **不得**把 `_storyChapterSyncPromise` 这个 Promise 字段搬进视图 store（搬语义不搬实现）。
5. 缺 `note_path` 且无 `currentNote` → **service 调用次数为 0**，返回 `chapter_path_required` 文案
   （`:5768-5771`）—— 与 G4 同源的就绪守卫。
```bash
npm --prefix frontend run test:unit:app -- src/features/story/chapter-mutations.test.ts
```
期望：**红**，报缺模块（**未实测**，文件尚不存在），跑完把真实输出贴进报告。

### 3. G2：写后失效集合逐点照抄（本 Task 最易做错且最难发现）

全集 9 点：`app.js:1019`、`:2734`、`:5628`、`:5825`、`:6263`、`:6345`、`:6548`、`:6759`、`:11929`；
**本切片实测只一个点落进来**：

| 动作 | 旧版调用点 | 新版失效 | 依据 |
| --- | --- | --- | --- |
| 提升草稿 | **`app.js:5825`** | **全 10 条 query invalidate** | 该点调的就是无参 `loadStoryState()` |
| 创建章节 | 无 | **不 invalidate**，按 `:5786-5787` 的比较器就地合并进 `['story',projectId,'chapters']` | `:5786-5792` 全程不碰 `loadStoryState` |
| 同步 PATCH | 无 | **不 invalidate**，`:5863` 只 `map` 替换那一条 | 同上 |
| 保存文档尾部 | `:11943` 触发 sync、`:11929` reload | **不属本 Task**：文档保存归计划 2 `state/document-session.ts`，本 Task 只导出可被它调的 sync，报告写明交接面 | — |

报告里必须出现这句（原样填）：「提升草稿的失效集合照抄 `app.js:5825` 这一个调用点，即 `storyQueries()`
全部 10 个 key；创建/同步照抄 `app.js:5786`/`:5863` 的本地合并不 invalidate。file:line 证据：<粘贴>。」
**禁止两种顺手改法**：把提升改成只失效 `chapters`（少发 9 条 → oracle 红）；给创建/同步补全量
invalidate（多发 20 条 → 同样红）。§8 偏离 1 已把「整组重取」钉为刻意的。

### 4. G3：CAS 双向判别（缺一条不算做完）

三条**同时存在**的用例，让「忘带字段」和「把 400 当冲突」都跑不掉：
- 正向：PATCH 返 200 + 新 chapter → body 里 `expected_revision_id` 等于该 chapter 的
  `current_revision_id`；缓存就地替换；`invalidateQueries` **调用次数为 0**。
- 反向 A：PATCH 返 `400 {detail:'revision conflict: expected r7, current r8'}` → 走冲突分支、
  提示 key 是 `story.chapter_revision_conflict`、且兜底 key `error_sync_chapter` **不出现**。
- 反向 B：PATCH 返 `400 {detail:'chapter not found'}` → 走**兜底**分支、冲突分支**不**触发。
  只写 A 不写 B，则「任何 400 都算冲突」的实现也能全绿。
- 机检（作者实测 `story-service.ts` 已无 409）：`grep -rn "409" frontend/src/features/story/ frontend/src/services/story-service.ts` → 空输出。
- **冲突后的恢复语义 = 与旧版同形，不重载**（`2026-09-20` 改判，见设计「执行期更正」第 15 条 + `0aaa191`）。
  本条**原先**写的是「§2.3/`BC-0123` 要求冲突后必须重载，而旧版只 toast → 按 BC-0123 实现并在报告里
  登记『新版多发 10 条 GET』的偏离」。**那个前提是我的错**：实测 `app.js:5862–5876` 的 `.catch` 只
  `storyError` + 条件 toast 然后原样 `throw`，`finally` 清 `_storyChapterSyncPromise`，**旧版从不因冲突重取**。
  已改判后的口径：冲突分支**不得** `invalidateQueries`（与上面正向那条的「次数为 0」同一条规则），
  因此**也不需要**在报告里登记「多发 10 条 GET」的偏离——照旧版做，oracle 才对齐。
  谁若在本 Task 里加回「冲突后重取」，oracle 会立刻报「新版发出旧版没有的请求」，判回归不判偏离。

### 5. G9：不新增 locale key，冲突测试钉「缺 key 的回退形态本身」

作者实测：6 键 `chapter_revision_conflict`、`chapters_count`、`chapter_path_required`、`chapter_bound`、
`error_bind_chapter`、`error_sync_chapter` —— `locales/zh-CN.json` 全 `:Y`、`locales/en-US.json` 全 `:N`。
配合 `src/i18n/index.ts:31`（两级都取不到 → 返回 key 本身）→ **en-US 下这六条提示的真实形态就是字面量
`story.chapter_revision_conflict`**，要钉的是这个，**不得**断言手抄英文句子。做法：把 6 个 key
**排除**在 `installSentinelDictionary` 的 key 列表外，断言渲染文本 `toBe("story.chapter_revision_conflict")`；
渲染成 `«story.…»` 反而证明手抄了词条。`chapters_count` 带 `{{count}}`（zh-CN 值 `'{{count}} 个章节'`），
要验插值就用该 helper 第二参 `overrides` 传真实词条。机检：`git diff --name-only HEAD -- locales/` 空输出。

### 6. G8：排序测试数据不得用中文串当排序键

旧版比较器（`app.js:5786-5787`、`:5821-5822`）是
`String(a.updated_at||'').localeCompare(String(b.updated_at||'')) || a.id.localeCompare(b.id)` ——
**第一键 `updated_at`、`id` 只做 tie-break、`title` 不参与排序**。三条要求：
- 原样搬运，**不改**成 `localeCompare(x,{numeric:true})` 之类「更好」的形式。
- 夹具 ≥3 条 chapter，其中 **2 条 `updated_at` 相同**（逼出 id tie-break 分支），`title` 用中文、
  `id`/`updated_at` 用 ASCII；期望顺序只由 `updated_at`+`id` 决定。
- 反证（必做并贴红输出）：临时把比较器换成 `a.title.localeCompare(b.title)` 必须变红；若中文夹具
  恰好排出同样顺序 → 换夹具直到它红，否则这条判别是假的。

### 7. 组件：承载步骤 1 裁定的 72 条

- 根 `id="story-chapters"`；`data-legacy-chapter-list="true"` 实测在 `index.html:5499`、`:5509`、`:5520`
  **三处全保留**。作者跑过 `grep -rn "legacy-chapter-list|legacy-story-chapter-title" tests/
  frontend/browser-tests/ docs/implementation/behavior-contracts.md` → **空输出**（不是被断言锁住的契约），
  仍保留，因为 Task 9 的 oracle 尚未写、现在删是替它做决定。`#legacy-story-chapter-title` 实测 `:5511`
  （设计 §1.1 写的「5498 段内」是**区间**不是行号）。
- 空态 `x-if="storyChapters.length === 0"` → 条件渲染；3 处 `x-cloak` **不需要对应物**（React 无 Alpine
  首帧问题），对照表标 `消除（§4.2 架构层面失效）`。
- 展示态从 query 派生：`storyChapters` 是数据（**不进 store**）、`storyChapterDraft` 是视图态。按钮文案
  全是 `t('story.*')`，**不得**补 emoji；`iconoir-react` 与旧版 DOM 不一致时宁可不加。
- 项目切换：所有 mutation 的 `onSuccess` 只用 `variables.projectId` 定位缓存，不读全局当前项目（§2.6）。
```bash
npm --prefix frontend run test:unit:app -- src/features/story/StoryChaptersSection.test.tsx
npm --prefix frontend run typecheck:app     # 实测存在：tsc --noEmit -p tsconfig.app.json
```

### 8. 本 Task 行集的逐条对照表的**产出方法**（不是「对照」两个字）

取数：把步骤 1 脚本的 `console.log(rows.length, …)` 换成
``console.log(`| ${c[1]} | ${c[2]} | ${c[3]} | ${c[4]} | ${c[7]} |  |  |`)``（先按 `+c[4]` 升序排），
重定向到临时文件。**过滤条件必须是「切片 = plan-3a-story-state」且「行号 ∈ 5498–5604」**——
只按切片过滤会捞出整片的 260 行。作者实测（改判后重跑）：本区间 **72 行**，首两行 `BI-0933`/`BI-0934`（5501、5502）。粘进
`task-5-report.md` 并补表头 `BI- | 类型 | 指令 | index.html 行 | 旧版片段 | 新版落点 | 契约`。填写规则：
- 「新版落点」必须是 `frontend/src/…:<行号>`；不落地写 `消除（§4.2，理由）`、`登记未覆盖（0.4 裁定，归计划 6）`
  或 `移交 Task 6`。**空一格算没交付。**
- 「契约」只填既有 `BC-00xx`；要立新的**不要往 `behavior-contracts.md` 写**（G12 改判后：本切片该文件
  只有一个写者 = Task 9），在对照表里写「拟立 `BC-012x`」并把正文与出处放进报告。
  作者实测 `grep -o "BC-[0-9]\{4\}" docs/implementation/behavior-contracts.md | sort | tail -1` →
  控制器在 `71855cf` 重跑同为 **`BC-0122`**（Task 1–3 全部零回填，符合单一写者裁定）→ 新契约的
  最终编号由 Task 9 一次性续编，**开工前重跑该 grep 以实测值为准**。
- 收尾统计（按 0.4 裁定与更正第 16 条重写；原先写的 `72 实现 + 27 移交 + N 消除 = 99` 把「已交付」
  和「行集」混成一谈）：本 Task **`32 实现 + 40 登记未覆盖（归计划 6）= 72`**（若有 `消除` 项，
  从 32 里分出、三类互斥、相加仍等于 72）；另外 **27 行移交 Task 6**。

### 9. 门禁与提交（一步提交，逐路径）

```bash
npm --prefix frontend run gate:app
node frontend/scripts/extract-alpine-inventory.mjs --check
npm --prefix frontend test
git log c5d4364..HEAD -- frontend/app.js frontend/index.html frontend/story-language-service.js
git status --short
```
期望（G10、§7 验收 2/3/9）：`--check` 三数字逐字不变（`2187 / 2255 / plan-3a-story-state 260`），
**不许动 `slice-map.mjs` 去凑**；`npm test` 仍 **44/0**（6+16+22）；冻结 `git log` 空；`git status --short`
干净。`gate:app`/`check-discipline` **未实测**（另有 lane 占端口与 `dist-app`）；若红在别人的文件上，报告
写清红点路径，不顺手修别人的东西。**四档 locale 未跑、延至 Task 9 集中跑**（G8：只有 jsdom 单测时
**不得**声称 locale 验收通过）。
```bash
git add frontend/src/features/story/StoryChaptersSection.tsx \
        frontend/src/features/story/StoryChaptersSection.test.tsx \
        frontend/src/features/story/chapter-mutations.ts \
        frontend/src/features/story/chapter-mutations.test.ts
# 其余按实际改动逐路径 add；禁止 git add -A（多 lane 会吞别人的暂存）
git commit -m "feat(story): 章节段 React 组件与写动作（CAS 双向判别、草稿提升整组失效）"
```

### 完成判据

1. **72** 行对照表逐行有落点或**显式登记**：`32 有实现 + 40 登记未覆盖（归计划 6，见 0.4 裁定）= 72`，无空格。
   （「99 行」是 §1.1 的旧口径，已由设计更正第 16 条拆成 `72 本 Task + 27 移交 Task 6`——
   报告里若还写 99，按新口径更正，不要为了让旧句子成立而把 27 行塞回本 Task。）
   一个自洽提交、`.superpowers/` 未入库。
2. **G2**：报告原样点名「失效集合照抄 `app.js:5825`」+ 创建/同步不 invalidate 的 `:5786`/`:5863` 证据；
   测试存在 `invalidateQueries` 次数为 0 的断言（防过度失效）。
3. **G3**：步骤 4 三条判别全在、`grep 409` 空。**G5**：未知 id 的 GET(404)/PATCH(400) 分路由各一条测试，
   报告写明 `main.py:2270` 不可达。
4. **G9**：`git diff --name-only HEAD -- locales/` 空、断言钉 key 字面量。**G8**：中文 `title` 不参与排序键，
   贴出「换成 title 排序必红」的真实输出。
5. 三项门禁退出码 0、`npm test` 44/0、`--check` 三数字不变、冻结 `git log` 空。
6. 0.4 的裁定（不渲染语义面板、40 条登记未覆盖归计划 6）与「冲突后**不**重载」两条都在报告里
   引到 file:line 并**照裁定实现**；报告不得把它们当成未决阻塞或「有意偏离」上报——
   它们分别是控制器已下的裁定与已改判的旧错误（设计更正 15/18）。

**作者实测过**：99/72/27 计数、`<section>` 嵌套（5498/5604、5606/5642、5645）、6 键 zh-CN/en-US 差集、
`app.js` 全部 chapter file:line、`index.html` 5499/5509/5511/5520、`story-service.ts:222-241`、
`main.py` 六条路由 + `story_state.py:1129/1132`、当前最大契约号 `BC-0122`、两个 legacy 锚点零引用。
**未实测**：`pytest -k chapter`、步骤 2 的红输出、`gate:app`/`check-discipline`/`test:unit:app` 当前结果
（另有 lane 占端口与 `dist-app`）、四档 locale。

---

## Task 6：实体列表 + 实体编辑稿（5645–5679 的 21 条 + 5606–5644 的 27 条 = 48 条）

### Task 6 —— 实体段（`#story-settings-section`，`index.html:5645–5679`，21 条）

**Files**
- 新建：`src/features/story/StoryEntitiesSection.tsx`、`src/features/story/story-entities-section.test.tsx`
- 修改（逐路径 add，只加自己那几条）：`src/features/story/mutations.ts`（追加
  `useDeleteStoryEntityMutation`）、`src/features/story/hooks.ts`（追加 `useStoryEntities`）、
  `src/features/story/errors.ts`（追加实体分支）、`src/state/story-store.ts`（`storyEntityQuery`、
  `storyShowHiddenEntities` 两个**视图态**字段，字段名与 `app.js:688` 逐字对齐）
  → 这三个 `features/story/*` 文件由 Task 5 首建；**若 Task 5 尚未落地，本 Task 建它并在报告里写明**。
- 消费但不修改：`src/domain/story-entities.ts`（Task 2 交付，对应 `app.js:6394/6408/6417/6430/6437`）、
  `src/domain/story-labels.ts`（`storyKindLabel` `app.js:1701`、`storyStatusLabel` `:1706`）

**Interfaces consumed**：Task 1 的 `createStoryService` 的
`listEntities / updateEntity / deleteEntity`（`story-service.ts:203/252/263`）、
`storyQueries(projectId, service).entities`、`StoryEntityPatch`（含必填 `expected_updated_at`，`:99–106`）、
`StoryEntity`（`:46`）、`storyKeys.resource(projectId, resource)`、`i18n` 的 `t()`、`retry: false` 默认值。

**前置阅读**：设计 §2.3、**§2.8**、§4.1；本文件 §0.1–§0.4；`app.js:6362–6470`、`6491–6560`、`6619–6657`。

**Steps**

1. **先生成 21 条对照表并进报告**（跑 §0.3 末尾那条 `python3` heredoc，期望 `实体段 21`）。
   报告里每条 BI- 必须写四列：`ID | 旧版表达式 | 新版落点（组件/hook/domain） | 覆盖方式（渲染断言 / 单测 / 不覆盖+理由）`。
2. **DOM 契约逐字冻结测试**（先写失败测试，看红）：断言存在的
   `id="story-settings-section"`、`class="story-overview-secondary rounded border"`、
   `data-surface="story-overview-secondary"`、内层 `id="story-settings-list"`、
   空态 `class="story-empty-state" data-empty-state="story-settings" role="status"`、
   列表项 `:data-entity-name`（`index.html:5664` 的 `data-entity-name="entity.name"`）、
   三处 `aria-label` 用 `storyLabel('insert_story_link_for'|'open_setting_for'|'delete_setting_for', {name})`。
   > **`#story-settings-section` 装的是实体列表**（§2.8 / `BC-0126`）。id 是被冻结断言锁住的契约，
   > **逐字照抄**；文件名却必须是语义名 `StoryEntitiesSection.tsx`。
   > 若图省事把文件也叫 `StorySettingsSection.tsx`，评审按 `BC-0126` 判不合格。
   ```bash
   npm --prefix frontend run test:unit:app -- src/features/story/story-entities-section.test.tsx
   ```
   期望：**红**，报缺组件而不是缺导出。
3. **domain 复用核对**：`storyEntityDisplayStats / storyEntityDisplayNotice / storyDisplayEntities /
   filteredStoryEntities` 四个纯函数必须来自 `src/domain/story-entities.ts`，组件里**不得重新实现**。
   钉三条易碎语义：① 匹配集是 `name/kind/summary/aliases`（`app.js:6362–6372`）；② `hiddenCount`/
   `duplicateCount` 口径（`:6425–6426`）；③ `storyShowHiddenEntities=true` 时直返 named（`:6443`）。
   同时钉一个**既有缺陷**：`storyEntityIsImportNoise`（`6394–6402`）里
   `if (storyEntityHasEvidence(entity)) return false; return false;` **两支同值**，「有证据」判据实际不生效。
   **照抄不改**，测试名与报告写明「既有缺陷，与旧版同形」，并按 §4.3 进「执行期更正」候选。
4. **【G8 硬警告】排序测试数据不得用中文串当排序键。**
   旧版 `createStoryEntity` 在 `app.js:6638–6639` 用的是
   `.sort((a, b) => a.name.localeCompare(b.name))` —— **不带 locale 参数**，
   在生产里是不确定行为（计划 2 §4.4 第 16 条已定为「忠实搬运」）。
   因此：(a) 搬运这段排序时保持不带 locale 参数的字面形式；
   (b) **任何断言顺序的测试用例，实体名一律用 ASCII**（`alpha/beta/gamma`），
   中文实体的测试数据只允许用于「渲染出中文名」这类非顺序断言；
   (c) 不许为了让 Node 与浏览器结果一致而加 `{ sensitivity: 'base' }` 或显式 locale —— 那是行为改变。
5. **【G2】写后失效集合，点名 file:line**（这一段是 Task 6 最容易做错的地方，因为有三种不同结果）：

   | 动作 | 旧版出处 | 新版失效动作 |
   | --- | --- | --- |
   | 删除实体 | `app.js:6548` 的 `loadStoryState()` | **全 10 条 key 一起 `invalidateQueries`**（`StoryQueries` 的 keyof，与 G1 的 10 个 key 一一对应） |
   | 保存实体（PATCH） | `app.js:6491` **没有** `loadStoryState()`；`6509` 本地 `map`、`6516` 重置 `expected_updated_at` | **一条都不失效**。用 `setQueryData(entitiesKey, …)` 写回响应实体，并把草稿的 `expected_updated_at` 换成响应里的 `updated_at` |
   | 新建实体（POST） | `app.js:6619` **没有** `loadStoryState()`；`6638` 本地追加 + 排序、`6650` 只刷文档 | **一条都不失效**。`setQueryData` 追加并按步骤 4 的口径重排 |

   报告里必须把上表三行的 file:line 逐条写出来。
   **不得凭直觉改成「只失效 `entities` 那一条」**，也**不得**「顺手」给 PATCH/POST 加 invalidate
   —— 那会让新版多发 10 条 GET，Task 9 的 oracle 逐位比对必红（§2.1）。
   `app.js` 另外 7 个 `loadStoryState()` 调用点（`1019/2734/5628/5825/6263/6345/11929`）
   不归本 Task，不要「一并处理」。
6. **【G3】CAS 双向判别测试**（实体用 `expected_updated_at`，**不是** `expected_revision_id`）：
   - 正向：fixture 的 `entity.updated_at = "2026-09-20T10:00:00+08:00"`，
     断言 PATCH body 里 `expected_updated_at` 等于该值（钉 `app.js:6463` 建稿 → `:6506` 发出这条链）。
   - 反向：mock 抛 `new Error("revision conflict: expected X, current Y")`
     （`backend/story_state.py:2027–2030` 的原文形状），断言进入**冲突分支**：
     `error.message` 含 `revision conflict` → 重载实体列表 + 给作者可恢复提示；
     **不得**把响应实体静默写回覆盖。
   - **全文件 `grep -n '409' src/features/story/ src/services/story-service.ts` 必须无输出**（故事域没有 409，
     冲突是 **400 的 detail 子串**，`main.py:1088–1090`）。把这条 grep 命令和它的空输出贴进报告。
   - 删除路径同规则：`deleteEntity` 的 body 是 `{confirm:true, expected_updated_at}`
     （`app.js:6543–6544`），冲突文案是 `story_state.py:2084` 那句，**同样含** `revision conflict`。
7. **【G5】错误码不对称，按「资源 + 方法」分别钉**，不许写一条通用判定：
   - `GET /story/entities/{未知 id}` → **404** `"entity not found"`（`main.py:2404/2409`）
   - `PATCH /story/entities/{未知 id}` → **400** `"entity not found"`（`story_state.py:2025`）
   - 两条的 **detail 文案逐字相同**，只有状态码不同 → 测试必须**同时**断言码与文案，
     并在注释里写明这条不对称是**既有事实**（§2.4）。
   - `DELETE` 不带 `confirm` → 400 `setting deletion requires confirm=true`（`main.py:2467`）；
     带 `confirm` + 未知 id → **404**（`main.py:2470`）。service 层恒发 `confirm:true`，
     所以「缺 confirm」只能作为**后端契约测试**存在（直接用 `fetchImpl` 造一条不带 confirm 的请求）。
8. **【G9】不得新增 locale key**。本段用到的 15 个 `t()` 键在 zh-CN/en-US 都在（§0.4 实测），
   但在那 10 个未翻译 locale 下必须走 `i18n/index.ts:30` 的英文回落。
   测试要钉**回退形态本身**：`applyTranslations({locale:{}, fallback:{}})` 时 `t('story.delete_setting')`
   返回字面量 `"story.delete_setting"`；有 fallback 时返回 en-US 的英文值。
   **禁止**在测试里手抄中文/英文句子当作期望值（计划 2 §5.1 的坑）。
9. **三条越界项按「渲染但有缺口」登记，不许静默删按钮**：
   - BI-0025 `openStoryEntity`（`index.html:5672` → `app.js:6455`）：目标实体编辑表单
     `index.html:5606–5644`（`@submit="saveStoryEntity()"` 在 `5614`）行号落在**章节段 5498–5644**，即 Task 5 地盘。
     本 Task 只交付「点 open 后把草稿（含 `expected_updated_at`）写进 store」，并在报告里点名这条跨 Task 边界。
   - BI-0024 + BI-0692 `insertStoryLink`（`index.html:5671` → `app.js:6468`）：六个副作用
     （读 `#note-editor` 选区、写 `noteContent`、`closeStoryWorkspace()`、`setSelectionRange`、
     `autoSave()`、`refreshStorySemantics()`）在 3A **无落点**。按钮**必须渲染**（`x-show="currentNote"`
     等价条件保留），点击按 §1.4 口径给**明确反馈**（`ui-store.panelError` + `role="alert"` 形态），
     **不渲染死按钮、不静默吞点击**，进台账「部分覆盖」+「执行期更正」。
   - `app.js:6640` 的 `document.querySelectorAll('story-entity-picker')` 是自定义元素 DOM 耦合，
     **不搬**（§4.2），报告记一句「架构层面失效」。
10. **跑门禁（本 Task 只跑不占端口的那几档）**：
    ```bash
    npm --prefix frontend run typecheck
    npm --prefix frontend test
    node frontend/scripts/extract-alpine-inventory.mjs --check
    ```
    期望：`typecheck` 退出码 0；`npm test` **仍 44 / 0**（本 Task 不新增 `frontend/scripts/*.test.mjs`）；
    `--check` 仍报 `2187 条 / 2255 次出现 … plan-3a-story-state … 260`（G10：不得为过而改 `expected`）。
    **本 Task 明确不跑** `gate:app`、`build`、`verify:legacy-baseline`、`test:browser*`（有 lane 占 4173 与 `dist-app`），
    在报告里写「未实测，预期由控制器在 HEAD 合并时实跑」。
11. **冻结核对 + 一个提交**：
    ```bash
    git status --short
    git log c5d4364..HEAD --oneline -- frontend/app.js frontend/index.html frontend/react/
    ```
    期望：第二条**空输出**（旧版零改动）。然后**逐路径** add（**禁止 `git add -A`**）：
    ```bash
    git add frontend/src/features/story/StoryEntitiesSection.tsx \
            frontend/src/features/story/story-entities-section.test.tsx \
            frontend/src/features/story/mutations.ts frontend/src/features/story/hooks.ts \
            frontend/src/features/story/errors.ts frontend/src/state/story-store.ts
    git commit -m "feat(story): 实体段迁移——冻结 #story-settings-section 承载实体列表，并按旧版调用点定 CAS 与写后失效口径"
    ```

**完成判据**：21 条 BI- 逐条对照表在报告里；`#story-settings-section` 与 `data-empty-state="story-settings"`
逐字保留且 `BC-0126` 语义有注释；G2 三行失效集合点名 `app.js:6548/6509/6516/6638/6650`；
G3 双向判别各有测试且 `grep -n 409` 空；G5 钉住 GET=404 / PATCH=400 且 detail 同文案；
G8 的排序夹具全 ASCII；G9 无新增键、回退形态有测试；`typecheck` 0 / `npm test` 44-0 / `--check` 260 不变；
一个自洽提交；`insertStoryLink` 与 `openStoryEntity` 两条越界进台账。

---

---

## Task 7：关系段（`index.html:5680–5708`，12 条）

### Task 7 —— 关系段（`#story-relationships-section`，`index.html:5680–5708`，12 条）

**Files**
- 新建：`src/features/story/StoryRelationshipsSection.tsx`、
  `src/features/story/story-relationships-section.test.tsx`
- 修改：`src/features/story/mutations.ts`（追加 `useDeleteStoryRelationshipMutation`，
  并把 `createStoryRelationship` 的 POST/PATCH 两个 mutation 落在**同一文件**——见步骤 2 的越界说明）、
  `src/features/story/hooks.ts`（`useStoryRelationships`、`useStoryRelationTypes`、`useStoryEntityIndex`）、
  `src/features/story/errors.ts`、`src/state/story-store.ts`
  （`storyRelationshipEditingId` 等视图态字段名与 `app.js` 逐字对齐；**关系数据不进 store**）
- 消费但不修改：`src/domain/story-labels.ts`（`storyRelationshipMeta` `app.js:2374`；同文件还含
  `storyRelationTypeLabel` `:2338`、`storyRelationStatusLabel` `:2318`、`storyVisibilityLabel` `:2323`、
  `storyConfidenceLabel` `:2333`）

**Interfaces consumed**：`listRelationships / listRelationTypes / createRelationship /
updateRelationship / deleteRelationship`（`story-service.ts:207/205/275/282/292`）、
`StoryRelationship`（`:58`）、`StoryRelationType`（`:57`）、`storyQueries().relationships` 与
`.relationTypes` 与 `.entities` 三条；Task 6 的实体列表（`storyEntityName` 要用）。

**前置阅读**：设计 §2.4、§2.1；本文件 §0.1–§0.4；`app.js:2318–2392`、`6560–6575`、`6684–6770`、`3024–3038`；`backend/main.py:2487–2580`；`story_state.py:2275–2310`、`:2376–2400`。

**Steps**

1. **生成 12 条对照表进报告**（§0.3 的 `python3` heredoc，期望 `关系段 12`），
   列同 Task 6 步骤 1。特别钉住 **`x-for` 无 `x-show`、无查询框、无排序**：
   `storyRelationships` 是 `app.js:2586` 的直赋值，顺序由后端
   `story_state.py:2426` 的 `ORDER BY created_at, id` 决定，**前端不重排**。
2. **【边界，必须先读】本段 12 条里只有一条会发写请求。**
   `createStoryRelationship()` 的表单在 `index.html:6704`（上下文抽屉 `#story-context-relationships`，
   起于 `6699`），属 **`plan-3b-story-panels`（设计 §1.3 明确「不纳入」）**；PATCH 的编辑入口也在抽屉里。
   本段唯一的网络写是 **BI-0028 `deleteStoryRelationship`（`index.html:5702`）**。
   → 任务表 Task 7 那行「POST/PATCH/DELETE 与错误码」**按字面无法全部用本段 DOM 驱动**。处置（不许自改策略）：
   - POST/PATCH 在**服务层 + mutation 层**交付、各有单测（Task 1 已给 `createRelationship`/`updateRelationship`，
     本 Task 负责 mutation 的 body 组装与失效）；**不**在本段渲染创建/编辑表单，**不**新建抽屉；
   - 报告写明「POST/PATCH 的 DOM 可达性归 3B，本切片只有服务层覆盖」，进「执行期更正」；
   - BI-0027 `focusStoryRelationshipCreator()`（`5692` → `app.js:3024`）是跨切片跳转：必须渲染按钮 +
     点击给明确反馈（§1.4 口径），**不得**渲染死按钮，也**不得**搬 `$nextTick`+`scrollIntoView`+`querySelector`。
3. **DOM 契约逐字冻结测试**：`id="story-relationships-section"`、
   `class="story-overview-secondary rounded border"`、`data-surface="story-overview-secondary"`、
   空态容器 `class="story-empty-state" data-empty-state="story-relationships" role="status"`
   （**注意它是 `<div>` 且内含两个 `<p>` + 一个 `<button>`**，`index.html:5684–5694`）、
   列表项 `:key="'workspace-rel-' + relationship.id"`（前缀逐字，与实体段的 `'workspace-'` 不同）。
   ```bash
   npm --prefix frontend run test:unit:app -- src/features/story/story-relationships-section.test.tsx
   ```
   期望：红（缺实现）。
4. **三条标签回退链要各自有单测，且不许新增 locale key（G9）**：
   - `storyRelationshipLabel`（`app.js:6560`）= `storyEntityName(源) → storyRelationTypeLabel(类型) → storyEntityName(目标)`。
     `storyEntityName`（`app.js:6357–6360`）的三级回退是 **name → id → `storyLabel('unknown_entity')`**，
     测试要钉「实体已删但关系还在」时显示的是**裸 id**，不是空串。
   - `storyRelationTypeLabel`（`app.js:2338–2342`）的三级回退是
     **词条 `story.relation_<id>` → `relationTypes.find(id).label` → 原始 id**。
     实测 `zh-CN` 与 `en-US` 各含 15 个 `relation_<id>` 类型键（`romantic`…`former_member_of`），
     与后端 `RELATION_TYPES`（`story_state.py:55`）的 15 个 id **一一对应**；未知类型走第三级。
     测试钉**回退形态本身**（同 Task 6 步骤 8 的 `applyTranslations` 手法），不许手抄句子。
   - `storyRelationshipMeta`（`app.js:2374–2381`）是 4 段 `filter(Boolean).join(' · ')`，
     **末段是裸 `revision_id`**——它同时是 CAS 的可见证据，测试要钉它出现。
     BI-1004 的 evidence 三元（`index.html:5701`）用 `storyEvidenceLabel`（`app.js:6564`），
     空 evidence 时取 `t('story.evidence_not_attached')`。
5. **【G8】顺序断言只许用 id，不许用中文标签当排序键。**
   本段前端不排序（步骤 2 已述），所以 (a) **禁止**在组件里加任何 `.sort(...)`；
   (b) 测试 fixture 的关系类型/实体名可含中文，但**断言列表顺序时必须断 `data-*` 或 key 序列**，
   不许 `expect(texts).toEqual([...])` 依赖 `localeCompare`；
   (c) 若确实要钉一个顺序，钉 `created_at, id` 的输入顺序原样呈现。
6. **【G2】写后失效集合，点名调用点**：

   | 动作 | 旧版出处 | 新版失效动作 |
   | --- | --- | --- |
   | 删除关系 | `app.js:6759` 的 `loadStoryState()` | **全 10 条 key 一起失效**（G1 的 10 个 key 一一对应） |
   | 新建关系（POST） | `app.js:6684` 的 `editing=false` 分支：`6725–6726` 本地追加，**无 `loadStoryState()`** | **一条都不失效**，`setQueryData(relationshipsKey, …)` 追加，**不重排** |
   | 编辑关系（PATCH） | 同上，`6725` 的 `map` 分支，**无 `loadStoryState()`** | **一条都不失效**，`setQueryData` 原位替换 |

   报告必须写出这三行 file:line。旧版 9 个 `loadStoryState()` 调用点里本段只认领 **`6759`**；
   实体段认领 **`6548`**；其余 7 点（`1019/2734/5628/5825/6263/6345/11929`）不属 lane B 的 Task 6/7。
7. **【G3】CAS 双向判别，字段是 `expected_revision_id`（与实体段不同，别抄错）**：
   - PATCH：`app.js:6714` `payload.expected_revision_id = draft.expected_revision_id || draft.revision_id || 'initial'`
     —— **`'initial'` 这个兜底字面量要照抄**；**POST 不带该字段**（`6691–6712` 的 payload 里没有它）。
   - DELETE：`app.js:6755` `expected_revision_id: relationship.revision_id || undefined`，
     与 `confirm: true`（`:6754`）同在 body；`undefined` 时**整键不出现**（Task 1 的 service 已如此实现，
     见 `story-service.ts:292–297`）。
   - 正向测试：断言 PATCH/DELETE body 里 `expected_revision_id` 等于 fixture 的 `revision_id`。
   - 反向测试：mock 抛 `new Error("revision conflict: expected A, current B")`
     （`story_state.py:2305–2308` 原文形状）或 `"revision conflict: relationship changed before it was deleted"`
     （`:2393`）→ 断言走**冲突分支**（重载 + 可恢复提示），不静默覆盖。
   - **`grep -n '409' src/features/story/StoryRelationshipsSection.tsx src/features/story/mutations.ts` 必须空输出。**
8. **【G5】关系侧的实测码，与实体侧不对称（这条按实测钉，别照搬实体段）**：
   - `PATCH /story/relationships/{未知 id}` → **400** `"relationship not found"`（`story_state.py:2303`）。
   - `DELETE` 缺 `confirm:true` → **400** `"relationship deletion requires confirm=true"`（`main.py:2564`）。
   - `DELETE` 带 `confirm` + 未知 id → **404** `"relationship not found"`（`main.py:2568`，
     路由**先于** store 手写 404，与实体 `main.py:2470` 同形）。
   - **实测更正一处设计口径**：设计 §2.4 把 relationship 列进「404 只在 handler 手写处（chapter/**entity**/
     relationship/… 的 **GET**）」的清单里，但 `main.py` 的关系路由只有
     `GET 列表:2487 / POST:2510 / PATCH:2540 / DELETE:2557`——**不存在 `GET /story/relationships/{id}`**。
     那个手写 404 在 **DELETE** 上。报告里按实测写，并把它作为设计文档待更正项提出（不要改设计文件）。
   - 未知 `project_id`：一律 **400**（`main.py:932` → `story_http_error` → `:1088–1090`），
     与 semantic 那三处 404（`:2298/:2323/:2370`）不同路，**不许写通用判定**。
9. **`relation-types` 只有读、且后端不接 `project_id`**（实测）：
   `main.py:2415` 的签名是 `list_story_relation_types()`，**零参数**，返回静态 `RELATION_TYPES`；
   旧版仍把它放进 10 连发（`app.js:2569`），Task 1 的 `storyRequest` 会给它拼 `project_id`。
   → 保持发出（oracle 比的是请求序列，§2.1），但在代码注释里写明「后端忽略该参数、结果与项目无关」，
   **不得**因为「反正不读」就把它从 10 条里省掉，也不得改成 `enabled: true` 常量请求。
10. **跑门禁（同 Task 6 步骤 10 的档位）**：
    ```bash
    npm --prefix frontend run typecheck
    npm --prefix frontend test
    node frontend/scripts/extract-alpine-inventory.mjs --check
    ```
    期望：0 / `44 / 0` / `260` 不变。**不跑** `gate:app`、`build`、`verify:legacy-baseline`、`test:browser*`，
    报告写「未实测，预期由控制器在 HEAD 实跑」。
11. **冻结核对 + 一个提交**：
    ```bash
    git status --short
    git log c5d4364..HEAD --oneline -- frontend/app.js frontend/index.html frontend/react/
    git add frontend/src/features/story/StoryRelationshipsSection.tsx \
            frontend/src/features/story/story-relationships-section.test.tsx \
            frontend/src/features/story/mutations.ts frontend/src/features/story/hooks.ts \
            frontend/src/features/story/errors.ts frontend/src/state/story-store.ts
    git commit -m "feat(story): 关系段迁移——按实测钉 PATCH=400/DELETE=404 的不对称与 expected_revision_id 双向判别"
    ```

**完成判据**：12 条逐字对照在报告里；三个 `data-*`/`key` 前缀逐字保留；
G2 三行点名 `app.js:6759/6725–6726/6729`；G3 双向判别各有测试、`'initial'` 兜底照抄、无 409 字面；
G5 钉住 PATCH=400 / DELETE(缺 confirm)=400 / DELETE(有 confirm+未知)=404，并**明确否定**了不存在的 GET-by-id；
G8 无前端排序、顺序断言不走 `localeCompare`；G9 无新增键、三级回退链各有钉回退形态的测试；
`relation-types` 保持发出且注释写明后端不接 `project_id`；POST/PATCH 与 `focusStoryRelationshipCreator`
三条越界项进台账；`typecheck` 0 / `npm test` 44-0 / `--check` 260；一个自洽提交。

---

---

## Task 8：正典边界 / 确定性检查 / 故事控制 / 历史（5709–5779，36 条）

### Task 8：正典边界 / 确定性检查 / 故事控制 / 历史（`index.html:5709–5779`，36 条）

**Files**
- 新建：`frontend/src/domain/story-commits.ts` + `.test.ts`；
  `frontend/src/features/story/` 下 `StoryCanonBoundary.tsx`、`StoryDeterministicChecks.tsx`、
  `StoryControlSection.tsx`、`StoryHistoryDisclosure.tsx` 与同名四个 `.test.tsx`
- 修改：`frontend/src/domain/story-labels.ts`（追加 `storyDiagnosticSeverityLabel`，见步骤 4）、
  `frontend/src/features/story/hooks.ts`、`mutations.ts`（Task 5–7 已建则**追加**，不另起同义文件）
- 不新建：toast 组件（计划 2 已裁定「完整 toast 体系属计划 4」，`features/workspace/FilePanel.tsx:474`）、
  第二份 commits/diagnostics 数据源、`StoryResource` 的新成员

**Interfaces consumed**
- Task 1：`src/services/story-service.ts` 的 `createStoryService(api)`（本 Task 用
  `listDiagnostics`、`listCommits`、`createCommit`、`restoreCommit`、`getCommitDiff`；不碰 `deliveries*`）、
  `storyQueries(projectId, service)`、`src/state/query-keys.ts` 的 `storyKeys`（十个具名 key + `all` 前缀）
  与 `StoryResource`（**10 个成员，不得加第 11 个**）、`src/state/story-store.ts` 的
  `storyCommitMessage` / `storyHistoryOpen` / `storyWorkspaceActiveSection`、
  `src/app/query-client.ts` 的 `createQueryClient()`（`retry:false`、`refetchOnWindowFocus:false`、
  `refetchOnMount:false`、`staleTime:30_000`）。
  ⚠️ **这四个文件正由别的 lane 在写**（本分片复核期间 `story-service.ts` 的行号已经漂过一次）→
  **不引用它的行号**，实现时按符号名解析：
  `grep -n "^export \|^    [a-zA-Z]*:" frontend/src/services/story-service.ts frontend/src/state/query-keys.ts`。
  ⚠️ 主文件 Task 1 写的 `src/services/query-client.ts` **实际路径是 `src/app/query-client.ts`**
  （本分片实跑 `grep -rn "new QueryClient" frontend/src`）。
- Task 2：`domain/story-proposals.ts` 的 `mergeStoryProposals`、`domain/story-labels.ts`、
  `domain/story-scroll-spy.ts`（`BC-0125` 的归并规则）。
- 计划 2：`i18n` 的 `t()`（缺 key → 回退英文 → 回退 key 本身；`src/i18n/index.ts:30` 与旧版
  `app.js:7288–7297` 同形）、`ui-store` 的 `panelError` + `setPanelError`（`state/ui-store.ts:414`）。

**前置阅读**：设计 §2.2、§2.4、§4.1、§8 第 4 条；`app.js:2545–2555`、`:6220–6294`（诊断刷新 /
建 commit / restore / `storyCommitDiffSummary` / diff 五个函数连着）、`:1487–1497`、
`:2557–2600`；`backend/main.py:2729–2794`；`backend/story_state.py:2431–2467`、`:2863–2899`、
`:2925–2947`、`:3038–3045`。

**Steps**

1. 复核区间条数与依赖落地（两条只读命令都要跑）：
   ```bash
   git log --oneline -3 && git status --porcelain
   node -e 'const r=require("fs").readFileSync("docs/implementation/behavior-inventory.md","utf8").split("\n").map(l=>l.split("|").map(s=>s.replace(/`/g,"").trim())).filter(c=>c[1]&&c[1].startsWith("BI-")).map(c=>({l:+c[4],n:+c[5],s:c[6]}));
   for(const [a,b,n] of [[5709,5722,"正典边界"],[5723,5740,"确定性检查"],[5741,5752,"故事控制"],[5753,5779,"历史"]]){
     console.log(n,r.filter(v=>v.l>=a&&v.l<=b&&v.s==="plan-3a-story-state").length,"条");}'
   ```
   期望末四行：**7 / 8 / 6 / 15**（合计 36，与设计 §1.1 逐段相符；本分片实跑即此）。
   Task 1/2 的文件若还不存在 → **停下报告**，不在自己这一跳里补做别人的 Task。
2. 先写 `story-commits.test.ts` 跑红，把 `storyCommitDiffSummary`（`app.js:6271–6283`）的六条语义
   逐条钉住：① 只读 `entities`/`relationships`/`proposals` **三段**，标签分别是
   `settings`/`relationships`/`proposals`（`entities` 段被旧版标成 `settings`，原样事实，照抄）；
   ② 每段计数 = `added+removed+changed`；③ 零计数段被丢掉；④ 段间 `' · '`；
   ⑤ 全空 → `t('story.no_state_changes')`；⑥ `diff` 为 `null`/缺段不抛（源码 `diff?.[key] || {}`）。
   ```bash
   npm --prefix frontend run test:unit:app -- src/domain/story-commits.test.ts
   ```
   期望：**红**，报「解析不到 `@app/domain/story-commits`」而不是断言失败
   （命令形态本分片实测：`… -- src/services/project-service.test.ts` → `Tests 8 passed (8)`）。
   再写实现让六条转绿。⚠️ 登记一条**同形缺陷**：后端 diff 有 9+ 段
   （`story_state.py:2951–2981`，另有 `chapters`/`chapter_revisions`/`facts`/`threads`/`audits`/`findings`），
   旧版摘要**看不见**章节与事实的变化 → 按设计 §4.3 与旧版同形 + 进台账，不顺手修。
3. `StoryCanonBoundary.tsx`（7 条）：
   - DOM：`<section id="story-canon-boundary" class="story-overview-secondary …"
     data-surface="story-overview-secondary">`（`index.html:5709`）。legacy 侧已有冻结断言按这个
     id 查「打开 Agent」与「查看 Story Commit」两个词（`browser-tests/storyide-rebuild.spec.mjs:850-851`）。
   - 计数 = `mergeStoryProposals(pending, accepted).length`（`app.js:2587`），**不是**只数 pending。
     `committed` 是独立状态（`story_state.py:45`）、两条 query 都取不到 → 接受一条 proposal 后计数**减一**。
     三个状态各一条数据的单测。
   - 两个按钮（`index.html:5717/5718`）：`openAgentPanel()` 的面板属计划 5 → **渲染 + 点击给显式
     反馈**（`panelError` + `role="alert"`，设计 §1.4），**不得发出** `app.js:3678–3700` 那串
     agent 会话/model-settings/memory 请求；另一条 = `storyHistoryOpen = true` +
     `scrollStoryWorkspaceTo('story-story-control')`（`app.js:1487–1497`）→ 断言
     `storyWorkspaceActiveSection` 落成 `'story-canon-boundary'` 而**非** `'story-story-control'`
     （`BC-0125` 第二半，本 Task 亲手触发一次）。
   - 呈现口径：本 Task 旧版有 6 处 `toast()`（`checkpoint_created`、`checkpoint_restored`、
     `checks_passed`、`checks_need_attention`、两条 `error_*`）→ 新版**不建 toast 组件**，一律就近内联
     （成功 `role="status"`、失败 `role="alert"`，先例 `FilePanel.tsx:406-420/553`），
     并把「旧版 toast 无对应物」写进报告的偏离节。
4. `StoryDeterministicChecks.tsx`（8 条）：
   - 唯一数据源 `storyKeys.diagnostics`；空态 `role="status"` + `t('story.no_findings')`；
     列表 key 逐字照抄 `'workspace-diagnostic-' + code + '-' + (relationship_id || '')`（`:5732`）。
   - 标签：`storyDiagnosticLabel`（`app.js:2356–2359`，缺 key 显示 code 本身）与
     `storyDiagnosticSeverityLabel`（`app.js:2361–2365`）。⚠️ 后者**不在设计 §4.1 的搬运清单里**，
     但 `index.html:5735`（`BI-1015`）要用 → 本 Task 追加进 `domain/story-labels.ts`，并进
     报告的「执行期更正候选」（是 §4.1 清单不完整，不是本切片的发明）。
     五个诊断码与三种 severity 以 `story_state.py:2440–2465` 为准；`insufficient_evidence` 带
     `message`（`:2454`），旧版有 `storyDiagnosticMessage`（`app.js:2367–2372`）但工作区模板**没用它**
     → 不搬、登记。
   - 「运行检查」（`:5726`）→ `refreshStoryDiagnostics()`（`app.js:6220–6234`）**不调**
     `loadStoryState()` → 失效集合 = 仅 diagnostics。判别性单测（G2 的可证伪形式）：点一次只发
     1 条 `GET /api/story/diagnostics?project_id=p1`，其余九条 key 的 `isFetching` 全程 false。
     两个 toast 分支照抄（非空 `checks_need_attention` 带 `count` / 空 `checks_passed`）。
   - 后端事实写进注释、别写成待办：诊断**每次现算**、**无持久化、无 resolve/忽略端点**。
     本分片实跑 `grep -rn "diagnostic" backend/main.py backend/story_state.py` → `main.py` 只有
     `:2729/:2730/:2732` 三行、`story_state.py` 只有 9 行且全在 `list_diagnostics`（2431–2467）体内。
     因此新代码**不得**出现「忽略这条检查」的任何本地持久化（localStorage 也不许）。
5. `StoryControlSection.tsx`（6 条）+ `StoryHistoryDisclosure.tsx`（15 条）：
   - 建 commit（`:5749` 表单 → `app.js:6236–6255`）：消息 `trim()` 为空 → **不发请求**，只置
     `storyError = t('story.required_commit_message')`；成功 → `POST commits`（body
     `{message, author:'author'}`）→ **本地前插**（`app.js:6247`）→ **零重取**（它**不在**
     `loadStoryState()` 的 9 个调用点 `1019/2734/5628/5825/6263/6345/6548/6759/11929` 里）。
     落地用 `queryClient.setQueryData(storyKeys.commits(pid), …)`，**不要 invalidate**。
     判别单测：请求序列 = 恰好 1 条 POST、GET 数 0。
   - 历史（`:5753`，`BI-2014`）：`<details id="story-history-disclosure">` 受控 `open` ↔ 原生
     `toggle` 双向；`<summary>` 里两个 `<span>`（文案 + 计数）。legacy 侧冻结断言
     `ui-repair.spec.mjs:556` 读这个 id（不碰 `index.html` 就不会红）。
   - 比对（`:5769`）→ `diffStoryCommit`（`app.js:6285–6294`）：1 条
     `GET /api/story/commits/{encodeURIComponent(id)}/diff?project_id=…`，结果进**组件局部态**
     （旧版是字段 `storyCommitDiff`），不建 key、不进 cache；展开条件逐字
     `storyCommitDiff && storyCommitDiff.base_commit_id === commit.id`（`:5773`）。
   - 恢复（`:5770`）→ `restoreStoryCommit`（`app.js:6257–6269`）：`POST commits/{id}/restore`
     body `{}` → **`await loadStoryState()`（`:6263`）** → 整组 10 条 GET。失效按十个**具名 key**
     逐个来，**别用 `storyKeys.all(pid)` 前缀**（前缀会把未来任何 `['story',pid,*]` 卷进来，
     Task 9 的 deliveries 就靠这条界线保命）。判别单测：1 条 POST + **恰好** 10 条 GET，
     且不含 `/api/story/deliveries`。**不加确认门**（设计 §8 第 4 条；`main.py:2782–2794` 不要求
     `confirm`，`story_state.py:3038–3045` 只校验存在性与跨项目），文案/`aria-label` 两侧同源。
     恢复使列表 **+2**（`story_state.py:3050` 前置检查点 + `:3307` 恢复后检查点）且
     `storyCommitDiff` 被清空（`app.js:2591`）→ 两条都断言。列表 `x-for` 的 key 用 `commit.id`（`:5762`）。
6. 错误码**按路由**分别钉（G5，五条新增单测，注入 `fetchImpl` 返回对应状态）：
   | 请求 | 状态 | detail | 出处 |
   | --- | --- | --- | --- |
   | `GET commits/{未知}` | **404** | `commit not found` | `main.py:2771–2777`（手写 `HTTPException`） |
   | `GET commits/{未知}/diff` | **400** | `base commit not found` | `story_state.py:2932–2934` → `main.py:1088–1090` |
   | `POST commits/{未知}/restore` | **400** | `commit not found` | `story_state.py:3039–3041` |
   | diff / restore 跨项目 | **400** | `commit belongs to another project` | `story_state.py:2936–2937`、`:3044–3045` |
   | `POST commits` 空 message | **400** | `_required_text` 文案 | `story_state.py:2864` |
   最后一条旧版在**本地**就拦了（`app.js:6237–6241`）→ 新版两条路径都要成立（本地拦 + 真收到 400 时按
   detail 呈现）。**本 Task 不得出现 409 字面**（G3）。给 Task 9 留一句：故事域恒 400，但**叙事/交付域
   确实会 409**（`main.py:1104–1109`：`code ∈ {card_stale, stale_result, revision_conflict}`）且 detail
   是**对象** `{code,message}` → 走 `story-service.ts` 的 `detail.message` 分支；这不是写 409 分支的
   许可证，旧版对状态码**完全不分支**（`app.js:2422–2424`），照抄。
7. 写 G2 证据表（进 `.superpowers/sdd/task-8-report.md`，不入库）：四个动作逐行给
   「动作 → 旧版 file:line → 是否 `loadStoryState()` 调用点 → 失效集合」。本 Task 答案是
   **3 否 + 1 是**：`refreshStoryDiagnostics:6220` 否、`createStoryCommit:6236` 否、
   `diffStoryCommit:6285` 否、`restoreStoryCommit:6257→:6263` **是，整组 10 条**。
   这张表就是 Task 9 用例 9/10/11/12 的期望序列来源，错一位是一条 onlyInNext。
8. 门禁（G8 四档；`for` 循环本分片实跑过，四档结果一致）：
   ```bash
   for L in "unset" "C.UTF-8" "C" "zh_CN.UTF-8"; do echo "=== $L ==="
     if [ "$L" = "unset" ]; then env -u LANG -u LC_ALL npm --prefix frontend run gate:app:fonts-free 2>&1 | tail -3
     else LANG="$L" LC_ALL="$L" npm --prefix frontend run gate:app:fonts-free 2>&1 | tail -3; fi
   done
   npm --prefix frontend test
   node frontend/scripts/extract-alpine-inventory.mjs --check
   ```
   期望：四档退出码 0；`npm test` → `# tests 44 / # pass 44 / # fail 0`（实跑原文）；
   `--check` → `切片表自检通过：2187 条 / 2255 次出现；SLICE_MAP 的 23 个区间项与 6 个切片合计
   全部等于 expected；未归属 12 条且 BI- 列表逐字相同`（实跑原文）。
   ⚠️ 计划 2 §3 抄的是「22 个区间项与 5 个切片」，那是 2026-09-20 重切**前**的文案，现在是 **23 / 6**，
   别当成回归。G10：`slice-map.mjs` 一个字节不许改。`gate:app`（含 `build:app`）留到 quiet 时跑一次，
   报告里写明与哪条 lane 串行、什么时候跑的。
   新断言**不得用中文串当排序键**：commit 列表与诊断列表都按**响应数组原序**渲染、不排序；
   非排不可时键必须是 `commit.id` / `diagnostic.code` 这类 ASCII 字段。
9. 冻结核对 + 提交（一个 Task 一个提交）：
   ```bash
   git status --short
   git log 27044e9..HEAD --oneline -- frontend/app.js frontend/index.html frontend/react/ \
     frontend/editor-document.js frontend/story-language-service.js
   ```
   期望第二条**空输出**（`27044e9` 取 constraints 的基线；设计 §7 第 9 条写 `c5d4364`，是它前一天的
   重切提交——两份文档差一个提交，本分片按 constraints 走并登记这条不一致）。
   ```bash
   git add frontend/src/domain/story-commits.ts frontend/src/domain/story-commits.test.ts \
     frontend/src/domain/story-labels.ts \
     frontend/src/features/story/StoryCanonBoundary.tsx frontend/src/features/story/StoryCanonBoundary.test.tsx \
     frontend/src/features/story/StoryDeterministicChecks.tsx frontend/src/features/story/StoryDeterministicChecks.test.tsx \
     frontend/src/features/story/StoryControlSection.tsx frontend/src/features/story/StoryControlSection.test.tsx \
     frontend/src/features/story/StoryHistoryDisclosure.tsx frontend/src/features/story/StoryHistoryDisclosure.test.tsx \
     frontend/src/features/story/hooks.ts frontend/src/features/story/mutations.ts
   git commit -m "feat(story): 正典边界/确定性检查/故事控制/历史四段（诊断现算、提交本地前插、恢复整组重取）"
   ```

**完成判据**：36 条逐条有对照（步骤 1 复算过）；`storyCommitDiffSummary` 六项语义有单测且「只看 3 段」
已登记；刷新诊断 = 1 GET、建 commit = 1 POST 零 GET、restore = 1 POST + **恰好** 10 GET（三条判别测试
各贴一次红→绿输出）；点「查看 Story Commit」后 `storyWorkspaceActiveSection === 'story-canon-boundary'`；
五条错误码按路由钉住、无 409 字面、restore 无确认门；未新增 locale key（本 Task 用到的 41 个键
本分片实测在 `zh-CN` 与 `en-US` 里都存在，`node` 逐键比对：只有 `story.chapter_revision_conflict`
是 `en-US` 缺的，而它属 Task 5）；四档 locale 全 0；`npm test` 44/0；`--check` 数字逐字未变；一个自洽提交。

---

---

## Task 9：交付段（5780–5845，35 条）+ oracle spec + 台账与收口

### Task 9：交付段（`index.html:5780–5845`，35 条）+ oracle spec + G6 缩短 + 台账与收口

**Files**
- 新建：`frontend/src/features/story/StoryDelivery.tsx` + `.test.tsx`、
  `frontend/browser-tests/oracle-story.spec.mjs`、`docs/implementation/react-rewrite-plan-3a.md`
- 修改：`frontend/browser-tests/oracle-workspace.spec.mjs`（**只缩短** `notYetMigrated` + 加一条
  长度哨兵用例，步骤 8）、`frontend/src/features/story/hooks.ts`、`mutations.ts`、
  `docs/implementation/behavior-coverage.md`、`docs/implementation/behavior-contracts.md`
- 不改：`frontend/playwright.config.mjs`、`frontend/browser-tests/helpers/request-trace.mjs`、
  `frontend/scripts/slice-map.mjs`、`frontend/src/state/query-keys.ts` 的 `StoryResource`

**Interfaces consumed**：Task 1 的三个交付方法（`story-service.ts` 里的 `listDeliveries`、
`previewDelivery`、`createDelivery`，按符号解析、别引用行号——该文件在写）、十条 `storyQueries`
+ 十个具名 `storyKeys`；Task 3 的
`StoryWorkspace` 与 header 入口 `#story-workspace-delivery`（`index.html:5395` → `app.js:4604`）；
Task 8 的 G2 表；`helpers/request-trace.mjs` 的六个导出（`recordRequestTrace`、`waitForNetworkQuiet`、
`normalizeProjectId`、`dropUnmigratedLegacyRequests`、`collapseStrictModeDuplicates`、
`diffTracesOrdered`）与 `playwright.config.mjs` 导出的 `LEGACY_BASE_URL` / `NEXT_BASE_URL`。

**前置阅读**：设计 §3、§5.2、§7、§10 第 4 条；`app.js:4604–4653`（交付段全部四个函数）、
`:2402–2437`；`oracle-workspace.spec.mjs` 的 `bothSides:651–716`、`beforeAll:411–461`、
`sideOf:512–632`、`STORY_DOMAIN:233–244` + `PROJECT_TOKENS:219` + `legacyProjectBatch:270–282`、
`QUIET/DRAIN:155–177`、具名缺口先例 `:728–741`；计划 2 收口 §5/§6/§9。

**Steps**

1. 先把三条请求钉死（**一条不多**；旧版 `project_id` 永远拼在**最后**，`app.js:2408–2410`；
   比对含查询串且**不做归一**）：
   | 动作 | 旧版 | 逐字序列 |
   | --- | --- | --- |
   | 进入视图·预览 | `app.js:4630` | `GET /api/story/deliveries/preview?format=<encodeURIComponent(fmt)>&project_id=<pid>` |
   | 进入视图·列表 | `app.js:4621` | `GET /api/story/deliveries?limit=20&project_id=<pid>` |
   | 创建 | `app.js:4642–4645` | `POST /api/story/deliveries?project_id=<pid>`，body `{format,title}` |
   `openStoryDelivery()`（`app.js:4604–4617`）= 6 个视图态赋值 + `deliveryTitle = storyProject.name`
   + `Promise.all([preview, list])` → 进入视图**恰好 2 条 GET，preview 在前**（`Promise.all`
   的参数求值顺序即发出顺序）。返回按钮（`:5788`）纯视图态、零请求。
   ⚠️ 后端有 **6 条** delivery 路由而不是任务表/设计 §10 说的 5 条。本分片实跑
   `grep -n 'api_router\.\(get\|post\|patch\|delete\)("/story/deliver' backend/main.py` →
   `2106`(GET preview)、`2114`(POST preview)、`2122`(POST)、`2134`(GET list)、`2142`(GET `{id}`)、
   **`2150`(GET `{id}/download`)**。多出的 `:2150` 正是旧版那个 `<a :href target="_blank">`
   （`index.html:5837`）指向的路由——它是**超链接不是 fetch**，不进 trace，也不许新版转成 fetch。
   结论不变（只搬三条），行号清单要按实测更正并进「执行期更正候选」。
   另外三条（`POST preview`、`GET {id}`、`GET {id}/download`）旧版一个 fetch 都不发 → 新版发一条
   就是一条 onlyInNext（设计 §10 第 4 条）。
2. `StoryDelivery.tsx`（35 条）：`format`/`title`/`preview`/`error`/`busy` 全用组件局部 state
   （设计 §4.2 消掉 `storyWorkflow` 大对象）。**`deliveries` 不进 query cache**——旧版只在进入视图时
   手动取一次（`app.js:4621`）、POST 成功后**本地前插**（`app.js:4646`）、全程不重取；
   因此**不得**把 `deliveries` 加进 `StoryResource`（加了就落进 `storyKeys.all` 前缀，Task 8 的
   restore 会多发第 11 条 GET）。三条呈现细节：`:disabled="busy || preview?.status !== 'ready'"`
   （`:5806`；后端 ready 判据 = `story_narrative.py:1333–1341`：无章节 / 有未完成章节 / 缺正文 → blocked）；
   `storyWorkflow.error` 的 `role="alert"`（`:5791`）；issues `role="alert"` +
   `issue.code + ' · ' + issue.note_path`（`:5813–5816`）；下载行是 `<a>`，href 逐字含**两次**
   `encodeURIComponent`（`:5837`）。单测：进入 = 2 条 GET 且顺序正确；创建 = 1 条 POST 且 GET 数 0；
   blocked 时按钮禁用。
3. G2 表补一行：交付段**没有任何** `loadStoryState()` 调用点（`app.js:4604–4653` 四个函数都不调）
   → 三个动作的失效集合全为**空**（判别测试即步骤 2 的「GET 数为 0」）。
4. 门禁：命令与期望逐字同 Task 8 步骤 8（G8 四档 + `npm test` 44/0 + `--check` 数字未变）。
   新增文件后的单测条数写「未实测，预期 0 failed」，**不要**写死总数。
5. 建 `oracle-story.spec.mjs` 骨架，结构照抄 `oracle-workspace.spec.mjs`：`test.describe.serial`
   + `configure({timeout: 90_000})` + `beforeAll` 里两个 `browser.newContext({baseURL, locale:'zh-CN'})`
   + `addInitScript`（写 `storyProjectId` 等，理由 `:420–430`）+
   `legacyContext.route("**/agent-react.js*", r => r.abort())`（G11）+ `afterAll` 关两个 context
   + 同名 `bothSides(action, gaps, …)` 汇合函数（`trace.length > 0` 两条、清单命中断言、
   `collapseStrictModeDuplicates` 的 `collapsed` 计数断言、`diffTracesOrdered` 的 `onlyIn*` 断言
   一条都不许少）。`QUIET = {idleMs:1_200}` / `DRAIN = {idleMs:2_200}` **照抄不改**（理由 `:155–177`）。
   种子（全走 `request.post`，在录制窗口之外）：两侧各建自己的故事项目
   （`oracle-story-legacy-<ts>` / `-next-<ts>`，只靠唯一的 `normalizeProjectId` 归一）+
   **一个两侧共用**的 CAS 目标项目（论证同 `:53–62`：冲突用例要两个上下文对同一项目先后写，
   共用是不新增归一化的唯一写法）；`POST /api/story/chapters?project_id=…` body
   `{note_path,title,content,status:"completed"}`（形状抄 `storyide-rebuild.spec.mjs:865-868`，
   它能让交付预览变 `ready`）；`POST …/entities` `{kind:"character",name:"oracle 角色"}`；
   `POST …/proposals` `{kind:"entity_update",source_revision:"oracle",payload:{action:"update",
   entity_id,changes:{summary:"灯塔守望者"},expected_updated_at}}`（形状抄**已跑绿的后端夹具**
   `tests/test_review_backup.py:233-244`）。**不得**新增归一化规则。
6. ⚠️ **结构性障碍：先做判别实验再写用例。** `trace` 只记 `method + pathname + search`，
   **不记 body、不记状态码**（`request-trace.mjs:40–57`，注释 `:69`），而 `ent_*` / `cm*` /
   `proposal_*` 是**服务端生成**的（`story_state.py:1859–1860` `_new_id = f"{prefix}_{uuid4().hex}"`，
   `create_entity` 在 `:1908` 调用；本分片复核 `create_entity`/`create_chapter`/`create_commit`/
   `create_proposal` 四个签名，**没有任何**接受客户端指定 id 的路由）→ 两侧 path 字面量必然不同。
   所以设计 §5.2 的用例 3/4/5/6/7/8/10/11 **不能**直接对两条裸 trace 跑 `diffTracesOrdered`
   （会成对报红），而唯一「修绿」的办法是加 id 归一化 = **停止条件**。本分片的处置（写进 spec 注释）：
   ① 含 id 的用例两侧各自断言「实际 trace 逐位等于**本侧具名期望序列**」，期望序列由
   **同一个模板数组**（含 `<ID>` 占位）分别代入本侧已知 id 得到；② 模板字面量在两次调用间**共享同一份**，
   「两侧同形」= 两次 `toEqual` 同时成立；③ 仍断言两侧 `trace.length > 0`；
   ④ 裸 `diffTracesOrdered` 只用在下标不含服务端 id 的用例（1/2/9/12/13）。
   状态码与 detail 用 spec 内部自建的 `page.on('response')` 采集器读（`status()` + `json().detail`），
   **只断言、不写回 trace** → 不是归一化规则。**不改 `request-trace.mjs`。**
   若控制器不接受 ①②：按 constraints 最后一条**上报并停在这一步**。
7. 写 14 条用例（编号对设计 §5.2，每条具名 + 两侧汇合 + `trace.length > 0`；定位符优先复用
   `sideOf()` 已验证的按侧分支写法）：
   1. **打开已有故事项目**：动作 = 项目下拉切走再切回（同 `oracle-workspace.spec.mjs:744`）。
      两侧 story 10 条**逐位**同序（`app.js:2565–2576` 字面顺序 project, chapters, entities,
      relation-types, relationships, proposals?status=pending, proposals?status=accepted,
      diagnostics, commits, rules），其后紧跟 `refreshProjectWorkspace` 那一批。
      ⚠️ **前置条件**：旧版在 **`init()`（`app.js:983`）无条件**发这 10 条（`:1017–1020`），
      与故事工作区是否打开**无关**。若新版把十条 query 挂在「只有打开工作区才挂载」的组件里，
      缩短清单之后这条会成片报 onlyInLegacy → 修法是把 query 挂载点提到 `AppShell` 层
      （**Task 3/4 的文件**），**不是**把 10 条塞回清单。红了就报，别绕。
   2. **新建章节**：`POST /api/story/chapters?project_id=…` 之后**零重取**
      （`createStoryChapter` `app.js:5765` 不是九个调用点之一）；若 Task 5 实现了重取而旧版没有，
      那是 Task 5 的偏离，报出来。
   3. **改章节**：⚠️ 本分片实测：3A 的物理区间内**没有**改标题/改状态的 UI
      （`index.html:5498–5644` 的 handler 只有 `createStoryChapter`/`openStoryChapter`/
      `refreshStorySemantics`/refactor 预览与应用）；带 `expected_revision_id` 的章节写只有
      `syncCurrentStoryChapter`（`app.js:5852–5875`，PATCH `content`），入口在**编辑器**（计划 6）。
      → 本条做不成 3A 两侧用例，按 `oracle-workspace.spec.mjs:728–741` 的先例登记**具名缺口**
      （归属计划 6），CAS 覆盖改由用例 4 承担。
   4. **实体改名**：PATCH `entities/{id}`，body 含 `expected_updated_at`（`app.js:6498–6507`），
      **1 条请求、零重取**（`:6509` 是本地替换）。
   5. **删实体**：DELETE `entities/{id}`，body `{confirm:true, expected_updated_at}`
      （`app.js:6540–6546`）→ `loadStoryState()`（`:6548`）**+ `refreshStoryAuthorDocuments()`**
      （`:6549` → `app.js:2624–2633` = `loadNotes`(`:7442` 的 `GET /api/notes?project_id=…`)
      + `loadStoryRules`(`:2608` 的 `GET /api/story/rules?project_id=…`)）→ 期望**恰好 13 条**
      （1 DELETE + 10 + notes + 第二条 rules；`_storyGetInFlight` 只在并发时去重，这里两段是串行）。
   6. **建关系 / 删关系**：POST / DELETE `relationships/{id}`；删除同样带整组重取 +
      author documents（`app.js:6758–6760`）。
   7. **接受 proposal**：`PATCH /api/story/proposals/{id}?project_id=…` body `{status:"accepted"}`。
      只有那 12 个 `direct_*` kind 才真落 canon——本分片复核的精确行号：路由 `main.py:2817–2846`，
      kind 集合 **`:2828–2833`**、`committed` 短路 `:2834–2835`、`commit_agent_proposal` 派发
      **`:2836–2840`**（设计写的 2828–2840 覆盖这两段）。落库断言用 `request.get` 读回实体 summary
      与新 commit 的 `author:"agent-authorized"`（`story_review.py:1053–1056`）；
      该 proposal 变 `committed`（`story_state.py:45`）→ 从两条 query 同时消失 → 正典边界计数减一。
   8. **驳回 proposal**：同 PATCH、`{status:"rejected"}`；断言实体**没变**、**没有**新 commit。
   9. **建 commit**：`POST /api/story/commits?project_id=…` 之后**零重取**（Task 8 步骤 5/7）。
      ⚠️ `create_commit` 每次 `_new_id` 新建一行、**没有** `idempotency_key` 形参
      （`story_state.py:2863–2899`；对比 `story_review.py:1074/1080` 才要求它）→ **非幂等**，
      双击 = 两个 commit，而旧版前端**没有 busy 门**（`app.js:6236–6255`）。新版**允许**按
      react-query 惯例加 `isPending` 禁用，但那是一条**显式偏离**：进 §7 偏离清单 + 台账，
      理由「只在旧版本就无防护的双击路径上不同；oracle 用例只点一次，不产生差异」。
   10. **看 diff**：`GET commits/{id}/diff?project_id=…`，1 条、零重取。
   11. **restore**：`POST commits/{id}/restore?project_id=…`（body `{}`，两侧都**不带 confirm**）
       → 整组 10 条 GET。**顺序上必须排在 7/8 之后**：`restore_commit` 会
       `DELETE FROM facts/relationships/threads/chapter_revisions/chapters/entities/proposals`
       （`story_state.py:3065–3071`）再按快照重建，放前面会吃掉后面几条用例的数据。
   12. **刷新诊断**：`GET /api/story/diagnostics?project_id=…` **恰好 1 条**。
   13. **预览 + 创建交付**：进入视图 2 条 GET（preview 在前）、创建 1 条 POST、**零重取**。
       **不点下载 `<a>`**（`target="_blank"` 开新页面，`recordRequestTrace` 挂在**这一个** Page 上会漏录），
       改断言 `href` 属性逐字含编码后的 id 与 `project_id=`。
   14. **冲突用例**（按用例 3 的结论改由**实体** CAS 承载）：两个 context 对**共用目标项目**里
       同一个实体先后 PATCH，后一次带**过期** `expected_updated_at` → `story_state.py:2026–2029`
       抛 `revision conflict: expected …, current …` → `main.py:1088–1090` → **400**。
       四条断言：两侧状态码都是 **400**（不是 409、不是 200）；两侧 `detail` 的子串
       `revision conflict` **逐字相同**（带 id 的部分用 `toContain`）；新版**只发一次** PATCH
       （请求计数 = 1，`retry:false` 且 mutation 不重试 → 无静默重试）；新版给的是可恢复状态
       （重载 + 提示）而**不是**静默覆盖。源码依据两处、别混成一条：旧版 `saveStoryEntity` 失败分支
       只有 `storyError + toast`（`app.js:6520–6522`），真做 `revision conflict` 判定的是
       `syncCurrentStoryChapter`（`:5867–5868`，Task 5 的 `BC-0123`）。
8. **G6 缩短清单**（顺序敏感）：
   - 缩短**之前**先跑一次并完整留档：
     ```bash
     cd frontend && npx playwright test --config playwright.config.mjs --project=next oracle-workspace \
       > /tmp/oracle-before.log 2>&1; tail -5 /tmp/oracle-before.log
     ```
     期望 13 passed。**⚠️ 本分片实测到的抖动**：`oracle-workspace.spec.mjs:744`（切换项目）
     在本机 13 次单跑里红了 2 次（两次都是最早的运行；之后 6 次 fresh 单跑 + `--repeat-each=6` 全绿）。
     红时的断言文本没留全（当时只 tail 到用例名与 `error-context.md` 路径）→ 这是一条**未定性**抖动，
     正落在缩短所依赖的那条用例上。**处置**：每删一次就跑一次并**完整留存输出**（别只 tail）；
     红就停下报告，把断言原文、`--repeat-each=6` 的复测数、`--reporter=json` 的失败项写进报告。
     **不得**为了变绿改窗口数值、改清单、加 `retries`（G7 + constraints「不加 retries」）。
   - 只删这 20 条：`STORY_DOMAIN` 的 10 个模式 × `{PROJECT}` 与切换目标 id 两个 token
     （`:233–244` + `:219` + `:272`）。做法 = 删 `STORY_DOMAIN` 常量与 `legacyProjectBatch` 里对它的
     展开那一行；`entityPickerFor`、`templates`、`tags`、`shared-notes` **原样保留**（设计 §5.2
     明写这 8 条不属本切片）。逐条关闭判据（进报告，一条不落）：每条 = Task 1 钉住
     「十个 key + 十条 pathname + 两条 proposals 靠查询串分开」的那条单测
     （Task 1 的 `story-service.test.ts` 里那条名为「十条是十条」的用例——该文件在写，
     按用例名 `grep -n "十条是十条"` 解析，不引用行号）+ oracle 用例 1
     里新版发出了同一条 GET 的汇合证据。反例判据：
     `GET /api/story/entities?project_id=…&status=active&limit=50`（picker 把 `project_id` 放最前，
     `story-entity-picker.js:99–103`）**不在关闭之列**——它由冻结文件发出，属计划 3B。
   - **防「悄悄加长/改宽」**：在 `oracle-workspace.spec.mjs` **文件顶层**（`test.describe.serial`
     **之外**，免得白付两个 context 的钱）加一条不开浏览器的小用例：
     ```js
     test("gap 清单哨兵：计划 3A 之后只剩 8 条且逐字为那 8 条", () => {
       expect(notYetMigrated).toHaveLength(8);
       expect(notYetMigrated).toEqual(PROJECT_TOKENS.flatMap((token) => [
         ...entityPickerFor(token),
         withProject("GET /api/templates", token),
         withProject("GET /api/tags", token),
         withProject("GET /api/shared-notes", token),
       ]));
     });
     ```
     数字来源：现清单 **28 = 14 模式 × 2 token**（`:270–282`；计划 2 §5.2 也是 28；设计 §9.1 说的
     「26 条」是**除掉 templates 那 2 条**的另一种口径，两个数字都对，不是矛盾）。28 − 20 = **8**。
   - `bothSides` 里「每条模式至少命中一次」的断言（`:695–700`）**一个字不许动**：剩下 8 条若在切换
     用例里命中 0 次，那是新 bug（例如新版开始多发 `/api/templates` 了），必须报出来而不是顺手再删。
     静态复核（本分片实跑过方向）：
     `grep -rn "api/templates\|api/tags\|api/shared-notes" frontend/src --include=*.ts --include=*.tsx`
     → 命中处必须都带「打开项目时不该发」的注释（`TemplateModal.tsx:28` 已写明），
     且 `templates` 的 `useQuery` 只在模态挂载时建立。
   - 「只在 `next` 下跑」本分片已核实，无需改配置：`playwright.config.mjs:52` 的 legacy `testIgnore`
     含 `**/oracle-*.spec.mjs`，`:68` 的 next `testMatch` 含它 → 新文件自动只在 next 收集。
9. 台账与契约：
   - `behavior-coverage.md`：仿 `## plan-2-workspace`（`:14–42`）加一节
     `## plan-3a-story-state（故事状态与审阅底座）`，列：切片 / 覆盖的 `BI-` 区间与条数
     （**10 个区间、260 条**，数字取设计 §1.1，并用 Task 8 步骤 1 那段 node 复核）/
     覆盖的 `BC-` ID / oracle spec（`oracle-story.spec.mjs` 的 14 条用例名逐条列）/
     其它覆盖来源（本切片新增 vitest 文件与条数）/ 不来自 `index.html` 的行为。
     **未覆盖条目**表要含：三处「渲染但不可达」入口（`:5405`、`:5486`、`:5493`）+ 本 Task 的
     `openAgentPanel`（`:5717`，设计 §1.4 未列，属第四条）、用例 3 的章节 CAS 具名缺口、
     旧版 toast 无对应物、`storyCommitDiffSummary` 只看 3 段、6 个 `zh-CN` 独有故事键
     （设计 §4.3，归属写「旧版同样缺 key，非本切片回归」）。
     末尾汇总表（`:102` 之后）`plan-3a-story-state` 那行状态 实施中 → **已验收**。
   - `behavior-contracts.md`：新增 `## 十、计划 3A 新立的语义契约（Task 9 补）`，**从 `BC-0123` 起**
     （G12；现有最大 `BC-0122` 在 `:420`，一条都不改）。**本切片共立 7 条 = `BC-0123`…`BC-0129`**：
     主文件「本切片要立的新契约」表**五行全搬**（`BC-0123`…`BC-0127`，其中 `BC-0127` 是
     「实体证据字段不影响导入噪音」的**否定契约**，出处 `app.js:6386–6402`、落点 `domain/story-entities.ts`），
     再加两条本分片复核到的：`BC-0128`（交付面**只有三条** fetch 路由被旧版
     使用，后端共 6 条，第四条 `download` 是 `<a href>`；出处 `app.js:4621/4630/4642` +
     `main.py:2106–2150` + `index.html:5837`）、`BC-0129`（`POST /story/commits` **非幂等**、restore
     **不要求 confirm**；出处 `story_state.py:2863–2899`、`:3038–3045`、`main.py:2782–2794`）。
     **编号冲突是这一步原先的错**：本节曾把「交付路由」写成 `BC-0127`、把总数写成 **128（122+6）**，
     漏算了主表第五条 → 与 Task 2 的那条撞号。现为 `BC-0128`/`BC-0129`、总数 **129（122+7）**。
     机器核对（控制器 `71855cf` 之后在 HEAD 实测重做，**原先那条判据本身是错的**）：
     ```bash
     grep -c '^| BC-' docs/implementation/behavior-contracts.md          # 期望 129（122 + 7）
     grep -o '^| BC-[0-9]*' docs/implementation/behavior-contracts.md | sort -u | wc -l   # 期望 129（防撞号）
     ```
     原判据写的是 `grep -c "^| BC-01" …` 期望 128——**两个数都不对**：该模式只匹配 `BC-01xx`，
     在 HEAD 实测是 **23** 而不是 122（`BC-0001`~`BC-0099` 不以 `BC-01` 开头），所以它既验不出总数、
     也验不出撞号；`122 + 6` 又漏了主表第五条。现文件实测 **122 行 / 122 个唯一 ID / 区间 BC-0001–BC-0122**。
10. 收口记录 `docs/implementation/react-rewrite-plan-3a.md`，结构照
    `docs/implementation/react-rewrite-plan-2.md`：§1 产出 / §2 实测数据 / §3 门禁结果 /
    §4 与设计的偏差（4.1 计划内、4.2 实施中新发现）/ §5 oracle 覆盖与未迁移清单 /
    §6 legacy 基线机制实测表 / §7 有意偏离清单 / §8 冻结基线核对 / §9 未决事项（交 3B 与计划 4/5/6/7）。
    §2 与 §3 的数字必须来自**同一棵 HEAD**，并写明谁、什么时候、HEAD 是什么。三项本分片已实测、可直接抄：
    `npm --prefix frontend test` = `# tests 44 / # pass 44 / # fail 0`（构成 6+16+22，逐字不变）；
    `--check` = `2187 条 / 2255 次出现 … 23 个区间项与 6 个切片 … 未归属 12 条`；
    `PYDANTIC_AI_NO_BANNER=1 .venv/bin/python -m pytest -q` = `354 passed, 1 warning in 32.32s`
    （后端零改动）。`check:discipline` 是 `三条硬纪律检查通过（已扫描 100 个文件）`——
    **文件数随新增文件变**，别写成常量。
    §5 要写：14 条用例结果、步骤 6 那个「服务端 id 分歧」的处置结论（被接受/被驳回）、
    清单 **28 → 8** 的逐条关闭判据、步骤 8 记的抖动数据。
    §6 **跑全部 attempt 并如实记录失败的那几次**（计划 2 §6 立了范式：4 attempt / 12 次运行、
    只抄绿的就把机制的价值抄没了）：
    ```bash
    lsof -nP -iTCP:4173 -sTCP:LISTEN   # 必须为空才开跑
    npm --prefix frontend run verify:legacy-baseline
    lsof -nP -iTCP:4173 -sTCP:LISTEN   # 跑完复核，孤儿监听会让下一轮静默复用出假基线
    ```
    未实测（绑端口，必须 quiet 时跑）；每轮之间 `rm -rf .playwright-data`（口径同计划 2 §6 首段）。
    **G7**：**不得**拓宽 `verify-legacy-baseline.mjs:48–63` 的两条已知签名
    （`strict mode violation`+`#note-editor`；`expect.poll` 超时+`agent-harness-rebuild`）；
    出现「可疑」即判定失败，按 attempt 表 + 逐条人工分诊写进 §6，**不许用「环境性」吸收**。
    `ui-repair.spec.mjs:481`（`设置与故事地图导航标记当前位置`）单独 6 次挂 1 次是**真实竞态**
    （计划 2 `:356–361`），而它读的正是设计 §2.7 那片滚动定位/`#story-overview-nav` 表面，
    本切片的 Task 4/8 都动过 → 收口前**必须**复测给数：
    ```bash
    cd frontend && npx playwright test --config playwright.config.mjs --project=legacy \
      ui-repair.spec.mjs -g "设置与故事地图导航标记当前位置" --repeat-each=6
    ```
    `--repeat-each` / `-g` 两个 flag 本分片实测存在（`npx playwright test --help`）；命令未实测（需 4173）。
    **1/6 变 2/6 就是回归**（设计 §10 第 2 条），如实写进 §6 并点名根因，不改判据。
11. 冻结核对 + 提交（Task 9 一个提交；逐路径 add，绝不 `-A`）：
    ```bash
    git status --short
    git log 27044e9..HEAD --oneline -- frontend/app.js frontend/index.html frontend/react/ \
      frontend/editor-document.js frontend/editor-markdown-continue.js \
      frontend/story-language-service.js frontend/story-entity-picker.js
    git diff --name-only HEAD -- frontend/react/ | head
    ```
    期望第二、三条**空输出**；`git status --short` 若同时列出别的 lane 的文件，只 add 下面这些路径：
    ```bash
    git add frontend/src/features/story/StoryDelivery.tsx \
      frontend/src/features/story/StoryDelivery.test.tsx \
      frontend/src/features/story/hooks.ts frontend/src/features/story/mutations.ts \
      frontend/browser-tests/oracle-story.spec.mjs frontend/browser-tests/oracle-workspace.spec.mjs \
      docs/implementation/behavior-coverage.md docs/implementation/behavior-contracts.md \
      docs/implementation/react-rewrite-plan-3a.md
    git commit -m "test(story)+docs: 交付段与 oracle-story 十四条用例，未迁移清单缩短 20 条并落 3A 收口记录"
    ```
    `.superpowers/sdd/` 永不入库；`task-9-report.md`（G2 表、步骤 6 的判别实验输出、逐删日志、
    `ui-repair` 复测数）留在 sdd 目录。

**完成判据**：交付段 35 条逐条有对照、三条 fetch 之外**零多发**、`deliveries` 不进
`['story',pid,*]`；`oracle-story.spec.mjs` 14 条用例具名落地、每条两侧 `trace.length > 0`、
比对含查询串、**未新增归一化规则**（`request-trace.mjs` 一个字节未改）；用例 3/14 的替代方案作为
**具名缺口**进台账；清单 **28 → 8**、逐条有关闭判据、哨兵用例断言的是**逐字列表**而不只是长度、
「每条至少命中一次」的旧断言原样保留；两条 oracle spec 在同一棵 HEAD 上跑过并留存完整输出（含任何一次
红的原文）；`verify:legacy-baseline` 全部 attempt 进 §6、签名表未拓宽、`ui-repair.spec.mjs:481` 有复测
数字；`npm test` 44/0、未新增 `frontend/scripts/*.test.mjs`、`slice-map.mjs` 未改、2187/2255/未归属 12
逐字不变、未动 `frontend/react/`；台账一节 + 汇总行状态 + `BC-0123`…`BC-0129` 七条
（`grep -c '^| BC-'` = **129**、`sort -u` 后仍 **129**；判据形态见步骤 9 的机检块——
原先写的 `grep -c "^| BC-01" = 128` 两头都错）；收口记录九节齐全、四档 locale 数字来自同一棵 HEAD；冻结核对空输出；一个自洽提交。

---

---

## 执行期更正

（实施中若发现本文与设计、或设计与代码不一致，按日期追加到此节，写明是谁发现的、file:line、
以及哪一条被改成了什么。不许只在任务报告里说而不回填本文。）

### 2026-09-20 · 控制器自查本文与派发词（Task 5 派发前，`7f75bdb` 起，P7/P8 随 `6383b3b` 回填）

P1–P6 的根因统一：**设计改判之后没有回头扫本文**；P7/P8 的根因是**派发词里的数字与前提没有当场实测**。
前两条会直接产出回归。

| # | 发现 | 更正了哪一条 |
| --- | --- | --- |
| P1 | Task 5 步骤 4 末条仍要求「按 `BC-0123` 冲突后 invalidate 全 10 条 + 在报告里登记『新版多发 10 条 GET』的偏离」，**前提在设计更正第 15 条就作废了**（旧版 `app.js:5862–5876` 的 catch 只 `storyError` + 条件 toast + 原样 `throw`）。同一节第一条判据又写着「正向 PATCH 的 `invalidateQueries` 次数为 0」→ **本文自相矛盾**，实现者读到哪条都可能；照旧那条做会被 oracle 判成「新版发出旧版没有的请求」，且会被误报成「计划要求的偏离」 | Task 5 步骤 4 末条改为：冲突分支**不得** invalidate，也不再登记该偏离 |
| P2 | Task 5 步骤 **0.4** 写着「三种口径由控制器裁定，实现者不得自选」，**但裁定没在本文出现**（裁定 = 设计更正第 18 条：不渲染语义面板，40 条登记未覆盖归计划 6）→ lane 会把它当未决阻塞重复上报 | 0.4 下补「裁定已下」引用块，并写明 (a)(b) 为何否掉、本 Task 对照表因此是 `32 + 40 = 72` |
| P3 | **契约撞号**：主表第五条 `BC-0127` 是「实体证据不影响导入噪音」的否定契约（出处 `app.js:6386–6402`），Task 9 步骤 9 又把「交付面只有三条 fetch 路由」也编号成 `BC-0127`——因为那一步把主表数成四条（`BC-0123`…`BC-0126`）。连带总数写成 6 条 | 交付路由 → `BC-0128`、`POST /story/commits` 非幂等 → `BC-0129`；本切片共立 **7** 条（`BC-0123`…`BC-0129`） |
| P4 | **判据本身算错**：Task 9 的机检写 `grep -c "^| BC-01" … 期望 128`。该模式在 HEAD 实测只匹配 **23** 行（`BC-0001`~`BC-0099` 不以 `BC-01` 开头），**既验不出总数也验不出撞号**；G12 的「现有 122 条」此前只由 `sort \| tail -1` 验过最大值，没验过行数 | 机检换成 `grep -c '^\| BC-'` 期望 **129** + 同模式 `sort -u` 期望 **129**。当前文件实测 **122 行 / 122 唯一 ID / `BC-0001`–`BC-0122`**（控制器在 `71855cf` 之后跑） |
| P5 | `behavior-contracts.md` 同时出现在 **Task 3 的 Files 清单、Task 3 的 `git add` 行、Task 3 完成判据（写着 `BC-0127` 续编）与 Task 9** 四处 → 多个 Task 往同一文件尾巴追加会互相顶掉行与编号 | 定**单一写者 = Task 9**（已写进 G12）。Task 3 三处全部摘掉，改为「报告里点名 `BC-0125`/`BC-0126` 的新实现落点」；Task 5 步骤 8 的「立新契约」填法同步改。**Task 3 是当时正在跑的 lane**，派发词按旧清单写的 → 若它提交了该文件，合并轮由控制器把那段搬进 Task 9 的输入并拆清提交，**不回滚 lane 的产物** |
| P6 | Task 5 步骤 8 的取数只按「切片」过滤会捞出整片 **260** 行，而它写着「作者实测 99 行」；收尾统计 `72 + 27 + N = 99` 又把「已交付」与「行集」混为一谈（40 行按 P2 是登记未覆盖，不是实现） | 过滤条件补「且行号 ∈ 5498–5604」，重写为 **`32 实现 + 40 登记未覆盖 = 72`**，27 行归 Task 6。控制器脚本重算七段区间：14 / 43 / 72 / 21+27 / 12 / 36 / 35 = **260** ✓ |
| P7 | **Task 1 修复派发词里我自己写错两处**（`6383b3b` 之后回填）：① 派发词说「30 条测试」，实际 `story-service.test.ts` 单文件是 **24** 条（30 = 24 + `story-store.test.ts` 的 6 条），两个数都对但口径不同，评审 lane 的「插 409 分支 30 条全绿」是**跨两文件**跑的；② 派发词写「`detail` 为 `null` 的分支无测试 = 可能不可达」——**前提错了**：`null` 能通过 `typeof === "object"`，摘掉 `detail !== null` 半边守卫后 `record.message` 会抛 `TypeError`，所以那半边守卫是**承重的**。lane 按实测行为钉住而没有按我的暗示去找冗余，是对的 | ① 今后派发词一律写「单文件 N 条 / 全量 M 条」两个数并注明范围；② `detail:null` 的钉法以实测为准。另记控制器侧的更强核对：`git show 6383b3b:…story-service.ts \| git hash-object --stdin` 与 `b8987a1` 同为 `dea71ab8…` → **生产文件逐字节未动** |
| P8 | 并行 lane 的数字混引第三次出现：修复 lane 报「全量 524/524」，控制器在**干净克隆**的 `6383b3b` 上实测 **503**——差的 21 条是当时尚未提交的 Task 3 测试 | 终态数字一律来自干净克隆的某一棵 HEAD（做法已写进收口记录模板要求），报告里必须带「HEAD + 是否含未提交工作树」 |


