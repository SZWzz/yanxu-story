// oracle 对照：工作区与文件树。
//
// 只在 next project 下运行（playwright.config.mjs 的 legacy testIgnore 排除了 oracle-*）。
//
// ⚠️ **CI 会跑本 spec**（评审 Important #1 更正了这一条，方向很重要）：
// `.github/workflows/quality.yml` 先**缓存字体载荷**（`frontend/public/fonts`，键取
// `fetch-cjk-font.py` 的哈希），再跑 `gate:app`（含 build）与 `npm --prefix frontend run
// test:browser`（**不带 `--project` 过滤**——注释里明说「两个 project 全跑：
// legacy 与 next（含 oracle 对照）」）。因此 **CI 绿包含本 spec 的通过**，
// CI 里的 oracle 红是**真红**，不是基础设施噪声。
//
// ⚠️ 反过来才是那条要记住的边界：**只有本地/任何没有字体载荷的环境**，
// `playwright.config.mjs` 的 `hasFontPayload` 守卫才会跳过 next 的 dev server、
// 于是 oracle **根本不跑**——那种「绿」不包含本 spec。
// （曾经写在这里的「CI 不跑 oracle」是计划 1 收口时的旧事实，随字体缓存落地已失效。）
//
// ⚠️ **legacy 基线（74 个用例）与本 spec 跑的是旧版的两种不同形态**：
// 基线按 `--project=legacy` 装载完整旧版，**包含**冻结的 `frontend/react/` 迁移层
// （`index.html` 会引 `agent-react.js`）；本 spec 在旧版一侧 **abort 掉 `agent-react.js*`**
// （附录 C 第 4 条），跑的是「纯 Alpine 产品」。两条结论不可互相搬运：
// 「基线 74/0」不等于「本 spec 的旧版一侧如此这般」——它的请求序列在两个形态下不同，
// 那正是附录 C 第 4 条要处理的东西。
//
// 汇合机制：在**同一个 spec** 里开第二个 browser context 取旧版一侧。理由是结构性的——
// 单条断言同时看到两条 trace，「两条空 trace + 空 diff 读成对齐通过」这种最坏失败模式
// 不可能发生。（另一个候选取「两条 trace 落盘再比」，需要额外路径约定与两级缺失防护，
// 且比较与录制分离，读起来更容易自证。）
import { expect, test } from "@playwright/test";
// 两侧地址从**配置**取，不在这里硬编码：硬编码会在端口或外部实例（STORYIDE_BROWSER_URL）
// 变更时悄悄指向别处，那时两条 trace 会来自同一个应用——diff 依旧是空的，用例**假通过**。
import { LEGACY_BASE_URL, NEXT_BASE_URL } from "../playwright.config.mjs";
import {
  collapseStrictModeDuplicates,
  diffTracesOrdered,
  dropUnmigratedLegacyRequests,
  normalizeProjectId,
  recordRequestTrace,
  waitForNetworkQuiet,
} from "./helpers/request-trace.mjs";

/** 本用例的腿数：先切走、再切回 = 2 次项目切换。 */
const LEGS = 2;

// 两侧各建一个**自己的**测试项目：写操作互不污染（设计 §5.2）。因此两侧的 project_id
// 字面量必然不同，比对前各侧只归一**自己**那个字面量（见 normalizeProjectId）。
//
// ⚠️ 归一的**范围被刻意限定在这两个种子项目上**：`{PROJECT}` 只替换 `legacyProjectId` 或
// `nextProjectId`。除切换目标（下一条）以外，任何其它 project_id 字面量都不归一——
// 「新版取了别的项目的数据」必须直接产生 diff，不能被归一悄悄抹平。
const legacyProjectId = `oracle-workspace-legacy-${Date.now()}`;
const nextProjectId = `oracle-workspace-next-${Date.now()}`;

// 切换目标**两侧共用同一个项目**，而不是各建一个（刻意如此，所有者已认可）。
//
// 为什么共用：本用例要「先切走再切回」，于是两侧的 trace 里都会出现切换目标的 project_id。
// 若两侧各建一个，这个字面量必然不同，逐位比对会把「同一行为的两侧」报成两条差异，
// 而抹平它需要**第二条归一化规则**——那是 Global Constraints 的停止条件。
// 共用在语义上也是安全的：切换目标在录制窗口内**只被读、从不被写**，
// 「写操作不互相污染」的理由在这里不成立，因此不需要为它各建一份。
// 直接后果是：**这个 id 完全不需要归一化**（两侧字面量逐字相同），
// `normalizeProjectId` 因此仍然只作用于各侧自己的种子项目。
const switchTargetId = `oracle-switch-target-${Date.now()}`;

/**
 * 「创建项目」用例建出来的项目 id = **各侧自己的种子 id + `-new`**。
 *
 * 这不是为了好看：`normalizeProjectId` 的规则是 `project_id=<本侧种子 id>` → `project_id={PROJECT}`
 * 的**子串替换**，所以 `project_id=<种子 id>-new` 会被归一成 `project_id={PROJECT}-new`，
 * 两侧得到**逐字相同**的 token。若改成一个与种子无关的字面量（例如各建一个随机 id），
 * 抹平它就需要第三条归一化规则——停止条件。
 *
 * 反向保证仍然成立：新版若在建完项目之后仍去取**种子项目**的数据，它的 trace 里会是
 * `project_id={PROJECT}`，与旧版的 `project_id={PROJECT}-new` 直接产生 diff。
 */
const createdSuffix = "-new";

/**
 * 「删除项目」用例里，删掉活动项目之后两侧会回落到哪个项目——**由这个锚点钉死**。
 *
 * 回落规则（两侧同源，且**已经实测证伪了「优先 default」这一条**）：
 * `GET /api/story/projects` 返回的 `projects` 里**没有** `default`——后端把隐式项目
 * 过滤掉了（`main.py` 的 `list_story_projects` 走 `ensure_default=False` 且只收
 * `is_implicit` 为假的），于是两侧都落到**列表第一个**（`ORDER BY lower(name), id`，
 * `story_state.py:694`）。
 *
 * 为什么必须钉死它：若是「列表第一个」恰好是**本轮某一侧的种子项目**，归一化会把同一个
 * 事实在两侧写成不同的形状——旧版是 `{PROJECT}`（它归一自己的种子），新版是字面量
 * （那个 id 不是它的种子）——于是逐位比对会报出成对差异，而红的原因与本用例要测的行为
 * 毫无关系（实测：干净 `.playwright-data` 下必然发生）。
 *
 * 锚点项目的名字以 `!` 开头（可打印 ASCII 里最小的，比任何字母、数字、CJK 都小），
 * 因此**干净数据库**上列表第一个必定是它；它的 id 与两侧的种子都无关，归一化不会碰它，
 * 两侧的字面量逐字相同。用例只断言「回落目标不是种子派生 id」这一条**真正的前提**
 * （锚点与更早一轮的锚点都满足它），而不是断言「等于本轮锚点」——后者在库里
 * 已有更早一轮锚点时会误报。
 */
const fallbackAnchorId = `oracle-fallback-anchor-${Date.now()}`;

/** 两侧共用的种子数据。路径与名称必须逐字相同，否则两侧 trace 必然不同。 */
const SEED = {
  folders: [
    "第一卷",
    "第一卷/第一幕",
    // 拖拽用例的两个目录：源目录里放一篇可拖的笔记，目标目录留给 D1（拖拽已展开的目录）。
    "拖拽源",
    "拖拽目标",
    // 参与「重命名 / 删除」的目录：**只被对应的那一条用例使用**，避免用例之间互相影响。
    "重命名前的文件夹",
    // 删除用例删的是**子目录**（见该用例的注释：只有路径里带 `/` 才能分辨整段转义）。
    "删除目标文件夹",
    "删除目标文件夹/内层",
  ],
  notes: [
    { path: "第一卷/第一幕/开篇.md", content: "# 开篇\n\n正文。" },
    { path: "草稿.md", content: "草稿正文。" },
    // 拖拽移动的源笔记（在 `拖拽源` 里，必须先展开目录才可见）。
    { path: "拖拽源/拖拽笔记.md", content: "拖拽笔记正文。" },
    // D1 的证人：它在 `拖拽源` 里，用来证明「拖拽前该目录是展开的」。
    { path: "拖拽源/内含.md", content: "内含正文。" },
    // 行尾删除 / 首页网格删除各自的目标（互不干扰）。
    { path: "删除笔记.md", content: "待删除。" },
    { path: "网格删除.md", content: "待从首页删除。" },
  ],
};

/** 「打开一条笔记」用例打开的两篇——**必须是两篇不同的笔记**（见该用例的注释）。 */
const ROOT_NOTE = "草稿.md";
const NESTED_NOTE = "第一卷/第一幕/开篇.md";

/** 打开一篇深层笔记前必须展开的祖先目录（由浅到深）。根目录下的笔记返回空数组。 */
function ancestorsOf(path) {
  const parts = path.split("/");
  parts.pop();
  return parts.map((_, index) => parts.slice(0, index + 1).join("/"));
}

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

/**
 * 每次操作之后的静默窗口，刻意给到 1.2 秒（helper 默认 400ms）。
 *
 * 旧版一侧的一次项目切换不是「一次爆发」，而是**多段带空档的爆发**：故事域 Promise.all
 * 一批 → 实体选择器随 Alpine 重渲染再发一条 → `refreshProjectWorkspace` 的
 * notes/templates/shared-notes 一批 → `loadNotes` 完成后又续一条 tags。
 * 窗口短于段间空档时，录制会在级联中途收口，尾部被记进**下一次**操作，两次「同一动作」
 * 的 trace 就不再可比。实测 400ms 下同一份代码两次运行得到 48 / 51 条不等。
 * 那个不稳定的主要来源（`frontend/react/` 迁移层的 160ms 轮询）现已按附录 C 第 4 条排除，
 * 但窗口仍刻意留宽：它防的是「录制边界依赖机器快慢」这一类问题，成本只是一次操作的 1.2 秒。
 */
