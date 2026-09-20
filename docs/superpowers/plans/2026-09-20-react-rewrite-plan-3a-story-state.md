# React 重写 · 计划 3A：故事状态与审阅底座

日期：2026-09-20　分支：`rewrite/react-frontend`　基线提交：`cbeb2c8`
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
- **G12 契约只增**：`behavior-contracts.md` 现有 **122 条**，本切片从 **`BC-0123`** 起续编，
  既有编号与文案一条不改。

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
5. **中间提交必须自洽**：不得让测试引用同提交里还不存在的签名（计划 2 的 `29535e0` 就是这么红过一次）。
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

## 执行期更正

（实施中若发现本文与设计、或设计与代码不一致，按日期追加到此节，写明是谁发现的、file:line、
以及哪一条被改成了什么。不许只在任务报告里说而不回填本文。）