const QUIET = { idleMs: 1_200 };

/**
 * **用例之间**的排空窗口，必须长于旧版最长的防抖：`loadTagsDebounced` 是 **2 秒**
 * （`app.js:7697-7706`，保存 / 删除笔记 / 删除目录成功后都武装它）。
 *
 * 少了这一步，上一条用例末尾武装的定时器会在**下一条用例的录制窗口里**打出
 * `GET /api/tags`——那条请求计数敏感（清单的「至少命中一次」）且时机取决于本机速度，
 * 会让用例间歇性变红，而红的位置与真正的缺陷无关。
 * `waitForNetworkQuiet` 的语义正好合用：它要求**连续** idleMs 毫秒没有在飞请求，
 * 所以定时器在这一段里触发过一次，窗口就会重新计时。
 */
const DRAIN = { idleMs: 2_200 };

/**
 * 「编辑并保存」用例的窗口：必须 > 服务端下发的自动保存防抖（`/api/config` 的
 * `autosaveDelayMs`），否则第二次 POST 被截断在窗口之外，用例会以「新版只发了一次」
 * （onlyInLegacy）的形式失败——而那是**假**差异。
 * 又不宜过长：删改类动作之后旧版会在 2 秒后补一条 `GET /api/tags`，窗口一旦越过它，
 * 这条请求就变成时序敏感项（见 DRAIN 的说明）。
 *
 * ⚠️ `autosaveDelayMs` 是**运行期配置**（`backend/main.py:449` 读 `ui.autosave_delay_ms`，
 * 默认 1000），别人的环境里可能是别的值。写死 1600 就会在那种环境里得到一个
 * 「新版只发了一次」的**假差异**。因此窗口由 `autosaveDelayMs` **推导**，
 * 并且在 **`beforeAll` 的窗口前置断言**里（读 `/api/config` 之后的两条 `expect`）校验它落在
 * 本实现能承载的区间内——不是某个叫 `autosaveCheck` 的符号（那名字从来不存在）。
 */
const AUTOSAVE_MARGIN_MS = 600;
/** 本实现能承载的防抖上限：超过它，窗口就会越过旧版的 2 秒 `loadTagsDebounced`（见 DRAIN）。 */
const AUTOSAVE_DELAY_MAX_MS = 1_000;

/** 运行期读到的 `autosaveDelayMs`（beforeAll 里读 `/api/config` 并校验后赋值）。 */
let autosaveDelayMs;

/** 由运行期配置推导出的静默窗口（`autosaveDelayMs` + 余量）。 */
function autosaveQuiet(delayMs) {
  return { idleMs: delayMs + AUTOSAVE_MARGIN_MS };
}

/** 把「方法 + 路径（不含项目作用域）」补上 project_id，两种占位都支持。 */
function withProject(methodAndPath, token) {
  return `${methodAndPath}${methodAndPath.includes("?") ? "&" : "?"}project_id=${token}`;
}

// ---------------------------------------------------------------------------
// 未迁移清单。
//
// 规则（Global Constraints 的 oracle 四条硬要求 + 本任务书 §4）：旧版已存在、新版按计划
// **尚未迁移**的请求，在比对**之前**从旧版一侧删掉。每条都必须具名、必须至少命中一次
// （命中 0 次 = 清单过期，用例失败），并且写明归属计划与关闭判据。
//
// `project_id` 取两种形态：`{PROJECT}` 是各侧自己的项目（normalizeProjectId 归一后的形态），
// 另一形态是共用的切换目标——「切走」时旧版打的正是切换目标的数据。两种都真实出现。
// ---------------------------------------------------------------------------
const PROJECT_TOKENS = ["{PROJECT}", switchTargetId];

/**
 * 故事域（计划 3 故事工作台）：`loadStoryState` 在每次 `openStoryProject` 里
 * 用 Promise.all 一次性拉取的 10 条（app.js:2557-2600）。
 *
 * 关闭判据：计划 3 交付故事状态/章节/实体后，这些请求由新版的 story 查询发出，
 * 本清单条目随之删除。
 *
 * ⚠️ 清单里**不得**出现只由 `frontend/react/` 迁移层发出的路径
 * （`/api/story/facts`、`/api/story/threads`、`/api/story/graph` 就是这一类）：
 * 那一层已在 beforeAll 里被排除，写进来只会命中 0 次、把用例变成「清单过期」的失败。
 * 同理，为让用例变绿而**缩短清单**也是禁止的——清单只允许随对应计划落地而变短。
 */
const STORY_DOMAIN = [
  "GET /api/story/project",
  "GET /api/story/chapters",
  "GET /api/story/entities",
  "GET /api/story/relation-types",
  "GET /api/story/relationships",
  "GET /api/story/proposals?status=pending",
  "GET /api/story/proposals?status=accepted",
  "GET /api/story/diagnostics",
  "GET /api/story/commits",
  "GET /api/story/rules",
];

/**
 * `<story-entity-picker>`（冻结的 `frontend/story-entity-picker.js`）在项目切换后
 * 由 Alpine 重渲染触发 `_loadOptions`。它把 `project_id` 放在查询串**最前**
 * （story-entity-picker.js:99-103 先 `set('project_id')`，再 `status`/`limit`），
 * 与 `withProject` 拼出来的顺序相反，因此这里逐字写出两种形态。
 */
function entityPickerFor(token) {
  return [`GET /api/story/entities?project_id=${token}&status=active&limit=50`];
}

/**
 * 一次「项目切换 / 创建 / 删除之后」旧版打的整批请求：故事域 + 项目工作区三件套。
 *
 * 三件套 = `refreshProjectWorkspace` 的 `Promise.all`（app.js:2483-2487）
 * 与它内部的 `loadNotes` → `loadTags`（app.js:7452）：
 * - `GET /api/templates`：模板列表。**关闭判据（附录 C 的三处修正之一）**：旧版是
 *   **随项目一起加载**模板（app.js:7736），所以「打开模板模态」这个动作在旧版一个 /api
 *   请求都不发（会卡在 `trace.length > 0` 上，根本不能做成用例）。正确闭包 = 让新版也
 *   随项目取模板，然后在同一次改动里删掉本条目。归属：本计划 Task 6 的模板查询落地时**一并**改；
 * - `GET /api/tags`：标签面板属计划 4。关闭判据：计划 4 交付标签面板后删除。
 *   注意它是**直接**请求（`loadNotes` 结尾 await 的那一条），不是 2 秒防抖那条；
 * - `GET /api/shared-notes`：共享面板属计划 4。关闭判据：计划 4 交付共享面板后删除。
 *   除切换之外，旧版移动成功也会补一条（app.js:10535 / :10580）。
 */
function legacyProjectBatch(token) {
  return [
    ...STORY_DOMAIN.map((entry) => withProject(entry, token)),
    ...entityPickerFor(token),
    withProject("GET /api/templates", token),
    withProject("GET /api/tags", token),
    withProject("GET /api/shared-notes", token),
  ];
}

const notYetMigrated = [
  ...PROJECT_TOKENS.flatMap((token) => legacyProjectBatch(token)),
];

// ---------------------------------------------------------------------------
// 定位符规则（Task 5 / Task 6 / Task 8 三轮评审实测合并而成，实现时逐条踩过）：
//
// 1. **卡片与面包屑不能按角色定位**：新版给首页卡片加了 `role="button"`/`aria-label`，
//    面包屑是 `<button aria-current>`；而**旧版这两处都是没有角色的 `<div>`/`<span>`**。
//    共用脚本里用 `getByRole('button', {name})` 会只命中新版一侧。
//    → 一律用 `.homepage-card`、`[data-path]`、`[data-crumb-path]` 或文本。
// 2. **行与行内按钮的名字是包含关系**：新版的笔记行是 `role="button"`，可访问名与内嵌
//    删除按钮的名字（`删除文件：<笔记名>`）互为包含；Playwright 在未给 `exact: true` 时
//    把 `=` 放宽成 `*=`，于是按名字定位会**同时命中行与按钮**（严格模式违规），
//    而旧版的行是普通 `<div>`（只命中一个）。本文件一律用 `[data-path=…]` 限定到行，
//    再按类名进入行内按钮。
// 3. **行的类名两侧不同**，只能按侧分支：
//    - 旧版原生（oracle 里 `react/` 迁移层已被排除）→ `.legacy-note-item` / `.legacy-folder-item`；
//    - 新版 → `.note-item` / `.folder-item`。
//    （冻结的 `ui-repair.spec.mjs` 用的 `.folder-item[data-path]` 命中的是 `react/` **迁移层**
//    的 DOM——那一层在 legacy project 里是装载的，在 oracle 的旧版一侧被刻意排除。）
// 4. **行内按钮要先 hover 行再点**：两侧的样式都是「行 hover 时按钮才 `opacity: 1` +
//    `pointer-events: auto`」。不 hover 就点，Playwright 的「receives events」检查会失败
//    （元素在指针下面不存在），表现为 15 秒超时——而失败信息完全看不出是这个原因。
// 5. **不能按名字文本点行**：旧版目录行里包住名字的那一层是 `pointer-events: none`，
//    命中测试会**穿过**它落到祖先 div 上，而 Playwright 只接受「命中元素是目标本身或它的后代」
//    ——表现为「元素可见却被拦截」的 15 秒超时（实测 168 次重试），看不出是 pointer-events。
//    点行本身（固定 x=40，避开右侧 hover 才出现的按钮）两种写法的问题都不存在，见 `clickRowName`。
//
// **媒体卡**（本轮审计）：旧版渲染媒体卡会发一条 `/api/media/<path>?project_id=…`
// （`index.html:9962` 的 `<img src>`），而新版刻意没有媒体查看器。本文件的种子数据
// **只有 .md 笔记、没有任何媒体文件**，因此没有一条用例会渲染出媒体卡，
// 也就不需要把该请求登记进任何用例的清单。一旦种子里加了图片/绘图，那条请求
// 必须按用例逐字登记（登记格式与关停判据见下面的未迁移清单），否则会红在 onlyInLegacy。
// ---------------------------------------------------------------------------

/**
 * 首页卡片上「删除」按钮的可访问名：新版取 `toolbar.delete_note`（`HomeGrid` 的
 * `deleteLabel`），旧版那张卡片的按钮没有 `aria-label`，只有一个 `:title`。
 * 因此这里不做按名字定位（见定位符规则 1），改由调用方传类名。
 */
const CARD_DELETE_CLASS = ".card-delete-btn";

/**
 * 旧版新建下拉里**会进入可访问名**的图标字符（逐字抄自冻结的 `index.html`）。
 *
 * 旧版六个菜单项里**只有三项**的图标没有 `aria-hidden`，也就是只有这三项的名字带图标：
 * - 带图标（文档段，`index.html:10293/10303/10313`）：`📝 新建文档`、`📁 新建文件夹`、
 *   `📄 从模板新建文档`；
 * - **不带**图标（故事段，`index.html:10257/10269/10281` 三项都写了 `aria-hidden="true"`）：
 *   `新建章节`、`新建项目`、`新建绘图`。
 * 这个不对称是实测出来的（先按「六项都带图标」写，`🌐 新建项目` 在旧版命中 0 个元素）。
 * 新版按图标策略一律用 `aria-hidden` 的 svg（`NewItemDropdown.tsx:66`），
 * 因此新版那侧的名字**永远**只是文案。
 */
const MENU_ICON = {
  新建文档: "📝",
  新建文件夹: "📁",
  从模板新建文档: "📄",
};

/**
 * 新建下拉里的一个菜单项，**按侧给可访问名**。
 *
 * 为什么不能两侧共用一条定位符（`getByRole("menuitem", { name })`）：
 * `sidebar.new_note`（「新建文档」）与 `sidebar.new_from_template`（「从模板新建文档」）
 * 是**包含**关系。于是一侧一个都不行：
 * - 不加 `exact: true` → 子串匹配同时命中两项 → 严格模式违规（**实测**）；
 * - 加 `exact: true` → 旧版那一项的名字带图标，命中 0 个元素，只剩一句「locator 超时」（**实测**）。
 * 唯一的解是把旧版那一侧的图标逐字写进名字里（见 MENU_ICON：只有文档段三项带图标）。
 * 这是本文件唯一必须按侧分支拼**可访问名**的地方，其余定位符都靠 `[data-path]`/类名共享。
 */
function newMenuItem(page, isLegacy, label) {
  const icon = MENU_ICON[label];
  return page.getByRole("menuitem", {
    name: isLegacy && icon ? `${icon} ${label}` : label,
    exact: true,
  });
}

// ⚠️ `serial`：本文件里有**顺序依赖**——「删除项目」删的是「创建项目」建出来的那个项目
// （`<本侧种子 id>-new`，两侧各建自己的），因此它必须在前一条**成功之后**才跑。
// 今天它靠 `workers: 1` + 文件内顺序侥幸成立；`serial` 把它写成显式契约：
// 前一条失败时后续用例被**跳过**（而不是以「创建器没工作」这种误导性形态红一片），
// 顺序也不再依赖 runner 的调度实现。代价要知情：一条早期失败会让后面的用例不再执行，
// 排查时按顺序看这一条即可。（`--grep`/分片仍然可以只选中后半段用例——那种用法下
// 「删除项目」会因缺前置数据而红，报错文案里已经写明它消费的是上一条建的项目。）
test.describe.serial("oracle：工作区与文件树", () => {
  // 每条用例都要**重新加载两侧页面**（状态复位，见 resetToHomepage）并排空若干个
  // 1.2–2.2 秒的静默窗口，因此 30 秒的默认上限在这种用例里会先于「真实失败」到达：
  // 它会呈现成一句与本用例无关的 `Test timeout of 30000ms exceeded`。
  // 这个数字是**预算**而不是判据——判据全在断言里，放宽它不会让任何断言变宽松。
  test.describe.configure({ timeout: 90_000 });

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
    expect((await request.post("/api/story/projects", {
      data: { project_id: switchTargetId, name: `oracle switch ${switchTargetId}` },
    })).ok()).toBeTruthy();
    // 回落锚点：只被读、从不被写，作用见 fallbackAnchorId 的说明。
    expect((await request.post("/api/story/projects", {
      data: { project_id: fallbackAnchorId, name: `!oracle fallback anchor ${fallbackAnchorId}` },
    })).ok()).toBeTruthy();

    // 「编辑并保存」的静默窗口由**运行期配置**推导，因此这里先把它读出来并**校验前提**
    // （见 AUTOSAVE_MARGIN_MS 的说明）。配置是服务端给的（`ui.autosave_delay_ms`），
    // 换成别的值本身不是缺陷，但本实现的窗口推导只在这个区间内成立——
    // 那种情况下应当**响亮地红**，而不是给出一个「新版只发了一次」的假差异。
    const config = await (await request.get("/api/config")).json();
    autosaveDelayMs = Number(config.autosaveDelayMs);
    expect(
      Number.isFinite(autosaveDelayMs) && autosaveDelayMs > 0,
      `/api/config 的 autosaveDelayMs 不是正数（收到 ${String(config.autosaveDelayMs)}）：本用例的静默窗口由它推导`,
    ).toBe(true);
    expect(
      autosaveDelayMs,
      `autosaveDelayMs=${autosaveDelayMs}ms 超出本实现能承载的上限 ${AUTOSAVE_DELAY_MAX_MS}ms：`
        + "窗口需要随之变宽，而旧版在删改后会于 2 秒补一条 GET /api/tags，"
        + "窗口越过它就会变成时序敏感项（见 DRAIN 的说明）——请调整窗口/排空策略后重跑",
    ).toBeLessThanOrEqual(AUTOSAVE_DELAY_MAX_MS);

    // 同一份后端：next 的 dev server 把 /api 代理到 4173，因此两侧数据同源。
    legacyContext = await browser.newContext({ baseURL: LEGACY_BASE_URL, locale: "zh-CN" });
    nextContext = await browser.newContext({ baseURL: NEXT_BASE_URL, locale: "zh-CN" });

    // 两侧给**同一份**配置。三点都必须在两侧一致，否则对照测的是配置差异而不是行为差异：
    // - storyProjectId：指向各侧的种子项目（因此字面量不同，靠 normalizeProjectId 归一）；
    // - storyContextOpen=true：旧版的项目切换下拉在上下文抽屉里，不展开就点不到；
    // - 关掉语义高亮与语法蒙层：它们属计划 6，开着会让旧版多打一批 /api/story/semantics 请求
    //   （那属于「未迁移」清单要处理的东西，不如从配置源头去掉噪声）。
    //
    // ⚠️ `addInitScript` 是**每次导航**都会跑的：因此「重新加载页面」在两侧都是
    // 「回到种子项目 + 打开上下文抽屉 + 关掉计划 6 的两个开关」。这正是 `resetToHomepage`
    // 敢用整页重新加载做状态复位的原因（见该函数）。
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
    // ── 排除冻结的 `frontend/react/` 迁移层（只对 legacy 一侧）──────────────────────
    // 三条依据（所有者裁定，已作为附录 C 第 4 条写进计划）：
    //   1. `frontend/react/` 是设计 §5.1/§5.3 判定为「归档删除」的**上一轮**迁移层，
    //      不是产品行为——切换阶段它随 index.html 一起消失。把它算进对照基准，
    //      等于要求新版去复刻一个已被否决的实现的请求。
    //   2. 它由 **160ms 全量快照轮询**驱动取数：`react/app/workspace-bridge.ts:187`
    //      每 160ms 广播一次 workspace 快照，`react/app/WorkspaceFilePanel.tsx:251-258`
    //      在 projectId 变化**或** documentTreeRevision 变化时都会触发 `listNotes`。
    //      于是它会在**任何**录制窗口里随机注入请求——这正是「每条模式至少命中一次」
    //      这类数量敏感断言会间歇失败的原因（实测同一份代码两次运行的 trace 长度 48 / 51）。
    //   3. 它同时是 legacy 基线抖动的已记录根因（两套运行时并存 → `#note-editor` 重复 id）。
    //
    // ⚠️ 这**不是**归一化规则：它不删 trace 里的任何条目，而是让旧版一侧在**另一个合法
    // 产品形态**下运行（不装载被归档的迁移层）。Global Constraints 的归一化规则仍然只有
    // 两条（`{PROJECT}` 占位符替换、StrictMode 相邻重复折叠）。
    // 本 spec 操作的选择器全部是 Alpine 侧的选择器（`.legacy-*`、`#story-context-rail select`），
    // 不落在被排除的这一层上，因此动作本身不受影响。
    await legacyContext.route("**/agent-react.js*", (route) => route.abort());

    legacyPage = await legacyContext.newPage();
    nextPage = await nextContext.newPage();
    await legacyPage.goto("/");
    const cookies = await legacyContext.cookies();
    if (cookies.length > 0) await nextContext.addCookies(cookies);
    await nextPage.goto("/app.html");
    await waitForReady();
  });

  test.afterAll(async () => {
    await legacyContext?.close();
    await nextContext?.close();
  });

  /**
   * 等两侧各自渲染出「可操作」的那一屏。
   *
   * 旧版的就绪信号取**本 spec 要操作的那个元素**本身（切换下拉的容器），
   * 而不是 `#sidebar-file-panel`：后者在装载了 `react/` 迁移层的形态下由该层接管并隐藏
   * （见 react-workspace-migration.spec.mjs）。原生形态下它是可见的，但「操作对象就绪」
   * 才是本 spec 真正需要的前置条件，两种形态下都成立。
   */
  async function waitForReady() {
    await expect(legacyPage.locator("#story-context-rail")).toBeVisible();
    await expect(nextPage.locator("[data-react-app='true']")).toBeVisible();
  }

  /**
   * 状态复位：**整页重新加载**回到首页 + 种子项目。
   *
   * 为什么是重新加载而不是「点回首页」：
   * - 两侧**没有**共同的可点击「回首页」入口（新版 `.icon-rail-logo` 只 `pushState`、
   *   不清 `selectedHomepageFolder` 也不关文档；旧版 `.icon-rail-logo` 走 `goHome()`），
   *   按侧分支写两个入口就等于让复位本身成为被测行为；
   * - 旧版在「创建目录」这类动作里会 `pushState`（`goToHomepageFolder`），新版不写历史
   *   ——历史栈因此会**按动作类型分叉**。用 `goBack()` 复位时，两侧会各自后退到不同的
   *   条目（新版甚至可能退到某篇笔记的 URL 上并重新打开它），那是一条会静默污染后续
   *   用例的假差异。
   * - 重新加载的代价（两侧各 ~1 秒）换到的是**每条用例都可独立解释**：它不依赖上一条
   *   用例留下了什么状态。用例之间的状态恢复规则（本任务书 Step 1）仍然逐条落实，
   *   这里只是把「回到起点」这件事做成了确定的那一种。
   *
   * `addInitScript` 会在这次导航里重跑，因此复位后的活动项目 = 种子项目、上下文抽屉打开、
   * 计划 6 的两个开关关闭——与 beforeAll 的起点逐字一致。
   */
  async function resetToHomepage() {
    await Promise.all([
      legacyPage.goto("/"),
      nextPage.goto("/app.html"),
    ]);
    await waitForReady();
    await Promise.all([
      waitForNetworkQuiet(legacyPage, DRAIN),
      waitForNetworkQuiet(nextPage, DRAIN),
    ]);
  }

  /** 某一侧的定位符与动作。**按侧分支**是刻意写在类型里的，见文件头的定位符规则。 */
  function sideOf(page) {
    const isLegacy = page === legacyPage;
    const ownProjectId = isLegacy ? legacyProjectId : nextProjectId;
    return {
      page,
      isLegacy,
      ownProjectId,
      /** 本侧「创建项目」用例会建出来的项目 id（见 `createdSuffix` 的说明）。 */
      createdProjectId: `${ownProjectId}${createdSuffix}`,

      /**
       * 项目切换下拉：旧版在上下文抽屉里，新版是项目块自己的 `<select>`。
       *
       * 旧版一侧**必须**带上 `aria-label` 限定：抽屉里还有实体选择器与关系表单的
       * 7 个 `<select>`（`story-entity-picker` 那几个是自定义元素渲染的），
       * 它们随渲染时机出现或消失——只写 `#story-context-rail select` 会变成
       * 「有时命中 1 个、有时命中 9 个」的严格模式违规，而失败信息看起来与切换项目无关。
       * `story.open_project` 这个 key 两侧同源，因此这仍是同一个可访问名契约。
       */
      projectSelect: () =>
        page.locator(
          isLegacy
            ? "#story-context-rail select[aria-label='打开故事项目']"
            : "#project-panel select",
        ),

      /** 树行（展开态/内容都在行外的兄弟节点里，不在这里断言）。 */
      noteRow: (path) =>
        page.locator(`${isLegacy ? ".legacy-note-item" : ".note-item"}[data-path="${path}"]`),
      folderRow: (path) =>
        page.locator(`${isLegacy ? ".legacy-folder-item" : ".folder-item"}[data-path="${path}"]`),

      /**
       * 点树里的一行：落在**左侧的名字区**（固定 x=40），不落在行的几何中心、也不按名字文本定位。
       *
       * 两个实测结论合起来才是这个实现（Task 10 实测，两种写法都失败过）：
       * 1. **不能点几何中心**：树行宽度只有 ~183px，而 hover 出来的行内按钮是
       *    `absolute right-2` 贴在右半区（实测 `.hover-buttons` 覆盖 x=129..232，行是 x=58..241），
       *    中心点（x≈149）打的正是那些按钮：点笔记行会点成「删除」、点目录行会点成「+ 新建」。
       *    这个失效**不报错**，只表现为「点了没反应」。
       * 2. **不能按名字文本点**（`row.getByText(名字).click()`）：旧版目录行里包住名字的那一层
       *    `<span class="flex items-center gap-1 flex-1" style="pointer-events: none">` 是
       *    `pointer-events: none`，命中测试于是**穿过**名字落到它的父
       *    `<div class="flex items-center gap-1">` 上。Playwright 的「receives events」检查要求
       *    命中元素是目标本身或它的**后代**，祖先不算——表现为「元素可见、却被别的元素拦截」，
       *    直到超时，而失败信息完全看不出是 pointer-events 造成的（实测 168 次重试）。
       *    点行本身则两者都成立：命中的那个祖先 div 是**行**的后代。
       */
      clickRowName: async (rowLocator) => {
        const box = await rowLocator.boundingBox();
        if (!box) throw new Error("树行不可见（boundingBox 为空），无法点击");
        await rowLocator.click({ position: { x: 40, y: box.height / 2 } });
      },

      // ⚠️ 下面两个**必须是方法简写而不是箭头函数**：它们互相调用（`openNote` → `expandFolder`
      // → `folderRow`），箭头函数会捕获模块顶层的 `this`（ESM 下是 `undefined`），
      // 于是 `this.expandFolder` / `this.folderRow` 直接抛 `TypeError`——而失败信息看起来
      // 与「点开一篇笔记」毫无关系。方法简写在这里是承重的，不要为了风格统一改回箭头函数。
      async openNote(path) {
        const row = page.locator(
          `${isLegacy ? ".legacy-note-item" : ".note-item"}[data-path="${path}"]`,
        );
        for (const ancestor of ancestorsOf(path)) await this.expandFolder(ancestor);
        await this.clickRowName(row);
      },

      /** 行内按钮：先 hover 行（见定位符规则 4），再点按钮。 */
      clickRowButton: async (rowLocator, buttonLocator) => {
        await rowLocator.hover();
        await buttonLocator.click();
      },

      /**
       * 展开一个目录（**无请求**的动作，仅用于把行变成可操作/可见）。
       *
       * 展开态的判据取「行是否带一个 `.folder-contents` 兄弟节点」：两侧的模板都只在
       * **展开**时才渲染它（空目录也会渲染成空容器），因此不必依赖 `aria-expanded`
       * （旧版的目录行没有这个属性）。判据不能省：点击是 toggle，对已展开的目录再点一次
       * 会把它收起来，而失败表现是「子节点一直不出现」。
       */
      async expandFolder(folderPath) {
        const row = this.folderRow(folderPath);
        await row.waitFor({ state: "visible" });
        const contents = page.locator(
          `div:has(> ${isLegacy ? ".legacy-folder-item" : ".folder-item"}[data-path="${folderPath}"]) > .folder-contents`,
        );
        if ((await contents.count()) > 0) return;
        await this.clickRowName(row);
        await contents.waitFor({ state: "attached" });
      },

      /** 全局「新建」下拉：按钮的 id 两侧不同（旧版带 `legacy-` 前缀）。 */
      openNewMenu: async () => {
        await page.locator(isLegacy ? "#legacy-global-new-button" : "#global-new-button").click();
      },

      /** 下拉里的一个菜单项：可访问名必须按侧拼（见 MENU_ICON / newMenuItem 的说明）。 */
      newMenuItem: (label) => newMenuItem(page, isLegacy, label),

      /** 命名模态的输入框：旧版新建/重命名是**两个**模态，新版合并成一个组件。 */
      nameModalInput: () =>
        page.locator(isLegacy ? "#legacy-create-name-modal-input" : "#create-name-modal-input"),
      renameFolderModalInput: () =>
        page.locator(isLegacy ? "#rename-folder-modal-input" : "#create-name-modal-input"),

      /**
       * 确认框：两侧都是 `role="alertdialog"`（旧版 `#legacy-confirm-modal` 的内层 div、
       * 新版 `ConfirmModal`），确认按钮在 DOM 里都是**最后一个**（镜像旧版
       * `index.html:10505-10525` 的顺序）。这里同时按名字断言，避免「点了取消但用例仍然绿」：
       * 名字取不到时定位器会超时失败。
       */
      confirm: async (label) => {
        const dialog = page.locator("[role='alertdialog']");
        await expect(dialog).toBeVisible();
        await dialog.getByRole("button", { name: label, exact: true }).click();
      },

      /** 编辑面：旧版是 `#note-editor`，新版是 `DocumentSurface` 的 textarea。 */
      editor: () => page.locator(isLegacy ? "#note-editor" : "[data-note-path] textarea"),
    };
  }

  /**
   * 两侧同时执行同一动作，返回归一化后的两条 trace 与 diff。
   *
   * @param {(page: import("@playwright/test").Page) => Promise<void>} action
   *   **必须在返回前等网络落定**（recordRequestTrace 的契约）：action resolve 的那一刻
   *   监听器就被摘掉，之后由 debounce/effect 触发的请求会被静默漏掉。
   * @param {string[]} gaps 本条用例适用的未迁移清单（旧版已存在、新版尚未迁移的请求）。
   *   逐条具名、逐条必须命中至少一次——**每条用例都要显式给**，不设默认值：
   *   「用哪张清单」是本条用例的一部分，藏一个默认值就会让新用例悄悄继承一张不相干的清单。
   * @param {number} notesCalls 本用例两侧**各自**应当发出的 `/api/notes*` 条数
   *   （含 `GET /api/notes/{path}`、`POST`、`DELETE`、`/api/notes/move`——判定用
   *   `path.startsWith("/api/notes")`）。数值是**按设计推出来的**，不是观测出来的：
   *   - 多了 → 新版多取一次（例如切项目时重复 fetch）或旧版 `react/` 迁移层没被排掉
   *     （那层每切一次项目会多打两条 `/api/notes`）；
   *   - 少了 → 漏取（例如切换后没有为新项目取树——本切片最容易被漏掉的集成缺口）。
   *   失败时打印的数字本身就是诊断信息，因此这里刻意不做「宽松匹配」。
   */
  async function bothSides(action, gaps, notesCalls) {
    const [legacyTrace, nextTrace] = await Promise.all([
      recordRequestTrace(legacyPage, () => action(legacyPage)),
      recordRequestTrace(nextPage, () => action(nextPage)),
    ]);

    // 硬要求 ①：两侧都必须真的录到请求。空对空的假通过是本工具最坏的失败模式。
    expect(legacyTrace.length, "legacy 侧没有录到任何 /api 请求").toBeGreaterThan(0);
    expect(nextTrace.length, "next 侧没有录到任何 /api 请求").toBeGreaterThan(0);

    // 「排除生效」必须是**断言**，不能只是约定。附录 C 第 4 条排除了 legacy 一侧的
    // `frontend/react/` 迁移层，而那层的文件面板每切一次会多打两条 `/api/notes`。
    // 一旦排除失效（脚本改名、路径漂移、`route` 被误删），失败点会直接指到这里；
    // 否则它只会呈现成一片「20 条 onlyInLegacy」，让人以为是清单写少了。
    //
    // 同时这条断言也钉住了**新版**：每一条用例的 `/api/notes*` 条数都是设计上确定的
    // （见 notesCalls 的说明），多一条少一条都红。
    const notesOn = (trace) => trace.filter((entry) => entry.path.startsWith("/api/notes"));
    // 两处条数断言都带上**归一化后的完整序列**：只报一个数字时，「归一化写错了」
    // （例如 `{PROJECT}` 与实际 token 差一个后缀）与「真的少取了一次」看起来一模一样，
    // 而前者是本文件最容易犯的错（token 由用例自己拼）。
    const rawDump = `\n旧版原始序列：${JSON.stringify(normalizeProjectId(legacyTrace, legacyProjectId))}`
      + `\n新版原始序列：${JSON.stringify(normalizeProjectId(nextTrace, nextProjectId))}`;
    expect(
      notesOn(legacyTrace).length,
      `legacy 侧 /api/notes 条数为 ${notesOn(legacyTrace).length}，期望 ${notesCalls}：`
        + `react/ 迁移层是否没被排掉？${rawDump}`,
    ).toBe(notesCalls);
    expect(
      notesOn(nextTrace).length,
      `next 侧 /api/notes 条数为 ${notesOn(nextTrace).length}，期望 ${notesCalls}${rawDump}`,
    ).toBe(notesCalls);

    const legacyNormalized = normalizeProjectId(legacyTrace, legacyProjectId);
    const nextNormalized = normalizeProjectId(nextTrace, nextProjectId);

    const { trace: legacyComparable, matched } = dropUnmigratedLegacyRequests(
      legacyNormalized,
      gaps,
    );
    // 清单必须仍然命中：命中 0 次说明那条行为已经迁移完，清单该删了。
    // 失败信息同样带上两条序列：命中 0 次最常见的原因**不是**清单过期，而是
    // `{PROJECT}` 这类 token 与轨迹里的实际字面量对不上（归一化只替换本侧种子 id，
    // 于是「建出来的新项目」在轨迹里是 `{PROJECT}-new`），只看一句话完全看不出这一点。
    for (const [pattern, count] of Object.entries(matched)) {
      expect(
        count,
        `未迁移清单里的「${pattern}」一次都没命中——清单已过期，或 token 与轨迹对不上${rawDump}`,
      ).toBeGreaterThan(0);
    }

    // StrictMode 折叠必须**计数并断言**：本用例的动作发生在**已挂载**的查询上，
    // 不涉及「mount 时 effect 双调用」，所以期望是 0 次。宽容规则不计数，就会把
    // 「新版多发了一次请求」静默吞掉——那正是它最容易被误用的地方。
    const folded = collapseStrictModeDuplicates(nextNormalized);
    expect(folded.collapsed, `新版 trace 出现了 ${folded.collapsed} 次相邻重复 GET：本用例不该有 StrictMode 双调用`).toBe(0);

    const diff = diffTracesOrdered(legacyComparable, folded.trace);
    // 失败信息里必须带**两条完整序列**：逐位比对的报错只给差异项，
    // 而「一次插入让整个尾部错位」这类形态只有看全序列才能一眼认出是插入而不是成片回归。
    const dump = `\n旧版可比序列：${JSON.stringify(legacyComparable)}\n新版序列：${JSON.stringify(folded.trace)}`;
    expect(diff.onlyInNext, `新版发出了旧版没有的请求${dump}`).toEqual([]);
    expect(diff.onlyInLegacy, `旧版有、新版没有的请求（不在未迁移清单内）${dump}`).toEqual([]);

    return { legacyTrace, nextTrace, legacyComparable, nextComparable: folded.trace };
  }

  // -------------------------------------------------------------------------
  // 参与对照的动作及其请求（每条用例的注释里写明「为什么两侧的请求序列应当逐位相同」）。
  //
  // **不参与 oracle 的动作**（写明理由，不得假装已覆盖）：
  // 1. **无请求的动作**：展开/折叠目录、切排序、进目录、全展开/全折叠。oracle 只比对请求
  //    序列，无请求的动作在这里**没有可断言对象**（两侧空的 trace 会让 `trace.length > 0`
  //    直接失败）。它们的覆盖来源是 `next-*.spec.mjs` 的 DOM 断言与组件测试
  //    （`FilePanel.test.tsx` / `FileTree.test.tsx` / `HomeGrid.test.tsx` 等）。
  // 2. **首页网格的「打开」**：同上（`openItem` 只改会话与 URL）。覆盖来源：`HomeGrid.test.tsx`
  //    的 `onOpenItem` 断言与 `next-document-session.spec.mjs`。
  // 3. **【具名缺口】重命名笔记：本切片做不成 oracle 用例**（评审 Important #4 —— 这是一条
  //    **要写进覆盖台账的缺口**，不是「已覆盖」）：
  //    - 事实：新版在本切片**没有这个动作的 UI 入口**。`useRenameNote` 已实现（`mutations.ts`
  //      的「写新 + 删旧」两条请求序列有单测），但 `DocumentSurface` 是占位编辑面，
  //      不渲染旧版那个 `#editor-document-title` 输入框（旧版 `renameNote` 挂在它的
  //      `@blur` 上，`index.html:9193-9195`）。
  //    - 后果：**重命名写入路径（`POST /api/notes/{新}` + `DELETE /api/notes/{旧}`）在本切片
  //      零 oracle 覆盖**。只有旧版能发出那两条请求，新版一个请求都不发，硬凑成用例只会红在
  //      `onlyInLegacy`；而它的路径（`/api/notes/{path}`）是**在范围内**的路径、
  //      不允许塞进未迁移清单——那等于把「新版没做入口」伪装成「尚未迁移」。
  //    - 关闭判据：**计划 6 接上真实编辑器与重命名控件时补一条 oracle 用例**
  //      （动作：改名 → 提交；期望两侧逐位相同：`POST /api/notes/{新}` → `DELETE /api/notes/{旧}`），
  //      并把它从覆盖台账的缺口里划掉。
  //    - 现有替代（不等价，只作参考）：`mutations.test.tsx` 的重命名笔记请求序列单测。
  // -------------------------------------------------------------------------

  test("切换项目：门禁选择另一项目后按新 project_id 重新取数", async () => {
    await resetToHomepage();
    await bothSides(async (page) => {
      const side = sideOf(page);
      const openSelect = side.projectSelect();

      // 先切到**另一个**项目再切回来，这样两侧都真的发生一次项目切换（而不是「已经是它了」
      // 的幂等短路——旧版 `openStoryProject` 对同一 id 有短路，新版也应该有）。
      await openSelect.selectOption(switchTargetId);
      // 每次操作之后都必须**重新**等静默：`waitForLoadState("networkidle")` 第二次会立即
      // 返回（生命周期状态不会重置），第二次切换的整段尾部会被静默漏掉。
      await waitForNetworkQuiet(page, QUIET);

      // 旧版 `openStoryProject` 会把自己的交互状态改掉，于是第二次切换时下拉的状态
      // 与第一次不同。**只对 legacy 这一条腿**用 `force` 跳过可见性等待，而不是绕开应用
      // 去改 DOM：事件仍然真实派发到同一个下拉上，走的是同一条 `@change="openStoryProject(...)"`。
      // 若为了「看得见」去点开旧版的项目概览，那一动作本身就会打出一串 /api/story 请求，
      // 把噪声混进正在比对的这条序列。
      //
      // 新版那侧**不加** `force`：它的 `#project-panel select` 本来就是可见可操作的，
      // 加 `force` 等于顺手关掉可操作性检查——一个被隐藏、被遮挡或被禁用的下拉也会
      // 「通过」，而那种新版恰恰是最该失败的新版。
      await openSelect.selectOption(side.ownProjectId, side.isLegacy ? { force: true } : {});
      // action 结束前等网络落定：recordRequestTrace 在 action resolve 的那一刻就摘监听器，
      // 之后由 debounce/effect 触发的请求会被静默漏掉（两侧都漏 = 「行为一致」的假阴性）。
      await waitForNetworkQuiet(page, QUIET);
    }, notYetMigrated, LEGS);
  });

  test("打开一条笔记：点树里的行会读那一篇（两篇**不同**的笔记）", async () => {
    await resetToHomepage();
    await bothSides(async (page) => {
      const side = sideOf(page);
      // 必须用**两篇不同的笔记**：同一篇再点一次在新版**刻意不重读**（草稿优先、
      // 不发请求的已登记偏离），旧版则每次都重新 `loadNote`。若把「再点一次」写成用例，
      // 旧版会多发一条 `GET /api/notes/{path}` 而新版不发 → 红在 onlyInLegacy，
      // 而那不是缺陷、是本切片**有意**登记过的差异。
      // 两篇都点，顺带覆盖「根目录的笔记」与「需要先展开目录的深层笔记」两种行。
      await side.openNote(ROOT_NOTE);
      await waitForNetworkQuiet(page, QUIET);
      await side.openNote(NESTED_NOTE);
      await waitForNetworkQuiet(page, QUIET);
    }, [], 2);
    // 条数断言只数条数；这里再钉住**打开的是哪一篇**：两侧都会把打开的那篇写进 URL
    // （旧版 `loadNote` 的 `pushState`、新版 `DocumentSurface` 的同一个 URL 形态），
    // 编辑面里也应当真的出现了那一篇的正文。
    // `recordRequestTrace` 存的是 `URL.pathname`（**百分号编码**过），因此解码后再比。
    for (const side of [sideOf(legacyPage), sideOf(nextPage)]) {
      expect(
        decodeURIComponent(new URL(side.page.url()).pathname),
        "打开笔记之后 URL 不是那一篇（打开的是别的笔记，或者根本没打开）",
      ).toBe(`/${NESTED_NOTE.replace(/\.md$/i, "")}`);
      await expect(side.editor()).toHaveValue(/正文。/);
    }
  });

  test("编辑并保存：Ctrl/Cmd+S 一次 + 约 1 秒后的防抖一次，两侧都恰好 2 次 POST", async () => {
    await resetToHomepage();
    // 打开这一篇是**录制窗口之外**的前置动作（打开本身由上一用例覆盖）：
    // 少了这一步，「编辑并保存」用例就只剩「打字 → Ctrl+S」，而窗口里不会出现那条读取。
    for (const side of [sideOf(legacyPage), sideOf(nextPage)]) {
      await side.openNote(NESTED_NOTE);
      await waitForNetworkQuiet(side.page, QUIET);
      await expect(side.editor()).toHaveValue(/# 开篇/);
    }
    const { legacyTrace, nextTrace } = await bothSides(async (page) => {
      const side = sideOf(page);
      await side.editor().click();
      // 一次输入武装一次防抖（旧版 `@input="autoSave()"` 无条件武装，新版 store 单定时器）。
      await page.keyboard.type("（改）");
      // 手动保存：Ctrl+S（旧版是 window 级监听，新版收敛到全局唯一的那一处）。
      // **刻意不取消已排队的防抖定时器**（旧版不清，新版照抄），因此手动这一次之后
      // 约 1 秒还会再来一次——两次 POST 正是本用例要钉的形态。
      await page.keyboard.press("ControlOrMeta+s");
      // 窗口必须长于运行期读到的防抖延时（`autosaveDelayMs`，不是写死的 1 秒），
      // 否则第二次 POST 被截断在窗口之外，表现成「新版只发了一次」（onlyInLegacy 的假差异）。
      await waitForNetworkQuiet(page, autosaveQuiet(autosaveDelayMs));
    }, [], 2);

    // 条数断言只数条数；这里再钉住**两次 POST 都打在那一篇上**（旧版 `saveNote` 用的是
    // `currentNote`，新版 `saveNow()` 用的是会话条目的路径——两者都可能指错）。
    // trace 里的 path 是百分号编码过的，因此解码后再比。
    for (const trace of [legacyTrace, nextTrace]) {
      const posts = trace.filter(
        (entry) =>
          entry.method === "POST"
          && decodeURIComponent(entry.path).startsWith(`/api/notes/${NESTED_NOTE}`),
      );
      expect(posts, `两次 POST 没有都打在 ${NESTED_NOTE} 上：${JSON.stringify(trace)}`).toHaveLength(2);
    }
    // 落盘验证：两侧各自的项目里，那一篇的正文确实带上了新打的字。
    // 少了它，「两次 POST」也可能是打在别的路径上、或正文根本没变。
    for (const side of [sideOf(legacyPage), sideOf(nextPage)]) {
      const document = await (await side.page.request.get(
        `/api/notes/${NESTED_NOTE}?project_id=${side.ownProjectId}`,
      )).json();
      expect(document.content).toContain("（改）");
    }
  });

  test("新建笔记：命名模态输入 → POST 新路径 → 读回那一篇", async () => {
    await resetToHomepage();
    const created = "新建笔记.md";
    await bothSides(async (page) => {
      const side = sideOf(page);
      // 全局「新建」下拉 →「新建文档」。两侧的菜单项都是 `role="menuitem"` 且文案同源
      // （`sidebar.new_note`）。菜单项不是卡片/面包屑（见定位符规则 1），但**可访问名必须按侧拼**
      // ——「新建文档」与「从模板新建文档」是包含关系，见 MENU_ICON 的说明。
      await side.openNewMenu();
      await side.newMenuItem("新建文档").click();
      await side.nameModalInput().fill("新建笔记");
      await page.getByRole("button", { name: "创建", exact: true }).click();
      // 落点：项目根（`inferredNewItemTargetFolder` 的三态里 `''` 就是根；
      // `resetToHomepage` 之后两侧的 `selectedHomepageFolder` 都是 `''`）。
      // 两条请求的形状两侧**同形**：旧版 `_finalizeCreateNote` 是 POST 之后立刻 `loadNote`
      // （`GET /api/notes/{path}`），新版 `useCreateNote` 的 `mutationFn` 也是
      // **先 `create` 再 `read`**（`mutations.ts` 的 `documentService.create` + `documentService.read`）
      // ——不是「拿 POST 响应体直接开会话」。两侧都不多发一次**列表** GET。
      await waitForNetworkQuiet(page, QUIET);
    }, [], 2);
    // 落库验证（否则「POST + GET」也可能是打在别的路径上）。
    for (const side of [sideOf(legacyPage), sideOf(nextPage)]) {
      const list = await (await side.page.request.get(
        `/api/notes?project_id=${side.ownProjectId}`,
      )).json();
      expect(list.notes.map((note) => note.path)).toContain(created);
    }
  });

  test("删除笔记：行尾删除 → 确认 → DELETE 那一篇", async () => {
    await resetToHomepage();
    const target = "删除笔记.md";
    await bothSides(async (page) => {
      const side = sideOf(page);
      const row = side.noteRow(target);
      await side.clickRowButton(row, row.locator(".note-delete-btn"));
      await side.confirm("删除");
      await waitForNetworkQuiet(page, QUIET);
    }, [], 1);
    for (const side of [sideOf(legacyPage), sideOf(nextPage)]) {
      const list = await (await side.page.request.get(
        `/api/notes?project_id=${side.ownProjectId}`,
      )).json();
      expect(list.notes.map((note) => note.path)).not.toContain(target);
    }
  });

  test("新建文件夹：命名模态 → POST /api/folders", async () => {
    await resetToHomepage();
    await bothSides(async (page) => {
      const side = sideOf(page);
      await side.openNewMenu();
      await side.newMenuItem("新建文件夹").click();
      await side.nameModalInput().fill("新建文件夹");
      await page.getByRole("button", { name: "创建", exact: true }).click();
      // 成功之后两侧都只做 `goToHomepageFolder`（切首页目录 + 写历史），**不发请求**。
      await waitForNetworkQuiet(page, QUIET);
    }, [], 0);
    for (const side of [sideOf(legacyPage), sideOf(nextPage)]) {
      const list = await (await side.page.request.get(
        `/api/notes?project_id=${side.ownProjectId}`,
      )).json();
      expect(list.folders).toContain("新建文件夹");
    }
  });

  test("重命名文件夹：行内重命名 → POST /api/folders/rename", async () => {
    await resetToHomepage();
    await bothSides(async (page) => {
      const side = sideOf(page);
      const row = side.folderRow("重命名前的文件夹");
      await row.hover();
      // 行内按钮的可访问名两侧同源（`sidebar.rename_folder_for`），但行内按钮的定位
      // 一律从**行**往下找，不按名字在整页找（见定位符规则 2）。
      await row.getByRole("button", { name: "重命名文件夹：重命名前的文件夹", exact: true }).click();
      await side.renameFolderModalInput().fill("重命名后的文件夹");
      await page.getByRole("button", { name: "重命名", exact: true }).click();
      await waitForNetworkQuiet(page, QUIET);
    }, [], 0);
    for (const side of [sideOf(legacyPage), sideOf(nextPage)]) {
      const list = await (await side.page.request.get(
        `/api/notes?project_id=${side.ownProjectId}`,
      )).json();
      expect(list.folders).toContain("重命名后的文件夹");
      expect(list.folders).not.toContain("重命名前的文件夹");
    }
  });

  test("删除文件夹：行内删除 → 确认 → DELETE /api/folders/{整段转义}", async () => {
    await resetToHomepage();
    // 删的是**嵌套**目录（`删除目标文件夹/内层`），不是单段目录：只有路径里带 `/` 时，
    // 「整段转义」与「逐段转义」才**可分辨**（`%2F` vs `/`）。单段目录下两种写法产生
    // 完全相同的 URL，oracle 会放过一个真的差异——而这条转义正是本用例要钉的东西
    // （旧版 `deleteFolder` 用 `encodeURIComponent(folderPath)`、新版 service 同形）。
    const parent = "删除目标文件夹";
    const target = `${parent}/内层`;
    // **前置（夹具守卫）**：本用例对 `%2F` 敏感的前提是路径里**带斜杠**——只有那时
    // 「整段 `encodeURIComponent`」与「逐段编码再拼 `/`」才是两个不同的 URL；单段目录下
    // 两种写法产生完全相同的字符串，这条用例会静默退化成「只比两侧一样」，放过一个真差异。
    // 它跑在**测量之前**（曾经写在 `bothSides` 之后：那时它既不是前置，也不可能失败，
    // 属于本项目反复清理的「看起来更严的假覆盖」）。`expectedPath` 只由夹具的 `target`
    // 推出、与 trace 无关，因此上移不改变任何被测行为。
    const expectedPath = `/api/folders/${encodeURIComponent(target)}`;
    expect(expectedPath.includes("%2F"), "前置：嵌套路径的整段转义里必须出现 %2F，否则本用例退化成单段目录").toBe(true);
    // 展开父目录是**无请求**的前置动作（父目录不展开，子目录那一行根本不在 DOM 里）。
    for (const side of [sideOf(legacyPage), sideOf(nextPage)]) {
      await side.expandFolder(parent);
      await expect(side.folderRow(target), "父目录没有展开，被删的那一行不可见").toBeVisible();
    }
    const { legacyTrace, nextTrace } = await bothSides(async (page) => {
      const side = sideOf(page);
      const row = side.folderRow(target);
      await row.hover();
      await row.getByRole("button", { name: "删除文件夹：内层", exact: true }).click();
      await side.confirm("删除");
      await waitForNetworkQuiet(page, QUIET);
    }, [], 0);
    // 「两侧逐位相同」只说两侧**一样**，不说那个 URL 是**哪种**转义——两侧若都写成逐段转义，
    // 比对照样全绿。所以这里把转义本身钉死在**两侧各自**的 trace 上：
    // `encodeURIComponent(整段路径)` 与「逐段 encode 再拼 `/`」在带斜杠时是两个不同的字符串，
    // 这条断言就是本用例对 `%2F` 敏感的原因。
    for (const [name, trace] of [["legacy", legacyTrace], ["next", nextTrace]]) {
      const deletions = trace.filter(
        (entry) => entry.method === "DELETE" && entry.path.startsWith("/api/folders/"),
      );
      expect(deletions, `${name} 侧没有发出恰好一条目录 DELETE：${JSON.stringify(trace)}`).toHaveLength(1);
      expect(
        deletions[0].path.startsWith(expectedPath),
        `${name} 侧的目录 DELETE 不是**整段转义**：收到 ${deletions[0].path}，期望以 ${expectedPath} 开头`
          + "（逐段转义会得到 /api/folders/删除目标文件夹/内层 —— 斜杠留在路径里）",
      ).toBe(true);
    }
    for (const side of [sideOf(legacyPage), sideOf(nextPage)]) {
      const list = await (await side.page.request.get(
        `/api/notes?project_id=${side.ownProjectId}`,
      )).json();
      // 子目录被删、父目录**仍在**：这一条同时证明删的是那一行（而不是级联删了父目录）。
      expect(list.folders).not.toContain(target);
      expect(list.folders).toContain(parent);
    }
  });

  test("拖拽移动笔记：拖到项目根拖拽区 → POST /api/notes/move", async () => {
    await resetToHomepage();
    const source = "拖拽源/拖拽笔记.md";
    const moved = "拖拽笔记.md";
    // 展开源目录是**无请求**的前置动作（也顺带覆盖了「展开目录」这条不进 oracle 的动作
    // 在浏览器上确实不用发请求）。展开态是**断言**而不是假设：被拖的那一行必须真的可见，
    // 否则 dragTo 会拖到一个不存在的元素上，用例以超时的形式失败。
    for (const side of [sideOf(legacyPage), sideOf(nextPage)]) {
      await side.expandFolder("拖拽源");
      await expect(side.noteRow(source), "拖拽源没有展开，被拖的那一行不可见").toBeVisible();
    }
    await bothSides(async (page) => {
      const side = sideOf(page);
      // **真实**拖拽：`dragTo` 会派发 HTML5 drag 事件（含 dataTransfer），MIME 是
      // `text/storyide-path` / `text/storyide-kind`（隐性契约，两版必须一致）。
      // 不用 `page.evaluate` 手工合成事件——那绕过的是「拖拽能不能真的开始」这件事本身。
      await side.noteRow(source).dragTo(page.locator("#sidebar-drag-zone"));
      // 移动成功之后旧版会补一条 `loadSharedNotePaths`（app.js:10580），新版不发
      // （共享笔记属计划 4）——那是本用例清单里唯一的一条。
      await waitForNetworkQuiet(page, QUIET);
    }, [withProject("GET /api/shared-notes", "{PROJECT}")], 1);
    for (const side of [sideOf(legacyPage), sideOf(nextPage)]) {
      const list = await (await side.page.request.get(
        `/api/notes?project_id=${side.ownProjectId}`,
      )).json();
      expect(list.notes.map((note) => note.path), "拖拽没有真的把笔记移到项目根").toContain(moved);
      expect(list.notes.map((note) => note.path)).not.toContain(source);
    }
  });

  test("首页网格删除笔记：卡片删除 → 确认 → DELETE 那一篇", async () => {
    await resetToHomepage();
    const target = "网格删除.md";
    await bothSides(async (page) => {
      const side = sideOf(page);
      // 首页卡片两侧都能命中 `.homepage-card`；**不能**用 `getByRole('button', {name})`
      // （旧版卡片没有角色，见定位符规则 1）。旧版的卡片没有 `data-path`，因此按标题
      // 文本限定到那张卡；新版有 `data-path`，用它更硬。
      const card = side.isLegacy
        ? page.locator(`.homepage-card:has(h3:text-is("网格删除"))`)
        : page.locator(`.homepage-card[data-path="${target}"]`);
      await card.hover();
      await card.locator(CARD_DELETE_CLASS).click();
      await side.confirm("删除");
      await waitForNetworkQuiet(page, QUIET);
    }, [], 1);
    for (const side of [sideOf(legacyPage), sideOf(nextPage)]) {
      const list = await (await side.page.request.get(
        `/api/notes?project_id=${side.ownProjectId}`,
      )).json();
      expect(list.notes.map((note) => note.path)).not.toContain(target);
    }
  });

  test("创建项目：创建器三字段 → POST /api/story/projects → 按新项目取数", async () => {
    await resetToHomepage();
    const { legacyTrace, nextTrace } = await bothSides(async (page) => {
      const side = sideOf(page);
      await side.openNewMenu();
      // 菜单项文案同源（`story.new_project`）且两侧都是 `role="menuitem"`（可访问名按侧拼，见 MENU_ICON）。
      await side.newMenuItem("新建项目").click();
      await page.locator("#story-project-setup-id").fill(side.createdProjectId);
      await page.locator("#story-project-setup-name").fill(`oracle ${side.createdProjectId}`);
      await page.locator("#story-project-setup-description").fill("oracle 创建");
      await page.getByRole("button", { name: "创建并打开项目", exact: true }).click();
      // 旧版：POST → `loadStoryState`（故事域 10 条 + 实体选择器）→ `refreshProjectWorkspace`
      // （notes/templates/shared-notes）→ `loadNotes` 的尾巴再补一条 tags。全部按**新**项目取。
      // 新版：POST → 活动项目变成新建的那个 → `['notes', 新项目]` 重新取树。
      await waitForNetworkQuiet(page, QUIET);
      // ⚠️ 清单的 token 是 **`{PROJECT}-new`**，不是 `{PROJECT}`：归一化把本侧种子 id 的
      // **子串**换成 `{PROJECT}`，而本用例动作期间的活动项目是**建出来的那个**
      // （`<本侧种子 id>-new`），于是它归一化后是 `{PROJECT}-new`。写成 `{PROJECT}`
      // 时每一条都会命中 0 次，而报错只说「清单已过期」——看不出是 token 错了。
    }, legacyProjectBatch(`{PROJECT}${createdSuffix}`), 1);
    // 两侧建出来的项目 id 是**各侧种子 id + `-new`**（见 createdSuffix）：既要真的建成了
    // （下面按各侧自己的 id 查），也要在归一化后逐字相同（否则本用例不可能对齐）。
    for (const trace of [legacyTrace, nextTrace]) {
      expect(
        trace.some((entry) => entry.method === "POST" && entry.path === "/api/story/projects"),
        `没有录到创建项目的 POST：${JSON.stringify(trace)}`,
      ).toBe(true);
    }
    for (const side of [sideOf(legacyPage), sideOf(nextPage)]) {
      const list = await (await side.page.request.get(
        `/api/notes?project_id=${side.createdProjectId}`,
      )).json();
      expect(list.project_root.id).toBeTruthy();
    }
    // 状态恢复（本任务书 Step 1 的规则）：把活动项目切回种子项目，**并等网络落定**。
    // 这一步放在录制窗口之外：它只是本用例的收尾，多包一条切换会平白把本用例的
    // 对齐面翻一倍（切换本身已由第一条用例覆盖）。
    await restoreSeedProject();
  });

  test("删除项目：项目块删除 → 确认 → DELETE 后重取项目目录", async () => {
    await resetToHomepage();
    // 要删的项目是上一条用例建出来的那个（`<本侧种子 id>-new`），它此刻仍然存在。
    // 先切到它——旧版 `deleteStoryProject` 删的**只能**是活动项目（`app.js:6313`），
    // 新版 `ProjectPanel` 同理（`deleteProject.mutate(activeId)`）。
    const sideList = [sideOf(legacyPage), sideOf(nextPage)];
    for (const side of sideList) {
      await side.projectSelect().selectOption(side.createdProjectId, side.isLegacy ? { force: true } : {});
      await waitForNetworkQuiet(side.page, DRAIN);
    }
    // 删除之后两侧都会回落到「同一个」项目：旧版 `loadStoryProjects`（app.js:2512-2543）与
    // 新版 `resolveActiveProjectId`（project-state.ts）是同一条规则——`storyProjectId` 指的项目
    // 已不在列表里，而列表里**没有** `default`（后端把隐式项目过滤掉了），于是落到**列表第一个**
    // （后端按 `lower(name), id` 排序）。列表来自同一个后端，因此两侧**答案相同**。
    //
    // 这里**断言**回落目标的真正前提：它**不能**是本轮任一侧的种子（或它的 `-new` 派生 id）。
    // 落在种子上时，归一化会把同一个事实在两侧写成不同形状（旧版 `{PROJECT}`、新版字面量），
    // 逐位比对就会报出成对差异，而红的原因与本用例要测的行为毫无关系。
    // 注意**不能**断言它等于本轮锚点：库里若已有**更早一轮**的锚点，列表第一个会是那个更早的
    // 锚点（名字相同、时间戳更小），而那同样满足前提——列表来自同一个后端，两侧答案相同。
    const fallbackId = await resolveFallbackProjectId();
    expect(fallbackId, "删除后没有可回落的项目：项目列表是空的").toBeTruthy();
    expect(
      [legacyProjectId, nextProjectId, `${legacyProjectId}${createdSuffix}`, `${nextProjectId}${createdSuffix}`],
      `回落目标「${fallbackId}」是种子（或种子派生）id：归一化会让两侧对同一个事实给出不同形状。`
        + `锚点项目 ${fallbackAnchorId} 就是为了保证这条前提在干净库上成立——`
        + "它是不是没被建出来，或者名字排序不再最前？",
    ).not.toContain(fallbackId);

    await bothSides(async (page) => {
      const side = sideOf(page);
      // 旧版 `deleteStoryProject` 与新版 `ProjectPanel` 的删除按钮文案同源（`story.delete_project`）。
      // 这里按名字找的是**页面上的按钮**（不是卡片/面包屑），两侧都是真 `<button>`。
      await page.getByRole("button", { name: "删除项目", exact: true }).click();
      // 确认框的确认按钮文案也同源（`story.delete_project_confirm_button`）。
      await side.confirm("永久删除项目");
      // 旧版：DELETE → `loadStoryProjects`（GET /api/story/projects）→ 回落到新项目后
      // `loadStoryState` + `refreshProjectWorkspace` 整批。新版：DELETE → 失效项目列表
      // （GET /api/story/projects）→ 回落到新项目后取树。
      await waitForNetworkQuiet(page, QUIET);
    }, legacyProjectBatch(fallbackId), 1);

    for (const side of sideList) {
      const list = await (await side.page.request.get("/api/story/projects")).json();
      expect(list.projects.map((project) => project.id)).not.toContain(side.createdProjectId);
    }
    // 状态恢复：切回各侧的种子项目（录制窗口之外，理由同「创建项目」用例）。
    await restoreSeedProject();
  });

  /**
   * **D1：本切片唯一允许「两侧序列不同」的情形——拖拽一个已展开的目录。**
   *
   * 旧版 `onFolderDrop` 在「被拖的目录是展开的」这一支里调用 `this.saveExpandedFolders()`
   * （`app.js:10519`），而**全仓库没有这个方法的定义** → 抛 `TypeError`，
   * 于是它后面的 `POST /api/folders/move` **永远不会发出**；本地那些乐观改写却已经执行了，
   * 界面上看起来「拖过去了」，刷新即回退。这是旧版的缺陷（静默失败）。
   *
   * 新版不搬这个调用：拖拽已展开的目录会**真的移动**（`mutations.ts` 的 D1 说明）。
   * 因此这条差异是**有意修复**，不允许用「把 `POST /api/folders/move` 塞进未迁移清单」
   * 的方式来对齐——那等于把修复伪装成尚未迁移。
   *
   * 断言因此**不走 `bothSides` 的零差异断言**，而是各自显式声明（两侧的期望本来就不同）：
   * - 新版：录到恰好一条 `POST /api/folders/move`，且服务端上目录**真的**换了位置；
   * - 旧版：录到的 `POST /api/folders/move` 条数为 **0**，且服务端上目录**仍在原位**；
   *   同时旧版的树里已经出现新路径（乐观改写生效）——这一条是**防空转**的关键：
   *   没有它，「旧版没发请求」在「拖拽根本没发生」时也会绿。
   */
  test("D1 例外：拖拽已展开的目录——旧版静默失败（不发 move），新版真的移动", async () => {
    await resetToHomepage();
    const source = "拖拽源";
    const target = "拖拽目标";
    const movedPath = `${target}/${source}`;
    // 拖拽前必须让源目录处于**展开**态：它是 D1 的触发条件（同时「内含.md」可见就是展开的证人）。
    // 目标目录也要展开：**两侧**的树只在目录展开时才渲染它的子节点，落地后的
    // `folderRow(movedPath)` 才存在（否则「乐观改写生效」那条防空转断言会以
    // 「元素不存在」的形式超时，而不是给出一个可读的失败）。
    for (const side of [sideOf(legacyPage), sideOf(nextPage)]) {
      await side.expandFolder(source);
      await side.expandFolder(target);
      await expect(side.noteRow(`${source}/内含.md`)).toBeVisible();
    }

    // 落点必须是**目标目录那一行**（`onFolderDrop(目标路径)`），不能是 `#sidebar-drag-zone`：
    // 拖拽区的落点是项目根（`onFolderDrop('')`），而 `拖拽源` 本来就在根上，
    // 于是 `newPath === draggedPath` 在**两侧**都会提前 return——一次请求都不发，
    // 「新版真的移动」这条断言会以一个看起来像「新版没实现 D1」的形式失败。
    const [legacyTrace, nextTrace] = await Promise.all([
      recordRequestTrace(legacyPage, async () => {
        await sideOf(legacyPage).folderRow(source).dragTo(sideOf(legacyPage).folderRow(target));
        await waitForNetworkQuiet(legacyPage, DRAIN);
      }),
      recordRequestTrace(nextPage, async () => {
        await sideOf(nextPage).folderRow(source).dragTo(sideOf(nextPage).folderRow(target));
        await waitForNetworkQuiet(nextPage, DRAIN);
      }),
    ]);

    const moveCalls = (trace) =>
      trace.filter((entry) => entry.method === "POST" && entry.path.startsWith("/api/folders/move"));

    // 新版：真的移动（发出的那一条 move + 服务端确实换了位置）。
    // 这条同时承担硬要求 ① 里「新版一侧 trace.length > 0」的那一半。
    expect(nextTrace.length, "新版一侧没有录到任何 /api 请求").toBeGreaterThan(0);
    expect(moveCalls(nextTrace), `新版没有发出 POST /api/folders/move：${JSON.stringify(nextTrace)}`).toHaveLength(1);
    // 旧版：**一条请求都没有**（`saveExpandedFolders()` 抛错，move 根本没发出；
    // 整个拖拽动作在这一侧不产生任何别的请求，实测为 `[]`）。
    //
    // ⚠️ 这里是本 spec 唯一**不满足**硬要求 ①「两侧 trace.length > 0」的用例，而且是
    // **不可能**满足：旧版在这一支上的期望序列**本身就是空的**，断言「非空」等于要求
    // 旧版表现得更坏。防空转因此由另外两条**更强**的断言承担：
    // - 旧版一侧的 trace 必须**恰好为空**（不是「至少没有 move」——那会漏掉任何混进来的请求）；
    // - 旧版的**乐观改写必须已经发生**（下面 `folderRow(movedPath)` 可见）：拖拽根本没发生时
    //   它同样为空，但那时这一条会红。
    expect(
      legacyTrace,
      `旧版一侧在 D1 的窗口里录到了请求：${JSON.stringify(legacyTrace)}`
        + "（期望恰好为空——`saveExpandedFolders()` 一抛错，fetch 之前就断了）",
    ).toEqual([]);
    // 防空转：旧版的**乐观改写**必须已经发生——界面上它「看起来移动成功了」。
    await expect(sideOf(legacyPage).folderRow(movedPath)).toBeVisible();
    await expect(sideOf(nextPage).folderRow(movedPath)).toBeVisible();

    // 服务端事实：新版的项目里目录换了位置；旧版的项目里**原封不动**。
    // （两侧各建一个自己的项目，因此这里查的是两份独立的服务端状态。）
    const foldersOf = async (side) => (await (await side.page.request.get(
      `/api/notes?project_id=${side.ownProjectId}`,
    )).json()).folders;
    const legacyFolders = await foldersOf(sideOf(legacyPage));
    const nextFolders = await foldersOf(sideOf(nextPage));
    expect(legacyFolders, "旧版服务端不该发生移动（它连请求都没发）").toContain(source);
    expect(legacyFolders).not.toContain(movedPath);
    expect(nextFolders, "新版服务端应当已经移动").toContain(movedPath);
    expect(nextFolders).not.toContain(source);
  });

  /**
   * 把两侧的活动项目切回各自的种子项目。
   *
   * 规则来自本任务书 Step 1：任何改变「活动项目」的用例（创建、删除、切换）必须在
   * **自己的用例末尾**把活动项目切回种子项目。这条**不做成 fixture**——它显式写在
   * 调用点，读代码的人才能看到顺序依赖。
   */
  async function restoreSeedProject() {
    for (const side of [sideOf(legacyPage), sideOf(nextPage)]) {
      await side.projectSelect().selectOption(side.ownProjectId, side.isLegacy ? { force: true } : {});
      await waitForNetworkQuiet(side.page, DRAIN);
    }
  }

  /**
   * 删除活动项目之后两侧会回落到哪个项目。
   *
   * 两侧的规则**同源**，而且比代码注释里写的更简单（Task 10 实测 + 读后端确认）：
   * - 旧版 `loadStoryProjects`（`app.js:2512-2543`）：`storedProjectId || storyDefaultProjectId`
   *   都指向「已不在列表里」的那个项目 → `projects[0]`；
   * - 新版 `resolveActiveProjectId`（`project-state.ts`）：已存 id（不在列表）→ `default`
   *   （**不在**列表）→ `projects[0]`；
   * - 为什么 `default` 一定不在列表里：`GET /api/story/projects` 用
   *   `list_projects(ensure_default=False)` 并且只收 `is_implicit` 为假的条目
   *   （`main.py` 的 `list_story_projects`），隐式的 `default` 被过滤掉了——
   *   **实测确认**：干净数据库上回落目标就是列表第一个，而不是 `default`。
   * - 列表顺序由后端定（`ORDER BY lower(name), id`，`story_state.py:694`），两侧看到
   *   同一份列表，所以**取后端的第一个**就是两侧的答案，不需要在前端复刻排序规则。
   *
   * 这个 id 是**运行期事实**，所以清单必须按它逐字生成，而不是写死一个 `default`；
   * 调用方还会断言它就是锚点项目（`fallbackAnchorId`）。
   */
  async function resolveFallbackProjectId() {
    const payload = await (await legacyPage.request.get("/api/story/projects")).json();
    return (payload.projects ?? [])[0]?.id ?? "";
  }

});
